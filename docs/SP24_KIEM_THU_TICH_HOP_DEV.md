# SP-24. Kết quả kiểm thử tích hợp trên môi trường DEV

Tài liệu ghi kết quả chạy hệ thống với OpenMetadata 2.1.2 và PostgreSQL thật trên DEV, phiên bản `20cb4af`, bằng tài khoản quản trị. Trạng thái "Đạt một phần" nghĩa là các bước đã chạy đều đúng nhưng kịch bản còn bước chưa chạy.

Tài liệu liên quan: [ma trận vai trò](SP24_ROLE_MATRIX.md), [bằng chứng luồng đầu cuối](SP24_E2E_EVIDENCE.md), [trải nghiệm người dùng](SP24_UX_FINDINGS.md), [quyết định phát hành](SP24_RELEASE_DECISION.md).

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

Lỗi SP24-F06 đến F16 được phát hiện khi đọc mã và chạy bộ nghiệm thu trên môi trường thử cục bộ, trừ F12 đã thấy trực tiếp trên DEV.

| Mã | Mức | Hiện tượng | Nguyên nhân | Xử lý |
|---|---|---|---|---|
| SP24-F06 | Cao | Người có quyền cấu hình của một miền chạy được giám sát thuộc miền khác | Lệnh chạy theo danh sách và chạy một giám sát không kiểm tra phạm vi | Từ chối 403 khi có giám sát ngoài phạm vi |
| SP24-F07 | Cao | Kỳ không có dòng nào không sinh cảnh báo, kể cả khi người dùng đã đặt số dòng tối thiểu | 0 dòng được coi là thiếu dữ liệu trước khi so với số dòng tối thiểu | Có số dòng tối thiểu thì 0 dòng là giá trị đo được; không có thì giữ cách cũ (Q-74) |
| SP24-F08 | Cao | Giám sát thiếu phân vùng luôn đạt | Bộ đo tính tỷ lệ NULL thay cho sự có mặt của phân vùng | Đạt hoặc lỗi theo việc phân vùng của kỳ có dữ liệu |
| SP24-F09 | Trung bình | Hai giám sát mẫu về giá trị nhỏ nhất chỉ bắt được NULL | Tên tham số trong danh mục mẫu là `min_value`, bộ đo đọc `min_val` | Sửa danh mục mẫu; giám sát đã tạo trên DEV phải cập nhật riêng |
| SP24-F11 | Nghiêm trọng | Ở chế độ production, mọi lượt thực thi phương án đều bị chặn, kể cả khi đã duyệt và đủ quyền | Tiến trình nền kiểm lại quyền nhưng không có trạng thái xác minh OpenMetadata của phiên | Kiểm quyền bằng phiên đã xác minh khi tạo lượt chạy; tiến trình nền dùng kết quả đó đến khi phiên hết hạn và vẫn kiểm lại vai trò, miền, việc thu quyền trước mỗi bước. Phiên hết hạn khi lượt chạy đang chờ xác nhận thì người tạo đăng nhập lại và tự xác nhận |
| SP24-F12 | Cao | `owner.exec` và `manager.biz` có thêm quyền của Data Steward | Đội `team_finance_risk` khai báo vai trò mặc định Data Steward, mọi thành viên thừa hưởng | Bỏ vai trò mặc định của đội trong danh mục mẫu |
| SP24-F13 | Cao | Bước kiểm tra nguồn trong phương án luôn "chưa xác minh" với CSDL máy chủ, nên lượt chạy không bao giờ hoàn tất | Bước này chỉ kiểm cấu hình, không mở kết nối | Mở kết nối chỉ đọc và kiểm bảng có tồn tại đúng schema; từ chối kết nối đã tắt hoặc khác nguồn của sự cố |
| SP24-F14 | Trung bình | Danh sách bảng và chủ sở hữu có thể thiếu bảng trong phạm vi của người dùng | Cắt 60 dòng trước khi lọc theo miền | Lọc trước, cắt sau; hiện số dòng trên tổng số |
| SP24-F15 | Trung bình | Sự cố do bộ lập lịch mở luôn ghi mức sai lệch 0% | Giá trị 0 được ghi cứng | Để trống khi chưa tính |
| SP24-F16 | Cao | Tệp mật khẩu tài khoản kiểm thử `.demo_accounts.txt` có thể nằm trong ảnh Docker dựng trên máy chủ và không được Git bỏ qua | Tệp nằm trong thư mục được sao chép vào ảnh, thiếu trong `.dockerignore` và `.gitignore` | Thêm vào hai tệp trên; tập lệnh nâng bản dừng nếu thiếu. Ảnh cũ trên DEV cần kiểm tra |

