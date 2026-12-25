# SP-M05 — Hướng Dẫn Chạy Demo Cục Bộ & Trải Nghiệm Theo 6 Vai Trò (5 Phút)

## 1. Khởi Động Nhanh Trên Máy Cá Nhân (Windows / Linux / macOS)

- **URL mặc định:** `http://127.0.0.1:8766/` (độc lập hoàn toàn với `live_lab` tại cổng `8765`).
- **Health check:** `http://127.0.0.1:8766/health` | **Design System Showcase:** `http://127.0.0.1:8766/showcase`
- **Không yêu cầu:** Docker, OpenMetadata thật, API key, database ngoài hay Internet.

```powershell
# Cách 1 (Windows — khuyên dùng): Nhấp đúp start_operator_demo.bat hoặc chạy PowerShell:
.\start_operator_demo.ps1

# Nếu cổng 8766 đang bận, đổi sang cổng 8767:
.\start_operator_demo.ps1 -Port 8767

# Dừng ứng dụng: nhấn Ctrl+C trong cửa sổ terminal.
```

Dữ liệu demo lưu bền vững tại `datamind_deploy/.demo_data/spm05_demo.db` (giữ nguyên trạng thái sau khi khởi động lại server; hỗ trợ đặt lại có xác nhận ở màn hình **Quản trị vận hành** với vai trò `Administrator`).

---

## 2. Hướng Dẫn Trải Nghiệm Theo 6 Vai Trò (5 Phút)

### 2.1. Tôi là Data Engineer thì bắt đầu từ đâu?
1. Chọn danh tính **`Kỹ sư Dữ liệu — Ngân hàng & Tài chính` (`sess-de-bank`)** ở góc trên bên phải.
2. Màn hình mặc định **Công việc của tôi** hiển thị ngay 4 KPI và danh sách sự cố ưu tiên P1 trên đầu (`INC-001` Batch 126 triệu dòng, `INC-003` NULL 7,3%).
3. Bấm **Tiếp nhận** trên `INC-001` hoặc mở chi tiết `INC-003` -> xem 5 tab (Tổng quan, Bằng chứng, Ảnh hưởng & Lineage, AI & Phương án, Lịch sử).
4. Bấm **Phân tích ngay** ở bảng **Trợ lý AI** bên phải (1 click) để xem chẩn đoán 11 mục có gắn `evidence_id` -> bấm **Đề xuất xử lý** lập kế hoạch kèm rollback và gửi phê duyệt (`PENDING_APPROVAL`).
5. Sau khi Data Owner phê duyệt, quay lại Engineer -> bấm **Chạy thử Dry-Run** -> sang Tab **2. Bằng chứng**, chọn trạng thái nguồn giả lập `Đã khắc phục hoàn toàn (PASS)` -> bấm **Đo lại ngay** -> bấm **Đóng sự cố**, tích chọn đủ downstream và xác nhận đóng thủ công.

### 2.2. Tôi là Data Steward thì cấu hình cảnh báo thế nào?
1. Chọn danh tính **`Data Steward — Tài chính & Ngân hàng` (`sess-st-fin`)**.
2. Mở mục **Cấu hình giám sát** -> chọn tab **Trình hướng dẫn tạo Monitor (6 bước)**.
3. Đi lần lượt 6 bước: Chọn tài sản -> Chọn 1 trong 16 mục tiêu DQ -> Chọn 1 trong 32 mẫu tiếng Việt -> Cấu hình ngưỡng & metric đầu vào -> **Bước 5: Chạy kiểm tra thử (Dry-Run)** (thử xóa 1 metric bắt buộc để thấy báo lỗi rõ ràng) -> **Bước 6: Lưu chế độ `SHADOW`** (an toàn, không gửi thông báo vận hành).

### 2.3. Tôi là Data Owner thì phê duyệt thế nào?
1. Chọn danh tính **`Data Owner — Khối Ngân hàng & Tài chính` (`sess-own-bank`)**.
2. Ngay trên **Công việc của tôi**, bảng **Chờ phê duyệt phương án** hiển thị các kế hoạch `PENDING_APPROVAL` (ví dụ `PLAN-002` của `INC-005` hoặc kế hoạch Engineer vừa gửi).
3. Bấm **Xem & Duyệt** -> rà soát bằng chứng, các bước và phương án rollback -> bấm **Phê duyệt** (hoặc **Từ chối** kèm lý do bắt buộc).

