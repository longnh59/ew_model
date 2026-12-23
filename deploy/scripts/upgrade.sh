#!/usr/bin/env bash
# SP-11 Safe Upgrade (Backup -> Stop workers -> Apply PG migrations -> Start -> Healthcheck). Mặc định --dry-run an toàn.
set -euo pipefail
MODE="docker"; DRY_RUN=1; ENV_FILE="deploy/config/.env"
for arg in "$@"; do
  case "$arg" in --mode=*) MODE="${arg#*=}" ;; --apply) DRY_RUN=0 ;; --dry-run) DRY_RUN=1 ;; --env-file=*) ENV_FILE="${arg#*=}" ;; esac
done
if [[ "$DRY_RUN" == "1" ]]; then
  echo "[DRY-RUN] Upgrade plan (${MODE}):"
  echo "  1. bash deploy/scripts/backup.sh --apply --env-file=${ENV_FILE}"
  echo "  2. Stop ew-scheduler & ew-outbox-worker cleanly"
  echo "  3. Apply idempotent PG16 migrations (deploy/migrations/*_up.sql)"
  echo "  4. Rebuild/restart stack & verify /healthz + /readyz"
  exit 0
fi
bash deploy/scripts/backup.sh --apply --env-file="$ENV_FILE"
# shellcheck disable=SC1090
source "$ENV_FILE"
for f in deploy/migrations/*_up.sql; do
  psql "$DQ_PG_DSN" -v ON_ERROR_STOP=1 -f "$f"
done
bash deploy/scripts/start.sh --mode="$MODE" --apply --env-file="$ENV_FILE"
bash deploy/monitoring/healthcheck.sh --live
