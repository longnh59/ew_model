"""48-template Scenario Registry for Benchmark v2 (Agents 1, 2, 3).

Maintains all 37 v1 scenarios (with F-32 fixed deadline & strict event-level
emission) plus 11 v2 stress templates covering:
  - Fixed-SLA batch archetypes (linear late/ontime/early, nonlinear slow tail,
    near-deadline, slow-start-recover, mid-stall)
  - 120-day clean control, monthly+EOM+EOQ seasonality, maintenance window,
    partial failure (-20%), drift+recovery, multiple simultaneous anomalies,
    and train-to-test distribution shift.

Explicitly distinguishes independent business templates (48) from seed
replications (30 pre-declared seeds).
"""
from __future__ import annotations

import json
import math
import sqlite3
import sys
import zlib
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DQ_EW_DIR = REPO_ROOT / "dq_ew"
if str(DQ_EW_DIR) not in sys.path:
    sys.path.insert(0, str(DQ_EW_DIR))

import detect  # noqa: E402
import engine as dq_engine  # noqa: E402
import ml_layer  # noqa: E402

from benchmarks.early_warning_v2.baselines import (  # noqa: E402
    FixedThresholdBaseline,
    MovingAverageBaseline,
    SeasonalNaiveBaseline,
)
from benchmarks.early_warning_v2.evaluators import (  # noqa: E402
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

REQUIRED_GROUPS = (
    "Freshness",
    "Completeness",
    "Accuracy",
    "Consistency",
    "Uniqueness",
    "Validity",
    "Referential integrity",
    "Volume",
    "Distribution drift",
    "Schema drift",
    "Pipeline performance",
    "SLA prediction",
    "Storage capacity",
    "Lineage propagation",
    "Data reconciliation",
)

TEMPLATE_CATALOG: tuple[dict[str, str], ...] = (
    {"template_id": "V2-S01", "v1_id": "S01", "group": "Freshness", "kind": "v1_migrated"},
    {"template_id": "V2-S02", "v1_id": "S02", "group": "Freshness", "kind": "v1_migrated"},
    {"template_id": "V2-S03", "v1_id": "S03", "group": "Completeness", "kind": "v1_migrated"},
    {"template_id": "V2-S04", "v1_id": "S04", "group": "Completeness", "kind": "v1_migrated"},
    {"template_id": "V2-S05", "v1_id": "S05", "group": "Completeness", "kind": "v1_migrated"},
    {"template_id": "V2-S06", "v1_id": "S06", "group": "Accuracy", "kind": "v1_migrated"},
    {"template_id": "V2-S07", "v1_id": "S07", "group": "Accuracy", "kind": "v1_migrated"},
    {"template_id": "V2-S08", "v1_id": "S08", "group": "Consistency", "kind": "v1_migrated"},
    {"template_id": "V2-S09", "v1_id": "S09", "group": "Consistency", "kind": "v1_migrated"},
    {"template_id": "V2-S10", "v1_id": "S10", "group": "Uniqueness", "kind": "v1_migrated"},
    {"template_id": "V2-S11", "v1_id": "S11", "group": "Uniqueness", "kind": "v1_migrated"},
    {"template_id": "V2-S12", "v1_id": "S12", "group": "Validity", "kind": "v1_migrated"},
    {"template_id": "V2-S13", "v1_id": "S13", "group": "Validity", "kind": "v1_migrated"},
    {"template_id": "V2-S14", "v1_id": "S14", "group": "Referential integrity", "kind": "v1_migrated"},
    {"template_id": "V2-S15", "v1_id": "S15", "group": "Referential integrity", "kind": "v1_migrated"},
    {"template_id": "V2-S16", "v1_id": "S16", "group": "Volume", "kind": "v1_migrated"},
    {"template_id": "V2-S17", "v1_id": "S17", "group": "Volume", "kind": "v1_migrated"},
    {"template_id": "V2-S18", "v1_id": "S18", "group": "Volume", "kind": "v1_migrated"},
    {"template_id": "V2-S19", "v1_id": "S19", "group": "Volume", "kind": "v1_migrated"},
    {"template_id": "V2-S20", "v1_id": "S20", "group": "Volume", "kind": "v1_migrated"},
    {"template_id": "V2-S21", "v1_id": "S21", "group": "Distribution drift", "kind": "v1_migrated"},
    {"template_id": "V2-S22", "v1_id": "S22", "group": "Distribution drift", "kind": "v1_migrated"},
    {"template_id": "V2-S23", "v1_id": "S23", "group": "Schema drift", "kind": "v1_migrated"},
    {"template_id": "V2-S24", "v1_id": "S24", "group": "Schema drift", "kind": "v1_migrated"},
    {"template_id": "V2-S25", "v1_id": "S25", "group": "Pipeline performance", "kind": "v1_migrated"},
    {"template_id": "V2-S26", "v1_id": "S26", "group": "Pipeline performance", "kind": "v1_migrated"},
    {"template_id": "V2-S27", "v1_id": "S27", "group": "SLA prediction", "kind": "v1_migrated"},
    {"template_id": "V2-S28", "v1_id": "S28", "group": "SLA prediction", "kind": "v1_fixed_f32"},
    {"template_id": "V2-S29", "v1_id": "S29", "group": "SLA prediction", "kind": "v1_migrated"},
    {"template_id": "V2-S30", "v1_id": "S30", "group": "Storage capacity", "kind": "v1_migrated"},
    {"template_id": "V2-S31", "v1_id": "S31", "group": "Storage capacity", "kind": "v1_migrated"},
    {"template_id": "V2-S32", "v1_id": "S32", "group": "Lineage propagation", "kind": "v1_migrated"},
    {"template_id": "V2-S33", "v1_id": "S33", "group": "Lineage propagation", "kind": "v1_migrated"},
    {"template_id": "V2-S34", "v1_id": "S34", "group": "Data reconciliation", "kind": "v1_migrated"},
    {"template_id": "V2-S35", "v1_id": "S35", "group": "Data reconciliation", "kind": "v1_migrated"},
    {"template_id": "V2-S36", "v1_id": "S36", "group": "Volume", "kind": "v1_migrated"},
    {"template_id": "V2-S37", "v1_id": "S37", "group": "Volume", "kind": "v1_migrated"},
    {"template_id": "V2-S38", "v1_id": "", "group": "SLA prediction", "kind": "v2_extended"},
    {"template_id": "V2-S39", "v1_id": "", "group": "SLA prediction", "kind": "v2_extended"},
    {"template_id": "V2-S40", "v1_id": "", "group": "SLA prediction", "kind": "v2_extended"},
    {"template_id": "V2-S41", "v1_id": "", "group": "Volume", "kind": "v2_extended"},
    {"template_id": "V2-S42", "v1_id": "", "group": "Volume", "kind": "v2_extended"},
    {"template_id": "V2-S43", "v1_id": "", "group": "Volume", "kind": "v2_extended"},
    {"template_id": "V2-S44", "v1_id": "", "group": "Volume", "kind": "v2_extended"},
    {"template_id": "V2-S45", "v1_id": "", "group": "Completeness", "kind": "v2_extended"},
    {"template_id": "V2-S46", "v1_id": "", "group": "Completeness", "kind": "v2_extended"},
    {"template_id": "V2-S47", "v1_id": "", "group": "Volume", "kind": "v2_extended"},
    {"template_id": "V2-S48", "v1_id": "", "group": "SLA prediction", "kind": "v2_extended"},
)


def _new_engine() -> dq_engine.Engine:
    return dq_engine.Engine(db=":memory:", cfg_dir=DQ_EW_DIR)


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


def _extract_incidents_and_notifs(
    eng: dq_engine.Engine,
    *,
    model: str,
    scenario_id: str,
    seed: int,
    eval_from_ts: str,
) -> tuple[list[IncidentEvent], list[NotificationEvent]]:
    inc_rows = eng.con.execute(
        "SELECT * FROM incident WHERE opened_at >= ? ORDER BY id",
        (eval_from_ts,),
    ).fetchall()
    incidents: list[IncidentEvent] = []
    inc_ids = set()
    child_by_parent: dict[int, int] = {}
    for r in inc_rows:
        inc_ids.add(r["id"])
        if r["parent_id"] is not None:
            child_by_parent[r["parent_id"]] = child_by_parent.get(r["parent_id"], 0) + 1
    for r in inc_rows:
        ac = eng.con.execute(
            "SELECT COUNT(*) FROM result WHERE incident_id = ? AND status IN ('WARN','FAIL')",
            (r["id"],),
        ).fetchone()[0]
        incidents.append(
            IncidentEvent(
                model=model,
                scenario_id=scenario_id,
                seed=seed,
                incident_id=r["id"],
                asset_id=r["table_name"],
                parent_id=r["parent_id"],
                priority=r["priority"],
                opened_at=r["opened_at"],
                alert_count=int(ac),
                suppressed_child_count=child_by_parent.get(r["id"], 0),
            )
        )

    notifs: list[NotificationEvent] = []
    seen_root: set[tuple[int, str]] = set()
    for nr in eng.con.execute("SELECT * FROM notification WHERE at >= ? ORDER BY rowid", (eval_from_ts,)).fetchall():
        key = (nr["incident_id"], nr["priority"])
        is_dup = key in seen_root
        seen_root.add(key)
        notifs.append(
            NotificationEvent(
                model=model,
                scenario_id=scenario_id,
                seed=seed,
                incident_id=nr["incident_id"],
                priority=nr["priority"],
                channel=nr["channel"],
                sent_at=nr["at"],
                is_duplicate=is_dup,
                is_suppressed=False,
            )
        )
    return incidents, notifs


def _abs_score(val: Any) -> float | None:
    if val is None:
        return None
    f = float(val)
    if math.isnan(f) or math.isinf(f):
        return 999.0
    return round(abs(f), 4)


def _run_univariate_engine_and_baselines(
    *,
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
    lo_fixed: float | None = None,
    hi_fixed: float | None = None,
    notes: str = "",
) -> tuple[list[dict], list[RawMeasurementEvent], int]:
    """Run real dq_ew Engine AND all 3 baselines on the EXACT same records and GT window."""
    eng = _new_engine()
    try:
        for r in records:
            _ingest(
                eng,
                table,
                metric,
                r["day"],
                r["timestamp"],
                value=r["value"],
                column_name=column,
                segment_key=segment_key,
                denominator=r.get("denominator"),
                excluded=r.get("excluded", 0),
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
    all_summaries = [
        summarize_scenario_from_events(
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
            notes=notes,
        )
    ]
    all_events = list(ew_events)

    # Run all 3 baselines on the EXACT same records & GT through the EXACT same evaluator
    for b_cls in (FixedThresholdBaseline, MovingAverageBaseline, SeasonalNaiveBaseline):
        b = b_cls()
        if b_cls is FixedThresholdBaseline:
            b_ev = b.evaluate_events(
                records,
                eval_start_idx=eval_start_idx,
                scenario_id=scenario_id,
                template_id=template_id,
                seed=seed,
                group=group,
                asset_id=table,
                monitor_id=monitor_id,
                occurrence_id=gt.occurrence_id,
                anomaly_type=gt.anomaly_type,
                gt_states=gt_states,
                lo_fixed=lo_fixed,
                hi_fixed=hi_fixed,
            )
        else:
            b_ev = b.evaluate_events(
                records,
                eval_start_idx=eval_start_idx,
                scenario_id=scenario_id,
                template_id=template_id,
                seed=seed,
                group=group,
                asset_id=table,
                monitor_id=monitor_id,
                occurrence_id=gt.occurrence_id,
                anomaly_type=gt.anomaly_type,
                gt_states=gt_states,
            )
        classify_events(b_ev, gt)
        all_events.extend(b_ev)
        all_summaries.append(
            summarize_scenario_from_events(
                model=b.name,
                scenario_id=scenario_id,
                template_id=template_id,
                seed=seed,
                group=group,
                method_used=b.name,
                capability_class="Baseline",
                gt=gt,
                events=b_ev,
                notification_measured=False,
            )
        )

    clean_days = sum(1 for st_g in gt_states[eval_start_idx:] if st_g in ("normal", "pre_anomaly", "post_recovery"))
    return all_summaries, all_events, clean_days


def _eval_batch_eta_scenario(
    *,
    scenario_id: str,
    template_id: str,
    seed: int,
    archetype: str,
    priority: str | None,
    use_ml_eta: bool,
    notes: str = "",
) -> tuple[list[dict], list[RawMeasurementEvent], int]:
    """Evaluate a fixed-SLA (240 min = 05:00) batch scenario cleanly without F-32 leakage."""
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
    # Ground truth strictly derived AFTER batch finishes against pre-declared 240m SLA!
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

    ml_pred = None
    if use_ml_eta:
        train_samples = []
        for b in train_batches:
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
        ml_pred = ml_layer.MLEtaPredictor(min_batches=10).fit(train_samples)

    events: list[RawMeasurementEvent] = []
    rates_seen: list[float] = []
    consec_warn = 0
    deadline_dt = datetime.fromisoformat(deadline_iso)
    # Evaluate checkpoints strictly BEFORE completion and <= deadline (cannot predict SLA after deadline!)
    eval_cps = [cp for cp in test_batch["checkpoints"][:-1] if cp["elapsed_min"] < fixed_sla_min]
    if not eval_cps:
        eval_cps = test_batch["checkpoints"][:1]

    for cp in eval_cps:
        rates_seen.append(cp["rate_per_s"])
        rate_eff = detect.smoothed_rate(rates_seen, alpha=0.3, cv_trigger=0.3)
        now_dt = datetime.fromisoformat(cp["collected_at"])
        used_ml = False
        if use_ml_eta and ml_pred and ml_pred.active and rate_eff > 0:
            eta_dt = ml_pred.predict_eta(now_dt, cp["elapsed_min"], cp["total"], cp["loaded"], rate_eff, cp["is_weekend"])
            used_ml = eta_dt is not None
        else:
            eta_dt = detect.eta(now_dt, cp["total"], cp["loaded"], rate_eff)
        late_min = math.inf if eta_dt is None else (eta_dt - deadline_dt).total_seconds() / 60.0
        raw_warn = late_min > 0.0
        consec_warn = consec_warn + 1 if raw_warn else 0
        # Match real LW04.raw.eta consecutive_n=2 rule (monitors.csv:56) for incident alert
        st_flag = "WARN" if consec_warn >= 2 else "PASS"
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
                score=round(max(0.0, late_min), 2) if not math.isinf(late_min) else 999.0,
                status=st_flag,
                ground_truth_state="anomaly" if is_breach else "normal",
                meta={"used_ml": used_ml, "actual_finish_min": test_batch["actual_finish_min"], "fixed_sla_min": fixed_sla_min},
            )
        )
    classify_events(events, gt)
    summary = summarize_scenario_from_events(
        model="ew_engine",
        scenario_id=scenario_id,
        template_id=template_id,
        seed=seed,
        group="SLA prediction",
        method_used="MLEtaPredictor" if (use_ml_eta and ml_pred and ml_pred.active) else "ETA",
        capability_class="Predictive risk",
        gt=gt,
        events=events,
        notification_measured=False,
        notes=f"{notes} | fixed_sla=240m, actual_finish={test_batch['actual_finish_min']}m, breached={is_breach}",
    )
    return [summary], events, (0 if is_breach else 1)


