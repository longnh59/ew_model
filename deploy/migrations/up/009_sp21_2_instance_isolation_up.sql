-- SP-21.2 UP Migration (PostgreSQL 16): Instance isolation for policy rules & user sync lifecycle status.
-- initdb-safe: chỉ thao tác trên bảng sp21_*.

ALTER TABLE sp21_om_policy_rule ADD COLUMN IF NOT EXISTS om_instance TEXT NOT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS ix_sp21_pol_inst ON sp21_om_policy_rule(om_instance, active);

ALTER TABLE sp21_om_user_membership ADD COLUMN IF NOT EXISTS sync_status TEXT NOT NULL DEFAULT 'ACTIVE';
