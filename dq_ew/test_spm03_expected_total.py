"""SP-M03 Agent 3 — Unit & Comparative Tests for Robust Expected Total Estimation (F-53)."""
from __future__ import annotations

import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

DQ_EW_DIR = Path(__file__).resolve().parent
if str(DQ_EW_DIR) not in sys.path:
    sys.path.insert(0, str(DQ_EW_DIR))

import eta_contracts as ec
import expected_total as et


def _hist_series(totals: list[float], start: str = "2026-06-01") -> list[dict]:
    d0 = date.fromisoformat(start)
    return [
        {"observed_for": (d0 + timedelta(days=i)).isoformat(), "actual_total": float(t), "expected_total": float(t)}
        for i, t in enumerate(totals)
    ]


class TestSPM03ExpectedTotalEstimation(unittest.TestCase):
    def test_01_all_eleven_comparative_estimators_and_cold_start_sample_sizes(self) -> None:
        # Cold start (0 history, no metadata) -> None, INSUFFICIENT
        est0 = et.estimate_expected_total()
        self.assertIsNone(est0.point_estimate)
        self.assertEqual(est0.quality_status, ec.InputQualityStatus.INSUFFICIENT)
        self.assertIn(ec.EtaReasonCode.INSUFFICIENT_HISTORY, est0.reason_codes)

        # Sample sizes: 2 (<3), 6 (<7), 14, 30, 60
        for n in (2, 6, 14, 30, 60):
            hb = _hist_series([1_000_000.0 + ((i % 7) - 3) * 15_000.0 for i in range(n)])
            comp = et.compare_historical_estimators(hb, target_date="2026-08-15")
            self.assertEqual(comp["sample_count"], n)
            for key in ("median", "trimmed_mean", "robust_mad", "p60", "p75", "p80", "p90", "dow_profile", "rolling_profile", "adaptive_weighted"):
                self.assertIn(key, comp["estimators"])
            self.assertIsNotNone(comp["prediction_interval"])
            self.assertLessEqual(comp["prediction_interval"]["lower_bound"], comp["estimators"]["adaptive_weighted"])
            self.assertGreaterEqual(comp["prediction_interval"]["upper_bound"], comp["estimators"]["adaptive_weighted"])

    def test_02_f53_conflict_shrinkage_guards_both_under_and_over_estimation_without_fixed_offset(self) -> None:
        hb = _hist_series([990_000, 1_005_000, 1_010_000, 995_000, 1_002_000, 998_000, 1_004_000, 1_000_000])

        # Exact reported total -> zero bias / NO fixed offset added!
        e0 = et.estimate_expected_total(reported_total=1_000_000.0, reported_source="ETL_METADATA", historical_batches=hb, adaptive=True)
        self.assertFalse(e0.source_conflict)
        self.assertEqual(e0.point_estimate, 1_000_000.0)
        self.assertEqual(e0.confidence_level, "HIGH")

        # Under-estimated by -20% (800k vs 1M history) -> detects conflict and shrinks back near 1M!
        e_under = et.estimate_expected_total(reported_total=800_000.0, reported_source="ETL_METADATA", historical_batches=hb, adaptive=True)
        self.assertTrue(e_under.source_conflict)
        self.assertIn(ec.EtaReasonCode.TOTAL_SOURCE_CONFLICT, e_under.reason_codes)
        self.assertGreater(e_under.point_estimate, 910_000.0)
        self.assertGreaterEqual(e_under.upper_bound, 1_000_000.0)

        # Over-estimated by +20% (1.2M vs 1M history) -> detects conflict and shrinks back near 1M!
        e_over = et.estimate_expected_total(reported_total=1_200_000.0, reported_source="ETL_METADATA", historical_batches=hb, adaptive=True)
        self.assertTrue(e_over.source_conflict)
        self.assertLess(e_over.point_estimate, 1_090_000.0)
        self.assertLessEqual(e_over.lower_bound, 1_000_000.0)

        # Genuine 2x volume surge (+100%) -> NOT shrunk away!
        e_surge = et.estimate_expected_total(reported_total=2_000_000.0, reported_source="ETL_METADATA", historical_batches=hb, adaptive=True)
        self.assertEqual(e_surge.point_estimate, 2_000_000.0)

    def test_03_trend_seasonality_holiday_eom_two_source_conflict_stale_and_loaded_gt_total(self) -> None:
        # Upward trend: rolling_profile tracks upward shift better than global median
        hb_up = _hist_series([800_000 + i * 25_000 for i in range(16)])
        c_up = et.compare_historical_estimators(hb_up)
        self.assertGreater(c_up["estimators"]["rolling_profile"], c_up["estimators"]["median"])

        # EOM & Holiday calendar regime detection
        hb_eom = _hist_series([1_000_000.0] * 65, start="2026-05-01")
        for b in hb_eom:
            if b["observed_for"] in ("2026-05-31", "2026-06-30"):
                b["actual_total"] = 1_400_000.0
        c_eom = et.compare_historical_estimators(hb_eom, target_date="2026-07-31")
        self.assertEqual(c_eom["calendar_regime"], "eom")
        self.assertGreater(c_eom["estimators"]["regime_profile"], 1_200_000.0)

        # Two-source conflict (ETL=800k vs Manifest=1.01M) reconciled using history (~1M)
        hb_1m = _hist_series([1_000_000.0] * 8)
        e_2src = et.estimate_expected_total(
            reported_total=800_000.0, reported_source="ETL_METADATA",
            secondary_total=1_010_000.0, secondary_source="SOURCE_MANIFEST",
            historical_batches=hb_1m, adaptive=True,
        )
        self.assertTrue(e_2src.source_conflict)
        self.assertGreater(e_2src.point_estimate, 950_000.0)

        # Stale metadata -> shrunk to history with ETL_METADATA_STALE
        e_stale = et.estimate_expected_total(
            reported_total=750_000.0, reported_source="ETL_METADATA",
            historical_batches=hb_1m, metadata_stale=True, adaptive=True,
        )
        self.assertIn(ec.EtaReasonCode.ETL_METADATA_STALE, e_stale.reason_codes)
        self.assertGreater(e_stale.point_estimate, 920_000.0)

        # Active batch loaded > reported_total -> physical floor prevents false completion!
        e_gt = et.estimate_expected_total(
            reported_total=800_000.0, reported_source="ETL_METADATA",
            loaded_rows=850_000.0, completed_flag=False,
        )
        self.assertIn(ec.EtaReasonCode.LOADED_EXCEEDS_EXPECTED, e_gt.reason_codes)
        self.assertGreater(e_gt.point_estimate, 850_000.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
