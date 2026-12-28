import tempfile
import unittest
from pathlib import Path

from om_spm05_service import SPM05OperatorService


class AccountAccess(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name) / "demo.db")
        self.svc = SPM05OperatorService(db_path=self.path)
        self.addCleanup(lambda: self.svc.close())
        self.admin = "sess-admin-sys"
        self.de = "sess-de-bank"
        self.change = dict(user_id="usr_de_bank", version=0, unit="banking", group="DE",
                           denied=["view_monitors", "view_data_health", "claim_incident"])

    def test_limits_and_reload(self):
        self.assertEqual(200, self.svc.set_demo_access(self.admin, self.change)["status_code"])
        self.assertEqual(409, self.svc.set_demo_access(self.admin, self.change)["status_code"])
        self.svc.close()
        self.svc = SPM05OperatorService(db_path=self.path)
        boot = self.svc.get_bootstrap(self.de)
        self.assertFalse({"monitor_config","data_health"} & {x["id"] for x in boot["navigation"]})
        self.assertNotIn("configure_monitor", boot["user"]["permissions"])
        self.assertIn("claim_incident", self.svc.get_bootstrap("sess-de-ecom")["user"]["permissions"])
        self.assertEqual(403, self.svc.get_monitor_config_data(self.de)["status_code"])
        self.assertEqual(403, self.svc.get_data_health(self.de)["status_code"])
        self.assertFalse(self.svc.get_incident_detail(self.de,"INC-003")["allowed_actions"]["claim"])
        self.assertEqual(403,self.svc.claim_or_assign_incident(self.de,"INC-003",assignee_id="usr_de_bank")["status_code"])
        self.assertEqual(200,self.svc.set_demo_access(self.admin,dict(self.change,version=1,denied=[]))["status_code"])
        self.assertIn("claim_incident",self.svc.get_bootstrap(self.de)["user"]["permissions"])

    def test_reject_invalid(self):
        self.assertEqual(403,self.svc.set_demo_access(self.de,self.change)["status_code"])
        for patch in [dict(role="Administrator"),dict(denied=["manage_governance"]),dict(user_id="usr_admin_sys"),dict(unit="other")]:
            self.assertEqual(400,self.svc.set_demo_access(self.admin,dict(self.change,**patch))["status_code"])
        self.svc.production_mode = True
        try:
            self.assertEqual(403,self.svc.set_demo_access(self.admin,self.change)["status_code"])
        finally:
            self.svc.production_mode = False

    def test_org_does_not_grant_domain(self):
        before = self.svc.get_bootstrap(self.de)["user"]["domains"]
        self.assertEqual(200,self.svc.set_demo_access(self.admin,dict(self.change,unit="telecom",group="OPS"))["status_code"])
        self.assertEqual(before,self.svc.get_bootstrap(self.de)["user"]["domains"])
        self.assertFalse(self.svc.iam.authorize(self.de,"view_incidents",domain="telecom")["allowed"])
