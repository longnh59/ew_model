# SP-M01.1 — Báo cáo So sánh Trung thực Benchmark v1 vs Benchmark v2

> **Nguyên tắc trung thực:** Không điều chỉnh thuật toán, không chọn lại seed để làm đẹp chỉ số. Khi Benchmark v2 loại bỏ rò rỉ F-32, bổ sung đánh giá cấp sự kiện (5 cấp), mở rộng lên 30 seed và thêm 11 kịch bản stress thực tế, nhiều chỉ số của `ew_engine` **giảm mạnh so với v1** — toàn bộ chênh lệch được giữ nguyên và giải thích rõ nguyên nhân kỹ thuật dưới đây.

---

## 1. Bảng so sánh tổng thể `dq_ew` Engine: Benchmark v1 vs Benchmark v2

| Chỉ số | Benchmark v1 (`SP-M01`, 37 KB × 3 seed) | Benchmark v2 (`SP-M01.1`, 48 template × 30 seed = 1,440 lượt) | Chênh lệch (v2 − v1) | Nguyên nhân trực tiếp của sự thay đổi |
|---|---:|---:|---:|---|
| **L1 Scenario Precision** | `0.9259` | **`0.8211`** | `-0.1048` | Thêm các kịch bản sạch khó trong vận hành thật: `V2-S39` đầu chậm phục hồi (`30/30` FP), `V2-S42` mùa vụ tháng/EOM/EOQ (`30/30` FP), `V2-S47` dịch chuyển mức kinh doanh +25% (`30/30` FP), `V2-S41` 120 ngày sạch (`21/30` lượt có ít nhất 1 `WARN`). |
| **L1 Scenario Recall** | `0.9615` | **`0.9484`** *(CI95: `0.8102..0.9874`, N=31)* | `-0.0131` | Loại bỏ rò rỉ deadline F-32 ở `S28`: `V2-S28` (batch đuôi chậm thật trên SLA cố định 240 phút) bị bỏ sót **`16/30` seed**, cộng thêm `1/14` ca sát hạn `V2-S38` và `30/30` ca ngày lễ `V2-S36`. |
| **L1 Scenario F1-score** | `0.9434` | **`0.8802`** | `-0.0632` | Hệ quả trực tiếp của việc đo trung thực FPR trên 19 template đối chứng khó và loại bỏ F-32. |
| **L1 Scenario FPR** | `0.1818` | **`0.3547`** *(CI95: `0.1978..0.5975`, N=19)* | `+0.1729` | Phơi bày đúng 5 nguồn FP lớn chưa có cơ chế xử lý: `V2-S18` (HW khuyết ngày, `30/30`), `V2-S24` (schema additive, `30/30`), `V2-S39` (ETA batch hồi tốc, `30/30`), `V2-S42` (EOM/EOQ, `30/30`), `V2-S47` (regime shift, `30/30`). |
| **L1 P1 Missed Rate** | `0.0667` (`1/15`) | **`0.0904`** (`47/520`, CI95: `0.0218..0.3011`) | `+0.0237` | Ngoài `30/30` ca ngày lễ `V2-S36`, khi bỏ rò rỉ F-32 phát hiện thêm **`16/30` ca P1 bị bỏ sót ở `V2-S28`** và `1` ca ở `V2-S38`. |
| **L2 Measurement PR-AUC** | *(Chưa đo ở v1)* | **`0.7782`** (`n = 18,996` phép đo) | Mới | Đánh giá chất lượng xếp hạng điểm bất thường liên tục trên toàn bộ 19,086 phép đo. |
| **L2 Insufficient Data Rate** | *(Chưa đo ở v1)* | **`0.0047`** (`90/19,086` `SKIPPED`) | Mới | Đo trực tiếp tỷ lệ `SKIP` (mẫu số `<1000`, ngày lễ, bảo trì). |
| **L3 Alert-Event Precision** | *(Chưa đo ở v1)* | **`0.7627`** (`4,589 TP / 1,428 FP`) | Mới | Phơi bày rõ **`67` sự kiện `PRE_ANOMALY_FP`** (`V2-S20`: 25, `V2-S25`: 14, `V2-S45`: 9) và **`399` sự kiện FP sau hồi phục** của `CUSUM` (`V2-S45`) + **`580` FP** trên regime shift (`V2-S47`). |
| **L3 Alert-Event Recall / F1** | *(Chưa đo ở v1)* | **`0.6365` / `0.6939`** | Mới | Thấp hơn L1 vì một chuỗi drift/tồn tại nhiều ngày chỉ được cảnh báo sau giai đoạn tích lũy (`FN` ở các ngày đầu của drift/storage). |
| **L3 False Alerts / Day** | *(Chưa đo ở v1)* | **`0.1212`** (`1,428 FP / 11,786` ngày sạch) | Mới | Kéo cao chủ yếu bởi `V2-S47` (`580` FP) và `V2-S45` post-recovery (`399` FP); riêng chuỗi sạch 120 ngày `V2-S41` có `49 / 2,550 = 0.0192` false alerts/ngày. |
| **L4 Alerts / Incident** | *(Chưa đo ở v1)* | **`1.857`** (`2,869` incidents trên `1,110` lượt có đo) | Mới | Phản ánh cơ chế gộp nhiều điểm bất thường cùng kỳ/cùng bảng vào 1 sự cố. |
| **L5 Duplicate Notifications** | `0.0` *(gán mặc định cả khi chưa đo)* | **`0`** (`0.0%` trên `1,110` lượt có đo; **`330` lượt unmeasured ghi `null`**) | Chuẩn hóa F-35 | Chỉ đếm trên các kịch bản thực sự đi qua bảng `notification` của `Engine`. |
| **Lead Time** | **Gộp chung `17,109 phút`** *(sai phương pháp F-36)* | **Tách riêng 4 miền (`P10 / P50 / P90`):**<br>• `sla_batch`: **`30 / 150 / 180 phút`** (`n=83`)<br>• `storage_capacity`: **`15,840 / 18,000 / 21,600 phút`** (~`11 / 12.5 / 15 ngày`, `n=60`)<br>• `gradual_drift`: **`15,696 / 21,600 / 38,880 phút`** (~`10.9 / 15 / 27 ngày`, `n=120`)<br>• `reactive_anomalies`: **`0 / 0 / 0 phút`** (`n=600`) | Sửa F-36 | Không còn con số trung bình lai giữa ngày và phút gây hiểu lầm về hiệu quả vận hành. |

