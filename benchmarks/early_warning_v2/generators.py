"""Independent multi-seed synthetic generators for Benchmark v2 (F-32 & Agent 3).

Strict anti-leakage guarantees:
  - Fixed SLA deadlines are declared BEFORE batch simulation starts.
  - Ground truth (breached_sla) is computed ONLY AFTER simulation completes.
  - 30 pre-declared deterministic seeds SEEDS_30 = (101..130), zero cherry-picking.
  - Completely independent from dq_ew/simulate.py.
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta

SEEDS_30: tuple[int, ...] = tuple(range(101, 131))

DOW_FACTOR_DEFAULT = {
    0: 1.12,
    1: 1.05,
    2: 1.02,
    3: 1.00,
    4: 1.08,
    5: 0.78,
    6: 0.70,
}


def make_dates(start_date: str, n_days: int) -> list[str]:
    base = datetime.fromisoformat(start_date)
    return [(base + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n_days)]


def iso_at(day: str, hhmm: str = "05:00:00") -> str:
    return f"{day}T{hhmm}+07:00"


def is_end_of_month(day: str) -> bool:
    d = datetime.fromisoformat(day)
    return (d + timedelta(days=1)).month != d.month


def is_end_of_quarter(day: str) -> bool:
    d = datetime.fromisoformat(day)
    return is_end_of_month(day) and d.month in (3, 6, 9, 12)


def generate_ar1_seasonal_series(
    *,
    seed: int,
    n_days: int = 75,
    base_level: float = 12000.0,
    daily_trend: float = 0.0,
    ar_phi: float = 0.35,
    noise_rel: float = 0.035,
    dow_factors: dict[int, float] | None = None,
    eom_multiplier: float = 1.0,
    eoq_multiplier: float = 1.0,
    monthly_amp: float = 0.0,
    start_date: str = "2026-06-01",
    floor: float = 0.0,
) -> list[dict]:
    """Generate AR(1) + weekly + optional monthly/EOM/EOQ seasonal series."""
    rng = random.Random(seed)
    factors = dow_factors or DOW_FACTOR_DEFAULT
    dates = make_dates(start_date, n_days)
    out = []
    eps_prev = 0.0
    for i, d in enumerate(dates):
        dt_obj = datetime.fromisoformat(d)
        dow = dt_obj.weekday()
        level = base_level + daily_trend * i
        m_factor = 1.0 + monthly_amp * math.sin(2.0 * math.pi * (dt_obj.day - 1) / 30.0)
        cal_mult = factors[dow] * m_factor
        if is_end_of_month(d):
            cal_mult *= eom_multiplier
        if is_end_of_quarter(d):
            cal_mult *= eoq_multiplier
        expected = max(floor, level * cal_mult)
        shock = rng.gauss(0.0, noise_rel * max(expected, 1.0))
        eps = ar_phi * eps_prev + math.sqrt(max(0.0, 1.0 - ar_phi * ar_phi)) * shock
        eps_prev = eps
        val = max(floor, expected + eps)
        out.append({
            "idx": i,
            "day": d,
            "dow": dow,
            "expected": expected,
            "value": val,
        })
    return out


def generate_rate_series(
    *,
    seed: int,
    n_days: int = 75,
    base_rate: float = 0.012,
    noise_sd: float = 0.0018,
    denom_mean: int = 12000,
    start_date: str = "2026-06-01",
) -> list[dict]:
    rng = random.Random(seed)
    dates = make_dates(start_date, n_days)
    out = []
    for i, d in enumerate(dates):
        denom = max(50, int(rng.gauss(denom_mean, denom_mean * 0.05)))
        rate = max(0.0, min(1.0, rng.gauss(base_rate, noise_sd)))
        out.append({
            "idx": i,
            "day": d,
            "denominator": denom,
            "value": rate,
            "numerator": round(rate * denom, 2),
        })
    return out


def generate_categorical_series(
    *,
    seed: int,
    n_days: int = 45,
    base_probs: dict[str, float] | None = None,
    total_rows: int = 20000,
    start_date: str = "2026-07-15",
) -> list[dict]:
    rng = random.Random(seed)
    probs = base_probs or {"A": 0.42, "B": 0.31, "C": 0.17, "D": 0.10}
    dates = make_dates(start_date, n_days)
    out = []
    for i, d in enumerate(dates):
        noisy = {k: max(0.001, p + rng.gauss(0.0, 0.006)) for k, p in probs.items()}
        s = sum(noisy.values())
        counts = {k: max(1, int(round((v / s) * total_rows))) for k, v in noisy.items()}
        out.append({"idx": i, "day": d, "counts": counts})
    return out


def generate_storage_series(
    *,
    seed: int,
    n_days: int = 48,
    start_bytes: float = 1.18e12,
    mode: str = "linear",
    daily_growth: float = 1.8e10,
    exp_rate: float = 0.025,
    start_date: str = "2026-07-15",
) -> list[dict]:
    rng = random.Random(seed)
    dates = make_dates(start_date, n_days)
    out = []
    cur = start_bytes
    for i, d in enumerate(dates):
        if i > 0:
            if mode == "linear":
                cur += daily_growth * rng.uniform(0.92, 1.08)
            else:
                cur = cur * (1.0 + exp_rate * rng.uniform(0.92, 1.08))
        out.append({"idx": i, "day": d, "value": round(cur, 2)})
    return out


def generate_correlated_z_history(
    *,
    seed: int,
    n_days: int = 35,
    metrics: tuple[str, ...] = ("m_rows", "m_sum", "m_null", "m_runtime"),
    start_date: str = "2026-07-15",
) -> list[dict]:
    rng = random.Random(seed)
    dates = make_dates(start_date, n_days)
    out = []
    for i, d in enumerate(dates):
        common = rng.gauss(0.0, 0.85)
        vec = {
            metrics[0]: round(common + rng.gauss(0.0, 0.35), 4),
            metrics[1]: round(common + rng.gauss(0.0, 0.35), 4),
            metrics[2]: round(-0.3 * common + rng.gauss(0.0, 0.70), 4),
            metrics[3]: round(0.4 * common + rng.gauss(0.0, 0.65), 4),
        }
        out.append({"idx": i, "day": d, "vector": vec})
    return out


def generate_fixed_sla_batch(
    *,
    seed: int,
    batch_date: str,
    archetype: str,
    fixed_sla_minutes: float = 240.0,
    expected_rows: float = 1_000_000.0,
    step_min: float = 15.0,
) -> dict:
    """Generate a single ETL batch with a PRE-DECLARED fixed SLA deadline (F-32).

    `fixed_sla_minutes` (default 240 min = 05:00 from 01:00 start) is NEVER
    altered based on actual_finish. `breached_sla` ground truth is derived
    solely AFTER the batch completes.

    Supported archetypes:
      - linear_late: steady slow rate (~55 rows/s -> ~300 min > 240 min SLA)
      - linear_ontime: steady normal rate (~115 rows/s -> ~145 min < 240 min SLA)
      - early_completion: fast rate (~135 rows/s -> ~125 min << 240 min SLA)
      - near_deadline: rate tuned around ~69.5 rows/s (finishes ~225..260 min,
        naturally spanning just-on-time and just-late across seeds!)
      - nonlinear_slow_tail: fast first 60% (~115 rows/s), then 4.2x slower tail
        (~27 rows/s -> genuinely finishes ~285..325 min > 240 min SLA!)
      - nonlinear_slow_start_recover: slow first 35% (~48 rows/s), then recovers
        to ~140 rows/s -> finishes ~185..205 min < 240 min SLA (no breach!)
      - mid_stall: normal ~105 rows/s until 40%, then stalls at ~2 rows/s for
        90 min, then resumes -> finishes ~265..285 min > 240 min SLA!
    """
    rng = random.Random(seed)
    dow = datetime.fromisoformat(batch_date).weekday()
    is_wknd = dow >= 5
    # Fixed pre-declared SLA timestamp (01:00 + fixed_sla_minutes)
    t_start = datetime.fromisoformat(f"{batch_date}T01:00:00+07:00")
    deadline_dt = t_start + timedelta(minutes=fixed_sla_minutes)
    deadline_iso = deadline_dt.isoformat(timespec="seconds")

    total = expected_rows * rng.uniform(0.96, 1.04)
    checkpoints = []
    loaded = 0.0
    elapsed_min = 0.0
    max_sim_min = 420.0

    # Per-batch baseline rate multiplier (strictly independent of SLA)
    jitter = rng.uniform(0.93, 1.07)

    while loaded < total and elapsed_min < max_sim_min:
        frac = loaded / total
        if archetype == "linear_late":
            eff_rate = 54.0 * jitter * rng.uniform(0.95, 1.05)
        elif archetype == "linear_ontime":
            eff_rate = 115.0 * jitter * rng.uniform(0.95, 1.05)
        elif archetype == "early_completion":
            eff_rate = 138.0 * jitter * rng.uniform(0.95, 1.05)
        elif archetype == "near_deadline":
            eff_rate = 69.5 * jitter * rng.uniform(0.94, 1.06)
        elif archetype == "nonlinear_slow_tail":
            if frac < 0.60:
                eff_rate = 112.0 * jitter * rng.uniform(0.95, 1.05)
            else:
                eff_rate = 25.0 * jitter * rng.uniform(0.94, 1.06)
        elif archetype == "nonlinear_slow_start_recover":
            if frac < 0.35:
                eff_rate = 48.0 * jitter * rng.uniform(0.95, 1.05)
            else:
                eff_rate = 148.0 * jitter * rng.uniform(0.95, 1.05)
        elif archetype == "mid_stall":
            if 60.0 <= elapsed_min < 150.0:
                eff_rate = 2.0 * rng.uniform(0.5, 1.5)  # stalled mid-batch!
            else:
                eff_rate = 105.0 * jitter * rng.uniform(0.95, 1.05)
        else:
            raise ValueError(f"Unknown batch archetype: {archetype}")

        # Calculate exact completion inside this step if batch finishes mid-step
        step_capacity = eff_rate * step_min * 60.0
        if loaded + step_capacity >= total:
            rem_rows = total - loaded
            dt_need_min = (rem_rows / max(eff_rate, 1e-6)) / 60.0
            elapsed_min += dt_need_min
            loaded = total
        else:
            elapsed_min += step_min
            loaded += step_capacity

        ts = (t_start + timedelta(minutes=elapsed_min)).isoformat(timespec="seconds")
        checkpoints.append({
            "observed_for": batch_date,
            "collected_at": ts,
            "elapsed_min": round(elapsed_min, 2),
            "loaded": round(loaded, 2),
            "total": round(total, 2),
            "rate_per_s": round(eff_rate, 3),
            "is_weekend": is_wknd,
        })

    actual_finish_min = checkpoints[-1]["elapsed_min"]
    breached_sla = actual_finish_min > fixed_sla_minutes
    for cp in checkpoints:
        cp["actual_remaining_min"] = round(max(0.0, actual_finish_min - cp["elapsed_min"]), 2)

    return {
        "batch_id": batch_date,
        "archetype": archetype,
        "is_weekend": is_wknd,
        "fixed_sla_minutes": fixed_sla_minutes,
        "deadline_iso": deadline_iso,
        "total_rows": round(total, 2),
        "actual_finish_min": round(actual_finish_min, 2),
        "breached_sla": breached_sla,
        "checkpoints": checkpoints,
    }


def generate_fixed_sla_batch_dataset(
    *,
    seed: int,
    n_batches: int = 34,
    archetype_schedule: list[str] | None = None,
    fixed_sla_minutes: float = 240.0,
    start_date: str = "2026-07-01",
) -> list[dict]:
    """Generate a temporal sequence of batches with pre-declared fixed SLA deadline."""
    dates = make_dates(start_date, n_batches)
    default_mix = [
        "linear_ontime",
        "nonlinear_slow_tail",
        "near_deadline",
        "nonlinear_slow_start_recover",
        "linear_late",
        "mid_stall",
        "early_completion",
    ]
    out = []
    for i, d in enumerate(dates):
        arch = archetype_schedule[i] if archetype_schedule else default_mix[i % len(default_mix)]
        out.append(
            generate_fixed_sla_batch(
                seed=seed * 97 + i * 13 + 7,
                batch_date=d,
                archetype=arch,
                fixed_sla_minutes=fixed_sla_minutes,
            )
        )
    return out
