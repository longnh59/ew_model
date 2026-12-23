"""SP-05B Regression Tests cho Agent 3 (IAM & Governance).

Tái hiện các lỗ hổng trên nền dd2bf1d trước khi sửa (T-02):
- Domain bị thiếu / không xác định bị cho qua (BUG-IAM-01).
- Evidence không ràng buộc với asset_id đã xác thực.
- Thiếu kiểm tra quyền người nhận trước khi giao việc theo ID user/team.
- Thay đổi nhóm / thu hồi quyền và ghi nhật ký audit (actor, action, asset, timestamp, before/after).
"""
from contextlib import closing
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "datamind_deploy"))

import om_iam_catalog


class SP05BIamGovernanceTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.fixture = om_iam_catalog.build_sp02_fixture()
        self.repo = om_iam_catalog.CatalogRepository(self.con)
        self.repo.sync_fixture(self.fixture)
        self.orders = self.repo.get_by_fqn("svc.db.sales.orders")
        self.authz = om_iam_catalog.PolicyAuthorizer(self.fixture, audit_con=self.con)

    def tearDown(self):
        self.con.close()

    def test_01_missing_or_unknown_domain_denied_by_default(self):
        # Lỗi gốc dd2bf1d: domain_fqn="" bỏ qua vòng kiểm tra domain -> cho phép sai!
        no_domain_asset = dict(self.orders, domain_fqn="", domain="")
        res_empty = self.authz.authorize("user-minh-001", "view_incident", no_domain_asset, direct_url=True)
        self.assertFalse(res_empty["allowed"], "Tài sản thiếu domain phải bị TỪ CHỐI mặc định")
        self.assertEqual(res_empty["reason"], "missing_or_unknown_domain")

        unknown_domain_asset = dict(self.orders, domain_fqn="shadow_unregistered_domain")
        res_unk = self.authz.authorize("user-minh-001", "view_incident", unknown_domain_asset, direct_url=True)
        self.assertFalse(res_unk["allowed"], "Tài sản có domain chưa đăng ký phải bị TỪ CHỐI mặc định")
        self.assertEqual(res_unk["reason"], "missing_or_unknown_domain")

        # Thiếu action hoặc thiếu asset -> từ chối mặc định
        self.assertFalse(self.authz.authorize("user-minh-001", "", self.orders)["allowed"])
        self.assertFalse(self.authz.authorize("user-minh-001", "view_incident", None)["allowed"])

    def test_02_evidence_bound_to_verified_asset_id(self):
        # Hợp lệ: đúng asset_id tồn tại trong catalog và người trực có quyền
        ok = self.authz.authorize_evidence_access(
            "user-minh-001",
            evidence_asset_id=self.orders["asset_id"],
            repo=self.repo,
            expected_asset_id=self.orders["asset_id"],
        )
        self.assertTrue(ok["allowed"])

        # Giả mạo asset_id không tồn tại -> từ chối
        bad_id = self.authz.authorize_evidence_access(
            "user-minh-001",
            evidence_asset_id="tbl-forged-999",
            repo=self.repo,
        )
        self.assertFalse(bad_id["allowed"])
        self.assertEqual(bad_id["reason"], "unverified_asset_id")

        # Bằng chứng lệch asset_id so với sự cố -> từ chối
        arch = self.repo.get_by_fqn("svc.db.archive.orders")
        mismatch = self.authz.authorize_evidence_access(
            "user-minh-001",
            evidence_asset_id=arch["asset_id"],
            repo=self.repo,
            expected_asset_id=self.orders["asset_id"],
            direct_url=True,
        )
        self.assertFalse(mismatch["allowed"])
        self.assertEqual(mismatch["reason"], "evidence_asset_mismatch")

    def test_03_assignment_by_valid_id_checks_recipient_permissions_and_rejects_unauthorized(self):
        # Hợp lệ: Minh giao việc cho Lan (user-lan-002 có quyền trên sales) hoặc team Ops (team-ops-001)
        ok_user = self.authz.validate_and_record_assignment(
            actor_id="user-minh-001",
            assignee_id="user-lan-002",
            assignee_type="user",
            asset=self.orders,
            before_state={"assignee_id": "user-minh-001"},
        )
        self.assertTrue(ok_user["allowed"])
        self.assertEqual(ok_user["assignee"]["id"], "user-lan-002")

        ok_team = self.authz.validate_and_record_assignment(
            actor_id="user-minh-001",
            assignee_id="team-ops-001",
            assignee_type="team",
            asset=self.orders,
            before_state={"assignee_id": "user-lan-002"},
        )
        self.assertTrue(ok_team["allowed"])
        self.assertEqual(ok_team["assignee"]["id"], "team-ops-001")

        # Từ chối giao việc cho người ngoài phạm vi (Huy - Finance), đã thu hồi (Nam), chỉ là owner (lan_owner_only), bot, hoặc team Finance
        for target_id, target_type in (
            ("user-huy-003", "user"),
            ("user-nam-004", "user"),
            ("user-lan-owner-only", "user"),
            ("bot-ew-sync-001", "user"),
            ("team-fin-002", "team"),
            ("unknown-id", "user"),
        ):
            denied = self.authz.validate_and_record_assignment(
                actor_id="user-minh-001",
                assignee_id=target_id,
                assignee_type=target_type,
                asset=self.orders,
            )
            self.assertFalse(denied["allowed"], f"Phải từ chối giao việc cho {target_type}:{target_id}")

        # Bot không được phép giao việc
        bot_act = self.authz.validate_and_record_assignment(
            actor_id="bot-ew-sync-001",
            assignee_id="user-lan-002",
            assignee_type="user",
            asset=self.orders,
        )
        self.assertFalse(bot_act["allowed"])

    def test_04_team_change_and_revocation_immediately_update_access_with_full_audit(self):
        # Minh ban đầu được phép trên sales.orders
        self.assertTrue(self.authz.authorize("user-minh-001", "claim_incident", self.orders)["allowed"])

        # Chuyển Minh từ team Ops sang team Finance -> mất quyền trên sales.orders ngay lập tức!
        self.authz.change_user_teams("user-minh-001", ["team-fin-002"], actor_id="iam_admin")
        denied_after_move = self.authz.authorize("user-minh-001", "claim_incident", self.orders, direct_url=True)
        self.assertFalse(denied_after_move["allowed"])
        self.assertEqual(denied_after_move["reason"], "out_of_policy_scope")

        # Kiểm tra bảng om_governance_audit có đủ trường actor, action, asset, timestamp, before_state, after_state
        audits = self.authz.list_audit_events(limit=20)
        self.assertGreaterEqual(len(audits), 2)
        move_ev = next((a for a in audits if a["action"] == "change_user_teams"), None)
        self.assertIsNotNone(move_ev)
        self.assertEqual(move_ev["actor_id"], "iam_admin")
        self.assertIn("team-ops-001", move_ev["before_state"]["team_ids"])
        self.assertIn("team-fin-002", move_ev["after_state"]["team_ids"])
        self.assertTrue(move_ev["at"])

        # Không tự chốt Q-26
        self.assertEqual(om_iam_catalog.Q26_PROPOSED_PERMISSION_MATRIX["status"], "PROPOSED_PENDING_Q26")


if __name__ == "__main__":
    unittest.main(verbosity=2)
