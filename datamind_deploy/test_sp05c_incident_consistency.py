"""SP-05C Regression Tests cho Agent 2 (Incident Consistency — F-17, F-18, F-22, F-23, F-25).

Tái hiện trước khi sửa (T-02):
- F-17: Đo lại PASS + đủ downstream nhưng gửi close_reason không hợp lệ -> Fake OM đã Resolved trong khi EW vẫn 'mới' (split-brain!).
- F-18: Ánh xạ trạng thái sai (WARN -> FAIL, SKIP/SHADOW/MISSING -> PASS) thay vì hợp đồng chung SP-01.
- F-22: Đo lại không tìm thấy kết quả của monitor mục tiêu lại rơi về eval_out[0] của monitor khác!
- F-23: _iso_to_ms dùng thời gian hiện tại (time.time) thay vì từ chối timestamp không hợp lệ.
- F-25: Thao tác thất bại phải ghi audit và hỗ trợ reconciliation khi lỗi xảy ra giữa 2 bước ghi EW/OM.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "datamind_deploy"))

import om_e2e_service
import om_offline_sync


class SP05CIncidentConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.svc = om_e2e_service.OfflineWorkspaceService()

    def tearDown(self):
        self.svc.close()

    def test_01_f17_invalid_close_reason_never_causes_om_ew_split_brain(self):
        op = "sess-usr-op-01"
        ws = self.svc.get_workspace_snapshot(op)
        target = next(i for i in ws["incidents"] if i["metric"] == "null_rate")
        key = target["correlation_key"]
        # Đưa nguồn về trạng thái đã khắc phục hoàn toàn rồi đo lại PASS
        self.svc.set_source_scenario(target["asset_id"], target["metric"], target["period"], "fully_fixed_pass")
        rem = self.svc.remeasure_incident(op, key)
        self.assertEqual(rem["status_code"], 200)
        det = self.svc.get_incident_detail(op, key)
        dn_ids = [d["id"] for d in det["lineage_impacts"]]

        # Gửi close_reason KHÔNG hợp lệ -> phải trả HTTP 400 TRƯỚC KHI ghi OM hay EW!
        res = self.svc.close_incident(
            op,
            key,
            verification_note="Ghi chú hợp lệ",
            verified_downstream_ids=dn_ids,
            close_reason="ly_do_khong_ton_tai_xyz",
        )
        self.assertEqual(res["status_code"], 400)

        # Cả Fake OM và EW Engine đều PHẢI vẫn đang mở (0 lệch trạng thái!)
        om_inc = self.svc.transport.get_incident(key)
        ew_row = self.svc.engine.con.execute(
            "SELECT status FROM incident WHERE id = ?",
            (self.svc.incident_meta[key]["ew_incident_id"],),
        ).fetchone()
        self.assertNotEqual(om_inc["status"], "Resolved", "F-17: Fake OM không được chuyển Resolved khi close_reason không hợp lệ")
        self.assertNotEqual(ew_row["status"], "đã xử lý")

        # F-25: Thao tác thất bại phải có bản ghi audit
        audits = self.svc.authorizer.list_audit_events(limit=10)
        self.assertTrue(any(a["action"] == "manual_close_incident" and a["outcome"] == "rejected_validation" for a in audits))

    def test_02_f17_reconciliation_recovers_mid_close_fault_between_om_and_ew(self):
        op = "sess-usr-op-01"
        ws = self.svc.get_workspace_snapshot(op)
        target = next(i for i in ws["incidents"] if i["metric"] == "duplicate_count")
        key = target["correlation_key"]
        self.svc.set_source_scenario(target["asset_id"], target["metric"], target["period"], "fully_fixed_pass")
        self.assertEqual(self.svc.remeasure_incident(op, key)["status_code"], 200)
        det = self.svc.get_incident_detail(op, key)
        dn_ids = [d["id"] for d in det["lineage_impacts"]]

        # Tiêm lỗi xảy ra GIỮA bước đóng OM và bước đóng EW Engine
        res = self.svc.close_incident(
            op,
            key,
            verification_note="Xác minh đủ",
            verified_downstream_ids=dn_ids,
            close_reason="đã sửa",
            _inject_ew_close_error=True,
        )
        self.assertEqual(res["status_code"], 500)

        # Chạy đối soát reconciliation -> tự động đồng bộ lại EW/OM hết lệch trạng thái!
        rec = self.svc.reconcile_close_states()
        self.assertGreaterEqual(rec["reconciled_count"], 1)
        om_inc = self.svc.transport.get_incident(key)
        ew_row = self.svc.engine.con.execute(
            "SELECT status FROM incident WHERE id = ?",
            (self.svc.incident_meta[key]["ew_incident_id"],),
        ).fetchone()
        self.assertEqual(om_inc["status"], "Resolved")
        self.assertEqual(ew_row["status"], "đã xử lý")

    def test_03_f18_shared_status_contract_never_turns_warn_to_fail_or_skip_to_success(self):
        self.assertEqual(om_offline_sync.map_ew_status_to_om("FAIL"), "Failed")
        self.assertEqual(om_offline_sync.map_ew_status_to_om("PASS"), "Success")
        for local_st in ("WARN", "SKIP", "SHADOW", "MISSING", "UNKNOWN", "", None):
            self.assertIsNone(
                om_offline_sync.map_ew_status_to_om(local_st),
                f"F-18: Trạng thái {local_st!r} phải giữ cục bộ (None), KHÔNG chuyển thành Failed hay Success",
            )

    def test_04_f22_remeasure_never_falls_back_to_another_monitor(self):
        op = "sess-usr-op-01"
        ws = self.svc.get_workspace_snapshot(op)
        target = next(i for i in ws["incidents"] if i["metric"] == "null_rate")
        key = target["correlation_key"]
        # Giả lập monitor mục tiêu không trả kết quả nhưng 1 monitor khác trả PASS
        orig_push = self.svc._push_engine_point
        try:
            self.svc._push_engine_point = lambda *a, **kw: [
                {"monitor_id": "SOME_OTHER_MONITOR", "status": "PASS", "value": 0.01}
            ]
            self.svc.set_source_scenario(target["asset_id"], target["metric"], target["period"], "fully_fixed_pass")
            res = self.svc.remeasure_incident(op, key)
            self.assertEqual(res["status_code"], 422, "F-22: Không được lấy kết quả monitor khác làm fallback")
            om_inc = self.svc.transport.get_incident(key)
            self.assertEqual(om_inc["latest_result_status"], "Failed")
        finally:
            self.svc._push_engine_point = orig_push

    def test_05_f23_invalid_timestamp_raises_error_instead_of_using_current_time(self):
        with self.assertRaises(ValueError):
            om_e2e_service._iso_to_ms("not-a-valid-timestamp")
        with self.assertRaises(ValueError):
            om_e2e_service._iso_to_ms("")
        with self.assertRaises(ValueError):
            om_e2e_service._iso_to_ms(None)
        # Timestamp hợp lệ vẫn đổi chính xác sang epoch ms 13 chữ số
        ms = om_e2e_service._iso_to_ms("2026-12-01T05:52:00+07:00")
        self.assertTrue(10**12 <= ms < 10**13)


if __name__ == "__main__":
    unittest.main(verbosity=2)
