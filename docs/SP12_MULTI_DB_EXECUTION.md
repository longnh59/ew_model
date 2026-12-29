# SP-12 — Kiến trúc & Thực thi Multi-DB Connector (7 Dialect)

**Tệp mã nguồn chính:**
- `datamind_deploy/sp07_config_and_scheduler.py` (`MultiDBConnector`)
- `datamind_deploy/sp12_dq_collectors.py` (`build_pushdown_sql_preview`, `collect_and_compute_dq_on_connection`, `get_dialect_support_matrix`)
- `dq_ew/db_adapters.py` (tái sử dụng 100%, không chỉnh sửa thư mục đóng băng `dq_ew/`)
- Kiểm thử: `datamind_deploy/test_sp12_multi_db_connector.py`

---

## 1. Bảy Dialect Hỗ trợ & Cơ chế Bảo vệ Read-Only

| # | Dialect | Driver Python | Cách bảo vệ Read-Only & Timeout | Trạng thái trên máy cục bộ |
|---|---|---|---|---|
| 1 | `sqlite` | `sqlite3` (stdlib) | URI `file:...?mode=ro`, `PRAGMA query_only = 1`, `set_progress_handler` chặn timeout, `closing()` | **VERIFIED_LOCAL** |
| 2 | `duckdb` | `duckdb` | `duckdb.connect(path, read_only=True)`, `closing()`, semaphore giới hạn đồng thời | **UNVERIFIED** *(driver chưa cài cục bộ; tự động chạy thật nếu có driver)* |
| 3 | `postgresql` | `psycopg` / `psycopg2` | `SET default_transaction_read_only = on`, `SET statement_timeout = <ms>`, `connect_timeout`, `closing()` | **UNVERIFIED** *(opt-in live test qua `EW_PG16_TEST_DSN`)* |
| 4 | `mysql_singlestore` | `pymysql` | `SET SESSION TRANSACTION READ ONLY`, `connect_timeout` / `read_timeout` / `write_timeout`, `closing()` | **UNVERIFIED** *(chờ driver & cụm DEV)* |
| 5 | `sqlserver` | `pyodbc` | `ApplicationIntent=ReadOnly;Encrypt=yes`, `readonly=True`, `con.timeout`, `closing()` | **UNVERIFIED** *(chờ ODBC driver & cụm DEV)* |
| 6 | `oracle` | `oracledb` | `SET TRANSACTION READ ONLY`, `con.call_timeout`, `closing()` | **UNVERIFIED** *(chờ driver & cụm DEV)* |
| 7 | `clickhouse` | `clickhouse_connect` | `settings={"readonly": 1}`, `connect_timeout` / `send_receive_timeout`, `closing()` | **UNVERIFIED** *(chờ driver & cụm DEV)* |

---

## 2. Nguyên tắc An toàn Truy vấn Bắt buộc (AGENTS.md R-04..R-07, R-18, R-24)

1. **Cấm SQL tùy ý & Chống SQL Injection:**
   - Mọi định danh (`schema`, `table`, `column`, `partition_col`, `watermark_col`, `fk_col`, `dim_table`, `target_table`, ...) đều đi qua `qid_checked()` kiểm tra regex `^[A-Za-z_][A-Za-z0-9_]{0,127}$` rồi bọc qua `adapter.qid()`.
   - Mọi giá trị động (`observed_for`, `min_val`, `max_val`, `allowed_values`, `pattern`, `tolerance`, `sla_delay_minutes`, `bin_edges`, ...) đều truyền qua **parameter binding** (`?` cho SQLite/DuckDB, `%s`/token của `adapter.param_token` cho dialect tương ứng).
   - `validate_structured_rule_spec()` từ chối cứng mọi khóa `raw_sql`, `custom_sql`, `sql`, `where_clause`, `sql_expr`, `expression`.
2. **Đẩy phép tổng hợp xuống nguồn (Aggregate Push-Down — KHÔNG `SELECT *`):**
   - Không bao giờ tải toàn bộ bảng về bộ nhớ Python.
   - Histogram `DQ-08` (cả categorical lẫn `numeric_bins`), `DQ-06` cross-table/detail-vs-summary, `DQ-07` `LEFT JOIN` khóa ngoại, `DQ-13` chênh lệch `ingestion_time - event_time`, `DQ-15` tổng hợp theo `business_date` đều chạy hoàn toàn trong CSDL nguồn và chỉ trả về các dòng tổng hợp (`fetchmany(row_limit)`).
3. **Giới hạn tải, Timeout & Cleanup tài nguyên:**
   - Mỗi `conn_id` có `threading.Semaphore(max_concurrency)` (mặc định 2, tối đa cấu hình trong Connection Registry).
   - Mọi kết nối được bọc trong `contextlib.closing(...)` bảo đảm không rò rỉ file descriptor / socket khi xảy ra ngoại lệ hoặc timeout.
4. **Bảo vệ bí mật (R-24):**
   - Cấm lưu `password`, `passwd`, `secret`, `token`, `api_key`, `jwt`, `access_key` dạng rõ trong cấu hình kết nối (`reject_plaintext_secrets`).
   - Lưu mật khẩu đã mã hóa AES-256-GCM (DEC-63) hoặc tên biến môi trường (`password_env`, `dsn_env`); chỉ giải mã khi mở kết nối.
5. **Trung thực với dialect chưa kiểm chứng:**
   - Khi driver chưa cài đặt, `test_connection()`, `discover_schemas_and_tables()` và `collect_metric_readonly()` đồng loạt trả `ok=False`, `status="UNVERIFIED"`, `verification_status="UNVERIFIED"` kèm câu SQL push-down dry-run để kỹ sư hạ tầng rà soát trước khi triển khai DEV.
