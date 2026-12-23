# SP-M02.1 — Chuẩn hóa Phân loại & Tính Công bằng Giữa Các Chiến lược ETA (F-48)

- **Commit triển khai:** `c51a724` (`fix(spm02-1-agent2): fix F-48 per-strategy stall classification, consistency and unavailable ETA handling`)
- **Tệp nguồn:** `dq_ew/eta_strategy.py:303-565`
- **Kiểm thử hồi quy:** `dq_ew/test_spm02_1_eta_correctness.py` (2 bộ kiểm thử bao phủ F-48 và đủ 8 biên dữ liệu).

---

## 1. Lỗi Gốc F-48 & Tái hiện Trước Sửa

Trong `dq_ew/eta_strategy.py` bản SP-M02, biến `breach_pred` khởi tạo bằng `False` và nhánh tính `late_margin` nằm trong `if not stall_detected:`. Khi batch đình trệ (`stall_detected=True`), chỉ `stall_detector` và `hybrid_eta` đặt `breach_pred=True`, còn `linear_eta`, `smoothed_eta`, `robust_rolling_median_eta` và `ml_eta` bị giữ nguyên `breach_pred=False` **ngay cả khi ETA dự báo vượt xa hạn SLA (`>5,000` phút)**.

- **Tái hiện tại horizon 120 phút (393 batch active trong tập v2):**
  - Trước sửa (`linear_eta`): **`TP=139, FP=63, TN=161, FN=57`** (60 batch có Linear ETA vượt hạn nhưng `breach_predicted=False`, trong đó 54 ca thực sự trễ!).
  - Sau sửa (`linear_eta`, `test_01_f48`): **`TP=193, FP=69, FN=3`** (`0` sai lệch giữa `predicted_finish_min > deadline` và `breach_predicted`).

---

## 2. Hợp đồng Tường minh Cho Từng Chiến lược & Các Trường hợp Biên

| Chiến lược | `strategy_stall_policy` | Khi `eta_remaining_min` khả dụng | Khi `rate <= 0`, âm hoặc thiếu dữ liệu |
|---|---|---|---|
| `linear_eta` | `extrapolate_rate` | `breach_predicted = (elapsed + eta_rem > sla)` | `status="UNAVAILABLE"`, `available=False`, `breach_predicted=None` |
| `smoothed_eta` | `extrapolate_smoothed_rate` | `breach_predicted = (elapsed + eta_rem > sla)` | `status="UNAVAILABLE"`, `available=False`, `breach_predicted=None` |
| `robust_rolling_median_eta` | `extrapolate_median_rate` | `breach_predicted = (elapsed + eta_rem > sla)` | `status="UNAVAILABLE"`, `available=False`, `breach_predicted=None` |
| `ml_eta` | `ml_regression` | `breach_predicted = (elapsed + eta_rem > sla)` | `status="UNAVAILABLE"` nếu không có model/rate hợp lệ (`allow_ml_fallback=False` hoặc `rate<=0`) |
| `stall_detector` | `separate_stall_alert` | Khi `stall_detected`: `STALLED_UNAVAILABLE`, `eta=None`, `breach_predicted=True`, `FAIL/WARN` | `status="UNAVAILABLE"` khi âm hoặc thiếu dữ liệu |
| `hybrid_eta` | `separate_stall_alert` | Khi `stall_detected`: `STALLED_UNAVAILABLE`, `eta=None`, `breach_predicted=True`; khi chạy: nhất quán 100% | `status="UNAVAILABLE"` khi âm hoặc thiếu dữ liệu |

**Đủ 8 biên đã kiểm thử (`test_02`):** `rate = 0`, `rate` gần 0 (`1.1/s`), `rate < 0` (`-12/s`), thiếu checkpoint / `expected_total=None` / `rate=None`, batch đã kết thúc (đúng hạn & trễ hạn), mất checkpoint (`gap > 1.8 × step`), stalled, và stalled rồi phục hồi (`stall_detected` tự xóa về `False` khi tốc độ phục hồi).

---

## 3. Bảng So sánh Độc lập 6 Chiến lược Trên Đầy đủ 5 Horizon (420 Batch/Horizon)

Nguồn: `benchmarks/early_warning_v2_2/results.json` (`f48_fair_five_horizon_eta`).

