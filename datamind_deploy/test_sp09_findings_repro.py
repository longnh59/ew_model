"""SP-09 Phase 0 — Tái hiện và kiểm thử hồi quy cho 3 phát hiện độc lập F-81, F-82, F-83.

- F-81 (CRITICAL): Đường khởi động PostgreSQL không được gọi SQLite executescript hay mở Outbox SQLite;
  mọi SQL/placeholder/transaction/row-mapping/outbox/config phải đi qua OperationalStore dùng %s.
- F-82 (HIGH): max_retries=3 chỉ cho phép tối đa 1 lần thử ban đầu + 3 lần retry = 4 lần gọi collector
  (không bao giờ gọi 6 lần), chuyển sang RETRY_EXHAUSTED, giới hạn backoff, cảnh báo vận hành & hỗ trợ phục hồi có kiểm soát.
- F-83 (HIGH): verify_fencing_token phải trả False khi lease hết hạn (kiểm tra expires_at, worker_id, fencing_token),
  và xác nhận quyền ghi + ghi kết quả phải nguyên tử (chống worker chậm ghi đè sau khi hết hạn hoặc bị worker B tiếp quản).
"""
from __future__ import annotations

from sp12b_test_fixtures import warm_history

from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT / "dq_ew"), str(ROOT / "datamind_deploy"), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import delivery_reliability as dr
import om_spm05_service as svc_mod
import sp08_runtime_core as sp08_core

TZ_VN = timezone(timedelta(hours=7))


def _seed_day_table(db_path: Path, observed_for: str, null_cnt: int = 80, total: int = 1000) -> None:
    with closing(sqlite3.connect(str(db_path))) as con:
        con.execute(
            """CREATE TABLE IF NOT EXISTS txn_daily (
                tx_id TEXT PRIMARY KEY,
                observed_for TEXT NOT NULL,
                so_dinh_danh TEXT,
                updated_at TEXT NOT NULL
            )"""
        )
        con.execute("DELETE FROM txn_daily WHERE observed_for=?", (observed_for,))
        ts = f"{observed_for}T06:00:00+07:00"
        rows = [(f"T-{observed_for}-{i}", observed_for, None if i < null_cnt else f"V{i}", ts) for i in range(total)]
        con.executemany("INSERT INTO txn_daily VALUES(?,?,?,?)", rows)
        con.commit()


class _StrictMockPGCursor:
    """Cursor giả lập DB-API 2.0 của PostgreSQL:
    - TỪ CHỐI mọi placeholder '?' kiểu SQLite.
    - TỪ CHỐI mọi cú pháp SQLite-only (AUTOINCREMENT, PRAGMA, executescript).
    - Thực thi thật trên engine SQLite ẩn bên dưới sau khi biên dịch %s -> ? để xác minh SQL, transaction & dữ liệu thật.
    - Trả tuple chuẩn DB-API 2.0 kèm .description (không phải sqlite3.Row).
    """

    def __init__(self, pg_conn: "_StrictMockPGConnection") -> None:
        self._pg_conn = pg_conn
        self._cur = pg_conn._backing.cursor()
        self.description = None
        self.rowcount = -1

    def execute(self, sql: str, params=None):
        s = str(sql or "").strip()
        if not s:
            return self
        self._pg_conn.executed_sql.append(s)
        stripped_literals = re.sub(r"'[^']*'", "''", s)
        if "?" in stripped_literals:
            raise ValueError(f"F-81 VIOLATION: PostgreSQL nhận placeholder SQLite '?' trong SQL: {s[:160]}")
        if "AUTOINCREMENT" in stripped_literals.upper():
            raise ValueError(f"F-81 VIOLATION: PostgreSQL nhận cú pháp SQLite AUTOINCREMENT: {s[:160]}")
        if stripped_literals.upper().startswith("PRAGMA"):
            raise ValueError(f"F-81 VIOLATION: PostgreSQL nhận lệnh SQLite PRAGMA: {s[:160]}")

        translated = re.sub(r"\b(?:BIG)?SERIAL\s+PRIMARY\s+KEY\b", "INTEGER PRIMARY KEY AUTOINCREMENT", s, flags=re.IGNORECASE)
        translated = re.sub(r"\bFOR\s+UPDATE\b", "", translated, flags=re.IGNORECASE)
        translated = translated.replace("%s", "?")
        if params is None:
            self._cur.execute(translated)
        else:
            self._cur.execute(translated, tuple(params))
        self.description = self._cur.description
        self.rowcount = self._cur.rowcount
        return self

    def fetchone(self):
        row = self._cur.fetchone()
        return tuple(row) if row is not None else None

    def fetchall(self):
        return [tuple(r) for r in self._cur.fetchall()]

    def close(self):
        self._cur.close()


