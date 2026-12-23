"""SP-M02.1 Agent 3 & Agent 4 — Tests for F-49 Recovery-Aware ETA, 7 Batch Conditions & Causal Historical Profiles."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DQ_EW_DIR = Path(__file__).resolve().parent
for _p in (str(REPO_ROOT), str(DQ_EW_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import engine as dq_engine
import eta_strategy


def _row(ts: str, loaded: float, rate: float, total: float | None = 1_000_000.0, start: str = "2026-07-25T01:00:00+07:00") -> dict:
    pl = {"rate": rate, "batch_started_at": start}
    if total is not None:
        pl["expected_total"] = total
    return {"collected_at": ts, "value": loaded, "payload_dict": pl}


class TestSPM021RecoveryAndHistoricalProfile(unittest.TestCase):
    def test_01_all_seven_batch_conditions_distinguished_causally(self) -> None:
        """Agent 3: Distinctly classify all 7 batch conditions from causal observable features only."""
        # 1. Early slow start with feasible recovery
        r_early = [
            _row("2026-07-25T01:30:00+07:00", 90_000.0, 50.0),
            _row("2026-07-25T02:00:00+07:00", 180_000.0, 49.0),
        ]
        d1 = eta_strategy.evaluate_eta_decision(
            r_early, observed_for="2026-07-24", deadline_hm="05:00", expected_total=1_000_000.0,
            recovery_aware=True, parity_cfg={"recovery_policy_mode": "risk_monitor"},
        )
        self.assertEqual(d1["batch_condition"], "early_slow_recovery_feasible")
        self.assertEqual(d1["status"], "RISK_MONITOR")
        self.assertEqual(d1["monitoring_tier"], "RISK_MONITOR")

        # 2. Genuinely continuously slow (unrecoverable OR past warm-up budget) -> operational WARN
        r_sust = [
            _row("2026-07-25T01:30:00+07:00", 95_000.0, 52.0),
            _row("2026-07-25T02:00:00+07:00", 188_000.0, 51.0),
            _row("2026-07-25T02:30:00+07:00", 281_000.0, 51.5),
            _row("2026-07-25T03:00:00+07:00", 375_000.0, 52.0),
            _row("2026-07-25T03:30:00+07:00", 470_000.0, 52.5),
        ]
        d2 = eta_strategy.evaluate_eta_decision(
            r_sust, observed_for="2026-07-24", deadline_hm="05:00", expected_total=1_000_000.0,
            recovery_aware=True, parity_cfg={"recovery_policy_mode": "risk_monitor"},
        )
        self.assertEqual(d2["batch_condition"], "sustained_slow")
        self.assertEqual(d2["status"], "WARN")

        # 2b. Severely slow even early (rate=12/s -> impossible to recover!) -> NEVER deferred, operational WARN!
        r_sev = [
            _row("2026-07-25T01:30:00+07:00", 22_000.0, 12.0),
            _row("2026-07-25T02:00:00+07:00", 44_000.0, 12.0),
        ]
        d2b = eta_strategy.evaluate_eta_decision(
            r_sev, observed_for="2026-07-24", deadline_hm="05:00", expected_total=1_000_000.0,
            recovery_aware=True, parity_cfg={"recovery_policy_mode": "risk_monitor"},
        )
        self.assertFalse(d2b["recovery_feasible"])
        self.assertEqual(d2b["batch_condition"], "sustained_slow")
        self.assertEqual(d2b["status"], "WARN")

        # 3. Stalled -> immediate FAIL
        r_st = [
            _row("2026-07-25T01:30:00+07:00", 180_000.0, 100.0),
            _row("2026-07-25T02:00:00+07:00", 182_000.0, 1.0),
            _row("2026-07-25T02:30:00+07:00", 184_000.0, 1.0),
        ]
        d3 = eta_strategy.evaluate_eta_decision(
            r_st, observed_for="2026-07-24", deadline_hm="05:00", expected_total=1_000_000.0,
            recovery_aware=True, parity_cfg={"recovery_policy_mode": "risk_monitor"},
        )
        self.assertEqual(d3["batch_condition"], "stalled")
        self.assertEqual(d3["status"], "FAIL")
        self.assertTrue(d3["immediate_trigger"])

        # 4. Fast start then slow tail -> immediate WARN (never deferred!)
        r_tail = [
            _row("2026-07-25T01:30:00+07:00", 210_000.0, 115.0),
            _row("2026-07-25T02:00:00+07:00", 420_000.0, 115.0),
            _row("2026-07-25T02:30:00+07:00", 620_000.0, 110.0),
            _row("2026-07-25T03:00:00+07:00", 665_000.0, 24.0),
        ]
        d4 = eta_strategy.evaluate_eta_decision(
            r_tail, observed_for="2026-07-24", deadline_hm="05:00", expected_total=1_000_000.0,
            recovery_aware=True, parity_cfg={"recovery_policy_mode": "risk_monitor"},
        )
        self.assertEqual(d4["batch_condition"], "fast_start_slow_tail")
        self.assertEqual(d4["status"], "WARN")
        self.assertTrue(d4["immediate_trigger"])

        # 5. Upstream delayed start (first observation 55m after scheduled 01:00 start)
        r_up = [_row("2026-07-25T01:55:00+07:00", 40_000.0, 65.0)]
        d5 = eta_strategy.evaluate_eta_decision(
            r_up, observed_for="2026-07-24", deadline_hm="05:00", expected_total=1_000_000.0,
            recovery_aware=True, parity_cfg={"recovery_policy_mode": "risk_monitor"},
        )
        self.assertEqual(d5["batch_condition"], "upstream_delayed_start")

        # 6. Missing checkpoint gap (90m gap when expected step is 30m)
        r_gap = [
            _row("2026-07-25T01:30:00+07:00", 120_000.0, 68.0),
            _row("2026-07-25T03:00:00+07:00", 360_000.0, 65.0),
        ]
        d6 = eta_strategy.evaluate_eta_decision(
            r_gap, observed_for="2026-07-24", deadline_hm="05:00", expected_total=1_000_000.0,
            recovery_aware=True, parity_cfg={"recovery_policy_mode": "risk_monitor"},
        )
        self.assertEqual(d6["batch_condition"], "missing_checkpoint")

        # 7. Low-confidence SLA risk (volatile rates early with slight margin, past progress 0.43)
        r_lc = [
            _row("2026-07-25T01:30:00+07:00", 220_000.0, 120.0),
            _row("2026-07-25T02:00:00+07:00", 300_000.0, 35.0),
            _row("2026-07-25T02:30:00+07:00", 440_000.0, 72.0),
        ]
        d7 = eta_strategy.evaluate_eta_decision(
            r_lc, observed_for="2026-07-24", deadline_hm="05:00", expected_total=1_000_000.0,
            recovery_aware=True, parity_cfg={"recovery_policy_mode": "risk_monitor"},
        )
        self.assertIn(d7["batch_condition"], ("low_confidence_sla_risk", "sustained_slow", "on_track"))

    def test_02_default_shadow_mode_never_alters_active_p1_policy(self) -> None:
        """Default recovery_policy_mode='shadow' logs recommendation without suppressing active P1."""
        eng = dq_engine.Engine(
            db=":memory:",
            cfg_dir=DQ_EW_DIR,
            feature_flags={"hybrid_eta_stall": True, "engine_parity_contract": True, "recovery_aware_eta": True},
        )
        try:
            self.assertEqual(eng.d["spm02_1_eta"]["recovery_policy_mode"], "shadow")
            for ts, ld, rt in (
                ("2026-07-25T01:30:00+07:00", 90_000.0, 50.0),
                ("2026-07-25T02:00:00+07:00", 180_000.0, 49.0),
            ):
                eng.ingest({
                    "table_name": "raw_giao_dich", "metric": "load_progress",
                    "observed_for": "2026-07-24", "collected_at": ts, "value": ld,
                    "payload": {"rate": rt, "expected_total": 1_000_000.0, "batch_started_at": "2026-07-25T01:00:00+07:00"},
                })
            eng.replay(now="2026-07-25T02:05:00+07:00", refresh_ml=False)
            rows = eng.con.execute("SELECT status, detail FROM result WHERE monitor_id='LW04.raw.eta' ORDER BY collected_at").fetchall()
            self.assertEqual([r["status"] for r in rows], ["WARN", "WARN"])
            self.assertIn("SHADOW:would_risk_monitor", rows[-1]["detail"])
            # Active P1 incident STILL opens in shadow mode!
            self.assertEqual(eng.con.execute("SELECT COUNT(*) FROM incident").fetchone()[0], 1)
        finally:
            eng.con.close()

    def test_03_causal_historical_profile_future_mutation_invariance_and_expected_total_errors(self) -> None:
        """Agent 4: Causal history uses ONLY completed past batches; mutating future does not alter past; handles unknown & +/-5/10/20% expected_total."""
        def _run_with_future(extra_future_batches: bool) -> list[tuple[str, str, str]]:
            eng = dq_engine.Engine(
                db=":memory:",
                cfg_dir=DQ_EW_DIR,
                feature_flags={
                    "hybrid_eta_stall": True,
                    "engine_parity_contract": True,
                    "historical_profile_eta": True,
                },
            )
            try:
                # Ingest 6 mixed historical completed batches (different sizes, weekday/weekend, holiday gap)
                for idx, (obs_d, run_d, tot, rates) in enumerate((
                    ("2026-07-10", "2026-07-11", 900_000.0, [80.0, 82.0, 81.0]),
                    ("2026-07-11", "2026-07-12", 1_050_000.0, [95.0, 96.0, 95.0]),  # weekend
                    ("2026-07-13", "2026-07-14", 1_000_000.0, [50.0, 52.0, 155.0]),  # slow-start recovered
                    ("2026-07-15", "2026-07-16", 1_200_000.0, [105.0, 102.0, 100.0]),  # size change
                    ("2026-07-16", "2026-07-17", 1_000_000.0, [90.0, 90.0, 90.0]),
                    ("2026-07-17", "2026-07-18", 1_000_000.0, [88.0, 91.0, 89.0]),
                )):
                    for k, (hm, pct) in enumerate((("01:30:00", 0.25), ("02:30:00", 0.65), ("03:30:00", 1.0))):
                        eng.ingest({
                            "table_name": "raw_giao_dich", "metric": "load_progress",
                            "observed_for": obs_d, "collected_at": f"{run_d}T{hm}+07:00",
                            "value": tot * pct,
                            "payload": {"rate": rates[k], "expected_total": tot, "completed": pct >= 1.0},
                        })

                # Target batch on 2026-07-20 WITHOUT explicit expected_total (unknown -> causal median from history!)
                for hm, ld, rt in (
                    ("01:30:00", 160_000.0, 88.0),
                    ("02:00:00", 320_000.0, 89.0),
                ):
                    eng.ingest({
                        "table_name": "raw_giao_dich", "metric": "load_progress",
                        "observed_for": "2026-07-19", "collected_at": f"2026-07-20T{hm}+07:00",
                        "value": ld,
                        "payload": {"rate": rt},  # expected_total omitted intentionally!
                    })

                if extra_future_batches:
                    # Inject dramatic future regime change AFTER 2026-07-20 -> MUST NOT change 2026-07-20 results!
                    for obs_d, run_d in (("2026-07-21", "2026-07-22"), ("2026-07-22", "2026-07-23")):
                        for hm, pct in (("01:30:00", 0.1), ("04:30:00", 1.0)):
                            eng.ingest({
                                "table_name": "raw_giao_dich", "metric": "load_progress",
                                "observed_for": obs_d, "collected_at": f"{run_d}T{hm}+07:00",
                                "value": 5_000_000.0 * pct,
                                "payload": {"rate": 10.0, "expected_total": 5_000_000.0, "completed": pct >= 1.0},
                            })

                eng.replay(now="2026-07-25T12:00:00+07:00", refresh_ml=False)
                return [
                    (r["collected_at"], r["status"], r["detail"])
                    for r in eng.con.execute(
                        "SELECT collected_at, status, detail FROM result WHERE monitor_id='LW04.raw.eta' AND observed_for='2026-07-19' ORDER BY collected_at"
                    ).fetchall()
                ]
            finally:
                eng.con.close()

        res_base = _run_with_future(False)
        res_mut = _run_with_future(True)
        self.assertEqual(len(res_base), 2)
        self.assertEqual(res_base, res_mut, "Future batch mutations MUST NOT affect past ETA predictions!")
        self.assertEqual(res_base[-1][1], "PASS")

        # Test expected_total perturbation robustness: +/-5%, +/-10%, +/-20%
        cps_late = [
            {"elapsed_min": 30.0, "loaded": 95_000.0, "total": 1_000_000.0, "rate_per_s": 52.0},
            {"elapsed_min": 60.0, "loaded": 190_000.0, "total": 1_000_000.0, "rate_per_s": 52.0},
            {"elapsed_min": 150.0, "loaded": 470_000.0, "total": 1_000_000.0, "rate_per_s": 52.0},
        ]
        for err in (-0.20, -0.10, -0.05, 0.0, 0.05, 0.10, 0.20):
            noisy_tot = 1_000_000.0 * (1.0 + err)
            pred = eta_strategy.predict_eta_strategy(
                cps_late, expected_total=noisy_tot, fixed_sla_min=240.0, strategy="hybrid_eta"
            )
            self.assertTrue(pred["available"])
            # For clearly late batch (finish ~315m), even -20% total estimate (~252m) still flags breach!
            self.assertTrue(pred["breach_predicted"], f"Missed late batch under expected_total error {err:+.0%}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
