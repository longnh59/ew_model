#!/usr/bin/env bash
# SP-11 Status Check (Docker Compose hoặc systemd + healthz/readyz). Mặc định --dry-run an toàn.
set -euo pipefail
MODE="docker"; DRY_RUN=1; ENV_FILE="deploy/config/.env"
for arg in "$@"; do
  case "$arg" in --mode=*) MODE="${arg#*=}" ;; --live) DRY_RUN=0 ;; --dry-run) DRY_RUN=1 ;; --env-file=*) ENV_FILE="${arg#*=}" ;; esac
done
if [[ "$DRY_RUN" == "1" ]]; then
  echo "[DRY-RUN] Would check service status (${MODE}) and probe /healthz + /readyz"
  exit 0
fi
if [[ "$MODE" == "docker" ]]; then
  docker compose -f deploy/docker/docker-compose.yml --env-file "$ENV_FILE" ps
else
  systemctl status --no-pager ew-web.service ew-scheduler.service ew-outbox-worker.service
fi
bash deploy/monitoring/healthcheck.sh --live
