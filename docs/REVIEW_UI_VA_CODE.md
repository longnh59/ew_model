# Review giao diện và mã nguồn dq_ew

**Phạm vi:** nhánh `main` tại commit `1151583`. Gồm:
- giao diện web `live_lab/ui_template.html` và `live_lab/web_app.py`;
- mã nguồn trong `dq_ew/`, `live_lab/` và `datamind_deploy/`.

**Cách thực hiện:**
- Nạp 60 ngày dữ liệu lab và 5 domain, chạy UI, rồi chụp 12 màn hình ở kích thước 1440×900. Không có lỗi console.
- Đọc mã các luồng ghi dữ liệu, thực thi SQL, gửi cảnh báo và đồng thời (concurrency).
- Chạy lại toàn bộ bộ test CI. Kết quả: 3 nhóm đều `OK`, có 1 `ResourceWarning: unclosed database`.

**Quy ước:** tài liệu này chỉ liệt kê vấn đề (issue), chưa sửa mã. Mức độ được phân như sau:

| Mức độ | Ý nghĩa |
|---|---|
| Cao | Lỗi bảo mật, mất dữ liệu, hoặc sai kết quả cảnh báo |
| Trung bình | Lỗi vận hành, hoặc gây hiểu nhầm cho người dùng |
| Thấp | Ảnh hưởng đến bảo trì hoặc trải nghiệm |

---

## Phần A. Đánh giá thiết kế giao diện

### A.1. Ấn tượng chung

Giao diện có nền tảng tốt:
- dùng bộ token Carbon và font IBM Plex nhất quán;
- có mẫu "danh sách + ngăn chi tiết" (split inspector);
- có cây sự cố gốc/con và lineage chia theo tầng.

Vấn đề lớn nhất nằm ở cách tổ chức thông tin. Menu đang chia theo **thành phần hệ thống** (Airflow Grid, DEC, K-01..K-05, AI Ops). Cách chia hợp lý hơn là theo **việc người dùng cần làm**: xem hôm nay có gì hỏng, xử lý sự cố, quản lý bảng, rồi thiết lập. Hệ quả:
- trang Tổng quan bị quá tải;
- cùng một sự cố phải mở ở 2 nơi (Sự cố và AI Ops);
- các nút sinh dữ liệu giả nằm cạnh nút cấu hình thật.

### A.2. Khả năng sử dụng (usability)

