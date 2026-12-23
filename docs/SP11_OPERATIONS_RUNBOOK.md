# SP-11 — Sổ Tay Vận Hành Hàng Ngày (Operations Runbook)

> **Áp dụng cho:** Đội Data Platform Ops, Data Engineer trực ca, Data Owner  
> **Múi giờ chuẩn:** `Asia/Ho_Chi_Minh` (`+07:00`)

---

## 1. Kiểm tra sức khỏe đầu ca (Hàng ngày 07:00)
1. Kiểm tra endpoint sống & sẵn sàng:
   - `GET /healthz` (HTTP 200) và `GET /readyz` (HTTP 200, storage PostgreSQL OK).
   - Hoặc chạy `bash deploy/scripts/status.sh --mode=docker --live --env-file=deploy/config/.env`.
2. Mở tab **Quản trị hệ thống → 0. Vận hành liên tục** để kiểm tra 6 chỉ báo cốt lõi:
   - **Lần chạy gần nhất / Kỳ đã đánh giá / Watermark / Độ trễ dữ liệu**.
   - **Worker Heartbeat & Distributed Leases** (`ew-scheduler`, `ew-outbox-worker` đều `ALIVE/IDLE`).
   - **Nguồn mất kết nối (`disconnected_sources`)** và **Monitor đang chờ Retry / `RETRY_EXHAUSTED`**.
   - **Hàng đợi Outbox:** phân biệt rõ `DELIVERED`, `DRY_RUN`, `RETRY_PENDING`, `ACCEPTED`, `FAILED`, `DLQ`.

## 2. Xử lý các tình huống vận hành thường gặp

| Tình huống | Dấu hiệu nhận biết | Quy trình xử lý chuẩn |
|---|---|---|
| **Sự cố tăng mức độ (`P3 -> P1`, F-90)** | Huy hiệu `Tăng cấp P3→P1` trên Trung tâm sự cố + thông báo `[ESCALATION]` | Không mở sự cố trùng. Kiểm tra bằng chứng gốc (bất biến) + bảng `occurrences` từng kỳ, ưu tiên xử lý theo hạn SLA mới |
| **Outbox `RETRY_PENDING` / `DLQ` (F-89)** | `incident.notification_status` = `RETRY_PENDING`, `FAILED` hoặc `DLQ` | Kiểm tra kênh webhook/SMTP/Kafka; sau khi kênh phục hồi, Admin gọi `POST /api/v2/outbox/<delivery_id>/replay` (không tự ý sửa tay trạng thái) |
| **Monitor `RETRY_EXHAUSTED` (F-82)** | Nguồn lỗi liên tiếp vượt `1 + max_retries` | Khắc phục kết nối nguồn trước -> gọi `reset_retry_state` hoặc `force_rerun` có kiểm soát (có ghi audit) |
| **Chặn đóng sự cố do F-91** | HTTP 400 kèm mã `MISSING_WATERMARK`, `STALE_WATERMARK_NOT_NEWER`, `WRONG_PARTITION_EVIDENCE`, `EVIDENCE_TTL_EXPIRED`, `DOWNSTREAM_UNRESOLVED` | Xác nhận ETL nguồn đã chạy lại thật (watermark mới hơn), bấm **Đo lại độc lập**, xác nhận đủ bảng downstream rồi mới đóng thủ công (`Q-59`) |
| **Owner nghỉ việc / thu hồi quyền** | Cảnh báo `INACTIVE_OWNER_ONLY` hoặc `MISSING_OWNER` | Hệ thống tự chuyển sự cố sang hàng đợi đội (`team_<domain>`); cập nhật owner chuẩn trên OpenMetadata rồi chạy đồng bộ tăng dần |
| **Nâng cấp phiên bản** | Triển khai bản phát hành mới | Luôn chạy `upgrade.sh --dry-run` trước, sau đó `upgrade.sh --apply` (tự sao lưu PostgreSQL -> áp migration -> khởi động -> healthcheck) |

## 3. Nguyên tắc bảo mật khi vận hành
- **Không** chạy SQL ghi từ AI Advisor (`read_only=True` bắt buộc).
- **Không** tắt `aggregate_only` trên kênh thông báo hoặc ghi PII/token vào log (`R-24`, `R-25`).
- Xoay vòng `OM_BOT_TOKEN` định kỳ theo `OM_CREDENTIAL_ROTATION_DAYS` (mặc định 90 ngày) và xác nhận lại bằng `sp11_om_preflight.py`.