### 2.4. Tôi là Data Platform Ops thì theo dõi sự cố thế nào?
1. Chọn danh tính **`Data Platform Ops — Điều phối toàn hệ thống` (`sess-ops-core`)** (có phạm vi cả 5 domain).
2. Vào **Trung tâm sự cố** để lọc theo tab `Quá hạn SLA`, `Sự cố gốc`, `Sự cố ảnh hưởng`, `Chờ xác minh phục hồi`.
3. Kiểm tra tình huống `INC-011` (tài sản thiếu owner `aux_telecom_t10` được đưa vào `OWNERLESS_QUEUE`), `INC-014` (thông báo gửi thất bại đang nằm ở `DEAD_LETTER` trong Outbox), và thực hiện chuyển giao sự cố giữa hai đội hợp lệ.

### 2.5. Tôi là Manager thì xem báo cáo thế nào?
1. Chọn danh tính **`Quản lý điều hành — Tổng hợp KPI & SLA` (`sess-mgr-exec`)**.
2. Vào **Sức khỏe dữ liệu** để xem tổng quan 5 domain (với công thức rõ ràng `pass_count / evaluated_count`), chuyển sang **Status Grid (Airflow)** 9 trạng thái và xem xu hướng.
3. Lưu ý: Vai trò `Manager` ở chế độ chỉ đọc — không hiển thị nút sửa cấu hình kỹ thuật và mọi yêu cầu ghi cấu hình đều bị backend chặn `HTTP 403`.

### 2.6. Tôi là Administrator thì kiểm tra đồng bộ và audit ở đâu?
1. Chọn danh tính **`Quản trị hệ thống` (`sess-admin-sys`)**.
2. Mở mục **Quản trị vận hành** để kiểm tra 4 tab: **User, Team & Ownership (OpenMetadata)** (gồm cả danh sách tài sản thiếu owner / owner ngừng hoạt động), **Chính sách, Bảo trì & Quyết định chờ Q**, **Đồng bộ & Outbox / DLQ**, và **Nhật ký kiểm toán (Audit Log)**.
3. Khi cần làm mới buổi demo, bấm **Đặt lại dữ liệu Demo** và xác nhận trong hộp thoại modal.

## SP-16 · Thêm database vào Operator Workspace

Mở **Nguồn dữ liệu** ở thanh bên hoặc `http://127.0.0.1:8766/#/sources`. Đây là màn hình đăng ký kết nối đến cơ sở dữ liệu đã tồn tại. Live Lab trên cổng 8765 dùng cấu hình riêng.

- **Data Engineer** có thể chọn nguồn đã khai báo để tạo giám sát. Muốn thêm nguồn trong demo, đổi danh tính sang **Quản trị hệ thống**, mở lại **Nguồn dữ liệu** rồi bấm **+ Thêm database**. Trên máy chủ, cần quyền `manage_governance`. Quyền `view_governance` cho phép kiểm tra các kết nối đã lưu.
- **SQLite / DuckDB** dùng đường dẫn tệp trên máy chạy EW. Sau khi lưu, chọn **Kiểm tra → Khám phá bảng → Tạo giám sát**. DuckDB cần driver. Các tệp trong máy cá nhân phải được máy chủ EW truy cập được.
- **PostgreSQL, MySQL/SingleStore, SQL Server, Oracle, ClickHouse** dùng host, cổng, database, schema nếu có, tài khoản chỉ đọc và tên biến môi trường chứa mật khẩu trên máy chủ. Không nhập mật khẩu trực tiếp. **Kiểm tra cấu hình** chỉ kiểm tra tham số và driver. Cần xác minh truy cập thật ở môi trường triển khai. Chức năng khám phá bảng trên trang này dành cho nguồn tệp.
- **OpenMetadata** cung cấp danh mục tài sản, quan hệ và thông tin phân quyền khi EW dùng adapter REST. Kiểm tra mốc đồng bộ trên trang nguồn. Đồng bộ danh mục không sao chép kết nối hoặc mật khẩu vào EW. Bản demo mặc định sử dụng danh mục mô phỏng.
