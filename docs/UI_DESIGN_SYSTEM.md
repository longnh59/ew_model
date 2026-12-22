# Bộ quy tắc thiết kế giao diện dq_ew

| Thông tin | Giá trị |
|---|---|
| Loại tài liệu | Quy chuẩn thiết kế giao diện (design system) |
| Phạm vi áp dụng | `live_lab/ui_template.html`, `dq_ew/dashboard.py` và mọi màn hình mới của dq_ew |
| Hệ thiết kế gốc | Carbon Design System của IBM, giấy phép Apache 2.0 |
| Font | IBM Plex Sans, IBM Plex Mono, giấy phép SIL Open Font License 1.1 |
| Màn hình mẫu | `docs/ui_prototype/index.html` |
| Trạng thái | Đã duyệt định hướng D01–D12 cho nguyên mẫu live_lab. [Tiếp quản và nghiệm thu](ANTIGRAVITY_UI.md) |

## 1. MỤC ĐÍCH VÀ NGUYÊN TẮC CHỌN HỆ THIẾT KẾ

Tài liệu này xác định quy tắc bắt buộc về bố cục, màu, chữ, thành phần và cách hiển thị số liệu cho giao diện dq_ew. Agent hoặc người phát triển dùng tài liệu này làm tiêu chí thiết kế và nghiệm thu; giao diện hiện tại (commit `78336ff`) trộn ba phong cách (Primer, Carbon, Grafana) và không có quy tắc chung.

dq_ew áp dụng ngôn ngữ thiết kế Carbon vì ba lý do: Carbon được thiết kế cho ứng dụng nghiệp vụ dày dữ liệu (bảng, trạng thái, bảng điều khiển); Carbon có hướng dẫn trạng thái kết hợp hình dạng và màu, đáp ứng WCAG 2.1 AA; và IBM Knowledge Catalog, công cụ quản trị siêu dữ liệu trong cùng phạm vi công việc, cũng dùng Carbon, nên người dùng quen cách thao tác.

dq_ew chỉ dùng lại token (màu, cỡ chữ, khoảng cách) và quy tắc thành phần của Carbon, viết lại bằng CSS thuần. Không dùng thư viện React của Carbon, không tải tài nguyên từ CDN (ràng buộc RB-04 trong `docs/KE_HOACH_SUA_LOI.md`), không dùng logo hay thương hiệu IBM.

| Phương án đã xem xét | Lý do không chọn |
|---|---|
| GitHub Primer | Hướng tới công cụ cho lập trình viên; hướng dẫn bảng dữ liệu và trạng thái giám sát ít hơn Carbon |
| Grafana | Là sản phẩm, không phải hệ thiết kế dùng lại được; phù hợp biểu đồ, không phù hợp màn hình cấu hình |
| Material Design | Thành phần thưa, khoảng trắng lớn, không phù hợp màn hình nhiều bảng |
| Tự đặt quy tắc riêng | Tốn công duy trì; dễ lặp lại tình trạng không nhất quán hiện nay |

## 2. TOKEN

Mọi giá trị màu, chữ và khoảng cách trong CSS lấy từ biến token dưới đây. Rule CSS không được chứa mã màu hoặc cỡ chữ viết trực tiếp (DS-01).

### 2.1. Màu nền và chữ (Enterprise Indigo)

Giao diện có hai chủ đề: Sáng (nền dịu xanh-xám, nhấn Indigo) và Tối (xanh than sâu Deep Indigo/Slate).

| Token | Sáng | Tối | Dùng cho |
|---|---|---|---|
| `--background` | `#f4f6fb` | `#0d111d` | Nền trang |
| `--layer-01` | `#ffffff` | `#151c2f` | Thẻ, bảng, khung nội dung |
| `--layer-02` | `#eef2fa` | `#1e2842` | Hàng tiêu đề bảng, vùng lồng trong thẻ |
| `--layer-hover` | `#e4e9f7` | `#253152` | Hàng bảng khi rê chuột |
| `--border-subtle` | `#dde3f0` | `#273456` | Đường kẻ, viền thẻ |
| `--border-strong` | `#94a3b8` | `#64748b` | Viền ô nhập |
| `--text-primary` | `#111827` | `#f1f5f9` | Chữ chính |
| `--text-secondary` | `#475569` | `#cbd5e1` | Nhãn, chú thích |
| `--text-on-color` | `#ffffff` | `#ffffff` | Chữ trên nút màu |
| `--interactive` | `#4338ca` | `#a5b4fc` | Nút chính, liên kết, viền focus |
| `--shell` | `#1e1b4b` | `#090d18` | Thanh tiêu đề trên cùng |
| `--dom-ansinh`, `--dom-yte`, `--dom-dancu`, `--dom-thue`, `--dom-nganhang`, `--dom-giaoduc` | 6 màu nhấn định danh Domain | 6 màu sáng tương ứng | Chấm màu chip Domain, viền trái thẻ Domain |

