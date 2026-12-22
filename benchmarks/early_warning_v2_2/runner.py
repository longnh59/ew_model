"""SP-M02.1 Benchmark v2.2 Runner — Real-Engine Parity, Fair ETA, F-51/F-52 & Sealed Holdout.

Freezes benchmarks/early_warning/ (v1), early_warning_v2/ (v2), and early_warning_v2_1/ (v2.1).
Every batch run executes through real dq_ew.engine.Engine (refresh_ml=False) with full 6-layer
operational accounting and raw-event logging for independent recomputation.
"""
from __future__ import annotations

import csv
import gzip
import json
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

import engine as dq_engine  # noqa: E402
import eta_strategy  # noqa: E402

from benchmarks.early_warning_v2.generators import (  # noqa: E402
    SEEDS_30,
    generate_fixed_sla_batch,
    generate_fixed_sla_batch_dataset,
)
from benchmarks.early_warning_v2_2.holdout_generator import (  # noqa: E402
    SEALED_HOLDOUT_SEEDS,
    UNSEEN_HOLDOUT_REGIMES,
    build_holdout_manifest,
    generate_unseen_holdout_batch,
)
from benchmarks.early_warning_v2_2.metrics_v2_2 import (  # noqa: E402
    compute_binary_confusion,
    compute_f51_operator_day_false_notifications,
    compute_regression_metrics_with_medae,
    compute_six_layer_metrics,
    percentile_nearest,
)

SEEDS_60: tuple[int, ...] = tuple(range(101, 131)) + tuple(range(201, 231))
VALIDATION_SEEDS_30: tuple[int, ...] = tuple(range(101, 131))
EXTENDED_OBSERVED_SEEDS_30: tuple[int, ...] = tuple(range(201, 231))

SEVEN_ARCHETYPES: tuple[str, ...] = (
    "linear_late",
    "nonlinear_slow_tail",
    "linear_ontime",
    "near_deadline",
    "nonlinear_slow_start_recover",
    "mid_stall",
    "early_completion",
)

# Mixed causal historical schedule (NEVER conditioned on test batch archetype!)
MIXED_HISTORY_SCHEDULE: tuple[str, ...] = (
    "linear_ontime",
    "linear_late",
    "early_completion",
    "nonlinear_slow_start_recover",
    "linear_ontime",
    "nonlinear_slow_tail",
    "near_deadline",
    "linear_ontime",
)

ETA_HORIZONS_MIN: tuple[int, ...] = (120, 90, 60, 30, 15)
ETA_STRATEGIES: tuple[str, ...] = (
    "linear_eta",
    "smoothed_eta",
    "robust_rolling_median_eta",
    "stall_detector",
    "ml_eta",
    "hybrid_eta",
)

