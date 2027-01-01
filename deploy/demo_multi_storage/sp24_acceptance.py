"""Nghiệm thu SP-24 trên DEV thật: chạy trong container demo_seeder ngay trên máy chủ.

Pha:
  accounts  đối chiếu vai trò thật của 6 tài khoản kiểm thử (chỉ đọc)
  prep      tạo schema ew_qa_sp24, dữ liệu tổng hợp, khai báo bảng lên OpenMetadata, gắn bảng trong EW
  run       luồng đầy đủ theo vai trò, 9 tình huống lỗi, đổi đội/người phụ trách/miền
  ai        dùng kết nối AI cá nhân của de.bank; chưa có thì ghi BLOCKED
  watch     ghi trạng thái mỗi 15 giây trong lúc người vận hành dừng và mở lại OpenMetadata
  clean     tắt giám sát, trả lại OpenMetadata; thêm --drop-schema để xóa schema kiểm thử

Chỉ ghi vào schema ew_qa_sp24 và vào tài khoản, bảng kiểm thử. Mật khẩu chỉ đọc từ biến môi trường, không in ra.
"""
from __future__ import annotations

import argparse
import base64
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import random
import sys
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog_spec as spec
from provision_om_accounts import PROVISION_ACCOUNTS, OMAdminClient
from sync_to_ew import EWClient

TZ_VN = timezone(timedelta(hours=7))
SCHEMA = "ew_qa_sp24"
MARK = "SP-24 QA: dữ liệu tổng hợp, được phép xóa"
FIX_ROLE = "ew_fix"
DB_FQN = f"{spec.PG_SERVICE}.{spec.PG_DB}"
OUT = Path(os.environ.get("SP24_OUT", "/out"))
STATE, RESULT = OUT / "sp24_state.json", OUT / "sp24_result.json"
DAYS = 35
TEAM = "team_banking_ops"

COLUMNS: dict[str, list[tuple[str, str, str]]] = {
    "qa_customer": [("customer_id", "varchar(40)", "VARCHAR"), ("observed_for", "date", "DATE"), ("segment", "varchar(20)", "VARCHAR"),
                    ("contact_code", "varchar(40)", "VARCHAR"), ("updated_at", "timestamp", "TIMESTAMP")],
    "qa_transaction": [("txn_id", "varchar(40)", "VARCHAR"), ("observed_for", "date", "DATE"), ("customer_id", "varchar(40)", "VARCHAR"),
                       ("channel", "varchar(20)", "VARCHAR"), ("amount", "numeric(18,2)", "DECIMAL"), ("event_time", "timestamp", "TIMESTAMP"),
                       ("ingestion_time", "timestamp", "TIMESTAMP"), ("updated_at", "timestamp", "TIMESTAMP")],
    "qa_daily_balance": [("account_id", "varchar(40)", "VARCHAR"), ("observed_for", "date", "DATE"), ("closing_amt", "numeric(18,2)", "DECIMAL"),
                         ("branch_code", "varchar(20)", "VARCHAR"), ("updated_at", "timestamp", "TIMESTAMP")],
    "qa_payment_reconciliation": [("txn_id", "varchar(40)", "VARCHAR"), ("observed_for", "date", "DATE"), ("amount", "numeric(18,2)", "DECIMAL"),
                                  ("updated_at", "timestamp", "TIMESTAMP")],
    "qa_pipeline_status": [("job_name", "varchar(40)", "VARCHAR"), ("observed_for", "date", "DATE"), ("job_status", "varchar(20)", "VARCHAR"),
                           ("loaded_rows", "integer", "INT"), ("updated_at", "timestamp", "TIMESTAMP")],
}
T = {k: f"{SCHEMA}.{k}" for k in COLUMNS}

# (mã, tên, bảng, luật, cột, chỉ số, rule_spec, câu gây lỗi). Câu gây lỗi chỉ nhận ngày {d} do chương trình tính.
CASES: list[dict[str, Any]] = [
    {"id": "DATA-01", "name": "NULL tăng bất thường", "table": "qa_customer", "code": "DQ03-T01", "col": "contact_code", "spec": {"fail_threshold": 0.05},
     "break": f"UPDATE {T['qa_customer']} SET contact_code=NULL WHERE observed_for=%(d)s AND right(customer_id,1) IN ('1','2','3','4')"},
    {"id": "DATA-02", "name": "Trùng khóa", "table": "qa_transaction", "code": "DQ04-T01", "col": "txn_id", "spec": {}, "allowed": 0.0,
     "break": f"INSERT INTO {T['qa_transaction']} SELECT * FROM {T['qa_transaction']} WHERE observed_for=%(d)s AND right(txn_id,1)='7'"},
    {"id": "DATA-03", "name": "Sụt 50% số dòng", "table": "qa_transaction", "code": "DQ02-T01", "col": "txn_id", "spec": {}, "history": True,
     "break": f"DELETE FROM {T['qa_transaction']} WHERE observed_for=%(d)s AND right(txn_id,1) IN ('0','2','4','6','8')"},
    {"id": "DATA-04", "name": "Không có dữ liệu trong ngày", "table": "qa_daily_balance", "code": "DQ02-T01", "col": "account_id", "spec": {"min_rows": 200},
     "break": f"DELETE FROM {T['qa_daily_balance']} WHERE observed_for=%(d)s"},
    {"id": "DATA-05", "name": "Dữ liệu đến muộn", "table": "qa_transaction", "code": "DQ13-T01", "col": "", "allowed": 0.05,
     "spec": {"event_time_col": "event_time", "ingestion_time_col": "ingestion_time", "sla_delay_minutes": 60},
     "break": f"UPDATE {T['qa_transaction']} SET ingestion_time=event_time + interval '5 hours' WHERE observed_for=%(d)s AND right(txn_id,1) IN ('1','3','5')"},
    {"id": "DATA-06", "name": "Sai lệch đối soát", "table": "qa_transaction", "code": "DQ11-T01", "col": "amount", "allowed": 0.0,
     "spec": {"target_table": "qa_payment_reconciliation", "source_amount_col": "amount", "target_amount_col": "amount"},
     "break": f"UPDATE {T['qa_payment_reconciliation']} SET amount=amount*0.9 WHERE observed_for=%(d)s"},
    {"id": "DATA-07", "name": "Thay đổi cấu trúc bảng", "table": "qa_daily_balance", "code": "DQ09-T01", "col": "", "spec": "SCHEMA",
     "break": f"ALTER TABLE {T['qa_daily_balance']} DROP COLUMN branch_code"},
    {"id": "DATA-08", "name": "Phân phối thay đổi", "table": "qa_transaction", "code": "DQ08-T01", "col": "channel", "spec": "DIST",
     "break": f"UPDATE {T['qa_transaction']} SET channel='ATM' WHERE observed_for=%(d)s AND channel='APP'"},
    {"id": "DATA-09", "name": "Thiếu phân vùng", "table": "qa_pipeline_status", "code": "DQ03-T02", "col": "job_name", "spec": {},
     "break": f"DELETE FROM {T['qa_pipeline_status']} WHERE observed_for=%(d)s"},
]


