# SP-06 — Hướng Dẫn Vận Hành Máy Chủ Linux, PostgreSQL, Outbox & Điều Kiện Chuyển DEV

> **Lưu ý phạm vi SP-06:** Tài liệu này cung cấp sẵn mẫu Docker Compose, biến môi trường trống, migration/rollback PostgreSQL, health check, log cấu trúc JSON, sao lưu/khôi phục và worker Outbox Retry/DLQ để chuẩn bị triển khai lên máy chủ Linux DEV khi có giấy phép riêng. **Không có hạ tầng DEV/PROD nào bị tác động hay triển khai trong phạm vi SP-06 cục bộ.**

---

## 1. Thành Phần Triển Khai & Tệp Liên Quan

| Thành phần | Đường dẫn | Vai trò |
|---|---|---|
| Docker Compose mẫu | `datamind_deploy/docker-compose.sp06.yml` | Chạy `ew-workspace` (cổng `8766`, `--production-mode`) + PostgreSQL 16 + giữ `live_lab` (`8765`) qua profile tùy chọn `legacy-lab` |
| Biến môi trường mẫu | `datamind_deploy/.env.example` | Khai báo tên biến môi trường; **mọi bí mật để trống** (tuân thủ `AGENTS.md` R-24) |
| Migration UP / DOWN | `datamind_deploy/pg_migrations/001_sp06_up.sql`, `001_sp06_down.sql` | Tạo/gỡ schema `ops` (`om_id_map`, `spm05_incident`, `spm05_plan`, `notification_delivery` kèm `attempt_reserved_at` F-59, `om_dead_letter_queue`, `om_governance_audit`) |
| Helper Python PG | `datamind_deploy/pg_store.py` (`apply_sp06_migration`, `rollback_sp06_migration`) | Áp dụng và quay lui migration từ Python |
| Health check | `GET /health` và `GET /healthz` trên `om_workspace_server.py` (8766) | Kiểm tra trạng thái DB sự cố, CSDL nguồn chỉ đọc, Outbox và chế độ vận hành |
| Structured JSON Log & Scheduler Outbox | `datamind_deploy/sp06_ops_worker.py` | Định dạng log JSON, `SP06SchedulerOutboxWorker` (khóa chống chạy trùng `BUSY_409`, nối F-56/F-59/F-60) |
| Sao lưu & Khôi phục | `datamind_deploy/scripts/backup_pg.sh`, `restore_pg.sh` và `sp06_ops_worker.backup_sqlite_db` / `restore_sqlite_db` | Sao lưu kèm SHA-256 và kiểm tra toàn vẹn sau khôi phục |

---

## 2. Quy Trình Cài Đặt Tham Khảo Trên Máy Chủ Linux (Khi Được Cấp Phép DEV)

1. **Chuẩn bị biến môi trường (không commit `.env`):**
   ```bash
   cp datamind_deploy/.env.example datamind_deploy/.env
   chmod 600 datamind_deploy/.env
   # Điền OM_BASE_URL, OM_JWT_TOKEN, DQ_OIDC_*, DQ_PG_DSN, DQ_PII_SALT, DQ_AI_GATEWAY_ALLOWED_HOSTS...
   ```
2. **Khởi chạy bằng Docker Compose mẫu:**
   ```bash
   docker compose -f datamind_deploy/docker-compose.sp06.yml --env-file datamind_deploy/.env up -d
   curl -fsS http://127.0.0.1:8766/healthz
   ```
3. **Áp dụng & diễn tập rollback PostgreSQL migration:**
   ```bash
   psql "$DQ_PG_DSN" -f datamind_deploy/pg_migrations/001_sp06_up.sql
   # Diễn tập quay lui trên DEV (giữ nguyên schema nền config & metrics):
   psql "$DQ_PG_DSN" -f datamind_deploy/pg_migrations/001_sp06_down.sql
   ```
4. **Sao lưu & khôi phục PostgreSQL:**
   ```bash
   DQ_PG_DSN="$DQ_PG_DSN" bash datamind_deploy/scripts/backup_pg.sh /var/backups/dq_ew
   DQ_PG_DSN="$DQ_PG_DSN" bash datamind_deploy/scripts/restore_pg.sh /var/backups/dq_ew/dq_ew_pg_<timestamp>.dump
   ```
5. **Chạy Scheduler Outbox Retry/DLQ định kỳ (cron / systemd timer Linux):**
   - Dùng `SP06SchedulerOutboxWorker.run_drain_cycle()` với khóa toàn cục chống chạy trùng (R-20).
   - Mọi bản ghi gửi lỗi quá `max_attempts` chuyển sang `DEAD_LETTER` kèm audit và cho phép quản trị viên replay có xác nhận (`POST /api/v2/outbox/<delivery_id>/replay`).

