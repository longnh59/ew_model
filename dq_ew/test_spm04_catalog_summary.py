"""Kiểm thử SP-M04 Commit 2: Danh mục cảnh báo dùng chung & tóm tắt sự cố chuẩn vận hành."""
import json
import pathlib
import unittest

import operator_summary as op_sum


class TestSPM04CatalogAndOperatorSummary(unittest.TestCase):
    def test_01_scenario_catalog_covers_all_16_dimensions_and_31_fields(self):
        cat = op_sum.load_scenario_catalog()
        errors = op_sum.validate_scenario_catalog(cat)
        self.assertEqual(errors, [], f"Lỗi cấu trúc catalog: {errors}")
        self.assertGreaterEqual(len(cat["templates"]), 32)
        dims = {t["dq_dimension"] for t in cat["templates"]}
        self.assertEqual(dims, set(op_sum.ALL_16_DQ_DIMENSIONS))
        for tpl in cat["templates"]:
            self.assertIs(tpl["enabled"], False)

    def test_02_operator_summary_vietnamese_schema_and_evidence_guards(self):
        s = op_sum.build_operator_incident_summary(
            incident_id="INC-DQ-001",
            business_domain="Finance",
            asset="fact_transaction",
            dq_dimension="VOLUME",
            title="Sản lượng giao dịch giảm bất thường",
            priority="P1",
            observed_value=650000,
            expected_range=[950000, 1050000],
            deviation_pct=-35.0,
            confidence="HIGH",
            detection_type="EARLY_DETECTION",
            business_impact=["Báo cáo doanh thu ngày", "Dashboard điều hành"],
            root_cause_candidates=[
                {"cause": "Thiếu partition nguồn upstream", "confidence": "HIGH", "evidence": []},
                {"cause": "Bảng nguồn raw_tx giảm 38%", "confidence": "MEDIUM", "evidence": ["F-01: raw_tx rows=620k"]},
            ],
            responsible_team="Data Engineering",
            suggested_actions=["Kiểm tra job nạp partition ngày 2026-12-20"],
            recovery_conditions=["Đo lại rows_inserted nằm trong dải [950000, 1050000]"],
            openmetadata_refs={"table_fqn": "dwh.finance.fact_transaction"},
        )
        self.assertTrue(s["approval_required"])
        self.assertFalse(s["auto_remediation_executed"])
        # Không có bằng chứng -> tự động hạ confidence về LOW và gắn UNVERIFIED_HYPOTHESIS
        self.assertEqual(s["root_cause_candidates"][0]["confidence"], "LOW")
        self.assertEqual(s["root_cause_candidates"][0]["status"], "UNVERIFIED_HYPOTHESIS")
        self.assertEqual(s["root_cause_candidates"][1]["status"], "ROOT_CAUSE_CANDIDATE")

    def test_03_operator_summary_blocks_pii_raw_rows_and_secrets(self):
        base = dict(
            incident_id="INC-SEC-1",
            business_domain="Banking",
            asset="fact_tx",
            dq_dimension="VALIDITY",
            title="Vi phạm định dạng",
            priority="P2",
            observed_value=0.05,
            detection_type="DETECTIVE",
        )
        with self.assertRaises(op_sum.OperatorSummarySafetyError):
            op_sum.build_operator_incident_summary(**base, extra_metadata={"raw_rows": [{"id": 1}]})
        with self.assertRaises(op_sum.OperatorSummarySafetyError):
            op_sum.build_operator_incident_summary(**base, suggested_actions=["Liên hệ user@bank.vn"])
        with self.assertRaises(op_sum.OperatorSummarySafetyError):
            op_sum.build_operator_incident_summary(**base, extra_metadata={"api_key": "secret123"})
        with self.assertRaises(op_sum.OperatorSummarySafetyError):
            op_sum.build_operator_incident_summary(**base, suggested_actions=["Gọi số 0912345678"])

    def test_04_spm04_feature_flags_default_false_in_defaults_json(self):
        dpath = pathlib.Path(__file__).resolve().parent / "defaults.json"
        defaults = json.loads(dpath.read_text(encoding="utf-8"))
        self.assertIn("spm04", defaults)
        for flag_name, val in defaults["spm04"].items():
            self.assertIs(val, False, f"Cờ spm04.{flag_name} phải mặc định False")


if __name__ == "__main__":
    unittest.main()
