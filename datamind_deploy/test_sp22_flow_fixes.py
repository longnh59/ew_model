"""SP-22: lập lịch chịu lỗi, nhịp cuối tuần, ngưỡng người dùng nhập, kết nối có mật khẩu mã hóa, kiểm tra giám sát, AI ghi có cho phép."""
from __future__ import annotations

from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
for _p in (str(HERE.parent / "dq_ew"), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import om_ai_advisor as ai_adv
import om_rest_iam_catalog as rest_iam
import om_spm05_service as svc_mod
import openmetadata_adapter as om_adapter
import sp07_config_and_scheduler as sp07_mod
import sp08_runtime_core as sp08_core
import sp12_dq_collectors as col
import sp12a_llm_vault_and_providers as llm_mod
import sp21_om_governance as sp21_mod
import sp22_connections as sp22_conn
import sp22_rotate_vault_key as rotate_mod

VN = timezone(timedelta(hours=7))
ADMIN, DE = "sess-admin-sys", "sess-de-bank"
FQN = "dwh.banking.raw_banking_t02"
SECRET = "Mật khẩu ' rất\\ dài 9x"
DET = {"mad_z_thresh": 3.5, "min_sample_size": 30}


def _volume_status(values: dict[str, int], day: str, spec: dict | None = None) -> str:
    hist = [{"observed_for": d, "value": float(v), "denominator": v, "measured_at": d + "T23:00:00+07:00"} for d, v in sorted(values.items()) if d < day]
    return col.evaluate_dq_via_real_engine(
        monitor={"monitor_id": "M", "asset_fqn": "a.b.c", "alert_code": "DQ02-T01", "dq_code": "DQ-02", "tier": 3, "detector": "MAD",
                 "config": {"metric": "row_count", "rule_spec": spec or {}}},
        collected={"ok": True, "status": "OK", "observed_value": float(values[day]), "denominator": values[day], "observed_for": day,
                   "measured_at": day + "T23:00:00+07:00", "verified_history": hist},
        det_params=DET)["status"]


class TestDetection(unittest.TestCase):
    def setUp(self):
        # 31 ngày: ngày làm việc ~1000 dòng, cuối tuần ~400 dòng, ngày cuối cùng mất nửa dữ liệu
        self.days = {}
        for i in range(31):
            d = date(2026, 11, 28) + timedelta(days=i)
            self.days[d.isoformat()] = (400 if d.weekday() >= 5 else 1000) + (i * 7) % 23
        self.days["2026-12-28"] = 480

    def test_weekend_rhythm_is_not_an_incident_but_real_drop_is(self):
        alerts = [d for d in list(self.days)[10:] if _volume_status(self.days, d) in ("WARN", "FAIL")]
        self.assertEqual(alerts, ["2026-12-28"])

    def test_one_bad_day_does_not_hide_the_next_drop(self):
        # ISSUE-34: thứ Hai 07/12 chỉ có 400 dòng; thứ Hai 14/12 rơi xuống 480 vẫn phải báo
        days = {f"2026-12-{d:02d}": 1000 + d for d in range(1, 14)} | {"2026-12-07": 400, "2026-12-14": 480}
        self.assertIn(_volume_status(days, "2026-12-14"), ("WARN", "FAIL"))

    def test_saturday_and_sunday_may_differ(self):
        # Kỳ bị báo không vào lịch sử, đúng như bộ lập lịch: báo giả ở tuần đầu sẽ lặp lại mãi
        for start in (date(2026, 11, 2), date(2026, 11, 5)):
            seen, alerts = {}, []
            for i in range(56):
                d = start + timedelta(days=i)
                seen[d.isoformat()] = {5: 600, 6: 300}.get(d.weekday(), 1000) + (i * 7) % 23
                if _volume_status(seen, d.isoformat()) in ("WARN", "FAIL"):
                    alerts.append(d.isoformat())
                    del seen[d.isoformat()]
            self.assertEqual(alerts, [])

    def test_user_threshold_applies_before_history_is_long_enough(self):
        self.assertEqual(_volume_status({"2026-12-01": 5}, "2026-12-01", {"min_rows": 100}), "FAIL")
        self.assertEqual(_volume_status({"2026-12-01": 500}, "2026-12-01", {"min_rows": 100}), "PASS")
        self.assertEqual(_volume_status({"2026-12-01": 5}, "2026-12-01"), "INSUFFICIENT_DATA")

    def test_incident_text_is_plain_and_names_the_breached_limit(self):
        limit = col._static_threshold_status("DQ-02", {"min_rows": 1300}, 199.0)[1]
        self.assertEqual(col.plain_incident_text("DQ-02", 199.0, None, "2026-12-29", limit), "Kỳ 2026-12-29 có 199 dòng. Ngưỡng đã đặt: ít nhất 1.300 dòng.")
        self.assertEqual(col._static_threshold_status("DQ-03", {"warn_threshold": 0.01, "fail_threshold": 0.05}, 0.2), ("FAIL", "Ngưỡng đã đặt: cảnh báo khi trên 1%, sự cố khi trên 5%"))
        self.assertEqual(col.plain_incident_text("DQ-04", 0.0251, [0.0, 0.005], "K"), "Kỳ K có 2,51% dòng trùng khóa. Mức chấp nhận được: không quá 0,5%.")
        self.assertEqual(col.plain_incident_text("DQ-02", None, None, "K", limit), "")

    def test_threshold_input_is_checked(self):
        for spec in ({"warn_threshold": 0.5, "fail_threshold": 0.1}, {"warn_threshold": 5}, {"fail_threshold": -1}, {"fail_threshold": "abc"}, {"fail_threshold": float("nan")}):
            with self.assertRaises(ValueError, msg=spec):
                col.validate_structured_rule_spec("DQ-03", spec)

    def test_cccd_is_caught_and_large_amount_is_not(self):
        with self.assertRaises(ai_adv.SensitiveDataError):
            ai_adv.scan_for_sensitive_data({"note": "001202000123"})
        ai_adv.scan_for_sensitive_data({"note": "tổng tiền 185400000000"})


class _Base(unittest.TestCase):
    production = False

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.src = Path(self._tmp.name) / "src.db"
        with closing(sqlite3.connect(self.src)) as c, c:
            c.execute("CREATE TABLE don_hang (observed_for TEXT, ma TEXT, updated_at TEXT)")
            for i in range(20):
                d = (date(2026, 12, 2) + timedelta(days=i)).isoformat()
                c.executemany("INSERT INTO don_hang VALUES(?,?,?)", [(d, None if j < 2 else f"M{j}", d + "T20:00:00+07:00") for j in range(100)])
        self.svc = svc_mod.SPM05OperatorService(
            db_path=str(Path(self._tmp.name) / "ws.db"), clock=sp08_core.InjectableClock(datetime(2026, 12, 22, 7, 0, tzinfo=VN)))
        self.addCleanup(self.svc.close)
        self.svc.upsert_db_connection(ADMIN, {"conn_id": "CONN-T", "name": "Nguồn thử", "db_type": "sqlite", "path": str(self.src)})

    def map_table(self, fqn=FQN, table="don_hang", domain="banking"):
        r = self.svc.commit_om_import(ADMIN, {"conn_id": "CONN-T", "confirmed": True, "entities": [
            {"om_entity_id": f"ent-{table}", "fqn": fqn, "domain": domain, "owners": ["usr_de_bank"], "physical_schema": "main", "physical_table": table}]})
        self.assertIn(r["status_code"], (200, 201), r)

    def tpl(self, dq):
        return next(t for t in self.svc.catalog_doc["templates"] if t["dq_dimension"] == dq)

    def monitor(self, dq="DQ-03", **kw):
        t = self.tpl(dq)
        return {"monitor_id": "MON-T", "asset_fqn": FQN, "alert_code": t["alert_code"], "available_metrics": t["required_metrics"], "metric": t["required_metrics"][0],
                "name_vi": "Thử", "conn_id": "CONN-T", "table_name": "don_hang", "column_name": "ma", "mode": "SHADOW", **kw}


class TestScheduler(_Base):
    def test_one_broken_monitor_does_not_stop_the_cycle(self):
        for mid in ("MON-A", "MON-B"):
            self.assertEqual(self.svc.save_monitor(ADMIN, self.monitor(monitor_id=mid))["status_code"], 201)
        # Cấu hình hỏng nằm sẵn trong CSDL (lưu từ bản cũ), không đi qua kiểm tra đầu vào mới
        cfg = json.loads(self.svc.con.execute("SELECT config_json FROM spm05_monitor WHERE monitor_id='MON-A'").fetchone()[0])
        self.svc.con.execute("UPDATE spm05_monitor SET config_json=? WHERE monitor_id='MON-A'", (json.dumps({**cfg, "table_name": "sai tên;"}),))
        self.svc.con.commit()
        out = self.svc.scheduler.run_cycle()
        by_id = {r["monitor_id"]: r["status"] for r in out["results"]}
        self.assertEqual(by_id["MON-A"], "SHADOW_UNAVAILABLE")
        self.assertEqual(by_id["MON-B"], "SHADOW_INSUFFICIENT_DATA")

    def test_consecutive_n_holds_the_alert_until_confirmed(self):
        self.svc.save_monitor(ADMIN, self.monitor(consecutive_n=2, mode="ACTIVE", rule_spec={"fail_threshold": 0.01}))
        first = self.svc.scheduler.run_single_monitor("MON-T", observed_for="2026-12-20")
        second = self.svc.scheduler.run_single_monitor("MON-T", observed_for="2026-12-21")
        self.assertEqual((first["status"], second["status"]), ("BREACH_UNCONFIRMED", "ALERT_FAIL"))

    def test_trial_run_and_scheduler_reach_the_same_verdict(self):
        # ISSUE-32: cùng dữ liệu, cùng cấu hình thì chạy thử và lập lịch phải kết luận giống nhau ở từng kỳ
        for pattern in ("FP" * 7, "FFPFFFPPPFFPPF", "PPPPPPPPPPPFPF"):
            with self.subTest(pattern):
                days = [(date(2026, 12, 8) + timedelta(days=i)).isoformat() for i in range(14)]
                with closing(sqlite3.connect(self.src)) as c, c:
                    c.execute("DELETE FROM don_hang")
                    for d, p in zip(days, pattern):
                        c.executemany("INSERT INTO don_hang VALUES(?,?,?)", [(d, None if j < (30 if p == "F" else 2) else f"M{j}", d + "T20:00:00+07:00") for j in range(100)])
                body = self.monitor(monitor_id="MON-" + pattern, consecutive_n=2, mode="ACTIVE", rule_spec={"fail_threshold": 0.1})
                trial = self.svc.preview_monitor_wizard(ADMIN, {**body, "trial_run": True})["trial"]
                self.assertIn(self.svc.save_monitor(ADMIN, body)["status_code"], (200, 201))
                real = [self.svc.scheduler.run_single_monitor(body["monitor_id"], observed_for=d) for d in days]
                want = ["ALERT_" + p["status"] if p["outcome"] in ("OPEN", "MERGED") else "BREACH_UNCONFIRMED" if p["outcome"] else p["status"] for p in trial["periods"]]
                self.assertEqual([r["status"] for r in real], want)
                self.assertEqual(trial["would_open_incidents"], len({r["incident_id"] for r in real if r["incident_id"]}))
                self.assertEqual(trial["over_threshold"], pattern.count("F"))
                if pattern == "FP" * 7:
                    self.assertEqual((trial["would_alert"], trial["unconfirmed"]), (0, 7))

    def test_disabled_connection_skips_its_monitors(self):
        self.svc.save_monitor(ADMIN, self.monitor())
        self.assertEqual(self.svc.set_db_connection_state(ADMIN, "CONN-T", "disable")["status_code"], 200)
        self.assertEqual(self.svc.scheduler.run_single_monitor("MON-T", observed_for="2026-12-20")["status"], "SKIPPED_DISABLED")


class TestSp24Findings(_Base):
    def test_duplicates_are_a_rate_and_blank_limits_mean_what_the_form_shows(self):
        """1 dòng trùng trong 101 dòng: trước đây đo ra 1.0 (100%) và lượt đo thật dùng ngưỡng 0 dù form ghi 0,5%."""
        with closing(sqlite3.connect(self.src)) as c, c:
            c.execute("UPDATE don_hang SET ma='N' || rowid WHERE ma IS NULL")
            c.execute("INSERT INTO don_hang SELECT * FROM don_hang WHERE observed_for='2026-12-20' LIMIT 1")
        self.assertEqual(self.svc.save_monitor(ADMIN, self.monitor("DQ-04"))["status_code"], 201)
        ev = self.svc.scheduler.run_single_monitor("MON-T", observed_for="2026-12-20")["evaluated"]
        self.assertAlmostEqual(ev["observed_value"], 1 / 101, places=5)
        self.assertEqual((ev["status"], ev["threshold_text"]), ("FAIL", "RULE (DQ-04) warn>0.0, fail>0.005"), ev)
        self.assertEqual(self.svc.scheduler.run_single_monitor("MON-T", observed_for="2026-12-19")["evaluated"]["status"], "PASS")

    def test_run_is_limited_to_own_domains(self):
        # SP24-F06: kỹ sư Banking không chạy và không đọc được kết quả giám sát miền khác
        rows = self.svc.con.execute("SELECT monitor_id, domain FROM spm05_monitor").fetchall()
        other = next(r["monitor_id"] for r in rows if r["domain"] == "ecommerce")
        own = next(r["monitor_id"] for r in rows if r["domain"] == "banking")
        self.assertEqual(self.svc.run_single_monitor(DE, other)["status_code"], 403)
        self.assertEqual(self.svc.run_scheduler_cycle(DE, monitor_ids=[own, other])["status_code"], 403)
        self.assertEqual(self.svc.run_single_monitor(DE, own)["status_code"], 200)

    def test_owner_list_is_scoped_before_the_cut(self):
        # SP24-F14: 60 bảng miền khác đứng trước không được che bảng trong phạm vi
        own = self.svc.fixture["assets"].pop(FQN)
        for i in range(70):
            self.svc.fixture["assets"][f"x.{i}"] = {"fqn": f"x.{i}", "domain": "telecom", "owners": []}
        self.svc.fixture["assets"][FQN] = own
        with patch.object(self.svc.iam, "domain_in_scope", lambda u, d: d == "banking"):
            cc = self.svc.get_config_center(ADMIN)
        self.assertIn(FQN, [a["fqn"] for a in cc["assets_ownership"]])
        self.assertEqual(cc["assets_ownership_total"], sum(a["domain"] == "banking" for a in self.svc.fixture["assets"].values()))

    def test_verified_session_can_execute_in_production(self):
        # SP24-F11: bộ chạy nền không có phiên nên trước đây chặn mọi phương án ở production
        inc = self.svc.con.execute("SELECT incident_id FROM spm05_incident WHERE domain='banking' AND incident_status NOT IN ('RESOLVED','CLOSED')").fetchone()[0]
        pid = self.svc.create_action_plan(DE, inc, {"title": "Thử", "rollback_plan": "Không đổi dữ liệu", "submit_for_approval": True,
                                             "steps": [{"tool_code": "check_registered_source", "params": {"conn_id": "CONN-T"}, "label": "Nguồn"},
                                                       {"tool_code": "manual_review", "label": "Xem lại"}]})["plan_id"]
        self.assertEqual(self.svc.transition_action_plan(ADMIN, pid, "approve", reason="ok", expected_version=1)["status_code"], 200)
        run = lambda: self.svc.sp18_plans.enqueue_execution(ADMIN, pid, mode="REAL_EXECUTION", confirm_execution=True)
        self.svc.production_mode = True
        self.assertEqual(run()["error_code"], "UNVERIFIED_OM_USER_PERMISSIONS")
        real = self.svc.iam.authorize

        def verified(*a, **k):
            r = real(*a, **k)
            return {**r, "user": {**r["user"], "om_permissions_verified": True, "om_verified_until": until}} if r["allowed"] else r
        until = (datetime.now(VN) + timedelta(hours=1)).isoformat()
        gone = self.svc.config_store.get_connection("CONN-T")
        with patch.object(self.svc.iam, "authorize", verified), \
             patch.object(self.svc.config_store, "get_connection", return_value={**gone, "status": "DISABLED"}), \
             patch.object(self.svc.config_store, "test_saved_connection") as src:
            off = run()["run"]
        self.assertEqual(off["steps_result"][0]["status"], "FAILED")  # kết nối đã tắt: không mở, không kẹt ở RUNNING
        self.assertFalse(src.called)
        with patch.object(self.svc.iam, "authorize", verified), \
             patch.object(self.svc.config_store, "test_saved_connection", return_value={"ok": True, "mode": "live_access_verified"}) as src:
            got = run()["run"]
        self.assertTrue(src.call_args.kwargs["live_access"])  # SP24-F13: chỉ xem cấu hình thì CSDL máy chủ luôn "chưa xác minh"
        self.assertEqual(got["status"], "WAITING_MANUAL", got)
        row = dict(self.svc.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (got["run_id"],)).fetchone())
        self.assertTrue(self.svc.sp18_plans._validate_run_authorization_and_approval(row)[0])
        # Phiên tạo lượt chạy hết hạn: tiến trình nền dừng; người khác xác nhận thì giữ nguyên trạng thái; người tạo đăng nhập lại thì chạy tiếp
        self.svc.con.execute("UPDATE sp18_execution_run SET om_verified_until=? WHERE run_id=?", ((datetime.now(VN) - timedelta(minutes=1)).isoformat(), got["run_id"]))
        row = dict(self.svc.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (got["run_id"],)).fetchone())
        self.assertFalse(self.svc.sp18_plans._validate_run_authorization_and_approval(row)[0])
        confirm = lambda: self.svc.sp18_plans.confirm_manual_step(ADMIN, got["run_id"], step_id=got["steps_result"][1]["step_id"], note="đã xem")
        with patch.object(self.svc.iam, "authorize", lambda *a, **k: (lambda r: {**r, "user": {**r["user"], "user_id": "nguoi_khac"}})(verified(*a, **k))):
            self.assertEqual(confirm()["error_code"], "OM_REVERIFY_REQUIRED")
        with patch.object(self.svc.iam, "authorize", verified):
            self.assertEqual(confirm()["run"]["status"], "COMPLETED")

    def test_collectors_read_empty_partition(self):
        # SP24-F07, F08: đo qua SQL thật trên phân vùng rỗng
        with closing(sqlite3.connect(":memory:")) as con:
            con.execute("CREATE TABLE t(k TEXT, observed_for TEXT, updated_at TEXT)")
            con.execute("INSERT INTO t VALUES('a','2026-12-20','2026-12-20 20:00:00')")
            for code, metric, day, spec, want in (("DQ-02", "row_count", "2026-12-21", {"min_rows": 100}, "FAIL"),
                                                  ("DQ-02", "row_count", "2026-12-21", {}, "INSUFFICIENT_DATA"),
                                                  ("DQ-03", "missing_partitions", "2026-12-21", {}, "FAIL"),
                                                  ("DQ-03", "missing_partitions", "2026-12-20", {}, "PASS")):
                got = col.collect_and_compute_dq_on_connection(con, dialect="sqlite", conn_id="C", dq_code=code, table="t", column="k", metric=metric, observed_for=day, rule_spec=spec)
                ev = col.evaluate_dq_via_real_engine(
                    monitor={"monitor_id": "M", "asset_fqn": "a.t", "alert_code": code, "dq_code": code, "config": {"metric": metric, "rule_spec": spec}},
                    collected={**got, "observed_for": day}, det_params=DET)
                self.assertEqual(ev["status"], want)


