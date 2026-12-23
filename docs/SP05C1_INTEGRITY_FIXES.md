# SP-05C.1 — Báo cáo Khắc phục Toàn vẹn Dữ liệu & Đồng bộ (F-27..F-31, F-26)

- **Repository:** `longnh59/ew_model`
- **Nhánh:** `feat/sp05c1-integrity-model-assessment`
- **Base commit:** `90e8dd0d0d36a6c9e161d8935e805d20d6629f18` (`feat/sp05c-data-integrity-operator-ux`)
- **Commit Giai đoạn A:** `7680151`
- **Phạm vi:** Không dựng OpenMetadata/Docker, không kết nối Datamind, không sửa thuật toán Detection/ML (`git diff 90e8dd0 -- dq_ew/` = 0 dòng), không tự chốt chính sách nghiệp vụ (Q-26, Q-59).

---

## 1. Khôi phục ma trận mã phát hiện (F-26 vs UX-01)

Trong báo cáo SP-05C trước đó, mã `F-26` bị dùng trùng cho hạng mục tái thiết kế UI 3 khu vực thay vì phát hiện gốc về tranh chấp lease outbox.

- **Sửa tại:** `docs/SP05C_FINDINGS_AND_FIXES.md`
- **Xử lý:** Khôi phục **`F-26`** về đúng phạm vi gốc (**Outbox Lease Concurrency** — liên kết trực tiếp với `F-28` tại SP-05C.1) và tách hạng mục tái thiết kế giao diện sang mã **`UX-01`**.

---

## 2. Chi tiết từng phát hiện (F-27 đến F-31)

### 2.1. F-27 — `reconcile_close_states()` đóng EW khi OM chưa đóng / mất kết nối

- **Vị trí mã trước sửa:** `datamind_deploy/om_e2e_service.py:1315-1406` (`close_incident`, `reconcile_close_states`).
- **Kịch bản tái hiện (TDD trước khi sửa):**
  1. Đo lại `PASS`, xác nhận đầy đủ downstream.
  2. Giả lập mất kết nối tới Fake OM trước khi `manual_close_incident` ghi nhận (`offline=True`).
  3. Gọi `close_incident(...)` rồi gọi `reconcile_close_states()`.
- **Kết quả trước sửa:** `close_incident` văng `ConnectionError` không kiểm soát hoặc ghi bản ghi pending, sau đó `reconcile_close_states()` đóng EW thành `"đã xử lý"` (`reconciled_count = 1`) trong khi OM vẫn là `"New"`.
- **Giải pháp đã triển khai (`datamind_deploy/om_e2e_service.py`):**
  - Bổ sung máy trạng thái rõ ràng cho hàng đợi đóng 2 pha (`close_reconcile_queue`): `pending`, `remote_confirmed`, `needs_reconcile`, `completed`, `aborted_remote_open`.
  - Khi OM mất kết nối trước bước ghi remote: giữ nguyên trạng thái EW (KHÔNG đóng EW), trả HTTP 503 có kiểm soát, ghi hàng đợi `needs_reconcile` và ghi audit thất bại.
  - Khi gọi `reconcile_close_states()`: **luôn đọc lại trạng thái thực tế từ OM trước khi chạm vào EW**. Nếu OM vẫn chưa `Resolved` (hoặc OM vẫn offline), giữ nguyên EW (`reconciled_count = 0`), đánh dấu `needs_reconcile`/`aborted_remote_open`. Chỉ khi đọc lại OM xác nhận `Resolved` (`remote_confirmed`) mới đóng EW và chuyển `completed`.
  - Mọi lần gọi lại `reconcile_close_states()` đều idempotent và ghi đầy đủ audit (`actor`, `action`, `before`, `after`).
- **Regression test:** `datamind_deploy/test_sp05c1_integrity_fixes.py::TestSP05C1IntegrityFixes::test_f27_close_readback_and_reconcile_when_om_offline_or_unclosed`.

---

### 2.2. F-28 (liên kết F-26 gốc) — Worker hết hạn lease ghi đè trạng thái của Worker mới

