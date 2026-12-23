# ORCH-01 — Kiến Trúc, Bằng Chứng Kiểm Thử & Hướng Dẫn Vận Hành Điều Phối Hướng Sự Kiện

- **Task ID:** `ORCH-01`
- **Repository:** `longnh59/ew_model`
- **Nhánh tính năng:** `feat/orch01-event-driven-orchestration` (tạo từ `main` @ `db5d7c971cfd50446756f05455f13776613ea208`)
- **Nhánh điều phối theo dõi:** `control/agent-orchestration`
- **Trạng thái bàn giao:** **`REVIEW`** (dừng tại `REVIEW`; không auto-merge, không tự phê duyệt, không thay đổi hay kích hoạt lại `SP-06`)

---

## 1. Mục Tiêu & Kiến Trúc Tổng Quan

`ORCH-01` bổ sung cơ chế nhận nhiệm vụ tự động hướng sự kiện từ GPT Chief Architect / chủ sở hữu repository thông qua GitHub Events trên nhánh `control/agent-orchestration`, đồng thời giữ nguyên cơ chế cron 15 phút (`ew-model-github-task-watcher`) làm fallback an toàn.

```mermaid
flowchart LR
    A["GPT Chief Architect / Owner\nPush signed commit to\ncontrol/agent-orchestration"] --> B[".agents/events/*.json\n.agents/approvals/*.json\n.agents/queue/tasks.json"]
    B --> C["GitHub Actions\nagent-event-dispatcher.yml\nconcurrency: max=1"]
    C --> D["Self-hosted Runner cách ly\nlabels: ew-model-orch, isolated"]
    D --> E["orchestration/event_dispatcher.py\n(Python 3.11+ stdlib only)"]
    E --> F{"Kiểm tra fail-closed:\n1. Schema & cấm khóa lệnh\n2. event_id dedup ledger\n3. Author/Committer/gpgsig\n4. Status trước Queue\n5. Raw blob SHA-256\n6. Phê duyệt độc lập\n7. Target branch & Global lock"}
    F -- "Không đạt" --> G["Từ chối / Trì hoãn an toàn\nGhi audit ledger"]
    F -- "Đạt 100%" --> H["Static prompt -> agy -p\n(không bỏ qua quyền CLI,\nđã lọc biến production)"]
    H --> I["Worktree riêng feat/*\nChạy CI -W default\nPush non-force"]
    I --> J["Cập nhật .agents/status/<TASK>.json (REVIEW)\nGhi .agents/reports/<TASK>_REPORT.md\nPhát sự kiện REVIEW_READY"]
    K["Cron 15 phút fallback\new-model-github-task-watcher"] -. "Đọc cùng status trước queue" .-> E
```

---

## 2. Ma Trận Đáp Ứng 14 Yêu Cầu `ORCH-01`

