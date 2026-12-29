-- SP-21.2 DOWN Migration (PostgreSQL 16): Rollback instance isolation columns & index.
DROP INDEX IF EXISTS ix_sp21_pol_inst;
ALTER TABLE sp21_om_policy_rule DROP COLUMN IF EXISTS om_instance;
ALTER TABLE sp21_om_user_membership DROP COLUMN IF EXISTS sync_status;
