"""Run only against a disposable CI database. OM HTTP and OIDC issuer are test fixtures."""
import json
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

    def test_concurrent_startup_does_not_deadlock(self):
        """scheduler và outbox khởi động cùng lúc trên CSDL đã có schema (thứ tự trong compose.dev.yml)."""
        h = iam.TestSP06IamAndOpenMetadataRestCatalog()
        h.setUp()
        self.addCleanup(h.tearDown)
        h.catalog.sync_all(page_size=2)
        errors = []

        def start(rounds):
            try:
                for _ in range(rounds):
                    SPM05OperatorService(db_path="", production_mode=True, pg_dsn=os.environ["EW_PG16_TEST_DSN"], rest_iam_catalog=h.catalog).close()
            except Exception as exc:
                errors.append(repr(exc))

        with patch.dict(os.environ, EW_AI_VAULT_MASTER_KEY=secrets.token_hex(32)):
            start(1)
            threads = [threading.Thread(target=start, args=(8,)) for _ in range(3)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=60)
        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertEqual(errors, [])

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
            ("007_sp21_om_governance_up.sql", "007_sp21_om_governance_down.sql"),
            ("008_sp21_1_canonical_asset_id_up.sql", "008_sp21_1_canonical_asset_id_down.sql"),
            ("009_sp21_2_instance_isolation_up.sql", "009_sp21_2_instance_isolation_down.sql"),
            ("010_sp22_connection_secret_ai_write_up.sql", "010_sp22_connection_secret_ai_write_down.sql"),
            ("011_sp25_repair_jobs_up.sql", "011_sp25_repair_jobs_down.sql"),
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
                # 1. Migrations 005..009 UP -> DOWN -> UP on REAL PostgreSQL 16 (compatible with psycopg3 & psycopg2)
                for fname in ("005_sp17_om_source_mapping_up.sql", "006_sp18_ai_plans_and_runs_up.sql", "007_sp21_om_governance_up.sql", "008_sp21_1_canonical_asset_id_up.sql", "009_sp21_2_instance_isolation_up.sql", "010_sp22_connection_secret_ai_write_up.sql", "011_sp25_repair_jobs_up.sql"):
                    for stmt in sp08_core._split_sql_statements((up_dir / fname).read_text(encoding="utf-8")):
                        if fname.startswith("007_") and (stmt.strip().upper().startswith("ALTER TABLE") or "ix_spm05_" in stmt):
                            cur.execute("SELECT to_regclass('spm05_incident')")
                            if cur.fetchone()[0] is None:
                                continue
                        cur.execute(stmt)
                raw_pg.commit()
                for fname in ("011_sp25_repair_jobs_down.sql", "010_sp22_connection_secret_ai_write_down.sql", "009_sp21_2_instance_isolation_down.sql", "008_sp21_1_canonical_asset_id_down.sql", "007_sp21_om_governance_down.sql", "006_sp18_ai_plans_and_runs_down.sql", "005_sp17_om_source_mapping_down.sql"):
                    for stmt in sp08_core._split_sql_statements((down_dir / fname).read_text(encoding="utf-8")):
                        cur.execute(stmt)
                raw_pg.commit()
                for fname in ("005_sp17_om_source_mapping_up.sql", "006_sp18_ai_plans_and_runs_up.sql", "007_sp21_om_governance_up.sql", "008_sp21_1_canonical_asset_id_up.sql", "009_sp21_2_instance_isolation_up.sql", "010_sp22_connection_secret_ai_write_up.sql", "011_sp25_repair_jobs_up.sql"):
                    for stmt in sp08_core._split_sql_statements((up_dir / fname).read_text(encoding="utf-8")):
                        if fname.startswith("007_") and (stmt.strip().upper().startswith("ALTER TABLE") or "ix_spm05_" in stmt):
                            cur.execute("SELECT to_regclass('spm05_incident')")
                            if cur.fetchone()[0] is None:
                                continue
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
        # SP-21.3 fail-closed check before opting test fixture users into verified status for PG16 execution E2E
        env_pre = {"EW_AI_VAULT_MASTER_KEY": secrets.token_hex(32)}
        with patch.dict(os.environ, env_pre):
            svc_fc = SPM05OperatorService(db_path="", production_mode=True, pg_dsn=dsn, rest_iam_catalog=cat)
            try:
                unv_res = svc_fc.sp21.pdp.evaluate(
                    cat.resolve_session(tok_de),
                    asset_id="table:pg-tbl-1", asset_type="table", action="view_asset", domain="banking",
                )
                self.assertFalse(unv_res["allowed"])
                self.assertEqual(unv_res["reason_code"], "UNVERIFIED_OM_USER_PERMISSIONS")
            finally:
                svc_fc.close()
        for _u in cat.users_by_id.values():
            _u["om_permissions_verified"] = True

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

                # DEC-63: mật khẩu nhập trên giao diện, có dấu cách/nháy/gạch chéo; kiểm tra trước khi lưu và sau khi mã hóa
                odd_pw = "p w'd\\\" " + secrets.token_hex(8)
                with closing(pg_drv.connect(dsn)) as adm, closing(adm.cursor()) as cur:
                    cur.execute("SELECT 1 FROM pg_roles WHERE rolname='ew_ro_test'")
                    if cur.fetchone():
                        cur.execute("DROP OWNED BY ew_ro_test")
                        cur.execute("DROP ROLE ew_ro_test")
                    cur.execute("SELECT 'CREATE ROLE ew_ro_test LOGIN PASSWORD ' || quote_literal(%s)", (odd_pw,))
                    cur.execute(cur.fetchone()[0])
                    cur.execute("GRANT USAGE ON SCHEMA ew_pg16_src TO ew_ro_test")
                    cur.execute("GRANT SELECT ON ew_pg16_src.orders_live TO ew_ro_test")
                    adm.commit()
                form = {"name": "PG16 mật khẩu nhập tay", "db_type": "postgresql", "host": parsed.hostname or "127.0.0.1", "port": parsed.port or 5432,
                        "database": (parsed.path or "/postgres").lstrip("/") or "postgres", "schema": "ew_pg16_src", "username": "ew_ro_test"}
                good = svc1.probe_db_connection(tok_admin, {**form, "password": odd_pw})
                self.assertTrue(good["ok"], good)
                self.assertEqual({s["status"] for s in good["steps"]}, {"PASS"}, good["steps"])
                wrong = svc1.probe_db_connection(tok_admin, {**form, "password": "sai"})
                self.assertEqual((wrong["ok"], wrong["field"]), (False, "password"), wrong)
                saved = svc1.upsert_db_connection(tok_admin, {**form, "password": odd_pw, "verify": True})
                self.assertTrue(saved["probe"]["ok"], saved)
                self.assertNotIn(odd_pw, json.dumps(saved, ensure_ascii=False))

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

                # F-104: External (UNKNOWN_OUTCOME) -> Manual -> Remeasure persisted across restart on PG16
                f104_calls = {"n": 0}
                def _pg_ext_handler(_ctx):
                    f104_calls["n"] += 1
                    return {"ok": False, "status": "UNKNOWN_OUTCOME", "external_job_id": "PG16-EXT-1", "detail": "PG16 timeout after submit"}
                svc1.sp18_plans.register_isolated_job("JOB_PG16_RECON", description_vi="PG16 F-104", handler=_pg_ext_handler, enabled=True)
                p104 = svc1.create_action_plan(tok_de, inc_id, {
                    "title": "PG16 F-104 Ext->Manual->Remeasure",
                    "steps": [
                        {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_PG16_RECON", "partition_date": "2026-12-23"}, "label": "Ext PG16"},
                        {"tool_code": "manual_review", "label": "Manual S2"},
                        {"tool_code": "remeasure_monitor_period", "params": {"observed_for": "2026-12-23"}, "label": "Remeasure S3"},
                    ],
                    "rollback_plan": "Restore",
                    "submit_for_approval": True,
                })
                self.assertEqual(p104.get("status_code"), 201, p104)
                pid104 = p104["plan_id"]
                svc1.transition_action_plan(tok_own, pid104, "approve", expected_version=1, reason="Approve F104")
                ex104 = svc1.execute_action_plan(tok_ops, pid104, {"confirm_execution": True})
                run104 = ex104["run"]["run_id"]
                self.assertEqual(ex104["run"]["status"], "NEEDS_RECONCILE")
                self.assertEqual(ex104["run"]["evidence"]["progress_text"], "0/3")
                self.assertEqual([s["status"] for s in ex104["run"]["steps_result"]], ["NEEDS_RECONCILE", "PENDING", "PENDING"])
                self.assertEqual(f104_calls["n"], 1)

                # F-105: Manual S1 -> Manual S2 -> Auto S3 persisted across restart on PG16
                p105 = svc1.create_action_plan(tok_de, inc_id, {
                    "title": "PG16 F-105 Manual S1->S2->S3",
                    "steps": [
                        {"tool_code": "manual_review", "label": "M1"},
                        {"tool_code": "manual_review", "label": "M2"},
                        {"tool_code": "remeasure_monitor_period", "params": {"observed_for": "2026-12-23"}, "label": "A3"},
                    ],
                    "rollback_plan": "Restore",
                    "submit_for_approval": True,
                })
                self.assertEqual(p105.get("status_code"), 201, p105)
                pid105 = p105["plan_id"]
                svc1.transition_action_plan(tok_own, pid105, "approve", expected_version=1, reason="Approve F105")
                ex105 = svc1.execute_action_plan(tok_ops, pid105, {"confirm_execution": True})
                run105 = ex105["run"]["run_id"]
                self.assertEqual(ex105["run"]["status"], "WAITING_MANUAL")
                self.assertEqual(ex105["run"]["evidence"]["progress_text"], "0/3")

                # F-106 setup on REAL PG16: S1 receives PG16-F106-A -> reconcile S1 -> S2 TimeoutError without ID
                f106_rec_b = {"n": 0}
                def _pg_f106_a(_ctx):
                    return {"ok": False, "status": "UNKNOWN_OUTCOME", "external_job_id": "PG16-F106-A", "detail": "S1 unknown"}
                def _pg_f106_b(_ctx):
                    raise TimeoutError("PG16 S2 timeout before external_job_id")
                svc1.sp18_plans.register_isolated_job(
                    "JOB_PG16_F106_A", description_vi="PG16 F-106 A", handler=_pg_f106_a,
                    reconciler=lambda eid: {"completed": eid == "PG16-F106-A", "detail": "A reconciled"}, enabled=True,
                )
                svc1.sp18_plans.register_isolated_job(
                    "JOB_PG16_F106_B", description_vi="PG16 F-106 B", handler=_pg_f106_b,
                    reconciler=lambda eid: (f106_rec_b.__setitem__("n", f106_rec_b["n"] + 1), {"completed": True, "detail": "BAD"})[1], enabled=True,
                )
                p106 = svc1.create_action_plan(tok_de, inc_id, {
                    "title": "PG16 F-106 External Isolation Plan",
                    "steps": [
                        {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_PG16_F106_A", "partition_date": "2026-12-23"}, "label": "Ext A"},
                        {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_PG16_F106_B", "partition_date": "2026-12-23"}, "label": "Ext B"},
                    ],
                    "rollback_plan": "Restore",
                    "submit_for_approval": True,
                })
                self.assertEqual(p106.get("status_code"), 201, p106)
                pid106 = p106["plan_id"]
                svc1.transition_action_plan(tok_own, pid106, "approve", expected_version=1, reason="Approve F106")
                ex106 = svc1.execute_action_plan(tok_ops, pid106, {"confirm_execution": True})
                run106 = ex106["run"]["run_id"]
                self.assertEqual(ex106["run"]["status"], "NEEDS_RECONCILE")
                r106_s1 = svc1.reconcile_plan_run(tok_ops, run106, step_id="S1")
                self.assertEqual(r106_s1["status_code"], 200, r106_s1)
                self.assertEqual(r106_s1["run"]["status"], "NEEDS_RECONCILE")
                self.assertEqual(r106_s1["run"]["evidence"]["progress_text"], "1/2")
                self.assertEqual(r106_s1["run"]["steps_result"][0]["external_job_id"], "PG16-F106-A")
                self.assertIsNone(r106_s1["run"]["steps_result"][1].get("external_job_id"))
                self.assertIsNone(r106_s1["run"].get("external_job_id"))
            finally:
                svc1.close()

            # Instance 2: Full restart persistence on REAL PG16
            svc2 = SPM05OperatorService(db_path="", production_mode=True, pg_dsn=dsn, rest_iam_catalog=cat)
            try:
                svc2._refresh_fixture_from_rest_catalog()
                self.assertIsNone(svc2.sp18_plans.claim_next_run(worker_id="pg16-w2", target_run_id=run96))
                self.assertEqual(svc2.list_plan_runs(tok_ops, pid96)["runs"][0]["status"], "BLOCKED")

                # Strict F-99 assertions after restart on PG16 (exact status, observed_for, observed_value, evidence_id, run_id)
                cf99 = svc2.confirm_manual_plan_step(tok_ops, run99, {"step_id": "S1", "note": "PG16 post-restart confirm"})
                self.assertEqual(cf99["status_code"], 200, cf99)
                r99_end = cf99["run"]
                self.assertEqual(r99_end["status"], "FAILED", r99_end)
                self.assertEqual(r99_end["evidence"]["progress_text"], "1/2")
                self.assertEqual(r99_end["steps_result"][0]["status"], "MANUAL_CONFIRMED")
                self.assertEqual(r99_end["steps_result"][1]["status"], "FAILED")
                s2_ev = r99_end["steps_result"][1]["evidence"]
                self.assertEqual(s2_ev["observed_for"], "2026-12-23")
                self.assertAlmostEqual(float(s2_ev["observed_value"]), 0.24, places=3)
                self.assertTrue(str(s2_ev["evidence_id"]).startswith(f"EV-{inc_id}-REM-"), s2_ev)
                self.assertEqual(s2_ev["run_id"], run99)
                self.assertEqual(s2_ev["incident_id"], inc_id)
                self.assertEqual(s2_ev["monitor_id"], mon_id)
                self.assertEqual(s2_ev["plan_id"], pid99)

                # Strict F-104 assertions after restart on PG16
                svc2.sp18_plans.register_isolated_job(
                    "JOB_PG16_RECON",
                    description_vi="PG16 F-104",
                    handler=_pg_ext_handler,
                    reconciler=lambda eid: {"completed": eid == "PG16-EXT-1", "detail": "PG16 reconciled OK"},
                    enabled=True,
                )
                rec104 = svc2.reconcile_plan_run(tok_ops, run104, step_id="S1")
                self.assertEqual(rec104["status_code"], 200, rec104)
                self.assertTrue(rec104["reconciled"])
                self.assertEqual(rec104["run"]["status"], "WAITING_MANUAL", rec104["run"])
                self.assertEqual(rec104["run"]["evidence"]["progress_text"], "1/3")
                self.assertEqual([s["status"] for s in rec104["run"]["steps_result"]], ["EXECUTED", "AWAITING_MANUAL_CONFIRMATION", "PENDING"])
                cf104 = svc2.confirm_manual_plan_step(tok_ops, run104, {"step_id": "S2", "note": "PG16 S2 confirm"})
                self.assertEqual(cf104["status_code"], 200, cf104)
                r104_end = cf104["run"]
                self.assertEqual(r104_end["status"], "FAILED", r104_end)
                self.assertEqual(r104_end["evidence"]["progress_text"], "2/3")
                self.assertEqual([s["status"] for s in r104_end["steps_result"]], ["EXECUTED", "MANUAL_CONFIRMED", "FAILED"])
                s3_ev104 = r104_end["steps_result"][2]["evidence"]
                self.assertEqual(s3_ev104["observed_for"], "2026-12-23")
                self.assertAlmostEqual(float(s3_ev104["observed_value"]), 0.24, places=3)
                self.assertTrue(str(s3_ev104["evidence_id"]).startswith(f"EV-{inc_id}-REM-"), s3_ev104)
                self.assertEqual(s3_ev104["run_id"], run104)
                self.assertEqual(f104_calls["n"], 1)

                # Strict F-105 assertions on PG16
                c105_miss = svc2.confirm_manual_plan_step(tok_ops, run105, {"note": "Missing step_id"})
                self.assertEqual(c105_miss["status_code"], 400, c105_miss)
                self.assertEqual(c105_miss.get("error_code"), "MISSING_STEP_ID")
                c105_early = svc2.confirm_manual_plan_step(tok_ops, run105, {"step_id": "S2", "note": "Too early"})
                self.assertEqual(c105_early["status_code"], 409, c105_early)
                self.assertEqual(c105_early.get("error_code"), "MANUAL_STEP_NOT_AWAITING")
                c105_s1 = svc2.confirm_manual_plan_step(tok_ops, run105, {"step_id": "S1", "note": "Confirm S1"})
                self.assertEqual(c105_s1["status_code"], 200, c105_s1)
                self.assertEqual(c105_s1["run"]["status"], "WAITING_MANUAL")
                self.assertEqual(c105_s1["run"]["evidence"]["progress_text"], "1/3")
                c105_dup = svc2.confirm_manual_plan_step(tok_ops, run105, {"step_id": "S1", "note": "Dup S1"})
                self.assertEqual(c105_dup["status_code"], 409, c105_dup)
                self.assertEqual(c105_dup.get("error_code"), "STEP_ALREADY_CONFIRMED")
                r105_cur = svc2.list_plan_runs(tok_ops, pid105)["runs"][0]
                self.assertEqual(r105_cur["status"], "WAITING_MANUAL")
                self.assertEqual([s["status"] for s in r105_cur["steps_result"]], ["MANUAL_CONFIRMED", "AWAITING_MANUAL_CONFIRMATION", "PENDING"])

                # Strict F-106 assertions after restart on REAL PG16
                f106_rec_b_after = {"n": 0}
                svc2.sp18_plans.register_isolated_job(
                    "JOB_PG16_F106_B", description_vi="PG16 F-106 B", handler=lambda _c: {"ok": False},
                    reconciler=lambda eid: (f106_rec_b_after.__setitem__("n", f106_rec_b_after["n"] + 1), {"completed": True, "detail": "BAD"})[1], enabled=True,
                )
                r106_pre = svc2.list_plan_runs(tok_ops, pid106)["runs"][0]
                self.assertEqual(r106_pre["status"], "NEEDS_RECONCILE")
                self.assertEqual(r106_pre["evidence"]["progress_text"], "1/2")
                self.assertEqual(r106_pre["steps_result"][0]["status"], "EXECUTED")
                self.assertEqual(r106_pre["steps_result"][0]["external_job_id"], "PG16-F106-A")
                self.assertIsNone(r106_pre["steps_result"][1].get("external_job_id"))
                self.assertIsNone(r106_pre.get("external_job_id"))
                r106_dup_s1 = svc2.reconcile_plan_run(tok_ops, run106, step_id="S1")
                self.assertEqual(r106_dup_s1["status_code"], 409, r106_dup_s1)
                self.assertEqual(r106_dup_s1.get("error_code"), "RECONCILE_STEP_NOT_NEEDED")
                r106_no_sid = svc2.reconcile_plan_run(tok_ops, run106)
                self.assertEqual(r106_no_sid["status_code"], 400, r106_no_sid)
                self.assertEqual(r106_no_sid.get("error_code"), "MISSING_STEP_ID")
                r106_s2 = svc2.reconcile_plan_run(tok_ops, run106, step_id="S2")
                self.assertEqual(r106_s2["status_code"], 409, r106_s2)
                self.assertEqual(r106_s2.get("error_code"), "MISSING_EXTERNAL_JOB_ID")
                self.assertEqual(f106_rec_b_after["n"], 0)
                self.assertEqual(r106_s2["run"]["status"], "NEEDS_RECONCILE")
                self.assertEqual(r106_s2["run"]["evidence"]["progress_text"], "1/2")

                self.assertEqual(svc2.system_info["runtime_mode"], "DEV")

                # SP-21 PG16 checks: org tree, A01 per-table DENY, A02 dual-group DENY > ALLOW
                fx_teams = [
                    {"id": "pg-bu", "name": "bu_pg", "teamType": "BusinessUnit", "parents": [], "defaultRoles": [{"name": "DataSteward"}]},
                    {"id": "pg-grp-a", "name": "grp_a", "teamType": "Group", "parents": [{"id": "pg-bu"}], "defaultRoles": [{"name": "DataEngineer"}]},
                    {"id": "pg-grp-b", "name": "grp_b", "teamType": "Group", "parents": [{"id": "pg-bu"}], "defaultRoles": [{"name": "DataConsumer"}]},
                ]
                ing = svc2.sp21.org.ingest_teams(fx_teams, om_instance="pg16-sp21", om_version="2.1.0", source="OM_CONTRACT_FIXTURE_DEMO")
                self.assertEqual(len(ing["teams"]), 3)
                svc2.sp21.org.assign_user_to_teams("de_bank_om", ["pg-grp-a", "pg-grp-b"], om_instance="pg16-sp21")
                svc2.sp21.pdp.add_policy_rule(
                    policy_id="PG-A02-ALLOW", policy_name="PG Allow",
                    source_type="SIMULATED_OFFLINE", subject_type="TEAM", subject_id="pg-grp-a",
                    resource_scope_type="asset_id", resource_scope_id="table:pg-tbl-1",
                    ew_actions=["configure_monitor"], effect="ALLOW", grant_origin="INHERITED",
                )
                svc2.sp21.pdp.add_policy_rule(
                    policy_id="PG-A02-DENY", policy_name="PG Deny",
                    source_type="SIMULATED_OFFLINE", subject_type="TEAM", subject_id="pg-grp-b",
                    resource_scope_type="asset_id", resource_scope_id="table:pg-tbl-1",
                    ew_actions=["configure_monitor"], effect="DENY", grant_origin="INHERITED",
                )
                dec_pg = svc2.sp21.pdp.evaluate(
                    cat.resolve_session(tok_de),
                    asset_id="table:pg-tbl-1", asset_type="table", action="configure_monitor", domain="banking",
                )
                self.assertFalse(dec_pg["allowed"])
                self.assertEqual(dec_pg["reason_code"], "EXPLICIT_DENY")
                svc2.sp21.pdp.remove_policy_rule("PG-A02-DENY")
                svc2.sp21.pdp.remove_policy_rule("PG-A02-ALLOW")

                # SP-21.1 PG16 checks: F-105 (permuted domains + DENY wins), F-106 (2 instances same UUID), F-107 (atomic org+catalog)
                from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
                import json as _json
                import urllib.parse as _up
                import openmetadata_adapter as _om

                def _make_om_mock(payload_state):
                    class _OMH(BaseHTTPRequestHandler):
                        def log_message(self, *_a):
                            pass
                        def do_GET(self):
                            p = _up.urlparse(self.path).path
                            if p == "/api/v1/system/version":
                                b = {"version": "2.1.0"}
                            elif p == "/api/v1/teams":
                                b = {"data": payload_state.get("teams", []), "paging": {}}
                            elif p == "/api/v1/users":
                                b = {"data": payload_state.get("users", []), "paging": {}}
                            elif p == "/api/v1/tables":
                                b = {"data": payload_state.get("tables", []), "paging": {}}
                            else:
                                b = {"data": [], "paging": {}}
                            raw_b = _json.dumps(b).encode("utf-8")
                            self.send_response(200)
                            self.send_header("Content-Type", "application/json")
                            self.send_header("Content-Length", str(len(raw_b)))
                            self.end_headers()
                            self.wfile.write(raw_b)
                    s = ThreadingHTTPServer(("127.0.0.1", 0), _OMH)
                    t = threading.Thread(target=s.serve_forever, daemon=True)
                    t.start()
                    return s, t

                s_a, t_a = _make_om_mock({
                    "teams": [{"id": "pg-t1", "name": "pg_t1", "teamType": "Group", "parents": []}],
                    "users": [{"id": "pg-u1", "name": "pg_u1", "email": "pg.u1@corp.local", "isActive": True, "teams": [{"id": "pg-t1"}], "roles": [{"name": "DataEngineer"}]}],
                    "tables": [
                        {"id": "pg-shared-uuid", "name": "orders", "fullyQualifiedName": "svc_a.d.sc.orders", "domains": [{"name": "banking"}, {"name": "finance"}], "owners": []},
                    ],
                })
                s_b, t_b = _make_om_mock({
                    "teams": [], "users": [],
                    "tables": [
                        {"id": "pg-shared-uuid", "name": "orders", "fullyQualifiedName": "svc_b.d.sc.orders", "domains": [{"name": "finance"}, {"name": "banking"}], "owners": []},
                    ],
                })
                try:
                    ada = _om.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{s_a.server_port}", jwt_token="pg-loop-a")
                    adb = _om.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{s_b.server_port}", jwt_token="pg-loop-b")
                    ra = svc2.sp21.catalog.sync_from_adapter(ada, om_instance="pg-inst-a", mode="full")
                    rb = svc2.sp21.catalog.sync_from_adapter(adb, om_instance="pg-inst-b", mode="full")
                    self.assertEqual(ra["status"], "PUBLISHED")
                    self.assertEqual(rb["status"], "PUBLISHED")
                    self.assertIsNotNone(svc2.sp21.catalog.get_asset_by_id("pg-inst-a:table:pg-shared-uuid"))
                    self.assertIsNotNone(svc2.sp21.catalog.get_asset_by_id("pg-inst-b:table:pg-shared-uuid"))
                    self.assertIsNone(svc2.sp21.catalog.get_asset_by_id("table:pg-shared-uuid"))
                    self.assertIn("pg-t1", svc2.sp21.org.get_user_effective_teams("pg-u1", om_instance="pg-inst-a"))
                    svc2.sp21.pdp.add_policy_rule(
                        policy_id="PG-F105-DENY-FIN", policy_name="Deny finance",
                        subject_type="USER", subject_id="de_bank_om",
                        resource_scope_type="domain", resource_scope_id="finance",
                        ew_actions=["view_asset"], effect="DENY",
                    )
                    u_de_pg = cat.resolve_session(tok_de)
                    d1 = svc2.sp21.pdp.evaluate(u_de_pg, asset_id="pg-inst-a:table:pg-shared-uuid", action="view_asset")
                    d2 = svc2.sp21.pdp.evaluate(u_de_pg, asset_id="pg-inst-b:table:pg-shared-uuid", action="view_asset")
                    self.assertFalse(d1["allowed"])
                    self.assertFalse(d2["allowed"])
                    self.assertEqual((d1["reason_code"], d2["reason_code"]), ("EXPLICIT_DENY", "EXPLICIT_DENY"))
                    svc2.sp21.pdp.remove_policy_rule("PG-F105-DENY-FIN")

                    # SP-21.2 PG16 checks: F-109 policy instance isolation, F-110 SQL 008 UP->re-run->DOWN->UP with full legacy links,
                    # F-111 full-snapshot tombstone, F-112 ambiguous bare FQN 409
                    svc2.sp21.pdp.add_policy_rule(
                        policy_id="PG-F109-DENY-A", policy_name="Deny inst-a only",
                        subject_type="USER", subject_id="de_bank_om",
                        resource_scope_type="domain", resource_scope_id="banking",
                        ew_actions=["view_asset"], effect="DENY", om_instance="pg-inst-a",
                    )
                    da_109 = svc2.sp21.pdp.evaluate(u_de_pg, asset_id="pg-inst-a:table:pg-shared-uuid", action="view_asset")
                    db_109 = svc2.sp21.pdp.evaluate(u_de_pg, asset_id="pg-inst-b:table:pg-shared-uuid", action="view_asset")
                    self.assertFalse(da_109["allowed"])
                    self.assertTrue(db_109["allowed"])
                    svc2.sp21.pdp.remove_policy_rule("PG-F109-DENY-A")

                    # F-112 on PG16: sync same FQN on pg-inst-b too -> bare FQN returns 409 AMBIGUOUS_ASSET_FQN
                    svc2.con.execute(
                        "UPDATE sp21_om_asset_catalog SET fqn=? WHERE asset_id=?",
                        ("pg_dup.dwh.public.payments", "pg-inst-a:table:pg-shared-uuid"),
                    )
                    svc2.con.execute(
                        "UPDATE sp21_om_asset_catalog SET fqn=? WHERE asset_id=?",
                        ("pg_dup.dwh.public.payments", "pg-inst-b:table:pg-shared-uuid"),
                    )
                    svc2.con.commit()
                    amb_pg = svc2.get_asset_detail(tok_admin, "pg_dup.dwh.public.payments")
                    self.assertEqual(amb_pg["status_code"], 409, amb_pg)
                    self.assertEqual(amb_pg.get("error_code"), "AMBIGUOUS_ASSET_FQN")

                    # F-111 on PG16: tombstone when user omitted in full snapshot
                    svc2.sp21.org.ingest_users([], om_instance="pg-inst-a", om_version="2.1.0", source="OPENMETADATA_REST", replace_instance=True)
                    lc_pg = svc2.sp21.org.get_user_lifecycle("pg-u1", om_instance="pg-inst-a")
                    self.assertTrue(lc_pg["known"] and lc_pg["deleted"] and not lc_pg["active"])
                    self.assertEqual(lc_pg["sync_status"], "MISSING_IN_FULL_SNAPSHOT")

                    # F-110 on PG16: real SQL 008 UP -> idempotent re-run -> DOWN -> UP preserving monitor, incident, plan, policy
                    leg_id = "table:pg-leg-210"
                    can_id = "pg-leg:table:pg-leg-210"
                    now_pg = svc2.clock.now().isoformat()
                    for _sql_del in (
                        "DELETE FROM spm05_plan WHERE plan_id='PLN-PG-LEG'",
                        "DELETE FROM spm05_incident WHERE incident_id='INC-PG-LEG'",
                        "DELETE FROM spm05_monitor WHERE monitor_id='MON-PG-LEG'",
                        "DELETE FROM sp21_om_policy_rule WHERE policy_id='POL-PG-LEG'",
                        "DELETE FROM sp21_asset_id_migration_map WHERE om_entity_id='pg-leg-210'",
                        "DELETE FROM sp21_om_asset_catalog WHERE om_entity_id='pg-leg-210'",
                    ):
                        svc2.con.execute(_sql_del)
                    svc2.con.execute(
                        "INSERT INTO sp21_om_asset_catalog(asset_id,om_instance,om_entity_id,om_entity_type,fqn,previous_fqns_json,name,snapshot_id,source,created_at,updated_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (leg_id, "pg-leg", "pg-leg-210", "table", "pg_leg.d.sc.t", "[]", "t", "SNAP-PG0", "OPENMETADATA_REST", now_pg, now_pg),
                    )
                    svc2.con.execute(
                        "INSERT INTO spm05_monitor(monitor_id,alert_code,dq_code,name_vi,asset_fqn,asset_id,domain,detector,mode,tier,config_json,version,history_json,created_by,updated_at) "
                        "VALUES('MON-PG-LEG','LW01','LW01','PG Legacy Mon','pg_leg.d.sc.t',?,'banking','rule_based','ACTIVE',1,'{}',1,'[]','admin_sys_om',?)",
                        (leg_id, now_pg),
                    )
                    svc2.con.execute(
                        "INSERT INTO spm05_incident(incident_id,title,description_vi,asset_fqn,asset_name,asset_id,domain,dq_code,dq_dimension,monitor_id,metric,priority,severity,tier,incident_status,assignment_status,approval_status,notification_status,recovery_status,om_sync_status,is_root,detection_method,detection_type,confidence,provenance,detected_at,sla_deadline_at,sla_minutes_left,overdue,original_evidence_json,downstream_json,verified_downstreams_json,root_causes_json,version,escalation_history_json,occurrences_json) "
                        "VALUES('INC-PG-LEG','PG Legacy Inc','PG','pg_leg.d.sc.t','t',?,'banking','LW01','completeness','MON-PG-LEG','null_rate','P1','HIGH',1,'NEW','UNASSIGNED','NONE','QUEUED','STILL_FAILING','PENDING',1,'rule_based','anomaly','HIGH','TEST',?,?,30,0,'{}','[]','[]','[]',1,'[]','[]')",
                        (leg_id, now_pg, now_pg),
                    )
                    svc2.con.execute(
                        "INSERT INTO spm05_plan(plan_id,incident_id,title,summary,asset_fqn,asset_id,domain,risk_level,steps_json,evidence_refs_json,success_criteria,rollback_plan,proposer_id,state,created_at,updated_at) "
                        "VALUES('PLN-PG-LEG','INC-PG-LEG','PG Legacy Plan','Sum','pg_leg.d.sc.t',?,'banking','LOW','[]','[]','Pass','Rollback','admin_sys_om','DRAFT',?,?)",
                        (leg_id, now_pg, now_pg),
                    )
                    svc2.sp21.pdp.add_policy_rule(
                        policy_id="POL-PG-LEG", policy_name="PG Legacy Pol",
                        subject_type="USER", subject_id="de_bank_om",
                        resource_scope_type="asset_id", resource_scope_id=leg_id,
                        ew_actions=["view_asset"], effect="ALLOW",
                    )
                    svc2.con.commit()
                    up008 = (up_dir / "008_sp21_1_canonical_asset_id_up.sql").read_text(encoding="utf-8")
                    dn008 = (down_dir / "008_sp21_1_canonical_asset_id_down.sql").read_text(encoding="utf-8")
                    try:
                        with closing(pg_drv.connect(dsn)) as mig_pg:
                            mig_pg.autocommit = False
                            with closing(mig_pg.cursor()) as mcur:
                                for _ in range(2):
                                    for st_sql in sp08_core._split_sql_statements(up008):
                                        mcur.execute(st_sql)
                                    mig_pg.commit()
                                mcur.execute("SELECT asset_id FROM spm05_monitor WHERE monitor_id='MON-PG-LEG'")
                                self.assertEqual(mcur.fetchone()[0], can_id)
                                mcur.execute("SELECT asset_id FROM spm05_incident WHERE incident_id='INC-PG-LEG'")
                                self.assertEqual(mcur.fetchone()[0], can_id)
                                mcur.execute("SELECT asset_id FROM spm05_plan WHERE plan_id='PLN-PG-LEG'")
                                self.assertEqual(mcur.fetchone()[0], can_id)
                                mcur.execute("SELECT resource_scope_id FROM sp21_om_policy_rule WHERE policy_id='POL-PG-LEG'")
                                self.assertEqual(mcur.fetchone()[0], can_id)
                                for st_sql in sp08_core._split_sql_statements(dn008):
                                    mcur.execute(st_sql)
                                mig_pg.commit()
                                mcur.execute("SELECT asset_id FROM spm05_monitor WHERE monitor_id='MON-PG-LEG'")
                                self.assertEqual(mcur.fetchone()[0], leg_id)
                                mcur.execute("SELECT asset_id FROM spm05_plan WHERE plan_id='PLN-PG-LEG'")
                                self.assertEqual(mcur.fetchone()[0], leg_id)
                                mcur.execute("SELECT resource_scope_id FROM sp21_om_policy_rule WHERE policy_id='POL-PG-LEG'")
                                self.assertEqual(mcur.fetchone()[0], leg_id)
                                for st_sql in sp08_core._split_sql_statements(up008):
                                    mcur.execute(st_sql)
                                mig_pg.commit()
                                mcur.execute("SELECT asset_id FROM spm05_incident WHERE incident_id='INC-PG-LEG'")
                                self.assertEqual(mcur.fetchone()[0], can_id)
                    finally:
                        for _sql_del in (
                            "DELETE FROM spm05_plan WHERE plan_id='PLN-PG-LEG'",
                            "DELETE FROM spm05_incident WHERE incident_id='INC-PG-LEG'",
                            "DELETE FROM spm05_monitor WHERE monitor_id='MON-PG-LEG'",
                            "DELETE FROM sp21_om_policy_rule WHERE policy_id='POL-PG-LEG'",
                            "DELETE FROM sp21_asset_id_migration_map WHERE om_entity_id='pg-leg-210'",
                            "DELETE FROM sp21_om_asset_catalog WHERE om_entity_id='pg-leg-210'",
                        ):
                            svc2.con.execute(_sql_del)
                        svc2.con.commit()
                finally:
                    s_a.shutdown(); s_a.server_close(); t_a.join(timeout=5)
                    s_b.shutdown(); s_b.server_close(); t_b.join(timeout=5)
            finally:
                svc2.close()
