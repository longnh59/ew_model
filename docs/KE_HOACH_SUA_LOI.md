# Kế hoạch sửa lỗi và yêu cầu đầu ra: luồng xử lý, cấu hình, giao diện dq_ew

| Thông tin | Giá trị |
|---|---|
| Loại tài liệu | Đặc tả giao việc (kế hoạch sửa lỗi kèm tiêu chí nghiệm thu) |
| Đối tượng thực hiện | Agent lập trình được giao việc |
| Người duyệt kết quả | D (Phạm Huy Long) |
| Commit được rà soát | `78336ff` (nhánh `main`) |
| Ngày rà soát | 15/12/2026 |
| Trạng thái | Chờ phê duyệt |

## 1. MỤC ĐÍCH VÀ PHẠM VI

Tài liệu này xác định các lỗi và thiếu sót đã phát hiện khi chạy lại live lab (`live_lab/scheduler.py --mode backfill --days 60`) và Web UI (`live_lab/web_app.py`), kèm yêu cầu sửa và đầu ra nghiệm thu cho từng mục. Agent thực hiện dùng tài liệu này làm đầu vào duy nhất; mục nào phụ thuộc điểm chưa xác nhận (QF-xx, Mục 7) thì làm theo hướng dẫn tại mục đó, không tự chọn giá trị.

**Trong phạm vi:** `dq_ew/engine.py`, `live_lab/*`, `live_lab/ui_template.html`, test và CI.

**Ngoài phạm vi:** `datamind_deploy/` (trừ việc tái sử dụng `notifiers.py` tại FIX-07); thay đổi giá trị DEC-01..DEC-21; nội dung `docs/KE_HOACH_TEST_UI.md` trên PR #1.

## 2. RÀNG BUỘC BẮT BUỘC VỚI AGENT

| ID | Ràng buộc |
|---|---|
| RB-01 | Làm việc trên nhánh `claude/optimistic-curie-h4l87q`. Không push lên `main`, không sửa nhánh của PR #1. |
| RB-02 | `cd dq_ew && python -m unittest test_doc test_extensions -v` phải xanh sau mỗi commit. |
| RB-03 | Không đổi giá trị số trong `dq_ew/defaults.json`, `live_lab/config/defaults.json`, `monitors.csv`. Tham số mới được thêm dưới dạng khóa cấu hình; giá trị mặc định lấy theo Mục 7. |
| RB-04 | Pha 1 chỉ dùng thư viện chuẩn Python ≥ 3.11. Giao diện không tải tài nguyên từ CDN hoặc dịch vụ ngoài. |
| RB-05 | Mỗi mục FIX/CFG/UI là một commit riêng, thông điệp commit bắt đầu bằng ID mục (ví dụ `FIX-01: ...`). |
| RB-06 | Không gửi dữ liệu ra dịch vụ bên ngoài trong test. Test LLM dùng máy chủ giả lập cục bộ như `live_lab/test_ai_ops.py`. |
| RB-07 | Thời điểm lưu theo ISO 8601 có offset `+07:00` (theo `dq_ew/README.md` §2). |

## 3. NHÓM A: LUỒNG XỬ LÝ SỰ CỐ

Nhóm A sửa các lỗi làm sai số liệu sự cố và nhãn phản hồi. Nhóm này thực hiện trước nhóm B và C vì giao diện hiển thị trực tiếp kết quả của luồng xử lý.

### FIX-01. Sự cố gốc bị xâu chuỗi không giới hạn

