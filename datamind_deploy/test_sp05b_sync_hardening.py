"""SP-05B Regression Tests cho Agent 1 (Incident & State Machine) và Agent 2 (Outbox & Reliability).

Thiết kế theo nguyên tắc T-02: tái hiện lỗi trước khi sửa trên nền dd2bf1d, sau đó xanh sau khi sửa.
Thuần offline (dùng SQLite trong bộ nhớ và SQLite tạm trên đĩa, không mở socket hay gọi mạng).
"""
from contextlib import closing
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "datamind_deploy"))

import om_iam_catalog
import om_offline_sync


class SP05BIncidentStateMachineTests(unittest.TestCase):
    """6 kịch bản hồi quy bắt buộc của Agent 1."""

    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.fixture = om_iam_catalog.build_sp02_fixture()
        self.catalog = om_iam_catalog.CatalogRepository(self.con)
        self.catalog.sync_fixture(self.fixture)
        self.orders = self.catalog.get_by_fqn("svc.db.sales.orders")
        self.transport = om_offline_sync.FakeOMTransport()
        self.worker = om_offline_sync.OfflineIntegrationWorker(self.con, self.transport)
        self.worker.ensure_test_case(
            monitor_id="EW01_orders_sla",
            asset_id=self.orders["asset_id"],
            asset_fqn=self.orders["fqn"],
            test_definition_fqn="ew_sla_freshness",
        )

    def tearDown(self):
        self.con.close()

    def test_01_priority_escalation_p3_to_p2_to_p1_and_no_unapproved_downgrade(self):
        # P3 -> P2 -> P1 phải chuyển cấp và không làm mất P1; sau đó P2 đến sau không được hạ cấp P1 mặc định
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="CORR-01",
            priority="P3",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000001000,
            aggregates={"observed": 60.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"][:1],
            event_version=1,
        )
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="CORR-01",
            priority="P2",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000002000,
            aggregates={"observed": 90.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"][:2],
            event_version=2,
        )
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="CORR-01",
            priority="P1",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000003000,
            aggregates={"observed": 145.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
            event_version=3,
        )
        self.worker.flush_outbox()

        inc = self.transport.get_incident("CORR-01")
        self.assertEqual(inc["priority"], "P1", "Phải nâng mức ưu tiên từ P3 -> P2 -> P1")
        self.assertEqual(self.transport.tasks[inc["task_id"]]["priority"], "P1")
        # Phải phát thông báo mở ban đầu + chuyển cấp (tối thiểu có thông báo P1, không gửi trùng cùng mức)
        priorities_sent = [n["priority"] for n in self.worker.delivered_notifications]
        self.assertIn("P1", priorities_sent, "Không được mất thông báo chuyển cấp P1")

        # Gửi thêm 1 sự kiện P2 sau khi đã lên P1 -> KHÔNG được tự hạ cấp ngoài chính sách
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="CORR-01",
            priority="P2",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000004000,
            aggregates={"observed": 80.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
            event_version=4,
        )
        self.worker.flush_outbox()
        inc_after = self.transport.get_incident("CORR-01")
        self.assertEqual(inc_after["priority"], "P1", "Không được hạ priority P1 -> P2 ngoài chính sách")

        # Gửi lại P1 trùng lặp -> chống thông báo trùng
        count_before = len(self.worker.delivered_notifications)
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="CORR-01",
            priority="P1",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000005000,
            aggregates={"observed": 150.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
            event_version=5,
        )
        self.worker.flush_outbox()
        self.assertEqual(len(self.worker.delivered_notifications), count_before)

    def test_02_failed_at_t200_ignores_late_success_at_t150(self):
        # Failed tại T200 trước
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="CORR-02",
            priority="P1",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000200000,
            aggregates={"observed": 145.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
            event_version=1,
        )
        self.worker.flush_outbox()

        # Nhận Success đến muộn tại T150 (< T200) -> KHÔNG được ghi đè trạng thái mới nhất thành Success!
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="CORR-02",
            priority="P1",
            period="2026-12-22",
            ew_status="PASS",
            timestamp_ms=1800000150000,
            aggregates={"observed": 20.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
            event_version=2,
        )
        self.worker.flush_outbox()

        inc = self.transport.get_incident("CORR-02")
        self.assertEqual(inc["latest_result_status"], "Failed", "Dữ liệu Success cũ (T150) không được ghi đè Failed mới (T200)")
        self.assertEqual(inc["latest_result_ts_ms"], 1800000200000)

    def test_03_same_timestamp_corrected_observed_99_to_117_version_1_to_2(self):
        ts = 1800000300000
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="CORR-03",
            priority="P2",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=ts,
            aggregates={"observed": 99.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
            event_version=1,
        )
        self.worker.flush_outbox()

        # Sửa observed 99 -> 117 cùng timestamp, event_version tăng 1 -> 2
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="CORR-03",
            priority="P2",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=ts,
            aggregates={"observed": 117.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
            event_version=2,
        )
        self.worker.flush_outbox()

        tc_fqn = self.worker.get_id_map("EW01_orders_sla")["test_case_fqn"]
        results = self.transport.list_test_case_results(tc_fqn)
        latest = [r for r in results if r["timestamp"] == ts][-1]
        val_map = {v["name"]: float(v["value"]) for v in latest["testResultValue"]}
        self.assertEqual(val_map["observed"], 117.0, "Kết quả hiệu chỉnh v2 (observed=117) phải được ghi nhận")
        self.assertEqual(latest["event_version"], 2)

    def test_04_reject_close_incident_before_successful_remeasure(self):
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="CORR-04",
            priority="P1",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000400000,
            aggregates={"observed": 145.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
        )
        self.worker.flush_outbox()

        # Đóng khi chưa đo lại thành công -> phải từ chối theo chính sách mặc định qua cổng Worker
        with self.assertRaises(ValueError):
            self.worker.manual_close_incident(
                "CORR-04",
                closed_at_ms=1800000410000,
                actor="operator_a",
                verification_note="Thử đóng sớm khi chưa đo lại",
            )
        inc = self.transport.get_incident("CORR-04")
        self.assertNotEqual(inc["status"], "Resolved")

    def test_05_recurrence_after_resolved_opens_new_occurrence(self):
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="CORR-05",
            priority="P1",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000500000,
            aggregates={"observed": 145.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
            event_version=1,
        )
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="CORR-05",
            priority="P1",
            period="2026-12-22",
            ew_status="PASS",
            timestamp_ms=1800000510000,
            aggregates={"observed": 18.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
            event_version=2,
        )
        self.worker.flush_outbox()

        first_inc = self.transport.manual_close_incident(
            "CORR-05",
            closed_at_ms=1800000520000,
            actor="operator_a",
            verification_note="Đã đo lại đạt và xác minh đủ báo cáo",
            verified_downstream_ids=[d["id"] for d in self.orders["downstream_impacts"]],
        )
        self.assertEqual(first_inc["status"], "Resolved")
        self.assertEqual(first_inc["occurrence_seq"], 1)

        # Tái phát lỗi MỚI tại T=550000 (> closed_at_ms=520000) -> phải mở occurrence thứ 2 & task mới!
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="CORR-05",
            priority="P1",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000550000,
            aggregates={"observed": 160.0, "threshold": 45.0},
            downstream_impacts=self.orders["downstream_impacts"],
            event_version=3,
        )
        self.worker.flush_outbox()

        second_inc = self.transport.get_incident("CORR-05")
        self.assertEqual(second_inc["status"], "New")
        self.assertEqual(second_inc["occurrence_seq"], 2)
        self.assertNotEqual(second_inc["id"], first_inc["id"])
        self.assertNotEqual(second_inc["task_id"], first_inc["task_id"])
        self.assertEqual(len(self.transport.list_occurrences("CORR-05")), 2)

    def test_06_update_impacts_when_additional_downstream_emerges(self):
        initial_impacts = self.orders["downstream_impacts"][:2]
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="CORR-06",
            priority="P1",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000600000,
            aggregates={"observed": 120.0, "threshold": 45.0},
            downstream_impacts=initial_impacts,
            event_version=1,
        )
        self.worker.flush_outbox()
        inc1 = self.transport.get_incident("CORR-06")
        self.assertEqual(len(inc1["downstream_impacts"]), 2)

        # Phát sinh thêm báo cáo thứ 3 và thứ 4 trong lúc sự cố đang mở -> hợp nhất không mất ảnh hưởng cũ
        extra = [
            self.orders["downstream_impacts"][2],
            {"id": "rpt-004", "fqn": "bi.dash.ops.rpt_dispatch", "name": "Báo cáo điều phối"},
        ]
        self.worker.enqueue_ew_result(
            monitor_id="EW01_orders_sla",
            root_incident_key="CORR-06",
            priority="P1",
            period="2026-12-22",
            ew_status="FAIL",
            timestamp_ms=1800000610000,
            aggregates={"observed": 135.0, "threshold": 45.0},
            downstream_impacts=extra,
            event_version=2,
        )
        self.worker.flush_outbox()
        inc2 = self.transport.get_incident("CORR-06")
        ids = {d["id"] for d in inc2["downstream_impacts"]}
        self.assertEqual(ids, {"rpt-001", "rpt-002", "rpt-003", "rpt-004"})
        self.assertEqual(len(self.transport.tasks[inc2["task_id"]]["downstream_impacts"]), 4)


