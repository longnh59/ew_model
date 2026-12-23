# Phê Duyệt Độc Lập (`.agents/approvals/`)

Thư mục này chứa các tệp phê duyệt độc lập `.agents/approvals/<TASK_ID>.json` do chủ sở hữu repository ký commit (`gpgsig`) trên nhánh `control/agent-orchestration`.

- Agent/worker tuyệt đối không được tạo tệp phê duyệt cho chính mình (`approved_by` thuộc danh sách cấm sẽ bị dispatcher từ chối).
- Mỗi phê duyệt phải khớp chính xác `task_id`, `repository`, `control_branch`, `control_commit`, `instruction_sha256` và đặt `auto_approve_others: false`.
