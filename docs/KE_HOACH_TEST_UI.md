# Đánh giá hiện trạng và kế hoạch kiểm thử, giao diện cho dq_ew

Ngày rà soát: 11/12/2026. Commit được rà soát: `4c75fc2`.

Căn cứ đối chiếu:
- `PLAN_PoC_canh_bao_som.md` (trùng nội dung với `dq_ew/README.md` trong gói `dq_ew.zip`).
- `Bo_quy_tac_tich_hop_du_lieu_kho_chung.xlsx`, phiên bản 0.1 (Dự thảo), gồm 78 quy tắc, 35 điểm kiểm tra (CHK) và 17 nội dung cần xác nhận.

Môi trường chạy lại: Python 3.13, SQLite 3.53, chỉ dùng thư viện chuẩn.

---

## 1. Kết quả chạy lại

| Hạng mục | Lệnh | Kết quả |
|---|---|---|
| 21 test (T1–T21) | `python -m unittest test_doc test_extensions` | Đạt, 23 giây |
| Giả lập 13 tuần, có bơm lỗi | `run.py simulate --inject all` rồi `replay --auto-label` | recall 33/33; precision 0,759; FAIL sai 0,08%; sự cố gốc/con 13/8; thông báo P1: 12, P3: 1 |
| Giả lập 13 tuần, dữ liệu sạch | `run.py simulate --inject none` rồi `replay` | FAIL sai 0,06%; 5 sự cố gốc; thông báo P1: 5 |
| Live lab: kho 6 tầng, 60 ngày | `live_lab/scheduler.py --mode backfill --days 60` | 629.446 bản ghi; 7.800 điểm metric; 1 sự cố gốc, 12 sự cố con; khoảng 3 giây |
| Web UI | `live_lab/web_app.py` | 9/9 route GET trả HTTP 200; trang tổng quan và dashboard hiển thị được |

`test_doc.py`, `simulate.py`, `tables.csv`, `holidays.csv` giống hệt bản trong zip. Các file còn lại đã được mở rộng so với zip.

## 2. Đối chiếu với plan

### 2.1 Yêu cầu đã đáp ứng

| Mục plan | Yêu cầu | Hiện trạng |
|---|---|---|
| §1 | Đủ 11 file theo bảng cấu trúc | Có đủ, thêm `ml_layer.py`, `rules_validator.py`, `catalog.py`, `dashboard.py`, `test_extensions.py` |
| §2 | Pha 1 chỉ dùng thư viện chuẩn; thời điểm lưu ISO 8601 `+07:00` | Đạt. `metric_point.collected_at` có dạng `2026-09-02T05:30:00+07:00` |
| §3 | CLI `simulate`, `replay`, `push`, `incidents`, `label`, `report`; thư mục `runs/<thời điểm>/` | Đạt. Có thêm `ack`, `assign`, `suggest`, `validate-sync` và `dashboard.html` |
| §4.2 | 7 phương pháp | Đạt, thêm HOLT_WINTERS và STL |
| §4.3–4.4 | Tier, lineage, gom sự cố, nhãn phản hồi | Đạt (T6, T7, T10, T11) |
| §4.5 | DEC-01 đến DEC-21 trong `defaults.json`, mặc định `sigma_mode = pooled` | Đạt |
| `monitors.csv` | 55 monitor phủ MET-01 đến MET-31 và `load_progress` | Đạt: 55 monitor, 32 mã |
| §5 | 33/33 episode; FAIL sai ≤ 1% (DEC-20) | Đạt, số liệu tốt hơn plan sau khi hiệu chỉnh |
| §6 | "Trạng thái đã tiếp nhận/đã giao chưa có lệnh riêng" | Đã xử lý: có vòng đời 4 trạng thái, lệnh `ack` và `assign` (T19) |
| §6 | "Chưa có MET-02 toàn bảng" | Đã thêm vào `collect_s2.py` (K-03, K-04) |

### 2.2 Vấn đề tồn tại

