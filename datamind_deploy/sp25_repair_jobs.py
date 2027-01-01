"""SP-25: job sửa dữ liệu có kiểm soát (DEC-71, DEC-72).

Quản trị viên đăng ký trước: bảng nào, cách sửa nào, tài khoản ghi nào, tối đa bao nhiêu dòng. AI và người lập phương án chỉ CHỌN job, không viết SQL.
Mỗi lần chạy chỉ thay dữ liệu của MỘT kỳ trên đúng bảng của sự cố, sao lưu trước khi thay, ghi trong một giao dịch, đếm lại rồi mới commit.
Job chỉ chạy như một bước của phương án đã được người khác duyệt (sp18), và hoàn tác được từ bản sao lưu.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
import sqlite3
import time
import uuid
from typing import Any

import db_adapters
import sp12_dq_collectors as col
import sp18_ai_plans_and_executor as sp18_mod
import sp22_connections as sp22_conn

OPERATIONS: dict[str, str] = {
    "reload_partition": "Nạp lại kỳ lỗi từ bảng nguồn",
    "remove_duplicates": "Bỏ dòng trùng khóa, giữ dòng mới nhất",
}
# Chỉ các hệ đã có đường giao dịch và cú pháp chung bên dưới; hệ khác báo rõ là chưa hỗ trợ
WRITE_DIALECTS = ("postgresql", "mysql_singlestore", "sqlite")
# Lượt chạy phương án giữ chỗ 60 giây (sp18 claim_next_run): quá mốc này thì hủy giao dịch thay vì commit khi đã mất chỗ
_MAX_SECONDS = 45
_RUN_STALE = timedelta(minutes=15)  # tiến trình chết giữa chừng: quá mốc này thì coi là chưa rõ kết quả và cho kiểm tra lại
# RUNNING -> DONE | FAILED | UNKNOWN; DONE -> UNDOING -> ROLLED_BACK | DONE (bị từ chối) | UNDO_UNKNOWN
_OPEN_STATES = ("RUNNING", "UNKNOWN", "UNDOING", "UNDO_UNKNOWN")

SP25_SCHEMA_SQL = """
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
"""


class RepairRefused(ValueError):
    """Dừng trước khi commit: dữ liệu nguồn giữ nguyên."""


def _now() -> str:
    return sp18_mod._now_iso()


def _secret_ref(job_code: str) -> str:
    # dùng chung bảng mật khẩu CSDL đã mã hóa để công cụ đổi khóa chủ xử lý luôn tài khoản ghi
    return f"REPAIR:{job_code}"


def _run(con: Any, sql: str, params: tuple[Any, ...] = ()) -> int:
    cur = con.cursor()
    try:
        cur.execute(sql, params)
        return int(cur.rowcount or 0)
    finally:
        cur.close()


def _count(con: Any, sql: str, params: tuple[Any, ...]) -> int:
    return int(col._exec_fetch(con, sql, params, row_limit=1)[0][0])


def _endpoint(cfg: dict[str, Any]) -> str:
    """Dấu vân tay nơi kết nối trỏ tới. Đổi máy chủ hay database thì job phải được khai báo lại, không ghi nhầm chỗ."""
    return hashlib.sha256(json.dumps([str(cfg.get(k) or "") for k in ("db_type", "host", "port", "database", "path", "dsn", "dsn_env")]).encode()).hexdigest()


def _digest(con: Any, ad: Any, table: str, where: str, params: tuple[Any, ...]) -> str:
    """Số dòng và tổng băm nội dung, không phụ thuộc thứ tự. Tính trong CSDL nên dữ liệu dòng không rời nguồn."""
    q = lambda c: "x." + col.qid_checked(c, ad, "column")
    if ad.db_type == "postgresql":
        h = "hashtextextended(x::text, 0)"
    elif ad.db_type == "sqlite":
        con.create_function("ew_h", -1, lambda *v: int.from_bytes(hashlib.sha256(repr(v).encode()).digest()[:4], "big"), deterministic=True)
        h = f"ew_h({', '.join(map(q, _columns(con, table)))})"
    else:
        cols = ", ".join(f"COALESCE(CAST({q(c)} AS CHAR), '(null)')" for c in _columns(con, table))
        h = f"CAST(CONV(LEFT(MD5(CONCAT_WS('|', {cols})), 15), 16, 10) AS UNSIGNED)"
    r = col._exec_fetch(con, f"SELECT COUNT(*), COALESCE(SUM({h}), 0) FROM {table} x{where}", params, row_limit=1)[0]
    return f"{int(r[0])}:{int(r[1])}"


def _write_error(exc: Exception) -> str:
    """Lỗi lúc ghi: chỉ giữ loại lỗi, mã và tên ràng buộc. Lời báo gốc của CSDL có thể chứa giá trị thật của dòng (R-25)."""
    diag = getattr(exc, "diag", None)
    code = getattr(exc, "sqlstate", None) or (exc.args[0] if exc.args and isinstance(exc.args[0], int) else "")
    name = getattr(diag, "constraint_name", None) or ""
    why = f"Dữ liệu mới vi phạm ràng buộc {name} của bảng nên không ghi được.".replace("  ", " ") if str(code) in ("23505", "23502", "23503", "23514", "1062", "1048", "1452") or isinstance(exc, sqlite3.IntegrityError) \
        else sp22_conn.explain_failure(exc)[1].replace("Xem chi tiết kỹ thuật.", "Kiểm tra quyền của tài khoản ghi và nhật ký của CSDL.")
    return f"{why} Dữ liệu giữ nguyên. (Mã lỗi: {' '.join(str(x) for x in (type(exc).__name__, code) if x)})"


def _missing_table(exc: Exception) -> bool:
    return getattr(exc, "sqlstate", None) == "42P01" or (exc.args and exc.args[0] == 1146) or "no such table" in str(exc)


def _columns(con: Any, table_sql: str) -> list[str]:
    cur = con.cursor()
    try:
        cur.execute(f"SELECT * FROM {table_sql} WHERE 1=0")
        return [str(c[0]) for c in cur.description]
    finally:
        cur.close()


class RepairJobs:
    def __init__(self, svc: Any) -> None:
        self.svc, self.con, self._lock = svc, svc.con, svc._lock
        svc.store.execute_ddl(SP25_SCHEMA_SQL)

    # ---- Khai báo
    def _row(self, job_code: str) -> dict[str, Any] | None:
        with self._lock:
            r = self.con.execute("SELECT * FROM sp25_repair_job WHERE job_code=?", (job_code,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["config"], d["enabled"] = json.loads(d.pop("config_json")), bool(d["enabled"])
        return d

    def _jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            codes = [r["job_code"] for r in self.con.execute("SELECT job_code FROM sp25_repair_job ORDER BY name_vi").fetchall()]
        return [self._row(c) for c in codes]

    @staticmethod
    def describe(job: dict[str, Any]) -> str:
        cfg = job["config"]
        table = ".".join(x for x in (job["schema_name"], job["table_name"]) if x)
        if job["operation"] == "reload_partition":
            src = ".".join(x for x in (cfg["source_schema"], cfg["source_table"]) if x)
            return f"Thay toàn bộ dòng của kỳ lỗi trong {table} bằng dòng cùng kỳ ở {src}."
        return f"Trong kỳ lỗi của {table}, mỗi giá trị {', '.join(cfg['key_cols'])} chỉ giữ dòng có {cfg['order_col']} mới nhất."

    def public(self, job: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            sec = self.con.execute("SELECT updated_at FROM sp22_db_connection_secret WHERE conn_id=?", (_secret_ref(job["job_code"]),)).fetchone()
        cfg = {k: v for k, v in job["config"].items() if k not in ("secret_version", "endpoint")}
        return {**{k: job[k] for k in ("job_code", "name_vi", "conn_id", "schema_name", "table_name", "operation", "enabled", "definition_at", "updated_at")},
                "config": cfg, "operation_label": OPERATIONS[job["operation"]], "description": self.describe(job), "password_saved": sec is not None}

    def for_incident(self, inc: dict[str, Any]) -> list[dict[str, Any]]:
        """Job đang bật và đúng bảng của sự cố. Đây là danh sách duy nhất AI và biểu mẫu phương án được chọn."""
        ev = inc.get("original_evidence") or {}
        out = []
        for j in self._jobs():
            if j["enabled"] and self._matches(j, ev):
                out.append({k: v for k, v in self.public(j).items() if k in ("job_code", "name_vi", "operation", "operation_label", "description")})
        return out

    def _matches(self, job: dict[str, Any], ev: dict[str, Any]) -> bool:
        if job["conn_id"] != ev.get("conn_id") or job["table_name"] != ev.get("table_name"):
            return False
        conn = self.svc.config_store.get_connection(job["conn_id"])
        if not conn:
            return False
        eff = lambda s: sp22_conn.default_schema(conn["config"], str(s or ""))
        return eff(job["schema_name"]) == eff(ev.get("schema_name"))

    def _prepare(self, body: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """Kiểm tra biểu mẫu. Trả (bản ghi chuẩn hóa, mật khẩu mới nhập hoặc '')."""
        fail = sp22_conn.FieldError
        txt = lambda k: str(body.get(k) or "").strip()
        code = txt("job_code")
        prev = self._row(code) if code else None
        if code and not prev:
            raise fail("job_code", f"Không tìm thấy job '{code}'.")
        if not 3 <= len(txt("name_vi")) <= 120:
            raise fail("name_vi", "Đặt tên job từ 3 đến 120 ký tự.")
        conn = self.svc.config_store.get_connection(txt("conn_id"))
        if not conn:
            raise fail("conn_id", "Chọn kết nối có bảng cần sửa.")
        if conn["db_type"] not in WRITE_DIALECTS:
            raise fail("conn_id", f"Chưa hỗ trợ sửa dữ liệu trên {db_adapters.get_adapter(conn['db_type']).label}. Hiện hỗ trợ PostgreSQL và MySQL/SingleStore.")
        op = txt("operation")
        if op not in OPERATIONS:
            raise fail("operation", "Chọn cách sửa.")
        cfg: dict[str, Any] = {"username": txt("username")}
        keys = [x.strip() for x in (body.get("key_cols") if isinstance(body.get("key_cols"), list) else txt("key_cols").split(",")) if str(x).strip()]
        idents = [("table_name", "Bảng cần sửa", True), ("schema_name", "Schema", False), ("partition_col", "Cột kỳ dữ liệu", True), ("backup_schema", "Schema sao lưu", False)]
        idents += [("source_table", "Bảng nguồn", True), ("source_schema", "Schema bảng nguồn", False)] if op == "reload_partition" else [("order_col", "Cột xác định dòng mới nhất", True)]
        for k, label, need in idents:
            if need and not txt(k):
                raise fail(k, f"Nhập {label[0].lower() + label[1:]}.")
            if txt(k) and not sp18_mod.IDENT_RE.match(txt(k)):
                raise fail(k, f"{label} chỉ gồm chữ không dấu, số và dấu gạch dưới, không bắt đầu bằng số.")
            cfg[k] = txt(k)
        table, schema = cfg.pop("table_name"), cfg.pop("schema_name")
        if op == "remove_duplicates":
            if not keys or any(not sp18_mod.IDENT_RE.match(k) for k in keys):
                raise fail("key_cols", "Nhập các cột khóa, cách nhau bằng dấu phẩy.")
            cfg["key_cols"] = keys
        elif (cfg["source_table"], cfg["source_schema"] or schema) == (table, schema):
            raise fail("source_table", "Bảng nguồn phải khác bảng cần sửa.")
        try:
            cfg["max_rows"] = int(str(body.get("max_rows") or "").strip())
        except ValueError:
            cfg["max_rows"] = 0
        if not 1 <= cfg["max_rows"] <= 10_000_000:
            raise fail("max_rows", "Nhập số dòng tối đa được thay trong một lần, từ 1 đến 10.000.000. Vượt số này thì job tự dừng.")
        password = str(body.get("password") or "")
        cfg["endpoint"] = _endpoint(conn["config"])
        if conn["db_type"] != "sqlite":
            if not cfg["username"]:
                raise fail("username", "Nhập tài khoản được ghi vào bảng này.")
            if cfg["username"] == conn["config"].get("username"):
                raise fail("username", "Dùng tài khoản riêng cho việc sửa, khác tài khoản chỉ đọc của kết nối giám sát.")
            moved = prev and (prev["conn_id"], prev["config"].get("username")) != (conn["conn_id"], cfg["username"]) or (prev and prev["config"].get("endpoint") != cfg["endpoint"])
            if not password and (not prev or moved or not prev["config"].get("secret_version")):
                raise fail("password", "Nhập mật khẩu của tài khoản ghi.")
            if not password:
                cfg["secret_version"] = prev["config"]["secret_version"]
        return {"job_code": code, "name_vi": txt("name_vi"), "conn_id": conn["conn_id"], "schema_name": schema, "table_name": table, "operation": op,
                "config": cfg, "prev": prev}, password

    # ---- Kết nối ghi
    def _open(self, job: dict[str, Any], password: str = "") -> tuple[Any, Any]:
        """Dùng địa chỉ của kết nối giám sát nhưng đăng nhập bằng tài khoản ghi riêng. Trả (kết nối đã mở giao dịch thủ công, adapter)."""
        conn = self.svc.config_store.get_connection(job["conn_id"])
        if not conn or conn["status"] == "DISABLED":
            raise RepairRefused("Kết nối của job đã tắt hoặc không còn.")
        # Tài khoản ghi luôn lấy bản hiện hành: mật khẩu có thể đã đổi sau lần sửa đang cần hoàn tác hoặc đối soát
        cur = job if password or conn["db_type"] == "sqlite" else (self._row(job["job_code"]) or job)
        if len({job["config"]["endpoint"], cur["config"]["endpoint"], _endpoint(conn["config"])}) != 1:
            raise RepairRefused("Kết nối đã trỏ sang máy chủ hoặc database khác sau khi khai báo job nên chưa làm gì. Quản trị viên mở job, kiểm tra và lưu lại.")
        adapter = db_adapters.get_adapter(conn["db_type"])
        cfg = dict(conn["config"])
        timeout_s = max(1.0, min(30.0, float(cfg.get("query_timeout_s", 5.0))))
        if conn["db_type"] == "sqlite":
            con = sqlite3.connect(cfg["path"], timeout=timeout_s, isolation_level=None)
            con.execute("BEGIN IMMEDIATE")
            return con, adapter
        if password:
            cfg[sp22_conn.RUNTIME_SECRET_KEY] = sp22_conn.RuntimeSecret(password)
        else:
            cfg = self.svc.config_store.runtime_config({"conn_id": _secret_ref(job["job_code"]), "config": {**cfg, "secret_version": cur["config"]["secret_version"]}})
        cfg.update(username=cur["config"]["username"], password_env="", dsn="", dsn_env="")
        # ponytail: dùng lại đường mở kết nối chỉ đọc (kiểm địa chỉ cấm, hạn chờ) rồi mới mở quyền ghi cho phiên này
        con = self.svc.config_store.connector._open_remote_readonly_connection(conn["db_type"], cfg, timeout_s)
        try:
            if conn["db_type"] == "postgresql":
                _run(con, "SET default_transaction_read_only = off")
                _run(con, f"SET lock_timeout = {int(timeout_s * 1000)}")
                con.autocommit = False
            else:
                _run(con, "SET SESSION TRANSACTION READ WRITE")
                con.autocommit(False)
        except Exception:
            con.close()
            raise
        return con, adapter

    @staticmethod
    def _names(job: dict[str, Any], ad: Any) -> dict[str, str]:
        q = lambda n: col.qid_checked(n, ad, "identifier")
        full = lambda s, t: (q(s) + "." if s and ad.db_type != "sqlite" else "") + q(t)
        cfg = job["config"]
        out = {"t": full(job["schema_name"], job["table_name"]), "p": q(cfg["partition_col"]), "ph": "?" if ad.db_type == "sqlite" else ad.param_token}
        if job["operation"] == "reload_partition":
            out["src"] = full(cfg["source_schema"] or job["schema_name"], cfg["source_table"])
        return out

    def _measure(self, con: Any, ad: Any, job: dict[str, Any], period: str) -> dict[str, Any]:
        """Chỉ đọc: cột, số dòng hiện có và số dòng sau khi sửa. Ném RepairRefused khi không đủ điều kiện."""
        n, cfg = self._names(job, ad), job["config"]
        cols = _columns(con, n["t"])
        before = _count(con, f"SELECT COUNT(*) FROM {n['t']} WHERE {n['p']} = {n['ph']}", (period,))
        if job["operation"] == "reload_partition":
            missing = [c for c in cols if c not in _columns(con, n["src"])]
            if missing:
                raise RepairRefused(f"Bảng nguồn thiếu cột {', '.join(missing)} nên chưa sửa gì.")
            after = _count(con, f"SELECT COUNT(*) FROM {n['src']} WHERE {n['p']} = {n['ph']}", (period,))
            if not after:
                raise RepairRefused(f"Bảng nguồn không có dòng nào của kỳ {period} nên chưa sửa gì.")
        else:
            missing = [c for c in (*cfg["key_cols"], cfg["order_col"]) if c not in cols]
            if missing:
                raise RepairRefused(f"Bảng cần sửa không có cột {', '.join(missing)}.")
            after = _count(con, f"SELECT COUNT(*) FROM ({self._dedup_sql(job, ad, n['t'], cols, n)}) ew_k", (period,))
        if max(before, after) > cfg["max_rows"]:
            raise RepairRefused(f"Kỳ {period} có {max(before, after)} dòng, vượt mức tối đa {cfg['max_rows']} dòng của job nên chưa sửa gì.")
        self._refuse_cascade(con, ad, job)
        return {"cols": cols, "rows_before": before, "rows_after": after}

    @staticmethod
    def _dedup_sql(job: dict[str, Any], ad: Any, frm: str, cols: list[str], n: dict[str, str]) -> str:
        q = lambda c: col.qid_checked(c, ad, "column")
        lst, keys = ", ".join(map(q, cols)), [q(k) for k in job["config"]["key_cols"]]
        # khóa trống không phải là trùng: giữ nguyên các dòng đó
        return (f"SELECT {lst} FROM (SELECT {lst}, ROW_NUMBER() OVER (PARTITION BY {', '.join(keys)} "
                f"ORDER BY CASE WHEN {q(job['config']['order_col'])} IS NULL THEN 1 ELSE 0 END, {q(job['config']['order_col'])} DESC) AS ew_rn "  # PostgreSQL xếp giá trị trống lên đầu
                
                f"FROM {frm} WHERE {n['p']} = {n['ph']}) ew_x WHERE ew_rn = 1 OR {' OR '.join(k + ' IS NULL' for k in keys)}")

    def _refuse_cascade(self, con: Any, ad: Any, job: dict[str, Any]) -> None:
        """Bảng khác khai báo xóa theo (ON DELETE CASCADE/SET NULL) sẽ mất dữ liệu ngoài phạm vi job: từ chối."""
        t, s = job["table_name"], job["schema_name"]
        if ad.db_type == "postgresql":
            hit = col._exec_fetch(con, "SELECT conrelid::regclass::text FROM pg_constraint WHERE contype='f' AND confdeltype IN ('c','n','d') AND confrelid = to_regclass(%s)",
                                  (RepairJobs._names(job, ad)["t"],), row_limit=1)
        elif ad.db_type == "mysql_singlestore":
            sql = ("SELECT TABLE_NAME FROM information_schema.REFERENTIAL_CONSTRAINTS WHERE REFERENCED_TABLE_NAME=%s "
                   "AND UNIQUE_CONSTRAINT_SCHEMA=COALESCE(NULLIF(%s,''), DATABASE()) AND DELETE_RULE IN ('CASCADE','SET NULL')")
            hit = col._exec_fetch(con, sql, (t, s), row_limit=1)
            if not hit:  # MySQL chỉ cho mỗi tài khoản thấy bảng mình có quyền: hỏi thêm bằng tài khoản giám sát
                conn = self.svc.config_store.get_connection(job["conn_id"])
                with closing(self.svc.config_store.connector._open_remote_readonly_connection(ad.db_type, self.svc.config_store.runtime_config(conn), 5.0)) as ro:
                    hit = col._exec_fetch(ro, sql, (t, s), row_limit=1)
        else:
            hit = [r for r in con.execute("SELECT m.name FROM sqlite_master m JOIN pragma_foreign_key_list(m.name) f ON f.\"table\"=? AND f.on_delete IN ('CASCADE','SET NULL') WHERE m.type='table'", (t,))]
        if hit:
            raise RepairRefused(f"Bảng {hit[0][0]} được khai báo xóa theo bảng này nên chưa sửa gì. Cần nạp lại bằng quy trình riêng.")

    def _replace(self, con: Any, ad: Any, job: dict[str, Any], period: str, select_sql: str, cols: list[str], params: tuple[Any, ...], expect: int, old: int) -> None:
        n = self._names(job, ad)
        lst = ", ".join(col.qid_checked(c, ad, "column") for c in cols)
        # Không phải CSDL nào cũng khóa được bảng: số dòng xóa khác số dòng vừa sao lưu nghĩa là có tiến trình khác vừa ghi vào kỳ này
        gone = _run(con, f"DELETE FROM {n['t']} WHERE {n['p']} = {n['ph']}", (period,))
        if gone not in (-1, old):
            raise RepairRefused(f"Có tiến trình khác vừa ghi vào kỳ {period} trong lúc sửa. Đã hủy giao dịch, dữ liệu giữ nguyên.")
        _run(con, f"INSERT INTO {n['t']} ({lst}) {select_sql}", params)
        got = _count(con, f"SELECT COUNT(*) FROM {n['t']} WHERE {n['p']} = {n['ph']}", (period,))
        if got != expect:
            raise RepairRefused(f"Sau khi thay có {got} dòng, khác {expect} dòng dự kiến. Đã hủy giao dịch, dữ liệu giữ nguyên.")

    def _backup_name(self, job: dict[str, Any], repair_id: str) -> tuple[str, str]:
        return job["config"].get("backup_schema") or job["schema_name"], f"ewbk_{job['table_name'][:30]}_{repair_id[4:].lower()}"

    # ---- Chạy như một bước của phương án (sp18 gọi)
    def resolve(self, job_code: str, incident_id: str, period: str, approved_at: str | None) -> dict[str, Any]:
        """Chốt cuối trước khi chạy: job đang bật, đúng bảng và kỳ của sự cố, định nghĩa không đổi sau khi duyệt."""
        job = self._row(job_code)
        if not job or not job["enabled"]:
            raise RepairRefused("Job sửa dữ liệu này đã tắt hoặc không còn.")
        with self._lock:
            row = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone()
            ev = (self.svc._row_to_incident(row) if row else {}).get("original_evidence") or {}
        if not self._matches(job, ev):
            raise RepairRefused("Job này không dành cho bảng của sự cố.")
        want = str(ev.get("observed_for") or ev.get("partition_date") or "")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", want) or period != want:
            raise RepairRefused(f"Job chỉ được sửa kỳ của sự cố ({want or 'chưa xác định'}), không phải '{period}'.")
        ok_at, def_at = sp18_mod.parse_iso_ts(approved_at), sp18_mod.parse_iso_ts(job["definition_at"])
        if not ok_at or not def_at or def_at > ok_at:
            raise RepairRefused("Job đã được sửa sau khi phương án được duyệt. Cần gửi duyệt lại phương án.")
        return job

    def preview(self, job: dict[str, Any], period: str) -> dict[str, Any]:
        con, ad = self._open(job)
        with closing(con):
            m = self._measure(con, ad, job, period)
            con.rollback()
        return {"rows_before": m["rows_before"], "rows_after": m["rows_after"], "detail": f"Kỳ {period}: đang có {m['rows_before']} dòng, sau khi sửa còn {m['rows_after']} dòng. Chưa thay đổi dữ liệu."}

    def execute(self, job: dict[str, Any], period: str, *, dedup_key: str, incident_id: str, run_id: str) -> dict[str, Any]:
        rid = f"SDL-{uuid.uuid4().hex[:10].upper()}"
        bs, bt = self._backup_name(job, rid)
        target = {k: job[k] for k in ("job_code", "conn_id", "schema_name", "table_name", "operation")}
        target["config"] = {k: v for k, v in job["config"].items() if k != "secret_version"}
        with self._lock:
            done = self.con.execute("SELECT * FROM sp25_repair_run WHERE dedup_key=? AND state='DONE'", (dedup_key,)).fetchone()
            if done:
                return self._result(dict(done))
            busy = [r for r in self.con.execute(f"SELECT * FROM sp25_repair_run WHERE state IN ({','.join('?' * len(_OPEN_STATES))}) AND partition_date=?", (*_OPEN_STATES, period)).fetchall()
                    if (json.loads(r["target_json"])["conn_id"], json.loads(r["target_json"])["table_name"]) == (job["conn_id"], job["table_name"])
                    and not (self._state(r) == "UNKNOWN" and not r["after_digest"])]  # chưa từng tới bước ghi thì không cản ai
            if busy:  # chưa đụng gì nên là thất bại rõ ràng, không phải "chưa rõ kết quả"
                return {"ok": False, "status": "FAILED", "external_job_id": None, "evidence": {},
                        "detail": f"Lần sửa {busy[0]['repair_id']} trên cùng bảng và kỳ chưa kết thúc nên chưa làm gì. Mở sự cố {busy[0]['incident_id']} để xem hoặc kiểm tra lại lần sửa đó."}
            self.con.execute(
                "INSERT INTO sp25_repair_run(repair_id, dedup_key, job_code, incident_id, run_id, partition_date, target_json, state, backup_table, started_at) VALUES(?,?,?,?,?,?,?,'RUNNING',?,?)",
                (rid, dedup_key, job["job_code"], incident_id, run_id, period, json.dumps(target, ensure_ascii=False), ".".join(x for x in (bs, bt) if x), _now()))
            self.con.commit()
        committing, m, t0 = False, {"rows_before": None, "rows_after": None}, time.monotonic()
        try:
            con, ad = self._open(job)
            with closing(con):
                try:
                    n = self._names(job, ad)
                    b = self._names({**job, "schema_name": bs, "table_name": bt}, ad)["t"]
                    if ad.db_type == "postgresql":  # chặn tiến trình nạp khác ghi vào bảng giữa lúc đếm và lúc thay
                        _run(con, f"LOCK TABLE {n['t']} IN SHARE ROW EXCLUSIVE MODE")
                    m = self._measure(con, ad, job, period)
                    _run(con, f"CREATE TABLE {b} AS SELECT * FROM {n['t']} WHERE 1=0")
                    if _run(con, f"INSERT INTO {b} SELECT * FROM {n['t']} WHERE {n['p']} = {n['ph']}", (period,)) not in (-1, m["rows_before"]):
                        raise RepairRefused(f"Có tiến trình khác vừa ghi vào kỳ {period} trong lúc sao lưu. Chưa sửa gì.")
                    if job["operation"] == "reload_partition":
                        lst = ", ".join(col.qid_checked(c, ad, "column") for c in m["cols"])
                        sql = f"SELECT {lst} FROM {n['src']} WHERE {n['p']} = {n['ph']}"
                    else:
                        sql = self._dedup_sql(job, ad, b, m["cols"], n)
                    self._replace(con, ad, job, period, sql, m["cols"], (period,), m["rows_after"], m["rows_before"])
                    if time.monotonic() - t0 > _MAX_SECONDS:
                        raise RepairRefused(f"Sửa quá {_MAX_SECONDS} giây nên đã hủy, dữ liệu giữ nguyên. Bảng này cần nạp lại bằng quy trình riêng.")
                    after = _digest(con, ad, n["t"], f" WHERE {n['p']} = {n['ph']}", (period,))
                    with self._lock:  # ghi trước khi commit nguồn: mất phản hồi hay chết tiến trình vẫn biết phải đối chiếu với gì
                        self.con.execute("UPDATE sp25_repair_run SET rows_before=?, rows_after=?, after_digest=? WHERE repair_id=?", (m["rows_before"], m["rows_after"], after, rid))
                        self.con.commit()
                    committing = True
                    con.commit()
                except Exception:
                    if not committing:
                        con.rollback()
                    raise
        except Exception as exc:
            state = "UNKNOWN" if committing else "FAILED"
            why = str(exc) if isinstance(exc, ValueError) else _write_error(exc)
            detail = "Mất phản hồi đúng lúc ghi nên chưa biết đã sửa xong chưa. Bấm Đối soát." if committing else why
            return self._finish(rid, state, m, detail)
        return self._finish(rid, "DONE", m, f"Kỳ {period}: từ {m['rows_before']} còn {m['rows_after']} dòng. Bản sao lưu: {bt}." if m["rows_after"] < m["rows_before"]
                            else f"Kỳ {period}: từ {m['rows_before']} thành {m['rows_after']} dòng. Bản sao lưu: {bt}.")

    def _finish(self, rid: str, state: str, m: dict[str, Any], detail: str) -> dict[str, Any]:
        with self._lock:
            self.con.execute("UPDATE sp25_repair_run SET state=?, rows_before=COALESCE(?,rows_before), rows_after=COALESCE(?,rows_after), detail=?, finished_at=? WHERE repair_id=?",
                             (state, m.get("rows_before"), m.get("rows_after"), detail, _now(), rid))
            self.con.commit()
            return self._result(self._run_row(rid))

    def _run_row(self, rid: str) -> dict[str, Any] | None:
        with self._lock:
            r = self.con.execute("SELECT * FROM sp25_repair_run WHERE repair_id=?", (rid,)).fetchone()
        return dict(r) if r else None

    @staticmethod
    def _result(r: dict[str, Any]) -> dict[str, Any]:
        return {"ok": r["state"] == "DONE", "status": "UNKNOWN_OUTCOME" if r["state"] == "UNKNOWN" else r["state"], "external_job_id": r["repair_id"], "detail": r["detail"],
                "evidence": {k: r[k] for k in ("repair_id", "rows_before", "rows_after", "backup_table", "partition_date")}}

    def reconcile(self, repair_id: str) -> dict[str, Any]:
        """Đọc lại bảng để biết giao dịch mất phản hồi đã vào hay chưa. Không phân biệt được thì nói rõ, không đoán."""
        r = self._run_row(repair_id)
        if not r:
            return {"detail": f"Không tìm thấy lần sửa {repair_id}."}
        if self._state(r) == "UNKNOWN":
            if not r["after_digest"]:
                self._finish(repair_id, "FAILED", {}, "Lần sửa dừng trước khi ghi, dữ liệu giữ nguyên.")
            else:
                done = self._was_committed(r)
                self._finish(repair_id, "DONE" if done else "FAILED", {}, f"Đã kiểm tra lại: kỳ {r['partition_date']} từ {r['rows_before']} thành {r['rows_after']} dòng." if done
                             else "Đã kiểm tra lại: lần sửa chưa vào bảng, dữ liệu giữ nguyên.")
            r = self._run_row(repair_id)
        return {"completed": r["state"] == "DONE", "failed": r["state"] == "FAILED", "detail": r["detail"], "evidence": self._result(r)["evidence"]}

    def _was_committed(self, r: dict[str, Any]) -> bool:
        """Bảng sao lưu được ghi trong cùng giao dịch với dữ liệu mới: có đủ dòng sao lưu nghĩa là giao dịch đã vào."""
        job = json.loads(r["target_json"])
        con, ad = self._open(job)
        with closing(con):
            n = self._names(job, ad)
            bs, bt = self._backup_name(job, r["repair_id"])
            b = self._names({**job, "schema_name": bs, "table_name": bt}, ad)["t"]
            try:
                if ad.db_type == "postgresql":  # chờ giao dịch cũ (nếu máy chủ còn đang xử lý) kết thúc hẳn
                    _run(con, f"LOCK TABLE {n['t']} IN SHARE ROW EXCLUSIVE MODE")
                kept = _count(con, f"SELECT COUNT(*) FROM {b}", ())
                if r["rows_before"] or ad.db_type != "mysql_singlestore":
                    return kept == r["rows_before"]
                # MySQL tạo bảng ngoài giao dịch, và kỳ trước khi sửa không có dòng nào: chỉ còn cách nhìn bảng chính
                return _count(con, f"SELECT COUNT(*) FROM {n['t']} WHERE {n['p']} = {n['ph']}", (r["partition_date"],)) == r["rows_after"]
            except Exception as exc:
                if _missing_table(exc):
                    return False
                raise
            finally:
                con.rollback()

    @staticmethod
    def _state(r: Any) -> str:
        """Trạng thái để hiện và xử lý: đang chạy quá lâu nghĩa là tiến trình đã chết, coi như chưa rõ kết quả."""
        if r["state"] in ("RUNNING", "UNDOING") and sp18_mod.parse_iso_ts(r["started_at"]) < datetime.now(timezone.utc) - _RUN_STALE:
            return "UNKNOWN" if r["state"] == "RUNNING" else "UNDO_UNKNOWN"
        return r["state"]

    # ---- Cho trang sự cố và xác minh phục hồi
    def runs_for_incident(self, incident_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.con.execute("SELECT * FROM sp25_repair_run WHERE incident_id=? ORDER BY started_at DESC", (incident_id,)).fetchall()
        return [{**{k: r[k] for k in ("repair_id", "run_id", "job_code", "partition_date", "rows_before", "rows_after", "backup_table", "detail", "started_at", "finished_at")}, "state": self._state(r)} for r in rows]

    def repaired_at(self, incident_id: str) -> str | None:
        return next((r["finished_at"] for r in self.runs_for_incident(incident_id) if r["state"] == "DONE"), None)

    # ---- API
    def _auth(self, session_id: str, action: str, **kw: Any) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        a = self.svc.iam.authorize(session_id, action, **kw)
        return (a["user"], None) if a["allowed"] else (None, {"status_code": a["status_code"], "error": a["reason"]})

    def list(self, session_id: str) -> dict[str, Any]:
        _u, err = self._auth(session_id, "manage_governance")
        return err or {"status_code": 200, "jobs": [self.public(j) for j in self._jobs()], "operations": OPERATIONS, "write_dialects": list(WRITE_DIALECTS)}

    def probe(self, session_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Kiểm tra trước khi lưu: đăng nhập, đọc bảng, quyền ghi, thử tính một kỳ. Không ghi gì."""
        _u, err = self._auth(session_id, "manage_governance")
        if err:
            return err
        try:
            job, password = self._prepare(body or {})
            con, ad = self._open(job, password)
        except ValueError as exc:
            return {"status_code": 400, "error": str(exc), "field": getattr(exc, "field", "")}
        except Exception as exc:
            field, cause = sp22_conn.explain_failure(exc)
            return {"status_code": 200, "ok": False, "field": field if field in ("username", "password") else "", "cause": cause, "technical_detail": sp22_conn.safe_technical_detail(exc)}
        with closing(con):
            try:
                if ad.db_type == "postgresql":
                    t = self._names(job, ad)["t"]
                    ok = col._exec_fetch(con, "SELECT has_table_privilege(%s,'INSERT') AND has_table_privilege(%s,'DELETE'), has_schema_privilege(%s,'CREATE')",
                                         (t, t, job["config"]["backup_schema"] or job["schema_name"] or "public"), row_limit=1)[0]
                    if not ok[0]:
                        raise RepairRefused("Tài khoản này chưa có quyền thêm và xóa dòng (INSERT, DELETE) trên bảng cần sửa.")
                    if not ok[1]:
                        raise RepairRefused("Tài khoản này chưa có quyền tạo bảng (CREATE) trong schema sao lưu.")
                n = self._names(job, ad)
                last = col._exec_fetch(con, f"SELECT MAX({n['p']}) FROM {n.get('src', n['t'])}", (), row_limit=1)[0][0]
                period = str(last)[:10] if last is not None else ""
                m = self._measure(con, ad, job, period) if period else {"rows_before": 0, "rows_after": 0}
                con.rollback()
            except RepairRefused as exc:
                return {"status_code": 200, "ok": False, "cause": str(exc), "technical_detail": ""}
            except Exception as exc:
                return {"status_code": 200, "ok": False, "cause": sp22_conn.explain_failure(exc)[1], "technical_detail": sp22_conn.safe_technical_detail(exc)}
        return {"status_code": 200, "ok": True, "period": period, "rows_before": m["rows_before"], "rows_after": m["rows_after"], "description": self.describe(job),
                "write_checked": ad.db_type == "postgresql"}

    def save(self, session_id: str, body: dict[str, Any]) -> dict[str, Any]:
        user, err = self._auth(session_id, "manage_governance")
        if err:
            return err
        try:
            job, password = self._prepare(body or {})
            code = job["job_code"] or f"SUA-{uuid.uuid4().hex[:6].upper()}"
            enc = None
            if password:
                enc = self.svc.config_store._encrypt_password(_secret_ref(code), password)
                job["config"]["secret_version"] = uuid.uuid4().hex
        except ValueError as exc:
            return {"status_code": 400, "error": str(exc), "field": getattr(exc, "field", "")}
        now, prev = _now(), job["prev"]
        same = lambda j: json.dumps([j["conn_id"], j["schema_name"], j["table_name"], j["operation"], {k: v for k, v in j["config"].items() if k != "secret_version"}], sort_keys=True)
        with self._lock:
            self.con.execute(
                "INSERT INTO sp25_repair_job(job_code, name_vi, conn_id, schema_name, table_name, operation, config_json, enabled, definition_at, updated_by, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(job_code) DO UPDATE SET name_vi=excluded.name_vi, conn_id=excluded.conn_id, schema_name=excluded.schema_name, table_name=excluded.table_name, operation=excluded.operation, "
                "config_json=excluded.config_json, enabled=excluded.enabled, definition_at=excluded.definition_at, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
                (code, job["name_vi"], job["conn_id"], job["schema_name"], job["table_name"], job["operation"], json.dumps(job["config"], ensure_ascii=False),
                 int(bool(body.get("enabled"))), prev["definition_at"] if prev and same(prev) == same(job) else now, user["user_id"], now))
            if enc:
                self.svc.config_store.store_secret(_secret_ref(code), job["config"]["secret_version"], enc, user["user_id"], now)
            self.svc._audit(user["user_id"], user["role"], "repair_job_saved", "repair_job", code, "all", None, "ENABLED" if body.get("enabled") else "DISABLED",
                            f"Lưu job sửa dữ liệu '{job['name_vi']}': {self.describe(job)}{' Đã đổi mật khẩu.' if enc else ''}")
            self.con.commit()
        return {"status_code": 201, "job": self.public(self._row(code))}

    def set_state(self, session_id: str, job_code: str, action: str) -> dict[str, Any]:
        user, err = self._auth(session_id, "manage_governance")
        if err:
            return err
        job = self._row(job_code)
        if not job:
            return {"status_code": 404, "error": f"Không tìm thấy job '{job_code}'."}
        if action not in ("enable", "disable", "delete"):
            return {"status_code": 400, "error": f"Thao tác không hợp lệ: {action}"}
        with self._lock:
            if action == "delete":
                if self.con.execute("SELECT 1 FROM sp25_repair_run WHERE job_code=? AND state NOT IN ('FAILED','ROLLED_BACK') LIMIT 1", (job_code,)).fetchone():
                    return {"status_code": 409, "error": "Job đã từng sửa dữ liệu nên cần giữ lại để hoàn tác được. Hãy tắt job thay vì xóa."}
                self.con.execute("DELETE FROM sp25_repair_job WHERE job_code=?", (job_code,))
                self.con.execute("DELETE FROM sp22_db_connection_secret WHERE conn_id=?", (_secret_ref(job_code),))
            else:
                self.con.execute("UPDATE sp25_repair_job SET enabled=?, updated_by=?, updated_at=? WHERE job_code=?", (int(action == "enable"), user["user_id"], _now(), job_code))
            self.svc._audit(user["user_id"], user["role"], f"repair_job_{action}", "repair_job", job_code, "all", None, action.upper(), f"{job['name_vi']}")
            self.con.commit()
        return {"status_code": 200, "job_code": job_code, "action": action}

    def rollback(self, session_id: str, repair_id: str, *, check_only: bool = False) -> dict[str, Any]:
        """Đưa kỳ đã sửa về đúng bản sao lưu. Từ chối khi dữ liệu đã đổi thêm sau lần sửa. `check_only`: chỉ xác định lần sửa chưa rõ kết quả đã vào hay chưa."""
        r = self._run_row(repair_id)
        if not r:
            return {"status_code": 404, "error": f"Không tìm thấy lần sửa '{repair_id}'."}
        with self._lock:
            row = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (r["incident_id"],)).fetchone()
            inc = self.svc._row_to_incident(row) if row else None
        if not inc:
            return {"status_code": 404, "error": "Không tìm thấy sự cố của lần sửa này."}
        user, err = self._auth(session_id, "execute_plan", domain=inc["domain"])
        if err:
            return err
        pdp = self.svc._pdp_allow(user, asset_id=inc.get("asset_id"), domain=inc["domain"], action="execute_plan")
        if not pdp["allowed"]:
            return {"status_code": pdp["http_status"], "error_code": pdp["reason_code"], "error": pdp["reason_vi"]}
        one = lambda: next(x for x in self.runs_for_incident(r["incident_id"]) if x["repair_id"] == repair_id)
        if check_only:
            try:
                self.reconcile(repair_id)
            except Exception as exc:
                return {"status_code": 409, "error": f"Chưa kiểm tra được: {exc if isinstance(exc, ValueError) else sp22_conn.explain_failure(exc)[1]}"}
            self.svc._audit(user["user_id"], user["role"], "repair_checked", "incident", r["incident_id"], inc["domain"], r["state"], one()["state"], f"Kiểm tra lại lần sửa {repair_id}")
            self.con.commit()
            return {"status_code": 200, "repair": one()}
        was = self._state(r)
        with self._lock:
            claimed = was in ("DONE", "UNDO_UNKNOWN") and self.con.execute("UPDATE sp25_repair_run SET state='UNDOING', started_at=? WHERE repair_id=? AND state=? AND started_at=?",
                                                                          (_now(), repair_id, r["state"], r["started_at"])).rowcount
            self.con.commit()
        if not claimed:
            return {"status_code": 409, "error": "Lần sửa này không ở trạng thái hoàn tác được."}
        job = json.loads(r["target_json"])
        bs, bt = self._backup_name(job, repair_id)
        period, committing = r["partition_date"], False
        try:
            con, ad = self._open(job)
            with closing(con):
                try:
                    n = self._names(job, ad)
                    b = self._names({**job, "schema_name": bs, "table_name": bt}, ad)["t"]
                    if ad.db_type == "postgresql":
                        _run(con, f"LOCK TABLE {n['t']} IN SHARE ROW EXCLUSIVE MODE")
                    now = _digest(con, ad, n["t"], f" WHERE {n['p']} = {n['ph']}", (period,))
                    if was == "DONE" or now != _digest(con, ad, b, "", ()):  # hoàn tác lần trước mất phản hồi nhưng đã vào thì không làm lại
                        if now != r["after_digest"]:
                            raise RepairRefused(f"Dữ liệu kỳ {period} đã được ghi thêm hoặc sửa sau lần sửa này nên không hoàn tác tự động. Bản sao lưu vẫn ở {r['backup_table']}.")
                        cols = _columns(con, n["t"])
                        lst = ", ".join(col.qid_checked(c, ad, "column") for c in cols)
                        self._replace(con, ad, job, period, f"SELECT {lst} FROM {b}", cols, (), r["rows_before"], int(now.split(":")[0]))
                    committing = True
                    con.commit()
                except Exception:
                    if not committing:
                        con.rollback()
                    raise
        except Exception as exc:
            if committing:
                self._finish(repair_id, "UNDO_UNKNOWN", {}, "Mất phản hồi đúng lúc trả lại dữ liệu nên chưa biết đã xong chưa. Bấm Hoàn tác lần nữa để kiểm tra và làm tiếp.")
                self._reopen(user, inc, repair_id, "UNDO_UNKNOWN", period)
                return {"status_code": 409, "error": "Chưa rõ đã trả lại dữ liệu xong chưa. Bấm Hoàn tác lần nữa để kiểm tra và làm tiếp."}
            why = str(exc) if isinstance(exc, ValueError) else _write_error(exc)
            with self._lock:  # giữ nguyên thời điểm sửa xong: bằng chứng phục hồi dựa vào mốc này
                self.con.execute("UPDATE sp25_repair_run SET state=?, started_at=? WHERE repair_id=?", (was, r["started_at"], repair_id))
                self.con.commit()
            return {"status_code": 409, "error": f"Chưa hoàn tác được: {why}"}
        self._finish(repair_id, "ROLLED_BACK", {}, f"Đã trả kỳ {period} về {r['rows_before']} dòng như trước khi sửa.")
        self._reopen(user, inc, repair_id, "ROLLED_BACK", period)
        return {"status_code": 200, "repair": one()}

    def _reopen(self, user: dict[str, Any], inc: dict[str, Any], repair_id: str, state: str, period: str) -> None:
        """Kết quả đo lại đã đạt là của dữ liệu vừa bị trả về: bỏ đi để không ai đóng nhầm; sự cố đã đóng thì mở lại."""
        with self._lock:
            self.con.execute("UPDATE spm05_incident SET incident_status='IN_PROGRESS', recovery_status='UNVERIFIED', remeasure_evidence_json=NULL, close_reason=NULL, close_note=NULL, closed_at=NULL, "
                             "version=version+1 WHERE incident_id=?", (inc["incident_id"],))
            self.svc._audit(user["user_id"], user["role"], "repair_rolled_back", "incident", inc["incident_id"], inc["domain"], "DONE", state, f"Hoàn tác lần sửa {repair_id}, kỳ {period}")
            self.con.commit()