class TestOwnerAndScope(_Base):
    def _own(self, *owners):
        self.svc.iam.teams_by_id["team_banking_ops"] = {"team_id": "team_banking_ops", "domain": "banking", "domains": ["banking"]}
        self.svc.lineage.teams["team_banking_ops"] = {}
        self.svc.fixture["assets"][FQN]["owners"] = list(owners)

    def test_team_owner_gets_the_incident(self):
        # ISSUE-31: nhóm là chủ sở hữu hợp lệ, không phải "người dùng ngừng hoạt động"
        self._own("team_banking_ops")
        body = self.monitor(mode="ACTIVE", rule_spec={"fail_threshold": 0.01})
        preview = self.svc.preview_monitor_wizard(ADMIN, body)
        self.assertEqual(preview["expected_recipients"], ["team_banking_ops"])
        self.assertFalse([w for w in preview["warnings"] if "phụ trách" in w])
        self.svc.save_monitor(ADMIN, body)
        run = self.svc.scheduler.run_single_monitor("MON-T", observed_for="2026-12-20")
        inc = self.svc.get_incident_detail(ADMIN, run["incident_id"])["incident"]
        self.assertEqual((inc["owner_id"], inc["assignee_id"], inc["assignee_type"], inc["team_id"]),
                         ("team_banking_ops", "team_banking_ops", "team", "team_banking_ops"))

    def test_owner_mix_and_fallback(self):
        route = lambda: self.svc.scheduler._resolve_owner_routing(FQN, "banking")
        self._own("usr_de_bank", "team_banking_ops")
        r = route()
        self.assertEqual((r["assignee_id"], r["team_id"], r["owner_status"]), ("usr_de_bank", "team_banking_ops", "MULTI_OWNER_ACTIVE"))
        self._own("nguoi_da_nghi")
        self.assertEqual((route()["owner_status"], route()["assignee_type"]), ("INACTIVE_OWNER_ONLY", "team"))
        self._own({"name": "nhom_da_xoa", "type": "team"})
        self.assertEqual(route()["owner_status"], "INACTIVE_OWNER_ONLY")
        self.svc.iam.users_by_id["team_banking_ops"] = {"user_id": "team_banking_ops", "active": True}
        self._own({"name": "team_banking_ops", "type": "team"})  # trùng tên người dùng: theo loại ghi trên OpenMetadata
        self.assertEqual((route()["assignee_id"], route()["assignee_type"]), ("team_banking_ops", "team"))
        # không nhóm nào có thật thì để trống cho quản trị viên giao, không bịa tên nhóm theo miền
        self._own()
        self.svc.fixture["assets"][FQN]["team_id"] = None
        self.svc.iam.teams_by_id.clear()
        self.assertEqual((route()["owner_status"], route()["assignee_id"]), ("MISSING_OWNER", None))
        self.svc.con.execute("UPDATE spm05_incident SET assignee_id='nguoi_da_nghi', assignee_type='user' WHERE incident_id='INC-001'")
        self.svc.reconcile_inactive_owners()
        inc = self.svc.get_incident_detail(ADMIN, "INC-001")["incident"]
        self.assertEqual((inc["assignee_id"], inc["assignment_status"]), (None, "UNASSIGNED"))

    def test_revoked_owner_is_skipped_in_preview_and_schedule(self):
        self._own("usr_de_bank")
        self.svc.iam.revoked_user_ids = {"usr_de_bank"}
        p = self.svc.preview_monitor_wizard(ADMIN, self.monitor())
        self.assertEqual(p["expected_recipients"], [self.svc.scheduler._resolve_owner_routing(FQN, "banking")["assignee_id"]])

    def test_shadow_measurement_counts_as_measured(self):
        self.svc.save_monitor(ADMIN, self.monitor(consecutive_n="2.0"))
        self.assertEqual(self.svc.get_sync_status(ADMIN)["tables"]["measured"], 0)
        self.svc.scheduler.run_single_monitor("MON-T", observed_for="2026-12-20")
        self.assertEqual(self.svc.get_sync_status(ADMIN)["tables"]["measured"], 1)
        self.assertEqual(self.svc.get_sync_status(DE)["status_code"], 403)

    def test_incident_total_hides_what_the_list_hides(self):
        # ISSUE-33: chặn một bảng thì tổng sự cố cũng phải giảm
        allow = self.svc.sp21.pdp.evaluate
        blocked = self.svc.get_my_workspace(ADMIN, scope="all")["items"][0]["asset_id"]
        deny = lambda subject, **kw: {**allow(subject, **kw), "allowed": False} if kw.get("asset_id") == blocked else allow(subject, **kw)
        before = self.svc.get_my_workspace(ADMIN, scope="all")
        with patch.object(self.svc.sp21.pdp, "evaluate", deny):
            ws = self.svc.get_my_workspace(ADMIN, scope="all")
        self.assertLess(ws["total"], before["total"])
        self.assertEqual(ws["provenance_summary"]["open_total"], ws["total"])

    def test_stable_needs_every_table_measured(self):
        # ISSUE-35
        state = lambda *a, inc=(): self.svc._domain_health_state([{"status": s, "monitored": m} for s, m in a], list(inc))
        for got, want in (
            (state(), "NO_ASSETS"), (state(("NOT_EVALUATED", False)), "NOT_MONITORED"), (state(("NOT_EVALUATED", True)), "NOT_EVALUATED"),
            (state(("INSUFFICIENT_DATA", True)), "LEARNING"), (state(("UNKNOWN", True)), "CANNOT_CHECK"), (state(("SHADOW", True)), "TRIAL"), (state(("PASS", True), ("NOT_EVALUATED", False)), "PARTIAL"),
            (state(("PASS", True)), "STABLE"), (state(("PASS", True), inc=[{"priority": "P2"}]), "ATTENTION"), (state(("FAIL", True)), "FAILING"),
            (state(inc=[{"priority": "P1"}]), "URGENT"),
        ):
            self.assertEqual(got, want)


