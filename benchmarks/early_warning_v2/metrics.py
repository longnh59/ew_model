"""5-level metrics computation from raw events with domain-separated percentiles & CIs (Agents 2 & 3).

Never combines storage days + batch minutes + drift days into one operational
lead-time average. Always separates Wilson 95% CI over independent templates
from variability across 30 deterministic seeds.
"""
from __future__ import annotations

import math
import statistics as st
from collections import defaultdict
from typing import Any

from benchmarks.early_warning_v2.evaluators import FP_CLASSIFICATIONS, TP_CLASSIFICATIONS
from benchmarks.early_warning_v2.event_schema import LEAD_TIME_DOMAINS, RawMeasurementEvent


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    xs = sorted(float(v) for v in values)
    if len(xs) == 1:
        return round(xs[0], 2)
    k = (len(xs) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(xs[int(k)], 2)
    return round(xs[f] + (xs[c] - xs[f]) * (k - f), 2)


def percentile_summary(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0, "p10": None, "p50": None, "p90": None, "mean": None}
    return {
        "n": len(values),
        "p10": percentile(values, 10.0),
        "p50": percentile(values, 50.0),
        "p90": percentile(values, 90.0),
        "mean": round(st.fmean(values), 2),
    }


def wilson_ci_95(successes: float, total: int) -> dict[str, Any]:
    """Wilson score 95% confidence interval over N independent units."""
    if total <= 0:
        return {"n_independent": 0, "point": None, "ci95_low": None, "ci95_high": None}
    z = 1.959963984540054
    p = max(0.0, min(1.0, successes / total))
    denom = 1.0 + (z * z) / total
    center = (p + (z * z) / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * total)) / total)) / denom
    return {
        "n_independent": total,
        "point": round(p, 4),
        "ci95_low": round(max(0.0, center - half), 4),
        "ci95_high": round(min(1.0, center + half), 4),
    }


def compute_pr_auc(y_true: list[int], scores: list[float]) -> float | None:
    """Compute exact step-wise PR-AUC from continuous anomaly scores (higher = more anomalous)."""
    pairs = [(y, s) for y, s in zip(y_true, scores) if s is not None and not math.isnan(s) and not math.isinf(s)]
    pos_total = sum(1 for y, _ in pairs if y == 1)
    neg_total = sum(1 for y, _ in pairs if y == 0)
    if pos_total == 0 or neg_total == 0:
        return None
    pairs.sort(key=lambda x: x[1], reverse=True)
    tp = 0
    fp = 0
    prev_recall = 0.0
    auc = 0.0
    i = 0
    n = len(pairs)
    while i < n:
        # Handle ties simultaneously
        j = i
        while j < n and pairs[j][1] == pairs[i][1]:
            if pairs[j][0] == 1:
                tp += 1
            else:
                fp += 1
            j += 1
        recall = tp / pos_total
        precision = tp / (tp + fp)
        auc += (recall - prev_recall) * precision
        prev_recall = recall
        i = j
    return round(auc, 4)


def compute_brier(y_true: list[int], probs: list[float]) -> float | None:
    if not y_true or len(y_true) != len(probs):
        return None
    return round(st.fmean((p - y) ** 2 for y, p in zip(y_true, probs)), 4)