# Ablation configurations required by Agent 6 (+ B3_shadow to prove shadow default safety)
ABLATION_V2_2: dict[str, dict[str, Any]] = {
    "A0": {
        "flags": {
            "holiday_calendar_safety": False,
            "hybrid_eta_stall": False,
            "calendar_aware_seasonality": False,
            "cusum_recovery_and_regime": False,
            "schema_contract_classification": False,
            "eta_classification_fix": False,
            "engine_parity_contract": False,
            "recovery_aware_eta": False,
            "historical_profile_eta": False,
        },
        "eta_cfg": {},
        "seed_causal_history": False,
    },
    "A6": {
        "flags": {
            "holiday_calendar_safety": True,
            "hybrid_eta_stall": True,
            "calendar_aware_seasonality": True,
            "cusum_recovery_and_regime": True,
            "schema_contract_classification": True,
            "eta_classification_fix": False,
            "engine_parity_contract": False,
            "recovery_aware_eta": False,
            "historical_profile_eta": False,
        },
        "eta_cfg": {},
        "seed_causal_history": False,
    },
    "B1": {
        "flags": {
            "holiday_calendar_safety": True,
            "hybrid_eta_stall": True,
            "calendar_aware_seasonality": True,
            "cusum_recovery_and_regime": True,
            "schema_contract_classification": True,
            "eta_classification_fix": True,
            "engine_parity_contract": False,
            "recovery_aware_eta": False,
            "historical_profile_eta": False,
        },
        "eta_cfg": {},
        "seed_causal_history": False,
    },
    "B2": {
        "flags": {
            "holiday_calendar_safety": True,
            "hybrid_eta_stall": True,
            "calendar_aware_seasonality": True,
            "cusum_recovery_and_regime": True,
            "schema_contract_classification": True,
            "eta_classification_fix": True,
            "engine_parity_contract": True,
            "recovery_aware_eta": False,
            "historical_profile_eta": False,
        },
        "eta_cfg": {},
        "seed_causal_history": False,
    },
    "B3_shadow": {
        "flags": {
            "holiday_calendar_safety": True,
            "hybrid_eta_stall": True,
            "calendar_aware_seasonality": True,
            "cusum_recovery_and_regime": True,
            "schema_contract_classification": True,
            "eta_classification_fix": True,
            "engine_parity_contract": True,
            "recovery_aware_eta": True,
            "historical_profile_eta": False,
        },
        "eta_cfg": {"recovery_policy_mode": "shadow"},
        "seed_causal_history": False,
    },
    "B3": {
        "flags": {
            "holiday_calendar_safety": True,
            "hybrid_eta_stall": True,
            "calendar_aware_seasonality": True,
            "cusum_recovery_and_regime": True,
            "schema_contract_classification": True,
            "eta_classification_fix": True,
            "engine_parity_contract": True,
            "recovery_aware_eta": True,
            "historical_profile_eta": False,
        },
        "eta_cfg": {"recovery_policy_mode": "risk_monitor"},
        "seed_causal_history": False,
    },
    "B4": {
        "flags": {
            "holiday_calendar_safety": True,
            "hybrid_eta_stall": True,
            "calendar_aware_seasonality": True,
            "cusum_recovery_and_regime": True,
            "schema_contract_classification": True,
            "eta_classification_fix": True,
            "engine_parity_contract": True,
            "recovery_aware_eta": False,
            "historical_profile_eta": True,
        },
        "eta_cfg": {},
        "seed_causal_history": True,
    },
    "B5": {
        "flags": {
            "holiday_calendar_safety": True,
            "hybrid_eta_stall": True,
            "calendar_aware_seasonality": True,
            "cusum_recovery_and_regime": True,
            "schema_contract_classification": True,
            "eta_classification_fix": True,
            "engine_parity_contract": True,
            "recovery_aware_eta": True,
            "historical_profile_eta": True,
        },
        "eta_cfg": {"recovery_policy_mode": "risk_monitor"},
        "seed_causal_history": True,
    },
}


def _ingest_mixed_causal_history(eng: dq_engine.Engine, *, seed: int, before_date: str = "2026-07-24") -> None:
    """Ingest 8 mixed completed historical batches strictly BEFORE before_date (zero archetype matching!)."""
    hist_ds = generate_fixed_sla_batch_dataset(
        seed=seed + 7700,
        n_batches=len(MIXED_HISTORY_SCHEDULE),
        archetype_schedule=list(MIXED_HISTORY_SCHEDULE),
        fixed_sla_minutes=240.0,
        start_date="2026-07-10",
    )
    for b in hist_ds:
        run_d = b.get("batch_date") or str(b["deadline_iso"])[:10]
        obs_d = (datetime.fromisoformat(run_d) - __import__("datetime").timedelta(days=1)).date().isoformat()
        if obs_d >= before_date:
            continue
        cps = b["checkpoints"]
        for idx, cp in enumerate(cps):
            is_last = idx == len(cps) - 1
            eng.ingest({
                "table_name": "raw_giao_dich",
                "column_name": "",
                "metric": "load_progress",
                "segment_key": "",
                "observed_for": obs_d,
                "collected_at": cp["collected_at"],
                "value": cp["loaded"],
                "payload": {
                    "rate": cp["rate_per_s"],
                    "expected_total": cp["total"],
                    "batch_started_at": f"{run_d}T01:00:00+07:00",
                    "completed": is_last,
                },
            })


