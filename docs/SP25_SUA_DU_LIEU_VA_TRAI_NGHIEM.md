# SP-25: Sửa dữ liệu theo phương án được duyệt và rút gọn thao tác

Tài liệu mô tả hành vi của mã nguồn sau SP-25, các quyết định đi kèm và kết quả kiểm trên môi trường thử cục bộ.

## 1. Quyết định

| Mã | Nội dung | Nguồn | Trạng thái |
|---|---|---|---|
| DEC-71 | Hệ thống chỉ sửa dữ liệu nguồn bằng job đã được quản trị viên khai báo trước: kết nối, bảng, cột kỳ, cách sửa, tài khoản ghi riêng và số dòng tối đa. Có hai cách sửa: nạp lại kỳ lỗi từ một bảng nguồn; bỏ dòng trùng khóa trong kỳ lỗi, giữ dòng mới nhất. AI và người lập phương án chỉ chọn job, không viết lệnh ghi | Yêu cầu của người phụ trách sản phẩm | Đã cài đặt |
| DEC-72 | Mỗi lần sửa sao lưu kỳ dữ liệu ra bảng `ewbk_<bảng>_<mã>`, thay dữ liệu trong một giao dịch, đối chiếu số dòng trước khi ghi nhận. Hoàn tác được khi nội dung của kỳ chưa đổi so với lúc sửa xong; hệ thống so bằng số dòng và tổng băm nội dung tính trong CSDL nguồn. Mất phản hồi lúc ghi thì trạng thái là chưa rõ kết quả và phải đối soát | Hệ quả của DEC-71 | Đã cài đặt |
| DEC-73 | Data Steward được đo lại. Đo lại chỉ đọc nguồn | Người phụ trách sản phẩm giao chọn cách xử lý (Q-73) | Đã cài đặt |
| DEC-74 | Kết quả đo lại được dùng làm bằng chứng phục hồi dù mốc cập nhật của bảng không mới hơn trong hai trường hợp: lần đo diễn ra sau một lần sửa thành công, hoặc giám sát thuộc nhóm dữ liệu đến muộn (DQ-13). Giám sát số dòng tạo mới được điền sẵn số dòng tối thiểu bằng 1 | Người phụ trách sản phẩm giao chọn cách xử lý (Q-74, Q-75) | Đã cài đặt |
| DEC-75 | Phiên đăng nhập được giữ khi tải lại trang và mất khi đóng tab hoặc đăng xuất | Yêu cầu giảm thao tác | Đã cài đặt |
| DEC-76 | Giới hạn độ dài trả lời mặc định của AI là 4.000 token. Người dùng đổi được trong khoảng 32 đến 32.768 | Phương án thử nghiệm bị cắt ở mức 1.200 | Đã cài đặt; giá trị chờ xác nhận (Q-76) |
| DEC-77 | Mỗi kết nối chọn mức mã hóa đường truyền: tự động, bắt buộc mã hóa, bắt buộc mã hóa và kiểm tra chứng chỉ. SQL Server luôn mã hóa nên chỉ có thêm mức kiểm tra chứng chỉ. Oracle chưa có lựa chọn này. Đổi mức mã hóa thì phải nhập lại mật khẩu | Yêu cầu form kết nối dùng được cho mọi loại CSDL | Đã cài đặt. Đã kiểm trên MariaDB có và không có TLS, PostgreSQL không có TLS; chưa kiểm với máy chủ ClickHouse và SQL Server thật |

## 2. Luồng sửa dữ liệu

| Bước | Người thực hiện | Kết quả |
|---|---|---|
| 1 | Quản trị viên khai báo job tại Quản trị > Job sửa dữ liệu, bấm kiểm tra rồi lưu | Biết trước số dòng trước và sau khi sửa; dữ liệu chưa đổi |
| 2 | Bộ lập lịch phát hiện lỗi | Sự cố mở, giao cho đội phụ trách |
| 3 | Kỹ sư bấm Đề xuất cách sửa | AI đọc bằng chứng và đề nghị phương án có bước dùng job |
| 4 | Kỹ sư bấm Đồng ý và gửi duyệt | Phương án ở trạng thái chờ duyệt |
| 5 | Người khác duyệt | Phương án sẵn sàng chạy |
| 6 | Người có quyền thực thi trong miền của sự cố bấm chạy | Kiểm nguồn, sao lưu, sửa, đo lại |
| 7 | Kỹ sư hoặc chủ sở hữu đóng sự cố | Lý do và ghi chú được điền sẵn từ kết quả đo lại |

Người lập phương án không được tự duyệt. Lệnh duyệt và lệnh chạy gắn với đúng phiên bản đang hiện trên màn hình; phương án bị sửa trong lúc đó thì máy chủ từ chối. Job bị sửa sau khi phương án được duyệt thì phương án phải gửi duyệt lại. Kết nối bị đổi máy chủ hoặc database sau khi khai báo job thì job, hoàn tác và đối soát đều dừng cho đến khi quản trị viên lưu lại job kèm mật khẩu. Job chỉ chạy trên đúng bảng và đúng kỳ của sự cố.

