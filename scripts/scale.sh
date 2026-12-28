#!/usr/bin/env bash
set -euo pipefail
SERVICE="${1:?Usage: ./scale.sh <service> <replicas>}"
REPLICAS="${2:?Usage: ./scale.sh <service> <replicas>}"

echo "=== Vérification ressources actuelles ==="
kubectl top pods -n crm || true
echo "=== Scaling deploy/${SERVICE} -> ${REPLICAS} réplica(s) ==="
kubectl scale "deploy/${SERVICE}" --replicas="$REPLICAS" -n crm
kubectl rollout status "deploy/${SERVICE}" -n crm --timeout=120s
kubectl get pods -n crm -l "app=${SERVICE}"
