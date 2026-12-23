# ORCH-01 (R02) — Kiến Trúc, Bằng Chứng Kiểm Thử & Hướng Dẫn Vận Hành Điều Phối Hướng Sự Kiện

- **Task ID:** `ORCH-01` (Revision **`R02`**, khắc phục toàn bộ phát hiện `F01–F06` từ `CHANGES_REQUESTED`)
- **Base review:** `58e2d8b9b7fe6e36e2ea9d052996d1965a89c437`
- **Repository:** `longnh59/ew_model`
- **Nhánh tính năng:** `feat/orch01-event-driven-orchestration` (tạo từ `main` @ `db5d7c971cfd50446756f05455f13776613ea208`)
- **Nhánh điều phối theo dõi:** `control/agent-orchestration`
- **Trạng thái bàn giao:** **`REVIEW`** (dừng tại `REVIEW`; không merge, không tự phê duyệt, không kích hoạt production, không thay đổi hay kích hoạt lại `SP-06`)

---

## 1. Khắc Phục Độc Lập Các Phát Hiện Review (`F01–F06`)

| Mã | Phát hiện | Khắc phục triển khai trong R02 | Kiểm thử tái hiện |
|---|---|---|---|
| **F01** | Chỉ kiểm tra sự tồn tại header `gpgsig` chưa xác minh mật mã | `GitControlClient.verify_commit_signature()` chạy trực tiếp **`git verify-commit --raw`** + `git show -s --format=%G?%n%GS%n%GK%n%GF`, yêu cầu `exit=0`, mã trạng thái `G`/`U` và đối chiếu người ký/key ID/fingerprint với `trusted_signers` (`_signer_matches_trusted`). Đã nạp `github-web-flow.gpg` vào keyring cô lập và xác minh thực tế commit `86192157` (`GOODSIG` / `VALIDSIG`, `B5690EEEBB952194`, `968479A1AFF927E37D1A566BB5690EEEBB952194`). | `test_f01_invalid_signatures_and_untrusted_signer_rejected` (header giả mạo, không ký, khóa không tin cậy) |
| **F02** | Phản hồi CLI thiếu `status` mặc định thành `SUCCESS` | `validate_agy_headless_response()` kiểm tra fail-closed: bắt buộc `returncode == 0`, stdout là JSON object hợp lệ, trường `status` có mặt tường minh và bằng `"SUCCESS"`, không có `error`, có `conversation_id` không rỗng và `response` kiểu `str`. | `test_f02_cli_response_validation_fail_closed` (9 kịch bản lỗi + 1 hợp lệ) |
| **F03** | Dry-run tiêu thụ `event_id` thật trong ledger | Tách riêng **`AuditLog`** (`state/logs/audit_events.jsonl`, append-only cho mọi lượt kể cả `dry-run`) và **`EventLedger`** (`state/processed_events.json`, chỉ ghi lượt thật). `EventLedger.record()` ném `SecurityViolationError` nếu nhận `dry_run=True`. | `test_f03_dry_run_does_not_consume_event_id_then_real_run_succeeds` + `ORCH-SMOKE-01` |
| **F04** | Kết luận `REVIEW_READY` mà chưa xác minh đầu ra trên remote | `EventDispatcher.verify_remote_review_delivery()` bắt buộc `git fetch` remote và `git ls-remote --heads origin <target_branch>`, xác minh đủ `.agents/status/<TASK>.json` (`REVIEW`, đúng `execution_id`, `target_head_commit == remote HEAD`, không `auto_merge`/`self_approved`), `.agents/reports/<TASK>_REPORT.md` không rỗng, và sự kiện `REVIEW_READY` tương ứng. Thiếu bất kỳ thành phần nào → `EXECUTION_VERIFICATION_FAILED`. | `test_f04_cli_succeeds_without_report_fails_closed` + `ORCH-SMOKE-01` |
| **F05** | Chưa hỗ trợ luồng sửa task đang `REVIEW` theo revision mới | Bổ sung `CHANGES_REQUESTED` và `TASK_REVISION_READY` (`REVISION_EVENT_TYPES`). Yêu cầu `revision_id` mới (chưa nằm trong `completed_revisions`), `base_review_commit` khớp cả `status.target_head_commit` lẫn remote HEAD của `target_branch`, phê duyệt độc lập khớp chính xác `revision_id` + `base_review_commit`, và xác minh commit mới tiến lên sau thực thi. Revision cũ bị chặn bằng `SKIPPED_OLD_REVISION`. | `test_f05_revision_workflow_and_block_old_revision` |
| **F06** | Runner chỉ cảnh báo khi thiếu cách ly; chạy dispatcher từ worktree chưa kiểm tra sạch | `verify_runner_isolation()` và `verify_clean_dispatcher_tree()` (kích hoạt qua `--require-isolated`, `--dispatcher-root`, `--expected-dispatcher-commit`) cùng step đầu của `.github/workflows/agent-event-dispatcher.yml` và `start_isolated_runner.ps1` **fail closed** (`throw` / exit `4`) nếu thiếu `EW_ORCH_ISOLATED=1`, `EW_PRODUCTION_ACCESS!=0`, chạy bằng Administrator, rò rỉ biến production/secret, worktree bẩn hoặc lệch commit đã ghim. | `test_f06_isolation_and_clean_dispatcher_tree_fail_closed` |