---

## 2. So sánh công bằng EW Engine vs 3 Baseline trên cùng 33 template đơn biến (990 lượt/mô hình, dùng chung `evaluators.py`)

| Mô hình | L1 Prec | L1 Rec | L1 F1 | L1 FPR | L1 P1 Miss | L2 PR-AUC | L3 Event Prec | L3 Event Rec | L3 Event F1 | L3 Pre-Anom FP | L3 False Alerts/Day | L5 Dup Notif |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `FixedThreshold` | 0.7895 | 0.7857 | 0.7876 | 0.3667 | 8.33% | 0.6175 | 0.8288 | 0.2164 | 0.3432 | 0 | 0.0271 | `null` *(unmeasured)* |
| `MovingAverage` | 0.8243 | 0.7000 | 0.7571 | **0.2611** | 10.33% | 0.7130 | **0.8310** | 0.0761 | 0.1395 | 4 | **0.0094** | `null` *(unmeasured)* |
| `SeasonalNaive` | 0.7756 | 0.9000 | 0.8332 | 0.4556 | **0.00%** | 0.7872 | 0.8040 | 0.2784 | 0.4136 | 2 | 0.0376 | `null` *(unmeasured)* |
| **`dq_ew` Engine** | **0.8299** | **0.9524** | **0.8869** | 0.3417 | 10.00% | **0.8397** | 0.7622 | **0.6402** | **0.6959** | 63 | 0.1212 | **`0`** *(trên 930 lượt có đo)* |

### Diễn giải trung thực từng điểm thắng và thua của `dq_ew` Engine:
- **Điểm `dq_ew` thắng rõ rệt:** `L1 F1` (`0.8869` vs `0.7571–0.8332`), `L2 PR-AUC` (`0.8397` vs `0.6175–0.7872`), `L3 Event F1` (`0.6959` vs `0.1395–0.4136`), và tỷ lệ cảnh báo sớm đủ thời gian can thiệp (`100%` ở `storage_capacity`, `99.17%` ở `gradual_drift` so với `0%` của `FixedThreshold`).
- **Điểm `dq_ew` thua baseline (cần ưu tiên xử lý ở SP-M02):**
  1. **`P1 Missed Rate` trên 33 template chung (`10.00%` vs `0.00%` của `SeasonalNaive`):** Toàn bộ 30 ca bỏ sót P1 đều đến từ **duy nhất 1 lỗi thiết kế** — `V2-S36` (ngày lễ `excluded=1` → `SKIP` vô điều kiện).
  2. **`False Alerts/Day` (`0.1212` vs `0.0094–0.0376` của các baseline) & `Pre-Anomaly FP` (`63` vs `0–4`):** Do 3 điểm yếu cụ thể: `CUSUM` không tự hạ/reset sau khi nguồn đã hồi phục (`V2-S45`: 399 FP), `MAD` không thích ứng với dịch chuyển kinh doanh vĩnh viễn +25% (`V2-S47`: 580 FP), và `STL` dùng `σ` in-sample (`V2-S20`: 25 pre-anomaly FP).

---

## 3. So sánh Multi-Horizon Time-Series Forecasting (`h = 1, 3, 7 ngày`, 30 seed)

| Chân trời | `MovingAverage` MAE / RMSE | `EW_MAD_DOW` MAE / RMSE | `SeasonalNaive` MAE / RMSE | `EW_HOLT_WINTERS` MAE / RMSE | **`EW_STL` MAE / RMSE** |
|---|---:|---:|---:|---:|---:|
| **`h = 1 ngày`** (`n=1,410`) | `3,704.3` / `4,048.8` | `3,272.3` / `3,563.2` | `1,257.7` / `1,568.3` | `1,038.8` / `1,289.6` | **`949.0` / `1,178.0`** |
| **`h = 3 ngày`** (`n=1,350`) | `3,805.4` / `4,116.2` | `3,304.7` / `3,596.1` | `1,253.6` / `1,566.4` | `1,179.7` / `1,451.4` | **`988.4` / `1,232.3`** |
| **`h = 7 ngày`** (`n=1,230`) | `4,081.3` / `4,342.2` | `3,417.4` / `3,693.8` | `1,262.9` / `1,577.2` | `1,094.6` / `1,380.2` | **`986.5` / `1,244.2`** |
