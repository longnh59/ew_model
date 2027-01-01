# SP-29: Kết quả đo thật từ OpenMetadata và kịch bản dữ liệu đến trễ

Tài liệu mô tả bộ dữ liệu, job và test case do OpenMetadata và Airflow tự chạy để kiểm chứng luồng đồng bộ sang Early Warning (EW), kèm bảng ánh xạ giữa test case của OpenMetadata và giám sát của EW.

## 1. Quyết định

| ID | Nội dung | Trạng thái |
|---|---|---|
| DEC-86 | EW đọc trạng thái lần chạy gần nhất của job (pipeline) từ OpenMetadata và hiển thị job lỗi trên sự cố của các bảng mà job đó nạp, kể cả qua bảng upstream. EW không đọc trực tiếp Airflow. | Đã thực hiện |
| DEC-87 | Khi đồng bộ thấy test case của một sự cố đang mở đã đạt trở lại, EW tự ghi kết quả đo lại và chuyển sự cố sang chờ xác minh phục hồi. Người có quyền vẫn là người đóng sự cố. | Đã xác nhận (Q-88) |

## 2. Bộ kiểm thử

Bộ kiểm thử nằm trong schema `ew_qa_om` của cơ sở dữ liệu `bank_dwh`, tách khỏi các bảng nghiệp vụ. Dữ liệu là dữ liệu tổng hợp. Tài khoản ETL `ew_qa_etl` chỉ có quyền trong schema này.

| Tầng | Bảng | Job nạp |
|---|---|---|
| Nguồn | `src_merchant`, `src_card_txn` | `ew_qa_card_source` |
| Staging | `stg_card_txn` | `ew_qa_card_etl` |
| Core | `core_card_txn` | `ew_qa_card_etl` |
| Mart | `mart_card_daily`, `mart_merchant_risk` | `ew_qa_card_etl` |

Mỗi loại kết quả do một thành phần tự sinh ra. Chương trình chỉ khai báo, triển khai và chạy qua API; chương trình không ghi kết quả đo.

| Kết quả | Thành phần tạo ra | API được dùng |
|---|---|---|
| Dòng dữ liệu | Hai DAG chạy trên Airflow | Airflow `/api/v2/dags/{dag}/dagRuns` |
| Danh sách bảng, cột | Metadata ingestion của OpenMetadata | `/services/ingestionPipelines`, `/deploy`, `/trigger` |
| Profile | Profiler của OpenMetadata | Như trên |
| Kết quả test case | Test suite của OpenMetadata, mỗi bảng một suite | `/dataQuality/testSuites/basic`, `/dataQuality/testCases`, `/services/ingestionPipelines` |
| Lineage, trạng thái job | Connector Airflow của OpenMetadata | `/services/pipelineServices`, `/services/ingestionPipelines` |

## 3. Kịch bản

| Pha | Diễn biến | Kết quả mong đợi trong OpenMetadata |
|---|---|---|
| `start` | Nguồn giao 13 kỳ, trong đó một kỳ có số tiền âm và giao dịch bị giao hai lần. Kỳ hôm qua nguồn chưa giao, job ETL dừng ở bước `wait_source`. | 15 test case: 9 đạt, 6 lỗi. Trong 6 lỗi có 4 test đến trễ ở `src`, `stg`, `core`, `mart` và 2 test chất lượng ở nguồn. Job ETL: Failed |
| `recover` | Nguồn giao lại kỳ lỗi và giao bù kỳ hôm qua, job ETL chạy lại | 15 test case đạt. Job ETL: Successful |
| `clean` | Xóa khai báo trong OpenMetadata, hai job, kết nối Airflow, schema và tài khoản ETL | Không còn dữ liệu của bộ kiểm thử |

OpenMetadata 2.1.2 không có loại test riêng cho dữ liệu đến trễ. Test case đến trễ dùng loại Custom SQL Query, so kỳ mới nhất của bảng với ngày hôm qua theo giờ Việt Nam, và gán chiều chất lượng `Timeliness`. Chiều này không có sẵn nên được tạo qua API.

## 4. Các bước thực hiện

Các lệnh chạy trên máy chủ DEV, tại thư mục `deploy/demo_multi_storage`. Chương trình hỏi mật khẩu quản trị OpenMetadata và không in ra.

