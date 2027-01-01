"""SP-12 Agents 3, 4, 5 & 6: Bộ thu thập SQL Push-Down có cấu trúc cho ĐỦ 16 nhóm DQ (DQ-01..DQ-16)
và thực thi đa CSDL (7 Dialect: SQLite, DuckDB, PostgreSQL, SingleStore/MySQL, SQL Server, Oracle, ClickHouse).

Nguyên tắc bắt buộc (AGENTS.md R-01..R-07, R-18):
- TUYỆT ĐỐI KHÔNG cho phép nhập SQL tùy ý từ UI — mọi quy tắc phải đi qua cấu trúc rule_spec đã xác thực.
- Mọi định danh (schema, table, column) đều kiểm tra regex `IDENT_RE` và bọc `adapter.qid()`.
- Mọi giá trị đều truyền qua parameter binding theo `adapter.param_token` (`?` hoặc `%s`).
- KHÔNG tải toàn bộ dữ liệu bảng về bộ nhớ Python — đẩy toàn bộ phép tổng hợp (COUNT, SUM, GROUP BY, LEFT JOIN, histogram bin) xuống CSDL nguồn.
- Tái sử dụng trực tiếp `dq_ew.detect` và `dq_ew.Engine` (KHÔNG tạo engine thứ hai!).
- SQLite chạy trực tiếp stdlib; DuckDB & các dialect khác chạy thực khi driver + kết nối khả dụng, nếu thiếu driver hoặc nguồn thật trả tường minh `UNVERIFIED` (KHÔNG giả mạo PASS!).
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import importlib
import importlib.util
import json
import math
from pathlib import Path
import re
import sqlite3
import statistics as st
import sys
import time
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import db_adapters
import detect
from engine import Engine

TZ_VN = timezone(timedelta(hours=7))
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")

SEVEN_DIALECTS = (
    "sqlite",
    "duckdb",
    "postgresql",
    "mysql_singlestore",
    "sqlserver",
    "oracle",
    "clickhouse",
)

ALL_16_DQ_CODES = tuple(f"DQ-{i:02d}" for i in range(1, 17))
ALL_DQ_CODES = ALL_16_DQ_CODES

SAFE_SQL_OPS = {"=", "!=", "<", "<=", ">", ">="}

BUILTIN_FORMAT_REGEX = {
    "iso_date": r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$",
    "iso_ts": r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}",
    "email": r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    "phone_vn": r"^(0|\+84)[0-9]{9,10}$",
    "numeric_id": r"^[0-9]{6,20}$",
    "uuid": r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$",
}

FORBIDDEN_RAW_SQL_KEYS = ("raw_sql", "custom_sql", "sql", "where_clause", "sql_expr", "expression")


def normalize_dialect(db_type: str) -> str:
    d = str(db_type or "sqlite").strip().lower()
    if d in ("mysql", "singlestore", "mariadb"):
        return "mysql_singlestore"
    if d in ("postgres", "pg"):
        return "postgresql"
    if d in ("mssql", "tsql"):
        return "sqlserver"
    if d not in db_adapters.ADAPTERS:
        raise ValueError(f"Dialect không hỗ trợ: '{db_type}'. Hỗ trợ 7 dialect: {list(SEVEN_DIALECTS)}")
    return d


def qid_checked(name: str, adapter: Any, label: str = "identifier") -> str:
    val = str(name or "").strip()
    if not val or not IDENT_RE.match(val):
        raise ValueError(f"Định danh SQL không hợp lệ cho {label}: '{name}' (chỉ cho phép [A-Za-z_][A-Za-z0-9_]* — R-05)")
    return adapter.qid(val)


# Cặp ngưỡng (cảnh báo, sự cố) mà evaluate_dq_via_real_engine thực sự đọc cho từng nhóm DQ
THRESHOLD_KEYS: dict[str, tuple[str, str]] = {
    "DQ-01": ("warn_lag_min", "fail_lag_min"),
    "DQ-08": ("warn_psi", "fail_psi"),
    "DQ-10": ("warn_eta_min", "fail_eta_min"),
    "DQ-12": ("warn_impact", "fail_impact"),
    "DQ-14": ("warn_score", "fail_score"),
    "DQ-15": ("warn_drift", "fail_drift"),
    **{f"DQ-{i:02d}": ("warn_threshold", "fail_threshold") for i in (3, 4, 5, 6, 7, 11, 13)},
}
RATE_DQ_CODES = frozenset({"DQ-03", "DQ-04", "DQ-05", "DQ-06", "DQ-07", "DQ-13"})
# Nhóm DQ đọc trực tiếp một cột do người dùng chọn: thiếu cột thì không có gì để đo
COLUMN_REQUIRED_DQ = {
    "DQ-03": "column", "DQ-04": "column", "DQ-05": "column",
    "DQ-07": "fk_col", "DQ-08": "column", "DQ-14": "segment_col",
}


def finite_number(value: Any, label: str) -> float:
    """Ép số hữu hạn; bool, NaN, vô cực hoặc chữ đều bị từ chối bằng lỗi đọc được."""
    if isinstance(value, bool):
        raise ValueError(f"{label} phải là số")
    try:
        x = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} phải là số") from None
    if not math.isfinite(x):
        raise ValueError(f"{label} phải là số hữu hạn")
    return x


def _validate_threshold_pairs(dq_code: str, spec: dict[str, Any]) -> None:
    """Ngưỡng phải là số, đúng thứ tự (cảnh báo <= sự cố) và đúng đơn vị; ô để trống nghĩa là dùng mặc định."""
    w_key, f_key = THRESHOLD_KEYS.get(dq_code, ("", ""))
    for key, label in ((w_key, "Ngưỡng cảnh báo"), (f_key, "Ngưỡng sự cố")):
        if not key:
            continue
        if spec.get(key) in (None, ""):
            spec.pop(key, None)
            continue
        spec[key] = finite_number(spec[key], label)
        if spec[key] < 0:
            raise ValueError(f"{label} không được âm")
        if dq_code in RATE_DQ_CODES and spec[key] > 1:
            raise ValueError(f"{label} là tỷ lệ, phải trong khoảng 0..1 (ví dụ 5% = 0.05)")
    if w_key in spec and f_key in spec and spec[w_key] > spec[f_key]:
        raise ValueError("Ngưỡng cảnh báo phải nhỏ hơn hoặc bằng ngưỡng sự cố")
    if dq_code == "DQ-02" and spec.get("min_rows") in (None, ""):
        spec.pop("min_rows", None)
    elif dq_code == "DQ-02":
        spec["min_rows"] = finite_number(spec["min_rows"], "Số dòng tối thiểu")
        if spec["min_rows"] < 0:
            raise ValueError("Số dòng tối thiểu không được âm")
    if dq_code == "DQ-05" and str(spec.get("rule_type") or "range").lower() == "range":
        lo, hi = spec.get("min_val"), spec.get("max_val")
        if lo not in (None, ""):
            spec["min_val"] = lo = finite_number(lo, "Giá trị nhỏ nhất")
        if hi not in (None, ""):
            spec["max_val"] = hi = finite_number(hi, "Giá trị lớn nhất")
        if isinstance(lo, float) and isinstance(hi, float) and lo > hi:
            raise ValueError("Giá trị nhỏ nhất phải nhỏ hơn hoặc bằng giá trị lớn nhất")


def _same_day_type_history(points: list[dict[str, Any]], observed_for: str) -> tuple[list[dict[str, Any]], str, list[float]]:
    """DEC-61: so kỳ ngày với ngày cùng loại để cuối tuần không bị báo động giả.

    Trả (điểm dùng làm lịch sử, seasonality cho engine, giá trị các ngày cùng loại):
    - đủ 5 điểm cùng thứ (min_points của dq_ew): giao engine so theo thứ;
    - đủ 10 điểm cùng loại ngày (ngày làm việc / cuối tuần): chỉ so trong nhóm đó;
    - chưa đủ: vẫn so với toàn bộ lịch sử để không bỏ sót, kèm giá trị cùng loại để lọc báo động giả.
    """
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", observed_for or ""):
        return points, "none", []
    wd = lambda d: datetime.strptime(d[:10], "%Y-%m-%d").weekday()
    target = wd(observed_for)
    if sum(1 for p in points if wd(p["observed_for"]) == target) >= 5:
        return points, "dow", []
    same = [p for p in points if (wd(p["observed_for"]) >= 5) == (target >= 5)]
    if len(same) >= 10:
        return same, "none", []
    return points, "none", [float(p["value"]) for p in same]


def validate_structured_rule_spec(dq_code: str, rule_spec: dict[str, Any] | None) -> dict[str, Any]:
    """Xác thực rule_spec có cấu trúc cho từng nhóm DQ — CHẶN tuyệt đối SQL tự do từ UI!"""
    spec = dict(rule_spec or {})
    for bad_k in FORBIDDEN_RAW_SQL_KEYS:
        if bad_k in spec and spec[bad_k]:
            raise ValueError(f"Không cho phép truyền SQL tùy ý qua khóa '{bad_k}' — phải dùng biểu mẫu quy tắc có cấu trúc!")
    # Chặn các chuỗi có dấu ; hoặc từ khóa DDL/DML trong các trường tên bảng/cột
    for k, v in spec.items():
        if k.endswith("_col") or k.endswith("_table") or k in ("column", "table", "dim_table", "target_table", "summary_table", "source_table"):
            if v and not IDENT_RE.match(str(v).strip()):
                raise ValueError(f"Tên định danh '{k}={v}' không hợp lệ theo R-05")
    _validate_threshold_pairs(dq_code, spec)
    if dq_code == "DQ-05":
        rtype = str(spec.get("rule_type") or "range").lower()
        if rtype not in ("range", "enum", "format", "regex", "business_rule", "conditional_required"):
            raise ValueError(f"DQ-05 rule_type không hợp lệ: '{rtype}'")
        if rtype == "enum" and (not isinstance(spec.get("allowed_values"), list) or not spec["allowed_values"]):
            raise ValueError("DQ-05 enum yêu cầu danh mục allowed_values")
        if rtype == "format" and spec.get("format_name") not in BUILTIN_FORMAT_REGEX:
            raise ValueError("DQ-05 format yêu cầu tên định dạng hợp lệ")
        if rtype == "regex":
            pat = str(spec.get("pattern") or "")
            if not pat or len(pat) > 200:
                raise ValueError("DQ-05 regex phải có pattern độ dài 1..200 ký tự")
            re.compile(pat)  # xác thực cú pháp regex
        if rtype == "business_rule":
            op = str(spec.get("op") or ">=")
            if op not in SAFE_SQL_OPS:
                raise ValueError(f"DQ-05 business_rule op không hợp lệ: '{op}'")
    elif dq_code == "DQ-06":
        ctype = str(spec.get("consistency_type") or "column_compare").lower()
        if ctype not in ("column_compare", "cross_table_compare", "date_order", "detail_vs_summary_sum"):
            raise ValueError(f"DQ-06 consistency_type không hợp lệ: '{ctype}'")
        if ctype == "column_compare":
            op = str(spec.get("op") or "<=")
            if op not in SAFE_SQL_OPS:
                raise ValueError(f"DQ-06 op không hợp lệ: '{op}'")
    elif dq_code == "DQ-07":
        if spec.get("max_children_per_parent") not in (None, ""):
            if finite_number(spec["max_children_per_parent"], "Số dòng tối đa cho mỗi mã") < 1:
                raise ValueError("Số dòng tối đa cho mỗi mã phải từ 1 trở lên.")
        rtype = str(spec.get("ref_type") or "foreign_key").lower()
        if rtype not in ("foreign_key", "orphan_record", "missing_dimension", "late_arriving_dimension"):
            raise ValueError(f"DQ-07 ref_type không hợp lệ: '{rtype}'")
    elif dq_code == "DQ-08":
        mode = str(spec.get("drift_mode") or "categorical").lower()
        if mode not in ("categorical", "numeric_bins"):
            raise ValueError(f"DQ-08 drift_mode không hợp lệ: '{mode}'")
        if mode == "numeric_bins":
            edges = spec.get("bin_edges")
            if not isinstance(edges, list) or not edges or any(not isinstance(x, (int, float)) or not math.isfinite(x) for x in edges) or any(a >= b for a,b in zip(edges,edges[1:])):
                raise ValueError("DQ-08 numeric_bins yêu cầu bin_edges hữu hạn, tăng nghiêm ngặt")
    return spec


def _parse_ts(val: str | None) -> datetime | None:
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(str(val).strip())
        return dt.replace(tzinfo=TZ_VN) if dt.tzinfo is None else dt.astimezone(TZ_VN)
    except Exception:
        return None


def _is_driver_available(dialect: str) -> tuple[bool, list[str]]:
    d = normalize_dialect(dialect)
    if d == "sqlite":
        return True, ["sqlite3"]
    ad = db_adapters.get_adapter(d)
    mods = list(getattr(ad, "driver_modules", ()) or ())
    for m in mods:
        try:
            if importlib.util.find_spec(m) is not None:
                return True, mods
        except (ModuleNotFoundError, ValueError):
            continue
    return False, mods


def get_dialect_support_matrix() -> dict[str, dict[str, Any]]:
    """Trả trạng thái hỗ trợ trung thực của 7 dialect (KHÔNG gọi UNVERIFIED là PASS)."""
    out: dict[str, dict[str, Any]] = {}
    for d in SEVEN_DIALECTS:
        installed, mods = _is_driver_available(d)
        if d == "sqlite":
            status = "VERIFIED_LOCAL"
        elif d == "duckdb":
            status = "VERIFIED_LOCAL" if installed else "UNVERIFIED"
        else:
            status = "CONNECTED" if installed else "UNVERIFIED"
        out[d] = {
            "dialect": d,
            "label": db_adapters.get_adapter(d).label,
            "driver_installed": installed,
            "required_drivers": mods,
            "status": status,
            "verification_status": status,
            "pushdown_supported": True,
            "readonly_enforced": True,
        }
    return out


def estimate_query_cost(
    *,
    db_type: str,
    dq_code: str,
    rule_spec: dict[str, Any] | None = None,
    estimated_partition_rows: int | None = None,
) -> dict[str, Any]:
    """Ước tính chi phí truy vấn push-down cho Monitor Wizard (Agent 7) — không bịa số nếu chưa biết cỡ bảng."""
    d = normalize_dialect(db_type)
    cost_tier = "LOW"
    pattern = "SINGLE_PARTITION_AGGREGATE"
    notes = "Truy vấn tổng hợp 1 lượt trên đúng phân vùng (partition pruning), không tải dòng thô."
    if dq_code in ("DQ-06", "DQ-07", "DQ-11"):
        cost_tier = "MEDIUM"
        pattern = "AGGREGATE_JOIN_OR_DUAL_SCAN"
        notes = "Có phép JOIN khóa ngoại hoặc đối chiếu 2 bảng tổng hợp theo phân vùng."
    elif dq_code in ("DQ-08", "DQ-14"):
        cost_tier = "MEDIUM"
        pattern = "GROUP_BY_HISTOGRAM"
        notes = "Thực hiện GROUP BY tạo histogram/segment tại nguồn (chỉ trả về các nhóm tổng hợp)."
    elif dq_code == "DQ-09":
        cost_tier = "LOW"
        pattern = "METADATA_ONLY"
        notes = "Chỉ đọc bảng metadata (PRAGMA / information_schema), gần như không tốn I/O dữ liệu."
    elif dq_code == "DQ-15":
        cost_tier = "MEDIUM"
        pattern = "MULTI_DAY_AGGREGATE_GROUP_BY"
        notes = "Tổng hợp theo ngày nghiệp vụ (GROUP BY business_date) để tính tương quan đa chỉ số."
    elif dq_code == "DQ-12":
        cost_tier = "LOW"
        pattern = "LINEAGE_GRAPH_AND_INCIDENT_SCAN"
        notes = "Truy vết đồ thị lineage OpenMetadata + sự cố đang mở, không quét lại bảng nguồn lớn."

    return {
        "dialect": d,
        "dq_code": dq_code,
        "cost_tier": cost_tier,
        "execution_pattern": pattern,
        "full_table_download": False,
        "estimated_partition_rows": estimated_partition_rows,
        "note": notes,
    }


def _register_sqlite_regexp(con: sqlite3.Connection) -> None:
    def _regexp(pattern: str, value: Any) -> int:
        if value is None:
            return 0
        try:
            return 1 if re.search(str(pattern), str(value)) else 0
        except re.error:
            return 0

    con.create_function("REGEXP", 2, _regexp)


def _table_schema_snapshot(con: Any, dialect: str, adapter: Any, table: str, schema: str = "") -> dict[str, dict[str, Any]]:
    """Lấy schema snapshot chỉ từ metadata (PRAGMA / information_schema / ALL_TAB_COLUMNS)."""
    if dialect == "sqlite":
        qt = qid_checked(table, adapter, "table")
        rows = con.execute(f"PRAGMA table_info({qt})").fetchall()
        snap: dict[str, dict[str, Any]] = {}
        for r in rows:
            # r: cid, name, type, notnull, dflt_value, pk
            cname = str(r[1])
            ctype = str(r[2] or "TEXT").upper()
            notnull = bool(r[3])
            dflt = r[4]
            type_str = f"{ctype}{' NOT NULL' if notnull else ''}{f' DEFAULT {dflt}' if dflt is not None else ''}"
            snap[cname] = {
                "type": type_str,
                "base_type": ctype,
                "nullable": not notnull,
                "required": notnull and dflt is None,
                "pk": bool(r[5]),
            }
        return snap
    if dialect == "duckdb":
        rows = _exec_fetch(
            con,
            "SELECT column_name, data_type, is_nullable, column_default FROM information_schema.columns WHERE table_name = ? ORDER BY ordinal_position",
            (table,),
        )
    elif dialect == "oracle":
        rows = _exec_fetch(
            con,
            "SELECT column_name, data_type, nullable, data_default FROM all_tab_columns WHERE owner = UPPER(:1) AND table_name = UPPER(:2) ORDER BY column_id",
            (schema or "PUBLIC", table),
        )
    else:
        p = _positional_token(dialect, adapter)
        rows = _exec_fetch(
            con,
            f"SELECT column_name, data_type, is_nullable, column_default FROM information_schema.columns WHERE table_schema = {p} AND table_name = {p} ORDER BY ordinal_position",
            (schema or "public", table),
        )
    snap = {}
    for r in rows:
        cname = str(r[0])
        ctype = str(r[1] or "TEXT").upper()
        nullable = str(r[2] or "YES").upper() in ("YES", "Y", "TRUE", "1")
        dflt = r[3]
        type_str = f"{ctype}{' NOT NULL' if not nullable else ''}{f' DEFAULT {dflt}' if dflt is not None else ''}"
        snap[cname] = {"type": type_str, "base_type": ctype, "nullable": nullable, "required": (not nullable) and dflt is None}
    return snap


def _positional_token(dialect: str, adapter: Any) -> str:
    """Ký hiệu tham số theo vị trí; token của ClickHouse trong dq_ew là tham số có tên nên không dùng được với tuple."""
    return {"sqlite": "?", "duckdb": "?", "clickhouse": "%s"}.get(dialect) or adapter.param_token


def _exec_fetch(con: Any, sql: str, params: tuple[Any, ...] = (), *, row_limit: int | None = None) -> list[Any]:
    """Thực thi truy vấn tương thích sqlite3/duckdb và DB-API 2.0 thuần (psycopg3/psycopg2/pymysql/oracledb/pyodbc), đóng cursor chắc chắn."""
    if not isinstance(con, sqlite3.Connection) and hasattr(con, "cursor"):
        cur = con.cursor()
        try:
            cur.execute(sql, params)
            return list(cur.fetchmany(row_limit) if row_limit is not None else cur.fetchall())
        finally:
            if hasattr(cur, "close"):
                cur.close()
    if not hasattr(con, "execute") and hasattr(con, "query"):  # clickhouse_connect Client không có cursor/execute
        rows = list(getattr(con.query(sql, parameters=list(params) or None), "result_rows", None) or [])
        return rows[:row_limit] if row_limit is not None else rows
    cur = con.execute(sql, params)
    try:
        return list(cur.fetchmany(row_limit) if row_limit is not None else cur.fetchall())
    finally:
        if hasattr(cur, "close"):
            cur.close()


def _query_one(con: Any, sql: str, params: tuple[Any, ...], row_limit: int = 1000) -> Any:
    rows = _exec_fetch(con, sql, params, row_limit=row_limit)
    return rows[0] if rows else None


def _query_many(con: Any, sql: str, params: tuple[Any, ...], row_limit: int = 10000) -> list[Any]:
    return _exec_fetch(con, sql, params, row_limit=row_limit)


def _row_val(row: Any, idx: int, key: str | None = None) -> Any:
    if row is None:
        return None
    if key is not None and isinstance(row, sqlite3.Row):
        return row[key]
    if key is not None and isinstance(row, dict):
        return row.get(key)
    return row[idx]


def _pearson_corr(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3 or len(xs) != len(ys):
        return None
    mx = st.fmean(xs)
    my = st.fmean(ys)
    dx = [x - mx for x in xs]
    dy = [y - my for y in ys]
    vx = sum(a * a for a in dx)
    vy = sum(b * b for b in dy)
    if vx <= 1e-12 or vy <= 1e-12:
        return None
    return sum(a * b for a, b in zip(dx, dy)) / math.sqrt(vx * vy)


def build_pushdown_sql_preview(
    *,
    db_type: str,
    dq_code: str,
    table: str,
    column: str = "",
    observed_for: str = "2026-12-21",
    partition_col: str = "observed_for",
    schema: str = "",
    rule_spec: dict[str, Any] | None = None,
    metric: str = "",
) -> tuple[str, tuple[Any, ...]]:
    """Sinh truy vấn SQL push-down có parameter binding cho mọi dialect & mọi DQ-01..DQ-16 (phục vụ cả dry-run lẫn thực thi)."""
    d = normalize_dialect(db_type)
    adapter = db_adapters.get_adapter(d)
    p = _positional_token(d, adapter)
    spec = validate_structured_rule_spec(dq_code, rule_spec)
    qt = adapter.qualified_table(schema if d != "sqlite" else "", table) if (schema and d != "sqlite") else qid_checked(table, adapter, "table")
    qp = qid_checked(partition_col, adapter, "partition_col")
    wm_col = qid_checked(str(spec.get("watermark_col") or "updated_at"), adapter, "watermark_col")

    def second_table(key: str, default: str) -> str:
        # cùng schema với bảng chính, đúng schema đã kiểm quyền (DEC-69); không để search_path chọn hộ
        name = str(spec.get(key) or default)
        quoted = qid_checked(name, adapter, key)
        return adapter.qualified_table(schema, name) if (schema and d != "sqlite") else quoted

    if dq_code == "DQ-01":
        return f"SELECT COUNT(*) AS n, MAX({wm_col}) AS wm FROM {qt} WHERE {qp} = {p}", (observed_for,)
    if dq_code == "DQ-02":
        return f"SELECT COUNT(*) AS n, MAX({wm_col}) AS wm FROM {qt} WHERE {qp} = {p}", (observed_for,)
    if dq_code == "DQ-03":
        qc = qid_checked(column or str(spec.get("column") or ""), adapter, "column")
        return f"SELECT COUNT(*) AS n, SUM(CASE WHEN {adapter.blank_expr(qc)} THEN 1 ELSE 0 END) AS bad, MAX({wm_col}) AS wm FROM {qt} WHERE {qp} = {p}", (observed_for,)
    if dq_code == "DQ-04":
        qc = qid_checked(column or str(spec.get("column") or ""), adapter, "column")
        if metric == "cross_partition_dup_count":  # DEC-81: khóa đã có ở kỳ trước cũng là trùng
            # ponytail: quét mọi kỳ trước, thêm giới hạn số kỳ khi bảng lớn làm truy vấn quá thời gian
            return (f"SELECT COUNT(*) AS n, COUNT(DISTINCT CASE WHEN {qc} NOT IN (SELECT {qc} FROM {qt} WHERE {qp} < {p} AND {qc} IS NOT NULL) THEN {qc} END) AS uniq_n, "
                    f"MAX({wm_col}) AS wm FROM {qt} WHERE {qp} = {p}", (observed_for, observed_for))
        return f"SELECT COUNT(*) AS n, COUNT(DISTINCT {qc}) AS uniq_n, MAX({wm_col}) AS wm FROM {qt} WHERE {qp} = {p}", (observed_for,)

    if dq_code == "DQ-05":
        rtype = str(spec.get("rule_type") or "range").lower()
        qc = "" if rtype in ("business_rule", "conditional_required") else qid_checked(column or str(spec.get("column") or ""), adapter, "column")
        params: list[Any] = []
        if rtype == "range":
            conds = []
            if spec.get("min_val") is not None:
                conds.append(f"{qc} < {p}")
                params.append(float(spec["min_val"]))
            if spec.get("max_val") is not None:
                conds.append(f"{qc} > {p}")
                params.append(float(spec["max_val"]))
            fail_cond = f"({qc} IS NULL OR " + (" OR ".join(conds) if conds else "1=0") + ")"
        elif rtype == "enum":
            vals = list(spec["allowed_values"])
            ph = ",".join([p] * len(vals))
            fail_cond = f"({qc} IS NULL OR {qc} NOT IN ({ph}))"
            params.extend(vals)
        elif rtype in ("format", "regex"):
            pat = BUILTIN_FORMAT_REGEX.get(str(spec.get("format_name") or "iso_date"), str(spec.get("pattern") or "^.+$")) if rtype == "format" else str(spec.get("pattern") or "^.+$")
            if d in ("sqlite", "mysql_singlestore"):
                fail_cond = f"({qc} IS NULL OR NOT ({qc} REGEXP {p}))"
                params.append(pat)
            elif d == "duckdb":
                fail_cond = f"({qc} IS NULL OR NOT regexp_matches(CAST({qc} AS VARCHAR), {p}))"
                params.append(pat)
            elif d == "postgresql":
                fail_cond = f"({qc} IS NULL OR NOT (CAST({qc} AS TEXT) ~ {p}))"
                params.append(pat)
            elif d == "clickhouse":
                fail_cond = f"({qc} IS NULL OR match(toString({qc}), {p}) = 0)"
                params.append(pat)
            else:
                fail_cond = adapter.blank_expr(qc)
        elif rtype == "business_rule":
            lc = qid_checked(str(spec.get("left_col") or column or "amount"), adapter, "left_col")
            op = str(spec.get("op") or ">=")
            if spec.get("right_col"):
                rc = qid_checked(str(spec["right_col"]), adapter, "right_col")
                fail_cond = f"({lc} IS NULL OR {rc} IS NULL OR NOT ({lc} {op} {rc}))"
            else:
                fail_cond = f"({lc} IS NULL OR NOT ({lc} {op} {p}))"
                params.append(spec.get("right_value", 0))
        else:  # conditional_required
            wc = qid_checked(str(spec.get("when_col") or "status"), adapter, "when_col")
            req_c = qid_checked(str(spec.get("require_col") or column or "approved_by"), adapter, "require_col")
            fail_cond = f"({wc} = {p} AND {adapter.blank_expr(req_c)})"
            params.append(spec.get("when_value", "APPROVED"))
        params.append(observed_for)
        return f"SELECT COUNT(*) AS n, SUM(CASE WHEN {fail_cond} THEN 1 ELSE 0 END) AS bad, MAX({wm_col}) AS wm FROM {qt} WHERE {qp} = {p}", tuple(params)

    if dq_code == "DQ-06":
        ctype = str(spec.get("consistency_type") or "column_compare").lower()
        if ctype == "date_order":
            sc = qid_checked(str(spec.get("start_date_col") or "start_date"), adapter, "start_date_col")
            ec = qid_checked(str(spec.get("end_date_col") or "end_date"), adapter, "end_date_col")
            return f"SELECT COUNT(*) AS n, SUM(CASE WHEN {sc} IS NOT NULL AND {ec} IS NOT NULL AND {sc} > {ec} THEN 1 ELSE 0 END) AS bad, MAX({wm_col}) AS wm FROM {qt} WHERE {qp} = {p}", (observed_for,)
        if ctype == "cross_table_compare":
            tt = second_table("target_table", "tbl_target")
            jk = qid_checked(str(spec.get("join_key") or "tx_id"), adapter, "join_key")
            lc = qid_checked(str(spec.get("left_col") or "amount"), adapter, "left_col")
            rc = qid_checked(str(spec.get("right_col") or "amount"), adapter, "right_col")
            tol = float(spec.get("tolerance", 0.01))
            return (
                f"SELECT COUNT(*) AS n, "
                f"SUM(CASE WHEN t.{jk} IS NULL OR ABS(COALESCE(s.{lc},0) - COALESCE(t.{rc},0)) > {p} THEN 1 ELSE 0 END) AS bad, "
                f"MAX(s.{wm_col}) AS wm "
                f"FROM {qt} s LEFT JOIN {tt} t ON s.{jk} = t.{jk} AND s.{qp} = t.{qp} WHERE s.{qp} = {p}",
                (tol, observed_for),
            )
        if ctype == "detail_vs_summary_sum":
            dc = qid_checked(str(spec.get("detail_amount_col") or "amount"), adapter, "detail_amount_col")
            stbl = second_table("summary_table", "tbl_summary")
            scol = qid_checked(str(spec.get("summary_amount_col") or "total_amount"), adapter, "summary_amount_col")
            return (
                f"SELECT (SELECT COUNT(*) FROM {qt} WHERE {qp} = {p}) AS n, "
                f"(SELECT COALESCE(SUM({dc}), 0.0) FROM {qt} WHERE {qp} = {p}) AS detail_sum, "
                f"(SELECT COALESCE(SUM({scol}), 0.0) FROM {stbl} WHERE {qp} = {p}) AS summary_sum, "
                f"(SELECT MAX({wm_col}) FROM {qt} WHERE {qp} = {p}) AS wm",
                (observed_for, observed_for, observed_for, observed_for),
            )
        # column_compare
        lc = qid_checked(str(spec.get("left_col") or "discount"), adapter, "left_col")
        rc = qid_checked(str(spec.get("right_col") or "price"), adapter, "right_col")
        op = str(spec.get("op") or "<=")
        return f"SELECT COUNT(*) AS n, SUM(CASE WHEN NOT ({lc} {op} {rc}) THEN 1 ELSE 0 END) AS bad, MAX({wm_col}) AS wm FROM {qt} WHERE {qp} = {p}", (observed_for,)

    if dq_code == "DQ-07":
        fk = qid_checked(str(spec.get("fk_col") or column or "customer_id"), adapter, "fk_col")
        dtbl = second_table("dim_table", "dim_customer")
        dpk = qid_checked(str(spec.get("dim_pk_col") or "customer_id"), adapter, "dim_pk_col")
        if spec.get("max_children_per_parent"):  # DEC-81: mỗi mã cha chỉ được có tối đa bấy nhiêu dòng trong kỳ
            return (
                f"SELECT COUNT(*) AS n, SUM(CASE WHEN f.{fk} IS NOT NULL AND (d.{dpk} IS NULL OR c.cnt > {p}) THEN 1 ELSE 0 END) AS bad, MAX(f.{wm_col}) AS wm "
                f"FROM {qt} f LEFT JOIN (SELECT DISTINCT {dpk} FROM {dtbl}) d ON f.{fk} = d.{dpk} "
                f"LEFT JOIN (SELECT {fk}, COUNT(*) AS cnt FROM {qt} WHERE {qp} = {p} GROUP BY {fk}) c ON f.{fk} = c.{fk} WHERE f.{qp} = {p}",
                (float(spec["max_children_per_parent"]), observed_for, observed_for),
            )
        return (
            f"SELECT COUNT(*) AS n, "
            f"SUM(CASE WHEN f.{fk} IS NOT NULL AND d.{dpk} IS NULL THEN 1 ELSE 0 END) AS bad, "
            f"MAX(f.{wm_col}) AS wm "
            f"FROM {qt} f LEFT JOIN {dtbl} d ON f.{fk} = d.{dpk} WHERE f.{qp} = {p}",
            (observed_for,),
        )

    if dq_code == "DQ-08":
        qc = qid_checked(column or str(spec.get("column") or "channel"), adapter, "column")
        mode = str(spec.get("drift_mode") or "categorical").lower()
        if mode == "numeric_bins":
            edges = [float(x) for x in spec["bin_edges"]]
            cases = []
            params_b: list[Any] = []
            for idx, e in enumerate(edges):
                cases.append(f"WHEN {qc} < {p} THEN 'bin_{idx}'")
                params_b.append(e)
            bin_expr = f"CASE {' '.join(cases)} ELSE 'bin_{len(edges)}' END"
            params_b.append(observed_for)
            return f"SELECT {bin_expr} AS bucket, COUNT(*) AS cnt, MAX({wm_col}) AS wm FROM {qt} WHERE {qp} = {p} AND {qc} IS NOT NULL GROUP BY bucket", tuple(params_b)
        return f"SELECT COALESCE({adapter.as_text(qc) if adapter.text_type else f'CAST({qc} AS TEXT)'}, '__NULL__') AS bucket, COUNT(*) AS cnt, MAX({wm_col}) AS wm FROM {qt} WHERE {qp} = {p} GROUP BY bucket", (observed_for,)

    if dq_code == "DQ-09":
        return adapter.build_schema_sql(schema or "public", table), ()

    if dq_code == "DQ-10":
        return f"SELECT collected_at, loaded_rows, rate_per_second, expected_total, batch_started_at, completed, job_status, watermark_ts FROM {qt} WHERE {qp} = {p} ORDER BY collected_at DESC", (observed_for,)

    if dq_code == "DQ-11":
        tt = second_table("target_table", "tbl_recon_target")
        sc = qid_checked(str(spec.get("source_amount_col") or column or "amount"), adapter, "source_amount_col")
        tc = qid_checked(str(spec.get("target_amount_col") or column or "amount"), adapter, "target_amount_col")
        return (
            f"SELECT (SELECT COUNT(*) FROM {qt} WHERE {qp} = {p}) AS n, "
            f"(SELECT COALESCE(SUM({sc}), 0.0) FROM {qt} WHERE {qp} = {p}) AS src_sum, "
            f"(SELECT COALESCE(SUM({tc}), 0.0) FROM {tt} WHERE {qp} = {p}) AS tgt_sum, "
            f"(SELECT MAX({wm_col}) FROM {qt} WHERE {qp} = {p}) AS wm",
            (observed_for, observed_for, observed_for, observed_for),
        )

    if dq_code == "DQ-13":
        ev_c = qid_checked(str(spec.get("event_time_col") or "event_time"), adapter, "event_time_col")
        ing_c = qid_checked(str(spec.get("ingestion_time_col") or "ingestion_time"), adapter, "ingestion_time_col")
        sla_m = float(spec.get("sla_delay_minutes", 60.0))
        if d == "sqlite":
            diff_min = f"((julianday({ing_c}) - julianday({ev_c})) * 1440.0)"
        elif d in ("postgresql", "duckdb"):
            diff_min = f"(EXTRACT(EPOCH FROM (CAST({ing_c} AS TIMESTAMP) - CAST({ev_c} AS TIMESTAMP))) / 60.0)"
        else:
            diff_min = f"TIMESTAMPDIFF(MINUTE, {ev_c}, {ing_c})"
        return (
            f"SELECT COUNT(*) AS n, "
            f"SUM(CASE WHEN {diff_min} > {p} THEN 1 ELSE 0 END) AS late_cnt, "
            f"SUM(CASE WHEN {diff_min} < -5.0 THEN 1 ELSE 0 END) AS future_cnt, "
            f"MAX({ing_c}) AS wm FROM {qt} WHERE {qp} = {p}",
            (sla_m, observed_for),
        )

    if dq_code == "DQ-14":
        seg_c = qid_checked(str(spec.get("segment_col") or column or "ma_tinh"), adapter, "segment_col")
        if metric == "segment_null_rate" and spec.get("null_check_col"):
            nc = qid_checked(str(spec["null_check_col"]), adapter, "null_check_col")
            return f"SELECT {seg_c} AS seg, COUNT(*) AS cnt, MAX({wm_col}) AS wm, SUM(CASE WHEN {adapter.blank_expr(nc)} THEN 1 ELSE 0 END) AS bad FROM {qt} WHERE {qp} = {p} GROUP BY {seg_c}", (observed_for,)
        return f"SELECT {seg_c} AS seg, COUNT(*) AS cnt, MAX({wm_col}) AS wm FROM {qt} WHERE {qp} = {p} GROUP BY {seg_c}", (observed_for,)

    if dq_code == "DQ-15":
        amt_c = qid_checked(str(spec.get("amount_col") or "amount"), adapter, "amount_col")
        null_c = qid_checked(str(spec.get("null_check_col") or "so_dinh_danh"), adapter, "null_check_col")
        st_c = qid_checked(str(spec.get("status_col") or "tx_status"), adapter, "status_col")
        fail_v = str(spec.get("fail_status_value") or "FAILED")
        return (
            f"SELECT {qp} AS bdate, COUNT(*) AS vol, "
            f"SUM(CASE WHEN {adapter.blank_expr(null_c)} THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS nr, "
            f"COALESCE(SUM({amt_c}), 0.0) AS rev, "
            f"SUM(CASE WHEN {st_c} = {p} THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS fr, "
            f"MAX({wm_col}) AS wm "
            f"FROM {qt} WHERE {qp} <= {p} GROUP BY {qp} ORDER BY {qp} DESC",
            (fail_v, observed_for),
        )

    # DQ-12 / DQ-16 fallback aggregate
    return f"SELECT COUNT(*) AS n, MAX({wm_col}) AS wm FROM {qt} WHERE {qp} = {p}", (observed_for,)


def collect_and_compute_dq_on_connection(
    con: Any,
    *,
    dialect: str,
    conn_id: str,
    dq_code: str,
    table: str,
    column: str = "",
    metric: str = "",
    observed_for: str = "2026-12-21",
    partition_col: str = "observed_for",
    schema: str = "",
    rule_spec: dict[str, Any] | None = None,
    row_limit: int = 10000,
    now_dt: datetime | None = None,
    lineage_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Thực thi truy vấn push-down CHỈ ĐỌC trên kết nối CSDL thật (`sqlite`, `duckdb`, hoặc DB-API 2.0) cho đủ 16 nhóm DQ."""
    d = normalize_dialect(dialect)
    adapter = db_adapters.get_adapter(d)
    spec = validate_structured_rule_spec(dq_code, rule_spec)
    cur_dt = now_dt or datetime.now(TZ_VN)
    measured_at = cur_dt.isoformat()
    src_label = f"{d}:{conn_id}"

    if d == "sqlite" and isinstance(con, sqlite3.Connection):
        _register_sqlite_regexp(con)

    sql, params = build_pushdown_sql_preview(
        db_type=d, dq_code=dq_code, table=table, column=column,
        observed_for=observed_for, partition_col=partition_col, schema=schema, rule_spec=spec, metric=metric,
    )

    # --- DQ-09: Schema Drift (metadata only, không cần dòng dữ liệu để kiểm tra schema!) ---
    if dq_code == "DQ-09":
        curr_schema = _table_schema_snapshot(con, d, adapter, table, schema=schema)
        if not curr_schema:
            return {
                "ok": True, "status": "INSUFFICIENT_DATA", "observed_value": None, "denominator": 0,
                "watermark": measured_at, "source": src_label, "dialect": d, "query_sql": sql,
                "measured_at": measured_at, "detail": f"Không tìm thấy metadata schema cho bảng '{table}'",
            }
        base_schema = spec.get("baseline_schema")
        if not base_schema:
            return {
                "ok": True, "status": "INSUFFICIENT_DATA", "observed_value": None, "denominator": len(curr_schema),
                "watermark": measured_at, "source": src_label, "dialect": d, "query_sql": sql,
                "measured_at": measured_at, "schema_snapshot": curr_schema,
                "detail": "Thiếu baseline_schema để so sánh schema drift (cold-start snapshot)",
            }
        def _norm_schema_map(raw_map: dict[str, Any]) -> dict[str, str]:
            out_m: dict[str, str] = {}
            for k_c, v_c in (raw_map or {}).items():
                if isinstance(v_c, dict):
                    out_m[str(k_c)] = str(v_c.get("type") or v_c.get("base_type") or "TEXT")
                else:
                    out_m[str(k_c)] = str(v_c)
            return out_m

        sc_status, diff = detect.classify_schema_diff(
            _norm_schema_map(base_schema),
            _norm_schema_map(curr_schema),
            metric="schema_snapshot",
            contract_mode=str(spec.get("contract_mode") or "backward_compatible"),
            allow_additive_nullable=bool(spec.get("allow_additive_nullable", True)),
            has_strict_contract=bool(spec.get("has_strict_contract", False)),
        )
        # Bổ sung phát hiện nullability change (nullable True -> False là breaking!)
        null_breaking = []
        for col_k, prev_c in base_schema.items():
            if col_k in curr_schema and isinstance(prev_c, dict) and isinstance(curr_schema[col_k], dict):
                if prev_c.get("nullable") is True and curr_schema[col_k].get("nullable") is False:
                    null_breaking.append(col_k)
        if null_breaking:
            diff["nullability_tightened"] = null_breaking
            diff["breaking"] = True
            sc_status = "FAIL"
        elif sc_status == "PASS" and diff.get("classification") == "non_breaking_additive_nullable" and bool(spec.get("warn_on_non_breaking", True)):
            sc_status = "WARN"
        n_changes = len(diff.get("added") or []) + len(diff.get("removed") or []) + len(diff.get("changed") or []) + len(null_breaking)
        # Lấy watermark từ bảng nếu có, mặc định measured_at
        wm_val = measured_at
        try:
            qt = adapter.qualified_table(schema, table) if (schema and d != "sqlite") else qid_checked(table, adapter, "table")
            wm_col = qid_checked(str(spec.get("watermark_col") or "updated_at"), adapter, "watermark_col")
            r_wm = _query_one(con, f"SELECT MAX({wm_col}) FROM {qt}", (), row_limit=1)
            if r_wm and r_wm[0]:
                wm_val = str(r_wm[0])
        except Exception:
            pass
        return {
            "ok": True,
            "status": sc_status,
            "observed_value": float(n_changes),
            "denominator": max(30, len(curr_schema) * 10),
            "schema_snapshot": curr_schema,
            "schema_diff": diff,
            "watermark": wm_val,
            "source": src_label,
            "dialect": d,
            "query_sql": sql,
            "measured_at": measured_at,
            "detail": f"Schema diff ({diff.get('classification')}): breaking={diff.get('breaking')}, changes={n_changes}",
        }

    # --- DQ-12: Lineage Impact & Cascade (dựa trên đồ thị lineage + sự cố đang mở + sức khỏe bảng gốc) ---
    if dq_code == "DQ-12":
        row = _query_one(con, sql, params, row_limit=1)
        n = int(_row_val(row, 0, "n") or 0)
        wm = str(_row_val(row, 1, "wm") or "")
        lctx = lineage_context or {}
        dn_count = int(lctx.get("downstream_count", 0))
        active_up = int(lctx.get("active_upstream_incidents", 0))
        impact_score = float(active_up * max(1, dn_count))
        if n == 0 and active_up == 0:
            return {
                "ok": True, "status": "INSUFFICIENT_DATA", "observed_value": None, "denominator": 0,
                "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
                "detail": "Không có dữ liệu phân vùng để đánh giá ảnh hưởng lineage",
            }
        return {
            "ok": True,
            "status": "OK",
            "observed_value": impact_score,
            "denominator": max(n, 30),
            "downstream_count": dn_count,
            "active_upstream_incidents": active_up,
            "watermark": wm or measured_at,
            "source": src_label,
            "dialect": d,
            "query_sql": sql,
            "measured_at": measured_at,
            "detail": f"Lineage impact score={impact_score} (upstream_incidents={active_up}, downstreams={dn_count})",
        }

    # --- DQ-16: Data Contract (versioned required_columns + data_types + allowed_values + unique key + SLA lag) ---
    if dq_code == "DQ-16":
        curr_schema = _table_schema_snapshot(con, d, adapter, table, schema=schema)
        row = _query_one(con, sql, params, row_limit=1)
        n = int(_row_val(row, 0, "n") or 0)
        wm = str(_row_val(row, 1, "wm") or "")
        if not curr_schema or n == 0:
            return {
                "ok": True, "status": "INSUFFICIENT_DATA", "observed_value": None, "denominator": n,
                "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
                "detail": "Thiếu dữ liệu/metadata để kiểm tra Data Contract",
            }
        violations: list[str] = []
        breaking = False
        contract_ver = str(spec.get("contract_version") or "1.0.0")
        req_cols = list(spec.get("required_columns") or [])
        col_types = dict(spec.get("column_types") or {})
        for rc in req_cols:
            if rc not in curr_schema:
                violations.append(f"missing_required_col:{rc}")
                breaking = True
            elif rc in col_types:
                exp_t = str(col_types[rc]).upper()
                act_t = str(curr_schema[rc].get("base_type") or "").upper()
                if exp_t not in act_t and act_t not in exp_t:
                    violations.append(f"type_mismatch:{rc}({act_t}!={exp_t})")
                    breaking = True

        # Kiểm tra allowed_values qua aggregate push-down
        p_tok = "?" if d in ("sqlite", "duckdb") else adapter.param_token
        qt = adapter.qualified_table(schema, table) if (schema and d != "sqlite") else qid_checked(table, adapter, "table")
        qp = qid_checked(partition_col, adapter, "partition_col")
        for col_name, allowed in (spec.get("allowed_values") or {}).items():
            if col_name in curr_schema and allowed:
                qc = qid_checked(col_name, adapter, "allowed_col")
                ph = ",".join([p_tok] * len(allowed))
                r_av = _query_one(
                    con,
                    f"SELECT SUM(CASE WHEN {qc} IS NOT NULL AND {qc} NOT IN ({ph}) THEN 1 ELSE 0 END) FROM {qt} WHERE {qp} = {p_tok}",
                    tuple(list(allowed) + [observed_for]),
                    row_limit=1,
                )
                bad_av = int(_row_val(r_av, 0) or 0)
                if bad_av > 0:
                    violations.append(f"disallowed_values:{col_name}={bad_av}")
                    breaking = True

        # Kiểm tra khóa duy nhất (key_constraints)
        uk = spec.get("unique_key_col")
        if uk and uk in curr_schema:
            quk = qid_checked(str(uk), adapter, "unique_key_col")
            r_uk = _query_one(con, f"SELECT COUNT(*) - COUNT(DISTINCT {quk}) FROM {qt} WHERE {qp} = {p_tok}", (observed_for,), row_limit=1)
            dup_k = int(_row_val(r_uk, 0) or 0)
            if dup_k > 0:
                violations.append(f"key_constraint_dup:{uk}={dup_k}")
                breaking = True

        # Kiểm tra SLA lag (cảnh báo WARN nếu trễ nhẹ, FAIL nếu quá 2x SLA)
        sla_max = spec.get("sla_max_lag_minutes")
        sla_warn = False
        if sla_max is not None and wm:
            wm_dt = _parse_ts(wm)
            if wm_dt is not None:
                lag_m = (cur_dt - wm_dt).total_seconds() / 60.0
                if lag_m > float(sla_max) * 2.0:
                    violations.append(f"contract_sla_breach:{lag_m:.1f}m>{sla_max}m")
                    breaking = True
                elif lag_m > float(sla_max):
                    violations.append(f"contract_sla_warn:{lag_m:.1f}m>{sla_max}m")
                    sla_warn = True

        st_c = "FAIL" if breaking else ("WARN" if sla_warn else "PASS")
        return {
            "ok": True,
            "status": st_c,
            "observed_value": float(len(violations)),
            "denominator": n,
            "contract_version": contract_ver,
            "contract_breaking": breaking,
            "contract_violations": violations,
            "watermark": wm or measured_at,
            "source": src_label,
            "dialect": d,
            "query_sql": sql,
            "measured_at": measured_at,
            "detail": f"Data Contract v{contract_ver}: {st_c} (violations={violations})",
        }

    # --- DQ-01: Freshness Lag ---
    if dq_code == "DQ-01":
        row = _query_one(con, sql, params, row_limit=1)
        n = int(_row_val(row, 0, "n") or 0)
        wm = str(_row_val(row, 1, "wm") or "")
        if n == 0 or not wm:
            return {
                "ok": True, "status": "INSUFFICIENT_DATA", "observed_value": None, "denominator": n,
                "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
                "detail": "Không có bản ghi hoặc thiếu watermark cho phân vùng",
            }
        wm_dt = _parse_ts(wm)
        lag_min = round(max(0.0, (cur_dt - wm_dt).total_seconds() / 60.0), 2) if wm_dt else 0.0
        return {
            "ok": True, "status": "OK", "observed_value": lag_min, "denominator": n,
            "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
            "detail": f"Freshness lag={lag_min} phút (watermark={wm}, n={n})",
        }

    # --- DQ-02: Volume (row_count) ---
    if dq_code == "DQ-02":
        row = _query_one(con, sql, params, row_limit=1)
        n = int(_row_val(row, 0, "n") or 0)
        wm = str(_row_val(row, 1, "wm") or "")
        # SP24-F07: đã nhập số dòng tối thiểu thì 0 dòng là dưới ngưỡng; không nhập thì vẫn là thiếu dữ liệu (Q-74)
        has_value = n > 0 or bool(spec.get("min_rows"))
        return {
            "ok": True, "status": "OK" if has_value else "INSUFFICIENT_DATA", "observed_value": float(n) if has_value else None,
            "denominator": n, "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
            "detail": f"Volume row_count={n} (watermark={wm})",
        }

    # --- DQ-03: Completeness (null_rate) ---
    if dq_code == "DQ-03":
        row = _query_one(con, sql, params, row_limit=1)
        n = int(_row_val(row, 0, "n") or 0)
        bad = int(_row_val(row, 1, "bad") or 0)
        wm = str(_row_val(row, 2, "wm") or "")
        if str(metric or "").lower() == "missing_partitions":  # SP24-F08: kỳ có mặt hay không, không phải tỷ lệ trống
            return {
                "ok": True, "status": "PASS" if n > 0 else "FAIL", "observed_value": 0.0 if n > 0 else 1.0, "denominator": n,
                "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
                "detail": f"Phân vùng có {n} dòng" if n > 0 else "Thiếu phân vùng: 0 dòng",
            }
        val = round(bad / n, 6) if n > 0 else None
        return {
            "ok": True, "status": "OK" if n > 0 else "INSUFFICIENT_DATA", "observed_value": val, "denominator": n,
            "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
            "detail": f"Null rate={val} ({bad}/{n})",
        }

    # --- DQ-04: Uniqueness ---
    if dq_code == "DQ-04":
        row = _query_one(con, sql, params, row_limit=1)
        n = int(_row_val(row, 0, "n") or 0)
        uniq = int(_row_val(row, 1, "uniq_n") or 0)
        wm = str(_row_val(row, 2, "wm") or "")
        dups = max(0, n - uniq)
        # Ngưỡng của DQ-04 luôn là tỷ lệ (RATE_DQ_CODES), kể cả khi mẫu cảnh báo đặt tên chỉ số là duplicate_count: trả số đếm thì một dòng trùng đã thành 100%
        val = round(dups / n, 6) if n > 0 else None
        return {
            "ok": True, "status": "OK" if n > 0 else "INSUFFICIENT_DATA", "observed_value": val, "denominator": n,
            "duplicate_count": dups,
            "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
            "detail": f"Tỷ lệ dòng trùng khóa={val} ({dups}/{n})",
        }

    # --- DQ-05 (Validity), DQ-06 (Consistency), DQ-07 (Referential Integrity) ---
    if dq_code in ("DQ-05", "DQ-06", "DQ-07"):
        row = _query_one(con, sql, params, row_limit=1)
        if dq_code == "DQ-06" and str(spec.get("consistency_type") or "").lower() == "detail_vs_summary_sum":
            n = int(_row_val(row, 0, "n") or 0)
            d_sum = float(_row_val(row, 1, "detail_sum") or 0.0)
            s_sum = float(_row_val(row, 2, "summary_sum") or 0.0)
            wm = str(_row_val(row, 3, "wm") or "")
            rel_diff = round(abs(d_sum - s_sum) / max(abs(s_sum), 1.0), 6) if n > 0 else None
            return {
                "ok": True, "status": "OK" if n > 0 else "INSUFFICIENT_DATA", "observed_value": rel_diff,
                "denominator": n, "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql,
                "measured_at": measured_at, "detail": f"Detail vs Summary sum diff={rel_diff} (detail={d_sum}, summary={s_sum})",
            }
        n = int(_row_val(row, 0, "n") or 0)
        bad = int(_row_val(row, 1, "bad") or 0)
        wm = str(_row_val(row, 2, "wm") or "")
        rate = round(bad / n, 6) if n > 0 else None
        return {
            "ok": True, "status": "OK" if n > 0 else "INSUFFICIENT_DATA", "observed_value": rate, "denominator": n,
            "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
            "detail": f"{dq_code} violation_rate={rate} ({bad}/{n})",
        }

    # --- DQ-08: Distribution Drift (PSI từ histogram push-down) ---
    if dq_code == "DQ-08":
        rows = _query_many(con, sql, params, row_limit=row_limit)
        counts = {str(_row_val(r, 0, "bucket")): int(_row_val(r, 1, "cnt") or 0) for r in rows}
        total = sum(counts.values())
        wm = max((str(_row_val(r, 2, "wm") or "") for r in rows if _row_val(r, 2, "wm")), default="")
        base_dist = dict(spec.get("baseline_dist") or {})
        if total < int(spec.get("min_sample_size", 30)) or not base_dist:
            return {
                "ok": True, "status": "INSUFFICIENT_DATA", "observed_value": None, "denominator": total,
                "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
                "histogram": counts, "baseline_version": str(spec.get("baseline_version") or "v1"),
                "detail": f"Thiếu mẫu ({total}) hoặc thiếu baseline_dist để tính PSI",
            }
        cur_dist = {k: v / total for k, v in counts.items()}
        psi_val = round(float(detect.psi(base_dist, cur_dist)), 6)
        note = ""
        if metric == "cardinality_count":  # DEC-81: PSI bỏ qua nhóm chỉ có ở một phía, nên đo thêm tỷ trọng nhóm mới và nhóm biến mất
            new, gone = sorted(set(cur_dist) - set(base_dist)), sorted(set(base_dist) - set(cur_dist))
            psi_val = max(psi_val, round(sum(cur_dist[k] for k in new), 6), round(sum(base_dist[k] for k in gone), 6))
            note = f"; {len(new)} nhóm mới, {len(gone)} nhóm biến mất"
        return {
            "ok": True, "status": "OK", "observed_value": psi_val, "denominator": total,
            "histogram": counts, "baseline_version": str(spec.get("baseline_version") or "v1"),
            "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
            "detail": f"PSI={psi_val} (baseline={spec.get('baseline_version', 'v1')}, n={total}){note}",
        }

    # --- DQ-10: Pipeline / Batch ETA từ bảng checkpoint thật ---
    if dq_code == "DQ-10":
        rows = _query_many(con, sql, params, row_limit=500)
        if len(rows) < 2:
            return {
                "ok": True, "status": "INSUFFICIENT_DATA", "observed_value": None, "denominator": len(rows),
                "watermark": str(_row_val(rows[0], 7) or "") if rows else "",
                "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
                "detail": f"Thiếu checkpoint batch ({len(rows)} < 2)",
            }
        last = rows[0]
        wm = str(_row_val(last, 7, "watermark_ts") or _row_val(last, 0, "collected_at") or "")
        started_ts = _parse_ts(str(_row_val(last, 4, "batch_started_at") or ""))
        cur_ts = _parse_ts(str(_row_val(last, 0, "collected_at") or ""))
        loaded_raw, rate_raw, total_raw = (_row_val(last, i) for i in (1, 2, 3))
        loaded = float(loaded_raw) if loaded_raw is not None else None
        rate = float(rate_raw) if rate_raw is not None else None
        exp_total = float(total_raw) if total_raw is not None else None
        completed = str(_row_val(last, 5, "completed")).lower() in ("1", "true")
        job = str(_row_val(last, 6, "job_status") or "").upper()
        if metric == "job_status":  # DEC-81: job lỗi hoặc đứng yên là sự cố, không phải thiếu dữ liệu để tính ETA
            stuck = not completed and rate_raw is not None and rate == 0
            if stuck or job in ("FAILED", "ERROR", "KILLED", "CANCELLED", "ABORTED"):
                return {
                    "ok": True, "status": "FAIL", "observed_value": 1.0, "denominator": len(rows), "watermark": wm, "source": src_label, "dialect": d,
                    "query_sql": sql, "measured_at": measured_at, "detail": f"Job {job or 'không rõ trạng thái'}, đã nạp {loaded_raw}/{total_raw} dòng" + (", tốc độ nạp bằng 0" if stuck else ""),
                }
        reason = None
        if len(rows) > 1 and _row_val(rows[1], 0) == _row_val(last, 0):
            reason = "Checkpoint mới nhất không duy nhất"
        elif exp_total is None or not math.isfinite(exp_total) or exp_total <= 0:
            reason = "Thiếu expected_total hợp lệ"
        elif loaded is None or not math.isfinite(loaded) or loaded < 0:
            reason = "Thiếu loaded_rows hợp lệ"
        elif not started_ts or not cur_ts or cur_ts < started_ts:
            reason = "Thiếu thời gian batch hợp lệ"
        elif not completed and (rate is None or not math.isfinite(rate) or rate <= 0):
            reason = "Batch đình trệ hoặc thiếu tốc độ; chưa tính được ETA"
        if reason:
            return {
                "ok": True, "status": "INSUFFICIENT_DATA", "observed_value": None,
                "denominator": 0, "watermark": wm, "source": src_label, "dialect": d,
                "query_sql": sql, "measured_at": measured_at, "detail": reason,
            }
        elapsed_m = (cur_ts - started_ts).total_seconds() / 60.0
        rem_rows = max(0.0, exp_total - loaded)
        eta_finish_m = round(elapsed_m if completed else elapsed_m + rem_rows / rate / 60.0, 2)
        return {
            "ok": True, "status": "OK", "observed_value": eta_finish_m, "denominator": int(exp_total),
            "eta_finish_min": eta_finish_m, "loaded_rows": loaded, "rate_per_second": rate,
            "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
            "detail": f"Batch ETA={eta_finish_m}m (loaded={loaded:.0f}/{exp_total:.0f}, rate={rate}/s)",
        }

    # --- DQ-11: Reconciliation (source vs target sum) ---
    if dq_code == "DQ-11":
        row = _query_one(con, sql, params, row_limit=1)
        n = int(_row_val(row, 0, "n") or 0)
        src_sum = float(_row_val(row, 1, "src_sum") or 0.0)
        tgt_sum = float(_row_val(row, 2, "tgt_sum") or 0.0)
        wm = str(_row_val(row, 3, "wm") or "")
        rel_diff = round(abs(src_sum - tgt_sum) / max(abs(src_sum), 1.0), 6) if n > 0 else None
        return {
            "ok": True, "status": "OK" if n > 0 else "INSUFFICIENT_DATA", "observed_value": rel_diff,
            "denominator": n, "source_total": src_sum, "target_total": tgt_sum,
            "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
            "detail": f"Reconciliation diff={rel_diff} (src={src_sum}, tgt={tgt_sum})",
        }

    # --- DQ-13: Timeliness (late_arriving_rate & future_ts_count) ---
    if dq_code == "DQ-13":
        row = _query_one(con, sql, params, row_limit=1)
        n = int(_row_val(row, 0, "n") or 0)
        late_cnt = int(_row_val(row, 1, "late_cnt") or 0)
        fut_cnt = int(_row_val(row, 2, "future_cnt") or 0)
        wm = str(_row_val(row, 3, "wm") or "")
        late_rate = round((late_cnt + fut_cnt) / n, 6) if n > 0 else None
        return {
            "ok": True, "status": "OK" if n > 0 else "INSUFFICIENT_DATA", "observed_value": late_rate,
            "denominator": n, "late_count": late_cnt, "future_ts_count": fut_cnt,
            "is_backfill": bool(spec.get("is_backfill", False)),
            "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
            "detail": f"Timeliness late_rate={late_rate} (late={late_cnt}, future={fut_cnt}, n={n})",
        }

    # --- DQ-14: Segment Coverage ---
    if dq_code == "DQ-14":
        rows = _query_many(con, sql, params, row_limit=row_limit)
        seg_counts = {str(_row_val(r, 0, "seg")): int(_row_val(r, 1, "cnt") or 0) for r in rows}
        total = sum(seg_counts.values())
        wm = max((str(_row_val(r, 2, "wm") or "") for r in rows if _row_val(r, 2, "wm")), default="")
        if total < int(spec.get("min_sample_size", 30)):
            return {
                "ok": True, "status": "INSUFFICIENT_DATA", "observed_value": None, "denominator": total,
                "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
                "detail": f"Thiếu mẫu segment coverage ({total} < 30)",
            }
        if metric == "segment_null_rate" and spec.get("null_check_col"):  # DEC-81: segment có tỷ lệ trống cao nhất
            floor = int(spec.get("min_rows_per_segment", 10))
            rates = {str(_row_val(r, 0, "seg")): int(_row_val(r, 3, "bad") or 0) / int(_row_val(r, 1, "cnt")) for r in rows if int(_row_val(r, 1, "cnt") or 0) >= floor}
            worst = max(rates, key=rates.get, default=None)
            return {
                "ok": True, "status": "OK" if rates else "INSUFFICIENT_DATA", "observed_value": round(rates[worst], 6) if rates else None, "denominator": total,
                "segment_counts": seg_counts, "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
                "detail": f"Segment '{worst}' trống {rates[worst] * 100:.1f}% ở cột {spec['null_check_col']}" if rates else f"Không segment nào đủ {floor} dòng",
            }
        exp_segs = list(spec.get("expected_segments") or [])
        if not exp_segs:
            return {
                "ok": True, "status": "INSUFFICIENT_DATA", "observed_value": None,
                "denominator": total, "watermark": wm, "source": src_label, "dialect": d,
                "query_sql": sql, "measured_at": measured_at,
                "detail": "Chưa cấu hình danh mục expected_segments",
            }
        min_per_seg = int(spec.get("min_rows_per_segment", 10))
        missing = [s for s in exp_segs if seg_counts.get(s, 0) == 0]
        low = [s for s in exp_segs if 0 < seg_counts.get(s, 0) < min_per_seg]
        # Score: 1.0 cho mỗi phân đoạn mất hẳn, 0.4 cho mỗi phân đoạn suy giảm thấp
        score = round(len(missing) * 1.0 + len(low) * 0.4, 2)
        return {
            "ok": True, "status": "OK", "observed_value": score, "denominator": total,
            "segment_counts": seg_counts, "missing_segments": missing, "low_segments": low,
            "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
            "detail": f"Segment coverage score={score} (missing={missing}, low={low})",
        }

    # --- DQ-15: Cross-Metric Correlation (volume, null_rate, revenue, failure_rate theo business_date) ---
    if dq_code == "DQ-15":
        rows = list(reversed(_query_many(con, sql, params, row_limit=500)))
        min_days = int(spec.get("min_history_days", 5))
        if len(rows) < min_days or str(_row_val(rows[-1], 0)) != observed_for:
            wm_l = str(_row_val(rows[-1], 5, "wm") or "") if rows else ""
            return {
                "ok": True, "status": "INSUFFICIENT_DATA", "observed_value": None, "denominator": len(rows),
                "watermark": wm_l, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
                "detail": f"DQ-15: thiếu kỳ hiện tại hoặc lịch sử ({len(rows)}/{min_days})",
            }
        vols = [float(_row_val(r, 1, "vol") or 0.0) for r in rows]
        nrs = [float(_row_val(r, 2, "nr") or 0.0) for r in rows]
        revs = [float(_row_val(r, 3, "rev") or 0.0) for r in rows]
        frs = [float(_row_val(r, 4, "fr") or 0.0) for r in rows]
        wm = str(_row_val(rows[-1], 5, "wm") or "")
        # Kiểm tra sai lệch tỷ số revenue/volume ngày cuối so với lịch sử + lệch tương quan Pearson(vol, rev)
        hist_ratios = [rv / max(v, 1.0) for v, rv in zip(vols[:-1], revs[:-1])]
        cur_ratio = revs[-1] / max(vols[-1], 1.0)
        med_rat = st.median(hist_ratios)
        rel_ratio_dev = abs(cur_ratio - med_rat) / max(abs(med_rat), 1e-6)
        r_hist = _pearson_corr(vols[:-1], revs[:-1])
        r_all = _pearson_corr(vols, revs)
        corr_drift = abs(r_hist - r_all) if r_hist is not None and r_all is not None else 0.0
        fail_jump = max(0.0, frs[-1] - st.median(frs[:-1]))
        null_jump = max(0.0, nrs[-1] - st.median(nrs[:-1]))
        composite_drift = round(max(rel_ratio_dev, corr_drift, fail_jump * 5.0, null_jump * 5.0), 6)
        return {
            "ok": True, "status": "OK", "observed_value": composite_drift, "denominator": int(vols[-1]),
            "history_days": len(rows), "ratio_deviation": round(rel_ratio_dev, 4),
            "corr_hist": round(r_hist, 4) if r_hist is not None else None,
            "corr_all": round(r_all, 4) if r_all is not None else None,
            "watermark": wm, "source": src_label, "dialect": d, "query_sql": sql, "measured_at": measured_at,
            "detail": f"Cross-metric drift={composite_drift} (ratio_dev={rel_ratio_dev:.3f}, corr_drift={corr_drift:.3f}, days={len(rows)})",
        }

    raise ValueError(f"DQ code chưa hỗ trợ: {dq_code}")


