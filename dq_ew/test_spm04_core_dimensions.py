"""Kiểm thử SP-M04 (Agent 2): 7 nhóm DQ cốt lõi DQ-01..DQ-07 & tích hợp dq_ew.Engine."""
import json
import unittest

import dq_core_dimensions as core_dq
from engine import Engine


class TestSPM04CoreDimensions(unittest.TestCase):
    def test_01_dq01_freshness_all_conditions_and_missing_never_pass(self):
        # Đứng yên dù job thành công
        r1 = core_dq.evaluate_freshness({"job_status": "SUCCESS", "watermark_advanced": False, "hours_since_last_load": 1.0})
        self.assertEqual(r1["status"], "FAIL")
        self.assertIn("STAGNANT_WATERMARK", r1["reason_code"])
        # Thiếu bản ghi trong cửa sổ & cập nhật sai lịch
        r2 = core_dq.evaluate_freshness({"window_record_count": 0, "hours_since_last_load": 1.0})
        self.assertEqual(r2["status"], "FAIL")
        r3 = core_dq.evaluate_freshness({"off_schedule": True, "hours_since_last_load": 1.0})
        self.assertEqual(r3["status"], "WARN")
        # Thiếu dữ liệu không bao giờ PASS
        r4 = core_dq.evaluate_freshness({"missing_observation": True})
        self.assertEqual(r4["status"], "SKIP")
        # Hợp lệ
        r5 = core_dq.evaluate_freshness({"job_status": "SUCCESS", "watermark_advanced": True, "hours_since_last_load": 1.2, "window_record_count": 500})
        self.assertEqual(r5["status"], "PASS")

    def test_02_dq02_volume_zero_reload_holiday_prolonged_and_missing(self):
        hist = [10000, 10200, 9900, 10100, 10050, 9950, 10150]
        self.assertEqual(core_dq.evaluate_volume({"rows_inserted": 0}, hist)["status"], "FAIL")
        self.assertEqual(core_dq.evaluate_volume({"rows_inserted": 10000, "reload_count": 2}, hist)["status"], "FAIL")
        self.assertEqual(core_dq.evaluate_volume({"rows_inserted": 7000, "is_holiday": True}, hist)["status"], "PASS")
        self.assertEqual(core_dq.evaluate_volume({"rows_inserted": 2000, "is_holiday": True}, hist)["status"], "FAIL")
        self.assertEqual(core_dq.evaluate_volume({"missing_observation": True}, hist)["status"], "SKIP")
        # Giảm đột ngột & tăng đột ngột
        self.assertEqual(core_dq.evaluate_volume({"rows_inserted": 6000}, hist)["status"], "FAIL")
        self.assertEqual(core_dq.evaluate_volume({"rows_inserted": 18000}, hist)["status"], "FAIL")

    def test_03_dq03_completeness_dq04_uniqueness_dq05_validity_zero_denom_guard(self):
        # DQ-03: NULL, empty string, default value, missing partition, partial batch, zero denominator
        self.assertEqual(core_dq.evaluate_completeness({"empty_string_rate": 0.12, "denominator": 1000})["status"], "FAIL")
        self.assertEqual(core_dq.evaluate_completeness({"default_value_rate": 0.08, "denominator": 1000})["status"], "FAIL")
        self.assertEqual(core_dq.evaluate_completeness({"missing_partitions": ["2026-12-20"]})["status"], "FAIL")
        self.assertEqual(core_dq.evaluate_completeness({"batch_completeness_ratio": 0.72})["status"], "FAIL")
        self.assertEqual(core_dq.evaluate_completeness({"null_rate": 0.0, "denominator": 0})["status"], "SKIP")
        # DQ-04: PK, composite, cross-partition, retry, zero denom
        self.assertEqual(core_dq.evaluate_uniqueness({"duplicate_count": 3, "total_rows": 5000, "key_type": "composite_key"})["status"], "FAIL")
        self.assertEqual(core_dq.evaluate_uniqueness({"cross_partition_dup_count": 5, "total_rows": 5000, "key_type": "cross_partition"})["status"], "FAIL")
        self.assertEqual(core_dq.evaluate_uniqueness({"duplicate_count": 0, "total_rows": 0})["status"], "SKIP")
        # DQ-05: format, range, negative, multi-column, precision/scale
        self.assertEqual(core_dq.evaluate_validity({"invalid_count": 50, "denominator": 1000, "rule_type": "multi_column"})["status"], "FAIL")
        self.assertEqual(core_dq.evaluate_validity({"invalid_count": 0, "denominator": 1000, "rule_type": "precision_scale"})["status"], "PASS")
        self.assertEqual(core_dq.evaluate_validity({"invalid_count": 1, "denominator": 0})["status"], "SKIP")

    def test_04_dq06_consistency_dq07_referential_pushdown_and_real_engine_integration(self):
        # DQ-06 Consistency
        self.assertEqual(core_dq.evaluate_consistency({"conflict_count": 15, "denominator": 1000, "consistency_type": "fx_unit_mismatch"})["status"], "FAIL")
        self.assertEqual(core_dq.evaluate_consistency({"conflict_count": 0, "denominator": 1000, "consistency_type": "cross_table"})["status"], "PASS")
        # DQ-07 Referential: orphan, late arriving grace, join fan-out 1-N
        self.assertEqual(core_dq.evaluate_referential_integrity({"orphan_count": 20, "denominator": 1000, "ri_type": "orphan"})["status"], "FAIL")
        self.assertEqual(core_dq.evaluate_referential_integrity({"orphan_count": 20, "denominator": 1000, "late_arriving_grace_active": True})["status"], "WARN")
        self.assertEqual(core_dq.evaluate_referential_integrity({"join_ratio": 1.45})["status"], "FAIL")
        # SQL push-down an toàn R-05
        sql = core_dq.build_core_dq_pushdown_sql("postgresql", "fact_tx", "uniqueness_composite", key_columns=["tx_id", "biz_date"])
        self.assertIn('"fact_tx"', sql)
        with self.assertRaises(ValueError):
            core_dq.build_core_dq_pushdown_sql("postgresql", "fact_tx; DROP TABLE x", "completeness_null_empty", column="a")

        # Tích hợp thật qua dq_ew.Engine + kiểm tra rollback khi cờ spm04.dq_core_dimensions=False
        eng_off = Engine()
        self.addCleanup(eng_off.con.close)
        mon = {"monitor_id": "M.CONS", "met_id": "MET-C", "alert_codes": "DQ-06", "table_name": "raw_giao_dich",
               "column_name": "", "metric": "consistency_check", "segment_key": "", "method": "DQ_CONSISTENCY",
               "seasonality": "none", "severity": "Cao", "tiers": "1|2", "consecutive_n": "1", "params": {}}
        eng_off.monitors.append(mon)
        eng_off.by_key[("raw_giao_dich", "", "consistency_check")].append(mon)
        eng_off.set_state("M.CONS", mode="ACTIVE")
        pt = {"table_name": "raw_giao_dich", "column_name": "", "metric": "consistency_check", "segment_key": "",
              "observed_for": "2026-12-20", "collected_at": "2026-12-20T06:00:00", "value": 15.0,
              "denominator": 1000, "payload": json.dumps({"conflict_count": 15, "denominator": 1000, "consistency_type": "cross_table"}),
              "is_final": 1, "injected": ""}
        res_off = eng_off.evaluate(pt)
        self.assertEqual(res_off[0]["status"], "SKIP")

        eng_on = Engine()
        self.addCleanup(eng_on.con.close)
        eng_on.d["spm04"]["dq_core_dimensions"] = True
        eng_on.monitors.append(mon)
        eng_on.by_key[("raw_giao_dich", "", "consistency_check")].append(mon)
        eng_on.set_state("M.CONS", mode="ACTIVE")
        res_on = eng_on.evaluate(pt)
        self.assertEqual(res_on[0]["status"], "FAIL")
        self.assertIsNotNone(res_on[0]["incident_id"])


if __name__ == "__main__":
    unittest.main()
