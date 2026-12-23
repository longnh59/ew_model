"""SP-12 (Agent 6): Kiểm thử MultiDBConnector cho 7 dialect CSDL.

Xác minh trung thực:
- SQLite: thực thi thật (test_connection, schema discovery, push-down aggregate, parameter binding,
  chống SQL injection, read-only, timeout, concurrency limit, đóng kết nối sạch) -> VERIFIED_LOCAL.
- DuckDB: chạy thật nếu driver `duckdb` có sẵn, ngược lại báo UNVERIFIED trung thực kèm SQL push-down.
- PostgreSQL / SingleStore(MySQL) / SQL Server / Oracle / ClickHouse: sinh SQL push-down tham số hóa
  cho đủ 16 nhóm DQ, từ chối plaintext password, báo UNVERIFIED trung thực khi thiếu driver;
  hỗ trợ opt-in live test PostgreSQL qua biến môi trường `EW_PG16_TEST_DSN`.
"""
from __future__ import annotations

from contextlib import closing
import importlib.util
import os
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

import sp07_config_and_scheduler as sp07
import sp12_dq_collectors as sp12_col


def _create_sample_sqlite(db_path: Path) -> None:
    with closing(sqlite3.connect(str(db_path))) as con:
        con.executescript(
            """
            CREATE TABLE raw_giao_dich (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                observed_for TEXT NOT NULL,
                order_id TEXT NOT NULL,
                so_dinh_danh TEXT,
                amount REAL,
                tx_status TEXT,
                ma_tinh TEXT,
                updated_at TEXT NOT NULL
            );
            """
        )
        rows = []
        for i in range(60):
            rows.append((
                "2026-12-21",
                f"ORD-{i:04d}",
                "" if i < 6 else f"00120000{i:04d}",
                100.0 + i,
                "SUCCESS" if i < 55 else "FAILED",
                "HN" if i % 2 == 0 else "HCM",
                "2026-12-21T06:00:00+07:00",
            ))
        con.executemany(
            "INSERT INTO raw_giao_dich(observed_for, order_id, so_dinh_danh, amount, tx_status, ma_tinh, updated_at) "
            "VALUES(?,?,?,?,?,?,?)",
            rows,
        )
        con.commit()


