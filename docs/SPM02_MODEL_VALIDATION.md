# SP-M02 — Kiểm định Mô hình (F-39 ETA Per-Archetype, F-44 End-to-End, F-45 Raw Audit & F-46 Calibration)

Tài liệu báo cáo kết quả kiểm định độc lập cho các bài toán dự báo ETA, hiệu chuẩn rủi ro và luồng toàn trình thực tế trên benchmark v2.1 (`benchmarks/early_warning_v2_1/results.json`).

---

## 1. F-39 — Đánh giá ETA Theo Từng Archetype & 5 Horizon (Không loại bỏ `mid_stall`)

### 1.1 Tái hiện chính xác hiện tượng méo MAE do `mid_stall` (Horizon 120 phút trước SLA)

| Tập đánh giá (120m trước SLA cố định 240m) | Số batch | Linear ETA MAE | Linear ETA RMSE | ML ETA MAE | ML ETA RMSE | Kết luận kiểm toán |
|---|---:|---:|---:|---:|---:|---|
| **Tất cả batch (`mixed_all`)** | **393** | **816.3715** | 2,138.2638 | **50.5996** | 57.6480 | ML có MAE thấp hơn **chỉ vì** 60 ca `mid_stall` làm Linear vọt lên `5,185.16` phút |
| **Loại `mid_stall` (`mixed_excluding_mid_stall`)** | **333** | **29.2015** | 62.5716 | **51.1619** | 57.0704 | Trên 333 batch không đình trệ, **Linear vượt trội ML (`29.20` vs `51.16`)!** |

### 1.2 So sánh 6 Chiến lược trên Đầy đủ 5 Horizon (`120m`, `90m`, `60m`, `30m`, `15m`)

| Horizon | Chiến lược | Avail | All MAE | No-Stall MAE | Prec | Rec | F1 | P1 Missed | Actionable EW |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **120m** | `linear_eta` | 1.000 | 816.37 | 29.20 | 0.6881 | 0.7092 | 0.6985 | 0.2908 | 0.7092 |
| **120m** | `smoothed_eta` | 1.000 | 645.97 | 53.43 | 0.5563 | 0.4031 | 0.4675 | 0.5969 | 0.4031 |
| **120m** | `robust_rolling_median_eta` | 1.000 | 852.16 | 45.82 | 0.6228 | 0.5306 | 0.5730 | 0.4694 | 0.5306 |
| **120m** | `stall_detector` | 0.847 | 45.82 | 45.82 | 0.6960 | 0.8061 | 0.7470 | 0.1939 | 0.8061 |
| **120m** | `ml_eta` | 1.000 | 50.60 | 51.16 | 0.6083 | 0.6735 | 0.6392 | 0.3265 | 0.6735 |
| **120m** | **`hybrid_eta`** | **0.847** | **34.91** | **34.91** | 0.6555 | **1.0000** | **0.7919** | **0.0000** | **1.0000** |
| **90m** | `linear_eta` | 1.000 | 943.17 | 3.18 | 1.0000 | 0.7092 | 0.8299 | 0.2908 | 0.7092 |
| **90m** | `stall_detector` | 0.814 | 17.19 | 17.19 | 0.8270 | 1.0000 | **0.9053** | **0.0000** | **1.0000** |
| **90m** | `ml_eta` | 1.000 | 43.17 | 41.75 | 0.6318 | 0.7092 | 0.6683 | 0.2908 | 0.7092 |
| **90m** | **`hybrid_eta`** | **0.814** | 28.75 | 28.75 | 0.7232 | **1.0000** | 0.8394 | **0.0000** | **1.0000** |
| **60m** | `linear_eta` | 1.000 | 2.49 | 2.61 | 0.9698 | 0.9847 | 0.9772 | 0.0153 | 0.9847 |
| **60m** | `stall_detector` | 1.000 | 2.08 | 2.06 | 0.9799 | 0.9949 | **0.9873** | 0.0051 | 0.9949 |
| **60m** | `ml_eta` | 1.000 | 28.70 | 31.29 | 0.7539 | 0.9847 | 0.8540 | 0.0153 | 0.9847 |
| **60m** | **`hybrid_eta`** | 1.000 | 13.30 | 8.29 | 0.8485 | **1.0000** | 0.9180 | **0.0000** | **1.0000** |
| **30m** | `linear_eta` | 1.000 | 2.05 | 2.37 | 0.9848 | 0.9898 | 0.9873 | 0.0102 | 0.9898 |
| **30m** | `ml_eta` | 1.000 | 20.53 | 22.48 | 0.8430 | 0.9592 | 0.8974 | 0.0408 | 0.9592 |
| **30m** | **`hybrid_eta`** | 1.000 | 7.01 | 6.79 | 0.8634 | **1.0000** | 0.9267 | **0.0000** | **1.0000** |
| **15m** | `linear_eta` | 1.000 | 1.74 | 2.14 | 1.0000 | 0.9949 | 0.9974 | 0.0051 | 0.0000 |
| **15m** | `ml_eta` | 1.000 | 17.97 | 19.69 | 0.8645 | 0.9439 | 0.9024 | 0.0561 | 0.0000 |
| **15m** | **`hybrid_eta`** | 1.000 | 6.69 | 6.78 | 0.8559 | **1.0000** | 0.9224 | **0.0000** | 0.0000 |

