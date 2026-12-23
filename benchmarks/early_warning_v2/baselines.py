"""Unified walk-forward baselines emitting RawMeasurementEvent streams (Agent 2).

Every baseline strictly uses past observations < t (zero future leakage),
returns continuous |z| scores for valid PR-AUC computation, and NEVER hardcodes
lead_time=0 or delay=0 (timing is evaluated identically by evaluators.py).
"""
from __future__ import annotations

import math
import statistics as st

from benchmarks.early_warning_v2.event_schema import RawMeasurementEvent


def _make_event(
    *,
    model: str,
    scenario_id: str,
    template_id: str,
    seed: int,
    group: str,
    asset_id: str,
    monitor_id: str,
    occurrence_id: str,
    anomaly_type: str,
    observed_for: str,
    timestamp: str,
    value: float,
    score: float | None,
    status: str,
    gt_state: str,
) -> RawMeasurementEvent:
    return RawMeasurementEvent(
        event_id=f"{model}:{scenario_id}:s{seed}:{observed_for}:{monitor_id}",
        model=model,
        scenario_id=scenario_id,
        template_id=template_id,
        seed=seed,
        group=group,
        asset_id=asset_id,
        monitor_id=monitor_id,
        occurrence_id=occurrence_id,
        anomaly_type=anomaly_type,
        observed_for=observed_for,
        timestamp=timestamp,
        value=round(float(value), 6),
        score=None if (score is None or math.isnan(score) or math.isinf(score)) else round(float(score), 4),
        status=status,
        ground_truth_state=gt_state,
    )


class FixedThresholdBaseline:
    name = "fixed_threshold"

    def evaluate_events(
        self,
        records: list[dict],
        *,
        eval_start_idx: int,
        scenario_id: str,
        template_id: str,
        seed: int,
        group: str,
        asset_id: str,
        monitor_id: str,
        occurrence_id: str,
        anomaly_type: str,
        gt_states: list[str],
        k: float = 3.5,
        lo_fixed: float | None = None,
        hi_fixed: float | None = None,
    ) -> list[RawMeasurementEvent]:
        values = [float(r["value"]) for r in records]
        warmup = max(2, min(14, eval_start_idx))
        if lo_fixed is None or hi_fixed is None:
            train = values[:warmup]
            mu = st.fmean(train)
            sd = st.pstdev(train) if len(train) > 1 else 0.0
            sd = max(sd, abs(mu) * 0.03, 1e-6)
            lo = mu - k * sd if lo_fixed is None else lo_fixed
            hi = mu + k * sd if hi_fixed is None else hi_fixed
            scale = sd
        else:
            lo, hi = lo_fixed, hi_fixed
            mu = 0.5 * (lo + hi)
            scale = max(0.5 * (hi - lo) / k, abs(hi) * 0.1, 1e-6)

        events = []
        for idx in range(eval_start_idx, len(records)):
            v = values[idx]
            if v < lo:
                z = (lo - v) / scale + k
                status = "FAIL"
            elif v > hi:
                z = (v - hi) / scale + k
                status = "FAIL"
            else:
                z = abs(v - mu) / scale
                status = "PASS"
            events.append(
                _make_event(
                    model=self.name,
                    scenario_id=scenario_id,
                    template_id=template_id,
                    seed=seed,
                    group=group,
                    asset_id=asset_id,
                    monitor_id=monitor_id,
                    occurrence_id=occurrence_id,
                    anomaly_type=anomaly_type,
                    observed_for=records[idx]["day"],
                    timestamp=records[idx]["timestamp"],
                    value=v,
                    score=z,
                    status=status,
                    gt_state=gt_states[idx],
                )
            )
        return events


