#!/usr/bin/env bash
set -euo pipefail
echo "=== Arrêt propre des microservices CRM (scale=0) ==="
for svc in gateway clients ventes support notification; do
  kubectl scale "deploy/${svc}" --replicas=0 -n crm
done
kubectl get pods -n crm
