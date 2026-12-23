"""Benchmark v2.1 Runner — Ablation Study A0..A6, F-39..F-46, Validation & Holdout Splits.

Leaves benchmarks/early_warning/ (v1) and benchmarks/early_warning_v2/ (v2) frozen.
All feature flags are evaluated cleanly via Engine(..., feature_flags=...) and
explicit detect/eta_strategy kwargs without modifying v1 or v2 files.
"""
from __future__ import annotations

import csv
import gzip
import json
import math
import sqlite3
import statistics as st
import sys
import time
import tracemalloc
import zlib
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DQ_EW_DIR = REPO_ROOT / "dq_ew"
for _p in (str(REPO_ROOT), str(DQ_EW_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import detect  # noqa: E402
import engine as dq_engine  # noqa: E402
import eta_strategy  # noqa: E402
import ml_layer  # noqa: E402

from benchmarks.early_warning_v2.baselines import forecast_errors  # noqa: E402
from benchmarks.early_warning_v2.evaluators import (  # noqa: E402
    FP_CLASSIFICATIONS,
    TP_CLASSIFICATIONS,
    classify_events,
    summarize_scenario_from_events,
)
from benchmarks.early_warning_v2.event_schema import (  # noqa: E402
    GroundTruthWindow,
    IncidentEvent,
    NotificationEvent,
    RawMeasurementEvent,
)
from benchmarks.early_warning_v2.generators import (  # noqa: E402
    SEEDS_30,
    generate_ar1_seasonal_series,
    generate_categorical_series,
    generate_correlated_z_history,
    generate_fixed_sla_batch,
    generate_fixed_sla_batch_dataset,
    generate_rate_series,
    generate_storage_series,
    iso_at,
    make_dates,
)
from benchmarks.early_warning_v2.metrics import compute_five_level_metrics  # noqa: E402
from benchmarks.early_warning_v2.scenario_registry import (  # noqa: E402
    TEMPLATE_CATALOG,
    _abs_score,
    _extract_incidents_and_notifs,
)

# Strict split: Validation (15 seeds) vs Holdout (15 seeds) — ZERO tuning/selection on Holdout!
VALIDATION_SEEDS: tuple[int, ...] = SEEDS_30[:15]  # 101..115
HOLDOUT_SEEDS: tuple[int, ...] = SEEDS_30[15:]     # 116..130

ABLATION_CONFIGS: dict[str, dict[str, bool]] = {
    "A0": {
        "holiday_calendar_safety": False,
        "hybrid_eta_stall": False,
        "calendar_aware_seasonality": False,
        "cusum_recovery_and_regime": False,
        "schema_contract_classification": False,
    },
    "A1": {
        "holiday_calendar_safety": True,
        "hybrid_eta_stall": False,
        "calendar_aware_seasonality": False,
        "cusum_recovery_and_regime": False,
        "schema_contract_classification": False,
    },
    "A2": {
        "holiday_calendar_safety": False,
        "hybrid_eta_stall": True,
        "calendar_aware_seasonality": False,
        "cusum_recovery_and_regime": False,
        "schema_contract_classification": False,
    },
    "A3": {
        "holiday_calendar_safety": False,
        "hybrid_eta_stall": False,
        "calendar_aware_seasonality": True,
        "cusum_recovery_and_regime": False,
        "schema_contract_classification": False,
    },
    "A4": {
        "holiday_calendar_safety": False,
        "hybrid_eta_stall": False,
        "calendar_aware_seasonality": False,
        "cusum_recovery_and_regime": True,
        "schema_contract_classification": False,
    },
    "A5": {
        "holiday_calendar_safety": False,
        "hybrid_eta_stall": False,
        "calendar_aware_seasonality": False,
        "cusum_recovery_and_regime": False,
        "schema_contract_classification": True,
    },
    "A6": {
        "holiday_calendar_safety": True,
        "hybrid_eta_stall": True,
        "calendar_aware_seasonality": True,
        "cusum_recovery_and_regime": True,
        "schema_contract_classification": True,
    },
}

ETA_HORIZONS_MIN = (120, 90, 60, 30, 15)
ETA_STRATEGIES = (
    "linear_eta",
    "smoothed_eta",
    "robust_rolling_median_eta",
    "stall_detector",
    "ml_eta",
    "hybrid_eta",
)


def _new_engine(flags: dict[str, bool]) -> dq_engine.Engine:
    return dq_engine.Engine(db=":memory:", cfg_dir=DQ_EW_DIR, feature_flags=flags)


def _close_engine(eng: dq_engine.Engine) -> None:
    try:
        eng.con.close()
    except sqlite3.Error:
        pass


def _ingest(
    eng: dq_engine.Engine,
    table: str,
    metric: str,
    observed_for: str,
    collected_at: str,
    *,
    value: float | None = None,
    column_name: str = "",
    segment_key: str = "",
    denominator: float | None = None,
    payload: dict | str | None = None,
    excluded: int = 0,
) -> int:
    return eng.ingest({
        "table_name": table,
        "column_name": column_name,
        "metric": metric,
        "segment_key": segment_key,
        "observed_for": observed_for,
        "collected_at": collected_at,
        "value": value,
        "denominator": denominator,
        "payload": payload,
        "excluded": excluded,
    })


def _run_ew_univariate(
    *,
    flags: dict[str, bool],
    scenario_id: str,
    template_id: str,
    seed: int,
    group: str,
    table: str,
    column: str,
    metric: str,
    segment_key: str,
    monitor_id: str,
    method_used: str,
    capability_class: str,
    records: list[dict],
    gt_states: list[str],
    eval_start_idx: int,
    gt: GroundTruthWindow,
) -> tuple[dict, list[RawMeasurementEvent], list[NotificationEvent]]:
    eng = _new_engine(flags)
    try:
        for r in records:
            _ingest(
                eng, table, metric, r["day"], r["timestamp"],
                value=r["value"], column_name=column, segment_key=segment_key,
                denominator=r.get("denominator"), excluded=r.get("excluded", 0),
            )
        eng.replay(now=iso_at(records[-1]["day"], "12:00:00"), refresh_ml=False)
        eval_day = records[eval_start_idx]["day"]
        eval_ts = records[eval_start_idx]["timestamp"]
        res_rows = [
            dict(x)
            for x in eng.con.execute(
                "SELECT * FROM result WHERE monitor_id=? AND observed_for>=? ORDER BY collected_at, rowid",
                (monitor_id, eval_day),
            ).fetchall()
        ]
        incidents, notifs = _extract_incidents_and_notifs(
            eng, model="ew_engine", scenario_id=scenario_id, seed=seed, eval_from_ts=eval_ts
        )
    finally:
        _close_engine(eng)

    gt_by_day = {records[i]["day"]: gt_states[i] for i in range(len(records))}
    ew_events: list[RawMeasurementEvent] = []
    for rr in res_rows:
        day = rr["observed_for"]
        st_out = "SKIP" if rr["mode"] == "SHADOW" else rr["status"]
        ew_events.append(
            RawMeasurementEvent(
                event_id=f"ew_engine:{scenario_id}:s{seed}:{day}:{monitor_id}",
                model="ew_engine",
                scenario_id=scenario_id,
                template_id=template_id,
                seed=seed,
                group=group,
                asset_id=table,
                monitor_id=monitor_id,
                occurrence_id=gt.occurrence_id,
                anomaly_type=gt.anomaly_type,
                observed_for=day,
                timestamp=rr["collected_at"],
                value=round(float(rr["value"]), 6) if rr["value"] is not None else None,
                score=_abs_score(rr["score"]),
                status=st_out,
                ground_truth_state=gt_by_day.get(day, "normal"),
            )
        )
    classify_events(ew_events, gt)
    summary = summarize_scenario_from_events(
        model="ew_engine",
        scenario_id=scenario_id,
        template_id=template_id,
        seed=seed,
        group=group,
        method_used=method_used,
        capability_class=capability_class,
        gt=gt,
        events=ew_events,
        incidents=incidents,
        notifications=notifs,
        notification_measured=True,
    )
    return summary, ew_events, notifs


def _eval_batch_eta_v21(
    *,
    flags: dict[str, bool],
    scenario_id: str,
    template_id: str,
    seed: int,
    archetype: str,
    priority: str | None,
    use_ml_in_a0: bool,
) -> tuple[dict, list[RawMeasurementEvent], list[NotificationEvent]]:
    """Evaluate fixed-240m-SLA batch under A0 (legacy ETA) vs A2/A6 (Hybrid ETA + Stall, zero archetype routing)."""
    fixed_sla_min = 240.0
    train_batches = generate_fixed_sla_batch_dataset(
        seed=seed + 900,
        n_batches=20,
        archetype_schedule=[archetype if i % 2 == 0 else "linear_ontime" for i in range(20)],
        fixed_sla_minutes=fixed_sla_min,
        start_date="2026-07-01",
    )
    test_date = "2026-07-25"
    arch_offset = zlib.crc32(archetype.encode("utf-8")) % 997
    test_batch = generate_fixed_sla_batch(
        seed=seed * 31 + arch_offset,
        batch_date=test_date,
        archetype=archetype,
        fixed_sla_minutes=fixed_sla_min,
        step_min=30.0,
    )
    is_breach = bool(test_batch["breached_sla"])
    deadline_iso = test_batch["deadline_iso"]
    t_start_iso = f"{test_date}T01:00:00+07:00"
    gt = GroundTruthWindow(
        scenario_id=scenario_id,
        asset_id="raw_giao_dich",
        monitor_id="LW04.raw.eta",
        occurrence_id=f"{scenario_id}-s{seed}",
        anomaly_type="sla_breach" if is_breach else "normal_batch",
        is_anomaly=is_breach,
        priority=priority if is_breach else None,
        lead_time_domain="sla_batch",
        anomaly_start=t_start_iso if is_breach else None,
        actual_breach_at=deadline_iso if is_breach else None,
        deadline=deadline_iso,
        window_end=test_batch["checkpoints"][-1]["collected_at"] if is_breach else None,
        intervention_min_lead_min=30.0,
    )

    use_hybrid = bool(flags.get("hybrid_eta_stall", False))
    ml_pred = None
    if use_hybrid:
        gate = eta_strategy.fit_oos_gated_ml_eta(train_batches, fixed_sla_min=fixed_sla_min, min_batches=12)
        ml_pred = gate["model"] if gate["active"] else None
    elif use_ml_in_a0:
        samples = []
        for b in train_batches:
            for cp in b["checkpoints"][:-1]:
                samples.append({
                    "batch_id": b["batch_id"],
                    "elapsed_min": cp["elapsed_min"],
                    "progress_pct": cp["loaded"] / max(cp["total"], 1.0),
                    "remaining_rows": max(0.0, cp["total"] - cp["loaded"]),
                    "rate_per_s": cp["rate_per_s"],
                    "is_weekend": cp["is_weekend"],
                    "actual_remaining_min": cp["actual_remaining_min"],
                })
        ml_pred = ml_layer.MLEtaPredictor(min_batches=10).fit(samples)

    events: list[RawMeasurementEvent] = []
    seen_cps: list[dict] = []
    rates_seen: list[float] = []
    consec_warn = 0
    deadline_dt = datetime.fromisoformat(deadline_iso)
    eval_cps = [cp for cp in test_batch["checkpoints"][:-1] if cp["elapsed_min"] < fixed_sla_min] or test_batch["checkpoints"][:1]

    for cp in eval_cps:
        seen_cps.append(cp)
        rates_seen.append(cp["rate_per_s"])
        if use_hybrid:
            # Causal feature-only Hybrid ETA (F-43: NO archetype/scenario/GT passed!)
            hyb = eta_strategy.predict_eta_strategy(
                seen_cps,
                expected_total=float(cp["total"]),
                fixed_sla_min=fixed_sla_min,
                strategy="hybrid_eta",
                historical_batches=train_batches,
                ml_model=ml_pred,
            )
            # Stall or sharp mid/late deceleration fires immediately for P1 protection; regular slowness uses consec=2
            immediate_trigger = hyb["stall_detected"] or hyb["selected_method"] in ("deceleration_current_rate", "historical_tail_guard")
            if hyb["breach_predicted"]:
                consec_warn += 1
                st_flag = hyb["status"] if (immediate_trigger or consec_warn >= 2) else "PASS"
            else:
                consec_warn = 0
                st_flag = "PASS"
            score_val = hyb["breach_risk_score"]
            meta_ev = {"selected_method": hyb["selected_method"], "stall": hyb["stall_detected"]}
        else:
            rate_eff = detect.smoothed_rate(rates_seen, alpha=0.3, cv_trigger=0.3)
            now_dt = datetime.fromisoformat(cp["collected_at"])
            if use_ml_in_a0 and ml_pred and ml_pred.active and rate_eff > 0:
                eta_dt = ml_pred.predict_eta(now_dt, cp["elapsed_min"], cp["total"], cp["loaded"], rate_eff, cp["is_weekend"])
            else:
                eta_dt = detect.eta(now_dt, cp["total"], cp["loaded"], rate_eff)
            late_min = math.inf if eta_dt is None else (eta_dt - deadline_dt).total_seconds() / 60.0
            consec_warn = consec_warn + 1 if late_min > 0.0 else 0
            st_flag = "WARN" if consec_warn >= 2 else "PASS"
            score_val = round(max(0.0, late_min), 2) if not math.isinf(late_min) else 999.0
            meta_ev = {"legacy": True}

        events.append(
            RawMeasurementEvent(
                event_id=f"ew_engine:{scenario_id}:s{seed}:{cp['collected_at']}:LW04.raw.eta",
                model="ew_engine",
                scenario_id=scenario_id,
                template_id=template_id,
                seed=seed,
                group="SLA prediction",
                asset_id="raw_giao_dich",
                monitor_id="LW04.raw.eta",
                occurrence_id=gt.occurrence_id,
                anomaly_type=gt.anomaly_type,
                observed_for=test_date,
                timestamp=cp["collected_at"],
                value=round(cp["loaded"] / max(cp["total"], 1.0), 4),
                score=score_val,
                status=st_flag,
                ground_truth_state="anomaly" if is_breach else "normal",
                meta=meta_ev,
            )
        )
    classify_events(events, gt)
    summary = summarize_scenario_from_events(
        model="ew_engine",
        scenario_id=scenario_id,
        template_id=template_id,
        seed=seed,
        group="SLA prediction",
        method_used="HYBRID_ETA" if use_hybrid else "ETA",
        capability_class="Predictive risk",
        gt=gt,
        events=events,
        notification_measured=False,
    )
    return summary, events, []


def run_48_templates_with_flags(
    seed: int,
    flags: dict[str, bool],
) -> tuple[list[dict], list[RawMeasurementEvent], list[NotificationEvent]]:
    """Run all 48 identical v2 templates for a single seed under the given SP-M02 feature flags."""
    summaries: list[dict] = []
    events: list[RawMeasurementEvent] = []
    notifs: list[NotificationEvent] = []

    def _add(tup: tuple[dict, list[RawMeasurementEvent], list[NotificationEvent]]) -> None:
        s, e, n = tup
        summaries.append(s)
        events.extend(e)
        notifs.extend(n)

    # 1. Freshness (V2-S01, V2-S02)
    s_fresh = generate_ar1_seasonal_series(seed=seed + 101, n_days=40, base_level=1.8, noise_rel=0.12, floor=0.2)
    rec1 = [{"day": x["day"], "timestamp": iso_at(x["day"], "06:30:00"), "value": 7.5 if i == 36 else min(x["value"], 2.8)} for i, x in enumerate(s_fresh)]
    gts1 = ["pre_anomaly" if i < 36 else ("anomaly" if i == 36 else "post_recovery") for i in range(40)]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S01", template_id="V2-S01", seed=seed, group="Freshness",
        table="raw_giao_dich", column="", metric="hours_since_last_load", segment_key="",
        monitor_id="FR01.raw.hours_since_load.rule", method_used="RULE", capability_class="Validation",
        records=rec1, gt_states=gts1, eval_start_idx=34,
        gt=GroundTruthWindow("V2-S01", "raw_giao_dich", "FR01.raw.hours_since_load.rule", f"V2-S01-s{seed}",
                             "freshness_breach", True, "P1", "reactive_anomalies",
                             iso_at(rec1[36]["day"], "05:00:00"), rec1[36]["timestamp"],
                             iso_at(rec1[36]["day"], "05:00:00"), rec1[36]["timestamp"]),
    ))
    rec2 = [{"day": x["day"], "timestamp": iso_at(x["day"], "04:30:00"), "value": min(x["value"], 2.8)} for x in s_fresh]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S02", template_id="V2-S02", seed=seed, group="Freshness",
        table="raw_giao_dich", column="", metric="hours_since_last_load", segment_key="",
        monitor_id="FR01.raw.hours_since_load.rule", method_used="RULE", capability_class="Validation",
        records=rec2, gt_states=["normal"] * 40, eval_start_idx=34,
        gt=GroundTruthWindow("V2-S02", "raw_giao_dich", "FR01.raw.hours_since_load.rule", f"V2-S02-s{seed}",
                             "normal", False, None, "reactive_anomalies", None, None, None, None),
    ))

    # 2. Completeness (V2-S03, V2-S04, V2-S05)
    r_null = generate_rate_series(seed=seed + 102, n_days=45, base_rate=0.012, noise_sd=0.0018)
    rec3 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:15:00"), "value": 0.145 if i == 41 else x["value"], "denominator": float(x["denominator"])} for i, x in enumerate(r_null)]
    gts3 = ["pre_anomaly" if i < 41 else ("anomaly" if i == 41 else "post_recovery") for i in range(45)]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S03", template_id="V2-S03", seed=seed, group="Completeness",
        table="raw_giao_dich", column="so_dinh_danh", metric="null_rate", segment_key="",
        monitor_id="LW06.raw.so_dinh_danh.null", method_used="MAD", capability_class="Anomaly detection",
        records=rec3, gt_states=gts3, eval_start_idx=38,
        gt=GroundTruthWindow("V2-S03", "raw_giao_dich", "LW06.raw.so_dinh_danh.null", f"V2-S03-s{seed}",
                             "null_spike", True, "P1", "reactive_anomalies",
                             rec3[41]["timestamp"], rec3[41]["timestamp"], None, rec3[41]["timestamp"]),
    ))

    r_drift = generate_rate_series(seed=seed + 103, n_days=68, base_rate=0.012, noise_sd=0.0014)
    d_start, breach_i = 38, None
    rec4 = []
    for i, x in enumerate(r_drift):
        v = min(0.25, x["value"] + (0.0018 * (i - d_start + 1) if i >= d_start else 0.0))
        if breach_i is None and i >= d_start and v >= 0.05:
            breach_i = i
        rec4.append({"day": x["day"], "timestamp": iso_at(x["day"], "05:15:00"), "value": v, "denominator": float(x["denominator"])})
    breach_i = breach_i or 60
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S04", template_id="V2-S04", seed=seed, group="Completeness",
        table="raw_giao_dich", column="so_dinh_danh", metric="null_rate", segment_key="",
        monitor_id="LW07.raw.so_dinh_danh.null_cusum", method_used="CUSUM", capability_class="Trend detection",
        records=rec4, gt_states=["pre_anomaly" if i < d_start else "anomaly" for i in range(68)], eval_start_idx=34,
        gt=GroundTruthWindow("V2-S04", "raw_giao_dich", "LW07.raw.so_dinh_danh.null_cusum", f"V2-S04-s{seed}",
                             "null_drift", True, "P2", "gradual_drift",
                             rec4[d_start]["timestamp"], rec4[breach_i]["timestamp"],
                             rec4[breach_i]["timestamp"], rec4[-1]["timestamp"], intervention_min_lead_min=4320.0),
    ))

    r_sm = generate_rate_series(seed=seed + 104, n_days=40, base_rate=0.015, noise_sd=0.002, denom_mean=12000)
    rec5 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:15:00"), "value": 0.055 if i == 37 else x["value"], "denominator": 420.0 if i == 37 else float(x["denominator"])} for i, x in enumerate(r_sm)]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S05", template_id="V2-S05", seed=seed, group="Completeness",
        table="raw_giao_dich", column="so_dinh_danh", metric="null_rate", segment_key="",
        monitor_id="LW06.raw.so_dinh_danh.null", method_used="MAD", capability_class="Anomaly detection",
        records=rec5, gt_states=["normal"] * 40, eval_start_idx=35,
        gt=GroundTruthWindow("V2-S05", "raw_giao_dich", "LW06.raw.so_dinh_danh.null", f"V2-S05-s{seed}",
                             "small_denom", False, None, "reactive_anomalies", None, None, None, None),
    ))

    # 3. Accuracy (V2-S06, V2-S07)
    s_acc = generate_ar1_seasonal_series(seed=seed + 105, n_days=45, base_level=1_250_000.0, noise_rel=0.03)
    rec6 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:20:00"), "value": x["value"] * 1000.0 if i == 40 else x["value"]} for i, x in enumerate(s_acc)]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S06", template_id="V2-S06", seed=seed, group="Accuracy",
        table="raw_giao_dich", column="so_tien", metric="numeric_profile", segment_key="mean",
        monitor_id="DI03.raw.so_tien.mean", method_used="MAD", capability_class="Anomaly detection",
        records=rec6, gt_states=["pre_anomaly" if i < 40 else ("anomaly" if i == 40 else "post_recovery") for i in range(45)], eval_start_idx=37,
        gt=GroundTruthWindow("V2-S06", "raw_giao_dich", "DI03.raw.so_tien.mean", f"V2-S06-s{seed}",
                             "unit_error", True, "P1", "reactive_anomalies",
                             rec6[40]["timestamp"], rec6[40]["timestamp"], None, rec6[40]["timestamp"]),
    ))
    rec7 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:20:00"), "value": x["value"]} for x in s_acc]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S07", template_id="V2-S07", seed=seed, group="Accuracy",
        table="raw_giao_dich", column="so_tien", metric="numeric_profile", segment_key="mean",
        monitor_id="DI03.raw.so_tien.mean", method_used="MAD", capability_class="Anomaly detection",
        records=rec7, gt_states=["normal"] * 45, eval_start_idx=37,
        gt=GroundTruthWindow("V2-S07", "raw_giao_dich", "DI03.raw.so_tien.mean", f"V2-S07-s{seed}",
                             "normal", False, None, "reactive_anomalies", None, None, None, None),
    ))

    # 4. Consistency (V2-S08, V2-S09)
    d40 = make_dates("2026-07-15", 40)
    rec8 = [{"day": d, "timestamp": iso_at(d, "05:30:00"), "value": 1.38 if i == 36 else 1.0} for i, d in enumerate(d40)]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S08", template_id="V2-S08", seed=seed, group="Consistency",
        table="stg_giao_dich", column="", metric="join_ratio", segment_key="join_dvhc",
        monitor_id="LW10.stg.join_dvhc_1_1", method_used="RULE", capability_class="Validation",
        records=rec8, gt_states=["pre_anomaly" if i < 36 else ("anomaly" if i == 36 else "post_recovery") for i in range(40)], eval_start_idx=34,
        gt=GroundTruthWindow("V2-S08", "stg_giao_dich", "LW10.stg.join_dvhc_1_1", f"V2-S08-s{seed}",
                             "join_fanout", True, "P1", "reactive_anomalies",
                             rec8[36]["timestamp"], rec8[36]["timestamp"], None, rec8[36]["timestamp"]),
    ))

    corr_h = generate_correlated_z_history(seed=seed + 106, n_days=35)
    mv_res = ml_layer.MultivariateDetector(min_history=14).evaluate(
        [x["vector"] for x in corr_h[:-1]], {"m_rows": 2.05, "m_sum": -2.05, "m_null": 0.3, "m_runtime": 0.2}
    )
    ts9 = iso_at(corr_h[-1]["day"], "05:45:00")
    gt9 = GroundTruthWindow("V2-S09", "raw_giao_dich", "ML02.raw_giao_dich.multivariate", f"V2-S09-s{seed}",
                            "multivariate_break", True, "P2", "reactive_anomalies", ts9, ts9, None, ts9)
    ev9 = [RawMeasurementEvent(
        event_id=f"ew_engine:V2-S09:s{seed}:{corr_h[-1]['day']}:ML02",
        model="ew_engine", scenario_id="V2-S09", template_id="V2-S09", seed=seed, group="Consistency",
        asset_id="raw_giao_dich", monitor_id="ML02.raw_giao_dich.multivariate", occurrence_id=gt9.occurrence_id,
        anomaly_type="multivariate_break", observed_for=corr_h[-1]["day"], timestamp=ts9,
        value=mv_res.get("mahalanobis_sq"), score=_abs_score(mv_res.get("mahalanobis_sq")),
        status=mv_res.get("status", "PASS"), ground_truth_state="anomaly",
    )]
    classify_events(ev9, gt9)
    _add((summarize_scenario_from_events(
        model="ew_engine", scenario_id="V2-S09", template_id="V2-S09", seed=seed, group="Consistency",
        method_used="MultivariateDetector", capability_class="Anomaly detection", gt=gt9, events=ev9, notification_measured=False,
    ), ev9, []))

    # 5-7. Uniqueness, Validity, Referential integrity (V2-S10..V2-S15)
    rec10 = [{"day": d, "timestamp": iso_at(d, "05:10:00"), "value": 47.0 if i == 37 else 0.0} for i, d in enumerate(d40)]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S10", template_id="V2-S10", seed=seed, group="Uniqueness",
        table="raw_giao_dich", column="khoa", metric="duplicate_count", segment_key="",
        monitor_id="DQ03.raw.duplicate", method_used="RULE", capability_class="Validation",
        records=rec10, gt_states=["pre_anomaly" if i < 37 else ("anomaly" if i == 37 else "post_recovery") for i in range(40)], eval_start_idx=34,
        gt=GroundTruthWindow("V2-S10", "raw_giao_dich", "DQ03.raw.duplicate", f"V2-S10-s{seed}",
                             "duplicate_key", True, "P1", "reactive_anomalies", rec10[37]["timestamp"], rec10[37]["timestamp"], None, rec10[37]["timestamp"]),
    ))
    rec11 = [{"day": d, "timestamp": iso_at(d, "05:10:00"), "value": 0.0} for d in d40]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S11", template_id="V2-S11", seed=seed, group="Uniqueness",
        table="raw_giao_dich", column="khoa", metric="duplicate_count", segment_key="",
        monitor_id="DQ03.raw.duplicate", method_used="RULE", capability_class="Validation",
        records=rec11, gt_states=["normal"] * 40, eval_start_idx=34,
        gt=GroundTruthWindow("V2-S11", "raw_giao_dich", "DQ03.raw.duplicate", f"V2-S11-s{seed}", "normal", False, None, "reactive_anomalies", None, None, None, None),
    ))

    r_cccd = generate_rate_series(seed=seed + 107, n_days=40, base_rate=0.0012, noise_sd=0.0003)
    rec12 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:25:00"), "value": 0.028 if i == 37 else x["value"], "denominator": float(x["denominator"])} for i, x in enumerate(r_cccd)]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S12", template_id="V2-S12", seed=seed, group="Validity",
        table="raw_giao_dich", column="so_dinh_danh", metric="rule_fail_rate", segment_key="VN-CCCD",
        monitor_id="VN.raw.cccd_12_so.rule", method_used="RULE", capability_class="Validation",
        records=rec12, gt_states=["pre_anomaly" if i < 37 else ("anomaly" if i == 37 else "post_recovery") for i in range(40)], eval_start_idx=34,
        gt=GroundTruthWindow("V2-S12", "raw_giao_dich", "VN.raw.cccd_12_so.rule", f"V2-S12-s{seed}", "validity_cccd", True, "P2", "reactive_anomalies", rec12[37]["timestamp"], rec12[37]["timestamp"], None, rec12[37]["timestamp"]),
    ))

    r_uni = generate_rate_series(seed=seed + 108, n_days=40, base_rate=0.0005, noise_sd=0.0002)
    rec13 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:25:00"), "value": 0.022 if i == 38 else x["value"], "denominator": float(x["denominator"])} for i, x in enumerate(r_uni)]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S13", template_id="V2-S13", seed=seed, group="Validity",
        table="raw_giao_dich", column="ho_ten", metric="rule_fail_rate", segment_key="VN-UNICODE",
        monitor_id="VN.raw.unicode.rule", method_used="RULE", capability_class="Validation",
        records=rec13, gt_states=["pre_anomaly" if i < 38 else ("anomaly" if i == 38 else "post_recovery") for i in range(40)], eval_start_idx=34,
        gt=GroundTruthWindow("V2-S13", "raw_giao_dich", "VN.raw.unicode.rule", f"V2-S13-s{seed}", "validity_unicode", True, "P2", "reactive_anomalies", rec13[38]["timestamp"], rec13[38]["timestamp"], None, rec13[38]["timestamp"]),
    ))

    r_fk = generate_rate_series(seed=seed + 109, n_days=40, base_rate=0.0002, noise_sd=0.00008)
    rec14 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:30:00"), "value": 0.015 if i == 36 else x["value"], "denominator": float(x["denominator"])} for i, x in enumerate(r_fk)]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S14", template_id="V2-S14", seed=seed, group="Referential integrity",
        table="stg_giao_dich", column="ma_dvhc", metric="orphan_rate", segment_key="",
        monitor_id="DQ04.stg.orphan_dvhc", method_used="RULE", capability_class="Validation",
        records=rec14, gt_states=["pre_anomaly" if i < 36 else ("anomaly" if i == 36 else "post_recovery") for i in range(40)], eval_start_idx=34,
        gt=GroundTruthWindow("V2-S14", "stg_giao_dich", "DQ04.stg.orphan_dvhc", f"V2-S14-s{seed}", "orphan_fk", True, "P2", "reactive_anomalies", rec14[36]["timestamp"], rec14[36]["timestamp"], None, rec14[36]["timestamp"]),
    ))
    rec15 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:30:00"), "value": min(x["value"], 0.0005), "denominator": float(x["denominator"])} for x in r_fk]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S15", template_id="V2-S15", seed=seed, group="Referential integrity",
        table="stg_giao_dich", column="ma_dvhc", metric="orphan_rate", segment_key="",
        monitor_id="DQ04.stg.orphan_dvhc", method_used="RULE", capability_class="Validation",
        records=rec15, gt_states=["normal"] * 40, eval_start_idx=34,
        gt=GroundTruthWindow("V2-S15", "stg_giao_dich", "DQ04.stg.orphan_dvhc", f"V2-S15-s{seed}", "normal", False, None, "reactive_anomalies", None, None, None, None),
    ))

    # 8. Volume (V2-S16..V2-S20)
    s_vol = generate_ar1_seasonal_series(seed=seed + 110, n_days=60, base_level=45000.0, noise_rel=0.035)
    rec16 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"] * 0.52 if i == 54 else x["value"]} for i, x in enumerate(s_vol)]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S16", template_id="V2-S16", seed=seed, group="Volume",
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        monitor_id="LW01.raw.rows_inserted", method_used="MAD", capability_class="Anomaly detection",
        records=rec16, gt_states=["pre_anomaly" if i < 54 else ("anomaly" if i == 54 else "post_recovery") for i in range(60)], eval_start_idx=50,
        gt=GroundTruthWindow("V2-S16", "raw_giao_dich", "LW01.raw.rows_inserted", f"V2-S16-s{seed}", "volume_drop", True, "P1", "reactive_anomalies", rec16[54]["timestamp"], rec16[54]["timestamp"], None, rec16[54]["timestamp"]),
    ))
    s_seg = generate_ar1_seasonal_series(seed=seed + 111, n_days=55, base_level=3200.0, noise_rel=0.04)
    rec17 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"] * 0.42 if i == 49 else x["value"]} for i, x in enumerate(s_seg)]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S17", template_id="V2-S17", seed=seed, group="Volume",
        table="raw_giao_dich", column="ma_tinh", metric="segment_row_count", segment_key="01",
        monitor_id="LW02.raw.segment_tinh", method_used="MAD", capability_class="Anomaly detection",
        records=rec17, gt_states=["pre_anomaly" if i < 49 else ("anomaly" if i == 49 else "post_recovery") for i in range(55)], eval_start_idx=45,
        gt=GroundTruthWindow("V2-S17", "raw_giao_dich", "LW02.raw.segment_tinh", f"V2-S17-s{seed}", "segment_drop", True, "P1", "reactive_anomalies", rec17[49]["timestamp"], rec17[49]["timestamp"], None, rec17[49]["timestamp"]),
    ))

    # V2-S18: HOLT_WINTERS with 1 missing day (toggled by calendar_aware_seasonality flag!)
    cal_flag = bool(flags.get("calendar_aware_seasonality", False))
    s_hw = generate_ar1_seasonal_series(
        seed=seed + 112, n_days=45, base_level=15000.0, daily_trend=180.0, noise_rel=0.025,
        dow_factors={0: 1.25, 1: 1.15, 2: 1.10, 3: 1.05, 4: 1.15, 5: 0.65, 6: 0.55},
    )
    s_hw_g = [x for i, x in enumerate(s_hw) if i != 34]
    rec18 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"]} for x in s_hw_g]
    gt18 = GroundTruthWindow("V2-S18", "raw_giao_dich", "HW.raw.volume", f"V2-S18-s{seed}", "missing_day_control", False, None, "reactive_anomalies", None, None, None, None)
    ev18 = []
    for idx in range(36, len(rec18)):
        st_hw, _, _, _, _, z = detect.holt_winters_band(
            [r["value"] for r in rec18[:idx]], rec18[idx]["value"], 3.5, 2.5, 7,
            dates=([r["day"] for r in rec18[:idx]] if cal_flag else None),
            target_date=(rec18[idx]["day"] if cal_flag else None),
        )
        ev18.append(RawMeasurementEvent(
            event_id=f"ew_engine:V2-S18:s{seed}:{rec18[idx]['day']}:HW",
            model="ew_engine", scenario_id="V2-S18", template_id="V2-S18", seed=seed, group="Volume",
            asset_id="raw_giao_dich", monitor_id="HW.raw.volume", occurrence_id=gt18.occurrence_id,
            anomaly_type="missing_day_control", observed_for=rec18[idx]["day"], timestamp=rec18[idx]["timestamp"],
            value=rec18[idx]["value"], score=_abs_score(z), status=st_hw, ground_truth_state="normal",
        ))
    classify_events(ev18, gt18)
    _add((summarize_scenario_from_events(
        model="ew_engine", scenario_id="V2-S18", template_id="V2-S18", seed=seed, group="Volume",
        method_used="HOLT_WINTERS", capability_class="Forecasting", gt=gt18, events=ev18, notification_measured=False,
    ), ev18, []))

    # V2-S19: CrossSeriesForecaster
    peers = [[x["value"] for x in generate_ar1_seasonal_series(seed=seed + 200 + p, n_days=25, base_level=2800.0 + p * 350, noise_rel=0.04)] for p in range(5)]
    band = ml_layer.CrossSeriesForecaster(min_own=2, min_peer_residuals=10).forecast_band([1510.0, 1480.0, 1525.0], peers, 740.0, 3.5, 2.5)
    ts19 = iso_at("2026-08-04", "05:05:00")
    gt19 = GroundTruthWindow("V2-S19", "raw_giao_dich", "CSF.raw.segment", f"V2-S19-s{seed}", "cold_start_drop", True, "P1", "reactive_anomalies", ts19, ts19, None, ts19)
    st19, z19 = (band[0], band[5]) if band else ("SKIP", None)
    ev19 = [RawMeasurementEvent(
        event_id=f"ew_engine:V2-S19:s{seed}:2026-08-04:CSF",
        model="ew_engine", scenario_id="V2-S19", template_id="V2-S19", seed=seed, group="Volume",
        asset_id="raw_giao_dich", monitor_id="CSF.raw.segment", occurrence_id=gt19.occurrence_id,
        anomaly_type="cold_start_drop", observed_for="2026-08-04", timestamp=ts19,
        value=740.0, score=_abs_score(z19), status=st19, ground_truth_state="anomaly",
    )]
    classify_events(ev19, gt19)
    _add((summarize_scenario_from_events(
        model="ew_engine", scenario_id="V2-S19", template_id="V2-S19", seed=seed, group="Volume",
        method_used="CrossSeriesForecaster", capability_class="Anomaly detection", gt=gt19, events=ev19, notification_measured=False,
    ), ev19, []))

    # V2-S20: STL seasonal drop (toggled by calendar_aware_seasonality flag -> OOS sigma!)
    s_stl = generate_ar1_seasonal_series(seed=seed + 113, n_days=45, base_level=22000.0, daily_trend=60.0, noise_rel=0.03)
    rec20 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"] * 0.62 if i == 41 else x["value"]} for i, x in enumerate(s_stl)]
    gts20 = ["pre_anomaly" if i < 41 else ("anomaly" if i == 41 else "post_recovery") for i in range(45)]
    gt20 = GroundTruthWindow("V2-S20", "raw_giao_dich", "STL.raw.volume", f"V2-S20-s{seed}", "stl_volume_drop", True, "P2", "reactive_anomalies", rec20[41]["timestamp"], rec20[41]["timestamp"], None, rec20[41]["timestamp"])
    ev20 = []
    for idx in range(36, len(rec20)):
        st_s, _, _, _, _, z = detect.stl_band(
            [r["value"] for r in rec20[:idx]], rec20[idx]["value"], 3.5, 2.5, 7,
            dates=([r["day"] for r in rec20[:idx]] if cal_flag else None),
            target_date=(rec20[idx]["day"] if cal_flag else None),
            oos_sigma=cal_flag,
        )
        ev20.append(RawMeasurementEvent(
            event_id=f"ew_engine:V2-S20:s{seed}:{rec20[idx]['day']}:STL",
            model="ew_engine", scenario_id="V2-S20", template_id="V2-S20", seed=seed, group="Volume",
            asset_id="raw_giao_dich", monitor_id="STL.raw.volume", occurrence_id=gt20.occurrence_id,
            anomaly_type="stl_volume_drop", observed_for=rec20[idx]["day"], timestamp=rec20[idx]["timestamp"],
            value=rec20[idx]["value"], score=_abs_score(z), status=st_s, ground_truth_state=gts20[idx],
        ))
    classify_events(ev20, gt20)
    _add((summarize_scenario_from_events(
        model="ew_engine", scenario_id="V2-S20", template_id="V2-S20", seed=seed, group="Volume",
        method_used="STL", capability_class="Forecasting", gt=gt20, events=ev20, notification_measured=False,
    ), ev20, []))

    # 9. Distribution drift (V2-S21, V2-S22)
    cat_s = generate_categorical_series(seed=seed + 114, n_days=35, start_date="2026-07-20")
    for sid, is_a, mut_idx, mut_fn, atype in (
        ("V2-S21", True, 29, lambda c: {"A": 3600, "B": 6000, "C": 3600, "D": 6800}, "psi_shift"),
        ("V2-S22", False, 31, lambda c: {**c, "NEW_INVALID_CODE": 120}, "rare_cat_control"),
    ):
        cat_d = [dict(x, counts=dict(x["counts"])) for x in cat_s]
        cat_d[mut_idx]["counts"] = mut_fn(cat_d[mut_idx]["counts"])
        eng = _new_engine(flags)
        try:
            for x in cat_d:
                _ingest(eng, "raw_giao_dich", "category_distribution", x["day"], iso_at(x["day"], "05:25:00"),
                        column_name="loai_giao_dich", payload=x["counts"])
            eng.replay(now=iso_at(cat_d[-1]["day"], "12:00:00"), refresh_ml=False)
            rows_p = [dict(r) for r in eng.con.execute(
                "SELECT * FROM result WHERE monitor_id='LW09.raw.loai_giao_dich.psi' AND observed_for>=? ORDER BY collected_at",
                (cat_d[27]["day"],),
            ).fetchall()]
            inc_p, not_p = _extract_incidents_and_notifs(eng, model="ew_engine", scenario_id=sid, seed=seed, eval_from_ts=iso_at(cat_d[27]["day"], "00:00:00"))
        finally:
            _close_engine(eng)
        ts_p = iso_at(cat_d[mut_idx]["day"], "05:25:00")
        gt_p = GroundTruthWindow(sid, "raw_giao_dich", "LW09.raw.loai_giao_dich.psi", f"{sid}-s{seed}", atype,
                                 is_a, "P2" if is_a else None, "reactive_anomalies",
                                 ts_p if is_a else None, ts_p if is_a else None, None, ts_p if is_a else None)
        ev_p = [RawMeasurementEvent(
            event_id=f"ew_engine:{sid}:s{seed}:{r['observed_for']}:PSI",
            model="ew_engine", scenario_id=sid, template_id=sid, seed=seed, group="Distribution drift",
            asset_id="raw_giao_dich", monitor_id="LW09.raw.loai_giao_dich.psi", occurrence_id=gt_p.occurrence_id,
            anomaly_type=atype, observed_for=r["observed_for"], timestamp=r["collected_at"],
            value=r["value"], score=_abs_score(r["score"]), status=r["status"],
            ground_truth_state=("anomaly" if (is_a and r["observed_for"] == cat_d[mut_idx]["day"]) else ("pre_anomaly" if (is_a and r["observed_for"] < cat_d[mut_idx]["day"]) else ("post_recovery" if is_a else "normal"))),
        ) for r in rows_p]
        classify_events(ev_p, gt_p)
        _add((summarize_scenario_from_events(
            model="ew_engine", scenario_id=sid, template_id=sid, seed=seed, group="Distribution drift",
            method_used="PSI", capability_class="Anomaly detection", gt=gt_p, events=ev_p,
            incidents=inc_p, notifications=not_p, notification_measured=True,
        ), ev_p, not_p))

    # 10. Schema drift (V2-S23 breaking, V2-S24 additive nullable -> toggled by schema_contract_classification!)
    base_sch = {"id": "bigint", "so_dinh_danh": "varchar(12)", "so_tien": "decimal(18,2)", "ma_tinh": "varchar(4)"}
    for sid, is_brk, sch2, prio, atype in (
        ("V2-S23", True, {"id": "bigint", "so_dinh_danh": "varchar(12)", "so_tien": "varchar(64)"}, "P1", "schema_breaking"),
        ("V2-S24", False, dict(base_sch, ghi_chu_bo_sung="varchar(255)"), None, "schema_additive"),
    ):
        eng = _new_engine(flags)
        try:
            _ingest(eng, "raw_giao_dich", "schema_snapshot", "2026-08-10", iso_at("2026-08-10", "05:00:00"), payload=base_sch)
            _ingest(eng, "raw_giao_dich", "schema_snapshot", "2026-08-11", iso_at("2026-08-11", "05:00:00"), payload=sch2)
            eng.replay(now=iso_at("2026-08-11", "12:00:00"), refresh_ml=False)
            rr = dict(eng.con.execute("SELECT * FROM result WHERE monitor_id='SC.raw.schema' AND observed_for='2026-08-11'").fetchone())
            incs, nots = _extract_incidents_and_notifs(eng, model="ew_engine", scenario_id=sid, seed=seed, eval_from_ts=iso_at("2026-08-11", "00:00:00"))
        finally:
            _close_engine(eng)
        ts_s = iso_at("2026-08-11", "05:00:00")
        gt_s = GroundTruthWindow(sid, "raw_giao_dich", "SC.raw.schema", f"{sid}-s{seed}", atype, is_brk, prio,
                                 "reactive_anomalies", ts_s if is_brk else None, ts_s if is_brk else None, None, ts_s if is_brk else None)
        ev_s = [RawMeasurementEvent(
            event_id=f"ew_engine:{sid}:s{seed}:2026-08-11:SC",
            model="ew_engine", scenario_id=sid, template_id=sid, seed=seed, group="Schema drift",
            asset_id="raw_giao_dich", monitor_id="SC.raw.schema", occurrence_id=gt_s.occurrence_id,
            anomaly_type=atype, observed_for="2026-08-11", timestamp=rr["collected_at"],
            value=1.0 if rr["status"] == "FAIL" else 0.0, score=1.0 if rr["status"] == "FAIL" else 0.0,
            status=rr["status"], ground_truth_state="anomaly" if is_brk else "normal",
        )]
        classify_events(ev_s, gt_s)
        _add((summarize_scenario_from_events(
            model="ew_engine", scenario_id=sid, template_id=sid, seed=seed, group="Schema drift",
            method_used="STATE_DIFF", capability_class="Validation", gt=gt_s, events=ev_s,
            incidents=incs, notifications=nots, notification_measured=True,
        ), ev_s, nots))

    # 11. Pipeline performance (V2-S25, V2-S26)
    s_rt = generate_ar1_seasonal_series(seed=seed + 115, n_days=68, base_level=55.0, noise_rel=0.05)
    d_st, br_rt = 38, None
    rec25 = []
    for i, x in enumerate(s_rt):
        v = x["value"] + (3.8 * (i - d_st + 1) if i >= d_st else 0.0)
        if br_rt is None and i >= d_st and v >= 120.0:
            br_rt = i
        rec25.append({"day": x["day"], "timestamp": iso_at(x["day"], "04:40:00"), "value": v})
    br_rt = br_rt or 56
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S25", template_id="V2-S25", seed=seed, group="Pipeline performance",
        table="raw_giao_dich", column="", metric="job_runtime", segment_key="",
        monitor_id="LW05.raw.job_runtime_cusum", method_used="CUSUM", capability_class="Trend detection",
        records=rec25, gt_states=["pre_anomaly" if i < d_st else "anomaly" for i in range(68)], eval_start_idx=34,
        gt=GroundTruthWindow("V2-S25", "raw_giao_dich", "LW05.raw.job_runtime_cusum", f"V2-S25-s{seed}",
                             "runtime_creep", True, "P2", "gradual_drift",
                             rec25[d_st]["timestamp"], rec25[br_rt]["timestamp"],
                             rec25[br_rt]["timestamp"], rec25[-1]["timestamp"], intervention_min_lead_min=4320.0),
    ))
    d35 = make_dates("2026-07-15", 35)
    rec26 = [{"day": d, "timestamp": iso_at(d, "04:50:00"), "value": 0.0 if i == 31 else 1.0} for i, d in enumerate(d35)]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S26", template_id="V2-S26", seed=seed, group="Pipeline performance",
        table="raw_giao_dich", column="", metric="job_status", segment_key="",
        monitor_id="LP01.raw.job_status", method_used="RULE", capability_class="Validation",
        records=rec26, gt_states=["pre_anomaly" if i < 31 else ("anomaly" if i == 31 else "post_recovery") for i in range(35)], eval_start_idx=29,
        gt=GroundTruthWindow("V2-S26", "raw_giao_dich", "LP01.raw.job_status", f"V2-S26-s{seed}", "job_failed", True, "P1", "reactive_anomalies", rec26[31]["timestamp"], rec26[31]["timestamp"], iso_at(d35[31], "05:00:00"), rec26[31]["timestamp"]),
    ))

    # 12. SLA prediction (7 fixed-240m-SLA batch archetypes: V2-S27, S28, S29, S38, S39, S40, S48)
    for sid, arch, prio, ml_a0 in (
        ("V2-S27", "linear_late", "P1", False),
        ("V2-S28", "nonlinear_slow_tail", "P1", True),
        ("V2-S29", "linear_ontime", None, False),
        ("V2-S38", "near_deadline", "P1", False),
        ("V2-S39", "nonlinear_slow_start_recover", None, False),
        ("V2-S40", "mid_stall", "P1", False),
        ("V2-S48", "early_completion", None, False),
    ):
        _add(_eval_batch_eta_v21(flags=flags, scenario_id=sid, template_id=sid, seed=seed, archetype=arch, priority=prio, use_ml_in_a0=ml_a0))

    # 13. Storage capacity (V2-S30, V2-S31)
    for sid, mode, start_b, gr, er in (("V2-S30", "linear", 1.18e12, 1.8e10, 0.0), ("V2-S31", "exp", 0.95e12, 0.0, 0.025)):
        st_s = generate_storage_series(seed=seed + (117 if mode == "linear" else 118), n_days=48 if mode == "linear" else 40,
                                       start_bytes=start_b, mode=mode, daily_growth=gr, exp_rate=er)
        br_i = next((i for i, x in enumerate(st_s) if x["value"] >= 2.0e12), len(st_s) - 1)
        recs = [{"day": x["day"], "timestamp": iso_at(x["day"], "06:00:00"), "value": x["value"]} for x in st_s]
        _add(_run_ew_univariate(
            flags=flags, scenario_id=sid, template_id=sid, seed=seed, group="Storage capacity",
            table="raw_giao_dich", column="", metric="storage_bytes", segment_key="",
            monitor_id="LW11.raw.storage", method_used="DAYS_LEFT", capability_class="Predictive risk",
            records=recs, gt_states=["anomaly"] * len(recs), eval_start_idx=5,
            gt=GroundTruthWindow(sid, "raw_giao_dich", "LW11.raw.storage", f"{sid}-s{seed}", f"storage_{mode}", True, "P2", "storage_capacity",
                                 recs[0]["timestamp"], recs[br_i]["timestamp"], recs[br_i]["timestamp"], recs[-1]["timestamp"], intervention_min_lead_min=4320.0),
        ))

    # 14. Lineage propagation (V2-S32, V2-S33)
    eng = _new_engine(flags)
    try:
        d_cas = "2026-08-18"
        _ingest(eng, "raw_giao_dich", "duplicate_count", d_cas, iso_at(d_cas, "05:00:00"), column_name="khoa", value=55.0)
        _ingest(eng, "stg_giao_dich", "join_ratio", d_cas, iso_at(d_cas, "05:10:00"), segment_key="join_dvhc", value=1.45)
        _ingest(eng, "mart_bao_cao_ngay", "recon_diff", d_cas, iso_at(d_cas, "05:20:00"), column_name="so_tien", value=0.04)
        eng.replay(now=iso_at(d_cas, "12:00:00"), refresh_ml=False)
        rr32 = dict(eng.con.execute("SELECT * FROM result WHERE monitor_id='DQ03.raw.duplicate'").fetchone())
        inc32, not32 = _extract_incidents_and_notifs(eng, model="ew_engine", scenario_id="V2-S32", seed=seed, eval_from_ts=iso_at(d_cas, "00:00:00"))
    finally:
        _close_engine(eng)
    ts32 = iso_at(d_cas, "05:00:00")
    gt32 = GroundTruthWindow("V2-S32", "raw_giao_dich", "DQ03.raw.duplicate", f"V2-S32-s{seed}", "lineage_cascade", True, "P1", "reactive_anomalies", ts32, ts32, None, ts32)
    ev32 = [RawMeasurementEvent(
        event_id=f"ew_engine:V2-S32:s{seed}:{d_cas}:DQ03",
        model="ew_engine", scenario_id="V2-S32", template_id="V2-S32", seed=seed, group="Lineage propagation",
        asset_id="raw_giao_dich", monitor_id="DQ03.raw.duplicate", occurrence_id=gt32.occurrence_id,
        anomaly_type="lineage_cascade", observed_for=d_cas, timestamp=rr32["collected_at"],
        value=rr32["value"], score=_abs_score(rr32["score"]), status=rr32["status"], ground_truth_state="anomaly",
    )]
    classify_events(ev32, gt32)
    _add((summarize_scenario_from_events(
        model="ew_engine", scenario_id="V2-S32", template_id="V2-S32", seed=seed, group="Lineage propagation",
        method_used="RULE+LINEAGE", capability_class="Root cause analysis", gt=gt32, events=ev32,
        incidents=inc32, notifications=not32, notification_measured=True,
    ), ev32, not32))

    s_log = generate_ar1_seasonal_series(seed=seed + 119, n_days=40, base_level=4000.0, noise_rel=0.035)
    cum, rec33 = 80000.0, []
    for x in s_log:
        cum += x["value"]
        rec33.append({"day": x["day"], "timestamp": iso_at(x["day"], "05:00:00"), "value": round(cum, 2)})
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S33", template_id="V2-S33", seed=seed, group="Lineage propagation",
        table="log_truy_cap", column="", metric="row_count", segment_key="",
        monitor_id="VO.log.row_count_delta", method_used="MAD", capability_class="Anomaly detection",
        records=rec33, gt_states=["normal"] * 40, eval_start_idx=34,
        gt=GroundTruthWindow("V2-S33", "log_truy_cap", "VO.log.row_count_delta", f"V2-S33-s{seed}", "normal", False, None, "reactive_anomalies", None, None, None, None),
    ))

    # 15. Data reconciliation (V2-S34, V2-S35)
    r_rec = generate_rate_series(seed=seed + 120, n_days=40, base_rate=0.0012, noise_sd=0.0004)
    rec34 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:35:00"), "value": 0.032 if i == 37 else x["value"]} for i, x in enumerate(r_rec)]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S34", template_id="V2-S34", seed=seed, group="Data reconciliation",
        table="mart_bao_cao_ngay", column="so_tien", metric="recon_diff", segment_key="",
        monitor_id="DQ06.mart.recon_so_tien", method_used="RULE", capability_class="Validation",
        records=rec34, gt_states=["pre_anomaly" if i < 37 else ("anomaly" if i == 37 else "post_recovery") for i in range(40)], eval_start_idx=34,
        gt=GroundTruthWindow("V2-S34", "mart_bao_cao_ngay", "DQ06.mart.recon_so_tien", f"V2-S34-s{seed}", "recon_mismatch", True, "P1", "reactive_anomalies", rec34[37]["timestamp"], rec34[37]["timestamp"], None, rec34[37]["timestamp"]),
    ))
    rec35 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:35:00"), "value": min(x["value"], 0.003)} for x in r_rec]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S35", template_id="V2-S35", seed=seed, group="Data reconciliation",
        table="mart_bao_cao_ngay", column="so_tien", metric="recon_diff", segment_key="",
        monitor_id="DQ06.mart.recon_so_tien", method_used="RULE", capability_class="Validation",
        records=rec35, gt_states=["normal"] * 40, eval_start_idx=34,
        gt=GroundTruthWindow("V2-S35", "mart_bao_cao_ngay", "DQ06.mart.recon_so_tien", f"V2-S35-s{seed}", "normal", False, None, "reactive_anomalies", None, None, None, None),
    ))

    # V2-S36 (Holiday P1 drop), V2-S37 (Volume slow drift), V2-S41..V2-S47 (Extended stress)
    s_hol = generate_ar1_seasonal_series(seed=seed + 121, n_days=66, base_level=45000.0, noise_rel=0.03, start_date="2026-07-01")
    h_idx = next(i for i, x in enumerate(s_hol) if x["day"] == "2026-09-01")
    rec36 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"] * 0.35 if i == h_idx else x["value"]} for i, x in enumerate(s_hol[: h_idx + 1])]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S36", template_id="V2-S36", seed=seed, group="Volume",
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        monitor_id="LW01.raw.rows_inserted", method_used="MAD", capability_class="Anomaly detection",
        records=rec36, gt_states=["pre_anomaly" if i < h_idx else "anomaly" for i in range(len(rec36))], eval_start_idx=h_idx,
        gt=GroundTruthWindow("V2-S36", "raw_giao_dich", "LW01.raw.rows_inserted", f"V2-S36-s{seed}", "holiday_p1_drop", True, "P1", "reactive_anomalies", rec36[h_idx]["timestamp"], rec36[h_idx]["timestamp"], None, rec36[h_idx]["timestamp"]),
    ))

    s_frog = generate_ar1_seasonal_series(seed=seed + 122, n_days=85, base_level=45000.0, noise_rel=0.035)
    f_st, br_f, rec37 = 42, None, []
    for i, x in enumerate(s_frog):
        fac = (1.0 - 0.008) ** (i - f_st + 1) if i >= f_st else 1.0
        if br_f is None and fac <= 0.75:
            br_f = i
        rec37.append({"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"] * fac})
    br_f = br_f or 78
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S37", template_id="V2-S37", seed=seed, group="Volume",
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        monitor_id="LW01.raw.rows_inserted", method_used="MAD", capability_class="Anomaly detection",
        records=rec37, gt_states=["pre_anomaly" if i < f_st else "anomaly" for i in range(85)], eval_start_idx=38,
        gt=GroundTruthWindow("V2-S37", "raw_giao_dich", "LW01.raw.rows_inserted", f"V2-S37-s{seed}", "volume_slow_drift", True, "P2", "gradual_drift",
                             rec37[f_st]["timestamp"], rec37[br_f]["timestamp"], rec37[br_f]["timestamp"], rec37[-1]["timestamp"], intervention_min_lead_min=4320.0),
    ))

    s_c120 = generate_ar1_seasonal_series(seed=seed + 201, n_days=120, base_level=42000.0, noise_rel=0.035, start_date="2026-04-01")
    rec41 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"]} for x in s_c120]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S41", template_id="V2-S41", seed=seed, group="Volume",
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        monitor_id="LW01.raw.rows_inserted", method_used="MAD", capability_class="Anomaly detection",
        records=rec41, gt_states=["normal"] * 120, eval_start_idx=35,
        gt=GroundTruthWindow("V2-S41", "raw_giao_dich", "LW01.raw.rows_inserted", f"V2-S41-s{seed}", "long_clean_control", False, None, "reactive_anomalies", None, None, None, None),
    ))

    s_eom = generate_ar1_seasonal_series(
        seed=seed + 202, n_days=105, base_level=40000.0, noise_rel=0.03,
        monthly_amp=0.06, eom_multiplier=1.35, eoq_multiplier=1.20, start_date="2026-04-01",
    )
    rec42 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"]} for x in s_eom]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S42", template_id="V2-S42", seed=seed, group="Volume",
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        monitor_id="LW01.raw.rows_inserted", method_used="MAD", capability_class="Anomaly detection",
        records=rec42, gt_states=["normal"] * 105, eval_start_idx=40,
        gt=GroundTruthWindow("V2-S42", "raw_giao_dich", "LW01.raw.rows_inserted", f"V2-S42-s{seed}", "eom_eoq_seasonality", False, None, "reactive_anomalies", None, None, None, None),
    ))

    s_mnt = generate_ar1_seasonal_series(seed=seed + 203, n_days=48, base_level=44000.0, noise_rel=0.03)
    rec43 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"] * 0.25 if i == 42 else x["value"], "excluded": 1 if i == 42 else 0} for i, x in enumerate(s_mnt)]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S43", template_id="V2-S43", seed=seed, group="Volume",
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        monitor_id="LW01.raw.rows_inserted", method_used="MAD", capability_class="Anomaly detection",
        records=rec43, gt_states=["normal"] * 48, eval_start_idx=38,
        gt=GroundTruthWindow("V2-S43", "raw_giao_dich", "LW01.raw.rows_inserted", f"V2-S43-s{seed}", "planned_maintenance", False, None, "reactive_anomalies", None, None, None, None),
    ))

    s_part = generate_ar1_seasonal_series(seed=seed + 204, n_days=58, base_level=45000.0, noise_rel=0.035)
    rec44 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"] * 0.80 if i == 52 else x["value"]} for i, x in enumerate(s_part)]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S44", template_id="V2-S44", seed=seed, group="Volume",
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        monitor_id="LW01.raw.rows_inserted", method_used="MAD", capability_class="Anomaly detection",
        records=rec44, gt_states=["pre_anomaly" if i < 52 else ("anomaly" if i == 52 else "post_recovery") for i in range(58)], eval_start_idx=48,
        gt=GroundTruthWindow("V2-S44", "raw_giao_dich", "LW01.raw.rows_inserted", f"V2-S44-s{seed}", "partial_failure_20pct", True, "P2", "reactive_anomalies", rec44[52]["timestamp"], rec44[52]["timestamp"], None, rec44[52]["timestamp"]),
    ))

    r_drec = generate_rate_series(seed=seed + 205, n_days=66, base_rate=0.012, noise_sd=0.0014)
    rec45, gts45 = [], []
    for i, x in enumerate(r_drec):
        if 38 <= i <= 52:
            v, stg = min(0.20, x["value"] + 0.0022 * (i - 37)), "anomaly"
        elif i < 38:
            v, stg = x["value"], "pre_anomaly"
        else:
            v, stg = x["value"], "post_recovery"
        rec45.append({"day": x["day"], "timestamp": iso_at(x["day"], "05:15:00"), "value": v, "denominator": float(x["denominator"])})
        gts45.append(stg)
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S45", template_id="V2-S45", seed=seed, group="Completeness",
        table="raw_giao_dich", column="so_dinh_danh", metric="null_rate", segment_key="",
        monitor_id="LW07.raw.so_dinh_danh.null_cusum", method_used="CUSUM", capability_class="Trend detection",
        records=rec45, gt_states=gts45, eval_start_idx=34,
        gt=GroundTruthWindow("V2-S45", "raw_giao_dich", "LW07.raw.so_dinh_danh.null_cusum", f"V2-S45-s{seed}",
                             "drift_and_recovery", True, "P2", "gradual_drift",
                             rec45[38]["timestamp"], rec45[52]["timestamp"], rec45[52]["timestamp"], rec45[52]["timestamp"], intervention_min_lead_min=4320.0),
    ))

    s_sim_v = generate_ar1_seasonal_series(seed=seed + 206, n_days=45, base_level=45000.0, noise_rel=0.03)
    s_sim_n = generate_rate_series(seed=seed + 207, n_days=45, base_rate=0.012, noise_sd=0.0015)
    eng = _new_engine(flags)
    try:
        for i in range(45):
            day = s_sim_v[i]["day"]
            ts = iso_at(day, "05:15:00")
            _ingest(eng, "raw_giao_dich", "rows_inserted", day, ts, value=s_sim_v[i]["value"] * (0.48 if i == 41 else 1.0))
            _ingest(eng, "raw_giao_dich", "null_rate", day, ts, column_name="so_dinh_danh",
                    value=0.14 if i == 41 else s_sim_n[i]["value"], denominator=float(s_sim_n[i]["denominator"]))
        eng.replay(now=iso_at(s_sim_v[-1]["day"], "12:00:00"), refresh_ml=False)
        rows46 = [dict(r) for r in eng.con.execute(
            "SELECT * FROM result WHERE monitor_id IN ('LW01.raw.rows_inserted','LW06.raw.so_dinh_danh.null') AND observed_for>=? ORDER BY collected_at",
            (s_sim_v[38]["day"],),
        ).fetchall()]
        inc46, not46 = _extract_incidents_and_notifs(eng, model="ew_engine", scenario_id="V2-S46", seed=seed, eval_from_ts=iso_at(s_sim_v[38]["day"], "00:00:00"))
    finally:
        _close_engine(eng)
    ts46 = iso_at(s_sim_v[41]["day"], "05:15:00")
    gt46 = GroundTruthWindow("V2-S46", "raw_giao_dich", "*", f"V2-S46-s{seed}", "multi_simultaneous", True, "P1", "reactive_anomalies", ts46, ts46, None, ts46)
    ev46 = [RawMeasurementEvent(
        event_id=f"ew_engine:V2-S46:s{seed}:{r['observed_for']}:{r['monitor_id']}",
        model="ew_engine", scenario_id="V2-S46", template_id="V2-S46", seed=seed, group="Completeness",
        asset_id="raw_giao_dich", monitor_id=r["monitor_id"], occurrence_id=gt46.occurrence_id,
        anomaly_type="multi_simultaneous", observed_for=r["observed_for"], timestamp=r["collected_at"],
        value=r["value"], score=_abs_score(r["score"]), status=r["status"],
        ground_truth_state="anomaly" if r["observed_for"] == s_sim_v[41]["day"] else ("pre_anomaly" if r["observed_for"] < s_sim_v[41]["day"] else "post_recovery"),
    ) for r in rows46]
    classify_events(ev46, gt46)
    _add((summarize_scenario_from_events(
        model="ew_engine", scenario_id="V2-S46", template_id="V2-S46", seed=seed, group="Completeness",
        method_used="MAD+CORRELATION", capability_class="Anomaly detection", gt=gt46, events=ev46,
        incidents=inc46, notifications=not46, notification_measured=True,
    ), ev46, not46))

    s_reg = generate_ar1_seasonal_series(seed=seed + 208, n_days=65, base_level=35000.0, noise_rel=0.035)
    rec47 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"] * (1.25 if i >= 45 else 1.0)} for i, x in enumerate(s_reg)]
    _add(_run_ew_univariate(
        flags=flags, scenario_id="V2-S47", template_id="V2-S47", seed=seed, group="Volume",
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        monitor_id="LW01.raw.rows_inserted", method_used="MAD", capability_class="Anomaly detection",
        records=rec47, gt_states=["normal"] * 65, eval_start_idx=45,
        gt=GroundTruthWindow("V2-S47", "raw_giao_dich", "LW01.raw.rows_inserted", f"V2-S47-s{seed}", "train_test_regime_shift", False, None, "reactive_anomalies", None, None, None, None),
    ))

    return summaries, events, notifs


