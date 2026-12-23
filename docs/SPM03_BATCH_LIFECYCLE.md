# SP-M03 — Vòng đời Batch & Bảo vệ Lịch sử Hoàn thành (Agent 2 — F-54)

- **Commit:** `49287f0` (`fix(spm03): prevent incomplete batch history contamination`)
- **Module:** `dq_ew/batch_lifecycle.py`, tích hợp tại `dq_ew/engine.py:341-362` dưới cờ `spm03.strict_batch_completion` (mặc định `false`).
- **Kiểm thử hồi quy:** `dq_ew/test_spm03_batch_lifecycle.py` (4 nhóm test bao phủ F-54 và đủ 11+ tình huống biên).

---

## 1. Tái hiện & Khắc phục Triệt để F-54

- **Vị trí gốc:** `dq_ew/engine.py:371-383` (nhánh legacy khi `strict_batch_completion=false`).
- **Tái hiện trước sửa:** Nạp 3 checkpoint `01:00 loaded=100`, `02:00 loaded=200`, `03:00 loaded=300`, đều `completed=false`, không có `expected_total`. Hàm `_historical_completed_batches()` trả về **`count = 1`** (`('raw_giao_dich:2026-07-19', 300.0)`) do lấy `loaded` cuối làm `expected_total` rồi tự so `300 >= 0.98 * 300`!
- **Sau sửa (`strict_batch_completion=True`):** Trả về **`count = 0`** kèm lý do loại trừ tường minh `batch_not_completed_explicit_false_or_running`.

---

## 2. Sơ đồ Trạng thái Vòng đời Batch (8 Trạng thái)

```mermaid
stateDiagram-v2
    [*] --> UNKNOWN
    UNKNOWN --> PENDING : job_status=PENDING/QUEUED
    PENDING --> RUNNING : checkpoint_arrived
    UNKNOWN --> RUNNING : completed=false / job_status=RUNNING
    RUNNING --> STALLED : rate<=5/s (>=2 checkpoints)
    STALLED --> RUNNING : throughput_recovered
    RUNNING --> RETRYING : job_status=RETRYING
    RUNNING --> FAILED : job_status=FAILED/ERROR/TIMEOUT
    RUNNING --> CANCELLED : job_status=CANCELLED
    RUNNING --> COMPLETED : completed=true / job_status=COMPLETED / completed_at+source
    COMPLETED --> [*] : History Eligible IFF completed_at<t & evidence_at<t & job_ok & dq_ok
```

---

## 3. 10 Quy tắc Bắt buộc Đã Thực thi trong `dq_ew/batch_lifecycle.py`

1. `completed=false` không bao giờ chuyển thành `COMPLETED` dù `loaded >= expected_total`.
2. Không bao giờ lấy `loaded` cuối làm `expected_total` rồi dùng chính giá trị đó chứng minh batch hoàn thành.
3. Chỉ chấp nhận bằng chứng hoàn thành tường minh (`completed=True`, `job_status in {COMPLETED, SUCCEEDED, SUCCESS}`, hoặc `completed_at` + `completion_source`).
4. Mọi batch ở trạng thái `RUNNING`, `STALLED`, `FAILED`, `CANCELLED`, `RETRYING`, `PENDING`, `UNKNOWN` đều bị loại khỏi lịch sử hoàn thành chính thức.
5. **Chống rò rỉ tương lai 2 lớp:** Bắt buộc **cả** `completed_at < eval_time` **và** `evidence_observed_at < eval_time` (nếu metadata hoàn thành đến trễ sau thời điểm dự báo, batch bị loại!).
6. Cô lập hoàn toàn theo khóa `(observed_for, run_id, partition_key, segment_key, retry_attempt)` — không trộn retry, nhiều run cùng ngày hay nhiều partition.
7. Không đọc bất kỳ bản ghi nào sau `before_collected_at`.
8. Tách rõ `job_execution_success` và `data_quality_success`: ví dụ `completed=True` nhưng `loaded < 20% * expected_total` hoặc `dq_status=FAIL` $\rightarrow$ `job_execution_success=True, data_quality_success=False, eligible_for_history=False`.
9. Hỗ trợ hoàn thành hợp lệ với 0 dòng (`completed=True, zero_rows_valid=True, loaded=0` $\rightarrow$ hợp lệ; thiếu cờ `zero_rows_valid` $\rightarrow$ `dq_ok=False`).
10. Không học từ dữ liệu bất thường bị loại trừ (`excluded=1` hoặc `excluded_anomaly=True`).
