# SP-M05 — Cấu Hình Giám Sát (Monitor Wizard 6 Bước) & Quản Trị Vận Hành

- **Vai trò:** Agent 7 — Data Governance Product Engineer
- **Mã nguồn:** `datamind_deploy/om_spm05_service.py` (`/api/v2/monitors*`, `/api/v2/governance`), `datamind_deploy/static/spm05/monitor_gov_view.js`.

---

## 1. Monitor Wizard 6 Bước (Tái Sử Dụng 32 Mẫu & 16 Nhóm DQ Từ SP-M04)

1. **Bước 1 — Chọn tài sản:** Chọn bảng/báo cáo trong phạm vi domain, hiển thị ngay owner, team và tier từ OpenMetadata mô phỏng.
2. **Bước 2 — Chọn mục tiêu giám sát:** Chọn 1 trong 16 nhóm chất lượng dữ liệu bằng tiếng Việt (`Đúng hạn`, `Khối lượng`, `Đầy đủ`, ..., `Data Contract`).
3. **Bước 3 — Chọn mẫu cảnh báo:** Lọc trong 32 mẫu của `dq_ew/config/dq_scenario_catalog.json`, hiển thị rõ loại phát hiện, metric bắt buộc và phương pháp.
4. **Bước 4 — Cấu hình:** Chỉ hiện tham số cần thiết (tên hiển thị, cột, ngưỡng, số lần liên tiếp, danh sách metric đầu vào).
5. **Bước 5 — Kiểm tra thử (Dry-Run Preview):** Xác minh đủ metric bắt buộc; nếu thiếu metric, báo lỗi rõ tên từng metric bị thiếu và chặn kích hoạt `ACTIVE`; hiển thị người nhận dự kiến và cảnh báo các câu hỏi Q còn mở.
6. **Bước 6 — Xác nhận:** Mặc định lưu **`SHADOW`** (không tự kích hoạt Production, không tạo notification vận hành); hỗ trợ Lưu nháp (`DRAFT`), Gửi duyệt (`PENDING_APPROVAL`) và chỉ cho `ACTIVE` khi đủ quyền (`activate_monitor`) và đủ metric.

## 2. Quản Lý Vòng Đời Monitor & Quản Trị Vận Hành

- Hỗ trợ Sao chép (`clone`), Tạm dừng (`pause`), Tiếp tục (`resume`), chuyển `SHADOW`, lưu lịch sử phiên bản và `Rollback` có hộp thoại xác nhận.
- Màn hình **Quản trị vận hành** tách 4 tab rõ ràng: `User/Team/Ownership (OpenMetadata chỉ đọc)`, `Chính sách / Bảo trì / Ngoại lệ / Quyết định Q đang chờ`, `Trạng thái đồng bộ & Outbox/DLQ`, và `Audit Log` (lọc theo quyền domain).