### 1.3 Bảng Phân rã Theo Từng Archetype (Horizon 120 phút)

| Archetype | n | Linear MAE / Rec | Stall Detector Avail / MAE / Rec | ML MAE / Rec | Hybrid Avail / MAE / Rec |
|---|---:|---|---|---|---|
| `early_completion` | 33 | 0.19 / — | 1.0 / 0.19 / — | 54.44 / — | 1.0 / 7.46 / — |
| `linear_ontime` | 60 | 0.76 / — | 1.0 / 0.54 / — | 53.27 / — | 1.0 / 5.46 / — |
| `linear_late` | 60 | 5.15 / 1.000 | 1.0 / 4.32 / 1.000 | 45.30 / 1.000 | 1.0 / 5.15 / 1.000 |
| `near_deadline` | 60 | 3.14 / 0.864 | 1.0 / 2.84 / 0.909 | 10.26 / 0.773 | 1.0 / 26.10 / **1.000** |
| `nonlinear_slow_tail` | 60 | 6.25 / 1.000 | 1.0 / 99.63 / 0.400 | 74.24 / 0.917 | 1.0 / **6.25 / 1.000** |
| `nonlinear_slow_start_recover` | 60 | 146.67 / — | 1.0 / 146.87 / — | 70.94 / — | 1.0 / 146.67 / — |
| `mid_stall` | 60 | **5,185.16 / 0.000** | **0.0 (`STALL`) / N/A / 1.000** | 47.48 / **0.000** | **0.0 (`STALL`) / N/A / 1.000** |

**Kết luận kiểm định ML vs Traditional ETA:**
- **KHÔNG đề xuất để `ml_eta` thay thế ETA truyền thống/hybrid:** Ở mọi horizon, `ml_eta` vừa kém MAE trên batch không đình trệ vừa **làm tăng tỷ lệ bỏ sót P1** (`32.65%` tại 120m, `4.08%` tại 30m, `5.61%` tại 15m).
- **`hybrid_eta` (kết hợp tách `stall_detector` + ước lượng bảo thủ theo đặc trưng quan sát tại thời điểm $t$)** là phương án duy nhất đạt **`P1 Missed Rate = 0.00%`** trên tất cả 5 horizon, đồng thời báo minh bạch `eta_available = False` (`availability = 0.847` tại 120m) thay vì xuất ETA ảo 5,000+ phút cho 60 ca `mid_stall`.

---

## 2. F-46 — Hiệu chuẩn Rủi ro (`Validation 101..115 -> Holdout 116..130`)

Điểm thô chưa hiệu chuẩn được đổi tên thành `breach_risk_score`. Mô hình Platt (`EmpiricalRiskCalibrator`) chỉ được fit trên `n = 195` batch Validation (horizon 120m) và đánh giá hoàn toàn ngoài mẫu trên `n = 198` batch Holdout:

