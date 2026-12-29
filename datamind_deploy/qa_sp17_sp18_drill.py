"""Committed 10-Role Independent QA Drill for SP-17, SP-18 & SP-18.1 (F-96, F-97, F-98).

Re-run directly from repository root:
    python datamind_deploy/qa_sp17_sp18_drill.py

Key guarantees:
- Fresh isolated SQLite workspace + fresh SQLite source database (NO writes to production sources).
- Uses real `create_isolated_derived_partition_job` for F-97 — the QA harness NEVER mutates
  the target derived table in place of the registered agent job.
- Separate HTTP sessions per role (10 roles mapped to available demo identities + explicit
  unauthenticated/revoked/cross-domain checks).
- Strictly honest PASS / FAIL / BLOCKED / NOT_RUN reporting (local PG16 live & commercial
  Live LLM are honestly recorded as BLOCKED when environment/credentials are absent).
"""
from __future__ import annotations

from contextlib import closing
import csv
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import importlib.util
from pathlib import Path
import random
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from om_spm05_service import SPM05OperatorService
import om_workspace_server as web_srv
import sp18_ai_plans_and_executor as sp18_mod

TZ_VN = timezone(timedelta(hours=7))


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def http_json(base: str, method: str, path: str, token: str | None = None, body: dict | None = None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(f"{base}{path}", data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw else {}), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            return exc.code, json.loads(raw), dict(exc.headers)
        except Exception:
            return exc.code, {"raw": raw}, dict(exc.headers)


def start_om_fixture():
    pages = [
        {
            "data": [
                {
                    "id": "qa-om-bank-1",
                    "name": "orders",
                    "fullyQualifiedName": "qa_pg_svc.qa_bank_db.sales.orders",
                    "service": {"name": "qa_pg_svc", "type": "Postgres", "connection": {"password": "FIXTURE_SECRET_MUST_DROP"}},
                    "database": {"name": "qa_bank_db"},
                    "databaseSchema": {"name": "sales"},
                    "domain": {"name": "banking"},
                    "owners": [{"name": "usr_de_bank"}],
                    "columns": [{"name": "tx_id", "dataType": "BIGINT"}, {"name": "customer_email", "dataType": "VARCHAR"}],
                }
            ],
            "paging": {"after": "1"},
        },
        {
            "data": [
                {
                    "id": "qa-om-tel-1",
                    "name": "cdr_events",
                    "fullyQualifiedName": "qa_ch_svc.qa_tel_db.raw.cdr_events",
                    "service": {"name": "qa_ch_svc", "type": "ClickHouse"},
                    "database": {"name": "qa_tel_db"},
                    "databaseSchema": {"name": "raw"},
                    "domain": {"name": "telecom"},
                    "owners": [{"name": "usr_de_tel"}],
                    "columns": [{"name": "cdr_id", "dataType": "BIGINT"}],
                }
            ],
            "paging": {},
        },
    ]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            u = urllib.parse.urlsplit(self.path)
            qs = urllib.parse.parse_qs(u.query)
            if u.path == "/api/v1/system/version":
                body = {"version": "1.5.0"}
            elif u.path == "/api/v1/tables":
                after = (qs.get("after") or [""])[0]
                idx = int(after) if after.isdigit() else 0
                body = pages[idx] if idx < len(pages) else {"data": [], "paging": {}}
            else:
                body = {"data": [], "paging": {}}
            raw = json.dumps(body).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv, th


def build_sqlite_fixture(src_db: Path, derived_db: Path, fault_date: str):
    """Build fresh SQLite clean feed + broken derived partition (12/50 = 24% NULL)."""
    clean_tbl = "clean_orders_feed"
    target_tbl = "orders_derived_daily"
    base_dt = datetime.strptime(fault_date, "%Y-%m-%d").date()
    with closing(sqlite3.connect(src_db)) as con:
        con.execute(f"CREATE TABLE {clean_tbl} (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_email TEXT, observed_for TEXT, updated_at TEXT)")
        con.execute(f"CREATE TABLE {target_tbl} (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_email TEXT, observed_for TEXT, updated_at TEXT)")
        for off in range(14, 0, -1):
            d = (base_dt - timedelta(days=off)).strftime("%Y-%m-%d")
            null_cnt = off % 3  # Realistic 0..2 nulls out of 50 (0..4%)
            for i in range(50):
                email = None if i < null_cnt else f"u{off}_{i}@example.invalid"
                con.execute(f"INSERT INTO {clean_tbl}(customer_email, observed_for, updated_at) VALUES(?,?,?)", (email, d, f"{d}T06:00:00+07:00"))
                con.execute(f"INSERT INTO {target_tbl}(customer_email, observed_for, updated_at) VALUES(?,?,?)", (email, d, f"{d}T06:00:00+07:00"))
        for i in range(50):
            con.execute(f"INSERT INTO {clean_tbl}(customer_email, observed_for, updated_at) VALUES(?,?,?)", (f"clean_{i}@example.invalid", fault_date, f"{fault_date}T06:00:00+07:00"))
            bad_email = None if i < 12 else f"ok_{i}@example.invalid"
            con.execute(f"INSERT INTO {target_tbl}(customer_email, observed_for, updated_at) VALUES(?,?,?)", (bad_email, fault_date, f"{fault_date}T06:05:00+07:00"))
        con.commit()
    with closing(sqlite3.connect(derived_db)) as con:
        con.execute(f"CREATE TABLE {target_tbl} (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_email TEXT, observed_for TEXT, updated_at TEXT)")
        con.commit()
    return clean_tbl, target_tbl


def run_drill(write_reports: bool = True) -> dict:
    run_id = f"QA-SP18-1-{random.randint(100000, 999999)}"
    fault_date = "2026-12-25"
    cases: list[dict] = []
    handoffs: list[dict] = []

    def add_case(cid: str, scenario: str, role: str, status: str, expected: str, actual: str, evidence: str):
        cases.append({
            "case_id": cid,
            "scenario": scenario,
            "role": role,
            "status": status,
            "expected": expected,
            "actual": actual,
            "evidence": evidence,
        })

    def add_handoff(frm: str, to: str, artifact: str, note: str):
        handoffs.append({
            "ts": now_utc(),
            "run_id": run_id,
            "from_role": frm,
            "to_role": to,
            "artifact": artifact,
            "note": note,
        })

    om_srv, om_th = start_om_fixture()
    om_base = f"http://127.0.0.1:{om_srv.server_port}"

    with tempfile.TemporaryDirectory(prefix="qa_sp18_1_") as tmp_s:
        tmp = Path(tmp_s)
        ws_db = tmp / "spm05_qa.db"
        src_db = tmp / "src_qa.db"
        derived_db = tmp / "derived_qa.db"
        clean_tbl, target_tbl = build_sqlite_fixture(src_db, derived_db, fault_date)

        # Start Server Instance 1
        svc = SPM05OperatorService(db_path=str(ws_db), om_base_url=om_base)
        httpd = web_srv.create_server("127.0.0.1", 0, ui_mode="spm05", spm05_service=svc)
        srv_th = threading.Thread(target=httpd.serve_forever, daemon=True)
        srv_th.start()
        base = f"http://127.0.0.1:{httpd.server_port}"

        try:
            # Role 1: Platform / Security Lead -> system_info & unauthenticated check
            c_h, h_body, _ = http_json(base, "GET", "/healthz")
            si = h_body.get("system_info") or {}
            ok_sys = c_h == 200 and si.get("app_version") == "SP-18.3" and si.get("runtime_mode") == "DEMO" and si.get("git_sha")
            add_case("QA-SYS-01", "SystemInfo", "R01_PlatformSecurity", "PASS" if ok_sys else "FAIL",
                     "SP-18.3 + DEMO + branch + sha", f"{c_h} {si}", "GET /healthz")

            c_unauth, _, _ = http_json(base, "GET", "/api/v2/bootstrap", token=None)
            add_case("QA-SEC-01", "Unauthenticated", "R01_PlatformSecurity", "PASS" if c_unauth == 401 else "FAIL",
                     "HTTP 401", f"HTTP {c_unauth}", "GET /api/v2/bootstrap no token")

            # Role 2: Administrator -> SP-17 SQLite register + OM catalog browse / preview / commit (loopback fixture) + secret drop
            svc.om_base_url = om_base
            svc.config_store.update_section(
                "openmetadata_connection",
                {**svc.config_store.get_section("openmetadata_connection")["value"], "base_url": om_base},
                actor_id="usr_admin_sys", reason="QA loopback OM fixture",
            )
            c_reg, b_reg, _ = http_json(base, "POST", "/api/v2/config/databases", token="sess-admin-sys", body={
                "db_type": "sqlite", "name": "QA Fresh SQLite", "path": str(src_db), "read_only": True,
            })
            conn_id = (b_reg.get("connection") or {}).get("conn_id")
            add_case("QA-A-02", "SP17_SQLite_Register", "R02_Admin", "PASS" if (c_reg == 201 and conn_id) else "FAIL",
                     "201 + conn_id", f"{c_reg} {conn_id}", "POST /api/v2/config/databases")

            c_cat, b_cat, _ = http_json(base, "GET", "/api/v2/sources/om-catalog?level=table&page=1&page_size=10", token="sess-admin-sys")
            bank_items = [x for x in (b_cat.get("items") or []) if x.get("domain") == "banking"]
            ent_imp = {**bank_items[0], "physical_table": target_tbl} if bank_items else None
            no_secret = "FIXTURE_SECRET_MUST_DROP" not in json.dumps(b_cat)
            if ent_imp and conn_id:
                c_prev, b_prev, _ = http_json(base, "POST", "/api/v2/sources/om-import/preview", token="sess-admin-sys",
                                              body={"conn_id": conn_id, "entities": [ent_imp]})
                c_imp, b_imp, _ = http_json(base, "POST", "/api/v2/sources/om-import/commit", token="sess-admin-sys", body={
                    "conn_id": conn_id, "entities": [ent_imp],
                    "expected_versions": b_prev.get("expected_versions") or {}, "confirmed": True,
                })
                imp_cnt = ((b_imp.get("summary") or {}).get("imported_count"))
            else:
                c_prev, c_imp, imp_cnt = 0, 0, 0
            add_case("QA-A-01", "SP17_OM_Import", "R02_Admin",
                     "PASS" if (c_cat == 200 and c_prev == 200 and c_imp == 200 and imp_cnt == 1 and no_secret) else "FAIL",
                     "catalog 200 + preview 200 + commit 200 (1) + secrets dropped",
                     f"cat={c_cat}, prev={c_prev}, commit={c_imp}, imported={imp_cnt}, secret_dropped={no_secret}",
                     f"items={len(b_cat.get('items') or [])}")
            add_handoff("R02_Admin", "R03_DataEngineer", conn_id or "", "Registered isolated read-only SQLite source & OM mapping")

            # Role 3: Data Engineer -> Monitor + 14 clean runs + 1 fault run -> runtime incident
            c_mon, b_mon, _ = http_json(base, "POST", "/api/v2/monitors", token="sess-admin-sys", body={
                "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01", "name_vi": "QA SP18.1 NULL Monitor",
                "conn_id": conn_id, "table_name": target_tbl, "column_name": "customer_email",
                "partition_col": "observed_for", "watermark_col": "updated_at",
                "available_metrics": ["null_rate"], "mode": "ACTIVE",
            })
            mon_id = (b_mon.get("monitor") or {}).get("monitor_id") or b_mon.get("monitor_id")
            base_dt = datetime.strptime(fault_date, "%Y-%m-%d").date()
            for off in range(14, 0, -1):
                d = (base_dt - timedelta(days=off)).strftime("%Y-%m-%d")
                svc.run_single_monitor("sess-admin-sys", mon_id, observed_for=d, force_rerun=True)
            res_f = svc.run_single_monitor("sess-admin-sys", mon_id, observed_for=fault_date, force_rerun=True)
            rt_inc_id = res_f.get("incident_id")
            add_case("QA-B-01", "RealSQLiteIncident", "R03_DataEngineer", "PASS" if rt_inc_id else "FAIL",
                     "Runtime incident from 14 baseline + 12/50 NULL", f"incident_id={rt_inc_id}", f"monitor={mon_id}")

            # Role 4: Read-only Manager & Cross-Domain RBAC Lead
            c_vw_w, _, _ = http_json(base, "POST", "/api/v2/config/databases", token="sess-mgr-exec",
                                     body={"db_type": "sqlite", "name": "Denied", "path": str(src_db)})
            c_tel_inc, _, _ = http_json(base, "GET", f"/api/v2/incidents/{rt_inc_id}", token="sess-de-tel")
            add_case("QA-RBAC-01", "ReadOnlyAndCrossDomainDeny", "R04_ReadOnlyAndCrossDomain",
                     "PASS" if (c_vw_w == 403 and c_tel_inc == 403) else "FAIL",
                     "403 / 403", f"mgr_write={c_vw_w}, cross_domain={c_tel_inc}", "RBAC negative checks")

            # Role 5: AI Integrity Auditor (8 Principles check!)
            c_ai, b_ai, _ = http_json(base, "POST", f"/api/v2/incidents/{rt_inc_id}/ai-diagnose", token="sess-de-bank",
                                      body={"prompt_text": "Phân tích sự cố này"})
            c_se, b_se, _ = http_json(base, "GET", f"/api/v2/incidents/{rt_inc_id}/system-evidence", token="sess-de-bank")
            facts = b_se.get("observed_facts") or []
            fact_keys = [(f["evidence_id"], f["text"]) for f in facts]
            no_dup_ev = len(fact_keys) == len(set(fact_keys))
            ai_ok = c_ai == 412 and b_ai.get("error_code") == "AI_NOT_CONFIGURED" and "advice" not in b_ai and no_dup_ev
            add_case("QA-AI-01", "NoFakeAIAndNoDupEvidence", "R05_AIAuditor", "PASS" if ai_ok else "FAIL",
                     "412 AI_NOT_CONFIGURED + no dup evidence", f"http={c_ai}, code={b_ai.get('error_code')}, no_dup={no_dup_ev}",
                     f"facts={len(facts)}")

            # Role 6: Data Steward & Owner -> F-96 (V1 approve -> enqueue -> edit V2 DRAFT -> BLOCKED!)
            f96_calls = {"v1": 0, "v2": 0}
            svc.sp18_plans.register_isolated_job("JOB_QA_V1", description_vi="QA V1", handler=lambda _c: (f96_calls.__setitem__("v1", f96_calls["v1"] + 1) or {"ok": True}), enabled=True)
            svc.sp18_plans.register_isolated_job("JOB_QA_V2", description_vi="QA V2", handler=lambda _c: (f96_calls.__setitem__("v2", f96_calls["v2"] + 1) or {"ok": True}), enabled=True)
            c_p1, b_p1, _ = http_json(base, "POST", f"/api/v2/incidents/{rt_inc_id}/plans", token="sess-de-bank", body={
                "title": "QA F-96 Plan V1",
                "steps": [{"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_QA_V1", "partition_date": fault_date}, "label": "V1"}],
                "rollback_plan": "Restore", "submit_for_approval": True,
            })
            pid96 = b_p1["plan_id"]
            http_json(base, "POST", f"/api/v2/plans/{pid96}/transition", token="sess-own-bank", body={"action": "approve", "expected_version": 1, "reason": "OK"})
            c_enq, b_enq, _ = http_json(base, "POST", f"/api/v2/plans/{pid96}/execute", token="sess-ops-core",
                                        body={"confirm_execution": True, "run_immediately": False})
            run96 = b_enq["run"]["run_id"]
            http_json(base, "PATCH", f"/api/v2/plans/{pid96}", token="sess-de-bank", body={
                "expected_version": 1,
                "steps": [{"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_QA_V2", "partition_date": fault_date}, "label": "V2"}],
            })
            claimed96 = svc.sp18_plans.claim_next_run(worker_id="qa-worker-f96", target_run_id=run96)
            _, det96, _ = http_json(base, "GET", f"/api/v2/plans/{pid96}", token="sess-ops-core")
            st96 = det96["runs"][0]["status"]
            f96_ok = (c_enq == 202 and claimed96 is None and st96 == "BLOCKED" and f96_calls["v1"] == 0 and f96_calls["v2"] == 0)
            add_case("QA-F96-01", "StaleUnapprovedV2Blocked", "R06_OwnerAndApprover", "PASS" if f96_ok else "FAIL",
                     "BLOCKED + 0 side effects", f"claimed={claimed96}, status={st96}, calls={f96_calls}", pid96)
            add_handoff("R06_OwnerAndApprover", "R07_OpsCore", pid96, "Verified approval hash locks out unapproved V2 draft")

            # Role 7: Ops Core -> F-97 (Real isolated derived partition job rebuild + real remeasure — NO QA DB mutation!)
            with closing(sqlite3.connect(src_db)) as con:
                before_nulls = con.execute(f"SELECT COUNT(*) FROM {target_tbl} WHERE observed_for=? AND customer_email IS NULL", (fault_date,)).fetchone()[0]
            job_fn, job_rec, job_state = sp18_mod.create_isolated_derived_partition_job(
                source_db_path=src_db, target_db_path=src_db,
                source_table=clean_tbl, target_table=target_tbl,
                key_columns=("customer_email", "observed_for", "updated_at"),
            )
            svc.sp18_plans.register_isolated_job("JOB_QA_REBUILD_ISO", description_vi="Rebuild isolated partition", handler=job_fn, reconciler=job_rec, enabled=True)

            # Manual review step must wait at WAITING_MANUAL -> confirm-manual
            _, b_pm, _ = http_json(base, "POST", f"/api/v2/incidents/{rt_inc_id}/plans", token="sess-de-bank", body={
                "title": "QA F-97 Manual Gate", "steps": [{"label": "Chờ xác nhận thủ công"}],
                "rollback_plan": "Giữ nguyên", "submit_for_approval": True,
            })
            http_json(base, "POST", f"/api/v2/plans/{b_pm['plan_id']}/transition", token="sess-own-bank", body={"action": "approve", "expected_version": 1, "reason": "OK"})
            _, b_exm, _ = http_json(base, "POST", f"/api/v2/plans/{b_pm['plan_id']}/execute", token="sess-ops-core", body={"confirm_execution": True})
            m_run = b_exm["run"]
            m_step = m_run["steps_result"][0]["step_id"]
            c_cm, b_cm, _ = http_json(base, "POST", f"/api/v2/plan-runs/{m_run['run_id']}/confirm-manual", token="sess-ops-core",
                                      body={"step_id": m_step, "note": "QA confirmed"})
            man_ok = m_run["status"] == "WAITING_MANUAL" and c_cm == 200 and b_cm["run"]["status"] == "COMPLETED"
            add_case("QA-F97-01", "ManualStepConfirmation", "R07_OpsCore", "PASS" if man_ok else "FAIL",
                     "WAITING_MANUAL -> COMPLETED after confirm", f"before={m_run['status']}, after={(b_cm.get('run') or {}).get('status')}", m_run["run_id"])

            # Role 7 (F-99): manual_review -> remeasure_monitor_period PHẢI pause 0/2 và TỰ ĐỘNG resume sau confirm!
            _, b_p99, _ = http_json(base, "POST", f"/api/v2/incidents/{rt_inc_id}/plans", token="sess-de-bank", body={
                "title": "QA F-99 Manual Resume",
                "steps": [
                    {"tool_code": "manual_review", "label": "Xác nhận thủ công bước 1"},
                    {"tool_code": "remeasure_monitor_period", "params": {"observed_for": fault_date}, "label": "Đo lại tự động bước 2"},
                ],
                "rollback_plan": "Giữ nguyên", "submit_for_approval": True,
            })
            http_json(base, "POST", f"/api/v2/plans/{b_p99['plan_id']}/transition", token="sess-own-bank", body={"action": "approve", "expected_version": 1, "reason": "OK"})
            _, b_ex99, _ = http_json(base, "POST", f"/api/v2/plans/{b_p99['plan_id']}/execute", token="sess-ops-core", body={"confirm_execution": True})
            r99 = b_ex99["run"]
            c_cm99, b_cm99, _ = http_json(base, "POST", f"/api/v2/plan-runs/{r99['run_id']}/confirm-manual", token="sess-ops-core",
                                          body={"step_id": "S1", "note": "QA resume check"})
            r99_end = b_cm99.get("run") or {}
            f99_ok = (
                r99["status"] == "WAITING_MANUAL"
                and (r99.get("evidence") or {}).get("progress_text") == "0/2"
                and c_cm99 == 200
                and r99_end.get("status") == "FAILED"  # Still 12/50 NULL on fault_date!
                and len(r99_end.get("steps_result") or []) == 2
                and r99_end["steps_result"][0]["status"] == "MANUAL_CONFIRMED"
                and r99_end["steps_result"][1]["status"] == "FAILED"
                and bool((r99_end["steps_result"][1].get("evidence") or {}).get("evidence_id"))
            )
            add_case("QA-F99-01", "ManualToAutoResume", "R07_OpsCore", "PASS" if f99_ok else "FAIL",
                     "WAITING_MANUAL(0/2) -> resume S2 -> FAILED (real 12/50 NULL, new evidence_id)",
                     f"before={r99['status']}/{(r99.get('evidence') or {}).get('progress_text')}, after={r99_end.get('status')}/{(r99_end.get('evidence') or {}).get('progress_text')}",
                     r99["run_id"])

            # Role 7 (F-100): cross-period remeasure request MUST be rejected!
            _, b_p100, _ = http_json(base, "POST", f"/api/v2/incidents/{rt_inc_id}/plans", token="sess-de-bank", body={
                "title": "QA F-100 Cross Period",
                "steps": [{"tool_code": "remeasure_monitor_period", "params": {"observed_for": "2099-01-01"}, "label": "Wrong period"}],
                "rollback_plan": "Giữ nguyên", "submit_for_approval": True,
            })
            http_json(base, "POST", f"/api/v2/plans/{b_p100['plan_id']}/transition", token="sess-own-bank", body={"action": "approve", "expected_version": 1, "reason": "OK"})
            _, b_ex100, _ = http_json(base, "POST", f"/api/v2/plans/{b_p100['plan_id']}/execute", token="sess-ops-core", body={"confirm_execution": True})
            r100 = b_ex100["run"]
            f100_ok = (r100["status"] == "BLOCKED" and r100["steps_result"][0].get("error_code") == "CROSS_PERIOD_REMEASURE_REJECTED")
            add_case("QA-F100-01", "CrossPeriodRejection", "R07_OpsCore", "PASS" if f100_ok else "FAIL",
                     "BLOCKED + CROSS_PERIOD_REMEASURE_REJECTED",
                     f"status={r100['status']}, error_code={r100['steps_result'][0].get('error_code')}",
                     r100["run_id"])

            # Real registered isolated rebuild + real remeasure
            _, b_pj, _ = http_json(base, "POST", f"/api/v2/incidents/{rt_inc_id}/plans", token="sess-de-bank", body={
                "title": "QA F-97 Isolated Rebuild + Remeasure",
                "steps": [
                    {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_QA_REBUILD_ISO", "partition_date": fault_date}, "label": "Rebuild derived partition"},
                    {"tool_code": "remeasure_monitor_period", "params": {"observed_for": fault_date}, "label": "Remeasure"},
                ],
                "rollback_plan": "Restore snapshot", "submit_for_approval": True,
            })
            pid97 = b_pj["plan_id"]
            http_json(base, "POST", f"/api/v2/plans/{pid97}/transition", token="sess-own-bank", body={"action": "approve", "expected_version": 1, "reason": "OK"})
            _, b_exj, _ = http_json(base, "POST", f"/api/v2/plans/{pid97}/execute", token="sess-ops-core", body={"confirm_execution": True})
            with closing(sqlite3.connect(src_db)) as con:
                after_nulls = con.execute(f"SELECT COUNT(*) FROM {target_tbl} WHERE observed_for=? AND customer_email IS NULL", (fault_date,)).fetchone()[0]
            _, inc_after_j, _ = http_json(base, "GET", f"/api/v2/incidents/{rt_inc_id}", token="sess-de-bank")
            f97_ok = (
                before_nulls == 12 and after_nulls == 0
                and job_state["execution_count"] == 1
                and b_exj["run"]["status"] == "COMPLETED"
                and inc_after_j["incident"]["incident_status"] != "RESOLVED"  # No auto-close!
            )
            add_case("QA-F97-02", "RealIsolatedJobAndRemeasure", "R07_OpsCore", "PASS" if f97_ok else "FAIL",
                     "nulls 12->0, exec_count=1, COMPLETED, not auto-closed",
                     f"nulls={before_nulls}->{after_nulls}, exec_count={job_state['execution_count']}, status={b_exj['run']['status']}, inc={inc_after_j['incident']['incident_status']}",
                     b_exj["run"]["run_id"])

            # Role 8: Recovery & Evidence Lead -> F-98 (STALE_PRE_PLAN_EVIDENCE + DOWNSTREAM_UNRESOLVED)
            svc.set_demo_source_state("sess-de-bank", "INC-003", "fully_fixed_pass")
            http_json(base, "POST", "/api/v2/incidents/INC-003/remeasure", token="sess-de-bank", body={})
            _, b_p98, _ = http_json(base, "POST", "/api/v2/incidents/INC-003/plans", token="sess-de-bank", body={
                "title": "QA F-98 Post-PASS Plan",
                "steps": [{"tool_code": "remeasure_monitor_period", "label": "Remeasure"}],
                "rollback_plan": "Rollback", "submit_for_approval": True,
            })
            pid98 = b_p98["plan_id"]
            http_json(base, "POST", f"/api/v2/plans/{pid98}/transition", token="sess-own-bank", body={"action": "approve", "expected_version": 1, "reason": "OK"})
            http_json(base, "POST", f"/api/v2/plans/{pid98}/transition", token="sess-ops-core", body={"action": "simulate"})
            c_vs, b_vs, _ = http_json(base, "POST", f"/api/v2/plans/{pid98}/transition", token="sess-ops-core", body={"action": "verify"})
            time.sleep(0.03)
            http_json(base, "POST", "/api/v2/incidents/INC-003/remeasure", token="sess-de-bank", body={})
            c_vd, b_vd, _ = http_json(base, "POST", f"/api/v2/plans/{pid98}/transition", token="sess-ops-core", body={"action": "verify"})
            f98_ok = (c_vs == 400 and b_vs.get("error_code") == "STALE_PRE_PLAN_EVIDENCE"
                      and c_vd == 400 and b_vd.get("error_code") == "DOWNSTREAM_UNRESOLVED")
            add_case("QA-F98-01", "StalePassAndDownstreamGuard", "R08_RecoveryLead", "PASS" if f98_ok else "FAIL",
                     "STALE_PRE_PLAN_EVIDENCE then DOWNSTREAM_UNRESOLVED",
                     f"stale={c_vs}/{b_vs.get('error_code')}, dn={c_vd}/{b_vd.get('error_code')}", pid98)

            # Role 10 (inside live HTTP session): Dynamic LLM probe (NOT_CONFIGURED when 412 AI_NOT_CONFIGURED)
            c_conns, b_conns, _ = http_json(base, "GET", "/api/v2/me/ai-connections", token="sess-de-bank")
            c_llm, b_llm, _ = http_json(base, "POST", f"/api/v2/incidents/{rt_inc_id}/ai-diagnose", token="sess-de-bank",
                                        body={"prompt_text": "Kiểm tra trạng thái kết nối AI"})
            has_ai_conn = bool(c_conns == 200 and b_conns.get("has_active_connection"))
            if c_llm == 412 and b_llm.get("error_code") == "AI_NOT_CONFIGURED" and "advice" not in b_llm:
                llm_status, llm_actual = "NOT_CONFIGURED", f"HTTP 412 AI_NOT_CONFIGURED (active_connections={has_ai_conn}, no fake advice)"
            elif c_llm == 200 and b_llm.get("advice"):
                llm_status, llm_actual = "PASS", f"HTTP 200 provider responded (active_connections={has_ai_conn})"
            else:
                llm_status, llm_actual = "FAIL", f"Unexpected HTTP {c_llm} code={b_llm.get('error_code')}"
            add_case("QA-ENV-LLM", "LiveLLMProbe", "R10_ExternalEnvQA", llm_status,
                     "PASS if configured or NOT_CONFIGURED (HTTP 412, zero fake fallback)",
                     llm_actual, "GET /api/v2/me/ai-connections + POST /ai-diagnose")

            # Role 9: Persistence / Restart Auditor
            _, aud_res, _ = http_json(base, "GET", "/api/v2/governance", token="sess-admin-sys")
            audit_ok = len(aud_res.get("audit_log") or []) >= 5
            add_case("QA-AUD-01", "AuditTrailRecorded", "R09_PersistenceAudit", "PASS" if audit_ok else "FAIL",
                     ">= 5 audit entries", f"count={len(aud_res.get('audit_log') or [])}", "GET /api/v2/governance")
        finally:
            httpd.shutdown()
            httpd.server_close()
            srv_th.join(timeout=5)
            svc.close()

        # Re-open workspace after full restart
        svc2 = SPM05OperatorService(db_path=str(ws_db))
        try:
            runs96 = svc2.list_plan_runs("sess-ops-core", pid96)["runs"]
            runs97 = svc2.list_plan_runs("sess-ops-core", pid97)["runs"]
            rst_ok = runs96[0]["status"] == "BLOCKED" and runs97[0]["status"] == "COMPLETED"
            add_case("QA-RST-01", "RestartPersistence", "R09_PersistenceAudit", "PASS" if rst_ok else "FAIL",
                     "F-96 BLOCKED & F-97 COMPLETED persisted", f"f96={runs96[0]['status']}, f97={runs97[0]['status']}", str(ws_db.name))
        finally:
            svc2.close()

    # Role 10: Dynamic PostgreSQL 16 runtime probe (no hardcoded reason or status!)
    pg_driver = "psycopg2" if importlib.util.find_spec("psycopg2") else ("psycopg" if importlib.util.find_spec("psycopg") else None)
    pg_dsn = (os.environ.get("EW_PG16_TEST_DSN") or "").strip()
    if pg_driver and pg_dsn:
        try:
            drv_mod = __import__(pg_driver)
            with closing(drv_mod.connect(pg_dsn)) as pcon:
                with closing(pcon.cursor()) as pcur:
                    pcur.execute("SELECT version()")
                    pg_ver = str(pcur.fetchone()[0])
            add_case("QA-ENV-PG16", "LivePostgreSQL16Probe", "R10_ExternalEnvQA", "PASS",
                     "Live SELECT version() via real PG driver", pg_ver[:120], f"driver={pg_driver}")
        except Exception as exc:
            add_case("QA-ENV-PG16", "LivePostgreSQL16Probe", "R10_ExternalEnvQA", "FAIL",
                     "Live SELECT version() via real PG driver", f"{type(exc).__name__}: {str(exc)[:180]}", f"driver={pg_driver}")
    else:
        missing = []
        if not pg_driver:
            missing.append("no PG driver installed (psycopg2/psycopg)")
        if not pg_dsn:
            missing.append("EW_PG16_TEST_DSN not set")
        add_case("QA-ENV-PG16", "LivePostgreSQL16Probe", "R10_ExternalEnvQA", "BLOCKED",
                 "Live SELECT version() via real PG driver",
                 "Runtime probe skipped: " + "; ".join(missing),
                 "importlib.util.find_spec + os.environ")

    om_srv.shutdown()
    om_srv.server_close()
    om_th.join(timeout=5)

    counts = {k: sum(1 for c in cases if c["status"] == k) for k in ("PASS", "FAIL", "BLOCKED", "NOT_CONFIGURED", "NOT_RUN")}
    report = {
        "run_id": run_id,
        "generated_at": now_utc(),
        "isolation_note": "10 roles executed via separate HTTP sessions on isolated loopback server; Playwright multi-context runs in datamind_deploy/sp13_browser.py (CI job sp13-browser).",
        "counts": counts,
        "cases": cases,
        "handoffs_count": len(handoffs),
    }

    if write_reports:
        out_dir = ROOT / "docs" / "qa_sp17_sp18"
        ev_dir = out_dir / "evidence"
        ev_dir.mkdir(parents=True, exist_ok=True)
        (ev_dir / "qa_drill_sp18_1.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        with (out_dir / "CASE_MATRIX.csv").open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["case_id", "scenario", "role", "status", "expected", "actual", "evidence"])
            w.writeheader()
            w.writerows(cases)
        with (out_dir / "ROLE_HANDOFF.jsonl").open("w", encoding="utf-8") as f:
            for h in handoffs:
                f.write(json.dumps(h, ensure_ascii=False) + "\n")
    return report


if __name__ == "__main__":
    rep = run_drill(write_reports=True)
    print(json.dumps({"run_id": rep["run_id"], "counts": rep["counts"]}, ensure_ascii=False, indent=2))
    if rep["counts"]["FAIL"] > 0:
        sys.exit(1)