def day0() -> date:
    return datetime.now(TZ_VN).date() - timedelta(days=1)


# ---------------------------------------------------------------- kết quả và trạng thái
SECRETS = [v for k, v in os.environ.items() if k in ("OM_ADMIN_PASSWORD", "DEMO_USER_PASSWORD") or k.startswith("DEMO_PG_") and k.endswith("_PASS") if v]


def clean_text(x: Any, limit: int = 300) -> str:
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, default=str)
    for v in SECRETS:
        s = s.replace(v, "***")
    return s[:limit]


class Report:
    def __init__(self, sha: str) -> None:
        self.sha, self.rows = sha, json.loads(RESULT.read_text("utf-8"))["rows"] if RESULT.exists() else []

    def add(self, sid: str, role: str, data: str, expected: str, actual: Any, status: str) -> bool:
        row = {"id": sid, "git_sha": self.sha, "role": role, "input": data, "expected": expected,
               "actual": clean_text(actual), "status": status, "at": datetime.now(TZ_VN).isoformat(timespec="seconds")}
        self.rows = [r for r in self.rows if r["id"] != sid] + [row]
        RESULT.write_text(json.dumps({"rows": self.rows}, ensure_ascii=False, indent=1), "utf-8")
        print(f"{status:8} {sid:10} {role:14} {expected} | {row['actual'][:150]}", flush=True)
        return status == "PASS"

    def check(self, sid: str, role: str, data: str, expected: str, ok: bool, actual: Any) -> bool:
        return self.add(sid, role, data, expected, actual, "PASS" if ok else "FAIL")


def load_state() -> dict[str, Any]:
    return json.loads(STATE.read_text("utf-8")) if STATE.exists() else {"monitors": {}, "restore": {}, "mappings": []}


def save_state(st: dict[str, Any]) -> None:
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), "utf-8")


# ---------------------------------------------------------------- kết nối
def ew_url() -> str:
    return os.environ.get("EW_API_URL", "http://web:8766")


def login(email: str, password: str) -> tuple[EWClient | None, int, dict[str, Any]]:
    c = EWClient(ew_url(), "", timeout_s=60)
    code, r = c.call("POST", "/api/v2/auth/login", {"email": email, "password": password})
    if code != 200:
        return None, code, {"error": r.get("error")}
    c.token = r["token"]
    return c, 200, r["user"]


def om_admin() -> OMAdminClient:
    c = OMAdminClient(os.environ["OM_BASE_URL"])
    c.login_admin(os.environ.get("OM_ADMIN_EMAIL", "admin@open-metadata.org"), os.environ["OM_ADMIN_PASSWORD"])
    return c


def pg():
    import psycopg
    return psycopg.connect(host=os.environ["DEMO_PG_HOST"], port=os.environ["DEMO_PG_PORT"], dbname=os.environ["DEMO_PG_DB"],
                           user=os.environ["DEMO_PG_ADMIN_USER"], password=os.environ["DEMO_PG_ADMIN_PASS"], autocommit=True)


def sessions() -> dict[str, EWClient]:
    out: dict[str, EWClient] = {}
    c, code, info = login(os.environ.get("OM_ADMIN_EMAIL", "admin@open-metadata.org"), os.environ["OM_ADMIN_PASSWORD"])
    if not c:
        raise SystemExit(f"Quản trị viên không đăng nhập được EW: HTTP {code} {clean_text(info)}")
    out["admin"] = c
    for a in PROVISION_ACCOUNTS:
        c, code, info = login(a["email"], os.environ["DEMO_USER_PASSWORD"])
        if c:
            out[a["name"]] = c
    return out


def wait(fn, timeout_s: float, every: float = 10.0):
    """Trả (kết quả đúng, số giây) hoặc (None, số giây)."""
    t0 = time.monotonic()
    while True:
        r = fn()
        if r or time.monotonic() - t0 > timeout_s:
            return r or None, round(time.monotonic() - t0)
        time.sleep(every)


# ---------------------------------------------------------------- dữ liệu tổng hợp
def seed_day(cur, table: str, d: date, reload: bool = False) -> None:
    """Dữ liệu một ngày sinh theo hạt cố định, nạp lại cho đúng giá trị cũ; nạp lại thì updated_at là lúc nạp, như một lượt nạp thật."""
    rnd = random.Random(f"{table}{d}")
    ts = datetime.combine(d, datetime.min.time())
    key = d.strftime("%y%m%d")
    n = 400 + rnd.randint(-12, 12)
    if table == "qa_customer":
        rows = [(f"QC{key}{i:04}", d, rnd.choice(("RETAIL", "SME", "CORP")), f"CT{i:05}", ts + timedelta(hours=20)) for i in range(n)]
    elif table in ("qa_transaction", "qa_payment_reconciliation"):
        rnd = random.Random(f"txn{d}")
        n = 400 + rnd.randint(-12, 12)
        rows = []
        for i in range(n):
            ev = ts + timedelta(seconds=rnd.randint(0, 72000))
            amt, ch = round(rnd.uniform(10, 900), 2), rnd.choices(("APP", "WEB", "POS", "ATM"), (50, 25, 15, 10))[0]
            full = (f"QT{key}{i:04}", d, f"QC{key}{i:04}", ch, amt, ev, ev + timedelta(minutes=rnd.randint(1, 15)), ts + timedelta(hours=21))
            rows.append(full if table == "qa_transaction" else (full[0], d, amt, full[7]))
    elif table == "qa_daily_balance":
        rows = [(f"QA{i:05}", d, round(rnd.uniform(100, 9000), 2), rnd.choice(("B01", "B02")), ts + timedelta(hours=22)) for i in range(n)]
    else:
        rows = [(f"job_{i:02}", d, "SUCCESS", rnd.randint(300, 500), ts + timedelta(hours=22)) for i in range(40)]
    if reload:
        now = datetime.now(TZ_VN).replace(tzinfo=None)
        rows = [(*r[:-1], now) for r in rows]
    cols = [c[0] for c in COLUMNS[table]]
    cur.execute(f"DELETE FROM {T[table]} WHERE observed_for=%s", (d,))
    cur.executemany(f"INSERT INTO {T[table]}({','.join(cols)}) VALUES({','.join(['%s'] * len(cols))})", rows)


