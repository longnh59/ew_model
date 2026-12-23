# SP-M01.1 — Kiểm kê & Thẩm định Độc lập Mô hình (9 Phương pháp + 4 Thành phần ML)

Tài liệu này rà soát lại toàn bộ 9 phương pháp phát hiện và 4 thành phần ML của `dq_ew` theo đúng 6 nhóm năng lực chuẩn (**Validation / Anomaly detection / Trend detection / Forecasting / Predictive risk / Root cause analysis**) kèm trạng thái triển khai thực tế và bằng chứng thực nghiệm từ Benchmark v2 (`48 mẫu × 30 seed`).

---

## 1. Ma trận kiểm kê đầy đủ 9 phương pháp & 4 thành phần ML

| # | Thành phần | Phân loại chính xác | Có mã? | Đã nối vào `Engine` thực tế? | Trạng thái chạy hiện tại | Đánh giá trực tiếp (Benchmark v2 hay chỉ unit test?) | Dữ liệu thực chứng minh? | Hơn baseline? |
|---|---|---|---|---|---|---|---|---|
| 1 | `RULE` (`detect.py:100`) | **Validation** *(riêng `OP-05` là đếm ngược)* | Có | **Có** (`engine.py:770`) | **ACTIVE** | Benchmark v2 trực tiếp (10 template) | Chưa (mới dữ liệu tổng hợp & mẫu test nội bộ) | Ngang `FixedThreshold` trên quy tắc tĩnh, có quản trị Tier/lineage |
| 2 | `STATE_DIFF` (`detect.py:108`) | **Validation** (cấu trúc/quyền) | Có | **Có** (`engine.py:775`) | **ACTIVE** | Benchmark v2 trực tiếp (`V2-S23`, `V2-S24`) | Chưa | Có cho breaking schema; **FP 30/30** trên additive (`V2-S24`) |
| 3 | `MAD` (`detect.py:10`) | **Anomaly detection** | Có | **Có** (`engine.py:587`) | **ACTIVE** | Benchmark v2 trực tiếp (18 template) | Chưa | Hơn `MovingAverage`/`Fixed` về Recall & PR-AUC (`0.8397`), **nhưng** mù ngày lễ (`V2-S36`), FP trên EOM/EOQ (`V2-S42`) và regime shift (`V2-S47`) |
| 4 | `HOLT_WINTERS` (`detect.py:117`) | **Forecasting** (+ Anomaly detection) | Có | **Có** (`engine.py:641`) | **Chưa bật mặc định trong `monitors.csv`** | Benchmark v2 trực tiếp (`V2-S18` + multi-horizon `h=1,3,7d`) | Chưa | **Hơn `SeasonalNaive` về MAE** (`1,038.8` vs `1,257.7` tại `h=1d`), **nhưng FP 30/30** khi khuyết 1 ngày (`V2-S18`) |
| 5 | `STL` (`detect.py:176`) | **Forecasting** (+ Anomaly detection) | Có | **Có** (`engine.py:641`) | **Chưa bật mặc định trong `monitors.csv`** | Benchmark v2 trực tiếp (`V2-S20` + multi-horizon `h=1,3,7d`) | Chưa | **Tốt nhất về Forecast MAE** (`949.0` tại `h=1d`, `986.5` tại `h=7d`), **nhưng gây 25 pre-anomaly FP** trên `V2-S20` do `σ` in-sample |
| 6 | `CUSUM` (`detect.py:35`) | **Trend detection** | Có | **Có** (`engine.py:662`) | **ACTIVE** (`LW05`, `LW07`) | Benchmark v2 trực tiếp (`V2-S04`, `V2-S25`, `V2-S45`) | Chưa | **Vượt trội baseline về dẫn dắt drift** (P50 lead `+15 ngày`), **nhưng gây 399 FP sau hồi phục (`V2-S45`)** do không tự decay/reset |
| 7 | `PSI` (`detect.py:48`) | **Anomaly detection** (distribution drift) | Có | **Có** (`engine.py:702`) | **ACTIVE** (`LW09`, `ML01`) | Benchmark v2 trực tiếp (`V2-S21`, `V2-S22`) | Chưa | Bắt 30/30 dịch chuyển lớn, **nhưng bỏ qua mã mới `<1%`** (`detect.py:59`) |
| 8 | `ETA` (`detect.py:65`) | **Predictive risk** | Có | **Có** (`engine.py:723`) | **ACTIVE** (`LW04.raw.eta`) | Benchmark v2 trực tiếp (7 dạng batch + 5 chân trời `120..15m`) | Chưa | **Rất hiệu quả trên batch tuyến tính/treo (`F1 0.84–0.997` ở phân loại SLA)**, **nhưng FP 30/30** khi batch đầu chậm rồi phục hồi (`V2-S39`) và bỏ sót `16/30` batch đuôi chậm (`V2-S28`) |
| 9 | `DAYS_LEFT` (`detect.py:84`) | **Predictive risk** (+ Forecasting) | Có | **Có** (`engine.py:760`) | **ACTIVE** (`LW11.raw.storage`) | Benchmark v2 trực tiếp (`V2-S30`, `V2-S31`) | Chưa | **100% cảnh báo sớm có thể can thiệp** (P50 `+12.5 ngày`), vượt `FixedThreshold` (0%); vẫn trễ ~2 ngày trên tăng hàm mũ |
| M1 | `AlertClassifier` (`ml_layer.py:76`) | **Post-processing triage** (không thuộc 6 nhóm phát hiện chính) | Có | **Có** (`engine.py:872, 1150`) | **ACTIVE có điều kiện** (`n ≥ 10`, cổng Brier in-sample) | Kiểm toán walk-forward ở SP-M01 | Chưa | **CHƯA có lợi ích an toàn:** kích hoạt sai `2/3` seed nhiễu mẫu nhỏ + train-serve skew `fp_rate=0.1` |
| M2 | `MultivariateDetector` (`ml_layer.py:145`) | **Anomaly detection** (đa chiều) | Có | **Chưa nối vào `replay()` / `_handle()`** (`engine.py:1131`) | **Chưa kích hoạt tự động** | Benchmark v2 trực tiếp độc lập (`V2-S09`) | Chưa | Bắt `30/30` phá vỡ tương quan mà baseline đơn biến bỏ sót, nhưng chưa nối vòng đời sự cố |
| M3 | `CrossSeriesForecaster` (`ml_layer.py:203`) | **Anomaly detection** (cold-start) | Có | **Có** (`engine.py:608`, bật khi `params.cross_series=true`) | **Chưa bật trong `monitors.csv` mặc định** | Benchmark v2 trực tiếp (`V2-S19`) | Chưa | Bắt `30/30` cold-start 3 điểm mà MAD/baseline bỏ sót |
| M4 | `MLEtaPredictor` (`ml_layer.py:246`) | **Forecasting** + **Predictive risk** | Có | **Có** (`engine.py:743, 1198`) | **ACTIVE có điều kiện** (`≥10` batch, cổng MAE in-sample) | Benchmark v2 trực tiếp (`V2-S28` + 5 chân trời `120..15m`) | Chưa | **PHÁT HIỆN QUAN TRỌNG:** Giảm **16×–21×** Regression MAE ở chân trời `120m/90m`, **NHƯNG làm tăng P1 Missed Rate từ `1.53%` lên `18.88%` (tệ gấp 12×!)** trên hỗn hợp batch đa dạng (xem Mục 3)! |

