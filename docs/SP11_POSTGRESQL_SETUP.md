# SP-11 — Hướng Dẫn & Rà Soát Sẵn Sàng PostgreSQL 16 (Agent 5)

> **Mã nguồn:** `datamind_deploy/sp11_pg_readiness.py`, `datamind_deploy/sp08_runtime_core.py`, `datamind_deploy/pg_migrations/001..004_*.sql`  
> **Kiểm thử opt-in:** `datamind_deploy/test_sp11_pg16_integration.py`  
> **Trạng thái kiểm chứng máy chủ thật:** **`UNVERIFIED_ON_LIVE_PG`** (môi trường hiện tại không chạy PostgreSQL 16 thật)

---

## 1. Chính sách lưu trữ bắt buộc (Không fallback SQLite trong Production)
- `production_mode=True` **BẮT BUỘC** sử dụng `PostgresOperationalStore` với `DQ_PG_DSN` hợp lệ.
- Nếu thiếu `DQ_PG_DSN` hoặc thiếu driver (`psycopg` / `psycopg2`), `create_operational_store(...)` ném `RuntimeError` ngay lập tức — **tuyệt đối không âm thầm fallback sang SQLite**.
- SQLite chỉ dành cho local/demo (`production_mode=False`).

## 2. Chuỗi Migration PostgreSQL 16 (Idempotent, có UP và DOWN)

| Phiên bản | Tệp UP / DOWN | Nội dung chính | Kiểm tra tĩnh |
|---|---|---|---|
| `001_sp06` | `001_sp06_up.sql` / `001_sp06_down.sql` | Schema `ops`, `schema_migrations`, `spm05_incident`, `spm05_audit`, `notification_delivery`, `notification_delivery_audit` | **PASS** (0 token SQLite) |
| `002_sp07` | `002_sp07_up.sql` / `002_sp07_down.sql` | `sp07_config_section`, `sp07_config_history`, `sp07_db_connection`, `sp07_scheduler_run` | **PASS** (0 token SQLite) |
| `003_sp08` | `003_sp08_up.sql` / `003_sp08_down.sql` | `sp08_worker_lease`, `sp08_worker_heartbeat`, `sp08_monitor_retry_state`, `sp08_sla_escalation`, `sp08_digest_log` | **PASS** (0 token SQLite) |
| `004_sp11` | `004_sp11_up.sql` / `004_sp11_down.sql` | Cột `last_delivery_id`, `escalation_history_json`, `occurrences_json` trên `ops.spm05_incident`, index trạng thái thông báo, bảng `ops.sp11_setup_wizard_state` | **PASS** (0 token SQLite) |

## 3. Rà soát 10 hạng mục đường chạy PostgreSQL 16

| # | Hạng mục | Kiểm tra tĩnh & thiết kế | Trạng thái trên PG16 thật |
|---|---|---|---|
| 1 | Migration schema (`001..004`) | Idempotent DDL, JSONB, TIMESTAMPTZ, rollback đầy đủ | `UNVERIFIED_ON_LIVE_PG` |
| 2 | Transaction boundary (`execute_fenced_write`) | Giao dịch nguyên tử `incident + evidence + audit + scheduler_run`, rollback khi lỗi | `UNVERIFIED_ON_LIVE_PG` |
| 3 | Lease & Fencing Token (`DistributedLeaseManager`) | `ON CONFLICT(lease_key) DO NOTHING`, `SELECT ... FOR UPDATE`, CAS `WHERE fencing_token=%s` | `UNVERIFIED_ON_LIVE_PG` |
| 4 | Incident store (`ops.spm05_incident`) | Bổ sung `last_delivery_id`, `escalation_history_json`, `occurrences_json` | `UNVERIFIED_ON_LIVE_PG` |
| 5 | Scheduler state (`ops.sp07_scheduler_run`) | Idempotency theo `monitor_id + observed_for + partition_date`, chặn skip khi `incident_id IS NULL` | `UNVERIFIED_ON_LIVE_PG` |
| 6 | Evidence store | Bất biến `original_evidence_json`, tách riêng `occurrences_json` và `remeasure_evidence_json` | `UNVERIFIED_ON_LIVE_PG` |
| 7 | Audit log (`ops.spm05_audit`) | Ghi cùng giao dịch (`_audit_in_tx`), không bỏ sót thao tác | `UNVERIFIED_ON_LIVE_PG` |
| 8 | Notification Outbox (`delivery_reliability.py`) | `FOR UPDATE`, `lease_version` CAS, dùng chung `PostgresOperationalStore` (không mở SQLite) | `UNVERIFIED_ON_LIVE_PG` |
| 9 | Configuration history | Phiên bản hóa, lưu lý do thay đổi bắt buộc & rollback cấu hình | `UNVERIFIED_ON_LIVE_PG` |
| 10 | Backup & Restore | `deploy/scripts/backup.sh` (`pg_dump --format=custom` + SHA-256) & `restore.sh` | `UNVERIFIED_ON_LIVE_PG` |

## 4. Chạy kiểm thử tích hợp PostgreSQL 16 thật (Opt-in trên cụm DEV)

```bash
# Cài driver PostgreSQL trên máy DEV
pip install "psycopg[binary]"

# Bật biến môi trường trỏ tới CSDL test PostgreSQL 16 riêng (KHÔNG dùng DB Production!)
export EW_PG16_TEST_DSN="postgresql://dq_ew_test:<secret>@pg16-dev.internal:5432/dq_ew_test?sslmode=require"

# Chạy bộ kiểm thử tích hợp opt-in
python -W default -m unittest datamind_deploy/test_sp11_pg16_integration.py -v
```
