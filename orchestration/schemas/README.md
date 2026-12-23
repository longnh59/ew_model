# Schema Điều Phối Hướng Sự Kiện (ORCH-01)

Mọi tệp dưới `.agents/events/` và `.agents/approvals/` nằm trên nhánh `control/agent-orchestration`, được đọc trực tiếp từ raw Git blob (`git cat-file blob`) để tránh biến đổi CRLF và chống giả mạo working tree.

## 1. Sự kiện đầu vào (`.agents/events/<event_id>.json`)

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

- `event_type` đầu vào hợp lệ: `TASK_DISPATCH`, `TASK_READY`, `APPROVAL_GRANTED`.
- Cấm tuyệt đối mọi khóa chứa câu lệnh (`command`, `cmd`, `shell`, `script`, `exec`, `eval`, `args`, `cli_flags`, `prompt`, `env`, `cwd`).

## 2. Phê duyệt độc lập (`.agents/approvals/<TASK_ID>.json`)

```json
{
  "schema_version": 1,
  "task_id": "SP-07",
  "repository": "longnh59/ew_model",
  "control_branch": "control/agent-orchestration",
  "control_commit": "<40-hex-sha-khop-chinh-xac-event>",
  "instruction_sha256": "<64-hex-sha256-raw-git-blob>",
  "approved": true,
  "approved_by": "repository_owner",
  "approved_at": "2026-12-23T12:00:00Z",
  "auto_approve_others": false
}
```

- Commit tạo/cập nhật tệp phê duyệt bắt buộc vượt qua `trusted_source_anchor` (author/committer hợp lệ + chữ ký `gpgsig`).
- `approved_by` không được thuộc nhóm agent/worker/bot.

## 3. Sự kiện đầu ra `REVIEW_READY` (`.agents/events/evt-<task_id>-review-ready-<ts>.json`)

```json
{
  "schema_version": 1,
  "event_id": "evt-orch-01-review-ready-20261223050000",
  "event_type": "REVIEW_READY",
  "source": "antigravity-event-dispatcher",
  "repository": "longnh59/ew_model",
  "control_branch": "control/agent-orchestration",
  "control_commit": "<40-hex-sha>",
  "task_id": "ORCH-01",
  "execution_id": "exec-orch01-20261223-113000",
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
