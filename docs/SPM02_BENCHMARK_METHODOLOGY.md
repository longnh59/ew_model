# SP-M02 — Phương pháp luận Benchmark v2.1 (Validation / Holdout & Ablation Study)

- **Thư mục benchmark mới:** `benchmarks/early_warning_v2_1/`
- **Benchmark đóng băng (bất biến 100%):**
  - `benchmarks/early_warning/` (v1 — SP-M01)
  - `benchmarks/early_warning_v2/` (v2 — SP-M01.1)
- **Xác minh bất biến:** `git diff --stat d1a30f4 -- benchmarks/early_warning/ benchmarks/early_warning_v2/ live_lab/` trả về **0 dòng thay đổi**.

---

## 1. Kiến trúc Phân chia Tập Dữ liệu (Validation vs Holdout)

Để chống hoàn toàn việc chọn mô hình hoặc điều chỉnh ngưỡng trên tập đánh giá cuối:

| Tập dữ liệu | Danh sách Seed | Số kịch bản mỗi cấu hình (`48 template × seeds`) | Mục đích sử dụng |
|---|---|---|---|
| **Validation Split** | `101..115` (15 seeds) | `720` runs | Kiểm chứng thiết kế thuật toán và **fit mô hình hiệu chuẩn Platt (F-46)** |
| **Holdout Split** | `116..130` (15 seeds) | `720` runs | **Đánh giá ngoài mẫu độc lập**, tuyệt đối không dùng để chọn thuật toán hay điều chỉnh ngưỡng |
| **Toàn tập (All Seeds)** | `101..130` (30 seeds) | `1,440` runs | Báo cáo đầy đủ đối chiếu trực tiếp với baseline v2 (`d1a30f4`) |

- **Đơn vị quan sát độc lập:** `48` template nghiệp vụ độc lập trên đủ `15` nhóm chất lượng dữ liệu (Freshness, Completeness, Accuracy, Consistency, Uniqueness, Validity, Referential Integrity, Volume, Distribution Drift, Schema Drift, Pipeline Performance, SLA Prediction, Storage Capacity, Lineage Propagation, Data Reconciliation).

---

## 2. Xử lý Đầy đủ các Phát hiện Kiểm toán Benchmark (F-39, F-42..F-46)

### 2.1 F-39 — Phân tách ETA theo từng Archetype (Không loại bỏ `mid_stall`)
- Đánh giá đồng thời **6 chiến lược** (`linear_eta`, `smoothed_eta`, `robust_rolling_median_eta`, `stall_detector`, `ml_eta`, `hybrid_eta`) tại **5 horizon** (`120, 90, 60, 30, 15` phút trước SLA cố định 240 phút).
- Báo cáo song song 3 góc nhìn:
  1. `mixed_all` (**đầy đủ 393 batch** tại horizon 120 phút, gồm cả `mid_stall`)
  2. `mixed_excluding_mid_stall` (**333 batch** loại `mid_stall` để định lượng mức độ méo MAE)
  3. `by_archetype`: tách rõ từng loại trong **7 archetype** (`early_completion`, `linear_late`, `linear_ontime`, `mid_stall`, `near_deadline`, `nonlinear_slow_start_recover`, `nonlinear_slow_tail`).
- Tách riêng 5 chiều đánh giá: **ETA Regression (MAE/RMSE)**, **Breach Classification (Prec/Rec/F1)**, **Actionable Early Warning Rate**, **P1 Safety (`p1_missed_rate`)**, và **Model Availability Rate**.

### 2.2 F-42 — 4 Mẫu số Cảnh báo Giả Tách Biệt
Không trộn lẫn các đơn vị khác nhau vào một chỉ số `false_alerts/day` mơ hồ. Mọi cấu hình `A0..A6` đều báo cáo đủ 4 chỉ số độc lập:
1. `false_alerts_per_measurement` = $\text{FP events} / \text{total measurements}$
2. `false_alerts_per_monitor_day` = $\text{FP events} / \text{clean monitor-days}$
3. `false_notifications_per_asset_day` = $\text{false notifications} / \text{clean asset-days}$
4. `false_notifications_per_operator_day` = $\text{false notifications} / (\text{clean asset-days} \times N_{\text{operators}})$ (với giả định minh bạch $N_{\text{operators}} = 2$).