| Bước | Nơi thực hiện | Thao tác | Kết quả |
|---|---|---|---|
| 1 | Máy chủ | `bash sp29_om_real.sh start` | Bảng kết quả của 15 test case, 6 profile và 2 job. Lần đầu có thể chờ đến 5 phút để Airflow nhận job |
| 2 | OpenMetadata | Mở bảng `mart_card_daily`, xem tab Profiler & Data Quality và tab Lineage | Test đến trễ Failed, lineage có job `ew_qa_card_etl` |
| 3 | EW | Quản trị > OpenMetadata > Đồng bộ lại toàn bộ | Thông báo đồng bộ thành công |
| 4 | EW | Giám sát > Test case từ OpenMetadata | 15 test case kèm nhóm tương ứng ở EW |
| 5 | EW | Sự cố > “Không đạt: Dữ liệu mart_card_daily đến đúng hạn” | Khung “Job nạp dữ liệu đang lỗi” nêu job, thời điểm và bước dừng; khung bên dưới nêu sự cố ở bảng upstream |
| 6 | Máy chủ | `bash sp29_om_real.sh recover` | 15 test case đạt |
| 7 | EW | Đồng bộ lại toàn bộ, mở sự cố | Trạng thái Chờ xác minh phục hồi, nút Đóng sự cố |
| 8 | EW | Đóng các sự cố của bộ kiểm thử | Không còn sự cố mở trên schema `ew_qa_om` |
| 9 | Máy chủ | `bash sp29_om_real.sh clean` | Gỡ bộ kiểm thử |

Bước 8 thực hiện trước bước 9. Sau khi gỡ, test case không còn ở OpenMetadata nên EW không xác minh được phục hồi của sự cố còn mở.

EW cũng tự đồng bộ theo nhịp làm mới danh sách bảng, vì vậy sự cố có thể xuất hiện trước khi bấm nút ở bước 3.

## 5. Ánh xạ test case OpenMetadata với giám sát EW

Bảng gồm đủ 25 loại test có sẵn trong OpenMetadata 2.1.2. Cột Nhóm là nhóm EW gán khi đồng bộ. Cột Giám sát tương ứng là mẫu nên dùng khi muốn EW tự đo thay cho OpenMetadata.

| Loại test trong OpenMetadata | Nhóm ở EW | Giám sát tương ứng | Mức tương đương |
|---|---|---|---|
| `columnValuesToBeNotNull` | DQ-03 Đầy đủ | DQ03-T01 | Đủ. EW tính thêm chuỗi rỗng |
| `columnValuesMissingCount` | DQ-03 Đầy đủ | DQ03-T01 | Một phần. OpenMetadata đếm số dòng thiếu, EW dùng tỷ lệ |
| `columnValuesToBeUnique` | DQ-04 Không trùng | DQ04-T01 | Đủ, tính theo từng kỳ dữ liệu |
| `columnValuesToBeBetween` | DQ-05 Hợp lệ | DQ05-T01, kiểu khoảng giá trị | Đủ |
| `columnValueMinToBeBetween`, `columnValueMaxToBeBetween` | DQ-05 Hợp lệ | DQ05-T01, kiểu khoảng giá trị | Một phần. EW đếm tỷ lệ dòng ngoài khoảng, không so riêng giá trị nhỏ nhất hoặc lớn nhất |
| `columnValuesToBeInSet` | DQ-05 Hợp lệ | DQ05-T02, kiểu danh sách cho phép | Đủ |
| `columnValuesToBeNotInSet` | DQ-05 Hợp lệ | DQ05-T01, kiểu so sánh `!=` | Một phần. EW cấm được một giá trị, chưa có danh sách cấm |
| `columnValuesToMatchRegex` | DQ-05 Hợp lệ | DQ05-T01, kiểu mẫu ký tự | Đủ |
| `columnValuesToNotMatchRegex` | DQ-05 Hợp lệ | DQ05-T01, kiểu mẫu ký tự | Một phần. Cần viết mẫu theo chiều ngược lại |
| `columnValueLengthsToBeBetween` | DQ-05 Hợp lệ | DQ05-T01, kiểu mẫu ký tự `^.{a,b}$` | Đủ qua mẫu ký tự |
| `columnValuesSumToBeBetween` | DQ-05 Hợp lệ | DQ11-T01 khi có bảng đối chiếu | Một phần. EW không so tổng với khoảng cố định |
| `columnValuesToBeAtExpectedLocation` | DQ-05 Hợp lệ | Không có | Chỉ đo ở OpenMetadata |
| `columnValueMeanToBeBetween`, `columnValueMedianToBeBetween`, `columnValueStdDevToBeBetween` | DQ-08 Phân phối | DQ08-T01 | Khác cách đo. EW so phân phối với mốc bằng PSI, không so trung bình, trung vị hoặc độ lệch chuẩn |
| `tableRowCountToBeBetween`, `tableRowCountToEqual` | DQ-02 Khối lượng | DQ02-T01 | Một phần. OpenMetadata đếm cả bảng, EW đếm theo kỳ và so với lịch sử; EW chỉ đặt được mức tối thiểu |
| `tableRowInsertedCountToBeBetween` | DQ-02 Khối lượng | DQ02-T01 | Đủ về cách đo theo kỳ |
| `tableColumnCountToBeBetween`, `tableColumnCountToEqual`, `tableColumnToMatchSet` | DQ-09 Cấu trúc | DQ09-T01 | Đủ. EW so toàn bộ cột và kiểu với mốc |
| `tableColumnNameToExist` | DQ-09 Cấu trúc | DQ09-T01, DQ16-T01 | Đủ |
| `tableDiff` | DQ-11 Đối soát | DQ11-T01, DQ06-T01 | Một phần. OpenMetadata so từng dòng, EW so tổng hoặc so theo khóa |
| `tableCustomSQLQuery` | Theo chiều chất lượng gán trên test case; thiếu thì DQ-05 | Theo nội dung câu SQL | Tùy câu SQL |