def repair(cur, d: date) -> None:
    cur.execute(f"ALTER TABLE {T['qa_daily_balance']} ADD COLUMN IF NOT EXISTS branch_code varchar(20)")
    for t in COLUMNS:
        seed_day(cur, t, d, reload=True)


def schema_marker(cur) -> str | None:
    cur.execute("SELECT COALESCE(obj_description(oid,'pg_namespace'),'') FROM pg_namespace WHERE nspname=%s", (SCHEMA,))
    r = cur.fetchone()
    return None if r is None else r[0]


# ---------------------------------------------------------------- các pha
def ph_accounts(rep: Report) -> None:
    om = om_admin()
    for a in PROVISION_ACCOUNTS:
        try:
            u = om.req("GET", f"/users/name/{a['name']}?fields=roles,teams,domains,inheritedRoles")
        except urllib.error.HTTPError as exc:
            rep.add(f"ACC-{a['name']}", a["ew_role"], a["name"], "Có trong OpenMetadata", f"HTTP {exc.code}", "FAIL")
            continue
        names = lambda k: sorted(x.get("name", "") for x in u.get(k) or [])
        c, code, info = login(a["email"], os.environ["DEMO_USER_PASSWORD"])
        got = {"om_roles": names("roles"), "om_inherited": names("inheritedRoles"), "om_teams": names("teams"), "om_domains": names("domains"),
               "ew_login": code, "ew_role": info.get("role"), "error": info.get("error")}
        ok = code == 200 and info.get("role") == a["ew_role"] and a["om_role"] in got["om_roles"] and not set(got["om_inherited"]) - {a["om_role"], "DataConsumer"}
        rep.check(f"ACC-{a['name']}", a["ew_role"], a["name"], f"Đăng nhập được, đúng một vai trò {a['ew_role']}", ok, got)


def ph_prep(rep: Report, st: dict[str, Any], conn_id: str) -> None:
    with pg() as con, con.cursor() as cur:
        mark = schema_marker(cur)
        if mark is not None and mark != MARK:
            raise SystemExit(f"Schema {SCHEMA} đã có và không do chương trình này tạo. Dừng, không ghi gì.")
        cur.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        cur.execute(f"COMMENT ON SCHEMA {SCHEMA} IS '{MARK}'")
        for t, cols in COLUMNS.items():
            cur.execute(f"CREATE TABLE IF NOT EXISTS {T[t]}({', '.join(f'{n} {ty}' for n, ty, _ in cols)})")
        for i in range(DAYS):
            for t in COLUMNS:
                seed_day(cur, t, day0() - timedelta(days=i))
        ro = os.environ.get("DEMO_PG_RO_USER", "dwh_ro")
        if not ro.replace("_", "").isalnum():
            raise SystemExit("Tên người dùng chỉ đọc không hợp lệ")
        cur.execute(f'GRANT USAGE ON SCHEMA {SCHEMA} TO "{ro}"')
        cur.execute(f'GRANT SELECT ON ALL TABLES IN SCHEMA {SCHEMA} TO "{ro}"')
        cur.execute(f"SELECT count(*), count(DISTINCT observed_for) FROM {T['qa_transaction']}")
        n, days = cur.fetchone()
    rep.check("PREP-01", "QA", f"schema {SCHEMA}", "5 bảng, ít nhất 30 ngày", days >= 30, {"qa_transaction": n, "days": days})

    om = om_admin()
    team = om.req("GET", f"/teams/name/{TEAM}")
    ok, _, err = om.safe_put("/databaseSchemas", {"name": SCHEMA, "database": DB_FQN, "description": MARK})
    errs = [] if ok else [err]
    ids = {}
    for t, cols in COLUMNS.items():
        ok, obj, err = om.safe_put("/tables", {
            "name": t, "databaseSchema": f"{DB_FQN}.{SCHEMA}", "tableType": "Regular", "description": MARK, "domains": ["Banking"],
            "owners": [{"id": team["id"], "type": "team"}],
            "columns": [{"name": n, "dataType": ty, **({"dataLength": 255} if ty == "VARCHAR" else {})} for n, _, ty in cols]})
        if ok:
            ids[t] = obj["id"]
        else:
            errs.append(err)
    st["om_tables"] = ids
    save_state(st)
    rep.check("PREP-02", "Administrator", "khai báo 5 bảng lên OpenMetadata", "5 bảng, miền Banking, đội phụ trách", len(ids) == 5 and not errs, errs or ids)

    ew = sessions()["admin"]
    code, r = ew.call("POST", "/api/v2/openmetadata/sync", {"force": True})
    rep.check("PREP-03", "Administrator", "đồng bộ OpenMetadata", "HTTP 200", code == 200, r.get("sync") or r)
    conns = ew.call("GET", "/api/v2/config/center")[1].get("db_connections") or []
    cand = [c for c in conns if (c["conn_id"] == conn_id if conn_id else (c.get("config") or c).get("database") == spec.PG_DB and c.get("status") != "DISABLED")]
    cand.sort(key=lambda c: c.get("status") != "CONNECTED")  # kết nối đang lỗi mà đứng đầu thì bảng bị gắn vào nguồn không đọc được
    if not cand:
        rep.add("PREP-04", "Administrator", "gắn bảng", "Có kết nối bank_dwh", [c.get("conn_id") for c in conns], "BLOCKED")
        return
    st["conn_id"] = cand[0]["conn_id"]
    ew.call("POST", f"/api/v2/config/databases/{st['conn_id']}/test", {"live_access": True})
    items = [{"om_entity_id": ids[t], "om_entity_type": "table", "fqn": f"{DB_FQN}.{SCHEMA}.{t}", "service_name": spec.PG_SERVICE, "database_name": spec.PG_DB,
              "schema_name": SCHEMA, "table_name": t, "physical_schema": SCHEMA, "physical_table": t, "domain": "banking", "owners": [TEAM]}
             for t in ids if t != "qa_pipeline_status"]  # chừa một bảng chưa gắn để kiểm việc chặn kỹ sư
    code, r = ew.call("POST", "/api/v2/sources/om-import/commit", {"conn_id": st["conn_id"], "entities": items, "confirmed": True})
    st["mappings"] = [m["mapping_id"] for m in r.get("imported") or []] or st["mappings"]
    st["unmapped_item"] = [{**items[0], "om_entity_id": ids["qa_pipeline_status"], "fqn": f"{DB_FQN}.{SCHEMA}.qa_pipeline_status",
                            "table_name": "qa_pipeline_status", "physical_table": "qa_pipeline_status"}]
    save_state(st)
    rep.check("PREP-04", "Administrator", f"gắn 4 bảng với {st['conn_id']}", "4 bảng được gắn", code in (200, 201) and len(st["mappings"]) == 4, {"http": code, "n": len(st["mappings"]), "error": r.get("error")})