| ID | Vấn đề | Vị trí | Tác động | Mức độ |
|---|---|---|---|---|
| GAP-01 | Số liệu §5 trong plan không còn khớp với repo. Repo đặt `k_fail = 4.8` cho `LW02.raw.segment_tinh` và `GV04.raw.access_volume`, nhưng giá trị này chưa có ID DEC và chưa có trong bảng Q | `monitors.csv`, `dq_ew/README.md` §5 | Tham số tự đặt bị lẫn vào cấu hình như thông tin chính thức | Cao |
| GAP-02 | Lớp ML bật mặc định (`ml.enabled = true`). Plan §6 ghi "chưa có lớp học máy". Bộ phân loại có thể hạ cảnh báo nên kết quả thay đổi so với cơ sở mà không có DEC tương ứng | `defaults.json`, `engine.py` khoảng dòng 501 | Không tách được tác động của MAD pooled và tác động của ML | Cao |
| GAP-03 | HOLT_WINTERS và STL có trong engine, nhưng không monitor nào dùng, ở cả `dq_ew/monitors.csv` lẫn `live_lab/config/monitors.csv` | `monitors.csv` | Tính năng chỉ được kiểm ở mức hàm (T13), chưa được kiểm trong replay | Trung bình |
| GAP-04 | Docstring của `rules_validator.py` ghi phạm vi RULE-01 đến RULE-78, nhưng mã chỉ tham chiếu 51/78 quy tắc. Ngoài 4 quy tắc kiểm thủ công và nhóm đồng bộ (RULE-48..52, kiểm theo dải), còn 22 quy tắc kiểm tự động được nhưng chưa có: RULE-02, 04, 05, 09, 21, 30, 31, 35, 47, 57, 58, 60, 61, 67, 68, 70–73, 75–77. Checklist có 23/35 điểm được tham chiếu | `dq_ew/rules_validator.py` | Báo cáo checklist có thể ghi "Đạt" cho mục chưa thực sự được kiểm | Cao |
| GAP-05 | Danh mục từ viết tắt viết cứng trong mã và chỉ là một phần của sheet 5 (105 dòng dữ liệu) | `rules_validator.py`, biến `ABBREVIATIONS` | Lệch khi Bộ quy tắc cập nhật phiên bản | Trung bình |
| GAP-06 | Dashboard của live lab hiển thị "Precision 0,0%", "FP FAIL rate 1,89%", "Episode 0/0". Live lab không có ground truth nên mọi FAIL bị tính là sai. Con số 1,89% vượt DEC-20 | `dashboard.py`, `live_lab/scheduler.py` | Người xem hiểu sai chất lượng engine | Cao |
| GAP-07 | Trục Y của biểu đồ metric dạng tỷ lệ hiển thị giá trị âm (−0,007) | `dashboard.py` | Hiển thị sai miền giá trị | Thấp |
| GAP-08 | `start_local.bat` và `register_windows_tasks.ps1` ghi đường dẫn tuyệt đối của một máy cá nhân và Python của LibreOffice | `live_lab/` | Không chạy được trên máy khác | Trung bình |
| GAP-09 | Không có test cho `live_lab` (`config_store`, `collect_local`, `scheduler`, `web_app`); không có CI; không có `pyproject.toml` | toàn repo | Lỗi hồi quy ở live lab và UI không bị phát hiện | Cao |
| GAP-10 | `collect_s2.py` mới kiểm ở chế độ `--dry-run`; Q-06 (kết nối, bảng, cột thật) vẫn mở | `dq_ew/collect_s2.py` | Pha 2 chưa được kiểm chứng | Chờ Q-06 |
| GAP-11 | Web UI không có xác thực. Endpoint `POST /api/run` chạy job. Mặc định chỉ bind `127.0.0.1` | `live_lab/web_app.py` | Chấp nhận được cho lab; không triển khai dùng chung ở dạng này | Thấp (lab) |

## 3. Cách các nền tảng hiện có làm (cơ sở tham chiếu)

