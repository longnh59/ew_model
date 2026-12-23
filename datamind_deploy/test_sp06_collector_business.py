"""SP-06 (Vai trò 2, 3 & 6): Kiểm thử Read-only Collector, CSDL SQLite tổng hợp, và sửa lỗi F-71, F-72, F-73, F-74."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

import om_spm05_service as svc_mod
import sp06_data_collector as col_mod


class TestSP06CollectorAndBusinessFixes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="sp06_biz_")
        self.db_path = Path(self.tmp.name) / "workspace.db"
        self.src_path = Path(self.tmp.name) / "source.db"
        self.svc = svc_mod.SPM05OperatorService(db_path=str(self.db_path), source_db_path=str(self.src_path))

    def tearDown(self):
        self.svc.close()
        self.tmp.cleanup()

    def test_01_readonly_collector_enforces_ro_qid_limit_and_watermark(self):
        # R-05: Định danh không hợp lệ bị từ chối
        with self.assertRaises(ValueError):
            col_mod.validate_identifier("raw_banking_t02; DROP TABLE x", "table")
        self.assertEqual(col_mod.validate_identifier("raw_banking_t02", "table"), '"raw_banking_t02"')

        # R-07: Kết nối collector chỉ đọc phải từ chối mọi câu lệnh ghi
        with self.assertRaises(PermissionError):
            self.svc.collector.query_aggregates("DELETE FROM raw_banking_t02")

        # Giới hạn số dòng trả về (fetchmany)
        limited_col = col_mod.ReadOnlyMetricCollector(self.svc.source_db, max_fetch_rows=2)
        rows = limited_col.query_aggregates("SELECT ma_tinh, COUNT(*) AS cnt FROM raw_customer_t01 GROUP BY ma_tinh")
        self.assertLessEqual(len(rows), 2)

        # Watermark được cập nhật sau khi thu thập thật
        ev = self.svc.collector.collect_and_evaluate_asset("dwh.banking.raw_banking_t02", metric="null_rate")
        self.assertEqual(ev["collector_mode"], "READ_ONLY_AGGREGATE")
        self.assertEqual(ev["detector_version"], col_mod.DETECTOR_VERSION)
        self.assertTrue(ev["source"].startswith("sqlite_readonly:"))
        self.assertIsNotNone(ev["measured_at"])
        self.assertIsNotNone(ev["watermark"])
        self.assertIn(("dwh.banking.raw_banking_t02", "null_rate"), self.svc.collector.watermarks)

    def test_02_f71_batch_126m_eta_all_five_scenarios(self):
        # 1. Trễ SLA (checkpoint tốc độ tụt từ 14.2k xuống 9.8k dòng/s cho 126M dòng, SLA 05:00)
        self.svc.source_db.seed_batch_126m("late_sla_breach")
        ev_late = self.svc.collector.collect_and_evaluate_batch_126m_eta()
        self.assertIn(ev_late["status"], ("FAIL", "WARN"))
        self.assertGreater(ev_late["eta_details"]["central_finish_min"], 240.0)
        self.assertLess(ev_late["eta_details"]["sla_slack_central_min"], 0.0)
        self.assertEqual(ev_late["denominator"], 126_000_000)

        # 2. Phục hồi tốc độ (16.5k dòng/s -> kịp trước 05:00) -> PASS
        self.svc.source_db.seed_batch_126m("fully_fixed_pass")
        ev_ok = self.svc.collector.collect_and_evaluate_batch_126m_eta()
        self.assertEqual(ev_ok["status"], "PASS")
        self.assertLess(ev_ok["eta_details"]["central_finish_min"], 240.0)
        self.assertGreater(ev_ok["eta_details"]["sla_slack_central_min"], 0.0)

        # 3. Vẫn lỗi -> FAIL/WARN
        self.svc.source_db.seed_batch_126m("still_failing")
        ev_still = self.svc.collector.collect_and_evaluate_batch_126m_eta()
        self.assertIn(ev_still["status"], ("FAIL", "WARN"))

        # 4. Thiếu mẫu (0 checkpoint) -> INSUFFICIENT_DATA, KHÔNG trả PASS
        self.svc.source_db.seed_batch_126m("insufficient_samples")
        ev_ins = self.svc.collector.collect_and_evaluate_batch_126m_eta()
        self.assertEqual(ev_ins["status"], "INSUFFICIENT_DATA")
        self.assertNotEqual(ev_ins["status"], "PASS")

        # 5. Mất kết nối nguồn -> UNAVAILABLE, KHÔNG trả PASS
        self.svc.source_db.seed_batch_126m("source_disconnected")
        ev_off = self.svc.collector.collect_and_evaluate_batch_126m_eta()
        self.assertEqual(ev_off["status"], "UNAVAILABLE")
        self.assertNotEqual(ev_off["status"], "PASS")

    def test_03_f72_real_sqlite_change_remeasure_immutable_original_and_manual_close(self):
        # Bằng chứng gốc INC-003 (raw_banking_t02 null_rate=7.3%)
        d_init = self.svc.get_incident_detail("sess-de-bank", "INC-003")
        orig_ev_before = dict(d_init["incident"]["original_evidence"])

        # Đo lại khi SQLite thực tế vẫn còn 73/1000 NULL (7.3%) -> Engine trả FAIL
        r_fail = self.svc.remeasure_incident("sess-de-bank", "INC-003")
        self.assertEqual(r_fail["status_code"], 200)
        self.assertEqual(r_fail["remeasure_evidence"]["status"], "FAIL")
        self.assertAlmostEqual(r_fail["remeasure_evidence"]["observed_value"], 0.073, places=3)
        self.assertEqual(r_fail["remeasure_evidence"]["detector_version"], col_mod.DETECTOR_VERSION)

        # Thiếu mẫu trực tiếp trong SQLite (< 30 bản ghi) -> INSUFFICIENT_DATA, chặn đóng
        self.svc.set_demo_source_state("sess-de-bank", "INC-003", "insufficient_samples")
        r_ins = self.svc.remeasure_incident("sess-de-bank", "INC-003")
        self.assertEqual(r_ins["status_code"], 200)
        self.assertEqual(r_ins["remeasure_evidence"]["status"], "INSUFFICIENT_DATA")
        self.assertEqual(r_ins["incident"]["recovery_status"], "INSUFFICIENT_DATA")
        self.assertEqual(
            self.svc.close_incident("sess-de-bank", "INC-003", close_reason="đã sửa", verification_note="Thử đóng khi thiếu mẫu")["status_code"],
            400,
        )

        # Mất kết nối nguồn -> HTTP 503 UNAVAILABLE, chặn đóng
        self.svc.set_demo_source_state("sess-de-bank", "INC-003", "source_disconnected")
        r_503 = self.svc.remeasure_incident("sess-de-bank", "INC-003")
        self.assertEqual(r_503["status_code"], 503)
        self.assertEqual(r_503["remeasure_evidence"]["status"], "UNAVAILABLE")

        # Khắc phục trực tiếp dữ liệu trong bảng SQLite raw_banking_t02 (giảm NULL từ 73 xuống 15/1000 = 1.5%)
        self.svc.source_db.seed_null_rate_banking_t02("still_failing")
        with closing(sqlite3.connect(str(self.src_path))) as con:
            con.execute(
                "UPDATE raw_banking_t02 SET so_dinh_danh = 'FIXED_' || tx_id "
                "WHERE tx_id IN (SELECT tx_id FROM raw_banking_t02 WHERE so_dinh_danh IS NULL LIMIT 58)"
            )
            con.commit()

        r_pass = self.svc.remeasure_incident("sess-de-bank", "INC-003")
        self.assertEqual(r_pass["status_code"], 200)
        self.assertEqual(r_pass["remeasure_evidence"]["status"], "PASS")
        self.assertAlmostEqual(r_pass["remeasure_evidence"]["observed_value"], 0.015, places=3)
        # Giữ nguyên bằng chứng gốc bất biến & KHÔNG tự đóng (Q-59)
        self.assertEqual(r_pass["incident"]["original_evidence"], orig_ev_before)
        self.assertEqual(r_pass["incident"]["incident_status"], "PENDING_RECOVERY")
        self.assertNotEqual(r_pass["incident"]["incident_status"], "RESOLVED")

        # Chưa xác minh downstream -> chặn đóng (400)
        c_no_dn = self.svc.close_incident("sess-de-bank", "INC-003", close_reason="đã sửa", verification_note="Thiếu downstream", verified_downstreams=[])
        self.assertEqual(c_no_dn["status_code"], 400)

        # Đủ downstream -> đóng thủ công thành công
        dns = [d["fqn"] for d in r_pass["incident"]["downstreams"]]
        c_ok = self.svc.close_incident("sess-de-bank", "INC-003", close_reason="đã sửa", verification_note="Đã đo lại PASS và xác minh đủ downstream", verified_downstreams=dns)
        self.assertEqual(c_ok["status_code"], 200)
        self.assertEqual(c_ok["incident"]["incident_status"], "RESOLVED")

    def test_04_f73_real_30d_backtest_with_coverage_no_hardcoded_two(self):
        # raw_finance_t01 có 28/30 ngày (93.3%) và 3 ngày bất thường thực (KHÔNG phải số cố định 2!)
        pv1 = self.svc.preview_monitor_wizard("sess-st-fin", {
            "asset_fqn": "dwh.finance.raw_finance_t01",
            "alert_code": "DQ03-T01",
            "available_metrics": ["null_rate"],
        })
        self.assertEqual(pv1["status_code"], 200)
        bt1 = pv1["dry_run_preview"]
        self.assertEqual(bt1["backtest_days"], 30)
        self.assertEqual(bt1["days_with_data"], 28)
        self.assertAlmostEqual(bt1["coverage_pct"], 93.3, places=1)
        self.assertEqual(bt1["estimated_alerts_30d"], 3)
        self.assertFalse(bt1["insufficient_history"])

        # raw_ecommerce_t01 có 30/30 ngày (100%) và 1 ngày bất thường thực
        pv2 = self.svc.preview_monitor_wizard("sess-de-ecom", {
            "asset_fqn": "dwh.ecommerce.raw_ecommerce_t01",
            "alert_code": "DQ04-T01",
            "available_metrics": ["duplicate_count"],
        })
        bt2 = pv2["dry_run_preview"]
        self.assertEqual(bt2["days_with_data"], 30)
        self.assertEqual(bt2["estimated_alerts_30d"], 1)

        # aux_telecom_t10 chỉ có 3/30 ngày (10.0%) -> insufficient_history=True, không trả số cố định 2
        pv3 = self.svc.preview_monitor_wizard("sess-de-tel", {
            "asset_fqn": "dwh.telecom.aux_telecom_t10",
            "alert_code": "DQ03-T01",
            "available_metrics": ["null_rate"],
        })
        bt3 = pv3["dry_run_preview"]
        self.assertTrue(bt3["insufficient_history"])
        self.assertEqual(bt3["days_with_data"], 3)
        self.assertEqual(bt3["estimated_alerts_30d"], 0)

    def test_05_f74_dynamic_provenance_stats_synced_with_database(self):
        # Đối chiếu trực tiếp từ SQL GROUP BY provenance trên DB với các API
        db_counts = dict(self.svc.con.execute(
            "SELECT provenance, COUNT(*) FROM spm05_incident GROUP BY provenance ORDER BY provenance"
        ).fetchall())
        ws = self.svc.get_my_workspace("sess-admin-sys")
        gov = self.svc.get_governance_overview("sess-admin-sys")
        inc_list = self.svc.list_incidents("sess-admin-sys")

        self.assertEqual(ws["provenance_summary"]["counts_by_provenance"], db_counts)
        self.assertEqual(gov["provenance_summary"]["counts_by_provenance"], db_counts)
        self.assertEqual(inc_list["provenance_summary"]["counts_by_provenance"], db_counts)
        self.assertEqual(ws["provenance_summary"]["total"], sum(db_counts.values()))
        self.assertTrue(ws["provenance_summary"]["computed_from_db"])

        # Thay đổi provenance 1 dòng trong DB -> thống kê phải đổi theo ngay (chứng minh không hardcode)
        self.svc.con.execute("UPDATE spm05_incident SET provenance='REAL_COLLECTOR_ENGINE' WHERE incident_id='INC-030'")
        self.svc.con.commit()
        ws2 = self.svc.get_my_workspace("sess-admin-sys")
        self.assertEqual(ws2["provenance_summary"]["counts_by_provenance"].get("REAL_COLLECTOR_ENGINE"), 1)


if __name__ == "__main__":
    unittest.main()