def run_all_v2_templates(seed: int) -> tuple[list[dict], list[RawMeasurementEvent], int]:
    """Execute all 48 independent templates for a single deterministic seed."""
    summaries: list[dict] = []
    events: list[RawMeasurementEvent] = []
    clean_days_total = 0

    def _add(res_tuple: tuple[list[dict], list[RawMeasurementEvent], int]) -> None:
        nonlocal clean_days_total
        s_list, e_list, cd = res_tuple
        summaries.extend(s_list)
        events.extend(e_list)
        clean_days_total += cd

    # 1. Freshness (V2-S01, V2-S02)
    s_fresh = generate_ar1_seasonal_series(seed=seed + 101, n_days=40, base_level=1.8, noise_rel=0.12, floor=0.2)
    rec1 = [{"day": x["day"], "timestamp": iso_at(x["day"], "06:30:00"), "value": 7.5 if i == 36 else min(x["value"], 2.8)} for i, x in enumerate(s_fresh)]
    gts1 = ["pre_anomaly" if i < 36 else ("anomaly" if i == 36 else "post_recovery") for i in range(40)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S01", template_id="V2-S01", seed=seed, group="Freshness",
        table="raw_giao_dich", column="", metric="hours_since_last_load", segment_key="",
        monitor_id="FR01.raw.hours_since_load.rule", method_used="RULE", capability_class="Validation",
        records=rec1, gt_states=gts1, eval_start_idx=34, lo_fixed=0.0, hi_fixed=6.0,
        gt=GroundTruthWindow("V2-S01", "raw_giao_dich", "FR01.raw.hours_since_load.rule", f"V2-S01-s{seed}",
                             "freshness_breach", True, "P1", "reactive_anomalies",
                             iso_at(rec1[36]["day"], "05:00:00"), rec1[36]["timestamp"],
                             iso_at(rec1[36]["day"], "05:00:00"), rec1[36]["timestamp"]),
    ))

    rec2 = [{"day": x["day"], "timestamp": iso_at(x["day"], "04:30:00"), "value": min(x["value"], 2.8)} for x in s_fresh]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S02", template_id="V2-S02", seed=seed, group="Freshness",
        table="raw_giao_dich", column="", metric="hours_since_last_load", segment_key="",
        monitor_id="FR01.raw.hours_since_load.rule", method_used="RULE", capability_class="Validation",
        records=rec2, gt_states=["normal"] * 40, eval_start_idx=34, lo_fixed=0.0, hi_fixed=6.0,
        gt=GroundTruthWindow("V2-S02", "raw_giao_dich", "FR01.raw.hours_since_load.rule", f"V2-S02-s{seed}",
                             "normal", False, None, "reactive_anomalies", None, None, None, None),
    ))

    # 2. Completeness (V2-S03, V2-S04, V2-S05)
    r_null = generate_rate_series(seed=seed + 102, n_days=45, base_rate=0.012, noise_sd=0.0018)
    rec3 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:15:00"), "value": 0.145 if i == 41 else x["value"], "denominator": float(x["denominator"])} for i, x in enumerate(r_null)]
    gts3 = ["pre_anomaly" if i < 41 else ("anomaly" if i == 41 else "post_recovery") for i in range(45)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S03", template_id="V2-S03", seed=seed, group="Completeness",
        table="raw_giao_dich", column="so_dinh_danh", metric="null_rate", segment_key="",
        monitor_id="LW06.raw.so_dinh_danh.null", method_used="MAD", capability_class="Anomaly detection",
        records=rec3, gt_states=gts3, eval_start_idx=38,
        gt=GroundTruthWindow("V2-S03", "raw_giao_dich", "LW06.raw.so_dinh_danh.null", f"V2-S03-s{seed}",
                             "null_spike", True, "P1", "reactive_anomalies",
                             rec3[41]["timestamp"], rec3[41]["timestamp"], None, rec3[41]["timestamp"]),
    ))

    r_drift = generate_rate_series(seed=seed + 103, n_days=68, base_rate=0.012, noise_sd=0.0014)
    d_start = 38
    breach_i = None
    rec4 = []
    for i, x in enumerate(r_drift):
        v = min(0.25, x["value"] + (0.0018 * (i - d_start + 1) if i >= d_start else 0.0))
        if breach_i is None and i >= d_start and v >= 0.05:
            breach_i = i
        rec4.append({"day": x["day"], "timestamp": iso_at(x["day"], "05:15:00"), "value": v, "denominator": float(x["denominator"])})
    breach_i = breach_i or 60
    gts4 = ["pre_anomaly" if i < d_start else "anomaly" for i in range(68)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S04", template_id="V2-S04", seed=seed, group="Completeness",
        table="raw_giao_dich", column="so_dinh_danh", metric="null_rate", segment_key="",
        monitor_id="LW07.raw.so_dinh_danh.null_cusum", method_used="CUSUM", capability_class="Trend detection",
        records=rec4, gt_states=gts4, eval_start_idx=34, lo_fixed=0.0, hi_fixed=0.05,
        gt=GroundTruthWindow("V2-S04", "raw_giao_dich", "LW07.raw.so_dinh_danh.null_cusum", f"V2-S04-s{seed}",
                             "null_drift", True, "P2", "gradual_drift",
                             rec4[d_start]["timestamp"], rec4[breach_i]["timestamp"],
                             rec4[breach_i]["timestamp"], rec4[-1]["timestamp"], intervention_min_lead_min=4320.0),
    ))

    r_sm = generate_rate_series(seed=seed + 104, n_days=40, base_rate=0.015, noise_sd=0.002, denom_mean=12000)
    rec5 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:15:00"), "value": 0.055 if i == 37 else x["value"], "denominator": 420.0 if i == 37 else float(x["denominator"])} for i, x in enumerate(r_sm)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S05", template_id="V2-S05", seed=seed, group="Completeness",
        table="raw_giao_dich", column="so_dinh_danh", metric="null_rate", segment_key="",
        monitor_id="LW06.raw.so_dinh_danh.null", method_used="MAD", capability_class="Anomaly detection",
        records=rec5, gt_states=["normal"] * 40, eval_start_idx=35,
        gt=GroundTruthWindow("V2-S05", "raw_giao_dich", "LW06.raw.so_dinh_danh.null", f"V2-S05-s{seed}",
                             "small_denom", False, None, "reactive_anomalies", None, None, None, None),
    ))

    # 3. Accuracy (V2-S06, V2-S07)
    s_acc = generate_ar1_seasonal_series(seed=seed + 105, n_days=45, base_level=1_250_000.0, noise_rel=0.03)
    rec6 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:20:00"), "value": x["value"] * 1000.0 if i == 40 else x["value"]} for i, x in enumerate(s_acc)]
    gts6 = ["pre_anomaly" if i < 40 else ("anomaly" if i == 40 else "post_recovery") for i in range(45)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S06", template_id="V2-S06", seed=seed, group="Accuracy",
        table="raw_giao_dich", column="so_tien", metric="numeric_profile", segment_key="mean",
        monitor_id="DI03.raw.so_tien.mean", method_used="MAD", capability_class="Anomaly detection",
        records=rec6, gt_states=gts6, eval_start_idx=37,
        gt=GroundTruthWindow("V2-S06", "raw_giao_dich", "DI03.raw.so_tien.mean", f"V2-S06-s{seed}",
                             "unit_error", True, "P1", "reactive_anomalies",
                             rec6[40]["timestamp"], rec6[40]["timestamp"], None, rec6[40]["timestamp"]),
    ))

    rec7 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:20:00"), "value": x["value"]} for x in s_acc]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S07", template_id="V2-S07", seed=seed, group="Accuracy",
        table="raw_giao_dich", column="so_tien", metric="numeric_profile", segment_key="mean",
        monitor_id="DI03.raw.so_tien.mean", method_used="MAD", capability_class="Anomaly detection",
        records=rec7, gt_states=["normal"] * 45, eval_start_idx=37,
        gt=GroundTruthWindow("V2-S07", "raw_giao_dich", "DI03.raw.so_tien.mean", f"V2-S07-s{seed}",
                             "normal", False, None, "reactive_anomalies", None, None, None, None),
    ))

    # 4. Consistency (V2-S08, V2-S09)
    d40 = make_dates("2026-07-15", 40)
    rec8 = [{"day": d, "timestamp": iso_at(d, "05:30:00"), "value": 1.38 if i == 36 else 1.0} for i, d in enumerate(d40)]
    gts8 = ["pre_anomaly" if i < 36 else ("anomaly" if i == 36 else "post_recovery") for i in range(40)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S08", template_id="V2-S08", seed=seed, group="Consistency",
        table="stg_giao_dich", column="", metric="join_ratio", segment_key="join_dvhc",
        monitor_id="LW10.stg.join_dvhc_1_1", method_used="RULE", capability_class="Validation",
        records=rec8, gt_states=gts8, eval_start_idx=34, lo_fixed=0.0, hi_fixed=1.0,
        gt=GroundTruthWindow("V2-S08", "stg_giao_dich", "LW10.stg.join_dvhc_1_1", f"V2-S08-s{seed}",
                             "join_fanout", True, "P1", "reactive_anomalies",
                             rec8[36]["timestamp"], rec8[36]["timestamp"], None, rec8[36]["timestamp"]),
    ))

    # V2-S09: MultivariateDetector evaluated standalone (explicitly noted as NOT wired into Engine.replay!)
    corr_h = generate_correlated_z_history(seed=seed + 106, n_days=35)
    mv_det = ml_layer.MultivariateDetector(min_history=14)
    mv_res = mv_det.evaluate([x["vector"] for x in corr_h[:-1]], {"m_rows": 2.05, "m_sum": -2.05, "m_null": 0.3, "m_runtime": 0.2})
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
    _add(([summarize_scenario_from_events(
        model="ew_engine", scenario_id="V2-S09", template_id="V2-S09", seed=seed, group="Consistency",
        method_used="MultivariateDetector", capability_class="Anomaly detection", gt=gt9, events=ev9,
        notification_measured=False, notes="Standalone ML eval; NOT wired into Engine.replay()/_handle()",
    )], ev9, 0))

    # 5. Uniqueness (V2-S10, V2-S11)
    rec10 = [{"day": d, "timestamp": iso_at(d, "05:10:00"), "value": 47.0 if i == 37 else 0.0} for i, d in enumerate(d40)]
    gts10 = ["pre_anomaly" if i < 37 else ("anomaly" if i == 37 else "post_recovery") for i in range(40)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S10", template_id="V2-S10", seed=seed, group="Uniqueness",
        table="raw_giao_dich", column="khoa", metric="duplicate_count", segment_key="",
        monitor_id="DQ03.raw.duplicate", method_used="RULE", capability_class="Validation",
        records=rec10, gt_states=gts10, eval_start_idx=34, lo_fixed=0.0, hi_fixed=0.0,
        gt=GroundTruthWindow("V2-S10", "raw_giao_dich", "DQ03.raw.duplicate", f"V2-S10-s{seed}",
                             "duplicate_key", True, "P1", "reactive_anomalies",
                             rec10[37]["timestamp"], rec10[37]["timestamp"], None, rec10[37]["timestamp"]),
    ))

    rec11 = [{"day": d, "timestamp": iso_at(d, "05:10:00"), "value": 0.0} for d in d40]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S11", template_id="V2-S11", seed=seed, group="Uniqueness",
        table="raw_giao_dich", column="khoa", metric="duplicate_count", segment_key="",
        monitor_id="DQ03.raw.duplicate", method_used="RULE", capability_class="Validation",
        records=rec11, gt_states=["normal"] * 40, eval_start_idx=34, lo_fixed=0.0, hi_fixed=0.0,
        gt=GroundTruthWindow("V2-S11", "raw_giao_dich", "DQ03.raw.duplicate", f"V2-S11-s{seed}",
                             "normal", False, None, "reactive_anomalies", None, None, None, None),
    ))

    # 6. Validity (V2-S12, V2-S13)
    r_cccd = generate_rate_series(seed=seed + 107, n_days=40, base_rate=0.0012, noise_sd=0.0003)
    rec12 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:25:00"), "value": 0.028 if i == 37 else x["value"], "denominator": float(x["denominator"])} for i, x in enumerate(r_cccd)]
    gts12 = ["pre_anomaly" if i < 37 else ("anomaly" if i == 37 else "post_recovery") for i in range(40)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S12", template_id="V2-S12", seed=seed, group="Validity",
        table="raw_giao_dich", column="so_dinh_danh", metric="rule_fail_rate", segment_key="VN-CCCD",
        monitor_id="VN.raw.cccd_12_so.rule", method_used="RULE", capability_class="Validation",
        records=rec12, gt_states=gts12, eval_start_idx=34, lo_fixed=0.0, hi_fixed=0.01,
        gt=GroundTruthWindow("V2-S12", "raw_giao_dich", "VN.raw.cccd_12_so.rule", f"V2-S12-s{seed}",
                             "validity_cccd", True, "P2", "reactive_anomalies",
                             rec12[37]["timestamp"], rec12[37]["timestamp"], None, rec12[37]["timestamp"]),
    ))

    r_uni = generate_rate_series(seed=seed + 108, n_days=40, base_rate=0.0005, noise_sd=0.0002)
    rec13 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:25:00"), "value": 0.022 if i == 38 else x["value"], "denominator": float(x["denominator"])} for i, x in enumerate(r_uni)]
    gts13 = ["pre_anomaly" if i < 38 else ("anomaly" if i == 38 else "post_recovery") for i in range(40)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S13", template_id="V2-S13", seed=seed, group="Validity",
        table="raw_giao_dich", column="ho_ten", metric="rule_fail_rate", segment_key="VN-UNICODE",
        monitor_id="VN.raw.unicode.rule", method_used="RULE", capability_class="Validation",
        records=rec13, gt_states=gts13, eval_start_idx=34, lo_fixed=0.0, hi_fixed=0.01,
        gt=GroundTruthWindow("V2-S13", "raw_giao_dich", "VN.raw.unicode.rule", f"V2-S13-s{seed}",
                             "validity_unicode", True, "P2", "reactive_anomalies",
                             rec13[38]["timestamp"], rec13[38]["timestamp"], None, rec13[38]["timestamp"]),
    ))

    # 7. Referential integrity (V2-S14, V2-S15)
    r_fk = generate_rate_series(seed=seed + 109, n_days=40, base_rate=0.0002, noise_sd=0.00008)
    rec14 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:30:00"), "value": 0.015 if i == 36 else x["value"], "denominator": float(x["denominator"])} for i, x in enumerate(r_fk)]
    gts14 = ["pre_anomaly" if i < 36 else ("anomaly" if i == 36 else "post_recovery") for i in range(40)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S14", template_id="V2-S14", seed=seed, group="Referential integrity",
        table="stg_giao_dich", column="ma_dvhc", metric="orphan_rate", segment_key="",
        monitor_id="DQ04.stg.orphan_dvhc", method_used="RULE", capability_class="Validation",
        records=rec14, gt_states=gts14, eval_start_idx=34, lo_fixed=0.0, hi_fixed=0.001,
        gt=GroundTruthWindow("V2-S14", "stg_giao_dich", "DQ04.stg.orphan_dvhc", f"V2-S14-s{seed}",
                             "orphan_fk", True, "P2", "reactive_anomalies",
                             rec14[36]["timestamp"], rec14[36]["timestamp"], None, rec14[36]["timestamp"]),
    ))

    rec15 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:30:00"), "value": min(x["value"], 0.0005), "denominator": float(x["denominator"])} for x in r_fk]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S15", template_id="V2-S15", seed=seed, group="Referential integrity",
        table="stg_giao_dich", column="ma_dvhc", metric="orphan_rate", segment_key="",
        monitor_id="DQ04.stg.orphan_dvhc", method_used="RULE", capability_class="Validation",
        records=rec15, gt_states=["normal"] * 40, eval_start_idx=34, lo_fixed=0.0, hi_fixed=0.001,
        gt=GroundTruthWindow("V2-S15", "stg_giao_dich", "DQ04.stg.orphan_dvhc", f"V2-S15-s{seed}",
                             "normal", False, None, "reactive_anomalies", None, None, None, None),
    ))

    # 8. Volume (V2-S16..V2-S20, V2-S36, V2-S37)
    s_vol = generate_ar1_seasonal_series(seed=seed + 110, n_days=60, base_level=45000.0, noise_rel=0.035)
    rec16 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"] * 0.52 if i == 54 else x["value"]} for i, x in enumerate(s_vol)]
    gts16 = ["pre_anomaly" if i < 54 else ("anomaly" if i == 54 else "post_recovery") for i in range(60)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S16", template_id="V2-S16", seed=seed, group="Volume",
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        monitor_id="LW01.raw.rows_inserted", method_used="MAD", capability_class="Anomaly detection",
        records=rec16, gt_states=gts16, eval_start_idx=50,
        gt=GroundTruthWindow("V2-S16", "raw_giao_dich", "LW01.raw.rows_inserted", f"V2-S16-s{seed}",
                             "volume_drop", True, "P1", "reactive_anomalies",
                             rec16[54]["timestamp"], rec16[54]["timestamp"], None, rec16[54]["timestamp"]),
    ))

    s_seg = generate_ar1_seasonal_series(seed=seed + 111, n_days=55, base_level=3200.0, noise_rel=0.04)
    rec17 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"] * 0.42 if i == 49 else x["value"]} for i, x in enumerate(s_seg)]
    gts17 = ["pre_anomaly" if i < 49 else ("anomaly" if i == 49 else "post_recovery") for i in range(55)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S17", template_id="V2-S17", seed=seed, group="Volume",
        table="raw_giao_dich", column="ma_tinh", metric="segment_row_count", segment_key="01",
        monitor_id="LW02.raw.segment_tinh", method_used="MAD", capability_class="Anomaly detection",
        records=rec17, gt_states=gts17, eval_start_idx=45,
        gt=GroundTruthWindow("V2-S17", "raw_giao_dich", "LW02.raw.segment_tinh", f"V2-S17-s{seed}",
                             "segment_drop", True, "P1", "reactive_anomalies",
                             rec17[49]["timestamp"], rec17[49]["timestamp"], None, rec17[49]["timestamp"]),
    ))

    # V2-S18: HOLT_WINTERS with 1 missing day (normal control exposing t%7 phase shift FP)
    s_hw = generate_ar1_seasonal_series(
        seed=seed + 112, n_days=45, base_level=15000.0, daily_trend=180.0, noise_rel=0.025,
        dow_factors={0: 1.25, 1: 1.15, 2: 1.10, 3: 1.05, 4: 1.15, 5: 0.65, 6: 0.55},
    )
    s_hw_g = [x for i, x in enumerate(s_hw) if i != 34]
    rec18 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"]} for x in s_hw_g]
    gt18 = GroundTruthWindow("V2-S18", "raw_giao_dich", "HW.raw.volume", f"V2-S18-s{seed}",
                             "missing_day_control", False, None, "reactive_anomalies", None, None, None, None)
    ev18: list[RawMeasurementEvent] = []
    for idx in range(36, len(rec18)):
        st_hw, _, _, _, _, z = detect.holt_winters_band([r["value"] for r in rec18[:idx]], rec18[idx]["value"], 3.5, 2.5, 7)
        ev18.append(RawMeasurementEvent(
            event_id=f"ew_engine:V2-S18:s{seed}:{rec18[idx]['day']}:HW",
            model="ew_engine", scenario_id="V2-S18", template_id="V2-S18", seed=seed, group="Volume",
            asset_id="raw_giao_dich", monitor_id="HW.raw.volume", occurrence_id=gt18.occurrence_id,
            anomaly_type="missing_day_control", observed_for=rec18[idx]["day"], timestamp=rec18[idx]["timestamp"],
            value=rec18[idx]["value"], score=_abs_score(z), status=st_hw, ground_truth_state="normal",
        ))
    classify_events(ev18, gt18)
    s18_list = [summarize_scenario_from_events(
        model="ew_engine", scenario_id="V2-S18", template_id="V2-S18", seed=seed, group="Volume",
        method_used="HOLT_WINTERS", capability_class="Forecasting", gt=gt18, events=ev18, notification_measured=False,
    )]
    for b_cls in (FixedThresholdBaseline, MovingAverageBaseline, SeasonalNaiveBaseline):
        b = b_cls()
        bev = b.evaluate_events(rec18, eval_start_idx=36, scenario_id="V2-S18", template_id="V2-S18", seed=seed,
                                group="Volume", asset_id="raw_giao_dich", monitor_id="HW.raw.volume",
                                occurrence_id=gt18.occurrence_id, anomaly_type="missing_day_control",
                                gt_states=["normal"] * len(rec18))
        classify_events(bev, gt18)
        ev18.extend(bev)
        s18_list.append(summarize_scenario_from_events(
            model=b.name, scenario_id="V2-S18", template_id="V2-S18", seed=seed, group="Volume",
            method_used=b.name, capability_class="Baseline", gt=gt18, events=bev, notification_measured=False,
        ))
    _add((s18_list, ev18, len(rec18) - 36))

    # V2-S19: Cold-start CrossSeriesForecaster (3 own points + 5 peers)
    peers = [[x["value"] for x in generate_ar1_seasonal_series(seed=seed + 200 + p, n_days=25, base_level=2800.0 + p * 350, noise_rel=0.04)] for p in range(5)]
    csf = ml_layer.CrossSeriesForecaster(min_own=2, min_peer_residuals=10)
    band = csf.forecast_band([1510.0, 1480.0, 1525.0], peers, 740.0, 3.5, 2.5)
    ts19 = iso_at("2026-08-04", "05:05:00")
    gt19 = GroundTruthWindow("V2-S19", "raw_giao_dich", "CSF.raw.segment", f"V2-S19-s{seed}",
                             "cold_start_drop", True, "P1", "reactive_anomalies", ts19, ts19, None, ts19)
    st19, z19 = (band[0], band[5]) if band else ("SKIP", None)
    ev19 = [RawMeasurementEvent(
        event_id=f"ew_engine:V2-S19:s{seed}:2026-08-04:CSF",
        model="ew_engine", scenario_id="V2-S19", template_id="V2-S19", seed=seed, group="Volume",
        asset_id="raw_giao_dich", monitor_id="CSF.raw.segment", occurrence_id=gt19.occurrence_id,
        anomaly_type="cold_start_drop", observed_for="2026-08-04", timestamp=ts19,
        value=740.0, score=_abs_score(z19), status=st19, ground_truth_state="anomaly",
    )]
    classify_events(ev19, gt19)
    _add(([summarize_scenario_from_events(
        model="ew_engine", scenario_id="V2-S19", template_id="V2-S19", seed=seed, group="Volume",
        method_used="CrossSeriesForecaster", capability_class="Anomaly detection", gt=gt19, events=ev19,
        notification_measured=False,
    )], ev19, 0))

    # V2-S20: STL seasonal drop WITH explicit pre-anomaly event logging (exposes pre-anomaly FPs!)
    s_stl = generate_ar1_seasonal_series(seed=seed + 113, n_days=45, base_level=22000.0, daily_trend=60.0, noise_rel=0.03)
    rec20 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"] * 0.62 if i == 41 else x["value"]} for i, x in enumerate(s_stl)]
    gts20 = ["pre_anomaly" if i < 41 else ("anomaly" if i == 41 else "post_recovery") for i in range(45)]
    gt20 = GroundTruthWindow("V2-S20", "raw_giao_dich", "STL.raw.volume", f"V2-S20-s{seed}",
                             "stl_volume_drop", True, "P2", "reactive_anomalies",
                             rec20[41]["timestamp"], rec20[41]["timestamp"], None, rec20[41]["timestamp"])
    ev20: list[RawMeasurementEvent] = []
    for idx in range(36, len(rec20)):
        st_s, _, _, _, _, z = detect.stl_band([r["value"] for r in rec20[:idx]], rec20[idx]["value"], 3.5, 2.5, 7)
        ev20.append(RawMeasurementEvent(
            event_id=f"ew_engine:V2-S20:s{seed}:{rec20[idx]['day']}:STL",
            model="ew_engine", scenario_id="V2-S20", template_id="V2-S20", seed=seed, group="Volume",
            asset_id="raw_giao_dich", monitor_id="STL.raw.volume", occurrence_id=gt20.occurrence_id,
            anomaly_type="stl_volume_drop", observed_for=rec20[idx]["day"], timestamp=rec20[idx]["timestamp"],
            value=rec20[idx]["value"], score=_abs_score(z), status=st_s, ground_truth_state=gts20[idx],
        ))
    classify_events(ev20, gt20)
    s20_list = [summarize_scenario_from_events(
        model="ew_engine", scenario_id="V2-S20", template_id="V2-S20", seed=seed, group="Volume",
        method_used="STL", capability_class="Forecasting", gt=gt20, events=ev20, notification_measured=False,
    )]
    for b_cls in (FixedThresholdBaseline, MovingAverageBaseline, SeasonalNaiveBaseline):
        b = b_cls()
        bev = b.evaluate_events(rec20, eval_start_idx=36, scenario_id="V2-S20", template_id="V2-S20", seed=seed,
                                group="Volume", asset_id="raw_giao_dich", monitor_id="STL.raw.volume",
                                occurrence_id=gt20.occurrence_id, anomaly_type="stl_volume_drop", gt_states=gts20)
        classify_events(bev, gt20)
        ev20.extend(bev)
        s20_list.append(summarize_scenario_from_events(
            model=b.name, scenario_id="V2-S20", template_id="V2-S20", seed=seed, group="Volume",
            method_used=b.name, capability_class="Baseline", gt=gt20, events=bev, notification_measured=False,
        ))
    _add((s20_list, ev20, sum(1 for x in gts20[36:] if x != "anomaly")))

    # 9. Distribution drift (V2-S21, V2-S22)
    cat_s = generate_categorical_series(seed=seed + 114, n_days=35, start_date="2026-07-20")
    cat_d = [dict(x, counts=dict(x["counts"])) for x in cat_s]
    cat_d[29]["counts"] = {"A": 3600, "B": 6000, "C": 3600, "D": 6800}
    eng = _new_engine()
    try:
        for x in cat_d:
            _ingest(eng, "raw_giao_dich", "category_distribution", x["day"], iso_at(x["day"], "05:25:00"),
                    column_name="loai_giao_dich", payload=x["counts"])
        eng.replay(now=iso_at(cat_d[-1]["day"], "12:00:00"), refresh_ml=False)
        rows21 = [dict(r) for r in eng.con.execute(
            "SELECT * FROM result WHERE monitor_id='LW09.raw.loai_giao_dich.psi' AND observed_for>=? ORDER BY collected_at",
            (cat_d[27]["day"],),
        ).fetchall()]
        inc21, not21 = _extract_incidents_and_notifs(eng, model="ew_engine", scenario_id="V2-S21", seed=seed, eval_from_ts=iso_at(cat_d[27]["day"], "00:00:00"))
    finally:
        _close_engine(eng)
    ts21 = iso_at(cat_d[29]["day"], "05:25:00")
    gt21 = GroundTruthWindow("V2-S21", "raw_giao_dich", "LW09.raw.loai_giao_dich.psi", f"V2-S21-s{seed}",
                             "psi_shift", True, "P2", "reactive_anomalies", ts21, ts21, None, ts21)
    ev21 = [RawMeasurementEvent(
        event_id=f"ew_engine:V2-S21:s{seed}:{r['observed_for']}:PSI",
        model="ew_engine", scenario_id="V2-S21", template_id="V2-S21", seed=seed, group="Distribution drift",
        asset_id="raw_giao_dich", monitor_id="LW09.raw.loai_giao_dich.psi", occurrence_id=gt21.occurrence_id,
        anomaly_type="psi_shift", observed_for=r["observed_for"], timestamp=r["collected_at"],
        value=r["value"], score=_abs_score(r["score"]), status=r["status"],
        ground_truth_state="anomaly" if r["observed_for"] == cat_d[29]["day"] else ("pre_anomaly" if r["observed_for"] < cat_d[29]["day"] else "post_recovery"),
    ) for r in rows21]
    classify_events(ev21, gt21)
    _add(([summarize_scenario_from_events(
        model="ew_engine", scenario_id="V2-S21", template_id="V2-S21", seed=seed, group="Distribution drift",
        method_used="PSI", capability_class="Anomaly detection", gt=gt21, events=ev21,
        incidents=inc21, notifications=not21, notification_measured=True,
    )], ev21, max(0, len(ev21) - 1)))

    cat_r = [dict(x, counts=dict(x["counts"])) for x in cat_s]
    cat_r[31]["counts"]["NEW_INVALID_CODE"] = 120
    eng = _new_engine()
    try:
        for x in cat_r:
            _ingest(eng, "raw_giao_dich", "category_distribution", x["day"], iso_at(x["day"], "05:25:00"),
                    column_name="loai_giao_dich", payload=x["counts"])
        eng.replay(now=iso_at(cat_r[-1]["day"], "12:00:00"), refresh_ml=False)
        rows22 = [dict(r) for r in eng.con.execute(
            "SELECT * FROM result WHERE monitor_id='LW09.raw.loai_giao_dich.psi' AND observed_for>=? ORDER BY collected_at",
            (cat_r[27]["day"],),
        ).fetchall()]
        inc22, not22 = _extract_incidents_and_notifs(eng, model="ew_engine", scenario_id="V2-S22", seed=seed, eval_from_ts=iso_at(cat_r[27]["day"], "00:00:00"))
    finally:
        _close_engine(eng)
    gt22 = GroundTruthWindow("V2-S22", "raw_giao_dich", "LW09.raw.loai_giao_dich.psi", f"V2-S22-s{seed}",
                             "rare_cat_control", False, None, "reactive_anomalies", None, None, None, None)
    ev22 = [RawMeasurementEvent(
        event_id=f"ew_engine:V2-S22:s{seed}:{r['observed_for']}:PSI",
        model="ew_engine", scenario_id="V2-S22", template_id="V2-S22", seed=seed, group="Distribution drift",
        asset_id="raw_giao_dich", monitor_id="LW09.raw.loai_giao_dich.psi", occurrence_id=gt22.occurrence_id,
        anomaly_type="rare_cat_control", observed_for=r["observed_for"], timestamp=r["collected_at"],
        value=r["value"], score=_abs_score(r["score"]), status=r["status"], ground_truth_state="normal",
    ) for r in rows22]
    classify_events(ev22, gt22)
    _add(([summarize_scenario_from_events(
        model="ew_engine", scenario_id="V2-S22", template_id="V2-S22", seed=seed, group="Distribution drift",
        method_used="PSI", capability_class="Anomaly detection", gt=gt22, events=ev22,
        incidents=inc22, notifications=not22, notification_measured=True,
    )], ev22, len(ev22)))

    # 10. Schema drift (V2-S23 breaking, V2-S24 benign additive)
    base_sch = {"id": "bigint", "so_dinh_danh": "varchar(12)", "so_tien": "decimal(18,2)", "ma_tinh": "varchar(4)"}
    for sid, is_brk, sch2, prio, atype in (
        ("V2-S23", True, {"id": "bigint", "so_dinh_danh": "varchar(12)", "so_tien": "varchar(64)"}, "P1", "schema_breaking"),
        ("V2-S24", False, dict(base_sch, ghi_chu_bo_sung="varchar(255)"), None, "schema_additive"),
    ):
        eng = _new_engine()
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
        _add(([summarize_scenario_from_events(
            model="ew_engine", scenario_id=sid, template_id=sid, seed=seed, group="Schema drift",
            method_used="STATE_DIFF", capability_class="Validation", gt=gt_s, events=ev_s,
            incidents=incs, notifications=nots, notification_measured=True,
        )], ev_s, 0 if is_brk else 1))

    # 11. Pipeline performance (V2-S25 CUSUM runtime creep, V2-S26 job failure)
    s_rt = generate_ar1_seasonal_series(seed=seed + 115, n_days=68, base_level=55.0, noise_rel=0.05)
    d_st = 38
    br_rt = None
    rec25 = []
    for i, x in enumerate(s_rt):
        v = x["value"] + (3.8 * (i - d_st + 1) if i >= d_st else 0.0)
        if br_rt is None and i >= d_st and v >= 120.0:
            br_rt = i
        rec25.append({"day": x["day"], "timestamp": iso_at(x["day"], "04:40:00"), "value": v})
    br_rt = br_rt or 56
    gts25 = ["pre_anomaly" if i < d_st else "anomaly" for i in range(68)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S25", template_id="V2-S25", seed=seed, group="Pipeline performance",
        table="raw_giao_dich", column="", metric="job_runtime", segment_key="",
        monitor_id="LW05.raw.job_runtime_cusum", method_used="CUSUM", capability_class="Trend detection",
        records=rec25, gt_states=gts25, eval_start_idx=34, lo_fixed=0.0, hi_fixed=120.0,
        gt=GroundTruthWindow("V2-S25", "raw_giao_dich", "LW05.raw.job_runtime_cusum", f"V2-S25-s{seed}",
                             "runtime_creep", True, "P2", "gradual_drift",
                             rec25[d_st]["timestamp"], rec25[br_rt]["timestamp"],
                             rec25[br_rt]["timestamp"], rec25[-1]["timestamp"], intervention_min_lead_min=4320.0),
    ))

    d35 = make_dates("2026-07-15", 35)
    rec26 = [{"day": d, "timestamp": iso_at(d, "04:50:00"), "value": 0.0 if i == 31 else 1.0} for i, d in enumerate(d35)]
    gts26 = ["pre_anomaly" if i < 31 else ("anomaly" if i == 31 else "post_recovery") for i in range(35)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S26", template_id="V2-S26", seed=seed, group="Pipeline performance",
        table="raw_giao_dich", column="", metric="job_status", segment_key="",
        monitor_id="LP01.raw.job_status", method_used="RULE", capability_class="Validation",
        records=rec26, gt_states=gts26, eval_start_idx=29, lo_fixed=1.0, hi_fixed=1.0,
        gt=GroundTruthWindow("V2-S26", "raw_giao_dich", "LP01.raw.job_status", f"V2-S26-s{seed}",
                             "job_failed", True, "P1", "reactive_anomalies",
                             rec26[31]["timestamp"], rec26[31]["timestamp"], iso_at(d35[31], "05:00:00"), rec26[31]["timestamp"]),
    ))

    # 12. SLA prediction — ALL FIXED 240-min DEADLINE (V2-S27, V2-S28 [F-32 FIXED], V2-S29, V2-S38, V2-S39, V2-S40, V2-S48)
    _add(_eval_batch_eta_scenario(scenario_id="V2-S27", template_id="V2-S27", seed=seed, archetype="linear_late", priority="P1", use_ml_eta=False, notes="Linear slow batch"))
    _add(_eval_batch_eta_scenario(scenario_id="V2-S28", template_id="V2-S28", seed=seed, archetype="nonlinear_slow_tail", priority="P1", use_ml_eta=True, notes="F-32 fixed: pre-declared 240m SLA, slow-tail nonlinear batch"))
    _add(_eval_batch_eta_scenario(scenario_id="V2-S29", template_id="V2-S29", seed=seed, archetype="linear_ontime", priority=None, use_ml_eta=False, notes="On-time linear control"))
    _add(_eval_batch_eta_scenario(scenario_id="V2-S38", template_id="V2-S38", seed=seed, archetype="near_deadline", priority="P1", use_ml_eta=False, notes="Near-deadline fixed 240m SLA"))
    _add(_eval_batch_eta_scenario(scenario_id="V2-S39", template_id="V2-S39", seed=seed, archetype="nonlinear_slow_start_recover", priority=None, use_ml_eta=False, notes="Slow start then speed recovery (on-time)"))
    _add(_eval_batch_eta_scenario(scenario_id="V2-S40", template_id="V2-S40", seed=seed, archetype="mid_stall", priority="P1", use_ml_eta=False, notes="Mid-batch 90m stall"))
    _add(_eval_batch_eta_scenario(scenario_id="V2-S48", template_id="V2-S48", seed=seed, archetype="early_completion", priority=None, use_ml_eta=False, notes="Early completion control"))

    # 13. Storage capacity (V2-S30 linear, V2-S31 exponential)
    for sid, mode, start_b, gr, er in (
        ("V2-S30", "linear", 1.18e12, 1.8e10, 0.0),
        ("V2-S31", "exp", 0.95e12, 0.0, 0.025),
    ):
        st_s = generate_storage_series(seed=seed + (117 if mode == "linear" else 118), n_days=48 if mode == "linear" else 40,
                                       start_bytes=start_b, mode=mode, daily_growth=gr, exp_rate=er)
        br_i = next((i for i, x in enumerate(st_s) if x["value"] >= 2.0e12), len(st_s) - 1)
        recs = [{"day": x["day"], "timestamp": iso_at(x["day"], "06:00:00"), "value": x["value"]} for x in st_s]
        gts = ["anomaly"] * len(recs)
        _add(_run_univariate_engine_and_baselines(
            scenario_id=sid, template_id=sid, seed=seed, group="Storage capacity",
            table="raw_giao_dich", column="", metric="storage_bytes", segment_key="",
            monitor_id="LW11.raw.storage", method_used="DAYS_LEFT", capability_class="Predictive risk",
            records=recs, gt_states=gts, eval_start_idx=5, lo_fixed=0.0, hi_fixed=2.0e12,
            gt=GroundTruthWindow(sid, "raw_giao_dich", "LW11.raw.storage", f"{sid}-s{seed}",
                                 f"storage_{mode}", True, "P2", "storage_capacity",
                                 recs[0]["timestamp"], recs[br_i]["timestamp"],
                                 recs[br_i]["timestamp"], recs[-1]["timestamp"], intervention_min_lead_min=4320.0),
        ))

    # 14. Lineage propagation (V2-S32 3-hop cascade, V2-S33 clean unrelated log_truy_cap)
    eng = _new_engine()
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
    gt32 = GroundTruthWindow("V2-S32", "raw_giao_dich", "DQ03.raw.duplicate", f"V2-S32-s{seed}",
                             "lineage_cascade", True, "P1", "reactive_anomalies", ts32, ts32, None, ts32)
    ev32 = [RawMeasurementEvent(
        event_id=f"ew_engine:V2-S32:s{seed}:{d_cas}:DQ03",
        model="ew_engine", scenario_id="V2-S32", template_id="V2-S32", seed=seed, group="Lineage propagation",
        asset_id="raw_giao_dich", monitor_id="DQ03.raw.duplicate", occurrence_id=gt32.occurrence_id,
        anomaly_type="lineage_cascade", observed_for=d_cas, timestamp=rr32["collected_at"],
        value=rr32["value"], score=_abs_score(rr32["score"]), status=rr32["status"], ground_truth_state="anomaly",
    )]
    classify_events(ev32, gt32)
    _add(([summarize_scenario_from_events(
        model="ew_engine", scenario_id="V2-S32", template_id="V2-S32", seed=seed, group="Lineage propagation",
        method_used="RULE+LINEAGE", capability_class="Root cause analysis", gt=gt32, events=ev32,
        incidents=inc32, notifications=not32, notification_measured=True,
    )], ev32, 0))

    s_log = generate_ar1_seasonal_series(seed=seed + 119, n_days=40, base_level=4000.0, noise_rel=0.035)
    cum = 80000.0
    rec33 = []
    for x in s_log:
        cum += x["value"]
        rec33.append({"day": x["day"], "timestamp": iso_at(x["day"], "05:00:00"), "value": round(cum, 2)})
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S33", template_id="V2-S33", seed=seed, group="Lineage propagation",
        table="log_truy_cap", column="", metric="row_count", segment_key="",
        monitor_id="VO.log.row_count_delta", method_used="MAD", capability_class="Anomaly detection",
        records=rec33, gt_states=["normal"] * 40, eval_start_idx=34,
        gt=GroundTruthWindow("V2-S33", "log_truy_cap", "VO.log.row_count_delta", f"V2-S33-s{seed}",
                             "normal", False, None, "reactive_anomalies", None, None, None, None),
    ))

    # 15. Data reconciliation (V2-S34, V2-S35)
    r_rec = generate_rate_series(seed=seed + 120, n_days=40, base_rate=0.0012, noise_sd=0.0004)
    rec34 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:35:00"), "value": 0.032 if i == 37 else x["value"]} for i, x in enumerate(r_rec)]
    gts34 = ["pre_anomaly" if i < 37 else ("anomaly" if i == 37 else "post_recovery") for i in range(40)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S34", template_id="V2-S34", seed=seed, group="Data reconciliation",
        table="mart_bao_cao_ngay", column="so_tien", metric="recon_diff", segment_key="",
        monitor_id="DQ06.mart.recon_so_tien", method_used="RULE", capability_class="Validation",
        records=rec34, gt_states=gts34, eval_start_idx=34, lo_fixed=-0.005, hi_fixed=0.005,
        gt=GroundTruthWindow("V2-S34", "mart_bao_cao_ngay", "DQ06.mart.recon_so_tien", f"V2-S34-s{seed}",
                             "recon_mismatch", True, "P1", "reactive_anomalies",
                             rec34[37]["timestamp"], rec34[37]["timestamp"], None, rec34[37]["timestamp"]),
    ))

    rec35 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:35:00"), "value": min(x["value"], 0.003)} for x in r_rec]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S35", template_id="V2-S35", seed=seed, group="Data reconciliation",
        table="mart_bao_cao_ngay", column="so_tien", metric="recon_diff", segment_key="",
        monitor_id="DQ06.mart.recon_so_tien", method_used="RULE", capability_class="Validation",
        records=rec35, gt_states=["normal"] * 40, eval_start_idx=34, lo_fixed=-0.005, hi_fixed=0.005,
        gt=GroundTruthWindow("V2-S35", "mart_bao_cao_ngay", "DQ06.mart.recon_so_tien", f"V2-S35-s{seed}",
                             "normal", False, None, "reactive_anomalies", None, None, None, None),
    ))

    # V2-S36: P1 holiday outage (-65% on 2026-09-01 in holidays.csv) -> exposes holiday SKIP blind spot
    s_hol = generate_ar1_seasonal_series(seed=seed + 121, n_days=66, base_level=45000.0, noise_rel=0.03, start_date="2026-07-01")
    h_idx = next(i for i, x in enumerate(s_hol) if x["day"] == "2026-09-01")
    rec36 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"] * 0.35 if i == h_idx else x["value"]} for i, x in enumerate(s_hol[: h_idx + 1])]
    gts36 = ["pre_anomaly" if i < h_idx else "anomaly" for i in range(len(rec36))]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S36", template_id="V2-S36", seed=seed, group="Volume",
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        monitor_id="LW01.raw.rows_inserted", method_used="MAD", capability_class="Anomaly detection",
        records=rec36, gt_states=gts36, eval_start_idx=h_idx,
        gt=GroundTruthWindow("V2-S36", "raw_giao_dich", "LW01.raw.rows_inserted", f"V2-S36-s{seed}",
                             "holiday_p1_drop", True, "P1", "reactive_anomalies",
                             rec36[h_idx]["timestamp"], rec36[h_idx]["timestamp"], None, rec36[h_idx]["timestamp"]),
    ))

    # V2-S37: Boiling-frog gradual volume drift (-0.8%/day) on MAD-only rows_inserted
    s_frog = generate_ar1_seasonal_series(seed=seed + 122, n_days=85, base_level=45000.0, noise_rel=0.035)
    f_st = 42
    br_f = None
    rec37 = []
    for i, x in enumerate(s_frog):
        fac = (1.0 - 0.008) ** (i - f_st + 1) if i >= f_st else 1.0
        if br_f is None and fac <= 0.75:
            br_f = i
        rec37.append({"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"] * fac})
    br_f = br_f or 78
    gts37 = ["pre_anomaly" if i < f_st else "anomaly" for i in range(85)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S37", template_id="V2-S37", seed=seed, group="Volume",
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        monitor_id="LW01.raw.rows_inserted", method_used="MAD", capability_class="Anomaly detection",
        records=rec37, gt_states=gts37, eval_start_idx=38,
        gt=GroundTruthWindow("V2-S37", "raw_giao_dich", "LW01.raw.rows_inserted", f"V2-S37-s{seed}",
                             "volume_slow_drift", True, "P2", "gradual_drift",
                             rec37[f_st]["timestamp"], rec37[br_f]["timestamp"],
                             rec37[br_f]["timestamp"], rec37[-1]["timestamp"], intervention_min_lead_min=4320.0),
        notes="MAD detects drift reactively without forecasting breach ETA",
    ))

    # ------------------------------------------------------------------
    # EXTENDED V2 STRESS TEMPLATES (V2-S41 .. V2-S47)
    # ------------------------------------------------------------------
    # V2-S41: Clean 120-day long-horizon control (measures false alerts/day!)
    s_clean120 = generate_ar1_seasonal_series(seed=seed + 201, n_days=120, base_level=42000.0, noise_rel=0.035, start_date="2026-04-01")
    rec41 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"]} for x in s_clean120]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S41", template_id="V2-S41", seed=seed, group="Volume",
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        monitor_id="LW01.raw.rows_inserted", method_used="MAD", capability_class="Anomaly detection",
        records=rec41, gt_states=["normal"] * 120, eval_start_idx=35,
        gt=GroundTruthWindow("V2-S41", "raw_giao_dich", "LW01.raw.rows_inserted", f"V2-S41-s{seed}",
                             "long_clean_control", False, None, "reactive_anomalies", None, None, None, None),
    ))

    # V2-S42: Monthly + EOM (+35%) + EOQ (+55%) legitimate seasonal spikes (normal control!)
    s_eom = generate_ar1_seasonal_series(
        seed=seed + 202, n_days=105, base_level=40000.0, noise_rel=0.03,
        monthly_amp=0.06, eom_multiplier=1.35, eoq_multiplier=1.20, start_date="2026-04-01",
    )
    rec42 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"]} for x in s_eom]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S42", template_id="V2-S42", seed=seed, group="Volume",
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        monitor_id="LW01.raw.rows_inserted", method_used="MAD", capability_class="Anomaly detection",
        records=rec42, gt_states=["normal"] * 105, eval_start_idx=40,
        gt=GroundTruthWindow("V2-S42", "raw_giao_dich", "LW01.raw.rows_inserted", f"V2-S42-s{seed}",
                             "eom_eoq_seasonality", False, None, "reactive_anomalies", None, None, None, None),
        notes="Legitimate monthly/EOM/EOQ volume spikes (exposes weekly-only seasonality FP)",
    ))

    # V2-S43: Planned maintenance window (excluded=1 normal control)
    s_mnt = generate_ar1_seasonal_series(seed=seed + 203, n_days=48, base_level=44000.0, noise_rel=0.03)
    rec43 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"] * 0.25 if i == 42 else x["value"], "excluded": 1 if i == 42 else 0} for i, x in enumerate(s_mnt)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S43", template_id="V2-S43", seed=seed, group="Volume",
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        monitor_id="LW01.raw.rows_inserted", method_used="MAD", capability_class="Anomaly detection",
        records=rec43, gt_states=["normal"] * 48, eval_start_idx=38,
        gt=GroundTruthWindow("V2-S43", "raw_giao_dich", "LW01.raw.rows_inserted", f"V2-S43-s{seed}",
                             "planned_maintenance", False, None, "reactive_anomalies", None, None, None, None),
    ))

    # V2-S44: Partial failure (-20% moderate drop)
    s_part = generate_ar1_seasonal_series(seed=seed + 204, n_days=58, base_level=45000.0, noise_rel=0.035)
    rec44 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"] * 0.80 if i == 52 else x["value"]} for i, x in enumerate(s_part)]
    gts44 = ["pre_anomaly" if i < 52 else ("anomaly" if i == 52 else "post_recovery") for i in range(58)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S44", template_id="V2-S44", seed=seed, group="Volume",
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        monitor_id="LW01.raw.rows_inserted", method_used="MAD", capability_class="Anomaly detection",
        records=rec44, gt_states=gts44, eval_start_idx=48,
        gt=GroundTruthWindow("V2-S44", "raw_giao_dich", "LW01.raw.rows_inserted", f"V2-S44-s{seed}",
                             "partial_failure_20pct", True, "P2", "reactive_anomalies",
                             rec44[52]["timestamp"], rec44[52]["timestamp"], None, rec44[52]["timestamp"]),
    ))

    # V2-S45: Gradual NULL drift followed by clean recovery (post_recovery FP check!)
    r_drec = generate_rate_series(seed=seed + 205, n_days=66, base_rate=0.012, noise_sd=0.0014)
    rec45 = []
    gts45 = []
    for i, x in enumerate(r_drec):
        if 38 <= i <= 52:
            v = min(0.20, x["value"] + 0.0022 * (i - 37))
            gts45.append("anomaly")
        elif i < 38:
            v = x["value"]
            gts45.append("pre_anomaly")
        else:
            v = x["value"]  # fully recovered!
            gts45.append("post_recovery")
        rec45.append({"day": x["day"], "timestamp": iso_at(x["day"], "05:15:00"), "value": v, "denominator": float(x["denominator"])})
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S45", template_id="V2-S45", seed=seed, group="Completeness",
        table="raw_giao_dich", column="so_dinh_danh", metric="null_rate", segment_key="",
        monitor_id="LW07.raw.so_dinh_danh.null_cusum", method_used="CUSUM", capability_class="Trend detection",
        records=rec45, gt_states=gts45, eval_start_idx=34, lo_fixed=0.0, hi_fixed=0.05,
        gt=GroundTruthWindow("V2-S45", "raw_giao_dich", "LW07.raw.so_dinh_danh.null_cusum", f"V2-S45-s{seed}",
                             "drift_and_recovery", True, "P2", "gradual_drift",
                             rec45[38]["timestamp"], rec45[52]["timestamp"],
                             rec45[52]["timestamp"], rec45[52]["timestamp"], intervention_min_lead_min=4320.0),
        notes="Tests post-recovery persistence of CUSUM after source returns to normal",
    ))

    # V2-S46: Multiple simultaneous anomalies on same table & day (volume drop + NULL spike)
    s_sim_v = generate_ar1_seasonal_series(seed=seed + 206, n_days=45, base_level=45000.0, noise_rel=0.03)
    s_sim_n = generate_rate_series(seed=seed + 207, n_days=45, base_rate=0.012, noise_sd=0.0015)
    eng = _new_engine()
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
    gt46 = GroundTruthWindow("V2-S46", "raw_giao_dich", "*", f"V2-S46-s{seed}",
                             "multi_simultaneous", True, "P1", "reactive_anomalies", ts46, ts46, None, ts46)
    ev46 = [RawMeasurementEvent(
        event_id=f"ew_engine:V2-S46:s{seed}:{r['observed_for']}:{r['monitor_id']}",
        model="ew_engine", scenario_id="V2-S46", template_id="V2-S46", seed=seed, group="Completeness",
        asset_id="raw_giao_dich", monitor_id=r["monitor_id"], occurrence_id=gt46.occurrence_id,
        anomaly_type="multi_simultaneous", observed_for=r["observed_for"], timestamp=r["collected_at"],
        value=r["value"], score=_abs_score(r["score"]), status=r["status"],
        ground_truth_state="anomaly" if r["observed_for"] == s_sim_v[41]["day"] else ("pre_anomaly" if r["observed_for"] < s_sim_v[41]["day"] else "post_recovery"),
    ) for r in rows46]
    classify_events(ev46, gt46)
    _add(([summarize_scenario_from_events(
        model="ew_engine", scenario_id="V2-S46", template_id="V2-S46", seed=seed, group="Completeness",
        method_used="MAD+CORRELATION", capability_class="Anomaly detection", gt=gt46, events=ev46,
        incidents=inc46, notifications=not46, notification_measured=True,
        notes="2 simultaneous P1 failures on same table correlated into 1 incident",
    )], ev46, max(0, (len(ev46) // 2) - 1)))

    # V2-S47: Train-to-test distribution regime shift (+25% permanent growth shift in test, normal control)
    s_reg = generate_ar1_seasonal_series(seed=seed + 208, n_days=65, base_level=35000.0, noise_rel=0.035)
    rec47 = [{"day": x["day"], "timestamp": iso_at(x["day"], "05:05:00"), "value": x["value"] * (1.25 if i >= 45 else 1.0)} for i, x in enumerate(s_reg)]
    _add(_run_univariate_engine_and_baselines(
        scenario_id="V2-S47", template_id="V2-S47", seed=seed, group="Volume",
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        monitor_id="LW01.raw.rows_inserted", method_used="MAD", capability_class="Anomaly detection",
        records=rec47, gt_states=["normal"] * 65, eval_start_idx=45,
        gt=GroundTruthWindow("V2-S47", "raw_giao_dich", "LW01.raw.rows_inserted", f"V2-S47-s{seed}",
                             "train_test_regime_shift", False, None, "reactive_anomalies", None, None, None, None),
        notes="Permanent +25% business growth regime shift between train and test without baseline reset",
    ))

    return summaries, events, clean_days_total
