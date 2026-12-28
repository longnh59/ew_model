"""SP-19: exercise the Workspace and a disposable, paged HTTP catalog."""
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from om_spm05_service import SPM05OperatorService
from om_workspace_server import create_server
from test_sp18_3_execution_integrity import _http_req


class Pilot(unittest.TestCase):
    def server(self, httpd):
        worker = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return f"http://127.0.0.1:{httpd.server_port}"

    def setUp(self):
        self.calls = []
        self.behavior = ""
        case = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                path = urlsplit(self.path)
                case.calls.append(path.path)
                if self.headers.get("Authorization") != "Bearer offline-pilot-token":
                    self.send_error(401)
                    return
                if case.behavior == "redirect":
                    self.send_response(302)
                    self.send_header("Location", "/elsewhere")
                    self.end_headers()
                    return
                if path.path == "/api/v1/system/version":
                    data = {"version": "1.5.4"}
                elif path.path == "/api/v1/tables":
                    args = parse_qs(path.query)
                    if args.get("databaseSchema") != ["svc.db.sales"]:
                        self.send_error(400)
                        return
                    last = "after" in args
                    schema = "svc.db.other" if case.behavior == "wrong" else "svc.db.sales"
                    row = dict(fullyQualifiedName=schema + (".t2" if last else ".t1"),
                               owners=[] if last else [{"name": "private-owner"}],
                               columns=[{"name": "private-column"}])
                    more = not last or case.behavior == "cycle"
                    data = {"data": [row], "paging": {"total": 2, "after": "cursor" if more else None}}
                else:
                    data = {"data": [{"name": "private-user"}], "paging": {"total": 3}}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())

        self.root = self.server(ThreadingHTTPServer(("127.0.0.1", 0), Handler))
        self.enterContext(patch.dict(os.environ, OM_BOT_TOKEN="offline-pilot-token"))
        self.svc = SPM05OperatorService(om_base_url=self.root)
        self.addCleanup(self.svc.close)
        self.base = self.server(create_server("127.0.0.1", 0, ui_mode="spm05", spm05_service=self.svc))
        self.cfg = {"base_url": self.root + "/api/v1/", "token_env": "env:OM_BOT_TOKEN",
                    "auth_provider": "jwt_bot", "pilot_schema": "svc.db.sales"}
        self.assertEqual(self.save()[0], 200)

    def post(self, route, body=None, token="sess-admin-sys"):
        return _http_req(self.base, "POST", "/api/v2/config/" + route, token=token, body=body or {})

    def save(self, **values):
        return self.post("sections/openmetadata_connection", {"reason": "Pilot", "value": {**self.cfg, **values}})

    def test_offline_and_permissions(self):
        result = self.post("openmetadata/preflight")[1]
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["network_calls_made"], 0)
        self.assertEqual(self.post("openmetadata/preview", token="sess-de-bank")[0], 403)
        self.assertEqual(self.post("openmetadata/preview", {"url": self.root})[0], 400)
        self.assertEqual(self.calls, [])

    def test_paginated_read_only(self):
        prior = set(self.svc.iam.users_by_id)
        code, result = self.post("openmetadata/preview")
        self.assertEqual(code, 200)
        self.assertEqual(result["verification_status"], "PREVIEW_ONLY", result)
        self.assertEqual((result["tables"], result["columns"], result["missing_owner"]), (2, 2, 1))
        self.assertEqual(result["counts"]["users"], 3)
        self.assertEqual(self.calls.count("/api/v1/tables"), 2)
        self.assertEqual(set(self.svc.iam.users_by_id), prior)
        self.assertNotIn("private-", str(result))
        self.assertNotIn("offline-pilot-token", str(self.svc.get_config_center("sess-admin-sys")))

    def test_reject_invalid_or_unapproved(self):
        for bad in (dict(token_env="other"), dict(token_env="POSTGRES_PASSWORD"),
                    dict(base_url="https://bot:password@example.invalid"), dict(base_url="http://dev.invalid"),
                    dict(pilot_schema="*"), dict(credential_rotation_max_days=-1)):
            self.assertEqual(self.save(**bad)[0], 400, bad)
        self.assertEqual(self.save(base_url="https://other.invalid")[0], 200)
        self.assertEqual(self.post("openmetadata/preview")[1]["verification_status"], "UNAPPROVED_SERVER")
        self.assertFalse(self.calls)

    def test_redirect_wrong_scope_and_cursor_cycle(self):
        for behavior, expected in [("redirect", "HTTP_ERROR"), ("wrong", "SCOPE_MISMATCH"), ("cycle", "INCOMPLETE")]:
            self.behavior = behavior
            result = self.post("openmetadata/preview")[1]
            self.assertEqual(result["verification_status"], expected)
            self.assertNotIn("tables", result)
        self.assertNotIn("/elsewhere", self.calls)

    def test_missing_credentials_and_schema(self):
        self.save(pilot_schema="")
        self.assertEqual(self.post("openmetadata/preview")[1]["verification_status"], "MISSING_SCOPE")
        with patch.dict(os.environ, OM_BOT_TOKEN=""):
            self.assertEqual(self.post("openmetadata/test")[1]["verification_status"], "NO_CREDENTIAL")
        self.assertFalse(self.calls)
