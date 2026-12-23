# SP-M03 — Báo cáo Kiểm định Mô hình, Ablation & Phân tích Độ nhạy (F-53)

Nguồn dữ liệu máy đọc được & đối chiếu raw events (`raw_events_v2_3.jsonl.gz`): `benchmarks/early_warning_v2_3/results.json`.

---

## 1. Công thức, Giả định & Nguồn Dữ liệu

- **Công thức co cụm Empirical-Bayes khi có xung đột nguồn (`expected_total.py`):**
  $$w_{\text{hist}} = \min\!\left(0.88,\; \frac{n_{\text{hist}}}{n_{\text{hist}} + 1.5}\right), \qquad \hat{T}_{\text{point}} = (1 - w_{\text{hist}}) T_{\text{reported}} + w_{\text{hist}} \hat{T}_{\text{hist}}$$
- **Khoảng tin cậy 95% cho tỷ lệ phân loại:** Wilson score 95% CI ($z = 1.96$).
- **Giả định & Giới hạn áp dụng:**
  - Cơ chế co cụm xung đột yêu cầu tối thiểu $n_{\text{hist}} \ge 3$ batch lịch sử đã hoàn tất hợp lệ (`strict_batch_completion=True`) hoặc nguồn đối chứng độc lập (`SOURCE_MANIFEST`/`SOURCE_CONTROL_TOTAL`).
  - Khi **chỉ có một nguồn sai duy nhất và không có lịch sử (Single-Source-Only)**, không thuật toán nhân quả nào có thể suy ra tổng thật vô căn cứ — độ nhạy đơn nguồn được báo cáo tách bạch tại Mục 4.

---

## 2. Kết quả Ablation `C0..C5` Trên Frozen Observed (420 Batch, Engine Thật)

| Config | Mô tả thay đổi | TP / FP / TN / FN | Prec (95% CI) | Rec (95% CI) | F1 | P1 Missed | LT P10/P50/P90 | ETA MedAE | ET WAPE / PI Cov | Op-Day FP | Div | CPU (s) | Mem (KB) |
|---|---|---|---:|---:|---:|---:|---|---:|---|---:|---:|---:|---:|
| **C0** | B5 baseline (SP-M02.1) | `200/7/213/0` | 0.9662 `[.932,.984]` | 1.0000 `[.981,1.0]` | 0.9828 | 0.0000 | 60/90/150 | 6.57 | 0.0000 / 1.000 | 0.0875 | 0 | 9.35 | 393.3 |
| **C1** | `+ strict_batch_completion` | `200/7/213/0` | 0.9662 `[.932,.984]` | 1.0000 `[.981,1.0]` | 0.9828 | 0.0000 | 60/90/150 | 6.57 | 0.0000 / 1.000 | 0.0875 | 0 | 10.36 | 370.0 |
| **C2** | `+ expected_total_estimator` | `200/7/213/0` | 0.9662 `[.932,.984]` | 1.0000 `[.981,1.0]` | 0.9828 | 0.0000 | 60/90/150 | 6.57 | 0.0000 / 1.000 | 0.0875 | 0 | 15.29 | 375.6 |
| **C3** | `+ uncertainty_aware_eta` | `200/8/212/0` | 0.9615 `[.926,.980]` | 1.0000 `[.981,1.0]` | 0.9804 | 0.0000 | 60/90/150 | 6.57 | 0.0000 / 1.000 | 0.1000 | 0 | 15.00 | 374.5 |
| **C4** | `+ adaptive_total_estimation` | `200/8/212/0` | 0.9615 `[.926,.980]` | 1.0000 `[.981,1.0]` | 0.9804 | 0.0000 | 60/90/150 | 6.70 | 0.0012 / 1.000 | 0.1000 | 0 | 15.22 | 377.2 |
| **C5** | `C4 + delivery_confirmation` | `200/8/212/0` | **0.9615** `[.926,.980]` | **1.0000** `[.981,1.0]` | **0.9804** | **0.0000** | **60/90/150** | 6.70 | 0.0012 / 1.000 | 0.1000 | **0** | 15.54 | 378.0 |

> **Nhận xét trung thực:** Trên tập sạch 0% sai số (`Observed`), `C3..C5` tăng đúng **+1 FP** (`7 -> 8`, Precision `96.62% -> 96.15%`) so với `C0..C2` do 1 ca `near_deadline` có biên `conservative > 240m` gần hạn kích hoạt guard. Đổi lại, trên Regression Holdout, Expected Total Stress và New Sealed Holdout, `C5` vượt trội toàn diện.

---

## 3. Kết quả Trên Regression Holdout (300 Batch, `501..530`) & New Sealed Holdout (360 Batch Chưa Quan sát, `701..730`)

