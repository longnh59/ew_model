#!/usr/bin/env bash
# SP-12 Agent 2 (F-94/F-95): Rollback đồng bộ dry-run & apply cho Docker Compose và systemd.
set -euo pipefail

MODE="docker"
DRY_RUN=1
ENV_FILE="deploy/config/.env"
TARGET_VERSION=""
BACKUP_FILE=""

for arg in "$@"; do
  case "$arg" in
    --mode=*) MODE="${arg#*=}" ;;
    --apply) DRY_RUN=0 ;;
    --dry-run) DRY_RUN=1 ;;
    --env-file=*) ENV_FILE="${arg#*=}" ;;
    --target-version=*) TARGET_VERSION="${arg#*=}" ;;
    --backup-file=*) BACKUP_FILE="${arg#*=}" ;;
    -h|--help)
      echo "Usage: $0 [--mode=docker|systemd] [--dry-run|--apply] [--env-file=PATH] [--target-version=VER] [--backup-file=DUMP]"
      exit 0
      ;;
  esac
done

run_step() {
  local label="$1"; shift
  if [[ "$DRY_RUN" == "1" ]]; then
    echo "[DRY-RUN] ${label}: $*"
  else
    echo "[APPLY] ${label}"
    "$@"
  fi
}

echo "=== SP-12 Controlled Rollback (mode=${MODE}, dry_run=${DRY_RUN}) ==="
if [[ "$DRY_RUN" == "0" ]]; then
  # shellcheck disable=SC1090
  set -a; source "$ENV_FILE"; set +a
fi

# 1. Stop services
if [[ "$DRY_RUN" == "1" ]]; then
  run_step "1. Stop services" bash deploy/scripts/stop.sh --mode="$MODE" --dry-run --env-file="$ENV_FILE"
else
  run_step "1. Stop services" bash deploy/scripts/stop.sh --mode="$MODE" --apply --env-file="$ENV_FILE"
fi

# 2. Rollback migration DOWN qua sp12_migration_runner.py (nếu chỉ định --target-version)
if [[ -n "$TARGET_VERSION" ]]; then
  if [[ "$DRY_RUN" == "1" ]]; then
    run_step "2. Rollback migration (${TARGET_VERSION})" python3 datamind_deploy/sp12_migration_runner.py down --migrations-dir deploy/migrations --target-version "$TARGET_VERSION" --dry-run
  else
    run_step "2. Rollback migration (${TARGET_VERSION})" python3 datamind_deploy/sp12_migration_runner.py down --migrations-dir deploy/migrations --target-version "$TARGET_VERSION" --pg-dsn "${DQ_PG_DSN}"
  fi
fi

# 3. Restore verified backup (nếu chỉ định --backup-file)
if [[ -n "$BACKUP_FILE" ]]; then
  if [[ "$DRY_RUN" == "1" ]]; then
    run_step "3. Restore verified backup" bash deploy/scripts/restore.sh --dry-run --env-file="$ENV_FILE" --backup-file="$BACKUP_FILE"
  else
    run_step "3. Restore verified backup" bash deploy/scripts/restore.sh --apply --env-file="$ENV_FILE" --backup-file="$BACKUP_FILE"
  fi
fi

# 4. Restart services & verify readiness
if [[ "$DRY_RUN" == "1" ]]; then
  run_step "4. Start services" bash deploy/scripts/start.sh --mode="$MODE" --dry-run --env-file="$ENV_FILE"
  run_step "5. Health & readiness" bash deploy/monitoring/healthcheck.sh
else
  run_step "4. Start services" bash deploy/scripts/start.sh --mode="$MODE" --apply --env-file="$ENV_FILE"
  run_step "5. Health & readiness" bash deploy/monitoring/healthcheck.sh --live
fi
echo "[OK] Rollback completed (mode=${MODE}, dry_run=${DRY_RUN})."
