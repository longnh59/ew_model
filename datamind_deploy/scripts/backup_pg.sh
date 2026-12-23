#!/usr/bin/env bash
# SP-06: Sao lưu PostgreSQL (config, metrics, ops) kèm SHA-256 kiểm tra toàn vẹn.
# Yêu cầu đặt biến môi trường DQ_PG_DSN trước khi chạy; không ghi mật khẩu vào log/CLI.
set -euo pipefail

if [[ -z "${DQ_PG_DSN:-}" ]]; then
  echo "[ERROR] Chưa cấu hình biến môi trường DQ_PG_DSN" >&2
  exit 2
fi

BACKUP_DIR="${1:-/var/backups/dq_ew}"
mkdir -p "${BACKUP_DIR}"
TS="$(date +%Y%m%d_%H%M%S)"
OUT_FILE="${BACKUP_DIR}/dq_ew_pg_${TS}.dump"

pg_dump --format=custom --no-owner --no-privileges --dbname="${DQ_PG_DSN}" --file="${OUT_FILE}"
sha256sum "${OUT_FILE}" > "${OUT_FILE}.sha256"
echo "[OK] Đã tạo bản sao lưu PostgreSQL: ${OUT_FILE} ($(stat -c%s "${OUT_FILE}") bytes)"
