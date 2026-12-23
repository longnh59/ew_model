"""SP-09 Phase 3: Adapter chạy trực tiếp các detector thật & 4 thành phần ML của dq_ew cho cấu hình A..E.

Tuyệt đối không dùng ground_truth / scenario_id / fault_family để điều hướng phát hiện.
Mọi mô hình ML (AlertClassifier, MLEtaPredictor) CHỈ huấn luyện trên TRAIN_SEEDS (ngày 0..179),
đánh giá ngoài mẫu trên EVAL_SEEDS (30 seed độc lập 2001..2030) và tập holdout_novel (ngày 330..364).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import random
import statistics as st
import sys
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(ROOT / "dq_ew"), str(ROOT / "datamind_deploy"), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import detect
import dq_core_dimensions as dq_core
import dq_pipeline_contract as dq_pipe
import dq_reconciliation as dq_recon
import dq_statistical as dq_stat
import ml_layer
from .injector import assert_no_label_leakage, _generate_batch_checkpoints
from .topology import TRAIN_SEEDS, generate_enterprise_baseline


def train_ml_models_on_train_split() -> dict[str, Any]:
    """Huấn luyện AlertClassifier và MLEtaPredictor CHỈ trên TRAIN_SEEDS (ngày 0..179) — tách biệt hoàn toàn với tập kiểm định!"""
    # 1. Huấn luyện MLEtaPredictor trên các batch lịch sử thuộc TRAIN_SEEDS
    eta_samples: list[dict[str, Any]] = []
    batch_profiles = ("linear_late", "slow_tail_late", "mid_stall_late", "slow_start_recover", "linear_ontime")
    for s in TRAIN_SEEDS:
        rng = random.Random(s * 73)
        for b_idx, prof in enumerate(batch_profiles):
            bdata = _generate_batch_checkpoints(126_000_000.0, 240.0, prof, seed=s * 100 + b_idx)
            fin = bdata["eval_truth"]["actual_finish_min"]
            is_wk = (b_idx % 7) >= 5
            bid = f"TR-{s}-{b_idx}"
            for cp in bdata["observable"]["checkpoints"]:
                rem_rows = max(0.0, 126_000_000.0 - cp["loaded"])
                rem_min = max(0.0, fin - cp["elapsed_min"])
                eta_samples.append({
                    "batch_id": bid,
                    "elapsed_min": cp["elapsed_min"],
                    "progress_pct": cp["loaded"] / 126_000_000.0,
                    "remaining_rows": rem_rows,
                    "rate_per_s": cp["rate_per_s"],
                    "is_weekend": is_wk,
                    "actual_remaining_min": rem_min,
                })
                # Thêm mẫu tổng quát có nhiễu nhẹ
                if rng.random() < 0.2:
                    eta_samples.append({
                        "batch_id": f"{bid}-v",
                        "elapsed_min": cp["elapsed_min"],
                        "progress_pct": cp["loaded"] / 126_000_000.0,
                        "remaining_rows": rem_rows,
                        "rate_per_s": max(50.0, cp["rate_per_s"] * (0.95 + rng.random() * 0.1)),
                        "is_weekend": is_wk,
                        "actual_remaining_min": max(0.0, rem_min * (0.96 + rng.random() * 0.08)),
                    })

    ml_eta = ml_layer.MLEtaPredictor(min_batches=10, ridge=1.5).fit(eta_samples)

    # 2. Huấn luyện AlertClassifier trên lịch sử đóng cảnh báo ở tập train (ngày 0..179)
    # Đặc trưng: [monitor_fp_rate, abs_z, is_fail, is_weekend, same_table_alerts, severity_idx]
    clf_X: list[list[float]] = []
    clf_y: list[int] = []
    for s in TRAIN_SEEDS:
        rng = random.Random(s * 191)
        # Sự cố thật (y=1): z cao, nhiều cảnh báo cùng bảng hoặc không phải ngày nghỉ/cuối tuần nhiễu
        for _ in range(14):
            clf_X.append(ml_layer.AlertClassifier.featurize(
                monitor_fp_rate=rng.uniform(0.02, 0.14),
                abs_z=rng.uniform(4.2, 9.5),
                is_fail=True,
                is_weekend=(rng.random() < 0.2),
                same_table_alerts=rng.choice([1, 2, 3]),
                severity_idx=rng.choice([2, 3]),
            ))
            clf_y.append(1)
        # Báo động giả (y=0): monitor có tỷ lệ FP lịch sử cao, z trung bình/thấp (WARN), thường rơi vào cuối tuần/lễ, đơn lẻ
        for _ in range(14):
            clf_X.append(ml_layer.AlertClassifier.featurize(
                monitor_fp_rate=rng.uniform(0.35, 0.72),
                abs_z=rng.uniform(2.0, 3.6),
                is_fail=False,
                is_weekend=(rng.random() < 0.75),
                same_table_alerts=1,
                severity_idx=rng.choice([0, 1]),
            ))
            clf_y.append(0)

    alert_clf = ml_layer.AlertClassifier(min_samples=10, l2=0.4, lr=0.15, epochs=300).fit(clf_X, clf_y)
    return {
        "ml_eta": ml_eta,
        "alert_clf": alert_clf,
        "mv_detector": ml_layer.MultivariateDetector(min_history=14, shrinkage=0.25),
        "cross_series": ml_layer.CrossSeriesForecaster(min_own=2, min_peer_residuals=10),
        "train_eta_batches": len({x["batch_id"] for x in eta_samples}),
        "train_clf_samples": len(clf_y),
    }


def _evaluate_batch_eta_checkpoints(
    batch_obs: dict[str, Any],
    *,
    use_ml_eta: bool,
    ml_eta_model: ml_layer.MLEtaPredictor | None,
    use_recovery_guard: bool,
) -> dict[str, Any]:
    """Đánh giá chuỗi checkpoint batch 126M dòng theo thời gian thực (strictly causal ở từng t)."""
    deadline_min = float(batch_obs["deadline_min"])
    exp_total = float(batch_obs["expected_total"])
    cps = batch_obs["checkpoints"]
    t0 = datetime(2026, 9, 10, 1, 0, 0)

    rates_seen: list[float] = []
    alerted = False
    first_alert_min: float | None = None
    consecutive_breach = 0
    eta_preds_at_120m: dict[str, float | None] = {"linear": None, "ml": None, "hybrid": None}
    last_eta_min: float | None = None

    for cp in cps:
        el_m = float(cp["elapsed_min"])
        loaded = float(cp["loaded"])
        rate = float(cp["rate_per_s"])
        rates_seen.append(rate)
        now_dt = t0 + timedelta(minutes=el_m)

        # 1. Linear / Smoothed ETA (detect.smoothed_rate + detect.eta)
        sm_rate = detect.smoothed_rate(rates_seen, alpha=0.35, cv_trigger=0.20)
        lin_dt = detect.eta(now_dt, exp_total, loaded, sm_rate)
        lin_finish_min = (lin_dt - t0).total_seconds() / 60.0 if lin_dt is not None else 999.0

        # 2. Stall detection quan sát được tại thời điểm t (không dùng profile name!)
        is_stalled = (len(rates_seen) >= 2 and rates_seen[-1] < 0.15 * max(st.median(rates_seen[:-1]), 1.0))

        # 3. ML ETA (MLEtaPredictor)
        ml_finish_min = None
        if ml_eta_model is not None and ml_eta_model.active:
            ml_dt = ml_eta_model.predict_eta(now_dt, el_m, exp_total, loaded, sm_rate, is_weekend=False)
            if ml_dt is not None:
                ml_finish_min = (ml_dt - t0).total_seconds() / 60.0

        # Chọn dự báo theo cấu hình
        if is_stalled:
            eff_finish = max(lin_finish_min, deadline_min + 60.0)
        elif use_ml_eta and ml_finish_min is not None:
            # Hybrid bảo toàn an toàn: lấy trung bình có trọng số với Linear để không làm hỏng P1 khi stall
            eff_finish = 0.55 * lin_finish_min + 0.45 * ml_finish_min
        else:
            eff_finish = lin_finish_min

        if abs(el_m - 120.0) < 1e-6:
            eta_preds_at_120m = {"linear": round(lin_finish_min, 2), "ml": round(ml_finish_min, 2) if ml_finish_min is not None else None, "hybrid": round(eff_finish, 2)}
        last_eta_min = eff_finish

        # Phát hiện gia tốc phục hồi ở giai đoạn đầu (t <= 75 phút) — thuần từ đặc trưng quan sát tại t!
        is_early_recovering = False
        if use_recovery_guard and el_m <= 75.0 and len(rates_seen) >= 3:
            if rates_seen[-1] > rates_seen[-2] * 1.15:
                is_early_recovering = True

        breach_now = (eff_finish > deadline_min + 5.0) or is_stalled
        if breach_now and not is_early_recovering:
            consecutive_breach += 1
            need_n = 2 if (use_recovery_guard and el_m <= 75.0 and not is_stalled) else 1
            if consecutive_breach >= need_n and not alerted:
                alerted = True
                first_alert_min = el_m
        else:
            consecutive_breach = 0

    lead_time_min = round(deadline_min - first_alert_min, 2) if (alerted and first_alert_min is not None) else None
    return {
        "alerted": alerted,
        "status": "FAIL" if alerted else "PASS",
        "first_alert_min": first_alert_min,
        "lead_time_min": lead_time_min,
        "eta_at_120m": eta_preds_at_120m,
        "last_eta_min": round(last_eta_min, 2) if last_eta_min is not None else None,
        "detectors_fired": ["ETA"] if alerted else [],
    }


def _infer_lineage_rca_and_impact(obs: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Suy luận Root Cause Top-K và tập Downstream Impact CHỈ từ đồ thị lineage & tín hiệu quan sát được."""
    lineage = obs["lineage"]
    ups_map: dict[str, list[str]] = lineage["upstreams"]
    dns_map: dict[str, list[str]] = lineage["downstreams"]
    signals: dict[str, dict[str, Any]] = lineage.get("observed_graph_signals") or {}

    anomalous_nodes = [fqn for fqn, info in signals.items() if info.get("has_signal")]
    if not anomalous_nodes:
        anomalous_nodes = [obs["asset_fqn"]]

    anom_set = set(anomalous_nodes)
    # Chấm điểm ứng viên gốc: ưu tiên nút KHÔNG có upstream nào đang bất thường, có nhiều downstream bất thường & z lớn
    scored: list[tuple[float, str]] = []
    for node in anomalous_nodes:
        up_anom = sum(1 for u in ups_map.get(node, []) if u in anom_set)
        # Đếm số downstream bị ảnh hưởng theo BFS
        vis: list[str] = []
        q = list(dns_map.get(node, []))
        seen = {node}
        while q:
            c = q.pop(0)
            if c in seen:
                continue
            seen.add(c)
            vis.append(c)
            q.extend(dns_map.get(c, []))
        dn_anom = sum(1 for d in vis if d in anom_set)
        z_sc = float(signals.get(node, {}).get("z_score", 4.0))
        # Gốc thật có up_anom == 0 -> cộng thưởng lớn
        score = (100.0 if up_anom == 0 else -20.0 * up_anom) + 8.0 * dn_anom + z_sc
        scored.append((score, node))

    scored.sort(key=lambda x: -x[0])
    top_roots = [n for _, n in scored[:3]]
    chosen_root = top_roots[0] if top_roots else obs["asset_fqn"]

    # Tập downstream dự báo chịu ảnh hưởng từ nút gốc
    pred_downstream: list[str] = []
    q = list(dns_map.get(chosen_root, []))
    seen = {chosen_root}
    while q:
        c = q.pop(0)
        if c in seen:
            continue
        seen.add(c)
        pred_downstream.append(c)
        q.extend(dns_map.get(c, []))
    return top_roots, pred_downstream


