# Benchmark v2.3 — SP-M03 Input Reliability, ETA Robustness & Operational Safety

- **Frozen benchmarks (0 lines modified):** `v1`, `v2`, `v2.1`, `v2.2`.
- **Upgrades in v2.3:**
  1. **Strict Stable-Key Parity Auditor (`parity.py`, F-55):** Detects missing (first/middle/last), extra, duplicate, out-of-order checkpoints, timestamp/status/severity/priority/reason_code/incident/notification/delivery mismatches.
  2. **5 Datasets:** (A) Frozen Observed 420 batches, (B) Regression Holdout 300 batches (`501..530`), (C) Expected Total Stress (`-30%..+30%` with history + single-source-only + missing/stale/dynamic/conflict/zero/`<loaded`), (D) 13 Operational Stress cases, (E) New Sealed Holdout 360 batches (`701..730`, 12 regimes × 30 seeds, locked with per-component SHA-256 manifest).
  3. **Real Delivery Confirmation (`delivery_reliability.py`, F-56):** Never assumes `notif_delivered = notif_created`.
  4. **Online Replay vs Batch Replay Verification:** Confirms 0 divergence when evaluating checkpoint-by-checkpoint.

## Run Commands

```powershell
python -W default benchmarks/early_warning_v2_3/runner.py
python -W default -m unittest benchmarks.early_warning_v2_3.test_benchmark -v
```
