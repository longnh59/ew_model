"""SP-21.1 Integration Correctness Regression Suite (RED -> GREEN): F-104..F-108.

Phạm vi ngoại tuyến (SQLite + HTTP loopback mô phỏng hợp đồng OpenMetadata):
- F-104: Đổi tên bảng A, tạo bảng B dùng lại FQN cũ, xóa A -> B KHÔNG nhận monitor, incident hoặc lịch sử của A.
- F-105: Không dùng domain đầu tiên làm căn cứ cấp/chặn quyền; hoán vị danh sách domains phải bất biến; DENY thắng trên mọi miền.
- F-106: Định danh tài sản chuẩn hóa theo (om_instance, om_entity_type, om_entity_id); hai instance trùng entity ID không ghi đè; có migration & rollback.
- F-107: Đồng bộ catalog nối liền với cây tổ chức SP-21 (User, Team, Membership, Role, Asset) trong 1 giao dịch nguyên tử; thu hồi thành viên có hiệu lực cả full lẫn incremental; lỗi giữa chừng rollback toàn bộ.
- F-108: Thống nhất tham chiếu token với SP-19 (OM_BOT_TOKEN/OM_JWT_TOKEN + URL đã duyệt om_trusted_root); cấm OPENMETADATA_BOT_JWT; không lộ token vào DB/log/response.
"""
from __future__ import annotations

import json
import os
import pathlib
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
import sys
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from om_spm05_service import SPM05OperatorService
import om_workspace_server as srv_mod
import openmetadata_adapter as om_adapter
import sp08_runtime_core as sp08_core
import sp21_om_governance as sp21_mod


