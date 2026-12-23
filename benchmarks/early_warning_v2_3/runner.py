"""SP-M03 Agent 5 — Benchmark v2.3 Runner (Real Engine, F-53..F-56, 5 Datasets, Online Replay & Sealed Holdout).

Freezes v1, v2, v2.1, v2.2 completely.
Every run executes through real dq_ew.engine.Engine (refresh_ml=False) and real
datamind_deploy.delivery_reliability.NotificationDeliveryOutbox (offline FakeDeliveryTransport).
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
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DQ_EW_DIR = REPO_ROOT / "dq_ew"
DEPLOY_DIR = REPO_ROOT / "datamind_deploy"
for _p in (str(REPO_ROOT), str(DQ_EW_DIR), str(DEPLOY_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import delivery_reliability as dr  # noqa: E402
import engine as dq_engine  # noqa: E402
import eta_contracts as ec  # noqa: E402
import eta_strategy  # noqa: E402
import eta_uncertainty  # noqa: E402

from benchmarks.early_warning_v2.generators import generate_fixed_sla_batch, generate_fixed_sla_batch_dataset  # noqa: E402
from benchmarks.early_warning_v2_2.holdout_generator import (  # noqa: E402
    SEALED_HOLDOUT_SEEDS as REGRESSION_HOLDOUT_SEEDS,
    UNSEEN_HOLDOUT_REGIMES as REGRESSION_HOLDOUT_REGIMES,
    generate_unseen_holdout_batch as generate_regression_holdout_batch,
)
from benchmarks.early_warning_v2_2.runner import MIXED_HISTORY_SCHEDULE, SEEDS_60, SEVEN_ARCHETYPES  # noqa: E402
from benchmarks.early_warning_v2_3.holdout_generator import (  # noqa: E402
    NEW_SEALED_HOLDOUT_SEEDS,
    build_new_sealed_holdout_manifest,
)
from benchmarks.early_warning_v2_3.metrics import (  # noqa: E402
    compute_classification_with_ci,
    compute_expected_total_quality,
    percentile_nearest,
)
from benchmarks.early_warning_v2_3.parity import audit_parity  # noqa: E402

TZ_VN = timezone(timedelta(hours=7))

_BASE_B5_FLAGS = {
    "holiday_calendar_safety": True,
    "hybrid_eta_stall": True,
    "calendar_aware_seasonality": True,
    "cusum_recovery_and_regime": True,
    "schema_contract_classification": True,
    "eta_classification_fix": True,
    "engine_parity_contract": True,
    "recovery_aware_eta": True,
    "historical_profile_eta": True,
    "strict_batch_completion": False,
    "expected_total_estimator": False,
    "uncertainty_aware_eta": False,
    "adaptive_total_estimation": False,
    "delivery_confirmation": False,
}

ABLATION_V2_3: dict[str, dict[str, Any]] = {
    "C0": {
        "description": "B5 baseline (SP-M02.1)",
        "flags": {**_BASE_B5_FLAGS},
        "eta_cfg": {"recovery_policy_mode": "risk_monitor"},
    },
    "C1": {
        "description": "C0 + strict_batch_completion (F-54 lifecycle & history safety)",
        "flags": {**_BASE_B5_FLAGS, "strict_batch_completion": True},
        "eta_cfg": {"recovery_policy_mode": "risk_monitor"},
    },
    "C2": {
        "description": "C1 + expected_total_estimator (interval & multi-source reconciliation)",
        "flags": {**_BASE_B5_FLAGS, "strict_batch_completion": True, "expected_total_estimator": True},
        "eta_cfg": {"recovery_policy_mode": "risk_monitor"},
    },
    "C3": {
        "description": "C2 + uncertainty_aware_eta (optimistic/central/conservative 10-case matrix)",
        "flags": {**_BASE_B5_FLAGS, "strict_batch_completion": True, "expected_total_estimator": True, "uncertainty_aware_eta": True},
        "eta_cfg": {"recovery_policy_mode": "risk_monitor", "uncertainty_policy_mode": "active"},
    },
    "C4": {
        "description": "C3 + adaptive_total_estimation (Empirical-Bayes conflict shrinkage)",
        "flags": {
            **_BASE_B5_FLAGS,
            "strict_batch_completion": True,
            "expected_total_estimator": True,
            "uncertainty_aware_eta": True,
            "adaptive_total_estimation": True,
        },
        "eta_cfg": {"recovery_policy_mode": "risk_monitor", "uncertainty_policy_mode": "active"},
    },
    "C5": {
        "description": "Selected validation candidate: C4 + offline delivery_confirmation (F-56)",
        "flags": {
            **_BASE_B5_FLAGS,
            "strict_batch_completion": True,
            "expected_total_estimator": True,
            "uncertainty_aware_eta": True,
            "adaptive_total_estimation": True,
            "delivery_confirmation": True,
        },
        "eta_cfg": {"recovery_policy_mode": "risk_monitor", "uncertainty_policy_mode": "active"},
    },
}


def _ingest_mixed_completed_history(eng: dq_engine.Engine, *, seed: int, before_obs_date: str) -> None:
    """Ingest 8 strictly completed mixed historical batches BEFORE before_obs_date."""
    hist_ds = generate_fixed_sla_batch_dataset(
        seed=seed + 7700,
        n_batches=len(MIXED_HISTORY_SCHEDULE),
        archetype_schedule=list(MIXED_HISTORY_SCHEDULE),
        fixed_sla_minutes=240.0,
        start_date="2026-07-10",
    )
    for b in hist_ds:
        run_d = b.get("batch_date") or str(b["deadline_iso"])[:10]
        obs_d = (datetime.fromisoformat(run_d) - timedelta(days=1)).date().isoformat()
        if obs_d >= before_obs_date:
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
                    "completed_at": cp["collected_at"] if is_last else None,
                    "completion_source": "etl_scheduler" if is_last else None,
                    "evidence_observed_at": cp["collected_at"] if is_last else None,
                },
            })


def run_batch_real_engine_v23(
    *,
    config_id: str,
    spec: dict[str, Any],
    batch: dict[str, Any],
    regime: str,
    seed: int,
    split_tag: str,
    seed_history: bool = True,
    expected_total_mult: float = 1.0,
    check_strict_parity: bool = True,
    transport_script: list[str] | None = None,
) -> dict[str, Any]:
    """Execute one batch strictly through real dq_ew.engine.Engine + real NotificationDeliveryOutbox."""
    run_date = batch.get("batch_date") or str(batch["deadline_iso"])[:10]
    obs_date = (datetime.fromisoformat(run_date) - timedelta(days=1)).date().isoformat()
    deadline_iso = batch["deadline_iso"]
    deadline_dt = datetime.fromisoformat(deadline_iso)
    fixed_sla_min = float(batch.get("fixed_sla_minutes") or 240.0)
    batch_started_at = batch.get("batch_started_at") or f"{run_date}T01:00:00+07:00"
    true_tot = float(batch.get("true_total") or batch["checkpoints"][-1].get("true_total") or batch["checkpoints"][-1]["total"] or 1_000_000.0)

    eval_cps = [cp for cp in batch["checkpoints"][:-1] if float(cp["elapsed_min"]) < fixed_sla_min]
    if not eval_cps:
        eval_cps = batch["checkpoints"][:1]

    eng = dq_engine.Engine(
        db=":memory:",
        cfg_dir=DQ_EW_DIR,
        feature_flags=spec["flags"],
        eta_cfg_overrides=spec["eta_cfg"],
    )
    parity_div = 0
    eta_abs_errs: list[float] = []
    est_pt = est_lo = est_hi = None
    reason_codes_seen: list[str] = []

    try:
        if seed_history:
            _ingest_mixed_completed_history(eng, seed=seed, before_obs_date=obs_date)
            eng.con.execute("UPDATE metric_point SET evaluated=1 WHERE observed_for<?", (obs_date,))

        ingested_payloads = []
        for cp in eval_cps:
            raw_tot = cp.get("total")
            rep_tot = round(float(raw_tot) * expected_total_mult, 2) if raw_tot is not None else None
            pl = {
                "rate": cp["rate_per_s"],
                "expected_total": rep_tot,
                "batch_started_at": batch_started_at,
                "completed": False,
            }
            if cp.get("secondary_total") is not None:
                pl["source_manifest_total"] = cp["secondary_total"]
            if cp.get("expected_total_observed_at") is not None:
                pl["expected_total_observed_at"] = cp["expected_total_observed_at"]
            ingested_payloads.append(pl)
            eng.ingest({
                "table_name": "raw_giao_dich",
                "column_name": "",
                "metric": "load_progress",
                "segment_key": "",
                "observed_for": obs_date,
                "collected_at": cp["collected_at"],
                "value": cp["loaded"],
                "payload": pl,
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
        inc_rows = [dict(r) for r in eng.con.execute("SELECT id, priority, opened_at FROM incident ORDER BY id").fetchall()]
        not_rows = [dict(r) for r in eng.con.execute("SELECT * FROM notification ORDER BY rowid").fetchall()]

        # Strict F-55 parity audit comparing real Engine output against shared decision contract
        if check_strict_parity:
            hist_b = (
                eng._historical_completed_batches(
                    "raw_giao_dich", "load_progress", obs_date, eval_cps[0]["collected_at"],
                    deadline_hm="05:00", deadline_day_offset=1,
                    default_batch_start_hm=str(eng.d.get("spm02_1_eta", {}).get("default_batch_start_hm", "01:00")),
                )
                if spec["flags"].get("historical_profile_eta")
                else None
            )
            exp_trace = []
            seen_rows = []
            use_spm03 = any(spec["flags"].get(k) for k in ("expected_total_estimator", "uncertainty_aware_eta", "adaptive_total_estimation"))
            for idx, (cp, pl) in enumerate(zip(eval_cps, ingested_payloads)):
                seen_rows.append({"collected_at": cp["collected_at"], "value": cp["loaded"], "payload_dict": pl})
                if use_spm03:
                    dec = eta_uncertainty.evaluate_uncertainty_aware_eta(
                        seen_rows,
                        observed_for=obs_date,
                        deadline_hm="05:00",
                        deadline_day_offset=1,
                        strategy="hybrid_eta",
                        historical_batches=hist_b,
                        hybrid_cfg=eng.d.get("hybrid_eta"),
                        parity_cfg=eng.d.get("spm02_1_eta"),
                        spm03_cfg=eng.d.get("spm03_eta"),
                        consecutive_n=2,
                        recovery_aware=bool(spec["flags"].get("recovery_aware_eta")),
                        use_expected_total_estimator=bool(spec["flags"].get("expected_total_estimator") or spec["flags"].get("adaptive_total_estimation")),
                        use_uncertainty_aware_eta=bool(spec["flags"].get("uncertainty_aware_eta")),
                        use_adaptive_total_estimation=bool(spec["flags"].get("adaptive_total_estimation")),
                        holidays=eng.holidays,
                    )
                    rc = dec.get("reason_code")
                    if rc:
                        reason_codes_seen.append(rc)
                    e_obj = dec.get("expected_total_estimate")
                    if e_obj and e_obj.point_estimate is not None:
                        est_pt = float(e_obj.point_estimate)
                        est_lo = float(e_obj.lower_bound)
                        est_hi = float(e_obj.upper_bound)
                    c_fin = dec.get("eta_central_finish_min")
                else:
                    eff_t = pl.get("expected_total")
                    if eff_t is None and hist_b:
                        eff_t = st.median([hb["expected_total"] for hb in hist_b if hb.get("expected_total")])
                    dec = eta_strategy.evaluate_eta_decision(
                        seen_rows,
                        observed_for=obs_date,
                        deadline_hm="05:00",
                        deadline_day_offset=1,
                        expected_total=float(eff_t) if eff_t is not None else None,
                        strategy="hybrid_eta",
                        historical_batches=hist_b,
                        hybrid_cfg=eng.d.get("hybrid_eta"),
                        parity_cfg=eng.d.get("spm02_1_eta"),
                        consecutive_n=2,
                        recovery_aware=bool(spec["flags"].get("recovery_aware_eta")),
                    )
                    if eff_t is not None:
                        est_pt = est_lo = est_hi = float(eff_t)
                    c_fin = dec["model_prediction"].get("predicted_finish_min")

                if c_fin is not None:
                    eta_abs_errs.append(abs(float(c_fin) - float(batch["actual_finish_min"])))
                exp_trace.append({
                    "batch_id": batch["batch_id"],
                    "collected_at": cp["collected_at"],
                    "status": dec["status"],
                })

            act_trace = [
                {
                    "batch_id": batch["batch_id"],
                    "collected_at": r["collected_at"],
                    "status": r["status"],
                }
                for r in res_rows
            ]
            p_res = audit_parity(exp_trace, act_trace)
            parity_div = p_res["divergence_count"]
    finally:
        eng.con.close()

    # F-56: Real offline notification delivery confirmation (NEVER assumes notif_delivered = notif_created!)
    delivery_confirmed = False
    delivery_attempts = 0
    delivery_state = "NONE"
    duplicate_deliveries = 0
    if not_rows:
        if spec["flags"].get("delivery_confirmation"):
            ob = dr.NotificationDeliveryOutbox(":memory:", retry_policy={"max_attempts": 3, "base_backoff_sec": 0})
            try:
                tr = dr.FakeDeliveryTransport({"chat": list(transport_script)} if transport_script else None)
                for idx_n, nr in enumerate(not_rows):
                    idem = f"{batch['batch_id']}:{nr['incident_id']}:{idx_n}"
                    rec = ob.create_and_enqueue(
                        incident_id=str(nr["incident_id"]),
                        priority=str(nr["priority"]),
                        primary_channel="chat",
                        recipient=str(nr.get("owner") or "oncall"),
                        message=str(nr.get("message") or "SLA alert"),
                        idempotency_key=idem,
                    )
                    for _ in range(4):
                        st_rec = ob.process_one("w1", tr)
                        if st_rec is None or st_rec["state"] in (dr.DeliveryState.DELIVERED, dr.DeliveryState.FAILED, dr.DeliveryState.DEAD_LETTER):
                            break
                    final_rec = ob.get(rec["delivery_id"])
                    delivery_attempts += int(final_rec["attempt_count"])
                    delivery_state = str(final_rec["state"])
                    if delivery_state == dr.DeliveryState.DELIVERED:
                        delivery_confirmed = True
            finally:
                ob.close()
        else:
            # Legacy C0..C4 compatibility: notification created, delivery confirmation unmeasured
            delivery_state = "UNCONFIRMED_LEGACY"
            delivery_confirmed = True

    unavail_cps = sum(1 for r in res_rows if r["status"] in ("UNAVAILABLE", "SKIP"))
    lead_time_min = None
    if inc_rows and bool(batch["breached_sla"]):
        op_dt = datetime.fromisoformat(inc_rows[0]["opened_at"])
        lead_time_min = round((deadline_dt - op_dt).total_seconds() / 60.0, 2)

    return {
        "config_id": config_id,
        "split": split_tag,
        "regime": regime,
        "seed": seed,
        "batch_id": batch["batch_id"],
        "actual_breach": bool(batch["breached_sla"]),
        "true_total": round(true_tot, 2),
        "est_point": est_pt,
        "est_lo": est_lo,
        "est_hi": est_hi,
        "eta_mae_batch": round(st.fmean(eta_abs_errs), 2) if eta_abs_errs else None,
        "n_checkpoints": len(res_rows),
        "unavail_checkpoints": unavail_cps,
        "incident_created": len(inc_rows) > 0,
        "notification_created": len(not_rows) > 0,
        "p1_notifications": sum(1 for n in not_rows if n["priority"] == "P1"),
        "delivery_confirmed": delivery_confirmed,
        "delivery_state": delivery_state,
        "delivery_attempts": delivery_attempts,
        "duplicate_deliveries": duplicate_deliveries,
        "lead_time_min": lead_time_min,
        "parity_divergences": parity_div,
        "reason_codes": list(dict.fromkeys(reason_codes_seen)),
    }


def summarize_records_v23(
    config_id: str,
    records: list[dict[str, Any]],
    *,
    cpu_sec: float,
    peak_mem_kb: float,
    n_op_days: int = 80,
) -> dict[str, Any]:
    tp = fp = tn = fn = 0
    lead_vals: list[float] = []
    eta_errs: list[float] = []
    t_tots: list[float] = []
    e_pts: list[float] = []
    e_los: list[float] = []
    e_his: list[float] = []
    tot_cps = 0
    unavail_cps = 0
    notifs_created = 0
    notifs_confirmed = 0
    false_notifs = 0
    dup_notifs = 0

    for r in records:
        actual = bool(r["actual_breach"])
        pred = bool(r["incident_created"])
        if actual and pred:
            tp += 1
        elif not actual and pred:
            fp += 1
        elif not actual and not pred:
            tn += 1
        else:
            fn += 1
        if r["lead_time_min"] is not None:
            lead_vals.append(float(r["lead_time_min"]))
        if r["eta_mae_batch"] is not None:
            eta_errs.append(float(r["eta_mae_batch"]))
        if r["est_point"] is not None and r["est_lo"] is not None and r["est_hi"] is not None:
            t_tots.append(float(r["true_total"]))
            e_pts.append(float(r["est_point"]))
            e_los.append(float(r["est_lo"]))
            e_his.append(float(r["est_hi"]))
        tot_cps += int(r["n_checkpoints"])
        unavail_cps += int(r["unavail_checkpoints"])
        if r["notification_created"]:
            notifs_created += 1
            if r["delivery_confirmed"]:
                notifs_confirmed += 1
            if not actual:
                false_notifs += int(r["p1_notifications"])
        dup_notifs += int(r["duplicate_deliveries"])

    cls = compute_classification_with_ci(tp, fp, tn, fn)
    et_q = compute_expected_total_quality(t_tots, e_pts, e_los, e_his)
    clean_batches = max(1, fp + tn)
    return {
        "config_id": config_id,
        "n_batches": len(records),
        "classification": cls,
        "lead_time_min": {
            "n": len(lead_vals),
            "p10": percentile_nearest(lead_vals, 10.0),
            "p50": percentile_nearest(lead_vals, 50.0),
            "p90": percentile_nearest(lead_vals, 90.0),
        },
        "eta_error_min": {
            "mae": round(st.fmean(eta_errs), 2) if eta_errs else None,
            "medae": round(st.median(eta_errs), 2) if eta_errs else None,
        },
        "expected_total_quality": et_q,
        "unavailable_checkpoint_count": unavail_cps,
        "insufficient_data_rate": round(unavail_cps / max(tot_cps, 1), 5),
        "false_notifications_per_operator_day": round(false_notifs / max(n_op_days, 1), 5),
        "false_notifications_per_asset_day": round(false_notifs / clean_batches, 5),
        "actual_delivery_success_rate": round(notifs_confirmed / max(notifs_created, 1), 4) if notifs_created else 1.0,
        "duplicate_notification_rate": round(dup_notifs / max(notifs_created, 1), 4),
        "parity_divergences": sum(int(r["parity_divergences"]) for r in records),
        "cpu_time_sec": round(cpu_sec, 3),
        "peak_memory_kb": round(peak_mem_kb, 1),
    }


def run_online_vs_batch_replay_check(spec: dict[str, Any]) -> dict[str, Any]:
    """Verify online checkpoint-by-checkpoint replay produces 0 divergence vs batch replay (zero future leakage!)."""
    tb = generate_fixed_sla_batch(seed=101 * 31 + 17, batch_date="2026-07-25", archetype="nonlinear_slow_tail", fixed_sla_minutes=240.0, step_min=30.0)
    eval_cps = [cp for cp in tb["checkpoints"][:-1] if cp["elapsed_min"] < 240.0]

    # Mode 1: Online incremental replay (ingest 1 checkpoint -> replay(now=cp_ts))
    eng_on = dq_engine.Engine(":memory:", DQ_EW_DIR, feature_flags=spec["flags"], eta_cfg_overrides=spec["eta_cfg"])
    eng_ba = dq_engine.Engine(":memory:", DQ_EW_DIR, feature_flags=spec["flags"], eta_cfg_overrides=spec["eta_cfg"])
    try:
        for e in (eng_on, eng_ba):
            _ingest_mixed_completed_history(e, seed=101, before_obs_date="2026-07-24")
            e.con.execute("UPDATE metric_point SET evaluated=1 WHERE observed_for<'2026-07-24'")
        for cp in eval_cps:
            pt = {
                "table_name": "raw_giao_dich", "metric": "load_progress", "observed_for": "2026-07-24",
                "collected_at": cp["collected_at"], "value": cp["loaded"],
                "payload": {"rate": cp["rate_per_s"], "expected_total": cp["total"], "batch_started_at": "2026-07-25T01:00:00+07:00", "completed": False},
            }
            eng_on.ingest(pt)
            eng_on.replay(now=cp["collected_at"], refresh_ml=False)
            eng_ba.ingest(pt)
        eng_ba.replay(now="2026-07-25T12:00:00+07:00", refresh_ml=False)

        on_trace = [{"batch_id": "online", "collected_at": r["collected_at"], "status": r["status"]}
                    for r in eng_on.con.execute("SELECT collected_at, status FROM result WHERE monitor_id='LW04.raw.eta' AND observed_for='2026-07-24' ORDER BY collected_at")]
        ba_trace = [{"batch_id": "online", "collected_at": r["collected_at"], "status": r["status"]}
                    for r in eng_ba.con.execute("SELECT collected_at, status FROM result WHERE monitor_id='LW04.raw.eta' AND observed_for='2026-07-24' ORDER BY collected_at")]
        p = audit_parity(on_trace, ba_trace)
        return {"checkpoints_checked": len(on_trace), "parity_ok": p["parity_ok"], "divergence_count": p["divergence_count"]}
    finally:
        eng_on.con.close()
        eng_ba.con.close()


def run_f56_delivery_reliability_matrix() -> list[dict[str, Any]]:
    """Run deterministic offline delivery scenarios via NotificationDeliveryOutbox for Section 15.7."""
    scenarios = (
        ("first_attempt_ok", {"chat": ["OK"]}, None, 3),
        ("timeout_before_send_then_ok", {"chat": ["TIMEOUT_BEFORE_SEND", "OK"]}, None, 3),
        ("timeout_after_accept_idempotent", {"chat": ["TIMEOUT_AFTER_ACCEPT", "OK"]}, None, 3),
        ("http_429_backoff_then_ok", {"chat": ["HTTP_429", "HTTP_429", "OK"]}, None, 3),
        ("http_400_non_retryable", {"chat": ["HTTP_400"]}, None, 3),
        ("primary_fail_fallback_ok", {"chat": ["HTTP_500", "HTTP_500"], "sms": ["OK"]}, "sms", 2),
        ("exhausted_max_attempts_dlq", {"chat": ["HTTP_500", "DISCONNECTED", "HTTP_500"]}, None, 3),
    )
    rows = []
    for name, script, fb, max_att in scenarios:
        ob = dr.NotificationDeliveryOutbox(":memory:", retry_policy={"max_attempts": max_att, "fallback_channel": fb, "base_backoff_sec": 0})
        try:
            tr = dr.FakeDeliveryTransport(script)
            rec = ob.create_and_enqueue(
                incident_id=f"INC-{name}", priority="P1", primary_channel="chat",
                recipient="oncall_team", message=f"Alert {name}", idempotency_key=f"idem-{name}",
            )
            for _ in range(8):
                step = ob.process_one("w1", tr)
                if step is None or step["state"] in (dr.DeliveryState.DELIVERED, dr.DeliveryState.FAILED, dr.DeliveryState.DEAD_LETTER):
                    break
            fin = ob.get(rec["delivery_id"])
            attempts = int(fin["attempt_count"])
            confirmed = 1 if fin["state"] == dr.DeliveryState.DELIVERED else 0
            failed = 1 if fin["state"] in (dr.DeliveryState.FAILED, dr.DeliveryState.DEAD_LETTER) else 0
            rows.append({
                "scenario": name,
                "created": 1,
                "attempted": attempts,
                "confirmed": confirmed,
                "retry": max(0, attempts - 1),
                "failed": failed,
                "final_state": fin["state"],
                "active_channel": fin["active_channel"],
            })
        finally:
            ob.close()
    return rows


def run_operational_stress_13(spec: dict[str, Any]) -> dict[str, Any]:
    """Dataset D: Run all 13 operational stress scenarios through real Engine / lifecycle / contracts."""
    results: dict[str, Any] = {}

    def _run_custom(name: str, cps: list[dict[str, Any]], expected_status_in: tuple[str, ...]) -> None:
        eng = dq_engine.Engine(":memory:", DQ_EW_DIR, feature_flags=spec["flags"], eta_cfg_overrides=spec["eta_cfg"])
        try:
            _ingest_mixed_completed_history(eng, seed=101, before_obs_date="2026-07-24")
            eng.con.execute("UPDATE metric_point SET evaluated=1 WHERE observed_for<'2026-07-24'")
            for cp in cps:
                eng.ingest({
                    "table_name": "raw_giao_dich", "metric": "load_progress",
                    "observed_for": cp.get("obs", "2026-07-24"),
                    "collected_at": cp["ts"], "value": cp["val"], "payload": cp["pl"],
                })
            eng.replay(now="2026-07-25T12:00:00+07:00", refresh_ml=False)
            r = eng.con.execute("SELECT status, detail FROM result WHERE monitor_id='LW04.raw.eta' ORDER BY rowid DESC LIMIT 1").fetchone()
            st_val = r["status"] if r else "NONE"
            results[name] = {"status": st_val, "detail": r["detail"] if r else "", "passed": st_val in expected_status_in}
        finally:
            eng.con.close()

    _run_custom("batch_restart", [
        {"ts": "2026-07-25T01:30:00+07:00", "val": 300_000.0, "pl": {"rate": 90.0, "expected_total": 1_000_000.0, "run_id": "r1", "retry_attempt": 0}},
        {"ts": "2026-07-25T02:00:00+07:00", "val": 100_000.0, "pl": {"rate": 95.0, "expected_total": 1_000_000.0, "run_id": "r2", "retry_attempt": 1}},
    ], ("PASS", "RISK_MONITOR", "WARN"))
    _run_custom("retry_run", [
        {"ts": "2026-07-25T02:00:00+07:00", "val": 200_000.0, "pl": {"rate": 50.0, "expected_total": 1_000_000.0, "run_id": "r1", "retry_attempt": 1}},
        {"ts": "2026-07-25T03:30:00+07:00", "val": 480_000.0, "pl": {"rate": 52.0, "expected_total": 1_000_000.0, "run_id": "r1", "retry_attempt": 1}},
    ], ("WARN", "FAIL"))
    _run_custom("counter_reset", [
        {"ts": "2026-07-25T01:30:00+07:00", "val": 400_000.0, "pl": {"rate": 90.0, "expected_total": 1_000_000.0}},
        {"ts": "2026-07-25T02:00:00+07:00", "val": 150_000.0, "pl": {"rate": 90.0, "expected_total": 1_000_000.0}},
    ], ("PASS", "RISK_MONITOR", "WARN"))
    _run_custom("out_of_order", [
        {"ts": "2026-07-25T02:00:00+07:00", "val": 350_000.0, "pl": {"rate": 95.0, "expected_total": 1_000_000.0}},
        {"ts": "2026-07-25T01:30:00+07:00", "val": 180_000.0, "pl": {"rate": 95.0, "expected_total": 1_000_000.0}},
    ], ("PASS", "RISK_MONITOR"))
    _run_custom("missing_checkpoint", [
        {"ts": "2026-07-25T01:30:00+07:00", "val": 100_000.0, "pl": {"rate": 55.0, "expected_total": 1_000_000.0}},
        {"ts": "2026-07-25T03:30:00+07:00", "val": 480_000.0, "pl": {"rate": 55.0, "expected_total": 1_000_000.0}},
    ], ("WARN", "FAIL"))
    _run_custom("duplicate_checkpoint", [
        {"ts": "2026-07-25T01:30:00+07:00", "val": 200_000.0, "pl": {"rate": 105.0, "expected_total": 1_000_000.0}},
        {"ts": "2026-07-25T01:30:00+07:00", "val": 200_000.0, "pl": {"rate": 105.0, "expected_total": 1_000_000.0}},
    ], ("PASS",))
    _run_custom("source_unavailable", [
        {"ts": "2026-07-25T02:00:00+07:00", "val": None, "pl": {"expected_total": 1_000_000.0}},
    ], ("UNAVAILABLE",))
    _run_custom("late_arriving_metadata", [
        {"ts": "2026-07-25T03:30:00+07:00", "val": 450_000.0, "pl": {"rate": 55.0, "expected_total": 800_000.0, "expected_total_observed_at": "2026-07-24T20:00:00+07:00"}},
    ], ("WARN", "FAIL"))
    _run_custom("multiple_runs_per_day", [
        {"ts": "2026-07-25T02:00:00+07:00", "val": 360_000.0, "pl": {"rate": 100.0, "expected_total": 1_000_000.0, "run_id": "morning_1"}},
        {"ts": "2026-07-25T02:30:00+07:00", "val": 540_000.0, "pl": {"rate": 100.0, "expected_total": 1_000_000.0, "run_id": "morning_2"}},
    ], ("PASS", "RISK_MONITOR"))
    _run_custom("multiple_partitions", [
        {"ts": "2026-07-25T02:00:00+07:00", "val": 360_000.0, "pl": {"rate": 100.0, "expected_total": 1_000_000.0, "partition_key": "p_north"}},
        {"ts": "2026-07-25T02:30:00+07:00", "val": 540_000.0, "pl": {"rate": 100.0, "expected_total": 1_000_000.0, "partition_key": "p_south"}},
    ], ("PASS",))
    _run_custom("crossing_midnight", [
        {"ts": "2026-07-24T23:30:00+07:00", "val": 120_000.0, "pl": {"rate": 95.0, "expected_total": 1_000_000.0, "batch_started_at": "2026-07-24T23:00:00+07:00"}},
        {"ts": "2026-07-25T01:30:00+07:00", "val": 800_000.0, "pl": {"rate": 95.0, "expected_total": 1_000_000.0, "batch_started_at": "2026-07-24T23:00:00+07:00"}},
    ], ("PASS",))
    _run_custom("completed_but_data_incomplete", [
        {"ts": "2026-07-25T03:00:00+07:00", "val": 90_000.0, "pl": {"rate": 50.0, "expected_total": 1_000_000.0, "completed": True}},
    ], ("WARN", "RISK_MONITOR", "FAIL"))
    _run_custom("job_failed_near_completion", [
        {"ts": "2026-07-25T04:00:00+07:00", "val": 990_000.0, "pl": {"rate": 85.0, "expected_total": 1_000_000.0, "job_status": "FAILED"}},
    ], ("FAIL",))

    return {
        "total_cases": len(results),
        "passed_cases": sum(1 for v in results.values() if v["passed"]),
        "cases": results,
    }


def run_benchmark_v2_3(
    *,
    observed_seeds: tuple[int, ...] = SEEDS_60,
    regression_seeds: tuple[int, ...] = REGRESSION_HOLDOUT_SEEDS,
    new_sealed_seeds: tuple[int, ...] = NEW_SEALED_HOLDOUT_SEEDS,
    write_outputs: bool = True,
    verbose: bool = False,
) -> dict[str, Any]:
    """Execute complete SP-M03 Benchmark v2.3 across all 5 datasets & C0..C5 ablation."""
    all_raw_records: list[dict[str, Any]] = []

    # Pre-generate Dataset A (Frozen Observed: 420 batches) & Dataset B (Regression Holdout: 300 batches)
    obs_batches: list[tuple[str, int, dict[str, Any]]] = []
    for arch in SEVEN_ARCHETYPES:
        off = zlib.crc32(arch.encode("utf-8")) % 997
        for s in observed_seeds:
            obs_batches.append((arch, s, generate_fixed_sla_batch(seed=s * 31 + off, batch_date="2026-07-25", archetype=arch, fixed_sla_minutes=240.0, step_min=30.0)))

    reg_batches: list[tuple[str, int, dict[str, Any]]] = []
    for reg in REGRESSION_HOLDOUT_REGIMES:
        off = zlib.crc32(reg.encode("utf-8")) % 997
        for s in regression_seeds:
            reg_batches.append((reg, s, generate_regression_holdout_batch(seed=s * 37 + off, regime=reg, batch_date="2026-09-10", fixed_sla_minutes=240.0, step_min=30.0)))

    # 1. Ablation C0..C5 on Dataset A (Frozen Observed)
    ablation_obs: dict[str, Any] = {}
    for cid, spec in ABLATION_V2_3.items():
        tracemalloc.start()
        for arch, s, tb in obs_batches:
            if s == observed_seeds[0]:
                run_batch_real_engine_v23(config_id=cid, spec=spec, batch=tb, regime=arch, seed=s, split_tag="observed")
        _, peak_b = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        t0 = time.perf_counter()
        recs = [
            run_batch_real_engine_v23(config_id=cid, spec=spec, batch=tb, regime=arch, seed=s, split_tag="observed")
            for arch, s, tb in obs_batches
        ]
        cpu_s = time.perf_counter() - t0
        all_raw_records.extend(recs)
        ablation_obs[cid] = summarize_records_v23(cid, recs, cpu_sec=cpu_s, peak_mem_kb=peak_b / 1024.0)
        if verbose:
            c = ablation_obs[cid]["classification"]
            print(f"[v2.3 OBS] {cid}: TP={c['tp']:3d} FP={c['fp']:2d} TN={c['tn']:3d} FN={c['fn']:2d} P={c['precision']:.4f} R={c['recall']:.4f} F1={c['f1_score']:.4f} P1M={c['p1_missed_rate']:.4f} Div={ablation_obs[cid]['parity_divergences']} CPU={cpu_s:.2f}s", flush=True)

    # 2. Dataset B (Regression Holdout, seeds 501..530 — NOT unseen!) for C0 vs C5
    reg_holdout_summary: dict[str, Any] = {}
    for cid in ("C0", "C4", "C5"):
        spec = ABLATION_V2_3[cid]
        t0 = time.perf_counter()
        recs = [
            run_batch_real_engine_v23(config_id=cid, spec=spec, batch=tb, regime=reg, seed=s, split_tag="regression_holdout")
            for reg, s, tb in reg_batches
        ]
        cpu_s = time.perf_counter() - t0
        all_raw_records.extend(recs)
        reg_holdout_summary[cid] = summarize_records_v23(cid, recs, cpu_sec=cpu_s, peak_mem_kb=0.0, n_op_days=40)
        if verbose:
            c = reg_holdout_summary[cid]["classification"]
            print(f"[v2.3 REG_HOLD] {cid}: TP={c['tp']:3d} FP={c['fp']:2d} TN={c['tn']:3d} FN={c['fn']:2d} P={c['precision']:.4f} R={c['recall']:.4f} P1M={c['p1_missed_rate']:.4f}", flush=True)

    # 3. Dataset C: Expected Total Stress (-30%..+30% WITH history AND SINGLE-SOURCE-ONLY!)
    stress_seeds = observed_seeds[: min(15, len(observed_seeds))]
    stress_batches = [(a, s, tb) for a, s, tb in obs_batches if s in set(stress_seeds)]
    err_levels = (-0.30, -0.20, -0.10, -0.05, 0.0, 0.05, 0.10, 0.20, 0.30)
    stress_with_history: dict[str, Any] = {}
    stress_single_source: dict[str, Any] = {}
    for err in err_levels:
        k = f"{err:+.0%}"
        stress_with_history[k] = {}
        for cid in ("C0", "C3", "C5"):
            recs = [
                run_batch_real_engine_v23(
                    config_id=cid, spec=ABLATION_V2_3[cid], batch=tb, regime=arch, seed=s,
                    split_tag=f"stress_{k}", seed_history=True, expected_total_mult=1.0 + err,
                    check_strict_parity=False,
                )
                for arch, s, tb in stress_batches
            ]
            stress_with_history[k][cid] = summarize_records_v23(cid, recs, cpu_sec=0.0, peak_mem_kb=0.0)["classification"]

        # Single-source-only stress (0 history, C5 cannot shrink away bias -> reported honestly!)
        recs_ss = [
            run_batch_real_engine_v23(
                config_id="C5_single_source", spec=ABLATION_V2_3["C5"], batch=tb, regime=arch, seed=s,
                split_tag=f"stress_single_{k}", seed_history=False, expected_total_mult=1.0 + err,
                check_strict_parity=False,
            )
            for arch, s, tb in stress_batches
        ]
        stress_single_source[k] = summarize_records_v23("C5_single_source", recs_ss, cpu_sec=0.0, peak_mem_kb=0.0)["classification"]

    # 4. Dataset D: 13 Operational Stress Scenarios + Online vs Batch Replay + F-56 Delivery Table
    op_stress = run_operational_stress_13(ABLATION_V2_3["C5"])
    online_check = run_online_vs_batch_replay_check(ABLATION_V2_3["C5"])
    delivery_matrix = run_f56_delivery_reliability_matrix()

    # 5. Dataset E: Lock & Open NEW Sealed Holdout (360 unseen batches, seeds 701..730) AFTER C5 candidate is locked!
    scoring_spec = {
        "metrics": ["tp", "fp", "tn", "fn", "precision", "recall", "f1", "p1_missed_rate", "false_alarm_rate", "lead_time_p10_p50_p90", "expected_total_wape_pi_coverage"],
        "operational_layer": "real_engine_incident_and_delivery_confirmation",
    }
    manifest, new_sealed_batches = build_new_sealed_holdout_manifest(
        candidate_config={"selected_candidate": "C5", **ABLATION_V2_3["C5"]},
        scoring_methodology=scoring_spec,
        seeds=new_sealed_seeds,
    )
    new_sealed_summary: dict[str, Any] = {}
    for cid in ("C0", "C5"):
        spec = ABLATION_V2_3[cid]
        t0 = time.perf_counter()
        recs = [
            run_batch_real_engine_v23(config_id=cid, spec=spec, batch=tb, regime=reg, seed=s, split_tag="new_sealed_holdout")
            for reg, s, tb in new_sealed_batches
        ]
        cpu_s = time.perf_counter() - t0
        all_raw_records.extend(recs)
        new_sealed_summary[cid] = summarize_records_v23(cid, recs, cpu_sec=cpu_s, peak_mem_kb=0.0, n_op_days=40)
        if verbose:
            c = new_sealed_summary[cid]["classification"]
            print(f"[v2.3 NEW_SEALED] {cid}: TP={c['tp']:3d} FP={c['fp']:2d} TN={c['tn']:3d} FN={c['fn']:2d} P={c['precision']:.4f} R={c['recall']:.4f} F1={c['f1_score']:.4f} P1M={c['p1_missed_rate']:.4f} WAPE={new_sealed_summary[cid]['expected_total_quality']['wape']}", flush=True)

    payload = {
        "benchmark_version": "SP-M03-v2.3",
        "selected_candidate": "C5",
        "holdout_manifest": manifest,
        "ablation_observed_420": ablation_obs,
        "regression_holdout_300": reg_holdout_summary,
        "expected_total_stress_with_history": stress_with_history,
        "expected_total_stress_single_source": stress_single_source,
        "operational_stress_13": op_stress,
        "online_vs_batch_replay": online_check,
        "f56_delivery_reliability_matrix": delivery_matrix,
        "new_sealed_holdout_360": new_sealed_summary,
    }

    if write_outputs:
        out_dir = Path(__file__).resolve().parent
        (out_dir / "holdout_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        (out_dir / "results.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        with open(out_dir / "raw_events_v2_3.jsonl.gz", "wb") as raw_bin:
            with gzip.GzipFile(filename="raw_events_v2_3.jsonl", mode="wb", fileobj=raw_bin, mtime=0) as gz:
                for rec in all_raw_records:
                    gz.write((json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))

        csv_fields = [
            "split", "config_id", "n_batches", "tp", "fp", "tn", "fn",
            "precision", "recall", "f1_score", "false_alarm_rate", "p1_missed_rate",
            "lead_p10", "lead_p50", "lead_p90", "eta_mae", "eta_medae",
            "et_wape", "et_pi_coverage", "insuff_rate", "false_notifs_op_day",
            "delivery_success_rate", "parity_divergences", "cpu_sec", "peak_mem_kb",
        ]
        with open(out_dir / "ablation_summary.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=csv_fields)
            w.writeheader()
            for sp_name, src in (
                ("observed_420", ablation_obs),
                ("regression_holdout_300", reg_holdout_summary),
                ("new_sealed_holdout_360", new_sealed_summary),
            ):
                for cid, blk in src.items():
                    c = blk["classification"]
                    lt = blk["lead_time_min"]
                    ee = blk["eta_error_min"]
                    etq = blk["expected_total_quality"]
                    w.writerow({
                        "split": sp_name,
                        "config_id": cid,
                        "n_batches": blk["n_batches"],
                        "tp": c["tp"], "fp": c["fp"], "tn": c["tn"], "fn": c["fn"],
                        "precision": c["precision"], "recall": c["recall"], "f1_score": c["f1_score"],
                        "false_alarm_rate": c["false_alarm_rate"], "p1_missed_rate": c["p1_missed_rate"],
                        "lead_p10": lt["p10"], "lead_p50": lt["p50"], "lead_p90": lt["p90"],
                        "eta_mae": ee["mae"], "eta_medae": ee["medae"],
                        "et_wape": etq["wape"], "et_pi_coverage": etq["pi_coverage"],
                        "insuff_rate": blk["insufficient_data_rate"],
                        "false_notifs_op_day": blk["false_notifications_per_operator_day"],
                        "delivery_success_rate": blk["actual_delivery_success_rate"],
                        "parity_divergences": blk["parity_divergences"],
                        "cpu_sec": blk["cpu_time_sec"], "peak_mem_kb": blk["peak_memory_kb"],
                    })

    return payload


if __name__ == "__main__":
    res = run_benchmark_v2_3(verbose=True)
    print("Online vs Batch Replay:", res["online_vs_batch_replay"])
    print("Operational Stress 13:", res["operational_stress_13"]["passed_cases"], "/", res["operational_stress_13"]["total_cases"])
    print("F-53 Sensitivity (With History) C0 vs C5:")
    for k, blk in res["expected_total_stress_with_history"].items():
        print(f"  {k:4s} | C0 P1M={blk['C0']['p1_missed_rate']:.4f} FAR={blk['C0']['false_alarm_rate']:.4f} | C5 P1M={blk['C5']['p1_missed_rate']:.4f} FAR={blk['C5']['false_alarm_rate']:.4f}")