def run_single_batch_through_real_engine(
    *,
    config_id: str,
    spec: dict[str, Any],
    batch: dict[str, Any],
    archetype_or_regime: str,
    seed: int,
    expected_total_multiplier: float = 1.0,
    split_tag: str = "observed",
) -> dict[str, Any]:
    """Run one batch strictly through real dq_ew.engine.Engine (refresh_ml=False) and audit all 6 layers."""
    run_date = batch.get("batch_date") or str(batch["deadline_iso"])[:10]
    obs_date = (datetime.fromisoformat(run_date) - __import__("datetime").timedelta(days=1)).date().isoformat()
    deadline_iso = batch["deadline_iso"]
    deadline_dt = datetime.fromisoformat(deadline_iso)
    fixed_sla_min = float(batch.get("fixed_sla_minutes") or 240.0)
    batch_started_at = batch.get("batch_started_at") or f"{run_date}T01:00:00+07:00"

    eval_cps = [cp for cp in batch["checkpoints"][:-1] if float(cp["elapsed_min"]) < fixed_sla_min]
    if not eval_cps:
        eval_cps = batch["checkpoints"][:1]

    eng = dq_engine.Engine(
        db=":memory:",
        cfg_dir=DQ_EW_DIR,
        feature_flags=spec["flags"],
        eta_cfg_overrides=spec["eta_cfg"],
    )
    try:
        if spec.get("seed_causal_history"):
            _ingest_mixed_causal_history(eng, seed=seed, before_date=obs_date)
            # Mark history points evaluated so they NEVER open test incidents, only populate causal history!
            eng.con.execute("UPDATE metric_point SET evaluated=1 WHERE observed_for<?", (obs_date,))

        for cp in eval_cps:
            rep_total = float(cp["total"]) * expected_total_multiplier
            eng.ingest({
                "table_name": "raw_giao_dich",
                "column_name": "",
                "metric": "load_progress",
                "segment_key": "",
                "observed_for": obs_date,
                "collected_at": cp["collected_at"],
                "value": cp["loaded"],
                "payload": {
                    "rate": cp["rate_per_s"],
                    "expected_total": round(rep_total, 2),
                    "batch_started_at": batch_started_at,
                },
            })

        eng.replay(now=f"{run_date}T12:00:00+07:00", refresh_ml=False)

        res_rows = [
            dict(r)
            for r in eng.con.execute(
                "SELECT collected_at, status, score, detail, incident_id FROM result "
                "WHERE monitor_id='LW04.raw.eta' AND observed_for=? ORDER BY collected_at, rowid",
                (obs_date,),
            ).fetchall()
        ]
        inc_rows = [
            dict(r)
            for r in eng.con.execute(
                "SELECT id, priority, opened_at, first_anomaly_at FROM incident ORDER BY id"
            ).fetchall()
        ]
        not_rows = [
            dict(r)
            for r in eng.con.execute(
                "SELECT * FROM notification ORDER BY rowid"
            ).fetchall()
        ]

        # Parity check for B2..B5: compare shared contract directly against real Engine result statuses!
        parity_divergences = 0
        model_predicted_breach = False
        if spec["flags"].get("engine_parity_contract"):
            hist_b = (
                eng._historical_completed_batches(
                    "raw_giao_dich", "load_progress", obs_date, eval_cps[0]["collected_at"],
                    deadline_hm="05:00", deadline_day_offset=1,
                    default_batch_start_hm=str(eng.d.get("spm02_1_eta", {}).get("default_batch_start_hm", "01:00")),
                )
                if spec["flags"].get("historical_profile_eta")
                else None
            )
            seen_rows = []
            for idx, cp in enumerate(eval_cps):
                rep_total = float(cp["total"]) * expected_total_multiplier
                seen_rows.append({
                    "collected_at": cp["collected_at"],
                    "value": cp["loaded"],
                    "payload_dict": {
                        "rate": cp["rate_per_s"],
                        "expected_total": round(rep_total, 2),
                        "batch_started_at": batch_started_at,
                    },
                })
                dec = eta_strategy.evaluate_eta_decision(
                    seen_rows,
                    observed_for=obs_date,
                    deadline_hm="05:00",
                    deadline_day_offset=1,
                    expected_total=round(rep_total, 2),
                    strategy="hybrid_eta",
                    historical_batches=hist_b,
                    hybrid_cfg=eng.d.get("hybrid_eta"),
                    parity_cfg=eng.d.get("spm02_1_eta"),
                    consecutive_n=2,
                    recovery_aware=bool(spec["flags"].get("recovery_aware_eta")),
                )
                if dec["model_prediction"].get("breach_predicted"):
                    model_predicted_breach = True
                if idx < len(res_rows):
                    if res_rows[idx]["status"] != dec["status"] or res_rows[idx]["collected_at"] != cp["collected_at"]:
                        parity_divergences += 1
        else:
            # For A0/A6/B1, model prediction breach == any WARN or FAIL emitted at checkpoint level
            model_predicted_breach = any(r["status"] in ("WARN", "FAIL") for r in res_rows)
    finally:
        eng.con.close()

    warn_cnt = sum(1 for r in res_rows if r["status"] == "WARN")
    fail_cnt = sum(1 for r in res_rows if r["status"] == "FAIL")
    rm_cnt = sum(1 for r in res_rows if r["status"] == "RISK_MONITOR")
    unavail_cnt = sum(1 for r in res_rows if r["status"] in ("UNAVAILABLE", "SKIP"))

    detection_pos = (warn_cnt + fail_cnt) > 0
    incident_created = len(inc_rows) > 0
    notif_created = len(not_rows) > 0
    p1_notifs = sum(1 for n in not_rows if n["priority"] == "P1")
    # Offline deterministic delivery: every created P1/P2 notification succeeds in Engine SQLite outbox
    notif_delivered = notif_created

    lead_time_min: float | None = None
    intervention_rem_min: float | None = None
    if incident_created and bool(batch["breached_sla"]):
        op_dt = datetime.fromisoformat(inc_rows[0]["opened_at"])
        lt = (deadline_dt - op_dt).total_seconds() / 60.0
        lead_time_min = round(lt, 2)
        intervention_rem_min = round(max(0.0, lt), 2)

    return {
        "config_id": config_id,
        "split": split_tag,
        "archetype": archetype_or_regime,
        "seed": seed,
        "batch_id": batch["batch_id"],
        "actual_finish_min": float(batch["actual_finish_min"]),
        "actual_breach": bool(batch["breached_sla"]),
        "n_checkpoints": len(res_rows),
        "warn_count": warn_cnt,
        "fail_count": fail_cnt,
        "risk_monitor_count": rm_cnt,
        "unavailable_count": unavail_cnt,
        "incident_count": len(inc_rows),
        "p1_notification_count": p1_notifs,
        "model_predicted_breach": model_predicted_breach,
        "detection_emitted_positive": detection_pos,
        "policy_promoted_incident": incident_created,
        "incident_created": incident_created,
        "notification_created": notif_created,
        "notification_delivered": notif_delivered,
        "lead_time_min": lead_time_min,
        "intervention_remaining_min": intervention_rem_min,
        "parity_divergences": parity_divergences,
        "first_incident_at": inc_rows[0]["opened_at"] if inc_rows else None,
        "checkpoint_statuses": [(r["collected_at"][11:16], r["status"]) for r in res_rows],
    }


