# Hướng dẫn trình diễn toàn luồng cảnh báo và sửa dữ liệu

## 1. Mục đích và phạm vi

Tài liệu hướng dẫn người trình diễn thao tác trên giao diện EW, từ kết nối cơ sở dữ liệu đến khi dữ liệu lỗi được sửa và sự cố được đóng. Môi trường áp dụng là DEV, địa chỉ `https://ew.ondesign.io.vn`.

Dữ liệu trình diễn là dữ liệu tổng hợp trong schema `ew_qa_sp24` của database `bank_dwh`. Buổi trình diễn không sửa bảng nghiệp vụ `raw`, `stg`, `core` và `mart`.

Tình huống: bảng giao dịch `ew_qa_sp24.qa_transaction` bị nạp lặp ở kỳ gần nhất. Một số mã giao dịch xuất hiện nhiều hơn một dòng.

| Bước | Màn hình | Người thực hiện | Kết quả |
|---|---|---|---|
| 1 | Kết nối dữ liệu | Quản trị viên | Kết nối đọc được dữ liệu |
| 2 | OpenMetadata, Kết nối dữ liệu | Quản trị viên | Bảng trong danh mục được gắn với kết nối |
| 3 | Job sửa dữ liệu | Quản trị viên | Có cách sửa được phép dùng |
| 4 | Giám sát | Kỹ sư, quản trị viên | Giám sát trùng khóa chạy chính thức |
| 5 | Giám sát, Sự cố | Kỹ sư | Sự cố được mở |
| 6 | Sự cố | Kỹ sư, có AI hỗ trợ | Phương án được gửi duyệt |
| 7 | Sự cố | Chủ sở hữu dữ liệu | Phương án được duyệt |
| 8 | Sự cố | Quản trị viên | Dữ liệu được sửa và đo lại đạt |
| 9 | Sự cố | Quản trị viên | Dữ liệu được hoàn tác, sau đó sửa lại |
| 10 | Sự cố | Kỹ sư | Sự cố được đóng |

## 2. Chuẩn bị

### 2.1. Tài khoản

| Vai trò | Tài khoản | Việc thực hiện |
|---|---|---|
| Quản trị viên | `admin@open-metadata.org` | Bước 1, 2, 3, 4, 8, 9 |
| Kỹ sư dữ liệu ngân hàng | `de.bank@datamind.local` | Bước 4, 5, 6, 10 |
| Chủ sở hữu dữ liệu | `owner.exec@datamind.local` | Bước 7 |

Mật khẩu hai tài khoản kiểm thử nằm trong tệp `.demo_accounts.txt` trên máy chủ. Ba tài khoản được mở trên ba cửa sổ trình duyệt riêng (cửa sổ thường, cửa sổ ẩn danh và một trình duyệt khác) để không phải đăng nhập lại giữa các bước.

Tài khoản `ops.digital` chỉ phụ trách miền Digital nên không chạy được phương án của miền Banking. Quản trị viên thực hiện bước 8.

### 2.2. Tạo bảng trình diễn

Lệnh sau chạy một lần trên máy chủ. Lệnh tạo schema `ew_qa_sp24`, ghi danh các bảng vào OpenMetadata và gắn bốn bảng với kết nối của `bank_dwh`. Lệnh hỏi mật khẩu quản trị OpenMetadata.

```bash
bash /opt/ew_model/deploy/demo_multi_storage/sp24.sh prep
```

### 2.3. Nạp dữ liệu lỗi

Lệnh sau chạy trước mỗi buổi trình diễn và chạy lại được nhiều lần. Lệnh nạp lại dữ liệu sạch, tạo tài khoản ghi `ew_fix` và thêm các dòng trùng ở kỳ gần nhất. Người chạy đặt mật khẩu cho `ew_fix` khi được hỏi và dùng lại mật khẩu này ở bước 3.

```bash
bash /opt/ew_model/deploy/demo_multi_storage/sp24.sh demo
```

Dòng cuối của kết quả ghi kỳ dữ liệu, số dòng, số mã giao dịch khác nhau và số dòng thừa. Người trình diễn ghi lại ba số này để đối chiếu ở bước 8.

### 2.4. Kiểm tra trước buổi trình diễn

| STT | Nội dung kiểm tra | Kết quả cần có |
|---|---|---|
| 1 | Ba tài khoản đăng nhập được | Vào được trang Công việc của tôi |
| 2 | Quản trị > OpenMetadata | Các lớp dữ liệu ở trạng thái Đã đồng bộ |
| 3 | Quản trị > Lịch chạy | Có tiến trình nền báo về |
| 4 | Kết nối dữ liệu | Kết nối tới `bank_dwh` ở trạng thái Dùng được |
| 5 | Kết nối AI của `de.bank` | Có API key của nhà cung cấp được phép dùng; phụ thuộc Q-71 |

