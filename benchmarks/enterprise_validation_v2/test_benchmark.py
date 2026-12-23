"""SP-09 Phase 6 — Kiểm thử độc lập cho bộ kiểm định mô hình doanh nghiệp (benchmarks/enterprise_validation_v2).

Kiểm tra bắt buộc:
1. Quy mô mô phỏng: >=5 domain, >=50 bảng (55 bảng), DAG lineage nhiều tầng, >=365 ngày lịch sử metric.
2. Danh mục kịch bản: >=100 kịch bản (120), đủ 16 nhóm DQ-01..DQ-16, đủ 15 kịch bản bắt buộc, đủ trường bắt buộc, tách test & holdout_novel.
3. Chống Data Leakage & Future Leakage: không có khóa ground_truth trong đầu vào detector; thay đổi dữ liệu tương lai (> t_onset) không làm đổi dự báo tại t_onset.
4. Chống Circular Validation: ML huấn luyện tách biệt trên TRAIN_SEEDS != EVAL_SEEDS; AI Advisor không làm ground truth, chặn evidence ảo & hạ khẳng định quá mức.
5. Tính tái lập tất định & đối chiếu toàn vẹn các tệp CSV/JSON/SVG 30-seed đã xuất.
"""
from __future__ import annotations

from copy import deepcopy
import csv
import json
from pathlib import Path
import unittest

from benchmarks.enterprise_validation_v2.engine_adapter import (
    evaluate_observation_with_config,
    train_ml_models_on_train_split,
)
from benchmarks.enterprise_validation_v2.evaluator import run_full_enterprise_validation
from benchmarks.enterprise_validation_v2.injector import (
    FORBIDDEN_DETECTOR_KEYS,
    assert_no_label_leakage,
    inject_scenario_observation,
    strip_ground_truth_for_detector,
)
from benchmarks.enterprise_validation_v2.scenarios import (
    DQ_DIMENSIONS,
    MANDATORY_TAGS,
    SCENARIO_CATALOG,
)
from benchmarks.enterprise_validation_v2.topology import (
    ASSET_SPECS,
    EVAL_SEEDS,
    NUM_DAYS,
    SPLIT_BOUNDS,
    TRAIN_SEEDS,
    build_lineage_graph,
    generate_enterprise_baseline,
    get_all_downstream,
)

ARTIFACTS_DIR = Path(__file__).resolve().parent / "artifacts"