| Nền tảng | Cách làm liên quan | Áp dụng cho dq_ew |
|---|---|---|
| Uber D3 (Dataset Drift Detector), Uber UDQ | Job profiler chạy một lần, tính chỉ số cột của 90 ngày gần nhất làm dữ liệu huấn luyện; job hằng ngày tính chỉ số mới và tự suy ngưỡng. Tự giám sát theo chiều phân đoạn (city, app version). Tự chọn cột quan trọng theo mức sử dụng. Test được tạo và xem qua catalog nội bộ (Databook) | Đã có tương đương: `backfill`, MAD theo mùa vụ, `segment_key`, `catalog.suggest`. Còn thiếu: chạy thử ngược (backtest) monitor trước khi bật, và trang chất lượng theo bảng nằm trong catalog |
| OpenMetadata, mục Data Quality và Incident Manager | Kết quả test gắn vào trang tài sản dữ liệu. Trạng thái sự cố: New → Ack → Assigned → Resolved, kèm lý do đóng. Lineage hiển thị ảnh hưởng xuống dưới | Vòng đời 4 trạng thái của dq_ew trùng mô hình này. Đây là hướng tích hợp nên ưu tiên vì đơn vị đang dùng OpenMetadata |
| Elementary (dbt, Apache 2.0) | Test bất thường chạy như test dbt; CLI sinh báo cáo HTML tĩnh tự host; gửi cảnh báo Slack/Teams | Giống hướng `dashboard.html` tĩnh hiện có: giữ được mô hình tự host, không cần dịch vụ ngoài |
| Great Expectations (Data Docs), Soda | Khai báo kiểm tra trong file cấu hình và kiểm soát phiên bản; báo cáo HTML sinh từ kết quả kiểm tra | Giống `monitors.csv` và `runs/<thời điểm>/config/`. Bổ sung kiểm tra schema cho file cấu hình trong CI |

Mô tả về D3 và UDQ lấy từ bài viết Uber Engineering ngày 23/02/2023. Mô tả về Elementary, OpenMetadata, Great Expectations, Soda, Deequ, Monte Carlo, Apache Griffin và Open Data Contract Standard (tại mục 3 và mục 6) lấy theo tài liệu công khai của các dự án; tên tham số và tính năng chưa đối chiếu lại với phiên bản mới nhất.

## 4. Kế hoạch kiểm thử

### 4.1 Nguyên tắc

- Giữ ràng buộc của plan: mọi thay đổi phải giữ `python -m unittest test_doc -v` xanh. Pha 1 tiếp tục chỉ dùng thư viện chuẩn. Playwright chỉ dùng cho test giao diện, là phụ thuộc tùy chọn trong CI.
- Tách test theo tầng, mỗi tầng có lệnh chạy riêng.

### 4.2 Các tầng test

