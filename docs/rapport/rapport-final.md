# Rapport Final — CRM Cloud Native en Microservices avec Dapr

> *Ce document rassemble les résultats d'exécution, les tableaux comparatifs et les captures rangées dans `docs/rapport/captures/`.*

## 1. Résumé exécutif

Déploiement complet d'un CRM en microservices (**gateway**, **clients**, **ventes**, **support**, **notification** + service additionnel **nouveau-audit**) sur un cluster **k3d** avec **Dapr**, **PostgreSQL**, **Redis**, **Prometheus**, **Grafana** et **Zipkin**.

## 2. Preuves par axe

1. **Administration réseau** : résolution `ventes.crm.svc.cluster.local` validée via CoreDNS ; `NetworkPolicy` default-deny + allowlists DNS/Dapr/Ingress/data/monitoring.
2. **Administration des services** : scaling `0 → 2`, rolling update + `rollout undo`, ajout à chaud de `nouveau-audit`, backup/restore PostgreSQL vérifié.
3. **Sécurité** : TLS Ingress (`crm.local`), JWT + RBAC (`admin`, `commercial`, `support`), Dapr mTLS + `accessControl` (`clients-config`), RBAC K8s moindre privilège, Secrets hors Git.
4. **Supervision** : tableau de bord Grafana provisionné, traces distribuées Zipkin, alerte `CrmServiceDown`.
5. **Disponibilité & résilience** : voir `tests/pannes/results.csv` et `tests/pannes/summary.json`.

## 3. Indicateurs MTTF, MTTR, MTBF et Disponibilité (mesures live)

| Scénario | `replicas=1` | `replicas=2` | Observation |
| :--- | :---: | :---: | :--- |
| **S1 — Delete pod `ventes`** | **10,96 s** | **0,93 s** | Gain **×11,8** en haute disponibilité |
| **S2 — Stop `clients`** | `503` / retour **9,49 s** | `503` / retour **9,73 s** | Couplage temporel synchrone |
| **S3 — Stop `notification`** | rattrapage / **17,61 s** | rattrapage / **18,70 s** | Reprise asynchrone via Redis Streams |
| **S4 — Delay 5s `clients`** | `[503, 503, 503, 503]` | `[0, 503, 503, 503]` | Timeout `2s`, retry & circuit breaker actifs |

- **Fenêtre d'observation** : `600,0 s` (6 pannes, temps d'arrêt total `67,42 s`)
- **MTTR** = `67,42 / 6` = **`11,24 s`**
- **MTTF** = `(600 - 67,42) / 6` = **`88,76 s`**
- **MTBF** = `MTTF + MTTR` = **`100,00 s`**
- **Disponibilité** = `MTTF / (MTTF + MTTR)` = **`88,76 %`**

> **Précision méthodologique** : Les pannes étant provoquées volontairement lors de la campagne de tests de chaos, le **MTTR** mesuré reflète fidèlement le temps de reprise Kubernetes/Dapr, tandis que le **MTTF** obtenu reste **artificiel**.
