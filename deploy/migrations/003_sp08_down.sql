-- SP-08 Migration 003 (DOWN): Rollback SP-08 runtime tables while preserving 001_sp06 and 002_sp07.

DROP TABLE IF EXISTS ops.sp08_digest_log;
DROP TABLE IF EXISTS ops.sp08_sla_escalation;
DROP TABLE IF EXISTS ops.sp08_monitor_retry_state;
DROP TABLE IF EXISTS ops.sp08_worker_heartbeat;
DROP TABLE IF EXISTS ops.sp08_worker_lease;

DELETE FROM ops.schema_migrations WHERE version = '003_sp08';