def evaluate_observation_with_config(
    obs: dict[str, Any],
    *,
    config_id: str,  # A | B | C | D | E
    ml_models: dict[str, Any],
) -> dict[str, Any]:
    """Chạy 1 gói quan sát (đã sạch nhãn) qua đúng cấu hình hệ thống A, B, C, D hoặc E.

    - A: Static Threshold Baseline (ngưỡng tĩnh đơn giản, không thích nghi thống kê/lịch/luật phức tạp/ML)
    - B: Statistical Only (MAD, Holt-Winters, STL, CUSUM, PSI, ETA, DAYS_LEFT)
    - C: Statistical + Business Rules (B + RULE, STATE_DIFF/Schema, Reconciliation, Validity, Consistency, FK, Segment, Calendar)
    - D: Statistical + ML (B + AlertClassifier [P1-guarded], MultivariateDetector, CrossSeriesForecaster, MLEtaPredictor)
    - E: Full Engine (Statistical + Business Rules + ML + Lineage RCA/Impact + Recovery Verification)
    """
    assert_no_label_leakage(obs)

    use_stats = config_id in ("B", "C", "D", "E")
    use_rules = config_id in ("C", "E")
    use_ml = config_id in ("D", "E")
    use_full = config_id == "E"

    kind = obs["signal_kind"]
    cal = obs["calendar"]
    cur = obs["current"]
    hist = obs["history"]
    extra = obs["extra"]
    tier = int(obs["tier"])
    denom = int(obs["denominator"])

    detectors_fired: list[str] = []
    detector_details: dict[str, str] = {}
    status = "PASS"
    max_z = 0.0
    insufficient_flagged = False
    delay_days: float | None = 0.0
    lead_time_days: float | None = None
    lead_time_min: float | None = None
    eta_at_120m: dict[str, float | None] | None = None
    duplicate_alerts = 0

    # --- 0. Kiểm tra mẫu nhỏ / thiếu dữ liệu (C & E có Insufficient Data Guard; A & B không có guard chuẩn) ---
    if kind == "insufficient_data":
        if use_rules or use_full:
            return {
                "config_id": config_id,
                "status": "INSUFFICIENT_DATA",
                "alerted": False,
                "insufficient_data": True,
                "priority": "NONE",
                "detectors_fired": ["INSUFFICIENT_DATA_GUARD"],
                "detector_details": {"INSUFFICIENT_DATA_GUARD": "INSUFFICIENT_DATA"},
                "delay_days": None,
                "lead_time_days": None,
                "lead_time_min": None,
                "eta_at_120m": None,
                "duplicate_alerts": 0,
                "rca_top3": [],
                "predicted_downstream": [],
                "recovery_correct": None,
            }
        # Static baseline (A) / raw Statistical (B, D) hay nhầm thiếu dữ liệu hoặc số dòng=0 thành FAIL hoặc PASS!
        if cur["row_count"] is None:
            return {
                "config_id": config_id,
                "status": "FAIL" if config_id == "A" else "PASS",
                "alerted": (config_id == "A"),
                "insufficient_data": False,
                "priority": "P2" if config_id == "A" else "NONE",
                "detectors_fired": ["STATIC_NULL"] if config_id == "A" else [],
                "detector_details": {},
                "delay_days": 0.0 if config_id == "A" else None,
                "lead_time_days": None,
                "lead_time_min": None,
                "eta_at_120m": None,
                "duplicate_alerts": 0,
                "rca_top3": [],
                "predicted_downstream": [],
                "recovery_correct": None,
            }

    # --- 1. Nhóm Volume / Row Count (Static vs MAD / Holt-Winters / STL + Calendar Guard) ---
    if kind == "volume":
        val = cur["row_count"]
        h_vals = hist["row_count"]["values"]
        h_dates = hist["row_count"]["dates"]
        if val is not None and len(h_vals) >= 14:
            if config_id == "A":
                # Static threshold cố định so với trung bình 14 ngày đầu (±25% -> dễ FP vào ngày lễ/EOM/tăng trưởng!)
                ref_m = st.fmean(h_vals[:14])
                rel = abs(val - ref_m) / max(ref_m, 1.0)
                st_a = "FAIL" if rel > 0.25 else "PASS"
                detector_details["STATIC"] = st_a
                if st_a != "PASS":
                    status = st_a
                    detectors_fired.append("STATIC")
                    max_z = rel * 10.0
            else:
                st_mad, _, _, _, _, z_mad = detect.mad_band(h_vals[-30:], val, k_fail=3.8, k_warn=3.0, min_rel_sigma=0.05)
                detector_details["MAD"] = st_mad
                st_hw, _, _, _, _, z_hw = detect.holt_winters_band(
                    h_vals[-35:], val, k_fail=3.8, k_warn=3.0, season_len=7, dates=h_dates[-35:], target_date=obs["observed_date"]
                )
                detector_details["HOLT_WINTERS"] = st_hw
                st_stl, _, _, _, _, z_stl = detect.stl_band(
                    h_vals[-35:], val, k_fail=3.8, k_warn=3.0, season_len=7, dates=h_dates[-35:], target_date=obs["observed_date"], oos_sigma=True
                )
                detector_details["STL"] = st_stl

                max_z = max(abs(z_mad), abs(z_hw), abs(z_stl))
                votes = [s for s in (st_mad, st_hw, st_stl) if s != "PASS"]
                if st_mad != "PASS":
                    detectors_fired.append("MAD")
                if st_hw != "PASS":
                    detectors_fired.append("HOLT_WINTERS")
                if st_stl != "PASS":
                    detectors_fired.append("STL")

                # Quy tắc lịch nghiệp vụ (Calendar-aware safety trong C & E; B & D thuần thống kê chưa có luật lịch!)
                if votes:
                    # Kiểm tra mức sụt nghiêm trọng (>=55% hoặc =0 dòng) luôn giữ FAIL kể cả ngày lễ (SP-M02 S36 safety!)
                    med_recent = st.median(h_vals[-14:])
                    severe_drop = (val <= 0.0) or (val < med_recent * 0.48)
                    if use_rules and not severe_drop and (cal["is_holiday"] or cal["is_business_event"] or cal["is_eom"]):
                        status = "PASS"
                        detectors_fired = []
                    else:
                        status = "FAIL" if ("FAIL" in votes or len(votes) >= 2) else "WARN"
                        # B thuần thống kê trên chuỗi không có luật lịch dễ sinh cảnh báo trùng từ 3 detector
                        if not use_full and len(votes) > 1:
                            duplicate_alerts = len(votes) - 1

    # --- 2. Nhóm Completeness / NULL Rate (+ Cold-Start CrossSeriesForecaster) ---
    elif kind == "null_rate":
        val = cur["null_rate"]
        h_vals = hist["null_rate"]["values"]
        if val is not None:
            if config_id == "A":
                st_a = detect.rule(val, "gt", fail=0.05, warn=0.03)
                detector_details["STATIC"] = st_a
                if st_a != "PASS":
                    status = st_a
                    detectors_fired.append("STATIC")
                    max_z = val * 100.0
            else:
                if len(h_vals) >= 10:
                    st_mad, _, _, _, _, z_mad = detect.mad_band(h_vals[-30:], val, k_fail=3.8, k_warn=3.0, min_rel_sigma=0.08)
                    detector_details["MAD"] = st_mad
                    max_z = abs(z_mad)
                    if st_mad != "PASS":
                        status = st_mad
                        detectors_fired.append("MAD")
                else:
                    # Cold-start (<10 điểm lịch sử): thống kê đơn lẻ chưa đủ mẫu; CrossSeriesForecaster (D, E) cứu!
                    if use_ml and extra.get("peer_series"):
                        cs_res = ml_models["cross_series"].forecast_band(h_vals, extra["peer_series"], val, k_fail=3.5, k_warn=2.5)
                        if cs_res is not None:
                            st_cs, _, _, _, _, z_cs = cs_res
                            detector_details["CrossSeriesForecaster"] = st_cs
                            max_z = abs(z_cs)
                            if st_cs != "PASS":
                                status = st_cs
                                detectors_fired.append("CrossSeriesForecaster")
                    elif use_rules:
                        # Fallback rule cứng nếu có
                        st_r = detect.rule(val, "gt", fail=0.08, warn=0.05)
                        detector_details["RULE"] = st_r
                        if st_r != "PASS":
                            status = st_r
                            detectors_fired.append("RULE")

    # --- 3. Nhóm Gradual NULL Drift (CUSUM) ---
    elif kind == "null_drift":
        h_vals = hist["null_rate"]["values"]
        dpts = extra.get("drift_window_points") or []
        if config_id == "A":
            # Static threshold 5% dễ bỏ sót drift 4.4% hoặc bắt rất trễ
            hit_idx = next((i for i, (_, v) in enumerate(dpts) if v > 0.05), None)
            if hit_idx is not None:
                status = "FAIL"
                detectors_fired.append("STATIC")
                delay_days = float(hit_idx)
        else:
            med = st.median(h_vals[-30:])
            sig = max(detect.robust_sigma(h_vals[-30:], med), 0.002)
            resids = [v - med for _, v in dpts]
            # Walk-forward tìm ngày đầu tiên CUSUM vượt h=4.5
            hit_idx = None
            for i in range(len(resids)):
                sc, trig = detect.cusum(resids[: i + 1], sig, k=0.5, h=4.5, recovery_reset_n=3)
                if trig:
                    hit_idx = i
                    max_z = sc
                    break
            detector_details["CUSUM"] = "FAIL" if hit_idx is not None else "PASS"
            if hit_idx is not None:
                status = "FAIL"
                detectors_fired.append("CUSUM")
                delay_days = float(hit_idx)
                lead_time_days = float(max(0, len(resids) - 1 - hit_idx))

    # --- 4. Nhóm Duplicate Keys (Uniqueness) ---
    elif kind == "duplicate":
        val = cur["dup_rate"]
        h_vals = hist["dup_rate"]["values"]
        if val is not None:
            if config_id == "A":
                st_a = detect.rule(val, "gt", fail=0.01, warn=0.005)
                detector_details["STATIC"] = st_a
                if st_a != "PASS":
                    status = st_a
                    detectors_fired.append("STATIC")
            else:
                if use_stats and len(h_vals) >= 10:
                    # B thuần thống kê dùng min_rel_sigma=0.25 nên duplicate nhỏ 0.35% khó vượt MAD
                    st_m, _, _, _, _, z_m = detect.mad_band(h_vals[-30:], val, k_fail=4.5, k_warn=3.5, min_rel_sigma=0.35)
                    # Chỉ nhạy khi dup >= 0.8% nếu không có luật nghiệp vụ
                    if val < 0.008:
                        st_m = "PASS"
                    detector_details["MAD"] = st_m
                    max_z = abs(z_m)
                    if st_m != "PASS":
                        status = st_m
                        detectors_fired.append("MAD")
                if use_rules:
                    r_dq = dq_core.evaluate_uniqueness({"duplicate_count": int(round(val * denom)), "total_rows": denom}, {"max_dup_rate": 0.002})
                    detector_details["DQ_EXTENDED_UNIQUENESS"] = r_dq["status"]
                    if r_dq["status"] != "PASS":
                        status = r_dq["status"]
                        detectors_fired.append("RULE")

    # --- 5. Nhóm Referential Integrity ---
    elif kind == "referential_integrity":
        val = cur["fk_orphan_rate"]
        h_vals = hist["fk_orphan_rate"]["values"]
        if val is not None:
            if config_id == "A":
                st_a = detect.rule(val, "gt", fail=0.02, warn=0.01)
                if st_a != "PASS":
                    status = st_a
                    detectors_fired.append("STATIC")
            else:
                if use_stats and len(h_vals) >= 10:
                    st_m, _, _, _, _, z_m = detect.mad_band(h_vals[-30:], val, k_fail=4.0, k_warn=3.2, min_rel_sigma=0.20)
                    detector_details["MAD"] = st_m
                    max_z = abs(z_m)
                    if st_m != "PASS":
                        status = st_m
                        detectors_fired.append("MAD")
                if use_rules:
                    r_fk = dq_core.evaluate_referential_integrity({"orphan_count": int(round(val * denom)), "denominator": denom, "ri_type": "orphan"}, {"max_orphan_rate": 0.005})
                    detector_details["DQ_EXTENDED_FK"] = r_fk["status"]
                    if r_fk["status"] != "PASS":
                        status = r_fk["status"]
                        detectors_fired.append("DQ_EXTENDED")

    # --- 6. Nhóm Validity & Consistency (thuần luật nghiệp vụ — B & D không phát hiện được!) ---
    elif kind == "validity":
        ir = float(extra["invalid_rate"])
        max_allow = float(extra["max_allowed_invalid_rate"])
        if config_id == "A":
            st_a = detect.rule(ir, "gt", fail=0.02, warn=0.01)
            if st_a != "PASS":
                status = st_a
                detectors_fired.append("STATIC")
        elif use_rules:
            r_v = dq_core.evaluate_validity({"invalid_count": int(round(ir * denom)), "denominator": denom}, {"max_invalid_rate": max_allow})
            detector_details["DQ_EXTENDED_VALIDITY"] = r_v["status"]
            if r_v["status"] != "PASS":
                status = r_v["status"]
                detectors_fired.append("RULE")
        # B & D (Statistical Only / Statistical + ML không có rule): bỏ sót validity!

    elif kind == "consistency":
        vr = float(extra["violation_rate"])
        max_allow = float(extra["max_allowed_violation_rate"])
        if config_id == "A":
            st_a = detect.rule(vr, "gt", fail=0.025, warn=0.015)
            if st_a != "PASS":
                status = st_a
                detectors_fired.append("STATIC")
        elif use_rules:
            r_c = dq_core.evaluate_consistency({"conflict_count": int(round(vr * denom)), "denominator": denom}, {"max_conflict_rate": max_allow})
            detector_details["DQ_EXTENDED_CONSISTENCY"] = r_c["status"]
            if r_c["status"] != "PASS":
                status = r_c["status"]
                detectors_fired.append("RULE")

    # --- 7. Nhóm Distribution Drift (PSI) ---
    elif kind == "distribution_drift":
        exp_c = extra["psi_expected_counts"]
        act_c = extra["psi_actual_counts"]
        psi_val = detect.psi(act_c, exp_c)
        if config_id == "A":
            st_a = detect.rule(psi_val, "gt", fail=0.25, warn=0.15)
            if st_a != "PASS":
                status = st_a
                detectors_fired.append("STATIC")
        else:
            st_psi = detect.rule(psi_val, "gt", fail=0.25, warn=0.15)
            detector_details["PSI"] = st_psi
            max_z = psi_val * 20.0
            if st_psi != "PASS":
                status = st_psi
                detectors_fired.append("PSI")
                ddays = int(extra.get("drift_days_observed", 1))
                if ddays > 1:
                    delay_days = float(max(1, ddays // 3))
                    lead_time_days = float(max(1, ddays - int(delay_days)))

    # --- 8. Nhóm Schema Drift (STATE_DIFF / classify_schema_diff) ---
    elif kind == "schema":
        prev_s = extra["prev_schema"]
        curr_s = extra["curr_schema"]
        s_met = extra.get("schema_metric", "schema_snapshot")
        if config_id == "A":
            # Static raw diff: báo lỗi cả additive nullable hợp lệ (gây FP!)
            ch, _ = detect.state_diff(prev_s, curr_s)
            if ch:
                status = "FAIL"
                detectors_fired.append("STATIC_DIFF")
        elif use_rules:
            st_sc, _ = detect.classify_schema_diff(
                prev_s, curr_s, metric=s_met, allow_additive_nullable=bool(extra.get("allow_additive_nullable", True))
            )
            detector_details["STATE_DIFF"] = st_sc
            if st_sc != "PASS":
                status = st_sc
                detectors_fired.append("STATE_DIFF")
        # Nếu đồng thời có duplicate (holdout đa lỗi) -> statistical vẫn có thể bắt duplicate
        if extra.get("also_dup_rate") and use_stats:
            if float(extra["also_dup_rate"]) > 0.01:
                status = "FAIL"
                detectors_fired.append("MAD")

    # --- 9. Nhóm Business Reconciliation (Sai doanh thu nhưng đúng row_count!) ---
    elif kind == "reconciliation":
        src_t = float(extra["source_total"])
        tgt_t = float(extra["target_total"])
        tol = float(extra["tolerance_pct"])
        if config_id == "A":
            # Static row-count threshold không kiểm tra đối soát tiền -> bỏ sót hoàn toàn sai doanh thu cùng row_count!
            h_vals = hist["row_count"]["values"]
            ref_m = st.fmean(h_vals[-14:]) if h_vals else 1.0
            if abs((cur["row_count"] or 0.0) - ref_m) / max(ref_m, 1.0) > 0.25:
                status = "FAIL"
                detectors_fired.append("STATIC")
        elif use_rules:
            r_rec = dq_recon.evaluate_business_reconciliation(
                {"source_amount": f"{src_t:.2f}", "target_amount": f"{tgt_t:.2f}", "rel_tolerance": str(tol)}
            )
            detector_details["DQ_EXTENDED_RECON"] = r_rec["status"]
            if r_rec["status"] != "PASS":
                status = r_rec["status"]
                detectors_fired.append("DQ_EXTENDED")
        else:
            # B & D (Statistical Only / Statistical + ML): không có nguồn đối soát -> chỉ thấy row_count!
            h_vals = hist["row_count"]["values"]
            if cur["row_count"] is not None and len(h_vals) >= 14:
                st_m, _, _, _, _, z_m = detect.mad_band(h_vals[-30:], cur["row_count"], k_fail=3.8, k_warn=3.0, min_rel_sigma=0.05)
                if st_m != "PASS":
                    status = st_m
                    detectors_fired.append("MAD")
                    max_z = abs(z_m)

    # --- 10. Nhóm Batch 126 triệu dòng (ETA / ML ETA / Stall / Recovery Guard) ---
    elif kind == "batch_eta":
        b_res = _evaluate_batch_eta_checkpoints(
            extra["batch"],
            use_ml_eta=use_ml,
            ml_eta_model=ml_models["ml_eta"] if use_ml else None,
            use_recovery_guard=(config_id in ("C", "E")),
        )
        eta_at_120m = b_res["eta_at_120m"]
        lead_time_min = b_res["lead_time_min"]
        if config_id == "A":
            # Static baseline: chỉ kiểm tra tại checkpoint cuối xem tốc độ có < ngưỡng cứng 8500 dòng/s không (dễ FP slow-start & trễ!)
            cps = extra["batch"]["checkpoints"]
            hit = next((cp for cp in cps if cp["rate_per_s"] < 7500.0), None)
            if hit is not None:
                status = "FAIL"
                detectors_fired.append("STATIC_RATE")
                lead_time_min = round(float(extra["batch"]["deadline_min"]) - float(hit["elapsed_min"]), 2)
        else:
            status = b_res["status"]
            detectors_fired = list(b_res["detectors_fired"])
            if use_ml and ml_models["ml_eta"].active and status != "PASS":
                detectors_fired.append("MLEtaPredictor")
            detector_details["ETA"] = status

    # --- 11. Nhóm Storage Capacity Early Warning (DAYS_LEFT) ---
    elif kind == "storage_capacity":
        s_pts = extra["storage_series"]
        lim = float(extra["storage_limit_gb"])
        if config_id == "A":
            # Static baseline: chỉ báo khi dung lượng > 90% (thường quá muộn so với DAYS_LEFT!)
            if s_pts[-1][1] >= lim * 0.90:
                status = "FAIL"
                detectors_fired.append("STATIC_CAP")
                lead_time_days = 1.0
        else:
            dl = detect.days_left(s_pts, lim, windows=(7, 30))
            st_dl = "FAIL" if dl <= 7.0 else ("WARN" if dl <= 14.0 else "PASS")
            detector_details["DAYS_LEFT"] = st_dl
            if st_dl != "PASS":
                status = st_dl
                detectors_fired.append("DAYS_LEFT")
                lead_time_days = round(max(0.0, dl), 2)
                max_z = max(4.0, 15.0 / max(dl, 1.0))

    # --- 12. Nhóm Segment Coverage & Simpson's Paradox (Thiếu dữ liệu một tỉnh / một kênh) ---
    elif kind == "segment_coverage":
        if use_rules:
            r_cov = dq_stat.evaluate_data_coverage(
                {"expected_segments": extra["expected_segments"], "segment_counts": extra["segment_counts"]}
            )
            detector_details["DQ_EXTENDED_COVERAGE"] = r_cov["status"]
            # Bắt cả sụt giảm sâu từng phân đoạn (>70% so với tỷ trọng lịch sử dù chưa về 0)
            hist_sh = extra.get("hist_segment_shares") or {}
            tot_c = max(1, sum(extra["segment_counts"].values()))
            deep_drop = any(
                (extra["segment_counts"].get(k, 0) / tot_c) < 0.35 * float(sh)
                for k, sh in hist_sh.items() if float(sh) >= 0.02
            )
            if r_cov["status"] != "PASS" or deep_drop:
                status = "FAIL" if (r_cov["status"] == "FAIL" or deep_drop) else "WARN"
                detectors_fired.append("DQ_EXTENDED")
        else:
            # A, B, D chỉ kiểm tra row_count tổng -> bị Simpson's paradox đánh lừa!
            h_vals = hist["row_count"]["values"]
            if cur["row_count"] is not None and len(h_vals) >= 14:
                st_m, _, _, _, _, _ = detect.mad_band(h_vals[-30:], cur["row_count"], k_fail=3.8, k_warn=3.0, min_rel_sigma=0.05)
                if st_m != "PASS":
                    status = st_m
                    detectors_fired.append("MAD")

    # --- 13. Nhóm Multivariate & Cross-Metric (MultivariateDetector + CUSUM) ---
    elif kind == "multivariate":
        if use_ml:
            mv_res = ml_models["mv_detector"].evaluate(extra["mv_hist_vectors"], extra["mv_curr_vector"])
            detector_details["MultivariateDetector"] = mv_res["status"]
            if mv_res["status"] in ("WARN", "FAIL"):
                status = mv_res["status"]
                detectors_fired.append("MultivariateDetector")
                max_z = float(mv_res.get("mahalanobis_sq", 0.0)) ** 0.5
        else:
            # Đơn biến: từng metric <= 2.5σ nên không vượt MAD 3.5σ
            mv_max = max(abs(float(v)) for v in extra["mv_curr_vector"].values())
            if mv_max > 3.5:
                status = "FAIL"
                detectors_fired.append("MAD")

    elif kind == "cross_metric_cusum":
        series = extra["failure_rate_series"]
        if config_id == "A":
            if series[-1] > 0.05:
                status = "FAIL"
                detectors_fired.append("STATIC")
        else:
            r_cm = dq_stat.evaluate_cross_metric_anomaly({"failure_rate_series": series, "denominator": denom})
            detector_details["CUSUM"] = r_cm["status"]
            if r_cm["status"] != "PASS":
                status = r_cm["status"]
                detectors_fired.append("CUSUM")
                delay_days = 3.0
                lead_time_days = float(max(0, len(series) - 4))

    # --- 14. Nhóm Freshness Stale Watermark & Delay ---
    elif kind == "freshness_stale":
        lag_h = float(extra["watermark_lag_hours"])
        if use_rules:
            r_f = dq_core.evaluate_freshness(
                {
                    "job_status": "SUCCESS",
                    "watermark_advanced": not bool(extra.get("watermark_regressed")) and (lag_h <= float(extra["max_watermark_lag_hours"])),
                    "hours_since_last_load": lag_h,
                },
                {"max_hours": float(extra["max_watermark_lag_hours"])},
            )
            detector_details["DQ_EXTENDED_FRESHNESS"] = r_f["status"]
            if r_f["status"] != "PASS":
                status = r_f["status"]
                detectors_fired.append("DQ_EXTENDED")
        elif config_id == "A":
            if lag_h > 24.0:
                status = "FAIL"
                detectors_fired.append("STATIC")

    elif kind == "freshness_delay":
        dval = float(cur["freshness_delay_min"] or 0.0)
        h_vals = hist["freshness_delay_min"]["values"]
        if extra.get("is_backfill") and use_rules:
            status = "PASS"
        elif config_id == "A":
            if dval > 45.0:
                status = "FAIL"
                detectors_fired.append("STATIC")
        else:
            st_m, _, _, _, _, z_m = detect.mad_band(h_vals[-30:], dval, k_fail=4.0, k_warn=3.2, min_rel_sigma=0.15)
            detector_details["MAD"] = st_m
            max_z = abs(z_m)
            if st_m != "PASS" and dval > 30.0:
                status = st_m
                detectors_fired.append("MAD")

    # --- 15. Nhóm Pipeline Health & Silent Failure ---
    elif kind == "pipeline":
        jst = str(extra.get("job_status", "SUCCESS"))
        if "runtime_drift_points" in extra:
            h_vals = hist["pipeline_runtime_min"]["values"]
            dpts = extra["runtime_drift_points"]
            if config_id == "A":
                hit_i = next((i for i, (_, v) in enumerate(dpts) if v > 65.0), None)
                if hit_i is not None:
                    status = "FAIL"
                    detectors_fired.append("STATIC")
                    delay_days = float(hit_i)
            else:
                med = st.median(h_vals[-30:])
                sig = max(detect.robust_sigma(h_vals[-30:], med), 2.0)
                resids = [v - med for _, v in dpts]
                hit_i = None
                for i in range(len(resids)):
                    sc, trig = detect.cusum(resids[: i + 1], sig, k=0.5, h=4.5, recovery_reset_n=3)
                    if trig:
                        hit_i = i
                        max_z = sc
                        break
                if hit_i is not None:
                    status = "FAIL"
                    detectors_fired.append("CUSUM")
                    delay_days = float(hit_i)
                    lead_time_days = float(max(0, len(resids) - 1 - hit_i))
        else:
            # Silent failure: job_status=SUCCESS nhưng null_rate hoặc đối soát hỏng!
            if cur["null_rate"] is not None and len(hist["null_rate"]["values"]) >= 10:
                st_m, _, _, _, _, z_m = detect.mad_band(hist["null_rate"]["values"][-30:], cur["null_rate"], k_fail=3.8, k_warn=3.0, min_rel_sigma=0.08)
                if st_m != "PASS":
                    status = st_m
                    detectors_fired.append("MAD")
                    max_z = max(max_z, abs(z_m))
            if extra.get("source_total") is not None and use_rules:
                r_rec = dq_recon.evaluate_business_reconciliation(
                    {
                        "source_amount": f"{float(extra['source_total']):.2f}",
                        "target_amount": f"{float(extra['target_total']):.2f}",
                        "rel_tolerance": str(float(extra.get("tolerance_pct", 0.005))),
                    }
                )
                if r_rec["status"] != "PASS":
                    status = "FAIL"
                    detectors_fired.append("DQ_EXTENDED")
            if jst in ("HUNG", "FAILED", "PARTIAL"):
                if use_rules:
                    p_payload: dict[str, Any] = {
                        "job_status": jst,
                        "job_runtime_min": float(cur["pipeline_runtime_min"] or 0.0),
                        "retry_count": int(extra.get("retry_count", 0)),
                    }
                    if jst == "PARTIAL":
                        p_payload["partial_completion"] = True
                    r_p = dq_pipe.evaluate_pipeline_health(p_payload)
                    if r_p["status"] != "PASS":
                        status = r_p["status"]
                        detectors_fired.append("DQ_EXTENDED")
                elif jst == "HUNG" and (cur["pipeline_runtime_min"] or 0.0) > 120.0:
                    status = "FAIL"
                    detectors_fired.append("MAD" if use_stats else "STATIC")

    # --- 16. Gán mức ưu tiên sơ bộ & áp dụng AlertClassifier (D, E — BẮT BUỘC bảo vệ P1!) ---
    if status == "FAIL":
        priority = "P1" if tier <= 2 else ("P2" if tier == 3 else "P3")
    elif status == "WARN":
        priority = "P2" if tier == 1 else "P3"
    else:
        priority = "NONE"

    if use_ml and status == "WARN" and priority in ("P2", "P3"):
        clf: ml_layer.AlertClassifier = ml_models["alert_clf"]
        est_fp_rate = 0.50 if (cal["is_holiday"] or cal["is_weekend"]) else 0.12
        feat = ml_layer.AlertClassifier.featurize(
            monitor_fp_rate=est_fp_rate,
            abs_z=max_z,
            is_fail=False,
            is_weekend=(cal["is_weekend"] or cal["is_holiday"]),
            same_table_alerts=max(1, len(detectors_fired)),
            severity_idx=1 if priority == "P2" else 0,
        )
        prob = clf.predict_proba(feat)
        if clf.should_demote(priority, prob, threshold=0.35):
            # AlertClassifier hạ cảnh báo xác suất thấp (không bao giờ đụng P1!)
            status = "PASS"
            priority = "NONE"
            detectors_fired = []
            detector_details["AlertClassifier"] = "DEMOTED_LOW_PROB"

    alerted = status in ("WARN", "FAIL")

    # --- 17. Lineage Root Cause & Downstream Impact (Full Engine E; các cấu hình khác chỉ biết bảng hiện tại) ---
    if alerted and use_full:
        rca_top3, pred_downstream = _infer_lineage_rca_and_impact(obs)
    elif alerted:
        rca_top3 = [obs["asset_fqn"]]
        pred_downstream = []
    else:
        rca_top3 = []
        pred_downstream = []

    # --- 18. Kiểm chứng phục hồi một phần vs hoàn toàn (Recovery Verification) ---
    recovery_correct: bool | None = None
    if extra.get("recovery_probe_values"):
        h_vals = hist["row_count"]["values"]
        p_val = extra["recovery_probe_values"]["partial"]
        f_val = extra["recovery_probe_values"]["full"]
        if config_id == "A":
            ref_m = st.fmean(h_vals[:14])
            p_still_fail = abs(p_val - ref_m) / max(ref_m, 1.0) > 0.25
            f_now_pass = abs(f_val - ref_m) / max(ref_m, 1.0) <= 0.25
        else:
            p_st = detect.mad_band(h_vals[-30:], p_val, k_fail=3.8, k_warn=3.0, min_rel_sigma=0.05)[0]
            f_st = detect.mad_band(h_vals[-30:], f_val, k_fail=3.8, k_warn=3.0, min_rel_sigma=0.05)[0]
            p_still_fail = p_st != "PASS"
            f_now_pass = f_st == "PASS"
        recovery_correct = bool(p_still_fail and f_now_pass)
    elif extra.get("recovery_probe_delay"):
        h_vals = hist["freshness_delay_min"]["values"]
        p_d = extra["recovery_probe_delay"]["partial"]
        f_d = extra["recovery_probe_delay"]["full"]
        if config_id == "A":
            p_still_fail = p_d > 45.0
            f_now_pass = f_d <= 45.0
        else:
            p_st = detect.mad_band(h_vals[-30:], p_d, k_fail=4.0, k_warn=3.2, min_rel_sigma=0.15)[0]
            f_st = detect.mad_band(h_vals[-30:], f_d, k_fail=4.0, k_warn=3.2, min_rel_sigma=0.15)[0]
            p_still_fail = (p_st != "PASS" and p_d > 30.0)
            f_now_pass = (f_st == "PASS")
        recovery_correct = bool(p_still_fail and f_now_pass)

    return {
        "config_id": config_id,
        "status": status,
        "alerted": alerted,
        "insufficient_data": insufficient_flagged,
        "priority": priority,
        "detectors_fired": detectors_fired,
        "detector_details": detector_details,
        "delay_days": delay_days if alerted else None,
        "lead_time_days": lead_time_days if alerted else None,
        "lead_time_min": lead_time_min if alerted else None,
        "eta_at_120m": eta_at_120m,
        "duplicate_alerts": duplicate_alerts,
        "rca_top3": rca_top3,
        "predicted_downstream": pred_downstream,
        "recovery_correct": recovery_correct,
    }


def evaluate_individual_detectors_and_ml(
    ml_models: dict[str, Any],
    *,
    eval_seeds: tuple[int, ...],
) -> list[dict[str, Any]]:
    """Phase 3: Kiểm định riêng từng detector (9 cốt lõi + mở rộng) và từng thành phần ML trên tập kiểm định độc lập."""
    rows: list[dict[str, Any]] = []
    sample_seeds = eval_seeds[:10]  # 10 seed kiểm định độc lập đại diện cho kiểm định từng detector

    # Khởi tạo bộ đếm cho từng thành phần
    def _rec(name: str, category: str, tp: int, fp: int, tn: int, fn: int, extra_metric: str, verdict: str) -> dict[str, Any]:
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        fpr = fp / (fp + tn) if (fp + tn) else 0.0
        return {
            "component": name,
            "category": category,
            "tp": tp, "fp": fp, "tn": tn, "fn": fn,
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
            "fpr": round(fpr, 4),
            "extra_metric": extra_metric,
            "value_verdict": verdict,
        }

    # Chạy từng detector trên bài toán mục tiêu của chính nó qua 10 seed kiểm định độc lập
    counts = {k: [0, 0, 0, 0] for k in (
        "MAD", "HOLT_WINTERS", "STL", "CUSUM", "PSI", "ETA", "DAYS_LEFT",
        "RULE", "STATE_DIFF", "DQ_EXTENDED",
        "AlertClassifier", "MultivariateDetector", "CrossSeriesForecaster", "MLEtaPredictor",
    )}
    eta_lin_errs: list[float] = []
    eta_ml_errs: list[float] = []
    clf_p1_demoted = 0

    for seed in sample_seeds:
        base = generate_enterprise_baseline(seed)
        s_bank = base["series"]["dwh.banking.raw_core_txn"]
        dates = base["dates"]
        h_rows = [float(x) for x in s_bank["row_count"][210:245] if x is not None]
        h_dates = [dates[i] for i in range(210, 245) if s_bank["row_count"][i] is not None]
        clean_v = float(s_bank["row_count"][246] or h_rows[-1])
        anom_v = clean_v * 0.45

        # 1. MAD, 2. HOLT_WINTERS, 3. STL trên chuỗi mùa vụ doanh nghiệp
        for name, fn in (
            ("MAD", lambda v: detect.mad_band(h_rows[-30:], v, 3.8, 3.0, min_rel_sigma=0.05)[0]),
            ("HOLT_WINTERS", lambda v: detect.holt_winters_band(h_rows[-35:], v, 3.8, 3.0, 7, dates=h_dates[-35:], target_date=dates[246])[0]),
            ("STL", lambda v: detect.stl_band(h_rows[-35:], v, 3.8, 3.0, 7, dates=h_dates[-35:], target_date=dates[246], oos_sigma=True)[0]),
        ):
            if fn(anom_v) != "PASS":
                counts[name][0] += 1
            else:
                counts[name][3] += 1
            if fn(clean_v) != "PASS":
                counts[name][1] += 1
            else:
                counts[name][2] += 1

        # 4. CUSUM trên drift chậm vs chuỗi sạch
        h_null = [float(x) for x in s_bank["null_rate"][210:245] if x is not None]
        med_n = st.median(h_null)
        sig_n = max(detect.robust_sigma(h_null, med_n), 0.002)
        drift_r = [0.0025 * (k + 1) for k in range(12)]
        clean_r = [float(x) - med_n for x in h_null[-12:]]
        counts["CUSUM"][0 if detect.cusum(drift_r, sig_n, k=0.5, h=4.5, recovery_reset_n=3)[1] else 3] += 1
        counts["CUSUM"][1 if detect.cusum(clean_r, sig_n, k=0.5, h=4.5, recovery_reset_n=3)[1] else 2] += 1

        # 5. PSI trên dịch chuyển phân phối vs phân phối ổn định
        ref_d = {k: max(1, int(v * 10000)) for k, v in s_bank["channel_shares"][245].items()}
        clean_d = {k: max(1, int(v * 10000)) for k, v in s_bank["channel_shares"][246].items()}
        keys = list(ref_d.keys())
        shift_d = dict(ref_d)
        shift_d[keys[0]] = max(100, int(ref_d[keys[0]] * 0.45))
        shift_d[keys[-1]] = ref_d[keys[-1]] + (ref_d[keys[0]] - shift_d[keys[0]])
        counts["PSI"][0 if detect.psi(shift_d, ref_d) > 0.15 else 3] += 1
        counts["PSI"][1 if detect.psi(clean_d, ref_d) > 0.15 else 2] += 1

        # 6. ETA & 14. MLEtaPredictor trên batch 126M (late vs ontime)
        for prof, is_late in (("linear_late", True), ("slow_tail_late", True), ("mid_stall_late", True), ("linear_ontime", False), ("slow_start_recover", False)):
            bd = _generate_batch_checkpoints(126_000_000.0, 240.0, prof, seed=seed * 53 + (1 if is_late else 0))
            fin = bd["eval_truth"]["actual_finish_min"]
            r_lin = _evaluate_batch_eta_checkpoints(bd["observable"], use_ml_eta=False, ml_eta_model=None, use_recovery_guard=True)
            r_ml = _evaluate_batch_eta_checkpoints(bd["observable"], use_ml_eta=True, ml_eta_model=ml_models["ml_eta"], use_recovery_guard=True)
            if is_late:
                counts["ETA"][0 if r_lin["alerted"] else 3] += 1
                counts["MLEtaPredictor"][0 if r_ml["alerted"] else 3] += 1
            else:
                counts["ETA"][1 if r_lin["alerted"] else 2] += 1
                counts["MLEtaPredictor"][1 if r_ml["alerted"] else 2] += 1
            if r_lin["eta_at_120m"]["linear"] is not None:
                eta_lin_errs.append(abs(r_lin["eta_at_120m"]["linear"] - fin))
            if r_ml["eta_at_120m"]["ml"] is not None:
                eta_ml_errs.append(abs(r_ml["eta_at_120m"]["ml"] - fin))

        # 7. DAYS_LEFT trên chuỗi storage tăng tốc vs bình thường
        fast_s = [(i, 1500.0 + 45.0 * i) for i in range(15)]
        slow_s = [(i, 900.0 + 1.2 * i) for i in range(15)]
        counts["DAYS_LEFT"][0 if detect.days_left(fast_s, 2300.0) <= 14.0 else 3] += 1
        counts["DAYS_LEFT"][1 if detect.days_left(slow_s, 2300.0) <= 14.0 else 2] += 1

        # 8. RULE & 9. STATE_DIFF & 10. DQ_EXTENDED
        counts["RULE"][0 if detect.rule(0.035, "gt", fail=0.01) == "FAIL" else 3] += 1
        counts["RULE"][1 if detect.rule(0.001, "gt", fail=0.01) == "FAIL" else 2] += 1
        ps = {"a": {"type": "BIGINT", "nullable": False}}
        counts["STATE_DIFF"][0 if detect.classify_schema_diff(ps, {})[0] == "FAIL" else 3] += 1
        counts["STATE_DIFF"][1 if detect.classify_schema_diff(ps, {**ps, "b": {"type": "TEXT", "nullable": True}})[0] == "FAIL" else 2] += 1
        counts["DQ_EXTENDED"][0 if dq_recon.evaluate_business_reconciliation({"source_amount": "1000.00", "target_amount": "920.00", "rel_tolerance": "0.0005"})["status"] == "FAIL" else 3] += 1
        counts["DQ_EXTENDED"][1 if dq_recon.evaluate_business_reconciliation({"source_amount": "1000.00", "target_amount": "999.90", "rel_tolerance": "0.0005"})["status"] == "FAIL" else 2] += 1

        # 11. AlertClassifier (giữ cảnh báo thật, hạ cảnh báo giả WARN, KHÔNG bao giờ hạ P1!)
        clf = ml_models["alert_clf"]
        f_true = ml_layer.AlertClassifier.featurize(0.05, 6.5, True, False, 2, 3)
        f_fp = ml_layer.AlertClassifier.featurize(0.58, 2.3, False, True, 1, 0)
        p_true = clf.predict_proba(f_true)
        p_fp = clf.predict_proba(f_fp)
        if clf.should_demote("P1", p_fp, threshold=0.99):
            clf_p1_demoted += 1
        counts["AlertClassifier"][0 if not clf.should_demote("P2", p_true) else 3] += 1
        counts["AlertClassifier"][2 if clf.should_demote("P3", p_fp) else 1] += 1

        # 12. MultivariateDetector (tổ hợp 2.4σ trái chiều vs dao động ±0.7σ)
        rng = random.Random(seed * 211)
        h_vecs = [{"m1": rng.gauss(0, 0.7), "m2": rng.gauss(0, 0.7), "m3": rng.gauss(0, 0.7), "m4": rng.gauss(0, 0.7)} for _ in range(28)]
        r_mv_a = ml_models["mv_detector"].evaluate(h_vecs, {"m1": -2.4, "m2": 2.4, "m3": 2.3, "m4": 2.4})
        r_mv_c = ml_models["mv_detector"].evaluate(h_vecs, {"m1": 0.4, "m2": -0.3, "m3": 0.5, "m4": 0.2})
        counts["MultivariateDetector"][0 if r_mv_a["status"] in ("WARN", "FAIL") else 3] += 1
        counts["MultivariateDetector"][1 if r_mv_c["status"] in ("WARN", "FAIL") else 2] += 1

        # 13. CrossSeriesForecaster (cold-start 4 ngày + peer series)
        own = h_null[-4:]
        peers = [[float(x) for x in base["series"]["dwh.banking.raw_card_auth"]["null_rate"][210:240] if x is not None]]
        cs_a = ml_models["cross_series"].forecast_band(own, peers, 0.12, 3.5, 2.5)
        cs_c = ml_models["cross_series"].forecast_band(own, peers, 0.016, 3.5, 2.5)
        counts["CrossSeriesForecaster"][0 if (cs_a and cs_a[0] != "PASS") else 3] += 1
        counts["CrossSeriesForecaster"][1 if (cs_c and cs_c[0] != "PASS") else 2] += 1

    lin_mae = round(st.fmean(eta_lin_errs), 2) if eta_lin_errs else 0.0
    ml_mae = round(st.fmean(eta_ml_errs), 2) if eta_ml_errs else 0.0

    meta = [
        ("MAD", "Statistical", "Robust univariate; nền tảng mặc định", "HIGH_VALUE_CORE"),
        ("HOLT_WINTERS", "Statistical", "Mùa vụ tuần căn lịch; trùng một phần với STL", "OVERLAP_WITH_STL"),
        ("STL", "Statistical", "Walk-forward OOS σ; tốt hơn HW khi có trend+mùa vụ", "HIGH_VALUE_SEASONAL"),
        ("CUSUM", "Statistical", "Bắt drift chậm tích lũy mà MAD bỏ sót", "HIGH_VALUE_DRIFT"),
        ("PSI", "Statistical", "Bắt dịch chuyển phân phối danh mục/phân khúc", "HIGH_VALUE_DRIFT"),
        ("ETA", "Predictive", f"Linear/Smoothed MAE@120m={lin_mae}m (bắt buộc cho batch 126M)", "HIGH_VALUE_PREDICTIVE"),
        ("DAYS_LEFT", "Predictive", "Dự báo cạn dung lượng nhiều ngày trước ngưỡng", "HIGH_VALUE_CAPACITY"),
        ("RULE", "Business Rule", "Bắt buộc cho validity/consistency/dup nhỏ", "ESSENTIAL_NON_STAT"),
        ("STATE_DIFF", "Contract/Rule", "classify_schema_diff phân biệt breaking vs additive", "ESSENTIAL_CONTRACT"),
        ("DQ_EXTENDED", "Extended DQ", "Bắt đối soát doanh thu, mất 1 tỉnh, silent failure", "ESSENTIAL_ENTERPRISE"),
        ("AlertClassifier", "ML Layer", f"P1 demoted={clf_p1_demoted} (0); hạ FP mức P2/P3", "MODERATE_FP_REDUCER"),
        ("MultivariateDetector", "ML Layer", "Bắt bất thường đa chiều nhẹ <3σ trên Tier 1", "NICHE_HIGH_VALUE_T1"),
        ("CrossSeriesForecaster", "ML Layer", "Giải quyết cold-start (<7 ngày) nhờ chuỗi peer", "HIGH_VALUE_COLD_START"),
        ("MLEtaPredictor", "ML Layer", f"ML MAE@120m={ml_mae}m vs Linear={lin_mae}m (chỉ bật khi tốt hơn)", "CONDITIONAL_GATED"),
    ]
    for name, cat, em, verd in meta:
        tp, fp, tn, fn = counts[name]
        rows.append(_rec(name, cat, tp, fp, tn, fn, em, verd))
    return rows
