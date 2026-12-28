# KubeCRM — Plateforme CRM résiliente sur Kubernetes & Dapr

> Mini-projet d'**Administration des Réseaux et Services** : plateforme CRM distribuée, sécurisée et supervisée, déployée sur Kubernetes (`k3d`) avec **Dapr**, **Python 3.11 / FastAPI**, **PostgreSQL**, **Redis Streams**, **Prometheus**, **Grafana** et **Zipkin**.

## Objectifs couverts

| Axe | Réalisation |
| :--- | :--- |
| **Réseau** | Ingress Traefik HTTPS (`crm.local`), services ClusterIP, DNS interne CoreDNS, `NetworkPolicy` en *default-deny* + allowlists |
| **Administration de services** | `start/stop/scale`, scaling `0 → 2`, rolling update / rollback, ajout de service à chaud, probes `/health` & `/ready`, sauvegarde + test de restauration PostgreSQL |
| **Sécurité** | mTLS Dapr, `accessControl` inter-services, JWT + RBAC (3 rôles), RBAC Kubernetes, secrets générés hors Git, journal d'audit |
| **Supervision** | Prometheus (3 règles d'alerte), Grafana provisionné, Zipkin (traçage distribué), logs JSON corrélés, métriques `/metrics` |
| **Résilience** | Synchrone vs asynchrone, timeout / retry / circuit breaker Dapr, outbox, idempotence, DLQ, campagne de chaos avec MTTF / MTTR / MTBF |

## Démarrage rapide

Prérequis : Docker, `kubectl`, `k3d`, `dapr`, Helm, Git Bash ou WSL2.

```powershell
# Windows PowerShell
.\scripts\install.ps1
```

```bash
# Git Bash / WSL2
bash scripts/install.sh
```

L'installation déploie le cluster k3d (1 serveur + 2 agents), Dapr, les 6 microservices, la base PostgreSQL, Redis et la pile de supervision, puis génère les secrets **hors Git**.

## Accès aux services

- **API Gateway & Swagger UI** : `https://localhost:8443/docs` (en-tête `Host: crm.local`, certificat TLS auto-signé)
- **Prometheus** : `kubectl port-forward -n monitoring svc/prometheus 9090:9090` → `http://localhost:9090/alerts`
- **Grafana** : `kubectl port-forward -n monitoring svc/grafana 3000:3000` → `http://localhost:3000`
- **Zipkin** : `kubectl port-forward -n monitoring svc/zipkin 9411:9411` → `http://localhost:9411`

## Comptes de démonstration (rôles JWT)

| Utilisateur | Rôle | Mot de passe |
| :--- | :--- | :--- |
| `admin` | `admin` | `DEMO_USER_PASSWORD` (généré hors Git par `install.sh`, défaut de démo `CrmDemo2026!`) |
| `commercial` | `commercial` | idem |
| `support` | `support` | idem |

> Ces identifiants sont **uniquement destinés à la démonstration** et ne doivent pas être utilisés en production.

## Exploitation

```bash
bash scripts/start.sh 2          # Démarrer / répliquer
bash scripts/stop.sh             # Arrêter proprement (scale=0)
bash scripts/scale.sh ventes 2   # Scaler avec contrôle kubectl top pods
bash scripts/backup.sh           # Sauvegarde PostgreSQL + test de restauration
bash scripts/chaos-test.sh       # 4 scénarios de panne (1 puis 2 réplicas) + MTTF/MTBF/MTTR
```

## Tests & résultats

```bash
.venv/Scripts/python.exe -m pytest tests/api/test_e2e.py -v   # 5/5 E2E
.venv/Scripts/python.exe tests/charge/benchmark.py            # comparatif synchrone / asynchrone
```

- **S1 — suppression d'un pod `ventes`** : reprise `10,96 s` (1 réplica) → `0,93 s` (2 réplicas), **gain ×11,8**
- **S2 — arrêt de `clients`** : `503` sur l'appel synchrone (couplage fort assumé)
- **S3 — arrêt de `notification`** : rattrapage asynchrone via Redis Streams (~18 s)
- **S4 — latence injectée de 5 s** : timeout 2 s, retries et disjoncteur Dapr actifs
- **Chaos** : MTTR `11,24 s`, MTTF `88,76 s` *(artificiel : pannes provoquées)*, MTBF `100 s` — mesures détaillées dans [`tests/pannes/results.csv`](tests/pannes/results.csv) et [`tests/pannes/summary.json`](tests/pannes/summary.json)

## Documentation

- [Cahier des charges & matrice de conformité](docs/cahier-des-charges.md)
- [Architecture technique](docs/architecture.md)
- [Guide d'exploitation & maintenance](docs/guide-exploitation.md)
- [Rapport final](docs/rapport/rapport-final.md)

## Structure du dépôt

```text
├── dapr/          # configs Dapr (mTLS, accessControl, resiliency, pub/sub, state)
├── k8s/           # namespaces, deployments, services, ingress, réseau, RBAC, data
├── monitoring/    # Prometheus, Grafana, Zipkin
├── scripts/       # installation, exploitation, sauvegarde, tests de chaos
├── services/      # 6 microservices FastAPI + Dockerfiles + tests unitaires
├── tests/         # E2E, benchmark de charge, campagne de chaos + résultats
└── docs/          # cahier des charges, architecture, exploitation, rapport final
```
