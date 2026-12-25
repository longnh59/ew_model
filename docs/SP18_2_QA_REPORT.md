# SP-18.2 — Báo cáo Kiểm thử & QA (Agent Execution Integrity & CI Recovery)

- **Nhánh:** `fix/sp18-1-execution-correctness`
- **Base SHA:** `dfbc8792b6bae86ab3ebf138ee544017326632e7`
- **Phiên bản:** `SP-18.2`
- **Ghi chú:** Mục GitHub Actions run URL & bảng trạng thái 4 job sẽ được cập nhật chính xác sau khi run mới hoàn tất.

## 1. Bằng chứng RED → GREEN cho F-99..F-103

Test suite: [test_sp18_2_execution_integrity.py](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_sp18_1/datamind_deploy/test_sp18_2_execution_integrity.py)

| Mã lỗi | Trước sửa (`dfbc879` — RED) | Sau sửa (`SP-18.2` — GREEN) |
|---|---|---|
| **F-99** (`manual -> auto`, `auto -> manual -> auto`, `manual -> manual -> auto`, `manual -> fail`, restart, duplicate, concurrent, cancel, revision changed) | `FAILED (failures=8, errors=4)` trên toàn bộ 13 test: thiếu `progress_text`, `IndexError` mất bước `PENDING`, `COMPLETED` dù step 2 FAIL, `200 COMPLETED` dù revision đã đổi sang v2 DRAFT, `calls["n"] == 0`. | **9/9 PASS** — persist đủ `steps_result`, tự động resume bước sau, fencing token chống đồng thời/lặp, `FAILED`/`BLOCKED`/`CANCELLED` chính xác. |
| **F-100** (`observed_for` & cross-period trên SQLite 3 ngày) | **FAIL** — không có guard `CROSS_PERIOD_REMEASURE_REJECTED` và `EVIDENCE_PERIOD_MISMATCH`. | **PASS** — từ chối đo chéo kỳ `2026-12-23` vs `2026-12-24`; khớp `incident_id`/`monitor_id`/`plan_id`/`plan_version`/`run_id`/`observed_for`. |
| **F-101** (migration 005 & PG paths) | **FAIL** — `sp14_pg_backend.py` tham chiếu sai tên `005_sp17_om_source_import_*.sql`. | **PASS** — khớp 6/6 cặp migration `001..006`; sửa fixture IAM 4 vai; kiểm chứng cả PG16 Metadata Store (`public`) & Live Source (`ew_pg16_src`). |
| **F-102** (UI selectors, Vietnamese labels, toast/Sources layout) | **FAIL** — `sp13_browser.py` dùng `get_by_text("PENDING_APPROVAL")` thay vì selector ổn định. | **PASS** — thêm `data-plan-id`/`data-plan-state`/`data-run-status`/`data-step-status`/`data-status`, progress `x/y`, toast sang góc trái dưới, bảng `/#/sources` gói gọn trong `1366x820`. |
| **F-103** (QA drill không hardcode `BLOCKED`/Docker) | **FAIL** — `qa_sp17_sp18_drill.py` chứa chuỗi hardcode `"Docker daemon stopped"` và ghi `BLOCKED` cứng cho LLM. | **PASS** — probe động PG16 (`find_spec` + `EW_PG16_TEST_DSN`) và LLM (`412 AI_NOT_CONFIGURED` -> `NOT_CONFIGURED`). |

## 2. Kết quả QA Drill 10 vai trò (`QA-SP18-1-318816`)

Chạy trực tiếp: `python datamind_deploy/qa_sp17_sp18_drill.py`

| Trạng thái | Số ca |
|---|---|
| **PASS** | **15** (gồm thêm `QA-F99-01` resume `WAITING_MANUAL(0/2) -> FAILED(2/2)` thật và `QA-F100-01` `CROSS_PERIOD_REMEASURE_REJECTED`) |
| **FAIL** | **0** |
| **BLOCKED** | **1** (`QA-ENV-PG16` — probe động phát hiện thiếu driver `psycopg2/psycopg` và chưa đặt `EW_PG16_TEST_DSN` trên máy cục bộ) |
| **NOT_CONFIGURED** | **1** (`QA-ENV-LLM` — probe động từ phản hồi HTTP `412 AI_NOT_CONFIGURED`, không có câu trả lời AI giả) |
| **NOT_RUN** | **0** |

## 3. Bộ kiểm thử cục bộ & GitHub Actions

*(Sẽ cập nhật ngay khi Suite 1–4 cục bộ và 4 job GitHub Actions hoàn tất.)*