def compute_f42_false_alarm_units(
    summaries: list[dict],
    events: list[RawMeasurementEvent],
    notifs: list[NotificationEvent],
    n_operators: int = 2,
) -> dict[str, Any]:
    """F-42: Explicitly separate all 4 false-alarm rate denominators."""
    total_meas = len(events)
    fp_events = sum(1 for e in events if e.classification in FP_CLASSIFICATIONS)
    clean_monitor_days = len({
        (e.seed, e.scenario_id, e.monitor_id, e.observed_for)
        for e in events
        if e.ground_truth_state in ("normal", "pre_anomaly", "post_recovery") and e.classification not in ("SKIPPED", "UNKNOWN")
    })
    clean_asset_days = len({
        (e.seed, e.scenario_id, e.asset_id, e.observed_for)
        for e in events
        if e.ground_truth_state in ("normal", "pre_anomaly", "post_recovery") and e.classification not in ("SKIPPED", "UNKNOWN")
    })
    clean_scens = {(s["seed"], s["scenario_id"]) for s in summaries if s["ground_truth"] == "normal"}
    false_notifs = sum(1 for n in notifs if (n.seed, n.scenario_id) in clean_scens)
    operator_days = max(1, clean_asset_days * n_operators)
    return {
        "false_alerts_per_measurement": round(fp_events / max(total_meas, 1), 5),
        "false_alerts_per_monitor_day": round(fp_events / max(clean_monitor_days, 1), 5),
        "false_notifications_per_asset_day": round(false_notifs / max(clean_asset_days, 1), 5),
        "false_notifications_per_operator_day": round(false_notifs / operator_days, 5),
        "denominators": {
            "total_measurements": total_meas,
            "fp_events": fp_events,
            "clean_monitor_days": clean_monitor_days,
            "clean_asset_days": clean_asset_days,
            "false_notifications": false_notifs,
            "operator_days_assumed_2_ops": operator_days,
        },
    }