| ID | Phát hiện | Mức độ | Đề xuất |
|---|---|---|---|
| UX-01 | Trang Tổng quan xếp chồng 6 lớp trên một màn hình: hướng dẫn "Luồng 5 bước", 4 thẻ KPI, 7 chip domain, 3 tab xem (Grid / Ma trận / 34 Tỉnh), lưới và inspector. Thứ người dùng nhìn thấy đầu tiên là khung hướng dẫn, không phải tình trạng sự cố. | Cao | Chỉ hiện "Luồng 5 bước" ở lần dùng đầu (hoặc chuyển vào trang Trợ giúp). Đưa "P1 đang mở / quá hạn SLA" lên vị trí đầu tiên. Ma trận và 34 Tỉnh chuyển thành chế độ xem trong trang chi tiết bảng. |
| UX-02 | Số sự cố không khớp giữa các vị trí: badge menu ghi 36, KPI ghi "36 gốc" và "33 con · 69/69", chip domain ghi "Tất cả · 69", trang Sự cố ghi "36 gốc, 33 con". Người dùng không biết 36 hay 69 mới là số cần xử lý. | Cao | Thống nhất một định nghĩa: sự cố cần xử lý = sự cố gốc đang mở. Mọi badge và chip dùng chung con số này; sự cố con chỉ hiện trong chi tiết. |
| UX-03 | Nút có tác dụng phụ lớn đặt cạnh nút cấu hình: "Nạp cả 5 domain mới (45 ngày)" nằm cạnh "Lưu sources.json"; mỗi thẻ domain có "Nạp lại 45 ngày". Các nút này **sinh lại dữ liệu giả lập** (CON-01), không có hộp xác nhận và không yêu cầu quyền. | Cao | Gom mọi chức năng sinh dữ liệu, tiêm lỗi (fault) và chạy thử K-01..K-05 vào khu "Phòng thử (Lab)". Khu này ẩn khi chạy ở chế độ production. |
| UX-04 | Dùng thuật ngữ nội bộ và mã tài liệu làm nhãn chính: "Airflow Grid", "Split Inspector", "Tham số DEC", "SHADOW/ACTIVE (DEC-14/15)", "MET-25 / OP-06", "SC mở", "FA 0", "K-01..K-05", "metrics.db", "cfg_connections". | Trung bình | Nhãn chính dùng ngôn ngữ nghiệp vụ, ví dụ "Sức khỏe theo ngày", "Ngưỡng cảnh báo", "Đang học / Đang cảnh báo", "Sự cố mở", "Báo nhầm". Mã DEC/MET chuyển vào tooltip hoặc cột phụ dành cho admin. |
| UX-05 | Trang Monitor có 78 dòng, cao 4330 px. Cột bị bóp méo: tiêu đề "Bả t", tên bảng bị ngắt giữa chừng ("dc_biendong_nhank hau"), "Mặc định" xuống dòng, Tier hiển thị "1\|2\|3\|4". | Trung bình | Không cần danh sách monitor toàn cục làm màn hình chính. Monitor nên hiện theo bảng (tab "Monitor" trong chi tiết bảng). Nếu giữ danh sách toàn cục thì gom nhóm theo bảng và cho thu gọn. |
| UX-06 | Tham số DEC được nhập dưới dạng JSON thô trong ô text (`{"1":3.5,"2":4,"3"...`), bị cắt hiển thị. Mỗi dòng có một nút "Lưu" riêng. | Trung bình | Mỗi khóa con là một ô số riêng, có đơn vị. Dùng một nút lưu chung, kèm xem trước thay đổi (diff) trước khi ghi. Giữ cột Nguồn và Khoảng hợp lệ (đây là điểm tốt). |
| UX-07 | AI Ops tách khỏi Sự cố. Người dùng phải chọn lại sự cố trong dropdown, và quy trình 3 bước (gợi ý → duyệt → thực thi) không nằm cạnh dữ liệu của sự cố. | Trung bình | Chuyển chẩn đoán, kế hoạch và lịch sử Agent vào ngăn chi tiết sự cố. Phần cấu hình LLM/ML chuyển vào Thiết lập. |
| UX-08 | Danh sách sự cố thiếu cột người xử lý, tuổi sự cố và quá hạn SLA. Mọi dòng đều có trạng thái "mới". Thao tác nằm ẩn sau nút "…". Ý nghĩa cột "Bất thường" chưa rõ. | Trung bình | Thêm cột Owner, Tuổi và Quá hạn. Ack/Assign là nút hiển thị sẵn trên dòng. Đổi tên "Bất thường" thành "Số cảnh báo". |
| UX-09 | Lưới Grid có nhãn ngày xoay dọc, khó đọc. Ô trạng thái nhỏ (khoảng 14 px). Hai màu "Bỏ qua" và "Chưa có dữ liệu" gần giống nhau. | Thấp | Nhãn ngày nằm ngang, hiện cách 3 ngày một nhãn. Tăng kích thước ô. Phân biệt các trạng thái bằng ký hiệu, không chỉ bằng màu (xem A.5). |
| UX-10 | Lineage có chữ trong thẻ khoảng 8–9 px. Khi chọn một bảng, đường lan truyền sự cố không được làm nổi bật. | Thấp | Khi chọn một bảng thì làm mờ các nút không liên quan và tô đậm đường upstream/downstream. |

### A.3. Thứ bậc thị giác

