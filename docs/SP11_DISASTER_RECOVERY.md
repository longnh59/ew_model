# SP-11 — Kế Hoạch Sao Lưu, Khôi Phục & Phục Hồi Thảm Họa (Disaster Recovery)

> **Mục tiêu tham chiếu (chờ phê duyệt SLA hạ tầng chính thức):** `RPO <= 60 phút`, `RTO <= 30 phút`, lưu giữ bản sao lưu tối thiểu `30 ngày` (`deploy/backup/backup-policy.conf`).

---

## 1. Chiến lược sao lưu
1. **PostgreSQL 16 Operational Store (dữ liệu cốt lõi):**
   - Dùng `deploy/scripts/backup.sh --apply --env-file=...` thực thi `pg_dump --format=custom --compress=6` kèm tệp kiểm tra toàn vẹn `sha256sum` (`.dump.sha256`).
   - Lưu bản sao lưu ra phân vùng tách biệt `/var/backups/ew_model` và đồng bộ sang kho lưu trữ dự phòng (object storage nội bộ / NAS).
   - Lưu ý: Không sao lưu tệp `.env` chứa bí mật lên cùng kho không mã hóa — bí mật quản lý tập trung qua Vault / Secret Manager.
2. **Chế độ SQLite cục bộ (chỉ Local/Demo):**
   - Dùng `sp06_ops_worker.backup_sqlite_db` & `restore_sqlite_db` (`sqlite3.Connection.backup()` + SHA-256 + `PRAGMA integrity_check`).

## 2. Quy trình phục hồi theo các tình huống sự cố

| Kịch bản thảm họa / crash | Cơ chế tự phục hồi của ứng dụng | Thao tác vận hành cần thiết |
|---|---|---|
| **Crash worker giữa chừng trước commit sự cố (F-84)** | Giao dịch `execute_fenced_write` tự rollback hoàn toàn; không còn bản ghi `ALERT_*` có `incident_id=NULL` | Khởi động lại worker -> chu kỳ kế tiếp tự đánh giá lại và tạo đúng 1 sự cố |
| **Crash sau commit sự cố/chuyển cấp, trước Outbox (F-84 & F-90)** | Sự cố mang dấu `PENDING_OUTBOX`; `recover_interrupted_runs()` gọi `reconcile_pending_outbox()` khi khởi động | Khởi động lại dịch vụ -> tự đẩy bù đúng 1 bản ghi Outbox (idempotent theo `idempotency_key`), `0` trùng |
| **Worker treo / mất mạng giữa lease (F-83)** | Lease hết hạn sau `lease_ttl_s`; worker khác chiếm qua CAS `fencing_token+1`; worker cũ bị chặn ghi (`LEASE_LOST_ABORTED`) | Kiểm tra nguyên nhân treo trên host cũ; không cần can thiệp DB tay |
| **Lỗi migration khi nâng cấp** | Có sẵn `001..004_down.sql` và bản sao lưu trước nâng cấp | Chạy `deploy/scripts/rollback.sh --mode=<docker|systemd> --apply --migration-down=deploy/migrations/004_sp11_down.sql --backup-file=<dump>` |
| **Hỏng máy chủ PostgreSQL 16** | Khôi phục từ bản dump gần nhất đã xác minh SHA-256 | 1. Dừng `ew-scheduler` & `ew-outbox-worker`<br>2. Chạy `deploy/scripts/restore.sh --apply --backup-file=<dump>`<br>3. Khởi động lại stack -> chạy `recover_interrupted_runs()` -> kiểm tra `/healthz` & `/readyz` |

## 3. Diễn tập DR định kỳ (Khuyến nghị trước Production)
- Chạy diễn tập `backup.sh` -> khôi phục vào cụm PostgreSQL 16 staging bằng `restore.sh` -> chạy `test_sp11_pg16_integration.py` với `EW_PG16_TEST_DSN` -> ghi biên bản thời gian RTO thực tế.