---

## 2. Hoàn Thiện Hạ Tầng & Khóa Dùng Chung Với Cron 15 Phút

1. **GitHub Actions Self-hosted Runner `v2.339.1`:**
   - Đã tải, xác minh SHA-256 (`f9db00513c1fd98332b2a58c3a4ddc9598074e90f729f465c71a3057048ec54d`, `RUNNER_SHA256_MATCH=True`) và giải nén đầy đủ vào vùng cách ly `C:\Users\longph\.gemini\antigravity\scratch\dq_ew_runner\runner\` (`Runner.Listener.exe --version` = `2.339.1`, `config.cmd` và `run.cmd` sẵn sàng).
   - Keyring GPG cô lập tại `C:\Users\longph\.gemini\antigravity\scratch\dq_ew_runner\gnupg\` đã nạp khóa chính thức `GitHub <noreply@github.com>` (`B5690EEEBB952194` / `968479A1AFF927E37D1A566BB5690EEEBB952194`).
2. **Giữ nguyên Cron 15 phút & dùng chung Execution Lock:**
   - `C:\Users\longph\.gemini\config\sidecars\ew-model-github-task-watcher\sidecar.json` (`CRON_TZ=Asia/Ho_Chi_Minh */15 * * * *`) giữ nguyên không chỉnh sửa.
   - Bổ sung giao diện khóa dùng chung `orchestration/cron_lock.cmd` (`python -m orchestration.event_dispatcher --lock-action status|acquire|release --lock-owner-kind cron_fallback`) trỏ vào đúng tệp `C:\Users\longph\.gemini\antigravity\scratch\dq_ew_runner\state\locks\orchestration.lock` mà event dispatcher sử dụng. Khi một bên đang giữ khóa, bên còn lại dừng ngay (`SKIPPED_LOCKED` / exit `3`) mà không tiêu thụ `event_id`.
3. **GitHub Actions CI Python `3.11` & `3.13`:**
   - Lần chạy trước (`58e2d8b`, run `#51248341375`): `test (3.11)` **PASS**, `test (3.13)` **PASS**.
   - Sau khi push R02, kết quả CI trực tuyến trên Python `3.11` và `3.13` sẽ được kiểm tra và ghi nhận trong báo cáo bàn giao.

---

## 3. Bằng Chứng Kiểm Thử (`Python 3.12.13`, `-W default`, 0 cảnh báo)

### 3.1. Kiểm thử End-to-End độc lập `ORCH-SMOKE-01` (`orchestration/run_smoke_e2e.py`)

Luồng thực thi thật trong bare Git repository cô lập (`Event → Dispatcher → agy -p → Git → Report → REVIEW_READY → F04 Verify`):
- **Chữ ký mật mã (`F01`):** `git verify-commit` xác minh khóa Ed25519 thật của `96105590+longnh59@users.noreply.github.com`.
- **Dry-run (`F03`):** `VERIFIED_DRY_RUN`, không tiêu thụ `event_id`.
- **Chạy thật cùng `event_id`:** `DISPATCHED_REVIEW_READY` (`execution_id=exec-orch-smoke-01-20261223-044603`).
- **Antigravity CLI thật (`F02`, không bỏ qua quyền CLI):** `agy.exe v1.6.3`, `returncode=0`, `status="SUCCESS"`, `conversation_id="51e3f4b9-652e-4321-a413-2eca9e7330c5"`, `duration=4.65s`, `response="SMOKE_OK:ORCH-SMOKE-01:exec-orch-smoke-01-20261223-044603"`.
- **Xác minh remote (`F04`):** xác minh đủ `status_file=.agents/status/ORCH-SMOKE-01.json`, `report_file=.agents/reports/ORCH-SMOKE-01_REPORT.md`, `target_head_commit=2eeb940ad35d3cbc88ac61f00f3c99d7ffa26eed`, `review_ready_event=.agents/events/evt-orch-smoke-01-review-ready-20261223044611.json`.
- **Chống trùng lặp:** chạy lặp cùng `event_id` trả `SKIPPED_DUPLICATE_EVENT`, tổng `3` dòng trong `AuditLog`.

