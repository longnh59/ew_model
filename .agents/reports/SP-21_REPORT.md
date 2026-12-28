# SP-21 — Báo cáo bàn giao thẩm định (`REVIEW`)

- **Task**: `SP-21` — Tổ chức, tài sản và quyền truy cập theo OpenMetadata
- **Nhánh bàn giao**: `feat/sp21-om-governance` ([mở trên GitHub](https://github.com/longnh59/ew_model/tree/feat/sp21-om-governance))
- **Base commit**: `3bbbe3ea779173319f307f2fb577ae802b008bdb` (`feat/sp20-account-ux`)
- **Final HEAD SHA**: `acd10149dbe430cc662ad09ee9e41fc493b65672` (KHÔNG merge `main`, KHÔNG force push)
- **Control commit verified**: `0b49d57073d66f6a65693f5cccd8ed45ddd3757e` (`instruction_sha256` khớp byte-exact: `94b41165c9757d56c650eb9d381c12ff7d8ff651eef288a6a37245cda655fea6`)
- **Trạng thái hiện tại**: **`REVIEW`** (dừng chờ Chief Architect thẩm định; chưa tạo `.agents/approvals/SP-21.json`)

## 1. Các commit trên `feat/sp21-om-governance`

1. `9e5cde7` — `feat(sp21): add OM org hierarchy, dual-version catalog, PDP and migration 007`
2. `dcc5631` — `feat(sp21): enforce PDP across runtime APIs, executor guards and explicit INSERTs`
3. `fbb85da` — `feat(sp21): add Explore view, 4-tab asset detail and 5 OM governance tabs`
4. `7565c26` — `test(sp21): add A01-A12 suite, PG16/Playwright checks, screenshots and SP-21 docs`
5. `a67fe2a` — `fix(sp21): keep migration 007 initdb-safe on PG16 and use #loginUser/#loginDemo in Playwright`
6. `690ffe9` — `fix(sp21): target visible .explore-results button and deterministic wait in Playwright`
7. `acd1014` — `docs(sp21): record 4/4 GREEN CI run 52259637005 evidence in SP21_QA_REPORT.md`

## 2. Kết quả GitHub Actions (**4/4 GREEN**)

- **Run cuối (HEAD `acd1014`)**: [52260686331](https://github.com/longnh59/ew_model/actions/runs/52260686331) — **`conclusion: success`**
- **Run mã nguồn trước cập nhật QA doc (`690ffe9`)**: [52259637005](https://github.com/longnh59/ew_model/actions/runs/52259637005) — **`conclusion: success`**

| Job | Kết quả | Chi tiết thực tế từ annotations |
|---|---|---|
| `test (3.11)` | `success` | `dq_ew=82`, `live_lab=63`, `datamind_deploy=253`, `benchmarks=48`, **tổng `446`** |
| `test (3.13)` | `success` | `dq_ew=82`, `live_lab=63`, `datamind_deploy=253`, `benchmarks=48`, **tổng `446`** |
| `sp13-postgres` | `success` | PostgreSQL 16 thật + Compose + migration `007` UP→DOWN→UP + `UNVERIFIED_OM_USER_PERMISSIONS` + SP-21 A02 |
| `sp13-browser` | `success` | Playwright Chromium: `Khám phá dữ liệu`, chi tiết tài sản 4 tab giữ bộ lọc, 5 tab OM + `Vì sao có quyền?` (`RAW_ROW_ACCESS_FORBIDDEN`), 4 viewport (`390/1024/1366/1920`), A03, A09 |

## 3. Tóm tắt hạng mục SP-21.1 – SP-21.7 & A01 – A12

- **SP-21.1**: `SP21OrgIdentityGraph` 5 cấp, kiểm tra chu trình/thiếu cha/bỏ cấp/trùng ID, bỏ `_ROLE_RANK` cắt bỏ vai trò, lưu đầy đủ `role_bindings[]` (direct + inherited), `BusinessUnit != Tenant != Domain`, backup/restore giới hạn SP-20 (`A12`).
- **SP-21.2**: `SP21CatalogStore` hỗ trợ song song hợp đồng `om_1_5` (`domain`) & `om_2_1` (`domains[]`, `dataProducts[]`), khóa `asset_id` ổn định khi đổi FQN hoặc trùng tên giữa 2 service (`A04`, `A05`), rollback nguyên tử khi lỗi trang cuối / cursor lặp (`A06`), `DELETED_IN_OM`, `unsupported_capabilities[]`.
- **SP-21.3**: `SP21PolicyDecisionPoint` (`DENY > ALLOW > DEFAULT_DENY`), 5 nhóm thao tác `ACTION_GROUPS`, cấm `view_raw_rows`, cấm token bot đồng bộ cho kiểm quyền user (`A07`), `UNVERIFIED_CONDITION`, fail-closed `UNVERIFIED_OM_USER_PERMISSIONS` ở production (`A09`), `explain_access` ẩn metadata ngoài quyền (`A02`).
- **SP-21.4**: Giao diện Operator Workspace (`Khám phá dữ liệu`, chi tiết tài sản 4 tab giữ bộ lọc khi quay lại, 5 tab `Quản trị OM` chỉ đọc: `Cây tổ chức`, `Người dùng`, `Vai trò`, `Chính sách`, `Vì sao có quyền?`), responsive `390/1024/1366/1920 px`, `Cache-Control: no-store` cho static `.html/.js/.css`.
- **SP-21.5**: Gắn `asset_id`, `owner_team_id`, `oncall_team_id`; lọc PDP đồng bộ qua list/KPI/health/detail/lineage/audit (trước `LIMIT`)/AI hub/deeplink (`A01`); tách `owner` và `oncall_team_id` (`A11`); AI tách rõ `412`/`403`/`503` không sinh chẩn đoán giả (`A10`); chuyển toàn bộ 8 `INSERT` theo vị trí sang danh sách cột tường minh.
- **SP-21.6**: Tái kiểm tra PDP sống trong `sp18_ai_plans_and_executor.py` (`_check_actor_live_permission`, `confirm_manual_step`, `cancel_run`, `reconcile_run` cả sau reconciler ngoài lock trước khi ghi `EXECUTED`/`COMPLETED`) (`A08`).
- **SP-21.7**: `test_sp21_om_governance.py` (13/13 OK), PG16 CI (`sp14_pg_backend.py`), Playwright CI (`sp13_browser.py`), và bộ 5 tài liệu tại `docs/`.

## 4. Tài liệu đính kèm trên `feat/sp21-om-governance`

- `docs/SP21_OPENMETADATA_PLAN.md` (bản sao byte-exact của `.agents/tasks/SP-21.md`)
- `docs/SP21_TRACEABILITY.md`
- `docs/SP21_ARCHITECTURE.md`
- `docs/SP21_QA_REPORT.md`
- `docs/SP21_ROLLBACK.md`
- `docs/screenshots/sp21/before_governance_baseline.png`, `docs/screenshots/sp21/after_explore_390.png`

## 5. Ranh giới & quyết định mở

- **`Q-26`**: giữ nguyên `OPEN_UNDECIDED` (ánh xạ vai trò chỉ là tạm thời).
- **OpenMetadata DEV/PROD thật**: chưa kết nối, chưa xác minh endpoint quyền hiệu lực theo từng người dùng (đang fail-closed ở production).
- **Cô lập Multi-Tenant**: `tenant_isolation_supported = False`; `BusinessUnit` không phải tenant.
- Không sửa `tasks.json`, `SP-06`, hay `.agents/approvals/`.
