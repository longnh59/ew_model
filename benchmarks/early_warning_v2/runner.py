"""Independent Benchmark v2 Runner (SP-M01.1 — Agents 1, 2, 3, 6).

Executes:
  1. 48 independent templates x 30 pre-declared seeds (101..130) through real
     dq_ew Engine/detect/ml_layer and unified walk-forward baselines.
  2. Multi-horizon ETA validation at 120, 90, 60, 30, 15 min before FIXED
     240-min SLA separating:
       - Task A: Completion time regression (MAE, RMSE in minutes)
       - Task B: SLA breach binary/probability classification (Precision,
         Recall, F1, P1 Missed Rate, Brier score)
  3. Multi-horizon Time-Series Forecasting (h=1, 3, 7 days) MAE/RMSE.
  4. Independent audit reproductions of v1 findings:
       - S28 v1 (seeds 7, 19, 42): verifies actual_finish = 210, 240, 210 min
         against fixed 240m SLA (0 breaches!).
       - S20 v1 (seed 7): verifies explicit 3 PRE_ANOMALY_FP + 1 TP = 4 events!

Writes:
  - benchmarks/early_warning_v2/results.json
  - benchmarks/early_warning_v2/raw_events.jsonl
  - benchmarks/early_warning_v2/scenario_results.csv
"""
from __future__ import annotations

import csv
import gzip
import json
import math
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DQ_EW_DIR = REPO_ROOT / "dq_ew"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(DQ_EW_DIR) not in sys.path:
    sys.path.insert(0, str(DQ_EW_DIR))

import detect  # noqa: E402
import ml_layer  # noqa: E402

from benchmarks.early_warning.generators import (  # noqa: E402
    generate_ar1_seasonal_series as v1_gen_ar1,
    generate_batch_progress_history as v1_gen_batch,
)
from benchmarks.early_warning_v2.baselines import forecast_errors  # noqa: E402
from benchmarks.early_warning_v2.evaluators import classify_events  # noqa: E402
from benchmarks.early_warning_v2.event_schema import (  # noqa: E402
    GroundTruthWindow,
    RawMeasurementEvent,
)
from benchmarks.early_warning_v2.generators import (  # noqa: E402
    SEEDS_30,
    generate_ar1_seasonal_series,
    generate_fixed_sla_batch_dataset,
    iso_at,
)
from benchmarks.early_warning_v2.metrics import (  # noqa: E402
    compute_brier,
    compute_five_level_metrics,
)
from benchmarks.early_warning_v2.scenario_registry import (  # noqa: E402
    REQUIRED_GROUPS,
    TEMPLATE_CATALOG,
    run_all_v2_templates,
)

ETA_HORIZONS_MIN = (120, 90, 60, 30, 15)


def reproduce_v1_s28_deadline_audit() -> dict[str, Any]:
    """Reproduce independent audit of v1 S28 on seeds (7, 19, 42) against fixed 240m SLA."""
    fixed_sla_min = 240.0
    rows = []
    for seed in (7, 19, 42):
        batches = v1_gen_batch(seed=seed + 116, n_batches=24, expected_rows=1_000_000.0, nonlinear_tail=True)
        test_batch = batches[20]
        finish = float(test_batch["finish_min"])
        rows.append({
            "seed": seed,
            "v1_test_batch_id": test_batch["batch_id"],
            "actual_finish_min": finish,
            "fixed_sla_min": fixed_sla_min,
            "breached_fixed_240m_sla": finish > fixed_sla_min,
            "v1_leaked_deadline_min": finish - 35.0,
        })
    return {
        "fixed_sla_minutes": fixed_sla_min,
        "seeds_audited": [7, 19, 42],
        "breaches_under_fixed_240m_sla": sum(1 for r in rows if r["breached_fixed_240m_sla"]),
        "per_seed": rows,
    }


