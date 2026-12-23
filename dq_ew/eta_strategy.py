"""SP-M02 Agent 3 — Configurable Hybrid ETA, Stall Detection & Empirical Calibration.

Design constraints (F-43, F-46):
  - Strictly uses ONLY features observable at prediction time t (current rate,
    rolling median rate, smoothed rate, volatility, acceleration, elapsed time,
    progress_pct, remaining_rows, checkpoint_gap, stalled_duration, and
    past completed historical batches).
  - NEVER routes by batch archetype name, scenario ID, or ground truth.
  - Separates:
      (1) ETA Completion Time Regression (eta_remaining_min, None when stalled/insufficient)
      (2) SLA Breach Risk Score (uncalibrated risk_score vs empirically calibrated probability)
      (3) Dedicated Stall Detection (stall_detected=True, low-confidence ETA)
      (4) Walk-forward OOS P1-safe gating for MLEtaPredictor (never MAE-only!)
"""
from __future__ import annotations

import math
import statistics as st
from datetime import datetime, timedelta
from typing import Any

import detect
import ml_layer


DEFAULT_HYBRID_CFG = {
    "stall_rate_threshold": 5.0,
    "stall_min_duration_min": 25.0,
    "slow_tail_progress_trigger": 0.45,
    "deceleration_ratio_trigger": 0.55,
    "early_warmup_progress_max": 0.35,
    "recovery_accel_ratio": 1.35,
    "rolling_window": 3,
    "ml_oos_cv_min_batches": 12,
}