| ID | Tầng | Nội dung | Tiêu chí đạt | File đề xuất |
|---|---|---|---|---|
| TST-01 | Unit (giữ nguyên) | T1–T21 hiện có | 21/21 xanh | `test_doc.py`, `test_extensions.py` |
| TST-02 | Kiểm tra cấu hình | Kiểm tra `monitors.csv`, `tables.csv`, `defaults.json`, `holidays.csv`: `met_id` hợp lệ, `method` thuộc danh sách hỗ trợ, `tiers` ⊂ {1..4}, `params` là JSON hợp lệ, bảng trong monitor có trong `tables.csv`, `upstream` không tạo chu trình, mọi khóa DEC-xx có mặt | Fail khi cấu hình sai, kể cả cấu hình trong `live_lab/config/` | `tests/test_config_schema.py` |
| TST-03 | Thuộc tính (property) | Với chuỗi nhiễu chuẩn ngẫu nhiên (cố định seed): tỷ lệ \|z\| > `k_fail` của MAD pooled ≤ DEC-20; dịch chuyển cố định cho cùng một kết quả; PSI(x, x) = 0; CUSUM không báo trên chuỗi hằng | Đúng trên 1.000 chuỗi | `tests/test_detect_properties.py` |
| TST-04 | Backtest nhiều seed (giống cách tự suy ngưỡng của D3) | Ma trận seed {42, 100, 2026} × {`inject all`, `inject none`} × {ML bật, ML tắt} × {`pooled`, `same_season`}; xuất bảng recall, precision, FAIL sai, số báo động giả | recall_episode = 1,0 và FAIL sai ≤ 1% với cấu hình mặc định trên mọi seed; ghi lại tác động của ML (GAP-02) | `tests/test_backtest_matrix.py`, sinh `runs/backtest/matrix.csv` |
| TST-05 | Golden/snapshot | So `summary.json` của seed 42 với bản chuẩn đã lưu, dung sai ±0,005 cho tỷ lệ và khớp chính xác cho số đếm | Thay đổi số liệu phải cập nhật bản chuẩn có chủ đích, kèm giải thích trong PR | `tests/golden/summary_seed42.json` |
| TST-06 | Tích hợp live lab | Dựng kho 7 ngày → thu K-01..K-06 → replay → kiểm số bảng, số điểm metric > 0, có thư mục `runs/` và `dashboard.html` | Hoàn tất dưới 30 giây | `tests/test_live_lab_e2e.py` |
| TST-07 | Hợp đồng API (contract) | Khởi động `web_app` trên cổng ngẫu nhiên trong tiến trình test; gọi mọi route GET/POST/DELETE; kiểm schema JSON trả về; kiểm `cfg_audit_log` ghi đủ người sửa, giá trị cũ, giá trị mới; kiểm chuyển trạng thái sự cố sai thứ tự bị từ chối | Mọi route trả đúng mã HTTP và đúng khóa | `tests/test_web_api.py` (dùng `urllib`) |
| TST-08 | Bộ quy tắc | Đọc trực tiếp `Bo_quy_tac...xlsx` (sheet 1, 5, 7, 8) hoặc bản CSV xuất từ file này. Kiểm mọi RULE có trạng thái kiểm tự động hoặc ghi rõ "chưa hỗ trợ"; mục phụ thuộc Q-xx đang chờ phải ra "Chờ xác nhận", không ra "Đạt"; bộ từ điển mẫu đúng/sai lấy từ cột "Ví dụ đúng"/"Ví dụ sai" | Phủ 74/74 quy tắc kiểm tự động được (ở mức kiểm hoặc ghi rõ chưa hỗ trợ); 35/35 CHK có trạng thái | `tests/test_rulebook_coverage.py` |
| TST-09 | E2E giao diện | Playwright: mở trang tổng quan, chuyển tab, sửa một monitor rồi kiểm audit log, xử lý sự cố ack → assign → label, mở dashboard, chọn monitor; chụp ảnh để so trực quan | Luồng chính chạy không lỗi console | `tests/e2e/ui.spec.js` (tùy chọn) |
| TST-10 | Pha 2 (chờ Q-06) | `collect_s2.py --dry-run` khớp snapshot SQL; khi có kết nối: chạy trên schema thử nghiệm SingleStore, so số đếm với truy vấn kiểm chứng thủ công | Chênh lệch = 0 | `tests/test_collect_s2_sql.py` |

### 4.3 CI (GitHub Actions)

| Job | Kích hoạt | Nội dung |
|---|---|---|
| `unit` | mọi push/PR | Ma trận Python 3.11 / 3.12 / 3.13 × Ubuntu, Windows (scheduler nhắm tới Windows); chạy TST-01..03, TST-05 |
| `integration` | mọi PR | TST-06, TST-07, TST-08 |
| `backtest` | PR có sửa `detect.py`, `engine.py`, `defaults.json`, `monitors.csv`; và chạy hằng tuần | TST-04; đăng `matrix.csv` và `report.md` làm artifact |
| `e2e-ui` | PR có sửa `web_app.py`, `dashboard.py` | TST-09 với Playwright |

Lệnh chạy cục bộ thống nhất: thêm `Makefile` (hoặc `tasks.py` cho Windows) gồm các lệnh `test`, `test-all`, `backtest`, `e2e`, `lab`.

## 5. Kế hoạch giao diện

### 5.1 Định hướng

- Giữ kiến trúc hiện có: máy chủ thư viện chuẩn và HTML tĩnh tự host, theo hướng Elementary và Data Docs. Dữ liệu không rời máy chủ nội bộ.
- Tổ chức theo đối tượng người dùng như OpenMetadata và Uber Databook: trang theo bảng (asset-centric) và trang sự cố. Không tổ chức theo file cấu hình.
- Về lâu dài, đẩy kết quả sang OpenMetadata (test case result, incident) thay vì phát triển catalog riêng. Phương án này phụ thuộc phiên bản OpenMetadata đang dùng, cần xác nhận (Q-07).

### 5.2 Màn hình

