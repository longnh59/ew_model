"""SP-M03 Agent 2 — Batch Lifecycle State Machine & Strict Historical Eligibility (F-54).

Eliminates F-54:
  - completed=False NEVER becomes COMPLETED even if loaded >= expected_total.
  - NEVER derives expected_total from last loaded and then uses 98% of that same value to prove completion.
  - Isolates runs by (observed_for, run_id, partition_key, segment_key, retry_attempt).
  - Enforces strict causal visibility: BOTH completed_at < eval_time AND evidence_observed_at < eval_time.
  - Separates job_execution_success vs data_quality_success, supports valid zero-row completions,
    and excludes anomaly-marked / incomplete / failed / cancelled / retrying batches from official history.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

import eta_contracts as ec
import eta_strategy


TERMINAL_FAIL_STATUSES = {"FAILED", "ERROR", "ABORTED", "TIMEOUT"}
TERMINAL_CANCEL_STATUSES = {"CANCELLED", "CANCELED", "SKIPPED"}
TERMINAL_SUCCESS_STATUSES = {"COMPLETED", "SUCCEEDED", "SUCCESS"}
ACTIVE_STATUSES = {"RUNNING", "IN_PROGRESS", "STARTED"}
PENDING_STATUSES = {"PENDING", "QUEUED", "SCHEDULED"}
RETRY_STATUSES = {"RETRYING", "RESTARTING"}


def _dt_lt(ts_a: str | None, ts_b: str | None) -> bool:
    """Strict causal timestamp comparison ts_a < ts_b (handles timezone safely)."""
    da, _, ea = ec.parse_timestamp_strict(ts_a)
    db, _, eb = ec.parse_timestamp_strict(ts_b)
    if ea or eb or da is None or db is None:
        return False
    try:
        return da < db
    except TypeError:
        # Fallback to naive UTC-normalized comparison only if one is naive
        return da.replace(tzinfo=None) < db.replace(tzinfo=None)


def evaluate_batch_completion(
    run_rows: list[dict[str, Any]],
    *,
    before_collected_at: str,
    stall_rate_threshold: float = 5.0,
    min_valid_dq_ratio: float = 0.20,
) -> ec.BatchCompletionEvidence:
    """Classify batch lifecycle state & determine whether batch is strictly eligible for official history."""
    if not run_rows:
        return ec.BatchCompletionEvidence(
            is_completed=False,
            lifecycle_state=ec.BatchLifecycleState.UNKNOWN,
            eligible_for_history=False,
            exclusion_reason="empty_run_rows",
        )

    last_row = run_rows[-1]
    last_pl = last_row.get("payload_dict") if isinstance(last_row.get("payload_dict"), dict) else {}
    raw_completed = last_pl.get("completed")
    job_status = str(last_pl.get("job_status") or "").strip().upper()
    retry_attempt = int(last_pl.get("retry_attempt") or 0)
    completed_at = last_pl.get("completed_at")
    completion_source = last_pl.get("completion_source")
    evidence_observed_at = last_pl.get("evidence_observed_at") or last_row.get("collected_at")
    excluded_anom = bool(last_pl.get("excluded_anomaly") or last_pl.get("dq_excluded") or last_row.get("excluded"))
    dq_status = str(last_pl.get("dq_status") or "").strip().upper()
    zero_rows_valid = bool(last_pl.get("zero_rows_valid", False))

    last_loaded = float(last_row.get("value") or 0.0) if ec.is_finite_number(last_row.get("value")) else 0.0
    exp_tot = float(last_pl["expected_total"]) if ec.is_finite_number(last_pl.get("expected_total")) and float(last_pl["expected_total"]) > 0 else None
    last_rate = float(last_pl["rate"]) if ec.is_finite_number(last_pl.get("rate")) else None

    # 1. Explicit failure / cancellation / retry / pending states take priority
    if job_status in TERMINAL_FAIL_STATUSES:
        return ec.BatchCompletionEvidence(
            is_completed=False,
            lifecycle_state=ec.BatchLifecycleState.FAILED,
            completed_at=completed_at,
            completion_source=completion_source or "job_status",
            evidence_observed_at=evidence_observed_at,
            job_execution_success=False,
            data_quality_success=False,
            eligible_for_history=False,
            exclusion_reason="job_failed",
        )

    if job_status in TERMINAL_CANCEL_STATUSES:
        return ec.BatchCompletionEvidence(
            is_completed=False,
            lifecycle_state=ec.BatchLifecycleState.CANCELLED,
            completed_at=completed_at,
            completion_source=completion_source or "job_status",
            evidence_observed_at=evidence_observed_at,
            job_execution_success=False,
            data_quality_success=False,
            eligible_for_history=False,
            exclusion_reason="job_cancelled",
        )

    if job_status in RETRY_STATUSES:
        return ec.BatchCompletionEvidence(
            is_completed=False,
            lifecycle_state=ec.BatchLifecycleState.RETRYING,
            evidence_observed_at=evidence_observed_at,
            job_execution_success=None,
            data_quality_success=None,
            eligible_for_history=False,
            exclusion_reason="batch_retrying",
        )

    if job_status in PENDING_STATUSES:
        return ec.BatchCompletionEvidence(
            is_completed=False,
            lifecycle_state=ec.BatchLifecycleState.PENDING,
            evidence_observed_at=evidence_observed_at,
            job_execution_success=None,
            data_quality_success=None,
            eligible_for_history=False,
            exclusion_reason="batch_pending",
        )

    # 2. F-54 core guard: completed=False NEVER transitions to COMPLETED (even if loaded >= expected_total!)
    if raw_completed is False or job_status in ACTIVE_STATUSES:
        st_state = (
            ec.BatchLifecycleState.STALLED
            if (last_rate is not None and last_rate <= stall_rate_threshold and len(run_rows) >= 2)
            else ec.BatchLifecycleState.RUNNING
        )
        return ec.BatchCompletionEvidence(
            is_completed=False,
            lifecycle_state=st_state,
            evidence_observed_at=evidence_observed_at,
            job_execution_success=None,
            data_quality_success=None,
            eligible_for_history=False,
            exclusion_reason="batch_not_completed_explicit_false_or_running",
        )

    # 3. Require explicit, independent completion evidence (NEVER self-proving loaded >= 98% of loaded!)
    has_explicit_completion = (
        raw_completed is True
        or job_status in TERMINAL_SUCCESS_STATUSES
        or (bool(completed_at) and bool(completion_source))
    )
    if not has_explicit_completion:
        return ec.BatchCompletionEvidence(
            is_completed=False,
            lifecycle_state=ec.BatchLifecycleState.UNKNOWN,
            evidence_observed_at=evidence_observed_at,
            job_execution_success=None,
            data_quality_success=None,
            eligible_for_history=False,
            exclusion_reason="missing_completion_evidence",
        )

    eff_completed_at = str(completed_at or last_row.get("collected_at") or "")
    eff_source = str(completion_source or ("completed_flag" if raw_completed is True else "job_status"))

    # 4. Strict causal guard: BOTH completion time AND time evidence became known must be < eval_time!
    if not _dt_lt(eff_completed_at, before_collected_at):
        return ec.BatchCompletionEvidence(
            is_completed=False,
            lifecycle_state=ec.BatchLifecycleState.RUNNING,
            completed_at=eff_completed_at,
            completion_source=eff_source,
            evidence_observed_at=evidence_observed_at,
            job_execution_success=None,
            data_quality_success=None,
            eligible_for_history=False,
            exclusion_reason="completed_at_not_before_eval_time",
        )

    if not _dt_lt(evidence_observed_at, before_collected_at):
        return ec.BatchCompletionEvidence(
            is_completed=False,
            lifecycle_state=ec.BatchLifecycleState.UNKNOWN,
            completed_at=eff_completed_at,
            completion_source=eff_source,
            evidence_observed_at=evidence_observed_at,
            job_execution_success=None,
            data_quality_success=None,
            eligible_for_history=False,
            exclusion_reason="completion_metadata_arrived_after_eval_time",
        )

    # 5. Distinguish job_execution_success vs data_quality_success
    job_ok = True
    dq_ok = True
    excl_reason: str | None = None

    if excluded_anom or dq_status in ("FAIL", "REJECTED", "INVALID"):
        dq_ok = False
        excl_reason = "excluded_anomaly_or_dq_failed"
    elif last_loaded <= 0.0:
        if zero_rows_valid:
            dq_ok = True
        else:
            dq_ok = False
            excl_reason = "completed_zero_rows_without_valid_flag"
    elif exp_tot is not None and last_loaded < (exp_tot * min_valid_dq_ratio):
        # Completed job with suspiciously incomplete data (<20% of expected) -> job ok, DQ NOT ok!
        dq_ok = False
        excl_reason = "completed_abnormally_low_rows_incomplete_data"

    return ec.BatchCompletionEvidence(
        is_completed=True,
        lifecycle_state=ec.BatchLifecycleState.COMPLETED,
        completed_at=eff_completed_at,
        completion_source=eff_source,
        evidence_observed_at=evidence_observed_at,
        job_execution_success=job_ok,
        data_quality_success=dq_ok,
        eligible_for_history=bool(job_ok and dq_ok),
        exclusion_reason=excl_reason,
    )


def extract_eligible_historical_batches(
    rows: list[dict[str, Any]],
    *,
    table_name: str,
    before_collected_at: str,
    deadline_hm: str,
    deadline_day_offset: int = 1,
    default_batch_start_hm: str = "01:00",
    max_batches: int = 60,
    partition_key: str = "",
    segment_key: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Group rows strictly by batch identity and return (eligible_batches, excluded_audit).

    Prevents cross-mixing of run_id, retry_attempt, partition_key, and segment_key.
    """
    grouped: dict[tuple[str, str, str, str, int], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        pl = r.get("payload_dict") if isinstance(r.get("payload_dict"), dict) else {}
        p_key = str(pl.get("partition_key") or "")
        s_key = str(r.get("segment_key") or pl.get("segment_key") or "")
        # Respect partition & segment scope when caller targets a specific partition/segment
        if partition_key and p_key and p_key != partition_key:
            continue
        if segment_key and s_key and s_key != segment_key:
            continue
        run_id = str(pl.get("run_id") or "default")
        retry = int(pl.get("retry_attempt") or 0)
        obs_d = str(r.get("observed_for") or "")
        grouped[(obs_d, run_id, p_key, s_key, retry)].append(r)

    eligible: list[dict[str, Any]] = []
    excluded_audit: list[dict[str, Any]] = []

    for key in sorted(grouped.keys()):
        obs_d, run_id, p_key, s_key, retry = key
        run_rows = grouped[key]
        # Ensure chronological sort within isolated run
        run_rows.sort(key=lambda x: str(x.get("collected_at") or ""))

        ev = evaluate_batch_completion(run_rows, before_collected_at=before_collected_at)
        bid = f"{table_name}:{obs_d}:{run_id}:r{retry}" + (f":p={p_key}" if p_key else "")
        if not ev.eligible_for_history:
            excluded_audit.append({
                "batch_id": bid,
                "observed_for": obs_d,
                "lifecycle_state": ev.lifecycle_state,
                "job_execution_success": ev.job_execution_success,
                "data_quality_success": ev.data_quality_success,
                "exclusion_reason": ev.exclusion_reason,
            })
            continue

        last_row = run_rows[-1]
        last_pl = last_row.get("payload_dict") or {}
        actual_loaded_total = float(last_row.get("value") or 0.0)
        reported_exp = (
            float(last_pl["expected_total"])
            if ec.is_finite_number(last_pl.get("expected_total")) and float(last_pl["expected_total"]) > 0
            else None
        )
        # For a strictly COMPLETED historical batch, its true realized total is actual_loaded_total!
        realized_total = actual_loaded_total if actual_loaded_total > 0 else (reported_exp or 0.0)

        # Build checkpoints cleanly (even if only 1 completion checkpoint or missing intermediate checkpoints)
        clk = eta_strategy.resolve_batch_clock_and_checkpoints(
            run_rows,
            observed_for=obs_d,
            deadline_hm=deadline_hm,
            deadline_day_offset=deadline_day_offset,
            default_batch_start_hm=default_batch_start_hm,
            expected_total=realized_total if realized_total > 0 else None,
        )
        if not clk.get("valid"):
            excluded_audit.append({
                "batch_id": bid,
                "observed_for": obs_d,
                "lifecycle_state": ev.lifecycle_state,
                "exclusion_reason": "invalid_clock_timestamps",
            })
            continue

        fin_min = float(clk["checkpoints"][-1]["elapsed_min"])
        cps_hist = [
            {**cp, "actual_remaining_min": max(0.0, fin_min - float(cp["elapsed_min"]))}
            for cp in clk["checkpoints"]
        ]
        eligible.append({
            "batch_id": bid,
            "observed_for": obs_d,
            "run_id": run_id,
            "partition_key": p_key,
            "segment_key": s_key,
            "retry_attempt": retry,
            "completed_at": ev.completed_at,
            "evidence_observed_at": ev.evidence_observed_at,
            "completion_source": ev.completion_source,
            "actual_finish_min": fin_min,
            "actual_total": realized_total,
            "expected_total": realized_total,
            "reported_expected_total": reported_exp,
            "zero_rows_valid": bool(last_pl.get("zero_rows_valid", False) and realized_total == 0.0),
            "is_weekend": bool(clk["checkpoints"][-1].get("is_weekend", False)),
            "checkpoints": cps_hist,
        })

    return eligible[-max_batches:], excluded_audit
