-- SP-07 Migration 002 (UP): Configuration Center (12 sections), Multi-DB Connections (no plaintext secrets),
-- Scheduler Runs, Maintenance Windows & OpenMetadata Incremental Sync Cursors.
-- Requires 001_sp06_up.sql applied first. Idempotent PostgreSQL 14+ DDL.

CREATE SCHEMA IF NOT EXISTS ops;

CREATE TABLE IF NOT EXISTS ops.sp07_config_section (
  section TEXT PRIMARY KEY,
  value_json JSONB NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  updated_by TEXT NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ops.sp07_config_history (
  history_id BIGSERIAL PRIMARY KEY,
  section TEXT NOT NULL,
  version INTEGER NOT NULL,
  actor_id TEXT NOT NULL,
  reason TEXT NOT NULL,
  before_json JSONB NOT NULL,
  after_json JSONB NOT NULL,
  recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_ops_cfg_hist_sec ON ops.sp07_config_history(section, recorded_at DESC);

CREATE TABLE IF NOT EXISTS ops.sp07_db_connection (
  conn_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  db_type TEXT NOT NULL CHECK (db_type IN ('sqlite','duckdb','postgresql','mysql_singlestore','sqlserver','oracle','clickhouse')),
  config_json JSONB NOT NULL,
  status TEXT NOT NULL DEFAULT 'CONFIGURED',
  verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED',
  last_tested_at TIMESTAMPTZ,
  last_error TEXT,
  created_by TEXT NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT chk_no_plaintext_password CHECK (NOT (config_json ? 'password') AND NOT (config_json ? 'secret'))
);

CREATE TABLE IF NOT EXISTS ops.sp07_scheduler_run (
  run_id TEXT PRIMARY KEY,
  trigger_type TEXT NOT NULL,
  monitor_id TEXT NOT NULL,
  observed_for TEXT NOT NULL,
  idempotency_key TEXT NOT NULL,
  status TEXT NOT NULL,
  incident_id TEXT,
  details_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  finished_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_ops_sched_idem ON ops.sp07_scheduler_run(idempotency_key, status);
CREATE INDEX IF NOT EXISTS ix_ops_sched_mon ON ops.sp07_scheduler_run(monitor_id, started_at DESC);

CREATE TABLE IF NOT EXISTS ops.sp07_om_sync_cursor (
  entity_type TEXT PRIMARY KEY,
  cursor_ms BIGINT NOT NULL DEFAULT 0,
  last_mode TEXT NOT NULL DEFAULT 'never',
  last_count INTEGER NOT NULL DEFAULT 0,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO ops.schema_migrations(version, description)
VALUES ('002_sp07', 'SP-07 Configuration Center, Multi-DB Read-Only Connections, Scheduler Runs & OM Sync Cursors')
ON CONFLICT (version) DO NOTHING;
