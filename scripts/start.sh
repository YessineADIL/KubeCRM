#!/usr/bin/env bash
set -euo pipefail
REPLICAS="${1:-1}"
echo "=== Démarrage des microservices CRM (replicas=$REPLICAS) ==="
for svc in gateway clients ventes support notification; do
  kubectl scale "deploy/${svc}" --replicas="$REPLICAS" -n crm
done
kubectl get pods -n crm
