#!/usr/bin/env bash
# Nghiệm thu SP-24 trên máy chủ DEV. Cách dùng: bash sp24.sh <pha> [tham số]
#   provision  cấp lại 6 tài khoản kiểm thử (đặt lại vai trò, đội, miền trong OpenMetadata); không động tới CSDL EW
#   demo       chuẩn bị buổi demo: dữ liệu sạch, tài khoản ghi ew_fix (mật khẩu nhập tay), sinh dòng trùng khóa; chạy lại được
#   full-load | full-check | full-fix | full-clean   26 bảng có lineage và 32 lỗi mẫu, xem mô tả trong sp26_full_cases.py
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
[[ "$PHASE" == demo || -n "${OM_ADMIN_PASSWORD:-}" ]] || { read -r -s -p "Mật khẩu admin@open-metadata.org: " OM_ADMIN_PASSWORD; echo; }
if [[ "$PHASE" == demo && -z "${DEMO_FIX_PASSWORD:-}" ]]; then read -r -s -p "Đặt mật khẩu cho tài khoản ghi ew_fix (ít nhất 8 ký tự, dùng lại ở bước khai báo job): " DEMO_FIX_PASSWORD; echo; fi
export DEMO_FIX_PASSWORD="${DEMO_FIX_PASSWORD:-}" DEMO_USER_PASSWORD OM_ADMIN_PASSWORD="${OM_ADMIN_PASSWORD:-}" OM_ADMIN_EMAIL="${OM_ADMIN_EMAIL:-admin@open-metadata.org}"
mkdir -p "$OUT"
if [[ "$PHASE" == provision ]]; then CMD=(python /src/provision_om_accounts.py); elif [[ "$PHASE" == full-* ]]; then CMD=(python -u /src/sp26_full_cases.py "$PHASE" "$@"); else CMD=(python -u /src/sp24_acceptance.py "$PHASE" "$@"); fi
docker compose --env-file .env.demo --profile tools run --rm --no-deps -T -v "$PWD:/src:ro" -v "$OUT:/out" \
  -e OM_BASE_URL -e OM_ADMIN_EMAIL -e OM_ADMIN_PASSWORD -e DEMO_USER_PASSWORD -e DEMO_FIX_PASSWORD -e SP24_OUT=/out \
  demo_seeder "${CMD[@]}"