| ID | Màn hình | Nội dung | Tham chiếu |
|---|---|---|---|
| UI-01 | Tổng quan sức khỏe | Lưới bảng theo Tier, màu theo trạng thái xấu nhất; số sự cố mở theo P1–P4; độ tươi (freshness) so hạn có dữ liệu; xu hướng 30 ngày | Uber UDQ, OpenMetadata Data Quality |
| UI-02 | Chi tiết bảng | Danh sách monitor, trạng thái SHADOW/ACTIVE, lần chạy gần nhất; biểu đồ chuỗi kèm dải dự báo (dashboard Hình 6 hiện có); phân rã theo phân đoạn (tỉnh) dạng heatmap; lineage upstream/downstream có tô màu sự cố | Uber D3 (theo chiều phân đoạn), OpenMetadata lineage |
| UI-03 | Quản lý sự cố | Danh sách lọc theo trạng thái, P, Tier, bảng; cây sự cố gốc và sự cố con; dòng thời gian sự kiện; nút ack/assign/label kèm bắt buộc chọn lý do đóng (là nhãn phản hồi) | OpenMetadata Incident Manager |
| UI-04 | Cấu hình monitor có xem trước | Sửa `k_fail`, `consecutive_n`, `params`; nút "Chạy thử trên lịch sử" để xem số cảnh báo sẽ phát sinh trong N tuần trước khi lưu; diff cấu hình; ghi `cfg_audit_log` | Cách tự suy ngưỡng của D3; quy trình hiệu chỉnh ở §5 của plan |
| UI-05 | So sánh lần chạy | Chọn 2 thư mục `runs/`; so `summary.json` và theo monitor; hiển thị diff cấu hình (nội dung của `report.md` dưới dạng trang) | Report của Elementary |
| UI-06 | Bộ quy tắc / Checklist | Kết quả CHK-01..35 theo CSDL; lọc theo Q-xx đang chờ; xuất lại sheet 8 đã điền | `Bo_quy_tac...xlsx` sheet 8 |

### 5.3 Sửa lỗi hiển thị trước khi mở rộng

- GAP-06: khi không có ground truth, ẩn precision, recall và FAIL sai; thay bằng "số cảnh báo / số lượt đánh giá" và "tỷ lệ sự cố đóng với nhãn báo động giả".
- GAP-07: chặn trục Y ≥ 0 cho metric dạng tỷ lệ và số đếm.

## 6. Bổ sung cho model và Bộ quy tắc từ các công cụ khác

Phạm vi metric hiện có (MET-01 đến MET-31) đã phủ các nhóm freshness, volume, schema, distribution, lineage và governance. Các bổ sung dưới đây tập trung vào ba việc: giảm báo động giả, tự sinh rule, và nối kiểm tra thiết kế của Bộ quy tắc với kiểm tra khi vận hành của engine.

### 6.1 Model phát hiện

| ID | Công cụ tham chiếu | Hiện trạng | Bổ sung | Ưu tiên |
|---|---|---|---|---|
| ENH-M1 | Elementary (`anomaly_direction`) | MAD và CUSUM báo theo cả hai chiều | Thêm khóa `direction` (`up` / `down` / `both`) trong `params` của monitor. `null_rate`, `job_runtime`, `failure_count` giảm thì không báo | Cao |
| ENH-M2 | Elementary (`ignore_small_changes`), Monte Carlo | Chỉ có DEC-06 (mẫu số tối thiểu) | Thêm ngưỡng thay đổi tối thiểu theo tỷ lệ % hoặc giá trị tuyệt đối; chỉ báo khi vượt cả ngưỡng z và ngưỡng này | Cao |
| ENH-M3 | Uber D3 (giám sát theo chiều phân đoạn) | `k_fail = 4.8` tự đặt cho monitor 34 tỉnh và monitor user × giờ (GAP-01) | Áp dụng kiểm soát đa kiểm định Benjamini–Hochberg (FDR) trên các phân đoạn của cùng monitor, cùng kỳ; tham số là mức FDR | Cao |
| ENH-M4 | Uber D3 (tự dò chiều, tự chọn cột) | `segment_sets` cố định trong `defaults.json` | Tự lấy top-k giá trị của cột phân loại làm phân đoạn; giá trị còn lại gộp vào nhóm "Khác" theo cơ chế của DEC-08 | Trung bình |
| ENH-M5 | Deequ (constraint suggestion), Great Expectations (profiling), Uber D3 (onboarding) | `catalog.suggest` gợi ý monitor theo Tier, chưa gợi ý ngưỡng | Profile 30–90 ngày để đề xuất ngưỡng RULE (min/max, tập giá trị hợp lệ, regex, độ dài); monitor đề xuất ở trạng thái SHADOW, chủ sở hữu bảng xác nhận trước khi bật | Trung bình |
| ENH-M6 | Monte Carlo (circuit breaker) | Kênh P1 khai báo `block_downstream`; engine chỉ ghi bảng `notification` | Cung cấp exit code hoặc endpoint `gate?table=` để scheduler dừng job hạ nguồn khi bảng có sự cố P1 đang mở | Trung bình |
| ENH-M7 | Soda (failed rows), Great Expectations (`unexpected_index`) | RULE chỉ trả tỷ lệ lỗi | Lưu mẫu khóa dòng lỗi phục vụ điều tra, giới hạn ở `id_banghi` hoặc giá trị băm; không lưu giá trị trường chứa dữ liệu cá nhân | Trung bình |
| ENH-M8 | Monte Carlo (mức nhạy) | Hiệu chỉnh trực tiếp `k_fail` | Mức nhạy thấp / vừa / cao trên UI-04, ánh xạ sang `k_fail` và `consecutive_n` | Thấp |