def reproduce_v1_s20_four_events_audit() -> dict[str, Any]:
    """Reproduce v1 S20 on seed=7 showing all 4 alert events explicitly (3 PRE_ANOMALY_FP + 1 TP)."""
    s_stl = v1_gen_ar1(seed=7 + 113, n_days=45, base_level=22000.0, daily_trend=60.0, noise_rel=0.03)
    recs = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"] * 0.62 if i == 41 else x["value"]} for i, x in enumerate(s_stl)]
    gts = ["pre_anomaly" if i < 41 else ("anomaly" if i == 41 else "post_recovery") for i in range(45)]
    gt = GroundTruthWindow(
        "V1-S20-AUDIT", "raw_giao_dich", "STL.raw.volume", "V1-S20-s7", "stl_volume_drop",
        True, "P2", "reactive_anomalies", recs[41]["timestamp"], recs[41]["timestamp"], None, recs[41]["timestamp"],
    )
    evs: list[RawMeasurementEvent] = []
    for idx in range(36, len(recs)):
        st_s, _, _, _, _, z = detect.stl_band([r["value"] for r in recs[:idx]], recs[idx]["value"], 3.5, 2.5, 7)
        evs.append(RawMeasurementEvent(
            event_id=f"audit:S20:s7:{recs[idx]['day']}",
            model="ew_engine", scenario_id="V1-S20-AUDIT", template_id="V2-S20", seed=7, group="Volume",
            asset_id="raw_giao_dich", monitor_id="STL.raw.volume", occurrence_id="V1-S20-s7",
            anomaly_type="stl_volume_drop", observed_for=recs[idx]["day"], timestamp=recs[idx]["timestamp"],
            value=round(recs[idx]["value"], 2), score=round(abs(z), 4), status=st_s, ground_truth_state=gts[idx],
        ))
    classify_events(evs, gt)
    alerts = [e for e in evs if e.status in ("WARN", "FAIL")]
    return {
        "seed": 7,
        "total_measurements": len(evs),
        "total_alert_events": len(alerts),
        "pre_anomaly_fp_count": sum(1 for e in alerts if e.classification == "PRE_ANOMALY_FP"),
        "tp_count": sum(1 for e in alerts if e.classification == "TP"),
        "alert_events": [
            {"day": e.observed_for, "status": e.status, "score": e.score, "classification": e.classification}
            for e in alerts
        ],
    }


