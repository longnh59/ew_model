# SP-M01 — Kết quả Benchmark Độc lập & Trả lời 10 Câu hỏi Trọng tâm

- **Nguồn dữ liệu đo đạc duy nhất:** `benchmarks/early_warning/results.json` (chạy trực tiếp bằng `python -W default benchmarks/early_warning/runner.py` trên **37 kịch bản × 3 seed `(7, 19, 42)`** = 111 lượt đánh giá, không chỉnh sửa thuật toán trong `dq_ew/`).

---

## 1. Kết quả Detection Metrics (tổng hợp 3 seed, tách biệt khỏi Forecasting)

### 1.1. Tổng thể `dq_ew` trên toàn bộ 37 kịch bản (15 nhóm nghiệp vụ)

| Chỉ số Detection | Giá trị trung bình (3 seed) | Độ lệch chuẩn (`std`) | Ghi chú |
|---|---:|---:|---|
| `TP / FP / TN / FN` (mỗi seed) | `25.0 / 2.0 / 9.0 / 1.0` | `0.0` | Tổng 26 bất thường + 11 đối chứng sạch |
| `Precision` | **0.9259** (92.59%) | `0.0000` | 2 FP cố định (`S18` HOLT_WINTERS khuyết ngày, `S24` STATE_DIFF thêm cột) |
| `Recall` | **0.9615** (96.15%) | `0.0000` | 1 FN cố định (`S36` P1 giảm 65% bản ghi ngày lễ bị `SKIP`) |
| `F1-score` | **0.9434** | `0.0000` | — |
| `False Positive Rate (FPR)` | **0.1818** (18.18%) | `0.0000` | `2 / 11` kịch bản đối chứng/biên |
| `False Negative Rate (FNR)` | **0.0385** (3.85%) | `0.0000` | `1 / 26` kịch bản bất thường |
| `P1 Missed` / `P1 Missed Rate` | **1.0 / 15** (**6.67%**) | `0.0000` | Bỏ sót `S36` (sự cố P1 xảy ra ngày lễ `2026-09-01`) |
| `Predictive detected (lead_time > 0)` | **7 / 25** (**28.0%**) | `0.00` | `S04`, `S25`, `S27`, `S28`, `S30`, `S31`, `S37` |
| `Reactive detected (lead_time ≤ 0)` | **18 / 25** (**72.0%**) | `0.00` | Chỉ phát hiện sau khi sự cố/kỳ dữ liệu đã xảy ra |
| `Avg warning lead time` (trên 25 TP) | **4,790.60 phút** (~3.33 ngày) | `123.87` | Trung bình kéo cao do `DAYS_LEFT`/`CUSUM` tính theo ngày; với 18 kịch bản phản ứng = **0.0 phút** |
| `Avg predictive lead time` (trên 7 kịch bản sớm) | **17,109.29 phút** (~11.88 ngày) | `442.41` | Cụ thể: `ETA` tuyến tính `+150 phút`, `MLEta` phi tuyến `+85 phút`, `DAYS_LEFT` `+12..14 ngày`, `CUSUM` `+13..18 ngày` |
| `Avg detection delay` (từ `anomaly_start`) | **3,793.20 phút** | `135.76` | Phản ánh độ trễ tích lũy nhiều ngày của drift chậm (`CUSUM`, `DAYS_LEFT`, `S37`) |
| `Alert volume` (trung bình/seed) | **136.67** kết quả cảnh báo | — | Gồm các cảnh báo lặp theo ngày trên chuỗi drift kéo dài (`S04`, `S25`, `S30`, `S31`) |
| `Duplicate alert rate` (lineage cascade `S32`) | **0.0000** (0.0%) | `0.0000` | 3 bảng `raw→stg→mart` lỗi liên tiếp chỉ phát **1 root notification** |

### 1.2. So sánh với 3 Baseline đơn giản (trên 29 kịch bản đơn biến dùng chung)

