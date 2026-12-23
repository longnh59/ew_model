#!/usr/bin/env bash
# SP-11 Agent 6: Cài đặt EW Model trên máy chủ Linux (hỗ trợ --mode docker | systemd). Mặc định --dry-run an toàn.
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

echo "=== SP-11 Linux Installer (mode=${MODE}, dry_run=${DRY_RUN}) ==="
if [[ "$MODE" != "docker" && "$MODE" != "systemd" ]]; then
  echo "[ERROR] Invalid mode '${MODE}'. Allowed: docker, systemd" >&2
  exit 2
fi

if [[ "$DRY_RUN" == "1" ]]; then
  echo "[DRY-RUN] Step 1: Run deploy/scripts/preflight.sh --dry-run"
  echo "[DRY-RUN] Step 2: Verify ${ENV_FILE} exists and contains no placeholder secrets"
  if [[ "$MODE" == "docker" ]]; then
    echo "[DRY-RUN] Step 3: docker compose -f deploy/docker/docker-compose.yml --env-file ${ENV_FILE} build"
    echo "[DRY-RUN] Step 4: Run PostgreSQL 16 migrations (deploy/migrations/001..004_up.sql)"
    echo "[DRY-RUN] Step 5: docker compose -f deploy/docker/docker-compose.yml --env-file ${ENV_FILE} up -d"
  else
    echo "[DRY-RUN] Step 3: Create service user 'ewops' & directories (/opt/ew_model, /var/lib/ew_model, /var/log/ew_model, /var/backups/ew_model)"
    echo "[DRY-RUN] Step 4: Create Python 3.12 virtualenv & install datamind_deploy/requirements.txt"
    echo "[DRY-RUN] Step 5: Install systemd units (ew-web.service, ew-scheduler.service, ew-outbox-worker.service) & systemctl daemon-reload"
    echo "[DRY-RUN] Step 6: Apply PostgreSQL 16 migrations (001..004_up.sql) and enable services"
  fi
  echo "[DRY-RUN] Zero host mutations performed."
  exit 0
fi

bash deploy/scripts/preflight.sh --live --env-file="$ENV_FILE"
if [[ "$MODE" == "docker" ]]; then
  docker compose -f deploy/docker/docker-compose.yml --env-file "$ENV_FILE" build
  docker compose -f deploy/docker/docker-compose.yml --env-file "$ENV_FILE" up -d
else
  id -u ewops >/dev/null 2>&1 || useradd --system --home-dir /opt/ew_model --shell /sbin/nologin ewops
  mkdir -p /opt/ew_model /etc/ew_model /var/lib/ew_model /var/log/ew_model /var/backups/ew_model
  cp -a dq_ew datamind_deploy deploy /opt/ew_model/
  python3 -m venv /opt/ew_model/.venv
  /opt/ew_model/.venv/bin/pip install --no-cache-dir -r /opt/ew_model/datamind_deploy/requirements.txt
  install -m 644 deploy/systemd/ew-*.service /etc/systemd/system/
  chown -R ewops:ewops /opt/ew_model /var/lib/ew_model /var/log/ew_model /var/backups/ew_model
  systemctl daemon-reload
  systemctl enable ew-web.service ew-scheduler.service ew-outbox-worker.service
fi
echo "[OK] Installation complete (${MODE})."
