# SP-M02.1 — Kết quả Benchmark v2.2 Trên Engine Thật (`A0, A6, B1..B5`) & F-51

Nguồn máy đọc được:
- `benchmarks/early_warning_v2_2/results.json`
- `benchmarks/early_warning_v2_2/ablation_summary.csv`
- `benchmarks/early_warning_v2_2/raw_events_v2_2.jsonl.gz` (tái tính đối chiếu 100% ở `test_06`)

---

## 1. Bảng Ablation 14 Chỉ số Trên Engine Thật (420 Lượt Quan sát = 7 Archetype × 60 Seeds `101..130, 201..230`, `refresh_ml=False`)

| Cấu hình | Batch | Trễ thực | Dự báo (L1) | WARN / FAIL / RM / Unav | Incident | P1 Notif | L4 TP / FP / TN / FN | P1 Missed | Prec | Rec | F1 | Lead Time P10/P50/P90 (m) | Insuff | Div | CPU (s) | Mem (KB) |
|---|---:|---:|---:|---|---:|---:|---|---:|---:|---:|---:|---|---:|---:|---:|---:|
| **A0** | 420 | 200 | 283 | 1251 / 0 / 0 / 0 | 244 | 244 | `174 / 70 / 150 / 26` | 0.1300 | 0.7131 | 0.8700 | 0.7838 | 30 / 120 / 180 | 0.0 | 0 | 3.033 | 158.6 |
| **A6** | 420 | 200 | 283 | 1264 / 120 / 0 / 0 | 268 | 268 | `198 / 70 / 150 / 2` | 0.0100 | 0.7388 | 0.9900 | 0.8462 | 60 / 120 / 180 | 0.0 | 0 | 3.245 | 135.1 |
| **B1** | 420 | 200 | 283 | 1264 / 120 / 0 / 0 | 268 | 268 | `198 / 70 / 150 / 2` | 0.0100 | 0.7388 | 0.9900 | 0.8462 | 60 / 120 / 180 | 0.0 | 0 | 3.288 | 135.9 |
| **B2** | 420 | 200 | 283 | 1264 / 120 / 0 / 0 | 270 | 270 | `200 / 70 / 150 / 0` | **0.0000** | 0.7407 | **1.0000** | 0.8511 | 90 / 150 / 180 | 0.0 | **0** | 3.699 | 138.6 |
| **B3_shadow** | 420 | 200 | 283 | 1264 / 120 / 0 / 0 | 270 | 270 | `200 / 70 / 150 / 0` | **0.0000** | 0.7407 | **1.0000** | 0.8511 | 90 / 150 / 180 | 0.0 | **0** | 3.768 | 139.1 |
| **B3** | 420 | 200 | 283 | 708 / 120 / 556 / 0 | 207 | 207 | **`200 / 7 / 213 / 0`** | **0.0000** | **0.9662** | **1.0000** | **0.9828** | 60 / 90 / 150 | 0.0 | **0** | 3.592 | 138.7 |
| **B4** | 420 | 200 | 278 | 1248 / 120 / 0 / 0 | 270 | 270 | `200 / 70 / 150 / 0` | **0.0000** | 0.7407 | **1.0000** | 0.8511 | 90 / 150 / 180 | 0.0 | **0** | 9.135 | 329.5 |
| **B5** | 420 | 200 | 278 | 708 / 120 / 540 / 0 | 207 | 207 | **`200 / 7 / 213 / 0`** | **0.0000** | **0.9662** | **1.0000** | **0.9828** | 60 / 90 / 150 | 0.0 | **0** | 9.080 | 320.9 |

- **Đối chiếu Baseline Độc lập:** `A0 = 174 TP, 70 FP, 26 FN` và `A6 = 198 TP, 70 FP, 2 FN` khớp **chính xác 100%** với số liệu kiểm chứng độc lập (không hardcode, sinh trực tiếp từ `dq_ew.engine.Engine` thật).
- **Thời gian can thiệp còn lại (`intervention_remaining_min`):** Tại `B5`, `P10 = 60.0m`, `P50 = 90.0m`, `P90 = 150.0m` (mọi ca trễ đều có ít nhất 60 phút can thiệp ở P10!).

---

## 2. Phân rã Theo Từng Archetype (`A6` vs `B2` vs `B5` trên Engine Thật)

