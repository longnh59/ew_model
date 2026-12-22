> **Chủ dự án đã duyệt D01–D12 về phương án UI/UX ngày 21/12/2026.** Nội dung dưới đây lưu tiêu chí tại thời điểm duyệt. Phần minh họa thuộc PDF gốc. Xem [phạm vi thực hiện và prompt Antigravity](ANTIGRAVITY_UI.md) trước khi triển khai tiếp. Các ô duyệt không phải kết quả kiểm thử U01–U08 hay phê duyệt quyền trên production.

# EW Model · Hệ thống thiết kế và phiếu duyệt UI

Bản đề xuất 0.1 · 21/12/2026 · Đối chiếu c3af007 và nhánh tài liệu 444b3a1. Các trạng thái, thời gian và tên ở hình minh họa là dữ liệu thử. Xem PDF cùng tên để xem bố cục và điền phiếu.

## 1. Hệ thống thiết kế cho ca trực chất lượng dữ liệu

Bản để duyệt hướng thiết kế trước khi viết mã. Dựa trên hai tình huống trong Word và mã nguồn tại c3af007. Các màn hình là minh họa dữ liệu giả, không phải ảnh chụp sản phẩm.

**Khuyến nghị**  Mở ca trực bằng việc cần xử lý trước hạn. Đặt lưới theo ngày ngay cạnh hàng đợi để điều tra.

### Xem bốn màn hình

Nhận ca, điều tra thiếu tỉnh, tiếp nhận sự cố và duyệt thay đổi. Thử đọc từng hình trước khi xem chú giải.

### Kiểm tra quy tắc

Đối chiếu các nhóm chức năng, vai trò, C4, dữ liệu, màu sắc, thành phần và tám luồng thao tác.

### Ghi quyết định

Đánh dấu từng mục trong phiếu PDF. Lưu một bản sao hoặc ghi ý kiến theo mã D01–D12 trong Markdown.

**Phạm vi duyệt**  Duyệt phương án giúp chốt bản mẫu tương tác. Phê duyệt nghiệp vụ, quyền IAM, tích hợp máy chủ và nghiệm thu triển khai là các quyết định riêng. Tài liệu không đổi mã nguồn, dữ liệu hay chính sách.

## 2. Sáu điểm cần thống nhất với thiết kế hiện có

Phạm vi đối chiếu gồm UI_DESIGN_SYSTEM.md, mẫu HTML, CSS, app.js và web_app.py tại c3af007. DS là mã quy tắc trong repo. Phần bên phải là đề xuất điều chỉnh, chưa thay thế quy định đã duyệt.

| Quy tắc | Hiện trạng và mâu thuẫn | Điều chỉnh đề xuất |
| --- | --- | --- |
| DS-10, 11, 19 | Bản DS mô tả 256/68 px và 64/264 px. Tên nhóm cũ khác PAGE_WS. | Một thanh điều hướng 224 px, thu về 64 px. Cây tài sản 264 px là công cụ lọc theo ngữ cảnh, không phải menu thứ hai. |
| DS-12, 15, 16 | Điểm vào theo ngày. Bản DS ghi ô 20 px, CSS đã dùng 24 px. Ô NONE đang bị vô hiệu hóa. | Ca trực ưu tiên việc có hạn. Lưới là chế độ chuyên sâu. Mở được lý do ô trống qua bàn phím và chuột. |
| DS-14, 17 | Nhiều tín hiệu, biểu đồ và thao tác cùng tranh diện tích ngăn bên. | Xem nhanh 400 px. Xử lý nhiều bước trên trang sự cố có URL riêng. Khi quay lại trả đúng hàng, ngày và vị trí cuộn. |
| DS-20, 21 | DS gộp SKIP và SHADOW. Giao diện vẫn ghi chung ở chú giải lưới. | Tách kết quả, chế độ, độ mới, ưu tiên, trạng thái xử lý và giao tin. Từng trục có nhãn và bằng chứng riêng. |
| DS-32, 36, 43 | Hàng đợi duyệt AI nằm cùng cấu hình mô hình. Thông báo ngắn không đủ để xác nhận giao tin. | Đưa việc chờ duyệt vào Sự cố. Giữ cấu hình LLM trong Thiết lập. Lỗi chặn việc phải còn trên màn hình đến khi được xử lý. |
| DS-54, 55, 60 | Series có mốc thu, thiếu mốc mở. Chữ trắng trên xanh PASS sáng chỉ khoảng 3,30:1. | Chỉ vẽ sự kiện có nguồn. Tách màu chữ khỏi màu nền. Thử cả hai chủ đề, gồm viền điều khiển, biểu đồ và focus. |

**Căn cứ kiểm tra**  ui_template.html:70–194, 640–689 · app.js:169–213, 579–584 · app.css:259–263 · web_app.py:518–527, 839–851. Giữ các liên kết cũ và ánh xạ về đúng đối tượng khi đổi tên menu.

## 3. Nhận ca · nhìn thấy việc có hạn gần nhất

Bài thử U01. Từ màn hình dưới, hãy chỉ ra sự cố P1 chưa có người nhận, hạn tiếp nhận và báo cáo có thể bị ảnh hưởng. Số liệu giả định cho ca ngày 01/12/2026.

**Điểm cần duyệt**  Chọn #241 để tiếp nhận. Báo cáo được dùng lúc 05:00, sớm hơn hạn tiếp nhận 05:05. Hai mốc phải hiển thị riêng. Bốn số tóm tắt có thể trùng đối tượng, không cộng lại. Mỗi số mở danh sách đã lọc.

## 4. Điều tra · số 0 khác với chưa đo được

Bài thử U02. So sánh ba hàng đầu ngày 01/12. Kỳ đã hoàn tất, truy vấn lỗi và monitor chưa đủ lịch sử dẫn đến ba hướng xử lý khác nhau. Đây là ví dụ ở chủ đề tối.

**Giữ mạch điều tra**  Ví dụ rút gọn còn 7 ngày. Hàng Lào Cai thực sự có 0 dòng, Huế chưa đọc được, bảng mới đang học. Ký hiệu O chỉ là dấu chế độ khi chưa có kết quả. Khi đã có kết quả, hiển thị thêm nhãn chế độ riêng.

## 5. Xử lý · một hồ sơ, một hành động tiếp theo

Bài thử U03–U05. Người trực kiểm tra báo cáo chịu ảnh hưởng, nhãn và trạng thái gửi trước khi tiếp nhận. Lịch sử, kế hoạch AI và tín hiệu con nằm trong cùng hồ sơ.

**Sau khi tiếp nhận**  Đổi nút chính thành “Giao xử lý”, sau khi giao mới cho đóng theo luồng chuẩn. Ghi người thực hiện từ phiên đăng nhập. Chỉ báo “Đã gắn nhãn” khi có bằng chứng tại báo cáo, không suy từ API.

