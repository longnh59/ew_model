"""Bộ test luồng xử lý live_lab & engine theo KE_HOACH_SUA_LOI.md (FIX-01..FIX-08)."""
import json
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dq_ew"))
sys.path.insert(0, str(ROOT / "live_lab"))

import ai_ops
import config_store
import engine
import web_app

TZ_VN = timezone(timedelta(hours=7))


def _make_sample_lab(tmp_dir):
    """Tạo bộ metrics.db + warehouse.db + config.db tối giản, tự khép kín cho unit test."""
    tmp = Path(tmp_dir)
    met_db = tmp / "metrics.db"
    wh_db = tmp / "warehouse.db"
    cfg_db = tmp / "config.db"
    cfg_dir = tmp / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    src_cfg = ROOT / "live_lab" / "config"
    for fname in (*engine.CONFIG_FILES, "dec_meta.json"):
        if (src_cfg / fname).exists():
            shutil.copy2(src_cfg / fname, cfg_dir / fname)

    wh = sqlite3.connect(str(wh_db))
    wh.execute("CREATE TABLE src_hoso_trogiup (id_banghi TEXT, ma_tinh TEXT, ngay_du_lieu TEXT)")
    wh.execute("CREATE TABLE etl_job_log (id INTEGER PRIMARY KEY, ngay_du_lieu TEXT, job_name TEXT, table_name TEXT, rows_in INT, rows_out INT, runtime_ms INT, status TEXT)")
    wh.execute("INSERT INTO src_hoso_trogiup VALUES ('1','Hà Nội','2026-11-10')")
    wh.commit()
    wh.close()

    e = engine.Engine(str(met_db), cfg_dir=cfg_dir)
    try:
        e.ingest({
            "table_name": "src_hoso_trogiup",
            "column_name": "id_banghi",
            "metric": "duplicate_count",
            "observed_for": "2026-11-10",
            "collected_at": "2026-11-11T05:05:00+07:00",
            "value": 25.0,
        })
        e.replay()
        inc_id = e.con.execute("SELECT id FROM incident ORDER BY id LIMIT 1").fetchone()[0]
    finally:
        e.con.close()
    return met_db, wh_db, cfg_db, cfg_dir, inc_id


