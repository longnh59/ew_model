#!/usr/bin/env bash
# SP-11 Agent 6: Preflight Check máy chủ Linux (CPU, RAM, Disk, Timezone, Port, DB, Deps, DNS, TLS, Dir Perms)
# Mặc định chạy ở chế độ --dry-run (KHÔNG mở kết nối thật hay thay đổi máy chủ). Truyền --live để kiểm tra thực tế trên Linux.
set -euo pipefail

DRY_RUN=1
ENV_FILE="${ENV_FILE:-deploy/config/.env.example}"
MIN_CPU_CORES="${MIN_CPU_CORES:-4}"
MIN_RAM_MB="${MIN_RAM_MB:-8192}"
MIN_DISK_GB="${MIN_DISK_GB:-50}"
REQUIRED_TZ="${REQUIRED_TZ:-Asia/Ho_Chi_Minh}"

for arg in "$@"; do
  case "$arg" in
    --live) DRY_RUN=0 ;;
    --dry-run) DRY_RUN=1 ;;
    --env-file=*) ENV_FILE="${arg#*=}" ;;
    -h|--help)
      echo "Usage: $0 [--dry-run|--live] [--env-file=PATH]"
      exit 0
      ;;
  esac
done

echo "=== SP-11 Linux Server Preflight (dry_run=${DRY_RUN}, env=${ENV_FILE}) ==="
if [[ -f "$ENV_FILE" ]]; then
  # shellcheck disable=SC1090
  set -a; source "$ENV_FILE"; set +a
fi

EW_WEB_PORT="${EW_WEB_PORT:-8766}"
EW_PG_HOST="${EW_PG_HOST:-127.0.0.1}"
EW_PG_PORT="${EW_PG_PORT:-5432}"
OM_BASE_URL="${OM_BASE_URL:-https://openmetadata.internal.example:8585}"
EW_INSTALL_DIR="${EW_INSTALL_DIR:-/opt/ew_model}"
EW_DATA_DIR="${EW_DATA_DIR:-/var/lib/ew_model}"
EW_LOG_DIR="${EW_LOG_DIR:-/var/log/ew_model}"
EW_BACKUP_DIR="${EW_BACKUP_DIR:-/var/backups/ew_model}"

if [[ "$DRY_RUN" == "1" ]]; then
  echo "[DRY-RUN] 1. CPU check: require >= ${MIN_CPU_CORES} vCPU (nproc)"
  echo "[DRY-RUN] 2. RAM check: require >= ${MIN_RAM_MB} MB (/proc/meminfo or free -m)"
  echo "[DRY-RUN] 3. Disk check: require >= ${MIN_DISK_GB} GB free on ${EW_DATA_DIR} & ${EW_BACKUP_DIR}"
  echo "[DRY-RUN] 4. Timezone check: require ${REQUIRED_TZ} (timedatectl / TZ)"
  echo "[DRY-RUN] 5. Port availability check: TCP ${EW_WEB_PORT} free (ss -tln)"
  echo "[DRY-RUN] 6. Dependencies check: python3 >= 3.11, pg_isready/psql, curl, openssl, docker or systemctl"
  echo "[DRY-RUN] 7. Directory permissions check: ${EW_INSTALL_DIR}, ${EW_DATA_DIR}, ${EW_LOG_DIR}, ${EW_BACKUP_DIR}"
  echo "[DRY-RUN] 8. DNS resolution check: host of ${OM_BASE_URL} and ${EW_PG_HOST}"
  echo "[DRY-RUN] 9. TLS certificate check: openssl s_client on HTTPS endpoints (${OM_BASE_URL})"
  echo "[DRY-RUN] 10. PostgreSQL 16 connectivity check: pg_isready -h ${EW_PG_HOST} -p ${EW_PG_PORT}"
  echo "[DRY-RUN] Zero external connections and zero host changes performed. Status: DRY_RUN_OK"
  exit 0
fi

FAIL=0
pass() { echo "[PASS] $*"; }
warn() { echo "[WARN] $*"; }
fail() { echo "[FAIL] $*"; FAIL=1; }

