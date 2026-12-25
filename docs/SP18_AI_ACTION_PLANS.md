# SP-18 — Từ phản hồi AI đến phương án hành động có người duyệt & thực thi có giới hạn

Nhánh: `feat/sp18-ai-action-plans` (dựa trên SP-17 `f05739872ee83baee421dd2d5707bffa40b4b1e0`).

## 1. Kiến trúc & Sơ đồ trạng thái

Module chính: [`datamind_deploy/sp18_ai_plans_and_executor.py`](../datamind_deploy/sp18_ai_plans_and_executor.py).
Migration PostgreSQL 16: `deploy/migrations/up/006_sp18_ai_plans_and_runs_up.sql` / `down/006_sp18_ai_plans_and_runs_down.sql`.

Tách bạch **vòng đời kế hoạch** (`sp18_plan_revision`) khỏi **vòng đời lần chạy** (`sp18_execution_run`):
- **Kế hoạch:** `DRAFT` -> `PENDING_APPROVAL` -> `APPROVED` / `REJECTED` -> `SIMULATED` -> `VERIFIED` / `CANCELLED`.
  - Chỉnh sửa nội dung sau duyệt tăng `version`, tính lại `canonical_hash` (SHA-256), hủy hiệu lực duyệt cũ và đưa về `DRAFT`.
  - Người duyệt (`Data Owner` / `Administrator`) không bao giờ tự duyệt kế hoạch của chính mình (`403`) và không đọc được hội thoại chat riêng của người lập (`private_chat_shared: false`).
- **Lần chạy:** `QUEUED` -> `CLAIMED` -> `RUNNING` -> `COMPLETED` / `FAILED` / `CANCELLED` / `BLOCKED` / `NEEDS_RECONCILE`.
  - Claim nguyên tử theo `fencing_token` + `lease_expires_at` (chống 2 worker chạy trùng).
  - Mất phản hồi sau khi job ngoài đã nhận chuyển sang `NEEDS_RECONCILE` — bắt buộc đối soát trước khi thử lại.

## 2. Danh sách công cụ cho phép (Allowlist)

| Tool code | Phân loại | Mặc định | Tác dụng phụ |
|---|---|---|---|
| `check_registered_source` | Chẩn đoán | Bật | Chỉ đọc kết nối đã đăng ký |
| `remeasure_monitor_period` | Xác minh | Bật | Chỉ đọc kỳ phát sinh sự cố |
| `verify_downstream_impact` | Xác minh | Bật | Chỉ đọc lineage downstream |
| `rerun_isolated_registered_job` | Khắc phục cô lập | **Tắt mặc định** | Chỉ chạy đích thử nghiệm cô lập khi được đăng ký, duyệt đúng phiên bản và `confirm_execution=true` |

Cấm tuyệt đối LLM tự đăng ký công cụ, chọn credential, chạy SQL ghi hoặc shell tùy ý.

## 3. Hợp đồng API

| Method | Path | Quyền | Ghi chú |
|---|---|---|---|
| `POST` | `/api/v2/incidents/{id}/plans/from-ai` | `propose_plan` | Tạo nháp `DRAFT` từ `message_id` (personal) hoặc `session_key` (gateway), chống lặp bằng `idempotency_key` |
| `GET` | `/api/v2/plans/{id}` | `view_incidents` | Nội dung chia sẻ, `revisions`, `diff_from_previous`, `runs` (`private_chat_shared: false`) |
| `PATCH` | `/api/v2/plans/{id}` | `propose_plan` | Tạo phiên bản mới, tính lại `canonical_hash`, vô hiệu hóa duyệt cũ |
| `POST` | `/api/v2/plans/{id}/transition` | Theo hành động | Kiểm tra `expected_version`/`expected_hash` (`409`), chặn `SIMULATED -> VERIFIED` thiếu đo lại thật |
| `POST` | `/api/v2/plans/{id}/dry-run` | `simulate_plan` | Kiểm tra điều kiện thật, không sửa dữ liệu nguồn |
| `POST` | `/api/v2/plans/{id}/execute` | `execute_plan` | Chỉ `APPROVED`/`SIMULATED`, khớp version/hash, yêu cầu `confirm_execution` cho job cô lập |
| `GET` | `/api/v2/plans/{id}/runs` | `view_incidents` | Lịch sử lần chạy |
| `POST` | `/api/v2/plan-runs/{id}/cancel` | `execute_plan` | Hủy tác vụ |
| `POST` | `/api/v2/plan-runs/{id}/reconcile` | `execute_plan` | Đối soát tác vụ `NEEDS_RECONCILE` |

## 4. Rollback & Giới hạn

- Rollback schema PostgreSQL: `deploy/migrations/down/006_sp18_ai_plans_and_runs_down.sql`.
- Trong môi trường không có khóa LLM thật và phê duyệt chi phí, nhánh suy luận AI thương mại ghi nhận `BLOCKED`; kiểm thử đơn vị dùng test double giao thức gắn nhãn `PROTOCOL_DOUBLE` và kiểm thử độc lập phần còn lại bằng phương án thủ công.
