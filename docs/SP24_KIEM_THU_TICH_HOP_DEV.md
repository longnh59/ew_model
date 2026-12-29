# SP-24. Kết quả kiểm thử tích hợp trên môi trường DEV

Tài liệu ghi kết quả chạy hệ thống với OpenMetadata 2.1.2 và PostgreSQL thật trên DEV, phiên bản `20cb4af`, bằng tài khoản quản trị. Trạng thái "Đạt một phần" nghĩa là các bước đã chạy đều đúng nhưng kịch bản còn bước chưa chạy.

## 1. Kết quả theo kịch bản

| Mã | Kịch bản | Kết quả | Bằng chứng | Phần chưa chạy |
|---|---|---|---|---|
| SP24-01 | Đăng nhập theo vai trò | Không đạt | Ba tài khoản mẫu không có vai trò; danh sách bảng của mọi miền bằng 0 ở trang sức khỏe dữ liệu | Đăng nhập bằng từng tài khoản |
| SP24-02 | Khóa tài khoản, rút khỏi đội khi đang mở phiên | Chưa chạy | Không có | Toàn bộ; cần quyền sửa người dùng trong OpenMetadata |
| SP24-03 | Đổi người phụ trách, đổi miền của bảng | Chưa chạy | Đọc mã cho thấy miền của bảng không được đồng bộ (SP24-F05) | Toàn bộ; cần quyền sửa bảng trong OpenMetadata |
| SP24-04 | Ngắt và nối lại OpenMetadata | Chưa chạy | Làm mới tự động có chạy khi OpenMetadata bình thường | Toàn bộ; cần khung giờ dừng OpenMetadata |
| SP24-05 | Gắn bảng, tạo giám sát, chạy theo lịch | Đạt một phần | Giám sát đo dữ liệu thật và mở một sự cố đúng miền, đúng đội; kỳ lỗi sau không mở sự cố trùng | So kết quả chạy thử với lịch; chặn bảng chưa gắn đối với kỹ sư |
| SP24-06 | Vòng đời sự cố | Đạt một phần | Giao cho người không có quyền, tự duyệt, thực thi khi chưa duyệt, phương án thiếu bước hoàn tác, phương án ghi SQL, đóng "đã sửa" khi chưa đo đạt: đều bị từ chối | Người thứ hai duyệt; thực thi; đo lại đạt rồi đóng |
| SP24-07 | AI thật trả sai định dạng, vượt quyền | Chưa chạy | Chưa có kết nối AI trên DEV; hệ thống trả lỗi thiếu kết nối | Toàn bộ |

## 2. Lỗi phát hiện và xử lý

| Mã | Mức | Hiện tượng trên DEV | Nguyên nhân | Xử lý |
|---|---|---|---|---|
| SP24-F01 | Cao | 23 người dùng trong cây tổ chức đều không có đội và vai trò; đội không có đội cha | OpenMetadata chỉ trả các trường này khi được yêu cầu qua `fields`; SP-21 không yêu cầu | Yêu cầu đủ trường; OpenMetadata giả trong test bỏ trường chưa được yêu cầu |
| SP24-F02 | Cao | `de.bank`, `de.ecom`, `ops.digital` không có quyền vào; `owner.exec` mang vai trò Data Steward | Script tạo vai trò gửi mã chính sách, trong khi API nhận tên; lỗi cập nhật tài khoản bị bỏ qua. Chưa đối chiếu với nhật ký trên máy chủ | Gửi tên chính sách; ghi lỗi vào kết quả của script |
| SP24-F03 | Trung bình | Trang tra cứu quyền trả "từ chối" cho mọi người, kể cả quản trị viên đang đăng nhập | Tra cứu không có trạng thái xác minh quyền của phiên | Người đang đăng nhập: dùng trạng thái của phiên. Người khác: nêu rõ kết quả giả định OpenMetadata cho xem bảng |
| SP24-F04 | Trung bình | 338 dòng cho 169 bảng; bảng có giám sát vẫn hiện là chưa giám sát | Hai lớp dữ liệu dùng hai khóa bảng khác nhau | Dùng một khóa `<instance>:table:<id>`; khóa cũ được chuyển khi làm mới |
| SP24-F05 | Cao | Mọi miền có 0 bảng ở trang sức khỏe dữ liệu | Lớp định danh không yêu cầu trường miền của bảng | Yêu cầu trường miền; bản OpenMetadata từ chối tên trường thì thử tên còn lại |

Việc chuyển khóa cũ áp dụng cho giám sát, sự cố, phương án và luật quyền theo bảng, có ghi nhật ký. Miền rỗng hoặc `unassigned` của bản ghi cũ được điền theo OpenMetadata; miền đã có giá trị được giữ nguyên.

Các xử lý trên đã được kiểm bằng test tự động, chưa kiểm lại trên DEV.

## 3. Điều kiện để chạy phần còn lại

| Mã | Nội dung cần có | Kịch bản | Trạng thái |
|---|---|---|---|
| Q-69 | Tài khoản kỹ sư, người phụ trách và người duyệt thứ hai trên DEV | SP24-01, 02, 05, 06 | Chờ xác nhận |
| Q-70 | Người thao tác trên OpenMetadata và khung giờ được dừng OpenMetadata | SP24-02, 03, 04 | Chờ xác nhận |
| Q-71 | Kết nối AI dùng cho DEV | SP24-07 | Chờ xác nhận |
| Q-72 | Bảng được phép chứa dữ liệu lỗi để kiểm vòng sửa lỗi | SP24-06 | Chờ xác nhận |
