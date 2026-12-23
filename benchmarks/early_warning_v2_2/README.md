# Benchmark v2.2 — SP-M02.1 Engine Parity, Alert Precision & Sealed Holdout

- **Frozen prior benchmarks (0 lines modified):**
  - `benchmarks/early_warning/` (v1 — SP-M01)
  - `benchmarks/early_warning_v2/` (v2 — SP-M01.1)
  - `benchmarks/early_warning_v2_1/` (v2.1 — SP-M02)
- **Key upgrades in v2.2:**
  1. **Zero Benchmark-Engine Divergence (F-47, F-50):** Every batch run executes through real `dq_ew.engine.Engine` (`refresh_ml=False`) with 6-layer operational metric separation (`model_prediction -> detection_result -> policy_decision -> incident_creation -> notification_creation -> notification_delivery`).
  2. **Fair ETA Strategy Evaluation (F-48):** All 6 candidate strategies evaluated across all 5 horizons (`120, 90, 60, 30, 15` min) with MAE, RMSE, MedAE, availability, precision, recall, F1, missed rate, and false alarm rate.
  3. **Recovery-Aware & Causal Historical Profile Ablation (`A0, A6, B1, B2, B3, B4, B5`)** on 420 observed runs (`101..130` & `201..230`) plus `expected_total` error sweep (`±5%, ±10%, ±20%`).
  4. **Operator-Day False Notification Denominator & 6 Subcategories (F-51):** Distinct `(operator_id, shift_date)` roster accounting.
  5. **Sealed Unseen Holdout (F-52):** Disjoint seeds `501..530` with an independent 10-regime generator locked prior to evaluation (`holdout_manifest.json`).

## Run Commands

```powershell
python -W default benchmarks/early_warning_v2_2/runner.py
python -W default -m unittest benchmarks.early_warning_v2_2.test_benchmark -v
```