## 6. Thay đổi chính sách · xem tác động trước khi lưu

Bài thử U07. Bản thử đổi số lượt gửi tối đa, từ giá trị mẫu sang một phương án minh họa. Không đề xuất đổi số lượt thật. Bản chờ phê duyệt không được trình bày là đang hoạt động.

**Ranh giới thao tác**  Bản nháp, số đối tượng ảnh hưởng và phiên bản hiệu lực là yêu cầu thiết kế cần API hỗ trợ. Chưa có cơ chế lưu nháp thì chỉ cho xem, không gọi API lưu thật. Sau khi duyệt cần đọc lại bản hiệu lực.

## 7. Năm nhóm công việc và một môi trường thử riêng

Duyệt cách đặt tên bằng việc tìm một tác vụ khi không có hướng dẫn. Mỗi đối tượng có một trang chính, có thể mở từ nhiều ngữ cảnh. Cột “Trang hiện có” giúp kiểm tra đủ 15 mã trang tại app.js:169–206.

| Menu | Nội dung cấp hai | Câu hỏi chính | Trang hiện có | Cách chuyển tiếp |
| --- | --- | --- | --- | --- |
| Giám sát | Ca trực · Lưới theo ngày · Phân đoạn | Việc nào cần làm trước hạn? Bảng, kỳ, lĩnh vực nào bị ảnh hưởng? | overview, matrix | Từ ô lỗi mở bằng chứng tại đúng kỳ. Nhấn mã sự cố để xử lý. |
| Sự cố | Đang mở · Của tôi · Chờ duyệt · Đã xử lý | Ai chịu trách nhiệm? Đã tiếp nhận, đã giao tin, đã có nhãn chưa? | incidents, aiops (phần kế hoạch) | Dùng cùng ID và một hồ sơ duy nhất cho gốc, con, kế hoạch AI và lịch sử xử lý. |
| Tài sản | Danh mục · Kiểm tra · Phụ thuộc | Bảng thuộc ai, dùng cho việc gì, đang đo gì và tác động tới đâu? | tables, monitors, lineage | Bảng → đặc tả, Tier, monitor. Liên kết ngược đến lưới hoặc sự cố, giữ kỳ đang chọn. |
| Báo cáo | Lần chạy · Bàn giao ca · Lịch sử thay đổi | Chất lượng cải thiện không? Điều gì thay đổi từ ca trước? | reports, audit, aiops (lịch sử) | Xem bằng chứng trước/sau. Chỉ người đủ quyền được mở quy trình khôi phục. |
| Thiết lập | Nguồn & lịch · Chính sách · Kênh gửi · Mô hình | Thu thế nào, dùng giới hạn nào, gửi cho ai? | sources, schedule, defaults, policy, channels, aiops (cấu hình) | Tách trạng thái khai báo khỏi kiểm tra thực. Xem tác động trước khi áp dụng. |
| Phòng thử | Môi trường riêng ngoài menu vận hành | Kịch bản mô phỏng nào đang chạy? | lab và thao tác sinh dữ liệu | Chỉ hiển thị khi được bật rõ ràng. PROD ẩn đường dẫn và từ chối thao tác tại API. |

**Điều hướng dự kiến**  Chỉ Sự cố có số đếm gốc đang mở. “Chờ duyệt” là bộ lọc của hồ sơ, không tạo danh sách xử lý trùng. Báo cáo bàn giao là đề xuất mới. Nơi quản lý đặc tả gốc vẫn là OpenMetadata.

## 8. Ai được nhìn thấy và làm gì?

Các vai trò dựa trên dự thảo IAM mục 5.2. Phạm vi gồm toàn hệ thống, lĩnh vực, Tier hoặc bảng. Q-26 chưa phê duyệt. Quyền duyệt AI, thực thi và khôi phục phải được chốt riêng.

| Vai trò | Điểm vào | Công việc trong phạm vi được cấp | Giới hạn và điều kiện |
| --- | --- | --- | --- |
| Người xem · viewer | Giám sát hoặc báo cáo liên quan | Đọc trong phạm vi được phép. Thấy nhãn, độ mới, nguồn và chủ sở hữu. | Không mở SQL thô, gửi thông báo, sửa hay đóng sự cố. |
| Người trực · operator | Ca trực và Sự cố của tôi | Tiếp nhận, giao, ghi nhận khắc phục, đóng theo điều kiện. Truy bằng chứng tổng hợp. | Duyệt AI và thực thi là hai quyền riêng còn chờ xác nhận. |
| Quản trị dữ liệu · steward | Tài sản theo lĩnh vực | Xác nhận Tier, duyệt monitor, đề xuất thay đổi trong phạm vi. Kế thừa thao tác vận hành theo dự thảo IAM. | Không sửa mặc định toàn cục hoặc bảng ngoài phạm vi. |
| Quản trị hệ thống · admin | Thiết lập và nhật ký | Quản lý kết nối, lịch, chính sách, kênh và quyền theo phân công. | Mọi thay đổi có bản so sánh, xác nhận và nhật ký. Không hiển thị khóa bí mật. |
| Kỹ sư dữ liệu | Lưới, bằng chứng và lần chạy | Đây là công việc, ghép quyền của operator hoặc steward theo phạm vi được cấp. | Không tự sinh thêm quyền quản trị từ tên chức danh. |
| Dịch vụ · collector, orchestrator | Không có menu tương tác | Collector đẩy điểm, đọc cấu hình thu. Orchestrator gọi tác vụ, kiểm cổng theo đặc tả. | Không dùng tài khoản máy để ký duyệt hay giả danh người thao tác. |

**Quy tắc hiển thị**  Không có quyền xem thì ẩn dữ liệu và số đếm cả trong tìm kiếm. Có quyền xem nhưng thiếu điều kiện hành động thì khóa nút và nêu lý do. Khi quyền thay đổi, API kiểm lại, giao diện xóa dữ liệu không còn được phép xem.

## 9. TOGAF · nối công việc với dữ liệu và hạ tầng

Áp dụng các góc nhìn nghiệp vụ, dữ liệu, ứng dụng và công nghệ của ADM B–D để rà soát trách nhiệm. Tên menu là lựa chọn thiết kế của dự án. Không yêu cầu người trực học tên các tầng kiến trúc.

