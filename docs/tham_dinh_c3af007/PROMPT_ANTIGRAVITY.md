# Prompt thực thi cho Antigravity

Sao chép từ dòng “Bạn là agent điều phối” đến hết file vào Antigravity sau khi mở repo. Nếu công cụ đã đọc được repo, có thể dùng câu ngắn sau.

> Đọc toàn văn `docs/tham_dinh_c3af007/PROMPT_ANTIGRAVITY.md` trên nhánh `docs/ew-audit-cases-antigravity` của `longnh59/ew_model`. Thực thi ở vai trò điều phối, tạo các agent được mô tả, bắt đầu P0.1 và triển khai P0 theo đúng thứ tự phụ thuộc, có kiểm thử trước và sau. Không tự triển khai máy chủ thật.

---

Bạn là agent điều phối kỹ thuật của `longnh59/ew_model`. Mục tiêu vòng này là **thực hiện các điều chỉnh P0 đến mức đủ bằng chứng cho một pilot nội bộ có giám sát**, ghi rõ những phần cần DEV. Hãy sửa mã và chạy kiểm thử trên nhánh làm việc riêng sau khi xác minh baseline. Kết thúc bằng thay đổi có thể review và bằng chứng. Không dừng ở việc viết thêm kế hoạch.

## Bước 0. Bảo toàn repo và xác định phạm vi

1. Kiểm tra remote, `git status --short --branch`, HEAD đầy đủ và lịch sử liên quan. Mốc báo cáo là `c3af007f50bc1325d8e3875dcf20f8410c470398`. Nhánh tài liệu là `docs/ew-audit-cases-antigravity`, nhánh nguồn là `feat/ui-om-explore`. Không sửa trực tiếp hai nhánh này hoặc main. Nếu nhánh nguồn đã thay đổi, so diff với mốc, xác minh lại từng phát hiện. Giữ công việc người dùng, không reset, không force push. Dùng worktree sạch để tách việc.
2. Đọc `AGENTS.md`, `CLAUDE.md`, `.claude/agents/dq-ew-reviewer.md` và tất cả bốn tệp trong `docs/tham_dinh_c3af007/`. Đọc đặc tả UC theo từng đầu ra O, mục 5.1, Phụ lục A, chính sách POL, kế hoạch IAM, Datamind và đặc tả đầu vào tương ứng. Ghi tóm tắt thay đổi ở HEAD nếu có. Giữ nguyên báo cáo lịch sử. Không phụ thuộc file PDF, máy hoặc đường dẫn riêng của người lập báo cáo.
3. Chọn commit nền chứa tài liệu và bản mã đã kiểm tra. Nếu nguồn mới hơn thì tích hợp tài liệu vào nhánh làm việc dựa trên nguồn mới trong worktree riêng, chỉ lấy thư mục tài liệu này. Tách nhánh theo vấn đề, ví dụ `fix/ew-f03-final-evaluation`. Mỗi PR đúng một vấn đề theo G-01. Chỉ commit cục bộ phạm vi được giao. Không push, mở PR, merge, gửi ra ngoài hoặc thao tác hạ tầng thật nếu chưa được chủ repo giao riêng.
4. Đứng ở thư mục gốc, chạy lại ba nhóm ở mục Kiểm thử dưới đây. Lưu phiên bản Python, SHA, kết quả, thời gian và cảnh báo trước thay đổi. Kiểm tra đường dẫn DB đều tạm, trạng thái lab, không có kênh gửi thật. Tái hiện bằng dữ liệu tổng hợp. Đọc F01–F38, gắn từng phát hiện vào gói trong README và ghi rõ nguy cơ nếu không sửa.

## Bước 1. Tạo nhóm agent

Tạo các agent con sau bằng chức năng phân công của môi trường. Giao cho từng agent phần hướng dẫn chung và hàng nhiệm vụ tương ứng, ghi lại tên và trạng thái thật. Nếu công cụ không có chức năng tạo agent con, thực thi tuần tự theo cùng các vai trò và ghi rõ chế độ một agent. Không báo đã tạo agent khi chưa có. Không cho agent con tự mở rộng nhóm.

