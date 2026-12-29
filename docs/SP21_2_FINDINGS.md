# SP-21.2 — Báo cáo phát hiện hệ thống, nguyên nhân gốc và bằng chứng RED → GREEN (F-109..F-112)

- **Repository**: `longnh59/ew_model`
- **Nhánh**: `feat/sp21-om-governance`
- **Base commit (SP-21.1)**: `dc1d109b3788eb3dc7f62d268016de33f960f4ee`
- **Bộ kiểm thử hồi quy**: `datamind_deploy/test_sp21_2_isolation_and_migration.py`
- **Phạm vi**: Ngoại tuyến (SQLite + OpenMetadata HTTP loopback + kiểm thử PG16 & Playwright trên GitHub Actions). Không sửa thuật toán DQ/ML trong `dq_ew`.

---

## Tóm tắt kết quả RED → GREEN

| Mã | Mức độ | Nguyên nhân hệ thống (SP-21.1) | RED (trước sửa) | GREEN (sau sửa) |
|---|---|---|---|---|
| **F-109** | CRITICAL | `sp21_om_policy_rule` thiếu cột `om_instance`; `evaluate()` trộn teams/roles/policy/snapshot expiry xuyên giữa các instance | `ERROR` (`TypeError: add_policy_rule() got an unexpected keyword argument 'om_instance'`) | `ok` |
| **F-110** | CRITICAL | SQL migration `008` chỉ cập nhật `sp21_om_asset_catalog` mà bỏ sót `spm05_monitor`, `spm05_incident`, `spm05_plan`, `sp21_om_policy_rule`; helper Python bỏ qua đối soát map đã tồn tại | `FAIL` (`AssertionError: 0 not greater than or equal to 1`) | `ok` |
| **F-111** | HIGH | `ingest_users(..., replace_instance=True)` xóa trắng bản ghi user biến mất thay vì giữ tombstone thu hồi; `evaluate()` không kiểm tra trạng thái sống theo `om_instance` cho phiên đang hoạt động; rule `ALLOW` hết hạn vẫn rơi xuống kiểm tra domain scope | `FAIL` (`AssertionError: 200 != 403`) | `ok` |
| **F-112** | CRITICAL | `_resolve_asset()` và các API (`get_asset_detail`, `resolve_deep_link`, `explain_access`, `preview_monitor_wizard`, `save_monitor`, `filter_lineage_graph`) âm thầm chọn phần tử đầu tiên khi 2 instance trùng FQN & entity ID | `FAIL` (`AssertionError: 200 != 409`) | `ok` |

---

## Rà soát hệ thống & thay đổi theo từng lỗi

### F-109 — Cô lập tuyệt đối membership, role, policy và snapshot expiry theo `om_instance`
- **Migration `009`**: `deploy/migrations/up/009_sp21_2_instance_isolation_up.sql` & `down/009_sp21_2_instance_isolation_down.sql` thêm `sp21_om_policy_rule.om_instance` (+ index `ix_sp21_pol_inst`) và `sp21_om_user_membership.sync_status`.
- **`datamind_deploy/sp21_om_governance.py`**:
  - Thêm `parse_canonical_asset_id(asset_id)`.
  - Thêm `get_user_effective_roles(user_id, om_instance=...)`, `get_user_lifecycle(user_id, om_instance=...)`, lọc `user_active=1 AND user_deleted=0` trên `get_user_effective_teams`.
  - `SP21PolicyDecisionPoint`: bổ sung `om_instance` cho `add_policy_rule` (tự suy từ canonical `asset_id` nếu không truyền), `list_policy_rules(om_instance=...)`, `set_policy_snapshot_expiry(..., om_instance=...)` (theo từng instance, kết hợp ngưỡng nghiêm ngặt nhất nếu có cả global expiry).
  - `evaluate()` phân giải `target_instance` từ tham số, canonical `asset_id` hoặc bản ghi catalog, chỉ lấy team/role/policy/expiry thuộc `target_instance` — thay đổi thành viên tại instance A tuyệt đối không ảnh hưởng instance B.
- **`datamind_deploy/om_spm05_service.py`**: `get_explore_assets` gắn `om_instance` cho từng item và lọc `my_team` theo đúng `om_instance` của item đó.

### F-110 — Migration `008` (SQL + Python helper) bảo toàn toàn bộ liên kết nghiệp vụ SP-21 cũ
- **`datamind_deploy/sp08_runtime_core.py`**: nâng cấp `_split_sql_statements` tôn trọng block dollar-quoted `$$ ... $$` của PostgreSQL.
- **`deploy/migrations/up/008_sp21_1_canonical_asset_id_up.sql` & `down/008_sp21_1_canonical_asset_id_down.sql`**:
  - Cập nhật `sp21_om_policy_rule` (`resource_scope_type='asset_id'`) bằng ANSI SQL (tương thích cả SQLite shim `test_f81` lẫn PostgreSQL 16).
  - Thêm block `DO $$ ... END $$;` kiểm tra `to_regclass(...) IS NOT NULL` cho `spm05_monitor`, `spm05_incident`, `spm05_plan` để cập nhật/rollback ngay trong SQL trên PostgreSQL 16 mà vẫn an toàn trong `/docker-entrypoint-initdb.d`.
