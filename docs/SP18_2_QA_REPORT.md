# SP-18.2 — Báo cáo Kiểm thử & QA (Agent Execution Integrity & CI Recovery)

- **Nhánh:** `fix/sp18-1-execution-correctness`
- **Base SHA:** `dfbc8792b6bae86ab3ebf138ee544017326632e7`
- **Code HEAD SHA đã xác minh 4/4 CI GREEN:** `22bf5ae11ff427012a200c50f28fc2c73bb6ae87`
- **GitHub Actions Run:** [Run 51760149778 — SUCCESS (4/4 jobs)](https://github.com/longnh59/ew_model/actions/runs/51760149778)
- **Phiên bản:** `SP-18.2`

## 1. Bằng chứng RED → GREEN cho F-99..F-103

Test suite: [test_sp18_2_execution_integrity.py](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_sp18_1/datamind_deploy/test_sp18_2_execution_integrity.py)

| Mã lỗi | Trước sửa (`dfbc879` — RED) | Sau sửa (`SP-18.2` — GREEN) |
|---|---|---|
| **F-99** (`manual -> auto`, `auto -> manual -> auto`, `manual -> manual -> auto`, `manual -> fail`, restart, duplicate, concurrent, cancel, revision changed) | `FAILED (failures=8, errors=4)` trên toàn bộ 13 test: thiếu `progress_text`, `IndexError` mất bước `PENDING`, `COMPLETED` dù step 2 FAIL, `200 COMPLETED` dù revision đã đổi sang v2 DRAFT, `calls["n"] == 0`. | **9/9 PASS** — persist đủ `steps_result`, tự động resume bước sau, fencing token chống đồng thời/lặp, `FAILED`/`BLOCKED`/`CANCELLED` chính xác. |
| **F-100** (`observed_for` & cross-period trên SQLite 3 ngày) | **FAIL** — không có guard `CROSS_PERIOD_REMEASURE_REJECTED` và `EVIDENCE_PERIOD_MISMATCH`. | **PASS** — từ chối đo chéo kỳ `2026-12-23` vs `2026-12-24`; khớp `incident_id`/`monitor_id`/`plan_id`/`plan_version`/`run_id`/`observed_for`. |
| **F-101** (migration 005, PG16 live DDL/cursor & psycopg3 Docker) | **FAIL** — `sp14_pg_backend.py` tham chiếu sai tên `005_sp17_om_source_import_*.sql`; `SP17_PG_SCHEMA_SQL` thiếu `BOOLEAN` cho `ok`/`driver_installed`; `sp12_dq_collectors.py` gọi `con.execute()` thay vì `con.cursor()`; `sp14_pg_backend.py` chỉ `import psycopg2` trong container cài `psycopg` v3. | **PASS** — khớp 6/6 cặp migration `001..006`; sửa fixture IAM 4 vai, tách Metadata Store (`public`) & Live Source (`ew_pg16_src`); tương thích cả `psycopg` v3 (Docker) & `psycopg2` (host); regression test `test_f101_psycopg2_cursor_only_and_sp17_pg_boolean_ddl` **PASS**; job **`sp13-postgres` GREEN** trên PG16 thật! |
| **F-102** (UI selectors, Vietnamese labels, toast/Sources layout) | **FAIL** — `sp13_browser.py` dùng `get_by_text("PENDING_APPROVAL")` thay vì selector ổn định. | **PASS** — thêm `data-plan-id`/`data-plan-state`/`data-run-status`/`data-step-status`/`data-status`, progress `x/y`, toast góc trái dưới, bảng `/#/sources` gói gọn `1366x820`, nhãn `FAILED` trong Agent Runs hiển thị `✕ Thất bại`. |
| **F-103** (QA drill không hardcode `BLOCKED`/Docker) | **FAIL** — `qa_sp17_sp18_drill.py` chứa chuỗi hardcode `"Docker daemon stopped"` và ghi `BLOCKED` cứng cho LLM. | **PASS** — probe động PG16 (`find_spec` + `EW_PG16_TEST_DSN`) và LLM (`412 AI_NOT_CONFIGURED` -> `NOT_CONFIGURED`). |

## 2. Kết quả QA Drill 10 vai trò (`QA-SP18-1-677050`)

Chạy trực tiếp: `python datamind_deploy/qa_sp17_sp18_drill.py`

| Trạng thái | Số ca |
|---|---|
| **PASS** | **15** (gồm `QA-F99-01` resume `WAITING_MANUAL(0/2) -> FAILED(2/2)` thật và `QA-F100-01` `CROSS_PERIOD_REMEASURE_REJECTED`) |
| **FAIL** | **0** |
| **BLOCKED** | **1** (`QA-ENV-PG16` — probe động phát hiện thiếu driver `psycopg2/psycopg` và chưa đặt `EW_PG16_TEST_DSN` trên máy cục bộ Windows; đã kiểm chứng thật trên GitHub Actions `sp13-postgres`) |
| **NOT_CONFIGURED** | **1** (`QA-ENV-LLM` — probe động từ phản hồi HTTP `412 AI_NOT_CONFIGURED`, không có câu trả lời AI giả) |
| **NOT_RUN** | **0** |

## 3. Bộ kiểm thử cục bộ (`-W default`) & GitHub Actions (`Run 51760149778`)

### Kiểm thử cục bộ (Windows, Python 3.12.13)
- `dq_ew`: **82/82 PASS** (64.4s)
- `live_lab`: **63/63 PASS** (17.5s)
- `datamind_deploy`: **210/210 PASS** (131.1s, gồm **14/14** `test_sp18_2_execution_integrity` và **7/7** `test_sp18_1_execution_correctness`)
- `benchmarks`: **47/48 PASS** cục bộ — ca `test_02_holdout_manifest_disjoint_seeds_and_sha256_integrity` chỉ lệch do Git checkout trên Windows chuyển LF→CRLF trên `scenario_generator.py` (SHA-256 LF = `5dc9fbcca35e7ded216abc963108b783b0609b43d9b9038a0abeba06e9eb5dc3`, khớp hoàn toàn `holdout_manifest.json`; **PASS 48/48 trên Linux CI**).

### GitHub Actions — [Run 51760149778](https://github.com/longnh59/ew_model/actions/runs/51760149778) (`22bf5ae11ff427012a200c50f28fc2c73bb6ae87`)

| Job | Trạng thái | Kết quả | Thời gian (UTC) |
|---|---|---|---|
| `test (3.11)` | `completed` | **SUCCESS** | 09:06:11 → 09:10:05 |
| `test (3.13)` | `completed` | **SUCCESS** | 09:06:23 → 09:09:49 |
| `sp13-postgres` | `completed` | **SUCCESS** | 09:06:23 → 09:07:40 |
| `sp13-browser` | `completed` | **SUCCESS** | 09:06:13 → 09:06:35 |

### Bằng chứng trình duyệt Chrome thực (`1366x820`)
- [sp18_2_agent_progress.png](qa_sp17_sp18/evidence/screenshots/sp18_2_agent_progress.png) — tiến độ `x/y`, toast không đè nút `Hủy tác vụ`, bảng `/#/sources` vừa khung `1366x820`.
- [sp18_2_resumed_e2e.png](qa_sp17_sp18/evidence/screenshots/sp18_2_resumed_e2e.png) — kế hoạch `PLAN-30AD37` / `RUN-4CEC0376`: xác nhận `S1 manual_review` → tự động resume `S2 remeasure_monitor_period` sinh `EV-INC-003-REM-83AAD5` (`0.073 FAIL`), run tổng kết `FAILED` (không báo `COMPLETED` sai).