class TestMonitorInput(_Base):
    def test_errors_point_to_the_field(self):
        for change, field in (
            ({"table_name": "khong_co"}, "table_name"), ({"column_name": "khong_co"}, "column_name"), ({"column_name": ""}, "column_name"),
            ({"column_name": "ma; DROP"}, "column_name"), ({"partition_col": "ngay"}, "partition_col"), ({"watermark_col": "luc"}, "watermark_col"),
            ({"consecutive_n": 0}, "consecutive_n"), ({"consecutive_n": 99}, "consecutive_n"),
        ):
            r = self.svc.save_monitor(ADMIN, self.monitor(**change))
            self.assertEqual(r["status_code"], 400, (change, r))
            self.assertIn(field, r["field_errors"], change)

    def test_trial_run_reads_real_rows_and_writes_only_an_audit_line(self):
        before = self.svc.con.total_changes
        r = self.svc.preview_monitor_wizard(ADMIN, self.monitor(trial_run=True))
        self.assertTrue(r["trial"]["ok"], r["trial"])
        self.assertEqual((len(r["trial"]["periods"]), r["trial"]["latest_period"]["value"], r["trial"]["latest_period"]["rows"]), (14, 0.02, 100))
        self.assertEqual(self.svc.con.total_changes, before + 1)
        self.assertIn("monitor_trial_run", "\n".join(self.svc.con.iterdump()))

    def test_active_needs_a_verified_connection(self):
        self.svc.upsert_db_connection(ADMIN, {"conn_id": "CONN-X", "name": "x", "db_type": "postgresql", "host": "127.0.0.1", "port": 1, "database": "d", "username": "u"})
        r = self.svc.save_monitor(ADMIN, self.monitor(conn_id="CONN-X", mode="ACTIVE"))
        self.assertEqual((r["status_code"], r["error_code"]), (409, "CONNECTION_NOT_VERIFIED"))


class TestReservedDsn(unittest.TestCase):
    def test_every_host_in_the_dsn_is_checked(self):
        for params in ({"host": "127.0.0.1,169.254.169.254"}, {"host": "db", "hostaddr": "169.254.169.254"}):
            with self.assertRaises(ValueError), patch.object(sp22_conn.socket, "getaddrinfo", lambda h, *a, **k: [(0, 0, 0, "", (h if h[0].isdigit() else "10.0.0.1", 0))]):
                sp22_conn.refuse_reserved_dsn(params)
        sp22_conn.refuse_reserved_dsn({"host": "/var/run/postgresql"})