def _http(base: str, method: str, path: str, *, token: str = "", body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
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
            state.setdefault("auth_headers", []).append(self.headers.get("Authorization", ""))
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            p = parsed.path
            if p == "/api/v1/system/version":
                return self._send(200, {"version": state.get("om_version", "2.1.0")})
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
                if state.get("page_fault_mode") == "last_page_500" and offset >= limit:
                    return self._send(500, {"message": "Injected last-page failure"})
                page = items[offset : offset + limit]
                nxt = str(offset + limit) if offset + limit < len(items) else None
                paging = {"after": nxt} if nxt is not None else {}
                return self._send(200, {"data": page, "paging": paging})
            return self._send(404, {"message": f"Not found: {p}"})

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    return httpd, th


class TestSP211IntegrationCorrectness(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="sp21_1_")
        self.tmp_dir = pathlib.Path(self._tmp.name)
        self.db_path = self.tmp_dir / "sp21_1.db"
        self.clock = sp08_core.InjectableClock()
        self.svc = SPM05OperatorService(db_path=str(self.db_path), clock=self.clock)

    def tearDown(self):
        try:
            self.svc.close()
        finally:
            self._tmp.cleanup()

    def _start_http(self):
        httpd = srv_mod.create_server("127.0.0.1", 0, ui_mode="spm05", spm05_service=self.svc)
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        return httpd, th, f"http://127.0.0.1:{httpd.server_port}"

    # ------------------------------------------------------------------
    # F-104: Rename A -> create B reusing A's old FQN -> delete A
    # ------------------------------------------------------------------
    def test_f104_rename_reuse_fqn_and_delete_never_leaks_links_or_history(self):
        st = {
            "om_version": "2.1.0",
            "tables": [
                {
                    "id": "tbl-a-uuid", "name": "orders",
                    "fullyQualifiedName": "svc_f104.db.sch.orders",
                    "service": {"name": "svc_f104"}, "database": {"name": "db"}, "databaseSchema": {"name": "sch"},
                    "domains": [{"name": "banking"}], "owners": [],
                }
            ],
        }
        httpd, th = _build_loopback_om(st)
        try:
            ad = om_adapter.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{httpd.server_port}", jwt_token="loop-bot")
            r1 = self.svc.sp21.catalog.sync_from_adapter(ad, om_instance="om-f104", mode="full", now_ms=self.clock.now_ms())
            self.assertEqual(r1["status"], "PUBLISHED")
            a_rec = self.svc.sp21.catalog.get_asset_by_id("om-f104:table:tbl-a-uuid") or self.svc.sp21.catalog.get_asset_by_id("table:tbl-a-uuid")
            self.assertIsNotNone(a_rec)
            a_id = a_rec["asset_id"]

            # Attach monitor MON-F104, incident INC-F104 and scheduler history strictly to table A
            now_iso = self.clock.now_iso()
            obs_day = (self.clock.now().date()).isoformat()
            with self.svc._lock:
                self.svc.con.execute(
                    "INSERT INTO spm05_monitor("
                    "monitor_id,alert_code,dq_code,name_vi,asset_fqn,column_name,domain,detector,mode,tier,"
                    "owner_id,team_id,config_json,version,history_json,created_by,updated_at,asset_id"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        "MON-F104", "DQ03-T01", "DQ-03", "Monitor bảng A", "svc_f104.db.sch.orders", "amt",
                        "banking", "DQ_COMPLETENESS", "ACTIVE", 1, "usr_own_bank", "team_banking",
                        json.dumps({"conn_id": "CONN-TEST", "metric": "null_rate"}), 1, "[]", "usr_admin_sys", now_iso, a_id,
                    ),
                )
                self.svc.con.execute(
                    "INSERT INTO spm05_incident("
                    "incident_id,title,description_vi,asset_fqn,asset_name,domain,dq_code,dq_dimension,monitor_id,metric,"
                    "priority,severity,tier,incident_status,assignment_status,approval_status,notification_status,recovery_status,"
                    "om_sync_status,is_root,parent_incident_id,owner_id,team_id,assignee_id,assignee_type,"
                    "observed_value,expected_range_json,deviation_pct,threshold_text,denominator,"
                    "detection_method,detection_type,confidence,provenance,"
                    "detected_at,sla_deadline_at,sla_minutes_left,overdue,source_scenario,"
                    "original_evidence_json,remeasure_evidence_json,downstream_json,verified_downstreams_json,"
                    "root_causes_json,version,close_reason,close_note,closed_at,last_delivery_id,"
                    "escalation_history_json,occurrences_json,asset_id,owner_team_id,oncall_team_id"
                    ") VALUES(" + ",".join(["?"] * 54) + ")",
                    (
                        "INC-F104", "Sự cố gốc của bảng A", "Mô tả", "svc_f104.db.sch.orders", "orders",
                        "banking", "DQ-03", "COMPLETENESS", "MON-F104", "null_rate",
                        "P1", "Cao", 1, "NEW", "UNASSIGNED", "NONE", "DELIVERED", "UNVERIFIED", "SYNCED",
                        1, None, "usr_own_bank", "team_banking", None, None,
                        0.25, json.dumps([0.0, 0.05]), 400.0, "max=5%", 1000,
                        "DQ_COMPLETENESS", "EARLY_DETECTION", "HIGH", "ENGINE_GENERATED",
                        now_iso, now_iso, 30, 0, "still_failing",
                        json.dumps({"evidence_id": "EV-F104-ORIG", "status": "FAIL"}), None,
                        "[]", "[]", "[]", 1, None, None, None, None, "[]", "[]",
                        a_id, "team_banking", "team_banking",
                    ),
                )
                self.svc.con.execute(
                    "INSERT INTO sp07_scheduler_run("
                    "run_id,trigger_type,monitor_id,observed_for,idempotency_key,status,incident_id,details_json,started_at,finished_at"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        "SRUN-F104", "manual", "MON-F104", obs_day, "idem-f104-1", "ALERT_FAIL", "INC-F104",
                        json.dumps({"collected": {"ok": True, "observed_value": 0.25, "dq_code": "DQ-03"}}),
                        now_iso, now_iso,
                    ),
                )
                self.svc.con.commit()

            # Step 1: Rename A -> orders_archived
            st["tables"] = [
                {
                    "id": "tbl-a-uuid", "name": "orders_archived",
                    "fullyQualifiedName": "svc_f104.db.sch.orders_archived",
                    "service": {"name": "svc_f104"}, "database": {"name": "db"}, "databaseSchema": {"name": "sch"},
                    "domains": [{"name": "banking"}], "owners": [],
                }
            ]
            r2 = self.svc.sp21.catalog.sync_from_adapter(ad, om_instance="om-f104", mode="full", now_ms=self.clock.now_ms() + 1000)
            self.assertEqual(r2["status"], "PUBLISHED")
            det_a = self.svc.get_asset_detail("sess-admin-sys", a_id)
            self.assertEqual(det_a["status_code"], 200)
            self.assertEqual([m["monitor_id"] for m in det_a["monitors"]], ["MON-F104"])
            self.assertEqual([i["incident_id"] for i in det_a["incidents"]], ["INC-F104"])
            self.assertEqual(len(det_a["history_90d"]), 1)

            # Step 2: Create B reusing A's old FQN "svc_f104.db.sch.orders" and delete A
            st["tables"] = [
                {
                    "id": "tbl-a-uuid", "name": "orders_archived",
                    "fullyQualifiedName": "svc_f104.db.sch.orders_archived",
                    "service": {"name": "svc_f104"}, "database": {"name": "db"}, "databaseSchema": {"name": "sch"},
                    "domains": [{"name": "banking"}], "owners": [], "deleted": True,
                },
                {
                    "id": "tbl-b-uuid", "name": "orders",
                    "fullyQualifiedName": "svc_f104.db.sch.orders",
                    "service": {"name": "svc_f104"}, "database": {"name": "db"}, "databaseSchema": {"name": "sch"},
                    "domains": [{"name": "banking"}], "owners": [],
                },
            ]
            r3 = self.svc.sp21.catalog.sync_from_adapter(ad, om_instance="om-f104", mode="full", now_ms=self.clock.now_ms() + 2000)
            self.assertEqual(r3["status"], "PUBLISHED")
            b_rec = self.svc.sp21.catalog.get_asset_by_id("om-f104:table:tbl-b-uuid") or self.svc.sp21.catalog.get_asset_by_id("table:tbl-b-uuid")
            b_id = b_rec["asset_id"]
            self.assertNotEqual(a_id, b_id)

            # Check B by BOTH asset_id and reused FQN -> MUST have 0 monitors, 0 incidents, 0 history!
            for lookup in (b_id, "svc_f104.db.sch.orders"):
                det_b = self.svc.get_asset_detail("sess-admin-sys", lookup)
                self.assertEqual(det_b["status_code"], 200, det_b)
                self.assertEqual(det_b["asset"]["asset_id"], b_id)
                self.assertEqual(det_b["monitors"], [], f"B inherited A's monitors via {lookup}!")
                self.assertEqual(det_b["incidents"], [], f"B inherited A's incidents via {lookup}!")
                self.assertEqual(det_b["history_90d"], [], f"B inherited A's history via {lookup}!")

            # Check Explore counts for B -> MUST be 0
            exp = self.svc.get_explore_assets("sess-admin-sys", search="svc_f104.db.sch.orders")
            b_item = next(it for it in exp["items"] if it["asset_id"] == b_id)
            self.assertEqual(b_item["open_incident_count"], 0)
            self.assertEqual(b_item["p1_count"], 0)

            # A is DELETED_IN_OM and STILL owns MON-F104 & INC-F104
            a_after = self.svc.sp21.catalog.get_asset_by_id(a_id)
            self.assertEqual(a_after["catalog_status"], "DELETED_IN_OM")
            det_a2 = self.svc.get_asset_detail("sess-admin-sys", a_id)
            self.assertEqual([m["monitor_id"] for m in det_a2["monitors"]], ["MON-F104"])
            self.assertEqual([i["incident_id"] for i in det_a2["incidents"]], ["INC-F104"])
        finally:
            httpd.shutdown(); httpd.server_close(); th.join(timeout=5)

    # ------------------------------------------------------------------
    # F-105: Domain permutation invariance & DENY precedence across ALL domains
    # ------------------------------------------------------------------
    def test_f105_multi_domain_order_invariant_and_deny_precedence(self):
        # Create a strictly banking-only user and a strictly finance-only user in IAM
        self.svc.iam.users_by_id["usr_only_bank"] = {
            "user_id": "usr_only_bank", "display_name": "Banking Only", "role": "Data Engineer",
            "active": True, "teams": ["team_banking"], "domains": ["banking"],
            "permissions": sorted(self.svc.iam.effective(self.svc.iam.users_by_id["usr_de_bank"])),
        }
        self.svc.iam.users_by_id["usr_only_fin"] = {
            "user_id": "usr_only_fin", "display_name": "Finance Only", "role": "Data Steward",
            "active": True, "teams": ["team_finance"], "domains": ["finance"],
            "permissions": sorted(self.svc.iam.effective(self.svc.iam.users_by_id["usr_st_fin"])),
        }
        st = {
            "om_version": "2.1.0",
            "tables": [
                {
                    "id": "md-1", "name": "shared_bf", "fullyQualifiedName": "svc_md.db.sch.shared_bf",
                    "domains": [{"name": "banking"}, {"name": "finance"}], "owners": [],
                },
                {
                    "id": "md-2", "name": "shared_fb", "fullyQualifiedName": "svc_md.db.sch.shared_fb",
                    "domains": [{"name": "finance"}, {"name": "banking"}], "owners": [],
                },
                {
                    "id": "md-none", "name": "no_domain", "fullyQualifiedName": "svc_md.db.sch.no_domain",
                    "domains": [], "owners": [],
                },
            ],
        }
        httpd, th = _build_loopback_om(st)
        try:
            ad = om_adapter.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{httpd.server_port}", jwt_token="loop-bot")
            r = self.svc.sp21.catalog.sync_from_adapter(ad, om_instance="om-f105", mode="full", now_ms=self.clock.now_ms())
            self.assertEqual(r["status"], "PUBLISHED")
            a_bf = self.svc.sp21.catalog.get_asset_by_id("om-f105:table:md-1") or self.svc.sp21.catalog.get_asset_by_id("table:md-1")
            a_fb = self.svc.sp21.catalog.get_asset_by_id("om-f105:table:md-2") or self.svc.sp21.catalog.get_asset_by_id("table:md-2")
            a_no = self.svc.sp21.catalog.get_asset_by_id("om-f105:table:md-none") or self.svc.sp21.catalog.get_asset_by_id("table:md-none")

            u_bank = self.svc.iam.users_by_id["usr_only_bank"]
            u_fin = self.svc.iam.users_by_id["usr_only_fin"]

            # 1. Permutation invariance: BOTH orders MUST produce identical decisions for both users
            d_b1 = self.svc.sp21.pdp.evaluate(u_bank, asset_id=a_bf["asset_id"], action="view_asset")
            d_b2 = self.svc.sp21.pdp.evaluate(u_bank, asset_id=a_fb["asset_id"], action="view_asset")
            self.assertTrue(d_b1["allowed"], d_b1)
            self.assertTrue(d_b2["allowed"], d_b2)
            self.assertEqual((d_b1["decision"], d_b1["reason_code"]), (d_b2["decision"], d_b2["reason_code"]))

            d_f1 = self.svc.sp21.pdp.evaluate(u_fin, asset_id=a_bf["asset_id"], action="view_asset")
            d_f2 = self.svc.sp21.pdp.evaluate(u_fin, asset_id=a_fb["asset_id"], action="view_asset")
            self.assertTrue(d_f1["allowed"], d_f1)
            self.assertTrue(d_f2["allowed"], d_f2)
            self.assertEqual((d_f1["decision"], d_f1["reason_code"]), (d_f2["decision"], d_f2["reason_code"]))

            # 2. Explicit DENY on "finance" (2nd domain of shared_bf!) MUST DENY usr_only_bank for BOTH orders
            self.svc.sp21.pdp.add_policy_rule(
                policy_id="POL-F105-DENY-FIN", policy_name="Chặn miền finance",
                subject_type="USER", subject_id="usr_only_bank",
                resource_scope_type="domain", resource_scope_id="finance",
                ew_actions=["view_asset"], effect="DENY",
            )
            deny_bf = self.svc.sp21.pdp.evaluate(u_bank, asset_id=a_bf["asset_id"], action="view_asset")
            deny_fb = self.svc.sp21.pdp.evaluate(u_bank, asset_id=a_fb["asset_id"], action="view_asset")
            self.assertFalse(deny_bf["allowed"], deny_bf)
            self.assertFalse(deny_fb["allowed"], deny_fb)
            self.assertEqual(deny_bf["reason_code"], "EXPLICIT_DENY")
            self.assertEqual(deny_fb["reason_code"], "EXPLICIT_DENY")

            # 3. Missing domain -> DEFAULT_DENY for non-wildcard user
            d_miss = self.svc.sp21.pdp.evaluate(u_bank, asset_id=a_no["asset_id"], action="view_asset")
            self.assertFalse(d_miss["allowed"], d_miss)
            self.assertEqual(d_miss["decision"], "DEFAULT_DENY")
        finally:
            httpd.shutdown(); httpd.server_close(); th.join(timeout=5)

    # ------------------------------------------------------------------
    # F-106: Multi-instance canonical asset_id & migration/rollback
    # ------------------------------------------------------------------
    def test_f106_multi_instance_same_entity_id_isolation_and_migration(self):
        st_a = {
            "om_version": "2.1.0",
            "tables": [{"id": "shared-uuid-001", "name": "orders", "fullyQualifiedName": "svc_a.db.sch.orders", "domains": [{"name": "banking"}], "owners": []}],
        }
        st_b = {
            "om_version": "2.1.0",
            "tables": [{"id": "shared-uuid-001", "name": "orders", "fullyQualifiedName": "svc_b.db.sch.orders", "domains": [{"name": "ecommerce"}], "owners": []}],
        }
        ha, tha = _build_loopback_om(st_a)
        hb, thb = _build_loopback_om(st_b)
        try:
            ada = om_adapter.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{ha.server_port}", jwt_token="loop-a")
            adb = om_adapter.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{hb.server_port}", jwt_token="loop-b")
            ra = self.svc.sp21.catalog.sync_from_adapter(ada, om_instance="om-inst-a", mode="full", now_ms=self.clock.now_ms())
            rb = self.svc.sp21.catalog.sync_from_adapter(adb, om_instance="om-inst-b", mode="full", now_ms=self.clock.now_ms())
            self.assertEqual(ra["status"], "PUBLISHED")
            self.assertEqual(rb["status"], "PUBLISHED")

            rec_a = self.svc.sp21.catalog.get_asset_by_id("om-inst-a:table:shared-uuid-001")
            rec_b = self.svc.sp21.catalog.get_asset_by_id("om-inst-b:table:shared-uuid-001")
            self.assertIsNotNone(rec_a, "om-inst-a canonical asset_id missing")
            self.assertIsNotNone(rec_b, "om-inst-b canonical asset_id missing")
            self.assertEqual(rec_a["fqn"], "svc_a.db.sch.orders")
            self.assertEqual(rec_b["fqn"], "svc_b.db.sch.orders")
            self.assertEqual(len(self.svc.sp21.catalog.list_assets(include_deleted=True)), 2)

            # Ambiguous legacy 2-part lookup without om_instance MUST fail closed (None)
            self.assertIsNone(self.svc.sp21.catalog.get_asset_by_id("table:shared-uuid-001"))

            # DENY on inst-a MUST NOT block inst-b
            self.svc.sp21.pdp.add_policy_rule(
                policy_id="POL-F106-DENY-A", policy_name="Only block inst-a",
                subject_type="USER", subject_id="usr_admin_sys",
                resource_scope_type="asset_id", resource_scope_id="om-inst-a:table:shared-uuid-001",
                ew_actions=["view_asset"], effect="DENY",
            )
            adm = self.svc.iam.resolve_session("sess-admin-sys")
            dec_a = self.svc.sp21.pdp.evaluate(adm, asset_id="om-inst-a:table:shared-uuid-001", action="view_asset")
            dec_b = self.svc.sp21.pdp.evaluate(adm, asset_id="om-inst-b:table:shared-uuid-001", action="view_asset")
            self.assertFalse(dec_a["allowed"], dec_a)
            self.assertEqual(dec_a["reason_code"], "EXPLICIT_DENY")
            self.assertTrue(dec_b["allowed"], dec_b)

            # Legacy 2-part row migration -> rollback -> re-migrate
            with self.svc._lock:
                self.svc.con.execute(
                    "INSERT INTO sp21_om_asset_catalog("
                    "asset_id,om_instance,om_entity_id,om_entity_type,fqn,previous_fqns_json,name,"
                    "snapshot_id,source,created_at,updated_at"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    ("table:legacy-99", "om-leg", "legacy-99", "table", "leg.db.sch.t99", "[]", "t99", "SNAP-0", "OPENMETADATA_REST", self.clock.now_iso(), self.clock.now_iso()),
                )
                self.svc.con.commit()
            mig = self.svc.sp21.migrate_legacy_asset_ids()
            self.assertGreaterEqual(mig["migrated_count"], 1)
            self.assertIsNotNone(self.svc.sp21.catalog.get_asset_by_id("om-leg:table:legacy-99"))
            rbk = self.svc.sp21.rollback_canonical_asset_ids()
            self.assertGreaterEqual(rbk["restored_count"], 1)
            self.assertIsNotNone(self.svc.sp21.catalog.get_asset_by_id("table:legacy-99", om_instance="om-leg"))
        finally:
            ha.shutdown(); ha.server_close(); tha.join(timeout=5)
            hb.shutdown(); hb.server_close(); thb.join(timeout=5)

    # ------------------------------------------------------------------
    # F-107: Atomic org + catalog sync, incremental revoke & mid-sync rollback
    # ------------------------------------------------------------------
    def test_f107_catalog_org_atomic_sync_revocation_incremental_and_mid_failure(self):
        st = {
            "om_version": "2.1.0",
            "teams": [
                {"id": "bu-1", "name": "bu_data", "teamType": "BusinessUnit", "parents": [], "defaultRoles": [{"name": "DataSteward"}]},
                {"id": "grp-1", "name": "grp_eng", "teamType": "Group", "parents": [{"id": "bu-1"}], "defaultRoles": [{"name": "DataEngineer"}]},
            ],
            "users": [
                {"id": "u-1", "name": "alice_om", "email": "alice@corp.local", "isActive": True,
                 "roles": [{"name": "DataConsumer"}], "teams": [{"id": "grp-1", "name": "grp_eng"}]},
            ],
            "tables": [
                {"id": "t-1", "name": "tbl_1", "fullyQualifiedName": "s.d.sc.tbl_1", "domains": [{"name": "banking"}], "owners": []},
            ],
        }
        httpd, th = _build_loopback_om(st)
        try:
            ad = om_adapter.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{httpd.server_port}", jwt_token="loop-bot")
            r1 = self.svc.sp21.catalog.sync_from_adapter(ad, om_instance="om-f107", mode="full", now_ms=self.clock.now_ms())
            self.assertEqual(r1["status"], "PUBLISHED")
            teams = self.svc.sp21.org.list_teams(om_instance="om-f107")
            users = self.svc.sp21.org.list_users_with_bindings(om_instance="om-f107")
            self.assertEqual({t["om_team_id"] for t in teams}, {"bu-1", "grp-1"})
            self.assertEqual(len(users), 1)
            self.assertIn("grp-1", self.svc.sp21.org.get_user_effective_teams("u-1", om_instance="om-f107"))

            # Mid-sync failure: add new team & table page 2 fails 500 -> BOTH org & catalog MUST roll back atomically!
            st["teams"].append({"id": "grp-bad", "name": "grp_bad", "teamType": "Group", "parents": [{"id": "bu-1"}]})
            st["tables"].append({"id": "t-2", "name": "tbl_2", "fullyQualifiedName": "s.d.sc.tbl_2", "domains": [{"name": "banking"}], "owners": []})
            st["page_fault_mode"] = "last_page_500"
            rf = self.svc.sp21.catalog.sync_from_adapter(ad, om_instance="om-f107", mode="full", page_size=1, now_ms=self.clock.now_ms() + 1000)
            self.assertEqual(rf["status"], "FAILED")
            self.assertNotIn("grp-bad", {t["om_team_id"] for t in self.svc.sp21.org.list_teams(om_instance="om-f107")})
            self.assertIsNone(self.svc.sp21.catalog.get_asset_by_id("om-f107:table:t-2"))

            # Incremental sync revokes u-1 membership from grp-1 immediately!
            st["page_fault_mode"] = None
            st["teams"] = [t for t in st["teams"] if t["id"] != "grp-bad"]
            st["users"][0]["teams"] = []
            r_inc = self.svc.sp21.catalog.sync_from_adapter(ad, om_instance="om-f107", mode="incremental", now_ms=self.clock.now_ms() + 2000)
            self.assertEqual(r_inc["status"], "PUBLISHED")
            self.assertEqual(self.svc.sp21.org.get_user_effective_teams("u-1", om_instance="om-f107"), [])
        finally:
            httpd.shutdown(); httpd.server_close(); th.join(timeout=5)

    # ------------------------------------------------------------------
    # F-108: Unified SP-19 token reference & zero secret leak
    # ------------------------------------------------------------------
    def test_f108_unified_sp19_token_reference_and_no_secret_leak(self):
        # 1. Static hygiene: no OPENMETADATA_BOT_JWT anywhere in datamind_deploy/*.py
        hits = []
        for pyf in HERE.glob("*.py"):
            if pyf.name == pathlib.Path(__file__).name:
                continue
            if "OPENMETADATA_BOT_JWT" in pyf.read_text(encoding="utf-8", errors="ignore"):
                hits.append(pyf.name)
        self.assertEqual(hits, [], f"Legacy OPENMETADATA_BOT_JWT still referenced in: {hits}")

        st = {
            "om_version": "2.1.0",
            "tables": [{"id": "tok-1", "name": "t_tok", "fullyQualifiedName": "s.d.sc.t_tok", "domains": [{"name": "banking"}], "owners": []}],
        }
        httpd, th = _build_loopback_om(st)
        om_url = f"http://127.0.0.1:{httpd.server_port}"
        secret_sentinel = "TEST-SENTINEL-SP19-DO-NOT-LEAK-98765"
        s_httpd, s_th, base = self._start_http()
        try:
            # 2. Unapproved server URL rejected WITHOUT making outbound network call
            self.svc.om_trusted_root = "http://127.0.0.1:9"
            self.svc.update_config_section("sess-admin-sys", "openmetadata_connection", {"base_url": om_url, "token_env": "OM_BOT_TOKEN"}, reason="test unapproved")
            with patch.dict(os.environ, {"OM_BOT_TOKEN": secret_sentinel}, clear=False):
                code_unapp, body_unapp = _http(base, "POST", "/api/v2/governance/om-contract-sync", token="sess-admin-sys", body={"om_instance": "om-f108"})
            self.assertIn(code_unapp, (400, 403), body_unapp)
            self.assertEqual(body_unapp.get("error_code"), "UNAPPROVED_SERVER")
            self.assertEqual(st.get("auth_headers", []), [])

            # 3. Legacy OPENMETADATA_BOT_JWT alone MUST NOT authenticate
            self.svc.om_trusted_root = om_url
            env_legacy = {k: v for k, v in os.environ.items() if k not in ("OM_BOT_TOKEN", "OM_JWT_TOKEN")}
            env_legacy["OPENMETADATA_BOT_JWT"] = secret_sentinel
            with patch.dict(os.environ, env_legacy, clear=True):
                code_leg, body_leg = _http(base, "POST", "/api/v2/governance/om-contract-sync", token="sess-admin-sys", body={"om_instance": "om-f108"})
            self.assertEqual(code_leg, 412, body_leg)
            self.assertEqual(body_leg.get("error_code"), "NO_CREDENTIAL")

            # 4. Approved URL + OM_BOT_TOKEN succeeds and NEVER leaks token into response or DB
            with patch.dict(os.environ, {"OM_BOT_TOKEN": secret_sentinel}, clear=False):
                code_ok, body_ok = _http(base, "POST", "/api/v2/governance/om-contract-sync", token="sess-admin-sys", body={"om_instance": "om-f108"})
            self.assertEqual(code_ok, 200, body_ok)
            self.assertEqual(body_ok["status"], "PUBLISHED")
            self.assertIn(f"Bearer {secret_sentinel}", st["auth_headers"])
            self.assertNotIn(secret_sentinel, json.dumps(body_ok))
            for tbl in ("spm05_audit", "sp21_om_sync_snapshot", "sp07_config_section", "sp07_config_history"):
                rows = self.svc.con.execute(f"SELECT * FROM {tbl}").fetchall()
                dump = json.dumps([dict(r) for r in rows], ensure_ascii=False)
                self.assertNotIn(secret_sentinel, dump, f"Secret leaked into {tbl}!")
        finally:
            s_httpd.shutdown(); s_httpd.server_close(); s_th.join(timeout=5)
            httpd.shutdown(); httpd.server_close(); th.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
