# SP-M02 — Khắc phục Lỗi Tích hợp Sự kiện (F-40 & F-41)

- **Commit triển khai:** `a172e1a` (`fix(spm02-agent5): separate 7 integration event types and detect EW-vs-OM workflow conflicts (F-40, F-41)`)
- **Tệp thay đổi:**
  - `datamind_deploy/om_offline_sync.py`
  - `datamind_deploy/om_e2e_service.py`
  - `datamind_deploy/test_spm02_integration_events.py` (3 bộ kiểm thử hồi quy mới)

---

## 1. Phân loại 7 Loại Sự kiện Tích hợp Tường minh

Định nghĩa tại `datamind_deploy/om_offline_sync.py:42`:

```python
INTEGRATION_EVENT_TYPES = (
    "MeasurementRecorded",
    "MeasurementUnavailable",
    "PriorityChanged",
    "DownstreamChanged",
    "IncidentAcknowledged",
    "IncidentAssigned",
    "IncidentClosed",
)
```

- Bảng `outbox` bổ sung cột `event_type TEXT NOT NULL DEFAULT 'MeasurementRecorded'` kèm migration an toàn cho CSDL SQLite cũ.
- Tuyến gửi `TestCaseResult` chỉ phục vụ `MeasurementRecorded`.
- Các sự kiện metadata (`PriorityChanged`, `DownstreamChanged`) đi qua `enqueue_metadata_event()` (`datamind_deploy/om_offline_sync.py:945`) và được worker gửi qua `FakeOMTransport.patch_incident_metadata()` (`datamind_deploy/om_offline_sync.py:718`) — **tuyệt đối không** tạo `TestCaseResult` mới và không ghi đè trạng thái phép đo gần nhất.

---

## 2. F-40 — Ngăn Tạo `TestCaseResult=Failed` Khi Đổi Priority Lúc Nguồn Mất Kết nối

- **Vị trí lỗi gốc:** `datamind_deploy/om_e2e_service.py` (luồng `sync_engine_incidents_to_om()` trước SP-M02).
- **Kịch bản tái hiện (TDD trước khi sửa):**
  1. Đo lại bảng đạt `PASS` $\rightarrow$ OpenMetadata giữ trạng thái `Success`.
  2. Nguồn mất kết nối (`HTTP 503` / `MeasurementUnavailable`).
  3. Độ ưu tiên sự cố thay đổi (`P3 -> P2 -> P1`) trong EW.
  4. Chạy `sync_engine_incidents_to_om()` và `process_outbox_once()`.
- **Kết quả trước sửa:** Assertion thất bại `'Failed' != 'Success'` — OpenMetadata bị ghi đè thành `Failed` và phát sinh thêm `TestCaseResult` giả dù không hề có phép đo mới hợp lệ.
- **Giải pháp:**
  - Khi `corr_key` đã tồn tại trong `incident_meta` và chỉ thay đổi `priority` hoặc `downstream_count`, hệ thống chỉ xếp hàng sự kiện `PriorityChanged` / `DownstreamChanged` qua `enqueue_metadata_event()`.
  - `FakeOMTransport.patch_incident_metadata()` chỉ cập nhật trường metadata của task/incident trên OM, giữ nguyên `last_result_status = "Success"`, không tăng số lượng `TestCaseResult`, không reset `event_version` và không mất `remeasurement_evidence`.
- **Kết quả sau sửa:** OM giữ nguyên `Success`, số lượng `TestCaseResult` không tăng, priority trên OM cập nhật đúng `P1`, 0 thông báo trùng.
- **Regression test:** `test_01_f40_priority_change_during_source_disconnect_never_creates_failed_test_result` (`datamind_deploy/test_spm02_integration_events.py`).

---

## 3. F-41 — Thiết lập Source of Truth & Phát hiện Xung đột Quy trình EW vs OM

- **Vị trí lỗi gốc:** `datamind_deploy/om_e2e_service.py:703` (`sync_engine_incidents_to_om()`).
- **Kịch bản tái hiện (TDD trước khi sửa):**
  1. Tạo sự cố và đồng bộ sang OM (trạng thái OM = `New`).
  2. Đóng sự cố trực tiếp trong DB EW (`status = 'đã xử lý'`) không đi qua workflow OM.
  3. Gọi `sync_engine_incidents_to_om()` và xử lý hàng đợi.
- **Kết quả trước sửa:** Worker báo `sent = 1` thành công nhưng OM vẫn giữ trạng thái `New` và có `0` bản ghi xung đột (`om_workflow_conflicts` chưa tồn tại).
- **Giải pháp:**
  - Thiết lập hợp đồng `workflow_source_of_truth = "openmetadata"` (`datamind_deploy/om_e2e_service.py:392`):
    - **EW sở hữu:** kết quả đo (`MeasurementRecorded`, `MeasurementUnavailable`) và bằng chứng gốc/đo lại.
    - **OM sở hữu (Integrated Mode):** vòng đời xử lý sự cố (`New`, `Ack`, `Assigned`, `Resolved`).
  - Tạo bảng bền vững `om_workflow_conflicts` (`datamind_deploy/om_e2e_service.py:348`) và phương thức truy vấn `list_workflow_conflicts()` (`datamind_deploy/om_e2e_service.py:692`).
  - Khi đồng bộ phát hiện EW đã đóng nhưng OM chưa `Resolved`, hệ thống:
    1. **Không** gửi gói giả đóng và **không** đánh dấu đồng bộ thành công.
    2. Chuyển trạng thái đồng bộ sang `needs_reconcile` (`reconcile_status = 'workflow_conflict'`).
    3. Ghi nhận đầy đủ bản ghi xung đột (bền vững qua restart) kèm bản ghi audit cho actor/hệ thống.
- **Kết quả sau sửa:** Phát hiện ngay `workflow_conflict`, `sent = 0` cho sự kiện đóng trái thẩm quyền, xung đột còn nguyên sau khi đóng/mở lại kết nối SQLite.
- **Regression tests:**
  - `test_02_f41_direct_ew_close_records_workflow_conflict_and_never_falsely_reports_synced_success`
  - `test_03_f40_f41_explicit_event_types_and_om_retry_timeout_without_losing_evidence` (bao gồm retry/timeout khi gửi metadata, giữ nguyên evidence, 0 notification trùng).