### 2.2. Màu ngữ nghĩa (trạng thái)

| Token | Sáng | Tối | Ý nghĩa duy nhất |
|---|---|---|---|
| `--support-error` | `#dc2626` | `#fb7185` | FAIL, sự cố P1 |
| `--support-warning` | `#f59e0b` | `#fbbf24` | WARN, sự cố P2 (luôn đi kèm viền hoặc chữ đậm) |
| `--support-success` | `#16a34a` | `#4ade80` | PASS |
| `--support-info` | `#4338ca` | `#a5b4fc` | Thông tin, sự cố P3 |
| `--support-neutral` | `#94a3b8` | `#94a3b8` | SKIP, SHADOW, chưa có dữ liệu, P4 |

Cặp chữ và nền theo D08–10 dùng `--ink-error` trên `--bg-error`, `--ink-pass` trên `--bg-success`, `--text-warning` trên `--bg-warning`, `--ink-neutral` trên `--bg-neutral`. Kiểm tra tự động cả hai chủ đề trong test_UI05. Mục tiêu WCAG 2.2 AA cần kiểm thêm tương tác và bố cục.

**DS-02.** Màu ngữ nghĩa chỉ dùng cho trạng thái và mức ưu tiên. Tier, tên bảng, nhóm metric và mọi thuộc tính không phải trạng thái không được dùng các màu này.

**DS-03.** Tier hiển thị bằng thẻ viền xám, phân biệt bằng nhãn chữ (`T1`…`T4`), không phân biệt bằng màu.

### 2.3. Chữ

| Token | Cỡ / dòng | Độ đậm | Dùng cho |
|---|---|---|---|
| `--type-heading-04` | 28 / 36 px | 400 | Số KPI |
| `--type-heading-03` | 20 / 28 px | 400 | Tiêu đề trang |
| `--type-heading-02` | 16 / 24 px | 600 | Tiêu đề thẻ |
| `--type-heading-01` | 14 / 18 px | 600 | Tiêu đề cột bảng, tiêu đề nhóm |
| `--type-body-01` | 14 / 20 px | 400 | Nội dung chính, ô bảng |
| `--type-label-01` | 12 / 16 px | 400 | Nhãn ô nhập, chú thích, thời điểm cập nhật |
| `--type-code-01` | 12 / 16 px | 400 (Plex Mono) | ID monitor, mã metric |

**DS-04.** Font chính là IBM Plex Sans, font mã là IBM Plex Mono, tự host tại `live_lab/static/fonts/` (bản cắt gọn Latin và tiếng Việt). Không dùng cỡ chữ ngoài bảng trên. Nội dung chính không nhỏ hơn 14 px; 12 px chỉ dùng cho nhãn và chú thích.

**DS-05.** Plex Mono chỉ dùng cho: ID monitor, mã MET/RULE/DEC, giá trị JSON, câu SQL. Tên bảng, ngày, số đo hiển thị bằng Plex Sans với `font-variant-numeric: tabular-nums`.

**DS-06.** Không dùng `text-transform: uppercase`. Tiêu đề cột viết hoa chữ cái đầu.

### 2.4. Khoảng cách, bo góc, độ cao

| Token | Giá trị |
|---|---|
| `--spacing-02` … `--spacing-09` | 4, 8, 12, 16, 24, 32, 40, 48 px |
| Bo góc | 10 px cho thẻ/khung KPI; 6 px cho nút, ô nhập, sub-tab; 12–16 px cho thẻ/chip trạng thái |
| Bóng đổ | `--shadow-sm` dịu nhẹ cho thẻ/KPI; `--shadow-md` cho menu thả xuống và ngăn kéo |

**DS-07.** Khoảng cách giữa các phần tử chỉ dùng các giá trị `--spacing-*`.

## 3. BỐ CỤC VÀ ĐIỀU HƯỚNG

**DS-10. Khung giao diện.** Thanh tiêu đề trên cùng cao 48 px, nền `--shell`, gồm nút thu gọn menu, logo EW và nhãn môi trường, ô tìm nhảy nhanh (`Ctrl+K`), thời điểm dữ liệu mới nhất, nút làm mới và nút chuyển chủ đề. Thanh điều hướng bên trái rộng 224 px (thu gọn còn 64 px), nền `--layer-01`.

