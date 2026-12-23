"""Walk-forward multi-seed benchmark runner for SP-M01.

Separates:
  1. Detection & Early Warning metrics across 35 scenarios x 3 seeds (105 runs).
  2. Walk-forward Forecasting metrics (MAE, RMSE) for 1-step time-series
     forecasters (MovingAverage, SeasonalNaive, EW_MAD, EW_HOLT_WINTERS, EW_STL)
     and Batch SLA remaining-minutes forecasters (Linear ETA vs MLEtaPredictor).
  3. Walk-forward ML AlertClassifier out-of-sample vs in-sample Brier audit.

Writes machine-readable output to benchmarks/early_warning/results.json.
"""
from __future__ import annotations

import json
import math
import random
import statistics as st
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DQ_EW_DIR = REPO_ROOT / "dq_ew"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(DQ_EW_DIR) not in sys.path:
    sys.path.insert(0, str(DQ_EW_DIR))

import detect  # noqa: E402
import ml_layer  # noqa: E402

from benchmarks.early_warning.baselines import (  # noqa: E402
    FixedThresholdBaseline,
    MovingAverageBaseline,
    SeasonalNaiveBaseline,
    forecast_errors,
)
from benchmarks.early_warning.generators import (  # noqa: E402
    generate_ar1_seasonal_series,
    generate_batch_progress_history,
)
from benchmarks.early_warning.metrics import (  # noqa: E402
    aggregate_seed_detection_metrics,
    compute_brier_score,
    compute_detection_metrics,
)
from benchmarks.early_warning.scenarios import REQUIRED_GROUPS, run_all_scenarios  # noqa: E402

DEFAULT_SEEDS = (7, 19, 42)


def run_walk_forward_timeseries_forecasting(seeds: tuple[int, ...] = DEFAULT_SEEDS) -> dict:
    """Walk-forward 1-step forecasting MAE/RMSE on clean trending + seasonal series."""
    methods = ("moving_average", "seasonal_naive", "ew_mad_dow", "ew_holt_winters", "ew_stl")
    actuals_all: dict[str, list[float]] = {m: [] for m in methods}
    preds_all: dict[str, list[float]] = {m: [] for m in methods}

    for seed in seeds:
        # Clean trending + weekly seasonal series (90 days: train warmup 28, walk-forward test 62 days)
        series = generate_ar1_seasonal_series(
            seed=seed + 500, n_days=90, base_level=20000.0, daily_trend=120.0, noise_rel=0.035
        )
        vals = [x["value"] for x in series]
        dows = [x["dow"] for x in series]
        ma_res = MovingAverageBaseline().evaluate_series(vals, window=14)
        sn_res = SeasonalNaiveBaseline().evaluate_series(vals, season_len=7)

        for t in range(28, len(vals)):
            hist = vals[:t]  # strictly past < t (zero leakage)
            y = vals[t]

            actuals_all["moving_average"].append(y)
            preds_all["moving_average"].append(ma_res[t]["pred"])

            actuals_all["seasonal_naive"].append(y)
            preds_all["seasonal_naive"].append(sn_res[t]["pred"])

            # EW MAD same day-of-week median (up to 12 most recent points)
            same_dow = [vals[i] for i in range(t) if dows[i] == dows[t]][-12:]
            _, m_mad, _, _, _, _ = detect.mad_band(same_dow, y, k_fail=3.5, k_warn=2.5)
            actuals_all["ew_mad_dow"].append(y)
            preds_all["ew_mad_dow"].append(m_mad)

            _, f_hw, _, _, _, _ = detect.holt_winters_band(hist, y, k_fail=3.5, k_warn=2.5, season_len=7)
            actuals_all["ew_holt_winters"].append(y)
            preds_all["ew_holt_winters"].append(f_hw)

            _, f_stl, _, _, _, _ = detect.stl_band(hist, y, k_fail=3.5, k_warn=2.5, season_len=7)
            actuals_all["ew_stl"].append(y)
            preds_all["ew_stl"].append(f_stl)

    return {m: forecast_errors(actuals_all[m], preds_all[m]) for m in methods}


