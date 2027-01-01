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


class TestSP15(unittest.TestCase):
    def setUp(self):
        self.h = harness.TestSP12ARealLLMAndPersonalWorkspace()
        self.h.setUp()
        self.addCleanup(self.h.tearDown)
        self.url = "https://api.example.test/v1/chat/completions"
        self.body = {"provider_id": "litellm", "endpoint_url": self.url}
        self.req = "/api/v2/me/ai-host-requests"
        self.preview = "/api/v2/me/ai-endpoint-preview"

    def call(self, path, data, actor="sess-de-bank", method="POST"):
        return harness._http_req(self.h.base_url, method, path, token=actor, body=data)

    def test_domain_review(self):
        admin = "sess-admin-sys"
        with patch("sp12a_llm_vault_and_providers._NO_REDIRECT_OPENER.open") as network:
            result = self.call(self.preview, self.body)[1]
            self.assertTrue(result["can_request"])
            self.assertFalse(result["valid"])
            self.assertEqual(result["chat"], self.url)
            self.assertEqual(result["models"], "https://api.example.test/v1/models")
            rid = self.call(self.req, self.body)[1]["request_id"]
            self.assertEqual(self.call(self.req, self.body)[1]["request_id"], rid)
            decision = f"/api/v2/ai/host-requests/{rid}/decision"
            yes = {"status": "APPROVED"}
            self.assertEqual(self.call(decision, yes)[0], 403)
            self.assertEqual(self.call(decision, yes, admin)[0], 200)
            self.assertEqual(self.call(decision, yes, admin)[0], 409)
            self.assertTrue(self.call(self.preview, self.body)[1]["valid"])
            self.assertTrue(self.call(self.preview, dict(self.body, endpoint_url="http://localhost:4000/v1"))[1]["valid"])
            self.assertFalse(self.call(self.preview, dict(self.body, provider_id="openai_compatible"))[1]["valid"])
            another = dict(self.body, endpoint_url="https://other.example.test/v1")
            # DEC-82: quản trị viên tự thêm tên miền có hiệu lực ngay, không cần người khác duyệt
            mine = dict(self.body, endpoint_url="https://mine.example.test/v1")
            self.assertEqual(self.call(self.req, mine, admin)[1]["status"], "APPROVED")
            self.assertTrue(self.call(self.preview, mine)[1]["valid"])
            items = self.call("/api/v2/ai/providers", None, method="GET")[1]["host_requests"]
            self.assertEqual([x["request_id"] for x in items], [rid])
            self.assertNotIn("/v1", json.dumps(items))
            # thêm thẳng vào chính sách thì yêu cầu đang chờ cho tên miền đó được đóng
            wait = self.call(self.req, dict(self.body, endpoint_url="https://direct.example.test/v1"))[1]["request_id"]
            hosts = next(p for p in self.call("/api/v2/ai/providers", None, admin, "GET")[1]["providers"] if p["provider_id"] == "litellm")["policy"]["allowed_hosts_csv"]
            self.call("/api/v2/ai/provider-policies/litellm", {"allowed_hosts_csv": hosts + ",direct.example.test"}, admin)
            state = {x["request_id"]: x["status"] for x in self.call("/api/v2/ai/providers", None, admin, "GET")[1]["host_requests"]}
            self.assertEqual(state[wait], "APPROVED")
            other = self.call(self.req, another)[1]["request_id"]
            self.assertEqual(self.call(f"/api/v2/ai/host-requests/{other}/decision", {"status":"REJECTED"}, admin)[0], 200)
            self.assertFalse(self.call(self.preview, another)[1]["valid"])
            network.assert_not_called()

    def test_custom_provider_add_edit_delete(self):
        admin, path = "sess-admin-sys", "/api/v2/ai/providers"
        new = {"display_name": "AI nội bộ", "protocol": "openai_chat", "endpoint_url": "https://ai.example.test/v1/chat/completions", "requires_api_key": False}
        self.assertEqual(self.call(path, new)[0], 403)
        for bad in ({"endpoint_url": "http://169.254.169.254/v1"}, {"endpoint_url": "http://ai.example.test/v1"}, {"display_name": "OpenAI"}, {"protocol": "x"}):
            self.assertEqual(self.call(path, {**new, **bad}, admin)[0], 400, bad)
        code, r = self.call(path, new, admin)
        self.assertEqual(code, 201, r)
        pid = r["provider_id"]
        code, conn = self.call("/api/v2/me/ai-connections", {"name": "c", "provider_id": pid, "endpoint_url": "https://ai.example.test/v1"})
        self.assertEqual(code, 201, conn)
        use = {"provider_id": pid, "endpoint_url": "https://ai.example.test/v1"}
        self.assertEqual(self.call(f"{path}/{pid}", {**new, "endpoint_url": "https://ai2.example.test/v1"}, admin, "PATCH")[0], 200)
        self.assertFalse(self.call(self.preview, use)[1]["valid"])
        self.assertTrue(self.call(self.preview, {**use, "endpoint_url": "https://ai2.example.test/v1"})[1]["valid"])
        self.assertEqual(self.call(f"{path}/{pid}", {}, method="DELETE")[0], 403)
        self.assertEqual(self.call(f"{path}/openai", {}, admin, "DELETE")[0], 404)
        self.assertEqual(self.call(f"{path}/{pid}", {}, admin, "DELETE")[1]["disabled_connections"], 1)
        mine = self.call("/api/v2/me/ai-connections", None, method="GET")[1]["connections"]
        self.assertEqual([c["enabled"] for c in mine if c["provider_id"] == pid], [False])
        self.assertNotIn(pid, [p["provider_id"] for p in self.call(path, None, admin, "GET")[1]["providers"]])

    def test_reject_credentials_and_invalid_urls(self):
        for url in ("https://x.example.test/v1?key=secret", "https://secret@x.example.test", "https://[",
                    "https://api.example.test:invalid", "https://metadata.google.internal", "https://169.254.169.254",
                    "https://api.example.test/chat/completions/chat/completions"):
            data = dict(self.body, endpoint_url=url)
            res = self.call(self.preview, data)[1]
            self.assertFalse(res["valid"])
            self.assertNotIn("secret", str(res))
            self.assertEqual(self.call(self.req, data)[0], 400)

    def test_protocol_routes(self):
        import sp12a_llm_vault_and_providers as providers
        for proto, route, discovery in [
            ("ollama_chat", "/api/chat", "/api/tags"), ("anthropic_messages", "/messages", "/models"),
            ("openai_chat", "/chat/completions", "/models"), ("gemini_rest", "/models/m:generateContent", "/models")
        ]:
            base = "https://example.test/proxy/v1"
            for suffix in (route, discovery, ""):
                self.assertEqual(providers.endpoint_base(base + suffix, proto), base)
            self.assertEqual(providers.endpoint_routes(base, proto, "m"), (base + discovery, base + route))

    def test_loopback_full_path(self):
        import secrets
        path = "/api/v2/me/ai-connections"
        base = self.h.prov_url + "/v1"
        code, data = self.call(path, dict(self.body, name="SP15", endpoint_url=base + "/chat/completions/",
                                          api_key=secrets.token_hex(16), model_id="live-model-alpha"))
        self.assertEqual(code, 201, data)
        conn = data["connection"]
        self.assertEqual(conn["endpoint_url"], base)
        self.assertEqual(conn["inference_status"], "UNVERIFIED")
        path += "/" + conn["connection_id"]
        disc = self.call(path + "/test", {"level":"connection"})[1]
        self.assertGreater(disc["model_count"], 0)
        self.assertEqual(self.call(path + "/test", {"level":"inference"})[0], 400)
        for _ in range(2):
            res = self.call(path + "/test", {"level":"inference", "confirm_cost":True})[1]
            self.assertEqual(res["verification_status"], "INFERENCE_VERIFIED", res)
            self.assertTrue(res["nonce_echoed"])
        change = {"endpoint_url": base + "/other"}
        self.assertEqual(self.call(path, change, method="PATCH")[0], 400)
        change["api_key"] = secrets.token_hex(16)
        new = self.call(path, change, method="PATCH")[1]["connection"]
        self.assertEqual(new["discovered_models"], [])
        self.assertIsNone(new["last_verified_at"])
        self.assertEqual(new["inference_status"], "UNVERIFIED")


