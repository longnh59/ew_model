#!/usr/bin/env bash
# Nghiệm thu SP-24 trên máy chủ DEV. Cách dùng: bash sp24.sh <pha> [tham số]
#   provision  cấp lại 6 tài khoản kiểm thử (đặt lại vai trò, đội, miền trong OpenMetadata); không động tới CSDL EW
#   accounts | prep | run | ai | watch | clean   xem mô tả trong sp24_acceptance.py
# Mật khẩu 6 tài khoản đọc từ .demo_accounts.txt, mật khẩu quản trị nhập tay; cả hai không in ra và không ghi vào tham số lệnh.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
PHASE="${1:?Thiếu tên pha}"; shift
OUT="${SP24_OUT_DIR:-$PWD/../../runs/sp24}"
[[ -f .env.demo && -f ../docker/.env && -f .demo_accounts.txt ]] || { echo "Thiếu .env.demo, ../docker/.env hoặc .demo_accounts.txt" >&2; exit 1; }
set -a; source .env.demo; source ../docker/.env; set +a
DEMO_USER_PASSWORD="$(awk -F'|' '$1 ~ /^de\.bank@/ {gsub(/^[ \t]+|[ \t\r]+$/, "", $4); print $4; exit}' .demo_accounts.txt)"
[[ -n "$DEMO_USER_PASSWORD" ]] || { echo "Không đọc được mật khẩu trong .demo_accounts.txt" >&2; exit 1; }
[[ -n "${OM_ADMIN_PASSWORD:-}" ]] || { read -r -s -p "Mật khẩu admin@open-metadata.org: " OM_ADMIN_PASSWORD; echo; }
export DEMO_USER_PASSWORD OM_ADMIN_PASSWORD OM_ADMIN_EMAIL="${OM_ADMIN_EMAIL:-admin@open-metadata.org}"
mkdir -p "$OUT"
if [[ "$PHASE" == provision ]]; then CMD=(python /src/provision_om_accounts.py); else CMD=(python -u /src/sp24_acceptance.py "$PHASE" "$@"); fi
docker compose --env-file .env.demo --profile tools run --rm --no-deps -T -v "$PWD:/src:ro" -v "$OUT:/out" \
  -e OM_BASE_URL -e OM_ADMIN_EMAIL -e OM_ADMIN_PASSWORD -e DEMO_USER_PASSWORD -e SP24_OUT=/out \
  demo_seeder "${CMD[@]}"
