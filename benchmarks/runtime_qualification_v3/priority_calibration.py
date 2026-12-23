"""SP-10 Agent 2 (F-85 HIGH): Hiệu chuẩn & Phân tích Ma trận nhầm lẫn Mức ưu tiên P1/P2/P3/NONE.

Không sửa nhãn ground truth để tăng điểm.
Không tự thay đổi chính sách ưu tiên chính thức chưa được phê duyệt.
Tách bạch rõ 5 chỉ số:
  1. Detection Recall trên tập P1 (bắt được bất thường ở bất kỳ mức ưu tiên nào)
  2. Exact P1 Recall (bắt đúng chính xác nhãn P1)
  3. P1 Downgrade Rate (P1 bị hạ xuống P2 hoặc P3)
  4. P1 Missed Detection Rate (P1 bị bỏ sót -> NONE)
  5. P1 False Escalation Rate (P2/P3/NONE bị nâng nhầm lên P1)
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from benchmarks.enterprise_validation_v2.engine_adapter import (
    evaluate_observation_with_config,
    train_ml_models_on_train_split,
)
from benchmarks.enterprise_validation_v2.injector import (
    inject_scenario_observation,
    strip_ground_truth_for_detector,
)
from benchmarks.enterprise_validation_v2.scenarios import SCENARIO_CATALOG
from benchmarks.enterprise_validation_v2.topology import EVAL_SEEDS, generate_enterprise_baseline

PRIORITY_LABELS = ("P1", "P2", "P3", "NONE")


def _shadow_policy_proposal_priority(
    *,
    status: str,
    tier: int,
    signal_kind: str,
    detectors_fired: list[str],
) -> str:
    """Đề xuất chính sách SHADOW (CHƯA áp dụng chính thức, chờ phê duyệt quản trị):
    - Batch SLA 126M (batch_eta) & Schema/Reconciliation/Segment FAIL giữ P1 kể cả Tier 3/4 nếu gắn cờ SLA critical.
    - Drift chậm (null_drift, distribution_drift, pipeline runtime drift) và validity/consistency trên Tier 2 mặc định P2 thay vì nâng hết lên P1.
    """
    if status == "PASS" or status == "INSUFFICIENT_DATA":
        return "NONE"
    if status == "WARN":
        return "P2" if tier == 1 else "P3"
    # status == FAIL
    if signal_kind == "batch_eta":
        return "P1"
    if signal_kind in ("null_drift", "distribution_drift") and tier >= 1:
        return "P2"
    if signal_kind in ("validity", "consistency") and tier >= 2:
        return "P2"
    if tier == 1:
        return "P1"
    if tier == 2:
        return "P2"
    return "P3"


def run_priority_calibration(
    *,
    eval_seeds: tuple[int, ...] = EVAL_SEEDS,
) -> dict[str, Any]:
    """Chạy 30 seed x 120 kịch bản (3.600 lượt) xuất Confusion Matrix P1/P2/P3/NONE & phân tích đầy đủ F-85."""
    ml_models = train_ml_models_on_train_split()

    cm: dict[str, dict[str, int]] = {exp: {pred: 0 for pred in PRIORITY_LABELS} for exp in PRIORITY_LABELS}
    cm_shadow: dict[str, dict[str, int]] = {exp: {pred: 0 for pred in PRIORITY_LABELS} for exp in PRIORITY_LABELS}

    misclass_details: dict[str, Counter] = {
        "p1_to_p2": Counter(),
        "p1_to_p3": Counter(),
        "p1_to_none": Counter(),
        "p2_to_p1": Counter(),
        "p3_to_p1": Counter(),
        "none_to_p1": Counter(),
    }
    scenario_meta: dict[str, dict[str, Any]] = {}

    for seed in eval_seeds:
        base = generate_enterprise_baseline(seed)
        for sc in SCENARIO_CATALOG:
            obs_raw, _ = inject_scenario_observation(base, sc, seed=seed)
            obs_clean = strip_ground_truth_for_detector(obs_raw)
            pred = evaluate_observation_with_config(obs_clean, config_id="E", ml_models=ml_models)

            exp_p = sc.expected_priority
            pred_p = pred["priority"] if pred["alerted"] else "NONE"
            cm[exp_p][pred_p] += 1

            sh_p = _shadow_policy_proposal_priority(
                status=pred["status"],
                tier=sc.tier,
                signal_kind=obs_clean["signal_kind"],
                detectors_fired=pred["detectors_fired"],
            )
            cm_shadow[exp_p][sh_p] += 1

            sid = sc.scenario_id
            scenario_meta[sid] = {
                "scenario_id": sid,
                "dq_dimension": sc.dq_dimension,
                "domain": sc.domain,
                "tier": sc.tier,
                "fault_family": sc.fault_family,
                "split": sc.split,
                "signal_kind": obs_clean["signal_kind"],
                "expected_priority": exp_p,
            }

            if exp_p == "P1" and pred_p == "P2":
                misclass_details["p1_to_p2"][sid] += 1
            elif exp_p == "P1" and pred_p == "P3":
                misclass_details["p1_to_p3"][sid] += 1
            elif exp_p == "P1" and pred_p == "NONE":
                misclass_details["p1_to_none"][sid] += 1
            elif exp_p == "P2" and pred_p == "P1":
                misclass_details["p2_to_p1"][sid] += 1
            elif exp_p == "P3" and pred_p == "P1":
                misclass_details["p3_to_p1"][sid] += 1
            elif exp_p == "NONE" and pred_p == "P1":
                misclass_details["none_to_p1"][sid] += 1

    def _summarize_cm(mat: dict[str, dict[str, int]]) -> dict[str, Any]:
        p1_tot = sum(mat["P1"].values())
        p1_exact = mat["P1"]["P1"]
        p1_to_p2 = mat["P1"]["P2"]
        p1_to_p3 = mat["P1"]["P3"]
        p1_missed = mat["P1"]["NONE"]
        p1_detected_any = p1_exact + p1_to_p2 + p1_to_p3

        non_p1_tot = sum(sum(mat[k].values()) for k in ("P2", "P3", "NONE"))
        p2_to_p1 = mat["P2"]["P1"]
        p3_to_p1 = mat["P3"]["P1"]
        none_to_p1 = mat["NONE"]["P1"]
        false_esc_p1 = p2_to_p1 + p3_to_p1 + none_to_p1
        total_pred_p1 = p1_exact + false_esc_p1

        return {
            "p1_total": p1_tot,
            "p1_exact": p1_exact,
            "p1_downgraded_to_p2": p1_to_p2,
            "p1_downgraded_to_p3": p1_to_p3,
            "p1_missed_detection": p1_missed,
            "detection_recall_on_p1": round(p1_detected_any / p1_tot, 4) if p1_tot else 0.0,
            "exact_p1_recall": round(p1_exact / p1_tot, 4) if p1_tot else 0.0,
            "p1_downgrade_rate": round((p1_to_p2 + p1_to_p3) / p1_tot, 4) if p1_tot else 0.0,
            "p1_missed_detection_rate": round(p1_missed / p1_tot, 4) if p1_tot else 0.0,
            "p2_escalated_to_p1": p2_to_p1,
            "p3_escalated_to_p1": p3_to_p1,
            "none_escalated_to_p1": none_to_p1,
            "total_false_p1_escalations": false_esc_p1,
            "p1_false_escalation_rate": round(false_esc_p1 / non_p1_tot, 4) if non_p1_tot else 0.0,
            "exact_p1_precision": round(p1_exact / total_pred_p1, 4) if total_pred_p1 else 0.0,
        }

    def _expand(counter: Counter) -> list[dict[str, Any]]:
        return [
            {**scenario_meta[sid], "count": cnt}
            for sid, cnt in sorted(counter.items(), key=lambda x: (-x[1], x[0]))
        ]

    return {
        "n_eval_seeds": len(eval_seeds),
        "n_scenarios": len(SCENARIO_CATALOG),
        "total_runs": len(eval_seeds) * len(SCENARIO_CATALOG),
        "ground_truth_modified": False,
        "official_policy_modified": False,
        "current_policy": {
            "confusion_matrix": cm,
            "metrics": _summarize_cm(cm),
        },
        "misclassification_breakdown": {k: _expand(v) for k, v in misclass_details.items()},
        "shadow_policy_proposal_pending_approval": {
            "status": "SHADOW_ONLY_NOT_ACTIVE",
            "confusion_matrix": cm_shadow,
            "metrics": _summarize_cm(cm_shadow),
        },
    }
