# dq_ew: PoC engine cảnh báo sớm chất lượng dữ liệu

Code chạy được theo file chốt mô hình `Cảnh_báo_sớm_chất_lượng_dữ_liệu.docx`. Hiện tại chỉ chạy trên **dữ liệu giả lập**. Phần thu dữ liệu thật (pha 2) đã có code, chờ thông tin kết nối.

Khi đưa vào Antigravity: dùng README này làm ngữ cảnh. Mọi thay đổi phải giữ `python -m unittest test_doc -v` xanh.

## 1. Cấu trúc

| File | Vai trò |
|---|---|
| `detect.py` | 9 phương pháp phát hiện (MAD, HOLT_WINTERS, STL, CUSUM, PSI, ETA, DAYS_LEFT, RULE, STATE_DIFF). Hàm thuần, không I/O |
| `ml_layer.py` | Lớp học máy tầng 2 thuần Python: `AlertClassifier`, `MultivariateDetector`, `CrossSeriesForecaster`, `MLEtaPredictor` |
| `rules_validator.py` | Trình kiểm tra Bộ quy tắc tích hợp dữ liệu (RULE-03..RULE-69, Checklist CHK-01..CHK-35, nhóm trường đồng bộ RULE-48..52) |
| `catalog.py` | Lớp tích hợp chung Catalog (4 thao tác: tạo/sửa, xóa, gợi ý monitor theo Tier, hàng đợi tính lại) |
| `dashboard.py` | Sinh giao diện theo dõi HTML độc lập (`dashboard.html` — Hình 6 & Hình 7 tài liệu) |
| `engine.py` | Kho chỉ số SQLite, nạp cấu hình, tính Tier, đánh giá monitor, vòng đời 4 trạng thái sự cố, nhãn, lớp ML, báo cáo |
| `simulate.py` | Sinh 13 tuần metric cho 7 bảng, bơm 33 loại lỗi, ghi đáp án (ground truth) |
| `run.py` | CLI: `simulate`, `replay`, `push`, `incidents`, `ack`, `assign`, `label`, `suggest`, `validate-sync`, `report` |
| `collect_s2.py` | Pha 2: thu metric K-01/K-02/K-03/K-04 (gồm MET-02, MET-22, MET-29 và quy tắc đồng bộ SYNC-*) từ SingleStore |
| `test_doc.py` | 12 test chốt (T1–T12) |
| `test_extensions.py` | 14 test mở rộng (T13–T24, POL-06, POL-07) cho Holt-Winters/STL, 4 thành phần ML, Rulebook, vòng đời 4 trạng thái, Catalog, Dashboard, quá hạn/chuyển cấp và giới hạn nguồn |
| `defaults.json` | Giá trị khởi tạo DEC-xx, tham số Holt-Winters/STL và lớp ML: **nơi hiệu chỉnh tham số mô hình** |
| `policy.json` | Chính sách vận hành: Tier, ma trận ưu tiên, thời hạn xử lý, giới hạn truy vấn nguồn, thông báo (mục 4.6) |
| `tables.csv` | Bảng, điểm Tier, lineage (cột `upstream`), owner, hạn có dữ liệu |
| `monitors.csv` | 55 monitor phủ đủ MET-01 đến MET-31 và `load_progress`: **nơi hiệu chỉnh từng monitor** |
| `holidays.csv` | Lịch nghỉ lễ, nghỉ bù. Điểm rơi vào ngày này không dùng để học |
| `sources.json` | Pha 2: khai báo bảng, cột và `sync_fields` thật để thu metric |

## 2. Môi trường

- Python ≥ 3.11. Pha 1 chỉ dùng thư viện chuẩn: không cần cài gì, không cần venv.
- SQLite ≥ 3.33 (có sẵn trong Python 3.11+), dùng cho `UPDATE ... FROM`.
- Pha 2: `pip install singlestoredb`, và các biến môi trường `S2_HOST`, `S2_PORT`, `S2_USER`, `S2_PASSWORD`, `S2_DB`, `S2_RESOURCE_POOL`.
- Dữ liệu giả lập không chứa dữ liệu cá nhân thật. Ở pha 2, chỉ số tổng hợp mới rời khỏi SingleStore.
- Thời điểm lưu theo ISO 8601 có offset `+07:00`.