def extract_eta_features(
    checkpoints_so_far: list[dict[str, Any]],
    *,
    expected_total: float | None,
    fixed_sla_min: float,
    historical_batches: list[dict[str, Any]] | None = None,
    cfg: dict[str, Any] | None = None,
    expected_step_min: float = 30.0,
) -> dict[str, Any]:
    """Extract strictly causal features observable up to the latest checkpoint t."""
    c = {**DEFAULT_HYBRID_CFG, **(cfg or {})}
    if not checkpoints_so_far or expected_total is None or expected_total <= 0 or fixed_sla_min <= 0:
        return {"insufficient_data": True, "unavailable_reason": "missing_checkpoints_or_target"}

    cur = checkpoints_so_far[-1]
    if cur.get("loaded") is None or cur.get("rate_per_s") is None or cur.get("elapsed_min") is None:
        return {"insufficient_data": True, "unavailable_reason": "missing_required_checkpoint_fields"}

    raw_rates = [float(cp["rate_per_s"]) for cp in checkpoints_so_far if cp.get("rate_per_s") is not None]
    if not raw_rates:
        return {"insufficient_data": True, "unavailable_reason": "missing_rate_values"}
    raw_current_rate = float(cur["rate_per_s"])
    negative_rate_detected = raw_current_rate < 0.0
    rates = [max(0.0, r) for r in raw_rates]
    current_rate = rates[-1]
    w = max(1, int(c["rolling_window"]))
    rolling_median_rate = st.median(rates[-w:])
    smoothed_rate = detect.smoothed_rate(rates, alpha=0.3, cv_trigger=0.3)

    mean_r = st.fmean(rates)
    rate_volatility = (st.pstdev(rates) / mean_r) if (len(rates) > 1 and mean_r > 0) else 0.0

    prev_rate = rates[-2] if len(rates) >= 2 else current_rate
    init_rate = st.fmean(rates[: max(1, min(2, len(rates)))])
    step_accel = (current_rate - prev_rate) / max(prev_rate, 1e-6) if len(rates) >= 2 else 0.0
    rate_vs_init = current_rate / max(init_rate, 1e-6) if init_rate > 0 else 1.0

    # Cumulative linear slope of rate across observed checkpoints (positive = accelerating warm-up)
    if len(rates) >= 2:
        rate_slope_per_step = (rates[-1] - rates[0]) / float(len(rates) - 1)
        rate_trend_ratio = (rates[-1] / max(rates[0], 1e-6)) if rates[0] > 0 else 1.0
    else:
        rate_slope_per_step = 0.0
        rate_trend_ratio = 1.0

    elapsed_min = max(0.0, float(cur["elapsed_min"]))
    loaded = max(0.0, float(cur["loaded"]))
    batch_completed = loaded >= float(expected_total)
    progress_pct = max(0.0, min(1.0, loaded / max(float(expected_total), 1.0)))
    remaining_rows = max(0.0, float(expected_total) - loaded)

    if len(checkpoints_so_far) >= 2:
        prev_el = max(0.0, float(checkpoints_so_far[-2].get("elapsed_min") or 0.0))
        checkpoint_gap_min = max(0.0, elapsed_min - prev_el)
        missing_checkpoint_detected = checkpoint_gap_min > (expected_step_min * 1.8)
    else:
        checkpoint_gap_min = elapsed_min
        missing_checkpoint_detected = False

    # Required average rate to meet deadline from now
    time_left_to_sla_min = float(fixed_sla_min) - elapsed_min
    required_rate_to_sla = (
        (remaining_rows / max(time_left_to_sla_min * 60.0, 1.0))
        if (remaining_rows > 0 and time_left_to_sla_min > 0)
        else (math.inf if remaining_rows > 0 else 0.0)
    )

    # Compute consecutive stalled duration strictly from checkpoints <= t
    stall_th = float(c["stall_rate_threshold"])
    stalled_duration_min = 0.0
    for idx in range(len(checkpoints_so_far) - 1, -1, -1):
        cp_i = checkpoints_so_far[idx]
        r_i = max(0.0, float(cp_i.get("rate_per_s") or 0.0))
        prev_el_i = float(checkpoints_so_far[idx - 1].get("elapsed_min") or 0.0) if idx > 0 else 0.0
        prev_ld_i = float(checkpoints_so_far[idx - 1].get("loaded") or 0.0) if idx > 0 else 0.0
        dt_i = max(0.0, float(cp_i.get("elapsed_min") or 0.0) - prev_el_i)
        eff_delta_rate = ((float(cp_i.get("loaded") or 0.0) - prev_ld_i) / max(dt_i * 60.0, 1.0)) if dt_i > 0 else r_i
        if r_i <= stall_th or eff_delta_rate <= stall_th:
            stalled_duration_min += dt_i
        else:
            break

    # Causal historical similarity lookup (past completed batches ONLY, matched by progress & rate band)
    hist_similar_rem: list[float] = []
    hist_tail_ratios: list[float] = []
    hist_early_recovery_count = 0
    hist_early_slow_total = 0
    hist_median_mid_rate_vals: list[float] = []
    hist_late_rates: list[float] = []
    hist_completion_durations: list[float] = []
    if historical_batches:
        for hb in historical_batches:
            cps_h = hb.get("checkpoints") or []
            if len(cps_h) < 3:
                continue
            fin_h = float(hb.get("actual_finish_min") or cps_h[-1].get("elapsed_min") or 0.0)
            if fin_h > 0:
                hist_completion_durations.append(fin_h)
            early_r = [float(x.get("rate_per_s") or 0.0) for x in cps_h if (float(x.get("loaded") or 0.0) / max(float(x.get("total") or 1.0), 1.0)) < 0.55]
            mid_r = [float(x.get("rate_per_s") or 0.0) for x in cps_h if 0.30 <= (float(x.get("loaded") or 0.0) / max(float(x.get("total") or 1.0), 1.0)) <= 0.75]
            late_r = [float(x.get("rate_per_s") or 0.0) for x in cps_h if (float(x.get("loaded") or 0.0) / max(float(x.get("total") or 1.0), 1.0)) >= 0.55]
            if mid_r:
                hist_median_mid_rate_vals.append(st.median(mid_r))
            if late_r:
                hist_late_rates.extend(r for r in late_r if r > 0)
            if early_r and late_r and st.fmean(early_r) > 0:
                hist_tail_ratios.append(st.fmean(late_r) / st.fmean(early_r))
            # Check empirical historical recovery rate for runs that started below required speed in first 60 min
            first_cp = cps_h[0]
            first_tot = max(float(first_cp.get("total") or 1.0), 1.0)
            first_r = float(first_cp.get("rate_per_s") or 0.0)
            first_el = float(first_cp.get("elapsed_min") or 0.0)
            if first_el <= 65.0 and first_r > stall_th and first_el + ((max(0.0, first_tot - float(first_cp.get("loaded") or 0.0)) / first_r) / 60.0) > fixed_sla_min:
                hist_early_slow_total += 1
                if fin_h <= fixed_sla_min:
                    hist_early_recovery_count += 1
            # Match checkpoints at similar progress (+/- 0.14) and scale-normalized rate (handles batch size changes!)
            cur_norm_rate = current_rate / max(float(expected_total), 1.0)
            for x in cps_h[:-1]:
                tot_h = max(float(x.get("total") or 1.0), 1.0)
                p_h = float(x.get("loaded") or 0.0) / tot_h
                r_h = max(0.0, float(x.get("rate_per_s") or 0.0))
                h_norm_rate = r_h / tot_h
                if abs(p_h - progress_pct) <= 0.14 and (
                    (current_rate <= stall_th and r_h <= stall_th)
                    or (current_rate > stall_th and 0.65 * cur_norm_rate <= h_norm_rate <= 1.55 * cur_norm_rate)
                ):
                    hist_similar_rem.append(float(x.get("actual_remaining_min") or 0.0))

    hist_recovery_rate = (
        round(hist_early_recovery_count / hist_early_slow_total, 4)
        if hist_early_slow_total >= 3
        else None
    )
    hist_p90_late_rate = (
        round(sorted(hist_late_rates)[int(0.90 * (len(hist_late_rates) - 1))], 4)
        if len(hist_late_rates) >= 5
        else None
    )

    return {
        "insufficient_data": False,
        "unavailable_reason": None,
        "raw_current_rate": raw_current_rate,
        "negative_rate_detected": negative_rate_detected,
        "batch_completed": batch_completed,
        "current_rate": current_rate,
        "rolling_median_rate": rolling_median_rate,
        "smoothed_rate": smoothed_rate,
        "rate_volatility": rate_volatility,
        "step_accel": step_accel,
        "rate_vs_init": rate_vs_init,
        "rate_slope_per_step": rate_slope_per_step,
        "rate_trend_ratio": rate_trend_ratio,
        "n_checkpoints": len(checkpoints_so_far),
        "elapsed_min": elapsed_min,
        "progress_pct": progress_pct,
        "remaining_rows": remaining_rows,
        "checkpoint_gap_min": checkpoint_gap_min,
        "missing_checkpoint_detected": missing_checkpoint_detected,
        "stalled_duration_min": stalled_duration_min,
        "fixed_sla_min": fixed_sla_min,
        "time_left_to_sla_min": time_left_to_sla_min,
        "required_rate_to_sla": required_rate_to_sla,
        "hist_similar_count": len(hist_similar_rem),
        "hist_similar_median_rem": st.median(hist_similar_rem) if len(hist_similar_rem) >= 3 else None,
        "hist_similar_p80_rem": sorted(hist_similar_rem)[int(0.8 * (len(hist_similar_rem) - 1))] if len(hist_similar_rem) >= 5 else None,
        "hist_tail_ratio_median": st.median(hist_tail_ratios) if len(hist_tail_ratios) >= 4 else None,
        "hist_median_mid_rate": st.median(hist_median_mid_rate_vals) if len(hist_median_mid_rate_vals) >= 3 else None,
        "hist_p90_late_rate": hist_p90_late_rate,
        "hist_median_duration_min": st.median(hist_completion_durations) if len(hist_completion_durations) >= 3 else None,
        "hist_recovery_rate": hist_recovery_rate,
        "hist_early_slow_total": hist_early_slow_total,
        "is_weekend": bool(cur.get("is_weekend", False)),
    }


