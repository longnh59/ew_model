# SP-M05 — Quy Trình Quản Lý Sự Cố & Xác Minh Phục Hồi (Incident Workflow)

- **Vai trò:** Agent 5 — SRE Product Engineer & Incident Management Architect
- **Mã nguồn:** `datamind_deploy/om_spm05_service.py` (endpoints `/api/v2/incidents/*`), `datamind_deploy/static/spm05/incident_view.js`.

---

## 1. Năm Câu Hỏi Trả Lời Ngay Trên Trang Chi Tiết Sự Cố

1. **Chuyện gì xảy ra?** Header + Tab 1 Tổng quan mô tả bằng ngôn ngữ nghiệp vụ tiếng Việt, giá trị thực tế, dải kỳ vọng, sai lệch và độ tin cậy.
2. **Ảnh hưởng đến ai?** Tab 3 Ảnh hưởng & Lineage hiển thị sơ đồ SVG Upstream -> Sự cố -> Downstream cùng danh sách báo cáo/dashboard và đội phụ trách.
3. **Còn bao lâu để xử lý?** Bộ đếm SLA nổi bật trên header (phân biệt rõ `Quá hạn` vs `Còn X phút`).
4. **Nguyên nhân khả dĩ là gì?** Nguyên nhân khả dĩ có gắn `evidence_id` và Panel Trợ lý AI mở ngay 1 click bên phải.
5. **Cần làm gì tiếp theo?** Thanh thao tác ngữ cảnh chỉ hiển thị hành động hợp lệ theo trạng thái và quyền (`Tiếp nhận`, `Giao việc / Chuyển đội`, `Trợ lý AI`, `Đề xuất xử lý`, `Đo lại`, `Đóng sự cố`).

## 2. Tách Bạch 6 Trạng Thái & Bảo Vệ Tính Nhất Quán

- Hiển thị riêng 6 trạng thái: **Sự cố**, **Phân công**, **Phê duyệt HITL**, **Thông báo (Outbox)**, **Phục hồi dữ liệu**, **Đồng bộ OpenMetadata (Mock)**.
- **Chống xung đột đồng thời:** Kiểm tra `expected_version` phía backend, trả HTTP `409 Conflict` khi hai người cùng sửa sự cố.
- **Chống double-click:** Khóa `inFlight` phía frontend + bảng `spm05_idempotency` phía backend.
- **Chặn đóng sai điều kiện:** Không cho đóng lý do `đã sửa` nếu chưa có bằng chứng đo lại `PASS` hoặc chưa xác minh đủ toàn bộ tài sản downstream (`HTTP 400`).