## 3. Cách chạy

```bash
python -m unittest test_doc test_extensions -v   # 26 test (T1–T24, POL-06, POL-07)
python run.py simulate --weeks 13 --inject all   # tạo dq_ew.db và ground_truth.csv (--inject none: dữ liệu sạch; --inject 1,5: chọn episode)
python run.py replay --auto-label                # đánh giá + gom sự cố + ghi runs/<thời điểm>/ (kèm dashboard.html)
python run.py incidents                          # sự cố đang mở
python run.py ack <id> --actor <người>           # tiếp nhận sự cố (mới -> đã tiếp nhận)
python run.py assign <id> <người_xử_lý>          # giao sự cố (đã tiếp nhận -> đã giao)
python run.py label <id> "đã sửa"                # đóng sự cố: đã sửa | báo động giả | thay đổi có chủ đích | không xử lý
python run.py suggest <tên_bảng> --tier 1        # sinh tự động danh sách monitor theo Tier (Catalog Adapter)
python run.py validate-sync <records.jsonl>      # kiểm tra nhóm trường đồng bộ RULE-48..RULE-52
python run.py report                             # ghi lại báo cáo & dashboard.html sau khi gắn nhãn tay
```

Mỗi lần `replay` hoặc `report` sinh thư mục `runs/<thời điểm>/` gồm:
- `config/`: bản sao cấu hình tại thời điểm chạy.
- `results.csv`, `incidents.csv`, `notifications.csv`.
- `summary.json`.
- `report.md`: số liệu theo monitor và theo episode, so sánh với lần chạy trước, diff cấu hình, gợi ý hiệu chỉnh.
- `dashboard.html`: giao diện theo dõi trực quan (Hình 6: chuỗi chỉ số + dải dự báo; Hình 7: cảnh báo/sự cố theo bảng).

Với dữ liệu thật (pha 2):

```bash
python collect_s2.py --date 2026-12-01 --dry-run   # xem SQL sẽ chạy
python collect_s2.py --date 2026-12-01             # thu K-01/K-02 vào dq_ew.db
python run.py push metrics.jsonl                   # K-05: job log, catalog, engine PII, MV_ACTIVITIES... mỗi dòng 1 điểm JSON
python run.py replay --live                        # áp settle window theo giờ hiện tại
```

Mỗi dòng JSON của `push` có các khóa: `table_name`, `metric`, `observed_for`, `collected_at`, `value`; tùy chọn `column_name`, `segment_key`, `numerator`, `denominator`, `payload`. Tên phải khớp `monitors.csv`.

## 4. Định nghĩa

### 4.1 Điểm đo (`metric_point`)

Khóa của một điểm đo là (bảng, cột, metric, phân đoạn, kỳ dữ liệu). Mỗi điểm lưu thêm:
- `collected_at` (thu lúc), `value`;
- `numerator`, `denominator` cho metric dạng tỷ lệ;
- `payload` (JSON) cho phân phối và snapshot;
- các cờ `excluded`, `is_final`, `injected`.

`segment_key` dùng cho phân đoạn (tỉnh, user), mã quy tắc (`VN-CCCD`) hoặc loại thống kê (`mean`, `p95`).

### 4.2 Phương pháp

