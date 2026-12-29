"""SP-21.2 Systemic Isolation, Migration, Lifecycle & Ambiguity Rejection Suite (RED -> GREEN): F-109..F-112.

Phạm vi ngoại tuyến (SQLite + OpenMetadata HTTP loopback):
- F-109: Cô lập membership, role, policy và snapshot expiry theo om_instance.
  Thay đổi thành viên / policy / expiry tại instance A không ảnh hưởng quyết định quyền trên instance B.
- F-110: Migration 008 (SQL + Python helper) bảo toàn toàn bộ liên kết nghiệp vụ SP-21 cũ
  (catalog, monitor, incident, plan, policy_rule asset_id, và lịch sử đo thực tế history_90d),
  hỗ trợ chạy lặp (idempotent), DOWN và UP lại không mất liên kết.
- F-111: Xử lý user biến mất (full snapshot), deleted, inactive, thu hồi membership và rule ALLOW hết hạn.
  Incremental delta thiếu user KHÔNG suy diễn xóa; full snapshot thiếu user thu hồi ngay trên phiên đang mở.
- F-112: Hai OM instance có cùng FQN và entity ID. Tra cứu FQN mơ hồ PHẢI trả HTTP 409 AMBIGUOUS_ASSET_FQN
  (kèm danh sách candidates) ở mọi endpoint API/deep link/explain/monitor; lineage fail-closed khi mơ hồ;
  dùng canonical asset_id xuyên suốt không rò rỉ dữ liệu.
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from om_spm05_service import SPM05OperatorService
import om_workspace_server as srv_mod
import openmetadata_adapter as om_adapter
import sp08_runtime_core as sp08_core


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
            p = urllib.parse.urlparse(self.path).path
            if p == "/api/v1/system/version":
                return self._send(200, {"version": state.get("om_version", "2.1.0")})
            if p == "/api/v1/teams":
                return self._send(200, {"data": state.get("teams", []), "paging": {}})
            if p == "/api/v1/users":
                return self._send(200, {"data": state.get("users", []), "paging": {}})
            if p == "/api/v1/tables":
                return self._send(200, {"data": state.get("tables", []), "paging": {}})
            if p in ("/api/v1/pipelines", "/api/v1/dashboards", "/api/v1/domains", "/api/v1/roles"):
                return self._send(200, {"data": state.get(p.rsplit("/", 1)[-1], []), "paging": {}})
            return self._send(404, {"message": f"Not found: {p}"})

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    return httpd, th


class TestSP212IsolationAndMigration(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="sp21_2_")
        self.tmp_dir = pathlib.Path(self._tmp.name)
        self.db_path = self.tmp_dir / "sp21_2.db"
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
    # F-109: Strict isolation of membership, roles, policy & snapshot expiry by om_instance
    # ------------------------------------------------------------------
    def test_f109_instance_isolated_membership_roles_and_policies(self):
        st_a = {
            "om_version": "2.1.0",
            "teams": [
                {"id": "grp-shared", "name": "grp_shared", "teamType": "Group", "parents": [], "defaultRoles": [{"name": "DataEngineer"}]},
            ],
            "users": [
                {"id": "u-shared", "name": "u_shared", "email": "u.shared@corp.local", "isActive": True,
                 "roles": [{"name": "DataEngineer"}], "teams": [{"id": "grp-shared"}], "domains": [{"name": "banking"}]},
            ],
            "tables": [
                {"id": "t-a", "name": "tbl_a", "fullyQualifiedName": "svc_a.d.sc.tbl_a", "domains": [{"name": "banking"}], "owners": []},
            ],
        }
        st_b = {
            "om_version": "2.1.0",
            "teams": [
                {"id": "grp-shared", "name": "grp_shared", "teamType": "Group", "parents": [], "defaultRoles": [{"name": "DataEngineer"}]},
            ],
            "users": [
                {"id": "u-shared", "name": "u_shared", "email": "u.shared@corp.local", "isActive": True,
                 "roles": [{"name": "DataEngineer"}], "teams": [{"id": "grp-shared"}], "domains": [{"name": "banking"}]},
            ],
            "tables": [
                {"id": "t-b", "name": "tbl_b", "fullyQualifiedName": "svc_b.d.sc.tbl_b", "domains": [{"name": "banking"}], "owners": []},
            ],
        }
        ha, tha = _build_loopback_om(st_a)
        hb, thb = _build_loopback_om(st_b)
        try:
            ada = om_adapter.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{ha.server_port}", jwt_token="tok-a")
            adb = om_adapter.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{hb.server_port}", jwt_token="tok-b")
            self.assertEqual(self.svc.sp21.catalog.sync_from_adapter(ada, om_instance="om-inst-a", mode="full", now_ms=self.clock.now_ms(), ttl_s=10)["status"], "PUBLISHED")
            self.assertEqual(self.svc.sp21.catalog.sync_from_adapter(adb, om_instance="om-inst-b", mode="full", now_ms=self.clock.now_ms(), ttl_s=3600)["status"], "PUBLISHED")

            subj = {
                "user_id": "u-shared", "om_id": "u-shared", "display_name": "Shared User",
                "role": "Data Engineer", "active": True, "teams": [], "om_roles": [],
                "domains": ["banking"], "permissions": ["view_asset", "configure_monitor"],
            }

            # (a) Explicit DENY scoped strictly to om-inst-a MUST block t-a and NEVER block t-b
            self.svc.sp21.pdp.add_policy_rule(
                policy_id="POL-F109-DENY-A", policy_name="Chặn tại inst-a",
                subject_type="TEAM", subject_id="grp-shared",
                resource_scope_type="domain", resource_scope_id="banking",
                ew_actions=["view_asset"], effect="DENY", om_instance="om-inst-a",
            )
            da = self.svc.sp21.pdp.evaluate(subj, asset_id="om-inst-a:table:t-a", action="view_asset")
            db = self.svc.sp21.pdp.evaluate(subj, asset_id="om-inst-b:table:t-b", action="view_asset")
            self.assertFalse(da["allowed"], da)
            self.assertEqual(da["reason_code"], "EXPLICIT_DENY")
            self.assertTrue(db["allowed"], db)

            # (b) Explicit ALLOW on om-inst-b via TEAM:grp-shared; revoke membership on om-inst-a -> om-inst-b MUST stay ALLOWED
            self.svc.sp21.pdp.remove_policy_rule("POL-F109-DENY-A")
            self.svc.sp21.pdp.add_policy_rule(
                policy_id="POL-F109-ALLOW-B", policy_name="Cho phép tại inst-b",
                subject_type="TEAM", subject_id="grp-shared",
                resource_scope_type="asset_id", resource_scope_id="om-inst-b:table:t-b",
                ew_actions=["view_asset"], effect="ALLOW", require_explicit_allow=True, om_instance="om-inst-b",
            )
            self.svc.sp21.pdp.add_policy_rule(
                policy_id="POL-F109-ALLOW-A", policy_name="Cho phép tại inst-a",
                subject_type="TEAM", subject_id="grp-shared",
                resource_scope_type="asset_id", resource_scope_id="om-inst-a:table:t-a",
                ew_actions=["view_asset"], effect="ALLOW", require_explicit_allow=True, om_instance="om-inst-a",
            )
            # Remove u-shared from grp-shared ONLY in om-inst-a
            st_a["users"][0]["teams"] = []
            self.assertEqual(self.svc.sp21.catalog.sync_from_adapter(ada, om_instance="om-inst-a", mode="incremental", now_ms=self.clock.now_ms() + 1000)["status"], "PUBLISHED")
            da2 = self.svc.sp21.pdp.evaluate(subj, asset_id="om-inst-a:table:t-a", action="view_asset")
            db2 = self.svc.sp21.pdp.evaluate(subj, asset_id="om-inst-b:table:t-b", action="view_asset")
            self.assertFalse(da2["allowed"], f"om-inst-a should deny after team revocation: {da2}")
            self.assertTrue(db2["allowed"], f"om-inst-b must NOT be affected by om-inst-a revocation: {db2}")

            # (c) Expiring om-inst-a snapshot MUST NOT expire om-inst-b
            self.svc.sp21.pdp.set_policy_snapshot_expiry(self.clock.now_ms() + 5_000, om_instance="om-inst-a")
            self.svc.sp21.pdp.set_policy_snapshot_expiry(self.clock.now_ms() + 3_600_000, om_instance="om-inst-b")
            later_ms = self.clock.now_ms() + 60_000
            da3 = self.svc.sp21.pdp.evaluate(subj, asset_id="om-inst-a:table:t-a", action="view_asset", context={"now_ms": later_ms})
            db3 = self.svc.sp21.pdp.evaluate(subj, asset_id="om-inst-b:table:t-b", action="view_asset", context={"now_ms": later_ms})
            self.assertFalse(da3["allowed"], da3)
            self.assertEqual(da3["reason_code"], "POLICY_SNAPSHOT_EXPIRED")
            self.assertTrue(db3["allowed"], db3)
        finally:
            ha.shutdown(); ha.server_close(); tha.join(timeout=5)
            hb.shutdown(); hb.server_close(); thb.join(timeout=5)

    # ------------------------------------------------------------------
    # F-110: Migration 008 SQL + Python helper preserve ALL legacy SP-21 links & history
    # ------------------------------------------------------------------
    def test_f110_migration_008_and_helper_preserve_legacy_sp21_links_and_history(self):
        legacy_id = "table:leg-1"
        canon_id = "om-leg:table:leg-1"
        fqn = "leg_svc.dwh.public.orders"
        now_s = self.clock.now().isoformat()
        obs_day = self.clock.now().date().isoformat()
        with self.svc._lock:
            self.svc.con.execute(
                "INSERT INTO sp21_om_asset_catalog("
                "asset_id,om_instance,om_entity_id,om_entity_type,fqn,previous_fqns_json,name,"
                "domains_json,primary_domain,domain_status,snapshot_id,source,created_at,updated_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (legacy_id, "om-leg", "leg-1", "table", fqn, "[]", "orders",
                 json.dumps([{"id": "banking", "name": "banking"}]), "banking", "DIRECT",
                 "SNAP-LEG", "OPENMETADATA_REST", now_s, now_s),
            )
            self.svc.con.execute(
                "INSERT INTO spm05_monitor("
                "monitor_id,alert_code,dq_code,name_vi,asset_fqn,asset_id,domain,detector,mode,tier,"
                "config_json,version,history_json,created_by,updated_at"
                ") VALUES('MON-LEG-1','LW01','LW01','Legacy Mon',?,?,'banking','rule_based','ACTIVE',1,?,1,'[]','usr_admin_sys',?)",
                (fqn, legacy_id, json.dumps({"conn_id": "CONN-LEG-1", "metric": "null_rate", "dq_code": "LW01"}), now_s),
            )
            self.svc.con.execute(
                "INSERT INTO spm05_incident("
                "incident_id,title,description_vi,asset_fqn,asset_name,asset_id,domain,dq_code,dq_dimension,"
                "monitor_id,metric,priority,severity,tier,incident_status,assignment_status,approval_status,"
                "notification_status,recovery_status,om_sync_status,is_root,detection_method,detection_type,"
                "confidence,provenance,detected_at,sla_deadline_at,sla_minutes_left,overdue,"
                "original_evidence_json,downstream_json,verified_downstreams_json,root_causes_json,"
                "version,escalation_history_json,occurrences_json"
                ") VALUES('INC-LEG-1','Legacy Inc','Legacy',?,'orders',?,'banking','LW01','completeness',"
                "'MON-LEG-1','null_rate','P1','HIGH',1,'NEW','UNASSIGNED','NONE','QUEUED','STILL_FAILING','PENDING',1,"
                "'rule_based','anomaly','HIGH','TEST',?,?,30,0,'{}','[]','[]','[]',1,'[]','[]')",
                (fqn, legacy_id, now_s, now_s),
            )
            self.svc.con.execute(
                "INSERT INTO spm05_plan("
                "plan_id,incident_id,title,summary,asset_fqn,asset_id,domain,risk_level,steps_json,"
                "evidence_refs_json,success_criteria,rollback_plan,proposer_id,state,created_at,updated_at"
                ") VALUES('PLN-LEG-1','INC-LEG-1','Legacy Plan','Summary',?,?,'banking','LOW','[]','[]','Pass','Rollback','usr_admin_sys','DRAFT',?,?)",
                (fqn, legacy_id, now_s, now_s),
            )
            self.svc.con.execute(
                "INSERT INTO sp21_om_policy_rule("
                "rule_id,policy_version,policy_id,policy_name,source_type,subject_type,subject_id,"
                "grant_origin,grant_via_json,resource_type,resource_scope_type,resource_scope_id,"
                "om_operations_json,ew_actions_json,effect,condition_expr,condition_supported,expires_at_ms,synced_at_ms,active"
                ") VALUES('RULE-LEG-1','sp21-v1','POL-LEG-1','Legacy Policy','SIMULATED_OFFLINE','USER','usr_de_bank',"
                "'DIRECT','[]','all','asset_id',?,'[\"ViewBasic\"]','[\"view_asset\"]','ALLOW','',1,NULL,1000,1)",
                (legacy_id,),
            )
            self.svc.con.execute(
                "INSERT INTO sp07_scheduler_run("
                "run_id,trigger_type,monitor_id,observed_for,idempotency_key,status,details_json,started_at,finished_at"
                ") VALUES('RUN-LEG-1','manual','MON-LEG-1',?,'IDEM-LEG-1','PASS',?,?,?)",
                (obs_day, json.dumps({"collected": {"ok": True, "observed_value": 0.02, "dq_code": "LW01"}}), now_s, now_s),
            )
            self.svc.con.commit()

        # Simulate SQL 008_up running ONLY on sp21_om_asset_catalog first (initdb/upgrade gap scenario!)
        with self.svc._lock:
            self.svc.con.execute(
                "INSERT INTO sp21_asset_id_migration_map(new_asset_id,old_asset_id,om_instance,om_entity_type,om_entity_id,migrated_at) "
                "VALUES(?,?,?,?,?,?)",
                (canon_id, legacy_id, "om-leg", "table", "leg-1", now_s),
            )
            self.svc.con.execute("UPDATE sp21_om_asset_catalog SET asset_id=? WHERE asset_id=?", (canon_id, legacy_id))
            self.svc.con.commit()

        # (a) Python helper MUST reconcile ALL remaining operational tables (monitor, incident, plan, policy_rule)
        mig = self.svc.sp21.migrate_legacy_asset_ids()
        self.assertGreaterEqual(mig.get("reconciled_refs", 0) + mig.get("migrated_count", 0), 1, mig)
        self.assertEqual(self.svc.con.execute("SELECT asset_id FROM spm05_monitor WHERE monitor_id='MON-LEG-1'").fetchone()["asset_id"], canon_id)
        self.assertEqual(self.svc.con.execute("SELECT asset_id FROM spm05_incident WHERE incident_id='INC-LEG-1'").fetchone()["asset_id"], canon_id)
        self.assertEqual(self.svc.con.execute("SELECT asset_id FROM spm05_plan WHERE plan_id='PLN-LEG-1'").fetchone()["asset_id"], canon_id)
        self.assertEqual(self.svc.con.execute("SELECT resource_scope_id FROM sp21_om_policy_rule WHERE rule_id='RULE-LEG-1'").fetchone()["resource_scope_id"], canon_id)
        det = self.svc.get_asset_detail("sess-admin-sys", canon_id)
        self.assertEqual(det["status_code"], 200, det)
        self.assertEqual([m["monitor_id"] for m in det["monitors"]], ["MON-LEG-1"])
        self.assertEqual([i["incident_id"] for i in det["incidents"]], ["INC-LEG-1"])
        self.assertEqual(len(det["history_90d"]), 1)

        # (b) Idempotent re-run
        mig2 = self.svc.sp21.migrate_legacy_asset_ids()
        self.assertEqual(mig2["migrated_count"], 0)

        # (c) DOWN restores ALL 5 tables cleanly
        rbk = self.svc.sp21.rollback_canonical_asset_ids()
        self.assertGreaterEqual(rbk["restored_count"], 1)
        self.assertEqual(self.svc.con.execute("SELECT asset_id FROM spm05_monitor WHERE monitor_id='MON-LEG-1'").fetchone()["asset_id"], legacy_id)
        self.assertEqual(self.svc.con.execute("SELECT asset_id FROM spm05_incident WHERE incident_id='INC-LEG-1'").fetchone()["asset_id"], legacy_id)
        self.assertEqual(self.svc.con.execute("SELECT asset_id FROM spm05_plan WHERE plan_id='PLN-LEG-1'").fetchone()["asset_id"], legacy_id)
        self.assertEqual(self.svc.con.execute("SELECT resource_scope_id FROM sp21_om_policy_rule WHERE rule_id='RULE-LEG-1'").fetchone()["resource_scope_id"], legacy_id)
        det_old = self.svc.get_asset_detail("sess-admin-sys", legacy_id)
        self.assertEqual(det_old["status_code"], 200)
        self.assertEqual(len(det_old["history_90d"]), 1)

        # (d) UP again restores ALL 5 tables cleanly
        mig3 = self.svc.sp21.migrate_legacy_asset_ids()
        self.assertGreaterEqual(mig3["migrated_count"], 1)
        self.assertEqual(self.svc.con.execute("SELECT asset_id FROM spm05_plan WHERE plan_id='PLN-LEG-1'").fetchone()["asset_id"], canon_id)
        self.assertEqual(self.svc.con.execute("SELECT resource_scope_id FROM sp21_om_policy_rule WHERE rule_id='RULE-LEG-1'").fetchone()["resource_scope_id"], canon_id)

    # ------------------------------------------------------------------
    # F-111: Disappeared user (full), deleted, inactive, delta safety & expired ALLOW rules
    # ------------------------------------------------------------------
    def test_f111_user_disappearance_inactive_deleted_incremental_delta_and_expired_rules(self):
        # Register active demo sessions for u-stay & u-gone mapped via IAM directory
        for uid, sid in (("u-stay", "sess-u-stay"), ("u-gone", "sess-u-gone")):
            self.svc.iam.users_by_id[uid] = {
                "user_id": uid, "om_id": uid, "display_name": uid,
                "role": "Data Engineer", "active": True, "teams": [],
                "domains": ["banking"], "session_id": sid, "source": "OM_SIM",
            }
            self.svc.iam.users_by_session[sid] = self.svc.iam.users_by_id[uid]

        st = {
            "om_version": "2.1.0",
            "teams": [{"id": "grp-a", "name": "grp_a", "teamType": "Group", "parents": [], "defaultRoles": [{"name": "DataEngineer"}]}],
            "users": [
                {"id": "u-stay", "name": "u_stay", "email": "stay@corp.local", "isActive": True, "teams": [{"id": "grp-a"}], "domains": [{"name": "banking"}]},
                {"id": "u-gone", "name": "u_gone", "email": "gone@corp.local", "isActive": True, "teams": [{"id": "grp-a"}], "domains": [{"name": "banking"}]},
            ],
            "tables": [{"id": "t-111", "name": "t111", "fullyQualifiedName": "s111.d.sc.t111", "domains": [{"name": "banking"}], "owners": []}],
        }
        httpd, th = _build_loopback_om(st)
        s_httpd, s_th, base = self._start_http()
        try:
            ad = om_adapter.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{httpd.server_port}", jwt_token="tok-111")
            self.assertEqual(self.svc.sp21.catalog.sync_from_adapter(ad, om_instance="om-111", mode="full", now_ms=self.clock.now_ms())["status"], "PUBLISHED")
            aid = "om-111:table:t-111"

            # Both active sessions can view t-111
            self.assertEqual(_http(base, "GET", f"/api/v2/assets/{urllib.parse.quote(aid, safe='')}", token="sess-u-stay")[0], 200)
            self.assertEqual(_http(base, "GET", f"/api/v2/assets/{urllib.parse.quote(aid, safe='')}", token="sess-u-gone")[0], 200)

            # Incremental delta containing ONLY u-gone (isActive=False) MUST NOT delete/revoke omitted u-stay!
            st["users"] = [
                {"id": "u-gone", "name": "u_gone", "email": "gone@corp.local", "isActive": False, "teams": [{"id": "grp-a"}], "domains": [{"name": "banking"}]},
            ]
            self.assertEqual(self.svc.sp21.catalog.sync_from_adapter(ad, om_instance="om-111", mode="incremental", now_ms=self.clock.now_ms() + 1000)["status"], "PUBLISHED")
            self.assertEqual(_http(base, "GET", f"/api/v2/assets/{urllib.parse.quote(aid, safe='')}", token="sess-u-stay")[0], 200)
            c_gone, b_gone = _http(base, "GET", f"/api/v2/assets/{urllib.parse.quote(aid, safe='')}", token="sess-u-gone")
            self.assertEqual(c_gone, 403, b_gone)
            self.assertEqual(b_gone.get("error_code"), "PRINCIPAL_INACTIVE_OR_REVOKED")

            # Full snapshot omitting u-stay MUST mark tombstone & immediately reject active session!
            st["users"] = [
                {"id": "u-gone", "name": "u_gone", "email": "gone@corp.local", "isActive": True, "deleted": True, "teams": [], "domains": [{"name": "banking"}]},
            ]
            self.assertEqual(self.svc.sp21.catalog.sync_from_adapter(ad, om_instance="om-111", mode="full", now_ms=self.clock.now_ms() + 2000)["status"], "PUBLISHED")
            c_stay, b_stay = _http(base, "GET", f"/api/v2/assets/{urllib.parse.quote(aid, safe='')}", token="sess-u-stay")
            self.assertEqual(c_stay, 403, b_stay)
            self.assertEqual(b_stay.get("error_code"), "PRINCIPAL_INACTIVE_OR_REVOKED")
            c_del, b_del = _http(base, "GET", f"/api/v2/assets/{urllib.parse.quote(aid, safe='')}", token="sess-u-gone")
            self.assertEqual(c_del, 403, b_del)
            self.assertEqual(b_del.get("error_code"), "PRINCIPAL_INACTIVE_OR_REVOKED")

            # Expired ALLOW rule with require_explicit_allow=True MUST deny (never fall through to domain scope!)
            self.svc.sp21.pdp.add_policy_rule(
                policy_id="POL-F111-EXP", policy_name="Expired Allow",
                subject_type="USER", subject_id="usr_de_bank",
                resource_scope_type="asset_id", resource_scope_id=aid,
                ew_actions=["view_asset"], effect="ALLOW", require_explicit_allow=True,
                expires_at_ms=self.clock.now_ms() - 1000, om_instance="om-111",
            )
            de_user = self.svc.iam.resolve_session("sess-de-bank")
            d_exp = self.svc.sp21.pdp.evaluate(de_user, asset_id=aid, action="view_asset", context={"now_ms": self.clock.now_ms()})
            self.assertFalse(d_exp["allowed"], d_exp)
            self.assertIn(d_exp["reason_code"], ("PERMISSION_EXPIRED", "DEFAULT_DENY"))
        finally:
            s_httpd.shutdown(); s_httpd.server_close(); s_th.join(timeout=5)
            httpd.shutdown(); httpd.server_close(); th.join(timeout=5)

    # ------------------------------------------------------------------
    # F-112: Same FQN + same entity ID across 2 OM instances -> 409 AMBIGUOUS_ASSET_FQN
    # ------------------------------------------------------------------
    def test_f112_ambiguous_fqn_and_entity_id_across_two_instances_rejected_everywhere(self):
        dup_fqn = "corp.dwh.public.payments"
        dup_uuid = "dup-uuid-999"
        st_x = {
            "om_version": "2.1.0",
            "tables": [{"id": dup_uuid, "name": "payments", "fullyQualifiedName": dup_fqn, "domains": [{"name": "banking"}], "owners": []}],
        }
        st_y = {
            "om_version": "2.1.0",
            "tables": [{"id": dup_uuid, "name": "payments", "fullyQualifiedName": dup_fqn, "domains": [{"name": "banking"}], "owners": []}],
        }
        hx, thx = _build_loopback_om(st_x)
        hy, thy = _build_loopback_om(st_y)
        s_httpd, s_th, base = self._start_http()
        try:
            adx = om_adapter.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{hx.server_port}", jwt_token="tok-x")
            ady = om_adapter.OpenMetadataAdapter(base_url=f"http://127.0.0.1:{hy.server_port}", jwt_token="tok-y")
            self.assertEqual(self.svc.sp21.catalog.sync_from_adapter(adx, om_instance="om-inst-x", mode="full")["status"], "PUBLISHED")
            self.assertEqual(self.svc.sp21.catalog.sync_from_adapter(ady, om_instance="om-inst-y", mode="full")["status"], "PUBLISHED")
            aid_x = "om-inst-x:table:dup-uuid-999"
            aid_y = "om-inst-y:table:dup-uuid-999"

            # Bare FQN MUST return HTTP 409 AMBIGUOUS_ASSET_FQN everywhere
            c_det, b_det = _http(base, "GET", f"/api/v2/assets/{urllib.parse.quote(dup_fqn, safe='')}", token="sess-admin-sys")
            self.assertEqual(c_det, 409, b_det)
            self.assertEqual(b_det.get("error_code"), "AMBIGUOUS_ASSET_FQN")
            self.assertEqual(set(b_det.get("candidates") or []), {aid_x, aid_y})

            c_dl, b_dl = _http(base, "GET", f"/api/v2/deeplink/resolve?asset_fqn={urllib.parse.quote(dup_fqn, safe='')}", token="sess-admin-sys")
            self.assertEqual(c_dl, 409, b_dl)
            self.assertEqual(b_dl.get("error_code"), "AMBIGUOUS_ASSET_FQN")

            c_exp, b_exp = _http(base, "POST", "/api/v2/governance/permission-check", token="sess-admin-sys",
                                 body={"target_user_id": "usr_admin_sys", "asset_fqn": dup_fqn, "action": "view_asset"})
            self.assertEqual(c_exp, 409, b_exp)
            self.assertEqual(b_exp.get("error_code"), "AMBIGUOUS_ASSET_FQN")

            real_tpl = self.svc.catalog_doc["templates"][0]
            real_code = real_tpl["alert_code"]
            real_metrics = list(real_tpl.get("required_metrics") or ["row_count"])

            c_prv, b_prv = _http(base, "POST", "/api/v2/monitors/preview", token="sess-admin-sys",
                                 body={"asset_fqn": dup_fqn, "alert_code": real_code, "available_metrics": real_metrics})
            self.assertEqual(c_prv, 409, b_prv)
            self.assertEqual(b_prv.get("error_code"), "AMBIGUOUS_ASSET_FQN")

            c_mon, b_mon = _http(base, "POST", "/api/v2/monitors", token="sess-admin-sys",
                                 body={"asset_fqn": dup_fqn, "alert_code": real_code, "available_metrics": real_metrics, "mode": "SHADOW"})
            self.assertEqual(c_mon, 409, b_mon)
            self.assertEqual(b_mon.get("error_code"), "AMBIGUOUS_ASSET_FQN")

            # Disambiguated canonical asset_id & om_instance MUST succeed
            c_ok_x, b_ok_x = _http(base, "GET", f"/api/v2/assets/{urllib.parse.quote(aid_x, safe='')}", token="sess-admin-sys")
            self.assertEqual(c_ok_x, 200, b_ok_x)
            self.assertEqual(b_ok_x["asset"]["asset_id"], aid_x)

            c_dl_y, b_dl_y = _http(base, "GET", f"/api/v2/deeplink/resolve?asset_fqn={urllib.parse.quote(dup_fqn, safe='')}&om_instance=om-inst-y", token="sess-admin-sys")
            self.assertEqual(c_dl_y, 200, b_dl_y)
            self.assertEqual(b_dl_y.get("asset_id"), aid_y)

            # Monitor created on aid_x MUST NOT appear on aid_y
            c_mx, b_mx = _http(base, "POST", "/api/v2/monitors", token="sess-admin-sys",
                               body={"asset_id": aid_x, "asset_fqn": dup_fqn, "alert_code": real_code, "available_metrics": real_metrics, "mode": "SHADOW"})
            self.assertEqual(c_mx, 201, b_mx)
            det_x = self.svc.get_asset_detail("sess-admin-sys", aid_x)
            det_y = self.svc.get_asset_detail("sess-admin-sys", aid_y)
            self.assertEqual(len(det_x["monitors"]), 1)
            self.assertEqual(len(det_y["monitors"]), 0)

            # filter_lineage_graph MUST exclude ambiguous bare FQN without om_instance
            adm = self.svc.iam.resolve_session("sess-admin-sys")
            nodes_amb, _ = self.svc.sp21.pdp.filter_lineage_graph(adm, [dup_fqn], [])
            nodes_x, _ = self.svc.sp21.pdp.filter_lineage_graph(adm, [dup_fqn], [], om_instance="om-inst-x")
            self.assertEqual(nodes_amb, [])
            self.assertEqual(nodes_x, [dup_fqn])
        finally:
            s_httpd.shutdown(); s_httpd.server_close(); s_th.join(timeout=5)
            hx.shutdown(); hx.server_close(); thx.join(timeout=5)
            hy.shutdown(); hy.server_close(); thy.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