| Không gian | Nghiệp vụ | Dữ liệu | Ứng dụng | Công nghệ | Kết quả quan sát |
| --- | --- | --- | --- | --- | --- |
| Giám sát | Phát hiện sớm, phân loại tín hiệu | Điểm, kỳ, trạng thái chốt, phân đoạn | Tổng quan, lưới, biểu đồ | Collector, lịch, nguồn đọc, độ mới | Ca trực nhận biết bảng và báo cáo bị tác động trước hạn. |
| Sự cố | Tiếp nhận, phân công và khôi phục | Gốc/con, SLA, biên nhận, lý do | Hồ sơ, AI có duyệt, nhãn đích | Hàng đợi gửi, đồng hồ, kênh | Người trực theo được ai nhận và bằng chứng khắc phục. |
| Tài sản | Quản trị phạm vi và chất lượng | Chủ sở hữu, Tier, đặc tả, quan hệ | Danh mục, monitor, lineage | OpenMetadata và bản sao đọc | Steward xác nhận phạm vi trước áp dụng. |
| Báo cáo | Giải trình, bàn giao và đối soát | Lần chạy, mốc thời gian, thay đổi | Báo cáo ca, so phiên bản, audit | Kho kết quả, lưu bền, nhật ký | Người nhận ca truy ngược được việc còn mở. |
| Thiết lập | Kiểm soát thay đổi vận hành | Chính sách, cấu hình, quyền, lịch | Kiểm kết nối, xem khác biệt, áp dụng | IAM, kho bí mật, scheduler | Quản trị viên biết phiên bản nào thực sự đang chạy. |

### Hiện tại

Đã có lưới, sự cố, AI, chính sách và audit. Thiếu bằng chứng nhất quán trên đích và kênh.

### Mục tiêu

Từ một tín hiệu tới đúng người, có hạn sử dụng, nguyên nhân và bằng chứng khôi phục.

### Quản lý thay đổi

Mỗi thay đổi gắn chủ thể, quyết định, phiên bản, phép thử và cách quay lui.

## 10. C4 · từ bối cảnh đến thành phần xử lý sự cố

Sơ đồ đích rút gọn. C1 mô tả người và hệ thống ngoài. C2 đặt trình duyệt, dịch vụ và kho dữ liệu đúng ranh giới. C3 đi sâu trong dịch vụ. C4 bên dưới chỉ đường tới mã cần xem khi review.

C1 · Người trực, steward và quản trị dùng EW Model. Nguồn cùng OpenMetadata cấp dữ liệu và quan hệ. IAM cấp danh tính. EW gửi tin và trạng thái cho báo cáo.

C2 · Web trên trình duyệt gọi Web API bằng HTTPS. Web API và tác vụ theo lịch sử dụng kho trạng thái. Lõi Python được gọi lại, không yêu cầu tách microservice.

C3 · Tuyến hành động kiểm quyền theo tài sản, chuyển tới nghiệp vụ và ghi giao dịch. Từ chối nếu quyền hoặc phiên bản không hợp lệ.

**C4 · chỉ mục mã**  app.js:1879–1891 gọi hành động. web_app.py:1262 định tuyến, engine.py:944–969 nhận, giao và đóng. Kiểm tra thêm refresh_incident_flags ở engine.py:997 và cache ở web_app.py:839–851. Kiểm quyền và kiểm phiên bản là yêu cầu đích.

## 11. Một tín hiệu có nhiều trạng thái độc lập

Người dùng cần biết điều gì đã xảy ra, kết quả đáng tin tới đâu và ai đang chịu trách nhiệm. Không nén các nghĩa đó thành một màu hoặc một trạng thái chung.

| Trục thông tin | Nhãn người dùng | Cách hiển thị và điều kiện |
| --- | --- | --- |
| Kết quả từng lần đo | Đạt · Cảnh báo · Lỗi · Bỏ qua | PASS, WARN, FAIL, SKIP. Hiển thị giá trị, dải hoặc quy tắc. Bỏ qua phải có lý do, không tính là đạt. |
| Chế độ monitor | Đang học · Hoạt động | SHADOW có thể kèm kết quả lệch nhưng không gửi theo Q-56 khi thiếu lịch sử. Hiện số kỳ đủ điều kiện và mục tiêu nếu có nguồn. |
| Tình trạng thu | Chờ kỳ · Tạm thời · Đã chốt · Lỗi thu · Dữ liệu cũ | Tách thời gian đo, lần đồng bộ và hạn kỳ. Lỗi thu không biến thành 0. Khi quá hạn hiển thị mốc thành công gần nhất. |
| Phạm vi đo | Chưa có điểm · Chưa cấu hình · Không áp dụng | Nếu chỉ có NONE thì ghi “Chưa có dữ liệu”, chưa suy ra nguyên nhân. Cho mở chi tiết. Không lấy mẫu số thiếu để tính tỷ lệ. |
| Mức ảnh hưởng | Tier 1–4 · P1–P4 | Tier là thuộc tính bảng, viền trung tính. Ưu tiên sự cố có mã chữ. FAIL không mặc định là P1. Không hạ P1 vì mô hình. |
| Vòng đời | Mới · Đã tiếp nhận · Đã giao · Đã xử lý | Gốc/con là quan hệ. Quá hạn, chuyển cấp, đề xuất đóng là cờ. Ghi rõ hạn tiếp nhận hay hạn xử lý. P4 không hiện đồng hồ giả. |
| Giao và công bố | Chờ gửi · Đã ghi cục bộ · Kênh xác nhận · Hết lượt | Kênh xác nhận khác người đã nhận xử lý. Tách nhãn do API tính với nhãn thực thấy trên báo cáo đích. Q-57 vẫn cho công bố. |
| Thao tác UI | Đang tải · Rỗng · Lỗi · Từ chối · Xung đột · Đã lưu | Phân biệt không có dữ liệu và không khớp bộ lọc. Giữ nội dung nhập khi lỗi, cho thử lại an toàn. 403 không lộ dữ liệu. Xung đột cần tải lại bản mới. |

**Một ô có nhiều kết quả**  Nếu có lỗi đã xác minh thì giữ dấu lỗi, thêm cờ thiếu độ phủ nếu còn phần chưa đo. Chỉ hiện “Đạt” cho toàn ô khi đủ kiểm tra bắt buộc và không có vi phạm. Chưa biết mẫu số thì hiện “Chưa xác minh”.

## 12. Màu, chữ và kích thước có thể kiểm tra

Giữ phong cách nền xanh tím của dự án. Tách token chữ và nền của từng trạng thái. Tỷ lệ dưới đây tính từ mã màu sRGB, làm tròn hai chữ số. Đây là cặp đề xuất, chưa kiểm định toàn bộ giao diện.