Khi chưa có kết nối AI, bước 6 dùng cách lập phương án bằng tay tại mục 3.6.2.

## 3. Các bước trình diễn

### 3.1. Bước 1: Kết nối cơ sở dữ liệu

Người thực hiện: quản trị viên.

1. Mở **Kết nối dữ liệu**, bấm **Thêm kết nối**.
2. Chọn **Loại cơ sở dữ liệu**. Form chỉ hiện các ô cần cho loại đã chọn.
3. Nhập máy chủ `demo_bank_pg`, cổng `5432`, database `bank_dwh`, tài khoản `dwh_ro` và mật khẩu (biến `DEMO_PG_RO_PASS` trong tệp `.env.demo` trên máy chủ).
4. Bấm **Kiểm tra kết nối**.

Kết quả: hộp thoại hiện năm bước gồm driver, kết nối máy chủ, đăng nhập, quyền chỉ đọc và đọc danh sách bảng. Bước không đạt ghi rõ nguyên nhân. Nút **Sửa thông tin** đưa con trỏ về ô cần sửa.

DEV đã có kết nối tới database này. Người trình diễn bấm **Đóng**, sau đó bấm **Hủy** để không tạo kết nối trùng.

![Hình 1. Kết quả kiểm tra kết nối](05)

### 3.2. Bước 2: Đồng bộ danh mục và liên kết bảng

Người thực hiện: quản trị viên.

1. Mở **Quản trị > OpenMetadata**, bấm **Đồng bộ lại toàn bộ** và xác nhận.
2. Mở **Kết nối dữ liệu**, bấm **Liên kết bảng OpenMetadata**.
3. Chọn kết nối tới `bank_dwh` tại **Kết nối dùng để đọc bảng**.
4. Chọn `demo_bank_pg` tại **Database service**.
5. Bấm **Chọn tất cả … bảng đang lọc**. Hệ thống chọn bảng ở mọi trang và bỏ qua bảng đã liên kết.
6. Bấm **Liên kết … bảng đã chọn**.

Kết quả: thông báo nêu số bảng đã liên kết. Trạng thái của các bảng chuyển thành Đã liên kết.

Ô đánh dấu ở đầu cột chọn các bảng chưa liên kết của trang đang xem. Mỗi lần liên kết chỉ nhận bảng của một database. Bảng hệ thống của cơ sở dữ liệu không hiện trong danh sách.

![Hình 2. Chọn tất cả bảng để liên kết](06)

### 3.3. Bước 3: Khai báo job sửa dữ liệu

Người thực hiện: quản trị viên. Bước này làm một lần; các buổi sau dùng lại job đã lưu.

1. Mở **Quản trị > Job sửa dữ liệu**, bấm **Thêm job**.
2. Nhập các ô theo bảng dưới đây.
3. Bấm **Kiểm tra**, đọc số dòng trước và sau khi sửa.
4. Bấm **Kiểm tra và lưu**.

| Ô nhập | Giá trị |
|---|---|
| Tên job | Bỏ giao dịch trùng mã |
| Kết nối | Kết nối tới `bank_dwh` |
| Bảng cần sửa | `ew_qa_sp24.qa_transaction` |
| Cột kỳ dữ liệu | `observed_for` |
| Cách sửa | Bỏ dòng trùng khóa, giữ dòng mới nhất |
| Các cột khóa | `txn_id` |
| Cột xác định dòng mới nhất | `updated_at` |
| Tối đa bao nhiêu dòng mỗi lần | `1000` (giá trị cho dữ liệu trình diễn; giá trị chính thức phụ thuộc Q-78) |
| Tài khoản ghi | `ew_fix` |
| Mật khẩu tài khoản ghi | Mật khẩu đã đặt tại mục 2.3 |

Kết quả: hệ thống báo Dùng được và nêu số dòng trước, sau khi sửa. Dữ liệu chưa thay đổi. Job chỉ chạy khi một phương án có dùng job được duyệt.

![Hình 3. Kiểm tra job trước khi lưu](08)

### 3.4. Bước 4: Tạo giám sát

Người thực hiện: kỹ sư tạo, quản trị viên bật chính thức. Bước này làm một lần.

