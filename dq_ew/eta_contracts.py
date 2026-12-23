"""SP-M03 Agent 1 — Standardized Input Data Contracts & Quality Validation for ETA Engine.

Pure Python stdlib (AGENTS.md R-01). Zero external dependencies.
100% backward-compatible with legacy load_progress payloads ({"rate": ..., "expected_total": ...}).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


class ExpectedTotalSource:
    ETL_METADATA = "ETL_METADATA"
    SOURCE_MANIFEST = "SOURCE_MANIFEST"
    SOURCE_CONTROL_TOTAL = "SOURCE_CONTROL_TOTAL"
    HISTORICAL_PROFILE = "HISTORICAL_PROFILE"
    STATISTICAL_FORECAST = "STATISTICAL_FORECAST"
    MANUAL_OVERRIDE = "MANUAL_OVERRIDE"
    UNKNOWN = "UNKNOWN"

    ALL = (
        ETL_METADATA,
        SOURCE_MANIFEST,
        SOURCE_CONTROL_TOTAL,
        HISTORICAL_PROFILE,
        STATISTICAL_FORECAST,
        MANUAL_OVERRIDE,
        UNKNOWN,
    )


class InputQualityStatus:
    VALID = "VALID"
    DEGRADED = "DEGRADED"
    INSUFFICIENT = "INSUFFICIENT"
    INCONSISTENT = "INCONSISTENT"
    STALE = "STALE"
    INVALID = "INVALID"

    ALL = (VALID, DEGRADED, INSUFFICIENT, INCONSISTENT, STALE, INVALID)


class BatchLifecycleState:
    UNKNOWN = "UNKNOWN"
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    STALLED = "STALLED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    RETRYING = "RETRYING"

    ALL = (UNKNOWN, PENDING, RUNNING, STALLED, COMPLETED, FAILED, CANCELLED, RETRYING)


class EtaReasonCode:
    TOTAL_SOURCE_CONFLICT = "TOTAL_SOURCE_CONFLICT"
    TOTAL_ESTIMATE_UNCERTAIN = "TOTAL_ESTIMATE_UNCERTAIN"
    INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"
    ETL_METADATA_STALE = "ETL_METADATA_STALE"
    PROGRESS_STALLED = "PROGRESS_STALLED"
    SLA_BREACH_LIKELY = "SLA_BREACH_LIKELY"
    SLA_BREACH_CONFIRMED = "SLA_BREACH_CONFIRMED"
    RECOVERY_IN_PROGRESS = "RECOVERY_IN_PROGRESS"
    INPUT_QUALITY_DEGRADED = "INPUT_QUALITY_DEGRADED"
    INPUT_QUALITY_INVALID = "INPUT_QUALITY_INVALID"
    JOB_FAILED = "JOB_FAILED"
    JOB_CANCELLED = "JOB_CANCELLED"
    BATCH_RESTARTED = "BATCH_RESTARTED"
    COUNTER_RESET = "COUNTER_RESET"
    CHECKPOINT_OUT_OF_ORDER = "CHECKPOINT_OUT_OF_ORDER"
    CHECKPOINT_DUPLICATE = "CHECKPOINT_DUPLICATE"
    LOADED_EXCEEDS_EXPECTED = "LOADED_EXCEEDS_EXPECTED"
    INSUFFICIENT_CHECKPOINTS_NEAR_SLA = "INSUFFICIENT_CHECKPOINTS_NEAR_SLA"
    ON_TRACK = "ON_TRACK"


@dataclass(frozen=True)
class BatchIdentity:
    batch_id: str
    table_name: str
    observed_for: str
    job_id: str = ""
    run_id: str = "default"
    partition_key: str = ""
    segment_key: str = ""
    retry_attempt: int = 0

    def history_key(self) -> tuple[str, str, str, str, str, int]:
        """Stable key preventing cross-run, cross-retry, cross-partition or cross-segment mixing."""
        return (
            self.table_name,
            self.observed_for,
            self.run_id,
            self.partition_key,
            self.segment_key,
            self.retry_attempt,
        )


@dataclass
class BatchProgress:
    collected_at: str
    started_at: str | None = None
    deadline_at: str | None = None
    loaded_rows: float | None = None
    expected_total: float | None = None
    expected_total_source: str = ExpectedTotalSource.UNKNOWN
    expected_total_observed_at: str | None = None
    job_status: str | None = None
    completed_at: str | None = None
    completion_source: str | None = None
    rate_per_second: float | None = None
    retry_attempt: int = 0
    partition_key: str = ""
    run_id: str = "default"
    completed_flag: bool | None = None
    input_quality_status: str = InputQualityStatus.VALID


@dataclass
class BatchCompletionEvidence:
    is_completed: bool
    lifecycle_state: str
    completed_at: str | None = None
    completion_source: str | None = None
    evidence_observed_at: str | None = None
    job_execution_success: bool | None = None
    data_quality_success: bool | None = None
    eligible_for_history: bool = False
    exclusion_reason: str | None = None


@dataclass
class ExpectedTotalEstimate:
    point_estimate: float | None
    lower_bound: float | None
    upper_bound: float | None
    estimate_source: str = ExpectedTotalSource.UNKNOWN
    confidence_level: str = "NONE"  # HIGH | MEDIUM | LOW | NONE
    sample_count: int = 0
    historical_error: float | None = None
    data_freshness: str = "UNKNOWN"  # FRESH | STALE | UNKNOWN
    fallback_reason: str | None = None
    quality_status: str = InputQualityStatus.INSUFFICIENT
    source_conflict: bool = False
    conflict_ratio: float | None = None
    reason_codes: list[str] = field(default_factory=list)


@dataclass
class InputQualityAssessment:
    status: str
    is_usable_for_eta: bool
    issues: list[str] = field(default_factory=list)
    reason_codes: list[str] = field(default_factory=list)
    sanitized_checkpoint_count: int = 0
    dropped_checkpoint_count: int = 0
    duplicate_checkpoint_count: int = 0
    counter_reset_detected: bool = False
    batch_restart_detected: bool = False
    dynamic_total_changed: bool = False
    loaded_exceeds_expected: bool = False
    metadata_stale: bool = False
    missing_timezone_detected: bool = False
    out_of_order_detected: bool = False


@dataclass
class PredictionContext:
    identity: BatchIdentity
    progress_history: list[BatchProgress]
    completion_evidence: BatchCompletionEvidence
    expected_total_estimate: ExpectedTotalEstimate
    input_quality: InputQualityAssessment
    fixed_sla_min: float
    elapsed_min: float
    timezone: str
    eval_time: str


def is_finite_number(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    try:
        f = float(val)
    except (TypeError, ValueError):
        return False
    return math.isfinite(f)


def parse_timestamp_strict(ts: Any) -> tuple[datetime | None, bool, str | None]:
    """Parse ISO-8601 timestamp; returns (dt_obj, has_tz, error)."""
    if not ts or not isinstance(ts, str):
        return None, False, "missing_timestamp"
    try:
        d = datetime.fromisoformat(ts.strip().replace("Z", "+00:00"))
    except ValueError:
        return None, False, "invalid_timestamp_format"
    return d, (d.tzinfo is not None and d.utcoffset() is not None), None


def normalize_expected_total_source(raw: Any, has_value: bool) -> str:
    if not has_value:
        return ExpectedTotalSource.UNKNOWN
    if not raw:
        return ExpectedTotalSource.ETL_METADATA  # backward-compatible default for legacy payloads
    s = str(raw).strip().upper()
    if s in ExpectedTotalSource.ALL:
        return s
    aliases = {
        "ETL": ExpectedTotalSource.ETL_METADATA,
        "MANIFEST": ExpectedTotalSource.SOURCE_MANIFEST,
        "CONTROL_TOTAL": ExpectedTotalSource.SOURCE_CONTROL_TOTAL,
        "HISTORY": ExpectedTotalSource.HISTORICAL_PROFILE,
        "HISTORICAL": ExpectedTotalSource.HISTORICAL_PROFILE,
        "FORECAST": ExpectedTotalSource.STATISTICAL_FORECAST,
        "MANUAL": ExpectedTotalSource.MANUAL_OVERRIDE,
    }
    return aliases.get(s, ExpectedTotalSource.UNKNOWN)


def parse_progress_from_row(
    row: dict[str, Any],
    *,
    default_started_at: str | None = None,
    default_deadline_at: str | None = None,
) -> BatchProgress:
    """Convert raw Engine metric_point row (or test dict) into standardized BatchProgress."""
    pl = row.get("payload_dict") if isinstance(row.get("payload_dict"), dict) else {}
    raw_tot = pl.get("expected_total")
    has_tot = raw_tot is not None
    raw_completed = pl.get("completed")
    if isinstance(raw_completed, bool):
        comp_flag: bool | None = raw_completed
    elif raw_completed in (0, 1):
        comp_flag = bool(raw_completed)
    else:
        comp_flag = None

    return BatchProgress(
        collected_at=str(row.get("collected_at") or ""),
        started_at=str(pl.get("batch_started_at") or pl.get("started_at") or default_started_at or "") or None,
        deadline_at=str(pl.get("deadline_at") or default_deadline_at or "") or None,
        loaded_rows=row.get("value") if row.get("value") is not None else pl.get("loaded_rows"),
        expected_total=raw_tot,
        expected_total_source=normalize_expected_total_source(pl.get("expected_total_source"), has_tot),
        expected_total_observed_at=pl.get("expected_total_observed_at"),
        job_status=str(pl.get("job_status")).upper() if pl.get("job_status") is not None else None,
        completed_at=pl.get("completed_at"),
        completion_source=pl.get("completion_source"),
        rate_per_second=pl.get("rate") if "rate" in pl else pl.get("rate_per_second"),
        retry_attempt=int(pl.get("retry_attempt") or 0),
        partition_key=str(pl.get("partition_key") or ""),
        run_id=str(pl.get("run_id") or "default"),
        completed_flag=comp_flag,
    )


def assess_input_quality(
    rows: list[dict[str, Any]],
    *,
    eval_time: str | None = None,
    max_metadata_stale_min: float = 180.0,
) -> tuple[list[BatchProgress], InputQualityAssessment]:
    """Validate, sanitize, and assess input quality across all 13 Agent 1 boundary conditions.

    Handles: Null, NaN, Infinity, negative, zero, missing timezone, backward/out-of-order
    timestamp, duplicate checkpoints, counter reset, batch restart, dynamic expected_total
    changes, loaded_rows > expected_total, and stale metadata.
    """
    if not rows:
        return [], InputQualityAssessment(
            status=InputQualityStatus.INSUFFICIENT,
            is_usable_for_eta=False,
            issues=["empty_checkpoint_list"],
            reason_codes=[EtaReasonCode.INPUT_QUALITY_INVALID],
        )

    issues: list[str] = []
    reason_codes: list[str] = []
    sanitized: list[BatchProgress] = []
    dropped = 0
    dups = 0
    counter_reset = False
    batch_restart = False
    dynamic_total = False
    loaded_exceeds = False
    metadata_stale = False
    missing_tz = False
    out_of_order = False

    seen_ts: set[str] = set()
    prev_dt: datetime | None = None
    prev_loaded: float | None = None
    prev_run_id: str | None = None
    prev_retry: int | None = None
    prev_exp_tot: float | None = None

    eval_dt, _, _ = parse_timestamp_strict(eval_time) if eval_time else (None, False, None)

    for raw in rows:
        prog = parse_progress_from_row(raw)
        c_dt, has_tz, ts_err = parse_timestamp_strict(prog.collected_at)
        if ts_err or c_dt is None:
            dropped += 1
            issues.append(f"invalid_timestamp:{ts_err}")
            continue
        if not has_tz:
            missing_tz = True
            issues.append("missing_timezone")

        # Duplicate checkpoint check (identical collected_at & run_id & retry_attempt)
        dup_key = f"{prog.collected_at}|{prog.run_id}|{prog.retry_attempt}"
        if dup_key in seen_ts:
            dups += 1
            issues.append("duplicate_checkpoint")
            if EtaReasonCode.CHECKPOINT_DUPLICATE not in reason_codes:
                reason_codes.append(EtaReasonCode.CHECKPOINT_DUPLICATE)
            continue
        seen_ts.add(dup_key)

        # Out-of-order / backward timestamp check
        if prev_dt is not None:
            try:
                if c_dt < prev_dt:
                    out_of_order = True
                    issues.append("backward_timestamp")
                    if EtaReasonCode.CHECKPOINT_OUT_OF_ORDER not in reason_codes:
                        reason_codes.append(EtaReasonCode.CHECKPOINT_OUT_OF_ORDER)
            except TypeError:
                # Mixed naive & aware datetimes!
                missing_tz = True
                issues.append("mixed_timezone_awareness")

        # Validate numeric fields: Null / NaN / Inf / negative
        if not is_finite_number(prog.loaded_rows):
            dropped += 1
            issues.append("invalid_loaded_rows_null_nan_inf")
            continue
        loaded_val = float(prog.loaded_rows)  # type: ignore[arg-type]
        if loaded_val < 0.0:
            dropped += 1
            issues.append("negative_loaded_rows")
            continue
        prog.loaded_rows = loaded_val

        if prog.rate_per_second is not None:
            if not is_finite_number(prog.rate_per_second):
                issues.append("invalid_rate_nan_inf")
                prog.rate_per_second = None
            else:
                r_val = float(prog.rate_per_second)
                if r_val < 0.0:
                    issues.append("negative_rate")
                    prog.input_quality_status = InputQualityStatus.INVALID
                prog.rate_per_second = r_val
        else:
            issues.append("missing_rate")

        if prog.expected_total is not None:
            if not is_finite_number(prog.expected_total):
                issues.append("invalid_expected_total_nan_inf")
                prog.expected_total = None
            else:
                et_val = float(prog.expected_total)
                if et_val <= 0.0:
                    issues.append("nonpositive_expected_total")
                    prog.expected_total = None
                else:
                    prog.expected_total = et_val
                    if prev_exp_tot is not None and abs(et_val - prev_exp_tot) / max(prev_exp_tot, 1.0) > 0.01:
                        dynamic_total = True
                        issues.append("dynamic_expected_total_changed")
                    prev_exp_tot = et_val
                    if loaded_val > et_val * 1.001:
                        loaded_exceeds = True
                        issues.append("loaded_exceeds_expected_total")
                        if EtaReasonCode.LOADED_EXCEEDS_EXPECTED not in reason_codes:
                            reason_codes.append(EtaReasonCode.LOADED_EXCEEDS_EXPECTED)

        # Metadata staleness check
        if prog.expected_total_observed_at:
            obs_dt, _, obs_err = parse_timestamp_strict(prog.expected_total_observed_at)
            ref_dt = eval_dt or c_dt
            if not obs_err and obs_dt is not None and ref_dt is not None:
                try:
                    age_min = (ref_dt - obs_dt).total_seconds() / 60.0
                    if age_min > max_metadata_stale_min:
                        metadata_stale = True
                        issues.append(f"stale_expected_total_metadata:{age_min:.0f}m")
                        if EtaReasonCode.ETL_METADATA_STALE not in reason_codes:
                            reason_codes.append(EtaReasonCode.ETL_METADATA_STALE)
                except TypeError:
                    missing_tz = True

        # Batch restart & counter reset detection
        if prev_run_id is not None and (prog.run_id != prev_run_id or (prev_retry is not None and prog.retry_attempt > prev_retry)):
            batch_restart = True
            issues.append("batch_restart_detected")
            if EtaReasonCode.BATCH_RESTARTED not in reason_codes:
                reason_codes.append(EtaReasonCode.BATCH_RESTARTED)
        elif prev_loaded is not None and loaded_val + 1e-6 < prev_loaded:
            counter_reset = True
            issues.append("counter_reset_detected")
            if EtaReasonCode.COUNTER_RESET not in reason_codes:
                reason_codes.append(EtaReasonCode.COUNTER_RESET)

        prev_dt = c_dt
        prev_loaded = loaded_val
        prev_run_id = prog.run_id
        prev_retry = prog.retry_attempt
        sanitized.append(prog)

    # Sort chronologically if out-of-order (preserving determinism without dropping valid observations)
    if out_of_order and sanitized:
        try:
            sanitized.sort(key=lambda x: parse_timestamp_strict(x.collected_at)[0] or datetime.min)
        except TypeError:
            pass

    # If batch restarted, isolate latest run_id/retry_attempt for ETA computation
    if batch_restart and sanitized:
        latest_run = sanitized[-1].run_id
        latest_retry = sanitized[-1].retry_attempt
        sanitized = [p for p in sanitized if p.run_id == latest_run and p.retry_attempt == latest_retry]

    # Classify overall InputQualityStatus
    if not sanitized:
        status = InputQualityStatus.INVALID
        usable = False
        if EtaReasonCode.INPUT_QUALITY_INVALID not in reason_codes:
            reason_codes.append(EtaReasonCode.INPUT_QUALITY_INVALID)
    elif any(p.rate_per_second is not None and p.rate_per_second < 0.0 for p in sanitized[-1:]):
        status = InputQualityStatus.INVALID
        usable = False
        if EtaReasonCode.INPUT_QUALITY_INVALID not in reason_codes:
            reason_codes.append(EtaReasonCode.INPUT_QUALITY_INVALID)
    elif sanitized[-1].rate_per_second is None:
        status = InputQualityStatus.INSUFFICIENT
        usable = False
        if EtaReasonCode.INPUT_QUALITY_DEGRADED not in reason_codes:
            reason_codes.append(EtaReasonCode.INPUT_QUALITY_DEGRADED)
    elif metadata_stale:
        status = InputQualityStatus.STALE
        usable = True
    elif counter_reset or loaded_exceeds or out_of_order or dynamic_total:
        status = InputQualityStatus.INCONSISTENT
        usable = True
        if EtaReasonCode.INPUT_QUALITY_DEGRADED not in reason_codes:
            reason_codes.append(EtaReasonCode.INPUT_QUALITY_DEGRADED)
    elif missing_tz or dups > 0 or dropped > 0 or batch_restart:
        status = InputQualityStatus.DEGRADED
        usable = True
        if EtaReasonCode.INPUT_QUALITY_DEGRADED not in reason_codes:
            reason_codes.append(EtaReasonCode.INPUT_QUALITY_DEGRADED)
    else:
        status = InputQualityStatus.VALID
        usable = True

    return sanitized, InputQualityAssessment(
        status=status,
        is_usable_for_eta=usable,
        issues=issues,
        reason_codes=reason_codes,
        sanitized_checkpoint_count=len(sanitized),
        dropped_checkpoint_count=dropped,
        duplicate_checkpoint_count=dups,
        counter_reset_detected=counter_reset,
        batch_restart_detected=batch_restart,
        dynamic_total_changed=dynamic_total,
        loaded_exceeds_expected=loaded_exceeds,
        metadata_stale=metadata_stale,
        missing_timezone_detected=missing_tz,
        out_of_order_detected=out_of_order,
    )
