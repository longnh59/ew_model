"""SP-M03 Agent 3 — Explainable, Causal Expected Total Estimation & Source Reconciliation (F-53).

Strictly causal: uses ONLY completed past batches (completed_at < eval_time) and
observable metadata at eval_time. NEVER reads actual_total, actual_finish, or archetype
of the target batch. Reuses detect.robust_sigma for robust scale estimation.
"""
from __future__ import annotations

import math
import statistics as st
from datetime import datetime, timedelta
from typing import Any

import detect
import eta_contracts as ec


def _quantile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        raise ValueError("empty series for quantile")
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = max(0.0, min(1.0, float(q))) * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    frac = pos - lo
    return float(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac)


def _trimmed_mean(sorted_vals: list[float], trim_frac: float = 0.10) -> float:
    n = len(sorted_vals)
    if n < 3:
        return float(st.fmean(sorted_vals))
    k = int(math.floor(n * trim_frac))
    sub = sorted_vals[k: n - k] if (n - 2 * k) >= 1 else sorted_vals
    return float(st.fmean(sub))


def _calendar_tag(day_str: str | None, holidays: set[str] | None = None) -> str:
    if not day_str:
        return "weekday"
    d10 = str(day_str)[:10]
    if holidays and d10 in holidays:
        return "holiday"
    try:
        d = datetime.fromisoformat(d10).date()
    except ValueError:
        return "weekday"
    nxt = d + timedelta(days=1)
    if nxt.month != d.month:
        return "eoq" if d.month in (3, 6, 9, 12) else "eom"
    if d.weekday() >= 5:
        return "weekend"
    return "weekday"