def evaluate_config_ablation(
    config_id: str,
    flags: dict[str, bool],
    seeds: tuple[int, ...] = SEEDS_30,
) -> tuple[dict[str, Any], list[RawMeasurementEvent]]:
    """Run one ablation configuration across all 48 templates x seeds with CPU & memory profiling."""
    # Profile peak memory cleanly on representative seed[0] without distorting CPU time across all 30 seeds
    tracemalloc.start()
    run_48_templates_with_flags(seed=seeds[0], flags=flags)
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    t0 = time.perf_counter()
    all_s: list[dict] = []
    all_e: list[RawMeasurementEvent] = []
    all_n: list[NotificationEvent] = []
    for seed in seeds:
        s_l, e_l, n_l = run_48_templates_with_flags(seed=seed, flags=flags)
        all_s.extend(s_l)
        all_e.extend(e_l)
        all_n.extend(n_l)

    cpu_sec = round(time.perf_counter() - t0, 3)

    def _pack_split(split_seeds: tuple[int, ...]) -> dict[str, Any]:
        sset = set(split_seeds)
        sp_s = [s for s in all_s if s["seed"] in sset]
        sp_e = [e for e in all_e if e.seed in sset]
        sp_n = [n for n in all_n if n.seed in sset]
        clean_days = sum(1 for e in sp_e if e.ground_truth_state in ("normal", "pre_anomaly", "post_recovery") and e.classification not in ("SKIPPED", "UNKNOWN"))
        m5 = compute_five_level_metrics(model="ew_engine", scenario_rows=sp_s, raw_events=sp_e, clean_days_observed=clean_days)
        f42 = compute_f42_false_alarm_units(sp_s, sp_e, sp_n)
        by_tid = defaultdict(list)
        for s in sp_s:
            by_tid[s["template_id"]].append(s)
        key_tpls = {}
        for tid in ("V2-S18", "V2-S20", "V2-S24", "V2-S28", "V2-S36", "V2-S39", "V2-S42", "V2-S45", "V2-S47"):
            rows = by_tid.get(tid, [])
            key_tpls[tid] = {
                "runs": len(rows),
                "tp": sum(1 for r in rows if r["scenario_outcome"] == "TP"),
                "fp": sum(1 for r in rows if r["scenario_outcome"] == "FP"),
                "fn": sum(1 for r in rows if r["scenario_outcome"] == "FN"),
                "tn": sum(1 for r in rows if r["scenario_outcome"] == "TN"),
                "fp_events": sum(r["fp_event_count"] for r in rows),
                "pre_anomaly_fp_events": sum(r["pre_anomaly_fp_count"] for r in rows),
            }
        return {
            "five_level": m5,
            "f42_false_alarm_units": f42,
            "key_templates": key_tpls,
        }

    val_seeds = tuple(s for s in seeds if s in VALIDATION_SEEDS)
    hold_seeds = tuple(s for s in seeds if s in HOLDOUT_SEEDS)
    return {
        "config_id": config_id,
        "flags": dict(flags),
        "cpu_time_sec": cpu_sec,
        "peak_memory_kb": round(peak_bytes / 1024.0, 1),
        "all_seeds": _pack_split(seeds),
        "validation_split": _pack_split(val_seeds) if val_seeds else None,
        "holdout_split": _pack_split(hold_seeds) if hold_seeds else None,
    }, all_e


