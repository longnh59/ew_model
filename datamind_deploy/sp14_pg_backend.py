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
