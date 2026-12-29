#!/usr/bin/env bash
set -euo pipefail

# Idempotent DEV bootstrap for Multi-Storage Demo Pack on ew-platform-dev-01.
# Run as user `ewops` (no sudo required).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
EW_DOCKER_DIR="${REPO_ROOT}/deploy/docker"
DEMO_ENV="${SCRIPT_DIR}/.env.demo"
SQLITE_DIR="${REPO_ROOT}/demo_sqlite"
DAYS="${DEMO_DAYS:-90}"

echo "=== [1/6] Prepare .env.demo (chmod 600) & sqlite directory ==="
mkdir -p "${SQLITE_DIR}"
if [[ ! -f "${DEMO_ENV}" ]]; then
  umask 077
  cat > "${DEMO_ENV}" <<EOF
DEMO_PG_ADMIN_PASS=$(openssl rand -hex 18)
DEMO_PG_RO_PASS=$(openssl rand -hex 18)
DEMO_MYSQL_ROOT_PASS=$(openssl rand -hex 18)
DEMO_MYSQL_RO_PASS=$(openssl rand -hex 18)
DEMO_CH_ADMIN_PASS=$(openssl rand -hex 18)
DEMO_CH_RO_PASS=$(openssl rand -hex 18)
DEMO_MINIO_USER=demo_minio_admin
DEMO_MINIO_PASS=$(openssl rand -hex 18)
EOF
  chmod 600 "${DEMO_ENV}"
  echo "Created ${DEMO_ENV}"
else
  echo "Reusing existing ${DEMO_ENV}"
fi

# Read OM & OIDC settings from EW docker .env without printing secrets
if [[ ! -f "${EW_DOCKER_DIR}/.env" ]]; then
  echo "ERROR: Missing ${EW_DOCKER_DIR}/.env" >&2
  exit 1
fi
set -a
source "${DEMO_ENV}"
source "${EW_DOCKER_DIR}/.env"
set +a

echo "=== [2/6] Start 4 storage engines (localhost-only ports) ==="
cd "${SCRIPT_DIR}"
docker compose --env-file "${DEMO_ENV}" up -d --wait demo_bank_pg demo_ecom_mysql demo_telemetry_ch demo_datalake_minio

echo "=== [3/6] Build demo_seeder & seed ${DAYS} days + real DQ anomalies ==="
if [[ "${SKIP_SEED:-0}" != "1" ]]; then
  docker compose --env-file "${DEMO_ENV}" --profile tools build demo_seeder
  docker compose --env-file "${DEMO_ENV}" --profile tools run --rm \
    demo_seeder python /app/seed_all_sources.py --days "${DAYS}"
else
  echo "Skipping seed (SKIP_SEED=1)"
fi

echo "=== [4/6] Publish metadata, domains, PII tags & 5-hop lineage to OpenMetadata 2.1.2 ==="
docker compose --env-file "${DEMO_ENV}" --profile tools run --rm \
  -e OM_BASE_URL="${OM_BASE_URL}" \
  -e OM_BOT_TOKEN="${OM_BOT_TOKEN}" \
  demo_seeder python /app/ingest_and_enrich_om.py --register-pipelines

echo "=== [5/6] Build base EW image (OM 2.x fixes) + multi-DB overlay & restart EW Model ==="
cd "${EW_DOCKER_DIR}"
export EW_GIT_SHA="$(git -C "${EW_DOCKER_DIR}" rev-parse HEAD 2>/dev/null || true)" EW_GIT_BRANCH="$(git -C "${EW_DOCKER_DIR}" rev-parse --abbrev-ref HEAD 2>/dev/null || true)"
docker compose --env-file "${EW_DOCKER_DIR}/.env" -f compose.dev.yml -f compose.override.yml build web
docker build -t ew-model-dev-multidb:local -f "${SCRIPT_DIR}/Dockerfile.ew-multidb" "${SCRIPT_DIR}"
docker compose \
  --env-file "${EW_DOCKER_DIR}/.env" \
  --env-file "${DEMO_ENV}" \
  -f compose.dev.yml \
  -f compose.override.yml \
  -f "${SCRIPT_DIR}/compose.ew-multidb.yml" \
  up -d --force-recreate web scheduler outbox

echo "Waiting for EW /readyz..."
for i in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8766/readyz >/dev/null 2>&1; then
    break
  fi
  sleep 2
done

echo "=== [6/6] Sync OpenMetadata -> EW, register 4 read-only DBs, create & run starter monitors ==="
cd "${SCRIPT_DIR}"
docker compose --env-file "${DEMO_ENV}" --profile tools run --rm \
  -e EW_API_URL="http://web:8766" \
  -e DQ_OIDC_ISSUER="${DQ_OIDC_ISSUER}" \
  -e DQ_OIDC_AUDIENCE="${DQ_OIDC_AUDIENCE}" \
  -e DQ_OIDC_HS256_SECRET="${DQ_OIDC_HS256_SECRET}" \
  demo_seeder python /app/sync_to_ew.py

echo ""
echo "=== DONE! Demo Multi-Storage Platform is ready ==="
echo "  OpenMetadata 2.1.2 : https://127.0.0.1:8443  (or via SSH tunnel)"
echo "  DGNAmetadata Portal: https://127.0.0.1:3443"
echo "  EW Model Workspace : https://127.0.0.1:8743"
echo "  MinIO Console      : http://127.0.0.1:9003   (SSH tunnel: -L 9003:127.0.0.1:9003)"
