"""Lớp kết nối & sinh truy vấn SQL push-down đa CSDL (Multi-DB Adapters) cho dq_ew.

Hỗ trợ 7 hệ quản trị CSDL:
- sqlite             : SQLite (nhúng stdlib, chạy thật trực tiếp không cần cài thêm)
- duckdb             : DuckDB (tùy chọn thư viện `duckdb`; luôn hỗ trợ dry-run SQL)
- postgresql         : PostgreSQL (tùy chọn `psycopg`/`psycopg2`; hỗ trợ dry-run SQL)
- mysql_singlestore  : MySQL / SingleStore (tùy chọn `singlestoredb`/`pymysql`; hỗ trợ dry-run SQL)
- sqlserver          : Microsoft SQL Server (tùy chọn `pyodbc`; hỗ trợ dry-run SQL)
- oracle             : Oracle Database (tùy chọn `oracledb`; hỗ trợ dry-run SQL)
- clickhouse         : ClickHouse (tùy chọn `clickhouse_connect`; hỗ trợ dry-run SQL)

Nguyên tắc RB-04: Module chỉ dùng thư viện chuẩn Python; driver ngoài chỉ import lười khi chạy thật.
"""
import concurrent.futures
import importlib
import importlib.util
import json
import sqlite3
import threading
import time
from collections import OrderedDict
from pathlib import Path

import asset_spec

_DEFAULT_POLICY_CACHE = None


def _default_source_limits():
    """Đọc cấu hình source_limits.default trực tiếp từ dq_ew/policy.json (R-28, không viết cứng số)."""
    global _DEFAULT_POLICY_CACHE
    if _DEFAULT_POLICY_CACHE is None:
        pol_p = Path(__file__).resolve().parent / "policy.json"
        _DEFAULT_POLICY_CACHE = json.loads(pol_p.read_text("utf-8")) if pol_p.exists() else {}
    return dict((_DEFAULT_POLICY_CACHE.get("source_limits") or {}).get("default") or {})


