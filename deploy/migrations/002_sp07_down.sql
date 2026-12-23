-- SP-07 Migration 002 (DOWN): Rollback SP-07 tables cleanly while preserving 001_sp06 schema.

DROP TABLE IF EXISTS ops.sp07_om_sync_cursor;
DROP TABLE IF EXISTS ops.sp07_scheduler_run;
DROP TABLE IF EXISTS ops.sp07_db_connection;
DROP TABLE IF EXISTS ops.sp07_config_history;
DROP TABLE IF EXISTS ops.sp07_config_section;

DELETE FROM ops.schema_migrations WHERE version = '002_sp07';
