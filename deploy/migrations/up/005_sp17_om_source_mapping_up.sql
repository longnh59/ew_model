-- SP-17 UP Migration: OpenMetadata Source Import Mapping, Import Audit & Verification Log (PostgreSQL 16)
CREATE SCHEMA IF NOT EXISTS ops;

CREATE TABLE IF NOT EXISTS ops.sp17_om_source_mapping (
    mapping_id TEXT PRIMARY KEY,
    om_instance TEXT NOT NULL,
    om_entity_id TEXT NOT NULL,
    om_entity_type TEXT NOT NULL DEFAULT 'table',
    fqn TEXT NOT NULL,
    service_name TEXT NOT NULL DEFAULT '',
    service_type TEXT NOT NULL DEFAULT '',
    database_name TEXT NOT NULL DEFAULT '',
    schema_name TEXT NOT NULL DEFAULT '',
    table_name TEXT NOT NULL DEFAULT '',
    domain TEXT NOT NULL DEFAULT '',
    owners_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    conn_id TEXT,
    physical_schema TEXT NOT NULL DEFAULT '',
    physical_table TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'LINKED',
    catalog_status TEXT NOT NULL DEFAULT 'PRESENT',
    version INTEGER NOT NULL DEFAULT 1,
    imported_by TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    last_synced_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_sp17_om_instance_entity UNIQUE (om_instance, om_entity_id)
);
CREATE INDEX IF NOT EXISTS ix_sp17_mapping_fqn ON ops.sp17_om_source_mapping(fqn);
CREATE INDEX IF NOT EXISTS ix_sp17_mapping_conn ON ops.sp17_om_source_mapping(conn_id);
CREATE INDEX IF NOT EXISTS ix_sp17_mapping_domain ON ops.sp17_om_source_mapping(domain);

CREATE TABLE IF NOT EXISTS ops.sp17_om_import_audit (
    audit_id BIGSERIAL PRIMARY KEY,
    import_batch_id TEXT NOT NULL,
    om_instance TEXT NOT NULL,
    action TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    status TEXT NOT NULL,
    summary_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    conflict_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_sp17_import_audit_batch ON ops.sp17_om_import_audit(import_batch_id);

CREATE TABLE IF NOT EXISTS ops.sp17_source_verification_log (
    verify_id TEXT PRIMARY KEY,
    conn_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    db_type TEXT NOT NULL,
    ok BOOLEAN NOT NULL,
    verification_status TEXT NOT NULL,
    driver_installed BOOLEAN NOT NULL DEFAULT FALSE,
    detail_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    config_fingerprint TEXT NOT NULL,
    actor_id TEXT NOT NULL DEFAULT '',
    verified_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_sp17_verlog_conn ON ops.sp17_source_verification_log(conn_id, verified_at DESC);