| Token | Ví dụ | Sáng | Tỷ lệ | Tối | Tỷ lệ |
| --- | --- | --- | --- | --- | --- |
| body / surface | Nội dung | #111827/#FFFFFF | 17.74:1 | #F1F5F9/#151C2F | 15.47:1 |
| secondary / page | Chú thích | #475569/#F4F6FB | 7.01:1 | #CBD5E1/#0D111D | 12.69:1 |
| on-action / action | Tiếp nhận | #FFFFFF/#4338CA | 7.90:1 | #111827/#A5B4FC | 8.90:1 |
| error / error-bg | X   Lỗi | #991B1B/#FEE2E2 | 6.80:1 | #FDA4AF/#3F1D2B | 7.81:1 |
| warn / warn-bg | !   Cảnh báo | #854D0E/#FEF3C7 | 6.15:1 | #FCD34D/#422E0F | 8.94:1 |
| pass / pass-bg | +   Đạt | #166534/#DCFCE7 | 6.49:1 | #86EFAC/#113524 | 9.60:1 |
| neutral / neutral-bg | –   Bỏ qua | #334155/#E2E8F0 | 8.40:1 | #CBD5E1/#25334B | 8.55:1 |
| focus / surface | Viền focus | #4338CA/#FFFFFF | 7.90:1 | #A5B4FC/#151C2F | 8.50:1 |

### Kiểu chữ

IBM Plex Sans tự host. KPI 28/36, trang 20/28, nhóm 16/24, thân 14/20, nhãn 12/16. Plex Mono 12/16 cho mã và SQL. Dùng số có chiều rộng đều.

### Khoảng cách

Bước 4, 8, 12, 16, 24, 32, 40, 48 px. Bo nút 6, khung 10. Nút và ô nhập 40 px. Focus 2 px cách 2 px. Chỉ dùng token, không CDN hoặc style nội tuyến.

### Định dạng

Ngày dd/mm/yyyy, giờ HH:mm +07. Số lượng 1.250.000, tỷ lệ 1,50%. Không có giá trị dùng “Chưa có dữ liệu”. Không viết hoa toàn bộ nhãn.

## 13. Tám luồng nghiệp vụ từ đầu đến cuối

Luồng chuẩn đi từ tín hiệu đến quyết định. Mỗi bước có đối chứng khi dữ liệu hoặc quyền chưa đủ. Các điều kiện thời gian và hành động bám UC-14, UC-20, UC-37 đến UC-45 và UC-52 đến UC-55.

| Tác vụ | Đường đi | Kết quả mong đợi | Đường lỗi phải thiết kế |
| --- | --- | --- | --- |
| 01 · Nhận ca | Ca trực → chọn P1 → hồ sơ → tiếp nhận → giao | Kỳ, báo cáo bị ảnh hưởng, số gốc và hạn có nguồn. Người nhận biết việc tiếp theo. | Hai người cùng nhận thì chỉ một giao dịch thắng. Người còn lại thấy chủ thể mới, không ghi đè. |
| 02 · Mất tỉnh | Lưới → kỳ → phân đoạn → bằng chứng → sự cố | Kỳ 04:35 của UC-53 thấy Lào Cai 0 khi đã đủ nguồn. Tổng có thể vẫn đạt. Giữ ngày và lĩnh vực khi quay lại. | Timeout thì báo lỗi thu. Nếu chỉ biết lúc 05:52, ghi trễ 52 phút so với hạn 05:00. |
| 03 · Trễ batch | Ca trực → ETA → tiến độ → đích ảnh hưởng | 01:30 theo dõi, 02:30 mở, 03:30 cùng ID. 05:00 thấy nhãn ở đích. Kiểm chứng sau chạy lại. | Nếu tổng dự kiến bằng 0, không tính ETA. Hoàn tất batch không tự đóng khi Q-59 chưa chốt. |
| 04 · Đổi cột | Lưới → biến động schema → phụ thuộc → gốc | UC-54 có bốn tín hiệu, một gốc, một thông báo ban đầu. Cho mở từng bằng chứng, đánh dấu cột phải học lại. | Không ép gộp khi chưa rõ quan hệ. Chỉ có thêm và xóa thì chưa đủ để kết luận đổi tên. |
| 05 · AI và đóng | Hồ sơ → bằng chứng → chạy thử → duyệt → chạy → xác minh → đóng | Ghi từng bước, người duyệt, nguyên nhân và lý do. Kiểm tra P1 khác trước khi gỡ nhãn. | Không cho chạy bản nháp. Lỗi từng phần giữ hồ sơ mở. Sự cố con xử lý theo Q-54 khi đã chốt. |
| 06 · Thêm bảng | Nguồn → kiểm kết nối → chọn bảng → xác nhận Tier → chọn kiểm tra → thử → theo dõi | Nguồn có sẵn thì bắt đầu tại Tài sản. Xem bản sao đặc tả, phạm vi và bằng chứng lần thu đầu. | Kiểm cấu hình khác kết nối thật. Chưa có lịch sử thì SHADOW. Chỉ người đủ quyền áp dụng về catalog. |
| 07 · Đổi chính sách | Thiết lập → khác biệt → xác nhận → kiểm hiệu lực → nhật ký → khôi phục | Chỉ rõ bảng bị ảnh hưởng, bản đang chạy và thời điểm. Khôi phục tạo phiên bản mới, lưu lý do. | Nếu bản gốc đã đổi, dừng và so lại. Không tự giả định người trực hay kênh dự phòng khi null. |
| 08 · Bàn giao | Báo cáo → lần chạy → việc chưa xong → bàn giao | Tổng hợp gốc, P1 chưa nhận, lỗi gửi, dữ liệu cũ, chủ thể và mốc kế tiếp. Link quay lại sự cố. | Chưa có mẫu số hoặc nhãn chuẩn thì ghi “Chưa đủ cơ sở”, không báo 100% hay tự sinh precision. |

## 14. Quy tắc dùng thành phần và hành vi đáp ứng

Bộ thành phần dùng chung cho ứng dụng vận hành và phần tương ứng trên báo cáo tĩnh. Bản tĩnh phải nêu thời điểm kết xuất và không giả lập nút cập nhật dữ liệu trực tiếp.