| Method | Dùng cho | Kết quả |
|---|---|---|
| MAD | Metric so với lịch sử cùng mùa vụ (`dow`: thứ trong tuần; `how`: giờ trong tuần) | Ngoài `k_fail`σ → FAIL; ngoài `k_fail − 1`σ → WARN. Chưa đủ 5 điểm → SKIP (SHADOW) |
| CUSUM | Thay đổi dần (LW-05, LW-07) | Vượt h → WARN |
| PSI | Phân phối (LW-09, MET-31) | ≥ 0,25 → FAIL; ≥ 0,1 → WARN. So với 4 kỳ cùng thứ |
| ETA | Tiến độ batch (LW-04) | ETA quá hạn → WARN; 2 lần liên tiếp thì mở sự cố |
| DAYS_LEFT | Dung lượng (LW-11) | < 3 ngày → FAIL; < 14 ngày → WARN |
| RULE | Giá trị đúng đã biết trước | Theo `op`/`fail`/`warn` trong `params` |
| STATE_DIFF | Schema, quyền | Có khác biệt → FAIL. Schema đổi thì monitor của cột bị đổi được học lại từ đầu |

### 4.3 Tier

Tier được tính từ 5 tiêu chí trong `tables.csv`. Ngưỡng và quy tắc ép lấy từ `policy.json` (mục 4.6):
- Tổng điểm ≥ 11 → T1; 7–10 → T2; 3–6 → T3; dưới 3 → T4.
- Bảng có `regulator=1` hoặc `core=1` luôn là T1.
- Bảng upstream của một bảng T1 không thấp hơn T2.
- Cột `tier_override` là kết quả chủ sở hữu bảng đã xác nhận; có giá trị thì dùng giá trị này.

Monitor chỉ bật khi Tier của bảng nằm trong cột `tiers` của monitor.

### 4.4 Sự cố

Mở sự cố khi có đủ `consecutive_n` kết quả WARN/FAIL liên tiếp. Mặc định: FAIL cần 1, WARN cần 3, ETA cần 2.

Sau khi đủ điều kiện, engine xử lý theo thứ tự:
1. Bảng đã có sự cố đang mở và bất thường mới nằm trong vòng 2 kỳ → gắn vào sự cố đó.
2. Bảng upstream có sự cố đang mở → mở sự cố con, không gửi thông báo.
3. Còn lại → mở sự cố gốc. Ưu tiên lấy theo ma trận (severity × Tier); chỉ P1–P3 sinh thông báo.

Lý do đóng sự cố cũng là nhãn phản hồi cho lần học sau:

| Lý do đóng | Engine xử lý |
|---|---|
| `đã sửa` | Điểm lỗi bị loại khỏi lịch sử học |
| `thay đổi có chủ đích` | Đặt lại baseline từ điểm thay đổi |
| `báo động giả` | Giữ điểm. Monitor có ≥ 3 lần báo động giả trong 8 lần đánh giá gần nhất thì chuyển về SHADOW |

### 4.5 Giá trị khởi tạo (`defaults.json`)

| ID | Tham số | Giá trị | Nguồn |
|---|---|---|---|
| DEC-01 | `k_fail` theo Tier | 3,5 / 4 / 4 / 4 | Tài liệu (chờ xác nhận) |
| DEC-02 | `k_warn` | `k_fail − 1` | Tự đặt |
| DEC-03 | Số lần liên tiếp để mở sự cố | FAIL 1, WARN 3, ETA 2 | Tự đặt |
| DEC-04 | Số điểm tối thiểu cùng mùa vụ | 5 | Tài liệu |
| DEC-05 | Cửa sổ học | 12 điểm cùng mùa vụ | Tài liệu |
| DEC-06 | Mẫu số tối thiểu | 1.000 | Tự đặt |
| DEC-07 | CUSUM | k = 0,5; h = 5; chặn ±3σ; cửa sổ 56 ngày | Tài liệu |
| DEC-08 | PSI | 0,1 / 0,25; nhóm < 1% gộp vào "Khác"; so 4 kỳ | Tài liệu |
| DEC-09 | EWMA tốc độ nạp | α = 0,3, chỉ dùng khi CV của 3 tốc độ gần nhất > 0,3 | Tự đặt |
| DEC-10 | Số ngày còn lại | WARN < 14; FAIL < 3; hồi quy trên cửa sổ 7 và 30 ngày | Tài liệu |
| DEC-11 | Settle window | 120 phút | Tự đặt |
| DEC-12 | Gắn vào sự cố đang mở | Trong vòng 2 kỳ | Tài liệu |
| DEC-13 | Nâng severity 1 bậc | \|z\| ≥ 2 × `k_fail`; số ngày còn lại < 3 | Tự đặt |
| DEC-14 | SHADOW → ACTIVE | Đủ DEC-04 | Tự đặt |
| DEC-15 | ACTIVE → SHADOW | ≥ 3 báo động giả trong 8 lần gần nhất | Tự đặt |
| DEC-16 | Ngưỡng Tier | 11 / 7 / 3 | Tài liệu |
| DEC-17 | Mùa vụ | `dow` cho metric theo ngày; `how` cho MET-28 | Tự đặt |
| DEC-18 | Ngày lễ | Không học, không đánh giá MAD/CUSUM/PSI | Tài liệu |
| DEC-19 | Hạn `raw_giao_dich` | 05:00 ngày hôm sau | Tài liệu |
| DEC-20 | Tỷ lệ FAIL sai chấp nhận trên dữ liệu sạch | ≤ 1% | Tự đặt |
| DEC-21 | Cách tính σ cho MAD | `pooled`: xem mục 5 | Tự đặt, **khác tài liệu** |