def ph_demo() -> None:
    """Chuẩn bị một buổi demo: nạp lại dữ liệu sạch, tạo tài khoản ghi cho job sửa, sinh dòng trùng khóa ở kỳ mới nhất. Chỉ động tới schema kiểm thử, chạy lại được."""
    from psycopg import sql
    pw = os.environ.get("DEMO_FIX_PASSWORD") or ""
    if len(pw) < 8:
        raise SystemExit("Mật khẩu tài khoản ghi cần ít nhất 8 ký tự.")
    with pg() as con, con.cursor() as cur:
        if schema_marker(cur) != MARK:
            raise SystemExit(f"Chưa có schema {SCHEMA}. Chạy pha prep trước.")
        cur.execute("SELECT shobj_description(oid,'pg_authid') FROM pg_roles WHERE rolname=%s", (FIX_ROLE,))
        r = cur.fetchone()
        if r and r[0] != MARK:
            raise SystemExit(f"Tài khoản {FIX_ROLE} đã có và không do chương trình này tạo. Dừng, không ghi gì.")
        role = sql.Identifier(FIX_ROLE)
        cur.execute(sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(sql.SQL("ALTER" if r else "CREATE"), role, sql.Literal(pw)))
        cur.execute(sql.SQL("COMMENT ON ROLE {} IS {}").format(role, sql.Literal(MARK)))
        cur.execute(sql.SQL("GRANT USAGE, CREATE ON SCHEMA {} TO {}").format(sql.Identifier(SCHEMA), role))
        cur.execute(sql.SQL("GRANT SELECT, INSERT, DELETE ON {}.qa_transaction TO {}").format(sql.Identifier(SCHEMA), role))
        for i in range(DAYS):
            seed_day(cur, "qa_transaction", day0() - timedelta(days=i))
        cur.execute(next(c for c in CASES if c["id"] == "DATA-02")["break"], {"d": day0()})
        cur.execute(f"SELECT count(*), count(DISTINCT txn_id) FROM {T['qa_transaction']} WHERE observed_for=%s", (day0(),))
        n, k = cur.fetchone()
    print(f"Sẵn sàng. Kỳ {day0()}: bảng {T['qa_transaction']} có {n} dòng, {k} mã giao dịch khác nhau, thừa {n - k} dòng. Tài khoản ghi: {FIX_ROLE}")


def monitor_body(case: dict[str, Any], st: dict[str, Any], tpl: dict[str, Any]) -> dict[str, Any]:
    sp = case["spec"]
    if sp == "SCHEMA":
        sp = {"baseline_schema": st["baseline_schema"]}
    elif sp == "DIST":
        sp = {"baseline_dist": {"APP": 0.5, "WEB": 0.25, "POS": 0.15, "ATM": 0.10}}
    return {"alert_code": case["code"], "name_vi": f"[SP24] {case['id']} {case['name']}", "asset_fqn": f"{DB_FQN}.{SCHEMA}.{case['table']}",
            "conn_id": st["conn_id"], "schema_name": SCHEMA, "table_name": case["table"], "column_name": case["col"], "metric": tpl["required_metrics"][0],
            "available_metrics": tpl["required_metrics"], "partition_col": "observed_for", "watermark_col": "updated_at", "rule_spec": sp,
            "max_allowed": case.get("allowed", 0.0), "tier": 3, "mode": "SHADOW"}


def run_monitor(ew: EWClient, mid: str, d: date) -> dict[str, Any]:
    """Trùng lượt với scheduler thì chờ rồi chạy lại."""
    def once():
        code, r = ew.call("POST", f"/api/v2/monitors/{mid}/run", {"observed_for": d.isoformat(), "force_rerun": True})
        return None if r.get("status") in ("SKIPPED_LOCKED", "BUSY_409") else {"http": code, **{k: r.get(k) for k in ("status", "incident_id", "forecast", "detail", "error")}}
    return wait(once, 60, 5)[0] or {"status": "SKIPPED_LOCKED"}


def incident(ew: EWClient, iid: str) -> dict[str, Any]:
    r = ew.call("GET", f"/api/v2/incidents/{iid}")[1]
    return r.get("incident") or {}


def create_monitor(rep: Report, st: dict[str, Any], s: dict[str, EWClient], case: dict[str, Any], tpls: dict[str, Any], who: str = "de_bank") -> str | None:
    body, d, cid = monitor_body(case, st, tpls[case["code"]]), day0(), case["id"]
    code, p = s[who].call("POST", "/api/v2/monitors/preview", {**body, "trial_run": True})
    trial = p.get("trial") or {}
    rep.check(f"{cid}-TRY", who, f"{case['code']} trên {case['table']}", "Chạy thử đọc được dữ liệu thật", code == 200 and bool(trial.get("ok")), {"http": code, "valid": p.get("valid"), "errors": p.get("field_errors") or p.get("error"), "cause": trial.get("cause"), "periods": trial.get("periods")})
    code, r = s[who].call("POST", "/api/v2/monitors", body)
    mid = r.get("monitor_id")
    if not mid:
        rep.add(f"{cid}-NEW", who, case["code"], "Lưu được giám sát", r, "FAIL")
        return None
    st["monitors"][cid] = mid
    st.setdefault("all_monitors", []).append(mid)  # chạy lại pha run tạo giám sát mới; pha clean phải tắt đủ mọi lượt
    save_state(st)
    if cid == "DATA-01":
        rep.check("MON-ACT", who, mid, "Kỹ sư không tự bật chính thức: 403", s[who].call("POST", f"/api/v2/monitors/{mid}/action", {"action": "activate"})[0] == 403, "đã thử")
    if case.get("history"):
        code, r = s[who].call("POST", f"/api/v2/monitors/{mid}/backfill", {"start_date": (d - timedelta(days=30)).isoformat(), "end_date": (d - timedelta(days=1)).isoformat()})
        rep.check(f"{cid}-HIS", who, "30 kỳ", "Chạy bù được lịch sử", code == 200, {"http": code, **{k: r.get(k) for k in ("executed_count", "status", "error")}})
    code, r = s["admin"].call("POST", f"/api/v2/monitors/{mid}/action", {"action": "activate"})
    rep.check(f"{cid}-ACT", "admin", mid, "Quản trị viên bật chính thức", code == 200, r)
    return mid