- **Chỗ thu hút mắt đầu tiên:** khung "Luồng 5 bước" và 4 thẻ KPI có viền màu. Đây là thứ tự chưa đúng: câu hỏi đầu tiên của người vận hành là "có P1 nào cần xử lý không".
- **Luồng đọc:** mắt đi từ hướng dẫn xuống KPI, rồi chip domain, tab xem, lưới. Phải cuộn qua 3 lớp mới đến dữ liệu chính, là lưới và inspector.
- **Nhấn mạnh:** một màn hình có nhiều nút primary màu tím cùng lúc. Ví dụ ở AI Ops có "Chạy mô hình ML", "Lưu cấu hình LLM" và "1. Gợi ý kế hoạch". Ở trang Kết nối, "Lưu sources.json" là primary còn hành động nguy hiểm "Nạp cả 5 domain" lại là secondary. Nguyên tắc nên dùng: mỗi màn hình chỉ có một hành động primary; hành động có tác dụng phụ dùng kiểu danger và có hộp xác nhận.

### A.4. Tính nhất quán

| Thành phần | Không nhất quán | Đề xuất |
|---|---|---|
| Tab | Tab của workspace dạng "pill" tím, còn tab chế độ xem ở Tổng quan dạng "segmented". | Dùng một kiểu tab. |
| Từ vựng trạng thái | Lỗi/Cảnh báo/Đạt cùng tồn tại với FAIL/WARN. Hoạt động/Đang học cùng tồn tại với SHADOW/ACTIVE. Trạng thái "mới" viết thường. | Lập một bảng từ vựng trạng thái duy nhất trong `docs/UI_DESIGN_SYSTEM.md`, dùng chung cho UI, thông báo và báo cáo. |
| Font monospace | Dùng cho cả mã monitor, tên bảng, loại CSDL và biến môi trường. | Chỉ dùng monospace cho định danh kỹ thuật mà người dùng có thể sao chép. |
| Style | Có 141 thuộc tính `style="..."` inline và 85 `onclick="..."` inline trong template. | Chuyển sang class trong design system và gắn sự kiện qua delegation. Việc này cũng là điều kiện để xử lý BUG-01 tận gốc. |

### A.5. Khả năng tiếp cận (accessibility)

- **Màu:** trạng thái trong Grid, Ma trận và Lineage chỉ phân biệt bằng màu xanh/vàng/đỏ. Người mù màu đỏ–lục sẽ không phân biệt được. Cần thêm ký hiệu (✓ ! ✕) hoặc hoa văn.
- **Độ tương phản:** chưa đo bằng công cụ. Cần chạy axe hoặc Lighthouse (TST-xx trong `KE_HOACH_TEST_UI.md`).
- **Vùng bấm:** ô Grid khoảng 14 px và thẻ Lineage nhỏ, đều dưới mức 24×24 px của WCAG 2.2.
- **Cỡ chữ:** chữ trong Lineage khoảng 8–9 px, tag khoảng 11 px. Nên tối thiểu 12 px.
- **Điểm tốt:** có 56 thuộc tính `aria-`, có `role="tablist"`, và SVG biểu đồ có `aria-label`.

### A.6. Điểm làm tốt

- Bảng tham số DEC hiển thị mã quyết định, nguồn (tài liệu / tự đặt / chờ xác nhận), khoảng hợp lệ, và có cảnh báo lệch giữa `live_lab` và `dq_ew/defaults.json`. Đây là cách trình bày tốt cho quản trị cấu hình.
- Cây sự cố gốc/con giúp giảm nhiễu cảnh báo.
- Ngăn chi tiết theo bảng/ngày có thứ tự Chi tiết → Monitor & Biểu đồ → SQL & Log, đúng luồng điều tra.
- Lineage chia theo tầng, có thanh màu trạng thái ở cạnh trái.
- Cấu hình LLM có nhãn "Zero raw PII" và chế độ chạy cục bộ. Thông tin này phù hợp với yêu cầu tuân thủ.
- Trang Kết nối chỉ lưu tên biến môi trường, không lưu bí mật.

### A.7. Đề xuất nhóm chức năng (kiến trúc thông tin)

