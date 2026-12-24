"""12 test chốt PoC. Chạy: python -m unittest test_doc -v"""
import json
import unittest
from datetime import date, timedelta

import detect
import engine
import simulate

MON = date(2026, 11, 30)  # thứ Hai, như ví dụ 2 của tài liệu
TZ = "+07:00"


def push(e, table, metric, day, value, column="", segment="", hh=5, mm=52, **kw):
    e.ingest({"table_name": table, "column_name": column, "metric": metric, "segment_key": segment,
              "observed_for": str(day), "collected_at": f"{day + timedelta(days=1)}T{hh:02d}:{mm:02d}:00{TZ}",
              "value": value, **kw})
    e.finalize()
    row = e.con.execute("SELECT rowid, * FROM metric_point ORDER BY rowid DESC LIMIT 1").fetchone()
    return e.evaluate(row)


def res(out, mid):
    return next(r for r in out if r["monitor_id"] == mid)


NULL_HIST = [1.84, 1.86, 2.00, 2.06, 2.20, 2.22]  # % — cho đúng trung vị 2,03 và MAD 0,17


def null_history(e, n=6):
    for i, v in enumerate(NULL_HIST[:n]):
        push(e, "raw_giao_dich", "null_rate", MON - timedelta(weeks=n - i), v / 100, "so_dinh_danh",
             numerator=v * 1e4, denominator=1e6)