**DS-11. Năm nhóm công việc.** Giữ mã trang cũ. Mỗi chức năng có một nơi quản lý chính. Điều hướng cấp hai nằm cạnh nhau theo tác vụ. Dưới 1180 px dùng menu mở theo yêu cầu, từ 1180 đến 1439 px mặc định thu gọn và từ 1440 px mở rộng. Lựa chọn cá nhân được ưu tiên.

| Nhóm | Nội dung |
|---|---|
| Giám sát | Ca trực, Lưới theo ngày, Phân đoạn |
| Sự cố | Hồ sơ, lọc chờ duyệt, bằng chứng, lịch sử và kế hoạch AI |
| Tài sản | Danh mục và Tier, Kiểm tra, Phụ thuộc |
| Báo cáo | Lần chạy, Bàn giao ca, Lịch sử thay đổi, Lịch sử AI |
| Thiết lập | Nguồn, Lịch, Ngưỡng, Chính sách, Kênh gửi, Mô hình |

Phòng thử chỉ xuất hiện trong Lab. Đọc [D01–D12 và U01–U08](EW_UI_Design_Review.md) để đối chiếu TOGAF, C4, trạng thái và hành vi đã chọn. Tài liệu này mô tả đích thiết kế. Bảng tiến độ trong hướng dẫn tiếp quản nêu rõ phần chưa nghiệm thu.

**DS-12. Số đếm trên điều hướng.** Chỉ mục Sự cố có số đếm, bằng số sự cố gốc đang mở. Không đặt số đếm có định nghĩa khác lên điều hướng.

**DS-13. Bố cục trang.** Mỗi trang gồm: tiêu đề trang (`--type-heading-03`) kèm một dòng mô tả; hàng KPI (nếu có); nội dung. Chiều rộng nội dung tối đa 1584 px, lưới 16 cột.

**DS-14. Chi tiết.** Xem hoặc sửa một đối tượng (sự cố, monitor, bảng) mở ngăn kéo bên phải rộng 640 px trên desktop, toàn khung dưới 1180 px; không chuyển trang, không dùng hộp thoại cho biểu mẫu dài.

### 3.1. Bố cục phong cách Apache Airflow trên nền Carbon (DS-15..DS-18)

Giữ nguyên toàn bộ token màu, chữ, khoảng cách và quy tắc nghiệm thu Carbon (`NT-01..NT-06`), đồng thời áp dụng cấu trúc trực quan của Apache Airflow cho giám sát bảng đa CSDL:

- **DS-15. Airflow Grid View (Bảng × Ngày).** Ca trực mở hàng đợi trước. Lưới theo ngày ở ngay cạnh, cho phép đặt làm mặc định, gồm thanh lọc theo Domain ở trên, biểu đồ cột chồng số kết quả lỗi/cảnh báo/đạt theo từng ngày, cột trái cố định nhóm theo Domain kèm nhãn loại CSDL (`SQLite`, `PostgreSQL`, `ClickHouse`, `Oracle`, `SingleStore`, `SQL Server`, `DuckDB`), và lưới ô vuông trạng thái `24×24 px` (`PASS`/`WARN`/`FAIL`/`SKIP`/`NONE`) đánh dấu ô đang chọn bằng viền `--interactive`.
- **DS-16. Split Inspector Panel.** Bên phải Airflow Grid đặt bảng chi tiết chia đôi (`400 px` trên màn hình rộng, tự xếp xuống dưới dưới `1180 px`) gồm 4 tab, thêm Đặc tả chỉ đọc bên cạnh `Chi tiết` (monitor và sự cố trong ngày của ô đang chọn), `Monitor & Biểu đồ` (danh sách monitor và biểu đồ chuỗi thời gian + dải dự báo), `SQL` (câu lệnh SQL push-down sinh theo dialect CSDL của domain).
- **DS-17. Airflow Graph View (`#p-lineage`).** Sơ đồ phụ thuộc có bộ lọc Domain ở thanh công cụ; mỗi thẻ bảng có thanh nhấn trạng thái dọc `4 px` ở cạnh trái (`--support-error`, `--support-warning`, `--support-success`), nhãn loại CSDL và tóm tắt Tier/monitor/dòng/sự cố; bấm nút bất kỳ mở ngăn kéo chi tiết bên phải kèm liên kết chuyển về ô mới nhất trên Grid.
- **DS-18. Kết nối đa CSDL & Nạp Domain (`#p-sources`).** Quản lý danh sách kết nối `cfg_connections` không lưu bí mật trực tiếp, hỗ trợ `Kiểm tra kết nối`, `Xem SQL (Dry-Run)` cho cả 7 dialect (`sqlite`, `duckdb`, `postgresql`, `mysql_singlestore`, `sqlserver`, `oracle`, `clickhouse`), và chuyển nạp dữ liệu mẫu sang Phòng thử.
- **DS-19. Cây khám phá tài sản kiểu OpenMetadata Explore (`#p-grid`).** Thay thế dải chip ngang bằng thanh điều hướng biểu tượng mảnh `64 px` ngoài cùng kết hợp cột **Explore Tài sản** `228 px` có thể ẩn/hiện: lọc tìm nhanh, chuyển 3 trục phân nhóm (`Domain` | `CSDL` | `Tier`), lọc trạng thái (`Tất cả` | `Có lỗi` | `Cảnh báo` | `Ổn định`), mở/đóng từng nhóm để chọn thẳng bảng, cùng **Breadcrumb** định vị và tab **Đặc tả** chỉ đọc (`cfg_assets`) ngay trong Split Inspector.