### 6.2 Bộ quy tắc và monitor RULE

| ID | Công cụ tham chiếu | Khoảng trống | Bổ sung | Ưu tiên |
|---|---|---|---|---|
| ENH-R1 | Elementary (`schema_changes_from_baseline`), data contract | Validator kiểm từ điển; STATE_DIFF chỉ so schema với lần thu trước | Monitor so cột, kiểu dữ liệu, độ dài thực tế trên SingleStore với từ điển đã khai báo (sheet 2, 3 của Bộ quy tắc) | Cao |
| ENH-R2 | Open Data Contract Standard, datacontract-cli | RULE-02 yêu cầu từ điển máy đọc được; từ điển hiện ở dạng Excel | Biểu diễn từ điển và quy tắc chất lượng của từng bảng thành một file contract YAML; `rules_validator.py` và `monitors.csv` cùng sinh từ file này | Trung bình |
| ENH-R3 | Soda (cross check), OpenMetadata (`tableDiff`), Apache Griffin (accuracy), Uber UDQ (cross-datacenter consistency) | MET-17 mới đối soát `so_tien` ở mart | Đối soát nguồn BNĐP với kho theo nhóm trường đồng bộ (sheet 4): số bản ghi theo `sukien` (NEW, UPDATE, CANCEL), `phienban` không giảm, `id_banghi` khớp hai phía | Cao |
| ENH-R4 | Great Expectations, dbt-expectations | Đã có rule CCCD 12 số, DVHC, unicode, trùng lặp, orphan | Bổ sung: (1) quan hệ hai cột (ngày cấp ≤ ngày hết hạn; ngày sinh ≤ ngày hiện tại; `ngay_capnhat` khớp ngày của `thoigian_capnhat`); (2) khóa ghép duy nhất (`id_banghi`, `phienban`); (3) định dạng mã số thuế 10/13 số, số điện thoại; (4) giá trị thuộc danh mục dùng chung (sheet 6) | Cao |
| ENH-R5 | OpenMetadata (auto-classification) | RULE-01 kiểm thủ công; MET-27 đếm cột PII chưa gắn tag | So kết quả engine phát hiện PII với phân loại khai báo trong từ điển; cột khai báo không chứa dữ liệu cá nhân mà engine phát hiện mẫu CCCD thì ghi FAIL. RULE-01 chuyển sang bán tự động | Cao |
| ENH-R6 | Soda, OpenMetadata (chiều chất lượng của test) | Monitor và RULE chưa gắn chiều chất lượng | Thêm cột `dq_dimension` (đầy đủ, hợp lệ, duy nhất, nhất quán, kịp thời, chính xác) để tổng hợp điểm theo bảng và theo chiều cho UI-01 | Trung bình |

### 6.3 Không áp dụng

