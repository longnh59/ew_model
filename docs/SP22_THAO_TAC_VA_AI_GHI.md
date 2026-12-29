# SP-22: Rút gọn thao tác, mật khẩu mã hóa, AI ghi có cấp phép

Tài liệu mô tả hành vi của mã nguồn sau SP-22 và các quyết định đi kèm. Mã REQ, RULE và ACT theo báo cáo rà soát luồng thao tác đã gửi người yêu cầu.

## 1. Quyết định

| Mã | Nội dung | Nguồn | Trạng thái |
|---|---|---|---|
| DEC-61 | Kỳ ngày được so với ngày cùng loại: đủ 5 điểm cùng thứ thì so theo thứ; đủ 10 điểm cùng loại (ngày làm việc hoặc cuối tuần) thì so trong loại đó; chưa đủ thì so với toàn bộ lịch sử. Khi đó, số dòng (DQ-02) lệch không quá 14,5% so với ít nhất hai ngày làm việc (ngày làm việc) hoặc ít nhất một ngày cuối tuần (cuối tuần) được coi là bình thường. Một ngày làm việc thấp đơn lẻ không đủ để hạ báo động; một ngày cuối tuần thấp đơn lẻ vẫn có thể che lần sụt cuối tuần kế tiếp. Ngưỡng do người dùng nhập luôn được áp dụng | Báo cáo rà soát, REQ về báo động giả cuối tuần; 5 điểm và 14,5% lấy từ `dq_ew` (`min_points`, sàn sai lệch trong `engine.py`) | Đã cài đặt; mốc 10 điểm chờ xác nhận (Q-62) |
| DEC-62 | `mad_z_thresh` do quản trị viên đổi được áp dụng cho mọi giám sát; để mặc định thì dùng độ nhạy theo Tier của `dq_ew` | Báo cáo rà soát, mục tham số không có tác dụng | Đã cài đặt |
| DEC-63 | Người dùng nhập mật khẩu CSDL trên giao diện. Hệ thống mã hóa AES-256-GCM, gắn với mã kết nối, không trả lại qua API. Thay cho phần "chỉ lưu tên biến môi trường" của R-24 | Yêu cầu của người phụ trách sản phẩm | Đã cài đặt; nơi giữ khóa chủ chờ xác nhận (Q-63) |
| DEC-64 | Quyền xem bảng được hỏi OpenMetadata khi đăng nhập, bằng token của chính người dùng, và nằm trong phiên do máy chủ ký | Báo cáo rà soát, danh sách trống khi đăng nhập thật | Đã cài đặt |
| DEC-65 | AI được ghi phương án sau khi chính người đang hỏi bấm nút cho phép của từng lần ghi. Trợ lý AI mặc định chỉ hỏi đáp; người dùng tự chọn tác tử có quyền đề nghị ghi | Yêu cầu của người phụ trách sản phẩm | Đã cài đặt |
| DEC-66 | Quản trị viên cấu hình các tác tử xử lý sự cố: hướng dẫn, công cụ, loại nội dung được đề nghị ghi | Yêu cầu của người phụ trách sản phẩm | Đã cài đặt |
| DEC-67 | Người phụ trách bảng được chia theo loại. Có người dùng đang hoạt động thì giao cho người đầu tiên và ghi nhóm phụ trách. Chỉ có nhóm hợp lệ thì giao vào hàng đợi của nhóm. Không còn ai hợp lệ thì giao nhóm của tài sản nếu nhóm có thật; nếu không thì để trống cho quản trị viên giao. Hệ thống không tự đặt tên nhóm theo miền | Báo cáo thẩm định PR 11, mục F-109 của báo cáo | Đã cài đặt |
| DEC-68 | Bản đồng bộ cây tổ chức có hạn 300 giây. Tiến trình web làm mới người dùng, bảng và cây tổ chức sau mỗi 100 giây, hoặc nhanh hơn nếu chu kỳ đồng bộ được cấu hình ngắn hơn. OpenMetadata không đổi thì chỉ gia hạn. Scheduler và outbox tự làm mới người dùng và bảng trong bộ nhớ của mình | Xác nhận của người phụ trách sản phẩm (hạn 300 giây, có làm mới); 100 giây là một phần ba thời hạn, để lỗi hai lần liên tiếp chưa làm mất quyền | Đã cài đặt |
| DEC-69 | Kỹ sư chỉ tạo hoặc sửa giám sát trên bảng đã được quản trị viên gắn với kết nối, đúng bảng và schema đã gắn. Quy định này áp dụng cả khi nhân bản và khôi phục phiên bản. Bảng thứ hai trong quy tắc đối chiếu cũng phải được gắn với cùng kết nối và được đọc trong cùng schema với bảng chính. Quản trị viên không bị giới hạn này | Xác nhận của người phụ trách sản phẩm (Q-66) | Đã cài đặt |
| DEC-70 | Đề nghị ghi của AI hết hiệu lực khi sự cố đóng hoặc phương án đã có bản mới hơn | Xác nhận của người phụ trách sản phẩm (Q-65); không đặt số giờ vì chưa có căn cứ | Đã cài đặt |