class TestConnectionSecret(_Base):
    PG = {"conn_id": "CONN-PG", "name": "Kho", "db_type": "postgresql", "host": "10.0.0.9", "port": 5432, "database": "dwh", "username": "ro"}

    def _dump(self):
        return "\n".join(self.svc.con.iterdump())

    def test_password_is_encrypted_never_returned_and_bound_to_the_connection(self):
        r = self.svc.upsert_db_connection(ADMIN, {**self.PG, "password": SECRET})
        self.assertEqual(r["status_code"], 201)
        views = json.dumps([r, self.svc.get_sources_overview(ADMIN), self.svc.get_config_center(ADMIN)], ensure_ascii=False, default=str)
        self.assertTrue(r["connection"]["password_saved"])
        for blob in (views, self._dump()):
            self.assertNotIn(SECRET, blob)
            self.assertNotIn(SECRET[-4:], blob)
        store = self.svc.config_store
        cfg = store.runtime_config(store.get_connection("CONN-PG"))
        self.assertEqual(cfg[sp22_conn.RUNTIME_SECRET_KEY].reveal(), SECRET)
        self.assertNotIn(SECRET, repr(cfg))
        # Chép bản mã sang kết nối khác thì không giải mã được
        self.svc.upsert_db_connection(ADMIN, {**self.PG, "conn_id": "CONN-PG2", "password": "khac"})
        self.svc.con.execute("UPDATE sp22_db_connection_secret SET (nonce_b64,ciphertext_b64,tag_b64,aad_hash)=(SELECT nonce_b64,ciphertext_b64,tag_b64,aad_hash FROM sp22_db_connection_secret WHERE conn_id='CONN-PG') WHERE conn_id='CONN-PG2'")
        with self.assertRaises(ValueError):
            store.runtime_config(store.get_connection("CONN-PG2"))

    def test_moving_the_target_needs_the_password_again_and_new_password_voids_old_test(self):
        self.svc.upsert_db_connection(ADMIN, {**self.PG, "password": SECRET})
        moved = self.svc.upsert_db_connection(ADMIN, {**self.PG, "host": "evil.example"})
        self.assertEqual((moved["status_code"], moved["field"]), (400, "password"))
        probe = self.svc.probe_db_connection(ADMIN, {**self.PG, "host": "evil.example"})
        self.assertEqual((probe["status_code"], probe["field"]), (400, "password"))
        self.assertEqual(self.svc.upsert_db_connection(ADMIN, {**self.PG, "name": "Đổi tên"})["status_code"], 201)
        self.svc.con.execute("UPDATE sp07_db_connection SET verification_status='VERIFIED_REMOTE' WHERE conn_id='CONN-PG'")
        self.svc.upsert_db_connection(ADMIN, {**self.PG, "password": "moi"})
        self.assertEqual(self.svc.config_store.get_connection("CONN-PG")["verification_status"], "UNVERIFIED")

    def test_tls_level_reaches_the_driver_and_lowering_it_needs_the_password(self):
        self.assertEqual(self.svc.upsert_db_connection(ADMIN, {**self.PG, "tls": "khong-co"})["field"], "tls")
        self.assertEqual(self.svc.upsert_db_connection(ADMIN, {**self.PG, "tls": "verify", "password": SECRET})["status_code"], 201)
        self.assertEqual(self.svc.upsert_db_connection(ADMIN, self.PG)["field"], "password")  # hạ mức mã hóa thì mật khẩu đã lưu không tự gửi đi
        cfg = self.svc.config_store.get_connection("CONN-PG")["config"]
        self.assertEqual(sp22_conn.tls_options("postgresql", cfg["tls"])["sslmode"], "verify-full")
        self.assertEqual(sp22_conn.tls_options("postgresql", ""), {})
        self.assertEqual([sp22_conn.tls_options("mysql_singlestore", m)["ssl"].check_hostname for m in ("require", "verify")], [False, True])
        self.assertEqual([sp22_conn.tls_options("clickhouse", m)["verify"] for m in ("require", "verify")], [False, True])
        for msg, want in (("certificate verify failed: Hostname mismatch", "tls"), ("server does not support SSL, but SSL was required", "tls"),
                          ('no pg_hba.conf entry for host "h", user "u", database "d", no encryption', "tls"), ('no pg_hba.conf entry for host "h", SSL encryption', "host")):
            self.assertEqual(sp22_conn.explain_failure(msg)[0], want, msg)

    def test_without_master_key_nothing_is_saved(self):
        with patch.dict(os.environ, {k: "" for k in ("EW_AI_VAULT_MASTER_KEY", "EW_AI_VAULT_KEY_FILE")}):
            self.svc.config_store.vault = llm_mod.CredentialVault(state_dir=None, production_mode=True)
            r = self.svc.upsert_db_connection(ADMIN, {**self.PG, "password": SECRET})
        self.assertEqual((r["status_code"], r["field"]), (400, "password"))
        self.assertIsNone(self.svc.config_store.get_connection("CONN-PG"))

    def test_probe_before_save_reports_steps_and_hides_internal_ip(self):
        ok = self.svc.probe_db_connection(ADMIN, {"db_type": "sqlite", "path": str(self.src)})
        self.assertTrue(ok["ok"])
        self.assertEqual([s["key"] for s in ok["steps"]], ["driver", "server", "login", "read_only", "tables"])
        self.assertEqual(ok["tables"][0]["table"], "don_hang")
        with patch("sp07_config_and_scheduler._is_driver_installed", return_value=True), \
             patch("socket.create_connection", side_effect=OSError("connection to 10.0.0.9 port 5432 refused")):
            bad = self.svc.probe_db_connection(ADMIN, {**self.PG, "password": SECRET})
        self.assertEqual((bad["ok"], bad["field"]), (False, "port"))
        self.assertNotIn("10.0.0.9", json.dumps(bad))
        self.assertIsNone(self.svc.config_store.get_connection("CONN-PG"))
        self.assertEqual(self.svc.probe_db_connection(DE, self.PG)["status_code"], 403)

    def test_connection_in_use_cannot_be_deleted(self):
        self.svc.save_monitor(ADMIN, self.monitor())
        self.assertEqual(self.svc.set_db_connection_state(ADMIN, "CONN-T", "delete")["status_code"], 409)
        self.svc.mutate_monitor_state(ADMIN, "MON-T", "disable")
        self.assertEqual(self.svc.set_db_connection_state(ADMIN, "CONN-T", "delete")["status_code"], 200)
        self.assertEqual(self.svc.set_db_connection_state(DE, "CONN-T", "delete")["status_code"], 403)

    def test_config_check_does_not_hide_a_live_result(self):
        self.svc.probe_saved_db_connection(ADMIN, "CONN-T")
        self.svc.test_db_connection(ADMIN, "CONN-T", live_access=False)
        con = next(c for c in self.svc.get_sources_overview(ADMIN)["connections"] if c["conn_id"] == "CONN-T")
        self.assertEqual(con["access_status"], "VERIFIED_LOCAL")


    def test_master_key_rotation_is_all_or_nothing(self):
        for cid, pw in (("CONN-A", "mật khẩu A"), ("CONN-B", "mk-b")):
            self.svc.upsert_db_connection(ADMIN, {"conn_id": cid, "name": cid, "db_type": "postgresql", "host": "pg.internal", "database": "d", "username": "u", "password": pw})
        self.svc.create_my_ai_connection(DE, {"name": "LLM", "provider_id": "openai", "api_key": "sk-thu-123456", "model_id": "m"})
        store, old, new = self.svc.config_store, self.svc.config_store.vault, llm_mod.CredentialVault(master_key_override=b"n" * 32)
        read = lambda cid: store.runtime_config(store.get_connection(cid))[sp22_conn.RUNTIME_SECRET_KEY].reveal()
        count = {"sp22_db_connection_secret": 2, "ai_credential_reference": 1}
        self.assertEqual(rotate_mod.process_secrets(self.svc.con, old), count)
        tag = self.svc.con.execute("SELECT tag_b64 FROM sp22_db_connection_secret WHERE conn_id='CONN-B'").fetchone()[0]
        self.svc.con.execute("UPDATE sp22_db_connection_secret SET tag_b64='AAAAAAAAAAAAAAAAAAAAAA==' WHERE conn_id='CONN-B'")
        self.svc.con.commit()
        with self.assertRaises(llm_mod.VaultCryptoError):
            rotate_mod.process_secrets(self.svc.con, old, new)
        self.assertEqual(read("CONN-A"), "mật khẩu A")  # một mục hỏng thì mọi mục giữ nguyên khóa cũ
        self.svc.con.execute("UPDATE sp22_db_connection_secret SET tag_b64=? WHERE conn_id='CONN-B'", (tag,))
        self.svc.con.commit()
        self.assertEqual(rotate_mod.process_secrets(self.svc.con, old, new), count)
        with self.assertRaises(ValueError):
            read("CONN-A")
        store.vault = new
        self.assertEqual((read("CONN-A"), read("CONN-B")), ("mật khẩu A", "mk-b"))


class _FakeOM(om_adapter.OpenMetadataAdapter):
    """OpenMetadata giả: đổi `data` để mô phỏng thay đổi giữa hai lần làm mới."""
    def __init__(self):
        super().__init__(base_url="http://om.invalid", jwt_token="t")
        self.down, self.lineage_calls = False, 0
        table = lambda i: {"id": f"t{i}", "name": f"b{i}", "fullyQualifiedName": f"s.d.main.b{i}", "domains": [{"id": "d1", "name": "banking", "type": "domain"}], "owners": [], "tags": [], "columns": []}
        self.data = {
            "domains": [{"id": "d1", "name": "banking"}], "roles": [{"id": "r1", "name": "Admin"}],
            "teams": [{"id": "g1", "name": "doi_a", "teamType": "Group"}],
            "users": [{"id": n, "name": n, "email": f"{n}@x.test", "isActive": True, "teams": [{"id": "g1", "name": "doi_a"}], "roles": []} for n in ("an", "binh")],
            "tables": [table(1), table(2)], "pipelines": [], "dashboards": [], "dataQuality/testCases": []}

    def _req(self, method, path, *a, **kw):
        if self.down:
            raise RuntimeError("OpenMetadata không phản hồi")
        name = path.split("?")[0].strip("/")
        if name == "system/version":
            return {"version": "2.1.2"}
        if name.startswith("lineage"):
            self.lineage_calls += 1
            return {"entity": {"id": "t1", "fullyQualifiedName": "s.d.main.b1"}, "nodes": [], "upstreamEdges": [], "downstreamEdges": []}
        # OpenMetadata thật bỏ các trường quan hệ nếu không được yêu cầu qua `fields`
        asked = urllib.parse.parse_qs(urllib.parse.urlsplit(path).query).get("fields", [""])[0].split(",")
        hidden = {"teams", "roles", "domains", "owners", "tags", "columns", "parents", "defaultRoles", "policies"} - set(asked)
        return {"data": [{k: v for k, v in row.items() if k not in hidden} for row in json.loads(json.dumps(self.data[name]))], "paging": {}}


