"""SP-18.2 Regression Tests — RED before fix, GREEN after fix cho F-99..F-103.

- F-99:  Persist tiến độ từng bước, resume sau confirm manual, không chạy lại bước đã xong,
         không COMPLETED nếu còn bước chưa chạy, kiểm tra revision/hash, chống xác nhận lặp/đồng thời,
         khôi phục sau restart, hủy khi đang chờ manual, chặn khi revision đổi.
- F-100: Thống nhất observed_for xuyên suốt; từ chối đo lại chéo kỳ (CROSS_PERIOD_REMEASURE_REJECTED);
         chặn verify/close khi bằng chứng lệch kỳ/monitor/incident (EVIDENCE_PERIOD_MISMATCH).
- F-101: Toàn bộ migration UP/DOWN (001..006) khớp cặp và sp14_pg_backend.py chỉ tham chiếu tệp tồn tại.
- F-102: Evidence run chứa total_steps/completed_steps/pending_steps/progress_text; sp13_browser.py dùng
         selector ổn định data-plan-id/data-plan-state/data-run-status (không phụ thuộc text enum tiếng Anh).
- F-103: qa_sp17_sp18_drill.py không hardcode chuỗi BLOCKED/Docker; báo NOT_CONFIGURED từ phản hồi 412 thật.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import threading
import time
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from om_spm05_service import SPM05OperatorService


def _seed_3day_sqlite(svc: SPM05OperatorService, tmp_dir: Path):
    """Dựng nguồn SQLite runtime gồm 14 ngày baseline + 3 ngày lỗi/đạt khác nhau:
    - 2026-12-23: 12/50 = 24% NULL (FAIL)
    - 2026-12-24:  1/50 =  2% NULL (PASS)
    - 2026-12-25:  5/50 = 10% NULL (FAIL/WARN)
    """
    src_db = tmp_dir / "src_3day.db"
    tbl = "orders_3day_runtime"
    base_dt = datetime(2026, 12, 23).date()
    with closing(sqlite3.connect(src_db)) as con:
        con.execute(
            f"CREATE TABLE {tbl} (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_email TEXT, observed_for TEXT, updated_at TEXT)"
        )
        for off in range(14, 0, -1):
            d = (base_dt - timedelta(days=off)).strftime("%Y-%m-%d")
            null_cnt = off % 3  # 0..2 nulls / 50 rows (0..4%)
            for i in range(50):
                email = None if i < null_cnt else f"base_{off}_{i}@example.invalid"
                con.execute(
                    f"INSERT INTO {tbl}(customer_email, observed_for, updated_at) VALUES(?,?,?)",
                    (email, d, f"{d}T06:00:00+07:00"),
                )
        for d, null_cnt in (("2026-12-23", 12), ("2026-12-24", 1), ("2026-12-25", 5)):
            for i in range(50):
                email = None if i < null_cnt else f"d_{d}_{i}@example.invalid"
                con.execute(
                    f"INSERT INTO {tbl}(customer_email, observed_for, updated_at) VALUES(?,?,?)",
                    (email, d, f"{d}T06:05:00+07:00"),
                )
        con.commit()

    conn = svc.upsert_db_connection("sess-admin-sys", {
        "db_type": "sqlite", "name": "SP18.2 3-Day SQLite", "path": str(src_db), "read_only": True,
    })["connection"]
    mon = svc.save_monitor("sess-admin-sys", {
        "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01", "name_vi": "SP18.2 3-Day NULL Monitor",
        "conn_id": conn["conn_id"], "table_name": tbl, "column_name": "customer_email",
        "partition_col": "observed_for", "watermark_col": "updated_at",
        "available_metrics": ["null_rate"], "mode": "ACTIVE",
    })
    for off in range(14, 0, -1):
        d = (base_dt - timedelta(days=off)).strftime("%Y-%m-%d")
        svc.run_single_monitor("sess-admin-sys", mon["monitor_id"], observed_for=d, force_rerun=True)
    res_23 = svc.run_single_monitor("sess-admin-sys", mon["monitor_id"], observed_for="2026-12-23", force_rerun=True)
    assert res_23.get("incident_id"), f"Expected incident on 2026-12-23, got {res_23}"
    return {
        "src_db": src_db,
        "tbl": tbl,
        "conn_id": conn["conn_id"],
        "monitor_id": mon["monitor_id"],
        "incident_id": res_23["incident_id"],
        "fault_date": "2026-12-23",
    }


def _approve_plan(svc: SPM05OperatorService, inc_id: str, title: str, steps: list[dict], *, submit: bool = True):
    p = svc.create_action_plan("sess-de-bank", inc_id, {
        "title": title,
        "steps": steps,
        "rollback_plan": "Giữ nguyên nguồn dữ liệu",
        "submit_for_approval": submit,
    })
    assert p["status_code"] == 201, p
    pid = p["plan_id"]
    ap = svc.transition_action_plan("sess-own-bank", pid, "approve", expected_version=1, reason="OK")
    assert ap["status_code"] == 200, ap
    return pid


class TestSP182ExecutionIntegrity(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="sp18_2_test_")
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = self.tmp_dir / "spm05_sp18_2.db"
        self.svc = SPM05OperatorService(db_path=str(self.db_path))

    def tearDown(self):
        self.svc.close()
        self._tmp.cleanup()

    # ==========================================================
    # F-99: 9 Required Workflow Execution & Resume Tests
    # ==========================================================
    def test_f99_manual_then_automatic(self):
        self.svc.set_demo_source_state("sess-de-bank", "INC-003", "fully_fixed_pass")
        pid = _approve_plan(self.svc, "INC-003", "F99 manual->auto", [
            {"tool_code": "manual_review", "label": "Bước 1 xác nhận"},
            {"tool_code": "remeasure_monitor_period", "label": "Bước 2 đo lại"},
        ])
        ex = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})
        run = ex["run"]
        self.assertEqual(run["status"], "WAITING_MANUAL")
        self.assertEqual(len(run["steps_result"]), 2)
        self.assertEqual(run["steps_result"][0]["status"], "AWAITING_MANUAL_CONFIRMATION")
        self.assertEqual(run["steps_result"][1]["status"], "PENDING")
        self.assertEqual(run["evidence"]["progress_text"], "0/2")

        cf = self.svc.confirm_manual_plan_step("sess-ops-core", run["run_id"], {"step_id": "S1", "note": "OK bước 1"})
        self.assertEqual(cf["status_code"], 200, cf)
        fin = cf["run"]
        self.assertEqual(fin["status"], "COMPLETED")
        self.assertEqual(len(fin["steps_result"]), 2)
        self.assertEqual(fin["steps_result"][0]["status"], "MANUAL_CONFIRMED")
        self.assertEqual(fin["steps_result"][1]["status"], "EXECUTED")
        self.assertTrue(fin["steps_result"][1]["evidence"].get("evidence_id"))
        self.assertEqual(fin["evidence"]["progress_text"], "2/2")

    def test_f99_automatic_then_manual_then_automatic(self):
        calls = {"s1": 0, "s3": 0}

        def _h1(_ctx):
            calls["s1"] += 1
            return {"ok": True, "external_job_id": "J1", "detail": "S1 done"}

        def _h3(_ctx):
            calls["s3"] += 1
            return {"ok": True, "external_job_id": "J3", "detail": "S3 done"}

        self.svc.sp18_plans.register_isolated_job("JOB_S1_ONCE", description_vi="S1", handler=_h1, enabled=True)
        self.svc.sp18_plans.register_isolated_job("JOB_S3_AFTER", description_vi="S3", handler=_h3, enabled=True)
        pid = _approve_plan(self.svc, "INC-003", "F99 auto->manual->auto", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_S1_ONCE", "partition_date": "2026-11-30"}, "label": "S1"},
            {"tool_code": "manual_review", "label": "S2 manual"},
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_S3_AFTER", "partition_date": "2026-11-30"}, "label": "S3"},
        ])
        ex = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})
        run = ex["run"]
        self.assertEqual(run["status"], "WAITING_MANUAL")
        self.assertEqual(calls, {"s1": 1, "s3": 0})
        self.assertEqual(run["evidence"]["progress_text"], "1/3")
        s1_ts = run["steps_result"][0]["finished_at"]

        cf = self.svc.confirm_manual_plan_step("sess-ops-core", run["run_id"], {"step_id": "S2", "note": "Tiếp tục S3"})
        self.assertEqual(cf["status_code"], 200, cf)
        self.assertEqual(cf["run"]["status"], "COMPLETED")
        self.assertEqual(calls, {"s1": 1, "s3": 1})  # S1 KHÔNG chạy lại!
        self.assertEqual(cf["run"]["steps_result"][0]["finished_at"], s1_ts)
        self.assertEqual(cf["run"]["evidence"]["progress_text"], "3/3")

    def test_f99_manual_then_manual_then_automatic(self):
        self.svc.set_demo_source_state("sess-de-bank", "INC-003", "fully_fixed_pass")
        pid = _approve_plan(self.svc, "INC-003", "F99 manual->manual->auto", [
            {"tool_code": "manual_review", "label": "M1"},
            {"tool_code": "manual_review", "label": "M2"},
            {"tool_code": "remeasure_monitor_period", "label": "A3"},
        ])
        ex = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})
        r0 = ex["run"]
        self.assertEqual(r0["status"], "WAITING_MANUAL")
        self.assertEqual(r0["evidence"]["progress_text"], "0/3")

        cf1 = self.svc.confirm_manual_plan_step("sess-ops-core", r0["run_id"], {"step_id": "S1", "note": "Done M1"})
        self.assertEqual(cf1["status_code"], 200)
        self.assertEqual(cf1["run"]["status"], "WAITING_MANUAL")
        self.assertEqual(cf1["run"]["evidence"]["progress_text"], "1/3")
        self.assertEqual(cf1["run"]["steps_result"][1]["status"], "AWAITING_MANUAL_CONFIRMATION")
        self.assertEqual(cf1["run"]["steps_result"][2]["status"], "PENDING")

        cf2 = self.svc.confirm_manual_plan_step("sess-ops-core", r0["run_id"], {"step_id": "S2", "note": "Done M2"})
        self.assertEqual(cf2["status_code"], 200)
        self.assertEqual(cf2["run"]["status"], "COMPLETED")
        self.assertEqual(cf2["run"]["evidence"]["progress_text"], "3/3")

    def test_f99_manual_then_failed_automatic(self):
        ctx = _seed_3day_sqlite(self.svc, self.tmp_dir)
        pid = _approve_plan(self.svc, ctx["incident_id"], "F99 manual->fail", [
            {"tool_code": "manual_review", "label": "M1"},
            {"tool_code": "remeasure_monitor_period", "label": "Still failing"},
        ])
        ex = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})
        self.assertEqual(ex["run"]["status"], "WAITING_MANUAL")
        cf = self.svc.confirm_manual_plan_step("sess-ops-core", ex["run"]["run_id"], {"step_id": "S1", "note": "Check S2"})
        self.assertEqual(cf["status_code"], 200)
        self.assertEqual(cf["run"]["status"], "FAILED")
        self.assertEqual(cf["run"]["steps_result"][1]["status"], "FAILED")

    def test_f99_restart_while_waiting_manual(self):
        ctx = _seed_3day_sqlite(self.svc, self.tmp_dir)
        pid = _approve_plan(self.svc, ctx["incident_id"], "F99 restart auto->manual->auto", [
            {"tool_code": "check_registered_source", "params": {"conn_id": ctx["conn_id"], "table_name": ctx["tbl"]}, "label": "S1 check"},
            {"tool_code": "manual_review", "label": "S2 manual"},
            {"tool_code": "check_registered_source", "params": {"conn_id": ctx["conn_id"], "table_name": ctx["tbl"]}, "label": "S3 recheck"},
        ])
        ex = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})
        run_id = ex["run"]["run_id"]
        self.assertEqual(ex["run"]["status"], "WAITING_MANUAL")
        self.assertEqual(ex["run"]["evidence"]["progress_text"], "1/3")
        s1_finished_before = ex["run"]["steps_result"][0]["finished_at"]
        self.assertEqual(ex["run"]["steps_result"][2]["status"], "PENDING")

        # Full restart on same SQLite workspace DB
        self.svc.close()
        self.svc = SPM05OperatorService(db_path=str(self.db_path))
        cf = self.svc.confirm_manual_plan_step("sess-ops-core", run_id, {"step_id": "S2", "note": "Post-restart confirm"})
        self.assertEqual(cf["status_code"], 200, cf)
        self.assertEqual(cf["run"]["status"], "COMPLETED")
        self.assertEqual(cf["run"]["steps_result"][0]["finished_at"], s1_finished_before)  # S1 KHÔNG chạy lại sau restart!
        self.assertEqual(cf["run"]["steps_result"][1]["status"], "MANUAL_CONFIRMED")
        self.assertEqual(cf["run"]["steps_result"][2]["status"], "EXECUTED")
        self.assertEqual(cf["run"]["evidence"]["progress_text"], "3/3")

    def test_f99_duplicate_confirmation(self):
        self.svc.set_demo_source_state("sess-de-bank", "INC-003", "fully_fixed_pass")
        pid = _approve_plan(self.svc, "INC-003", "F99 duplicate", [
            {"tool_code": "manual_review", "label": "M1"},
            {"tool_code": "remeasure_monitor_period", "label": "A2"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]
        c1 = self.svc.confirm_manual_plan_step("sess-ops-core", run_id, {"step_id": "S1", "note": "First"})
        c2 = self.svc.confirm_manual_plan_step("sess-ops-core", run_id, {"step_id": "S1", "note": "Second"})
        self.assertEqual(c1["status_code"], 200)
        self.assertIn(c2["status_code"], (400, 409))

    def test_f99_concurrent_confirmation(self):
        calls = {"n": 0}
        lock = threading.Lock()

        def _slow_job(_ctx):
            time.sleep(0.05)
            with lock:
                calls["n"] += 1
            return {"ok": True, "external_job_id": "JCONC", "detail": "done"}

        self.svc.sp18_plans.register_isolated_job("JOB_CONC_ONCE", description_vi="Conc", handler=_slow_job, enabled=True)
        pid = _approve_plan(self.svc, "INC-003", "F99 concurrent", [
            {"tool_code": "manual_review", "label": "M1"},
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_CONC_ONCE", "partition_date": "2026-11-30"}, "label": "J2"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]

        barrier = threading.Barrier(2)
        results = []

        def _worker():
            barrier.wait()
            results.append(self.svc.confirm_manual_plan_step("sess-ops-core", run_id, {"step_id": "S1", "note": "Race"}))

        t1, t2 = threading.Thread(target=_worker), threading.Thread(target=_worker)
        t1.start(); t2.start(); t1.join(); t2.join()
        codes = sorted(r["status_code"] for r in results)
        self.assertEqual(codes[0], 200, results)
        self.assertIn(codes[1], (400, 409), results)
        self.assertEqual(calls["n"], 1)

    def test_f99_cancel_while_waiting_manual(self):
        self.svc.set_demo_source_state("sess-de-bank", "INC-003", "fully_fixed_pass")
        pid = _approve_plan(self.svc, "INC-003", "F99 cancel", [
            {"tool_code": "manual_review", "label": "M1"},
            {"tool_code": "remeasure_monitor_period", "label": "Never run"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]
        cn = self.svc.cancel_plan_run("sess-ops-core", run_id)
        self.assertEqual(cn["run"]["status"], "CANCELLED")
        cf = self.svc.confirm_manual_plan_step("sess-ops-core", run_id, {"step_id": "S1", "note": "Too late"})
        self.assertIn(cf["status_code"], (400, 409))
        runs = self.svc.list_plan_runs("sess-ops-core", pid)["runs"]
        self.assertEqual(runs[0]["status"], "CANCELLED")
        self.assertEqual(runs[0]["steps_result"][1]["status"], "PENDING")

    def test_f99_revision_changed_while_waiting_manual(self):
        pid = _approve_plan(self.svc, "INC-003", "F99 rev change", [
            {"tool_code": "manual_review", "label": "M1"},
            {"tool_code": "remeasure_monitor_period", "label": "Blocked"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]
        self.svc.update_plan_draft("sess-de-bank", pid, {"expected_version": 1, "title": "Edited v2 draft"})
        cf = self.svc.confirm_manual_plan_step("sess-ops-core", run_id, {"step_id": "S1", "note": "Should block"})
        self.assertIn(cf["status_code"], (400, 409), cf)
        runs = self.svc.list_plan_runs("sess-ops-core", pid)["runs"]
        self.assertEqual(runs[0]["status"], "BLOCKED")
        self.assertEqual(runs[0]["steps_result"][1]["status"], "PENDING")

    # ==========================================================
    # F-100: 3-Day SQLite observed_for Alignment & Cross-Period Guard
    # ==========================================================
    def test_f100_observed_for_alignment_and_cross_period_rejection(self):
        ctx = _seed_3day_sqlite(self.svc, self.tmp_dir)
        inc_id = ctx["incident_id"]

        # Yêu cầu đo lại chéo kỳ (sự cố 2026-12-23 nhưng step đòi 2026-12-24 có NULL 2% PASS) -> PHẢI TỪ CHỐI!
        p_bad = _approve_plan(self.svc, inc_id, "F100 cross-period", [
            {"tool_code": "remeasure_monitor_period", "params": {"observed_for": "2026-12-24"}, "label": "Cross-period"},
        ])
        ex_bad = self.svc.execute_action_plan("sess-ops-core", p_bad, {"confirm_execution": True})
        self.assertEqual(ex_bad["run"]["status"], "BLOCKED", ex_bad["run"])
        self.assertEqual(ex_bad["run"]["steps_result"][0].get("error_code"), "CROSS_PERIOD_REMEASURE_REJECTED")
        self.assertFalse((ex_bad["run"]["steps_result"][0].get("evidence") or {}).get("evidence_id"))

        # Đúng kỳ 2026-12-23 -> đo thật ra 12/50 = 0.24 FAIL và khớp toàn bộ khóa liên kết
        p_ok = _approve_plan(self.svc, inc_id, "F100 same-period", [
            {"tool_code": "remeasure_monitor_period", "params": {"observed_for": "2026-12-23"}, "label": "Same period"},
        ])
        ex_ok = self.svc.execute_action_plan("sess-ops-core", p_ok, {"confirm_execution": True})
        step_ev = ex_ok["run"]["steps_result"][0]["evidence"]
        self.assertEqual(step_ev["observed_for"], "2026-12-23")
        self.assertAlmostEqual(float(step_ev["observed_value"]), 0.24, places=3)
        self.assertEqual(step_ev["incident_id"], inc_id)
        self.assertEqual(step_ev["monitor_id"], ctx["monitor_id"])
        self.assertEqual(step_ev["plan_id"], p_ok)
        self.assertEqual(step_ev["plan_version"], 1)
        self.assertEqual(step_ev["run_id"], ex_ok["run"]["run_id"])

        # Gắn giả observed_for khác kỳ vào remeasure_evidence -> verify PHẢI chặn EVIDENCE_PERIOD_MISMATCH
        inc_det = self.svc.get_incident_detail("sess-de-bank", inc_id)["incident"]
        tampered = {**inc_det["remeasure_evidence"], "observed_for": "2026-12-24", "partition_date": "2026-12-24", "status": "PASS"}
        import json as _json
        self.svc.con.execute("UPDATE spm05_incident SET remeasure_evidence_json=? WHERE incident_id=?", (_json.dumps(tampered), inc_id))
        self.svc.con.commit()
        self.svc.transition_action_plan("sess-ops-core", p_ok, "simulate")
        v_mis = self.svc.transition_action_plan("sess-ops-core", p_ok, "verify")
        self.assertEqual(v_mis["status_code"], 400, v_mis)
        self.assertEqual(v_mis.get("error_code"), "EVIDENCE_PERIOD_MISMATCH")

    # ==========================================================
    # F-101: Migration Pairing & PG Test File References
    # ==========================================================
    def test_f101_migration_files_paired_and_pg_test_paths_exist(self):
        up_dir = ROOT / "deploy" / "migrations" / "up"
        dn_dir = ROOT / "deploy" / "migrations" / "down"
        ups = sorted(p.name for p in up_dir.glob("*.sql"))
        self.assertGreaterEqual(len(ups), 6)
        for nm in ups:
            dn_nm = nm.replace("_up.sql", "_down.sql")
            self.assertTrue((dn_dir / dn_nm).is_file(), f"Missing DOWN migration for {nm}: {dn_nm}")
        pg_src = (HERE / "sp14_pg_backend.py").read_text(encoding="utf-8")
        refs = sorted(set(re.findall(r"00[1-6]_[a-zA-Z0-9_]+\.sql", pg_src)))
        self.assertTrue(refs, "sp14_pg_backend.py must reference migration SQL files")
        for ref in refs:
            folder = up_dir if ref.endswith("_up.sql") else dn_dir
            self.assertTrue((folder / ref).is_file(), f"sp14_pg_backend.py references missing migration: {ref}")

    def test_f101_psycopg2_cursor_only_and_sp17_pg_boolean_ddl(self):
        """Hồi quy 2 lỗi PG16 thật: (1) SP17_PG_SCHEMA_SQL dùng BOOLEAN cho ok/driver_installed,
        (2) sp12_dq_collectors dùng .cursor() tương thích DB-API 2.0 thuần (psycopg2 không có .execute())."""
        import sp17_om_source_import as sp17_mod
        import sp12_dq_collectors as sp12_mod

        self.assertIn("ok BOOLEAN NOT NULL", sp17_mod.SP17_PG_SCHEMA_SQL)
        self.assertIn("driver_installed BOOLEAN NOT NULL DEFAULT FALSE", sp17_mod.SP17_PG_SCHEMA_SQL)

        src_con = sqlite3.connect(":memory:")
        self.addCleanup(src_con.close)
        src_con.execute(
            "CREATE TABLE orders_live (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_email TEXT, observed_for TEXT, updated_at TEXT)"
        )
        for i in range(50):
            src_con.execute(
                "INSERT INTO orders_live(customer_email, observed_for, updated_at) VALUES(?,?,?)",
                (None if i < 12 else f"u{i}@example.invalid", "2026-12-23", "2026-12-23T06:05:00+07:00"),
            )
        src_con.commit()

        class _CursorOnlyCur:
            def __init__(self, inner):
                self._inner = inner
                self._res = None

            def execute(self, sql, params=()):
                if "?" in sql:
                    raise AssertionError(f"Unconverted SQLite placeholder '?' in PostgreSQL SQL: {sql}")
                q = sql.replace("%s", "?").replace('"ew_pg16_src".', "")
                if "information_schema.columns" in q.lower():
                    # Giả lập metadata cột kiểu PostgreSQL
                    self._rows = [
                        ("id", "integer", "NO", None),
                        ("customer_email", "text", "YES", None),
                        ("observed_for", "text", "YES", None),
                        ("updated_at", "text", "YES", None),
                    ]
                    self._res = None
                else:
                    self._res = self._inner.execute(q, params)
                    self._rows = None

            def fetchmany(self, n):
                if self._rows is not None:
                    return self._rows[:n]
                return self._res.fetchmany(n)

            def fetchall(self):
                if self._rows is not None:
                    return list(self._rows)
                return self._res.fetchall()

            def close(self):
                pass

        class _CursorOnlyPGConn:
            def cursor(self):
                return _CursorOnlyCur(src_con)

        pg_conn = _CursorOnlyPGConn()
        self.assertFalse(hasattr(pg_conn, "execute"))

        res_dq03 = sp12_mod.collect_and_compute_dq_on_connection(
            pg_conn,
            dialect="postgresql",
            conn_id="pg-live",
            dq_code="DQ-03",
            table="orders_live",
            column="customer_email",
            metric="null_rate",
            observed_for="2026-12-23",
            schema="ew_pg16_src",
        )
        self.assertTrue(res_dq03["ok"], res_dq03)
        self.assertEqual(res_dq03["denominator"], 50)
        self.assertAlmostEqual(float(res_dq03["observed_value"]), 0.24, places=4)

        res_dq09 = sp12_mod.collect_and_compute_dq_on_connection(
            pg_conn,
            dialect="postgresql",
            conn_id="pg-live",
            dq_code="DQ-09",
            table="orders_live",
            observed_for="2026-12-23",
            schema="ew_pg16_src",
            rule_spec={"baseline_schema": {"id": {"type": "INTEGER", "nullable": False}, "customer_email": {"type": "TEXT", "nullable": True}}},
        )
        self.assertTrue(res_dq09["ok"], res_dq09)
        self.assertIn("customer_email", res_dq09["schema_snapshot"])

    # ==========================================================
    # F-102: Progress Metadata & Stable Browser Selectors
    # ==========================================================
    def test_f102_status_badges_expose_data_status_and_stable_selectors(self):
        pw_src = (HERE / "sp13_browser.py").read_text(encoding="utf-8")
        self.assertNotIn('get_by_text("PENDING_APPROVAL")', pw_src)
        self.assertNotIn('get_by_text("REJECTED")', pw_src)
        self.assertNotIn('get_by_text("APPROVED")', pw_src)
        self.assertIn("data-plan-state", pw_src)
        self.assertIn("data-run-status", pw_src)

    # ==========================================================
    # F-103: QA Drill Dynamic Probing (No Hardcoded BLOCKED/Docker)
    # ==========================================================
    def test_f103_qa_drill_no_hardcoded_blocked_or_fake_llm(self):
        import qa_sp17_sp18_drill as drill
        src = (HERE / "qa_sp17_sp18_drill.py").read_text(encoding="utf-8")
        self.assertNotIn("Docker daemon stopped", src)
        rep = drill.run_drill(write_reports=False)
        by_id = {c["case_id"]: c for c in rep["cases"]}
        self.assertEqual(by_id["QA-ENV-LLM"]["status"], "NOT_CONFIGURED", by_id["QA-ENV-LLM"])
        self.assertEqual(rep["counts"]["FAIL"], 0, rep)


if __name__ == "__main__":
    unittest.main()
