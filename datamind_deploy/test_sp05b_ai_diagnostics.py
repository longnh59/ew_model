"""SP-05B Regression Tests cho Agent 4 (AI Diagnostic Quality).

Tái hiện lỗi trước khi sửa (T-02):
- Kết luận sai "vượt ngưỡng" khi observed=18, threshold=45, status=Success.
- Tự gắn giả chứng cứ F-01 khi LLM trả về evidence_refs không hợp lệ hoặc rỗng.
- AI tự khẳng định chắc chắn nguyên nhân gốc mà không tách giả thuyết / thiếu bằng chứng.
- 12 fixture chẩn đoán nghiệp vụ tối thiểu + allowlist payload gửi LLM + chặn PII/SQL + fallback mất LLM.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "datamind_deploy"))

import om_ai_advisor


class SP05BAiDiagnosticQualityTests(unittest.TestCase):
    def test_01_success_observed_18_threshold_45_never_claims_breach(self):
        bundle = {
            "incident_id": "INC-OK-18",
            "priority": "P1",
            "asset_id": "tbl-core-001",
            "asset_fqn": "svc.dwh.core.giao_dich",
            "period": "2026-12-22",
            "metric": "freshness_delay_min",
            "operator": "<=",
            "status": "Success",
            "aggregates": {"observed": 18.0, "expected": 30.0, "threshold": 45.0},
            "downstream_impacts": [],
        }
        advisor = om_ai_advisor.ReadOnlyAIAdvisor(llm_callable=None)
        out = advisor.advise(bundle)
        facts_text = " ".join(f["statement"] for f in out["facts"]).lower()
        self.assertNotIn("vượt ngưỡng", facts_text, "observed=18 <= threshold=45 với status=Success KHÔNG được kết luận vượt ngưỡng")
        self.assertFalse(out["threshold_breached"])

    def test_02_invalid_evidence_refs_never_replaced_with_f01(self):
        def hallucinating_llm(_payload):
            return {
                "hypotheses": [
                    {
                        "title": "Giả thuyết viện dẫn sai mã",
                        "rationale": "Chắc chắn nguyên nhân gốc là lỗi phần cứng đĩa.",
                        "evidence_refs": ["F-999", "FAKE-1"],
                    },
                    {
                        "title": "Giả thuyết không có dẫn chiếu",
                        "rationale": "Thiếu bằng chứng.",
                        "evidence_refs": [],
                    },
                ]
            }

        advisor = om_ai_advisor.ReadOnlyAIAdvisor(llm_callable=hallucinating_llm)
        out = advisor.advise(om_ai_advisor.build_default_evidence_bundle())
        for h in out["hypotheses"]:
            self.assertEqual(h["evidence_refs"], [], "Không bao giờ được tự thay evidence_refs rỗng/sai bằng F-01")
            self.assertFalse(h["grounded"])
        self.assertIn("F-999", out["invalid_evidence_refs_dropped"])
        # AI không được tự khẳng định nguyên nhân gốc
        self.assertTrue(out["root_cause_overclaim_downgraded"])
        self.assertTrue(out["ai_asserts_root_cause"] is False)

    def test_03_llm_payload_strict_allowlist_no_extra_unapproved_fields(self):
        captured = {}

        def spy_llm(payload):
            captured["payload"] = payload
            return {"hypotheses": [], "verification_steps": []}

        bundle = om_ai_advisor.build_default_evidence_bundle()
        bundle["internal_debug_blob"] = "khong_duoc_gui_sang_llm"
        advisor = om_ai_advisor.ReadOnlyAIAdvisor(llm_callable=spy_llm)
        advisor.advise(bundle)

        allowed_top = {
            "evidence_hash",
            "metric",
            "status",
            "operator",
            "threshold_breached",
            "aggregates",
            "facts",
            "downstream_count",
            "maintenance_active",
            "insufficient_data",
        }
        self.assertTrue(set(captured["payload"].keys()).issubset(allowed_top))
        self.assertNotIn("internal_debug_blob", str(captured["payload"]))

    def test_04_all_12_minimum_diagnostic_fixtures_work_with_facts_and_missing_evidence(self):
        fixtures = om_ai_advisor.build_diagnostic_fixtures()
        expected_12 = {
            "batch_delay",
            "null_rate_spike",
            "duplicate_key",
            "referential_integrity",
            "row_count_drop",
            "schema_drift",
            "distribution_drift",
            "missing_partition",
            "source_target_recon",
            "sla_forecast_breach",
            "source_maintenance",
            "insufficient_data",
        }
        self.assertTrue(expected_12.issubset(set(fixtures.keys())))
        self.assertGreaterEqual(len(fixtures), 12)

        advisor = om_ai_advisor.ReadOnlyAIAdvisor(llm_callable=om_ai_advisor.mock_offline_llm)
        for name in sorted(expected_12):
            bundle = fixtures[name]
            out = advisor.advise(bundle)
            self.assertTrue(out["read_only"], name)
            self.assertFalse(out["sql_executed"], name)
            self.assertFalse(out["state_mutated"], name)
            self.assertIn("facts", out, name)
            self.assertIn("hypotheses", out, name)
            self.assertIn("missing_evidence", out, name)
            self.assertGreaterEqual(len(out["facts"]), 1, name)
            self.assertGreaterEqual(len(out["missing_evidence"]), 1, name)
            # Không mã hóa cứng tên bảng 'orders' trong facts của các tình huống khác
            if "orders" not in str(bundle.get("asset_fqn", "")):
                self.assertNotIn("svc.db.sales.orders", " ".join(f["statement"] for f in out["facts"]), name)
                self.assertNotIn("dag_load_sales_orders", " ".join(h["title"] + h["rationale"] for h in out["hypotheses"]), name)

        # Kiểm tra đặc thù tình huống bảo trì & thiếu dữ liệu: không kết luận sai là vượt ngưỡng
        maint_out = advisor.advise(fixtures["source_maintenance"])
        self.assertFalse(maint_out["threshold_breached"])
        insuff_out = advisor.advise(fixtures["insufficient_data"])
        self.assertFalse(insuff_out["threshold_breached"])
        self.assertTrue(insuff_out["insufficient_data"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