| Hạng mục | Nội dung |
|---|---|
| Hiện trạng | Sự cố gốc #28 (`src_hoso_trogiup`) mở ngày 04/12, đến 15/12 vẫn nhận sự cố con #29, #30, #32–#37. |
| Nguyên nhân | `engine.py` khoảng dòng 426–446: điều kiện (b) "cùng monitor trong `attach_periods`" kết hợp `last_anomaly_for = MAX(...)` làm cửa sổ gắn trượt theo mỗi lần gắn. Truy vấn chọn sự cố cha upstream (dòng 449–452) dùng cùng `last_anomaly_for` nên sự cố con cũng bị kéo theo. |
| Yêu cầu | Cửa sổ gắn (DEC-12) tính từ `first_anomaly_at` của sự cố, không tính từ `last_anomaly_for`. Bổ sung khóa cấu hình giới hạn tổng thời lượng một sự cố được nhận gắn thêm; giá trị theo QF-01. Quá giới hạn thì mở sự cố gốc mới. |
| Đầu ra | (1) Mã sửa trong `engine.py`. (2) Test `test_incident_attach_window`: chuỗi bất thường cùng monitor kéo dài vượt giới hạn tạo ra từ 2 sự cố gốc trở lên. (3) Chạy lại backfill 60 ngày, ghi số sự cố gốc/con trước và sau vào báo cáo (Mục 6). (4) Chạy lại `run.py simulate --inject all` + `replay --auto-label`; recall episode giữ 33/33. Nếu recall giảm, dừng và báo cáo, không tự hiệu chỉnh tham số. |

### FIX-02. Thời điểm mở sự cố nằm sau thời điểm hiện tại

| Hạng mục | Nội dung |
|---|---|
| Hiện trạng | Sự cố #33, #37 có `opened_at = 2026-12-16T05:05+07:00` trong khi lần chạy diễn ra lúc 15/12 02:50. |
| Nguyên nhân | `scheduler.py` dòng 54: `run_backfill` lấy `end_date = date.today()`; `collected_at` của ngày cuối được tạo bằng ngày kế tiếp 05:05. `engine.py` dòng 457 ghi `opened_at = collected_at`. |
| Yêu cầu | Backfill mặc định kết thúc tại ngày hôm qua. Engine từ chối hoặc kẹp (`clamp`) mọi `collected_at` lớn hơn thời điểm hiện tại và ghi cảnh báo vào log. |
| Đầu ra | (1) Mã sửa trong `scheduler.py`, `engine.py`. (2) Test: không bản ghi `incident`, `metric_point`, `notification` nào có thời điểm lớn hơn thời điểm chạy. (3) Truy vấn kiểm chứng sau backfill trả về 0 dòng: `SELECT id FROM incident WHERE opened_at > <thời điểm chạy>`. |

### FIX-03. Không có cơ chế tự chuyển trạng thái và cảnh báo quá hạn

| Hạng mục | Nội dung |
|---|---|
| Hiện trạng | 37/37 sự cố ở trạng thái "mới". Vòng đời chỉ đổi khi người dùng thao tác. |
| Yêu cầu | (a) Đánh dấu "đề xuất đóng" khi toàn bộ monitor của sự cố đạt PASS liên tiếp N kỳ; N theo QF-02. (b) Đánh dấu "quá hạn" khi sự cố chưa được tiếp nhận sau thời hạn theo mức ưu tiên; thời hạn theo QF-03. (c) Engine không tự đóng sự cố; đóng vẫn do người dùng thực hiện với lý do đóng theo `dq_ew/README.md` §4.4. |
| Đầu ra | (1) Hai cờ mới trên `incident` (hoặc bảng phụ) và luật cập nhật trong `engine.py`. (2) Test cho từng luật. (3) Danh sách sự cố trên UI có bộ lọc "đề xuất đóng" và "quá hạn". |

### FIX-04. Agent đóng sự cố không qua bước duyệt

| Hạng mục | Nội dung |
|---|---|
| Hiện trạng | `POST /api/ai/agent-run` với `execute=true` gọi `run_remediation_agent`; hàm này `ack`, `assign`, `close "đã sửa"` cả sự cố gốc và sự cố con (`ai_ops.py` dòng 500–530) mà không cần kế hoạch đã duyệt. Quy trình 3 bước tại `/api/ai/plan/*` bị vượt qua. |
| Yêu cầu | Mọi thao tác thay đổi trạng thái sự cố hoặc dữ liệu kho từ agent chỉ chạy qua `execute_approved_plan` với kế hoạch ở trạng thái đã duyệt. `/api/ai/agent-run` chỉ còn chế độ chạy thử (dry-run). |
| Đầu ra | (1) Mã sửa trong `ai_ops.py`, `web_app.py`, `ui_template.html`. (2) Test: gọi `/api/ai/agent-run` với `execute=true` không làm thay đổi bảng `incident`, `incident_event`, `warehouse.db`. (3) Test: `execute_approved_plan` với kế hoạch chưa duyệt trả lỗi. |

