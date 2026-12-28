-- SP-21 UP Migration (PostgreSQL 16): OpenMetadata-first org hierarchy, catalog snapshots, policy rules & SP-20 backup.
-- Tuân thủ AGENTS.md: không lưu mật khẩu/token; tách BusinessUnit != Tenant != Domain; tương thích psycopg2/psycopg3.

CREATE TABLE IF NOT EXISTS sp21_om_team (
    team_pk TEXT PRIMARY KEY,
    om_instance TEXT NOT NULL DEFAULT 'default',
    om_team_id TEXT NOT NULL,
    team_name TEXT NOT NULL,
    fqn TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    team_type TEXT NOT NULL,
    parent_om_team_ids_json TEXT NOT NULL DEFAULT '[]',
    primary_parent_om_team_id TEXT,
    default_roles_json TEXT NOT NULL DEFAULT '[]',
    domains_json TEXT NOT NULL DEFAULT '[]',
    deleted BOOLEAN NOT NULL DEFAULT FALSE,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    tree_status TEXT NOT NULL DEFAULT 'VALID',
    tree_error TEXT NOT NULL DEFAULT '',
    om_version TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'OPENMETADATA_REST',
    synced_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (om_instance, om_team_id)
);
CREATE INDEX IF NOT EXISTS ix_sp21_team_type ON sp21_om_team(om_instance, team_type);
CREATE INDEX IF NOT EXISTS ix_sp21_team_parent ON sp21_om_team(primary_parent_om_team_id);

CREATE TABLE IF NOT EXISTS sp21_om_user_membership (
    membership_pk TEXT PRIMARY KEY,
    om_instance TEXT NOT NULL DEFAULT 'default',
    om_user_id TEXT NOT NULL,
    user_name TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    user_active BOOLEAN NOT NULL DEFAULT TRUE,
    user_deleted BOOLEAN NOT NULL DEFAULT FALSE,
    om_team_id TEXT NOT NULL DEFAULT '',
    membership_type TEXT NOT NULL,
    via_om_team_id TEXT NOT NULL DEFAULT '',
    om_roles_json TEXT NOT NULL DEFAULT '[]',
    domains_json TEXT NOT NULL DEFAULT '[]',
    is_admin BOOLEAN NOT NULL DEFAULT FALSE,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    source TEXT NOT NULL DEFAULT 'OPENMETADATA_REST',
    om_version TEXT NOT NULL DEFAULT '',
    synced_at TEXT NOT NULL,
    UNIQUE (om_instance, om_user_id, om_team_id, membership_type, via_om_team_id)
);
CREATE INDEX IF NOT EXISTS ix_sp21_mem_user ON sp21_om_user_membership(om_instance, om_user_id);
CREATE INDEX IF NOT EXISTS ix_sp21_mem_team ON sp21_om_user_membership(om_instance, om_team_id);

CREATE TABLE IF NOT EXISTS sp21_om_sync_snapshot (
    snapshot_id TEXT PRIMARY KEY,
    om_instance TEXT NOT NULL,
    om_version TEXT NOT NULL,
    contract_profile TEXT NOT NULL,
    sync_mode TEXT NOT NULL,
    status TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT FALSE,
    sync_cursor_ms BIGINT,
    pages_fetched INTEGER NOT NULL DEFAULT 0,
    counts_json TEXT NOT NULL DEFAULT '{}',
    unsupported_capabilities_json TEXT NOT NULL DEFAULT '[]',
    error_code TEXT NOT NULL DEFAULT '',
    error_detail TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    published_at TEXT,
    expires_at_ms BIGINT,
    created_by TEXT NOT NULL DEFAULT 'system'
);
CREATE INDEX IF NOT EXISTS ix_sp21_snap_active ON sp21_om_sync_snapshot(om_instance, is_active, status);