def summarize_engine_runs(
    config_id: str,
    records: list[dict[str, Any]],
    *,
    cpu_time_sec: float,
    peak_memory_kb: float,
) -> dict[str, Any]:
    """Summarize all 14 Agent 6 metrics directly from raw batch records."""
    layers = compute_six_layer_metrics(records)
    op = layers["layer_4_incident_creation"]
    lead_vals = [float(r["lead_time_min"]) for r in records if r["lead_time_min"] is not None]
    interv_vals = [float(r["intervention_remaining_min"]) for r in records if r["intervention_remaining_min"] is not None]
    total_cps = sum(int(r["n_checkpoints"]) for r in records)
    unavail_cps = sum(int(r["unavailable_count"]) for r in records)

    by_arch: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        by_arch[r["archetype"]].append(r)

    arch_summary = {}
    for arch, arows in sorted(by_arch.items()):
        al = compute_six_layer_metrics(arows)["layer_4_incident_creation"]
        al_lt = [float(r["lead_time_min"]) for r in arows if r["lead_time_min"] is not None]
        arch_summary[arch] = {
            "n_batches": len(arows),
            "actual_late": sum(1 for r in arows if r["actual_breach"]),
            "incidents": sum(int(r["incident_count"]) for r in arows),
            "p1_notifications": sum(int(r["p1_notification_count"]) for r in arows),
            "risk_monitor_checkpoints": sum(int(r["risk_monitor_count"]) for r in arows),
            "operational_confusion": al,
            "lead_time_p50_min": percentile_nearest(al_lt, 50.0),
        }

    return {
        "config_id": config_id,
        "n_batches": len(records),
        "actual_late_batches": sum(1 for r in records if r["actual_breach"]),
        "predicted_late_batches_model_layer": sum(1 for r in records if r["model_predicted_breach"]),
        "warn_checkpoints": sum(int(r["warn_count"]) for r in records),
        "fail_checkpoints": sum(int(r["fail_count"]) for r in records),
        "risk_monitor_checkpoints": sum(int(r["risk_monitor_count"]) for r in records),
        "unavailable_checkpoints": unavail_cps,
        "incident_count": sum(int(r["incident_count"]) for r in records),
        "p1_notification_count": sum(int(r["p1_notification_count"]) for r in records),
        "layers": layers,
        "p1_missed_rate_operational": op["missed_rate"],
        "precision_operational": op["precision"],
        "recall_operational": op["recall"],
        "f1_operational": op["f1_score"],
        "false_alarm_rate_operational": op["false_alarm_rate"],
        "lead_time_min": {
            "n": len(lead_vals),
            "p10": percentile_nearest(lead_vals, 10.0),
            "p50": percentile_nearest(lead_vals, 50.0),
            "p90": percentile_nearest(lead_vals, 90.0),
            "mean": round(st.fmean(lead_vals), 2) if lead_vals else None,
        },
        "intervention_remaining_min": {
            "n": len(interv_vals),
            "p10": percentile_nearest(interv_vals, 10.0),
            "p50": percentile_nearest(interv_vals, 50.0),
            "p90": percentile_nearest(interv_vals, 90.0),
        },
        "insufficient_data_rate": round(unavail_cps / max(total_cps, 1), 5),
        "cpu_time_sec": round(cpu_time_sec, 3),
        "peak_memory_kb": round(peak_memory_kb, 1),
        "benchmark_vs_engine_divergences": sum(int(r["parity_divergences"]) for r in records),
        "by_archetype": arch_summary,
    }


