"""35 independent early-warning scenarios across all 15 required DQ groups.

Every scenario executes the REAL dq_ew Engine, detect, or ml_layer code without
modifying any algorithm or threshold in dq_ew/. All results are observed at
runtime and formatted with the 14 mandatory audit fields.
"""
from __future__ import annotations

import json
import math
import sqlite3
import statistics as st
import sys
from datetime import datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DQ_EW_DIR = REPO_ROOT / "dq_ew"
if str(DQ_EW_DIR) not in sys.path:
    sys.path.insert(0, str(DQ_EW_DIR))

import detect  # noqa: E402
import engine as dq_engine  # noqa: E402
import ml_layer  # noqa: E402

from benchmarks.early_warning.baselines import (  # noqa: E402
    FixedThresholdBaseline,
    MovingAverageBaseline,
    SeasonalNaiveBaseline,
)
from benchmarks.early_warning.generators import (  # noqa: E402
    generate_ar1_seasonal_series,
    generate_batch_progress_history,
    generate_categorical_series,
    generate_correlated_z_history,
    generate_rate_series,
    generate_storage_series,
    iso_at,
    make_dates,
)

REQUIRED_GROUPS = (
    "Freshness",
    "Completeness",
    "Accuracy",
    "Consistency",
    "Uniqueness",
    "Validity",
    "Referential integrity",
    "Volume",
    "Distribution drift",
    "Schema drift",
    "Pipeline performance",
    "SLA prediction",
    "Storage capacity",
    "Lineage propagation",
    "Data reconciliation",
)


def _minutes_between(ts_a: str | None, ts_b: str | None) -> float | None:
    """Return (ts_b - ts_a) in minutes."""
    if not ts_a or not ts_b:
        return None
    a = datetime.fromisoformat(ts_a)
    b = datetime.fromisoformat(ts_b)
    return round((b - a).total_seconds() / 60.0, 2)


def _new_engine() -> dq_engine.Engine:
    """Create an in-memory Engine with real dq_ew defaults and policy."""
    return dq_engine.Engine(db=":memory:", cfg_dir=DQ_EW_DIR)


def _close_engine(eng: dq_engine.Engine) -> None:
    try:
        eng.con.close()
    except sqlite3.Error:
        pass


def _record(
    *,
    scenario_id: str,
    group: str,
    business_case: str,
    priority: str | None,
    input_summary: str,
    ground_truth: str,
    anomaly_start: str | None,
    actual_breach_at: str | None,
    first_alert_at: str | None,
    deadline: str | None,
    method_used: str,
    capability_class: str,
    expected_outcome: str,
    actual_outcome: str,
    alerted: bool,
    alert_count: int,
    duplicate_alert_count: int = 0,
    deviation_reason: str = "",
    baseline_alerts: dict[str, bool] | None = None,
) -> dict:
    # Lead time = actual_breach_at - first_alert_at (>0 means BEFORE breach; <=0 reactive)
    lead_time = _minutes_between(first_alert_at, actual_breach_at) if (first_alert_at and actual_breach_at) else None
    delay = _minutes_between(anomaly_start, first_alert_at) if (anomaly_start and first_alert_at) else None
    passed = (alerted if ground_truth == "anomaly" else (not alerted))
    return {
        "scenario_id": scenario_id,
        "group": group,
        "business_case": business_case,
        "priority": priority,
        "input_summary": input_summary,
        "ground_truth": ground_truth,
        "anomaly_start": anomaly_start,
        "actual_breach_at": actual_breach_at,
        "first_alert_at": first_alert_at,
        "deadline": deadline,
        "lead_time_min": lead_time,
        "detection_delay_min": delay,
        "method_used": method_used,
        "capability_class": capability_class,
        "expected_outcome": expected_outcome,
        "actual_outcome": actual_outcome,
        "alerted": alerted,
        "alert_count": alert_count,
        "duplicate_alert_count": duplicate_alert_count,
        "passed": passed,
        "deviation_reason": deviation_reason,
        "baseline_alerts": baseline_alerts or {},
    }


def _eval_univariate_baselines(
    values: list[float],
    eval_start_idx: int,
    *,
    lo_fixed: float | None = None,
    hi_fixed: float | None = None,
) -> dict[str, bool]:
    """Run all 3 walk-forward baselines on a univariate series and return alerted in eval window."""
    out = {}
    for cls in (FixedThresholdBaseline, MovingAverageBaseline, SeasonalNaiveBaseline):
        b = cls()
        if cls is FixedThresholdBaseline:
            res = b.evaluate_series(values, warmup=min(14, eval_start_idx), lo_fixed=lo_fixed, hi_fixed=hi_fixed)
        elif cls is MovingAverageBaseline:
            res = b.evaluate_series(values, window=min(14, eval_start_idx))
        else:
            res = b.evaluate_series(values, season_len=7)
        out[b.name] = any(r["status"] == "FAIL" for r in res[eval_start_idx:])
    return out


def _ingest(
    eng: dq_engine.Engine,
    table: str,
    metric: str,
    observed_for: str,
    collected_at: str,
    *,
    value: float | None = None,
    column_name: str = "",
    segment_key: str = "",
    denominator: float | None = None,
    payload: dict | str | None = None,
) -> int:
    return eng.ingest({
        "table_name": table,
        "column_name": column_name,
        "metric": metric,
        "segment_key": segment_key,
        "observed_for": observed_for,
        "collected_at": collected_at,
        "value": value,
        "denominator": denominator,
        "payload": payload,
    })


def _run_engine_series_monitor(
    *,
    table: str,
    column: str,
    metric: str,
    segment_key: str,
    points: list[tuple[str, str, float, float | None]],
    monitor_id_filter: str | None = None,
    eval_from_day: str,
) -> tuple[list[dict], list[dict]]:
    """Ingest daily points sequentially into real Engine and collect active results/incidents."""
    eng = _new_engine()
    try:
        for obs, col_at, val, denom in points:
            _ingest(eng, table, metric, obs, col_at, value=val, column_name=column, segment_key=segment_key, denominator=denom)
        eng.replay(now=points[-1][1], refresh_ml=False)
        q = "SELECT monitor_id, observed_for, collected_at, status, mode, value, score, detail, incident_id FROM result WHERE observed_for >= ?"
        args: list = [eval_from_day]
        if monitor_id_filter:
            q += " AND monitor_id = ?"
            args.append(monitor_id_filter)
        q += " ORDER BY collected_at, rowid"
        rows = [dict(r) for r in eng.con.execute(q, args).fetchall()]
        incs = [dict(r) for r in eng.con.execute("SELECT * FROM incident ORDER BY id").fetchall()]
        return rows, incs
    finally:
        _close_engine(eng)


