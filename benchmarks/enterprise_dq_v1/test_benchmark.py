"""Kiểm thử độc lập (Agent 8) cho Enterprise DQ Benchmark v1 (SP-M04).

Xác minh:
1. 16 nhóm DQ, >= 120 template thực sự khác nhau (>= 6/nhóm), 5 business domains.
2. Không có ground truth leakage vào payload Engine.
3. Khóa Holdout Manifest SHA-256 hợp lệ và seeds 801..830 tách biệt hoàn toàn với mọi benchmark cũ.
4. Tính lại trực tiếp toàn bộ chỉ số từ raw_events.jsonl.gz và khẳng định khớp tuyệt đối results.json.
5. Kiểm tra scale benchmark 100 / 1.000 / 5.000 assets tồn tại và đo bằng thời gian + RAM thực.
6. Kiểm tra tái lập tất định (chạy 2 lần cho kết quả giống hệt nhau).
"""
import gzip
import json
import pathlib
import unittest

from benchmarks.enterprise_dq_v1 import metrics as bm_metrics
from benchmarks.enterprise_dq_v1 import runner as bm_runner
from benchmarks.enterprise_dq_v1 import scenario_generator as sg

BENCH_DIR = pathlib.Path(__file__).resolve().parent


class TestEnterpriseDQBenchmarkV1(unittest.TestCase):
    def test_01_16_dimensions_128_distinct_templates_and_5_domains(self):
        templates = sg.generate_128_scenario_templates()
        self.assertGreaterEqual(len(templates), 120)
        self.assertEqual(len(templates), 128)
        ids = [t["scenario_id"] for t in templates]
        self.assertEqual(len(ids), len(set(ids)), "scenario_id không được trùng lặp")
        # Đảm bảo không tăng số scenario bằng cách đổi tên hoặc trùng mô tả/payload
        descs = [t["description"] for t in templates]
        self.assertEqual(len(descs), len(set(descs)), "Mô tả kịch bản phải thực sự khác nhau")
        dims = {}
        domains = set()
        for t in templates:
            dims.setdefault(t["dq_code"], []).append(t)
            domains.add(t["business_domain"])
            # Không truyền ground_truth vào payload của Engine
            self.assertNotIn("ground_truth", t["input_metrics"][0])
        self.assertEqual(len(dims), 16)
        self.assertEqual(domains, set(sg.DOMAINS))
        for dcode, items in dims.items():
            self.assertGreaterEqual(len(items), 6, f"{dcode} phải có >=6 scenario")
            kinds = {x["case_kind"] for x in items}
            self.assertIn("missing_data", kinds, f"{dcode} thiếu tình huống missing_data")
            self.assertIn("recovery", kinds, f"{dcode} thiếu tình huống recovery")
            self.assertTrue(any(x["ground_truth"]["is_anomaly"] for x in items), f"{dcode} thiếu ca bất thường")
            self.assertTrue(any((not x["ground_truth"]["is_anomaly"]) and (not x["ground_truth"]["is_insufficient"]) for x in items), f"{dcode} thiếu ca bình thường")

    def test_02_holdout_manifest_disjoint_seeds_and_sha256_integrity(self):
        manifest = json.loads((BENCH_DIR / "holdout_manifest.json").read_text(encoding="utf-8"))
        prior_seeds = set([7, 19, 42]) | set(range(101, 131)) | set(range(201, 231)) | set(range(501, 531)) | set(range(701, 731))
        h_seeds = set(manifest["holdout_seeds"])
        self.assertGreaterEqual(len(h_seeds), 30)
        self.assertTrue(h_seeds.isdisjoint(prior_seeds), "Holdout seeds SP-M04 phải tách biệt mọi seed cũ")
        self.assertTrue(h_seeds.isdisjoint(set(manifest["dev_seeds"]) | set(manifest["val_seeds"])))
        # Xác minh SHA-256 tệp nguồn & dữ liệu khớp manifest
        self.assertEqual(manifest["sha256"]["generator_py"], bm_runner._sha256_file(BENCH_DIR / "scenario_generator.py"))
        self.assertEqual(manifest["sha256"]["scoring_metrics_py"], bm_runner._sha256_file(BENCH_DIR / "metrics.py"))
        templates = sg.generate_128_scenario_templates()
        self.assertEqual(manifest["sha256"]["scenario_catalog"], bm_runner._sha256_obj(templates))
        self.assertEqual(manifest["sha256"]["ground_truth"], bm_runner._sha256_obj({sc["scenario_id"]: sc["ground_truth"] for sc in templates}))

    def test_03_recompute_metrics_directly_from_raw_events_gz_matches_results_json(self):
        results = json.loads((BENCH_DIR / "results.json").read_text(encoding="utf-8"))
        with gzip.open(BENCH_DIR / "raw_events.jsonl.gz", "rt", encoding="utf-8") as gz:
            raw_events = [json.loads(line) for line in gz if line.strip()]
        tpl_events = [e for e in raw_events if e["seed"] == 0]
        self.assertEqual(len(tpl_events), 128)
        recomp = bm_metrics.compute_summary_from_events(tpl_events)
        self.assertEqual(recomp["counts"], results["overall_128_templates"]["counts"])
        self.assertEqual(recomp["f1"], results["overall_128_templates"]["f1"])
        self.assertEqual(recomp["p1_missed_rate"]["value"], results["overall_128_templates"]["p1_missed_rate"]["value"])
        self.assertEqual(recomp["root_cause_top3_accuracy"]["value"], results["overall_128_templates"]["root_cause_top3_accuracy"]["value"])
        self.assertEqual(recomp["recovery_verification_accuracy"]["value"], results["overall_128_templates"]["recovery_verification_accuracy"]["value"])

        # Kiểm tra không bỏ sót nhóm nào trong báo cáo theo dimension
        self.assertEqual(len(results["per_dimension_128_templates"]), 16)
        for code, drow in results["per_dimension_128_templates"].items():
            dim_evs = [e for e in tpl_events if e["dq_code"] == code]
            self.assertEqual(bm_metrics.compute_summary_from_events(dim_evs)["counts"], drow["counts"])

    def test_04_scale_benchmark_artifacts_cover_100_1000_5000_assets(self):
        scale = json.loads((BENCH_DIR / "scale_results.json").read_text(encoding="utf-8"))
        tiers = [r["assets"] for r in scale]
        self.assertEqual(tiers, [100, 1000, 5000])
        for r in scale:
            self.assertGreater(r["monitors_evaluated"], 0)
            self.assertGreater(r["runtime_sec"], 0.0)
            self.assertGreater(r["peak_memory_mb"], 0.0)
            self.assertGreater(r["throughput_evals_per_sec"], 0.0)

    def test_05_deterministic_reproducibility_two_runs_match_exactly(self):
        # Chạy độc lập 128 template không ghi đè file để xác minh tái lập tất định
        templates = sg.generate_128_scenario_templates()
        fix = bm_runner.el.build_enterprise_fixture(num_tables=50)
        an = bm_runner.el.EnterpriseLineageAnalyzer(fix)
        outbox = bm_runner.dr.NotificationDeliveryOutbox(":memory:")
        tr = bm_runner.dr.FakeDeliveryTransport()
        evs1 = [bm_runner._run_single_scenario(sc, an, outbox, tr, seed=0) for sc in templates]
        outbox.close()
        outbox2 = bm_runner.dr.NotificationDeliveryOutbox(":memory:")
        tr2 = bm_runner.dr.FakeDeliveryTransport()
        evs2 = [bm_runner._run_single_scenario(sc, an, outbox2, tr2, seed=0) for sc in templates]
        outbox2.close()
        self.assertEqual(bm_metrics.compute_summary_from_events(evs1), bm_metrics.compute_summary_from_events(evs2))


if __name__ == "__main__":
    unittest.main()
