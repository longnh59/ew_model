#!/usr/bin/env bash
# SP-11 Health & Readiness Probe Script (an toàn, chỉ đọc)
set -euo pipefail

EW_URL="${EW_URL:-http://127.0.0.1:8766}"
DRY_RUN="${DRY_RUN:-1}"

if [[ "${1:-}" == "--live" ]]; then
  DRY_RUN=0
fi

if [[ "$DRY_RUN" == "1" ]]; then
  echo "[DRY-RUN] Would probe: ${EW_URL}/healthz and ${EW_URL}/readyz"
  exit 0
fi

curl -fsS --max-time 5 "${EW_URL}/healthz"
echo ""
curl -fsS --max-time 5 "${EW_URL}/readyz"
echo ""
