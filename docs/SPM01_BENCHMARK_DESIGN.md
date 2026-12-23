# SP-M01 — Thiết kế Bộ Benchmark Độc lập (`benchmarks/early_warning/`)

## 1. Mục tiêu và nguyên tắc phương pháp luận

Bộ benchmark được thiết kế để đánh giá **trung thực, độc lập và tái lập được** năng lực hiện tại của `dq_ew` mà **không chỉnh sửa bất kỳ thuật toán hay ngưỡng nào trong `dq_ew/`**.

### 5 nguyên tắc chống thiên lệch bắt buộc
1. **Độc lập với `dq_ew/simulate.py`:** Toàn bộ dữ liệu được sinh bởi bộ sinh độc lập (`benchmarks/early_warning/generators.py`) mô phỏng chuỗi AR(1) + mùa vụ tuần + xu hướng tuyến tính, tỷ lệ có mẫu số biến động, phân phối danh mục đa thức, tiến độ batch tuyến tính & phi tuyến đuôi chậm, dung lượng tăng tuyến tính & hàm mũ, vector z-score đa chiều có tương quan.
2. **Chia thời gian nghiêm ngặt (Temporal Split & Walk-Forward Validation):** Mọi đánh giá dự báo và baseline chỉ tiêu thụ lịch sử nghiêm ngặt trước thời điểm `t` (`hist = vals[:t]`). Không bao giờ học từ điểm kiểm thử hay dữ liệu tương lai. Được khóa bằng bài kiểm thử hồi quy chống rò rỉ (`test_walk_forward_baselines_have_zero_future_leakage`).
3. **Đối chứng dữ liệu sạch & đa hạt giống (Multi-seed):** Gồm **26 kịch bản bất thường/sự cố** (15 kịch bản P1, 11 kịch bản P2) và **11 kịch bản đối chứng bình thường / biên** chạy trên **3 random seed cố định `(7, 19, 42)`** → **111 lượt chạy kịch bản** + **186 bước dự báo chuỗi thời gian** + **428 checkpoint ETA out-of-sample** + **240 mẫu kiểm toán `AlertClassifier`**.
4. **Tách bạch chỉ số Detection và Forecasting:** Tuyệt đối không gộp `MAE/RMSE` vào bảng phát hiện bất thường và không gộp `F1/Recall` vào bảng đánh giá dự báo.
5. **Phân tách rõ Cảnh báo sớm (Predictive, `lead_time > 0`) với Phát hiện phản ứng (Reactive, `lead_time ≤ 0`):** Định nghĩa chuẩn:
   - `lead_time_min = actual_breach_at - first_alert_at` (dương = cảnh báo **trước** vi phạm; bằng 0 hoặc âm = phát hiện **tại/sau** vi phạm).
   - `detection_delay_min = first_alert_at - anomaly_start`.
   - Mọi cảnh báo giả phát ra trước `anomaly_start` đều bị tách riêng là `pre-anomaly FP`, **không** được tính thành lead time sớm giả tạo.

---

## 2. Danh mục 37 kịch bản phủ đủ 15 nhóm nghiệp vụ bắt buộc

| Nhóm (15/15) | Mã kịch bản | Vai trò & Mức ưu tiên | Phương pháp `dq_ew` | Phân loại |
|---|---|---|---|---|
| 1. **Freshness** | `S01`, `S02` | `S01` P1 trễ >6h; `S02` đối chứng sạch | `RULE` | A |
| 2. **Completeness** | `S03`, `S04`, `S05` | `S03` P1 NULL tăng đột ngột; `S04` P2 drift NULL chậm; `S05` đối chứng mẫu số nhỏ `<1000` | `MAD`, `CUSUM`, `MAD` | B, C, B |
| 3. **Accuracy** | `S06`, `S07` | `S06` P1 lỗi đơn vị ×1000; `S07` đối chứng sạch | `MAD` | B |
| 4. **Consistency** | `S08`, `S09` | `S08` P1 join fan-out >1.0; `S09` P2 phá vỡ tương quan đa chiều (`|z|≤2.05`) | `RULE`, `MultivariateDetector` | A, B |
| 5. **Uniqueness** | `S10`, `S11` | `S10` P1 trùng khóa 47 dòng; `S11` đối chứng sạch | `RULE` | A |
| 6. **Validity** | `S12`, `S13` | `S12` P2 lỗi định dạng CCCD; `S13` P2 lỗi bảng mã Unicode | `RULE` | A |
| 7. **Referential integrity** | `S14`, `S15` | `S14` P2 orphan FK 1.5%; `S15` đối chứng sạch | `RULE` | A |
| 8. **Volume** | `S16`–`S20`, `S36`, `S37` | `S16` P1 giảm 48%; `S17` P1 mất 1 tỉnh -58%; `S18` đối chứng khuyết 1 ngày (`HOLT_WINTERS`); `S19` P1 cold-start 3 điểm (`CrossSeriesForecaster`); `S20` P2 giảm 38% (`STL`); `S36` P1 giảm 65% đúng ngày lễ; `S37` P2 trôi chậm `-0.8%/ngày` | `MAD`, `HOLT_WINTERS`, `CrossSeriesForecaster`, `STL` | B, D+B |
| 9. **Distribution drift** | `S21`, `S22` | `S21` P2 dịch chuyển mạnh 4 nhóm; `S22` đối chứng + mã lạ hiếm `<1%` | `PSI` | B |
| 10. **Schema drift** | `S23`, `S24` | `S23` P1 xóa cột + đổi kiểu; `S24` đối chứng thêm cột nullable tương thích ngược | `STATE_DIFF` | A |
| 11. **Pipeline performance** | `S25`, `S26` | `S25` P2 tăng dần `job_runtime` (`CUSUM`); `S26` P1 job fail `status=0` | `CUSUM`, `RULE` | C, A |
| 12. **SLA prediction** | `S27`, `S28`, `S29` | `S27` P1 batch chậm tuyến tính (`ETA`); `S28` P1 batch phi tuyến đuôi chậm (`MLEtaPredictor` vs Linear ETA); `S29` đối chứng đúng hạn | `ETA`, `MLEtaPredictor` | **E** |
| 13. **Storage capacity** | `S30`, `S31` | `S30` P2 tăng dung lượng tuyến tính; `S31` P2 tăng hàm mũ `+2.5%/ngày` | `DAYS_LEFT` | **E** |
| 14. **Lineage propagation** | `S32`, `S33` | `S32` P1 lan truyền 3 tầng `raw→stg→mart` (kiểm chống bão thông báo); `S33` đối chứng bảng độc lập `log_truy_cap` | `RULE+LINEAGE`, `MAD` | F (structural), B |
| 15. **Data reconciliation** | `S34`, `S35` | `S34` P1 lệch đối soát 3.2%; `S35` đối chứng trong dung sai `≤0.3%` | `RULE` | A |

