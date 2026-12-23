-- SP-08 Migration 003 (UP): Distributed Worker Leases (F-80), Worker Heartbeats,
-- Monitor Retry State (F-76), SLA Escalations & Daily/Weekly Tier Digests (Agent 6).
-- Requires 001_sp06_up.sql and 002_sp07_up.sql. Idempotent PostgreSQL 14+ DDL.

CREATE SCHEMA IF NOT EXISTS ops;

CREATE TABLE IF NOT EXISTS ops.sp08_worker_lease (
  lease_key TEXT PRIMARY KEY,
  monitor_id TEXT NOT NULL,
  observed_for TEXT NOT NULL,
  worker_id TEXT NOT NULL,
  fencing_token BIGINT NOT NULL DEFAULT 1,
  state TEXT NOT NULL CHECK (state IN ('HELD','RELEASED','EXPIRED')),
  acquired_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  heartbeat_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  lease_expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_ops_sp08_lease_exp ON ops.sp08_worker_lease(state, lease_expires_at);

CREATE TABLE IF NOT EXISTS ops.sp08_worker_heartbeat (
  worker_id TEXT PRIMARY KEY,
  role TEXT NOT NULL,
  status TEXT NOT NULL,
  last_heartbeat_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  current_task TEXT,
  processed_count BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS ops.sp08_monitor_retry_state (
  retry_key TEXT PRIMARY KEY,
  monitor_id TEXT NOT NULL,
  observed_for TEXT NOT NULL,
  attempt_count INTEGER NOT NULL DEFAULT 0,
  max_retries INTEGER NOT NULL DEFAULT 3,
  last_status TEXT NOT NULL,
  last_error TEXT,
  next_retry_at TIMESTAMPTZ NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_ops_sp08_retry_next ON ops.sp08_monitor_retry_state(next_retry_at);

CREATE TABLE IF NOT EXISTS ops.sp08_sla_escalation (
  escalation_key TEXT PRIMARY KEY,
  incident_id TEXT NOT NULL,
  level INTEGER NOT NULL,
  target_team TEXT NOT NULL,
  overdue_minutes INTEGER NOT NULL,
  notified_delivery_id TEXT,
  escalated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ops.sp08_digest_log (
  digest_id TEXT PRIMARY KEY,
  period_type TEXT NOT NULL CHECK (period_type IN ('daily','weekly')),
  tier INTEGER NOT NULL CHECK (tier BETWEEN 1 AND 4),
  business_date DATE NOT NULL,
  summary_json JSONB NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO ops.schema_migrations(version, description)
VALUES ('003_sp08', 'SP-08 distributed worker leases, heartbeats, retry state, SLA escalations and tier digests')
ON CONFLICT (version) DO NOTHING;
