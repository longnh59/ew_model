"""Deterministic verification suite for SP-M01 Independent Benchmark."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from benchmarks.early_warning.baselines import (
    FixedThresholdBaseline,
    MovingAverageBaseline,
    SeasonalNaiveBaseline,
)
from benchmarks.early_warning.generators import generate_ar1_seasonal_series
from benchmarks.early_warning.runner import DEFAULT_SEEDS, run_benchmark
from benchmarks.early_warning.scenarios import REQUIRED_GROUPS, run_all_scenarios

REQUIRED_SCENARIO_FIELDS = (
    "scenario_id",
    "group",
    "business_case",
    "input_summary",
    "ground_truth",
    "anomaly_start",
    "actual_breach_at",
    "first_alert_at",
    "deadline",
    "lead_time_min",
    "method_used",
    "expected_outcome",
    "actual_outcome",
    "passed",
    "deviation_reason",
)


class TestEarlyWarningBenchmark(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.result = run_benchmark(seeds=DEFAULT_SEEDS, write_output=True)

    def test_minimum_30_scenarios_and_all_15_groups_covered(self) -> None:
        scens = self.result["canonical_scenarios"]
        self.assertGreaterEqual(len(scens), 30)
        groups_present = {s["group"] for s in scens}
        self.assertEqual(groups_present, set(REQUIRED_GROUPS))
        self.assertEqual(len(REQUIRED_GROUPS), 15)
        # Ensure clean normal controls exist alongside anomalies
        anomalies = [s for s in scens if s["ground_truth"] == "anomaly"]
        normals = [s for s in scens if s["ground_truth"] == "normal"]
        self.assertGreaterEqual(len(anomalies), 20)
        self.assertGreaterEqual(len(normals), 8)

    def test_every_scenario_contains_all_required_audit_fields(self) -> None:
        ids = set()
        for s in self.result["canonical_scenarios"]:
            for field in REQUIRED_SCENARIO_FIELDS:
                self.assertIn(field, s, f"Missing {field} in {s.get('scenario_id')}")
            self.assertNotIn(s["scenario_id"], ids, f"Duplicate ID {s['scenario_id']}")
            ids.add(s["scenario_id"])

    def test_walk_forward_baselines_have_zero_future_leakage(self) -> None:
        """Mutating future values after t=25 MUST NOT change predictions/status at t<=25."""
        base = [x["value"] for x in generate_ar1_seasonal_series(seed=7, n_days=40)]
        mutated = list(base)
        for i in range(26, 40):
            mutated[i] = base[i] * 50.0 + 999_999.0

        for cls in (FixedThresholdBaseline, MovingAverageBaseline, SeasonalNaiveBaseline):
            b = cls()
            r1 = b.evaluate_series(base)
            r2 = b.evaluate_series(mutated)
            self.assertEqual(r1[:26], r2[:26], f"Future leakage detected in {cls.name}!")

    def test_deterministic_reproducibility_for_same_seed(self) -> None:
        run_a = run_all_scenarios(seed=7)
        run_b = run_all_scenarios(seed=7)
        self.assertEqual(run_a, run_b)

    def test_detection_and_forecasting_metrics_are_strictly_separated(self) -> None:
        det = self.result["detection_metrics"]["aggregated_across_seeds"]
        fc = self.result["forecasting_metrics"]
        for k in ("precision", "recall", "f1_score", "false_positive_rate", "false_negative_rate", "p1_missed_rate"):
            self.assertIn(k, det)
            self.assertNotIn("mae", det)
            self.assertNotIn("rmse", det)
        for method_metrics in fc["timeseries_1step_walk_forward"].values():
            self.assertIn("mae", method_metrics)
            self.assertIn("rmse", method_metrics)
            self.assertGreater(method_metrics["n"], 0)
        for reg in ("linear_batches", "nonlinear_tail_batches"):
            self.assertIn("linear_eta_oos", fc["batch_eta_remaining_min_walk_forward"][reg])
            self.assertIn("ml_eta_oos", fc["batch_eta_remaining_min_walk_forward"][reg])

    def test_predictive_vs_reactive_distinction_is_explicit(self) -> None:
        by_id = {s["scenario_id"]: s for s in self.result["canonical_scenarios"]}
        # S27 (ETA) and S30 (DAYS_LEFT) must have strictly positive lead_time_min (alert BEFORE breach)
        self.assertIsNotNone(by_id["S27"]["lead_time_min"])
        self.assertGreater(by_id["S27"]["lead_time_min"], 0.0)
        self.assertIsNotNone(by_id["S30"]["lead_time_min"])
        self.assertGreater(by_id["S30"]["lead_time_min"], 0.0)
        # S03 (MAD sudden NULL) and S10 (RULE duplicate) are reactive (lead_time_min <= 0)
        self.assertLessEqual(by_id["S03"]["lead_time_min"], 0.0)
        self.assertLessEqual(by_id["S10"]["lead_time_min"], 0.0)

    def test_machine_readable_results_json_written_and_valid(self) -> None:
        out_path = Path(__file__).resolve().parent / "results.json"
        self.assertTrue(out_path.exists())
        data = json.loads(out_path.read_text(encoding="utf-8"))
        self.assertEqual(data["benchmark_version"], "SP-M01-v1")
        self.assertEqual(data["seeds"], list(DEFAULT_SEEDS))
        self.assertEqual(len(data["canonical_scenarios"]), 37)


if __name__ == "__main__":
    unittest.main()
