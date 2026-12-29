"""Hồi quy tương thích OpenMetadata 2.1.2 & REST IAM parity (GET /api/v2/governance, assign, sp17 om-catalog, sp11 preflight, sp19 pilot)."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import patch
import urllib.parse
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import om_rest_iam_catalog as rest_iam
import om_spm05_iam as spm05_iam
import om_spm05_service as spm05_service
import openmetadata_adapter as om_adapter
import sp11_om_preflight as pre
import sp19_om_pilot as pilot

OIDC_SECRET = "test-om-212-hs256-secret"
OIDC_ISSUER = "https://oidc-dev.local"
OIDC_AUDIENCE = "ew-model-dev"
BOT_TOKEN = "om-212-mock-bot-token"
SAMPLE_TABLE_FQN = "pg_dev.ewdev.public.orders"


def _make_strict_om_212_handler(calls: list[tuple[str, dict[str, list[str]]]]):
    class _StrictOM212Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _send_json(self, code: int, payload: dict):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            parts = urllib.parse.urlsplit(self.path)
            qs = urllib.parse.parse_qs(parts.query)
            calls.append((parts.path, qs))

            if parts.path == "/jwks.json":
                return self._send_json(200, {"keys": [{"kty": "RSA", "kid": "k212"}]})

            if self.headers.get("Authorization") != f"Bearer {BOT_TOKEN}":
                return self._send_json(401, {"code": 401, "message": "Unauthorized"})

            if parts.path == "/api/v1/system/version":
                return self._send_json(200, {"version": "2.1.2", "revision": "om212-mock"})

            if parts.path == "/api/v1/tables":
                raw_fields = (qs.get("fields") or [""])[0]
                field_set = {f.strip() for f in raw_fields.split(",") if f.strip()}
                # Strict OM 2.1.2 rules: reject removed singular 'domain' and 'owner' fields.
                if "domain" in field_set:
                    return self._send_json(400, {"code": 400, "message": "Invalid field name domain"})
                if "owner" in field_set:
                    return self._send_json(400, {"code": 400, "message": "Invalid field name owner"})
                table_row = {
                    "id": "tbl-orders-001",
                    "name": "orders",
                    "fullyQualifiedName": SAMPLE_TABLE_FQN,
                    "service": {"id": "svc-pg-001", "name": "pg_dev", "type": "databaseService"},
                    "serviceType": "Postgres",
                    "database": {"id": "db-ewdev-001", "name": "ewdev", "type": "database"},
                    "databaseSchema": {"id": "sch-pub-001", "name": "public", "type": "databaseSchema"},
                    "owners": [{"id": "u-admin", "name": "admin", "type": "user"}],
                    "domains": [{"id": "dom-banking", "name": "banking", "type": "domain"}],
                    "tags": [],
                    "columns": [
                        {"name": "order_id", "dataType": "BIGINT", "dataTypeDisplay": "bigint"},
                        {"name": "amount", "dataType": "DECIMAL", "dataTypeDisplay": "decimal"},
                    ],
                }
                return self._send_json(200, {"data": [table_row], "paging": {"total": 1}})

            if parts.path == "/api/v1/users":
                users = [
                    {
                        "id": "u-admin",
                        "name": "admin",
                        "displayName": "Admin",
                        "email": "admin@open-metadata.org",
                        "isAdmin": True,
                        "deleted": False,
                        "roles": [],
                        "teams": [],
                        "domains": [],
                    },
                    {
                        "id": "u-de-bank",
                        "name": "de.bank",
                        "displayName": "DE Banking",
                        "email": "de.bank@example.local",
                        "isAdmin": False,
                        "deleted": False,
                        "roles": [{"name": "DataEngineer"}],
                        "teams": [{"name": "team_banking"}],
                        "domains": [{"name": "banking"}],
                    },
                    {
                        "id": "u-inactive",
                        "name": "inactive.user",
                        "displayName": "Inactive User",
                        "email": "inactive@example.local",
                        "isAdmin": False,
                        "deleted": True,
                        "roles": [{"name": "DataEngineer"}],
                        "teams": [{"name": "team_banking"}],
                        "domains": [{"name": "banking"}],
                    },
                ]
                return self._send_json(200, {"data": users, "paging": {"total": len(users)}})

            if parts.path == "/api/v1/teams":
                teams = [
                    {
                        "id": "t-bank",
                        "name": "team_banking",
                        "displayName": "Banking Team",
                        "defaultRoles": [{"name": "DataEngineer"}],
                        "domains": [{"name": "banking"}],
                        "users": [{"id": "u-de-bank", "name": "de.bank"}],
                    }
                ]
                return self._send_json(200, {"data": teams, "paging": {"total": len(teams)}})

            if parts.path == "/api/v1/roles":
                roles = [{"id": "r-de", "name": "DataEngineer", "policies": []}]
                return self._send_json(200, {"data": roles, "paging": {"total": len(roles)}})

            if parts.path == "/api/v1/domains":
                domains = [{"id": "dom-banking", "name": "banking", "fullyQualifiedName": "banking"}]
                return self._send_json(200, {"data": domains, "paging": {"total": len(domains)}})

            if parts.path == "/api/v1/services/databaseServices":
                svcs = [{"id": "svc-pg-001", "name": "pg_dev", "serviceType": "Postgres"}]
                return self._send_json(200, {"data": svcs, "paging": {"total": len(svcs)}})

            if parts.path in ("/api/v1/pipelines", "/api/v1/dashboards"):
                return self._send_json(200, {"data": [], "paging": {"total": 0}})

            if parts.path.startswith("/api/v1/lineage/"):
                return self._send_json(200, {
                    "entity": {"fullyQualifiedName": SAMPLE_TABLE_FQN},
                    "upstreamEdges": [],
                    "downstreamEdges": [],
                })

            return self._send_json(404, {"code": 404, "message": f"Not found: {parts.path}"})

    return _StrictOM212Handler


def _mint_admin_jwt() -> str:
    now = int(time.time())
    return rest_iam.issue_hs256_jwt(
        {
            "iss": OIDC_ISSUER,
            "aud": OIDC_AUDIENCE,
            "sub": "admin@open-metadata.org",
            "email": "admin@open-metadata.org",
            "preferred_username": "admin",
            "iat": now,
            "exp": now + 3600,
            "jti": str(uuid.uuid4()),
        },
        OIDC_SECRET,
    )


class TestOM2xRestIamParity(unittest.TestCase):
    def setUp(self):
        self.calls: list[tuple[str, dict[str, list[str]]]] = []
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _make_strict_om_212_handler(self.calls))
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()
        self.root = f"http://127.0.0.1:{self.httpd.server_port}"

    def tearDown(self):
        self.httpd.shutdown()
        self.thread.join(timeout=2)
        self.httpd.server_close()

    def _build_rest_catalog(self) -> rest_iam.OpenMetadataRestIamCatalog:
        adapter = om_adapter.OpenMetadataAdapter(base_url=self.root, jwt_token=BOT_TOKEN, timeout=5, max_retries=0)
        verifier = rest_iam.StdlibOIDCVerifier(
            shared_secret=OIDC_SECRET,
            issuer=OIDC_ISSUER,
            audience=OIDC_AUDIENCE,
        )
        cat = rest_iam.OpenMetadataRestIamCatalog(adapter, oidc_verifier=verifier, production_mode=True)
        cat.sync_all(include_lineage=True)
        return cat

    def test_01_governance_overview_works_with_rest_iam_catalog(self):
        cat = self._build_rest_catalog()
        svc = spm05_service.SPM05OperatorService(
            db_path=":memory:",
            production_mode=True,
            rest_iam_catalog=cat,
            allow_local_sqlite_in_prod=True,
            om_base_url=self.root,
        )
        self.addCleanup(svc.close)
        svc._refresh_fixture_from_rest_catalog()

        tok = _mint_admin_jwt()
        res = svc.get_governance_overview(tok)
        self.assertEqual(res["status_code"], 200, res)
        self.assertEqual(set(res["permission_matrix"].keys()), set(spm05_iam.ROLE_PERMISSIONS.keys()))
        for role, perms in spm05_iam.ROLE_PERMISSIONS.items():
            self.assertEqual(res["permission_matrix"][role], sorted(perms))
        emails = {u.get("email") for u in res["users"]}
        self.assertIn("admin@open-metadata.org", emails)

    def test_02_can_user_receive_assignment_delegates_to_validate_assignee(self):
        cat = self._build_rest_catalog()
        # Eligible active user in domain 'banking'
        self.assertEqual(cat.can_user_receive_assignment("de.bank", "user", "banking"), (True, "OK"))
        self.assertEqual(
            cat.can_user_receive_assignment("de.bank", "user", "banking"),
            cat.validate_assignee("de.bank", "user", "banking"),
        )
        # Unknown user
        ok_u, msg_u = cat.can_user_receive_assignment("ghost", "user", "banking")
        self.assertFalse(ok_u)
        self.assertEqual((ok_u, msg_u), cat.validate_assignee("ghost", "user", "banking"))
        # Inactive/deleted user
        ok_i, msg_i = cat.can_user_receive_assignment("inactive.user", "user", "banking")
        self.assertFalse(ok_i)
        self.assertEqual((ok_i, msg_i), cat.validate_assignee("inactive.user", "user", "banking"))
        # Out-of-scope domain
        ok_d, msg_d = cat.can_user_receive_assignment("de.bank", "user", "finance")
        self.assertFalse(ok_d)
        self.assertEqual((ok_d, msg_d), cat.validate_assignee("de.bank", "user", "finance"))
        # Team validation parity
        self.assertEqual(cat.can_user_receive_assignment("team_banking", "team", "banking"), (True, "OK"))
        ok_t, msg_t = cat.can_user_receive_assignment("team_banking", "team", "finance")
        self.assertFalse(ok_t)
        self.assertEqual((ok_t, msg_t), cat.validate_assignee("team_banking", "team", "finance"))

    def test_03_sp17_om_catalog_succeeds_against_strict_om_212(self):
        cat = self._build_rest_catalog()
        with patch.dict(os.environ, {"OM_BOT_TOKEN": BOT_TOKEN}):
            svc = spm05_service.SPM05OperatorService(
                db_path=":memory:",
                production_mode=False,
                rest_iam_catalog=cat,
                om_base_url=self.root,
            )
            self.addCleanup(svc.close)
            tok = _mint_admin_jwt()
            res = svc.sp17_sources.browse_om_catalog(tok)
        self.assertEqual(res["status_code"], 200, res)
        self.assertEqual(res["catalog_state"], "READY")
        self.assertEqual(res["catalog"]["catalog_mode"], "OM_REST_LIVE")
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["items"][0]["domain"], "banking")

    def test_04_sp11_version_and_preflight_support_om_212(self):
        v212 = pre.check_om_version_compatibility("2.1.2")
        self.assertTrue(v212["compatible"])
        self.assertEqual(v212["status"], "SUPPORTED")

        v200 = pre.check_om_version_compatibility("2.0.0")
        self.assertTrue(v200["compatible"])
        self.assertEqual(v200["status"], "SUPPORTED")

        v220 = pre.check_om_version_compatibility("2.2.0")
        self.assertTrue(v220["compatible"])
        self.assertEqual(v220["status"], "SUPPORTED_WITH_WARNINGS")

        v110 = pre.check_om_version_compatibility("1.1.0")
        self.assertFalse(v110["compatible"])
        self.assertEqual(v110["status"], "UNSUPPORTED")

        dry = pre.run_om_preflight(
            {
                "om_base_url": self.root,
                "api_version": "v1",
                "auth_provider": "oidc",
                "oidc_issuer": f"{self.root}/idp",
                "oidc_audience": OIDC_AUDIENCE,
                "oidc_jwks_uri": f"{self.root}/jwks.json",
                "bot_token_ref": "env:OM_BOT_TOKEN",
                "expected_om_version": "2.1.2",
            },
            dry_run=True,
            allow_external=False,
        )
        self.assertTrue(dry["ok"], dry)
        self.assertIn("fields=owners,domains,columns", dry["planned_endpoints"]["tables_sync"])
        self.assertIn("fields=owners,domains&", dry["planned_endpoints"]["incremental_sync_probe"])

        live = pre.run_om_preflight(
            {
                "om_base_url": self.root,
                "api_version": "v1",
                "auth_provider": "oidc",
                "oidc_issuer": f"{self.root}/idp",
                "oidc_audience": OIDC_AUDIENCE,
                "oidc_jwks_uri": f"{self.root}/jwks.json",
                "bot_token_ref": "env:OM_BOT_TOKEN",
                "_loopback_test_token": BOT_TOKEN,
                "credential_last_rotated_at": "2026-12-20T00:00:00+07:00",
                "sync_retry_max_attempts": 1,
            },
            dry_run=False,
            allow_external=False,
        )
        self.assertTrue(live["ok"], live)
        self.assertEqual(live["overall_status"], "PREFLIGHT_PASS")

    def test_05_sp19_pilot_preview_uses_owners_for_om_212(self):
        cfg = {
            "base_url": f"{self.root}/api/v1",
            "token_env": "OM_BOT_TOKEN",
            "auth_provider": "jwt_bot",
            "pilot_schema": "pg_dev.ewdev.public",
        }
        with patch.dict(os.environ, {"OM_BOT_TOKEN": BOT_TOKEN}):
            ver_res = pilot.inspect_catalog(cfg, "version", self.root, production=False)
            self.assertTrue(ver_res["ok"], ver_res)
            self.assertEqual(ver_res["om_version"], "2.1.2")

            prev_res = pilot.inspect_catalog(cfg, "preview", self.root, production=False)
            self.assertTrue(prev_res["ok"], prev_res)
            self.assertEqual(prev_res["om_version"], "2.1.2")
            self.assertEqual(prev_res["verification_status"], "PREVIEW_ONLY")
            self.assertEqual(prev_res["tables"], 1)


if __name__ == "__main__":
    unittest.main()
