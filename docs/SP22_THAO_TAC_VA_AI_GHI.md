# SP-22: Rút gọn thao tác, mật khẩu mã hóa, AI ghi có cấp phép

Tài liệu mô tả hành vi của mã nguồn sau SP-22 và các quyết định đi kèm. Mã REQ, RULE và ACT theo báo cáo rà soát luồng thao tác đã gửi người yêu cầu.

## 1. Quyết định

| Mã | Nội dung | Nguồn | Trạng thái |
|---|---|---|---|
| DEC-61 | Kỳ ngày được so với ngày cùng loại: đủ 5 điểm cùng thứ thì so theo thứ; đủ 10 điểm cùng loại (ngày làm việc hoặc cuối tuần) thì so trong loại đó; chưa đủ thì so với toàn bộ lịch sử. Khi đó, số dòng (DQ-02) nằm trong khoảng nhỏ nhất đến lớn nhất của các ngày cùng loại, nới 14,5% mỗi phía, được coi là bình thường | Báo cáo rà soát, REQ về báo động giả cuối tuần; 5 điểm và 14,5% lấy từ `dq_ew` (`min_points`, sàn sai lệch trong `engine.py`) | Đã cài đặt; mốc 10 điểm chờ xác nhận (Q-62) |
| DEC-62 | `mad_z_thresh` do quản trị viên đổi được áp dụng cho mọi giám sát; để mặc định thì dùng độ nhạy theo Tier của `dq_ew` | Báo cáo rà soát, mục tham số không có tác dụng | Đã cài đặt |
| DEC-63 | Người dùng nhập mật khẩu CSDL trên giao diện. Hệ thống mã hóa AES-256-GCM, gắn với mã kết nối, không trả lại qua API. Thay cho phần "chỉ lưu tên biến môi trường" của R-24 | Yêu cầu của người phụ trách sản phẩm | Đã cài đặt; nơi giữ khóa chủ chờ xác nhận (Q-63) |
| DEC-64 | Quyền xem bảng được hỏi OpenMetadata khi đăng nhập, bằng token của chính người dùng, và nằm trong phiên do máy chủ ký | Báo cáo rà soát, danh sách trống khi đăng nhập thật | Đã cài đặt |
| DEC-65 | AI được ghi phương án sau khi chính người đang hỏi bấm "Cho phép ghi" cho từng lần ghi | Yêu cầu của người phụ trách sản phẩm | Đã cài đặt |
| DEC-66 | Quản trị viên cấu hình các tác tử xử lý sự cố: hướng dẫn, công cụ, loại nội dung được đề nghị ghi | Yêu cầu của người phụ trách sản phẩm | Đã cài đặt; nội dung ba tác tử mặc định chờ xác nhận (Q-64) |

## 2. AI ghi phương án

1. Người dùng chọn tác tử trong khung Trợ lý AI của sự cố rồi đặt yêu cầu.
2. Tác tử trả lời kèm một đề nghị ghi có cấu trúc. Hệ thống kiểm tra loại ghi, công cụ, trường bắt buộc và phiên bản phương án. Đề nghị không hợp lệ bị từ chối kèm lý do.
3. Giao diện hiện toàn bộ nội dung sẽ ghi. Khi sửa phương án, giao diện hiện cả nội dung trước và sau.
4. Người dùng bấm "Cho phép ghi" hoặc "Từ chối". Hệ thống ghi bằng quyền của người đó và lưu nhật ký.

| Loại ghi | Điều kiện |
|---|---|
| Tạo phương án mới | Người dùng có quyền `propose_plan` trên miền của sự cố |
| Sửa phương án | Phương án ở trạng thái Nháp, Chờ phê duyệt hoặc Đã từ chối và chưa bị người khác sửa |
| Gửi phương án để duyệt | Phương án ở trạng thái Nháp và chưa bị người khác sửa |

AI không phê duyệt, không chạy phương án và không ghi vào CSDL nguồn. Người đã tạo hoặc đã sửa bất kỳ phiên bản nào của phương án không được tự duyệt phương án đó. Phương án có email, số điện thoại hoặc dữ liệu nhạy cảm khác không được gửi nội dung ra mô hình AI. Tắt quyền ghi của một tác tử làm mất hiệu lực các đề nghị đang chờ của tác tử đó.

Mô hình có suy luận cần giới hạn token cao hơn mức mặc định 1.200. Khi thử với một mô hình 27 tỷ tham số, một lượt lập phương án dùng khoảng 6.400 token.