Severity mặc định của từng monitor nằm ở cột `severity` trong `monitors.csv` (tự đặt, vì tài liệu chưa có).

Ngưỡng Tier (DEC-16) nằm ở `policy.json`, không nằm ở `defaults.json`.

### 4.6 Chính sách vận hành (`policy.json`)

`policy.json` tách khỏi `defaults.json`: `defaults.json` chứa tham số mô hình phát hiện, `policy.json` chứa chính sách vận hành. Engine nạp `defaults.json` rồi nạp `policy.json`; khóa trùng thì `policy.json` thắng. Trong live_lab, giá trị lưu ở bảng `cfg_policy` của `config.db`, sửa qua trang "Chính sách vận hành" hoặc `POST /api/policy`; mỗi lần sửa ghi audit. Khoảng hợp lệ, nguồn và trạng thái áp dụng của từng khóa nằm ở `live_lab/config/policy_meta.json`.

Các giá trị "Tự đặt" dưới đây chờ xác nhận theo câu hỏi ghi ở cột Q (Q-43, Q-44, Q-55, Q-58 định nghĩa tại `docs/USE_CASE_KIEM_THU_CHUC_NANG.md` mục 5). DEC-23 đến DEC-37 là mã mới; DEC-22 đã dành cho Q-09. Cột "Áp dụng" ghi "Chưa" khi chưa có mã đọc khóa đó. Việc còn lại để áp dụng các khóa này: `docs/KE_HOACH_AP_DUNG_CHINH_SACH_VAN_HANH.md` (POL-01 đến POL-10).

