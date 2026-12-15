"""Kiểm thử tự động tầng AI Ops (ML xử lý, LLM chẩn đoán nguyên nhân gốc, Agent xử lý có kiểm soát)."""
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(LAB_DIR))
sys.path.insert(0, str(LAB_DIR.parent / "dq_ew"))

import ai_ops
import engine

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
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls._tmp.name)
        cls.met_db = tmp / "metrics.db"
        cls.wh_db = tmp / "warehouse.db"

        wh = sqlite3.connect(str(cls.wh_db))
        wh.execute("CREATE TABLE src_hoso_trogiup (id_banghi TEXT, ma_tinh TEXT, ngay_du_lieu TEXT)")
        wh.execute("CREATE TABLE etl_job_log (id INTEGER PRIMARY KEY, ngay_du_lieu TEXT, job_name TEXT, table_name TEXT, rows_in INT, rows_out INT, runtime_ms INT, status TEXT)")
        wh.execute("INSERT INTO src_hoso_trogiup VALUES ('1','Hà Nội','2026-11-16')")
        wh.commit()
        wh.close()

        # Tạo chuỗi 6 tuần ổn định cho Lào Cai + 1 ngày tụt về 0 (2026-11-16)
        e = engine.Engine(str(cls.met_db), cfg_dir=CFG_DIR)
        try:
            base = date(2026, 10, 5)
            for w in range(6):
                d = base + timedelta(days=7 * w)
                e.ingest({
                    "table_name": "src_hoso_trogiup", "column_name": "ma_tinh", "metric": "segment_row_count",
                    "segment_key": "Lào Cai", "observed_for": str(d),
                    "collected_at": f"{d + timedelta(days=1)}T05:05:00+07:00", "value": 120.0 + (w % 2),
                })
            # Ngày lỗi: 2026-11-16 -> Lào Cai = 0
            e.ingest({
                "table_name": "src_hoso_trogiup", "column_name": "ma_tinh", "metric": "segment_row_count",
                "segment_key": "Lào Cai", "observed_for": "2026-11-16",
                "collected_at": "2026-11-17T05:05:00+07:00", "value": 0.0,
            })
            e.replay()
            cls.lao_id = e.con.execute(
                "SELECT DISTINCT incident_id FROM result WHERE segment_key='Lào Cai' AND value=0 AND incident_id IS NOT NULL ORDER BY incident_id LIMIT 1"
            ).fetchone()[0]
        finally:
            e.con.close()

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_01_ml_pipeline_on_live_metrics(self):
        res = ai_ops.run_ml_pipeline(self.met_db, CFG_DIR)
        self.assertIn("alert_classifier", res)
        self.assertIn("multivariate_tier1", res)
        self.assertTrue(res["cross_series"]["enabled"])
        self.assertGreater(len(res["alert_classifier"]["open_incident_scores"]), 0)

    def test_02_hybrid_llm_diagnosis_and_agent_dry_run(self):
        res = ai_ops.run_remediation_agent(self.met_db, self.wh_db, CFG_DIR, incident_id=self.lao_id, execute=False, allow_backfill=False)
        self.assertEqual(res["incident_id"], self.lao_id)
        self.assertIn("Lào Cai", res["diagnosis"]["root_cause"])
        verify_step = next(s for s in res["steps"] if s["tool"] == "verify_source_sql")
        self.assertEqual(verify_step["status"], "VERIFIED")
        self.assertIn("[]", verify_step["output"], "SQL verify thật trên warehouse.db phải xác nhận 0 dòng cho Lào Cai ngày lỗi")

    def test_03_live_llm_api_integration_and_zero_raw_pii(self):
        srv = HTTPServer(("127.0.0.1", 0), _MockLlmHandler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        old_env = os.environ.get("DQ_LLM_API_KEY")
        os.environ["DQ_LLM_API_KEY"] = "test-key"
        try:
            diag = ai_ops.diagnose_incident(
                self.met_db, self.wh_db, CFG_DIR, incident_id=self.lao_id,
                llm_cfg={"api_url": f"http://127.0.0.1:{port}/v1/chat/completions", "model": "qwen2.5:14b"},
            )
            self.assertEqual(diag["engine_mode"], "llm_api")
            self.assertEqual(diag["model_name"], "qwen2.5:14b")
            self.assertGreaterEqual(diag["confidence"], 0.9)
            self.assertNotIn("Nguyễn Văn An", _MockLlmHandler.last_prompt)
        finally:
            if old_env is None:
                os.environ.pop("DQ_LLM_API_KEY", None)
            else:
                os.environ["DQ_LLM_API_KEY"] = old_env
            srv.shutdown()
            srv.server_close()

    def test_04_hitl_approval_guardrail_and_edit_execution(self):
        plan = ai_ops.create_action_plan(self.met_db, self.wh_db, CFG_DIR, incident_id=self.lao_id)
        self.assertEqual(plan["status"], "DRAFT")

        with self.assertRaises(ValueError):
            ai_ops.execute_approved_plan(self.met_db, self.wh_db, CFG_DIR, plan["id"])

        edited_steps = []
        for s in plan["steps"]:
            edited_steps.append({**s, "enabled": s["tool"] in ("verify_source_sql", "auto_ack_assign")})
        approved = ai_ops.review_action_plan(
            self.met_db, plan["id"], "APPROVED",
            edits={"assignee": "coe_long_edited", "steps": edited_steps},
            reviewer="coe_long", review_note="Đã kiểm tra, chỉ verify & giao owner",
        )
        self.assertEqual(approved["status"], "APPROVED")
        self.assertEqual(approved["assignee"], "coe_long_edited")

        res = ai_ops.execute_approved_plan(self.met_db, self.wh_db, CFG_DIR, plan["id"])
        self.assertEqual(res["plan"]["status"], "EXECUTED")
        self.assertEqual(res["stats"]["done_steps"], 2)
        self.assertEqual(res["stats"]["assignee"], "coe_long_edited")
        skipped = [s for s in res["steps"] if s["status"] == "SKIPPED"]
        self.assertGreaterEqual(len(skipped), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
