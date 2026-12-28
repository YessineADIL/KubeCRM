import json
import logging
import os
import time
from typing import Iterable, Optional

import jwt
from fastapi import Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

APP_ID = os.getenv("APP_ID", "crm-service")
APP_VERSION = os.getenv("APP_VERSION", "v1")
JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-secret-change-in-k8s")
JWT_ALGORITHM = "HS256"
AUTH_ENABLED = os.getenv("AUTH_ENABLED", "true").lower() == "true"
DAPR_HTTP_PORT = os.getenv("DAPR_HTTP_PORT", "3500")
DAPR_BASE_URL = f"http://127.0.0.1:{DAPR_HTTP_PORT}"
STATE_STORE = os.getenv("STATE_STORE_NAME", "statestore")
PUBSUB_NAME = os.getenv("PUBSUB_NAME", "pubsub")

# Structured JSON logger
logger = logging.getLogger(APP_ID)
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(os.getenv("LOG_LEVEL", "INFO"))


def log_json(event: str, **kwargs) -> None:
    payload = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "service": APP_ID,
        "version": APP_VERSION,
        "event": event,
        **kwargs,
    }
    logger.info(json.dumps(payload, ensure_ascii=False))


# Prometheus metrics
REQUEST_COUNT = Counter(
    "crm_http_requests_total",
    "Total HTTP requests",
    ["service", "method", "path", "status"],
)
REQUEST_LATENCY = Histogram(
    "crm_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["service", "method", "path"],
)
EVENTS_PROCESSED = Counter(
    "crm_events_processed_total",
    "Total Pub/Sub events processed",
    ["service", "topic", "outcome"],
)

bearer_scheme = HTTPBearer(auto_error=False)


def instrument_app(app) -> None:
    @app.middleware("http")
    async def metrics_middleware(request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        elapsed = time.perf_counter() - start
        path = request.url.path
        if path not in ("/metrics", "/health", "/ready"):
            REQUEST_COUNT.labels(APP_ID, request.method, path, str(response.status_code)).inc()
            REQUEST_LATENCY.labels(APP_ID, request.method, path).observe(elapsed)
            log_json(
                "http_request",
                method=request.method,
                path=path,
                status=response.status_code,
                latency_ms=round(elapsed * 1000, 2),
                traceparent=request.headers.get("traceparent", ""),
            )
        return response

    @app.get("/metrics", tags=["ops"])
    def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail=f"Jeton JWT invalide: {exc}")


def get_current_user(
    request: Request,
    creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> dict:
    if not AUTH_ENABLED:
        return {"sub": "dev-user", "role": "admin"}
    if creds is None or not creds.credentials:
        raise HTTPException(status_code=401, detail="Jeton JWT manquant")
    return decode_token(creds.credentials)


def require_roles(allowed_roles: Iterable[str]):
    allowed = set(allowed_roles)

    def _checker(user: dict = Depends(get_current_user)) -> dict:
        role = user.get("role", "")
        if role not in allowed:
            raise HTTPException(
                status_code=403,
                detail=f"Rôle '{role}' non autorisé. Requis: {sorted(allowed)}",
            )
        return user

    return _checker


def forward_headers(request: Request) -> dict:
    headers = {}
    for h in ("authorization", "traceparent", "tracestate"):
        val = request.headers.get(h)
        if val:
            headers[h] = val
    return headers