**Hiện trạng.** Menu có 5 workspace chia theo thành phần kỹ thuật:
- "Lineage" đi chung với "Nạp thử";
- AI Ops tách khỏi Sự cố;
- Cấu hình gom 6 tab, dùng chung cho cả steward và admin.

**Phương án.** Chia theo việc người dùng làm, gắn với vai trò trong `KE_HOACH_DINH_DANH_PHAN_QUYEN.md`:

| Nhóm | Nội dung | Nguồn từ màn hình hiện tại | Vai trò chính |
|---|---|---|---|
| 1. Hôm nay | P1 đang mở và quá hạn SLA; lưới sức khỏe theo bảng × ngày (một chế độ xem mặc định); lọc theo domain | Tổng quan (bỏ khung 5 bước, bỏ 2 tab xem phụ) | viewer, operator |
| 2. Sự cố | Danh sách sự cố gốc. Ngăn chi tiết gồm: cảnh báo, sự cố con, lineage ảnh hưởng, chẩn đoán AI, kế hoạch xử lý (gợi ý → duyệt → thực thi), lịch sử thao tác | Sự cố + AI Ops (phần chẩn đoán, kế hoạch, Agent) | operator |
| 3. Tài sản dữ liệu | Danh mục bảng. Trang chi tiết bảng có các tab: Tổng quan (Tier, owner, hạn nạp), Monitor, Lineage, Lịch sử metric (gồm Ma trận và 34 Tỉnh), Đặc tả (chỉ đọc từ OpenMetadata theo DEC-SPEC-01, kèm đề xuất chờ steward áp dụng theo DEC-SPEC-02) | Bảng & Tier, Monitor, Lineage, Ma trận, 34 Tỉnh | steward |
| 4. Thiết lập | Kết nối & Domain; Ngưỡng & tham số; Lịch, ngày nghỉ & bảo trì; Kênh thông báo & định tuyến; Mô hình ML/LLM; Người dùng & quyền (IAM) | Cấu hình (trừ Bảng và Monitor) + phần cấu hình của AI Ops | admin |
| 5. Kiểm toán | Lần chạy, báo cáo so sánh, nhật ký thay đổi và khôi phục | Báo cáo & Kiểm toán (giữ nguyên) | admin, kiểm toán |
| Phòng thử (Lab) | Sinh dữ liệu, tiêm lỗi, chạy thử K-01..K-05, replay | Nút "Nạp…" ở Kết nối, chế độ advance/fault của `/api/run` | admin; ẩn ở production |

**Đánh đổi:**
- Phải sửa điều hướng `go(page)`/`WS_SUBTABS` và chuyển AI Ops vào ngăn chi tiết sự cố. Khối lượng thay đổi UI trung bình.
- API backend gần như giữ nguyên.

**Điều kiện áp dụng:**
- Nhóm 3, tab Đặc tả, phụ thuộc SP-1 (`DAC_TA_DAU_VAO_THU_METRIC.md`).
- Việc ẩn/hiện theo vai trò phụ thuộc IAM-01..IAM-02.
- Tách Lab phụ thuộc DM-1 (dữ liệu thật thay cho dữ liệu giả lập).

### A.8. Ưu tiên sửa giao diện

1. **Tách Phòng thử (Lab) khỏi Thiết lập và ẩn ở production (UX-03).** Tránh việc người dùng sinh lại dữ liệu giả lập trên môi trường thật.
2. **Thống nhất số sự cố và bố trí lại trang Hôm nay (UX-01, UX-02).** Đây là màn hình mở ra mỗi ngày; con số sai làm mất niềm tin vào hệ thống.
3. **Gộp AI Ops vào chi tiết sự cố, gộp Monitor và Lineage vào chi tiết bảng (UX-05, UX-07, A.7).** Giảm số lần chuyển màn hình và giảm độ dài trang Monitor.

---

## Phần B. Review mã nguồn: lỗi tiềm ẩn

