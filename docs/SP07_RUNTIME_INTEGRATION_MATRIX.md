# SP-07 — Ma Trận Đánh Giá Tích Hợp Runtime (Phase 0 Integration Review)

**Thời điểm rà soát:** 2026-12-23
**Base commit đã rà soát trực tiếp trên mã nguồn:** `0088c1a01f04f72db3fca1292760d211871acde7` (`feat/sp06-om-real-execution`)
**Nguyên tắc đánh giá:** Không đánh dấu `CONNECTED` chỉ vì đã có class/hàm hoặc unit test độc lập; chỉ đánh dấu `CONNECTED` khi đã nối thật vào chuỗi `startup -> HTTP/Worker runtime -> persistence -> UI`.

---

## 1. Ma Trận Chức Năng Thực Tế Tại Base Commit SP-06 (`0088c1a`)

| Thành phần & Vị trí (`file:line`) | Đã có mã (`IMPLEMENTED`) | Nối vào runtime (`CONNECTED`) | Đã kiểm thử (`TESTED`) | Đang dùng giả lập (`MOCK`) | Bị chặn hạ tầng (`BLOCKED`) | Khoảng trống cần nối trong SP-07 |
|---|---|---|---|---|---|---|
| **`om_workspace_server.py:473-506`** (`main()` startup) | Có | **CHƯA nối đủ** | Unit + Browser | Demo IAM mặc định | Không | `main()` chưa khởi tạo `OpenMetadataRestIamCatalog` + `StdlibOIDCVerifier` khi bật `--production-mode`/`OM_BASE_URL`; chưa khởi động scheduler/outbox worker; thiếu `/readyz`, `/metrics` và route Configuration Center |
| **`om_spm05_service.py:285-338`** (`SPM05OperatorService`) | Có | Một phần | 295 test nền | Fixture 50 bảng khi demo | Không | Nhận `rest_iam_catalog` qua tham số nhưng chưa có `sync_openmetadata()` runtime cập nhật lại `fixture`/`lineage`/`iam`; chưa có Monitoring Scheduler sinh sự cố động từ thay đổi CSDL; `remeasure_incident` mới đọc 5 bảng SQLite cố định |
| **`om_rest_iam_catalog.py:210-548`** (`OpenMetadataRestIamCatalog` & `StdlibOIDCVerifier`) | Có | **CHƯA nối vào `main()`** | Loopback HTTP (`test_sp06_iam_catalog`) | Loopback OM HTTP | OM DEV & IdP RS256 JWKS thật | Thiếu đồng bộ `pipelines` & `dashboards`, thiếu đồng bộ tăng dần (`updatedAfter`), retry backoff và TTL cache; cần nối vào startup và API `/api/v2/openmetadata/sync` |
| **`openmetadata_adapter.py:24-241`** (`OpenMetadataAdapter`) | Có | **CHƯA nối vào Workspace runtime** | Unit + Loopback | Loopback OM HTTP | OM DEV thật | Thiếu `fetch_pipelines`, `fetch_dashboards`, cơ chế retry/backoff khi OM quá tải (429/5xx) |
| **`sp06_data_collector.py:345-755`** (`ReadOnlyMetricCollector`) | Có | Đã nối `remeasure_incident` & `preview_monitor_wizard` (5 bảng cố định) | SQLite thật trên đĩa (`test_sp06_collector_business`) | SQLite tổng hợp | 6 DB khác chưa cài cục bộ | Chưa nối `dq_ew/db_adapters.py` 7 dialect; chưa hỗ trợ CRUD kết nối DB, test connection, schema/table discovery và thu thập động theo monitor cấu hình |
| **`dq_ew/db_adapters.py:1-851`** (7 dialect adapters) | Có | **CHƯA nối vào Workspace 8766** (chỉ nối `live_lab`) | Unit test trong `dq_ew` | Dry-run SQL 6 dialect | Driver 6 dialect không có trên máy cục bộ | Cần nối trực tiếp vào `MultiDBConnector` & Configuration Center (chỉ SQLite kiểm chứng thật cục bộ; 6 dialect khác ghi rõ `UNVERIFIED`) |
| **`sp06_ai_gateway.py:161-296`** (`InternalAIGatewayAdapter`) | Có | Đã nối `diagnose_with_ai` (`om_spm05_service.py:1522`) | Loopback HTTP (`test_sp06_ux_ai_ops`) | Loopback / Local fallback | LLM nội bộ thật | Chưa đọc cấu hình động từ Configuration Center; chưa sinh truy vấn kiểm tra chỉ đọc theo dialect (`db_adapters.qid`) gắn kèm trong kết quả AI |
| **`sp06_ops_worker.py:107-144`** (`SP06SchedulerOutboxWorker`) | Có | **CHƯA nối vào `om_workspace_server.py` / `SPM05OperatorService`** | Unit test độc lập (`test_sp06_ux_ai_ops`) | `FakeDeliveryTransport` / `dry_run=True` | SMTP/Webhook/Kafka thật | Chưa có Monitoring Scheduler tự động nối `Scheduler -> Collector -> dq_ew.Engine -> Incident -> Assignment -> Outbox -> Worker` và khôi phục sau restart |
| **`monitor_gov_view.js:1-454`** (Quản trị & Cấu hình) | Một phần (4 tab cơ bản) | Đã nối 4 tab | Browser QA | Demo state | Không | Thiếu Configuration Center đủ 12 phân hệ (OM, DB 7 dialect, IAM mapping, Domain/Asset/Owner, Templates, Detector params, Tier/SLA, Scheduler/Maintenance, Notification/Escalation, AI Gateway, Audit, Config History & Rollback) |
| **`docker-compose.sp06.yml` & `pg_migrations/001_sp06_*.sql`** | Một phần | Chưa tách `scheduler`/`worker` | Kiểm tra cú pháp + Mock PG cursor | Mock cursor | Docker & PG 16 DEV thật | Thiếu service tách biệt `ew-web`, `ew-scheduler`, `ew-worker`; thiếu migration `002_sp07` cho bảng Configuration Center & Scheduler; thiếu tài liệu sizing 100 / 1.000 / 10.000 bảng |

