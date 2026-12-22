"""Kiểm thử offline SP-02: IAM, Catalog nhiều owner, đổi tên, trùng tên, thiếu owner, thu hồi quyền.

Không mở socket, không gọi mạng, không dùng token hay OpenMetadata thật.
"""
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "datamind_deploy"))

import om_iam_catalog


class SP02IamCatalogTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.fixture = om_iam_catalog.build_sp02_fixture()
        self.repo = om_iam_catalog.CatalogRepository(self.con)
        self.repo.sync_fixture(self.fixture)
        self.authz = om_iam_catalog.PolicyAuthorizer(self.fixture)

    def tearDown(self):
        self.con.close()

    def test_01_multi_owner_and_three_downstream_impacts(self):
        orders = self.repo.get_by_fqn("svc.db.sales.orders")
        self.assertIsNotNone(orders)
        self.assertEqual(orders["asset_id"], "tbl-sales-orders-001")
        self.assertEqual(len(orders["owner_refs"]), 2)
        owner_pairs = {(o["id"], o["type"], o["name"]) for o in orders["owner_refs"]}
        self.assertEqual(
            owner_pairs,
            {
                ("team-ops-001", "team", "Ops"),
                ("user-lan-002", "user", "Lan"),
            },
        )
        self.assertFalse(orders["missing_owner"])
        self.assertEqual(len(orders["downstream_impacts"]), 3)
        self.assertEqual(
            [d["fqn"] for d in orders["downstream_impacts"]],
            [
                "bi.dash.sales.rpt_daily_orders",
                "bi.dash.sales.rpt_sla_fulfillment",
                "bi.dash.exec.rpt_revenue_exec",
            ],
        )

    def test_02_two_same_name_tables_different_schemas_no_collision(self):
        both = self.repo.list_by_short_name("orders")
        self.assertEqual(len(both), 2)
        by_fqn = {t["fqn"]: t for t in both}
        self.assertIn("svc.db.sales.orders", by_fqn)
        self.assertIn("svc.db.archive.orders", by_fqn)
        self.assertNotEqual(
            by_fqn["svc.db.sales.orders"]["asset_id"],
            by_fqn["svc.db.archive.orders"]["asset_id"],
        )
        # Bảng archive.orders thiếu owner -> không đoán từ sales.orders
        arch = by_fqn["svc.db.archive.orders"]
        self.assertTrue(arch["missing_owner"])
        self.assertEqual(arch["owner_refs"], [])
        self.assertEqual(arch["owner"], "")
        self.assertEqual(arch["triage_queue"], om_iam_catalog.DEFAULT_TRIAGE_QUEUE)

    def test_03_table_rename_keeps_stable_asset_id_and_history(self):
        renamed = dict(self.fixture["tables"][0])
        renamed["name"] = "orders_v2"
        renamed["fullyQualifiedName"] = "svc.db.sales.orders_v2"
        saved = self.repo.upsert_table(renamed)

        self.assertEqual(saved["asset_id"], "tbl-sales-orders-001")
        self.assertEqual(saved["fqn"], "svc.db.sales.orders_v2")
        self.assertEqual(saved["renamed_from_fqn"], "svc.db.sales.orders")
        self.assertEqual(len(saved["fqn_history"]), 1)
        self.assertEqual(saved["fqn_history"][0]["old_fqn"], "svc.db.sales.orders")
        self.assertEqual(saved["fqn_history"][0]["new_fqn"], "svc.db.sales.orders_v2")
        # Owner và 3 báo cáo phụ thuộc giữ nguyên theo asset_id
        self.assertEqual(len(saved["owner_refs"]), 2)
        self.assertEqual(len(saved["downstream_impacts"]), 3)
        # Tra cứu theo FQN cũ vẫn ánh xạ về đúng asset_id qua bảng lịch sử đổi tên
        via_old = self.repo.get_by_fqn("svc.db.sales.orders")
        self.assertIsNotNone(via_old)
        self.assertEqual(via_old["asset_id"], "tbl-sales-orders-001")

    def test_04_never_derive_permission_from_owner(self):
        # Gắn user-lan-owner-only làm owner của svc.db.sales.orders nhưng KHÔNG cấp role/policy
        tbl = dict(self.fixture["tables"][0])
        tbl["owners"] = list(tbl["owners"]) + [
            {
                "id": "user-lan-owner-only",
                "type": "user",
                "name": "LanOwnerOnly",
                "fullyQualifiedName": "lan.owner_no_role",
            }
        ]
        saved = self.repo.upsert_table(tbl)
        res = self.authz.authorize("user-lan-owner-only", "view_incident", saved, direct_url=True)
        self.assertFalse(res["allowed"])
        self.assertEqual(res["reason"], "owner_does_not_grant_permission")
        self.assertTrue(res["is_listed_owner"])

        # Kể cả user-lan-002 nếu bị gỡ role vẫn không được phép dù còn trong owner_refs
        self.authz.principals["user-lan-002"]["roles"] = []
        res2 = self.authz.authorize("user-lan-002", "claim_incident", saved)
        self.assertFalse(res2["allowed"])
        self.assertEqual(res2["reason"], "owner_does_not_grant_permission")

    def test_05_operator_allowed_but_out_of_scope_and_revoked_denied_even_with_direct_url(self):
        orders = self.repo.get_by_fqn("svc.db.sales.orders")

        # Người trực thuộc nhóm Ops được xem, nhận việc, đóng thủ công
        for act in ("view_incident", "claim_incident", "reassign_incident", "manual_close_incident"):
            ok = self.authz.authorize("user-minh-001", act, orders)
            self.assertTrue(ok["allowed"], f"Minh phải được phép {act}")
            self.assertFalse(ok["owner_used_for_authz"])

        # Người ngoài phạm vi (Finance) bị từ chối kể cả khi biết URL trực tiếp
        denied_scope = self.authz.authorize("user-huy-003", "view_incident", orders, direct_url=True)
        self.assertFalse(denied_scope["allowed"])
        self.assertEqual(denied_scope["reason"], "out_of_policy_scope")
        self.assertTrue(denied_scope["direct_url_bypass_blocked"])

        # Người đã thu hồi quyền bị từ chối ngay lập tức
        denied_revoked = self.authz.authorize("user-nam-004", "view_incident", orders, direct_url=True)
        self.assertFalse(denied_revoked["allowed"])
        self.assertEqual(denied_revoked["reason"], "principal_revoked")

        # Thu hồi quyền động đối với Minh -> mất quyền ngay lập tức
        self.authz.revoke_principal("user-minh-001")
        denied_after = self.authz.authorize("user-minh-001", "claim_incident", orders, direct_url=True)
        self.assertFalse(denied_after["allowed"])
        self.assertEqual(denied_after["reason"], "principal_revoked")

        # Thiếu định danh -> từ chối
        self.assertFalse(self.authz.authorize("", "view_incident", orders)["allowed"])
        self.assertFalse(self.authz.authorize(None, "view_incident", orders)["allowed"])

    def test_06_bot_vs_human_separation_and_q26_status(self):
        orders = self.repo.get_by_fqn("svc.db.sales.orders")
        # Bot chỉ được đồng bộ kỹ thuật
        self.assertTrue(self.authz.authorize("bot-ew-sync-001", "upsert_test_case", orders)["allowed"])
        self.assertTrue(self.authz.authorize("bot-ew-sync-001", "publish_test_result", orders)["allowed"])
        # Bot bị cấm thao tác sự cố của người trực và cấm đọc dòng dữ liệu thô
        for forbidden in ("claim_incident", "reassign_incident", "manual_close_incident", "view_raw_rows"):
            res = self.authz.authorize("bot-ew-sync-001", forbidden, orders)
            self.assertFalse(res["allowed"], f"Bot không được phép {forbidden}")
        # Người trực bị cấm ghi kết quả đồng bộ của bot và đọc dữ liệu thô
        self.assertFalse(self.authz.authorize("user-minh-001", "publish_test_result", orders)["allowed"])
        self.assertFalse(self.authz.authorize("user-minh-001", "view_raw_rows", orders)["allowed"])
        # Trạng thái ma trận quyền vẫn là đề xuất chờ chốt Q-26
        self.assertEqual(om_iam_catalog.Q26_PROPOSED_PERMISSION_MATRIX["status"], "PROPOSED_PENDING_Q26")
        self.assertIn("bot_sync", om_iam_catalog.export_q26_matrix_markdown())

    def test_07_migration_up_and_rollback_cleanly(self):
        con = sqlite3.connect(":memory:")
        try:
            om_iam_catalog.migrate_up(con)
            repo = om_iam_catalog.CatalogRepository(con)
            repo.sync_fixture(self.fixture)
            count = con.execute("SELECT COUNT(*) FROM om_catalog_assets").fetchone()[0]
            self.assertEqual(count, 2)

            # Rollback sạch toàn bộ bảng SP-02
            om_iam_catalog.migrate_down(con)
            remaining = {
                r[0]
                for r in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'om_%'"
                ).fetchall()
            }
            self.assertNotIn("om_catalog_assets", remaining)
            self.assertNotIn("om_asset_owners", remaining)
            self.assertNotIn("om_asset_fqn_history", remaining)
            self.assertNotIn("om_lineage_edges", remaining)
            migs = con.execute(
                "SELECT migration_id FROM om_schema_migrations WHERE migration_id = ?",
                (om_iam_catalog.MIGRATION_ID,),
            ).fetchall()
            self.assertEqual(migs, [])

            # Có thể migrate_up lại sạch sẽ sau rollback
            om_iam_catalog.migrate_up(con)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM om_catalog_assets").fetchone()[0], 0)
        finally:
            con.close()

    def test_08_negative_invalid_owner_ref_and_missing_id_rejected(self):
        with self.assertRaises(ValueError):
            self.repo.upsert_table({"name": "orders", "fullyQualifiedName": "svc.db.sales.orders"})
        with self.assertRaises(ValueError):
            self.repo.upsert_table({
                "id": "tbl-bad",
                "name": "bad",
                "fullyQualifiedName": "svc.db.sales.bad",
                "owners": [{"id": "o1", "type": "invalid_type", "name": "X"}],
            })


if __name__ == "__main__":
    unittest.main(verbosity=2)
