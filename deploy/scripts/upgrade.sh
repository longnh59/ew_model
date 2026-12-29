#!/usr/bin/env bash
# SP-12 Agent 2 (F-95 HIGH): Nâng cấp an toàn 8 bước đồng bộ dry-run & apply cho Docker Compose và systemd.
# 8 bước bắt buộc:
#   1. Preflight
#   2. Backup và xác minh SHA-256 backup
#   3. Stop/drain worker (scheduler & outbox-worker)
#   4. Apply migration (sp12_migration_runner.py)
#   5. Deploy phiên bản mới
#   6. Start service
#   7. Health & readiness (web + scheduler + outbox-worker)
#   8. Rollback có kiểm soát nếu bước 4..7 gặp lỗi
set -euo pipefail

MODE="docker"
DRY_RUN=1
ENV_FILE="deploy/config/.env"
BACKUP_DIR="${EW_BACKUP_DIR:-/var/backups/ew_model}"
ROLLBACK_TARGET_VERSION="${ROLLBACK_TARGET_VERSION:-}"

for arg in "$@"; do
  case "$arg" in
    --mode=*) MODE="${arg#*=}" ;;
    --apply) DRY_RUN=0 ;;
    --dry-run) DRY_RUN=1 ;;
    --env-file=*) ENV_FILE="${arg#*=}" ;;
    --backup-dir=*) BACKUP_DIR="${arg#*=}" ;;
    --rollback-version=*) ROLLBACK_TARGET_VERSION="${arg#*=}" ;;
    -h|--help)
      echo "Usage: $0 [--mode=docker|systemd] [--dry-run|--apply] [--env-file=PATH] [--backup-dir=DIR]"
      exit 0
      ;;
  esac
done

if [[ "$MODE" != "docker" && "$MODE" != "systemd" ]]; then
  echo "[ERROR] Invalid mode '${MODE}'. Allowed: docker, systemd" >&2
  exit 2
fi

run_step() {
  local label="$1"; shift
  if [[ "$DRY_RUN" == "1" ]]; then
    echo "[DRY-RUN] ${label}: $*"
  else
    echo "[APPLY] ${label}"
    "$@"
  fi
}

echo "=== SP-12 Safe 8-Step Upgrade (mode=${MODE}, dry_run=${DRY_RUN}, env=${ENV_FILE}) ==="

# Bước 1: Preflight
if [[ "$DRY_RUN" == "1" ]]; then
  run_step "Step 1/8 Preflight" bash deploy/scripts/preflight.sh --dry-run --env-file="$ENV_FILE"
else
  run_step "Step 1/8 Preflight" bash deploy/scripts/preflight.sh --live --env-file="$ENV_FILE"
  # shellcheck disable=SC1090
  set -a; source "$ENV_FILE"; set +a
  export EW_GIT_SHA="$(git rev-parse HEAD 2>/dev/null || true)" EW_GIT_BRANCH="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || true)"
fi

# Bước 2: Backup & xác minh SHA-256
if [[ "$DRY_RUN" == "1" ]]; then
  run_step "Step 2/8 Backup & verify SHA-256" bash deploy/scripts/backup.sh --dry-run --env-file="$ENV_FILE" --backup-dir="$BACKUP_DIR"
else
  run_step "Step 2/8 Backup & verify SHA-256" bash deploy/scripts/backup.sh --apply --env-file="$ENV_FILE" --backup-dir="$BACKUP_DIR"
  LATEST_BACKUP=$(ls -1t "${BACKUP_DIR}"/ew_pg16_*.dump | head -n 1)
  sha256sum -c "${LATEST_BACKUP}.sha256"
fi