---

## 3. Hệ thống Baseline & Các bài đánh giá song song

1. **Baseline phát hiện bất thường (trên tập con 29 kịch bản đơn biến dùng chung):**
   - `FixedThresholdBaseline`: Dải tĩnh `[lo, hi]` hiệu chuẩn chỉ từ tập warm-up đầu tiên (hoặc ngưỡng quy tắc cứng tương ứng).
   - `MovingAverageBaseline`: Trung bình trượt quá khứ 14 ngày `± 3.5·σ`.
   - `SeasonalNaiveBaseline`: Dự báo cùng thứ tuần trước `y(t-7)` + dải phần dư 28 ngày gần nhất.
2. **Đánh giá dự báo 1 bước chuỗi thời gian (`timeseries_1step_walk_forward`):**
   - Chuỗi 90 ngày có xu hướng `+120/ngày` + mùa vụ tuần + AR(1), warm-up 28 ngày, kiểm thử walk-forward 62 ngày × 3 seed (`n = 186` điểm out-of-sample).
   - So sánh `MAE` và `RMSE` giữa `MovingAverage`, `SeasonalNaive`, `EW_MAD_DOW`, `EW_HOLT_WINTERS`, `EW_STL`.
3. **Đánh giá dự báo thời gian còn lại batch (`batch_eta_remaining_min_walk_forward`):**
   - Chia theo thời gian: 18 batch đầu huấn luyện, 14 batch cuối kiểm thử độc lập trên 2 chế độ (`linear_batches`: `n = 169`, `nonlinear_tail_batches`: `n = 259`).
   - So sánh `Linear ETA` vs `MLEtaPredictor` cả `in-sample MAE` lẫn `out-of-sample MAE/RMSE`.
4. **Kiểm toán `AlertClassifier` (`alert_classifier_walk_forward`):**
   - Chế độ 1 (nhiễu thuần mẫu nhỏ `n_train = 14, n_test = 40`): đo tần suất kích hoạt sai bởi cổng Brier in-sample.
   - Chế độ 2 (tín hiệu rõ `n_train = 45, n_test = 40`): đo ảnh hưởng của train-serve skew (`fp_rate = 0.1` gán cứng tại `engine.py:874`).

---

## 4. Đề xuất ngưỡng nghiệm thu tham chiếu *(CẦN PHÊ DUYỆT — KHÔNG TỰ CHỐT)*

Tài liệu nghiệp vụ hiện tại chưa chốt đầy đủ ngưỡng nghiệm thu chính thức cho toàn bộ các chỉ số ML/Benchmark (ngoài ngưỡng tham khảo `fp_fail_rate ≤ 0.01` ở DEC-20). Các mức dưới đây chỉ là **đề xuất kỹ thuật để trình hội đồng/chủ sở hữu nghiệp vụ phê duyệt trước SP-M02**:

| Nhóm chỉ số | Chỉ số | Đề xuất tham chiếu *(Chờ phê duyệt)* | Trạng thái phê duyệt |
|---|---|---|---|
| **Detection (An toàn P1)** | `p1_missed_rate` | `0.00%` (kể cả ngày lễ có ngưỡng an toàn tối thiểu) | **Chưa phê duyệt** |
| **Detection (Chất lượng)** | `recall` tổng thể / `false_positive_rate` | Recall `≥ 0.95`, FPR `≤ 0.05` trên đối chứng sạch | **Chưa phê duyệt** |
| **Early Warning (SLA)** | Lead time cho `ETA` | `≥ 60 phút` trước hạn `05:00` | **Chưa phê duyệt** |
| **Early Warning (Capacity)** | Lead time cho `DAYS_LEFT` | `≥ 10 ngày` trước khi đầy trần dung lượng | **Chưa phê duyệt** |
| **Forecasting (Time-series)** | `MAE` của HW/STL vs `SeasonalNaive` | Cải thiện `≥ 15%` so với `SeasonalNaive` | **Chưa phê duyệt** |
| **Forecasting (ML ETA)** | OOS `MAE` của `MLEtaPredictor` vs Linear ETA | Chỉ bật khi OOS CV `MAE < 0.90 × Linear MAE` | **Chưa phê duyệt** |
| **ML Triage (`AlertClassifier`)** | OOS Brier vs Prior | Chỉ bật khi OOS CV Brier `< 0.95 × Prior Brier` và `n ≥ 30` | **Chưa phê duyệt** |