| Mô hình / Baseline | Precision | Recall | F1-score | FPR | P1 Missed | Predictive (`lead > 0`) |
|---|---:|---:|---:|---:|---:|---:|
| `FixedThresholdBaseline` | 0.9373 | 0.6818 | 0.7889 | 0.1429 | 4.33 / 13 (33.33%) | 0 |
| `MovingAverageBaseline` | 0.9268 | 0.5758 | 0.7100 | 0.1429 | 4.00 / 13 (30.77%) | 0 |
| `SeasonalNaiveBaseline` | 0.8928 | 0.7576 | 0.8195 | 0.2857 | 3.00 / 13 (23.08%) | 0 |
| **`dq_ew` Engine (hiện tại)** | **0.9545** | **0.9545** | **0.9545** | **0.1429** | **1.00 / 13 (7.69%)** | **6** |

> **Nhận xét:** Trên cùng 29 kịch bản đơn biến, `dq_ew` vượt trội cả 3 baseline về `F1` (`0.9545` vs `0.7100–0.8195`), giảm bỏ sót P1 từ `3–4.33` xuống còn `1` (do điểm mù ngày lễ), và là hệ thống duy nhất có cảnh báo trước vi phạm (`lead_time > 0`).

### 1.3. Độ phủ theo 15 nhóm nghiệp vụ (Seed 7 chuẩn; lặp nhất quán ở Seed 19, 42)

| # | Nhóm nghiệp vụ | Tổng KB | Bất thường / Phát hiện | Recall | Đối chứng / FP | Ghi chú chi tiết |
|---|---|---:|---:|---:|---:|---|
| 1 | Accuracy | 2 | 1 / 1 | 100.0% | 1 / 0 | `MAD` bắt lỗi đơn vị ×1000 (`z=35,729.8`) |
| 2 | Completeness | 3 | 2 / 2 | 100.0% | 1 / 0 | `MAD` + `CUSUM` (+18 ngày lead time); bỏ qua tốt mẫu số `<1000` (`S05`) |
| 3 | Consistency | 2 | 2 / 2 | 100.0% | 0 / 0 | `RULE` bắt join fan-out; `MultivariateDetector` bắt `D²=24.19` *(nhưng chưa nối vào `replay()`/`_handle()`)* |
| 4 | Data reconciliation | 2 | 1 / 1 | 100.0% | 1 / 0 | `RULE` bắt lệch 3.2% (`S34`), 0 FP trong dung sai (`S35`) |
| 5 | Distribution drift | 2 | 1 / 1 | 100.0% | 1 / 0 | `PSI=0.5074` bắt dịch chuyển lớn (`S21`); lưu ý bỏ qua mã lạ `<1%` (`S22`) |
| 6 | Freshness | 2 | 1 / 1 | 100.0% | 1 / 0 | `RULE` bắt trễ 7.5h (reactive sau 05:00) |
| 7 | Lineage propagation | 2 | 1 / 1 | 100.0% | 1 / 0 | 3 tầng lỗi → 1 root + 2 child + 1 notification (0 bão cảnh báo) |
| 8 | Pipeline performance | 2 | 2 / 2 | 100.0% | 0 / 0 | `CUSUM` báo sớm runtime creep +13 ngày; `RULE` bắt job status=0 |
| 9 | Referential integrity | 2 | 1 / 1 | 100.0% | 1 / 0 | `RULE` bắt orphan 1.5%, 0 FP trên sạch |
| 10 | SLA prediction | 3 | 2 / 2 | 100.0% | 1 / 0 | `ETA` báo trước `+150 phút` (`S27`); `MLEtaPredictor` cứu batch phi tuyến `+85 phút` (`S28`) |
| 11 | Schema drift | 2 | 1 / 1 | 100.0% | **1 / 1 (FP)** | Bắt phá vỡ (`S23`) nhưng **FP P1 trên thêm cột lành tính (`S24`)** |
| 12 | Storage capacity | 2 | 2 / 2 | 100.0% | 0 / 0 | `DAYS_LEFT` báo trước `+14 ngày` (tuyến tính) và `+12 ngày` (hàm mũ, trễ 2 ngày) |
| 13 | Uniqueness | 2 | 1 / 1 | 100.0% | 1 / 0 | `RULE` bắt 47 bản ghi trùng (`S10`), 0 FP |
| 14 | Validity | 2 | 2 / 2 | 100.0% | 0 / 0 | `RULE` bắt lỗi CCCD & Unicode |
| 15 | Volume | 7 | **6 / 5** | **83.33%** | **1 / 1 (FP)** | **Bỏ sót P1 ngày lễ (`S36`)**; **3 FP ở `HOLT_WINTERS` khuyết 1 ngày (`S18`)**; 3 pre-anomaly FP ở `STL` (`S20`) |

