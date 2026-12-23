# SP-M02 — Báo cáo Ablation Study (`A0..A6`)

Nguồn dữ liệu máy đọc được:
- `benchmarks/early_warning_v2_1/results.json`
- `benchmarks/early_warning_v2_1/ablation_summary.csv`
- `benchmarks/early_warning_v2_1/raw_events_a6.jsonl.gz`

Toàn bộ kết quả dưới đây là số liệu đo thực tế không chỉnh sửa trên **48 template độc lập × 30 seed = 1,440 kịch bản** cho mỗi cấu hình (`7 × 1,440 = 10,080` lượt chạy Engine).

---

## 1. Bảng So sánh Tổng hợp `A0..A6` (Toàn bộ 30 Seeds = 1,440 Kịch bản/Cấu hình)

| Cấu hình | TP | FP | TN | FN | Scenario Prec | Scenario Rec | Scenario F1 | Scenario FPR | P1 Missed Rate | Event Prec | Event Rec | Event F1 | Pre-Anomaly FP | SKIP | UNK | CPU (s) | Peak Mem (KB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **A0 (Baseline)** | 863 | 188 | 342 | 47 | 0.8211 | 0.9484 | 0.8802 | 0.3547 | 0.0904 | 0.7627 | 0.6365 | 0.6939 | 67 | 90 | 0 | 26.847 | 1814.7 |
| **A1 (+Holiday)** | 893 | 188 | 342 | 17 | 0.8261 | 0.9813 | 0.8970 | 0.3547 | 0.0327 | 0.7677 | 0.6380 | 0.6968 | 67 | 60 | 0 | 27.327 | 1737.6 |
| **A2 (+Hybrid ETA)** | 880 | 196 | 334 | 30 | 0.8178 | 0.9670 | 0.8862 | 0.3698 | 0.0577 | 0.7669 | 0.6631 | 0.7112 | 67 | 90 | 0 | 27.762 | 1732.7 |
| **A3 (+Cal HW/STL)** | 863 | 179 | 351 | 47 | 0.8282 | 0.9484 | 0.8842 | 0.3377 | 0.0904 | 0.7720 | 0.6365 | 0.6977 | 43 | 90 | 0 | 29.829 | 1735.1 |
| **A4 (+CUSUM Rec)** | 863 | 188 | 342 | 47 | 0.8211 | 0.9484 | 0.8802 | 0.3547 | 0.0904 | 0.7995 | 0.6343 | 0.7073 | 47 | 90 | 0 | 27.292 | 1726.5 |
| **A5 (+Schema)** | 863 | 158 | 372 | 47 | 0.8452 | 0.9484 | 0.8938 | 0.2981 | 0.0904 | 0.7665 | 0.6365 | 0.6955 | 67 | 90 | 0 | 26.927 | 1735.2 |
| **A6 (Tất cả A1..A5)** | **910** | **157** | **373** | **0** | **0.8529** | **1.0000** | **0.9206** | **0.2962** | **0.0000** | **0.8219** | **0.6623** | **0.7335** | **23** | **60** | **0** | **31.555** | **1790.9** |

### Biến thiên (Delta) so với Baseline `A0` & Kiểm tra Hồi quy P1

| Cấu hình | $\Delta$ ScPrec | $\Delta$ ScRec | $\Delta$ ScF1 | $\Delta$ FPR | $\Delta$ P1 Missed | $\Delta$ EvPrec | $\Delta$ EvF1 | Hồi quy P1? |
|---|---:|---:|---:|---:|---:|---:|---:|:---:|
| **A1** | +0.0050 | +0.0329 | +0.0168 | 0.0000 | **-0.0577** | +0.0050 | +0.0029 | Không |
| **A2** | -0.0033 | +0.0186 | +0.0060 | +0.0151 | **-0.0327** | +0.0042 | +0.0173 | Không |
| **A3** | +0.0071 | 0.0000 | +0.0040 | -0.0170 | 0.0000 | +0.0093 | +0.0038 | Không |
| **A4** | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | **+0.0368** | +0.0134 | Không |
| **A5** | +0.0241 | 0.0000 | +0.0136 | **-0.0566** | 0.0000 | +0.0038 | +0.0016 | Không |
| **A6** | **+0.0318** | **+0.0516** | **+0.0404** | **-0.0585** | **-0.0904** | **+0.0592** | **+0.0396** | **Không** |

> **Nhận xét quan trọng về trade-off của A2:** Khi bật riêng `A2` (`hybrid_eta_stall`), `P1 Missed Rate` giảm mạnh `-3.27%` (`9.04% -> 5.77%`), `V2-S28` recall tăng từ `14/30` lên `30/30`, đổi lại thêm `8` kịch bản FP trên nhóm batch sạch gần hạn (`FPR +1.51%`, `ScPrec -0.33%`). Khi kết hợp đủ `A6`, lợi ích giảm FP của `A3` + `A5` bù đắp hoàn toàn và giảm ròng FPR xuống `-5.85%` so với `A0`, đồng thời đạt **0% P1 missed**.

---

## 2. Đối chiếu Validation Split (`101..115`) vs Holdout Split (`116..130`)

| Cấu hình | Split | TP | FP | TN | FN | ScPrec | ScRec | ScF1 | FPR | P1 Missed | EvPrec | Pre-FP |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **A0** | Validation (720) | 426 | 94 | 173 | 27 | 0.8192 | 0.9404 | 0.8756 | 0.3521 | 0.1047 | 0.7653 | 36 |
| **A0** | Holdout (720) | 437 | 94 | 169 | 20 | 0.8230 | 0.9562 | 0.8846 | 0.3574 | 0.0763 | 0.7601 | 31 |
| **A6** | Validation (720) | 453 | 83 | 184 | 0 | 0.8451 | 1.0000 | 0.9161 | 0.3109 | 0.0000 | 0.8222 | 13 |
| **A6** | **Holdout (720)** | **457** | **74** | **189** | **0** | **0.8606** | **1.0000** | **0.9251** | **0.2814** | **0.0000** | **0.8216** | **10** |

**Kết luận tổng quát hóa:** Trên tập **Holdout độc lập**, `A6` thậm chí đạt chỉ số tốt hơn nhẹ so với tập Validation (`ScF1 0.9251` vs `0.9161`, `FPR 0.2814` vs `0.3109`, `P1 Missed = 0.0000` trên cả hai tập), khẳng định **không có hiện tượng quá khớp (overfitting)**.

---

## 3. Bốn Đơn vị Cảnh báo Giả Tách biệt (F-42) & Thông báo (Level 4–5)

| Cấu hình | False Alerts / Measurement | False Alerts / Monitor-Day | False Notifs / Asset-Day | False Notifs / Operator-Day | Tổng Incident (L4) | Tổng Notifs (L5) | Trùng Notifs |
|---|---:|---:|---:|---:|---:|---:|---:|
| **A0** | 0.07482 | 0.12604 | 0.02888 | 0.01444 | 2,869 | 2,809 | 0 |
| **A1** | 0.07325 | 0.12339 | 0.02619 | 0.01309 | 2,869 | 2,809 | 0 |
| **A2** | 0.07613 | 0.12824 | 0.02888 | 0.01444 | 2,869 | 2,809 | 0 |
| **A3** | 0.07099 | 0.11959 | 0.02888 | 0.01444 | 2,869 | 2,809 | 0 |
| **A4** | 0.06010 | 0.10124 | 0.02888 | 0.01444 | 2,567 | 2,507 | 0 |
| **A5** | 0.07325 | 0.12339 | 0.02619 | 0.01309 | 2,839 | 2,779 | 0 |
| **A6** | **0.05444** (-27.2%) | **0.09170** (-27.2%) | **0.02350** (-18.6%) | **0.01175** (-18.6%) | **2,537** | **2,477** (-11.8%) | **0** |

---

## 4. Lead Time P10 / P50 / P90 Tách Riêng Theo Từng Miền Nghiệp vụ

Không gộp chung một giá trị trung bình cho các miền có đơn vị thời gian khác nhau:

| Miền nghiệp vụ | A0 (n / P10 / P50 / P90 / Mean) | A6 (n / P10 / P50 / P90 / Mean) | Cải thiện nổi bật |
|---|---|---|---|
| `sla_batch` (phút) | n=83 \| 30 / 150 / 180 \| mean 127.59 | **n=100 \| 150 / 180 / 180 \| mean 166.20** | Bắt đủ 100/100 (+17 ca), P10 tăng **+120 phút**, Mean tăng **+38.6 phút** |
| `storage_capacity` (phút) | n=60 \| 15,840 / 18,000 / 21,600 \| mean 18,312 | n=60 \| 15,840 / 18,000 / 21,600 \| mean 18,312 | Giữ ổn định (~12.5 ngày trước khi đầy) |
| `gradual_drift` (phút) | n=120 \| 15,696 / 21,600 / 38,880 \| mean 24,264 | n=120 \| 14,400 / 20,160 / 38,880 \| mean 24,036 | Đổi lại giảm 67.7% cảnh báo dư âm hậu phục hồi (`V2-S45`) |
| `reactive_anomalies` (phút) | n=600 \| 0 / 0 / 0 \| mean 0.0 | **n=630 \| 0 / 0 / 0 \| mean 0.0** | Bắt thêm đủ 30/30 ca P1 ngày lễ `V2-S36` |

---

## 5. Kết quả Trên 9 Template Trọng tâm (`A0` vs `A6`, 30 Seeds mỗi Template)

| Template | Mô tả | A0 (Baseline) | A6 (All Flags) | Đánh giá |
|---|---|---|---|---|
| **V2-S36** | Sụt giảm P1 nghiêm trọng ngày lễ | `0/30 TP, 30/30 FN` | **`30/30 TP, 0/30 FN`** | Khắc phục 100% điểm mù P1 |
| **V2-S28** | Batch SLA cố định 240 phút | `14/30 TP, 16/30 FN` | **`30/30 TP, 0/30 FN`** | Recall tăng từ 46.7% $\rightarrow$ 100.0% |
| **V2-S24** | Schema thêm cột nullable | `30/30 FP (30 events)` | **`30/30 TN (0 events)`** | Triệt tiêu 100% FP schema cộng thêm |
| **V2-S20** | STL chuỗi mùa vụ tăng trưởng | `25 Pre-FP, 51 FP events` | **`1 Pre-FP, 5 FP events`** | Giảm **96%** pre-anomaly FP, giữ 30/30 TP |
| **V2-S45** | CUSUM trôi dần rồi phục hồi | `399 FP events, 9 Pre-FP` | **`130 FP events, 1 Pre-FP`** | Giảm **67.4%** cảnh báo dư âm hậu phục hồi |
| **V2-S18** | Holt-Winters khuyết ngày | `30/30 FP (66 events)` | **`21/30 FP, 9/30 TN (39 events)`** | Giảm **40.9%** sự kiện FP; vẫn còn 21/30 seed có dư hậu gap |
| **V2-S42** | Ngày lễ giảm nhẹ hợp lệ (-22%) | `30/30 FP (64 events)` | **`30/30 FP (34 events)`** | Giảm 30 FP ngày lễ (ngày lễ PASS/SKIP), còn 34 FP trên ngày thường khác |
| **V2-S39** | Batch chậm đầu nhưng phục hồi đúng hạn | `30/30 FP (122 events)` | **`30/30 FP (120 events)`** | Giới hạn nhân quả: ở phút 30–60 chưa biết trước tương lai phục hồi |
| **V2-S47** | Dịch chuyển chế độ +25% dài hạn | `30/30 FP (580 events)` | **`30/30 FP (580 events)`** | **Có chủ đích:** không tự học shift kéo dài nếu chưa có xác nhận nghiệp vụ |

---

## 6. Đối chiếu Trung thực với Mục tiêu R&D Đề xuất (Trên `A6`)

| Mục tiêu R&D đề xuất | Ngưỡng tham chiếu | Thực tế `A6` (All 30 Seeds) | Thực tế `A6` (Holdout) | Kết quả | Phân tích nguyên nhân nếu chưa đạt |
|---|---:|---:|---:|:---:|---|
| Scenario Recall | $\ge 97.0\%$ | **100.00%** | **100.00%** | **ĐẠT** | Tăng +5.16pp so với A0 |
| P1 Missed Rate | $\le 2.0\%$ | **0.00%** | **0.00%** | **ĐẠT** | Giảm từ 9.04% về 0.00% (0 ca P1 sót) |
| V2-S36 Missed (ngày lễ) | `0` | **0 / 30** | **0 / 15** | **ĐẠT** | Giải quyết triệt để |
| V2-S28 Recall (SLA ETA) | $\ge 85.0\%$ | **100.00%** | **100.00%** | **ĐẠT** | Tăng từ 46.7% lên 100.0% |
| Scenario F1 | $\ge 93.0\%$ | **92.06%** | **92.51%** | **CHƯA ĐẠT (-0.94pp)** | Do 3 nhóm FP cấu trúc dưới đây |
| Scenario Precision | $\ge 90.0\%$ | **85.29%** | **86.06%** | **CHƯA ĐẠT (-4.71pp)** | Còn 157/530 kịch bản sạch có $\ge 1$ cảnh báo |
| Scenario FPR | $\le 15.0\%$ | **29.62%** | **28.14%** | **CHƯA ĐẠT (+14.62pp)** | 4 nguồn FP chiếm 111/157 kịch bản (`S47` 30, `S39` 30, `S42` 30, `S41` 21, `S18` 21) |
| Event Precision | $\ge 85.0\%$ | **82.19%** | **82.16%** | **CHƯA ĐẠT (-2.81pp)** | Riêng `V2-S47` đóng góp 580/1,012 sự kiện FP (57.3% tổng FP toàn hệ thống!) |

### Giải thích khoa học cho 4 chỉ tiêu Precision/FPR chưa đạt & Hướng SP-M03
1. **`V2-S47` (580 sự kiện FP = 57.3% toàn bộ FP sự kiện, 30/30 kịch bản FP):** Do tuân thủ nghiêm ràng buộc **không tự động học sự cố/dịch chuyển kéo dài thành bình thường**. Nếu có quy trình xác nhận baseline của người vận hành (Q-M02-04), Event Precision sẽ vượt `>91%` và Scenario FPR giảm sâu.
2. **`V2-S39` (120 sự kiện FP, 30/30 kịch bản FP):** Batch khởi đầu chậm 50% trong 45 phút đầu rồi tăng tốc bù; mọi bộ dự báo nhân quả không nhìn tương lai đều phải cảnh báo sớm ở giai đoạn chậm đầu. Hướng SP-M03: học đặc trưng tiến độ phi tuyến theo tỷ lệ phần trăm thời gian của từng job cụ thể (historical progress curve profile).
3. **`V2-S41` & `V2-S42` (83 sự kiện FP, 51 kịch bản FP):** Trên chuỗi sạch dài 60 ngày đánh giá, ngưỡng tĩnh `k_warn = 2.5` tạo xác suất tích lũy cảnh báo ở mức kịch bản ~70% dù tỷ lệ theo ngày chỉ ~2.7% (`false_alerts_per_monitor_day = 0.0917` trên toàn tập). Cần cơ chế kiểm soát tỷ lệ sai lầm theo chuỗi (multi-day persistence / Bonferroni hoặc FDR ở SP-M03) sau khi chốt chính sách nghiệp vụ.
4. **`V2-S18` (39 sự kiện FP, 21/30 kịch bản FP):** Calendar-aligned Holt-Winters đã giảm 41% sự kiện FP nhưng sau khoảng trống nhiều ngày, hệ số làm mượt cố định $\alpha = 0.3$ vẫn tạo dao động nhỏ vượt `k_warn`.
