-- SP-21 DOWN Migration (PostgreSQL 16): Rollback SP-21 tables while preserving SP-M05/SP-17/SP-18/SP-20 operational history.
DROP INDEX IF EXISTS ix_spm05_mon_asset_id;
DROP INDEX IF EXISTS ix_spm05_inc_asset_id;
DROP TABLE IF EXISTS sp21_sp20_limit_backup;
DROP TABLE IF EXISTS sp21_om_policy_rule;
DROP TABLE IF EXISTS sp21_om_asset_catalog;
DROP TABLE IF EXISTS sp21_om_sync_snapshot;
DROP TABLE IF EXISTS sp21_om_user_membership;
DROP TABLE IF EXISTS sp21_om_team;
