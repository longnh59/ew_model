"""SP-18.1 Regression Tests — RED before fix, GREEN after fix cho F-96, F-97, F-98.

- F-96: Worker KHÔNG được thực thi revision chưa duyệt hoặc đã bị sửa sau khi enqueue.
- F-97: REAL_EXECUTION KHÔNG được báo COMPLETED khi bước chưa đo lại thật, đo ra FAIL, còn downstream
        chưa xác minh, hoặc còn bước manual_review chưa xác nhận; chứng minh bằng registered isolated job thật.
- F-98: Bằng chứng PASS có trước kế hoạch (hoặc của kế hoạch khác) KHÔNG được dùng để chuyển SIMULATED -> VERIFIED.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from om_spm05_service import SPM05OperatorService

TZ_VN = timezone(timedelta(hours=7))


def _seed_fresh_sqlite_incident(svc: SPM05OperatorService, tmp_dir: Path, *, fault_date: str = "2026-12-25"):
    """Sinh nguồn SQLite cô lập + 14 ngày sạch + 1 ngày lỗi NULL (12%) + chạy scheduler thật sinh incident runtime."""
    src_db = tmp_dir / "src_sp18_1.db"
    derived_db = tmp_dir / "isolated_derived.db"
    clean_tbl = "clean_orders_feed"
    target_tbl = "orders_derived_daily"
    base_dt = datetime.strptime(fault_date, "%Y-%m-%d").date()

    with closing(sqlite3.connect(src_db)) as con:
        con.execute(f"CREATE TABLE {clean_tbl} (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_email TEXT, observed_for TEXT, updated_at TEXT)")
        con.execute(f"CREATE TABLE {target_tbl} (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_email TEXT, observed_for TEXT, updated_at TEXT)")
        for off in range(14, 0, -1):
            d = (base_dt - timedelta(days=off)).strftime("%Y-%m-%d")
            # Minor realistic baseline variance (0..2 nulls / 50 rows) so MAD > 0 and clean 0% rebuild is PASS.
            null_cnt = off % 3
            for i in range(50):
                email = None if i < null_cnt else f"u{off}_{i}@example.invalid"
                con.execute(f"INSERT INTO {clean_tbl}(customer_email, observed_for, updated_at) VALUES(?,?,?)", (email, d, f"{d}T06:00:00+07:00"))
                con.execute(f"INSERT INTO {target_tbl}(customer_email, observed_for, updated_at) VALUES(?,?,?)", (email, d, f"{d}T06:00:00+07:00"))
        # Fault date: clean feed has 0 NULL; derived target has 12/50 = 24% NULL (broken ETL partition!)
        for i in range(50):
            con.execute(f"INSERT INTO {clean_tbl}(customer_email, observed_for, updated_at) VALUES(?,?,?)", (f"clean_{i}@example.invalid", fault_date, f"{fault_date}T06:00:00+07:00"))
            bad_email = None if i < 12 else f"ok_{i}@example.invalid"
            con.execute(f"INSERT INTO {target_tbl}(customer_email, observed_for, updated_at) VALUES(?,?,?)", (bad_email, fault_date, f"{fault_date}T06:05:00+07:00"))
        con.commit()

    # Copy target schema for isolated derived DB (to prove no write to production source!)
    with closing(sqlite3.connect(derived_db)) as con:
        con.execute(f"CREATE TABLE {target_tbl} (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_email TEXT, observed_for TEXT, updated_at TEXT)")
        con.commit()

    conn = svc.upsert_db_connection("sess-admin-sys", {
        "db_type": "sqlite", "name": "SP18.1 Fresh SQLite", "path": str(src_db), "read_only": True,
    })["connection"]
    mon = svc.save_monitor("sess-admin-sys", {
        "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01", "name_vi": "SP18.1 NULL Monitor",
        "conn_id": conn["conn_id"], "table_name": target_tbl, "column_name": "customer_email",
        "partition_col": "observed_for", "watermark_col": "updated_at",
        "available_metrics": ["null_rate"], "mode": "ACTIVE",
    })
    for off in range(14, 0, -1):
        d = (base_dt - timedelta(days=off)).strftime("%Y-%m-%d")
        svc.run_single_monitor("sess-admin-sys", mon["monitor_id"], observed_for=d, force_rerun=True)
    res_f = svc.run_single_monitor("sess-admin-sys", mon["monitor_id"], observed_for=fault_date, force_rerun=True)
    assert res_f.get("incident_id"), f"Expected runtime incident, got {res_f}"
    return {
        "src_db": src_db,
        "derived_db": derived_db,
        "clean_tbl": clean_tbl,
        "target_tbl": target_tbl,
        "conn_id": conn["conn_id"],
        "monitor_id": mon["monitor_id"],
        "incident_id": res_f["incident_id"],
        "fault_date": fault_date,
    }


class TestSP181ExecutionCorrectness(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="sp18_1_test_")
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = self.tmp_dir / "spm05_sp18_1.db"
        self.svc = SPM05OperatorService(db_path=str(self.db_path))

    def tearDown(self):
        self.svc.close()
        self._tmp.cleanup()

    def test_f96_worker_must_never_execute_stale_or_unapproved_v2_revision(self):
        """F-96: Duyệt V1 -> enqueue (run_immediately=False) -> sửa V2 DRAFT -> worker PHẢI chặn & 0 side-effect!"""
        side_effects = {"v1_calls": 0, "v2_calls": 0}

        def _v1_handler(ctx):
            side_effects["v1_calls"] += 1
            return {"ok": True, "external_job_id": "EXT-V1", "detail": "V1 ran"}

        def _v2_handler(ctx):
            side_effects["v2_calls"] += 1
            return {"ok": True, "external_job_id": "EXT-V2", "detail": "V2 SHOULD NEVER RUN"}

        self.svc.sp18_plans.register_isolated_job("JOB_V1_SAFE", description_vi="V1 job", handler=_v1_handler, enabled=True)
        self.svc.sp18_plans.register_isolated_job("JOB_V2_UNAPPROVED", description_vi="V2 unapproved", handler=_v2_handler, enabled=True)

        p1 = self.svc.create_action_plan("sess-de-bank", "INC-003", {
            "title": "Plan V1 Approved",
            "steps": [{"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_V1_SAFE", "partition_date": "2026-12-20"}, "label": "V1 safe job"}],
            "rollback_plan": "Rollback V1",
            "submit_for_approval": True,
        })
        pid = p1["plan_id"]
        ap = self.svc.transition_action_plan("sess-own-bank", pid, "approve", expected_version=1, reason="Approve V1")
        self.assertEqual(ap["state"], "APPROVED")

        # Enqueue V1 with run_immediately=False
        enq = self.svc.execute_action_plan("sess-ops-core", pid, {
            "expected_version": 1, "expected_hash": p1["canonical_hash"],
            "confirm_execution": True, "run_immediately": False,
        })
        self.assertEqual(enq["status_code"], 202)
        run_id = enq["run"]["run_id"]

        # Edit plan to V2 DRAFT containing UNAPPROVED JOB_V2_UNAPPROVED
        u2 = self.svc.update_plan_draft("sess-de-bank", pid, {
            "expected_version": 1,
            "title": "Plan V2 Unapproved Edit",
            "steps": [{"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_V2_UNAPPROVED", "partition_date": "2026-12-20"}, "label": "V2 unapproved job"}],
        })
        self.assertTrue(u2["approval_invalidated"])
        self.assertEqual(u2["plan"]["state"], "DRAFT")

        # Worker tries to claim & execute old queued run -> MUST be BLOCKED with ZERO side-effects!
        claimed = self.svc.sp18_plans.claim_next_run(worker_id="worker-1", target_run_id=run_id)
        if claimed is not None:
            res = self.svc.sp18_plans.execute_run(run_id, worker_id="worker-1", fencing_token=claimed["fencing_token"])
            self.assertEqual(res["status"], "BLOCKED", f"F-96: Expected BLOCKED, got {res}")
        else:
            run_row = self.svc.sp18_plans.list_runs_for_plan("sess-ops-core", pid)["runs"][0]
            self.assertEqual(run_row["status"], "BLOCKED", f"F-96: Expected BLOCKED when claim refused, got {run_row}")

        self.assertEqual(side_effects["v1_calls"], 0, "F-96: Stale V1 approval MUST NOT execute after edit to V2")
        self.assertEqual(side_effects["v2_calls"], 0, "F-96: Unapproved V2 revision MUST NEVER execute!")

    def test_f96_revoked_actor_and_restart_block_execution(self):
        """F-96: Thu hồi quyền actor trước khi worker chạy & kiểm tra bền vững sau restart."""
        calls = {"n": 0}
        self.svc.sp18_plans.register_isolated_job(
            "JOB_REVOKE_CHK", description_vi="Check revoke",
            handler=lambda _ctx: (calls.__setitem__("n", calls["n"] + 1) or {"ok": True, "external_job_id": "X"}),
            enabled=True,
        )
        p = self.svc.create_action_plan("sess-de-bank", "INC-003", {
            "title": "Plan Revoke Test",
            "steps": [{"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_REVOKE_CHK", "partition_date": "2026-12-20"}, "label": "Run"}],
            "rollback_plan": "Rollback",
            "submit_for_approval": True,
        })
        pid = p["plan_id"]
        self.svc.transition_action_plan("sess-own-bank", pid, "approve", expected_version=1, reason="OK")
        enq = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True, "run_immediately": False})
        run_id = enq["run"]["run_id"]
        self.svc.iam.revoke_user("usr_ops_core")
        claimed = self.svc.sp18_plans.claim_next_run(worker_id="worker-r", target_run_id=run_id)
        if claimed:
            res = self.svc.sp18_plans.execute_run(run_id, worker_id="worker-r", fencing_token=claimed["fencing_token"])
            self.assertEqual(res["status"], "BLOCKED")
        else:
            run_row = self.svc.sp18_plans.list_runs_for_plan("sess-admin-sys", pid)["runs"][0]
            self.assertEqual(run_row["status"], "BLOCKED")
        self.assertEqual(calls["n"], 0)

    def test_f97_real_execution_never_reports_completed_when_remeasure_fails_or_unverified(self):
        """F-97: REAL_EXECUTION PHẢI đo lại thật; khi FAIL/chưa xác minh downstream/manual -> KHÔNG ĐƯỢC báo COMPLETED!"""
        ctx = _seed_fresh_sqlite_incident(self.svc, self.tmp_dir)
        inc_id = ctx["incident_id"]
        p = self.svc.create_action_plan("sess-de-bank", inc_id, {
            "title": "Real Tool Plan Failing Source",
            "steps": [
                {"tool_code": "check_registered_source", "params": {"conn_id": ctx["conn_id"], "table_name": ctx["target_tbl"]}, "label": "Check real SQLite"},
                {"tool_code": "remeasure_monitor_period", "params": {"observed_for": ctx["fault_date"]}, "label": "Real remeasure"},
                {"tool_code": "verify_downstream_impact", "params": {"include_resolved": False}, "label": "Verify downstreams"},
            ],
            "rollback_plan": "Giữ nguyên nguồn",
            "submit_for_approval": True,
        })
        pid = p["plan_id"]
        self.svc.transition_action_plan("sess-own-bank", pid, "approve", expected_version=1, reason="OK")
        ex = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})
        run_obj = ex["run"]
        # Nguồn đang FAIL (12/50 NULL) -> run KHÔNG ĐƯỢC báo COMPLETED!
        self.assertNotEqual(run_obj["status"], "COMPLETED", f"F-97: Run reported COMPLETED despite failing source: {run_obj}")
        step_by_tool = {s["tool_code"]: s for s in run_obj["steps_result"]}
        self.assertEqual(step_by_tool["check_registered_source"]["status"], "EXECUTED")
        self.assertEqual(step_by_tool["remeasure_monitor_period"]["status"], "FAILED")
        # Phải có evidence_id mới sinh từ bước đo lại
        self.assertTrue((step_by_tool["remeasure_monitor_period"].get("evidence") or {}).get("evidence_id"))

    def test_f97_manual_step_waits_for_confirmation_and_isolated_job_rebuilds_partition(self):
        """F-97: Bước thủ công chờ xác nhận; registered isolated job THẬT tái tạo phân vùng cô lập & đo lại PASS."""
        ctx = _seed_fresh_sqlite_incident(self.svc, self.tmp_dir)
        inc_id = ctx["incident_id"]

        # Kiểm tra số NULL TRƯỚC trên bảng dẫn xuất cô lập (trên src_db)
        with closing(sqlite3.connect(ctx["src_db"])) as con:
            before_nulls = con.execute(
                f"SELECT COUNT(*) FROM {ctx['target_tbl']} WHERE observed_for=? AND customer_email IS NULL",
                (ctx["fault_date"],),
            ).fetchone()[0]
        self.assertEqual(before_nulls, 12)

        # Đăng ký job cô lập chuẩn từ helper SP-18.1 (KHÔNG để QA harness sửa tay!)
        from sp18_ai_plans_and_executor import create_isolated_derived_partition_job
        job_fn, job_rec, job_state = create_isolated_derived_partition_job(
            source_db_path=ctx["src_db"],
            source_table=ctx["clean_tbl"],
            target_db_path=ctx["src_db"],
            target_table=ctx["target_tbl"],
            key_columns=("customer_email", "observed_for", "updated_at"),
        )
        self.svc.sp18_plans.register_isolated_job(
            "JOB_REBUILD_DERIVED_ISO",
            description_vi="Tái tạo phân vùng dẫn xuất trong sandbox cô lập",
            handler=job_fn, reconciler=job_rec, enabled=True,
        )

        # Bước manual_review phải dừng WAITING_MANUAL
        pm = self.svc.create_action_plan("sess-de-bank", inc_id, {
            "title": "Plan With Manual Step",
            "steps": [{"label": "Chờ trưởng ca xác nhận thủ công"}],
            "rollback_plan": "Giữ nguyên",
            "submit_for_approval": True,
        })
        self.svc.transition_action_plan("sess-own-bank", pm["plan_id"], "approve", reason="OK")
        ex_m = self.svc.execute_action_plan("sess-ops-core", pm["plan_id"], {"confirm_execution": True})
        self.assertEqual(ex_m["run"]["status"], "WAITING_MANUAL")
        self.assertEqual(ex_m["run"]["steps_result"][0]["status"], "AWAITING_MANUAL_CONFIRMATION")

        # Chạy job cô lập thật -> đo lại thật PASS -> đối chiếu trước/sau trực tiếp trên DB!
        pj = self.svc.create_action_plan("sess-de-bank", inc_id, {
            "title": "Isolated Rebuild + Real Remeasure",
            "steps": [
                {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_REBUILD_DERIVED_ISO", "partition_date": ctx["fault_date"]}, "label": "Rebuild isolated partition"},
                {"tool_code": "remeasure_monitor_period", "params": {"observed_for": ctx["fault_date"]}, "label": "Remeasure after rebuild"},
            ],
            "rollback_plan": "Restore snapshot",
            "submit_for_approval": True,
        })
        self.svc.transition_action_plan("sess-own-bank", pj["plan_id"], "approve", expected_version=1, reason="Approved isolated rebuild")
        ex_j = self.svc.execute_action_plan("sess-ops-core", pj["plan_id"], {"confirm_execution": True})
        self.assertEqual(ex_j["run"]["status"], "COMPLETED", ex_j["run"])
        self.assertEqual(job_state["execution_count"], 1)

        with closing(sqlite3.connect(ctx["src_db"])) as con:
            after_nulls = con.execute(
                f"SELECT COUNT(*) FROM {ctx['target_tbl']} WHERE observed_for=? AND customer_email IS NULL",
                (ctx["fault_date"],),
            ).fetchone()[0]
        self.assertEqual(after_nulls, 0)
        # Không tự đóng sự cố!
        inc_after = self.svc.get_incident_detail("sess-de-bank", inc_id)["incident"]
        self.assertNotEqual(inc_after["incident_status"], "RESOLVED")

    def test_f98_stale_pre_plan_evidence_cannot_verify_plan(self):
        """F-98: Bằng chứng PASS có trước khi tạo/duyệt kế hoạch KHÔNG được dùng để chuyển SIMULATED -> VERIFIED!"""
        # Tạo sẵn remeasure PASS TRƯỚC khi lập kế hoạch
        self.svc.set_demo_source_state("sess-de-bank", "INC-003", "fully_fixed_pass")
        rem_old = self.svc.remeasure_incident("sess-de-bank", "INC-003")
        self.assertEqual(rem_old["remeasure_evidence"]["status"], "PASS")
        old_ev_id = rem_old["remeasure_evidence"]["evidence_id"]

        # Không đăng ký conn_id -> check_registered_source PHẢI trả UNVERIFIED (không giả OK)
        p_unreg = self.svc.create_action_plan("sess-de-bank", "INC-003", {
            "title": "Plan Check Unregistered Source",
            "steps": [{"tool_code": "check_registered_source", "label": "Check"}],
            "rollback_plan": "Rollback",
            "submit_for_approval": True,
        })
        self.svc.transition_action_plan("sess-own-bank", p_unreg["plan_id"], "approve", expected_version=1, reason="OK")
        dry_unreg = self.svc.transition_action_plan("sess-ops-core", p_unreg["plan_id"], "simulate")
        self.assertEqual(dry_unreg["status_code"], 400)
        self.assertEqual(dry_unreg["run"]["status"], "UNVERIFIED")
        self.assertEqual(dry_unreg["state"], "APPROVED")

        # Tạo kế hoạch SAU khi đã có PASS cũ (step remeasure_monitor_period) -> duyệt -> Dry-run SIMULATED
        p = self.svc.create_action_plan("sess-de-bank", "INC-003", {
            "title": "Plan Created After Old PASS",
            "steps": [{"tool_code": "remeasure_monitor_period", "label": "Remeasure"}],
            "rollback_plan": "Rollback",
            "submit_for_approval": True,
        })
        pid = p["plan_id"]
        self.svc.transition_action_plan("sess-own-bank", pid, "approve", reason="OK")
        dry = self.svc.transition_action_plan("sess-ops-core", pid, "simulate")
        self.assertEqual(dry["state"], "SIMULATED")

        # Đảm bảo bằng chứng hệ thống không chứa bản ghi trùng lặp
        sys_ev = self.svc.get_incident_system_evidence("sess-de-bank", "INC-003")
        ev_keys = [(f["evidence_id"], f["text"]) for f in (sys_ev.get("observed_facts") or [])]
        self.assertEqual(len(ev_keys), len(set(ev_keys)))

        # Gọi verify dùng lại PASS cũ -> PHẢI bị chặn 400 STALE_PRE_PLAN_EVIDENCE!
        v_stale = self.svc.transition_action_plan("sess-ops-core", pid, "verify")
        self.assertEqual(v_stale["status_code"], 400, f"F-98: Old PASS verified new plan: {v_stale}")
        self.assertEqual(v_stale["error_code"], "STALE_PRE_PLAN_EVIDENCE")

        # Đo lại MỚI sau khi duyệt & chạy -> mới kiểm tra tiếp (downstream chưa đủ vẫn bị chặn!)
        # Chờ >15.6ms để tránh trùng nhịp đồng hồ hệ thống Windows với approved_at.
        import time as _time
        _time.sleep(0.03)
        rem_new = self.svc.remeasure_incident("sess-de-bank", "INC-003")
        self.assertNotEqual(rem_new["remeasure_evidence"]["evidence_id"], old_ev_id)
        v_dn = self.svc.transition_action_plan("sess-ops-core", pid, "verify")
        self.assertEqual(v_dn["status_code"], 400)
        self.assertEqual(v_dn["error_code"], "DOWNSTREAM_UNRESOLVED")

    def test_multidb_discovery_mock_driver_four_dialects(self):
        """MOCK_DRIVER ONLY (không phải live DB): kiểm tra metadata discovery phân trang cho MySQL/SingleStore, SQL Server, Oracle, ClickHouse."""
        from unittest.mock import MagicMock, patch
        import sp07_config_and_scheduler as sp07

        connector = sp07.MultiDBConnector()
        for dtype, expected_tbl, expected_col in (
            ("mysql_singlestore", "orders_mysql", "order_id"),
            ("sqlserver", "orders_mssql", "tx_id"),
            ("oracle", "ORDERS_ORA", "CUST_ID"),
        ):
            mock_cur = MagicMock()
            mock_cur.fetchall.side_effect = [
                [("analytics", expected_tbl, "BASE TABLE")],
                [(expected_col, "BIGINT", "NO")],
            ]
            mock_con = MagicMock()
            mock_con.cursor.return_value = mock_cur
            with patch.object(sp07, "_is_driver_installed", return_value=True), \
                 patch.object(connector, "_open_remote_readonly_connection", return_value=mock_con):
                res = connector.discover_schemas_and_tables(
                    {"db_type": dtype, "host": "mock.invalid", "database": "dw"},
                    live_access=True, limit=10, offset=0,
                )
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["verification_mode"], "MOCK_DRIVER")
            self.assertEqual(res["verification_status"], "UNVERIFIED")
            self.assertEqual(res["tables"][0]["table"], expected_tbl)
            self.assertIsNone(res["tables"][0]["row_count"])  # No full-table COUNT(*)

        # ClickHouse client API (.query)
        ch_tbl_qr = MagicMock(result_rows=[("analytics", "events_ch", "MergeTree")])
        ch_col_qr = MagicMock(result_rows=[("event_id", "Nullable(String)", 1)])
        ch_con = MagicMock(spec=["query", "close"])
        ch_con.query.side_effect = [ch_tbl_qr, ch_col_qr]
        with patch.object(sp07, "_is_driver_installed", return_value=True), \
             patch.object(connector, "_open_remote_readonly_connection", return_value=ch_con):
            res_ch = connector.discover_schemas_and_tables(
                {"db_type": "clickhouse", "host": "mock.invalid", "database": "analytics"},
                live_access=True, limit=10, offset=0,
            )
        self.assertTrue(res_ch["ok"], res_ch)
        self.assertEqual(res_ch["verification_mode"], "MOCK_DRIVER")
        self.assertEqual(res_ch["verification_status"], "UNVERIFIED")
        self.assertEqual(res_ch["tables"][0]["table"], "events_ch")
        self.assertTrue(res_ch["tables"][0]["columns"][0]["nullable"])

    def test_system_info_and_ai_integrity_guards(self):
        """Kiểm tra system_info (SP-18.1, branch, SHA, DEMO) và các nguyên tắc AI (không trả giả khi chưa cấu hình)."""
        si = self.svc.system_info
        self.assertEqual(si["app_version"], "SP-18.3")
        self.assertEqual(si["runtime_mode"], "DEMO")
        self.assertIn("git_branch", si)
        self.assertIn("git_sha", si)
        self.assertEqual(self.svc.check_health()["system_info"]["app_version"], "SP-18.3")
        self.assertEqual(self.svc.get_bootstrap("sess-de-bank")["system_info"]["app_version"], "SP-18.3")
        # AI chưa cấu hình -> trả 412 AI_NOT_CONFIGURED (không tự fallback giả / không hardcode confidence!)
        ai_res = self.svc.diagnose_with_ai("sess-de-bank", "INC-003", prompt_text="Phân tích nguyên nhân")
        self.assertEqual(ai_res["status_code"], 412)
        self.assertEqual(ai_res.get("error_code"), "AI_NOT_CONFIGURED")
        self.assertNotIn("advice", ai_res)


if __name__ == "__main__":
    unittest.main()
