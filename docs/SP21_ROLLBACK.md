# SP-21 / SP-21.1 / SP-21.2 — Hướng dẫn Rollback & Khôi phục

## 1. Rollback cơ sở dữ liệu (PostgreSQL 16)

Chạy script migration đảo ngược **theo thứ tự ngược** (`009` → `008` → `007`):

```sql
\i deploy/migrations/down/009_sp21_2_instance_isolation_down.sql
\i deploy/migrations/down/008_sp21_1_canonical_asset_id_down.sql
\i deploy/migrations/down/007_sp21_om_governance_down.sql
```

### Hiệu ứng migration `009` (SP-21.2 — F-109 / F-111)
- `009_sp21_2_instance_isolation_up.sql` bổ sung `sp21_om_policy_rule.om_instance` (+ index `ix_sp21_pol_inst`) và `sp21_om_user_membership.sync_status` (`ACTIVE` mặc định, phục vụ tombstone `MISSING_IN_FULL_SNAPSHOT` / `DELETED_IN_OM` / `INACTIVE_IN_OM`).
- `009_sp21_2_instance_isolation_down.sql` xóa index `ix_sp21_pol_inst` và 2 cột bổ sung `om_instance`, `sync_status`. Lưu ý: sao lưu các quy tắc policy có `om_instance != ''` trước khi rollback nếu cần giữ ranh giới đa instance.

### Hiệu ứng migration `008` (SP-21.1 / SP-21.2 — F-106 / F-110)
- `008_sp21_1_canonical_asset_id_up.sql` tạo bảng ánh xạ `sp21_asset_id_migration_map`, chuyển các bản ghi `asset_id` 2 phần cũ (`entity_type:om_entity_id`) sang dạng chuẩn 3 phần (`om_instance:entity_type:om_entity_id`) trên `sp21_om_asset_catalog`, `sp21_om_policy_rule` (`resource_scope_type='asset_id'`), và (qua block `DO $$` kiểm tra `to_regclass(...) IS NOT NULL`) trên `spm05_monitor`, `spm05_incident`, `spm05_plan`. An toàn khi chạy trong `/docker-entrypoint-initdb.d`.
- `008_sp21_1_canonical_asset_id_down.sql` khôi phục đồng bộ lại `asset_id` 2 phần cũ trên **toàn bộ 5 bảng** cho các bản ghi không gây xung đột khóa chính (và chỉ có duy nhất 1 `om_instance` ánh xạ tới `old_asset_id`), sau đó xóa chỉ mục `ix_sp21_aid_map_old` và bảng `sp21_asset_id_migration_map`.
- Trong ứng dụng (SQLite/PostgreSQL), gọi trực tiếp helper có ghi audit và đối soát idempotent:

```python
mig = svc.sp21.migrate_legacy_asset_ids(actor_id="usr_admin_sys")
# ... trường hợp cần hoàn tác ...
rbk = svc.sp21.rollback_canonical_asset_ids(actor_id="usr_admin_sys")
```

Các bản ghi xung đột giữa nhiều `om_instance` được giữ nguyên ở dạng chuẩn 3 phần và báo cáo trong `skipped_conflicts` (không bao giờ ghi đè mất dữ liệu).

### Hiệu ứng migration `007` (SP-21)
- Xóa các chỉ mục `ix_spm05_mon_asset_id`, `ix_spm05_inc_asset_id`.
- Xóa 6 bảng mới của SP-21: `sp21_sp20_limit_backup`, `sp21_om_policy_rule`, `sp21_om_asset_catalog`, `sp21_om_sync_snapshot`, `sp21_om_user_membership`, `sp21_om_team`.
- **Giữ nguyên** toàn bộ dữ liệu vận hành SP-M05 / SP-17 / SP-18 / SP-20 (`spm05_incident`, `spm05_monitor`, `spm05_plan`, `spm05_audit`, `sp18_execution_run`). Các cột bổ sung `asset_id`, `owner_team_id`, `oncall_team_id` là nullable/additive nên mã nguồn phiên bản trước không bị phá vỡ (trừ trường hợp dùng câu `INSERT` theo vị trí — đã được thay bằng danh sách cột tường minh trên SP-21).

> **Lưu ý**: Trước khi chạy `007_sp21_om_governance_down.sql`, hãy sao lưu bảng `sp21_sp20_limit_backup` nếu cần hoàn tác giới hạn demo SP-20 sau này.

## 2. Hoàn tác giới hạn tài khoản SP-20 (chỉ trong chế độ DEMO)

Nếu đã tạo bản sao lưu trước khi chuyển đổi:

```python
bk = svc.sp21.backup_sp20_limits(migrated_by="usr_admin_sys")
# ... trường hợp cần hoàn tác ...
res = svc.sp21.restore_sp20_limits(bk["migration_batch_id"], actor_id="usr_admin_sys")
```

Đảm bảo an toàn:
- Khôi phục đúng bản gốc trong `spm05_meta(k, v)` và làm mới `iam.limits`.
- Không bao giờ tự nâng quyền (kiểm chứng bởi `test_a12_sp20_migration_restore_no_privilege_escalation`).
- Bị khóa cứng (`HTTP 403`) khi `production_mode=True`.

## 3. Rollback mã nguồn

1. Rollback về commit SP-21 trước SP-21.1: `acd10149dbe430cc662ad09ee9e41fc493b65672` (nhánh `feat/sp21-om-governance`), hoặc về commit base SP-20: `3bbbe3ea779173319f307f2fb577ae802b008bdb` (nhánh `feat/sp20-account-ux`).
2. Không sử dụng `git push --force` hay sửa lịch sử nhánh đã công bố.
3. Khởi động lại dịch vụ web/scheduler/outbox và kiểm tra `/readyz`.
