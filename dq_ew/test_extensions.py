"""Bộ test mở rộng (T13–T21) kiểm chứng đầy đủ các thành phần hoàn thiện model & PoC:
- T13: Holt-Winters & STL trên chuỗi có xu hướng tăng dài hạn + mùa vụ tuần
- T14: ML #1 AlertClassifier & quy tắc bất biến không bao giờ hạ mức P1
- T15: ML #2 MultivariateDetector (Mahalanobis) bắt bất thường đa chiều trên bảng Tier 1
- T16: ML #3 CrossSeriesForecaster dự báo cold-start cho chuỗi mới
- T17: ML #4 MLEtaPredictor chỉ bật khi MAE < công thức tuyến tính
- T18: Trình kiểm tra Bộ quy tắc tích hợp dữ liệu (Dictionary CHK-xx & Sync RULE-48..52)
- T19: Vòng đời 4 trạng thái sự cố (mới -> đã tiếp nhận -> đã giao -> đã xử lý) & audit log
- T20: Lớp tích hợp chung Catalog (suggest_monitors theo Tier, CRUD, hàng đợi tính lại)
- T21: Dashboard HTML tự sinh (Hình 6 & 7) & SQL K-03/K-04/Sync trong collect_s2.py
"""
import json
import random
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

import catalog
import collect_s2
import detect
import engine
import ml_layer
import rules_validator

MON = date(2026, 11, 30)
TZ = "+07:00"


