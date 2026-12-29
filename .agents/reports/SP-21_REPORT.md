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

---

## 6. Bổ sung SP-21.1 — Integration Correctness (F-104..F-108)

- **Base commit SP-21**: `acd10149dbe430cc662ad09ee9e41fc493b65672`
- **Code verified SHA**: `5bb86d085600f1bcf3e58ec11f8d8fc79b0c8d3d`
- **Final HEAD SHA**: `dc1d109b3788eb3dc7f62d268016de33f960f4ee` (nhánh `feat/sp21-om-governance`, không merge `main`, không force push)
- **Trạng thái**: **`REVIEW`** (dừng chờ Chief Architect thẩm định độc lập; không tự phê duyệt).

### Các commit SP-21.1
1. `8391e4d` — `fix(sp21.1): resolve F-104..F-108 integration correctness and add migration 008`
2. `7ae5447` — `fix(sp21.1): scope Playwright assertion to #mainView in F-104 check`
3. `5bb86d0` — `fix(sp21.1): wait for active asset tab before asserting empty incidents in Playwright`
4. `dc1d109` — `docs(sp21.1): record 4/4 GREEN CI run 52444614014 evidence in SP21_1_QA_REPORT.md`

### Tóm tắt RED → GREEN (`datamind_deploy/test_sp21_1_integration_correctness.py`)
- **RED baseline** (trước sửa): `Ran 5 tests in 4.084s — FAILED (failures=5)`
- **GREEN** (sau sửa): `Ran 18 tests in 17.045s — OK` (5/5 F-104..F-108 + 13/13 SP-21 gốc giữ nguyên assertion)
  - **F-104**: Cô lập monitor/incident/lịch sử tuyệt đối theo `asset_id`; đổi tên A, tạo B dùng lại FQN cũ, xóa A không rò rỉ dữ liệu sang B.
  - **F-105**: Bỏ dùng `primary_domain` đơn lẻ; đánh giá trên toàn bộ `domains[]` bất biến theo hoán vị, `DENY` thắng trên mọi miền, thiếu miền → `DEFAULT_DENY / MISSING_DOMAIN_DENIED`.
  - **F-106**: Định danh chuẩn 3 phần `(om_instance, entity_type, om_entity_id)`; tra cứu 2 phần mơ hồ trả `None` (fail-closed); bổ sung migration `008` UP/DOWN và helper `migrate_legacy_asset_ids` / `rollback_canonical_asset_ids`.
  - **F-107**: Đồng bộ `Team`, `User`, `Membership`, `Role` cùng catalog trong một giao dịch nguyên tử; thu hồi thành viên có hiệu lực cả `full` và `incremental`; lỗi giữa chừng rollback toàn bộ.
  - **F-108**: Thống nhất tham chiếu token bot với SP-19 (`OM_BOT_TOKEN` / `OM_JWT_TOKEN` + `om_trusted_root`); xóa sạch `OPENMETADATA_BOT_JWT` khỏi mã Python; không lộ token vào DB/log/response.

