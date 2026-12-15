"""Bộ test luồng xử lý live_lab & engine theo KE_HOACH_SUA_LOI.md (FIX-01..FIX-08)."""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dq_ew"))
sys.path.insert(0, str(ROOT / "live_lab"))

import engine

TZ_VN = timezone(timedelta(hours=7))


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
