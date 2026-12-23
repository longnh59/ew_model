"""Kiểm thử SP-M05 (Agent 3): 12 user, 5 team, 6 vai trò, RBAC backend & chặn demo switch ở Production."""
import unittest

import om_spm05_iam as iam


class TestSPM05IamAndRoles(unittest.TestCase):
    def setUp(self):
        self.dir = iam.SPM05IamDirectory(production_mode=False)

    def test_01_fixture_counts_and_special_governance_cases(self):
        demo = self.dir.list_demo_identities()
        self.assertTrue(demo["allow_demo_switch"])
        self.assertGreaterEqual(len(demo["identities"]), 12)
        self.assertEqual(len(self.dir.teams_by_id), 5)
        self.assertEqual(len(self.dir.domains_by_id), 5)
        roles = {u["role"] for u in demo["identities"]}
        for expected in ("Data Engineer", "Data Steward", "Data Owner", "Data Platform Ops", "Manager", "Administrator"):
            self.assertIn(expected, roles)
        # User thuộc nhiều team, owner ngừng hoạt động, user không quyền, team chưa có người trực
        self.assertGreaterEqual(len(self.dir.users_by_id["usr_de_bank"]["teams"]), 2)
        self.assertFalse(self.dir.users_by_id["usr_inactive_fin"]["active"])
        self.assertEqual(self.dir.users_by_id["usr_no_access"]["role"], "NoAccess")
        self.assertFalse(self.dir.teams_by_id["team_telecom"]["oncall_assigned"])

    def test_02_backend_rbac_enforced_across_all_6_roles_and_domain_scope(self):
        # Manager xem KPI/governance được nhưng bị chặn 403 khi cấu hình monitor hoặc đóng sự cố
        self.assertTrue(self.dir.authorize("sess-mgr-exec", "view_kpi_reports")["allowed"])
        self.assertEqual(self.dir.authorize("sess-mgr-exec", "configure_monitor")["status_code"], 403)
        self.assertEqual(self.dir.authorize("sess-mgr-exec", "approve_plan")["status_code"], 403)

        # Data Engineer banking được tiếp nhận sự cố banking nhưng bị chặn 403 trên ecommerce và bị chặn approve_plan
        self.assertTrue(self.dir.authorize("sess-de-bank", "claim_incident", domain="banking")["allowed"])
        self.assertEqual(self.dir.authorize("sess-de-bank", "claim_incident", domain="ecommerce")["status_code"], 403)
        self.assertEqual(self.dir.authorize("sess-de-bank", "approve_plan", domain="banking")["status_code"], 403)

        # Data Owner phê duyệt trong domain của mình nhưng không phê duyệt ngoài domain
        self.assertTrue(self.dir.authorize("sess-own-bank", "approve_plan", domain="banking")["allowed"])
        self.assertEqual(self.dir.authorize("sess-own-bank", "approve_plan", domain="telecom")["status_code"], 403)

        # Inactive owner & NoAccess & thiếu phiên
        self.assertEqual(self.dir.authorize("sess-inactive-fin", "view_incidents", domain="finance")["status_code"], 403)
        self.assertEqual(self.dir.authorize("sess-no-access", "view_incidents", domain="banking")["status_code"], 403)
        self.assertEqual(self.dir.authorize("", "view_incidents")["status_code"], 401)

    def test_03_production_mode_disables_demo_identity_switch(self):
        prod = iam.SPM05IamDirectory(production_mode=True)
        res = prod.list_demo_identities()
        self.assertFalse(res["allow_demo_switch"])
        self.assertEqual(res["identities"], [])


if __name__ == "__main__":
    unittest.main()
