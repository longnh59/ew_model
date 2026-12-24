"""Kiểm thử SP-M04 (Agent 3): 16 kịch bản DQ-08, DQ-14, DQ-15 & bảo vệ PII/mẫu nhỏ."""
import json
import unittest

import dq_statistical as st_dq
from engine import Engine


class TestSPM04StatisticalDQ(unittest.TestCase):
    def test_01_dq08_drift_mix_tail_cardinality_holiday_regime_migration_sparse(self):
        # 1. Tổng doanh thu không đổi nhưng cơ cấu sản phẩm đổi (PSI)
        r_mix = st_dq.evaluate_distribution_drift({
            "actual_distribution": {"A": 100, "B": 800, "C": 100},
            "expected_distribution": {"A": 600, "B": 200, "C": 200},
            "denominator": 1000,
        })
        self.assertEqual(r_mix["status"], "FAIL")
        self.assertIn("PSI_DISTRIBUTION_SHIFT", r_mix["reason_code"])

        # 8. Mean ổn định nhưng p95/p99 tăng mạnh
        r_tail = st_dq.evaluate_distribution_drift({
            "p95": 950.0, "p95_history": [200.0, 205.0, 198.0, 202.0, 201.0, 199.0],
            "denominator": 5000,
        })
        self.assertEqual(r_tail["status"], "FAIL")
        self.assertIn("TAIL_SHIFT_P95", r_tail["reason_code"])

        # 10. Ngày lễ hợp lệ (nới dải PSI hợp lệ -> PASS)
        r_hol = st_dq.evaluate_distribution_drift({
            "actual_distribution": {"A": 450, "B": 550},
            "expected_distribution": {"A": 600, "B": 400},
            "denominator": 1000,
            "is_holiday": True,
        })
        self.assertEqual(r_hol["status"], "PASS")

        # 11. Regime shift kéo dài
        r_reg = st_dq.evaluate_distribution_drift({"persistent_drift_days": 10, "denominator": 1000})
        self.assertEqual(r_reg["status"], "FAIL")
        self.assertIn("PROLONGED_REGIME_SHIFT", r_reg["reason_code"])

        # 12 & 16. Chính sách / migration đã duyệt -> PASS
        self.assertEqual(st_dq.evaluate_distribution_drift({"approved_policy_change": True})["status"], "PASS")
        self.assertEqual(st_dq.evaluate_distribution_drift({"approved_migration": True})["status"], "PASS")

        # 13. Dữ liệu thưa mẫu nhỏ -> SKIP
        self.assertEqual(st_dq.evaluate_distribution_drift({"actual_distribution": {"A": 5}, "expected_distribution": {"A": 10}, "denominator": 15})["status"], "SKIP")

        # 14 & 15. Bùng nổ cardinality & nhóm mới/mất nhóm
        r_card = st_dq.evaluate_distribution_drift({"cardinality_count": 500, "baseline_cardinality": 50, "denominator": 5000})
        self.assertEqual(r_card["status"], "FAIL")
        self.assertIn("CARDINALITY_EXPLOSION", r_card["reason_code"])
        r_cat = st_dq.evaluate_distribution_drift({
            "actual_distribution": {"A": 800, "NEW_X": 200},
            "expected_distribution": {"A": 800, "OLD_Y": 200},
            "denominator": 1000,
        })
        self.assertEqual(r_cat["status"], "FAIL")
        self.assertIn("CATEGORY_DISAPPEARED", r_cat["reason_code"])

    def test_02_dq14_coverage_simpsons_paradox_segment_null_small_sample_and_pii_hashing(self):
        # 4 & 5. Một tỉnh / một kênh bán biến mất dù tổng bình thường
        r_prov = st_dq.evaluate_data_coverage({
            "expected_segments": ["HN", "HCM", "LAO_CAI"],
            "segment_counts": {"HN": 50000, "HCM": 60000, "LAO_CAI": 0},
        })
        self.assertEqual(r_prov["status"], "FAIL")
        self.assertIn("SEGMENT_MISSING_OR_ZERO", r_prov["reason_code"])

        # 9. NULL tăng cục bộ ở 1 phân đoạn dù tổng bình thường + bảo vệ mẫu nhỏ & không rò PII
        r_null = st_dq.evaluate_data_coverage({
            "segment_null_rates": {"partner@secret.vn": 0.25, "tiny_seg": 0.90, "ok_seg": 0.01},
            "segment_denominators": {"partner@secret.vn": 500, "tiny_seg": 10, "ok_seg": 5000},
        })
        self.assertEqual(r_null["status"], "FAIL")
        self.assertNotIn("partner@secret.vn", r_null["detail"])  # Đã băm PII (R-25)
        self.assertNotIn("tiny_seg", r_null["detail"])  # Đã bỏ qua nhóm mẫu nhỏ

    def test_03_dq15_cross_metric_divergence_cusum_fail_rate_and_return_spike(self):
        # 2. Số GD tăng nhưng tổng doanh thu giảm
        r_tx_rev = st_dq.evaluate_cross_metric_anomaly({
            "metrics": {"tx_count": 12000, "revenue": 7000000},
            "baseline_metrics": {"tx_count": 10000, "revenue": 10000000},
        })
        self.assertEqual(r_tx_rev["status"], "FAIL")
        self.assertIn("TX_UP_REVENUE_DOWN", r_tx_rev["reason_code"])

        # 3. Khách hàng tăng nhưng GD thành công giảm
        r_cust = st_dq.evaluate_cross_metric_anomaly({
            "metrics": {"customer_count": 6000, "successful_tx_count": 3200},
            "baseline_metrics": {"customer_count": 5000, "successful_tx_count": 4800},
        })
        self.assertEqual(r_cust["status"], "FAIL")
        self.assertIn("CUSTOMER_UP_SUCCESS_TX_DOWN", r_cust["reason_code"])

        # 6. Tỷ lệ thất bại tăng dần (CUSUM)
        r_fail = st_dq.evaluate_cross_metric_anomaly({
            "failure_rate_series": [0.010, 0.011, 0.010, 0.012, 0.010, 0.018, 0.022, 0.027, 0.032, 0.038],
            "denominator": 5000,
        })
        self.assertIn(r_fail["status"], ("WARN", "FAIL"))
        self.assertIn("FAILURE_RATE_GRADUAL_RISE", r_fail["reason_code"])

        # 7. Tỷ lệ hoàn trả tăng bất thường (MAD)
        r_ret = st_dq.evaluate_cross_metric_anomaly({
            "return_rate": 0.14,
            "return_rate_history": [0.020, 0.022, 0.019, 0.021, 0.020, 0.023],
        })
        self.assertEqual(r_ret["status"], "FAIL")
        self.assertIn("RETURN_RATE_ABNORMAL_SPIKE", r_ret["reason_code"])

    def test_04_real_engine_wiring_and_rollback_flag(self):
        eng = Engine()
        self.addCleanup(eng.con.close)
        mon = {"monitor_id": "M.CROSS", "met_id": "MET-CM", "alert_codes": "DQ-15", "table_name": "raw_giao_dich",
               "column_name": "", "metric": "cross_metric", "segment_key": "", "method": "DQ_CROSS_METRIC",
               "seasonality": "none", "severity": "Cao", "tiers": "1|2", "consecutive_n": "1", "params": {}}
        eng.monitors.append(mon)
        eng.by_key[("raw_giao_dich", "", "cross_metric")].append(mon)
        eng.set_state("M.CROSS", mode="ACTIVE")
        pt = {"table_name": "raw_giao_dich", "column_name": "", "metric": "cross_metric", "segment_key": "",
              "observed_for": "2026-12-20", "collected_at": "2026-12-20T06:00:00", "value": 0.0, "denominator": 1000,
              "payload": json.dumps({"metrics": {"tx_count": 12000, "revenue": 7000000},
                                     "baseline_metrics": {"tx_count": 10000, "revenue": 10000000}}),
              "is_final": 1, "injected": ""}
        self.assertEqual(eng.evaluate(pt)[0]["status"], "SKIP")
        eng.d["spm04"]["dq_statistical"] = True
        res = eng.evaluate(pt)
        self.assertEqual(res[0]["status"], "FAIL")
        self.assertIsNotNone(res[0]["incident_id"])


if __name__ == "__main__":
    unittest.main()