| Nội dung | Lý do |
|---|---|
| PCA kết hợp Holt-Winters trên nhiều metric (Uber DQM), Prophet | Cần thư viện ngoài, trái ràng buộc pha 1 chỉ dùng thư viện chuẩn; `MultivariateDetector` hiện có đáp ứng Tier 1 |
| Dịch vụ SaaS (Monte Carlo và tương tự) | Metadata và mẫu dữ liệu rời khỏi hạ tầng nội bộ, không phù hợp yêu cầu bảo vệ dữ liệu cá nhân |
| Mở rộng lớp ML | Phụ thuộc Q-08 |

## 7. Lộ trình

| Bước | Nội dung | Đầu ra | Điều kiện hoàn thành |
|---|---|---|---|
| B1 | Ổn định nền | `pyproject.toml`; bỏ đường dẫn tuyệt đối (GAP-08); sửa GAP-06, GAP-07; CI job `unit` | CI xanh trên Ubuntu và Windows |
| B2 | Test cấu hình và tích hợp | TST-02, TST-06, TST-07 | 3 bộ test xanh trong CI |
| B3 | Minh bạch số liệu | TST-04, TST-05; đưa `k_fail = 4.8` và `ml.enabled` vào bảng DEC/Q; quyết định ML bật hay tắt mặc định (Q-08) | `matrix.csv` tách được tác động của từng yếu tố |
| B4 | Bộ quy tắc | Nạp từ điển viết tắt và danh mục Q từ Excel; bổ sung hoặc đánh dấu "chưa hỗ trợ" cho 22 quy tắc còn thiếu; TST-08 | 74/74 quy tắc kiểm tự động được có trạng thái |
| B5 | Giao diện | UI-03, UI-04 trước (giá trị vận hành cao nhất), sau đó UI-01, UI-02, UI-05, UI-06; TST-09 | Luồng xử lý sự cố và hiệu chỉnh chạy trọn trên UI |
| B3b | Giảm báo động giả | ENH-M1, ENH-M2, ENH-M3; chạy lại TST-04 | Báo động giả trên dữ liệu sạch giảm so với cấu hình hiện tại, recall_episode giữ 1,0; bỏ được `k_fail = 4.8` |
| B4b | Nối Bộ quy tắc với engine | ENH-R1, ENH-R3, ENH-R4, ENH-R5 | Mỗi rule mới có test với ví dụ đúng/sai |
| B6 | Pha 2 | TST-10 sau khi có Q-06; ENH-M6 | Số liệu thu từ SingleStore khớp truy vấn kiểm chứng |
| B7 | Mở rộng | ENH-M4, ENH-M5, ENH-M7, ENH-M8, ENH-R2, ENH-R6 | Theo kết quả Q-12 đến Q-14 |

Thời lượng từng bước: Chưa xác định.

## 8. Cần xác nhận

Bổ sung vào bảng §7 của plan (Q-01 đến Q-06 giữ nguyên):

| ID | Nội dung |
|---|---|
| Q-07 | Phiên bản OpenMetadata đang dùng; có đẩy kết quả và sự cố sang OpenMetadata thay vì phát triển UI-01/UI-02 riêng không |
| Q-08 | Lớp ML bật hay tắt mặc định; nếu bật thì cần DEC riêng và số liệu cơ sở riêng |
| Q-09 | Có chấp nhận `k_fail = 4.8` cho 2 monitor phân đoạn (cần ID DEC-22) hay chuyển sang hiệu chỉnh đa kiểm định có công thức |
| Q-10 | Bộ quy tắc đang ở bản 0.1 Dự thảo: validator bám theo bản này hay chờ bản phê duyệt |
| Q-11 | Có chấp nhận Playwright (Node) là phụ thuộc của CI cho TST-09 không |
| Q-12 | Phạm vi lưu mẫu khóa dòng lỗi (ENH-M7): trường nào được lưu, dạng gốc hay băm, thời hạn lưu |
| Q-13 | Đơn vị vận hành pipeline có chấp nhận cơ chế dừng job hạ nguồn khi có sự cố P1 (ENH-M6) không |
| Q-14 | Định dạng contract máy đọc được (ENH-R2): dùng Open Data Contract Standard hay theo mẫu từ điển do TTDLQG ban hành |
