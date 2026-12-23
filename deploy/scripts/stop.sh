#!/usr/bin/env bash
# SP-11 Stop Services (Docker Compose hoặc systemd). Mặc định --dry-run an toàn.
set -euo pipefail
MODE="docker"; DRY_RUN=1; ENV_FILE="deploy/config/.env"
for arg in "$@"; do
  case "$arg" in --mode=*) MODE="${arg#*=}" ;; --apply) DRY_RUN=0 ;; --dry-run) DRY_RUN=1 ;; --env-file=*) ENV_FILE="${arg#*=}" ;; esac
done
if [[ "$DRY_RUN" == "1" ]]; then
  echo "[DRY-RUN] Would stop EW Model stack (${MODE}) gracefully"
  exit 0
fi
if [[ "$MODE" == "docker" ]]; then
  docker compose -f deploy/docker/docker-compose.yml --env-file "$ENV_FILE" down
else
  systemctl stop ew-outbox-worker.service ew-scheduler.service ew-web.service
fi
