"""SP-M02.1 Agent 2 — Regression & Edge-Case Tests for F-48 ETA Strategy Correctness."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DQ_EW_DIR = Path(__file__).resolve().parent
for _p in (str(REPO_ROOT), str(DQ_EW_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import eta_strategy
from benchmarks.early_warning_v2.generators import SEEDS_30, generate_fixed_sla_batch_dataset


class TestSPM021EtaCorrectnessF48(unittest.TestCase):
    def test_01_f48_linear_eta_120m_consistent_with_eta_exceeding_deadline(self) -> None:
        """F-48: At 120m horizon (393 active batches), linear_eta must achieve TP=193, FP=69, FN=3 (0 silent stall-dropped breaches)."""
        tp = fp = tn = fn = 0
        inconsistent = 0
        for seed in SEEDS_30:
            batches = generate_fixed_sla_batch_dataset(
                seed=seed + 3000, n_batches=34, fixed_sla_minutes=240.0, start_date="2026-07-01"
            )
            for b in batches[20:]:
                cps = [cp for cp in b["checkpoints"][:-1] if cp["elapsed_min"] <= 120.0]
                if not cps:
                    continue
                actual_breach = 1 if b["actual_finish_min"] > 240.0 else 0
                pred = eta_strategy.predict_eta_strategy(
                    cps, expected_total=float(cps[-1]["total"]), fixed_sla_min=240.0, strategy="linear_eta"
                )
                self.assertTrue(pred["available"])
                self.assertEqual(pred["availability_state"], "AVAILABLE")
                expected_bp = (cps[-1]["elapsed_min"] + pred["eta_remaining_min"]) > 240.0
                if bool(pred["breach_predicted"]) != expected_bp:
                    inconsistent += 1
                bp = 1 if pred["breach_predicted"] else 0
                if actual_breach and bp:
                    tp += 1
                elif not actual_breach and bp:
                    fp += 1
                elif not actual_breach and not bp:
                    tn += 1
                else:
                    fn += 1

        self.assertEqual(inconsistent, 0, "predicted_finish_min and breach_predicted MUST always be consistent")
        self.assertEqual(tp, 193)
        self.assertEqual(fp, 69)
        self.assertEqual(fn, 3)

    def test_02_edge_cases_zero_near_zero_negative_missing_completed_lost_checkpoint(self) -> None:
        """Test all Agent 2 required edge cases: rate=0, near-0, negative, missing, finished, lost checkpoint."""
        # 1. rate = 0 -> linear/smoothed/median MUST return UNAVAILABLE, breach_predicted=None (NEVER False/PASS!)
        cps_zero = [{"elapsed_min": 60.0, "loaded": 100_000.0, "total": 1_000_000.0, "rate_per_s": 0.0}]
        for strat in ("linear_eta", "smoothed_eta", "robust_rolling_median_eta"):
            out = eta_strategy.predict_eta_strategy(cps_zero, expected_total=1_000_000.0, fixed_sla_min=240.0, strategy=strat)
            self.assertFalse(out["available"])
            self.assertEqual(out["availability_state"], "UNAVAILABLE")
            self.assertEqual(out["status"], "UNAVAILABLE")
            self.assertIsNone(out["breach_predicted"], f"{strat} must NOT silently assume no breach when rate=0")

        # 2. near-zero rate -> linear extrapolates & flags breach; stall_detector/hybrid flag STALLED_UNAVAILABLE
        cps_near0 = [
            {"elapsed_min": 30.0, "loaded": 150_000.0, "total": 1_000_000.0, "rate_per_s": 85.0},
            {"elapsed_min": 60.0, "loaded": 152_000.0, "total": 1_000_000.0, "rate_per_s": 1.2},
            {"elapsed_min": 90.0, "loaded": 154_000.0, "total": 1_000_000.0, "rate_per_s": 1.1},
        ]
        lin_n0 = eta_strategy.predict_eta_strategy(cps_near0, expected_total=1_000_000.0, fixed_sla_min=240.0, strategy="linear_eta")
        self.assertTrue(lin_n0["available"])
        self.assertTrue(lin_n0["breach_predicted"])
        self.assertGreater(lin_n0["predicted_finish_min"], 240.0)
        hyb_n0 = eta_strategy.predict_eta_strategy(cps_near0, expected_total=1_000_000.0, fixed_sla_min=240.0, strategy="hybrid_eta")
        self.assertEqual(hyb_n0["availability_state"], "STALLED_UNAVAILABLE")
        self.assertIsNone(hyb_n0["eta_remaining_min"])
        self.assertTrue(hyb_n0["breach_predicted"])
        self.assertEqual(hyb_n0["status"], "FAIL")

        # 3. negative rate -> UNAVAILABLE for ALL strategies
        cps_neg = [{"elapsed_min": 60.0, "loaded": 100_000.0, "total": 1_000_000.0, "rate_per_s": -12.0}]
        for strat in ("linear_eta", "smoothed_eta", "robust_rolling_median_eta", "stall_detector", "ml_eta", "hybrid_eta"):
            out = eta_strategy.predict_eta_strategy(cps_neg, expected_total=1_000_000.0, fixed_sla_min=240.0, strategy=strat)
            self.assertEqual(out["status"], "UNAVAILABLE")
            self.assertIsNone(out["breach_predicted"])
            self.assertEqual(out["unavailable_reason"], "negative_rate")

        # 4. missing data (empty cps or expected_total=None or rate=None) -> UNAVAILABLE, breach_predicted=None
        for bad_cps, bad_tot in (
            ([], 1_000_000.0),
            ([{"elapsed_min": 30.0, "loaded": 100_000.0, "rate_per_s": 80.0}], None),
            ([{"elapsed_min": 30.0, "loaded": None, "rate_per_s": 80.0}], 1_000_000.0),
            ([{"elapsed_min": 30.0, "loaded": 100_000.0, "rate_per_s": None}], 1_000_000.0),
        ):
            out = eta_strategy.predict_eta_strategy(bad_cps, expected_total=bad_tot, fixed_sla_min=240.0, strategy="linear_eta")
            self.assertEqual(out["status"], "UNAVAILABLE")
            self.assertIsNone(out["breach_predicted"])

        # 5. batch already finished (on-time vs late)
        cps_done_ok = [{"elapsed_min": 210.0, "loaded": 1_000_000.0, "total": 1_000_000.0, "rate_per_s": 0.0}]
        done_ok = eta_strategy.predict_eta_strategy(cps_done_ok, expected_total=1_000_000.0, fixed_sla_min=240.0, strategy="hybrid_eta")
        self.assertTrue(done_ok["available"])
        self.assertEqual(done_ok["eta_remaining_min"], 0.0)
        self.assertFalse(done_ok["breach_predicted"])
        self.assertEqual(done_ok["status"], "PASS")

        cps_done_late = [{"elapsed_min": 255.0, "loaded": 1_000_000.0, "total": 1_000_000.0, "rate_per_s": 0.0}]
        done_late = eta_strategy.predict_eta_strategy(cps_done_late, expected_total=1_000_000.0, fixed_sla_min=240.0, strategy="hybrid_eta")
        self.assertTrue(done_late["breach_predicted"])
        self.assertEqual(done_late["status"], "FAIL")

        # 6. lost checkpoint gap (> 54m when expected step is 30m) flagged explicitly
        cps_gap = [
            {"elapsed_min": 30.0, "loaded": 150_000.0, "total": 1_000_000.0, "rate_per_s": 85.0},
            {"elapsed_min": 120.0, "loaded": 550_000.0, "total": 1_000_000.0, "rate_per_s": 85.0},
        ]
        out_gap = eta_strategy.predict_eta_strategy(cps_gap, expected_total=1_000_000.0, fixed_sla_min=240.0, strategy="linear_eta")
        self.assertTrue(out_gap["features"]["missing_checkpoint_detected"])
        self.assertEqual(out_gap["eta_confidence"], "MEDIUM_CHECKPOINT_GAP")

        # 7. stalled then recovered -> stall_detected clears when current rate recovers!
        cps_rec = [
            {"elapsed_min": 30.0, "loaded": 180_000.0, "total": 1_000_000.0, "rate_per_s": 100.0},
            {"elapsed_min": 60.0, "loaded": 182_000.0, "total": 1_000_000.0, "rate_per_s": 1.0},
            {"elapsed_min": 90.0, "loaded": 420_000.0, "total": 1_000_000.0, "rate_per_s": 130.0},
        ]
        out_rec = eta_strategy.predict_eta_strategy(cps_rec, expected_total=1_000_000.0, fixed_sla_min=240.0, strategy="hybrid_eta")
        self.assertFalse(out_rec["stall_detected"])
        self.assertTrue(out_rec["available"])
        self.assertFalse(out_rec["breach_predicted"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