| # | Yêu cầu | Cài đặt / Tệp nguồn | Trạng thái xác minh |
|---|---|---|---|
| 1 | Kiểm tra Antigravity CLI và khả năng chạy `agy -p` | Cài chính thức `agy.exe v1.6.3` tại `%LOCALAPPDATA%\agy\bin\agy.exe` (xác minh SHA-512 khớp 100%); kiểm tra `agy login --status` (`exit=0`) và `agy -p ... --output-format json` (`status=SUCCESS`, `3.12s`) | **PASS (Thật cục bộ)** |
| 2 | Thiết lập GitHub Actions Self-hosted Runner cục bộ trong môi trường cách ly | Tạo vùng cách ly `C:\Users\longph\.gemini\antigravity\scratch\dq_ew_runner\{download,runner,work,state,logs,locks}`; viết 3 script `orchestration/{setup_isolated_runner,register_runner,start_isolated_runner}.ps1` (chặn chạy quyền Admin, lọc biến production/secret, xác minh SHA-256 bản `v2.339.1`) | **Cục bộ PASS / Online `PENDING_OWNER_REGISTRATION`** (cần token đăng ký 1 giờ từ chủ repo và tải gói `actions-runner-win-x64-2.339.1.zip`) |
| 3 | Event dispatcher theo dõi `control/agent-orchestration` | `.github/workflows/agent-event-dispatcher.yml` + `orchestration/event_dispatcher.py` | **PASS** |
| 4 | Nhận sự kiện từ `.agents/events/` và `.agents/approvals/` | `EventDispatcher.process_event_file()`, `_find_independent_approval()`, `orchestration/schemas/README.md` | **PASS** |
| 5 | Kiểm tra nguồn phát, `task_id`, instruction SHA-256, `control_commit`, phê duyệt độc lập | `verify_commit_trusted()` (author/committer/`gpgsig` từ `git cat-file -p`), SHA-256 trực tiếp trên raw Git blob bytes tại cả `control_commit` và `ctrl_head`, phê duyệt độc lập trong `.agents/approvals/` | **PASS** |
| 6 | Không thực thi trực tiếp câu lệnh từ event payload | Allowlist khóa JSON + quét đệ quy chặn `FORBIDDEN_PAYLOAD_KEYS` (`command`, `shell`, `script`, `prompt_override`, ...); dùng `build_static_worker_prompt()` và `subprocess.run(..., shell=False)` | **PASS** |
| 7 | Chỉ cho phép 1 task chạy đồng thời | GitHub Actions `concurrency: { group: ew-model-agent-orchestration, cancel-in-progress: false }`, `_find_any_active_task()` trên `.agents/status/*.json` và `ExecutionLock` nguyên tử (`O_CREAT \| O_EXCL`) | **PASS** |
| 8 | Chống xử lý trùng bằng `event_id` và execution lock | `EventLedger` ghi nguyên tử `state/processed_events.json` + `ExecutionLock` tại `state/locks/orchestration.lock` | **PASS** |
| 9 | Đọc status trước queue; không chạy lại task `REVIEW` | `process_event_file()` đọc `.agents/status/<TASK_ID>.json` trước `.agents/queue/tasks.json`; mọi trạng thái `CLAIMED/RUNNING/TESTING/REVIEW/BLOCKED/DONE/APPROVED` bị chặn ngay (`SKIPPED_STATUS_REVIEW`), bảo vệ tuyệt đối `SP-06` | **PASS** |
| 10 | Giữ cron 15 phút làm fallback | Giữ nguyên `C:\Users\longph\.gemini\config\sidecars\ew-model-github-task-watcher\sidecar.json` (`CRON_TZ=Asia/Ho_Chi_Minh */15 * * * *`) và `approvals.json` không chỉnh sửa | **PASS** |
| 11 | Cập nhật status, report và phát sự kiện `REVIEW_READY` | `build_review_ready_event()` + `publish_review_ready()` (kèm `auto_merge=false`, `self_approved=false`) và tự động bỏ qua `REVIEW_READY` khi quét lại để không tạo vòng lặp | **PASS** |
| 12 | Không auto-merge, không tự phê duyệt, không truy cập production, không bỏ qua quyền CLI | `FORBIDDEN_APPROVERS`, `FORBIDDEN_CLI_FLAGS` (`--dangerously-skip-permissions` ném `SecurityViolationError`), `sanitize_env()` lọc biến production/secret, cấm push `main`/`--force` | **PASS** |
| 13 | Kiểm thử event hợp lệ, trùng, giả mạo, mất kết nối, runner restart | `orchestration/test_event_dispatcher.py` (14 test dùng Git repo bare/clone thật, khóa đĩa thật, phục hồi stale lock & ledger qua restart) | **14/14 PASS** |
| 14 | Báo cáo bằng chứng kiểm thử và hướng dẫn vận hành | Tài liệu này (`docs/ORCH01_EVENT_DRIVEN_ORCHESTRATION.md`) + `.agents/reports/ORCH-01_REPORT.md` | **PASS** |

---

## 3. Bằng Chứng Kiểm Thử (`Python 3.12.13`, `-W default`)

### 3.1. Xác minh Antigravity CLI (`agy -p`)