- **Vị trí mã trước sửa:** `datamind_deploy/om_offline_sync.py` (bảng `om_outbox` không có `lease_version`, các lệnh `UPDATE om_outbox SET state=... WHERE id=?` không kiểm tra quyền sở hữu lease hiện hành).
- **Kịch bản tái hiện (TDD trước khi sửa):**
  1. Mở 2 kết nối SQLite độc lập trên đĩa (`conn_a`, `conn_b`).
  2. Worker A nhận lease (`claimed_by='worker-A'`), chạy chậm vượt `lease_seconds`.
  3. Lease của A hết hạn; Worker B nhận lại cùng dòng outbox và gửi thành công (`sent`).
  4. Worker A tỉnh dậy với lỗi timeout muộn và ghi kết quả.
- **Kết quả trước sửa:** Worker A ghi đè `state='sent'` của Worker B thành `failed_retryable`, gây gửi trùng hoặc sai lệch trạng thái.
- **Giải pháp đã triển khai (`datamind_deploy/om_offline_sync.py`):**
  - Thêm cột fencing token `lease_version INTEGER NOT NULL DEFAULT 0` (kèm migration an toàn và rollback bảo toàn dữ liệu cho CSDL cũ).
  - Trong `_claim_batch`: tăng nguyên tử `lease_version = lease_version + 1` và trả về `(id, lease_version)` cho worker nhận lease.
  - Bổ sung `_owns_lease()` và `_fenced_update()` ràng buộc `WHERE id=? AND claimed_by=? AND lease_version=? AND state='in_progress'` trên **toàn bộ** nhánh chuyển trạng thái: `sent`, `reconciled`, `ignored_stale`, `failed_retryable`, `dead_letter`, cập nhật `write_attempts`, `release`, đối soát và phát thông báo.
  - Khi fencing check trả `rowcount == 0`, worker cũ lập tức hủy ghi và ghi audit `stale_lease_rejected`.
- **Regression test:** `datamind_deploy/test_sp05c1_integrity_fixes.py::TestSP05C1IntegrityFixes::test_f28_f26_outbox_fencing_token_blocks_stale_worker_with_two_connections`.

---

### 2.3. F-29 — Cho phép đóng bằng kết quả `PASS` cũ sau khi nguồn mất kết nối (HTTP 503)

- **Vị trí mã trước sửa:** `datamind_deploy/om_e2e_service.py` (chỉ kiểm tra xem đã từng có `PASS` hay chưa, không theo dõi trạng thái lần đo gần nhất và hạn hiệu lực bằng chứng).
- **Kịch bản tái hiện (TDD trước khi sửa):**
  1. Đo lại lần 1: nguồn trả `PASS`.
  2. Chuyển nguồn sang `source_disconnected` (đo lại lần 2 trả HTTP 503).
  3. Gửi yêu cầu đóng thông thường (`close_reason='đã sửa'`).
- **Kết quả trước sửa:** Hệ thống trả HTTP `200`, cho phép đóng sự cố dựa trên `PASS` cũ bất chấp lần đo gần nhất không xác minh được nguồn.
- **Giải pháp đã triển khai (`datamind_deploy/om_offline_sync.py`, `datamind_deploy/om_e2e_service.py`):**
  - Thêm tham số cấu hình `IncidentPolicy.evidence_max_age_ms` (hạn hiệu lực bằng chứng đo lại, không tự chốt cứng nghiệp vụ).
  - Thêm cột `last_measure_status` và `last_success_at_ms` trong bảng bền vững `incident_meta` (có migration).
  - Chặn đóng thông thường (`close_reason='đã sửa'`) trả HTTP `400` khi: (a) `last_measure_status != 'PASS'` (ví dụ `source_disconnected`, `FAIL`, `INSUFFICIENT_DATA`), hoặc (b) `PASS` gần nhất đã quá `evidence_max_age_ms`.
  - Vẫn cho phép ngoại lệ có duyệt theo chính sách (ví dụ `không xử lý` / `thay đổi có chủ đích` / `báo động giả` kèm lý do và quyền hợp lệ) với bản ghi audit đầy đủ.
- **Regression test:** `datamind_deploy/test_sp05c1_integrity_fixes.py::TestSP05C1IntegrityFixes::test_f29_blocks_normal_close_after_source_disconnected_or_stale_pass`.

---

### 2.4. F-30 — `sync_engine_incidents_to_om()` reset `event_version` về 1 và xóa `remeasurement_evidence`