Lỗi SP24-F10 đã xử lý trong SP-25 (DEC-74), chưa kiểm lại trên DEV. Hiện tượng: sự cố dữ liệu đến muộn không đóng được theo lý do "đã sửa". Mốc phục hồi lấy theo thời điểm nạp, nạp lại đúng hạn làm mốc này sớm hơn mốc lúc phát hiện, nên hệ thống kết luận bằng chứng cũ (Q-75).

Các xử lý trên đã được kiểm bằng test tự động và môi trường thử cục bộ, chưa kiểm lại trên DEV.

## 3. Điều kiện để chạy phần còn lại

| Mã | Nội dung cần có | Kịch bản | Trạng thái |
|---|---|---|---|
| Q-69 | Tài khoản kỹ sư, người phụ trách và người duyệt thứ hai trên DEV | SP24-01, 02, 05, 06 | Chờ xác nhận |
| Q-70 | Người thao tác trên OpenMetadata và khung giờ được dừng OpenMetadata | SP24-02, 03, 04 | Chờ xác nhận |
| Q-71 | Kết nối AI dùng cho DEV | SP24-07 | Chờ xác nhận |
| Q-72 | Bảng được phép chứa dữ liệu lỗi để kiểm vòng sửa lỗi | SP24-06 | Đã đồng ý tạo schema `ew_qa_sp24` |
| Q-73 | Data Steward có quyền "xác minh phục hồi" nhưng chưa có thao tác nào dùng quyền này; đo lại trả 403. Cần xác định Data Steward được đo lại, được xác nhận kết quả, hay bỏ quyền | E2E-14 | Người phụ trách sản phẩm giao chọn cách xử lý; Data Steward được đo lại (DEC-73) |
| Q-74 | Cách xử lý mặc định khi kỳ không có dòng nào và giám sát không đặt số dòng tối thiểu; hiện ghi "thiếu dữ liệu", không mở sự cố | DATA-04 | Người phụ trách sản phẩm giao chọn cách xử lý; giám sát mới điền sẵn số dòng tối thiểu bằng 1 (DEC-74) |
| Q-75 | Mốc dùng để xác minh phục hồi cho dữ liệu đến muộn | DATA-05 | Người phụ trách sản phẩm giao chọn cách xử lý; xem DEC-74 |

## 4. Cách chạy nghiệm thu trên DEV

Các lệnh chạy trên máy chủ, tại `deploy/demo_multi_storage`, sau khi nâng bản theo [quyết định phát hành](SP24_RELEASE_DECISION.md). Kết quả ghi vào `runs/sp24`, thư mục này không được đưa vào Git. Mật khẩu không được in ra và không được ghi vào kết quả.

| Thứ tự | Lệnh | Tác động | Điều kiện |
|---|---|---|---|
| 1 | `bash sp24.sh provision` | Cấp lại vai trò, đội, miền cho 6 tài khoản kiểm thử trong OpenMetadata | Không |
| 2 | `bash sp24.sh accounts` | Chỉ đọc | Không |
| 3 | `bash sp24.sh prep` | Tạo schema `ew_qa_sp24`, nạp dữ liệu tổng hợp, đăng ký bảng vào OpenMetadata | Q-72 |
| 4 | `bash sp24.sh run` | Sinh lỗi trong `ew_qa_sp24`, chạy luồng đầu cuối, đổi thành viên đội rồi trả lại | Bước 3 |
| 5 | `bash sp24.sh ai` | Gọi mô hình AI bằng kết nối cá nhân của tài khoản kiểm thử | Q-71 |
| 6 | `bash sp24.sh watch` | Ghi trạng thái EW trong lúc người vận hành dừng và chạy lại OpenMetadata | Q-70 |
| 7 | `bash sp24.sh clean` | Tắt giám sát kiểm thử, trả lại trạng thái OpenMetadata; thêm `--drop-schema` để xóa schema kiểm thử | Sau cùng |