- **Binary:** `C:\Users\longph\AppData\Local\agy\bin\agy.exe` (`v1.6.3`)
- **Checksum SHA-512:** khớp 100% manifest chính thức (`AGY_SHA512_MATCH=True`)
- **Xác thực:** `agy login --status` → Google OAuth đang đăng nhập (`AGY_LOGIN_EXIT=0`)
- **Kiểm thử headless không bỏ qua quyền CLI:**
  - Lệnh: `agy -p "Reply with exactly: ORCH01_AGY_HEADLESS_OK" --output-format json --print-timeout 60s --disable-slash-commands`
  - Kết quả: `AGY_PRINT_EXIT=0`, `status="SUCCESS"`, `response="ORCH01_AGY_HEADLESS_OK\n"`, `duration_seconds=3.12s`, `conversation_id="c99fd5a2-494f-4488-a6bc-63648a247007"`.

### 3.2. Kết quả kiểm thử tự động & hồi quy CI (`-W default`, 0 cảnh báo)

| Nhóm kiểm thử | Kết quả | Thời gian | Ghi chú |
|---|---|---:|---|
| `orchestration.test_event_dispatcher` | **14/14 PASS** | `33.29s` | Event hợp lệ, trùng, giả mạo (nguồn/chữ ký/SHA-256/phê duyệt/tiêm lệnh), `REVIEW` & `SP-06`, khóa đồng thời, mất kết nối, runner restart & stale lock, cấm `--dangerously-skip-permissions`, lọc biến production |
| `dq_ew` (core + SP-M02..SP-M04) | **82/82 PASS** | `69.11s` | Hồi quy nền sạch |
| `live_lab` (flow, config API, AI Ops, multi-DB, asset spec, regression) | **63/63 PASS** | `17.66s` | Hồi quy nền sạch |
| `datamind_deploy` (SP-01..SP-M05) | **99/99 PASS** | `22.16s` | Hồi quy nền sạch |
| **Tổng cộng** | **258/258 PASS** (`0` fail, `0` error, `0` skip) | **`142.22s`** | **PASS cục bộ (`-W default`, 0 cảnh báo)** |
| PowerShell syntax check (`setup/register/start_isolated_runner.ps1`) | **3/3 PASS** | `<1s` | `0` lỗi cú pháp AST |
| Dry-run trực tiếp với `dq_ew_control` (`--no-fetch --dry-run`) | **PASS (`[]`)** | `<1s` | Không tự kích hoạt `SP-06` (`REVIEW`), thoát mã `0` |

### 3.3. Hạng mục chờ chủ sở hữu hoàn tất (`PENDING_OWNER_REGISTRATION`)

1. **Tải gói & đăng ký online GitHub Actions Self-hosted Runner:** CDN `release-assets.githubusercontent.com` bị giới hạn băng thông cục bộ (~16 KB/s tại thời điểm kiểm tra) và thao tác `config.cmd` bắt buộc Registration Token ngắn hạn (1 giờ) do chủ sở hữu repo cấp từ GitHub UI.
2. **Kích hoạt workflow trên `control/agent-orchestration`:** Theo yêu cầu dừng tại `REVIEW` và không auto-merge, `.github/workflows/agent-event-dispatcher.yml` được bàn giao trên nhánh `feat/orch01-event-driven-orchestration` để Chief Architect / chủ sở hữu rà soát trước khi đưa lên `control/agent-orchestration`.
3. **CI GitHub Actions trên Python `3.11` và `3.13`:** Máy cục bộ chỉ cài Python `3.12.13`; kiểm tra xanh CI GitHub Actions sau khi push nhánh.

---

## 4. Hướng Dẫn Vận Hành (Operations Runbook)

### 4.1. Cài đặt và đăng ký Self-hosted Runner cục bộ (một lần duy nhất)

Mở PowerShell **bằng tài khoản người dùng chuẩn (KHÔNG Run as Administrator)**:

