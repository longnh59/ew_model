"""SP-05C Regression Tests cho Agent 3 (Evidence & AI Quality — F-19).

Tái hiện chính xác kịch bản F-19 trước khi sửa (T-02):
- Kỳ 2026-11-30: raw_giao_dich.null_rate = 0.073, FAIL (mở sự cố).
- Kỳ 2026-12-07: raw_giao_dich.null_rate = 0.021, PASS.
- Mở lại sự cố kỳ 2026-11-30:
  - original_evidence PHẢI giữ nguyên observed=0.073, status=FAIL, period=2026-11-30, gắn đúng result_id & threshold snapshot!
  - current_health phản ánh kỳ mới nhất 2026-12-07 (0.021, PASS) tách bạch hoàn toàn!
  - remeasurement_evidence vẫn là None khi chưa đo lại cho kỳ 2026-11-30!
  - AI phân tích sự cố kỳ 2026-11-30 PHẢI dùng đúng 0.073 (không dính 0.021 của kỳ 2026-12-07!).
"""
from datetime import date
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "datamind_deploy"))

import om_e2e_service


class SP05CEvidenceAndAiIsolationTests(unittest.TestCase):
    def setUp(self):
        self.svc = om_e2e_service.OfflineWorkspaceService()

    def tearDown(self):
        self.svc.close()

    def test_01_f19_newer_period_pass_never_overwrites_older_incident_original_evidence(self):
        op = "sess-usr-op-01"
        ws = self.svc.get_workspace_snapshot(op)
        null_inc = next(i for i in ws["incidents"] if i["metric"] == "null_rate" and i["period"] == "2026-11-30")
        key = null_inc["correlation_key"]

        # Chạy tiếp kỳ MỚI 2026-12-07 với null_rate = 0.021 (PASS) trên CÙNG monitor LW06.raw.so_dinh_danh.null!
        out_next = self.svc._push_engine_point(
            "raw_giao_dich",
            "null_rate",
            date(2026, 12, 7),
            0.021,
            column="so_dinh_danh",
            numerator=21e3,
            denominator=1e6,
        )
        m_next = next(r for r in out_next if r["monitor_id"] == "LW06.raw.so_dinh_danh.null")
        self.assertEqual(m_next["status"], "PASS")

        # Mở lại hồ sơ sự cố kỳ 2026-11-30
        det = self.svc.get_incident_detail(op, key)
        self.assertEqual(det["status_code"], 200)

        # Kiểm tra phân tách 3 khối: original_evidence, remeasurement_evidence, current_health
        self.assertIn("original_evidence", det)
        self.assertIn("remeasurement_evidence", det)
        self.assertIn("current_health", det)

        orig = det["original_evidence"]
        self.assertEqual(orig["period"], "2026-11-30")
        self.assertAlmostEqual(orig["aggregates"]["observed"], 0.073, places=4)
        self.assertEqual(orig["status"], "FAIL")
        self.assertIsNotNone(orig["result_id"])
        self.assertIsNotNone(orig["aggregates"].get("threshold"))

        # Chưa đo lại cho sự cố kỳ 2026-11-30 -> remeasurement_evidence phải rỗng/None
        self.assertIsNone(det["remeasurement_evidence"])

        # Sức khỏe hiện tại (current_health) phản ánh kỳ mới nhất 2026-12-07 (0.021, PASS) tách bạch
        cur = det["current_health"]
        self.assertEqual(cur["period"], "2026-12-07")
        self.assertAlmostEqual(cur["observed"], 0.021, places=4)
        self.assertEqual(cur["status"], "PASS")

        # AI phân tích sự cố kỳ 2026-11-30 PHẢI dùng đúng 0.073, KHÔNG được dính 0.021 của kỳ 2026-12-07!
        ai_res = self.svc.diagnose_incident(op, key)
        self.assertEqual(ai_res["status_code"], 200)
        advice = ai_res["advice"]
        self.assertTrue(advice["threshold_breached"])
        facts_blob = " ".join(f["statement"] for f in advice["facts"])
        self.assertIn("0.073", facts_blob)
        self.assertNotIn("0.021", facts_blob)

    def test_02_multiple_periods_and_multiple_incidents_on_same_asset_keep_distinct_evidence(self):
        op = "sess-usr-op-01"
        ws = self.svc.get_workspace_snapshot(op)
        # Cả 4 sự cố gốc đều trên cùng tài sản dwh.public.raw_giao_dich ở 4 kỳ & 4 monitor khác nhau
        seen_pairs = set()
        for inc_item in ws["incidents"]:
            det = self.svc.get_incident_detail(op, inc_item["correlation_key"])
            orig = det["original_evidence"]
            seen_pairs.add((orig["period"], orig["monitor_id"], orig["result_id"]))
        self.assertEqual(len(seen_pairs), 4, "Mỗi sự cố trên cùng tài sản phải giữ result_id & period riêng biệt")


if __name__ == "__main__":
    unittest.main(verbosity=2)
