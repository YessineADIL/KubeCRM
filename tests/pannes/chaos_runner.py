"""
Exécuteur automatisé des 4 scénarios de panne du cahier des charges (1 puis 2 réplicas)
et calcul de MTTF, MTTR, MTBF et Disponibilité.

Usage:
  python tests/pannes/chaos_runner.py
Note méthodologique:
  Les pannes étant provoquées volontairement, le MTTR mesuré est représentatif du comportement
  Kubernetes/Dapr, tandis que le MTTF obtenu reste artificiel (à préciser dans le rapport).
"""
import csv
import json
import os
import subprocess
import time
from pathlib import Path
import httpx

BASE_URL = os.getenv("CRM_BASE_URL", "https://127.0.0.1:8443")
HOST_HEADER = os.getenv("CRM_HOST_HEADER", "crm.local")
DEMO_PASS = os.getenv("CRM_DEMO_PASSWORD", "CrmDemo2026!")
OUT_DIR = Path(__file__).parent


def run_cmd(cmd: list[str]) -> str:
    return subprocess.check_output(cmd, text=True, stderr=subprocess.STDOUT).strip()


def probe(path: str, headers: dict, method: str = "GET", json_body=None) -> int:
    try:
        with httpx.Client(base_url=BASE_URL, headers={"Host": HOST_HEADER, **headers}, verify=False, timeout=5.0) as c:
            r = c.request(method, path, json=json_body)
            return r.status_code
    except Exception:
        return 0


def wait_recover(path: str, headers: dict, timeout_s: int = 90) -> float:
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout_s:
        if probe(path, headers) in (200, 201):
            return round(time.perf_counter() - t0, 2)
        time.sleep(0.5)
    return float(timeout_s)


