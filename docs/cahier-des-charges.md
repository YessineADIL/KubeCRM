# Cahier des charges — Synthèse et matrice de conformité

| Axe | Exigence PDF | Implémentation dans ce dépôt | Preuve |
| :--- | :--- | :--- | :--- |
| **1. Administration réseau** | CoreDNS, Ingress → Gateway, ClusterIP, ports standards, NetworkPolicies default-deny + DNS 53 + Dapr CP | `k8s/ingress.yaml`, `k8s/services/`, `k8s/security/network-policies.yaml`, endpoint `/debug/dns` | Résolution DNS OK + flux bloqué |
| **2. Administration services** | Démarrage, arrêt, réplication, ajout service à chaud, update & rollback, requests/limits, backup | `scripts/*.sh`, `k8s/deployments/nouveau-audit.yaml`, `docs/guide-exploitation.md` | Scaling `0→2`, rollout undo, backup/restore |
| **3. Sécurité** | HTTPS, JWT + rôles, journal d'actions, mTLS Dapr, accessControl, RBAC, Secrets hors Git | `dapr/config.yaml`, `k8s/security/rbac.yaml`, `secrets.example.yaml`, `.gitignore` | `401`/`403`, refus Dapr, audit Git |
| **4. Supervision** | Prometheus, Grafana, Zipkin, alertes | `monitoring/prometheus/`, `monitoring/grafana/`, `monitoring/zipkin/` | Dashboard, trace Zipkin, alerte `CrmServiceDown` |
| **5. Disponibilité & résilience** | Sync vs Async, resiliency, idempotence, DLQ, outbox, 4 scénarios chaos, MTTF/MTBF/MTTR | `dapr/resiliency.yaml`, `dapr/subscriptions/`, `dapr/components/statestore.yaml`, `tests/pannes/chaos_runner.py` | `results.csv` & `summary.json` |
