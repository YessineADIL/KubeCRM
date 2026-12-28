import hashlib
import os
import socket
import time

import httpx
import jwt
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from pydantic import BaseModel

from src.common import (
    APP_ID,
    APP_VERSION,
    DAPR_BASE_URL,
    JWT_ALGORITHM,
    JWT_SECRET,
    forward_headers,
    get_current_user,
    instrument_app,
    require_roles,
)

app = FastAPI(title="CRM API Gateway", version=APP_VERSION)
instrument_app(app)

DEMO_PASSWORD = os.getenv("DEMO_USER_PASSWORD", "ChangeMeDemo2026!")


def _sha256(val: str) -> str:
    return hashlib.sha256(val.encode("utf-8")).hexdigest()


# Accounts loaded from environment-injected secret password (never plaintext committed for prod)
USERS = {
    "admin": {"password_hash": _sha256(os.getenv("ADMIN_PASSWORD", DEMO_PASSWORD)), "role": "admin"},
    "commercial": {"password_hash": _sha256(os.getenv("COMMERCIAL_PASSWORD", DEMO_PASSWORD)), "role": "commercial"},
    "support": {"password_hash": _sha256(os.getenv("SUPPORT_PASSWORD", DEMO_PASSWORD)), "role": "support"},
}


class LoginRequest(BaseModel):
    username: str
    password: str


@app.get("/health", tags=["ops"])
def health():
    return {"status": "ok", "service": APP_ID, "version": APP_VERSION}


@app.get("/ready", tags=["ops"])
def ready():
    return {"status": "ready", "service": APP_ID}


@app.post("/auth/login", tags=["auth"])
def login(payload: LoginRequest):
    user = USERS.get(payload.username)
    if not user or user["password_hash"] != _sha256(payload.password):
        raise HTTPException(status_code=401, detail="Identifiants invalides")
    now = int(time.time())
    token = jwt.encode(
        {"sub": payload.username, "role": user["role"], "iat": now, "exp": now + 3600 * 8},
        JWT_SECRET,
        algorithm=JWT_ALGORITHM,
    )
    return {"access_token": token, "token_type": "bearer", "role": user["role"]}


@app.get("/auth/me", tags=["auth"])
def me(user: dict = Depends(get_current_user)):
    return user


async def proxy_dapr(app_id: str, method_path: str, request: Request) -> Response:
    url = f"{DAPR_BASE_URL}/v1.0/invoke/{app_id}/method/{method_path.lstrip('/')}"
    headers = forward_headers(request)
    headers["Content-Type"] = request.headers.get("content-type", "application/json")
    body = await request.body()
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.request(
                method=request.method,
                url=url,
                headers=headers,
                params=dict(request.query_params),
                content=body if body else None,
            )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail=f"Service '{app_id}' indisponible: {exc}")
    return Response(
        content=r.content,
        status_code=r.status_code,
        media_type=r.headers.get("content-type", "application/json"),
    )


@app.api_route("/api/clients", methods=["GET", "POST"], tags=["gateway"])
@app.api_route("/api/clients/{path:path}", methods=["GET", "PUT", "DELETE"], tags=["gateway"])
async def route_clients(request: Request, path: str = "", user: dict = Depends(get_current_user)):
    target = f"clients/{path}" if path else "clients"
    return await proxy_dapr("clients", target, request)


@app.api_route("/api/audit", methods=["GET"], tags=["gateway"])
async def route_audit(request: Request, user: dict = Depends(require_roles(["admin"]))):
    return await proxy_dapr("clients", "audit", request)


@app.api_route("/api/admin/delay", methods=["POST"], tags=["gateway"])
async def route_delay(request: Request, user: dict = Depends(require_roles(["admin"]))):
    return await proxy_dapr("clients", "admin/delay", request)


@app.api_route("/api/ventes", methods=["GET", "POST"], tags=["gateway"])
@app.api_route("/api/ventes/{path:path}", methods=["GET"], tags=["gateway"])
async def route_ventes(request: Request, path: str = "", user: dict = Depends(get_current_user)):
    target = f"ventes/{path}" if path else "ventes"
    return await proxy_dapr("ventes", target, request)


@app.api_route("/api/tickets", methods=["GET", "POST"], tags=["gateway"])
@app.api_route("/api/tickets/{path:path}", methods=["GET", "PATCH"], tags=["gateway"])
async def route_tickets(request: Request, path: str = "", user: dict = Depends(get_current_user)):
    target = f"tickets/{path}" if path else "tickets"
    return await proxy_dapr("support", target, request)


@app.api_route("/api/notifications", methods=["GET"], tags=["gateway"])
@app.api_route("/api/notifications/{path:path}", methods=["GET"], tags=["gateway"])
async def route_notifications(request: Request, path: str = "", user: dict = Depends(require_roles(["admin"]))):
    target = f"notifications/{path}" if path else "notifications"
    return await proxy_dapr("notification", target, request)


@app.api_route("/api/bonus-audit/{path:path}", methods=["GET"], tags=["gateway"])
async def route_bonus_audit(request: Request, path: str = "health", user: dict = Depends(require_roles(["admin"]))):
    return await proxy_dapr("nouveau-audit", path, request)


@app.get("/debug/dns", tags=["ops"])
def debug_dns(
    host: str = Query(default="ventes.crm.svc.cluster.local"),
    user: dict = Depends(require_roles(["admin"])),
):
    try:
        ip = socket.gethostbyname(host)
        return {"host": host, "resolved_ip": ip, "status": "ok"}
    except socket.gaierror as exc:
        raise HTTPException(status_code=502, detail=f"DNS resolution failed for {host}: {exc}")
