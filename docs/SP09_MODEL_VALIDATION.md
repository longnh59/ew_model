# SP-09 — Báo cáo Kiểm định Độc lập Từng Detector & Thành phần ML (`SP09_MODEL_VALIDATION`)

- **Nguồn dữ liệu thực đo:** [detector_validation.csv](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_sp09/benchmarks/enterprise_validation_v2/artifacts/detector_validation.csv) & [summary.json](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_sp09/benchmarks/enterprise_validation_v2/artifacts/summary.json)
- **Biểu đồ trực quan:** [chart_detector_validation.svg](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_sp09/benchmarks/enterprise_validation_v2/artifacts/chart_detector_validation.svg)
- **Kịch bản tái lập:** `python -m benchmarks.enterprise_validation_v2.run_validation --seeds 30`

---

## 1. Bảng kết quả kiểm định 14 thành phần (10 Detector + 4 Thành phần ML)

Mỗi thành phần được kiểm định độc lập trên bài toán mục tiêu của chính nó qua 10 seed kiểm định ngoài mẫu (`EVAL_SEEDS = 2001..2010`), với ML huấn luyện tách biệt hoàn toàn trên `TRAIN_SEEDS = 1001..1010` (ngày `0..179`).

| Thành phần | Nhóm | TP | FP | TN | FN | Precision | Recall | F1 | FPR | Nhận định giá trị |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `MAD` | Statistical | 10 | 0 | 10 | 0 | **100.00%** | **100.00%** | **100.00%** | **0.00%** | `HIGH_VALUE_CORE` — Nền tảng đơn biến ổn định, chịu ngoại lai tốt. |
| `HOLT_WINTERS` | Statistical | 10 | 0 | 10 | 0 | **100.00%** | **100.00%** | **100.00%** | **0.00%** | `OVERLAP_WITH_STL` — Hiệu quả với mùa vụ tuần căn lịch, trùng vai trò đáng kể với `STL`. |
| `STL` | Statistical | 10 | 2 | 8 | 0 | **83.33%** | **100.00%** | **90.91%** | **20.00%** | `HIGH_VALUE_SEASONAL` — Tốt cho chuỗi vừa có trend mạnh vừa có mùa vụ, nhưng nhạy hơn `MAD`/`HW` trên nhiễu biên (2 FP/10). |
| `CUSUM` | Statistical | 10 | 0 | 10 | 0 | **100.00%** | **100.00%** | **100.00%** | **0.00%** | `HIGH_VALUE_DRIFT` — Không thể thay thế để phát hiện trôi chậm tích lũy (`NULL`/`runtime`/`fail_rate`). |
| `PSI` | Statistical | 10 | 0 | 10 | 0 | **100.00%** | **100.00%** | **100.00%** | **0.00%** | `HIGH_VALUE_DRIFT` — Bắt dịch chuyển cơ cấu danh mục/kênh mà `row_count` bỏ sót. |
| `ETA` (Linear/Smoothed) | Predictive | 30 | 10 | 10 | 0 | **75.00%** | **100.00%** | **85.71%** | **50.00%** | `HIGH_VALUE_PREDICTIVE` — Bắt 100% batch 126M trễ, nhưng tạo FP trên `slow_start_recover` và MAE@120m bị méo nặng bởi `mid_stall` (`600.14` phút). |
| `DAYS_LEFT` | Predictive | 10 | 0 | 10 | 0 | **100.00%** | **100.00%** | **100.00%** | **0.00%** | `HIGH_VALUE_CAPACITY` — Dự báo cạn dung lượng sớm nhiều ngày trước ngưỡng. |
| `RULE` | Business Rule | 10 | 0 | 10 | 0 | **100.00%** | **100.00%** | **100.00%** | **0.00%** | `ESSENTIAL_NON_STAT` — Bắt buộc cho miền giá trị, tính nhất quán và trùng lặp ngưỡng nhỏ. |
| `STATE_DIFF` | Contract/Rule | 10 | 0 | 10 | 0 | **100.00%** | **100.00%** | **100.00%** | **0.00%** | `ESSENTIAL_CONTRACT` — `classify_schema_diff` phân biệt đúng breaking vs additive nullable. |
| `DQ_EXTENDED` | Extended DQ | 10 | 0 | 10 | 0 | **100.00%** | **100.00%** | **100.00%** | **0.00%** | `ESSENTIAL_ENTERPRISE` — Cốt lõi cho đối soát doanh thu Decimal, mất 1 tỉnh (Simpson), silent failure. |
| `AlertClassifier` | ML Layer | 10 | 0 | 10 | 0 | **100.00%** | **100.00%** | **100.00%** | **0.00%** | `MODERATE_FP_REDUCER` — Brier `0.0077` vs base `0.2500` trên tập train (`n=280`); **`P1 demoted = 0`**; giảm FP mức P2/P3. |
| `MultivariateDetector` | ML Layer | 10 | 0 | 10 | 0 | **100.00%** | **100.00%** | **100.00%** | **0.00%** | `NICHE_HIGH_VALUE_T1` — Bắt chính xác bất thường đa chiều nhẹ (`2.2–2.5σ`) trên Tier 1 mà mọi detector đơn biến bỏ sót. |
| `CrossSeriesForecaster` | ML Layer | 10 | 0 | 10 | 0 | **100.00%** | **100.00%** | **100.00%** | **0.00%** | `HIGH_VALUE_COLD_START` — Giải quyết bài toán cold-start (`< 7` ngày lịch sử) nhờ mượn độ phân tán từ chuỗi peer. |
| `MLEtaPredictor` | ML Layer | 30 | 10 | 10 | 0 | **75.00%** | **100.00%** | **85.71%** | **50.00%** | `CONDITIONAL_GATED` — MAE@120m đạt **`33.47` phút** (so với Linear `600.14` phút khi có `mid_stall`), nhưng vẫn cần cơ chế gating chặt và recovery guard cho `slow_start_recover`. |

