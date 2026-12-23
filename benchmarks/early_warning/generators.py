"""Independent synthetic data generators for SP-M01 benchmarking.

Intentionally independent from dq_ew/simulate.py so the benchmark does not
inherit assumptions tuned to the existing engine. Uses deterministic PRNG seeds
so every experiment is reproducible across runs and platforms.
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone

TZ_VN = timezone(timedelta(hours=7))

DOW_FACTOR_DEFAULT = {
    0: 1.12,  # Mon
    1: 1.05,  # Tue
    2: 1.02,  # Wed
    3: 1.00,  # Thu
    4: 1.08,  # Fri
    5: 0.78,  # Sat
    6: 0.70,  # Sun
}


def make_dates(start_date: str, n_days: int) -> list[str]:
    base = datetime.fromisoformat(start_date)
    return [(base + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n_days)]


def iso_at(day: str, hhmm: str = "04:00:00") -> str:
    return f"{day}T{hhmm}+07:00"


def generate_ar1_seasonal_series(
    *,
    seed: int,
    n_days: int = 75,
    base_level: float = 12000.0,
    daily_trend: float = 0.0,
    ar_phi: float = 0.35,
    noise_rel: float = 0.035,
    dow_factors: dict[int, float] | None = None,
    start_date: str = "2026-07-01",
    floor: float = 0.0,
) -> list[dict]:
    """Generate AR(1) + weekly seasonality + linear trend time series."""
    rng = random.Random(seed)
    factors = dow_factors or DOW_FACTOR_DEFAULT
    dates = make_dates(start_date, n_days)
    out = []
    eps_prev = 0.0
    for i, d in enumerate(dates):
        dow = datetime.fromisoformat(d).weekday()
        level = base_level + daily_trend * i
        expected = max(floor, level * factors[dow])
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
    start_date: str = "2026-07-01",
) -> list[dict]:
    """Generate daily quality rate series (null_rate, orphan_rate, rule_fail_rate)."""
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
    start_date: str = "2026-08-01",
) -> list[dict]:
    """Generate daily categorical counts with mild multinomial-like variation."""
    rng = random.Random(seed)
    probs = base_probs or {"A": 0.42, "B": 0.31, "C": 0.17, "D": 0.10}
    dates = make_dates(start_date, n_days)
    out = []
    for i, d in enumerate(dates):
        noisy = {}
        for k, p in probs.items():
            noisy[k] = max(0.001, p + rng.gauss(0.0, 0.006))
        s = sum(noisy.values())
        counts = {k: max(1, int(round((v / s) * total_rows))) for k, v in noisy.items()}
        out.append({"idx": i, "day": d, "counts": counts})
    return out


def generate_batch_progress_history(
    *,
    seed: int,
    n_batches: int = 26,
    expected_rows: float = 1_000_000.0,
    nonlinear_tail: bool = False,
    start_date: str = "2026-08-01",
) -> list[dict]:
    """Generate historical ETL batch progress checkpoints (01:00..completion).

    When nonlinear_tail=True, batches run fast in the first 70% (ingest) then
    slow down 3.2x in the final 30% (index rebuild / merge shuffle), exposing
    the linear constant-rate assumption of ETA.
    """
    rng = random.Random(seed)
    dates = make_dates(start_date, n_batches)
    batches = []
    for i, d in enumerate(dates):
        dow = datetime.fromisoformat(d).weekday()
        is_wknd = dow >= 5
        base_rate = 115.0 if not is_wknd else 130.0
        base_rate *= rng.uniform(0.92, 1.08)
        total = expected_rows * (0.85 if is_wknd else 1.0) * rng.uniform(0.95, 1.05)

        t_start = datetime.fromisoformat(f"{d}T01:00:00+07:00")
        checkpoints = []
        loaded = 0.0
        elapsed_min = 0.0
        step_min = 30.0
        while loaded < total and elapsed_min < 360.0:
            frac = loaded / total
            if nonlinear_tail and frac >= 0.65:
                eff_rate = base_rate / 3.2
            else:
                eff_rate = base_rate * rng.uniform(0.95, 1.05)
            elapsed_min += step_min
            loaded = min(total, loaded + eff_rate * step_min * 60.0)
            ts = (t_start + timedelta(minutes=elapsed_min)).isoformat(timespec="seconds")
            checkpoints.append({
                "observed_for": d,
                "collected_at": ts,
                "elapsed_min": elapsed_min,
                "loaded": round(loaded, 2),
                "total": round(total, 2),
                "rate_per_s": round(eff_rate, 3),
                "is_weekend": is_wknd,
            })
        t_end_min = checkpoints[-1]["elapsed_min"]
        for cp in checkpoints:
            cp["actual_remaining_min"] = max(0.0, t_end_min - cp["elapsed_min"])
        batches.append({
            "batch_id": d,
            "is_weekend": is_wknd,
            "total_rows": round(total, 2),
            "finish_min": t_end_min,
            "checkpoints": checkpoints,
        })
    return batches


def generate_storage_series(
    *,
    seed: int,
    n_days: int = 45,
    start_bytes: float = 1.15e12,
    mode: str = "linear",
    daily_growth: float = 1.6e10,
    exp_rate: float = 0.022,
    start_date: str = "2026-08-01",
) -> list[dict]:
    """Generate storage capacity series (linear or exponential growth)."""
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
    start_date: str = "2026-08-01",
) -> list[dict]:
    """Generate correlated z-score vectors across 4 Tier-1 monitors.

    m_rows and m_sum move strongly together (corr ~ +0.85) under normal ops;
    a subtle divergence (+1.9 vs -1.9) stays below individual |z| > 3.5 but
    triggers MultivariateDetector Mahalanobis D^2.
    """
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