class BaseAdapter:
    """Lớp cơ sở sinh truy vấn SQL push-down chuẩn cho một dialect CSDL."""

    db_type = "base"
    label = "Base"
    driver_modules = ()
    default_port = 0
    supports_approx = False
    supports_percentile = False
    param_token = "%s"

    def qid(self, name):
        return f'"{name}"'

    def qualified_table(self, schema, table):
        if schema:
            return f"{self.qid(schema)}.{self.qid(table)}"
        return self.qid(table)

    def distinct_expr(self, col):
        return f"COUNT(DISTINCT {self.qid(col)})"

    def percentile_expr(self, col, q=0.95):
        return f"MAX({self.qid(col)})"

    def regex_fail_expr(self, col, pattern):
        return f"({self.qid(col)} IS NULL OR {self.qid(col)} = '')"

    def statement_timeout_sql(self, timeout_s):
        """POL-07 (UC-17.O4): Câu lệnh giới hạn thời gian chạy truy vấn theo dialect (None nếu áp qua driver/callback)."""
        return None

    def driver_timeout_kwargs(self, timeout_s):
        """POL-07 (UC-17.O4): Tham số timeout cấp driver khi dialect không dùng câu lệnh SQL session."""
        return {}

    def build_agg_sql(self, full_tbl, part_col, spec):
        p = self.param_token
        pq = self.qid(part_col)
        sel = ["COUNT(*) AS n"]
        for c in spec.get("null_columns", []):
            cq = self.qid(c)
            sel.append(f"SUM(CASE WHEN {cq} IS NULL OR {cq} = '' THEN 1 ELSE 0 END) AS null__{c}")
        for c in spec.get("distinct_columns", []):
            sel.append(f"{self.distinct_expr(c)} AS distinct__{c}")
        for c in spec.get("numeric_columns", []):
            cq = self.qid(c)
            sel.extend([
                f"AVG({cq}) AS mean__{c}",
                f"{self.percentile_expr(c, 0.95)} AS p95__{c}",
                f"MAX({cq}) AS max__{c}",
                f"SUM({cq}) AS sum__{c}",
            ])
        if spec.get("key_column"):
            kq = self.qid(spec["key_column"])
            sel.append(f"(COUNT(*) - {self.distinct_expr(spec['key_column'])}) AS dup_approx")
        return f"SELECT {', '.join(sel)} FROM {full_tbl} WHERE {pq} = {p}"

    def build_group_sql(self, full_tbl, part_col, col):
        p = self.param_token
        cq = self.qid(col)
        pq = self.qid(part_col)
        return f"SELECT {cq}, COUNT(*) AS cnt FROM {full_tbl} WHERE {pq} = {p} GROUP BY {cq}"

    def build_dup_exact_sql(self, full_tbl, part_col, key_col):
        p = self.param_token
        kq = self.qid(key_col)
        pq = self.qid(part_col)
        return (
            f"SELECT COUNT(*) FROM ("
            f"SELECT {kq} FROM {full_tbl} WHERE {pq} = {p} GROUP BY {kq} HAVING COUNT(*) > 1"
            f") dup_sub"
        )

    def build_sync_sql(self, full_tbl, part_col, sync):
        p = self.param_token
        pq = self.qid(part_col)
        id_c = self.qid(sync.get("id_col", "id_banghi"))
        ev_c = self.qid(sync.get("event_col", "sukien"))
        ver_c = self.qid(sync.get("version_col", "phienban"))
        ts_col = sync.get("ts_col", "thoigian_capnhat")
        ts_c = self.qid(ts_col)
        dt_c = self.qid(sync.get("date_col", "ngay_capnhat"))
        ts_chk = self.regex_fail_expr(ts_col, "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}")
        return (
            f"SELECT COUNT(*) AS total, "
            f"SUM(CASE WHEN {id_c} IS NULL OR {id_c} = '' THEN 1 ELSE 0 END) AS fail_id, "
            f"SUM(CASE WHEN {ev_c} NOT IN ('NEW','UPDATE','CANCEL') OR {ev_c} IS NULL THEN 1 ELSE 0 END) AS fail_event, "
            f"SUM(CASE WHEN {ver_c} IS NULL OR {ver_c} <= 0 THEN 1 ELSE 0 END) AS fail_ver, "
            f"SUM(CASE WHEN {ts_c} IS NULL OR {ts_chk} THEN 1 ELSE 0 END) AS fail_ts, "
            f"SUM(CASE WHEN {dt_c} IS NULL THEN 1 ELSE 0 END) AS fail_date "
            f"FROM {full_tbl} WHERE {pq} = {p}"
        )

    def build_schema_sql(self, schema, table):
        p = self.param_token
        return (
            f"SELECT column_name, data_type, is_nullable FROM information_schema.columns "
            f"WHERE table_schema = {p} AND table_name = {p} ORDER BY ordinal_position"
        )

    def build_table_stats_sql(self, schema, table):
        p = self.param_token
        return (
            f"SELECT COALESCE(table_rows, 0) AS row_cnt, 0 AS total_bytes "
            f"FROM information_schema.tables WHERE table_schema = {p} AND table_name = {p}"
        )

    def build_grants_sql(self, schema, table):
        p = self.param_token
        return (
            f"SELECT grantee, privilege_type FROM information_schema.table_privileges "
            f"WHERE table_schema = {p} AND table_name = {p}"
        )

    def build_partitions_sql(self, schema, table, part_col="ngay_du_lieu"):
        p = self.param_token
        return (
            f"SELECT partition_name, table_rows FROM information_schema.partitions "
            f"WHERE table_schema = {p} AND table_name = {p}"
        )

    def build_queries(self, table, spec):
        if isinstance(spec, dict) and ("asset_fqn" in spec or "period" in spec):
            spec = asset_spec.spec_to_legacy_dict(spec)
        schema = spec.get("schema", "")
        full_tbl = self.qualified_table(schema, table)
        q = OrderedDict()
        scan_mode = (spec.get("scan_mode") or "incremental").strip().lower()
        if scan_mode == "metadata_only":
            q["schema"] = self.build_schema_sql(schema, table)
            q["table_stats"] = self.build_table_stats_sql(schema, table)
            q["grants"] = self.build_grants_sql(schema, table)
            q["partitions"] = self.build_partitions_sql(schema, table)
            return q

        part_col = str(spec.get("partition_column") or spec.get("period_column") or "").strip()
        if not part_col:
            raise ValueError(
                f"Thiếu cột kỳ dữ liệu (period.column / partition_column) cho bảng '{table}' (SPEC-G9)"
            )
        q["agg"] = self.build_agg_sql(full_tbl, part_col, spec)
        for c in list(spec.get("segment_columns", {})) + list(spec.get("category_columns", [])):
            q[f"group__{c}"] = self.build_group_sql(full_tbl, part_col, c)
        if spec.get("key_column"):
            q["dup_exact"] = self.build_dup_exact_sql(full_tbl, part_col, spec["key_column"])
        for rid, r in (spec.get("rules") or {}).items():
            if isinstance(r, dict) and r.get("sql"):
                q[f"rule__{rid}"] = r["sql"]
        if spec.get("sync_fields"):
            q["sync_rules"] = self.build_sync_sql(full_tbl, part_col, spec["sync_fields"])
        q["schema"] = self.build_schema_sql(schema, table)
        q["table_stats"] = self.build_table_stats_sql(schema, table)
        q["grants"] = self.build_grants_sql(schema, table)
        q["partitions"] = self.build_partitions_sql(schema, table, part_col)
        return q


