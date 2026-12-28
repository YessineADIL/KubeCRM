import asyncio
import os
import time
import uuid
from typing import Dict, List, Optional

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, EmailStr

from src.common import (
    APP_ID,
    APP_VERSION,
    DAPR_BASE_URL,
    STATE_STORE,
    instrument_app,
    log_json,
    require_roles,
)

app = FastAPI(title="CRM Service Clients", version=APP_VERSION)
instrument_app(app)

SIMULATE_DELAY_MS = int(os.getenv("SIMULATE_DELAY_MS", "0"))
INDEX_KEY = "clients:index"
AUDIT_KEY = "audit:log"

# Lightweight in-memory mirror used only as fallback if Dapr sidecar is absent (unit tests)
_mem_state: Dict[str, object] = {}


class ClientIn(BaseModel):
    nom: str
    email: EmailStr
    entreprise: Optional[str] = ""
    telephone: Optional[str] = ""


class ClientOut(ClientIn):
    id: str
    created_at: str
    created_by: str


class DelayConfig(BaseModel):
    delay_ms: int = 0


async def state_get(key: str):
    url = f"{DAPR_BASE_URL}/v1.0/state/{STATE_STORE}/{key}"
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            r = await client.get(url)
            if r.status_code == 200 and r.text:
                return r.json()
            if r.status_code == 204:
                return None
    except httpx.HTTPError:
        return _mem_state.get(key)
    return _mem_state.get(key)


async def state_set(key: str, value: object) -> None:
    url = f"{DAPR_BASE_URL}/v1.0/state/{STATE_STORE}"
    _mem_state[key] = value
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            r = await client.post(url, json=[{"key": key, "value": value}])
            if r.status_code not in (200, 204):
                log_json("state_set_warn", key=key, status=r.status_code)
    except httpx.HTTPError as exc:
        log_json("state_set_fallback", key=key, error=str(exc))


async def state_delete(key: str) -> None:
    url = f"{DAPR_BASE_URL}/v1.0/state/{STATE_STORE}/{key}"
    _mem_state.pop(key, None)
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            await client.delete(url)
    except httpx.HTTPError as exc:
        log_json("state_delete_fallback", key=key, error=str(exc))


async def append_audit(actor: str, action: str, target: str) -> None:
    entries: List[dict] = await state_get(AUDIT_KEY) or []
    entries.append(
        {
            "id": str(uuid.uuid4()),
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "actor": actor,
            "action": action,
            "target": target,
        }
    )
    await state_set(AUDIT_KEY, entries[-200:])


@app.get("/health", tags=["ops"])
def health():
    return {"status": "ok", "service": APP_ID, "version": APP_VERSION, "delay_ms": SIMULATE_DELAY_MS}


@app.get("/ready", tags=["ops"])
def ready():
    return {"status": "ready", "service": APP_ID}


@app.post("/admin/delay", tags=["chaos"])
def set_delay(cfg: DelayConfig, user: dict = Depends(require_roles(["admin"]))):
    global SIMULATE_DELAY_MS
    SIMULATE_DELAY_MS = max(0, cfg.delay_ms)
    log_json("delay_updated", delay_ms=SIMULATE_DELAY_MS, actor=user.get("sub"))
    return {"delay_ms": SIMULATE_DELAY_MS}


@app.get("/audit", tags=["admin"])
async def list_audit(user: dict = Depends(require_roles(["admin"]))):
    return await state_get(AUDIT_KEY) or []


@app.post("/clients", response_model=ClientOut, status_code=201, tags=["clients"])
async def create_client(payload: ClientIn, user: dict = Depends(require_roles(["admin", "commercial"]))):
    cid = str(uuid.uuid4())[:8]
    record = {
        "id": cid,
        **payload.model_dump(),
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "created_by": user.get("sub", "unknown"),
    }
    await state_set(f"client:{cid}", record)
    index: List[str] = await state_get(INDEX_KEY) or []
    if cid not in index:
        index.append(cid)
        await state_set(INDEX_KEY, index)
    await append_audit(user.get("sub", "unknown"), "CREATE_CLIENT", cid)
    return record


@app.get("/clients", response_model=List[ClientOut], tags=["clients"])
async def list_clients(user: dict = Depends(require_roles(["admin", "commercial", "support"]))):
    index: List[str] = await state_get(INDEX_KEY) or []
    items = []
    for cid in index:
        item = await state_get(f"client:{cid}")
        if item:
            items.append(item)
    return items


@app.get("/clients/{client_id}", response_model=ClientOut, tags=["clients"])
async def get_client(
    client_id: str,
    request: Request,
    delay_ms: Optional[int] = Query(default=None, ge=0, le=30000),
    user: dict = Depends(require_roles(["admin", "commercial", "support"])),
):
    effective_delay = SIMULATE_DELAY_MS if delay_ms is None else delay_ms
    if effective_delay > 0:
        log_json("simulated_delay", client_id=client_id, delay_ms=effective_delay)
        await asyncio.sleep(effective_delay / 1000.0)
    item = await state_get(f"client:{client_id}")
    if not item:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' introuvable")
    return item


@app.put("/clients/{client_id}", response_model=ClientOut, tags=["clients"])
async def update_client(
    client_id: str,
    payload: ClientIn,
    user: dict = Depends(require_roles(["admin", "commercial"])),
):
    existing = await state_get(f"client:{client_id}")
    if not existing:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' introuvable")
    updated = {**existing, **payload.model_dump()}
    await state_set(f"client:{client_id}", updated)
    await append_audit(user.get("sub", "unknown"), "UPDATE_CLIENT", client_id)
    return updated


@app.delete("/clients/{client_id}", tags=["clients"])
async def delete_client(client_id: str, user: dict = Depends(require_roles(["admin"]))):
    existing = await state_get(f"client:{client_id}")
    if not existing:
        raise HTTPException(status_code=404, detail=f"Client '{client_id}' introuvable")
    await state_delete(f"client:{client_id}")
    index: List[str] = await state_get(INDEX_KEY) or []
    index = [c for c in index if c != client_id]
    await state_set(INDEX_KEY, index)
    await append_audit(user.get("sub", "unknown"), "DELETE_CLIENT", client_id)
    return {"deleted": client_id}
