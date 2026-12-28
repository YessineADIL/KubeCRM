"""
Tests E2E API & Sécurité sur le cluster k3d CRM-Dapr.
Usage:
  CRM_BASE_URL=https://crm.local:8443 CRM_DEMO_PASSWORD=CrmDemo2026! pytest tests/api/test_e2e.py -v
"""
import os
import time
import uuid
import httpx

BASE_URL = os.getenv("CRM_BASE_URL", "https://127.0.0.1:8443")
HOST_HEADER = os.getenv("CRM_HOST_HEADER", "crm.local")
DEMO_PASS = os.getenv("CRM_DEMO_PASSWORD", "CrmDemo2026!")


def _client():
    return httpx.Client(base_url=BASE_URL, headers={"Host": HOST_HEADER}, verify=False, timeout=15.0)


def _login(username: str) -> str:
    with _client() as c:
        r = c.post("/auth/login", json={"username": username, "password": DEMO_PASS})
        assert r.status_code == 200, f"Login failed: {r.status_code} {r.text}"
        return r.json()["access_token"]


def test_health_gateway():
    with _client() as c:
        r = c.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"


def test_auth_refused_without_jwt():
    with _client() as c:
        r = c.get("/api/clients")
        assert r.status_code == 401


def test_rbac_support_cannot_create_vente():
    tok_support = _login("support")
    with _client() as c:
        r = c.post(
            "/api/ventes",
            json={"client_id": "any", "montant": 100.0, "produit": "Licence"},
            headers={"Authorization": f"Bearer {tok_support}"},
        )
        assert r.status_code == 403


def test_dns_resolution():
    tok_admin = _login("admin")
    with _client() as c:
        r = c.get(
            "/debug/dns",
            params={"host": "ventes.crm.svc.cluster.local"},
            headers={"Authorization": f"Bearer {tok_admin}"},
        )
        assert r.status_code == 200
        assert r.json()["status"] == "ok"


def test_sync_and_async_flow_with_idempotency():
    tok_admin = _login("admin")
    headers = {"Authorization": f"Bearer {tok_admin}"}
    with _client() as c:
        # 1. Create client
        rc = c.post(
            "/api/clients",
            json={"nom": "Société Test", "email": "test@crm.example.com", "entreprise": "TestCorp"},
            headers=headers,
        )
        assert rc.status_code == 201
        cid = rc.json()["id"]

        # 2. Create vente (sync invocation -> clients + outbox/pubsub -> notification)
        rv = c.post(
            "/api/ventes",
            json={"client_id": cid, "montant": 499.9, "produit": "Pack Pro"},
            headers=headers,
        )
        assert rv.status_code == 201

        # 3. Create ticket twice with same event_id (idempotency check)
        evt_id = f"dup-{uuid.uuid4().hex[:8]}"
        for _ in range(2):
            rt = c.post(
                "/api/tickets",
                json={"client_id": cid, "sujet": "Test doublon", "event_id": evt_id},
                headers=headers,
            )
            assert rt.status_code == 201

        time.sleep(3)
        rn = c.get("/api/notifications", headers=headers)
        assert rn.status_code == 200
        matches = [n for n in rn.json() if n.get("event_id") == evt_id]
        assert len(matches) == 1, f"Attendu 1 notification (idempotence), reçu {len(matches)}"
