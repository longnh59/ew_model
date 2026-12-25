-- SP-17 DOWN Migration: Rollback SP-17 OpenMetadata source import tables (PostgreSQL 16)
DROP TABLE IF EXISTS ops.sp17_source_verification_log;
DROP TABLE IF EXISTS ops.sp17_om_import_audit;
DROP TABLE IF EXISTS ops.sp17_om_source_mapping;