1. Kỹ sư mở **Giám sát > Tạo giám sát**, nhập **Tên giám sát**. Để trống thì hệ thống tự đặt theo dấu hiệu và bảng.
2. Chọn kết nối, nhập bảng `ew_qa_sp24.qa_transaction`. Hệ thống điền bảng tương ứng trong OpenMetadata và cột kỳ dữ liệu. Khi OpenMetadata đã có test case hoặc profile của bảng, form liệt kê test case đã có và các gợi ý điền sẵn.
3. Chọn dấu hiệu **Trùng khóa chính, khóa nghiệp vụ hoặc khóa tổ hợp**, cột cần đo `txn_id`.
4. Để trống hai ngưỡng để dùng giá trị mặc định ghi mờ trong ô.
5. Bấm **Chạy thử trên dữ liệu thật**. Bảng kết quả cho biết kỳ nào vượt ngưỡng và số sự cố sẽ mở.
6. Bấm **Lưu, theo dõi thử**.
7. Quản trị viên mở **Giám sát**, chọn **Khác > Bật chính thức** và xác nhận.

Khi bảng chưa có trong OpenMetadata, kỹ sư hoặc quản trị viên bấm **Khai báo bảng tại đây** ở mục 2. Khi lưu, hệ thống đo thêm tối đa 13 kỳ đã qua để có đường xu hướng.

Kết quả: giám sát ở chế độ Chính thức. Ở chế độ Theo dõi thử, hệ thống vẫn đo nhưng không mở sự cố.

![Hình 4. Kết quả chạy thử giám sát](10)

### 3.5. Bước 5: Phát hiện và mở sự cố

Người thực hiện: kỹ sư.

1. Mở **Giám sát**, bấm **Đo ngay** ở giám sát vừa tạo.
2. Đọc giá trị đo và mức bình thường, bấm **Mở sự cố**.

Kết quả: trang sự cố nêu chuyện gì đã xảy ra, bảng và báo cáo downstream, người phụ trách, hạn xử lý và việc tiếp theo. Khi không bấm Đo ngay, scheduler đo theo lịch và mở sự cố.

Trước khi có sự cố, giám sát có ngưỡng cố định và xu hướng đều hiển thị dòng "Sắp vượt ngưỡng" tại **Công việc của tôi** và **Giám sát**. Người phụ trách nhận thông báo ở biểu tượng chuông; bấm thông báo để mở đúng giám sát, sự cố hoặc phương án. Lệnh `sp26_full_cases.py full-check` tạo sẵn trường hợp dự báo. Quy tắc dự báo và người nhận nêu tại `docs/SP27_LUONG_DU_BAO_DEN_XU_LY.md`.

![Hình 5. Trang sự cố](14)

### 3.6. Bước 6: Lập phương án

#### 3.6.1. Có AI hỗ trợ

Người thực hiện: kỹ sư. Mục a chỉ làm lần đầu.

a) Khai báo kết nối AI

1. Bấm ảnh đại diện, chọn **Kết nối AI cá nhân**, bấm **Thêm kết nối AI**.
2. Chọn nhà cung cấp, nhập API URL và API key. Khóa được mã hóa khi lưu và không hiển thị lại.
3. Địa chỉ chưa được phép: bấm **Xin duyệt**. Quản trị viên mở cùng trang, duyệt tên miền trong tab **Nhà cung cấp được phép**. Kỹ sư bấm **Kiểm tra lại địa chỉ**.
4. Bấm **Lưu và kiểm tra**, chọn mô hình.

b) Nhờ AI lập phương án

1. Tại trang sự cố, bấm **Nhờ AI đề xuất cách sửa**.
2. Đọc nguyên nhân có thể, các bước, điều kiện dừng và cách quay lại.
3. Bấm **Đồng ý và gửi duyệt**, hoặc bấm **Lưu nháp để sửa thêm**.

Kết quả: phương án có bước dùng job Bỏ giao dịch trùng mã và ở trạng thái Chờ phê duyệt. AI không ghi gì trước khi kỹ sư đồng ý. AI nhận số đo và thông tin mô tả của sự cố, không nhận dữ liệu từng dòng.

![Hình 6. Phương án do AI đề xuất đã gửi duyệt](18)

#### 3.6.2. Không có AI

1. Tại trang sự cố, bấm **Đề xuất phương án**. Khi tài khoản đã có kết nối AI, nút này nằm trong **Thao tác khác**.
2. Đọc các bước đã điền sẵn: bước sửa bằng job và bước đo lại.
3. Bấm **Gửi duyệt**.

### 3.7. Bước 7: Duyệt phương án

Người thực hiện: chủ sở hữu dữ liệu.