---

## 2. Kết Quả Phân Tích Driver & Môi Trường Cục Bộ

Kiểm tra thực tế bằng Python `3.12.13` trên máy hiện tại:
- `sqlite3`: **CÓ SẴN (`VERIFIED_LOCAL`)** — cho phép thực thi truy vấn chỉ đọc thật, khám phá schema/table thật, thay đổi dữ liệu thật, thu thập/phát hiện/đo lại thật qua `dq_ew.Engine`.
- `duckdb`, `psycopg`, `psycopg2`, `pymysql`, `singlestoredb`, `pyodbc`, `oracledb`, `clickhouse_connect`: **CHƯA CÀI (`UNVERIFIED`)** — hỗ trợ cấu hình đầy đủ, kiểm tra cấu hình, sinh SQL push-down chỉ đọc theo dialect qua `dq_ew/db_adapters.py`, nhưng mọi kết nối thực tới 6 hệ CSDL này được gắn nhãn trung thực `UNVERIFIED` trong SP-07.

---

## 3. Kế Hoạch Nối Runtime Xuyên Suốt Của SP-07

```mermaid
flowchart LR
  OM["OpenMetadata REST & OIDC\n(om_rest_iam_catalog)"] -->|"Sync Users/Teams/Roles/Domains\nTables/Pipelines/Dashboards/Lineage"| SVC["SPM05OperatorService\n(om_spm05_service)"]
  CFG["SP07ConfigCenterStore\n(12 phân hệ + History/Rollback)"] --> SVC
  DB["7-Dialect MultiDBConnector\n(dq_ew/db_adapters)"] --> SCH["SP07MonitoringScheduler\n(Cron/Manual/Rerun + Lock 409)"]
  SCH --> ENG["dq_ew.Engine\n(Lõi phát hiện duy nhất)"]
  ENG -->|"ACTIVE: Incident + Owner\nSHADOW: Shadow Log"| SVC
  SVC --> OB["NotificationDeliveryOutbox\n+ SP06SchedulerOutboxWorker"]
  SVC --> AI["InternalAIGatewayAdapter\n+ Dialect Read-Only SQL + Fallback"]
  SVC --> UI["Operator Workspace UI\n(6 nhóm + Config Center 12 mục)"]
```

Mọi hạng mục trong bảng trên sẽ được nối thật vào luồng runtime và kiểm chứng lại sau khi triển khai SP-07 (cập nhật trạng thái thực tế trong `docs/SP07_E2E_TEST_REPORT.md` và `docs/SP07_RELEASE_DECISION.md`).
