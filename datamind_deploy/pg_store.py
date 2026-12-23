"""Tầng lưu trữ PostgreSQL HA (10.0.30.187-188) thay thế SQLite PoC cho Datamind.

Gồm 2 schema trong cùng 1 database `dq_ew`:
- schema `config`  : thay thế config.db (cfg_defaults, cfg_tables, cfg_monitors, cfg_holidays, cfg_schedules, cfg_audit_log)
- schema `metrics` : thay thế metrics.db (metric_point, monitor_state, result, incident, incident_event, notification)

Cài đặt driver trên K8s: `pip install psycopg[binary]` (hoặc `psycopg2-binary`).
Biến môi trường kết nối: `DQ_PG_DSN=postgresql://dq_ew:***@10.0.30.187:5432/dq_ew`
"""
import json
import os
import sqlite3
from pathlib import Path

POSTGRES_DDL = """
CREATE SCHEMA IF NOT EXISTS config;
CREATE SCHEMA IF NOT EXISTS metrics;

-- ==================== SCHEMA: config ====================
CREATE TABLE IF NOT EXISTS config.cfg_defaults (
  key TEXT PRIMARY KEY,
  value_json JSONB NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS config.cfg_tables (
  table_name TEXT PRIMARY KEY,
  tier_override TEXT DEFAULT '',
  c_downstream_user SMALLINT DEFAULT 0,
  c_data_type SMALLINT DEFAULT 0,
  c_deadline SMALLINT DEFAULT 0,
  c_downstream_count SMALLINT DEFAULT 0,
  c_usage SMALLINT DEFAULT 0,
  regulator SMALLINT DEFAULT 0,
  core SMALLINT DEFAULT 0,
  upstream TEXT DEFAULT '',
  owner TEXT DEFAULT '',
  deadline TEXT DEFAULT '',
  domain TEXT DEFAULT 'an_sinh',
  connection_id TEXT DEFAULT '',
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS config.cfg_assets (
  asset_fqn TEXT PRIMARY KEY,
  table_name TEXT DEFAULT '',
  spec_json JSONB NOT NULL,
  provenance_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  source TEXT NOT NULL DEFAULT 'openmetadata',
  source_version TEXT DEFAULT '',
  synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  valid BOOLEAN NOT NULL DEFAULT TRUE,
  errors_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  status TEXT NOT NULL DEFAULT 'active'
);

CREATE TABLE IF NOT EXISTS config.cfg_monitors (
  monitor_id TEXT PRIMARY KEY,
  met_id TEXT DEFAULT '',
  alert_codes TEXT DEFAULT '',
  table_name TEXT NOT NULL REFERENCES config.cfg_tables(table_name) ON DELETE CASCADE,
  column_name TEXT DEFAULT '',
  metric TEXT NOT NULL,
  segment_key TEXT DEFAULT '',
  method TEXT NOT NULL,
  seasonality TEXT DEFAULT 'dow',
  severity TEXT DEFAULT 'Trung bình',
  tiers TEXT DEFAULT '1|2',
  consecutive_n TEXT DEFAULT '',
  params_json JSONB DEFAULT '{}'::jsonb,
  enabled BOOLEAN DEFAULT TRUE,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS config.cfg_holidays (
  date DATE PRIMARY KEY,
  label TEXT NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS config.cfg_schedules (
  job_name TEXT PRIMARY KEY,
  mode TEXT NOT NULL,
  schedule_type TEXT NOT NULL,
  run_time TEXT NOT NULL,
  interval_hours INTEGER DEFAULT 24,
  enabled BOOLEAN DEFAULT TRUE,
  description TEXT DEFAULT '',
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS config.cfg_audit_log (
  id BIGSERIAL PRIMARY KEY,
  at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  entity TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  action TEXT NOT NULL,
  actor TEXT DEFAULT 'web_ui',
  before_json JSONB,
  after_json JSONB
);

-- ==================== SCHEMA: metrics ====================
CREATE TABLE IF NOT EXISTS metrics.metric_point (
  id BIGSERIAL PRIMARY KEY,
  table_name TEXT NOT NULL,
  column_name TEXT DEFAULT '',
  metric TEXT NOT NULL,
  segment_key TEXT DEFAULT '',
  observed_for TEXT NOT NULL,
  collected_at TIMESTAMPTZ NOT NULL,
  value DOUBLE PRECISION,
  numerator DOUBLE PRECISION,
  denominator DOUBLE PRECISION,
  payload JSONB,
  excluded BOOLEAN DEFAULT FALSE,
  is_final BOOLEAN DEFAULT FALSE,
  injected INTEGER DEFAULT 0,
  evaluated BOOLEAN DEFAULT FALSE
);
CREATE INDEX IF NOT EXISTS ix_mp_key ON metrics.metric_point(table_name, column_name, metric, segment_key, observed_for);
CREATE INDEX IF NOT EXISTS ix_mp_eval ON metrics.metric_point(evaluated, collected_at);

CREATE TABLE IF NOT EXISTS metrics.monitor_state (
  monitor_id TEXT PRIMARY KEY,
  mode TEXT NOT NULL DEFAULT 'ACTIVE',
  baseline_reset_at TEXT
);

CREATE TABLE IF NOT EXISTS metrics.result (
  id BIGSERIAL PRIMARY KEY,
  monitor_id TEXT NOT NULL,
  point_id BIGINT REFERENCES metrics.metric_point(id),
  table_name TEXT NOT NULL,
  column_name TEXT DEFAULT '',
  metric TEXT NOT NULL,
  segment_key TEXT DEFAULT '',
  observed_for TEXT NOT NULL,
  collected_at TIMESTAMPTZ NOT NULL,
  status TEXT NOT NULL,
  mode TEXT NOT NULL,
  value DOUBLE PRECISION,
  lo DOUBLE PRECISION,
  hi DOUBLE PRECISION,
  score DOUBLE PRECISION,
  detail TEXT,
  injected INTEGER DEFAULT 0,
  incident_id BIGINT
);
CREATE INDEX IF NOT EXISTS ix_res_mon ON metrics.result(monitor_id, segment_key, collected_at DESC);

CREATE TABLE IF NOT EXISTS metrics.incident (
  id BIGSERIAL PRIMARY KEY,
  table_name TEXT NOT NULL,
  monitor_ids JSONB NOT NULL,
  parent_id BIGINT REFERENCES metrics.incident(id),
  severity TEXT NOT NULL,
  priority TEXT NOT NULL,
  status TEXT NOT NULL,
  opened_at TIMESTAMPTZ NOT NULL,
  first_anomaly_at TIMESTAMPTZ,
  last_anomaly_for TEXT,
  closed_at TIMESTAMPTZ,
  close_reason TEXT,
  root_cause TEXT,
  assignee TEXT,
  acked_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_inc_open ON metrics.incident(table_name, status, priority);

CREATE TABLE IF NOT EXISTS metrics.incident_event (
  id BIGSERIAL PRIMARY KEY,
  incident_id BIGINT NOT NULL REFERENCES metrics.incident(id) ON DELETE CASCADE,
  at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  action TEXT NOT NULL,
  actor TEXT DEFAULT '',
  note TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS metrics.notification (
  id BIGSERIAL PRIMARY KEY,
  incident_id BIGINT NOT NULL REFERENCES metrics.incident(id) ON DELETE CASCADE,
  at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  priority TEXT NOT NULL,
  channel TEXT NOT NULL,
  owner TEXT DEFAULT '',
  message TEXT NOT NULL,
  delivered BOOLEAN DEFAULT FALSE
);
"""