def resolve_dq_code(monitor: dict[str, Any], explicit_dq_code: str = "") -> str:
    """Xác định mã DQ-01..DQ-16 từ monitor/config/metric để tương thích 100% cả monitor cũ (SP-07..SP-11) và mới (SP-12)."""
    cfg = monitor.get("config") or {}
    for cand in (explicit_dq_code, monitor.get("dq_code"), cfg.get("dq_code"), monitor.get("alert_code")):
        s = str(cand or "").strip().upper()
        if s in ALL_DQ_CODES:
            return s
    metric = str(cfg.get("metric") or monitor.get("metric") or "").strip().lower()
    if metric in ("freshness_lag", "freshness_lag_min", "freshness"):
        return "DQ-01"
    if metric in ("row_count", "rows_inserted", "segment_row_count", "volume"):
        return "DQ-02"
    if metric == "null_rate":
        return "DQ-03"
    if metric in ("duplicate_count", "dup_rate", "uniqueness"):
        return "DQ-04"
    if metric in ("validity_violation_rate", "invalid_rate"):
        return "DQ-05"
    if metric in ("consistency_violation_rate", "inconsistency_rate"):
        return "DQ-06"
    if metric in ("ri_orphan_rate", "orphan_rate", "referential_integrity"):
        return "DQ-07"
    if metric in ("psi", "distribution_psi", "distribution_drift"):
        return "DQ-08"
    if metric in ("schema_snapshot", "schema_drift"):
        return "DQ-09"
    if metric in ("batch_eta_min", "eta_min", "eta"):
        return "DQ-10"
    if metric in ("recon_diff_rate", "reconciliation_diff"):
        return "DQ-11"
    if metric in ("lineage_impact_score", "lineage_impact"):
        return "DQ-12"
    if metric in ("late_arriving_rate", "timeliness_late_rate"):
        return "DQ-13"
    if metric in ("segment_coverage_score", "segment_loss"):
        return "DQ-14"
    if metric in ("cross_metric_drift", "correlation_drift"):
        return "DQ-15"
    if metric in ("contract_violations", "data_contract"):
        return "DQ-16"
    return "DQ-03"


