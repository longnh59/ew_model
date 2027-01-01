# SP-26: Bộ dữ liệu đủ tầng, lineage và lỗi mẫu cho 32 mẫu cảnh báo

Tài liệu này mô tả bộ dữ liệu kiểm thử dùng để kiểm tra toàn bộ mẫu cảnh báo của EW, cách EW đọc lineage từ OpenMetadata và các quy tắc đo bổ sung. Người đọc là người vận hành DEV và người kiểm thử.

## 1. Quyết định

| Mã | Nội dung | Nguồn | Trạng thái |
|---|---|---|---|
| DEC-79 | EW đọc lại lineage khi lần đọc trước đã quá 900 giây. Trước đó, làm mới tự động chỉ đọc lineage một lần khi khởi động. Bảng đọc lỗi giữ lineage của lần trước và lỗi được ghi log. Bảng của schema hệ thống không được đọc lineage | Kiểm tra DEV: lineage có trong OpenMetadata nhưng không được cập nhật ở EW | Chờ xác nhận chu kỳ (Q-81) |
| DEC-80 | Giám sát cấu trúc bảng (DQ-09) và cơ cấu giá trị (DQ-08) tự lấy mốc so sánh từ dữ liệu hiện tại khi lưu. DQ-08 dùng tối đa 14 kỳ trước kỳ mới nhất. Sửa giám sát không đổi mốc, trừ khi đổi cột của DQ-08 hoặc người dùng chọn lấy mốc mới | Trước đó giao diện không có cách nhập mốc nên hai nhóm này không kết luận được | Áp dụng |
| DEC-81 | Các mẫu DQ04-T02, DQ07-T02, DQ08-T02, DQ10-T01, DQ14-T02 có phép đo riêng, không dùng chung với mẫu còn lại của nhóm | Chỉ số bắt buộc trong `dq_scenario_catalog.json` | Áp dụng |
| DEC-82 | Quản trị viên duyệt được mọi yêu cầu tên miền AI, kể cả yêu cầu của chính mình; tên miền quản trị viên tự thêm có hiệu lực ngay. Quản trị viên thêm, sửa, xóa được nhà cung cấp AI | Yêu cầu của người phụ trách hệ thống | Áp dụng, thay quy tắc cũ tại SP-15 |

## 2. Bộ dữ liệu

Schema `ew_qa_full` nằm trong PostgreSQL của bộ demo, gồm 26 bảng, 35 kỳ dữ liệu tổng hợp. Bảng nghiệp vụ có sẵn không bị thay đổi.

| Tầng | Bảng |
|---|---|
| Danh mục | `dim_branch`, `dim_channel` |
| Nguồn | `src_customer`, `src_account`, `src_payment`, `src_order`, `src_order_item`, `src_loan`, `src_fx_rate` |
| Staging | `stg_customer`, `stg_account`, `stg_payment`, `stg_order`, `stg_loan` |
| Core | `core_customer`, `core_payment`, `core_order`, `core_balance`, `core_loan` |
| Mart | `mart_finance_ledger`, `mart_daily_revenue`, `mart_channel_kpi`, `mart_province_kpi`, `mart_loan_risk` |
| Theo dõi job | `etl_batch_core`, `etl_batch_mart` |

Lineage đi từ nguồn đến mart, kèm 2 pipeline và 2 dashboard. Bảng `mart_loan_risk` không có người phụ trách để kiểm tra mẫu DQ12-T02.

## 3. Thực hiện

| Bước | Lệnh | Kết quả |
|---|---|---|
| 1 | `bash sp24.sh full-load` | Tạo dữ liệu, khai báo bảng và lineage lên OpenMetadata, gắn bảng với kết nối `bank_dwh`. Khai báo lại lineage của bộ demo nhiều kho và liệt kê cạnh không khai báo được |
| 2 | `bash sp24.sh full-check` | Tạo 32 giám sát, đo trên dữ liệu đúng, gây từng lỗi rồi đo lại. Tạo thêm một giám sát có tỷ lệ trống tăng dần để kiểm tra dự báo (DEC-83). Kết thúc bằng việc gây lại toàn bộ lỗi để xem trên giao diện |
| 3 | `bash sp24.sh full-fix` | Nạp lại dữ liệu đúng cho kỳ lỗi để thực hiện Đo lại và đóng sự cố |
| 4 | `bash sp24.sh full-clean --drop-schema` | Tắt giám sát, đóng sự cố, xóa schema và khai báo trong OpenMetadata |

Một mẫu đạt khi thỏa cả hai điều kiện: dữ liệu đúng cho kết quả PASS và dữ liệu có lỗi mở sự cố. Tại thời điểm đo chỉ có một lỗi trong dữ liệu.

Các mẫu tạo ở chế độ Chính thức, vì vậy kênh thông báo đã bật sẽ nhận thông báo của các sự cố này.

## 4. Giới hạn của phép đo

| Mẫu | Giới hạn |
|---|---|
| DQ01-T02 | Đo độ trễ của watermark; không đọc trạng thái job |
| DQ02-T02 | Phát hiện nạp lặp qua số dòng tăng so với lịch sử; không đếm số lần nạp |
| DQ04-T02 | Quét mọi kỳ trước của bảng. Không áp dụng cho bảng chụp lại toàn bộ mỗi kỳ, vì khóa lặp giữa các kỳ là bình thường |
| DQ07-T02 | Chỉ kiểm tra bội số khi có nhập số dòng tối đa cho mỗi mã; để trống thì chỉ kiểm tra mã không tồn tại |
| DQ09-T02 | Phát hiện thay đổi ràng buộc bắt buộc nhập; không đọc khóa chính và cấu trúc partition |
| DQ11-T02 | Cần cột cuối kỳ dự kiến; không tự cộng đầu kỳ với phát sinh |
| DQ14-T02 | So tỷ lệ trống của segment cao nhất với ngưỡng 0,3 và 0,9; không so với lịch sử |

## 5. Nội dung cần xác nhận

| Mã | Nội dung | Phần chịu ảnh hưởng | Trạng thái |
|---|---|---|---|
| Q-81 | Chu kỳ đọc lại lineage 900 giây có phù hợp với số bảng thực tế | DEC-79 | Chờ xác nhận |
| Q-82 | Nguyên nhân các cạnh lineage chạm vào view của bộ demo không có trong OpenMetadata trên DEV | Bước 1 mục 3 | Chưa xác định |
