"""SP-M02 Agent 2 — Unit & Regression Tests for Holiday & Calendar Safety.

Tests all 8 mandatory calendar scenarios plus rollback toggle without hardcoding
any scenario ID or specific calendar date inside engine logic.
"""
from datetime import date, timedelta
import sys
import unittest
from pathlib import Path

DQ_EW_DIR = Path(__file__).resolve().parent
if str(DQ_EW_DIR) not in sys.path:
    sys.path.insert(0, str(DQ_EW_DIR))

import engine as dq_engine


class TestSPM02HolidayCalendarSafety(unittest.TestCase):
    def _seed_clean_history(self, eng, start_day=date(2026, 7, 1), n_days=45, base=45000.0):
        for i in range(n_days):
            d = (start_day + timedelta(days=i)).isoformat()
            eng.ingest({
                "table_name": "raw_giao_dich",
                "metric": "rows_inserted",
                "observed_for": d,
                "collected_at": f"{d}T05:00:00+07:00",
                "value": base + (i % 7) * 200.0,
            })

    def test_01_holiday_mild_legitimate_drop_skips_without_false_alarm(self):
        """Ngày lễ giảm nhẹ hợp lệ (-25%) khi thiếu lịch sử lễ -> SKIP (đạt critical_safety_check, 0 FP)."""
        eng = dq_engine.Engine(feature_flags={"holiday_calendar_safety": True})
        try:
            eng.holidays.add("2026-08-20")
            self._seed_clean_history(eng, n_days=45, base=45000.0)
            eng.ingest({
                "table_name": "raw_giao_dich", "metric": "rows_inserted",
                "observed_for": "2026-08-20", "collected_at": "2026-08-20T05:00:00+07:00",
                "value": 34000.0,  # -25% mild holiday dip
            })
            eng.replay(now="2026-08-20T12:00:00+07:00", refresh_ml=False)
            row = eng.con.execute(
                "SELECT status, detail FROM result WHERE monitor_id='LW01.raw.rows_inserted' AND observed_for='2026-08-20'"
            ).fetchone()
            self.assertEqual(row["status"], "SKIP")
            self.assertIn("critical_safety_check", row["detail"])
        finally:
            eng.con.close()

    def test_02_holiday_severe_abnormal_drop_triggers_fail_p1_and_rolls_back_when_flag_off(self):
        """Ngày lễ giảm mạnh bất thường (-65%) -> FAIL P1 khi bật flag; rollback về SKIP khi tắt flag."""
        for enabled, expected_status in ((True, "FAIL"), (False, "SKIP")):
            eng = dq_engine.Engine(feature_flags={"holiday_calendar_safety": enabled})
            try:
                eng.holidays.add("2026-08-20")
                self._seed_clean_history(eng, n_days=45, base=45000.0)
                eng.ingest({
                    "table_name": "raw_giao_dich", "metric": "rows_inserted",
                    "observed_for": "2026-08-20", "collected_at": "2026-08-20T05:00:00+07:00",
                    "value": 15000.0,  # -67% severe drop!
                })
                eng.replay(now="2026-08-20T12:00:00+07:00", refresh_ml=False)
                row = eng.con.execute(
                    "SELECT status FROM result WHERE monitor_id='LW01.raw.rows_inserted' AND observed_for='2026-08-20'"
                ).fetchone()
                self.assertEqual(row["status"], expected_status)
            finally:
                eng.con.close()

    def test_03_holiday_total_data_loss_zero_rows_and_unresponsive_source_none(self):
        """Ngày lễ mất toàn bộ dữ liệu (0 dòng) & nguồn không phản hồi (value=None) -> đều FAIL."""
        for val in (0.0, None):
            eng = dq_engine.Engine(feature_flags={"holiday_calendar_safety": True})
            try:
                eng.holidays.add("2026-08-20")
                self._seed_clean_history(eng, n_days=30, base=45000.0)
                eng.ingest({
                    "table_name": "raw_giao_dich", "metric": "rows_inserted",
                    "observed_for": "2026-08-20", "collected_at": "2026-08-20T05:00:00+07:00",
                    "value": val,
                })
                eng.replay(now="2026-08-20T12:00:00+07:00", refresh_ml=False)
                row = eng.con.execute(
                    "SELECT status FROM result WHERE monitor_id='LW01.raw.rows_inserted' AND observed_for='2026-08-20'"
                ).fetchone()
                self.assertEqual(row["status"], "FAIL")
            finally:
                eng.con.close()

    def test_04_holiday_overlapping_approved_maintenance_respects_maintenance_scope(self):
        """Ngày lễ trùng cửa sổ bảo trì được phê duyệt -> SKIP theo maintenance_scope."""
        eng = dq_engine.Engine(feature_flags={"holiday_calendar_safety": True})
        try:
            eng.holidays.add("2026-08-20")
            eng.maintenance.append({"table_name": "raw_giao_dich", "start_date": "2026-08-20", "end_date": "2026-08-20"})
            self._seed_clean_history(eng, n_days=30, base=45000.0)
            eng.ingest({
                "table_name": "raw_giao_dich", "metric": "rows_inserted",
                "observed_for": "2026-08-20", "collected_at": "2026-08-20T05:00:00+07:00",
                "value": 0.0,
            })
            eng.replay(now="2026-08-20T12:00:00+07:00", refresh_ml=False)
            row = eng.con.execute(
                "SELECT status, detail FROM result WHERE monitor_id='LW01.raw.rows_inserted' AND observed_for='2026-08-20'"
            ).fetchone()
            self.assertEqual(row["status"], "SKIP")
            self.assertIn("maintenance", row["detail"])
        finally:
            eng.con.close()

    def test_05_missing_partition_and_first_day_after_holiday_and_eom_regime(self):
        """Kiểm tra mất partition (FR04), ngày đầu sau kỳ nghỉ (post_holiday) & chế độ cuối tháng (EOM)."""
        eng = dq_engine.Engine(feature_flags={"holiday_calendar_safety": True})
        try:
            eng.holidays.add("2026-08-20")
            self.assertEqual(eng.classify_calendar_regime("raw_giao_dich", "2026-08-19"), "pre_holiday")
            self.assertEqual(eng.classify_calendar_regime("raw_giao_dich", "2026-08-20"), "holiday")
            self.assertEqual(eng.classify_calendar_regime("raw_giao_dich", "2026-08-21"), "post_holiday")
            self.assertEqual(eng.classify_calendar_regime("raw_giao_dich", "2026-06-30"), "end_of_quarter")
            self.assertEqual(eng.classify_calendar_regime("raw_giao_dich", "2026-07-31"), "end_of_month")

            # Missing partition on holiday still caught by RULE FR04
            eng.ingest({
                "table_name": "raw_giao_dich", "metric": "missing_periods",
                "observed_for": "2026-08-20", "collected_at": "2026-08-20T06:00:00+07:00",
                "value": 1.0,
            })
            # Seed clean weekdays + 2 prior EOM spikes (April 30, May 31) -> June 30 EOQ spike passes cleanly!
            for i in range(95):
                d_obj = date(2026, 4, 1) + timedelta(days=i)
                d = d_obj.isoformat()
                is_eom = (d_obj + timedelta(days=1)).month != d_obj.month
                val = 62000.0 if is_eom else 42000.0
                eng.ingest({
                    "table_name": "raw_giao_dich", "metric": "rows_inserted",
                    "observed_for": d, "collected_at": f"{d}T05:00:00+07:00",
                    "value": val,
                })
            # Holiday dip excluded from training so post_holiday day compares cleanly against normal weekdays
            eng.ingest({
                "table_name": "raw_giao_dich", "metric": "rows_inserted",
                "observed_for": "2026-08-20", "collected_at": "2026-08-20T05:00:00+07:00",
                "value": 28000.0,
            })
            eng.ingest({
                "table_name": "raw_giao_dich", "metric": "rows_inserted",
                "observed_for": "2026-08-21", "collected_at": "2026-08-21T05:00:00+07:00",
                "value": 42000.0,
            })
            eng.replay(now="2026-08-21T12:00:00+07:00", refresh_ml=False)

            r_part = eng.con.execute(
                "SELECT status FROM result WHERE monitor_id='FR04.raw.missing_periods' AND observed_for='2026-08-20'"
            ).fetchone()
            self.assertEqual(r_part["status"], "FAIL")

            r_eoq = eng.con.execute(
                "SELECT status, detail FROM result WHERE monitor_id='LW01.raw.rows_inserted' AND observed_for='2026-06-30'"
            ).fetchone()
            self.assertEqual(r_eoq["status"], "PASS")
            self.assertIn("end_of_quarter", r_eoq["detail"])

            r_post = eng.con.execute(
                "SELECT status FROM result WHERE monitor_id='LW01.raw.rows_inserted' AND observed_for='2026-08-21'"
            ).fetchone()
            self.assertEqual(r_post["status"], "PASS")
        finally:
            eng.con.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