class Doc(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.full = engine.Engine()
        cls.addClassCleanup(cls.full.con.close)
        simulate.simulate(cls.full, inject="all")
        cls.full.replay(auto_label=True)
        cls.s_full = cls.full.summary()
        cls.clean = engine.Engine()
        cls.addClassCleanup(cls.clean.con.close)
        simulate.simulate(cls.clean, inject="none")
        cls.clean.replay(auto_label=True)
        cls.s_clean = cls.clean.summary()

    def test_T1_mad_vi_du_2(self):
        status, m, s, lo, hi, z = detect.mad_band(NULL_HIST, 7.30, 3.5, 2.5)
        self.assertAlmostEqual(m, 2.03, places=2)
        self.assertAlmostEqual(st_mad(NULL_HIST), 0.17, places=2)
        self.assertAlmostEqual(lo, 1.15, delta=0.01)
        self.assertAlmostEqual(hi, 2.91, delta=0.01)
        self.assertAlmostEqual(z, 20.9, delta=0.1)
        self.assertEqual(status, "FAIL")
        e = engine.Engine()
        self.addCleanup(e.con.close)
        null_history(e)
        r = res(push(e, "raw_giao_dich", "null_rate", MON, 0.073, "so_dinh_danh", numerator=73e3, denominator=1e6),
                "LW06.raw.so_dinh_danh.null")
        self.assertEqual(r["status"], "FAIL")

    def test_T2_eta_vi_du_1(self):
        e = engine.Engine()
        self.addCleanup(e.con.close)
        night = MON + timedelta(days=1)
        out = []
        for hhmm, loaded, rate in (("01:30", 10.08e6, 8400), ("02:30", 37.8e6, 6700), ("03:30", 63e6, 7100)):
            e.ingest({"table_name": "raw_giao_dich", "metric": "load_progress", "observed_for": str(MON),
                      "collected_at": f"{night}T{hhmm}:00{TZ}", "value": loaded,
                      "payload": {"rate": rate, "expected_total": 126e6}})
            row = e.con.execute("SELECT rowid, * FROM metric_point ORDER BY rowid DESC LIMIT 1").fetchone()
            out.append(res(e.evaluate(row), "LW04.raw.eta"))
        for r, late in zip(out, (20, 69, 58)):  # ETA 05:20, 06:09, 05:58 so với hạn 05:00
            self.assertEqual(r["status"], "WARN")
            self.assertAlmostEqual(r["score"], late, delta=2)
        self.assertIsNone(out[0]["incident_id"])
        self.assertIsNotNone(out[1]["incident_id"])
        self.assertEqual(out[1]["incident_id"], out[2]["incident_id"])

    def test_T3_lao_cai(self):
        import math
        c = self.full.con
        lao = c.execute("SELECT status, incident_id, value FROM result WHERE monitor_id='LW02.raw.segment_tinh' "
                        "AND segment_key='Lào Cai' AND injected=1 ORDER BY observed_for").fetchall()
        self.assertEqual(len(lao), 7)
        self.assertTrue(all(r["value"] == 0 and r["status"] == "FAIL" for r in lao))
        # FIX-01 / QF-01: cửa sổ gắn tối đa tính từ first_anomaly_at (mặc định = attach_periods)
        max_att = self.full.d.get("max_attach_periods", self.full.d["attach_periods"])
        expected_incs = math.ceil(7 / (int(max_att) + 1))
        self.assertEqual(len({r["incident_id"] for r in lao}), expected_incs)
        day1 = c.execute("SELECT MIN(observed_for) FROM metric_point WHERE injected=1 AND segment_key='Lào Cai'").fetchone()[0]
        tot = c.execute("SELECT status FROM result WHERE monitor_id='LW01.raw.rows_inserted' AND observed_for=?", (day1,)).fetchone()
        self.assertNotEqual(tot[0], "FAIL", "ngày 1: tổng toàn bảng giảm ~1,5% nằm trong dao động, chỉ LW-02 bắt được")

    def test_T4_psi(self):
        self.assertAlmostEqual(detect.psi({"a": 45, "b": 35, "c": 20}, {"a": 60, "b": 30, "c": 10}), 0.120, delta=0.005)
        e = engine.Engine()
        self.addCleanup(e.con.close)
        for w in range(4, 0, -1):
            push(e, "raw_giao_dich", "category_distribution", MON - timedelta(weeks=w), None, "loai_giao_dich",
                 payload={"a": 60, "b": 30, "c": 10})
        r = res(push(e, "raw_giao_dich", "category_distribution", MON, None, "loai_giao_dich",
                     payload={"a": 45, "b": 35, "c": 20}), "LW09.raw.loai_giao_dich.psi")
        self.assertEqual(r["status"], "WARN")

    def test_T5_cusum_drift(self):
        n = self.full.con.execute("SELECT COUNT(*) FROM result WHERE monitor_id='LW07.raw.so_dien_thoai.null_cusum' "
                                  "AND injected=3 AND status='WARN'").fetchone()[0]
        self.assertGreater(n, 0)

    def test_T6_close_excludes(self):
        e = engine.Engine()
        self.addCleanup(e.con.close)
        null_history(e)
        before, _ = e.history(e.mon_by_id["LW06.raw.so_dinh_danh.null"],
                              {"table_name": "raw_giao_dich", "column_name": "so_dinh_danh", "metric": "null_rate",
                               "segment_key": "", "observed_for": str(MON), "value": 0})
        r = res(push(e, "raw_giao_dich", "null_rate", MON, 0.073, "so_dinh_danh", numerator=73e3, denominator=1e6),
                "LW06.raw.so_dinh_danh.null")
        e.close(r["incident_id"], "đã sửa")
        after, _ = e.history(e.mon_by_id["LW06.raw.so_dinh_danh.null"],
                             {"table_name": "raw_giao_dich", "column_name": "so_dinh_danh", "metric": "null_rate",
                              "segment_key": "", "observed_for": str(MON + timedelta(weeks=1)), "value": 0})
        self.assertEqual(before, after)

    def test_T7_lineage(self):
        e = engine.Engine()
        self.addCleanup(e.con.close)
        raw = res(push(e, "raw_giao_dich", "job_status", MON, 0), "LP01.raw.job_status")
        stg = res(push(e, "stg_giao_dich", "job_status", MON, 0), "LP01.stg.job_status")
        mart = res(push(e, "mart_bao_cao_ngay", "recon_diff", MON, 0.03, "so_tien", hh=6, mm=10), "DQ06.mart.recon_so_tien")
        par = dict(e.con.execute("SELECT id, parent_id FROM incident").fetchall())
        self.assertIsNone(par[raw["incident_id"]])
        self.assertEqual(par[stg["incident_id"]], raw["incident_id"])
        self.assertEqual(par[mart["incident_id"]], raw["incident_id"])
        self.assertEqual(e.con.execute("SELECT COUNT(*) FROM notification").fetchone()[0], 1)

    def test_T8_coverage(self):
        mets = {m["met_id"] for m in self.full.monitors}
        self.assertTrue({f"MET-{i:02d}" for i in range(1, 32)} | {"LOAD_PROGRESS"} <= mets)
        missed = [x["label"] for x in self.s_full["per_episode"] if x["detected_at"] is None]
        self.assertEqual(missed, [])

    def test_T9_clean_fp(self):
        self.assertLessEqual(self.s_clean["fp_fail_rate"], self.clean.d["fp_tolerance"])

    def test_T10_tier(self):
        e = self.full
        self.assertEqual({t: r["tier"] for t, r in e.tables.items() if t != "_engine"},
                         {"raw_giao_dich": 1, "stg_giao_dich": 1, "mart_bao_cao_ngay": 1, "dim_dvhc": 2,
                          "log_truy_cap": 3, "sandbox_phan_tich": 4})
        sb = [m for m in e.monitors if m["table_name"] == "sandbox_phan_tich"]
        self.assertTrue(sb and all(m["method"] != "MAD" for m in sb))
        self.assertIn("LW06.sandbox.so_dinh_danh.null", [m["monitor_id"] for m in e.inactive])

    def test_T11_shadow(self):
        e = engine.Engine()
        self.addCleanup(e.con.close)
        null_history(e, 3)
        r = res(push(e, "raw_giao_dich", "null_rate", MON, 0.073, "so_dinh_danh", numerator=73e3, denominator=1e6),
                "LW06.raw.so_dinh_danh.null")
        self.assertEqual((r["status"], r["mode"], r["incident_id"]), ("SKIP", "SHADOW", None))

    def test_T12_schema_reset(self):
        e = engine.Engine()
        self.addCleanup(e.con.close)
        null_history(e)
        cols = dict(simulate.SCHEMA_RAW)
        push(e, "raw_giao_dich", "schema_snapshot", MON - timedelta(days=1), None, hh=5, mm=30, payload=cols)
        r = res(push(e, "raw_giao_dich", "schema_snapshot", MON, None, hh=5, mm=30,
                     payload={**cols, "so_dinh_danh": "VARCHAR(20)"}), "SC.raw.schema")
        self.assertEqual(r["status"], "FAIL")
        self.assertIn("so_dinh_danh", json.loads(r["detail"])["changed"])
        self.assertEqual(e.state("LW06.raw.so_dinh_danh.null")[1], str(MON))
        n = res(push(e, "raw_giao_dich", "null_rate", MON, 0.073, "so_dinh_danh", numerator=73e3, denominator=1e6),
                "LW06.raw.so_dinh_danh.null")
        self.assertEqual((n["status"], n["mode"]), ("SKIP", "SHADOW"))
        e.close(r["incident_id"], "thay đổi có chủ đích")
        self.assertEqual(e.state("SC.raw.schema")[1], str(MON))


def st_mad(xs):
    import statistics as st
    m = st.median(xs)
    return st.median(abs(x - m) for x in xs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