# Phần "gì" đã đo của từng nhóm, dùng trong câu mô tả sự cố
_PLAIN_RATE = {
    "DQ-03": "dòng để trống ở cột bắt buộc", "DQ-04": "dòng trùng khóa", "DQ-05": "dòng sai quy tắc giá trị", "DQ-06": "dòng không nhất quán",
    "DQ-07": "dòng tham chiếu tới mã không có trong bảng danh mục", "DQ-11": "chênh lệch so với bảng đích", "DQ-13": "dòng về trễ hạn",
}


def plain_value(dq: str, v: float) -> str:
    """Một số đo kèm đơn vị cho người đọc."""
    if dq == "DQ-02":
        return f"{v:,.0f} dòng".replace(",", ".")
    return f"{v * 100:.2f}".rstrip("0").rstrip(".").replace(".", ",") + f"% {_PLAIN_RATE[dq]}" if dq in _PLAIN_RATE else f"{v:g}".replace(".", ",")


def plain_incident_text(dq: str, observed: Any, expected: list[Any] | None, period: str, limit: str = "") -> str:
    """Câu mô tả cho người đọc: đo được gì, bình thường là bao nhiêu, ngưỡng nào bị vượt. Không dùng tên thuật toán hay mã trạng thái. Trả '' khi không đủ số liệu."""
    if limit:
        base = plain_incident_text(dq, observed, expected, period)
        return base and f"{base} {limit}."
    if not isinstance(observed, (int, float)):
        return ""
    num = lambda v, d=2: f"{v:,.{d}f}".rstrip("0").rstrip(".").translate(str.maketrans(",.", ".,")) if d else f"{v:,.0f}".replace(",", ".")
    lo, hi = expected if isinstance(expected, list) and len(expected) == 2 and all(isinstance(x, (int, float)) for x in expected) else (None, None)
    if dq == "DQ-02":
        return f"Kỳ {period} có {plain_value(dq, observed)}." + ("" if hi is None else f" Các kỳ trước có từ {num(lo, 0)} đến {num(hi, 0)} dòng." if lo != hi else f" Các kỳ trước đều có {num(hi, 0)} dòng.")
    if dq == "DQ-03" and hi:  # so với lịch sử, không phải mức người dùng đặt
        return f"Kỳ {period} có {plain_value(dq, observed)}. Các kỳ trước cao nhất {num(hi * 100)}%."
    if dq in _PLAIN_RATE:
        return f"Kỳ {period} có {plain_value(dq, observed)}." + (f" Mức chấp nhận được: {'không quá ' if hi else ''}{num(hi * 100)}%." if hi is not None else "")
    if dq == "DQ-01":
        return f"Dữ liệu cập nhật trễ {num(observed, 0)} phút." + (f" Mức chấp nhận được: không quá {num(hi, 0)} phút." if hi is not None else "")
    if dq == "DQ-08":
        return f"Cơ cấu giá trị của kỳ {period} lệch so với trước, độ lệch (PSI) {num(observed)}." + (f" Mức chấp nhận được: không quá {num(hi)}." if hi is not None else "")
    return ""


