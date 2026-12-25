# SP-18.3 — Báo cáo Kiểm thử & QA (Final Execution Integrity Fix)

- **Nhánh:** `fix/sp18-1-execution-correctness`
- **Base SHA:** `43fbcb37f50afb8f3c83a93f9a48da813e5b127a`
- **Phiên bản:** `SP-18.3`
- **Ghi chú:** Mục GitHub Actions run URL & bảng trạng thái 4 job sẽ được cập nhật chính xác sau khi run mới hoàn tất.

## 1. Bằng chứng RED → GREEN cho F-104 & F-105

Test suite: [test_sp18_3_execution_integrity.py](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_sp18_1/datamind_deploy/test_sp18_3_execution_integrity.py)

- **RED trước khi sửa (`43fbcb37`):** `Ran 13 tests in 7.189s — FAILED (failures=4, errors=8), RED_EXIT=1`.
  - `test_f105_01_missing_invalid_and_already_confirmed_step_id_http`: trả `HTTP 200` và tự động xác nhận `S1` khi thiếu `step_id`!
  - `test_f104_10_cancelled_run_cannot_be_reconciled_into_completed`: `cancel_plan_run` giữ nguyên `NEEDS_RECONCILE` thay vì `CANCELLED`!
  - `test_f105_03_owner_can_verify_after_ops_execution_and_iam_still_enforced`: trả `403` khi `Data Owner` xác minh kế hoạch!
  - Các bài `F-104` khác báo lỗi `TypeError` do `reconcile_run` chưa có hợp đồng theo từng `step_id`.
- **GREEN sau khi sửa (`SP-18.3`):** **13/13 PASS** (cùng hồi quy `SP-18.2` **14/14**, `SP-18.1` **7/7**, `SP-18` **4/4** — tổng **38/38 OK in 25.997s**).

| Nhóm | Ca kiểm thử bắt buộc | Kết quả |
|---|---|---|
| **F-104** | `External -> Manual -> Remeasure` (`0/3 -> 1/3 WAITING_MANUAL -> 3/3 COMPLETED`) | **PASS** |
| **F-104** | `External -> External -> Remeasure` (`EXT-A` → `EXT-B` → `S3`, mỗi job chạy đúng 1 lần) | **PASS** |
| **F-104** | `Reconcile success` (`EXECUTED`, `reconciled_by`, `reconciled_at`) | **PASS** |
| **F-104** | `Reconcile failed` (`FAILED`, dừng các bước sau ở `PENDING`) | **PASS** |
| **F-104** | `Reconcile unknown` (giữ `NEEDS_RECONCILE`, sau đó đối soát lại thành công) | **PASS** |
| **F-104** | `Duplicate reconcile` (`409 RECONCILE_STATE_CONFLICT`, không gọi lại reconciler) | **PASS** |
| **F-104** | `Concurrent reconcile` (`[200, 409]`, reconciler gọi đúng 1 lần) | **PASS** |
| **F-104** | `Restart before reconcile` (bền vững SQLite đĩa; nguồn demo còn lỗi → trung thực `FAILED 2/3`) | **PASS** |
| **F-104** | `Revision changed before reconcile` (`409 APPROVAL_INVALIDATED` → `BLOCKED`, reconciler không chạy) | **PASS** |
| **F-104** | `Cancelled run cannot be reconciled` (`CANCELLED` → `409 RUN_CANCELLED`) | **PASS** |
| **F-105** | HTTP thực tế thiếu/rỗng `step_id` (`400 MISSING_STEP_ID`), sai `step_id` (`409 INVALID_STEP_ID`), sớm (`409 MANUAL_STEP_NOT_AWAITING`), gửi lặp `S1` (`409 STEP_ALREADY_CONFIRMED`, `S2` vẫn `WAITING_MANUAL`, `S3` chưa chạy) | **PASS** |
| **F-105** | 2 phiên Ops/Admin đồng thời xác nhận `S1` (`[200, 409]`, chỉ `S1` xong, `S3` call count = `0`) | **PASS** |
| **F-105 / RBAC** | `Data Owner` xác minh sau khi Ops chạy (`200 VERIFIED`), `Manager` vẫn bị chặn `403` | **PASS** |

## 2. Siết chặt PostgreSQL 16 (`sp14_pg_backend.py`) & Playwright (`sp13_browser.py`)

- **PG16 (`sp14_pg_backend.py`):** Bỏ mọi assertion yếu dạng `status != PENDING`. Assert tường minh `status`, `progress_text`, `observed_for == "2026-12-23"`, `observed_value == 0.24`, `evidence_id` bắt đầu `EV-{inc_id}-REM-`, `run_id`, `incident_id`, `monitor_id`, `plan_id`. Bổ sung đầy đủ **F-104** (qua restart) và **F-105** trên PostgreSQL 16 thật.
- **Playwright (`sp13_browser.py`):** Bỏ hoàn toàn assertion `in ("COMPLETED", "FAILED", "UNVERIFIED")`. Tách 2 luồng xác định:
  - Flow 1 (dữ liệu còn lỗi): `WAITING_MANUAL 0/2` → xác nhận `S1` → **chính xác `FAILED 1/2`** (`Thất bại`), Owner bấm `verify` nhận HTTP **`400`**.
  - Flow 2 (dữ liệu phục hồi + job ngoài): `NEEDS_RECONCILE 0/3` → Ops `Đối soát S1` → **`WAITING_MANUAL 1/3`** → Ops xác nhận `S2` → **chính xác `COMPLETED 3/3`** → Owner bấm `verify` (sau khi đủ downstream) nhận HTTP **`200`** → **`VERIFIED` (`Đã xác minh`)**.

## 3. Bộ kiểm thử cục bộ & GitHub Actions

*(Sẽ cập nhật ngay khi 4 suite cục bộ, QA drill và 4 job GitHub Actions hoàn tất.)*