Với nhóm DQ-05, EW tính dòng trống là không hợp lệ. Vì vậy kết quả của EW và OpenMetadata có thể khác nhau trên cột có dòng trống.

Quy tắc xếp nhóm:

| Mã | Quy tắc |
|---|---|
| RULE-29-01 | Chiều chất lượng gán trực tiếp trên test case được dùng trước. Chiều kế thừa từ loại test chỉ được dùng khi tên loại test không nhận biết được |
| RULE-29-02 | Chiều chất lượng ánh xạ như sau: Completeness → DQ-03, Uniqueness → DQ-04, Validity và Accuracy → DQ-05, Consistency → DQ-06, Integrity → DQ-07, Timeliness và Freshness → DQ-01 |

Các nhóm sau của EW không có loại test tương ứng có sẵn trong OpenMetadata 2.1.2: DQ-01 Đúng hạn, DQ-07 Tham chiếu, DQ-10 Luồng nạp dữ liệu, DQ-12 Ảnh hưởng dây chuyền, DQ-13 Dòng về trễ, DQ-14 Độ phủ theo segment, DQ-15 Liên chỉ số, DQ-16 Data contract. DQ-01, DQ-07 và DQ-13 có thể biểu diễn bằng Custom SQL Query kèm chiều chất lượng phù hợp.

## 6. Lỗi được phát hiện và sửa

| Hiện tượng | Nguyên nhân | Xử lý |
|---|---|---|
| Test case Custom SQL luôn vào nhóm Hợp lệ dù đã gán chiều khác | OpenMetadata 2.x trả `dataQualityDimension` dạng object, EW đọc như chuỗi | Đọc đúng tên chiều, áp dụng RULE-29-01 |
| Sự cố đến trễ không cho biết job nào lỗi | EW không đọc trạng thái chạy của job và bỏ thông tin job trên lineage | DEC-86 |
| OpenMetadata đã đo lại đạt nhưng phải mở từng sự cố để bấm Đo lại | Đồng bộ chỉ xử lý kết quả Failed | DEC-87 |
| Tiêu đề sự cố đọc như đang đạt, ví dụ “Dữ liệu đến đúng hạn” | Tiêu đề lấy nguyên tên test case | Thêm “Không đạt:” ở đầu tiêu đề |
| Gợi ý giám sát có thể nêu số dòng -1 | Profiler PostgreSQL lấy số dòng ước lượng; bảng chưa `ANALYZE` trả -1 | Bỏ qua số âm. Job kiểm thử chạy `ANALYZE` sau khi nạp |

Số dòng trong profile của PostgreSQL là số ước lượng tại lần `ANALYZE` gần nhất. Số này có thể khác số dòng mà test case đếm.

## 7. Nội dung cần xác nhận

| ID | Nội dung cần xác nhận | Phần chịu ảnh hưởng | Trạng thái |
|---|---|---|---|
| Q-88 | EW tự chuyển sự cố sang chờ xác minh phục hồi khi OpenMetadata đo lại đạt | DEC-87 | Đã xác nhận ngày 01/01/2027: giữ tự chuyển |
| Q-89 | Cơ sở dữ liệu nguồn chạy `ANALYZE` tự động đủ thường xuyên để profile phản ánh đúng số dòng | Mục 6 | Chờ xác nhận |

## 8. Kết quả kiểm thử

Kiểm thử ngày 30/12/2026 trên OpenMetadata 2.1.2 và Airflow 3.4.0 bản chính thức, PostgreSQL 16, chạy cục bộ. Kết quả trên DEV: chờ xác nhận.

| Nội dung | Kết quả |
|---|---|
| `start`, chạy hai lần liên tiếp | Đạt. 9 test đạt, 6 test lỗi đúng dự kiến, đủ 6 profile, lineage đủ 4 tầng, job ETL Failed tại `wait_source`. Thời gian khoảng 2 phút |
| Đồng bộ và mở sự cố trên giao diện EW, cơ sở dữ liệu EW mới | Đạt. 6 sự cố, khung job lỗi hiển thị đúng job và bước dừng |
| `recover` | Đạt. 15 test đạt, job ETL Successful |
| Đồng bộ lại, đóng một sự cố đến trễ | Đạt. Sự cố chuyển sang Chờ xác minh phục hồi và đóng được |
| `clean` | Đạt. Không còn schema, tài khoản, job và khai báo của bộ kiểm thử |