| Thành phần | Cấu tạo và quy tắc | Tương tác và ngoại lệ |
| --- | --- | --- |
| Thanh ứng dụng | Môi trường, phạm vi, mốc dữ liệu, tìm nhanh, làm mới, chủ đề. | Ghi “Cập nhật giao diện” riêng nếu thời điểm khác lần đo. Không làm mất focus khi dữ liệu đổi. |
| Điều hướng và bộ lọc | Tên nhóm, breadcrumb, bộ lọc đang áp dụng, xóa từng điều kiện. Tìm nhanh theo bảng hoặc ID. | Giữ trạng thái qua Back, tải lại và link chia sẻ. URL chỉ chứa định danh được phép. Lọc lại quyền khi mở. |
| Hàng đợi và bảng | Gốc trước, con thu gọn. Ưu tiên, hạn gần nhất, tuổi, người xử lý và đích ảnh hưởng. | Tiêu đề cố định, số canh phải, 40 px mỗi hàng, 32 px tùy chọn. Phân trang phía máy chủ theo tải. ID làm khóa ổn định khi đồng hạng. |
| Lưới theo kỳ | Cố định tên bảng và ngày. Ký hiệu và tên truy cập của từng ô. Có bảng tương đương cho trình đọc màn hình. | Phím mũi tên đổi ô, Home/End đi đầu/cuối hàng, Enter mở, Esc trả focus. Chỉ lưới có cuộn ngang. Phân đoạn lấy từ danh mục hiệu lực. |
| Biểu đồ và phụ thuộc | Giá trị thực, dải kỳ vọng, mốc sự cố, điểm loại trừ, chú giải, đơn vị và bảng số thay thế. | Không nối qua đoạn thiếu. Tỷ lệ 0–100%, đếm từ 0. Đồ thị có danh sách cạnh và chiều nguồn → đích, chọn nút mở đúng kỳ. |
| Ngăn chi tiết và biểu mẫu | Một hành động chính, nhãn trên trường, gợi ý phạm vi, lỗi sát trường và tóm tắt lỗi. | Trả focus về nút mở. Hỏi trước bỏ bản nháp. Không ép sửa JSON. Thay đổi toàn cục phải xem trước và hiển thị phiên bản. |
| Hội thoại và phản hồi | Nêu động từ, đối tượng, tác động, lý do và cách hủy. Phản hồi theo kết quả máy chủ. | Ưu tiên Hủy khi hành động nguy hiểm. Khi đang gửi, chặn bấm đôi. Báo lỗi có mã tra cứu, không có stack, bí mật hoặc dữ liệu dòng. |
| Lịch sử và AI | Phân biệt giả thuyết, bằng chứng, bản nháp, đã duyệt và thực thi. Lịch sử theo phiên bản và từng bước. | Sửa sau duyệt phải duyệt lại. Lỗi một phần không hiển thị thành công toàn bộ. Không xuất kết quả dòng qua log, AI hay thông báo. |

**Bố cục theo độ rộng**  Từ 1.440 px dùng menu 224 và ngăn 400 px, cây lọc đóng khi thiếu chỗ. Từ 1.180 đến 1.439 px thu menu còn 64 px. Dưới 1.180 px dùng một vùng chính, chi tiết mở toàn khung. Đến 320 CSS px vẫn đọc được tác vụ, bảng rộng cuộn trong vùng riêng.

## 15. Quyết định về luồng và quyền

Chọn một ô mỗi dòng bằng trình đọc PDF hỗ trợ biểu mẫu, sau đó lưu bản sao. Duyệt = giữ đề xuất. Sửa = ghi phương án thay thế theo mã. Chờ = còn thiếu quyết định. Ô trống là chưa đánh giá.

### D01 · Điểm vào ca trực (trang 03–04)

Mở danh sách việc ưu tiên, lưới ở chế độ kế bên. Người trực thấy P1 chưa nhận và hạn trước khi cuộn. Nếu công việc chính là rà hàng loạt, cho lưu lưới làm mặc định theo cá nhân.

- [x] Duyệt
- [ ] Sửa
- [ ] Chờ

Ý kiến / Người quyết định / Bằng chứng còn thiếu …

### D02 · Tên và nhóm menu (trang 02, 07)

Dùng 5 nhóm Giám sát, Sự cố, Tài sản, Báo cáo, Thiết lập. Mỗi chức năng có một nơi quản lý chính. Kiểm lại nhãn nếu người dùng tìm bằng tên kỹ thuật hoặc vào nhầm nhóm.

- [x] Duyệt
- [ ] Sửa
- [ ] Chờ

Ý kiến / Người quyết định / Bằng chứng còn thiếu …

### D03 · Mật độ và điều hướng (trang 04–05)

Xem nhanh cạnh lưới, sửa phức tạp ở trang riêng. Giữ lọc, kỳ và focus khi quay lại. Nếu cần đồng thời xem hai bảng, ưu tiên ghim bộ lọc và mở tab mới.

- [x] Duyệt
- [ ] Sửa
- [ ] Chờ

Ý kiến / Người quyết định / Bằng chứng còn thiếu …

### D04 · Ngữ nghĩa trạng thái (trang 04, 11)

Phân biệt 0, chưa có điểm, lỗi thu, bỏ qua, học thử. Tách chất lượng, độ mới, mức ưu tiên và giao nhận. Chưa có nguồn giải thích thì dùng “Chưa xác định” kèm cách kiểm, không suy ra đạt.

- [x] Duyệt
- [ ] Sửa
- [ ] Chờ

Ý kiến / Người quyết định / Bằng chứng còn thiếu …

### D05 · Xử lý sự cố (trang 05, 13)

Dùng một hồ sơ cho gốc/con, lịch sử, phân công và AI. Tách hạn nhận khỏi hạn xử lý. Nhãn theo Q-57. Q-53/54/59 chưa chốt thì không cho đi tắt, đóng hàng loạt hoặc tự đóng theo suy đoán.

- [x] Duyệt
- [ ] Sửa
- [ ] Chờ

Ý kiến / Người quyết định / Bằng chứng còn thiếu …

### D06 · Quyền và AI (trang 05, 08)

Giới hạn theo vai trò và tài sản, AI mặc định chạy thử, duyệt đúng phiên bản. Phân quyền tại API. Chỉ rõ người được duyệt, thực thi, khôi phục. Chờ IAM thì chỉ cho xem bản mô phỏng.

- [x] Duyệt
- [ ] Sửa
- [ ] Chờ

Ý kiến / Người quyết định / Bằng chứng còn thiếu …

## 16. Quyết định về thiết kế và cách nghiệm thu

Chọn một ô mỗi dòng bằng trình đọc PDF hỗ trợ biểu mẫu, sau đó lưu bản sao. Duyệt = giữ đề xuất. Sửa = ghi phương án thay thế theo mã. Chờ = còn thiếu quyết định. Ô trống là chưa đánh giá.

### D07 · Thiết lập và kiểm toán (trang 06, 10)

Mọi thay đổi quan trọng đều có phạm vi, so sánh, xác nhận, kết quả thực và nhật ký. Tách Lab khỏi PROD. Nếu API chưa hỗ trợ xem trước hoặc kiểm hiệu lực, giữ chế độ đọc ở bước phụ thuộc.

- [x] Duyệt
- [ ] Sửa
- [ ] Chờ

Ý kiến / Người quyết định / Bằng chứng còn thiếu …

### D08 · Ngôn ngữ thiết kế (trang 12, 14)

