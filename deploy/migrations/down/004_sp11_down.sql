-- SP-11 Migration 004 (DOWN): Rollback SP-11 columns & setup wizard table while preserving 001..003.

DROP TABLE IF EXISTS ops.sp11_setup_wizard_state;
DROP INDEX IF EXISTS ops.ix_ops_inc_notif_status;
DROP INDEX IF EXISTS ops.ix_ops_inc_last_delivery;

ALTER TABLE IF EXISTS ops.spm05_incident
  DROP COLUMN IF EXISTS occurrences_json,
  DROP COLUMN IF EXISTS escalation_history_json,
  DROP COLUMN IF EXISTS last_delivery_id;

DELETE FROM ops.schema_migrations WHERE version = '004_sp11';
