"""SP-M02.1 Agent 5 — Sealed Holdout Generator & Manifest (F-52).

Freezes all previously observed seeds (7, 19, 42, 101..130, 201..230) and creates a
strictly disjoint, locked holdout seed range (501..530) with an independent 10-regime
generator covering conditions NOT present in v1/v2/v2.1.
"""
from __future__ import annotations

import hashlib
import json
import random
from datetime import datetime, timedelta, timezone
from typing import Any

TZ_VN = timezone(timedelta(hours=7))

# Explicitly frozen previously observed seeds — NEVER reused in sealed holdout!
OBSERVED_FROZEN_SEEDS: tuple[int, ...] = (7, 19, 42) + tuple(range(101, 131)) + tuple(range(201, 231))

# Brand-new sealed holdout seeds (30 seeds, strictly disjoint from OBSERVED_FROZEN_SEEDS)
SEALED_HOLDOUT_SEEDS: tuple[int, ...] = tuple(range(501, 531))

UNSEEN_HOLDOUT_REGIMES: tuple[str, ...] = (
    "upstream_delayed_ontime",
    "upstream_delayed_late",
    "partial_recovery_still_late",
    "missing_checkpoint_late",
    "size_surge_2x_late",
    "expected_total_noisy_ontime",
    "expected_total_noisy_late",
    "slow_start_full_recovery_unseen",
    "fast_start_abrupt_slow_tail_unseen",
    "intermittent_short_dip_ontime",
)