*(Lưu ý về **Root cause analysis**: Hiện tại `dq_ew` **KHÔNG** có phân tích nhân quả thống kê; chỉ có gộp cha–con theo đồ thị lineage tĩnh tại `engine.py:854-863`, đo trực tiếp tại `V2-S32` với `0` thông báo trùng.)*

---

## 2. Đánh giá riêng 6 tình huống trọng điểm bắt buộc

1. **`S36 / V2-S36` (Bỏ sót P1 ngày lễ):** Trên toàn bộ **30/30 seed**, sự cố P1 giảm 65% bản ghi ngày `2026-09-01` (`holidays.csv`) bị `engine.py:580-581` trả `SKIP` (`FN = 30/30`, đóng góp 30/47 ca bỏ sót P1). Cơ chế loại trừ nhị phân cần thay bằng Holiday Safety Guard có ngưỡng khẩn cấp ở SP-M02.
2. **`S18 / V2-S18` (Holt-Winters khi thiếu 1 ngày):** Trên toàn bộ **30/30 seed**, chuỗi sạch khuyết 1 ngày thứ Sáu sinh **66 sự kiện FP** (`FP = 30/30` kịch bản) do chỉ số vị trí mảng `t % 7` lệch pha mùa vụ (`detect.py:146,162`).
3. **`S20 / V2-S20` (STL phát cảnh báo giả trước sự cố):**
   - Trên đúng seed 7 v1: **đã tái hiện trọn vẹn 4 sự kiện cảnh báo** (`3 PRE_ANOMALY_FP` vào `08-06, 08-07, 08-09` + `1 TP` vào `08-11`).
   - Trên 30 seed v2: bắt đủ `30/30` sự cố ngày 42, nhưng sinh **25 sự kiện `PRE_ANOMALY_FP`** và tổng **51 sự kiện FP** do `σ` in-sample (`detect.py:210`) bị bó hẹp.