def run_multi_horizon_eta_validation(seeds: tuple[int, ...] = SEEDS_30) -> dict[str, Any]:
    """Validate ETA at 120, 90, 60, 30, 15 min before FIXED 240-min SLA (Agent 3).

    Strictly separates:
      - Task 1: Completion time regression (MAE, RMSE in minutes)
      - Task 2: SLA breach classification & probability (Precision, Recall, F1,
        P1 Missed Rate, Brier score)
    Strictly temporal split (first 20 batches train, last 14 batches held-out test).
    """
    fixed_sla_min = 240.0
    per_horizon: dict[str, dict[str, Any]] = {}

    for h in ETA_HORIZONS_MIN:
        obs_elapsed_target = fixed_sla_min - float(h)  # e.g., 120, 150, 180, 210, 225 min
        lin_act, lin_pred = [], []
        ml_act, ml_pred = [], []
        y_breach: list[int] = []
        lin_cls, ml_cls = [], []
        lin_prob, ml_prob = [], []

        for seed in seeds:
            batches = generate_fixed_sla_batch_dataset(
                seed=seed + 3000, n_batches=34, fixed_sla_minutes=fixed_sla_min, start_date="2026-07-01"
            )
            train_b, test_b = batches[:20], batches[20:]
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
            ml_pred_model = ml_layer.MLEtaPredictor(min_batches=10).fit(train_samples)

            for b in test_b:
                # Only batches still running at obs_elapsed_target can be forecasted at horizon h
                cps_before = [cp for cp in b["checkpoints"][:-1] if cp["elapsed_min"] <= obs_elapsed_target]
                if not cps_before:
                    continue
                cp = cps_before[-1]
                # If batch already finished before obs_elapsed_target, skip horizon h
                if b["actual_finish_min"] <= obs_elapsed_target:
                    continue
                rem_rows = max(0.0, cp["total"] - cp["loaded"])
                lin_rem = (rem_rows / max(cp["rate_per_s"], 1e-6)) / 60.0
                now_dt = datetime.fromisoformat(cp["collected_at"])
                ml_dt = ml_pred_model.predict_eta(
                    now_dt, cp["elapsed_min"], cp["total"], cp["loaded"], cp["rate_per_s"], cp["is_weekend"]
                )
                ml_rem = (ml_dt - now_dt).total_seconds() / 60.0 if ml_dt is not None else lin_rem

                lin_act.append(cp["actual_remaining_min"])
                lin_pred.append(lin_rem)
                ml_act.append(cp["actual_remaining_min"])
                ml_pred.append(ml_rem)

                actual_b = 1 if b["breached_sla"] else 0
                y_breach.append(actual_b)

                lin_late = (cp["elapsed_min"] + lin_rem) - fixed_sla_min
                ml_late = (cp["elapsed_min"] + ml_rem) - fixed_sla_min
                lin_cls.append(1 if lin_late > 0.0 else 0)
                ml_cls.append(1 if ml_late > 0.0 else 0)
                # Calibrated logistic proxy for breach probability from predicted lateness margin (scale=20 min)
                lin_prob.append(1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, lin_late / 20.0)))))
                ml_prob.append(1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, ml_late / 20.0)))))

        def _cls_stats(y_t: list[int], y_p: list[int], probs: list[float]) -> dict[str, Any]:
            tp = sum(1 for a, b in zip(y_t, y_p) if a == 1 and b == 1)
            fp = sum(1 for a, b in zip(y_t, y_p) if a == 0 and b == 1)
            tn = sum(1 for a, b in zip(y_t, y_p) if a == 0 and b == 0)
            fn = sum(1 for a, b in zip(y_t, y_p) if a == 1 and b == 0)
            prec = tp / (tp + fp) if (tp + fp) else 0.0
            rec = tp / (tp + fn) if (tp + fn) else 0.0
            f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
            p1_miss = fn / (tp + fn) if (tp + fn) else 0.0
            return {
                "n_active_batches": len(y_t),
                "breaches_actual": tp + fn,
                "tp": tp, "fp": fp, "tn": tn, "fn": fn,
                "precision": round(prec, 4),
                "recall": round(rec, 4),
                "f1_score": round(f1, 4),
                "p1_missed_rate": round(p1_miss, 4),
                "brier_score": compute_brier(y_t, probs),
            }

        per_horizon[f"{h}m_before_sla"] = {
            "horizon_min_before_sla": h,
            "observation_elapsed_min": obs_elapsed_target,
            "task_1_completion_time_regression": {
                "linear_eta": forecast_errors(lin_act, lin_pred),
                "ml_eta": forecast_errors(ml_act, ml_pred),
            },
            "task_2_sla_breach_classification": {
                "linear_eta": _cls_stats(y_breach, lin_cls, lin_prob),
                "ml_eta": _cls_stats(y_breach, ml_cls, ml_prob),
            },
        }

    return {
        "fixed_sla_minutes": fixed_sla_min,
        "seeds_count": len(seeds),
        "note": "Regression MAE/RMSE and SLA breach classification are evaluated separately; lower MAE does NOT guarantee lower P1 missed rate.",
        "by_horizon": per_horizon,
    }


def run_multi_horizon_timeseries_forecasting(seeds: tuple[int, ...] = SEEDS_30) -> dict[str, Any]:
    """Walk-forward time-series MAE/RMSE across horizons h = 1, 3, 7 days on 30 seeds."""
    horizons = (1, 3, 7)
    methods = ("moving_average", "seasonal_naive", "ew_mad_dow", "ew_holt_winters", "ew_stl")
    out: dict[str, dict[str, Any]] = {}

    for h in horizons:
        act_m: dict[str, list[float]] = {m: [] for m in methods}
        pred_m: dict[str, list[float]] = {m: [] for m in methods}
        for seed in seeds:
            series = generate_ar1_seasonal_series(
                seed=seed + 4000, n_days=75, base_level=20000.0, daily_trend=120.0, noise_rel=0.035
            )
            vals = [x["value"] for x in series]
            dows = [x["dow"] for x in series]
            for t in range(28, len(vals) - h + 1):
                hist = vals[:t]  # strictly < t
                target_idx = t + h - 1
                y_true = vals[target_idx]

                # Moving average 14-day mean
                p_ma = st.fmean(hist[-14:])
                # Seasonal naive: most recent observation of same weekday strictly < t
                same_dow_idx = [i for i in range(t) if dows[i] == dows[target_idx]]
                p_sn = vals[same_dow_idx[-1]]
                p_mad = st.median([vals[i] for i in same_dow_idx[-12:]])

                # Recursive walk-forward h-step for HW and STL using only past hist
                hw_buf = list(hist)
                stl_buf = list(hist)
                p_hw = p_sn
                p_stl = p_sn
                for _ in range(h):
                    _, p_hw, _, _, _, _ = detect.holt_winters_band(hw_buf, hw_buf[-1], 3.5, 2.5, 7)
                    hw_buf.append(p_hw)
                    _, p_stl, _, _, _, _ = detect.stl_band(stl_buf, stl_buf[-1], 3.5, 2.5, 7)
                    stl_buf.append(p_stl)

                for m_name, p_val in (
                    ("moving_average", p_ma),
                    ("seasonal_naive", p_sn),
                    ("ew_mad_dow", p_mad),
                    ("ew_holt_winters", p_hw),
                    ("ew_stl", p_stl),
                ):
                    act_m[m_name].append(y_true)
                    pred_m[m_name].append(p_val)

        out[f"horizon_{h}d"] = {m: forecast_errors(act_m[m], pred_m[m]) for m in methods}
    return out