| ID | Vị trí | Vấn đề | Tác động | Mức độ | Đề xuất |
|---|---|---|---|---|---|
| BUG-01 | `live_lab/ui_template.html:1002` (hàm `esc`), 16 chỗ `onclick="fn('${esc(x)}')"` (ví dụ dòng 1294, 1348, 1418, 1672, 1797); `live_lab/config_store.py:607` (`upsert_table`) | `esc()` không escape dấu `'`, trong khi giá trị được chèn vào chuỗi JS bao bởi `'`. `table_name` không được kiểm tra định dạng khi ghi. | Stored XSS. Kẻ tấn công ghi tên bảng chứa `');...//` qua `POST /api/tables` (không cần đăng nhập). Mã JS sau đó chạy trong trình duyệt của mọi người mở Grid, Lineage hoặc trang Bảng, và gọi được mọi API ghi. | Cao | (1) Server kiểm tra định danh theo regex `^[A-Za-z_][A-Za-z0-9_.]{0,127}$`. (2) `esc` thêm `'` → `&#39;`. (3) Xử lý tận gốc: bỏ `onclick` inline, dùng `data-*` và `addEventListener` (A.4). |
| BUG-02 | `live_lab/web_app.py:785` (`_actor`), toàn bộ `do_POST`/`do_DELETE`; `datamind_deploy/k8s` (HTTPRoute) | Không có xác thực. Danh tính lấy từ header `X-DQ-Actor` do client tự khai. Kênh thông báo nhận URL webhook bất kỳ. | Ai truy cập được mạng đều sửa được cấu hình, đóng sự cố, xóa bảng, và ghi audit dưới tên người khác. Webhook trỏ tới URL nội bộ có thể bị dùng để SSRF; NetworkPolicy egress hiện chỉ giảm nhẹ rủi ro này. | Cao | Theo IAM-01..IAM-03 trong `KE_HOACH_DINH_DANH_PHAN_QUYEN.md`. Trước mắt: bind `127.0.0.1` hoặc đặt sau proxy có xác thực; chỉ chấp nhận URL webhook có host trong danh sách cho phép. |
| BUG-03 | `live_lab/ai_ops.py:522–535` và `ai_ops.py:707–720` (hai bản sao giống nhau) | Guardrail cho SQL do LLM sinh ra chỉ kiểm tra tiền tố `select`/`pragma` và dấu `;`. Kết nối mở ở chế độ ghi. `PRAGMA` cho phép đổi trạng thái DB (ví dụ `journal_mode`, `user_version`, `writable_schema`). Kết quả đọc bằng `fetchall()[:10]`, tức nạp toàn bộ rồi mới cắt. Kết nối bị rò khi `execute` lỗi. | Đầu ra LLM là dữ liệu không tin cậy, nhưng chạy được câu lệnh có tác dụng phụ trên `warehouse.db`. Một câu SELECT lớn có thể làm cạn RAM và treo request. | Cao | Gộp thành một hàm. Mở bằng URI `file:...?mode=ro` kèm `PRAGMA query_only=1`. Bỏ quyền `PRAGMA` hoặc chỉ cho phép `table_info`. Dùng `fetchmany(10)`, thêm giới hạn thời gian qua `set_progress_handler`, đóng kết nối bằng `with closing(...)`. |
| BUG-04 | `live_lab/web_app.py:1049` (`/api/run`), `ThreadingHTTPServer` (dòng 1117); `datamind_deploy/k8s/01-deployment.yaml:10` (`replicas: 2`) | `/api/run` không có khóa. DAG Airflow và thao tác trên UI có thể chạy cùng một chu kỳ đồng thời. `replay()` đọc `evaluated=0` rồi mới đánh giá. Hai replica mỗi cái giữ một SQLite riêng, không dùng volume chung. | Có thể đánh giá trùng điểm metric, sinh `result`/sự cố trùng, hoặc báo `database is locked`. Với 2 replica, mỗi request thấy một trạng thái khác nhau và cảnh báo bị gửi 2 lần. | Cao | Đặt `threading.Lock` toàn cục quanh `/api/run`; nếu đang chạy thì trả 409. Đặt `replicas: 1` cho tới khi chuyển store sang PostgreSQL (CON-02). |
| BUG-05 | `live_lab/config_store.py:338` | Một kết nối SQLite dùng chung cho mọi thread (`check_same_thread=False`) và không có khóa. | Hai request ghi đồng thời làm xen kẽ giao dịch trên cùng kết nối. `commit()` của request này có thể chốt luôn phần ghi dở của request kia. Audit log có thể lệch so với dữ liệu thật. | Trung bình | Thêm `threading.Lock` cho mọi phương thức ghi của `ConfigStore`, hoặc mở kết nối theo từng request. |
| BUG-06 | `live_lab/scheduler.py:76–108` (`dispatch_outbox`) | Lỗi khi gửi webhook/email bị nuốt bằng `except Exception: pass`. `notification_delivery` luôn ghi `SENT`. Giá trị trả về `{"sent": False}` của `send_webhook`/`send_email_digest` bị bỏ qua. | Cảnh báo P1 gửi thất bại mà không ai biết và không được gửi lại. Đây là điểm hỏng âm thầm của một hệ thống cảnh báo. | Cao | Ghi `status=FAILED` kèm lỗi theo từng transport. Chu kỳ sau gửi lại các bản ghi FAILED. Hiển thị số lần gửi thất bại trên trang Hôm nay. |
| BUG-07 | `live_lab/scheduler.py:289–318` (`run_k03`, `run_k04`); `ai_ops.py:529`, `ai_ops.py:713` | Không đóng `wh`/`eng.con`. Có thể tái hiện bằng `ResourceWarning: unclosed database` khi chạy test `live_lab`. | Rò file descriptor và khóa SQLite khi server chạy lâu. | Trung bình | Dùng `with closing(...)` hoặc `try/finally`, giống cách `run_k05` đang làm. |
| BUG-08 | `live_lab/web_app.py:792` (`do_GET`), `:1083` (`do_DELETE`), `:1080` | `do_GET`/`do_DELETE` không bắt ngoại lệ. `do_POST` trả 400 cho mọi ngoại lệ, kể cả lỗi phía server. | Khi lỗi, client nhận kết nối bị ngắt thay vì JSON. Lỗi hệ thống hiển thị như lỗi nhập liệu, gây khó chẩn đoán và làm Airflow retry sai cách. | Trung bình | Bọc phần dispatch một lần: `ValueError`/`KeyError` trả 400, các lỗi khác trả 500 và ghi log. |
| BUG-09 | `live_lab/web_app.py:1036` (`"de_long"`), `ai_ops.py:206` (`"owner_data"`), chuỗi `'đã xử lý'` lặp ở `web_app.py:751,753`, `notifiers.py:95`, `dag_dq_ew_k01_k02.py:38`; `web_app.py:69` (`src_hoso_trogiup`) | Giá trị mặc định cứng: người được giao mặc định là một định danh cá nhân; trạng thái đóng không dùng `engine.CLOSED`; số ngày dữ liệu tính trên một bảng của domain an sinh. | Giao sự cố nhầm người khi client không gửi `assignee`. Nếu đổi tên trạng thái, các bộ lọc sẽ sai âm thầm. KPI "ngày dữ liệu" sai cho các domain khác. | Trung bình | Bắt buộc gửi `assignee` (thiếu thì trả 400). Dùng `engine.CLOSED` ở mọi nơi. Tính ngày dữ liệu từ `metric_point`. |
| BUG-10 | `datamind_deploy/Dockerfile:22` (healthcheck `/api/overview`), `web_app.py:62–96` | Healthcheck gọi `_get_overview`. Hàm này chạy `COUNT(*)` trên mọi bảng warehouse (khoảng 1,5 triệu dòng ở lab) và đọc file log. `_latest_dashboard()` bị gọi 2 lần. | Probe định kỳ tạo tải I/O. Khi DB bận, probe vượt `timeout=3` và container bị khởi động lại, dù bản thân ứng dụng vẫn chạy bình thường. | Trung bình | Thêm `/healthz` trả `{"ok": true}` và dùng nó cho healthcheck/liveness. |
| BUG-11 | `dq_ew/engine.py:793–797` (`replay` gọi `refresh_ml_models`) | Mô hình ML được huấn luyện lại mỗi lần `replay`, tức ở mọi chu kỳ K-03, K-04 và K-05. | Chi phí tăng theo độ dài lịch sử, chạy cả ở chu kỳ metadata vốn cần nhanh. Lỗi huấn luyện bị nuốt (`engine.py:821,827`) khiến ML âm thầm tắt. | Thấp | Chỉ huấn luyện lại ở chu kỳ daily, hoặc khi số điểm mới vượt ngưỡng. Ghi log khi huấn luyện lỗi. |
| BUG-12 | `live_lab/web_app.py:781` (`_body`) | Đọc `Content-Length` mà không giới hạn kích thước. | Một request lớn có thể làm cạn RAM của server một luồng xử lý. | Thấp | Giới hạn body, ví dụ 1 MiB; vượt thì trả 413. Ngưỡng cụ thể: Chưa xác định. |

