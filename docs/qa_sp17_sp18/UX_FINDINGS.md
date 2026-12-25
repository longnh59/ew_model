# UX_FINDINGS — Quan sát UX & Accessibility trên trình duyệt Chrome thật

- **URL:** `http://127.0.0.1:8766/` (Operator Workspace, độc lập với Live Lab cổng `8765`).
- **Độ phân giải đã kiểm tra:** `1366×768` (Light mode) và `1920×1080` (Dark mode).
- **Lỗi Console / Network API (`>= 400`):** `0` console error, `0` lỗi API trên tổng `21` request tại `/#/sources` và `34` request tại `/#/incident/INC-003`.

## Bảng đo theo tác vụ & vai trò

| Tác vụ | Vai | Kết quả | Quan sát chính |
|---|---|---|---|
| Kiểm tra `/#/sources` chỉ đọc & ẩn bí mật | Data Engineer (`sess-de-bank`) | PASS | Không thấy `#btnOpenOmImport`, `#newDatabase`; cột địa chỉ hiển thị `Đã ẩn theo quyền`; không rò rỉ host hay `password_env` |
| Mở trình chọn OM từ `/#/sources` | Administrator (`sess-admin-sys`) | PASS | Nút chính `Nhập từ OpenMetadata` và phụ `Thêm thủ công` rõ ràng; tải `Trang 1 · 10/65 bảng · OFFLINE_FIXTURE` |
| Kiểm tra form PostgreSQL thủ công | Administrator (`sess-admin-sys`) | PASS | Tự điền cổng `5432`, hiện đúng các trường máy chủ và nhãn chỉ nhập tên biến môi trường mật khẩu |
| Kiểm tra trạng thái AI chưa cấu hình | Administrator (`sess-admin-sys`) | PASS | Hiện `Chưa kết nối mô hình AI`, nút gửi bị khóa, `0` câu trả lời giả |
| Mở modal `+ Tạo phương án mới` | Administrator (`sess-admin-sys`) | PASS | Checkbox `Gửi phê duyệt ngay` mặc định **bỏ chọn** (`DRAFT`), nhấn `Escape` đóng modal và trả focus đúng về `#btnTabNewPlan` |
| Đổi giao diện Sáng / Tối | Administrator (`sess-admin-sys`) | PASS | `data-theme="dark"` hiển thị rõ tương phản ở `1920×1080`, không tràn ngang |

## Điểm hạn chế & Cải tiến đã áp dụng

1. **`aria-selected` & cắt tab tại `1366×768`:** Đã sửa trong `incident_view.js` và `components.css` (`flex-wrap: wrap`).
2. **Đóng form inline bằng `Escape`:** Đã thêm xử lý `Escape` cho `#omImportPanel` và `#dbForm` trong `config_center_view.js`.
3. **Chưa kiểm chứng trực tiếp bằng người dùng thật:** Các số đo hiện tại đến từ agent mô phỏng vận hành trên trình duyệt thật (Chromium), không thay thế nghiên cứu người dùng thật.
4. **Zoom 125%/200% & WCAG toàn diện:** Chưa có công cụ đo tự động WCAG đầy đủ trong sandbox -> **KHÔNG tuyên bố đạt WCAG toàn bộ**.
