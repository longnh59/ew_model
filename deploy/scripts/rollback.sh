#!/usr/bin/env bash
# SP-11 Safe Rollback (Stop -> Rollback target migration -> Restore backup if specified -> Start). Mặc định --dry-run an toàn.
set -euo pipefail
MODE="docker"; DRY_RUN=1; ENV_FILE="deploy/config/.env"; MIGRATION_DOWN=""; BACKUP_FILE=""
for arg in "$@"; do
  case "$arg" in
    --mode=*) MODE="${arg#*=}" ;;
    --apply) DRY_RUN=0 ;;
    --dry-run) DRY_RUN=1 ;;
    --env-file=*) ENV_FILE="${arg#*=}" ;;
    --migration-down=*) MIGRATION_DOWN="${arg#*=}" ;;
    --backup-file=*) BACKUP_FILE="${arg#*=}" ;;
  esac
done
if [[ "$DRY_RUN" == "1" ]]; then
  echo "[DRY-RUN] Rollback plan (${MODE}):"
  echo "  1. Stop stack (${MODE})"
  [[ -n "$MIGRATION_DOWN" ]] && echo "  2. Run down migration: ${MIGRATION_DOWN}"
  [[ -n "$BACKUP_FILE" ]] && echo "  3. Restore verified backup: ${BACKUP_FILE}"
  echo "  4. Restart previous release & run healthcheck"
  exit 0
fi
# shellcheck disable=SC1090
source "$ENV_FILE"
bash deploy/scripts/stop.sh --mode="$MODE" --apply --env-file="$ENV_FILE"
if [[ -n "$MIGRATION_DOWN" ]]; then
  psql "$DQ_PG_DSN" -v ON_ERROR_STOP=1 -f "$MIGRATION_DOWN"
fi
if [[ -n "$BACKUP_FILE" ]]; then
  bash deploy/scripts/restore.sh --apply --env-file="$ENV_FILE" --backup-file="$BACKUP_FILE"
fi
bash deploy/scripts/start.sh --mode="$MODE" --apply --env-file="$ENV_FILE"
bash deploy/monitoring/healthcheck.sh --live
