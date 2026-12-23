# SP-06 · Đánh giá Mức Sẵn sàng Kết nối DEV & Giới hạn Còn Tồn tại

> **Kết luận trạng thái:** **Sẵn sàng thẩm định độc lập SP-05B để chuẩn bị bước vào kiểm chứng có kiểm soát trên DEV (`SP-06`).** **CHƯA ĐẠT điều kiện triển khai Pilot/Production (`SP-07`)** cho đến khi giải tỏa hết các hạng mục `BLOCKED` bên dưới và chốt chính thức các quyết định nghiệp vụ mở.

## 1. Các hạng mục đã hoàn thiện ở Offline (SP-01 → SP-05B)

- Hợp đồng `TestCase` / `TestCaseResult` theo tham chiếu `OM 4285f6e` (`preview_test_result`, 13-digit ms, chỉ số tổng hợp hữu hạn).
- Máy trạng thái sự cố chịu lỗi: nâng cấp ưu tiên `P3→P2→P1`, chống hạ cấp ngoài chính sách, chống ghi đè bằng sự kiện cũ, hiệu chỉnh cùng timestamp (`event_version`), tách correlation/occurrence, hợp nhất downstream impacts.
- Outbox bền vững trên SQLite đĩa: tách `processing_attempts`/`write_attempts`, backoff + giới hạn retry + DLQ có audit, đối soát nội dung + phiên bản, lease nguyên tử `BEGIN IMMEDIATE` cho 2 worker đồng thời, phục hồi crash, rollback v2→v1 bảo toàn dữ liệu.
- IAM & Governance: default-deny khi thiếu/sai domain, evidence gắn `asset_id` đã xác thực, không suy quyền từ owner, kiểm tra quyền người/nhóm nhận việc, đổi nhóm/thu hồi quyền tức thời, audit before/after.
- AI chỉ đọc: tính facts động (12 fixture nghiệp vụ), không tự thay `F-01`, không khẳng định nguyên nhân gốc, allowlist LLM payload, chặn PII/SQL, fallback mất LLM.
- Luồng xuyên suốt dùng **EW Engine thật** + Workspace 9 màn hình dữ liệu động (xác minh 0 lỗi console và 0 tràn ngang ở `1366x768`, `1440x900`, `1920x1080`).

## 2. Những giới hạn còn tồn tại (bắt buộc xử lý tại SP-06 trên DEV)

| Mã | Giới hạn / Hạng mục `BLOCKED` | Tác động | Yêu cầu xác minh tại SP-06 |
|---|---|---|---|
| **DEV-01** | Phiên bản OpenMetadata & đường dẫn API v1 thực tế | `FakeOMTransport` mô phỏng theo `OM 4285f6e`; phiên bản trên Datamind có thể khác field/endpoint. | Gọi read-only `GET /api/v1/system/version`, đối chiếu `OM_API_PATHS` và JSON schema thật. |
| **DEV-02** | SSO / IdP thật & cơ chế thu hồi phiên | Backend offline dùng bảng `sessions` trong bộ nhớ; chưa tích hợp OIDC/JWT của hạ tầng Datamind. | Xác minh xác thực OIDC/Proxy thật và SLA thu hồi phiên. |
| **DEV-03** | Quyền tối thiểu của Bot đồng bộ trên OM DEV | Chưa chứng minh HTTP 403 thực tế khi bot gọi API ngoài phạm vi trên máy chủ OM. | Thử nghiệm âm với token bot thật trên môi trường DEV. |
| **DEV-04** | Reverse Proxy & Deep-link từ OM sang bằng chứng EW | Chưa có proxy/CORS thật để kiểm tra chặn URL trực tiếp liên miền. | Kiểm tra HTTP 403 khi tài khoản ngoài phạm vi mở deep-link EW trực tiếp. |
| **DEV-05** | Hành vi máy chủ `autoCloseIncident` & Tasks API | OM thật có thể tự đóng incident khi nhận `Success` nếu cấu hình mặc định bật. | Gửi `Failed` rồi `Success` trên bảng sandbox DEV để xác nhận hành vi máy chủ. |
| **DEV-06** | Chuyển DDL `om_id_map`, `om_outbox`, `om_governance_audit` sang PostgreSQL | Offline đang chạy SQLite; hạ tầng Datamind dùng PostgreSQL (`datamind_deploy/pg_store.py`). | Viết migration PostgreSQL + kiểm thử khóa hàng (`SELECT ... FOR UPDATE SKIP LOCKED`) tại SP-06. |
| **DEV-07** | Xác nhận CI trên Python 3.11 và 3.13 | Máy cục bộ chỉ có Python `3.12.13`; đã cập nhật `.github/workflows/ci.yml`. | Xác nhận GitHub Actions xanh 100% trên cả hai bản `3.11` và `3.13`. |

## 3. Các quyết định nghiệp vụ chưa chốt (KHÔNG tự quyết định)

| Mã | Nội dung cần cấp có thẩm quyền phê duyệt | Trạng thái hiện tại trong mã |
|---|---|---|
| **Q-26** | Ma trận phân quyền chính thức giữa `viewer`, `operator`, `steward`, `admin` và `bot_sync` theo từng domain/nhóm. | Đề xuất cấu hình (`PROPOSED_PENDING_Q26` trong `om_iam_catalog.py:19`). |
| **Q-59** | Chính sách đóng sự cố khi đo lại `Success`: có cho phép tự đóng hay bắt buộc đóng thủ công sau khi kiểm tra downstream; ai có quyền đóng ngoại lệ. | Cấu hình được qua `IncidentPolicy` (`CONFIGURABLE_PENDING_Q59` trong `om_offline_sync.py:39-49`), mặc định an toàn là **không tự đóng**. |
| **Policy hạ cấp ưu tiên** | Có cho phép tự động hạ `P1 → P2/P3` khi mức độ giảm hay giữ mức ưu tiên cao nhất đến khi đóng. | Cấu hình qua `IncidentPolicy.allow_priority_downgrade` (mặc định `False`). |
| **Retry & DLQ SLA** | Giá trị chính thức của `base_backoff_ms`, `max_retries`, `lease_ms` và quy trình cảnh báo khi bản ghi P1 vào `om_dead_letter_queue`. | Tham số hóa hoàn toàn trên `OfflineIntegrationWorker.__init__`. |

## 4. Điều kiện dừng (Stop Conditions)

Dừng ngay tại SP-06 và **không tiến sang SP-07** nếu:
1. Bất kỳ kiểm chứng `DEV-01`..`DEV-07` nào `FAIL`.
2. `Q-26` hoặc `Q-59` chưa có phê duyệt chính thức.
3. Chưa diễn tập thành công quy trình quay lui (`publisher_enabled=False`, `rollback_hardening_v2`, `git revert`) trên môi trường DEV.
