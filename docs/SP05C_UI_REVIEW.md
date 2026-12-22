# SP-05C · Đánh giá Giao diện & Trải nghiệm Vận hành (UI/UX Review)

## 1. Cải tiến so với SP-05B (9 màn hình → 3 khu vực)

| Tiêu chí | Trước (SP-05B) | Sau (SP-05C) |
|---|---|---|
| Số màn hình phải chuyển để xử lý 1 sự cố | 6 tab riêng (`Incident Detail` → `Evidence` → `Lineage` → `AI` → `Assignment` → `Verification`) | **1 trang Hồ sơ sự cố thống nhất** + AI Diagnostic side panel cố định bên phải |
| Ngôn ngữ & nhãn nghiệp vụ | Còn nhiều tiêu đề tiếng Anh (`My Tasks`, `Team Queue`, `Verification & Closure`) | **Ưu tiên tiếng Việt nhất quán** (`1. Công việc của tôi`, `2. Hồ sơ sự cố`, `3. Giám sát tích hợp`) |
| Trực quan hóa dữ liệu | Chỉ có bảng số khô | **Biểu đồ SVG động** vẽ chuỗi lịch sử, đường ngưỡng nét đứt và dấu hình thoi đỏ cho điểm bất thường |
| Cô lập bằng chứng | Gộp chung 1 khối bằng chứng | **3 khối rõ ràng:** `1. Bằng chứng gốc (Bất biến)`, `2. Bằng chứng đo lại (Cùng kỳ)`, `3. Sức khỏe hiện tại` |
| Trợ năng & Điều hướng | Chỉ click chuột | **Phím tắt `1`/`2`/`3`**, **`j`/`k`** đổi sự cố, `Escape` đóng hộp thoại, `:focus-visible`, ký hiệu đi kèm màu (`▲/◆/●/✓/✕/⏱/◔`) |
| Kiểm chứng bằng nguồn thật | Bấm đo lại luôn tự PASS | **Hiển thị rõ trạng thái nguồn** và phân biệt rành mạch nhánh **Đo lại thất bại (cảnh báo vàng)** vs **Đo lại thành công (xanh lá)** |

## 2. Ảnh chụp thực tế đã xác minh trên trình duyệt (Host-Verified, `1440x900`)

1. **Khu vực 1 — Công việc của tôi** (5 thẻ KPI, 5 bộ lọc nhanh, 4 sự cố thật từ EW Engine, trạng thái nguồn rõ ràng):
   - `browser_evidence/50c90217-2559-4a97-adc3-25181fb0f502/final_step_14.png`
2. **Khu vực 2 — Hồ sơ sự cố P1 · Biểu đồ metric SVG · Bằng chứng 3 khối · AI Diagnostic · Đo lại thất bại (EW FAIL 0.073)**:
   - `browser_evidence/50c90217-2559-4a97-adc3-25181fb0f502/final_step_32.png`
3. **Khu vực 2 — Đo lại thành công (EW PASS 0.020) · Bằng chứng gốc bất biến (`0.073`) · Lineage · Xác nhận đóng thủ công (`Resolved`) · Timeline**:
   - `browser_evidence/50c90217-2559-4a97-adc3-25181fb0f502/final_step_42.png`
4. **Khu vực 3 — Giám sát tích hợp · Sức khỏe Connector · Hàng đợi Outbox / Retry / DLQ · Audit lọc theo quyền**:
   - `browser_evidence/50c90217-2559-4a97-adc3-25181fb0f502/final_step_51.png`

## 3. Lỗi trực quan đã phát hiện và khắc phục trong quá trình kiểm thử

- Trong ảnh chụp thử lần 1 ở side panel AI (`390px`), chuỗi định danh dài không dấu cách (`dwh.public.raw_giao_dich.col_so_dinh_danh_masked`) chạm mép phải thẻ `[F-01]`. Đã bổ sung `overflow-wrap: anywhere` cho `.ai-side` (`om_workspace_ui.html:291`, commit `0cd4283`).
- Xác nhận toàn bộ 3 độ phân giải `1366x768`, `1440x900`, `1920x1080` đều đạt **`overflowPx = 0`** và **`0` lỗi JS console**.
