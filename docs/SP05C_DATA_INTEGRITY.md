# SP-05C · Đặc tả Toàn vẹn Dữ liệu (Data Integrity)

## 1. Hợp đồng Trạng thái duy nhất SP-01 (`F-18`)

Toàn bộ luồng đồng bộ dùng chung hàm `om_offline_sync.map_ew_status_to_om(ew_status)` (`datamind_deploy/om_offline_sync.py:42-55`):

| Trạng thái EW Engine | Ánh xạ sang OpenMetadata | Quy tắc bảo đảm |
|---|---|---|
| `FAIL` / `FAILED` | `"Failed"` | Đẩy sang OM qua Outbox; không mất P1. |
| `PASS` / `SUCCESS` | `"Success"` | Chỉ đẩy khi EW Engine đánh giá thực sự đạt; không bao giờ suy diễn `Success` khi thiếu dữ liệu hoặc mất nguồn. |
| `WARN`, `SKIP`, `SHADOW`, `MISSING`, `UNKNOWN`, rỗng/`None` | `None` *(giữ cục bộ)* | Tuyệt đối không biến `WARN` thành `Failed` ngoài chính sách và không biến `SKIP`/`MISSING` thành `Success`. |

## 2. Cô lập 3 khối Bằng chứng theo `result_id` & Kỳ (`F-19`)

Mỗi sự cố trong `om_workspace_incident_meta` khóa chặt ba đối tượng tách biệt hoàn toàn:
1. **`original_evidence` (Bất biến):** Gắn đúng `original_result_id` (`result.rowid` mở sự cố) và `threshold` snapshot (`observed`, `expected`, `threshold`, `lo`, `hi`, `operator`, `period`, `event_version=1`) tại thời điểm phát hiện. Các kỳ mới hơn (ví dụ `2026-12-07 PASS 0.021`) **không bao giờ** ghi đè vào sự cố cũ (`2026-11-30 FAIL 0.073`).
2. **`remeasurement_evidence` (Cùng kỳ sự cố):** `None` khi chưa đo lại cho kỳ đó; chỉ cập nhật khi người trực chạy đo lại cho chính sự cố này (với `result_id` mới và `event_version` tăng).
3. **`current_health` (Sức khỏe mới nhất của monitor):** Tính độc lập từ dòng `result` mới nhất theo `observed_for DESC, rowid DESC`, hiển thị rõ kỳ mới nhất để người vận hành phân biệt sự cố quá khứ với tình trạng hiện tại.

## 3. Nhất quán Đóng 2 Pha & Đối soát EW ↔ OM (`F-17`, `F-25`)

- **Validate trước mọi mutation (`om_e2e_service.py:797-839`):** Kiểm tra đồng thời `close_reason in ew_engine.CLOSE_REASONS`, `verification_note` không rỗng, trạng thái EW/OM chưa đóng, kết quả đo lại đã `Success`, và đủ `verified_downstream_ids` trước khi ghi bất kỳ bảng nào. Mọi lần từ chối đều ghi audit `outcome="rejected_validation"`.
- **Reconciliation khi lỗi giữa 2 pha (`om_e2e_service.py:842-923`):** Ghi trước bản ghi `om_close_reconcile_queue` (`state='pending'`). Nếu lỗi xảy ra sau khi đóng OM nhưng trước khi đóng EW Engine, đánh dấu `needs_reconcile`, ghi audit, và `reconcile_close_states()` tự động đồng bộ lại EW Engine hết split-brain.

## 4. Nguồn dữ liệu giả lập độc lập & Không rơi về monitor khác (`F-20`, `F-22`, `F-23`)

- **Nguồn độc lập (`om_sim_source_state`):** Mặc định mọi sự cố mới có trạng thái nguồn `'unfixed_still_fail'`. Nhấn đo lại đọc trạng thái thật từ `om_sim_source_state` và đẩy qua `dq_ew.engine.Engine` (hỗ trợ 6 trạng thái: chưa sửa vẫn FAIL, sửa một phần vẫn FAIL, sửa hoàn toàn PASS, mất kết nối HTTP 503, không đủ dữ liệu HTTP 422, phát sinh lỗi mới nặng hơn).
- **Không fallback monitor khác (`F-22`):** `remeasure_incident()` chỉ nhận đúng `monitor_id == meta["monitor_id"]`; nếu vắng mặt trả `HTTP 422` và ghi audit `failed_monitor_missing`.
- **Timestamp nghiêm ngặt (`F-23`):** `_iso_to_ms()` ném `ValueError` với chuỗi rỗng/lỗi/ngoài dải 13 chữ số, tuyệt đối không thay bằng `time.time()`.

## 5. Khóa tài sản bằng `asset_id`/FQN & Audit lọc theo quyền (`F-21`, `F-24`)

- Khóa danh mục và nguồn bằng `asset_id` UUID + `fqn` đầy đủ: hỗ trợ cùng tên bảng ở nhiều schema (`dwh.public.raw_giao_dich`, `dwh.archive.raw_giao_dich`), 2 database cùng tên bảng (`dwh_reporting.public.raw_giao_dich`), và đổi tên bảng giữ nguyên UUID.
- `get_audit_timeline()` và `get_integration_monitoring()` lọc chặt theo `PolicyAuthorizer`: tài khoản ngoài phạm vi domain không thể đọc `outbox`, `connectors`, `reconcile_log` hay `governance_audit` của domain khác.
