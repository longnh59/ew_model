# SP-21 — Hướng dẫn Rollback & Khôi phục

## 1. Rollback cơ sở dữ liệu (PostgreSQL 16)

Chạy script migration đảo ngược:

```sql
\i deploy/migrations/down/007_sp21_om_governance_down.sql
```

Hiệu ứng:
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

1. Đưa triển khai về commit base `3bbbe3ea779173319f307f2fb577ae802b008bdb` (nhánh `feat/sp20-account-ux`).
2. Không sử dụng `git push --force` hay sửa lịch sử nhánh đã công bố.
3. Khởi động lại dịch vụ web/scheduler/outbox và kiểm tra `/readyz`.