def compute_five_level_metrics(
    *,
    model: str,
    scenario_rows: list[dict[str, Any]],
    raw_events: list[RawMeasurementEvent],
    clean_days_observed: int,
) -> dict[str, Any]:
    """Compute all 5 evaluation levels strictly from raw events & scenario summaries."""
    m_events = [e for e in raw_events if e.model == model]
    m_scens = [s for s in scenario_rows if s["model"] == model]

    # ---------- LEVEL 1: SCENARIO-LEVEL ----------
    sc_tp = sum(1 for s in m_scens if s["scenario_outcome"] == "TP")
    sc_fp = sum(1 for s in m_scens if s["scenario_outcome"] == "FP")
    sc_tn = sum(1 for s in m_scens if s["scenario_outcome"] == "TN")
    sc_fn = sum(1 for s in m_scens if s["scenario_outcome"] == "FN")

    sc_prec = sc_tp / (sc_tp + sc_fp) if (sc_tp + sc_fp) else 0.0
    sc_rec = sc_tp / (sc_tp + sc_fn) if (sc_tp + sc_fn) else 0.0
    sc_f1 = (2 * sc_prec * sc_rec / (sc_prec + sc_rec)) if (sc_prec + sc_rec) else 0.0
    sc_fpr = sc_fp / (sc_fp + sc_tn) if (sc_fp + sc_tn) else 0.0
    sc_fnr = sc_fn / (sc_fn + sc_tp) if (sc_fn + sc_tp) else 0.0

    p1_anom = [s for s in m_scens if s["ground_truth"] == "anomaly" and s["priority"] == "P1"]
    p1_missed = sum(1 for s in p1_anom if s["scenario_outcome"] == "FN")
    p1_missed_rate = p1_missed / len(p1_anom) if p1_anom else 0.0

    # Template-level independent observation unit for valid 95% Wilson CI
    by_tpl = defaultdict(list)
    for s in m_scens:
        by_tpl[s["template_id"]].append(s)
    anom_tpl_rates = []
    norm_tpl_fp_rates = []
    p1_tpl_miss_rates = []
    for tid, items in by_tpl.items():
        anoms = [x for x in items if x["ground_truth"] == "anomaly"]
        norms = [x for x in items if x["ground_truth"] == "normal"]
        if anoms:
            anom_tpl_rates.append(sum(1 for x in anoms if x["scenario_outcome"] == "TP") / len(anoms))
        if norms:
            norm_tpl_fp_rates.append(sum(1 for x in norms if x["scenario_outcome"] == "FP") / len(norms))
        p1s = [x for x in anoms if x["priority"] == "P1"]
        if p1s:
            p1_tpl_miss_rates.append(sum(1 for x in p1s if x["scenario_outcome"] == "FN") / len(p1s))

    # Domain-separated lead times & detection delays (NEVER pooled across incompatible units!)
    lead_by_domain: dict[str, list[float]] = {d: [] for d in LEAD_TIME_DOMAINS}
    delay_by_domain: dict[str, list[float]] = {d: [] for d in LEAD_TIME_DOMAINS}
    actionable_by_domain: dict[str, list[bool]] = defaultdict(list)
    for s in m_scens:
        if s["ground_truth"] == "anomaly":
            dom = s["lead_time_domain"]
            if dom in ("sla_batch", "storage_capacity", "gradual_drift"):
                actionable_by_domain[dom].append(bool(s["actionable_early_warning"]))
            if s["scenario_outcome"] == "TP":
                if s["lead_time_min"] is not None:
                    lead_by_domain.setdefault(dom, []).append(float(s["lead_time_min"]))
                if s["detection_delay_min"] is not None:
                    delay_by_domain.setdefault(dom, []).append(float(s["detection_delay_min"]))

    # Per-seed variability (std across 30 seeds)
    by_seed = defaultdict(list)
    for s in m_scens:
        by_seed[s["seed"]].append(s)
    seed_recalls, seed_precs, seed_fprs = [], [], []
    for items in by_seed.values():
        stp = sum(1 for x in items if x["scenario_outcome"] == "TP")
        sfp = sum(1 for x in items if x["scenario_outcome"] == "FP")
        stn = sum(1 for x in items if x["scenario_outcome"] == "TN")
        sfn = sum(1 for x in items if x["scenario_outcome"] == "FN")
        seed_recalls.append(stp / (stp + sfn) if (stp + sfn) else 0.0)
        seed_precs.append(stp / (stp + sfp) if (stp + sfp) else 0.0)
        seed_fprs.append(sfp / (sfp + stn) if (sfp + stn) else 0.0)

    # ---------- LEVEL 2: MEASUREMENT-LEVEL ----------
    cls_counts = defaultdict(int)
    y_meas, s_meas = [], []
    for e in m_events:
        cls_counts[e.classification] += 1
        if e.classification not in ("SKIPPED", "UNKNOWN") and e.score is not None:
            y_meas.append(1 if e.ground_truth_state == "anomaly" else 0)
            s_meas.append(float(e.score))

    meas_total = len(m_events)
    insuff_count = cls_counts["SKIPPED"] + cls_counts["UNKNOWN"]
    insuff_rate = insuff_count / meas_total if meas_total else 0.0
    pr_auc = compute_pr_auc(y_meas, s_meas)

    # ---------- LEVEL 3: ALERT-EVENT-LEVEL ----------
    ev_tp = sum(cls_counts[k] for k in TP_CLASSIFICATIONS)
    ev_fp = sum(cls_counts[k] for k in FP_CLASSIFICATIONS)
    ev_pre_fp = cls_counts["PRE_ANOMALY_FP"]
    ev_fn = cls_counts["FN"]
    ev_tn = cls_counts["TN"]
    ev_prec = ev_tp / (ev_tp + ev_fp) if (ev_tp + ev_fp) else 0.0
    ev_rec = ev_tp / (ev_tp + ev_fn) if (ev_tp + ev_fn) else 0.0
    ev_f1 = (2 * ev_prec * ev_rec / (ev_prec + ev_rec)) if (ev_prec + ev_rec) else 0.0
    false_alerts_per_day = round(ev_fp / clean_days_observed, 4) if clean_days_observed > 0 else None

    # ---------- LEVEL 4 & 5: INCIDENT & NOTIFICATION-LEVEL ----------
    measured_scens = [s for s in m_scens if s["notification_measured"]]
    if measured_scens:
        tot_inc = sum(s["incident_count"] or 0 for s in measured_scens)
        tot_alerts_in_measured = sum(s["alert_event_total"] for s in measured_scens)
        alerts_per_inc = round(tot_alerts_in_measured / tot_inc, 3) if tot_inc > 0 else None
        tot_notif = sum(s["notification_count"] or 0 for s in measured_scens)
        tot_dup = sum(s["duplicate_notifications"] or 0 for s in measured_scens)
        tot_supp = sum(s["suppressed_notifications"] or 0 for s in measured_scens)
        dup_rate = round(tot_dup / tot_notif, 4) if tot_notif > 0 else 0.0
        inc_level = {
            "measured_scenarios": len(measured_scens),
            "unmeasured_scenarios": len(m_scens) - len(measured_scens),
            "total_incidents": tot_inc,
            "alerts_per_incident": alerts_per_inc,
        }
        notif_level = {
            "measured_scenarios": len(measured_scens),
            "unmeasured_scenarios": len(m_scens) - len(measured_scens),
            "total_notifications": tot_notif,
            "duplicate_notifications": tot_dup,
            "duplicate_notification_rate": dup_rate,
            "suppressed_notifications": tot_supp,
        }
    else:
        inc_level = {
            "measured_scenarios": 0,
            "unmeasured_scenarios": len(m_scens),
            "total_incidents": None,
            "alerts_per_incident": None,
            "note": "Model has no incident correlation subsystem",
        }
        notif_level = {
            "measured_scenarios": 0,
            "unmeasured_scenarios": len(m_scens),
            "total_notifications": None,
            "duplicate_notifications": None,
            "duplicate_notification_rate": None,
            "suppressed_notifications": None,
            "note": "Model has no notification subsystem (not defaulted to 0)",
        }

    return {
        "model": model,
        "level_1_scenario": {
            "total_runs": len(m_scens),
            "independent_templates": len(by_tpl),
            "seeds_count": len(by_seed),
            "counts": {"tp": sc_tp, "fp": sc_fp, "tn": sc_tn, "fn": sc_fn},
            "precision": round(sc_prec, 4),
            "recall": round(sc_rec, 4),
            "f1_score": round(sc_f1, 4),
            "false_positive_rate": round(sc_fpr, 4),
            "false_negative_rate": round(sc_fnr, 4),
            "p1_total_runs": len(p1_anom),
            "p1_missed_runs": p1_missed,
            "p1_missed_rate": round(p1_missed_rate, 4),
            "seed_variability": {
                "recall_std_across_seeds": round(st.pstdev(seed_recalls), 4) if len(seed_recalls) > 1 else 0.0,
                "precision_std_across_seeds": round(st.pstdev(seed_precs), 4) if len(seed_precs) > 1 else 0.0,
                "fpr_std_across_seeds": round(st.pstdev(seed_fprs), 4) if len(seed_fprs) > 1 else 0.0,
            },
            "confidence_intervals_over_independent_templates": {
                "recall_ci95": wilson_ci_95(sum(anom_tpl_rates), len(anom_tpl_rates)),
                "fpr_ci95": wilson_ci_95(sum(norm_tpl_fp_rates), len(norm_tpl_fp_rates)),
                "p1_missed_rate_ci95": wilson_ci_95(sum(p1_tpl_miss_rates), len(p1_tpl_miss_rates)),
            },
            "lead_time_min_by_domain": {d: percentile_summary(lead_by_domain[d]) for d in LEAD_TIME_DOMAINS},
            "detection_delay_min_by_domain": {d: percentile_summary(delay_by_domain[d]) for d in LEAD_TIME_DOMAINS},
            "actionable_early_warning_rate_by_domain": {
                d: {
                    "n": len(flags),
                    "actionable_count": sum(1 for x in flags if x),
                    "rate": round(sum(1 for x in flags if x) / len(flags), 4) if flags else None,
                }
                for d, flags in sorted(actionable_by_domain.items())
            },
        },
        "level_2_measurement": {
            "total_measurements": meas_total,
            "insufficient_data_count": insuff_count,
            "insufficient_data_rate": round(insuff_rate, 4),
            "classification_counts": dict(sorted(cls_counts.items())),
            "pr_auc": pr_auc,
            "pr_auc_scored_n": len(y_meas),
        },
        "level_3_alert_event": {
            "total_alert_events": ev_tp + ev_fp,
            "tp_events": ev_tp,
            "fp_events": ev_fp,
            "pre_anomaly_fp_events": ev_pre_fp,
            "fn_events": ev_fn,
            "tn_events": ev_tn,
            "precision": round(ev_prec, 4),
            "recall": round(ev_rec, 4),
            "f1_score": round(ev_f1, 4),
            "false_alerts_per_day": false_alerts_per_day,
            "clean_days_observed": clean_days_observed,
        },
        "level_4_incident": inc_level,
        "level_5_notification": notif_level,
    }