# Thiết lập Bước 8 (Rollback tự động có kiểm soát nếu bước 4..7 thất bại trong chế độ --apply)
on_upgrade_error() {
  echo "[ERROR] Upgrade failed — invoking Step 8/8 controlled rollback!" >&2
  if [[ -n "${LATEST_BACKUP:-}" ]]; then
    bash deploy/scripts/rollback.sh --mode="$MODE" --apply --env-file="$ENV_FILE" --backup-file="$LATEST_BACKUP" ${ROLLBACK_TARGET_VERSION:+--target-version="$ROLLBACK_TARGET_VERSION"} || true
  fi
}
if [[ "$DRY_RUN" == "0" ]]; then
  trap on_upgrade_error ERR
fi

# Bước 3: Stop / drain workers (không cắt ngang giao dịch giữa chừng)
if [[ "$DRY_RUN" == "1" ]]; then
  run_step "Step 3/8 Stop/drain workers" bash deploy/scripts/stop.sh --mode="$MODE" --dry-run --env-file="$ENV_FILE"
else
  run_step "Step 3/8 Stop/drain workers" bash deploy/scripts/stop.sh --mode="$MODE" --apply --env-file="$ENV_FILE"
fi

# Bước 4: Apply migration có version + checksum + advisory lock
if [[ "$DRY_RUN" == "1" ]]; then
  run_step "Step 4/8 Apply migrations" python3 datamind_deploy/sp12_migration_runner.py up --migrations-dir deploy/migrations --dry-run
else
  run_step "Step 4/8 Apply migrations" python3 datamind_deploy/sp12_migration_runner.py up --migrations-dir deploy/migrations --pg-dsn "${DQ_PG_DSN}"
fi

# Bước 5: Deploy phiên bản mới
if [[ "$MODE" == "docker" ]]; then
  run_step "Step 5/8 Deploy new release (docker build)" docker compose -f deploy/docker/docker-compose.yml --env-file "$ENV_FILE" build
else
  run_step "Step 5/8 Deploy new release (systemd sync)" bash -c 'cp -a dq_ew datamind_deploy deploy /opt/ew_model/ && /opt/ew_model/.venv/bin/pip install --no-cache-dir -r /opt/ew_model/datamind_deploy/requirements.txt && install -m 644 deploy/systemd/ew-*.service /etc/systemd/system/ && systemctl daemon-reload'
fi

# Bước 6: Start services
if [[ "$DRY_RUN" == "1" ]]; then
  run_step "Step 6/8 Start services" bash deploy/scripts/start.sh --mode="$MODE" --dry-run --env-file="$ENV_FILE"
else
  run_step "Step 6/8 Start services" bash deploy/scripts/start.sh --mode="$MODE" --apply --env-file="$ENV_FILE"
fi

# Bước 7: Health & Readiness riêng cho web, scheduler và outbox-worker
if [[ "$DRY_RUN" == "1" ]]; then
  run_step "Step 7/8 Web health & readiness" bash deploy/monitoring/healthcheck.sh
  run_step "Step 7b/8 Scheduler readiness" python3 datamind_deploy/sp07_worker_cli.py --role scheduler --production-mode --readiness-check
  run_step "Step 7c/8 Outbox-worker readiness" python3 datamind_deploy/sp07_worker_cli.py --role outbox-worker --production-mode --readiness-check
  echo "[DRY-RUN] Step 8/8 Rollback-on-failure guard armed -> bash deploy/scripts/rollback.sh --mode=${MODE} --apply --env-file=${ENV_FILE} --backup-file=<latest_dump>"
else
  run_step "Step 7/8 Web health & readiness" bash deploy/monitoring/healthcheck.sh --live
  run_step "Step 7b/8 Scheduler readiness" python3 datamind_deploy/sp07_worker_cli.py --role scheduler --production-mode --readiness-check
  run_step "Step 7c/8 Outbox-worker readiness" python3 datamind_deploy/sp07_worker_cli.py --role outbox-worker --production-mode --readiness-check
  trap - ERR
fi
echo "[OK] Upgrade completed (mode=${MODE}, dry_run=${DRY_RUN})."