---

## 2. Đánh giá Độ trùng lặp & Phân công vai trò (Model Value Assessment)

1. **Detector mang lại giá trị cốt lõi nhất:** `DQ_EXTENDED` + `RULE` + `STATE_DIFF` (quyết định bước nhảy `+34.80%` Recall và `+34.87%` P1 Recall), tiếp theo là `MAD`, `CUSUM`, `PSI`, `ETA`, và `DAYS_LEFT`.
2. **Detector có độ trùng lặp cần lưu ý:** `HOLT_WINTERS` và `STL` trùng lặp đáng kể trên chuỗi mùa vụ tuần có xu hướng tuyến tính; khi chạy đồng thời không gộp cảnh báo (như ở cấu hình B), 3 detector (`MAD` + `HW` + `STL`) sinh tỷ lệ cảnh báo trùng **`33.40%`**. Cần chỉ chọn 1 detector mùa vụ cho mỗi chuỗi (ưu tiên `HOLT_WINTERS` khi cần ổn định FP thấp, hoặc `STL` khi có xu hướng phi tuyến) và bắt buộc gộp sự cố theo `correlation_key` như ở cấu hình E (`duplicate_alert_rate = 0.00%`).
3. **Đánh giá thực chất lớp ML:**
   - ML **có cải thiện có kiểm chứng** so với thuần thống kê (`D - B`: `+3.88%` F1, `+6.57%` P1 Recall, `-2.30%` FPR) và tiếp tục bổ sung giá trị thực trên nền Business Rules (`E - C`: `+2.18%` F1, `+6.62%` P1 Recall, `-1.72%` FPR).
   - ML **KHÔNG làm tăng bỏ sót P1** (`ml_increases_p1_missed = false`; P1 Recall của E đạt `99.95%` so với `93.33%` của C) nhờ khóa cứng `AlertClassifier.should_demote("P1", ...) == False` và sự bổ sung của `MultivariateDetector` + `CrossSeriesForecaster`.
   - Tuy nhiên, **Business Rules (`+24.57%` F1) mang lại giá trị lớn gấp ~6 lần ML đơn lẻ (`+3.88%` F1)** trên bài toán doanh nghiệp. Không được dùng ML thay thế cho hợp đồng dữ liệu và luật đối soát.

---

## 3. Kiểm chứng AI Advisor (Không dùng làm Ground Truth)

Kết quả kiểm chứng tự động tại `summary.json -> value_assessment.ai_advisor_audit`:
- `ai_used_as_ground_truth`: **`false`** (AI không bao giờ tham gia tạo hoặc xác nhận nhãn ground truth).
- `fail_case_has_facts_and_steps`: **`true`** (tách bạch facts tổng hợp và checklist xác minh).
- `pass_case_no_false_breach_claim`: **`true`** (khi `status=Success`, `observed=14 <= threshold=45`, AI không bao giờ kết luận vượt ngưỡng).
- `hallucinated_evidence_blocked`: **`true`** (`EV-FAKE-999` bị loại vào `invalid_evidence_refs_dropped` và không được gắn `grounded=True`).
- `overclaim_downgraded`: **`true`** (câu khẳng định chắc chắn nguyên nhân gốc từ LLM bị hạ mức cảnh báo thành giả thuyết cần xác minh).
- `read_only_verified`: **`true`** (`sql_executed = false`, `state_mutated = false`).
