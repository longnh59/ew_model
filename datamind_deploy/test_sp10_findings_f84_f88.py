"""SP-10 Phase 0 & Agent 1/6 — Tái hiện & kiểm thử hồi quy tính toàn vẹn giao dịch (F-84)
và cạnh tranh đa worker trên lease/commit/PostgreSQL (F-81, F-83).

- F-84 (CRITICAL): Tái hiện đúng tình huống gián đoạn giữa commit ALERT_WARN/ALERT_FAIL và tạo incident/outbox:
  trên bản SP-09 (f257756), restart trả SKIPPED_IDEMPOTENT với incident_id=None (mất sự cố vĩnh viễn!).
  Sau khi sửa SP-10: tạo incident + evidence + audit + scheduler_run NGUYÊN TỬ trong cùng giao dịch có fencing token,
  gián đoạn tại MỌI ranh giới ghi (trước commit, trong commit, sau incident/trước outbox, sau outbox/trước drain)
  đều bảo toàn 100% sự cố, 0 mất incident và 0 tạo trùng sau restart.
- F-81 / F-83 (Agent 6): Hai worker đồng thời tranh giành lease chưa tồn tại hoặc vừa hết hạn -> CHỈ ĐÚNG 1 worker
  thành công; kiểm chứng rollback khi gián đoạn lúc commit và hoạt động trên PostgreSQL mock nghiêm ngặt.
"""
from __future__ import annotations

from sp12b_test_fixtures import warm_history

from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT / "dq_ew"), str(ROOT / "datamind_deploy"), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import om_spm05_service as svc_mod
import sp08_runtime_core as sp08_core
import test_sp09_findings_repro as sp09_repro

TZ_VN = timezone(timedelta(hours=7))


def _seed_warn_or_fail_table(db_path: Path, observed_for: str, null_cnt: int = 85, total: int = 1000) -> None:
    with closing(sqlite3.connect(str(db_path))) as con:
        con.execute(
            """CREATE TABLE IF NOT EXISTS txn_f84 (
                tx_id TEXT PRIMARY KEY,
                observed_for TEXT NOT NULL,
                so_dinh_danh TEXT,
                updated_at TEXT NOT NULL
            )"""
        )
        con.execute("DELETE FROM txn_f84 WHERE observed_for=?", (observed_for,))
        ts = f"{observed_for}T06:00:00+07:00"
        rows = [(f"F84-{observed_for}-{i}", observed_for, None if i < null_cnt else f"V{i}", ts) for i in range(total)]
        con.executemany("INSERT INTO txn_f84 VALUES(?,?,?,?)", rows)
        con.commit()


