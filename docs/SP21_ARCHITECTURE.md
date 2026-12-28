# SP-21 — Kiến trúc Tổ chức, Danh mục & Kiểm soát quyền theo OpenMetadata

> **Tuyên bố ranh giới trung thực**: Tài liệu và mã nguồn SP-21 được kiểm chứng ngoại tuyến trên SQLite, HTTP loopback (mô phỏng hợp đồng OpenMetadata `1.5.4` và `2.1.0`), PostgreSQL 16 CI tạm thời và Chromium Playwright. **Chưa** xác minh trên OpenMetadata DEV/PROD thực tế; các chính sách `Q-26` vẫn giữ trạng thái **`OPEN_UNDECIDED`**.

## 1. Các thành phần chính

1. **Đồ thị tổ chức & danh tính (`SP21OrgIdentityGraph`)**
   - Hỗ trợ 5 cấp `teamType` của OpenMetadata: `Organization → BusinessUnit → Division → Department → Group`.
   - Kiểm tra và gắn cờ cấu trúc không hợp lệ (`CYCLE_REJECTED`, `ORPHAN_MISSING_PARENT`, `INVALID_LEVEL_SKIP`, trùng `om_team_id`) thay vì tự bỏ qua hoặc tự nâng quyền.
   - Bảo lưu **đầy đủ** đa nhóm và đa vai trò (`role_bindings[]`: `DIRECT`, `INHERITED` từ team mặc định và team tổ tiên). Loại bỏ cơ chế `_ROLE_RANK` chọn vai trò cao nhất làm căn cứ duy nhất trong `om_rest_iam_catalog.py`.
   - **Tách bạch khái niệm**: `BusinessUnit` chỉ là cấp tổ chức trong OpenMetadata — **`tenant_isolation_supported = False`** (không phải ranh giới cô lập multi-tenant hay domain dữ liệu).

2. **Kho danh mục hai hợp đồng (`SP21CatalogStore`)**
   - Phát hiện cấu hình hợp đồng tự động qua phiên bản `/api/v1/system/version`:
     - **`om_1_5`**: dùng trường `domain` đơn; báo rõ `unsupported_capabilities: ["multi_domain_on_assets", "data_products_inline_field", "effective_user_permission_evaluation"]`.
     - **`om_2_1`**: dùng trường `domains[]` đa miền và `dataProducts[]`; báo rõ `unsupported_capabilities: ["singular_domain_field", "owner_rule_validation_endpoint", "effective_user_permission_evaluation"]`.
   - Định danh ổn định **`asset_id` (`<entity_type>:<om_uuid>`)** độc lập với FQN: hai bảng trùng tên ở hai service không va chạm; khi đổi tên bảng, `previous_fqns` được lưu vết và liên kết monitor/incident/plan theo `asset_id` không bị đứt.
   - Phân trang nghiêm ngặt (`_fetch_all_strict`): chặn cursor lặp, trang rỗng bất thường khi còn `after`, và lỗi HTTP trang cuối. Snapshot mới chỉ được xuất bản nguyên tử (`status = PUBLISHED`) sau khi toàn bộ batch hợp lệ; khi lỗi, snapshot cũ giữ nguyên.

