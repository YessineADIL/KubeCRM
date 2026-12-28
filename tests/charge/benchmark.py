"""
Benchmark comparatif Synchrone (POST /api/ventes -> invoke clients) vs Asynchrone (POST /api/tickets -> pub/sub).
Usage:
  python tests/charge/benchmark.py
"""
import asyncio
import os
import statistics
import time
import httpx

BASE_URL = os.getenv("CRM_BASE_URL", "https://127.0.0.1:8443")
HOST_HEADER = os.getenv("CRM_HOST_HEADER", "crm.local")
DEMO_PASS = os.getenv("CRM_DEMO_PASSWORD", "CrmDemo2026!")
REQUESTS_COUNT = int(os.getenv("BENCH_REQUESTS", "30"))
CONCURRENCY = int(os.getenv("BENCH_CONCURRENCY", "5"))


async def run_batch(client: httpx.AsyncClient, path: str, payload: dict, headers: dict):
    sem = asyncio.Semaphore(CONCURRENCY)
    latencies = []
    errors = 0

    async def one():
        nonlocal errors
        async with sem:
            t0 = time.perf_counter()
            try:
                r = await client.post(path, json=payload, headers=headers)
                if r.status_code >= 400:
                    errors += 1
            except httpx.HTTPError:
                errors += 1
            latencies.append((time.perf_counter() - t0) * 1000)

    await asyncio.gather(*(one() for _ in range(REQUESTS_COUNT)))
    latencies.sort()
    p50 = statistics.median(latencies)
    p95 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))]
    p99 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.99))]
    return {
        "requests": REQUESTS_COUNT,
        "errors": errors,
        "p50_ms": round(p50, 2),
        "p95_ms": round(p95, 2),
        "p99_ms": round(p99, 2),
        "avg_ms": round(statistics.mean(latencies), 2),
    }


async def main():
    async with httpx.AsyncClient(
        base_url=BASE_URL, headers={"Host": HOST_HEADER}, verify=False, timeout=20.0
    ) as client:
        tok = (await client.post("/auth/login", json={"username": "admin", "password": DEMO_PASS})).json()["access_token"]
        headers = {"Authorization": f"Bearer {tok}"}

        c_resp = await client.post(
            "/api/clients",
            json={"nom": "Client Bench", "email": "bench@crm.example.com", "entreprise": "BenchSA"},
            headers=headers,
        )
        cid = c_resp.json()["id"]

        sync_res = await run_batch(
            client, "/api/ventes", {"client_id": cid, "montant": 120.0, "produit": "Bench"}, headers
        )
        async_res = await run_batch(
            client, "/api/tickets", {"client_id": cid, "sujet": "Bench async", "priorite": "normale"}, headers
        )

        print("=== COMPARATIF SYNCHRONE vs ASYNCHRONE ===")
        print(f"Synchrone (ventes->clients) : {sync_res}")
        print(f"Asynchrone (support->pubsub): {async_res}")


if __name__ == "__main__":
    asyncio.run(main())