CREATE TABLE IF NOT EXISTS sp21_om_asset_catalog (
    asset_id TEXT PRIMARY KEY,
    om_instance TEXT NOT NULL,
    om_entity_id TEXT NOT NULL,
    om_entity_type TEXT NOT NULL,
    fqn TEXT NOT NULL,
    previous_fqns_json TEXT NOT NULL DEFAULT '[]',
    name TEXT NOT NULL,
    service_name TEXT NOT NULL DEFAULT '',
    service_type TEXT NOT NULL DEFAULT '',
    database_name TEXT NOT NULL DEFAULT '',
    schema_name TEXT NOT NULL DEFAULT '',
    columns_json TEXT NOT NULL DEFAULT '[]',
    domains_json TEXT NOT NULL DEFAULT '[]',
    primary_domain TEXT NOT NULL DEFAULT '',
    domain_status TEXT NOT NULL DEFAULT 'MISSING_DOMAIN',
    data_products_json TEXT NOT NULL DEFAULT '[]',
    owners_json TEXT NOT NULL DEFAULT '[]',
    owner_status TEXT NOT NULL DEFAULT 'MISSING_OWNER',
    owner_policy_note TEXT NOT NULL DEFAULT '',
    tier INTEGER,
    tags_json TEXT NOT NULL DEFAULT '[]',
    extension_json TEXT NOT NULL DEFAULT '{}',
    om_updated_at_ms BIGINT,
    catalog_status TEXT NOT NULL DEFAULT 'ACTIVE',
    deleted_at TEXT,
    snapshot_id TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'OPENMETADATA_REST',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (om_instance, om_entity_type, om_entity_id)
);
CREATE INDEX IF NOT EXISTS ix_sp21_asset_fqn ON sp21_om_asset_catalog(fqn);
CREATE INDEX IF NOT EXISTS ix_sp21_asset_svc_name ON sp21_om_asset_catalog(service_name, name);
CREATE INDEX IF NOT EXISTS ix_sp21_asset_snap ON sp21_om_asset_catalog(snapshot_id, catalog_status);

CREATE TABLE IF NOT EXISTS sp21_om_policy_rule (
    rule_id TEXT PRIMARY KEY,
    policy_version TEXT NOT NULL DEFAULT 'sp21-v1',
    policy_id TEXT NOT NULL,
    policy_name TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'SIMULATED_OFFLINE',
    subject_type TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    grant_origin TEXT NOT NULL DEFAULT 'DIRECT',
    grant_via_json TEXT NOT NULL DEFAULT '[]',
    resource_type TEXT NOT NULL DEFAULT 'all',
    resource_scope_type TEXT NOT NULL,
    resource_scope_id TEXT NOT NULL,
    om_operations_json TEXT NOT NULL DEFAULT '[]',
    ew_actions_json TEXT NOT NULL DEFAULT '[]',
    effect TEXT NOT NULL,
    condition_expr TEXT NOT NULL DEFAULT '',
    condition_supported BOOLEAN NOT NULL DEFAULT TRUE,
    expires_at_ms BIGINT,
    synced_at_ms BIGINT NOT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE INDEX IF NOT EXISTS ix_sp21_pol_subject ON sp21_om_policy_rule(subject_type, subject_id, active);
CREATE INDEX IF NOT EXISTS ix_sp21_pol_scope ON sp21_om_policy_rule(resource_scope_type, resource_scope_id, active);

CREATE TABLE IF NOT EXISTS sp21_sp20_limit_backup (
    backup_id TEXT PRIMARY KEY,
    migration_batch_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    legacy_meta_key TEXT NOT NULL,
    unit TEXT NOT NULL,
    group_code TEXT NOT NULL,
    denied_json TEXT NOT NULL DEFAULT '[]',
    expanded_denied_json TEXT NOT NULL DEFAULT '[]',
    sp20_version INTEGER NOT NULL DEFAULT 0,
    raw_payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'BACKED_UP',
    production_mode BOOLEAN NOT NULL DEFAULT FALSE,
    migrated_by TEXT NOT NULL,
    backed_up_at TEXT NOT NULL,
    rolled_back_at TEXT,
    UNIQUE (migration_batch_id, user_id)
);

-- Additive columns on existing runtime tables (preserve SP-17/SP-18/SP-20 history)
ALTER TABLE spm05_incident ADD COLUMN IF NOT EXISTS asset_id TEXT;
ALTER TABLE spm05_incident ADD COLUMN IF NOT EXISTS owner_team_id TEXT;
ALTER TABLE spm05_incident ADD COLUMN IF NOT EXISTS oncall_team_id TEXT;
ALTER TABLE spm05_monitor ADD COLUMN IF NOT EXISTS asset_id TEXT;
ALTER TABLE spm05_plan ADD COLUMN IF NOT EXISTS asset_id TEXT;
CREATE INDEX IF NOT EXISTS ix_spm05_inc_asset_id ON spm05_incident(asset_id);
CREATE INDEX IF NOT EXISTS ix_spm05_mon_asset_id ON spm05_monitor(asset_id);
