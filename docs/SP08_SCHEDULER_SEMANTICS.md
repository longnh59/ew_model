# SP-08 — Ngữ Nghĩa Lịch Nghiệp Vụ, Idempotency & Retry (Scheduler Semantics)

**Mã nguồn cốt lõi:** `datamind_deploy/sp08_runtime_core.py` (`InjectableClock`, `BusinessTimeResolver`, `DistributedLeaseManager`), `datamind_deploy/sp07_config_and_scheduler.py` (`SP07MonitoringScheduler`).

---

## 1. Sáu Mốc Thời Gian Tách Biệt (Timezone: `Asia/Ho_Chi_Minh`)

| Trường | Ý nghĩa nghiệp vụ | Ví dụ thực tế (chạy sáng 01/01/2027) |
|---|---|---|
| `execution_time` | Thời điểm thực tế worker thực thi | `2027-01-01T07:00:00+07:00` |
| `business_date` | Ngày nghiệp vụ hiện tại theo `Asia/Ho_Chi_Minh` | `2027-01-01` |
| `observed_for` | Kỳ dữ liệu được đánh giá (`D0`, `D-1`, `hourly`, `daily`, `weekly`, `monthly`) | `2026-12-31` (với `D-1`) hoặc `2026-12` (với `monthly`) |
| `partition_date` | Giá trị lọc phân vùng SQL (hỗ trợ partition pruning `WHERE partition_col = ?`) | `2026-12-31` |
| `watermark` | Mốc `MAX(updated_at)` thực tế đọc từ bảng nguồn | `2026-12-31T05:30:00+07:00` |
| `expected_arrival_time` | Giờ kỳ vọng dữ liệu sẵn sàng (`expected_arrival_hm` + `settle_window_min`) | `2027-01-01T06:00:00+07:00` |

---

## 2. Bảng Phân Loại Trạng Thái Chạy & Chính Sách Idempotency (`F-76`)

| Nhóm trạng thái | Danh sách mã trạng thái | Có khóa idempotency cho kỳ không? | Hành vi lượt chạy tiếp theo cùng kỳ |
|---|---|---|---|
| **Hoàn thành nghiệp vụ (Terminal)** | `PASS`, `ALERT_WARN`, `ALERT_FAIL`, `SHADOW_PASS`, `SHADOW_WARN`, `SHADOW_FAIL` | **CÓ** (`SKIPPED_IDEMPOTENT`) | Bỏ qua lượt scheduled lặp lại; chỉ chạy lại khi `force_rerun=True` hoặc `trigger_type='backfill'`/`'manual'` |
| **Lỗi kỹ thuật / Chưa đủ điều kiện (Non-Terminal)** | `UNAVAILABLE`, `TIMEOUT`, `INSUFFICIENT_DATA`, `RETRY_PENDING`, `SUPPRESSED_MAINTENANCE`, `WAITING_SETTLE`, `INTERRUPTED_RECOVERED` | **KHÔNG** | Ghi nhận backoff vào `sp08_monitor_retry_state` (với `UNAVAILABLE`/`TIMEOUT`/`INSUFFICIENT_DATA`); trong thời gian backoff trả `RETRY_PENDING`; sau backoff hoặc khi hết bảo trì/settle window thì **tự động đánh giá lại** |
| **Bỏ qua có lý do (Skipped)** | `SKIPPED_DISABLED`, `SKIPPED_LOCKED`, `SKIPPED_IDEMPOTENT` | Tùy trạng thái | Ghi nhận đầy đủ lý do trong lịch sử chạy & hiển thị trên màn hình `0. Vận hành liên tục` |

---

## 3. Cơ Chế Chống Trùng Nhiều Worker (`F-80`)

1. Khóa phân tán `sp08_worker_lease` khóa theo `lease_key = f"{monitor_id}|{observed_for}"`.
2. Trên SQLite local dùng giao dịch `BEGIN IMMEDIATE`; trên PostgreSQL dùng DDL `003_sp08_up.sql` có chỉ mục `ix_ops_sp08_lease_exp`.
3. Mỗi lần chiếm lease (hoặc thu hồi lease quá hạn do worker trước crash) đều tăng đơn điệu `fencing_token`.
4. Trước khi ghi kết quả phát hiện, worker kiểm tra `verify_fencing_token(lease_key, worker_id, fencing_token)` — nếu worker bị treo quá TTL và worker khác đã thu hồi lease, worker cũ tự hủy (`LEASE_LOST_ABORTED`), không ghi đè dữ liệu mới.
5. Khi chạy lại hoặc retry cho cùng `(monitor_id, asset_fqn)` đang có sự cố mở, `_open_or_update_incident_from_engine` chỉ cập nhật sự cố hiện có (tăng `version`), **không sinh sự cố trùng** (Scenario 17).
