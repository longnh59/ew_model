#!/usr/bin/env bash
set -euo pipefail
PORT="${1:-8766}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"
echo "============================================================"
echo " EW Model SP-M05 — OpenMetadata-First Operator Workspace"
echo " URL:    http://127.0.0.1:${PORT}/"
echo " Health: http://127.0.0.1:${PORT}/health"
echo " Press Ctrl+C to stop."
echo "============================================================"
python3 datamind_deploy/om_workspace_server.py --mode spm05 --host 127.0.0.1 --port "${PORT}" --db-dir datamind_deploy/.demo_data