class TestOmRefresh(unittest.TestCase):
    def setUp(self):
        self.om = _FakeOM()
        self.clock = sp08_core.InjectableClock(datetime(2026, 12, 22, 7, 0, tzinfo=VN))
        self.svc = svc_mod.SPM05OperatorService(db_path=":memory:", clock=self.clock, rest_iam_catalog=rest_iam.OpenMetadataRestIamCatalog(self.om))
        self.addCleanup(self.svc.close)

    def decision(self):
        return self.svc.sp21.pdp.evaluate({**self.svc.iam.users_by_id["an"], "active": True, "authenticated": True}, asset_id="default:table:t1", action="view_asset", context={"now_ms": self.clock.now_ms()})["reason_code"]

    def test_refresh_extends_expiry_and_rewrites_only_on_change(self):
        first = self.svc.refresh_openmetadata()
        calls = self.om.lineage_calls
        self.clock.advance(seconds=200)
        second = self.svc.refresh_openmetadata()
        self.assertEqual((second.get("unchanged"), second["snapshot_id"]), (True, first["snapshot_id"]))
        self.clock.advance(seconds=200)  # 400 giây sau lần đầu, 200 giây sau lần làm mới
        self.assertNotEqual(self.decision(), "POLICY_SNAPSHOT_EXPIRED")
        self.assertEqual((self.om.lineage_calls, len(self.svc.iam.lineage_by_fqn)), (calls, 2))  # không đọc lại và không làm mất lineage
        self.om.data["users"].pop()  # binh bị xóa trên OpenMetadata
        self.om.data["tables"].pop()
        self.assertFalse(self.svc.refresh_openmetadata().get("unchanged"))
        self.assertNotIn("binh", self.svc.iam.users_by_id)
        self.assertTrue(self.svc.sp21.org.get_user_lifecycle("binh", om_instance="default")["deleted"])
        self.assertEqual(self.svc.sp21.catalog.get_asset_by_id("default:table:t2")["catalog_status"], "DELETED_IN_OM")

    def test_snapshot_and_catalog_keep_relations_that_real_om_hides(self):
        self.om.data["teams"][0].update(defaultRoles=[{"id": "r1", "name": "Admin"}], domains=[{"id": "d1", "name": "banking"}])
        self.svc.refresh_openmetadata()
        self.assertEqual(self.svc.sp21.org.get_user_effective_teams("an", om_instance="default"), ["g1"])
        self.assertIn("Admin", self.svc.sp21.org.get_user_effective_roles("an", om_instance="default"))
        self.assertEqual(self.svc.fixture["assets"]["s.d.main.b1"]["domain"], "banking")

    def test_one_table_is_one_asset_and_old_rows_follow(self):
        self.svc.con.execute("INSERT INTO spm05_monitor(monitor_id,alert_code,dq_code,name_vi,asset_fqn,domain,detector,mode,tier,config_json,version,history_json,created_by,updated_at,asset_id) "
                             "VALUES('MON-CU','DQ03-T01','DQ-03','Cũ','s.d.main.b1','','X','SHADOW',3,'{}',1,'[]','t','2026-12-01','t1')")
        self.svc.refresh_openmetadata()
        ids = {a["asset_id"] for a in self.svc.fixture["assets"].values()}
        self.assertEqual(ids, {a["asset_id"] for a in self.svc.sp21.catalog.list_assets()})
        row = self.svc.con.execute("SELECT asset_id, domain FROM spm05_monitor WHERE monitor_id='MON-CU'").fetchone()
        self.assertEqual((row["asset_id"], row["domain"]), ("default:table:t1", "banking"))

    def test_old_om_rejecting_domains_field_still_syncs(self):
        real = self.om._req
        def v1(method, path, *a, **kw):
            if path.startswith("/tables") and "domains" in urllib.parse.unquote(path):
                raise urllib.error.HTTPError(path, 400, "Invalid field name", {}, None)
            return real(method, path, *a, **kw)
        with patch.object(self.om, "_req", v1):
            self.assertEqual(self.svc.iam.sync_all(include_lineage=False)["tables"], 2)

    def test_permission_lookup_matches_the_real_session(self):
        self.om.data["users"][0]["isAdmin"] = True
        self.om.data["users"][1]["roles"] = [{"id": "r1", "name": "DataEngineer"}]
        self.om.data["users"][1]["domains"] = [{"id": "d1", "name": "banking"}]
        self.svc.refresh_openmetadata()
        self.svc.production_mode = True
        self.addCleanup(setattr, self.svc, "production_mode", False)
        me = {**self.svc.iam.users_by_id["an"], "om_permissions_verified": True}
        ask = lambda uid: self.svc.sp21.pdp.explain_access(me, target_user_id=uid, asset_id="default:table:t1", context={"now_ms": self.clock.now_ms()})
        self.assertEqual((ask("an")["allowed"], ask("an")["verification_mode"]), (True, "OM_SESSION"))
        self.assertTrue(ask("binh")["allowed"])
        self.assertIn("đăng nhập", ask("binh")["reason_vi"])
        self.svc.iam.revoked_user_ids.add("binh")
        self.assertFalse(ask("binh")["allowed"])

    def test_incremental_sync_is_not_taken_as_a_full_copy(self):
        self.svc.refresh_openmetadata()
        self.om.data["users"].pop()
        self.svc.sp21.catalog.sync_from_adapter(self.om, om_instance="default", mode="incremental", now_ms=self.clock.now_ms())
        self.assertFalse(self.svc.refresh_openmetadata().get("unchanged"))
        self.assertTrue(self.svc.sp21.org.get_user_lifecycle("binh", om_instance="default")["deleted"])

    def test_slow_refresh_cannot_overwrite_a_newer_sync(self):
        self.svc.refresh_openmetadata()
        reading, go, real = threading.Event(), threading.Event(), self.om._req
        def slow(method, path, *a, **kw):
            res = real(method, path, *a, **kw)
            if threading.current_thread() is bg and path.startswith("/dashboards") and not reading.is_set():
                reading.set()
                go.wait(5)
            return res
        def manual():  # quản trị viên khóa tài khoản rồi bấm đồng bộ
            with self.svc._om_sync_lock:
                self.svc.refresh_openmetadata()
        self.om._req = slow
        bg = threading.Thread(target=self.svc.refresh_openmetadata)
        bg.start()
        self.assertTrue(reading.wait(5))
        self.om.data["users"][1]["isActive"] = False
        man = threading.Thread(target=manual)
        man.start()
        go.set()
        bg.join(5)
        man.join(5)
        self.assertFalse(self.svc.iam.users_by_id["binh"]["active"])
        self.assertFalse(self.svc.sp21.org.get_user_lifecycle("binh", om_instance="default")["active"])

    def test_refresh_loop_survives_a_config_read_error(self):
        with patch.object(self.svc.config_store, "get_section", side_effect=RuntimeError("x")), self.assertLogs("om_spm05_service", "ERROR"):
            self.svc.start_om_refresh()
            self.svc._om_refresh_thread.join(1.5)
        self.assertTrue(self.svc._om_refresh_thread.is_alive())

    def test_outage_denies_after_ttl_even_across_restart(self):
        self.svc.refresh_openmetadata()
        self.om.down = True
        with self.assertRaises(RuntimeError):
            self.svc.refresh_openmetadata()
        self.assertNotEqual(self.decision(), "POLICY_SNAPSHOT_EXPIRED")
        self.clock.advance(seconds=sp21_mod.SNAPSHOT_TTL_S + 1)
        self.assertEqual(self.decision(), "POLICY_SNAPSHOT_EXPIRED")
        self.svc.sp21.pdp._snapshot_expiry_by_instance.clear()  # tiến trình mới chưa nhớ gì
        with self.assertLogs("om_spm05_service", "ERROR"):
            self.svc.start_om_refresh()
            self.svc._om_refresh_stop.set()
            self.svc._om_refresh_thread.join(10)
        self.assertEqual(self.decision(), "POLICY_SNAPSHOT_EXPIRED")


