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
            e.log_collection_error("lab", tbl, "2026-12-02", "timeout")
            e.con.commit()
            e.con.close()
            orig = web_app.MET_DB
            web_app.MET_DB = met
            try:
                cell = web_app._get_grid_cell(tbl, "2026-12-01")
                row = next(r for r in web_app._get_grid()["rows"] if r["table_name"] == tbl)
                self.assertEqual(row["cells"]["2026-12-01"]["status"], "PASS")
                self.assertEqual(row["cells"]["2026-12-01"]["total"], 1)
                self.assertTrue(row["cells"]["2026-12-02"]["collection_error"])
                self.assertEqual(row["cells"]["2026-12-02"]["status"], "NONE")
                failed = web_app._get_grid_cell(tbl, "2026-12-02")
                self.assertEqual(failed["collection_errors"], 1)
                self.assertEqual(failed["monitors"], [])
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
        self.addCleanup(e.con.close)
        for i in range(8):
            _push(e, "raw_giao_dich", "null_rate", BASE + timedelta(days=i), 0.02 + 0.0005 * (i % 3),
                  "so_dinh_danh", numerator=2e4, denominator=1e6)
        r = _res(_push(e, "raw_giao_dich", "null_rate", BASE + timedelta(days=8), 0.09, "so_dinh_danh",
                       numerator=9e4, denominator=1e6), "LW06.raw.so_dinh_danh.null")
        self.assertEqual(r["status"], "FAIL")
        self.assertIn("cold-start-pooled", r["detail"])

        e2 = engine.Engine()
        self.addCleanup(e2.con.close)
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


