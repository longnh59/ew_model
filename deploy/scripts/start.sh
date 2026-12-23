#!/usr/bin/env bash
# SP-11 Start Services (Docker Compose hoặc systemd). Mặc định --dry-run an toàn.
set -euo pipefail
MODE="docker"; DRY_RUN=1; ENV_FILE="deploy/config/.env"
for arg in "$@"; do
  case "$arg" in --mode=*) MODE="${arg#*=}" ;; --apply) DRY_RUN=0 ;; --dry-run) DRY_RUN=1 ;; --env-file=*) ENV_FILE="${arg#*=}" ;; esac
done
if [[ "$DRY_RUN" == "1" ]]; then
  echo "[DRY-RUN] Would start EW Model stack (${MODE}) using ${ENV_FILE}"
  exit 0
fi
if [[ "$MODE" == "docker" ]]; then
  docker compose -f deploy/docker/docker-compose.yml --env-file "$ENV_FILE" up -d
else
  systemctl start ew-web.service ew-scheduler.service ew-outbox-worker.service
fi
