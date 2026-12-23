"""SP-M02 Agent 4 — Unit & Regression Tests for Calendar Seasonality, CUSUM Recovery & Schema Contracts."""
import json
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

DQ_EW_DIR = Path(__file__).resolve().parent
REPO_ROOT = DQ_EW_DIR.parent
for _p in (str(DQ_EW_DIR), str(REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import detect
import engine as dq_engine
from benchmarks.early_warning.generators import generate_ar1_seasonal_series


class TestSPM02SeasonalityDriftSchema(unittest.TestCase):
    def test_01_holt_winters_calendar_aligned_eliminates_missing_day_phase_shift_fp(self):
        """S18: Khuyết 1 ngày thứ Sáu không gây lệch pha t%7 khi bật calendar_aligned; vẫn phân biệt missing vs 0."""
        s = generate_ar1_seasonal_series(
            seed=7 + 112, n_days=45, base_level=15000.0, daily_trend=180.0, noise_rel=0.025,
            dow_factors={0: 1.25, 1: 1.15, 2: 1.10, 3: 1.05, 4: 1.15, 5: 0.65, 6: 0.55},
        )
        gapped = [x for i, x in enumerate(s) if i != 34]
        fp_legacy = 0
        fp_cal = 0
        for idx in range(36, len(gapped)):
            vals = [x["value"] for x in gapped[:idx]]
            dts = [x["day"] for x in gapped[:idx]]
            st_leg, *_ = detect.holt_winters_band(vals, gapped[idx]["value"], 3.5, 2.5, 7)
            st_cal, *_ = detect.holt_winters_band(vals, gapped[idx]["value"], 3.5, 2.5, 7, dates=dts, target_date=gapped[idx]["day"])
            if st_leg in ("WARN", "FAIL"):
                fp_legacy += 1
            if st_cal in ("WARN", "FAIL"):
                fp_cal += 1
        self.assertGreater(fp_legacy, 0)
        self.assertEqual(fp_cal, 0, "Calendar-aligned HW must eliminate missing-day phase-shift FPs")

        # Value == 0.0 on a real observation MUST still be detected as FAIL (distinct from missing!)
        st_zero, *_ = detect.holt_winters_band(
            [x["value"] for x in gapped[:40]], 0.0, 3.5, 2.5, 7,
            dates=[x["day"] for x in gapped[:40]], target_date=gapped[40]["day"],
        )
        self.assertEqual(st_zero, "FAIL")

    def test_02_stl_oos_sigma_eliminates_s20_seed7_pre_anomaly_fps_while_keeping_tp(self):
        """S20: STL với walk-forward OOS σ giảm 3 pre-anomaly FP trên seed 7 xuống 0 mà vẫn bắt TP ngày 42."""
        s = generate_ar1_seasonal_series(seed=7 + 113, n_days=45, base_level=22000.0, daily_trend=60.0, noise_rel=0.03)
        s[41]["value"] *= 0.62
        pre_fp_oos = 0
        tp_oos = 0
        for idx in range(36, len(s)):
            vals = [x["value"] for x in s[:idx]]
            dts = [x["day"] for x in s[:idx]]
            st_oos, *_ = detect.stl_band(vals, s[idx]["value"], 3.5, 2.5, 7, dates=dts, target_date=s[idx]["day"], oos_sigma=True)
            if idx < 41 and st_oos in ("WARN", "FAIL"):
                pre_fp_oos += 1
            elif idx == 41 and st_oos in ("WARN", "FAIL"):
                tp_oos += 1
        self.assertEqual(pre_fp_oos, 0)
        self.assertEqual(tp_oos, 1)

    def test_03_cusum_recovery_resets_after_clean_streak_without_auto_learning_prolonged_drift(self):
        """S45 & S47: CUSUM phục hồi sau 3 kỳ sạch liên tiếp, nhưng KHÔNG tự học drift kéo dài thành bình thường."""
        # Drift for 10 periods (+2 sigma), then clean recovery for 5 periods (0 sigma)
        res_drift = [2.0] * 10
        res_recover = res_drift + [0.0] * 5
        _, br_legacy_rec = detect.cusum(res_recover, sigma=1.0, k=0.5, h=5.0)
        _, br_new_drift = detect.cusum(res_drift, sigma=1.0, k=0.5, h=5.0, recovery_reset_n=3, decay_factor=0.5)
        sc_new_rec, br_new_rec = detect.cusum(res_recover, sigma=1.0, k=0.5, h=5.0, recovery_reset_n=3, decay_factor=0.5)
        self.assertTrue(br_legacy_rec)
        self.assertTrue(br_new_drift, "Must still breach during active drift")
        self.assertFalse(br_new_rec, "Must recover cleanly after 3 clean periods")
        self.assertEqual(sc_new_rec, 0.0)

        # Prolonged sustained drift (25 periods) MUST stay breached (never auto-learned without business approval!)
        _, br_prolonged = detect.cusum([2.0] * 25, sigma=1.0, k=0.5, h=5.0, recovery_reset_n=3, decay_factor=0.5)
        self.assertTrue(br_prolonged)

    def test_04_schema_contract_classification_covers_all_7_change_types(self):
        """S24: Phân biệt đủ 7 loại thay đổi schema/quyền, không mặc định mọi additive đều an toàn."""
        base = {"id": "bigint", "so_tien": "decimal(18,2)", "ma_tinh": "varchar(4)"}

        # 1. Added nullable under backward_compatible -> PASS (non_breaking_additive_nullable)
        st1, d1 = detect.classify_schema_diff(base, {**base, "ghi_chu": "varchar(255)"})
        self.assertEqual(st1, "PASS")
        self.assertEqual(d1["classification"], "non_breaking_additive_nullable")

        # 2. Added REQUIRED (NOT NULL without default) -> FAIL (breaking!)
        st2, d2 = detect.classify_schema_diff(base, {**base, "ma_don_vi": "varchar(16) NOT NULL"})
        self.assertEqual(st2, "FAIL")
        self.assertEqual(d2["added_required"], ["ma_don_vi"])

        # 3. Added nullable on STRICT data contract -> FAIL (contract_violation!)
        st3, d3 = detect.classify_schema_diff(base, {**base, "ghi_chu": "varchar(255)"}, has_strict_contract=True)
        self.assertEqual(st3, "FAIL")
        self.assertEqual(d3["classification"], "contract_violation")

        # 4. Removed column -> FAIL
        st4, _ = detect.classify_schema_diff(base, {"id": "bigint", "so_tien": "decimal(18,2)"})
        self.assertEqual(st4, "FAIL")

        # 5. Type changed -> FAIL
        st5, _ = detect.classify_schema_diff(base, {**base, "so_tien": "varchar(64)"})
        self.assertEqual(st5, "FAIL")

        # 6. Renamed column (removed + added same type) -> FAIL
        st6, d6 = detect.classify_schema_diff(base, {"id": "bigint", "so_tien": "decimal(18,2)", "province_code": "varchar(4)"})
        self.assertEqual(st6, "FAIL")
        self.assertTrue(len(d6["renamed"]) == 1)

        # 7. Grant snapshot change -> ALWAYS FAIL (security!)
        st7, d7 = detect.classify_schema_diff({"u1": "SELECT"}, {"u1": "SELECT", "u2": "SELECT"}, metric="grant_snapshot")
        self.assertEqual(st7, "FAIL")
        self.assertEqual(d7["classification"], "grant_changed")

    def test_05_engine_schema_flag_and_instant_rollback(self):
        base = {"id": "bigint", "so_tien": "decimal(18,2)"}
        add_null = {**base, "ghi_chu": "varchar(255)"}
        for enabled, expected in ((True, "PASS"), (False, "FAIL")):
            eng = dq_engine.Engine(feature_flags={"schema_contract_classification": enabled})
            try:
                eng.ingest({"table_name": "raw_giao_dich", "metric": "schema_snapshot", "observed_for": "2026-08-10", "collected_at": "2026-08-10T05:00:00+07:00", "payload": base})
                eng.ingest({"table_name": "raw_giao_dich", "metric": "schema_snapshot", "observed_for": "2026-08-11", "collected_at": "2026-08-11T05:00:00+07:00", "payload": add_null})
                eng.replay(now="2026-08-11T12:00:00+07:00", refresh_ml=False)
                row = eng.con.execute("SELECT status, detail FROM result WHERE monitor_id='SC.raw.schema' AND observed_for='2026-08-11'").fetchone()
                self.assertEqual(row["status"], expected)
                if enabled:
                    self.assertEqual(json.loads(row["detail"])["classification"], "non_breaking_additive_nullable")
            finally:
                eng.con.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