class MovingAverageBaseline:
    name = "moving_average"

    def evaluate_events(
        self,
        records: list[dict],
        *,
        eval_start_idx: int,
        scenario_id: str,
        template_id: str,
        seed: int,
        group: str,
        asset_id: str,
        monitor_id: str,
        occurrence_id: str,
        anomaly_type: str,
        gt_states: list[str],
        window: int = 14,
        k: float = 3.5,
    ) -> list[RawMeasurementEvent]:
        values = [float(r["value"]) for r in records]
        w = max(3, min(window, eval_start_idx))
        events = []
        for idx in range(eval_start_idx, len(records)):
            v = values[idx]
            if idx < w:
                events.append(
                    _make_event(
                        model=self.name, scenario_id=scenario_id, template_id=template_id,
                        seed=seed, group=group, asset_id=asset_id, monitor_id=monitor_id,
                        occurrence_id=occurrence_id, anomaly_type=anomaly_type,
                        observed_for=records[idx]["day"], timestamp=records[idx]["timestamp"],
                        value=v, score=None, status="SKIP", gt_state=gt_states[idx],
                    )
                )
                continue
            hist = values[idx - w : idx]  # strictly past < idx
            mu = st.fmean(hist)
            sd = st.pstdev(hist) if len(hist) > 1 else 0.0
            sd = max(sd, abs(mu) * 0.03, 1e-6)
            z = abs(v - mu) / sd
            status = "FAIL" if z > k else "PASS"
            events.append(
                _make_event(
                    model=self.name, scenario_id=scenario_id, template_id=template_id,
                    seed=seed, group=group, asset_id=asset_id, monitor_id=monitor_id,
                    occurrence_id=occurrence_id, anomaly_type=anomaly_type,
                    observed_for=records[idx]["day"], timestamp=records[idx]["timestamp"],
                    value=v, score=z, status=status, gt_state=gt_states[idx],
                )
            )
        return events


class SeasonalNaiveBaseline:
    name = "seasonal_naive"

    def evaluate_events(
        self,
        records: list[dict],
        *,
        eval_start_idx: int,
        scenario_id: str,
        template_id: str,
        seed: int,
        group: str,
        asset_id: str,
        monitor_id: str,
        occurrence_id: str,
        anomaly_type: str,
        gt_states: list[str],
        season_len: int = 7,
        k: float = 3.5,
        min_residuals: int = 7,
    ) -> list[RawMeasurementEvent]:
        values = [float(r["value"]) for r in records]
        residuals: list[float] = []
        events = []
        for idx, v in enumerate(values):
            if idx < season_len:
                if idx >= eval_start_idx:
                    events.append(
                        _make_event(
                            model=self.name, scenario_id=scenario_id, template_id=template_id,
                            seed=seed, group=group, asset_id=asset_id, monitor_id=monitor_id,
                            occurrence_id=occurrence_id, anomaly_type=anomaly_type,
                            observed_for=records[idx]["day"], timestamp=records[idx]["timestamp"],
                            value=v, score=None, status="SKIP", gt_state=gt_states[idx],
                        )
                    )
                continue
            pred = values[idx - season_len]  # strictly past
            if len(residuals) < min_residuals:
                status = "SKIP"
                z = None
            else:
                win = residuals[-28:]
                sd = st.pstdev(win) if len(win) > 1 else 0.0
                sd = max(sd, abs(pred) * 0.03, 1e-6)
                z = abs(v - pred) / sd
                status = "FAIL" if z > k else "PASS"
            if idx >= eval_start_idx:
                events.append(
                    _make_event(
                        model=self.name, scenario_id=scenario_id, template_id=template_id,
                        seed=seed, group=group, asset_id=asset_id, monitor_id=monitor_id,
                        occurrence_id=occurrence_id, anomaly_type=anomaly_type,
                        observed_for=records[idx]["day"], timestamp=records[idx]["timestamp"],
                        value=v, score=z, status=status, gt_state=gt_states[idx],
                    )
                )
            residuals.append(v - pred)
        return events


def forecast_errors(actuals: list[float], preds: list[float]) -> dict:
    pairs = [(a, p) for a, p in zip(actuals, preds) if a is not None and p is not None]
    if not pairs:
        return {"n": 0, "mae": None, "rmse": None}
    abs_err = [abs(a - p) for a, p in pairs]
    sq_err = [(a - p) ** 2 for a, p in pairs]
    return {
        "n": len(pairs),
        "mae": round(st.fmean(abs_err), 4),
        "rmse": round(math.sqrt(st.fmean(sq_err)), 4),
    }
