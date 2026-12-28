# -*- coding: utf-8 -*-
"""Démonstration API propre pour l'enregistrement vidéo (JWT, RBAC, sync/async, idempotence, DLQ, audit).

Usage :
    .\\.venv\\Scripts\\python.exe scripts/demo-api-check.py
    $env:CRM_DEMO_PASSWORD = "votre_mot_de_passe"  # si personnalisé à l'installation
"""
import os
import time
import uuid
import httpx

BASE_URL = os.getenv("CRM_BASE_URL", "http://127.0.0.1:8000")
HOST_HEADER = os.getenv("CRM_HOST_HEADER", "crm.local")
DEMO_PASS = os.getenv("CRM_DEMO_PASSWORD", "CrmDemo2026!")


def title(msg):
    print("\n" + "=" * 78)
    print("  " + msg)
    print("=" * 78)


def show(label, resp, expect=None):
    ok = "" if expect is None else ("   [OK]" if resp.status_code == expect else f"   [ATTENDU {expect}]")
    try:
        body = resp.json()
        excerpt = str(body)[:150]
    except Exception:
        excerpt = resp.text[:150]
    print(f"  {label:<52} -> HTTP {resp.status_code}{ok}")
    if excerpt and resp.status_code != 204:
        print(f"      {excerpt}")


def login(client, username):
    r = client.post("/auth/login", json={"username": username, "password": DEMO_PASS})
    show(f"POST /auth/login ({username})", r, 200)
    return r.json()["access_token"]


def main():
    with httpx.Client(base_url=BASE_URL, headers={"Host": HOST_HEADER}, timeout=15.0) as c:
        title("1. SECURITE : refus sans jeton (401) et roles JWT")
        show("GET /api/clients SANS jeton", c.get("/api/clients"), 401)
        tok_admin = login(c, "admin")
        tok_support = login(c, "support")
        ha = {"Authorization": f"Bearer {tok_admin}"}
        hs = {"Authorization": f"Bearer {tok_support}"}
        show("GET /auth/me (admin)", c.get("/auth/me", headers=ha), 200)
        show("POST /api/ventes avec role 'support' (RBAC)",
             c.post("/api/ventes", json={"client_id": "x", "montant": 1, "produit": "x"}, headers=hs), 403)

        title("2. FLUX SYNCHRONE : creation client + vente (outbox -> pub/sub)")
        rc = c.post("/api/clients", json={
            "nom": "Societe Demo Video", "email": "demo@crm.example.com", "entreprise": "DemoSA"
        }, headers=ha)
        show("POST /api/clients", rc, 201)
        cid = rc.json()["id"]
        print("      -> client_id =", cid)
        show("POST /api/ventes (appel Dapr synchrone vers clients)", c.post("/api/ventes", json={
            "client_id": cid, "montant": 499.9, "produit": "Pack Pro"
        }, headers=ha), 201)

        title("3. FLUX ASYNCHRONE : idempotence et Dead Letter Topic")
        evt_id = f"demo-dup-{uuid.uuid4().hex[:6]}"
        ticket = {"client_id": cid, "sujet": "Test idempotence", "event_id": evt_id}
        show("POST /api/tickets (1er envoi, event_id=" + evt_id + ")", c.post("/api/tickets", json=ticket, headers=ha), 201)
        show("POST /api/tickets (2e envoi, MEME event_id)", c.post("/api/tickets", json=ticket, headers=ha), 201)
        show("POST /api/tickets (message 'poison' -> DLQ)", c.post("/api/tickets", json={
            "client_id": cid, "sujet": "Message poison", "event_id": f"poison-{uuid.uuid4().hex[:6]}", "poison": True
        }, headers=ha), 201)
        print("      -> attente du traitement asynchrone (3 s) ...")
        time.sleep(3)
        rn = c.get("/api/notifications", headers=ha)
        matches = [n for n in rn.json() if n.get("event_id") == evt_id]
        print(f"  Notifications pour {evt_id} : {len(matches)} (attendu 1 -> idempotence active)")
        show("GET /api/notifications/stats", c.get("/api/notifications/stats", headers=ha), 200)
        show("GET /api/notifications/dlq", c.get("/api/notifications/dlq", headers=ha), 200)
        show("GET /api/audit (journal d'actions, admin)", c.get("/api/audit", headers=ha), 200)

        title("4. RESOLUTION DNS INTERNE (CoreDNS)")
        show("GET /debug/dns?host=ventes.crm.svc.cluster.local",
             c.get("/debug/dns", params={"host": "ventes.crm.svc.cluster.local"}, headers=ha), 200)
        print("\n  Toutes les verifications API sont terminees.")


if __name__ == "__main__":
    main()
