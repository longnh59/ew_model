"""Kiểm thử SP-M05 (Agent 8): Kiểm chứng xuyên suốt toàn bộ 30 hành trình người dùng (J01..J30),
persistence qua restart server, xung đột 409, phân quyền RBAC 403, và an toàn giao diện (R-08..R-13).
"""
import json
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import om_spm05_service as svc_mod
import om_workspace_server as srv_mod


class TestSPM05All30Journeys(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "spm05_test.db")
        self.svc = svc_mod.SPM05OperatorService(db_path=self.db_path)
        self.httpd = srv_mod.create_server(host="127.0.0.1", port=0, ui_mode="spm05", spm05_service=self.svc)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        self.svc.close()
        self.tmp.cleanup()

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
            with urllib.request.urlopen(req, timeout=8) as resp:
                raw = resp.read().decode("utf-8")
                ctype = resp.headers.get("Content-Type", "")
                return resp.status, (json.loads(raw) if "application/json" in ctype else raw)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            try:
                return exc.code, json.loads(raw)
            except ValueError:
                return exc.code, raw

    def test_01_j01_to_j08_engineer_workspace_investigations_claim_and_transfers(self):
        # J01: Engineer xem công việc cá nhân & thấy P1 ngay trên đầu
        c, ws = self._req("GET", "/api/v2/my-workspace?scope=all", "sess-de-bank")
        self.assertEqual(c, 200)
        self.assertGreaterEqual(ws["kpis"]["urgent_p1"], 1)
        self.assertEqual(ws["items"][0]["priority"], "P1")

        # J02 & J03: Mở & tiếp nhận INC-001 (Batch 126M dòng trễ SLA, ENGINE_GENERATED)
        c_d1, d1 = self._req("GET", "/api/v2/incidents/INC-001", "sess-de-bank")
        self.assertEqual(c_d1, 200)
        self.assertEqual(d1["incident"]["provenance"], "ENGINE_GENERATED")
        self.assertIn("126 triệu", d1["incident"]["title"])
        c_cl, r_cl = self._req("POST", "/api/v2/incidents/INC-001/assign", "sess-de-bank",
                               {"assignee_id": "usr_de_bank", "assignee_type": "user", "expected_version": d1["incident"]["version"]})
        self.assertEqual(c_cl, 200)
        self.assertEqual(r_cl["incident"]["incident_status"], "ACKNOWLEDGED")

        # J04: Điều tra mất dữ liệu tỉnh Lào Cai (INC-002)
        c_d2, d2 = self._req("GET", "/api/v2/incidents/INC-002", "sess-ops-core")
        self.assertEqual(c_d2, 200)
        self.assertIn("Lào Cai", d2["incident"]["title"])
        self.assertEqual(d2["incident"]["provenance"], "ENGINE_GENERATED")

        # J05: Điều tra tỷ lệ NULL tăng 7.3% (INC-003)
        c_d3, d3 = self._req("GET", "/api/v2/incidents/INC-003", "sess-de-bank")
        self.assertEqual(c_d3, 200)
        self.assertAlmostEqual(d3["incident"]["observed_value"], 0.073, places=3)

        # J06: Xem bảng nguồn ảnh hưởng nhiều dashboard (INC-009)
        c_d9, d9 = self._req("GET", "/api/v2/incidents/INC-009", "sess-de-bank")
        self.assertEqual(c_d9, 200)
        self.assertGreaterEqual(len(d9["incident"]["downstreams"]), 4)

        # J07: Giao việc cho người khác trong phạm vi (usr_own_bank)
        c_asg, r_asg = self._req("POST", "/api/v2/incidents/INC-001/assign", "sess-de-bank",
                                 {"assignee_id": "usr_own_bank", "assignee_type": "user", "expected_version": r_cl["incident"]["version"]})
        self.assertEqual(c_asg, 200)
        self.assertEqual(r_asg["incident"]["assignee_id"], "usr_own_bank")

        # J08: Ops chuyển giao giữa 2 team hợp lệ
        c_tr, r_tr = self._req("POST", "/api/v2/incidents/INC-001/assign", "sess-ops-core",
                               {"assignee_id": "team_finance", "assignee_type": "team", "expected_version": r_asg["incident"]["version"]})
        self.assertEqual(c_tr, 200)
        self.assertEqual(r_tr["incident"]["team_id"], "team_finance")

    def test_02_j09_to_j16_ai_fallback_hitl_approval_remeasure_and_close(self):
        # J09 (SP-12A): Chưa cấu hình AI cá nhân -> trả 412 AI_NOT_CONFIGURED (KHÔNG sinh câu trả lời 11 phần giả!),
        # đồng thời Bằng chứng hệ thống Engine vẫn xem được riêng tại /system-evidence (không gắn nhãn AI)
        c_ai, r_ai = self._req("POST", "/api/v2/incidents/INC-003/ai-diagnose", "sess-de-bank",
                               {"prompt_text": "Giải thích sự cố này"})
        self.assertEqual(c_ai, 412)
        self.assertEqual(r_ai["error_code"], "AI_NOT_CONFIGURED")
        c_se, r_se = self._req("GET", "/api/v2/incidents/INC-003/system-evidence", "sess-de-bank")
        self.assertEqual(c_se, 200)
        self.assertFalse(r_se["is_ai_generated"])
        self.assertGreaterEqual(len(r_se["observed_facts"]), 2)

        # J10 (SP-12A): Provider không khả dụng -> trả lỗi 503 PROVIDER_UNAVAILABLE tường minh (không fallback giả)
        c_off, r_off = self._req("POST", "/api/v2/incidents/INC-013/ai-diagnose", "sess-st-fin",
                                 {"prompt_text": "Kiểm tra lỗi provider", "simulate_unavailable": True})
        self.assertEqual(c_off, 503)
        self.assertEqual(r_off["error_code"], "PROVIDER_UNAVAILABLE")

        # J11 & J12: Engineer tạo kế hoạch (PROPOSED) rồi gửi duyệt (PENDING_APPROVAL), chặn tự duyệt (403)
        c_p1, r_p1 = self._req("POST", "/api/v2/incidents/INC-003/plans", "sess-de-bank", {
            "title": "Nạp bù cột so_dinh_danh sạch",
            "steps": ["1. Kiểm tra nguồn", "2. Nạp bù partition sạch"],
            "rollback_plan": "Khôi phục snapshot cũ",
            "submit_for_approval": False,
        })
        self.assertEqual(c_p1, 201)
        pid = r_p1["plan_id"]
        c_sub, r_sub = self._req("POST", f"/api/v2/plans/{pid}/transition", "sess-de-bank", {"action": "submit"})
        self.assertEqual(c_sub, 200)
        self.assertEqual(r_sub["state"], "PENDING_APPROVAL")
        # Chặn người lập tự duyệt
        c_self, _ = self._req("POST", f"/api/v2/plans/{pid}/transition", "sess-de-bank", {"action": "approve"})
        self.assertEqual(c_self, 403)

        # J13: Owner từ chối thiếu lý do -> 400; có lý do -> REJECTED
        c_rj0, _ = self._req("POST", f"/api/v2/plans/{pid}/transition", "sess-own-bank", {"action": "reject", "reason": ""})
        self.assertEqual(c_rj0, 400)
        c_rj1, r_rj1 = self._req("POST", f"/api/v2/plans/{pid}/transition", "sess-own-bank", {"action": "reject", "reason": "Thiếu đối chiếu tầng staging"})
        self.assertEqual(c_rj1, 200)
        self.assertEqual(r_rj1["state"], "REJECTED")

        # J14: Tạo kế hoạch mới -> Owner phê duyệt đúng quyền -> Engineer chạy thử Dry-Run (SIMULATED)
        c_p2, r_p2 = self._req("POST", "/api/v2/incidents/INC-003/plans", "sess-de-bank", {
            "title": "Nạp bù kèm đối chiếu staging",
            "steps": ["1. Đối chiếu staging", "2. Nạp lại sạch"],
            "rollback_plan": "Rollback snapshot",
            "submit_for_approval": True,
        })
        pid2 = r_p2["plan_id"]
        c_ap, r_ap = self._req("POST", f"/api/v2/plans/{pid2}/transition", "sess-own-bank", {"action": "approve", "reason": "Đạt yêu cầu"})
        self.assertEqual(c_ap, 200)
        self.assertEqual(r_ap["state"], "APPROVED")
        c_sim, r_sim = self._req("POST", f"/api/v2/plans/{pid2}/transition", "sess-de-bank", {"action": "simulate"})
        self.assertEqual(c_sim, 200)
        self.assertEqual(r_sim["state"], "SIMULATED")
        self.assertFalse(r_sim["simulation_result"]["source_mutated"])

        # J15: Đo lại khi nguồn vẫn lỗi -> FAIL, chặn đóng (400)
        c_rf, r_rf = self._req("POST", "/api/v2/incidents/INC-003/remeasure", "sess-de-bank", {})
        self.assertEqual(c_rf, 200)
        self.assertEqual(r_rf["remeasure_evidence"]["status"], "FAIL")
        c_cl_bad, _ = self._req("POST", "/api/v2/incidents/INC-003/close", "sess-de-bank",
                                {"close_reason": "đã sửa", "verification_note": "thử đóng sớm", "verified_downstreams": []})
        self.assertEqual(c_cl_bad, 400)

        # J16: Khắc phục nguồn giả lập -> đo lại PASS -> xác minh đủ downstream -> đóng thành công
        self._req("POST", "/api/v2/incidents/INC-003/source-state", "sess-de-bank", {"scenario": "fully_fixed_pass"})
        c_rp, r_rp = self._req("POST", "/api/v2/incidents/INC-003/remeasure", "sess-de-bank", {})
        self.assertEqual(c_rp, 200)
        self.assertEqual(r_rp["remeasure_evidence"]["status"], "PASS")
        all_dns = [d["fqn"] for d in r_rp["incident"]["downstreams"]]
        c_cl_ok, r_cl_ok = self._req("POST", "/api/v2/incidents/INC-003/close", "sess-de-bank", {
            "close_reason": "đã sửa",
            "verification_note": "Đã đo lại PASS và kiểm chứng đủ downstream",
            "verified_downstreams": all_dns,
        })
        self.assertEqual(c_cl_ok, 200)
        self.assertEqual(r_cl_ok["incident"]["incident_status"], "RESOLVED")

    def test_03_j17_to_j20_steward_wizard_manager_readonly_and_admin_governance(self):
        # J17: Steward tạo monitor mới từ 32 template -> mặc định SHADOW (J29: SHADOW không tạo notification)
        c_pv, pv = self._req("POST", "/api/v2/monitors/preview", "sess-st-fin", {
            "asset_fqn": "dwh.finance.raw_finance_t01",
            "alert_code": "DQ03-T01",
            "available_metrics": ["null_rate"],
        })
        self.assertEqual(c_pv, 200)
        self.assertTrue(pv["valid"])
        self.assertFalse(pv["dry_run_preview"]["would_emit_notification"])  # J29

        c_sv, sv = self._req("POST", "/api/v2/monitors", "sess-st-fin", {
            "asset_fqn": "dwh.finance.raw_finance_t01",
            "alert_code": "DQ03-T01",
            "name_vi": "Giám sát NULL tài chính mới",
            "available_metrics": ["null_rate"],
            "mode": "SHADOW",
        })
        self.assertEqual(c_sv, 201)
        self.assertEqual(sv["mode"], "SHADOW")

        # J18: Thiếu metric bắt buộc -> preview báo rõ missing_metrics & chặn ACTIVE
        c_pv2, pv2 = self._req("POST", "/api/v2/monitors/preview", "sess-st-fin", {
            "asset_fqn": "dwh.finance.raw_finance_t01",
            "alert_code": "DQ11-T01",
            "available_metrics": ["source_total"],
        })
        self.assertEqual(c_pv2, 200)
        self.assertFalse(pv2["valid"])
        self.assertIn("target_total", pv2["missing_metrics"])

        # J19: Manager xem báo cáo/governance OK 200 nhưng bị chặn 403 khi sửa cấu hình
        self.assertEqual(self._req("GET", "/api/v2/data-health", "sess-mgr-exec")[0], 200)
        self.assertEqual(self._req("GET", "/api/v2/governance", "sess-mgr-exec")[0], 200)
        self.assertEqual(self._req("POST", "/api/v2/monitors", "sess-mgr-exec", {"asset_fqn": "dwh.finance.raw_finance_t01", "alert_code": "DQ03-T01"})[0], 403)

        # J20: Admin kiểm tra audit, user/team mapping & trạng thái đồng bộ/outbox
        c_gov, gov = self._req("GET", "/api/v2/governance", "sess-admin-sys")
        self.assertEqual(c_gov, 200)
        self.assertGreaterEqual(len(gov["users"]), 12)
        self.assertEqual(len(gov["teams"]), 5)
        self.assertGreaterEqual(len(gov["audit_log"]), 1)
        self.assertGreaterEqual(gov["sync_status"]["dead_letter"], 1)  # J27: Outbox DLQ thật

    def test_04_j21_to_j30_rbac_concurrency_persistence_grid_ownerless_and_ui_safety(self):
        # J21: User không quyền & user ngoài phạm vi nhận HTTP 403
        self.assertEqual(self._req("GET", "/api/v2/incidents/INC-001", "sess-no-access")[0], 403)
        self.assertEqual(self._req("GET", "/api/v2/incidents/INC-001", "sess-de-ecom")[0], 403)

        # J22: Đổi danh tính -> bootstrap trả phạm vi mới hoàn toàn tách biệt
        _, b_bank = self._req("GET", "/api/v2/bootstrap", "sess-de-bank")
        _, b_ecom = self._req("GET", "/api/v2/bootstrap", "sess-de-ecom")
        self.assertNotEqual(b_bank["user"]["domains"], b_ecom["user"]["domains"])

        # J23: Hai người cập nhật cùng sự cố -> người thứ hai dùng version cũ nhận 409 Conflict!
        _, d = self._req("GET", "/api/v2/incidents/INC-006", "sess-de-bank")
        ver = d["incident"]["version"]
        c_ok, _ = self._req("POST", "/api/v2/incidents/INC-006/assign", "sess-de-bank",
                            {"assignee_id": "usr_de_bank", "assignee_type": "user", "expected_version": ver})
        self.assertEqual(c_ok, 200)
        c_409, r_409 = self._req("POST", "/api/v2/incidents/INC-006/assign", "sess-ops-core",
                                 {"assignee_id": "usr_ops_core", "assignee_type": "user", "expected_version": ver})
        self.assertEqual(c_409, 409)
        self.assertIn("Xung đột", r_409["error"])

        # J24 & J25: Đóng server và khởi động lại từ cùng db_path -> giữ nguyên trạng thái đã lưu
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        self.svc.close()

        self.svc = svc_mod.SPM05OperatorService(db_path=self.db_path)
        self.httpd = srv_mod.create_server(host="127.0.0.1", port=0, ui_mode="spm05", spm05_service=self.svc)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

        c_after, d_after = self._req("GET", "/api/v2/incidents/INC-006", "sess-de-bank")
        self.assertEqual(c_after, 200)
        self.assertEqual(d_after["incident"]["assignee_id"], "usr_de_bank")
        self.assertGreaterEqual(d_after["incident"]["version"], ver + 1)

        # J26: Dữ liệu thiếu (INC-012) & Grid NOT_EVALUATED không bao giờ báo PASS
        _, d12 = self._req("GET", "/api/v2/incidents/INC-012", "sess-st-fin")
        self.assertEqual(d12["incident"]["original_evidence"]["status"], "SKIP")
        _, dh = self._req("GET", "/api/v2/data-health", "sess-ops-core")
        all_cell_statuses = {c["status"] for r in dh["grid"]["rows"] for c in r["cells"]}
        # The fixture has no real scheduler history. Status glyph coverage is
        # a UI contract; fabricating all states in this response was incorrect.
        self.assertIn("NOT_EVALUATED", all_cell_statuses)
        self.assertTrue(all(c["observed_value"] is None for r in dh["grid"]["rows"] for c in r["cells"]))

        # J27: Notification gửi thất bại (INC-014) hiển thị DEAD_LETTER, không hiển thị DELIVERED
        _, d14 = self._req("GET", "/api/v2/incidents/INC-014", "sess-ops-core")
        self.assertEqual(d14["incident"]["notification_status"], "DEAD_LETTER")

        # J28: Asset không có owner (INC-011 / aux_telecom_t10) đưa vào OWNERLESS_QUEUE
        _, d11 = self._req("GET", "/api/v2/incidents/INC-011", "sess-ops-core")
        self.assertEqual(d11["incident"]["assignment_status"], "OWNERLESS_QUEUE")

        # J30: Sự cố gốc phục hồi nhưng downstream còn lỗi (INC-015) -> chặn đóng 400
        c_j30, _ = self._req("POST", "/api/v2/incidents/INC-015/close", "sess-de-bank", {
            "close_reason": "đã sửa", "verification_note": "Thử đóng khi downstream lỗi", "verified_downstreams": [],
        })
        self.assertEqual(c_j30, 400)

        # Kiểm tra Health, HTML, Showcase, Fonts và an toàn R-08..R-13 (không CDN, không inline onclick/style)
        self.assertEqual(self._req("GET", "/health")[0], 200)
        c_html, html = self._req("GET", "/")
        self.assertEqual(c_html, 200)
        self.assertNotRegex(html, r'<(?:script|link)[^>]+https?://')
        self.assertNotRegex(html, r'\bonclick\s*=')
        self.assertNotRegex(html, r'\bstyle\s*=')
        self.assertEqual(self._req("GET", "/showcase")[0], 200)
        # Kiểm tra font self-hosted woff2
        req_f = urllib.request.Request(f"http://127.0.0.1:{self.port}/static/fonts/IBMPlexSans-Regular.woff2")
        with urllib.request.urlopen(req_f, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("Content-Type"), "font/woff2")


if __name__ == "__main__":
    unittest.main()
