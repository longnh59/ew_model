"""SP-M03 Agent 5 & Agent 7 — New Sealed Holdout Generator & Per-Component SHA-256 Manifest.

Freezes ALL 93 previously observed seeds (7, 19, 42, 101..130, 201..230, 501..530).
Creates brand-new Sealed Holdout seeds 701..730 (30 seeds x 12 regimes = 360 unseen batches).
"""
from __future__ import annotations

import hashlib
import inspect
import json
import random
from datetime import datetime, timedelta
from typing import Any

# ALL previously evaluated seeds frozen forever (v1, v2, v2.1, v2.2)
ALL_PRIOR_SEEDS: tuple[int, ...] = (
    (7, 19, 42)
    + tuple(range(101, 131))
    + tuple(range(201, 231))
    + tuple(range(501, 531))
)

# Brand-new SP-M03 Sealed Holdout seeds (strictly disjoint!)
NEW_SEALED_HOLDOUT_SEEDS: tuple[int, ...] = tuple(range(701, 731))

NEW_SEALED_REGIMES: tuple[str, ...] = (
    "steady_ontime_unseen",
    "steady_late_unseen",
    "underestimate_15pct_late",
    "overestimate_15pct_ontime",
    "stale_metadata_late",
    "dynamic_total_revised_up_late",
    "missing_expected_total_late",
    "two_source_conflict_ontime",
    "slow_start_recover_unseen_v3",
    "abrupt_late_degradation_unseen_v3",
    "mid_stall_unseen_v3",
    "upstream_delay_missing_cp_late",
)


def generate_new_sealed_batch(
    *,
    seed: int,
    regime: str,
    batch_date: str = "2026-10-12",
    fixed_sla_minutes: float = 240.0,
    step_min: float = 30.0,
) -> dict[str, Any]:
    """Independent 12-regime generator for SP-M03 Sealed Holdout (pre-declared 240m SLA)."""
    rng = random.Random(seed)
    base_start = datetime.fromisoformat(f"{batch_date}T01:00:00+07:00")
    deadline_dt = base_start + timedelta(minutes=fixed_sla_minutes)
    is_weekend = base_start.weekday() >= 5

    true_total = 1_000_000.0 * rng.uniform(0.95, 1.05)
    reported_total: float | None = true_total
    secondary_total: float | None = None
    metadata_observed_at: str | None = base_start.isoformat()
    startup_delay_min = 0.0
    drop_cp_idx: int | None = None

    if regime == "underestimate_15pct_late":
        reported_total = true_total * 0.85
    elif regime == "overestimate_15pct_ontime":
        reported_total = true_total * 1.15
    elif regime == "stale_metadata_late":
        reported_total = true_total * 0.80
        metadata_observed_at = (base_start - timedelta(hours=6)).isoformat()
    elif regime == "missing_expected_total_late":
        reported_total = None
    elif regime == "two_source_conflict_ontime":
        reported_total = true_total * 1.20
        secondary_total = true_total * 1.00
    elif regime == "upstream_delay_missing_cp_late":
        startup_delay_min = rng.uniform(55.0, 75.0)
        drop_cp_idx = 1

    def _rate_at(el: float, pct: float) -> float:
        noise = rng.uniform(0.96, 1.04)
        if regime in ("steady_ontime_unseen", "overestimate_15pct_ontime", "two_source_conflict_ontime"):
            return 84.0 * noise
        if regime in ("steady_late_unseen", "underestimate_15pct_late", "stale_metadata_late", "missing_expected_total_late"):
            return 58.0 * noise
        if regime == "dynamic_total_revised_up_late":
            return 60.0 * noise
        if regime == "slow_start_recover_unseen_v3":
            return (49.0 if el < 118.0 else 172.0) * noise
        if regime == "abrupt_late_degradation_unseen_v3":
            return (118.0 if pct < 0.62 else 22.0) * noise
        if regime == "mid_stall_unseen_v3":
            return (102.0 if el < 80.0 else (1.8 if el < 155.0 else 102.0)) * noise
        if regime == "upstream_delay_missing_cp_late":
            return 82.0 * noise
        raise ValueError(f"Unknown SP-M03 holdout regime: {regime}")

    dt_sub = 5.0
    t_cur = startup_delay_min
    loaded = 0.0
    trace: list[tuple[float, float, float]] = []
    while loaded < true_total and t_cur < 600.0:
        pct = loaded / max(true_total, 1.0)
        r_s = max(0.5, _rate_at(t_cur, pct))
        step_rows = r_s * dt_sub * 60.0
        if loaded + step_rows >= true_total:
            frac = (true_total - loaded) / max(step_rows, 1e-9)
            t_cur += dt_sub * frac
            loaded = true_total
            trace.append((t_cur, loaded, r_s))
            break
        loaded += step_rows
        t_cur += dt_sub
        trace.append((t_cur, loaded, r_s))

    actual_finish_min = round(t_cur, 2)
    breached_sla = actual_finish_min > fixed_sla_minutes

    if startup_delay_min > 0:
        first_m = round(startup_delay_min + 15.0, 2)
        marks = [first_m + k * step_min for k in range(20) if first_m + k * step_min < actual_finish_min]
    else:
        marks = [step_min * k for k in range(1, 20) if step_min * k < actual_finish_min]

    cps = []
    for idx_m, m_t in enumerate(marks):
        if drop_cp_idx is not None and idx_m == drop_cp_idx:
            continue
        pt = next((x for x in reversed(trace) if x[0] <= m_t + 1e-6), trace[0])
        cp_dt = base_start + timedelta(minutes=m_t)
        cp_rep = reported_total
        if regime == "dynamic_total_revised_up_late":
            # Early total underestimated by 15%, dynamically revised to true_total at t>=120m
            cp_rep = true_total * (0.85 if m_t < 120.0 else 1.02)
        cps.append({
            "collected_at": cp_dt.isoformat(),
            "elapsed_min": round(m_t, 2),
            "loaded": round(pt[1], 2),
            "total": round(cp_rep, 2) if cp_rep is not None else None,
            "true_total": round(true_total, 2),
            "secondary_total": round(secondary_total, 2) if secondary_total is not None else None,
            "expected_total_observed_at": metadata_observed_at,
            "rate_per_s": round(pt[2], 3),
            "is_weekend": is_weekend,
            "actual_remaining_min": round(max(0.0, actual_finish_min - m_t), 2),
            "completed": False,
        })

    fin_dt = base_start + timedelta(minutes=actual_finish_min)
    cps.append({
        "collected_at": fin_dt.isoformat(),
        "elapsed_min": actual_finish_min,
        "loaded": round(true_total, 2),
        "total": round(reported_total, 2) if reported_total is not None else None,
        "true_total": round(true_total, 2),
        "secondary_total": round(secondary_total, 2) if secondary_total is not None else None,
        "expected_total_observed_at": metadata_observed_at,
        "rate_per_s": round(trace[-1][2], 3),
        "is_weekend": is_weekend,
        "actual_remaining_min": 0.0,
        "completed": True,
    })

    return {
        "batch_id": f"spm03_holdout:{regime}:s{seed}",
        "regime": regime,
        "seed": seed,
        "batch_date": batch_date,
        "batch_started_at": base_start.isoformat(),
        "deadline_iso": deadline_dt.isoformat(),
        "fixed_sla_minutes": fixed_sla_minutes,
        "true_total": round(true_total, 2),
        "reported_total": round(reported_total, 2) if reported_total is not None else None,
        "actual_finish_min": actual_finish_min,
        "breached_sla": breached_sla,
        "checkpoints": cps,
    }


