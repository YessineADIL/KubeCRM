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
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_unauthorized_without_token():
    r = client.get("/clients")
    assert r.status_code == 401


def test_create_and_get_client():
    r = client.post(
        "/clients",
        json={"nom": "Acme Corp", "email": "contact@acme.example.com", "entreprise": "Acme"},
        headers=make_token("commercial"),
    )
    assert r.status_code == 201
    cid = r.json()["id"]
    r2 = client.get(f"/clients/{cid}", headers=make_token("support"))
    assert r2.status_code == 200
    assert r2.json()["nom"] == "Acme Corp"


def test_forbidden_delete_for_support():
    r = client.delete("/clients/doesnotexist", headers=make_token("support"))
    assert r.status_code == 403