def run_walk_forward_eta_forecasting(seeds: tuple[int, ...] = DEFAULT_SEEDS) -> dict:
    """Walk-forward ETA remaining-minutes MAE/RMSE: Linear ETA vs MLEtaPredictor.

    Also audits in-sample vs out-of-sample MAE for MLEtaPredictor to quantify
    the impact of in-sample gating in ml_layer.py:282-290.
    """
    out = {}
    for regime_name, nonlinear in (("linear_batches", False), ("nonlinear_tail_batches", True)):
        lin_act, lin_pred = [], []
        ml_act, ml_pred = [], []
        insample_ml_maes, insample_lin_maes = [], []
        active_count = 0

        for seed in seeds:
            batches = generate_batch_progress_history(
                seed=seed + (700 if nonlinear else 600),
                n_batches=32,
                expected_rows=1_000_000.0,
                nonlinear_tail=nonlinear,
            )
            # Temporal split: first 18 batches train, last 14 batches held-out test
            train_b, test_b = batches[:18], batches[18:]
            train_samples = []
            for b in train_b:
                for cp in b["checkpoints"][:-1]:
                    train_samples.append({
                        "batch_id": b["batch_id"],
                        "elapsed_min": cp["elapsed_min"],
                        "progress_pct": cp["loaded"] / max(cp["total"], 1.0),
                        "remaining_rows": max(0.0, cp["total"] - cp["loaded"]),
                        "rate_per_s": cp["rate_per_s"],
                        "is_weekend": cp["is_weekend"],
                        "actual_remaining_min": cp["actual_remaining_min"],
                    })
            pred = ml_layer.MLEtaPredictor(min_batches=10).fit(train_samples)
            if pred.active:
                active_count += 1
            if pred.ml_mae is not None:
                insample_ml_maes.append(pred.ml_mae)
            if pred.linear_mae is not None:
                insample_lin_maes.append(pred.linear_mae)

            for b in test_b:
                for cp in b["checkpoints"][:-1]:
                    rem_rows = max(0.0, cp["total"] - cp["loaded"])
                    lin_est = rem_rows / max(cp["rate_per_s"], 1e-6) / 60.0
                    lin_act.append(cp["actual_remaining_min"])
                    lin_pred.append(lin_est)
                    now_dt = datetime.fromisoformat(cp["collected_at"])
                    ml_eta_dt = pred.predict_eta(
                        now_dt, cp["elapsed_min"], cp["total"], cp["loaded"],
                        cp["rate_per_s"], cp["is_weekend"],
                    )
                    ml_est = (ml_eta_dt - now_dt).total_seconds() / 60.0 if ml_eta_dt is not None else None
                    ml_act.append(cp["actual_remaining_min"])
                    ml_pred.append(ml_est if ml_est is not None else lin_est)

        out[regime_name] = {
            "linear_eta_oos": forecast_errors(lin_act, lin_pred),
            "ml_eta_oos": forecast_errors(ml_act, ml_pred),
            "ml_active_seeds": active_count,
            "total_seeds": len(seeds),
            "ml_insample_mae_avg": round(st.fmean(insample_ml_maes), 4) if insample_ml_maes else None,
            "linear_insample_mae_avg": round(st.fmean(insample_lin_maes), 4) if insample_lin_maes else None,
        }
    return out