## 4. TRẠNG THÁI VÀ MỨC ƯU TIÊN

**DS-20.** Trạng thái hiển thị bằng biểu tượng hình dạng và nhãn chữ, không chỉ bằng màu. Người dùng không phân biệt màu vẫn đọc được.

| Trạng thái | Biểu tượng | Màu | Nhãn |
|---|---|---|---|
| FAIL | Hình tròn đặc có dấu ✕ | `--support-error` | Lỗi |
| WARN | Tam giác có dấu ! | `--support-warning` | Cảnh báo |
| PASS | Hình tròn có dấu ✓ | `--support-success` | Đạt |
| SKIP / SHADOW | Hình tròn rỗng | `--support-neutral` | Đang học |
| Không có monitor | Dấu – | `--text-secondary` | Không áp dụng |

**DS-21.** Mức ưu tiên hiển thị bằng thẻ có nền màu ngữ nghĩa và chữ `P1`…`P4`: P1 `--support-error`, P2 `--support-warning`, P3 `--support-info`, P4 `--support-neutral`.

**DS-22.** Ô ma trận sức khỏe hiển thị biểu tượng trạng thái và số lượng kết quả bất thường (ví dụ "✕ 34"). Ô "Đạt" không tô nền; chỉ ô Lỗi và Cảnh báo có nền nhạt, để mắt người xem dừng ở chỗ có vấn đề.

## 5. THÀNH PHẦN

### 5.1. Nút

| Loại | Dùng cho | Quy tắc |
|---|---|---|
| Chính (primary) | Một hành động chính mỗi vùng: Lưu, Tạo monitor | Nền `--interactive`; tối đa một nút chính trong một thẻ |
| Phụ (secondary) | Hủy, Làm mới | Nền `--layer-02` |
| Không nền (ghost) | Hành động trên từng dòng bảng | Chỉ chữ, không viền |
| Nguy hiểm (danger) | Xóa, đóng sự cố | Chỉ xuất hiện trong ngăn kéo chi tiết hoặc hộp xác nhận; không đặt trên từng dòng bảng (DS-30) |

**DS-31.** Nhãn nút là động từ đầy đủ, không viết tắt (không dùng "Gợi ý Mon").

### 5.2. Bảng dữ liệu

**DS-32.** Chiều cao dòng 40 px (Carbon "medium"); bảng cấu hình dày có thể dùng 32 px. Tiêu đề cột nền `--layer-02`, chữ `--type-heading-01`.

**DS-33.** Cột số canh phải, dùng `tabular-nums`. Cột trạng thái, mức ưu tiên, Tier canh trái, dùng thành phần ở Mục 4.

**DS-34.** Hành động theo dòng gom vào nút menu "⋯" ở cuối dòng. Bấm vào dòng mở ngăn kéo chi tiết.

**DS-35.** Bảng trên 25 dòng có phân trang hoặc thanh lọc; bảng có ô tìm kiếm khi trên 10 dòng.

**DS-36.** Sự cố gốc và sự cố con hiển thị dạng cây: dòng sự cố gốc có nút mở rộng, sự cố con thụt lề 32 px bên dưới.

### 5.3. Biểu mẫu

**DS-40.** Mỗi trường có nhãn phía trên (`--type-label-01`), ô nhập cao 40 px, viền dưới `--border-strong`. Thông báo lỗi hiển thị ngay dưới trường, màu `--support-error`.

**DS-41.** Tham số có cấu trúc (params của monitor, giá trị DEC) hiển thị bằng trường nhập riêng theo schema; ô JSON thô chỉ có trong chế độ "Nâng cao" và có kiểm tra cú pháp trước khi lưu.

**DS-42.** Mỗi tham số DEC hiển thị kèm ID, mô tả, nguồn (Tài liệu / Tự đặt) và khoảng hợp lệ.