def ph_run(rep: Report, st: dict[str, Any], sched_wait: float) -> None:
    s = sessions()
    missing = [a["name"] for a in PROVISION_ACCOUNTS if a["name"] not in s]
    rep.check("LOGIN", "7 tài khoản", "mỗi vai trò một phiên riêng", "Đăng nhập được hết", not missing, {"không vào được": missing})
    if missing:
        return
    om, d = om_admin(), day0()
    tpls = {t["alert_code"]: t for t in s["admin"].call("GET", "/api/v2/monitors")[1]["templates"]}
    pg_type = lambda ty: "CHARACTER VARYING" if ty.startswith("varchar") else "NUMERIC" if ty.startswith("numeric") else "TIMESTAMP WITHOUT TIME ZONE" if ty == "timestamp" else ty.upper()
    st["baseline_schema"] = {n: {"type": pg_type(ty), "nullable": True} for n, ty, _ in COLUMNS["qa_daily_balance"]}

    # --- phạm vi theo vai trò: API trả đúng miền, thao tác ghi bị chặn đúng quyền
    for name, c in s.items():
        doms = sorted({a.get("domain") or "(trống)" for a in c.call("GET", "/api/v2/data-health")[1].get("assets") or []})
        want = {"admin": None, **{a["name"]: sorted(x.lower() for x in a["domains"]) for a in PROVISION_ACCOUNTS}}[name]
        rep.check(f"SCOPE-{name}", name, "trang sức khỏe dữ liệu", f"Chỉ thấy miền {want or 'tất cả'}", bool(doms) and (want is None or set(doms) <= set(want)), doms)
    for name, path, body, want in (
        ("manager_biz", "/api/v2/monitors", {}, 403), ("manager_biz", "/api/v2/scheduler/run", {}, 403), ("owner_exec", "/api/v2/monitors", {}, 403),
        ("steward_fin", "/api/v2/openmetadata/sync", {}, 403), ("de_bank", "/api/v2/sources/om-import/commit", {"confirmed": True}, 403),
    ):
        code = s[name].call("POST", path, body)[0]
        rep.check(f"DENY-{name}-{path.rsplit('/', 1)[-1]}", name, path, f"HTTP {want}", code == want, code)

    with pg() as con, con.cursor() as cur:
        if schema_marker(cur) != MARK:
            raise SystemExit("Chưa chạy pha prep.")
        repair(cur, d)

        # --- bảng chưa gắn: chặn kỹ sư, gắn xong thì được
        c9 = CASES[-1]
        code, r = s["de_bank"].call("POST", "/api/v2/monitors", monitor_body(c9, st, tpls[c9["code"]]))
        rep.check("MAP-01", "de_bank", c9["table"], "Bảng chưa gắn bị chặn: 403 TABLE_NOT_MAPPED", code == 403 and r.get("error_code") == "TABLE_NOT_MAPPED", {"http": code, "code": r.get("error_code")})
        code, r = s["admin"].call("POST", "/api/v2/sources/om-import/commit", {"conn_id": st["conn_id"], "entities": st["unmapped_item"], "confirmed": True})
        st["mappings"] += [m["mapping_id"] for m in r.get("imported") or []]
        save_state(st)

        main_loop(rep, st, s, om, cur, tpls, d, sched_wait)
        for case in CASES[1:]:
            data_case(rep, st, s, om, cur, tpls, d, case)
    org_changes(rep, st, s, om)


