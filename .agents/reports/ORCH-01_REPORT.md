# Báo Cáo Bàn Giao Nhiệm Vụ ORCH-01 (`REVIEW`)

- **Task ID:** `ORCH-01` — Event-Driven Agent Orchestration
- **Trạng thái:** **`REVIEW`** (dừng tại `REVIEW`; không auto-merge, không tự phê duyệt, không thay đổi hay kích hoạt lại `SP-06`)
- **Repository:** `https://github.com/longnh59/ew_model`
- **Base branch / commit:** `main` @ `db5d7c971cfd50446756f05455f13776613ea208`
- **Target branch:** `feat/orch01-event-driven-orchestration`
- **Branch URL:** https://github.com/longnh59/ew_model/tree/feat/orch01-event-driven-orchestration
- **Verified Remote HEAD SHA:** **`58e2d8b9b7fe6e36e2ea9d052996d1965a89c437`**
- **Diff summary:** `10 files changed, 2899 insertions(+)` (`0` file thay đổi trong `dq_ew/`, `live_lab/`, `datamind_deploy/`, `benchmarks/`, `SP-06`)

---

## 1. Danh Sách Commit Trên `feat/orch01-event-driven-orchestration`

1. `9f8621c` `feat(orch01): add event-driven agent orchestration dispatcher with strict verification`
2. `e633e7c` `feat(orch01): add isolated self-hosted runner scripts and GitHub Actions dispatcher workflow`
3. `58e2d8b` `test(orch01): add event/fault test suite, CI integration and operations runbook`

---

## 2. Tóm Tắt Triển Khai Theo 14 Yêu Cầu

1. **Antigravity CLI (`agy -p`):** Đã cài `agy.exe v1.6.3` chính thức tại `%LOCALAPPDATA%\agy\bin\agy.exe`, xác minh SHA-512 khớp 100%, xác thực Google OAuth (`agy login --status` exit `0`), và kiểm thử trực tiếp `agy -p` ở chế độ `--output-format json` không bỏ qua quyền CLI (`exit=0`, `status=SUCCESS`, `3.12s`).
2. **Self-hosted Runner cách ly cục bộ:** Đã tạo vùng cách ly `C:\Users\longph\.gemini\antigravity\scratch\dq_ew_runner\{download,runner,work,state,logs,locks}` và 3 script `orchestration/{setup_isolated_runner,register_runner,start_isolated_runner}.ps1` (chặn chạy bằng Administrator, lọc biến production/secret, xác minh SHA-256 gói `v2.339.1`, tự động catch-up sau restart). Đăng ký online chờ chủ sở hữu cung cấp `GH_RUNNER_REG_TOKEN` ngắn hạn.
3. **Event Dispatcher & Workflow:** `orchestration/event_dispatcher.py` (Python 3.11+ stdlib only) và `.github/workflows/agent-event-dispatcher.yml` theo dõi nhánh `control/agent-orchestration` trên `.agents/events/*.json`, `.agents/approvals/*.json`, `.agents/queue/tasks.json` với `concurrency: max=1` (`cancel-in-progress: false`).
4. **Kiểm tra fail-closed (Req 5–9, 12):**
   - Xác minh nguồn phát trực tiếp từ Git commit object (`author`, `committer`, `gpgsig`) cho cả event commit, `control_commit` và approval commit.
   - Xác minh `task_id`, raw Git blob SHA-256 của `instruction_file`, `control_commit` là tổ tiên hợp lệ của `ctrl_head`, và phê duyệt độc lập (`.agents/approvals/<TASK_ID>.json`, cấm agent/bot tự duyệt, `auto_approve_others=false`).
   - Quét đệ quy chặn mọi khóa lệnh trong event payload; prompt gửi tới `agy -p` là mẫu tĩnh cố định chỉ chứa định danh đã kiểm chứng; cấm `--dangerously-skip-permissions`.
   - Đọc `.agents/status/<TASK_ID>.json` trước `.agents/queue/tasks.json`; không chạy lại `REVIEW`/`CLAIMED`/`RUNNING`/`TESTING`/`BLOCKED`/`DONE`; bảo vệ tuyệt đối `SP-06`.
   - Chống xử lý trùng bằng `EventLedger` (`processed_events.json` ghi nguyên tử) và `ExecutionLock` (`O_CREAT | O_EXCL`, hỗ trợ phục hồi stale lock khi PID chết/lease hết hạn sau runner restart).
5. **Cron 15 phút fallback (Req 10):** Giữ nguyên `ew-model-github-task-watcher` (`CRON_TZ=Asia/Ho_Chi_Minh */15 * * * *`) không chỉnh sửa.
6. **Phát sự kiện `REVIEW_READY` (Req 11):** Đã phát `.agents/events/evt-orch-01-review-ready-20261223043600.json` kèm `auto_merge=false`, `self_approved=false`.

---

## 3. Bằng Chứng Kiểm Thử (`Python 3.12.13`, `-W default`)

| Nhóm kiểm thử | Kết quả | Thời gian | Cảnh báo |
|---|---|---:|---:|
| `orchestration.test_event_dispatcher` (event hợp lệ, trùng, giả mạo, `REVIEW`, khóa đồng thời, mất kết nối, runner restart, bảo vệ CLI/env) | **14/14 PASS** | `33.29s` | 0 |
| `dq_ew` (core + SP-M02..SP-M04) | **82/82 PASS** | `69.11s` | 0 |
| `live_lab` | **63/63 PASS** | `17.66s` | 0 |
| `datamind_deploy` | **99/99 PASS** | `22.16s` | 0 |
| **Tổng cộng** | **258/258 PASS** | **`142.22s`** | **0** |
| PowerShell AST syntax (`setup/register/start_isolated_runner.ps1`) | **3/3 PASS** | `<1s` | 0 |
| Antigravity CLI `agy -p` headless JSON | **PASS (`exit=0`)** | `3.12s` | 0 |

---

## 4. Hạng Mục Chờ Chủ Sở Hữu & Hướng Dẫn Vận Hành

Chi tiết đầy đủ nằm tại `docs/ORCH01_EVENT_DRIVEN_ORCHESTRATION.md` trên nhánh `feat/orch01-event-driven-orchestration`:

1. Chạy `.\orchestration\setup_isolated_runner.ps1` (khi mạng tới `release-assets.githubusercontent.com` ổn định) để tải & xác minh SHA-256 bản `actions-runner-win-x64-2.339.1.zip`.
2. Đặt `$env:GH_RUNNER_REG_TOKEN = "<token-1h>"` rồi chạy `.\orchestration\register_runner.ps1`.
3. Khởi động runner cách ly hằng ngày bằng `.\orchestration\start_isolated_runner.ps1` (không dùng quyền Administrator).
4. Sau khi REVIEW duyệt `feat/orch01-event-driven-orchestration`, đưa `.github/workflows/agent-event-dispatcher.yml` lên `control/agent-orchestration` bằng commit có chữ ký chủ sở hữu.
