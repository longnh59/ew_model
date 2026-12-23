"""SP-M03 Agent 1 — Unit & Boundary Tests for Input Data Contracts (eta_contracts.py)."""
from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

DQ_EW_DIR = Path(__file__).resolve().parent
if str(DQ_EW_DIR) not in sys.path:
    sys.path.insert(0, str(DQ_EW_DIR))

import eta_contracts as ec


class TestSPM03InputDataContracts(unittest.TestCase):
    def test_01_valid_legacy_payload_backward_compatible(self) -> None:
        rows = [
            {"collected_at": "2026-07-25T01:30:00+07:00", "value": 150_000.0, "payload_dict": {"rate": 85.0, "expected_total": 1_000_000.0}},
            {"collected_at": "2026-07-25T02:00:00+07:00", "value": 310_000.0, "payload_dict": {"rate": 88.0, "expected_total": 1_000_000.0}},
        ]
        clean, qa = ec.assess_input_quality(rows)
        self.assertEqual(qa.status, ec.InputQualityStatus.VALID)
        self.assertTrue(qa.is_usable_for_eta)
        self.assertEqual(len(clean), 2)
        self.assertEqual(clean[0].expected_total_source, ec.ExpectedTotalSource.ETL_METADATA)

    def test_02_boundary_null_nan_inf_negative_zero_never_valid(self) -> None:
        # Empty -> INSUFFICIENT
        _, qa_empty = ec.assess_input_quality([])
        self.assertEqual(qa_empty.status, ec.InputQualityStatus.INSUFFICIENT)
        self.assertFalse(qa_empty.is_usable_for_eta)

        # NaN / Inf / negative loaded -> dropped -> INVALID
        bad_rows = [
            {"collected_at": "2026-07-25T01:30:00+07:00", "value": float("nan"), "payload_dict": {"rate": 50.0}},
            {"collected_at": "2026-07-25T02:00:00+07:00", "value": float("inf"), "payload_dict": {"rate": 50.0}},
            {"collected_at": "2026-07-25T02:30:00+07:00", "value": -100.0, "payload_dict": {"rate": 50.0}},
            {"collected_at": "2026-07-25T03:00:00+07:00", "value": None, "payload_dict": {"rate": 50.0}},
        ]
        clean, qa = ec.assess_input_quality(bad_rows)
        self.assertEqual(len(clean), 0)
        self.assertEqual(qa.status, ec.InputQualityStatus.INVALID)
        self.assertFalse(qa.is_usable_for_eta)
        self.assertEqual(qa.dropped_checkpoint_count, 4)

        # Negative rate -> INVALID
        neg_r = [{"collected_at": "2026-07-25T01:30:00+07:00", "value": 1000.0, "payload_dict": {"rate": -5.0, "expected_total": 100_000.0}}]
        _, qa_neg = ec.assess_input_quality(neg_r)
        self.assertEqual(qa_neg.status, ec.InputQualityStatus.INVALID)
        self.assertFalse(qa_neg.is_usable_for_eta)

        # Zero expected_total -> stripped to None (never divides by 0)
        zero_tot = [{"collected_at": "2026-07-25T01:30:00+07:00", "value": 0.0, "payload_dict": {"rate": 0.0, "expected_total": 0.0}}]
        c_z, _ = ec.assess_input_quality(zero_tot)
        self.assertIsNone(c_z[0].expected_total)

    def test_03_tz_missing_backward_ts_duplicate_counter_reset_restart_dynamic_total_loaded_gt_total_stale(self) -> None:
        # Missing timezone -> DEGRADED
        _, qa_tz = ec.assess_input_quality([
            {"collected_at": "2026-07-25T01:30:00", "value": 100.0, "payload_dict": {"rate": 10.0, "expected_total": 1000.0}}
        ])
        self.assertTrue(qa_tz.missing_timezone_detected)
        self.assertEqual(qa_tz.status, ec.InputQualityStatus.DEGRADED)

        # Out-of-order & duplicate -> sorted and deduplicated, INCONSISTENT
        rows_ooo = [
            {"collected_at": "2026-07-25T02:00:00+07:00", "value": 200.0, "payload_dict": {"rate": 10.0, "expected_total": 1000.0}},
            {"collected_at": "2026-07-25T01:30:00+07:00", "value": 100.0, "payload_dict": {"rate": 10.0, "expected_total": 1000.0}},
            {"collected_at": "2026-07-25T02:00:00+07:00", "value": 200.0, "payload_dict": {"rate": 10.0, "expected_total": 1000.0}},
        ]
        c_ooo, qa_ooo = ec.assess_input_quality(rows_ooo)
        self.assertTrue(qa_ooo.out_of_order_detected)
        self.assertEqual(qa_ooo.duplicate_checkpoint_count, 1)
        self.assertEqual([x.collected_at for x in c_ooo], ["2026-07-25T01:30:00+07:00", "2026-07-25T02:00:00+07:00"])

        # Counter reset & dynamic expected_total & loaded > expected_total
        rows_inc = [
            {"collected_at": "2026-07-25T01:30:00+07:00", "value": 500.0, "payload_dict": {"rate": 20.0, "expected_total": 1000.0}},
            {"collected_at": "2026-07-25T02:00:00+07:00", "value": 300.0, "payload_dict": {"rate": 20.0, "expected_total": 1200.0}},
            {"collected_at": "2026-07-25T02:30:00+07:00", "value": 1350.0, "payload_dict": {"rate": 20.0, "expected_total": 1200.0}},
        ]
        _, qa_inc = ec.assess_input_quality(rows_inc)
        self.assertTrue(qa_inc.counter_reset_detected)
        self.assertTrue(qa_inc.dynamic_total_changed)
        self.assertTrue(qa_inc.loaded_exceeds_expected)
        self.assertEqual(qa_inc.status, ec.InputQualityStatus.INCONSISTENT)

        # Batch restart isolates latest run_id/retry_attempt
        rows_rst = [
            {"collected_at": "2026-07-25T01:30:00+07:00", "value": 400.0, "payload_dict": {"rate": 50.0, "run_id": "r1", "retry_attempt": 0}},
            {"collected_at": "2026-07-25T02:00:00+07:00", "value": 120.0, "payload_dict": {"rate": 60.0, "run_id": "r2", "retry_attempt": 1}},
        ]
        c_rst, qa_rst = ec.assess_input_quality(rows_rst)
        self.assertTrue(qa_rst.batch_restart_detected)
        self.assertEqual(len(c_rst), 1)
        self.assertEqual(c_rst[0].run_id, "r2")

        # Stale metadata (>180m old) -> STALE
        rows_stale = [
            {
                "collected_at": "2026-07-25T03:00:00+07:00",
                "value": 300_000.0,
                "payload_dict": {
                    "rate": 80.0,
                    "expected_total": 1_000_000.0,
                    "expected_total_source": "ETL_METADATA",
                    "expected_total_observed_at": "2026-07-24T20:00:00+07:00",
                },
            }
        ]
        _, qa_st = ec.assess_input_quality(rows_stale, eval_time="2026-07-25T03:00:00+07:00", max_metadata_stale_min=180.0)
        self.assertTrue(qa_st.metadata_stale)
        self.assertEqual(qa_st.status, ec.InputQualityStatus.STALE)
        self.assertIn(ec.EtaReasonCode.ETL_METADATA_STALE, qa_st.reason_codes)

    def test_04_batch_identity_history_key_isolates_runs_retries_partitions(self) -> None:
        a = ec.BatchIdentity("b1", "raw_giao_dich", "2026-07-24", run_id="r1", partition_key="p1", retry_attempt=0)
        b = ec.BatchIdentity("b1", "raw_giao_dich", "2026-07-24", run_id="r1", partition_key="p2", retry_attempt=0)
        c = ec.BatchIdentity("b1", "raw_giao_dich", "2026-07-24", run_id="r1", partition_key="p1", retry_attempt=1)
        self.assertEqual(len({a.history_key(), b.history_key(), c.history_key()}), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
