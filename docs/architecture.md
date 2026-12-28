# Architecture Technique — CRM Dapr

## Composants

- **Gateway (`gateway:8080`)** : authentification JWT (`/auth/login`), routage vers les services métier via Dapr service invocation.
- **Clients (`clients:8080`)** : CRUD clients, journal d'actions (`/audit`), injection de latence pour test de résilience (`/admin/delay`).
- **Ventes (`ventes:8080`)** : appel **synchrone** vers `clients` (protégé par `dapr/resiliency.yaml`), sauvegarde transactionnelle + publication **outbox** `vente.conclue`.
- **Support (`support:8080`)** : gestion des tickets + publication **asynchrone** `ticket.cree`.
- **Notification (`notification:8080`)** : consommation idempotente (`notif:processed:{event_id}`), gestion Dead Letter Topic (`notifications-dlq`).
- **Nouveau-Audit (`nouveau-audit:8080`)** : microservice additionnel démontrant l'ajout à chaud via annotations Dapr.

## Ports

| Composant | Port |
| :--- | :--- |
| Applications FastAPI | `8080` |
| Dapr sidecar HTTP / gRPC | `3500` / `50001` |
| Communication inter-sidecars (mTLS) | `50002` |
| PostgreSQL / Redis | `5432` / `6379` |
| Prometheus / Grafana / Zipkin | `9090` / `3000` / `9411` |

## Comparatif Synchrone vs Asynchrone

| Critère | Synchrone (`ventes → clients`) | Asynchrone (`support/ventes → pubsub → notification`) |
| :--- | :--- | :--- |
| Couplage temporel | Fort (échec immédiat si `clients` down) | Faible (file Redis Streams persiste les messages) |
| Risque typique | Latence cumulée, panne en cascade | Doublons, désordre, cohérence différée |
| Solution Dapr | Timeout `2s`, retry `2`, circuit breaker `>=3` | Idempotence, `deadLetterTopic`, pattern outbox |