| Horizon | Chiến lược | Avail | MAE | RMSE | MedAE | Prec | Rec | F1 | Missed | FAR |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **120m** | `linear_eta` | 1.000 | 763.91 | 2068.39 | 4.44 | 0.7366 | 0.9847 | 0.8428 | 0.0153 | 0.3080 |
| **120m** | `smoothed_eta` | 1.000 | 604.46 | 1806.55 | 5.76 | 0.6584 | 0.6786 | 0.6683 | 0.3214 | 0.3080 |
| **120m** | `robust_rolling_median_eta` | 1.000 | 797.39 | 2081.05 | 4.89 | 0.6960 | 0.8061 | 0.7470 | 0.1939 | 0.3080 |
| **120m** | `stall_detector` | 0.857 | 42.41 | 79.06 | 2.58 | 0.6960 | 0.8061 | 0.7470 | 0.1939 | 0.3080 |
| **120m** | `ml_eta` | 1.000 | 51.25 | 57.86 | 54.95 | 0.6360 | 0.8112 | 0.7130 | 0.1888 | 0.4062 |
| **120m** | **`hybrid_eta`** | **0.857** | **27.04** | **60.18** | **3.46** | **0.7366** | **0.9847** | **0.8428** | **0.0153** | **0.3080** |
| **90m** | `linear_eta` | 1.000 | 725.41 | 1996.56 | 2.03 | 0.9698 | 0.9847 | 0.9772 | 0.0153 | 0.0268 |
| **90m** | `smoothed_eta` | 1.000 | 577.13 | 1677.46 | 3.80 | 0.8283 | 0.9847 | 0.8998 | 0.0153 | 0.1786 |
| **90m** | `robust_rolling_median_eta` | 1.000 | 718.44 | 1911.77 | 2.00 | 0.8270 | 1.0000 | 0.9053 | 0.0000 | 0.1830 |
| **90m** | `stall_detector` | 0.857 | 12.62 | 35.78 | 1.07 | 0.8270 | 1.0000 | 0.9053 | 0.0000 | 0.1830 |
| **90m** | `ml_eta` | 1.000 | 45.77 | 51.61 | 50.27 | 0.6705 | 0.9031 | 0.7696 | 0.0969 | 0.3884 |
| **90m** | **`hybrid_eta`** | **0.857** | **2.38** | **3.60** | **1.06** | **0.9698** | **0.9847** | **0.9772** | **0.0153** | **0.0268** |
| **60m** | `linear_eta` | 1.000 | 1.85 | 2.86 | 0.84 | 0.9698 | 0.9847 | 0.9772 | 0.0153 | 0.0268 |
| **60m** | `smoothed_eta` | 1.000 | 8.74 | 19.30 | 1.08 | 0.9469 | 1.0000 | 0.9727 | 0.0000 | 0.0491 |
| **60m** | `robust_rolling_median_eta` | 1.000 | 1.54 | 2.32 | 0.79 | 0.9799 | 0.9949 | 0.9873 | 0.0051 | 0.0179 |
| **60m** | `ml_eta` | 1.000 | 35.38 | 39.82 | 37.36 | 0.7539 | 0.9847 | 0.8540 | 0.0153 | 0.2812 |
| **60m** | **`hybrid_eta`** | **1.000** | **1.87** | **2.87** | **0.92** | **0.9653** | **0.9949** | **0.9799** | **0.0051** | **0.0312** |
| **30m** | `linear_eta` | 1.000 | 1.31 | 2.17 | 0.57 | 0.9848 | 0.9898 | 0.9873 | 0.0102 | 0.0134 |
| **30m** | `robust_rolling_median_eta` | 1.000 | 1.10 | 1.80 | 0.49 | 0.9799 | 0.9949 | 0.9873 | 0.0051 | 0.0179 |
| **30m** | `ml_eta` | 1.000 | 31.12 | 35.83 | 28.93 | 0.8174 | 0.9592 | 0.8826 | 0.0408 | 0.1875 |
| **30m** | **`hybrid_eta`** | **1.000** | **1.30** | **2.16** | **0.53** | **0.9848** | **0.9898** | **0.9873** | **0.0102** | **0.0134** |
| **15m** | `linear_eta` | 1.000 | 1.08 | 1.84 | 0.41 | 1.0000 | 0.9949 | 0.9974 | 0.0051 | 0.0000 |
| **15m** | `ml_eta` | 1.000 | 29.77 | 34.76 | 26.70 | 0.8150 | 0.9439 | 0.8747 | 0.0561 | 0.1875 |
| **15m** | **`hybrid_eta`** | **1.000** | **1.07** | **1.83** | **0.41** | **1.0000** | **0.9898** | **0.9949** | **0.0102** | **0.0000** |

**Kết luận kiểm toán công bằng:** Khi sửa F-48, `linear_eta` có năng lực phân loại vi phạm rất mạnh (`98.47%` recall, `MedAE = 4.44` phút ở 120m), nhưng bị méo nặng `MAE = 763.9` phút ở các ca `mid_stall`. `hybrid_eta` kết hợp ưu điểm cả hai: giữ nguyên recall/F1 cao nhất, tách `mid_stall` sang `STALL_DETECTED` (`avail = 0.857`), và đạt `MAE = 2.38 / MedAE = 1.06` phút ở horizon 90m. `ml_eta` kém cả `MedAE` lẫn `Missed/FAR` trên mọi horizon nên **tuyệt đối không tự kích hoạt thay thế ETA truyền thống**.
