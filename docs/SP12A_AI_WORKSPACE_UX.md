# SP-12A — Thiết kế & Kiểm chứng UX Không gian Điều tra AI (Sticky Independent-Scroll Workspace)

**Mã nguồn giao diện:**
- `datamind_deploy/spm05_workspace.html` (Avatar menu `#btnUserAvatar` + `#avatarDropdown`)
- `datamind_deploy/static/spm05/components.css` (`.ai-sticky-drawer`, `.ai-resize-handle`, `.ai-chat-history`, `.ai-drawer-composer`, `.ai-drawer-fullscreen`)
- `datamind_deploy/static/spm05/ai_advisor_view.js`
- `datamind_deploy/static/spm05/personal_ai_view.js`
- `datamind_deploy/static/spm05/incident_view.js`, `datamind_deploy/static/spm05/app.js`

---

## 1. Các Nâng cấp UX Bắt buộc của Product Owner Đã Hoàn thiện

1. **Khung Trợ lý AI Sticky & Cuộn Độc lập (`#incidentAiDrawer`):**
   - `position: sticky; top: 68px; height: calc(100vh - 88px);` — chiều rộng mặc định **`420px`** (`--ai-drawer-w`), có thanh kéo resize (`.ai-resize-handle`, dải `340px..680px`) và nút **Toàn màn hình** (`.ai-drawer-fullscreen`).
   - Header cố định chứa dropdown chọn kết nối/model cá nhân (`#aiDrawerConnSelect`), nút **Cấu hình AI**, **+ Mới**, **Xóa** (có hộp thoại xác nhận).
   - Vùng lịch sử hội thoại (`#aiChatHistory`) dùng `flex: 1 1 auto; min-height: 0; overflow-y: auto; overscroll-behavior: contain;` — cuộn độc lập hoàn toàn, **giữ nguyên vị trí đọc** khi người dùng cuộn lên trên (chỉ tự cuộn xuống khi đang ở gần đáy `<= 48px`).
   - Khung nhập cố định phía dưới: hỗ trợ nhiều dòng (`<textarea>`), **`Enter` gửi / `Shift+Enter` xuống dòng**, phản hồi **SSE Streaming**, nút **Dừng (`AbortController`)**, sao chép phản hồi & sao chép khối mã SQL, hiển thị Markdown an toàn (`UI.esc()`), và chip dẫn chứng `[EV-...]` mở chi tiết Bằng chứng hệ thống.
2. **Trạng thái Chưa Cấu hình Trung thực:**
   - Hiển thị `"Chưa kết nối mô hình AI"` kèm nút CTA chính **`"Thiết lập AI"`** và nút phụ **`"Xem Bằng chứng hệ thống"`**.
   - Loại bỏ hoàn toàn câu trả lời AI 11 phần giả và nút `"Mô phỏng mất AI (Fallback)"` khỏi giao diện vận hành.
3. **Đổi Tài khoản & Xóa Cache:**
   - Chuyển đổi `#identitySelect` lập tức hủy stream AI đang chạy, xóa sạch `state.aiConnections` / `state.activeConversationId`, đóng hội thoại cũ và tải riêng dữ liệu của tài khoản mới.

---

## 2. Kết quả Kiểm chứng Trình duyệt Thực tế (3 Độ phân giải + Dark/Light Mode)

Chạy kiểm chứng trực tiếp trên máy chủ local `http://127.0.0.1:8772/` với trình duyệt thật:

| Hạng mục đo đạc | 1366×768 (Light) | 1440×900 (Light) | 1920×1080 (Dark) | Kết quả |
|---|---|---|---|---|
| Chiều rộng `#incidentAiDrawer` | `420px` (`x=907`) | `420px` (`x=981`) | `420px` (`x=1432.5`) | **PASS** |
| Chống tràn ngang (`scrollWidth <= innerWidth`) | `1351 <= 1366` | `1425 <= 1440` | `1905 <= 1920` | **PASS** |
| Cuộn độc lập (`top` sau khi cuộn trang 400px) | Sticky `68px` | `388.6px` → Sticky `68px`, `chat.scrollTop=0` | Sticky `68px` | **PASS** |
| Trạng thái chưa cấu hình (0 câu trả lời giả, 0 nút mô phỏng) | Xác minh | Xác minh | Xác minh | **PASS** |
| Đổi tài khoản (`usr_de_bank` → `usr_st_fin`) cô lập kết nối & xóa cache | — | `usr_st_fin` thấy `0` kết nối | — | **PASS** |

> **Ghi chú cải thiện đã xử lý ngay sau phiên Browser QA:** Cập nhật `personal_ai_view.js` tự tải lại thẻ kết nối ngay khi kiểm thử kết nối trả lỗi HTTP 503 để badge cập nhật tức thì sang `ERROR` không cần tải lại trang, và bổ sung lắng nghe sự kiện `hashchange` trong `app.js`.

---

## 3. Ảnh chụp Màn hình Xác minh Thực tế (`docs/screenshots/sp12a/`)

*(Không tạo bất kỳ ảnh chụp giả lập kết nối LLM thành công nào; ảnh lỗi kết nối phản ánh đúng phản hồi HTTP 503 thật khi cổng Ollama `19999` chưa mở.)*

1. **Trạng thái chưa cấu hình & Sticky Panel (`1440x900`):** `docs/screenshots/sp12a/01_unconfigured_ai_sticky_1440x900.png`
2. **Trang Cài đặt cá nhân → Kết nối AI (chưa có kết nối):** `docs/screenshots/sp12a/02_personal_ai_settings_empty.png`
3. **Danh mục 11 Nhà cung cấp Chính + 4 Extension + Cảnh báo Self-Hosted:** `docs/screenshots/sp12a/03_provider_catalog_list.png`
4. **Form Modal Thêm kết nối AI cá nhân:** `docs/screenshots/sp12a/04_add_connection_form_modal.png`
5. **Trạng thái Lỗi Kết nối Thật (`PROVIDER_UNAVAILABLE` HTTP 503):** `docs/screenshots/sp12a/05_connection_error_state.png`
6. **Không gian Điều tra AI Cuộn Độc lập (`1366x768`, Light Mode):** `docs/screenshots/sp12a/06_ai_workspace_independent_scroll_1366x768.png`
7. **Không gian Điều tra AI (`1920x1080`, Dark Mode):** `docs/screenshots/sp12a/07_ai_workspace_dark_1920x1080.png`
