#!/usr/bin/env bash
# SP-12 Agent 2 (F-94/F-95): Cài đặt đồng bộ dry-run & apply (Docker Compose hoặc Linux systemd).
set -euo pipefail

MODE="docker"
DRY_RUN=1
ENV_FILE="deploy/config/.env"

for arg in "$@"; do
  case "$arg" in
    --mode=*) MODE="${arg#*=}" ;;
    --apply) DRY_RUN=0 ;;
    --dry-run) DRY_RUN=1 ;;
    --env-file=*) ENV_FILE="${arg#*=}" ;;
    -h|--help)
      echo "Usage: $0 [--mode=docker|systemd] [--dry-run|--apply] [--env-file=PATH]"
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

echo "=== SP-12 Linux Installer (mode=${MODE}, dry_run=${DRY_RUN}, env=${ENV_FILE}) ==="

# Bước 1: Preflight
if [[ "$DRY_RUN" == "1" ]]; then
  run_step "1. Preflight" bash deploy/scripts/preflight.sh --dry-run --env-file="$ENV_FILE"
else
  run_step "1. Preflight" bash deploy/scripts/preflight.sh --live --env-file="$ENV_FILE"
  # shellcheck disable=SC1090
  set -a; source "$ENV_FILE"; set +a
  export EW_GIT_SHA="$(git rev-parse HEAD 2>/dev/null || true)" EW_GIT_BRANCH="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || true)"
fi

# Bước 2: Deploy runtime (Docker hoặc systemd)
if [[ "$MODE" == "docker" ]]; then
  run_step "2. Build Docker images" docker compose -f deploy/docker/docker-compose.yml --env-file "$ENV_FILE" build
  run_step "3. Start PostgreSQL 16" docker compose -f deploy/docker/docker-compose.yml --env-file "$ENV_FILE" up -d postgres
else
  run_step "2. Provision ewops user & directories" bash -c 'id -u ewops >/dev/null 2>&1 || useradd --system --home-dir /opt/ew_model --shell /sbin/nologin ewops; mkdir -p /opt/ew_model /etc/ew_model /var/lib/ew_model /var/log/ew_model /var/backups/ew_model'
  run_step "3. Copy release & install virtualenv" bash -c 'cp -a dq_ew datamind_deploy deploy /opt/ew_model/ && python3 -m venv /opt/ew_model/.venv && /opt/ew_model/.venv/bin/pip install --no-cache-dir -r /opt/ew_model/datamind_deploy/requirements.txt && install -m 644 deploy/systemd/ew-*.service /etc/systemd/system/ && chown -R ewops:ewops /opt/ew_model /var/lib/ew_model /var/log/ew_model /var/backups/ew_model && systemctl daemon-reload && systemctl enable ew-web.service ew-scheduler.service ew-outbox-worker.service'
fi

# Bước 4: Áp dụng migration qua sp12_migration_runner.py (checksum + advisory lock + history)
if [[ "$DRY_RUN" == "1" ]]; then
  run_step "4. Apply PostgreSQL migrations (up)" python3 datamind_deploy/sp12_migration_runner.py up --migrations-dir deploy/migrations --dry-run
else
  run_step "4. Apply PostgreSQL migrations (up)" python3 datamind_deploy/sp12_migration_runner.py up --migrations-dir deploy/migrations --pg-dsn "${DQ_PG_DSN}"
fi

# Bước 5: Start services
if [[ "$DRY_RUN" == "1" ]]; then
  run_step "5. Start stack (${MODE})" bash deploy/scripts/start.sh --mode="$MODE" --dry-run --env-file="$ENV_FILE"
  run_step "6. Health & role readiness" bash deploy/monitoring/healthcheck.sh
else
  run_step "5. Start stack (${MODE})" bash deploy/scripts/start.sh --mode="$MODE" --apply --env-file="$ENV_FILE"
  run_step "6. Web health & readiness" bash deploy/monitoring/healthcheck.sh --live
  run_step "6b. Scheduler readiness" python3 datamind_deploy/sp07_worker_cli.py --role scheduler --production-mode --readiness-check
  run_step "6c. Outbox-worker readiness" python3 datamind_deploy/sp07_worker_cli.py --role outbox-worker --production-mode --readiness-check
fi
echo "[OK] Installer finished (mode=${MODE}, dry_run=${DRY_RUN})."