| ID | Khóa | Giá trị | Nguồn | Q | Áp dụng |
|---|---|---|---|---|---|
| DEC-16 | `tier_thresholds` | 11 / 7 / 3 | Tài liệu | Q-43.3 | Có |
| DEC-23 | `tier_force_tier1_flags` | `regulator`, `core` | Tài liệu | Q-43.4 | Có |
| DEC-24 | `tier_upstream_of_tier1_max` | 2 | Tài liệu | Q-43 | Có |
| DEC-25 | `tier_rubric` | Thang 0–3 cho 5 tiêu chí | Tự đặt | Q-43.2 | Có |
| DEC-37 | `tier_downstream_count_min` | Số bảng phía sau tối thiểu để đạt 1 / 2 / 3 điểm: 1 / 3 / 6 (theo thang `tier_rubric`) | Tự đặt | Q-43.2 | Có |
| DEC-26 | `tier_override` | Cho ghi đè, bắt buộc nêu lý do | Tự đặt | Q-43.5 | Có |
| DEC-27 | `tier_review` | 90 ngày; đánh giá lại khi lineage đổi | Tự đặt | Q-43.7 | Có |
| DEC-SEV | `severity_order` | Thấp < Trung bình < Cao < Rất cao | Tự đặt | — | Có |
| DEC-PRI | `priority` | Ma trận 4 × 4 | Tài liệu | Q-44.1 | Có |
| QF-03 | `ack_sla_minutes` | P1 30, P2 240, P3 1.440 phút | Tự đặt | Q-44.2 | Có |
| DEC-28 | `resolve_sla_minutes` | P1 240, P2 1.440, P3 4.320 phút | Tự đặt | Q-44.3 | Có |
| DEC-29 | `sla_calendar` | 24x7 | Tự đặt | Q-44.4 | Có |
| DEC-30 | `escalation` | Sau 30 phút quá hạn; người nhận: Chưa xác định | Tự đặt | Q-44.6 | Có (chỉ đánh dấu khi `to=null`) |
| DEC-31 | `p1_label_downstream` | Gắn nhãn cho mọi P1 | Tự đặt | Q-44.7 | Có |
| DEC-CH | `channels` | P1 trực + chat + gắn nhãn (Q-57); P2 chat + ticket; P3 bản tin ngày; P4 dashboard | Tài liệu | Q-58 | Có |
| DEC-32 | `source_limits.default` | Tối đa 300 giây/truy vấn; 2 truy vấn đồng thời; bộ nhớ: Chưa xác định; vượt giới hạn thì bỏ kỳ và ghi lỗi; ưu tiên theo Tier, bỏ Tier 4 khi thiếu tài nguyên | Tự đặt | Q-55 | Có |
| DEC-33 | `notify_recipients_by_tier` | T1 chủ sở hữu + người dùng phía sau; T2 chủ sở hữu; T3 bản tin ngày; T4 báo cáo tuần | Tài liệu | Q-58.5 | Có (`downstream_owner` chờ Q-58.5) |
| DEC-34 | `notify_schedule` | Bản tin 08:00 hằng ngày; báo cáo tuần 08:00 thứ Hai | Tự đặt | Q-58.4 | Có (danh sách nhận chờ Q-58.4) |
| DEC-35 | `notify_retry` | Thử tối đa 3 lần; kênh dự phòng: Chưa xác định | Tự đặt | Q-58.7 | Có (`fallback_channel=null` bỏ qua) |
| DEC-36 | `notify_content` | Chỉ giá trị tổng hợp, không dữ liệu dòng | Tự đặt | Q-58.6 | Có |

Quá hạn (`overdue`) được bật khi sự cố chưa tiếp nhận quá `ack_sla_minutes`, hoặc chưa xử lý xong quá `resolve_sla_minutes`; cả hai tính từ lúc mở sự cố theo đồng hồ 24/7. Các mục cần chủ thể có thẩm quyền chỉ định (người nhận chuyển cấp, kênh dự phòng, tài khoản DBA, nền tảng chat, danh sách trực) giữ "Chưa xác định".

`config.db` tạo trước thay đổi này: khi khởi động, các khóa chính sách trong `cfg_defaults` được chuyển sang `cfg_policy` và giữ giá trị đang có (ví dụ `ack_sla_minutes = null`). Khóa chưa có trong `config.db` cũ (ví dụ `resolve_sla_minutes`) nhận giá trị tự đặt ở bảng trên ngay khi khởi động. Muốn dùng giá trị tự đặt ở bảng trên thì sửa trên trang "Chính sách vận hành".

## 5. Kết quả lần chạy cơ sở (seed 42, 13 tuần)

| Chỉ số | Có bơm lỗi | Dữ liệu sạch |
|---|---|---|
| Episode phát hiện được | 33/33 | — |
| Tỷ lệ FAIL sai (DEC-20 ≤ 1%) | 0,16% | 0,16% |
| Sự cố gốc / con / báo động giả | 12 / 8 / 3 | 14 / 0 / 14 |
| Thông báo | P1: 11, P3: 1 | P1: 14 |

**Phát hiện chính (DEC-21):** cách tính trong Ví dụ 2 của tài liệu lấy σ từ chính 5–12 điểm cùng thứ. Chạy thử cho thấy cách này báo sai nhiều:

