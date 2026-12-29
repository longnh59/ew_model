#!/usr/bin/env bash
set -euo pipefail

# Wipes ONLY EW Model's Postgres database volume (`ew-dev_data`),
# provisions 6 role-based OpenMetadata accounts (shared across OM / DGNA / EW),
# rebuilds EW Model with Email+Password login, and starts a clean empty EW instance.
#
# Does NOT touch OpenMetadata, DGNAmetadata, or the 4 demo source databases.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
EW_DOCKER_DIR="${REPO_ROOT}/deploy/docker"
DEMO_ENV="${SCRIPT_DIR}/.env.demo"
ACCOUNTS_FILE="${SCRIPT_DIR}/.demo_accounts.txt"
SQLITE_DIR="${REPO_ROOT}/demo_sqlite"

if [[ ! -f "${EW_DOCKER_DIR}/.env" || ! -f "${DEMO_ENV}" ]]; then
  echo "ERROR: Missing ${EW_DOCKER_DIR}/.env or ${DEMO_ENV}" >&2
  exit 1
fi

set -a
source "${DEMO_ENV}"
source "${EW_DOCKER_DIR}/.env"
set +a

if [[ -z "${OM_ADMIN_PASSWORD:-}" ]]; then
  read -r -s -p "Nhap mat khau hien tai cua admin@open-metadata.org roi bam Enter: " OM_ADMIN_PASSWORD
  echo ""
fi
if [[ -z "${OM_ADMIN_PASSWORD}" ]]; then
  echo "ERROR: OM_ADMIN_PASSWORD is required to provision OpenMetadata accounts." >&2
  exit 1
fi

if [[ -z "${DEMO_USER_PASSWORD:-}" ]]; then
  DEMO_USER_PASSWORD="Demo@$(openssl rand -hex 4)!"
fi
export OM_ADMIN_PASSWORD DEMO_USER_PASSWORD

echo "=== [1/5] Rebuild demo_seeder & provision 6 OpenMetadata role accounts ==="
cd "${SCRIPT_DIR}"
docker compose --env-file "${DEMO_ENV}" --profile tools build demo_seeder
docker compose --env-file "${DEMO_ENV}" --profile tools run --rm \
  -e OM_BASE_URL="${OM_BASE_URL}" \
  -e OM_ADMIN_EMAIL="admin@open-metadata.org" \
  -e OM_ADMIN_PASSWORD="${OM_ADMIN_PASSWORD}" \
  -e DEMO_USER_PASSWORD="${DEMO_USER_PASSWORD}" \
  demo_seeder python /app/provision_om_accounts.py

echo "=== [2/5] Reset ONLY EW Model PostgreSQL volume (ew-dev_data) ==="
cd "${EW_DOCKER_DIR}"
docker compose --env-file "${EW_DOCKER_DIR}/.env" --env-file "${DEMO_ENV}" \
  -f compose.dev.yml -f compose.override.yml -f "${SCRIPT_DIR}/compose.ew-multidb.yml" \
  stop web scheduler outbox postgres || true
docker compose --env-file "${EW_DOCKER_DIR}/.env" --env-file "${DEMO_ENV}" \
  -f compose.dev.yml -f compose.override.yml -f "${SCRIPT_DIR}/compose.ew-multidb.yml" \
  rm -f postgres || true
docker volume rm -f ew-dev_data || true

echo "=== [3/5] Rebuild EW images with Email+Password OpenMetadata login ==="
export EW_GIT_SHA="$(git -C "${EW_DOCKER_DIR}" rev-parse HEAD 2>/dev/null || true)" EW_GIT_BRANCH="$(git -C "${EW_DOCKER_DIR}" rev-parse --abbrev-ref HEAD 2>/dev/null || true)"
docker compose --env-file "${EW_DOCKER_DIR}/.env" -f compose.dev.yml -f compose.override.yml build web
docker build -t ew-model-dev-multidb:local -f "${SCRIPT_DIR}/Dockerfile.ew-multidb" "${SCRIPT_DIR}"

echo "=== [4/5] Start clean empty EW Model stack ==="
chmod 755 "${SQLITE_DIR}" 2>/dev/null || true
docker compose --env-file "${EW_DOCKER_DIR}/.env" --env-file "${DEMO_ENV}" \
  -f compose.dev.yml -f compose.override.yml -f "${SCRIPT_DIR}/compose.ew-multidb.yml" \
  up -d --force-recreate postgres web scheduler outbox

echo "Waiting for EW /readyz..."
for i in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8766/readyz >/dev/null 2>&1; then
    break
  fi
  sleep 2
done

echo "=== [5/5] Save accounts file (chmod 600) & smoke-test Email+Password login ==="
umask 077
cat > "${ACCOUNTS_FILE}" <<EOF
# Shared OpenMetadata / DGNAmetadata / EW Model Accounts (chmod 600)
# URLs (via SSH tunnel):
#   EW Model           : https://127.0.0.1:8743
#   DGNAmetadata Portal: https://127.0.0.1:3443
#   OpenMetadata 2.1.2 : https://127.0.0.1:8443

admin@open-metadata.org   | Administrator      | * (All)                         | (mat khau admin hien tai cua ban)
de.bank@datamind.local    | Data Engineer      | Banking                         | ${DEMO_USER_PASSWORD}
de.ecom@datamind.local    | Data Engineer      | Ecommerce                       | ${DEMO_USER_PASSWORD}
ops.digital@datamind.local| Data Platform Ops  | Digital                         | ${DEMO_USER_PASSWORD}
steward.fin@datamind.local| Data Steward       | Finance, Banking                | ${DEMO_USER_PASSWORD}
owner.exec@datamind.local | Data Owner         | Banking, Ecommerce, Digital, Finance | ${DEMO_USER_PASSWORD}
manager.biz@datamind.local| Manager (Read-only)| Banking, Ecommerce, Digital, Finance | ${DEMO_USER_PASSWORD}
EOF
chmod 600 "${ACCOUNTS_FILE}"

echo "--- Smoke-test EW POST /api/v2/auth/login (de.bank@datamind.local) ---"
curl -s -X POST -H "Content-Type: application/json" \
  -d "{\"email\":\"de.bank@datamind.local\",\"password\":\"${DEMO_USER_PASSWORD}\"}" \
  http://127.0.0.1:8766/api/v2/auth/login | jq '{status_code, user: {user_id: .user.user_id, role: .user.role, domains: .user.domains}, error}'

echo ""
echo "=== DANH SACH TAI KHOAN (luu tai ${ACCOUNTS_FILE}) ==="
cat "${ACCOUNTS_FILE}"
echo ""
echo "=== XAC NHAN EW DB SACH ==="
curl -s http://127.0.0.1:8766/readyz | jq '{ready, om_connected: .health.components.om_rest_catalog_connected, db_connections_count: .health.components.db_connections_count}'
