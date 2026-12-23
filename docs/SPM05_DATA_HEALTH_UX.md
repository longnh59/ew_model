# SP-M05 — Trải Nghiệm Công Việc Của Tôi & Sức Khỏe Dữ Liệu (My Workspace & Data Health UX)

- **Vai trò:** Agent 4 — Senior Frontend Engineer & Data Visualization Specialist
- **Mã nguồn:** `datamind_deploy/om_spm05_service.py`, `datamind_deploy/static/spm05/workspace_view.js`, `datamind_deploy/static/spm05/data_health_view.js`.

---

## 1. Màn Hình Công Việc Của Tôi (Màn Hình Mặc Định)

- Tối đa **4 KPI chính** ở đầu trang: Sự cố khẩn cấp (P1), Sắp quá hạn/Quá hạn SLA, Đang xử lý, Chờ tôi phê duyệt.
- Danh sách sắp xếp ưu tiên tự động từ backend (`P1 -> quá hạn -> SLA còn lại ít nhất -> chưa tiếp nhận -> thời điểm phát hiện`).
- Đạt tiêu chí **tìm P1 trong `<= 2` thao tác** và **tiếp nhận sự cố trong `<= 2` thao tác** ngay tại danh sách hoặc trong hồ sơ sự cố.
- Hỗ trợ chuyển phạm vi Cá nhân / Team / Tất cả, tìm kiếm, bộ lọc mức độ, Saved View (`P1 khẩn cấp`) và phân trang; giữ nguyên bộ lọc khi quay lại từ trang chi tiết sự cố.

## 2. Sức Khỏe Dữ Liệu & Airflow-Style Status Grid

- Hỗ trợ drill-down `Enterprise -> Domain -> Data Product -> Table -> Monitor -> Incident`.
- **Không tự tạo Data Quality Score mơ hồ:** Chỉ hiển thị tỷ lệ thành phần rõ tử/mẫu (`pass_count / evaluated_count`), loại trừ `NOT_EVALUATED` và `INSUFFICIENT_DATA` khỏi tử số `PASS`.
- **Status Grid 9 trạng thái tách biệt:** `PASS`, `WARN`, `FAIL`, `SHADOW`, `SKIP`, `MAINTENANCE`, `INSUFFICIENT_DATA`, `NOT_EVALUATED`, `UNKNOWN` — mỗi ô có ký hiệu riêng, viền riêng và click mở Drawer bằng chứng chi tiết; `NOT_EVALUATED` không bao giờ tô màu xanh.
- **Chi tiết Asset:** Hiển thị owner, team, tier, liên kết OpenMetadata mô phỏng, đồ thị SVG Lineage, biểu đồ SVG lịch sử 90 ngày và danh sách sự cố liên quan.
