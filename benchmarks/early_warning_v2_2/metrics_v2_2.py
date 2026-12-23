"""SP-M02.1 Agent 5 — F-51 Operator-Day Denominator, 6 False Notification Subcategories & 6-Layer Operational Metrics."""
from __future__ import annotations

import statistics as st
from typing import Any


def percentile_nearest(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    sv = sorted(values)
    idx = int(round((pct / 100.0) * (len(sv) - 1)))
    idx = max(0, min(len(sv) - 1, idx))
    return round(float(sv[idx]), 2)


def compute_binary_confusion(tp: int, fp: int, tn: int, fn: int) -> dict[str, Any]:
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
    fpr = fp / (fp + tn) if (fp + tn) else 0.0
    fnr = fn / (tp + fn) if (tp + fn) else 0.0
    return {
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1_score": round(f1, 4),
        "false_alarm_rate": round(fpr, 4),
        "missed_rate": round(fnr, 4),
    }


def compute_six_layer_metrics(batch_records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute TP/FP/TN/FN independently across all 6 operational pipeline layers (F-47/F-50).

    Layers:
      1. model_prediction      — raw strategy predicted breach on >=1 pre-SLA checkpoint
      2. detection_result      — Engine result table emitted WARN or FAIL on >=1 checkpoint
      3. policy_decision       — Engine._handle() promoted to operational incident (consecutive_n / immediate)
      4. incident_creation     — SQLite incident table has >=1 row for this batch
      5. notification_creation — SQLite notification table has >=1 row for this batch
      6. notification_delivery — delivery status == SENT for >=1 notification
    """
    layer_keys = (
        ("layer_1_model_prediction", "model_predicted_breach"),
        ("layer_2_detection_result", "detection_emitted_positive"),
        ("layer_3_policy_decision", "policy_promoted_incident"),
        ("layer_4_incident_creation", "incident_created"),
        ("layer_5_notification_creation", "notification_created"),
        ("layer_6_notification_delivery", "notification_delivered"),
    )
    out = {}
    for layer_name, field in layer_keys:
        tp = fp = tn = fn = 0
        for rec in batch_records:
            actual = bool(rec["actual_breach"])
            pred = bool(rec[field])
            if actual and pred:
                tp += 1
            elif not actual and pred:
                fp += 1
            elif not actual and not pred:
                tn += 1
            else:
                fn += 1
        out[layer_name] = compute_binary_confusion(tp, fp, tn, fn)
    return out


def compute_f51_operator_day_false_notifications(
    notification_events: list[dict[str, Any]],
    shift_roster: list[dict[str, str]],
) -> dict[str, Any]:
    """F-51: Compute false notifications per distinct active (operator_id, date) from real shift roster.

    NEVER multiplies clean_asset_days * n_operators!
    Explicitly breaks down false notifications into all 6 required subcategories:
      1. pre_anomaly
      2. post_recovery
      3. normal_day
      4. multi_notification_incident
      5. post_escalation
      6. post_retry
    """
    distinct_operator_days = {
        (str(entry["operator_id"]), str(entry["shift_date"])[:10])
        for entry in shift_roster
        if entry.get("operator_id") and entry.get("shift_date")
    }
    n_op_days = len(distinct_operator_days)
    if n_op_days == 0:
        raise ValueError("shift_roster must contain at least one distinct (operator_id, shift_date)")

    distinct_operators = sorted({op for op, _ in distinct_operator_days})
    distinct_dates = sorted({d for _, d in distinct_operator_days})

    subcats = {
        "pre_anomaly": 0,
        "post_recovery": 0,
        "normal_day": 0,
        "multi_notification_incident": 0,
        "post_escalation": 0,
        "post_retry": 0,
    }
    total_notifs = len(notification_events)
    false_notifs = 0
    by_operator: dict[str, int] = {op: 0 for op in distinct_operators}

    for ev in notification_events:
        if ev.get("is_false_notification"):
            false_notifs += 1
            cat = str(ev.get("false_category") or "normal_day")
            if cat in subcats:
                subcats[cat] += 1
            op = str(ev.get("operator_id") or "")
            if op in by_operator:
                by_operator[op] += 1

    return {
        "denominator_method": "distinct_active_operator_date_pairs_from_shift_roster",
        "distinct_operator_days": n_op_days,
        "distinct_operators_count": len(distinct_operators),
        "distinct_dates_count": len(distinct_dates),
        "total_notifications": total_notifs,
        "false_notifications_total": false_notifs,
        "false_notifications_per_operator_day": round(false_notifs / n_op_days, 5),
        "false_notifications_by_category": subcats,
        "false_notifications_by_operator": by_operator,
    }


def compute_regression_metrics_with_medae(y_true: list[float], y_pred: list[float]) -> dict[str, Any]:
    """Compute MAE, RMSE, and Median Absolute Error (MedAE) as required by Agent 2."""
    if not y_true or len(y_true) != len(y_pred):
        return {"n": 0, "mae": None, "rmse": None, "medae": None}
    abs_errs = [abs(a - b) for a, b in zip(y_true, y_pred)]
    sq_errs = [(a - b) ** 2 for a, b in zip(y_true, y_pred)]
    return {
        "n": len(y_true),
        "mae": round(st.fmean(abs_errs), 4),
        "rmse": round((st.fmean(sq_errs)) ** 0.5, 4),
        "medae": round(st.median(abs_errs), 4),
    }