class Extensions(unittest.TestCase):
    def test_T13_holt_winters_and_stl_on_trending_series(self):
        # Chuỗi có xu hướng tăng rõ rệt (+5/ngày) + mùa vụ tuần (-30 vào Chủ nhật)
        rnd = random.Random(7)
        series = [100.0 + 5.0 * t + (-30.0 if t % 7 == 6 else 5.0) + rnd.gauss(0, 1.2) for t in range(42)]
        next_t = 42
        expected_normal = 100.0 + 5.0 * next_t + 5.0  # t=42 là thứ 2 (42%7==0)

        st_hw, f_hw, _, _, _, _ = detect.holt_winters_band(series, expected_normal, 3.5, 2.5, season_len=7)
        st_stl, f_stl, _, _, _, _ = detect.stl_band(series, expected_normal, 3.5, 2.5, season_len=7)
        self.assertEqual(st_hw, "PASS")
        self.assertEqual(st_stl, "PASS")
        self.assertAlmostEqual(f_hw, expected_normal, delta=12.0)
        self.assertAlmostEqual(f_stl, expected_normal, delta=8.0)

        # Bơm lỗi tụt mạnh -40 đơn vị -> cả hai phải FAIL
        st_hw_bad, _, _, _, _, _ = detect.holt_winters_band(series, expected_normal - 40.0, 3.5, 2.5, season_len=7)
        st_stl_bad, _, _, _, _, _ = detect.stl_band(series, expected_normal - 40.0, 3.5, 2.5, season_len=7)
        self.assertEqual(st_hw_bad, "FAIL")
        self.assertEqual(st_stl_bad, "FAIL")

        # Kiểm tra tích hợp trong Engine._eval với method=HOLT_WINTERS và STL
        e = engine.Engine()
        self.addCleanup(e.con.close)
        base_day = MON - timedelta(days=42)
        for t, val in enumerate(series):
            d = base_day + timedelta(days=t)
            e.ingest({"table_name": "raw_giao_dich", "metric": "rows_inserted", "observed_for": str(d),
                      "collected_at": f"{d + timedelta(days=1)}T05:52:00{TZ}", "value": val})
        e.finalize()
        cur_p = {"table_name": "raw_giao_dich", "column_name": "", "metric": "rows_inserted", "segment_key": "",
                 "observed_for": str(MON), "collected_at": f"{MON + timedelta(days=1)}T05:52:00{TZ}",
                 "value": expected_normal - 50.0, "denominator": None, "excluded": 0}
        mon_hw = {"monitor_id": "TEST.hw", "table_name": "raw_giao_dich", "column_name": "", "metric": "rows_inserted",
                  "segment_key": "", "method": "HOLT_WINTERS", "seasonality": "dow", "severity": "Cao", "params": {}}
        mon_stl = {**mon_hw, "monitor_id": "TEST.stl", "method": "STL"}
        self.assertEqual(e._eval(mon_hw, cur_p)["status"], "FAIL")
        self.assertEqual(e._eval(mon_stl, cur_p)["status"], "FAIL")

    def test_T14_ml_alert_classifier_and_p1_guard(self):
        clf = ml_layer.AlertClassifier(min_samples=10)
        X, y = [], []
        # 10 sự cố thật (FP rate thấp, |z| lớn, FAIL, nhiều cảnh báo cùng bảng)
        for _ in range(10):
            X.append(clf.featurize(0.05, 8.0, True, False, 3, 2))
            y.append(1)
        # 10 báo động giả (FP rate cao, |z| nhỏ, WARN, cuối tuần)
        for _ in range(10):
            X.append(clf.featurize(0.75, 2.6, False, True, 1, 0))
            y.append(0)
        clf.fit(X, y)
        self.assertTrue(clf.active)
        p_real = clf.predict_proba(clf.featurize(0.05, 9.0, True, False, 3, 2))
        p_fa = clf.predict_proba(clf.featurize(0.80, 2.5, False, True, 1, 0))
        self.assertGreater(p_real, 0.8)
        self.assertLess(p_fa, 0.3)
        self.assertTrue(clf.should_demote("P2", p_fa))
        self.assertFalse(clf.should_demote("P1", p_fa), "Không bao giờ được hạ mức ưu tiên P1")

    def test_T15_ml_multivariate_tier1_only(self):
        rnd = random.Random(11)
        det = ml_layer.MultivariateDetector(min_history=14, shrinkage=0.1)
        # Lịch sử 30 kỳ: m1 và m2 tương quan dương chặt (cùng tăng/giảm)
        hist = []
        for _ in range(30):
            z = rnd.gauss(0, 1.0)
            hist.append({"m1": z, "m2": z + rnd.gauss(0, 0.15)})
        # Điểm bình thường: cùng dấu
        res_ok = det.evaluate(hist, {"m1": 1.2, "m2": 1.15})
        self.assertEqual(res_ok["status"], "PASS")
        # Điểm bất thường đa chiều: từng metric vẫn trong dải |z| < 3.5 nhưng ngược chiều hẳn!
        res_bad = det.evaluate(hist, {"m1": 2.4, "m2": -2.4})
        self.assertEqual(res_bad["status"], "FAIL")

        # Kiểm tra ràng buộc chỉ Tier 1 trong Engine
        e = engine.Engine()
        self.addCleanup(e.con.close)
        self.assertEqual(e.check_multivariate("dim_dvhc", str(MON))["status"], "SKIP")

    def test_T16_ml_cross_series_cold_start(self):
        rnd = random.Random(19)
        peers = [[1000.0 * (1 + rnd.gauss(0, 0.02)) for _ in range(10)] for _ in range(5)]
        cs = ml_layer.CrossSeriesForecaster(min_own=2)
        # Chuỗi mới chỉ có 3 điểm quanh 500 -> đủ đánh giá nhờ peer
        st_ok, m, _, _, _, _ = cs.forecast_band([495.0, 505.0, 500.0], peers, 502.0, 3.5, 2.5)
        self.assertEqual(st_ok, "PASS")
        self.assertAlmostEqual(m, 500.0, delta=5.0)
        st_bad, _, _, _, _, _ = cs.forecast_band([495.0, 505.0, 500.0], peers, 0.0, 3.5, 2.5)
        self.assertEqual(st_bad, "FAIL")

    def test_T17_ml_eta_predictor_gating(self):
        pred = ml_layer.MLEtaPredictor(min_batches=10)
        # Sinh 12 batch có đặc trưng phi tuyến (cuối batch chậm đều thêm 25 phút so với tốc độ tức thời)
        samples = []
        for b in range(12):
            for pct in (0.2, 0.5, 0.8):
                rem_rows = 120e6 * (1 - pct)
                rate = 8000.0
                lin_min = (rem_rows / rate) / 60.0
                actual_rem = lin_min + 25.0 * (1 - pct)
                samples.append({
                    "batch_id": f"2026-11-{b + 1:02d}",
                    "elapsed_min": pct * 180.0,
                    "progress_pct": pct,
                    "remaining_rows": rem_rows,
                    "rate_per_s": rate,
                    "is_weekend": b % 7 == 6,
                    "actual_remaining_min": actual_rem,
                })
        pred.fit(samples)
        self.assertTrue(pred.active)
        self.assertLess(pred.ml_mae, pred.linear_mae)
        now = datetime(2026, 12, 1, 2, 30, 0)
        eta_ml = pred.predict_eta(now, 90.0, 120e6, 60e6, 8000.0, False)
        self.assertIsNotNone(eta_ml)
        self.assertGreater(eta_ml, now)

    def test_T18_rulebook_validator_dictionary_and_sync(self):
        # 1. Kiểm tra Dictionary hợp lệ vs có lỗi
        good_tables = [{
            "ten_bang": "treem_huong_trogiupxh", "bang_nguon": "treemtgxh", "do_dai": 21,
            "khoa_chinh": "id_treem_huong_trogiupxh", "khoa_nghiep_vu": "so_dinhdanh + so_qd",
            "cach_hinh_thanh": "Kế thừa từ bảng nguồn", "loai_doi_tuong": "Đối tượng trung tâm",
        }]
        good_cols = [
            {"ten_bang": "treem_huong_trogiupxh", "ten_truong": "id_treem_huong_trogiupxh",
             "loai_truong": "PK", "kieu_du_lieu": "varchar", "do_dai": 32, "bat_buoc": "x"},
            {"ten_bang": "treem_huong_trogiupxh", "ten_truong": "ho_ten",
             "loai_truong": "", "kieu_du_lieu": "varchar", "do_dai": 150, "bat_buoc": "x"},
            {"ten_bang": "treem_huong_trogiupxh", "ten_truong": "ngay_sinh",
             "loai_truong": "", "kieu_du_lieu": "date", "do_dai": 10, "bat_buoc": "x"},
            {"ten_bang": "treem_huong_trogiupxh", "ten_truong": "noi_thuongtru_ma_xa",
             "loai_truong": "", "kieu_du_lieu": "varchar", "do_dai": 10, "bat_buoc": ""},
        ]
        rep_ok = rules_validator.validate_dictionary(tables=good_tables, columns=good_cols)
        self.assertEqual(rep_ok["summary"]["violation_count"], 0)
        # Khi Q-01 chưa chốt thì CHK-12 ở trạng thái 'Chờ xác nhận'
        self.assertEqual(rep_ok["checklist"]["CHK-12"]["status"], "Chờ xác nhận")
        rep_resolved = rules_validator.validate_dictionary(tables=good_tables, columns=good_cols, resolved_q={"Q-01"})
        self.assertEqual(rep_resolved["checklist"]["CHK-12"]["status"], "Đạt")

        # Dictionary cố tình vi phạm: PK sai, ngay_ kiểu timestamp, 3NF địa chỉ, từ viết tắt tgxh
        bad_tables = [{
            "ten_bang": "TT_tgxh_tmp", "bang_nguon": "tgxh", "do_dai": 99,
            "khoa_chinh": "id", "khoa_nghiep_vu": "",
            "cach_hinh_thanh": "Hợp nhất nhiều bảng nguồn", "loai_doi_tuong": "Bảng chính",
        }]
        bad_cols = [
            {"ten_bang": "TT_tgxh_tmp", "ten_truong": "ngay_capnhat", "loai_truong": "",
             "kieu_du_lieu": "timestamp", "do_dai": 19, "bat_buoc": "Có"},
            {"ten_bang": "TT_tgxh_tmp", "ten_truong": "noi_thuongtru_ma_xa", "loai_truong": "",
             "kieu_du_lieu": "varchar", "do_dai": 10, "bat_buoc": ""},
            {"ten_bang": "TT_tgxh_tmp", "ten_truong": "noi_thuongtru_ma_tinh", "loai_truong": "",
             "kieu_du_lieu": "varchar", "do_dai": 10, "bat_buoc": ""},
        ]
        rep_bad = rules_validator.validate_dictionary(tables=bad_tables, columns=bad_cols)
        rules_hit = {v["rule"] for v in rep_bad["violations"]}
        self.assertTrue({"RULE-13", "RULE-15", "RULE-18", "RULE-20", "RULE-22", "RULE-24", "RULE-32", "RULE-40", "RULE-56"} <= rules_hit)

        # 2. Kiểm tra nhóm trường quản trị đồng bộ (RULE-48..RULE-52)
        recs = [
            {"id_banghi": "R1", "sukien": "NEW", "phienban": 1, "thoigian_capnhat": "2026-11-30T08:00:00", "ngay_capnhat": "2026-11-30"},
            {"id_banghi": "R1", "sukien": "DELETE", "phienban": 0, "thoigian_capnhat": "30/11/2026 08:00", "ngay_capnhat": ""},
        ]
        sync_rep = rules_validator.validate_sync_records(recs)
        for code in ("SYNC-ID", "SYNC-EVENT", "SYNC-VER", "SYNC-TS", "SYNC-DATE"):
            self.assertEqual(sync_rep[code]["fail"], 1, f"Phải bắt được lỗi {code}")
        pts = rules_validator.to_dq_ew_points("raw_giao_dich", str(MON), f"{MON}T06:00:00{TZ}", sync_rep, rep_bad)
        self.assertEqual(len(pts), 6)  # 5 SYNC-* + 1 DICT-RULEBOOK

    def test_T19_incident_four_state_lifecycle(self):
        e = engine.Engine()
        self.addCleanup(e.con.close)
        e.ingest({"table_name": "raw_giao_dich", "metric": "job_status", "observed_for": str(MON),
                  "collected_at": f"{MON + timedelta(days=1)}T05:52:00{TZ}", "value": 0})
        e.finalize()
        row = e.con.execute("SELECT rowid, * FROM metric_point ORDER BY rowid DESC LIMIT 1").fetchone()
        out = e.evaluate(row)
        iid = out[0]["incident_id"]
        self.assertIsNotNone(iid)
        self.assertEqual(e.con.execute("SELECT status FROM incident WHERE id=?", (iid,)).fetchone()[0], "mới")
        e.ack(iid, actor="oncall_a", note="đang kiểm tra")
        self.assertEqual(e.con.execute("SELECT status FROM incident WHERE id=?", (iid,)).fetchone()[0], "đã tiếp nhận")
        e.assign(iid, "de_long", actor="oncall_a")
        inc = e.con.execute("SELECT status, assignee FROM incident WHERE id=?", (iid,)).fetchone()
        self.assertEqual((inc["status"], inc["assignee"]), ("đã giao", "de_long"))
        e.close(iid, "đã sửa", root_cause="khởi động lại pipeline", actor="de_long")
        self.assertEqual(e.con.execute("SELECT status FROM incident WHERE id=?", (iid,)).fetchone()[0], engine.CLOSED)
        events = e.con.execute("SELECT action FROM incident_event WHERE incident_id=? ORDER BY rowid", (iid,)).fetchall()
        self.assertEqual([x[0] for x in events], ["ack", "assign", "close:đã sửa"])

    def test_T20_catalog_adapter_and_recompute_queue(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(engine.HERE) / "monitors.csv"
            dst = Path(td) / "monitors.csv"
            dst.write_text(src.read_text("utf-8"), "utf-8")
            adp = catalog.LocalCatalogAdapter(td)
            t1 = adp.suggest_monitors("bang_moi", tier=1, schema={"khoa": "BIGINT", "so_tien": "DECIMAL(18,2)", "loai_gd": "VARCHAR(20)"},
                                      key_column="khoa", segment_column="ma_tinh", has_deadline=True)
            t4 = adp.suggest_monitors("bang_nhap", tier=4, schema={"khoa": "BIGINT"})
            self.assertGreater(len(t1), len(t4))
            self.assertEqual(len(t4), 3)  # FR-01, SC, GV-02

            self.assertEqual(adp.create_or_update_monitor(t4[0]), "created")
            self.assertEqual(adp.create_or_update_monitor(t4[0]), "updated")
            self.assertTrue(adp.delete_monitor(t4[0]["monitor_id"]))

            adp.request_recompute("raw_giao_dich", "schema_change")
            adp.request_recompute("raw_giao_dich", "backfill")
            queued = adp.drain_recompute_queue()
            self.assertEqual(len(queued), 1)
            self.assertEqual(queued[0][0], "raw_giao_dich")
            self.assertEqual(len(queued[0][1]), 2)

    def test_T21_dashboard_html_and_collect_s2_queries(self):
        # 1. Kiểm tra SQL K-03/K-04/Sync từ collect_s2
        sources = json.loads((Path(engine.HERE) / "sources.json").read_text("utf-8"))
        q = dict(collect_s2.queries("raw_giao_dich", sources["raw_giao_dich"]))
        self.assertTrue({"agg", "sync_rules", "schema", "table_stats", "grants"} <= set(q))

        # 2. Kiểm tra write_run sinh dashboard.html hợp lệ
        e = engine.Engine()
        self.addCleanup(e.con.close)
        e.ingest({"table_name": "raw_giao_dich", "metric": "job_status", "observed_for": str(MON),
                  "collected_at": f"{MON + timedelta(days=1)}T05:52:00{TZ}", "value": 0})
        e.replay()
        with tempfile.TemporaryDirectory() as td:
            out = e.write_run(td, "smoke")
            dash = (out / "dashboard.html").read_text("utf-8")
            self.assertIn("DQ Early Warning", dash)
            self.assertIn("raw_giao_dich", dash)
            self.assertIn("seriesChart", dash)

    def test_T22_lineage_period_window_and_incident_separation(self):
        e = engine.Engine()
        self.addCleanup(e.con.close)
        # Sự cố gốc trên raw ngày 01/11 (chưa đóng)
        e.ingest({"table_name": "raw_giao_dich", "metric": "job_status", "observed_for": "2026-11-01",
                  "collected_at": "2026-11-02T05:00:00+07:00", "value": 0})
        # Sự cố downstream trên stg sau 20 ngày (21/11) -> KHÔNG được gắn làm con của sự cố 01/11!
        e.ingest({"table_name": "stg_giao_dich", "metric": "job_status", "observed_for": "2026-11-21",
                  "collected_at": "2026-11-22T05:00:00+07:00", "value": 0})
        e.replay()
        incs = e.con.execute("SELECT id, parent_id, table_name FROM incident ORDER BY id").fetchall()
        self.assertEqual(len(incs), 2)
        self.assertIsNone(incs[0]["parent_id"])
        self.assertIsNone(incs[1]["parent_id"], "Sự cố cách nhau 20 ngày không được gắn làm sự cố con")

    def test_T23_settle_window_blocks_statistical_allows_static(self):
        e = engine.Engine()
        self.addCleanup(e.con.close)
        # Nạp đủ 6 thứ Hai cho null_rate
        for w in range(6, 0, -1):
            d = MON - timedelta(weeks=w)
            e.ingest({"table_name": "raw_giao_dich", "column_name": "so_dinh_danh", "metric": "null_rate",
                      "observed_for": str(d), "collected_at": f"{d + timedelta(days=1)}T05:52:00{TZ}",
                      "value": 0.02, "numerator": 2e4, "denominator": 1e6})
        # Điểm mới vừa thu lúc 05:52, giờ hiện tại là 06:00 (chỉ mới qua 8 phút < settle 120 phút)
        e.ingest({"table_name": "raw_giao_dich", "column_name": "so_dinh_danh", "metric": "null_rate",
                  "observed_for": str(MON), "collected_at": f"{MON + timedelta(days=1)}T05:52:00{TZ}",
                  "value": 0.09, "numerator": 9e4, "denominator": 1e6})
        e.ingest({"table_name": "raw_giao_dich", "metric": "job_status",
                  "observed_for": str(MON), "collected_at": f"{MON + timedelta(days=1)}T05:52:00{TZ}",
                  "value": 0})
        e.replay(now=f"{MON + timedelta(days=1)}T06:00:00{TZ}")
        r_mad = e.con.execute("SELECT status, detail FROM result WHERE monitor_id='LW06.raw.so_dinh_danh.null' AND observed_for=?", (str(MON),)).fetchone()
        r_rule = e.con.execute("SELECT status FROM result WHERE monitor_id='LP01.raw.job_status' AND observed_for=?", (str(MON),)).fetchone()
        self.assertEqual(r_mad["status"], "SKIP")
        self.assertIn("settle window", r_mad["detail"])
        self.assertEqual(r_rule["status"], "FAIL", "Quy tắc tĩnh phải chạy ngay dù chưa qua settle window")

    def test_T24_maintenance_window_excludes_points(self):
        with tempfile.TemporaryDirectory() as td:
            for fname in engine.CONFIG_FILES:
                (Path(td) / fname).write_text((Path(engine.HERE) / fname).read_text("utf-8"), "utf-8")
            (Path(td) / "maintenance.csv").write_text(
                "start_date,end_date,table_name,reason\n2026-11-30,2026-12-01,raw_giao_dich,Nạp bù chủ động\n",
                encoding="utf-8",
            )
            e = engine.Engine(cfg_dir=td)
            self.addCleanup(e.con.close)
            for w in range(6, 0, -1):
                d = MON - timedelta(weeks=w)
                e.ingest({"table_name": "raw_giao_dich", "column_name": "so_dinh_danh", "metric": "null_rate",
                          "observed_for": str(d), "collected_at": f"{d + timedelta(days=1)}T05:52:00{TZ}",
                          "value": 0.02, "numerator": 2e4, "denominator": 1e6})
            e.ingest({"table_name": "raw_giao_dich", "column_name": "so_dinh_danh", "metric": "null_rate",
                      "observed_for": str(MON), "collected_at": f"{MON + timedelta(days=1)}T05:52:00{TZ}",
                      "value": 0.15, "numerator": 15e4, "denominator": 1e6})
            e.replay()
            r = e.con.execute("SELECT status, detail FROM result WHERE monitor_id='LW06.raw.so_dinh_danh.null' AND observed_for=?", (str(MON),)).fetchone()
            self.assertEqual(r["status"], "SKIP")
            self.assertIn("bảo trì", r["detail"])

    def test_POL06_UC55_overdue_and_escalation(self):
        """POL-06 (UC-55.O1–O6, SM-04.T7–T9): Kiểm tra chính xác từng mốc phút quá hạn tiếp nhận, chuyển cấp và quá hạn xử lý xong."""
        e = engine.Engine()
        try:
            # Sự cố P1 mở lúc 05:52; P4 mở cùng lúc để kiểm chứng UC-55.O6
            e.con.execute(
                "INSERT INTO incident(table_name, monitor_ids, parent_id, severity, priority, status, opened_at, first_anomaly_at, last_anomaly_for) "
                "VALUES('raw_giao_dich', '[\"LP01.raw.job_status\"]', NULL, 'Rất cao', 'P1', 'mới', '2026-12-01T05:52:00+07:00', '2026-12-01T05:52:00+07:00', '2026-11-30')"
            )
            p1_id = e.con.execute("SELECT last_insert_rowid()").fetchone()[0]
            e.con.execute(
                "INSERT INTO incident(table_name, monitor_ids, parent_id, severity, priority, status, opened_at, first_anomaly_at, last_anomaly_for) "
                "VALUES('sandbox_phan_tich', '[\"M.p4\"]', NULL, 'Thấp', 'P4', 'mới', '2026-12-01T05:52:00+07:00', '2026-12-01T05:52:00+07:00', '2026-11-30')"
            )
            p4_id = e.con.execute("SELECT last_insert_rowid()").fetchone()[0]
            e.con.commit()

            # Bước 1 (UC-55.O1): 06:22 chưa quá hạn (đúng 30 phút); 06:23 có cờ quá hạn (31 phút)
            e.refresh_incident_flags(now="2026-12-01T06:22:00+07:00")
            r1 = e.con.execute("SELECT overdue, escalated, status FROM incident WHERE id=?", (p1_id,)).fetchone()
            self.assertEqual((r1["overdue"], r1["escalated"], r1["status"]), (0, 0, "mới"))

            e.refresh_incident_flags(now="2026-12-01T06:23:00+07:00")
            r2 = e.con.execute("SELECT overdue, escalated, status FROM incident WHERE id=?", (p1_id,)).fetchone()
            self.assertEqual((r2["overdue"], r2["escalated"], r2["status"]), (1, 0, "mới"))

            # Bước 2 (UC-55.O2, SM-04.T9): 06:53 chuyển cấp; to=null nên chỉ đánh dấu & ghi lịch sử, KHÔNG gửi thông báo
            notif_before = e.con.execute("SELECT COUNT(*) FROM notification").fetchone()[0]
            e.refresh_incident_flags(now="2026-12-01T06:53:00+07:00")
            r3 = e.con.execute("SELECT overdue, escalated, escalated_to, status FROM incident WHERE id=?", (p1_id,)).fetchone()
            self.assertEqual((r3["overdue"], r3["escalated"], r3["escalated_to"], r3["status"]), (1, 1, None, "mới"))
            esc_evts = e.con.execute("SELECT * FROM incident_event WHERE incident_id=? AND action='escalate'", (p1_id,)).fetchall()
            self.assertEqual(len(esc_evts), 1)
            self.assertEqual(e.con.execute("SELECT COUNT(*) FROM notification").fetchone()[0], notif_before)

            # Bước 3 (UC-55.O3): tiếp nhận lúc 07:00; kiểm tra lúc 07:05 cờ quá hạn được gỡ
            e.ack(p1_id, actor="ops", at="2026-12-01T07:00:00+07:00")
            e.refresh_incident_flags(now="2026-12-01T07:05:00+07:00")
            r4 = e.con.execute("SELECT overdue, status FROM incident WHERE id=?", (p1_id,)).fetchone()
            self.assertEqual((r4["overdue"], r4["status"]), (0, "đã tiếp nhận"))

            # Bước 4 (UC-55.O4, UC-55.O5): 09:52 (240p) chưa quá hạn; 09:53 (241p) bật cờ quá hạn dù đã tiếp nhận, không tự đóng
            e.refresh_incident_flags(now="2026-12-01T09:52:00+07:00")
            self.assertEqual(e.con.execute("SELECT overdue FROM incident WHERE id=?", (p1_id,)).fetchone()[0], 0)
            e.refresh_incident_flags(now="2026-12-01T09:53:00+07:00")
            r5 = e.con.execute("SELECT overdue, status FROM incident WHERE id=?", (p1_id,)).fetchone()
            self.assertEqual((r5["overdue"], r5["status"]), (1, "đã tiếp nhận"))

            # UC-55.O6: P4 không bao giờ mang cờ quá hạn hay chuyển cấp
            p4 = e.con.execute("SELECT overdue, escalated FROM incident WHERE id=?", (p4_id,)).fetchone()
            self.assertEqual((p4["overdue"], p4["escalated"]), (0, 0))
        finally:
            e.con.close()

    def test_POL07_UC17_source_limits(self):
        """POL-07 (UC-17.O3–O5): Tối đa 2 truy vấn đồng thời, ưu tiên Tier 1, hủy truy vấn quá timeout kèm log, bỏ Tier 4 khi thiếu tài nguyên."""
        import threading
        import time
        import db_adapters

        e = engine.Engine()
        try:
            pol_limits = e.d["source_limits"]
            self.assertEqual(pol_limits["default"]["statement_timeout_s"], 300)
            self.assertEqual(pol_limits["default"]["max_concurrent"], 2)

            # Dialect timeout SQL & driver-level timeout kwargs (đúng cú pháp từng loại CSDL)
            self.assertEqual(db_adapters.get_adapter("postgresql").statement_timeout_sql(300), "SET statement_timeout = 300000")
            self.assertEqual(db_adapters.get_adapter("clickhouse").statement_timeout_sql(300), "SET max_execution_time = 300")
            self.assertIsNone(db_adapters.get_adapter("mysql_singlestore").statement_timeout_sql(300))
            self.assertEqual(db_adapters.get_adapter("mysql_singlestore").driver_timeout_kwargs(300)["read_timeout"], 300)
            self.assertIsNone(db_adapters.get_adapter("oracle").statement_timeout_sql(300))
            self.assertEqual(db_adapters.get_adapter("oracle").driver_timeout_kwargs(300)["call_timeout"], 300000)
            self.assertIsNone(db_adapters.get_adapter("sqlserver").statement_timeout_sql(300))
            self.assertEqual(db_adapters.get_adapter("sqlserver").driver_timeout_kwargs(300)["timeout"], 300)

            # UC-17.O3: kiểm chứng thứ tự ưu tiên Tier 1 -> Tier 2 -> Tier 4 tất định (max_concurrent=1)
            # và trần tối đa 2 truy vấn đồng thời (max_concurrent=2)
            barrier_log = []
            lock = threading.Lock()

            def make_fn(name):
                def _fn(timeout_s):
                    time.sleep(0.03)
                    with lock:
                        barrier_log.append((name, timeout_s))
                    return 1
                return _fn

            tasks = [
                {"table_name": "tbl_t4", "tier": 4, "fn": make_fn("tbl_t4")},
                {"table_name": "tbl_t2", "tier": 2, "fn": make_fn("tbl_t2")},
                {"table_name": "tbl_t1", "tier": 1, "fn": make_fn("tbl_t1")},
            ]
            serial_limits = {**pol_limits, "default": {**pol_limits["default"], "max_concurrent": 1}}
            res_order = db_adapters.run_with_source_limits(tasks, serial_limits, source_name="src_a", resource_constrained=False)
            self.assertEqual(res_order["start_order"], ["tbl_t1", "tbl_t2", "tbl_t4"], "Thứ tự ưu tiên phải là Tier 1 -> Tier 2 -> Tier 4")

            res = db_adapters.run_with_source_limits(tasks, pol_limits, source_name="src_a", resource_constrained=False)
            self.assertLessEqual(res["max_observed_concurrent"], 2)
            self.assertIn("tbl_t1", res["start_order"][:2], "Tier 1 phải nằm trong nhóm chạy đầu tiên")
            self.assertEqual(res["start_order"][-1], "tbl_t4", "Tier 4 phải chờ sau Tier 1 và Tier 2")

            # UC-17.O4: truy vấn quá hạn (gồm cả TimeoutError lẫn ngoại lệ từ driver CSDL) bị hủy, ghi collection_error và không sinh điểm
            class _FakePgTimeout(Exception):
                pass

            def slow_fail(timeout_s):
                raise TimeoutError(f"Quá {int(timeout_s)}s")

            def driver_timeout_fail(timeout_s):
                raise _FakePgTimeout("canceling statement due to statement timeout")

            res_to = db_adapters.run_with_source_limits(
                [
                    {"table_name": "raw_giao_dich", "tier": 1, "fn": slow_fail},
                    {"table_name": "stg_giao_dich", "tier": 1, "fn": driver_timeout_fail},
                ],
                pol_limits,
                source_name="src_a",
                error_sink=lambda rec: e.log_collection_error("src_a", rec["table_name"], "2026-12-01", rec["reason"], rec["detail"]),
            )
            self.assertEqual(len(res_to["errors"]), 2)
            self.assertTrue(all(err["reason"] == "statement_timeout" for err in res_to["errors"]))
            err_rows = e.con.execute("SELECT * FROM collection_error WHERE table_name IN ('raw_giao_dich','stg_giao_dich')").fetchall()
            self.assertEqual(len(err_rows), 2)
            self.assertEqual(e.con.execute("SELECT COUNT(*) FROM metric_point WHERE table_name='raw_giao_dich'").fetchone()[0], 0)

            # UC-17.O5: khi thiếu tài nguyên, bỏ qua Tier 4 kèm bản ghi lý do
            res_c = db_adapters.run_with_source_limits(
                tasks, pol_limits, source_name="src_a", resource_constrained=True,
                error_sink=lambda rec: e.log_collection_error("src_a", rec["table_name"], "2026-12-01", rec["reason"], rec["detail"]),
            )
            self.assertEqual([s["table_name"] for s in res_c["skipped"]], ["tbl_t4"])
            self.assertEqual(res_c["skipped"][0]["reason"], "skip_tier4_when_constrained")
            self.assertNotIn("tbl_t4", res_c["start_order"])
            skip_rows = e.con.execute("SELECT * FROM collection_error WHERE table_name='tbl_t4' AND reason='skip_tier4_when_constrained'").fetchall()
            self.assertEqual(len(skip_rows), 1)
        finally:
            e.con.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