class TestSP16Sources(unittest.TestCase):
    def test_source_navigation_and_write_permission(self):
        h = harness.TestSP12ARealLLMAndPersonalWorkspace()
        h.setUp()
        self.addCleanup(h.tearDown)
        for token in ("sess-de-bank", "sess-ops-core", "sess-admin-sys"):
            boot = h.svc.get_bootstrap(token)
            self.assertIn("sources", [item["id"] for item in boot["navigation"]])
            can_manage = token == "sess-admin-sys"
            if not can_manage:
                self.assertEqual(h.svc.upsert_db_connection(token, {"name": "blocked"})["status_code"], 403)
            cc = h.svc.get_config_center(token)
            if token == "sess-de-bank":
                self.assertEqual(cc["status_code"], 403)
            else:
                self.assertEqual(cc["can_manage"], can_manage)
        self.assertNotIn("sources", [n["id"] for n in h.svc.get_bootstrap("sess-no-access").get("navigation", [])])

    def test_remote_validation_is_not_live_access(self):
        h = harness.TestSP12ARealLLMAndPersonalWorkspace()
        h.setUp()
        self.addCleanup(h.tearDown)
        saved = h.svc.upsert_db_connection("sess-admin-sys", {
            "db_type": "postgresql", "name": "Check config", "host": "db.example.test",
            "database": "metrics", "username": "reader", "port": 5433, "password_env": "DQ_PG_PASSWORD",
        })["connection"]
        with patch("sp07_config_and_scheduler._is_driver_installed", return_value=True):
            result = h.svc.test_db_connection("sess-admin-sys", saved["conn_id"])
        self.assertEqual(result["mode"], "dry_run_ready")
        self.assertEqual(result["verification_status"], "UNVERIFIED")
        self.assertFalse(result["ok"])
        self.assertEqual(h.svc.config_store.get_connection(saved["conn_id"])["status"], "CONFIGURED")
