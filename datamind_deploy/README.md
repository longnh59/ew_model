# Datamind DEV (`DATAMIND-0019092`) — Bộ triển khai K8s & Tích hợp Production

Thư mục này chứa toàn bộ mã nguồn và cấu hình để triển khai `ew_model` lên cụm hạ tầng **Datamind DEV** (K8s v1.35, PostgreSQL HA `10.0.30.187-188`, Kafka `10.0.10.184-186`, OpenMetadata, Airflow, Envoy Gateway).

## Thành phần
- `pg_store.py`: DDL PostgreSQL (2 schema `config` và `metrics`) + hàm `migrate_config_sqlite_to_pg` đẩy toàn bộ cấu hình từ `config.db` lên PostgreSQL HA.
- `openmetadata_adapter.py`: Triển khai `OpenMetadataAdapter(CatalogAdapter)` đồng bộ bảng, owner, Tier, PII untagged (`MET-27`) và lineage từ `https://dgna-dev-om.aequitas.dev/`.
- `notifiers.py`: Gửi cảnh báo thật qua Webhook Chat (P1/P2), SMTP Email (P3), Kafka (`dq.alerts.out`) và hàm `check_table_blocked` chặn downstream khi có P1.
- `airflow_dags/`: 3 DAG chuẩn triển khai lên Airflow (`https://dgna-dev-airflow.aequitas.dev/`):
  - `dag_dq_ew_k01_k02.py` (hằng ngày `05:00` + cổng chặn P1)
  - `dag_dq_ew_k03_metadata.py` (mỗi giờ phút thứ `05`)
  - `dag_dq_ew_k04_governance.py` (hằng ngày `06:00`)
- `Dockerfile`, `requirements.txt` và `k8s/`:
  - `00-secret.yaml`: Biến môi trường kết nối Postgres HA, OpenMetadata JWT, Kafka, Webhook/SMTP
  - `01-deployment.yaml`: Deployment `dq-ew-api` (2 replicas, namespace `data-governance`, non-root)
  - `02-service-gateway.yaml`: Service + Envoy Gateway `HTTPRoute` (`dgna-dev-dq.aequitas.dev`)
  - `03-networkpolicy.yaml`: Mở egress tới Postgres `10.0.30.187-188:5432`, Kafka `10.0.10.184-186:9092`, OpenSearch `10.0.10.135-137:9200`

## Các bước triển khai nhanh
```bash
# 1. Build & push image lên registry nội bộ
docker build -f datamind_deploy/Dockerfile -t registry.internal.aequitas.dev/data-governance/dq-ew:1.0.0 .
docker push registry.internal.aequitas.dev/data-governance/dq-ew:1.0.0

# 2. Khởi tạo schema & đẩy cấu hình lên PostgreSQL HA (10.0.30.187)
export DQ_PG_DSN="postgresql://dq_ew:<pass>@10.0.30.187:5432/dq_ew"
python -c "import datamind_deploy.pg_store as p; print(p.migrate_config_sqlite_to_pg('live_lab/config.db'))"

# 3. Triển khai K8s manifests (nhớ điền secret thật trong k8s/00-secret.yaml)
kubectl apply -f datamind_deploy/k8s/

# 4. Copy 3 Airflow DAGs vào repo DAGs của Airflow Datamind
cp datamind_deploy/airflow_dags/*.py <airflow-dags-repo>/
```