3. **Điểm quyết định quyền server-side (`SP21PolicyDecisionPoint`)**
   - Thứ tự đánh giá cố định:
     1. Chặn chưa xác thực (`401 UNAUTHENTICATED`), token bot đồng bộ (`403 BOT_TOKEN_FORBIDDEN_FOR_USER_AUTHZ`), tài khoản ngừng hoạt động/thu hồi (`403 PRINCIPAL_INACTIVE_OR_REVOKED`).
     2. Cấm đọc/xuất dòng dữ liệu thô (`403 RAW_ROW_ACCESS_FORBIDDEN`) đối với **mọi** vai trò kể cả Administrator.
     3. Kiểm tra `policy_version` và TTL của snapshot quyền (`403 POLICY_SNAPSHOT_EXPIRED`).
     4. Ở `production_mode=True`, từ chối an toàn (`403 UNVERIFIED_OM_USER_PERMISSIONS`) nếu quyền hiệu lực theo từng người dùng chưa được xác minh từ OpenMetadata thật.
     5. So khớp quy tắc (`asset_id`, `domain`, `all` và cả `ACTION_GROUPS`): **`DENY` ưu tiên hơn `ALLOW`**; quy tắc có điều kiện chưa hỗ trợ trả `UNVERIFIED_CONDITION`.
     6. Lớp quyền nghiệp vụ EW (`ROLE_PERMISSIONS` + giới hạn SP-20); vai trò chưa ánh xạ trả `Q26_ROLE_UNMAPPED`.
     7. Thiếu căn cứ hợp lệ → **`DEFAULT_DENY`**.
   - **Giải thích quyền (`explain_access`)**: non-admin chỉ được kiểm tra chính mình; nếu người hỏi không có quyền xem tài sản, metadata của tài sản bị che (`asset_metadata_redacted = True`, `asset_summary = None`) để chống oracle rò rỉ.

4. **Ràng buộc runtime & thực thi AI/Kế hoạch (`om_spm05_service.py`, `sp18_ai_plans_and_executor.py`)**
   - Bổ sung cột `asset_id`, `owner_team_id`, `oncall_team_id` trên `spm05_incident`, và `asset_id` trên `spm05_monitor`, `spm05_plan`. Chuyển toàn bộ 8 câu `INSERT` theo vị trí sang danh sách cột tường minh để tương thích nâng cấp schema.
   - Chuyển nhóm xử lý (`oncall_team_id`) không làm thay đổi `domain`, `owner_id`, `owner_team_id` và **không** mở rộng quyền truy cập.
   - Toàn bộ các API `my-workspace` (bao gồm KPI và audit lọc trước `LIMIT`), `data-health`, `assets/{fqn}`, `incidents`, `deeplink/resolve`, `ai-diagnose`, `ai/hub`, `monitors`, và `plans` đều đi qua `_pdp_allow`.
   - `sp18_ai_plans_and_executor.py` tái kiểm tra PDP sống trong `_check_actor_live_permission`, `confirm_manual_step`, `cancel_run` và `reconcile_run` (cả sau khi reconciler ngoài lock trả kết quả, trước khi ghi `EXECUTED`/`COMPLETED`).

## 2. API mới của SP-21

| Endpoint | Quyền | Chức năng |
|---|---|---|
| `GET /api/v2/explore/assets` | `view_asset` + PDP từng tài sản | Cây danh mục `Service → Database → Schema → Table`, lọc Domain/Service/Team/Data Product/quyền sở hữu, facets chỉ tính trên tập được phép |
| `GET /api/v2/governance/org` | `view_governance` | Trả `teams`, `users` (đa nhóm/vai trò), `roles` (`PROVISIONAL_Q26_OPEN`), `policies`, `snapshot`, `unsupported_capabilities` |
| `POST /api/v2/governance/permission-check` | Phiên hợp lệ (chỉ Admin kiểm tra người khác) | Giải thích lý do `ALLOW`/`DENY`/`DEFAULT_DENY`, liệt kê nguồn trực tiếp/kế thừa/DENY, chống lộ metadata |
| `POST /api/v2/governance/om-contract-sync` | `manage_sync` | Đồng bộ hợp đồng OM qua `OpenMetadataAdapter`; chế độ demo cho phép nạp `OM_CONTRACT_FIXTURE_DEMO` (chặn `403` ở production) |

## 3. Hạn chế đã biết & Quyết định còn mở

- **`Q-26`**: `OPEN_UNDECIDED` — ánh xạ `PROVISIONAL_OM_ROLE_MAP` chỉ là tạm thời, không dùng để tự phê duyệt chính thức.
- **OpenMetadata DEV thực tế**: Chưa kết nối, chưa xác minh cơ chế endpoint quyền hiệu lực theo từng người dùng (cổng `UNVERIFIED_OM_USER_PERMISSIONS` đang khóa fail-closed ở production).
- **Cô lập Multi-Tenant**: Không hỗ trợ; `BusinessUnit` không thay thế domain hay tenant.
