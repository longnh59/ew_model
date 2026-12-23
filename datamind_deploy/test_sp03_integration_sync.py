"""Kiểm thử offline SP-03: Transport giả, ánh xạ ID, outbox, đối soát, chống trùng và phục hồi.

Không mở socket, không gọi mạng, không dùng token hay máy chủ OM thật.
"""
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "datamind_deploy"))

import om_iam_catalog
import om_offline_sync


class SP03IntegrationSyncTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.fixture = om_iam_catalog.build_sp02_fixture()
        self.catalog = om_iam_catalog.CatalogRepository(self.con)
        self.catalog.sync_fixture(self.fixture)
        self.orders = self.catalog.get_by_fqn("svc.db.sales.orders")
        self.transport = om_offline_sync.FakeOMTransport()
        self.worker = om_offline_sync.OfflineIntegrationWorker(self.con, self.transport)
        self.id_map = self.worker.ensure_test_case(
            monitor_id="EW01_orders_sla",
            asset_id=self.orders["asset_id"],
            asset_fqn=self.orders["fqn"],
            test_definition_fqn="ew_sla_freshness",
        )

    def tearDown(self):
        self.con.close()

    def test_01_id_separation_and_one_root_creates_one_task_with_three_impacts(self):
        # Đẩy lỗi gốc P1 trên svc.db.sales.orders + 3 báo cáo phụ thuộc
        q = self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="EW-241",
            priority="P1",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000001000,
            aggregates={"observed": 145.0, "expected": 30.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
        )
        self.assertTrue(q["queued"])

        # 3 sự cố con KHÔNG tạo việc mới mà gom dưới lỗi gốc
        for child in self.orders["downstream_impacts"]:
            c_res = self.worker.enqueue_ew_result(
                monitor_id="EW01_orders_sla",
                root_incident_key="EW-241",
                priority="P1",
                period="2026-12-22",
                ew_status="FAIL",
                timestamp_ms=1800000001500,
                aggregates={"observed": 145.0, "threshold": 45.0},
                downstream_impacts=[],
                is_root_cause=False,
            )
            self.assertFalse(c_res["queued"])
            self.assertEqual(c_res["reason"], "child_impact_grouped_under_root")

        stats = self.worker.flush_outbox()
        self.assertEqual(stats["sent"], 1)

        # Kiểm tra tách biệt toàn bộ các ID
        m = self.worker.get_id_map("EW01_orders_sla")
        distinct_ids = {m["asset_id"], m["test_case_id"], m["om_incident_id"], m["om_task_id"]}
        self.assertEqual(len(distinct_ids), 4)
        self.assertNotEqual(m["asset_fqn"], m["test_case_fqn"])

        # Đúng 1 việc, giữ nguyên 3 ảnh hưởng, đúng 1 thông báo (không thông báo kép), P1 bảo toàn
        self.assertEqual(len(self.transport.incidents_by_root), 1)
        self.assertEqual(len(self.transport.tasks), 1)
        inc = self.transport.get_incident("EW-241")
        self.assertEqual(inc["priority"], "P1")
        self.assertEqual(len(inc["downstream_impacts"]), 3)
        self.assertEqual(len(self.worker.delivered_notifications), 1)

    def test_02_duplicate_send_and_replay_prevented(self):
        kwargs = dict(
            monitor_id="EW01_orders_sla",
            root_incident_key="EW-241",
            priority="P1",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000001000,
            aggregates={"observed": 145.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
        )
        first = self.worker.enqueue_ew_result(**kwargs)
        dup = self.worker.enqueue_ew_result(**kwargs)
        self.assertTrue(first["queued"])
        self.assertFalse(dup["queued"])
        self.assertTrue(dup["duplicate"])

        s1 = self.worker.flush_outbox()
        s2 = self.worker.flush_outbox()
        self.assertEqual(s1["sent"], 1)
        self.assertEqual(s2["sent"], 0)
        self.assertEqual(len(self.transport.results_by_fqn[self.id_map["test_case_fqn"]]), 1)
        self.assertEqual(len(self.transport.tasks), 1)
        self.assertEqual(len(self.worker.delivered_notifications), 1)

    def test_03_error_after_write_reconciled_by_readback_without_duplicates(self):
        # Tiêm lỗi timeout XẢY RA SAU KHI máy chủ OM giả đã lưu kết quả!
        self.transport.fail_after_write_once = True
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="EW-241",
            priority="P1",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000002000,
            aggregates={"observed": 150.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
        )

        # Lần 1: gặp timeout sau khi ghi -> đánh dấu failed_retryable
        s1 = self.worker.flush_outbox()
        self.assertEqual(s1["sent"], 0)
        self.assertEqual(s1["retryable"], 1)
        self.assertEqual(len(self.transport.results_by_fqn[self.id_map["test_case_fqn"]]), 1)

        # Lần 2: đọc lại đối soát -> thấy kết quả đã tồn tại -> đánh dấu reconciled, KHÔNG ghi trùng
        s2 = self.worker.flush_outbox()
        self.assertEqual(s2["sent"], 0)
        self.assertEqual(s2["reconciled"], 1)
        self.assertEqual(len(self.transport.results_by_fqn[self.id_map["test_case_fqn"]]), 1)
        self.assertEqual(len(self.transport.tasks), 1)
        self.assertEqual(len(self.worker.delivered_notifications), 1)

    def test_04_success_remeasure_never_auto_closes_q59(self):
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="EW-241",
            priority="P1",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000001000,
            aggregates={"observed": 145.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
        )
        self.worker.flush_outbox()

        # Đo lại đạt (PASS -> Success) -> ghi nhận Success nhưng KHÔNG tự đóng incident (Q-59 mở)
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="EW-241",
            priority="P1",
            period="2026-12-22",
            ew_status="PASS",
            timestamp_ms=1800000005000,
            aggregates={"observed": 18.0, "expected": 30.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
            event_version=2,
        )
        self.worker.flush_outbox()
        inc = self.transport.get_incident("EW-241")
        self.assertEqual(inc["latest_result_status"], "Success")
        self.assertNotEqual(inc["status"], "Resolved", "Q-59 đang mở: KHÔNG được tự đóng sự cố")
        self.assertTrue(inc["manual_close_required"])
        # Không phát thêm thông báo lỗi mới
        self.assertEqual(len(self.worker.delivered_notifications), 1)

    def test_05_late_out_of_order_event_does_not_reopen_closed_incident(self):
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="EW-241",
            priority="P1",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000001000,
            aggregates={"observed": 145.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
        )
        self.worker.flush_outbox()

        # Người trực xác minh 3 báo cáo đã chạy lại và đóng thủ công tại mốc t=1800000010000
        self.transport.manual_close_incident(
            "EW-241",
            closed_at_ms=1800000010000,
            actor="minh.ops",
            verification_note="Đã chạy lại cả 3 báo cáo phụ thuộc",
        )

        # Một sự kiện lỗi đến muộn (timestamp cũ hơn mốc đóng) lọt vào hàng đợi
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="EW-241",
            priority="P1",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000004000,
            aggregates={"observed": 120.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
            event_version=3,
        )
        stats = self.worker.flush_outbox()
        self.assertEqual(stats["ignored_stale"], 1)
        inc = self.transport.get_incident("EW-241")
        self.assertEqual(inc["status"], "Resolved", "Sự kiện đến muộn không được mở lại sự cố đã đóng")
        self.assertEqual(len(self.worker.delivered_notifications), 1)

    def test_06_disconnect_and_chronological_recovery_never_drops_p1(self):
        # Mất kết nối OM hoàn toàn
        self.transport.offline = True
        # Đưa vào hàng đợi đảo thứ tự thời gian (t=6000 trước, t=1000 sau)
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="EW-241",
            priority="P1",
            period="2026-12-22",
            ew_status="PASS",
            timestamp_ms=1800000006000,
            aggregates={"observed": 20.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
            event_version=2,
        )
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="EW-241",
            priority="P1",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000001000,
            aggregates={"observed": 145.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
            event_version=1,
        )

        # Thử đẩy khi OM đang mất kết nối -> không mất dữ liệu, giữ trong outbox
        down_stats = self.worker.flush_outbox()
        self.assertEqual(down_stats["sent"], 0)
        self.assertEqual(down_stats["retryable"], 1)

        # OM phục hồi -> xả outbox đúng thứ tự thời gian (FAIL 1000 -> PASS 6000)
        self.transport.offline = False
        up_stats = self.worker.flush_outbox()
        self.assertEqual(up_stats["sent"], 2)
        results = self.transport.list_test_case_results(self.id_map["test_case_fqn"])
        self.assertEqual([r["timestamp"] for r in results], [1800000001000, 1800000006000])
        self.assertEqual([r["testCaseStatus"] for r in results], ["Failed", "Success"])
        inc = self.transport.get_incident("EW-241")
        self.assertEqual(inc["priority"], "P1")
        self.assertEqual(len(inc["downstream_impacts"]), 3)
        self.assertNotEqual(inc["status"], "Resolved")
        self.assertEqual(len(self.worker.delivered_notifications), 1)

    def test_07_local_only_statuses_never_pushed_and_kill_switch_plus_rollback(self):
        for st in ("WARN", "SKIP", "SHADOW", "MISSING"):
            r = self.worker.enqueue_ew_result(
                monitor_id="EW01_orders_sla",
                root_incident_key="EW-999",
                priority="P2",
                period="2026-12-22",
                ew_status=st,
                timestamp_ms=1800000001000,
                aggregates={"observed": 1.0},
                downstream_impacts=[],
            )
            self.assertFalse(r["queued"])
            self.assertEqual(r["reason"], "local_only_status")

        # Kill-switch dừng đẩy ngay lập tức nhưng vẫn lưu outbox cục bộ
        self.worker.publisher_enabled = False
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="EW-242",
            priority="P1",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000009000,
            aggregates={"observed": 99.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
        )
        paused = self.worker.flush_outbox()
        self.assertFalse(paused["publisher_enabled"])
        self.assertEqual(paused["sent"], 0)
        self.assertEqual(len(self.transport.incidents_by_root), 0)

        # Kiểm tra rollback schema SP-03 sạch
        om_offline_sync.migrate_down(self.con)
        rem = {
            r[0]
            for r in self.con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'om_%'"
            ).fetchall()
        }
        self.assertNotIn("om_outbox", rem)
        self.assertNotIn("om_id_map", rem)
        self.assertNotIn("om_notifications_sent", rem)
        self.assertNotIn("om_reconcile_log", rem)

    def test_08_negative_reject_auto_close_payload_and_raw_row_aggregates(self):
        # Cấm tự thêm autoCloseIncident vào payload tạo TestCase
        with self.assertRaises(ValueError):
            self.transport.put_test_case(
                {
                    "name": "EW_BAD",
                    "entityLink": "<#E::table::svc.db.sales.orders>",
                    "testDefinition": "ew_sla",
                    "autoCloseIncident": True,
                },
                asset_fqn="svc.db.sales.orders",
            )
        # Cấm đưa dữ liệu dòng / trường không hợp lệ vào outbox
        with self.assertRaises(ValueError):
            self.worker.enqueue_ew_result(
                monitor_id="EW01_orders_sla",
                root_incident_key="EW-BAD",
                priority="P1",
                period="2026-12-22",
                ew_status="FAIL",
                timestamp_ms=1800000009000,
                aggregates={"customer_cccd": "001202000123"},
                downstream_impacts=[],
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
