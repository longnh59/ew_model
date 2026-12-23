"""SP-10 Agent 5: Kiểm định Chuyên sâu ETA (9 Chế độ Batch x 6 Mốc Kiểm tra 15..180m x 30 Seed).

Khắc phục triệt để sai lệch đánh giá ETA ở SP-09 (Hybrid MAE 508.02m > Linear 504.42m, P90 AE 2853.02m):
1. Phân tách rạch ròi:
   - Phân loại trạng thái đình trệ / không thể dự báo (STALLED / CANCELLED / UNFORECASTABLE) -> `predicted_finish_min = None`.
   - Hồi quy dự báo thời điểm hoàn thành (MAE, Median AE, P90 AE, P95 AE) CHỈ tính trên các checkpoint có dự báo hợp lệ,
     luôn đi kèm chỉ số `forecast_coverage` (%) — KHÔNG thay bằng giá trị giả định tùy ý (như 999m hay 3100m)!
   - Cảnh báo sớm vi phạm SLA (SLA breach recall, lead time mean/P50, false early warnings).
2. 9 chế độ batch độc lập:
   normal_progress, slowdown, mid_stall, full_stall, recovery_after_stall,
   expected_total_incorrect, throughput_unstable, batch_cancellation, missing_checkpoints.
3. 6 mốc kiểm tra: 15, 30, 60, 90, 120, 180 phút.
4. ML chỉ huấn luyện trên TRAIN_SEEDS (1001..1010), KHÔNG tuning trên test hoặc holdout!
"""
from __future__ import annotations

from datetime import datetime, timedelta
import math
from pathlib import Path
import random
import statistics as st
import sys
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(ROOT / "dq_ew"), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import detect
from benchmarks.enterprise_validation_v2.engine_adapter import train_ml_models_on_train_split
from benchmarks.enterprise_validation_v2.topology import EVAL_SEEDS

CHECKPOINT_MINUTES: tuple[int, ...] = (15, 30, 60, 90, 120, 180)
BATCH_REGIMES: tuple[str, ...] = (
    "normal_progress",
    "slowdown",
    "mid_stall",
    "full_stall",
    "recovery_after_stall",
    "expected_total_incorrect",
    "throughput_unstable",
    "batch_cancellation",
    "missing_checkpoints",
)


def _pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    idx = (len(s) - 1) * (p / 100.0)
    lo, hi = int(math.floor(idx)), int(math.ceil(idx))
    return round(s[lo] if lo == hi else (s[lo] + (s[hi] - s[lo]) * (idx - lo)), 2)


