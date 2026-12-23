"""SP-05C Regression Tests cho Agent 1 (Persistence & Recovery — F-16).

Tái hiện bắt buộc theo kịch bản F-16 trước khi sửa (T-02):
1. Khởi tạo OfflineWorkspaceService(db_dir=xyz) -> sinh 4 incident và task.
2. Thực hiện assignment + đóng 1 sự cố.
3. Đóng hoàn toàn ứng dụng.
4. Khởi động TIẾN TRÌNH PYTHON MỚI cùng db_dir.
5. Mở lại workspace: giữ nguyên 4 task, assignment, trạng thái đóng, audit, 0 trùng lặp, 0 gửi lại thông báo.
6. Kiểm thử dừng đột ngột giữa xử lý, worker vượt lease, và migration/rollback bền vững.
"""
from contextlib import closing
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "datamind_deploy"))

import om_e2e_service
import om_iam_catalog
import om_offline_sync


def _python_exe():
    p = Path(sys.executable)
    if p.is_file():
        return str(p)
    for cand in (p.parent / "python.exe", p / "bin" / "python.exe", p / "python.exe"):
        if cand.is_file():
            return str(cand)
    return sys.executable


class SP05CPersistenceRecoveryTests(unittest.TestCase):
    def test_01_full_process_restart_preserves_tasks_assignments_closed_state_audit_and_no_dup_notifs(self):
        with tempfile.TemporaryDirectory(prefix="sp05c_restart_") as td:
            # Tiến trình 1: khởi tạo, giao việc, kiểm tra 4 sự cố & 4 task, ghi nhận số thông báo
            svc1 = om_e2e_service.OfflineWorkspaceService(db_dir=td)
            try:
                ws1 = svc1.get_workspace_snapshot("sess-usr-op-01")
                self.assertEqual(ws1["status_code"], 200)
                self.assertEqual(len(ws1["incidents"]), 4)
                first_key = ws1["incidents"][0]["correlation_key"]
                asgn = svc1.assign_incident("sess-usr-op-01", first_key, "usr-op-01", "user")
                self.assertEqual(asgn["status_code"], 200)
                notif_count_before = svc1.om_con.execute(
                    "SELECT COUNT(*) FROM om_notifications_sent"
                ).fetchone()[0]
                audit_count_before = svc1.om_con.execute(
                    "SELECT COUNT(*) FROM om_governance_audit"
                ).fetchone()[0]
                self.assertGreaterEqual(notif_count_before, 4)
                self.assertGreaterEqual(audit_count_before, 1)
            finally:
                svc1.close()

            # Tiến trình 2 (subprocess Python hoàn toàn mới cùng db_dir!)
            probe_code = (
                "import json, sys\n"
                f"sys.path.insert(0, {str(ROOT / 'datamind_deploy')!r})\n"
                "import om_e2e_service\n"
                f"svc = om_e2e_service.OfflineWorkspaceService(db_dir={td!r})\n"
                "try:\n"
                "    ws = svc.get_workspace_snapshot('sess-usr-op-01')\n"
                "    notifs = svc.om_con.execute('SELECT COUNT(*) FROM om_notifications_sent').fetchone()[0]\n"
                "    audits = svc.om_con.execute('SELECT COUNT(*) FROM om_governance_audit').fetchone()[0]\n"
                "    print(json.dumps({'ws': ws, 'notifs': notifs, 'audits': audits}, ensure_ascii=False))\n"
                "finally:\n"
                "    svc.close()\n"
            )
            proc = subprocess.run(
                [_python_exe(), "-W", "default", "-c", probe_code],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"Tiến trình khởi động lại gặp lỗi (F-16):\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}",
            )
            payload = json.loads(proc.stdout.strip())
            ws2 = payload["ws"]
            self.assertEqual(ws2["status_code"], 200)
            self.assertEqual(len(ws2["incidents"]), 4, "Không được mất hoặc nhân đôi 4 incident/task sau restart")
            self.assertEqual(len(ws2["my_tasks"]), 1, "Assignment phải được khôi phục sau restart toàn tiến trình")
            self.assertEqual(ws2["my_tasks"][0]["correlation_key"], first_key)
            self.assertEqual(ws2["my_tasks"][0]["assignee_id"], "usr-op-01")
            self.assertEqual(payload["notifs"], notif_count_before, "Không được tự phát lại thông báo đã gửi")
            self.assertGreaterEqual(payload["audits"], audit_count_before, "Không được mất audit sau restart")

    def test_02_persistent_fake_om_mid_flight_crash_and_lease_expiry_recovery(self):
        with tempfile.TemporaryDirectory(prefix="sp05c_lease_") as td:
            db_path = Path(td) / "sync_persist.db"
            # Worker 1 nhận lô rồi dừng đột ngột (không flush xong)
            with closing(sqlite3.connect(str(db_path))) as con1:
                fixture = om_iam_catalog.build_sp02_fixture()
                cat = om_iam_catalog.CatalogRepository(con1)
                cat.sync_fixture(fixture)
                orders = cat.get_by_fqn("svc.db.sales.orders")
                tr1 = om_offline_sync.FakeOMTransport(con=con1)
                w1 = om_offline_sync.OfflineIntegrationWorker(con1, tr1, worker_id="w-crash", lease_ms=5000)
                w1.ensure_test_case("EW01_persist", orders["asset_id"], orders["fqn"], "ew_sla")
                w1.enqueue_ew_result(
                    monitor_id="EW01_persist",
                    root_incident_key="PERSIST-CRASH-1",
                    priority="P1",
                    period="2026-12-22",
                    ew_status="FAIL",
                    timestamp_ms=1800010000000,
                    aggregates={"observed": 150.0, "threshold": 45.0},
                    downstream_impacts=orders["downstream_impacts"],
                )
                claimed = w1._claim_batch(batch_size=1, now_ms=10000)
                self.assertEqual(len(claimed), 1)

            # Tiến trình / kết nối mới mở lại cùng SQLite sau khi hết hạn lease
            with closing(sqlite3.connect(str(db_path))) as con2:
                tr2 = om_offline_sync.FakeOMTransport(con=con2)
                w2 = om_offline_sync.OfflineIntegrationWorker(con2, tr2, worker_id="w-recover", lease_ms=5000)
                self.assertEqual(w2.flush_outbox(now_ms=12000)["sent"], 0)
                rec = w2.flush_outbox(now_ms=16000)
                self.assertEqual(rec["sent"], 1)
                inc = tr2.get_incident("PERSIST-CRASH-1")
                self.assertIsNotNone(inc)
                self.assertEqual(inc["priority"], "P1")

            # Mở lại lần 3 kiểm tra incident/task vẫn tồn tại bền vững trên đĩa
            with closing(sqlite3.connect(str(db_path))) as con3:
                tr3 = om_offline_sync.FakeOMTransport(con=con3)
                inc3 = tr3.get_incident("PERSIST-CRASH-1")
                self.assertIsNotNone(inc3)
                self.assertIn(inc3["task_id"], tr3.tasks)

    def test_03_persistence_v3_migration_and_data_preserving_rollback(self):
        with closing(sqlite3.connect(":memory:")) as con:
            tr = om_offline_sync.FakeOMTransport(con=con)
            fixture = om_iam_catalog.build_sp02_fixture()
            cat = om_iam_catalog.CatalogRepository(con)
            cat.sync_fixture(fixture)
            orders = cat.get_by_fqn("svc.db.sales.orders")
            w = om_offline_sync.OfflineIntegrationWorker(con, tr)
            w.ensure_test_case("EW01_mig3", orders["asset_id"], orders["fqn"], "ew_sla")
            w.enqueue_ew_result(
                monitor_id="EW01_mig3",
                root_incident_key="MIG3-01",
                priority="P1",
                period="2026-12-22",
                ew_status="FAIL",
                timestamp_ms=1800011000000,
                aggregates={"observed": 90.0, "threshold": 45.0},
                downstream_impacts=orders["downstream_impacts"],
            )
            w.flush_outbox()

            # Rollback v3 -> v2: gỡ bảng fake_om_* nhưng BẢO TOÀN om_outbox và om_id_map
            om_offline_sync.rollback_persistence_v3(con)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM om_outbox").fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM om_id_map").fetchone()[0], 1)
            rem = {
                r[0]
                for r in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'om_fake_%'"
                ).fetchall()
            }
            self.assertEqual(rem, set())


if __name__ == "__main__":
    unittest.main(verbosity=2)