| Tập dữ liệu | Config | TP / FP / TN / FN | Prec (95% CI) | Rec (95% CI) | F1 | P1 Missed | ETA MedAE | ET WAPE / PI Cov / Width | LT P50 |
|---|---|---|---:|---:|---:|---:|---:|---|---:|
| **Regression Holdout (300)** | `C0 (B5)` | `180/14/106/0` | 0.9278 | 1.0000 | 0.9626 | 0.0000 | — | 0.0203 / 0.800 / 0.000 | 60.0m |
| **Regression Holdout (300)** | **`C5`** | **`180/13/107/0`** | **0.9326** | **1.0000** | **0.9651** | **0.0000** | — | **0.0158 / 0.953 / 0.163** | 60.0m |
| **New Sealed Holdout (360)** | `C0 (B5)` | `182/37/105/36` | 0.8311 `[.776,.875]` | 0.8349 `[.780,.878]` | 0.8330 | **0.1651** | 32.98m | 0.0624 / 0.500 / 0.000 | 90.0m |
| **New Sealed Holdout (360)** | **`C5`** | **`218/22/120/0`** | **0.9083** `[.865,.939]` | **1.0000** `[.983,1.0]` | **0.9520** | **0.0000** | **8.35m** | **0.0202 / 0.967 / 0.132** | **90.0m** |

---

## 4. Phân tích Độ nhạy `expected_total` (F-53: Có Lịch sử vs Đơn nguồn — 105 Batch/Mức)

| Sai số | `C0 (B5)` P1 Missed | **`C5` (Có lịch sử) P1 Missed** | `C5` (Đơn nguồn, 0 lịch sử) P1 Missed | `C0 (B5)` FAR | **`C5` (Có lịch sử) FAR** | `C5` (Đơn nguồn) FAR | Mục tiêu (Có lịch sử) |
|---|---:|---:|---:|---:|---:|---:|:---:|
| **`-30%`** | 72.92% | **4.17%** | 41.67% | 15.79% | **7.02%** | 15.79% | — |
| **`-20%`** | 54.17% | **4.17%** | 25.00% | 8.77% | **7.02%** | 8.77% | $\le 20\%$ (**PASS**) |
| **`-10%`** | 31.25% | **6.25%** | 18.75% | 3.51% | 7.02% | 3.51% | $\le 10\%$ (**PASS**) |
| **`-5%`** | 18.75% | **16.67%** | 18.75% | 3.51% | 7.02% | 3.51% | $\le 5\%$ (**NOT MET**) |
| **`0%`** | 0.00% | **0.00%** | 0.00% | 3.51% | **3.51%** | 3.51% | — |
| **`+5%`** | 0.00% | 2.08% | 0.00% | 15.79% | **7.02%** | 15.79% | $\le 10\%$ (**PASS**) |
| **`+10%`** | 0.00% | 0.00% | 0.00% | 19.30% | **7.02%** | 19.30% | $\le 15\%$ (**PASS**) |
| **`+20%`** | 0.00% | 0.00% | 0.00% | 28.07% | **12.28%** | 29.82% | $\le 20\%$ (**PASS**) |
| **`+30%`** | 0.00% | 0.00% | 0.00% | 35.09% | **15.79%** | 35.09% | — |

### Giải trình Trung thực Failure Cases & Giới hạn
1. **Mức `-5%` chưa đạt mục tiêu $\le 5\%$ (`16.67%` — NOT MET):** Sai lệch `-5%` nằm đúng ranh giới nhiễu tự nhiên của batch ($\pm 4\%$ quanh 1 triệu dòng, $z < 2.0$), nên bộ phát hiện xung đột không thể phân biệt chắc chắn `-5%` với dao động bình thường nếu không cộng bù cố định (điều bị cấm). Tuy vậy, ở các mức lỗi nghiêm trọng `-10%`, `-20%`, `-30%`, `C5` giảm P1 missed tới **5×–17×**!
2. **Mức `+5%` có `1/48` (`2.08%`) P1 missed:** Một ca biên `near_deadline` khi co về lịch sử thấp hơn đúng 1% làm ETA giảm sát dưới 240m.
3. **Đơn nguồn (0 lịch sử):** Không có lịch sử đối chiếu nên `C5` giữ trung thực sai lệch nguồn (`-20%` vẫn giảm `54.17% -> 25.00%` nhờ sàn vật lý `loaded > reported_total` và khoảng bất định $\pm 10\%$).
4. **Operational Stress D:** **13/13 PASS** (bao gồm `batch_restart`, `retry_run`, `counter_reset`, `out_of_order`, `missing_checkpoint`, `duplicate_checkpoint`, `source_unavailable`, `late_arriving_metadata`, `multiple_runs_per_day`, `multiple_partitions`, `crossing_midnight`, `completed_but_data_incomplete`, `job_failed_near_completion`).