1. Mở **Công việc của tôi**, phương án nằm trong mục Chờ phê duyệt.
2. Mở sự cố, bấm **Xem và duyệt**, đọc các bước.
3. Bấm **Duyệt**.

Kết quả: phương án sẵn sàng chạy. Người lập phương án không duyệt được phương án của mình.

![Hình 7. Phương án chờ duyệt](20)

### 3.8. Bước 8: Chạy phương án

Người thực hiện: quản trị viên.

1. Mở sự cố, chọn tab **Phương án**.
2. Bấm **Chạy phương án**, đọc nội dung xác nhận, bấm **Chạy**.

Kết quả: từng bước hiện trạng thái Đã thực hiện. Bước sửa nêu số dòng trước, số dòng sau và tên bảng sao lưu. Bước đo lại báo đã đạt. Số dòng sau khi sửa bằng số mã giao dịch khác nhau đã ghi tại mục 2.3.

![Hình 8. Kết quả chạy phương án](23)

### 3.9. Bước 9: Hoàn tác

Người thực hiện: quản trị viên.

1. Tại tab **Tổng quan**, mục **Dữ liệu đã được sửa**, bấm **Hoàn tác** và xác nhận.
2. Kiểm tra số dòng đã trở về như trước khi sửa. Sự cố trở về trạng thái Đang xử lý.
3. Mở tab **Phương án**, chạy lại phương án như bước 8.

Hệ thống từ chối hoàn tác khi dữ liệu của kỳ đã thay đổi sau lần sửa.

![Hình 9. Dữ liệu đã được sửa và nút Hoàn tác](24)

### 3.10. Bước 10: Đóng sự cố

Người thực hiện: kỹ sư.

1. Mở sự cố, bấm **Đóng sự cố**.
2. Kiểm tra lý do và nội dung đã kiểm tra được điền sẵn từ kết quả đo lại.
3. Bấm **Đóng sự cố**.

Kết quả: sự cố ở trạng thái Đã xử lý. Tab **Lịch sử** ghi các lần phát hiện, đo lại, hoàn tác và đóng, kèm người thực hiện và thời điểm.

![Hình 10. Đóng sự cố](26)

## 4. Ý nghĩa các tham số

| Tham số | Màn hình | Tác động khi thay đổi |
|---|---|---|
| Mã hóa đường truyền (TLS) | Kết nối dữ liệu | Tự động: theo khả năng của máy chủ. Bắt buộc mã hóa: từ chối khi máy chủ không hỗ trợ. Kèm kiểm tra chứng chỉ: từ chối thêm khi chứng chỉ không đáng tin |
| Cảnh báo khi tỷ lệ lỗi từ (%) | Giám sát | Hạ xuống thì báo sớm hơn và nhiều cảnh báo hơn |
| Sự cố khi tỷ lệ lỗi từ (%) | Giám sát | Từ mức này hệ thống mở sự cố và gửi thông báo. Giá trị không nhỏ hơn mức cảnh báo |
| Báo sau số kỳ lỗi liên tiếp | Giám sát, Tùy chọn nâng cao | Tăng lên thì bớt báo nhầm nhưng báo muộn hơn |
| Cột thời điểm cập nhật | Giám sát, Tùy chọn nâng cao | Cho biết dữ liệu trễ bao lâu và đã đổi kể từ lúc lỗi hay chưa |
| Tối đa bao nhiêu dòng mỗi lần | Job sửa dữ liệu | Kỳ có nhiều dòng hơn thì job dừng và không sửa |
| Schema chứa bản sao lưu | Job sửa dữ liệu | Để trống thì bảng sao lưu nằm cùng schema với bảng cần sửa. Hệ thống không tự xóa bảng sao lưu |

## 5. Xử lý tình huống