- **Vị trí mã trước sửa:** `datamind_deploy/om_e2e_service.py:668-688` (mỗi lần gọi `sync_engine_incidents_to_om()` đều ghi đè lại `incident_meta` với `event_version=1` và `remeasurement_evidence=None`).
- **Kịch bản tái hiện (TDD trước khi sửa):**
  1. Tạo sự cố (`event_version=1`).
  2. Đo lại `PASS` (`event_version=2`, có `remeasurement_evidence`).
  3. Khởi động lại dịch vụ và gọi `sync_engine_incidents_to_om()` thêm nhiều lần.
- **Kết quả trước sửa:** `event_version` bị hạ ngược về `1` và toàn bộ bằng chứng đo lại bị xóa mất.
- **Giải pháp đã triển khai (`datamind_deploy/om_e2e_service.py`):**
  - Khi `corr_key` đã tồn tại trong `self.incident_meta`, bỏ qua việc ghi đè `event_version`, `original_evidence`, `remeasurement_evidence`, `last_measure_status`, `last_success_at_ms`.
  - Bảo toàn nguyên vẹn lịch sử và phiên bản sau restart toàn tiến trình và đồng bộ lặp lại nhiều lần.
- **Regression test:** `datamind_deploy/test_sp05c1_integrity_fixes.py::TestSP05C1IntegrityFixes::test_f30_repeated_sync_after_restart_preserves_version_and_remeasurement`.

---

### 2.5. F-31 — Fallback lấy nhầm bản ghi `result` của monitor khác khi `monitor_id` không khớp

- **Vị trí mã trước sửa:** `datamind_deploy/om_e2e_service.py:612-640` (khi truy vấn `result` theo `(incident_id, monitor_id)` rỗng, code fallback sang `SELECT ... WHERE incident_id=?` lấy bất kỳ monitor nào khác).
- **Kịch bản tái hiện (TDD trước khi sửa):**
  1. Tạo sự cố gắn `monitor_ids = ['LW06.raw.so_dinh_danh.null']`, nhưng trong bảng `result` chỉ có bản ghi thuộc `OTHER_MONITOR_WRONG` cùng `incident_id`.
  2. Gọi `sync_engine_incidents_to_om()`.
- **Kết quả trước sửa:** Hệ thống mượn nhầm kết quả của `OTHER_MONITOR_WRONG` để gắn làm bằng chứng gốc cho sự cố.
- **Giải pháp đã triển khai (`datamind_deploy/om_e2e_service.py`):**
  - Xóa hoàn toàn truy vấn fallback theo `incident_id` đơn lẻ.
  - Khi không tìm thấy bản ghi `result` khớp chính xác `monitor_id`: không tạo bằng chứng giả, không đẩy sai dữ liệu sang OM, đánh dấu trạng thái `needs_reconcile` và ghi sự kiện audit `missing_exact_monitor_result`.
- **Regression test:** `datamind_deploy/test_sp05c1_integrity_fixes.py::TestSP05C1IntegrityFixes::test_f31_no_cross_monitor_fallback_marks_needs_reconcile_and_audits`.

---

## 3. Tóm tắt TDD trước / sau sửa

| Mã | Vị trí | Trước sửa (`90e8dd0`) | Sau sửa (`7680151`) |
|---|---|---|---|
| **F-27** | `datamind_deploy/om_e2e_service.py:1315-1406` | FAIL (`ConnectionError` / đóng EW khi OM=New) | **PASS** (đọc lại OM, 5 trạng thái đóng, idempotent) |
| **F-28 / F-26** | `datamind_deploy/om_offline_sync.py` | ERROR (`KeyError: 'lease_version'`) | **PASS** (fencing token `lease_version` qua 2 SQLite connection) |
| **F-29** | `datamind_deploy/om_e2e_service.py`, `om_offline_sync.py` | FAIL (`200 != 400`, đóng bằng PASS cũ sau HTTP 503) | **PASS** (chặn đóng thường trả 400, cho phép ngoại lệ có audit) |
| **F-30** | `datamind_deploy/om_e2e_service.py:668-688` | FAIL (`event_version` reset `2 -> 1`, mất bằng chứng đo lại) | **PASS** (bảo toàn version + bằng chứng qua restart & sync lặp) |
| **F-31** | `datamind_deploy/om_e2e_service.py:612-640` | FAIL (mượn nhầm `OTHER_MONITOR_WRONG`) | **PASS** (không fallback chéo, đánh dấu `needs_reconcile` + audit) |