### 5.4. Thông báo

**DS-43.** Kết quả thao tác hiển thị bằng thông báo dạng thẻ (toast) ở góc trên phải, có biểu tượng trạng thái, tự ẩn sau 5 giây; lỗi không tự ẩn.

**DS-44.** Thao tác không hoàn tác được (xóa, đóng sự cố, chạy agent) có hộp xác nhận nêu rõ đối tượng và hậu quả.

## 6. HIỂN THỊ SỐ LIỆU

| ID | Quy tắc |
|---|---|
| DS-50 | Ngày hiển thị `dd/mm/yyyy`, ngày giờ `dd/mm/yyyy HH:mm`, múi giờ `+07:00`; không ngắt dòng (`white-space: nowrap`). Dữ liệu lưu vẫn theo ISO 8601. |
| DS-51 | Số đếm dùng dấu chấm phân tách hàng nghìn theo tiếng Việt (1.518.798). |
| DS-52 | Tỷ lệ hiển thị dạng phần trăm, 2 chữ số thập phân (7,97%). Điểm z và PSI: 2 chữ số thập phân. |
| DS-53 | Trục Y của metric tỷ lệ có miền [0; 1] (hoặc 0–100%); trục Y của số đếm bắt đầu từ 0, trừ khi biểu đồ chỉ nhằm thể hiện dao động. |
| DS-54 | Biểu đồ chuỗi thời gian có: đường giá trị, dải dự báo (vùng tô nhạt), điểm bất thường có biểu tượng theo DS-20. Chú giải luôn hiển thị. |
| DS-55 | Mỗi con số KPI có nhãn nêu đúng định nghĩa và nguồn (ví dụ "Sự cố gốc đang mở", không ghi "Sự cố"). |
| DS-56 | Không hiển thị chỉ số đánh giá mô hình (precision, recall, tỷ lệ FAIL sai) khi không có dữ liệu đáp án (ground truth); hiển thị "Không áp dụng" kèm lý do. |

## 7. TRỢ NĂNG

| ID | Quy tắc |
|---|---|
| DS-60 | Độ tương phản chữ/nền ≥ 4,5:1, thành phần giao diện ≥ 3:1, ở cả hai chủ đề. |
| DS-61 | Mọi thao tác dùng được bằng bàn phím; viền focus 2 px `--interactive`. |
| DS-62 | Biểu tượng không có chữ đi kèm phải có `aria-label`. Bảng dùng thẻ `<th scope>`. |
| DS-63 | Không truyền đạt thông tin chỉ bằng màu (xem DS-20). |

## 8. NGHIỆM THU

Một màn hình đạt khi thỏa mãn toàn bộ điều kiện dưới đây.

| ID | Điều kiện | Cách kiểm |
|---|---|---|
| NT-01 | CSS không chứa mã màu ngoài khối khai báo token | `grep` mã `#xxxxxx` ngoài `:root` và `[data-theme]` trả về 0 dòng |
| NT-02 | Không dùng cỡ chữ ngoài bảng 2.3 | `grep font-size` chỉ trả về biến token |
| NT-03 | Không dùng `text-transform: uppercase` | `grep` trả về 0 dòng |
| NT-04 | Không tải tài nguyên ngoài | Không có `http://` hoặc `https://` trong `<link>`, `<script>`, `@font-face` |
| NT-05 | Tương phản đạt DS-60 | Kiểm bằng axe-core hoặc công cụ tương đương trên Playwright, 0 lỗi mức "serious" |
| NT-06 | Ảnh chụp chế độ Sáng và Tối ở 1440 px và 1280 px không có nội dung bị cắt hoặc ngắt dòng sai | So ảnh chụp |

## 9. NỘI DUNG CẦN XÁC NHẬN

| ID | Nội dung | Mục chịu ảnh hưởng | Trạng thái |
|---|---|---|---|
| QD-01 | Chấp thuận dùng ngôn ngữ thiết kế Carbon và font IBM Plex | Toàn bộ tài liệu | Duyệt D08 |
| QD-02 | Chủ đề mặc định khi mở giao diện (Sáng hay Tối) | DS-10 | D09, theo hệ điều hành lần đầu rồi nhớ lựa chọn |
| QD-03 | Có cần tuân theo nhận diện của đơn vị (logo, màu chủ đạo) không | DS-10, bảng 2.1 | D09, giữ nhận diện dự án |

Giá trị token tại Mục 2 lấy theo tài liệu công khai của Carbon Design System (chủ đề g10, g100); chưa đối chiếu với phiên bản Carbon mới nhất.
