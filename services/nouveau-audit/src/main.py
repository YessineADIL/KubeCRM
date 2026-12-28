import time
from typing import List

from fastapi import FastAPI, Request

from src.common import APP_ID, APP_VERSION, instrument_app, log_json

app = FastAPI(title="CRM Service Bonus Audit", version=APP_VERSION)
instrument_app(app)

_received: List[dict] = []


@app.get("/health", tags=["ops"])
def health():
    return {"status": "ok", "service": APP_ID, "version": APP_VERSION, "note": "service ajoute a chaud"}


@app.get("/ready", tags=["ops"])
def ready():
    return {"status": "ready", "service": APP_ID}


@app.get("/summary", tags=["audit"])
def summary():
    return {"count": len(_received), "items": _received[-50:]}


@app.post("/events/audit", tags=["dapr-events"])
async def on_audit_event(request: Request):
    body = await request.json()
    _received.append({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "payload": body})
    log_json("bonus_audit_event", total=len(_received))
    return {"status": "SUCCESS"}
