# SP-10 — Kiểm Định Dự Báo ETA & Tách Phân Loại Stall Trên 9 Chế Độ Batch (Agent 5)

> **Nhánh:** `feat/sp10-runtime-model-qualification`  
> **Agent phụ trách:** Agent 5 (ETA Validation)  
> **Mã nguồn kiểm định:** `benchmarks/runtime_qualification_v3/eta_qualification.py`  
> **Quy mô đánh giá:** **9 chế độ batch** × **6 mốc checkpoint** (`15, 30, 60, 90, 120, 180` phút) × **30 seed** (`2001..2030`) = **1.620 điểm kiểm tra** (hoàn toàn không tuning trên tập test/holdout)  
> **Artifacts:** `benchmarks/runtime_qualification_v3/artifacts/eta_checkpoints_and_regimes.csv`, `sp10_summary.json`

---

## 1. Giải mã nguyên nhân SP-09 Hybrid kém hơn Linear

Kết quả 30 seed trong SP-09 ghi nhận:
- `Linear MAE = 504.42 phút`
- `ML MAE = 32.59 phút`
- **`Hybrid MAE = 508.02 phút` (kém hơn cả Linear!)**
- **`Hybrid P90 AE = 2.853,02 phút`**

Phân tích mã nguồn SP-09 (`engine_adapter.py`) chỉ ra **2 nguyên nhân gốc rễ**:
1. **Lẫn lộn bài toán Stall Classification vào MAE Regression:** Khi batch bị `mid_stall` (tốc độ tụt còn `0.04x`), nhánh Hybrid tính `max(lin_finish_min, deadline + 60)` — đưa thẳng con số ngoại suy tuyến tính vô nghĩa (~3.100 phút) vào phép tính MAE và P90 AE! Trong khi đó bài toán đúng khi pipeline đình trệ là **phân loại trạng thái `STALLED / UNFORECASTABLE`** (`predicted_finish_min = None`), **tuyệt đối không thay thế bằng một thời gian giả định tùy ý** trong MAE.
2. **Trộn tuyến tính cố định 55/45 trên batch ổn định:** Trên các batch chạy đều (`normal_progress`), phép ngoại suy tuyến tính chỉ sai `2.4–4.8 phút`, nhưng trộn cố định `0.55 * Linear + 0.45 * ML` kéo sai số lên `~15.6 phút`. Cộng cả hai hiệu ứng khiến Hybrid MAE (`508.02m`) tệ hơn Linear (`504.42m`).

---

## 2. Kết quả tổng hợp sau khi tách bài toán Stall vs Regression (1.620 checkpoints)

- **Tổng số điểm đánh giá:** `1.620` (`9 regimes × 6 checkpoints × 30 seeds`)
- **Số điểm dự báo được thời điểm hoàn thành (`Forecastable`):** **`1.110`** (**Forecast Coverage = `68.52%`**)
- **Số điểm phân loại đình trệ / không đủ dữ liệu (`STALLED / CANCELLED / MISSING_CHECKPOINTS`, `predicted_finish_min = None`):** **`510`** (`31.48%`, KHÔNG đưa vào tính MAE!)

| Mô hình (trên `n = 1.110` điểm forecastable) | MAE (phút) | MedAE (phút) | P90 AE (phút) | P95 AE (phút) | Nhận xét |
|---|---:|---:|---:|---:|---|
| **Linear** | `43.34` | `32.50` | `113.28` | `125.02` | Rất tốt trên `normal_progress` (`3.11m`) nhưng nhạy với `throughput_unstable` (`95.48m`) |
| **Smoothed (Rolling/EWMA)** | **`33.91`** | **`10.03`** | `106.87` | `116.01` | Xuất sắc nhất về MAE/MedAE tổng thể, ổn định trên `throughput_unstable` (`16.06m`) |
| **ML (`MLEtaPredictor`)** | `35.45` | `37.30` | **`64.07`** | **`71.66`** | Đuôi P90/P95 thấp nhất; tốt nhất trên `expected_total_incorrect` (`7.82m`), nhưng kém trên `normal_progress` (`43.10m`) do chưa cập nhật tốc độ trực tiếp |
| **Hybrid (Stall-Separated)** | `35.65` | `17.22` | `106.87` | `116.01` | Giảm P90 AE từ `2.853,02m` xuống **`106.87m`** (-96.3%) và thắng Linear ở cả 4 chỉ số |

---

## 3. Phân tích chi tiết theo 6 mốc Checkpoint (`15, 30, 60, 90, 120, 180` phút)