class SQLiteAdapter(BaseAdapter):
    db_type = "sqlite"
    label = "SQLite"
    driver_modules = ("sqlite3",)
    default_port = 0
    supports_approx = False
    supports_percentile = False
    param_token = "?"

    def qualified_table(self, schema, table):
        return self.qid(table)

    def regex_fail_expr(self, col, pattern):
        cq = self.qid(col)
        return f"({cq} IS NULL OR length({cq}) < 19 OR substr({cq},5,1)!='-' OR substr({cq},11,1)!='T')"

    def build_schema_sql(self, schema, table):
        return f"PRAGMA table_info({self.qid(table)})"

    def build_table_stats_sql(self, schema, table):
        return f"SELECT COUNT(*) AS row_cnt, 0 AS total_bytes FROM {self.qid(table)}"

    def build_grants_sql(self, schema, table):
        return "SELECT 'sqlite_local' AS grantee, 'ALL' AS privilege_type"

    def build_partitions_sql(self, schema, table, part_col="ngay_du_lieu"):
        pq = self.qid(part_col or "ngay_du_lieu")
        return (
            f"SELECT {pq} AS partition_name, COUNT(*) AS table_rows "
            f"FROM {self.qid(table)} GROUP BY {pq} ORDER BY {pq} DESC LIMIT 30"
        )


class DuckDBAdapter(BaseAdapter):
    db_type = "duckdb"
    label = "DuckDB"
    driver_modules = ("duckdb",)
    default_port = 0
    supports_approx = True
    supports_percentile = True
    param_token = "?"

    def qualified_table(self, schema, table):
        return f"{self.qid(schema)}.{self.qid(table)}" if schema and schema != "main" else self.qid(table)

    def distinct_expr(self, col):
        return f"APPROX_COUNT_DISTINCT({self.qid(col)})"

    def percentile_expr(self, col, q=0.95):
        return f"APPROX_QUANTILE({self.qid(col)}, {q})"

    def regex_fail_expr(self, col, pattern):
        return f"NOT regexp_matches(COALESCE({self.qid(col)}, ''), '{pattern}')"

    def build_table_stats_sql(self, schema, table):
        p = self.param_token
        return f"SELECT estimated_size AS row_cnt, 0 AS total_bytes FROM duckdb_tables() WHERE table_name = {p}"

    def build_grants_sql(self, schema, table):
        return "SELECT current_user() AS grantee, 'LOCAL' AS privilege_type"

    def build_partitions_sql(self, schema, table, part_col="ngay_du_lieu"):
        p = self.param_token
        return f"SELECT table_name AS partition_name, estimated_size AS table_rows FROM duckdb_tables() WHERE table_name = {p}"


class PostgresAdapter(BaseAdapter):
    db_type = "postgresql"
    label = "PostgreSQL"
    driver_modules = ("psycopg", "psycopg2")
    default_port = 5432
    supports_approx = False
    supports_percentile = True
    param_token = "%s"

    def percentile_expr(self, col, q=0.95):
        return f"PERCENTILE_CONT({q}) WITHIN GROUP (ORDER BY {self.qid(col)})"

    def regex_fail_expr(self, col, pattern):
        return f"COALESCE({self.qid(col)}, '') !~ '{pattern}'"

    def statement_timeout_sql(self, timeout_s):
        return f"SET statement_timeout = {max(1, int(timeout_s)) * 1000}"

    def build_table_stats_sql(self, schema, table):
        p = self.param_token
        return (
            f"SELECT COALESCE(c.reltuples::bigint, 0) AS row_cnt, "
            f"pg_total_relation_size(c.oid) AS total_bytes "
            f"FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            f"WHERE n.nspname = {p} AND c.relname = {p}"
        )

    def build_grants_sql(self, schema, table):
        p = self.param_token
        return (
            f"SELECT grantee, privilege_type FROM information_schema.role_table_grants "
            f"WHERE table_schema = {p} AND table_name = {p}"
        )

    def build_partitions_sql(self, schema, table, part_col="ngay_du_lieu"):
        p = self.param_token
        return (
            f"SELECT child.relname AS partition_name, COALESCE(child.reltuples::bigint, 0) AS table_rows "
            f"FROM pg_inherits i "
            f"JOIN pg_class parent ON parent.oid = i.inhparent "
            f"JOIN pg_namespace ns ON ns.oid = parent.relnamespace "
            f"JOIN pg_class child ON child.oid = i.inhrelid "
            f"WHERE ns.nspname = {p} AND parent.relname = {p}"
        )


