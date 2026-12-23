# Báo Cáo Bàn Giao Nhiệm Vụ ORCH-01 — Revision `R02` (`REVIEW`)

- **Task ID:** `ORCH-01` — Event-Driven Agent Orchestration (`R02`, khắc phục `CHANGES_REQUESTED`)
- **Trạng thái:** **`REVIEW`** (dừng tại `REVIEW`; không merge, không tự phê duyệt, không kích hoạt production, không thay đổi hay kích hoạt lại `SP-06`)
- **Repository:** `https://github.com/longnh59/ew_model`
- **Base review commit:** `58e2d8b9b7fe6e36e2ea9d052996d1965a89c437`
- **Target branch:** `feat/orch01-event-driven-orchestration`
- **Branch URL:** https://github.com/longnh59/ew_model/tree/feat/orch01-event-driven-orchestration
- **Verified Remote HEAD SHA:** **`99a911aba68cbaf3a770cfad75d68a376983586f`**
- **Diff summary (so với `main`):** `12 files changed, 4176 insertions(+)` (`0` file thay đổi trong `dq_ew/`, `live_lab/`, `datamind_deploy/`, `benchmarks/`, `SP-06`)

---

## 1. Danh Sách Commit R02 Mới Trên `feat/orch01-event-driven-orchestration`

1. `ace838d` `fix(orch01-r02): enforce F01 verify-commit, F02 strict CLI JSON, F03 dry-run ledger split, F04 remote verify, F05 revisions, F06 isolation & shared cron lock`
2. `04b1182` `fix(orch01-r02): fail-closed runner isolation, clean dispatcher tree guard and GPG keyring setup`
3. `99a911a` `test(orch01-r02): add cryptographic R02 test suite, ORCH-SMOKE-01 E2E runner and updated runbook`

---

## 2. Kết Quả Khắc Phục Độc Lập `F01–F06`

- **F01 (Xác minh chữ ký Git mật mã thực tế):** Thay thế hoàn toàn kiểm tra chuỗi `gpgsig` bằng `GitControlClient.verify_commit_signature()` chạy `git verify-commit --raw` + `git show -s --format=%G?%n%GS%n%GK%n%GF`, yêu cầu `exit=0`, mã trạng thái `G`/`U` và đối chiếu danh tính/key ID/fingerprint với `trusted_signers`. Đã nạp khóa chính thức `https://github.com/web-flow.gpg` vào keyring cô lập `dq_ew_runner\gnupg\` và xác minh thực tế commit `861921570078b1fcade28ce8c5c9389a84d16286` (`GOODSIG` / `VALIDSIG`, `B5690EEEBB952194`, `968479A1AFF927E37D1A566BB5690EEEBB952194`, `exit=0`).
- **F02 (Thẩm định phản hồi CLI `agy -p` fail-closed):** `validate_agy_headless_response()` bắt buộc `returncode == 0`, JSON object hợp lệ, `status == "SUCCESS"` tường minh (không dùng mặc định), không có `error`, có `conversation_id` và `response`.
- **F03 (Tách `AuditLog` và `EventLedger`, dry-run không tiêu thụ `event_id`):** Mọi lượt đều ghi `state/logs/audit_events.jsonl`; `state/processed_events.json` chỉ ghi sự kiện thật (`dry_run=False`). Dry-run sau đó chạy thật cùng `event_id` thành công 100%.
- **F04 (Xác minh đầu ra remote trước khi kết luận `REVIEW_READY`):** `verify_remote_review_delivery()` bắt buộc `git fetch` remote + `git ls-remote --heads origin <target_branch>` và kiểm tra đủ `status=REVIEW`, `report` không rỗng, `target_head_commit == remote HEAD`, `execution_id` khớp và có sự kiện `REVIEW_READY` tương ứng; thiếu bất kỳ mục nào đều trả `EXECUTION_VERIFICATION_FAILED`.
- **F05 (`CHANGES_REQUESTED` & `TASK_REVISION_READY`):** Hỗ trợ revision mới trên task đang `REVIEW`/`CHANGES_REQUESTED` khi có phê duyệt độc lập khớp `revision_id` + `base_review_commit` và remote HEAD khớp `base_review_commit`; tự động chặn chạy lại revision cũ (`SKIPPED_OLD_REVISION`).
- **F06 (Cách ly fail-closed & kiểm tra mã dispatcher sạch):** Workflow `.github/workflows/agent-event-dispatcher.yml`, `start_isolated_runner.ps1` và CLI `--require-isolated --dispatcher-root ... --expected-dispatcher-commit ...` fail closed (`throw` / exit `4`) khi thiếu `EW_ORCH_ISOLATED=1`, `EW_PRODUCTION_ACCESS!=0`, chạy bằng Administrator, có biến production/secret, worktree bẩn hoặc lệch commit đã ghim. Đã tạo bản checkout sạch `dq_ew_runner\dispatcher_clean` tại đúng `99a911a` và kiểm chứng chạy thành công.

---

## 3. Hoàn Thiện Hạ Tầng & Khóa Dùng Chung

- **GitHub Actions Self-hosted Runner `v2.339.1`:** Đã tải, xác minh SHA-256 (`f9db00513c1fd98332b2a58c3a4ddc9598074e90f729f465c71a3057048ec54d`, `RUNNER_SHA256_MATCH=True`) và giải nén đầy đủ tại `C:\Users\longph\.gemini\antigravity\scratch\dq_ew_runner\runner\` (`Runner.Listener.exe --version = 2.339.1`).
- **GitHub Actions CI Python `3.11` & `3.13`:**
  - Run `#51250200774` trên commit `99a911aba68cbaf3a770cfad75d68a376983586f`: **`completed / success`** trên cả **`test (3.11)`** và **`test (3.13)`**!
