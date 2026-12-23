# SP-M04 — Backlog Nợ Kỹ Thuật & Phát Hiện Tồn Đọng (Technical Debt Backlog)

- **Nguyên tắc công bố (Agent 8):** SP-M04 không mở sprint sửa lỗi riêng SP-M03.1; mọi phát hiện tồn đọng từ SP-M03 (`F-53`, `F-57..F-62`) và phát hiện mới trong SP-M04 (`F-63`) được ghi nhận trung thực, tuyệt đối không tuyên bố đã khắc phục khi chưa có mã sửa và regression test.

---

## 1. Bảng Phát Hiện Tồn Đọng Từ SP-M03 (Chưa Sửa Trong SP-M04)

| Mã | Mô tả phát hiện | Vị trí tham chiếu | Tác động tới `enterprise_dq_v1` | Trạng thái | Hướng xử lý đề xuất |
|---|---|---|---|---|---|
| **F-53** | Expected total sensitivity tại sai số `-5%` (P1 missed `16.67%` > mục tiêu `5%`) và trường hợp single-source không lịch sử (`25%` tại `-20%`) | `dq_ew/expected_total.py:220-330` | Không ảnh hưởng trực tiếp 16 nhóm phi-ETA; đánh dấu **AFFECTED** với nhóm bài toán ETA khi `expected_total` lệch `-5%` | **OPEN (Backlog)** | Kết hợp `partition_progress` / `SOURCE_CONTROL_TOTAL` từ ETL thật |
| **F-57** | Cross-partition contamination khi payload thiếu `partition_key` ở chế độ cũ (`strict_batch_completion=false`) | `dq_ew/engine.py:371-383`, `dq_ew/batch_lifecycle.py` | Không ảnh hưởng `enterprise_dq_v1` (mọi kịch bản dùng khóa định danh tách biệt); **AFFECTED** nếu chạy legacy mode không truyền `partition_key` | **OPEN (Backlog)** | Bắt buộc hóa `partition_key` ở tầng collector nguồn khi chuyển sang `ACTIVE` |
| **F-58** | Future metadata acceptance nếu nguồn gửi `expected_total_observed_at` lệch đồng hồ dương nhẹ khi cờ `strict_batch_completion=false` | `dq_ew/eta_contracts.py`, `dq_ew/engine.py` | Không ảnh hưởng `enterprise_dq_v1` (có `DQ-13` kiểm tra `future_ts_count`); **AFFECTED** với nhánh legacy ETA | **OPEN (Backlog)** | Đồng bộ kiểm tra đồng hồ `clock_skew_max_sec` thống nhất giữa ETA và `DQ-13` |
| **F-59** | Retry có thể vượt `max_attempts` khi worker crash liên tiếp trước bước ghi nhận attempt sau khi đã gửi đi | `datamind_deploy/delivery_reliability.py:324-334` | **AFFECTED** đối với kịch bản crash liên tiếp nhiều lần trong `delivery_reliability` (trong `enterprise_dq_v1` transport bình thường không crash) | **OPEN (Backlog)** | Ghi trước `attempt_count + 1` ngay trong transaction `claim_next` (write-ahead attempt reservation) |
| **F-60** | Đường legacy trong `benchmarks/early_warning_v2_2` và `live_lab/scheduler.py` cũ chưa dùng `NotificationDeliveryOutbox` nên vẫn có chỗ giả định delivery | `benchmarks/early_warning_v2_2/runner.py:378` (đóng băng), `live_lab/scheduler.py` (đóng băng) | Không ảnh hưởng `enterprise_dq_v1` (đã chạy qua `NotificationDeliveryOutbox` thật); **AFFECTED** khi chạy `live_lab` standalone | **OPEN (Backlog)** | Tích hợp `NotificationDeliveryOutbox` vào `live_lab/scheduler.py` và `om_e2e_service.py` khi mở khóa UI/scheduler |
| **F-61** | Chỉ số P1 incident và actual delivery metric chưa tách hoàn toàn trong các báo cáo tổng hợp cũ (`v2.2`) | `benchmarks/early_warning_v2_2/runner.py` (đóng băng) | Đã tách rõ `L4 Incident` và `L7 Delivery Confirmation` trong `enterprise_dq_v1`; tồn đọng trên nhánh báo cáo cũ | **OPEN (Backlog)** | Giữ tách bạch chuẩn `L1..L8` cho mọi báo cáo từ SP-M05 trở đi |
| **F-62** | Parity check ở v2.3 kiểm tra 15 trường chính nhưng chưa bao phủ toàn bộ trường mở rộng `OperatorIncidentSummary` và `delivery_audit` | `benchmarks/early_warning_v2_3/parity.py` (đóng băng) | Đánh dấu **AFFECTED** nếu dùng parity v2.3 cho payload mở rộng SP-M04 | **OPEN (Backlog)** | Mở rộng bộ so khớp parity bao phủ đủ trường `OperatorIncidentSummary` và `L5..L8` ở sprint tích hợp |

---

## 2. Phát Hiện Mới Ghi Nhận Trong SP-M04

| Mã | Mô tả phát hiện mới | Vị trí tham chiếu | Tái hiện | Mức độ | Hướng xử lý đề xuất |
|---|---|---|---|---|---|
| **F-63** | `DQ_VOLUME` CUSUM trên chuỗi lịch sử ngắn giảm đơn điệu 7 ngày (`DQ-02-S004`) lấy `median` cả 7 ngày làm gốc nên làm loãng một nửa tín hiệu giảm → `FN=1` (128 templates) và `FN=30` (30 seeds holdout) | `dq_ew/dq_core_dimensions.py:165-172` | Chạy `benchmarks/enterprise_dq_v1/runner.py` → `DQ-02-S004` trả `PASS` | Trung bình | Tách nửa đầu cửa sổ lịch sử làm baseline tham chiếu cho CUSUM (hoặc kết hợp kiểm định xu hướng Mann-Kendall / slope ngắn) ở sprint cải tiến sau |
| **F-64** | `UC-03.O2` (chặn sinh monitor trước khi chủ sở hữu xác nhận Tier) và `SM-01.T1/T3` (tách trạng thái tường minh `NapBu` khỏi `SHADOW`) còn ở mức `PARTIAL` | `dq_ew/engine.py:218`, `live_lab/config_store.py` (đóng băng) | Đối chiếu `SPM04_REQUIREMENT_TRACEABILITY.md` | Trung bình | Triển khai khi mở khóa tầng quản trị cấu hình ở SP-M05 |
