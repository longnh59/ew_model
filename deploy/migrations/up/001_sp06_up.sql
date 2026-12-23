-- SP-06 Migration 001 (UP): PostgreSQL HA tables for OpenMetadata Sync, Operator Workspace & Outbox (F-59/DEV-06)
-- Idempotent DDL; requires PostgreSQL 14+ (recommended 16).

CREATE SCHEMA IF NOT EXISTS ops;

CREATE TABLE IF NOT EXISTS ops.schema_migrations (
  version TEXT PRIMARY KEY,
  applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  description TEXT NOT NULL
);

-- Bảng ánh xạ định danh giữa EW và OpenMetadata (DEV-06)
CREATE TABLE IF NOT EXISTS ops.om_id_map (
  asset_fqn TEXT PRIMARY KEY,
  om_entity_id TEXT NOT NULL,
  entity_type TEXT NOT NULL DEFAULT 'table',
  om_version TEXT NOT NULL DEFAULT '',
  last_synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Bảng sự cố Operator Workspace có khóa lạc quan version (HTTP 409)
CREATE TABLE IF NOT EXISTS ops.spm05_incident (
  incident_id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  description_vi TEXT NOT NULL,
  asset_fqn TEXT NOT NULL,
  domain TEXT NOT NULL,
  dq_code TEXT NOT NULL,
  dq_dimension TEXT NOT NULL,
  priority TEXT NOT NULL,
  incident_status TEXT NOT NULL,
  assignment_status TEXT NOT NULL,
  approval_status TEXT NOT NULL,
  notification_status TEXT NOT NULL,
  recovery_status TEXT NOT NULL,
  om_sync_status TEXT NOT NULL,
  owner_id TEXT,
  team_id TEXT,
  assignee_id TEXT,
  provenance TEXT NOT NULL,
  original_evidence_json JSONB NOT NULL,
  remeasure_evidence_json JSONB,
  downstream_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  verified_downstreams_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  version INTEGER NOT NULL DEFAULT 1,
  detected_at TIMESTAMPTZ NOT NULL,
  closed_at TIMESTAMPTZ,
  close_reason TEXT,
  close_note TEXT
);
CREATE INDEX IF NOT EXISTS ix_ops_inc_domain_status ON ops.spm05_incident(domain, incident_status, priority);
CREATE INDEX IF NOT EXISTS ix_ops_inc_provenance ON ops.spm05_incident(provenance);

-- Bảng kế hoạch xử lý HITL (tách người lập và người duyệt)
CREATE TABLE IF NOT EXISTS ops.spm05_plan (
  plan_id TEXT PRIMARY KEY,
  incident_id TEXT NOT NULL REFERENCES ops.spm05_incident(incident_id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  domain TEXT NOT NULL,
  risk_level TEXT NOT NULL,
  steps_json JSONB NOT NULL,
  rollback_plan TEXT NOT NULL,
  proposer_id TEXT NOT NULL,
  approver_id TEXT,
  state TEXT NOT NULL,
  decision_reason TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT chk_proposer_neq_approver CHECK (approver_id IS NULL OR approver_id <> proposer_id)
);

-- Outbox thông báo có F-59 write-ahead attempt reservation & hỗ trợ SELECT ... FOR UPDATE SKIP LOCKED
CREATE TABLE IF NOT EXISTS ops.notification_delivery (
  delivery_id TEXT PRIMARY KEY,
  idempotency_key TEXT UNIQUE NOT NULL,
  incident_id TEXT NOT NULL,
  priority TEXT NOT NULL,
  primary_channel TEXT NOT NULL,
  fallback_channel TEXT,
  active_channel TEXT NOT NULL,
  recipient TEXT NOT NULL,
  message TEXT NOT NULL,
  state TEXT NOT NULL,
  attempt_count INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 3,
  attempt_reserved_at TIMESTAMPTZ,
  next_retry_at TIMESTAMPTZ,
  claimed_by TEXT,
  lease_version INTEGER NOT NULL DEFAULT 0,
  lease_expires_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  delivery_confirmed_at TIMESTAMPTZ,
  ack_id TEXT,
  last_http_status INTEGER,
  last_error TEXT
);
CREATE INDEX IF NOT EXISTS ix_ops_notif_claim ON ops.notification_delivery(state, next_retry_at, lease_expires_at);

-- Bảng hàng đợi Dead Letter & kiểm toán quản trị OpenMetadata
CREATE TABLE IF NOT EXISTS ops.om_dead_letter_queue (
  dlq_id BIGSERIAL PRIMARY KEY,
  delivery_id TEXT NOT NULL,
  incident_id TEXT NOT NULL,
  channel TEXT NOT NULL,
  attempts INTEGER NOT NULL,
  last_error TEXT NOT NULL,
  moved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  replayed_at TIMESTAMPTZ,
  replayed_by TEXT
);

CREATE TABLE IF NOT EXISTS ops.om_governance_audit (
  audit_id BIGSERIAL PRIMARY KEY,
  actor_id TEXT NOT NULL,
  actor_role TEXT NOT NULL,
  action TEXT NOT NULL,
  target_type TEXT NOT NULL,
  target_id TEXT NOT NULL,
  domain TEXT NOT NULL,
  before_state TEXT,
  after_state TEXT,
  detail TEXT NOT NULL,
  recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_ops_audit_target ON ops.om_governance_audit(target_id, recorded_at DESC);

INSERT INTO ops.schema_migrations(version, description)
VALUES ('001_sp06', 'SP-06 OpenMetadata integration, operator workspace optimistic lock & F-59 outbox tables')
ON CONFLICT (version) DO NOTHING;
