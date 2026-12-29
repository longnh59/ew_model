# SP-12 — Trình Hướng dẫn Cấu hình Monitor 10 Bước (16 Nhóm DQ)

> Từ SP-22, 10 bước dưới đây nằm trên một trang nhập duy nhất, chỉ hiện trường cần cho loại giám sát đã chọn. Nội dung kiểm tra của từng bước không đổi. Xem `docs/SP22_THAO_TAC_VA_AI_GHI.md`.

**Tệp mã nguồn:**
- Frontend: `datamind_deploy/static/spm05/monitor_gov_view.js`, `datamind_deploy/static/spm05/app.js`
- Backend API: `datamind_deploy/om_spm05_service.py` (`get_monitor_config_data`, `preview_monitor_wizard`, `save_monitor`)
- Routes: `datamind_deploy/om_workspace_server.py` (`GET /api/v2/monitors`, `POST /api/v2/config/databases/<id>/discover`, `POST /api/v2/monitors/preview`, `POST /api/v2/monitors`)
- Kiểm thử HTTP + UI hygiene: `datamind_deploy/test_sp12_16dq_e2e_matrix.py:test_03_10_step_monitor_wizard_http_api_and_ui_hygiene`

---

## 1. Luồng 10 Bước Có Cấu trúc (Không SQL tùy ý, Không JSON thô)

| Bước | Tên tiếng Việt | Nguồn dữ liệu & Kiểm tra hợp lệ |
|---|---|---|
| **1** | **Chọn kết nối nguồn** | Lấy danh sách kết nối chỉ đọc từ Connection Registry (`/api/v2/monitors` -> `connections`), hiển thị rõ dialect & trạng thái kiểm chứng (`VERIFIED_LOCAL` / `UNVERIFIED` / `CONNECTED`). |
| **2** | **Chọn DB / Schema / Bảng** | Chọn tài sản OpenMetadata + nút **"Khám phá bảng thực tế"** gọi `POST /api/v2/config/databases/<conn_id>/discover` hiển thị bảng & số dòng thực tế. |
| **3** | **Chọn loại cảnh báo (16 nhóm DQ)** | Chọn 1 trong 16 nhóm `DQ-01..DQ-16` và mẫu cảnh báo chuẩn trong 32 mẫu SP-M04. |
| **4** | **Chọn cột áp dụng** | Tự gợi ý nút chọn cột từ kết quả khám phá bảng Bước 2 (kèm kiểu dữ liệu) hoặc nhập tên cột đã xác thực định danh. |
| **5** | **Quy tắc & Tham số có cấu trúc** | Biểu mẫu có cấu trúc riêng cho từng nhóm DQ (`DQ-05` 6 loại quy tắc, `DQ-06` 4 loại nhất quán, `DQ-07` 4 loại tham chiếu, `DQ-08` PSI mode/version, `DQ-09` contract mode, `DQ-13` event/ingestion SLA, `DQ-15` cross-metric cols, `DQ-16` data contract). **Tuyệt đối không cho nhập SQL tùy ý hay JSON thô.** |
| **6** | **Phân vùng & Watermark** | Khai báo `partition_col`, `watermark_col`, chu kỳ nghiệp vụ (`D-1`, `D0`, `hourly`, `weekly`, `monthly`) theo múi giờ `Asia/Ho_Chi_Minh`. |
| **7** | **Baseline & Ngưỡng lịch sử** | Cửa sổ lịch sử (7–365 ngày), `consecutive_n`, cỡ mẫu tối thiểu `min_sample_size`, danh sách metric đầu vào khả dụng. |
| **8** | **Tier, Owner (OpenMetadata) & SLA** | Hiển thị chỉ đọc Owner / Team / Domain / Tier từ OpenMetadata (không tạo hệ thống user/owner song song). |
| **9** | **Kiểm tra thử & Backtest (Dry-Run)** | Gọi `POST /api/v2/monitors/preview`, hiển thị đầy đủ: (a) metric bắt buộc & metric còn thiếu, (b) trạng thái hỗ trợ dialect, (c) ước tính chi phí truy vấn nguồn (`cost_tier`, ghi chú push-down), (d) ngưỡng & backtest 30 ngày thực tế, (e) người/đội nhận thông báo, (f) tác động downstream. |
| **10** | **Xác nhận & Lưu SHADOW** | Tóm tắt toàn bộ cấu hình; mặc định lưu ở chế độ **`SHADOW`** an toàn (không phát thông báo vận hành), chặn kích hoạt `ACTIVE` nếu thiếu metric hoặc không có quyền `activate_monitor`. |

---

## 2. Tuân thủ Vệ sinh Giao diện & Bảo mật (AGENTS.md R-08..R-13)

- **0** thuộc tính `onclick="..."`, **0** `onchange="..."`, **0** `style="..."` nội tuyến trong `datamind_deploy/static/spm05/monitor_gov_view.js` (được kiểm tra tự động bằng regex trong `test_sp12_16dq_e2e_matrix.py`).
- Toàn bộ văn bản động đều đi qua `UI.esc(...)` chống XSS.
- Toàn bộ yêu cầu chứa `raw_sql` / `custom_sql` gửi tới `/api/v2/monitors/preview` hoặc `/api/v2/monitors` đều bị backend chặn với **HTTP 400**.
