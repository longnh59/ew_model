# SP-08 — Hướng Dẫn Vận Hành Liên Tục & Giám Sát Hệ Thống (Operations Guide)

**Vị trí giao diện:** Nhóm 6 **Quản trị hệ thống** -> Tab mặc định **`0. Vận hành liên tục`** (`/api/v2/operations/status`).

---

## 1. Mười Hai Tín Hiệu Vận Hành Thực Tế Trên Màn Hình Runtime

1. **Lần chạy gần nhất (`last_run_at`)** & **Lần chạy tiếp theo (`next_run_at`)** theo múi giờ `Asia/Ho_Chi_Minh`.
2. **Kỳ dữ liệu đã đánh giá gần nhất (`last_evaluated_period`)** tính động theo `BusinessTimeResolver` (không còn ngày cố định).
3. **Watermark hiện tại (`current_watermark`)** & **Độ trễ dữ liệu (`data_lag_minutes`)**.
4. **Trạng thái phụ thuộc (`dependencies`):**
   - `Storage` (`PostgreSQL Production` vs `SQLite Local/Demo`),
   - `OpenMetadata Catalog` (`REST v1.5+` vs `Chế độ Demo cục bộ`),
   - `LLM Gateway` (`INTERNAL_AI_GATEWAY` vs `LOCAL_EVIDENCE_FALLBACK`),
   - Trạng thái tổng hợp `/readyz` (`READY` / `NOT READY` kèm danh sách nguyên nhân nếu thiếu thành phần bắt buộc).
5. **Monitor bị bỏ qua & lý do (`skipped_monitors`):** `SKIPPED_DISABLED`, `SKIPPED_LOCKED`, `SKIPPED_IDEMPOTENT`, `SUPPRESSED_MAINTENANCE`, `WAITING_SETTLE`.
6. **Nguồn mất kết nối (`disconnected_sources`):** các kết nối trong `sp07_db_connection` đang ở trạng thái `ERROR`.
7. **Hàng đợi Retry đang chờ (`pending_retries`):** danh sách monitor gặp `UNAVAILABLE`/`TIMEOUT`/`INSUFFICIENT_DATA`, số lần thử hiện tại và thời điểm retry kế tiếp (`next_retry_at`).
8. **Worker Heartbeat & Distributed Leases (`worker_heartbeats`, `active_leases`):** tình trạng từng worker (`ALIVE`/`RUNNING`/`IDLE`), số lượt đã xử lý và lease đang nắm giữ.
9. **Backlog Outbox & Dead-Letter Queue (`outbox_milestones`):** số thông báo `QUEUED`, `DELIVERED`, `DEAD_LETTER`.
10. **Sự cố Scheduler & Lỗi thu thập (`scheduler_errors`):** các bản ghi `UNAVAILABLE`, `TIMEOUT`, `INTERRUPTED_RECOVERED`, `INSUFFICIENT_DATA`.
11. **Chuyển cấp SLA (`sla_escalations`)** & nút **`Kiểm tra SLA & Chuyển cấp`** (`POST /api/v2/operations/sla-check`).
12. **Bản tin Digest ngày/tuần theo Tier (`recent_digests`, `aggregate_only`, 0 PII)** & nút **`Sinh Digest ngày`** (`POST /api/v2/operations/digest`).

---

## 2. Quy Trình Xử Lý Các Tình Huống Vận Hành Thường Gặp

- **Nguồn mất kết nối (`UNAVAILABLE`):** Không cần bấm `force_rerun`; khi nguồn phục hồi, scheduler tự đánh giá lại sau thời gian backoff. Nếu nguồn mất kéo dài, kiểm tra Tab `2. Kết nối CSDL (7 Dialect)` -> bấm **Kiểm tra**.
- **Backfill dữ liệu lịch sử / Catch-up:** Gọi `POST /api/v2/monitors/<monitor_id>/backfill` với `start_date`, `end_date` (hỗ trợ qua ranh giới tháng/năm).
- **Owner nghỉ việc giữa sự cố:** Hệ thống tự phát hiện user `active=False` hoặc bị thu hồi quyền và chuyển sự cố mở sang hàng đợi đội (`TEAM_QUEUE`) kèm audit `owner_inactive_rerouted`.
- **Triển khai máy chủ Linux / Docker Compose:** Xem chi tiết cài đặt, `/healthz`, `/readyz`, `/metrics`, log JSON và backup/restore trong `docs/SP07_SERVER_DEPLOYMENT.md` và `datamind_deploy/docker-compose.sp07.yml` (đã bổ sung `003_sp08_up.sql` & `DQ_WORKER_ID`).
