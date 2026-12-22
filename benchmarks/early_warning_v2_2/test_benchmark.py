"""SP-M02.1 Agent 6 — Independent QA & Raw-Event Audit Tests for Benchmark v2.2 (F-47..F-52)."""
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

from benchmarks.early_warning_v2_2.holdout_generator import (
    OBSERVED_FROZEN_SEEDS,
    SEALED_HOLDOUT_SEEDS,
    build_holdout_manifest,
)
from benchmarks.early_warning_v2_2.metrics_v2_2 import compute_six_layer_metrics
from benchmarks.early_warning_v2_2.runner import run_benchmark_v2_2


class TestBenchmarkV22ParityPrecisionAndHoldout(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.out_dir = Path(__file__).resolve().parent
        cls.data = json.loads((cls.out_dir / "results.json").read_text(encoding="utf-8"))

    def test_01_f47_f50_independent_a0_a6_baselines_and_zero_engine_divergence(self) -> None:
        """Verify real-Engine A0/A6 420-run baselines and 0 benchmark-vs-engine divergence for B2..B5."""
        ab = self.data["ablation_real_engine_observed"]
        a0_op = ab["A0"]["layers"]["layer_4_incident_creation"]
        a6_op = ab["A6"]["layers"]["layer_4_incident_creation"]
        self.assertEqual((a0_op["tp"], a0_op["fp"], a0_op["fn"]), (174, 70, 26))
        self.assertEqual((a6_op["tp"], a6_op["fp"], a6_op["fn"]), (198, 70, 2))
        for cid in ("B2", "B3_shadow", "B3", "B4", "B5"):
            self.assertEqual(ab[cid]["benchmark_vs_engine_divergences"], 0, f"{cid} had parity divergence!")
        # Shadow mode default must preserve exact B2 active P1 behavior
        self.assertEqual(
            ab["B3_shadow"]["layers"]["layer_4_incident_creation"],
            ab["B2"]["layers"]["layer_4_incident_creation"],
        )

    def test_02_f48_fair_five_horizon_eta_comparison_and_medae_present(self) -> None:
        """Verify all 5 horizons & 6 strategies have MAE, RMSE, MedAE and fixed Linear 120m TP=193/FN=3."""
        f48 = self.data["f48_fair_five_horizon_eta"]
        for h in ("120m_before_sla", "90m_before_sla", "60m_before_sla", "30m_before_sla", "15m_before_sla"):
            self.assertIn(h, f48)
            for strat in ("linear_eta", "smoothed_eta", "robust_rolling_median_eta", "stall_detector", "ml_eta", "hybrid_eta"):
                blk = f48[h][strat]
                self.assertIn("medae", blk["regression"])
                self.assertIn("availability_rate", blk)
                self.assertIn("false_alarm_rate", blk["classification"])
        lin120 = f48["120m_before_sla"]["linear_eta"]["classification"]
        self.assertEqual((lin120["tp"], lin120["fp"], lin120["fn"]), (193, 69, 3))

    def test_03_f49_recovery_aware_cuts_slow_start_p1_fp_without_hurting_slow_tail(self) -> None:
        """Verify B5 cuts slow-start recovery P1 FP by >=50% and keeps slow-tail recall >= A6."""
        ab = self.data["ablation_real_engine_observed"]
        a6_ss = ab["A6"]["by_archetype"]["nonlinear_slow_start_recover"]["p1_notifications"]
        b5_ss = ab["B5"]["by_archetype"]["nonlinear_slow_start_recover"]["p1_notifications"]
        self.assertEqual(a6_ss, 60)
        self.assertLessEqual(b5_ss, 30, "B5 must reduce slow-start recovery P1 FPs by at least 50%")
        a6_tail = ab["A6"]["by_archetype"]["nonlinear_slow_tail"]["operational_confusion"]["recall"]
        b5_tail = ab["B5"]["by_archetype"]["nonlinear_slow_tail"]["operational_confusion"]["recall"]
        self.assertGreaterEqual(b5_tail, a6_tail)

    def test_04_f51_distinct_operator_day_denominator_and_six_subcategories(self) -> None:
        """F-51: Verify distinct (operator_id, date) denominator & all 6 false-notification subcategories."""
        f51 = self.data["f51_operator_day_false_notifications"]
        for cid in ("A0", "A6", "B2", "B3", "B5"):
            blk = f51[cid]
            self.assertEqual(blk["denominator_method"], "distinct_active_operator_date_pairs_from_shift_roster")
            self.assertEqual(blk["distinct_operator_days"], 80)
            self.assertEqual(
                set(blk["false_notifications_by_category"].keys()),
                {"pre_anomaly", "post_recovery", "normal_day", "multi_notification_incident", "post_escalation", "post_retry"},
            )
            self.assertEqual(sum(blk["false_notifications_by_category"].values()), blk["false_notifications_total"])
        self.assertLess(f51["B5"]["false_notifications_per_operator_day"], f51["A6"]["false_notifications_per_operator_day"])

    def test_05_f52_sealed_holdout_disjoint_manifest_locked_and_evaluated(self) -> None:
        """F-52: Holdout seeds 501..530 strictly disjoint from observed frozen seeds & manifest SHA-256 valid."""
        self.assertTrue(set(OBSERVED_FROZEN_SEEDS).isdisjoint(set(SEALED_HOLDOUT_SEEDS)))
        manifest_file = json.loads((self.out_dir / "holdout_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest_file["sha256_lock"], build_holdout_manifest()["sha256_lock"])
        self.assertEqual(manifest_file["total_holdout_batches"], 300)
        sh = self.data["sealed_holdout_real_engine"]
        for cid in ("A0", "A6", "B2", "B5"):
            self.assertEqual(sh[cid]["n_batches"], 300)
            if cid in ("B2", "B5"):
                self.assertEqual(sh[cid]["benchmark_vs_engine_divergences"], 0)

    def test_06_direct_raw_event_recomputation_and_determinism(self) -> None:
        """Agent 6: Recompute ALL operational layers directly from raw_events_v2_2.jsonl.gz and verify determinism."""
        raw_path = self.out_dir / "raw_events_v2_2.jsonl.gz"
        self.assertTrue(raw_path.exists())
        by_split_cfg: dict[tuple[str, str], list[dict]] = {}
        with gzip.open(raw_path, "rt", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                rec = json.loads(line)
                by_split_cfg.setdefault((rec["split"], rec["config_id"]), []).append(rec)

        # Verify every observed & sealed_holdout config matches results.json EXACTLY across all 6 layers!
        for cid, blk in self.data["ablation_real_engine_observed"].items():
            recs = by_split_cfg[("observed", cid)]
            self.assertEqual(len(recs), blk["n_batches"])
            recomp = compute_six_layer_metrics(recs)
            self.assertEqual(recomp, blk["layers"], f"Raw event mismatch on observed/{cid}")
        for cid, blk in self.data["sealed_holdout_real_engine"].items():
            recs = by_split_cfg[("sealed_holdout", cid)]
            self.assertEqual(len(recs), blk["n_batches"])
            recomp = compute_six_layer_metrics(recs)
            self.assertEqual(recomp, blk["layers"], f"Raw event mismatch on sealed_holdout/{cid}")

        with open(self.out_dir / "ablation_summary.csv", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 14)  # 8 observed + 6 sealed holdout

        # Deterministic reproducibility on 2 seeds
        r1 = run_benchmark_v2_2(observed_seeds=(101, 201), holdout_seeds=(501,), write_outputs=False)
        r2 = run_benchmark_v2_2(observed_seeds=(101, 201), holdout_seeds=(501,), write_outputs=False)
        for cid in ("A0", "A6", "B2", "B5"):
            self.assertEqual(
                r1["ablation_real_engine_observed"][cid]["layers"],
                r2["ablation_real_engine_observed"][cid]["layers"],
            )
            self.assertEqual(
                r1["sealed_holdout_real_engine"][cid]["layers"],
                r2["sealed_holdout_real_engine"][cid]["layers"],
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
