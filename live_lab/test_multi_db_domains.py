"""Kiểm thử multi-DB adapter (7 dialect), 5 domain mở rộng và Airflow Grid/Graph APIs."""
import json
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dq_ew"))
sys.path.insert(0, str(ROOT / "live_lab"))

import config_store
import db_adapters
import domains
import engine
import web_app
from http.server import ThreadingHTTPServer


class MultiDbDomainsTests(unittest.TestCase):
    def test_01_all_seven_dialects_sql_generation(self):
        dials = db_adapters.list_dialects()
        ids = {d["db_type"] for d in dials}
        expected = {"sqlite", "duckdb", "postgresql", "mysql_singlestore", "sqlserver", "oracle", "clickhouse"}
        self.assertEqual(ids, expected)

        spec = {
            "schema": "yte",
            "partition_column": "ngay_du_lieu",
            "key_column": "ma_lk",
            "segment_columns": {"tuyen_bv": "tuyen_bv"},
            "null_columns": ["ma_the_bhyt"],
            "distinct_columns": ["ma_the_bhyt"],
            "numeric_columns": ["chi_phi_bhyt"],
            "category_columns": ["tuyen_bv"],
            "sync_fields": {
                "id_col": "ma_lk",
                "event_col": "sukien",
                "version_col": "phienban",
                "ts_col": "thoigian_capnhat",
                "date_col": "ngay_du_lieu",
            },
        }
        for dt in expected:
            q = db_adapters.build_queries(dt, "yte_kcb_raw", spec)
            for key in ("agg", "group__tuyen_bv", "dup_exact", "sync_rules", "schema", "table_stats", "grants", "partitions"):
                self.assertIn(key, q, f"{dt} thiếu query {key}")
                self.assertTrue(len(q[key].strip()) > 10, f"{dt}.{key} rỗng")

        self.assertIn("uniqHLL12", db_adapters.build_queries("clickhouse", "yte_kcb_raw", spec)["agg"])
        self.assertIn("ALL_TAB_COLUMNS", db_adapters.build_queries("oracle", "yte_kcb_raw", spec)["schema"])
        self.assertIn("sys.dm_db_partition_stats", db_adapters.build_queries("sqlserver", "yte_kcb_raw", spec)["table_stats"])
        self.assertIn("APPROX_COUNT_DISTINCT", db_adapters.build_queries("mysql_singlestore", "yte_kcb_raw", spec)["agg"])

        with tempfile.TemporaryDirectory() as tmp:
            dbp = Path(tmp) / "probe.db"
            c = sqlite3.connect(str(dbp))
            c.execute("CREATE TABLE t (id INT)")
            c.close()
            ok_res = db_adapters.test_connection({"db_type": "sqlite", "database_name": str(dbp)})
            self.assertTrue(ok_res["ok"])
            ext_res = db_adapters.test_connection({"db_type": "postgresql", "host": "127.0.0.1", "port": 5432, "database_name": "his"})
            self.assertTrue(ext_res["ok"])
            self.assertEqual(ext_res["mode"], "dry_run_ready")
            self.assertTrue(bool(ext_res["message"]))
            bad_res = db_adapters.test_connection({"db_type": "postgresql", "host": "", "database_name": ""})
            self.assertFalse(bad_res["ok"])
            self.assertTrue(bool(bad_res["error"]))

    def test_02_cfg_connections_crud_and_secret_guardrail(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            cfg_dir = tmp_p / "config"
            cfg_dir.mkdir()
            src = ROOT / "live_lab" / "config"
            for fn in (*engine.CONFIG_FILES, "dec_meta.json"):
                if (src / fn).exists():
                    shutil.copy2(src / fn, cfg_dir / fn)
            store = config_store.ConfigStore(tmp_p / "config.db", cfg_dir)
            try:
                conns = store.list_connections()
                self.assertGreaterEqual(len(conns), 6)
                with self.assertRaises(ValueError):
                    store.upsert_connection({"conn_id": "bad_conn", "db_type": "postgresql", "password": "secret"}, actor="tester")

                store.upsert_connection({
                    "conn_id": "conn_custom_pg",
                    "description": "Custom PG",
                    "db_type": "postgresql",
                    "domain": "y_te",
                    "host": "10.0.0.1",
                    "port": 5432,
                    "database_name": "yte_dw",
                    "schema_name": "public",
                    "auth_env_var": "DQ_CUSTOM_PASS",
                    "enabled": 1,
                }, actor="tester")
                self.assertTrue(any(c["conn_id"] == "conn_custom_pg" for c in store.list_connections()))
                store.delete_connection("conn_custom_pg", actor="tester")
                self.assertFalse(any(c["conn_id"] == "conn_custom_pg" for c in store.list_connections()))
                aud = store.list_audit(10)
                self.assertTrue(any(a["entity"] == "connection" and a["entity_id"] == "conn_custom_pg" for a in aud))
            finally:
                store.con.close()

    def test_03_five_domains_backfill_and_airflow_grid_apis(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            cfg_dir = tmp_p / "config"
            cfg_dir.mkdir()
            src = ROOT / "live_lab" / "config"
            for fn in (*engine.CONFIG_FILES, "dec_meta.json"):
                if (src / fn).exists():
                    shutil.copy2(src / fn, cfg_dir / fn)
            base_defaults_before = (cfg_dir / "defaults.json").read_text("utf-8")
            base_tables_before = (cfg_dir / "tables.csv").read_text("utf-8")
            base_monitors_before = (cfg_dir / "monitors.csv").read_text("utf-8")

            wh_db = tmp_p / "warehouse.db"
            met_db = tmp_p / "metrics.db"
            cfg_db = tmp_p / "config.db"
            store = config_store.ConfigStore(cfg_db, cfg_dir)
            try:
                res = domains.backfill_domains(
                    wh_db, met_db, cfg_dir, store,
                    domain_ids=list(domains.NEW_DOMAIN_IDS),
                    days=25, rows_per_day=80, seed=77,
                )
                self.assertEqual(len(res["domains"]), 5)
                self.assertEqual(len(res["incidents_by_domain"]), 5)
                self.assertGreater(res["metric_points_added"], 500)

                # RB-03: tracked base config files remain unchanged across LF/CRLF
                self.assertEqual((cfg_dir / "defaults.json").read_text("utf-8"), base_defaults_before)
                self.assertEqual((cfg_dir / "tables.csv").read_text("utf-8"), base_tables_before)
                self.assertEqual((cfg_dir / "monitors.csv").read_text("utf-8"), base_monitors_before)
                self.assertTrue((cfg_dir / "extra_tables.csv").exists())
                self.assertTrue((cfg_dir / "extra_monitors.csv").exists())
                self.assertTrue((cfg_dir / "extra_defaults.json").exists())

                mc = sqlite3.connect(str(met_db))
                try:
                    bad = mc.execute("SELECT COUNT(*) FROM result WHERE table_name LIKE 'yte_%' AND status IN ('FAIL','WARN')").fetchone()[0]
                    self.assertGreater(bad, 0, "Các lỗi bơm vào domain Y tế phải sinh kết quả FAIL/WARN")
                    inc = mc.execute("SELECT COUNT(*) FROM incident WHERE table_name IN ('yte_kcb_raw','yte_thanhtoan_bhyt','thue_tokhai_stg','nh_doisoat_nhnn')").fetchone()[0]
                    self.assertGreater(inc, 0, "Phải mở ít nhất 1 sự cố trên các domain mở rộng")
                finally:
                    mc.close()

                orig = (web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR, web_app.STORE)
                web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR, web_app.STORE = met_db, wh_db, cfg_dir, store
                srv = ThreadingHTTPServer(("127.0.0.1", 0), web_app.Handler)
                port = srv.server_address[1]
                th = threading.Thread(target=srv.serve_forever, daemon=True)
                th.start()
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/domains", timeout=10) as r:
                        dom_list = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(len(dom_list), 6)

                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/grid?days=14", timeout=10) as r:
                        grid = json.loads(r.read().decode("utf-8"))
                    self.assertTrue(len(grid["days"]) > 0)
                    self.assertEqual(len(grid["days"]), len(grid["day_bars"]))
                    self.assertTrue(any(row["table_name"] == "yte_kcb_raw" and row["db_type"] == "postgresql" for row in grid["rows"]))

                    last_day = grid["days"][-1]
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/grid/cell?table=yte_kcb_raw&day={last_day}", timeout=10) as r:
                        cell = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(cell["db_type"], "postgresql")
                    self.assertTrue(len(cell["monitors"]) > 0)
                    self.assertIn("agg", cell["sql_preview"])

                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/lineage-health?domain=y_te", timeout=10) as r:
                        lin = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(len(lin["nodes"]), 3)

                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/connections/dry-run",
                        data=json.dumps({"db_type": "clickhouse", "table_name": "thue_hddt_raw"}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                    )
                    with urllib.request.urlopen(req, timeout=10) as r:
                        dry = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(dry["db_type"], "clickhouse")
                    self.assertIn("uniqHLL12", dry["queries"]["agg"])
                finally:
                    srv.shutdown()
                    srv.server_close()
                    web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR, web_app.STORE = orig
            finally:
                store.con.close()


if __name__ == "__main__":
    unittest.main()