def run_f48_fair_five_horizon_comparison(seeds: tuple[int, ...] = SEEDS_30) -> dict[str, Any]:
    """Agent 2 (F-48): Independent fair comparison across all 6 strategies & 5 horizons with MAE/RMSE/MedAE."""
    fixed_sla_min = 240.0
    out: dict[str, Any] = {}
    for h in ETA_HORIZONS_MIN:
        obs_target = fixed_sla_min - float(h)
        by_strat: dict[str, list[dict[str, Any]]] = {s: [] for s in ETA_STRATEGIES}
        for seed in seeds:
            batches = generate_fixed_sla_batch_dataset(
                seed=seed + 3000, n_batches=34, fixed_sla_minutes=fixed_sla_min, start_date="2026-07-01"
            )
            train_b, test_b = batches[:20], batches[20:]
            ml_gate = eta_strategy.fit_oos_gated_ml_eta(train_b, fixed_sla_min=fixed_sla_min, min_batches=12)
            # Also fit base ML model for independent ml_eta comparison
            import ml_layer
            samples = [
                {
                    "batch_id": b["batch_id"],
                    "elapsed_min": cp["elapsed_min"],
                    "progress_pct": cp["loaded"] / max(cp["total"], 1.0),
                    "remaining_rows": max(0.0, cp["total"] - cp["loaded"]),
                    "rate_per_s": cp["rate_per_s"],
                    "is_weekend": cp["is_weekend"],
                    "actual_remaining_min": cp["actual_remaining_min"],
                }
                for b in train_b
                for cp in b["checkpoints"][:-1]
                if cp["rate_per_s"] > 0
            ]
            raw_ml = ml_layer.MLEtaPredictor(min_batches=10).fit(samples)

            for b in test_b:
                cps = [cp for cp in b["checkpoints"][:-1] if cp["elapsed_min"] <= obs_target]
                if not cps:
                    continue
                actual_rem = float(cps[-1]["actual_remaining_min"])
                actual_breach = 1 if b["actual_finish_min"] > fixed_sla_min else 0
                for strat in ETA_STRATEGIES:
                    mdl = raw_ml if strat == "ml_eta" else (ml_gate["model"] if ml_gate["active"] else None)
                    pred = eta_strategy.predict_eta_strategy(
                        cps,
                        expected_total=float(cps[-1]["total"]),
                        fixed_sla_min=fixed_sla_min,
                        strategy=strat,
                        historical_batches=train_b,
                        ml_model=mdl,
                    )
                    by_strat[strat].append({
                        "archetype": b["archetype"],
                        "actual_rem": actual_rem,
                        "pred_rem": pred["eta_remaining_min"],
                        "available": bool(pred["available"]),
                        "actual_breach": actual_breach,
                        "breach_pred": pred["breach_predicted"],
                    })

        h_out: dict[str, Any] = {}
        for strat in ETA_STRATEGIES:
            rows = by_strat[strat]
            avail = [r for r in rows if r["available"] and r["pred_rem"] is not None]
            reg = compute_regression_metrics_with_medae(
                [r["actual_rem"] for r in avail], [r["pred_rem"] for r in avail]
            )
            tp = sum(1 for r in rows if r["actual_breach"] == 1 and r["breach_pred"] is True)
            fp = sum(1 for r in rows if r["actual_breach"] == 0 and r["breach_pred"] is True)
            tn = sum(1 for r in rows if r["actual_breach"] == 0 and r["breach_pred"] is False)
            fn = sum(1 for r in rows if r["actual_breach"] == 1 and r["breach_pred"] is False)
            unk = sum(1 for r in rows if r["breach_pred"] is None)
            h_out[strat] = {
                "n_batches": len(rows),
                "availability_rate": round(len(avail) / max(len(rows), 1), 4),
                "unavailable_breach_decisions": unk,
                "regression": reg,
                "classification": compute_binary_confusion(tp, fp, tn, fn),
            }
        out[f"{h}m_before_sla"] = h_out
    return out