class TestAIWrites(_Base):
    PLAN = {"action": "create_plan", "title": "Nạp lại dữ liệu ngày 20/12", "steps": [{"label": "Báo đội nguồn", "tool_code": "manual_review"}, {"label": "Đo lại", "tool_code": "remeasure_monitor_period", "params": {"observed_for": "1999-01-01"}}],
            "stop_conditions": "Số dòng lệch", "rollback_plan": "Khôi phục phân vùng cũ"}

    def setUp(self):
        super().setUp()
        self.inc = self.svc.con.execute("SELECT incident_id FROM spm05_incident WHERE domain='banking' AND incident_status NOT IN ('RESOLVED','CLOSED') LIMIT 1").fetchone()[0]
        r = self.svc.create_my_ai_connection(DE, {"name": "LLM", "provider_id": "ollama", "endpoint_url": "http://127.0.0.1:11434", "model_id": "m", "is_default": True})
        self.assertIn(r["status_code"], (200, 201), r)

    def ask(self, payload, *, agent="lap-phuong-an", session=DE):
        text = "Tôi đề nghị như sau." + (f"\n```ew-write\n{payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)}\n```" if payload else "")
        with patch.object(llm_mod, "call_provider_chat", return_value={"content": text, "usage": {}, "latency_ms": 1.0, "request_id": "r"}) as call:
            r = self.svc.send_incident_ai_chat(session, self.inc, prompt_text="Lập phương án", agent_id=agent)
        self.assertEqual(r["status_code"], 200, r)
        self.system_prompt = call.call_args.kwargs["messages"][0]["content"]
        return r["message"]

    def plans(self):
        return self.svc.con.execute("SELECT COUNT(*) FROM sp18_plan_revision WHERE incident_id=?", (self.inc,)).fetchone()[0]

    def decide(self, req, decision="approve", session=DE, **kw):
        return self.svc.ai_writes.decide(session, req["request_id"], {"decision": decision, "payload_hash": req["payload_hash"], **kw})

    def test_a_reply_cut_by_the_token_limit_says_so(self):
        """DEC-76: khối đề nghị ghi bị cắt thì phải nói nguyên nhân thật, không báo JSON hỏng."""
        for obj in ({"choices": [{"finish_reason": "length"}]}, {"type": "message_delta", "delta": {"stop_reason": "max_tokens"}}, {"stop_reason": "max_tokens"},
                    {"candidates": [{"finishReason": "MAX_TOKENS"}]}, {"done_reason": "length"}):
            self.assertTrue(llm_mod._was_cut(obj), obj)
        for obj in ({"choices": [{"finish_reason": "stop"}]}, {"choices": []}, {"delta": None}, {}):
            self.assertFalse(llm_mod._was_cut(obj), obj)
        with patch.object(llm_mod, "call_provider_chat", return_value={"content": 'Đề nghị\n```ew-write\n{"action": "create', "cut": True, "usage": {}, "latency_ms": 1.0, "request_id": "r"}):
            msg = self.svc.send_incident_ai_chat(DE, self.inc, prompt_text="Lập phương án", agent_id="lap-phuong-an")["message"]
        self.assertIn("bị cắt giữa chừng", msg["content"])
        self.assertEqual((msg["write_error"], msg["write_request"]), ("", None))

    def test_nothing_is_written_until_the_user_allows_it(self):
        n = self.plans()
        msg = self.ask(self.PLAN)
        req = msg["write_request"]
        self.assertNotIn("ew-write", msg["content"])
        self.assertEqual((req["state"], self.plans()), ("PENDING", n))
        self.assertEqual(self.decide(req, session=ADMIN)["status_code"], 403)
        self.assertEqual(self.decide(req, payload_hash="x")["status_code"], 409)
        done = self.decide(req)
        self.assertEqual((done["status_code"], done["request"]["state"], self.plans()), (200, "APPROVED", n + 1))
        plan = self.svc.sp18_plans.get_latest_revision(done["plan_id"])
        self.assertEqual((plan["title"], plan["state"], plan["proposer_id"]), (self.PLAN["title"], "DRAFT", "usr_de_bank"))
        self.assertNotEqual(plan["steps"][1]["params"]["observed_for"], "1999-01-01")
        self.assertEqual(self.decide(req)["status_code"], 409)
        self.assertEqual(self.plans(), n + 1)
        acts = [r[0] for r in self.svc.con.execute("SELECT action FROM spm05_audit WHERE target_id=? ORDER BY rowid", (req["request_id"],))]
        self.assertEqual(acts, ["ai_write_requested", "ai_write_approved"])

    def test_update_submit_and_stale_version(self):
        pid = self.decide(self.ask(self.PLAN)["write_request"])["plan_id"]
        up = self.ask({"action": "update_plan", "plan_id": pid, "summary": "Bản sửa"})["write_request"]
        old = self.ask({"action": "submit_plan", "plan_id": pid})["write_request"]
        self.assertEqual(self.decide(up)["status_code"], 200)
        self.assertEqual(self.decide(old)["status_code"], 409)
        self.assertEqual(self.decide(self.ask({"action": "submit_plan", "plan_id": pid})["write_request"])["status_code"], 200)
        plan = self.svc.sp18_plans.get_latest_revision(pid)
        self.assertEqual((plan["state"], plan["summary"]), ("PENDING_APPROVAL", "Bản sửa"))
        self.assertEqual(self.svc.transition_action_plan(DE, pid, "approve")["status_code"], 403)

    def test_bad_proposals_are_refused_with_a_reason(self):
        sql = {**self.PLAN, "steps": [{"label": "DELETE FROM don_hang", "tool_code": "manual_review"}]}
        for bad in ("{hỏng", {"action": "approve_plan"}, sql, {"action": "update_plan", "plan_id": "PLAN-LA", "title": "x"}, {**self.PLAN, "summary": "CCCD 001202000123"}):
            msg = self.ask(bad)
            self.assertIsNone(msg["write_request"], bad)
            self.assertTrue(msg["write_error"], bad)

    def test_agent_config_limits_tools_and_writes(self):
        self.assertIn("không được phép", self.ask(self.PLAN, agent="kiem-chung")["write_error"])
        req = self.ask(self.PLAN)["write_request"]
        agents = self.svc.config_store.get_section("remediation_agents")["value"]["agents"]
        agents[1]["allowed_writes"] = []
        self.assertEqual(self.svc.update_config_section(DE, "remediation_agents", {"agents": agents}, reason="x")["status_code"], 403)
        self.assertEqual(self.svc.update_config_section(ADMIN, "remediation_agents", {"agents": agents}, reason="Tắt ghi")["status_code"], 200)
        self.assertEqual(self.decide(req)["error_code"], "AGENT_WRITE_REVOKED")
        self.assertIn("chưa dùng được", self.ask(self.PLAN)["write_error"])
        self.assertNotIn("ew-write", self.system_prompt)
        agents[0]["allowed_tools"] = ["xoa_bang"]
        self.assertEqual(self.svc.update_config_section(ADMIN, "remediation_agents", {"agents": agents}, reason="x")["status_code"], 400)

    def test_without_agent_the_assistant_stays_read_only(self):
        with patch.object(llm_mod, "call_provider_chat", return_value={"content": "Trả lời", "usage": {}, "latency_ms": 1.0, "request_id": "r"}) as call:
            self.svc.send_incident_ai_chat(DE, self.inc, prompt_text="Vì sao?")
        self.assertNotIn("ew-write", call.call_args.kwargs["messages"][0]["content"])


    def test_plan_with_personal_data_is_not_sent_to_the_model(self):
        pid = self.decide(self.ask(self.PLAN)["write_request"])["plan_id"]
        self.assertEqual(self.svc.sp18_plans.update_plan_draft(DE, pid, {"summary": "Gọi nguyen.van.a@congty.vn 0912345678"})["status_code"], 200)
        self.ask(self.PLAN)
        self.assertIn(pid, self.system_prompt)
        self.assertNotIn("congty.vn", self.system_prompt)
        self.assertNotIn("0912345678", self.system_prompt)

    def test_user_sees_everything_that_will_be_written(self):
        req = self.ask(self.PLAN)["write_request"]
        plan = self.svc.sp18_plans.get_latest_revision(self.decide(req)["plan_id"])
        self.assertEqual({k: plan[k] for k in req["payload"] if k != "steps"}, {k: v for k, v in req["payload"].items() if k != "steps"})
        self.assertLessEqual({"summary", "hypothesis", "success_criteria"}, set(req["payload"]))

    def test_request_expires_when_the_incident_closes(self):
        req, n = self.ask(self.PLAN)["write_request"], self.plans()
        self.svc.con.execute("UPDATE spm05_incident SET incident_status='RESOLVED' WHERE incident_id=?", (self.inc,))
        self.assertTrue(self.svc.ai_writes.list_for_incident(DE, self.inc)["requests"][0]["expired"])
        self.assertEqual((self.decide(req)["error_code"], self.plans()), ("WRITE_REQUEST_EXPIRED", n))
        self.assertEqual(self.decide(req, "reject")["request"]["state"], "REJECTED")

    def test_nobody_who_wrote_a_version_can_approve(self):
        pid = self.decide(self.ask(self.PLAN)["write_request"])["plan_id"]
        self.svc.sp18_plans.update_plan_draft(ADMIN, pid, {"stop_conditions": "Dừng khi nguồn lỗi", "rollback_plan": "Giữ nguyên dữ liệu"})
        self.svc.sp18_plans.update_plan_draft(DE, pid, {"summary": "Sửa một chữ"})  # sửa sau cùng không xóa vai trò tác giả của quản trị viên
        self.assertEqual(self.svc.transition_action_plan(DE, pid, "submit")["status_code"], 200)
        r = self.svc.transition_action_plan(ADMIN, pid, "approve")
        self.assertEqual(r["status_code"], 403)
        self.assertIn("đã sửa", r["error"])


