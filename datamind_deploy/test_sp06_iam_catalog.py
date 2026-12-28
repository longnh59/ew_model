"""SP-06 (Vai trò 1 & 6): Kiểm thử hợp đồng REST OpenMetadata qua loopback, OIDC JWT stdlib,
phân trang paging.after, multi-owner, thu hồi quyền tức thời và chế độ production không fallback fixture.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time
import unittest
import urllib.parse

import om_rest_iam_catalog as rest_iam
import om_spm05_iam as spm05_iam
import openmetadata_adapter as om_mod


class _MockOpenMetadataState:
    """Trạng thái máy chủ OpenMetadata REST API v1 loopback dùng kiểm thử phân trang & thu hồi quyền."""

    def __init__(self):
        self.user_de_active = True
        self.user_de_roles = [{"name": "DataEngineer"}]
        self.calls = []


def _start_mock_om_server(state: _MockOpenMetadataState, *, bind=("127.0.0.1", 0), tls_context=None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _json(self, code, payload):
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            after = (qs.get("after") or [""])[0]
            state.calls.append(parsed.path)

            if parsed.path == "/api/v1/system/version":
                return self._json(200, {"version": "1.5.4", "revision": "sp06-loopback"})

            if parsed.path == "/api/v1/domains":
                return self._json(200, {
                    "data": [
                        {"id": "dom-bank", "name": "banking", "displayName": "Banking", "fullyQualifiedName": "banking"},
                        {"id": "dom-fin", "name": "finance", "displayName": "Finance", "fullyQualifiedName": "finance"},
                    ],
                    "paging": {},
                })

            if parsed.path == "/api/v1/roles":
                return self._json(200, {
                    "data": [
                        {"id": "r1", "name": "DataEngineer", "policies": [{"name": "DataEngineerPolicy"}]},
                        {"id": "r2", "name": "DataOwner", "policies": [{"name": "DataOwnerPolicy"}]},
                        {"id": "r3", "name": "UnknownCustomRole", "policies": []},
                    ],
                    "paging": {},
                })

            if parsed.path == "/api/v1/teams":
                return self._json(200, {
                    "data": [
                        {"id": "t1", "name": "team_banking", "displayName": "Banking Team", "domain": {"name": "banking"}, "users": [{"name": "de_bank_om"}]},
                        {"id": "t2", "name": "team_finance", "displayName": "Finance Team", "domain": {"name": "finance"}, "users": [{"name": "owner_fin_om"}]},
                    ],
                    "paging": {},
                })

            if parsed.path == "/api/v1/users":
                # Phân trang 2 trang qua paging.after để xác minh _paginate()
                if not after:
                    return self._json(200, {
                        "data": [
                            {
                                "id": "u-de-1", "name": "de_bank_om", "email": "de.bank@corp.local",
                                "displayName": "DE Banking OM", "deleted": not state.user_de_active,
                                "isActive": state.user_de_active,
                                "roles": state.user_de_roles,
                                "teams": [{"name": "team_banking"}],
                                "domains": [{"name": "banking"}],
                            },
                            {
                                "id": "u-own-1", "name": "owner_fin_om", "email": "owner.fin@corp.local",
                                "displayName": "Owner Finance OM", "deleted": False, "isActive": True,
                                "roles": [{"name": "DataOwner"}],
                                "teams": [{"name": "team_finance"}],
                                "domains": [{"name": "finance"}],
                            },
                        ],
                        "paging": {"after": "page2"},
                    })
                return self._json(200, {
                    "data": [
                        {
                            "id": "u-unmapped", "name": "unmapped_role_om", "email": "unmapped@corp.local",
                            "displayName": "Unmapped Role", "deleted": False, "isActive": True,
                            "roles": [{"name": "UnknownCustomRole"}],
                            "teams": [{"name": "team_banking"}],
                            "domains": [{"name": "banking"}],
                        },
                        {
                            "id": "u-inactive", "name": "former_owner_om", "email": "former@corp.local",
                            "displayName": "Former Owner", "deleted": True, "isActive": False,
                            "roles": [{"name": "DataOwner"}],
                            "teams": [{"name": "team_banking"}],
                            "domains": [{"name": "banking"}],
                        },
                    ],
                    "paging": {},
                })

            if parsed.path == "/api/v1/tables":
                if not after:
                    return self._json(200, {
                        "data": [
                            {
                                "id": "tbl-1", "name": "raw_banking_t01",
                                "fullyQualifiedName": "dwh.banking.raw_banking_t01",
                                "domain": {"name": "banking"},
                                "tags": [{"tagFQN": "Tier.Tier1"}],
                                "owners": [
                                    {"id": "u-de-1", "type": "user", "name": "de_bank_om"},
                                    {"id": "t1", "type": "team", "name": "team_banking"},
                                ],
                                "columns": [{"name": "tx_id", "dataType": "BIGINT"}],
                            },
                        ],
                        "paging": {"after": "tbl_p2"},
                    })
                return self._json(200, {
                    "data": [
                        {
                            "id": "tbl-2", "name": "rpt_finance_m1",
                            "fullyQualifiedName": "mart.finance.rpt_finance_m1",
                            "domain": {"name": "finance"},
                            "tags": [{"tagFQN": "Tier.Tier1"}],
                            "owners": [{"id": "u-inactive", "type": "user", "name": "former_owner_om"}],
                            "columns": [{"name": "revenue", "dataType": "DECIMAL"}],
                        },
                        {
                            "id": "tbl-3", "name": "orphan_no_domain",
                            "fullyQualifiedName": "dwh.misc.orphan_no_domain",
                            "owners": [],
                            "columns": [{"name": "id", "dataType": "INT"}],
                        },
                    ],
                    "paging": {},
                })

            if parsed.path.startswith("/api/v1/lineage/table/name/"):
                fqn = urllib.parse.unquote(parsed.path.split("/api/v1/lineage/table/name/", 1)[1])
                if fqn == "dwh.banking.raw_banking_t01":
                    return self._json(200, {
                        "entity": {"id": "tbl-1", "fullyQualifiedName": fqn, "entityType": "table"},
                        "nodes": [
                            {"id": "tbl-0", "fullyQualifiedName": "src.core.ledger", "entityType": "table"},
                            {"id": "tbl-2", "fullyQualifiedName": "mart.finance.rpt_finance_m1", "entityType": "table"},
                        ],
                        "upstreamEdges": [{"fromEntity": "tbl-0", "toEntity": "tbl-1"}],
                        "downstreamEdges": [{"fromEntity": "tbl-1", "toEntity": "tbl-2"}],
                    })
                return self._json(200, {"entity": {"id": "x", "fullyQualifiedName": fqn}, "nodes": [], "upstreamEdges": [], "downstreamEdges": []})

            return self._json(404, {"error": f"not found: {parsed.path}"})

    httpd = ThreadingHTTPServer(bind, Handler)
    if tls_context is not None:
        httpd.socket = tls_context.wrap_socket(httpd.socket, server_side=True)
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    return httpd, th


class TestSP06IamAndOpenMetadataRestCatalog(unittest.TestCase):
    def setUp(self):
        self.state = _MockOpenMetadataState()
        self.httpd, self.thread = _start_mock_om_server(self.state)
        self.port = self.httpd.server_address[1]
        self.secret = "sp06-test-hs256-secret-only-local"
        self.verifier = rest_iam.StdlibOIDCVerifier(
            shared_secret=self.secret,
            issuer="https://sso.corp.local",
            audience="ew-workspace",
        )
        self.adapter = om_mod.OpenMetadataAdapter(
            base_url=f"http://127.0.0.1:{self.port}",
            jwt_token="loopback-om-token",
            timeout=5,
        )
        self.catalog = rest_iam.OpenMetadataRestIamCatalog(
            adapter=self.adapter,
            oidc_verifier=self.verifier,
            production_mode=True,
        )

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def _tok(self, sub, *, jti="jti-1", exp_offset=300, iss="https://sso.corp.local", aud="ew-workspace", secret=None):
        now = int(time.time())
        return rest_iam.issue_hs256_jwt(
            {"sub": sub, "jti": jti, "iss": iss, "aud": aud, "iat": now, "exp": now + exp_offset},
            secret or self.secret,
        )

    def test_01_paginated_sync_multi_owner_lineage_and_no_demo_switch(self):
        summary = self.catalog.sync_all(page_size=2, include_lineage=True)
        self.assertEqual(summary["om_version"], "1.5.4")
        self.assertEqual(summary["users"], 4)  # Đọc đủ 2 trang users
        self.assertEqual(summary["tables"], 3)  # Đọc đủ 2 trang tables
        self.assertEqual(summary["teams"], 2)
        self.assertEqual(summary["domains"], 2)

        # Multi-owner (user + team active)
        t1 = self.catalog.tables_by_fqn["dwh.banking.raw_banking_t01"]
        self.assertEqual(t1["owner_status"], "MULTI_OWNER_ACTIVE")
        self.assertEqual(len(t1["owners"]), 2)
        # Inactive owner only & ownerless
        self.assertEqual(self.catalog.tables_by_fqn["mart.finance.rpt_finance_m1"]["owner_status"], "INACTIVE_OWNER_ONLY")
        self.assertEqual(self.catalog.tables_by_fqn["dwh.misc.orphan_no_domain"]["owner_status"], "MISSING_OWNER")
        # Lineage 2 chiều
        lin = self.catalog.lineage_by_fqn["dwh.banking.raw_banking_t01"]
        self.assertEqual(lin["upstream"], ["src.core.ledger"])
        self.assertEqual(lin["downstream"], ["mart.finance.rpt_finance_m1"])
        # Tắt chuyển danh tính demo ngoài chế độ demo
        demo = self.catalog.list_demo_identities()
        self.assertFalse(demo["allow_demo_switch"])
        self.assertEqual(demo["identities"], [])

    def test_02_oidc_jwt_verification_and_security_rejections(self):
        self.catalog.sync_all(page_size=2)
        # Token hợp lệ trong phạm vi banking -> 200
        tok_ok = self._tok("de.bank@corp.local", jti="jti-ok")
        dec = self.catalog.authorize(tok_ok, "claim_incident", asset_fqn="dwh.banking.raw_banking_t01")
        self.assertTrue(dec["allowed"])
        self.assertEqual(dec["status_code"], 200)

        # Hết hạn (exp) -> 401
        tok_exp = self._tok("de.bank@corp.local", jti="jti-exp", exp_offset=-120)
        self.assertEqual(self.catalog.authorize(tok_exp, "view_workspace")["status_code"], 401)
        # Sai chữ ký -> 401
        tok_bad_sig = self._tok("de.bank@corp.local", secret="wrong-secret")
        self.assertEqual(self.catalog.authorize(tok_bad_sig, "view_workspace")["status_code"], 401)
        # Sai issuer -> 401
        tok_bad_iss = self._tok("de.bank@corp.local", iss="https://evil.example")
        self.assertEqual(self.catalog.authorize(tok_bad_iss, "view_workspace")["status_code"], 401)
        # alg=none -> 401
        h_none = rest_iam._b64url_encode(b'{"alg":"none","typ":"JWT"}')
        p_none = rest_iam._b64url_encode(json.dumps({"sub": "de_bank_om", "exp": int(time.time()) + 300}).encode("utf-8"))
        self.assertEqual(self.catalog.authorize(f"{h_none}.{p_none}.sig", "view_workspace")["status_code"], 401)

    def test_03_fail_closed_missing_mapping_out_of_domain_and_immediate_revocation(self):
        self.catalog.sync_all(page_size=2)
        # User OIDC không có trong OM -> 403 (không fallback fixture)
        tok_unknown = self._tok("stranger@corp.local", jti="jti-stranger")
        self.assertEqual(self.catalog.authorize(tok_unknown, "view_workspace")["status_code"], 403)
        # User có role không ánh xạ (UnknownCustomRole -> NoAccess) -> 403
        tok_unmapped = self._tok("unmapped@corp.local", jti="jti-unmap")
        self.assertEqual(self.catalog.authorize(tok_unmapped, "view_workspace")["status_code"], 403)
        # Data Engineer banking truy cập bảng finance -> 403; truy cập bảng thiếu domain -> 403; approve_plan -> 403
        tok_de = self._tok("de.bank@corp.local", jti="jti-de-1")
        self.assertEqual(self.catalog.authorize(tok_de, "view_incidents", asset_fqn="mart.finance.rpt_finance_m1")["status_code"], 403)
        self.assertEqual(self.catalog.authorize(tok_de, "view_incidents", asset_fqn="dwh.misc.orphan_no_domain")["status_code"], 403)
        self.assertEqual(self.catalog.authorize(tok_de, "approve_plan", domain="banking")["status_code"], 403)

        # Thu hồi token theo jti có hiệu lực tức thời
        self.catalog.revoke_token("jti-de-1")
        self.assertEqual(self.catalog.authorize(tok_de, "view_workspace")["status_code"], 401)

        # Token mới của cùng user nhưng OM đổi trạng thái user sang inactive -> đồng bộ lại bị chặn 403 ngay
        tok_de2 = self._tok("de.bank@corp.local", jti="jti-de-2")
        self.assertTrue(self.catalog.authorize(tok_de2, "view_workspace")["allowed"])
        self.state.user_de_active = False
        self.catalog.sync_all(page_size=2, include_lineage=False)
        self.assertEqual(self.catalog.authorize(tok_de2, "view_workspace")["status_code"], 403)

    def test_04_production_mode_spm05_iam_never_falls_back_to_demo_fixtures(self):
        prod_iam = spm05_iam.SPM05IamDirectory(production_mode=True)
        self.assertEqual(prod_iam.users_by_id, {})
        self.assertEqual(prod_iam.teams_by_id, {})
        self.assertEqual(prod_iam.authorize("sess-de-bank", "view_workspace")["status_code"], 401)


if __name__ == "__main__":
    unittest.main()
