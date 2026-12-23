# SP-09 — Báo cáo Khắc phục Các Phát hiện Độc lập Phase 0 (`F-81`, `F-82`, `F-83`)

- **Sprint:** SP-09 — Data Quality Model Validation & Enterprise Simulation
- **Nhánh:** `feat/sp09-enterprise-model-validation` (base: `224d5bad4d98c3e33be7feba2151cfe3b19b9d05`)
- **Commit khắc phục Phase 0:** `0712afa` (`fix(sp09): resolve F-81 PG store/outbox, F-82 retry cap/exhausted, and F-83 atomic lease fencing`)
- **Tệp kiểm thử hồi quy:** `datamind_deploy/test_sp09_findings_repro.py` (chạy với `-W default -W error::ResourceWarning`)

---

## 1. Bảng tổng hợp Trước / Sau sửa (Phase 0)

| Mã lỗi | Mức độ | Nguyên nhân gốc (`file:dòng` trên `224d5ba`) | Kết quả tái hiện TRƯỚC sửa | Kết quả SAU sửa (`0712afa`) | Trạng thái hạ tầng thật |
|---|---|---|---|---|---|
| **F-81** | CRITICAL | `om_spm05_service.py:362-363` luôn mở `NotificationDeliveryOutbox` bằng SQLite; `sp07_config_and_scheduler.py:784` và `sp08_runtime_core.py:470` gọi `executescript(...)` + placeholder `?` + `AUTOINCREMENT` của SQLite trên đường khởi động PostgreSQL; `PostgresOperationalStore` gắn nhãn `VERIFIED_DRIVER` khi dùng mock factory. | **FAIL** — `AssertionError: F-81 VIOLATION: Không được gọi sqlite3.connect trên đường PostgreSQL!` | **PASS** — Toàn bộ startup, Configuration Center, Outbox, DistributedLeaseManager chạy qua `PostgresConnectionAdapter` dùng `%s`, `BIGSERIAL`, tách câu DDL không dùng `executescript`, `0` lời gọi `sqlite3.connect`. | **`MOCK_PG_API_VERIFIED / LIVE_PG_UNVERIFIED`** (`verification_status = "UNVERIFIED_ON_LIVE_PG_MOCK_API"`) |
| **F-82** | HIGH | `sp07_config_and_scheduler.py:1280-1299` chỉ kiểm tra `exec_dt < next_retry_at`, KHÔNG kiểm tra `attempt_count >= 1 + max_retries` và không giới hạn trần backoff -> `max_retries=3` nhưng collector bị gọi 6 lần (thực tế lặp vô hạn). | **FAIL** — `AssertionError: 6 != 4 : max_retries=3 chỉ được gọi collector 4 lần (1+3), thực tế gọi 6 lần!` | **PASS** — Tách rõ `initial_attempt` (lần 1) + `max_retries` (`3` lần retry) = tối đa **4** lần gọi collector; lần 4 thất bại chuyển sang `RETRY_EXHAUSTED`, giới hạn trần `max_backoff_s`, ghi audit `scheduler_retry_exhausted`, đẩy cảnh báo vận hành vào Outbox, hỗ trợ phục hồi có kiểm soát qua `reset_retry_state(...)` / `force_rerun=True`. | **FIXED & VERIFIED** |
| **F-83** | HIGH | `sp08_runtime_core.py:575-581` (`verify_fencing_token`) không kiểm tra `lease_expires_at > now`, và `sp07_config_and_scheduler.py:1372-1421` kiểm tra token tách rời khỏi giao dịch ghi kết quả (cửa sổ TOCTOU). | **FAIL** — `AssertionError: True is not false : verify_fencing_token trả True dù lease đã hết hạn!` | **PASS** — `verify_fencing_token` và `renew_lease` kiểm tra đồng thời `state='HELD'`, `worker_id`, `fencing_token` và `lease_expires_at > cur_dt`; ghi kết quả chạy qua `execute_fenced_write(...)` nguyên tử (`BEGIN IMMEDIATE` trên SQLite / `FOR UPDATE` trên PG), chặn tuyệt đối worker chạy chậm sau khi hết hạn hoặc bị Worker B tiếp quản. | **FIXED & VERIFIED (SQLite) / PG FOR UPDATE MOCK_VERIFIED** |

---

## 2. Chi tiết kỹ thuật các thay đổi

