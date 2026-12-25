# Gói bàn giao cho Prompt 2 (Nghiệm thu độc lập bổ sung trên DEV)

## 1. Nhánh & SHA

- **Base SP-16:** `2114fd970b406c2e2647fc0731a4981a9d36d4c8` (`feat/sp16-database-navigation`)
- **SP-17:** `feat/sp17-om-source-import` (base của SP-18)
- **SP-18:** `feat/sp18-ai-action-plans` (gồm cả SP-17, SP-18 và gói bằng chứng `docs/qa_sp17_sp18/`)

## 2. Lệnh khởi động Operator Workspace cô lập (cổng 8766)

```bash
python datamind_deploy/om_workspace_server.py --mode spm05 --host 127.0.0.1 --port 8766 --db-dir /tmp/ew_qa_sandbox
```

Không dùng cổng `8765` (Live Lab). Không dùng danh tính demo cho Production.

## 3. Tài khoản kiểm thử Demo & Quyền chính

| Session ID | Vai | Phạm vi Domain | Quyền nổi bật |
|---|---|---|---|
| `sess-admin-sys` | Administrator | `*` | `manage_governance`, `configure_monitor`, `activate_monitor`, `execute_plan`, `approve_plan` (cấm tự duyệt) |
| `sess-de-bank` | Data Engineer | `banking`, `finance` | `configure_monitor`, `propose_plan`, `simulate_plan`, `remeasure_incident`, `close_incident` |
| `sess-st-fin` | Data Steward | `finance`, `banking` | `configure_monitor`, `propose_plan`, `verify_recovery` |
| `sess-own-bank` | Data Owner | `banking`, `finance` | `approve_plan`, `reject_plan`, `close_incident` |
| `sess-ops-core` | Data Platform Ops | `*` | `claim_incident`, `assign_incident`, `transfer_team`, `simulate_plan`, `execute_plan`, `remeasure_incident`, `close_incident` |
| `sess-mgr-exec` | Manager | `*` | Chỉ đọc (`view_workspace`, `view_data_health`, `view_incidents`, `view_governance`, `view_audit`) |
| `sess-de-tel` | Data Engineer | `telecom` | Dùng kiểm tra chặn chéo domain (`403`) |
| `sess-no-access` | NoAccess | `[]` | Dùng kiểm tra chặn toàn bộ (`403`) |

## 4. Cách tái tạo dữ liệu mới độc lập

- Sinh tệp SQLite tạm mới với bảng ngẫu nhiên, chèn 14 ngày sạch rồi 1 ngày lỗi (ví dụ `24/200` giá trị NULL = `0.12`).
- Tính tử số, mẫu số, tỷ lệ, độ lệch kỳ vọng bằng truy vấn độc lập **trước** khi gọi EW.
- Đăng ký nguồn trên `/#/sources` (Admin) → tạo monitor `DQ03-T01` → **chạy đủ 14 kỳ sạch qua scheduler** để hệ thống tự dựng baseline xác thực (`sp07_scheduler_run`) → chạy kỳ lỗi để sinh `incident_id` runtime.
- Không truyền mảng `baseline_history` thủ công làm kỳ vọng và không dùng lại `INC-003` cố định.

## 5. Điều kiện môi trường DEV cần bổ sung trước Pilot

1. Endpoint OpenMetadata REST thật + `OM_BOT_TOKEN` chỉ đọc.
2. PostgreSQL 16 + `psycopg` + chạy migration `deploy/migrations/up/001..006`.
3. Reverse proxy OIDC/SSO thật (loại bỏ demo switcher khi `production_mode=true`).
4. Khóa LLM thật + xác nhận chi phí để thử thách nonce động (`INFERENCE_VERIFIED`).
5. Kênh thông báo thật (khi `Q-58` được phê duyệt).