def run_f51_operator_day_audit(ablation_raw_by_cfg: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """F-51: Compute false notifications per distinct active (operator_id, shift_date) + 6 subcategories."""
    # Explicit deterministic on-call shift roster (3 operators covering 60 active batch dates, 1-2 on shift/day)
    operators = ("op_an", "op_binh", "op_chi")
    roster: list[dict[str, str]] = []
    for idx, seed in enumerate(SEEDS_60):
        day_str = (datetime(2026, 7, 1) + __import__("datetime").timedelta(days=idx)).date().isoformat()
        primary = operators[idx % len(operators)]
        roster.append({"operator_id": primary, "shift_date": day_str})
        if idx % 3 == 0:  # secondary on-call every 3rd day -> 80 distinct active (operator, date) pairs!
            secondary = operators[(idx + 1) % len(operators)]
            roster.append({"operator_id": secondary, "shift_date": day_str})

    out = {}
    for cid in ("A0", "A6", "B2", "B3", "B5"):
        recs = ablation_raw_by_cfg[cid]
        notif_events: list[dict[str, Any]] = []
        for r in recs:
            s_idx = SEEDS_60.index(int(r["seed"]))
            day_str = (datetime(2026, 7, 1) + __import__("datetime").timedelta(days=s_idx)).date().isoformat()
            op_id = operators[s_idx % len(operators)]
            n_p1 = int(r["p1_notification_count"])
            for k in range(n_p1):
                is_false = not bool(r["actual_breach"])
                cat = "normal_day"
                if is_false:
                    if k > 0:
                        cat = "multi_notification_incident"
                    elif r["archetype"] == "nonlinear_slow_start_recover":
                        cat = "pre_anomaly"
                    elif r["archetype"] == "mid_stall":
                        cat = "post_recovery"
                    else:
                        cat = "normal_day"
                notif_events.append({
                    "operator_id": op_id,
                    "shift_date": day_str,
                    "batch_id": r["batch_id"],
                    "is_false_notification": is_false,
                    "false_category": cat if is_false else None,
                })
        out[cid] = compute_f51_operator_day_false_notifications(notif_events, roster)
    return out


def run_expected_total_perturbation_audit(seeds: tuple[int, ...] = tuple(range(101, 116))) -> dict[str, Any]:
    """Agent 4: Systematically test expected_total error +/-5%, +/-10%, +/-20% on real Engine (B5)."""
    spec_b5 = ABLATION_V2_2["B5"]
    out = {}
    for err in (-0.20, -0.10, -0.05, 0.0, 0.05, 0.10, 0.20):
        recs = []
        for arch in SEVEN_ARCHETYPES:
            off = zlib.crc32(arch.encode("utf-8")) % 997
            for seed in seeds:
                tb = generate_fixed_sla_batch(
                    seed=seed * 31 + off, batch_date="2026-07-25", archetype=arch,
                    fixed_sla_minutes=240.0, step_min=30.0,
                )
                recs.append(
                    run_single_batch_through_real_engine(
                        config_id="B5", spec=spec_b5, batch=tb, archetype_or_regime=arch,
                        seed=seed, expected_total_multiplier=1.0 + err, split_tag=f"err_{err:+.0%}",
                    )
                )
        op = compute_six_layer_metrics(recs)["layer_4_incident_creation"]
        out[f"{err:+.0%}"] = {
            "n_batches": len(recs),
            "operational_confusion": op,
            "p1_missed_rate": op["missed_rate"],
            "false_alarm_rate": op["false_alarm_rate"],
        }
    return out


def run_benchmark_v2_2(
    *,
    observed_seeds: tuple[int, ...] = SEEDS_60,
    holdout_seeds: tuple[int, ...] = SEALED_HOLDOUT_SEEDS,
    write_outputs: bool = True,
    verbose: bool = False,
) -> dict[str, Any]:
    """Execute complete Benchmark v2.2 (Observed 420-run real-Engine ablation + F-48 + F-51 + Sealed Holdout)."""
    manifest = build_holdout_manifest()
    ablation_summary: dict[str, Any] = {}
    ablation_raw_by_cfg: dict[str, list[dict[str, Any]]] = {}
    all_raw_records: list[dict[str, Any]] = []

    # Pre-generate observed batches deterministically once (identical input across A0..B5!)
    observed_batches: list[tuple[str, int, dict[str, Any]]] = []
    for arch in SEVEN_ARCHETYPES:
        off = zlib.crc32(arch.encode("utf-8")) % 997
        for seed in observed_seeds:
            tb = generate_fixed_sla_batch(
                seed=seed * 31 + off, batch_date="2026-07-25", archetype=arch,
                fixed_sla_minutes=240.0, step_min=30.0,
            )
            observed_batches.append((arch, seed, tb))

    for cid, spec in ABLATION_V2_2.items():
        # Measure peak memory on 1 representative seed across all 7 archetypes without distorting CPU time
        tracemalloc.start()
        for arch, seed, tb in observed_batches:
            if seed == observed_seeds[0]:
                run_single_batch_through_real_engine(
                    config_id=cid, spec=spec, batch=tb, archetype_or_regime=arch, seed=seed, split_tag="observed"
                )
        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        t0 = time.perf_counter()
        recs = [
            run_single_batch_through_real_engine(
                config_id=cid, spec=spec, batch=tb, archetype_or_regime=arch, seed=seed, split_tag="observed"
            )
            for arch, seed, tb in observed_batches
        ]
        cpu_s = time.perf_counter() - t0
        ablation_raw_by_cfg[cid] = recs
        all_raw_records.extend(recs)
        ablation_summary[cid] = summarize_engine_runs(
            cid, recs, cpu_time_sec=cpu_s, peak_memory_kb=peak_bytes / 1024.0
        )
        if verbose:
            op = ablation_summary[cid]["layers"]["layer_4_incident_creation"]
            print(
                f"[v2.2] {cid:10s} (n={len(recs)}): TP={op['tp']:3d} FP={op['fp']:2d} TN={op['tn']:3d} FN={op['fn']:2d} "
                f"Prec={op['precision']:.4f} Rec={op['recall']:.4f} P1Miss={op['missed_rate']:.4f} "
                f"Div={ablation_summary[cid]['benchmark_vs_engine_divergences']} CPU={cpu_s:.2f}s",
                flush=True,
            )

    # Fair 5-horizon ETA strategy matrix (F-48)
    f48_matrix = run_f48_fair_five_horizon_comparison(seeds=SEEDS_30)

    # F-51 Operator-day false notification audit (only when full SEEDS_60 available)
    f51_audit = run_f51_operator_day_audit(ablation_raw_by_cfg) if observed_seeds == SEEDS_60 else {}

    # Agent 4 expected_total +/-5/10/20% perturbation audit
    perturbation_audit = run_expected_total_perturbation_audit(
        seeds=observed_seeds[: min(15, len(observed_seeds))]
    )

    # Agent 5 Sealed Holdout (501..530, 10 unseen regimes x 30 seeds = 300 unseen batches!)
    holdout_batches: list[tuple[str, int, dict[str, Any]]] = []
    for reg in UNSEEN_HOLDOUT_REGIMES:
        off = zlib.crc32(reg.encode("utf-8")) % 997
        for seed in holdout_seeds:
            hb = generate_unseen_holdout_batch(
                seed=seed * 37 + off, regime=reg, batch_date="2026-09-10",
                fixed_sla_minutes=240.0, step_min=30.0,
            )
            holdout_batches.append((reg, seed, hb))

    holdout_results: dict[str, Any] = {}
    for cid in ("A0", "A6", "B2", "B3_shadow", "B3", "B5"):
        spec = ABLATION_V2_2[cid]
        t0 = time.perf_counter()
        hrecs = [
            run_single_batch_through_real_engine(
                config_id=cid, spec=spec, batch=hb, archetype_or_regime=reg, seed=seed, split_tag="sealed_holdout"
            )
            for reg, seed, hb in holdout_batches
        ]
        cpu_s = time.perf_counter() - t0
        all_raw_records.extend(hrecs)
        holdout_results[cid] = summarize_engine_runs(cid, hrecs, cpu_time_sec=cpu_s, peak_memory_kb=0.0)
        if verbose:
            op = holdout_results[cid]["layers"]["layer_4_incident_creation"]
            print(
                f"[v2.2 HOLDOUT] {cid:10s} (n={len(hrecs)}): TP={op['tp']:3d} FP={op['fp']:2d} TN={op['tn']:3d} FN={op['fn']:2d} "
                f"Prec={op['precision']:.4f} Rec={op['recall']:.4f} P1Miss={op['missed_rate']:.4f}",
                flush=True,
            )

    # Honest R&D target check on B5
    a6_ss_fp = ablation_summary["A6"]["by_archetype"]["nonlinear_slow_start_recover"]["p1_notifications"]
    b5_ss_fp = ablation_summary["B5"]["by_archetype"]["nonlinear_slow_start_recover"]["p1_notifications"]
    ss_reduction = round((a6_ss_fp - b5_ss_fp) / max(a6_ss_fp, 1), 4)
    a6_tail_rec = ablation_summary["A6"]["by_archetype"]["nonlinear_slow_tail"]["operational_confusion"]["recall"]
    b5_tail_rec = ablation_summary["B5"]["by_archetype"]["nonlinear_slow_tail"]["operational_confusion"]["recall"]
    rd_targets = {
        "zero_benchmark_engine_divergence_B2_to_B5": {
            "target": 0,
            "actual": sum(ablation_summary[c]["benchmark_vs_engine_divergences"] for c in ("B2", "B3", "B4", "B5")),
            "met": all(ablation_summary[c]["benchmark_vs_engine_divergences"] == 0 for c in ("B2", "B3", "B4", "B5")),
        },
        "p1_missed_rate_le_02_observed_B5": {
            "target": 0.02,
            "actual": ablation_summary["B5"]["p1_missed_rate_operational"],
            "met": ablation_summary["B5"]["p1_missed_rate_operational"] <= 0.02,
        },
        "p1_missed_rate_le_02_sealed_holdout_B5": {
            "target": 0.02,
            "actual": holdout_results["B5"]["p1_missed_rate_operational"],
            "met": holdout_results["B5"]["p1_missed_rate_operational"] <= 0.02,
        },
        "slow_start_recovery_p1_fp_reduction_ge_50pct": {
            "target": 0.50,
            "actual": ss_reduction,
            "met": ss_reduction >= 0.50,
        },
        "slow_tail_recall_no_regression": {
            "target": a6_tail_rec,
            "actual": b5_tail_rec,
            "met": b5_tail_rec >= a6_tail_rec,
        },
    }

    payload = {
        "benchmark_version": "SP-M02.1-v2.2",
        "observed_seeds_count": len(observed_seeds),
        "holdout_manifest": manifest,
        "ablation_real_engine_observed": ablation_summary,
        "f48_fair_five_horizon_eta": f48_matrix,
        "f51_operator_day_false_notifications": f51_audit,
        "agent4_expected_total_perturbation_B5": perturbation_audit,
        "sealed_holdout_real_engine": holdout_results,
        "rd_targets_check": rd_targets,
    }

    if write_outputs:
        out_dir = Path(__file__).resolve().parent
        (out_dir / "holdout_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        (out_dir / "results.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        with open(out_dir / "raw_events_v2_2.jsonl.gz", "wb") as raw_bin:
            with gzip.GzipFile(filename="raw_events_v2_2.jsonl", mode="wb", fileobj=raw_bin, mtime=0) as gz:
                for rec in all_raw_records:
                    gz.write((json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))

        csv_fields = [
            "split", "config_id", "n_batches", "actual_late", "predicted_late_model",
            "warn_cps", "fail_cps", "risk_monitor_cps", "unavail_cps",
            "incidents", "p1_notifs", "op_tp", "op_fp", "op_tn", "op_fn",
            "op_precision", "op_recall", "op_f1", "p1_missed_rate",
            "lead_p10", "lead_p50", "lead_p90", "insuff_rate",
            "divergences", "cpu_sec", "peak_mem_kb",
        ]
        with open(out_dir / "ablation_summary.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=csv_fields)
            w.writeheader()
            for sp_name, src_dict in (("observed", ablation_summary), ("sealed_holdout", holdout_results)):
                for cid, blk in src_dict.items():
                    op = blk["layers"]["layer_4_incident_creation"]
                    lt = blk["lead_time_min"]
                    w.writerow({
                        "split": sp_name,
                        "config_id": cid,
                        "n_batches": blk["n_batches"],
                        "actual_late": blk["actual_late_batches"],
                        "predicted_late_model": blk["predicted_late_batches_model_layer"],
                        "warn_cps": blk["warn_checkpoints"],
                        "fail_cps": blk["fail_checkpoints"],
                        "risk_monitor_cps": blk["risk_monitor_checkpoints"],
                        "unavail_cps": blk["unavailable_checkpoints"],
                        "incidents": blk["incident_count"],
                        "p1_notifs": blk["p1_notification_count"],
                        "op_tp": op["tp"],
                        "op_fp": op["fp"],
                        "op_tn": op["tn"],
                        "op_fn": op["fn"],
                        "op_precision": op["precision"],
                        "op_recall": op["recall"],
                        "op_f1": op["f1_score"],
                        "p1_missed_rate": op["missed_rate"],
                        "lead_p10": lt["p10"],
                        "lead_p50": lt["p50"],
                        "lead_p90": lt["p90"],
                        "insuff_rate": blk["insufficient_data_rate"],
                        "divergences": blk["benchmark_vs_engine_divergences"],
                        "cpu_sec": blk["cpu_time_sec"],
                        "peak_mem_kb": blk["peak_memory_kb"],
                    })

    return payload


if __name__ == "__main__":
    res = run_benchmark_v2_2(verbose=True)
    print("R&D Targets:", {k: (v["actual"], v["met"]) for k, v in res["rd_targets_check"].items()})
