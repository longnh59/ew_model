"""Kiểm thử SP-M04 (Agent 5): Đối soát nghiệp vụ & tài chính bằng Decimal (16 kịch bản DQ-11)."""
import json
import unittest

import dq_reconciliation as rec
from engine import Engine


class TestSPM04BusinessReconciliation(unittest.TestCase):
    def test_01_decimal_exactness_and_core_mismatches(self):
        # Float 0.1 + 0.2 != 0.3 nhưng Decimal phải MATCHED tuyệt đối!
        r_dec = rec.evaluate_business_reconciliation({
            "recon_type": "opening_closing_balance",
            "opening_balance": "0.10",
            "movement_total": "0.20",
            "closing_balance": "0.30",
        })
        self.assertEqual(r_dec["recon_status"], rec.RECON_MATCHED)
        self.assertEqual(r_dec["status"], "PASS")

        # 1. Số dòng nguồn khác đích
        r1 = rec.evaluate_business_reconciliation({"source_count": 1000, "target_count": 980})
        self.assertEqual(r1["recon_status"], rec.RECON_MISMATCH)
        # 2. Tổng doanh thu nguồn khác báo cáo
        r2 = rec.evaluate_business_reconciliation({"recon_type": "mart_to_report", "source_amount": "1500000000.00", "target_amount": "1495000000.00"})
        self.assertEqual(r2["recon_status"], rec.RECON_MISMATCH)
        # 3 & 4. Tổng tỉnh / chi tiết khác tổng toàn quốc / header
        r3 = rec.evaluate_business_reconciliation({"recon_type": "parent_child", "parent_amount": "1000.00", "child_amounts": ["400.00", "550.00"]})
        self.assertEqual(r3["recon_status"], rec.RECON_MISMATCH)
        # 5. Opening + Movement != Closing
        r5 = rec.evaluate_business_reconciliation({"recon_type": "opening_closing_balance", "opening_balance": "1000.00", "movement_total": "250.50", "closing_balance": "1200.50"})
        self.assertEqual(r5["recon_status"], rec.RECON_MISMATCH)
        # 6. Count đúng nhưng tiền sai
        r6 = rec.evaluate_business_reconciliation({"source_count": 500, "target_count": 500, "source_amount": "50000.00", "target_amount": "49000.00"})
        self.assertEqual(r6["recon_status"], rec.RECON_MISMATCH)
        self.assertIn("COUNT_MATCHED_AMOUNT_MISMATCH", r6["reason_code"])

    def test_02_tolerance_fx_timezone_pending_grace_and_approved_adjustment(self):
        # 7. Làm tròn hợp lệ (WITHIN_TOLERANCE)
        r7 = rec.evaluate_business_reconciliation({"source_amount": "1000000.00", "target_amount": "1000000.02", "abs_tolerance": "0.05"})
        self.assertEqual(r7["recon_status"], rec.RECON_WITHIN_TOLERANCE)
        self.assertEqual(r7["status"], "PASS")
        # 8. Quy đổi tỷ giá hợp lệ vs thiếu tỷ giá
        r8_ok = rec.evaluate_business_reconciliation({"source_amount": "100.00", "target_amount": "2500000.00", "source_currency": "USD", "target_currency": "VND", "fx_rate": "25000"})
        self.assertEqual(r8_ok["recon_status"], rec.RECON_MATCHED)
        r8_bad = rec.evaluate_business_reconciliation({"source_amount": "100.00", "target_amount": "2500000.00", "source_currency": "USD", "target_currency": "VND"})
        self.assertEqual(r8_bad["recon_status"], rec.RECON_MISMATCH)
        # 9. Sai múi giờ chưa chuẩn hóa & cửa sổ không tương đương
        r9_tz = rec.evaluate_business_reconciliation({"source_amount": "100", "target_amount": "90", "source_timezone": "UTC", "target_timezone": "Asia/Ho_Chi_Minh"})
        self.assertEqual(r9_tz["recon_status"], rec.RECON_PENDING_SETTLEMENT)
        r9_win = rec.evaluate_business_reconciliation({"source_amount": "100", "target_amount": "90", "source_window": "2026-12-20T00..23", "target_window": "2026-12-20T00..18"})
        self.assertEqual(r9_win["recon_status"], rec.RECON_PENDING_SETTLEMENT)
        self.assertEqual(r9_win["status"], "SKIP")
        # 10 & 11. Transfer chưa hoàn tất & trong grace period
        self.assertEqual(rec.evaluate_business_reconciliation({"source_ready": False})["recon_status"], rec.RECON_PENDING_SOURCE)
        self.assertEqual(rec.evaluate_business_reconciliation({"transfer_in_progress": True})["recon_status"], rec.RECON_PENDING_TARGET)
        self.assertEqual(rec.evaluate_business_reconciliation({"within_grace_period": True})["recon_status"], rec.RECON_PENDING_SETTLEMENT)
        # 12. Bút toán điều chỉnh đã phê duyệt
        r12 = rec.evaluate_business_reconciliation({"source_amount": "1000.00", "target_amount": "1050.00", "approved_adjustment_amount": "50.00"})
        self.assertEqual(r12["recon_status"], rec.RECON_MATCHED)
        self.assertEqual(r12["status"], "PASS")

    def test_03_missing_partition_join_double_post_publication_and_engine_wiring(self):
        # 13. Thiếu partition
        r13 = rec.evaluate_business_reconciliation({"missing_partitions": ["2026-12-20"], "source_amount": "100", "target_amount": "80"})
        self.assertEqual(r13["recon_status"], rec.RECON_MISMATCH)
        # 15. Nhân đôi do join
        r15 = rec.evaluate_business_reconciliation({"source_count": 100, "target_count": 200, "source_amount": "1000", "target_amount": "2000"})
        self.assertIn("ROW_COUNT_DUPLICATED", r15["reason_code"])
        # 16. Dữ liệu thay đổi sau công bố báo cáo
        r16 = rec.evaluate_business_reconciliation({"published_amount": "500000.00", "current_amount": "498000.00"})
        self.assertEqual(r16["recon_status"], rec.RECON_MISMATCH)
        self.assertIn("POST_PUBLICATION_MUTATION", r16["reason_code"])
        # Thiếu dữ liệu -> INSUFFICIENT_DATA / SKIP
        r_miss = rec.evaluate_business_reconciliation({})
        self.assertEqual(r_miss["recon_status"], rec.RECON_INSUFFICIENT_DATA)
        self.assertEqual(r_miss["status"], "SKIP")

        # Chạy qua Engine thật
        eng = Engine()
        self.addCleanup(eng.con.close)
        mon = {"monitor_id": "M.RECON", "met_id": "MET-17", "alert_codes": "DQ-11", "table_name": "mart_bao_cao_ngay",
               "column_name": "so_tien", "metric": "recon_decimal", "segment_key": "", "method": "DQ_RECONCILIATION",
               "seasonality": "none", "severity": "Cao", "tiers": "1|2", "consecutive_n": "1", "params": {}}
        eng.monitors.append(mon)
        eng.by_key[("mart_bao_cao_ngay", "so_tien", "recon_decimal")].append(mon)
        eng.set_state("M.RECON", mode="ACTIVE")
        pt = {"table_name": "mart_bao_cao_ngay", "column_name": "so_tien", "metric": "recon_decimal", "segment_key": "",
              "observed_for": "2026-12-20", "collected_at": "2026-12-20T06:00:00", "value": 0.0, "denominator": None,
              "payload": json.dumps({"source_amount": "500000.00", "target_amount": "495000.00"}), "is_final": 1, "injected": ""}
        self.assertEqual(eng.evaluate(pt)[0]["status"], "SKIP")
        eng.d["spm04"]["dq_reconciliation"] = True
        res = eng.evaluate(pt)
        self.assertEqual(res[0]["status"], "FAIL")
        self.assertIsNotNone(res[0]["incident_id"])


if __name__ == "__main__":
    unittest.main()
