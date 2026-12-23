# SP-M05 — Kế Hoạch Tích Hợp OpenMetadata DEV (Đề Xuất SP-06 — Chưa Triển Khai)

- **Trạng thái hiện tại:** SP-M05 vận hành 100% OFFLINE bằng OpenMetadata fixture (`om_spm05_iam.py`, `enterprise_lineage.py`) và fake transport (`delivery_reliability.py`, `om_offline_sync.py`). **Không tuyên bố đã nhúng vào OpenMetadata Production.**
- **Mục tiêu SP-06 (chỉ đề xuất, không triển khai trong SP-M05):** Chuyển các đầu nối mô phỏng sang OpenMetadata DEV và Datamind DEV thật mà không phải viết lại giao diện hay lõi `dq_ew.Engine`.

---

## 1. Bản Đồ Chuyển Đổi Từ Offline Sang OpenMetadata DEV

| Thành phần SP-M05 Offline | Thay thế ở SP-06 (OpenMetadata DEV) | Điểm cần xác minh thực tế trên cụm DEV |
|---|---|---|
| `om_spm05_iam.py` (12 user demo + `allow_demo_switch`) | Bật `--production-mode` (tắt chuyển danh tính demo) + xác thực JWT/OIDC từ SSO doanh nghiệp & ánh xạ User/Team/Role từ OpenMetadata API | Khớp `Q-26` (RBAC scope theo Domain/Asset) và hành vi thu hồi quyền tức thì |
| `enterprise_lineage.py` (50 bảng giả lập) | Đọc bảng, cột, owner, domain, DataProduct, pipeline, dashboard & lineage edge từ OpenMetadata REST API qua `openmetadata_adapter.py` | Phân trang API lineage lớn, column-level lineage, phiên bản OM hỗ trợ multi-owner |
| `spm05_demo.db` (SQLite cục bộ) | PostgreSQL HA (Datamind DEV) dùng `datamind_deploy/pg_store.py` | Kiểm thử migration + rollback + khóa lạc quan `version` (HTTP 409) dưới tải đồng thời |
| `FakeDeliveryTransport` (Outbox F-56) | Gắn `datamind_deploy/notifiers.py` (Webhook Chat / Email / Kafka) vào `NotificationDeliveryOutbox` | Xác nhận retry/fallback/DLQ & chốt `Q-58.*` (danh sách trực, kênh dự phòng) |
| `om_spm05_service.diagnose_with_ai` (Local Evidence Advisor) | Tùy chọn nối LLM nội bộ qua gateway an toàn, giữ nguyên 100% guardrail chỉ đọc, chặn PII/raw row và chế độ fallback | Độ trễ phản hồi và xác minh tuyệt đối không rò rỉ dữ liệu dòng thô |
| `spm05_workspace.html` (Workspace độc lập cổng 8766) | Tích hợp deep-link 2 chiều từ trang Table / TestCase trên OpenMetadata sang Hồ sơ sự cố EW (hoặc plugin nhúng nếu phiên bản OM hỗ trợ) | Kiểm tra CSP/CORS & SSO session sharing giữa OpenMetadata và EW Workspace |

---

## 2. Điều Kiện Tiên Quyết Trước Khi Mở SP-06

1. Phê duyệt các câu hỏi nghiệp vụ cốt lõi: `Q-26` (RBAC), `Q-58.*` (kênh & danh sách trực), `Q-59` (chủ thể đóng sự cố trễ batch), `Q-M04-01..04`.
2. Xử lý các mục nợ kỹ thuật mức cao/trung bình ảnh hưởng DEV: `F-59` (write-ahead attempt reservation trước khi gửi outbox), `F-60` (nối F-56 vào luồng scheduler thật), `F-63` (`DQ_VOLUME` CUSUM drift đơn điệu ngắn).
3. Kiểm chứng xanh CI GitHub Actions trên cả Python `3.11` và `3.13`.