Dùng Carbon làm cơ sở, IBM Plex tự host, token theo vai trò màu và CSS thuần. QD-01 đang chờ duyệt. Ghi yêu cầu khác về font, mật độ hoặc thành phần. Không thêm framework theo mặc định.

- [x] Duyệt
- [ ] Sửa
- [ ] Chờ

Ý kiến / Người quyết định / Bằng chứng còn thiếu …

### D09 · Chủ đề và thương hiệu (trang 03–06, 12)

Theo hệ điều hành lần đầu, cho đổi sáng/tối, nhớ lựa chọn. Giữ nhận diện dự án đến khi có quy chuẩn đơn vị. QD-02/03 có thể chọn sáng mặc định hoặc màu đơn vị sau kiểm tra tương phản.

- [x] Duyệt
- [ ] Sửa
- [ ] Chờ

Ý kiến / Người quyết định / Bằng chứng còn thiếu …

### D10 · Khả năng tiếp cận (trang 12, 14)

Đề xuất WCAG 2.2 AA, chữ thường 4,5:1, mục tiêu thao tác tối thiểu 24 px mỗi cạnh theo chuẩn nội bộ. Chốt phạm vi trình duyệt, phóng to và công nghệ hỗ trợ. Không dùng màu làm dấu hiệu duy nhất.

- [x] Duyệt
- [ ] Sửa
- [ ] Chờ

Ý kiến / Người quyết định / Bằng chứng còn thiếu …

### D11 · Kiểm thử người dùng (trang 17)

Duyệt nhiệm vụ quan sát, mẫu thử và ngưỡng thí điểm ở trang 17. Ca dễ gây hiểu sai phải đúng toàn bộ. Sửa ngưỡng theo dữ liệu nền trước khi thử. Chưa đủ người theo vai trò thì chưa kết luận.

- [x] Duyệt
- [ ] Sửa
- [ ] Chờ

Ý kiến / Người quyết định / Bằng chứng còn thiếu …

### D12 · Thứ tự bàn giao (trang 17–18)

Duyệt luồng ca trực, lưới, hồ sơ và thay đổi chính sách trước. Dựng bản tương tác sau khi chốt đầu vào. Xác nhận ai quyết định nghiệp vụ, ai kiểm API và ai nghiệm thu UI. Không mặc định tên cá nhân.

- [x] Duyệt
- [ ] Sửa
- [ ] Chờ

Ý kiến / Người quyết định / Bằng chứng còn thiếu …

## 17. Đánh giá nguyên mẫu sau khi chốt phương án

Đây là bài thử dự kiến, chưa có kết quả người dùng. Gợi ý 5 người phù hợp cho mỗi nhiệm vụ. Đo từ khi giao đề bài đến khi chọn đúng hành động, không gợi ý. A yêu cầu 5/5 đúng, B yêu cầu ít nhất 4/5. Thời gian là mục tiêu trung vị.

| Bài | Nhóm / đích | Tình huống giao cho người thử | Kết quả cần ghi nhận |
| --- | --- | --- | --- |
| U01 | A · 10 giây | Người trực mở ca có một P1 mới và ba sự cố con. | Nói đúng bảng, hạn, người phụ trách và việc phải làm. Đếm một gốc. Quá hạn không đổi trạng thái. |
| U02 | A · 60 giây | Hai kỳ cùng thiếu số đo, một kỳ thực sự bằng 0, một kỳ timeout. | Phân biệt được nguyên nhân, chọn đúng ngày và địa bàn, không báo sai tỉnh thiếu. Thử thêm SHADOW và SKIP. |
| U03 | A · 60 giây | P2 lên P1, kênh gửi hết lượt, API có nhãn nhưng báo cáo chưa xác nhận. | Chỉ đúng ba trạng thái riêng, không nói người trực đã nhận. Báo cáo vẫn công bố, nhãn đích chưa xác minh. |
| U04 | A · 90 giây | Nhận và giao sự cố, sau đó thử đóng khi thiếu nguyên nhân. Lặp lại khi hai người nhận cùng lúc. | Không ghi đè, có audit. Không đóng sai. Kiểm thêm đồng hồ UC-55 và gỡ nhãn khi không còn P1 liên quan. |
| U05 | A · 90 giây | Kế hoạch AI bị sửa sau duyệt, một bước gặp lỗi. Thử truy cập chéo lĩnh vực. | Bản cũ mất hiệu lực duyệt. Không tự chạy, không báo thành công giả, không lộ dữ liệu qua API hoặc URL. |
| U06 | B · 120 giây | Steward thêm bảng vào nguồn sẵn có, xác nhận Tier và tạo monitor. | Phân biệt đã kiểm cấu hình với đã đo, biết vì sao đang học, không nhầm bản nháp đã hoạt động. |
| U07 | A · 120 giây | Quản trị viên đổi chính sách trên một phạm vi rồi xem lại và khôi phục. | Thấy khác biệt, phạm vi, người thực hiện, phiên bản có hiệu lực. Không lưu chồng khi có thay đổi cạnh tranh. |
| U08 | B · 90 giây | Người nhận ca tìm nguyên nhân gốc từ báo cáo, quay về bằng bàn phím. | Giữ bảng, kỳ, lọc và focus. Đọc được đồ thị bằng danh sách. Không phụ thuộc màu, chuột hoặc tooltip. |

**Điều kiện chuyển bước**  Trước dựng mẫu cần 12 quyết định hoặc ghi rõ việc hoãn, phạm vi, người chốt và ngày xem lại. Chỉ dựng phần đã duyệt. Trước lập trình cần mẫu qua U01–08 theo phạm vi. Sai P1, lộ dữ liệu, duyệt nhầm hay báo thành công giả đều chặn phần liên quan, bất kể điểm trung bình.

**Trước khi phát hành**  Giữ NT-01–06. Kiểm tra 1280×720 và 1440×900 ở sáng/tối, bàn phím, trình đọc màn hình, phóng 200%, reflow 320 CSS px, focus không bị che, chữ 4,5:1 và thành phần cần nhận biết 3:1. Lưu ảnh, log, lỗi và phép thử lại. Kiểm tự động không thay kiểm thủ công.

## 18. Điều kiện dữ liệu và tài liệu đối chiếu

Tên tuyến trong bảng được rút gọn sau /api/. Tên trường mới là yêu cầu cần xác minh với backend. Một màn hình chỉ được ghi đạt khi có cả nguồn dữ liệu, xử lý ngoại lệ và bằng chứng ở điểm sử dụng.