---

## 2. Kết quả Forecasting Metrics (Walk-Forward Out-of-Sample, tách biệt khỏi Detection)

### 2.1. Dự báo 1 bước chuỗi thời gian có xu hướng + mùa vụ tuần (`n = 186`, 3 seed)

| Phương pháp dự báo | `n` (OOS) | Forecast `MAE` | Forecast `RMSE` | So với `SeasonalNaive` |
|---|---:|---:|---:|---|
| `MovingAverageBaseline` (14 ngày) | 186 | 3,837.39 | 4,158.25 | Tệ hơn `+250.2%` |
| `EW_MAD_DOW` (trung vị 12 tuần cùng thứ) | 186 | 3,472.29 | 3,753.27 | Tệ hơn `+216.9%` (mù xu hướng) |
| `SeasonalNaiveBaseline` (`y(t-7)`) | 186 | 1,095.82 | 1,379.05 | Mốc so sánh (`0%`) |
| `EW_HOLT_WINTERS` | 186 | **892.00** | **1,102.63** | **Tốt hơn `-18.6%` MAE** |
| **`EW_STL`** | 186 | **810.58** | **1,024.77** | **Tốt hơn `-26.0%` MAE** |

### 2.2. Dự báo số phút còn lại của batch (`Linear ETA` vs `MLEtaPredictor`, Temporal Split)

| Chế độ batch | `n` (OOS) | Linear ETA OOS `MAE` / `RMSE` | `MLEtaPredictor` OOS `MAE` / `RMSE` | Mức cải thiện MAE | ML In-sample MAE |
|---|---:|---:|---:|---:|---:|
| `linear_batches` | 169 | `16.47` / `18.89` phút | **`8.80` / `10.48` phút** | **-46.6%** | `6.65` phút |
| `nonlinear_tail_batches` | 259 | `53.16` / `64.10` phút | **`13.99` / `17.54` phút** | **-73.7%** | `11.10` phút |

### 2.3. Kiểm toán Walk-Forward của `AlertClassifier` (ML #1)

| Chế độ kiểm toán | Prior OOS Brier | ML OOS Brier (đặc trưng chuẩn) | ML OOS Brier (skew `fp_rate=0.1` như `engine.py:874`) | Kích hoạt sai trên nhiễu |
|---|---:|---:|---:|---|
| Nhiễu thuần mẫu nhỏ (`n_train=14, n_test=40`) | `0.2867` | **`0.3175` (tệ hơn prior!)** | — | **2 / 3 seed kích hoạt sai!** |
| Có tín hiệu rõ (`n_train=45, n_test=40`) | `0.2524` | **`0.0167`** | **`0.0478` (tệ gấp 2.86×)** | `0 / 3` |

---

## 3. Trả lời trực tiếp 10 câu hỏi trọng tâm

1. **Hiện tại engine phát hiện được những gì?**
   Phát hiện tốt các vi phạm **phản ứng** trên 15 nhóm DQ: quy tắc cứng (`RULE`: freshness, duplicate, orphan FK, join fan-out, CCCD/Unicode, đối soát nguồn-đích, job failure), bất thường điểm đơn theo mùa vụ (`MAD`: volume toàn bảng & theo phân đoạn tỉnh, NULL spike, đơn vị số học), dịch chuyển phân phối danh mục lớn (`PSI`), thay đổi cấu trúc bảng/quyền (`STATE_DIFF`), gộp sự cố theo lineage (`raw→stg→mart`), trôi dạt chậm (`CUSUM`), và 2 kịch bản dự báo tài nguyên/tiến độ (`ETA`, `DAYS_LEFT`).
