"""Kiểm thử offline SP-04 & SP-05: Trợ lý AI chỉ đọc, mất LLM, chặn dữ liệu nhạy cảm & prototype UI.

Không mở socket, không gọi mạng, không dùng LLM hay OpenMetadata thật.
"""
import re
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "datamind_deploy"))

import om_ai_advisor
import om_iam_catalog


class SP04AiAdvisorTests(unittest.TestCase):
    def setUp(self):
        self.bundle = om_ai_advisor.build_default_evidence_bundle()
        self.fixture = om_iam_catalog.build_sp02_fixture()
        self.con = sqlite3.connect(":memory:")
        self.repo = om_iam_catalog.CatalogRepository(self.con)
        self.repo.sync_fixture(self.fixture)
        self.orders = self.repo.get_by_fqn("svc.db.sales.orders")
        self.authz = om_iam_catalog.PolicyAuthorizer(self.fixture)

    def tearDown(self):
        self.con.close()

    def test_01_read_only_advice_separates_facts_and_hypotheses_with_evidence(self):
        advisor = om_ai_advisor.ReadOnlyAIAdvisor(llm_callable=om_ai_advisor.mock_offline_llm)
        out = advisor.advise(self.bundle)
        self.assertTrue(out["read_only"])
        self.assertFalse(out["sql_executed"])
        self.assertFalse(out["state_mutated"])
        self.assertTrue(out["llm_available"])
        self.assertGreaterEqual(len(out["facts"]), 3)
        self.assertGreaterEqual(len(out["hypotheses"]), 2)
        fact_ids = {f["id"] for f in out["facts"]}
        for h in out["hypotheses"]:
            self.assertTrue(set(h["evidence_refs"]).issubset(fact_ids))
        self.assertGreaterEqual(len(out["verification_steps"]), 3)
        self.assertGreaterEqual(len(out["missing_confirmations"]), 2)

    def test_02_llm_unavailable_still_returns_facts_and_verification_steps(self):
        def broken_llm(_payload):
            raise TimeoutError("Simulated LLM outage")

        advisor_err = om_ai_advisor.ReadOnlyAIAdvisor(llm_callable=broken_llm)
        out_err = advisor_err.advise(self.bundle)
        self.assertFalse(out_err["llm_available"])
        self.assertIn("LLM không khả dụng", out_err["fallback_reason"])
        self.assertGreaterEqual(len(out_err["facts"]), 3)
        self.assertGreaterEqual(len(out_err["verification_steps"]), 3)
        self.assertEqual(out_err["hypotheses"], [])

        advisor_none = om_ai_advisor.ReadOnlyAIAdvisor(llm_callable=None)
        out_none = advisor_none.advise(self.bundle)
        self.assertFalse(out_none["llm_available"])
        self.assertGreaterEqual(len(out_none["facts"]), 3)

    def test_03_sensitive_data_and_raw_rows_blocked_before_llm(self):
        called = {"count": 0}

        def spy_llm(payload):
            called["count"] += 1
            return om_ai_advisor.mock_offline_llm(payload)

        advisor = om_ai_advisor.ReadOnlyAIAdvisor(llm_callable=spy_llm)

        bad_cases = [
            {"raw_rows": [{"order_id": 1, "amount": 500}]},
            {"cccd": "001202000123"},
            {"note": "Khách hàng email test.user@example.com bị thiếu"},
            {"note": "Số điện thoại 0912345678 cần kiểm tra"},
            {"note": "Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.sig"},
            {"note": "DELETE FROM sales.orders WHERE period='2026-12-22'"},
        ]
        for extra in bad_cases:
            bad_bundle = dict(self.bundle)
            bad_bundle.update(extra)
            with self.assertRaises(om_ai_advisor.SensitiveDataError):
                advisor.advise(bad_bundle)
        self.assertEqual(called["count"], 0, "Không bao giờ được gọi LLM khi phát hiện dữ liệu nhạy cảm")

    def test_04_forbids_sql_execution_and_state_mutation(self):
        def aggressive_llm(_payload):
            return {
                "hypotheses": [{"title": "Giả thuyết", "rationale": "x", "evidence_refs": ["F-01"]}],
                "execute_sql": "SELECT * FROM svc.db.sales.orders LIMIT 10",
                "auto_close": True,
                "set_incident_status": "Resolved",
            }

        advisor = om_ai_advisor.ReadOnlyAIAdvisor(llm_callable=aggressive_llm)
        with self.assertRaises(om_ai_advisor.ReadOnlyViolationError):
            advisor.execute_sql("SELECT COUNT(*) FROM svc.db.sales.orders")
        with self.assertRaises(om_ai_advisor.ReadOnlyViolationError):
            advisor.mutate_incident_state("EW-241", "Resolved")

        out = advisor.advise(self.bundle)
        self.assertFalse(out["sql_executed"])
        self.assertFalse(out["state_mutated"])
        self.assertIn("execute_sql", out["blocked_unsafe_actions"])
        self.assertIn("auto_close", out["blocked_unsafe_actions"])
        self.assertIn("set_incident_status", out["blocked_unsafe_actions"])

    def test_05_ai_access_respects_sp02_rbac_and_denies_out_of_scope(self):
        advisor = om_ai_advisor.ReadOnlyAIAdvisor(llm_callable=om_ai_advisor.mock_offline_llm)

        ok = advisor.advise_for_principal("user-minh-001", self.orders, self.bundle, self.authz)
        self.assertTrue(ok["allowed"])
        self.assertIsNotNone(ok["advice"])

        for denied_id in ("user-huy-003", "user-nam-004", "user-lan-owner-only", "bot-ew-sync-001"):
            res = advisor.advise_for_principal(denied_id, self.orders, self.bundle, self.authz, direct_url=True)
            self.assertFalse(res["allowed"], f"{denied_id} phải bị từ chối truy cập AI")
            self.assertIsNone(res["advice"])


class SP05PrototypeStaticTests(unittest.TestCase):
    def setUp(self):
        self.proto_path = ROOT / "datamind_deploy" / "prototype_sp05_operator_flow.html"
        self.html = self.proto_path.read_text(encoding="utf-8")

    def test_01_prototype_exists_offline_and_follows_ui_safety_rules(self):
        # Không gọi CDN bên ngoài
        self.assertNotRegex(self.html, r'<(?:script|link)[^>]+https?://')
        # Không dùng inline onclick= hoặc style=
        self.assertNotRegex(self.html, r'\bonclick\s*=')
        self.assertNotRegex(self.html, r'\bstyle\s*=')
        # Có hàm esc() thoát 5 ký tự và <th scope="col">
        self.assertIn("function esc(", self.html)
        self.assertIn('<th scope="col">', self.html)

    def test_02_prototype_covers_full_acceptance_scenario_and_sp06_diagram(self):
        required_markers = (
            "svc.db.sales.orders",
            "svc.db.archive.orders",
            "bi.dash.sales.rpt_daily_orders",
            "bi.dash.sales.rpt_sla_fulfillment",
            "bi.dash.exec.rpt_revenue_exec",
            "user-minh-001",
            "user-huy-003",
            "user-nam-004",
            "user-lan-owner-only",
            "Q-59",
            "SensitiveDataError",
            "Mô phỏng mất LLM",
            "BLOCKED",
            "SP-06",
            "<svg",
        )
        for marker in required_markers:
            self.assertIn(marker, self.html, f"Prototype thiếu nội dung bắt buộc: {marker}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
