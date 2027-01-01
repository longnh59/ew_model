-- SP-25 UP Migration (PostgreSQL 16): job sửa dữ liệu có kiểm soát (DEC-71) và lịch sử từng lần sửa để hoàn tác (DEC-72).
CREATE TABLE IF NOT EXISTS sp25_repair_job (
    job_code TEXT PRIMARY KEY,
    name_vi TEXT NOT NULL,
    conn_id TEXT NOT NULL,
    schema_name TEXT NOT NULL,
    table_name TEXT NOT NULL,
    operation TEXT NOT NULL,
    config_json TEXT NOT NULL,
    enabled INTEGER NOT NULL,
    definition_at TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sp25_repair_run (
    repair_id TEXT PRIMARY KEY,
    dedup_key TEXT NOT NULL,
    job_code TEXT NOT NULL,
    incident_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    partition_date TEXT NOT NULL,
    target_json TEXT NOT NULL,
    state TEXT NOT NULL,
    rows_before INTEGER,
    rows_after INTEGER,
    backup_table TEXT NOT NULL,
    after_digest TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_sp25_repair_run_incident ON sp25_repair_run(incident_id, state);
