# SP-08 — Kiến Trúc Lưu Trữ, Migration & Khôi Phục Sau Sự Cố (Storage & Recovery)

---

## 1. Trừu Tượng Hóa Tầng Lưu Trữ (`OperationalStore` — F-78)

| Triển khai | Môi trường cho phép | Trạng thái kiểm chứng | Hành vi bảo vệ |
|---|---|---|---|
| **`SQLiteOperationalStore`** (`sp08_runtime_core.py`) | **CHỈ Local / Demo** (`production_mode=False`) | **`VERIFIED_LOCAL`** | Bật `PRAGMA journal_mode=WAL`, `busy_timeout=5000`, `foreign_keys=ON`, giao dịch nguyên tử `BEGIN IMMEDIATE` cho distributed lease |
| **`PostgresOperationalStore`** (`sp08_runtime_core.py`) | **Bắt buộc cho Production** (`production_mode=True` qua `DQ_PG_DSN`) | **`UNVERIFIED_ON_LIVE_PG`** (chưa cài `psycopg` và chưa có cụm PG 16 thật trên máy cục bộ) | Lazy import `psycopg`/`psycopg2` (R-02); áp dụng tuần tự `001_sp06_up.sql` -> `002_sp07_up.sql` -> `003_sp08_up.sql`; **tuyệt đối không fallback SQLite âm thầm** |

---

## 2. Chuỗi Migration PostgreSQL & Rollback

| Phiên bản | Tệp UP / DOWN | Nội dung bảng chính (`schema ops`) |
|---|---|---|
| `001_sp06` | `001_sp06_up.sql` / `001_sp06_down.sql` | `om_id_map`, `spm05_incident` (có `version` optimistic lock), `spm05_plan` (check `proposer != approver`), `notification_delivery` (F-59), `om_dead_letter_queue`, `om_governance_audit` |
| `002_sp07` | `002_sp07_up.sql` / `002_sp07_down.sql` | `sp07_config_section`, `sp07_config_history`, `sp07_db_connection` (`chk_no_plaintext_password`), `sp07_scheduler_run`, `sp07_om_sync_cursor` |
| `003_sp08` | `003_sp08_up.sql` / `003_sp08_down.sql` | `sp08_worker_lease` (F-80), `sp08_worker_heartbeat`, `sp08_monitor_retry_state` (F-76), `sp08_sla_escalation`, `sp08_digest_log` |

---

## 3. Cơ Chế Khôi Phục Sau Crash & Restart

1. **Worker chết giữa chu kỳ:** Bản ghi `sp07_scheduler_run` đang ở `RUNNING` được tự động chuyển sang `INTERRUPTED_RECOVERED` lúc khởi động (`recover_interrupted_runs()`). Lease trong `sp08_worker_lease` tự hết hạn sau `lease_ttl_s`, worker khỏe mạnh kế tiếp thu hồi với `fencing_token` mới.
2. **Restart máy chủ web/scheduler khi đang có sự cố mở:** Toàn bộ sự cố, bằng chứng gốc/đo lại, kế hoạch HITL, kết nối DB, cấu hình & nhật ký Audit lưu bền vững trên đĩa/PostgreSQL, không mất trạng thái (đã chứng minh trong Scenario 10).
3. **Backup & Restore:** PostgreSQL dùng `datamind_deploy/scripts/backup_pg.sh` & `restore_pg.sh` kèm SHA-256; SQLite cục bộ dùng `sp06_ops_worker.backup_sqlite_db` & `restore_sqlite_db` kèm `PRAGMA integrity_check`.
