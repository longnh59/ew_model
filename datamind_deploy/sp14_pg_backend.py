"""Run only against a disposable CI database. OM HTTP and OIDC issuer are test fixtures."""
import os
import secrets
import threading
import unittest
from unittest.mock import patch

from om_spm05_service import SPM05OperatorService
from om_workspace_server import create_server
import test_sp06_iam_catalog as iam
from test_sp12a_real_llm_workspace import _http_req


class BackendPG(unittest.TestCase):
    def test_http_restart(self):
        dsn = os.environ["EW_PG16_TEST_DSN"]
        h = iam.TestSP06IamAndOpenMetadataRestCatalog()
        h.setUp()
        self.addCleanup(h.tearDown)
        h.catalog.sync_all(page_size=2)
        token = h._tok("de.bank@corp.local")
        marker = secrets.token_hex(12)
        with patch.dict(os.environ, EW_AI_VAULT_MASTER_KEY=secrets.token_hex(32)):
            for iteration in range(2):
                svc = SPM05OperatorService(db_path="", production_mode=True, pg_dsn=dsn, rest_iam_catalog=h.catalog)
                try:
                    svc._refresh_fixture_from_rest_catalog()
                    self.assertEqual(svc.con.execute("SELECT current_schema()").fetchone()[0], "public")
                    self.assertIsNone(svc.source_db)
                    self.assertEqual(svc.outbox.backend_type, "postgresql")
                    server = create_server("127.0.0.1", 0, ui_mode="spm05", spm05_service=svc)
                    thread = threading.Thread(target=server.serve_forever, daemon=True)
                    thread.start()
                    try:
                        base = f"http://127.0.0.1:{server.server_port}"
                        self.assertEqual(_http_req(base, "GET", "/api/v2/bootstrap", token="sess-de-bank")[0], 401)
                        for url in ("/readyz", "/api/v2/bootstrap", "/api/v2/me/ai-connections", "/api/v2/ai/providers"):
                            code, body = _http_req(base, "GET", url, token=token)
                            self.assertEqual(code, 200, (url, body.get("error")))
                        code, request = _http_req(base, "POST", "/api/v2/me/ai-host-requests", token=token,
                                                  body={"provider_id": "litellm", "endpoint_url": f"https://{marker}.example.test/v1"})
                        self.assertEqual(code, 200, request)
                        if iteration == 0:
                            rid = request["request_id"]
                            svc._save_idempotency(marker, {"version": 1})
                            svc._save_idempotency(marker, {"version": 2})
                            svc.con.commit()
                        self.assertEqual(request["request_id"], rid)
                        self.assertEqual(svc._check_idempotency(marker), {"version": 2})
                    finally:
                        server.shutdown()
                        server.server_close()
                        thread.join(timeout=5)
                finally:
                    svc.close()

    def _build_pg16_om_catalog(self):
        """Dedicated loopback OM REST + OIDC fixture exposing all 4 roles for PG16 E2E (no SQLite shim)."""
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import json
        import urllib.parse
        import om_rest_iam_catalog as rest_iam
        import openmetadata_adapter as om_mod

        secret = secrets.token_hex(24)
        issuer = "https://idp.pg16.invalid"
        audience = "ew-pg16-ci"
        users = [
            {"id": "u-adm", "name": "admin_sys_om", "email": "admin.sys@corp.local", "displayName": "Admin Sys PG16",
             "deleted": False, "isActive": True, "roles": [{"name": "Admin"}], "teams": [{"name": "team_banking"}], "domains": [{"name": "banking"}, {"name": "finance"}]},
            {"id": "u-de", "name": "de_bank_om", "email": "de.bank@corp.local", "displayName": "DE Bank PG16",
             "deleted": False, "isActive": True, "roles": [{"name": "DataEngineer"}], "teams": [{"name": "team_banking"}], "domains": [{"name": "banking"}]},
            {"id": "u-own", "name": "owner_bank_om", "email": "owner.bank@corp.local", "displayName": "Owner Bank PG16",
             "deleted": False, "isActive": True, "roles": [{"name": "DataOwner"}], "teams": [{"name": "team_banking"}], "domains": [{"name": "banking"}]},
            {"id": "u-ops", "name": "ops_core_om", "email": "ops.core@corp.local", "displayName": "Ops Core PG16",
             "deleted": False, "isActive": True, "roles": [{"name": "DataPlatformOps"}], "teams": [{"name": "team_banking"}], "domains": [{"name": "banking"}, {"name": "finance"}]},
        ]

        class H(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def do_GET(self):
                p = urllib.parse.urlparse(self.path).path
                if p == "/api/v1/system/version":
                    body = {"version": "1.5.4"}
                elif p == "/api/v1/domains":
                    body = {"data": [{"id": "d1", "name": "banking"}, {"id": "d2", "name": "finance"}], "paging": {}}
                elif p == "/api/v1/roles":
                    body = {"data": [{"id": "r1", "name": "Admin"}, {"id": "r2", "name": "DataEngineer"}, {"id": "r3", "name": "DataOwner"}, {"id": "r4", "name": "DataPlatformOps"}], "paging": {}}
                elif p == "/api/v1/teams":
                    body = {"data": [{"id": "t1", "name": "team_banking", "domain": {"name": "banking"}}], "paging": {}}
                elif p == "/api/v1/users":
                    body = {"data": users, "paging": {}}
                elif p == "/api/v1/tables":
                    body = {"data": [
                        {"id": "tbl-1", "name": "raw_banking_t02", "fullyQualifiedName": "dwh.banking.raw_banking_t02",
                         "domain": {"name": "banking"}, "tags": [{"tagFQN": "Tier.Tier1"}],
                         "owners": [{"id": "u-de", "type": "user", "name": "de_bank_om"}],
                         "columns": [{"name": "customer_email", "dataType": "TEXT"}]},
                    ], "paging": {}}
                else:
                    body = {"data": [], "paging": {}}
                raw = json.dumps(body).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), th.join(timeout=5)))

        ad = om_mod.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{srv.server_port}", jwt_token="fixture-token")
        verifier = rest_iam.StdlibOIDCVerifier(shared_secret=secret, issuer=issuer, audience=audience)
        cat = rest_iam.OpenMetadataRestIamCatalog(adapter=ad, oidc_verifier=verifier, production_mode=True)
        cat.role_map.update({
            "Admin": "Administrator",
            "DataEngineer": "Data Engineer",
            "DataOwner": "Data Owner",
            "DataPlatformOps": "Data Platform Ops",
        })
        cat.sync_all(page_size=10)

        import base64, hashlib, hmac, time
        def _b64u(b: bytes) -> str:
            return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")

        def _tok(email: str) -> str:
            hdr = _b64u(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
            now = int(time.time())
            pay = _b64u(json.dumps({"iss": issuer, "aud": audience, "email": email, "sub": email, "iat": now - 5, "exp": now + 3600}).encode())
            sig = _b64u(hmac.new(secret.encode(), f"{hdr}.{pay}".encode(), hashlib.sha256).digest())
            return f"{hdr}.{pay}.{sig}"

        return cat, _tok

    def test_sp17_sp18_pg16_migrations_and_e2e(self):
        """SP-18.2 PG16 Integration (Metadata Store + Live PG16 Data Source SEPARATELY):
        migrations 001..006 UP->DOWN->UP, import/test/discover on live PG16 source, F-96..F-100 & restart."""
        import pathlib
        import urllib.parse
        from contextlib import closing
        from datetime import datetime, timedelta

        dsn = os.environ["EW_PG16_TEST_DSN"]
        parsed = urllib.parse.urlparse(dsn)
        root = pathlib.Path(__file__).resolve().parent.parent
        up_dir = root / "deploy" / "migrations" / "up"
        down_dir = root / "deploy" / "migrations" / "down"
        # Verify all 001..006 UP and DOWN files exist (correct SP-17 filename: 005_sp17_om_source_mapping_*.sql)
        expected_pairs = [
            ("001_sp06_up.sql", "001_sp06_down.sql"),
            ("002_sp07_up.sql", "002_sp07_down.sql"),
            ("003_sp08_up.sql", "003_sp08_down.sql"),
            ("004_sp11_up.sql", "004_sp11_down.sql"),
            ("005_sp17_om_source_mapping_up.sql", "005_sp17_om_source_mapping_down.sql"),
            ("006_sp18_ai_plans_and_runs_up.sql", "006_sp18_ai_plans_and_runs_down.sql"),
        ]
        for up_f, dn_f in expected_pairs:
            self.assertTrue((up_dir / up_f).is_file(), up_f)
            self.assertTrue((down_dir / dn_f).is_file(), dn_f)

        import sp08_runtime_core as sp08_core
        try:
            import psycopg as pg_drv  # type: ignore[import-not-found]
        except ImportError:
            import psycopg2 as pg_drv  # type: ignore[import-not-found]
        with closing(pg_drv.connect(dsn)) as raw_pg:
            raw_pg.autocommit = False
            with closing(raw_pg.cursor()) as cur:
                # 1. Migrations 005 & 006 UP -> DOWN -> UP on REAL PostgreSQL 16 (compatible with psycopg3 & psycopg2)
                for fname in ("005_sp17_om_source_mapping_up.sql", "006_sp18_ai_plans_and_runs_up.sql"):
                    for stmt in sp08_core._split_sql_statements((up_dir / fname).read_text(encoding="utf-8")):
                        cur.execute(stmt)
                raw_pg.commit()
                for fname in ("006_sp18_ai_plans_and_runs_down.sql", "005_sp17_om_source_mapping_down.sql"):
                    for stmt in sp08_core._split_sql_statements((down_dir / fname).read_text(encoding="utf-8")):
                        cur.execute(stmt)
                raw_pg.commit()
                for fname in ("005_sp17_om_source_mapping_up.sql", "006_sp18_ai_plans_and_runs_up.sql"):
                    for stmt in sp08_core._split_sql_statements((up_dir / fname).read_text(encoding="utf-8")):
                        cur.execute(stmt)
                raw_pg.commit()

                # 2. Separate schema ew_pg16_src as LIVE PostgreSQL DATA SOURCE (distinct from EW metadata tables in public!)
                cur.execute("CREATE SCHEMA IF NOT EXISTS ew_pg16_src")
                cur.execute("DROP TABLE IF EXISTS ew_pg16_src.orders_live")
                cur.execute(
                    "CREATE TABLE ew_pg16_src.orders_live ("
                    "id SERIAL PRIMARY KEY, customer_email TEXT, observed_for TEXT, updated_at TEXT)"
                )
                base_dt = datetime(2026, 12, 23).date()
                for off in range(14, 0, -1):
                    d = (base_dt - timedelta(days=off)).strftime("%Y-%m-%d")
                    null_cnt = off % 3
                    for i in range(50):
                        em = None if i < null_cnt else f"b_{off}_{i}@example.invalid"
                        cur.execute(
                            "INSERT INTO ew_pg16_src.orders_live(customer_email, observed_for, updated_at) VALUES(%s,%s,%s)",
                            (em, d, f"{d}T06:00:00+07:00"),
                        )
                for d, null_cnt in (("2026-12-23", 12), ("2026-12-24", 1)):
                    for i in range(50):
                        em = None if i < null_cnt else f"d_{d}_{i}@example.invalid"
                        cur.execute(
                            "INSERT INTO ew_pg16_src.orders_live(customer_email, observed_for, updated_at) VALUES(%s,%s,%s)",
                            (em, d, f"{d}T06:05:00+07:00"),
                        )
                raw_pg.commit()

        cat, tok_fn = self._build_pg16_om_catalog()
        tok_admin = tok_fn("admin.sys@corp.local")
        tok_de = tok_fn("de.bank@corp.local")
        tok_own = tok_fn("owner.bank@corp.local")
        tok_ops = tok_fn("ops.core@corp.local")

        env_patch = {
            "EW_AI_VAULT_MASTER_KEY": secrets.token_hex(32),
            "EW_PG_LIVE_TEST_PWD": parsed.password or "",
        }
        with patch.dict(os.environ, env_patch):
            # Instance 1: Metadata Store = PG16 (public), Data Source = PG16 (ew_pg16_src)
            svc1 = SPM05OperatorService(db_path="", production_mode=True, pg_dsn=dsn, rest_iam_catalog=cat)
            try:
                svc1._refresh_fixture_from_rest_catalog()
                reg = svc1.upsert_db_connection(tok_admin, {
                    "db_type": "postgresql",
                    "name": "PG16 Live Source (ew_pg16_src)",
                    "host": parsed.hostname or "127.0.0.1",
                    "port": parsed.port or 5432,
                    "database": (parsed.path or "/postgres").lstrip("/") or "postgres",
                    "schema": "ew_pg16_src",
                    "username": parsed.username or "postgres",
                    "password_env": "EW_PG_LIVE_TEST_PWD",
                    "read_only": True,
                })
                self.assertEqual(reg.get("status_code"), 201, reg)
                cid = reg["connection"]["conn_id"]

                tst = svc1.test_db_connection(tok_admin, cid, live_access=True)
                self.assertTrue(tst["ok"], tst)
                self.assertEqual(tst["verification_status"], "VERIFIED_REMOTE")
                self.assertEqual(tst["verification_mode"], "LIVE_DB_CONNECTION")

                disc = svc1.discover_db_connection(tok_admin, cid, schema_filter="ew_pg16_src", live_access=True)
                self.assertTrue(disc["ok"], disc)
                self.assertEqual(disc["verification_mode"], "LIVE_DB_CONNECTION")
                self.assertTrue(any(t["table"] == "orders_live" for t in disc["tables"]), disc)

                # Create real runtime incident in production_mode directly from live PG16 ew_pg16_src.orders_live!
                mon_res = svc1.save_monitor(tok_admin, {
                    "asset_fqn": "dwh.banking.raw_banking_t02",
                    "alert_code": "DQ03-T01",
                    "name_vi": "PG16 Live NULL Monitor",
                    "conn_id": cid,
                    "schema_name": "ew_pg16_src",
                    "table_name": "orders_live",
                    "column_name": "customer_email",
                    "partition_col": "observed_for",
                    "watermark_col": "updated_at",
                    "available_metrics": ["null_rate"],
                    "mode": "ACTIVE",
                })
                mon_id = mon_res["monitor_id"]
                base_dt = datetime(2026, 12, 23).date()
                for off in range(14, 0, -1):
                    d_s = (base_dt - timedelta(days=off)).strftime("%Y-%m-%d")
                    svc1.run_single_monitor(tok_admin, mon_id, observed_for=d_s, force_rerun=True)
                res_fault = svc1.run_single_monitor(tok_admin, mon_id, observed_for="2026-12-23", force_rerun=True)
                inc_id = res_fault.get("incident_id")
                self.assertTrue(inc_id, f"Expected real PG16 runtime incident, got {res_fault}")

                # F-96: V1 approved -> enqueue -> edit V2 DRAFT -> blocked after restart
                p96 = svc1.create_action_plan(tok_de, inc_id, {
                    "title": "PG16 F-96 V1",
                    "steps": [{"tool_code": "manual_review", "label": "Manual"}],
                    "rollback_plan": "Restore",
                    "submit_for_approval": True,
                })
                self.assertEqual(p96.get("status_code"), 201, p96)
                pid96 = p96["plan_id"]
                svc1.transition_action_plan(tok_own, pid96, "approve", expected_version=1, reason="Approve V1")
                enq = svc1.execute_action_plan(tok_ops, pid96, {"confirm_execution": True, "run_immediately": False})
                run96 = enq["run"]["run_id"]
                svc1.update_plan_draft(tok_de, pid96, {"expected_version": 1, "title": "PG16 F-96 V2 Draft"})

                # F-99: manual -> automatic pause persisted across restart on PG16
                p99 = svc1.create_action_plan(tok_de, inc_id, {
                    "title": "PG16 F-99 Resume",
                    "steps": [
                        {"tool_code": "manual_review", "label": "M1"},
                        {"tool_code": "remeasure_monitor_period", "params": {"observed_for": "2026-12-23"}, "label": "A2"},
                    ],
                    "rollback_plan": "Restore",
                    "submit_for_approval": True,
                })
                self.assertEqual(p99.get("status_code"), 201, p99)
                pid99 = p99["plan_id"]
                svc1.transition_action_plan(tok_own, pid99, "approve", expected_version=1, reason="Approve F99")
                ex99 = svc1.execute_action_plan(tok_ops, pid99, {"confirm_execution": True})
                run99 = ex99["run"]["run_id"]
                self.assertEqual(ex99["run"]["status"], "WAITING_MANUAL")
                self.assertEqual(ex99["run"]["evidence"]["progress_text"], "0/2")

                # F-100: cross-period rejected on PG16 (incident is 2026-12-23, request asks 2026-12-24!)
                p100 = svc1.create_action_plan(tok_de, inc_id, {
                    "title": "PG16 F-100 Cross Period",
                    "steps": [{"tool_code": "remeasure_monitor_period", "params": {"observed_for": "2026-12-24"}, "label": "Wrong period"}],
                    "rollback_plan": "Restore",
                    "submit_for_approval": True,
                })
                self.assertEqual(p100.get("status_code"), 201, p100)
                svc1.transition_action_plan(tok_own, p100["plan_id"], "approve", expected_version=1, reason="Approve F100")
                ex100 = svc1.execute_action_plan(tok_ops, p100["plan_id"], {"confirm_execution": True})
                self.assertEqual(ex100["run"]["status"], "BLOCKED")
                self.assertEqual(ex100["run"]["steps_result"][0].get("error_code"), "CROSS_PERIOD_REMEASURE_REJECTED")
            finally:
                svc1.close()

            # Instance 2: Full restart persistence on REAL PG16
            svc2 = SPM05OperatorService(db_path="", production_mode=True, pg_dsn=dsn, rest_iam_catalog=cat)
            try:
                svc2._refresh_fixture_from_rest_catalog()
                self.assertIsNone(svc2.sp18_plans.claim_next_run(worker_id="pg16-w2", target_run_id=run96))
                self.assertEqual(svc2.list_plan_runs(tok_ops, pid96)["runs"][0]["status"], "BLOCKED")
                # Resume F-99 after full restart on PG16
                cf99 = svc2.confirm_manual_plan_step(tok_ops, run99, {"step_id": "S1", "note": "PG16 post-restart confirm"})
                self.assertEqual(cf99["status_code"], 200, cf99)
                self.assertEqual(len(cf99["run"]["steps_result"]), 2)
                self.assertEqual(cf99["run"]["steps_result"][0]["status"], "MANUAL_CONFIRMED")
                self.assertNotEqual(cf99["run"]["steps_result"][1]["status"], "PENDING")
                self.assertEqual(svc2.system_info["runtime_mode"], "DEV")
            finally:
                svc2.close()