### Kết quả GitHub Actions (**4/4 GREEN**)
- **Run mã nguồn đã kiểm chứng (`5bb86d0`)**: [52444614014](https://github.com/longnh59/ew_model/actions/runs/52444614014) — **`conclusion: success`**
  - `test (3.11)`: `success` (`dq_ew=82`, `live_lab=63`, `datamind_deploy=258`, `benchmarks=48`, **tổng `451`**)
  - `test (3.13)`: `success` (`dq_ew=82`, `live_lab=63`, `datamind_deploy=258`, `benchmarks=48`, **tổng `451`**)
  - `sp13-postgres`: `success` (PostgreSQL 16 thật + migration `005..008` UP→DOWN→UP + F-105/F-106/F-107)
  - `sp13-browser`: `success` (Playwright: non-admin HTTP 403 `FORBIDDEN_INSPECT_OTHER_SUBJECT` + bảng B dùng lại FQN cô lập `0` sự cố, `0` monitor)

### Tài liệu SP-21.1 trên `feat/sp21-om-governance`
- `docs/SP21_1_FINDINGS.md`
- `docs/SP21_1_QA_REPORT.md`
- `docs/SP21_1_RELEASE_DECISION.md`
- `docs/SP21_ROLLBACK.md` (đã bổ sung rollback migration `008`)

---

## 7. Bổ sung SP-21.2 — Instance Isolation, Legacy Migration, Lifecycle & Ambiguity Rejection (F-109..F-112)

- **Base commit SP-21.1**: `dc1d109b3788eb3dc7f62d268016de33f960f4ee`
- **Code verified SHA**: `f54c584d214e26e703ca85fee48dac4f993944bf`
- **Final HEAD SHA**: `cdecd67374704eec5bc7f1291676e65a71b5cc96` (nhánh `feat/sp21-om-governance`, không merge `main`, không tạo nhánh mới, không force push)
- **Trạng thái**: **`REVIEW`** (dừng chờ Chief Architect thẩm định độc lập; không tự phê duyệt).

### Các commit SP-21.2
1. `423f14d` — `fix(sp21.2): resolve F-109..F-112 instance isolation, migration 008/009, lifecycle and FQN ambiguity`
2. `f54c584` — `fix(sp21.2): clean up PG16 F-110 legacy migration rows for repeated CI runs`
3. `cdecd67` — `docs(sp21.2): record 4/4 GREEN CI run 52449366223 evidence in SP21_2_QA_REPORT.md`

### Tóm tắt RED → GREEN (`datamind_deploy/test_sp21_2_isolation_and_migration.py`)
- **RED baseline** (trước sửa): `Ran 4 tests in 4.652s — FAILED (failures=3, errors=1)`
- **GREEN** (sau sửa): `Ran 4 tests in 4.700s — OK`; toàn bộ `datamind_deploy`: **262/262 OK** (`175.084s`).
  - **F-109**: Cô lập `membership`, `role`, `policy` và `snapshot expiry` theo `om_instance` (migration `009` thêm `sp21_om_policy_rule.om_instance` + `ix_sp21_pol_inst`).
  - **F-110**: SQL `008` (`DO $$` initdb-safe + ANSI SQL cho `sp21_om_policy_rule`) & Python helper `migrate_legacy_asset_ids` / `rollback_canonical_asset_ids` bảo toàn toàn bộ 5 bảng nghiệp vụ (`catalog`, `monitor`, `incident`, `plan`, `policy_rule`) + `history_90d` qua UP → lặp idempotent → DOWN → UP lại (SQLite + PostgreSQL 16).
  - **F-111**: Giữ tombstone `MISSING_IN_FULL_SNAPSHOT` khi user biến mất ở full snapshot; không suy diễn xóa ở incremental delta; từ chối ngay HTTP 403 `PRINCIPAL_INACTIVE_OR_REVOKED` trên phiên đang mở; rule `ALLOW` hết hạn trả `PERMISSION_EXPIRED` (không rơi xuống domain scope).
  - **F-112**: `_resolve_asset_strict` trả HTTP 409 `AMBIGUOUS_ASSET_FQN` (kèm `candidates`) khi FQN mơ hồ giữa ≥2 OM instance trên `get_asset_detail`, `resolve_deep_link`, `explain_access`, `preview_monitor_wizard`, `save_monitor`; `filter_lineage_graph` fail-closed; đồng bộ canonical `asset_id` xuyên suốt UI (`Explore`, `Grid`, `Assets`, `Monitor Wizard`, `Incident Detail`) và Scheduler.

### Kết quả GitHub Actions (**4/4 GREEN trên cả code commit lẫn FINAL HEAD**)
- **Run FINAL HEAD (`cdecd67`)**: [52450285288](https://github.com/longnh59/ew_model/actions/runs/52450285288) — **`conclusion: success` (4/4)**
- **Run mã nguồn đã kiểm chứng (`f54c584`)**: [52449366223](https://github.com/longnh59/ew_model/actions/runs/52449366223) — **`conclusion: success` (4/4)**
  - `test (3.11)`: `success` (`dq_ew=82`, `live_lab=63`, `datamind_deploy=262`, `benchmarks=48`, **tổng `455`**)
  - `test (3.13)`: `success` (`dq_ew=82`, `live_lab=63`, `datamind_deploy=262`, `benchmarks=48`, **tổng `455`**)
  - `sp13-postgres`: `success` (PostgreSQL 16 thật + migration `005..009` UP→DOWN→UP + F-109..F-112)
  - `sp13-browser`: `success` (Playwright: 2 instance trùng FQN & UUID → HTTP 409 `AMBIGUOUS_ASSET_FQN` + mở đúng chi tiết tài sản qua `data-open-asset-id`)

### Tài liệu SP-21.2 trên `feat/sp21-om-governance`
- `docs/SP21_2_FINDINGS.md`
- `docs/SP21_2_QA_REPORT.md`
- `docs/SP21_2_RELEASE_DECISION.md`
- `docs/SP21_ROLLBACK.md` (đã bổ sung rollback migration `008` + `009`)
