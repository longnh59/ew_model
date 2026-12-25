# BUGS — Phiếu lỗi, Nợ kỹ thuật & Quyết định chờ (SP-17 & SP-18)

## 1. Lỗi phát hiện & trạng thái xử lý

| Mã | Mức độ | Phân loại | Vị trí | Mô tả & Tác động | Trạng thái |
|---|---|---|---|---|---|
| `BUG-UX-01` | Medium | Lỗi A11y / UX | `datamind_deploy/static/spm05/incident_view.js:317` & `components.css:493` | Các tab sự cố `[role="tab"]` thiếu thuộc tính `aria-selected`; thanh `.tabs` dùng `overflow-x: auto` làm cắt tab `5. Lịch sử` tại `1366×768` | **ĐÃ SỬA** trên `feat/sp18-ai-action-plans` (thêm `aria-selected`, đổi sang `flex-wrap: wrap`). |
| `BUG-UX-02` | Low | Lỗi UX bàn phím | `datamind_deploy/static/spm05/config_center_view.js` | Form thêm kết nối `#dbForm` và panel nhập OM `#omImportPanel` không đóng được bằng phím `Escape` (chỉ đóng bằng nút Hủy/Đóng) | **ĐÃ SỬA** trên `feat/sp18-ai-action-plans` (bắt `Escape`, đóng form và trả focus về nút mở). |
| `TD-SP17-01` | Low | Nợ kỹ thuật | `datamind_deploy/sp17_om_source_import.py` | Trong chế độ `OFFLINE_FIXTURE`, bộ duyệt catalog trả cả thực thể `dashboard` (`bi.*`) chung danh sách chọn bảng (`step_8_shot_1.png`) | Mở — khuyến nghị lọc `a.get("type") == "table"` ở vòng bảo trì sau. |
| `TD-UX-01` | Low | Nợ kỹ thuật | `datamind_deploy/static/spm05/components.css` | Ở `1920×1080`, hộp nhập prompt đang tắt của panel AI nằm dưới mép gấp `1080px` nếu header & status strip cao; ở `1366×768` bảng `/#/my_workspace` phải cuộn ngang để thấy cột `SLA còn lại` | Mở — theo dõi trong đợt tối ưu layout tiếp theo. |
| `TD-QA-01` | Info | Giới hạn sandbox | Browser subagent | Sandbox trình duyệt không hỗ trợ `page.evaluate`, nên kiểm tra tràn ngang dựa trên `boundingBox()` + `mouse.wheel(500, 0)` thay vì đọc trực tiếp `scrollWidth`; chưa đo tự động zoom 125%/200% | Mở — chạy lại bằng Playwright đầy đủ trên CI / máy DEV. |

## 2. Quyết định nghiệp vụ còn chờ (`Q-xx`) — không tự quyết trong sprint

- **`Q-26`**: Ánh xạ chính thức Role OpenMetadata → vai trò EW và chính sách multi-team.
- **`Q-57`**: Chính sách xử lý cảnh báo P1 / mẫu nhỏ `INSUFFICIENT_DATA` theo nghiệp vụ.
- **`Q-58`**: Kênh gửi thông báo vận hành chính thức (mặc định giữ `dry_run=true`).
- **`Q-59` & TTL**: Quy tắc tự động hóa hay bắt buộc đóng thủ công, thời hạn hiệu lực bằng chứng đo lại.