class MySQLSingleStoreAdapter(BaseAdapter):
    db_type = "mysql_singlestore"
    label = "MySQL / SingleStore"
    driver_modules = ("singlestoredb", "pymysql", "mysql.connector")
    default_port = 3306
    supports_approx = True
    supports_percentile = True
    param_token = "%s"

    def qid(self, name):
        return f"`{name}`"

    def distinct_expr(self, col):
        return f"APPROX_COUNT_DISTINCT({self.qid(col)})"

    def percentile_expr(self, col, q=0.95):
        return f"APPROX_PERCENTILE({self.qid(col)}, {q})"

    def regex_fail_expr(self, col, pattern):
        return f"COALESCE({self.qid(col)}, '') NOT RLIKE '{pattern}'"

    def statement_timeout_sql(self, timeout_s):
        """POL-07 (UC-17.O4): SingleStore bỏ qua max_execution_time; thời gian chạy áp qua Resource Pool QUERY_TIMEOUT và driver read_timeout."""
        return None

    def driver_timeout_kwargs(self, timeout_s):
        return {"read_timeout": max(1, int(timeout_s))}

    def build_schema_sql(self, schema, table):
        p = self.param_token
        return (
            f"SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE FROM information_schema.COLUMNS "
            f"WHERE TABLE_SCHEMA = {p} AND TABLE_NAME = {p} ORDER BY ORDINAL_POSITION"
        )

    def build_table_stats_sql(self, schema, table):
        p = self.param_token
        return (
            f"SELECT COALESCE(TABLE_ROWS, 0) AS row_cnt, "
            f"COALESCE(DATA_LENGTH, 0) + COALESCE(INDEX_LENGTH, 0) AS total_bytes "
            f"FROM information_schema.TABLES WHERE TABLE_SCHEMA = {p} AND TABLE_NAME = {p}"
        )

    def build_grants_sql(self, schema, table):
        p = self.param_token
        return (
            f"SELECT GRANTEE, PRIVILEGE_TYPE FROM information_schema.TABLE_PRIVILEGES "
            f"WHERE TABLE_SCHEMA = {p} AND TABLE_NAME = {p}"
        )

    def build_partitions_sql(self, schema, table, part_col="ngay_du_lieu"):
        p = self.param_token
        return (
            f"SELECT PARTITION_NAME, TABLE_ROWS FROM information_schema.PARTITIONS "
            f"WHERE TABLE_SCHEMA = {p} AND TABLE_NAME = {p} AND PARTITION_NAME IS NOT NULL"
        )


class SQLServerAdapter(BaseAdapter):
    db_type = "sqlserver"
    label = "SQL Server"
    driver_modules = ("pyodbc", "pymssql")
    default_port = 1433
    supports_approx = True
    supports_percentile = True
    param_token = "?"

    def qid(self, name):
        return f"[{name}]"

    def distinct_expr(self, col):
        return f"APPROX_COUNT_DISTINCT({self.qid(col)})"

    def percentile_expr(self, col, q=0.95):
        return f"MAX(PERCENTILE_CONT({q}) WITHIN GROUP (ORDER BY {self.qid(col)}) OVER ())"

    def regex_fail_expr(self, col, pattern):
        return f"PATINDEX('[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T%', COALESCE({self.qid(col)}, '')) = 0"

    def statement_timeout_sql(self, timeout_s):
        """POL-07 (UC-17.O4): SQL Server áp timeout truy vấn ở tầng driver (cursor/connection timeout); không dùng LOCK_TIMEOUT."""
        return None

    def driver_timeout_kwargs(self, timeout_s):
        return {"timeout": max(1, int(timeout_s))}

    def build_schema_sql(self, schema, table):
        p = self.param_token
        return (
            f"SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE FROM INFORMATION_SCHEMA.COLUMNS "
            f"WHERE TABLE_SCHEMA = {p} AND TABLE_NAME = {p} ORDER BY ORDINAL_POSITION"
        )

    def build_table_stats_sql(self, schema, table):
        p = self.param_token
        return (
            f"SELECT SUM(ps.row_count) AS row_cnt, SUM(ps.used_page_count) * 8192 AS total_bytes "
            f"FROM sys.dm_db_partition_stats ps JOIN sys.tables t ON ps.object_id = t.object_id "
            f"JOIN sys.schemas s ON t.schema_id = s.schema_id "
            f"WHERE s.name = {p} AND t.name = {p} AND ps.index_id IN (0, 1)"
        )

    def build_grants_sql(self, schema, table):
        p = self.param_token
        return (
            f"SELECT GRANTEE, PRIVILEGE_TYPE FROM INFORMATION_SCHEMA.TABLE_PRIVILEGES "
            f"WHERE TABLE_SCHEMA = {p} AND TABLE_NAME = {p}"
        )

    def build_partitions_sql(self, schema, table, part_col="ngay_du_lieu"):
        p = self.param_token
        return (
            f"SELECT p.partition_number AS partition_name, p.rows AS table_rows "
            f"FROM sys.partitions p JOIN sys.tables t ON p.object_id = t.object_id "
            f"JOIN sys.schemas s ON t.schema_id = s.schema_id "
            f"WHERE s.name = {p} AND t.name = {p} AND p.index_id IN (0, 1)"
        )


