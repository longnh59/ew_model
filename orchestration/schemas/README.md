# Schema Điều Phối Hướng Sự Kiện (ORCH-01 / R02)

Mọi tệp dưới `.agents/events/` và `.agents/approvals/` nằm trên nhánh `control/agent-orchestration`, được đọc trực tiếp từ raw Git blob (`git cat-file blob`) để tránh biến đổi CRLF và chống giả mạo working tree. Mọi commit nguồn phải vượt qua xác minh mật mã `git verify-commit` với danh sách `trusted_signers` (F01).

## 1. Sự kiện khởi chạy ban đầu (`.agents/events/<event_id>.json`)

```json
{
  "schema_version": 1,
  "event_id": "evt-sp07-dispatch-2026122301",
  "event_type": "TASK_DISPATCH",
  "source": "gpt-chief-architect",
  "repository": "longnh59/ew_model",
  "control_branch": "control/agent-orchestration",
  "control_commit": "<40-hex-sha-cua-commit-tao-task>",
  "task_id": "SP-07",
  "instruction_file": ".agents/tasks/SP-07.md",
  "instruction_sha256": "<64-hex-sha256-raw-git-blob>",
  "approval_file": ".agents/approvals/SP-07.json",
  "emitted_at": "2026-12-23T12:00:00Z"
}
```

- `event_type` khởi chạy ban đầu: `TASK_DISPATCH`, `TASK_READY`, `APPROVAL_GRANTED`.
- Cấm tuyệt đối mọi khóa chứa câu lệnh (`command`, `cmd`, `shell`, `script`, `exec`, `eval`, `args`, `cli_flags`, `prompt`, `env`, `cwd`).

## 2. Sự kiện chỉnh sửa revision mới cho task đang `REVIEW` (F05)

```json
{
  "schema_version": 1,
  "event_id": "evt-orch01-r02-2026122302",
  "event_type": "CHANGES_REQUESTED",
  "source": "gpt-chief-architect",
  "repository": "longnh59/ew_model",
  "control_branch": "control/agent-orchestration",
  "control_commit": "<40-hex-sha-cua-commit-revision>",
  "task_id": "ORCH-01",
  "revision_id": "R02",
  "base_review_commit": "<40-hex-sha-target-head-commit-hien-tai>",
  "instruction_file": ".agents/tasks/ORCH-01.md",
  "instruction_sha256": "<64-hex-sha256-raw-git-blob>",
  "approval_file": ".agents/approvals/ORCH-01-R02.json",
  "emitted_at": "2026-12-23T12:05:00Z"
}
```

- `event_type` revision hợp lệ: `CHANGES_REQUESTED`, `TASK_REVISION_READY`.
- Bắt buộc có `revision_id` mới chưa có trong `completed_revisions` của `.agents/status/<TASK_ID>.json`, `base_review_commit` khớp chính xác `target_head_commit` hiện tại và remote HEAD của `target_branch`, cùng phê duyệt độc lập khớp chính xác `revision_id` + `base_review_commit`.

## 3. Phê duyệt độc lập (`.agents/approvals/<TASK_ID>.json` hoặc `<TASK_ID>-<REV>.json`)

```json
{
  "schema_version": 1,
  "task_id": "ORCH-01",
  "revision_id": "R02",
  "base_review_commit": "<40-hex-sha-target-head-commit-hien-tai>",
  "repository": "longnh59/ew_model",
  "control_branch": "control/agent-orchestration",
  "control_commit": "<40-hex-sha-khop-chinh-xac-event>",
  "instruction_sha256": "<64-hex-sha256-raw-git-blob>",
  "approved": true,
  "approved_by": "repository_owner",
  "approved_at": "2026-12-23T12:05:00Z",
  "auto_approve_others": false
}
```

- Commit tạo/cập nhật tệp phê duyệt bắt buộc vượt qua `git verify-commit` và khớp `trusted_signers` (F01).
- `approved_by` không được thuộc nhóm agent/worker/bot.

## 4. Sự kiện đầu ra `REVIEW_READY` (`.agents/events/evt-<task_id>-review-ready-<ts>.json`)

```json
{
  "schema_version": 1,
  "event_id": "evt-orch-01-r02-review-ready-20261223050000",
  "event_type": "REVIEW_READY",
  "source": "antigravity-event-dispatcher",
  "repository": "longnh59/ew_model",
  "control_branch": "control/agent-orchestration",
  "control_commit": "<40-hex-sha>",
  "task_id": "ORCH-01",
  "revision_id": "R02",
  "execution_id": "exec-orch-01-r02-20261223-050000",
  "status": "REVIEW",
  "target_branch": "feat/orch01-event-driven-orchestration",
  "target_head_commit": "<40-hex-sha>",
  "instruction_sha256": "<64-hex-sha256>",
  "status_file": ".agents/status/ORCH-01.json",
  "report_file": ".agents/reports/ORCH-01_REPORT.md",
  "emitted_at": "2026-12-23T05:00:00Z",
  "auto_merge": false,
  "self_approved": false
}
```
