# SP-18.2 — Kiến trúc Toàn vẹn Thực thi Agent (Execution Integrity)

- **Nhánh:** `fix/sp18-1-execution-correctness`
- **Base SHA:** `dfbc8792b6bae86ab3ebf138ee544017326632e7`
- **Phiên bản runtime:** `SP-18.2`

## 1. F-99 — Persist tiến độ từng bước & Tự động Resume sau bước thủ công

### Vấn đề trước SP-18.2
- `sp18_ai_plans_and_executor.py` chỉ ghi các bước đã duyệt qua, nên khi dừng ở bước `manual_review` các bước phía sau bị mất khỏi `steps_result`.
- Khi gọi `confirm_manual_step`, hàm đổi thẳng trạng thái run sang `COMPLETED` dù chỉ có `1/2` bước và **chưa đo lại**.
- Không kiểm tra lại `revision`/`canonical_hash`/quyền sống khi resume, dễ xảy ra xác nhận lặp hoặc đồng thời.

### Giải pháp SP-18.2 ([sp18_ai_plans_and_executor.py](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_sp18_1/datamind_deploy/sp18_ai_plans_and_executor.py))
- **`_init_pending_steps(plan)`:** Khởi tạo toàn bộ các bước ngay từ đầu với `status="PENDING"`, `step_id="S1"..`, `step_index`, `detail="Chưa thực hiện"`.
- **Checkpoint từng bước:** Sau mỗi bước hoàn tất (và trước khi dừng tại `AWAITING_MANUAL_CONFIRMATION`), persist `steps_result_json` và `evidence_json` (`total_steps`, `completed_steps`, `pending_steps`, `progress_text`, `waiting_step_id`).
- **`_execute_steps_loop(...)`:**
  - Bỏ qua tuyệt đối mọi bước đã ở `{"EXECUTED", "MANUAL_CONFIRMED", "PRECHECK_OK"}` (không bao giờ chạy lặp bước đã xong).
  - Chạy guard F-96 (`_validate_run_authorization_and_approval`) trước **mỗi bước**.
- **`_aggregate_run_status(mode, results, expected_step_count)`:** Chỉ trả `COMPLETED` khi `len(results) == expected_step_count > 0` **và** toàn bộ các bước đều ở tập hoàn tất (không còn `PENDING` hay `AWAITING_MANUAL_CONFIRMATION`).
- **`confirm_manual_step(...)`:**
  - Kiểm tra lại F-96 (revision/hash/IAM/incident); nếu bị sửa sang v2 DRAFT thì chuyển `WAITING_MANUAL -> BLOCKED` và trả `409 APPROVAL_INVALIDATED`.
  - Chiếm quyền resume nguyên tử bằng SQL fencing: `WHERE run_id=? AND status='WAITING_MANUAL' AND fencing_token=?` -> chống xác nhận lặp và race condition đồng thời (`409 MANUAL_CONFIRM_CONFLICT`).
  - Sau khi đánh dấu `MANUAL_CONFIRMED` (kèm `confirmed_by`, `confirmed_at`), tự động resume các bước `PENDING` còn lại.

## 2. F-100 — Thống nhất `observed_for` & Chặn đo lại chéo kỳ

- `_run_remeasure_internal` nhận `requested_observed_for`; nếu khác kỳ sự cố (`orig_ev.observed_for`), **từ chối rõ ràng** với HTTP `400`, `error_code="CROSS_PERIOD_REMEASURE_REJECTED"`, ghi audit, không sinh `evidence_id` giả.
- Mọi bằng chứng đo lại luôn gắn đủ `incident_id`, `monitor_id`, `observed_for`, `partition_date`, `plan_id`, `plan_version`, `run_id`, `measured_at`.
- `transition_action_plan(..., "verify")` và `close_incident(...)` đều kiểm tra khớp `incident_id`, `monitor_id` và `observed_for` (`EVIDENCE_PERIOD_MISMATCH`), giữ nguyên các chốt chặn F-98 (`STALE_PRE_PLAN_EVIDENCE`, `EVIDENCE_PLAN_MISMATCH`, `DOWNSTREAM_UNRESOLVED`).
- Đã kiểm chứng trên SQLite runtime 3 ngày (`2026-12-23`: 24% NULL FAIL, `2026-12-24`: 2% NULL PASS, `2026-12-25`: 10% NULL FAIL).

## 3. F-101 — Phân tách PostgreSQL Metadata Store & Live Data Source

- Sửa đúng tên migration SP-17: `005_sp17_om_source_mapping_up.sql` / `005_sp17_om_source_mapping_down.sql`.
- Trong [sp14_pg_backend.py](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_sp18_1/datamind_deploy/sp14_pg_backend.py), xây dựng fixture IAM 4 vai (`admin.sys@corp.local`, `de.bank@corp.local`, `owner.bank@corp.local`, `ops.core@corp.local`) qua REST/OIDC loopback.
- Tách bạch rõ trên PostgreSQL 16 CI (`sp13-postgres`):
  - **Metadata Store:** schema `public` (migration `005`/`006` UP → DOWN → UP, F-96, F-99 restart resume, F-100 cross-period rejection).
  - **Live Data Source:** schema `ew_pg16_src` bảng `orders_live` (`test_db_connection(live_access=True)` → `VERIFIED_REMOTE` + `LIVE_DB_CONNECTION`, `discover_db_connection(live_access=True)` → tìm đúng bảng/cột).
