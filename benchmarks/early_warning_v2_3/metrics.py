"""SP-M03 Agent 5 — Comprehensive Metrics, Wilson 95% CIs, Expected Total & PI Coverage/Width."""
from __future__ import annotations

import math
import statistics as st
from typing import Any


def wilson_ci_95(successes: int, total: int) -> dict[str, float | None]:
    """Wilson score 95% confidence interval for binomial proportion (z = 1.96)."""
    if total <= 0:
        return {"low": None, "high": None}
    z = 1.96
    p = successes / total
    denom = 1.0 + (z * z) / total
    center = (p + (z * z) / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * total)) / total)) / denom
    return {"low": round(max(0.0, center - half), 4), "high": round(min(1.0, center + half), 4)}


def percentile_nearest(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    sv = sorted(values)
    idx = max(0, min(len(sv) - 1, int(round((pct / 100.0) * (len(sv) - 1)))))
    return round(float(sv[idx]), 2)


def compute_classification_with_ci(tp: int, fp: int, tn: int, fn: int) -> dict[str, Any]:
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
    far = fp / (fp + tn) if (fp + tn) else 0.0
    miss = fn / (tp + fn) if (tp + fn) else 0.0
    return {
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": round(prec, 4),
        "precision_ci95": wilson_ci_95(tp, tp + fp),
        "recall": round(rec, 4),
        "recall_ci95": wilson_ci_95(tp, tp + fn),
        "f1_score": round(f1, 4),
        "false_alarm_rate": round(far, 4),
        "false_alarm_ci95": wilson_ci_95(fp, fp + tn),
        "p1_missed_rate": round(miss, 4),
        "p1_missed_ci95": wilson_ci_95(fn, tp + fn),
    }


def compute_expected_total_quality(
    true_totals: list[float],
    point_ests: list[float],
    lower_bounds: list[float],
    upper_bounds: list[float],
) -> dict[str, Any]:
    """Compute Expected Total MAE, WAPE, Bias, PI Coverage & Relative PI Width."""
    if not true_totals:
        return {"n": 0, "mae": None, "wape": None, "bias": None, "pi_coverage": None, "pi_rel_width": None}
    abs_errs = [abs(p - t) for t, p in zip(true_totals, point_ests)]
    signed_errs = [p - t for t, p in zip(true_totals, point_ests)]
    sum_true = sum(abs(t) for t in true_totals)
    covered = sum(1 for t, lo, hi in zip(true_totals, lower_bounds, upper_bounds) if lo <= t <= hi)
    rel_widths = [(hi - lo) / max(t, 1.0) for t, lo, hi in zip(true_totals, lower_bounds, upper_bounds)]
    return {
        "n": len(true_totals),
        "mae": round(st.fmean(abs_errs), 2),
        "wape": round(sum(abs_errs) / max(sum_true, 1.0), 4),
        "bias": round(st.fmean(signed_errs), 2),
        "pi_coverage": round(covered / len(true_totals), 4),
        "pi_rel_width": round(st.fmean(rel_widths), 4),
    }
