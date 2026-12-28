import time
import uuid
from typing import Dict, List, Optional

import httpx
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel

from src.common import (
    APP_ID,
    APP_VERSION,
    DAPR_BASE_URL,
    EVENTS_PROCESSED,
    PUBSUB_NAME,
    STATE_STORE,
    instrument_app,
    log_json,
    require_roles,
)

app = FastAPI(title="CRM Service Support", version=APP_VERSION)
instrument_app(app)

INDEX_KEY = "tickets:index"
_mem_state: Dict[str, object] = {}


class TicketIn(BaseModel):
    client_id: str
    sujet: str
    priorite: str = "normale"
    event_id: Optional[str] = None
    poison: bool = False


class TicketUpdate(BaseModel):
    statut: str


class TicketOut(BaseModel):
    id: str
    client_id: str
    sujet: str
    priorite: str
    statut: str
    event_id: str
    created_at: str
    created_by: str


async def state_get(key: str):
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            r = await client.get(f"{DAPR_BASE_URL}/v1.0/state/{STATE_STORE}/{key}")
            if r.status_code == 200 and r.text:
                return r.json()
            if r.status_code == 204:
                return None
    except httpx.HTTPError:
        return _mem_state.get(key)
    return _mem_state.get(key)


async def state_set(key: str, value: object) -> None:
    _mem_state[key] = value
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            await client.post(f"{DAPR_BASE_URL}/v1.0/state/{STATE_STORE}", json=[{"key": key, "value": value}])
    except httpx.HTTPError as exc:
        log_json("state_set_fallback", key=key, error=str(exc))


async def publish_event(topic: str, payload: dict) -> bool:
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            r = await client.post(f"{DAPR_BASE_URL}/v1.0/publish/{PUBSUB_NAME}/{topic}", json=payload)
            ok = r.status_code in (200, 204)
            EVENTS_PROCESSED.labels(APP_ID, topic, "published" if ok else "error").inc()
            return ok
    except httpx.HTTPError as exc:
        log_json("publish_error", topic=topic, error=str(exc))
        EVENTS_PROCESSED.labels(APP_ID, topic, "error").inc()
        return False


@app.get("/health", tags=["ops"])
def health():
    return {"status": "ok", "service": APP_ID, "version": APP_VERSION}


@app.get("/ready", tags=["ops"])
def ready():
    return {"status": "ready", "service": APP_ID}


@app.post("/tickets", response_model=TicketOut, status_code=201, tags=["support"])
async def create_ticket(payload: TicketIn, user: dict = Depends(require_roles(["admin", "support"]))):
    tid = str(uuid.uuid4())[:8]
    event_id = payload.event_id or str(uuid.uuid4())
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    ticket = {
        "id": tid,
        "client_id": payload.client_id,
        "sujet": payload.sujet,
        "priorite": payload.priorite,
        "statut": "ouvert",
        "event_id": event_id,
        "created_at": now,
        "created_by": user.get("sub", "unknown"),
    }
    await state_set(f"ticket:{tid}", ticket)
    index: List[str] = await state_get(INDEX_KEY) or []
    if tid not in index:
        index.append(tid)
        await state_set(INDEX_KEY, index)

    event = {
        "event_id": event_id,
        "type": "ticket.cree",
        "ticket_id": tid,
        "client_id": payload.client_id,
        "sujet": payload.sujet,
        "priorite": payload.priorite,
        "poison": payload.poison,
        "ts": now,
    }
    published = await publish_event("ticket.cree", event)
    log_json("ticket_created", ticket_id=tid, event_id=event_id, published=published)
    return ticket


@app.get("/tickets", response_model=List[TicketOut], tags=["support"])
async def list_tickets(user: dict = Depends(require_roles(["admin", "support"]))):
    index: List[str] = await state_get(INDEX_KEY) or []
    items = []
    for tid in index:
        item = await state_get(f"ticket:{tid}")
        if item:
            items.append(item)
    return items


@app.patch("/tickets/{ticket_id}", response_model=TicketOut, tags=["support"])
async def update_ticket(
    ticket_id: str,
    payload: TicketUpdate,
    user: dict = Depends(require_roles(["admin", "support"])),
):
    existing = await state_get(f"ticket:{ticket_id}")
    if not existing:
        raise HTTPException(status_code=404, detail=f"Ticket '{ticket_id}' introuvable")
    existing["statut"] = payload.statut
    await state_set(f"ticket:{ticket_id}", existing)
    return existing


@app.get("/debug/test-dapr-deny", tags=["security"])
async def test_dapr_deny(client_id: str = "test", user: dict = Depends(require_roles(["admin"]))):
    """Attempts an unauthorized Dapr call support -> clients to prove accessControl blocks it."""
    url = f"{DAPR_BASE_URL}/v1.0/invoke/clients/method/clients/{client_id}"
    async with httpx.AsyncClient(timeout=5.0) as client:
        r = await client.get(url)
    return {"target": "clients", "status_code": r.status_code, "body": r.text[:300]}