| Chiến lược | Holdout `risk_score` thô (Brier / ECE) | Holdout Platt-Calibrated (Brier / ECE) | Thay đổi Brier / ECE |
|---|---|---|---|
| `linear_eta` | `0.2112` / `0.2481` | `0.2037` / `0.2595` | Brier `-3.5%` / ECE `+4.6%` |
| **`hybrid_eta`** | `0.2120` / `0.2173` | **`0.1803` / `0.1639`** | **Brier `-15.0%` / ECE `-24.6%`** |
| `ml_eta` | `0.2092` / `0.2079` | `0.2103` / `0.2103` | Không cải thiện (phản ánh chất lượng phân tách kém trên `mid_stall`) |

### Reliability Curve trên Holdout cho `hybrid_eta` (Platt-Calibrated, `n = 198`)

| Khoảng xác suất | Số mẫu (`count`) | Độ tin cậy TB (`avg_confidence`) | Tỷ lệ vi phạm thực (`empirical_positive_rate`) |
|---|---:|---:|---:|
| `0.0–0.1` | 32 | 0.0830 | 0.0000 |
| `0.1–0.2` | 16 | 0.1120 | 0.0000 |
| `0.3–0.4` | 5 | 0.3607 | 0.4000 |
| `0.4–0.5` | 24 | 0.4550 | 0.3750 |
| `0.5–0.6` | 9 | 0.5525 | 1.0000 |
| `0.6–0.7` | 39 | 0.6577 | 0.9231 |
| `0.7–0.8` | 62 | 0.7306 | 0.6774 |
| `0.8–0.9` | 11 | 0.8368 | 0.0909 |

> **Nhận xét trung thực:** Khoảng `0.8–0.9` (`n = 11`, tỷ lệ dương thực `9.1%`) rơi vào nhóm `nonlinear_slow_start_recover` (chậm đầu nặng rồi phục hồi). Vì vậy khi chưa triển khai hiệu chuẩn trên dữ liệu lịch sử thực tế của từng job, giao diện vận hành chỉ được hiển thị `breach_risk_score` (thang điểm rủi ro), **không** khẳng định là xác suất tuyệt đối.

---

## 3. F-44 — Kết quả Benchmark Toàn Luồng Thực End-to-End

Chạy toàn chuỗi `Collector fixture -> Engine -> Policy -> Lineage Correlation -> Incident -> Notification` (`ablation_runner.py:1269`):

| Hạng mục kiểm chứng trên cùng luồng thực | `A0_baseline` | `A6_all_flags` | Kết luận |
|---|---|---|---|
| Sự cố P1 ngày lễ (`2026-09-01`, sụt 66.7%) | `SKIP` (Mở incident: `False`) | **`FAIL` (Mở incident: `True`)** | Triệt tiêu điểm mù P1 |
| Thêm cột nullable (`ghi_chu`) | `FAIL` (FP incident: `True`) | **`PASS` (FP incident: `False`)** | Triệt tiêu FP schema cộng thêm |
| Batch đình trệ ETA (`rate=0.5`) | `WARN` | **`FAIL` (`STALL_DETECTED`)** | Cảnh báo kịp thời mức nghiêm trọng |
| Lan truyền lineage 3 bậc (`raw -> stg -> mart`) | 2 root / 2 child / 2 notif (2 P1) | 2 root / 2 child / 2 notif (2 P1) | Bảo toàn correlation, 0 trùng notif |

---

## 4. F-45 — Kiểm toán Tái tính Từ Raw Event Log

- File nén: `benchmarks/early_warning_v2_1/raw_events_a6.jsonl.gz` (toàn bộ `A6` across 30 seeds).
- Kiểm thử tự động `test_04_f45_recompute_all_derivable_metrics_directly_from_raw_events_gz` tái tính độc lập tổng số phép đo, phân phối classification Level 2 (`SKIPPED=60`, `UNKNOWN=0`), và toàn bộ Level 3 (`TP`, `FP`, `PRE_ANOMALY_FP=23`, `Precision=0.8219`, `Recall=0.6623`, `F1=0.7335`) — **khớp chính xác 100% với `results.json`**.
