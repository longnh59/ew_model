-- SP-18 DOWN Migration: Rollback SP-18 action plan revisions & execution queue (PostgreSQL 16)
DROP TABLE IF EXISTS ops.sp18_isolated_job_registry;
DROP TABLE IF EXISTS ops.sp18_execution_run;
DROP TABLE IF EXISTS ops.sp18_plan_revision;
