"""Kiểm thử SP-M04 (Agent 6): Fixture doanh nghiệp 50 bảng + 14 kịch bản Lineage, RCA, Impact & Recovery."""
import unittest

import enterprise_lineage as el


class TestSPM04EnterpriseLineageImpact(unittest.TestCase):
    def setUp(self):
        self.fixture = el.build_enterprise_fixture(num_tables=50)
        self.analyzer = el.EnterpriseLineageAnalyzer(self.fixture)

    def test_01_fixture_meets_minimum_enterprise_scale(self):
        tables = [a for a in self.fixture["assets"].values() if a["asset_type"] == "table"]
        reports = [a for a in self.fixture["assets"].values() if a["asset_type"] == "report"]
        dashboards = [a for a in self.fixture["assets"].values() if a["asset_type"] == "dashboard"]
        self.assertEqual(len(self.fixture["domains"]), 5)
        self.assertGreaterEqual(len(tables), 50)
        self.assertGreaterEqual(len(self.fixture["pipelines"]), 10)
        self.assertGreaterEqual(len(reports), 10)
        self.assertGreaterEqual(len(dashboards), 5)
        self.assertGreaterEqual(len(self.fixture["users"]), 10)
        self.assertGreaterEqual(len(self.fixture["teams"]), 5)

    def test_02_scenarios_1_2_3_9_single_source_dual_source_multi_upstream_and_cross_domain(self):
        # 1 & 9: Một nguồn banking lỗi làm nhiều bảng banking + báo cáo finance (đa domain) lỗi
        res1 = self.analyzer.analyze_incidents([
            {"asset_fqn": "dwh.banking.raw_banking_t01", "signal_id": "S1", "evidence": "rows=0", "severity": "Cao"},
            {"asset_fqn": "dwh.banking.stg_banking_t04", "signal_id": "S2", "evidence": "rows=0", "severity": "Cao"},
            {"asset_fqn": "dwh.banking.dwh_banking_t07", "signal_id": "S3", "evidence": "rows=0", "severity": "Cao"},
            {"asset_fqn": "mart.finance.rpt_finance_m1", "signal_id": "S4", "evidence": "recon mismatch", "severity": "Cao"},
        ])
        self.assertEqual(res1["root_incident_count"], 1)  # Không gửi 4 thông báo trùng!
        self.assertEqual(res1["suppressed_child_notifications"], 3)
        by_fqn = {i["asset_fqn"]: i for i in res1["incidents"]}
        root = by_fqn["dwh.banking.raw_banking_t01"]
        self.assertEqual(root["classification"], el.RCA_ROOT_CANDIDATE)
        self.assertIn("finance", root["impacted_business_domains"])
        self.assertIn("mart.finance.rpt_finance_m1", root["impacted_reports"])
        self.assertEqual(by_fqn["mart.finance.rpt_finance_m1"]["classification"], el.RCA_DOWNSTREAM_IMPACT)

        # 2 & 3: Hai nguồn độc lập cùng gây lỗi dwh_banking_t07 (multi-upstream)
        res2 = self.analyzer.analyze_incidents([
            {"asset_fqn": "dwh.banking.raw_banking_t01", "signal_id": "A", "evidence": "null spike", "severity": "Cao"},
            {"asset_fqn": "dwh.banking.raw_banking_t02", "signal_id": "B", "evidence": "dup key", "severity": "Cao"},
            {"asset_fqn": "dwh.banking.dwh_banking_t07", "signal_id": "C", "evidence": "bad agg", "severity": "Cao"},
        ])
        by_fqn2 = {i["asset_fqn"]: i for i in res2["incidents"]}
        cands = {c["asset_fqn"] for c in by_fqn2["dwh.banking.dwh_banking_t07"]["root_cause_candidates"]}
        self.assertEqual(cands, {"dwh.banking.raw_banking_t01", "dwh.banking.raw_banking_t02"})

    def test_03_scenarios_4_5_6_7_8_cycle_missing_link_owner_cases(self):
        # 4: Lineage có vòng lặp -> không treo vô hạn & cảnh báo cycle
        self.analyzer.update_edges(self.fixture["edges"] + [("dwh.banking.dwh_banking_t07", "dwh.banking.raw_banking_t01", "pipe_cycle")])
        res_cyc = self.analyzer.analyze_incidents([
            {"asset_fqn": "dwh.banking.raw_banking_t01", "signal_id": "C1", "evidence": "err", "severity": "Cao"},
        ])
        self.assertTrue(res_cyc["incidents"][0]["lineage_cycle_detected"])

        # 5: Thiếu liên kết lineage -> UNKNOWN_CAUSE (không suy diễn nhân quả chỉ từ thời gian)
        res_unk = self.analyzer.analyze_incidents([
            {"asset_fqn": "dwh.unknown.orphan_tbl", "signal_id": "U1", "evidence": "err", "severity": "Trung bình", "missing_lineage_link": True},
        ])
        self.assertEqual(res_unk["incidents"][0]["classification"], el.RCA_UNKNOWN)

        # 6, 7, 8: Không có owner, nhiều owner, owner ngừng hoạt động
        own_none = self.analyzer.resolve_owner("dwh.telecom.aux_telecom_t10")
        self.assertEqual(own_none["owner_status"], "MISSING_OWNER")
        own_multi = self.analyzer.resolve_owner("dwh.banking.dwh_banking_t07")
        self.assertEqual(own_multi["owner_status"], "MULTI_OWNER_ACTIVE")
        self.assertEqual(len(own_multi["responsible_owners"]), 2)
        own_inact = self.analyzer.resolve_owner("dwh.finance.raw_finance_t02")
        self.assertEqual(own_inact["owner_status"], "INACTIVE_OWNER_FALLBACK_TO_TEAM")
        self.assertEqual(own_inact["responsible_team"], "team_finance")

    def test_04_scenarios_10_11_12_13_14_recovery_independent_out_of_hours_tier4_and_lineage_change(self):
        # 10: Upstream phục hồi nhưng downstream chưa phục hồi -> chặn đóng downstream
        rec = self.analyzer.verify_recovery(
            "dwh.banking.raw_banking_t01",
            {"dwh.banking.raw_banking_t01": "PASS", "dwh.banking.stg_banking_t04": "FAIL"},
        )
        self.assertTrue(rec["root_recovered"])
        self.assertFalse(rec["can_close_all_downstream"])
        self.assertIn("dwh.banking.stg_banking_t04", rec["unrecovered_downstream"])

        # 11: Downstream lỗi độc lập khi upstream khỏe -> INDEPENDENT_INCIDENT
        res_ind = self.analyzer.analyze_incidents([
            {"asset_fqn": "dwh.banking.dwh_banking_t07", "signal_id": "IND", "evidence": "sql bug", "severity": "Cao"},
        ])
        self.assertEqual(res_ind["incidents"][0]["classification"], el.RCA_INDEPENDENT)

        # 12 & 13: Ngoài giờ phục vụ + Tier 4 ảnh hưởng báo cáo Tier 1
        res_t4 = self.analyzer.analyze_incidents(
            [{"asset_fqn": "dwh.customer.aux_customer_t09", "signal_id": "T4", "evidence": "null spike", "severity": "Cao"}],
            outside_service_hours=True,
        )
        inc_t4 = res_t4["incidents"][0]
        self.assertTrue(inc_t4["outside_service_hours"])
        self.assertTrue(inc_t4["cross_tier_escalation_recommended"])
        self.assertEqual(inc_t4["effective_impact_tier"], 1)
        self.assertEqual(inc_t4["priority"], "P1")

        # 14: Lineage thay đổi trong lúc incident đang mở
        prev_ver = self.analyzer.lineage_version
        self.analyzer.update_edges(self.fixture["edges"] + [("dwh.customer.aux_customer_t09", "mart.banking.rpt_banking_m1", "pipe_new")])
        res_chg = self.analyzer.analyze_incidents(
            [{"asset_fqn": "dwh.customer.aux_customer_t09", "signal_id": "T4", "evidence": "null spike", "severity": "Cao"}],
            prev_lineage_version=prev_ver,
        )
        self.assertTrue(res_chg["incidents"][0]["lineage_changed_during_incident"])
        self.assertIn("mart.banking.rpt_banking_m1", res_chg["incidents"][0]["impacted_reports"])


if __name__ == "__main__":
    unittest.main()
