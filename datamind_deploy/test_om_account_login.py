"""Tests for OpenMetadata-first Email+Password login/logout & account provisioning."""
from __future__ import annotations

import base64
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.parse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PACK_DIR = ROOT / "deploy" / "demo_multi_storage"
for _p in (str(ROOT / "dq_ew"), str(HERE), str(PACK_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import om_rest_iam_catalog as rest_iam
import om_spm05_service as spm05_service
import openmetadata_adapter as om_adapter
import provision_om_accounts as prov

OIDC_SECRET = "test-om-login-hs256-secret"
OIDC_ISSUER = "https://oidc-dev.local"
OIDC_AUDIENCE = "ew-model-dev"
BOT_TOKEN = "om-login-mock-bot-token"

USERS_CREDS = {
    "de.bank@datamind.local": "BankPass!123",
    "noaccess@datamind.local": "NoAccess!123",
    "inactive@datamind.local": "Inactive!123",
}


def _make_om_login_handler():
    class _OMLoginHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _send_json(self, code: int, payload: dict):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            parts = urllib.parse.urlsplit(self.path)
            if parts.path != "/api/v1/users/login":
                return self._send_json(404, {"code": 404})
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            email = str(body.get("email") or "").strip().lower()
            try:
                pw = base64.b64decode(body.get("password") or "").decode("utf-8")
            except Exception:
                return self._send_json(400, {"code": 400, "message": "Invalid base64 password"})
            if USERS_CREDS.get(email) == pw:
                return self._send_json(200, {"accessToken": f"om-tok-{email}", "tokenType": "Bearer"})
            return self._send_json(401, {"code": 401, "message": "Invalid email or password"})

        def do_GET(self):
            parts = urllib.parse.urlsplit(self.path)
            if parts.path == "/api/v1/permissions/table":  # chỉ trả lời bằng token của người dùng, không phải token bot
                if self.headers.get("Authorization") != "Bearer om-tok-de.bank@datamind.local":
                    return self._send_json(401, {"code": 401})
                if self.server.view_access is None:
                    return self._send_json(503, {"code": 503})
                return self._send_json(200, {"resource": "table", "permissions": [{"operation": "ViewAll", "access": self.server.view_access}]})
            if self.headers.get("Authorization") != f"Bearer {BOT_TOKEN}":
                return self._send_json(401, {"code": 401})
            if parts.path == "/api/v1/system/version":
                return self._send_json(200, {"version": "2.1.2"})
            if parts.path == "/api/v1/users":
                return self._send_json(200, {
                    "data": [
                        {
                            "id": "u-de-bank",
                            "name": "de_bank",
                            "displayName": "Minh (DE Banking)",
                            "email": "de.bank@datamind.local",
                            "isAdmin": False,
                            "deleted": False,
                            "roles": [{"name": "DataEngineer"}],
                            "teams": [{"name": "team_banking_ops"}],
                            "domains": [{"name": "banking"}],
                        },
                        {
                            "id": "u-noaccess",
                            "name": "noaccess",
                            "displayName": "No Role User",
                            "email": "noaccess@datamind.local",
                            "isAdmin": False,
                            "deleted": False,
                            "roles": [],
                            "teams": [],
                            "domains": [],
                        },
                        {
                            "id": "u-inactive",
                            "name": "inactive",
                            "displayName": "Inactive User",
                            "email": "inactive@datamind.local",
                            "isAdmin": False,
                            "deleted": True,
                            "roles": [{"name": "DataEngineer"}],
                            "teams": [],
                            "domains": [{"name": "banking"}],
                        },
                    ],
                    "paging": {"total": 3},
                })
            if parts.path == "/api/v1/teams":
                return self._send_json(200, {
                    "data": [{"id": "t-bank", "name": "team_banking_ops", "domains": [{"name": "banking"}], "defaultRoles": [{"name": "DataEngineer"}]}],
                    "paging": {"total": 1},
                })
            if parts.path in ("/api/v1/roles", "/api/v1/domains", "/api/v1/tables", "/api/v1/pipelines", "/api/v1/dashboards"):
                return self._send_json(200, {"data": [], "paging": {"total": 0}})
            return self._send_json(404, {"code": 404})

    return _OMLoginHandler


class TestOMAccountLogin(unittest.TestCase):
    def setUp(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _make_om_login_handler())
        self.httpd.view_access = "allow"
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()
        self.root = f"http://127.0.0.1:{self.httpd.server_port}"
        adapter = om_adapter.OpenMetadataAdapter(base_url=self.root, jwt_token=BOT_TOKEN, timeout=5, max_retries=0)
        verifier = rest_iam.StdlibOIDCVerifier(
            shared_secret=OIDC_SECRET,
            issuer=OIDC_ISSUER,
            audience=OIDC_AUDIENCE,
        )
        self.cat = rest_iam.OpenMetadataRestIamCatalog(adapter, oidc_verifier=verifier, production_mode=True)
        self.cat.sync_all(include_lineage=False)
        self.svc = spm05_service.SPM05OperatorService(
            db_path=":memory:",
            production_mode=True,
            rest_iam_catalog=self.cat,
            allow_local_sqlite_in_prod=True,
            om_base_url=self.root,
        )
        self.svc._refresh_fixture_from_rest_catalog()

    def tearDown(self):
        self.svc.close()
        self.httpd.shutdown()
        self.thread.join(timeout=2)
        self.httpd.server_close()

    def test_01_valid_om_account_login_issues_working_jwt(self):
        res = self.svc.login_with_om_account({"email": "de.bank@datamind.local", "password": "BankPass!123"})
        self.assertEqual(res["status_code"], 200, res)
        tok = res["token"]
        self.assertTrue(tok and "." in tok)
        self.assertEqual(res["user"]["role"], "Data Engineer")
        boot = self.svc.get_bootstrap(tok)
        self.assertEqual(boot["status_code"], 200, boot)
        self.assertEqual(boot["user"]["user_id"], "de_bank")
        # Ensure audit log never stores password or JWT token
        aud = self.svc.con.execute("SELECT * FROM spm05_audit WHERE action='auth_login'").fetchall()
        self.assertTrue(aud)
        joined = " ".join(str(x) for r in aud for x in dict(r).values())
        self.assertNotIn("BankPass!123", joined)
        self.assertNotIn(tok, joined)

    def test_02_wrong_password_returns_401_and_throttles_after_5_failures(self):
        for _ in range(5):
            r = self.svc.login_with_om_account({"email": "de.bank@datamind.local", "password": "wrong"})
            self.assertEqual(r["status_code"], 401)
        blocked = self.svc.login_with_om_account({"email": "de.bank@datamind.local", "password": "BankPass!123"})
        self.assertEqual(blocked["status_code"], 429)

    def test_03_inactive_or_noaccess_user_denied_403(self):
        r_no = self.svc.login_with_om_account({"email": "noaccess@datamind.local", "password": "NoAccess!123"})
        self.assertEqual(r_no["status_code"], 403, r_no)
        r_in = self.svc.login_with_om_account({"email": "inactive@datamind.local", "password": "Inactive!123"})
        self.assertEqual(r_in["status_code"], 403, r_in)

    def test_04_logout_revokes_jti_immediately(self):
        res = self.svc.login_with_om_account({"email": "de.bank@datamind.local", "password": "BankPass!123"})
        self.assertEqual(res["status_code"], 200)
        tok = res["token"]
        self.assertEqual(self.svc.get_bootstrap(tok)["status_code"], 200)
        out = self.svc.logout_session(tok)
        self.assertEqual(out["status_code"], 200)
        self.assertEqual(self.svc.get_bootstrap(tok)["status_code"], 401)

    def test_06_table_permission_is_asked_with_the_users_own_token(self):
        for access, verified, notice in (("allow", True, None), ("conditionalAllow", None, "kèm điều kiện"), ("deny", None, "không cấp quyền"), (None, None, "chưa trả lời")):
            self.httpd.view_access = access
            tok = self.svc.login_with_om_account({"email": "de.bank@datamind.local", "password": "BankPass!123"})["token"]
            boot = self.svc.get_bootstrap(tok)
            self.assertEqual(boot["user"].get("om_permissions_verified"), verified, access)
            if notice is None:
                self.assertIsNone(boot["access_notice"])
            else:
                self.assertIn(notice, boot["access_notice"]["message"])

    def test_provision_creates_roles_by_policy_name_and_reports_failed_updates(self):
        """OpenMetadata nhận tên chính sách khi tạo vai trò; lỗi cập nhật tài khoản có sẵn phải được báo ra."""
        made, ops = [], []

        class Client:
            def __init__(self, url): pass
            def login_admin(self, *a): return "t"
            def safe_get(self, path):
                if path.startswith("/policies"):
                    return {"data": [{"id": "p-1", "name": "DataStewardPolicy"}]}
                return {"id": "u-1"} if path.startswith("/users/name/") else {"data": []}
            def safe_put(self, path, body):
                if path == "/roles":
                    if body["policies"] != ["DataStewardPolicy"]:
                        return False, {}, "HTTP 404: policy not found"
                    made.append(body["name"])
                return True, {"id": body["name"]}, ""
            def req(self, method, path, body=None, **kw):
                ops.extend(o["op"] for o in body)
                raise urllib.error.HTTPError(path, 400, "x", {}, io.BytesIO("sai trường".encode()))

        env = {"OM_ADMIN_PASSWORD": "x" * 8, "DEMO_USER_PASSWORD": "y" * 8}
        with patch.object(prov, "OMAdminClient", Client), patch.dict(os.environ, env):
            out = prov.provision()
        self.assertLessEqual({"DataEngineer", "DataOwner", "DataPlatformOps"}, set(made))
        self.assertEqual(set(ops), {"add"})
        self.assertEqual((out["ok"], out["errors_count"]), (False, len(prov.PROVISION_ACCOUNTS)))

    def test_05_provision_om_accounts_dry_run_and_reset_script_exist(self):
        buf = io.StringIO()
        with patch("urllib.request.urlopen", side_effect=AssertionError("Network forbidden in dry-run")):
            with redirect_stdout(buf):
                rc = prov.main(["--dry-run"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["network_calls_made"], 0)
        self.assertEqual(data["accounts_count"], 6)
        doms = {d for a in data["accounts"] for d in a["domains"]}
        self.assertEqual(doms, {"Banking", "Ecommerce", "Digital", "Finance"})
        reset_sh = PACK_DIR / "reset_ew_and_provision_accounts.sh"
        self.assertTrue(reset_sh.is_file())


if __name__ == "__main__":
    unittest.main()