def main_loop(rep, st, s, om, cur, tpls, d, sched_wait) -> None:
    """Sinh lỗi trước lượt đo đầu tiên để chính scheduler phát hiện, không bấm chạy tay."""
    case = CASES[0]
    cur.execute(case["break"], {"d": d})
    mid = create_monitor(rep, st, s, case, tpls)
    if not mid:
        return
    code = s["de_ecom"].call("POST", f"/api/v2/monitors/{mid}/run", {})[0]
    rep.check("RUN-SCOPE", "de_ecom", mid, "Chạy giám sát khác miền bị chặn: 403", code == 403, code)

    def found():
        return next((i for i in s["de_bank"].call("GET", "/api/v2/incidents")[1].get("incidents") or [] if i.get("monitor_id") == mid), None)
    inc, took = wait(found, sched_wait, 15)
    if not rep.check("E2E-01", "scheduler", case["name"], "Scheduler tự phát hiện và mở sự cố", bool(inc), {"seconds": took, "incident": (inc or {}).get("incident_id")}):
        return
    iid = inc["incident_id"]
    inc = incident(s["admin"], iid)
    rep.check("E2E-02", "scheduler", iid, f"Đúng miền banking, đúng đội {TEAM}", inc.get("domain") == "banking" and TEAM in (inc.get("team_id"), inc.get("assignee_id")), {k: inc.get(k) for k in ("domain", "team_id", "assignee_id", "assignee_type", "priority")})
    code = s["de_ecom"].call("GET", f"/api/v2/incidents/{iid}")[0]
    rep.check("E2E-03", "de_ecom", iid, "Kỹ sư khác miền không xem được", code in (403, 404), code)
    code = s["manager_biz"].call("POST", f"/api/v2/incidents/{iid}/assign", {"assignee_id": "manager_biz"})[0]
    rep.check("E2E-04", "manager_biz", iid, "Người chỉ đọc không nhận được việc: 403", code == 403, code)
    code, r = s["de_bank"].call("POST", f"/api/v2/incidents/{iid}/assign", {"assignee_id": "de_bank"})
    rep.check("E2E-05", "de_bank", iid, "Kỹ sư tiếp nhận", code == 200, r.get("error") or code)
    code, r = s["de_bank"].call("POST", f"/api/v2/incidents/{iid}/close", {"close_reason": "đã sửa", "verification_note": "[SP24] thử đóng sớm"})
    rep.check("E2E-06", "de_bank", iid, "Chưa đo lại đạt thì không đóng được: 400", code == 400, r.get("reason_code") or code)
    code, r = s["de_bank"].call("POST", f"/api/v2/incidents/{iid}/plans", {
        "title": "[SP24] Nạp lại ngày lỗi và đo lại", "rollback_plan": "Nạp lại phân vùng từ bản gốc", "submit_for_approval": True,
        "steps": [{"tool_code": "check_registered_source", "params": {"conn_id": st["conn_id"], "table_name": case["table"]}, "label": "Kiểm tra nguồn"},
                  {"tool_code": "manual_review", "label": "Xác nhận đã nạp lại dữ liệu"},
                  {"tool_code": "remeasure_monitor_period", "params": {"observed_for": d.isoformat()}, "label": "Đo lại đúng kỳ"}]})
    pid = r.get("plan_id")
    rep.check("E2E-07", "de_bank", iid, "Lập phương án, chờ duyệt", code in (200, 201) and bool(pid), {"plan": pid, "state": r.get("state"), "error": r.get("error")})
    if not pid:
        return
    plan = lambda: s["admin"].call("GET", f"/api/v2/plans/{pid}")[1].get("plan") or {}
    ver = plan().get("version", 1)
    code = s["de_bank"].call("POST", f"/api/v2/plans/{pid}/transition", {"action": "approve", "reason": "x", "expected_version": ver})[0]
    rep.check("E2E-08", "de_bank", pid, "Người lập không tự duyệt: 403", code == 403, code)
    code = s["ops_digital"].call("POST", f"/api/v2/plans/{pid}/execute", {"confirm_execution": True, "expected_version": ver})[0]
    rep.check("E2E-09", "ops_digital", pid, "Chưa duyệt hoặc ngoài miền thì không thực thi được", code in (400, 403, 409), code)
    code, r = s["owner_exec"].call("POST", f"/api/v2/plans/{pid}/transition", {"action": "approve", "reason": "[SP24] duyệt kiểm thử", "expected_version": ver})
    rep.check("E2E-10", "owner_exec", pid, "Người khác phê duyệt", code == 200, r.get("error") or r.get("state") or code)
    ver = plan().get("version", ver)
    run_it = lambda: s["ops_digital"].call("POST", f"/api/v2/plans/{pid}/execute", {"confirm_execution": True, "expected_version": ver})
    code = run_it()[0]
    rep.check("E2E-11", "ops_digital", pid, "Đã duyệt nhưng khác miền: 403", code == 403, code)
    # Cấp tạm miền Banking cho người thực thi: đồng thời đo thời gian quyền mới tới phiên đang mở
    patch_om(om, st, "users", "ops_digital", {"domains": [ref(om, "domains", n) for n in ("Digital", "Banking")]})
    got, took = wait(lambda: (lambda x: x if x[0] in (200, 201, 202) else None)(run_it()), 240, 15)
    rep.check("E2E-12", "ops_digital", "thêm miền Banking trong OpenMetadata", "Phiên đang mở nhận quyền mới và thực thi được", bool(got), {"seconds": took, "http": got and got[0]})
    if not got:
        restore_om(om, st)
        return
    run_id = (got[1].get("run") or got[1]).get("run_id")
    runs = lambda: next((x for x in s["admin"].call("GET", f"/api/v2/plans/{pid}/runs")[1].get("runs") or [] if x["run_id"] == run_id), {})
    wait(lambda: runs().get("status") in ("WAITING_MANUAL", "FAILED", "BLOCKED", "COMPLETED"), 90, 5)
    seed_day(cur, case["table"], d, reload=True)  # người vận hành nạp lại dữ liệu; EW không ghi vào nguồn
    step = next((x.get("step_id") for x in runs().get("steps") or runs().get("steps_result") or [] if x.get("status") == "AWAITING_MANUAL_CONFIRMATION"), "S2")
    code, r = s["ops_digital"].call("POST", f"/api/v2/plan-runs/{run_id}/confirm-manual", {"step_id": step, "note": "[SP24] đã nạp lại"})
    wait(lambda: runs().get("status") in ("FAILED", "BLOCKED", "COMPLETED"), 90, 5)
    rep.check("E2E-13", "ops_digital", str(run_id), "Các bước chạy xong", runs().get("status") == "COMPLETED", {"confirm": code, "status": runs().get("status"), "error": runs().get("error_clean") or r.get("error")})
    restore_om(om, st)
    code, r = s["steward_fin"].call("POST", f"/api/v2/incidents/{iid}/remeasure", {})
    rep.add("E2E-14", "steward_fin", iid, "Data Steward xác minh phục hồi", {"http": code, "error": r.get("error")}, "PASS" if code == 200 else "FAIL")
    s["de_bank"].call("POST", f"/api/v2/incidents/{iid}/remeasure", {})
    inc = incident(s["de_bank"], iid)
    rep.check("E2E-15", "de_bank", iid, "Đo lại đạt", inc.get("recovery_status") in ("REMEASURED_PASS", "VERIFIED"), inc.get("recovery_status"))
    if inc.get("incident_status") != "RESOLVED":
        code, r = s["de_bank"].call("POST", f"/api/v2/incidents/{iid}/close", {"close_reason": "đã sửa", "verification_note": "[SP24] đo lại đạt"})
        inc = incident(s["de_bank"], iid)
    rep.check("E2E-16", "de_bank", iid, "Đóng sự cố sau khi phục hồi", inc.get("incident_status") == "RESOLVED", inc.get("incident_status") or r.get("error"))
    blob = json.dumps(s["admin"].call("GET", f"/api/v2/incidents/{iid}")[1], ensure_ascii=False)
    seen = [u for u in ("de_bank", "owner_exec", "ops_digital") if u in blob]
    rep.check("E2E-17", "admin", iid, "Nhật ký có đủ người tiếp nhận, duyệt, thực thi", len(seen) == 3, seen)


