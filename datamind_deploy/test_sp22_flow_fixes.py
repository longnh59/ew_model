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
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
for _p in (str(HERE.parent / "dq_ew"), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import om_ai_advisor as ai_adv
import om_spm05_service as svc_mod
import sp07_config_and_scheduler as sp07_mod
import sp08_runtime_core as sp08_core
import sp12_dq_collectors as col
import sp12a_llm_vault_and_providers as llm_mod
import sp22_connections as sp22_conn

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
        self.assertEqual(self.svc.mutate_monitor_state(DE, "MON-T", "rollback")["mode"], "SHADOW")

    def test_engineer_cannot_read_another_table_or_a_disabled_connection(self):
        r = self.svc.preview_monitor_wizard(DE, self.monitor(trial_run=True))
        self.assertEqual(r["error_code"], "TABLE_NOT_MATCHED")
        self.assertEqual(self.svc.preview_monitor_wizard(DE, self.monitor(table_name=FQN.split(".")[-1], schema_name="finance"))["error_code"], "TABLE_NOT_MATCHED")
        second = self.monitor("DQ-11", table_name=FQN.split(".")[-1], rule_spec={"target_table": "luong_nhan_vien"})
        self.assertEqual(self.svc.preview_monitor_wizard(DE, second)["field"], "target_table")
        second["rule_spec"]["target_table"] = "stg_banking_t05"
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


if __name__ == "__main__":
    unittest.main()
