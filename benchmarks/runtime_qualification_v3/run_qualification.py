"""SP-10 CLI: Chạy tái lập toàn bộ Runtime Qualification & Model Calibration (30 seed) và xuất JSON/CSV."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import time

from benchmarks.enterprise_validation_v2.topology import EVAL_SEEDS
from .eta_qualification import run_eta_qualification
from .priority_calibration import PRIORITY_LABELS, run_priority_calibration
from .recovery_qualification import run_recovery_qualification
from .runtime_parity import run_three_track_runtime_parity


def export_sp10_artifacts(out_dir: Path, *, eval_seeds: tuple[int, ...] = EVAL_SEEDS) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()

    prio = run_priority_calibration(eval_seeds=eval_seeds)
    parity = run_three_track_runtime_parity(seed=eval_seeds[0])
    recov = run_recovery_qualification(eval_seeds=eval_seeds)
    eta = run_eta_qualification(eval_seeds=eval_seeds)

    summary = {
        "sprint": "SP-10",
        "n_eval_seeds": len(eval_seeds),
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "priority_calibration_f85": prio,
        "runtime_parity_f86_f87": parity,
        "recovery_qualification_f88": recov,
        "eta_qualification_agent5": eta,
    }
    (out_dir / "sp10_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    # 1. priority_confusion_matrix.csv
    with (out_dir / "priority_confusion_matrix.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["policy", "expected_priority", *PRIORITY_LABELS])
        for pname, cm in (
            ("current_active_policy", prio["current_policy"]["confusion_matrix"]),
            ("shadow_proposal_pending_approval", prio["shadow_policy_proposal_pending_approval"]["confusion_matrix"]),
        ):
            for exp in PRIORITY_LABELS:
                w.writerow([pname, exp, *(cm[exp][p] for p in PRIORITY_LABELS)])

    # 2. runtime_parity_matrix.csv
    with (out_dir / "runtime_parity_matrix.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "case_id", "sp09_scenario_id", "metric", "expected_status",
            "a_status", "a_prio", "b_status", "b_prio", "c_status", "c_prio",
            "c_incident_id", "c_downstream_count", "c_delivery_attempts", "c_recovery_status",
            "parity_a_vs_b", "parity_b_vs_c", "parity_prio_b_vs_c",
        ])
        for c in parity["comparisons"]:
            a, b, r = c["track_a_sp09_adapter"], c["track_b_real_engine"], c["track_c_full_runtime"]
            w.writerow([
                c["case_id"], c["sp09_scenario_id"], c["metric"], c["expected_status"],
                a["detected_status"], a["priority"], b["detected_status"], b["priority"],
                r["detected_status"], r["priority"], r["incident_id"] or "",
                r["downstream_impact_count"], r["delivery_attempts"], r["recovery_status"],
                c["parity_status_a_vs_b"], c["parity_status_b_vs_c"], c["parity_priority_b_vs_c"],
            ])

    # 3. eta_checkpoints_and_regimes.csv
    with (out_dir / "eta_checkpoints_and_regimes.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "group_type", "group_key", "total_checkpoints", "forecast_coverage",
            "linear_mae", "linear_medae", "linear_p90", "linear_p95",
            "smoothed_mae", "smoothed_p90",
            "ml_mae", "ml_medae", "ml_p90", "ml_p95",
            "hybrid_mae", "hybrid_medae", "hybrid_p90", "hybrid_p95",
        ])
        for cp, d in eta["by_checkpoint_min"].items():
            w.writerow([
                "checkpoint_min", cp, d["total_checkpoints"], d["forecast_coverage"],
                d["linear"]["mae"], d["linear"]["medae"], d["linear"]["p90_ae"], d["linear"]["p95_ae"],
                d["smoothed"]["mae"], d["smoothed"]["p90_ae"],
                d["ml"]["mae"], d["ml"]["medae"], d["ml"]["p90_ae"], d["ml"]["p95_ae"],
                d["hybrid_stall_separated"]["mae"], d["hybrid_stall_separated"]["medae"],
                d["hybrid_stall_separated"]["p90_ae"], d["hybrid_stall_separated"]["p95_ae"],
            ])
        for reg, d in eta["by_regime"].items():
            w.writerow([
                "regime", reg, d["total_checkpoints"], d["forecast_coverage"],
                d["linear"]["mae"], d["linear"]["medae"], d["linear"]["p90_ae"], d["linear"]["p95_ae"],
                d["smoothed"]["mae"], d["smoothed"]["p90_ae"],
                d["ml"]["mae"], d["ml"]["medae"], d["ml"]["p90_ae"], d["ml"]["p95_ae"],
                d["hybrid_stall_separated"]["mae"], d["hybrid_stall_separated"]["medae"],
                d["hybrid_stall_separated"]["p90_ae"], d["hybrid_stall_separated"]["p95_ae"],
            ])

    # 4. recovery_failed_cases_sp09.csv
    with (out_dir / "recovery_failed_cases_sp09.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["seed", "scenario_id", "fault_family", "partial_value", "full_value", "mad_median", "mad_sigma", "mad_hi_fail", "mad_z_partial", "mad_status_partial", "root_cause_of_failure"])
        for row in recov["sp09_baseline"]["all_failed_cases"]:
            w.writerow([row[k] for k in ("seed", "scenario_id", "fault_family", "partial_value", "full_value", "mad_median", "mad_sigma", "mad_hi_fail", "mad_z_partial", "mad_status_partial", "root_cause_of_failure")])

    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="SP-10 Runtime Qualification & Model Calibration Runner")
    parser.add_argument("--seeds", type=int, default=30)
    parser.add_argument("--out-dir", type=str, default=str(Path(__file__).resolve().parent / "artifacts"))
    args = parser.parse_args()
    seeds = EVAL_SEEDS[: max(1, min(len(EVAL_SEEDS), int(args.seeds)))]
    s = export_sp10_artifacts(Path(args.out_dir), eval_seeds=seeds)

    pm = s["priority_calibration_f85"]["current_policy"]["metrics"]
    sh = s["priority_calibration_f85"]["shadow_policy_proposal_pending_approval"]["metrics"]
    pa = s["runtime_parity_f86_f87"]
    rc = s["recovery_qualification_f88"]
    et = s["eta_qualification_agent5"]

    print(f"=== SP-10 Qualification Complete ({len(seeds)} seeds in {s['elapsed_seconds']}s) ===")
    print(f"F-85 Current Policy : Det_P1={pm['detection_recall_on_p1']*100:.2f}% | Exact_P1={pm['exact_p1_recall']*100:.2f}% ({pm['p1_exact']}/{pm['p1_total']}) | P1->P2={pm['p1_downgraded_to_p2']} | P1->P3={pm['p1_downgraded_to_p3']} | Miss={pm['p1_missed_detection']} | P2->P1={pm['p2_escalated_to_p1']}")
    print(f"F-85 Shadow Proposal: Det_P1={sh['detection_recall_on_p1']*100:.2f}% | Exact_P1={sh['exact_p1_recall']*100:.2f}% ({sh['p1_exact']}/{sh['p1_total']}) | P1->P2={sh['p1_downgraded_to_p2']} | P1->P3={sh['p1_downgraded_to_p3']} | Miss={sh['p1_missed_detection']} | P2->P1={sh['p2_escalated_to_p1']}")
    print(f"F-86/87 Parity      : A vs B={pa['status_parity_a_vs_b']} | B vs C={pa['status_parity_b_vs_c']} | Prio B vs C={pa['priority_parity_b_vs_c']} | DB_Dup_Inc={pa['runtime_db_measured_duplicates']['duplicate_incidents_observed']} | DB_Dup_Notif={pa['runtime_db_measured_duplicates']['duplicate_notifications_observed']} | Real Workload={pa['true_monitor_day_workload_f87']['alerts_per_100_monitor_days']}/100 mon-days")
    print(f"F-88 Recovery       : SP-09={rc['sp09_baseline']['correct']}/{rc['sp09_baseline']['total']} ({rc['sp09_baseline']['accuracy']*100:.2f}%) -> SP-10 7-state={rc['sp10_seven_state_verifier']['correct']}/{rc['sp10_seven_state_verifier']['total']} ({rc['sp10_seven_state_verifier']['accuracy']*100:.2f}%)")
    ov = et["overall_forecastable_regression"]
    ew = et["sla_breach_early_warning"]
    print(f"Agent 5 ETA         : Coverage={ov['forecast_coverage']*100:.1f}% | Linear MAE={ov['linear']['mae']}m (P90={ov['linear']['p90_ae']}m) | ML MAE={ov['ml']['mae']}m (P90={ov['ml']['p90_ae']}m) | Hybrid MAE={ov['hybrid_stall_separated']['mae']}m (P90={ov['hybrid_stall_separated']['p90_ae']}m) | Breach Recall={ew['sla_breach_recall']*100:.1f}% | Lead P50={ew['lead_time_p50_min']}m | FalseEarly={ew['false_early_warnings']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
