"""SP-M03 Agent 4 — Uncertainty-Aware ETA Decision Matrix & Alert Safety (F-53).

Integrates Agent 1 (eta_contracts), Agent 2 (batch_lifecycle), and Agent 3 (expected_total)
with eta_strategy.evaluate_eta_decision() behind explicit SP-M03 feature flags.
Produces optimistic/central/conservative ETA bounds, SLA slack, confidence, remaining
intervention time, and traceable reason_codes for 100% of decisions.
"""
from __future__ import annotations

from typing import Any

import eta_contracts as ec
import eta_strategy
import expected_total as et


def evaluate_uncertainty_aware_eta(
    rows: list[dict[str, Any]],
    *,
    observed_for: str,
    deadline_hm: str,
    deadline_day_offset: int = 1,
    fallback_expected_total: float | None = None,
    strategy: str = "hybrid_eta",
    historical_batches: list[dict[str, Any]] | None = None,
    ml_model: Any = None,
    hybrid_cfg: dict[str, Any] | None = None,
    parity_cfg: dict[str, Any] | None = None,
    spm03_cfg: dict[str, Any] | None = None,
    consecutive_n: int = 2,
    recovery_aware: bool = False,
    use_expected_total_estimator: bool = True,
    use_uncertainty_aware_eta: bool = True,
    use_adaptive_total_estimation: bool = True,
    holidays: set[str] | None = None,
) -> dict[str, Any]:
    """Full 10-case uncertainty-aware ETA decision matrix with traceable reason codes."""
    s3 = {
        "default_estimator_method": "adaptive_weighted",
        "conflict_rel_threshold": 0.04,
        "conflict_z_threshold": 2.0,
        "max_metadata_stale_min": 180.0,
        "min_history_for_interval": 3,
        "interval_z_factor": 1.64,
        "min_checkpoints_near_sla": 2,
        "near_sla_window_min": 45.0,
        "uncertainty_policy_mode": "shadow",
        **(spm03_cfg or {}),
    }
    eval_ts = str(rows[-1].get("collected_at") or "") if rows else None

    # 1. Input quality contract validation (Agent 1)
    sanitized_progs, qa = ec.assess_input_quality(
        rows,
        eval_time=eval_ts,
        max_metadata_stale_min=float(s3["max_metadata_stale_min"]),
    )

    # Check terminal job failure/cancellation on latest raw payload BEFORE ETA extrapolation (Case 9)
    last_raw_pl = (rows[-1].get("payload_dict") or {}) if rows else {}
    raw_job_st = str(last_raw_pl.get("job_status") or "").strip().upper()
    if raw_job_st in ("FAILED", "ERROR", "ABORTED", "TIMEOUT"):
        return {
            "status": "FAIL",
            "score": 999.0,
            "bump": True,
            "immediate_trigger": True,
            "trigger_reason": "job_failed",
            "reason_code": ec.EtaReasonCode.JOB_FAILED,
            "reason_codes": [ec.EtaReasonCode.JOB_FAILED],
            "input_quality_status": qa.status,
            "forecast_confidence": "HIGH",
            "eta_optimistic_finish_min": None,
            "eta_central_finish_min": None,
            "eta_conservative_finish_min": None,
            "sla_slack_central_min": None,
            "intervention_remaining_min": None,
            "expected_total_estimate": None,
            "batch_condition": "job_failed",
            "detail": f"[SPM03:JOB_FAILED] job_status={raw_job_st} (input_qa={qa.status})",
        }

    if not qa.is_usable_for_eta or not sanitized_progs:
        rc = qa.reason_codes[0] if qa.reason_codes else ec.EtaReasonCode.INPUT_QUALITY_INVALID
        return {
            "status": "UNAVAILABLE",
            "score": None,
            "bump": False,
            "immediate_trigger": False,
            "trigger_reason": "input_unavailable",
            "reason_code": rc,
            "reason_codes": list(dict.fromkeys(qa.reason_codes or [rc])),
            "input_quality_status": qa.status,
            "forecast_confidence": "INSUFFICIENT",
            "eta_optimistic_finish_min": None,
            "eta_central_finish_min": None,
            "eta_conservative_finish_min": None,
            "sla_slack_central_min": None,
            "intervention_remaining_min": None,
            "expected_total_estimate": None,
            "batch_condition": "insufficient_data",
            "detail": f"[SPM03:UNAVAILABLE] input_qa={qa.status} reasons={qa.reason_codes}",
        }

    # Rebuild sanitized rows preserving latest run_id/retry_attempt and chronological order
    sanitized_rows = [
        {
            "collected_at": p.collected_at,
            "value": p.loaded_rows,
            "payload_dict": {
                "rate": p.rate_per_second,
                "expected_total": p.expected_total,
                "expected_total_source": p.expected_total_source,
                "batch_started_at": p.started_at,
                "completed": p.completed_flag,
                "job_status": p.job_status,
            },
        }
        for p in sanitized_progs
    ]

    latest_p = sanitized_progs[-1]
    reported_total = latest_p.expected_total if latest_p.expected_total is not None else fallback_expected_total
    reported_source = (
        latest_p.expected_total_source
        if latest_p.expected_total is not None
        else (ec.ExpectedTotalSource.HISTORICAL_PROFILE if fallback_expected_total is not None else ec.ExpectedTotalSource.UNKNOWN)
    )
    sec_tot = last_raw_pl.get("source_manifest_total") or last_raw_pl.get("control_total") or last_raw_pl.get("secondary_expected_total")
    sec_src = (
        ec.ExpectedTotalSource.SOURCE_CONTROL_TOTAL if last_raw_pl.get("control_total") is not None
        else (ec.ExpectedTotalSource.SOURCE_MANIFEST if sec_tot is not None else ec.ExpectedTotalSource.UNKNOWN)
    )

    # 2. Expected Total Estimation (Agent 3)
    if use_expected_total_estimator:
        est = et.estimate_expected_total(
            reported_total=reported_total,
            reported_source=reported_source,
            secondary_total=sec_tot,
            secondary_source=sec_src,
            historical_batches=historical_batches,
            loaded_rows=latest_p.loaded_rows,
            completed_flag=latest_p.completed_flag,
            target_date=observed_for,
            holidays=holidays,
            metadata_stale=qa.metadata_stale,
            adaptive=use_adaptive_total_estimation,
            cfg=s3,
        )
    else:
        if reported_total is None or reported_total <= 0:
            est = ec.ExpectedTotalEstimate(
                point_estimate=None, lower_bound=None, upper_bound=None,
                estimate_source=ec.ExpectedTotalSource.UNKNOWN, confidence_level="NONE",
                quality_status=ec.InputQualityStatus.INSUFFICIENT,
                reason_codes=[ec.EtaReasonCode.INSUFFICIENT_HISTORY],
            )
        else:
            est = ec.ExpectedTotalEstimate(
                point_estimate=float(reported_total),
                lower_bound=float(reported_total),
                upper_bound=float(reported_total),
                estimate_source=reported_source,
                confidence_level="HIGH",
                quality_status=qa.status,
            )

    if est.point_estimate is None:
        rcs = list(dict.fromkeys(qa.reason_codes + est.reason_codes + [ec.EtaReasonCode.INSUFFICIENT_HISTORY]))
        return {
            "status": "UNAVAILABLE",
            "score": None,
            "bump": False,
            "immediate_trigger": False,
            "trigger_reason": "missing_expected_total",
            "reason_code": ec.EtaReasonCode.INSUFFICIENT_HISTORY,
            "reason_codes": rcs,
            "input_quality_status": ec.InputQualityStatus.INSUFFICIENT,
            "forecast_confidence": "INSUFFICIENT",
            "eta_optimistic_finish_min": None,
            "eta_central_finish_min": None,
            "eta_conservative_finish_min": None,
            "sla_slack_central_min": None,
            "intervention_remaining_min": None,
            "expected_total_estimate": est,
            "batch_condition": "insufficient_data",
            "detail": f"[SPM03:UNAVAILABLE] thiếu expected_total (reasons={rcs})",
        }

    # 3. Evaluate Central, Optimistic (lower_bound), and Conservative (upper_bound) ETAs
    def _eval_at(target_tot: float) -> dict[str, Any]:
        return eta_strategy.evaluate_eta_decision(
            sanitized_rows,
            observed_for=observed_for,
            deadline_hm=deadline_hm,
            deadline_day_offset=deadline_day_offset,
            expected_total=target_tot,
            strategy=strategy,
            historical_batches=historical_batches,
            ml_model=ml_model,
            hybrid_cfg=hybrid_cfg,
            parity_cfg=parity_cfg,
            consecutive_n=consecutive_n,
            recovery_aware=recovery_aware,
        )

    central_dec = _eval_at(float(est.point_estimate))
    opt_dec = _eval_at(float(est.lower_bound)) if (est.lower_bound is not None and est.lower_bound != est.point_estimate) else central_dec
    cons_dec = _eval_at(float(est.upper_bound)) if (est.upper_bound is not None and est.upper_bound != est.point_estimate) else central_dec

    clk = central_dec["clock"]
    fixed_sla = float(clk["fixed_sla_min"])
    elapsed = float(clk["elapsed_min"])
    time_left = max(0.0, fixed_sla - elapsed)

    c_fin = central_dec["model_prediction"].get("predicted_finish_min")
    o_fin = opt_dec["model_prediction"].get("predicted_finish_min")
    k_fin = cons_dec["model_prediction"].get("predicted_finish_min")
    slack_c = round(fixed_sla - float(c_fin), 2) if c_fin is not None else None

    status = central_dec["status"]
    immediate = bool(central_dec["immediate_trigger"])
    trig_reason = str(central_dec["trigger_reason"])
    batch_cond = str(central_dec["batch_condition"])
    reasons: list[str] = list(dict.fromkeys(qa.reason_codes + est.reason_codes))
    primary_rc = ec.EtaReasonCode.ON_TRACK

    # 4. 10-Case Uncertainty-Aware Decision Matrix
    if status == "UNAVAILABLE":
        primary_rc = ec.EtaReasonCode.INPUT_QUALITY_INVALID
    elif batch_cond == "stalled":
        primary_rc = ec.EtaReasonCode.PROGRESS_STALLED
        # Never downgrade confirmed stall!
    elif elapsed >= fixed_sla and latest_p.completed_flag is not True:
        # Actual SLA violation (distinct from predictive warning!)
        status = "FAIL"
        immediate = True
        trig_reason = "actual_sla_breached"
        primary_rc = ec.EtaReasonCode.SLA_BREACH_CONFIRMED
    elif (
        use_uncertainty_aware_eta
        and 0.0 < time_left <= float(s3["near_sla_window_min"])
        and len(sanitized_progs) < int(s3["min_checkpoints_near_sla"])
    ):
        # Case 10: Approaching deadline without enough checkpoints -> never blindly PASS!
        primary_rc = ec.EtaReasonCode.INSUFFICIENT_CHECKPOINTS_NEAR_SLA
        if k_fin is not None and float(k_fin) > fixed_sla:
            status = "WARN"
            immediate = True
            trig_reason = "near_sla_insufficient_checkpoints"
        elif status == "PASS":
            status = "RISK_MONITOR"
    elif status == "RISK_MONITOR":
        primary_rc = ec.EtaReasonCode.RECOVERY_IN_PROGRESS
    elif c_fin is not None and o_fin is not None and k_fin is not None:
        o_late = float(o_fin) > fixed_sla
        c_late = float(c_fin) > fixed_sla
        k_late = float(k_fin) > fixed_sla

        if o_late:
            # Case 4: Even optimistic ETA breaches deadline -> confirmed high-risk breach (never downgrade!)
            primary_rc = ec.EtaReasonCode.SLA_BREACH_CONFIRMED
        elif c_late:
            # Case 3: Central ETA breaches deadline
            primary_rc = ec.EtaReasonCode.SLA_BREACH_LIKELY
            if (
                use_uncertainty_aware_eta
                and est.source_conflict
                and est.confidence_level == "LOW"
                and not use_adaptive_total_estimation
                and time_left > float(s3["near_sla_window_min"])
                and str(s3.get("uncertainty_policy_mode", "shadow")) == "active"
                and not immediate
            ):
                # Case 8: Untrusted conflicting metadata far from deadline -> defer to RISK_MONITOR
                status = "RISK_MONITOR"
                trig_reason = "uncertain_conflicting_metadata"
                primary_rc = ec.EtaReasonCode.TOTAL_SOURCE_CONFLICT
        elif k_late:
            # Case 2: Only conservative ETA breaches deadline!
            if (
                use_uncertainty_aware_eta
                and est.source_conflict
                and (est.conflict_ratio is not None and est.conflict_ratio < -float(s3["conflict_rel_threshold"]))
                and time_left <= 90.0
                and (float(k_fin) - fixed_sla) >= 8.0
            ):
                # Under-estimated source total detected vs history near deadline -> guard P1!
                status = "WARN"
                immediate = time_left <= 45.0
                trig_reason = "conservative_underestimate_p1_guard"
                primary_rc = ec.EtaReasonCode.TOTAL_SOURCE_CONFLICT
            elif use_uncertainty_aware_eta and status == "PASS":
                status = "RISK_MONITOR"
                trig_reason = "conservative_breach_risk_monitor"
                primary_rc = ec.EtaReasonCode.TOTAL_ESTIMATE_UNCERTAIN
            else:
                primary_rc = ec.EtaReasonCode.ON_TRACK
        else:
            # Case 1: All three ETAs before deadline!
            primary_rc = ec.EtaReasonCode.ON_TRACK
    elif status in ("WARN", "FAIL"):
        primary_rc = ec.EtaReasonCode.SLA_BREACH_LIKELY

    if primary_rc not in reasons:
        reasons.insert(0, primary_rc)

    # Forecast confidence merges input quality + estimator confidence + ETA model confidence
    if qa.status in (ec.InputQualityStatus.INVALID, ec.InputQualityStatus.INSUFFICIENT):
        f_conf = "INSUFFICIENT"
    elif est.confidence_level == "LOW" or qa.status in (ec.InputQualityStatus.STALE, ec.InputQualityStatus.INCONSISTENT):
        f_conf = "LOW"
    elif est.confidence_level == "MEDIUM" or qa.status == ec.InputQualityStatus.DEGRADED:
        f_conf = "MEDIUM"
    else:
        f_conf = "HIGH"

    det_msg = (
        f"[SPM03:{central_dec['model_prediction'].get('selected_method')}] "
        f"rc={primary_rc} est={est.point_estimate} [{est.lower_bound},{est.upper_bound}] "
        f"eta_fin={o_fin}/{c_fin}/{k_fin} (sla={fixed_sla}) conf={f_conf} qa={qa.status}"
    )

    return {
        "clock": clk,
        "model_prediction": central_dec["model_prediction"],
        "status": status,
        "score": central_dec.get("score"),
        "bump": status == "FAIL",
        "immediate_trigger": immediate,
        "trigger_reason": trig_reason,
        "consecutive_n": int(consecutive_n),
        "batch_condition": batch_cond,
        "reason_code": primary_rc,
        "reason_codes": reasons,
        "input_quality_status": qa.status,
        "forecast_confidence": f_conf,
        "eta_optimistic_finish_min": o_fin,
        "eta_central_finish_min": c_fin,
        "eta_conservative_finish_min": k_fin,
        "sla_slack_central_min": slack_c,
        "intervention_remaining_min": round(time_left, 2),
        "expected_total_estimate": est,
        "effective_expected_total": est.point_estimate,
        "detail": det_msg,
    }
