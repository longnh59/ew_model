import json
import time
import unittest
from unittest.mock import patch
import sp13_acceptance as gates
import test_sp12a_real_llm_workspace as harness
import test_sp12_16dq_e2e_matrix as matrix


class TestAcceptance(unittest.TestCase):
    def test_demo_never_qualifies(self):
        h = harness.TestSP12ARealLLMAndPersonalWorkspace()
        h.setUp()
        self.addCleanup(h.tearDown)
        checks = gates.server_checks(gates.ew_request(h.base_url + "/readyz"), time.time())
        self.assertTrue(checks["ready"])
        detail = gates.ew_request(h.base_url + "/api/v2/incidents/INC-003", "sess-de-bank")
        self.assertEqual(detail["incident"]["root_causes"], [])
        self.assertEqual(detail["operator_summary"]["root_cause_candidates"], [])
        self.assertNotIn("Nguồn đối tác gửi bản ghi thiếu", json.dumps(detail, ensure_ascii=False))
        for name in ("production", "storage", "source_registered", "delivery_transport", "catalog_synced"):
            self.assertFalse(checks[name], name)
        dry = gates.run_om_preflight({"om_base_url": "http://localhost:8585", "auth_provider": "jwt_bot"})
        self.assertFalse(gates.om_checks(dry)["external_probe"])

    def test_prod_ignores_legacy_override(self):
        h = matrix.TestSP12SixteenDQFullE2EMatrix()
        h.setUp()
        self.addCleanup(h.tearDown)
        h._register_monitor("SP13", "DQ-12")
        svc = h.svc
        cfg = json.loads(svc.con.execute("SELECT config_json FROM spm05_monitor WHERE monitor_id='SP13'").fetchone()[0])
        cfg["rule_spec"] = {"active_upstream_incidents_override": 7979}
        svc.con.execute("UPDATE spm05_monitor SET config_json=? WHERE monitor_id='SP13'", (json.dumps(cfg),))
        svc.con.commit()
        with patch.object(svc, "production_mode", True):
            rejected = svc.save_monitor("sess-admin-sys", {"rule_spec": cfg["rule_spec"]})
            self.assertEqual(rejected["error_code"], "SIMULATION_ONLY")
            result = svc.scheduler.run_single_monitor("SP13", observed_for="2026-12-21", force_rerun=True)
            self.assertNotEqual(result["collected"]["active_upstream_incidents"], 7979)

    def test_wrong_confirmation_type(self):
        h = harness.TestSP12ARealLLMAndPersonalWorkspace()
        h.setUp()
        self.addCleanup(h.tearDown)
        with patch.object(h.svc, "test_my_ai_connection", return_value={"status_code": 400}) as check:
            for val in ("false", 1, False, True):
                harness._http_req(h.base_url, "POST", "/api/v2/me/ai-connections/testid/test",
                                  token="sess-admin-sys", body={"level": "inference", "confirm_cost": val})
                self.assertIs(check.call_args.kwargs["confirm_cost"], val is True)

    def test_malformed_om_responses(self):
        def reply(url, **kwargs):
            data = {"version": "1.5.0"} if url.endswith("/version") else {"data": "invalid"}
            return True, 200, data, []
        with patch("sp11_om_preflight._http_get_json_with_retry", side_effect=reply):
            r = gates.run_om_preflight({"om_base_url":"http://localhost:8585","auth_provider":"jwt_bot"}, dry_run=False)
        self.assertFalse(r["ok"])
        self.assertFalse(r["checks"]["sync_users"]["ok"])
        self.assertFalse(r["checks"]["incremental_sync"]["ok"])

    def test_postgres_jsonb_ddl(self):
        import sp08_runtime_core as runtime
        from unittest.mock import MagicMock
        raw = MagicMock()
        adapter = runtime.PostgresConnectionAdapter(raw)
        adapter.execute_ddl("-- comment; ignored\nSELECT config_json ? 'password' FROM example;")
        raw.cursor.return_value.execute.assert_called_once_with("SELECT config_json ? 'password' FROM example")
        self.assertEqual(runtime.translate_sqlite_sql_to_postgres("SELECT ?"), "SELECT %s")

    def test_sp14_source_and_shadow_guards(self):
        h = harness.TestSP12ARealLLMAndPersonalWorkspace()
        h.setUp()
        self.addCleanup(h.tearDown)
        u = "sess-admin-sys"
        svc = h.svc
        self.assertFalse(svc.execute_setup_wizard_step(u, 3, {})["ok"])
        with patch.object(svc.config_store, "test_saved_connection", return_value={"ok": False, "verification_status": "UNVERIFIED"}):
            src = svc.config_store.list_connections()[0]["conn_id"]
            self.assertFalse(svc.execute_setup_wizard_step(u, 3, {"conn_id": src})["ok"])
        self.assertFalse(svc.get_setup_wizard_state(u)["steps"][2]["ready"])
        active = svc.con.execute("SELECT monitor_id FROM spm05_monitor WHERE mode='ACTIVE' LIMIT 1").fetchone()[0]
        with patch.object(svc.scheduler, "run_single_monitor") as run:
            self.assertFalse(svc.execute_setup_wizard_step(u, 7, {"monitor_id": active})["ok"])
            run.assert_not_called()
        self.assertFalse(svc.list_my_ai_connections(u)["organization_gateway_available"])

    def test_sp14_private_baseline_metadata_not_in_summary(self):
        h = harness.TestSP12ARealLLMAndPersonalWorkspace()
        h.setUp()
        self.addCleanup(h.tearDown)
        svc = h.svc
        fp = "a" * 27 + "09" + "0" * 8 + "b" * 27
        con = svc.con
        original = json.loads(con.execute("SELECT original_evidence_json FROM spm05_incident WHERE incident_id='INC-003'").fetchone()[0])
        original.update(baseline_fingerprint=fp, baseline_snapshot={"fingerprint": fp, "points": []})
        con.execute("UPDATE spm05_incident SET original_evidence_json=? WHERE incident_id='INC-003'", (json.dumps(original),))
        con.commit()
        details = svc.get_incident_detail("sess-de-bank", "INC-003")
        self.assertEqual(details["status_code"], 200)
        self.assertNotIn(fp, json.dumps(details["operator_summary"]))
        self.assertIn(fp, con.execute("SELECT original_evidence_json FROM spm05_incident WHERE incident_id='INC-003'").fetchone()[0])
        import operator_summary
        with self.assertRaises(operator_summary.OperatorSummarySafetyError):
            operator_summary._scan_forbidden({"note": "09" + "0" * 8})