### 2.1. F-81 — Loại bỏ hoàn toàn SQLite API trên đường PostgreSQL
- **`datamind_deploy/sp08_runtime_core.py`:**
  - Bổ sung `_DictRow`, `_split_sql_statements`, `translate_sqlite_sql_to_postgres` (`?` -> `%s` ngoài chuỗi nháy đơn, `INTEGER PRIMARY KEY AUTOINCREMENT` -> `BIGSERIAL PRIMARY KEY`) và `PostgresConnectionAdapter` (chỉ dùng DB-API 2.0 `cursor()`, đọc `cursor.description`, tuyệt đối không gọi `executescript`, `PRAGMA`, `sqlite3.connect`).
  - Bổ sung `execute_ddl(script)` và `atomic_transaction()` thống nhất cho cả `SQLiteOperationalStore` và `PostgresOperationalStore`.
  - Đổi `PostgresOperationalStore.verification_status` thành `UNVERIFIED_ON_LIVE_PG_MOCK_API` (khi tiêm mock) hoặc `UNVERIFIED_ON_LIVE_PG` (chưa xác minh server PG thật) — không bao giờ gắn nhãn PG `VERIFIED` sai sự thật.
- **`datamind_deploy/delivery_reliability.py`:**
  - `NotificationDeliveryOutbox` nhận `store=None`: khi `store.backend_type == "postgresql"`, sử dụng trực tiếp `store.connect()` và `store.execute_ddl(DELIVERY_SCHEMA)`, không mở `sqlite3.connect`, không gọi `PRAGMA table_info`, dùng `ORDER BY created_at, delivery_id ... FOR UPDATE` thay cho `rowid` và `BEGIN IMMEDIATE`.
- **`datamind_deploy/om_spm05_service.py` & `datamind_deploy/sp07_config_and_scheduler.py`:**
  - `SPM05OperatorService` khởi tạo schema bằng `self.store.execute_ddl(SCHEMA_SQL)`, truyền `store=self.store` vào `NotificationDeliveryOutbox` (trên PG) và `SP07ConfigCenterStore`.
  - `DistributedLeaseManager.ensure_schema()` gọi `self.store.execute_ddl(SP08_SCHEMA_SQL)`.

### 2.2. F-82 — Tách rõ Initial Attempt vs Retry, `RETRY_EXHAUSTED` & Phục hồi có kiểm soát
- Quy ước rõ ràng trong `sp07_config_and_scheduler.py`:
  - `attempt_count = 1`: lần thử ban đầu (`retry_count = 0`).
  - `attempt_count = 2 .. (1 + max_retries)`: các lần retry (`retry_count = 1 .. max_retries`).
  - Tổng số lần gọi collector tối đa cho 1 kỳ = `1 + max_retries` (`max_retries = 3` -> tối đa `4` lần).
- Giới hạn backoff bằng `max_backoff_s` (mặc định `3600s`, có kiểm tra khoảng hợp lệ trong `validate_config_section`).
- Khi đạt ngưỡng cạn retry (`attempt_count >= 1 + max_retries`):
  - Chuyển trạng thái sang `RETRY_EXHAUSTED`; mọi lần scheduler kế tiếp trả ngay `RETRY_EXHAUSTED` mà không gọi lại collector.
  - Ghi bản ghi audit `scheduler_retry_exhausted` và đẩy cảnh báo vận hành vào Outbox (`idempotency_key = retry-exhausted|{idem_key}`, không trùng lặp).
  - Cung cấp phương thức `SP07MonitoringScheduler.reset_retry_state(monitor_id, observed_for, actor_id, reason)` và hỗ trợ `force_rerun=True` (có audit `scheduler_retry_reset`) để phục hồi có kiểm soát.

### 2.3. F-83 — Kiểm tra hạn lease & Ghi kết quả nguyên tử có Fencing Token
- `DistributedLeaseManager._verify_lease_row(...)` kiểm tra đồng thời `state = 'HELD'`, `worker_id`, `fencing_token`, và `lease_expires_at > cur_dt` (dùng `FOR UPDATE` trên PostgreSQL).
- `DistributedLeaseManager.execute_fenced_write(...)` bọc bước xác minh quyền ghi và bước ghi kết quả (`sp07_scheduler_run`, `sp08_monitor_retry_state`) trong cùng một giao dịch nguyên tử; ném `LeaseExpiredOrStolenError` nếu lease hết hạn hoặc đã bị worker khác tiếp quản.
- `SP07MonitoringScheduler.run_single_monitor` tính `write_dt = exec_dt + max(0, clock.now() - start_clock_dt)` để vừa bảo toàn ngữ nghĩa khi chạy lịch sử có `now_dt`, vừa phát hiện chính xác độ trôi thời gian khi worker chạy chậm vượt `lease_ttl_s`.