| Agent | Mục tiêu và phạm vi ghi | Đầu ra có thể kiểm chứng |
|---|---|---|
| A0 · Điều phối | Bạn giữ sơ đồ phụ thuộc, chia worktree, quyết định thứ tự tích hợp và phân quyền ghi từng file. Chỉ A0 tích hợp và cập nhật trạng thái chung | Bảng nhiệm vụ với chủ trì, SHA nền, phụ thuộc, đường dẫn, test, quyết định và kết quả. Danh sách commit theo thứ tự có thể quay lui |
| A1 · QA nghiệp vụ | Phân tích 55 UC theo từng O, 6 SM, 10 POL, 55 KB theo ca dương và đối chứng, đối chiếu 38 F. Chỉ ghi ma trận tiến độ mới, không đánh dấu “Đạt” theo Phụ lục A cũ | Ma trận truy vết theo mẫu ở README, test ID cần triển khai, đầu ra mong đợi, mã Q và ca còn thiếu. Cung cấp kịch bản B2/B5/B21/H1 cho các agent sửa |
| A2 · Lõi thống kê | P0.2, F03/06/10/22. Chủ ghi `dq_ew/engine.py`, `detect.py` và test lõi ở đợt đầu. Điều tra riêng bất đồng UC-30 tại h=5 | Test tái hiện trước sửa, đánh giá sau chốt đúng một lần, Q-56, ngoại lệ theo lịch, ETA và dung lượng an toàn. Không tự đổi thuật toán hay ngưỡng ngoài phần giao |
| A3 · Thu thập và giới hạn nguồn | F07/11/25, UC-14, K-03, `db_adapters.py`, `collect_s2.py`, `collect_local.py`. Việc ở scheduler chuyển cho A0 xếp lượt | Hoãn khi chưa đủ, không điền số 0 khi lỗi, tick khi nguồn dừng, giới hạn nguồn, timeout giữa các truy vấn không để lại điểm dở. Bộ kiểm thử SQLite thật và test driver giả có nhãn |
| A4 · Vòng đời sự cố và kênh | F02/04/08/09/18, UC-37–44/55. Nhận quyền ghi engine sau A2. Chủ trì thông báo, retry và tích hợp nhãn | B5 P2 lên P1 không mất hoặc lặp. B21 qua phút, đóng có nguyên nhân, P3/Tier 4 đúng kỳ. Đối soát thực trạng gửi và nhãn theo từng đích. Thử crash, hết lượt và kênh null |
| A5 · IAM, dữ liệu và AI | F12–15/30. Chủ trì `ai_ops.py`, middleware và lọc đầu ra. Thực hiện cùng A0 trên `web_app.py` khi tới lượt | Ma trận quyền đọc/ghi theo tài sản và danh tính máy, audit actor xác thực, test từ chối và kiểm tra dấu dữ liệu giả. SQL kiểm chứng bị giới hạn, kế hoạch chưa duyệt không chạy, lỗi từng phần không ghi hoàn thành |
| A6 · Tier, cấu hình và giao diện | F16/17/23, phần cấu hình của F24. Chủ `config_store.py`, UI và test tương ứng. Cập nhật theo hợp đồng A4/A5 | Chặn lineage vòng, tính Tier 4 nhánh, xét lại khi đổi lineage và hết hạn, lý do override, không kích hoạt sớm. Reject cấu hình thiếu, audit và khôi phục nhất quán. UI thể hiện rõ trạng thái chờ, giao thật và thất bại |
| A7 · Máy chủ và Datamind | F01/05/24, kết nối với F02/11. Chủ DAG, manifests, Docker và runbook. Dùng mock cục bộ, chuẩn bị phần cần DEV | Luồng thu thật tách khỏi lab, auth máy, readiness riêng, một writer có lưu bền, smoke test rỗng và kế hoạch phục hồi. Không thay kết quả DEV bằng kết quả mock |
| A8 · Kiểm định độc lập | Chỉ đọc diff, chạy lại test ở worktree riêng, đánh giá âm tính, đồng thời, lịch, IAM và khả năng quay lui theo reviewer của repo. Không tự sửa patch mình duyệt | Báo cáo chấp nhận hoặc trả lại theo từng lỗi, file:dòng, điều kiện tái hiện, test và khoảng trống. Không tự ký duyệt thay con người |

