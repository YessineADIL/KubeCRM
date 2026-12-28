#!/usr/bin/env bash
set -euo pipefail
BACKUP_DIR="${1:-./backups}"
mkdir -p "$BACKUP_DIR"
STAMP="$(date +%Y%m%d_%H%M%S)"
FILE="${BACKUP_DIR}/crm_${STAMP}.sql"

PG_POD="$(kubectl get pod -n crm -l app=postgres -o jsonpath='{.items[0].metadata.name}')"
echo "=== Sauvegarde PostgreSQL depuis ${PG_POD} ==="
kubectl exec -n crm "$PG_POD" -- pg_dump -U crmuser -d crm > "$FILE"
echo "Dump créé: $FILE ($(wc -c < "$FILE") octets)"

echo "=== Test de restauration sur base temporaire crm_restore_test ==="
kubectl exec -n crm "$PG_POD" -- psql -U crmuser -d postgres -c "DROP DATABASE IF EXISTS crm_restore_test;"
kubectl exec -n crm "$PG_POD" -- psql -U crmuser -d postgres -c "CREATE DATABASE crm_restore_test;"
kubectl exec -i -n crm "$PG_POD" -- psql -U crmuser -d crm_restore_test < "$FILE" >/dev/null
COUNT="$(kubectl exec -n crm "$PG_POD" -- psql -U crmuser -d crm_restore_test -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';")"
echo "Restauration OK: ${COUNT} table(s) restaurée(s)."
kubectl exec -n crm "$PG_POD" -- psql -U crmuser -d postgres -c "DROP DATABASE crm_restore_test;"
