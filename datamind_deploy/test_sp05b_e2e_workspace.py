"""SP-05B End-to-End Tests cho Agent 5: EW Engine thật -> Outbox -> Fake OM -> Workspace HTTP API -> Dynamic UI.

Chứng minh:
1. EW Engine thật tự phát hiện lỗi cho tối thiểu 4 tình huống (null_rate gốc, trễ batch, duplicate key, lan truyền lineage).
2. Toàn bộ chuỗi: Real Engine -> Incident thật -> Outbox -> Fake OM -> Task -> Assignment -> AI Advisor -> Real Re-measure -> Manual Close.
3. Chặn đóng sai điều kiện (HTTP 400), chặn giao việc sai quyền (HTTP 403), chặn truy cập ngoài phạm vi/thu hồi/owner-only (HTTP 403).
4. Giao diện động không mã hóa cứng Minh, Lan, orders hay EW-241 và tuân thủ quy tắc an toàn UI (R-08..R-13).
"""
import json
import re
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "datamind_deploy"))

import om_e2e_service
import om_workspace_server


class SP05BRealEngineE2ETests(unittest.TestCase):
    def setUp(self):
        self.svc = om_e2e_service.OfflineWorkspaceService()
        self.httpd = om_workspace_server.create_server(host="127.0.0.1", port=0, service=self.svc)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        self.svc.close()

    def _req(self, method, path, session_id=None, body=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        headers = {"Accept": "application/json"}
        if session_id:
            headers["Authorization"] = f"Bearer {session_id}"
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, (json.loads(raw) if raw.startswith("{") else raw)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            return exc.code, json.loads(raw)

    def test_01_real_ew_engine_detected_all_4_scenarios_including_lineage_children(self):
        # Xác nhận EW Engine thật tự phát hiện các kết quả FAIL và sinh incident + tương quan parent_id thật
        roots = self.svc.engine.con.execute(
            "SELECT * FROM incident WHERE parent_id IS NULL ORDER BY id"
        ).fetchall()
        children = self.svc.engine.con.execute(
            "SELECT * FROM incident WHERE parent_id IS NOT NULL ORDER BY id"
        ).fetchall()
        self.assertGreaterEqual(len(roots), 4, "EW Engine thật phải mở tối thiểu 4 sự cố gốc (NULL, delay, dup, lineage)")
        self.assertGreaterEqual(len(children), 2, "EW Engine thật phải tương quan sự cố con theo lineage (stg & mart)")

        metrics_detected = {
            m["metric"] for m in self.svc.incident_meta.values()
        }
        self.assertTrue(
            {"null_rate", "hours_since_last_load", "duplicate_count", "job_status"}.issubset(metrics_detected)
        )

    def test_02_full_http_operator_flow_from_claim_to_remeasure_to_manual_close(self):
        op_sess = "sess-usr-op-01"
        code, ws = self._req("GET", "/api/v1/workspace", session_id=op_sess)
        self.assertEqual(code, 200)
        self.assertGreaterEqual(len(ws["incidents"]), 4)

        # Chọn sự cố null_rate thật
        target = next(i for i in ws["incidents"] if i["metric"] == "null_rate")
        key = target["correlation_key"]

        # 1. Nhận việc & giao lại cho Data Steward hợp lệ
        c_claim, r_claim = self._req(
            "POST", f"/api/v1/incidents/{key}/assign", session_id=op_sess,
            body={"assignee_id": "usr-op-01", "assignee_type": "user"},
        )
        self.assertEqual(c_claim, 200)
        self.assertEqual(r_claim["task"]["assignee_id"], "usr-op-01")

        # 2. Thử giao việc cho người ngoài phạm vi (usr-aud-03) -> phải bị chặn HTTP 403!
        c_bad_asgn, _ = self._req(
            "POST", f"/api/v1/incidents/{key}/assign", session_id=op_sess,
            body={"assignee_id": "usr-aud-03", "assignee_type": "user"},
        )
        self.assertEqual(c_bad_asgn, 403)

        # 3. Yêu cầu AI chỉ đọc (có LLM và mô phỏng mất LLM)
        c_ai, r_ai = self._req("POST", f"/api/v1/incidents/{key}/ai-diagnose", session_id=op_sess, body={"simulate_llm_outage": False})
        self.assertEqual(c_ai, 200)
        self.assertTrue(r_ai["advice"]["read_only"])
        self.assertFalse(r_ai["advice"]["sql_executed"])
        self.assertTrue(r_ai["advice"]["threshold_breached"], "Khi EW Engine vừa báo FAIL null_rate 7.3%, threshold_breached phải là True")

        c_ai_off, r_ai_off = self._req("POST", f"/api/v1/incidents/{key}/ai-diagnose", session_id=op_sess, body={"simulate_llm_outage": True})
        self.assertEqual(c_ai_off, 200)
        self.assertFalse(r_ai_off["advice"]["llm_available"])
        self.assertGreaterEqual(len(r_ai_off["advice"]["facts"]), 1)

        # 4. Thử đóng TRƯỚC KHI đo lại -> backend từ chối HTTP 400!
        c_early, _ = self._req(
            "POST", f"/api/v1/incidents/{key}/close", session_id=op_sess,
            body={"verification_note": "Đóng sớm", "verified_downstream_ids": []},
        )
        self.assertEqual(c_early, 400)

        # 5. SP-05C (F-20): Khắc phục nguồn giả lập rồi đo lại trên EW Engine thật -> PASS -> OM Success (chưa tự đóng theo Q-59)
        self.svc.set_source_scenario(target["asset_id"], target["metric"], target["period"], "fully_fixed_pass")
        c_rem, r_rem = self._req("POST", f"/api/v1/incidents/{key}/remeasure", session_id=op_sess, body={})
        self.assertEqual(c_rem, 200)
        self.assertEqual(r_rem["engine_result"]["status"], "PASS")
        self.assertEqual(r_rem["incident"]["latest_result_status"], "Success")
        self.assertNotEqual(r_rem["incident"]["status"], "Resolved")

        # 6. Thử đóng khi chưa xác minh đủ downstream -> backend từ chối HTTP 400!
        c_miss_dn, _ = self._req(
            "POST", f"/api/v1/incidents/{key}/close", session_id=op_sess,
            body={"verification_note": "Chưa đủ downstream", "verified_downstream_ids": []},
        )
        self.assertEqual(c_miss_dn, 400)

        # 7. Xác minh đủ downstream và đóng thủ công -> 200 Resolved trên cả Fake OM lẫn EW Engine thật!
        _, det = self._req("GET", f"/api/v1/incidents/{key}", session_id=op_sess)
        all_dn_ids = [d["id"] for d in det["lineage_impacts"]]
        c_ok, r_ok = self._req(
            "POST", f"/api/v1/incidents/{key}/close", session_id=op_sess,
            body={"verification_note": "Đã xác minh đủ downstream và EW PASS", "verified_downstream_ids": all_dn_ids},
        )
        self.assertEqual(c_ok, 200)
        self.assertEqual(r_ok["incident"]["status"], "Resolved")

        ew_row = self.svc.engine.con.execute(
            "SELECT status FROM incident WHERE id = ?",
            (self.svc.incident_meta[key]["ew_incident_id"],),
        ).fetchone()
        self.assertEqual(ew_row["status"], "đã xử lý")

        # 8. Kiểm tra Audit Timeline có ghi nhận đầy đủ
        c_aud, r_aud = self._req("GET", "/api/v1/audit", session_id=op_sess)
        self.assertEqual(c_aud, 200)
        actions = {a["action"] for a in r_aud["governance_audit"]}
        self.assertTrue({"claim_incident", "request_ai_advice", "trigger_remeasure", "manual_close_incident"}.issubset(actions))

    def test_03_out_of_scope_revoked_and_owner_only_receive_403(self):
        # Không có phiên -> 401
        c_unauth, _ = self._req("GET", "/api/v1/workspace")
        self.assertEqual(c_unauth, 401)

        first_key = next(iter(self.svc.incident_meta.keys()))
        for bad_sess in ("sess-usr-aud-03", "sess-usr-rev-04", "sess-usr-own-05"):
            c_ws, ws = self._req("GET", "/api/v1/workspace", session_id=bad_sess)
            self.assertEqual(c_ws, 200)
            self.assertEqual(ws["incidents"], [], f"{bad_sess} không được nhìn thấy sự cố DWH")
            c_det, _ = self._req("GET", f"/api/v1/incidents/{first_key}?direct=1", session_id=bad_sess)
            self.assertEqual(c_det, 403, f"{bad_sess} phải nhận HTTP 403 khi mở trực tiếp URL")

    def test_04_dynamic_ui_has_no_hardcoded_demo_entities_and_follows_ui_rules(self):
        code, html = self._req("GET", "/")
        self.assertEqual(code, 200)
        # Không mã hóa cứng Minh, Lan, orders hoặc EW-241 trong giao diện động
        for forbidden in ("Minh", "Lan", "svc.db.sales.orders", "EW-241"):
            self.assertNotIn(forbidden, html, f"UI động không được hardcode '{forbidden}'")
        # Có đủ 9 màn hình bắt buộc
        for view_id in (
            "my_tasks",
            "team_queue",
            "incident_detail",
            "evidence_history",
            "lineage_impact",
            "ai_diagnostic",
            "assignment",
            "verification_closure",
            "audit_timeline",
        ):
            self.assertIn(f'data-view="{view_id}"', html)
        # Tuân thủ AGENTS.md R-08..R-13: không CDN, không inline onclick/style, có esc() và <th scope="col">
        self.assertNotRegex(html, r'<(?:script|link)[^>]+https?://')
        self.assertNotRegex(html, r'\bonclick\s*=')
        self.assertNotRegex(html, r'\bstyle\s*=')
        self.assertIn("function esc(", html)
        self.assertIn('<th scope="col">', html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
