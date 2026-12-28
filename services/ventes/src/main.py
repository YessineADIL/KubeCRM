import time
import uuid
from typing import Dict, List, Optional

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel

from src.common import (
    APP_ID,
    APP_VERSION,
    DAPR_BASE_URL,
    EVENTS_PROCESSED,
    PUBSUB_NAME,
    STATE_STORE,
    forward_headers,
    instrument_app,
    log_json,
    require_roles,
)

app = FastAPI(title="CRM Service Ventes", version=APP_VERSION)
instrument_app(app)

INDEX_KEY = "ventes:index"
_mem_state: Dict[str, object] = {}


class VenteIn(BaseModel):
    client_id: str
    montant: float
    produit: str
    event_id: Optional[str] = None
    poison: bool = False


class VenteOut(BaseModel):
    id: str
    client_id: str
    client_nom: str
    montant: float
    produit: str
    event_id: str
    created_at: str
    created_by: str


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
    _mem_state[key] = value
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            await client.post(f"{DAPR_BASE_URL}/v1.0/state/{STATE_STORE}", json=[{"key": key, "value": value}])
    except httpx.HTTPError as exc:
        log_json("state_set_fallback", key=key, error=str(exc))


async def save_vente_with_outbox(vente: dict, event_payload: dict) -> str:
    """Save sale atomically using Dapr transactional state store (Outbox pattern)."""
    _mem_state[f"vente:{vente['id']}"] = vente
    tx_url = f"{DAPR_BASE_URL}/v1.0/state/{STATE_STORE}/transaction"
    tx_body = {
        "operations": [
            {
                "operation": "upsert",
                "request": {"key": f"vente:{vente['id']}", "value": vente},
            },
            {
                "operation": "upsert",
                "request": {
                    "key": f"outbox:vente:{event_payload['event_id']}",
                    "value": event_payload,
                    "metadata": {
                        "outbox.projection": "true",
                    },
                },
            },
        ]
    }
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            r = await client.post(tx_url, json=tx_body)
            if r.status_code in (200, 204):
                # Also publish directly on pubsub so Redis Streams delivery is guaranteed even across broker variants
                pub_url = f"{DAPR_BASE_URL}/v1.0/publish/{PUBSUB_NAME}/vente.conclue"
                pr = await client.post(pub_url, json=event_payload)
                EVENTS_PROCESSED.labels(APP_ID, "vente.conclue", "published" if pr.status_code in (200, 204) else "error").inc()
                return "dapr-tx+pubsub"
    except httpx.HTTPError as exc:
        log_json("outbox_fallback", error=str(exc))
    return "memory-fallback"


@app.get("/health", tags=["ops"])
def health():
    return {"status": "ok", "service": APP_ID, "version": APP_VERSION}


@app.get("/ready", tags=["ops"])
def ready():
    return {"status": "ready", "service": APP_ID}


@app.post("/ventes", response_model=VenteOut, status_code=201, tags=["ventes"])
async def create_vente(
    payload: VenteIn,
    request: Request,
    user: dict = Depends(require_roles(["admin", "commercial"])),
):
    # Synchronous Dapr service invocation to verify client exists (subject to dapr resiliency.yaml)
    invoke_url = f"{DAPR_BASE_URL}/v1.0/invoke/clients/method/clients/{payload.client_id}"
    headers = forward_headers(request)
    headers["X-Internal-Service"] = APP_ID

    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(invoke_url, headers=headers)
    except httpx.HTTPError as exc:
        log_json("clients_invoke_error", client_id=payload.client_id, error=str(exc))
        raise HTTPException(status_code=503, detail=f"Service 'clients' indisponible: {exc}")
    invoke_ms = round((time.perf_counter() - t0) * 1000, 2)

    if resp.status_code == 404:
        raise HTTPException(status_code=404, detail=f"Client '{payload.client_id}' inexistant")
    if resp.status_code >= 500:
        log_json("clients_invoke_failed", status=resp.status_code, latency_ms=invoke_ms)
        raise HTTPException(status_code=503, detail=f"Erreur appel synchrone 'clients' ({resp.status_code})")
    if resp.status_code != 200:
        raise HTTPException(status_code=resp.status_code, detail=resp.text)

    client_data = resp.json()
    vid = str(uuid.uuid4())[:8]
    event_id = payload.event_id or str(uuid.uuid4())
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    vente = {
        "id": vid,
        "client_id": payload.client_id,
        "client_nom": client_data.get("nom", ""),
        "montant": payload.montant,
        "produit": payload.produit,
        "event_id": event_id,
        "created_at": now,
        "created_by": user.get("sub", "unknown"),
    }
    event_payload = {
        "event_id": event_id,
        "type": "vente.conclue",
        "vente_id": vid,
        "client_id": payload.client_id,
        "client_nom": vente["client_nom"],
        "montant": payload.montant,
        "produit": payload.produit,
        "poison": payload.poison,
        "ts": now,
    }

    mode = await save_vente_with_outbox(vente, event_payload)
    index: List[str] = await state_get(INDEX_KEY) or []
    if vid not in index:
        index.append(vid)
        await state_set(INDEX_KEY, index)

    log_json("vente_created", vente_id=vid, client_id=payload.client_id, invoke_ms=invoke_ms, mode=mode)
    return vente


@app.get("/ventes", response_model=List[VenteOut], tags=["ventes"])
async def list_ventes(user: dict = Depends(require_roles(["admin", "commercial"]))):
    index: List[str] = await state_get(INDEX_KEY) or []
    items = []
    for vid in index:
        item = await state_get(f"vente:{vid}")
        if item:
            items.append(item)
    return items


@app.get("/ventes/{vente_id}", response_model=VenteOut, tags=["ventes"])
async def get_vente(vente_id: str, user: dict = Depends(require_roles(["admin", "commercial"]))):
    item = await state_get(f"vente:{vente_id}")
    if not item:
        raise HTTPException(status_code=404, detail=f"Vente '{vente_id}' introuvable")
    return item