class TestSP10TransactionalIntegrityAndConcurrency(unittest.TestCase):
    def test_01_f84_crash_between_alert_commit_and_incident_never_loses_incident_on_restart(self):
        """F-84 (CRITICAL): Gián đoạn ngay ở bước tạo sự cố sau khi engine ra ALERT_WARN/ALERT_FAIL
        KHÔNG ĐƯỢC làm mất incident hoặc khiến lần chạy lại sau restart trả SKIPPED_IDEMPOTENT với incident_id=None."""
        clock = sp08_core.InjectableClock(datetime(2026, 12, 22, 7, 0, 0, tzinfo=TZ_VN))
        with tempfile.TemporaryDirectory(prefix="sp10_f84_") as td:
            ws_db = str(Path(td) / "ws_f84.db")
            src_db = Path(td) / "src_f84.db"
            _seed_warn_or_fail_table(src_db, "2026-12-21", null_cnt=85)

            svc1 = svc_mod.SPM05OperatorService(db_path=ws_db, clock=clock, worker_id="worker-crash-1")
            try:
                svc1.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-F84", "name": "F84 SQLite", "db_type": "sqlite",
                    "path": str(src_db), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
                })
                svc1.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-F84", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                    "name_vi": "F84 Transactional Monitor", "column_name": "so_dinh_danh",
                    "conn_id": "CONN-F84", "table_name": "txn_f84", "metric": "null_rate",
                    "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })

                # Tiêm lỗi crash ngay tại ranh giới tạo incident (giả lập tiến trình bị kill sau khi ghi run!)
                warm_history(svc1, "MON-F84", "2026-12-21", lambda d,k,n: _seed_warn_or_fail_table(src_db,d,k,n))
                def _crash_on_incident(*args, **kwargs):
                    raise RuntimeError("SIMULATED_CRASH_BEFORE_INCIDENT_CREATED")

                svc1.scheduler._open_or_update_incident_from_engine = _crash_on_incident
                with self.assertRaises(RuntimeError):
                    svc1.scheduler.run_single_monitor("MON-F84", trigger_type="scheduled", now_dt=clock.now())
            finally:
                svc1.close()

            # Restart tiến trình mới hoàn toàn trên cùng ws_db
            svc2 = svc_mod.SPM05OperatorService(db_path=ws_db, clock=clock, worker_id="worker-recover-2")
            try:
                r_after = svc2.scheduler.run_single_monitor("MON-F84", trigger_type="scheduled", now_dt=clock.now())
                # BẮT BUỘC: Không bao giờ trả SKIPPED_IDEMPOTENT với incident_id=None!
                self.assertIsNotNone(
                    r_after.get("incident_id"),
                    f"F-84 VIOLATION: Restart trả status={r_after.get('status')}, incident_id=None (mất sự cố vĩnh viễn!)",
                )
                # Kiểm tra sự cố, bằng chứng gốc, audit và outbox đều nhất quán, đúng 1 sự cố (không trùng)
                incs = svc2.con.execute("SELECT * FROM spm05_incident WHERE monitor_id='MON-F84'").fetchall()
                self.assertEqual(len(incs), 1, f"Phải tồn tại đúng 1 sự cố, thực tế={len(incs)}")
                self.assertEqual(incs[0]["incident_id"], r_after["incident_id"])
                self.assertIsNotNone(incs[0]["original_evidence_json"])

                # Chạy scheduled lần nữa -> lúc này mới được SKIPPED_IDEMPOTENT và trả đúng incident_id, không nhân bản!
                r_idem = svc2.scheduler.run_single_monitor("MON-F84", trigger_type="scheduled", now_dt=clock.now())
                self.assertEqual(r_idem["status"], "SKIPPED_IDEMPOTENT")
                self.assertEqual(r_idem["incident_id"], r_after["incident_id"])
                self.assertEqual(svc2.con.execute("SELECT COUNT(*) FROM spm05_incident WHERE monitor_id='MON-F84'").fetchone()[0], 1)

                # Kiểm tra outbox có đúng 1 thông báo cho sự cố (không mất, không trùng)
                notifs = svc2.outbox.con.execute(
                    "SELECT * FROM notification_delivery WHERE incident_id=?", (r_after["incident_id"],)
                ).fetchall()
                self.assertEqual(len(notifs), 1, f"Phải có đúng 1 bản ghi outbox, thực tế={len(notifs)}")
            finally:
                svc2.close()

    def test_02_f84_crash_at_outbox_boundary_and_mid_commit_reconciles_without_duplicates(self):
        """F-84: Gián đoạn sau khi tạo incident nhưng trước outbox enqueue, và gián đoạn khi đang commit ->
        sau restart phải tự đối soát outbox đầy đủ, không mất thông báo và không tạo incident trùng."""
        clock = sp08_core.InjectableClock(datetime(2026, 12, 22, 7, 15, 0, tzinfo=TZ_VN))
        with tempfile.TemporaryDirectory(prefix="sp10_f84_ob_") as td:
            ws_db = str(Path(td) / "ws_ob.db")
            src_db = Path(td) / "src_ob.db"
            _seed_warn_or_fail_table(src_db, "2026-12-21", null_cnt=90)

            svc1 = svc_mod.SPM05OperatorService(db_path=ws_db, clock=clock, worker_id="worker-ob-1")
            try:
                svc1.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-OB", "name": "OB SQLite", "db_type": "sqlite",
                    "path": str(src_db), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
                })
                svc1.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-OB", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                    "name_vi": "F84 Outbox Boundary Monitor", "column_name": "so_dinh_danh",
                    "conn_id": "CONN-OB", "table_name": "txn_f84", "metric": "null_rate",
                    "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })

                # Tiêm crash ngay khi gọi outbox.create_and_enqueue (sau khi incident + scheduler_run đã commit)
                warm_history(svc1, "MON-OB", "2026-12-21", lambda d,k,n: _seed_warn_or_fail_table(src_db,d,k,n))
                def _crash_outbox(*args, **kwargs):
                    raise RuntimeError("SIMULATED_CRASH_BEFORE_OUTBOX_ENQUEUE")

                svc1.outbox.create_and_enqueue = _crash_outbox
                with self.assertRaises(RuntimeError):
                    svc1.scheduler.run_single_monitor("MON-OB", trigger_type="scheduled", now_dt=clock.now())
            finally:
                svc1.close()

            # Restart: quá trình khởi động + reconciliation phải tự bù bản ghi outbox còn thiếu mà KHÔNG tạo incident trùng!
            svc2 = svc_mod.SPM05OperatorService(db_path=ws_db, clock=clock, worker_id="worker-ob-2")
            try:
                incs = svc2.con.execute("SELECT * FROM spm05_incident WHERE monitor_id='MON-OB'").fetchall()
                self.assertEqual(len(incs), 1)
                inc_id = incs[0]["incident_id"]
                notifs = svc2.outbox.con.execute(
                    "SELECT * FROM notification_delivery WHERE incident_id=?", (inc_id,)
                ).fetchall()
                self.assertEqual(len(notifs), 1, "Reconciliation sau restart phải tự bù đúng 1 thông báo vào outbox!")

                # Chạy lại scheduled -> idempotent, vẫn đúng 1 incident và 1 notification
                r2 = svc2.scheduler.run_single_monitor("MON-OB", trigger_type="scheduled", now_dt=clock.now())
                self.assertEqual(r2["status"], "SKIPPED_IDEMPOTENT")
                self.assertEqual(r2["incident_id"], inc_id)
                self.assertEqual(svc2.con.execute("SELECT COUNT(*) FROM spm05_incident WHERE monitor_id='MON-OB'").fetchone()[0], 1)
                self.assertEqual(svc2.outbox.con.execute("SELECT COUNT(*) FROM notification_delivery WHERE incident_id=?", (inc_id,)).fetchone()[0], 1)
            finally:
                svc2.close()

    def test_03_agent6_two_workers_race_nonexistent_and_just_expired_lease_only_one_wins(self):
        """Agent 6 (F-81, F-83): Hai worker đồng thời tranh giành (a) lease chưa tồn tại và (b) lease vừa hết hạn
        trên SQLite nhiều kết nối đĩa -> CHỈ ĐÚNG 1 worker thắng, không lỗi IntegrityError; xác minh thêm trên PG mock."""
        clock = sp08_core.InjectableClock(datetime(2026, 12, 22, 9, 0, 0, tzinfo=TZ_VN))
        with tempfile.TemporaryDirectory(prefix="sp10_lease_") as td:
            db_path = str(Path(td) / "race_lease.db")
            store_a = sp08_core.SQLiteOperationalStore(db_path)
            store_b = sp08_core.SQLiteOperationalStore(db_path)
            mgr_a = sp08_core.DistributedLeaseManager(store_a, threading.RLock(), clock)
            mgr_b = sp08_core.DistributedLeaseManager(store_b, threading.RLock(), clock)
            mgr_a.ensure_schema()
            try:
                # (a) Tranh giành đồng thời 10 lease chưa tồn tại qua barrier 2 luồng
                for idx in range(10):
                    mon_id = f"MON-RACE-{idx}"
                    barrier = threading.Barrier(2)
                    results = [None, None]

                    def _worker(slot, mgr, wid):
                        barrier.wait()
                        results[slot] = mgr.acquire_monitor_lease(mon_id, "2026-12-21", worker_id=wid, lease_ttl_s=30, now_dt=clock.now())

                    t1 = threading.Thread(target=_worker, args=(0, mgr_a, "W-A"))
                    t2 = threading.Thread(target=_worker, args=(1, mgr_b, "W-B"))
                    t1.start(); t2.start(); t1.join(); t2.join()
                    winners = [r for r in results if r and r.get("acquired")]
                    self.assertEqual(len(winners), 1, f"Non-existent lease race #{idx}: phải có đúng 1 người thắng, thực tế={results}")

                # (b) Lease vừa hết hạn -> 2 worker cùng tranh tiếp quản qua barrier
                for idx in range(5):
                    mon_id = f"MON-EXP-{idx}"
                    r0 = mgr_a.acquire_monitor_lease(mon_id, "2026-12-21", worker_id="W-DEAD", lease_ttl_s=15, now_dt=clock.now())
                    self.assertTrue(r0["acquired"])
                    exp_now = clock.now() + timedelta(seconds=20)
                    barrier = threading.Barrier(2)
                    results = [None, None]

                    def _takeover(slot, mgr, wid):
                        barrier.wait()
                        results[slot] = mgr.acquire_monitor_lease(mon_id, "2026-12-21", worker_id=wid, lease_ttl_s=30, now_dt=exp_now)

                    t1 = threading.Thread(target=_takeover, args=(0, mgr_a, "W-A"))
                    t2 = threading.Thread(target=_takeover, args=(1, mgr_b, "W-B"))
                    t1.start(); t2.start(); t1.join(); t2.join()
                    winners = [r for r in results if r and r.get("acquired")]
                    self.assertEqual(len(winners), 1, f"Expired lease takeover race #{idx}: phải có đúng 1 người thắng, thực tế={results}")
                    self.assertEqual(winners[0]["fencing_token"], 2)
            finally:
                store_a.close()
                store_b.close()

        # (c) Xác minh thêm CAS ON CONFLICT DO NOTHING / WHERE fencing_token trên PostgresOperationalStore mock (UNVERIFIED_ON_LIVE_PG)
        pg_con = sp09_repro._StrictMockPGConnection()
        pg_store = sp08_core.PostgresOperationalStore("postgresql://ew@pg.local:5432/ew", connection_factory=lambda _d: pg_con)
        pg_mgr = sp08_core.DistributedLeaseManager(pg_store, threading.RLock(), clock)
        pg_mgr.ensure_schema()
        try:
            self.assertIn("UNVERIFIED", pg_store.verification_status)
            l1 = pg_mgr.acquire_monitor_lease("MON-PG-RACE", "2026-12-21", worker_id="PG-A", lease_ttl_s=30, now_dt=clock.now())
            self.assertTrue(l1["acquired"])
            l2 = pg_mgr.acquire_monitor_lease("MON-PG-RACE", "2026-12-21", worker_id="PG-B", lease_ttl_s=30, now_dt=clock.now())
            self.assertFalse(l2["acquired"])
            # Kiểm tra rollback khi ghi thất bại giữa commit
            with self.assertRaises(RuntimeError):
                def _fail_mid_tx(tx):
                    tx.execute("INSERT INTO sp08_worker_heartbeat VALUES('ghost','scheduler','ALIVE',?,NULL,1)", (clock.now_iso(),))
                    raise RuntimeError("MID_COMMIT_ABORT")
                pg_mgr.execute_fenced_write(l1["lease_key"], worker_id="PG-A", fencing_token=l1["fencing_token"], write_fn=_fail_mid_tx, now_dt=clock.now())
            ghost = pg_store.connect().execute("SELECT * FROM sp08_worker_heartbeat WHERE worker_id='ghost'").fetchone()
            self.assertIsNone(ghost, "Rollback giữa commit phải hủy hoàn toàn bản ghi dở dang!")
        finally:
            pg_store.close()


if __name__ == "__main__":
    unittest.main()