class OracleAdapter(BaseAdapter):
    db_type = "oracle"
    label = "Oracle Database"
    driver_modules = ("oracledb", "cx_Oracle")
    default_port = 1521
    supports_approx = True
    supports_percentile = True
    param_token = ":day"

    def percentile_expr(self, col, q=0.95):
        return f"PERCENTILE_CONT({q}) WITHIN GROUP (ORDER BY {self.qid(col)})"

    def distinct_expr(self, col):
        return f"APPROX_COUNT_DISTINCT({self.qid(col)})"

    def regex_fail_expr(self, col, pattern):
        return f"NOT REGEXP_LIKE(NVL({self.qid(col)}, ''), '{pattern}')"

    def statement_timeout_sql(self, timeout_s):
        """POL-07 (UC-17.O4): Oracle áp timeout qua driver call_timeout (ms); tránh ALTER SESSION SET MAX_IDLE_TIME (ORA-02248)."""
        return None

    def driver_timeout_kwargs(self, timeout_s):
        return {"call_timeout": max(1, int(timeout_s)) * 1000}

    def build_schema_sql(self, schema, table):
        return (
            "SELECT COLUMN_NAME, DATA_TYPE, NULLABLE FROM ALL_TAB_COLUMNS "
            "WHERE OWNER = UPPER(:schema_name) AND TABLE_NAME = UPPER(:table_name) ORDER BY COLUMN_ID"
        )

    def build_table_stats_sql(self, schema, table):
        return (
            "SELECT NVL(NUM_ROWS, 0) AS row_cnt, NVL(BLOCKS, 0) * 8192 AS total_bytes "
            "FROM ALL_TABLES WHERE OWNER = UPPER(:schema_name) AND TABLE_NAME = UPPER(:table_name)"
        )

    def build_grants_sql(self, schema, table):
        return (
            "SELECT GRANTEE, PRIVILEGE FROM ALL_TAB_PRIVS "
            "WHERE TABLE_SCHEMA = UPPER(:schema_name) AND TABLE_NAME = UPPER(:table_name)"
        )

    def build_partitions_sql(self, schema, table, part_col="ngay_du_lieu"):
        return (
            "SELECT PARTITION_NAME, NUM_ROWS FROM ALL_TAB_PARTITIONS "
            "WHERE TABLE_OWNER = UPPER(:schema_name) AND TABLE_NAME = UPPER(:table_name)"
        )


class ClickHouseAdapter(BaseAdapter):
    db_type = "clickhouse"
    label = "ClickHouse"
    driver_modules = ("clickhouse_connect", "clickhouse_driver")
    default_port = 8123
    supports_approx = True
    supports_percentile = True
    param_token = "%(day)s"

    def qid(self, name):
        return f"`{name}`"

    def distinct_expr(self, col):
        return f"uniqHLL12({self.qid(col)})"

    def percentile_expr(self, col, q=0.95):
        return f"quantile({q})({self.qid(col)})"

    def regex_fail_expr(self, col, pattern):
        return f"NOT match(ifNull({self.qid(col)}, ''), '{pattern}')"

    def statement_timeout_sql(self, timeout_s):
        return f"SET max_execution_time = {max(1, int(timeout_s))}"

    def build_schema_sql(self, schema, table):
        return (
            "SELECT name AS column_name, type AS data_type, is_in_partition_key "
            "FROM system.columns WHERE database = %(schema_name)s AND table = %(table_name)s ORDER BY position"
        )

    def build_table_stats_sql(self, schema, table):
        return (
            "SELECT COALESCE(SUM(rows), 0) AS row_cnt, COALESCE(SUM(bytes_on_disk), 0) AS total_bytes "
            "FROM system.parts WHERE database = %(schema_name)s AND table = %(table_name)s AND active = 1"
        )

    def build_grants_sql(self, schema, table):
        return (
            "SELECT user_name AS grantee, access_type AS privilege_type "
            "FROM system.grants WHERE database = %(schema_name)s AND table = %(table_name)s"
        )

    def build_partitions_sql(self, schema, table, part_col="ngay_du_lieu"):
        return (
            "SELECT partition_id AS partition_name, SUM(rows) AS table_rows "
            "FROM system.parts WHERE database = %(schema_name)s AND table = %(table_name)s AND active = 1 "
            "GROUP BY partition_id ORDER BY partition_id DESC LIMIT 30"
        )


ADAPTERS = OrderedDict([
    ("sqlite", SQLiteAdapter()),
    ("duckdb", DuckDBAdapter()),
    ("postgresql", PostgresAdapter()),
    ("mysql_singlestore", MySQLSingleStoreAdapter()),
    ("sqlserver", SQLServerAdapter()),
    ("oracle", OracleAdapter()),
    ("clickhouse", ClickHouseAdapter()),
])


def _has_driver(mod_name):
    try:
        return importlib.util.find_spec(mod_name) is not None
    except (ModuleNotFoundError, ImportError, ValueError):
        return False


