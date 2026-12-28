import os
import jwt
from fastapi.testclient import TestClient

os.environ["JWT_SECRET"] = "test-secret"
os.environ["AUTH_ENABLED"] = "true"

from src.main import app  # noqa: E402

client = TestClient(app)


def make_token(role: str = "admin") -> dict:
    tok = jwt.encode({"sub": f"user-{role}", "role": role}, "test-secret", algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


def test_health():
    assert client.get("/health").status_code == 200


def test_idempotency_and_poison_dlq():
    ev = {"data": {"event_id": "evt-001", "sujet": "Test"}}
    r1 = client.post("/events/ticket", json=ev)
    r2 = client.post("/events/ticket", json=ev)
    assert r1.status_code == 200
    assert r2.status_code == 200
    stats = client.get("/notifications/stats", headers=make_token("admin")).json()
    assert stats["processed_count"] == 1

    poison = {"data": {"event_id": "evt-bad", "poison": True}}
    rp = client.post("/events/ticket", json=poison)
    assert rp.status_code == 500
    rd = client.post("/events/dlq", json=poison)
    assert rd.status_code == 200
