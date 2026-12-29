# SP-21.1 — Báo cáo phát hiện, nguyên nhân gốc và bằng chứng RED → GREEN (F-104..F-108)

- **Repository**: `longnh59/ew_model`
- **Nhánh**: `feat/sp21-om-governance`
- **Base commit (SP-21)**: `acd10149dbe430cc662ad09ee9e41fc493b65672`
- **Bộ kiểm thử hồi quy**: `datamind_deploy/test_sp21_1_integration_correctness.py`
- **Phạm vi**: Ngoại tuyến (SQLite + OpenMetadata HTTP loopback mô phỏng hợp đồng). Không dựng OpenMetadata thật, không sửa thuật toán DQ/ML trong `dq_ew`.

---

## Tóm tắt kết quả RED → GREEN

| Mã | Mức độ | Vấn đề gốc (SP-21) | RED (trước sửa) | GREEN (sau sửa) |
|---|---|---|---|---|
| **F-104** | CRITICAL | Liên kết monitor/incident/lịch sử còn trộn `asset_fqn` (`OR asset_fqn=?`, `_observed_asset_history` và `get_data_health`/`get_explore_assets` khóa theo FQN) nên bảng B dùng lại FQN cũ có nguy cơ nhận lịch sử/sự cố của bảng A | `FAIL` (`AssertionError: 0 != 1` trên `len(det_a["history_90d"])`) | `ok` |
| **F-105** | CRITICAL | Quyết định quyền dùng miền đơn (`primary_domain` / `domain`), bỏ sót các miền còn lại khi tài sản gắn nhiều miền; `DENY` trên miền thứ 2 không chặn được truy cập | `FAIL` (`AssertionError: True is not false` trên `deny_bf["allowed"]`) | `ok` |
| **F-106** | HIGH | `asset_id` chỉ có 2 phần (`entity_type:om_entity_id`), hai instance OpenMetadata trùng entity ID sẽ ghi đè lẫn nhau | `FAIL` (`AssertionError: unexpectedly None : om-inst-a canonical asset_id missing`) | `ok` |
| **F-107** | HIGH | `sync_from_adapter` chỉ lưu bảng catalog mà chưa đồng bộ cây tổ chức SP-21 (`Team`, `User`, `Membership`, `Role`) trong cùng một giao dịch nguyên tử | `FAIL` (`AssertionError: Items in the second set but not the first: 'grp-1', 'bu-1'`) | `ok` |
| **F-108** | HIGH | `sync_om_contract` đọc biến môi trường cũ `OPENMETADATA_BOT_JWT` thay vì cơ chế tham chiếu token và URL đã phê duyệt của SP-19 | `FAIL` (`AssertionError: Lists differ: ['om_spm05_service.py'] != []`) | `ok` |

---

## Chi tiết từng phát hiện

### F-104 — Cô lập liên kết monitor, incident và lịch sử tuyệt đối theo `asset_id`

- **Nguyên nhân gốc**:
  - `om_spm05_service.py`: `get_asset_detail` truy vấn `WHERE asset_id=? OR asset_fqn=?`.
  - `_observed_asset_history`, `_health_cell`, `get_data_health`, `get_explore_assets` sử dụng `asset_fqn` làm khóa gom/fallback lịch sử và đếm sự cố mở.
  - `_resolve_asset` kiểm tra fixture/catalog không ưu tiên tài sản `ACTIVE` khi tra cứu theo FQN, có thể để bảng A đã xóa che bóng bảng B đang hoạt động dùng lại FQN cũ.
  - `data_health_view.js` mở chi tiết tài sản chỉ truyền `fqn` (`data-open-asset`) thay vì định danh ổn định `asset_id`.
- **Thay đổi mã nguồn**:
  - `datamind_deploy/om_spm05_service.py`:
    - `_resolve_asset`: khi tra cứu theo FQN, ưu tiên bản ghi `ACTIVE` trong catalog; tra cứu trực tiếp bằng `asset_id` vẫn tìm thấy bản ghi `DELETED_IN_OM`.
    - `get_asset_detail`: truy vấn monitor/incident **chỉ** bằng `WHERE asset_id=?` (chỉ fallback `WHERE asset_id IS NULL AND asset_fqn=?` cho bản ghi cũ không có `asset_id`).
    - `_observed_asset_history`, `_health_cell`, `get_data_health`: khóa theo `asset_id` (`m.asset_id or m.asset_fqn`).
    - `get_explore_assets`: đếm `open_incident_count` / `p1_count` chỉ theo `it["asset_id"]`, bỏ fallback sang `it["fqn"]`.
  - `datamind_deploy/sp21_om_governance.py`: khi tài sản đổi FQN trong `sync_from_adapter`, cập nhật `asset_fqn` trên `spm05_monitor`, `spm05_incident`, `spm05_plan` nghiêm ngặt `WHERE asset_id=?`.
  - `datamind_deploy/static/spm05/data_health_view.js`: bổ sung `data-open-asset-id` bên cạnh `data-open-asset` (giữ tương thích selector hiện hữu) và truyền `asset_id` khi mở màn chi tiết.