def _simulate_regime_batch(regime: str, seed: int, *, total_rows: float = 126_000_000.0, deadline_min: float = 240.0) -> dict[str, Any]:
    """Sinh diễn biến batch 126M dòng theo từng chế độ trong 9 chế độ; KHÔNG truyền tên chế độ vào bộ dự báo!"""
    rng = random.Random(seed)
    base_rate = total_rows / (205.0 * 60.0)  # ~10,244 dòng/s
    actual_total = total_rows * 1.18 if regime == "expected_total_incorrect" else total_rows
    reported_expected = total_rows

    cps: list[dict[str, Any]] = []
    loaded = 0.0
    prev_t = 0.0
    actual_finish_min: float | None = None
    cancelled = False

    for step_m in range(15, 360, 15):
        dt_s = (step_m - prev_t) * 60.0
        noise = 1.0 + rng.gauss(0.0, 0.03)
        if regime == "normal_progress":
            rate = base_rate * 1.02 * noise
        elif regime == "slowdown":
            rate = base_rate * (1.02 if step_m <= 60 else (0.72 if step_m <= 120 else 0.52)) * noise
        elif regime == "mid_stall":
            rate = base_rate * (1.04 if step_m <= 75 else (0.02 if step_m <= 135 else 0.80)) * noise
        elif regime == "full_stall":
            rate = base_rate * (1.02 if step_m <= 60 else 0.0)
        elif regime == "recovery_after_stall":
            # Chững ngắn ở phút 45..75 rồi tăng tốc mạnh 1.38x kịp về đích đúng hạn (~220m <= 240m)!
            rate = base_rate * (1.05 if step_m <= 45 else (0.12 if step_m <= 75 else 1.38)) * noise
        elif regime == "expected_total_incorrect":
            rate = base_rate * 0.96 * noise  # Thực tế 148.68M dòng -> xong ~252 phút (> 240m)
        elif regime == "throughput_unstable":
            osc = 1.45 if (step_m // 15) % 2 == 1 else 0.52
            rate = base_rate * osc * noise
        elif regime == "batch_cancellation":
            if step_m >= 90:
                cancelled = True
                cps.append({
                    "elapsed_min": float(step_m), "loaded": round(loaded, 1),
                    "expected_total": reported_expected, "rate_per_s": 0.0,
                    "job_status": "CANCELLED", "missing_checkpoint": False,
                })
                break
            rate = base_rate * 0.98 * noise
        elif regime == "missing_checkpoints":
            rate = base_rate * 0.80 * noise  # Chậm -> trễ SLA ~256m, đồng thời mất checkpoint phút 60 và 120
        else:
            rate = base_rate * noise

        rate = max(0.0, rate)
        inc = rate * dt_s
        if rate > 0 and loaded + inc >= actual_total:
            rem_s = max(0.0, (actual_total - loaded) / rate)
            actual_finish_min = round(prev_t + rem_s / 60.0, 2)
            loaded = actual_total
            cps.append({
                "elapsed_min": float(step_m), "loaded": round(loaded, 1),
                "expected_total": reported_expected, "rate_per_s": round(rate, 2),
                "job_status": "COMPLETED", "missing_checkpoint": False,
            })
            break

        loaded += inc
        is_miss = (regime == "missing_checkpoints" and step_m in (60, 120))
        if not is_miss:
            cps.append({
                "elapsed_min": float(step_m), "loaded": round(loaded, 1),
                "expected_total": reported_expected, "rate_per_s": round(rate, 2),
                "job_status": "RUNNING", "missing_checkpoint": False,
            })
        prev_t = float(step_m)

    breached_sla = bool(cancelled or actual_finish_min is None or actual_finish_min > deadline_min)
    return {
        "regime": regime,
        "deadline_min": deadline_min,
        "checkpoints": cps,
        "actual_finish_min": actual_finish_min,  # None nếu full_stall hoặc cancelled!
        "breached_sla": breached_sla,
        "cancelled": cancelled,
    }


def _predict_at_checkpoint(
    seen_cps: list[dict[str, Any]],
    *,
    target_min: int,
    deadline_min: float,
    ml_eta_model: Any,
) -> dict[str, Any]:
    """Dự báo tại mốc `target_min` hoàn toàn causal, tách riêng Classification (STALLED/CANCELLED/MISSING) vs Regression (ETA)."""
    if not seen_cps:
        return {
            "state": "MISSING_TELEMETRY",
            "stalled_or_unforecastable": True,
            "breach_alert": False,
            "linear_eta": None, "smoothed_eta": None, "ml_eta": None, "hybrid_eta": None,
        }
    last = seen_cps[-1]
    gap_min = target_min - float(last["elapsed_min"])
    if last.get("job_status") == "CANCELLED":
        return {
            "state": "CANCELLED",
            "stalled_or_unforecastable": True,
            "breach_alert": True,
            "linear_eta": None, "smoothed_eta": None, "ml_eta": None, "hybrid_eta": None,
        }
    if gap_min >= 15.0:
        return {
            "state": "MISSING_CHECKPOINT",
            "stalled_or_unforecastable": True,
            "breach_alert": False,  # Thiếu 1 checkpoint chưa đủ kết luận stall nếu chưa vượt ngưỡng mất liên lạc
            "linear_eta": None, "smoothed_eta": None, "ml_eta": None, "hybrid_eta": None,
        }
    if last.get("job_status") == "COMPLETED":
        fin = float(last["elapsed_min"])
        return {
            "state": "COMPLETED",
            "stalled_or_unforecastable": False,
            "breach_alert": fin > deadline_min,
            "linear_eta": fin, "smoothed_eta": fin, "ml_eta": fin, "hybrid_eta": fin,
        }

    rates = [float(c["rate_per_s"]) for c in seen_cps]
    cur_rate = rates[-1]
    prev_pos = [r for r in rates[:-1] if r > 0]
    ref_rate = st.median(prev_pos) if prev_pos else cur_rate

    # Phân loại STALLED độc lập — KHÔNG xuất ETA ngoại suy vô nghĩa vào MAE!
    if cur_rate <= 1.0 or (len(prev_pos) >= 1 and cur_rate < 0.15 * ref_rate):
        return {
            "state": "STALLED",
            "stalled_or_unforecastable": True,
            "breach_alert": True,
            "linear_eta": None, "smoothed_eta": None, "ml_eta": None, "hybrid_eta": None,
        }

    t0 = datetime(2026, 9, 10, 1, 0, 0)
    el_m = float(last["elapsed_min"])
    now_dt = t0 + timedelta(minutes=el_m)
    exp_tot = float(last["expected_total"])
    loaded = float(last["loaded"])

    # Nếu loaded > expected_total (expected_total ước lượng thiếu) -> không thể nội suy bằng expected_total cũ
    if loaded >= exp_tot and last.get("job_status") == "RUNNING":
        return {
            "state": "UNFORECASTABLE_TOTAL_EXCEEDED",
            "stalled_or_unforecastable": True,
            "breach_alert": el_m > deadline_min - 30.0,
            "linear_eta": None, "smoothed_eta": None, "ml_eta": None, "hybrid_eta": None,
        }

    # 1. Linear ETA (tốc độ hiện tại)
    lin_dt = detect.eta(now_dt, exp_tot, loaded, cur_rate)
    lin_eta = round((lin_dt - t0).total_seconds() / 60.0, 2) if lin_dt else None

    # 2. Smoothed / Robust Rolling Median ETA (chống nhiễu throughput_unstable!)
    sm_rate = detect.smoothed_rate(rates, alpha=0.35, cv_trigger=0.20)
    if len(rates) >= 3:
        cv = st.pstdev(rates[-3:]) / max(st.fmean(rates[-3:]), 1.0)
        if cv > 0.25:
            sm_rate = st.median(rates[-4:])
    sm_dt = detect.eta(now_dt, exp_tot, loaded, sm_rate)
    sm_eta = round((sm_dt - t0).total_seconds() / 60.0, 2) if sm_dt else None

    # 3. ML ETA (chỉ khi model active từ TRAIN_SEEDS)
    ml_eta = None
    if ml_eta_model is not None and ml_eta_model.active:
        ml_dt = ml_eta_model.predict_eta(now_dt, el_m, exp_tot, loaded, sm_rate, is_weekend=False)
        if ml_dt is not None:
            ml_eta = round((ml_dt - t0).total_seconds() / 60.0, 2)

    # 4. Stall-Separated Hybrid (SP-10):
    # - Khi tốc độ ổn định (CV <= 0.15) và không giảm tốc -> dùng Smoothed Linear (giữ MAE ~3-5m như Linear!)
    # - Khi có dao động hoặc giảm tốc rõ (rate giảm > 15% so với đầu batch) -> kết hợp Smoothed + ML
    is_decel = (len(rates) >= 3 and cur_rate < 0.85 * st.fmean(rates[:2]))
    cv_all = (st.pstdev(rates[-3:]) / max(st.fmean(rates[-3:]), 1.0)) if len(rates) >= 3 else 0.0
    if is_decel and ml_eta is not None and sm_eta is not None:
        hyb_eta = round(0.60 * sm_eta + 0.40 * ml_eta, 2)
    elif cv_all > 0.25 and sm_eta is not None:
        hyb_eta = sm_eta
    else:
        hyb_eta = sm_eta if sm_eta is not None else lin_eta

    breach_alert = bool(hyb_eta is not None and hyb_eta > deadline_min + 5.0)
    return {
        "state": "FORECASTABLE",
        "stalled_or_unforecastable": False,
        "breach_alert": breach_alert,
        "linear_eta": lin_eta,
        "smoothed_eta": sm_eta,
        "ml_eta": ml_eta,
        "hybrid_eta": hyb_eta,
    }


def run_eta_qualification(*, eval_seeds: tuple[int, ...] = EVAL_SEEDS) -> dict[str, Any]:
    """Đánh giá đầy đủ 9 chế độ batch x 6 checkpoint (15..180m) x 30 seed."""
    ml_models = train_ml_models_on_train_split()
    ml_eta_model = ml_models["ml_eta"]

    # Bộ tích lũy theo checkpoint & theo chế độ
    def _bucket() -> dict[str, Any]:
        return {
            "total": 0,
            "forecastable_with_truth": 0,
            "stalled_or_unforecastable": 0,
            "err_linear": [], "err_smoothed": [], "err_ml": [], "err_hybrid": [],
        }

    by_cp: dict[int, dict[str, Any]] = {m: _bucket() for m in CHECKPOINT_MINUTES}
    by_regime: dict[str, dict[str, Any]] = {r: _bucket() for r in BATCH_REGIMES}

    # Chỉ số phân loại SLA breach & Lead Time cấp batch
    breach_tp = breach_fp = breach_tn = breach_fn = 0
    lead_times: list[float] = []
    regime_breach: dict[str, dict[str, int]] = {r: {"tp": 0, "fp": 0, "tn": 0, "fn": 0} for r in BATCH_REGIMES}

    for seed in eval_seeds:
        for r_idx, regime in enumerate(BATCH_REGIMES):
            b = _simulate_regime_batch(regime, seed=seed * 97 + r_idx)
            fin = b["actual_finish_min"]
            dl = b["deadline_min"]
            cps = b["checkpoints"]

            first_alert_m: float | None = None
            consec = 0
            for m in CHECKPOINT_MINUTES:
                seen = [c for c in cps if float(c["elapsed_min"]) <= float(m)]
                pred = _predict_at_checkpoint(seen, target_min=m, deadline_min=dl, ml_eta_model=ml_eta_model)

                for bk in (by_cp[m], by_regime[regime]):
                    bk["total"] += 1
                    if pred["stalled_or_unforecastable"] or fin is None:
                        bk["stalled_or_unforecastable"] += 1
                    else:
                        bk["forecastable_with_truth"] += 1
                        if pred["linear_eta"] is not None:
                            bk["err_linear"].append(abs(pred["linear_eta"] - fin))
                        if pred["smoothed_eta"] is not None:
                            bk["err_smoothed"].append(abs(pred["smoothed_eta"] - fin))
                        if pred["ml_eta"] is not None:
                            bk["err_ml"].append(abs(pred["ml_eta"] - fin))
                        if pred["hybrid_eta"] is not None:
                            bk["err_hybrid"].append(abs(pred["hybrid_eta"] - fin))

                # Quy tắc cảnh báo sớm: xác nhận 2 mốc nếu ở đầu batch (<=60m) và không bị CANCELLED/STALLED kéo dài
                if pred["breach_alert"]:
                    consec += 1
                    need = 1 if (pred["state"] == "CANCELLED" or m >= 90) else 2
                    if consec >= need and first_alert_m is None:
                        first_alert_m = float(m)
                else:
                    consec = 0

            alerted = first_alert_m is not None
            if b["breached_sla"]:
                if alerted:
                    breach_tp += 1
                    regime_breach[regime]["tp"] += 1
                    lead_times.append(round(dl - first_alert_m, 2))
                else:
                    breach_fn += 1
                    regime_breach[regime]["fn"] += 1
            else:
                if alerted:
                    breach_fp += 1
                    regime_breach[regime]["fp"] += 1
                else:
                    breach_tn += 1
                    regime_breach[regime]["tn"] += 1

    def _fmt_bucket(bk: dict[str, Any]) -> dict[str, Any]:
        tot = max(1, bk["total"])
        cov = round(bk["forecastable_with_truth"] / tot, 4)

        def _stats(errs: list[float]) -> dict[str, Any]:
            if not errs:
                return {"mae": None, "medae": None, "p90_ae": None, "p95_ae": None, "n": 0}
            return {
                "mae": round(st.fmean(errs), 2),
                "medae": _pct(errs, 50),
                "p90_ae": _pct(errs, 90),
                "p95_ae": _pct(errs, 95),
                "n": len(errs),
            }

        return {
            "total_checkpoints": bk["total"],
            "forecastable_count": bk["forecastable_with_truth"],
            "stalled_or_unforecastable_count": bk["stalled_or_unforecastable"],
            "forecast_coverage": cov,
            "linear": _stats(bk["err_linear"]),
            "smoothed": _stats(bk["err_smoothed"]),
            "ml": _stats(bk["err_ml"]),
            "hybrid_stall_separated": _stats(bk["err_hybrid"]),
        }

    overall_bucket = _bucket()
    for bk in by_cp.values():
        overall_bucket["total"] += bk["total"]
        overall_bucket["forecastable_with_truth"] += bk["forecastable_with_truth"]
        overall_bucket["stalled_or_unforecastable"] += bk["stalled_or_unforecastable"]
        for k in ("err_linear", "err_smoothed", "err_ml", "err_hybrid"):
            overall_bucket[k].extend(bk[k])

    return {
        "n_eval_seeds": len(eval_seeds),
        "n_regimes": len(BATCH_REGIMES),
        "checkpoints_min": list(CHECKPOINT_MINUTES),
        "sp09_hybrid_regression_root_cause": {
            "sp09_linear_mae_min": 504.42,
            "sp09_ml_mae_min": 32.59,
            "sp09_hybrid_mae_min": 508.02,
            "sp09_hybrid_p90_ae_min": 2853.02,
            "explanation": (
                "Trong SP-09, khi batch rơi vào mid_stall (rate=0.04x), nhánh Hybrid lấy max(lin_finish_min, deadline+60) "
                "nên vẫn đưa ngoại suy tuyến tính ~3.100 phút vào tính MAE/P90; đồng thời trên batch tuyến tính ổn định, "
                "trộn cố định 0.55*Linear + 0.45*ML làm tăng sai số từ 2.4-4.8m lên 15.6m khiến tổng Hybrid MAE (508.02m) kém hơn cả Linear (504.42m)."
            ),
        },
        "overall_forecastable_regression": _fmt_bucket(overall_bucket),
        "by_checkpoint_min": {str(m): _fmt_bucket(by_cp[m]) for m in CHECKPOINT_MINUTES},
        "by_regime": {r: {**_fmt_bucket(by_regime[r]), "sla_breach_confusion": regime_breach[r]} for r in BATCH_REGIMES},
        "sla_breach_early_warning": {
            "tp": breach_tp, "fp": breach_fp, "tn": breach_tn, "fn": breach_fn,
            "sla_breach_recall": round(breach_tp / max(breach_tp + breach_fn, 1), 4),
            "false_early_warnings": breach_fp,
            "false_early_warning_rate": round(breach_fp / max(breach_fp + breach_tn, 1), 4),
            "lead_time_mean_min": round(st.fmean(lead_times), 2) if lead_times else 0.0,
            "lead_time_p50_min": _pct(lead_times, 50) or 0.0,
        },
    }
