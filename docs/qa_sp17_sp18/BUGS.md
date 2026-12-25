# Danh sách lỗi & Trạng thái khắc phục (SP-18.1)

| Mã | Mức độ | Mô tả | Trạng thái | Bằng chứng |
|---|---|---|---|---|
| **F-96** | CRITICAL | Worker có thể lấy revision mới chưa duyệt (`V2 DRAFT`) hoặc chạy tiếp khi actor bị thu hồi quyền. | **FIXED** | `sp18_ai_plans_and_executor.py` (`_validate_run_authorization_and_approval` tại claim, start và trước từng bước); `test_f96_*` + `QA-F96-01` **PASS** |
| **F-97** | CRITICAL | `REAL_EXECUTION` báo `COMPLETED` dù chưa đo lại thật, đo FAIL hoặc còn bước thủ công chưa xác nhận. | **FIXED** | Phân biệt `PRECHECK_OK`/`EXECUTED`/`FAILED`/`BLOCKED`/`UNVERIFIED`/`NEEDS_RECONCILE`/`AWAITING_MANUAL_CONFIRMATION`, `create_isolated_derived_partition_job`, `confirm-manual`, `retry`; `test_f97_*` + `QA-F97-01/02` **PASS** |
| **F-98** | HIGH | Bằng chứng PASS sinh trước khi tạo/duyệt kế hoạch vẫn chuyển được `SIMULATED -> VERIFIED`. | **FIXED** | `om_spm05_service.py` lưu `approved_at`, `verified_evidence_id`, chặn `STALE_PRE_PLAN_EVIDENCE`, `EVIDENCE_PLAN_MISMATCH`, `DOWNSTREAM_UNRESOLVED`; `test_f98_*` + `QA-F98-01` **PASS** |
| **BUG-SP18-1-TRANS** | HIGH | `UnboundLocalError: approved_at_ts` ở các nhánh `submit`/`reject` của `transition_action_plan`. | **FIXED** | Khởi tạo `approved_at_ts = rev.get("approved_at") if rev else None` trước nhánh `if action == ...`; `test_sp18_ai_action_plans` + `test_spm05_journeys` **PASS** |
| **BUG-AI-DUP** | MEDIUM | Ngữ cảnh bằng chứng không khử trùng lặp có thể lặp dòng bằng chứng (phản hồi từ ảnh `live_lab`). | **FIXED (Workspace)** | Khử trùng lặp `observed_facts` (`sp12a_personal_ai_service.py`) và `evidence_ids`/`unverified_downstreams` (`sp18_ai_plans_and_executor.py`) |
| **QA-ENV-PG16** | INFO | Kiểm thử PostgreSQL 16 live trên máy Windows cục bộ. | **BLOCKED (Local)** | Docker daemon đang tắt, chưa cài `psycopg2`. Đã bổ sung `test_sp17_sp18_pg16_migrations_and_e2e` chạy trên CI job `sp13-postgres`. |
| **QA-ENV-LLM** | INFO | Inference LLM thương mại thật. | **BLOCKED (Local)** | Không có API key cục bộ; hệ thống trả `412 AI_NOT_CONFIGURED`, không tự sinh câu trả lời giả. |