### 3.2. Bộ kiểm thử tự động & hồi quy CI (`-W default`)

| Nhóm kiểm thử | Kết quả | Thời gian | Ghi chú |
|---|---|---:|---|
| `orchestration.test_event_dispatcher` (R02) | **13/13 PASS** | `69.90s` | Đủ F01–F06, dry-run→real, chữ ký thật `git verify-commit`, CLI JSON lỗi/thiếu status, CLI OK nhưng thiếu report, revision `CHANGES_REQUESTED`/`TASK_REVISION_READY`, khóa dùng chung cron+event, mất kết nối, runner restart |
| `orchestration.run_smoke_e2e` (`ORCH-SMOKE-01`) | **PASS** | `15s` | Chạy thật toàn bộ chuỗi với `agy.exe -p` |
| Xác minh thực tế `git verify-commit` trên `control/agent-orchestration` @ `86192157` | **PASS (`exit=0`)** | `<1s` | `GOODSIG` / `VALIDSIG` khớp `B5690EEEBB952194` |
| PowerShell AST syntax (`setup/register/start_isolated_runner.ps1`) + `cron_lock.cmd status` | **PASS (`0` lỗi)** | `<1s` | Runner `v2.339.1` đã giải nén & xác minh SHA-256 |
| Hồi quy CI nền (`dq_ew` 82 + `live_lab` 63 + `datamind_deploy` 99) | **244/244 PASS** | `108.93s` | `0` fail, `0` error, `0` warning |

---

## 4. Hướng Dẫn Vận Hành & Các Bước Cần Chủ Sở Hữu Thao Tác Trực Tiếp

**Tuyệt đối không gửi Registration Token hay bí mật qua chat.** Chỉ có 3 thao tác cần chủ sở hữu thực hiện trực tiếp trên máy cục bộ / GitHub UI sau khi duyệt `REVIEW`:

1. **Đăng ký Self-hosted Runner trực tiếp trên máy cục bộ** (gói `v2.339.1` đã tải & giải nén sẵn tại `dq_ew_runner\runner\`):
   - Mở `https://github.com/longnh59/ew_model/settings/actions/runners/new` để lấy Registration Token (hết hạn sau 1 giờ).
   - Trên PowerShell người dùng chuẩn (KHÔNG Run as Administrator):
     ```powershell
     $env:GH_RUNNER_REG_TOKEN = "<NHAP_TRUC_TIEP_TREN_TERMINAL_CUC_BO>"
     .\orchestration\register_runner.ps1
     ```
2. **Tạo bản checkout sạch đã ghim commit cho dispatcher (F06) và khởi động runner:**
   ```powershell
   git clone --branch feat/orch01-event-driven-orchestration https://github.com/longnh59/ew_model.git C:\Users\longph\.gemini\antigravity\scratch\dq_ew_runner\dispatcher_clean
   .\orchestration\start_isolated_runner.ps1 -ExpectedDispatcherCommit "<COMMIT_SHA_DA_DUYET>"
   ```
3. **Sau khi duyệt `REVIEW`:**
   - Đưa `.github/workflows/agent-event-dispatcher.yml` lên nhánh `control/agent-orchestration` bằng commit có chữ ký, và cấu hình Repository Variables (`EW_ORCH_DISPATCHER_ROOT`, `EW_ORCH_DISPATCHER_COMMIT`) trong GitHub Settings.
   - (Tùy chọn do chủ sở hữu chủ động sửa `sidecar.json` theo chính sách không tự sửa sidecar): bổ sung gọi `cron_lock.cmd acquire/release` vào bước đầu/cuối của `ew-model-github-task-watcher` để đồng bộ khóa dùng chung trên đĩa.