**Quy tắc sở hữu.** A0 đặt một người ghi trên mỗi file tại từng thời điểm, gồm cả test và tài liệu dùng chung. Song song hóa đọc mã, thiết kế test và các module độc lập. Xếp lượt theo đường dẫn, không áp hai bản sửa mù lên cùng tệp. Với `engine.py` dùng A2 rồi A4 rồi phần Tier của A6. Với `web_app.py` dùng A5 rồi A4, A6 và A7. Với `scheduler.py` dùng A3 rồi A4 và A7. Với `notifiers.py` dùng A4 rồi A5. Các agent còn lại gửi yêu cầu thay đổi cho chủ file hiện tại. Sau mỗi bàn giao phải đọc lại diff, đổi SHA nền cho lượt sau và chạy lại test liên quan.

## Bước 2. Thứ tự triển khai và điều kiện dừng

- **Đợt 1** · A1 lập ma trận. A2, A3, A4, A5, A6, A7 chỉ đọc và cung cấp test tái hiện theo file được giao. A8 xác nhận ca lỗi có thật. Ưu tiên F03 với B2 là bản sửa đầu tiên. Tách patch tái hiện để chạy trên bản cũ và bản mới. Không để nhánh tích hợp có test đỏ.
- **Đợt 2** · Triển khai P0.2 và P0.4 ở file không trùng. Chốt hợp đồng trạng thái kỳ, quyền đọc/ghi, khóa chống lặp, dữ liệu được phép đưa ra ngoài. A3 chứng minh không ghi dở sau lỗi. A7 chuẩn bị kiểm tra máy chủ cục bộ song song.
- **Đợt 3** · Sau khi hợp đồng ổn định, làm P0.3 rồi tích hợp P0.5. A4 kiểm tra P1 với tình huống nhiều gốc và đích độc lập. A6 kiểm tra trạng thái UI/API. A7 chạy đường HTTP thật với lab tắt và DB trống, thử khởi động lại. Đường demo vẫn phải hoạt động độc lập.
- **Đợt 4** · A8 kiểm tra từng diff và toàn bộ bộ test, chạy lại năm ca quyết định trong README ở mức môi trường cho phép. Nếu thiếu kết nối DEV, chuẩn bị runbook, fixture và lệnh kiểm tra, gắn trạng thái “Chờ DEV”. Không tự bật lab để che lỗi. Phần P1/P2 chỉ lập danh sách phụ thuộc và bằng chứng còn thiếu cho vòng sau.

Nếu không tái hiện được, nêu SHA, dữ liệu, lý do và kết quả. Không ép sửa theo báo cáo cũ. Khi đặc tả chưa rõ, ghi câu hỏi, người có thẩm quyền nếu đã biết, tác động và hành vi an toàn. Tiếp tục phần độc lập. Không bịa giá trị Q, endpoint, danh tính, số đo hay phê duyệt.

## Bước 3. Điều kiện bắt buộc

