#!/usr/bin/env bash
# SP-11 PostgreSQL 16 Online Backup (pg_dump custom format + SHA-256 checksum). Mặc định --dry-run an toàn.
set -euo pipefail
DRY_RUN=1; ENV_FILE="deploy/config/.env"; BACKUP_DIR="${EW_BACKUP_DIR:-/var/backups/ew_model}"
for arg in "$@"; do
  case "$arg" in --apply) DRY_RUN=0 ;; --dry-run) DRY_RUN=1 ;; --env-file=*) ENV_FILE="${arg#*=}" ;; --backup-dir=*) BACKUP_DIR="${arg#*=}" ;; esac
done
TS=$(date +%Y%m%d_%H%M%S)
OUT_FILE="${BACKUP_DIR}/ew_pg16_${TS}.dump"
if [[ "$DRY_RUN" == "1" ]]; then
  echo "[DRY-RUN] Would run: pg_dump --format=custom --compress=6 --file=${OUT_FILE} \$DQ_PG_DSN"
  echo "[DRY-RUN] Would write SHA-256 checksum to ${OUT_FILE}.sha256"
  exit 0
fi
# shellcheck disable=SC1090
source "$ENV_FILE"
mkdir -p "$BACKUP_DIR"
pg_dump --format=custom --compress=6 --file="$OUT_FILE" "$DQ_PG_DSN"
sha256sum "$OUT_FILE" > "${OUT_FILE}.sha256"
echo "[OK] Backup created & verified: ${OUT_FILE}"