def _extract_valid_totals(historical_batches: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Extract clean positive totals from already-eligible completed historical batches."""
    out = []
    for hb in (historical_batches or []):
        tot = hb.get("actual_total") if hb.get("actual_total") is not None else hb.get("expected_total")
        if not ec.is_finite_number(tot) or float(tot) <= 0.0:
            continue
        obs_d = str(hb.get("observed_for") or "")[:10]
        dow = None
        if obs_d:
            try:
                dow = datetime.fromisoformat(obs_d).weekday()
            except ValueError:
                dow = None
        out.append({
            "observed_for": obs_d,
            "dow": dow,
            "total": float(tot),
            "reported_expected_total": (
                float(hb["reported_expected_total"])
                if ec.is_finite_number(hb.get("reported_expected_total")) and float(hb["reported_expected_total"]) > 0
                else None
            ),
        })
    return out


def compare_historical_estimators(
    historical_batches: list[dict[str, Any]] | None,
    *,
    target_date: str | None = None,
    holidays: set[str] | None = None,
    rolling_window: int = 10,
) -> dict[str, Any]:
    """Evaluate all 11 comparative historical estimators strictly from past completed batches."""
    pts = _extract_valid_totals(historical_batches)
    n = len(pts)
    if n == 0:
        return {"sample_count": 0, "estimators": {}, "prediction_interval": None}

    vals = [p["total"] for p in pts]
    sv = sorted(vals)
    med = float(st.median(sv))
    sig = float(detect.robust_sigma(sv, med))
    if sig <= 0.0 and n >= 2:
        sig = float(st.pstdev(sv))
    if sig <= 0.0:
        sig = med * 0.05

    # Same day-of-week profile
    target_dow = None
    if target_date:
        try:
            target_dow = datetime.fromisoformat(str(target_date)[:10]).weekday()
        except ValueError:
            target_dow = None
    dow_vals = [p["total"] for p in pts if target_dow is not None and p["dow"] == target_dow]
    dow_est = float(st.median(dow_vals)) if len(dow_vals) >= 3 else med

    # Calendar regime (holiday / EOM / EOQ / weekend / weekday); EOQ is a superset of EOM
    t_tag = _calendar_tag(target_date, holidays)
    if t_tag == "eom":
        reg_vals = [p["total"] for p in pts if _calendar_tag(p["observed_for"], holidays) in ("eom", "eoq")]
    elif t_tag == "eoq":
        eoq_only = [p["total"] for p in pts if _calendar_tag(p["observed_for"], holidays) == "eoq"]
        reg_vals = eoq_only if len(eoq_only) >= 2 else [p["total"] for p in pts if _calendar_tag(p["observed_for"], holidays) in ("eom", "eoq")]
    else:
        reg_vals = [p["total"] for p in pts if _calendar_tag(p["observed_for"], holidays) == t_tag]
    reg_est = float(st.median(reg_vals)) if len(reg_vals) >= 2 else dow_est

    # Rolling recent profile (detects upward/downward trend & regime shift without lagging!)
    recent = vals[-min(n, max(3, rolling_window)):]
    roll_med = float(st.median(recent))
    if len(recent) >= 5:
        xs = list(range(len(recent)))
        lr = st.linear_regression(xs, recent)
        # Damped 1-step trend projection clamped to +/-20% of recent median
        proj = roll_med + max(-0.20 * roll_med, min(0.20 * roll_med, lr.slope))
        roll_est = float(0.70 * roll_med + 0.30 * proj)
    else:
        roll_est = roll_med

    # Recency + regime adaptive weighted estimate (recency weights decay geometrically)
    if n >= 3:
        weights = [0.85 ** (n - 1 - i) for i in range(n)]
        w_sum = sum(weights)
        recency_mean = sum(w * v for w, v in zip(weights, vals)) / w_sum
        if len(reg_vals) >= 3 and t_tag in ("weekend", "holiday", "eom", "eoq"):
            adaptive_est = float(0.55 * reg_est + 0.45 * roll_est)
        elif len(dow_vals) >= 3:
            adaptive_est = float(0.45 * dow_est + 0.35 * roll_est + 0.20 * recency_mean)
        else:
            adaptive_est = float(0.55 * roll_est + 0.45 * med)
    else:
        adaptive_est = med

    # Causal leave-forward residual prediction interval
    wf_abs_errs: list[float] = []
    wf_rel_errs: list[float] = []
    for k in range(3, n):
        pred_k = float(st.median(vals[max(0, k - rolling_window):k]))
        err_k = abs(vals[k] - pred_k)
        wf_abs_errs.append(err_k)
        wf_rel_errs.append(err_k / max(pred_k, 1.0))

    emp_err = float(st.median(wf_abs_errs)) if wf_abs_errs else sig
    emp_rel_err = float(st.median(wf_rel_errs)) if wf_rel_errs else (sig / max(med, 1.0))
    half_width = max(1.64 * sig, 1.80 * emp_err, adaptive_est * 0.04)
    pi_lo = max(1.0, adaptive_est - half_width)
    pi_hi = adaptive_est + half_width

    # Historical metadata source accuracy (if prior batches recorded reported_expected_total)
    src_rel_errs = [
        abs(p["reported_expected_total"] - p["total"]) / max(p["total"], 1.0)
        for p in pts
        if p["reported_expected_total"] is not None
    ]
    hist_src_err = round(float(st.median(src_rel_errs)), 4) if src_rel_errs else None

    return {
        "sample_count": n,
        "calendar_regime": t_tag,
        "robust_sigma": round(sig, 2),
        "walk_forward_med_rel_err": round(emp_rel_err, 4),
        "historical_source_med_rel_err": hist_src_err,
        "estimators": {
            "median": round(med, 2),
            "trimmed_mean": round(_trimmed_mean(sv), 2),
            "robust_mad": round(med, 2),
            "p60": round(_quantile(sv, 0.60), 2),
            "p75": round(_quantile(sv, 0.75), 2),
            "p80": round(_quantile(sv, 0.80), 2),
            "p90": round(_quantile(sv, 0.90), 2),
            "dow_profile": round(dow_est, 2),
            "rolling_profile": round(roll_est, 2),
            "adaptive_weighted": round(adaptive_est, 2),
            "regime_profile": round(reg_est, 2),
        },
        "prediction_interval": {
            "lower_bound": round(pi_lo, 2),
            "upper_bound": round(pi_hi, 2),
            "half_width": round(half_width, 2),
        },
    }


def estimate_expected_total(
    *,
    reported_total: float | None = None,
    reported_source: str = ec.ExpectedTotalSource.UNKNOWN,
    secondary_total: float | None = None,
    secondary_source: str = ec.ExpectedTotalSource.UNKNOWN,
    historical_batches: list[dict[str, Any]] | None = None,
    loaded_rows: float | None = None,
    completed_flag: bool | None = None,
    target_date: str | None = None,
    holidays: set[str] | None = None,
    metadata_stale: bool = False,
    adaptive: bool = True,
    cfg: dict[str, Any] | None = None,
) -> ec.ExpectedTotalEstimate:
    """Reconcile multi-source expected_total with causal historical distribution & uncertainty bounds (F-53).

    Priority order:
      1. ETL_METADATA / MANUAL_OVERRIDE (fresh & consistent)
      2. SOURCE_MANIFEST / SOURCE_CONTROL_TOTAL (corroborates or flags conflict)
      3. HISTORICAL_PROFILE (completed batches only)
      4. STATISTICAL_FORECAST (calendar/regime fallback)
      5. UNKNOWN / INSUFFICIENT (returns None; never fabricates!)
    """
    c = {
        "default_estimator_method": "adaptive_weighted",
        "conflict_rel_threshold": 0.04,
        "conflict_z_threshold": 2.0,
        "min_history_for_interval": 3,
        "interval_z_factor": 1.64,
        "surge_trust_rel_threshold": 0.35,
        **(cfg or {}),
    }
    comp = compare_historical_estimators(historical_batches, target_date=target_date, holidays=holidays)
    n_hist = int(comp["sample_count"])
    has_hist = n_hist >= int(c["min_history_for_interval"])

    method_key = str(c["default_estimator_method"])
    hist_point = comp["estimators"].get(method_key, comp["estimators"].get("median")) if n_hist > 0 else None
    hist_sig = float(comp.get("robust_sigma") or 0.0) if n_hist > 0 else 0.0
    hist_lo = comp["prediction_interval"]["lower_bound"] if comp.get("prediction_interval") else None
    hist_hi = comp["prediction_interval"]["upper_bound"] if comp.get("prediction_interval") else None
    hist_rel_err = comp.get("walk_forward_med_rel_err")

    rep_ok = ec.is_finite_number(reported_total) and float(reported_total) > 0.0  # type: ignore[arg-type]
    sec_ok = ec.is_finite_number(secondary_total) and float(secondary_total) > 0.0  # type: ignore[arg-type]
    rep_v = float(reported_total) if rep_ok else None  # type: ignore[arg-type]
    sec_v = float(secondary_total) if sec_ok else None  # type: ignore[arg-type]
    loaded_v = float(loaded_rows) if ec.is_finite_number(loaded_rows) and float(loaded_rows) >= 0.0 else 0.0  # type: ignore[arg-type]

    reasons: list[str] = []
    freshness = "STALE" if metadata_stale else ("FRESH" if (rep_ok or sec_ok) else "UNKNOWN")
    if metadata_stale:
        reasons.append(ec.EtaReasonCode.ETL_METADATA_STALE)

    # Case 0: No metadata and no history -> INSUFFICIENT (never guess!)
    if not rep_ok and not sec_ok and n_hist == 0:
        return ec.ExpectedTotalEstimate(
            point_estimate=None,
            lower_bound=None,
            upper_bound=None,
            estimate_source=ec.ExpectedTotalSource.UNKNOWN,
            confidence_level="NONE",
            sample_count=0,
            historical_error=None,
            data_freshness="UNKNOWN",
            fallback_reason="no_metadata_and_no_completed_history",
            quality_status=ec.InputQualityStatus.INSUFFICIENT,
            source_conflict=False,
            reason_codes=[ec.EtaReasonCode.INSUFFICIENT_HISTORY],
        )

    # Case 1: Only historical profile available (missing expected_total)
    if not rep_ok and not sec_ok:
        assert hist_point is not None
        if n_hist < int(c["min_history_for_interval"]):
            reasons.append(ec.EtaReasonCode.INSUFFICIENT_HISTORY)
            reasons.append(ec.EtaReasonCode.TOTAL_ESTIMATE_UNCERTAIN)
            lo = max(1.0, hist_point * 0.85)
            hi = hist_point * 1.15
            conf = "LOW"
            qst = ec.InputQualityStatus.DEGRADED
        else:
            lo = float(hist_lo) if hist_lo is not None else max(1.0, hist_point * 0.90)
            hi = float(hist_hi) if hist_hi is not None else hist_point * 1.10
            conf = "MEDIUM" if n_hist >= 7 else "LOW"
            qst = ec.InputQualityStatus.VALID if n_hist >= 7 else ec.InputQualityStatus.DEGRADED

        # If active batch already loaded past hist_point, widen upper bound causally!
        pt = hist_point
        if completed_flag is not True and loaded_v > pt:
            reasons.append(ec.EtaReasonCode.LOADED_EXCEEDS_EXPECTED)
            pt = max(pt, loaded_v * 1.05)
            hi = max(hi, loaded_v * 1.20)
            qst = ec.InputQualityStatus.INCONSISTENT
        return ec.ExpectedTotalEstimate(
            point_estimate=round(pt, 2),
            lower_bound=round(min(lo, pt), 2),
            upper_bound=round(max(hi, pt), 2),
            estimate_source=ec.ExpectedTotalSource.HISTORICAL_PROFILE,
            confidence_level=conf,
            sample_count=n_hist,
            historical_error=hist_rel_err,
            data_freshness="FRESH",
            fallback_reason="missing_reported_expected_total",
            quality_status=qst,
            source_conflict=False,
            reason_codes=reasons,
        )

    # Primary metadata value (prefer ETL_METADATA/MANUAL_OVERRIDE; fallback to secondary manifest/control total)
    primary_v = rep_v if rep_v is not None else sec_v
    assert primary_v is not None
    primary_src = (
        reported_source if (rep_v is not None and reported_source != ec.ExpectedTotalSource.UNKNOWN)
        else (secondary_source if sec_v is not None else ec.ExpectedTotalSource.ETL_METADATA)
    )

    # Check direct two-source conflict (ETL vs Manifest/Control Total)
    two_source_corroborated = False
    two_source_conflict = False
    if rep_v is not None and sec_v is not None:
        sec_rel_diff = abs(rep_v - sec_v) / max(min(rep_v, sec_v), 1.0)
        if sec_rel_diff > float(c["conflict_rel_threshold"]):
            two_source_conflict = True
            reasons.append(ec.EtaReasonCode.TOTAL_SOURCE_CONFLICT)
        else:
            two_source_corroborated = True

    # Check conflict between primary_v and causal historical completed-batch distribution
    hist_conflict = False
    rel_diff_hist: float | None = None
    if has_hist and hist_point is not None:
        rel_diff_hist = (primary_v - hist_point) / max(hist_point, 1.0)
        eff_scale = max(hist_sig, hist_point * 0.025, 1.0)
        z_diff = abs(primary_v - hist_point) / eff_scale
        if abs(rel_diff_hist) > float(c["conflict_rel_threshold"]) and z_diff >= float(c["conflict_z_threshold"]):
            hist_conflict = True
            if ec.EtaReasonCode.TOTAL_SOURCE_CONFLICT not in reasons:
                reasons.append(ec.EtaReasonCode.TOTAL_SOURCE_CONFLICT)

    source_conflict = two_source_conflict or hist_conflict
    pt = primary_v
    lo = primary_v
    hi = primary_v
    conf = "HIGH"
    qst = ec.InputQualityStatus.STALE if metadata_stale else ec.InputQualityStatus.VALID
    fb_reason: str | None = None

    if two_source_conflict and rep_v is not None and sec_v is not None:
        # Two independent metadata sources disagree: span both in [lo, hi], pick closer to history if available!
        reasons.append(ec.EtaReasonCode.TOTAL_ESTIMATE_UNCERTAIN)
        lo = min(rep_v, sec_v)
        hi = max(rep_v, sec_v)
        if has_hist and hist_point is not None:
            # Choose consensus weighted toward whichever source agrees better with history
            d_rep = abs(rep_v - hist_point)
            d_sec = abs(sec_v - hist_point)
            w_sec = d_rep / max(d_rep + d_sec, 1e-6)
            pt = (1.0 - w_sec) * rep_v + w_sec * sec_v
            lo = min(lo, float(hist_lo or lo))
            hi = max(hi, float(hist_hi or hi))
        else:
            pt = 0.5 * (rep_v + sec_v)
        conf = "LOW"
        qst = ec.InputQualityStatus.INCONSISTENT
        fb_reason = "two_source_conflict_reconciled"
    elif metadata_stale and has_hist and hist_point is not None:
        # Stale metadata -> shrink strongly toward fresh causal historical profile
        reasons.append(ec.EtaReasonCode.TOTAL_ESTIMATE_UNCERTAIN)
        pt = 0.20 * primary_v + 0.80 * hist_point
        lo = min(primary_v, float(hist_lo or hist_point))
        hi = max(primary_v, float(hist_hi or hist_point))
        conf = "LOW"
        qst = ec.InputQualityStatus.STALE
        fb_reason = "stale_metadata_shrunk_to_history"
    elif hist_conflict and has_hist and hist_point is not None and rel_diff_hist is not None:
        # F-53 Core: Reported metadata conflicts with historical completed batches!
        reasons.append(ec.EtaReasonCode.TOTAL_ESTIMATE_UNCERTAIN)
        surge_th = float(c["surge_trust_rel_threshold"])
        is_genuine_large_surge = (rel_diff_hist > surge_th) or (loaded_v > float(hist_hi or hist_point))
        if two_source_corroborated or is_genuine_large_surge or primary_src == ec.ExpectedTotalSource.MANUAL_OVERRIDE:
            # Large volume surge (e.g. 2x) or corroborated manifest -> trust primary_v, keep wide interval!
            pt = primary_v
            lo = min(primary_v * 0.95, float(hist_lo or primary_v))
            hi = max(primary_v * 1.05, float(hist_hi or primary_v))
            conf = "MEDIUM"
            qst = ec.InputQualityStatus.DEGRADED
            fb_reason = "corroborated_or_large_surge_accepted"
        elif adaptive:
            # Moderate uncorroborated discrepancy (+/-4%..35%): Empirical-Bayes shrinkage n / (n + k0)
            # Avoids BOTH under-estimate P1 misses (-5..-20%) AND over-estimate false alarms (+5..+20%)!
            w_hist = min(0.88, n_hist / (n_hist + 1.5))
            pt = (1.0 - w_hist) * primary_v + w_hist * hist_point
            lo = min(primary_v, float(hist_lo or hist_point))
            hi = max(primary_v, float(hist_hi or hist_point))
            conf = "MEDIUM"
            qst = ec.InputQualityStatus.INCONSISTENT
            fb_reason = "empirical_bayes_conflict_shrinkage"
        else:
            # Non-adaptive estimator mode: keep primary point but widen uncertainty interval to cover history
            pt = primary_v
            lo = min(primary_v, float(hist_lo or hist_point))
            hi = max(primary_v, float(hist_hi or hist_point))
            conf = "LOW"
            qst = ec.InputQualityStatus.INCONSISTENT
            fb_reason = "conflict_interval_widened"
    else:
        # Consistent with history (or single-source without history)
        if has_hist and hist_point is not None:
            pad = max(float(c["interval_z_factor"]) * hist_sig, primary_v * 0.03)
            lo = max(1.0, primary_v - pad)
            hi = primary_v + pad
            conf = "HIGH"
        else:
            # Single-source only (no historical evidence -> cannot detect bias, reflect uncertainty honestly!)
            reasons.append(ec.EtaReasonCode.INSUFFICIENT_HISTORY)
            lo = max(1.0, primary_v * 0.90)
            hi = primary_v * 1.10
            conf = "MEDIUM" if two_source_corroborated else "LOW"

    # Active batch physical floor: if completed_flag is NOT True and loaded_rows already exceeded point estimate!
    if completed_flag is not True and loaded_v > pt:
        if ec.EtaReasonCode.LOADED_EXCEEDS_EXPECTED not in reasons:
            reasons.append(ec.EtaReasonCode.LOADED_EXCEEDS_EXPECTED)
        if ec.EtaReasonCode.TOTAL_ESTIMATE_UNCERTAIN not in reasons:
            reasons.append(ec.EtaReasonCode.TOTAL_ESTIMATE_UNCERTAIN)
        pt = max(loaded_v * 1.08, float(hist_point or 0.0))
        hi = max(hi, pt * 1.15, float(hist_hi or 0.0))
        qst = ec.InputQualityStatus.INCONSISTENT
        conf = "LOW"
        fb_reason = fb_reason or "loaded_exceeded_reported_total_active_batch"

    return ec.ExpectedTotalEstimate(
        point_estimate=round(pt, 2),
        lower_bound=round(max(1.0, min(lo, pt)), 2),
        upper_bound=round(max(hi, pt), 2),
        estimate_source=primary_src,
        confidence_level=conf,
        sample_count=n_hist,
        historical_error=hist_rel_err,
        data_freshness=freshness,
        fallback_reason=fb_reason,
        quality_status=qst,
        source_conflict=source_conflict,
        conflict_ratio=round(rel_diff_hist, 4) if rel_diff_hist is not None else None,
        reason_codes=reasons,
    )
