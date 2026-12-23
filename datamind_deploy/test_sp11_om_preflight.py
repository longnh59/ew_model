"""SP-11 Agent 4: Kiểm thử trình kiểm tra trước tích hợp OpenMetadata (sp11_om_preflight.py)."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sys
import threading
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import sp11_om_preflight as pre


class TestSP11OpenMetadataPreflight(unittest.TestCase):
    """Kiểm thử tương thích phiên bản, chặn bí mật/mạng ngoài, dry-run & loopback HTTP mock có retry 503."""

    def test_01_version_compatibility_matrix(self):
        self.assertEqual(pre.check_om_version_compatibility("1.5.4")["status"], "SUPPORTED")
        self.assertEqual(pre.check_om_version_compatibility("1.3.2")["status"], "SUPPORTED_WITH_WARNINGS")
        self.assertEqual(pre.check_om_version_compatibility("1.1.0")["status"], "UNSUPPORTED")
        self.assertFalse(pre.check_om_version_compatibility("bad-ver")["compatible"])

    def test_02_config_validation_blocks_raw_secrets_and_external_by_default(self):
        bad = pre.validate_om_integration_config({
            "om_base_url": "https://om.datamind.internal:8585",
            "api_version": "v1",
            "auth_provider": "oidc",
            "oidc_issuer": "https://idp.internal/realms/dm",
            "oidc_audience": "ew-dq",
            "bot_token_ref": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJib3QifQ.sig123456",
            "dry_run": False,
        }, allow_external=False)
        self.assertFalse(bad["valid"])
        err_txt = " ".join(bad["errors"])
        self.assertIn("bot_token_ref", err_txt)
        self.assertIn("allow_external", err_txt)

    def test_03_dry_run_makes_zero_network_calls_and_checks_rotation(self):
        res = pre.run_om_preflight({
            "om_base_url": "https://om.datamind.internal:8585",
            "api_version": "v1",
            "auth_provider": "oidc",
            "oidc_issuer": "https://idp.internal/realms/dm",
            "oidc_audience": "ew-dq",
            "oidc_jwks_uri": "https://idp.internal/realms/dm/protocol/openid-connect/certs",
            "bot_token_ref": "env:OM_BOT_TOKEN",
            "expected_om_version": "1.5.2",
            "credential_rotation_max_days": 60,
            "credential_last_rotated_at": "2026-01-01T00:00:00+07:00",
        }, dry_run=True, allow_external=False)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["mode"], "DRY_RUN")
        self.assertEqual(res["network_calls_made"], 0)
        self.assertEqual(res["credential_rotation"]["status"], "ROTATION_OVERDUE")
        self.assertIn("incremental_sync_probe", res["planned_endpoints"])

    def test_04_loopback_http_mock_preflight_with_retry_503_oidc_lineage_and_incremental(self):
        state = {"version_calls": 0}

        class _OMMockHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_GET(self):
                if self.path == "/api/v1/system/version":
                    state["version_calls"] += 1
                    if state["version_calls"] == 1:
                        self.send_response(503)
                        self.end_headers()
                        return
                    payload = {"version": "1.5.6", "revision": "sp11-mock"}
                elif self.path == "/jwks.json":
                    payload = {"keys": [{"kty": "RSA", "kid": "k1"}]}
                elif self.path.startswith("/api/v1/users"):
                    payload = {"data": [{"name": "usr_de_bank", "email": "de@example.local"}]}
                elif self.path.startswith("/api/v1/teams"):
                    payload = {"data": [{"name": "team_banking"}]}
                elif self.path.startswith("/api/v1/roles"):
                    payload = {"data": [{"name": "DataEngineer"}, {"name": "DataOwner"}]}
                elif self.path.startswith("/api/v1/domains"):
                    payload = {"data": [{"name": "banking"}]}
                elif self.path.startswith("/api/v1/tables"):
                    payload = {"data": [{"fullyQualifiedName": "dwh.banking.raw_banking_t02", "owners": [{"name": "usr_de_bank"}]}]}
                elif self.path.startswith("/api/v1/lineage/"):
                    payload = {"downstreamEdges": [{"fromEntity": "t1", "toEntity": "t2"}], "upstreamEdges": []}
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        srv = HTTPServer(("127.0.0.1", 0), _OMMockHandler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            res = pre.run_om_preflight({
                "om_base_url": f"http://127.0.0.1:{port}",
                "api_version": "v1",
                "auth_provider": "oidc",
                "oidc_issuer": f"http://127.0.0.1:{port}/idp",
                "oidc_audience": "ew-dq",
                "oidc_jwks_uri": f"http://127.0.0.1:{port}/jwks.json",
                "bot_token_ref": "env:OM_BOT_TOKEN",
                "_loopback_test_token": "loopback-only-test-token",
                "credential_last_rotated_at": "2026-12-20T00:00:00+07:00",
                "sync_retry_max_attempts": 3,
            }, dry_run=False, allow_external=False)
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["overall_status"], "PREFLIGHT_PASS")
            self.assertEqual(res["checks"]["connection_health"]["attempts"], 2)  # Retry 503 -> 200!
            self.assertTrue(res["checks"]["oidc_jwks"]["ok"])
            self.assertEqual(res["sync_counts"]["tables"], 1)
            self.assertEqual(res["checks"]["lineage_sync"]["edges_count"], 1)
            self.assertTrue(res["checks"]["incremental_sync"]["ok"])
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