---

## 3. Trạng Thái Nợ Kỹ Thuật (`F-59`, `F-60`, `F-63`) & Điều Kiện Chuyển DEV

| Mã | Nội dung | Trạng thái tại SP-06 | Điều kiện xác minh trên DEV |
|---|---|---|---|
| **F-59** | Write-ahead attempt reservation trước khi gọi transport gửi thông báo | **ĐÃ SỬA TRONG MÃ** (`delivery_reliability.py`: ghi `attempt_count` + `attempt_reserved_at` trước `transport.send`; có cột `attempt_reserved_at` trong `001_sp06_up.sql`) | Kiểm thử crash giữa chừng trên PostgreSQL với 2 worker `SELECT ... FOR UPDATE SKIP LOCKED` (**BLOCKED — cần cụm PG DEV**) |
| **F-60** | Nối Outbox F-56 với luồng scheduler & `notifiers.py` (retry/fallback/DLQ) | **ĐÃ SỬA TRONG MÃ** (`sp06_ops_worker.py`: `NotifierOutboxTransport` mặc định `dry_run=True` + `SP06SchedulerOutboxWorker`) | Kiểm chứng gửi tới kênh DEV được duyệt sau khi chốt `Q-58` (**BLOCKED — cần kênh DEV & Q-58**) |
| **F-63** | `DQ_VOLUME` CUSUM drift đơn điệu ngắn | **MỞ (THEO DÕI — KHÔNG TỰ ĐỔI NGƯỠNG)** | Chưa chỉnh ngưỡng CUSUM khi chưa có bộ dữ liệu khối lượng thật trên DEV & phê duyệt chính sách |
| **DEV-01..07** | Xác minh OM version thật, OIDC RS256/JWKS qua IdP/Proxy, Bot RBAC 403, Reverse Proxy deep-link, `autoCloseIncident`, PostgreSQL HA thật, CI Python 3.11 & 3.13 | **BLOCKED (CHƯA CÓ MÔI TRƯỜNG DEV)** | Phải chạy và đạt 100% trên cụm Datamind DEV trước khi mở rộng sang Pilot/PROD |

---

## 4. Các Chính Sách Nghiệp Vụ Mở (KHÔNG Tự Chốt Trong SP-06 — Tuân Thủ `AGENTS.md` R-28 & D-04)

| Mã / Chính sách | Câu hỏi chưa chốt | Hành vi an toàn mặc định hiện tại trong mã | Cấp phê duyệt cần xác nhận |
|---|---|---|---|
| **Q-26** | Ma trận phân quyền chính thức giữa Role/Policy của OpenMetadata và quyền thao tác trên EW theo Domain/Asset | Ánh xạ cấu hình qua `OM_TO_EW_ROLE_MAP`; role không khớp bị gán `NoAccess` (default-deny 403) | Security & Data Governance |
| **Q-58** | Kênh gửi chính thức, lịch trực, danh sách nhận theo Tier (`Q-58.4`, `Q-58.5`), số lần retry & kênh dự phòng (`Q-58.7`) | `NotifierOutboxTransport(dry_run=True)` mặc định không gửi ra ngoài; `fallback_channel=null` không tự bịa người nhận | Ops Lead & Data Governance |
| **Q-59** | Chính sách đóng sự cố trễ batch / đo lại `Success`: tự đóng hay bắt buộc đóng thủ công sau kiểm tra downstream | Mặc định an toàn **KHÔNG tự đóng**; bắt buộc đo lại `PASS` trên Engine thật + xác minh đủ 100% downstream | Ops Lead & Data Owner |
| **TTL bằng chứng đo lại** | Thời hạn hiệu lực của kết quả đo lại `REMEASURED_PASS` trước khi bắt buộc đo lại lần nữa để đóng sự cố | **Chưa xác định** — ghi nhận đầy đủ `measured_at` và `detector_version` trên từng bằng chứng để áp TTL khi chính sách được duyệt | Data Governance |
| **Chính sách SHADOW → ACTIVE** | Thời gian chạy `SHADOW` tối thiểu, tiêu chí false-alarm rate và quy trình phê duyệt bật sang `ACTIVE` | Mọi monitor tạo mới qua Wizard mặc định lưu ở `SHADOW` (không phát thông báo); chỉ vai trò có quyền `activate_monitor` mới được bật `ACTIVE` | Data Owner & Platform Admin |