def run_f39_per_archetype_eta_and_f46_calibration(seeds: tuple[int, ...] = SEEDS_30) -> dict[str, Any]:
    """F-39 & F-46: Per-archetype ETA breakdown across 6 strategies & 5 horizons + Platt calibration on Validation->Holdout."""
    fixed_sla_min = 240.0
    val_set = set(VALIDATION_SEEDS)
    hold_set = set(HOLDOUT_SEEDS)

    # Collect per-horizon, per-strategy, per-archetype records strictly from test batches
    # Exact F-39 v2 reproduction at 120m (393 batches all vs 333 excl mid_stall)
    by_horizon: dict[str, Any] = {}
    val_risk_scores: dict[str, list[float]] = defaultdict(list)
    val_labels: dict[str, list[int]] = defaultdict(list)
    hold_risk_scores: dict[str, list[float]] = defaultdict(list)
    hold_labels: dict[str, list[int]] = defaultdict(list)

    for h in ETA_HORIZONS_MIN:
        obs_target = fixed_sla_min - float(h)
        records_by_strat: dict[str, list[dict]] = {st_name: [] for st_name in ETA_STRATEGIES}

        for seed in seeds:
            batches = generate_fixed_sla_batch_dataset(
                seed=seed + 3000, n_batches=34, fixed_sla_minutes=fixed_sla_min, start_date="2026-07-01"
            )
            train_b, test_b = batches[:20], batches[20:]
            # Unconditional ML model (v2 legacy) vs OOS dual-gated ML model (SP-M02)
            raw_samples = []
            for b in train_b:
                for cp in b["checkpoints"][:-1]:
                    raw_samples.append({
                        "batch_id": b["batch_id"],
                        "elapsed_min": cp["elapsed_min"],
                        "progress_pct": cp["loaded"] / max(cp["total"], 1.0),
                        "remaining_rows": max(0.0, cp["total"] - cp["loaded"]),
                        "rate_per_s": cp["rate_per_s"],
                        "is_weekend": cp["is_weekend"],
                        "actual_remaining_min": cp["actual_remaining_min"],
                    })
            ml_uncond = ml_layer.MLEtaPredictor(min_batches=10).fit(raw_samples)
            ml_gated = eta_strategy.fit_oos_gated_ml_eta(train_b, fixed_sla_min=fixed_sla_min, min_batches=12)

            for b in test_b:
                if b["actual_finish_min"] <= obs_target:
                    continue
                cps_so_far = [cp for cp in b["checkpoints"][:-1] if cp["elapsed_min"] <= obs_target]
                if not cps_so_far:
                    continue
                cp_cur = cps_so_far[-1]
                actual_rem = float(cp_cur["actual_remaining_min"])
                actual_breach = 1 if b["breached_sla"] else 0

                for strat in ETA_STRATEGIES:
                    ml_use = ml_uncond if strat == "ml_eta" else (ml_gated["model"] if ml_gated["active"] else None)
                    pred = eta_strategy.predict_eta_strategy(
                        cps_so_far,
                        expected_total=float(cp_cur["total"]),
                        fixed_sla_min=fixed_sla_min,
                        strategy=strat,
                        historical_batches=train_b,
                        ml_model=ml_use,
                    )
                    records_by_strat[strat].append({
                        "seed": seed,
                        "archetype": b["archetype"],
                        "actual_rem": actual_rem,
                        "pred_rem": pred["eta_remaining_min"],
                        "available": pred["available"],
                        "breach_pred": 1 if pred["breach_predicted"] else 0,
                        "actual_breach": actual_breach,
                        "risk_score": pred["breach_risk_score"],
                        "actionable": (pred["breach_predicted"] and actual_breach == 1 and h >= 30),
                    })
                    if h == 120 and strat in ("linear_eta", "hybrid_eta", "ml_eta"):
                        if seed in val_set:
                            val_risk_scores[strat].append(pred["breach_risk_score"])
                            val_labels[strat].append(actual_breach)
                        elif seed in hold_set:
                            hold_risk_scores[strat].append(pred["breach_risk_score"])
                            hold_labels[strat].append(actual_breach)

        def _summarize_group(rows: list[dict]) -> dict[str, Any]:
            n = len(rows)
            avail_rows = [r for r in rows if r["available"] and r["pred_rem"] is not None]
            reg = forecast_errors([r["actual_rem"] for r in avail_rows], [r["pred_rem"] for r in avail_rows])
            tp = sum(1 for r in rows if r["actual_breach"] == 1 and r["breach_pred"] == 1)
            fp = sum(1 for r in rows if r["actual_breach"] == 0 and r["breach_pred"] == 1)
            tn = sum(1 for r in rows if r["actual_breach"] == 0 and r["breach_pred"] == 0)
            fn = sum(1 for r in rows if r["actual_breach"] == 1 and r["breach_pred"] == 0)
            prec = tp / (tp + fp) if (tp + fp) else 0.0
            rec = tp / (tp + fn) if (tp + fn) else 0.0
            f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
            p1_miss = fn / (tp + fn) if (tp + fn) else 0.0
            act_ew = sum(1 for r in rows if r["actionable"]) / (tp + fn) if (tp + fn) else None
            return {
                "n_batches": n,
                "availability_rate": round(len(avail_rows) / n, 4) if n else 0.0,
                "regression": reg,
                "breach_classification": {
                    "tp": tp, "fp": fp, "tn": tn, "fn": fn,
                    "precision": round(prec, 4),
                    "recall": round(rec, 4),
                    "f1_score": round(f1, 4),
                    "p1_missed_rate": round(p1_miss, 4),
                },
                "actionable_early_warning_rate": round(act_ew, 4) if act_ew is not None else None,
            }

        horizon_out: dict[str, Any] = {}
        for strat in ETA_STRATEGIES:
            rows = records_by_strat[strat]
            by_arch: dict[str, list[dict]] = defaultdict(list)
            for r in rows:
                by_arch[r["archetype"]].append(r)
            no_stall = [r for r in rows if r["archetype"] != "mid_stall"]
            horizon_out[strat] = {
                "mixed_all": _summarize_group(rows),
                "mixed_excluding_mid_stall": _summarize_group(no_stall),
                "by_archetype": {arch: _summarize_group(arows) for arch, arows in sorted(by_arch.items())},
            }
        by_horizon[f"{h}m_before_sla"] = horizon_out

    # F-46 Empirical calibration: fit Platt on Validation split ONLY, evaluate on Holdout split!
    cal_report = {}
    for strat in ("linear_eta", "hybrid_eta", "ml_eta"):
        if val_risk_scores[strat] and hold_risk_scores[strat]:
            cal = eta_strategy.EmpiricalRiskCalibrator().fit(val_risk_scores[strat], val_labels[strat])
            hold_cal_probs = [cal.predict_probability(s) for s in hold_risk_scores[strat]]
            cal_report[strat] = {
                "validation_n": len(val_risk_scores[strat]),
                "holdout_n": len(hold_risk_scores[strat]),
                "uncalibrated_risk_score_on_holdout": eta_strategy.calibration_metrics(hold_risk_scores[strat], hold_labels[strat]),
                "platt_calibrated_on_holdout": eta_strategy.calibration_metrics(hold_cal_probs, hold_labels[strat]),
            }

    return {
        "fixed_sla_minutes": fixed_sla_min,
        "by_horizon": by_horizon,
        "f46_calibration_validation_to_holdout": cal_report,
    }