class TestEnterpriseValidationV2SP09(unittest.TestCase):
    def test_01_enterprise_topology_5_domains_55_tables_365_days_and_dag(self):
        domains = {a.domain for a in ASSET_SPECS}
        self.assertEqual(domains, {"banking", "finance", "customer", "ecommerce", "telecom"})
        self.assertGreaterEqual(len(ASSET_SPECS), 50)
        self.assertEqual(NUM_DAYS, 365)

        ups_map, dns_map = build_lineage_graph()
        # Kiểm tra đồ thị DAG không có chu trình (DFS 3 màu)
        color: dict[str, int] = {}

        def _has_cycle(node: str) -> bool:
            color[node] = 1
            for nxt in dns_map.get(node, []):
                if color.get(nxt) == 1 or (color.get(nxt, 0) == 0 and _has_cycle(nxt)):
                    return True
            color[node] = 2
            return False

        for fqn in ups_map:
            if color.get(fqn, 0) == 0:
                self.assertFalse(_has_cycle(fqn), f"Phát hiện chu trình lineage tại {fqn}")

        # Kiểm tra chuỗi lan truyền đa tầng & liên domain
        bank_dn = get_all_downstream("dwh.banking.raw_core_txn", dns_map)
        self.assertGreaterEqual(len(bank_dn), 4)
        self.assertTrue(any(d.startswith("dwh.finance.") for d in bank_dn))

        base = generate_enterprise_baseline(EVAL_SEEDS[0])
        self.assertEqual(len(base["dates"]), 365)
        self.assertEqual(len(base["series"]), len(ASSET_SPECS))
        for fqn, s in base["series"].items():
            self.assertEqual(len(s["row_count"]), 365, f"Thiếu 365 ngày cho {fqn}")

    def test_02_catalog_120_scenarios_16_dq_dimensions_and_all_15_mandatory_tags(self):
        self.assertGreaterEqual(len(SCENARIO_CATALOG), 100)
        ids = [s.scenario_id for s in SCENARIO_CATALOG]
        self.assertEqual(len(ids), len(set(ids)), "scenario_id không được trùng lặp")

        dims_covered = {s.dq_dimension for s in SCENARIO_CATALOG}
        self.assertEqual(dims_covered, set(DQ_DIMENSIONS))

        tags_covered = {s.mandatory_tag for s in SCENARIO_CATALOG if s.mandatory_tag}
        missing_tags = set(MANDATORY_TAGS) - tags_covered
        self.assertFalse(missing_tags, f"Thiếu kịch bản bắt buộc: {missing_tags}")

        # Tách biệt tập seed huấn luyện vs kiểm định và tách thời gian test vs holdout_novel
        self.assertTrue(set(TRAIN_SEEDS).isdisjoint(set(EVAL_SEEDS)))
        self.assertEqual(len(EVAL_SEEDS), 30)
        test_lo, test_hi = SPLIT_BOUNDS["test"]
        ho_lo, ho_hi = SPLIT_BOUNDS["holdout_novel"]
        self.assertLess(test_hi, ho_lo)

        holdout_cnt = 0
        for sc in SCENARIO_CATALOG:
            d = sc.to_dict()
            for req in ("scenario_id", "business_context", "ground_truth", "expected_priority", "affected_assets", "onset_time", "expected_detection_window", "recovery_time"):
                self.assertIn(req, d)
            if sc.split == "holdout_novel":
                holdout_cnt += 1
                self.assertTrue(ho_lo <= sc.onset_day_idx <= ho_hi, f"{sc.scenario_id} nằm ngoài vùng thời gian holdout_novel")
            else:
                self.assertTrue(test_lo <= sc.onset_day_idx <= test_hi, f"{sc.scenario_id} nằm ngoài vùng thời gian test")
        self.assertGreaterEqual(holdout_cnt, 12)

    def test_03_zero_data_leakage_future_mutation_invariance_and_non_circular_ai(self):
        base = generate_enterprise_baseline(EVAL_SEEDS[0])
        ml_models = train_ml_models_on_train_split()

        # 1. Cố tình nhồi khóa đáp án vào gói dữ liệu -> assert_no_label_leakage phải chặn cứng
        with self.assertRaises(AssertionError):
            assert_no_label_leakage({"asset_fqn": "dwh.banking.raw_core_txn", "ground_truth": {"is_anomaly": True}})
        with self.assertRaises(AssertionError):
            assert_no_label_leakage({"nested": [{"fault_family": "silent_failure"}]})

        # 2. Kiểm tra bất biến tương lai (Future Mutation Invariance): sửa dữ liệu sau ngày t_onset KHÔNG được làm thay đổi dự báo tại t_onset!
        sample_sc = next(s for s in SCENARIO_CATALOG if s.fault_family == "volume_sudden_drop")
        obs_orig, _ = inject_scenario_observation(base, sample_sc, seed=EVAL_SEEDS[0])
        obs_clean = strip_ground_truth_for_detector(obs_orig)
        self.assertTrue(FORBIDDEN_DETECTOR_KEYS.isdisjoint(set(obs_clean.keys())))
        pred_orig = evaluate_observation_with_config(obs_clean, config_id="E", ml_models=ml_models)

        mutated_base = deepcopy(base)
        t_on = sample_sc.onset_day_idx
        for k in range(t_on + 1, NUM_DAYS):
            mutated_base["series"][sample_sc.primary_asset]["row_count"][k] = 999_999_999.0
            mutated_base["series"][sample_sc.primary_asset]["null_rate"][k] = 0.99
        obs_mut, _ = inject_scenario_observation(mutated_base, sample_sc, seed=EVAL_SEEDS[0])
        pred_mut = evaluate_observation_with_config(strip_ground_truth_for_detector(obs_mut), config_id="E", ml_models=ml_models)
        self.assertEqual(pred_orig["status"], pred_mut["status"])
        self.assertEqual(pred_orig["detectors_fired"], pred_mut["detectors_fired"])

        # 3. Kiểm tra bảo vệ P1 của AlertClassifier (KHÔNG bao giờ hạ mức P1 dù xác suất rất thấp)
        self.assertFalse(ml_models["alert_clf"].should_demote("P1", 0.01, threshold=0.99))

    def test_04_deterministic_reproducibility_and_system_a_to_e_properties(self):
        r1 = run_full_enterprise_validation(eval_seeds=EVAL_SEEDS[:2])
        r2 = run_full_enterprise_validation(eval_seeds=EVAL_SEEDS[:2])
        self.assertEqual(r1["comparison_A_to_E"]["E"]["pooled"], r2["comparison_A_to_E"]["E"]["pooled"])
        self.assertEqual(r1["individual_components"], r2["individual_components"])

        a_p = r1["comparison_A_to_E"]["A"]["pooled"]
        b_p = r1["comparison_A_to_E"]["B"]["pooled"]
        c_p = r1["comparison_A_to_E"]["C"]["pooled"]
        e_p = r1["comparison_A_to_E"]["E"]["pooled"]

        # Full Engine (E) phải vượt rõ rệt Static Baseline (A) & Statistical Only (B) về F1 và P1 Recall
        self.assertGreater(e_p["f1"], a_p["f1"])
        self.assertGreater(e_p["f1"], b_p["f1"])
        self.assertGreater(e_p["p1_recall"], b_p["p1_recall"])
        # ML không được làm giảm P1 recall so với Statistical + Rules (C)
        self.assertGreaterEqual(e_p["p1_recall"], c_p["p1_recall"])
        # Kiểm tra AI Advisor không làm ground truth & chặn evidence ảo
        ai_aud = r1["value_assessment"]["ai_advisor_audit"]
        self.assertFalse(ai_aud["ai_used_as_ground_truth"])
        self.assertTrue(ai_aud["hallucinated_evidence_blocked"])
        self.assertTrue(ai_aud["pass_case_no_false_breach_claim"])
        self.assertTrue(ai_aud["read_only_verified"])

    def test_05_published_30_seed_artifacts_exist_valid_and_consistent(self):
        expected_files = (
            "summary.json",
            "model_comparison.csv",
            "detector_validation.csv",
            "scenario_catalog.csv",
            "domain_tier_breakdown.csv",
            "seed_metrics_30.csv",
            "chart_model_comparison_a_to_e.svg",
            "chart_domain_metrics.svg",
            "chart_detector_validation.svg",
            "chart_eta_rca_recovery.svg",
        )
        for fn in expected_files:
            fp = ARTIFACTS_DIR / fn
            self.assertTrue(fp.is_file() and fp.stat().st_size > 100, f"Thiếu hoặc rỗng artifact {fn}")

        summary = json.loads((ARTIFACTS_DIR / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["meta"]["n_eval_seeds"], 30)
        self.assertEqual(summary["meta"]["n_scenario_templates"], len(SCENARIO_CATALOG))

        with (ARTIFACTS_DIR / "model_comparison.csv").open("r", encoding="utf-8") as f:
            cmp_rows = {row["config_id"]: row for row in csv.DictReader(f)}
        self.assertEqual(set(cmp_rows.keys()), {"A", "B", "C", "D", "E"})
        for cfg in ("A", "B", "C", "D", "E"):
            self.assertAlmostEqual(
                float(cmp_rows[cfg]["f1"]),
                float(summary["comparison_A_to_E"][cfg]["pooled"]["f1"]),
                places=4,
            )


if __name__ == "__main__":
    unittest.main()
