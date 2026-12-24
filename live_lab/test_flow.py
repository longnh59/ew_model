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
        self.addCleanup(e.con.close)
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
        self.addCleanup(e.con.close)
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
        self.addCleanup(e.con.close)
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
        """FIX-07 & POL-01 (Q-57): outbox có đúng số dòng bằng bảng notification; --mode gate trả exit 0 và gắn nhãn 'chưa đủ dữ liệu' khi P1 mở, gỡ nhãn khi đã đóng."""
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

            # POL-01 (Q-57, UC-43.O1, O4): --mode gate trả exit 0 (không chặn publish) nhưng gắn nhãn 'chưa đủ dữ liệu' khi P1 mở
            gate_open = scheduler.run_gate("rpt_tonghop_tinh_ngay", met_db=met_db, cfg_dir=cfg_dir)
            self.assertTrue(gate_open["labeled"])
            self.assertEqual(gate_open["label"], "chưa đủ dữ liệu")
            self.assertFalse(gate_open["blocked"])
            self.assertTrue(gate_open["publish_allowed"])
            with self.assertRaises(SystemExit) as cm_open:
                scheduler.main(["--mode", "gate", "--table", "rpt_tonghop_tinh_ngay", "--met-db", str(met_db)])
            self.assertEqual(cm_open.exception.code, 0)

            # Đóng sự cố P1 -> gỡ nhãn 'chưa đủ dữ liệu' (UC-43.O4)
            eng = engine.Engine(str(met_db), cfg_dir=cfg_dir)
            try:
                eng.close(inc_id, "đã sửa", actor="tester")
                eng.con.commit()
            finally:
                eng.con.close()
            gate_closed = scheduler.run_gate("rpt_tonghop_tinh_ngay", met_db=met_db, cfg_dir=cfg_dir)
            self.assertFalse(gate_closed["labeled"])
            self.assertIsNone(gate_closed["label"])
            with self.assertRaises(SystemExit) as cm_ok:
                scheduler.main(["--mode", "gate", "--table", "rpt_tonghop_tinh_ngay", "--met-db", str(met_db)])
            self.assertEqual(cm_ok.exception.code, 0)

    def test_POL02_notify_retry_stops_at_max_attempts(self):
        """POL-02 (UC-42.O6): Gửi thất bại được thử lại tối đa notify_retry.max_attempts (3) lần rồi dừng ở FAILED kèm lỗi."""
        import scheduler
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            met = Path(tmp) / "m.db"
            out_dir = Path(tmp) / "outbox"
            e = engine.Engine(str(met), cfg_dir=ROOT / "live_lab" / "config")
            try:
                e.con.execute(
                    "INSERT INTO notification(incident_id, at, priority, channel, owner, message) VALUES(?,?,?,?,?,?)",
                    (1, "2026-12-01T06:00:00+07:00", "P1", "webhook", "de", "retry cap test"),
                )
                e.con.commit()
                chans = [{"id": 1, "priority": "P1", "channel_type": "webhook", "target": "http://127.0.0.1/always_fail", "enabled": 1}]
                calls = []
                with patch.object(scheduler.notifiers, "send_webhook", side_effect=lambda *a, **kw: (calls.append(1), {"sent": False, "status": 503})[1]):
                    r1 = scheduler.dispatch_outbox(e, outbox_dir=out_dir, channels_cfg=chans)
                    r2 = scheduler.dispatch_outbox(e, outbox_dir=out_dir, channels_cfg=chans)
                    r3 = scheduler.dispatch_outbox(e, outbox_dir=out_dir, channels_cfg=chans)
                    r4 = scheduler.dispatch_outbox(e, outbox_dir=out_dir, channels_cfg=chans)
                self.assertEqual(len(calls), 3, "Chỉ được thử tối đa 3 lần theo policy.json notify_retry.max_attempts")
                self.assertEqual(r1["failed"], 1)
                self.assertEqual(r2["failed"], 1)
                self.assertEqual(r3["failed"], 1)
                self.assertEqual(r3["exhausted"], 1)
                self.assertEqual((r4["dispatched"], r4["failed"]), (0, 0), "Lần thứ 4 không được gửi lại nữa")
                row = e.con.execute("SELECT status, attempts, error FROM notification_delivery").fetchone()
                self.assertEqual(row["status"], "FAILED")
                self.assertEqual(row["attempts"], 3)
                self.assertTrue(bool(row["error"]))
            finally:
                e.con.close()

    def test_POL03_POL04_POL05_UC42_schedule_content_and_recipients(self):
        """POL-03/04/05 (UC-42.O2, O5, O7): Đúng lịch 08:00 / MON 08:00, không lặp P3 qua ngày, retry digest lỗi, lọc PII/nested metadata không làm hỏng số tổng hợp 12 chữ số, định tuyến người nhận theo Tier & owner_pattern."""
        import scheduler
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            met = Path(tmp) / "m.db"
            out_dir = Path(tmp) / "outbox"
            e = engine.Engine(str(met), cfg_dir=ROOT / "dq_ew")
            try:
                # POL-05 (UC-42.O2): Định tuyến người nhận theo Tier từ policy.json
                r1 = e.resolve_notification_recipients("raw_giao_dich")
                self.assertEqual(r1["tier"], 1)
                self.assertEqual(r1["owners"], ["owner_raw"])
                self.assertIn("downstream_owner", r1["pending_roles"])
                r2 = e.resolve_notification_recipients("dim_dvhc")
                self.assertEqual((r2["tier"], r2["owners"], r2["route"]), (2, ["owner_dm"], "direct"))
                r3 = e.resolve_notification_recipients("log_truy_cap")
                self.assertEqual((r3["tier"], r3["route"]), (3, "daily_digest"))
                r4 = e.resolve_notification_recipients("sandbox_phan_tich")
                self.assertEqual((r4["tier"], r4["route"]), (4, "weekly_report"))

                # POL-04 (UC-42.O7, R-25): Lược bỏ CCCD 12 số (có ngữ cảnh), SĐT, email nhưng giữ nguyên số tổng hợp 12 chữ số (storage_bytes)
                dirty_msg = "[P1] raw_giao_dich.so_dinh_danh: CCCD 012345678901 SDT 0912345678 mail a@b.vn storage_bytes=123456789012 val=0.09"
                clean_msg = engine.sanitize_notification_message(dirty_msg, e.d["notify_content"])
                self.assertNotIn("012345678901", clean_msg)
                self.assertNotIn("0912345678", clean_msg)
                self.assertNotIn("a@b.vn", clean_msg)
                self.assertIn("123456789012", clean_msg, "Giá trị tổng hợp 12 chữ số như storage_bytes phải được giữ nguyên")
                self.assertIn("raw_giao_dich.so_dinh_danh", clean_msg)
                self.assertIn("val=0.09", clean_msg)
                clean_meta = engine.sanitize_notification_metadata(
                    {
                        "table_name": "raw_giao_dich",
                        "value": 0.09,
                        "raw_rows": [{"cccd": "012345678901"}],
                        "sample_rows": [1, 2],
                        "items": [
                            {"message": "CCCD: 012345678901 storage_bytes=123456789012", "raw_rows": [{"id": 1}], "value": 5}
                        ],
                    },
                    e.d["notify_content"],
                )
                self.assertIn("table_name", clean_meta)
                self.assertNotIn("raw_rows", clean_meta)
                self.assertNotIn("sample_rows", clean_meta)
                self.assertEqual(len(clean_meta["items"]), 1)
                self.assertNotIn("raw_rows", clean_meta["items"][0])
                self.assertNotIn("012345678901", clean_meta["items"][0]["message"])
                self.assertIn("123456789012", clean_meta["items"][0]["message"])
                self.assertEqual(clean_meta["items"][0]["value"], 5)

                # POL-03 + POL-05: P3 route=daily_digest không gửi tức thì trong dispatch_outbox; P1 tôn trọng owner_pattern
                e.con.execute(
                    "INSERT INTO incident(table_name, monitor_ids, parent_id, severity, priority, status, opened_at, first_anomaly_at, last_anomaly_for) "
                    "VALUES('raw_giao_dich', '[\"M.p1\"]', NULL, 'Nghiêm trọng', 'P1', 'mới', '2026-12-07T06:00:00+07:00', '2026-12-07T06:00:00+07:00', '2026-12-06')"
                )
                p1_iid = e.con.execute("SELECT last_insert_rowid()").fetchone()[0]
                e.con.execute(
                    "INSERT INTO notification(incident_id, at, priority, channel, owner, message) VALUES(?,?,?,?,?,?)",
                    (p1_iid, "2026-12-07T06:00:00+07:00", "P1", "webhook", "owner_raw", "[P1] raw_giao_dich: val=0"),
                )
                e.con.execute(
                    "INSERT INTO incident(table_name, monitor_ids, parent_id, severity, priority, status, opened_at, first_anomaly_at, last_anomaly_for) "
                    "VALUES('log_truy_cap', '[\"M.p3\"]', NULL, 'Cao', 'P3', 'mới', '2026-12-07T06:00:00+07:00', '2026-12-07T06:00:00+07:00', '2026-12-06')"
                )
                p3_iid = e.con.execute("SELECT last_insert_rowid()").fetchone()[0]
                e.con.execute(
                    "INSERT INTO notification(incident_id, at, priority, channel, owner, message) VALUES(?,?,?,?,?,?)",
                    (p3_iid, "2026-12-07T06:00:00+07:00", "P3", "daily_digest", "daily_digest", "[P3] log_truy_cap: val=10"),
                )
                e.con.execute(
                    "INSERT INTO incident(table_name, monitor_ids, parent_id, severity, priority, status, opened_at, first_anomaly_at, last_anomaly_for) "
                    "VALUES('sandbox_phan_tich', '[\"M.t4\"]', NULL, 'Thấp', 'P4', 'mới', '2026-12-06T06:00:00+07:00', '2026-12-06T06:00:00+07:00', '2026-12-06')"
                )
                e.con.commit()

                wh_targets = []
                chans_route = [
                    {"id": 10, "priority": "P1", "channel_type": "webhook", "owner_pattern": "owner_raw", "target": "http://127.0.0.1/raw", "enabled": 1},
                    {"id": 11, "priority": "P1", "channel_type": "webhook", "owner_pattern": "owner_other", "target": "http://127.0.0.1/other", "enabled": 1},
                    {"id": 12, "priority": "P3", "channel_type": "webhook", "owner_pattern": "*", "target": "http://127.0.0.1/p3_instant", "enabled": 1},
                ]
                with patch.object(scheduler.notifiers, "send_webhook", side_effect=lambda msg, *a, **kw: (wh_targets.append(kw.get("webhook_url")), {"sent": True, "status": 200})[1]):
                    disp = scheduler.dispatch_outbox(e, outbox_dir=out_dir, channels_cfg=chans_route)
                self.assertEqual(wh_targets, ["http://127.0.0.1/raw"], "P1 chỉ gửi đúng kênh khớp owner_pattern; P3 daily_digest KHÔNG được gửi tức thì")
                self.assertEqual(disp["dispatched"], 2)
                p3_tr = e.con.execute(
                    "SELECT d.transport FROM notification_delivery d JOIN notification n ON n.rowid=d.notification_rowid WHERE n.priority='P3'"
                ).fetchone()[0]
                self.assertEqual(p3_tr, "local_outbox", "P3 chỉ ghi nhật ký outbox chờ bản tin ngày, không gửi kênh ngoài tức thì")

                # Thứ Hai 07:59 -> chưa đến giờ, chưa gửi cả 2
                res_early = scheduler.run_scheduled_digests(e, now="2026-12-07T07:59:00+07:00", outbox_dir=out_dir, channels_cfg=[])
                self.assertFalse(res_early["daily_digest"]["sent"])
                self.assertFalse(res_early["weekly_report"]["sent"])

                # Thứ Hai 08:00 -> gửi đúng cả bản tin P3 (1 mục) và báo cáo tuần Tier 4 (1 mục)
                res_mon = scheduler.run_scheduled_digests(e, now="2026-12-07T08:00:00+07:00", outbox_dir=out_dir, channels_cfg=[])
                self.assertTrue(res_mon["daily_digest"]["sent"])
                self.assertEqual(res_mon["daily_digest"]["count"], 1)
                self.assertTrue(res_mon["weekly_report"]["sent"])
                self.assertEqual(res_mon["weekly_report"]["count"], 1)

                # Gọi lại lúc 08:30 cùng ngày -> không gửi trùng
                res_dup = scheduler.run_scheduled_digests(e, now="2026-12-07T08:30:00+07:00", outbox_dir=out_dir, channels_cfg=[])
                self.assertFalse(res_dup["daily_digest"]["sent"])
                self.assertFalse(res_dup["weekly_report"]["sent"])

                # Thứ Ba 08:00 -> gửi bản tin ngày với count=0 (P3 đã gửi hôm Thứ Hai không bị lặp lại), KHÔNG gửi báo cáo tuần
                res_tue = scheduler.run_scheduled_digests(e, now="2026-12-08T08:00:00+07:00", outbox_dir=out_dir, channels_cfg=[])
                self.assertTrue(res_tue["daily_digest"]["sent"])
                self.assertEqual(res_tue["daily_digest"]["count"], 0, "P3 đã gửi trong bản tin trước không được lặp lại ngày hôm sau")
                self.assertFalse(res_tue["weekly_report"]["sent"])

                # Thứ Tư 08:00 với kênh email luôn lỗi -> ghi FAILED, thử lại đúng 3 lần (max_attempts) rồi dừng
                email_calls = []
                email_ch = [{"id": 20, "priority": "P3", "channel_type": "email", "owner_pattern": "*", "target": "ops@example.local", "enabled": 1}]
                with patch.object(scheduler.notifiers, "send_email_digest", side_effect=lambda *a, **kw: (email_calls.append(1), {"sent": False, "reason": "SMTP 550"})[1]):
                    d1 = scheduler.run_scheduled_digests(e, now="2026-12-09T08:00:00+07:00", outbox_dir=out_dir, channels_cfg=email_ch)
                    d2 = scheduler.run_scheduled_digests(e, now="2026-12-09T08:05:00+07:00", outbox_dir=out_dir, channels_cfg=email_ch)
                    d3 = scheduler.run_scheduled_digests(e, now="2026-12-09T08:10:00+07:00", outbox_dir=out_dir, channels_cfg=email_ch)
                    d4 = scheduler.run_scheduled_digests(e, now="2026-12-09T08:15:00+07:00", outbox_dir=out_dir, channels_cfg=email_ch)
                self.assertEqual(len(email_calls), 3)
                self.assertFalse(d1["daily_digest"]["sent"])
                self.assertTrue(d1["daily_digest"]["failed"])
                self.assertEqual(d3["daily_digest"]["attempts"], 3)
                self.assertFalse(d4["daily_digest"]["sent"])
                dig_row = e.con.execute(
                    "SELECT status, attempts, error FROM notification_digest_log WHERE kind='daily_digest' AND period_key='2026-12-09'"
                ).fetchone()
                self.assertEqual((dig_row["status"], dig_row["attempts"]), ("FAILED", 3))
                self.assertIn("SMTP 550", dig_row["error"])
            finally:
                e.con.close()

    def test_POL07_collect_local_parallel_and_atomic_timeout(self):
        """POL-07 (UC-17.O3–O5): collect_local.collect_tables_with_limits đọc song song an toàn SQLite, bỏ Tier 4 khi thiếu tài nguyên, và không để lại điểm nửa chừng khi timeout."""
        import collect_local
        import db_adapters
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            wh_db = Path(tmp) / "wh.db"
            met_db = Path(tmp) / "met.db"
            cfg_dir = ROOT / "live_lab" / "config"
            wh = sqlite3.connect(str(wh_db))
            try:
                wh.execute("CREATE TABLE src_hoso_trogiup (id INT, ma_tinh TEXT, ngay_du_lieu TEXT, so_dinh_danh TEXT, so_dien_thoai TEXT, trang_thai TEXT)")
                wh.execute("CREATE TABLE raw_giaodich_trogiup (id INT, ma_tinh TEXT, ngay_du_lieu TEXT, so_tien REAL)")
                wh.execute("CREATE TABLE stg_giaodich_trogiup (id INT, ma_tinh TEXT, ngay_du_lieu TEXT, so_tien REAL)")
                wh.execute("CREATE TABLE sandbox_phantich (id INT, ngay_du_lieu TEXT)")
                wh.execute("INSERT INTO src_hoso_trogiup VALUES(1,'01','2026-12-01','012345678901','0912345678','OK')")
                wh.execute("INSERT INTO raw_giaodich_trogiup VALUES(1,'01','2026-12-01',1000.0)")
                wh.execute("INSERT INTO stg_giaodich_trogiup VALUES(1,'01','2026-12-01',1000.0)")
                wh.execute("INSERT INTO sandbox_phantich VALUES(1,'2026-12-01')")
                wh.commit()
            finally:
                wh.close()

            e = engine.Engine(str(met_db), cfg_dir=cfg_dir)
            try:
                specs = {
                    "src_hoso_trogiup": {"partition_column": "ngay_du_lieu", "key_column": "id", "null_columns": ["so_dien_thoai"]},
                    "raw_giaodich_trogiup": {"partition_column": "ngay_du_lieu", "key_column": "id", "numeric_columns": ["so_tien"]},
                    "sandbox_phantich": {"partition_column": "ngay_du_lieu", "key_column": "id"},
                }
                # 1. Thu song song nhiều bảng + bỏ Tier 4 khi resource_constrained=True
                res = collect_local.collect_tables_with_limits(
                    wh_db, e, "2026-12-01",
                    table_specs=specs,
                    source_name="local_sqlite",
                    resource_constrained=True,
                )
                self.assertEqual(res["errors"], [])
                self.assertEqual([s["table_name"] for s in res["skipped"]], ["sandbox_phantich"])
                self.assertGreater(res["points_ingested"], 0)
                self.assertGreater(e.con.execute("SELECT COUNT(*) FROM metric_point WHERE table_name='src_hoso_trogiup'").fetchone()[0], 0)
                self.assertEqual(e.con.execute("SELECT COUNT(*) FROM metric_point WHERE table_name='sandbox_phantich'").fetchone()[0], 0)

                # 2. Timeout giữa chừng khi thu stg_giaodich_trogiup -> 0 điểm metric_point được ghi cho bảng này, có 1 dòng collection_error
                def _boom_timeout(*args, **kwargs):
                    raise TimeoutError("interrupted after 300s")

                with patch.object(db_adapters, "fetch_day_sqlite_points", side_effect=_boom_timeout):
                    res_to = collect_local.collect_tables_with_limits(
                        wh_db, e, "2026-12-01",
                        table_specs={"stg_giaodich_trogiup": {"partition_column": "ngay_du_lieu", "key_column": "id"}},
                        source_name="local_sqlite",
                    )
                self.assertEqual(len(res_to["errors"]), 1)
                self.assertEqual(res_to["errors"][0]["reason"], "statement_timeout")
                self.assertEqual(e.con.execute("SELECT COUNT(*) FROM metric_point WHERE table_name='stg_giaodich_trogiup'").fetchone()[0], 0)
                self.assertEqual(e.con.execute("SELECT COUNT(*) FROM collection_error WHERE table_name='stg_giaodich_trogiup' AND reason='statement_timeout'").fetchone()[0], 1)
            finally:
                e.con.close()

    def test_POL01_POL08_http_endpoints(self):
        """POL-01 & POL-08 HTTP API: /api/downstream-label (khi chưa có metrics.db, khi P1 mở và sau khi đóng), /api/tables 400 thiếu lý do ghi đè và /api/tables/confirm-tier."""
        with tempfile.TemporaryDirectory() as tmp:
            met_db, wh_db, cfg_db, cfg_dir, inc_id = _make_sample_lab(tmp)
            missing_met = Path(tmp) / "not_created_yet.db"
            orig = (web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR, web_app.STORE)
            web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR = missing_met, wh_db, cfg_dir
            web_app.STORE = config_store.ConfigStore(cfg_db, cfg_dir)
            srv = ThreadingHTTPServer(("127.0.0.1", 0), web_app.Handler)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                # 1. GET /api/downstream-label khi MET_DB chưa tồn tại -> 200, labeled=False, không tạo file rỗng
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/downstream-label?table=rpt_tonghop_tinh_ngay", timeout=10) as resp:
                    lbl0 = json.loads(resp.read().decode("utf-8"))
                self.assertFalse(lbl0["labeled"])
                self.assertFalse(lbl0["blocked"])
                self.assertTrue(lbl0["publish_allowed"])
                self.assertFalse(missing_met.exists(), "GET /api/downstream-label không được tạo file metrics.db rỗng")

                # 2. Gắn MET_DB có P1 mở -> labeled=True, label='chưa đủ dữ liệu', blocked=False
                web_app.MET_DB = met_db
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/downstream-label?table=rpt_tonghop_tinh_ngay", timeout=10) as resp:
                    lbl1 = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(lbl1["labeled"])
                self.assertEqual(lbl1["label"], "chưa đủ dữ liệu")
                self.assertFalse(lbl1["blocked"])
                self.assertTrue(lbl1["publish_allowed"])

                # 3. POST /api/tables với tier_override thiếu lý do -> 400; có lý do -> 200; confirm-tier -> 200
                bad_tbl = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/tables",
                    data=json.dumps({"table_name": "tbl_http_ovr", "tier_override": "2", "owner": "u1"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as cm_400:
                    urllib.request.urlopen(bad_tbl, timeout=10)
                self.assertEqual(cm_400.exception.code, 400)

                ok_tbl = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/tables",
                    data=json.dumps({"table_name": "tbl_http_ovr", "tier_override": "2", "tier_override_reason": "Báo cáo đặc thù quý", "owner": "u1"}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "X-DQ-Actor": "steward_http"},
                    method="POST",
                )
                with urllib.request.urlopen(ok_tbl, timeout=10) as resp:
                    self.assertTrue(json.loads(resp.read().decode("utf-8"))["ok"])

                conf_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/tables/confirm-tier",
                    data=json.dumps({"table_name": "tbl_http_ovr"}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "X-DQ-Actor": "owner_http"},
                    method="POST",
                )
                with urllib.request.urlopen(conf_req, timeout=10) as resp:
                    conf_body = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(conf_body["ok"])
                self.assertEqual(conf_body["table"]["tier_confirmed_by"], "owner_http")
                self.assertTrue(bool(conf_body["table"]["tier_confirmed_at"]))
            finally:
                srv.shutdown()
                srv.server_close()
                if hasattr(web_app.STORE, "con") and web_app.STORE.con:
                    web_app.STORE.con.close()
                web_app.MET_DB, web_app.WH_DB, web_app.CFG_DIR, web_app.STORE = orig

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

    def test_UI_shift_deadlines_and_stale_action(self):
        """D01, D05: P4 không mượn hạn, hai màn hình không thể nhận cùng phiên bản."""
        with tempfile.TemporaryDirectory() as tmp:
            met, _, _, cfg, iid = _make_sample_lab(tmp)
            eng = engine.Engine(str(met), cfg_dir=cfg)
            try:
                row = dict(eng.con.execute("SELECT * FROM incident WHERE id=?", (iid,)).fetchone())
                limits = {"ack_sla_minutes": {"P1": 30}, "resolve_sla_minutes": {"P1": 90}}
                row.update(priority="P1", opened_at="2026-12-01T04:35:00+07:00")
                due = web_app._shift_deadlines(row, limits)
                self.assertEqual(due["ack_due"], "2026-12-01T05:05:00+07:00")
                self.assertEqual(due["resolve_due"], "2026-12-01T06:05:00+07:00")
                self.assertIsNone(web_app._shift_deadlines(dict(row, priority="P4"), limits)["ack_due"])
                self.assertIsNone(web_app._shift_deadlines(dict(row, acked_at="x"), limits)["ack_due"])
                web_app._check_shift_action(eng.con, iid, "ack", "mới", "")
                eng.ack(iid)
                eng.con.commit()
                with self.assertRaises(web_app._ConflictError):
                    web_app._check_shift_action(eng.con, iid, "ack", "mới", "")
                eng.con.rollback()
                with self.assertRaises(ValueError):
                    web_app._check_shift_action(eng.con, iid, "close", "đã tiếp nhận", "")
            finally:
                eng.con.close()

    def test_UI_shift_keeps_older_open_case(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            met, _, _, cfg, iid = _make_sample_lab(tmp)
            eng = engine.Engine(str(met), cfg_dir=cfg)
            try:
                eng.ack(iid, note="Không trả ghi chú thô")
                eng.con.executemany(
                    "INSERT INTO incident(table_name,status,monitor_ids) VALUES(?,?,?)",
                    [("x", engine.CLOSED, "[]")] * 201)
                eng.con.commit()
            finally:
                eng.con.close()
            with patch.object(web_app, "MET_DB", met), patch.object(web_app, "CFG_DIR", cfg):
                self.assertIn(iid, [r["id"] for r in web_app._list_incidents("shift")])
                self.assertEqual(len(web_app._list_incidents()), 200)
                events = web_app._incident_timeline(iid)["events"]
                self.assertIn("ack", [e["action"] for e in events])
                self.assertTrue(all(set(e) == {"at", "action"} for e in events))

    def test_UI_shift_navigation_contract(self):
        """D02, D06, D07: mỗi tuyến có trang riêng, không ghi thẳng chính sách từ bản xem."""
        import re
        html = (ROOT / "live_lab/ui_template.html").read_text("utf-8")
        js = (ROOT / "live_lab/static/app.js").read_text("utf-8")
        nav = js.split("const WORK = {", 1)[1].split("};", 1)[0]
        pages = re.findall(r"([a-z]+):'", nav)
        self.assertCountEqual(pages, re.findall(r'<section id="p-([a-z]+)"', html))
        self.assertEqual(len(pages), len(set(pages)))
        self.assertIn("overview:'Ca trực',grid:'Lưới theo ngày',matrix:'Phân đoạn'", nav)
        self.assertIn("Chờ phân quyền", js)
        self.assertNotIn("api('/api/policy', 'POST'", js)
        self.assertNotIn("/api/ai/plan/execute", js)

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
                ("--ink-error", "--bg-error"),
                ("--text-warning", "--bg-warning"),
                ("--ink-pass", "--bg-success"),
                ("--ink-neutral", "--bg-neutral"),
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