| Cách tính σ | FAIL sai trên dữ liệu sạch | Báo động giả / 13 tuần | Episode phát hiện |
|---|---|---|---|
| Theo tài liệu (`same_season`) | 4,35% | 64 | 31/33 |
| Gộp (`pooled`, mặc định) | 0,16% | 14 | 33/33 |

Lý do: với 5 điểm, MAD dao động rất mạnh. Kiểm tra trên nhiễu chuẩn, tỷ lệ |z| > 3,5 là 11,7% khi có 5 điểm và 2,3% khi có 12 điểm.

Engine mặc định dùng `pooled`:
- Mức trung tâm vẫn là trung vị các điểm cùng thứ, như tài liệu.
- σ lấy từ MAD của phần dư leave-one-out, gộp mọi thứ trong tuần trong 12 tuần gần nhất. Đây là cách tài liệu đã dùng cho LW-07.
- Khi mọi mức đều dương, σ tính theo tỷ lệ % so với mức trung tâm.

T1 vẫn kiểm tra đúng số liệu Ví dụ 2 ở mức hàm. Muốn quay về đúng tài liệu, đặt `"sigma_mode": "same_season"` (chung) hoặc trong `params` của từng monitor.

**Hiệu chỉnh báo động giả đã áp dụng (`monitors.csv`):**
- `LW02.raw.segment_tinh` (34 chuỗi tỉnh): đặt `k_fail = 4.8` (điều chỉnh đa kiểm định).
- `GV04.raw.access_volume` (72 chuỗi user × giờ): đặt `k_fail = 4.8`.
- Kết quả sau hiệu chỉnh (seed 42, 13 tuần): `recall_episode = 33/33 (100%)`, `precision` tăng từ `0,493` → `0,759`, `fp_fail_rate` giảm từ `0,16%` → `0,08%` (trên dữ liệu có bơm lỗi) và ≤ `0,06%` trên dữ liệu sạch; báo động giả `GV04` trên dữ liệu sạch về `0` trên cả 3 seed kiểm chứng (42, 100, 2026).

## 6. Giới hạn đã biết

- Mỗi metric giả lập là một chuỗi độc lập, chỉ lệch theo episode khai báo. Dữ liệu thật có tương quan giữa các metric (ví dụ không nạp thì kéo theo nhiều metric cùng lệch).
- Thu dữ liệu thật mới có K-01/K-02 (`collect_s2.py`). Các metric còn lại vào qua `push`. Chưa có MET-02 row_count toàn bảng.
- `collect_s2.py` mới kiểm tra ở chế độ `--dry-run`, chưa chạy trên SingleStore.
- Chưa có: kết nối catalog, scheduler, giao diện, gửi chat hoặc ticket thật, STL/Holt-Winters/Prophet, lớp học máy. Thông báo hiện chỉ ghi vào bảng `notification` và `notifications.csv`.
- Trạng thái "đã tiếp nhận" và "đã giao" chưa có lệnh riêng; `label` đóng thẳng sang "đã xử lý".
- Tài liệu nêu 55 mã cảnh báo nhưng không định nghĩa riêng từng mã. Monitor được gắn mã ở cột `alert_codes` khi tài liệu có nêu.

## 7. Cần xác nhận

| ID | Nội dung |
|---|---|
| Q-01 | Có dùng DEC-21 (`pooled`) thay cách tính σ trong Ví dụ 2 của tài liệu không |
| Q-02 | Hệ số k theo Tier (tài liệu ghi "chờ xác nhận") |
| Q-03 | Severity mặc định theo loại monitor (tự đặt trong `monitors.csv`) |
| Q-04 | Tiêu chí và ngưỡng Tier (tài liệu ghi "chờ thống nhất") |
| Q-05 | Mẫu số tối thiểu, hệ số EWMA, settle window (tài liệu ghi "chưa xác định") |
| Q-06 | Pha 2: thông tin kết nối, tên bảng/cột thật, mã phân đoạn thật (thay danh sách tên tỉnh trong `segment_sets`), hạn có dữ liệu thật |