### FIX-05. Trạng thái SHADOW/ACTIVE của monitor không hiển thị

| Hạng mục | Nội dung |
|---|---|
| Hiện trạng | Bảng `monitor_state` trống sau backfill; UI không cho biết monitor nào đang SHADOW (DEC-14, DEC-15). |
| Yêu cầu | Engine ghi trạng thái của mọi monitor sau mỗi lần đánh giá: chế độ, số điểm đã học, lần đánh giá cuối, số báo động giả trong cửa sổ DEC-15. Web UI cung cấp API đọc trạng thái này. |
| Đầu ra | (1) `monitor_state` có đủ 54 dòng sau backfill. (2) Endpoint `GET /api/monitor-state`. (3) Cột trạng thái trên màn hình Cấu hình Monitors (liên quan CFG-02). |

### FIX-06. Scheduler chưa có chế độ K-05, K-06

| Hạng mục | Nội dung |
|---|---|
| Hiện trạng | Docstring `scheduler.py` và `README.md` ghi chu kỳ K-01..K-06; `--mode` chỉ có `backfill`, `daily`, `advance`, `k03`, `k04`. K-05 chỉ chạy kèm backfill. Nội dung K-06 không được định nghĩa trong repo. |
| Yêu cầu | Thêm `--mode k05` gọi bộ thu MET-28 hiện có trong `collect_local.py`. K-06 thực hiện theo QF-04; trước khi có QF-04, sửa docstring và README thành "K-01..K-05". |
| Đầu ra | (1) `--mode k05` chạy được và ghi điểm MET-28. (2) Docstring và README khớp với các chế độ thực có. (3) `register_windows_tasks.ps1` có tác vụ K-05. |

### FIX-07. Live lab chưa gửi thông báo

| Hạng mục | Nội dung |
|---|---|
| Hiện trạng | Thông báo chỉ ghi vào bảng `notification`. `datamind_deploy/notifiers.py` chưa được nối vào live lab. Kênh P1 `block_downstream` chưa có hiệu lực. |
| Yêu cầu | Live lab gọi lớp gửi thông báo sau khi engine tạo bản ghi `notification`. Mặc định dùng kênh ghi file cục bộ (`live_lab/outbox/*.jsonl`); kênh webhook/email chỉ bật khi có cấu hình (CFG-05). Bổ sung lệnh kiểm tra cổng chặn: `python scheduler.py --mode gate --table <tên>` trả exit code khác 0 khi bảng có sự cố P1 đang mở. |
| Đầu ra | (1) File outbox có đúng số thông báo bằng số bản ghi `notification`. (2) Test cho cổng chặn: có P1 mở thì exit code 1, không có thì 0. |

### FIX-08. Chưa có luồng gắn nhãn và báo cáo hiệu chỉnh trên UI

| Hạng mục | Nội dung |
|---|---|
| Hiện trạng | `report.md` và diff cấu hình (`dq_ew/README.md` §3) chỉ xem được qua CLI. |
| Yêu cầu | Màn hình Sự cố cho phép đóng với lý do đóng thuộc 4 giá trị của §4.4. Thêm màn hình xem `report.md` của lần chạy gần nhất và diff cấu hình giữa hai lần chạy. |
| Đầu ra | (1) Endpoint `GET /api/runs`, `GET /api/runs/<id>/report`. (2) Test đóng sự cố qua API ghi đúng `close_reason` và `incident_event`. |

## 4. NHÓM B: CẤU HÌNH

Nhóm B bổ sung các trường cấu hình đã có trong CSDL nhưng chưa chỉnh được trên UI, và bổ sung kiểm tra hợp lệ để cấu hình sai không làm hỏng engine.

