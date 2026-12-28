#!/usr/bin/env bash
set -euo pipefail

CLUSTER_NAME="${CLUSTER_NAME:-crm}"
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "=== [1/8] Création du cluster k3d ($CLUSTER_NAME) ==="
if ! k3d cluster list | grep -q "^${CLUSTER_NAME} "; then
  k3d cluster create "$CLUSTER_NAME" \
    --servers 1 --agents 2 \
    -p "8080:80@loadbalancer" \
    -p "8443:443@loadbalancer"
else
  echo "Cluster $CLUSTER_NAME déjà existant."
fi

# Correctif Windows Docker Desktop : remplacer host.docker.internal par 127.0.0.1 si présent
KUBE_SERVER="$(kubectl config view --minify -o jsonpath='{.clusters[0].cluster.server}' 2>/dev/null || true)"
if echo "$KUBE_SERVER" | grep -q "host.docker.internal"; then
  KUBE_PORT="${KUBE_SERVER##*:}"
  kubectl config set-cluster "k3d-${CLUSTER_NAME}" --server="https://127.0.0.1:${KUBE_PORT}" --insecure-skip-tls-verify=true
fi

echo "=== [2/8] Installation de Dapr sur Kubernetes ==="
if ! kubectl get ns dapr-system >/dev/null 2>&1; then
  dapr init -k --wait
else
  echo "Dapr déjà installé."
fi

echo "=== [3/8] Namespaces et Secrets locaux (hors Git) ==="
kubectl apply -f k8s/namespace.yaml

PG_PASS="$(openssl rand -hex 12 2>/dev/null || python -c 'import secrets; print(secrets.token_hex(12))')"
REDIS_PASS="$(openssl rand -hex 12 2>/dev/null || python -c 'import secrets; print(secrets.token_hex(12))')"
JWT_SEC="$(openssl rand -hex 32 2>/dev/null || python -c 'import secrets; print(secrets.token_hex(32))')"
DEMO_PASS="${DEMO_USER_PASSWORD:-CrmDemo2026!}"
GRAFANA_PASS="${GRAFANA_ADMIN_PASSWORD:-CrmGrafana2026!}"

kubectl create secret generic crm-secrets -n crm \
  --from-literal=postgres-password="$PG_PASS" \
  --from-literal=postgres-dsn="host=postgres.crm.svc.cluster.local user=crmuser password=${PG_PASS} port=5432 dbname=crm sslmode=disable" \
  --from-literal=redis-password="$REDIS_PASS" \
  --from-literal=jwt-secret="$JWT_SEC" \
  --from-literal=demo-user-password="$DEMO_PASS" \
  --dry-run=client -o yaml | kubectl apply -f -

kubectl create secret generic grafana-admin -n monitoring \
  --from-literal=password="$GRAFANA_PASS" \
  --dry-run=client -o yaml | kubectl apply -f -

if command -v openssl >/dev/null 2>&1; then
  TMP_DIR=".tls_tmp"
  rm -rf "$TMP_DIR" && mkdir -p "$TMP_DIR"
  MSYS_NO_PATHCONV=1 openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
    -keyout "$TMP_DIR/tls.key" -out "$TMP_DIR/tls.crt" \
    -subj "/CN=crm.local/O=CRM-Dapr" >/dev/null 2>&1
  kubectl create secret tls tls-crm-cert -n crm \
    --cert="$TMP_DIR/tls.crt" --key="$TMP_DIR/tls.key" \
    --dry-run=client -o yaml | kubectl apply -f -
  rm -rf "$TMP_DIR"
fi

echo "=== [4/8] Build et import des images Docker dans k3d ==="
for svc in gateway clients ventes support notification nouveau-audit; do
  docker build -t "crm-${svc}:v1" "services/${svc}"
  k3d image import "crm-${svc}:v1" -c "$CLUSTER_NAME"
done

echo "=== [5/8] Déploiement PostgreSQL & Redis ==="
kubectl apply -f k8s/data/ -R
kubectl rollout status deploy/postgres -n crm --timeout=120s
kubectl rollout status deploy/redis -n crm --timeout=120s

echo "=== [6/8] Déploiement Dapr components, subscriptions, resiliency & configs ==="
kubectl apply -f dapr/components/
kubectl apply -f dapr/subscriptions/
kubectl apply -f dapr/resiliency.yaml
kubectl apply -f dapr/config.yaml

echo "=== [7/8] Déploiement Supervision (Prometheus, Grafana, Zipkin) ==="
kubectl apply -f monitoring/prometheus/
kubectl apply -f monitoring/grafana/
kubectl apply -f monitoring/zipkin/

echo "=== [8/8] Déploiement Sécurité + Services CRM + Ingress ==="
kubectl apply -f k8s/security/rbac.yaml
kubectl apply -f k8s/services/
kubectl apply -f k8s/deployments/gateway.yaml \
              -f k8s/deployments/clients.yaml \
              -f k8s/deployments/ventes.yaml \
              -f k8s/deployments/support.yaml \
              -f k8s/deployments/notification.yaml
kubectl apply -f k8s/ingress.yaml
kubectl apply -f k8s/security/network-policies.yaml

echo "=== Attente de disponibilité des services CRM ==="
for svc in gateway clients ventes support notification; do
  kubectl rollout status "deploy/${svc}" -n crm --timeout=180s
done

echo "Installation terminée !"
echo "DEMO_USER_PASSWORD=${DEMO_PASS}"
echo "GRAFANA_ADMIN_PASSWORD=${GRAFANA_PASS}"