def run_benchmark_v2(
    seeds: tuple[int, ...] = SEEDS_30,
    write_outputs: bool = True,
) -> dict[str, Any]:
    all_summaries: list[dict[str, Any]] = []
    all_events: list[RawMeasurementEvent] = []
    clean_days_ew = 0

    for seed in seeds:
        s_list, e_list, cd = run_all_v2_templates(seed=seed)
        all_summaries.extend(s_list)
        all_events.extend(e_list)
        clean_days_ew += cd

    # Compute exact clean days per model from raw events
    clean_days_by_model: dict[str, int] = defaultdict(int)
    for e in all_events:
        if e.ground_truth_state in ("normal", "pre_anomaly", "post_recovery") and e.classification not in ("SKIPPED", "UNKNOWN"):
            clean_days_by_model[e.model] += 1

    # Full 5-level metrics for EW Engine (48 templates x 30 seeds)
    ew_full = compute_five_level_metrics(
        model="ew_engine",
        scenario_rows=all_summaries,
        raw_events=all_events,
        clean_days_observed=clean_days_by_model["ew_engine"],
    )

    # Shared apples-to-apples comparison (templates evaluated by ALL 4 models: ew_engine + 3 baselines)
    shared_tpls = {s["template_id"] for s in all_summaries if s["model"] == "fixed_threshold"}
    shared_summaries = [s for s in all_summaries if s["template_id"] in shared_tpls]
    shared_events = [e for e in all_events if e.template_id in shared_tpls]
    shared_clean: dict[str, int] = defaultdict(int)
    for e in shared_events:
        if e.ground_truth_state in ("normal", "pre_anomaly", "post_recovery") and e.classification not in ("SKIPPED", "UNKNOWN"):
            shared_clean[e.model] += 1

    shared_comparison = {}
    for m_name in ("fixed_threshold", "moving_average", "seasonal_naive", "ew_engine"):
        shared_comparison[m_name] = compute_five_level_metrics(
            model=m_name,
            scenario_rows=shared_summaries,
            raw_events=shared_events,
            clean_days_observed=shared_clean[m_name],
        )

    # Per-template summary for ew_engine across 30 seeds
    by_tpl: dict[str, list[dict]] = defaultdict(list)
    for s in all_summaries:
        if s["model"] == "ew_engine":
            by_tpl[s["template_id"]].append(s)
    per_template_summary = []
    for meta in TEMPLATE_CATALOG:
        tid = meta["template_id"]
        rows = by_tpl.get(tid, [])
        if not rows:
            continue
        anoms = [r for r in rows if r["ground_truth"] == "anomaly"]
        norms = [r for r in rows if r["ground_truth"] == "normal"]
        per_template_summary.append({
            "template_id": tid,
            "v1_id": meta["v1_id"],
            "group": meta["group"],
            "kind": meta["kind"],
            "method_used": rows[0]["method_used"],
            "capability_class": rows[0]["capability_class"],
            "lead_time_domain": rows[0]["lead_time_domain"],
            "seeds_run": len(rows),
            "anomaly_runs": len(anoms),
            "normal_runs": len(norms),
            "tp_runs": sum(1 for r in rows if r["scenario_outcome"] == "TP"),
            "fp_runs": sum(1 for r in rows if r["scenario_outcome"] == "FP"),
            "fn_runs": sum(1 for r in rows if r["scenario_outcome"] == "FN"),
            "tn_runs": sum(1 for r in rows if r["scenario_outcome"] == "TN"),
            "total_pre_anomaly_fp_events": sum(r["pre_anomaly_fp_count"] for r in rows),
            "total_fp_events": sum(r["fp_event_count"] for r in rows),
            "total_tp_events": sum(r["tp_event_count"] for r in rows),
        })

    eta_multi = run_multi_horizon_eta_validation(seeds=seeds)
    ts_multi = run_multi_horizon_timeseries_forecasting(seeds=seeds)
    s28_audit = reproduce_v1_s28_deadline_audit()
    s20_audit = reproduce_v1_s20_four_events_audit()

    payload = {
        "benchmark_version": "SP-M01.1-v2",
        "seeds_predeclared": list(seeds),
        "seeds_count": len(seeds),
        "independent_templates_count": len(TEMPLATE_CATALOG),
        "required_groups": list(REQUIRED_GROUPS),
        "note_on_independence": (
            "48 independent scenario templates x 30 deterministic seeds = 1,440 runs. "
            "Seed replications are NOT independent business scenarios; Wilson 95% CIs are computed over independent templates."
        ),
        "v1_audit_reproductions": {
            "s28_fixed_240m_sla_audit": s28_audit,
            "s20_four_events_audit": s20_audit,
        },
        "ew_engine_five_level_metrics": ew_full,
        "shared_univariate_five_level_comparison": {
            "shared_templates_count": len(shared_tpls),
            "models": shared_comparison,
        },
        "multi_horizon_eta_validation": eta_multi,
        "multi_horizon_timeseries_forecasting": ts_multi,
        "per_template_summary": per_template_summary,
    }

    if write_outputs:
        out_dir = Path(__file__).resolve().parent
        (out_dir / "results.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        # Write raw_events.jsonl.gz (deterministic gzip mtime=0 for compact Git storage & 100% raw-event auditability)
        with open(out_dir / "raw_events.jsonl.gz", "wb") as raw_bin:
            with gzip.GzipFile(filename="raw_events.jsonl", mode="wb", fileobj=raw_bin, mtime=0) as gz:
                for ev in all_events:
                    gz.write((json.dumps(ev.to_dict(), ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))

        # Write scenario_results.csv (all scenario-level rows for ew_engine + baselines)
        csv_fields = [
            "model", "scenario_id", "template_id", "seed", "group", "priority", "ground_truth",
            "lead_time_domain", "method_used", "capability_class", "scenario_outcome",
            "first_tp_at", "first_any_alert_at", "lead_time_min", "detection_delay_min",
            "actionable_early_warning", "measurement_total", "alert_event_total",
            "tp_event_count", "fp_event_count", "pre_anomaly_fp_count",
            "incident_count", "notification_measured", "notification_count", "duplicate_notifications", "notes",
        ]
        with open(out_dir / "scenario_results.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=csv_fields)
            w.writeheader()
            for s in all_summaries:
                w.writerow({k: s.get(k) for k in csv_fields})

    return payload


if __name__ == "__main__":
    res = run_benchmark_v2()
    l1 = res["ew_engine_five_level_metrics"]["level_1_scenario"]
    l3 = res["ew_engine_five_level_metrics"]["level_3_alert_event"]
    print(f"Benchmark v2 complete: {res['independent_templates_count']} templates x {res['seeds_count']} seeds = {l1['total_runs']} runs")
    print(f"L1 Scenario -> Prec={l1['precision']} Rec={l1['recall']} F1={l1['f1_score']} FPR={l1['false_positive_rate']} P1_miss={l1['p1_missed_rate']}")
    print(f"L3 Alert-Event -> Prec={l3['precision']} Rec={l3['recall']} F1={l3['f1_score']} PreAnomFP={l3['pre_anomaly_fp_events']} FalseAlerts/day={l3['false_alerts_per_day']}")
    print("S28 v1 Audit:", [(x["seed"], x["actual_finish_min"], x["breached_fixed_240m_sla"]) for x in res["v1_audit_reproductions"]["s28_fixed_240m_sla_audit"]["per_seed"]])
    print("S20 v1 Audit:", res["v1_audit_reproductions"]["s20_four_events_audit"])
