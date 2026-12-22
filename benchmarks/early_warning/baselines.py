"""Strict walk-forward baseline detectors and forecasters for SP-M01.

All baselines strictly consume historical values strictly prior to time t
(no future leakage) and never train on the evaluation point.
"""
from __future__ import annotations

import math
import statistics as st


class FixedThresholdBaseline:
    """Static [lo, hi] band calibrated solely from the initial warm-up split."""

    name = "fixed_threshold"

    def evaluate_series(
        self,
        values: list[float],
        *,
        warmup: int = 14,
        k: float = 3.5,
        lo_fixed: float | None = None,
        hi_fixed: float | None = None,
    ) -> list[dict]:
        if lo_fixed is None or hi_fixed is None:
            train = values[:warmup]
            mu = st.fmean(train)
            sd = st.pstdev(train) if len(train) > 1 else 0.0
            sd = max(sd, abs(mu) * 0.03, 1e-6)
            lo = mu - k * sd if lo_fixed is None else lo_fixed
            hi = mu + k * sd if hi_fixed is None else hi_fixed
        else:
            lo, hi = lo_fixed, hi_fixed
            mu = 0.5 * (lo + hi)

        out = []
        for idx, v in enumerate(values):
            if idx < warmup:
                out.append({"idx": idx, "status": "SKIP", "pred": mu, "lo": lo, "hi": hi})
            else:
                st_flag = "FAIL" if (v < lo or v > hi) else "PASS"
                out.append({"idx": idx, "status": st_flag, "pred": mu, "lo": lo, "hi": hi})
        return out


class MovingAverageBaseline:
    """Walk-forward rolling mean +/- k * std over the last W past observations."""

    name = "moving_average"

    def evaluate_series(
        self,
        values: list[float],
        *,
        window: int = 14,
        k: float = 3.5,
    ) -> list[dict]:
        out = []
        for idx, v in enumerate(values):
            if idx < window:
                out.append({"idx": idx, "status": "SKIP", "pred": None, "lo": None, "hi": None})
                continue
            hist = values[idx - window : idx]  # strictly < idx
            mu = st.fmean(hist)
            sd = st.pstdev(hist) if len(hist) > 1 else 0.0
            sd = max(sd, abs(mu) * 0.03, 1e-6)
            lo, hi = mu - k * sd, mu + k * sd
            status = "FAIL" if (v < lo or v > hi) else "PASS"
            out.append({"idx": idx, "status": status, "pred": mu, "lo": lo, "hi": hi})
        return out


class SeasonalNaiveBaseline:
    """Walk-forward seasonal naive forecaster y_hat(t) = y(t - m) with residual band."""

    name = "seasonal_naive"

    def evaluate_series(
        self,
        values: list[float],
        *,
        season_len: int = 7,
        k: float = 3.5,
        min_residuals: int = 7,
    ) -> list[dict]:
        out = []
        residuals: list[float] = []
        for idx, v in enumerate(values):
            if idx < season_len:
                out.append({"idx": idx, "status": "SKIP", "pred": None, "lo": None, "hi": None})
                continue
            pred = values[idx - season_len]  # strictly past
            if len(residuals) < min_residuals:
                status = "SKIP"
                lo, hi = None, None
            else:
                win = residuals[-28:]
                sd = st.pstdev(win) if len(win) > 1 else 0.0
                sd = max(sd, abs(pred) * 0.03, 1e-6)
                lo, hi = pred - k * sd, pred + k * sd
                status = "FAIL" if (v < lo or v > hi) else "PASS"
            out.append({"idx": idx, "status": status, "pred": pred, "lo": lo, "hi": hi})
            residuals.append(v - pred)
        return out


def forecast_errors(actuals: list[float], preds: list[float]) -> dict:
    """Compute MAE and RMSE strictly over paired out-of-sample forecasts."""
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