- **Cron 15 phút fallback & Execution Lock dùng chung:** Giữ nguyên `ew-model-github-task-watcher` (`CRON_TZ=Asia/Ho_Chi_Minh */15 * * * *`); bổ sung `orchestration/cron_lock.cmd` dùng chung `state/locks/orchestration.lock` với event dispatcher (đã kiểm thử loại trừ lẫn nhau 2 chiều).

---

## 4. Bằng Chứng Kiểm Thử Đầy Đủ

### 4.1. Kiểm thử End-to-End độc lập `ORCH-SMOKE-01` (`python -W default -m orchestration.run_smoke_e2e`)

- Chuỗi chạy thật: `Signed Event → EventDispatcher (F01/F03) → agy.exe -p (v1.6.3, F02, không bỏ qua quyền CLI) → Git feat/orch-smoke-01 → Status REVIEW + Report + REVIEW_READY → F04 Remote Verify → Duplicate Skip`.
- Kết quả:
  - `dry_run_decision = VERIFIED_DRY_RUN` (không tiêu thụ `event_id`)
  - `real_run_decision = DISPATCHED_REVIEW_READY` (`execution_id = exec-orch-smoke-01-20261223-044603`)
  - `cli_evidence`: `returncode=0`, `status="SUCCESS"`, `conversation_id="51e3f4b9-652e-4321-a413-2eca9e7330c5"`, `duration=4.65s`, `response="SMOKE_OK:ORCH-SMOKE-01:exec-orch-smoke-01-20261223-044603"`
  - `remote_verification`: xác minh đủ `.agents/status/ORCH-SMOKE-01.json`, `.agents/reports/ORCH-SMOKE-01_REPORT.md`, `target_head_commit=2eeb940ad35d3cbc88ac61f00f3c99d7ffa26eed`, `review_ready_event=.agents/events/evt-orch-smoke-01-review-ready-20261223044611.json`
  - `duplicate_run_decision = SKIPPED_DUPLICATE_EVENT`, `audit_log_entries = 3`.

### 4.2. Tổng hợp kiểm thử cục bộ & CI trực tuyến (`-W default`, 0 cảnh báo)

| Nhóm kiểm thử | Kết quả | Thời gian |
|---|---|---:|
| `orchestration.test_event_dispatcher` (R02 — đủ F01–F06, dry-run→real, chữ ký lỗi, CLI JSON lỗi/thiếu status, thiếu report, revision mới/cũ, cron+event lock, mất mạng, runner restart) | **13/13 PASS** | `69.90s` |
| `orchestration.run_smoke_e2e` (`ORCH-SMOKE-01` với `agy -p` thật) | **PASS** | `15s` |
| GitHub Actions CI run `#51250200774` (`test (3.11)` & `test (3.13)` — toàn bộ `dq_ew` + `live_lab` + `datamind_deploy` + `benchmarks` + `orchestration`) | **PASS (`success`)** | Trực tuyến |
| Xác minh thực tế `git verify-commit` commit `86192157` trên `control/agent-orchestration` | **PASS (`exit=0`)** | `<1s` |
| PowerShell AST (`setup/register/start_isolated_runner.ps1`) + `cron_lock.cmd status` + F06 `--require-isolated` trên `dispatcher_clean` | **PASS (`0` lỗi)** | `<1s` |

---

## 5. Các Bước Thực Sự Cần Chủ Sở Hữu Thao Tác (Không Gửi Token Qua Chat)

1. **Đăng ký Self-hosted Runner trực tiếp trên PowerShell cục bộ (tài khoản người dùng chuẩn, KHÔNG Administrator):** lấy Registration Token (1 giờ) từ `https://github.com/longnh59/ew_model/settings/actions/runners/new` rồi chạy:
   ```powershell
   $env:GH_RUNNER_REG_TOKEN = "<NHAP_TRUC_TIEP_TREN_TERMINAL_CUC_BO>"
   C:\Users\longph\.gemini\antigravity\scratch\dq_ew_runner\dispatcher_clean\orchestration\register_runner.ps1
   ```
2. **Khởi động Runner cách ly:**
   ```powershell
   C:\Users\longph\.gemini\antigravity\scratch\dq_ew_runner\dispatcher_clean\orchestration\start_isolated_runner.ps1 -ExpectedDispatcherCommit 99a911aba68cbaf3a770cfad75d68a376983586f
   ```
3. **Sau khi duyệt `REVIEW`:** đưa `.github/workflows/agent-event-dispatcher.yml` lên nhánh `control/agent-orchestration` bằng commit có chữ ký chủ sở hữu, đặt Repository Variables `EW_ORCH_DISPATCHER_ROOT` và `EW_ORCH_DISPATCHER_COMMIT` trong GitHub Settings, và (tùy chọn) bổ sung gọi `cron_lock.cmd` vào `sidecar.json` của cron 15 phút.