class SP05BOutboxReliabilityTests(unittest.TestCase):
    """Kiểm thử độ tin cậy hàng đợi Outbox của Agent 2."""

    def _setup_worker(self, con, transport, **kwargs):
        fixture = om_iam_catalog.build_sp02_fixture()
        cat = om_iam_catalog.CatalogRepository(con)
        cat.sync_fixture(fixture)
        orders = cat.get_by_fqn("svc.db.sales.orders")
        worker = om_offline_sync.OfflineIntegrationWorker(con, transport, **kwargs)
        worker.ensure_test_case(
            monitor_id="EW01_orders_sla",
            asset_id=orders["asset_id"],
            asset_fqn=orders["fqn"],
            test_definition_fqn="ew_sla_freshness",
        )
        return worker, orders

    def test_01_separate_processing_vs_write_attempts_timeout_before_and_after_write(self):
        with closing(sqlite3.connect(":memory:")) as con:
            tr = om_offline_sync.FakeOMTransport()
            worker, orders = self._setup_worker(con, tr, base_backoff_ms=0, max_retries=4)
            # 1) Timeout TRƯỚC khi ghi -> máy chủ chưa có bản ghi -> lần sau phải ghi thành công
            tr.fail_before_write_once = True
            q1 = worker.enqueue_ew_result(
                monitor_id="EW01_orders_sla",
                root_incident_key="REL-01",
                priority="P1",
                period="2026-12-22",
                ew_status="FAIL",
                timestamp_ms=1800001000000,
                aggregates={"observed": 100.0, "threshold": 45.0},
                downstream_impacts=orders["downstream_impacts"],
                event_version=1,
            )
            s1 = worker.flush_outbox(now_ms=1800001001000)
            self.assertEqual(s1["retryable"], 1)
            row1 = con.execute("SELECT processing_attempts, write_attempts, state FROM om_outbox WHERE id=?", (q1["outbox_id"],)).fetchone()
            self.assertEqual(row1["processing_attempts"], 1)
            self.assertEqual(row1["write_attempts"], 1)
            self.assertEqual(row1["state"], "failed_retryable")

            # Lần 2 ghi thành công
            s2 = worker.flush_outbox(now_ms=1800001002000)
            self.assertEqual(s2["sent"], 1)
            row2 = con.execute("SELECT processing_attempts, write_attempts, state FROM om_outbox WHERE id=?", (q1["outbox_id"],)).fetchone()
            self.assertEqual(row2["processing_attempts"], 2)
            self.assertEqual(row2["write_attempts"], 2)
            self.assertEqual(row2["state"], "sent")

            # 2) Timeout SAU KHI ghi -> lần thử lại đọc lại nội dung & version -> reconciled (write_attempts KHÔNG tăng thêm!)
            tr.fail_after_write_once = True
            q2 = worker.enqueue_ew_result(
                monitor_id="EW01_orders_sla",
                root_incident_key="REL-01",
                priority="P1",
                period="2026-12-22",
                ew_status="FAIL",
                timestamp_ms=1800001000000,
                aggregates={"observed": 117.0, "threshold": 45.0},
                downstream_impacts=orders["downstream_impacts"],
                event_version=2,
            )
            worker.flush_outbox(now_ms=1800001003000)
            s3 = worker.flush_outbox(now_ms=1800001004000)
            self.assertEqual(s3["reconciled"], 1)
            row3 = con.execute("SELECT processing_attempts, write_attempts, state FROM om_outbox WHERE id=?", (q2["outbox_id"],)).fetchone()
            self.assertEqual(row3["processing_attempts"], 2)
            self.assertEqual(row3["write_attempts"], 1, "Đối soát đọc lại khớp nội dung + version thì không được gọi POST lần 2")
            self.assertEqual(row3["state"], "reconciled")

    def test_02_backoff_and_dead_letter_queue_with_audit(self):
        with closing(sqlite3.connect(":memory:")) as con:
            tr = om_offline_sync.FakeOMTransport()
            worker, orders = self._setup_worker(con, tr, base_backoff_ms=1000, max_retries=2)
            tr.offline = True
            q = worker.enqueue_ew_result(
                monitor_id="EW01_orders_sla",
                root_incident_key="REL-DLQ",
                priority="P2",
                period="2026-12-22",
                ew_status="FAIL",
                timestamp_ms=1800002000000,
                aggregates={"observed": 88.0, "threshold": 45.0},
                downstream_impacts=[],
            )
            # Lần 1 tại t=1000 -> failed_retryable, next_retry_at_ms = 2000
            r1 = worker.flush_outbox(now_ms=1000)
            self.assertEqual(r1["retryable"], 1)
            # Chưa hết backoff (t=1500 < 2000) -> không thử lại sớm
            r_early = worker.flush_outbox(now_ms=1500)
            self.assertEqual(r_early["retryable"], 0)
            self.assertEqual(r_early["dead_lettered"], 0)
            # Quá backoff (t=2500) -> đạt giới hạn max_retries=2 -> chuyển dead_letter + ghi bảng audit DLQ
            r2 = worker.flush_outbox(now_ms=2500)
            self.assertEqual(r2["dead_lettered"], 1)
            row = con.execute("SELECT state FROM om_outbox WHERE id=?", (q["outbox_id"],)).fetchone()
            self.assertEqual(row["state"], "dead_letter")
            dlq = con.execute("SELECT * FROM om_dead_letter_queue WHERE outbox_id=?", (q["outbox_id"],)).fetchone()
            self.assertIsNotNone(dlq)
            self.assertIn("offline", dlq["reason"].lower())

    def test_03_sqlite_on_disk_restart_batching_and_concurrent_workers(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "outbox_hardening.db"
            tr = om_offline_sync.FakeOMTransport()

            # Phiên 1: enqueue 5 sự kiện khi offline, rồi đóng kết nối hoàn toàn (mô phỏng khởi động lại)
            with closing(sqlite3.connect(str(db_path))) as con1:
                worker1, orders = self._setup_worker(con1, tr, base_backoff_ms=0)
                tr.offline = True
                for i in range(5):
                    worker1.enqueue_ew_result(
                        monitor_id="EW01_orders_sla",
                        root_incident_key=f"DISK-{i}",
                        priority="P1",
                        period="2026-12-22",
                        ew_status="FAIL",
                        timestamp_ms=1800003000000 + i * 1000,
                        aggregates={"observed": 100.0 + i, "threshold": 45.0},
                        downstream_impacts=orders["downstream_impacts"],
                    )

            # Phiên 2 sau restart: mở lại DB trên đĩa, kiểm tra phân lô batch_size=2
            tr.offline = False
            with closing(sqlite3.connect(str(db_path))) as con2:
                w2 = om_offline_sync.OfflineIntegrationWorker(con2, tr, worker_id="w-batch")
                b1 = w2.flush_outbox(batch_size=2, now_ms=1800003100000)
                self.assertEqual(b1["sent"], 2, "Phải tôn trọng giới hạn batch_size=2")

            # Phiên 3: 2 worker chạy song song trên cùng SQLite trên đĩa cho 3 bản ghi còn lại -> tổng gửi đúng 3, 0 trùng
            results = []
            errors = []

            def run_worker(wid):
                try:
                    with closing(sqlite3.connect(str(db_path), timeout=10.0)) as c:
                        w = om_offline_sync.OfflineIntegrationWorker(c, tr, worker_id=wid)
                        results.append(w.flush_outbox(batch_size=10, now_ms=1800003200000))
                except Exception as exc:
                    errors.append(exc)

            t1 = threading.Thread(target=run_worker, args=("worker-A",))
            t2 = threading.Thread(target=run_worker, args=("worker-B",))
            t1.start()
            t2.start()
            t1.join()
            t2.join()

            self.assertEqual(errors, [])
            self.assertEqual(sum(r["sent"] for r in results), 3)
            self.assertEqual(len(tr.incidents_by_root), 5)

    def test_04_migration_v2_and_data_preserving_rollback_to_v1(self):
        with closing(sqlite3.connect(":memory:")) as con:
            tr = om_offline_sync.FakeOMTransport()
            worker, orders = self._setup_worker(con, tr)
            worker.enqueue_ew_result(
                monitor_id="EW01_orders_sla",
                root_incident_key="MIG-01",
                priority="P1",
                period="2026-12-22",
                ew_status="FAIL",
                timestamp_ms=1800004000000,
                aggregates={"observed": 110.0, "threshold": 45.0},
                downstream_impacts=orders["downstream_impacts"],
            )
            # Rollback v2 -> v1 phải BẢO TOÀN bản ghi trong om_outbox và om_id_map
            om_offline_sync.rollback_hardening_v2(con)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM om_outbox").fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM om_id_map").fetchone()[0], 1)
            # Nâng cấp lại v2 vẫn giữ nguyên dữ liệu
            om_offline_sync.migrate_up(con)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM om_outbox").fetchone()[0], 1)

    def test_05_worker_crash_mid_flight_recovers_after_lease_expiry(self):
        with closing(sqlite3.connect(":memory:")) as con:
            tr = om_offline_sync.FakeOMTransport()
            worker_a, orders = self._setup_worker(con, tr, worker_id="worker-crash", lease_ms=5000)
            q = worker_a.enqueue_ew_result(
                monitor_id="EW01_orders_sla",
                root_incident_key="CRASH-01",
                priority="P1",
                period="2026-12-22",
                ew_status="FAIL",
                timestamp_ms=1800005000000,
                aggregates={"observed": 120.0, "threshold": 45.0},
                downstream_impacts=orders["downstream_impacts"],
            )
            # Worker A nhận lô rồi dừng đột ngột giữa chừng (chưa kịp gọi transport hay cập nhật kết quả)
            claimed = worker_a._claim_batch(batch_size=1, now_ms=10000)
            self.assertEqual(len(claimed), 1)
            row = con.execute("SELECT state, claimed_by FROM om_outbox WHERE id=?", (q["outbox_id"],)).fetchone()
            self.assertEqual(row["state"], "in_progress")
            self.assertEqual(row["claimed_by"], "worker-crash")

            # Trước khi hết lease (t=12000) -> worker B không tranh chấp
            worker_b = om_offline_sync.OfflineIntegrationWorker(con, tr, worker_id="worker-recovery", lease_ms=5000)
            early = worker_b.flush_outbox(now_ms=12000)
            self.assertEqual(early["sent"], 0)

            # Sau khi hết lease (t=16000) -> worker B thu hồi và đẩy thành công, không mất sự kiện P1
            recovered = worker_b.flush_outbox(now_ms=16000)
            self.assertEqual(recovered["sent"], 1)
            self.assertIsNotNone(tr.get_incident("CRASH-01"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
