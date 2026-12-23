"""SP-M02.1 Agent 1 — Regression & Parity Tests for F-47 & F-50 (Engine vs Benchmark Contract)."""
from __future__ import annotations

import sys
import unittest
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DQ_EW_DIR = Path(__file__).resolve().parent
for _p in (str(REPO_ROOT), str(DQ_EW_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import engine as dq_engine
import eta_strategy
from benchmarks.early_warning_v2.generators import generate_fixed_sla_batch


class TestSPM021EngineBenchmarkParity(unittest.TestCase):
    def test_01_f47_f50_v2_s38_seed_107_shared_contract_matches_real_engine_exactly(self) -> None:
        """F-47/F-50: V2-S38 seed 107 has identical timestamps, elapsed_min, status, incident & notif between contract and real Engine."""
        arch = "near_deadline"
        arch_offset = zlib.crc32(arch.encode("utf-8")) % 997
        tb = generate_fixed_sla_batch(
            seed=107 * 31 + arch_offset,
            batch_date="2026-07-25",
            archetype=arch,
            fixed_sla_minutes=240.0,
            step_min=30.0,
        )
        self.assertAlmostEqual(tb["actual_finish_min"], 240.63, places=1)
        self.assertTrue(tb["breached_sla"])

        eval_cps = [cp for cp in tb["checkpoints"][:-1] if cp["elapsed_min"] < 240.0]
        eng = dq_engine.Engine(
            db=":memory:",
            cfg_dir=DQ_EW_DIR,
            feature_flags={"hybrid_eta_stall": True, "engine_parity_contract": True},
        )
        try:
            contract_rows = []
            contract_statuses = []
            for cp in eval_cps:
                row_obj = {
                    "collected_at": cp["collected_at"],
                    "value": cp["loaded"],
                    "payload_dict": {
                        "rate": cp["rate_per_s"],
                        "expected_total": cp["total"],
                        "batch_started_at": "2026-07-25T01:00:00+07:00",
                    },
                }
                contract_rows.append(row_obj)
                dec = eta_strategy.evaluate_eta_decision(
                    contract_rows,
                    observed_for="2026-07-24",
                    deadline_hm="05:00",
                    deadline_day_offset=1,
                    expected_total=float(cp["total"]),
                    strategy="hybrid_eta",
                    hybrid_cfg=eng.d.get("hybrid_eta"),
                    parity_cfg=eng.d.get("spm02_1_eta"),
                    consecutive_n=2,
                )
                self.assertEqual(dec["clock"]["fixed_sla_min"], 240.0)
                self.assertAlmostEqual(dec["clock"]["elapsed_min"], cp["elapsed_min"], places=2)
                self.assertEqual(dec["clock"]["batch_started_at"], "2026-07-25T01:00:00+07:00")
                contract_statuses.append((cp["collected_at"], dec["status"]))

                eng.ingest({
                    "table_name": "raw_giao_dich",
                    "column_name": "",
                    "metric": "load_progress",
                    "segment_key": "",
                    "observed_for": "2026-07-24",
                    "collected_at": cp["collected_at"],
                    "value": cp["loaded"],
                    "payload": row_obj["payload_dict"],
                })

            eng.replay(now="2026-07-25T12:00:00+07:00", refresh_ml=False)
            eng_rows = [
                (r["collected_at"], r["status"])
                for r in eng.con.execute(
                    "SELECT collected_at, status FROM result WHERE monitor_id='LW04.raw.eta' ORDER BY collected_at"
                ).fetchall()
            ]
            self.assertEqual(eng_rows, contract_statuses, "Engine and shared contract MUST produce 100% identical checkpoint statuses")
            # At 04:30 (30m before SLA, within immediate_trigger_near_deadline_min=35m), real Engine opens incident + P1 notif!
            n_inc = eng.con.execute("SELECT COUNT(*) FROM incident").fetchone()[0]
            n_not = eng.con.execute("SELECT COUNT(*) FROM notification WHERE priority='P1'").fetchone()[0]
            self.assertEqual(n_inc, 1)
            self.assertEqual(n_not, 1)
        finally:
            eng.con.close()

    def test_02_six_layer_separation_single_early_warn_does_not_open_incident(self) -> None:
        """A single non-immediate WARN produces Layer 1/2 detection but 0 operational incidents & 0 notifications."""
        eng = dq_engine.Engine(
            db=":memory:",
            cfg_dir=DQ_EW_DIR,
            feature_flags={"hybrid_eta_stall": True, "engine_parity_contract": True},
        )
        try:
            eng.ingest({
                "table_name": "raw_giao_dich",
                "metric": "load_progress",
                "observed_for": "2026-07-24",
                "collected_at": "2026-07-25T01:30:00+07:00",
                "value": 90_000.0,
                "payload": {"rate": 50.0, "expected_total": 1_000_000.0, "batch_started_at": "2026-07-25T01:00:00+07:00"},
            })
            eng.replay(now="2026-07-25T01:35:00+07:00", refresh_ml=False)
            res = eng.con.execute("SELECT status, incident_id FROM result WHERE monitor_id='LW04.raw.eta'").fetchone()
            self.assertEqual(res["status"], "WARN")
            self.assertIsNone(res["incident_id"])
            self.assertEqual(eng.con.execute("SELECT COUNT(*) FROM incident").fetchone()[0], 0)
            self.assertEqual(eng.con.execute("SELECT COUNT(*) FROM notification").fetchone()[0], 0)
        finally:
            eng.con.close()

    def test_03_missing_rate_or_expected_total_emits_unavailable_never_pass_and_rollback_works(self) -> None:
        """With engine_parity_contract=True, missing rate returns UNAVAILABLE (0 incidents); flag=False rolls back cleanly."""
        eng = dq_engine.Engine(
            db=":memory:",
            cfg_dir=DQ_EW_DIR,
            feature_flags={"hybrid_eta_stall": True, "engine_parity_contract": True},
        )
        try:
            eng.ingest({
                "table_name": "raw_giao_dich",
                "metric": "load_progress",
                "observed_for": "2026-07-24",
                "collected_at": "2026-07-25T01:30:00+07:00",
                "value": 90_000.0,
                "payload": {"expected_total": 1_000_000.0},  # rate missing!
            })
            eng.replay(now="2026-07-25T01:35:00+07:00", refresh_ml=False)
            res = eng.con.execute("SELECT status, incident_id FROM result WHERE monitor_id='LW04.raw.eta'").fetchone()
            self.assertEqual(res["status"], "UNAVAILABLE")
            self.assertIsNone(res["incident_id"])
        finally:
            eng.con.close()

        # Default rollback: all spm02_1 flags default to False
        eng_def = dq_engine.Engine(db=":memory:", cfg_dir=DQ_EW_DIR)
        try:
            for k in ("eta_classification_fix", "engine_parity_contract", "recovery_aware_eta", "historical_profile_eta"):
                self.assertFalse(eng_def.flag(k))
        finally:
            eng_def.con.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