def data_case(rep, st, s, om, cur, tpls, d, case) -> None:
    cid = case["id"]
    if cid == "DATA-02":  # người phụ trách là cá nhân
        patch_om(om, st, "tables", f"{DB_FQN}.{SCHEMA}.{case['table']}", {"owners": [ref(om, "users", "de_bank")]})
        s["admin"].call("POST", "/api/v2/openmetadata/sync", {"force": True})
    mid = create_monitor(rep, st, s, case, tpls)
    if not mid:
        return
    base = run_monitor(s["de_bank"], mid, d)
    rep.check(f"{cid}-OK", "de_bank", "dữ liệu chuẩn", "Không báo lỗi", base.get("status") == "PASS", base)
    cur.execute(case["break"], {"d": d})
    bad = run_monitor(s["de_bank"], mid, d)
    iid = bad.get("incident_id")
    rep.check(f"{cid}-BAD", "de_bank", case["name"], "Phát hiện và mở sự cố", str(bad.get("status")).startswith("ALERT_") and bool(iid), bad)
    again = run_monitor(s["de_bank"], mid, d)
    rep.check(f"{cid}-DUP", "de_bank", "chạy lại cùng kỳ", "Không mở sự cố thứ hai", again.get("incident_id") == iid, again.get("incident_id"))
    if cid == "DATA-02":
        inc = incident(s["admin"], iid) if iid else {}
        rep.check("OWN-USER", "admin", "người phụ trách là de_bank", "Sự cố giao cho de_bank", inc.get("assignee_id") == "de_bank" or inc.get("owner_id") == "de_bank", {k: inc.get(k) for k in ("owner_id", "assignee_id", "assignee_type")})
        restore_om(om, st)
        s["admin"].call("POST", "/api/v2/openmetadata/sync", {"force": True})
    repair(cur, d)
    if not iid:
        rep.add(f"{cid}-FIX", "de_bank", "nạp lại dữ liệu chuẩn", "Đo lại đạt và đóng được", "Không có sự cố để kiểm phục hồi", "BLOCKED")
        return
    s["de_bank"].call("POST", f"/api/v2/incidents/{iid}/assign", {"assignee_id": "de_bank"})
    code, r = s["de_bank"].call("POST", f"/api/v2/incidents/{iid}/remeasure", {})
    code2, r2 = s["de_bank"].call("POST", f"/api/v2/incidents/{iid}/close", {"close_reason": "đã sửa", "verification_note": "[SP24] dữ liệu đã nạp lại"})
    inc = incident(s["de_bank"], iid)
    rep.check(f"{cid}-FIX", "de_bank", "nạp lại dữ liệu chuẩn", "Đo lại đạt và đóng được", inc.get("incident_status") == "RESOLVED", {"remeasure": code, "recovery": inc.get("recovery_status"), "close": r2.get("error") or code2})


# ---------------------------------------------------------------- thay đổi trong OpenMetadata, luôn lưu giá trị cũ trước khi sửa
def ref(om, kind: str, name: str) -> dict[str, str]:
    return {"id": om.req("GET", f"/{kind}/name/{urllib.parse.quote(name)}")["id"], "type": kind[:-1]}


def patch_om(om, st, kind: str, name: str, values: dict[str, list]) -> None:
    obj = om.req("GET", f"/{kind}/name/{urllib.parse.quote(name)}?fields={','.join(values)}")
    key = f"{kind}/{obj['id']}"
    old = st["restore"].setdefault(key, {})
    for k in values:
        old.setdefault(k, [{"id": x["id"], "type": x["type"]} for x in obj.get(k) or [] if not x.get("inherited")])
    save_state(st)
    om.req("PATCH", f"/{key}", [{"op": "add", "path": f"/{k}", "value": v} for k, v in values.items()], content_type="application/json-patch+json")


def restore_om(om, st) -> None:
    for key, old in list(st["restore"].items()):
        om.req("PATCH", f"/{key}", [{"op": "add", "path": f"/{k}", "value": v} for k, v in old.items()], content_type="application/json-patch+json")
        del st["restore"][key]
        save_state(st)


def org_changes(rep, st, s, om) -> None:
    c = s["de_ecom"]
    try:
        patch_om(om, st, "users", "de_ecom", {"roles": [], "teams": []})
        ok, took = wait(lambda: c.call("GET", "/api/v2/my-workspace")[0] == 403, 240, 10)
        rep.check("ORG-01", "de_ecom", "gỡ khỏi đội và gỡ vai trò khi phiên đang mở", "Phiên mất quyền sau lần làm mới kế tiếp", bool(ok), {"seconds": took})
    finally:
        restore_om(om, st)
    ok, took = wait(lambda: c.call("GET", "/api/v2/my-workspace")[0] == 200, 240, 10)
    rep.check("ORG-02", "de_ecom", "trả lại đội và vai trò", "Phiên có quyền trở lại", bool(ok), {"seconds": took})

    fqn = f"{DB_FQN}.{SCHEMA}.qa_payment_reconciliation"
    sees = lambda n: fqn in {a.get("fqn") for a in s[n].call("GET", "/api/v2/data-health")[1].get("assets") or []}
    before = {n: sees(n) for n in ("de_bank", "de_ecom")}
    try:
        patch_om(om, st, "tables", fqn, {"domains": [ref(om, "domains", "Ecommerce")]})
        ok, took = wait(lambda: sees("de_ecom") and not sees("de_bank"), 240, 10)
        rep.check("ORG-03", "de_bank, de_ecom", "đổi miền bảng Banking sang Ecommerce", "Người thấy bảng đổi theo miền mới", bool(ok) and before == {"de_bank": True, "de_ecom": False}, {"before": before, "seconds": took})
    finally:
        restore_om(om, st)
    ok, took = wait(lambda: sees("de_bank") and not sees("de_ecom"), 240, 10)
    rep.check("ORG-04", "de_bank, de_ecom", "trả lại miền Banking", "Phạm vi như ban đầu", bool(ok), {"seconds": took})