class FlowFixTests(unittest.TestCase):
    def test_FIX02_clamp_future_timestamps(self):
        e = engine.Engine()
        future_dt = datetime.now(TZ_VN) + timedelta(days=3)
        future_iso = future_dt.isoformat(timespec="seconds")
        with self.assertLogs("dq_ew", level="WARNING") as cm:
            e.ingest({
                "table_name": "raw_giao_dich",
                "metric": "job_status",
                "observed_for": str(future_dt.date()),
                "collected_at": future_iso,
                "value": 0,
            })
        self.assertTrue(any("FIX-02" in m for m in cm.output))
        e.replay()
        now_after = datetime.now(TZ_VN).isoformat(timespec="seconds")
        mp_fut = e.con.execute("SELECT COUNT(*) FROM metric_point WHERE collected_at > ?", (now_after,)).fetchone()[0]
        inc_fut = e.con.execute("SELECT COUNT(*) FROM incident WHERE opened_at > ?", (now_after,)).fetchone()[0]
        not_fut = e.con.execute("SELECT COUNT(*) FROM notification WHERE at > ?", (now_after,)).fetchone()[0]
        self.assertEqual((mp_fut, inc_fut, not_fut), (0, 0, 0))

    def test_incident_attach_window(self):
        """FIX-01: chuỗi bất thường cùng monitor kéo dài vượt max_attach_periods tạo ra từ 2 sự cố gốc trở lên."""
        e = engine.Engine()
        base = datetime(2026, 11, 1, 5, 52, 0, tzinfo=TZ_VN)
        for i in range(6):  # 6 ngày liên tiếp > max_attach_periods (2)
            d = (base + timedelta(days=i)).date()
            col = (base + timedelta(days=i + 1)).isoformat(timespec="seconds")
            e.ingest({"table_name": "raw_giao_dich", "metric": "job_status",
                      "observed_for": str(d), "collected_at": col, "value": 0})
        e.replay()
        roots = e.con.execute("SELECT id, first_anomaly_at, last_anomaly_for FROM incident WHERE parent_id IS NULL ORDER BY id").fetchall()
        self.assertGreaterEqual(len(roots), 2)

    def test_FIX04_agent_run_dry_run_only_and_unapproved_plan_rejected(self):
        """FIX-04: /api/ai/agent-run với execute=true không sửa DB; execute_approved_plan chặn kế hoạch chưa duyệt."""
        with tempfile.TemporaryDirectory() as tmp:
            met_db, wh_db, cfg_db, cfg_dir, inc_id = _make_sample_lab(tmp)

            def snap():
                c = sqlite3.connect(str(met_db))
                try:
                    incs = c.execute("SELECT * FROM incident ORDER BY id").fetchall()
                    evts = c.execute("SELECT * FROM incident_event ORDER BY rowid").fetchall()
                finally:
                    c.close()
                w = sqlite3.connect(str(wh_db))
                try:
                    wh_rows = w.execute("SELECT * FROM src_hoso_trogiup ORDER BY id_banghi").fetchall()
                finally:
                    w.close()
                return incs, evts, wh_rows

            before = snap()

            # Test qua HTTP endpoint POST /api/ai/agent-run với execute=true & allow_backfill=true
            orig = (web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR, web_app.STORE)
            web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR = met_db, wh_db, cfg_dir
            web_app.STORE = config_store.ConfigStore(cfg_db, cfg_dir)
            srv = ThreadingHTTPServer(("127.0.0.1", 0), web_app.Handler)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/ai/agent-run",
                    data=json.dumps({"incident_id": inc_id, "execute": True, "allow_backfill": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(body["mode"], "dry_run")
                self.assertTrue(body["dry_run_only"])
                self.assertEqual(body["stats"]["incidents_updated"], 0)
                self.assertEqual(body["stats"]["rows_backfilled"], 0)
                self.assertEqual(snap(), before, "Gọi /api/ai/agent-run với execute=true không được thay đổi DB")

                # Kiểm tra execute_approved_plan chặn DRAFT và REJECTED
                plan = ai_ops.create_action_plan(met_db, wh_db, cfg_dir, inc_id)
                self.assertEqual(plan["status"], "DRAFT")
                with self.assertRaises(ValueError):
                    ai_ops.execute_approved_plan(met_db, wh_db, cfg_dir, plan["id"])

                # Kiểm tra qua HTTP POST /api/ai/plan/execute trả 400
                req2 = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/ai/plan/execute",
                    data=json.dumps({"plan_id": plan["id"]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_err:
                    urllib.request.urlopen(req2, timeout=10)
                self.assertEqual(ctx_err.exception.code, 400)

                ai_ops.review_action_plan(met_db, plan["id"], "REJECTED", reviewer="tester")
                with self.assertRaises(ValueError):
                    ai_ops.execute_approved_plan(met_db, wh_db, cfg_dir, plan["id"])
            finally:
                srv.shutdown()
                srv.server_close()
                if hasattr(web_app.STORE, "con") and web_app.STORE.con:
                    web_app.STORE.con.close()
                web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR, web_app.STORE = orig

    def test_FIX05_monitor_state_populated_and_api(self):
        """FIX-05: monitor_state có đủ toàn bộ 54 monitor sau replay và GET /api/monitor-state trả đủ trường."""
        with tempfile.TemporaryDirectory() as tmp:
            met_db, wh_db, cfg_db, cfg_dir, _ = _make_sample_lab(tmp)
            con = sqlite3.connect(str(met_db))
            con.row_factory = sqlite3.Row
            try:
                rows = con.execute("SELECT * FROM monitor_state").fetchall()
                self.assertEqual(len(rows), 54, "monitor_state phải có đủ 54 monitor của live_lab")
                dup_row = con.execute("SELECT * FROM monitor_state WHERE monitor_id='DQ03.src.duplicate'").fetchone()
                self.assertEqual(dup_row["mode"], "ACTIVE")
                self.assertGreaterEqual(dup_row["learned_points"], 1)
                self.assertIsNotNone(dup_row["last_evaluated_at"])
            finally:
                con.close()

            orig = (web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR, web_app.STORE)
            web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR = met_db, wh_db, cfg_dir
            web_app.STORE = config_store.ConfigStore(cfg_db, cfg_dir)
            srv = ThreadingHTTPServer(("127.0.0.1", 0), web_app.Handler)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/monitor-state", timeout=10) as resp:
                    items = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(len(items), 54)
                sample = next(x for x in items if x["monitor_id"] == "DQ03.src.duplicate")
                for k in ("mode", "learned_points", "last_evaluated_at", "false_alarms_in_window"):
                    self.assertIn(k, sample)
            finally:
                srv.shutdown()
                srv.server_close()
                if hasattr(web_app.STORE, "con") and web_app.STORE.con:
                    web_app.STORE.con.close()
                web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR, web_app.STORE = orig

    def test_FIX03_suggest_close_and_overdue_rules(self):
        """FIX-03: mặc định QF-02/QF-03 trống không chạy; khi cấu hình sẽ bật cờ suggest_close/overdue và không tự đóng."""
        e = engine.Engine()
        e.d["ack_sla_minutes"] = e.d["resolve_sla_minutes"] = None  # kiểm tra trạng thái tắt luật
        # Mở 1 sự cố P1 (raw_giao_dich job_status=0) vào 2026-11-01T05:52:00+07:00
        e.ingest({"table_name": "raw_giao_dich", "metric": "job_status",
                  "observed_for": "2026-10-31", "collected_at": "2026-11-01T05:52:00+07:00", "value": 0})
        e.replay(now="2026-11-01T07:00:00+07:00")
        inc = e.con.execute("SELECT * FROM incident ORDER BY id LIMIT 1").fetchone()
        self.assertEqual((inc["suggest_close"], inc["overdue"], inc["status"]), (0, 0, "mới"))

        # Cấu hình QF-02 (N=3 kỳ PASS liên tiếp) và QF-03 (P1 quá hạn sau 30 phút)
        e.d["suggest_close_pass_n"] = 3
        e.d["ack_sla_minutes"] = {"P1": 30, "P2": 120, "P3": 1440}

        # Sau 2 kỳ PASS: chưa đủ 3 nên suggest_close=0; quá 30 phút chưa ack nên overdue=1
        for i in (1, 2):
            e.ingest({"table_name": "raw_giao_dich", "metric": "job_status",
                      "observed_for": f"2026-11-0{i}", "collected_at": f"2026-11-0{i+1}T05:52:00+07:00", "value": 1})
        e.replay(now="2026-11-03T07:00:00+07:00")
        inc = e.con.execute("SELECT * FROM incident WHERE id=?", (inc["id"],)).fetchone()
        self.assertEqual(inc["suggest_close"], 0)
        self.assertEqual(inc["overdue"], 1)
        self.assertEqual(inc["status"], "mới")

        # Kỳ PASS thứ 3 -> suggest_close=1, vẫn KHÔNG tự đóng sự cố
        e.ingest({"table_name": "raw_giao_dich", "metric": "job_status",
                  "observed_for": "2026-11-03", "collected_at": "2026-11-04T05:52:00+07:00", "value": 1})
        e.replay(now="2026-11-04T07:00:00+07:00")
        inc = e.con.execute("SELECT * FROM incident WHERE id=?", (inc["id"],)).fetchone()
        self.assertEqual(inc["suggest_close"], 1)
        self.assertEqual(inc["overdue"], 1)
        self.assertEqual(inc["status"], "mới", "Engine không được tự đóng sự cố")

        # Khi tiếp nhận (ack) -> overdue phải về 0
        e.ack(inc["id"], actor="tester", at="2026-11-04T07:05:00+07:00")
        e.refresh_incident_flags(now="2026-11-04T07:10:00+07:00")
        inc = e.con.execute("SELECT * FROM incident WHERE id=?", (inc["id"],)).fetchone()
        self.assertEqual(inc["overdue"], 0)
        self.assertEqual(inc["status"], "đã tiếp nhận")

        # Q-44.3: đã tiếp nhận nhưng quá thời hạn xử lý xong (tính từ lúc mở) -> overdue=1
        e.d["resolve_sla_minutes"] = {"P1": 240}
        e.refresh_incident_flags(now="2026-11-04T07:10:00+07:00")
        self.assertEqual(e.con.execute("SELECT overdue FROM incident WHERE id=?", (inc["id"],)).fetchone()[0], 1)

    def test_FIX06_k05_mode_collects_met28(self):
        """FIX-06: scheduler --mode k05 chạy được và ghi điểm MET-28 (access_volume)."""
        import scheduler
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            wh_db = tmp_p / "warehouse.db"
            met_db = tmp_p / "metrics.db"
            log_file = tmp_p / "scheduler_log.jsonl"
            wh = sqlite3.connect(str(wh_db))
            wh.execute("CREATE TABLE src_hoso_trogiup (ngay_du_lieu TEXT)")
            wh.execute("INSERT INTO src_hoso_trogiup VALUES ('2026-11-10')")
            wh.execute("CREATE TABLE db_access_hourly (observed_hour TEXT, user_id TEXT, query_count INT)")
            for h in range(3):
                wh.execute("INSERT INTO db_access_hourly VALUES (?, ?, ?)", (f"2026-11-10T{h:02d}:00", "u_bi", 120 + h))
            wh.commit()
            wh.close()

            orig = (scheduler.WH_DB, scheduler.MET_DB, scheduler.LOG_FILE)
            scheduler.WH_DB, scheduler.MET_DB, scheduler.LOG_FILE = wh_db, met_db, log_file
            try:
                info = scheduler.run_k05(day_s="2026-11-10")
                self.assertEqual(info["metric_points"], 3)
                c = sqlite3.connect(str(met_db))
                try:
                    cnt = c.execute("SELECT COUNT(*) FROM metric_point WHERE metric='access_volume'").fetchone()[0]
                finally:
                    c.close()
                self.assertEqual(cnt, 3)
            finally:
                scheduler.WH_DB, scheduler.MET_DB, scheduler.LOG_FILE = orig

    def test_FIX07_outbox_dispatch_and_p1_gate(self):
        """FIX-07: outbox có đúng số dòng bằng bảng notification; --mode gate trả exit 1 khi có P1 mở và 0 khi đã đóng."""
        import subprocess
        import scheduler
        with tempfile.TemporaryDirectory() as tmp:
            met_db, _, _, cfg_dir, inc_id = _make_sample_lab(tmp)
            outbox_dir = Path(tmp) / "outbox"
            eng = engine.Engine(str(met_db), cfg_dir=cfg_dir)
            try:
                notif_cnt = eng.con.execute("SELECT COUNT(*) FROM notification").fetchone()[0]
                self.assertGreaterEqual(notif_cnt, 1)
                res1 = scheduler.dispatch_outbox(eng, outbox_dir=outbox_dir)
                self.assertEqual(res1["dispatched"], notif_cnt)
                # Gọi lại lần 2 không gửi trùng
                res2 = scheduler.dispatch_outbox(eng, outbox_dir=outbox_dir)
                self.assertEqual(res2["dispatched"], 0)
            finally:
                eng.con.close()

            lines = []
            for fp in outbox_dir.glob("*.jsonl"):
                lines.extend([ln for ln in fp.read_text("utf-8").splitlines() if ln.strip()])
            self.assertEqual(len(lines), notif_cnt, "Số dòng outbox phải bằng đúng số bản ghi notification")

            # Kiểm tra CLI --mode gate cho bảng downstream khi P1 đang mở -> exit code 1
            with self.assertRaises(SystemExit) as cm_blk:
                scheduler.main(["--mode", "gate", "--table", "rpt_tonghop_tinh_ngay", "--met-db", str(met_db)])
            self.assertEqual(cm_blk.exception.code, 1)

            # Đóng sự cố P1 -> --mode gate trả exit code 0
            eng = engine.Engine(str(met_db), cfg_dir=cfg_dir)
            try:
                eng.close(inc_id, "đã sửa", actor="tester")
                eng.con.commit()
            finally:
                eng.con.close()
            with self.assertRaises(SystemExit) as cm_ok:
                scheduler.main(["--mode", "gate", "--table", "rpt_tonghop_tinh_ngay", "--met-db", str(met_db)])
            self.assertEqual(cm_ok.exception.code, 0)

    def test_FIX08_close_incident_api_and_runs_report(self):
        """FIX-08: Đóng sự cố qua API ghi đúng close_reason & incident_event; GET /api/runs và /api/runs/<id>/report hoạt động."""
        with tempfile.TemporaryDirectory() as tmp:
            met_db, wh_db, cfg_db, cfg_dir, inc_id = _make_sample_lab(tmp)
            runs_dir = Path(tmp) / "runs"

            # Tạo 2 lần chạy với diff cấu hình giữa 2 lần
            e1 = engine.Engine(str(met_db), cfg_dir=cfg_dir)
            r1 = e1.write_run(runs_dir, "run1")
            e1.con.close()
            # Tạo lần chạy 2 có khác biệt config
            cfg2 = Path(tmp) / "cfg2"
            cfg2.mkdir()
            for fn in engine.CONFIG_FILES:
                (cfg2 / fn).write_text((cfg_dir / fn).read_text("utf-8"), "utf-8")
            d2 = json.loads((cfg2 / "defaults.json").read_text("utf-8"))
            d2["fp_tolerance"] = 0.02
            (cfg2 / "defaults.json").write_text(json.dumps(d2, ensure_ascii=False, indent=2), "utf-8")
            e2 = engine.Engine(str(met_db), cfg_dir=cfg2)
            r2 = e2.write_run(runs_dir, "run2")
            e2.con.close()

            orig = (web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR, web_app.RUNS_DIR, web_app.STORE)
            web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR, web_app.RUNS_DIR = met_db, wh_db, cfg_dir, runs_dir
            web_app.STORE = config_store.ConfigStore(cfg_db, cfg_dir)
            srv = ThreadingHTTPServer(("127.0.0.1", 0), web_app.Handler)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                # 1. Đóng sự cố qua API với lý do hợp lệ
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/incidents/action",
                    data=json.dumps({"id": inc_id, "action": "close", "reason": "báo động giả", "note": "kiểm thử FIX-08"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(body["ok"])
                self.assertEqual(body["incident"]["close_reason"], "báo động giả")

                con = sqlite3.connect(str(met_db))
                con.row_factory = sqlite3.Row
                try:
                    inc_row = con.execute("SELECT status, close_reason FROM incident WHERE id=?", (inc_id,)).fetchone()
                    evt_row = con.execute("SELECT action, note FROM incident_event WHERE incident_id=? ORDER BY rowid DESC LIMIT 1", (inc_id,)).fetchone()
                finally:
                    con.close()
                self.assertEqual(inc_row["status"], engine.CLOSED)
                self.assertEqual(inc_row["close_reason"], "báo động giả")
                self.assertEqual(evt_row["action"], "close:báo động giả")
                self.assertEqual(evt_row["note"], "kiểm thử FIX-08")

                # 2. Lý do đóng sai bị từ chối 400
                bad_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/incidents/action",
                    data=json.dumps({"id": inc_id, "action": "close", "reason": "ly_do_sai"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as cm_bad:
                    urllib.request.urlopen(bad_req, timeout=10)
                self.assertEqual(cm_bad.exception.code, 400)

                # 3. GET /api/runs và GET /api/runs/<id>/report?compare=<prev>
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/runs", timeout=10) as resp:
                    runs = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(len(runs), 2)
                url_rep = f"http://127.0.0.1:{port}/api/runs/{r2.name}/report?compare={r1.name}"
                with urllib.request.urlopen(url_rep, timeout=10) as resp:
                    rep = json.loads(resp.read().decode("utf-8"))
                self.assertIn("Báo cáo lần chạy", rep["report_md"])
                self.assertIn("fp_tolerance", rep["config_diff"])
            finally:
                srv.shutdown()
                srv.server_close()
                if hasattr(web_app.STORE, "con") and web_app.STORE.con:
                    web_app.STORE.con.close()
                web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR, web_app.RUNS_DIR, web_app.STORE = orig

    def test_UI02_summary_endpoint_matches_db(self):
        """UI-02: GET /api/summary khớp tuyệt đối với truy vấn trực tiếp trên metrics.db."""
        with tempfile.TemporaryDirectory() as tmp:
            met_db, wh_db, cfg_db, cfg_dir, _ = _make_sample_lab(tmp)
            # Thêm 1 sự cố con trên bảng downstream để kiểm chứng tách gốc / con
            e = engine.Engine(str(met_db), cfg_dir=cfg_dir)
            try:
                e.ingest({
                    "table_name": "raw_giaodich_trogiup", "metric": "job_status",
                    "observed_for": "2026-11-10", "collected_at": "2026-11-11T05:10:00+07:00", "value": 0.0,
                })
                e.replay()
                exp_root = e.con.execute("SELECT COUNT(*) FROM incident WHERE parent_id IS NULL AND status!=?", (engine.CLOSED,)).fetchone()[0]
                exp_root_p1 = e.con.execute("SELECT COUNT(*) FROM incident WHERE parent_id IS NULL AND status!=? AND priority='P1'", (engine.CLOSED,)).fetchone()[0]
                exp_child = e.con.execute("SELECT COUNT(*) FROM incident WHERE parent_id IS NOT NULL AND status!=?", (engine.CLOSED,)).fetchone()[0]
                exp_total = e.con.execute("SELECT COUNT(*) FROM incident").fetchone()[0]
                exp_pts = e.con.execute("SELECT COUNT(*) FROM metric_point").fetchone()[0]
            finally:
                e.con.close()

            orig = (web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR, web_app.STORE)
            web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR = met_db, wh_db, cfg_dir
            web_app.STORE = config_store.ConfigStore(cfg_db, cfg_dir)
            srv = ThreadingHTTPServer(("127.0.0.1", 0), web_app.Handler)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/summary?days=7", timeout=10) as resp:
                    s = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(s["open_root_incidents"], exp_root)
                self.assertEqual(s["open_root_p1"], exp_root_p1)
                self.assertEqual(s["open_child_incidents"], exp_child)
                self.assertEqual(s["total_incidents"], exp_total)
                self.assertEqual(s["metric_points"], exp_pts)
                self.assertEqual(s["open_root_incidents"] + s["open_child_incidents"], s["open_incidents"])
            finally:
                srv.shutdown()
                srv.server_close()
                if hasattr(web_app.STORE, "con") and web_app.STORE.con:
                    web_app.STORE.con.close()
                web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR, web_app.STORE = orig

    def test_UI05_design_tokens_nt01_to_nt05(self):
        """UI-05 / NT-01..NT-05 + R-08..R-10: Token Carbon, không hardcode màu/cỡ chữ/uppercase/CDN/inline onclick-style, đạt WCAG AA."""
        import re
        html = (ROOT / "live_lab" / "ui_template.html").read_text("utf-8")
        app_css = (ROOT / "live_lab" / "static" / "app.css").read_text("utf-8")
        app_js = (ROOT / "live_lab" / "static" / "app.js").read_text("utf-8")
        css = re.search(r"<style>(.*?)</style>", html, re.S).group(1)
        no_tokens = re.sub(r"(?s)(:root|\[data-theme=[^\]]+\])[^{]*\{[^}]*\}", "", css)
        all_rule_css = no_tokens + "\n" + app_css
        # NT-01
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,8}", all_rule_css), [], "NT-01: không được hardcode mã màu ngoài :root/[data-theme]")
        # NT-02
        for m in re.findall(r"font-size\s*:\s*([^;\n}]+)", all_rule_css):
            self.assertTrue(m.strip().startswith("var(--fs-"), f"NT-02: font-size phải dùng token var(--fs-*), thấy '{m}'")
        # NT-03
        self.assertEqual(re.findall(r"text-transform\s*:\s*uppercase", css + "\n" + app_css, re.I), [], "NT-03: không dùng text-transform: uppercase")
        # NT-04
        self.assertEqual(re.findall(r"https?://", html + "\n" + app_css + "\n" + app_js), [], "NT-04: không tải tài nguyên từ URL ngoài")
        # R-08..R-10 / BUG-01: không inline event handler, không inline style, esc() escape đủ 5 ký tự
        inline_ev_re = re.compile(r"\bon(?:click|change|input|submit|keydown|keyup|mouseover|mouseout|focus|blur|error|load)\s*=", re.I)
        self.assertEqual(inline_ev_re.findall(html), [], "R-09: ui_template.html không dùng inline event handler")
        self.assertEqual(inline_ev_re.findall(app_js), [], "R-09: static/app.js không tạo HTML có inline event handler")
        self.assertEqual(re.findall(r"\bstyle\s*=", html, re.I), [], "R-10: ui_template.html không dùng inline style")
        self.assertEqual(re.findall(r"\bstyle\s*=", app_js, re.I), [], "R-10: static/app.js không tạo HTML có inline style")
        self.assertIn("&#39;", app_js, "R-08: hàm esc() phải escape dấu nháy đơn")

        # NT-05: kiểm tra độ tương phản WCAG 2.1 AA (>= 4.5:1) cho các cặp chữ/nền chính ở cả Light và Dark
        def _lum(hex_c):
            h = hex_c.lstrip("#")
            rgb = [int(h[i:i+2], 16) / 255.0 for i in (0, 2, 4)]
            lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
            return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

        def _contrast(a, b):
            l1, l2 = sorted((_lum(a), _lum(b)), reverse=True)
            return (l1 + 0.05) / (l2 + 0.05)

        light_block = re.search(r":root,\s*\[data-theme=\"light\"\]\s*\{([^}]+)\}", css).group(1)
        dark_block = re.search(r"\[data-theme=\"dark\"\]\s*\{([^}]+)\}", css).group(1)
        parse_toks = lambda blk: dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{6})", blk))
        for theme_name, tok in (("light", parse_toks(light_block)), ("dark", parse_toks(dark_block))):
            pairs = [
                ("--text-primary", "--background"),
                ("--text-primary", "--layer-01"),
                ("--text-primary", "--layer-02"),
                ("--text-secondary", "--layer-01"),
                ("--shell-text", "--shell"),
                ("--shell-muted", "--shell"),
                ("--text-on-accent", "--interactive"),
                ("--text-on-accent", "--support-error"),
                ("--text-on-warning", "--support-warning"),
                ("--text-on-accent", "--support-info"),
                ("--text-on-neutral", "--support-neutral"),
                ("--text-primary", "--bg-error"),
                ("--text-primary", "--bg-warning"),
                ("--text-primary", "--bg-success"),
            ]
            for fg, bg in pairs:
                ratio = _contrast(tok[fg], tok[bg])
                self.assertGreaterEqual(ratio, 4.5, f"NT-05 ({theme_name}): {fg} ({tok[fg]}) trên {bg} ({tok[bg]}) chỉ đạt {ratio:.2f}:1 < 4.5:1")

    def test_UI06_static_fonts_served(self):
        """UI-06: Các file font IBM Plex tự host tại /static/fonts/ được phục vụ đúng MIME font/woff2."""
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web_app.Handler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            for fname in ("IBMPlexSans-Regular.woff2", "IBMPlexSans-SemiBold.woff2", "IBMPlexMono-Regular.woff2"):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/static/fonts/{fname}", timeout=10) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.headers.get("Content-Type"), "font/woff2")
                    self.assertGreater(len(resp.read()), 1000)
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/static/../web_app.py", timeout=10)
            self.assertEqual(cm.exception.code, 404)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