def connect_pg(dsn=None):
    """Mở kết nối PostgreSQL bằng psycopg (v3) hoặc psycopg2."""
    dsn = dsn or os.environ["DQ_PG_DSN"]
    try:
        import psycopg
        return psycopg.connect(dsn)
    except ImportError:
        import psycopg2
        return psycopg2.connect(dsn)


def init_pg_schema(dsn=None):
    """Khởi tạo đầy đủ 2 schema config & metrics trên PostgreSQL HA."""
    con = connect_pg(dsn)
    with con.cursor() as cur:
        cur.execute(POSTGRES_DDL)
    con.commit()
    return con


def apply_sp06_migration(dsn=None, *, con=None):
    """SP-06 (DEV-06): Áp dụng migration 001_sp06_up.sql lên PostgreSQL (hoặc kết nối truyền vào)."""
    mig_path = Path(__file__).resolve().parent / "pg_migrations" / "001_sp06_up.sql"
    sql = mig_path.read_text(encoding="utf-8")
    owned = con is None
    conn = con if con is not None else connect_pg(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()
        return {"applied": "001_sp06", "sql_bytes": len(sql.encode("utf-8"))}
    finally:
        if owned:
            conn.close()


def rollback_sp06_migration(dsn=None, *, con=None):
    """SP-06 (DEV-06): Rollback migration 001_sp06_down.sql an toàn (giữ nguyên schema config & metrics)."""
    mig_path = Path(__file__).resolve().parent / "pg_migrations" / "001_sp06_down.sql"
    sql = mig_path.read_text(encoding="utf-8")
    owned = con is None
    conn = con if con is not None else connect_pg(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()
        return {"rolled_back": "001_sp06", "sql_bytes": len(sql.encode("utf-8"))}
    finally:
        if owned:
            conn.close()


def migrate_config_sqlite_to_pg(sqlite_path, dsn=None):
    """Chuyển toàn bộ dữ liệu cấu hình từ config.db (SQLite) lên PostgreSQL schema `config`."""
    src = sqlite3.connect(str(sqlite_path))
    src.row_factory = sqlite3.Row
    pg = init_pg_schema(dsn)
    counts = {}
    with pg.cursor() as cur:
        for r in src.execute("SELECT key, value_json, updated_at FROM cfg_defaults"):
            cur.execute(
                "INSERT INTO config.cfg_defaults(key,value_json,updated_at) VALUES(%s,%s::jsonb,%s) "
                "ON CONFLICT (key) DO UPDATE SET value_json=EXCLUDED.value_json, updated_at=EXCLUDED.updated_at",
                (r["key"], r["value_json"], r["updated_at"]),
            )
        counts["cfg_defaults"] = src.execute("SELECT COUNT(*) FROM cfg_defaults").fetchone()[0]

        t_keys = ("table_name", "tier_override", "c_downstream_user", "c_data_type", "c_deadline",
                  "c_downstream_count", "c_usage", "regulator", "core", "upstream", "owner",
                  "deadline", "domain", "connection_id", "updated_at")
        for r in src.execute("SELECT * FROM cfg_tables"):
            rd = dict(r)
            cur.execute(
                "INSERT INTO config.cfg_tables(table_name,tier_override,c_downstream_user,c_data_type,c_deadline,"
                "c_downstream_count,c_usage,regulator,core,upstream,owner,deadline,domain,connection_id,updated_at) "
                "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT (table_name) DO UPDATE SET owner=EXCLUDED.owner, upstream=EXCLUDED.upstream, "
                "deadline=EXCLUDED.deadline, domain=EXCLUDED.domain, connection_id=EXCLUDED.connection_id, updated_at=EXCLUDED.updated_at",
                (
                    rd["table_name"], rd["tier_override"], rd["c_downstream_user"], rd["c_data_type"], rd["c_deadline"],
                    rd["c_downstream_count"], rd["c_usage"], rd["regulator"], rd["core"], rd["upstream"], rd["owner"],
                    rd["deadline"], rd.get("domain", "an_sinh"), rd.get("connection_id", ""), rd["updated_at"],
                ),
            )
        counts["cfg_tables"] = src.execute("SELECT COUNT(*) FROM cfg_tables").fetchone()[0]

        has_assets = src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='cfg_assets'").fetchone()
        if has_assets:
            for r in src.execute("SELECT * FROM cfg_assets"):
                cur.execute(
                    "INSERT INTO config.cfg_assets(asset_fqn,table_name,spec_json,provenance_json,source,"
                    "source_version,synced_at,valid,errors_json,status) VALUES(%s,%s,%s::jsonb,%s::jsonb,%s,%s,%s,%s,%s::jsonb,%s) "
                    "ON CONFLICT (asset_fqn) DO UPDATE SET spec_json=EXCLUDED.spec_json, provenance_json=EXCLUDED.provenance_json, "
                    "source_version=EXCLUDED.source_version, synced_at=EXCLUDED.synced_at, valid=EXCLUDED.valid, "
                    "errors_json=EXCLUDED.errors_json, status=EXCLUDED.status",
                    (r["asset_fqn"], r["table_name"], r["spec_json"], r["provenance_json"], r["source"],
                     r["source_version"], r["synced_at"], bool(r["valid"]), r["errors_json"], r["status"]),
                )
            counts["cfg_assets"] = src.execute("SELECT COUNT(*) FROM cfg_assets").fetchone()[0]

        for r in src.execute("SELECT * FROM cfg_monitors"):
            cur.execute(
                "INSERT INTO config.cfg_monitors VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s) "
                "ON CONFLICT (monitor_id) DO UPDATE SET params_json=EXCLUDED.params_json, enabled=EXCLUDED.enabled, "
                "updated_at=EXCLUDED.updated_at",
                (r["monitor_id"], r["met_id"], r["alert_codes"], r["table_name"], r["column_name"],
                 r["metric"], r["segment_key"], r["method"], r["seasonality"], r["severity"],
                 r["tiers"], r["consecutive_n"], r["params_json"] or "{}", bool(r["enabled"]), r["updated_at"]),
            )
        counts["cfg_monitors"] = src.execute("SELECT COUNT(*) FROM cfg_monitors").fetchone()[0]

        for r in src.execute("SELECT date, label, updated_at FROM cfg_holidays"):
            cur.execute(
                "INSERT INTO config.cfg_holidays VALUES(%s,%s,%s) ON CONFLICT (date) DO UPDATE SET label=EXCLUDED.label",
                (r["date"], r["label"], r["updated_at"]),
            )
        counts["cfg_holidays"] = src.execute("SELECT COUNT(*) FROM cfg_holidays").fetchone()[0]

        for r in src.execute("SELECT * FROM cfg_schedules"):
            cur.execute(
                "INSERT INTO config.cfg_schedules VALUES(%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT (job_name) DO UPDATE SET run_time=EXCLUDED.run_time, enabled=EXCLUDED.enabled",
                (r["job_name"], r["mode"], r["schedule_type"], r["run_time"],
                 r["interval_hours"], bool(r["enabled"]), r["description"], r["updated_at"]),
            )
        counts["cfg_schedules"] = src.execute("SELECT COUNT(*) FROM cfg_schedules").fetchone()[0]
    pg.commit()
    src.close()
    pg.close()
    return counts
