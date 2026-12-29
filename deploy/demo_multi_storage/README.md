# Multi-Storage DEV Demo Pack (`deploy/demo_multi_storage/`)

Gói triển khai demo cô lập cho **`ew-platform-dev-01`** gồm **4 loại lưu trữ thật khác nhau** + **SQLite** (35 bảng/view/bucket, dữ liệu mùa vụ **90 ngày**, **20 kịch bản lỗi DQ thật** ở 7 ngày gần nhất, **lineage xuyên lưu trữ 5 tầng**, **4 Domain**, **PII/Tier tags**, và ca governance thiếu owner / owner inactive).

> **Bảo mật:** Mọi cổng host chỉ bind `127.0.0.1` (không mở ra Internet public). Image production (`deploy/docker/Dockerfile`) và `datamind_deploy/requirements.txt` **giữ nguyên**, các driver MySQL/ClickHouse/DuckDB chỉ nạp qua overlay DEV `Dockerfile.ew-multidb`.

## 1. Kiến trúc nguồn dữ liệu

| Hệ lưu trữ | Service / CSDL | Cổng local (`127.0.0.1`) | User chỉ đọc EW | Số đối tượng |
|---|---|---|---|---|
| **PostgreSQL 16** | `demo_bank_pg` / `bank_dwh` (`raw`, `stg`, `core`, `mart`) | `5435` | `dwh_ro` | 14 bảng/view (12–16 cột ở bảng lõi) |
| **MySQL 8.4** | `demo_ecom_mysql` / `ecom_oltp`, `ecom_mart` | `3307` | `ecom_ro` | 8 bảng/view |
| **ClickHouse 24.8** | `demo_telemetry_ch` / `analytics_olap` | `8123` (HTTP), `9009` | `ch_ro` | 6 bảng/view |
| **RustFS (S3-compatible, thay thế MinIO S3)** | `demo_datalake_minio` (`datalake-raw`, `curated`, `reports`) | `9002` (API), `9003` (UI) | — | 3 bucket (CSV + manifest 90 ngày) |
| **SQLite** | `/opt/ew_model/demo_sqlite/demo_finance_lake.db` | mount `:ro` | file read-only | 4 bảng tài chính |

## 2. Lineage xuyên lưu trữ (5 tầng)

```text
MinIO datalake-raw ──► PG raw.raw_payment_txn ──► stg.stg_payment_enriched ──► core.fct_daily_payment ──► mart.rpt_executive_revenue_daily ──► mart.rpt_sbv_regulatory_summary ──► MinIO datalake-reports
MySQL ecom_oltp.{orders,payments,shipments} ──► ecom_mart.rpt_daily_gmv ──► PG mart.rpt_finance_gl_reconciliation ──► mart.rpt_executive_revenue_daily
ClickHouse analytics_olap.{raw_app_events,raw_api_gateway_logs,raw_sms_otp_delivery} ──► rpt_digital_conversion ──► PG mart.rpt_executive_revenue_daily
```

## 3. Lỗi chất lượng dữ liệu & Governance được cấy sẵn

- **PostgreSQL (`bank_dwh`)**: trễ freshness 6h (`raw_loan_repayment`, cố tình **thiếu owner**), sụt 45% volume (`raw_payment_txn`), NULL spike 18.5% (`national_id`/`phone`), trùng 12% `txn_id`, âm tiền & `currency='XXX'`, `fee_amt > amount`, orphan FK `province_code='99'`, PSI drift `amount`/`channel`, mất trắng tỉnh `HN`, CUSUM drift `email` (0.5% → 5.0%), Silent Failure đối soát `mart.rpt_finance_gl_reconciliation`.
- **MySQL (`ecom_oltp` / `ecom_mart`)**: trùng 10% `order_id`, phí ship âm, thiếu kênh `APP_IOS`, NULL spike `customer_email`, lỗi logic `delivered_at < shipped_at`, lệch GMV vs `paid_amt`.
- **ClickHouse (`analytics_olap`)**: sụt 60% sự kiện iOS, drift NULL `user_id`, spike 5xx & latency (`raw_api_gateway_logs`, cố tình gán **owner inactive**), `otp_delivery_ms < 0` & trễ 4h.
- **MinIO S3**: thiếu phân vùng `dt=D0` ở `datalake-raw/banking/` và dòng CSV lỗi định dạng ở `D-1`.
- **SQLite**: lệch đối soát `nostro_recon_daily` và outlier tỷ giá USD/VND (`treasury_fx_rates`) ở `D0`.

## 4. Khởi chạy 1 lệnh trên `ew-platform-dev-01` (user `ewops`)

```bash
cd /opt/ew_model
git fetch origin feat/dev-multi-storage-demo
git checkout feat/dev-multi-storage-demo
bash deploy/demo_multi_storage/run_demo_setup.sh
```

Script tự động thực hiện đủ 6 bước (idempotent):
1. Sinh `.env.demo` (`chmod 600`) nếu chưa có.
2. Bật 4 container lưu trữ và đợi healthy.
3. Build `demo_seeder` và nạp 90 ngày dữ liệu + tạo user chỉ đọc `dwh_ro`, `ecom_ro`, `ch_ro`.
4. Đẩy metadata, 4 Domains, Teams, Users, Tags (`PII.Sensitive`, `Tier.*`), Lineage 5 tầng và đăng ký Ingestion Pipelines vào OpenMetadata `2.1.2`.
5. Build overlay `ew-model-dev-multidb:local` (thêm `pymysql`, `clickhouse-connect`, `duckdb`) và khởi động lại EW `web`, `scheduler`, `outbox`.
6. Gọi `sync_to_ew.py` đồng bộ OM → EW, đăng ký & test live 4 kết nối chỉ đọc, tạo 10 starter monitors và chạy đo lần đầu.

## 5. Reset / Dọn dẹp hoàn toàn

```bash
cd /opt/ew_model/deploy/demo_multi_storage
docker compose --env-file .env.demo down -v
rm -rf /opt/ew_model/demo_sqlite
```
