# SP-M05 — Hệ Thống Thiết Kế Giao Diện Doanh Nghiệp (Enterprise Design System)

- **Vai trò:** Agent 2 — Principal Product Designer & Frontend Architect
- **Tệp nguồn:** `datamind_deploy/static/spm05/tokens.css`, `components.css`, `components.js`, `api_client.js`, `showcase.html` (truy cập trực tiếp tại `http://127.0.0.1:8766/showcase`).

---

## 1. Nguyên Tắc Thiết Kế & Kiến Trúc Token

- **Phong cách:** Enterprise Data Platform tối giản, tương thích cảm quan OpenMetadata và nguyên tắc Carbon Design System; không dùng gradient lạm dụng, không dùng emoji làm bộ icon chính (dùng SVG nét mảnh 16px).
- **Typography tiếng Việt không CDN:** Tự host `IBM Plex Sans` & `IBM Plex Mono` từ `live_lab/static/fonts/` qua route `/static/fonts/*`, fallback system font; dùng `font-variant-numeric: tabular-nums` cho mọi bảng và KPI.
- **Thang Spacing nhất quán:** `4, 8, 12, 16, 24, 32, 48px` (`--sp-1..--sp-7`).
- **Light & Dark Mode:** Chuyển đổi mượt bằng thuộc tính `[data-theme="dark"]` trên `<html>`, bảo đảm độ tương phản WCAG 2.1 AA trên cả hai nền.
- **Bố cục chuẩn:** Sidebar trái `236px` có thể thu gọn (`64px`), Topbar `60px` (Breadcrumb, Global Search, Notification Center, Bộ chọn danh tính demo OpenMetadata), tối đa 4 KPI chính ở đầu màn hình.

## 2. Ngữ Pháp Trực Quan 9 Trạng Thái (Không Dùng Màu Làm Dấu Hiệu Duy Nhất)

| Trạng thái | Ký hiệu | Nhãn tiếng Việt | Quy tắc trực quan |
|---|---|---|---|
| `PASS` | `✓` | Đạt (PASS) | Xanh lá + viền liền |
| `WARN` | `!` | Cảnh báo (WARN) | Vàng hổ phách + viền liền |
| `FAIL` | `✕` | Lỗi (FAIL) | Đỏ + viền liền |
| `SHADOW` | `◎` / `S` | Chạy thử (SHADOW) | Tím + viền nét đứt (`dashed`) |
| `SKIP` | `–` | Bỏ qua (SKIP) | Xám trung tính |
| `MAINTENANCE` | `⚙` / `M` | Bảo trì | Xanh ngọc |
| `INSUFFICIENT_DATA` | `?` | Thiếu dữ liệu | Vàng + viền chấm (`dotted`) — **không bao giờ tô xanh** |
| `NOT_EVALUATED` | `○` / `·` | Chưa đánh giá | Nền xám nhạt + viền nét đứt — **tách biệt hoàn toàn khỏi PASS** |
| `UNKNOWN` | `?` | Không xác định | Xám đậm |

## 3. Accessibility (WCAG 2.1 AA) & Responsive

- Đáp ứng `1920x1080`, `1440x900`, `1366x768`, `1280x800`, `1024x768` và zoom 125% không tràn chữ tiếng Việt.
- `:focus-visible` rõ nét, focus trap trong Modal, phím `Escape` đóng Modal/Drawer và trả focus về phần tử kích hoạt.
- Tuân thủ tuyệt đối `AGENTS.md` R-08..R-13: `esc()` escape đủ 5 ký tự, không CDN ngoài, không inline `onclick=` / `style=`.