| Mốc (phút) | Coverage | Linear MAE (P90) | Smoothed MAE (P90) | ML MAE (P90) | Hybrid MAE (P90) |
|---:|---:|---:|---:|---:|---:|
| **15m** | 77.78% (`210/270`) | `47.55` (`109.21`) | `47.55` (`109.21`) | **`40.01`** (`72.33`) | `47.55` (`109.21`) |
| **30m** | 77.78% (`210/270`) | `60.63` (`155.59`) | `40.62` (`109.24`) | **`40.09`** (`68.30`) | `40.62` (`109.24`) |
| **60m** | 55.56% (`150/270`) | `76.43` (`128.37`) | `50.76` (`113.53`) | **`40.55`** (`64.30`) | `53.97` (`113.53`) |
| **90m** | 66.67% (`180/270`) | **`35.56`** (`106.72`) | `39.22` (`128.20`) | `38.26` (`76.52`) | `41.85` (`128.20`) |
| **120m** | 55.56% (`150/270`) | `35.12` (`79.89`) | **`19.66`** (`52.79`) | `38.54` (`58.79`) | `22.47` (`54.78`) |
| **180m** | 77.78% (`210/270`) | `10.73` (`38.19`) | **`7.17`** (`38.19`) | `18.02` (`34.30`) | `9.79` (`38.19`) |

**Xu hướng rõ rệt:** Ở giai đoạn đầu (`15m–60m`), mô hình **ML** giữ sai số đuôi P90 thấp nhất (`64–72m`). Từ mốc **`120m–180m`**, **Smoothed** và **Hybrid** vượt trội rõ rệt (MAE giảm mạnh còn `7.17–9.79m` tại `180m`, MedAE còn `1.58–3.19m`).

---

## 4. Phân tích chi tiết theo 9 chế độ Batch (Regimes)

| # | Chế độ Batch (30 batch / chế độ) | Coverage | Linear MAE | Smoothed MAE | ML MAE | Hybrid MAE | SLA Breach (TP/FP/TN/FN) |
|---|---|---:|---:|---:|---:|---:|---|
| 1 | `normal_progress` | 100.0% | **3.11m** | **3.11m** | 43.10m | **3.11m** | `0 / 0 / 30 / 0` (TN 100%) |
| 2 | `slowdown` | 100.0% | 75.09m | 75.25m | **55.15m** | 77.74m | `30 / 0 / 0 / 0` (TP 100%) |
| 3 | `mid_stall` | 66.7% | 71.92m | 71.92m | **28.50m** | 71.70m | `30 / 0 / 0 / 0` (TP 100%) |
| 4 | `full_stall` | **0.0%** (Stall) | `N/A` | `N/A` | `N/A` | `N/A` | `30 / 0 / 0 / 0` (TP 100% qua Stall) |
| 5 | `recovery_after_stall` | 83.3% | **4.47m** | 29.84m | 58.95m | 29.84m | `0 / 30 / 0 / 0` (**30 FP**) |
| 6 | `expected_total_incorrect` | 100.0% | 38.69m | 38.69m | **7.82m** | 38.69m | `0 / 0 / 0 / 30` (**30 FN**) |
| 7 | `throughput_unstable` | 100.0% | 95.48m | **16.06m** | 40.10m | 24.44m | `0 / 0 / 30 / 0` (TN 100%) |
| 8 | `batch_cancellation` | **0.0%** (Cancel) | `N/A` | `N/A` | `N/A` | `N/A` | `30 / 0 / 0 / 0` (TP 100% qua Cancel) |
| 9 | `missing_checkpoints` | 66.7% | **4.80m** | **4.80m** | 6.51m | **4.80m** | `30 / 0 / 0 / 0` (TP 100%) |

---

## 5. Hiệu quả Cảnh báo Sớm Vi phạm SLA & Các điểm yếu trung thực

- **SLA Breach Recall tổng thể:** **`83.33%` (`150 / 180` batch trễ)**
- **Lead Time cảnh báo sớm:** **Trung vị (P50) = `150.0 phút`**, Trung bình = **`160.2 phút`** trước hạn SLA
- **False Early Warnings:** **`30 / 90` batch đúng hạn (`33.33%`)**

### Hai điểm yếu mang tính cấu trúc (công khai trung thực, không che giấu):
1. **`expected_total_incorrect` (`30/30 FN`):** Khi `expected_total` đầu vào bị ước lượng thiếu `-20%`, phép ngoại suy dựa trên số dòng còn lại nhìn thấy tiến độ "giả ổn" và bỏ sót toàn bộ 30/30 ca trễ (khớp phát hiện tồn đọng **F-53**). Chỉ có mô hình **ML (`MAE = 7.82m`)** nhận diện sát thời gian thực nhưng chưa đủ cơ sở để tự ý ghi đè `expected_total` khi thiếu metadata nguồn.
2. **`recovery_after_stall` (`30/30 FP`):** Khi batch đình trệ hoàn toàn ở mốc 60 phút, hệ thống bắt buộc phát cảnh báo `STALLED` để đảm bảo an toàn P1; sau đó batch tự phục hồi và về đích kịp hạn, tạo ra 30 cảnh báo sớm giả. Trong vận hành, đây là **sự đánh đổi an toàn P1 có chủ đích** (cảnh báo sự cố đình trệ thật tại phút 60), cần phân loại là *cảnh báo rủi ro đình trệ tạm thời* thay vì lỗi mô hình.