def run_f44_real_end_to_end_flow_benchmark() -> dict[str, Any]:
    """F-44: Real full-pipeline flow benchmark: Collector fixture -> Engine -> Policy -> Incident -> Notification."""
    out = {}
    for label, flags in (("A0_baseline", ABLATION_CONFIGS["A0"]), ("A6_all_flags", ABLATION_CONFIGS["A6"])):
        eng = _new_engine(flags)
        try:
            # 1. Collector fixture ingests 35 normal days + holiday severe outage + benign additive schema + stalled ETA batch + 3-hop cascade
            dates = make_dates("2026-07-28", 36)
            for i, d in enumerate(dates):
                val = 15000.0 if d == "2026-09-01" else 45000.0 + (i % 7) * 250.0
                _ingest(eng, "raw_giao_dich", "rows_inserted", d, iso_at(d, "05:00:00"), value=val)
            # Benign additive schema on 2026-08-25
            _ingest(eng, "raw_giao_dich", "schema_snapshot", "2026-08-24", iso_at("2026-08-24", "05:00:00"), payload={"id": "bigint", "so_tien": "decimal"})
            _ingest(eng, "raw_giao_dich", "schema_snapshot", "2026-08-25", iso_at("2026-08-25", "05:00:00"), payload={"id": "bigint", "so_tien": "decimal", "ghi_chu": "varchar(100)"})
            # Stalled ETA batch on 2026-08-28
            _ingest(eng, "raw_giao_dich", "load_progress", "2026-08-27", iso_at("2026-08-28", "01:30:00"), value=100_000.0, payload={"rate": 95.0, "expected_total": 1_000_000.0})
            _ingest(eng, "raw_giao_dich", "load_progress", "2026-08-27", iso_at("2026-08-28", "02:30:00"), value=102_000.0, payload={"rate": 0.5, "expected_total": 1_000_000.0})
            # 3-hop lineage cascade on 2026-08-30
            _ingest(eng, "raw_giao_dich", "duplicate_count", "2026-08-30", iso_at("2026-08-30", "05:00:00"), column_name="khoa", value=25.0)
            _ingest(eng, "stg_giao_dich", "join_ratio", "2026-08-30", iso_at("2026-08-30", "05:10:00"), segment_key="join_dvhc", value=1.35)
            _ingest(eng, "mart_bao_cao_ngay", "recon_diff", "2026-08-30", iso_at("2026-08-30", "05:20:00"), column_name="so_tien", value=0.03)

            eng.replay(now=iso_at("2026-09-01", "12:00:00"), refresh_ml=False)

            hol_res = eng.con.execute("SELECT status, incident_id FROM result WHERE monitor_id='LW01.raw.rows_inserted' AND observed_for='2026-09-01'").fetchone()
            sch_res = eng.con.execute("SELECT status, incident_id FROM result WHERE monitor_id='SC.raw.schema' AND observed_for='2026-08-25'").fetchone()
            eta_res = eng.con.execute("SELECT status, incident_id FROM result WHERE monitor_id='LW04.raw.eta' ORDER BY rowid DESC LIMIT 1").fetchone()
            incs = [dict(r) for r in eng.con.execute("SELECT id, table_name, priority, parent_id, monitor_ids FROM incident ORDER BY id").fetchall()]
            notifs = [dict(r) for r in eng.con.execute("SELECT incident_id, priority, channel, owner FROM notification ORDER BY rowid").fetchall()]
            out[label] = {
                "holiday_p1_status": hol_res["status"],
                "holiday_opened_incident": hol_res["incident_id"] is not None,
                "additive_schema_status": sch_res["status"],
                "additive_schema_fp_incident": sch_res["incident_id"] is not None,
                "stalled_eta_status": eta_res["status"],
                "total_incidents": len(incs),
                "root_incidents": sum(1 for i in incs if i["parent_id"] is None),
                "child_incidents": sum(1 for i in incs if i["parent_id"] is not None),
                "total_notifications": len(notifs),
                "p1_notifications": sum(1 for n in notifs if n["priority"] == "P1"),
            }
        finally:
            _close_engine(eng)
    return out


