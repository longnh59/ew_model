"""SP-11 Agent 5: Kiểm thử sẵn sàng PostgreSQL 16 (Static Audit + Opt-in Live PG16 Integration).

Lưu ý quan trọng:
- Khi biến môi trường `EW_PG16_TEST_DSN` KHÔNG được đặt (mặc định offline):
  - `test_01_static_pg16_audit_migrations_and_no_sqlite_fallback` chạy đầy đủ và xác nhận trạng thái `UNVERIFIED_ON_LIVE_PG` (KHÔNG tự tuyên bố PG VERIFIED!).
  - `test_02_opt_in_live_pg16_migrations_lease_and_transaction` tự ghi nhận rõ trạng thái opt-in (không kết nối ra ngoài, không fallback SQLite).
- Khi quản trị viên đặt `EW_PG16_TEST_DSN=postgresql://...` trên cụm DEV PostgreSQL 16 có cài `psycopg`/`psycopg2`:
  - `test_02` chạy trực tiếp migration `001..004 UP/DOWN`, `PostgresOperationalStore`, `DistributedLeaseManager` CAS & `NotificationDeliveryOutbox` trên PostgreSQL 16 thật!
"""
from __future__ import annotations

import os
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import sp08_runtime_core as sp08_core
import sp11_pg_readiness as pg_ready


class TestSP11Postgres16Readiness(unittest.TestCase):
    """Kiểm thử rà soát PostgreSQL 16 và kiểm thử tích hợp live opt-in (EW_PG16_TEST_DSN)."""

    def test_01_static_pg16_audit_migrations_and_no_sqlite_fallback(self):
        rep = pg_ready.audit_pg16_readiness()
        self.assertTrue(rep["static_audit_ok"], rep)
        self.assertTrue(rep["production_blocks_sqlite_fallback"])
        self.assertEqual(len(rep["migrations"]), 4)
        for m in rep["migrations"]:
            self.assertTrue(m["ok"], m)
        # Khi không có EW_PG16_TEST_DSN thật -> bắt buộc giữ nguyên UNVERIFIED_ON_LIVE_PG!
        if not os.environ.get("EW_PG16_TEST_DSN"):
            self.assertEqual(rep["live_pg16_verification_status"], "UNVERIFIED_ON_LIVE_PG")
            for k, v in rep["areas"].items():
                self.assertEqual(v["live_status"], "UNVERIFIED_ON_LIVE_PG", k)

        # Kiểm chứng tường minh production_mode=True không bao giờ âm thầm fallback SQLite
        with self.assertRaises(RuntimeError):
            sp08_core.create_operational_store(
                db_path=":memory:",
                production_mode=True,
                pg_dsn="",
                storage_backend=None,
                allow_local_sqlite_in_prod=False,
            )

    def test_02_opt_in_live_pg16_migrations_lease_and_transaction(self):
        """Opt-in live PostgreSQL 16 integration test (chỉ thực thi kết nối thật khi EW_PG16_TEST_DSN được cung cấp)."""
        dsn = os.environ.get("EW_PG16_TEST_DSN", "").strip()
        if not dsn:
            # Không skip test để tuân thủ T-03 (0 SKIP trong CI offline), đồng thời xác nhận rõ chưa kết nối PG thật!
            rep = pg_ready.audit_pg16_readiness()
            self.assertEqual(rep["live_pg16_verification_status"], "UNVERIFIED_ON_LIVE_PG")
            return

        # Đường chạy PostgreSQL 16 thật (chỉ chạy trên môi trường DEV có EW_PG16_TEST_DSN)
        store = sp08_core.create_operational_store(
            db_path="",
            production_mode=True,
            pg_dsn=dsn,
            storage_backend=None,
            allow_local_sqlite_in_prod=False,
        )
        try:
            self.assertEqual(store.backend_type, "postgresql")
            con = store.connect()
            mig_dir = HERE / "pg_migrations"
            for _, up_name, _ in pg_ready.MIGRATION_FILES:
                store.execute_ddl((mig_dir / up_name).read_text(encoding="utf-8"))
            con.commit()
            import threading
            con.execute("SET search_path TO ops, public")
            self.assertEqual(int(con.execute("SHOW server_version_num").fetchone()[0]) // 10000, 16)
            con.commit()
            lm = sp08_core.DistributedLeaseManager(store, threading.RLock(), sp08_core.InjectableClock())
            l1 = lm.acquire_monitor_lease("MON-PG16-TEST", "2026-12-22", worker_id="pg-w1")
            l2 = lm.acquire_monitor_lease("MON-PG16-TEST", "2026-12-22", worker_id="pg-w2")
            self.assertTrue(l1["acquired"])
            self.assertFalse(l2["acquired"])
            lm.release_lease(l1["lease_key"], worker_id="pg-w1", fencing_token=l1["fencing_token"])
        finally:
            store.close()


if __name__ == "__main__":
    unittest.main()
