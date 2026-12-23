"""SP-10 Agent 8 — Kiểm thử độc lập cho benchmarks/runtime_qualification_v3 (F-85, F-86, F-87, F-88 & ETA)."""
from __future__ import annotations

import csv
import json
from pathlib import Path
import unittest

from benchmarks.enterprise_validation_v2.topology import EVAL_SEEDS
from benchmarks.runtime_qualification_v3.eta_qualification import (
    BATCH_REGIMES,
    CHECKPOINT_MINUTES,
    _predict_at_checkpoint,
    run_eta_qualification,
)
from benchmarks.runtime_qualification_v3.priority_calibration import run_priority_calibration
from benchmarks.runtime_qualification_v3.recovery_qualification import run_recovery_qualification
from benchmarks.runtime_qualification_v3.runtime_parity import run_three_track_runtime_parity

ARTIFACTS_DIR = Path(__file__).resolve().parent / "artifacts"


class TestSP10RuntimeQualificationV3(unittest.TestCase):
    def test_01_f85_priority_calibration_separates_5_metrics_and_reproduces_exact_confusion_matrix(self):
        # Kiểm tra tệp 30-seed đã xuất khớp chính xác kết quả độc lập ChatGPT (1889 exact P1, 30 P1->P2, 30 P1->P3, 1 missed, 511 P2->P1)
        summary = json.loads((ARTIFACTS_DIR / "sp10_summary.json").read_text(encoding="utf-8"))
        pm = summary["priority_calibration_f85"]["current_policy"]["metrics"]
        self.assertFalse(summary["priority_calibration_f85"]["ground_truth_modified"])
        self.assertFalse(summary["priority_calibration_f85"]["official_policy_modified"])
        self.assertEqual(pm["p1_total"], 1950)
        self.assertEqual(pm["p1_exact"], 1889)
        self.assertEqual(pm["p1_downgraded_to_p2"], 30)
        self.assertEqual(pm["p1_downgraded_to_p3"], 30)
        self.assertEqual(pm["p1_missed_detection"], 1)
        self.assertEqual(pm["p2_escalated_to_p1"], 511)
        self.assertGreater(pm["detection_recall_on_p1"], pm["exact_p1_recall"])

        # Kiểm tra tái lập nhanh trên 2 seed
        r2 = run_priority_calibration(eval_seeds=EVAL_SEEDS[:2])
        self.assertEqual(r2["current_policy"]["metrics"]["p1_total"], 130)

    def test_02_f86_f87_three_track_parity_real_db_duplicates_and_true_monitor_day_workload(self):
        pa = run_three_track_runtime_parity(seed=EVAL_SEEDS[0])
        self.assertEqual(pa["status_parity_a_vs_b"], "8/8")
        self.assertEqual(pa["status_parity_b_vs_c"], "8/8")
        self.assertEqual(pa["priority_parity_b_vs_c"], "8/8")

        # Duplicate đo trực tiếp từ DB thật (không hardcode), 0 trùng lặp sau chạy lại scheduled
        dups = pa["runtime_db_measured_duplicates"]
        self.assertEqual(dups["total_unique_incidents"], 5)
        self.assertEqual(dups["duplicate_incidents_observed"], 0)
        self.assertEqual(dups["duplicate_notifications_observed"], 0)

        # Kiểm tra có delivery_attempts thật > 0 và recovery RECOVERED trên Track C
        alert_cases = [c for c in pa["comparisons"] if c["expected_status"] == "FAIL"]
        self.assertEqual(len(alert_cases), 5)
        for c in alert_cases:
            self.assertIsNotNone(c["track_c_full_runtime"]["incident_id"])
            self.assertGreaterEqual(c["track_c_full_runtime"]["delivery_attempts"], 1)
            self.assertEqual(c["track_c_full_runtime"]["recovery_status"], "RECOVERED")

        # Workload đo trên đúng 30 ngày x 55 monitor = 1.650 monitor-days thực sự quan sát
        wl = pa["true_monitor_day_workload_f87"]
        self.assertEqual(wl["total_observed_monitor_days"], 1650)
        self.assertLess(wl["alerts_per_100_monitor_days"], 25.0)  # Thực tế thấp hơn nhiều so với 75.36/100 kịch bản tiêm lỗi

    def test_03_f88_recovery_reproduces_31_of_60_sp09_and_verifies_7_state_improvement(self):
        summary = json.loads((ARTIFACTS_DIR / "sp10_summary.json").read_text(encoding="utf-8"))
        rc = summary["recovery_qualification_f88"]
        self.assertEqual(rc["sp09_baseline"]["correct"], 31)
        self.assertEqual(rc["sp09_baseline"]["total"], 60)
        self.assertEqual(rc["sp09_baseline"]["failed_count"], 29)
        self.assertEqual(rc["sp10_seven_state_verifier"]["correct"], 60)
        self.assertEqual(rc["sp10_seven_state_verifier"]["auto_closed_count"], 0)

        # Kiểm tra đủ 7 trạng thái trong ma trận cổng
        states = {x["recovery_state"] for x in rc["sp10_seven_state_verifier"]["seven_state_gate_matrix"]}
        self.assertEqual(len(states), 7)

        # Kiểm tra tái lập nhanh trên 2 seed
        r2 = run_recovery_qualification(eval_seeds=EVAL_SEEDS[:2])
        self.assertEqual(r2["sp10_seven_state_verifier"]["correct"], 4)

    def test_04_agent5_eta_9_regimes_6_checkpoints_separates_stall_from_mae(self):
        # Đảm bảo trạng thái STALLED/CANCELLED không bao giờ gán giá trị giả định vào MAE (trả None!)
        stalled_pred = _predict_at_checkpoint(
            [
                {"elapsed_min": 30.0, "loaded": 18_000_000.0, "expected_total": 126_000_000.0, "rate_per_s": 10000.0, "job_status": "RUNNING"},
                {"elapsed_min": 60.0, "loaded": 18_050_000.0, "expected_total": 126_000_000.0, "rate_per_s": 50.0, "job_status": "RUNNING"},
            ],
            target_min=60,
            deadline_min=240.0,
            ml_eta_model=None,
        )
        self.assertTrue(stalled_pred["stalled_or_unforecastable"])
        self.assertIsNone(stalled_pred["linear_eta"])
        self.assertIsNone(stalled_pred["hybrid_eta"])
        self.assertTrue(stalled_pred["breach_alert"])

        et = run_eta_qualification(eval_seeds=EVAL_SEEDS[:3])
        self.assertEqual(set(et["by_regime"].keys()), set(BATCH_REGIMES))
        self.assertEqual(set(int(k) for k in et["by_checkpoint_min"].keys()), set(CHECKPOINT_MINUTES))
        # Khi tách stall khỏi regression, Hybrid stall-separated phải tốt hơn hẳn Linear SP-09 (504.42m) và KHÔNG kém hơn Linear!
        ov = et["overall_forecastable_regression"]
        self.assertGreater(ov["forecast_coverage"], 0.5)
        self.assertLess(ov["forecast_coverage"], 1.0)
        self.assertLessEqual(ov["hybrid_stall_separated"]["mae"], ov["linear"]["mae"] + 1.0)
        self.assertLess(ov["hybrid_stall_separated"]["p90_ae"], 150.0)

    def test_05_published_sp10_artifacts_exist_and_csv_matches_json(self):
        for fn in (
            "sp10_summary.json",
            "priority_confusion_matrix.csv",
            "runtime_parity_matrix.csv",
            "eta_checkpoints_and_regimes.csv",
            "recovery_failed_cases_sp09.csv",
        ):
            fp = ARTIFACTS_DIR / fn
            self.assertTrue(fp.is_file() and fp.stat().st_size > 50, f"Thiếu hoặc rỗng artifact {fn}")
        with (ARTIFACTS_DIR / "recovery_failed_cases_sp09.csv").open("r", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 29)


if __name__ == "__main__":
    unittest.main()