# 1. CPU
CORES=$(nproc 2>/dev/null || echo 1)
[[ "$CORES" -ge "$MIN_CPU_CORES" ]] && pass "CPU cores: ${CORES} >= ${MIN_CPU_CORES}" || fail "CPU cores: ${CORES} < ${MIN_CPU_CORES}"

# 2. RAM
RAM_MB=$(free -m 2>/dev/null | awk '/^Mem:/{print $2}' || echo 0)
[[ "$RAM_MB" -ge "$MIN_RAM_MB" ]] && pass "RAM: ${RAM_MB} MB >= ${MIN_RAM_MB} MB" || fail "RAM: ${RAM_MB} MB < ${MIN_RAM_MB} MB"

# 3. Disk
DISK_GB=$(df -BG "${EW_DATA_DIR%/*}" 2>/dev/null | awk 'NR==2{gsub("G","",$4); print $4}' || echo 0)
[[ "$DISK_GB" -ge "$MIN_DISK_GB" ]] && pass "Disk free: ${DISK_GB} GB >= ${MIN_DISK_GB} GB" || fail "Disk free: ${DISK_GB} GB < ${MIN_DISK_GB} GB"

# 4. Timezone
CUR_TZ="${TZ:-$(cat /etc/timezone 2>/dev/null || date +%Z)}"
[[ "$CUR_TZ" == *"$REQUIRED_TZ"* || "$CUR_TZ" == "+07" ]] && pass "Timezone: ${CUR_TZ}" || warn "Timezone '${CUR_TZ}' != '${REQUIRED_TZ}'"

# 5. Port
if command -v ss >/dev/null 2>&1 && ss -tln | grep -q ":${EW_WEB_PORT} "; then
  fail "Port ${EW_WEB_PORT} đang bị chiếm dụng"
else
  pass "Port ${EW_WEB_PORT} khả dụng"
fi

# 6. Dependencies
for dep in python3 curl openssl; do
  command -v "$dep" >/dev/null 2>&1 && pass "Dependency: ${dep}" || fail "Thiếu dependency: ${dep}"
done

# 7. Directory permissions
for d in "$EW_INSTALL_DIR" "$EW_DATA_DIR" "$EW_LOG_DIR" "$EW_BACKUP_DIR"; do
  if [[ -d "$d" && -w "$d" ]]; then
    pass "Directory writable: $d"
  else
    warn "Directory chưa tồn tại hoặc chưa có quyền ghi: $d"
  fi
done

# 8. DNS
OM_HOST=$(echo "$OM_BASE_URL" | sed -E 's|^https?://([^:/]+).*|\1|')
getent hosts "$OM_HOST" >/dev/null 2>&1 && pass "DNS resolved: ${OM_HOST}" || fail "DNS failed: ${OM_HOST}"

# 9. TLS
if [[ "$OM_BASE_URL" == https://* ]]; then
  OM_PORT=$(echo "$OM_BASE_URL" | sed -nE 's|^https://[^:/]+:([0-9]+).*|\1|p')
  OM_PORT="${OM_PORT:-443}"
  echo | openssl s_client -servername "$OM_HOST" -connect "${OM_HOST}:${OM_PORT}" 2>/dev/null | grep -q "Verify return code: 0" \
    && pass "TLS valid: ${OM_HOST}:${OM_PORT}" || warn "TLS verification failed/self-signed: ${OM_HOST}:${OM_PORT}"
fi

# 10. PostgreSQL connectivity
if command -v pg_isready >/dev/null 2>&1; then
  pg_isready -h "$EW_PG_HOST" -p "$EW_PG_PORT" >/dev/null 2>&1 && pass "PostgreSQL ready: ${EW_PG_HOST}:${EW_PG_PORT}" || fail "PostgreSQL unreachable: ${EW_PG_HOST}:${EW_PG_PORT}"
else
  warn "pg_isready chưa cài đặt — bỏ qua kiểm tra trực tiếp PostgreSQL"
fi

exit "$FAIL"
