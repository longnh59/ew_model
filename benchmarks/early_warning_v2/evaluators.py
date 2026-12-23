"""Unified event-level evaluator shared identically by EW Engine and all baselines (Agent 2).

Enforces:
  - Matching alerts to GroundTruthWindow by (asset_id, monitor_id, occurrence_id,
    time_window, anomaly_type).
  - Pre-anomaly alerts (before anomaly_start) are strictly classified as
    PRE_ANOMALY_FP, NEVER as TP or predictive warning.
  - Identical lead_time_min and detection_delay_min calculation for EW Engine
    and every baseline (zero hardcoded zeros).
  - Explicit separation of notification_measured vs unmeasured.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from benchmarks.early_warning_v2.event_schema import (
    GroundTruthWindow,
    IncidentEvent,
    NotificationEvent,
    RawMeasurementEvent,
)

POSITIVE_STATUSES = ("WARN", "FAIL")
TP_CLASSIFICATIONS = ("TP", "EARLY_DETECTION", "PREDICTIVE_WARNING", "LATE_DETECTION")
FP_CLASSIFICATIONS = ("FP", "PRE_ANOMALY_FP")


def minutes_between(ts_a: str | None, ts_b: str | None) -> float | None:
    """Return (ts_b - ts_a) in minutes."""
    if not ts_a or not ts_b:
        return None
    a = datetime.fromisoformat(ts_a)
    b = datetime.fromisoformat(ts_b)
    return round((b - a).total_seconds() / 60.0, 2)


def _in_window(ts: str, start: str | None, end: str | None) -> bool:
    t = datetime.fromisoformat(ts)
    if start is not None and t < datetime.fromisoformat(start):
        return False
    if end is not None and t > datetime.fromisoformat(end):
        return False
    return True


def classify_events(
    events: list[RawMeasurementEvent],
    gt: GroundTruthWindow,
) -> list[RawMeasurementEvent]:
    """Classify every RawMeasurementEvent in-place using strict GT matching rules."""
    for ev in events:
        if ev.status == "SKIP":
            ev.classification = "SKIPPED"
            ev.lead_time_min = None
            ev.detection_delay_min = None
            continue
        if ev.status == "UNKNOWN":
            ev.classification = "UNKNOWN"
            ev.lead_time_min = None
            ev.detection_delay_min = None
            continue

        is_pos = ev.status in POSITIVE_STATUSES

        if not gt.is_anomaly:
            ev.classification = "FP" if is_pos else "TN"
            ev.lead_time_min = None
            ev.detection_delay_min = None
            continue

        # Anomaly scenario: check temporal phase and exact GT match keys
        if ev.ground_truth_state == "pre_anomaly":
            ev.classification = "PRE_ANOMALY_FP" if is_pos else "TN"
            ev.lead_time_min = None
            ev.detection_delay_min = None
            continue

        if ev.ground_truth_state in ("normal", "post_recovery"):
            ev.classification = "FP" if is_pos else "TN"
            ev.lead_time_min = None
            ev.detection_delay_min = None
            continue

        # Inside anomaly phase: enforce strict key + time-window matching
        keys_match = (
            ev.asset_id == gt.asset_id
            and (gt.monitor_id == "*" or ev.monitor_id == gt.monitor_id)
            and ev.occurrence_id == gt.occurrence_id
            and ev.anomaly_type == gt.anomaly_type
            and _in_window(ev.timestamp, gt.anomaly_start, gt.window_end)
        )
        if not is_pos:
            ev.classification = "FN" if keys_match else "TN"
            ev.lead_time_min = None
            ev.detection_delay_min = None
            continue

        if not keys_match:
            # Positive alert on wrong asset/monitor/window -> FP!
            ev.classification = "FP"
            ev.lead_time_min = None
            ev.detection_delay_min = None
            continue

        lead = minutes_between(ev.timestamp, gt.actual_breach_at)
        delay = minutes_between(gt.anomaly_start, ev.timestamp)
        ev.lead_time_min = lead
        ev.detection_delay_min = delay

        if lead is not None and lead > 0.0:
            if gt.lead_time_domain in ("sla_batch", "storage_capacity"):
                ev.classification = "PREDICTIVE_WARNING"
            else:
                ev.classification = "EARLY_DETECTION"
        elif delay is not None and delay > 0.0:
            ev.classification = "LATE_DETECTION"
        else:
            ev.classification = "TP"

    return events


def summarize_scenario_from_events(
    *,
    model: str,
    scenario_id: str,
    template_id: str,
    seed: int,
    group: str,
    method_used: str,
    capability_class: str,
    gt: GroundTruthWindow,
    events: list[RawMeasurementEvent],
    incidents: list[IncidentEvent] | None = None,
    notifications: list[NotificationEvent] | None = None,
    notification_measured: bool = False,
    notes: str = "",
) -> dict[str, Any]:
    """Derive a Scenario-level summary STRICTLY from classified RawMeasurementEvent objects."""
    counts = {k: 0 for k in (
        "TP", "FP", "TN", "FN", "PRE_ANOMALY_FP",
        "LATE_DETECTION", "EARLY_DETECTION", "PREDICTIVE_WARNING",
        "SKIPPED", "UNKNOWN",
    )}
    for ev in events:
        if ev.classification in counts:
            counts[ev.classification] += 1

    tp_events = [e for e in events if e.classification in TP_CLASSIFICATIONS]
    fp_events = [e for e in events if e.classification in FP_CLASSIFICATIONS]
    pre_fp_events = [e for e in events if e.classification == "PRE_ANOMALY_FP"]
    all_alert_events = tp_events + fp_events

    first_tp = min(tp_events, key=lambda e: e.timestamp) if tp_events else None
    first_any_alert = min(all_alert_events, key=lambda e: e.timestamp) if all_alert_events else None

    detected = bool(tp_events) if gt.is_anomaly else False
    had_fp = bool(fp_events)
    if gt.is_anomaly:
        scenario_outcome = "TP" if detected else "FN"
    else:
        scenario_outcome = "FP" if had_fp else "TN"

    lead_min = first_tp.lead_time_min if first_tp else None
    delay_min = first_tp.detection_delay_min if first_tp else None
    actionable_early = bool(
        gt.is_anomaly
        and detected
        and lead_min is not None
        and gt.intervention_min_lead_min > 0.0
        and lead_min >= gt.intervention_min_lead_min
    )

    inc_list = incidents or []
    notif_list = notifications or []
    dup_notifs = sum(1 for n in notif_list if n.is_duplicate) if notification_measured else None
    suppressed_notifs = sum(1 for n in notif_list if n.is_suppressed) if notification_measured else None
    notif_count = len(notif_list) if notification_measured else None

    return {
        "model": model,
        "scenario_id": scenario_id,
        "template_id": template_id,
        "seed": seed,
        "group": group,
        "priority": gt.priority,
        "ground_truth": "anomaly" if gt.is_anomaly else "normal",
        "lead_time_domain": gt.lead_time_domain,
        "method_used": method_used,
        "capability_class": capability_class,
        "anomaly_start": gt.anomaly_start,
        "actual_breach_at": gt.actual_breach_at,
        "deadline": gt.deadline,
        "first_tp_at": first_tp.timestamp if first_tp else None,
        "first_any_alert_at": first_any_alert.timestamp if first_any_alert else None,
        "lead_time_min": lead_min,
        "detection_delay_min": delay_min,
        "actionable_early_warning": actionable_early,
        "scenario_outcome": scenario_outcome,
        "measurement_total": len(events),
        "alert_event_total": len(all_alert_events),
        "tp_event_count": len(tp_events),
        "fp_event_count": len(fp_events),
        "pre_anomaly_fp_count": len(pre_fp_events),
        "event_class_counts": counts,
        "incident_count": len(inc_list) if notification_measured else None,
        "notification_measured": notification_measured,
        "notification_count": notif_count,
        "duplicate_notifications": dup_notifs,
        "suppressed_notifications": suppressed_notifs,
        "notes": notes,
    }