| Hiện tượng | Nguyên nhân | Cách xử lý |
|---|---|---|
| Máy chủ yêu cầu mật khẩu nhưng chưa nhập | Kết nối chưa có mật khẩu, hoặc biến môi trường đã khai báo không có giá trị | Nhập mật khẩu trong form sửa kết nối |
| Máy chủ không hỗ trợ đường truyền mã hóa | Máy chủ không bật TLS | Chọn mức Tự động nếu mạng nội bộ được phép không mã hóa |
| Loại cơ sở dữ liệu ghi "máy chủ chưa cài" | Máy chủ ứng dụng thiếu driver SQL Server hoặc Oracle | Cài driver rồi dựng lại ứng dụng |
| Nút Liên kết không bấm được | Bảng đang chọn thuộc nhiều database | Lọc theo Database service rồi chọn lại |
| Số bảng ít hơn OpenMetadata | Bảng hệ thống được ẩn, hoặc tài khoản đồng bộ không có quyền xem | Đối chiếu dòng "Đã nhận … bảng" trên trang liên kết bảng |
| Bảng không liên kết được do khác loại | Kết nối đang chọn khác loại cơ sở dữ liệu với bảng | Tạo kết nối đúng loại rồi liên kết lại |
| Giám sát ghi Không đo được | Cột, ngưỡng hoặc bảng không hợp lệ; nguyên nhân ghi ở cột Lần đo gần nhất | Bấm **Sửa cấu hình** |
| Kỹ sư không tạo được giám sát trên một bảng | Bảng chưa được liên kết | Bảng có trong OpenMetadata: quản trị viên thực hiện bước 2. Bảng chưa có: kỹ sư khai báo tại form tạo giám sát |
| Đo ngay không mở sự cố | Giám sát ở chế độ Theo dõi thử, hoặc dữ liệu của kỳ không lỗi | Bật chính thức; chạy lại lệnh tại mục 2.3 |
| Kiểm tra job báo sai mật khẩu | Mật khẩu `ew_fix` đã đổi ở lần chạy lệnh gần nhất | Sửa job, nhập mật khẩu mới |
| AI trả lời bị cắt giữa chừng | Giới hạn độ dài trả lời thấp | Tăng giới hạn trong Kết nối AI cá nhân |
| Trạng thái chưa rõ kết quả khi chạy | Mất phản hồi từ cơ sở dữ liệu | Bấm **Kiểm tra lại** trên trang sự cố |

## 6. Trình diễn lại và dọn dẹp

Để trình diễn lại, chạy lệnh tại mục 2.3, đóng sự cố còn mở của lần trước, sau đó bắt đầu từ bước 5. Khi đổi mật khẩu `ew_fix`, nhập mật khẩu mới vào job trước khi chạy phương án.

Để dọn toàn bộ, tắt giám sát và job đã tạo trên giao diện, sau đó chạy lệnh dưới đây. Lệnh xóa schema `ew_qa_sp24` cùng các bảng sao lưu trong schema đó, tài khoản `ew_fix` và các bảng trình diễn trong OpenMetadata.

```bash
bash /opt/ew_model/deploy/demo_multi_storage/sp24.sh clean --drop-schema
```

Kịch bản dữ liệu đến trễ do job Airflow lỗi, với test case và profile do OpenMetadata tự chạy, được mô tả tại [SP-29](SP29_OPENMETADATA_CHAY_THAT_VA_DU_LIEU_TRE.md).

## 7. Phạm vi hỗ trợ cơ sở dữ liệu

| Loại | Giám sát | Bắt buộc TLS | Sửa dữ liệu bằng job | Driver trên DEV |
|---|---|---|---|---|
| PostgreSQL | Có | Có | Có | Đã cài |
| MySQL, SingleStore | Có | Có | Có; chưa kiểm trên SingleStore | Đã cài |
| ClickHouse | Có | Có; chưa kiểm với máy chủ thật | Chưa hỗ trợ | Đã cài |
| SQL Server | Có | Có; chưa kiểm với máy chủ thật | Chưa hỗ trợ | Chưa cài |
| Oracle | Có | Chưa hỗ trợ | Chưa hỗ trợ | Chưa cài |
| SQLite | Có | Không áp dụng | Có | Có sẵn |
| DuckDB | Có | Không áp dụng | Chưa hỗ trợ | Đã cài |

Chưa hỗ trợ kết nối qua SSH tunnel, Oracle SID hoặc wallet, SQL Server named instance và Kerberos.

## 8. Nội dung cần xác nhận

| Mã | Nội dung | Phần chịu ảnh hưởng | Trạng thái |
|---|---|---|---|
| Q-71 | Nhà cung cấp AI, API key và loại dữ liệu được phép gửi khi trình diễn trên DEV | Mục 2.4, 3.6.1 | Chờ xác nhận |
| Q-77 | Đơn vị cấp và giữ tài khoản ghi, thời gian giữ bảng sao lưu | Mục 3.3 | Chưa xác định |
| Q-78 | Số dòng tối đa của mỗi job và danh sách bảng được phép sửa khi chạy chính thức | Mục 3.3 | Chưa xác định |

Các bước tại mục 3 đã được thực hiện trọn vẹn trên môi trường thử cục bộ gồm PostgreSQL thật, mô hình AI thật và OpenMetadata giả lập. Kết quả trên DEV: chờ xác nhận.