def fit_oos_gated_ml_eta(
    train_batches: list[dict[str, Any]],
    *,
    fixed_sla_min: float = 240.0,
    min_batches: int = 12,
) -> dict[str, Any]:
    """Fit MLEtaPredictor with walk-forward OOS CV gating on BOTH MAE and P1 breach safety.

    ML is activated ONLY when OOS CV shows:
      1. oos_ml_mae < oos_lin_mae
      2. oos_ml_p1_missed_rate <= oos_lin_p1_missed_rate (NEVER degrades P1 safety!)
    """
    if len(train_batches) < min_batches:
        return {"model": None, "active": False, "reason": f"insufficient_batches<{min_batches}"}

    split = max(10, int(len(train_batches) * 0.65))
    cv_train, cv_val = train_batches[:split], train_batches[split:]
    if len(cv_val) < 3:
        return {"model": None, "active": False, "reason": "insufficient_val_batches"}

    def _to_samples(blist: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for b in blist:
            for cp in b.get("checkpoints", [])[:-1]:
                r = float(cp.get("rate_per_s") or 0.0)
                if r <= 0:
                    continue
                tot = max(float(cp.get("total") or 1.0), 1.0)
                out.append({
                    "batch_id": b["batch_id"],
                    "elapsed_min": float(cp["elapsed_min"]),
                    "progress_pct": float(cp["loaded"]) / tot,
                    "remaining_rows": max(0.0, tot - float(cp["loaded"])),
                    "rate_per_s": r,
                    "is_weekend": bool(cp.get("is_weekend", False)),
                    "actual_remaining_min": float(cp["actual_remaining_min"]),
                })
        return out

    cv_model = ml_layer.MLEtaPredictor(min_batches=10).fit(_to_samples(cv_train))
    if not cv_model.active:
        return {"model": None, "active": False, "reason": "base_ml_inactive"}

    lin_errs, ml_errs = [], []
    lin_p1_fn = ml_p1_fn = p1_tot = 0
    for b in cv_val:
        actual_breach = bool(b.get("actual_finish_min", 0.0) > fixed_sla_min)
        for cp in b.get("checkpoints", [])[:-1]:
            if float(cp["elapsed_min"]) >= fixed_sla_min:
                continue
            r = max(float(cp.get("rate_per_s") or 0.0), 1e-6)
            tot = max(float(cp.get("total") or 1.0), 1.0)
            rem_rows = max(0.0, tot - float(cp["loaded"]))
            lin_rem = (rem_rows / r) / 60.0
            # Predict via weights directly without needing datetime parsing
            x = cv_model._features(float(cp["elapsed_min"]), float(cp["loaded"]) / tot, rem_rows, r, bool(cp.get("is_weekend", False)))
            ml_rem = max(0.0, sum(w * xi for w, xi in zip(cv_model.weights, x)))
            lin_errs.append(abs(lin_rem - float(cp["actual_remaining_min"])))
            ml_errs.append(abs(ml_rem - float(cp["actual_remaining_min"])))
            if actual_breach:
                p1_tot += 1
                if float(cp["elapsed_min"]) + lin_rem <= fixed_sla_min:
                    lin_p1_fn += 1
                if float(cp["elapsed_min"]) + ml_rem <= fixed_sla_min:
                    ml_p1_fn += 1

    if not lin_errs:
        return {"model": None, "active": False, "reason": "no_cv_val_points"}

    oos_lin_mae = st.fmean(lin_errs)
    oos_ml_mae = st.fmean(ml_errs)
    oos_lin_p1_miss = (lin_p1_fn / p1_tot) if p1_tot else 0.0
    oos_ml_p1_miss = (ml_p1_fn / p1_tot) if p1_tot else 0.0

    # Strict dual gate: MUST improve MAE AND MUST NOT worsen P1 missed rate!
    approved = (oos_ml_mae < oos_lin_mae) and (oos_ml_p1_miss <= oos_lin_p1_miss)
    if not approved:
        return {
            "model": None,
            "active": False,
            "reason": f"oos_gate_rejected(ml_mae={oos_ml_mae:.2f},lin_mae={oos_lin_mae:.2f},ml_p1_miss={oos_ml_p1_miss:.3f},lin_p1_miss={oos_lin_p1_miss:.3f})",
            "oos_lin_mae": round(oos_lin_mae, 4),
            "oos_ml_mae": round(oos_ml_mae, 4),
            "oos_lin_p1_miss": round(oos_lin_p1_miss, 4),
            "oos_ml_p1_miss": round(oos_ml_p1_miss, 4),
        }

    # Refit on full training split (never touching holdout/test!)
    final_model = ml_layer.MLEtaPredictor(min_batches=10).fit(_to_samples(train_batches))
    return {
        "model": final_model if final_model.active else None,
        "active": bool(final_model.active),
        "reason": "oos_dual_gate_approved",
        "oos_lin_mae": round(oos_lin_mae, 4),
        "oos_ml_mae": round(oos_ml_mae, 4),
        "oos_lin_p1_miss": round(oos_lin_p1_miss, 4),
        "oos_ml_p1_miss": round(oos_ml_p1_miss, 4),
    }


def predict_eta_strategy(
    checkpoints_so_far: list[dict[str, Any]],
    *,
    expected_total: float | None,
    fixed_sla_min: float,
    strategy: str = "hybrid_eta",
    historical_batches: list[dict[str, Any]] | None = None,
    ml_model: ml_layer.MLEtaPredictor | None = None,
    cfg: dict[str, Any] | None = None,
    allow_ml_fallback: bool = True,
) -> dict[str, Any]:
    """Evaluate a configurable ETA candidate strategy strictly from observable features at t.

    SP-M02.1 (F-48):
      - Every strategy defines its own explicit stall and availability contract.
      - Whenever ETA is available, predicted_finish_min and breach_predicted are ALWAYS
        computed consistently (elapsed_min + eta_remaining_min > fixed_sla_min).
      - A shared stall_detected indicator NEVER suppresses breach_predicted for another strategy.
      - When data/rate is missing, negative, or zero (without a dedicated stall alert),
        returns explicit status='UNAVAILABLE', available=False, breach_predicted=None
        (NEVER silently defaults to breach_predicted=False / PASS).
    """
    c = {**DEFAULT_HYBRID_CFG, **(cfg or {})}
    feat = extract_eta_features(
        checkpoints_so_far,
        expected_total=expected_total,
        fixed_sla_min=fixed_sla_min,
        historical_batches=historical_batches,
        cfg=c,
    )

    def _unavailable(reason: str, conf: str, stall_policy: str, sel: str = "unavailable") -> dict[str, Any]:
        return {
            "strategy": strategy,
            "selected_method": sel,
            "strategy_stall_policy": stall_policy,
            "available": False,
            "availability_state": "UNAVAILABLE",
            "unavailable_reason": reason,
            "stall_detected": False,
            "eta_remaining_min": None,
            "predicted_finish_min": None,
            "eta_confidence": conf,
            "late_margin_min": None,
            "breach_predicted": None,
            "breach_risk_score": None,
            "status": "UNAVAILABLE",
            "features": feat,
        }

    stall_policies = {
        "linear_eta": "extrapolate_rate",
        "smoothed_eta": "extrapolate_smoothed_rate",
        "robust_rolling_median_eta": "extrapolate_median_rate",
        "stall_detector": "separate_stall_alert",
        "ml_eta": "ml_regression",
        "hybrid_eta": "separate_stall_alert",
    }
    if strategy not in stall_policies:
        raise ValueError(f"Unknown ETA strategy: {strategy}")
    stall_policy = stall_policies[strategy]

    if feat.get("insufficient_data"):
        return _unavailable(
            str(feat.get("unavailable_reason") or "insufficient_data"),
            "INSUFFICIENT_DATA",
            stall_policy,
            sel="insufficient_data",
        )

    if feat.get("negative_rate_detected"):
        return _unavailable(
            "negative_rate",
            "UNAVAILABLE_NEGATIVE_RATE",
            stall_policy,
            sel=f"{strategy}_invalid_rate",
        )

    rem_rows = feat["remaining_rows"]
    elapsed = feat["elapsed_min"]
    cur_r = feat["current_rate"]
    sm_r = feat["smoothed_rate"]
    med_r = feat["rolling_median_rate"]

    # Already completed batch: exact deterministic finish time, no stall or extrapolation needed
    if feat.get("batch_completed") or rem_rows <= 0.0:
        late_margin = elapsed - float(fixed_sla_min)
        breach_pred = late_margin > 0.0
        margin_clamped = max(-180.0, min(180.0, late_margin))
        risk_score = round(1.0 / (1.0 + math.exp(-margin_clamped / 25.0)), 4)
        return {
            "strategy": strategy,
            "selected_method": "batch_completed",
            "strategy_stall_policy": stall_policy,
            "available": True,
            "availability_state": "AVAILABLE",
            "unavailable_reason": None,
            "stall_detected": False,
            "eta_remaining_min": 0.0,
            "predicted_finish_min": round(elapsed, 2),
            "eta_confidence": "COMPLETED",
            "late_margin_min": round(late_margin, 2),
            "breach_predicted": breach_pred,
            "breach_risk_score": risk_score,
            "status": "FAIL" if breach_pred else "PASS",
            "features": feat,
        }

    stall_th = float(c["stall_rate_threshold"])
    stall_dur_th = float(c["stall_min_duration_min"])
    stall_detected = (cur_r <= stall_th) or (feat["stalled_duration_min"] >= stall_dur_th)

    def _rem_from_rate(rate: float) -> float | None:
        if rate <= 1e-6:
            return None
        return (rem_rows / rate) / 60.0

    lin_rem = _rem_from_rate(cur_r)
    sm_rem = _rem_from_rate(sm_r)
    med_rem = _rem_from_rate(med_r)

    ml_rem = None
    if ml_model is not None and ml_model.active and ml_model.weights is not None and cur_r > 1e-6:
        x = ml_model._features(elapsed, feat["progress_pct"], rem_rows, cur_r, feat["is_weekend"])
        ml_rem = max(0.0, sum(w * xi for w, xi in zip(ml_model.weights, x)))

    selected = strategy
    eta_rem: float | None = None
    confidence = "HIGH"
    uses_dedicated_stall = False

    if strategy == "linear_eta":
        eta_rem = lin_rem
        if eta_rem is None:
            return _unavailable("zero_current_rate", "UNAVAILABLE_ZERO_RATE", stall_policy, sel="linear_eta")
    elif strategy == "smoothed_eta":
        eta_rem = sm_rem
        if eta_rem is None:
            return _unavailable("zero_smoothed_rate", "UNAVAILABLE_ZERO_RATE", stall_policy, sel="smoothed_eta")
    elif strategy == "robust_rolling_median_eta":
        eta_rem = med_rem
        if eta_rem is None:
            return _unavailable("zero_rolling_median_rate", "UNAVAILABLE_ZERO_RATE", stall_policy, sel="robust_rolling_median_eta")
    elif strategy == "stall_detector":
        if stall_detected:
            uses_dedicated_stall = True
            eta_rem = None
            confidence = "LOW_STALLED"
        else:
            eta_rem = med_rem
            if eta_rem is None:
                return _unavailable("zero_rolling_median_rate", "UNAVAILABLE_ZERO_RATE", stall_policy, sel="stall_detector")
    elif strategy == "ml_eta":
        if ml_rem is not None:
            eta_rem = ml_rem
        elif allow_ml_fallback and sm_rem is not None:
            eta_rem = sm_rem
            confidence = "FALLBACK_SMOOTHED"
        else:
            return _unavailable(
                "ml_model_or_rate_unavailable",
                "UNAVAILABLE_ML_MODEL",
                stall_policy,
                sel="ml_eta",
            )
    elif strategy == "hybrid_eta":
        # Purely observable-feature routing (F-43: zero archetype / scenario / GT knowledge!)
        if stall_detected:
            uses_dedicated_stall = True
            selected = "stall_detector"
            eta_rem = None
            confidence = "LOW_STALLED"
        elif (
            feat["progress_pct"] >= float(c["slow_tail_progress_trigger"])
            and feat["rate_vs_init"] <= float(c["deceleration_ratio_trigger"])
        ):
            selected = "deceleration_current_rate"
            eta_rem = lin_rem
            confidence = "MEDIUM_DECELERATING"
        elif (
            feat["n_checkpoints"] >= 2
            and feat["rate_vs_init"] >= 1.50
            and feat["step_accel"] >= 0.35
        ):
            # Symmetric to deceleration_current_rate: when observed throughput accelerates sharply
            # (+50% vs initial rate), avoid 60m smoothing lag from old warm-up checkpoints!
            selected = "acceleration_current_rate"
            eta_rem = lin_rem
            confidence = "MEDIUM_ACCELERATING"
        elif (
            feat["progress_pct"] <= float(c["early_warmup_progress_max"])
            and (
                feat["step_accel"] >= (float(c["recovery_accel_ratio"]) - 1.0)
                or (feat["hist_similar_median_rem"] is not None and (elapsed + feat["hist_similar_median_rem"]) < fixed_sla_min - 15.0)
            )
        ):
            selected = "early_warmup_historical_blend"
            hist_rem = feat["hist_similar_median_rem"]
            if hist_rem is not None and med_rem is not None:
                eta_rem = 0.65 * hist_rem + 0.35 * med_rem
            else:
                eta_rem = lin_rem
            confidence = "MEDIUM_EARLY_WARMUP"
        elif (
            feat["hist_similar_p80_rem"] is not None
            and feat["progress_pct"] >= 0.40
            and feat.get("hist_tail_ratio_median") is not None
            and float(feat["hist_tail_ratio_median"]) < 0.75
        ):
            # Only apply historical tail guard when typical past batches genuinely decelerate in tail
            # (prevents mixed historical outliers from inflating healthy on-time runs!)
            base_rem = med_rem if feat["rate_volatility"] > 0.25 else sm_rem
            if base_rem is not None and feat["hist_similar_p80_rem"] > base_rem * 1.25:
                selected = "historical_tail_guard"
                eta_rem = 0.55 * feat["hist_similar_p80_rem"] + 0.45 * base_rem
                confidence = "MEDIUM_TAIL_GUARD"
            else:
                selected = "robust_rolling_median" if feat["rate_volatility"] > 0.25 else "smoothed_eta"
                eta_rem = base_rem
        else:
            selected = "robust_rolling_median" if feat["rate_volatility"] > 0.25 else "smoothed_eta"
            eta_rem = med_rem if feat["rate_volatility"] > 0.25 else sm_rem

        if not uses_dedicated_stall and eta_rem is None:
            return _unavailable("zero_effective_rate", "UNAVAILABLE_ZERO_RATE", stall_policy, sel=selected)

    if uses_dedicated_stall:
        # Dedicated stall branch: never fabricate 5000-min ETA, flag breach risk explicitly
        late_margin = 90.0
        breach_pred = True
        predicted_finish_min = None
        availability_state = "STALLED_UNAVAILABLE"
        status = "FAIL" if feat["stalled_duration_min"] >= 45.0 else "WARN"
    else:
        assert eta_rem is not None
        predicted_finish_min = elapsed + eta_rem
        late_margin = predicted_finish_min - float(fixed_sla_min)
        breach_pred = late_margin > 0.0
        availability_state = "AVAILABLE"
        if feat.get("missing_checkpoint_detected") and confidence == "HIGH":
            confidence = "MEDIUM_CHECKPOINT_GAP"
        status = "WARN" if breach_pred else "PASS"

    # F-46: Explicitly named uncalibrated `breach_risk_score` (NOT called calibrated probability!)
    margin_clamped = max(-180.0, min(180.0, float(late_margin)))
    risk_score = round(1.0 / (1.0 + math.exp(-margin_clamped / 25.0)), 4)

    return {
        "strategy": strategy,
        "selected_method": selected,
        "strategy_stall_policy": stall_policy,
        "available": eta_rem is not None,
        "availability_state": availability_state,
        "unavailable_reason": "stalled_near_zero_rate" if uses_dedicated_stall else None,
        "stall_detected": stall_detected,
        "eta_remaining_min": round(eta_rem, 2) if eta_rem is not None else None,
        "predicted_finish_min": round(predicted_finish_min, 2) if predicted_finish_min is not None else None,
        "eta_confidence": confidence,
        "late_margin_min": round(float(late_margin), 2),
        "breach_predicted": breach_pred,
        "breach_risk_score": risk_score,
        "status": status,
        "features": feat,
    }


class EmpiricalRiskCalibrator:
    """Simple pure-stdlib Platt (logistic) calibrator fitted strictly on validation split (F-46)."""

    def __init__(self) -> None:
        self.a = 1.0
        self.b = 0.0
        self.fitted = False

    @staticmethod
    def _logit(p: float) -> float:
        p_c = max(1e-5, min(1.0 - 1e-5, float(p)))
        return math.log(p_c / (1.0 - p_c))

    def fit(self, risk_scores: list[float], y_true: list[int], epochs: int = 250, lr: float = 0.05) -> "EmpiricalRiskCalibrator":
        if len(risk_scores) < 10 or len(set(y_true)) < 2:
            self.fitted = False
            return self
        xs = [self._logit(s) for s in risk_scores]
        a, b = 1.0, 0.0
        n = float(len(xs))
        for _ in range(epochs):
            ga = gb = 0.0
            for xi, yi in zip(xs, y_true):
                z = max(-30.0, min(30.0, a * xi + b))
                pi = 1.0 / (1.0 + math.exp(-z))
                diff = pi - yi
                ga += diff * xi
                gb += diff
            a -= lr * (ga / n + 0.01 * (a - 1.0))
            b -= lr * (gb / n + 0.01 * b)
        self.a, self.b = a, b
        self.fitted = True
        return self

    def predict_probability(self, risk_score: float) -> float:
        if not self.fitted:
            return round(max(0.0, min(1.0, float(risk_score))), 4)
        z = max(-30.0, min(30.0, self.a * self._logit(risk_score) + self.b))
        return round(1.0 / (1.0 + math.exp(-z)), 4)


def calibration_metrics(probs: list[float], y_true: list[int], n_bins: int = 10) -> dict[str, Any]:
    """Compute Brier Score, ECE (Expected Calibration Error), and reliability curve bins (F-46)."""
    if not probs or len(probs) != len(y_true):
        return {"n": 0, "brier_score": None, "ece": None, "reliability_curve": []}
    n = len(probs)
    brier = st.fmean((p - y) ** 2 for p, y in zip(probs, y_true))
    bins = []
    ece = 0.0
    for b_idx in range(n_bins):
        lo = b_idx / n_bins
        hi = (b_idx + 1) / n_bins
        in_bin = [
            (p, y) for p, y in zip(probs, y_true)
            if (lo <= p < hi) or (b_idx == n_bins - 1 and p == 1.0)
        ]
        if not in_bin:
            continue
        avg_conf = st.fmean(p for p, _ in in_bin)
        avg_acc = st.fmean(y for _, y in in_bin)
        ece += (len(in_bin) / n) * abs(avg_acc - avg_conf)
        bins.append({
            "bin": f"{lo:.1f}-{hi:.1f}",
            "count": len(in_bin),
            "avg_confidence": round(avg_conf, 4),
            "empirical_positive_rate": round(avg_acc, 4),
        })
    return {
        "n": n,
        "brier_score": round(brier, 4),
        "ece": round(ece, 4),
        "reliability_curve": bins,
    }


def _parse_iso_dt(ts_str: str) -> datetime:
    return datetime.fromisoformat(str(ts_str).replace("Z", "+00:00"))


def resolve_batch_clock_and_checkpoints(
    rows: list[dict[str, Any]],
    *,
    observed_for: str,
    deadline_hm: str,
    deadline_day_offset: int = 1,
    default_batch_start_hm: str = "01:00",
    expected_total: float | None = None,
) -> dict[str, Any]:
    """SP-M02.1 (F-47/F-50): Shared clock, timezone & checkpoint contract for Engine and Benchmark.

    Unifies:
      - batch_started_at (explicit payload > scheduled default_batch_start_hm > first_observed_at)
      - first_observed_at (earliest checkpoint timestamp)
      - deadline (observed_for + deadline_day_offset at deadline_hm, preserving tzinfo)
      - elapsed_min (strictly measured from batch_started_at, NOT first_observed_at!)
      - fixed_sla_min (deadline - batch_started_at)
      - timezone consistency across all timestamps
    """
    if not rows:
        return {"valid": False, "reason": "empty_checkpoints"}

    first_row = rows[0]
    last_row = rows[-1]
    now_dt = _parse_iso_dt(last_row["collected_at"])
    first_obs_dt = _parse_iso_dt(first_row["collected_at"])
    tz = now_dt.tzinfo

    hh_d, mm_d = map(int, str(deadline_hm).split(":"))
    base_date = datetime.fromisoformat(str(observed_for)[:10])
    deadline_dt = (base_date + timedelta(days=int(deadline_day_offset))).replace(
        hour=hh_d, minute=mm_d, second=0, microsecond=0, tzinfo=tz
    )

    explicit_start = None
    for r in rows:
        pl = r.get("payload_dict") or {}
        if pl.get("batch_started_at"):
            explicit_start = _parse_iso_dt(str(pl["batch_started_at"]))
            if explicit_start.tzinfo is None and tz is not None:
                explicit_start = explicit_start.replace(tzinfo=tz)
            break

    if explicit_start is not None:
        batch_start_dt = explicit_start
        start_source = "explicit_payload"
    elif default_batch_start_hm:
        hh_s, mm_s = map(int, str(default_batch_start_hm).split(":"))
        cand = deadline_dt.replace(hour=hh_s, minute=mm_s, second=0, microsecond=0)
        if cand > deadline_dt:
            cand = cand - timedelta(days=1)
        # Only adopt scheduled start when it is <= first_observed_at (never after!)
        if cand <= first_obs_dt:
            batch_start_dt = cand
            start_source = "scheduled_default"
        else:
            batch_start_dt = first_obs_dt
            start_source = "first_observed_fallback"
    else:
        batch_start_dt = first_obs_dt
        start_source = "first_observed"

    fixed_sla_min = max(1.0, (deadline_dt - batch_start_dt).total_seconds() / 60.0)
    startup_delay_min = max(0.0, (first_obs_dt - batch_start_dt).total_seconds() / 60.0)
    is_wknd = base_date.weekday() >= 5

    cps = []
    for r in rows:
        r_dt = _parse_iso_dt(r["collected_at"])
        if r_dt.tzinfo is None and tz is not None:
            r_dt = r_dt.replace(tzinfo=tz)
        pl = r.get("payload_dict") or {}
        cps.append({
            "collected_at": r["collected_at"],
            "elapsed_min": max(0.0, (r_dt - batch_start_dt).total_seconds() / 60.0),
            "loaded": r.get("value"),
            "total": expected_total,
            "rate_per_s": pl.get("rate"),
            "is_weekend": is_wknd,
        })

    return {
        "valid": True,
        "batch_started_at": batch_start_dt.isoformat(),
        "batch_start_source": start_source,
        "first_observed_at": first_obs_dt.isoformat(),
        "deadline_at": deadline_dt.isoformat(),
        "timezone": str(tz) if tz is not None else "naive",
        "fixed_sla_min": round(fixed_sla_min, 2),
        "elapsed_min": round(cps[-1]["elapsed_min"], 2),
        "startup_delay_min": round(startup_delay_min, 2),
        "expected_total": expected_total,
        "checkpoints": cps,
    }


def evaluate_eta_decision(
    rows: list[dict[str, Any]],
    *,
    observed_for: str,
    deadline_hm: str,
    deadline_day_offset: int = 1,
    expected_total: float | None = None,
    strategy: str = "hybrid_eta",
    historical_batches: list[dict[str, Any]] | None = None,
    ml_model: ml_layer.MLEtaPredictor | None = None,
    hybrid_cfg: dict[str, Any] | None = None,
    parity_cfg: dict[str, Any] | None = None,
    consecutive_n: int = 2,
    recovery_aware: bool = False,
) -> dict[str, Any]:
    """Shared ETA decision contract executed identically by Engine and Benchmark (F-47/F-50).

    Produces clean separation between:
      - Layer 1 (model_prediction): raw ETA strategy output
      - Layer 2 (detection_result): status emitted into result table (PASS / RISK_MONITOR / WARN / FAIL / UNAVAILABLE)
      - Layer 3 (policy_inputs): consecutive_n & immediate_trigger flags for Engine._handle()
    """
    pcfg = {
        "default_batch_start_hm": "01:00",
        "expected_step_min": 30.0,
        "immediate_trigger_on_stall": True,
        "immediate_trigger_on_deceleration": True,
        "immediate_trigger_final_window_min": 35.0,
        "recovery_policy_mode": "shadow",
        "warmup_max_elapsed_ratio": 0.55,
        "warmup_min_time_left_min": 100.0,
        "warmup_max_progress_pct": 0.42,
        "recovery_peak_rate_factor": 2.6,
        "upstream_delay_threshold_min": 40.0,
        **(parity_cfg or {}),
    }
    clock = resolve_batch_clock_and_checkpoints(
        rows,
        observed_for=observed_for,
        deadline_hm=deadline_hm,
        deadline_day_offset=deadline_day_offset,
        default_batch_start_hm=str(pcfg["default_batch_start_hm"]),
        expected_total=expected_total,
    )
    if not clock.get("valid"):
        return {
            "clock": clock,
            "model_prediction": {"status": "UNAVAILABLE", "available": False, "breach_predicted": None},
            "status": "UNAVAILABLE",
            "bump": False,
            "immediate_trigger": False,
            "consecutive_n": int(consecutive_n),
            "batch_condition": "insufficient_data",
            "detail": "[PARITY:UNAVAILABLE] thiếu checkpoint hợp lệ",
        }

    pred = predict_eta_strategy(
        clock["checkpoints"],
        expected_total=expected_total,
        fixed_sla_min=float(clock["fixed_sla_min"]),
        strategy=strategy,
        historical_batches=historical_batches,
        ml_model=ml_model,
        cfg=hybrid_cfg,
    )

    feat = pred.get("features") or {}
    time_left = float(feat.get("time_left_to_sla_min") or 0.0)
    status = pred["status"]
    immediate_trigger = False
    trigger_reason = "consecutive_policy"

    if status in ("WARN", "FAIL"):
        if pred.get("stall_detected") and bool(pcfg.get("immediate_trigger_on_stall", True)):
            immediate_trigger = True
            trigger_reason = "immediate_stall"
        elif pred.get("selected_method") == "deceleration_current_rate" and bool(pcfg.get("immediate_trigger_on_deceleration", True)):
            immediate_trigger = True
            trigger_reason = "immediate_deceleration"
        elif 0.0 < time_left <= float(pcfg.get("immediate_trigger_final_window_min", 35.0)):
            immediate_trigger = True
            trigger_reason = "immediate_final_window"

    # Agent 3 (F-49): Strictly causal 7-condition batch classification & recovery-aware risk monitoring
    elapsed_min = float(feat.get("elapsed_min") or 0.0)
    fixed_sla = float(clock["fixed_sla_min"])
    elapsed_ratio = elapsed_min / max(fixed_sla, 1.0)
    progress_pct = float(feat.get("progress_pct") or 0.0)
    cur_r = float(feat.get("current_rate") or 0.0)
    rem_rows = float(feat.get("remaining_rows") or 0.0)
    rate_vs_init = float(feat.get("rate_vs_init") or 1.0)
    step_accel = float(feat.get("step_accel") or 0.0)
    volatility = float(feat.get("rate_volatility") or 0.0)
    n_cps = int(feat.get("n_checkpoints") or 0)

    # Physical recovery feasibility: could the batch finish within SLA if throughput ramps up to
    # historical p90 late-phase speed or causal warm-up peak factor?
    peak_factor = float(pcfg.get("recovery_peak_rate_factor", 2.6))
    hist_p90 = feat.get("hist_p90_late_rate")
    feasible_peak_rate = max(
        cur_r * peak_factor,
        float(hist_p90) if (hist_p90 is not None and float(hist_p90) > 0) else 0.0,
    )
    feasible_recovery_rem_min = ((rem_rows / feasible_peak_rate) / 60.0) if (feasible_peak_rate > 1e-6 and rem_rows > 0) else 0.0
    recovery_feasible = (elapsed_min + feasible_recovery_rem_min) <= fixed_sla
    recovery_probability = feat.get("hist_recovery_rate")  # None unless >=3 causal historical early-slow runs

    in_warmup_budget = (
        elapsed_ratio <= float(pcfg.get("warmup_max_elapsed_ratio", 0.55))
        and time_left >= float(pcfg.get("warmup_min_time_left_min", 100.0))
        and progress_pct <= float(pcfg.get("warmup_max_progress_pct", 0.42))
    )
    is_decelerating = (
        pred.get("selected_method") == "deceleration_current_rate"
        or (progress_pct >= 0.35 and rate_vs_init <= 0.65)
        or (n_cps >= 2 and step_accel <= -0.35)
    )

    if pred["status"] == "UNAVAILABLE":
        batch_condition = "insufficient_data"
    elif pred.get("stall_detected"):
        batch_condition = "stalled"
    elif pred.get("selected_method") == "deceleration_current_rate" or (is_decelerating and pred.get("breach_predicted")):
        batch_condition = "fast_start_slow_tail"
    elif feat.get("missing_checkpoint_detected"):
        batch_condition = "missing_checkpoint"
    elif clock["startup_delay_min"] >= float(pcfg.get("upstream_delay_threshold_min", 40.0)) and progress_pct < 0.25:
        batch_condition = "upstream_delayed_start"
    elif pred.get("breach_predicted"):
        if in_warmup_budget and (not is_decelerating) and recovery_feasible:
            batch_condition = "early_slow_recovery_feasible"
        elif (
            time_left >= float(pcfg.get("warmup_min_time_left_min", 100.0))
            and not is_decelerating
            and (
                (n_cps <= 1 and float(pred.get("late_margin_min") or 0.0) <= 20.0)
                or (volatility >= 0.35 and float(pred.get("late_margin_min") or 0.0) <= 25.0)
            )
        ):
            batch_condition = "low_confidence_sla_risk"
        else:
            batch_condition = "sustained_slow"
    else:
        batch_condition = "on_track"

    # Separate risk-monitoring recommendation from active operational P1 incident policy (default: shadow mode!)
    recovery_policy_mode = str(pcfg.get("recovery_policy_mode", "shadow"))
    risk_monitor_candidate = (
        recovery_aware
        and status == "WARN"
        and not immediate_trigger
        and batch_condition in ("early_slow_recovery_feasible", "low_confidence_sla_risk")
    )
    monitoring_tier = "OPERATIONAL"
    shadow_recommendation = None
    shadow_note = ""
    if risk_monitor_candidate:
        if recovery_policy_mode == "risk_monitor":
            status = "RISK_MONITOR"
            monitoring_tier = "RISK_MONITOR"
            trigger_reason = f"risk_monitor_{batch_condition}"
            shadow_note = " [RISK_MONITOR:deferred_p1]"
        else:
            # Default shadow mode: NEVER silently change active P1 policy; log recommendation transparently
            monitoring_tier = "SHADOW_RISK_MONITOR"
            shadow_recommendation = "RISK_MONITOR"
            shadow_note = " [SHADOW:would_risk_monitor]"

    if pred["status"] == "UNAVAILABLE":
        det_msg = f"[PARITY:{pred['selected_method']}] UNAVAILABLE ({pred.get('unavailable_reason')})"
    elif pred.get("stall_detected"):
        det_msg = f"[PARITY:{pred['selected_method']}] STALL detected (conf={pred['eta_confidence']}, cond={batch_condition})"
    else:
        det_msg = (
            f"[PARITY:{pred['selected_method']}] rem={pred['eta_remaining_min']}p, "
            f"fin={pred['predicted_finish_min']}p/{clock['fixed_sla_min']}p, "
            f"margin={pred['late_margin_min']:+.1f}p, risk_score={pred['breach_risk_score']}, cond={batch_condition}{shadow_note}"
        )

    return {
        "clock": clock,
        "model_prediction": pred,
        "status": status,
        "monitoring_tier": monitoring_tier,
        "shadow_recommendation": shadow_recommendation,
        "recovery_policy_mode": recovery_policy_mode,
        "recovery_feasible": recovery_feasible,
        "recovery_probability": recovery_probability,
        "bump": status == "FAIL",
        "immediate_trigger": immediate_trigger,
        "trigger_reason": trigger_reason,
        "consecutive_n": int(consecutive_n),
        "batch_condition": batch_condition,
        "score": pred["late_margin_min"] if pred.get("late_margin_min") is not None else (999.0 if pred.get("stall_detected") else None),
        "detail": det_msg,
    }
