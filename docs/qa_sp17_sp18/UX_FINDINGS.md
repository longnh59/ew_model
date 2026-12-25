# Ghi chú Trải nghiệm Người dùng (UX Findings — SP-18.1)

1. **Thống nhất 1 giao diện chính thức (`http://127.0.0.1:8765`):**
   - Trước đây `live_lab` chiếm cổng `8765` và Operator Workspace chạy ở `8766` / `8780` gây nhầm lẫn (người dùng mở nhầm `live_lab` cũ và thấy thông báo fallback LLM giả & thanh domain 2 dòng lẻ).
   - **Đã xử lý:** Chuyển script khởi động mặc định (`start_operator_demo.ps1/.bat/.sh`) và tài liệu sang cổng **`8765`** cho **Operator Workspace**; dừng server demo cũ; bổ sung hiển thị `SP-18.1 · DEMO · branch@short_sha` ở chân thanh sidebar và thẻ **Thông tin hệ thống** tại tab `Quản trị -> 0. Vận hành liên tục`.
2. **Theo dõi tiến trình Agent (SP-18.1):**
   - Nâng cấp tab Phương án & Drawer `Chi tiết / Diff / Tiến trình Agent` (`ai_advisor_view.js`) hiển thị rõ: nguồn AI/model/request_id, phiên bản & `canonical_hash`/`approved_hash`, người lập/người duyệt/`approved_at`, bước allowlist có badge `tool_code`, timeline `started_at → finished_at`, badge trạng thái mới, `before_snapshot` vs `after_snapshot`, `evidence_ids`, `unverified_downstreams`, `blocked_reason`, cùng 4 nút có hộp thoại xác nhận R-13: **Xác nhận bước thủ công**, **Hủy tác vụ**, **Đối soát**, **Thử lại**.
3. **Đưa kiểm thử UI sang Playwright thực (`sp13_browser.py`):**
   - Đã gỡ test soi chuỗi JS `test_05_bug_ux_01_02_regressions` khỏi `test_sp18_ai_action_plans.py`.
   - Đã bổ sung `check_sp17_sp18_playwright` trong `sp13_browser.py` dùng `browser.new_context()` độc lập cho từng vai trò (`admin`, `mgr-exec`, `de-bank`, `own-bank`, `ops-core`).
4. **Hạng mục UX chuyển tiếp (`live_lab` -> Operator Workspace):**
   - Xem Backlog `MIG-01..MIG-05` trong [../LIVE_LAB_VS_WORKSPACE_MATRIX.md](../LIVE_LAB_VS_WORKSPACE_MATRIX.md) (heatmap 3 tầng, bộ lọc nhanh `db_type`, chi tiết phân đoạn 34 tỉnh, lưới Airflow-style Grid dùng dữ liệu `sp07_scheduler_run`).
5. **Ghi nhận từ QA Chrome thực tế (`http://127.0.0.1:8765`, ảnh `evidence/screenshots/sp18_1_plan_execution.png`):**
   - **Đã sửa ngay:** Thẻ tóm tắt kế hoạch trước đó hiển thị `Hash hiện tại: — · Hash đã duyệt: Chưa duyệt` trong khi drawer chi tiết hiển thị đúng `Approved Hash`. Đã bổ sung join thông tin `sp18_plan_revision` trong `get_incident_detail`.
   - **Ghi nhận polish nhỏ (không chặn nghiệp vụ):** (a) Toast góc dưới phải đè nhẹ lên cạnh phải nút `Hủy tác vụ` khi drawer đang mở; (b) bảng kết nối tại `/#/sources` có cuộn ngang nhẹ ở viewport `1366x820` khi đường dẫn SQLite cục bộ dài; (c) đổi danh tính trên `#identitySelect` luôn điều hướng về `#/my_workspace` (hành vi an toàn để tránh lộ trang domain cũ).
