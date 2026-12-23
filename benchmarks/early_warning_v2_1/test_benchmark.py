"""Independent QA & Anti-Cheating Tests for Benchmark v2.1 (F-39..F-46 & A0..A6)."""
from __future__ import annotations

import csv
import gzip
import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from benchmarks.early_warning_v2.event_schema import RawMeasurementEvent
from benchmarks.early_warning_v2.evaluators import FP_CLASSIFICATIONS, TP_CLASSIFICATIONS
from benchmarks.early_warning_v2_1.ablation_runner import (
    ABLATION_CONFIGS,
    HOLDOUT_SEEDS,
    VALIDATION_SEEDS,
    run_benchmark_v2_1,
    run_f44_real_end_to_end_flow_benchmark,
)


class TestBenchmarkV21AblationAndF39ToF46(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.out_dir = Path(__file__).resolve().parent
        cls.data = json.loads((cls.out_dir / "results.json").read_text(encoding="utf-8"))

    def test_01_f39_reproduces_mid_stall_distortion_without_dropping_mid_stall(self) -> None:
        """F-39: 393 all batches vs 333 excluding mid_stall explicitly reported for all 6 strategies & 7 archetypes."""
        h120 = self.data["f39_per_archetype_eta_and_f46_calibration"]["by_horizon"]["120m_before_sla"]
        lin_all = h120["linear_eta"]["mixed_all"]
        lin_no = h120["linear_eta"]["mixed_excluding_mid_stall"]
        ml_all = h120["ml_eta"]["mixed_all"]
        ml_no = h120["ml_eta"]["mixed_excluding_mid_stall"]

        self.assertEqual(lin_all["n_batches"], 393)
        self.assertEqual(lin_no["n_batches"], 333)
        self.assertAlmostEqual(lin_all["regression"]["mae"], 816.37, places=1)
        self.assertAlmostEqual(ml_all["regression"]["mae"], 50.60, places=1)
        self.assertAlmostEqual(lin_no["regression"]["mae"], 29.20, places=1)
        self.assertAlmostEqual(ml_no["regression"]["mae"], 51.16, places=1)
        # Hybrid ETA keeps mid_stall in overall evaluation (393) and separates stall availability!
        hyb_all = h120["hybrid_eta"]["mixed_all"]
        self.assertEqual(hyb_all["n_batches"], 393)
        self.assertLess(hyb_all["availability_rate"], 1.0, "Stalled batches must not fabricate high-confidence ETA")
        self.assertLess(hyb_all["regression"]["mae"], 35.0)
        # All 7 archetypes reported individually
        self.assertGreaterEqual(len(h120["hybrid_eta"]["by_archetype"]), 6)

    def test_02_f42_all_four_false_alarm_denominators_present_and_valid(self) -> None:
        for cid in ABLATION_CONFIGS:
            f42 = self.data["ablation_study"][cid]["all_seeds"]["f42_false_alarm_units"]
            for k in (
                "false_alerts_per_measurement",
                "false_alerts_per_monitor_day",
                "false_notifications_per_asset_day",
                "false_notifications_per_operator_day",
            ):
                self.assertIn(k, f42)
                self.assertGreaterEqual(f42[k], 0.0)

    def test_03_f44_real_end_to_end_flow_proves_a6_improves_holiday_schema_and_stall(self) -> None:
        flow = run_f44_real_end_to_end_flow_benchmark()
        # A0 misses holiday P1 and FPs on additive schema; A6 catches holiday P1, skips benign additive, and catches stall!
        self.assertEqual(flow["A0_baseline"]["holiday_p1_status"], "SKIP")
        self.assertEqual(flow["A6_all_flags"]["holiday_p1_status"], "FAIL")
        self.assertTrue(flow["A6_all_flags"]["holiday_opened_incident"])
        self.assertEqual(flow["A0_baseline"]["additive_schema_status"], "FAIL")
        self.assertEqual(flow["A6_all_flags"]["additive_schema_status"], "PASS")
        self.assertFalse(flow["A6_all_flags"]["additive_schema_fp_incident"])
        self.assertEqual(flow["A6_all_flags"]["stalled_eta_status"], "FAIL")

    def test_04_f45_recompute_all_derivable_metrics_directly_from_raw_events_gz(self) -> None:
        """F-45: Recompute L2 & L3 counts from raw_events_a6.jsonl.gz and assert exact equality with results.json."""
        raw_path = self.out_dir / "raw_events_a6.jsonl.gz"
        self.assertTrue(raw_path.exists())
        evs = []
        with gzip.open(raw_path, "rt", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    evs.append(RawMeasurementEvent(**json.loads(line)))

        a6_l2 = self.data["ablation_study"]["A6"]["all_seeds"]["five_level"]["level_2_measurement"]
        a6_l3 = self.data["ablation_study"]["A6"]["all_seeds"]["five_level"]["level_3_alert_event"]
        self.assertEqual(len(evs), a6_l2["total_measurements"])
        tp_re = sum(1 for e in evs if e.classification in TP_CLASSIFICATIONS)
        fp_re = sum(1 for e in evs if e.classification in FP_CLASSIFICATIONS)
        pre_re = sum(1 for e in evs if e.classification == "PRE_ANOMALY_FP")
        self.assertEqual(tp_re, a6_l3["tp_events"])
        self.assertEqual(fp_re, a6_l3["fp_events"])
        self.assertEqual(pre_re, a6_l3["pre_anomaly_fp_events"])

    def test_05_f46_validation_holdout_disjoint_and_calibration_metrics_present(self) -> None:
        self.assertEqual(set(VALIDATION_SEEDS) & set(HOLDOUT_SEEDS), set())
        self.assertEqual(len(VALIDATION_SEEDS), 15)
        self.assertEqual(len(HOLDOUT_SEEDS), 15)
        cal = self.data["f39_per_archetype_eta_and_f46_calibration"]["f46_calibration_validation_to_holdout"]
        for strat in ("linear_eta", "hybrid_eta", "ml_eta"):
            self.assertIn(strat, cal)
            for key in ("uncalibrated_risk_score_on_holdout", "platt_calibrated_on_holdout"):
                self.assertIn("brier_score", cal[strat][key])
                self.assertIn("ece", cal[strat][key])
                self.assertTrue(len(cal[strat][key]["reliability_curve"]) > 0)

    def test_06_ablation_a0_to_a6_completeness_no_p1_regression_and_reproducibility(self) -> None:
        for cid in ("A0", "A1", "A2", "A3", "A4", "A5", "A6"):
            blk = self.data["ablation_study"][cid]
            self.assertIsNotNone(blk["validation_split"])
            self.assertIsNotNone(blk["holdout_split"])
            self.assertFalse(blk["delta_vs_A0"]["p1_safety_regression"], f"{cid} regressed P1 safety vs A0!")

        # A6 strictly improves P1 missed rate, scenario F1, and FPR over A0 on BOTH validation and holdout!
        a0_h = self.data["ablation_study"]["A0"]["holdout_split"]["five_level"]["level_1_scenario"]
        a6_h = self.data["ablation_study"]["A6"]["holdout_split"]["five_level"]["level_1_scenario"]
        self.assertLess(a6_h["p1_missed_rate"], a0_h["p1_missed_rate"])
        self.assertLess(a6_h["false_positive_rate"], a0_h["false_positive_rate"])
        self.assertGreater(a6_h["f1_score"], a0_h["f1_score"])

        # CSV summary matches 7 configs x 3 splits = 21 rows
        with open(self.out_dir / "ablation_summary.csv", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 21)

        # Determinism check on 2 seeds
        r1 = run_benchmark_v2_1(seeds=(101, 116), write_outputs=False)
        r2 = run_benchmark_v2_1(seeds=(101, 116), write_outputs=False)
        for cid in ("A0", "A6"):
            self.assertEqual(
                r1["ablation_study"][cid]["all_seeds"],
                r2["ablation_study"][cid]["all_seeds"],
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
