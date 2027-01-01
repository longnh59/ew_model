"""SP-29: test case, profile, lineage và trạng thái job do OpenMetadata và Airflow tự chạy. Gọi từ sp29_om_real.sh.

Mọi kết quả sinh ra từ lượt chạy thật: ETL chạy bằng REST API của Airflow; ingestion, profiler và test suite khai báo,
triển khai và chạy bằng REST API của OpenMetadata. Chương trình không ghi kết quả test, profile hay lineage.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import secrets
import sys
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog_spec as spec
import sp24_acceptance as a

SCHEMA, MARK, ETL_ROLE = "ew_qa_om", "SP-29 QA: dữ liệu tổng hợp, được phép xóa", "ew_qa_etl"
FQN = f"{a.DB_FQN}.{SCHEMA}"
DIM_NOTE = "Dữ liệu có đến đúng hạn hay không (SP-29)"
PIPE_SVC, AF_CONN, DAGS = "ew_qa_airflow", "ew_qa_om_pg", ("ew_qa_card_source", "ew_qa_card_etl")
WAIT_S = int(os.environ.get("SP29_WAIT_S", "900"))
TXN = "txn_id varchar(20), observed_for date, card_id varchar(10), merchant_id varchar(10)"
TABLES = {
    "src_merchant": "merchant_id varchar(10), merchant_name varchar(60), category varchar(20), country varchar(2), updated_at timestamptz",
    "src_card_txn": f"{TXN}, amount numeric(18,2), status varchar(20), event_time timestamp, updated_at timestamptz",
    "stg_card_txn": f"{TXN}, amount numeric(18,2), status varchar(20), event_time timestamp, updated_at timestamptz",
    "core_card_txn": f"{TXN}, category varchar(20), amount numeric(18,2), status varchar(20), updated_at timestamptz",
    "mart_card_daily": "observed_for date, category varchar(20), txn_count integer, total_amount numeric(20,2), updated_at timestamptz",
    "mart_merchant_risk": "observed_for date, merchant_id varchar(10), txn_count integer, declined_count integer, declined_rate numeric(9,4), updated_at timestamptz",
}


def fresh(table: str) -> tuple[str, str, str, str, dict[str, Any], str]:
    sql = (f"SELECT max(observed_for) FROM {SCHEMA}.{table} HAVING coalesce(max(observed_for), DATE '1900-01-01') < (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date - 1")
    return (table, "", "tableCustomSQLQuery", f"Dữ liệu {table} đến đúng hạn", {"sqlExpression": sql, "strategy": "ROWS", "threshold": "0"}, "Timeliness")


# bảng, cột, loại test, tên hiển thị, tham số, nhóm chất lượng (bỏ trống thì theo loại test)
CASES = [
    ("src_merchant", "merchant_id", "columnValuesToBeUnique", "Mã đơn vị không trùng", {}, ""),
    ("src_merchant", "merchant_id", "columnValuesToMatchRegex", "Mã đơn vị đúng dạng Mxxx", {"regex": "^M[0-9]{3}$"}, ""),
    ("src_card_txn", "", "tableRowCountToBeBetween", "Bảng nguồn có dữ liệu", {"minValue": "1000"}, ""),
    ("src_card_txn", "card_id", "columnValuesToBeNotNull", "Mã thẻ không trống", {}, ""),
    ("src_card_txn", "txn_id", "columnValuesToBeUnique", "Mã giao dịch không trùng", {}, ""),
    ("src_card_txn", "amount", "columnValuesToBeBetween", "Số tiền không âm", {"minValue": "0"}, ""),
    ("src_card_txn", "status", "columnValuesToBeInSet", "Trạng thái trong danh mục", {"allowedValues": '["APPROVED","DECLINED"]'}, ""),
    ("stg_card_txn", "txn_id", "columnValuesToBeUnique", "Mã giao dịch không trùng", {}, ""),
    ("core_card_txn", "category", "columnValuesToBeNotNull", "Ngành hàng không trống", {}, ""),
    ("mart_merchant_risk", "declined_rate", "columnValuesToBeBetween", "Tỷ lệ từ chối từ 0 đến 1", {"minValue": "0", "maxValue": "1"}, ""),
    ("mart_card_daily", "total_amount", "columnValueMinToBeBetween", "Doanh số ngày không âm", {"minValueForMinInCol": "0"}, ""),
    *(fresh(t) for t in ("src_card_txn", "stg_card_txn", "core_card_txn", "mart_card_daily")),
]
q = lambda s: urllib.parse.quote(s, safe="")


def slug(case: tuple[Any, ...]) -> str:
    return "ew_qa_" + "_".join(x for x in (case[0], case[1], "fresh" if case[5] else case[2]) if x)


def prepare(pw: str) -> None:
    from psycopg import sql
    with a.pg() as con, con.cursor() as cur:
        cur.execute("SELECT COALESCE(obj_description(oid,'pg_namespace'),'') FROM pg_namespace WHERE nspname=%s", (SCHEMA,))
        row = cur.fetchone()
        if row and row[0] != MARK:
            raise SystemExit(f"Schema {SCHEMA} đã có và không do chương trình này tạo. Dừng, không ghi gì.")
        cur.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        cur.execute(f"COMMENT ON SCHEMA {SCHEMA} IS '{MARK}'")
        for t, cols in TABLES.items():
            cur.execute(f"CREATE TABLE IF NOT EXISTS {SCHEMA}.{t}({cols})")
        cur.execute("TRUNCATE " + ", ".join(f"{SCHEMA}.{t}" for t in TABLES))  # chạy lại start là làm lại từ đầu
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (ETL_ROLE,))
        verb = "ALTER" if cur.fetchone() else "CREATE"
        cur.execute(sql.SQL(verb + " ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(ETL_ROLE), sql.Literal(pw)))
        ro = os.environ.get("DEMO_PG_RO_USER", "dwh_ro")
        for role in (ETL_ROLE, ro):
            cur.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(SCHEMA), sql.Identifier(role)))
        cur.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(sql.Identifier(SCHEMA), sql.Identifier(ro)))
        for t in TABLES:  # chủ bảng mới chạy được ANALYZE
            cur.execute(sql.SQL("ALTER TABLE {}.{} OWNER TO {}").format(sql.Identifier(SCHEMA), sql.Identifier(t), sql.Identifier(ETL_ROLE)))
    print(f"Schema {SCHEMA}: {len(TABLES)} bảng, tài khoản {ETL_ROLE} chỉ có quyền trong schema này.")


class Airflow:
    def __init__(self) -> None:
        self.url, self.token = os.environ["AIRFLOW_URL"].rstrip("/"), ""
        self.token = self.req("POST", "/auth/token", {"username": os.environ["AIRFLOW_USERNAME"], "password": os.environ["AIRFLOW_PASSWORD"]})["access_token"]

    def req(self, method: str, path: str, body: Any = None) -> dict[str, Any]:
        r = urllib.request.Request(self.url + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                   headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {self.token}"} if self.token else {})})
        with urllib.request.urlopen(r, timeout=30) as resp:
            return json.loads(resp.read() or b"{}")

    def delete(self, path: str) -> None:
        try:
            self.req("DELETE", path)
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise

    def connect(self, pw: str) -> None:
        self.delete(f"/api/v2/connections/{AF_CONN}")
        self.req("POST", "/api/v2/connections", {"connection_id": AF_CONN, "conn_type": "postgres", "host": os.environ["DEMO_PG_HOST"], "port": int(os.environ["DEMO_PG_PORT"]),
                                                   "schema": os.environ["DEMO_PG_DB"], "login": ETL_ROLE, "password": pw, "description": MARK})

    def wait_dags(self) -> None:
        print("Chờ Airflow nhận hai job mới (Airflow quét thư mục job 5 phút một lần).", flush=True)
        for _ in range(80):
            try:
                for d in DAGS:
                    self.req("PATCH", f"/api/v2/dags/{d}", {"is_paused": False})
                return
            except urllib.error.HTTPError as exc:
                if exc.code != 404:
                    raise
            time.sleep(5)
        raise SystemExit("Airflow chưa nhận job sau 400 giây. Xem mục Import Errors trong Airflow.")

    def run(self, dag: str, first: int, last: int, expect: str = "success", **conf: Any) -> None:
        """Chạy các kỳ từ `first` đến `last` ngày trước, chờ xong và so với kết quả mong đợi."""
        today = datetime.now(timezone(timedelta(hours=7))).date()
        conf = {"start": str(today - timedelta(days=first)), "end": str(today - timedelta(days=last)), **conf}
        rid = self.req("POST", f"/api/v2/dags/{dag}/dagRuns", {"logical_date": datetime.now(timezone.utc).isoformat(), "conf": conf})["dag_run_id"]
        state = ""
        for _ in range(150):
            state = self.req("GET", f"/api/v2/dags/{dag}/dagRuns/{urllib.parse.quote(rid, safe='')}")["state"]
            if state in ("success", "failed"):
                break
            time.sleep(2)
        print(f"Job {dag} kỳ {conf['start']} đến {conf['end']}: {state}", flush=True)
        if state != expect:
            raise SystemExit(f"Kết quả mong đợi là {expect}. Xem log của job trong Airflow.")


def run_pipeline(om, name: str, kind: str, service: dict[str, str], config: dict[str, Any]) -> tuple[str, str]:
    """Khai báo, đẩy sang Airflow, chạy và chờ kết quả một ingestion pipeline."""
    try:
        obj = om.req("PUT", "/services/ingestionPipelines", {"name": name, "displayName": name, "pipelineType": kind, "service": service,
                                                               "sourceConfig": {"config": config}, "airflowConfig": {"startDate": "2026-12-01T00:00:00Z"}})
        om.req("POST", f"/services/ingestionPipelines/deploy/{obj['id']}")
        began, last = int(time.time() * 1000) - 5000, ""
        for _ in range(12):  # Airflow cần vài giây để nạp DAG vừa đẩy sang
            try:
                om.req("POST", f"/services/ingestionPipelines/trigger/{obj['id']}")
                break
            except urllib.error.HTTPError as exc:
                last = f"HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}"
                time.sleep(5)
        else:
            return "KHÔNG CHẠY", last
        while time.time() * 1000 - began < WAIT_S * 1000:
            time.sleep(5)
            runs = om.req("GET", f"/services/ingestionPipelines/{q(obj['fullyQualifiedName'])}/pipelineStatus?startTs={began}&endTs={int(time.time() * 1000) + 60000}").get("data") or []
            done = [r for r in runs if r.get("pipelineState") in ("success", "failed", "partialSuccess")]
            if done:
                steps = [f"{s.get('name')}: {s.get('records') or 0} bản ghi, {s.get('errors') or 0} lỗi" + (f" ({(s.get('failures') or [{}])[0].get('error', '')[:200]})" if s.get("failures") else "") for s in done[0].get("status") or []]
                return done[0]["pipelineState"], "; ".join(steps)
        return "QUÁ GIỜ", f"chưa xong sau {WAIT_S} giây"
    except urllib.error.HTTPError as exc:
        return "LỖI", f"HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:300]}"
    except (urllib.error.URLError, TimeoutError) as exc:
        return "LỖI", f"OpenMetadata không trả lời: {exc}"


def report(rows: list[tuple[str, tuple[str, str]]]) -> None:
    for name, (state, detail) in rows:
        print(f"{state:15} {name:34} {detail[:400]}", flush=True)
    if any(s != "success" for _, (s, _) in rows):
        raise SystemExit("Có pipeline chưa đạt. Xem log tại OpenMetadata > Settings > Services > Agents.")


def publish(om) -> None:
    svc = om.req("GET", f"/services/databaseServices/name/{q(spec.PG_SERVICE)}")
    only = {"includes": [f"^{SCHEMA}$"]}
    report([("metadata", run_pipeline(om, "ew_qa_om_metadata", "metadata", {"id": svc["id"], "type": "databaseService"},
                                       {"type": "DatabaseMetadata", "schemaFilterPattern": only, "markDeletedTables": False, "markDeletedStoredProcedures": False, "includeStoredProcedures": False, "includeTags": False}))])
    team = {"id": om.req("GET", f"/teams/name/{a.TEAM}")["id"], "type": "team"}
    for t in TABLES:
        cur = om.req("GET", f"/tables/name/{q(f'{FQN}.{t}')}?fields=owners,domains")
        ops = [{"op": "add", "path": "/owners", "value": [team]}] if not cur.get("owners") else []
        if not cur.get("domains"):
            dom = om.req("GET", "/domains/name/Banking")
            ops.append({"op": "add", "path": "/domains", "value": [{"id": dom["id"], "type": "domain"}]})
        if ops:
            om.req("PATCH", f"/tables/{cur['id']}", ops, content_type="application/json-patch+json")
    for t in sorted({c[0] for c in CASES}):
        if om.safe_get(f"/dataQuality/testSuites/name/{q(f'{FQN}.{t}.testSuite')}") is None:
            om.req("POST", "/dataQuality/testSuites/basic", {"name": f"{FQN}.{t}.testSuite", "basicEntityReference": f"{FQN}.{t}"})
    if om.safe_get("/dataQuality/dimensions/name/Timeliness") is None:  # PUT của OpenMetadata 2.1.2 báo 404 khi chiều chưa có
        om.req("POST", "/dataQuality/dimensions", {"name": "Timeliness", "displayName": "Timeliness", "description": DIM_NOTE})
    for c in CASES:
        table, col, definition, title, params, dim = c
        ok, _, err = om.safe_put("/dataQuality/testCases", {
            "name": slug(c), "displayName": title, "testDefinition": definition, "description": MARK,
            "entityLink": f"<#E::table::{FQN}.{table}" + (f"::columns::{col}" if col else "") + ">", "computePassedFailedRowCount": bool(col),
            "parameterValues": [{"name": k, "value": v} for k, v in params.items()], **({"dataQualityDimension": dim} if dim else {})})
        if not ok:
            raise SystemExit(f"Chưa khai báo được test case {slug(c)}: {err}")
    print(f"Đã khai báo {len(CASES)} test case trên {len({c[0] for c in CASES})} bảng.")


def measure(om) -> None:
    ok, psvc, err = om.safe_put("/services/pipelineServices", {"name": PIPE_SVC, "serviceType": "Airflow", "description": MARK, "connection": {
        "config": {"type": "Airflow", "hostPort": os.environ["AIRFLOW_URL"], "numberOfStatus": 10, "connection": {"type": "Backend"}}}})
    if not ok:
        raise SystemExit(f"Chưa khai báo được service {PIPE_SVC}: {err}")
    svc = om.req("GET", f"/services/databaseServices/name/{q(spec.PG_SERVICE)}")
    jobs: dict[str, tuple[Any, ...]] = {
        "profiler": ("ew_qa_om_profiler", "profiler", {"id": svc["id"], "type": "databaseService"}, {"type": "Profiler", "schemaFilterPattern": {"includes": [f"^{SCHEMA}$"]}}),
        "airflow": ("ew_qa_airflow_metadata", "metadata", {"id": psvc["id"], "type": "pipelineService"},
                    {"type": "PipelineMetadata", "pipelineFilterPattern": {"includes": ["^ew_qa_card_.*"]}, "markDeletedPipelines": False, "includeTags": False, "includeOwners": False,
                     "statusLookbackDays": 7, "lineageInformation": {"dbServiceNames": [spec.PG_SERVICE]}}),
    }
    for t in sorted({c[0] for c in CASES}):
        suite = om.req("GET", f"/dataQuality/testSuites/name/{q(f'{FQN}.{t}.testSuite')}")
        jobs[f"test {t}"] = (f"ew_qa_om_test_{t}", "TestSuite", {"id": suite["id"], "type": "testSuite"}, {"type": "TestSuite", "entityFullyQualifiedName": f"{FQN}.{t}"})
    with ThreadPoolExecutor(2) as pool:
        rows = list(zip(jobs, pool.map(lambda j: run_pipeline(om, *j), jobs.values())))
    show(om)
    report(rows)


def show(om) -> None:
    print("\nKết quả trong OpenMetadata")
    for c in CASES:
        link = f"{FQN}.{c[0]}" + (f".{c[1]}" if c[1] else "") + f".{slug(c)}"
        res = (om.safe_get(f"/dataQuality/testCases/name/{q(link)}?fields=testCaseResult") or {}).get("testCaseResult") or {}
        print(f"  {res.get('testCaseStatus') or 'chưa có':9} {c[0]:20} {c[3]:42} {str(res.get('result') or '')[:90]}")
    for t in TABLES:
        prof = (om.safe_get(f"/tables/{q(f'{FQN}.{t}')}/tableProfile/latest") or {}).get("profile") or {}
        lin = om.safe_get(f"/lineage/table/name/{q(f'{FQN}.{t}')}?upstreamDepth=1&downstreamDepth=1") or {}
        print(f"  profile {t:20} {prof.get('rowCount', 'chưa có')} dòng, {len(lin.get('upstreamEdges') or [])} upstream, {len(lin.get('downstreamEdges') or [])} downstream")
    for p in DAGS:
        st = (om.safe_get(f"/pipelines/name/{q(f'{PIPE_SVC}.{p}')}?fields=pipelineStatus") or {}).get("pipelineStatus") or {}
        print(f"  job     {p:20} {st.get('executionStatus', 'chưa có')} " + ", ".join(f"{x['name']}={x['executionStatus']}" for x in st.get("taskStatus") or []))
    print()


def clean(om) -> None:
    for path, name in ((f"/services/pipelineServices/name/{q(PIPE_SVC)}?recursive=true&hardDelete=true", PIPE_SVC),
                       *((f"/services/ingestionPipelines/name/{q(f)}?hardDelete=true", f) for f in
                         [f"{spec.PG_SERVICE}.{n}" for n in ("ew_qa_om_metadata", "ew_qa_om_profiler")] + [f"{FQN}.{t}.testSuite.ew_qa_om_test_{t}" for t in sorted({c[0] for c in CASES})]),
                       (f"/databaseSchemas/name/{q(FQN)}?recursive=true&hardDelete=true", FQN)):
        try:
            om.req("DELETE", path)
            print("Đã xóa trong OpenMetadata:", name)
        except urllib.error.HTTPError as exc:
            print(f"Bỏ qua {name}: HTTP {exc.code}")
    dim = om.safe_get("/dataQuality/dimensions/name/Timeliness") or {}
    if dim.get("description") == DIM_NOTE:
        om.req("DELETE", f"/dataQuality/dimensions/{dim['id']}?hardDelete=true")
        print("Đã xóa nhóm chất lượng Timeliness")
    with a.pg() as con, con.cursor() as cur:
        cur.execute("SELECT COALESCE(obj_description(oid,'pg_namespace'),'') FROM pg_namespace WHERE nspname=%s", (SCHEMA,))
        if (cur.fetchone() or [""])[0] == MARK:
            cur.execute(f"DROP SCHEMA {SCHEMA} CASCADE")
            cur.execute(f"DROP ROLE IF EXISTS {ETL_ROLE}")
            print(f"Đã xóa schema {SCHEMA} và tài khoản {ETL_ROLE}")


def main() -> int:
    phase, om = sys.argv[1], a.om_admin()
    om.timeout_s = 120.0  # triển khai pipeline chờ Airflow biên dịch job
    if phase == "show":
        show(om)
        return 0
    af = Airflow()
    if phase == "clean":
        for d in DAGS:
            af.delete(f"/api/v2/dags/{d}")
        af.delete(f"/api/v2/connections/{AF_CONN}")
        clean(om)
        return 0
    if phase == "start":
        pw = secrets.token_hex(24)
        prepare(pw)
        af.connect(pw)
        publish(om)
        af.wait_dags()
        af.run("ew_qa_card_source", 14, 2)
        af.run("ew_qa_card_source", 3, 3, defects=True)
        af.run("ew_qa_card_etl", 14, 2)
        af.run("ew_qa_card_etl", 1, 1, expect="failed")  # nguồn chưa giao kỳ hôm qua
    else:
        af.run("ew_qa_card_source", 3, 1)
        af.run("ew_qa_card_etl", 3, 1)
    measure(om)
    print("Xong. Mở Early Warning, vào Quản trị > OpenMetadata, bấm đồng bộ.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
