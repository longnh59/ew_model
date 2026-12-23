-- SP-11 Migration 004 (UP): Delivery Correctness (F-89), Incident Priority Escalation (F-90),
-- Recovery Verification Metadata (F-91) & Setup Wizard Progress State.
-- Requires 001_sp06_up.sql, 002_sp07_up.sql, 003_sp08_up.sql. Idempotent PostgreSQL 16+ DDL.

CREATE SCHEMA IF NOT EXISTS ops;

ALTER TABLE IF EXISTS ops.spm05_incident
  ADD COLUMN IF NOT EXISTS last_delivery_id TEXT,
  ADD COLUMN IF NOT EXISTS escalation_history_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  ADD COLUMN IF NOT EXISTS occurrences_json JSONB NOT NULL DEFAULT '[]'::jsonb;

CREATE INDEX IF NOT EXISTS ix_ops_inc_last_delivery ON ops.spm05_incident(last_delivery_id);
CREATE INDEX IF NOT EXISTS ix_ops_inc_notif_status ON ops.spm05_incident(notification_status);

CREATE TABLE IF NOT EXISTS ops.sp11_setup_wizard_state (
  wizard_id TEXT PRIMARY KEY,
  current_step INTEGER NOT NULL DEFAULT 1 CHECK (current_step BETWEEN 1 AND 10),
  steps_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  updated_by TEXT NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO ops.schema_migrations(version, description)
VALUES ('004_sp11', 'SP-11 delivery status tracking (F-89), priority escalation history (F-90), recovery evidence (F-91) and setup wizard state')
ON CONFLICT (version) DO NOTHING;
