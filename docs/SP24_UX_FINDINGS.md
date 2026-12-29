# SP-24. Đánh giá trải nghiệm người dùng

Tài liệu ghi các điểm gây khó cho người dùng, xếp theo vai trò và mức ảnh hưởng, làm đầu vào cho đợt sửa giao diện.

## 1. Phạm vi đã đo

| Môi trường | Tài khoản | Cỡ màn hình | Nội dung |
|---|---|---|---|
| DEV, `20cb4af` | Quản trị viên | 1366x768, 1920x1080 | 15 trang |
| Môi trường thử cục bộ | Kỹ sư, Steward, Chủ sở hữu, Vận hành, Quản lý | 1366x768 | Mọi trang có trong menu; trang chi tiết sự cố với bốn vai trò, trừ Vận hành |

Chưa đo trên DEV: trải nghiệm bằng tài khoản không phải quản trị, vì các tài khoản này chưa có đúng vai trò; số lần bấm và thời gian hoàn thành công việc của người dùng thật.

Kết quả chung: 15 trang trên DEV không có lỗi JavaScript, không có yêu cầu mạng bị lỗi, không tràn ngang ở cả hai cỡ màn hình. Thời gian từ lúc bấm menu đến khi hết khung chờ nằm trong khoảng 0,5 đến 2,3 giây. Ba trang chậm nhất ở 1366x768 là Công việc của tôi (2,3 giây), Sức khỏe dữ liệu (2,1 giây) và OpenMetadata (1,9 giây). Mỗi trang đo một lần ở mỗi cỡ.

## 2. Điểm phát hiện

| Mã | Mức | Vai trò | Trang | Hiện tượng | Đề xuất |
|---|---|---|---|---|---|
| UX-01 | Cao | Mọi vai trò | Chi tiết sự cố | Mức sai lệch luôn 0% với sự cố do bộ lập lịch mở, kể cả khi giá trị đo vượt xa ngưỡng | Đã sửa trong nhánh này: để trống khi chưa tính (SP24-F15) |
| UX-02 | Cao | Kỹ sư | Chi tiết sự cố | Đo lại xong chỉ thấy mã `STILL_FAILING`, `STALE_WATERMARK_NOT_NEWER`; người dùng không biết phải làm gì tiếp | Diễn giải bằng câu nghiệp vụ kèm việc cần làm |
| UX-03 | Cao | Kỹ sư | Chi tiết sự cố | Dữ liệu đến muộn: đã sửa và đo lại nhưng không đóng được sự cố | Phụ thuộc Q-75 |
| UX-04 | Trung bình | Data Steward | Chi tiết sự cố | Không có thao tác xác minh phục hồi | Phụ thuộc Q-73 |
| UX-05 | Trung bình | Quản lý, Chủ sở hữu | Chi tiết sự cố | "Việc tiếp theo: đề xuất phương án" hiện cho người không có quyền lập phương án | Đổi câu theo vai trò: đang chờ ai làm gì |
| UX-06 | Trung bình | Mọi vai trò | Chi tiết sự cố | Mô tả sự cố là chuỗi kỹ thuật: `dq_ew.Engine (DQ-13/RULE): FAIL (obs=0.300752, n=399, ...)`; tỷ lệ hiện dạng thập phân | Viết lại theo mẫu "30% dòng đến muộn, ngưỡng 10%"; đưa chuỗi gốc vào tab Bằng chứng |
| UX-07 | Trung bình | Mọi vai trò | Chi tiết sự cố | Trạng thái gửi thông báo hiện `DRY_RUN` | Ghi "Chưa gửi, đang ở chế độ thử" |
| UX-08 | Trung bình | Quản trị, Vận hành, Quản lý | Bảng và chủ sở hữu | Danh sách dừng ở 60 dòng, không báo còn thiếu; không có ô lọc; dòng đầu là bảng hệ thống `information_schema` | Đã sửa trong nhánh này phần lọc phạm vi và hiện tổng số (SP24-F14). Còn lại: ô lọc, ẩn schema hệ thống |
| UX-09 | Trung bình | Quản trị | Giám sát, Kết nối dữ liệu | Nút trong menu "Khác" không có nhãn đọc được khi menu đang đóng: 44 nút ở trang Giám sát, 16 nút ở trang Kết nối | Chờ kiểm bằng trình đọc màn hình trước khi sửa |
| UX-10 | Trung bình | Quản trị, Vận hành, Quản lý | Menu trái | Ở chiều cao 768, các mục quản trị cuối bị khuất, không có dấu hiệu còn cuộn được | Thu gọn chân menu hoặc hiện bóng mờ báo còn nội dung |
| UX-11 | Thấp | Mọi vai trò | Công việc của tôi, Nhật ký | Tên thao tác hiện mã nội bộ như `shadow_monitor_run`, `create_action_plan` | Dùng tên tiếng Việt; mã đặt trong chú thích |
| UX-12 | Thấp | Mọi vai trò | Sự cố, Nhật ký | Đội và miền hiện mã: `team_banking_ops`, `banking` ở trang Sự cố, trong khi trang Công việc của tôi ghi "Ngân hàng" | Dùng một cách hiện tên cho mọi trang |
| UX-13 | Thấp | Quản lý | Quản trị | Quản lý thấy đủ 10 trang quản trị kỹ thuật ở chế độ chỉ xem | Chưa xác định nhu cầu; cần xác nhận vai trò Quản lý cần xem trang nào |
| UX-14 | Thấp | Mọi vai trò | Chân menu | Hiện mã phiên bản, tên nhánh và mã commit | Chuyển vào trang Tình trạng hệ thống |

## 3. Nút hiện theo vai trò ở trang chi tiết sự cố

Kiểm trên môi trường thử cục bộ với một sự cố đang xử lý.

| Vai trò | Nút chính | Nút phụ |
|---|---|---|
| Kỹ sư | Đề xuất phương án | Mở trợ lý AI; Thao tác khác |
| Data Steward | Đề xuất phương án | Mở trợ lý AI |
| Chủ sở hữu | Không có | Mở trợ lý AI; Thao tác khác |
| Quản lý | Không có | Không có |

## 4. Phần còn phải đo

Đo khi chạy nghiệm thu trên DEV bằng tài khoản đúng vai trò: số lần bấm, số màn hình, thời gian và số trường phải nhập lại cho từng việc gồm tạo giám sát, tiếp nhận sự cố, lập phương án, duyệt, thực thi, đo lại, đóng. Phụ thuộc Q-69 và Q-72.