def get_adapter(db_type):
    key = (db_type or "").strip().lower()
    if key not in ADAPTERS:
        raise ValueError(f"db_type '{db_type}' không hỗ trợ; phải thuộc {list(ADAPTERS.keys())}")
    return ADAPTERS[key]


def list_dialects():
    out = []
    for k, adp in ADAPTERS.items():
        installed = [m for m in adp.driver_modules if _has_driver(m)]
        out.append({
            "db_type": k,
            "label": adp.label,
            "default_port": adp.default_port,
            "supports_approx": adp.supports_approx,
            "supports_percentile": adp.supports_percentile,
            "driver_modules": list(adp.driver_modules),
            "driver_installed": installed[0] if installed else None,
        })
    return out


def build_queries(db_type, table, spec):
    """Sinh bộ truy vấn SQL push-down đúng cú pháp của dialect được chọn (dry-run hoặc thực thi)."""
    return get_adapter(db_type).build_queries(table, spec)


def test_connection(conn_cfg):
    """Kiểm tra cấu hình kết nối (chạy thật với SQLite/DuckDB local nếu có driver; validation + dry-run với DB ngoài)."""
    t0 = time.perf_counter()
    db_type = (conn_cfg.get("db_type") or "").strip().lower()
    adp = get_adapter(db_type)
    installed = [m for m in adp.driver_modules if _has_driver(m)]

    if db_type == "sqlite":
        path_str = (conn_cfg.get("local_sqlite_path") or conn_cfg.get("database_name") or "").strip()
        if not path_str:
            return {"ok": False, "db_type": db_type, "error": "Chưa chỉ định đường dẫn file SQLite"}
        p = Path(path_str)
        if not p.exists():
            return {"ok": False, "db_type": db_type, "error": f"Không tìm thấy file SQLite: {p}"}
        con = sqlite3.connect(str(p))
        try:
            cnt = con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0]
        finally:
            con.close()
        return {
            "ok": True, "db_type": db_type, "mode": "live", "driver": "sqlite3",
            "table_count": int(cnt), "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "message": f"Kết nối SQLite thành công ({cnt} bảng)",
        }

    if db_type == "duckdb":
        if "duckdb" in installed:
            ddb = importlib.import_module("duckdb")
            path_str = (conn_cfg.get("local_sqlite_path") or conn_cfg.get("database_name") or ":memory:").strip()
            con = ddb.connect(path_str, read_only=False)
            try:
                cnt = con.execute("SELECT COUNT(*) FROM duckdb_tables()").fetchone()[0]
            finally:
                con.close()
            return {
                "ok": True, "db_type": db_type, "mode": "live", "driver": "duckdb",
                "table_count": int(cnt), "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                "message": f"Kết nối DuckDB thành công ({cnt} bảng)",
            }
        return {
            "ok": True, "db_type": db_type, "mode": "dry_run_ready", "driver": None,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "message": "Chưa cài gói Python 'duckdb'; bộ sinh SQL DuckDB dialect và dry-run đã sẵn sàng.",
        }

    # Các CSDL server ngoài (PostgreSQL, SingleStore/MySQL, SQL Server, Oracle, ClickHouse):
    # Kiểm tra tham số kết nối & driver theo RB-06 (không tự mở kết nối mạng trong kiểm tra mặc định).
    host = (conn_cfg.get("host") or "").strip()
    dbname = (conn_cfg.get("database_name") or "").strip()
    if not host or not dbname:
        return {"ok": False, "db_type": db_type, "error": "Cần khai báo host và database_name cho kết nối này"}
    return {
        "ok": True, "db_type": db_type, "mode": "dry_run_ready",
        "driver": installed[0] if installed else None,
        "auth_env_var": (conn_cfg.get("auth_env_var") or "").strip(),
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        "message": (
            f"Cấu hình hợp lệ cho {adp.label} ({host}:{conn_cfg.get('port') or adp.default_port}/{dbname}). "
            + (f"Driver '{installed[0]}' đã cài." if installed else f"Chưa cài driver ({'/'.join(adp.driver_modules)}); hỗ trợ Dry-Run SQL đẩy về.")
        ),
    }


def resolve_source_limits(policy_source_limits, source_name="default"):
    """POL-07 (UC-17): Lấy giới hạn tài nguyên cho nguồn; chưa khai báo riêng thì dùng khóa 'default' từ policy.json."""
    cfg = policy_source_limits if isinstance(policy_source_limits, dict) else {}
    base = _default_source_limits()
    if isinstance(cfg.get("default"), dict):
        base.update(cfg["default"])
    if source_name and source_name != "default" and isinstance(cfg.get(source_name), dict):
        base.update(cfg[source_name])
    return base


def _is_timeout_error(exc):
    if isinstance(exc, TimeoutError):
        return True
    msg = str(exc).lower()
    return any(tok in msg for tok in ("interrupted", "timeout", "timed out", "max_execution_time", "canceling statement", "query_timeout"))


