# SP-M01.1 — Phương pháp luận Thiết kế Benchmark v2 (`benchmarks/early_warning_v2/`)

## 1. Kiến trúc đánh giá đa cấp (5 cấp từ Raw Event Log)

Mọi mô hình (`ew_engine`, `fixed_threshold`, `moving_average`, `seasonal_naive`) đều phải xuất luồng bản ghi đo chuẩn `RawMeasurementEvent` vào `raw_events.jsonl.gz` và đi qua **duy nhất một hàm phân loại** (`evaluators.py::classify_events`) và **duy nhất một hàm tổng hợp** (`metrics.py::compute_five_level_metrics`):

1. **Cấp 1 — Scenario-level:** Tổng hợp theo `(template_id, seed)` với `TP/FP/TN/FN`, `P1 missed rate`, phân vị `P10/P50/P90` của lead time & detection delay **tách riêng 4 miền** (`sla_batch`, `storage_capacity`, `gradual_drift`, `reactive_anomalies`), tỷ lệ cảnh báo đủ sớm để can thiệp, độ lệch chuẩn qua **30 seed** và khoảng tin cậy Wilson 95% trên **48 mẫu kịch bản độc lập**.
2. **Cấp 2 — Measurement-level:** Tổng số phép đo (`19,086` phép đo cho `ew_engine`), tỷ lệ không đủ dữ liệu (`(SKIPPED + UNKNOWN) / total`), phân bố đủ 10 nhãn phân loại, và **`PR-AUC`** tính trên các phép đo có điểm liên tục hợp lệ (`score`).
3. **Cấp 3 — Alert-event-level:** Đánh giá mọi sự kiện cảnh báo phát sinh (`WARN`/`FAIL`), tách biệt **`PRE_ANOMALY_FP`** khỏi `FP` thường, `TP`, `EARLY_DETECTION`, `PREDICTIVE_WARNING`, `LATE_DETECTION`, cùng tốc độ **`false alerts/day`** trên số ngày sạch quan sát được.
4. **Cấp 4 — Incident-level:** Đọc trực tiếp từ bảng `incident` thật của `dq_ew/engine.py` (`total_incidents`, `alerts_per_incident`); các kịch bản/baseline không có tầng gộp sự cố ghi rõ `unmeasured`.
5. **Cấp 5 — Notification-level:** Đọc trực tiếp từ bảng `notification` thật của `dq_ew/engine.py` (`total_notifications`, `duplicate_notifications`, `suppressed_notifications`). Các mô hình không có tầng thông báo trả `null` (tuyệt đối không gán `0`).

---

## 2. Quy tắc khớp sự kiện cảnh báo với Ground Truth (F-33)

Một sự kiện cảnh báo (`WARN`/`FAIL`) chỉ được tính là phát hiện đúng khi đồng thời thỏa mãn **5 điều kiện**:
1. Khớp `asset_id`.
2. Khớp `monitor_id` (hoặc `"*"` cho kịch bản đa monitor cùng bảng như `V2-S46`).
3. Khớp `occurrence_id` và `anomaly_type`.
4. Rơi vào cửa sổ `[anomaly_start, window_end]` với trạng thái `ground_truth_state == "anomaly"`.
5. Mọi cảnh báo dương phát ra trong pha `pre_anomaly` (trước `anomaly_start`) bị gán cứng **`PRE_ANOMALY_FP`** — **không bao giờ** được tính là `TP` hay cảnh báo sớm! Mọi cảnh báo dương trong pha `post_recovery` (sau khi nguồn đã hồi phục sạch) bị gán **`FP`**.

---

## 3. Phân biệt Đơn vị Quan sát Độc lập vs Số Seed (Agent 3)

- **Số mẫu kịch bản nghiệp vụ độc lập:** **48 template** (37 template v1 đã làm sạch F-32 + 11 template stress v2 mới phủ đủ 15 nhóm DQ: 120 ngày sạch, mùa vụ tháng/EOM/EOQ, bảo trì, lỗi bán phần -20%, drift+phục hồi, nhiều bất thường đồng thời, dịch chuyển phân phối train→test, và 7 dạng batch SLA cố định 240 phút).
- **Số seed tiền khai báo:** **30 seed cố định `SEEDS_30 = (101..130)`** (khai báo trước, không chọn lại seed; tất định qua `zlib.crc32` thay cho `hash(str)`).
- **Nguyên tắc thống kê:** `48 × 30 = 1,440` lượt chạy **KHÔNG** phải là 1,440 tình huống nghiệp vụ độc lập vì 30 bản sao cùng template chia sẻ cấu trúc sinh dữ liệu. Do đó:
  - Khoảng tin cậy **Wilson 95% CI** được tính trên mẫu `N_independent` là **số template độc lập** (31 template bất thường, 19 template đối chứng, 18 template P1 — tổng > 48 vì `V2-S38` và `V2-S40` có seed vừa trễ vừa đúng hạn quanh ngưỡng 240 phút).
  - Biến thiên qua 30 seed được báo cáo riêng bằng `std_across_seeds`.

---

## 4. Tách hai nhiệm vụ ETA đa chân trời (`120, 90, 60, 30, 15 phút` trước SLA)

- **Thiết lập:** Hạn SLA cố định **`240 phút`** (`05:00` từ `01:00`) khai báo trước cho hỗn hợp 7 dạng batch trên 34 batch × 30 seed (20 batch đầu huấn luyện, 14 batch cuối kiểm thử giữ nguyên thứ tự thời gian).
- **Nhiệm vụ 1 (Hồi quy thời gian hoàn thành):** Đo `MAE` và `RMSE` (phút) của `Linear ETA` và `MLEtaPredictor` trên các batch đang còn chạy tại từng mốc chân trời.
- **Nhiệm vụ 2 (Phân loại / Xác suất vi phạm SLA):** Đo `Precision`, `Recall`, `F1`, `P1 Missed Rate`, `Brier score` để kiểm chứng độc lập liệu giảm `MAE` có làm giảm bỏ sót P1 hay không.

---

## 5. Chính sách nghiệp vụ chưa xác định *(KHÔNG tự chốt)*

| Hạng mục chính sách | Trạng thái chính thức | Đề xuất tham chiếu riêng (Chờ phê duyệt) |
|---|---|---|
| Thời lượng can thiệp tối thiểu cho SLA batch (`intervention_min_lead_min`) | **Chưa xác định** | Đề xuất `≥ 30 phút` trước hạn `05:00` (đang dùng làm mốc tham chiếu trong v2) |
| Thời lượng can thiệp tối thiểu cho Storage / Drift | **Chưa xác định** | Đề xuất `≥ 3 ngày` (`4,320 phút`) trước khi chạm ngưỡng cứng |
| Chính sách `STATE_DIFF` đối với cột `added` tương thích ngược | **Chưa xác định** | Đề xuất tách `breaking` (FAIL P1) vs `additive` (INFO/PASS có audit) |
| Ngưỡng an toàn P1 ngày lễ (`holidays.csv`) | **Chưa xác định** | Đề xuất không `SKIP` khi `rows == 0` hoặc sụt `> 50%` trên Tier 1 |
| `Q-26`, `Q-59` (IAM & tự động đóng OM) | **Chưa xác định** | Giữ nguyên đóng thủ công bắt buộc theo SP-01..SP-05C.1 |
