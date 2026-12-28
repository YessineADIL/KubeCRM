#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
echo "=== Lancement des 4 scénarios de chaos (1 puis 2 réplicas) ==="
python "$ROOT_DIR/tests/pannes/chaos_runner.py" "$@"