def run_walk_forward_alert_classifier_audit(seeds: tuple[int, ...] = DEFAULT_SEEDS) -> dict:
    """Audit AlertClassifier out-of-sample Brier vs in-sample Brier gating (ml_layer.py:121-125).

    Tests two regimes:
      1. Pure-noise small sample (n_train=14): no true signal -> verifies whether
         in-sample Brier gating falsely activates an overfitted classifier!
      2. Informative historical sample (n_train=40, n_test=30): tests whether
         train-serve skew (hardcoded fp_rate=0.1 at inference in engine.py:874)
         degrades out-of-sample Brier score.
    """
    noise_false_activations = 0
    noise_oos_brier_ml, noise_oos_brier_prior = [], []

    info_oos_brier_true_feat, info_oos_brier_engine_skew, info_oos_brier_prior = [], [], []
    info_active_seeds = 0

    for seed in seeds:
        rng = random.Random(seed + 800)
        # Regime 1: Pure noise small sample (n_train=14, n_test=40)
        clf = ml_layer.AlertClassifier(min_samples=10)
        X_tr, y_tr = [], []
        for _ in range(14):
            y = 1 if rng.random() < 0.5 else 0
            X_tr.append(clf.featurize(rng.uniform(0.0, 0.5), rng.uniform(2.0, 6.0), rng.random() < 0.5, rng.random() < 0.3, rng.randint(1, 3), rng.randint(0, 2)))
            y_tr.append(y)
        clf.fit(X_tr, y_tr)
        if clf.active:
            noise_false_activations += 1
        prior = st.fmean(y_tr)
        y_te, p_ml, p_pr = [], [], []
        for _ in range(40):
            y = 1 if rng.random() < 0.5 else 0
            x = clf.featurize(rng.uniform(0.0, 0.5), rng.uniform(2.0, 6.0), rng.random() < 0.5, rng.random() < 0.3, rng.randint(1, 3), rng.randint(0, 2))
            y_te.append(y)
            p_val = clf.predict_proba(x)
            p_ml.append(p_val if p_val is not None else prior)
            p_pr.append(prior)
        noise_oos_brier_ml.append(compute_brier_score(y_te, p_ml))
        noise_oos_brier_prior.append(compute_brier_score(y_te, p_pr))

        # Regime 2: Informative signal (high fp_rate & low z -> FP; low fp_rate & high z -> real)
        clf2 = ml_layer.AlertClassifier(min_samples=10)
        X2_tr, y2_tr = [], []
        for _ in range(45):
            is_real = 1 if rng.random() < 0.55 else 0
            fp_r = rng.uniform(0.0, 0.15) if is_real else rng.uniform(0.45, 0.85)
            z = rng.uniform(4.2, 8.0) if is_real else rng.uniform(2.6, 3.8)
            X2_tr.append(clf2.featurize(fp_r, z, is_real == 1, rng.random() < 0.2, 2 if is_real else 1, 2 if is_real else 0))
            y2_tr.append(is_real)
        clf2.fit(X2_tr, y2_tr)
        if clf2.active:
            info_active_seeds += 1
        prior2 = st.fmean(y2_tr)
        y2_te, p_true, p_skew, p_pr2 = [], [], [], []
        for _ in range(40):
            is_real = 1 if rng.random() < 0.55 else 0
            fp_r = rng.uniform(0.0, 0.15) if is_real else rng.uniform(0.45, 0.85)
            z = rng.uniform(4.2, 8.0) if is_real else rng.uniform(2.6, 3.8)
            is_wk = rng.random() < 0.2
            cnt = 2 if is_real else 1
            sev = 2 if is_real else 0
            y2_te.append(is_real)
            pt_val = clf2.predict_proba(clf2.featurize(fp_r, z, is_real == 1, is_wk, cnt, sev))
            p_true.append(pt_val if pt_val is not None else prior2)
            # Simulates engine.py:874 hardcoded fp_rate=0.1 at inference!
            ps_val = clf2.predict_proba(clf2.featurize(0.1, z, is_real == 1, is_wk, cnt, sev))
            p_skew.append(ps_val if ps_val is not None else prior2)
            p_pr2.append(prior2)
        info_oos_brier_true_feat.append(compute_brier_score(y2_te, p_true))
        info_oos_brier_engine_skew.append(compute_brier_score(y2_te, p_skew))
        info_oos_brier_prior.append(compute_brier_score(y2_te, p_pr2))

    return {
        "small_noise_regime": {
            "n_train": 14,
            "n_test": 40,
            "false_activations_by_insample_gate": noise_false_activations,
            "total_seeds": len(seeds),
            "oos_brier_ml_avg": round(st.fmean(noise_oos_brier_ml), 4),
            "oos_brier_prior_avg": round(st.fmean(noise_oos_brier_prior), 4),
        },
        "informative_signal_regime": {
            "n_train": 45,
            "n_test": 40,
            "active_seeds": info_active_seeds,
            "oos_brier_prior_avg": round(st.fmean(info_oos_brier_prior), 4),
            "oos_brier_ml_true_fp_rate_avg": round(st.fmean(info_oos_brier_true_feat), 4),
            "oos_brier_ml_engine_hardcoded_0_1_avg": round(st.fmean(info_oos_brier_engine_skew), 4),
        },
    }