| ID | Hiện trạng | Yêu cầu | Đầu ra |
|---|---|---|---|
| CFG-01 | Form Bảng chỉ có owner, hạn, upstream, `regulator`, `core`, `tier_override`. Năm tiêu chí tính Tier có trong `cfg_tables` nhưng không sửa được. | Form có đủ 5 tiêu chí (`c_downstream_user`, `c_data_type`, `c_deadline`, `c_downstream_count`, `c_usage`). Danh sách bảng hiển thị tổng điểm, Tier tính được, Tier hiệu lực và lý do (ngưỡng điểm, `regulator/core`, kế thừa từ bảng hạ nguồn T1, override). | Form và cột mới; test tính Tier cho 4 nhánh luật của `dq_ew/README.md` §4.3. |
| CFG-02 | Cột `params` hiện JSON thô; không xem được `alert_codes`, `seasonality`, `tiers`, `consecutive_n`. | Form monitor đổi trường nhập theo method (MAD, CUSUM, PSI, ETA, DAYS_LEFT, RULE, STATE_DIFF, HOLT_WINTERS, STL), kiểm tra hợp lệ phía máy chủ theo schema của từng method. Bảng monitor có thêm các cột trên và cột trạng thái từ FIX-05. | Schema kiểm tra trong `config_store.py`; test: lưu `params` sai kiểu bị từ chối với thông báo lỗi rõ trường. |
| CFG-03 | Màn hình DEC hiển thị 25 khóa, mỗi khóa một ô JSON, không có mô tả. | Mỗi khóa hiển thị ID DEC, mô tả, nguồn (Tài liệu / Tự đặt) lấy từ bảng `dq_ew/README.md` §4.5, và khoảng giá trị hợp lệ. `segment_sets` và `priority` có trình sửa dạng bảng. Máy chủ từ chối giá trị ngoài khoảng hợp lệ. | File metadata DEC (ví dụ `live_lab/config/dec_meta.json`); test từ chối giá trị không hợp lệ. Khoảng hợp lệ chưa có nguồn thì để trống và ghi trạng thái "Chưa xác định". |
| CFG-04 | `min_denominator` = 100 ở live lab, 1.000 ở `dq_ew` (DEC-06). | Không đổi giá trị. Hiển thị trên UI khi giá trị live lab khác `dq_ew/defaults.json`. | Cảnh báo lệch trên màn hình DEC; giá trị chốt theo QF-05. |
| CFG-05 | `channels` là chuỗi `"oncall+chat+block_downstream"`; không có người nhận. | Cấu hình kênh theo mức ưu tiên: loại kênh, đích gửi theo owner, chống gửi trùng. Bí mật (webhook token, mật khẩu SMTP) đọc từ biến môi trường, không lưu trong `config.db`. | Bảng cấu hình mới, màn hình cấu hình, test chống gửi trùng. |
| CFG-06 | `dq_ew/sources.json` (pha 2) không có trên UI. | Màn hình xem và sửa khai báo nguồn: bảng, cột, `sync_fields`. Không lưu thông tin đăng nhập. | Màn hình, API, test đọc/ghi giữ đúng cấu trúc JSON. |
| CFG-07 | `actor` mặc định `"web_ui"`; không hoàn tác được thay đổi. | Lấy `actor` từ header `X-DQ-Actor` hoặc cấu hình khởi động; thiếu thì ghi `"unknown"`. Màn hình audit có thao tác khôi phục giá trị `before_json` của một bản ghi audit, và thao tác khôi phục cũng được ghi audit. | Test khôi phục một thay đổi monitor và kiểm tra bản ghi audit mới. |
| CFG-08 | `llm_config` mặc định trỏ dịch vụ ngoài `api.xah.io`; `api_key` lưu rõ trong `config.db`; ngữ cảnh gửi LLM có `segment_key` (với GV04 là định danh người dùng). | Mặc định `api_url` rỗng (chạy bộ chẩn đoán cục bộ). `api_key` chỉ đọc từ biến môi trường `DQ_LLM_API_KEY`. `segment_key` thuộc monitor có phân đoạn người dùng được băm (SHA-256 có muối cục bộ) trước khi đưa vào ngữ cảnh. Nhãn "Zero raw PII" trên UI chỉ hiển thị khi các điều kiện trên được đáp ứng. | Test: ngữ cảnh gửi LLM không chứa giá trị `segment_key` gốc của GV04; `config.db` không chứa `api_key`. |

## 5. NHÓM C: GIAO DIỆN

