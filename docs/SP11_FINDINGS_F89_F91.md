# SP-11 — Tổng Hợp Khắc Phục Các Phát Hiện Độc Lập F-89, F-90, F-91 (và Lỗi Phụ)

> **Nhánh:** `feat/sp11-om-server-readiness`  
> **Cơ sở thẩm định:** Kiểm định độc lập của ChatGPT trên nhánh `feat/sp10-runtime-model-qualification` (`0a83aa0619b60e299a618177b4d87d2fd0321623`)

---

## 1. Bảng đối chiếu Trước & Sau sửa (F-89..F-91)

| Mã | Mức độ | Vị trí gốc | Tái hiện TRƯỚC SP-11 (Phase 0) | Khắc phục & Bằng chứng SAU SP-11 | Trạng thái |
|---|---|---|---|---|---|
| **F-89** | **CRITICAL** | `datamind_deploy/sp07_config_and_scheduler.py:1602-1603`, `reconcile_pending_outbox`, `delivery_reliability.py`, `sp06_ops_worker.py` | **FAIL:** Kênh trả HTTP 503 -> Outbox=`RETRY_PENDING` nhưng `incident.notification_status='DELIVERED'` (do suy từ `drain["processed"] > 0`); `NotifierOutboxTransport(dry_run=True)` gán `state=DELIVERED` | Phân biệt đủ **9 trạng thái** (`QUEUED`, `SENDING`, `RETRY_PENDING`, `ACCEPTED`, `DELIVERED`, `FAILED`, `DLQ`, `DRY_RUN`, `SUPPRESSED`) qua `map_delivery_state_to_incident_status(rec)` đọc theo **đúng `delivery_id`** (`last_delivery_id`). `DRY_RUN` tuyệt đối không bao giờ là `DELIVERED`. `test_01_f89` **PASS** (HTTP 503, fallback email, `DRY_RUN`, batch 4 incident, `TIMEOUT_AFTER_ACCEPT`, `HTTP_400`, restart reconciliation) | **FIXED & VERIFIED** |
| **F-90** | **CRITICAL** | `datamind_deploy/sp07_config_and_scheduler.py:1677-1694` | **FAIL:** `MON-001` Tier 1: Ngày 1 `WARN -> P3`, Ngày 2 `FAIL` -> incident vẫn giữ nguyên `P3`, không cập nhật SLA, trả `{"deduplicated": True}` chặn thông báo chuyển cấp | Bổ sung chuyển cấp trên sự cố đang mở (`P3->P2`, `P3->P1`, `P2->P1`): nâng `priority`/`severity`, giữ **bất biến** `original_evidence_json`, lưu từng kỳ vào `occurrences_json` và lịch sử vào `escalation_history_json`, áp SLA chặt hơn theo chính sách, tạo notification chuyển cấp có `idempotency_key` riêng (`esc-{inc_id}-{old}-to-{new}-{period}`), không tự hạ ưu tiên khi nhận `WARN` sau `P1`, mở sự cố mới khi tái phát sau `RESOLVED`. `test_02_f90` **PASS** | **FIXED & VERIFIED** |
| **F-91** | **HIGH** | `datamind_deploy/sp10_recovery_verifier.py:115-137` & `om_spm05_service.py` (`remeasure_incident`, `close_incident`) | **FAIL:** Thiếu `partition_date` hoặc thiếu `watermark` vẫn trả `RECOVERED`, `can_manual_close=True`; `remeasure_incident` và `close_incident` chưa gọi trực tiếp `verify_incident_recovery` | Sửa **fail-closed** toàn diện (10 ca bắt buộc: thiếu partition, thiếu watermark, timestamp không hợp lệ, watermark cũ/bằng gốc, sai nguồn, sai partition, thiếu mẫu, downstream mở, quá hạn TTL cấu hình, phục hồi thật). Tích hợp trực tiếp `verify_incident_recovery(...)` vào cả `remeasure_incident` & `close_incident` (giữ `auto_closed=False`, `Q-59` và TTL chưa chốt). `test_03_f91` **PASS** | **FIXED & VERIFIED** |

---

## 2. Phát hiện phụ (Bonus Bugs) & Cập nhật test nền minh bạch

1. **Lỗi phụ `DQ-14` (`sp06_data_collector.py:655`):** Phát hiện khi chạy ma trận parity 16 nhóm DQ — `raw_customer_t01` (`segment_row_count`, tổng 350 dòng khi mất tỉnh Lào Cai) truyền `denominator=350` vào `dq_ew.Engine` (`min_denominator=500`) khiến trả `SKIP`. Đã sửa truyền `denominator=None` cho metric dạng đếm (sau khi đã kiểm tra `min_sample_size=30`).
2. **Lỗi phụ `fallback_channel=""` (`sp07_config_and_scheduler.py:397`):** Truyền rõ `fallback_channel=""` để tắt fallback bị ép về `"email"` do toán tử `or`. Đã sửa tôn trọng khóa cấu hình tường minh.
3. **Cập nhật 3 kiểm thử nền phản ánh hành vi lỗi cũ (minh bạch theo quy tắc kiểm định):**
   - `test_sp06_ux_ai_ops.py:309`: Trước đây dùng `NotifierOutboxTransport(dry_run=True)` và kiểm tra `state == DELIVERED` (chính là lỗi F-89!). Đã cập nhật kiểm tra `DRY_RUN` cho `dry_run=True` **và bổ sung ngay kiểm chứng gửi thật** (`FakeDeliveryTransport OK -> DELIVERED`).
   - `test_sp08_continuous_runtime.py:302,305`: Đổi nhánh replay sang transport OK thật để xác minh `DELIVERED` và truyền watermark mới hơn (`08:30 > 05:30`) khi mô phỏng nạp sạch bảng ở kịch bản 18.
   - `test_sp07_integrated_ops.py:75` & `sp06_data_collector.py:180,187`: Nâng độ phân giải watermark (`isoformat()` microsecond / mốc `03:45 > 03:30`) vì trước SP-11 test ghi cùng giây `updated_at` nên bị cổng fail-closed F-91 phát hiện là watermark không mới hơn.