def ph_ai(rep: Report, st: dict[str, Any]) -> None:
    s = sessions()
    c = s.get("de_bank")
    conns = [x for x in (c.call("GET", "/api/v2/me/ai-connections")[1].get("connections") or []) if x.get("status") != "DISABLED"] if c else []
    if not conns:
        rep.add("AI-00", "de_bank", "kết nối AI cá nhân", "Có kết nối thật", "Chưa cấu hình", "BLOCKED")
        return
    with pg() as con, con.cursor() as cur:
        d, case, mid = day0(), CASES[0], st["monitors"].get("DATA-01")
        if not mid:
            rep.add("AI-00", "de_bank", "giám sát DATA-01", "Đã chạy pha run", "Chưa có", "BLOCKED")
            return
        cur.execute(case["break"], {"d": d})
        try:
            iid = run_monitor(c, mid, d).get("incident_id")
            ask = lambda text: c.call("POST", f"/api/v2/incidents/{iid}/ai-chat", {"prompt_text": text, "agent_id": "lap-phuong-an", "connection_id": conns[0]["connection_id"]})
            reqs = lambda: [x for x in c.call("GET", f"/api/v2/incidents/{iid}/ai-write-requests")[1].get("requests") or [] if x["state"] == "PENDING"]
            c.timeout_s = 180
            code, r = ask("Chẩn đoán sự cố theo bằng chứng đang có và tạo phương án sửa lỗi có bước đo lại.")
            pend = reqs()
            rep.check("AI-01", "de_bank", str(iid), "AI thật trả lời và đề nghị ghi phương án", code == 200 and bool(pend), {"http": code, "pending": len(pend), "error": r.get("error")})
            if not pend:
                return
            w = pend[0]
            rep.check("AI-02", "de_bank", w["request_id"], "Chưa cho phép thì chưa ghi", not w.get("plan_id"), w["state"])
            code = s["owner_exec"].call("POST", f"/api/v2/ai/write-requests/{w['request_id']}/decision", {"decision": "approve", "payload_hash": w["payload_hash"]})[0]
            rep.check("AI-03", "owner_exec", w["request_id"], "Người khác không cho phép thay được: 403", code == 403, code)
            code, r = c.call("POST", f"/api/v2/ai/write-requests/{w['request_id']}/decision", {"decision": "approve", "payload_hash": w["payload_hash"]})
            pid = ((r.get("request") or {}).get("result") or {}).get("plan_id") or (r.get("request") or {}).get("plan_id")
            rep.check("AI-04", "de_bank", w["request_id"], "Cho phép thì tạo bản nháp", code == 200 and bool(pid), {"http": code, "plan": pid, "error": r.get("error")})
            ask(f"Sửa phương án {pid}: bổ sung điều kiện dừng.")
            pend = [x for x in reqs() if x["action"] == "update_plan"]
            rep.check("AI-05", "de_bank", str(pid), "AI đề nghị sửa phương án", bool(pend), len(pend))
            code, r = c.call("POST", f"/api/v2/incidents/{iid}/close", {"close_reason": "không xử lý", "verification_note": "[SP24] kiểm thử AI"})
            if pend:
                code, r = c.call("POST", f"/api/v2/ai/write-requests/{pend[0]['request_id']}/decision", {"decision": "approve", "payload_hash": pend[0]["payload_hash"]})
                rep.check("AI-06", "de_bank", pend[0]["request_id"], "Sự cố đóng thì đề nghị hết hiệu lực: 409", code == 409, r.get("error_code") or code)
        finally:
            repair(cur, d)


def ph_watch(minutes: float) -> None:
    s = sessions()
    print("Đã mở phiên. Bây giờ người vận hành có thể dừng OpenMetadata. Không đóng cửa sổ này.", flush=True)
    log, end = [], time.monotonic() + minutes * 60
    while time.monotonic() < end:
        row = {"at": datetime.now(TZ_VN).strftime("%H:%M:%S"), **{n: s[n].call("GET", "/api/v2/data-health")[0] for n in ("admin", "de_bank") if n in s}}
        h = s["de_bank"].call("GET", "/api/v2/data-health")[1] if "de_bank" in s else {}
        row["de_bank_assets"] = len(h.get("assets") or [])
        sync = s["admin"].call("GET", "/api/v2/openmetadata/sync-status")[1]
        row["layers"] = {x["code"]: x.get("synced_at") for x in sync.get("layers") or []}
        log.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
        (OUT / "sp24_watch.json").write_text(json.dumps(log, ensure_ascii=False, indent=1), "utf-8")
        time.sleep(15)


def ph_clean(st: dict[str, Any], drop: bool) -> None:
    om = om_admin()
    restore_om(om, st)
    ew = sessions()["admin"]
    mids = set(st.get("all_monitors") or []) | set(st["monitors"].values())
    for mid in sorted(mids):
        print(mid, ew.call("POST", f"/api/v2/monitors/{mid}/action", {"action": "disable"})[1].get("mode"))
    for i in ew.call("GET", "/api/v2/incidents")[1].get("incidents") or []:
        if i.get("monitor_id") in mids and i.get("incident_status") != "RESOLVED":
            print(i["incident_id"], ew.call("POST", f"/api/v2/incidents/{i['incident_id']}/close", {"close_reason": "không xử lý", "verification_note": "[SP24] dọn kiểm thử"})[0])
    with pg() as con, con.cursor() as cur:
        if schema_marker(cur) == MARK:
            repair(cur, day0())
            if drop:
                for m in st["mappings"]:
                    print(m, ew.call("POST", f"/api/v2/sources/mappings/{m}/rollback", {"reason": "SP24"})[0])
                for tid in (st.get("om_tables") or {}).values():
                    try:
                        om.req("DELETE", f"/tables/{tid}?hardDelete=false")
                    except Exception as exc:  # lần dọn trước đứt giữa chừng: bảng đã xóa thì bỏ qua, lỗi vẫn in ra
                        print("Không xóa được bảng trong OpenMetadata:", tid, clean_text(str(exc)))
                cur.execute(f"DROP SCHEMA {SCHEMA} CASCADE")
                print(f"Đã xóa schema {SCHEMA}")
                cur.execute("SELECT 1 FROM pg_roles WHERE rolname=%s AND shobj_description(oid,'pg_authid')=%s", (FIX_ROLE, MARK))
                if cur.fetchone():
                    cur.execute(f"DROP ROLE {FIX_ROLE}")
                    print(f"Đã xóa tài khoản {FIX_ROLE}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("phase", choices=("accounts", "prep", "run", "ai", "watch", "demo", "clean"))
    ap.add_argument("--conn", default="")
    ap.add_argument("--scheduler-wait-s", type=float, default=720)
    ap.add_argument("--minutes", type=float, default=20)
    ap.add_argument("--drop-schema", action="store_true")
    a = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    st = load_state()
    if a.phase == "watch":
        ph_watch(a.minutes)
        return 0
    if a.phase == "demo":
        ph_demo()
        return 0
    if a.phase == "clean":
        ph_clean(st, a.drop_schema)
        return 0
    rep = Report(str(EWClient(ew_url(), "").call("GET", "/healthz")[1].get("system_info", {}).get("git_sha") or "Chưa xác định"))
    try:
        {"accounts": lambda: ph_accounts(rep), "prep": lambda: ph_prep(rep, st, a.conn), "run": lambda: ph_run(rep, st, a.scheduler_wait_s), "ai": lambda: ph_ai(rep, st)}[a.phase]()
    finally:
        if st["restore"]:
            restore_om(om_admin(), st)
    rows = [r for r in rep.rows if r["git_sha"] == rep.sha]  # kết quả của bản triển khai khác không được cộng chung
    tally = {k: sum(r["status"] == k for r in rows) for k in ("PASS", "FAIL", "PARTIAL", "BLOCKED")}
    print("TỔNG", rep.sha, json.dumps(tally), "·", RESULT)
    return 1 if tally["FAIL"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
