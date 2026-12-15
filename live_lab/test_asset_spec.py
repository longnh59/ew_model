"""Kiểm thử SP-1: lược đồ asset_spec, validator stdlib, SPEC-G3/G9, equivalence chuyển đổi và API /api/assets chỉ đọc."""
import json
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dq_ew"))
sys.path.insert(0, str(ROOT / "live_lab"))

import asset_spec
import config_store
import db_adapters
import domains
import engine
import web_app


class AssetSpecTests(unittest.TestCase):
    def test_01_schema_valid_example_and_rejections(self):
        schema = asset_spec.load_schema()
        example_2_8 = {
            "asset_fqn": "lakehouse.dwh.raw_giao_dich",
            "connection_id": "dwh_main",
            "scan_mode": "incremental",
            "period": {"column": "ngay_du_lieu", "grain": "day", "format": "YYYY-MM-DD"},
            "event_time_column": "thoigian_giaodich",
            "expected_cadence": "0 1 * * *",
            "deadline": "05:00+1d",
            "load_jobs": [{"system": "airflow", "dag_id": "nap_raw_giao_dich", "task_id": "load"}],
            "trigger": {"type": "dataset", "uri": "lakehouse://dwh/raw_giao_dich"},
            "progress_source": {"type": "job_log_counter", "field": "rows_loaded"},
            "key_columns": ["khoa"],
            "required_columns": ["so_dinh_danh", "ma_dvhc"],
            "segment_columns": [{"column": "ma_tinh", "expected": {"type": "reference", "table": "dwh.dim_tinh", "column": "ma_tinh", "where": "con_hieu_luc = 1"}}],
            "numeric_columns": ["so_tien"],
            "category_columns": ["loai_giao_dich"],
            "rules": [
                {"rule_id": "VN-CCCD", "column": "so_dinh_danh", "kind": "regex", "pattern": "^[0-9]{12}$"},
                {"rule_id": "VN-DVHC", "column": "ma_dvhc", "kind": "reference", "table": "dwh.dim_dvhc", "ref_column": "ma_dvhc", "where": "con_hieu_luc = 1"},
            ],
        }
        self.assertEqual(asset_spec.validate_asset_spec(example_2_8, schema), [])

        # Thiếu cột kỳ khi scan_mode=incremental -> báo lỗi chỉ rõ period
        missing_period = {"asset_fqn": "a.b.c", "connection_id": "c1", "scan_mode": "incremental"}
        errs = asset_spec.validate_asset_spec(missing_period, schema)
        self.assertTrue(any("period" in e for e in errs), errs)

        # Sai kiểu settle_window_min (bool không phải int) và lưu token bí mật bị từ chối
        bad_types = {
            "asset_fqn": "a.b.c",
            "connection_id": "c1",
            "scan_mode": "metadata_only",
            "settle_window_min": True,
            "password": "secret",
        }
        errs2 = asset_spec.validate_asset_spec(bad_types, schema)
        self.assertTrue(any("settle_window_min" in e for e in errs2), errs2)
        self.assertTrue(any("password" in e for e in errs2), errs2)

        # SPEC-G9: db_adapters không tự mặc định ngay_du_lieu khi thiếu period
        with self.assertRaises(ValueError) as ctx:
            db_adapters.build_queries("sqlite", "tbl_no_period", {"schema": "main", "scan_mode": "incremental"})
        self.assertIn("SPEC-G9", str(ctx.exception))

        meta_only_q = db_adapters.build_queries("postgresql", "tbl_meta", {"schema": "dwh", "scan_mode": "metadata_only"})
        self.assertIn("schema", meta_only_q)
        self.assertNotIn("agg", meta_only_q)

    def test_02_migrated_files_valid_and_equivalent_backfill(self):
        src = asset_spec.FileAssetSpecSource(ROOT / "live_lab" / "config" / "assets")
        recs = src.list_specs()
        self.assertEqual(len(recs), 16)
        for r in recs:
            self.assertTrue(r.valid, f"{r.asset_fqn}: {r.errors}")
            self.assertEqual(r.provenance.get("asset_fqn", {}).get("source"), "file")

        raw_gd = src.get_spec("raw_giao_dich")
        self.assertIsNotNone(raw_gd)
        q = db_adapters.build_queries("mysql_singlestore", "raw_giao_dich", raw_gd.spec)
        self.assertIn("rule__VN-CCCD", q)

        def _run_case(with_asset_files):
            with tempfile.TemporaryDirectory() as td:
                tp = Path(td)
                cfg_dir = tp / "config"
                cfg_dir.mkdir()
                src_cfg = ROOT / "live_lab" / "config"
                for fn in (*engine.CONFIG_FILES, "dec_meta.json"):
                    if (src_cfg / fn).exists():
                        shutil.copy2(src_cfg / fn, cfg_dir / fn)
                if with_asset_files:
                    shutil.copytree(src_cfg / "assets", cfg_dir / "assets")
                store = config_store.ConfigStore(tp / "config.db", cfg_dir)
                try:
                    domains.backfill_domains(
                        tp / "warehouse.db", tp / "metrics.db", cfg_dir, store,
                        domain_ids=["y_te", "dan_cu"], days=10, seed=55, rows_per_day=60, end_date="2026-12-01",
                    )
                    mc = sqlite3.connect(str(tp / "metrics.db"))
                    try:
                        rows = mc.execute(
                            "SELECT table_name, column_name, metric, segment_key, observed_for, ROUND(COALESCE(value,0), 6) "
                            "FROM metric_point ORDER BY table_name, observed_for, metric, column_name, segment_key"
                        ).fetchall()
                        return rows
                    finally:
                        mc.close()
                finally:
                    store.con.close()

        pts_assets = _run_case(True)
        pts_legacy = _run_case(False)
        self.assertGreater(len(pts_assets), 100)
        self.assertEqual(pts_assets, pts_legacy)

    def test_03_connection_id_resolution_and_readonly_api(self):
        with tempfile.TemporaryDirectory() as td:
            tp = Path(td)
            cfg_dir = tp / "config"
            cfg_dir.mkdir()
            src_cfg = ROOT / "live_lab" / "config"
            for fn in (*engine.CONFIG_FILES, "dec_meta.json"):
                if (src_cfg / fn).exists():
                    shutil.copy2(src_cfg / fn, cfg_dir / fn)
            shutil.copytree(src_cfg / "assets", cfg_dir / "assets")
            store = config_store.ConfigStore(tp / "config.db", cfg_dir)
            try:
                # Tự nạp cfg_assets từ config/assets/*.json
                self.assertEqual(len(store.list_assets()), 16)

                # SPEC-G3: Gắn connection_id trực tiếp theo bảng ưu tiên hơn domain
                store.upsert_connection({"conn_id": "conn_override_ch", "db_type": "clickhouse", "domain": "y_te", "host": "10.0.0.9", "database_name": "ch_db"}, actor="t")
                store.upsert_table({"table_name": "src_hoso_trogiup", "connection_id": "conn_override_ch"}, actor="t")
                resolved = store.resolve_connection_for_table("src_hoso_trogiup")
                self.assertEqual(resolved["conn_id"], "conn_override_ch")
                fallback = store.resolve_connection_for_table("raw_giaodich_trogiup")
                self.assertEqual(fallback["domain"], "an_sinh")

                orig = (web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR, web_app.STORE)
                web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR, web_app.STORE = tp / "metrics.db", tp / "warehouse.db", cfg_dir, store
                srv = ThreadingHTTPServer(("127.0.0.1", 0), web_app.Handler)
                port = srv.server_address[1]
                th = threading.Thread(target=srv.serve_forever, daemon=True)
                th.start()
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/assets", timeout=10) as r:
                        all_assets = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(len(all_assets), 16)

                    fqn = urllib.parse.quote("y_te.yte.yte_kcb_raw", safe="")
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/assets/{fqn}", timeout=10) as r:
                        one = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(one["table_name"], "yte_kcb_raw")
                    self.assertIn("provenance", one)

                    for method in ("POST", "PUT", "PATCH", "DELETE"):
                        req = urllib.request.Request(
                            f"http://127.0.0.1:{port}/api/assets",
                            data=b"{}" if method in ("POST", "PUT", "PATCH") else None,
                            method=method,
                            headers={"Content-Type": "application/json"},
                        )
                        with self.assertRaises(urllib.error.HTTPError) as ctx:
                            urllib.request.urlopen(req, timeout=10)
                        self.assertEqual(ctx.exception.code, 405, f"{method} /api/assets phải trả 405")
                finally:
                    srv.shutdown()
                    srv.server_close()
                    web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR, web_app.STORE = orig
            finally:
                store.con.close()


if __name__ == "__main__":
    unittest.main()