- **Bằng chứng RED → GREEN**:
  - RED: `test_f104_rename_reuse_fqn_and_delete_never_leaks_links_or_history ... FAIL` (`AssertionError: 0 != 1`).
  - GREEN: `test_f104_rename_reuse_fqn_and_delete_never_leaks_links_or_history ... ok`.
  - Kiểm chứng Playwright bổ sung trong `datamind_deploy/sp13_browser.py` bước 6 (`pw-f104:table:pw-b` hiển thị `0` sự cố và `0` monitor).

### F-105 — Đánh giá quyền bất biến theo thứ tự `domains[]` và ưu tiên `DENY` trên mọi miền

- **Nguyên nhân gốc**:
  - `SP21PolicyDecisionPoint.evaluate` và `explain_access` chỉ nhận và khớp theo miền đầu tiên (`domain`/`primary_domain`). Khi tài sản thuộc `["banking", "finance"]`, chính sách `DENY` trên `finance` không kích hoạt nếu `banking` đứng trước.
  - `OpenMetadataRestIamCatalog.authorize` cũng chỉ kiểm tra `tbl["domain"]`.
- **Thay đổi mã nguồn**:
  - `datamind_deploy/sp21_om_governance.py`:
    - Thêm `extract_domain_set(domains, domain)` trả tập miền chuẩn hóa chữ thường, không trùng, đã sắp xếp (bất biến theo hoán vị).
    - `SP21PolicyDecisionPoint.evaluate`: hỗ trợ tham số `domains`, tự tải toàn bộ miền của tài sản nếu chưa truyền; mọi quy tắc phạm vi `domain` khớp nếu `sc_id` thuộc **bất kỳ** miền nào trong `eff_domains` (`DENY` thắng mọi `ALLOW`). Lớp kiểm tra phạm vi domain (Layer 3) trả `DEFAULT_DENY / MISSING_DOMAIN_DENIED` khi tài sản thiếu miền và người dùng không có quyền `"*"`.
    - Cập nhật `explain_access` và `filter_lineage_graph` truyền đầy đủ `domains`.
  - `datamind_deploy/om_rest_iam_catalog.py`: cập nhật `authorize()` đánh giá trên toàn bộ `domains[]` (bất biến theo thứ tự).
  - `datamind_deploy/om_spm05_service.py`: cập nhật `_pdp_allow`, `get_asset_detail`, `resolve_deep_link`, `get_data_health`, `get_explore_assets` bỏ cắt về `primary_domain` đơn lẻ trước khi gọi PDP.
- **Bằng chứng RED → GREEN**:
  - RED: `test_f105_multi_domain_order_invariant_and_deny_precedence ... FAIL` (`AssertionError: True is not false`).
  - GREEN: `test_f105_multi_domain_order_invariant_and_deny_precedence ... ok`.

### F-106 — Định danh tài sản chuẩn hóa theo `(om_instance, entity_type, om_entity_id)` và migration `008`

- **Nguyên nhân gốc**:
  - `sync_from_adapter` tạo khóa `asset_id = f"{etype}:{eid}"`, bỏ qua `om_instance`, dẫn tới ghi đè giữa hai máy chủ OpenMetadata cùng UUID.
- **Thay đổi mã nguồn**:
  - `deploy/migrations/up/008_sp21_1_canonical_asset_id_up.sql` & `deploy/migrations/down/008_sp21_1_canonical_asset_id_down.sql` (an toàn `/docker-entrypoint-initdb.d`, chỉ thao tác bảng `sp21_*`).
  - `datamind_deploy/sp21_om_governance.py`:
    - Thêm `canonical_asset_id(om_instance, entity_type, om_entity_id)`.
    - `SP21CatalogStore.get_asset_by_id(asset_id, *, om_instance=None)`: tra cứu chính xác khóa 3 phần; khóa 2 phần cũ chỉ giải quyết khi có `om_instance` hoặc khi chỉ duy nhất 1 instance sở hữu cặp `(om_entity_type, om_entity_id)` — **fail-closed (`None`)** khi mơ hồ giữa ≥ 2 instance.
    - Thêm `migrate_legacy_asset_ids()` và `rollback_canonical_asset_ids()` kèm ghi audit và xử lý xung đột an toàn.
    - `ensure_schema()` tạo `sp21_asset_id_migration_map` (SQLite) và chạy migration `008` (PostgreSQL).
  - `datamind_deploy/sp14_pg_backend.py`: bổ sung `008` vào chu trình `UP -> DOWN -> UP` trên PostgreSQL 16.
- **Bằng chứng RED → GREEN**:
  - RED: `test_f106_multi_instance_same_entity_id_isolation_and_migration ... FAIL` (`om-inst-a canonical asset_id missing`).
  - GREEN: `test_f106_multi_instance_same_entity_id_isolation_and_migration ... ok` (bao gồm kiểm chứng `EXPLICIT_DENY` chỉ chặn `om-inst-a`, không chặn `om-inst-b`, và kiểm chứng migrate → rollback).