```powershell
# Bước 1: Tải actions-runner-win-x64-2.339.1.zip, xác minh SHA-256 và giải nén vào vùng cách ly
.\orchestration\setup_isolated_runner.ps1

# Bước 2: Lấy Registration Token tại https://github.com/longnh59/ew_model/settings/actions/runners/new
# (Token có hiệu lực 1 giờ; tuyệt đối không ghi vào file hay Git)
$env:GH_RUNNER_REG_TOKEN = "<DAN_TOKEN_NGAN_HAN_TAI_DAY>"
.\orchestration\register_runner.ps1
```

### 4.2. Khởi động Runner cách ly hằng ngày

```powershell
.\orchestration\start_isolated_runner.ps1
```

Khi khởi động (hoặc sau khi máy/runner restart):
1. Script xác nhận không chạy bằng quyền Administrator.
2. Lọc bỏ toàn bộ biến môi trường production/secret (`PROD_*`, `DATABASE_URL`, `PG*`, `OPENAI_*`, `*_SECRET`, ...), đặt `EW_ORCH_ISOLATED=1` và `EW_PRODUCTION_ACCESS=0`.
3. Chạy 1 lượt catch-up của `orchestration.event_dispatcher` để xử lý sự kiện bị lỡ trong thời gian mất mạng (đã chống trùng bằng `state/processed_events.json` và phục hồi stale lock nếu PID cũ đã chết).
4. Khởi chạy `runner\run.cmd` lắng nghe sự kiện GitHub trên nhãn `[self-hosted, windows, ew-model-orch, isolated]`.

### 4.3. Kích hoạt workflow trên `control/agent-orchestration` (chỉ sau khi REVIEW đạt)

Sau khi Chief Architect / chủ sở hữu duyệt nhánh `feat/orch01-event-driven-orchestration`, copy `.github/workflows/agent-event-dispatcher.yml` (hoặc merge qua PR được duyệt) lên `control/agent-orchestration` bằng commit có chữ ký của chủ sở hữu.

### 4.4. Quy trình phát nhiệm vụ mới từ GPT Chief Architect

1. Thêm hướng dẫn `.agents/tasks/<TASK_ID>.md` và cập nhật `.agents/queue/tasks.json` trên `control/agent-orchestration` (lấy `control_commit` và raw blob `instruction_sha256`).
2. Chủ sở hữu độc lập tạo `.agents/approvals/<TASK_ID>.json` (commit có `gpgsig`, `approved: true`, `approved_by != antigravity`, `auto_approve_others: false`).
3. Phát sự kiện `.agents/events/evt-<task_id>-dispatch-<ts>.json` với `event_type: "TASK_DISPATCH"`.
4. Runner cách ly nhận push event, xác minh toàn bộ chốt chặn, chạy nhiệm vụ trong worktree riêng `feat/*`, kiểm thử với `-W default`, cập nhật `.agents/status/<TASK_ID>.json` (`REVIEW`), ghi `.agents/reports/<TASK_ID>_REPORT.md`, và phát sự kiện `REVIEW_READY` trong `.agents/events/`.

### 4.5. Xử lý sự cố thường gặp

- **Mất kết nối GitHub:** Dispatcher trả `DEFERRED_NETWORK_ERROR`, không ghi `event_id` vào ledger và giải phóng lock. Khi có mạng trở lại, lượt catch-up lúc runner restart hoặc cron fallback 15 phút (`ew-model-github-task-watcher`) sẽ xử lý an toàn mà không trùng lặp.
- **Runner treo hoặc tắt đột ngột:** File khóa tại `C:\Users\longph\.gemini\antigravity\scratch\dq_ew_runner\state\locks\orchestration.lock` chứa `pid`, `hostname`, `lease_expires_at`. Lần chạy kế tiếp tự động lưu bản sao khóa cũ vào `state\logs\stale_locks\` nếu PID đã chết hoặc lease hết hạn, nhưng vẫn đọc `.agents/status/<TASK_ID>.json` từ remote trước nên không cướp việc đang chạy ở nơi khác.
- **Khởi chạy `agy -p` báo thiếu đăng nhập:** Chạy `agy login` một lần trên terminal tương tác (tuyệt đối không dùng `--dangerously-skip-permissions`).