2. **Engine thực sự dự báo trước được những gì?**
   **Chỉ có 2 cơ chế dự báo sớm thực thụ (Nhóm E) + 1 đếm ngược tất định (`OP-05`) + 1 chỉ báo drift dẫn dắt (`CUSUM`):**
   - `ETA` + `MLEtaPredictor`: dự báo batch sẽ trễ hạn `05:00` từ giữa quá trình nạp (`02:30`, sớm `+85..+150 phút`).
   - `DAYS_LEFT`: dự báo đĩa sắp đầy trước `12–14 ngày`.
   - `OP-05`: đếm ngược ngày hết hạn chứng chỉ kết nối (`<14` / `<3` ngày).
   - `CUSUM`: cảnh báo sớm xu hướng trôi chậm (`null_rate`, `job_runtime`) trước khi vượt ngưỡng SLA cứng từ `13–18 ngày`.
3. **Có bao nhiêu loại cảnh báo chỉ phát hiện sau khi sự cố đã xảy ra?**
   Trong 9 phương pháp: **6/9 phương pháp** (`MAD`, `HOLT_WINTERS`, `STL`, `PSI`, `RULE` trừ `OP-05`, `STATE_DIFF`) là phát hiện **sau khi sự cố/kỳ dữ liệu đã xảy ra**. Trong benchmark: **18 / 25 kịch bản được phát hiện (72.0%) là phản ứng (`lead_time ≤ 0`)**.
4. **Phương pháp nào hiệu quả nhất theo từng nhóm?**
   - *Vi phạm hợp đồng / toàn vẹn / đối soát / trùng khóa / hợp lệ:* **`RULE`** (Recall 100%, FPR 0%, không cold-start).
   - *Bất thường điểm đơn trên chuỗi ổn định theo mùa tuần:* **`MAD`** (bền vững, tự bỏ mẫu số `<1000`, hỗ trợ phân đoạn).
   - *Chuỗi có xu hướng + mùa vụ đều đặn (dự báo 1 bước):* **`STL`** (`MAE = 810.58`) và **`HOLT_WINTERS`** (`MAE = 892.00`) vượt xa `MAD` (`3,472.29`) — **nhưng bắt buộc phải sửa lỗi lệch pha khi khuyết ngày và ước lượng `σ` in-sample trước khi dùng rộng rãi**.
   - *Drift chậm kéo dài:* **`CUSUM`** (báo sớm 13–18 ngày).
   - *Dự báo trễ SLA batch:* **`MLEtaPredictor`** (vượt xa Linear ETA `-46.6%` đến `-73.7%` MAE).
   - *Dung lượng lưu trữ:* **`DAYS_LEFT`**.
   - *Cold-start phân đoạn mới:* **`CrossSeriesForecaster`**.
5. **ML có cải thiện so với baseline không?**
   **Có cải thiện rõ rệt ở 3 thành phần, nhưng đang có lỗi kỹ thuật nghiêm trọng ở `AlertClassifier` và `MultivariateDetector`:**
   - **`MLEtaPredictor`**: Cải thiện **rất mạnh** (giảm OOS MAE từ `53.16 → 13.99 phút` trên batch phi tuyến và cứu P1 `S28`).
   - **`CrossSeriesForecaster`**: Cải thiện rõ trên cold-start 3 điểm (`S19`), nơi mọi baseline và MAD chuẩn đều `SKIP`/bỏ sót.
   - **`MultivariateDetector`**: Bắt được phá vỡ tương quan `S09` nơi mọi baseline đơn biến bỏ sót — **nhưng hiện chưa được nối vào `replay()`/`_handle()`**.
   - **`AlertClassifier`**: **CHƯA an toàn để bật trên mẫu nhỏ** — cổng Brier in-sample kích hoạt sai ở `2/3 seed` trên nhiễu thuần (OOS Brier tệ hơn prior `0.3175 > 0.2867`) và `engine.py:874` gán cứng `fp_rate=0.1` làm mất gần 3× độ chính xác.