class ReviewFixesRegressionTests(unittest.TestCase):
    """Kiểm thử hồi quy cho các lỗi bảo mật, đồng thời và API trong docs/REVIEW_UI_VA_CODE.md."""

    def test_14_bug01_identifier_validation_in_config_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = config_store.ConfigStore(Path(tmp) / "c.db", ROOT / "live_lab" / "config")
            try:
                for bad in ("tbl');alert(1)//", "a; DROP TABLE t", "123_starts_digit", "space name"):
                    with self.assertRaises(ValueError, msg=bad):
                        store.upsert_table({"table_name": bad, "owner": "x", "deadline": "06:00"})
                    with self.assertRaises(ValueError, msg=bad):
                        store.upsert_monitor({"monitor_id": "M1", "table_name": bad, "metric": "row_count"})
                    with self.assertRaises(ValueError, msg=bad):
                        store.upsert_connection({"conn_id": bad, "db_type": "sqlite"})
            finally:
                store.con.close()

    def test_15_bug02_webhook_url_and_allowlist_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = config_store.ConfigStore(Path(tmp) / "c.db", ROOT / "live_lab" / "config")
            old_env = os.environ.get("DQ_WEBHOOK_ALLOWED_HOSTS")
            try:
                with self.assertRaises(ValueError):
                    store.upsert_channel({"priority": "P1", "channel_type": "webhook", "target": "file:///etc/passwd"})
                os.environ["DQ_WEBHOOK_ALLOWED_HOSTS"] = "hooks.internal.vn"
                with self.assertRaises(ValueError):
                    store.upsert_channel({"priority": "P1", "channel_type": "webhook", "target": "https://evil.example/hook"})
                ch = store.upsert_channel({"priority": "P1", "channel_type": "webhook", "target": "https://hooks.internal.vn/dq"})
                self.assertEqual(ch["target"], "https://hooks.internal.vn/dq")
            finally:
                if old_env is None:
                    os.environ.pop("DQ_WEBHOOK_ALLOWED_HOSTS", None)
                else:
                    os.environ["DQ_WEBHOOK_ALLOWED_HOSTS"] = old_env
                store.con.close()

    def test_16_bug03_sim04_readonly_sql_blocks_mutations_and_pragmas(self):
        import ai_ops
        with tempfile.TemporaryDirectory() as tmp:
            wh = Path(tmp) / "wh.db"
            con = sqlite3.connect(str(wh))
            try:
                con.execute("CREATE TABLE t1(id INTEGER)")
                con.executemany("INSERT INTO t1 VALUES(?)", [(i,) for i in range(25)])
                con.commit()
            finally:
                con.close()
            for bad_sql in (
                "DROP TABLE t1",
                "SELECT 1; DELETE FROM t1",
                "PRAGMA journal_mode=DELETE",
                "PRAGMA writable_schema=ON",
                "ATTACH DATABASE ':memory:' AS m",
            ):
                res = ai_ops._run_readonly_sql(wh, bad_sql)
                self.assertEqual(res["status"], "BLOCKED", bad_sql)
            ok = ai_ops._run_readonly_sql(wh, "SELECT id FROM t1", max_rows=5)
            self.assertEqual(ok["status"], "VERIFIED")
            self.assertEqual(len(ok["rows"]), 5)
            ok_pragma = ai_ops._run_readonly_sql(wh, "PRAGMA table_info(t1)")
            self.assertEqual(ok_pragma["status"], "VERIFIED")

    def test_17_bug06_outbox_records_failed_and_retries(self):
        import scheduler
        with tempfile.TemporaryDirectory() as tmp:
            met = Path(tmp) / "m.db"
            cfg_db = Path(tmp) / "c.db"
            out_dir = Path(tmp) / "outbox"
            e = engine.Engine(str(met), cfg_dir=ROOT / "live_lab" / "config")
            st = config_store.ConfigStore(cfg_db, ROOT / "live_lab" / "config")
            try:
                e.con.execute(
                    "INSERT INTO notification(incident_id, at, priority, channel, owner, message) VALUES(?,?,?,?,?,?)",
                    (1, "2026-12-01T06:00:00+07:00", "P1", "webhook", "de", "test alert"),
                )
                e.con.commit()
                # Kênh webhook trỏ cổng không tồn tại -> phải ghi FAILED chứ không phải SENT
                st.upsert_channel({"priority": "P1", "channel_type": "webhook", "target": "http://127.0.0.1:1/dead"})
                r1 = scheduler.dispatch_outbox(e, outbox_dir=out_dir, channels_cfg=st.list_channels())
                self.assertEqual(r1["failed"], 1)
                self.assertEqual(r1["dispatched"], 0)
                row = e.con.execute("SELECT status, error FROM notification_delivery").fetchone()
                self.assertEqual(row[0], "FAILED")
                self.assertTrue(bool(row[1]))

                # Gỡ kênh webhook lỗi -> lần dispatch kế tiếp phải retry bản ghi FAILED và chuyển sang SENT
                for ch in st.list_channels():
                    if ch["channel_type"] == "webhook":
                        st.delete_channel(ch["id"])
                r2 = scheduler.dispatch_outbox(e, outbox_dir=out_dir, channels_cfg=st.list_channels())
                self.assertEqual(r2["dispatched"], 1)
                self.assertEqual(r2["failed"], 0)
                row2 = e.con.execute("SELECT status FROM notification_delivery").fetchone()
                self.assertEqual(row2[0], "SENT")
            finally:
                e.con.close()
                st.con.close()

    def test_18_bug04_bug08_bug09_bug10_bug12_sim07_web_api_guards(self):
        import scheduler
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web_app.Handler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        old_lab = os.environ.get("DQ_LAB_MODE")
        try:
            # BUG-10: /healthz
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=10) as resp:
                self.assertEqual(resp.status, 200)
                self.assertTrue(json.loads(resp.read().decode("utf-8"))["ok"])

            # BUG-09: assign không có assignee -> 400
            req_assign = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/incidents/action",
                data=json.dumps({"id": 1, "action": "assign", "assignee": ""}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as cm_a:
                urllib.request.urlopen(req_assign, timeout=10)
            self.assertEqual(cm_a.exception.code, 400)

            # BUG-12: payload vượt MAX_BODY_BYTES -> 413
            orig_max = web_app.MAX_BODY_BYTES
            web_app.MAX_BODY_BYTES = 32
            try:
                req_big = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/defaults",
                    data=b'{"key":"k","value":"' + (b"x" * 100) + b'"}',
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as cm_big:
                    urllib.request.urlopen(req_big, timeout=10)
                self.assertEqual(cm_big.exception.code, 413)
            finally:
                web_app.MAX_BODY_BYTES = orig_max

            # BUG-04: giữ RUN_LOCK -> POST /api/run trả 409
            os.environ["DQ_LAB_MODE"] = "1"
            scheduler.RUN_LOCK.acquire()
            try:
                req_run = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/run",
                    data=json.dumps({"mode": "replay"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as cm_lock:
                    urllib.request.urlopen(req_run, timeout=10)
                self.assertEqual(cm_lock.exception.code, 409)
            finally:
                scheduler.RUN_LOCK.release()

            # SIM-07 / R-26: DQ_LAB_MODE=0 (ngay cả khi có Bearer token hợp lệ) vẫn chặn /api/domains/load, advance và daily với 403
            os.environ["DQ_LAB_MODE"] = "0"
            os.environ["DQ_API_TOKEN"] = "prod-tok"
            try:
                for url, payload in (
                    ("/api/domains/load", {"days": 5}),
                    ("/api/run", {"mode": "advance", "days": 1}),
                    ("/api/run", {"mode": "daily"}),
                ):
                    req_lab = urllib.request.Request(
                        f"http://127.0.0.1:{port}{url}",
                        data=json.dumps(payload).encode("utf-8"),
                        headers={"Content-Type": "application/json", "Authorization": "Bearer prod-tok"},
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as cm_lab:
                        urllib.request.urlopen(req_lab, timeout=10)
                    self.assertEqual(cm_lab.exception.code, 403, url)
            finally:
                os.environ.pop("DQ_API_TOKEN", None)

            # BUG-08 / R-16: JSON không phải object trả 400
            os.environ["DQ_LAB_MODE"] = "1"
            req_arr = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/defaults",
                data=b"[1, 2, 3]",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as cm_arr:
                urllib.request.urlopen(req_arr, timeout=10)
            self.assertEqual(cm_arr.exception.code, 400)

            # R-14 / IAM-01: ở production (DQ_LAB_MODE=0) mà thiếu DQ_API_TOKEN phải fail-closed 403
            os.environ.pop("DQ_API_TOKEN", None)
            os.environ["DQ_LAB_MODE"] = "0"
            req_prod_no_tok = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/defaults",
                data=json.dumps({"key": "k_warn_offset", "value": 1.0}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as cm_prod:
                urllib.request.urlopen(req_prod_no_tok, timeout=10)
            self.assertEqual(cm_prod.exception.code, 403)

            # R-14 / IAM-01: khi đặt DQ_API_TOKEN thì POST thiếu Bearer token bị chặn 403
            os.environ["DQ_LAB_MODE"] = "1"
            os.environ["DQ_API_TOKEN"] = "secret-test-token"
            try:
                req_no_tok = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/defaults",
                    data=json.dumps({"key": "k", "value": 1}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as cm_tok:
                    urllib.request.urlopen(req_no_tok, timeout=10)
                self.assertEqual(cm_tok.exception.code, 403)
            finally:
                os.environ.pop("DQ_API_TOKEN", None)
        finally:
            if old_lab is None:
                os.environ.pop("DQ_LAB_MODE", None)
            else:
                os.environ["DQ_LAB_MODE"] = old_lab
            srv.shutdown()
            srv.server_close()

    def test_19_bug05_concurrent_config_store_and_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_dir = Path(tmp) / "cfg"
            import shutil
            shutil.copytree(ROOT / "live_lab" / "config", cfg_dir)
            store = config_store.ConfigStore(Path(tmp) / "c.db", cfg_dir)
            errors = []

            def worker(idx):
                try:
                    for j in range(5):
                        store.list_tables()
                        store.set_default("k_warn_offset", 1.0, actor=f"t{idx}")
                        if j == 2:
                            store.export_to_cfg_dir()
                except Exception as exc:
                    errors.append(exc)

            try:
                threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
                self.assertEqual(errors, [])
            finally:
                store.con.close()

    def test_20_bug03_timeout_bug11_refresh_ml_and_r17_reviewer(self):
        import ai_ops
        import logging
        from unittest.mock import patch

        # BUG-03: timeout trên truy vấn đệ quy dài
        with tempfile.TemporaryDirectory() as tmp:
            wh = Path(tmp) / "wh.db"
            con = sqlite3.connect(str(wh))
            try:
                con.execute("CREATE TABLE t1(id INTEGER)")
                con.commit()
            finally:
                con.close()
            cte = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x < 5000000) SELECT COUNT(*) FROM c"
            res = ai_ops._run_readonly_sql(wh, cte, timeout_sec=0.001)
            self.assertEqual(res["status"], "ERROR")
            self.assertIn("Vượt thời gian", res["error"])

        # BUG-11: replay(refresh_ml=False) không gọi refresh_ml_models; lỗi ML được ghi log warning
        e = engine.Engine()
        try:
            with patch.object(e, "refresh_ml_models") as mock_ml:
                e.replay(refresh_ml=False)
                mock_ml.assert_not_called()
            with patch.object(e, "train_ml_classifier", side_effect=RuntimeError("boom")):
                with self.assertLogs("dq_ew", level=logging.WARNING) as logs:
                    e.refresh_ml_models()
                self.assertTrue(any("boom" in m for m in logs.output))
        finally:
            e.con.close()

        # R-17: review_action_plan từ chối reviewer rỗng / 'unknown'
        with tempfile.TemporaryDirectory() as tmp:
            met = Path(tmp) / "m.db"
            with self.assertRaises(ValueError):
                ai_ops.review_action_plan(met, 1, "APPROVED", reviewer="")
            with self.assertRaises(ValueError):
                ai_ops.review_action_plan(met, 1, "APPROVED", reviewer="unknown")

    def test_21_r23_partial_channel_failure_no_duplicate_on_retry(self):
        import scheduler
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            met = Path(tmp) / "m.db"
            out_dir = Path(tmp) / "outbox"
            e = engine.Engine(str(met), cfg_dir=ROOT / "live_lab" / "config")
            try:
                e.con.execute(
                    "INSERT INTO notification(incident_id, at, priority, channel, owner, message) VALUES(?,?,?,?,?,?)",
                    (1, "2026-12-01T06:00:00+07:00", "P1", "webhook", "de", "partial retry test"),
                )
                e.con.commit()
                chans = [
                    {"id": 1, "priority": "P1", "channel_type": "webhook", "target": "http://127.0.0.1/ok", "enabled": 1},
                    {"id": 2, "priority": "P1", "channel_type": "webhook", "target": "http://127.0.0.1/flaky", "enabled": 1},
                ]
                calls = []

                def fake_webhook(msg, priority="P1", metadata=None, webhook_url=None, timeout=10, **_kw):
                    calls.append(webhook_url)
                    if webhook_url.endswith("/flaky") and calls.count(webhook_url) == 1:
                        return {"sent": False, "status": 503}
                    return {"sent": True, "status": 200}

                with patch.object(scheduler.notifiers, "send_webhook", side_effect=fake_webhook):
                    r1 = scheduler.dispatch_outbox(e, outbox_dir=out_dir, channels_cfg=chans)
                    self.assertEqual(r1["failed"], 1)
                    r2 = scheduler.dispatch_outbox(e, outbox_dir=out_dir, channels_cfg=chans)
                    self.assertEqual(r2["dispatched"], 1)
                    self.assertEqual(r2["failed"], 0)
                # Kênh /ok chỉ gọi ĐÚNG 1 lần (không gửi trùng khi retry); /flaky gọi 2 lần
                self.assertEqual(calls.count("http://127.0.0.1/ok"), 1)
                self.assertEqual(calls.count("http://127.0.0.1/flaky"), 2)

                # R-23: lọc owner_pattern và fallback sang DQ_WEBHOOK_URL khi cfg_channels chỉ có kênh nội bộ (local_outbox)
                e.con.execute(
                    "INSERT INTO notification(incident_id, at, priority, channel, owner, message) VALUES(?,?,?,?,?,?)",
                    (2, "2026-12-01T06:05:00+07:00", "P1", "webhook", "team_b", "owner & env fallback test"),
                )
                e.con.commit()
                chans_non_wh = [
                    {"id": 10, "priority": "P1", "channel_type": "local_outbox", "owner_pattern": "*", "target": "outbox/", "enabled": 1},
                    {"id": 11, "priority": "P1", "channel_type": "webhook", "owner_pattern": "team_a", "target": "http://127.0.0.1/only_a", "enabled": 1},
                ]
                calls2 = []
                old_wh = os.environ.get("DQ_WEBHOOK_URL")
                os.environ["DQ_WEBHOOK_URL"] = "http://127.0.0.1/env_fallback"
                try:
                    with patch.object(scheduler.notifiers, "send_webhook", side_effect=lambda *a, **kw: (calls2.append(kw.get("webhook_url")), {"sent": True, "status": 200})[1]):
                        r3 = scheduler.dispatch_outbox(e, outbox_dir=out_dir, channels_cfg=chans_non_wh)
                    self.assertEqual(r3["dispatched"], 1)
                    self.assertEqual(calls2, ["http://127.0.0.1/env_fallback"])
                finally:
                    if old_wh is None:
                        os.environ.pop("DQ_WEBHOOK_URL", None)
                    else:
                        os.environ["DQ_WEBHOOK_URL"] = old_wh
            finally:
                e.con.close()


if __name__ == "__main__":
    unittest.main()
