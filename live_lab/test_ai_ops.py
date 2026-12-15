"""Kiểm thử tự động tầng AI Ops (ML xử lý, LLM chẩn đoán nguyên nhân gốc, Agent xử lý có kiểm soát)."""
import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(LAB_DIR))
sys.path.insert(0, str(LAB_DIR.parent / "dq_ew"))

import ai_ops

MET_DB = LAB_DIR / "metrics.db"
WH_DB = LAB_DIR / "warehouse.db"
CFG_DIR = LAB_DIR / "config"


class _MockLlmHandler(BaseHTTPRequestHandler):
    last_prompt = ""

    def log_message(self, fmt, *args):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        req_body = json.loads(self.rfile.read(n).decode("utf-8"))
        _MockLlmHandler.last_prompt = req_body["messages"][-1]["content"]
        reply = {
            "choices": [{
                "message": {
                    "content": json.dumps({
                        "root_cause": "Mất kết nối đồng bộ từ hệ thống nguồn tỉnh Lào Cai",
                        "confidence": 0.96,
                        "category": "LW-02 Missing Segment",
                        "business_impact": "Báo cáo sáng thiếu số liệu tỉnh Lào Cai",
                        "evidence": ["LW02.src.segment_tinh [Lào Cai] = 0"],
                        "recommended_actions": [
                            {"tool": "verify_source_sql", "title": "Kiểm chứng SQL", "detail": "SELECT COUNT(*) FROM src_hoso_trogiup WHERE ma_tinh='Lào Cai' AND ngay_du_lieu='2026-11-16';", "safe_auto": True}
                        ],
                        "sql_verify": "SELECT COUNT(*) FROM src_hoso_trogiup WHERE ma_tinh='Lào Cai' AND ngay_du_lieu='2026-11-16';",
                        "suggested_close_reason": "đã sửa",
                    }, ensure_ascii=False)
                }
            }]
        }
        data = json.dumps(reply, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class AiOpsTests(unittest.TestCase):
    def test_01_ml_pipeline_on_live_metrics(self):
        res = ai_ops.run_ml_pipeline(MET_DB, CFG_DIR)
        self.assertIn("alert_classifier", res)
        self.assertIn("multivariate_tier1", res)
        self.assertTrue(res["cross_series"]["enabled"])
        self.assertGreater(len(res["alert_classifier"]["open_incident_scores"]), 0)

    def test_02_hybrid_llm_diagnosis_and_agent_dry_run(self):
        import sqlite3
        con = sqlite3.connect(str(MET_DB))
        lao_id = con.execute(
            "SELECT DISTINCT incident_id FROM result WHERE segment_key='Lào Cai' AND value=0 AND incident_id IS NOT NULL ORDER BY incident_id LIMIT 1"
        ).fetchone()[0]
        con.close()
        res = ai_ops.run_remediation_agent(MET_DB, WH_DB, CFG_DIR, incident_id=lao_id, execute=False, allow_backfill=False)
        self.assertEqual(res["incident_id"], lao_id)
        self.assertIn("Lào Cai", res["diagnosis"]["root_cause"])
        verify_step = next(s for s in res["steps"] if s["tool"] == "verify_source_sql")
        self.assertEqual(verify_step["status"], "VERIFIED")
        self.assertIn("[]", verify_step["output"], "SQL verify thật trên warehouse.db phải xác nhận 0 dòng cho Lào Cai ngày lỗi")

    def test_03_live_llm_api_integration_and_zero_raw_pii(self):
        srv = HTTPServer(("127.0.0.1", 0), _MockLlmHandler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            diag = ai_ops.diagnose_incident(
                MET_DB, WH_DB, CFG_DIR, incident_id=1,
                llm_cfg={"api_url": f"http://127.0.0.1:{port}/v1/chat/completions", "model": "qwen2.5:14b", "api_key": "test-key"},
            )
            self.assertEqual(diag["engine_mode"], "llm_api")
            self.assertEqual(diag["model_name"], "qwen2.5:14b")
            self.assertGreaterEqual(diag["confidence"], 0.9)
            # Đảm bảo không có dữ liệu thô PII (tên người thật) bị rò rỉ vào prompt LLM
            self.assertNotIn("Nguyễn Văn An", _MockLlmHandler.last_prompt)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_04_hitl_approval_guardrail_and_edit_execution(self):
        import sqlite3
        con = sqlite3.connect(str(MET_DB))
        lao_id = con.execute(
            "SELECT DISTINCT incident_id FROM result WHERE segment_key='Lào Cai' AND value=0 AND incident_id IS NOT NULL ORDER BY incident_id LIMIT 1"
        ).fetchone()[0]
        con.close()
        # Bước 1: Tạo bản nháp DRAFT
        plan = ai_ops.create_action_plan(MET_DB, WH_DB, CFG_DIR, incident_id=lao_id)
        self.assertEqual(plan["status"], "DRAFT")

        # Guardrail cứng: KHÔNG cho Agent chạy khi chưa APPROVED
        with self.assertRaises(ValueError):
            ai_ops.execute_approved_plan(MET_DB, WH_DB, CFG_DIR, plan["id"])

        # Bước 2: User chỉnh sửa (chỉ bật verify_source_sql + auto_ack_assign, tắt các bước khác, đổi assignee) và Approve
        edited_steps = []
        for s in plan["steps"]:
            edited_steps.append({**s, "enabled": s["tool"] in ("verify_source_sql", "auto_ack_assign")})
        approved = ai_ops.review_action_plan(
            MET_DB, plan["id"], "APPROVED",
            edits={"assignee": "coe_long_edited", "steps": edited_steps},
            reviewer="coe_long", review_note="Đã kiểm tra, chỉ verify & giao owner",
        )
        self.assertEqual(approved["status"], "APPROVED")
        self.assertEqual(approved["assignee"], "coe_long_edited")

        # Bước 3: Agent thực thi ĐÚNG các bước đã duyệt
        res = ai_ops.execute_approved_plan(MET_DB, WH_DB, CFG_DIR, plan["id"])
        self.assertEqual(res["plan"]["status"], "EXECUTED")
        self.assertEqual(res["stats"]["done_steps"], 2)
        self.assertEqual(res["stats"]["assignee"], "coe_long_edited")
        skipped = [s for s in res["steps"] if s["status"] == "SKIPPED"]
        self.assertGreaterEqual(len(skipped), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
