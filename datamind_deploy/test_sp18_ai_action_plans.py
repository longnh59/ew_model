"""SP-18: Kiểm thử toàn diện từ phản hồi AI đến phương án hành động có người duyệt & Worker thực thi có giới hạn.

Ghi chú trung thực: kiểm thử đơn vị dùng test double giao thức (PROTOCOL_DOUBLE) gắn nhãn rõ ràng
để kiểm chứng hợp đồng chuyển đổi phản hồi AI -> DRAFT -> duyệt -> thực thi. KHÔNG dùng làm bằng chứng LLM thương mại thật.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from om_spm05_service import SPM05OperatorService
import om_workspace_server as web_srv
from test_sp12a_real_llm_workspace import _http_req


class TestSP18AiActionPlans(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="sp18_test_")
        self.db_path = str(Path(self._tmp.name) / "spm05_sp18.db")
        self.svc = SPM05OperatorService(db_path=self.db_path)

    def tearDown(self):
        self.svc.close()
        self._tmp.cleanup()

    def _seed_ai_message(self, owner_id: str, incident_id: str, content: str, *, error_code=None, role="assistant") -> str:
        inc = self.svc.get_incident_detail("sess-admin-sys", incident_id)["incident"]
        cid = f"CONV-TEST-{owner_id}-{incident_id}"
        self.svc.con.execute(
            "INSERT OR IGNORE INTO ai_conversation(conversation_id, owner_user_id, incident_id, asset_fqn, domain, title, connection_id, model_id, created_at, updated_at, cleared_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,NULL)",
            (cid, owner_id, incident_id, inc["asset_fqn"], inc["domain"], "Protocol double conv", "conn-test", "double-model", "2026-12-25T10:00:00+07:00", "2026-12-25T10:00:00+07:00"),
        )
        mid = f"MSG-{owner_id}-{incident_id}-{role}-{error_code or 'ok'}"
        self.svc.con.execute(
            "INSERT OR REPLACE INTO ai_message(message_id, conversation_id, owner_user_id, role, content, provider_id, model_id, status_code, error_code, evidence_refs_json, usage_json, latency_ms, request_id, created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (mid, cid, owner_id, role, content, "protocol_double", "double-v1", 200, error_code, "[]", "{}", 12.5, "req-double-1", "2026-12-25T10:00:05+07:00"),
        )
        self.svc.con.commit()
        return mid

    def test_01_draft_from_ai_guards_idempotency_and_no_private_chat_leak(self):
        mid_ok = self._seed_ai_message("usr_de_bank", "INC-003", "Giả thuyết kiểm thử giao thức (PROTOCOL_DOUBLE): kiểm tra partition và null_rate.")
        mid_cancel = self._seed_ai_message("usr_de_bank", "INC-003", "Nội dung dở dang", error_code="CANCELLED")
        mid_other = self._seed_ai_message("usr_st_fin", "INC-003", "Tin nhắn của Steward")

        # Chặn phản hồi dừng giữa chừng (CANCELLED)
        r_bad1 = self.svc.create_plan_draft_from_ai("sess-de-bank", "INC-003", {"message_id": mid_cancel})
        self.assertEqual(r_bad1["status_code"], 400)
        # Chặn phản hồi của người khác
        r_bad2 = self.svc.create_plan_draft_from_ai("sess-de-bank", "INC-003", {"message_id": mid_other})
        self.assertEqual(r_bad2["status_code"], 403)
        # Chặn dùng phản hồi INC-003 cho INC-001
        r_bad3 = self.svc.create_plan_draft_from_ai("sess-de-bank", "INC-001", {"message_id": mid_ok})
        self.assertEqual(r_bad3["status_code"], 403)
        # Chặn gateway thiếu session_key
        r_bad4 = self.svc.create_plan_draft_from_ai("sess-de-bank", "INC-003", {"source_kind": "organization_gateway"})
        self.assertEqual(r_bad4["status_code"], 400)

        # Tạo nháp thành công từ phản hồi hoàn tất -> DRAFT v1 + thiếu rollback/stop_conditions
        r1 = self.svc.create_plan_draft_from_ai("sess-de-bank", "INC-003", {"message_id": mid_ok, "idempotency_key": "idem-ai-1"})
        self.assertEqual(r1["status_code"], 201, r1)
        self.assertEqual(r1["state"], "DRAFT")
        self.assertIn("rollback_plan", r1["missing_fields"])
        self.assertIn("stop_conditions", r1["missing_fields"])
        pid = r1["plan_id"]

        # Nhấn đúp cùng idempotency_key -> không tạo bản thứ 2!
        r2 = self.svc.create_plan_draft_from_ai("sess-de-bank", "INC-003", {"message_id": mid_ok, "idempotency_key": "idem-ai-1"})
        self.assertTrue(r2["deduplicated"])
        self.assertEqual(r2["plan_id"], pid)

        # Gửi duyệt khi chưa điền rollback/stop_conditions -> bị chặn 400!
        self.assertEqual(self.svc.transition_action_plan("sess-de-bank", pid, "submit")["status_code"], 400)

        # Người duyệt (Owner) xem chi tiết kế hoạch -> private_chat_shared=False, KHÔNG lộ hội thoại riêng!
        det_own = self.svc.get_plan_detail("sess-own-bank", pid)
        self.assertEqual(det_own["status_code"], 200)
        self.assertFalse(det_own["private_chat_shared"])
        self.assertEqual(self.svc.personal_ai.list_conversations("sess-own-bank", "INC-003")["conversations"], [])

        # Sai domain (de-tel) -> bị chặn 403
        self.assertEqual(self.svc.get_plan_detail("sess-de-tel", pid)["status_code"], 403)

    def test_02_reject_edit_diff_invalidate_approval_and_conflict_409(self):
        # Lưu nháp thủ công với propose_now=False phải là DRAFT thật
        c = self.svc.create_action_plan("sess-de-bank", "INC-003", {
            "title": "Phương án nháp v1",
            "steps": [{"tool_code": "check_registered_source", "label": "Kiểm tra nguồn"}],
            "rollback_plan": "",
            "propose_now": False,
        })
        self.assertEqual(c["status_code"], 201)
        self.assertEqual(c["state"], "DRAFT")
        pid = c["plan_id"]

        # Hoàn thiện v2 kèm rollback + stop_conditions -> diff rõ ràng
        u2 = self.svc.update_plan_draft("sess-de-bank", pid, {
            "expected_version": 1,
            "stop_conditions": "Dừng nếu nguồn lỗi",
            "rollback_plan": "Giữ nguyên snapshot",
        })
        self.assertEqual(u2["status_code"], 200)
        self.assertEqual(u2["plan"]["version"], 2)
        self.assertTrue(any(d["field"] == "rollback_plan" for d in u2["diff"]))

        # Cấm dùng công cụ ngoài allowlist hoặc SQL ghi
        self.assertEqual(self.svc.update_plan_draft("sess-de-bank", pid, {"steps": [{"tool_code": "drop_db", "label": "bad"}]})["status_code"], 400)
        self.assertEqual(self.svc.update_plan_draft("sess-de-bank", pid, {"steps": ["DELETE FROM orders;"]})["status_code"], 400)

        # Gửi duyệt -> cấm tự duyệt (kể cả Admin tự tạo kế hoạch!)
        sub = self.svc.transition_action_plan("sess-de-bank", pid, "submit", expected_version=2)
        self.assertEqual(sub["state"], "PENDING_APPROVAL")
        self.assertEqual(self.svc.transition_action_plan("sess-de-bank", pid, "approve")["status_code"], 403)

        # Owner từ chối thiếu lý do (400) -> có lý do (REJECTED)
        self.assertEqual(self.svc.transition_action_plan("sess-own-bank", pid, "reject", reason="")["status_code"], 400)
        rj = self.svc.transition_action_plan("sess-own-bank", pid, "reject", reason="Thiếu xác minh downstream")
        self.assertEqual(rj["state"], "REJECTED")

        # Engineer sửa v3 thêm bước downstream -> gửi duyệt -> Owner duyệt v3
        u3 = self.svc.update_plan_draft("sess-de-bank", pid, {
            "expected_version": 2,
            "steps": [
                {"tool_code": "check_registered_source", "label": "Kiểm tra nguồn"},
                {"tool_code": "verify_downstream_impact", "label": "Xác minh downstream"},
            ],
        })
        v3_hash = u3["plan"]["canonical_hash"]
        self.svc.transition_action_plan("sess-de-bank", pid, "submit", expected_version=3, expected_hash=v3_hash)
        # Phiên cũ gửi version=2 để duyệt -> 409 Conflict!
        self.assertEqual(self.svc.transition_action_plan("sess-own-bank", pid, "approve", expected_version=2)["status_code"], 409)
        ap = self.svc.transition_action_plan("sess-own-bank", pid, "approve", expected_version=3, expected_hash=v3_hash, reason="Đã đủ căn cứ")
        self.assertEqual(ap["state"], "APPROVED")

        # Sửa sau khi duyệt -> HỦY hiệu lực duyệt cũ (quay về DRAFT)!
        u4 = self.svc.update_plan_draft("sess-de-bank", pid, {"expected_version": 3, "title": "Sửa sau duyệt"})
        self.assertTrue(u4["approval_invalidated"])
        self.assertEqual(u4["plan"]["state"], "DRAFT")
        self.assertIsNone(u4["plan"]["approved_hash"])

        # Thực thi khi quay về DRAFT -> bị chặn 400!
        self.assertEqual(self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["status_code"], 400)

        # Admin tự lập kế hoạch cũng bị chặn tự duyệt!
        adm_p = self.svc.create_action_plan("sess-admin-sys", "INC-001", {
            "title": "Admin tự lập", "steps": [{"tool_code": "check_registered_source", "label": "Check"}],
            "rollback_plan": "Không đổi dữ liệu", "submit_for_approval": True,
        })
        self.assertEqual(self.svc.transition_action_plan("sess-admin-sys", adm_p["plan_id"], "approve")["status_code"], 403)

    def test_03_bounded_executor_dry_run_isolated_job_two_workers_reconcile_and_verify_guard(self):
        # 1. Mặc định job cô lập tắt -> thực thi phải trả BLOCKED!
        p_iso = self.svc.create_action_plan("sess-de-bank", "INC-003", {
            "title": "Chạy lại job cô lập",
            "steps": [{"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_ISO_REBUILD", "partition_date": "2026-12-20"}, "label": "Tái tạo bảng dẫn xuất"}],
            "rollback_plan": "Xóa phân vùng thử nghiệm",
            "submit_for_approval": True,
        })
        pid = p_iso["plan_id"]
        self.svc.transition_action_plan("sess-own-bank", pid, "approve", reason="OK cho chạy thử cô lập")
        # Thiếu confirm_execution=True -> chặn 400
        self.assertEqual(self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": False})["status_code"], 400)
        # Job tắt mặc định -> BLOCKED
        blk = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})
        self.assertEqual(blk["run"]["status"], "BLOCKED")

        # 2. Bật job cô lập trên test harness (idempotent theo job_dedup_key)
        calls = {"count": 0, "lost_once": True}
        seen_dedup: set[str] = set()

        def _handler(ctx):
            if ctx["job_dedup_key"] in seen_dedup:
                return {"ok": True, "external_job_id": "EXT-001", "detail": "Đã chạy trước đó (dedup)"}
            calls["count"] += 1
            seen_dedup.add(ctx["job_dedup_key"])
            if calls["lost_once"]:
                calls["lost_once"] = False
                return {"ok": False, "status": "UNKNOWN_OUTCOME", "external_job_id": "EXT-001", "detail": "Mất phản hồi sau khi job đã nhận"}
            return {"ok": True, "external_job_id": "EXT-001", "detail": "Tái tạo phân vùng cô lập thành công"}

        def _reconciler(ext_id):
            return {"completed": ext_id == "EXT-001", "detail": f"Đối soát {ext_id}: đã hoàn tất phía đích cô lập"}

        self.svc.sp18_plans.register_isolated_job("JOB_ISO_REBUILD", description_vi="Job thử cô lập", handler=_handler, reconciler=_reconciler, enabled=True)

        # Kiểm tra 2 worker cạnh tranh claim cùng 1 run -> chỉ 1 worker thắng!
        enq = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True, "idempotency_key": "exec-iso-1", "run_immediately": False})
        self.assertEqual(enq["status_code"], 202)
        run_id = enq["run"]["run_id"]
        c1 = self.svc.sp18_plans.claim_next_run(worker_id="worker-A", target_run_id=run_id)
        c2 = self.svc.sp18_plans.claim_next_run(worker_id="worker-B", target_run_id=run_id)
        self.assertIsNotNone(c1)
        self.assertIsNone(c2)

        # Worker A chạy -> mất phản hồi sau khi job nhận -> NEEDS_RECONCILE!
        r_unk = self.svc.sp18_plans.execute_run(run_id, worker_id="worker-A", fencing_token=c1["fencing_token"])
        self.assertEqual(r_unk["status"], "NEEDS_RECONCILE")
        self.assertEqual(calls["count"], 1)

        # Gửi lại cùng idempotency_key -> trả lại đúng run cũ, KHÔNG gọi handler lần 2!
        dup_exec = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True, "idempotency_key": "exec-iso-1"})
        self.assertTrue(dup_exec["deduplicated"])
        self.assertEqual(calls["count"], 1)

        # Đối soát -> COMPLETED mà không chạy lặp!
        rec = self.svc.reconcile_plan_run("sess-ops-core", run_id)
        self.assertTrue(rec["reconciled"])
        self.assertEqual(rec["run"]["status"], "COMPLETED")
        self.assertEqual(calls["count"], 1)

        # 3. Chặn đi tắt SIMULATED -> VERIFIED khi chưa đo lại PASS thật!
        dry = self.svc.transition_action_plan("sess-ops-core", pid, "simulate")
        self.assertEqual(dry["state"], "SIMULATED")
        v_blocked = self.svc.transition_action_plan("sess-ops-core", pid, "verify")
        self.assertEqual(v_blocked["status_code"], 400)
        self.assertEqual(v_blocked["error_code"], "MISSING_REMEASUREMENT")

        # Khắc phục nguồn -> đo lại PASS -> verify mới đạt! (Sự cố vẫn KHÔNG tự đóng!)
        self.svc.set_demo_source_state("sess-de-bank", "INC-003", "fully_fixed_pass")
        rem = self.svc.remeasure_incident("sess-de-bank", "INC-003")
        self.assertEqual(rem["remeasure_evidence"]["status"], "PASS")
        self.assertNotEqual(rem["incident"]["incident_status"], "RESOLVED")  # Không tự đóng!
        # Đủ điều kiện khi có đo lại hợp lệ (có thể còn kiểm tra downstream/TTL trong verify_incident_recovery)
        all_dns = [d["fqn"] for d in rem["incident"]["downstreams"]]
        cl = self.svc.close_incident("sess-de-bank", "INC-003", close_reason="đã sửa", verification_note="Đã đo lại PASS", verified_downstreams=all_dns)
        self.assertEqual(cl["status_code"], 200)
        self.assertEqual(cl["incident"]["incident_status"], "RESOLVED")

        # Sự cố đã đóng -> chặn mọi thay đổi kế hoạch!
        self.assertEqual(self.svc.create_action_plan("sess-de-bank", "INC-003", {"title": "Late", "steps": ["x"], "rollback_plan": "y"})["status_code"], 400)

    def test_04_http_routes_and_migrations(self):
        up_p = ROOT / "deploy" / "migrations" / "up" / "006_sp18_ai_plans_and_runs_up.sql"
        dn_p = ROOT / "deploy" / "migrations" / "down" / "006_sp18_ai_plans_and_runs_down.sql"
        self.assertTrue(up_p.is_file())
        self.assertTrue(dn_p.is_file())
        self.assertNotIn("AUTOINCREMENT", up_p.read_text(encoding="utf-8"))

        httpd = web_srv.create_server("127.0.0.1", 0, ui_mode="spm05", spm05_service=self.svc)
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            base = f"http://127.0.0.1:{httpd.server_port}"
            c1, b1 = _http_req(base, "POST", "/api/v2/incidents/INC-003/plans", token="sess-de-bank", body={
                "title": "Kế hoạch HTTP", "steps": [{"tool_code": "check_registered_source", "label": "Check"}],
                "rollback_plan": "None", "propose_now": False,
            })
            self.assertEqual(c1, 201, b1)
            pid = b1["plan_id"]
            c2, b2 = _http_req(base, "GET", f"/api/v2/plans/{pid}", token="sess-own-bank")
            self.assertEqual(c2, 200, b2)
            self.assertFalse(b2["private_chat_shared"])
        finally:
            httpd.shutdown()
            httpd.server_close()
            th.join(timeout=5)


    def test_05_bug_ux_01_02_regressions(self):
        """Hồi quy BUG-UX-01 (aria-selected + tab wrap) và BUG-UX-02 (Escape đóng form inline nguồn)."""
        inc_js = (HERE / "static" / "spm05" / "incident_view.js").read_text(encoding="utf-8")
        self.assertIn('aria-selected="${tab === t[0] ? "true" : "false"}"', inc_js)
        css = (HERE / "static" / "spm05" / "components.css").read_text(encoding="utf-8")
        tabs_block = css.split(".tabs {", 1)[1].split("}", 1)[0]
        self.assertIn("flex-wrap: wrap", tabs_block)
        cfg_js = (HERE / "static" / "spm05" / "config_center_view.js").read_text(encoding="utf-8")
        self.assertEqual(cfg_js.count('ev.key === "Escape"'), 2)


if __name__ == "__main__":
    unittest.main()
