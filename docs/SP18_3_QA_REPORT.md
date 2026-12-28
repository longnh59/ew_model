# SP-18.3 — Báo cáo Kiểm thử & QA (Final Execution Integrity Fix + Hotfix F-106/F-107)

- **Nhánh:** `fix/sp18-1-execution-correctness`
- **Base SHA SP-18.3:** `43fbcb37f50afb8f3c83a93f9a48da813e5b127a`
- **Base SHA Hotfix F-106/F-107:** `8dceb591e16f096856ce73148ad7056ab69ea1fc`
- **Code SHA đã kiểm chứng CI 4/4 GREEN:** `417dc6a0dd70a6bbd077268264209b0c7fe73ddb`
- **GitHub Actions Run:** [Run 52208431530](https://github.com/longnh59/ew_model/actions/runs/52208431530) — **4/4 job `completed / success`**
- **Phiên bản:** `SP-18.3`

> **Đính chính F-107 (trung thực):** Trong báo cáo trước (`8dceb59`), `.github/workflows/ci.yml` dòng 35 bị thiếu module `test_sp18_3_execution_integrity` nên CI trước đó thực tế chỉ chạy **`403` test** mỗi phiên bản Python (không phải `416`). Lỗ hổng này đã được sửa bằng `unittest discover -s . -p "test_*.py"` kèm test guard `test_f107_ci_workflow_covers_all_unit_test_modules_and_excludes_env_tests` và báo cáo annotation số test thực tế trực tiếp từ CI.

## 1. Bằng chứng RED → GREEN cho F-104, F-105, F-106 & F-107

Test suite: [test_sp18_3_execution_integrity.py](../datamind_deploy/test_sp18_3_execution_integrity.py)

### 1.1 F-104 & F-105 (`43fbcb37` → `8dceb591`)
- **RED trước sửa:** `Ran 13 tests in 7.189s — FAILED (failures=4, errors=8), RED_EXIT=1`.
- **GREEN sau sửa:** **13/13 PASS** (F-104: 10/10 ca bắt buộc; F-105: 3/3 ca HTTP + đồng thời 2 phiên + Owner verify RBAC).

### 1.2 F-106 & F-107 (`8dceb591` → `417dc6a0`)
- **RED trước sửa:** `Ran 22 tests in 11.237s — FAILED (failures=8)`.
  - `test_f106_01`..`test_f106_05`, `test_f106_07`, `test_f106_08` đều **FAIL**: khi `S2` `TimeoutError` không nhận ID, `reconcile_run` fallback sang `run_data["external_job_id"]` của `S1` (`EXT-HTTP-A`), trả sai `HTTP 200 COMPLETED 2/2`!
  - `test_f107_ci_workflow_covers_all_unit_test_modules_and_excludes_env_tests` **FAIL**: `Thiếu module test trong CI (datamind_deploy): ['test_sp18_3_execution_integrity']`.
- **GREEN sau sửa:** **22/22 OK in 11.559s** (0 failure, 0 error).

| Nhóm | Ca kiểm thử bắt buộc | Kết quả |
|---|---|---|
| **F-104** | 10 ca bắt buộc (`External->Manual->Remeasure`, `External->External->Remeasure`, success/failed/unknown, duplicate, concurrent, restart, revision changed, cancelled) | **PASS (10/10)** |
| **F-105** | HTTP missing/blank/invalid/already-confirmed `step_id`, concurrent 2 phiên Ops/Admin, Owner verify RBAC | **PASS (3/3)** |
| **F-106 #1** | S1 thành công (`EXT-A`), S2 `TimeoutError` không nhận ID → chặn `409 MISSING_EXTERNAL_JOB_ID`, giữ `NEEDS_RECONCILE (1/2)`, S1 bất biến | **PASS** |
| **F-106 #2** | Hai bước cùng `job_code` khác `step_id` (nhánh thiếu ID bị chặn; nhánh đủ ID riêng đạt `COMPLETED 2/2`) | **PASS** |
| **F-106 #3** | Hai bước khác `job_code` (`JOB_F106_ALPHA` vs `JOB_F106_BETA`) → `reconciler_beta` gọi `0` lần | **PASS** |
| **F-106 #4** | Restart SQLite trên đĩa trước khi đối soát S2 → bảo toàn cô lập & bằng chứng S1 | **PASS** |
| **F-106 #5** | Legacy `run.external_job_id` hoặc S2 trùng ID S1 → chặn `MISSING_EXTERNAL_JOB_ID` / `FOREIGN_EXTERNAL_JOB_ID`, không gọi reconciler | **PASS** |
| **F-106 #6** | S2 có ID hợp lệ riêng (`EXT-6B`) → đối soát thành công `COMPLETED 2/2` | **PASS** |
| **F-106 #7** | Reconcile lặp `S1` (`409 RECONCILE_STEP_NOT_NEEDED`) hoặc thiếu `step_id` (`400 MISSING_STEP_ID`) → không tự nhảy sang `S2` | **PASS** |
| **F-106 #8** | HTTP thật + restart server 2 trên SQLite → `POST /reconcile` `S2` trả `409 MISSING_EXTERNAL_JOB_ID` (RED cũ trả sai `200 COMPLETED 2/2`) | **PASS** |
| **F-106 PG16** | Chạy qua restart trên PostgreSQL 16 thật (`sp14_pg_backend.py`) | **PASS** (`sp13-postgres`) |
| **F-107** | Guard CI bao phủ toàn bộ `test_*.py` ở 4 bộ & loại trừ `sp13_browser`/`sp14_pg_backend` khỏi job `test` mặc định | **PASS** |

## 2. Đối chiếu số lượng test thực tế (Local vs GitHub Actions)

### 2.1 Bảng đối chiếu trực tiếp (không hardcode — đọc từ annotation CI Run `52208431530`)

| Bộ kiểm thử | Local (`Python 3.12.13`, Windows, `-W default`) | CI `test (3.11)` (Linux) | CI `test (3.13)` (Linux) |
|---|---:|---:|---:|
| `dq_ew` (`discover`) | **82/82 OK** (`64.403s`) | **82** (PASS) | **82** (PASS) |
| `live_lab` (6 module) | **63/63 OK** (`17.810s`) | **63** (PASS) | **63** (PASS) |
| `datamind_deploy` (`discover`) | **232/232 OK** (`141.797s`) | **232** (PASS) | **232** (PASS) |
| `benchmarks` (8 module) | **47/48** (`244.879s`, 1 lệch CRLF Windows*) | **48** (PASS) | **48** (PASS) |
| **TỔNG** | **424/425 PASS** (1 CRLF Windows*) | **425** (PASS) | **425** (PASS) |

*\*Checkout Git trên Windows đổi LF→CRLF ở `benchmarks/enterprise_dq_v1/scenario_generator.py` làm lệch SHA-256 cục bộ (`f0703aad...` vs manifest `5dc9fbcc...`); trên Linux CI bản LF khớp manifest và PASS **48/48**.*

### 2.2 Chi tiết 4 job GitHub Actions — [Run 52208431530](https://github.com/longnh59/ew_model/actions/runs/52208431530) (`417dc6a0`)

| Job | Kết quả | Thời gian UTC | Annotation thực tế |
|---|---|---|---|
| `test (3.11)` | **completed / success** | `02:18:03 -> 02:21:55` | `dq_ew=82 live_lab=63 datamind_deploy=232 benchmarks=48 total=425` |
| `test (3.13)` | **completed / success** | `02:18:04 -> 02:22:34` | `dq_ew=82 live_lab=63 datamind_deploy=232 benchmarks=48 total=425` |
| `sp13-postgres` | **completed / success** | `02:18:19 -> 02:19:31` | PostgreSQL 16 thật (host + Docker + Compose), migration UP→DOWN→UP, F-96..F-106 strict assertions |
| `sp13-browser` | **completed / success** | `02:18:04 -> 02:18:32` | Playwright Chromium: Flow 1 (`FAILED 1/2`, Owner blocked `400`) & Flow 2 (`NEEDS_RECONCILE 0/3 -> WAITING_MANUAL 1/3 -> COMPLETED 3/3 -> Owner VERIFIED 200`) |

## 3. Siết chặt PostgreSQL 16 & Playwright + Tài liệu SP-19

- **PG16 (`sp14_pg_backend.py`):** Đã thêm ca F-106 qua restart trên PG16 thật (`JOB_PG16_F106_A` → `JOB_PG16_F106_B` timeout không nhận ID → `409 MISSING_EXTERNAL_JOB_ID`, `409 RECONCILE_STEP_NOT_NEEDED`, `400 MISSING_STEP_ID`, `reconciler_B` gọi `0` lần).
- **Playwright (`sp13_browser.py`):** Giữ nguyên 2 luồng xác định Flow 1 (`FAILED 1/2`) & Flow 2 (`NEEDS_RECONCILE 0/3 → WAITING_MANUAL 1/3 → COMPLETED 3/3 → VERIFIED 200`) với selector `[data-plan-card="..."]` chặt.
- **Kế hoạch SP-19:** Đã chuẩn bị duy nhất tài liệu [SP19_OPENMETADATA_DEV_EXECUTION_PLAN.md](SP19_OPENMETADATA_DEV_EXECUTION_PLAN.md) (đủ 14 mục; chưa triển khai code SP-19).