| Archetype (60 lượt/loại) | `A6` (TP/FP/TN/FN \| P1 \| LT50) | `B2` (TP/FP/TN/FN \| P1 \| LT50) | `B5` (TP/FP/TN/FN \| P1 \| RM \| LT50) |
|---|---|---|---|
| `linear_late` | `60/0/0/0` \| P1=60 \| 180m | `60/0/0/0` \| P1=60 \| 180m | **`60/0/0/0` \| P1=60 \| RM=233 \| 60m** |
| `nonlinear_slow_tail` | `60/0/0/0` \| P1=60 \| 90m | `60/0/0/0` \| P1=60 \| 120m | **`60/0/0/0` \| P1=60 \| RM=0 \| 120m** |
| `linear_ontime` | `0/0/60/0` \| P1=0 | `0/0/60/0` \| P1=0 | **`0/0/60/0` \| P1=0** |
| `near_deadline` | `25/3/30/2` \| P1=28 \| 180m | `27/3/30/0` \| P1=30 \| 180m | **`27/0/33/0` \| P1=27 \| RM=67 \| 90m** |
| `nonlinear_slow_start_recover` | `0/60/0/0` \| **P1=60** | `0/60/0/0` \| P1=60 | **`0/0/60/0` \| P1=0 \| RM=240** |
| `mid_stall` | `53/7/0/0` \| P1=60 \| 120m | `53/7/0/0` \| P1=60 \| 150m | **`53/7/0/0` \| P1=60 \| RM=0 \| 150m** |
| `early_completion` | `0/0/60/0` \| P1=0 | `0/0/60/0` \| P1=0 | **`0/0/60/0` \| P1=0** |

> **Giải thích 7 FP còn lại trên `mid_stall`:** Trong 60 lượt `mid_stall`, có 7 seed mà batch bị đình trệ 60 phút giữa ca nhưng sau khi hết đình trệ vẫn chạy kịp về đích sát dưới 240 phút. Việc phát P1 khi batch đình trệ hoàn toàn (`rate ~ 2/s` suốt 60 phút) là hành vi bảo vệ P1 an toàn có chủ đích.

---

## 3. F-51 — Chỉ số Thông báo Giả / Operator-Day Đã Chuẩn hóa & 6 Phân loại

Mẫu số được tính từ lịch trực thực tế (`distinct (operator_id, shift_date) = 80` ca trực của 3 nhân sự `op_an`, `op_binh`, `op_chi` trên 60 ngày vận hành — **không** nhân `clean_asset_days × n_operators`):

| Cấu hình | Operator-Days | Tổng Notif | False Notif | False Notifs / Op-Day | `pre_anomaly` | `post_recovery` | `normal_day` | `multi_notif` | `post_escalation` | `post_retry` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **A0** | 80 | 244 | 70 | `0.8750` | 60 | 7 | 3 | 0 | 0 | 0 |
| **A6** | 80 | 268 | 70 | `0.8750` | 60 | 7 | 3 | 0 | 0 | 0 |
| **B2** | 80 | 270 | 70 | `0.8750` | 60 | 7 | 3 | 0 | 0 | 0 |
| **B3** | 80 | 207 | **7** | **`0.0875` (-90%)** | **0** | 7 | **0** | 0 | 0 | 0 |
| **B5** | 80 | 207 | **7** | **`0.0875` (-90%)** | **0** | 7 | **0** | 0 | 0 | 0 |

---

## 4. Đối chiếu Mục tiêu R&D Đề xuất

| Mục tiêu R&D đề xuất | Chỉ tiêu | Thực tế `B5` | Trạng thái |
|---|---:|---:|:---:|
| Không sai lệch giữa benchmark và engine (`B2..B5`) | `0` | **`0`** | **ĐẠT** |
| P1 missed rate (tập quan sát 420 lượt) | $\le 2.0\%$ | **`0.00%`** | **ĐẠT** |
| P1 missed rate (tập Sealed Holdout 300 lượt) | $\le 2.0\%$ | **`0.00%`** | **ĐẠT** |
| Giảm $\ge 50\%$ P1 giả trên `slow_start_recover` | $\ge 50.0\%$ | **`100.0%` (`60 -> 0`)** | **ĐẠT** |
| Không làm giảm recall trên `nonlinear_slow_tail` | $\ge 100.0\%$ (`A6`) | **`100.0%` (`60/60`)** | **ĐẠT** |
| Không suy diễn `PASS` khi thiếu dữ liệu | `UNAVAILABLE` | **Đã kiểm thử (`test_02`, `test_03`)** | **ĐẠT** |
| Không tự kích hoạt ML chỉ vì MAE thấp | Dual OOS gate | **Đã giữ nguyên** | **ĐẠT** |
| Không thay đổi cấu hình ACTIVE mặc định | All `false` + `shadow` | **`B3_shadow == B2`** | **ĐẠT** |