Nhóm C sửa lỗi hiển thị và chuẩn hóa hệ thống thiết kế của `live_lab/ui_template.html`. Không đổi chức năng ngoài phạm vi các mục dưới đây. Mọi mục trong nhóm C tuân theo `docs/UI_DESIGN_SYSTEM.md` (quy tắc DS-xx, nghiệm thu NT-01..NT-06); màn hình mẫu tại `docs/ui_prototype/index.html` là chuẩn tham chiếu về bố cục và cách trình bày.

| ID | Hiện trạng | Yêu cầu | Đầu ra |
|---|---|---|---|
| UI-01 | Menu 7 mục trộn giám sát, cấu hình, AI. | Chia 3 nhóm có tiêu đề: Vận hành (Drill-down, Sự cố, Lineage), Cấu hình (Bảng & Tier, Monitor, Tham số DEC, Bảo trì & Lịch, Kênh thông báo, Nguồn), Phân tích (ML/LLM, Báo cáo lần chạy). | Ảnh chụp menu mới. |
| UI-02 | Badge menu "43" (số ô FAIL của ma trận), KPI "P1 đang mở 30", "Tổng đang mở 37/37": ba con số không cùng định nghĩa và không có nhãn giải thích. | Mỗi con số có nhãn đúng định nghĩa; badge menu Drill-down đổi thành số sự cố gốc đang mở. Các con số lấy từ một endpoint tổng hợp duy nhất. | Test endpoint tổng hợp so với truy vấn trực tiếp `metrics.db`. |
| UI-03 | Danh sách sự cố là bảng phẳng; sự cố con nằm lẫn với sự cố gốc. | Hiển thị dạng cây: sự cố gốc, mở rộng ra sự cố con. Nút thao tác gom vào menu theo dòng. | Ảnh chụp màn hình Sự cố. |
| UI-04 | Sơ đồ lineage bị cắt bên phải; `fct_chitra_ngay` hiển thị không hết, `rpt_tonghop_tinh_ngay` không hiển thị. | Sơ đồ tự co theo chiều rộng hoặc có cuộn ngang và nút thu phóng; hiển thị đủ 12 bảng. | Ảnh chụp ở chiều rộng 1440 px và 1280 px. |
| UI-05 | Class `.P1` và `.T1` dùng chung màu đỏ, `.P2/.T2` chung màu vàng. Trạng thái chỉ phân biệt bằng màu. Nút "Xóa" màu đỏ đặc trên mọi dòng. | Tier dùng thang màu trung tính, tách khỏi màu ưu tiên và trạng thái. Trạng thái có thêm ký hiệu (✕, !, ✓). Nút xóa chuyển sang kiểu viền hoặc vào menu dòng. Toàn bộ màu khai báo bằng biến CSS ngữ nghĩa, không dùng mã màu trực tiếp trong rule. Độ tương phản chữ/nền đạt WCAG 2.1 AA ở cả hai chế độ sáng/tối. | Bảng token màu trong báo cáo; kết quả kiểm tra tương phản. |
| UI-06 | Khai báo font `'Inter'` nhưng không nạp; cỡ chữ 11–13.5 px; font mono dùng cho cả tên bảng, ngày, chú thích; tiêu đề cột viết hoa bằng `text-transform`. | Font tự host trong repo, hỗ trợ đầy đủ tiếng Việt; tên font theo QF-06. Thang cỡ chữ cố định, nội dung chính tối thiểu 14 px. Font mono chỉ dùng cho ID và số. Bỏ `text-transform: uppercase` ở tiêu đề cột. | File font trong `live_lab/static/`; ảnh chụp trước/sau. |
| UI-07 | Ngày bị ngắt dòng ("2026-12-" / "15"); giá trị in thô `0.0796979865771812`; trục Y của tỷ lệ hiển thị số âm (GAP-07). | Ngày không ngắt dòng, định dạng `dd/mm/yyyy`. Số làm tròn theo loại metric (tỷ lệ: phần trăm 2 chữ số; số đếm: phân tách hàng nghìn). Trục Y của metric tỷ lệ có miền [0, 1]. | Ảnh chụp Drill-down và biểu đồ. |
| UI-08 | Heatmap 34 tỉnh: cả 34 tỉnh lệch dương +6% đến +14% so với mức trung tâm và đều PASS. | Phân tích nguyên nhân (xu hướng của dữ liệu giả lập so với mức trung tâm trung vị cùng thứ). Mục này chỉ yêu cầu phân tích, không sửa thuật toán. | Mục phân tích trong báo cáo (Mục 6), kèm số liệu. |

