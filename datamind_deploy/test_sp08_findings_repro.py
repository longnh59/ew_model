"""SP-08 (Phase 0 & Regression): Tái hiện độc lập và xác minh khắc phục F-75..F-80.

Mỗi bài test đại diện cho hành vi ĐÚNG sau sửa:
- Trên baseline SP-07 (b92b87a): TẤT CẢ 6 test đều FAIL (bằng chứng tái hiện lỗi gốc).
- Sau khi triển khai SP-08: TẤT CẢ 6 test đều PASS với `-W default -W error::ResourceWarning`.
"""
from __future__ import annotations

from sp12b_test_fixtures import warm_history

from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import delivery_reliability as dr
import om_spm05_service as svc_mod
import sp06_data_collector as col_mod

TZ_VN = timezone(timedelta(hours=7))


def _seed_day_table(db_path: Path, observed_for: str, null_cnt: int, total: int = 1000) -> None:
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


class TestSP08FindingsF75ToF80(unittest.TestCase):
    """Regression suite cho đúng 6 phát hiện F-75..F-80."""

    def test_f75_no_fixed_2026_12_20_date_advances_across_business_days(self):
        """F-75 (CRITICAL): Chạy theo lịch ngày 21/12 rồi 22/12 phải đánh giá đúng kỳ tương ứng, không dính ngày cố định 2026-12-20 gây SKIPPED_IDEMPOTENT."""
        with tempfile.TemporaryDirectory(prefix="sp08_f75_") as td:
            src_db = Path(td) / "src.db"
            _seed_day_table(src_db, "2026-12-20", null_cnt=80)
            _seed_day_table(src_db, "2026-12-21", null_cnt=85)
            svc = svc_mod.SPM05OperatorService(db_path=str(Path(td) / "ws.db"), production_mode=False)
            try:
                svc.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-F75", "name": "F75 SQLite", "db_type": "sqlite",
                    "path": str(src_db), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
                })
                svc.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-F75", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                    "name_vi": "F75 Multi-day monitor", "column_name": "so_dinh_danh",
                    "conn_id": "CONN-F75", "table_name": "txn_daily", "metric": "null_rate",
                    "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })
                warm_history(svc, "MON-F75", "2026-12-20", lambda d,k,n: _seed_day_table(src_db,d,k,n))
                day1 = datetime(2026, 12, 21, 7, 0, tzinfo=TZ_VN)  # D-1 -> 2026-12-20
                day2 = datetime(2026, 12, 22, 7, 0, tzinfo=TZ_VN)  # D-1 -> 2026-12-21
                r1 = svc.scheduler.run_single_monitor("MON-F75", trigger_type="scheduled", now_dt=day1)
                r2 = svc.scheduler.run_single_monitor("MON-F75", trigger_type="scheduled", now_dt=day2)
                self.assertEqual(r1["status"], "ALERT_FAIL")
                self.assertNotEqual(r2["status"], "SKIPPED_IDEMPOTENT", "F-75: Ngày 22/12 không được bị SKIPPED_IDEMPOTENT do dính ngày cố định 2026-12-20!")
                self.assertEqual(r2["status"], "ALERT_FAIL")
            finally:
                svc.close()

    def test_f76_source_unavailable_does_not_permanently_block_recovery_evaluation(self):
        """F-76 (HIGH): Lần chạy trước gặp UNAVAILABLE không phải hoàn thành nghiệp vụ; khi nguồn phục hồi cùng kỳ phải tự đánh giá lại mà không cần force_rerun."""
        with tempfile.TemporaryDirectory(prefix="sp08_f76_") as td:
            src_db = Path(td) / "src_f76.db"
            svc = svc_mod.SPM05OperatorService(db_path=str(Path(td) / "ws.db"), production_mode=False)
            try:
                svc.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-F76", "name": "F76 SQLite", "db_type": "sqlite",
                    "path": str(src_db), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
                })
                svc.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-F76", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                    "name_vi": "F76 Recovery monitor", "column_name": "so_dinh_danh",
                    "conn_id": "CONN-F76", "table_name": "txn_daily", "metric": "null_rate",
                    "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })
                t1 = datetime(2026, 12, 21, 7, 0, tzinfo=TZ_VN)
                # Lần 1: tệp SQLite nguồn chưa tồn tại -> UNAVAILABLE (hoặc RETRY_PENDING)
                r1 = svc.scheduler.run_single_monitor("MON-F76", trigger_type="scheduled", now_dt=t1)
                self.assertIn(r1["status"], ("UNAVAILABLE", "RETRY_PENDING"))

                # Lần 2: nguồn phục hồi sau 5 phút (có lỗi NULL 9%) -> phải tự đánh giá lại & phát hiện FAIL!
                _seed_day_table(src_db, "2026-12-20", null_cnt=90)
                warm_history(svc, "MON-F76", "2026-12-20", lambda d,k,n: _seed_day_table(src_db,d,k,n))
                t2 = datetime(2026, 12, 21, 7, 5, tzinfo=TZ_VN)
                r2 = svc.scheduler.run_single_monitor("MON-F76", trigger_type="scheduled", now_dt=t2)
                self.assertNotEqual(r2["status"], "SKIPPED_IDEMPOTENT", "F-76: UNAVAILABLE không được chặn tự đánh giá lại khi nguồn phục hồi!")
                self.assertEqual(r2["status"], "ALERT_FAIL")
            finally:
                svc.close()

    def test_f77_production_mode_must_not_initialize_synthetic_source_db(self):
        """F-77 (HIGH): Chế độ production_mode=True tuyệt đối không được khởi tạo SyntheticSourceDB."""
        with tempfile.TemporaryDirectory(prefix="sp08_f77_") as td:
            svc = svc_mod.SPM05OperatorService(db_path=str(Path(td) / "prod.db"), production_mode=True, allow_local_sqlite_in_prod=True) if "allow_local_sqlite_in_prod" in svc_mod.SPM05OperatorService.__init__.__code__.co_varnames else svc_mod.SPM05OperatorService(db_path=str(Path(td) / "prod.db"), production_mode=True)
            try:
                self.assertIsNone(svc.source_db, "F-77: production_mode=True vẫn khởi tạo SyntheticSourceDB!")
                self.assertFalse((Path(td) / "sp06_source.db").exists(), "F-77: production_mode=True vẫn tạo tệp sp06_source.db trên đĩa!")
            finally:
                svc.close()

    def test_f78_production_mode_rejects_silent_sqlite_fallback_without_pg_store(self):
        """F-78 (HIGH): Chế độ production_mode=True phải dùng Storage Abstraction cho PostgreSQL, không được âm thầm fallback SQLite."""
        with tempfile.TemporaryDirectory(prefix="sp08_f78_") as td:
            # Khi production_mode=True mà không cung cấp PG store / không cấu hình DQ_PG_DSN -> phải raise lỗi cấu hình rõ ràng (fail-closed)
            with self.assertRaises((RuntimeError, ValueError)):
                svc = svc_mod.SPM05OperatorService(db_path=str(Path(td) / "prod.db"), production_mode=True)
                svc.close()

    def test_f79_production_mode_must_not_initialize_fake_delivery_transport(self):
        """F-79 (HIGH): Chế độ production_mode=True không được khởi tạo FakeDeliveryTransport."""
        with tempfile.TemporaryDirectory(prefix="sp08_f79_") as td:
            kwargs = {"db_path": str(Path(td) / "prod.db"), "production_mode": True}
            if "allow_local_sqlite_in_prod" in svc_mod.SPM05OperatorService.__init__.__code__.co_varnames:
                kwargs["allow_local_sqlite_in_prod"] = True
            svc = svc_mod.SPM05OperatorService(**kwargs)
            try:
                self.assertNotIsInstance(svc.transport, dr.FakeDeliveryTransport, "F-79: production_mode=True vẫn dùng FakeDeliveryTransport!")
            finally:
                svc.close()

    def test_f80_two_independent_workers_cannot_duplicate_same_monitor_period(self):
        """F-80 (HIGH): Hai worker ở hai instance/tiến trình độc lập cùng db trên đĩa phải dùng distributed lease trong DB, không chạy trùng cùng monitor."""
        with tempfile.TemporaryDirectory(prefix="sp08_f80_") as td:
            ws_db = Path(td) / "shared_ws.db"
            src_db = Path(td) / "shared_src.db"
            _seed_day_table(src_db, "2026-12-20", null_cnt=85)
            svc_a = svc_mod.SPM05OperatorService(db_path=str(ws_db), production_mode=False)
            svc_b = svc_mod.SPM05OperatorService(db_path=str(ws_db), production_mode=False)
            try:
                svc_a.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-F80", "name": "F80 SQLite", "db_type": "sqlite",
                    "path": str(src_db), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
                })
                svc_a.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-F80", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                    "name_vi": "F80 Multi-worker lease", "column_name": "so_dinh_danh",
                    "conn_id": "CONN-F80", "table_name": "txn_daily", "metric": "null_rate",
                    "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })
                # Giả lập worker A giữ lease trong DB cho MON-F80 (chưa giải phóng)
                self.assertTrue(hasattr(svc_a.scheduler, "acquire_monitor_lease"), "F-80: Scheduler chưa có distributed lease trong DB!")
                t_now = datetime(2026, 12, 21, 7, 0, tzinfo=TZ_VN)
                lease_a = svc_a.scheduler.acquire_monitor_lease("MON-F80", "2026-12-20", worker_id="worker-A", now_dt=t_now)
                self.assertTrue(lease_a["acquired"])
                # Worker B (tiến trình/instance khác cùng DB) phải bị từ chối lease!
                lease_b = svc_b.scheduler.acquire_monitor_lease("MON-F80", "2026-12-20", worker_id="worker-B", now_dt=t_now)
                self.assertFalse(lease_b["acquired"], "F-80: Worker B vẫn lấy được lease khi Worker A đang giữ!")
            finally:
                svc_a.close()
                svc_b.close()


if __name__ == "__main__":
    unittest.main()
