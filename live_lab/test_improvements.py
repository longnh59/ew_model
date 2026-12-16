"""Kiểm thử các cải tiến sau đánh giá 3 agent: QA backend, mô hình cửa sổ ngắn và pipeline Olist 3 tầng."""
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dq_ew"))
sys.path.insert(0, str(ROOT / "live_lab"))

import config_store  # noqa: E402
import db_adapters  # noqa: E402
import detect  # noqa: E402
import engine  # noqa: E402
import ml_layer  # noqa: E402
import olist_pipeline  # noqa: E402
import web_app  # noqa: E402

TZ = "+07:00"
BASE = date(2026, 11, 2)  # thứ Hai


def _push(e, table, metric, day, value, column="", segment="", **kw):
    e.ingest({"table_name": table, "column_name": column, "metric": metric, "segment_key": segment,
              "observed_for": str(day), "collected_at": f"{day + timedelta(days=1)}T05:52:00{TZ}",
              "value": value, **kw})
    e.finalize()
    row = e.con.execute("SELECT rowid, * FROM metric_point ORDER BY rowid DESC LIMIT 1").fetchone()
    return e.evaluate(row)


def _res(out, mid):
    return next(r for r in out if r["monitor_id"] == mid)


class BackendQaTests(unittest.TestCase):
    def test_01_invalid_days_returns_400(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web_app.Handler)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            port = srv.server_address[1]
            for path in ("/api/summary?days=abc", "/api/grid?days=-3", "/api/health-matrix?days=9999",
                         "/api/table-drilldown?days=x"):
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10)
                self.assertEqual(ctx.exception.code, 400, path)
                self.assertIn("days", json.loads(ctx.exception.read().decode("utf-8"))["error"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_02_upsert_connection_rejects_all_credential_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = config_store.ConfigStore(Path(tmp) / "c.db", ROOT / "live_lab" / "config")
            try:
                self.assertGreaterEqual(len(store.FORBIDDEN_CRED_KEYS), 9)
                for fk in store.FORBIDDEN_CRED_KEYS:
                    with self.assertRaises(ValueError, msg=fk):
                        store.upsert_connection({"conn_id": "c1", "db_type": "sqlite", fk: "x"})
            finally:
                store.con.close()

    def test_03_grid_cell_deduplicates_monitor_segment(self):
        with tempfile.TemporaryDirectory() as tmp:
            met = Path(tmp) / "m.db"
            e = engine.Engine(str(met), cfg_dir=ROOT / "live_lab" / "config")
            tbl = "src_hoso_trogiup"
            for hh in ("05:00", "06:00"):
                e.con.execute(
                    "INSERT INTO result(monitor_id,table_name,column_name,metric,segment_key,observed_for,collected_at,"
                    "status,mode,value) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    ("M.dup", tbl, "", "rows_inserted", "", "2026-12-01", f"2026-12-02T{hh}:00+07:00",
                     "FAIL" if hh == "05:00" else "PASS", "ACTIVE", 1.0))
            e.con.commit()
            e.con.close()
            orig = web_app.MET_DB
            web_app.MET_DB = met
            try:
                cell = web_app._get_grid_cell(tbl, "2026-12-01")
            finally:
                web_app.MET_DB = orig
            dups = [m for m in cell["monitors"] if m["monitor_id"] == "M.dup"]
            self.assertEqual(len(dups), 1)
            self.assertEqual(dups[0]["status"], "PASS", "phải giữ lần thu mới nhất")


class ShortWindowModelTests(unittest.TestCase):
    def test_04_mad_exact_example_unchanged_by_defaults(self):
        hist = [1.84, 1.86, 2.00, 2.06, 2.20, 2.22]
        a = detect.mad_band(hist, 7.30, 3.5, 2.5)
        b = detect.mad_band(hist, 7.30, 3.5, 2.5, small_sample_t=False, min_rel_sigma=0.0)
        self.assertEqual(a, b)
        c = detect.mad_band(hist, 7.30, 3.5, 2.5, small_sample_t=True)
        self.assertGreater(c[2], a[2], "n=6 phải nới sigma")

    def test_05_dow_fallback_after_7_days_but_shadow_with_3_points(self):
        e = engine.Engine()
        for i in range(8):
            _push(e, "raw_giao_dich", "null_rate", BASE + timedelta(days=i), 0.02 + 0.0005 * (i % 3),
                  "so_dinh_danh", numerator=2e4, denominator=1e6)
        r = _res(_push(e, "raw_giao_dich", "null_rate", BASE + timedelta(days=8), 0.09, "so_dinh_danh",
                       numerator=9e4, denominator=1e6), "LW06.raw.so_dinh_danh.null")
        self.assertEqual(r["status"], "FAIL")
        self.assertIn("cold-start-pooled", r["detail"])

        e2 = engine.Engine()
        for i in range(3):
            _push(e2, "raw_giao_dich", "null_rate", BASE + timedelta(days=i), 0.02, "so_dinh_danh",
                  numerator=2e4, denominator=1e6)
        r2 = _res(_push(e2, "raw_giao_dich", "null_rate", BASE + timedelta(days=3), 0.09, "so_dinh_danh",
                        numerator=9e4, denominator=1e6), "LW06.raw.so_dinh_danh.null")
        self.assertEqual((r2["status"], r2["mode"]), ("SKIP", "SHADOW"))

    def test_06_cusum_short_window_and_threshold_inclusive(self):
        self.assertTrue(detect.cusum([1.0] * 10, 1.0, k=0.5, h=5.0)[1], "score == h phải vượt ngưỡng")
        res = [0.0] * 5 + [4.0] * 4
        self.assertTrue(detect.cusum(res, 1.0)[1])

    def test_07_cross_series_trims_leading_zero_padding(self):
        peers = [[1000.0 * (1 + 0.01 * ((i * 7) % 5 - 2)) for i in range(10)] for _ in range(5)]
        cs = ml_layer.CrossSeriesForecaster(min_own=2)
        band = cs.forecast_band([0.0, 0.0, 0.0, 0.0, 500.0, 505.0, 495.0], peers, 0.0, 3.5, 2.5)
        self.assertIsNotNone(band, "0-padding đầu chuỗi không được làm deadlock own_med=0")
        self.assertEqual(band[0], "FAIL")
        ok = cs.forecast_band([0.0, 0.0, 500.0, 505.0, 495.0], peers, 502.0, 3.5, 2.5)
        self.assertEqual(ok[0], "PASS")

    def test_08_holt_winters_linear_fallback_10_points(self):
        series = [100.0 + 2.0 * t + (0.5 if t % 2 else -0.5) for t in range(10)]
        st_ok, f, *_ = detect.holt_winters_band(series, 120.0, 3.5, 2.5, season_len=7)
        self.assertEqual(st_ok, "PASS")
        self.assertAlmostEqual(f, 120.0, delta=2.0)
        st_bad, *_ = detect.holt_winters_band(series, 60.0, 3.5, 2.5, season_len=7)
        self.assertEqual(st_bad, "FAIL")
        with self.assertRaises(ValueError):
            detect.holt_winters_band(series[:5], 110.0, 3.5, 2.5, season_len=7)

    def test_09_sqlite_rule_execution_and_dynamic_partition_column(self):
        q = db_adapters.build_queries("sqlite", "silver_olist_order_items",
                                      olist_pipeline.OLIST_ASSET_SPECS["silver_olist_order_items"])
        self.assertIn('"order_date"', q["partitions"])
        self.assertNotIn("ngay_du_lieu", q["partitions"])
        self.assertIn("rule__R_NEG_PRICE", q)


class OlistPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.fault = olist_pipeline.run_pipeline(
            days=14, inject="all",
            db_path=os.path.join(cls.tmp, "w.db"), metrics_db=os.path.join(cls.tmp, "m.db"))
        cls.clean = olist_pipeline.run_pipeline(
            days=14, inject="none",
            db_path=os.path.join(cls.tmp, "w2.db"), metrics_db=os.path.join(cls.tmp, "m2.db"))

    def test_10_three_layers_built_and_collected(self):
        rc = self.fault["row_counts"]
        self.assertGreater(rc["bronze_olist_orders"], 3000)
        self.assertGreater(rc["silver_olist_order_items"], rc["bronze_olist_orders"])
        self.assertGreater(rc["gold_olist_daily_gmv"], 200)
        self.assertEqual(self.fault["active_monitors"], self.fault["total_monitors"])
        con = sqlite3.connect(self.fault["metrics_db"])
        try:
            nulls = con.execute("SELECT MAX(value) FROM metric_point WHERE table_name='silver_olist_order_items' "
                                "AND metric='null_rate' AND column_name='freight_value'").fetchone()[0]
            rules = con.execute("SELECT COUNT(*) FROM metric_point WHERE metric='rule_fail_rate' "
                                "AND segment_key='R_NEG_PRICE'").fetchone()[0]
        finally:
            con.close()
        self.assertGreater(nulls, 0.1, "null_rate phải được thu thật từ SQL push-down")
        self.assertEqual(rules, 14)

    def test_11_all_injected_faults_detected_on_14_day_window(self):
        caught = {(a["monitor_id"], a["status"]) for a in self.fault["last_day_alerts"]}
        mids = {m for m, _ in caught}
        for mid in ("OL.br.state_seg", "OL.br.status_psi", "OL.sv.price_mean", "OL.sv.freight_null",
                    "OL.sv.rule_neg_price", "OL.gd.gmv_mean"):
            self.assertIn(mid, mids, mid)

    def test_12_downstream_incidents_linked_to_bronze_root(self):
        incs = self.fault["incidents"]
        by_id = {i["id"]: i for i in incs}
        children = [i for i in incs if i["parent_id"] is not None]
        self.assertTrue(children)
        for ch in children:
            self.assertEqual(by_id[ch["parent_id"]]["table_name"], "bronze_olist_orders")

    def test_13_clean_run_has_no_segment_false_alarms(self):
        con = sqlite3.connect(self.clean["metrics_db"])
        try:
            fp = con.execute("SELECT COUNT(*) FROM result WHERE monitor_id='OL.br.state_seg' "
                             "AND status='FAIL' AND mode='ACTIVE'").fetchone()[0]
        finally:
            con.close()
        self.assertEqual(fp, 0)


if __name__ == "__main__":
    unittest.main()
