"""SP-M03 Agent 4 — Unit & Integration Tests for 10-Case Uncertainty-Aware ETA Decision Matrix (F-53)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

DQ_EW_DIR = Path(__file__).resolve().parent
if str(DQ_EW_DIR) not in sys.path:
    sys.path.insert(0, str(DQ_EW_DIR))

import engine as dq_engine
import eta_contracts as ec
import eta_uncertainty as eu


def _hist_1m(n: int = 8) -> list[dict]:
    return [
        {
            "observed_for": f"2026-07-{10 + i:02d}",
            "actual_total": 1_000_000.0 + (i % 3 - 1) * 8_000.0,
            "expected_total": 1_000_000.0 + (i % 3 - 1) * 8_000.0,
            "actual_finish_min": 185.0,
            "checkpoints": [
                {"elapsed_min": 60.0, "loaded": 330_000.0, "total": 1_000_000.0, "rate_per_s": 92.0, "actual_remaining_min": 125.0},
                {"elapsed_min": 120.0, "loaded": 660_000.0, "total": 1_000_000.0, "rate_per_s": 92.0, "actual_remaining_min": 65.0},
                {"elapsed_min": 185.0, "loaded": 1_000_000.0, "total": 1_000_000.0, "rate_per_s": 90.0, "actual_remaining_min": 0.0},
            ],
        }
        for i in range(n)
    ]


class TestSPM03UncertaintyAwareEta(unittest.TestCase):
    def test_01_all_ten_decision_matrix_cases_have_traceable_reason_codes(self) -> None:
        hb = _hist_1m()

        # Case 1: All 3 ETAs before deadline -> PASS / ON_TRACK
        r1 = [{"collected_at": "2026-07-25T02:00:00+07:00", "value": 420_000.0,
               "payload_dict": {"rate": 115.0, "expected_total": 1_000_000.0, "batch_started_at": "2026-07-25T01:00:00+07:00"}}]
        d1 = eu.evaluate_uncertainty_aware_eta(r1, observed_for="2026-07-24", deadline_hm="05:00", historical_batches=hb)
        self.assertEqual(d1["status"], "PASS")
        self.assertEqual(d1["reason_code"], ec.EtaReasonCode.ON_TRACK)
        self.assertLess(d1["eta_conservative_finish_min"], 240.0)

        # Case 2: Only conservative ETA exceeds deadline (e.g. reported 1.0M borderline, upper bound breaches)
        r2 = [{"collected_at": "2026-07-25T02:30:00+07:00", "value": 380_000.0,
               "payload_dict": {"rate": 71.0, "expected_total": 1_000_000.0, "batch_started_at": "2026-07-25T01:00:00+07:00"}}]
        d2 = eu.evaluate_uncertainty_aware_eta(r2, observed_for="2026-07-24", deadline_hm="05:00", historical_batches=hb)
        self.assertLessEqual(d2["eta_central_finish_min"], 240.0)
        self.assertGreater(d2["eta_conservative_finish_min"], 240.0)
        self.assertEqual(d2["status"], "RISK_MONITOR")
        self.assertEqual(d2["reason_code"], ec.EtaReasonCode.TOTAL_ESTIMATE_UNCERTAIN)

        # Case 4: Optimistic ETA exceeds deadline -> confirmed breach (never downgraded!)
        r4 = [
            {"collected_at": "2026-07-25T03:30:00+07:00", "value": 450_000.0,
             "payload_dict": {"rate": 48.0, "expected_total": 1_000_000.0, "batch_started_at": "2026-07-25T01:00:00+07:00"}},
        ]
        d4 = eu.evaluate_uncertainty_aware_eta(r4, observed_for="2026-07-24", deadline_hm="05:00", historical_batches=hb)
        self.assertGreater(d4["eta_optimistic_finish_min"], 240.0)
        self.assertEqual(d4["status"], "WARN")
        self.assertEqual(d4["reason_code"], ec.EtaReasonCode.SLA_BREACH_CONFIRMED)

        # Case 5: Insufficient data -> UNAVAILABLE (never PASS!)
        d5 = eu.evaluate_uncertainty_aware_eta([], observed_for="2026-07-24", deadline_hm="05:00")
        self.assertEqual(d5["status"], "UNAVAILABLE")
        self.assertEqual(d5["reason_code"], ec.EtaReasonCode.INPUT_QUALITY_INVALID)

        # Case 6: Confirmed stall -> FAIL, immediate_trigger, PROGRESS_STALLED
        r6 = [
            {"collected_at": "2026-07-25T01:30:00+07:00", "value": 180_000.0, "payload_dict": {"rate": 100.0, "expected_total": 1_000_000.0, "batch_started_at": "2026-07-25T01:00:00+07:00"}},
            {"collected_at": "2026-07-25T02:00:00+07:00", "value": 182_000.0, "payload_dict": {"rate": 1.0, "expected_total": 1_000_000.0, "batch_started_at": "2026-07-25T01:00:00+07:00"}},
            {"collected_at": "2026-07-25T02:30:00+07:00", "value": 184_000.0, "payload_dict": {"rate": 1.0, "expected_total": 1_000_000.0, "batch_started_at": "2026-07-25T01:00:00+07:00"}},
        ]
        d6 = eu.evaluate_uncertainty_aware_eta(r6, observed_for="2026-07-24", deadline_hm="05:00", historical_batches=hb)
        self.assertEqual(d6["status"], "FAIL")
        self.assertTrue(d6["immediate_trigger"])
        self.assertEqual(d6["reason_code"], ec.EtaReasonCode.PROGRESS_STALLED)

        # Case 9: Job reported FAILED -> FAIL, immediate_trigger, JOB_FAILED
        r9 = [{"collected_at": "2026-07-25T02:00:00+07:00", "value": 400_000.0, "payload_dict": {"rate": 90.0, "expected_total": 1_000_000.0, "job_status": "FAILED"}}]
        d9 = eu.evaluate_uncertainty_aware_eta(r9, observed_for="2026-07-24", deadline_hm="05:00", historical_batches=hb)
        self.assertEqual(d9["status"], "FAIL")
        self.assertEqual(d9["reason_code"], ec.EtaReasonCode.JOB_FAILED)

        # Case 10: Near deadline (04:30, 30m left) with only 1 checkpoint -> INSUFFICIENT_CHECKPOINTS_NEAR_SLA (never PASS!)
        r10 = [{"collected_at": "2026-07-25T04:30:00+07:00", "value": 850_000.0, "payload_dict": {"rate": 90.0, "expected_total": 1_000_000.0, "batch_started_at": "2026-07-25T01:00:00+07:00"}}]
        d10 = eu.evaluate_uncertainty_aware_eta(r10, observed_for="2026-07-24", deadline_hm="05:00", historical_batches=hb)
        self.assertEqual(d10["reason_code"], ec.EtaReasonCode.INSUFFICIENT_CHECKPOINTS_NEAR_SLA)
        self.assertIn(d10["status"], ("WARN", "RISK_MONITOR"))

    def test_02_f53_engine_integration_catches_underestimated_late_and_suppresses_overestimated_ontime(self) -> None:
        """End-to-end Engine test: adaptive SP-M03 fixes BOTH -20% under-estimate miss AND +20% over-estimate FP."""
        def _run_case(rate: float, mult: float, spm03_on: bool) -> int:
            eng = dq_engine.Engine(
                db=":memory:",
                cfg_dir=DQ_EW_DIR,
                feature_flags={
                    "hybrid_eta_stall": True,
                    "engine_parity_contract": True,
                    "recovery_aware_eta": True,
                    "historical_profile_eta": True,
                    "strict_batch_completion": spm03_on,
                    "expected_total_estimator": spm03_on,
                    "uncertainty_aware_eta": spm03_on,
                    "adaptive_total_estimation": spm03_on,
                },
                eta_cfg_overrides={"recovery_policy_mode": "risk_monitor"},
            )
            try:
                # 6 completed 1M historical batches
                for i in range(6):
                    od = f"2026-07-{14 + i:02d}"
                    rd = f"2026-07-{15 + i:02d}"
                    for hm, pct in (("01:30:00", 0.30), ("03:30:00", 1.0)):
                        eng.ingest({
                            "table_name": "raw_giao_dich", "metric": "load_progress",
                            "observed_for": od, "collected_at": f"{rd}T{hm}+07:00",
                            "value": 1_000_000.0 * pct,
                            "payload": {"rate": 95.0, "expected_total": 1_000_000.0, "completed": pct >= 1.0},
                        })
                eng.con.execute("UPDATE metric_point SET evaluated=1")

                # Target batch with true total 1M, reported_total = 1M * mult
                for el_m in (30, 60, 90, 120, 150, 180, 210):
                    loaded = min(999_000.0, rate * el_m * 60.0)
                    hh = 1 + (el_m // 60)
                    mm = el_m % 60
                    eng.ingest({
                        "table_name": "raw_giao_dich", "metric": "load_progress",
                        "observed_for": "2026-07-24", "collected_at": f"2026-07-25T{hh:02d}:{mm:02d}:00+07:00",
                        "value": loaded,
                        "payload": {"rate": rate, "expected_total": 1_000_000.0 * mult, "completed": False, "batch_started_at": "2026-07-25T01:00:00+07:00"},
                    })
                eng.replay(now="2026-07-25T12:00:00+07:00", refresh_ml=False)
                return eng.con.execute("SELECT COUNT(*) FROM incident").fetchone()[0]
            finally:
                eng.con.close()

        # Late batch (rate=62/s -> true finish ~269m > 240m) with -20% reported_total (800k):
        # B5 misses it (0 incidents); SP-M03 catches it (1 incident)!
        self.assertEqual(_run_case(62.0, 0.80, False), 0)
        self.assertEqual(_run_case(62.0, 0.80, True), 1)

        # On-time batch (rate=76/s -> true finish ~219m < 240m) with +20% reported_total (1.2M):
        # B5 false-alarms (1 incident); SP-M03 suppresses the FP (0 incidents)!
        self.assertEqual(_run_case(76.0, 1.20, False), 1)
        self.assertEqual(_run_case(76.0, 1.20, True), 0)

    def test_03_all_spm03_flags_default_false_and_recovery_policy_stays_shadow(self) -> None:
        eng = dq_engine.Engine(db=":memory:", cfg_dir=DQ_EW_DIR)
        try:
            for k in ("strict_batch_completion", "expected_total_estimator", "uncertainty_aware_eta", "adaptive_total_estimation", "delivery_confirmation"):
                self.assertFalse(eng.flag(k))
            self.assertEqual(eng.d["spm02_1_eta"]["recovery_policy_mode"], "shadow")
            self.assertEqual(eng.d["spm03_eta"]["uncertainty_policy_mode"], "shadow")
        finally:
            eng.con.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