## 3. Kết nối CSDL

- Thêm, sửa và kiểm tra kết nối nằm trên một trang. Kết quả kiểm tra hiện trong hộp thoại theo từng bước.
- Kiểm tra được trước khi lưu. Đổi máy chủ, cổng, CSDL hoặc tài khoản thì phải nhập lại mật khẩu.
- Web và scheduler phải dùng chung `EW_AI_VAULT_MASTER_KEY` (hoặc `EW_AI_VAULT_KEY_FILE`). Khi lưu trên PostgreSQL mà thiếu khóa, hệ thống không nhận mật khẩu và nêu lý do. Khi lưu trên SQLite, hệ thống tự sinh tệp khóa cạnh CSDL. Mất khóa thì phải nhập lại mọi mật khẩu.
- Không dùng được địa chỉ thuộc dải dành riêng của hạ tầng (như 169.254.169.254) và không dùng được biến môi trường chứa bí mật của chính hệ thống.
- Người không có quyền quản trị chỉ chọn được bảng đối chiếu, bảng tổng hợp và bảng danh mục thuộc các miền mình được phân công.
- Người không có quyền quản trị chỉ chọn được schema và bảng vật lý trùng với bảng đã chọn trong danh mục hoặc đã được gắn với kết nối.
- Kết nối đã tắt chỉ quản trị viên mở lại được để kiểm tra.
- Kết nối cũ dùng `password_env` hoặc `dsn_env` tiếp tục hoạt động.

## 4. Quy tắc thao tác

| Mã | Quy tắc |
|---|---|
| RULE-01 | Kết quả kiểm tra hiện trong hộp thoại, không chuyển trang |
| RULE-02 | Lưu thông thường không hỏi lại |
| RULE-03 | Xóa, tắt, bật chính thức, khôi phục, phê duyệt và bật gửi thông báo thật phải hỏi lại |
| RULE-04 | Lỗi nhập liệu hiện ngay dưới trường sai |

Menu trái gồm ba nhóm: Vận hành, Thiết lập giám sát, Quản trị. Mỗi trang quản trị có một mục riêng trong menu.

## 5. Thông báo

- Trang Quản trị > Thông báo chọn kênh chính, kênh dự phòng và số lần thử. "Gửi thử" gửi một tin thật qua kênh đang chọn và trả kết quả ngay, kể cả khi hệ thống đang ở chế độ mô phỏng.
- Địa chỉ kênh khai báo trên máy chủ. API chỉ trả kênh nào đã khai báo, không trả địa chỉ.
- Tùy chọn "Gửi thật ra ngoài hệ thống" vẫn phụ thuộc Q-58.

## 6. Giới hạn hiện tại

- `cusum_k`, `cusum_h` và `eta_slack_warn_min` được lưu nhưng engine chưa đọc. Trang Tham số phát hiện không hiển thị ba tham số này.
- Khi bảng chưa được gắn với kết nối, hệ thống so khớp theo tên bảng. Người dùng vẫn chọn được một kết nối khác có bảng trùng tên (Q-66).
- Bảng chưa được gán miền trong OpenMetadata mang miền `unassigned`. Chỉ người có phạm vi toàn hệ thống nhìn thấy các bảng này.

## 7. Nội dung cần xác nhận

| Mã | Nội dung | Phần chịu ảnh hưởng | Trạng thái |
|---|---|---|---|
| Q-62 | Số điểm lịch sử tối thiểu để so riêng ngày làm việc và cuối tuần (đang dùng 10). Mức nới 14,5% và việc chỉ cần một ngày cùng loại để lọc: một ngày thấp bất thường trong lịch sử có thể che lần sụt sau | DEC-61 | Chờ xác nhận |
| Q-63 | Đơn vị giữ khóa chủ, nơi sao lưu và chu kỳ đổi khóa | DEC-63 | Chưa xác định |
| Q-64 | Danh sách tác tử, hướng dẫn và quyền đề nghị ghi của từng tác tử khi chạy chính thức | DEC-66 | Chờ xác nhận |
| Q-65 | Thời hạn hiệu lực của một đề nghị ghi chưa được trả lời (hiện không hết hạn) | DEC-65 | Chưa xác định |
| Q-66 | Có bắt buộc gắn mọi bảng với kết nối trước khi kỹ sư tạo giám sát hay không | Tạo giám sát | Chưa xác định |
