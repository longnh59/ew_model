"""SP-M02 Agent 3 — Unit & Anti-Cheating Tests for Hybrid ETA, Stall Detection & Calibration."""
import inspect
import sys
import unittest
from pathlib import Path

DQ_EW_DIR = Path(__file__).resolve().parent
if str(DQ_EW_DIR) not in sys.path:
    sys.path.insert(0, str(DQ_EW_DIR))

import engine as dq_engine
import eta_strategy


class TestSPM02HybridEtaAndStall(unittest.TestCase):
    def test_01_f43_no_archetype_scenario_or_gt_routing_in_eta_strategy(self):
        """F-43: Forbidden to route by archetype name, scenario ID, or ground truth."""
        src = inspect.getsource(eta_strategy)
        for forbidden in (
            "nonlinear_slow_tail", "slow_start_recover", "mid_stall", "near_deadline",
            "V2-S28", "V2-S39", "V2-S40", "breached_sla", "ground_truth",
        ):
            self.assertNotIn(forbidden, src, f"F-43 violation: found {forbidden} in eta_strategy.py")

    def test_02_stall_detector_flags_risk_without_fabricating_high_confidence_eta(self):
        """When near-zero records arrive, detect stall separately and return eta_remaining_min=None."""
        cps = [
            {"elapsed_min": 30.0, "loaded": 180_000.0, "total": 1_000_000.0, "rate_per_s": 100.0},
            {"elapsed_min": 60.0, "loaded": 360_000.0, "total": 1_000_000.0, "rate_per_s": 100.0},
            {"elapsed_min": 90.0, "loaded": 363_000.0, "total": 1_000_000.0, "rate_per_s": 1.8},
            {"elapsed_min": 120.0, "loaded": 366_000.0, "total": 1_000_000.0, "rate_per_s": 1.5},
        ]
        res = eta_strategy.predict_eta_strategy(cps, expected_total=1_000_000.0, fixed_sla_min=240.0, strategy="hybrid_eta")
        self.assertTrue(res["stall_detected"])
        self.assertIsNone(res["eta_remaining_min"], "Stall must NOT fabricate high-confidence ETA")
        self.assertFalse(res["available"])
        self.assertEqual(res["eta_confidence"], "LOW_STALLED")
        self.assertTrue(res["breach_predicted"])
        self.assertEqual(res["status"], "FAIL")

    def test_03_all_six_candidate_strategies_and_deceleration_tail_sensitivity(self):
        """All 6 strategies run cleanly; mid/late sharp deceleration triggers immediate current_rate."""
        cps = [
            {"elapsed_min": 30.0, "loaded": 210_000.0, "total": 1_000_000.0, "rate_per_s": 115.0},
            {"elapsed_min": 60.0, "loaded": 420_000.0, "total": 1_000_000.0, "rate_per_s": 115.0},
            {"elapsed_min": 90.0, "loaded": 620_000.0, "total": 1_000_000.0, "rate_per_s": 110.0},
            {"elapsed_min": 120.0, "loaded": 665_000.0, "total": 1_000_000.0, "rate_per_s": 25.0},
        ]
        for strat in ("linear_eta", "smoothed_eta", "robust_rolling_median_eta", "stall_detector", "ml_eta", "hybrid_eta"):
            out = eta_strategy.predict_eta_strategy(cps, expected_total=1_000_000.0, fixed_sla_min=240.0, strategy=strat)
            self.assertIn("breach_risk_score", out)
            self.assertIn("status", out)
        hyb = eta_strategy.predict_eta_strategy(cps, expected_total=1_000_000.0, fixed_sla_min=240.0, strategy="hybrid_eta")
        self.assertEqual(hyb["selected_method"], "deceleration_current_rate")
        self.assertTrue(hyb["breach_predicted"])
        self.assertGreater(hyb["eta_remaining_min"], 200.0)

    def test_04_f46_empirical_calibrator_and_calibration_metrics_brier_ece_reliability(self):
        """F-46: Platt calibrator fits on validation scores and produces Brier, ECE & reliability curve."""
        val_scores = [0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95] * 4
        val_labels = [0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1] * 4
        cal = eta_strategy.EmpiricalRiskCalibrator().fit(val_scores, val_labels)
        self.assertTrue(cal.fitted)
        cal_probs = [cal.predict_probability(s) for s in val_scores]
        raw_m = eta_strategy.calibration_metrics(val_scores, val_labels)
        cal_m = eta_strategy.calibration_metrics(cal_probs, val_labels)
        self.assertIsNotNone(raw_m["brier_score"])
        self.assertIsNotNone(raw_m["ece"])
        self.assertTrue(len(raw_m["reliability_curve"]) > 0)
        self.assertLessEqual(cal_m["brier_score"], raw_m["brier_score"])

    def test_05_engine_hybrid_eta_flag_and_instant_rollback(self):
        """Engine with hybrid_eta_stall=True detects stall as FAIL; flag=False reverts to legacy WARN/ETA."""
        for enabled, expect_detail_tag in ((True, "[HYBRID:"), (False, "ETA ")):
            eng = dq_engine.Engine(feature_flags={"hybrid_eta_stall": enabled})
            try:
                eng.ingest({
                    "table_name": "raw_giao_dich", "metric": "load_progress",
                    "observed_for": "2026-08-20", "collected_at": "2026-08-21T01:30:00+07:00",
                    "value": 100_000.0, "payload": {"rate": 50.0, "expected_total": 1_000_000.0},
                })
                eng.ingest({
                    "table_name": "raw_giao_dich", "metric": "load_progress",
                    "observed_for": "2026-08-20", "collected_at": "2026-08-21T02:30:00+07:00",
                    "value": 101_000.0, "payload": {"rate": 0.5, "expected_total": 1_000_000.0},
                })
                eng.replay(now="2026-08-21T02:30:00+07:00", refresh_ml=False)
                row = eng.con.execute(
                    "SELECT status, detail FROM result WHERE monitor_id='LW04.raw.eta' ORDER BY rowid DESC LIMIT 1"
                ).fetchone()
                self.assertIn(expect_detail_tag, row["detail"])
                if enabled:
                    self.assertEqual(row["status"], "FAIL")
            finally:
                eng.con.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
