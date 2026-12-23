"""Evaluation metrics for SP-M01 separating Detection and Forecasting."""
from __future__ import annotations

import math
import statistics as st
from collections import defaultdict


def compute_detection_metrics(scenario_results: list[dict]) -> dict:
    """Compute scenario-level detection, lead-time, P1 miss, and coverage metrics.

    Strictly separated from forecasting metrics (MAE/RMSE).
    """
    tp = fp = tn = fn = 0
    p1_total = p1_missed = 0
    delays: list[float] = []
    lead_times_all: list[float] = []
    lead_times_predictive: list[float] = []
    predictive_detected = 0
    reactive_detected = 0
    total_alerts = 0
    duplicate_alerts = 0
    by_group = defaultdict(lambda: {"total": 0, "anomaly": 0, "detected": 0, "normal": 0, "fp": 0})

    for s in scenario_results:
        grp = s["group"]
        by_group[grp]["total"] += 1
        total_alerts += int(s.get("alert_count", 0))
        duplicate_alerts += int(s.get("duplicate_alert_count", 0))

        is_anom = s["ground_truth"] == "anomaly"
        alerted = bool(s.get("alerted", False))

        if is_anom:
            by_group[grp]["anomaly"] += 1
            if s.get("priority") == "P1":
                p1_total += 1
            if alerted:
                tp += 1
                by_group[grp]["detected"] += 1
                if s.get("detection_delay_min") is not None:
                    delays.append(float(s["detection_delay_min"]))
                lt = s.get("lead_time_min")
                if lt is not None:
                    lead_times_all.append(float(lt))
                    if float(lt) > 0.0:
                        predictive_detected += 1
                        lead_times_predictive.append(float(lt))
                    else:
                        reactive_detected += 1
                else:
                    reactive_detected += 1
            else:
                fn += 1
                if s.get("priority") == "P1":
                    p1_missed += 1
        else:
            by_group[grp]["normal"] += 1
            if alerted:
                fp += 1
                by_group[grp]["fp"] += 1
            else:
                tn += 1

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
    fnr = fn / (fn + tp) if (fn + tp) > 0 else 0.0
    p1_missed_rate = p1_missed / p1_total if p1_total > 0 else 0.0
    dup_rate = duplicate_alerts / total_alerts if total_alerts > 0 else 0.0

    coverage_by_group = {}
    for g, c in sorted(by_group.items()):
        cov = round(c["detected"] / c["anomaly"], 4) if c["anomaly"] > 0 else None
        coverage_by_group[g] = {
            "scenarios": c["total"],
            "anomaly_scenarios": c["anomaly"],
            "detected": c["detected"],
            "normal_scenarios": c["normal"],
            "false_positives": c["fp"],
            "recall": cov,
        }

    return {
        "counts": {"tp": tp, "fp": fp, "tn": tn, "fn": fn, "total_scenarios": len(scenario_results)},
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1_score": round(f1, 4),
        "false_positive_rate": round(fpr, 4),
        "false_negative_rate": round(fnr, 4),
        "p1_total": p1_total,
        "p1_missed": p1_missed,
        "p1_missed_rate": round(p1_missed_rate, 4),
        "avg_detection_delay_min": round(st.fmean(delays), 2) if delays else None,
        "avg_warning_lead_time_min": round(st.fmean(lead_times_all), 2) if lead_times_all else None,
        "avg_predictive_lead_time_min": round(st.fmean(lead_times_predictive), 2) if lead_times_predictive else None,
        "predictive_scenarios_detected": predictive_detected,
        "reactive_scenarios_detected": reactive_detected,
        "alert_volume": total_alerts,
        "duplicate_alert_count": duplicate_alerts,
        "duplicate_alert_rate": round(dup_rate, 4),
        "coverage_by_group": coverage_by_group,
    }


def compute_brier_score(y_true: list[int], probs: list[float]) -> float | None:
    if not y_true or len(y_true) != len(probs):
        return None
    return round(st.fmean((p - y) ** 2 for y, p in zip(y_true, probs)), 4)


def aggregate_seed_detection_metrics(per_seed_metrics: list[dict]) -> dict:
    """Average detection metrics across multiple deterministic seeds."""
    keys = [
        "precision", "recall", "f1_score", "false_positive_rate", "false_negative_rate",
        "p1_missed_rate", "avg_detection_delay_min", "avg_warning_lead_time_min",
        "avg_predictive_lead_time_min", "duplicate_alert_rate",
    ]
    out = {"seeds_count": len(per_seed_metrics)}
    for k in keys:
        vals = [m[k] for m in per_seed_metrics if m.get(k) is not None]
        out[k] = round(st.fmean(vals), 4) if vals else None
        out[f"{k}_std"] = round(st.pstdev(vals), 4) if len(vals) > 1 else 0.0
    out["avg_p1_missed"] = round(st.fmean(m["p1_missed"] for m in per_seed_metrics), 2)
    out["avg_fp"] = round(st.fmean(m["counts"]["fp"] for m in per_seed_metrics), 2)
    out["avg_fn"] = round(st.fmean(m["counts"]["fn"] for m in per_seed_metrics), 2)
    out["avg_tp"] = round(st.fmean(m["counts"]["tp"] for m in per_seed_metrics), 2)
    out["avg_alert_volume"] = round(st.fmean(m["alert_volume"] for m in per_seed_metrics), 2)
    out["avg_predictive_detected"] = round(st.fmean(m["predictive_scenarios_detected"] for m in per_seed_metrics), 2)
    out["avg_reactive_detected"] = round(st.fmean(m["reactive_scenarios_detected"] for m in per_seed_metrics), 2)
    return out
