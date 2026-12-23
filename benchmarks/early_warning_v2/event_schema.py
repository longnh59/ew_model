"""Unified 5-level event schema for Benchmark v2 (F-33, F-34, F-35, F-36).

Levels:
  1. Scenario-level
  2. Measurement-level
  3. Alert-event-level
  4. Incident-level
  5. Notification-level
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

EVENT_CLASSES = (
    "TP",
    "FP",
    "TN",
    "FN",
    "PRE_ANOMALY_FP",
    "LATE_DETECTION",
    "EARLY_DETECTION",
    "PREDICTIVE_WARNING",
    "SKIPPED",
    "UNKNOWN",
)

LEAD_TIME_DOMAINS = (
    "sla_batch",
    "storage_capacity",
    "gradual_drift",
    "reactive_anomalies",
)


@dataclass
class GroundTruthWindow:
    """Explicit ground-truth anomaly specification for matching alert events."""
    scenario_id: str
    asset_id: str
    monitor_id: str
    occurrence_id: str
    anomaly_type: str
    is_anomaly: bool
    priority: str | None
    lead_time_domain: str
    anomaly_start: str | None
    actual_breach_at: str | None
    deadline: str | None
    window_end: str | None
    intervention_min_lead_min: float = 0.0  # Proposed actionable threshold (flagged unapproved)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RawMeasurementEvent:
    """Level 2 & 3 event emitted identically by EW Engine and all baselines."""
    event_id: str
    model: str
    scenario_id: str
    template_id: str
    seed: int
    group: str
    asset_id: str
    monitor_id: str
    occurrence_id: str
    anomaly_type: str
    observed_for: str
    timestamp: str
    value: float | None
    score: float | None
    status: str  # PASS | WARN | FAIL | SKIP | UNKNOWN
    ground_truth_state: str  # normal | pre_anomaly | anomaly | post_recovery
    classification: str = ""  # populated strictly by evaluators.py
    lead_time_min: float | None = None
    detection_delay_min: float | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class IncidentEvent:
    """Level 4 incident record emitted from real Engine incident table."""
    model: str
    scenario_id: str
    seed: int
    incident_id: int
    asset_id: str
    parent_id: int | None
    priority: str
    opened_at: str
    alert_count: int
    suppressed_child_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class NotificationEvent:
    """Level 5 notification record emitted from real Engine notification table."""
    model: str
    scenario_id: str
    seed: int
    incident_id: int
    priority: str
    channel: str
    sent_at: str
    is_duplicate: bool = False
    is_suppressed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