Các vấn đề đã ghi ở tài liệu khác, không lặp lại ở đây:
- dữ liệu giả lập trong `run_daily` (CON-01);
- engine chỉ dùng SQLite (CON-02);
- `check_p1_gate` chặn toàn hệ thống thay vì theo bảng;
- các lỗi của `openmetadata_adapter` (`KE_HOACH_KET_NOI_DATAMIND.md`).

## Phần C. Đơn giản hóa và loại bỏ

| ID | Vị trí | Hiện trạng | Đề xuất | Lợi ích |
|---|---|---|---|---|
| SIM-01 | `datamind_deploy/requirements.txt` | Khai báo `redis>=5.0.0` nhưng không có mã nào import. | Xóa dòng này. | Image nhỏ hơn, bớt một dependency phải vá bảo mật. |
| SIM-02 | `datamind_deploy/notifiers.py:73` (`dispatch_notifications`) và `live_lab/scheduler.py:39` (`dispatch_outbox`) | Có 2 đường gửi cảnh báo. `dispatch_notifications` chỉ được gọi trong test, lấy 50 bản ghi mới nhất, không chống trùng và không ghi trạng thái gửi. | Xóa `dispatch_notifications` cùng test của nó. Giữ `dispatch_outbox` (sau khi sửa BUG-06). | Chỉ còn một nguồn sự thật cho việc gửi cảnh báo. |
| SIM-03 | `dq_ew/collect_s2.py:25–60` và `dq_ew/db_adapters.py` (dialect SingleStore/MySQL) | Bộ sinh SQL push-down được viết 2 lần. | Để `collect_s2.py` chỉ là CLI mỏng gọi `db_adapters.build_queries("singlestore", ...)`, hoặc xóa nếu không còn ai dùng. | Sửa một chỗ thay vì hai; tránh lệch SQL giữa hai bản. |
| SIM-04 | `live_lab/ai_ops.py:522–535` và `ai_ops.py:707–720` | Hai khối "verify SQL" giống hệt nhau. | Gộp thành `_run_readonly_sql(wh_db, sql)` khi sửa BUG-03. | Guardrail chỉ cần đúng ở một nơi. |
| SIM-05 | `live_lab/web_app.py` và `ai_ops.py` | Có hơn 20 lần `sqlite3.connect(...)`, mỗi lần tự đặt `row_factory` và tự đóng (hoặc quên đóng). | Một helper `_db(path, ro=True)` trả về context manager. | Xử lý BUG-07 tận gốc, mã ngắn hơn. |
| SIM-06 | `live_lab/web_app.py:890–1081` | Chuỗi `if u.path == ...` dài khoảng 40 nhánh trong `do_POST`. Riêng GET đã có bảng `routes` ở dòng 866. | Dùng bảng route dạng dict cho POST/DELETE giống GET. Bọc xử lý lỗi một lần (BUG-08). | Dễ đọc hơn và dễ gắn kiểm tra quyền theo route (IAM). |
| SIM-07 | `live_lab/warehouse_etl.py`, `live_lab/domains.py` (backfill), chế độ `advance`/`fault` của `/api/run`, `/api/domains/load` | Bộ sinh dữ liệu giả lập nằm trong cùng image và cùng API với luồng production. | Tách thành module lab, chỉ bật khi có cờ `DQ_LAB_MODE=1`. Dockerfile production không đóng gói module này. | Loại rủi ro UX-03 và CON-01 ở tầng mã. |
| SIM-08 | `live_lab/config_store.py:442` (`export_to_cfg_dir`), gọi sau mọi lần upsert | Cấu hình tồn tại ở 2 nơi: DB `cfg_*` và các file JSON/CSV trong `cfg_dir`. Engine đọc từ file. | Cho engine đọc trực tiếp từ `ConfigStore` và bỏ bước export. Nếu file vẫn cần cho CLI `dq_ew/run.py` thì chỉ export khi chạy lệnh đó. | Một nguồn sự thật, không còn trường hợp DB và file lệch nhau. |
| SIM-09 | Đầu vào thu thập nằm rải rác ở `sources.json`, `domains.specs`, SQL viết tay trong `collect_local.py` và `monitors.csv` | Đã ghi nhận trong SP-1 (`DAC_TA_DAU_VAO_THU_METRIC.md`). | Thực hiện theo SP-1 và SP-1b. | Không lặp lại ở đây. |
| SIM-10 | `live_lab/ui_template.html` (2528 dòng, 141 `style` inline, 85 `onclick` inline) | CSS, JS và HTML nằm trong một file. | Tách `app.css`/`app.js` vào `static/` (server đã hỗ trợ phục vụ `/static/`). Gắn sự kiện qua delegation. | Điều kiện để sửa BUG-01 tận gốc và để áp dụng A.4. |