class TestMonitorBypass(_Base):
    def test_rollback_does_not_switch_on_without_permission(self):
        self.svc.config_store.probe_saved_connection("CONN-T")
        self.assertIn(self.svc.save_monitor(ADMIN, self.monitor())["status_code"], (200, 201))
        for act in ("activate", "disable"):
            self.assertEqual(self.svc.mutate_monitor_state(ADMIN, "MON-T", act)["status_code"], 200)
        for act in ("clone", "rollback"):
            self.assertEqual(self.svc.mutate_monitor_state(DE, "MON-T", act)["error_code"], "TABLE_NOT_MAPPED")
        self.map_table()
        self.assertEqual(self.svc.mutate_monitor_state(DE, "MON-T", "rollback")["mode"], "SHADOW")

    def test_second_table_is_required_and_read_from_the_checked_schema(self):
        for dq, spec, field in (("DQ-07", {}, "dim_table"), ("DQ-11", {}, "target_table"), ("DQ-06", {"consistency_type": "cross_table_compare"}, "target_table"), ("DQ-06", {"consistency_type": "detail_vs_summary_sum"}, "summary_table")):
            self.assertIn(field, self.svc.preview_monitor_wizard(ADMIN, self.monitor(dq, rule_spec=spec))["field_errors"])
            sql, _ = col.build_pushdown_sql_preview(db_type="postgresql", dq_code=dq, table="don", schema="sales", rule_spec={**spec, field: "luong"})
            self.assertIn('"sales"."luong"', sql)

    def test_engineer_cannot_read_another_table_or_a_disabled_connection(self):
        # DEC-69: chưa gắn thì kỹ sư không đo được, kể cả khi tên bảng trùng; quản trị viên vẫn đo được
        for name in ("don_hang", FQN.split(".")[-1]):
            self.assertEqual(self.svc.preview_monitor_wizard(DE, self.monitor(table_name=name, trial_run=True))["error_code"], "TABLE_NOT_MAPPED")
        self.assertEqual(self.svc.preview_monitor_wizard(ADMIN, self.monitor())["status_code"], 200)
        self.map_table()
        self.assertTrue(self.svc.preview_monitor_wizard(DE, self.monitor(trial_run=True))["trial"]["ok"])
        self.assertEqual(self.svc.preview_monitor_wizard(DE, self.monitor(table_name="luong"))["status_code"], 400)
        self.assertEqual(self.svc.preview_monitor_wizard(DE, self.monitor(table_name=""))["error_code"], "TABLE_NOT_MATCHED")
        self.assertEqual(self.svc.preview_monitor_wizard(DE, self.monitor(schema_name="finance"))["status_code"], 400)
        second = self.monitor("DQ-11", rule_spec={"target_table": "stg_banking_t05"})
        self.assertEqual(self.svc.preview_monitor_wizard(DE, second)["field"], "target_table")
        self.map_table("dwh.banking.stg_banking_t05", "stg_banking_t05")
        self.assertEqual(self.svc.preview_monitor_wizard(DE, second)["status_code"], 200)
        self.svc.con.execute("UPDATE sp07_db_connection SET status='DISABLED'")
        self.assertEqual(self.svc.discover_db_connection(DE, "CONN-T", live_access=True)["status_code"], 400)
        self.assertEqual(self.svc.discover_db_connection(ADMIN, "CONN-T", live_access=True)["status_code"], 200)
        r = self.svc.preview_monitor_wizard(ADMIN, self.monitor(trial_run=True))
        self.assertFalse(r["trial"]["ok"])
        self.assertIn("đang tắt", r["trial"]["cause"])

    def test_probe_refuses_infrastructure_address_and_system_secret(self):
        cfg = {"name": "x", "db_type": "postgresql", "host": "169.254.169.254", "port": 80, "database": "d", "username": "u", "password": "p"}
        with patch.object(sp07_mod, "_is_driver_installed", return_value=True), \
                patch.object(sp22_conn.socket, "create_connection") as dial:
            self.assertEqual(self.svc.probe_db_connection(ADMIN, cfg)["field"], "host")
            dial.assert_not_called()
        r = self.svc.probe_db_connection(ADMIN, {**cfg, "password": "", "password_env": "OM_BOT_TOKEN"})
        self.assertEqual((r["status_code"], r["field"]), (400, "password"))

    def test_wrong_master_key_is_explained(self):
        vault = self.svc.personal_ai.vault
        rec = vault.encrypt_secret(owner_user_id="o", credential_ref_id="c", secret_value="bi-mat")
        with patch.object(vault, "_require_master_key", return_value=b"k" * 32), self.assertRaises(llm_mod.VaultCryptoError):
            vault.decrypt_secret(rec, expected_owner_user_id="o")


class TestNotifications(_Base):
    def send(self, sid=ADMIN, channel="kafka"):
        return self.svc.send_test_notification(sid, {"channel": channel})

    def test_test_send_reports_the_real_outcome(self):
        self.assertEqual(self.send(DE)["status_code"], 403)
        self.assertEqual(self.send(channel="fax")["status_code"], 400)
        self.assertFalse(self.send()["sent"])  # bản thử nghiệm không gửi ra ngoài
        self.svc.production_mode = True
        with patch.dict("os.environ", {"DQ_KAFKA_BROKERS": ""}):
            self.assertIn("chưa khai báo", self.send()["cause"])
        with patch.dict("os.environ", {"DQ_KAFKA_BROKERS": "kafka:9092"}), \
                patch.object(sp08_core.notifiers, "publish_kafka_alert", return_value={"sent": True}) as pub:
            self.assertTrue(self.send()["sent"])  # trước đây gọi hàm notifiers.send_kafka không tồn tại
            pub.return_value = {"sent": False, "reason": "broker từ chối"}
            r = self.send()
        self.assertFalse(r["sent"])
        self.assertIn("broker từ chối", r["technical_detail"])
        rows = self.svc.con.execute("SELECT after_state FROM spm05_audit WHERE action='notification_test' ORDER BY rowid").fetchall()
        self.assertEqual([x[0] for x in rows], ["FAILED", "FAILED", "SENT", "FAILED"])


    def test_kafka_dry_run_is_not_counted_as_delivered(self):
        r = sp08_core.ProductionNotificationTransport(dry_run=True).send(channel="kafka", idempotency_key="k", priority="P1", recipient="u", message="m")
        self.assertTrue(r.dry_run)
        self.assertFalse(r.accepted_by_receiver)


class TestDemoLogout(_Base):
    def test_shared_demo_account_can_sign_in_again(self):
        self.svc.logout_session(DE)
        self.assertEqual(self.svc.get_bootstrap(DE)["status_code"], 200)


class BlankValueSqlTests(unittest.TestCase):
    def test_blank_check_casts_to_text_outside_sqlite(self):
        """Cột số: PostgreSQL báo lỗi khi so với '', MySQL/SingleStore coi 0 = ''. Đã chạy thật trên PostgreSQL 16."""
        for db, cast in (("postgresql", 'CAST("amount" AS TEXT) = \'\''), ("mysql_singlestore", "CAST(`amount` AS CHAR) = ''"), ("sqlite", "\"amount\" = ''")):
            sql, _ = col.build_pushdown_sql_preview(db_type=db, dq_code="DQ-03", table="t", column="amount")
            self.assertIn(cast, sql, db)