def run_with_source_limits(tasks, policy_source_limits, source_name="default", resource_constrained=False, error_sink=None):
    """POL-07 (UC-17.O3–O5): Thực thi danh sách tác vụ đo có giới hạn số truy vấn đồng thời, thứ tự Tier, timeout và bỏ Tier 4 khi thiếu tài nguyên.

    Mỗi phần tử trong `tasks` là dict: {"table_name": str, "tier": int, "fn": callable(timeout_s)}.
    """
    limits = resolve_source_limits(policy_source_limits, source_name)
    timeout_s = float(limits["statement_timeout_s"])
    max_conc = max(1, int(limits["max_concurrent"]))
    tier_prio = bool(limits.get("tier_priority", True))
    skip_t4 = bool(limits.get("skip_tier4_when_constrained", True))

    indexed = list(enumerate(tasks))
    if tier_prio:
        indexed.sort(key=lambda pair: (int(pair[1].get("tier", 4)), pair[0]))

    ordered_tasks = [t for _, t in indexed]
    skipped = []
    runnable = []
    for t in ordered_tasks:
        tier = int(t.get("tier", 4))
        if resource_constrained and skip_t4 and tier == 4:
            rec = {
                "table_name": t.get("table_name", ""),
                "tier": tier,
                "status": "SKIPPED",
                "reason": "skip_tier4_when_constrained",
                "detail": f"Bỏ qua bảng Tier 4 '{t.get('table_name', '')}' do nguồn '{source_name}' thiếu tài nguyên",
            }
            skipped.append(rec)
            if callable(error_sink):
                error_sink(rec)
        else:
            runnable.append(t)

    sem = threading.Semaphore(max_conc)
    active_lock = threading.Lock()
    active_now = [0]
    max_observed_conc = [0]
    start_order = []
    results = []
    errors = []

    def _run_one(task):
        with sem:
            with active_lock:
                active_now[0] += 1
                if active_now[0] > max_observed_conc[0]:
                    max_observed_conc[0] = active_now[0]
                start_order.append(task.get("table_name", ""))
            try:
                val = task["fn"](timeout_s)
                return {"table_name": task.get("table_name", ""), "tier": int(task.get("tier", 4)), "status": "OK", "result": val}
            except Exception as exc:
                is_to = _is_timeout_error(exc)
                return {
                    "table_name": task.get("table_name", ""),
                    "tier": int(task.get("tier", 4)),
                    "status": "ERROR",
                    "reason": "statement_timeout" if is_to else "collection_error",
                    "detail": (f"Vượt thời gian chạy tối đa {timeout_s}s: {exc}" if is_to else str(exc)),
                }
            finally:
                with active_lock:
                    active_now[0] -= 1

    # Khi max_concurrent == 1 chạy tuần tự để giữ đúng thứ tự tuyệt đối; khi > 1 dùng ThreadPoolExecutor(max_workers=max_conc)
    if max_conc == 1:
        outcomes = [_run_one(t) for t in runnable]
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_conc) as pool:
            futs = [pool.submit(_run_one, t) for t in runnable]
            outcomes = [f.result() for f in futs]

    for o in outcomes:
        if o["status"] == "OK":
            results.append(o)
        else:
            if callable(error_sink):
                error_sink(o)
            errors.append(o)

    return {
        "limits": limits,
        "start_order": start_order,
        "max_observed_concurrent": max_observed_conc[0],
        "results": results,
        "errors": errors,
        "skipped": skipped,
    }


