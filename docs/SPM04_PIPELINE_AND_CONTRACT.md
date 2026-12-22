# SP-M04 — Pipeline Health, Schema Drift, Data Timeliness & Data Contract (DQ-09, DQ-10, DQ-13, DQ-16)

- **Vai trò:** Agent 4 — Principal Data Platform Engineer
- **Mã nguồn:** `dq_ew/dq_pipeline_contract.py`, tích hợp vào `dq_ew/engine.py` dưới cờ `spm04.dq_pipeline_contract` (mặc định `false`).
- **Kiểm thử:** `dq_ew/test_spm04_pipeline_contract.py` (4/4 test PASS).
- **Ràng buộc tuân thủ:** Không tiếp tục tối ưu thuật toán ETA; không tự động sửa đổi contract khi phát hiện drift.

---

## 1. Ma Trận Tương Thích Schema (`DQ-09`)

| Thay đổi Schema | Phân loại tương thích | Trạng thái mặc định | Ghi chú |
|---|---|---|---|
| Thêm cột nullable (không `strict_contract`) | `BACKWARD_COMPATIBLE` | `PASS` | Khi bật `strict_contract` → `CONDITIONALLY_COMPATIBLE` (`WARN`) |
| Đổi `NOT NULL -> nullable` | `CONDITIONALLY_COMPATIBLE` | `WARN` | Có thể ảnh hưởng consumer kỳ vọng non-null |
| Thêm cột bắt buộc (`NOT NULL` không default) | `BREAKING` | `FAIL` | Vỡ producer/insert cũ |
| Xóa cột / Đổi tên cột / Đổi kiểu dữ liệu | `BREAKING` | `FAIL` | Kích hoạt reset baseline nếu cấu hình |
| Giảm độ dài (`max_length`) / Giảm `precision` hoặc `scale` | `BREAKING` | `FAIL` | Nguy cơ cắt cụt / tràn số |
| Đổi `nullable -> NOT NULL` | `BREAKING` | `FAIL` | Nguy cơ fail dữ liệu lịch sử/hiện tại |
| Đổi `primary_key` / Đổi `partition_by` | `BREAKING` | `FAIL` | Vỡ logic upsert/partition pruning |
| Thiếu snapshot hoặc lỗi cấu trúc đầu vào | `UNKNOWN` | `SKIP` | Không suy diễn `PASS` |

---

## 2. Sức Khỏe Pipeline (`DQ-10`) & Tính Đúng Thời Điểm (`DQ-13`)

- **DQ-10 (`DQ_PIPELINE`):** Kiểm chứng đầy đủ 10 kịch bản: `NOT_STARTED`, `JOB_RUNTIME_EXCESSIVE`, `JOB_HUNG`, `EXCESSIVE_RETRIES`, `UPSTREAM_INCOMPLETE`, `JOB_SUCCESS_ZERO_ROWS`, `PARTIAL_COMPLETION`, `DUPLICATE_BATCH_RUN`, `BATCH_SKIPPED`, `DEPENDENCY_FAILED`.
- **DQ-13 (`DQ_TIMELINESS`):** Kiểm chứng đầy đủ 8 kịch bản: `LATE_ARRIVING_DATA`, `OUT_OF_ORDER_DATA`, `WRONG_BUSINESS_DATE`, `FUTURE_TIMESTAMP_DETECTED`, `WATERMARK_REGRESSION`, `ARRIVED_AFTER_REPORT_CUTOFF`, `TIMEZONE_MISMATCH`, và tách biệt rõ `APPROVED_BACKFILL` (trả `PASS` / `EXPECTED_BUSINESS_CHANGE`).

---

## 3. Data Contract Offline (`DQ-16`)

Kiểm chứng đồng thời 12 thuộc tính: `required_columns`, `allowed_datatypes`, `expected_freshness_hours`, `expected_schema_version`, `allowed_null_rate`, `allowed_duplicate_rate`, `allowed_domain_values`, `expected_partition_coverage`, `business_rules`, `contract_owner`, `effective_date`, `contract_version`.
- Luôn giữ bản sao bất biến (`contract_mutated=False`), tuyệt đối không tự sửa hợp đồng sau khi phát hiện drift.
- Tách bạch vi phạm hợp đồng với thay đổi đã được chủ sở hữu hợp đồng phê duyệt (`approved_contract_change`).