4. **`S24 / V2-S24` (Schema additive lành tính):** Trên **30/30 seed**, thêm 1 cột nullable tương thích ngược đều bị `STATE_DIFF` đánh `FAIL P1` (`30/30` FP).
5. **`S28 / V2-S28` (ETA và deadline cố định):**
   - Trong v1: `deadline = actual_finish - 35` là rò rỉ (0/3 ca v1 vượt hạn 240 phút).
   - Trong v2 (SLA cố định `240 phút`, batch đuôi chậm thật vượt hạn 30/30 seed): hệ thống hiện tại chỉ phát hiện **14/30 (`46.7%`)** và **bỏ sót 16/30 ca P1 (`53.3%`)** vì `consecutive_n=2` cùng bước đo 30 phút chỉ kịp báo trên chưa tới một nửa số seed trước hạn `05:00`.
6. **`S37 / V2-S37` (MAD phát hiện drift chậm nhưng chưa dự báo thời điểm vượt ngưỡng):** `MAD` bắt được 30/30 kịch bản trôi `-0.8%/ngày` khi độ lệch vượt dải `WARN` trước mốc `-25%`, nhưng **không có khái niệm quỹ đạo hay dự báo ngày chạm ngưỡng** — chỉ là cảnh báo phản ứng khi phân bố đã lệch đáng kể; đồng thời trên `V2-S47` (tăng trưởng kinh doanh `+25%` vĩnh viễn), cùng cơ chế `MAD` gây `580` sự kiện FP liên tục.

---

## 3. Bằng chứng thực nghiệm: Giảm MAE KHÔNG đồng nghĩa giảm bỏ sót P1 (ETA 5 chân trời)

Kết quả walk-forward trên 30 seed × 14 batch kiểm thử hỗn hợp 7 dạng (SLA cố định `240 phút`):

| Chân trời trước SLA | `n` batch đang chạy | Task 1 — Linear MAE / RMSE (phút) | Task 1 — `MLEta` MAE / RMSE (phút) | Task 2 — Linear F1 / **P1 Missed** | Task 2 — `MLEta` F1 / **P1 Missed** |
|---|---:|---:|---:|---:|---:|
| **120 phút** (`03:00`) | 393 | `816.37` / `2138.26` | **`50.60` / `57.65`** *(giảm 16× MAE)* | **`0.8428`** / **`1.53%`** | `0.7130` / **`18.88%`** *(tệ gấp 12×!)* |
| **90 phút** (`03:30`) | 323 | `943.17` / `2276.70` | **`43.17` / `50.62`** *(giảm 21× MAE)* | **`0.9772`** / **`1.53%`** | `0.7696` / **`9.69%`** *(tệ gấp 6.3×!)* |
| **60 phút** (`04:00`) | 300 | **`2.49` / `3.38`** | `28.70` / `33.35` | **`0.9772`** / `1.53%` | `0.8540` / `1.53%` |
| **30 phút** (`04:30`) | 247 | **`2.05` / `2.82`** | `20.53` / `24.42` | **`0.9873`** / **`1.02%`** | `0.8974` / `4.08%` |
| **15 phút** (`04:45`) | 231 | **`1.74` / `2.46`** | `17.97` / `21.52` | **`0.9974`** / **`0.51%`** | `0.9024` / `5.61%` |

> **Giải thích cơ chế:** Ở `120m/90m` trước SLA, `mid_stall` có tốc độ `~2 rows/s` khiến `Linear ETA` ngoại suy rất lớn (MAE `~816–943 phút`), nhưng về mặt **phân loại nhị phân có trễ SLA không**, nó đoán đúng **98.47%** ca vi phạm (`P1 Missed = 1.53%`). Ngược lại, `MLEtaPredictor` dùng hồi quy Ridge L2 bị kéo về trung bình của hỗn hợp 7 dạng batch nên giảm MAE toàn cục xuống `43–50 phút`, nhưng lại **đánh giá quá lạc quan các batch trễ thật**, làm `P1 Missed` vọt lên `18.88%`! Do đó ở SP-M02 phải **tách mô hình phân loại rủi ro vi phạm SLA (bất đối xứng phạt FN P1)** khỏi mô hình hồi quy thời gian hoàn thành.