class TestForecastAndFlow(_Base):
    """DEC-83, DEC-84: dự báo, đo bù lịch sử, thông báo theo vai, sự cố lan theo lineage, bảng khai báo tại đây."""

    def fill(self, rates):
        """rates: số dòng thiếu mã trên 100 dòng, kỳ cuối là kỳ đến hạn 2026-12-21."""
        with closing(sqlite3.connect(self.src)) as c, c:
            c.execute("DELETE FROM don_hang")
            for i, bad in enumerate(reversed(rates)):
                d = (date(2026, 12, 21) - timedelta(days=i)).isoformat()
                c.executemany("INSERT INTO don_hang VALUES(?,?,?)", [(d, None if j < bad else f"M{j}", d + "T20:00:00+07:00") for j in range(100)])

    def test_forecast_needs_a_steady_trend_towards_a_fixed_limit(self):
        f = lambda xs, lim=("high", 10.0), **p: (sp07_mod.forecast_breach([float(x) for x in xs], lim, p) or {}).get("periods_ahead")
        self.assertEqual(f([1, 3, 5, 7, 9]), 1)
        self.assertEqual(f([1, 2, 3, 4, 5, 6, 7, 8]), 3)          # 9, 10 vẫn đạt, 11 mới vượt
        self.assertIsNone(f([1, 2, 3, 4, 5]))                      # còn xa hơn 3 kỳ
        self.assertEqual(f([1, 2, 3, 4, 5], forecast_horizon=6), 6)
        self.assertIsNone(f([1, 3, 5, 7, 9], forecast_horizon=0))  # tắt
        self.assertIsNone(f([5, 7, 9]))                            # chưa đủ kỳ
        self.assertIsNone(f([9, 2, 8, 1, 9, 3, 9]))                # lên xuống thất thường
        self.assertIsNone(f([9, 9, 9, 9, 9]))
        self.assertIsNone(f([1, 3, 5, 7, 9], None))
        self.assertEqual(f([900, 700, 500, 300], ("low", 200.0), forecast_min_points=4), 1)
        self.assertEqual(sp07_mod.alert_limit("DQ-03", {"warn_threshold": 0.05, "fail_threshold": 0.1}, {}), ("high", 0.05))
        self.assertIsNone(sp07_mod.alert_limit("DQ-03", {}, {"method": "MAD", "expected_range": [0, 1]}))
        with self.assertRaises(ValueError):
            self.svc.config_store.update_section("detector_parameters", {**self.svc.config_store.get_section("detector_parameters")["value"], "forecast_horizon": 99}, actor_id="t", reason="t")

    def test_history_then_forecast_then_early_detected_incident(self):
        self.map_table()
        self.fill([1, 1, 2, 3, 4, 5, 6, 7])
        self.assertEqual(self.svc.save_monitor(ADMIN, self.monitor(mode="ACTIVE", rule_spec={"fail_threshold": 0.085}))["status_code"], 201)
        h = self.svc.run_monitor_backfill(ADMIN, "MON-T", history_only=True)
        self.assertEqual((h["status_code"], h["measured"], h["periods"][-1]), (200, 7, "2026-12-20"))  # kỳ đến hạn để lịch chạy đo
        self.assertEqual(self.svc.con.execute("SELECT COUNT(*) FROM spm05_incident WHERE monitor_id='MON-T'").fetchone()[0], 0)
        self.assertEqual(self.svc.run_monitor_backfill(ADMIN, "MON-T", history_only=True)["periods"], [])  # kỳ đã đo thì không đo lại

        r = self.svc.scheduler.run_cycle()["results"]
        run = next(x for x in r if x["monitor_id"] == "MON-T")
        self.assertEqual((run["status"], run["forecast"]["periods_ahead"]), ("PASS", 2))
        sent = lambda: self.svc.con.execute("SELECT COUNT(*) FROM spm05_audit WHERE action='scheduler_forecast_breach'").fetchone()[0]
        self.assertEqual(sent(), 1)
        self.svc.scheduler.run_single_monitor("MON-T", force_rerun=True)
        self.assertEqual(sent(), 1)  # một đợt tăng chỉ báo một lần
        self.assertEqual([x["monitor_id"] for x in self.svc.get_my_workspace(ADMIN)["forecasts"]], ["MON-T"])
        self.assertEqual([x["kind"] for x in self.svc.get_notifications(ADMIN)["items"] if x.get("monitor_id") == "MON-T"], ["forecast"])
        self.assertEqual([x["kind"] for x in self.svc.get_notifications(DE)["items"] if x.get("monitor_id") == "MON-T"], ["forecast"])  # người phụ trách theo OpenMetadata
        self.assertEqual(len(next(m for m in self.svc.get_asset_detail(ADMIN, FQN)["monitors"] if m["monitor_id"] == "MON-T")["trend"]), 8)

        with closing(sqlite3.connect(self.src)) as c, c:
            c.executemany("INSERT INTO don_hang VALUES(?,?,?)", [("2026-12-22", None if j < 20 else "M", "2026-12-22T20:00:00+07:00") for j in range(100)])
        bad = self.svc.scheduler.run_single_monitor("MON-T", observed_for="2026-12-22", force_rerun=True)
        d = self.svc.get_incident_detail(ADMIN, bad["incident_id"])
        self.assertEqual((d["incident"]["detection_type"], d["incident"]["original_evidence"]["forecast"]["observed_for"]), ("EARLY_DETECTION", "2026-12-21"))
        self.assertEqual(len(d["chart_points"]), 9)

    def test_changing_the_threshold_starts_a_new_series(self):
        self.map_table()
        self.fill([1, 1, 2, 3, 4, 5, 6, 7])
        self.svc.save_monitor(ADMIN, self.monitor(mode="SHADOW", rule_spec={"fail_threshold": 0.5}))
        self.svc.run_monitor_backfill(ADMIN, "MON-T", history_only=True)
        self.svc.save_monitor(ADMIN, self.monitor(mode="SHADOW", rule_spec={"fail_threshold": 0.085}))
        self.assertIsNone(self.svc.scheduler.run_single_monitor("MON-T", force_rerun=True)["forecast"])
        self.assertEqual(self.svc.run_monitor_backfill(ADMIN, "MON-T", history_only=True)["measured"], 7)
        self.assertEqual(self.svc.scheduler.run_single_monitor("MON-T", force_rerun=True)["forecast"]["periods_ahead"], 2)
        self.assertEqual(self.svc.con.execute("SELECT COUNT(*) FROM spm05_audit WHERE action='scheduler_forecast_breach'").fetchone()[0], 0)  # theo dõi thử thì không báo

    def test_incident_reaches_the_right_people_and_points_upstream(self):
        up, down = "dwh.banking.raw_banking_t02", None
        for f in self.svc.lineage.traverse_downstream(up)[0]:
            if self.svc.fixture["assets"].get(f, {}).get("domain") == "banking" and self.svc.fixture["assets"][f].get("type", "table") == "table":
                down = f
                break
        self.map_table(up)
        self.svc.save_monitor(ADMIN, self.monitor(monitor_id="MON-UP", mode="ACTIVE", rule_spec={"fail_threshold": 0.01}))
        self.svc.save_monitor(ADMIN, self.monitor(monitor_id="MON-DOWN", asset_fqn=down, mode="ACTIVE", rule_spec={"fail_threshold": 0.01}))
        a, b = (self.svc.scheduler.run_single_monitor(m, force_rerun=True)["incident_id"] for m in ("MON-UP", "MON-DOWN"))
        rows = {i["incident_id"]: i for i in self.svc.list_incidents(ADMIN)["incidents"]}
        self.assertEqual((rows[a]["is_root"], rows[b]["is_root"]), (True, False))
        self.assertIn(a, rows[b]["caused_by"])
        rel = {x["incident_id"]: (x["relation"], x["same_period"]) for x in self.svc.get_incident_detail(ADMIN, b)["related_incidents"]}
        self.assertEqual(rel[a], ("upstream", True))

        mine = lambda s, inc: [x["text"] for x in self.svc.get_notifications(s)["items"] if x.get("incident_id") == inc]
        uid = self.svc.iam.resolve_session(DE)["user_id"]
        self.svc.claim_or_assign_incident(ADMIN, a, assignee_id=uid)
        self.assertTrue(any("giao cho bạn" in t for t in mine(DE, a)), mine(DE, a))
        self.assertEqual(mine("sess-de-tel", a), [])  # ngoài miền thì không biết
        plan = self.svc.create_action_plan(DE, a, {"title": "Sửa nguồn", "steps": ["Kiểm tra nguồn"], "risk_level": "Thấp", "rollback_plan": "Không cần", "action_type": "manual_action", "submit_for_approval": True})
        self.assertIn(plan["status_code"], (200, 201), plan)
        self.assertTrue(any("chờ bạn duyệt" in t for t in mine("sess-own-bank", a)), mine("sess-own-bank", a))
        self.assertFalse(any("duyệt" in t for t in mine("sess-ops-core", a)))
        self.assertEqual(self.svc.transition_action_plan("sess-own-bank", plan["plan_id"], "approve", expected_version=1, reason="OK")["status_code"], 200)
        self.assertTrue(any("đã duyệt phương án" in t for t in mine(DE, a)))
        self.assertIn("Phương án đã duyệt, chờ bạn chạy", mine("sess-ops-core", a))
        self.assertFalse(any("chờ bạn duyệt" in t for t in mine("sess-own-bank", a)))  # đã xử lý thì không nhắc nữa
        n = self.svc.get_notifications(DE)
        self.assertGreater(n["unread"], 0)
        self.assertEqual(self.svc.mark_notifications_seen(DE, n["items"][0]["id"])["status_code"], 200)
        self.assertEqual(self.svc.get_notifications(DE)["unread"], 0)
        self.assertEqual(self.svc.mark_notifications_seen(DE, "x")["status_code"], 400)

    def test_table_missing_from_om_can_be_declared_here_and_removed(self):
        body = {"conn_id": "CONN-T", "table_name": "don_hang", "domain": "banking", "owner_id": "usr_de_bank", "tier": 1, "description": "Đơn hàng"}
        reg = self.svc.register_local_table
        for sess in ("sess-st-fin", "sess-mgr-exec"):
            self.assertEqual(reg(sess, body)["status_code"], 403, sess)
        self.assertEqual(reg(DE, {**body, "domain": "telecom"})["status_code"], 403)  # ngoài miền của mình
        opts = lambda s: self.svc.get_monitor_config_data(s)["register_options"]
        self.assertEqual({x["id"] for x in opts(DE)["domains"]}, {"banking", "finance"})
        self.assertIsNone(opts("sess-st-fin"))
        for bad in ({"domain": "khong_co"}, {"owner_id": "ai_do"}, {"owner_id": ""}, {"table_name": "a;b"}, {"table_name": "khong_co"}, {"tier": 9}, {"conn_id": "x"}):
            self.assertEqual(reg(ADMIN, {**body, **bad})["status_code"], 400, bad)
        r = reg(DE, body)
        self.assertEqual(r["status_code"], 201, r)
        fqn = r["asset"]["fqn"]
        self.assertEqual(reg(ADMIN, body)["error_code"], "TABLE_ALREADY_LINKED")
        self.assertEqual(self.svc.save_monitor(DE, self.monitor(asset_fqn=fqn, asset_id=r["asset"]["asset_id"], mode="SHADOW", rule_spec={"fail_threshold": 0.01}))["status_code"], 201)
        d = self.svc.get_asset_detail(DE, fqn)
        self.assertEqual((d["asset"]["source"], d["asset"]["tier"], d["linked"], [c["name"] for c in d["asset"]["column_details"]]), ("EW_LOCAL", 1, True, ["observed_for", "ma", "updated_at"]))
        self.assertEqual(self.svc.get_asset_detail("sess-de-tel", fqn)["status_code"], 403)
        self.assertEqual(self.svc.rollback_om_mapping(ADMIN, r["asset"]["mapping_id"])["status_code"], 200)
        self.assertNotIn(fqn, self.svc.fixture["assets"])
        for name in ("don_hang", "DON_HANG"):  # miền khác không kéo được bảng về mình, kể cả sau khi gỡ hoặc đổi chữ hoa
            hop = reg("sess-de-tel", {**body, "table_name": name, "domain": "telecom", "owner_id": "usr_de_tel"})
            self.assertEqual((hop["error_code"], fqn in hop["error"]), ("TABLE_IN_OTHER_DOMAIN", False), hop)
        self.assertEqual(reg(ADMIN, body)["asset"]["asset_id"], r["asset"]["asset_id"])  # khai báo lại vẫn khớp giám sát cũ
        self.svc.fixture["assets"]["kho.db.main.don_hang2"] = {"fqn": "kho.db.main.don_hang2", "domain": "banking"}
        with closing(sqlite3.connect(self.src)) as c, c:
            c.execute("CREATE TABLE don_hang2 (observed_for TEXT)")
        self.assertEqual(reg(ADMIN, {**body, "table_name": "don_hang2"})["error_code"], "OM_TABLE_EXISTS")
        hop = reg("sess-de-tel", {**body, "table_name": "don_hang2", "domain": "telecom", "confirmed_not_in_om": True})
        self.assertEqual((hop["error_code"], "kho.db" in hop["error"]), ("OM_TABLE_EXISTS", False), hop)  # kỹ sư không tự xác nhận thay quản trị viên
        self.assertEqual(reg(ADMIN, {**body, "table_name": "don_hang2", "confirmed_not_in_om": True})["status_code"], 201)


if __name__ == "__main__":
    unittest.main()