## Phần D. Thứ tự xử lý đề xuất

| Bước | Nội dung | Lý do |
|---|---|---|
| 1 | BUG-01, BUG-03, BUG-06 | Bảo mật và cảnh báo hỏng âm thầm; mỗi lỗi chỉ cần sửa trong phạm vi nhỏ. |
| 2 | BUG-04, BUG-05, BUG-07, BUG-08, SIM-04, SIM-05 | Ổn định khi chạy đồng thời trên K8s. |
| 3 | SIM-01, SIM-02, SIM-03 | Xóa mã và dependency thừa, rủi ro thấp. |
| 4 | UX-03 cùng SIM-07 (tách Lab), UX-01, UX-02 | Thay đổi UI có tác động lớn nhất. |
| 5 | A.7 (tổ chức lại nhóm chức năng), SIM-06, SIM-08, SIM-10 | Thay đổi cấu trúc, nên làm sau khi có IAM-01 và SP-1. |

## Phần E. Điểm cần xác nhận

| ID | Câu hỏi | Ảnh hưởng |
|---|---|---|
| Q-35 | Production có cần giữ khu Phòng thử (Lab) không, hay chỉ bật ở môi trường DEV? | Quyết định phạm vi của SIM-07 và UX-03. |
| Q-36 | Kích thước body tối đa và thời gian chạy tối đa cho phép của SQL kiểm chứng là bao nhiêu? | Ngưỡng của BUG-03 và BUG-12. Hiện: Chưa xác định. |
| Q-37 | CLI `dq_ew/run.py` và `collect_s2.py` còn được dùng ngoài lab không? | Quyết định xóa hay giữ trong SIM-03 và SIM-08. |
| Q-38 | Danh sách host được phép nhận webhook lấy từ đâu (cấu hình môi trường hay `cfg_channels`)? | Phạm vi biện pháp chống SSRF của BUG-02. |