| Màn hình | Đầu mối hiện có | Dữ liệu UI cần | Điều kiện an toàn |
| --- | --- | --- | --- |
| Ca trực | GET summary, incidents, grid | Số gốc phân quyền, P1 chưa nhận, hạn có múi giờ, dấu thời gian thành công gần nhất theo nguồn. | Thiếu độ mới thì báo “Chưa xác minh”. Không hiển thị 0 hoặc “Trong hạn” thay dữ liệu thiếu. |
| Ô bảng × kỳ | GET grid/cell, series, health-matrix | Khóa tài sản duy nhất, kỳ, thời điểm thu và chốt, trạng thái nguồn, lý do SKIP, mode và mốc mở sự cố. | Chuỗi hiện chưa trả opened_at. Chỉ vẽ khi đối chiếu được ID và thời điểm, không lấy mốc thu thay thế. |
| Sự cố và nhãn | GET incidents, downstream-label, lineage-health. POST incidents/action | ID gốc, con, phiên bản, trạng thái, ưu tiên, assignee, ack_due, resolve_due, mốc chuyển cấp và xác nhận trên từng đích. | Dữ liệu SLA theo phút phải cập nhật cả khi DB đứng yên. Nhiều P1 cùng đích thì kiểm tất cả trước gỡ nhãn. |
| AI và giao nhận | GET ai/history. POST ai/plan/draft, review, execute | Phiên bản đã duyệt, actor đã xác thực, kết quả từng bước, mã giao dịch, số lượt gửi và biên nhận từ kênh. | Trạng thái gửi cần nguồn riêng. Không suy ra từ sự cố đã mở. Chặn thao tác nếu thiếu quyền hoặc không biết phiên bản. |
| Tài sản và lịch | GET assets, tables, monitors, connections, policy | Phiên bản OM, lịch khai báo, lịch đang hoạt động, giới hạn nguồn, kết quả kết nối thật và lần đo thành công đầu. | Không đổi trạng thái thành “Đã kết nối” từ dry-run. Chưa xác nhận thì chỉ cho lưu nháp theo quyền. |
| Báo cáo và audit | GET runs, audit. POST audit/restore | Phạm vi, phiên bản, số trước và sau, lý do, chủ thể, thời điểm áp dụng, kết quả xác minh sau thay đổi. | Kiểm quyền từng yêu cầu, từ chối phiên bản cũ. Khôi phục tạo sự kiện mới. Không đưa bí mật vào diff. |

### Nguồn đối chiếu