def generate_unseen_holdout_batch(
    *,
    seed: int,
    regime: str,
    batch_date: str = "2026-09-10",
    fixed_sla_minutes: float = 240.0,
    step_min: float = 30.0,
) -> dict[str, Any]:
    """Independent batch generator with unseen regimes, upstream delays, missing checkpoints & noisy expected_total.

    Deadline is ALWAYS pre-declared BEFORE simulating batch execution (F-32 zero temporal leakage).
    """
    rng = random.Random(seed)
    base_start = datetime.fromisoformat(f"{batch_date}T01:00:00+07:00")
    deadline_dt = base_start + timedelta(minutes=fixed_sla_minutes)
    is_weekend = base_start.weekday() >= 5

    true_total = 1_000_000.0 * rng.uniform(0.92, 1.08)
    reported_total = true_total
    startup_delay_min = 0.0
    drop_checkpoint_idx: int | None = None

    if regime == "size_surge_2x_late":
        true_total = 2_000_000.0 * rng.uniform(0.95, 1.05)
        reported_total = true_total
    elif regime == "expected_total_noisy_ontime":
        err = rng.choice((-0.20, -0.10, -0.05, 0.05, 0.10, 0.20))
        reported_total = true_total * (1.0 + err)
    elif regime == "expected_total_noisy_late":
        err = rng.choice((-0.10, -0.05, 0.05, 0.10, 0.20))
        reported_total = true_total * (1.0 + err)
    elif regime == "upstream_delayed_ontime":
        startup_delay_min = rng.uniform(45.0, 58.0)
    elif regime == "upstream_delayed_late":
        startup_delay_min = rng.uniform(70.0, 95.0)
    elif regime == "missing_checkpoint_late":
        drop_checkpoint_idx = rng.choice((2, 3))

    def _rate_at(el: float, pct: float) -> float:
        noise = rng.uniform(0.96, 1.04)
        if regime == "upstream_delayed_ontime":
            return 128.0 * noise
        if regime == "upstream_delayed_late":
            return 84.0 * noise
        if regime == "partial_recovery_still_late":
            # Starts slow (~45/s) then accelerates partially (~72/s after 130m) — STILL misses 240m SLA!
            return (45.0 if el < 130.0 else 72.0) * noise
        if regime == "missing_checkpoint_late":
            return 56.0 * noise
        if regime == "size_surge_2x_late":
            return 112.0 * noise
        if regime == "expected_total_noisy_ontime":
            return 94.0 * noise
        if regime == "expected_total_noisy_late":
            return 52.0 * noise
        if regime == "slow_start_full_recovery_unseen":
            # Smooth piecewise ramp-up: slow until 115m (~48/s), then strong recovery (~175/s) -> finishes ~178m
            return (48.0 if el < 115.0 else 175.0) * noise
        if regime == "fast_start_abrupt_slow_tail_unseen":
            # Fast up to 65% progress (~120/s), then drops abruptly to ~20/s -> misses SLA
            return (120.0 if pct < 0.65 else 20.0) * noise
        if regime == "intermittent_short_dip_ontime":
            # Brief slowdown only at 60..80m (~42/s), normal ~105/s otherwise -> finishes ~190m
            return (42.0 if 55.0 <= el <= 85.0 else 105.0) * noise
        raise ValueError(f"Unknown holdout regime: {regime}")

    # Simulate in 5-minute physical substeps from startup_delay_min until completion
    dt_sub = 5.0
    t_cur = startup_delay_min
    loaded = 0.0
    sub_trace: list[tuple[float, float, float]] = []
    while loaded < true_total and t_cur < 600.0:
        pct = loaded / max(true_total, 1.0)
        r_s = max(0.5, _rate_at(t_cur, pct))
        step_rows = r_s * dt_sub * 60.0
        if loaded + step_rows >= true_total:
            frac = (true_total - loaded) / max(step_rows, 1e-9)
            t_cur += dt_sub * frac
            loaded = true_total
            sub_trace.append((t_cur, loaded, r_s))
            break
        loaded += step_rows
        t_cur += dt_sub
        sub_trace.append((t_cur, loaded, r_s))

    actual_finish_min = round(t_cur, 2)
    breached_sla = actual_finish_min > fixed_sla_minutes

    # Sample checkpoints on schedule (starting after startup_delay_min)
    raw_cps = []
    if startup_delay_min > 0:
        first_mark = round(startup_delay_min + 15.0, 2)
        marks = [first_mark + k * step_min for k in range(20) if first_mark + k * step_min < actual_finish_min]
    else:
        marks = [step_min * k for k in range(1, 20) if step_min * k < actual_finish_min]

    for idx_m, m_t in enumerate(marks):
        if drop_checkpoint_idx is not None and idx_m == drop_checkpoint_idx:
            continue  # simulate dropped checkpoint
        # Find latest substep <= m_t
        pt = next((x for x in reversed(sub_trace) if x[0] <= m_t + 1e-6), sub_trace[0])
        cp_dt = base_start + timedelta(minutes=m_t)
        raw_cps.append({
            "collected_at": cp_dt.isoformat(),
            "elapsed_min": round(m_t, 2),
            "loaded": round(pt[1], 2),
            "total": round(reported_total, 2),
            "true_total": round(true_total, 2),
            "rate_per_s": round(pt[2], 3),
            "is_weekend": is_weekend,
            "actual_remaining_min": round(max(0.0, actual_finish_min - m_t), 2),
        })

    # Final completion checkpoint
    fin_dt = base_start + timedelta(minutes=actual_finish_min)
    raw_cps.append({
        "collected_at": fin_dt.isoformat(),
        "elapsed_min": actual_finish_min,
        "loaded": round(true_total, 2),
        "total": round(reported_total, 2),
        "true_total": round(true_total, 2),
        "rate_per_s": round(sub_trace[-1][2], 3),
        "is_weekend": is_weekend,
        "actual_remaining_min": 0.0,
        "completed": True,
    })

    return {
        "batch_id": f"holdout:{regime}:s{seed}",
        "regime": regime,
        "seed": seed,
        "batch_date": batch_date,
        "batch_started_at": base_start.isoformat(),
        "deadline_iso": deadline_dt.isoformat(),
        "fixed_sla_minutes": fixed_sla_minutes,
        "startup_delay_min": round(startup_delay_min, 2),
        "true_total": round(true_total, 2),
        "reported_total": round(reported_total, 2),
        "actual_finish_min": actual_finish_min,
        "breached_sla": breached_sla,
        "checkpoints": raw_cps,
    }


def build_holdout_manifest() -> dict[str, Any]:
    """Build deterministic SHA-256 manifest locking holdout seeds & regimes."""
    assert set(OBSERVED_FROZEN_SEEDS).isdisjoint(set(SEALED_HOLDOUT_SEEDS)), "Holdout seeds MUST be disjoint from observed seeds!"
    spec = {
        "manifest_version": "SP-M02.1-sealed-holdout-v1",
        "observed_frozen_seeds_count": len(OBSERVED_FROZEN_SEEDS),
        "observed_frozen_seeds_ranges": ["7", "19", "42", "101..130", "201..230"],
        "sealed_holdout_seeds": list(SEALED_HOLDOUT_SEEDS),
        "unseen_holdout_regimes": list(UNSEEN_HOLDOUT_REGIMES),
        "total_holdout_batches": len(SEALED_HOLDOUT_SEEDS) * len(UNSEEN_HOLDOUT_REGIMES),
    }
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True).encode("utf-8")).hexdigest()
    spec["sha256_lock"] = digest
    return spec