## 6. ĐẦU RA TỔNG THỂ

Agent bàn giao khi đủ các đầu ra dưới đây.

| ID | Đầu ra | Tiêu chí đạt |
|---|---|---|
| OUT-01 | Mã nguồn trên nhánh `claude/optimistic-curie-h4l87q`, một commit cho mỗi mục | Đủ commit cho các mục đã làm; mục không làm được ghi lý do tại OUT-05 |
| OUT-02 | PR draft vào `main` | Mô tả PR liệt kê ID mục và trạng thái từng mục |
| OUT-03 | Bộ test | `dq_ew`: 21 test cũ xanh. `live_lab`: thêm file test (ví dụ `live_lab/test_flow.py`, `live_lab/test_config_api.py`) phủ mọi mục có ghi "test" trong cột Đầu ra |
| OUT-04 | CI GitHub Actions | Workflow chạy toàn bộ test trên Python 3.11 và 3.13 cho mỗi push và PR |
| OUT-05 | Báo cáo kết quả `docs/BAO_CAO_SUA_LOI.md` | Bảng trạng thái từng mục (Hoàn thành / Chưa hoàn thành / Chờ QF-xx); số liệu trước/sau của FIX-01, FIX-02; kết quả `replay` trên giả lập (recall, precision, tỷ lệ FAIL sai) so với `dq_ew/README.md` §5; phân tích UI-08; danh sách điểm phát sinh mới |
| OUT-06 | Ảnh chụp giao diện `docs/screenshots/` | Đủ 7 màn hình ở chế độ sáng và tối, chiều rộng 1440 px |

Thứ tự thực hiện: FIX-02 → FIX-01 → FIX-04 → FIX-05 → FIX-03 → FIX-06 → FIX-07 → FIX-08 → CFG-01..CFG-08 → UI-01..UI-08 → OUT-04 → OUT-05, OUT-06.

## 7. NỘI DUNG CẦN XÁC NHẬN

Các điểm dưới đây chưa có giá trị trong tài liệu nguồn. Agent thực hiện mục liên quan theo cột "Xử lý tạm" và ghi rõ trong báo cáo OUT-05 rằng giá trị đang chờ xác nhận.

| ID | Nội dung cần xác nhận | Mục chịu ảnh hưởng | Xử lý tạm | Trạng thái |
|---|---|---|---|---|
| QF-01 | Thời lượng tối đa một sự cố gốc được nhận gắn thêm | FIX-01 | Thêm khóa cấu hình, giá trị mặc định bằng `attach_periods` (giữ đúng DEC-12) | Chờ xác nhận |
| QF-02 | Số kỳ PASS liên tiếp để đánh dấu "đề xuất đóng" | FIX-03 | Thêm khóa cấu hình; giá trị mặc định để trống thì luật không chạy | Chờ xác nhận |
| QF-03 | Thời hạn tiếp nhận theo P1/P2/P3 | FIX-03 | Như QF-02 | Chờ xác nhận |
| QF-04 | Nội dung chu kỳ K-06 | FIX-06 | Không làm K-06; sửa docstring và README | Chờ xác nhận |
| QF-05 | Giá trị `min_denominator` cho live lab (100 hay 1.000 theo DEC-06) | CFG-04 | Giữ nguyên giá trị hiện có | Chờ xác nhận |
| QF-06 | Font dùng cho giao diện | UI-06 | Dùng IBM Plex Sans/Mono tại `live_lab/static/fonts/` theo `docs/UI_DESIGN_SYSTEM.md` DS-04; phụ thuộc QD-01 | Chờ xác nhận |
| QF-07 | Thang màu Tier và token màu chính thức | UI-05 | Dùng token tại `docs/UI_DESIGN_SYSTEM.md` Mục 2; phụ thuộc QD-01 | Chờ xác nhận |

ID QF-xx dùng riêng cho tài liệu này để không trùng với Q-01..Q-14 trong `dq_ew/README.md` và `docs/KE_HOACH_TEST_UI.md`.
