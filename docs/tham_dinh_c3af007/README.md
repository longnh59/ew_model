# Kế hoạch điều chỉnh hệ thống cảnh báo sớm

**Quyết định đề xuất** · Tiếp tục demo cô lập. Chỉ mở pilot có người giám sát sau khi qua P0 trên DEV. Chưa cho phép dùng kết quả để tự động ra quyết định phát hành dữ liệu. Phạm vi của nhánh tài liệu là đánh giá, thiết kế kiểm thử và hướng dẫn thực hiện. Các ô nghiệm thu dưới đây còn mở.

| Đọc để làm gì | Tài liệu |
|---|---|
| Xem nhận định và từng dòng mã tại [c3af007](https://github.com/longnh59/ew_model/commit/c3af007f50bc1325d8e3875dcf20f8410c470398) | [Báo cáo chuyển từ PDF](THAM_DINH_c3af007.md) · [F01–F38](THAM_DINH_c3af007.md#trang-5) · [Ma trận UC](THAM_DINH_c3af007.md#trang-13) |
| Dựng lại các tình huống, đối chứng và luồng tiếp nhận | [Phụ lục mở rộng với 55 kịch bản và 11 sơ đồ](THAM_DINH_c3af007.md#kich-ban) |
| Tra B1–B29, H1–H3 và ví dụ biên CUSUM | [Nhật ký chọn lọc](KIEM_CHUNG.md) |
| Giao việc cho các agent | [Prompt Antigravity](PROMPT_ANTIGRAVITY.md) |

## 1. Mức cần đạt

1. Cảnh báo sớm phải đến được người sử dụng hoặc xuất hiện trên báo cáo liên quan trước hạn. Cần ghi rõ đường nào đã xác minh. Kiểm riêng trường hợp thuật toán phát hiện kịp nhưng kênh giao trễ.
2. Không mất kết quả cuối kỳ, không bỏ sót P1 khi tăng mức, không nhân đôi sự cố khi retry. Mọi kết luận đạt phải nối được với đầu vào, phiên bản cấu hình, test và bằng chứng đầu ra.
3. Tách năm loại bằng chứng gồm mã đã đọc, unit test, tích hợp cục bộ, đầu cuối trên DEV và nghiệm thu có chủ dữ liệu. Chỉ dùng trạng thái cao nhất thực sự đạt. Một test mock không xác nhận dịch vụ thật.
4. Dữ liệu thử phải tổng hợp hoặc đã được cho phép và khử định danh. Các owner, ngưỡng hay kênh chờ quyết định vẫn để trống theo RN-11. Không đưa thông tin đăng nhập, ảnh dữ liệu thật, DB hay log thô vào Git.

### Quy tắc khi có xung đột

Áp dụng [AGENTS](../../AGENTS.md), [đặc tả UC, mục 5 và RN](../USE_CASE_KIEM_THU_CHUC_NANG.md), [kế hoạch POL](../KE_HOACH_AP_DUNG_CHINH_SACH_VAN_HANH.md), [đặc tả đầu vào](../DAC_TA_DAU_VAO_THU_METRIC.md), [IAM](../KE_HOACH_DINH_DANH_PHAN_QUYEN.md) và [Datamind](../KE_HOACH_KET_NOI_DATAMIND.md). Word là nguồn nghiệp vụ ban đầu. Khi có quyết định xác nhận sau đó như Q-56/57, dùng quyết định đó. Nếu một bài thử đề xuất khác với đặc tả đã duyệt, giữ yêu cầu đã duyệt và ghi xung đột. Các mã KB là mã của phụ lục, không thay thế UC hoặc mã cảnh báo.

## 2. Thứ tự và phụ thuộc

```mermaid
flowchart TD
  A["P0.1 Tái hiện, dữ liệu thử, ghi phiên bản"] --> B["P0.2 Đúng kỳ và độ tin cậy tín hiệu"]
  A --> C["P0.4 Danh tính, dữ liệu và cấu hình"]
  B --> D["P0.3 Sự cố, giao nhận và nhãn"]
  C --> D
  C --> E["P0.5 Chuẩn bị máy chủ DEV"]
  D --> F["Kiểm thử đầu cuối trên DEV"]
  E --> F
  F -->|Thiếu bằng chứng| G["Giữ demo, ghi nguyên nhân"]
  F -->|Đủ P0| H["Pilot có người giám sát"]
  H --> I["P1 Phục hồi, quyền, tải và hiệu quả"]
  I --> J{"Đủ điều kiện phát hành?"}
  J -->|Có phê duyệt| K["Phát hành có giám sát"]
  J -->|Chưa| G
  K --> L["P2 Tối ưu theo số đo"]
```

**Ước lượng** theo ngày công từ trang 25 của báo cáo. Đây là chi phí kỹ thuật dự kiến, chưa tính thời gian phê duyệt, cấp hạ tầng, dữ liệu lịch sử và công chờ nhà cung cấp. P0 có 18–34 ngày công, P1 có 30–61, P2 có 8–20. Phải ước lượng lại khi chốt nguồn, dialect và bảy tình huống đề xuất. Không coi các con số này là SLA hoặc lịch cam kết.

| Gói · vai trò | Phát hiện chính | Việc phải bàn giao | Tiêu chí xác nhận và bằng chứng | Công / rủi ro |
|---|---|---|---|---|
| P0.1 · QA | Toàn bộ làm mốc | Chốt SHA, kiểm tra 3 suite. Lập ma trận 55 UC theo từng O, 55 KB tách riêng. Phân B1–29 thành hồi quy, đối chứng và phép đo | Lưu kết quả trước sửa, ca tái hiện tự động đầu tiên cho B2, B5, B21 và H1. Không ép phép đo thời gian thành assert phụ thuộc máy | 1–2 / thấp |
| P0.2 · Engine và Data | F03, F06, F07, F10, F22, F25 | UC-14/18–21, Q-56, K-03 độc lập với batch. Phân biệt chờ và chốt, cập nhật muộn, nguồn ngừng, metadata-only. Bảo vệ mẫu số, ETA, hạn dung lượng | Replay trước và sau chốt, chạy lại và restart. B2 có kết quả cuối đúng một lần. B1, B10, B12, B13, KB-04/07/15/36 qua cả đối chứng | 5–9 / cao |
| P0.3 · Incident và Ops | F02, F04, F08, F09, F18 | UC-37–44/55, giao dịch nâng ưu tiên và ghi hàng đợi. Phân biệt đã xếp hàng, đã giao và thất bại. Nối Q-57 tới báo cáo thật | B4/5/6/21, P1 nhiều gốc, đúng phút, thử hết lượt và restart, xác nhận nhận ở kênh thử, ảnh hoặc bản xuất báo cáo đích và đích ngoài lineage | 4–7 / cao |
| P0.4 · IAM và Steward | F12–17, F23, F30 | Định danh người và máy cho đọc/ghi. Tách domain, chống lộ kết quả dòng, kiểm soát đích ngoài. Chặn vòng quan hệ, kiểm Tier 4 nhánh, xác nhận, override, lịch xét lại và cấu hình không đầy đủ | Hai danh tính khác domain, sai quyền bị từ chối, audit đúng actor. KB-41–46, B9/17/18. Mốc xét Tier 90 ngày là mẫu. AI dry-run mặc định, lỗi bước không ghi hoàn tất toàn bộ | 4–8 / cao |
| P0.5 · Platform | F01, F05, F11, F24 | Dùng một nguồn DEV được duyệt. Tách đường thu thật khỏi dữ liệu lab. Xác thực DAG, một writer, ổ bền, khóa liên tiến trình, tính nguyên tử theo tài sản/kỳ | H1 với lab tắt và DB trống, thu lần đầu, B8 không lưu dở, kiểm tra hai worker và khôi phục trạng thái. Đủ UC-52/53/54 trên một luồng thử | 4–8 / cao |
| P1.1 · Platform và DBA | Mở rộng F01/05/11/24 | K-01–06, queue bền, SP-2–8 theo nguồn đã duyệt. Runtime PostgreSQL, di trú có phiên bản, quay lui | UC-16 nạp bù đúng một lần, dừng giữa kỳ chạy tiếp. Khôi phục sang DB khác, đối chiếu số bản ghi và ID, failover không nhân đôi. Thử từng dialect dự kiến phát hành | 12–25 / cao |
| P1.2 · IAM và SRE | Mở rộng F12–15/18/30 | SSO, quyền theo tài sản, audit, giám sát độc lập, kênh dự phòng đã duyệt, diễn tập mất pod, mất kết nối và mất ACK | Bằng chứng giao thử trên từng kênh, KB-35–46. Khôi phục trong RTO/RPO đã duyệt. Chưa có giá trị thì ghi chờ, không nghiệm thu | 8–16 / cao |
| P1.3 · ML và QA | F19–21, F26–28 | Chia theo thời gian và nhóm tài sản. Cô lập nhãn tương lai. So thống kê với từng thành phần ML, đo cảnh báo sai theo ca trực | Chạy seed 17/42 có và không tiêm lỗi, replay lịch sử đã duyệt. Báo precision, recall từng đợt, độ trễ, P1 sai và ca bỏ sót theo Tier. Thiếu lợi ích đo được thì giữ SHADOW | 6–12 / vừa |
| P1.4 · QA và UX | F31–34, F36–37 | Đóng connection, CI 3.11/3.13. Kiểm tra DAG, ảnh chạy, migration, 2 chủ đề, bàn phím, màn 1280/1440, cập nhật runbook và Phụ lục A | Không còn cảnh báo DB chưa đóng. Có log console/network và ảnh đã khử dữ liệu. Người trực đi từ ô Grid đến gốc/con, nhận, duyệt, đóng, tra audit và khôi phục cấu hình | 4–8 / vừa |
| P2 · Hiệu năng | F29, F35, F38 | Đo trước khi tách logic Tier và scheduler, giới hạn replay, giảm đọc toàn kho, tham số hóa ngưỡng có nguồn | Đường chuẩn cùng dữ liệu, phần cứng và tải. Báo p95/p99, RAM đỉnh, số truy vấn, mức sử dụng nguồn, sai khác đầu ra. Không nhận thay đổi làm sai kết quả | 8–20 / vừa |

## 3. Các ca quyết định cho pilot

| Ca | Dữ liệu và cách kiểm | Kết quả cần nhìn thấy |
|---|---|---|
| Trễ giữa batch | UC-28/52, có tín hiệu tiến độ dù mọi job xanh | Mở 02:30, cùng ID lúc 03:30, nhãn đúng đích lúc 05:00 và quy trình xác nhận sau khi chạy lại |
| Mất một tỉnh | UC-26/53, 7 kỳ, batch đủ lúc 04:35, thử thêm timeout và trường hợp dữ liệu về muộn | Ngày đầu có bằng chứng trước 05:00, không báo nhầm tổng, không biến lỗi nguồn thành 0. Nếu tín hiệu chuẩn về muộn, ghi nhận chưa đạt |
| Đổi tên cột | UC-08/54, thử DDL đến trước và đến sau chỉ số null | Bốn tín hiệu, một gốc, một thông báo ban đầu và lịch sử học đúng cột. Không gộp lỗi độc lập |
| Tăng P1 | UC-40/42/43/55, hai worker, mất ACK, hai P1 cùng tác động một đích | Nâng mức giao đúng một sự kiện logic. Kiểm tra nhãn trên báo cáo thật kể cả khi đóng một P1. Hệ thống vẫn cho công bố |
| Lỗi máy chủ | K-03 không có batch, timeout sau truy vấn đầu, thay pod khi còn việc chờ | Số liệu không dở dang, phân biệt tiến trình sống với đủ điều kiện thu. Không mất lịch sử, không sinh job giả, có chỉ báo kênh lỗi |

## 4. Runbook triển khai có kiểm soát

| Bước | Thực hiện | Điều kiện dừng hoặc quay lui |
|---|---|---|
| 1. Xác định phạm vi | Ghi phiên bản ảnh, SHA, cấu hình không bí mật, tài sản, chủ dữ liệu, cửa sổ thử, giới hạn nguồn, người quyết định dừng. Lấy định danh máy và secrets từ nền tảng | Chưa duyệt môi trường, danh tính hoặc nguồn thì chỉ chạy local với fixture |
| 2. Máy demo | Python 3.11+, SQLite, một tiến trình ghi, web loopback, dữ liệu giả, tắt gửi ngoài. Tách hoàn toàn khỏi namespace thật | Dừng nếu cấu hình trỏ tới nguồn hoặc kênh thật |
| 3. Máy chủ DEV | Tắt lab, chỉ cho phép truy cập qua gateway xác thực. Chạy một replica có volume bền, nguồn chỉ đọc, giới hạn truy vấn, cấu hình TLS và danh sách đích. Cho phép health không nhạy cảm, kiểm tra readiness riêng | Không bật lab để né lỗi DAG. Khi chưa thể thu, ghi lý do phụ thuộc, không báo sẵn sàng |
| 4. Chạy thử | Thử lịch và sự kiện, heartbeat độc lập, ghi thời gian theo run_id, hàng đợi giao nhận, P1 chưa nhận, lỗi nguồn và tuổi điểm cuối. Chạy các ca tại mục 3 | Dừng lịch thử khi quá tải, rò dữ liệu, mất sự cố, nhãn sai hoặc gửi ngoài phạm vi. Bảo toàn trạng thái chờ, ghi bằng chứng rút gọn |
| 5. Di trú và khôi phục | Sao lưu mã hóa, thử phục hồi tách biệt trước khi đổi schema. Đo thời gian mất dịch vụ và lượng dữ liệu mất. Xác minh writer duy nhất trước mở nhiều replica | Cô lập writer, dừng phát tin, đối chiếu outbox và biên nhận trước chạy tiếp. Dùng bản ứng dụng tương thích schema, chỉ khôi phục DB theo phương án đã duyệt |
| 6. Phát hành | Triển khai theo nhóm tài sản nhỏ sau duyệt. So cùng kỳ với hệ thống hiện tại, kiểm soát chi phí đọc, giao ca kèm runbook và cách dừng | Chưa có số đo tải sát thực tế, RPO/RTO, kênh, IAM, phương án phục hồi hay người duyệt thì chưa lên PROD |

## 5. Chốt kết quả từng vòng

Dùng mẫu dưới cho từng dòng. Kèm log rút gọn, kết quả âm, liên kết commit, trường hợp còn thiếu, độ rủi ro và cách quay lui. Không cập nhật trạng thái chỉ dựa trên số lượng test.

| ID và đầu ra | Phiên bản và môi trường | Ca dương / đối chứng | Mong đợi / thực tế | Test, file và bằng chứng | Trạng thái | Quyết định còn thiếu |
|---|---|---|---|---|---|---|
| UC-20.O2, F03, B2 | Điền SHA và policy lúc chạy | 06:00 và 08:00, thêm lần replay | Phải có đánh giá cuối đúng một lần | Điền test và trích trạng thái DB | Chưa chạy trên bản sửa | Ghi nếu có |

**Các quyết định chưa được ủy quyền.** Xem [bảng Q](THAM_DINH_c3af007.md#trang-19). Q-43/44/55/58 là cấu hình mẫu. Q-59–61 và các giá trị thiếu phải chờ chủ thể. Phạm vi của bảy ca đề xuất, chủ sở hữu kênh, ngưỡng phát hành, thời gian phục hồi, giới hạn tải và thẩm quyền đưa lên PROD đều chưa xác định nếu chưa có quyết định bằng văn bản. Ghi yêu cầu cần chốt và tác động, vẫn hoàn thành phần độc lập. Không tạo ra phê duyệt thay cho chủ dữ liệu.
