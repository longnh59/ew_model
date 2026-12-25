-- SP-18 UP Migration: AI Action Plan Revisions, Bounded Execution Queue & Isolated Job Registry (PostgreSQL 16)
CREATE SCHEMA IF NOT EXISTS ops;

CREATE TABLE IF NOT EXISTS ops.sp18_plan_revision (
    revision_id BIGSERIAL PRIMARY KEY,
    plan_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    canonical_hash TEXT NOT NULL,
    incident_id TEXT NOT NULL,
    asset_fqn TEXT NOT NULL,
    domain TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    hypothesis TEXT NOT NULL DEFAULT '',
    risk_level TEXT NOT NULL DEFAULT 'MEDIUM',
    owner_id TEXT,
    scope_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    preconditions_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    steps_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    evidence_refs_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    success_criteria TEXT NOT NULL DEFAULT '',
    stop_conditions TEXT NOT NULL DEFAULT '',
    rollback_plan TEXT NOT NULL DEFAULT '',
    source_kind TEXT NOT NULL DEFAULT 'MANUAL',
    source_conversation_id TEXT,
    source_message_id TEXT,
    source_provider_id TEXT,
    source_model_id TEXT,
    source_request_id TEXT,
    state TEXT NOT NULL DEFAULT 'DRAFT',
    proposer_id TEXT NOT NULL,
    approver_id TEXT,
    approved_version INTEGER,
    approved_hash TEXT,
    approved_at TIMESTAMPTZ,
    verified_evidence_id TEXT,
    decision_reason TEXT,
    idempotency_key TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_sp18_plan_version UNIQUE (plan_id, version)
);
CREATE INDEX IF NOT EXISTS ix_sp18_plan_rev_inc ON ops.sp18_plan_revision(incident_id, plan_id);
CREATE INDEX IF NOT EXISTS ix_sp18_plan_rev_idem ON ops.sp18_plan_revision(idempotency_key);

CREATE TABLE IF NOT EXISTS ops.sp18_execution_run (
    run_id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL,
    plan_version INTEGER NOT NULL,
    approved_hash TEXT NOT NULL,
    incident_id TEXT NOT NULL,
    domain TEXT NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('DRY_RUN', 'REAL_EXECUTION')),
    status TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    trace_id TEXT NOT NULL,
    idempotency_key TEXT UNIQUE,
    worker_id TEXT,
    fencing_token INTEGER NOT NULL DEFAULT 0,
    lease_expires_at TIMESTAMPTZ,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    max_retries INTEGER NOT NULL DEFAULT 1,
    cancel_requested BOOLEAN NOT NULL DEFAULT FALSE,
    external_job_id TEXT,
    steps_result_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    evidence_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    error_clean TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_sp18_run_plan ON ops.sp18_execution_run(plan_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_sp18_run_status ON ops.sp18_execution_run(status, lease_expires_at);

CREATE TABLE IF NOT EXISTS ops.sp18_isolated_job_registry (
    job_code TEXT PRIMARY KEY,
    description_vi TEXT NOT NULL,
    target_env TEXT NOT NULL DEFAULT 'isolated_sandbox',
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