def fetch_day_sqlite_points(db_path, table, spec, day, collected_at, segment_sets=None, timeout_s=None):
    """POL-07 (UC-17.O3–O4): Pha đọc chỉ-đọc chạy được song song trên kết nối SQLite riêng; trả (points, seg_batches) nguyên tử.

    Nếu bất kỳ truy vấn con nào vượt timeout_s -> ném OperationalError(interrupted) trước khi ghi bất kỳ điểm nào vào Engine.
    """
    if isinstance(spec, dict) and ("asset_fqn" in spec or "period" in spec):
        spec = asset_spec.spec_to_legacy_dict(spec)
    q = build_queries("sqlite", table, spec)
    base = {"table_name": table, "observed_for": day, "collected_at": collected_at}
    seg_sets = segment_sets if isinstance(segment_sets, dict) else {}
    points = []
    seg_batches = []
    wh = db_path if isinstance(db_path, sqlite3.Connection) else sqlite3.connect(str(db_path))
    close_after = not isinstance(db_path, sqlite3.Connection)
    deadline = (time.monotonic() + float(timeout_s)) if timeout_s is not None else None
    if deadline is not None:
        wh.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 1000)
    try:
        cur = wh.cursor()
        cur.execute(q["agg"], (day,))
        row = cur.fetchone()
        names = [d[0] for d in cur.description]
        agg = dict(zip(names, row)) if row else {"n": 0}
        n = float(agg.get("n") or 0.0)

        points.append({**base, "metric": "rows_inserted", "value": n})

        for c in spec.get("null_columns", []):
            v = float(agg.get(f"null__{c}") or 0.0)
            points.append({**base, "metric": "null_rate", "column_name": c,
                           "value": (v / n if n else 0.0), "numerator": v, "denominator": n})

        for c in spec.get("distinct_columns", []):
            points.append({**base, "metric": "distinct_approx", "column_name": c,
                           "value": float(agg.get(f"distinct__{c}") or 0.0)})

        for c in spec.get("numeric_columns", []):
            for stat in ("mean", "max"):
                points.append({**base, "metric": "numeric_profile", "column_name": c,
                               "segment_key": stat, "value": float(agg.get(f"{stat}__{c}") or 0.0)})

        for c, seg_set in (spec.get("segment_columns") or {}).items():
            counts = {str(k): float(v) for k, v in wh.execute(q[f"group__{c}"], (day,)).fetchall() if k is not None}
            if seg_set and seg_set in seg_sets:
                seg_batches.append(({**base, "column_name": c, "metric": "segment_row_count"}, counts, seg_set))
            else:
                for sk, sv in counts.items():
                    points.append({**base, "column_name": c, "metric": "segment_row_count", "segment_key": sk, "value": sv})

        for c in spec.get("category_columns", []):
            dist = {str(k): float(v) for k, v in wh.execute(q[f"group__{c}"], (day,)).fetchall() if k is not None}
            points.append({**base, "metric": "category_distribution", "column_name": c, "payload": dist})

        if spec.get("key_column"):
            dup = float(wh.execute(q["dup_exact"], (day,)).fetchone()[0]) if float(agg.get("dup_approx") or 0) > 0 else 0.0
            points.append({**base, "metric": "duplicate_count", "column_name": spec["key_column"], "value": dup})

        for qk, sql_rule in q.items():
            if not qk.startswith("rule__"):
                continue
            rid = qk[len("rule__"):]
            rr = wh.execute(sql_rule, (day,) if "?" in sql_rule else ()).fetchone()
            if rr is not None:
                fail_cnt = float(rr[0] or 0.0)
                total_cnt = float(rr[1] if len(rr) > 1 and rr[1] is not None else n)
                points.append({
                    **base,
                    "metric": "rule_fail_rate",
                    "segment_key": rid,
                    "value": (fail_cnt / total_cnt if total_cnt > 0 else 0.0),
                    "numerator": fail_cnt,
                    "denominator": total_cnt,
                })

        if "sync_rules" in q:
            sync = spec["sync_fields"]
            sr = wh.execute(q["sync_rules"], (day,)).fetchone()
            stotal = float(sr[0] or 0)
            for idx, (code, col_key, def_col) in enumerate((
                ("SYNC-ID", "id_col", "id_banghi"),
                ("SYNC-EVENT", "event_col", "sukien"),
                ("SYNC-VER", "version_col", "phienban"),
                ("SYNC-TS", "ts_col", "thoigian_capnhat"),
                ("SYNC-DATE", "date_col", "ngay_capnhat"),
            ), start=1):
                fv = float(sr[idx] or 0)
                points.append({**base, "metric": "rule_fail_rate", "column_name": sync.get(col_key, def_col),
                               "segment_key": code, "value": (fv / stotal if stotal else 0.0),
                               "numerator": fv, "denominator": stotal})

        cols = wh.execute(q["schema"]).fetchall()
        points.append({**base, "metric": "schema_snapshot", "payload": {r[1]: f"{r[2]}|{'NO' if r[3] else 'YES'}" for r in cols}})

        tot = wh.execute(q["table_stats"]).fetchone()
        points.append({**base, "metric": "row_count", "value": float(tot[0] if tot else 0)})
    finally:
        if deadline is not None:
            wh.set_progress_handler(None, 0)
        if close_after:
            wh.close()
    return points, seg_batches


def ingest_fetched_points(eng, points, seg_batches):
    """Pha ghi nguyên tử trên main thread vào Engine sau khi toàn bộ truy vấn của bảng hoàn tất."""
    pts = 0
    for p in points:
        eng.ingest(p)
        pts += 1
    for base, counts, seg_set in seg_batches:
        eng.ingest_segments(base, counts, seg_set)
        pts += len(list(eng.d["segment_sets"][seg_set])) + sum(1 for k in counts if k not in eng.d["segment_sets"][seg_set])
    return pts


def collect_day_sqlite(eng, db_path, table, spec, day, collected_at, timeout_s=None):
    """Thu metric push-down nguyên tử cho 1 bảng trên SQLite (POL-07 / UC-17.O4: lỗi/timeout không để lại điểm dở dang)."""
    points, seg_batches = fetch_day_sqlite_points(
        db_path, table, spec, day, collected_at,
        segment_sets=eng.d.get("segment_sets"), timeout_s=timeout_s,
    )
    return ingest_fetched_points(eng, points, seg_batches)
