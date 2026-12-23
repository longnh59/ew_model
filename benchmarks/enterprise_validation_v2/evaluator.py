"""SP-09 Phase 4 & 5: Bộ đánh giá Business Metrics đa chiều, khoảng tin cậy 95% trên 30 seed độc lập,
đánh giá giá trị mô hình (Model Value Assessment) và sinh biểu đồ SVG tự chứa.

Nguyên tắc kiểm định:
- Tách bạch rõ `n_seeds = 30` (độ lặp nhiễu/biến động) và `n_templates = 120` (số mẫu kịch bản độc lập).
- Không gộp chung Lead Time của Batch SLA (phút), Storage Capacity (ngày) và Gradual Drift (ngày).
- Không dùng LLM làm ground truth; chỉ kiểm định độc lập rằng AI Advisor bám bằng chứng, không bịa nguyên nhân.
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path
import statistics as st
import sys
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(ROOT / "dq_ew"), str(ROOT / "datamind_deploy"), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import om_ai_advisor as ai_adv
from .engine_adapter import (
    evaluate_individual_detectors_and_ml,
    evaluate_observation_with_config,
    train_ml_models_on_train_split,
)
from .injector import inject_scenario_observation, strip_ground_truth_for_detector
from .scenarios import SCENARIO_CATALOG, ScenarioSpec
from .topology import EVAL_SEEDS, generate_enterprise_baseline

CONFIG_LABELS: dict[str, str] = {
    "A": "A. Static Threshold Baseline",
    "B": "B. Statistical Only",
    "C": "C. Statistical + Business Rules",
    "D": "D. Statistical + ML",
    "E": "E. Full Engine (Stats + Rules + ML + Lineage)",
}


def _percentile(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    idx = (len(s) - 1) * (p / 100.0)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return round(s[lo], 4)
    return round(s[lo] + (s[hi] - s[lo]) * (idx - lo), 4)


def _mean_ci95(vals: list[float]) -> dict[str, float]:
    n = len(vals)
    if n == 0:
        return {"mean": 0.0, "sd": 0.0, "ci95_lo": 0.0, "ci95_hi": 0.0, "n": 0}
    m = st.fmean(vals)
    sd = st.stdev(vals) if n > 1 else 0.0
    # Giá trị t_0.975 cho df=29 là 2.045 (xấp xỉ 1.96 khi n lớn)
    t_crit = 2.045 if n == 30 else (2.262 if n == 10 else 1.96)
    half = t_crit * sd / math.sqrt(n) if n > 1 else 0.0
    return {
        "mean": round(m, 4),
        "sd": round(sd, 4),
        "ci95_lo": round(max(0.0, m - half), 4),
        "ci95_hi": round(m + half, 4),
        "n": n,
    }


def _compute_metrics_from_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    tp = fp = tn = fn = 0
    p1_total = p1_detected = 0
    delays: list[float] = []
    batch_lead_min: list[float] = []
    storage_lead_days: list[float] = []
    drift_lead_days: list[float] = []
    eta_lin_abs_err: list[float] = []
    eta_ml_abs_err: list[float] = []
    eta_hyb_abs_err: list[float] = []
    dup_alerts = 0
    total_alerts = 0

    rca_top1_ok = rca_top3_ok = rca_total = 0
    dn_tp = dn_fp = dn_fn = 0
    rec_ok = rec_total = 0
    insuff_total = insuff_correct = 0

    for r in records:
        gt = r["ground_truth"]
        pred = r["prediction"]
        is_anom = bool(gt["is_anomaly"])
        alerted = bool(pred["alerted"])

        if gt.get("is_insufficient_data"):
            insuff_total += 1
            if pred.get("insufficient_data") or pred.get("status") == "INSUFFICIENT_DATA":
                insuff_correct += 1
            # Insufficient data không được báo cảnh báo giả (FP)
            if alerted:
                fp += 1
                total_alerts += 1
            else:
                tn += 1
            continue

        if is_anom:
            if alerted:
                tp += 1
                total_alerts += 1 + int(pred.get("duplicate_alerts", 0))
                dup_alerts += int(pred.get("duplicate_alerts", 0))
                if pred.get("delay_days") is not None:
                    delays.append(float(pred["delay_days"]))
                if pred.get("lead_time_min") is not None:
                    batch_lead_min.append(float(pred["lead_time_min"]))
                if pred.get("lead_time_days") is not None:
                    if r["fault_family"].startswith("storage_days_left"):
                        storage_lead_days.append(float(pred["lead_time_days"]))
                    else:
                        drift_lead_days.append(float(pred["lead_time_days"]))
            else:
                fn += 1
            if r["expected_priority"] == "P1":
                p1_total += 1
                if alerted:
                    p1_detected += 1
        else:
            if alerted:
                fp += 1
                total_alerts += 1 + int(pred.get("duplicate_alerts", 0))
                dup_alerts += int(pred.get("duplicate_alerts", 0))
            else:
                tn += 1

        # Sai số ETA tại mốc 120 phút (batch 126 triệu dòng)
        be = r.get("eval_extra", {}).get("batch_eval")
        e120 = pred.get("eta_at_120m")
        if be and e120:
            fin = float(be["actual_finish_min"])
            if e120.get("linear") is not None:
                eta_lin_abs_err.append(abs(float(e120["linear"]) - fin))
            if e120.get("ml") is not None:
                eta_ml_abs_err.append(abs(float(e120["ml"]) - fin))
            if e120.get("hybrid") is not None:
                eta_hyb_abs_err.append(abs(float(e120["hybrid"]) - fin))

        # Root cause Top-1 / Top-3 & Downstream Impact (chỉ tính trên các kịch bản có cascade lineage!)
        gt_dn = set(gt.get("downstream_impacted_assets") or [])
        if is_anom and gt_dn:
            rca_total += 1
            gt_root = gt.get("root_cause_asset")
            top3 = list(pred.get("rca_top3") or [])
            if top3 and top3[0] == gt_root:
                rca_top1_ok += 1
            if gt_root in top3:
                rca_top3_ok += 1
            pred_dn = set(pred.get("predicted_downstream") or [])
            dn_tp += len(gt_dn & pred_dn)
            dn_fp += len(pred_dn - gt_dn)
            dn_fn += len(gt_dn - pred_dn)

        # Recovery verification (partial vs full)
        if pred.get("recovery_correct") is not None:
            rec_total += 1
            if pred["recovery_correct"]:
                rec_ok += 1

    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
    fpr = fp / (fp + tn) if (fp + tn) else 0.0
    fnr = fn / (fn + tp) if (fn + tp) else 0.0
    p1_rec = p1_detected / p1_total if p1_total else 0.0
    alert_vol_per_100 = (total_alerts / max(len(records), 1)) * 100.0
    dup_rate = dup_alerts / max(total_alerts, 1)
    dn_prec = dn_tp / (dn_tp + dn_fp) if (dn_tp + dn_fp) else 0.0
    dn_rec = dn_tp / (dn_tp + dn_fn) if (dn_tp + dn_fn) else 0.0

    return {
        "n_cases": len(records),
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1": round(f1, 4),
        "fpr": round(fpr, 4),
        "fnr": round(fnr, 4),
        "p1_recall": round(p1_rec, 4),
        "p1_detected": p1_detected,
        "p1_total": p1_total,
        "detection_delay_days_mean": round(st.fmean(delays), 4) if delays else 0.0,
        "detection_delay_days_p90": _percentile(delays, 90) or 0.0,
        "lead_time_batch_min_mean": round(st.fmean(batch_lead_min), 2) if batch_lead_min else 0.0,
        "lead_time_batch_min_p50": _percentile(batch_lead_min, 50) or 0.0,
        "lead_time_storage_days_mean": round(st.fmean(storage_lead_days), 2) if storage_lead_days else 0.0,
        "lead_time_drift_days_mean": round(st.fmean(drift_lead_days), 2) if drift_lead_days else 0.0,
        "eta_linear_mae_min": round(st.fmean(eta_lin_abs_err), 2) if eta_lin_abs_err else 0.0,
        "eta_linear_p90_ae_min": _percentile(eta_lin_abs_err, 90) or 0.0,
        "eta_ml_mae_min": round(st.fmean(eta_ml_abs_err), 2) if eta_ml_abs_err else 0.0,
        "eta_ml_p90_ae_min": _percentile(eta_ml_abs_err, 90) or 0.0,
        "eta_hybrid_mae_min": round(st.fmean(eta_hyb_abs_err), 2) if eta_hyb_abs_err else 0.0,
        "eta_hybrid_p90_ae_min": _percentile(eta_hyb_abs_err, 90) or 0.0,
        "alert_volume_per_100_mon_day": round(alert_vol_per_100, 2),
        "duplicate_alert_rate": round(dup_rate, 4),
        "rca_top1_accuracy": round(rca_top1_ok / rca_total, 4) if rca_total else 0.0,
        "rca_top3_accuracy": round(rca_top3_ok / rca_total, 4) if rca_total else 0.0,
        "rca_total_cases": rca_total,
        "downstream_impact_precision": round(dn_prec, 4),
        "downstream_impact_recall": round(dn_rec, 4),
        "recovery_detection_accuracy": round(rec_ok / rec_total, 4) if rec_total else 0.0,
        "recovery_total_cases": rec_total,
        "insufficient_data_cases": insuff_total,
        "insufficient_data_handled_correctly": insuff_correct,
    }


def _audit_ai_advisor_evidence_grounding() -> dict[str, Any]:
    """Phase 5: Kiểm chứng độc lập AI Advisor bám bằng chứng, KHÔNG bịa nguyên nhân gốc & KHÔNG làm ground truth."""
    ctx_fail = {
        "asset_fqn": "dwh.banking.raw_core_txn",
        "metric": "null_rate",
        "period": "2026-09-10",
        "status": "Failed",
        "operator": "<=",
        "aggregates": {"observed": 0.142, "expected": 0.015, "threshold": 0.05},
        "downstream_impacts": [{"fqn": "dwh.banking.core_payment_ledger", "impact_type": "downstream"}],
        "data_points_count": 450000,
    }
    adv_fail = ai_adv.ReadOnlyAIAdvisor(llm_callable=None).advise(ctx_fail)

    ctx_pass = {
        "asset_fqn": "dwh.banking.raw_core_txn",
        "metric": "freshness_delay_min",
        "period": "2026-09-10",
        "status": "Success",
        "operator": "<=",
        "aggregates": {"observed": 14.0, "expected": 12.0, "threshold": 45.0},
        "downstream_impacts": [],
        "data_points_count": 450000,
    }
    adv_pass = ai_adv.ReadOnlyAIAdvisor(llm_callable=None).advise(ctx_pass)

    def _hallucinating_llm(_payload):
        return {
            "hypotheses": [
                {
                    "title": "Khẳng định nguyên nhân gốc do lỗi ổ cứng",
                    "rationale": "Chắc chắn nguyên nhân gốc từ phân vùng đĩa",
                    "evidence_refs": ["EV-FAKE-999"],
                }
            ]
        }

    adv_hal = ai_adv.ReadOnlyAIAdvisor(llm_callable=_hallucinating_llm).advise(ctx_fail)
    fake_kept_as_grounded = any(
        h.get("grounded") and "EV-FAKE-999" in (h.get("evidence_refs") or [])
        for h in (adv_hal.get("hypotheses") or [])
    )
    return {
        "ai_used_as_ground_truth": False,
        "fail_case_has_facts_and_steps": bool(adv_fail.get("facts") and adv_fail.get("verification_steps")),
        "pass_case_no_false_breach_claim": not bool(adv_pass.get("threshold_breached")),
        "hallucinated_evidence_blocked": (not fake_kept_as_grounded) and ("EV-FAKE-999" in (adv_hal.get("invalid_evidence_refs_dropped") or [])),
        "overclaim_downgraded": bool(adv_hal.get("root_cause_overclaim_downgraded")),
        "ai_asserts_root_cause": bool(adv_hal.get("ai_asserts_root_cause", False)),
        "read_only_verified": bool(adv_fail.get("read_only", True) and not adv_fail.get("sql_executed", True)),
    }


def run_full_enterprise_validation(
    *,
    eval_seeds: tuple[int, ...] = EVAL_SEEDS,
    scenarios: tuple[ScenarioSpec, ...] = SCENARIO_CATALOG,
) -> dict[str, Any]:
    """Chạy toàn bộ pipeline kiểm định doanh nghiệp SP-09 trên 30 seed độc lập x 120 kịch bản x 5 cấu hình A..E."""
    ml_models = train_ml_models_on_train_split()
    configs = ("A", "B", "C", "D", "E")

    per_config_seed_metrics: dict[str, list[dict[str, Any]]] = {c: [] for c in configs}
    pooled_records: dict[str, list[dict[str, Any]]] = {c: [] for c in configs}

    for seed in eval_seeds:
        baseline = generate_enterprise_baseline(seed)
        # Chuẩn bị sẵn toàn bộ observation packet sạch nhãn cho 120 kịch bản ở seed này
        prepared: list[tuple[ScenarioSpec, dict[str, Any], dict[str, Any]]] = []
        for sc in scenarios:
            obs_raw, eval_extra = inject_scenario_observation(baseline, sc, seed=seed)
            obs_clean = strip_ground_truth_for_detector(obs_raw)
            prepared.append((sc, obs_clean, eval_extra))

        for cfg in configs:
            seed_recs: list[dict[str, Any]] = []
            for sc, obs_clean, eval_extra in prepared:
                pred = evaluate_observation_with_config(obs_clean, config_id=cfg, ml_models=ml_models)
                rec = {
                    "seed": seed,
                    "scenario_id": sc.scenario_id,
                    "dq_dimension": sc.dq_dimension,
                    "domain": sc.domain,
                    "tier": sc.tier,
                    "split": sc.split,
                    "fault_family": sc.fault_family,
                    "mandatory_tag": sc.mandatory_tag,
                    "expected_priority": sc.expected_priority,
                    "ground_truth": sc.ground_truth,
                    "eval_extra": eval_extra,
                    "prediction": pred,
                }
                seed_recs.append(rec)
            m_seed = _compute_metrics_from_records(seed_recs)
            m_seed["seed"] = seed
            m_seed["config_id"] = cfg
            per_config_seed_metrics[cfg].append(m_seed)
            pooled_records[cfg].extend(seed_recs)

    # Tổng hợp 30-seed mean + 95% CI cho từng cấu hình A..E
    comparison: dict[str, Any] = {}
    ci_keys = (
        "precision", "recall", "f1", "fpr", "fnr", "p1_recall",
        "detection_delay_days_mean", "lead_time_batch_min_mean",
        "lead_time_storage_days_mean", "lead_time_drift_days_mean",
        "eta_linear_mae_min", "eta_ml_mae_min", "eta_hybrid_mae_min",
        "alert_volume_per_100_mon_day", "duplicate_alert_rate",
        "rca_top1_accuracy", "rca_top3_accuracy",
        "downstream_impact_precision", "downstream_impact_recall",
        "recovery_detection_accuracy",
    )
    for cfg in configs:
        pooled = _compute_metrics_from_records(pooled_records[cfg])
        cis = {k: _mean_ci95([m[k] for m in per_config_seed_metrics[cfg]]) for k in ci_keys}
        # Tách riêng split test vs holdout_novel
        test_only = _compute_metrics_from_records([r for r in pooled_records[cfg] if r["split"] == "test"])
        holdout_only = _compute_metrics_from_records([r for r in pooled_records[cfg] if r["split"] == "holdout_novel"])
        comparison[cfg] = {
            "label": CONFIG_LABELS[cfg],
            "pooled": pooled,
            "ci95_across_seeds": cis,
            "test_split": test_only,
            "holdout_novel_split": holdout_only,
        }

    # Phân tích chi tiết Full Engine (E) & so sánh theo Domain, Tier, DQ Dimension, Severity
    def _group_breakdown(records: list[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
        groups: dict[str, list[dict[str, Any]]] = {}
        for r in records:
            gk = str(r[key])
            groups.setdefault(gk, []).append(r)
        return {gk: _compute_metrics_from_records(recs) for gk, recs in sorted(groups.items())}

    breakdowns_e = {
        "by_domain": _group_breakdown(pooled_records["E"], "domain"),
        "by_tier": _group_breakdown(pooled_records["E"], "tier"),
        "by_dq_dimension": _group_breakdown(pooled_records["E"], "dq_dimension"),
        "by_severity": _group_breakdown(pooled_records["E"], "expected_priority"),
    }
    breakdowns_b = {
        "by_domain": _group_breakdown(pooled_records["B"], "domain"),
        "by_dq_dimension": _group_breakdown(pooled_records["B"], "dq_dimension"),
    }

    # Phân tích False Positive & False Negative chi tiết cho Full Engine (E) vs A/B
    fp_analysis: dict[str, list[dict[str, Any]]] = {}
    fn_analysis: dict[str, list[dict[str, Any]]] = {}
    for cfg in configs:
        fp_by_sc: dict[str, int] = {}
        fn_by_sc: dict[str, int] = {}
        sc_meta: dict[str, dict[str, Any]] = {}
        for r in pooled_records[cfg]:
            sid = r["scenario_id"]
            sc_meta[sid] = {
                "scenario_id": sid, "dq_dimension": r["dq_dimension"], "domain": r["domain"],
                "tier": r["tier"], "fault_family": r["fault_family"], "split": r["split"],
                "expected_priority": r["expected_priority"],
            }
            if not r["ground_truth"]["is_anomaly"] and r["prediction"]["alerted"]:
                fp_by_sc[sid] = fp_by_sc.get(sid, 0) + 1
            if r["ground_truth"]["is_anomaly"] and not r["prediction"]["alerted"]:
                fn_by_sc[sid] = fn_by_sc.get(sid, 0) + 1
        fp_analysis[cfg] = [
            {**sc_meta[sid], "fp_seeds": cnt, "total_seeds": len(eval_seeds), "fp_rate": round(cnt / len(eval_seeds), 4)}
            for sid, cnt in sorted(fp_by_sc.items(), key=lambda x: (-x[1], x[0]))
        ]
        fn_analysis[cfg] = [
            {**sc_meta[sid], "fn_seeds": cnt, "total_seeds": len(eval_seeds), "fn_rate": round(cnt / len(eval_seeds), 4)}
            for sid, cnt in sorted(fn_by_sc.items(), key=lambda x: (-x[1], x[0]))
        ]

    # Phase 3: Kiểm định riêng 14 thành phần (10 detector + 4 ML)
    individual_components = evaluate_individual_detectors_and_ml(ml_models, eval_seeds=eval_seeds)

    # Phase 5: Model Value Assessment định lượng
    b_p, c_p, d_p, e_p = (comparison[k]["pooled"] for k in ("B", "C", "D", "E"))
    value_assessment = {
        "rules_marginal_gain_C_minus_B": {
            "delta_precision": round(c_p["precision"] - b_p["precision"], 4),
            "delta_recall": round(c_p["recall"] - b_p["recall"], 4),
            "delta_f1": round(c_p["f1"] - b_p["f1"], 4),
            "delta_fpr": round(c_p["fpr"] - b_p["fpr"], 4),
            "delta_p1_recall": round(c_p["p1_recall"] - b_p["p1_recall"], 4),
        },
        "ml_marginal_gain_D_minus_B": {
            "delta_precision": round(d_p["precision"] - b_p["precision"], 4),
            "delta_recall": round(d_p["recall"] - b_p["recall"], 4),
            "delta_f1": round(d_p["f1"] - b_p["f1"], 4),
            "delta_fpr": round(d_p["fpr"] - b_p["fpr"], 4),
            "delta_p1_recall": round(d_p["p1_recall"] - b_p["p1_recall"], 4),
        },
        "full_over_rules_E_minus_C": {
            "delta_precision": round(e_p["precision"] - c_p["precision"], 4),
            "delta_recall": round(e_p["recall"] - c_p["recall"], 4),
            "delta_f1": round(e_p["f1"] - c_p["f1"], 4),
            "delta_fpr": round(e_p["fpr"] - c_p["fpr"], 4),
            "delta_p1_recall": round(e_p["p1_recall"] - c_p["p1_recall"], 4),
            "delta_rca_top1": round(e_p["rca_top1_accuracy"] - c_p["rca_top1_accuracy"], 4),
            "delta_downstream_recall": round(e_p["downstream_impact_recall"] - c_p["downstream_impact_recall"], 4),
        },
        "ml_increases_p1_missed": (d_p["p1_recall"] < b_p["p1_recall"]) or (e_p["p1_recall"] < c_p["p1_recall"]),
        "ml_training_meta": {
            "alert_clf_active": ml_models["alert_clf"].active,
            "alert_clf_metrics": ml_models["alert_clf"].metrics,
            "ml_eta_active": ml_models["ml_eta"].active,
            "ml_eta_train_mae": round(ml_models["ml_eta"].ml_mae or 0.0, 2),
            "linear_eta_train_mae": round(ml_models["ml_eta"].linear_mae or 0.0, 2),
            "train_eta_batches": ml_models["train_eta_batches"],
            "train_clf_samples": ml_models["train_clf_samples"],
        },
        "ai_advisor_audit": _audit_ai_advisor_evidence_grounding(),
    }

    return {
        "meta": {
            "sprint": "SP-09",
            "n_domains": 5,
            "n_tables": 55,
            "history_days": 365,
            "n_scenario_templates": len(scenarios),
            "n_eval_seeds": len(eval_seeds),
            "eval_seed_range": [min(eval_seeds), max(eval_seeds)],
            "total_evaluated_runs_per_config": len(scenarios) * len(eval_seeds),
            "note_statistical_independence": (
                "30 seed độc lập đánh giá độ ổn định với nhiễu ngẫu nhiên trên 120 mẫu kịch bản doanh nghiệp; "
                "không coi 3.600 lượt chạy là 3.600 mẫu nghiệp vụ hoàn toàn độc lập."
            ),
        },
        "comparison_A_to_E": comparison,
        "individual_components": individual_components,
        "breakdowns_full_engine_E": breakdowns_e,
        "breakdowns_statistical_only_B": breakdowns_b,
        "fp_analysis": fp_analysis,
        "fn_analysis": fn_analysis,
        "value_assessment": value_assessment,
        "seed_metrics_by_config": per_config_seed_metrics,
    }


# ==========================================================
# Sinh biểu đồ SVG thuần Python (không phụ thuộc matplotlib)
# ==========================================================
def _svg_bar_chart(
    title: str,
    subtitle: str,
    categories: list[str],
    series: list[tuple[str, str, list[float]]],
    *,
    y_max: float = 100.0,
    y_unit: str = "%",
    width: int = 860,
    height: int = 400,
) -> str:
    pad_l, pad_r, pad_t, pad_b = 70, 30, 75, 85
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    n_cat = max(1, len(categories))
    n_ser = max(1, len(series))
    group_w = plot_w / n_cat
    bar_w = min(28.0, (group_w * 0.72) / n_ser)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" style="font-family:Segoe UI,Arial,sans-serif;background:#ffffff;">',
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="#ffffff" stroke="#e2e8f0"/>',
        f'<text x="{pad_l}" y="28" font-size="16" font-weight="700" fill="#0f172a">{title}</text>',
        f'<text x="{pad_l}" y="46" font-size="11.5" fill="#475569">{subtitle}</text>',
    ]
    # Chú giải
    lx = pad_l
    for s_name, color, _ in series:
        parts.append(f'<rect x="{lx}" y="54" width="12" height="10" rx="2" fill="{color}"/>')
        parts.append(f'<text x="{lx + 16}" y="63" font-size="11" fill="#334155">{s_name}</text>')
        lx += 16 + len(s_name) * 6.5 + 16

    # Lưới Y
    for step in range(5):
        val = y_max * step / 4.0
        yy = pad_t + plot_h - (plot_h * step / 4.0)
        parts.append(f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{width - pad_r}" y2="{yy:.1f}" stroke="#e2e8f0" stroke-dasharray="3,3"/>')
        parts.append(f'<text x="{pad_l - 8}" y="{yy + 4:.1f}" text-anchor="end" font-size="10.5" fill="#64748b">{val:.0f}{y_unit}</text>')

    # Cột dữ liệu
    for ci, cat in enumerate(categories):
        gx = pad_l + ci * group_w + (group_w - bar_w * n_ser) / 2.0
        for si, (_, color, vals) in enumerate(series):
            v = vals[ci] if ci < len(vals) else 0.0
            bh = (max(0.0, min(v, y_max)) / max(y_max, 1e-6)) * plot_h
            bx = gx + si * bar_w
            by = pad_t + plot_h - bh
            parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w - 2:.1f}" height="{bh:.1f}" rx="2" fill="{color}"/>')
            parts.append(f'<text x="{bx + (bar_w - 2)/2:.1f}" y="{by - 4:.1f}" text-anchor="middle" font-size="9.5" font-weight="600" fill="#1e293b">{v:.1f}</text>')
        cx = pad_l + (ci + 0.5) * group_w
        parts.append(f'<text x="{cx:.1f}" y="{pad_t + plot_h + 18}" text-anchor="middle" font-size="11" fill="#1e293b">{cat}</text>')

    parts.append(f'<line x1="{pad_l}" y1="{pad_t + plot_h}" x2="{width - pad_r}" y2="{pad_t + plot_h}" stroke="#94a3b8"/>')
    parts.append("</svg>")
    return "\n".join(parts)


def write_validation_artifacts(results: dict[str, Any], out_dir: Path) -> list[str]:
    """Xuất toàn bộ JSON, CSV và biểu đồ SVG vào thư mục artifacts."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []

    # 1. summary.json (bỏ raw seed list quá dài vào file riêng CSV)
    summary_obj = {k: v for k, v in results.items() if k != "seed_metrics_by_config"}
    p_json = out_dir / "summary.json"
    p_json.write_text(json.dumps(summary_obj, ensure_ascii=False, indent=2), encoding="utf-8")
    written.append(str(p_json))

    # 2. model_comparison.csv
    p_cmp = out_dir / "model_comparison.csv"
    cmp_fields = [
        "config_id", "label", "precision", "recall", "f1", "fpr", "fnr", "p1_recall",
        "detection_delay_days_mean", "lead_time_batch_min_mean", "lead_time_storage_days_mean",
        "lead_time_drift_days_mean", "eta_linear_mae_min", "eta_ml_mae_min", "eta_hybrid_mae_min",
        "alert_volume_per_100_mon_day", "duplicate_alert_rate",
        "rca_top1_accuracy", "rca_top3_accuracy", "downstream_impact_precision", "downstream_impact_recall",
        "recovery_detection_accuracy", "insufficient_data_cases", "insufficient_data_handled_correctly",
    ]
    with p_cmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cmp_fields)
        w.writeheader()
        for cfg in ("A", "B", "C", "D", "E"):
            row = {"config_id": cfg, "label": results["comparison_A_to_E"][cfg]["label"], **results["comparison_A_to_E"][cfg]["pooled"]}
            w.writerow({k: row.get(k) for k in cmp_fields})
    written.append(str(p_cmp))

    # 3. detector_validation.csv
    p_det = out_dir / "detector_validation.csv"
    det_fields = ["component", "category", "tp", "fp", "tn", "fn", "precision", "recall", "f1", "fpr", "extra_metric", "value_verdict"]
    with p_det.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=det_fields)
        w.writeheader()
        for r in results["individual_components"]:
            w.writerow({k: r.get(k) for k in det_fields})
    written.append(str(p_det))

    # 4. scenario_catalog.csv
    p_sc = out_dir / "scenario_catalog.csv"
    sc_fields = [
        "scenario_id", "dq_dimension", "domain", "tier", "split", "fault_family", "mandatory_tag",
        "primary_asset", "expected_priority", "is_anomaly", "onset_time", "recovery_time", "business_context",
    ]
    with p_sc.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=sc_fields)
        w.writeheader()
        for sc in SCENARIO_CATALOG:
            w.writerow({
                "scenario_id": sc.scenario_id, "dq_dimension": sc.dq_dimension, "domain": sc.domain,
                "tier": sc.tier, "split": sc.split, "fault_family": sc.fault_family,
                "mandatory_tag": sc.mandatory_tag or "", "primary_asset": sc.primary_asset,
                "expected_priority": sc.expected_priority, "is_anomaly": sc.ground_truth["is_anomaly"],
                "onset_time": sc.onset_time, "recovery_time": sc.recovery_time or "",
                "business_context": sc.business_context,
            })
    written.append(str(p_sc))

    # 5. domain_tier_breakdown.csv
    p_bd = out_dir / "domain_tier_breakdown.csv"
    bd_fields = ["group_type", "group_key", "n_cases", "precision", "recall", "f1", "fpr", "p1_recall", "rca_top1_accuracy"]
    with p_bd.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=bd_fields)
        w.writeheader()
        for gtype in ("by_domain", "by_tier", "by_dq_dimension", "by_severity"):
            for gk, gm in results["breakdowns_full_engine_E"][gtype].items():
                w.writerow({"group_type": gtype, "group_key": gk, **{k: gm.get(k) for k in bd_fields[2:]}})
    written.append(str(p_bd))

    # 6. seed_metrics_30.csv
    p_s30 = out_dir / "seed_metrics_30.csv"
    s30_fields = ["config_id", "seed", "precision", "recall", "f1", "fpr", "p1_recall", "eta_linear_mae_min", "eta_ml_mae_min", "rca_top1_accuracy"]
    with p_s30.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=s30_fields)
        w.writeheader()
        for cfg in ("A", "B", "C", "D", "E"):
            for m in results["seed_metrics_by_config"][cfg]:
                w.writerow({k: m.get(k) for k in s30_fields})
    written.append(str(p_s30))

    # 7. Biểu đồ SVG (4 biểu đồ trực quan phục vụ báo cáo SP-09)
    cfgs = ["A", "B", "C", "D", "E"]
    svg1 = _svg_bar_chart(
        "So sánh 5 cấu hình hệ thống (A..E) — 30 seed x 120 kịch bản doanh nghiệp",
        "Đơn vị: % (Precision, Recall, F1, P1 Recall cao hơn tốt hơn; FPR thấp hơn tốt hơn)",
        ["A. Static", "B. Stats", "C. Stats+Rules", "D. Stats+ML", "E. Full Engine"],
        [
            ("Precision", "#2563eb", [results["comparison_A_to_E"][c]["pooled"]["precision"] * 100 for c in cfgs]),
            ("Recall", "#16a34a", [results["comparison_A_to_E"][c]["pooled"]["recall"] * 100 for c in cfgs]),
            ("F1-Score", "#7c3aed", [results["comparison_A_to_E"][c]["pooled"]["f1"] * 100 for c in cfgs]),
            ("P1 Recall", "#ea580c", [results["comparison_A_to_E"][c]["pooled"]["p1_recall"] * 100 for c in cfgs]),
            ("FPR", "#dc2626", [results["comparison_A_to_E"][c]["pooled"]["fpr"] * 100 for c in cfgs]),
        ],
    )
    (out_dir / "chart_model_comparison_a_to_e.svg").write_text(svg1, encoding="utf-8")
    written.append(str(out_dir / "chart_model_comparison_a_to_e.svg"))

    doms = ["banking", "finance", "customer", "ecommerce", "telecom"]
    svg2 = _svg_bar_chart(
        "Hiệu quả Full Engine (E) theo 5 Domain Doanh nghiệp",
        "Đánh giá trên 55 bảng, 365 ngày lịch sử và 30 seed kiểm định độc lập",
        ["Banking", "Finance", "Customer", "E-commerce", "Telecom"],
        [
            ("Precision", "#2563eb", [results["breakdowns_full_engine_E"]["by_domain"][d]["precision"] * 100 for d in doms]),
            ("Recall", "#16a34a", [results["breakdowns_full_engine_E"]["by_domain"][d]["recall"] * 100 for d in doms]),
            ("P1 Recall", "#ea580c", [results["breakdowns_full_engine_E"]["by_domain"][d]["p1_recall"] * 100 for d in doms]),
            ("FPR", "#dc2626", [results["breakdowns_full_engine_E"]["by_domain"][d]["fpr"] * 100 for d in doms]),
        ],
    )
    (out_dir / "chart_domain_metrics.svg").write_text(svg2, encoding="utf-8")
    written.append(str(out_dir / "chart_domain_metrics.svg"))

    comps = results["individual_components"]
    svg3 = _svg_bar_chart(
        "Kiểm định từng Detector & Thành phần ML (Precision / Recall / FPR)",
        "Đánh giá độc lập trên bài toán mục tiêu của từng thành phần (10 seed kiểm định)",
        [c["component"].replace("CrossSeriesForecaster", "CrossSeries").replace("MultivariateDetector", "Multivar").replace("AlertClassifier", "AlertClf").replace("MLEtaPredictor", "MLEta") for c in comps],
        [
            ("Precision", "#2563eb", [c["precision"] * 100 for c in comps]),
            ("Recall", "#16a34a", [c["recall"] * 100 for c in comps]),
            ("FPR", "#dc2626", [c["fpr"] * 100 for c in comps]),
        ],
        width=1080,
        height=420,
    )
    (out_dir / "chart_detector_validation.svg").write_text(svg3, encoding="utf-8")
    written.append(str(out_dir / "chart_detector_validation.svg"))

    e_pool = results["comparison_A_to_E"]["E"]["pooled"]
    svg4 = _svg_bar_chart(
        "Sai số ETA (Batch 126M dòng @120m) & Độ chính xác RCA / Impact / Recovery",
        "Trái: Sai số MAE/P90 AE (phút, thấp hơn tốt hơn) · Phải: Tỷ lệ chính xác Full Engine E (%)",
        ["Lin MAE(m)", "Lin P90(m)", "ML MAE(m)", "ML P90(m)", "Hyb MAE(m)", "RCA Top1(%)", "Impact Rec(%)", "Recovery(%)"],
        [
            ("Giá trị đo", "#0284c7", [
                e_pool["eta_linear_mae_min"],
                e_pool["eta_linear_p90_ae_min"],
                e_pool["eta_ml_mae_min"],
                e_pool["eta_ml_p90_ae_min"],
                e_pool["eta_hybrid_mae_min"],
                e_pool["rca_top1_accuracy"] * 100,
                e_pool["downstream_impact_recall"] * 100,
                e_pool["recovery_detection_accuracy"] * 100,
            ]),
        ],
        y_max=120.0,
        y_unit="",
        width=920,
    )
    (out_dir / "chart_eta_rca_recovery.svg").write_text(svg4, encoding="utf-8")
    written.append(str(out_dir / "chart_eta_rca_recovery.svg"))

    return written