### F-107 — Đồng bộ nguyên tử cây tổ chức SP-21 cùng catalog tài sản

- **Nguyên nhân gốc**:
  - `sync_from_adapter` lấy `raw_teams` và `raw_users` nhưng chỉ dùng để gắn nhãn `owners`, không ghi xuống `sp21_om_team` và `sp21_om_user_membership`.
  - `sync_openmetadata` cũng chưa nối sang `self.sp21.catalog.sync_from_adapter`.
- **Thay đổi mã nguồn**:
  - `datamind_deploy/sp21_om_governance.py`:
    - Bổ sung `commit: bool = True`, `replace_instance: bool = False`, `_locked: bool = False` và `_list_teams_unlocked` cho `SP21OrgIdentityGraph.ingest_teams` / `ingest_users`.
    - `SP21CatalogStore.sync_from_adapter` thực hiện **toàn bộ** bước ghi (teams, users, memberships, roles, assets, cập nhật FQN đổi tên theo `asset_id`, soft-delete khi `mode="full"`, publish snapshot) trong **một giao dịch DB duy nhất**; khi lỗi giữa chừng sẽ `rollback()` cả bảng tổ chức lẫn bảng catalog rồi mới ghi snapshot `FAILED`.
    - Đồng bộ tăng dần (`mode="incremental"`) xóa membership cũ của từng user có trong batch trước khi nạp lại, đảm bảo thu hồi thành viên có hiệu lực ngay lập tức.
  - `datamind_deploy/om_spm05_service.py`: `sync_openmetadata` gọi thêm `self.sp21.catalog.sync_from_adapter` khi `self.iam.adapter` sẵn có.
- **Bằng chứng RED → GREEN**:
  - RED: `test_f107_catalog_org_atomic_sync_revocation_incremental_and_mid_failure ... FAIL` (`AssertionError: Items in the second set but not the first: 'grp-1', 'bu-1'`).
  - GREEN: `test_f107_catalog_org_atomic_sync_revocation_incremental_and_mid_failure ... ok`.

### F-108 — Thống nhất tham chiếu token bot với SP-19, loại bỏ `OPENMETADATA_BOT_JWT`

- **Nguyên nhân gốc**:
  - `om_spm05_service.py:3174` đọc trực tiếp `os.environ.get("OPENMETADATA_BOT_JWT", "")` và bỏ qua kiểm tra máy chủ được phê duyệt `om_trusted_root` từ SP-19.
- **Thay đổi mã nguồn**:
  - `datamind_deploy/sp19_om_pilot.py`: thêm `resolve_approved_om_client_config(cfg, trusted_root, production)` tái sử dụng `validate_options` (`TOKEN_NAMES = ("OM_BOT_TOKEN", "OM_JWT_TOKEN")`), `root_url` và ghim `trusted_root`.
  - `datamind_deploy/om_spm05_service.py`: cập nhật `sync_om_contract` dùng `pilot.resolve_approved_om_client_config(...)`; trả `403 UNAPPROVED_SERVER` / `412 NO_CREDENTIAL` / `400 INVALID_CONFIG` mà không tạo kết nối mạng ra ngoài; xóa sạch tham chiếu `OPENMETADATA_BOT_JWT` khỏi toàn bộ mã Python (giữ duy nhất chuỗi placeholder tài liệu `CHANGE_ME_OPENMETADATA_BOT_JWT` tại `datamind_deploy/k8s/00-secret.yaml:11`). Không bao giờ ghi token vào DB, audit, log hoặc response.
- **Bằng chứng RED → GREEN**:
  - RED: `test_f108_unified_sp19_token_reference_and_no_secret_leak ... FAIL` (`['om_spm05_service.py'] != []`).
  - GREEN: `test_f108_unified_sp19_token_reference_and_no_secret_leak ... ok`.

---

## Log gốc phiên RED baseline (trước khi sửa mã sản xuất)

Lệnh: `python -W default -m unittest test_sp21_1_integration_correctness -v`

```text
Ran 5 tests in 4.084s

FAILED (failures=5)
- test_f104: AssertionError: 0 != 1
- test_f105: AssertionError: True is not false
- test_f106: AssertionError: unexpectedly None : om-inst-a canonical asset_id missing
- test_f107: AssertionError: Items in the second set but not the first: 'grp-1', 'bu-1'
- test_f108: AssertionError: Lists differ: ['om_spm05_service.py'] != []
```

## Log gốc phiên GREEN (sau khi sửa mã sản xuất)

Lệnh: `python -W default -m unittest test_sp21_1_integration_correctness test_sp21_om_governance -v`

```text
Ran 18 tests in 17.045s

OK
```
(5/5 bài kiểm thử mới `test_sp21_1_integration_correctness` + 13/13 bài kiểm thử SP-21 cũ không đổi assertion.)
