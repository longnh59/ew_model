"""SP-10 Agent 4 (F-88 HIGH): Kiểm thử toàn bộ 7 trạng thái & 6 cổng xác minh phục hồi."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT / "datamind_deploy"), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from sp10_recovery_verifier import RecoveryState, verify_incident_recovery


class TestSP10RecoveryVerifierF88(unittest.TestCase):
    def setUp(self):
        self.orig_freshness = {
            "observed_for": "2026-10-03",
            "partition_date": "2026-10-03",
            "watermark": "2026-10-03T07:50:00+07:00",
            "observed_value": 110.0,
        }

    def test_01_all_seven_recovery_states_and_six_gates(self):
        # 1. SOURCE_UNAVAILABLE
        r1 = verify_incident_recovery(
            original_evidence=self.orig_freshness,
            remeasure_observation={"source_available": False, "status": "UNAVAILABLE"},
        )
        self.assertEqual(r1["recovery_state"], RecoveryState.SOURCE_UNAVAILABLE)
        self.assertFalse(r1["can_manual_close"])
        self.assertFalse(r1["auto_closed"])

        # 2. STILL_FAILING — sai partition
        r2a = verify_incident_recovery(
            original_evidence=self.orig_freshness,
            remeasure_observation={
                "status": "PASS", "partition_date": "2026-10-02",
                "watermark": "2026-10-03T08:30:00+07:00", "denominator": 1000, "observed_value": 12.0,
            },
        )
        self.assertEqual(r2a["recovery_state"], RecoveryState.STILL_FAILING)
        self.assertEqual(r2a["reason_code"], "WRONG_PARTITION_EVIDENCE")

        # 2b. STILL_FAILING — watermark cũ hơn hoặc bằng bằng chứng gốc
        r2b = verify_incident_recovery(
            original_evidence=self.orig_freshness,
            remeasure_observation={
                "status": "PASS", "partition_date": "2026-10-03",
                "watermark": "2026-10-03T07:50:00+07:00", "denominator": 1000, "observed_value": 12.0,
            },
        )
        self.assertEqual(r2b["recovery_state"], RecoveryState.STILL_FAILING)
        self.assertEqual(r2b["reason_code"], "STALE_WATERMARK_NOT_NEWER")

        # 3. INSUFFICIENT_DATA
        r3 = verify_incident_recovery(
            original_evidence=self.orig_freshness,
            remeasure_observation={
                "status": "PASS", "partition_date": "2026-10-03",
                "watermark": "2026-10-03T08:30:00+07:00", "denominator": 12, "observed_value": 12.0,
            },
            policy={"min_sample_size": 30},
        )
        self.assertEqual(r3["recovery_state"], RecoveryState.INSUFFICIENT_DATA)

        # 4. PARTIALLY_RECOVERED — tái hiện chính xác 29/30 ca lỗi EV2-006 của SP-09 (110m -> 42m, MAD=PASS nhưng vượt SLA <=30m!)
        r4 = verify_incident_recovery(
            original_evidence=self.orig_freshness,
            remeasure_observation={
                "status": "PASS", "stat_status": "PASS", "partition_date": "2026-10-03",
                "watermark": "2026-10-03T08:30:00+07:00", "denominator": 320000, "observed_value": 42.0,
            },
            policy={"sla_max": 30.0},
        )
        self.assertEqual(r4["recovery_state"], RecoveryState.PARTIALLY_RECOVERED)
        self.assertFalse(r4["can_manual_close"])

        # 5. PENDING_STABILITY — đã đạt chuẩn 12m <= 30m nhưng mới được 1/2 kỳ sạch liên tiếp
        r5 = verify_incident_recovery(
            original_evidence=self.orig_freshness,
            remeasure_observation={
                "status": "PASS", "partition_date": "2026-10-03",
                "watermark": "2026-10-03T09:00:00+07:00", "denominator": 320000, "observed_value": 12.0,
                "consecutive_clean_periods": 1,
            },
            policy={"sla_max": 30.0, "required_stable_periods": 2},
        )
        self.assertEqual(r5["recovery_state"], RecoveryState.PENDING_STABILITY)
        self.assertFalse(r5["can_manual_close"])

        # 6. DOWNSTREAM_UNRESOLVED — đạt ổn định 2/2 kỳ nhưng downstream chưa xong
        r6 = verify_incident_recovery(
            original_evidence=self.orig_freshness,
            remeasure_observation={
                "status": "PASS", "partition_date": "2026-10-03",
                "watermark": "2026-10-03T09:30:00+07:00", "denominator": 320000, "observed_value": 12.0,
                "consecutive_clean_periods": 2,
                "unresolved_downstreams": ["dwh.banking.core_payment_ledger", "dwh.banking.rpt_sbv_regulatory"],
            },
            policy={"sla_max": 30.0, "required_stable_periods": 2},
        )
        self.assertEqual(r6["recovery_state"], RecoveryState.DOWNSTREAM_UNRESOLVED)
        self.assertFalse(r6["can_manual_close"])

        # 7. RECOVERED — vượt toàn bộ 6 cổng, cho phép đóng thủ công (KHÔNG tự đóng theo Q-59!)
        r7 = verify_incident_recovery(
            original_evidence=self.orig_freshness,
            remeasure_observation={
                "status": "PASS", "partition_date": "2026-10-03",
                "watermark": "2026-10-03T10:00:00+07:00", "denominator": 320000, "observed_value": 12.0,
                "consecutive_clean_periods": 2,
                "unresolved_downstreams": [],
            },
            policy={"sla_max": 30.0, "required_stable_periods": 2},
        )
        self.assertEqual(r7["recovery_state"], RecoveryState.RECOVERED)
        self.assertTrue(r7["can_manual_close"])
        self.assertFalse(r7["auto_closed"])
        self.assertTrue(all(r7["gates"].values()))


if __name__ == "__main__":
    unittest.main()