- **`datamind_deploy/sp21_om_governance.py`**:
  - `migrate_legacy_asset_ids()` vừa chuyển đổi các dòng catalog 2 phần chưa migrate, vừa **luôn đối soát idempotent** toàn bộ bản ghi không xung đột trong `sp21_asset_id_migration_map` sang cả 4 bảng tham chiếu (`spm05_monitor`, `spm05_incident`, `spm05_plan`, `sp21_om_policy_rule`).
  - `rollback_canonical_asset_ids()` khôi phục đồng bộ cả 5 bảng khi không gây xung đột khóa chính.
- **Bảo toàn dữ liệu & lịch sử đo**: kiểm chứng đầy đủ chu trình SQL `008` → helper Python → chạy lặp idempotent → `DOWN` → `UP` lại giữ nguyên monitor, incident, plan, policy và `history_90d` (SQLite + PG16 CI).

### F-111 — Vòng đời user, phân biệt full snapshot / incremental delta & rule hết hạn
- **`datamind_deploy/sp21_om_governance.py`**:
  - `ingest_users`: ghi nhận `sync_status` (`ACTIVE`, `INACTIVE_IN_OM`, `DELETED_IN_OM`, `MISSING_IN_FULL_SNAPSHOT`). Khi `replace_instance=True` (full snapshot), giữ lại dòng tombstone cho mọi user từng tồn tại nhưng biến mất khỏi payload. Khi `replace_instance=False` (incremental delta), **không bao giờ** suy diễn xóa user vắng mặt trong delta.
  - `evaluate()`: kiểm tra `get_user_lifecycle(uid, om_instance=target_instance)` trực tiếp trong DB — lập tức từ chối HTTP 403 `PRINCIPAL_INACTIVE_OR_REVOKED` ngay trên phiên đang mở.
  - Khi quy tắc `ALLOW` có `require_explicit_allow=True` đã hết hạn (`expires_at_ms < now_ms`), trả `PERMISSION_EXPIRED` (HTTP 403), tuyệt đối không rơi xuống tầng kiểm tra domain scope.

### F-112 — Từ chối FQN mơ hồ (`409 AMBIGUOUS_ASSET_FQN`) & đồng bộ canonical `asset_id` xuyên suốt
- **`datamind_deploy/sp21_om_governance.py`**: thêm `SP21CatalogStore.find_active_by_fqn(fqn, om_instance=...)`; `explain_access` trả `409 AMBIGUOUS_ASSET_FQN` kèm `candidates`; `filter_lineage_graph(..., om_instance=...)` loại bỏ (fail-closed) node FQN mơ hồ nếu thiếu `om_instance`.
- **`datamind_deploy/om_spm05_service.py`**: thêm `_resolve_asset_strict(asset_key, om_instance=...)` trả `409 AMBIGUOUS_ASSET_FQN` (kèm danh sách `candidates`), áp dụng đồng bộ trên `get_asset_detail`, `resolve_deep_link`, `preview_monitor_wizard`, `save_monitor`, `check_permission_explain`. Đồng thời sửa lỗi `NOT NULL constraint failed: spm05_monitor.tier` khi tạo monitor cho tài sản OM không gắn tag Tier (mặc định `tier=3`).
- **`datamind_deploy/om_workspace_server.py`**: `_v2_deeplink_resolve` nhận thêm query `asset_id` và `om_instance`.
- **`datamind_deploy/sp07_config_and_scheduler.py`**: ghép sự cố đang mở theo `monitor_id + asset_id` (fallback FQN chỉ khi `asset_id IS NULL`) và ưu tiên định tuyến owner theo `asset_id`.
- **Giao diện (`static/spm05/`)**:
  - `data_health_view.js`: hiển thị badge `om_instance` tại Explore; truyền `data-open-asset-id` cả trên Grid, Assets và drawer; truyền `prefillAssetId` sang Monitor Wizard.
  - `monitor_gov_view.js`: lưu `wiz.asset_id`, gửi `asset_id` trong `/api/v2/monitors/preview` & `/api/v2/monitors`, hiển thị `m.asset_id` trong danh sách monitor.
  - `incident_view.js`: hiển thị `inc.asset_id` cạnh `inc.asset_fqn` tại tiêu đề sự cố.

---

## Log gốc phiên RED baseline (trước khi sửa mã sản xuất)

```text
Ran 4 tests in 4.652s

FAILED (failures=3, errors=1)
- test_f109: TypeError: SP21PolicyDecisionPoint.add_policy_rule() got an unexpected keyword argument 'om_instance'
- test_f110: AssertionError: 0 not greater than or equal to 1 : {'status_code': 200, 'migrated_count': 0, 'skipped_conflicts': 0}
- test_f111: AssertionError: 200 != 403
- test_f112: AssertionError: 200 != 409
```

## Log gốc phiên GREEN (sau khi sửa mã sản xuất)

```text
test_f109_instance_isolated_membership_roles_and_policies ... ok
test_f110_migration_008_and_helper_preserve_legacy_sp21_links_and_history ... ok
test_f111_user_disappearance_inactive_deleted_incremental_delta_and_expired_rules ... ok
test_f112_ambiguous_fqn_and_entity_id_across_two_instances_rejected_everywhere ... ok

Ran 4 tests in 4.700s

OK
```
(Cùng 13/13 SP-21 gốc, 5/5 SP-21.1, 3/3 SP-09 đều PASS nguyên assertion.)
