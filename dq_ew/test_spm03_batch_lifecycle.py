"""SP-M03 Agent 2 — Regression Tests for F-54 & All 11 Batch Lifecycle & History Safety Cases."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

DQ_EW_DIR = Path(__file__).resolve().parent
if str(DQ_EW_DIR) not in sys.path:
    sys.path.insert(0, str(DQ_EW_DIR))

import batch_lifecycle as bl
import engine as dq_engine
import eta_contracts as ec


class TestSPM03BatchLifecycleF54(unittest.TestCase):
    def test_01_f54_incomplete_batch_without_expected_total_never_enters_history(self) -> None:
        """F-54 exact reproduction: 01:00 loaded=100, 02:00 loaded=200, 03:00 loaded=300, completed=false, no expected_total."""
        eng = dq_engine.Engine(
            db=":memory:",
            cfg_dir=DQ_EW_DIR,
            feature_flags={"strict_batch_completion": True, "historical_profile_eta": True},
        )
        try:
            for ts, ld in (
                ("2026-07-20T01:00:00+07:00", 100.0),
                ("2026-07-20T02:00:00+07:00", 200.0),
                ("2026-07-20T03:00:00+07:00", 300.0),
            ):
                eng.ingest({
                    "table_name": "raw_giao_dich",
                    "metric": "load_progress",
                    "observed_for": "2026-07-19",
                    "collected_at": ts,
                    "value": ld,
                    "payload": {"rate": 10.0, "completed": False},
                })
            hist = eng._historical_completed_batches(
                "raw_giao_dich", "load_progress", "2026-07-20", "2026-07-21T01:30:00+07:00", deadline_hm="05:00"
            )
            self.assertEqual(len(hist), 0, "F-54: incomplete batch MUST NEVER enter official completed history!")
        finally:
            eng.con.close()

    def test_02_completed_false_even_when_loaded_ge_expected_total_is_rejected(self) -> None:
        """completed=false with loaded >= expected_total stays RUNNING, never COMPLETED."""
        rows = [
            {"collected_at": "2026-07-20T01:30:00+07:00", "value": 500_000.0, "payload_dict": {"rate": 80.0, "expected_total": 1_000_000.0, "completed": False}},
            {"collected_at": "2026-07-20T03:00:00+07:00", "value": 1_050_000.0, "payload_dict": {"rate": 80.0, "expected_total": 1_000_000.0, "completed": False}},
        ]
        ev = bl.evaluate_batch_completion(rows, before_collected_at="2026-07-21T01:30:00+07:00")
        self.assertFalse(ev.is_completed)
        self.assertEqual(ev.lifecycle_state, ec.BatchLifecycleState.RUNNING)
        self.assertFalse(ev.eligible_for_history)

    def test_03_completed_true_without_expected_total_and_abnormally_low_rows_and_failed_at_99pct(self) -> None:
        # completed=true without expected_total -> valid COMPLETED using actual loaded!
        rows_ok = [
            {"collected_at": "2026-07-20T01:30:00+07:00", "value": 450_000.0, "payload_dict": {"rate": 90.0}},
            {"collected_at": "2026-07-20T03:30:00+07:00", "value": 980_000.0, "payload_dict": {"rate": 85.0, "completed": True}},
        ]
        ev_ok = bl.evaluate_batch_completion(rows_ok, before_collected_at="2026-07-21T01:30:00+07:00")
        self.assertTrue(ev_ok.is_completed)
        self.assertTrue(ev_ok.eligible_for_history)

        # completed=true with abnormally low loaded (<20% of expected_total) -> job_ok=True, dq_ok=False, excluded!
        rows_low = [
            {"collected_at": "2026-07-20T03:00:00+07:00", "value": 50_000.0, "payload_dict": {"rate": 50.0, "expected_total": 1_000_000.0, "completed": True}},
        ]
        ev_low = bl.evaluate_batch_completion(rows_low, before_collected_at="2026-07-21T01:30:00+07:00")
        self.assertTrue(ev_low.is_completed)
        self.assertTrue(ev_low.job_execution_success)
        self.assertFalse(ev_low.data_quality_success)
        self.assertFalse(ev_low.eligible_for_history)

        # FAILED after loading 99% -> FAILED, never eligible!
        rows_fail99 = [
            {"collected_at": "2026-07-20T03:00:00+07:00", "value": 990_000.0, "payload_dict": {"rate": 80.0, "expected_total": 1_000_000.0, "job_status": "FAILED"}},
        ]
        ev_f99 = bl.evaluate_batch_completion(rows_fail99, before_collected_at="2026-07-21T01:30:00+07:00")
        self.assertEqual(ev_f99.lifecycle_state, ec.BatchLifecycleState.FAILED)
        self.assertFalse(ev_f99.eligible_for_history)

        # Valid zero-row completion vs unexpected zero-row completion
        rows_z_ok = [{"collected_at": "2026-07-20T02:00:00+07:00", "value": 0.0, "payload_dict": {"rate": 0.0, "completed": True, "zero_rows_valid": True}}]
        self.assertTrue(bl.evaluate_batch_completion(rows_z_ok, before_collected_at="2026-07-21T01:30:00+07:00").eligible_for_history)
        rows_z_bad = [{"collected_at": "2026-07-20T02:00:00+07:00", "value": 0.0, "payload_dict": {"rate": 0.0, "completed": True}}]
        self.assertFalse(bl.evaluate_batch_completion(rows_z_bad, before_collected_at="2026-07-21T01:30:00+07:00").eligible_for_history)

    def test_04_retry_same_day_two_batches_same_day_midnight_late_metadata_missing_cp(self) -> None:
        raw = [
            # Retry 0 FAILED at 90%
            {"observed_for": "2026-07-18", "collected_at": "2026-07-19T02:00:00+07:00", "value": 900_000.0,
             "payload_dict": {"rate": 80.0, "expected_total": 1_000_000.0, "run_id": "runA", "retry_attempt": 0, "job_status": "FAILED"}},
            # Retry 1 SUCCEEDED (same day, isolated!)
            {"observed_for": "2026-07-18", "collected_at": "2026-07-19T03:00:00+07:00", "value": 500_000.0,
             "payload_dict": {"rate": 95.0, "expected_total": 1_000_000.0, "run_id": "runA", "retry_attempt": 1}},
            {"observed_for": "2026-07-18", "collected_at": "2026-07-19T04:10:00+07:00", "value": 1_000_000.0,
             "payload_dict": {"rate": 95.0, "expected_total": 1_000_000.0, "run_id": "runA", "retry_attempt": 1, "completed": True}},
            # Second distinct batch on same day (runB, missing intermediate checkpoint — only 1 final cp)
            {"observed_for": "2026-07-18", "collected_at": "2026-07-19T04:20:00+07:00", "value": 950_000.0,
             "payload_dict": {"rate": 90.0, "run_id": "runB", "retry_attempt": 0, "completed": True}},
            # Batch crossing midnight (23:30 -> 01:45)
            {"observed_for": "2026-07-19", "collected_at": "2026-07-19T23:30:00+07:00", "value": 200_000.0,
             "payload_dict": {"rate": 85.0, "run_id": "mid", "batch_started_at": "2026-07-19T23:00:00+07:00"}},
            {"observed_for": "2026-07-19", "collected_at": "2026-07-20T01:45:00+07:00", "value": 1_020_000.0,
             "payload_dict": {"rate": 85.0, "run_id": "mid", "batch_started_at": "2026-07-19T23:00:00+07:00", "completed": True}},
            # Late-arriving completion metadata: completed_at < eval_time BUT evidence_observed_at > eval_time -> MUST EXCLUDE!
            {"observed_for": "2026-07-19", "collected_at": "2026-07-20T03:00:00+07:00", "value": 1_000_000.0,
             "payload_dict": {"rate": 90.0, "run_id": "late_meta", "completed": True,
                              "completed_at": "2026-07-20T03:00:00+07:00",
                              "evidence_observed_at": "2026-07-21T06:00:00+07:00"}},
            # Excluded anomaly batch -> MUST NOT enter history!
            {"observed_for": "2026-07-19", "collected_at": "2026-07-20T03:10:00+07:00", "value": 2_500_000.0,
             "payload_dict": {"rate": 150.0, "run_id": "anom", "completed": True, "excluded_anomaly": True}},
        ]
        elig, excl = bl.extract_eligible_historical_batches(
            raw, table_name="raw_giao_dich", before_collected_at="2026-07-21T01:30:00+07:00", deadline_hm="05:00"
        )
        elig_runs = {(b["observed_for"], b["run_id"], b["retry_attempt"]) for b in elig}
        self.assertEqual(elig_runs, {("2026-07-18", "runA", 1), ("2026-07-18", "runB", 0), ("2026-07-19", "mid", 0)})
        excl_reasons = {e["batch_id"]: e["exclusion_reason"] for e in excl}
        self.assertTrue(any("job_failed" == r for r in excl_reasons.values()))
        self.assertTrue(any("completion_metadata_arrived_after_eval_time" == r for r in excl_reasons.values()))
        self.assertTrue(any("excluded_anomaly_or_dq_failed" == r for r in excl_reasons.values()))
        # Midnight batch duration should be 165 min (23:00 -> 01:45)
        mid_b = next(b for b in elig if b["run_id"] == "mid")
        self.assertAlmostEqual(mid_b["actual_finish_min"], 165.0, places=1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