class _StrictMockPGConnection:
    """Kết nối giả lập psycopg/psycopg2 nghiêm ngặt: KHÔNG có .executescript(), KHÔNG có .execute()."""

    def __init__(self) -> None:
        self._backing = sqlite3.connect(":memory:", check_same_thread=False)
        self.executed_sql: list[str] = []
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def cursor(self) -> _StrictMockPGCursor:
        return _StrictMockPGCursor(self)

    def commit(self) -> None:
        self.commits += 1
        self._backing.commit()

    def rollback(self) -> None:
        self.rollbacks += 1
        self._backing.rollback()

    def close(self) -> None:
        self.closed = True
        self._backing.close()


class TestSP09FindingsF81ToF83(unittest.TestCase):
    def test_f81_postgresql_startup_config_scheduler_outbox_never_uses_sqlite_api(self):
        """F-81 (CRITICAL): Khởi động SPM05OperatorService với PostgresOperationalStore KHÔNG được gọi
        SQLite executescript, KHÔNG mở SQLite cho Outbox, và mọi SQL đều dùng placeholder %s chuẩn PG."""
        mock_pg_con = _StrictMockPGConnection()
        pg_store = sp08_core.PostgresOperationalStore(
            "postgresql://ew_user@pg.internal:5432/ew_ops",
            connection_factory=lambda _dsn: mock_pg_con,
        )
        self.assertEqual(pg_store.backend_type, "postgresql")

        with mock.patch("sqlite3.connect", side_effect=AssertionError("F-81 VIOLATION: Không được gọi sqlite3.connect trên đường PostgreSQL!")):
            svc = svc_mod.SPM05OperatorService(
                db_path=":memory:",
                production_mode=True,
                storage_backend=pg_store,
                worker_id="pg-worker-1",
            )
            try:
                # 1. Không đánh dấu LIVE PG VERIFIED khi chỉ chạy qua mock/chưa kiểm chứng server thật
                self.assertIn("UNVERIFIED", pg_store.verification_status)

                # 2. Configuration Center đọc/ghi bình thường trên PG store (không gọi executescript)
                sec = svc.config_store.get_section("scheduler_and_maintenance")
                self.assertEqual(sec["section"], "scheduler_and_maintenance")
                upd = svc.config_store.update_section(
                    "scheduler_and_maintenance",
                    {**sec["value"], "max_retries": 3},
                    actor_id="usr_admin",
                    reason="F-81 PG config update",
                )
                self.assertEqual(upd["version"], 2)

                # 3. Outbox phải dùng chung PostgresOperationalStore (không mở sqlite3)
                self.assertEqual(getattr(svc.outbox, "backend_type", "sqlite"), "postgresql")
                deliv = svc.outbox.enqueue(
                    idempotency_key="f81-pg-outbox-1",
                    incident_id="INC-PG-1",
                    priority="P1",
                    primary_channel="oncall_chat",
                    fallback_channel="email",
                    recipient="team_banking",
                    message="Kiểm thử outbox PostgreSQL (aggregate_only)",
                )
                self.assertEqual(deliv["state"], dr.DeliveryState.QUEUED)
                got = svc.outbox.get(deliv["delivery_id"])
                self.assertEqual(got["incident_id"], "INC-PG-1")

                # 4. Distributed Lease & Heartbeat hoạt động trên PG store
                hb = svc.scheduler.lease_mgr.record_worker_heartbeat("pg-worker-1", role="scheduler", status="ALIVE")
                self.assertEqual(hb["worker_id"], "pg-worker-1")
                lease = svc.scheduler.lease_mgr.acquire_monitor_lease("MON-PG-1", "2026-12-22", worker_id="pg-worker-1", lease_ttl_s=60)
                self.assertTrue(lease["acquired"])
                self.assertTrue(svc.scheduler.lease_mgr.verify_fencing_token(lease["lease_key"], worker_id="pg-worker-1", fencing_token=lease["fencing_token"]))

                # 5. Đã thực thi SQL chuẩn PostgreSQL qua mock connection
                self.assertGreater(len(mock_pg_con.executed_sql), 15)
            finally:
                svc.close()

    def test_f82_max_retries_3_caps_collector_at_4_calls_and_transitions_retry_exhausted(self):
        """F-82 (HIGH): max_retries=3 -> tối đa 1 initial attempt + 3 retries = 4 lần gọi collector (KHÔNG gọi 6 lần),
        chuyển sang RETRY_EXHAUSTED, giới hạn backoff, cảnh báo vận hành và phục hồi có kiểm soát."""
        clock = sp08_core.InjectableClock(datetime(2026, 12, 22, 7, 0, 0, tzinfo=TZ_VN))
        with tempfile.TemporaryDirectory(prefix="sp09_f82_") as td:
            src_f82 = Path(td) / "missing_src_f82.db"  # Chưa tồn tại -> UNAVAILABLE
            svc = svc_mod.SPM05OperatorService(db_path=str(Path(td) / "ws.db"), clock=clock)
            try:
                svc.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-F82", "name": "F82 SQLite", "db_type": "sqlite",
                    "path": str(src_f82), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
                })
                svc.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-F82", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                    "name_vi": "F82 Retry Cap Monitor", "column_name": "so_dinh_danh",
                    "conn_id": "CONN-F82", "table_name": "txn_daily", "metric": "null_rate",
                    "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })
                sec = svc.config_store.get_section("scheduler_and_maintenance")["value"]
                svc.config_store.update_section(
                    "scheduler_and_maintenance",
                    {**sec, "max_retries": 3, "retry_backoff_base_s": 30, "max_backoff_s": 90},
                    actor_id="usr_admin",
                    reason="F-82 test config",
                )

                collector_calls = 0
                orig_collect = svc.config_store.connector.collect_metric_readonly

                def _counting_collect(*args, **kwargs):
                    nonlocal collector_calls
                    collector_calls += 1
                    return orig_collect(*args, **kwargs)

                svc.config_store.connector.collect_metric_readonly = _counting_collect

                # Chạy 6 chu kỳ liên tiếp (mỗi lần đẩy đồng hồ vượt hẳn backoff)
                statuses = []
                for _ in range(6):
                    r = svc.scheduler.run_single_monitor(
                        "MON-F82",
                        trigger_type="scheduled",
                        observed_for="2026-12-21",
                        now_dt=clock.now(),
                    )
                    statuses.append(r["status"])
                    clock.advance(minutes=10)

                # BẮT BUỘC: max_retries=3 => 1 initial + 3 retries = ĐÚNG 4 lần gọi collector!
                self.assertEqual(collector_calls, 4, f"F-82 VIOLATION: max_retries=3 chỉ được gọi collector 4 lần (1+3), thực tế gọi {collector_calls} lần! statuses={statuses}")
                self.assertEqual(statuses[:3], ["UNAVAILABLE", "UNAVAILABLE", "UNAVAILABLE"])
                self.assertEqual(statuses[3], "RETRY_EXHAUSTED")
                self.assertEqual(statuses[4], "RETRY_EXHAUSTED")
                self.assertEqual(statuses[5], "RETRY_EXHAUSTED")

                # Kiểm tra cảnh báo vận hành khi RETRY_EXHAUSTED
                aud = svc.con.execute("SELECT action FROM spm05_audit WHERE action='scheduler_retry_exhausted'").fetchall()
                self.assertGreaterEqual(len(aud), 1, "Phải ghi nhận cảnh báo vận hành khi RETRY_EXHAUSTED")

                # Phục hồi nguồn và thực hiện phục hồi có kiểm soát (reset_retry_state) -> đánh giá thành công
                warm_history(svc, "MON-F82", "2026-12-21", lambda d,k,n: _seed_day_table(src_f82,d,k,n))
                _seed_day_table(src_f82, "2026-12-21", null_cnt=80)
                svc.scheduler.reset_retry_state("MON-F82", "2026-12-21", actor_id="usr_ops_core", reason="Nguồn đã phục hồi sau bảo trì")
                r_rec = svc.scheduler.run_single_monitor("MON-F82", trigger_type="scheduled", observed_for="2026-12-21", now_dt=clock.now())
                self.assertEqual(r_rec["status"], "ALERT_FAIL")
            finally:
                svc.close()

    def test_f83_expired_lease_fails_verify_fencing_token_and_blocks_atomic_late_write(self):
        """F-83 (HIGH): verify_fencing_token PHẢI trả False khi lease hết hạn (dù chưa có worker khác chiếm);
        worker chạy chậm bị từ chối ghi nguyên tử cả khi hết hạn lẫn khi Worker B đã tiếp quản."""
        clock = sp08_core.InjectableClock(datetime(2026, 12, 22, 8, 0, 0, tzinfo=TZ_VN))
        with tempfile.TemporaryDirectory(prefix="sp09_f83_") as td:
            db_path = str(Path(td) / "shared_f83.db")
            src_f83 = Path(td) / "src_f83.db"
            _seed_day_table(src_f83, "2026-12-21", null_cnt=10)
            svc_a = svc_mod.SPM05OperatorService(db_path=db_path, clock=clock, worker_id="worker-A")
            svc_b = svc_mod.SPM05OperatorService(db_path=db_path, clock=clock, worker_id="worker-B")
            try:
                svc_a.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-F83", "name": "F83 SQLite", "db_type": "sqlite",
                    "path": str(src_f83), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
                })
                svc_a.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-F83", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                    "name_vi": "F83 Lease Monitor", "column_name": "so_dinh_danh",
                    "conn_id": "CONN-F83", "table_name": "txn_daily", "metric": "null_rate",
                    "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })
                # 1. Worker A lấy lease TTL=30s
                warm_history(svc_a, "MON-F83", "2026-12-21", lambda d,k,n: _seed_day_table(src_f83,d,k,n))
                lease_a = svc_a.scheduler.lease_mgr.acquire_monitor_lease("MON-F83", "2026-12-21", worker_id="worker-A", lease_ttl_s=30, now_dt=clock.now())
                self.assertTrue(lease_a["acquired"])
                tok_a = lease_a["fencing_token"]
                lkey = lease_a["lease_key"]

                # Còn hạn (T+10s) -> True
                clock.advance(seconds=10)
                self.assertTrue(svc_a.scheduler.lease_mgr.verify_fencing_token(lkey, worker_id="worker-A", fencing_token=tok_a))

                # 2. Hết hạn (T+45s), CHƯA có Worker B tiếp quản -> BẮT BUỘC trả False (F-83)!
                clock.advance(seconds=35)
                self.assertFalse(
                    svc_a.scheduler.lease_mgr.verify_fencing_token(lkey, worker_id="worker-A", fencing_token=tok_a),
                    "F-83 VIOLATION: verify_fencing_token trả True dù lease đã hết hạn!",
                )

                # 3. Worker A chạy chậm (collector tốn 35s > lease_ttl_s=20s) + Worker B tiếp quản -> Worker A bị từ chối ghi nguyên tử
                sec = svc_a.config_store.get_section("scheduler_and_maintenance")["value"]
                svc_a.config_store.update_section("scheduler_and_maintenance", {**sec, "lease_ttl_s": 20}, actor_id="usr_admin", reason="F-83 short lease")
                svc_a.scheduler.lease_mgr.release_lease(lkey, worker_id="worker-A", fencing_token=tok_a)

                orig_collect = svc_a.config_store.connector.collect_metric_readonly

                def _slow_collect_and_takeover(*args, **kwargs):
                    res = orig_collect(*args, **kwargs)
                    clock.advance(seconds=35)
                    b_res = svc_b.scheduler.run_single_monitor("MON-F83", trigger_type="scheduled", observed_for="2026-12-21", now_dt=clock.now(), worker_id="worker-B")
                    self.assertIn(b_res["status"], ("PASS", "ALERT_WARN", "ALERT_FAIL"))
                    return res

                svc_a.config_store.connector.collect_metric_readonly = _slow_collect_and_takeover
                a_res = svc_a.scheduler.run_single_monitor("MON-F83", trigger_type="scheduled", observed_for="2026-12-21", now_dt=clock.now(), worker_id="worker-A")
                self.assertEqual(a_res["status"], "LEASE_LOST_ABORTED")

                # Xác minh chỉ có 1 bản ghi terminal của Worker B (không bị Worker A ghi đè)
                runs = svc_b.con.execute(
                    "SELECT status, details_json FROM sp07_scheduler_run WHERE monitor_id='MON-F83' AND observed_for='2026-12-21' AND status IN ('PASS','ALERT_WARN','ALERT_FAIL')"
                ).fetchall()
                self.assertEqual(len(runs), 1)
                self.assertIn("worker-B", runs[0]["details_json"])
            finally:
                svc_a.close()
                svc_b.close()


if __name__ == "__main__":
    unittest.main()
