import time
from typing import Dict, List

import httpx
from fastapi import Depends, FastAPI, Request, Response
from prometheus_client import Counter

from src.common import (
    APP_ID,
    APP_VERSION,
    DAPR_BASE_URL,
    EVENTS_PROCESSED,
    STATE_STORE,
    instrument_app,
    log_json,
    require_roles,
)

app = FastAPI(title="CRM Service Notification", version=APP_VERSION)
instrument_app(app)

NOTIF_INDEX_KEY = "notif:list"
DLQ_KEY = "notif:dlq"
_mem_state: Dict[str, object] = {}

DUPLICATES_SKIPPED = Counter(
    "crm_duplicate_events_total",
    "Total duplicate events ignored by idempotency check",
    ["service", "topic"],
)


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


async def handle_business_event(topic: str, body: dict) -> Response:
    # Dapr wraps payloads in CloudEvents: extract `data`
    data = body.get("data", body) if isinstance(body, dict) else {}
    event_id = str(data.get("event_id") or body.get("id") or "")

    # Dead Letter Topic demonstration: poison messages fail so Dapr forwards to notifications-dlq
    if data.get("poison") is True:
        log_json("event_poison_rejected", topic=topic, event_id=event_id)
        EVENTS_PROCESSED.labels(APP_ID, topic, "poison_failed").inc()
        return Response(content='{"status":"RETRY"}', status_code=500, media_type="application/json")

    # Idempotency check
    dedup_key = f"notif:processed:{event_id}" if event_id else ""
    if dedup_key and await state_get(dedup_key):
        DUPLICATES_SKIPPED.labels(APP_ID, topic).inc()
        EVENTS_PROCESSED.labels(APP_ID, topic, "duplicate_ignored").inc()
        log_json("event_duplicate_ignored", topic=topic, event_id=event_id)
        return Response(content='{"status":"SUCCESS"}', status_code=200, media_type="application/json")

    notif = {
        "event_id": event_id,
        "topic": topic,
        "summary": data,
        "received_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    if dedup_key:
        await state_set(dedup_key, True)
    notifs: List[dict] = await state_get(NOTIF_INDEX_KEY) or []
    notifs.append(notif)
    await state_set(NOTIF_INDEX_KEY, notifs[-500:])
    EVENTS_PROCESSED.labels(APP_ID, topic, "processed").inc()
    log_json("event_processed", topic=topic, event_id=event_id)
    return Response(content='{"status":"SUCCESS"}', status_code=200, media_type="application/json")


@app.get("/health", tags=["ops"])
def health():
    return {"status": "ok", "service": APP_ID, "version": APP_VERSION}


@app.get("/ready", tags=["ops"])
def ready():
    return {"status": "ready", "service": APP_ID}


@app.post("/events/vente", tags=["dapr-events"])
async def on_vente(request: Request):
    body = await request.json()
    return await handle_business_event("vente.conclue", body)


@app.post("/events/ticket", tags=["dapr-events"])
async def on_ticket(request: Request):
    body = await request.json()
    return await handle_business_event("ticket.cree", body)


@app.post("/events/dlq", tags=["dapr-events"])
async def on_dlq(request: Request):
    body = await request.json()
    data = body.get("data", body) if isinstance(body, dict) else {}
    entry = {
        "event_id": str(data.get("event_id") or body.get("id") or ""),
        "raw": data,
        "dead_lettered_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    dlq: List[dict] = await state_get(DLQ_KEY) or []
    dlq.append(entry)
    await state_set(DLQ_KEY, dlq[-200:])
    EVENTS_PROCESSED.labels(APP_ID, "notifications-dlq", "dlq_stored").inc()
    log_json("event_dlq_stored", event_id=entry["event_id"])
    return {"status": "SUCCESS"}


@app.get("/notifications", tags=["notifications"])
async def list_notifications(user: dict = Depends(require_roles(["admin"]))):
    return await state_get(NOTIF_INDEX_KEY) or []


@app.get("/notifications/dlq", tags=["notifications"])
async def list_dlq(user: dict = Depends(require_roles(["admin"]))):
    return await state_get(DLQ_KEY) or []


@app.get("/notifications/stats", tags=["notifications"])
async def stats(user: dict = Depends(require_roles(["admin"]))):
    notifs = await state_get(NOTIF_INDEX_KEY) or []
    dlq = await state_get(DLQ_KEY) or []
    return {"processed_count": len(notifs), "dlq_count": len(dlq)}