def run_benchmark_v2_1(
    seeds: tuple[int, ...] = SEEDS_30,
    write_outputs: bool = True,
    verbose: bool = False,
) -> dict[str, Any]:
    ablation_results: dict[str, Any] = {}
    a6_raw_events: list[RawMeasurementEvent] = []

    for cid, flags in ABLATION_CONFIGS.items():
        res_c, evs_c = evaluate_config_ablation(cid, flags, seeds=seeds)
        ablation_results[cid] = res_c
        if cid == "A6":
            a6_raw_events = evs_c
        if verbose:
            print(f"[v2.1] finished {cid} in {res_c['cpu_time_sec']}s (peak {res_c['peak_memory_kb']} KB)", flush=True)

    # Compute explicit regression deltas vs A0
    a0_l1 = ablation_results["A0"]["all_seeds"]["five_level"]["level_1_scenario"]
    a0_l3 = ablation_results["A0"]["all_seeds"]["five_level"]["level_3_alert_event"]
    for cid, blk in ablation_results.items():
        l1 = blk["all_seeds"]["five_level"]["level_1_scenario"]
        l3 = blk["all_seeds"]["five_level"]["level_3_alert_event"]
        blk["delta_vs_A0"] = {
            "scenario_precision": round(l1["precision"] - a0_l1["precision"], 4),
            "scenario_recall": round(l1["recall"] - a0_l1["recall"], 4),
            "scenario_f1": round(l1["f1_score"] - a0_l1["f1_score"], 4),
            "scenario_fpr": round(l1["false_positive_rate"] - a0_l1["false_positive_rate"], 4),
            "p1_missed_rate": round(l1["p1_missed_rate"] - a0_l1["p1_missed_rate"], 4),
            "event_precision": round(l3["precision"] - a0_l3["precision"], 4),
            "event_f1": round(l3["f1_score"] - a0_l3["f1_score"], 4),
            "p1_safety_regression": l1["p1_missed_rate"] > a0_l1["p1_missed_rate"],
        }

    eta_f39_f46 = run_f39_per_archetype_eta_and_f46_calibration(seeds=seeds)
    e2e_f44 = run_f44_real_end_to_end_flow_benchmark()

    # Check R&D proposed targets honestly on A6 (both all_seeds and holdout_split!)
    a6_all = ablation_results["A6"]["all_seeds"]
    a6_l1 = a6_all["five_level"]["level_1_scenario"]
    a6_l3 = a6_all["five_level"]["level_3_alert_event"]
    s36_all = a6_all["key_templates"]["V2-S36"]
    s28_all = a6_all["key_templates"]["V2-S28"]
    s28_rec = round(s28_all["tp"] / max(s28_all["runs"], 1), 4)
    rd_targets = {
        "scenario_precision_ge_90": {"target": 0.90, "actual": a6_l1["precision"], "met": a6_l1["precision"] >= 0.90},
        "scenario_recall_ge_97": {"target": 0.97, "actual": a6_l1["recall"], "met": a6_l1["recall"] >= 0.97},
        "scenario_f1_ge_93": {"target": 0.93, "actual": a6_l1["f1_score"], "met": a6_l1["f1_score"] >= 0.93},
        "scenario_fpr_le_15": {"target": 0.15, "actual": a6_l1["false_positive_rate"], "met": a6_l1["false_positive_rate"] <= 0.15},
        "event_precision_ge_85": {"target": 0.85, "actual": a6_l3["precision"], "met": a6_l3["precision"] >= 0.85},
        "p1_missed_rate_le_02": {"target": 0.02, "actual": a6_l1["p1_missed_rate"], "met": a6_l1["p1_missed_rate"] <= 0.02},
        "s36_zero_missed": {"target": 0, "actual": s36_all["fn"], "met": s36_all["fn"] == 0},
        "s28_recall_ge_85": {"target": 0.85, "actual": s28_rec, "met": s28_rec >= 0.85},
    }

    payload = {
        "benchmark_version": "SP-M02-v2.1",
        "seeds_all": list(seeds),
        "validation_seeds": list(VALIDATION_SEEDS),
        "holdout_seeds": list(HOLDOUT_SEEDS),
        "independent_templates_count": len(TEMPLATE_CATALOG),
        "ablation_study": ablation_results,
        "f39_per_archetype_eta_and_f46_calibration": eta_f39_f46,
        "f44_real_end_to_end_flow": e2e_f44,
        "rd_proposed_targets_check_A6": rd_targets,
    }

    if write_outputs:
        out_dir = Path(__file__).resolve().parent
        (out_dir / "results.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        with open(out_dir / "raw_events_a6.jsonl.gz", "wb") as raw_bin:
            with gzip.GzipFile(filename="raw_events_a6.jsonl", mode="wb", fileobj=raw_bin, mtime=0) as gz:
                for ev in a6_raw_events:
                    gz.write((json.dumps(ev.to_dict(), ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))

        csv_fields = [
            "config_id", "split", "tp", "fp", "tn", "fn",
            "scenario_precision", "scenario_recall", "scenario_f1", "scenario_fpr", "p1_missed_rate",
            "event_precision", "event_recall", "event_f1", "pre_anomaly_fp",
            "false_alerts_per_measurement", "false_alerts_per_monitor_day",
            "false_notifications_per_asset_day", "false_notifications_per_operator_day",
            "skipped_count", "unknown_count", "cpu_time_sec", "peak_memory_kb",
        ]
        with open(out_dir / "ablation_summary.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=csv_fields)
            w.writeheader()
            for cid, blk in ablation_results.items():
                for sp_name in ("all_seeds", "validation_split", "holdout_split"):
                    sp = blk.get(sp_name)
                    if not sp:
                        continue
                    l1 = sp["five_level"]["level_1_scenario"]
                    l2 = sp["five_level"]["level_2_measurement"]
                    l3 = sp["five_level"]["level_3_alert_event"]
                    f42 = sp["f42_false_alarm_units"]
                    w.writerow({
                        "config_id": cid,
                        "split": sp_name,
                        "tp": l1["counts"]["tp"],
                        "fp": l1["counts"]["fp"],
                        "tn": l1["counts"]["tn"],
                        "fn": l1["counts"]["fn"],
                        "scenario_precision": l1["precision"],
                        "scenario_recall": l1["recall"],
                        "scenario_f1": l1["f1_score"],
                        "scenario_fpr": l1["false_positive_rate"],
                        "p1_missed_rate": l1["p1_missed_rate"],
                        "event_precision": l3["precision"],
                        "event_recall": l3["recall"],
                        "event_f1": l3["f1_score"],
                        "pre_anomaly_fp": l3["pre_anomaly_fp_events"],
                        "false_alerts_per_measurement": f42["false_alerts_per_measurement"],
                        "false_alerts_per_monitor_day": f42["false_alerts_per_monitor_day"],
                        "false_notifications_per_asset_day": f42["false_notifications_per_asset_day"],
                        "false_notifications_per_operator_day": f42["false_notifications_per_operator_day"],
                        "skipped_count": l2["classification_counts"].get("SKIPPED", 0),
                        "unknown_count": l2["classification_counts"].get("UNKNOWN", 0),
                        "cpu_time_sec": blk["cpu_time_sec"],
                        "peak_memory_kb": blk["peak_memory_kb"],
                    })

    return payload


if __name__ == "__main__":
    res = run_benchmark_v2_1(verbose=True)
    for cid in ("A0", "A1", "A2", "A3", "A4", "A5", "A6"):
        sp = res["ablation_study"][cid]["all_seeds"]
        l1 = sp["five_level"]["level_1_scenario"]
        l3 = sp["five_level"]["level_3_alert_event"]
        print(
            f"{cid}: ScPrec={l1['precision']} ScRec={l1['recall']} ScF1={l1['f1_score']} "
            f"FPR={l1['false_positive_rate']} P1Miss={l1['p1_missed_rate']} "
            f"EvPrec={l3['precision']} PreFP={l3['pre_anomaly_fp_events']} CPU={res['ablation_study'][cid]['cpu_time_sec']}s"
        )
    print("R&D Targets A6:", {k: (v["actual"], v["met"]) for k, v in res["rd_proposed_targets_check_A6"].items()})
    h120 = res["f39_per_archetype_eta_and_f46_calibration"]["by_horizon"]["120m_before_sla"]
    print("F-39 120m all:", h120["linear_eta"]["mixed_all"]["regression"], "vs ML:", h120["ml_eta"]["mixed_all"]["regression"])
    print("F-39 120m no-stall:", h120["linear_eta"]["mixed_excluding_mid_stall"]["regression"], "vs ML:", h120["ml_eta"]["mixed_excluding_mid_stall"]["regression"])
    print("F-44 E2E:", res["f44_real_end_to_end_flow"])