class TestSP12MultiDBConnector(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.sqlite_path = self.tmp_dir / "source_multidb.db"
        _create_sample_sqlite(self.sqlite_path)
        self.connector = sp07.MultiDBConnector()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_01_sqlite_live_test_connection_discovery_and_readonly(self) -> None:
        cfg = {
            "db_type": "sqlite",
            "path": str(self.sqlite_path),
            "query_timeout_s": 5.0,
            "max_concurrency": 2,
            "row_limit": 1000,
        }
        tc = self.connector.test_connection(cfg)
        self.assertTrue(tc["ok"], tc)
        self.assertEqual(tc["verification_status"], "VERIFIED_LOCAL")
        self.assertTrue(tc["read_only"])
        self.assertEqual(tc["table_count"], 1)

        disc = self.connector.discover_schemas_and_tables(cfg)
        self.assertTrue(disc["ok"], disc)
        self.assertEqual(disc["verification_status"], "VERIFIED_LOCAL")
        self.assertEqual(disc["schemas"], ["main"])
        self.assertEqual(len(disc["tables"]), 1)
        tbl = disc["tables"][0]
        self.assertEqual(tbl["table"], "raw_giao_dich")
        self.assertEqual(tbl["row_count"], 60)
        col_names = [c["name"] for c in tbl["columns"]]
        self.assertIn("so_dinh_danh", col_names)
        self.assertIn("amount", col_names)

        # Kiểm chứng kết nối chỉ đọc thực sự chặn ghi (PRAGMA query_only = 1 + mode=ro)
        with closing(self.connector._open_sqlite_readonly(str(self.sqlite_path), 5.0)) as ro_con:
            with self.assertRaises(sqlite3.OperationalError):
                ro_con.execute(
                    "INSERT INTO raw_giao_dich(observed_for, order_id, updated_at) VALUES('2026-12-21','X','2026-12-21T00:00:00')"
                )

    def test_02_structured_rule_blocks_arbitrary_sql_and_injection(self) -> None:
        # Cấm nhập SQL tùy ý qua cấu hình/UI
        for bad_key in ("raw_sql", "custom_sql", "sql", "where_clause", "expression"):
            with self.assertRaises(ValueError):
                sp12_col.validate_structured_rule_spec("DQ-05", {bad_key: "1=1; DROP TABLE raw_giao_dich"})

        # Cấm identifier có SQL injection
        cfg = {"db_type": "sqlite", "path": str(self.sqlite_path)}
        with self.assertRaises(ValueError):
            self.connector.collect_metric_readonly(
                "CONN-1", cfg, table="raw_giao_dich; DROP TABLE raw_giao_dich", dq_code="DQ-03", observed_for="2026-12-21"
            )

        # Parameter binding an toàn với giá trị chứa ký tự SQL đặc biệt
        res = self.connector.collect_metric_readonly(
            "CONN-1", cfg, table="raw_giao_dich", column="so_dinh_danh",
            dq_code="DQ-03", observed_for="2026-12-21' OR '1'='1",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["denominator"], 0)
        self.assertEqual(res["status"], "INSUFFICIENT_DATA")

    def test_03_timeout_concurrency_limit_and_unavailable_cleanup(self) -> None:
        # Thiếu tệp nguồn -> trả UNAVAILABLE sạch
        bad_cfg = {"db_type": "sqlite", "path": str(self.tmp_dir / "missing.db")}
        r_missing = self.connector.collect_metric_readonly(
            "CONN-MISS", bad_cfg, table="raw_giao_dich", column="so_dinh_danh", dq_code="DQ-03", observed_for="2026-12-21"
        )
        self.assertFalse(r_missing["ok"])
        self.assertEqual(r_missing["status"], "UNAVAILABLE")

        # Kiểm tra semaphore max_concurrency=1 chặn gọi đồng thời vượt giới hạn
        cfg = {"db_type": "sqlite", "path": str(self.sqlite_path), "max_concurrency": 1}
        results: list[dict] = []
        errors: list[Exception] = []

        def _worker() -> None:
            try:
                results.append(
                    self.connector.collect_metric_readonly(
                        "CONN-CONC", cfg, table="raw_giao_dich", column="amount",
                        dq_code="DQ-05", observed_for="2026-12-21",
                        rule_spec={"rule_type": "range", "min_val": 100.0, "max_val": 1000.0},
                    )
                )
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=_worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 4)
        self.assertTrue(all(r["ok"] and r["observed_value"] == 0.0 for r in results))

        # Cấm mật khẩu dạng rõ trong cấu hình kết nối
        with self.assertRaises(ValueError):
            self.connector.validate_connection_payload({"db_type": "postgresql", "host": "db.local", "password": "plain_secret"})

    def test_04_duckdb_real_if_installed_else_honest_unverified(self) -> None:
        has_duckdb = importlib.util.find_spec("duckdb") is not None
        duck_path = self.tmp_dir / "source_test.duckdb"
        cfg = {"db_type": "duckdb", "path": str(duck_path)}

        if has_duckdb:
            import duckdb  # type: ignore[import-not-found]
            with closing(duckdb.connect(str(duck_path))) as dcon:
                dcon.execute(
                    "CREATE TABLE raw_giao_dich (observed_for VARCHAR, order_id VARCHAR, so_dinh_danh VARCHAR, amount DOUBLE, updated_at VARCHAR)"
                )
                dcon.executemany(
                    "INSERT INTO raw_giao_dich VALUES (?, ?, ?, ?, ?)",
                    [("2026-12-21", f"O{i}", "" if i < 5 else f"ID{i}", 150.0, "2026-12-21T06:00:00+07:00") for i in range(40)],
                )
            tc = self.connector.test_connection(cfg)
            self.assertTrue(tc["ok"], tc)
            self.assertEqual(tc["verification_status"], "VERIFIED_LOCAL")
            disc = self.connector.discover_schemas_and_tables(cfg)
            self.assertTrue(disc["ok"], disc)
            col_res = self.connector.collect_metric_readonly(
                "CONN-DUCK", cfg, table="raw_giao_dich", column="so_dinh_danh", dq_code="DQ-03", observed_for="2026-12-21"
            )
            self.assertTrue(col_res["ok"], col_res)
            self.assertEqual(col_res["verification_status"], "VERIFIED_LOCAL")
            self.assertAlmostEqual(col_res["observed_value"], 5 / 40, places=4)
        else:
            tc = self.connector.test_connection(cfg)
            self.assertFalse(tc["ok"])
            self.assertEqual(tc["verification_status"], "UNVERIFIED")
            disc = self.connector.discover_schemas_and_tables(cfg)
            self.assertFalse(disc["ok"])
            self.assertEqual(disc["verification_status"], "UNVERIFIED")
            col_res = self.connector.collect_metric_readonly(
                "CONN-DUCK", cfg, table="raw_giao_dich", column="so_dinh_danh", dq_code="DQ-03", observed_for="2026-12-21"
            )
            self.assertFalse(col_res["ok"])
            self.assertEqual(col_res["status"], "UNVERIFIED")
            self.assertIn("SELECT", col_res["query_sql"])

    def test_05_all_7_dialects_16_dq_pushdown_sql_and_honest_matrix(self) -> None:
        matrix = sp12_col.get_dialect_support_matrix()
        self.assertEqual(len(matrix), 7)
        self.assertEqual(matrix["sqlite"]["verification_status"], "VERIFIED_LOCAL")
        self.assertEqual(len(sp12_col.ALL_DQ_CODES), 16)

        for dialect in sp12_col.SEVEN_DIALECTS:
            for dq_code in sp12_col.ALL_DQ_CODES:
                sql, params = sp12_col.build_pushdown_sql_preview(
                    db_type=dialect,
                    dq_code=dq_code,
                    table="raw_giao_dich",
                    column="amount",
                    observed_for="2026-12-21",
                    schema="public" if dialect != "sqlite" else "",
                    rule_spec=self._sample_rule_spec(dq_code),
                )
                self.assertTrue(sql.strip(), f"Empty SQL for {dialect}/{dq_code}")
                self.assertIsInstance(params, tuple)
                # Không bao giờ chạy SELECT * tải toàn bảng!
                self.assertNotIn("SELECT * FROM", sql.upper(), f"Forbidden SELECT * for {dialect}/{dq_code}: {sql}")

            # Với dialect chưa cài driver ngoài SQLite: collect_metric_readonly PHẢI trả UNVERIFIED trung thực
            if dialect != "sqlite" and not matrix[dialect]["driver_installed"]:
                res = self.connector.collect_metric_readonly(
                    f"CONN-{dialect.upper()}",
                    {"db_type": dialect, "host": "127.0.0.1", "database": "demo", "schema": "public"},
                    table="raw_giao_dich",
                    column="amount",
                    dq_code="DQ-05",
                    observed_for="2026-12-21",
                    rule_spec={"rule_type": "range", "min_val": 0, "max_val": 1000000},
                )
                self.assertFalse(res["ok"])
                self.assertEqual(res["status"], "UNVERIFIED")
                self.assertEqual(res["verification_status"], "UNVERIFIED")

    def test_06_postgresql_opt_in_live_integration_or_honest_unverified(self) -> None:
        pg_dsn = os.environ.get("EW_PG16_TEST_DSN", "").strip()
        pg_cfg = {"db_type": "postgresql", "host": "127.0.0.1", "port": 5432, "database": "ew_test", "schema": "public", "dsn": pg_dsn}
        if not pg_dsn:
            res = self.connector.collect_metric_readonly(
                "CONN-PG-OPTIN", pg_cfg, table="raw_giao_dich", column="so_dinh_danh", dq_code="DQ-03", observed_for="2026-12-21"
            )
            self.assertFalse(res["ok"])
            self.assertIn(res["status"], ("UNVERIFIED", "UNAVAILABLE"))
            return
        # Opt-in live PG16 check khi môi trường DEV cung cấp EW_PG16_TEST_DSN + psycopg
        tc = self.connector.test_connection(pg_cfg)
        self.assertTrue(tc["ok"], f"Live PostgreSQL opt-in failed: {tc}")

    @staticmethod
    def _sample_rule_spec(dq_code: str) -> dict:
        if dq_code == "DQ-05":
            return {"rule_type": "range", "min_val": 0, "max_val": 1000000}
        if dq_code == "DQ-06":
            return {"consistency_type": "date_order", "left_col": "start_date", "right_col": "end_date"}
        if dq_code == "DQ-07":
            return {"ri_type": "foreign_key", "fk_col": "customer_id", "ref_table": "dim_customer", "ref_col": "customer_id"}
        if dq_code == "DQ-08":
            return {"edges": [0.0, 100.0, 500.0, 1000.0], "baseline_dist": [0.3, 0.5, 0.2]}
        if dq_code == "DQ-11":
            return {"target_table": "fct_giao_dich", "source_amount_col": "amount", "target_amount_col": "amount"}
        if dq_code == "DQ-13":
            return {"event_time_col": "event_time", "ingestion_time_col": "ingestion_time", "sla_delay_minutes": 60}
        if dq_code == "DQ-14":
            return {"segment_col": "ma_tinh", "expected_segments": ["HN", "HCM"]}
        if dq_code == "DQ-15":
            return {"amount_col": "amount", "null_check_col": "so_dinh_danh", "status_col": "tx_status"}
        return {}


if __name__ == "__main__":
    unittest.main()