6. **Có bao nhiêu P1 bị bỏ sót?**
   **`1 / 15` kịch bản P1 (`6.67%`) bị bỏ sót nhất quán trên cả 3 seed** — chính là kịch bản `S36` (giảm 65% số bản ghi xảy ra đúng ngày lễ `2026-09-01` bị `engine.py:580-581` trả `SKIP`). *(Lưu ý: `S09` ở mức P2 cũng bị bỏ sót ở cấp `Engine.replay()` do `MultivariateDetector` chưa nối vào vòng đời sự cố.)*
7. **Có bao nhiêu cảnh báo giả?**
   **`2 / 11` kịch bản đối chứng bình thường bị báo động giả (`FPR = 18.18%`) trên cả 3 seed:**
   - `S18` (`HOLT_WINTERS`): **3 FP liên tiếp** khi chuỗi sạch bị khuyết 1 ngày nghỉ do lệch pha `t % 7`.
   - `S24` (`STATE_DIFF`): **1 FP mức P1** khi thêm 1 cột nullable tương thích ngược.
   - Ngoài ra trên kịch bản bất thường `S20` (`STL`), ghi nhận **3 pre-anomaly FP** trên dữ liệu sạch trước ngày sự cố do `σ` in-sample quá hẹp.
8. **Cảnh báo trước trung bình bao lâu?**
   - Tính riêng trên **7 kịch bản cảnh báo sớm (`lead_time > 0`)**: trung bình **`17,109.29 phút` (~11.88 ngày)**, nhưng phân hóa rất mạnh theo nhóm:
     - **SLA batch trong đêm (`ETA` / `MLEtaPredictor`):** **`+85` đến `+150 phút`** (1.4–2.5 giờ) trước hạn `05:00`.
     - **Dung lượng đĩa (`DAYS_LEFT`):** **`+12` đến `+14 ngày`** trước khi đầy 2 TB.
     - **Trôi dạt chậm (`CUSUM`):** **`+13` đến `+18 ngày`** trước khi vượt ngưỡng SLA cứng.
   - Trên **18 kịch bản phản ứng còn lại**: **`0.0 phút`** (báo tại hoặc sau thời điểm vi phạm).
9. **Những năng lực nào còn thiếu?**
   (1) Bảo vệ ngày lễ có ngưỡng an toàn thay vì `SKIP` mù; (2) Căn mùa vụ theo lịch ngày cho HW/STL; (3) Phân biệt breaking vs non-breaking schema change; (4) Kiểm định OOS/CV cho toàn bộ cổng kích hoạt ML + sửa train-serve skew `AlertClassifier`; (5) Nối `MultivariateDetector` vào `replay()` và mở sự cố; (6) Dự báo đa bước cho các chỉ số DQ (`null_rate`, `job_runtime`, `recon_diff`) và lan truyền rủi ro ETA theo lineage `raw → stg → mart`; (7) Mô hình tăng trưởng phi tuyến cho `DAYS_LEFT` + ngưỡng tĩnh khi đầy `>95%`; (8) Làm mượt Laplace/ε cho nhóm hiếm mới trong `PSI`; (9) Đa mùa vụ (tuần + tháng/cuối quý).
10. **Nên ưu tiên cải tiến thuật toán nào?**
    Chi tiết lộ trình ưu tiên P0/P1/P2 nằm tại [docs/SPM01_MODEL_IMPROVEMENT_ROADMAP.md](SPM01_MODEL_IMPROVEMENT_ROADMAP.md) — trong đó 5 ưu tiên P0 hàng đầu cho SP-M02 là: (1) Đóng điểm mù ngày lễ P1 (`GAP-01`), (2) Sửa lệch pha lịch ngày HW/STL & `σ` OOS (`GAP-02`/`GAP-06`), (3) Tách breaking vs additive schema diff (`GAP-03`), (4) Sửa rò rỉ kiểm định in-sample + train-serve skew ở `AlertClassifier` & `MLEtaPredictor` (`GAP-04`/`GAP-07`), và (5) Nối `MultivariateDetector` vào pipeline sự cố (`GAP-05`).
