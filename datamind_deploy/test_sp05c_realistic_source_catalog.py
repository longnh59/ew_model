"""SP-05C Regression Tests cho Agent 4 (Realistic Measurement, Multi-Schema Catalog & Scoped Audit — F-20, F-21, F-24).

Tái hiện trước khi sửa (T-02):
- F-20: Đo lại không được tự nạp dữ liệu sạch; phải đo theo trạng thái thực tế của nguồn giả lập độc lập
  (chưa khắc phục vẫn FAIL, khắc phục một phần vẫn FAIL, khắc phục hoàn toàn PASS, mất kết nối nguồn, thiếu dữ liệu, lỗi mới).
- F-21: Khóa tài sản bằng asset_id / FQN — xử lý cùng tên bảng ở nhiều schema, 2 database cùng tên bảng, đổi tên giữ UUID.
- F-24: Audit timeline PHẢI lọc chặt theo phạm vi quyền (người ngoài phạm vi không được thấy audit của domain core_dwh!).
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "datamind_deploy"))

import om_e2e_service


class SP05CRealisticSourceAndCatalogTests(unittest.TestCase):
    def setUp(self):
        self.svc = om_e2e_service.OfflineWorkspaceService()

    def tearDown(self):
        self.svc.close()

    def test_01_f20_remeasure_reflects_independent_source_states_fail_partial_pass_offline_insufficient_new_error(self):
        op = "sess-usr-op-01"
        ws = self.svc.get_workspace_snapshot(op)
        target = next(i for i in ws["incidents"] if i["metric"] == "null_rate")
        key = target["correlation_key"]
        aid, metric, period = target["asset_id"], target["metric"], target["period"]

        # 1) Mặc định khi chưa khắc phục nguồn -> bấm đo lại PHẢI VẪN FAIL (KHÔNG tự tạo dữ liệu sạch!)
        r_unfixed = self.svc.remeasure_incident(op, key)
        self.assertEqual(r_unfixed["status_code"], 200)
        self.assertEqual(r_unfixed["engine_result"]["status"], "FAIL", "F-20: Chưa khắc phục nguồn thì đo lại phải vẫn FAIL")
        self.assertEqual(r_unfixed["incident"]["latest_result_status"], "Failed")

        # 2) Khắc phục một phần (null_rate giảm từ 0.073 xuống 0.045, vẫn > ngưỡng ~0.029) -> vẫn FAIL
        self.svc.set_source_scenario(aid, metric, period, "partially_fixed")
        r_partial = self.svc.remeasure_incident(op, key)
        self.assertEqual(r_partial["status_code"], 200)
        self.assertEqual(r_partial["engine_result"]["status"], "FAIL")
        self.assertAlmostEqual(r_partial["engine_result"]["value"], 0.045, places=4)

        # 3) Mất kết nối nguồn -> trả 503, KHÔNG suy diễn Success
        self.svc.set_source_scenario(aid, metric, period, "source_disconnected")
        r_off = self.svc.remeasure_incident(op, key)
        self.assertEqual(r_off["status_code"], 503)
        self.assertEqual(self.svc.transport.get_incident(key)["latest_result_status"], "Failed")

        # 4) Không đủ dữ liệu -> trả 422 / local_only, KHÔNG suy diễn Success
        self.svc.set_source_scenario(aid, metric, period, "insufficient_data")
        r_insuff = self.svc.remeasure_incident(op, key)
        self.assertEqual(r_insuff["status_code"], 422)
        self.assertEqual(self.svc.transport.get_incident(key)["latest_result_status"], "Failed")

        # 5) Phát sinh lỗi mới tệ hơn (null_rate = 0.145) -> đo lại FAIL và ghi tăng event_version
        self.svc.set_source_scenario(aid, metric, period, "new_error_emerged")
        r_new = self.svc.remeasure_incident(op, key)
        self.assertEqual(r_new["status_code"], 200)
        self.assertEqual(r_new["engine_result"]["status"], "FAIL")
        self.assertGreater(r_new["engine_result"]["value"], 0.10)

        # 6) Khắc phục hoàn toàn -> đo lại PASS -> OM Success (chưa tự đóng theo Q-59)
        self.svc.set_source_scenario(aid, metric, period, "fully_fixed_pass")
        r_pass = self.svc.remeasure_incident(op, key)
        self.assertEqual(r_pass["status_code"], 200)
        self.assertEqual(r_pass["engine_result"]["status"], "PASS")
        self.assertEqual(r_pass["incident"]["latest_result_status"], "Success")
        self.assertNotEqual(r_pass["incident"]["status"], "Resolved")

    def test_02_f21_multi_schema_multi_db_same_table_name_and_rename_keep_uuid(self):
        # 7) Cùng tên bảng ở nhiều schema & 9) Hai database cùng tên bảng
        t_schema2 = self.svc.catalog.upsert_table({
            "id": "tbl-dwh-archive-raw-gd",
            "name": "raw_giao_dich",
            "fullyQualifiedName": "dwh.archive.raw_giao_dich",
            "databaseSchema": {"name": "archive"},
            "domain": {"fullyQualifiedName": "analytics", "name": "Phân tích"},
            "tags": [{"tagFQN": "Tier.Tier3"}],
            "owners": [],
        })
        t_db2 = self.svc.catalog.upsert_table({
            "id": "tbl-db2-raw-gd",
            "name": "raw_giao_dich",
            "fullyQualifiedName": "dwh_reporting.public.raw_giao_dich",
            "databaseSchema": {"name": "public"},
            "domain": {"fullyQualifiedName": "audit_only", "name": "Kiểm toán"},
            "tags": [{"tagFQN": "Tier.Tier2"}],
            "owners": [],
        })
        all_same_short = self.svc.catalog.list_by_short_name("raw_giao_dich")
        self.assertEqual(len(all_same_short), 3)
        self.assertEqual(
            {t["asset_id"] for t in all_same_short},
            {"tbl-dwh-raw-gd", t_schema2["asset_id"], t_db2["asset_id"]},
        )
        # 8) Đổi tên tài sản nhưng giữ UUID ổn định
        renamed = self.svc.catalog.upsert_table({
            "id": "tbl-dwh-archive-raw-gd",
            "name": "raw_giao_dich_legacy",
            "fullyQualifiedName": "dwh.archive.raw_giao_dich_legacy",
            "databaseSchema": {"name": "archive"},
            "domain": {"fullyQualifiedName": "analytics", "name": "Phân tích"},
            "tags": [{"tagFQN": "Tier.Tier3"}],
            "owners": [],
        })
        self.assertEqual(renamed["asset_id"], "tbl-dwh-archive-raw-gd")
        self.assertEqual(renamed["renamed_from_fqn"], "dwh.archive.raw_giao_dich")
        # Tra cứu theo FQN cũ vẫn ánh xạ về đúng asset_id
        self.assertEqual(self.svc.catalog.get_by_fqn("dwh.archive.raw_giao_dich")["asset_id"], "tbl-dwh-archive-raw-gd")

        # Dịch vụ E2E phải khóa bằng asset_id (không bị ghi đè khi thêm bảng trùng tên ngắn!)
        ws = self.svc.get_workspace_snapshot("sess-usr-op-01")
        self.assertTrue(all(i["asset_fqn"] == "dwh.public.raw_giao_dich" for i in ws["incidents"]))

    def test_03_f24_audit_timeline_filtered_strictly_by_principal_scope(self):
        op = "sess-usr-op-01"
        aud_ext = "sess-usr-aud-03"
        ws = self.svc.get_workspace_snapshot(op)
        key = ws["incidents"][0]["correlation_key"]
        # Tạo sự kiện audit trên domain core_dwh bởi chuyên viên DWH
        self.svc.assign_incident(op, key, "usr-op-01", "user")

        # Chuyên viên DWH thấy sự kiện audit của core_dwh
        aud_dwh = self.svc.get_audit_timeline(op)
        self.assertEqual(aud_dwh["status_code"], 200)
        self.assertTrue(any(e["asset_fqn"] == "dwh.public.raw_giao_dich" for e in aud_dwh["governance_audit"]))

        # Kiểm toán ngoài phạm vi (domain audit_only) KHÔNG được thấy sự kiện audit của core_dwh!
        aud_other = self.svc.get_audit_timeline(aud_ext)
        self.assertEqual(aud_other["status_code"], 200)
        leaked = [
            e
            for e in aud_other["governance_audit"]
            if e["asset_fqn"] == "dwh.public.raw_giao_dich" and e["actor_id"] != "usr-aud-03"
        ]
        self.assertEqual(leaked, [], "F-24: Người ngoài phạm vi không được đọc audit của domain khác")


if __name__ == "__main__":
    unittest.main(verbosity=2)