def main():
    with httpx.Client(base_url=BASE_URL, headers={"Host": HOST_HEADER}, verify=False, timeout=10.0) as c:
        tok = c.post("/auth/login", json={"username": "admin", "password": DEMO_PASS}).json()["access_token"]
        headers = {"Authorization": f"Bearer {tok}"}
        cid = c.post(
            "/api/clients",
            json={"nom": "Chaos Client", "email": "chaos@crm.example.com", "entreprise": "ChaosCorp"},
            headers=headers,
        ).json()["id"]

    rows = []
    observation_s = 600.0  # Fenêtre de référence (10 min par campagne)

    for replicas in (1, 2):
        print(f"\n=== Campagne replicas={replicas} ===")
        run_cmd(["kubectl", "scale", "deploy/ventes", f"--replicas={replicas}", "-n", "crm"])
        run_cmd(["kubectl", "rollout", "status", "deploy/ventes", "-n", "crm", "--timeout=120s"])

        # Scénario 1: Supprimer un pod de ventes
        pod = run_cmd(["kubectl", "get", "pod", "-n", "crm", "-l", "app=ventes", "-o", "jsonpath={.items[0].metadata.name}"])
        t0 = time.perf_counter()
        run_cmd(["kubectl", "delete", "pod", pod, "-n", "crm", "--wait=false"])
        downtime_s1 = wait_recover("/api/ventes", headers)
        rows.append({"replicas": replicas, "scenario": "S1_delete_pod_ventes", "mttr_s": downtime_s1, "notes": f"pod={pod}"})
        print(f"  S1 (delete pod ventes) -> récupération: {downtime_s1}s")

        # Scénario 2: Arrêter clients et observer l'effet sur l'appel synchrone ventes
        run_cmd(["kubectl", "scale", "deploy/clients", "--replicas=0", "-n", "crm"])
        time.sleep(3)
        sync_status = probe("/api/ventes", headers, method="POST", json_body={"client_id": cid, "montant": 10.0, "produit": "S2"})
        run_cmd(["kubectl", "scale", "deploy/clients", "--replicas=1", "-n", "crm"])
        t_rec = time.perf_counter()
        run_cmd(["kubectl", "rollout", "status", "deploy/clients", "-n", "crm", "--timeout=120s"])
        downtime_s2 = round(time.perf_counter() - t_rec + 3, 2)
        rows.append({"replicas": replicas, "scenario": "S2_stop_clients_sync", "mttr_s": downtime_s2, "notes": f"http_during_outage={sync_status}"})
        print(f"  S2 (stop clients) -> statut sync pendant panne: {sync_status}, retour: {downtime_s2}s")

        # Scénario 3: Arrêter notification, créer 3 tickets, redémarrer et vérifier rattrapage
        stats_before_resp = httpx.get(f"{BASE_URL}/api/notifications/stats", headers={"Host": HOST_HEADER, **headers}, verify=False, timeout=10.0)
        stats_before = stats_before_resp.json() if stats_before_resp.status_code == 200 else {"processed_count": 0}
        run_cmd(["kubectl", "scale", "deploy/notification", "--replicas=0", "-n", "crm"])
        time.sleep(2)
        for i in range(3):
            probe("/api/tickets", headers, method="POST", json_body={"client_id": cid, "sujet": f"S3-{replicas}-{i}"})
        t_rec = time.perf_counter()
        run_cmd(["kubectl", "scale", "deploy/notification", "--replicas=1", "-n", "crm"])
        run_cmd(["kubectl", "rollout", "status", "deploy/notification", "-n", "crm", "--timeout=120s"])
        time.sleep(6)
        stats_after = {"processed_count": stats_before.get("processed_count", 0)}
        for _ in range(5):
            r_after = httpx.get(f"{BASE_URL}/api/notifications/stats", headers={"Host": HOST_HEADER, **headers}, verify=False, timeout=10.0)
            if r_after.status_code == 200 and "processed_count" in r_after.json():
                stats_after = r_after.json()
                break
            time.sleep(2)
        downtime_s3 = round(time.perf_counter() - t_rec, 2)
        delta = stats_after.get("processed_count", 0) - stats_before.get("processed_count", 0)
        rows.append({"replicas": replicas, "scenario": "S3_stop_notification_async", "mttr_s": downtime_s3, "notes": f"events_replayed={delta}/3"})
        print(f"  S3 (stop notification) -> événements rattrapés: {delta}/3, retour: {downtime_s3}s")

        # Scénario 4: Ralentir clients (5000ms > timeout Dapr 2s)
        probe("/api/admin/delay", headers, method="POST", json_body={"delay_ms": 5000})
        statuses = []
        for _ in range(4):
            statuses.append(probe("/api/ventes", headers, method="POST", json_body={"client_id": cid, "montant": 5.0, "produit": "S4"}))
        probe("/api/admin/delay", headers, method="POST", json_body={"delay_ms": 0})
        rows.append({"replicas": replicas, "scenario": "S4_slow_clients_resiliency", "mttr_s": 0.0, "notes": f"statuses={statuses}"})
        print(f"  S4 (delay 5s clients) -> statuts observés: {statuses}")

    # Calcul des indicateurs globaux
    failures = [r for r in rows if r["mttr_s"] > 0]
    total_downtime = sum(r["mttr_s"] for r in failures)
    nb_pannes = len(failures)
    total_uptime = max(0.0, observation_s - total_downtime)
    mttr = round(total_downtime / nb_pannes, 2) if nb_pannes else 0.0
    mttf = round(total_uptime / nb_pannes, 2) if nb_pannes else observation_s
    mtbf = round(mttf + mttr, 2)
    availability = round((mttf / (mttf + mttr)) * 100, 2) if (mttf + mttr) > 0 else 100.0

    summary = {
        "observation_window_s": observation_s,
        "nb_pannes": nb_pannes,
        "total_downtime_s": round(total_downtime, 2),
        "MTTF_s": mttf,
        "MTTR_s": mttr,
        "MTBF_s": mtbf,
        "availability_pct": availability,
        "methodology_note": "MTTF artificiel car pannes provoquées volontairement.",
        "details": rows,
    }

    with (OUT_DIR / "results.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["replicas", "scenario", "mttr_s", "notes"])
        w.writeheader()
        w.writerows(rows)
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n=== SYNTHÈSE MTTF / MTTR / MTBF ===")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
