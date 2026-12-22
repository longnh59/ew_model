# SP-05C · Hướng dẫn Vận hành & Chạy Demo Offline (3 Khu vực)

## 1. Khởi chạy Demo Offline bền vững trên đĩa

```powershell
cd datamind_deploy
python om_workspace_server.py --host 127.0.0.1 --port 8797 --db-dir .\demo_sp05c_data
```

- Mở trình duyệt tại `http://127.0.0.1:8797/`.
- Dừng máy chủ (`Ctrl+C`) rồi chạy lại đúng lệnh trên với cùng `--db-dir`: toàn bộ sự cố, phân công, trạng thái đóng, outbox và audit được khôi phục nguyên vẹn từ SQLite (`F-16`), không tạo trùng và không gửi lại thông báo cũ.

## 2. Quy trình xử lý trọn vẹn 1 sự cố trên 3 Khu vực

### Khu vực 1 — `1. Công việc của tôi` (phím tắt `1`)
- Xem 5 thẻ tổng quan (tổng sự cố, việc cá nhân, P1 mở, chờ xác minh, đã hoàn thành).
- Dùng 5 bộ lọc nhanh: **Tất cả việc nhóm**, **Việc cá nhân**, **P1 · Quá hạn / Sắp quá hạn**, **Chờ xác minh**, **Đã hoàn thành**.
- Bấm **Mở hồ sơ** (hoặc phím `2`) để vào trọn bộ hồ sơ sự cố.

### Khu vực 2 — `2. Hồ sơ sự cố` (phím tắt `2`, đổi sự cố bằng `j` / `k`)
Mọi thao tác xử lý nằm trên cùng một màn hình:
1. **Header & Tóm tắt tiếng Việt:** Xem mức ưu tiên, SLA, trạng thái OM/EW, người phụ trách và mô tả ngắn gọn nguyên nhân bất thường.
2. **Nhận việc & Giao việc:** Bấm **Nhận việc** hoặc chọn User/Team hợp lệ để **Giao việc** (hệ thống tự chặn nếu người nhận ngoài phạm vi hoặc đã thu hồi quyền).
3. **Biểu đồ chỉ số lịch sử & 3 khối bằng chứng:**
   - Quan sát biểu đồ SVG chuỗi lịch sử, đường ngưỡng nét đứt màu cam và các điểm bất thường hình thoi màu đỏ.
   - Đối chiếu tách bạch **1. Bằng chứng gốc (bất biến)**, **2. Bằng chứng đo lại (cùng kỳ)** và **3. Sức khỏe hiện tại**.
4. **Trợ lý AI (Side panel bên phải):** Bấm **Chạy AI đề xuất** hoặc **Thử mất LLM** để xem `Sự thật (Facts)`, `Giả thuyết`, `Bằng chứng còn thiếu` và `Hướng xác minh` (khóa cứng `SQL = 0`, không tự đổi trạng thái).
5. **Đo lại thực tế (F-20):**
   - Để nguyên trạng thái nguồn **Chưa khắc phục (vẫn lỗi)** và bấm **Đo lại thực tế** → xác nhận hệ thống báo **Đo lại VẪN LỖI (EW FAIL)**.
   - Chuyển trạng thái nguồn (demo) sang **Đã khắc phục hoàn toàn (đạt ngưỡng)** → bấm **Cập nhật nguồn** → bấm **Đo lại thực tế** → xác nhận **Đo lại ĐẠT (EW PASS → OM Success)** nhưng sự cố **chưa tự đóng** theo `Q-59`.
6. **Lineage & Đóng thủ công:** Tích đủ các tài sản downstream, chọn lý do đóng hợp lệ (`đã sửa`, `báo động giả`, `thay đổi có chủ đích`, `không xử lý`), nhập ghi chú xác minh và bấm **Xác nhận đóng sự cố**.

### Khu vực 3 — `3. Giám sát tích hợp` (phím tắt `3`)
- Theo dõi 5 chỉ số đồng bộ (`Publisher`, `Fake OM Transport`, `Outbox`, `DLQ`, `Chờ đối soát đóng`), bảng **Sức khỏe Connector nguồn**, bảng **Outbox / Retry / DLQ** và **Nhật ký Kiểm toán lọc theo quyền**.
