#!/usr/bin/env bash
# SP-06: Khôi phục PostgreSQL từ tệp dump đã xác minh SHA-256.
# Cảnh báo: Chỉ chạy sau khi dừng worker ghi và có xác nhận của quản trị viên CSDL.
set -euo pipefail

if [[ -z "${DQ_PG_DSN:-}" ]]; then
  echo "[ERROR] Chưa cấu hình biến môi trường DQ_PG_DSN" >&2
  exit 2
fi

DUMP_FILE="${1:-}"
if [[ -z "${DUMP_FILE}" || ! -f "${DUMP_FILE}" ]]; then
  echo "Usage: DQ_PG_DSN=... $0 <path_to_dump_file>" >&2
  exit 2
fi

if [[ -f "${DUMP_FILE}.sha256" ]]; then
  sha256sum -c "${DUMP_FILE}.sha256"
else
  echo "[WARN] Không tìm thấy tệp ${DUMP_FILE}.sha256 — hãy xác minh thủ công trước khi chạy trên DEV/PROD" >&2
fi

pg_restore --clean --if-exists --no-owner --no-privileges --dbname="${DQ_PG_DSN}" "${DUMP_FILE}"
echo "[OK] Đã khôi phục PostgreSQL từ ${DUMP_FILE}"