def _sha256_obj(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def build_new_sealed_holdout_manifest(
    candidate_config: dict[str, Any],
    scoring_methodology: dict[str, Any],
    *,
    seeds: tuple[int, ...] = NEW_SEALED_HOLDOUT_SEEDS,
) -> tuple[dict[str, Any], list[tuple[str, int, dict[str, Any]]]]:
    """Generate the 360-batch sealed holdout and lock all 7 components with individual SHA-256 digests."""
    assert set(ALL_PRIOR_SEEDS).isdisjoint(set(seeds)), "SP-M03 Sealed Holdout seeds MUST be disjoint from ALL prior seeds!"
    import zlib
    batches: list[tuple[str, int, dict[str, Any]]] = []
    gt_list = []
    for reg in NEW_SEALED_REGIMES:
        off = zlib.crc32(reg.encode("utf-8")) % 997
        for s in seeds:
            b = generate_new_sealed_batch(seed=s * 41 + off, regime=reg)
            batches.append((reg, s, b))
            gt_list.append({"batch_id": b["batch_id"], "actual_finish_min": b["actual_finish_min"], "breached_sla": b["breached_sla"], "true_total": b["true_total"]})

    gen_src = inspect.getsource(generate_new_sealed_batch)
    spec_obj = {
        "manifest_version": "SP-M03-sealed-holdout-v2.3",
        "prior_frozen_seeds_count": len(ALL_PRIOR_SEEDS),
        "prior_frozen_ranges": ["7", "19", "42", "101..130", "201..230", "501..530"],
        "new_sealed_seeds": list(seeds),
        "regimes": list(NEW_SEALED_REGIMES),
        "total_batches": len(batches),
    }
    hashes = {
        "generator_source_sha256": hashlib.sha256(gen_src.encode("utf-8")).hexdigest(),
        "dataset_spec_sha256": _sha256_obj(spec_obj),
        "seed_list_sha256": _sha256_obj(list(seeds)),
        "generated_batches_sha256": _sha256_obj([b for _, _, b in batches]),
        "ground_truth_sha256": _sha256_obj(gt_list),
        "candidate_config_sha256": _sha256_obj(candidate_config),
        "scoring_methodology_sha256": _sha256_obj(scoring_methodology),
    }
    manifest = {
        **spec_obj,
        "component_hashes": hashes,
        "overall_manifest_sha256": _sha256_obj(hashes),
    }
    return manifest, batches