| Tình huống khi chạy | Hệ thống xử lý |
|---|---|
| Đo lại trước bước sửa, vẫn còn lỗi | Ghi nhận và chuyển sang bước sửa |
| Đo lại trước bước sửa, đã đạt | Bỏ qua bước sửa, không đụng dữ liệu, lượt chạy hoàn tất |
| Một bước khác trước bước sửa không đạt | Dừng, dữ liệu chưa bị thay đổi |
| Vượt số dòng tối đa, nguồn không có dòng, thiếu cột, có bảng khai báo xóa theo | Từ chối trước khi ghi |
| Tiến trình khác ghi vào kỳ đang sửa | Hủy giao dịch, dữ liệu giữ nguyên |
| Mất phản hồi hoặc tiến trình dừng giữa chừng | Trạng thái chưa rõ kết quả; người có quyền thực thi bấm Kiểm tra lại, hệ thống kết luận theo bảng sao lưu. Trong lúc đó không lần sửa nào khác được chạy trên cùng bảng và kỳ |
| Hoàn tác | Trả lại dữ liệu cũ; sự cố về trạng thái đang xử lý, kết quả đo lại cũ bị hủy, sự cố đã đóng được mở lại |

Lần sửa được đưa vào bằng chứng gửi cho AI dưới dạng mã job, kỳ, trạng thái và số dòng. Dữ liệu dòng không được gửi. Lỗi lúc ghi chỉ lưu loại lỗi, mã lỗi và tên ràng buộc, không lưu lời báo gốc của CSDL vì có thể chứa giá trị thật.

## 3. Thay đổi trên giao diện

- Trang sự cố nêu một việc tiếp theo kèm một nút. Người không có quyền làm bước đó thấy hệ thống đang chờ ai.
- Mô tả sự cố viết bằng câu nghiệp vụ, có giá trị đo và mức chấp nhận được. Chuỗi kỹ thuật nằm trong phần chi tiết.
- Form kết nối chỉ hiện ô cần cho loại CSDL đã chọn và báo trước loại nào máy chủ chưa cài trình điều khiển.
- Trang liên kết bảng có nút chọn tất cả bảng đang lọc trên mọi trang, bỏ qua bảng đã liên kết và ẩn bảng hệ thống. Mỗi lần chỉ liên kết bảng của một database.
- Mỗi tham số có dòng giải thích tăng hoặc giảm thì kết quả thay đổi thế nào. Trang Tham số phát hiện có ví dụ tính theo số đang nhập.
- Thời hạn xử lý theo mức quan trọng và đội nhận tin khi quá hạn sửa được trên trang Tham số phát hiện. Đội không có trong OpenMetadata thì tin được gửi cho đội phụ trách bảng.
- Thông báo hiện ở giữa phía dưới màn hình, có tiêu đề, ký hiệu và nút đóng.
- Giám sát trùng khóa luôn trả tỷ lệ dòng trùng. Trước đây một tên chỉ số trả số lượng nhưng hiển thị dấu phần trăm.
- Để trống mức chấp nhận được thì hệ thống dùng đúng giá trị mặc định ghi trên form.

## 4. Kết quả kiểm trên môi trường thử cục bộ

PostgreSQL thật, mô hình AI thật, dữ liệu tổng hợp. OpenMetadata là giả lập. Mọi thao tác thực hiện trên giao diện bằng trình duyệt.

| Tình huống | Trước | Sau | Kết quả |
|---|---|---|---|
| Thiếu dòng trong kỳ, nạp lại từ bảng nguồn | 199 dòng | 398 dòng | Đo lại đạt, đóng được sự cố |
| Hoàn tác lần sửa trên rồi chạy lại | 398 dòng, về 199 dòng | 398 dòng | Đạt |
| Trùng khóa giao dịch | 438 dòng, 398 khóa | 398 dòng, 398 khóa | Tỷ lệ trùng từ 9,13% về 0%, đóng được sự cố |

Hai cách sửa và hoàn tác đã chạy trên PostgreSQL 16, SQLite và MariaDB 10.11. Trên MariaDB, bước kiểm tra lúc khai báo job không xác nhận được quyền ghi; thiếu quyền thì lần sửa bị từ chối khi chạy.

Chưa kiểm: SingleStore và toàn bộ luồng trên DEV. ClickHouse, SQL Server, Oracle và DuckDB chưa được hỗ trợ sửa.

## 5. Giới hạn

- Một lần sửa bị hủy nếu quá 45 giây. Bảng lớn cần nạp lại bằng quy trình riêng.
- Bảng sao lưu không tự xóa (Q-77).
- Trên MySQL, việc phát hiện bảng con khai báo xóa theo phụ thuộc bảng mà tài khoản ghi hoặc tài khoản giám sát nhìn thấy.
- Tiến trình chết giữa chừng thì lượt chạy phương án ở trạng thái cần đối soát. Sau khi bấm Kiểm tra lại trên trang sự cố, người vận hành đo lại hoặc chạy lại phương án.
- Trên MySQL và SingleStore, hệ thống không khóa bảng; ghi chen được phát hiện bằng số dòng đã xóa so với số dòng đã sao lưu.
- `ops.digital` chỉ có miền digital nên không chạy được phương án của miền banking. Lượt kiểm trên môi trường thử dùng tài khoản quản trị cho bước này.

## 6. Nội dung cần xác nhận

| Mã | Nội dung | Phần chịu ảnh hưởng | Trạng thái |
|---|---|---|---|
| Q-76 | Giới hạn độ dài trả lời mặc định của AI (đang dùng 4.000 token) | DEC-76 | Chờ xác nhận |
| Q-77 | Đơn vị cấp và giữ tài khoản ghi, thời gian giữ bảng sao lưu và người xóa | DEC-71, DEC-72 | Chưa xác định |
| Q-78 | Số dòng tối đa của mỗi job và danh sách bảng được phép sửa khi chạy chính thức | DEC-71 | Chưa xác định |
