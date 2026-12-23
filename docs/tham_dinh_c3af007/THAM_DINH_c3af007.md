# Thẩm định độc lập hệ thống cảnh báo sớm chất lượng dữ liệu

**longnh59/ew_model** · [c3af007](https://github.com/longnh59/ew_model/commit/c3af007f50bc1325d8e3875dcf20f8410c470398) · `feat/ui-om-explore` · 21/12/2026

[Đi tới 55 kịch bản và sơ đồ](#kich-ban) · [Kế hoạch điều chỉnh](README.md) · [Bằng chứng kiểm thử](KIEM_CHUNG.md) · [Giao việc cho Antigravity](PROMPT_ANTIGRAVITY.md)

> Mục 1–6 chuyển từ báo cáo PDF 26 trang, giữ các bảng và liên kết theo SHA. Tên UC được viết đầy đủ. Phụ lục mới ở cuối là **đề xuất kiểm thử**, tách khỏi kết quả quan sát ở bản gốc. F01–F38 là mã phát hiện của cuộc thẩm định, khác mã nhóm chức năng F-xx trong đặc tả. Tài liệu Word do chủ dự án cung cấp, không cần đưa bản gốc hoặc dữ liệu thật vào kho mã.

## Mục lục

- [Trang 1 · Đủ để trình diễn, chưa thể dùng cho ca trực](#trang-1)
- [Trang 2 · Tám trụ cột và căn cứ chấm điểm](#trang-2)
- [Trang 3 · 91 test qua trên mỗi phiên bản Python](#trang-3)
- [Trang 4 · Từ tình huống trong Word đến máy chủ](#trang-4)
- [Trang 5 · Nghiêm trọng    /    F01 – F05](#trang-5)
- [Trang 6 · Cao    /    F06 – F10](#trang-6)
- [Trang 7 · Cao    /    F11 – F15](#trang-7)
- [Trang 8 · Cao    /    F16 – F20](#trang-8)
- [Trang 9 · Cao    /    F21 – F25](#trang-9)
- [Trang 10 · Trung bình    /    F26 – F31](#trang-10)
- [Trang 11 · Trung bình    /    F32 – F36](#trang-11)
- [Trang 12 · Thấp    /    F37 – F38](#trang-12)
- [Trang 13 · UC-01 đến UC-14    /    Tier, monitor và kích hoạt](#trang-13)
- [Trang 14 · UC-15 đến UC-28    /    Điểm học và cảnh báo sớm](#trang-14)
- [Trang 15 · UC-29 đến UC-42    /    Phương pháp và vòng đời sự cố](#trang-15)
- [Trang 16 · UC-43 đến UC-55    /    Phản hồi, ML và kết quả đầu cuối](#trang-16)
- [Trang 17 · Sáu máy trạng thái](#trang-17)
- [Trang 18 · Mười chính sách vận hành](#trang-18)
- [Trang 19 · Nhóm C    /    Giá trị chờ phê duyệt](#trang-19)
- [Trang 20 · 55 loại cảnh báo trong Word được thể hiện ra sao](#trang-20)
- [Trang 21 · Ba mươi quy tắc phát triển và bảo vệ dữ liệu](#trang-21)
- [Trang 22 · Giá trị của mô hình và giới hạn bằng chứng](#trang-22)
- [Trang 23 · Bảy dialect    /    Điều đã chạy và điều còn thiếu](#trang-23)
- [Trang 24 · Từ Grid đến báo cáo và bàn giao ca](#trang-24)
- [Trang 25 · Thứ tự khắc phục và điều kiện ra quyết định](#trang-25)
- [Trang 26 · Phương án triển khai trên máy chủ](#trang-26)
- [Phụ lục mới · Các tình huống, sơ đồ và tiêu chí kiểm thử](#kich-ban)

<a id="trang-1"></a>

## 1. Tóm tắt điều hành

### Đủ để trình diễn, chưa thể dùng cho ca trực

Chuẩn gốc là tệp Word “Cảnh báo sớm chất lượng dữ liệu”, đặc biệt mục 1, 5–10. Khi yêu cầu có hai cách hiểu, dùng quyết định đã xác nhận trong tài liệu use case. Ký hiệu F là phát hiện, B là phép thử bổ sung và H1 là phiên HTTP tắt lab.

| Mốc | Kết luận | Căn cứ quyết định |
| --- | --- | --- |
| PoC / pilot nội bộ | Sẵn sàng có điều kiện | Có thể nghiệm thu phép tính và demo cô lập. Chỉ pilot có giám sát sau P0. Chưa dùng thông báo để quyết định phát hành dữ liệu thật. |
| Production Datamind | Chưa sẵn sàng | DAG không chạy được trên cấu hình sạch. Có đường bỏ sót P1 và điểm sau chốt. Thiếu lưu trữ bền vững, danh tính và xác nhận giao tin. |

| # | Năm điểm mạnh đã kiểm tra | Bằng chứng | Năm rủi ro cần xử lý ngay |
| --- | --- | --- | --- |
| 1 | ETA theo dõi ở 01:30, mở 02:30 và cập nhật cùng sự cố ở 03:30. | [`test_doc.py:62-77`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L62-L77) | F01–02 • Tác vụ production bị từ chối hoặc lỗi. Tác vụ P1 báo lỗi trái Q-57. |
| 2 | Phân đoạn bị thiếu được điền 0. Lào Cai báo FAIL cả 7 kỳ trong mô phỏng. | [`test_doc.py:79-92`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L79-L92) | F03, F06–07 • Bỏ qua điểm đã chốt, báo khi chưa đủ mẫu, chưa chứng minh phát hiện trước 05:00. |
| 3 | Ma trận ưu tiên khớp 16/16. Trường hợp gốc đến trước chỉ tạo một thông báo. | [`policy.json:15-21`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/policy.json#L15-L21) · [`test_doc.py:123-132`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L123-L132) | F04, F08, F18 • P1 nâng cấp không phát lại, SLA hiển thị trễ, SENT có thể chỉ là ghi tệp. |
| 4 | API chặn chạy tác tử chưa duyệt. SQL kiểm chứng có giới hạn thời gian và số dòng. | [`ai_ops.py:57-75`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ai_ops.py#L57-L75) · [`test_ai_ops.py:141-159`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/test_ai_ops.py#L141-L159) | F12–15 • Token dùng chung, chưa có quyền theo tài sản. Kết quả SQL có thể vào nhật ký. |
| 5 | SQLite gom điểm sau khi đọc. Có test song song, timeout và thử lại đến giới hạn. | [`test_flow.py:331-364`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/test_flow.py#L331-L364) · [`test_flow.py:500-559`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/test_flow.py#L500-L559) | F05, F11 • Thay pod không có ổ bền. Nhánh SingleStore có thể commit một phần sau lỗi. |

#### Phạm vi đáp ứng   /   10 UC đủ mã  •  43 một phần  •  2 trống

Đây là đối chiếu từng đầu ra trong 55 use case. Word §9 còn liệt kê 55 loại cảnh báo theo 10 nhóm. Hai danh sách có mục đích khác nhau. Test T8 kiểm tra phủ mã MET-01 đến MET-31 và LOAD_PROGRESS trên mô phỏng. Chưa chứng minh thu thật đủ 31 metric, giao tin đến đúng người hay giảm thời gian phát hiện ngoài thực tế.


<a id="trang-2"></a>

## 2. Điểm đánh giá

### Tám trụ cột và căn cứ chấm điểm

Điểm là phán đoán kỹ thuật theo mục tiêu vận hành trong Word. Mức 0–3 là thiếu đường chạy thiết yếu, 4–6 là có mã nhưng còn thiếu bằng chứng, 7–8 là đã kiểm thử tích hợp đáng kể, 9–10 đòi hỏi bằng chứng vận hành thực. Lỗi nghiêm trọng có quyền chặn phát hành.

| Trụ cột | Điểm /10 | Nhận định | Nguồn |
| --- | --- | --- | --- |
| 1  Nghiệp vụ, chính sách | 5,0 | Có phân bậc, xử lý nhãn và máy trạng thái. Giao tin, xác nhận Tier, cửa sổ ổn định và SLA chưa khép kín. | [`engine.py:847-897`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L847-L897) · [`web_app.py:839-851`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L839-L851) |
| 2  Toán, ML và AI Ops | 5,5 | Có 9 phương pháp và 4 thành phần ML. Tái hiện được ETA, PSI, MAD thuần. Brier/MAE trong mẫu chưa đủ để bật ML tự động. | [`detect.py:10-114`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/detect.py#L10-L114) · [`ml_layer.py:119-125`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/ml_layer.py#L119-L125) · [`ml_layer.py:273-290`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/ml_layer.py#L273-L290) |
| 3  Kiến trúc và hiệu năng | 5,0 | Có lớp SQL, hàm phát hiện thuần và khóa nội bộ. Còn hai bộ tính Tier, chốt toàn kho, cấu hình nhiều tệp và lỗi nguyên tử ở S2. | [`engine.py:367-374`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L367-L374) · [`config_store.py:540-562`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L540-L562) |
| 4  AppSec, IAM, riêng tư | 4,0 | Kiểm tra token ghi khi tắt lab và giới hạn SQL hoạt động. Đọc, danh tính người duyệt và đầu ra SQL chưa đủ cho dữ liệu nhạy cảm. | [`web_app.py:910-926`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L910-L926) · [`ai_ops.py:770-776`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ai_ops.py#L770-L776) |
| 5  UI và vận hành | 6,0 | Có Grid, cây tài sản, ngăn xử lý và xác nhận thao tác. Còn thiếu mốc trên biểu đồ và thông tin chuyển cấp. Chưa xác minh hiển thị live. | [`app.js:578-592`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L578-L592) · [`app.js:1447-1453`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L1447-L1453) · [`web_app.py:518-527`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L518-L527) |
| 6  Đa CSDL, Datamind | 2,5 | Bảy bộ sinh SQL, API và manifest hiện hữu. Cấu hình sạch không chạy thu thật. PostgreSQL mới dừng ở DDL và di chuyển một phần. | [`db_adapters.py:573-633`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L573-L633) · [`pg_store.py:213-290`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/pg_store.py#L213-L290) |
| 7  Kiểm thử và CI | 6,5 | Hai lượt địa phương đều 91/91. Có đường lỗi, đồng thời và HTTP. Còn thiếu hợp đồng DAG/API và kiểm thử lần chốt thứ hai. | [`ci.yml:11-35`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/.github/workflows/ci.yml#L11-L35) · [`test_datamind.py:412-420`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/test_datamind.py#L412-L420) |
| 8  Tài liệu, bàn giao | 5,0 | Có mã quyết định và ma trận đầu ra. Hướng dẫn khởi chạy lab dùng được. Một số tuyên bố triển khai và kết quả mô phỏng đã cũ. | [`README.md:19-38`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/README.md#L19-L38) · [`dq_ew/README.md:183-220`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/README.md#L183-L220) |

#### Cách đọc bằng chứng

Tên tệp là liên kết tới đúng SHA. USE là tài liệu use case, POL là kế hoạch chính sách, IAM là kế hoạch định danh, DM là kế hoạch Datamind, SPEC là đặc tả đầu vào. Tên tệp Python không trùng nhau. DAG K01/02, K03, K04 nằm trong datamind_deploy/airflow_dags/.


<a id="trang-3"></a>

## 3. Kết quả kiểm thử thực tế

### 91 test qua trên mỗi phiên bản Python

Chạy ba lệnh yêu cầu tại từng thư mục với python -W default -m unittest … -v trên Python 3.12.16. Lần hai dùng Python 3.13.5 và cách gọi module từ gốc như CI cho live_lab. Thời gian theo unittest, các bộ chạy song song, không cộng thành thời gian thực toàn phiên.

| Bộ | Pass / fail / error | 3.12 • giây | 3.12 • RW | 3.13 • giây | 3.13 • RW | Phạm vi |
| --- | --- | --- | --- | --- | --- | --- |
| dq_ew | 26 / 0 / 0 | 44,540 | 0 | 56,562 | 16 | test_doc, test_extensions |
| live_lab | 59 / 0 / 0 | 8,358 | 0 | 9,041 | 7 | flow, config_api, ai_ops, multi_db_domains, asset_spec, improvements |
| datamind_deploy | 6 / 0 / 0 | 0,614 | 0 | 0,645 | 0 | test_datamind |

#### Giới hạn của kết quả xanh

Không có skip hoặc DeprecationWarning. RW đếm dòng “ResourceWarning: unclosed database”, không đếm dòng gợi ý tracemalloc. GitHub Actions push #49719754033 thành công, workflow dùng 3.11 và 3.13. Chưa tự chạy 3.11. Test thời gian cố định có thể bị kẹp nếu đồng hồ trước 01/12/2026 (test_doc.py:10–19, engine.py:325–337).

| 13 tuần • tự gắn nhãn | Phát hiện đợt | Precision điểm | FAIL sai | WARN + FAIL | Gốc / con | Thông báo P1 / P2 / P3 |
| --- | --- | --- | --- | --- | --- | --- |
| 42 • có lỗi | 33/33 | 62,4% | 0,06% | 197 | 42 / 4 | 24 / 15 / 1 |
| 42 • sạch | — | 0% | 0,04% | 67 | 8 / 0 | 5 / 3 / 0 |
| 17 • có lỗi | 33/33 | 79,2% | 0,03% | 226 | 41 / 6 | 17 / 21 / 1 |
| 17 • sạch | — | 0% | 0,01% | 54 | 2 / 0 | 0 / 2 / 0 |

#### Đọc đúng thước đo

Precision tính trên WARN/FAIL ACTIVE, tỷ lệ FAIL sai chỉ tính FAIL trên điểm sạch. Mỗi đợt cần ít nhất một tín hiệu để được tính phát hiện. Thông báo là bản ghi nội bộ. Cách tính tại engine.py:1238–1281. Seed 42 sạch có 5 P1 nên tỷ lệ FAIL nhỏ không bảo đảm ca trực ít nhiễu.

#### Phiên bản và tính toàn vẹn

GitHub xác nhận c3af007f50bc1325d8e3875dcf20f8410c470398. Clone trực tiếp lỗi TLS/xác thực. Đã lấy qua GitHub connector, so khớp 120/120 blob. git status -sb trên bản chụp cục bộ sạch trước và sau. Không có checkout gốc để kiểm trạng thái máy chủ. Test chạy trên bản sao. Không sửa hay đẩy mã nguồn.


<a id="trang-4"></a>

### Từ tình huống trong Word đến máy chủ

P là số đoạn Word tính từ 1, bao gồm đoạn trống. T là thứ tự bảng và dòng trong bản Word đã nhận. Tài liệu PLAN và ZIP là mốc PoC cũ. Đối tượng chạy là nhánh GitHub, không dùng ZIP thay mã hiện tại.

| Mốc cần chứng minh | Phép kiểm và kết quả | Kết luận | Nguồn |
| --- | --- | --- | --- |
| Word §1, §8 • T14–15 | B19 dùng 126 triệu hàng. 01:30 ETA 05:20 chưa mở. 02:30 ETA 06:09 mở #1. 03:30 ETA 05:57 giữ #1. API lõi thấy nhãn từ 02:30. | Đạt mốc tính 80 phút từ 01:10. Chưa có báo cáo đích lúc 05:00 hoặc chạy lại 05:50. | [`test_doc.py:62-77`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L62-L77) · [`USE:770-780`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L770-L780) |
| Word P9–11 • T17.3 | Seed 42 phát hiện 7 kỳ thiếu Lào Cai, mã 22/25/28, lần đầu 11/11/2026 05:52 +07. Test ngày đầu chỉ loại trừ FAIL tổng. | Trễ 52 phút so với hạn 05:00 trong dữ liệu mô phỏng, chưa đạt mốc 04:35. | [`simulate.py:103-108`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/simulate.py#L103-L108) · [`test_doc.py:79-92`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L79-L92) |
| Word §8 • T16–17 | Hàm MAD đúng ví dụ. B29 dùng dãy UC-23 qua engine, z=17,77 thay vì khoảng 21. PSI B20=0,12017. B24 đúng lần chốt 1,90%. | Cùng FAIL nhưng độ rộng dải khác do DEC-21. Cần ghi phiên bản thống kê trên báo cáo. | [`dq_ew/README.md:192-206`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/README.md#L192-L206) · [`engine.py:542-571`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L542-L571) |
| H1 • máy chủ mới | DQ_LAB_MODE=0, không token, ba POST 403. Có token, daily 403, k03/k04 500. GET healthz 200, summary 200 và audit 200 không xác thực. | Process sống chưa chứng minh dữ liệu sẵn sàng. Lỗi SQLite được ghi phía máy chủ, HTTP không lộ stack. | [`web_app.py:928-944`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L928-L944) · [`scheduler.py:419-421`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L419-L421) |
| H2 • lab 42 ngày | Tạo 1.037.055 hàng cộng các bảng, 8.316 điểm, 21 gốc và 21 con. 17 GET đều 200, gồm lưới, chi tiết ô, lineage, chính sách và font. node --check qua. | Đây là dữ liệu do ETL tạo. Không có kết luận tốc độ tải UI từ thời gian HTTP đơn lẻ. | [`scheduler.py:437-476`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L437-L476) · [`web_app.py:1005-1045`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1005-L1045) |
| H3 • tải SQLite | Bảng hẹp 10 triệu dòng, 10 kỳ, chọn 1 triệu dòng, cột số. Ba lượt không index 0,579/0,530/0,590 giây. Có index kỳ 0,281/0,260/0,255 giây. | Trung vị 0,579 và 0,260 giây. Chỉ đo fetch, không phải tải đồng thời hoặc cụm 126 triệu hàng. | [`db_adapters.py:745-784`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L745-L784) · [`db_adapters.py:835-845`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L835-L845) |

#### Giới hạn quan sát

Chromium cục bộ thiếu tệp thực thi và trình duyệt đám mây từ chối kết nối localhost. Chưa quan sát console, mạng trình duyệt, ảnh desktop/laptop hay chứng nhận WCAG. Không có Docker, kubectl hoặc đường tới cụm Datamind. Không gửi dữ liệu ra dịch vụ AI hoặc kênh thật. Các nhận định bảo mật là rà soát phòng vệ trong mã và test nội bộ.


<a id="trang-5"></a>

## 4. Phát hiện chi tiết

### Nghiêm trọng    /    F01 – F05

A là lỗi kỹ thuật hoặc sai đầu ra đã quy định. B là đánh đổi thiết kế, rủi ro hoặc nợ kỹ thuật. Điểm chờ nghiệp vụ C nằm riêng ở mục 5. Trụ 1–8 theo bảng điểm. Kịch bản không mang số B/H là kết quả đọc luồng mã, trừ khi nêu test.

| Mã | Trụ | Vị trí | Điều kiện và bằng chứng | Tác động | Khắc phục đề xuất |
| --- | --- | --- | --- | --- | --- |
| F01 A | 6 | [`dag_dq_ew_k01_k02.py:19-32`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/airflow_dags/dag_dq_ew_k01_k02.py#L19-L32) · [`dag_dq_ew_k03_metadata.py:13-21`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/airflow_dags/dag_dq_ew_k03_metadata.py#L13-L21) · [`dag_dq_ew_k04_governance.py:13-21`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/airflow_dags/dag_dq_ew_k04_governance.py#L13-L21) · [`web_app.py:910-926`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L910-L926) · [`web_app.py:1178-1196`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1178-L1196) | Ba DAG chỉ gửi Content-Type. Chạy sạch với DQ_LAB_MODE=0, cả ba POST trả 403. Cấp Bearer hợp lệ vẫn 403 với daily, 500 với k03/k04 vì thiếu src_hoso_trogiup (H1). | Mẫu triển khai không thực hiện được chu kỳ đo đầu tiên. Bật lab sẽ đưa dữ liệu giả vào luồng. | Tách endpoint thu thật theo tài sản, kỳ và mã lần chạy. Dùng định danh máy cho cả ba DAG. Kiểm thử trên môi trường trống, giữ lab tắt. |
| F02 A | 1,6 | [`dag_dq_ew_k01_k02.py:36-43`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/airflow_dags/dag_dq_ew_k01_k02.py#L36-L43) · [`notifiers.py:107-128`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/notifiers.py#L107-L128) · [`ai_ops.py:800-803`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ai_ops.py#L800-L803) · [`USE:684-687`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L684-L687) | Khi có P1 bất kỳ trong danh sách, task ném RuntimeError mà không xét lineage. API trả nhãn và cho publish. Bước AI chỉ ghi chữ đã chặn rồi đánh dấu EXECUTED. | Task có thể thất bại vì bảng không liên quan. Chưa có bằng chứng báo cáo đích thực sự hiện nhãn Q-57. | Gọi tra cứu theo từng đích. Ghi nhãn vào đầu ra báo cáo, gỡ khi hết P1 liên quan. AI chỉ báo thành công sau khi đọc lại. |
| F03 A | 1,2 | [`engine.py:367-374`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L367-L374) · [`engine.py:580-585`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L580-L585) · [`engine.py:810-811`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L810-L811) · [`engine.py:1092-1107`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L1092-L1107) · [`web_app.py:1203-1207`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1203-L1207) | B2 đo null 7,3% lúc 05:52. Lúc 06:00 điểm SKIP đã mang evaluated=1. Lúc 08:00 is_final=1 vẫn chỉ có SKIP. Web replay không truyền now nên chốt ngay. | Có thể bỏ sót bất thường sau khi ổn định hoặc báo quá sớm ở luồng khác. Sai UC-20.O2. | Tách trạng thái đánh giá tĩnh và thống kê. Lên lịch chốt theo tài sản, xử lý đúng một lần phiên bản cuối. Thử hai lần replay và kỳ có sửa số liệu. |
| F04 A | 1,2 | [`engine.py:847-869`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L847-L869) · [`engine.py:879-897`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L879-L897) · [`monitors.csv:12`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L12) · [`monitors.csv:29`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L29) | B5 cùng bảng và kỳ, lỗi mã ĐVHC phát P2, sau đó thiếu kỳ nâng sự cố lên P1. Còn đúng một notification P2. Hàm bảo vệ P1 của ML không chạy ở nhánh gộp. | Đội trực có thể không nhận P1 dù dashboard đã lên P1. | Ghi sự kiện tăng ưu tiên và outbox cùng giao dịch. Chống lặp bằng mã sự cố và phiên bản ưu tiên. Thử cả gốc và con. |
| F05 B | 3,6 | [`01-deployment.yaml:19-54`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/k8s/01-deployment.yaml#L19-L54) · [`engine.py:172-175`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L172-L175) · [`web_app.py:68-76`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L68-L76) · [`pg_store.py:193-217`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/pg_store.py#L193-L217) | Deployment một replica không có volume. Engine, cấu hình, kết quả, outbox dùng tệp cục bộ. DQ_PG_DSN không chuyển runtime sang PostgreSQL. | Thay pod có thể mất lịch sử học, sự cố, cấu hình và dấu gửi. Chưa có HA dữ liệu. | DEV dùng ổ bền vững và một tiến trình ghi. Trước PROD hoàn tất store PostgreSQL, diễn tập thay pod, backup và khôi phục. |


<a id="trang-6"></a>

### Cao    /    F06 – F10

A là lỗi kỹ thuật hoặc sai đầu ra đã quy định. B là đánh đổi thiết kế, rủi ro hoặc nợ kỹ thuật. Điểm chờ nghiệp vụ C nằm riêng ở mục 5. Trụ 1–8 theo bảng điểm. Kịch bản không mang số B/H là kết quả đọc luồng mã, trừ khi nêu test.

| Mã | Trụ | Vị trí | Điều kiện và bằng chứng | Tác động | Khắc phục đề xuất |
| --- | --- | --- | --- | --- | --- |
| F06 A | 1,2 | [`engine.py:590-638`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L590-L638) · [`engine.py:676-681`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L676-L681) · [`engine.py:704-713`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L704-L713) · [`test_improvements.py:105-121`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/test_improvements.py#L105-L121) · [`USE:826-827`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L826-L827) | B1 bốn thứ Hai và một Chủ nhật đều 100, thứ Hai kế tiếp 300. MAD gộp mọi ngày, trả ACTIVE/FAIL, mở #1. Test còn yêu cầu fallback. PSI và CUSUM cũng có nhánh trộn mùa. | Vi phạm Q-56 và UC-06. Chuỗi ngắn có thể phát cảnh báo thật trước khi đủ mẫu cùng thứ. | Chỉ hiển thị dự báo dự phòng trong SHADOW. Chặn trước khi mở sự cố, thử 4 cùng thứ + nhiều khác thứ và mốc 5. |
| F07 A | 1,6 | [`scheduler.py:419-421`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L419-L421) · [`scheduler.py:602-615`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L602-L615) · [`collect_local.py:192-203`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/collect_local.py#L192-L203) · [`simulate.py:103-108`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/simulate.py#L103-L108) · [`test_doc.py:79-92`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L79-L92) | K-03 lấy ngày lớn nhất đã tồn tại, hours_since=1,2 khi ngày đó có hàng. Ngừng nạp sau một ngày bình thường không làm tăng tuổi dữ liệu. Mô phỏng tỉnh ghi 05:52, test không so SLA. | Không chứng minh phát hiện Lào Cai lúc 04:35. Mất cả kỳ có thể vẫn hiện dữ liệu mới. | So lịch kỳ kỳ vọng với thời điểm nạp thực, dùng đồng hồ +07. Chạy cả khi không có sự kiện. Thử ngừng nạp và kiểm tra nhãn trước 05:00. |
| F08 A | 1 | [`web_app.py:839-851`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L839-L851) · [`engine.py:1049-1078`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L1049-L1078) · [`test_extensions.py:335-361`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_extensions.py#L335-L361) | B21 cùng tệp, đổi đồng hồ 06:22 đến 06:23 đến 06:53. API giữ overdue/escalated ở 0/0 vì khóa cache dùng ngày và thông số tệp. Test chỉ gọi hàm lõi. | Màn hình trực bỏ qua mốc SLA cho tới khi dữ liệu đổi hoặc sang ngày. | Lập lịch quét theo hạn tiếp theo, vô hiệu cache khi đến mốc. Kiểm thử GET liên tiếp với đồng hồ giả và không ghi xen kẽ. |
| F09 A | 1,5 | [`engine.py:944-969`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L944-L969) · [`web_app.py:1151-1169`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1151-L1169) · [`app.js:1879-1889`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L1879-L1889) · [`USE:631-633`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L631-L633) | B4 đóng trực tiếp với lý do đã sửa và nguyên nhân trống vẫn thành công. API còn mặc định lý do. ack/assign chỉ kiểm tra chưa đóng, ghi sự kiện kể cả khi không cập nhật. | Nhãn thiếu căn cứ loại điểm khỏi lịch sử. Nhật ký có thể khác trạng thái. | Bắt buộc nguyên nhân và lý do tại lõi, kiểm tra rowcount. Thực thi luồng chuẩn. Ngoại lệ nhảy bước để Q-53 quyết định. |
| F10 A | 1,2 | [`engine.py:347-354`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L347-L354) · [`engine.py:580-585`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L580-L585) · [`engine.py:760-768`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L760-L768) · [`engine.py:770-788`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L770-L788) · [`USE:706-707`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L706-L707) | B13 khai báo bảo trì cho kỳ, missing_periods=1 vẫn phát FAIL/ACTIVE và mở sự cố. DAYS_LEFT lấy cả lịch sử bị loại, không xét reset. | Kỳ đã khai báo có thể báo giả hoặc làm sai dự báo sức chứa. | Tách lịch nghỉ và bảo trì. Vẫn lưu phép đo nhưng chặn thông báo theo cửa sổ, lọc điểm chung khi học và kiểm tra từng phương pháp. |


<a id="trang-7"></a>

### Cao    /    F11 – F15

A là lỗi kỹ thuật hoặc sai đầu ra đã quy định. B là đánh đổi thiết kế, rủi ro hoặc nợ kỹ thuật. Điểm chờ nghiệp vụ C nằm riêng ở mục 5. Trụ 1–8 theo bảng điểm. Kịch bản không mang số B/H là kết quả đọc luồng mã, trừ khi nêu test.

| Mã | Trụ | Vị trí | Điều kiện và bằng chứng | Tác động | Khắc phục đề xuất |
| --- | --- | --- | --- | --- | --- |
| F11 A | 3,6 | [`collect_s2.py:29-55`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/collect_s2.py#L29-L55) · [`collect_s2.py:140-150`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/collect_s2.py#L140-L150) · [`db_adapters.py:704-733`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L704-L733) | B8 mô phỏng cursor trả 200 hàng cho agg rồi timeout khi nhóm tỉnh. Hệ thống ghi lỗi nhưng commit còn rows_inserted=200. Không cần kết nối SingleStore để tái hiện. | Một phần kỳ lỗi vẫn đi vào lịch sử, trái yêu cầu bỏ kỳ Q-55.7. | Thu vào bộ đệm hoặc SAVEPOINT từng bảng, rollback toàn bộ điểm khi lỗi rồi ghi lỗi độc lập. Tách heartbeat sống khỏi kết quả thu. |
| F12 B | 4,5 | [`web_app.py:906-926`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L906-L926) · [`web_app.py:949-954`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L949-L954) · [`web_app.py:1020-1045`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1020-L1045) · [`web_app.py:1230-1235`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1230-L1235) · [`app.js:159-165`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L159-L165) | H1 khi tắt lab, GET audit trả 200 không cần danh tính. Ghi có kiểm tra token dùng chung, UI chỉ gửi Content-Type. Actor và reviewer nhận từ client. Chưa có quyền theo domain. | Người dùng UI trực tiếp không ghi được trong production. Không xác minh được ai duyệt hoặc ai được đọc. | Xác thực người và dịch vụ tại gateway, kiểm tra quyền theo tài sản cho cả đọc/ghi, lấy actor từ danh tính đã xác minh. Tách người duyệt và người thực thi. |
| F13 A | 4 | [`ai_ops.py:595-601`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ai_ops.py#L595-L601) · [`ai_ops.py:648-653`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ai_ops.py#L648-L653) · [`ai_ops.py:770-776`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ai_ops.py#L770-L776) · [`ai_ops.py:858-865`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ai_ops.py#L858-L865) · [`engine.py:94-115`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L94-L115) | Nếu SELECT kiểm chứng trả cột chi tiết, cả dry-run lẫn kế hoạch duyệt đưa rows vào output rồi lưu log. Bộ lọc thông báo theo mẫu văn bản không bảo vệ đường này. | Dữ liệu dòng có thể tồn tại ngoài nguồn dù kết nối chỉ đọc. Không có bằng chứng đã lộ PII thật. | Dùng view chỉ tổng hợp. Chỉ ghi số đếm và trạng thái, bỏ hàng mẫu khỏi log, kiểm thử dữ liệu giả nhiều định dạng. |
| F14 B | 4 | [`notifiers.py:24-38`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/notifiers.py#L24-L38) · [`ai_ops.py:322-346`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ai_ops.py#L322-L346) · [`ai_ops.py:361-376`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ai_ops.py#L361-L376) · [`web_app.py:1071-1077`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1071-L1077) · [`openmetadata_adapter.py:70-91`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/openmetadata_adapter.py#L70-L91) | Webhook đòi danh sách host ở production. LLM nhận URL từ cấu hình và OM lấy URL từ môi trường, không thấy kiểm tra đích tương đương tại điểm gửi. LLM còn nhận owner, detail và phân đoạn ngoài GV04. | Nếu cấu hình sai, ngữ cảnh nội bộ hoặc thông tin xác thực có thể tới đích ngoài phạm vi. | Dùng danh sách dịch vụ được phép, TLS, kiểm tra chuyển hướng và giới hạn mạng. Chỉ gửi trường tổng hợp có kiểu. Tắt gửi LLM tới khi kiểm chứng. |
| F15 B | 4 | [`db_adapters.py:49-55`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L49-L55) · [`db_adapters.py:160-186`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L160-L186) · [`db_adapters.py:802-807`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L802-L807) · [`config_store.py:1242-1272`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L1242-L1272) · [`sources.json:12-16`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/sources.json#L12-L16) | Khi dùng spec trực tiếp, qid chỉ bao dấu. Nguồn qua API kiểm tra nhiều tên nhưng rules.sql là văn bản được chuyển thẳng vào truy vấn. Guard của AI không áp cho collector. | Quyền thay quy tắc ảnh hưởng câu lệnh thực thi tại nguồn. Không xác nhận khai thác. | Chỉ cho quy tắc khai báo, kiểm tra toàn bộ định danh ngay tại adapter, bind giá trị, tài khoản đọc giới hạn view và chi phí. |


<a id="trang-8"></a>

### Cao    /    F16 – F20

A là lỗi kỹ thuật hoặc sai đầu ra đã quy định. B là đánh đổi thiết kế, rủi ro hoặc nợ kỹ thuật. Điểm chờ nghiệp vụ C nằm riêng ở mục 5. Trụ 1–8 theo bảng điểm. Kịch bản không mang số B/H là kết quả đọc luồng mã, trừ khi nêu test.

| Mã | Trụ | Vị trí | Điều kiện và bằng chứng | Tác động | Khắc phục đề xuất |
| --- | --- | --- | --- | --- | --- |
| F16 A | 1,3 | [`engine.py:189-212`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L189-L212) · [`config_store.py:743-778`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L743-L778) · [`web_app.py:1079-1088`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1079-L1088) · [`USE:205-207`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L205-L207) | Tạo đề xuất khi chưa xác nhận. Hàm gợi ý có thể ghi monitor, engine lọc theo Tier ngay, không kiểm tra xác nhận. Đổi Tier chỉ lọc lại CSV có sẵn. | Monitor có thể hoạt động trước phê duyệt hoặc thiếu bộ kiểm tra của Tier mới. | Tách Tier đề xuất và hiệu lực. Sau xác nhận sinh chênh lệch monitor theo phiên bản, nạp bù một lần rồi SHADOW. |
| F17 A | 1,3 | [`engine.py:247-278`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L247-L278) · [`config_store.py:715-742`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L715-L742) · [`config_store.py:821-850`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L821-L850) | B9 đặt quan hệ vòng raw và stg trong bộ nhớ gây RecursionError ở engine. UI có visiting. Khi thêm cạnh, cờ đánh giá lại chỉ lan đến bảng sửa và cha thay đổi trực tiếp dù điểm đếm bắc cầu. | Lỗi khởi tạo hoặc Tier hiển thị và Tier chạy không thống nhất. Tổ tiên xa bị bỏ qua. | Kiểm tra đồ thị và từ chối chu trình trước khi lưu. Dùng một bộ tính có ghi nhớ, đánh dấu cả tổ tiên chịu tác động. |
| F18 A | 1,6 | [`scheduler.py:153-176`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L153-L176) · [`scheduler.py:207-221`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L207-L221) · [`scheduler.py:298-304`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L298-L304) · [`scheduler.py:351-385`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L351-L385) · [`register_windows_tasks.ps1:22-37`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/register_windows_tasks.ps1#L22-L37) | B6 không cấu hình kênh ngoài vẫn SENT qua local_outbox. Mọi P3 lọt truy vấn ngày kể cả kênh tuần. Tier 4 chỉ ghi tệp tuần. Không thấy lịch digest trong ba DAG hay tác vụ Windows. | Trạng thái nội bộ dễ bị hiểu là đã tới người trực. Có thể gửi sai kỳ hoặc trùng báo cáo. | Tách QUEUED, LOCAL_ONLY, DELIVERED. Lập lịch digest rõ ràng, ưu tiên route đã giải quyết, thử lại theo đích và xác nhận nhận tin. |
| F19 A | 2 | [`engine.py:872-880`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L872-L880) · [`engine.py:1154-1179`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L1154-L1179) · [`ml_layer.py:100-125`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/ml_layer.py#L100-L125) · [`ml_layer.py:137-141`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/ml_layer.py#L137-L141) | Brier đo trên tập vừa huấn luyện. Tỷ lệ báo giả chứa nhãn chính mẫu đó, còn khi chạy truyền hằng 0,1. P1 được bảo vệ khỏi hạ cấp trực tiếp. | Ước lượng lợi ích quá lạc quan, có thể đẩy nhầm P2 vào bản tin. | Tính đặc trưng chỉ từ quá khứ, dùng chung bộ biến, đánh giá cuốn chiếu ngoài mẫu và theo dõi P2 bị hạ nhầm. |
| F20 A | 2 | [`engine.py:1092-1107`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L1092-L1107) · [`engine.py:1202-1235`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L1202-L1235) · [`ml_layer.py:264-290`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/ml_layer.py#L264-L290) | Nạp nhiều batch rồi replay. ML-ETA học trước vòng đánh giá, lấy điểm cuối mỗi batch làm giờ xong và tổng cuối làm đặc trưng. MAE đo lại trên các batch đó. | Dùng thông tin tương lai trong replay và có thể coi batch đang dở là đã xong. | Chỉ học batch đóng trước thời điểm dự báo. Tách theo batch và thời gian. So MAE và số lần bỏ lỡ SLA trên kỳ chưa dùng để học. |


<a id="trang-9"></a>

### Cao    /    F21 – F25

A là lỗi kỹ thuật hoặc sai đầu ra đã quy định. B là đánh đổi thiết kế, rủi ro hoặc nợ kỹ thuật. Điểm chờ nghiệp vụ C nằm riêng ở mục 5. Trụ 1–8 theo bảng điểm. Kịch bản không mang số B/H là kết quả đọc luồng mã, trừ khi nêu test.

| Mã | Trụ | Vị trí | Điều kiện và bằng chứng | Tác động | Khắc phục đề xuất |
| --- | --- | --- | --- | --- | --- |
| F21 A | 2,7 | [`engine.py:1257-1279`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L1257-L1279) · [`simulate.py:103-108`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/simulate.py#L103-L108) · [`test_doc.py:62-92`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L62-L92) · [`USE:778-787`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L778-L787) | TTD lấy từ điểm injected đầu tiên đến WARN/FAIL đầu tiên. B19 lúc 01:30 mới theo dõi, 02:30 mới mở. Hai thời điểm thu không thay thế lúc sự cố bắt đầu và lúc người trực được báo. | TTD có thể bằng 0 dù báo sau hạn. Chưa đo đúng lợi ích trung tâm của Word. | Lưu riêng mốc lỗi, đo, mở sự cố, giao tin, gắn nhãn và publish. Báo tỷ lệ phát hiện trước hạn và phân vị độ trễ. |
| F22 A | 2 | [`detect.py:76-97`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/detect.py#L76-L97) · [`engine.py:729-757`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L729-L757) · [`engine.py:760-768`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L760-L768) | B10 expected_total=0 làm ETA chia cho 0. B7 ba ngày đều 101 trên hạn 100 cho days_left vô cực vì không tăng. Khi chưa chốt, DAYS_LEFT cũng không qua chặn settle. | Một điểm làm dừng replay hoặc báo PASS khi đã đầy. | Kiểm tra khối lượng hữu hạn dương, trả trạng thái thiếu dữ liệu. Kiểm tra đã chạm hạn trước hồi quy. Thử tốc độ 0 và chuỗi phẳng. |
| F23 A | 1,3 | [`config_store.py:304-321`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L304-L321) · [`config_store.py:666-678`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L666-L678) · [`engine.py:825-828`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L825-L828) · [`scheduler.py:244-246`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L244-L246) | B17 validator chấp nhận ma trận chỉ có hàng Cao và lịch rỗng. Khi gặp mức khác engine tra thiếu khóa hoặc digest dừng sau khi chính sách đã commit. | Một chỉnh sửa hợp lệ theo API có thể làm hỏng chu kỳ tiếp theo. | Bắt buộc đủ hàng, khóa và kiểu dữ liệu. Kiểm tra quan hệ chéo, chạy thử cấu hình trước khi công bố. |
| F24 B | 3,6 | [`scheduler.py:25`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L25) · [`web_app.py:57-64`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L57-L64) · [`config_store.py:389-395`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L389-L395) · [`config_store.py:544-562`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L544-L562) · [`config_store.py:675-677`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L675-L677) | Hai tiến trình web và CLI có RLock riêng. Store commit rồi ghi từng JSON/CSV. Nếu tiến trình khác đọc giữa chừng hoặc mất điện, các bản có thể lệch. | Có thể đọc cấu hình nửa cũ nửa mới hoặc điều phối trùng. Chưa tái hiện tranh chấp liên tiến trình. | Một writer cho lab, khóa phân tán theo nguồn và kỳ khi mở rộng. Xuất thư mục phiên bản, đổi con trỏ nguyên tử sau xác thực. |
| F25 A | 2,3 | [`db_adapters.py:166-172`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L166-L172) · [`db_adapters.py:752-764`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L752-L764) · [`db_adapters.py:781-784`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L781-L784) · [`collect_s2.py:35-48`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/collect_s2.py#L35-L48) | B12 metadata_only không có agg nhưng collector vẫn gọi. B11 SQLite tính biểu thức sum/p95, chỉ xuất mean và max. Hàm cơ sở còn dùng MAX cho percentile. | Mất đầu vào LW-08 hoặc dừng thu metadata. Không thể giả định ngang nhau giữa dialect. | Tách nhánh metadata. Công bố năng lực và trả trạng thái không hỗ trợ thay cho số thay thế. Đối chiếu dữ liệu vàng từng dialect. |


<a id="trang-10"></a>

### Trung bình    /    F26 – F31

A là lỗi kỹ thuật hoặc sai đầu ra đã quy định. B là đánh đổi thiết kế, rủi ro hoặc nợ kỹ thuật. Điểm chờ nghiệp vụ C nằm riêng ở mục 5. Trụ 1–8 theo bảng điểm. Kịch bản không mang số B/H là kết quả đọc luồng mã, trừ khi nêu test.

| Mã | Trụ | Vị trí | Điều kiện và bằng chứng | Tác động | Khắc phục đề xuất |
| --- | --- | --- | --- | --- | --- |
| F26 B | 1 | [`engine.py:832-862`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L832-L862) · [`test_doc.py:87-89`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L87-L89) · [`USE:602-610`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L602-L610) | B3 năm ngày liên tiếp cho mã sự cố 1,1,1,2,2. Mã dùng ngày từ điểm đầu, Word §8 dùng hai kỳ từ điểm gần nhất. Test T3 theo mốc đầu. | Đợt kéo dài bị tách. Chuỗi giờ bị áp cùng cửa sổ ngày. | Chốt xung đột với FIX-01. Mô hình hóa khoảng cách giữa kỳ và trần tuổi sự cố thành hai chính sách độc lập. |
| F27 B | 2 | [`detect.py:18-32`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/detect.py#L18-L32) · [`detect.py:48-62`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/detect.py#L48-L62) · [`engine.py:624-638`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L624-L638) · [`engine.py:688-700`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L688-L700) | B7 phân phối thay hoàn toàn nhóm A bằng B nhưng gộp thành một nhóm Khác nên PSI=0. B16 dãy 12 số 0 sang 1 cho z vô cực. CUSUM ước lượng sigma trên nửa đầu phần dư. | Có thể bỏ sót thay đổi tập nhóm hoặc báo quá nhạy. Đây là giới hạn phương pháp, kể cả khi phép gộp đúng mô tả. | Theo dõi tỷ trọng nhóm mới/mất, xác định sàn theo độ phân giải, kiểm định lựa chọn sigma với chuỗi ổn định và trôi. |
| F28 B | 2 | [`engine.py:641-648`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L641-L648) · [`engine.py:1131-1146`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L1131-L1146) · [`engine.py:1185-1196`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L1185-L1196) · [`ml_layer.py:152-166`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/ml_layer.py#L152-L166) | HW và STL bỏ ngày bị loại rồi dùng vị trí mảng làm mùa. Đa biến lấy mọi score khác null, kể cả giá trị RULE, không lọc điểm đã loại ở kho metric. | Có thể lệch pha sau Tết hoặc trộn đại lượng không cùng nghĩa trong véc-tơ z. | Giữ trục ngày và mặt nạ thiếu. Chỉ dùng phần dư chuẩn hóa có dấu, lọc nhãn lỗi, đo trên kỳ giữ lại. |
| F29 B | 3,6 | [`engine.py:367-374`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L367-L374) · [`engine.py:495-499`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L495-L499) · [`engine.py:1101`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L1101) · [`db_adapters.py:215-216`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L215-L216) · [`db_adapters.py:838-839`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L838-L839) | Mỗi replay xếp hạng toàn bảng điểm và tải hàng chờ vào RAM. Mỗi lần lấy lịch sử đọc hết rồi mới cắt. SQLite còn COUNT toàn bảng nguồn. | Chi phí tăng theo lịch sử và số chuỗi. Chưa có số đo cụm thật. | Chốt theo khóa thay đổi, giới hạn truy vấn lịch sử, phân trang, đo kế hoạch chạy và chi phí từng nguồn. |
| F30 B | 4 | [`config_store.py:643-655`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L643-L655) · [`config_store.py:1004-1029`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L1004-L1029) · [`config_store.py:1219-1230`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L1219-L1230) · [`scheduler.py:145-151`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L145-L151) · [`scheduler.py:198-204`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L198-L204) | Có chặn khóa bí mật và loại api_key. Tuy nhiên target webhook được lưu vào trạng thái và lỗi. Nếu URL chứa thông tin nhạy cảm, lọc theo tên khóa không xử lý giá trị ấy. | Nguy cơ lưu bí mật trong cấu hình, audit hoặc nhật ký. Không thấy bằng chứng sử dụng bí mật thật. | Chỉ lưu ID kênh, phân giải URL ở runtime. Che đích và thông báo lỗi, kiểm tra bản xuất và backup bằng dữ liệu mẫu. |
| F31 A | 3,7 | [`test_doc.py:38-46`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L38-L46) · [`test_doc.py:62-76`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L62-L76) · [`test_extensions.py:198-217`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_extensions.py#L198-L217) · [`web_app.py:76`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L76) | Python 3.13 ghi 23 ResourceWarning SQLite. Có Engine trong test không đóng tường minh, STORE sống cùng tiến trình. Vị trí GC không xác định nơi tạo từng kết nối. | Dễ làm nhiễu kiểm thử và giữ tài nguyên tới khi GC. Chưa chứng minh rò rỉ máy chủ dài hạn. | Dùng addCleanup, closing và đóng STORE khi dừng. Chạy lại với tracemalloc và đo descriptor qua nhiều chu kỳ. |


<a id="trang-11"></a>

### Trung bình    /    F32 – F36

A là lỗi kỹ thuật hoặc sai đầu ra đã quy định. B là đánh đổi thiết kế, rủi ro hoặc nợ kỹ thuật. Điểm chờ nghiệp vụ C nằm riêng ở mục 5. Trụ 1–8 theo bảng điểm. Kịch bản không mang số B/H là kết quả đọc luồng mã, trừ khi nêu test.

| Mã | Trụ | Vị trí | Điều kiện và bằng chứng | Tác động | Khắc phục đề xuất |
| --- | --- | --- | --- | --- | --- |
| F32 B | 7 | [`ci.yml:11-35`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/.github/workflows/ci.yml#L11-L35) · [`test_datamind.py:237-249`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/test_datamind.py#L237-L249) · [`test_datamind.py:412-420`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/test_datamind.py#L412-L420) · [`test_extensions.py:273-294`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_extensions.py#L273-L294) | CI đủ ba nhóm nhưng chỉ chạy unittest. Kiểm tra DAG bằng cú pháp, K8s đếm tệp, PostgreSQL đối chiếu DDL. Test settle chỉ xét lần đầu. | CI xanh bỏ lọt lỗi chạy production và lỗi sau thời điểm chốt. | Thêm test hợp đồng Airflow với API lab tắt, migration PostgreSQL thật, render manifest, lint, kiểm tra bảo mật và test trình duyệt. |
| F33 A | 5 | [`web_app.py:518-527`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L518-L527) · [`app.js:777-812`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L777-L812) · [`app.js:1447-1452`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L1447-L1452) · [`app.js:1490-1510`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L1490-L1510) | Series không trả opened_at. Màn sự cố có Quá hạn, không thấy mốc chuyển cấp trong app.js. Người trực phải đối chiếu thời gian giữa hai màn. | Thiếu dấu mở sự cố theo UC-50.O3 và khó biết đã chuyển cấp hay chưa. | Hiện vạch mở, hạn tiếp nhận, hạn xử lý, trạng thái chuyển cấp và xác nhận giao tin trên cùng ngăn chi tiết. |
| F34 A | 5,8 | [`ui_template.html:16-19`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ui_template.html#L16-L19) · [`app.css:259-263`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.css#L259-L263) · [`app.js:1283`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L1283) · [`app.js:1540`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L1540) · [`test_flow.py:793-811`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/test_flow.py#L793-L811) | B23 chữ trắng trên nền PASS sáng chỉ 3,30:1. Test bỏ cặp này. Một số th động thiếu scope theo DS-62. Ô ký hiệu đồ họa có thể dùng tiêu chí 3:1. | Không đủ chứng cứ đạt toàn bộ AA. Chữ nhỏ dùng cặp màu này dưới DS-60. | Kiểm tra từng vai trò chữ/ký hiệu, bổ sung scope và kiểm thử bàn phím, axe, ảnh 1280/1440 cho hai chủ đề. |
| F35 B | 3 | [`engine.py:263-278`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L263-L278) · [`config_store.py:715-751`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L715-L751) · [`domains.py:22`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/domains.py#L22) · [`scheduler.py:664`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L664) · [`app.js:1712-1760`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L1712-L1760) | Logic Tier lặp ở hai nơi. domains nhập scheduler và scheduler nhập muộn domains. Ba tệp Python trên 1.300 dòng, app.js 2.348 dòng. | Sửa một nhánh dễ lệch nhánh khác. Import muộn hiện chạy được. | Tách tính Tier thuần, dịch vụ sự cố và gửi tin. Di chuyển điều phối demo khỏi scheduler chính, giữ test hợp đồng. |
| F36 A | 8 | [`README.md:19-31`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/README.md#L19-L31) · [`dq_ew/README.md:183-219`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/README.md#L183-L219) · [`datamind_deploy/README.md:6-15`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/README.md#L6-L15) · [`USE:901-944`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L901-L944) · [`POL:20-25`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/KE_HOACH_AP_DUNG_CHINH_SACH_VAN_HANH.md#L20-L25) | README gốc còn 21 test, README lõi ghi thiếu cả UI/ML và lệnh giao việc. Tài liệu deploy nói hai replica và chặn P1. Phụ lục ghi UC-41 đạt. Số seed 42 khác bản chạy. | Kỹ sư mới có thể chọn hướng triển khai sai và nghiệm thu quá mức. | Cập nhật runbook theo SHA, sinh bảng test và baseline tự động. Gắn kết quả theo từng đầu ra UC và ghi rõ môi trường. |


<a id="trang-12"></a>

### Thấp    /    F37 – F38

A là lỗi kỹ thuật hoặc sai đầu ra đã quy định. B là đánh đổi thiết kế, rủi ro hoặc nợ kỹ thuật. Điểm chờ nghiệp vụ C nằm riêng ở mục 5. Trụ 1–8 theo bảng điểm. Kịch bản không mang số B/H là kết quả đọc luồng mã, trừ khi nêu test.

| Mã | Trụ | Vị trí | Điều kiện và bằng chứng | Tác động | Khắc phục đề xuất |
| --- | --- | --- | --- | --- | --- |
| F37 B | 4,5 | [`dashboard.py:116-120`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/dashboard.py#L116-L120) · [`dashboard.py:249-258`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/dashboard.py#L249-L258) · [`app.js:37-41`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L37-L41) · [`app.js:1712-1720`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L1712-L1720) | Trang HTML báo cáo tĩnh vẫn có onclick và ghép dữ liệu trực tiếp trong mẫu HTML. Giao diện chính đã chuyển sang delegation. | Hai giao diện không cùng quy ước R-08/09. Chưa kiểm chứng khai thác. | Dùng chung hàm dựng DOM an toàn cho báo cáo, chuyển sự kiện sang listener, kiểm thử chuỗi có dấu đặc biệt. |
| F38 B | 2,8 | [`detect.py:1`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/detect.py#L1) · [`detect.py:117`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/detect.py#L117) · [`detect.py:176`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/detect.py#L176) · [`engine.py:149-168`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L149-L168) · [`engine.py:629`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L629) | Mô tả detect còn 7 phương pháp. Chấm downstream trích số từ câu tiếng Việt và có mốc dự phòng trong mã. Hệ số sàn 0,145 và 0,015 đặt trực tiếp. | Đổi lời hướng dẫn có thể đổi điểm. Khó kiểm toán tham số mô hình. | Tách biên số có kiểu khỏi mô tả. Ghi DEC, Q và miền hợp lệ cho tham số hiệu chỉnh. Sửa mô tả thành 9. |

#### Vì sao không thể dùng Phụ lục A làm biên bản nghiệm thu

Phụ lục A, dòng 901–955, có nhiều ô trống dù đã có mã. Ngược lại, dòng 901 ghi UC-01 đạt khi trạng thái đề xuất chưa chặn hoạt động. Dòng 941 ghi UC-41 đạt nhưng B4 đóng thiếu nguyên nhân. Dòng 944 ghi UC-43 đạt riêng ở API. POL dòng 25 nêu thực thi đầy đủ, nhưng đầu ra qua DAG và báo cáo tuần chưa trọn.

#### Đối chiếu các mốc tài liệu

AGENTS.md:42–98 quy định R-01 đến R-30. CLAUDE.md:1–3 dẫn tới AGENTS khi mở PR. REVIEW_UI_VA_CODE.md:122–127 phản ánh bản trước, một số vấn đề đã sửa như SQL chỉ đọc và khóa API. PLAN dòng 3–21 và ZIP chỉ mô tả bộ PoC ban đầu. Không dùng các nhận xét cũ làm bằng chứng lỗi của SHA hiện tại.

#### Lịch sử nhánh đã đối chiếu

Theo chuỗi cha thứ nhất trên GitHub, 7aa1c92 thêm Explore, 5ef6ec4 đổi mô hình chuỗi ngắn và Olist, 719d84c hợp nhánh, 899bb1c sửa UI, 59ab1fd hợp tài liệu và c3af007 thêm POL-01 đến POL-10. Repo có 21 tệp lõi, 47 tệp lab, 16 tệp triển khai, 30 tệp docs và 6 tệp khác.


<a id="trang-13"></a>

## 5. Ma trận chức năng, quyết định và bằng chứng

### UC-01 đến UC-14    /    Tier, monitor và kích hoạt

Đủ mã = có đường xử lý các đầu ra nêu trong ca, trong phạm vi PoC. Một phần = có mã nhưng thiếu đầu ra, xung đột hoặc thiếu kết nối. Trống = chưa thấy triển khai hành vi cốt lõi. Chọn mã UC để mở đặc tả, chọn tên tệp để xem bằng chứng.

| Đặc tả | Use case | Kết quả | Mã đối chiếu | Phạm vi đạt và phần thiếu |
| --- | --- | --- | --- | --- |
| [`USE:196`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L196) | UC-01   Tính điểm và xếp Tier | Một phần | [`engine.py:263-278`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L263-L278) · [`web_app.py:1079-1088`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1079-L1088) | Tính ngưỡng và đếm bắc cầu đúng mẫu 0/2/3/6. Thiếu trạng thái đề xuất trước khi sinh. F16. |
| [`USE:209`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L209) | UC-02   Quy tắc bắt buộc khi xếp Tier | Đủ mã | [`engine.py:267-277`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L267-L277) · [`config_store.py:723-746`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L723-L746) | Cờ regulator/core, cha trực tiếp của T1, lý do hiện đủ ở đồ thị hợp lệ. Override được ưu tiên. |
| [`USE:222`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L222) | UC-03   Chủ sở hữu xác nhận Tier | Một phần | [`config_store.py:792-808`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L792-L808) · [`config_store.py:862-879`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L862-L879) | Có xác nhận và lưu vết, từ chối thiếu lý do. Chưa chặn sinh sớm, chưa xác minh owner. F12, F16. |
| [`USE:236`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L236) | UC-04   Sinh bộ monitor theo Tier | Một phần | [`catalog.py:124-176`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/catalog.py#L124-L176) · [`web_app.py:1079-1087`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1079-L1087) | Có gợi ý. UI chỉ truyền khóa mẫu, thiếu hạn và cột phân đoạn. Chưa áp lịch tuần cho quy tắc T3. |
| [`USE:261`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L261) | UC-05   Sinh lại monitor khi Tier thay đổi | Một phần | [`engine.py:200-212`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L200-L212) · [`config_store.py:862-879`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L862-L879) | Lọc theo tiers khi khởi tạo. Xác nhận lại không tự tạo phần còn thiếu hoặc khởi động K-06. |
| [`USE:271`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L271) | UC-06   Monitor chuyển từ SHADOW sang Hoạt động | Một phần | [`engine.py:582-624`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L582-L624) · [`test_doc.py:152-157`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L152-L157) | Ba điểm bị chặn. B1 bốn cùng thứ cộng một khác thứ đã mở thật. F06. |
| [`USE:283`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L283) | UC-07   Tự chuyển về SHADOW khi sai số dự báo cao kéo dài | Một phần | [`engine.py:973-984`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L973-L984) · [`defaults.json:29`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/defaults.json#L29) | Có ép SHADOW theo nhãn sai 3/8. Chưa đo sai số dự báo kéo dài và ghi lý do chuyển như UC. |
| [`USE:292`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L292) | UC-08   Học lại từ đầu khi schema thay đổi | Một phần | [`engine.py:783-788`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L783-L788) · [`test_doc.py:159-173`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L159-L173) | Có reset cột đổi/xóa. Sau reset vẫn có thể hoạt động sớm do F06. Phụ thuộc cờ reset_columns. |
| [`USE:303`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L303) | UC-09   Kích hoạt khi batch hoặc partition hoàn tất (K-01) | Một phần | [`collect_s2.py:25-60`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/collect_s2.py#L25-L60) · [`scheduler.py:554-568`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L554-L568) | Có truy vấn theo kỳ. Chưa thấy nhận sự kiện partition và bảo đảm đủ MET-01/04/10–18 từ nguồn thật. |
| [`USE:310`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L310) | UC-10   Kích hoạt theo lịch khi dữ liệu không về | Một phần | [`scheduler.py:602-615`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L602-L615) · [`collect_local.py:189-203`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/collect_local.py#L189-L203) | Có chạy lịch nhưng lấy ngày đã nạp, tuổi dữ liệu không tăng theo giờ. F07. |
| [`USE:318`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L318) | UC-11   Phát hiện thay đổi DDL qua sự kiện và qua snapshot bù (K-02, K-03) | Một phần | [`collect_local.py:24-34`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/collect_local.py#L24-L34) · [`collect_local.py:189-216`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/collect_local.py#L189-L216) | Có snapshot khi thu. Chưa thấy hook DDL và snapshot MET-09 bù trong K-03. |
| [`USE:327`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L327) | UC-12   Yêu cầu tính lại đi qua hàng đợi và được gộp | Một phần | [`catalog.py:85-96`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/catalog.py#L85-L96) · [`test_extensions.py:218-240`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_extensions.py#L218-L240) | Queue gộp lý do theo bảng trong RAM. Chưa có worker lấy ra và thực sự tính lại một lần. |
| [`USE:334`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L334) | UC-13   Gộp monitor thành một truy vấn chạy tại nguồn | Một phần | [`db_adapters.py:74-101`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L74-L101) · [`db_adapters.py:835-839`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L835-L839) | Gộp nhiều thống kê ở nguồn. Còn COUNT toàn bảng, nhóm riêng và SQL quy tắc riêng. F29. |
| [`USE:344`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L344) | UC-14   Chờ khi kỳ chưa đủ dữ liệu | Trống | [`collect_s2.py:34-44`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/collect_s2.py#L34-L44) · [`db_adapters.py:762-774`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L762-L774) | Chưa thấy điều kiện hoãn thu trước khi ghi kỳ chưa đủ. Cơ chế settle nằm sau thu. F03. |


<a id="trang-14"></a>

### UC-15 đến UC-28    /    Điểm học và cảnh báo sớm

Đủ mã = có đường xử lý các đầu ra nêu trong ca, trong phạm vi PoC. Một phần = có mã nhưng thiếu đầu ra, xung đột hoặc thiếu kết nối. Trống = chưa thấy triển khai hành vi cốt lõi. Chọn mã UC để mở đặc tả, chọn tên tệp để xem bằng chứng.

| Đặc tả | Use case | Kết quả | Mã đối chiếu | Phạm vi đạt và phần thiếu |
| --- | --- | --- | --- | --- |
| [`USE:349`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L349) | UC-15   Nhận metric do job bên ngoài đẩy vào (K-05) | Đủ mã | [`run.py:71-81`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/run.py#L71-L81) · [`engine.py:347-359`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L347-L359) | CLI push lưu JSONL rồi replay ghép monitor. K-05 lab riêng chỉ thu MET-28. Đạt luồng hai lệnh. |
| [`USE:356`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L356) | UC-16   Nạp bù lịch sử khi tạo monitor (K-06) | Trống | [`web_app.py:1079-1088`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1079-L1088) · [`scheduler.py:424-455`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L424-L455) | Chưa có K-06 theo cột thời gian khi tạo monitor. Backfill lab sinh kho mẫu, không phải K-06. |
| [`USE:364`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L364) | UC-17   Giới hạn tài nguyên khi quét | Một phần | [`db_adapters.py:654-735`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L654-L735) · [`collect_s2.py:111-150`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/collect_s2.py#L111-L150) | Đã có giới hạn trong đợt và bỏ T4 khi báo thiếu tài nguyên. Timeout S2 còn dữ liệu dở. F11. |
| [`USE:376`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L376) | UC-18   Lưu điểm đo theo khóa; chỉ lần đo chốt được học | Đủ mã | [`engine.py:347-374`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L347-L374) · [`engine.py:495-499`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L495-L499) | B24 hai lần 02:30/05:52, chỉ lần sau chốt. Lưu 2.394.000/126.000.000 = 1,9%. Khóa vật lý theo chuỗi. |
| [`USE:388`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L388) | UC-19   Áp cờ loại trừ và mốc đặt lại baseline | Một phần | [`engine.py:509-522`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L509-L522) · [`engine.py:762-766`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L762-L766) | Dải MAD lọc loại trừ và reset. Delta vẫn tham chiếu điểm trước bị loại. DAYS_LEFT không lọc. |
| [`USE:394`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L394) | UC-20   Kỳ chưa đóng chỉ đánh giá bằng quy tắc tĩnh | Một phần | [`test_extensions.py:273-294`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_extensions.py#L273-L294) · [`engine.py:1092-1107`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L1092-L1107) | Chặn lần đầu khi truyền now, sau chốt không đánh giá lại B2. F03. |
| [`USE:405`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L405) | UC-21   Các quy tắc không cần lịch sử | Một phần | [`rules_validator.py:99-179`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/rules_validator.py#L99-L179) · [`monitors.csv:12-35`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L12-L35) | Có rule, trạng thái và kiểm tra giá trị. Chưa thấy đường nêu chính xác mã tỉnh thiếu cho O5. |
| [`USE:427`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L427) | UC-22   LW-01: Khối lượng của kỳ tăng hoặc giảm bất thường | Một phần | [`engine.py:524-528`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L524-L528) · [`engine.py:729-734`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L729-L734) | Cắt 12 điểm và lấy trung vị cho ETA khi thiếu expected_total. F06 và giới hạn nguồn metadata T3. |
| [`USE:435`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L435) | UC-23   LW-06: Tỷ lệ null tăng đột ngột (theo Ví dụ 2 của Báo cáo) | Một phần | [`detect.py:18-32`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/detect.py#L18-L32) · [`test_doc.py:48-60`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L48-L60) | Hàm thuần tái hiện Word. Engine mặc định B29 cho 0,992–3,068% và z=17,77 do pooled. Vẫn FAIL. |
| [`USE:448`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L448) | UC-24   Trường hợp MAD bằng 0 | Đủ mã | [`detect.py:10-15`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/detect.py#L10-L15) · [`engine.py:628-633`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L628-L633) | Mẫu mô tả có phần tử khác trung vị. B27 [1,1,1,1,2] cho sigma 0,25066. Chuỗi hằng riêng F27. |
| [`USE:455`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L455) | UC-25   Metric tỷ lệ có mẫu số nhỏ | Một phần | [`engine.py:584-585`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L584-L585) · [`collect_s2.py:39-43`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/collect_s2.py#L39-L43) | B25 mẫu 10 bị SKIP. Collector chia tổng, push nhận value sẵn. Điểm mẫu nhỏ chưa bị loại khỏi lịch sử. |
| [`USE:462`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L462) | UC-26   LW-02: Thiếu dữ liệu của một phân đoạn (theo Tình huống 2) | Một phần | [`engine.py:361-365`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L361-L365) · [`simulate.py:103-108`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/simulate.py#L103-L108) | Ghi 0 cả khi thiếu nhóm, 7 FAIL Lào Cai. Chưa đạt giờ, giới hạn một chiều T2 chưa cưỡng chế. |
| [`USE:475`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L475) | UC-27   LW-03: Dữ liệu về trễ hoặc không về | Một phần | [`monitors.csv:7-12`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L7-L12) · [`collect_local.py:192-203`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/collect_local.py#L192-L203) | Có RULE và MAD nhưng ngưỡng mẫu 6 giờ, tuổi dữ liệu giả định. Chưa bám hạn riêng mỗi bảng. |
| [`USE:485`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L485) | UC-28   LW-04: Batch có nguy cơ xong sau hạn (theo Ví dụ 1) | Một phần | [`engine.py:723-758`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L723-L758) · [`test_doc.py:62-77`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L62-L77) | B19 đúng diễn biến mở lần hai, có EWMA. Chưa giao tới người dùng báo cáo hoặc ghi nhãn đích. |


<a id="trang-15"></a>

### UC-29 đến UC-42    /    Phương pháp và vòng đời sự cố

Đủ mã = có đường xử lý các đầu ra nêu trong ca, trong phạm vi PoC. Một phần = có mã nhưng thiếu đầu ra, xung đột hoặc thiếu kết nối. Trống = chưa thấy triển khai hành vi cốt lõi. Chọn mã UC để mở đặc tả, chọn tên tệp để xem bằng chứng.

| Đặc tả | Use case | Kết quả | Mã đối chiếu | Phạm vi đạt và phần thiếu |
| --- | --- | --- | --- | --- |
| [`USE:516`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L516) | UC-29   LW-05: Batch chạy chậm dần | Một phần | [`monitors.csv:38-39`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L38-L39) · [`engine.py:641-662`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L641-L662) | Có runtime MAD/CUSUM. Chưa tự chọn theo số quan hệ và xu hướng hoặc đủ chuỗi giờ xong. |
| [`USE:523`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L523) | UC-30   LW-07: Tỷ lệ null tăng dần qua nhiều tuần | Một phần | [`engine.py:662-700`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L662-L700) · [`monitors.csv:18-20`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L18-L20) | Có clip và tích lũy. Sigma dùng nửa đầu phần dư và mức sàn, có trộn thứ. Khác O1/O2. |
| [`USE:533`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L533) | UC-31   LW-08: Tổng giá trị cột nghiệp vụ lệch | Một phần | [`monitors.csv:27-35`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L27-L35) · [`db_adapters.py:781-784`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L781-L784) | Có monitor tổng và đối soát riêng. Adapter SQLite chung thiếu điểm sum. F25. |
| [`USE:539`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L539) | UC-32   LW-09: Cơ cấu phân phối thay đổi | Một phần | [`detect.py:48-62`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/detect.py#L48-L62) · [`engine.py:702-721`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L702-L721) | B20 PSI=0,12017. Có cấu hình và gộp nhóm. Thiếu bốn cùng thứ có thể lấy bốn ngày bất kỳ. |
| [`USE:550`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L550) | UC-33   LW-10: Tỷ lệ hàng vào / ra của bước biến đổi | Một phần | [`monitors.csv:36-37`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L36-L37) · [`engine.py:770-773`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L770-L773) | Có RULE vượt 1 và MAD cho filter mẫu. Chưa sinh theo mọi bước, khóa và bậc như O3. |
| [`USE:560`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L560) | UC-34   LW-11: Dung lượng lưu trữ sắp đầy | Một phần | [`detect.py:84-97`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/detect.py#L84-L97) · [`engine.py:760-768`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L760-L768) | Có hồi quy 7/30 lấy min và nâng mức. Thiếu bảo vệ vượt trần, điểm loại trừ và kỳ mở. |
| [`USE:568`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L568) | UC-35   Thay phương pháp dự báo không đổi cách cảnh báo | Đủ mã | [`engine.py:624-658`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L624-L658) · [`test_extensions.py:31-67`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_extensions.py#L31-L67) | Ba phương pháp nêu trong UC cùng giao diện dải và k theo Tier. STL là biến thể. Word còn nêu Prophet. |
| [`USE:577`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L577) | UC-36   Chỉ mở sự cố khi bất thường kéo dài | Đủ mã | [`engine.py:815-824`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L815-L824) · [`test_doc.py:62-77`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L62-L77) | B26 N=3, dãy lỗi/đạt/lỗi/lỗi/lỗi mở duy nhất ở lần cuối. ETA N=2 cũng qua. |
| [`USE:587`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L587) | UC-37   Gom cảnh báo cùng bảng, cùng kỳ, cùng nguồn gốc | Đủ mã | [`engine.py:838-852`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L838-L852) · [`web_app.py:857-861`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L857-L861) | B28 ba monitor cùng bảng, cùng kỳ vào một gốc. Số cảnh báo tính riêng. Nâng cấp gửi tin còn F04. |
| [`USE:594`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L594) | UC-38   Sự cố con theo lineage | Một phần | [`engine.py:854-868`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L854-L868) · [`test_doc.py:123-132`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L123-L132) | T7 gốc đến trước gom 3 bảng. Tìm cha theo thứ tự đến, có giới hạn tuổi. Chưa chứng minh đủ ví dụ 9/6. |
| [`USE:602`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L602) | UC-39   Gắn bất thường mới vào sự cố đang mở | Một phần | [`engine.py:832-846`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L832-L846) · [`test_extensions.py:259-272`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_extensions.py#L259-L272) | Gắn theo ngày từ lần đầu. Khác quy ước kỳ đo và mốc gần nhất. Xem F26 và RN-06. |
| [`USE:612`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L612) | UC-40   Tính mức ưu tiên | Đủ mã | [`engine.py:825-828`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L825-L828) · [`policy.json:15-21`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/policy.json#L15-L21) | B18 khớp 16 ô. Có nâng một bậc khi bump, chặn ở mức cao nhất. Việc phát lại thuộc UC-42. |
| [`USE:627`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L627) | UC-41   Vòng đời 4 trạng thái và đóng sự cố có nhãn | Một phần | [`engine.py:944-973`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L944-L973) · [`test_extensions.py:198-217`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_extensions.py#L198-L217) | Đủ bốn trạng thái trên luồng thuận. O2 sai khi thiếu nguyên nhân. Q-53 chưa chốt ngoại lệ. |
| [`USE:653`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L653) | UC-42   Định tuyến thông báo theo mức ưu tiên | Một phần | [`scheduler.py:159-222`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L159-L222) · [`scheduler.py:293-386`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L293-L386) | Retry, owner, digest có mã. Thiếu giao tin tuần thực, ticket và đồng bộ khi nâng P1. F04, F18. |


<a id="trang-16"></a>

### UC-43 đến UC-55    /    Phản hồi, ML và kết quả đầu cuối

Đủ mã = có đường xử lý các đầu ra nêu trong ca, trong phạm vi PoC. Một phần = có mã nhưng thiếu đầu ra, xung đột hoặc thiếu kết nối. Trống = chưa thấy triển khai hành vi cốt lõi. Chọn mã UC để mở đặc tả, chọn tên tệp để xem bằng chứng.

| Đặc tả | Use case | Kết quả | Mã đối chiếu | Phạm vi đạt và phần thiếu |
| --- | --- | --- | --- | --- |
| [`USE:680`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L680) | UC-43   Gắn nhãn dữ liệu phía sau khi có P1 | Một phần | [`notifiers.py:107-128`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/notifiers.py#L107-L128) · [`test_datamind.py:357-408`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/test_datamind.py#L357-L408) | API gắn và gỡ đúng theo lineage trong test. DAG và AI chưa theo Q-57. F02. |
| [`USE:691`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L691) | UC-44   Nhãn đóng điều chỉnh lịch sử học | Đủ mã | [`engine.py:968-980`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L968-L980) · [`test_doc.py:109-121`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L109-L121) | Ba nhãn trong O1–O3 lần lượt loại điểm, đặt lại mốc, giữ lịch sử. Phương pháp đọc có ngoại lệ F10. |
| [`USE:702`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L702) | UC-45   Lịch nghiệp vụ và khai báo trước nạp bù, bảo trì | Một phần | [`engine.py:315-322`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L315-L322) · [`engine.py:580-585`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L580-L585) | Có gắn cờ lễ và bảo trì. B13 RULE vẫn báo. Ngưỡng riêng chờ Q-52. |
| [`USE:711`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L711) | UC-46   Phân loại cảnh báo | Một phần | [`ml_layer.py:121-141`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/ml_layer.py#L121-L141) · [`engine.py:872-880`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L872-L880) | Bảo vệ P1 khỏi hạ cấp trực tiếp. Chấm ở sự cố gốc mới, thiếu xác suất từng cảnh báo, đánh giá lệch F19. |
| [`USE:718`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L718) | UC-47   Bất thường nhiều chiều | Một phần | [`engine.py:1131-1146`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L1131-L1146) · [`engine.py:1181-1196`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L1181-L1196) | Chỉ T1, có D² và kết quả. Chưa chuẩn hóa mọi đầu vào thành z, ghi kết quả không qua quy trình mở mức thấp. |
| [`USE:725`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L725) | UC-48   Thành phần học máy chạy thử song song | Một phần | [`ml_layer.py:121-125`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/ml_layer.py#L121-L125) · [`ml_layer.py:282-290`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/ml_layer.py#L282-L290) | Có so điểm cho hai mô hình trên tập học. Không có bằng chứng chạy song song và so ngoài mẫu cho cả bốn. |
| [`USE:734`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L734) | UC-49   Bốn thao tác qua lớp tích hợp trung lập | Một phần | [`catalog.py:58-98`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/catalog.py#L58-L98) · [`openmetadata_adapter.py:233-281`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/openmetadata_adapter.py#L233-L281) | Có bốn hàm và đồng bộ metadata. Chưa có worker tính lại, đồng bộ sự cố và kiểm chứng trên OM thật. |
| [`USE:752`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L752) | UC-50   Màn hình theo dõi một monitor | Một phần | [`web_app.py:518-527`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L518-L527) · [`app.js:777-812`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L777-L812) | Có dải và điểm lệch. Thiếu mốc mở sự cố trên chuỗi. F33. |
| [`USE:759`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L759) | UC-51   Màn hình cảnh báo và sự cố theo bảng | Đủ mã | [`dashboard.py:235-258`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/dashboard.py#L235-L258) · [`app.js:1436-1453`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L1436-L1453) | Đếm cảnh báo/sự cố, gốc/con và nhãn đóng. Đánh giá theo mã hiển thị, chưa xác nhận bố cục live. |
| [`USE:770`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L770) | UC-52   batch nạp trễ | Một phần | [`test_doc.py:62-77`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L62-L77) · [`engine.py:1258-1263`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L1258-L1263) | B19 mở 02:30. Chưa kiểm chứng từ job thực đến người đọc báo cáo và xử lý sau 05:50. |
| [`USE:782`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L782) | UC-53   một tỉnh mất dữ liệu nhiều ngày | Một phần | [`test_doc.py:79-92`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L79-L92) · [`simulate.py:103-108`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/simulate.py#L103-L108) | 7 điểm 0 được phát hiện, 3 sự cố. 05:52 sau hạn. Test tổng chỉ kiểm tra khác FAIL ngày đầu. |
| [`USE:790`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L790) | UC-54   Nguồn đổi tên cột: nhiều tín hiệu, một sự cố | Một phần | [`engine.py:783-788`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L783-L788) · [`engine.py:847-852`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L847-L852) | Có diff và reset. Chưa thấy kịch bản đủ bốn tín hiệu cùng một thông báo cập nhật đầy đủ chỉ số. |
| [`USE:635`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L635) | UC-55   Quá hạn và chuyển cấp | Một phần | [`engine.py:1049-1089`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L1049-L1089) · [`web_app.py:839-851`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L839-L851) | Hàm lõi qua biên phút, P4 không SLA. B21 API trễ, chuyển cấp chỉ ghi dấu. F08. |


<a id="trang-17"></a>

### Sáu máy trạng thái

Cả sáu máy có mã nhưng chưa khép kín ở cấp hệ thống. Đã so hai tệp policy.json. Cả 19 khóa nghiệp vụ trùng giá trị và có metadata. Cột applied_in cho biết nơi xử lý, không chứng minh kênh bên ngoài đã hoạt động.

| Máy | Vòng đời | Nguồn | Khả năng chuyển trạng thái còn thiếu |
| --- | --- | --- | --- |
| SM-01 | Vòng đời monitor | [`engine.py:382-387`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L382-L387) · [`engine.py:973-984`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L973-L984) | Có SHADOW, ACTIVE, reset và lọc Tier. Thiếu K-06 một lần, điều kiện kích hoạt đúng mùa và tái sinh. T1–T7 chưa trọn. |
| SM-02 | Kỳ và điểm học | [`engine.py:347-374`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L347-L374) · [`engine.py:509-528`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L509-L528) | Chọn lần chốt, loại trừ, cắt lịch sử. T3 sai khi điểm mở đã được đánh giá. Delta và DAYS_LEFT cần ngoại lệ rõ. |
| SM-03 | Kết quả | [`engine.py:577-586`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L577-L586) · [`engine.py:792-809`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L792-L809) | PASS/WARN/FAIL và SKIP mẫu nhỏ hoạt động. B25 xác nhận. Kiểm tra tính hợp lệ từng phương pháp còn F22, F27. |
| SM-04 | Sự cố | [`engine.py:944-984`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L944-L984) · [`engine.py:1051-1089`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L1051-L1089) | Có bốn trạng thái và cờ. Chưa buộc nguyên nhân, cache sai hạn, cửa sổ gắn khác mô tả. F08, F09, F26. |
| SM-05 | Nguy cơ trễ | [`engine.py:723-758`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L723-L758) · [`test_doc.py:62-77`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/test_doc.py#L62-L77) | Ba mốc đầu chạy được. Chưa có luồng đầu cuối gắn nhãn đích và xác nhận chạy lại. T6/T7 còn Q-59, Q-61. |
| SM-06 | Xác nhận Tier | [`config_store.py:715-779`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L715-L779) · [`config_store.py:862-879`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L862-L879) | Tính, lưu xác nhận, đánh dấu đến hạn. Chưa tách Tier hiệu lực, chưa sinh lại sau xác nhận. F16–17. |

#### Hai khoảng trống cốt lõi   /   UC-14 và UC-16

Word P86 yêu cầu chờ kỳ chưa đủ trước khi thu. UC-14 chưa có chốt sẵn sàng đó. Word T9.7 yêu cầu tự nạp bù lịch sử đúng một lần khi tạo monitor. UC-16 chưa có tác vụ này. Đề xuất lưu mốc kỳ đủ dữ liệu, mã lần nạp bù, số kỳ đã xử lý và trạng thái có thể chạy tiếp khi gián đoạn.

#### Những phần có mã nhưng còn thiếu bước cuối

UC-12 mới gom yêu cầu trong bộ nhớ. UC-42 thiếu ticket và giao báo cáo tuần ra ngoài. UC-43 có nhãn tại API nhưng chưa chứng minh báo cáo tiêu thụ. UC-49 thiếu đồng bộ sự cố thực. Cần phân công một đầu mối chịu trách nhiệm kiểm thử từ điểm đo đến người dùng cuối.


<a id="trang-18"></a>

### Mười chính sách vận hành

Đối chiếu kế hoạch POL dòng 20–43 với policy.json, tài liệu use case mục 5.1 và mã thực thi. “Đủ mã” chỉ áp dụng phạm vi cụ thể của hạng mục. Danh tính người nhận, chủ thể phê duyệt hoặc nguồn chưa xác nhận được tách ở trang tiếp theo.

| Chính sách | Kết quả | Nguồn | Đầu ra đã kiểm tra và giới hạn |
| --- | --- | --- | --- |
| POL-01 | Một phần | [`notifiers.py:107-128`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/notifiers.py#L107-L128) · [`dag_dq_ew_k01_k02.py:36-43`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/airflow_dags/dag_dq_ew_k01_k02.py#L36-L43) | Nhãn P1 đúng ở API. Phải thay task chặn toàn cục và kiểm tra nhãn tại báo cáo. |
| POL-02 | Đủ mã | [`scheduler.py:96-105`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L96-L105) · [`scheduler.py:207-221`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L207-L221) · [`test_flow.py:331-364`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/test_flow.py#L331-L364) | Retry trực tiếp dừng ở lần ba, giữ FAILED và lỗi, bỏ qua đích đã SENT. fallback_channel=null được bỏ qua. Chưa có chuyển kênh. |
| POL-03 | Một phần | [`scheduler.py:293-385`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L293-L385) · [`test_flow.py:457-486`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/test_flow.py#L457-L486) | Có mốc 07:59/08:00, khóa ngày/tuần. Chỉ tệp tuần, chưa có lịch gọi tự động kèm bộ cài. |
| POL-04 | Một phần | [`engine.py:106-134`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L106-L134) · [`notifiers.py:46-48`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/notifiers.py#L46-L48) · [`notifiers.py:72-75`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/notifiers.py#L72-L75) · [`notifiers.py:91`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/notifiers.py#L91) | Lọc đệ quy khóa cho phép và che mẫu trong chuỗi. Văn bản tự do chưa bảo đảm chỉ gửi số tổng hợp. |
| POL-05 | Một phần | [`engine.py:280-304`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L280-L304) · [`scheduler.py:115-176`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L115-L176) | Owner và owner_pattern có mã. downstream_owner được xếp pending. Thiếu cơ chế giao ticket và xác minh đích nhận. |
| POL-06 | Một phần | [`engine.py:1054-1078`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L1054-L1078) · [`web_app.py:839-851`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L839-L851) | Đúng biên ở hàm. to=null ghi sự kiện, không gửi. Có to vẫn mới lưu chuỗi đích, thiếu tác vụ chuyển cấp độc lập. |
| POL-07 | Một phần | [`db_adapters.py:636-735`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L636-L735) · [`collect_local.py:264-308`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/collect_local.py#L264-L308) · [`collect_s2.py:140-149`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/collect_s2.py#L140-L149) | Giới hạn riêng từng đợt. Đường collect_all_for_day gọi trực tiếp. S2 tuần tự, còn điểm dở sau timeout. |
| POL-08 | Đủ mã | [`config_store.py:792-808`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L792-L808) · [`test_config_api.py:463-483`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/test_config_api.py#L463-L483) | Kiểm lý do và lưu người, giờ, hỗ trợ phục hồi. Chỉ đạt phạm vi lưu vết. Chưa xác thực thẩm quyền. |
| POL-09 | Một phần | [`config_store.py:765-775`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L765-L775) · [`config_store.py:821-850`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L821-L850) · [`test_config_api.py:460-461`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/test_config_api.py#L460-L461) | Đủ 90 ngày hoặc đổi cha trực tiếp có đánh dấu. Chưa bao quát tổ tiên xa và xóa bảng. F17. |
| POL-10 | Đủ mã | [`engine.py:137-168`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L137-L168) · [`engine.py:247-274`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L247-L274) · [`app.js:960-1011`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L960-L1011) · [`test_config_api.py:486-501`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/test_config_api.py#L486-L501) | Thang hiện tại cho 0/2/3/6 bảng ra 0/1/2/3. Bốn tiêu chí khác nhập tay. Nợ phân tích số từ mô tả F38. |


<a id="trang-19"></a>

### Nhóm C    /    Giá trị chờ phê duyệt

Theo mục 5.1 và RN-11, giá trị tự đặt là dữ liệu kiểm thử. Giữ null khi thiếu chủ thể là phù hợp. Rủi ro cần xử lý là để hệ thống hiển thị như đã giao tin hoặc tự kích hoạt hành động chưa được phê duyệt.

| Nhóm | Đặc tả / cấu hình | Trạng thái và hành vi hiện tại | Cách vận hành an toàn |
| --- | --- | --- | --- |
| Q-39–42 | [`USE:809-812`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L809-L812) · [`defaults.json:3-10`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/defaults.json#L3-L10) · [`defaults.json:29`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/defaults.json#L29) | Chờ ngưỡng sai số, điều kiện kích hoạt từng phương pháp, mẫu số tối thiểu và k. Hiện 3/8 là nhãn báo giả, 1.000 là giới hạn mẫu, k=3,5/4. | Gắn phiên bản thử nghiệm. Chỉ chạy SHADOW khi chưa đủ mẫu cùng thứ. Kiểm tra cả điểm học mẫu nhỏ. |
| Q-43 | [`USE:846-853`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L846-L853) · [`policy.json:3-14`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/policy.json#L3-L14) | Đề xuất 11/7/3, 90 ngày, override cần lý do. Định nghĩa core, người có quyền, xử lý bất đồng và nơi lưu còn chờ. | Không tự chỉ định chủ thể. Đợi owner xác nhận trước khi áp. Cờ review cần lan bắc cầu. |
| Q-44 | [`USE:854-860`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L854-L860) · [`policy.json:22-27`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/policy.json#L22-L27) | 24/7, SLA P1/P2/P3, phạm vi nhãn và sau 30 phút là giá trị thử. P4 không hạn. escalation.to=null. | Đánh dấu nội bộ là phù hợp khi chưa có người nhận. Giao diện phải phân biệt đã ghi và đã gửi. sla_calendar hiện là mô tả 24x7. |
| Q-45, 56, 57 | [`USE:815`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L815) · [`USE:826-827`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L826-L827) · [`USE:892-893`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L892-L893) | Đã xác nhận quyền tự chọn severity, thiếu mẫu chỉ chạy thử, P1 gắn nhãn không chặn. Word §8 có hai cách mô tả. | Theo quyết định mới cho Q-57. Tách câu hỏi phạm vi mọi P1 của RN-10. Sửa F02, F06. Không bỏ phiếu lại các giá trị đã chốt. |
| Q-46–49 | [`USE:816-819`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L816-L819) · [`defaults.json:6-12`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/defaults.json#L6-L12) · [`defaults.json:24`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/defaults.json#L24) | Chờ N liên tiếp, cửa sổ ổn định, làm trơn ETA và số quan hệ cho LW-05. Hiện FAIL 1, WARN 3, ETA riêng 2, settle 120 phút, alpha 0,3. | 120 phút sau 04:35 vượt hạn 05:00. Cần định nghĩa tín hiệu chốt sớm tin cậy theo tài sản. Không bỏ toàn bộ kiểm tra settle. |
| Q-50–52 | [`USE:820-822`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L820-L822) · [`defaults.json:16-23`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/defaults.json#L16-L23) | Chờ cổng ML, ngưỡng trùng/token và ngưỡng lễ. ml.enabled=true trong mẫu. Chưa có kiểm chứng ngoài mẫu. | Giữ ML quan sát, ngăn hạ ưu tiên thật đến khi phê duyệt. Công bố kỳ bị bỏ qua, tách quy tắc tĩnh khỏi học. |
| Q-53–54 | [`USE:823-824`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L823-L824) · [`ai_ops.py:813-820`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ai_ops.py#L813-L820) | Nhảy bước và số phận sự cố con chưa chốt. Đóng bằng AI có thể đóng cả con, đóng tay chỉ cập nhật một mã. | Không quy kết lựa chọn là sai. Dùng chung quy trình, hiển thị phạm vi tác động trước duyệt. Yêu cầu nguyên nhân đã rõ ở UC-41. |
| Q-55 | [`USE:861-868`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L861-L868) · [`policy.json:28-31`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/policy.json#L28-L31) | Timeout 300 giây, 2 truy vấn, ưu tiên Tier là giá trị thử. Bộ nhớ null, giờ cấm rỗng. Chưa có tài khoản và nhóm tài nguyên do DBA cấp. | Không quét thật trước khi DBA cấp tài khoản đọc, hạn mức và cơ chế hủy. Không suy ra nguồn không giới hạn. |
| Q-58 | [`USE:869-875`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L869-L875) · [`policy.json:32-35`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/policy.json#L32-L35) | Chưa chốt kênh, lịch trực, ticket, danh sách nhận và nguồn owner phía sau. Fallback null, thử tối đa ba lần, giờ gửi là đề xuất. | Không tự điền người nhận. Chỉ cho phép pilot có người giám sát và đích thử được duyệt. Cảnh báo rõ hết lượt và chưa cấu hình. |
| Q-59–61 | [`USE:829-831`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L829-L831) · [`monitors.csv:56`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L56) | Chờ ai đóng khi batch xong, quy tắc tĩnh có chạy thử và xu hướng ETA đảo chiều. Hiện ETA dùng hai lần liên tiếp. | Không tự đóng bằng tín hiệu hoàn tất đơn lẻ. Yêu cầu xác nhận báo cáo đã chạy lại, giữ lịch sử đổi ETA và kiểm thử hết nguy cơ. |


<a id="trang-20"></a>

### 55 loại cảnh báo trong Word được thể hiện ra sao

Word mục 9, bảng T23.2–11, mô tả số loại theo nhóm. Đếm mã chi tiết duy nhất trong alert_codes của 55 dòng cấu hình lõi, bỏ LW và nhãn chung VO. Tìm thấy 48 mã theo 10 nhóm. Đây là độ phủ khai báo, chưa phải tỷ lệ phát hiện hay số ca đã nghiệm thu.

| Nhóm trong T23 | Word | Mã mẫu | Nguồn | Đã thấy và minh chứng còn cần |
| --- | --- | --- | --- | --- |
| Kịp thời | 4 | 4 FR | [`monitors.csv:7-12`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L7-L12) | Có tuổi dữ liệu, chu kỳ, độ trễ và thiếu kỳ. Cần chứng minh vẫn đo khi nguồn đứng hẳn, xem F07. |
| Khối lượng | 5 | 5 VO | [`monitors.csv:2-6`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L2-L6) | Một chuỗi rows_inserted mang ba nhãn. Phải thử riêng thiếu, thừa, trùng và vùng mất hẳn trước giờ phát hành. |
| Cấu trúc | 5 | 2 SC | [`monitors.csv:13-16`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L13-L16) · [`engine.py:775-788`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L775-L788) | STATE_DIFF so thêm, xóa, đổi. Có reset cột bị đổi/xóa. Chưa có đối chiếu từng loại với quy tắc hợp đồng dữ liệu. |
| Phân phối | 6 | 6 DI | [`monitors.csv:17-28`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L17-L28) · [`monitors.csv:54`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L54) | Có tỷ lệ trống, distinct, giá trị số và PSI. DI-06 dùng chung MET-31. Kiểm tra nhóm hiếm và chuyển phân phối, xem F27. |
| Quy tắc nghiệp vụ | 8 | 8 DQ | [`monitors.csv:17-21`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L17-L21) · [`monitors.csv:29-35`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L29-L35) | DQ-01 khai báo ở MET-10, trong khi Word P166 ví dụ MET-14. DQ-06/07 dùng chung đối soát. Cần phân biệt ý nghĩa từng vi phạm. |
| Luồng, pipeline | 6 | 5 LP | [`monitors.csv:35-41`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L35-L41) | Có trạng thái, thời lượng, đối soát, tỷ lệ join và lọc. Cần gắn từng tín hiệu với job nguồn và chứng minh nguồn gửi K-05. |
| Vận hành | 6 | 6 OP | [`monitors.csv:40-47`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L40-L47) | Có heartbeat, hạn thông tin kết nối và dung lượng. Cần kiểm tra giám sát từ bên ngoài khi cả tiến trình dừng. |
| Quản trị | 6 | 6 GV | [`monitors.csv:48-53`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L48-L53) | GV-02/03 cùng theo dõi cột PII thiếu nhãn. Cần xác nhận quyền, lưu giữ và danh mục thật trên OM. |
| Đầu vào mô hình | 3 | 3 ML | [`monitors.csv:54-55`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L54-L55) | ML-01/02 cùng một PSI. ML-03 theo trung bình. Các mã này giám sát đầu vào, độc lập với bốn mô hình tầng 2. |
| Đặc thù Việt Nam | 6 | 3 VN | [`monitors.csv:29-32`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/monitors.csv#L29-L32) · [`rules_validator.py:99-179`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/rules_validator.py#L99-L179) | Thấy ĐVHC, CCCD và Unicode. Đối chiếu danh mục phiên bản theo ngày, bảng mã cũ và bộ ví dụ chuẩn cho đủ sáu loại. |

#### Điều kiện nghiệm thu bổ sung   /   Word P158–171 và T24

Chưa thể kết luận thiếu đúng bảy thuật toán từ chênh lệch nhãn. Nên bổ sung bảng ánh xạ từng loại đến nguồn, monitor, ca dương và âm, thời điểm phát hiện, người nhận và bằng chứng giao tin. T8 chỉ kiểm tra tập metric và đợt đã tiêm (test_doc.py:134–138). Dữ liệu sai nhưng hợp lệ, sai ổn định từ đầu hoặc đổi nghĩa vẫn cần đối soát và hợp đồng dữ liệu.


<a id="trang-21"></a>

### Ba mươi quy tắc phát triển và bảo vệ dữ liệu

Rà soát AGENTS.md:42–98 trên mã hiện tại. Kết quả theo nhóm, phần mô tả nêu riêng từng quy tắc. Không kết luận an toàn tuyệt đối từ việc không thấy lỗi trong mẫu. Các mốc xác thực, phân vai và định danh máy theo IAM-01 đến IAM-05, tài liệu IAM dòng 34–38.

| Quy tắc | Nhận định | Vị trí đối chiếu | Đánh giá theo từng quy tắc |
| --- | --- | --- | --- |
| R-01–03 | Nợ | [`requirements.txt:1-6`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/requirements.txt#L1-L6) · [`db_adapters.py:598-612`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L598-L612) · [`collect_s2.py:105-110`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/collect_s2.py#L105-L110) | R-01 lõi/lab dùng stdlib. R-02 import muộn có kiểm tra nhưng thiếu gói DuckDB và driver S2 chỉ là chú thích. R-03 psycopg và Kafka có nơi dùng. Khai báo nhóm phụ thuộc theo nguồn. |
| R-04–07 | Một phần | [`db_adapters.py:49-94`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L49-L94) · [`config_store.py:1242-1272`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L1242-L1272) · [`ai_ops.py:42-75`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ai_ops.py#L42-L75) | R-04 kỳ được bind. R-05 thiếu chốt định danh ở adapter. R-06 chưa thấy ghép giá trị API trực tiếp ở truy vấn kỳ, vẫn nhận SQL nguyên văn. R-07 đủ mode=ro, query_only, fetchmany, timeout. Xem F15. |
| R-08–10 | Một phần | [`app.js:37-41`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L37-L41) · [`app.js:578-585`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L578-L585) · [`app.js:1712-1720`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L1712-L1720) · [`dashboard.py:116-120`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/dashboard.py#L116-L120) | R-08 có esc đủ 5 ký tự, vẫn cần soát ngữ cảnh chuỗi HTML. R-09 và R-10 không thấy thuộc tính onclick/style inline trong template chính, có chỉnh style bằng JS. Báo cáo tĩnh riêng F37. |
| R-11–13 | Đạt mẫu | [`ui_template.html:110-155`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ui_template.html#L110-L155) · [`app.js:578-585`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L578-L585) · [`app.js:1883-1889`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L1883-L1889) · [`app.js:1953`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L1953) · [`app.js:2221`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L2221) | R-11 nhãn nghiệp vụ, ID ở chi tiết. R-12 ký hiệu và aria-label. R-13 có xác nhận đóng, thực thi và khôi phục. Chưa thử mọi thao tác bằng bàn phím. |
| R-14–17 | Một phần | [`web_app.py:906-944`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L906-L944) · [`web_app.py:1156-1168`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1156-L1168) · [`web_app.py:1223-1262`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1223-L1262) | R-14 có kiểm tra ghi chung, chưa định danh cá nhân. R-15 có bảng route. R-16 phân loại 400/409/413/500, không lộ stack ở H1. R-17 thiếu assignee bị từ chối. F09, F12. |
| R-18–21 | Một phần | [`config_store.py:29-37`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L29-L37) · [`config_store.py:386-395`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L386-L395) · [`scheduler.py:25`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L25) · [`test_improvements.py:346-360`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/test_improvements.py#L346-L360) · [`01-deployment.yaml:10-11`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/k8s/01-deployment.yaml#L10-L11) | R-18 còn cảnh báo SQLite. R-19 có RLock cho store và tách kết nối đọc. R-20 API bận trả 409, khóa không liên tiến trình. R-21 một replica. F24, F31. |
| R-22–23 | Một phần | [`engine.py:1118-1129`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L1118-L1129) · [`scheduler.py:194-222`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L194-L222) · [`notifiers.py:91-99`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/notifiers.py#L91-L99) | R-22 các nhánh chính ghi lỗi. R-23 có FAILED/thử lại nhưng trạng thái local khác giao nhận. Kafka không kiểm tra kết quả từng bản tin. F18. |
| R-24–25 | Một phần | [`config_store.py:1219-1242`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L1219-L1242) · [`config_store.py:1286-1297`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L1286-L1297) · [`ai_ops.py:263-269`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ai_ops.py#L263-L269) · [`ai_ops.py:595-601`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ai_ops.py#L595-L601) | R-24 chặn tên credential trong sources và connection. R-25 băm GV04 nhưng còn log hàng SQL, trường tự do và URL. Không kết luận đã xảy ra thất thoát. F13–15, F30. |
| R-26–27 | Một phần | [`scheduler.py:425`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L425) · [`scheduler.py:556`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L556) · [`scheduler.py:662`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L662) · [`web_app.py:1050-1059`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1050-L1059) · [`om_bootstrap.py:115-140`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/om_bootstrap.py#L115-L140) | R-26 production chặn sinh dữ liệu ở các luồng chính, mặc định thiếu biến là lab. R-27 cfg_assets chỉ đọc qua web, bootstrap yêu cầu --apply. Chưa xác minh quyền steward hoặc đồng bộ trên cụm. |
| R-28–30 | Một phần | [`engine.py:137-168`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L137-L168) · [`engine.py:629`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L629) · [`config_store.py:643-678`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L643-L678) · [`config_store.py:1105-1123`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L1105-L1123) | R-28 có DEC và metadata nhưng còn hằng thử nghiệm. R-29 dùng CLOSED ở nhiều nơi, DAG lặp literal. R-30 có audit cho thay đổi API và restore, danh tính nguồn còn yếu. F12, F23, F38. |


<a id="trang-22"></a>

### Giá trị của mô hình và giới hạn bằng chứng

Word §8 đặt thống kê làm nền, mô hình học máy cần chạy thử song song và chứng minh cải thiện. Mọi ngưỡng chưa chốt được xem là cấu hình thử. Chưa có cơ sở ước lượng xác suất phát hiện ngoài dữ liệu mô phỏng.

| Phương pháp | Quan sát và quyết định vận hành | Nguồn |
| --- | --- | --- |
| MAD, CUSUM, PSI | MAD có dự phòng 1,2533 khi MAD bằng 0. Pooled dùng phần dư loại từng điểm. CUSUM hai phía có clip và dừng khi sigma không dương. PSI gộp nhóm nhỏ giúp tránh log(0) nhưng có thể triệt tiêu thay đổi. Xem F06, F27. | [`detect.py:10-62`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/detect.py#L10-L62) · [`engine.py:542-571`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L542-L571) |
| Holt-Winters và STL | Với mùa 7, HW dùng tuyến tính khi 7–13 điểm, sau đó san mũ. Nhân chỉ áp khi dãy dương. STL cần 14 điểm, dùng trung vị và hồi quy cục bộ, không đồng nhất với STL chuẩn. Chưa thấy Prophet nhiều mùa như Word P126. | [`detect.py:117-176`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/detect.py#L117-L176) · [`detect.py:180-221`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/detect.py#L180-L221) |
| ETA, DAYS_LEFT | ETA dùng tốc độ mới nhất hoặc EWMA khi biến động, ghi WARN khi đứng tải. Dung lượng lấy dự báo ngắn nhất trên hai cửa sổ. Cần bổ sung kiểm tra đầu vào, trường hợp đã quá hạn và kỳ chưa đóng. F22. | [`detect.py:65-97`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/detect.py#L65-L97) · [`engine.py:723-768`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L723-L768) |
| RULE, STATE_DIFF | RULE tra toán tử và ngưỡng. Diff so khóa thêm/xóa/đổi. Validator kiểm tra ngày, timestamp, các trường đồng bộ và quy tắc từ điển. So sánh mẫu S2 vẫn dùng SQL riêng, chưa chứng minh tương đương toàn bộ rulebook. | [`detect.py:100-114`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/detect.py#L100-L114) · [`rules_validator.py:99-179`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/rules_validator.py#L99-L179) · [`collect_s2.py:62-75`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/collect_s2.py#L62-L75) |
| AlertClassifier, ML-ETA | Logistic xếp hạng theo nhãn. Ridge ước lượng phút còn lại. Có guard không hạ P1. Chưa nên tự kích hoạt vì đặc trưng dùng nhãn, đánh giá trong mẫu và lẫn thời gian. Giữ mô hình nền đối chứng. F04, F19–20. | [`ml_layer.py:76-141`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/ml_layer.py#L76-L141) · [`ml_layer.py:247-301`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/ml_layer.py#L247-L301) |
| Đa biến, dự báo chung | Mahalanobis có co ma trận, chỉ Tier 1, cần đủ lịch sử chung. Cross-series tận dụng chuỗi ngang hàng nhưng có thể phát thật khi chưa đủ mùa. Đường này đọc tham số ml mà không kiểm tra enabled tại nhánh dự báo. | [`ml_layer.py:145-242`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/ml_layer.py#L145-L242) · [`engine.py:607-623`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/engine.py#L607-L623) |
| AI Ops và HITL | Không có LLM, luật theo tên monitor gợi ý nhóm lỗi, bằng chứng và SQL. Đây là gợi ý, chưa có đo độ chính xác nguyên nhân. DRAFT bị chặn. Các bước commit riêng, lỗi bước SQL vẫn có thể kết thúc bằng DONE/EXECUTED. Cần trạng thái một phần và chống chạy lại. | [`ai_ops.py:402-467`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ai_ops.py#L402-L467) · [`ai_ops.py:523-544`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ai_ops.py#L523-L544) · [`ai_ops.py:833-865`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ai_ops.py#L833-L865) |
| Chất lượng dữ liệu thử | simulate mô tả chuỗi độc lập. Năm domain ở domains.py, không có demo_domains.py. Olist có đường nhập CSV và sinh dữ liệu. Test 14 ngày dùng kịch bản, chưa đại diện lịch Tết, thay đổi cơ cấu hay drift liên nguồn. Cần replay lịch sử được duyệt, chia theo thời gian và tài sản. | [`simulate.py:1-15`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/simulate.py#L1-L15) · [`domains.py:356-392`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/domains.py#L356-L392) · [`olist_pipeline.py:358-382`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/olist_pipeline.py#L358-L382) · [`test_improvements.py:166-204`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/test_improvements.py#L166-L204) |


<a id="trang-23"></a>

### Bảy dialect    /    Điều đã chạy và điều còn thiếu

Đã sinh biểu thức và cấu hình timeout cho bảy dialect. SQLite được thực thi. Sáu dialect còn lại thiếu driver trong phiên kiểm tra. Smoke test cho DB từ xa chỉ xác nhận cấu hình ở chế độ dry_run_ready (db_adapters.py:573–633).

| Nguồn | Vị trí | Kết quả sinh SQL và timeout 300 giây | Mức xác minh / việc cần làm |
| --- | --- | --- | --- |
| SQLite | [`db_adapters.py:196-228`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L196-L228) · [`db_adapters.py:757-784`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L757-L784) | ? • progress handler kiểm tra mỗi 1.000 lệnh VM. Hạn chung theo bảng. | Đã chạy thật. Thu được mean/max. Còn thiếu sum, p95, metadata_only. Không coi COUNT toàn bảng là metadata rẻ. |
| DuckDB | [`db_adapters.py:229-261`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L229-L261) · [`db_adapters.py:598-616`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L598-L616) | ? • APPROX_QUANTILE. Không thấy timeout riêng. | Chưa có driver. test_connection có thể báo ok ở dry_run_ready. Khi có driver mở read_only=False. |
| PostgreSQL | [`db_adapters.py:262-307`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L262-L307) | %s • PERCENTILE_CONT, SET statement_timeout = 300000. | Có SQL metadata riêng. Chưa có worker thực thi và kiểm tra hủy trên phiên thật. Phân biệt nguồn đo và kho PG của ứng dụng. |
| MySQL / SingleStore | [`db_adapters.py:308-365`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L308-L365) · [`collect_s2.py:111-149`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/collect_s2.py#L111-L149) | %s • APPROX_PERCENTILE, read_timeout 300, resource pool tùy biến môi trường. | Có CLI S2. 11 mẫu SQL dry-run, chưa xác nhận cú pháp trên hai máy chủ. Không suy ra hủy truy vấn từ timeout đọc. F11. |
| SQL Server | [`db_adapters.py:366-426`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L366-L426) | ? • timeout=300 ở mức cấu hình driver. P95 lồng biểu thức cửa sổ trong MAX. | Cần tách bước cửa sổ và tổng hợp, thử trên driver đích. Chưa có log biên dịch từ SQL Server. |
| Oracle | [`db_adapters.py:427-476`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L427-L476) | :day • PERCENTILE_CONT, call_timeout=300000 ms. | Chưa thấy collector khởi tạo phiên và áp thuộc tính này. Thử bind, schema phân biệt hoa thường và hủy. |
| ClickHouse | [`db_adapters.py:477-526`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L477-L526) | %(day)s • quantile(0.95), SET max_execution_time = 300. | Cần thử với driver cụ thể, quyền SET và kết quả nhóm. Chưa xác nhận SQL trên cụm. |

#### Giới hạn truy vấn và chi phí

Đợt thu đa luồng dùng ThreadPoolExecutor và semaphore cục bộ. Timeout được truyền vào hàm thực thi, không có bộ hủy chung. SQLite đọc tách kết nối, ghi tập trung trên luồng chính. Nhánh S2 tuần tự dùng một cursor. Nhiều tiến trình không chia sẻ hạn mức. B14 tính Tier cho 100/300/1.000 bảng rời mất 0,0032/0,0261/0,2121 giây, chưa bao gồm triển khai đồ thị dày.

#### Phần cần hoàn thiện cho Datamind

SP-1 đã có schema, FileAssetSpecSource và đồng bộ bản sao. SP-2 đến SP-8 còn cần xác thực schema thật, biên dịch kế hoạch từ monitor, lịch theo cadence, progress và settle theo tài sản. DM:179–180 đề xuất Iceberg/Spark, chưa có đường tương ứng trong bảy dialect. S2 không tự thay thế nguồn Datamind.


<a id="trang-24"></a>

### Từ Grid đến báo cáo và bàn giao ca

Kiểm tra mã và HTTP trên dữ liệu 42 ngày. Không suy diễn từ ảnh cũ trong docs/screenshots. Giao diện dùng token sáng/tối riêng của dự án, IBM Plex tự host và sự kiện tập trung. Căn cứ DS:37–78, DS:189–209 và REV:64–70.

| Vai trò và thao tác | Đã có | Vướng mắc và đề xuất | Nguồn |
| --- | --- | --- | --- |
| Trực ca • tổng quan | Danh mục, chọn nhóm, ô ngày có ký hiệu, aria-label và vùng cuộn. Grid thực tế 24 px, lớn hơn 20 px trong DS-15. | Đã cải thiện kích thước so với review cũ. Cần kiểm chứng cây bên trái, 21 ngày và ngăn bên phải ở 1280/1440. Giữ bảng và ngày được chọn sau làm mới. | [`ui_template.html:123-196`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ui_template.html#L123-L196) · [`app.css:245-269`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.css#L245-L269) · [`app.js:578-592`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L578-L592) |
| Kỹ sư • chẩn đoán | Chi tiết, biểu đồ, SQL và đặc tả theo ô. Có sơ đồ quan hệ và liên kết sang sự cố. | Series chỉ có mốc thu, chưa có mốc mở. Cần chỉ rõ khi nào chuyển từ theo dõi sang phải xử lý, tách khoảng trống dữ liệu và kết quả PASS. | [`web_app.py:518-527`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L518-L527) · [`app.js:777-812`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L777-L812) · [`app.js:900-916`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L900-L916) |
| Ops • xử lý | Mở rộng gốc/con, xem nhãn, giao người, xác nhận đóng và duyệt kế hoạch AI. | Overdue có thể cũ. Hành động đóng nhận note rỗng. Cần cùng một biểu mẫu hiển thị người duyệt có xác thực, hạn, kênh, kết quả từng bước và trạng thái sau lỗi. | [`app.js:1436-1453`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L1436-L1453) · [`app.js:1879-1891`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L1879-L1891) · [`app.js:1928-1955`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L1928-L1955) |
| Steward • kết nối và Tier | Có kết nối, lý do ghi đè, hạn review và gợi ý monitor. Có xem thử SQL. | Kết nối ngoài báo ok khi chỉ kiểm cấu hình. UI gợi ý qua API dùng khóa mẫu. Cần hiện riêng các bước đã kiểm cấu hình, đã kết nối, đã đọc và đã thu điểm đầu tiên. | [`app.js:960-1011`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L960-L1011) · [`web_app.py:1079-1088`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1079-L1088) · [`db_adapters.py:620-632`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L620-L632) |
| Quản trị • chính sách | Có API chính sách và audit. Có thể khôi phục giá trị cũ, có đối thoại xác nhận. | Cần xem tác động lên số monitor và bảng trước lưu. cfg_schedules lưu lịch, chưa thấy cơ chế cập nhật DAG/Task Scheduler theo mỗi lần sửa. Nêu rõ lịch khai báo và lịch thực thi. | [`config_store.py:956-972`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L956-L972) · [`config_store.py:1105-1123`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/config_store.py#L1105-L1123) · [`app.js:2221-2225`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L2221-L2225) |

#### Bàn giao cho kỹ sư mới

Bắt đầu bằng README.md:26–39 cho lab, sau đó AGENTS.md, tài liệu USE, SPEC và DM. Phải phân biệt dq_ew.db của CLI, live_lab/metrics.db, config.db và warehouse.db. Khi so sánh kết quả, ghi SHA, nguồn, phiên bản policy, seed, mốc thời gian, ngày nghỉ và chế độ replay. Giữ bảng quyết định Q cạnh runbook thay vì suy diễn từ mặc định.


<a id="trang-25"></a>

## 6. Lộ trình ưu tiên

### Thứ tự khắc phục và điều kiện ra quyết định

Ước lượng độc lập theo ngày công kỹ sư, rủi ro tích hợp tương đối. Đây là phương án lập kế hoạch, không phải cam kết tiến độ. Không tính thời gian chờ hạ tầng, phê duyệt nghiệp vụ hoặc tích lũy đủ lịch sử. P0/P1/P2 ở đây là ưu tiên dự án.

| Mốc | Gói công việc | Nỗ lực / rủi ro | Thực hiện và tiêu chí hoàn tất |
| --- | --- | --- | --- |
| P0.1 | Khoanh vùng và thử lại | 1–2 ngày • thấp | Ops, QA. Chỉ dữ liệu giả hoặc đã khử định danh. Tắt gửi ngoài và thực thi AI. Lưu bộ lỗi B1–B29 thành kiểm thử hồi quy. Có bản sao và diễn tập phục hồi trước pilot. |
| P0.2 | Đúng kỳ và đúng tín hiệu | 5–9 ngày • cao | Data, ML. F03, F06, F07, F10, F22, F25. Hai lần replay không mất hoặc lặp kết quả. Dừng nạp vẫn báo. Đo được 02:30 và Lào Cai trước 05:00 trên luồng thử. |
| P0.3 | Sự cố và cảnh báo | 4–7 ngày • cao | Backend, Ops. F02, F04, F08, F09, F18. Nâng P1 giao một lần, nhãn hiện và gỡ trên đúng báo cáo. Kiểm tra cache, mốc phút, giao tin, ba lần lỗi và đóng có nguyên nhân. |
| P0.4 | Cấu hình và quyền pilot | 4–8 ngày • cao | AppSec, steward. F12–F17, F23, F30. Từ chối đọc/ghi trái quyền, lọc trước lưu log, xác nhận Tier và chặn vòng. Nếu chưa xong chỉ demo cô lập không có dữ liệu nhạy cảm. |
| P0.5 | Đường chạy trên DEV | 4–8 ngày • cao | Platform, DBA. F01, F05, F11, F24. Một nguồn thử đã phê duyệt, lab tắt, định danh máy và ổ bền. Chạy đủ DAG, hủy giữa bảng không để lại điểm. Điều kiện cho pilot máy chủ. |
| P1.1 | Nguồn thật và kho HA | 12–25 ngày • cao | Data platform. Hoàn thiện SP-2 đến SP-8 theo phạm vi nguồn, nhận sự kiện và K-06. PG runtime, migration có phiên bản, đối soát số dòng, rollback và phục hồi theo RPO/RTO đã duyệt. |
| P1.2 | Quyền, thông báo, giám sát | 8–16 ngày • cao | IAM, SRE. SSO, RBAC/ABAC theo tài sản, kênh dự phòng, mã giao dịch, nhật ký bất biến, cảnh báo heartbeat trễ và hàng đợi tồn. Diễn tập mất nguồn, pod và lỗi giao tin. |
| P1.3 | Chứng minh hiệu quả | 6–12 ngày • vừa | ML, QA, chủ báo cáo. F19–21, F26–28. Đánh giá theo thời gian, ghi TTD ở từng khâu và P1 giả. Đủ mẫu theo lịch, có phê duyệt ngưỡng. Nếu chưa đạt, để ML ở SHADOW. |
| P1.4 | Kiểm tra phát hành | 4–8 ngày • vừa | QA, UX. F31–34, F36–37. CI thực thi migration, DAG và browser. Không còn ResourceWarning ở bộ chuẩn. Kiểm tra bàn phím, sáng/tối, smoke test và rollback trên đúng ảnh triển khai. |
| P2 | Tối ưu và bảo trì | 8–20 ngày • vừa | Đội phát triển. F29, F35, F38. Giới hạn truy vấn theo cửa sổ, tính đồ thị một lần, tái cấu trúc có test hợp đồng và benchmark theo tải thực. Chỉ mở thêm dialect sau kiểm thử tích hợp. |


<a id="trang-26"></a>

### Phương án triển khai trên máy chủ

Khuyến nghị tách máy trình diễn, môi trường DEV dùng nguồn có kiểm soát và cụm production. Đánh giá này không cài lên máy chủ của đơn vị. Mọi thông số tài nguyên bên dưới là thông số có trong repo, chưa phải cấu hình được nghiệm thu.

| Môi trường / thứ tự | Cách triển khai đề xuất | Điều kiện xác nhận | Căn cứ |
| --- | --- | --- | --- |
| 1  Demo riêng | Máy nội bộ biệt lập, Python ≥3.11, SQLite, một tiến trình ghi, dữ liệu giả. Web đặt trên loopback. Khóa mạng ra và không bật kênh gửi thật. | Backfill và truy vấn được Grid, series, sự cố và audit. Chỉ demo. Không mở lab mặc định qua Internet hoặc mạng dùng chung. | [`README.md:26-39`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/README.md#L26-L39) · [`web_app.py:33-35`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L33-L35) · [`web_app.py:1305-1315`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1305-L1315) |
| 2  Pilot DEV | Tách collector thật khỏi ETL lab. Đồng bộ spec OM theo FQN. Truy vấn nguồn với tài khoản đọc. Secret qua kho bí mật. Chỉ công bố qua gateway có xác thực. | Không dùng daily để thay collector. Chứng minh ngay cả khi thiếu batch, mất tỉnh, hết hạn và restart, không bị nhân đôi hoặc mất sự cố. Xác minh SSO và giới hạn theo domain. | [`DM:172-184`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/KE_HOACH_KET_NOI_DATAMIND.md#L172-L184) · [`SPEC:225-233`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/DAC_TA_DAU_VAO_THU_METRIC.md#L225-L233) · [`IAM:172-186`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/KE_HOACH_DINH_DANH_PHAN_QUYEN.md#L172-L186) |
| 3  Lưu trữ | Một replica và ổ bền cho DEV. Trước HA chuyển cả cấu hình, điểm đo, sự cố, nhãn, outbox sang PG. Bổ sung migration policy, trạng thái Tier/SLA, giao nhận và AI còn thiếu. | Đếm và đối soát bản ghi, kiểm tra khóa và chỉ mục, khôi phục vào môi trường khác. Chỉ mở nhiều replica khi có claim tác vụ, idempotency và test failover. | [`pg_store.py:16-99`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/pg_store.py#L16-L99) · [`pg_store.py:213-290`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/pg_store.py#L213-L290) · [`01-deployment.yaml:10-40`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/k8s/01-deployment.yaml#L10-L40) |
| 4  Bảo mật và mạng | Docker non-root, cổng 8765. Mẫu Secret thiếu DQ_API_TOKEN và DQ_WEBHOOK_ALLOWED_HOSTS. Bổ sung danh sách đích, kiểm soát ingress, kết nối TLS và xoay bí mật. | Thử từ đúng namespace và service account. Xác thực từng tuyến Airflow, DNS, OM, PG, webhook, SMTP, Kafka theo mạng đã duyệt. Không bật toàn bộ egress. | [`Dockerfile:17-26`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/Dockerfile#L17-L26) · [`00-secret.yaml:7-16`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/k8s/00-secret.yaml#L7-L16) · [`03-networkpolicy.yaml:10-59`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/k8s/03-networkpolicy.yaml#L10-L59) |
| 5  Theo dõi | Tách liveness khỏi readiness. Đo tuổi lần thu, độ trễ hàng đợi, số kỳ SKIP, lỗi theo nguồn, tỷ lệ giao, hết lượt, P1 chưa nhận và độ trễ gắn nhãn. | Hạ nguồn thử, xác nhận cảnh báo kỹ thuật và kênh dự phòng. Thay pod khi có sự cố mở, không mất nhãn hoặc gửi lặp. Lưu chứng cứ theo run_id. | [`web_app.py:1005-1008`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1005-L1008) · [`scheduler.py:207-222`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/scheduler.py#L207-L222) · [`01-deployment.yaml:36-54`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/k8s/01-deployment.yaml#L36-L54) |
| 6  Chấp nhận tải | Manifest xin 250m CPU/512Mi, giới hạn 1 CPU/2Gi. Chạy lại tải sát dữ liệu thật với kích thước partition, số nhóm, số bảng và tần suất nạp thực tế. | Đo p95/p99, RAM đỉnh, IO và chi phí nguồn. Chốt SLO với DBA/owner. Nếu vượt, dừng mở rộng và quay lại phiên bản đã kiểm chứng. | [`01-deployment.yaml:36-42`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/datamind_deploy/k8s/01-deployment.yaml#L36-L42) · [`db_adapters.py:654-735`](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/dq_ew/db_adapters.py#L654-L735) |

#### Quyết định phát hành

Chỉ chuyển từ pilot sang production khi tái hiện đủ hai tình huống Word ở đầu ra người dùng, vượt các kiểm thử P0/P1, có người chịu trách nhiệm và phục hồi được sau sự cố. Một HTTP 200 hoặc một lần CI xanh chưa đủ cho quyết định này.

<a id="kich-ban"></a>

## Phụ lục mới · 55 kịch bản cảnh báo theo 10 nhóm

[Đọc kế hoạch và thứ tự triển khai](README.md) · [Xem bằng chứng cũ](KIEM_CHUNG.md) · [Mở đặc tả UC](../USE_CASE_KIEM_THU_CHUC_NANG.md) · [Xem monitor mẫu](../../dq_ew/monitors.csv)

### Cách đọc và điều kiện chung

Word mục 9 mô tả tám tình huống điển hình ở T22 và tổng số loại theo nhóm ở T23. Bảng T8 nối các metric với mã, đôi khi nhiều mã cùng dùng một metric. **Không có danh sách chuẩn mô tả riêng từng đầu ra của cả 55 loại** trong những bảng này. Các dòng KB dưới đây là thiết kế kiểm thử đề xuất. Mã EW cho biết điểm bắt đầu tìm monitor, không xác nhận quan hệ một-một hay mức hoàn thiện. Cần chủ dữ liệu duyệt cách phân biệt các nhãn dùng chung, đặc biệt VO, DQ, LP và ML.

- 48 mã chi tiết đối chiếu cột `alert_codes`. Bảy dòng ghi **Đề xuất** là ba ca cấu trúc, một ca pipeline, ba ca đặc thù Việt Nam. Chưa gán mã EW mới. Một số ca có thể dùng lại cùng cơ chế. Không tự thêm mã vào cấu hình.
- Tám ca T22.2–9 lần lượt xem KB-01 kèm ETA, KB-07, KB-10, KB-31, KB-25, KB-15 kèm CUSUM, KB-42/43, KB-36/39. Hai tình huống trong mục 1 và hai ví dụ tính toán trong mục 8 được kiểm chứng ở trang 4. Phụ lục này mở rộng phạm vi sang vận hành thật.
- Mỗi ca có hai lượt độc lập, một lượt gây lỗi và một đối chứng. Số liệu ngoài Word, UC hoặc cấu hình là **dữ liệu thử do người lập kế hoạch đặt**, kể cả hạn giả định, không phải ngưỡng sản xuất. Dùng múi giờ Asia/Ho_Chi_Minh, đồng hồ cố định và dữ liệu tổng hợp. Không tạo bản ghi PII thật. Các nhãn “chờ”, “thiếu đầu vào” ở đây mô tả hành vi mong đợi, không quy định enum mới.
- Trừ khi có chỉ dẫn khác, dùng bảng thử Tier 1, đủ 12 kỳ so sánh phù hợp, không bảo trì, tài sản đã xác nhận, kỳ hoàn tất, phiên bản chính sách cố định. Với bài thử thống kê, lấy lịch sử lặp 98, 99, 100, 101, 102, 100 hai lần, nhân cùng hệ số để khớp mốc nền từng ca. Thay bằng lịch sử chuyên biệt khi bài thử nêu rõ. Kiểm tra giá trị, dải, trạng thái, số lần vi phạm liên tiếp và thời điểm đầu tiên đủ điều kiện. Trạng thái FAIL ở monitor không bảo đảm phát thông báo riêng.
- Chụp trạng thái qua điểm đo, đánh giá, sự cố, hàng đợi gửi, xác nhận nhận và báo cáo đích. Đối chứng phải không tạo sự cố sai do tín hiệu đang xét. Chạy lại cùng khóa phải không nhân đôi. Nếu thiếu dữ liệu bắt buộc, nêu lý do và hành động còn chờ. Với tín hiệu thống kê thiếu lịch sử, Q-56 yêu cầu SHADOW không gửi. Quy tắc tĩnh độc lập vẫn theo UC-20/21. Q-57 gắn nhãn theo lineage, vẫn cho công bố báo cáo.
- “Khi nào” là lần sớm nhất có đủ bằng chứng. ETA và dung lượng có thể dự báo trước sự cố. Kiểm tra trùng hay đối soát phát hiện sau khi vi phạm, giá trị sớm nằm ở việc báo trước thời điểm tiêu thụ. Không hứa phát hiện trước khi có dữ liệu quan sát. Mỗi sơ đồ mô tả hành vi đích, chưa phải bằng chứng đã triển khai.

### 1. Độ kịp thời · 4 ca

```mermaid
flowchart TD
  A["Lịch đến hạn kiểm tra"] --> B{"Có batch đang chạy?"}
  B -->|Có| C{"Tiến độ hợp lệ?"}
  C -->|Có| D["Tính ETA và đếm lần trễ"]
  C -->|Không| E["Báo thiếu tín hiệu tiến độ"]
  B -->|Không| F{"Đã có kỳ dự kiến?"}
  F -->|Chưa| G["Đo tuổi dữ liệu và số kỳ thiếu"]
  F -->|Có| H["Kiểm tra độ trễ sự kiện"]
  D --> I{"Đủ điều kiện mở sự cố?"}
  G --> I
  H --> I
  I -->|Có| J["Mở hoặc cập nhật sự cố"]
  I -->|Chưa| K["Tiếp tục theo dõi"]
```

| Ca | Mã / đầu vào | Lỗi dựng thử | Khi nào và đầu ra bắt buộc | Đối chứng |
|---|---|---|---|---|
| KB-01 | FR-01 · MET-05 · K-03 | Không có batch, tuổi lần thành công là 9 giờ, giới hạn thử 6 giờ | Tick lịch kế tiếp phải phát hiện quá hạn dù không có sự kiện mới. Chỉ đúng kỳ trễ | 5 giờ, không báo |
| KB-02 | FR-02 · MET-06 | Hai lần nạp thành công cách 9 giờ, nền cùng khung là 1 giờ | Khi lần sau hoàn tất, báo khoảng cách bất thường. Không lấy lần retry lỗi làm mốc | Chạy lại cùng run, khoảng cách không thay đổi |
| KB-03 | FR-03 · MET-07 | Nạp lúc 04:30 nhưng sự kiện mới nhất là 22:30 hôm trước | Ngay lần thu, đo trễ 6 giờ dù tuổi lần nạp bằng 0. Kiểm tra watermark nguồn | Sự kiện 04:29 chỉ trễ 1 phút |
| KB-04 | FR-04 · MET-08 | Lịch có ba kỳ, chỉ có kỳ đầu và cuối | K-03 chỉ rõ kỳ giữa bị thiếu. Tránh dùng MAX thay kiểm tra đủ kỳ | Lịch không yêu cầu kỳ giữa |

**ETA đang chạy · LW-04, UC-28/52, B19.** Với 126 triệu hàng dự kiến, 01:30 chỉ theo dõi, 02:30 mở một sự cố, 03:30 cập nhật cùng ID. 05:00 còn 82% thì chính báo cáo đích phải hiển thị nhãn. 05:50 hoàn tất, chạy lại báo cáo và xác minh dữ liệu trước khi gỡ theo trạng thái sự cố. Không tự quyết định ai đóng khi Q-59 còn chờ. Thử thêm tốc độ 0, tổng dự kiến 0 và mất heartbeat. Không chia cho 0 hoặc coi thiếu tiến độ là hoàn thành. Tách thời điểm biết trễ khỏi thời điểm giao tin.

### 2. Khối lượng · 5 ca

```mermaid
flowchart TD
  A["Batch phát tín hiệu hoàn tất"] --> B{"Đọc đủ mọi phần?"}
  B -->|Không| C["Hoãn và thử lại, không điền 0"]
  B -->|Có| D["So tổng và danh mục phân đoạn hiệu lực"]
  D --> E{"Thiếu phân đoạn kỳ vọng?"}
  E -->|Có| F["Ghi 0 đúng tỉnh và đánh giá"]
  E -->|Không| G["Kiểm tra tổng và số dòng thay đổi"]
  F --> H["Đối chiếu hạn của báo cáo tỉnh"]
  G --> H
```

| Ca | Mã / đầu vào | Lỗi dựng thử | Khi nào và đầu ra bắt buộc | Đối chứng |
|---|---|---|---|---|
| KB-05 | VO-01 · MET-01 · LW-01 | Nền 100 nghìn, kỳ chốt còn 35 nghìn | Khi hoàn tất, vượt dải dưới, ghi số thiếu và kỳ nguồn | 100 nghìn nằm trong dải |
| KB-06 | VO-02 · MET-01 · LW-01 | Nền 100 nghìn, tăng lên 220 nghìn | Vượt dải trên. Kiểm tra trùng trước khi kết luận nguyên nhân | Ngày nạp bù đã khai báo phải theo lịch loại trừ |
| KB-07 | VO-03 · MET-04 · LW-02 | 04:35 đã đủ batch, Lào Cai 0 trong 7 kỳ, tổng giảm khoảng 1,5% | Ngày 1 nhận biết trước 05:00, monitor tổng không vi phạm. Ngày 2–7 gắn đúng cửa sổ UC-39 | Timeout khi đọc nhóm phải báo lỗi thu. Không tự tạo tỉnh có 0 hàng |
| KB-08 | VO-04 · MET-01 và MET-02 | Nguồn xác nhận ghi 100 nghìn nhưng bảng chỉ tăng 20 nghìn | Khi có hai snapshot cùng phạm vi, so delta và nhật ký ghi. Chỉ áp dụng với bảng append-only | UPSERT hợp lệ chênh 80 nghìn do cập nhật |
| KB-09 | VO-05 · MET-03 | 40 nghìn dòng xóa/cập nhật so với nền 100 | Tại lần thu kế, báo mức thay đổi và khoảng giữa hai mốc. Yêu cầu nhật ký biến động | Bộ đếm bị reset, đánh dấu thiếu cơ sở so sánh |

**Điểm cần giải quyết trước pilot.** UC-53 cần kết quả ngay khi batch đủ, trong khi thống kê có cửa sổ chờ. Phân biệt tín hiệu xác nhận partition hoàn tất với lần thu tạm. Kiểm chứng hai luồng theo UC-14/20. Nếu nguồn chỉ sẵn sàng lúc 05:52 thì ghi trễ 52 phút, không lùi thời gian mô phỏng để đạt mục tiêu. Chỉ dùng quy tắc thiếu phân đoạn sớm khi danh mục, điều kiện đầy đủ và quyền kích hoạt đã được xác nhận.

### 3. Cấu trúc và hợp đồng dữ liệu · 5 ca

```mermaid
flowchart TD
  A["DDL hoặc snapshot định kỳ"] --> B{"Có bản so sánh?"}
  B -->|Chưa| C["Ghi mốc ban đầu"]
  B -->|Có| D{"Khác hợp đồng?"}
  D -->|Không| E["Lưu phiên bản"]
  D -->|Có| F["Ghi cột bị ảnh hưởng và sự cố gốc"]
  F --> G["Tìm null, trường bắt buộc trống và giảm hàng đích"]
  G --> H["Gom theo lineage, giữ bằng chứng từng tín hiệu"]
  F --> I["Đặt lại lịch sử đúng cột bị tác động"]
```

| Ca | Mã / đầu vào | Lỗi dựng thử | Khi nào và đầu ra bắt buộc | Đối chứng |
|---|---|---|---|---|
| KB-10 | SC-01 · MET-09 | Đổi tên cột địa chỉ, job vẫn xanh, cột đích trống | K-02 hoặc snapshot K-03 phát hiện mất/thêm cột. UC-54 có bốn tín hiệu, một sự cố gốc, một thông báo ban đầu | Snapshot đầu tiên chỉ khởi tạo. Không khẳng định rename nếu chỉ biết thêm/xóa |
| KB-11 | SC-02 · MET-09 | Cột tiền đổi kiểu số sang chuỗi | Khi diff, nêu kiểu cũ/mới và đặt lại học cho cột bị đổi theo UC-08 | Cột bên cạnh giữ lịch sử |
| KB-12 | **Đề xuất** · MET-09 | Độ dài mã giảm 20 xuống 8 | Trước batch sau, cảnh báo nguy cơ cắt chuỗi nếu metadata có độ dài. Nếu thiếu, ghi chưa đánh giá | Mở rộng 20 lên 30 được hợp đồng cho phép |
| KB-13 | **Đề xuất** · MET-09 | Trường bắt buộc đổi từ NOT NULL sang nullable | Đối chiếu hợp đồng ngay khi DDL, phát hiện dù chưa có giá trị null | Trường vốn tùy chọn |
| KB-14 | **Đề xuất** · MET-09 và hợp đồng | Bảng xuất dùng danh sách cột cố định có thêm cột trái phép | Khi đổi schema, chỉ rõ điều khoản cấm. Kiểm tra riêng phân loại PII | Thêm cột tùy chọn đã duyệt hợp đồng mở |

### 4. Phân phối · 6 ca

```mermaid
flowchart TD
  A["Điểm đo theo cột hoặc nhóm"] --> B{"Đã chốt và đủ mẫu?"}
  B -->|Chưa| C["Ghi lý do, chờ chốt hoặc SHADOW"]
  B -->|Đủ| D{"Loại tín hiệu?"}
  D -->|Tỷ lệ| E["MAD và CUSUM"]
  D -->|Phân nhóm| F["PSI và kiểm tra nhóm biến mất"]
  D -->|Số| G["So trung tâm và phần đuôi"]
  E --> H["Đánh giá mức lệch và chuỗi vi phạm"]
  F --> H
  G --> H
```

| Ca | Mã / đầu vào | Lỗi dựng thử | Khi nào và đầu ra bắt buộc | Đối chứng |
|---|---|---|---|---|
| KB-15 | DI-01 · MET-10 · LW-06/07 | Null 7,30% so với 2,03%. Lượt khác tăng chậm | Sau chốt, lưu dải và phiên bản sigma. Kiểm riêng MAD và CUSUM theo UC-23/30 | 8/10 không đủ mẫu. 20% tạm rồi 1,90% cuối chỉ học bản chốt |
| KB-16 | DI-02 · MET-11 | Một triệu dòng, distinct giảm từ 900 nghìn xuống 5 | Khi chốt, báo mất đa dạng, kiểm tra giá trị mặc định thay thế | Dao động trong sai số ước lượng, không kết luận trùng khóa |
| KB-17 | DI-03 · MET-12 | Trung bình từ 100 thành 10.000 sau đổi đơn vị | Khi chốt, báo thay đổi thang đo theo cột. Đối soát tổng riêng LW-08 | Quy đổi đúng đơn vị trước so sánh |
| KB-18 | DI-04 · MET-13 · LW-09 | Tỷ trọng 60/30/10 thành 45/35/20 | PSI xấp xỉ 0,12017 theo UC-32, WARN ở cấu hình mẫu. Thử nhóm hiếm 0,5% | Phân phối giữ nguyên có PSI 0 |
| KB-19 | DI-05 · MET-12 | p95 từ 150 lên 900 dù trung bình ổn định | Khi thu profile, báo lệch phần đuôi. Xác nhận dialect tính đúng phân vị | Chỉ MAX tăng do một hàng, p95 giữ nguyên |
| KB-20 | DI-06 · MET-31 | Hai nhóm đầu vào A/B đổi tỷ trọng từ 90/10 sang 10/90 | Sau nhận profile, ghi đóng góp từng nhóm. Tách ca tập nhóm mất giao nhau của B7 | Cùng tỷ lệ với tổng cỡ mẫu khác |

**Phép thử tích lũy LW-07.** Dùng phần dư chuẩn hóa +1,5σ liên tục sau khi đủ nền 56 ngày. Với k = 0,5 và h = 5, tổng dương tăng 1 mỗi kỳ. Kiểm tra đúng mốc bằng 5 và vượt 5 ở kỳ thứ sáu theo UC-30. Một điểm riêng lẻ vẫn nằm trong dải. Kiểm bổ sung tại SHA gốc cho thấy [detect.py:35–45](../../dq_ew/detect.py#L35-L45) dùng điều kiện lớn hơn hoặc bằng và đã bật ở kỳ thứ năm. Xác nhận cách hiểu mốc bằng trước khi đổi, xem [phép thử biên](KIEM_CHUNG.md#cusum). Đối chứng dùng phần dư đổi dấu. Phải ghi rõ cách đặt lại tích lũy và ngày bị loại trừ.

### 5. Quy tắc nghiệp vụ · 8 ca

```mermaid
flowchart TD
  A["Kỳ nguồn và đích"] --> B{"Cùng kỳ và phiên bản?"}
  B -->|Không| C["Chờ đồng bộ"]
  B -->|Có| D["Kiểm tra khóa và tham chiếu"]
  B -->|Có| E["So số hàng, tổng và đối soát"]
  D --> F{"Có chênh lệch?"}
  E --> F
  F -->|Có| G["Ghi bằng chứng tổng hợp theo quy tắc"]
  F -->|Không| H["Lưu kết quả đạt"]
```

| Ca | Mã / đầu vào | Lỗi dựng thử | Khi nào và đầu ra bắt buộc | Đối chứng |
|---|---|---|---|---|
| KB-21 | DQ-01 · MET-10/14 | 12 trường bắt buộc rỗng trong 10.000 dòng | Khi batch đủ, báo 12 vi phạm kể cả khi tỷ lệ thống kê thường thấp | Trường tùy chọn rỗng |
| KB-22 | DQ-02 · MET-14 | Mã thiếu chữ số theo quy tắc đã khai báo | Tại K-01, thống kê số vi phạm theo rule_id. Không đưa mã gốc ra ngoài | Mã đúng định dạng, giữ số 0 đầu |
| KB-23 | DQ-03 · MET-15 | 10.000 hàng, 9.950 khóa khác nhau, không null | Khi chốt, xác nhận 50 dòng dư bằng phép đếm chính xác trước khi kết luận | Cùng khóa ở hai kỳ khác nhau được phép |
| KB-24 | DQ-04 · MET-16 | 30 khóa con không khớp trong 10.000 dòng | Sau khi bảng cha hoàn tất, tỷ lệ 0,3%, liên kết tới nguồn tham chiếu | Cha đến muộn thì chờ, không kết luận mồ côi |
| KB-25 | DQ-05 · MET-14 | Mã thuộc danh mục nhưng ngoài thời hạn nghiệp vụ | Khi có phiên bản từ điển phù hợp, báo số sai hiệu lực | Mã hợp lệ vào ngày phát sinh dù nay đã hết hạn |
| KB-26 | DQ-06 · MET-17 | Nguồn 10.000 hàng, đích 9.900 với phép chuyển một-một | Khi cả hai chốt, ghi đích thiếu 100 và phạm vi đối soát | Bộ lọc hợp lệ loại đúng 100 đã khai báo |
| KB-27 | DQ-07 · MET-17 · LW-08 | Số dòng bằng nhau, tổng nguồn 1 triệu, đích 900 nghìn | Sau chốt, báo thiếu 100 nghìn. Lưu riêng kết quả MAD tổng và so nguồn | Cùng tổng sau chuẩn hóa đơn vị và mức làm tròn đã duyệt |
| KB-28 | DQ-08 · MET-14 | Ngày kết thúc trước ngày bắt đầu | Khi đánh giá cặp trường, đếm lỗi logic riêng với lỗi parse | Hai ngày bằng nhau được hợp đồng cho phép |


### 6. Luồng xử lý · 6 ca

```mermaid
flowchart TD
  A["Job kết thúc"] --> B{"Trạng thái thành công?"}
  B -->|Không| C["Đánh dấu lỗi job gốc"]
  B -->|Có| D{"Đủ số hàng vào và ra?"}
  D -->|Chưa| E["Yêu cầu bổ sung metric theo run"]
  D -->|Có| F{"Join nhiều với một?"}
  F -->|Có| G["Kiểm tra tỷ lệ không vượt 1"]
  F -->|Không| H["So lịch sử cùng loại phép biến đổi"]
  G --> I["Đối soát số hàng và giá trị đích"]
  H --> I
```

| Ca | Mã / đầu vào | Lỗi dựng thử | Khi nào và đầu ra bắt buộc | Đối chứng |
|---|---|---|---|---|
| KB-29 | LP-01 · MET-20 | Job nguồn kết thúc FAILED, các bước sau bỏ qua | Khi có trạng thái cuối, một lỗi gốc và danh sách bước bị ảnh hưởng | Retry thành công cùng run không mở gốc trùng |
| KB-30 | LP-02 · MET-19 · LW-05 | Thời lượng tăng từ 10 lên 40 phút. Lượt khác tăng đều qua nhiều tuần | Sau từng run, tách bất thường đột ngột với xu hướng. Muốn dự báo trước khi xong phải có tiến độ | Hai lịch xử lý ngày thường và cuối tháng có nền riêng |
| KB-31 | LP-03 · MET-18 · LW-10 | Join nhiều-một nhận 10.000, ra 14.000 dù job xanh | Ngay run đầu, tỷ lệ 1,4 vi phạm quy tắc. Kiểm tra trùng khóa phía danh mục và tổng bị nhân | Join nhiều-nhiều hợp lệ có nền 1,4 |
| KB-32 | LP-04 · MET-17 | Bước trung gian làm mất 500 trong 5.000 bản ghi dù job xanh | Sau đối soát cùng run, xác định cạnh đầu tiên chênh lệch. Liên kết với DQ, tránh báo đôi | Cùng kết quả sau khi tính bản ghi loại hợp lệ |
| KB-33 | LP-05 · MET-18 · LW-10 | Bộ lọc thường giữ 95%, nay còn 20% | Khi nhận K-05, so với nền cùng bước. Nếu đầu vào 0 thì ghi lý do chưa đánh giá | Tỷ lệ 95% khi lượng nguồn tăng đôi |
| KB-34 | **Đề xuất** · MET-20 và lineage | Job đích báo thành công nhưng dùng partition nguồn hôm qua | Khi có mã kỳ từng đầu vào, chỉ rõ cạnh sai kỳ trước khi xuất. Thiếu thông tin thì chờ bổ sung | Pipeline có hợp đồng dùng kỳ trước |

### 7. Hạ tầng và vận hành · 6 ca

```mermaid
flowchart TD
  A["Tác vụ giám sát độc lập"] --> B{"Còn heartbeat?"}
  B -->|Không| C["Sự cố collector và tuổi dữ liệu"]
  B -->|Có| D{"Đã vượt giới hạn?"}
  D -->|Có| E["Vi phạm hiện tại"]
  D -->|Chưa| F["Dự báo hạn hoặc dung lượng còn lại"]
  F --> G{"Cần can thiệp sớm?"}
  G -->|Có| H["Báo nhóm vận hành"]
  G -->|Không| I["Cập nhật xu hướng"]
  C --> H
  E --> H
```

| Ca | Mã / đầu vào | Lỗi dựng thử | Khi nào và đầu ra bắt buộc | Đối chứng |
|---|---|---|---|---|
| KB-35 | OP-01 · MET-21 | 80 rollback trong một cửa sổ, nền 2 | Cuối cửa sổ, báo theo nguồn. Xác định bộ đếm tích lũy hay theo khoảng | Reset bộ đếm khi restart không tạo số âm |
| KB-36 | OP-02 · MET-22 · LW-11 | Đã dùng 950/1.000 GB, tăng 10 GB/ngày đều ở cả hai cửa sổ | Mỗi lần thu, dự báo khoảng 5 ngày. Kiểm riêng 1.010 GB đã vượt hạn, kể cả dốc bằng 0 | 950 GB ổn định dưới hạn không dự báo ngày đầy hữu hạn |
| KB-37 | OP-03 · MET-23 | Lag 3.601 giây khi tiến trình vẫn chạy | Lần đo kế tiếp FAIL với mẫu ngưỡng 3.600 và toán tử lớn hơn. Xác minh đơn vị | Đúng 3.600 chưa FAIL theo ngưỡng này, có thể WARN |
| KB-38 | OP-04 · MET-20 | Nhiều job đồng thời lỗi do cùng kết nối | Khi có bằng chứng hạ tầng chung, gom ảnh hưởng, giữ trạng thái từng job | Hai lỗi logic không có quan hệ không được ép chung gốc |
| KB-39 | OP-05 · MET-24 | Còn 2 ngày trước hạn credential | Tick ngày, FAIL theo cấu hình mẫu. Chỉ ghi ID kết nối và số ngày, không ghi bí mật | Sau xoay còn 90 ngày, không báo |
| KB-40 | OP-06 · MET-25 | Dừng collector hẳn, không còn tiến trình tự ghi 0 | Bộ giám sát bên ngoài phát hiện mất nhịp trong cửa sổ quy định, đánh dấu dữ liệu cũ | Một nhịp hợp lệ hoặc bảo trì đã xác nhận, có nhật ký |

### 8. Quản trị và quyền riêng tư · 6 ca

```mermaid
flowchart TD
  A["Quét metadata và quyền"] --> B{"Có dấu hiệu PII?"}
  B -->|Có| C{"Đủ nhãn và đúng vùng?"}
  C -->|Không| D["Ghi số cột và mã quy tắc"]
  C -->|Có| E["Đối chiếu quyền và hoạt động"]
  B -->|Không| E
  E --> F{"Thay đổi ngoài phê duyệt?"}
  F -->|Có| G["Ghi chênh lệch đã khử định danh"]
  F -->|Không| H["Lưu biên bản kiểm tra"]
  D --> I["Kiểm tra nội dung trước khi gửi"]
  G --> I
```

| Ca | Mã / đầu vào | Lỗi dựng thử | Khi nào và đầu ra bắt buộc | Đối chứng |
|---|---|---|---|---|
| KB-41 | GV-01 · MET-26 | Bảng có Tier nhưng mất owner trong catalog | Khi đồng bộ thành công, liệt kê trường thiếu, yêu cầu bổ sung | OM không phản hồi phải ghi lỗi đồng bộ, không xóa owner cũ |
| KB-42 | GV-02 · MET-27 | Có 1 cột nghi PII chưa gắn nhãn | Lần quét kế, ghi số cột và quy tắc. Không đưa mẫu dòng vào AI, audit hoặc kênh gửi | Cột đã gắn đúng nhãn |
| KB-43 | GV-03 · MET-27 | Cột có nhãn nhạy cảm xuất hiện ở vùng sandbox bị cấm | Đối chiếu vùng ở lần quét. Phải phân biệt sai vùng với thiếu nhãn ngay cả khi số cột chưa gắn nhãn bằng 0 | Cùng nhãn ở vùng được duyệt |
| KB-44 | GV-04 · MET-28 | Khối lượng đọc theo user tăng gấp 20 so với cùng giờ trong tuần | K-05, ghi bất thường trên phân đoạn đã băm, không đưa ID gốc vào điểm, log hay payload | Tài khoản dịch vụ có lịch đọc cao tương ứng |
| KB-45 | GV-05 · MET-29 | Có thêm quyền đọc trên tài sản PII cho nhóm ngoài danh sách duyệt | Snapshot kế, giữ bằng chứng thay đổi quyền đã rút gọn. Chờ người có thẩm quyền rà soát | Đổi thứ tự danh sách quyền, không thay tập quyền |
| KB-46 | GV-06 · MET-30 | 12 dòng quá hạn theo quy định thử | K-04, báo số lượng tổng hợp và phiên bản quy định, không tự xóa | Dòng còn trong hạn hoặc có ngoại lệ được phê duyệt |

**Kiểm tra đầu ra chung.** Cắm dấu nhận diện giả vào trường dữ liệu dòng, định danh và mô tả tự do. Tìm dấu đó trong lịch sử AI, log, nội dung gửi thử, thông báo lỗi, webhook, Kafka, email và payload LLM giả lập. Không còn dấu thô. Người dùng khác domain không đọc được bằng chứng ngoài phạm vi. Không được coi việc ghi tệp cục bộ là xác nhận giao tin.

### 9. Dữ liệu đầu vào mô hình · 3 ca

```mermaid
flowchart TD
  A["Nhận profile đặc trưng"] --> B{"Khớp phiên bản và đủ mẫu?"}
  B -->|Không| C["Ghi thiếu cơ sở so sánh"]
  B -->|Có| D["So cơ cấu, nhóm mới và trung bình"]
  D --> E{"Vượt ngưỡng theo feature?"}
  E -->|Không| F["Theo dõi"]
  E -->|Có| G["Báo drift và yêu cầu đánh giá tác động"]
  G --> H["Đo riêng chất lượng dự báo khi có nhãn"]
```

| Ca | Mã / đầu vào | Lỗi dựng thử | Khi nào và đầu ra bắt buộc | Đối chứng |
|---|---|---|---|---|
| KB-47 | ML-01 · MET-31 | Cùng phiên bản, tỷ trọng nhóm tuổi 80/20 thành 20/80 | Khi nhận profile K-05, PSI vượt ngưỡng mẫu. Báo drift đầu vào, chưa kết luận giảm độ chính xác | Tỷ trọng giữ nguyên |
| KB-48 | ML-02 · MET-31 | Nhóm mới chưa có trong từ điển chiếm 25% | Trước suy luận nếu có profile, ghi tỷ lệ ngoài từ điển trước bước gộp nhóm hiếm. Cần từ điển có phiên bản | Nhóm mới đã thuộc phiên bản đã phê duyệt |
| KB-49 | ML-03 · MET-31 | Trung bình đặc trưng liên tục từ 100 xuống 10 | Sau tổng hợp, so nền cùng kỳ và đúng phiên bản. Lưu cỡ mẫu | Hai phân vùng có cỡ mẫu khác nhau, gộp theo trọng số đúng |

**Ranh giới ML.** Ba ca trên kiểm tra dữ liệu đưa vào mô hình nghiệp vụ. Bốn thành phần ML nội bộ của engine có bài kiểm tra riêng theo UC-46–48. Khi chạy lại lịch sử, mỗi thời điểm chỉ được thấy nhãn có sẵn trước thời điểm đó. So cùng dữ liệu với mô hình thống kê, tắt kích hoạt tự động khi thiếu bằng chứng, giữ P1 ở cả nhánh mở và nhánh gộp.

### 10. Đặc thù Việt Nam · 6 ca

```mermaid
flowchart TD
  A["Chọn quy tắc Việt Nam"] --> B{"Cần danh mục theo ngày?"}
  B -->|Có| C{"Đủ phiên bản hiệu lực?"}
  C -->|Chưa| D["Báo thiếu tham chiếu"]
  C -->|Có| E["Tra mã theo ngày phát sinh"]
  B -->|Không| F["Kiểm tra định dạng và bảng mã"]
  E --> G["Đếm lỗi theo loại, giữ dữ liệu ở nguồn"]
  F --> G
  G --> H["Steward kiểm tra và xác nhận sau nạp lại"]
```

| Ca | Mã / đầu vào | Lỗi dựng thử | Khi nào và đầu ra bắt buộc | Đối chứng |
|---|---|---|---|---|
| KB-50 | VN-DVHC · MET-14/16 | Dùng mã đơn vị cũ sau mốc thay đổi danh mục | Sau batch, báo mã hết hiệu lực theo ngày phát sinh. Tách lỗi không có mã với mã đã hết hạn | Cùng mã ở ngày trước thay đổi |
| KB-51 | VN-CCCD · MET-14 | Trường thử có 11 chữ số hoặc lẫn ký tự | Khi áp quy tắc đúng 12 chữ số, chỉ trả số vi phạm. Không suy luận danh tính | Chuỗi thử 12 chữ số có số 0 đầu, chỉ đạt định dạng |
| KB-52 | VN-UNICODE · MET-14 | Văn bản có ký tự thay thế do giải mã lỗi | Khi quét tại nguồn, báo số trường hỏng theo cột | Chuỗi tiếng Việt hợp lệ ở NFC và NFD theo hợp đồng |
| KB-53 | **Đề xuất** · MET-14 | Tệp khai báo Unicode nhưng có đoạn mã cũ TCVN3 | Khi có bộ mẫu đã xác nhận, cảnh báo nghi bảng mã cũ. Không tự chuyển mã | Tên riêng có dấu hợp lệ và văn bản đa ngôn ngữ |
| KB-54 | **Đề xuất** · MET-14 | Mã đơn vị mất số 0 đầu do ép kiểu số | Đối chiếu chiều dài quy định và danh mục tại ngày dữ liệu. Đếm riêng lỗi mất định dạng | Mã dạng chuỗi còn nguyên số 0 |
| KB-55 | **Đề xuất** · MET-14/16 | Mã xã và tỉnh đều hợp lệ nhưng không thuộc nhau tại ngày phát sinh | Kiểm tra quan hệ bằng danh mục đúng cấp và phiên bản. Ghi số cặp sai | Quan hệ hợp lệ sau ngày thay đổi địa giới |

### Từ cảnh báo đến người nhận · ca xuyên suốt

```mermaid
sequenceDiagram
  participant E as Engine
  participant I as Sự cố
  participant N as Hàng đợi gửi
  participant R as Báo cáo
  participant O as Người trực
  E->>I: Phát hiện P2 theo bảng và kỳ
  I->>N: Ghi giao dịch thông báo P2
  E->>I: Tín hiệu mới nâng cùng sự cố lên P1
  I->>N: Ghi một thông báo nâng mức
  I->>R: Gắn nhãn trên đích bị ảnh hưởng
  alt Kênh xác nhận
    N->>O: Giao P1 với mã chống lặp
    O-->>N: Xác nhận nhận qua kênh
  else Hết lượt gửi
    N-->>I: Ghi hết lượt và báo tình trạng kênh
  end
  O->>I: Tiếp nhận và xử lý có danh tính
  O->>I: Ghi nguyên nhân và lý do đóng
  I->>R: Kiểm tra còn P1 liên quan trước khi gỡ nhãn
```

Xác nhận của kênh và thao tác tiếp nhận của người trực là hai sự kiện riêng. Phải thử cả tình huống không ai tiếp nhận sau khi kênh báo đã giao.

| Phép thử | Bằng chứng bắt buộc |
|---|---|
| Cùng kỳ, cùng lỗi, hai worker, crash trước và sau commit | Không có nửa bộ metric, không trùng gốc. Ghi khóa chống lặp theo nguồn, tài sản, kỳ, phiên bản, thao tác và đích phù hợp. Nếu kênh không hỗ trợ chống lặp, ghi rõ giới hạn và cách đối soát khi mất phản hồi |
| P2 lên P1, hai đích có quan hệ, một đích ngoài lineage | Một sự kiện nâng ưu tiên. Hai đích liên quan có nhãn, đích còn lại giữ nguyên. Đóng một trong hai P1 chưa được gỡ nhãn nếu còn P1 liên quan |
| P1 mở 05:52 theo UC-55 | 06:22 chưa quá hạn, 06:23 quá hạn, 06:53 chuyển cấp, tiếp nhận 07:00, 07:05 hết quá hạn tiếp nhận, 09:52 chưa quá hạn xử lý, 09:53 quá hạn xử lý. Kiểm tra API với DB không đổi giữa các lần đọc |
| P3, P4 và bảng Tier 4 | Dùng giờ và ngày mẫu của Q-58. Kiểm bản tin ngày, P4 chỉ dashboard, báo cáo tuần theo Tier 4, khởi động lại không gửi lặp. Không tự chọn người nhận |
| Thất bại kênh, Q-58 chưa duyệt | Đọc max_attempts từ policy. Chạy với 1 và 3, thêm một chu kỳ xác nhận không gửi nữa. Kênh dự phòng null không được bịa người nhận hoặc ghi giao thành công |
| Lễ, nghỉ bù, nạp bù, bảo trì, thay đổi schema | Kiểm ranh giới vào/ra cửa sổ. Điểm loại trừ không lọt vào học, bản cuối được đánh giá lại đúng một lần. Chỉ đặt lại nền cho cột liên quan |
| Không có sự cố chủ động tiêm | Chạy lại seed 42 và 17 với inject=none. Điều tra từng P1, lưu căn cứ kết luận. Không hạ ngưỡng tùy tiện để làm đẹp kết quả |
| Lỗi ngoài khả năng thống kê | Giá trị sai nhưng hợp lệ, nguồn sai ổn định và chỉ tiêu đổi nghĩa vẫn có thể qua kiểm tra. Yêu cầu nguồn độc lập, quy tắc đối soát hoặc hợp đồng mới, theo Word P168–171 |

**Cách đo.** Lưu thời điểm phát sinh đầu tiên có chứng cứ, điểm quan sát đầu tiên, phát hiện, mở sự cố, xác nhận giao, nhãn xuất hiện, tiếp nhận và khắc phục. Độ trễ phát hiện = thời điểm phát hiện trừ thời điểm phát sinh. Khoảng báo trước = hạn sử dụng trừ thời điểm đúng người nhận hoặc nhãn hiển thị, báo riêng hai giá trị. Nếu thiếu mốc, để trống và nêu lý do. Một nhãn xuất hiện sau hạn là phát hiện muộn kể cả khi phép tính đúng.

[Trở về kế hoạch](README.md) · [Bắt đầu với Antigravity](PROMPT_ANTIGRAVITY.md)