## 2. AI ghi phương án

1. Người dùng chọn tác tử trong khung Trợ lý AI của sự cố rồi đặt yêu cầu.
2. Tác tử trả lời kèm một đề nghị ghi có cấu trúc. Hệ thống kiểm tra loại ghi, công cụ, trường bắt buộc và phiên bản phương án. Đề nghị không hợp lệ bị từ chối kèm lý do.
3. Giao diện hiện toàn bộ nội dung sẽ ghi. Khi sửa phương án, giao diện hiện cả nội dung trước và sau.
4. Người dùng bấm nút nêu đúng việc sẽ làm ("Tạo bản nháp phương án", "Cập nhật phương án", "Gửi phương án đi duyệt") hoặc "Bỏ qua đề xuất". Hệ thống ghi bằng quyền của người đó và lưu nhật ký.

| Loại ghi | Điều kiện |
|---|---|
| Tạo phương án mới | Người dùng có quyền `propose_plan` trên miền của sự cố |
| Sửa phương án | Phương án ở trạng thái Nháp, Chờ phê duyệt hoặc Đã từ chối và chưa bị người khác sửa |
| Gửi phương án để duyệt | Phương án ở trạng thái Nháp và chưa bị người khác sửa |

AI không phê duyệt, không chạy phương án và không ghi vào CSDL nguồn. Từ SP-25, phương án chọn được job sửa dữ liệu đã khai báo trước (DEC-71, [SP-25](SP25_SUA_DU_LIEU_VA_TRAI_NGHIEM.md)). Người đã tạo hoặc đã sửa bất kỳ phiên bản nào của phương án không được tự duyệt phương án đó. Phương án có email, số điện thoại hoặc dữ liệu nhạy cảm khác không được gửi nội dung ra mô hình AI. Tắt quyền ghi của một tác tử làm mất hiệu lực các đề nghị đang chờ của tác tử đó.

Giới hạn mặc định là 4.000 token (DEC-76). Mô hình có suy luận cần giới hạn cao hơn. Khi thử với một mô hình 27 tỷ tham số, một lượt lập phương án dùng khoảng 6.400 token.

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

Menu trái gồm ba nhóm: Vận hành, Thiết lập giám sát, Quản trị. Nhóm Quản trị thu gọn mặc định. Mỗi trang quản trị có một mục riêng trong menu.

### Số liệu trên giao diện

- Chạy thử dùng chung hàm quyết định với bộ lập lịch và nêu riêng: số kỳ vượt ngưỡng, số kỳ chưa đủ số kỳ liên tiếp, số kỳ sẽ báo, số sự cố sẽ mở. Kết quả tính trên lịch sử của các kỳ vừa thử, giả sử sự cố chưa được đóng.
- Tổng số sự cố theo nguồn dùng cùng bộ lọc quyền theo bảng với danh sách sự cố.
- Miền dữ liệu chỉ được ghi "Ổn định" khi mọi bảng đã đo và đều đạt. Các trường hợp khác nêu rõ: Chưa đồng bộ, Chưa có bảng, Chưa giám sát, Chưa đánh giá, Không thể kiểm tra, Đang học dữ liệu, Đang theo dõi thử, Độ phủ chưa đầy đủ, Cần chú ý, Có lỗi, Khẩn cấp.
- Trang Quản trị > OpenMetadata có mục Tình trạng đồng bộ: trạng thái của từng lớp (người dùng và quyền, danh mục bảng, cây tổ chức) và số bảng nhận được, được xem, đã gắn kết nối, đang giám sát, đã đo.
- Mã phiên bản được ghi vào ảnh container lúc build qua `EW_GIT_SHA`. Thiếu biến này thì giao diện ghi "chưa ghi nhận mã phiên bản".

## 5. Thông báo

