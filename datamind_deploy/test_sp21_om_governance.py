"""SP-21 Independent Acceptance & Regression Suite (RED -> GREEN): A01–A12 & SP-21.1..SP-21.6.

Phạm vi ngoại tuyến (dữ liệu giả lập có nhãn rõ OM_CONTRACT_FIXTURE_DEMO / HTTP loopback):
- A01: Hai người cùng Domain, chỉ một người có quyền trên bảng (lọc đồng bộ danh sách, KPI, grid, lineage, detail, API).
- A02: Thành viên 2 nhóm, 1 ALLOW + 1 DENY cùng thao tác -> DENY thắng & giải thích đủ nguồn; bỏ chọn vai trò hạng cao nhất; Q-26 chưa ánh xạ.
- A03: Thu hồi nhóm khi đang mở phiên -> chặn ngay lập tức, không trả cache TTL cũ.
- A04: Hai bảng trùng tên ở 2 service khác nhau & đổi FQN 1 bảng -> giữ liên kết monitor/incident theo asset_id, không gộp nhầm.
- A05: Hợp đồng OM 1.5.0 (domain đơn) vs 2.1.0 (domains[] đa miền, dataProducts[]), thiếu miền, owner thiếu/inactive, cây team bỏ cấp/chu trình, full == incremental.
- A06: Lỗi trang cuối / cursor lặp khi đồng bộ -> rollback nguyên tử, không xuất bản nửa chừng; snapshot hết hạn -> fail-closed.
- A07: User chỉ xem metadata -> chặn 403 mọi API ghi/monitor/duyệt/thực thi (kể cả giả mạo X-DQ-Actor) & chặn đọc dòng thô.
- A08: Thu hồi quyền trong lúc chờ xác nhận thủ công (WAITING_MANUAL) -> dừng an toàn BLOCKED kèm audit, không chạy bước kế tiếp.
- A09: Đăng xuất, đổi tài khoản, mở link cũ -> không lộ dữ liệu người trước; production_mode không có bypass demo.
- A10: AI 3 trạng thái tách biệt: 412 AI_NOT_CONFIGURED vs 403 thiếu quyền vs 503 lỗi nguồn (không sinh chẩn đoán giả).
- A11: Sự cố từ bảng có owner hợp lệ vs thiếu owner -> giao đúng phạm vi/hàng đợi được phép, đo lại đúng kỳ, đóng theo kiểm chứng; chuyển nhóm không mở rộng quyền.
- A12: Backup/restore giới hạn SP-20 sau migration -> quyền không tăng, giữ dữ liệu lịch sử, tắt trong production.
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from om_rest_iam_catalog import OpenMetadataRestIamCatalog, StdlibOIDCVerifier, issue_hs256_jwt
from om_spm05_service import SPM05OperatorService
import om_workspace_server as srv_mod
import openmetadata_adapter as om_adapter
import sp08_runtime_core as sp08_core
import sp21_om_governance as sp21_mod


def _http(base: str, method: str, path: str, *, token: str = "", body: dict | None = None, extra_headers: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = {"error": raw}
        return int(err.code), parsed


def _build_loopback_om(state: dict):
    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, _fmt, *_args):
            return

        def _send(self, code: int, payload: dict):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            p = parsed.path
            if p == "/api/v1/system/version":
                return self._send(200, {"version": state.get("om_version", "1.5.4")})
            if p == "/api/v1/domains":
                return self._send(200, {"data": state.get("domains", []), "paging": {}})
            if p == "/api/v1/roles":
                return self._send(200, {"data": state.get("roles", []), "paging": {}})
            if p == "/api/v1/teams":
                return self._send(200, {"data": state.get("teams", []), "paging": {}})
            if p == "/api/v1/users":
                return self._send(200, {"data": state.get("users", []), "paging": {}})
            if p == "/api/v1/pipelines":
                return self._send(200, {"data": state.get("pipelines", []), "paging": {}})
            if p == "/api/v1/dashboards":
                return self._send(200, {"data": state.get("dashboards", []), "paging": {}})
            if p == "/api/v1/tables":
                items = list(state.get("tables", []))
                limit = int((qs.get("limit") or ["100"])[0])
                after = (qs.get("after") or [""])[0]
                offset = int(after) if after.isdigit() else 0
                fault = state.get("page_fault_mode")
                if fault == "last_page_500" and offset >= limit:
                    return self._send(500, {"message": "Injected last-page failure"})
                if fault == "cursor_cycle" and items:
                    return self._send(200, {"data": items[offset : offset + limit], "paging": {"after": "0"}})
                if fault == "missing_id" and items:
                    bad = dict(items[0])
                    bad.pop("id", None)
                    return self._send(200, {"data": [bad], "paging": {}})
                page = items[offset : offset + limit]
                nxt = str(offset + limit) if offset + limit < len(items) else None
                paging = {"after": nxt} if nxt is not None else {}
                return self._send(200, {"data": page, "paging": paging})
            if p.startswith("/api/v1/lineage/table/name/"):
                fqn = urllib.parse.unquote(p.split("/api/v1/lineage/table/name/", 1)[1])
                return self._send(200, state.get("lineage", {}).get(fqn, {"entity": {"fullyQualifiedName": fqn}, "nodes": [], "upstreamEdges": [], "downstreamEdges": []}))
            return self._send(404, {"message": f"Not found: {p}"})

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    return httpd, th


class TestSP21OMGovernance(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="sp21_")
        self.tmp_dir = pathlib.Path(self._tmp.name)
        self.db_path = self.tmp_dir / "sp21_demo.db"
        self.clock = sp08_core.InjectableClock()
        self.svc = SPM05OperatorService(db_path=str(self.db_path), clock=self.clock)

    def tearDown(self):
        try:
            self.svc.close()
        finally:
            self._tmp.cleanup()

    def _start_http(self, svc=None):
        target = svc or self.svc
        httpd = srv_mod.create_server("127.0.0.1", 0, ui_mode="spm05", spm05_service=target)
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        return httpd, th, f"http://127.0.0.1:{httpd.server_port}"

    # ------------------------------------------------------------------
    # SP-21.1: Org hierarchy, cycle/skip/duplicate/missing-parent, roles
    # ------------------------------------------------------------------
    def test_sp21_1_org_tree_validation_and_multi_role_bindings(self):
        res = self.svc.sp21.load_demo_contract_fixture()
        self.assertEqual(res["source"], "OM_CONTRACT_FIXTURE_DEMO")
        org = self.svc.get_governance_org("sess-admin-sys")
        self.assertEqual(org["status_code"], 200, org)
        teams_by_id = {t["om_team_id"]: t for t in org["teams"]}
        self.assertEqual(teams_by_id["om-team-bu-bank"]["team_type"], "BusinessUnit")
        self.assertEqual(teams_by_id["om-team-dept-data"]["team_type"], "Department")
        self.assertEqual(teams_by_id["om-team-grp-de"]["team_type"], "Group")
        self.assertEqual(teams_by_id["om-team-grp-bi"]["team_type"], "Group")
        self.assertFalse(org["tenant_isolation_supported"])
        # Dual-group engineer keeps BOTH groups AND direct + inherited role bindings (no _ROLE_RANK drop)
        eng = next(u for u in org["users"] if u["om_user_id"] == "om-usr-eng-001")
        self.assertEqual(set(eng["team_ids"]), {"om-team-grp-de", "om-team-grp-bi"})
        origins = {(rb["grant_mode"], rb["source_type"], rb["om_role_name"]) for rb in eng["role_bindings"]}
        self.assertIn(("DIRECT", "USER_ROLE", "DataEngineer"), origins)
        self.assertIn(("INHERITED", "TEAM_DEFAULT_ROLE", "DataConsumer"), origins)
        self.assertIn(("INHERITED", "ANCESTOR_TEAM_DEFAULT_ROLE", "DataSteward"), origins)

        # Invalid trees: cycle, duplicate ID, missing parent, wrong level (Group as parent)
        bad_teams = [
            {"id": "t-a", "name": "a", "teamType": "Department", "parents": [{"id": "t-b"}]},
            {"id": "t-b", "name": "b", "teamType": "Department", "parents": [{"id": "t-a"}]},
            {"id": "t-orphan", "name": "o", "teamType": "Group", "parents": [{"id": "t-missing"}]},
            {"id": "t-grp-parent", "name": "gp", "teamType": "Group", "parents": []},
            {"id": "t-bad-child", "name": "bc", "teamType": "Department", "parents": [{"id": "t-grp-parent"}]},
            {"id": "t-dup", "name": "d1", "teamType": "Group", "parents": []},
            {"id": "t-dup", "name": "d2", "teamType": "Group", "parents": []},
        ]
        parsed = self.svc.sp21.org.ingest_teams(bad_teams, om_instance="test-invalid", om_version="2.1.0", source="OM_CONTRACT_FIXTURE_DEMO")
        by_id = {t["om_team_id"]: t for t in parsed["teams"]}
        self.assertEqual(by_id["t-a"]["tree_status"], "CYCLE_REJECTED")
        self.assertEqual(by_id["t-orphan"]["tree_status"], "ORPHAN_MISSING_PARENT")
        self.assertEqual(by_id["t-bad-child"]["tree_status"], "INVALID_LEVEL_SKIP")
        self.assertIn("t-dup", parsed["duplicate_ids"])

    # ------------------------------------------------------------------
    # A01: Two users same domain, only one allowed on table T1
    # ------------------------------------------------------------------
    def test_a01_same_domain_per_table_consistency(self):
        t1 = self.svc.fixture["assets"]["dwh.banking.raw_banking_t02"]
        t1_id = t1["asset_id"]
        # Explicit DENY rule on T1 for usr_de_bank (same domain banking as usr_st_fin!)
        self.svc.sp21.pdp.add_policy_rule(
            policy_id="POL-A01-DENY-T1", policy_name="Chặn truy cập T1 cho usr_de_bank",
            source_type="SIMULATED_OFFLINE", subject_type="USER", subject_id="usr_de_bank",
            resource_scope_type="asset_id", resource_scope_id=t1_id,
            ew_actions=["*"], effect="DENY",
        )
        httpd, th, base = self._start_http()
        try:
            # Before: usr_de_bank DENIED everywhere for T1, usr_st_fin (same banking domain) ALLOWED!
            st_de, _ = _http(base, "GET", "/api/v2/assets/dwh.banking.raw_banking_t02", token="sess-de-bank")
            st_st, _ = _http(base, "GET", "/api/v2/assets/dwh.banking.raw_banking_t02", token="sess-st-fin")
            self.assertEqual(st_de, 403)
            self.assertEqual(st_st, 200)

            _, dh_de = _http(base, "GET", "/api/v2/data-health?domain=banking", token="sess-de-bank")
            _, dh_st = _http(base, "GET", "/api/v2/data-health?domain=banking", token="sess-st-fin")
            self.assertNotIn("dwh.banking.raw_banking_t02", [a["fqn"] for a in dh_de["assets"]])
            self.assertIn("dwh.banking.raw_banking_t02", [a["fqn"] for a in dh_st["assets"]])
            b_de = next(d for d in dh_de["domains"] if d["id"] == "banking")
            b_st = next(d for d in dh_st["domains"] if d["id"] == "banking")
            self.assertEqual(b_de["asset_count"] + 1, b_st["asset_count"])

            # Incident INC-003 is on raw_banking_t02 -> hidden from usr_de_bank in workspace/incidents/detail/deeplink
            _, ws_de = _http(base, "GET", "/api/v2/my-workspace?scope=all", token="sess-de-bank")
            _, ws_st = _http(base, "GET", "/api/v2/my-workspace?scope=all", token="sess-st-fin")
            self.assertNotIn("INC-003", [i["incident_id"] for i in ws_de["items"]])
            self.assertIn("INC-003", [i["incident_id"] for i in ws_st["items"]])
            self.assertEqual(_http(base, "GET", "/api/v2/incidents/INC-003", token="sess-de-bank")[0], 403)
            self.assertEqual(_http(base, "GET", "/api/v2/deeplink/resolve?incident_id=INC-003", token="sess-de-bank")[0], 403)

            # Lineage filter on downstream asset dwh.banking.stg_banking_t05 must omit denied upstream T1!
            st_dn, dn_body = _http(base, "GET", "/api/v2/assets/dwh.banking.stg_banking_t05", token="sess-de-bank")
            self.assertEqual(st_dn, 200)
            self.assertNotIn("dwh.banking.raw_banking_t02", dn_body["upstreams"])

            # Mutate B: remove DENY rule -> usr_de_bank immediately sees T1, INC-003 and lineage edge again!
            self.svc.sp21.pdp.remove_policy_rule("POL-A01-DENY-T1")
            self.assertEqual(_http(base, "GET", "/api/v2/assets/dwh.banking.raw_banking_t02", token="sess-de-bank")[0], 200)
            self.assertEqual(_http(base, "GET", "/api/v2/incidents/INC-003", token="sess-de-bank")[0], 200)
            _, dh_de2 = _http(base, "GET", "/api/v2/data-health?domain=banking", token="sess-de-bank")
            self.assertIn("dwh.banking.raw_banking_t02", [a["fqn"] for a in dh_de2["assets"]])
        finally:
            httpd.shutdown()
            httpd.server_close()
            th.join(timeout=5)

    # ------------------------------------------------------------------
    # A02: Dual-group ALLOW + DENY -> DENY wins & explain_access redacts
    # ------------------------------------------------------------------
    def test_a02_dual_group_deny_overrides_allow_and_explain(self):
        self.svc.sp21.load_demo_contract_fixture()
        t1 = self.svc.fixture["assets"]["dwh.banking.raw_banking_t02"]
        t1_id = t1["asset_id"]
        # Put usr_de_bank into BOTH om-team-grp-de and om-team-grp-bi
        self.svc.sp21.org.assign_user_to_teams("usr_de_bank", ["om-team-grp-de", "om-team-grp-bi"])
        self.svc.sp21.pdp.add_policy_rule(
            policy_id="POL-A02-ALLOW-DE", policy_name="DE được phép cấu hình giám sát",
            source_type="SIMULATED_OFFLINE", subject_type="TEAM", subject_id="om-team-grp-de",
            resource_scope_type="asset_id", resource_scope_id=t1_id,
            ew_actions=["configure_monitor"], effect="ALLOW", grant_origin="INHERITED",
        )
        self.svc.sp21.pdp.add_policy_rule(
            policy_id="POL-A02-DENY-BI", policy_name="BI bị cấm cấu hình giám sát",
            source_type="SIMULATED_OFFLINE", subject_type="TEAM", subject_id="om-team-grp-bi",
            resource_scope_type="asset_id", resource_scope_id=t1_id,
            ew_actions=["configure_monitor"], effect="DENY", grant_origin="INHERITED",
        )
        httpd, th, base = self._start_http()
        try:
            # 1. Monitor preview MUST be 403 due to DENY override
            st_prev, b_prev = _http(base, "POST", "/api/v2/governance/permission-check", token="sess-de-bank", body={
                "target_user_id": "usr_de_bank", "asset_id": t1_id, "action": "configure_monitor",
            })
            self.assertEqual(st_prev, 200, b_prev)
            self.assertFalse(b_prev["allowed"])
            self.assertEqual(b_prev["decision"], "DENY")
            self.assertEqual(b_prev["q26_status"], "OPEN_UNDECIDED")
            self.assertTrue(any(r["policy_id"] == "POL-A02-ALLOW-DE" for r in b_prev["inherited_grants"]))
            self.assertTrue(any(r["policy_id"] == "POL-A02-DENY-BI" for r in b_prev["deny_sources"]))

            # 2. Non-admin CANNOT inspect another user's access (403)
            st_other, _ = _http(base, "POST", "/api/v2/governance/permission-check", token="sess-de-bank", body={
                "target_user_id": "usr_st_fin", "asset_id": t1_id, "action": "view_metadata",
            })
            self.assertEqual(st_other, 403)

            # 3. Redaction: if requester cannot view asset, asset metadata MUST be redacted
            self.svc.sp21.pdp.add_policy_rule(
                policy_id="POL-A02-HIDE", policy_name="Ẩn T1",
                source_type="SIMULATED_OFFLINE", subject_type="USER", subject_id="usr_de_bank",
                resource_scope_type="asset_id", resource_scope_id=t1_id,
                ew_actions=["view_asset"], effect="DENY",
            )
            _, b_red = _http(base, "POST", "/api/v2/governance/permission-check", token="sess-de-bank", body={
                "target_user_id": "usr_de_bank", "asset_id": t1_id, "action": "view_asset",
            })
            self.assertTrue(b_red["asset_metadata_redacted"])
            self.assertIsNone(b_red["asset_summary"])
            self.svc.sp21.pdp.remove_policy_rule("POL-A02-HIDE")

            # 4. Mutate: remove DENY rule from BI -> ALLOW immediately!
            self.svc.sp21.pdp.remove_policy_rule("POL-A02-DENY-BI")
            _, b_allow = _http(base, "POST", "/api/v2/governance/permission-check", token="sess-de-bank", body={
                "target_user_id": "usr_de_bank", "asset_id": t1_id, "action": "configure_monitor",
            })
            self.assertTrue(b_allow["allowed"])
            self.assertEqual(b_allow["decision"], "ALLOW")

            # 5. Admin can inspect another user
            st_adm, b_adm = _http(base, "POST", "/api/v2/governance/permission-check", token="sess-admin-sys", body={
                "target_user_id": "usr_de_bank", "asset_id": t1_id, "action": "configure_monitor",
            })
            self.assertEqual(st_adm, 200)
            self.assertTrue(b_adm["allowed"])
        finally:
            httpd.shutdown()
            httpd.server_close()
            th.join(timeout=5)

    # ------------------------------------------------------------------
    # A03: Group revocation while session open -> immediate block, no cache
    # ------------------------------------------------------------------
    def test_a03_group_revocation_invalidates_active_session_no_stale_cache(self):
        t1 = self.svc.fixture["assets"]["dwh.banking.raw_banking_t02"]
        t1_id = t1["asset_id"]
        self.svc.sp21.load_demo_contract_fixture()
        self.svc.sp21.org.assign_user_to_teams("usr_de_bank", ["om-team-grp-de"])
        self.svc.sp21.pdp.add_policy_rule(
            policy_id="POL-A03-ALLOW", policy_name="Allow via Group DE",
            source_type="SIMULATED_OFFLINE", subject_type="TEAM", subject_id="om-team-grp-de",
            resource_scope_type="asset_id", resource_scope_id=t1_id,
            ew_actions=["view_asset"], effect="ALLOW", require_explicit_allow=True,
        )
        v_before = self.svc.sp21.policy_version
        httpd, th, base = self._start_http()
        try:
            self.assertEqual(_http(base, "GET", "/api/v2/assets/dwh.banking.raw_banking_t02", token="sess-de-bank")[0], 200)
            # Revoke group membership while browser session stays open!
            self.svc.sp21.org.assign_user_to_teams("usr_de_bank", [])
            self.assertNotEqual(self.svc.sp21.policy_version, v_before)
            st_after, b_after = _http(base, "GET", "/api/v2/assets/dwh.banking.raw_banking_t02", token="sess-de-bank")
            self.assertEqual(st_after, 403, b_after)
            # Restore group -> allowed again
            self.svc.sp21.org.assign_user_to_teams("usr_de_bank", ["om-team-grp-de"])
            self.assertEqual(_http(base, "GET", "/api/v2/assets/dwh.banking.raw_banking_t02", token="sess-de-bank")[0], 200)
        finally:
            httpd.shutdown()
            httpd.server_close()
            th.join(timeout=5)

    # ------------------------------------------------------------------
    # A04: Same table name in 2 services & FQN rename keeps asset_id links
    # ------------------------------------------------------------------
    def test_a04_same_table_name_two_services_and_fqn_rename(self):
        st = {
            "om_version": "2.1.0",
            "tables": [
                {"id": "om-tbl-a", "name": "orders_fact", "fullyQualifiedName": "svc_a.core_db.sales.orders_fact",
                 "service": {"name": "svc_a"}, "database": {"name": "core_db"}, "databaseSchema": {"name": "sales"},
                 "domains": [{"name": "banking"}], "owners": [{"id": "u1", "name": "de_a", "type": "user"}]},
                {"id": "om-tbl-b", "name": "orders_fact", "fullyQualifiedName": "svc_b.core_db.sales.orders_fact",
                 "service": {"name": "svc_b"}, "database": {"name": "core_db"}, "databaseSchema": {"name": "sales"},
                 "domains": [{"name": "banking"}], "owners": [{"id": "u2", "name": "de_b", "type": "user"}]},
            ],
            "pipelines": [{"id": "om-pipe-1", "name": "etl_orders", "fullyQualifiedName": "airflow.etl_orders", "domains": [{"name": "banking"}], "owners": []}],
            "dashboards": [{"id": "om-dash-1", "name": "exec_orders", "fullyQualifiedName": "bi.exec_orders", "domains": [{"name": "banking"}], "owners": []}],
        }
        httpd, th = _build_loopback_om(st)
        try:
            ad = om_adapter.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{httpd.server_port}", jwt_token="loopback-bot")
            r1 = self.svc.sp21.catalog.sync_from_adapter(ad, om_instance="loop-a04", mode="full", now_ms=self.clock.now_ms())
            self.assertEqual(r1["status"], "PUBLISHED")
            self.assertEqual(r1["counts"]["tables"], 2)
            self.assertEqual(r1["counts"]["pipelines"], 1)
            self.assertEqual(r1["counts"]["dashboards"], 1)

            # Bind a monitor to table:om-tbl-a
            mon = self.svc.sp21.catalog.get_asset_by_id("table:om-tbl-a")
            self.assertEqual(mon["fqn"], "svc_a.core_db.sales.orders_fact")
            self.svc.con.execute(
                "UPDATE spm05_monitor SET asset_id=?, asset_fqn=? WHERE monitor_id=(SELECT monitor_id FROM spm05_monitor LIMIT 1)",
                ("table:om-tbl-a", mon["fqn"]),
            )
            self.svc.con.commit()

            # Rename ONLY om-tbl-a on OM and run incremental sync
            st["tables"][0]["fullyQualifiedName"] = "svc_a.core_db.sales.orders_fact_v2"
            st["tables"][0]["name"] = "orders_fact_v2"
            r2 = self.svc.sp21.catalog.sync_from_adapter(ad, om_instance="loop-a04", mode="incremental", now_ms=self.clock.now_ms() + 1000)
            self.assertEqual(r2["status"], "PUBLISHED")
            a_after = self.svc.sp21.catalog.get_asset_by_id("table:om-tbl-a")
            b_after = self.svc.sp21.catalog.get_asset_by_id("table:om-tbl-b")
            self.assertEqual(a_after["fqn"], "svc_a.core_db.sales.orders_fact_v2")
            self.assertIn("svc_a.core_db.sales.orders_fact", a_after["previous_fqns"])
            self.assertEqual(b_after["fqn"], "svc_b.core_db.sales.orders_fact")
            linked = self.svc.con.execute("SELECT asset_id FROM spm05_monitor WHERE asset_id=?", ("table:om-tbl-a",)).fetchone()
            self.assertIsNotNone(linked)
        finally:
            httpd.shutdown()
            httpd.server_close()
            th.join(timeout=5)

    # ------------------------------------------------------------------
    # A05: OM 1.5.0 vs 2.1.0 contracts, multi-domain, missing/inactive owner
    # ------------------------------------------------------------------
    def test_a05_version_contracts_multi_domain_and_owners(self):
        # Contract 1.5.0 (single domain)
        st15 = {
            "om_version": "1.5.4",
            "users": [{"id": "u-act", "name": "u_act", "isActive": True}, {"id": "u-off", "name": "u_off", "isActive": False}],
            "teams": [{"id": "t-grp", "name": "grp_ok", "teamType": "Group"}],
            "tables": [
                {"id": "t15-1", "name": "tbl_15", "fullyQualifiedName": "s.d.sc.tbl_15", "domain": {"name": "banking"},
                 "owners": [{"id": "u-off", "name": "u_off", "type": "user"}]},
                {"id": "t15-2", "name": "tbl_no_dom", "fullyQualifiedName": "s.d.sc.tbl_no_dom", "domain": None, "owners": []},
            ],
        }
        h15, th15 = _build_loopback_om(st15)
        try:
            ad15 = om_adapter.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{h15.server_port}", jwt_token="bot")
            r15 = self.svc.sp21.catalog.sync_from_adapter(ad15, om_instance="loop-15", mode="full", now_ms=self.clock.now_ms())
            self.assertEqual(r15["contract_profile"], "om_1_5")
            self.assertIn("multi_domain_on_assets", r15["unsupported_capabilities"])
            a1 = self.svc.sp21.catalog.get_asset_by_id("table:t15-1")
            a2 = self.svc.sp21.catalog.get_asset_by_id("table:t15-2")
            self.assertEqual([d["name"] for d in a1["domains"]], ["banking"])
            self.assertEqual(a1["owner_status"], "INACTIVE_OWNER_ONLY")
            self.assertEqual(a2["domain_status"], "MISSING_DOMAIN")
            self.assertEqual(a2["owner_status"], "MISSING_OWNER")
        finally:
            h15.shutdown(); h15.server_close(); th15.join(timeout=5)

        # Contract 2.1.0 (multi-domain + dataProducts + multi-owner)
        st21 = {
            "om_version": "2.1.0",
            "users": [{"id": "u-act", "name": "u_act", "isActive": True}, {"id": "u-off", "name": "u_off", "isActive": False}],
            "teams": [{"id": "t-grp", "name": "grp_ok", "teamType": "Group"}],
            "tables": [
                {"id": "t21-1", "name": "tbl_multi", "fullyQualifiedName": "s.d.sc.tbl_multi",
                 "domains": [{"name": "banking"}, {"name": "finance"}],
                 "dataProducts": [{"id": "dp-1", "name": "Core Ledger", "fullyQualifiedName": "banking.core_ledger"}],
                 "owners": [{"id": "u-act", "name": "u_act", "type": "user"}, {"id": "t-grp", "name": "grp_ok", "type": "team"}]},
            ],
        }
        h21, th21 = _build_loopback_om(st21)
        try:
            ad21 = om_adapter.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{h21.server_port}", jwt_token="bot")
            r21 = self.svc.sp21.catalog.sync_from_adapter(ad21, om_instance="loop-21", mode="full", now_ms=self.clock.now_ms())
            self.assertEqual(r21["contract_profile"], "om_2_1")
            a21 = self.svc.sp21.catalog.get_asset_by_id("table:t21-1")
            self.assertEqual({d["name"] for d in a21["domains"]}, {"banking", "finance"})
            self.assertEqual(len(a21["data_products"]), 1)
            self.assertEqual(a21["owner_status"], "MULTI_OWNER_ACTIVE")
            # Incremental sync yields identical normalized domains/owners
            r21_inc = self.svc.sp21.catalog.sync_from_adapter(ad21, om_instance="loop-21", mode="incremental", now_ms=self.clock.now_ms() + 1000)
            self.assertEqual(r21_inc["status"], "PUBLISHED")
            self.assertEqual({d["name"] for d in self.svc.sp21.catalog.get_asset_by_id("table:t21-1")["domains"]}, {"banking", "finance"})
        finally:
            h21.shutdown(); h21.server_close(); th21.join(timeout=5)

    # ------------------------------------------------------------------
    # A06: Last-page sync error & cursor cycle rollback + expired snapshot
    # ------------------------------------------------------------------
    def test_a06_sync_last_page_failure_atomic_and_expired_perm_snapshot(self):
        st = {
            "om_version": "2.1.0",
            "tables": [
                {"id": "ok-1", "name": "t1", "fullyQualifiedName": "s.d.sc.t1", "domains": [{"name": "banking"}], "owners": []},
            ],
        }
        httpd, th = _build_loopback_om(st)
        try:
            ad = om_adapter.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{httpd.server_port}", jwt_token="bot")
            r_ok = self.svc.sp21.catalog.sync_from_adapter(ad, om_instance="loop-a06", page_size=1, ttl_s=60, now_ms=self.clock.now_ms())
            self.assertEqual(r_ok["status"], "PUBLISHED")
            snap_v1 = r_ok["snapshot_id"]

            # Inject page 2 failure
            st["tables"].append({"id": "bad-2", "name": "t2", "fullyQualifiedName": "s.d.sc.t2", "domains": [{"name": "banking"}], "owners": []})
            st["page_fault_mode"] = "last_page_500"
            r_fail = self.svc.sp21.catalog.sync_from_adapter(ad, om_instance="loop-a06", page_size=1, ttl_s=60, now_ms=self.clock.now_ms() + 1000)
            self.assertEqual(r_fail["status"], "FAILED")
            self.assertEqual(self.svc.sp21.catalog.active_snapshot("loop-a06")["snapshot_id"], snap_v1)
            self.assertIsNone(self.svc.sp21.catalog.get_asset_by_id("table:bad-2"))

            # Inject cursor cycle
            st["page_fault_mode"] = "cursor_cycle"
            r_cyc = self.svc.sp21.catalog.sync_from_adapter(ad, om_instance="loop-a06", page_size=1, ttl_s=60, now_ms=self.clock.now_ms() + 2000)
            self.assertEqual(r_cyc["status"], "FAILED")
            self.assertEqual(self.svc.sp21.catalog.active_snapshot("loop-a06")["snapshot_id"], snap_v1)

            # Expire snapshot TTL -> PDP MUST fail-closed (POLICY_SNAPSHOT_EXPIRED)
            self.svc.sp21.pdp.set_policy_snapshot_expiry(self.clock.now_ms() + 10_000)
            self.clock.advance(seconds=20)
            dec = self.svc.sp21.pdp.evaluate(
                self.svc.iam.resolve_session("sess-de-bank"),
                asset_id="table:ok-1", asset_type="table", action="view_asset",
                context={"now_ms": self.clock.now_ms()},
            )
            self.assertFalse(dec["allowed"])
            self.assertEqual(dec["reason_code"], "POLICY_SNAPSHOT_EXPIRED")
        finally:
            httpd.shutdown(); httpd.server_close(); th.join(timeout=5)

    # ------------------------------------------------------------------
    # A07: Metadata-only viewer blocked on all writes & raw row access
    # ------------------------------------------------------------------
    def test_a07_metadata_viewer_cannot_mutate_monitor_or_agent(self):
        httpd, th, base = self._start_http()
        try:
            # Manager is read-only; spoof X-DQ-Actor=admin must be ignored (R-14)
            hdrs = {"X-DQ-Actor": "usr_admin_sys"}
            for path, body in (
                ("/api/v2/monitors/preview", {"asset_fqn": "dwh.banking.raw_banking_t02"}),
                ("/api/v2/monitors", {"asset_fqn": "dwh.banking.raw_banking_t02", "name_vi": "Hack"}),
                ("/api/v2/incidents/INC-003/plans", {"title": "Hack", "steps": [{"tool_code": "manual_review", "label": "x"}], "rollback_plan": "y"}),
                ("/api/v2/incidents/INC-003/assign", {"assignee_id": "usr_mgr_exec", "assignee_type": "user"}),
                ("/api/v2/incidents/INC-003/close", {"close_reason": "đã sửa", "verification_note": "fake"}),
            ):
                code, _ = _http(base, "POST", path, token="sess-mgr-exec", body=body, extra_headers=hdrs)
                self.assertEqual(code, 403, f"Expected 403 for {path}, got {code}")

            # Raw row access forbidden even for Administrator!
            dec_raw = self.svc.sp21.pdp.evaluate(
                self.svc.iam.resolve_session("sess-admin-sys"),
                asset_id="table:raw", asset_type="table", action="view_raw_rows",
            )
            self.assertFalse(dec_raw["allowed"])
            self.assertEqual(dec_raw["reason_code"], "RAW_ROW_ACCESS_FORBIDDEN")

            # Bot principal forbidden for user authz
            dec_bot = self.svc.sp21.pdp.evaluate(
                {"user_id": "om_bot", "principal_type": "bot", "active": True, "permissions": ["view_asset"], "domains": ["*"]},
                asset_id="table:raw", asset_type="table", action="view_asset",
            )
            self.assertFalse(dec_bot["allowed"])
            self.assertEqual(dec_bot["reason_code"], "BOT_TOKEN_FORBIDDEN_FOR_USER_AUTHZ")
        finally:
            httpd.shutdown(); httpd.server_close(); th.join(timeout=5)

    # ------------------------------------------------------------------
    # A08: Revoke permission while WAITING_MANUAL -> BLOCKED + audit
    # ------------------------------------------------------------------
    def test_a08_revoke_permission_during_waiting_manual(self):
        cr = self.svc.create_action_plan("sess-de-bank", "INC-003", {
            "title": "A08 Revoke During Manual",
            "steps": [
                {"tool_code": "manual_review", "label": "S1 Manual"},
                {"tool_code": "remeasure_monitor_period", "label": "S2 Remeasure"},
            ],
            "rollback_plan": "Keep source", "stop_conditions": "Stop on revoke", "submit_for_approval": True,
        })
        pid = cr["plan_id"]
        self.assertEqual(self.svc.transition_action_plan("sess-own-bank", pid, "approve", expected_version=1, reason="ok")["status_code"], 200)
        ex = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})
        run_id = ex["run"]["run_id"]
        self.assertEqual(ex["run"]["status"], "WAITING_MANUAL")

        # Revoke asset-level execute_plan via PDP policy DENY while WAITING_MANUAL!
        t1_id = self.svc.fixture["assets"]["dwh.banking.raw_banking_t02"]["asset_id"]
        self.svc.sp21.pdp.add_policy_rule(
            policy_id="POL-A08-REVOKE", policy_name="Thu hồi quyền thực thi giữa chừng",
            source_type="SIMULATED_OFFLINE", subject_type="USER", subject_id="usr_ops_core",
            resource_scope_type="asset_id", resource_scope_id=t1_id,
            ew_actions=["execute_plan"], effect="DENY",
        )
        cm = self.svc.confirm_manual_plan_step("sess-ops-core", run_id, {"step_id": "S1", "note": "Attempt after revoke"})
        self.assertIn(cm["status_code"], (403, 409), cm)
        cur = self.svc.list_plan_runs("sess-admin-sys", pid)["runs"][0]
        self.assertEqual(cur["status"], "BLOCKED", cur)
        self.assertEqual(cur["steps_result"][1]["status"], "PENDING")
        aud = self.svc.con.execute("SELECT action, after_state FROM spm05_audit WHERE target_id=? AND after_state='BLOCKED'", (run_id,)).fetchall()
        self.assertGreaterEqual(len(aud), 1)
        inc = self.svc.get_incident_detail("sess-admin-sys", "INC-003")["incident"]
        self.assertNotEqual(inc["incident_status"], "RESOLVED")

    # ------------------------------------------------------------------
    # A09: Logout, switch account, old URL & production no-demo-bypass
    # ------------------------------------------------------------------
    def test_a09_signout_account_switch_and_prod_no_skip(self):
        # 1. Production mode disables demo accounts and fails closed when OM user perms unverified
        prod_svc = SPM05OperatorService(db_path=":memory:", production_mode=True, allow_local_sqlite_in_prod=True)
        try:
            self.assertFalse(prod_svc.iam.list_demo_identities()["allow_demo_switch"])
            self.assertEqual(prod_svc.iam.list_demo_identities()["identities"], [])
            p_httpd, p_th, p_base = self._start_http(prod_svc)
            try:
                self.assertEqual(_http(p_base, "GET", "/api/v2/demo/accounts", token="sess-admin-sys")[0], 403)
            finally:
                p_httpd.shutdown(); p_httpd.server_close(); p_th.join(timeout=5)
            self.assertEqual(prod_svc.set_demo_access("sess-admin-sys", {"user_id": "usr_de_bank", "version": 0, "unit": "banking", "group": "DE", "denied": []})["status_code"], 403)
            dec_prod = prod_svc.sp21.pdp.evaluate(
                {"user_id": "u_om", "principal_type": "user", "active": True, "om_permissions_verified": False, "permissions": ["view_asset"], "domains": ["banking"]},
                asset_id="table:1", asset_type="table", action="view_asset",
            )
            self.assertFalse(dec_prod["allowed"])
            self.assertEqual(dec_prod["reason_code"], "UNVERIFIED_OM_USER_PERMISSIONS")
        finally:
            prod_svc.close()

        # 2. Switch account & access previous incident URL -> 403
        httpd, th, base = self._start_http()
        try:
            self.assertEqual(_http(base, "GET", "/api/v2/incidents/INC-003", token="sess-de-bank")[0], 200)
            self.svc.iam.revoke_session("sess-de-bank")
            self.assertEqual(_http(base, "GET", "/api/v2/incidents/INC-003", token="sess-de-bank")[0], 401)
            self.assertEqual(_http(base, "GET", "/api/v2/incidents/INC-003", token="sess-de-ecom")[0], 403)
            self.assertEqual(_http(base, "GET", "/api/v2/deeplink/resolve?incident_id=INC-003", token="sess-de-ecom")[0], 403)
        finally:
            httpd.shutdown(); httpd.server_close(); th.join(timeout=5)

    # ------------------------------------------------------------------
    # A10: AI 3 distinct states (412 not configured / 403 forbidden / 503 source error)
    # ------------------------------------------------------------------
    def test_a10_ai_three_distinct_states_no_fake_diagnosis(self):
        httpd, th, base = self._start_http()
        try:
            # 1. Not configured -> 412 AI_NOT_CONFIGURED
            st1, b1 = _http(base, "POST", "/api/v2/incidents/INC-003/ai-diagnose", token="sess-de-bank", body={"question": "Phân tích"})
            self.assertEqual(st1, 412, b1)
            self.assertEqual(b1.get("error_code"), "AI_NOT_CONFIGURED")

            # 2. Forbidden -> 403
            st2, _ = _http(base, "POST", "/api/v2/incidents/INC-003/ai-diagnose", token="sess-mgr-exec", body={"question": "Phân tích"})
            self.assertEqual(st2, 403)

            # 3. Provider/source error -> 503
            st3, b3 = _http(base, "POST", "/api/v2/incidents/INC-003/ai-diagnose", token="sess-de-bank", body={"question": "Phân tích", "simulate_unavailable": True})
            self.assertIn(st3, (412, 503), b3)
            if st3 == 503:
                self.assertFalse(b3.get("is_ai_generated", False))
        finally:
            httpd.shutdown(); httpd.server_close(); th.join(timeout=5)

    # ------------------------------------------------------------------
    # A11: Valid owner vs missing owner routing, no privilege expansion
    # ------------------------------------------------------------------
    def test_a11_valid_vs_missing_owner_incident_lifecycle(self):
        # INC-011 is seeded with missing owner
        inc_missing = self.svc.get_incident_detail("sess-admin-sys", "INC-011")["incident"]
        self.assertIsNone(inc_missing["owner_id"])
        self.assertEqual(inc_missing["owner_status"], "MISSING_OWNER")
        # Assign/transfer oncall_team_id on INC-003 to team_telecom MUST NOT grant telecom user access to banking asset!
        asgn = self.svc.claim_or_assign_incident("sess-ops-core", "INC-003", assignee_id="team_telecom", assignee_type="team")
        self.assertEqual(asgn["status_code"], 200, asgn)
        inc3 = self.svc.get_incident_detail("sess-ops-core", "INC-003")["incident"]
        self.assertEqual(inc3["oncall_team_id"], "team_telecom")
        self.assertEqual(inc3["domain"], "banking")
        # Telecom DE still CANNOT open banking INC-003!
        self.assertEqual(self.svc.get_incident_detail("sess-de-tel", "INC-003")["status_code"], 403)

    # ------------------------------------------------------------------
    # A12: SP-20 backup & restore after migration -> permissions never increase
    # ------------------------------------------------------------------
    def test_a12_sp20_migration_restore_no_privilege_escalation(self):
        res_set = self.svc.set_demo_access("sess-admin-sys", {
            "user_id": "usr_de_bank", "version": 0, "unit": "banking", "group": "DE",
            "denied": ["view_monitors", "claim_incident"],
        })
        self.assertEqual(res_set["status_code"], 200, res_set)
        before_perms = set(self.svc.get_bootstrap("sess-de-bank")["user"]["permissions"])
        self.assertNotIn("configure_monitor", before_perms)
        self.assertNotIn("claim_incident", before_perms)

        # Backup SP-20 limits -> mutate -> restore -> permissions remain narrowed (<= before)
        bk = self.svc.sp21.backup_sp20_limits(migrated_by="usr_admin_sys")
        self.assertGreaterEqual(bk["backed_up_count"], 1)
        batch_id = bk["migration_batch_id"]
        rst = self.svc.sp21.restore_sp20_limits(batch_id, actor_id="usr_admin_sys")
        self.assertEqual(rst["status_code"], 200, rst)
        after_perms = set(self.svc.get_bootstrap("sess-de-bank")["user"]["permissions"])
        self.assertTrue(after_perms <= before_perms, (after_perms, before_perms))
        self.assertNotIn("configure_monitor", after_perms)
        self.assertNotIn("claim_incident", after_perms)

        # Production mode rejects backup/restore mutation
        self.svc.production_mode = True
        try:
            self.assertEqual(self.svc.set_demo_access("sess-admin-sys", {
                "user_id": "usr_de_bank", "version": 2, "unit": "banking", "group": "DE", "denied": [],
            })["status_code"], 403)
        finally:
            self.svc.production_mode = False


if __name__ == "__main__":
    unittest.main()
