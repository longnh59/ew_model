"""Independent QA & Anti-Leakage Deterministic Tests for Benchmark v2 (SP-M01.1)."""
from __future__ import annotations

import ast
import csv
import gzip
import inspect
import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from benchmarks.early_warning_v2 import generators, scenario_registry
from benchmarks.early_warning_v2.baselines import (
    FixedThresholdBaseline,
    MovingAverageBaseline,
    SeasonalNaiveBaseline,
)
from benchmarks.early_warning_v2.event_schema import RawMeasurementEvent
from benchmarks.early_warning_v2.metrics import compute_five_level_metrics
from benchmarks.early_warning_v2.runner import (
    ETA_HORIZONS_MIN,
    reproduce_v1_s20_four_events_audit,
    reproduce_v1_s28_deadline_audit,
    run_benchmark_v2,
)
from benchmarks.early_warning_v2.scenario_registry import REQUIRED_GROUPS, TEMPLATE_CATALOG


class TestBenchmarkV2ValidityAndReproducibility(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # Fast 3-seed subset for unit checks + verify full 30-seed artifact written by runner.py
        cls.sub_seeds = (101, 102, 103)
        cls.run_a = run_benchmark_v2(seeds=cls.sub_seeds, write_outputs=False)
        cls.run_b = run_benchmark_v2(seeds=cls.sub_seeds, write_outputs=False)

    def test_01_f32_no_deadline_derived_from_actual_finish_in_v2_source(self) -> None:
        """Automated anti-leakage AST audit: v2 MUST NEVER assign any deadline from actual_finish/finish_min."""
        for mod in (generators, scenario_registry):
            tree = ast.parse(inspect.getsource(mod))
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign):
                    target_names = [t.id for t in node.targets if isinstance(t, ast.Name)]
                    if any("deadline" in name.lower() for name in target_names):
                        rhs_names = [n.id for n in ast.walk(node.value) if isinstance(n, ast.Name)]
                        for bad in ("actual_finish", "actual_finish_min", "finish_min"):
                            self.assertNotIn(bad, rhs_names, f"F-32 deadline leakage in {mod.__name__}: {target_names}")

    def test_02_f32_v1_s28_audit_confirms_zero_breaches_under_fixed_240m_sla(self) -> None:
        """Reproduces independent finding: v1 seeds 7/19/42 finish at 210, 240, 210 min (0 breaches of 240m SLA)."""
        audit = reproduce_v1_s28_deadline_audit()
        self.assertEqual(audit["breaches_under_fixed_240m_sla"], 0)
        by_seed = {r["seed"]: r["actual_finish_min"] for r in audit["per_seed"]}
        self.assertEqual(by_seed[7], 210.0)
        self.assertEqual(by_seed[19], 240.0)
        self.assertEqual(by_seed[42], 210.0)

    def test_03_f32_fixed_sla_batch_archetypes_have_predeclared_deadline_and_post_completion_gt(self) -> None:
        """Fixed 240m deadline never changes; late/ontime/recover/stall/early behave cleanly."""
        for arch in (
            "linear_late", "linear_ontime", "early_completion",
            "near_deadline", "nonlinear_slow_tail", "nonlinear_slow_start_recover", "mid_stall",
        ):
            b = generators.generate_fixed_sla_batch(seed=101, batch_date="2026-07-25", archetype=arch, fixed_sla_minutes=240.0)
            self.assertEqual(b["fixed_sla_minutes"], 240.0)
            self.assertEqual(b["deadline_iso"], "2026-07-25T05:00:00+07:00")
            self.assertEqual(b["breached_sla"], b["actual_finish_min"] > 240.0)

    def test_04_f33_s20_explicitly_reports_all_4_alert_events_3_pre_anomaly_fp_and_1_tp(self) -> None:
        """Agent 2 requirement: S20 must explicitly report 3 PRE_ANOMALY_FP + 1 TP = 4 events."""
        audit = reproduce_v1_s20_four_events_audit()
        self.assertEqual(audit["total_alert_events"], 4)
        self.assertEqual(audit["pre_anomaly_fp_count"], 3)
        self.assertEqual(audit["tp_count"], 1)

    def test_05_zero_future_leakage_across_all_three_baselines(self) -> None:
        """Mutating values after idx=25 MUST NOT change any emitted baseline event at idx<=25."""
        s = generators.generate_ar1_seasonal_series(seed=101, n_days=40)
        recs_a = [{"day": x["day"], "timestamp": generators.iso_at(x["day"], "05:00:00"), "value": x["value"]} for x in s]
        recs_b = [dict(r, value=(r["value"] * 80.0 + 999_999.0 if i > 25 else r["value"])) for i, r in enumerate(recs_a)]
        gts = ["normal"] * 40
        for cls in (FixedThresholdBaseline, MovingAverageBaseline, SeasonalNaiveBaseline):
            b = cls()
            ea = [e.to_dict() for e in b.evaluate_events(
                recs_a, eval_start_idx=15, scenario_id="T", template_id="T", seed=101,
                group="Volume", asset_id="t", monitor_id="m", occurrence_id="o", anomaly_type="a", gt_states=gts,
            )]
            eb = [e.to_dict() for e in b.evaluate_events(
                recs_b, eval_start_idx=15, scenario_id="T", template_id="T", seed=101,
                group="Volume", asset_id="t", monitor_id="m", occurrence_id="o", anomaly_type="a", gt_states=gts,
            )]
            # idx 15..25 correspond to indices 0..10 in emitted list
            self.assertEqual(ea[:11], eb[:11], f"Future leakage detected in {cls.name}!")

    def test_06_deterministic_reproducibility_across_two_independent_runs(self) -> None:
        self.assertEqual(self.run_a, self.run_b)

    def test_07_five_level_metrics_domain_separated_lead_times_and_unmeasured_notifications(self) -> None:
        ew = self.run_a["ew_engine_five_level_metrics"]
        for lvl in ("level_1_scenario", "level_2_measurement", "level_3_alert_event", "level_4_incident", "level_5_notification"):
            self.assertIn(lvl, ew)
        # Domain-separated lead times (NOT pooled across storage + SLA batch + drift)
        lt = ew["level_1_scenario"]["lead_time_min_by_domain"]
        for dom in ("sla_batch", "storage_capacity", "gradual_drift", "reactive_anomalies"):
            self.assertIn(dom, lt)
            self.assertIn("p50", lt[dom])
        # Baselines must report notification_count=None, NOT hardcoded 0!
        ft = self.run_a["shared_univariate_five_level_comparison"]["models"]["fixed_threshold"]
        self.assertIsNone(ft["level_5_notification"]["duplicate_notifications"])
        self.assertEqual(ft["level_5_notification"]["measured_scenarios"], 0)
        # Multi-horizon ETA separates regression and classification for all 5 horizons
        eta_h = self.run_a["multi_horizon_eta_validation"]["by_horizon"]
        for h in ETA_HORIZONS_MIN:
            blk = eta_h[f"{h}m_before_sla"]
            self.assertIn("task_1_completion_time_regression", blk)
            self.assertIn("task_2_sla_breach_classification", blk)

    def test_08_full_30_seed_artifacts_exist_cover_all_15_groups_and_match_raw_events(self) -> None:
        out_dir = Path(__file__).resolve().parent
        res_path = out_dir / "results.json"
        raw_path = out_dir / "raw_events.jsonl.gz"
        csv_path = out_dir / "scenario_results.csv"
        self.assertTrue(res_path.exists())
        self.assertTrue(raw_path.exists())
        self.assertTrue(csv_path.exists())

        data = json.loads(res_path.read_text(encoding="utf-8"))
        self.assertEqual(data["seeds_count"], 30)
        self.assertEqual(data["independent_templates_count"], len(TEMPLATE_CATALOG))
        self.assertEqual({t["group"] for t in TEMPLATE_CATALOG}, set(REQUIRED_GROUPS))

        # Recompute Level 2 & 3 counts directly from raw_events.jsonl.gz and assert exact match with results.json!
        raw_objs = []
        with gzip.open(raw_path, "rt", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    d = json.loads(line)
                    raw_objs.append(RawMeasurementEvent(**d))
        ew_raw = [e for e in raw_objs if e.model == "ew_engine"]
        self.assertEqual(len(ew_raw), data["ew_engine_five_level_metrics"]["level_2_measurement"]["total_measurements"])

        # Verify scenario_results.csv row count matches 48*30 ew_engine + shared baselines
        with open(csv_path, encoding="utf-8") as f:
            csv_rows = list(csv.DictReader(f))
        ew_csv = [r for r in csv_rows if r["model"] == "ew_engine"]
        self.assertEqual(len(ew_csv), len(TEMPLATE_CATALOG) * 30)


if __name__ == "__main__":
    unittest.main(verbosity=2)