def _static_threshold_status(dq_code: str, spec: dict[str, Any], val: float) -> tuple[str, str]:
    """Kết luận theo ngưỡng người dùng nhập cho DQ-02/DQ-03; không nhập thì trả ('', '')."""
    if dq_code == "DQ-02" and spec.get("min_rows") is not None:
        m = float(spec["min_rows"])
        return ("FAIL" if val < m else "PASS"), f"Ngưỡng đã đặt: ít nhất {m:,.0f} dòng".replace(",", ".")
    warn, fail = spec.get("warn_threshold"), spec.get("fail_threshold")
    if dq_code != "DQ-03" or (warn is None and fail is None):
        return "", ""
    txt = "Ngưỡng đã đặt: " + ", ".join(f"{name} khi trên {float(v) * 100:g}%" for name, v in (("cảnh báo", warn), ("sự cố", fail)) if v is not None)
    if fail is not None and val > float(fail):
        return "FAIL", txt
    return ("WARN" if warn is not None and val > float(warn) else "PASS"), txt


def evaluate_dq_via_real_engine(
    *,
    monitor: dict[str, Any],
    collected: dict[str, Any],
    det_params: dict[str, Any],
) -> dict[str, Any]:
    """Đánh giá kết quả thu thập của MỌI nhóm DQ-01..DQ-16 thông qua `dq_ew.Engine` duy nhất!"""
    if not collected.get("ok"):
        return {
            "status": collected.get("status", "UNAVAILABLE"),
            "observed_value": None,
            "denominator": 0,
            "threshold_text": "Nguồn không khả dụng",
            "expected_range": None,
            "detail": collected.get("detail", "Lỗi kết nối nguồn"),
            "detector_version": "dq_ew-engine-sp12-v1",
            "method": monitor.get("detector") or "ENGINE",
        }

    dq_code = resolve_dq_code(monitor)
    cfg = monitor.get("config") or {}
    spec = cfg.get("rule_spec") or {}
    n = int(collected.get("denominator") or 0)
    val = collected.get("observed_value")

    if collected.get("status") == "INSUFFICIENT_DATA" or val is None:
        return {
            "status": "INSUFFICIENT_DATA",
            "observed_value": None,
            "denominator": n,
            "threshold_text": f"Cần đủ mẫu / dữ liệu đầu vào ({dq_code})",
            "expected_range": None,
            "detail": collected.get("detail") or f"Thiếu dữ liệu cho {dq_code}",
            "detector_version": "dq_ew-engine-sp12-v1",
            "method": monitor.get("detector") or dq_code,
        }

    # DQ-09 (Schema Drift) & DQ-16 (Data Contract) đã chấm trạng thái chuẩn bằng dq_ew.detect.classify_schema_diff / contract rules
    missing_part = dq_code == "DQ-03" and str(cfg.get("metric") or "").lower() == "missing_partitions"
    if (dq_code in ("DQ-09", "DQ-10", "DQ-16") or missing_part) and collected.get("status") in ("PASS", "WARN", "FAIL"):
        st_direct = str(collected["status"])
        return {
            "status": st_direct,
            "observed_value": float(val),
            "denominator": n,
            "threshold_text": "Phân vùng phải có dữ liệu" if missing_part else "Job phải chạy xong, không lỗi và không đứng yên" if dq_code == "DQ-10" else f"{dq_code} contract/schema policy",
            "expected_range": [0.0, 0.0],
            "detail": f"dq_ew.Engine ({dq_code}): {st_direct} — {collected.get('detail', '')}",
            "detector_version": "dq_ew-engine-sp12-v1",
            "method": "RULE" if missing_part or dq_code == "DQ-10" else "STATE_DIFF" if dq_code == "DQ-09" else "CONTRACT_RULE",
        }

    # Kiểm tra mẫu tối thiểu cho các metric tỷ lệ
    min_samp = int(spec.get("min_sample_size", det_params.get("min_sample_size", 30)))
    if dq_code not in ("DQ-02", "DQ-09", "DQ-10", "DQ-12", "DQ-15") and n < min_samp:
        return {
            "status": "INSUFFICIENT_DATA",
            "observed_value": None,
            "denominator": n,
            "threshold_text": f"Cần tối thiểu {min_samp} mẫu",
            "expected_range": None,
            "detail": f"Thiếu mẫu thống kê (n={n} < {min_samp})",
            "detector_version": "dq_ew-engine-sp12-v1",
            "method": dq_code,
        }
    if dq_code == "DQ-02" and n < min_samp and not spec.get("allow_low_volume_detection", True):
        return {
            "status": "INSUFFICIENT_DATA",
            "observed_value": None,
            "denominator": n,
            "threshold_text": f"Cần tối thiểu {min_samp} mẫu",
            "expected_range": None,
            "detail": f"Thiếu mẫu thống kê (n={n} < {min_samp})",
            "detector_version": "dq_ew-engine-sp12-v1",
            "method": dq_code,
        }

    # Chạy qua dq_ew.Engine thực (RULE hoặc MAD) cho tất cả các nhóm còn lại!
    eng = Engine()
    try:
        tbl_short = monitor["asset_fqn"].split(".")[-1]
        metric = str(cfg.get("metric") or dq_code.lower())
        eng.tables[tbl_short] = {"table_name": tbl_short, "tier": int(monitor.get("tier") or 2), "owner": monitor.get("owner_id") or "", "upstream": ""}

        # Ngưỡng cấu hình (warn & fail) mặc định theo từng nhóm DQ (cấu hình được trong rule_spec/config)
        rule_defaults: dict[str, tuple[float, float]] = {
            "DQ-01": (float(spec.get("warn_lag_min", 60.0)), float(spec.get("fail_lag_min", 180.0))),
            "DQ-04": (float(spec.get("warn_threshold", 0.0)), float(spec.get("fail_threshold", 0.005))),
            "DQ-05": (float(spec.get("warn_threshold", 0.01)), float(spec.get("fail_threshold", 0.05))),
            "DQ-06": (float(spec.get("warn_threshold", 0.01)), float(spec.get("fail_threshold", 0.05))),
            "DQ-07": (float(spec.get("warn_threshold", 0.005)), float(spec.get("fail_threshold", 0.02))),
            "DQ-08": (float(spec.get("warn_psi", det_params.get("psi_warn", 0.10))), float(spec.get("fail_psi", det_params.get("psi_fail", 0.25)))),
            "DQ-10": (float(spec.get("warn_eta_min", 230.0)), float(spec.get("fail_eta_min", 240.0))),
            "DQ-11": (float(spec.get("warn_threshold", 0.005)), float(spec.get("fail_threshold", 0.02))),
            "DQ-12": (float(spec.get("warn_impact", 1.0)), float(spec.get("fail_impact", 3.0))),
            "DQ-13": (float(spec.get("warn_threshold", 0.03)), float(spec.get("fail_threshold", 0.10))),
            "DQ-14": (float(spec.get("warn_score", 0.3)), float(spec.get("fail_score", 0.9))),
            "DQ-15": (float(spec.get("warn_drift", 0.15)), float(spec.get("fail_drift", 0.35))),
        }

        if dq_code in ("DQ-02", "DQ-03"):
            method = "MAD"
            # Chỉ scheduler cấp các điểm đã thu thực tế, có kỳ và denominator.
            max_points = int(eng.d["max_points"])
            all_points = (collected.get("verified_history") or [])[-max_points * 7:]
            history_points, season, same_day_vals = _same_day_type_history(all_points, str(collected.get("observed_for") or ""))
            used = history_points[-max_points:]
            baseline = {"source": "scheduler_run", "count": len(used),
                        "periods": [p["observed_for"] for p in used],
                        "training_count": len(all_points), "compare_with": season}
            static_st, static_txt = _static_threshold_status(dq_code, spec, float(val))
            if len(all_points) < 10:
                return {"status": static_st or "INSUFFICIENT_DATA", "observed_value": float(val),
                        "denominator": n, "threshold_text": static_txt or "Chưa đủ 10 điểm lịch sử thực",
                        "expected_range": None, "detail": f"Cold-start: {len(all_points)}/10" + (f"; {static_txt}: {static_st}" if static_st else ""),
                        "baseline": baseline, "cold_start": True, "limit_text": static_txt if static_st in ("WARN", "FAIL") else "",
                        "detector_version": "dq_ew-engine-sp12-v1", "method": "RULE" if static_st else "MAD"}
            history = [float(p["value"]) for p in history_points]
            direction = "high" if dq_code == "DQ-03" else "both"
            # DEC-62: để mặc định 3.5 thì độ nhạy theo Tier của dq_ew (defaults.json k_fail); quản trị viên đổi thì áp dụng cho mọi Tier
            z_cfg = float(det_params.get("mad_z_thresh", 3.5))
            k_fail_override = {} if z_cfg == 3.5 else {"k_fail": z_cfg}
            mon_def = {
                "monitor_id": monitor["monitor_id"], "met_id": "MET-09" if dq_code == "DQ-03" else "MET-01",
                "alert_codes": monitor.get("alert_code", dq_code), "table_name": tbl_short, "column_name": "",
                "metric": metric, "segment_key": "", "method": method, "seasonality": season,
                "severity": "Cao", "tiers": "1|2|3", "consecutive_n": "1",
                "params": {**k_fail_override, "direction": direction, "min_n": 10, "min_denominator": 30},
            }
            exp_rng = [round(min(p["value"] for p in used), 4), round(max(p["value"] for p in used), 4)]
            th_txt = f"MAD ({dq_code}) lịch sử {exp_rng[0]}–{exp_rng[1]}"
            use_denom = None if dq_code == "DQ-02" else n
        else:
            method = "RULE"
            history = []
            w_th, f_th = rule_defaults.get(dq_code, (0.01, 0.05))
            # Bản trước tự ghi max_allowed=0 khi người dùng để trống ngưỡng, nên lượt đo thật chặt hơn lần chạy thử và chữ gợi ý trên form
            if dq_code == "DQ-04" and cfg.get("max_allowed") and "fail_threshold" not in spec:
                f_th = float(cfg["max_allowed"])
                w_th = f_th
            mon_def = {
                "monitor_id": monitor["monitor_id"], "met_id": f"MET-{dq_code}",
                "alert_codes": monitor.get("alert_code", dq_code), "table_name": tbl_short, "column_name": "",
                "metric": metric, "segment_key": "", "method": "RULE", "seasonality": "none",
                "severity": "Cao", "tiers": "1|2|3", "consecutive_n": "1",
                "params": {"op": "gt", "warn": w_th, "fail": f_th, "min_denominator": 1},
            }
            exp_rng = [0.0, w_th]
            th_txt = f"RULE ({dq_code}) warn>{w_th}, fail>{f_th}"
            use_denom = None

        eng.monitors.append(mon_def)
        eng.by_key[(tbl_short, "", metric)].append(mon_def)
        eng.set_state(monitor["monitor_id"], mode="ACTIVE")
        for hp in (history_points if method == "MAD" else []):
            ds = hp["observed_for"]
            eng.ingest({"table_name": tbl_short, "metric": metric, "observed_for": ds,
                        "collected_at": hp["measured_at"], "value": float(hp["value"]),
                        "denominator": hp["denominator"] if use_denom is not None else None})
        ds = collected.get("observed_for")
        if not ds:
            # Direct RULE evaluation still needs one actual observation period.
            ds = str(collected.get("measured_at") or "")[:10]
        if not ds:
            return {"status": "INSUFFICIENT_DATA", "observed_value": float(val), "denominator": n,
                    "threshold_text": "Thiếu kỳ quan sát", "expected_range": None,
                    "detail": "Thiếu kỳ quan sát", "detector_version": "dq_ew-engine-sp12-v1", "method": method}
        pid = eng.ingest({"table_name": tbl_short, "metric": metric, "observed_for": ds,
                          "collected_at": collected.get("measured_at") or ds, "value": float(val), "denominator": use_denom})
        eng.finalize()
        pt = dict(eng.con.execute("SELECT rowid, * FROM metric_point WHERE rowid=?", (pid,)).fetchone())
        evals = eng.evaluate(pt)
        res = evals[0] if evals else {"status": "INSUFFICIENT_DATA", "detail": "no_eval"}
        st_final = "INSUFFICIENT_DATA" if res["status"] == "SKIP" else res["status"]
        # 0.145 là sàn sai lệch tương đối dq_ew dùng cho lịch sử gộp mọi thứ (engine._eval, used_cold_pooled)
        # Chỉ áp dụng cho số dòng: nhịp cuối tuần nằm ở khối lượng, còn tỷ lệ trống phải giữ độ nhạy
        # ISSUE-34: ngày làm việc phải lặp lại mức đó ít nhất hai lần; một ngày hỏng lẻ không được che lần sụt sau.
        # Cuối tuần chỉ cần một: mỗi thứ mới có một điểm, mà kỳ bị báo không vào lịch sử nên đòi hai sẽ báo giả mãi
        if dq_code == "DQ-02" and st_final in ("WARN", "FAIL"):
            similar = sum(1 for v in same_day_vals if v * (1 - 0.145) <= float(val) <= v * (1 + 0.145))
            weekend = datetime.strptime(ds[:10], "%Y-%m-%d").weekday() >= 5 if similar else False
            if similar >= (1 if weekend else 2):
                th_txt += f"; hạ từ {st_final} vì đã có {similar} ngày cùng loại ở mức tương tự"
                st_final = "PASS"
        if method == "MAD" and static_st:
            # Ngưỡng người dùng nhập luôn được áp dụng cùng dải lịch sử; lấy kết luận nặng hơn
            th_txt = f"{th_txt}; {static_txt}"
            rank = {"INSUFFICIENT_DATA": 0, "PASS": 1, "WARN": 2, "FAIL": 3}
            st_final = max(st_final, static_st, key=lambda x: rank.get(x, 0))
    finally:
        eng.con.close()

    return {
        "status": st_final,
        "observed_value": round(float(val), 6),
        "denominator": n,
        "threshold_text": th_txt,
        "expected_range": exp_rng,
        "limit_text": static_txt if method == "MAD" and static_st in ("WARN", "FAIL") else "",
        "detail": f"dq_ew.Engine ({dq_code}/{method}): {st_final} (obs={round(float(val), 6)}, n={n}, {collected.get('detail', '')})",
        "detector_version": "dq_ew-engine-sp12-v1",
        "method": method,
        "engine_raw": res,
        "baseline": baseline if method == "MAD" else None,
        "baseline_snapshot": history_points if method == "MAD" else None,
    }
