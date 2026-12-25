# SP-17 — Nguồn dữ liệu ưu tiên OpenMetadata

Nhánh: `feat/sp17-om-source-import` (dựa trên SP-16 `2114fd970b406c2e2647fc0731a4981a9d36d4c8`).

## 1. Kiến trúc & Dữ liệu

Module chính: [`datamind_deploy/sp17_om_source_import.py`](../datamind_deploy/sp17_om_source_import.py).
Mở rộng: `openmetadata_adapter.py`, `sp07_config_and_scheduler.py`, `om_spm05_service.py`, `om_workspace_server.py`, `static/spm05/config_center_view.js`, `static/spm05/monitor_gov_view.js`, `static/spm05/app.js`.

Bảng lưu trữ (SQLite cục bộ và PostgreSQL 16 qua `deploy/migrations/up/005_sp17_om_source_mapping_up.sql` / `down/005_sp17_om_source_mapping_down.sql`):
- `sp17_om_source_mapping`: ánh xạ ổn định `UNIQUE(om_instance, om_entity_id)`, lưu `fqn`, `service_name`, `database_name`, `schema_name`, `table_name`, `domain`, `owners_json`, `conn_id`, `physical_schema`, `physical_table`, `status` (`LINKED` / `ROLLED_BACK`), `catalog_status`, `version`.
- `sp17_om_import_audit`: nhật ký xem trước/nhập nguồn theo lô `import_batch_id`.
- `sp17_source_verification_log`: nhật ký từng lần kiểm tra cấu hình/truy cập thật gắn `config_fingerprint` (SHA-256 trên định tuyến + tên biến bí mật, **không** chứa mật khẩu rõ).

Nguyên tắc bảo mật:
- Không bao giờ đọc hoặc giữ trường `connection`, `password`, `token`, `secret` từ phản hồi OpenMetadata.
- Khi sửa đích kết nối (`host`, `port`, `database`, `schema`, `path`, `username`, `password_env`, `dsn_env`), `config_fingerprint` đổi và kết quả xác minh cũ tự động mất hiệu lực (`status='CONFIGURED'`, `last_verified_at=NULL`).

## 2. Hợp đồng API

| Method | Path | Quyền | Ghi chú |
|---|---|---|---|
| `GET` | `/api/v2/sources` | `view_workspace` | Trả `catalog`, `connections` (ẩn cấu hình thô nếu thiếu `manage_governance`), `mappings` lọc theo domain |
| `GET` | `/api/v2/sources/om-catalog` | `view_workspace` | Phân cấp `service`/`database`/`schema`/`table`, tìm kiếm, phân trang, lọc domain |
| `POST` | `/api/v2/sources/om-import/preview` | `manage_governance` | Phân loại `NEW_IMPORT`, `NO_CHANGE`, `RENAME_DETECTED`, `CONFLICT_TARGET_CHANGE`, `CONFLICT_FQN_IN_USE` |
| `POST` | `/api/v2/sources/om-import/commit` | `manage_governance` | Bắt buộc `confirmed=true`, kiểm tra `expected_versions` (`409` khi nhập đồng thời) |
| `POST` | `/api/v2/sources/mappings/{id}/rollback` | `manage_governance` | Chặn `409` nếu còn monitor `ACTIVE`, không tự xóa monitor |
| `POST` | `/api/v2/config/databases/{id}/test` | `view_governance` | Hỗ trợ `live_access=false` (mặc định RB-06) / `true` (chủ động mở truy vấn `SELECT 1`) |
| `POST` | `/api/v2/config/databases/{id}/discover` | `view_governance` hoặc `configure_monitor` | Hỗ trợ `schema`, `search`, `limit`, `offset`, `live_access` |

## 3. Ma trận quyền & Trạng thái

- **Tạo/sửa kết nối, nhập từ OM, rollback mapping, kiểm tra truy cập thật remote:** chỉ `manage_governance` (`Administrator`).
- **Khám phá bảng trên nguồn đã duyệt, chọn nguồn & tạo monitor:** `configure_monitor` (`Data Engineer`, `Data Steward`, `Administrator`) — không trả `host`/`path`/`password_env`/`dsn_env` cho vai không có `manage_governance`.
- **`NoAccess`:** bị chặn `HTTP 403` trên toàn bộ API nguồn.
- **Tách 6 trạng thái kỹ thuật:** `catalog_mode` (`OM_REST_LIVE` | `OM_REST_CONFIGURED` | `OFFLINE_FIXTURE` | `UNREACHABLE` | `UNCONFIGURED`), `config_status`, `driver_status`, `access_status` (`VERIFIED_LOCAL` | `VERIFIED_REMOTE` | `UNVERIFIED_MISSING_DRIVER` | `CONFIG_VALID_ONLY` | `ACCESS_FAILED` | `UNVERIFIED`), `discovery_status`, `last_measurement_status`.

## 4. Ma trận 7 dialect (môi trường kiểm thử hiện tại)

| Dialect | Driver cục bộ | Config check (`live_access=false`) | Truy cập thật (`live_access=true`) | Khám phá bảng |
|---|---|---|---|---|
| SQLite | `sqlite3` (stdlib) | Đọc tệp chỉ đọc (`VERIFIED_LOCAL`) | Đọc tệp chỉ đọc (`VERIFIED_LOCAL`) | Thật, có phân trang |
| DuckDB | Chưa cài (`UNVERIFIED`) | Báo thiếu driver | Báo thiếu driver | Hỗ trợ mã khi có driver |
| PostgreSQL | Chưa cài trên máy này | `dry_run_ready` (`ok=false`) | Mock protocol PASS; PG16 thật chạy trên CI `sp13-postgres` | `information_schema` phân trang, không `COUNT(*)` |
| MySQL / SingleStore | Chưa cài | `dry_run_ready` (`ok=false`) | Mock protocol PASS; live `UNVERIFIED` | `dry_run_schema_sql` |
| SQL Server | Chưa cài | `dry_run_ready` (`ok=false`) | Mock protocol PASS; live `UNVERIFIED` | `dry_run_schema_sql` |
| Oracle | Chưa cài | `dry_run_ready` (`ok=false`) | Mock protocol PASS (`SELECT 1 FROM DUAL`); live `UNVERIFIED` | `dry_run_schema_sql` |
| ClickHouse | Chưa cài | `dry_run_ready` (`ok=false`) | Mock protocol PASS; live `UNVERIFIED` | `dry_run_schema_sql` |

## 5. Rollback

- Ánh xạ: gọi `POST /api/v2/sources/mappings/{mapping_id}/rollback` (đưa monitor `ACTIVE` về `SHADOW` trước nếu cần). Monitor cũ không bị xóa.
- Schema PostgreSQL: chạy `deploy/migrations/down/005_sp17_om_source_mapping_down.sql`.
