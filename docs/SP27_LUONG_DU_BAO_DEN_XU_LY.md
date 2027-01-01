# SP-27: Luồng dự báo, thông báo, tiếp nhận, điều tra và xử lý

Tài liệu này mô tả cách EW báo trước khi chỉ số vượt ngưỡng, cách chuyển thông tin đến người phụ trách và cách dùng lại dữ liệu của OpenMetadata. Người đọc là người vận hành, quản trị viên và người kiểm thử.

## 1. Quyết định

| Mã | Nội dung | Nguồn | Trạng thái |
|---|---|---|---|
| DEC-83 | EW dự báo số kỳ còn lại trước khi chỉ số vượt ngưỡng cố định. Ba tham số: số kỳ tối thiểu 5 (3 đến 14), số kỳ báo trước tối đa 3 (0 đến 14, 0 là tắt), độ đều của xu hướng 0,8 (0,5 đến 1). Giám sát mới được đo thêm tối đa 13 kỳ đã qua | Yêu cầu luồng "dự đoán, thông báo, tiếp nhận điều tra và xử lý" của người phụ trách hệ thống. Giá trị mặc định chưa có căn cứ từ số liệu vận hành | Chờ xác nhận (Q-83) |
| DEC-84 | Bảng có trong OpenMetadata thì EW chỉ đọc lại. Bảng chưa có trong OpenMetadata thì kỹ sư dữ liệu hoặc quản trị viên khai báo tại EW; EW không ghi thông tin này sang OpenMetadata. Kỹ sư chỉ khai báo trong miền dữ liệu của mình | Yêu cầu và trả lời Q-84 của người phụ trách hệ thống | Áp dụng |

## 2. Luồng xử lý

| Bước | Điều kiện bắt đầu | Hệ thống thực hiện | Người thực hiện | Kết quả |
|---|---|---|---|---|
| Dự báo | Kỳ mới nhất đạt, có đủ số kỳ và có ngưỡng cố định | Tính xu hướng, ghi số kỳ còn lại | Không | Dòng "Sắp vượt ngưỡng" ở Công việc của tôi, Giám sát và trang bảng |
| Thông báo | Bắt đầu một đợt dự báo, có sự cố mới, được giao việc, có phương án chờ duyệt, có phương án đã duyệt chờ chạy, có kết quả chạy | Chuông trong ứng dụng; dự báo và sự cố được gửi thêm qua kênh đã cấu hình | Người phụ trách, đội phụ trách, người duyệt, người có quyền chạy | Bấm thông báo mở đúng giám sát, sự cố hoặc phương án |
| Tiếp nhận | Sự cố ở trạng thái mới | Bước Tiếp nhận chỉ hoàn thành khi có người bấm | Người được giao | Sự cố có người xử lý |
| Điều tra | Sự cố đã mở | Nêu sự cố upstream mở trong cùng kỳ, liên kết hai chiều với bảng, giám sát và sự cố liên quan | Người xử lý | Xác định bảng cần sửa trước |
| Xử lý | Đã có phương án | Duyệt, chạy, đo lại | Người đề xuất, người duyệt, người chạy | Sự cố đóng khi đo lại đạt hoặc có lý do |

Người nhận dự báo được chọn cùng quy tắc với người nhận sự cố: người phụ trách trong OpenMetadata, sau đó đến đội phụ trách.

## 3. Quy tắc dự báo

- Dự báo chỉ áp dụng cho giám sát có ngưỡng cố định. Giám sát chỉ so với lịch sử không có mức để dự báo.
- Chỉ các kỳ đo cùng bảng, cùng cột và cùng cấu hình được nối thành một chuỗi. Sửa ngưỡng thì bắt đầu chuỗi mới.
- Khi đã có từ 10 kỳ, chỉ số tăng nhanh so với lịch sử có thể mở sự cố trước khi chạm ngưỡng cố định.
- Mỗi đợt dự báo gửi một thông báo. Giám sát theo dõi thử có hiển thị dự báo nhưng không gửi thông báo.
- Kỳ đã qua được đo bổ sung không mở sự cố và không gửi thông báo.
- Sự cố có dự báo từ kỳ trước được ghi loại Phát hiện sớm; các sự cố khác ghi Phát hiện khi đã xảy ra.

## 4. Dữ liệu dùng lại từ OpenMetadata

| Dữ liệu | Nơi sửa | Nơi hiển thị tại EW |
|---|---|---|
| Mô tả, tag, cột, người phụ trách, mức quan trọng, miền | OpenMetadata | Trang bảng |
| Lineage, dashboard, pipeline | OpenMetadata | Trang bảng, sự cố, Luồng xử lý |
| Kết quả test case | OpenMetadata | Trang bảng, Giám sát |
| Bảng chưa có trong OpenMetadata | EW, tại form tạo giám sát | Như bảng thường, kèm nhãn "Khai báo tại đây" |

Khi khai báo bảng, EW từ chối nếu bảng đã gắn với kết nối. Nếu OpenMetadata có bảng trùng tên, chỉ quản trị viên được xác nhận đó là bảng khác. Kỹ sư không khai báo được bảng đã gắn hoặc từng gắn với miền dữ liệu khác. Việc gỡ khai báo do quản trị viên thực hiện.

## 5. Giới hạn

| Nội dung | Giới hạn |
|---|---|
| Bảng khai báo tại EW sau đó được đưa vào OpenMetadata | Phải gỡ khai báo rồi gắn lại từ OpenMetadata. Giám sát cũ vẫn thuộc bảng khai báo |
| Thông báo trong ứng dụng | Lấy từ 500 dòng nhật ký gần nhất, hiển thị tối đa 30 |
| Đo kỳ đã qua | Không áp dụng cho các dấu hiệu đo trạng thái hiện tại và giám sát không theo ngày |
| Dự báo theo mùa vụ | Chưa có. Chỉ dùng xu hướng thẳng |

## 6. Nội dung cần xác nhận

| Mã | Nội dung | Phần chịu ảnh hưởng | Trạng thái |
|---|---|---|---|
| Q-83 | Giá trị mặc định của ba tham số dự báo theo số liệu vận hành thật | DEC-83 | Chờ xác nhận |
| Q-84 | Kỹ sư dữ liệu có được khai báo bảng hay chỉ quản trị viên | DEC-84 | Đã xác nhận: kỹ sư dữ liệu và quản trị viên |
