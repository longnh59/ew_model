# SP-26: Đồng bộ test case, kết quả và profile từ OpenMetadata

Tài liệu mô tả phạm vi đồng bộ kiểm tra chất lượng giữa OpenMetadata và Early Warning (EW), các quy tắc kiểm tra khi liên kết bảng và khi bật giám sát, kèm các nội dung chờ xác nhận.

## 1. Quyết định

| Mã | Nội dung | Nguồn | Trạng thái |
|---|---|---|---|
| DEC-78 | Test case, test suite, kết quả và profile có ở OpenMetadata được đồng bộ sang EW ở chế độ chỉ đọc. EW không đo lại nội dung OpenMetadata đã kiểm tra. Kết quả Failed được mở thành sự cố trong EW. Giám sát của EW dành cho bảng chưa có test case hoặc cho dấu hiệu cần so sánh theo từng kỳ | Yêu cầu của người phụ trách sản phẩm | Đã cài đặt. Đã kiểm với OpenMetadata giả lập; chưa kiểm trên DEV |

## 2. Phân chia trách nhiệm giữa hai hệ thống

| Nội dung | OpenMetadata | EW |
|---|---|---|
| Khai báo test case, test suite, lịch chạy | Quản lý | Chỉ đọc |
| Kết quả test case và profile | Tạo và lưu | Đọc kết quả gần nhất |
| Đo theo từng kỳ dữ liệu, so với lịch sử, cảnh báo sau nhiều kỳ lỗi liên tiếp | Không thuộc phạm vi đồng bộ | Thực hiện bằng giám sát của EW |
| Phân công, phương án, phê duyệt, sửa dữ liệu, đo lại, đóng sự cố | Không thuộc phạm vi đồng bộ | Thực hiện |

## 3. Quy tắc đồng bộ

| Mã | Quy tắc |
|---|---|
| RULE-26-01 | Tiến trình web đọc test case cùng nhịp làm mới danh sách bảng (DEC-68). Bản sao nằm trong bộ nhớ và được đọc lại sau khi khởi động |
| RULE-26-02 | EW không yêu cầu `failedRowsSample` và loại `sampleData` ngay khi nhận, vì hai trường này chứa dòng dữ liệu thô |
| RULE-26-03 | Mỗi test case có tối đa một sự cố đang mở. Cùng một kết quả không mở lại sự cố đã đóng. Kết quả Failed mới sau khi đóng tạo sự cố mới |
| RULE-26-04 | Kết quả Aborted và test case chưa chạy chỉ được hiển thị, không mở sự cố |
| RULE-26-05 | Thao tác Đo lại trên sự cố từ OpenMetadata đọc kết quả mới nhất của test case. OpenMetadata chưa chạy lại thì hệ thống từ chối và nêu lý do |
| RULE-26-06 | Test case lỗi lại trước khi đóng sự cố thì kết quả đo lại đạt trước đó mất hiệu lực |
| RULE-26-07 | OpenMetadata không phản hồi hoặc từ chối quyền thì EW giữ bản đồng bộ trước và hiển thị lỗi trên trang Giám sát |
| RULE-26-08 | Gợi ý giám sát từ profile chỉ gồm: số dòng, cột đang không trống, cột đang không trùng. Hệ thống không gợi ý nội dung đã có test case và không tự tạo giám sát |

Test definition được xếp vào nhóm chất lượng của EW theo tên; tên không nhận biết được thì theo `dataQualityDimension`; thiếu cả hai thì xếp vào nhóm Hợp lệ (DQ-05).

## 4. Kiểm tra khi liên kết bảng và khi bật giám sát

| Mã | Quy tắc |
|---|---|
| RULE-26-09 | Bảng chỉ được liên kết với kết nối cùng loại cơ sở dữ liệu. Khi mở được kết nối, hệ thống kiểm tra bảng có tồn tại và đọc được |
| RULE-26-10 | Giám sát chỉ được chuyển sang Chính thức hoặc Theo dõi thử khi cột, ngưỡng và bảng nguồn hợp lệ |
| RULE-26-11 | Danh sách giám sát hiển thị lần đo gần nhất và nguyên nhân khi không đo được |
| RULE-26-12 | Trang liên kết bảng hiển thị số bảng nhận từ OpenMetadata, số bảng hệ thống bị ẩn và số bảng ngoài miền của người dùng |

## 5. Điều kiện áp dụng

- Tài khoản đồng bộ của EW có quyền ViewTests và quyền xem profile trong OpenMetadata.
- Test suite và profiler đã được lập lịch trong OpenMetadata.

Bật hoặc tắt việc mở sự cố tại **Quản trị > OpenMetadata**, mục **Mở sự cố khi test case ở OpenMetadata Failed**.

## 6. Nội dung cần xác nhận

| Mã | Nội dung | Phần chịu ảnh hưởng | Trạng thái |
|---|---|---|---|
| Q-79 | Việc tự động mở sự cố từ kết quả Failed được bật sẵn khi vận hành chính thức | DEC-78, RULE-26-03 | Chờ xác nhận; đang bật |
| Q-80 | Danh sách test case, profile và lịch chạy hiện có trên OpenMetadata của DEV | Mục 5 | Chưa xác định |
