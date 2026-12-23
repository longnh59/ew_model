"""SP-M03 Agent 5 & Agent 7 — Independent QA, F-55 Parity & Raw-Event Audit Tests for Benchmark v2.3."""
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

from benchmarks.early_warning_v2_3.holdout_generator import ALL_PRIOR_SEEDS, NEW_SEALED_HOLDOUT_SEEDS
from benchmarks.early_warning_v2_3.parity import audit_parity
from benchmarks.early_warning_v2_3.runner import run_benchmark_v2_3


class TestBenchmarkV23ParityStressAndSealedHoldout(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.out_dir = Path(__file__).resolve().parent
        cls.data = json.loads((cls.out_dir / "results.json").read_text(encoding="utf-8"))

    def test_01_f55_strict_parity_detects_missing_first_middle_last_extra_duplicate_and_out_of_order(self) -> None:
        """F-55 regression: MUST catch missing last/first/middle, extra, duplicate, out-of-order & field mismatches."""
        base = [
            {"batch_id": "b1", "collected_at": f"2026-07-25T0{i}:30:00+07:00", "status": "PASS", "reason_code": "ON_TRACK"}
            for i in range(1, 8)
        ]
        # Exact match -> 0 divergences
        self.assertTrue(audit_parity(base, list(base))["parity_ok"])

        # Missing LAST checkpoint (exact F-55 bug: 7 expected vs 6 actual!) -> MUST detect!
        p_last = audit_parity(base, base[:-1])
        self.assertFalse(p_last["parity_ok"])
        self.assertTrue(any(i["type"] == "missing_checkpoint" and i["expected_index"] == 6 for i in p_last["issues"]))

        # Missing FIRST & MIDDLE checkpoints -> MUST detect!
        p_first = audit_parity(base, base[1:])
        self.assertTrue(any(i["type"] == "missing_checkpoint" and i["expected_index"] == 0 for i in p_first["issues"]))
        p_mid = audit_parity(base, base[:3] + base[4:])
        self.assertTrue(any(i["type"] == "missing_checkpoint" and i["expected_index"] == 3 for i in p_mid["issues"]))

        # Extra unexpected checkpoint -> MUST detect!
        extra = base + [{"batch_id": "b1", "collected_at": "2026-07-25T08:30:00+07:00", "status": "WARN", "reason_code": "SLA_BREACH_LIKELY"}]
        p_extra = audit_parity(base, extra)
        self.assertTrue(any(i["type"] == "unexpected_checkpoint" for i in p_extra["issues"]))

        # Duplicate checkpoint -> MUST detect!
        dup = base + [base[2]]
        p_dup = audit_parity(base, dup)
        self.assertTrue(any(i["type"] == "duplicate_checkpoint" for i in p_dup["issues"]))

        # Out-of-order checkpoints -> MUST detect!
        ooo = list(base)
        ooo[2], ooo[4] = ooo[4], ooo[2]
        p_ooo = audit_parity(base, ooo)
        self.assertTrue(any(i["type"] == "out_of_order_checkpoints" for i in p_ooo["issues"]))

        # Operational delivery mismatch -> MUST detect!
        p_op = audit_parity(
            base, list(base),
            expected_operational={"incident_created": True, "delivery_confirmed": True},
            actual_operational={"incident_created": True, "delivery_confirmed": False},
        )
        self.assertFalse(p_op["parity_ok"])
        self.assertTrue(any(i["type"] == "operational_delivery_confirmed_mismatch" for i in p_op["issues"]))

    def test_02_baseline_reproduction_and_zero_parity_divergence_across_c0_to_c5(self) -> None:
        obs = self.data["ablation_observed_420"]
        c0 = obs["C0"]["classification"]
        # Reproduces exact SP-M02.1 B5 observed baseline (200 TP, 7 FP, 213 TN, 0 FN)!
        self.assertEqual((c0["tp"], c0["fp"], c0["tn"], c0["fn"]), (200, 7, 213, 0))
        for cid in ("C0", "C1", "C2", "C3", "C4", "C5"):
            self.assertEqual(obs[cid]["parity_divergences"], 0, f"{cid} had Engine-Benchmark divergence!")

        # Regression holdout C0 reproduces SP-M02.1 B5 (180 TP, 14 FP, 106 TN, 0 FN)!
        reg0 = self.data["regression_holdout_300"]["C0"]["classification"]
        self.assertEqual((reg0["tp"], reg0["fp"], reg0["tn"], reg0["fn"]), (180, 14, 106, 0))

    def test_03_f53_expected_total_stress_c5_strictly_improves_both_under_and_over_estimation(self) -> None:
        st_h = self.data["expected_total_stress_with_history"]
        for err in ("-5%", "-10%", "-20%"):
            self.assertLess(st_h[err]["C5"]["p1_missed_rate"], st_h[err]["C0"]["p1_missed_rate"], f"C5 must cut P1 missed at {err}")
        for err in ("+5%", "+10%", "+20%"):
            self.assertLessEqual(st_h[err]["C5"]["false_alarm_rate"], st_h[err]["C0"]["false_alarm_rate"], f"C5 must cut FAR at {err}")
        # Single-source-only table must be explicitly reported separately
        self.assertIn("-20%", self.data["expected_total_stress_single_source"])

    def test_04_operational_stress_13_online_replay_and_f56_delivery_matrix(self) -> None:
        self.assertEqual(self.data["operational_stress_13"]["total_cases"], 13)
        self.assertEqual(self.data["operational_stress_13"]["passed_cases"], 13)
        self.assertTrue(self.data["online_vs_batch_replay"]["parity_ok"])
        self.assertEqual(self.data["online_vs_batch_replay"]["divergence_count"], 0)
        dm = self.data["f56_delivery_reliability_matrix"]
        self.assertGreaterEqual(len(dm), 7)
        # HTTP 400 and exhausted DLQ MUST report confirmed=0, failed=1 (never assumed delivered!)
        by_name = {r["scenario"]: r for r in dm}
        self.assertEqual(by_name["http_400_non_retryable"]["confirmed"], 0)
        self.assertEqual(by_name["http_400_non_retryable"]["failed"], 1)
        self.assertEqual(by_name["exhausted_max_attempts_dlq"]["confirmed"], 0)
        self.assertEqual(by_name["exhausted_max_attempts_dlq"]["failed"], 1)

    def test_05_new_sealed_holdout_manifest_disjoint_and_raw_event_recomputation(self) -> None:
        self.assertTrue(set(ALL_PRIOR_SEEDS).isdisjoint(set(NEW_SEALED_HOLDOUT_SEEDS)))
        mf = json.loads((self.out_dir / "holdout_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(mf["total_batches"], 360)
        self.assertEqual(len(mf["component_hashes"]), 7)
        self.assertEqual(self.data["new_sealed_holdout_360"]["C5"]["n_batches"], 360)
        self.assertEqual(self.data["new_sealed_holdout_360"]["C5"]["parity_divergences"], 0)

        # Direct recomputation of TP/FP/TN/FN from raw_events_v2_3.jsonl.gz!
        by_key: dict[tuple[str, str], list[dict]] = {}
        with gzip.open(self.out_dir / "raw_events_v2_3.jsonl.gz", "rt", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rec = json.loads(line)
                    by_key.setdefault((rec["split"], rec["config_id"]), []).append(rec)

        for sp_key, json_blk in (
            ("observed", self.data["ablation_observed_420"]),
            ("regression_holdout", self.data["regression_holdout_300"]),
            ("new_sealed_holdout", self.data["new_sealed_holdout_360"]),
        ):
            for cid, blk in json_blk.items():
                recs = by_key[(sp_key, cid)]
                self.assertEqual(len(recs), blk["n_batches"])
                tp = sum(1 for r in recs if r["actual_breach"] and r["incident_created"])
                fp = sum(1 for r in recs if not r["actual_breach"] and r["incident_created"])
                tn = sum(1 for r in recs if not r["actual_breach"] and not r["incident_created"])
                fn = sum(1 for r in recs if r["actual_breach"] and not r["incident_created"])
                c = blk["classification"]
                self.assertEqual((tp, fp, tn, fn), (c["tp"], c["fp"], c["tn"], c["fn"]), f"Raw mismatch on {sp_key}/{cid}")

        with open(self.out_dir / "ablation_summary.csv", encoding="utf-8") as f:
            self.assertEqual(len(list(csv.DictReader(f))), 11)

    def test_06_deterministic_reproducibility(self) -> None:
        r1 = run_benchmark_v2_3(observed_seeds=(101, 201), regression_seeds=(501,), new_sealed_seeds=(701,), write_outputs=False)
        r2 = run_benchmark_v2_3(observed_seeds=(101, 201), regression_seeds=(501,), new_sealed_seeds=(701,), write_outputs=False)
        self.assertEqual(r1["ablation_observed_420"]["C5"]["classification"], r2["ablation_observed_420"]["C5"]["classification"])
        self.assertEqual(r1["new_sealed_holdout_360"]["C5"]["classification"], r2["new_sealed_holdout_360"]["C5"]["classification"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
