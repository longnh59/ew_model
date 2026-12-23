# SP-05B · Hướng dẫn Chạy Demo Offline & Vận hành Operator Workspace

## 1. Khởi động Demo Offline (không cần OpenMetadata, không cần Docker, không cần Internet)

Từ thư mục gốc repo (trên nhánh `feat/sp05b-om-integration-hardening`):

```powershell
cd datamind_deploy
python om_workspace_server.py --host 127.0.0.1 --port 8796
```

Mở trình duyệt tại `http://127.0.0.1:8796/`. Khi khởi động, máy chủ sẽ tự động:
1. Khởi tạo `dq_ew.engine.Engine` thật với SQLite tạm (`ew_engine.db`) và chạy 4 kịch bản phát hiện thật (`null_rate` đột biến 7.3%, `hours_since_last_load` 9.5h, `duplicate_count` 42, và lỗi `job_status` lan truyền theo lineage `raw_giao_dich → stg_giao_dich → mart_bao_cao_ngay`).
2. Đồng bộ 4 sự cố gốc thật qua `om_outbox` sang `FakeOMTransport` (`om_integration.db`).
3. Cung cấp API động `/api/v1/*` và 9 màn hình vận hành.

## 2. Hướng dẫn thao tác 9 màn hình cho Người trực

1. **Chọn phiên đăng nhập (góc trên bên phải):**
   - `Chuyên viên trực DWH 01 (operator)` hoặc `Data Steward DWH 02 (steward)`: thuộc nhóm `DWH Operations`, có quyền trên domain `core_dwh` và `analytics`.
   - `Kiểm toán ngoài phạm vi`, `Tài khoản đã thu hồi quyền`, `Chủ bảng chưa cấp role/policy`: dùng để kiểm chứng cơ chế **HTTP 403** (kể cả khi bấm nút thử mở URL trực tiếp `EW-INC-001`).
2. **`Team Queue` & `My Tasks`:** Xem danh sách sự cố theo phạm vi quyền, chọn 1 sự cố để mở chi tiết.
3. **`Incident Detail`:** Kiểm tra mã bảng ổn định (`asset_id`), OM Incident/Task ID, danh sách owner (chỉ để tham khảo, không cấp quyền) và trạng thái chính sách `Q-26` / `Q-59`.
4. **`Evidence & History`:** Xem lịch sử đánh giá thật từ EW Engine và các bản ghi `TestCaseResult` đã đồng bộ sang OM (chỉ số tổng hợp, không có dòng dữ liệu thô).
5. **`Lineage Impact`:** Xem danh sách bảng downstream và mã sự cố con đã được EW Engine tương quan (`parent_id`).
6. **`AI Diagnostic`:** Bấm **Chạy AI đề xuất (Mock LLM)** hoặc **Kiểm thử chế độ Mất LLM (Fallback)**. Kiểm chứng AI luôn tách rõ `Facts`, `Hypotheses`, `Missing Evidence`, `Verification Steps` và khóa cứng `SQL = 0`, không tự khẳng định nguyên nhân gốc.
7. **`Assignment`:** Bấm **Nhận việc về tôi** hoặc giao cho User/Team khác. Thử giao cho tài khoản kiểm toán ngoài phạm vi để xác nhận backend từ chối **HTTP 403**.
8. **`Verification & Closure`:**
   - Thử bấm đóng trước khi đo lại → backend từ chối **HTTP 400**.
   - Bấm **Chạy đo lại trên EW Engine thật** (xác nhận hộp thoại) → EW Engine đánh giá `PASS` → OM cập nhật `TestCaseResult = Success`, nhưng sự cố **vẫn mở** theo `Q-59`.
   - Đánh dấu đủ các ô xác minh downstream, nhập ghi chú và bấm **Xác nhận đóng sự cố thủ công** → sự cố chuyển `Resolved` trên cả Fake OM và EW Engine thật.
9. **`Audit Timeline`:** Kiểm tra toàn bộ nhật ký `om_governance_audit` (actor, action, asset, timestamp, trạng thái trước → sau) và `om_reconcile_log`.

## 3. Lệnh chạy lại toàn bộ bộ kiểm thử cục bộ

```powershell
cd dq_ew; python -W default -m unittest test_doc test_extensions -v
cd ..\live_lab; python -W default -m unittest test_flow test_config_api test_ai_ops test_multi_db_domains test_asset_spec test_improvements -v
cd ..\datamind_deploy; python -W default -m unittest test_datamind test_sp02_iam_catalog test_sp03_integration_sync test_sp04_sp05_ai_prototype test_sp05b_sync_hardening test_sp05b_iam_governance test_sp05b_ai_diagnostics test_sp05b_e2e_workspace -v
```