### 2.3 F-43 — Kiểm soát Chống Gian lận Routing (Causal-Only Enforcement)
- Kiểm thử AST/mã nguồn tự động (`test_01_f43_no_archetype_scenario_or_gt_routing_in_eta_strategy` tại `dq_ew/test_spm02_hybrid_eta.py`) xác nhận `dq_ew/eta_strategy.py` không chứa bất kỳ tham chiếu nào đến tên archetype (`mid_stall`, `slow_tail`, `slow_start`, `near_deadline`, `early_completion`), `scenario_id`, hay `ground_truth`.

### 2.4 F-44 — Benchmark Toàn Luồng Thực End-to-End
- Hàm `run_f44_real_end_to_end_flow_benchmark()` (`benchmarks/early_warning_v2_1/ablation_runner.py:1269`) chạy trực tiếp toàn chuỗi:
  `Collector fixture -> dq_ew.Engine -> Policy -> Lineage Correlation -> Incident -> Notification`
  cho cả `A0_baseline` và `A6_all_flags` trên cùng dữ liệu tổng hợp chứa đồng thời: sự cố P1 ngày lễ, thêm cột nullable, batch đình trệ ETA và lan truyền lineage 3 bậc.

### 2.5 F-45 — Kiểm toán Tái tính Từ Raw Events
- Toàn bộ sự kiện mức đo của `A6` (`15,981` dòng) được xuất ra file nén xác định `benchmarks/early_warning_v2_1/raw_events_a6.jsonl.gz`.
- Kiểm thử `test_04_f45_recompute_all_derivable_metrics_directly_from_raw_events_gz` đọc trực tiếp file raw này, tự tính lại toàn bộ chỉ số Level 2 và Level 3 (bao gồm TP/FP/Pre-anomaly FP/Precision/Recall/F1) và khẳng định khớp **chính xác 100%** với `results.json`.

### 2.6 F-46 — Tách `risk_score` vs Xác suất Đã Hiệu chuẩn
- Điểm rủi ro thô chưa qua hiệu chuẩn được đặt tên tường minh là `breach_risk_score` (không gọi là xác suất).
- Thực hiện hiệu chuẩn Platt (`EmpiricalRiskCalibrator`) trên tập Validation (`n = 195` batch tại 120 phút) và đánh giá trên tập Holdout (`n = 198` batch) bằng **Brier Score**, **ECE** và **Reliability Curve** 10 khoảng.

---

## 3. Cấu trúc Ablation Study (`A0..A6`)

| Mã cấu hình | Cờ được bật | Mục tiêu đo lường |
|---|---|---|
| **A0** | Không (tất cả `false`) | Baseline SP-M01.1 hiện hữu |
| **A1** | `holiday_calendar_safety` | Hiệu quả xử lý điểm mù P1 ngày lễ (`V2-S36`) & trade-off ngày lễ giảm nhẹ (`V2-S42`) |
| **A2** | `hybrid_eta_stall` | Hiệu quả dự báo SLA (`V2-S28`), đình trệ & tác động lên batch chậm đầu phục hồi (`V2-S39`) |
| **A3** | `calendar_aware_seasonality` | Hiệu quả căn lịch HW (`V2-S18`) và giảm FP trước sự cố của STL (`V2-S20`) |
| **A4** | `cusum_recovery_and_regime` | Hiệu quả giảm cảnh báo dư âm hậu phục hồi (`V2-S45`) mà vẫn giữ cảnh báo `V2-S47` |
| **A5** | `schema_contract_classification` | Hiệu quả triệt tiêu FP thêm cột nullable (`V2-S24`) nhưng giữ bắt breaking schema/grant |
| **A6** | Tất cả 5 cờ (`A1 + A2 + A3 + A4 + A5`) | Hiệu quả tổng hợp toàn hệ thống & kiểm tra tương tác chéo giữa các cải tiến |

---

## 4. Nguyên tắc Đo Tài nguyên & Tính Tái lập

- **Bộ nhớ (`peak_memory_kb`):** Đo bằng `tracemalloc` trên seed đại diện (`seeds[0]`, đủ 48 template) để phản ánh chính xác mức đỉnh bộ nhớ mà **không** làm sai lệch `cpu_time_sec` (do `tracemalloc` làm chậm vòng lặp Python ~6×).
- **Thời gian CPU (`cpu_time_sec`):** Đo bằng `time.perf_counter()` trên toàn bộ `30 seeds × 48 templates = 1,440` kịch bản khi `tracemalloc` đã tắt.
- **Tính tái lập:** Kiểm thử `test_06` chạy `run_benchmark_v2_1(seeds=(101, 102))` hai lần độc lập và khẳng định mọi chỉ số đầu ra giống hệt nhau 100%.
