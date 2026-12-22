# SP-M03 — Hợp đồng Dữ liệu Đầu vào & Kiểm soát Chất lượng (Agent 1)

- **Commit:** `7aea082` (`feat(spm03): introduce input data quality contracts`)
- **Module:** `dq_ew/eta_contracts.py` (thuần thư viện chuẩn Python, tương thích ngược 100% payload cũ)
- **Kiểm thử:** `dq_ew/test_spm03_input_contracts.py` (4 nhóm unit & boundary test).

---

## 1. Các Cấu trúc Dữ liệu Chuẩn hóa (`dq_ew/eta_contracts.py`)

1. **`BatchIdentity`**: `batch_id`, `job_id`, `run_id`, `table_name`, `observed_for`, `partition_key`, `segment_key`, `retry_attempt` — kèm khóa `history_key()` chống trộn lẫn run/retry/partition/segment.
2. **`BatchProgress`**: `collected_at`, `started_at`, `deadline_at`, `loaded_rows`, `expected_total`, `expected_total_source`, `expected_total_observed_at`, `job_status`, `completed_at`, `completion_source`, `rate_per_second`, `retry_attempt`, `partition_key`, `run_id`, `completed_flag`, `input_quality_status`.
3. **`BatchCompletionEvidence`**: `is_completed`, `lifecycle_state`, `completed_at`, `completion_source`, `evidence_observed_at`, `job_execution_success`, `data_quality_success`, `eligible_for_history`, `exclusion_reason`.
4. **`ExpectedTotalEstimate`**: `point_estimate`, `lower_bound`, `upper_bound`, `estimate_source`, `confidence_level`, `sample_count`, `historical_error`, `data_freshness`, `fallback_reason`, `quality_status`, `source_conflict`, `conflict_ratio`, `reason_codes`.
5. **`InputQualityAssessment`**: `status` (`VALID`, `DEGRADED`, `INSUFFICIENT`, `INCONSISTENT`, `STALE`, `INVALID`), `is_usable_for_eta`, `issues`, `reason_codes`, cùng cờ chi tiết cho mọi bất thường đầu vào.
6. **`PredictionContext`**: gói đầy đủ ngữ cảnh dự báo đầu vào.

---

## 2. Ma trận Trường Bắt buộc, Tùy chọn & Cơ chế Fallback

| Trường | Mức yêu cầu | Nguồn hợp lệ | Fallback khi thiếu/lỗi | Trạng thái chất lượng |
|---|---|---|---|---|
| `table_name`, `observed_for` | **Bắt buộc** | Payload / Metric row | Từ chối xử lý (`UNAVAILABLE`) | `INVALID` |
| `collected_at` | **Bắt buộc** | ISO-8601 có timezone | Thiếu TZ $\rightarrow$ `DEGRADED`; lỗi format $\rightarrow$ drop checkpoint | `DEGRADED` / `INVALID` |
| `loaded_rows` (`value`) | **Bắt buộc** | Số hữu hạn $\ge 0$ | Null/NaN/Inf/âm $\rightarrow$ drop checkpoint, không suy diễn `PASS` | `INVALID` |
| `rate_per_second` (`rate`) | **Bắt buộc cho ETA** | Số hữu hạn $\ge 0$ | Âm $\rightarrow$ `INVALID`; thiếu/NaN $\rightarrow$ `INSUFFICIENT` (`UNAVAILABLE`) | `INVALID` / `INSUFFICIENT` |
| `expected_total` | Tùy chọn | `ETL_METADATA`, `SOURCE_MANIFEST`, `SOURCE_CONTROL_TOTAL`, `MANUAL_OVERRIDE` | Suy diễn nhân quả qua `HISTORICAL_PROFILE` / `STATISTICAL_FORECAST`; nếu vẫn thiếu $\rightarrow$ `UNAVAILABLE` | `DEGRADED` / `INSUFFICIENT` |
| `expected_total_source` | Tùy chọn | 7 giá trị chuẩn (`ExpectedTotalSource.ALL`) | Payload cũ có `expected_total` mặc định `ETL_METADATA`, không có $\rightarrow$ `UNKNOWN` | `VALID` |
| `expected_total_observed_at` | Tùy chọn | ISO-8601 | Quá hạn $>180$ phút $\rightarrow$ cờ `STALE` + `ETL_METADATA_STALE` | `STALE` |
| `started_at` / `deadline_at` | Tùy chọn | Payload hoặc cấu hình bảng | `default_batch_start_hm="01:00"` + `tables.csv` deadline | `VALID` |
| `run_id`, `retry_attempt`, `partition_key` | Tùy chọn | Payload | Mặc định `"default"`, `0`, `""`; đổi `run_id`/tăng `retry` $\rightarrow$ cô lập lần chạy mới nhất | `DEGRADED` |
| `job_status`, `completed`, `completed_at`, `completion_source` | Tùy chọn (Bắt buộc cho lịch sử `strict`) | Scheduler / Orchestrator | `FAILED` $\rightarrow$ `FAIL` ngay; `completed=false` không bao giờ tự thành `COMPLETED` | `VALID` |

---

## 3. Xử lý Đủ 13 Trường hợp Biên (`assess_input_quality()`)

1. **Null / None**: bỏ checkpoint không hợp lệ; nếu rỗng $\rightarrow$ `INVALID`/`INSUFFICIENT`.
2. **NaN / Infinity**: chặn qua `math.isfinite()`, không bao giờ truyền vào phép chia ETA.
3. **Giá trị âm**: `loaded < 0` bị loại; `rate < 0` đánh dấu `INVALID` (`is_usable_for_eta=False`).
4. **Giá trị bằng 0**: `expected_total <= 0` chuyển về `None` (không chia cho 0); `rate = 0` giao cho ETA trả `UNAVAILABLE` hoặc `STALLED`.
5. **Thiếu timezone**: đánh dấu `missing_timezone_detected=True` (`DEGRADED`).
6. **Timestamp đi ngược / out-of-order**: gắn `CHECKPOINT_OUT_OF_ORDER` (`INCONSISTENT`) và sắp xếp lại theo thứ tự thời gian.
7. **Checkpoint trùng**: khử trùng theo `(collected_at, run_id, retry_attempt)` và gắn `CHECKPOINT_DUPLICATE`.
8. **Counter reset (`loaded` giảm giữa chừng)**: gắn `COUNTER_RESET` (`INCONSISTENT`).
9. **Batch restart (`run_id` đổi hoặc `retry_attempt` tăng)**: gắn `BATCH_RESTARTED` và chỉ dùng các checkpoint thuộc lần chạy mới nhất.
10. **Tổng dự kiến thay đổi động (`>1%`)**: gắn `dynamic_total_changed=True` (`INCONSISTENT`).
11. **`loaded_rows > expected_total`**: gắn `LOADED_EXCEEDS_EXPECTED` (`INCONSISTENT`) để tránh coi batch đang chạy là hoàn thành.
12. **Metadata quá hạn (`>180m`)**: gắn `ETL_METADATA_STALE` (`STALE`).
13. **Không thay đổi schema SQLite hiện có**: toàn bộ trường mới đọc từ JSON `payload` nên **không cần migration có rủi ro** và tương thích ngược 100%.