- Q-56 giữ SHADOW cho phát hiện cần lịch sử khi chưa đủ dữ liệu. Q-57 gắn nhãn “chưa đủ dữ liệu” trên đúng báo cáo liên quan và vẫn cho xuất. Kiểm tra trên đầu ra người dùng, độc lập với kết quả API. Q-43/44/55/58 chỉ dùng giá trị mẫu trong test. Không thay null thành địa chỉ hoặc kênh tưởng tượng.
- Không làm mất sự kiện khi chốt lại, nâng ưu tiên, thay pod hay gửi lại. Chạy test có đồng hồ điều khiển và DB tạm, bao gồm hai worker. Phân biệt đã ghi outbox, kênh đã nhận, người trực đã tiếp nhận.
- UC-52 cần ba mốc 01:30, 02:30, 03:30, nhãn 05:00 và chạy lại 05:50. UC-53 cần mất tỉnh từ ngày đầu trước 05:00. UC-54 cần bốn tín hiệu và một gốc. Không dịch timestamp giả tạo, sửa seed để né ca khó hoặc bỏ assertion. P1 giả trên dữ liệu sạch phải được điều tra.
- Luồng AI mặc định dry-run. Không thực thi hành động ngoài hệ thống, không nạp bí mật thật, không gửi nội dung dữ liệu ra dịch vụ ngoài. Thay đổi ảnh hưởng schema phải có kế hoạch migration, phục hồi, đối soát và cách quay lui.
- Chỉ thư viện chuẩn Python 3.11+ ở lõi và lab. Ưu tiên hàm có sẵn. Giữ mã định danh cũ, cập nhật mô tả hành vi và test trong cùng thay đổi. Không tăng ngưỡng để test xanh, không chèn ngoại lệ theo tên fixture, không tắt cảnh báo, không commit output sinh ra.
- Với 7 KB đề xuất, ghi chờ chủ dữ liệu xác nhận. Không tự tạo mã hoặc bật monitor production. Tiêu chí “đã kiểm chứng” cần có mã test và bằng chứng. Đếm tách riêng 55 UC, 55 tình huống KB và 55 loại trong Word.

## Kiểm thử

Chạy từ root, mỗi lệnh độc lập. Chạy test nhỏ trước và sau từng bản sửa, sau đó ba nhóm trên bản tích hợp. Xác minh Python 3.11 và 3.13 qua môi trường sẵn có hoặc CI. Nếu thiếu phiên bản, ghi rõ phần còn thiếu. Đọc kết quả từng lệnh, kể cả ResourceWarning, lỗi công cụ và test bị skip.

```bash
(cd dq_ew && python -W default -m unittest test_doc test_extensions -v)
python -W default -m unittest live_lab.test_flow live_lab.test_config_api live_lab.test_ai_ops live_lab.test_multi_db_domains live_lab.test_asset_spec live_lab.test_improvements -v
(cd datamind_deploy && python -W default -m unittest test_datamind -v)
git diff --check
git status --short --branch
```

Nếu có chỉnh giao diện, chạy ứng dụng với dữ liệu giả, thử thao tác chính ở 1280 và 1440, sáng/tối, bàn phím, console và network. Không có trình duyệt thì báo phần chưa kiểm. Nếu có chỉnh DAG, ngoài kiểm tra import phải thử request thật tới máy chủ cục bộ và xác nhận điểm đo cuối. Không dùng HTTP 200 của health làm bằng chứng thu dữ liệu.

## Mẫu kết quả trả cho người giao việc

1. Kết luận demo, pilot và production riêng, nêu chính xác phần còn chặn.
2. Bảng agent thực, nhánh, commit, tệp đã đổi, test đỏ trước và xanh sau, kết quả reviewer.
3. Ma trận F / UC.O / KB / POL / Q với trạng thái và liên kết bằng chứng. Thống kê số ca đạt, chưa đạt, đang chờ quyết định hoặc chưa có môi trường, tránh đếm trùng.
4. Số pass/fail/error/skip, ResourceWarning, thời gian và phiên bản. Kèm thời điểm phát hiện, nhận tin và gắn nhãn của từng ca quan trọng.
5. Các hành động cần phê duyệt, lệnh tái kiểm tra, hướng dẫn khôi phục và thứ tự tích hợp. Nêu rõ có hay không thay đổi môi trường thật.

Bắt đầu ngay từ bước 0. Kết thúc phiên khi hoàn tất P0 trong phạm vi được phép hoặc đã xử lý hết phần độc lập còn thực hiện được, với bằng chứng cho mọi kết luận.