def run_all_scenarios(seed: int = 7) -> list[dict]:
    """Execute all 35 scenarios deterministically for the given random seed."""
    results: list[dict] = []

    # ------------------------------------------------------------------
    # 1. FRESHNESS (S01, S02)
    # ------------------------------------------------------------------
    s_fresh = generate_ar1_seasonal_series(seed=seed + 101, n_days=40, base_level=1.8, noise_rel=0.12, floor=0.2)
    eval_idx = 34
    s_fresh_breach = [dict(x) for x in s_fresh]
    s_fresh_breach[36]["value"] = 7.5  # breaches > 6h rule
    pts = [(x["day"], iso_at(x["day"], "06:30:00"), x["value"], None) for x in s_fresh_breach]
    rows, incs = _run_engine_series_monitor(
        table="raw_giao_dich", column="", metric="hours_since_last_load", segment_key="",
        points=pts, monitor_id_filter="FR01.raw.hours_since_load.rule", eval_from_day=s_fresh_breach[eval_idx]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([x["value"] for x in s_fresh_breach], eval_idx, lo_fixed=0.0, hi_fixed=6.0)
    breach_ts = iso_at(s_fresh_breach[36]["day"], "06:30:00")
    results.append(_record(
        scenario_id="S01", group="Freshness",
        business_case="Batch nap cham vuot 6 gio (hours_since_last_load=7.5h) tren bang Tier 1",
        priority="P1", input_summary="40 ngay hours_since_last_load (~1.8h), ngay 37 nhay len 7.5h (>6h)",
        ground_truth="anomaly", anomaly_start=iso_at(s_fresh_breach[36]["day"], "05:00:00"),
        actual_breach_at=breach_ts, first_alert_at=pos[0]["collected_at"] if pos else None,
        deadline=iso_at(s_fresh_breach[36]["day"], "05:00:00"),
        method_used="RULE", capability_class="A. Rule validation",
        expected_outcome="FAIL P1 tai ngay 37 (reactive tai thoi diem kiem tra)",
        actual_outcome=f"{pos[0]['status']} score={pos[0]['value']}" if pos else "PASS (missed)",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="Reactive rule: phat hien sau khi da tre SLA 05:00 (lead_time <= 0)" if pos else "Missed P1",
        baseline_alerts=b_alerts,
    ))

    pts_norm = [(x["day"], iso_at(x["day"], "04:30:00"), min(x["value"], 2.8), None) for x in s_fresh]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="", metric="hours_since_last_load", segment_key="",
        points=pts_norm, monitor_id_filter="FR01.raw.hours_since_load.rule", eval_from_day=s_fresh[eval_idx]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([p[2] for p in pts_norm], eval_idx, lo_fixed=0.0, hi_fixed=6.0)
    results.append(_record(
        scenario_id="S02", group="Freshness",
        business_case="Doi chung nap dung han (hours_since_last_load <= 2.8h)",
        priority=None, input_summary="40 ngay hours_since_last_load binh thuong (0.5h..2.8h)",
        ground_truth="normal", anomaly_start=None, actual_breach_at=None,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="RULE", capability_class="A. Rule validation",
        expected_outcome="Khong canh bao (0 FP)", actual_outcome=f"{len(pos)} alerts",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="False positive" if pos else "",
        baseline_alerts=b_alerts,
    ))

    # ------------------------------------------------------------------
    # 2. COMPLETENESS (S03, S04, S05)
    # ------------------------------------------------------------------
    r_null = generate_rate_series(seed=seed + 102, n_days=45, base_rate=0.012, noise_sd=0.0018)
    eval_idx = 38
    r_spike = [dict(x) for x in r_null]
    r_spike[41]["value"] = 0.145
    pts = [(x["day"], iso_at(x["day"], "05:15:00"), x["value"], float(x["denominator"])) for x in r_spike]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="so_dinh_danh", metric="null_rate", segment_key="",
        points=pts, monitor_id_filter="LW06.raw.so_dinh_danh.null", eval_from_day=r_spike[eval_idx]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([x["value"] for x in r_spike], eval_idx)
    breach_ts = iso_at(r_spike[41]["day"], "05:15:00")
    results.append(_record(
        scenario_id="S03", group="Completeness",
        business_case="Tang dot ngot ty le NULL so_dinh_danh tu 1.2% len 14.5%",
        priority="P1", input_summary="45 ngay null_rate ~0.012, ngay 42 nhay len 0.145",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="MAD", capability_class="B. Anomaly detection",
        expected_outcome="FAIL P1 ngay tai ngay 42",
        actual_outcome=f"{pos[0]['status']} z={round(pos[0]['score'], 2)}" if pos else "PASS (missed)",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="Reactive anomaly detection sau khi du lieu ngay 42 da nap" if pos else "Missed P1",
        baseline_alerts=b_alerts,
    ))

    # S04: Slow NULL drift using CUSUM -> leading warning BEFORE hard 5% SLA breach!
    r_drift = generate_rate_series(seed=seed + 103, n_days=68, base_rate=0.012, noise_sd=0.0014)
    drift_start_idx = 38
    breach_idx = None
    for i in range(drift_start_idx, len(r_drift)):
        r_drift[i]["value"] = min(0.25, r_drift[i]["value"] + 0.0018 * (i - drift_start_idx + 1))
        if breach_idx is None and r_drift[i]["value"] >= 0.05:
            breach_idx = i
    pts = [(x["day"], iso_at(x["day"], "05:15:00"), x["value"], float(x["denominator"])) for x in r_drift]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="so_dinh_danh", metric="null_rate", segment_key="",
        points=pts, monitor_id_filter="LW07.raw.so_dinh_danh.null_cusum", eval_from_day=r_drift[drift_start_idx]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([x["value"] for x in r_drift], drift_start_idx, lo_fixed=0.0, hi_fixed=0.05)
    breach_ts = iso_at(r_drift[breach_idx]["day"], "05:15:00") if breach_idx is not None else None
    results.append(_record(
        scenario_id="S04", group="Completeness",
        business_case="Troi cham ty le NULL (+0.18%/ngay) truoc khi vuot nguong cung 5%",
        priority="P2", input_summary="68 ngay null_rate, drift bat dau ngay 39, vuot 5% tai ngay " + str((breach_idx or 0) + 1),
        ground_truth="anomaly", anomaly_start=iso_at(r_drift[drift_start_idx]["day"], "05:15:00"),
        actual_breach_at=breach_ts, first_alert_at=pos[0]["collected_at"] if pos else None,
        deadline=breach_ts, method_used="CUSUM", capability_class="C. Trend detection",
        expected_outcome="CUSUM phat WARN truoc moc vuot nguong 5% (lead_time > 0)",
        actual_outcome=f"WARN tai {pos[0]['observed_for']} (val={pos[0]['value']:.4f})" if pos else "Khong canh bao",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="" if (pos and breach_ts and pos[0]["collected_at"] < breach_ts) else "CUSUM phat hien tre hoac bo sot",
        baseline_alerts=b_alerts,
    ))

    # S05: Small denominator control (< 1000 rows) -> engine must SKIP and not FP
    r_small = generate_rate_series(seed=seed + 104, n_days=40, base_rate=0.015, noise_sd=0.002, denom_mean=12000)
    r_small[37]["denominator"] = 420
    r_small[37]["value"] = 0.055  # noisy rate due to tiny denominator (<1000)
    pts = [(x["day"], iso_at(x["day"], "05:15:00"), x["value"], float(x["denominator"])) for x in r_small]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="so_dinh_danh", metric="null_rate", segment_key="",
        points=pts, monitor_id_filter="LW06.raw.so_dinh_danh.null", eval_from_day=r_small[35]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([x["value"] for x in r_small], 35)
    results.append(_record(
        scenario_id="S05", group="Completeness",
        business_case="Doi chung mau so nho (denominator=420 < 1000) gay nhieu ty le NULL",
        priority=None, input_summary="Ngay 38 co denominator=420 (<1000), null_rate=0.055 do mau nho",
        ground_truth="normal", anomaly_start=None, actual_breach_at=None,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="MAD", capability_class="B. Anomaly detection",
        expected_outcome="SKIP do mau so < 1000 (0 FP); baseline se bi FP",
        actual_outcome=f"{len(pos)} active alerts (day38 status={rows[2]['status'] if len(rows) > 2 else 'N/A'})",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="False positive tren mau so nho" if pos else "",
        baseline_alerts=b_alerts,
    ))

    # ------------------------------------------------------------------
    # 3. ACCURACY (S06, S07)
    # ------------------------------------------------------------------
    s_acc = generate_ar1_seasonal_series(seed=seed + 105, n_days=45, base_level=1_250_000.0, noise_rel=0.03)
    s_acc_err = [dict(x) for x in s_acc]
    s_acc_err[40]["value"] = s_acc_err[40]["value"] * 1000.0  # unit x1000 bug
    pts = [(x["day"], iso_at(x["day"], "05:20:00"), x["value"], None) for x in s_acc_err]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="so_tien", metric="numeric_profile", segment_key="mean",
        points=pts, monitor_id_filter="DI03.raw.so_tien.mean", eval_from_day=s_acc_err[37]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([x["value"] for x in s_acc_err], 37)
    breach_ts = iso_at(s_acc_err[40]["day"], "05:20:00")
    results.append(_record(
        scenario_id="S06", group="Accuracy",
        business_case="Sai don vi tinh x1000 tren so_tien.mean (VND vs nghin VND)",
        priority="P1", input_summary="45 ngay so_tien.mean ~1.25M, ngay 41 nhan 1000 lan",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="MAD", capability_class="B. Anomaly detection",
        expected_outcome="FAIL P1 ngay tai ngay 41",
        actual_outcome=f"{pos[0]['status']} z={round(pos[0]['score'], 1)}" if pos else "Missed",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="Reactive detection sau khi bang da nap" if pos else "Missed P1",
        baseline_alerts=b_alerts,
    ))

    pts_norm = [(x["day"], iso_at(x["day"], "05:20:00"), x["value"], None) for x in s_acc]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="so_tien", metric="numeric_profile", segment_key="mean",
        points=pts_norm, monitor_id_filter="DI03.raw.so_tien.mean", eval_from_day=s_acc[37]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([x["value"] for x in s_acc], 37)
    results.append(_record(
        scenario_id="S07", group="Accuracy",
        business_case="Doi chung bien dong binh thuong cua so_tien.mean",
        priority=None, input_summary="45 ngay so_tien.mean bien dong mua vu tuan binh thuong",
        ground_truth="normal", anomaly_start=None, actual_breach_at=None,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="MAD", capability_class="B. Anomaly detection",
        expected_outcome="0 FP", actual_outcome=f"{len(pos)} alerts",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="False positive tren bien dong thuong" if pos else "",
        baseline_alerts=b_alerts,
    ))

    # ------------------------------------------------------------------
    # 4. CONSISTENCY (S08, S09)
    # ------------------------------------------------------------------
    dates40 = make_dates("2026-08-01", 40)
    join_vals = [1.0] * 40
    join_vals[36] = 1.38  # fan-out join bug (>1.0)
    pts = [(d, iso_at(d, "05:30:00"), v, None) for d, v in zip(dates40, join_vals)]
    rows, _ = _run_engine_series_monitor(
        table="stg_giao_dich", column="", metric="join_ratio", segment_key="join_dvhc",
        points=pts, monitor_id_filter="LW10.stg.join_dvhc_1_1", eval_from_day=dates40[34],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines(join_vals, 34, lo_fixed=0.0, hi_fixed=1.0)
    breach_ts = iso_at(dates40[36], "05:30:00")
    results.append(_record(
        scenario_id="S08", group="Consistency",
        business_case="Nhan ban dong do join fan-out 1:N (join_ratio=1.38 > 1.0)",
        priority="P1", input_summary="40 ngay join_ratio=1.0, ngay 37 tang len 1.38",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="RULE", capability_class="A. Rule validation",
        expected_outcome="FAIL P1 ngay tai ngay 37",
        actual_outcome=f"{pos[0]['status']} val={pos[0]['value']}" if pos else "Missed",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="Reactive rule sau khi join xong" if pos else "Missed P1",
        baseline_alerts=b_alerts,
    ))

    # S09: Correlated multi-metric divergence (individually |z|<=2.0 -> univariate misses, MultivariateDetector catches!)
    corr_hist = generate_correlated_z_history(seed=seed + 106, n_days=35)
    hist_vecs = [x["vector"] for x in corr_hist[:-1]]
    curr_vec = {"m_rows": 2.05, "m_sum": -2.05, "m_null": 0.3, "m_runtime": 0.2}  # breaks strong +0.85 correlation!
    mv_det = ml_layer.MultivariateDetector(min_history=14)
    mv_res = mv_det.evaluate(hist_vecs, curr_vec)
    # Note: in real Engine.replay(), run_multivariate_sweep() is NOT called automatically and does NOT open incidents!
    # Here we evaluate MultivariateDetector directly as ML Layer, while noting the Engine wiring gap explicitly.
    mv_alerted = mv_res.get("status") in ("WARN", "FAIL")
    breach_ts = iso_at(corr_hist[-1]["day"], "05:45:00")
    results.append(_record(
        scenario_id="S09", group="Consistency",
        business_case="Pha vo tuong quan da chieu (rows +2.05s nhung sum -2.05s, tung z < 3.5)",
        priority="P2", input_summary="34 ngay vector z tuong quan (+0.85), ngay 35 lech chieu m_rows vs m_sum",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=breach_ts if mv_alerted else None, deadline=None,
        method_used="MultivariateDetector", capability_class="B. Anomaly detection",
        expected_outcome="MultivariateDetector bat duoc (nhung replay() chua tu goi va chua mo incident)",
        actual_outcome=f"{mv_res.get('status')} D2={mv_res.get('mahalanobis_sq')} th={mv_res.get('fail_th')}",
        alerted=mv_alerted, alert_count=1 if mv_alerted else 0,
        deviation_reason="GAP tich hop: MultivariateDetector phat hien D^2 nhung Engine.replay() khong tu goi va run_multivariate_sweep() khong goi _handle() mo incident",
        baseline_alerts={"fixed_threshold": False, "moving_average": False, "seasonal_naive": False},
    ))

    # ------------------------------------------------------------------
    # 5. UNIQUENESS (S10, S11)
    # ------------------------------------------------------------------
    dup_vals = [0.0] * 40
    dup_vals[37] = 47.0
    pts = [(d, iso_at(d, "05:10:00"), v, None) for d, v in zip(dates40, dup_vals)]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="khoa", metric="duplicate_count", segment_key="",
        points=pts, monitor_id_filter="DQ03.raw.duplicate", eval_from_day=dates40[34],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines(dup_vals, 34, lo_fixed=0.0, hi_fixed=0.0)
    breach_ts = iso_at(dates40[37], "05:10:00")
    results.append(_record(
        scenario_id="S10", group="Uniqueness",
        business_case="Trung khoa chinh (duplicate_count=47) do re-run khong idempotent",
        priority="P1", input_summary="40 ngay duplicate_count=0, ngay 38 phat sinh 47 ban ghi trung",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="RULE", capability_class="A. Rule validation",
        expected_outcome="FAIL P1 ngay tai ngay 38",
        actual_outcome=f"{pos[0]['status']} val={pos[0]['value']}" if pos else "Missed",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="Reactive rule sau nap" if pos else "Missed P1",
        baseline_alerts=b_alerts,
    ))

    pts_zero = [(d, iso_at(d, "05:10:00"), 0.0, None) for d in dates40]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="khoa", metric="duplicate_count", segment_key="",
        points=pts_zero, monitor_id_filter="DQ03.raw.duplicate", eval_from_day=dates40[34],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([0.0] * 40, 34, lo_fixed=0.0, hi_fixed=0.0)
    results.append(_record(
        scenario_id="S11", group="Uniqueness",
        business_case="Doi chung khong trung khoa (duplicate_count=0)",
        priority=None, input_summary="40 ngay duplicate_count=0",
        ground_truth="normal", anomaly_start=None, actual_breach_at=None,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="RULE", capability_class="A. Rule validation",
        expected_outcome="0 FP", actual_outcome=f"{len(pos)} alerts",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="False positive" if pos else "",
        baseline_alerts=b_alerts,
    ))

    # ------------------------------------------------------------------
    # 6. VALIDITY (S12, S13)
    # ------------------------------------------------------------------
    r_cccd = generate_rate_series(seed=seed + 107, n_days=40, base_rate=0.0012, noise_sd=0.0003)
    r_cccd[37]["value"] = 0.028  # > 0.01 fail
    pts = [(x["day"], iso_at(x["day"], "05:25:00"), x["value"], float(x["denominator"])) for x in r_cccd]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="so_dinh_danh", metric="rule_fail_rate", segment_key="VN-CCCD",
        points=pts, monitor_id_filter="VN.raw.cccd_12_so.rule", eval_from_day=r_cccd[34]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([x["value"] for x in r_cccd], 34, lo_fixed=0.0, hi_fixed=0.01)
    breach_ts = iso_at(r_cccd[37]["day"], "05:25:00")
    results.append(_record(
        scenario_id="S12", group="Validity",
        business_case="Vi pham dinh dang CCCD 12 so (rule_fail_rate=2.8% > 1%)",
        priority="P2", input_summary="40 ngay VN-CCCD ~0.12%, ngay 38 nhay len 2.8%",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="RULE", capability_class="A. Rule validation",
        expected_outcome="FAIL P2 ngay tai ngay 38",
        actual_outcome=f"{pos[0]['status']} val={pos[0]['value']:.4f}" if pos else "Missed",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="Reactive rule validation" if pos else "Missed",
        baseline_alerts=b_alerts,
    ))

    r_uni = generate_rate_series(seed=seed + 108, n_days=40, base_rate=0.0005, noise_sd=0.0002)
    r_uni[38]["value"] = 0.022
    pts = [(x["day"], iso_at(x["day"], "05:25:00"), x["value"], float(x["denominator"])) for x in r_uni]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="ho_ten", metric="rule_fail_rate", segment_key="VN-UNICODE",
        points=pts, monitor_id_filter="VN.raw.unicode.rule", eval_from_day=r_uni[34]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([x["value"] for x in r_uni], 34, lo_fixed=0.0, hi_fixed=0.01)
    breach_ts = iso_at(r_uni[38]["day"], "05:25:00")
    results.append(_record(
        scenario_id="S13", group="Validity",
        business_case="Loi bang ma font TCVN3/Unicode tren ho_ten (2.2% > 1%)",
        priority="P2", input_summary="40 ngay VN-UNICODE ~0.05%, ngay 39 nhay len 2.2%",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="RULE", capability_class="A. Rule validation",
        expected_outcome="FAIL P2 ngay tai ngay 39",
        actual_outcome=f"{pos[0]['status']} val={pos[0]['value']:.4f}" if pos else "Missed",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="Reactive rule validation" if pos else "Missed",
        baseline_alerts=b_alerts,
    ))

    # ------------------------------------------------------------------
    # 7. REFERENTIAL INTEGRITY (S14, S15)
    # ------------------------------------------------------------------
    r_fk = generate_rate_series(seed=seed + 109, n_days=40, base_rate=0.0002, noise_sd=0.00008)
    r_fk_err = [dict(x) for x in r_fk]
    r_fk_err[36]["value"] = 0.015  # > 0.001
    pts = [(x["day"], iso_at(x["day"], "05:30:00"), x["value"], float(x["denominator"])) for x in r_fk_err]
    rows, _ = _run_engine_series_monitor(
        table="stg_giao_dich", column="ma_dvhc", metric="orphan_rate", segment_key="",
        points=pts, monitor_id_filter="DQ04.stg.orphan_dvhc", eval_from_day=r_fk_err[34]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([x["value"] for x in r_fk_err], 34, lo_fixed=0.0, hi_fixed=0.001)
    breach_ts = iso_at(r_fk_err[36]["day"], "05:30:00")
    results.append(_record(
        scenario_id="S14", group="Referential integrity",
        business_case="Ma DVHC khong khop danh muc (orphan_rate=1.5% > 0.1%)",
        priority="P2", input_summary="40 ngay orphan_rate ~0.02%, ngay 37 nhay len 1.5%",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="RULE", capability_class="A. Rule validation",
        expected_outcome="FAIL P2 ngay tai ngay 37",
        actual_outcome=f"{pos[0]['status']} val={pos[0]['value']:.4f}" if pos else "Missed",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="Reactive rule validation" if pos else "Missed",
        baseline_alerts=b_alerts,
    ))

    pts_fk_ok = [(x["day"], iso_at(x["day"], "05:30:00"), min(x["value"], 0.0005), float(x["denominator"])) for x in r_fk]
    rows, _ = _run_engine_series_monitor(
        table="stg_giao_dich", column="ma_dvhc", metric="orphan_rate", segment_key="",
        points=pts_fk_ok, monitor_id_filter="DQ04.stg.orphan_dvhc", eval_from_day=r_fk[34]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([p[2] for p in pts_fk_ok], 34, lo_fixed=0.0, hi_fixed=0.001)
    results.append(_record(
        scenario_id="S15", group="Referential integrity",
        business_case="Doi chung ty le orphan FK binh thuong (<= 0.05%)",
        priority=None, input_summary="40 ngay orphan_rate <= 0.0005",
        ground_truth="normal", anomaly_start=None, actual_breach_at=None,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="RULE", capability_class="A. Rule validation",
        expected_outcome="0 FP", actual_outcome=f"{len(pos)} alerts",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="False positive" if pos else "",
        baseline_alerts=b_alerts,
    ))

    # ------------------------------------------------------------------
    # 8. VOLUME (S16, S17, S18, S19, S20)
    # ------------------------------------------------------------------
    s_vol = generate_ar1_seasonal_series(seed=seed + 110, n_days=60, base_level=45000.0, noise_rel=0.035)
    s_vol_drop = [dict(x) for x in s_vol]
    s_vol_drop[54]["value"] = s_vol_drop[54]["value"] * 0.52  # -48% drop
    pts = [(x["day"], iso_at(x["day"], "05:05:00"), x["value"], None) for x in s_vol_drop]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        points=pts, monitor_id_filter="LW01.raw.rows_inserted", eval_from_day=s_vol_drop[50]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([x["value"] for x in s_vol_drop], 50)
    breach_ts = iso_at(s_vol_drop[54]["day"], "05:05:00")
    results.append(_record(
        scenario_id="S16", group="Volume",
        business_case="Giam dot ngot 48% so ban ghi nap ngay (rows_inserted)",
        priority="P1", input_summary="60 ngay mua vu tuan ~45k rows, ngay 55 giam con 52%",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="MAD", capability_class="B. Anomaly detection",
        expected_outcome="FAIL P1 ngay tai ngay 55",
        actual_outcome=f"{pos[0]['status']} z={round(pos[0]['score'], 2)}" if pos else "Missed",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="Reactive anomaly detection sau nap" if pos else "Missed P1",
        baseline_alerts=b_alerts,
    ))

    # S17: Silent single-province segment drop (-58%) while total rows stay stable
    s_seg = generate_ar1_seasonal_series(seed=seed + 111, n_days=55, base_level=3200.0, noise_rel=0.04)
    s_seg[49]["value"] = s_seg[49]["value"] * 0.42
    pts = [(x["day"], iso_at(x["day"], "05:05:00"), x["value"], None) for x in s_seg]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="ma_tinh", metric="segment_row_count", segment_key="01",
        points=pts, monitor_id_filter="LW02.raw.segment_tinh", eval_from_day=s_seg[45]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([x["value"] for x in s_seg], 45)
    breach_ts = iso_at(s_seg[49]["day"], "05:05:00")
    results.append(_record(
        scenario_id="S17", group="Volume",
        business_case="Mat du lieu cuc bo 1 tinh (-58%) bi che lap o tong toan bang",
        priority="P1", input_summary="55 ngay segment_row_count tinh 01 ~3200, ngay 50 giam 58%",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="MAD", capability_class="B. Anomaly detection",
        expected_outcome="FAIL P1 tren LW02.raw.segment_tinh (k_fail=4.8)",
        actual_outcome=f"{pos[0]['status']} z={round(pos[0]['score'], 2)}" if pos else "Missed",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="Reactive segment detection" if pos else "Missed P1",
        baseline_alerts=b_alerts,
    ))

    # S18: HOLT_WINTERS on trending seasonal series WITH 1 missing day (holiday outage) -> normal control!
    # Exposes the positional t % m phase-shift bug in detect.holt_winters_forecast!
    s_hw = generate_ar1_seasonal_series(
        seed=seed + 112, n_days=45, base_level=15000.0, daily_trend=180.0, noise_rel=0.025,
        dow_factors={0: 1.25, 1: 1.15, 2: 1.10, 3: 1.05, 4: 1.15, 5: 0.65, 6: 0.55},
    )
    # Remove 1 Friday (day 34) to simulate a missing holiday/outage day in history -> shifts t % 7 phase!
    s_hw_gapped = [x for i, x in enumerate(s_hw) if i != 34]
    hw_fp_days = []
    for idx in range(36, len(s_hw_gapped)):
        hist_vals = [x["value"] for x in s_hw_gapped[:idx]]
        val = s_hw_gapped[idx]["value"]
        st_hw, fcast, sigma, _, _, z = detect.holt_winters_band(hist_vals, val, k_fail=3.5, k_warn=2.5, season_len=7)
        if st_hw in ("WARN", "FAIL"):
            hw_fp_days.append((s_hw_gapped[idx]["day"], st_hw, round(z, 2)))
    b_alerts = _eval_univariate_baselines([x["value"] for x in s_hw_gapped], 36)
    results.append(_record(
        scenario_id="S18", group="Volume",
        business_case="Doi chung chuoi co xu huong + mua vu manh bi khuyet 1 ngay nghi (HOLT_WINTERS)",
        priority=None, input_summary="44 ngay (khuyet 1 ngay thu 6) du lieu sach, mua vu cuoi tuan giam 45%",
        ground_truth="normal", anomaly_start=None, actual_breach_at=None,
        first_alert_at=iso_at(hw_fp_days[0][0], "05:05:00") if hw_fp_days else None, deadline=None,
        method_used="HOLT_WINTERS", capability_class="D. Forecasting + B. Anomaly detection",
        expected_outcome="Khong canh bao gia du khuyet 1 ngay nghi",
        actual_outcome=f"{len(hw_fp_days)} FP (vi du: {hw_fp_days[:2]})" if hw_fp_days else "0 FP",
        alerted=bool(hw_fp_days), alert_count=len(hw_fp_days),
        deviation_reason="Loi lech pha mua vu t%7 trong HOLT_WINTERS khi khuyet 1 ngay (engine.py:645, detect.py:143)" if hw_fp_days else "",
        baseline_alerts=b_alerts,
    ))

    # S19: Cold-start new province (only 3 own points) evaluated by CrossSeriesForecaster
    peer_series = [
        [x["value"] for x in generate_ar1_seasonal_series(seed=seed + 200 + p, n_days=25, base_level=2800.0 + p * 350, noise_rel=0.04)]
        for p in range(5)
    ]
    own_cold = [1510.0, 1480.0, 1525.0]
    shock_val = 740.0  # -51% drop on day 4 of brand-new province!
    csf = ml_layer.CrossSeriesForecaster(min_own=2, min_peer_residuals=10)
    band = csf.forecast_band(own_cold, peer_series, shock_val, k_fail=3.5, k_warn=2.5)
    if band is not None:
        st_csf, m_csf, s_csf, _, _, z_csf = band
        csf_alerted = st_csf in ("WARN", "FAIL")
    else:
        st_csf, m_csf, s_csf, z_csf, csf_alerted = "SKIP", 0.0, 0.0, 0.0, False
    breach_ts = iso_at("2026-09-04", "05:05:00")
    results.append(_record(
        scenario_id="S19", group="Volume",
        business_case="Cold-start tinh moi chi co 3 diem lich su bi sut giam 51% (CrossSeriesForecaster)",
        priority="P1", input_summary="3 diem own (~1505) + 5 tinh peer (25 ngay), ngay 4 sut con 740",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=breach_ts if csf_alerted else None, deadline=None,
        method_used="CrossSeriesForecaster", capability_class="B. Anomaly detection",
        expected_outcome="Phat hien sut giam du cold-start < 5 diem (MAD thuong bi SKIP)",
        actual_outcome=f"{st_csf} z={round(z_csf, 2)} m={round(m_csf, 1)} s={round(s_csf, 1)}",
        alerted=csf_alerted, alert_count=1 if csf_alerted else 0,
        deviation_reason="Reactive cold-start detection" if csf_alerted else "Missed P1 cold-start",
        baseline_alerts={"fixed_threshold": False, "moving_average": False, "seasonal_naive": False},
    ))

    # S20: STL seasonal series with abrupt -38% drop
    s_stl = generate_ar1_seasonal_series(seed=seed + 113, n_days=45, base_level=22000.0, daily_trend=60.0, noise_rel=0.03)
    s_stl[41]["value"] = s_stl[41]["value"] * 0.62
    stl_pre_fps = []
    stl_post_alerts = []
    for idx in range(36, len(s_stl)):
        hist_vals = [x["value"] for x in s_stl[:idx]]
        val = s_stl[idx]["value"]
        st_stl, fcast, sigma, _, _, z = detect.stl_band(hist_vals, val, k_fail=3.5, k_warn=2.5, season_len=7)
        if st_stl in ("WARN", "FAIL"):
            if idx < 41:
                stl_pre_fps.append((s_stl[idx]["day"], st_stl, round(z, 2)))
            else:
                stl_post_alerts.append((s_stl[idx]["day"], st_stl, round(z, 2)))
    b_alerts = _eval_univariate_baselines([x["value"] for x in s_stl], 36)
    breach_ts = iso_at(s_stl[41]["day"], "05:05:00")
    results.append(_record(
        scenario_id="S20", group="Volume",
        business_case="Sut giam 38% tren chuoi mua vu + xu huong bang STL",
        priority="P2", input_summary="45 ngay chuoi mua vu + xu huong, ngay 42 giam 38%",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=iso_at(stl_post_alerts[0][0], "05:05:00") if stl_post_alerts else None, deadline=None,
        method_used="STL", capability_class="D. Forecasting + B. Anomaly detection",
        expected_outcome="STL phat hien ngay tai ngay 42",
        actual_outcome=f"Post-anomaly={stl_post_alerts[:2]}; pre-anomaly FPs={len(stl_pre_fps)}" if stl_post_alerts else "Missed",
        alerted=bool(stl_post_alerts), alert_count=len(stl_post_alerts) + len(stl_pre_fps),
        deviation_reason=(
            f"Reactive 1-step detection; ghi nhan {len(stl_pre_fps)} canh bao som gia truoc ngay 42 do STL dung phan du in-sample (detect.py:210)"
            if stl_pre_fps else "Reactive detection tren sai so du bao 1 buoc"
        ),
        baseline_alerts=b_alerts,
    ))

    # ------------------------------------------------------------------
    # 9. DISTRIBUTION DRIFT (S21, S22)
    # ------------------------------------------------------------------
    cat_s = generate_categorical_series(seed=seed + 114, n_days=35)
    cat_drift = [dict(x, counts=dict(x["counts"])) for x in cat_s]
    cat_drift[29]["counts"] = {"A": 3600, "B": 6000, "C": 3600, "D": 6800}  # 2026-08-30 (non-holiday) major PSI shift
    eng = _new_engine()
    try:
        for x in cat_drift:
            _ingest(eng, "raw_giao_dich", "category_distribution", x["day"], iso_at(x["day"], "05:25:00"),
                    column_name="loai_giao_dich", payload=x["counts"])
        eng.replay(now=iso_at(cat_drift[-1]["day"], "12:00:00"), refresh_ml=False)
        rows = [dict(r) for r in eng.con.execute(
            "SELECT * FROM result WHERE monitor_id='LW09.raw.loai_giao_dich.psi' AND observed_for>=? ORDER BY collected_at",
            (cat_drift[27]["day"],),
        ).fetchall()]
    finally:
        _close_engine(eng)
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    breach_ts = iso_at(cat_drift[29]["day"], "05:25:00")
    results.append(_record(
        scenario_id="S21", group="Distribution drift",
        business_case="Dich chuyen manh phan phoi loai_giao_dich (A giam 42%->18%, D tang 10%->34%)",
        priority="P2", input_summary="35 ngay phan phoi 4 nhom, ngay 30 (2026-08-30) doi ty trong manh",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="PSI", capability_class="B. Anomaly detection",
        expected_outcome="FAIL/WARN PSI >= 0.25 tai ngay 30",
        actual_outcome=f"{pos[0]['status']} PSI={round(pos[0]['value'], 4)}" if pos else "Missed",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="Reactive distribution drift sau nap" if pos else "Missed",
    ))

    # S22: Normal control + unseen rare category (<1% share) edge case
    cat_rare = [dict(x, counts=dict(x["counts"])) for x in cat_s]
    cat_rare[32]["counts"]["NEW_INVALID_CODE"] = 120  # 0.6% < 1% -> merged into 'Khac' and dropped when oe==0!
    eng = _new_engine()
    try:
        for x in cat_rare:
            _ingest(eng, "raw_giao_dich", "category_distribution", x["day"], iso_at(x["day"], "05:25:00"),
                    column_name="loai_giao_dich", payload=x["counts"])
        eng.replay(now=iso_at(cat_rare[-1]["day"], "05:25:00"), refresh_ml=False)
        rows = [dict(r) for r in eng.con.execute(
            "SELECT * FROM result WHERE monitor_id='LW09.raw.loai_giao_dich.psi' AND observed_for>=? ORDER BY collected_at",
            (cat_rare[28]["day"],),
        ).fetchall()]
    finally:
        _close_engine(eng)
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    results.append(_record(
        scenario_id="S22", group="Distribution drift",
        business_case="Doi chung nhieu nhe + phat sinh ma la hiem <1% trong PSI",
        priority=None, input_summary="35 ngay phan phoi on dinh, ngay 33 them 120 dong (0.6%) ma moi",
        ground_truth="normal", anomaly_start=None, actual_breach_at=None,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="PSI", capability_class="B. Anomaly detection",
        expected_outcome="0 FP (nhung luu y detect.py:59 bo qua nhom 'Khac' mot phia)",
        actual_outcome=f"{len(pos)} alerts (max PSI={round(max((r['value'] or 0) for r in rows), 4) if rows else 0})",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="False positive" if pos else "Ghi nhan: ma moi <1% bi bo qua tai detect.py:59 do khong smoothing epsilon",
    ))

    # ------------------------------------------------------------------
    # 10. SCHEMA DRIFT (S23, S24)
    # ------------------------------------------------------------------
    base_schema = {"id": "bigint", "so_dinh_danh": "varchar(12)", "so_tien": "decimal(18,2)", "ma_tinh": "varchar(4)"}
    broken_schema = {"id": "bigint", "so_dinh_danh": "varchar(12)", "so_tien": "varchar(64)"}  # dropped ma_tinh + type change
    eng = _new_engine()
    try:
        _ingest(eng, "raw_giao_dich", "schema_snapshot", "2026-09-01", iso_at("2026-09-01", "05:00:00"), payload=base_schema)
        _ingest(eng, "raw_giao_dich", "schema_snapshot", "2026-09-02", iso_at("2026-09-02", "05:00:00"), payload=broken_schema)
        eng.replay(now=iso_at("2026-09-02", "05:00:00"), refresh_ml=False)
        rows = [dict(r) for r in eng.con.execute(
            "SELECT * FROM result WHERE monitor_id='SC.raw.schema' AND observed_for='2026-09-02'"
        ).fetchall()]
    finally:
        _close_engine(eng)
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    breach_ts = iso_at("2026-09-02", "05:00:00")
    results.append(_record(
        scenario_id="S23", group="Schema drift",
        business_case="Breaking schema change: xoa cot ma_tinh va doi kieu so_tien",
        priority="P1", input_summary="Snapshot ngay 2 xoa ma_tinh, doi so_tien decimal->varchar",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="STATE_DIFF", capability_class="A. Rule validation",
        expected_outcome="FAIL P1 ngay tai snapshot ngay 2",
        actual_outcome=f"{pos[0]['status']} {pos[0]['detail']}" if pos else "Missed",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="Reactive structural diff" if pos else "Missed P1",
    ))

    # S24: Benign backwards-compatible additive column -> control test exposing STATE_DIFF FP!
    additive_schema = dict(base_schema, ghi_chu_bo_sung="varchar(255)")
    eng = _new_engine()
    try:
        _ingest(eng, "raw_giao_dich", "schema_snapshot", "2026-09-01", iso_at("2026-09-01", "05:00:00"), payload=base_schema)
        _ingest(eng, "raw_giao_dich", "schema_snapshot", "2026-09-02", iso_at("2026-09-02", "05:00:00"), payload=additive_schema)
        eng.replay(now=iso_at("2026-09-02", "05:00:00"), refresh_ml=False)
        rows = [dict(r) for r in eng.con.execute(
            "SELECT * FROM result WHERE monitor_id='SC.raw.schema' AND observed_for='2026-09-02'"
        ).fetchall()]
    finally:
        _close_engine(eng)
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    results.append(_record(
        scenario_id="S24", group="Schema drift",
        business_case="Doi chung them cot nullable tuong thich nguoc (ghi_chu_bo_sung)",
        priority=None, input_summary="Snapshot ngay 2 chi them 1 cot moi khong pha vo downstream",
        ground_truth="normal", anomaly_start=None, actual_breach_at=None,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="STATE_DIFF", capability_class="A. Rule validation",
        expected_outcome="Khong nen bao FAIL P1 cho additive column lanh tinh",
        actual_outcome=f"{pos[0]['status']} {pos[0]['detail']}" if pos else "PASS",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="False positive: detect.state_diff() coi moi 'added' la changed=True -> bao FAIL P1 (detect.py:113, engine.py:788)" if pos else "",
    ))

    # ------------------------------------------------------------------
    # 11. PIPELINE PERFORMANCE (S25, S26)
    # ------------------------------------------------------------------
    s_rt = generate_ar1_seasonal_series(seed=seed + 115, n_days=68, base_level=55.0, noise_rel=0.05)
    drift_start_idx = 38
    breach_idx = None
    for i in range(drift_start_idx, len(s_rt)):
        s_rt[i]["value"] += 3.8 * (i - drift_start_idx + 1)
        if breach_idx is None and s_rt[i]["value"] >= 120.0:
            breach_idx = i
    pts = [(x["day"], iso_at(x["day"], "04:40:00"), x["value"], None) for x in s_rt]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="", metric="job_runtime", segment_key="",
        points=pts, monitor_id_filter="LW05.raw.job_runtime_cusum", eval_from_day=s_rt[drift_start_idx]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([x["value"] for x in s_rt], drift_start_idx, lo_fixed=0.0, hi_fixed=120.0)
    breach_ts = iso_at(s_rt[breach_idx]["day"], "04:40:00") if breach_idx is not None else None
    results.append(_record(
        scenario_id="S25", group="Pipeline performance",
        business_case="Tang dan thoi gian chay ETL (+3.8 phut/ngay) truoc khi vuot nguong 120 phut",
        priority="P2", input_summary="68 ngay job_runtime ~55p, tang dan tu ngay 39, vuot 120p tai ngay " + str((breach_idx or 0) + 1),
        ground_truth="anomaly", anomaly_start=iso_at(s_rt[drift_start_idx]["day"], "04:40:00"),
        actual_breach_at=breach_ts, first_alert_at=pos[0]["collected_at"] if pos else None,
        deadline=breach_ts, method_used="CUSUM", capability_class="C. Trend detection",
        expected_outcome="CUSUM phat hien truoc khi job_runtime vuot 120 phut (lead_time > 0)",
        actual_outcome=f"WARN tai {pos[0]['observed_for']} (val={pos[0]['value']:.1f}p)" if pos else "Missed",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="" if (pos and breach_ts and pos[0]["collected_at"] < breach_ts) else "CUSUM phat hien tre hoac bo sot",
        baseline_alerts=b_alerts,
    ))

    job_vals = [1.0] * 35
    job_vals[31] = 0.0
    dates35 = make_dates("2026-08-01", 35)
    pts = [(d, iso_at(d, "04:50:00"), v, None) for d, v in zip(dates35, job_vals)]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="", metric="job_status", segment_key="",
        points=pts, monitor_id_filter="LP01.raw.job_status", eval_from_day=dates35[29],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines(job_vals, 29, lo_fixed=1.0, hi_fixed=1.0)
    breach_ts = iso_at(dates35[31], "04:50:00")
    results.append(_record(
        scenario_id="S26", group="Pipeline performance",
        business_case="Job ETL chet dot ngot (job_status=0) tren bang Tier 1",
        priority="P1", input_summary="35 ngay job_status=1, ngay 32 roi ve 0",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=iso_at(dates35[31], "05:00:00"),
        method_used="RULE", capability_class="A. Rule validation",
        expected_outcome="FAIL P1 ngay tai ngay 32",
        actual_outcome=f"{pos[0]['status']} val={pos[0]['value']}" if pos else "Missed",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="Reactive rule sau khi job that bai" if pos else "Missed P1",
        baseline_alerts=b_alerts,
    ))

    # ------------------------------------------------------------------
    # 12. SLA PREDICTION (S27, S28, S29) — TRUE PREDICTIVE EARLY WARNING!
    # ------------------------------------------------------------------
    # S27: Linear slow batch -> ETA warns at 02:30/03:30 BEFORE 05:00 deadline!
    # Per engine.py:739 (deadline_day_offset=1), batch for business day 2026-08-20 runs morning of 2026-08-21 with deadline 05:00.
    eng = _new_engine()
    try:
        hist_dates = make_dates("2026-07-31", 20)
        for d in hist_dates:
            _ingest(eng, "raw_giao_dich", "rows_inserted", d, iso_at(d, "04:30:00"), value=1_000_000.0)
        obs_day = "2026-08-20"
        run_day = "2026-08-21"
        deadline_ts = iso_at(run_day, "05:00:00")
        # Slow linear rate = 42 rows/s -> finishes ~07:36 (156 min late); checkpoints at 01:30, 02:30, 03:30
        checkpoints = [
            ("01:30:00", 75_600.0, 42.0),
            ("02:30:00", 226_800.0, 42.0),
            ("03:30:00", 378_000.0, 42.0),
        ]
        for hhmm, loaded, rate in checkpoints:
            _ingest(eng, "raw_giao_dich", "load_progress", obs_day, iso_at(run_day, hhmm),
                    value=loaded, payload={"rate": rate, "expected_total": 1_000_000.0})
        eng.replay(now=iso_at(run_day, "03:30:00"), refresh_ml=False)
        rows = [dict(r) for r in eng.con.execute(
            "SELECT * FROM result WHERE monitor_id='LW04.raw.eta' AND observed_for=? ORDER BY collected_at",
            (obs_day,),
        ).fetchall()]
        incs = [dict(r) for r in eng.con.execute("SELECT * FROM incident WHERE table_name='raw_giao_dich'").fetchall()]
    finally:
        _close_engine(eng)
    # LW04.raw.eta requires consecutive_n=2 to open incident!
    inc_ts = incs[0]["opened_at"] if incs else None
    results.append(_record(
        scenario_id="S27", group="SLA prediction",
        business_case="Batch chay cham tuyen tinh (42 rows/s), du bao tre SLA 05:00 tu 02:30",
        priority="P1", input_summary="expected=1M rows, rate=42/s, checkpoints 01:30/02:30/03:30, deadline 05:00",
        ground_truth="anomaly", anomaly_start=iso_at(run_day, "01:00:00"),
        actual_breach_at=deadline_ts, first_alert_at=inc_ts,
        deadline=deadline_ts, method_used="ETA", capability_class="E. Predictive early warning",
        expected_outcome="Mo incident canh bao som TRUOC 05:00 (lead_time = +150 phut tai 02:30 sau 2 ky lien tiep)",
        actual_outcome=f"Incident mo luc {inc_ts} ({len(rows)} checkpoints)" if inc_ts else "Khong mo incident",
        alerted=bool(inc_ts), alert_count=len(incs),
        deviation_reason="" if (inc_ts and inc_ts < deadline_ts) else "Khong canh bao truoc deadline",
        baseline_alerts={"fixed_threshold": False, "moving_average": False, "seasonal_naive": False},
    ))

    # S28: Non-linear tail-slow batch (runs fast 01:00..02:30 then slows 3.2x in final 35% -> breaches 05:00!)
    # Compare Linear ETA vs MLEtaPredictor trained walk-forward on 20 past non-linear batches!
    nl_batches = generate_batch_progress_history(seed=seed + 116, n_batches=24, expected_rows=1_000_000.0, nonlinear_tail=True)
    train_batches = nl_batches[:20]
    test_batch = nl_batches[20]
    train_samples = []
    for b in train_batches:
        for cp in b["checkpoints"][:-1]:
            train_samples.append({
                "batch_id": b["batch_id"],
                "elapsed_min": cp["elapsed_min"],
                "progress_pct": cp["loaded"] / max(cp["total"], 1.0),
                "remaining_rows": max(0.0, cp["total"] - cp["loaded"]),
                "rate_per_s": cp["rate_per_s"],
                "is_weekend": cp["is_weekend"],
                "actual_remaining_min": cp["actual_remaining_min"],
            })
    ml_eta = ml_layer.MLEtaPredictor(min_batches=10).fit(train_samples)
    # Check at early checkpoint (elapsed=90 min, 02:30) BEFORE slowdown starts, with deadline = 240 min (05:00)
    early_cp = test_batch["checkpoints"][2]  # 02:30 (90 min elapsed)
    actual_finish = test_batch["finish_min"]  # > 240 min if slow tail pushes past 05:00
    # Adjust deadline to make test_batch a genuine breach by ~35 min if needed
    deadline_min = actual_finish - 35.0
    deadline_dt = datetime.fromisoformat(f"{test_batch['batch_id']}T01:00:00+07:00") + timedelta(minutes=deadline_min)
    deadline_iso = deadline_dt.isoformat(timespec="seconds")
    lin_rem = (early_cp["total"] - early_cp["loaded"]) / max(early_cp["rate_per_s"], 1e-6) / 60.0
    lin_warns_early = (early_cp["elapsed_min"] + lin_rem) > deadline_min
    now_dt = datetime.fromisoformat(early_cp["collected_at"])
    ml_eta_dt = ml_eta.predict_eta(
        now_dt, early_cp["elapsed_min"], early_cp["total"], early_cp["loaded"],
        early_cp["rate_per_s"], early_cp["is_weekend"],
    )
    ml_rem = (ml_eta_dt - now_dt).total_seconds() / 60.0 if ml_eta_dt is not None else None
    ml_warns_early = (ml_rem is not None) and ((early_cp["elapsed_min"] + ml_rem) > deadline_min)
    results.append(_record(
        scenario_id="S28", group="SLA prediction",
        business_case="Batch phi tuyen (nhanh dau, cham 3.2x cuoi): Linear ETA vs MLEtaPredictor tai 02:30",
        priority="P1", input_summary=f"Train 20 batch phi tuyen; test tai elapsed={early_cp['elapsed_min']}p, actual_finish={actual_finish:.0f}p > deadline={deadline_min:.0f}p",
        ground_truth="anomaly", anomaly_start=iso_at(test_batch["batch_id"], "01:00:00"),
        actual_breach_at=deadline_iso,
        first_alert_at=early_cp["collected_at"] if ml_warns_early else (early_cp["collected_at"] if lin_warns_early else None),
        deadline=deadline_iso,
        method_used="MLEtaPredictor" if ml_warns_early else "ETA",
        capability_class="E. Predictive early warning",
        expected_outcome="MLEtaPredictor canh bao som khi Linear ETA bi lac quan qua muc",
        actual_outcome=f"Linear ETA={early_cp['elapsed_min']+lin_rem:.1f}p (warn={lin_warns_early}); ML ETA={(early_cp['elapsed_min']+ml_rem) if ml_rem is not None else -1:.1f}p (active={ml_eta.active}, warn={ml_warns_early})",
        alerted=bool(ml_warns_early or lin_warns_early), alert_count=1 if (ml_warns_early or lin_warns_early) else 0,
        deviation_reason="" if ml_warns_early else "Linear ETA bi lac quan tren batch phi tuyen; ML ETA chua canh bao som tai moc nay",
        baseline_alerts={"fixed_threshold": False, "moving_average": False, "seasonal_naive": False},
    ))

    # S29: On-time normal batch control -> ETA must NOT false alarm
    eng = _new_engine()
    try:
        for d in make_dates("2026-07-31", 20):
            _ingest(eng, "raw_giao_dich", "rows_inserted", d, iso_at(d, "04:30:00"), value=1_000_000.0)
        obs_day = "2026-08-20"
        run_day = "2026-08-21"
        for hhmm, loaded, rate in [("01:30:00", 250_000.0, 125.0), ("02:30:00", 700_000.0, 125.0)]:
            _ingest(eng, "raw_giao_dich", "load_progress", obs_day, iso_at(run_day, hhmm),
                    value=loaded, payload={"rate": rate, "expected_total": 1_000_000.0})
        eng.replay(now=iso_at(run_day, "02:30:00"), refresh_ml=False)
        incs = [dict(r) for r in eng.con.execute("SELECT * FROM incident WHERE table_name='raw_giao_dich'").fetchall()]
    finally:
        _close_engine(eng)
    results.append(_record(
        scenario_id="S29", group="SLA prediction",
        business_case="Doi chung batch dung han (rate=125 rows/s, xong truoc 03:30 < 05:00)",
        priority=None, input_summary="expected=1M rows, rate=125/s, ETA ~03:10 truoc deadline 05:00",
        ground_truth="normal", anomaly_start=None, actual_breach_at=None,
        first_alert_at=incs[0]["opened_at"] if incs else None, deadline=iso_at(run_day, "05:00:00"),
        method_used="ETA", capability_class="E. Predictive early warning",
        expected_outcome="0 FP", actual_outcome=f"{len(incs)} incidents",
        alerted=bool(incs), alert_count=len(incs),
        deviation_reason="False positive ETA" if incs else "",
    ))

    # ------------------------------------------------------------------
    # 13. STORAGE CAPACITY (S30, S31) — TRUE PREDICTIVE EARLY WARNING!
    # ------------------------------------------------------------------
    st_lin = generate_storage_series(seed=seed + 117, n_days=48, start_bytes=1.18e12, mode="linear", daily_growth=1.8e10)
    breach_idx = next((i for i, x in enumerate(st_lin) if x["value"] >= 2.0e12), len(st_lin) - 1)
    pts = [(x["day"], iso_at(x["day"], "06:00:00"), x["value"], None) for x in st_lin]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="", metric="storage_bytes", segment_key="",
        points=pts, monitor_id_filter="LW11.raw.storage", eval_from_day=st_lin[5]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([x["value"] for x in st_lin], 5, lo_fixed=0.0, hi_fixed=2.0e12)
    breach_ts = iso_at(st_lin[breach_idx]["day"], "06:00:00")
    results.append(_record(
        scenario_id="S30", group="Storage capacity",
        business_case="Tang truong dung luong tuyen tinh (+18GB/ngay) tien toi nguong 2TB",
        priority="P2", input_summary="48 ngay storage_bytes tu 1.18TB, cham 2TB tai ngay " + str(breach_idx + 1),
        ground_truth="anomaly", anomaly_start=iso_at(st_lin[0]["day"], "06:00:00"),
        actual_breach_at=breach_ts, first_alert_at=pos[0]["collected_at"] if pos else None,
        deadline=breach_ts, method_used="DAYS_LEFT", capability_class="E. Predictive early warning",
        expected_outcome="WARN <14 ngay va FAIL <3 ngay TRUOC khi day 2TB (lead_time > 10 ngay)",
        actual_outcome=f"{pos[0]['status']} tai {pos[0]['observed_for']} (days_left={round(pos[0]['score'] or 0, 1)})" if pos else "Missed",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="" if (pos and pos[0]["collected_at"] < breach_ts) else "Khong du bao truoc khi day dia",
        baseline_alerts=b_alerts,
    ))

    # S31: Exponential storage growth -> tests DAYS_LEFT linear slope lag!
    st_exp = generate_storage_series(seed=seed + 118, n_days=40, start_bytes=0.95e12, mode="exp", exp_rate=0.025)
    breach_idx = next((i for i, x in enumerate(st_exp) if x["value"] >= 2.0e12), len(st_exp) - 1)
    pts = [(x["day"], iso_at(x["day"], "06:00:00"), x["value"], None) for x in st_exp]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="", metric="storage_bytes", segment_key="",
        points=pts, monitor_id_filter="LW11.raw.storage", eval_from_day=st_exp[5]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    breach_ts = iso_at(st_exp[breach_idx]["day"], "06:00:00")
    lead_days = (_minutes_between(pos[0]["collected_at"], breach_ts) / 1440.0) if pos else 0.0
    results.append(_record(
        scenario_id="S31", group="Storage capacity",
        business_case="Tang truong dung luong ham mu (+2.5%/ngay) tien toi 2TB (stress DAYS_LEFT)",
        priority="P2", input_summary="40 ngay tang ham mu tu 0.95TB, cham 2TB tai ngay " + str(breach_idx + 1),
        ground_truth="anomaly", anomaly_start=iso_at(st_exp[0]["day"], "06:00:00"),
        actual_breach_at=breach_ts, first_alert_at=pos[0]["collected_at"] if pos else None,
        deadline=breach_ts, method_used="DAYS_LEFT", capability_class="E. Predictive early warning",
        expected_outcome="Du bao truoc khi day 2TB (ghi nhan muc lac quan do hoi quy tuyen tinh)",
        actual_outcome=f"{pos[0]['status']} truoc {lead_days:.1f} ngay (expected ~14 ngay neu tuyen tinh)" if pos else "Missed",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason=f"OLS tuyen tinh uoc tinh tre hon tang truong mu (lead={lead_days:.1f} ngay vs nguong WARN 14 ngay)" if pos else "Missed",
    ))

    # ------------------------------------------------------------------
    # 14. LINEAGE PROPAGATION (S32, S33)
    # ------------------------------------------------------------------
    eng = _new_engine()
    try:
        # Cascade on same day: raw_giao_dich FAIL -> stg_giao_dich FAIL -> mart_bao_cao_ngay FAIL
        d_cas = "2026-09-10"
        _ingest(eng, "raw_giao_dich", "duplicate_count", d_cas, iso_at(d_cas, "05:00:00"), column_name="khoa", value=55.0)
        _ingest(eng, "stg_giao_dich", "join_ratio", d_cas, iso_at(d_cas, "05:10:00"), segment_key="join_dvhc", value=1.45)
        _ingest(eng, "mart_bao_cao_ngay", "recon_diff", d_cas, iso_at(d_cas, "05:20:00"), column_name="so_tien", value=0.04)
        eng.replay(now=iso_at(d_cas, "05:25:00"), refresh_ml=False)
        incs = [dict(r) for r in eng.con.execute("SELECT * FROM incident ORDER BY id").fetchall()]
        notifs = [dict(r) for r in eng.con.execute("SELECT * FROM notification ORDER BY rowid").fetchall()]
    finally:
        _close_engine(eng)
    roots = [i for i in incs if i["parent_id"] is None]
    children = [i for i in incs if i["parent_id"] is not None]
    dup_notifs = max(0, len(notifs) - 1)
    breach_ts = iso_at(d_cas, "05:00:00")
    results.append(_record(
        scenario_id="S32", group="Lineage propagation",
        business_case="Lan truyen loi 3 tang raw_giao_dich -> stg_giao_dich -> mart_bao_cao_ngay",
        priority="P1", input_summary="3 bang thuoc cung lineage loi lien tiep trong 20 phut",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=roots[0]["opened_at"] if roots else None, deadline=None,
        method_used="RULE+LINEAGE", capability_class="F. Root cause analysis (structural)",
        expected_outcome="1 root incident + 2 child incident, chi 1 notification (0 duplicate storm)",
        actual_outcome=f"roots={len(roots)}, children={len(children)}, notifications={len(notifs)}",
        alerted=bool(roots), alert_count=len(notifs), duplicate_alert_count=dup_notifs,
        deviation_reason="" if (len(roots) == 1 and len(children) == 2 and len(notifs) == 1) else "Sai nhom lineage hoac gui trung thong bao",
    ))

    # S33: Unrelated clean table control (monotonic cumulative row_count = cumsum of daily inserts)
    s_log_inc = generate_ar1_seasonal_series(seed=seed + 119, n_days=40, base_level=4000.0, noise_rel=0.035)
    cum = 80000.0
    pts = []
    for x in s_log_inc:
        cum += x["value"]
        pts.append((x["day"], iso_at(x["day"], "05:00:00"), round(cum, 2), None))
    rows, _ = _run_engine_series_monitor(
        table="log_truy_cap", column="", metric="row_count", segment_key="",
        points=pts, monitor_id_filter="VO.log.row_count_delta", eval_from_day=s_log_inc[34]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    results.append(_record(
        scenario_id="S33", group="Lineage propagation",
        business_case="Doi chung bang doc lap khong nam trong lineage (log_truy_cap on dinh)",
        priority=None, input_summary="40 ngay log_truy_cap tang deu +4000/ngay (delta on dinh)",
        ground_truth="normal", anomaly_start=None, actual_breach_at=None,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="MAD", capability_class="B. Anomaly detection",
        expected_outcome="0 FP", actual_outcome=f"{len(pos)} alerts",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="False positive" if pos else "",
    ))

    # ------------------------------------------------------------------
    # 15. DATA RECONCILIATION (S34, S35)
    # ------------------------------------------------------------------
    r_rec = generate_rate_series(seed=seed + 120, n_days=40, base_rate=0.0012, noise_sd=0.0004)
    r_rec_err = [dict(x) for x in r_rec]
    r_rec_err[37]["value"] = 0.032  # > 0.005
    pts = [(x["day"], iso_at(x["day"], "05:35:00"), x["value"], None) for x in r_rec_err]
    rows, _ = _run_engine_series_monitor(
        table="mart_bao_cao_ngay", column="so_tien", metric="recon_diff", segment_key="",
        points=pts, monitor_id_filter="DQ06.mart.recon_so_tien", eval_from_day=r_rec_err[34]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([x["value"] for x in r_rec_err], 34, lo_fixed=-0.005, hi_fixed=0.005)
    breach_ts = iso_at(r_rec_err[37]["day"], "05:35:00")
    results.append(_record(
        scenario_id="S34", group="Data reconciliation",
        business_case="Lech doi soat tong so_tien nguon-dich 3.2% (> nguong 0.5%)",
        priority="P1", input_summary="40 ngay recon_diff ~0.12%, ngay 38 lech 3.2%",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="RULE", capability_class="A. Rule validation",
        expected_outcome="FAIL P1 ngay tai ngay 38",
        actual_outcome=f"{pos[0]['status']} val={pos[0]['value']:.4f}" if pos else "Missed",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="Reactive reconciliation sau khi mart da tong hop" if pos else "Missed P1",
        baseline_alerts=b_alerts,
    ))

    pts_ok = [(x["day"], iso_at(x["day"], "05:35:00"), min(x["value"], 0.003), None) for x in r_rec]
    rows, _ = _run_engine_series_monitor(
        table="mart_bao_cao_ngay", column="so_tien", metric="recon_diff", segment_key="",
        points=pts_ok, monitor_id_filter="DQ06.mart.recon_so_tien", eval_from_day=r_rec[34]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([p[2] for p in pts_ok], 34, lo_fixed=-0.005, hi_fixed=0.005)
    results.append(_record(
        scenario_id="S35", group="Data reconciliation",
        business_case="Doi chung sai lech doi soat trong nguong cho phep (<= 0.3%)",
        priority=None, input_summary="40 ngay recon_diff <= 0.003 (< 0.005)",
        ground_truth="normal", anomaly_start=None, actual_breach_at=None,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="RULE", capability_class="A. Rule validation",
        expected_outcome="0 FP", actual_outcome=f"{len(pos)} alerts",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="False positive" if pos else "",
        baseline_alerts=b_alerts,
    ))

    # ------------------------------------------------------------------
    # 16. STRESS BLIND-SPOT SCENARIOS (S36, S37) — Real current-engine gaps
    # ------------------------------------------------------------------
    # S36 (Freshness/Volume P1 blind spot on holiday): real -60% rows drop on 2026-09-01 (holidays.csv)
    s_hol = generate_ar1_seasonal_series(seed=seed + 121, n_days=66, base_level=45000.0, noise_rel=0.03, start_date="2026-07-01")
    hol_idx = next(i for i, x in enumerate(s_hol) if x["day"] == "2026-09-01")
    s_hol[hol_idx]["value"] = s_hol[hol_idx]["value"] * 0.35  # severe -65% P1 outage on holiday!
    pts = [(x["day"], iso_at(x["day"], "05:05:00"), x["value"], None) for x in s_hol]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        points=pts, monitor_id_filter="LW01.raw.rows_inserted", eval_from_day="2026-09-01",
    )
    pos = [r for r in rows if r["observed_for"] == "2026-09-01" and r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    hol_st = next((r["status"] for r in rows if r["observed_for"] == "2026-09-01"), "N/A")
    b_alerts = _eval_univariate_baselines([x["value"] for x in s_hol[: hol_idx + 1]], hol_idx)
    breach_ts = iso_at("2026-09-01", "05:05:00")
    results.append(_record(
        scenario_id="S36", group="Volume",
        business_case="Su co sut giam 65% ban ghi (P1) xay ra dung ngay le 2026-09-01 (holidays.csv)",
        priority="P1", input_summary="66 ngay rows_inserted, ngay le 2026-09-01 sut 65% so voi binh thuong",
        ground_truth="anomaly", anomaly_start=breach_ts, actual_breach_at=breach_ts,
        first_alert_at=pos[0]["collected_at"] if pos else None, deadline=None,
        method_used="MAD", capability_class="B. Anomaly detection",
        expected_outcome="Phat hien sut giam nghiem trong 65% du la ngay le (can mo hinh ngay le rieng thay vi SKIP)",
        actual_outcome=f"day=2026-09-01 status={hol_st} (BO SOT P1 do excluded=1)" if not pos else f"{pos[0]['status']}",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="Diem mu ngay le: engine.py:580-581 SKIP toan bo monitor thong ke khi excluded=1" if not pos else "",
        baseline_alerts=b_alerts,
    ))

    # S37 (Volume slow boiling-frog drift on MAD-only rows_inserted — no CUSUM monitor configured)
    s_frog = generate_ar1_seasonal_series(seed=seed + 122, n_days=85, base_level=45000.0, noise_rel=0.035)
    frog_start = 42
    breach_idx = None
    for i in range(frog_start, len(s_frog)):
        # Slow -0.8% compounding daily bleed -> drops >30% over 42 days without any single-day cliff
        factor = (1.0 - 0.008) ** (i - frog_start + 1)
        s_frog[i]["value"] = s_frog[i]["value"] * factor
        if breach_idx is None and factor <= 0.75:
            breach_idx = i
    pts = [(x["day"], iso_at(x["day"], "05:05:00"), x["value"], None) for x in s_frog]
    rows, _ = _run_engine_series_monitor(
        table="raw_giao_dich", column="", metric="rows_inserted", segment_key="",
        points=pts, monitor_id_filter="LW01.raw.rows_inserted", eval_from_day=s_frog[frog_start]["day"],
    )
    pos = [r for r in rows if r["mode"] == "ACTIVE" and r["status"] in ("WARN", "FAIL")]
    b_alerts = _eval_univariate_baselines([x["value"] for x in s_frog], frog_start)
    breach_ts = iso_at(s_frog[breach_idx]["day"], "05:05:00") if breach_idx is not None else None
    results.append(_record(
        scenario_id="S37", group="Volume",
        business_case="Troi cham volume -0.8%/ngay (boiling frog, giam >25% sau 36 ngay) tren MAD-only rows_inserted",
        priority="P2", input_summary="85 ngay rows_inserted, giam cham -0.8%/ngay tu ngay 43, vuot -25% tai ngay " + str((breach_idx or 0) + 1),
        ground_truth="anomaly", anomaly_start=iso_at(s_frog[frog_start]["day"], "05:05:00"),
        actual_breach_at=breach_ts, first_alert_at=pos[0]["collected_at"] if pos else None,
        deadline=breach_ts, method_used="MAD", capability_class="B. Anomaly detection",
        expected_outcome="Phat hien suy giam tich luy >25% (thieu monitor CUSUM cho rows_inserted trong monitors.csv)",
        actual_outcome=f"{len(pos)} alerts (MAD trung vi troi theo xu huong)" if not pos else f"{pos[0]['status']} tai {pos[0]['observed_for']}",
        alerted=bool(pos), alert_count=len(pos),
        deviation_reason="Diem mu drift cham: MAD cuon trung vi theo xu huong, trong khi monitors.csv chua cau hinh CUSUM cho rows_inserted" if not pos else "MAD chi bat muon sau khi da giam sau",
        baseline_alerts=b_alerts,
    ))

    return results
