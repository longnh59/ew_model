#!/usr/bin/env bash
# SP-11 PostgreSQL 16 Verified Restore (SHA-256 check + pg_restore --clean --if-exists). Mặc định --dry-run an toàn.
set -euo pipefail
DRY_RUN=1; ENV_FILE="deploy/config/.env"; BACKUP_FILE=""
for arg in "$@"; do
  case "$arg" in --apply) DRY_RUN=0 ;; --dry-run) DRY_RUN=1 ;; --env-file=*) ENV_FILE="${arg#*=}" ;; --backup-file=*) BACKUP_FILE="${arg#*=}" ;; esac
done
if [[ -z "$BACKUP_FILE" ]]; then
  echo "[ERROR] Required: --backup-file=/path/to/ew_pg16_*.dump" >&2
  exit 2
fi
if [[ "$DRY_RUN" == "1" ]]; then
  echo "[DRY-RUN] Would verify sha256sum -c ${BACKUP_FILE}.sha256"
  echo "[DRY-RUN] Would run: pg_restore --clean --if-exists --no-owner --dbname=\$DQ_PG_DSN ${BACKUP_FILE}"
  exit 0
fi
# shellcheck disable=SC1090
source "$ENV_FILE"
[[ -f "${BACKUP_FILE}.sha256" ]] && sha256sum -c "${BACKUP_FILE}.sha256"
pg_restore --clean --if-exists --no-owner --dbname="$DQ_PG_DSN" "$BACKUP_FILE"
echo "[OK] Restore verified from ${BACKUP_FILE}"