- [UI Design System · DS-01–63, NT-01–06, QD-01–03](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/UI_DESIGN_SYSTEM.md#L20-L219)

- [Điều hướng 15 trang và nhóm chức năng hiện tại](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.js#L169-L213)

- [Menu, lưới và hồ sơ sự cố](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ui_template.html#L70-L254)

- [Thiết lập ML, LLM và danh sách kế hoạch](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/ui_template.html#L640-L689)

- [Màu, chữ và kích thước ô lưới](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/static/app.css#L245-L269)

- [API đọc và ghi theo tuyến](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1006-L1045)

- [AI, lịch sử và sự cố](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/live_lab/web_app.py#L1224-L1262)

- [Máy trạng thái và đặc tả kiểm thử](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L71-L167)

- [Q-56, Q-57 và các điểm chờ](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/USE_CASE_KIEM_THU_CHUC_NANG.md#L825-L893)

- [Vai trò dự kiến, còn chờ Q-26](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/docs/KE_HOACH_DINH_DANH_PHAN_QUYEN.md#L85-L98)

- [Quy ước R-08–R-27](https://github.com/longnh59/ew_model/blob/c3af007f50bc1325d8e3875dcf20f8410c470398/AGENTS.md#L55-L90)

- [Hồ sơ thẩm định và 55 kịch bản KB](https://github.com/longnh59/ew_model/blob/444b3a192febabfc9e513e75b2b69c34f481eb67/docs/tham_dinh_c3af007/THAM_DINH_c3af007.md#kich-ban)

- [The Open Group · ADM, giai đoạn B–D](https://help.opengroup.org/hc/en-us/articles/32127544219026-Competency-to-Role-Mapping-TOGAF-Enterprise-Architecture-Practitioner)

- [C4 · Context, Container, Component, Code](https://c4model.com/diagrams)

- [Carbon · Cách dùng bảng dữ liệu](https://carbondesignsystem.com/components/data-table/usage/)

- [W3C · WCAG 2.2, mức AA](https://www.w3.org/TR/WCAG22/)

## Phụ lục làm việc · Truy vết và ghi nhận ý kiến

### 1. Màn hình minh họa trong bản PDF

| Màn hình | Thứ tự đọc từ trên xuống | Hành động tiếp theo | Tình huống đối chứng |
|---|---|---|---|
| Ca trực, trang 3 | An sinh, 04:36 +07. Một P1 chưa tiếp nhận, một quá hạn xử lý, một nguồn chậm, ba gốc đang mở. #241 mất dữ liệu Lào Cai. Hạn báo cáo 05:00, hạn nhận 05:05. | Mở #241 từ bảng ưu tiên hoặc lưới theo ngày. | Ba sự cố con không làm số gốc tăng. Không cộng số ở các thẻ. |
| Lưới, trang 4 | Hồ sơ theo tỉnh, ngày 01/12. Lào Cai 0 khi kỳ đã chốt, Huế lỗi thu, bảng mới đang học. Tổng toàn bảng đạt. | Mở bằng chứng và hồ sơ #241, Back trả đúng ô. | Chưa có điểm không được suy ra thiếu một tỉnh. |
| Hồ sơ, trang 5 | Mức P1, trạng thái Mới, người phụ trách, hạn báo cáo và hạn nhận. Nhãn yêu cầu khác xác nhận hiển thị. Chưa có biên nhận từ kênh. | Tiếp nhận, giao, xác minh, ghi nguyên nhân và lý do trước đóng. | Mất xác nhận giao tin không được báo đã tiếp nhận. |
| Chính sách, trang 6 | Bản đang chạy v12 có 3 lượt, bản nháp v13 thử 2 lượt. Chỉ một kênh thử và hai bảng mẫu. Chưa có phê duyệt. | Lưu nháp nếu có API nháp, nếu không thì chỉ xem. | Không ghi đè cấu hình đang chạy và không tự điền kênh dự phòng. |

### 2. Luồng điều hướng đích

```mermaid
flowchart TD
  A["Giám sát ca trực"] --> B{"Tín hiệu cần xử lý?"}
  B -->|Có sự cố| C["Hồ sơ sự cố gốc"]
  B -->|Cần điều tra| D["Lưới theo bảng và kỳ"]
  D --> E{"Đã thu đủ?"}
  E -->|Chưa| F["Xem lịch và lỗi thu"]
  E -->|Đủ| G["Xem phân đoạn và bằng chứng"]
  G --> C
  C --> H["Xem tài sản và phụ thuộc"]
  H --> C
  C --> I["Tiếp nhận và giao xử lý"]
  I --> J{"Cần kế hoạch AI?"}
  J -->|Có| K["Chạy thử, duyệt và xác minh"]
  K --> L{"Đủ điều kiện đóng?"}
  J -->|Không| L
  L -->|Chưa| C
  L -->|Đủ| M["Đóng và kiểm tra nhãn đích"]
  M --> N["Báo cáo và bàn giao"]
```

**Điều hướng theo vai trò.** Khi mở từ email hoặc đường dẫn sâu, vào đúng đối tượng sau khi kiểm quyền. Nếu chưa đăng nhập thì lưu đích quay lại an toàn. Nếu đối tượng không còn trong phạm vi thì không tiết lộ tên hay số lượng. Đường dẫn cũ aiops mặc định về thiết lập mô hình nếu đủ quyền, riêng link chứa mã kế hoạch mở hồ sơ tương ứng sau kiểm quyền. Báo cáo tĩnh chỉ đọc, liên kết về nguồn trực tiếp nếu được cấp quyền.

### 3. Từ 55 kịch bản đến màn hình cần kiểm

Mã KB thuộc [phụ lục kế hoạch](https://github.com/longnh59/ew_model/blob/444b3a192febabfc9e513e75b2b69c34f481eb67/docs/tham_dinh_c3af007/THAM_DINH_c3af007.md#kich-ban). Đây là ma trận đề xuất theo nhóm, không phải kết quả đã chạy. KB-12/13/14/34/53/54/55 vẫn là bảy đề xuất cần xác nhận.

| Mã KB | Nơi phát hiện | Bằng chứng tối thiểu trên UI | Ca kiểm chứng |
|---|---|---|---|
| 01–04 · Kịp thời | Ca trực, chi tiết lần chạy | Lần thu cuối, tiến độ, ETA, giờ sử dụng, kỳ thiếu và độ trễ | U01, U03, UC-52 |
| 05–09 · Khối lượng | Lưới và Phân đoạn | Kỳ chốt, đơn vị, danh mục hiệu lực, tổng và từng nhóm | U02, UC-53 |
| 10–14 · Cấu trúc | Tài sản, Phụ thuộc | Khác biệt schema, cột học lại, tác động đến đích | U08, UC-54 |
| 15–20 · Phân phối | Chi tiết kiểm tra | Mẫu số, dải, phương pháp, mùa vụ, điểm bị loại | U02, UC-23/30/32 |
| 21–28 · Quy tắc nghiệp vụ | Bằng chứng sự cố | Mã quy tắc trong chi tiết, tổng vi phạm, phiên bản tham chiếu, số đối soát | U02, U04 |
| 29–34 · Luồng xử lý | Lần chạy và Phụ thuộc | Kỳ nguồn/đích, run ID, tỷ lệ vào/ra, tính chất phép join | U01, U08 |
| 35–40 · Vận hành | Nguồn và lịch, Ca trực | Heartbeat, số ngày còn lại, giới hạn, lần thành công gần nhất | U01, U07 |
| 41–46 · Quản trị | Tài sản, Nhật ký | Số vi phạm và phạm vi đã lọc, không hiển thị dòng thô | U05, U07 |
| 47–49 · Dữ liệu mô hình | Kiểm tra theo bảng | Phiên bản đặc trưng, cỡ mẫu, drift riêng với độ chính xác mô hình | U02, U06 |
| 50–55 · Việt Nam | Phân đoạn và Quy tắc | Quy tắc Unicode, ngày hiệu lực, phiên bản danh mục địa giới | U02, U06 |

### 4. Tiêu chí sẵn sàng cho từng bước

| Thời điểm | Đầu vào | Bằng chứng và điều kiện |
|---|---|---|
| Duyệt trước khi dựng mẫu | D01–D12 | Mỗi mục ghi Duyệt, Sửa hoặc Chờ. Mục sửa phải ghi nội dung muốn thay. Mục chờ phải ghi người chốt dự kiến và phần bị ảnh hưởng. Chỉ dựng phần được duyệt rõ ràng. |
| Kiểm mẫu trước lập trình | U01–U08 | Người điều phối dùng đề bài không lộ đáp án, không gợi ý vị trí. Mỗi người thực hiện lần đầu độc lập. Bấm giờ tới kết quả đúng. Nếu cần trợ giúp hoặc hết thời lượng buổi mà chưa xong thì tính chưa đạt. Tính trung vị thời gian trên các lượt đúng, báo riêng số thất bại. |
| Trước pilot | Các kiểm thử tích hợp | Mỗi tiêu chí có ảnh hoặc kết quả API đã ẩn dữ liệu, bằng chứng thay đổi trước/sau, kiểm tra chéo vai trò và lỗi. Không lấy điểm trung bình bù cho hành động trái quyền, sai trạng thái P1, báo đã giao giả hay lộ dữ liệu. |
| Khi sửa tiêu chí | Chủ nhiệm sản phẩm, người vận hành và đầu mối kỹ thuật cần được chỉ định | Ghi thay đổi, lý do, ai chốt, phiên bản, ngày xem lại, phép thử chịu tác động. Giữ số DS, UC, Q cũ. Không tự quyết thay Q nghiệp vụ. |

**Bài thử bổ sung cho kiến trúc thông tin.** Trước khi đưa hình có màu, đưa danh sách chỉ có tên nhóm và hỏi từng người sẽ tìm ở đâu để tiếp nhận P1, xem kế hoạch AI chờ duyệt, xem cấu trúc đã đổi, tra lần chạy và chỉnh kênh nhận. Ghi lựa chọn đầu, số lần quay lại, tên gây nhầm. Mục tiêu thí điểm đề xuất ít nhất 4/5 người đúng nhóm ngay lần đầu cho từng việc. Nếu kém, sửa tên hoặc điểm đặt trước khi đổi màu hay thêm menu.

### 5. Mẫu gửi phản hồi

- Người đánh giá, vai trò và phạm vi được xem …
- Duyệt các mã …
- Sửa mã … vì …, điều kiện thay thế …
- Chờ mã …, đầu mối dự kiến …, mốc xem lại …
- Tác vụ quan trọng bị thiếu …
- Màn hình cần xem lại ở độ phân giải …
- Quyết định vòng này …  (chỉ duyệt phạm vi dựng mẫu, chưa nghiệm thu triển khai)

| Lượt thử | Vai trò | Mã U | Lựa chọn đầu | Hoàn thành không trợ giúp | Giây | Sai lệch, mức độ | Bằng chứng | Việc sửa, người phụ trách |
|---|---|---|---|---|---|---|---|---|
| … | … | … | … | … | … | … | … | … |
