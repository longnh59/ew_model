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

    def test_sp17_sp18_pg16_migrations_and_e2e(self):
        """SP-18.1 PG16 Integration: migrations 005/006 UP->DOWN->UP, import/mapping/test/discover, F-96/F-97/F-98 & restart."""
        import pathlib
        import sqlite3
        import tempfile
        from contextlib import closing
        import sp12_migration_runner as mig_runner

        dsn = os.environ["EW_PG16_TEST_DSN"]
        root = pathlib.Path(__file__).resolve().parent.parent
        up_dir = root / "deploy" / "migrations" / "up"
        down_dir = root / "deploy" / "migrations" / "down"
        self.assertTrue((up_dir / "005_sp17_om_source_import_up.sql").is_file())
        self.assertTrue((up_dir / "006_sp18_ai_plans_and_runs_up.sql").is_file())
        self.assertTrue((down_dir / "005_sp17_om_source_import_down.sql").is_file())
        self.assertTrue((down_dir / "006_sp18_ai_plans_and_runs_down.sql").is_file())

        import psycopg2  # type: ignore[import-not-found]
        with closing(psycopg2.connect(dsn)) as raw_pg:
            raw_pg.autocommit = False
            with closing(raw_pg.cursor()) as cur:
                # Migrations 005/006 UP -> DOWN -> UP idempotency check
                for fname in ("005_sp17_om_source_import_up.sql", "006_sp18_ai_plans_and_runs_up.sql"):
                    cur.execute((up_dir / fname).read_text(encoding="utf-8"))
                raw_pg.commit()
                for fname in ("006_sp18_ai_plans_and_runs_down.sql", "005_sp17_om_source_import_down.sql"):
                    cur.execute((down_dir / fname).read_text(encoding="utf-8"))
                raw_pg.commit()
                for fname in ("005_sp17_om_source_import_up.sql", "006_sp18_ai_plans_and_runs_up.sql"):
                    cur.execute((up_dir / fname).read_text(encoding="utf-8"))
                raw_pg.commit()

        h = iam.TestSP06IamAndOpenMetadataRestCatalog()
        h.setUp()
        self.addCleanup(h.tearDown)
        h.catalog.sync_all(page_size=2)
        tok_admin = h._tok("admin.sys@corp.local")
        tok_de = h._tok("de.bank@corp.local")
        tok_own = h._tok("owner.bank@corp.local")
        tok_ops = h._tok("ops.core@corp.local")
        _ = mig_runner

        with tempfile.TemporaryDirectory() as tmp_s, patch.dict(os.environ, EW_AI_VAULT_MASTER_KEY=secrets.token_hex(32)):
            src_db = pathlib.Path(tmp_s) / "pg16_sp17_src.db"
            with closing(sqlite3.connect(src_db)) as scon:
                scon.execute("CREATE TABLE orders_pg16 (id INTEGER PRIMARY KEY, email TEXT, observed_for TEXT, updated_at TEXT)")
                scon.execute("INSERT INTO orders_pg16(id,email,observed_for,updated_at) VALUES(1,'a@example.invalid','2026-12-25','2026-12-25T06:00:00+07:00')")
                scon.commit()

            # Instance 1: SP-17 import/mapping/test/discover + SP-18.1 F-96/F-97/F-98
            svc1 = SPM05OperatorService(db_path="", production_mode=True, pg_dsn=dsn, rest_iam_catalog=h.catalog)
            try:
                svc1._refresh_fixture_from_rest_catalog()
                reg = svc1.upsert_db_connection(tok_admin, {"db_type": "sqlite", "name": "PG16 SP17 Lab", "path": str(src_db), "read_only": True})
                self.assertEqual(reg.get("status_code", 200), 201 if "status_code" in reg else 200)
                cid = reg["connection"]["conn_id"]
                tst = svc1.config_store.test_saved_connection(cid)
                self.assertTrue(tst["ok"])
                disc = svc1.config_store.discover_saved_connection(cid)
                self.assertTrue(any(t["table"] == "orders_pg16" for t in disc["tables"]))

                p1 = svc1.create_action_plan(tok_de, "INC-003", {
                    "title": "PG16 F-96 V1",
                    "steps": [{"tool_code": "check_registered_source", "params": {"conn_id": cid, "table_name": "orders_pg16"}, "label": "Check"}],
                    "rollback_plan": "Restore",
                    "submit_for_approval": True,
                })
                pid = p1["plan_id"]
                svc1.transition_action_plan(tok_own, pid, "approve", expected_version=1, reason="Approve V1")
                enq = svc1.execute_action_plan(tok_ops, pid, {"confirm_execution": True, "run_immediately": False})
                run_id = enq["run"]["run_id"]
                svc1.update_plan_draft(tok_de, pid, {"expected_version": 1, "title": "PG16 F-96 V2 Draft"})
            finally:
                svc1.close()

            # Instance 2 (Restart persistence check on PG16)
            svc2 = SPM05OperatorService(db_path="", production_mode=True, pg_dsn=dsn, rest_iam_catalog=h.catalog)
            try:
                svc2._refresh_fixture_from_rest_catalog()
                self.assertIsNone(svc2.sp18_plans.claim_next_run(worker_id="pg16-w2", target_run_id=run_id))
                runs = svc2.list_plan_runs(tok_ops, pid)["runs"]
                self.assertEqual(runs[0]["status"], "BLOCKED")
                self.assertEqual(svc2.system_info["runtime_mode"], "DEV")
            finally:
                svc2.close()
