#!/usr/bin/env bash
# SP-29: OpenMetadata tự chạy ingestion, profiler, test suite; Airflow tự chạy ETL. Cách dùng: bash sp29_om_real.sh <pha>
#   start    tạo bảng, nạp 14 kỳ có một kỳ lỗi, kỳ hôm qua nguồn chưa giao nên job ETL dừng; OpenMetadata đo và ra kết quả
#   recover  nguồn giao bù, chạy lại ETL, OpenMetadata đo lại
#   show     chỉ in kết quả đang có trong OpenMetadata
#   clean    xóa toàn bộ những gì pha start đã tạo
# Không đồng bộ vào Early Warning: bước đó làm trên giao diện. Mật khẩu quản trị nhập tay, không in ra.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
PHASE="${1:-}"
[[ "$PHASE" =~ ^(start|recover|show|clean)$ ]] || { echo "Cách dùng: bash sp29_om_real.sh start | recover | show | clean" >&2; exit 1; }
[[ -f .env.demo && -f ../docker/.env ]] || { echo "Thiếu .env.demo hoặc ../docker/.env" >&2; exit 1; }
AF="${AIRFLOW_CONTAINER:-openmetadata_ingestion}" OM="${OM_SERVER_CONTAINER:-openmetadata_server}"
DAG=/opt/airflow/dags/ew_qa_card.py
docker exec "$AF" test -d /opt/airflow/dags || { echo "Không thấy container Airflow $AF" >&2; exit 1; }
set -a; source .env.demo; source ../docker/.env; set +a
# Tài khoản Airflow mà OpenMetadata đang dùng để đẩy job
export AIRFLOW_USERNAME="${AIRFLOW_USERNAME:-$(docker exec "$OM" printenv AIRFLOW_USERNAME)}" AIRFLOW_PASSWORD="${AIRFLOW_PASSWORD:-$(docker exec "$OM" printenv AIRFLOW_PASSWORD)}"
AIRFLOW_URL="${AIRFLOW_URL:-$(docker exec "$OM" printenv PIPELINE_SERVICE_CLIENT_ENDPOINT)}"; export AIRFLOW_URL
export OM_ADMIN_EMAIL="${OM_ADMIN_EMAIL:-admin@open-metadata.org}"
[[ -n "${OM_ADMIN_PASSWORD:-}" ]] || { read -r -s -p "Mật khẩu $OM_ADMIN_EMAIL: " OM_ADMIN_PASSWORD; echo; }
export OM_ADMIN_PASSWORD
[[ "$PHASE" != start ]] || docker exec -i "$AF" bash -c "cat > $DAG" < airflow/ew_qa_card.py
[[ "$PHASE" != clean ]] || docker exec "$AF" rm -f "$DAG"
docker compose --env-file .env.demo --profile tools run --rm --no-deps -T -v "$PWD:/src:ro" \
  -e OM_BASE_URL -e OM_ADMIN_EMAIL -e OM_ADMIN_PASSWORD -e AIRFLOW_URL -e AIRFLOW_USERNAME -e AIRFLOW_PASSWORD demo_seeder python -u /src/sp29_om_real.py "$PHASE"