- Trang Quản trị > Thông báo chọn kênh chính, kênh dự phòng và số lần thử. "Gửi thử" gửi một tin thật qua kênh đang chọn và trả kết quả ngay, kể cả khi hệ thống đang ở chế độ mô phỏng.
- Địa chỉ kênh khai báo trên máy chủ. API chỉ trả kênh nào đã khai báo, không trả địa chỉ.
- Tùy chọn "Gửi thật ra ngoài hệ thống" vẫn phụ thuộc Q-58.

## 6. Giới hạn hiện tại

- `cusum_k`, `cusum_h` và `eta_slack_warn_min` được lưu nhưng engine chưa đọc. Trang Tham số phát hiện không hiển thị ba tham số này.
- Giám sát do kỹ sư tạo trước đây trên bảng chưa gắn kết nối vẫn chạy. Muốn sửa giám sát đó, bảng phải được gắn trước (DEC-69).
- Bảng chưa được gán miền trong OpenMetadata mang miền `unassigned`. Chỉ người có phạm vi toàn hệ thống nhìn thấy các bảng này.

- Nếu OpenMetadata không phản hồi quá 300 giây, quyền xem bảng theo cây tổ chức bị từ chối cho đến khi làm mới được (DEC-68).
- Lần làm mới tự động không đọc lại quan hệ nguồn - đích của bảng. Bấm đồng bộ để cập nhật quan hệ mới.

## 7. Nội dung cần xác nhận

| Mã | Nội dung | Phần chịu ảnh hưởng | Trạng thái |
|---|---|---|---|
| Q-62 | Số điểm lịch sử tối thiểu để so riêng ngày làm việc và cuối tuần (đang dùng 10). Mức nới 14,5%, số ngày cùng loại cần có để hạ báo động (đang dùng 2 với ngày làm việc, 1 với cuối tuần) và việc có tắt cơ chế hạ báo động cho bảng quan trọng hay không | DEC-61 | Đã xác nhận: giữ cơ chế hạ báo động cho mọi bảng, giữ các giá trị đang dùng |
| Q-63 | Đơn vị giữ khóa chủ, nơi sao lưu và chu kỳ đổi khóa | DEC-63 | Đã có công cụ kiểm tra và đổi khóa. Đơn vị giữ khóa, nơi sao lưu và chu kỳ: Chưa xác định |
| Q-64 | Danh sách tác tử, hướng dẫn và quyền đề nghị ghi của từng tác tử khi chạy chính thức | DEC-66 | Đã xác nhận: dùng ba tác tử mặc định |
| Q-65 | Thời hạn hiệu lực của một đề nghị ghi chưa được trả lời | DEC-65 | Đã xác nhận: không đặt thời hạn; hết hiệu lực khi sự cố đóng hoặc phương án có bản mới hơn (DEC-70) |
| Q-66 | Có bắt buộc gắn mọi bảng với kết nối trước khi kỹ sư tạo giám sát hay không | Tạo giám sát | Đã xác nhận: bắt buộc với kỹ sư (DEC-69) |
| Q-67 | Cách chọn người nhận khi bảng có nhiều người phụ trách (đang giao cho người đầu tiên) và nhóm nhận mặc định khi không còn ai hợp lệ | DEC-67 | Đã xác nhận: giao người đầu tiên; không còn ai hợp lệ thì để quản trị viên giao |
| Q-68 | Thời hạn của bản đồng bộ cây tổ chức và cơ chế làm mới tự động | Tình trạng đồng bộ, quyền theo bảng | Đã xác nhận: hạn 300 giây, tự làm mới (DEC-68) |

## 8. Đối chiếu với báo cáo thẩm định PR 11

Mã F-109 đến F-112 đã được dùng trong SP-21 với nghĩa khác, nên mã nguồn dùng mã ISSUE sau.

| Mã trong báo cáo thẩm định | Mã trong mã nguồn | Nội dung |
|---|---|---|
| F-109 | ISSUE-31 | Nhóm phụ trách bị coi là người dùng ngừng hoạt động |
| F-111 | ISSUE-32 | Chạy thử và lập lịch kết luận khác nhau |
| F-110 | ISSUE-33 | Tổng số sự cố không theo quyền từng bảng |
| F-114 | ISSUE-34 | Một ngày thấp che lần sụt sau |
| F-113 | ISSUE-35 | Miền chưa đo đủ bị ghi là ổn định |
| F-112, F-117 | ISSUE-36 | Các lớp đồng bộ lệch nhau mà không được nêu |