def compute_baseline_detection_comparison(per_seed_scenarios: dict[int, list[dict]]) -> dict:
    """Compare FixedThreshold, MovingAverage, SeasonalNaive vs EW Engine on shared univariate scenarios."""
    baselines = ("fixed_threshold", "moving_average", "seasonal_naive")
    out = {}
    for b_name in baselines:
        seed_ms = []
        for scens in per_seed_scenarios.values():
            subset = [s for s in scens if b_name in s.get("baseline_alerts", {})]
            adapted = []
            for s in subset:
                adapted.append({
                    **s,
                    "alerted": bool(s["baseline_alerts"][b_name]),
                    "alert_count": 1 if s["baseline_alerts"][b_name] else 0,
                    "duplicate_alert_count": 0,
                    "lead_time_min": 0.0 if s["baseline_alerts"][b_name] else None,
                    "detection_delay_min": 0.0 if s["baseline_alerts"][b_name] else None,
                })
            seed_ms.append(compute_detection_metrics(adapted))
        out[b_name] = {
            "shared_scenarios_per_seed": seed_ms[0]["counts"]["total_scenarios"] if seed_ms else 0,
            **aggregate_seed_detection_metrics(seed_ms),
        }

    # EW Engine on the exact same shared subset for apples-to-apples comparison
    ew_subset_ms = []
    for scens in per_seed_scenarios.values():
        subset = [s for s in scens if "fixed_threshold" in s.get("baseline_alerts", {})]
        ew_subset_ms.append(compute_detection_metrics(subset))
    out["ew_engine_shared_subset"] = {
        "shared_scenarios_per_seed": ew_subset_ms[0]["counts"]["total_scenarios"] if ew_subset_ms else 0,
        **aggregate_seed_detection_metrics(ew_subset_ms),
    }
    return out


def run_benchmark(seeds: tuple[int, ...] = DEFAULT_SEEDS, write_output: bool = True) -> dict:
    per_seed_scenarios: dict[int, list[dict]] = {}
    per_seed_detection: dict[str, dict] = {}
    seed_metrics_list: list[dict] = []

    for seed in seeds:
        scens = run_all_scenarios(seed=seed)
        per_seed_scenarios[seed] = scens
        dm = compute_detection_metrics(scens)
        per_seed_detection[str(seed)] = dm
        seed_metrics_list.append(dm)

    agg_detection = aggregate_seed_detection_metrics(seed_metrics_list)
    baseline_cmp = compute_baseline_detection_comparison(per_seed_scenarios)
    ts_forecast = run_walk_forward_timeseries_forecasting(seeds=seeds)
    eta_forecast = run_walk_forward_eta_forecasting(seeds=seeds)
    clf_audit = run_walk_forward_alert_classifier_audit(seeds=seeds)

    # Taxonomy breakdown on canonical seed (seed=7)
    canonical = per_seed_scenarios[seeds[0]]
    by_class: dict[str, int] = {}
    for s in canonical:
        cls = s["capability_class"]
        by_class[cls] = by_class.get(cls, 0) + 1

    payload = {
        "benchmark_version": "SP-M01-v1",
        "seeds": list(seeds),
        "required_groups": list(REQUIRED_GROUPS),
        "scenarios_per_seed": len(canonical),
        "capability_class_counts": by_class,
        "detection_metrics": {
            "aggregated_across_seeds": agg_detection,
            "per_seed": per_seed_detection,
            "baseline_comparison_on_shared_scenarios": baseline_cmp,
        },
        "forecasting_metrics": {
            "timeseries_1step_walk_forward": ts_forecast,
            "batch_eta_remaining_min_walk_forward": eta_forecast,
        },
        "ml_layer_audit": {
            "alert_classifier_walk_forward": clf_audit,
        },
        "canonical_seed": seeds[0],
        "canonical_scenarios": canonical,
    }

    if write_output:
        out_path = Path(__file__).resolve().parent / "results.json"
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    return payload


if __name__ == "__main__":
    res = run_benchmark()
    agg = res["detection_metrics"]["aggregated_across_seeds"]
    print(f"SP-M01 Benchmark complete: {res['scenarios_per_seed']} scenarios x {len(res['seeds'])} seeds")
    print(f"Detection -> Precision={agg['precision']} Recall={agg['recall']} F1={agg['f1_score']} FPR={agg['false_positive_rate']} P1_missed={agg['avg_p1_missed']}")
    print(f"Predictive detected={agg['avg_predictive_detected']} vs Reactive detected={agg['avg_reactive_detected']}")
    print("Timeseries 1-step MAE:", {k: v["mae"] for k, v in res["forecasting_metrics"]["timeseries_1step_walk_forward"].items()})
    print("ETA OOS MAE:", {k: {"lin": v["linear_eta_oos"]["mae"], "ml": v["ml_eta_oos"]["mae"]} for k, v in res["forecasting_metrics"]["batch_eta_remaining_min_walk_forward"].items()})
