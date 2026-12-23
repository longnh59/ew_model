"""SP-M03 Agent 6 — Comprehensive 16-Scenario Offline Delivery Reliability Tests (F-56)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEPLOY_DIR = Path(__file__).resolve().parent
if str(DEPLOY_DIR) not in sys.path:
    sys.path.insert(0, str(DEPLOY_DIR))

import delivery_reliability as dr

TZ_VN = timezone(timedelta(hours=7))


class FakeClock:
    def __init__(self, start: datetime | None = None) -> None:
        self.now = start or datetime(2026, 7, 25, 4, 0, 0, tzinfo=TZ_VN)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now += timedelta(seconds=seconds)


class TestSPM03NotificationReliabilityF56(unittest.TestCase):
    def test_01_first_attempt_success_and_distinct_milestones(self) -> None:
        """Case 1: Immediate success; transport confirmed != human acknowledged."""
        clk = FakeClock()
        ob = dr.NotificationDeliveryOutbox(":memory:", now_fn=clk)
        try:
            tr = dr.FakeDeliveryTransport({"chat": ["OK"]})
            rec = ob.create_and_enqueue(
                incident_id="INC-1", priority="P1", primary_channel="chat",
                recipient="oncall_a", message="SLA breach", idempotency_key="k1",
            )
            self.assertEqual(rec["state"], dr.DeliveryState.QUEUED)
            done = ob.process_one("w1", tr)
            self.assertEqual(done["state"], dr.DeliveryState.DELIVERED)
            self.assertIsNotNone(done["ack_id"])
            self.assertIsNotNone(done["delivery_confirmed_at"])
            self.assertIsNone(done["human_acknowledged_at"])
            m = ob.summary_milestones()
            self.assertEqual(m["delivery_confirmed"], 1)
            self.assertEqual(m["human_acknowledged"], 0)
        finally:
            ob.close()

    def test_02_timeout_before_send_and_timeout_after_accept_idempotent_recovery(self) -> None:
        """Cases 2 & 3: Timeout before send retries cleanly; timeout after accept deduplicates via idempotency_key."""
        clk = FakeClock()
        ob = dr.NotificationDeliveryOutbox(":memory:", retry_policy={"max_attempts": 3, "base_backoff_sec": 10}, now_fn=clk)
        try:
            tr = dr.FakeDeliveryTransport({"chat": ["TIMEOUT_BEFORE_SEND", "TIMEOUT_AFTER_ACCEPT", "OK"]})
            rec = ob.create_and_enqueue(
                incident_id="INC-2", priority="P1", primary_channel="chat",
                recipient="oncall_a", message="Batch stall", idempotency_key="k2",
            )
            r1 = ob.process_one("w1", tr)
            self.assertEqual(r1["state"], dr.DeliveryState.RETRY_PENDING)
            self.assertIsNone(r1["transport_accepted_at"])
            self.assertIsNone(r1["delivery_confirmed_at"])

            clk.advance(15)
            r2 = ob.process_one("w1", tr)
            self.assertEqual(r2["state"], dr.DeliveryState.RETRY_PENDING)
            # Transport accepted on attempt 2, but NEVER marked DELIVERED without ack!
            self.assertIsNotNone(r2["transport_accepted_at"])
            self.assertIsNone(r2["delivery_confirmed_at"])

            clk.advance(30)
            r3 = ob.process_one("w1", tr)
            self.assertEqual(r3["state"], dr.DeliveryState.DELIVERED)
            self.assertEqual(r3["attempt_count"], 3)
            # Receiver deduplicated k2 (only 1 entry stored on receiver!)
            self.assertEqual(len(tr.received_idempotency_keys), 1)
        finally:
            ob.close()

    def test_03_http_429_500_400_disconnected_and_max_attempts_dead_letter(self) -> None:
        """Cases 4, 5, 6, 7, 8: 429/500/disconnected retry up to max_attempts -> DEAD_LETTER; HTTP 400 fails immediately without retry."""
        clk = FakeClock()
        ob = dr.NotificationDeliveryOutbox(":memory:", retry_policy={"max_attempts": 3, "base_backoff_sec": 5}, now_fn=clk)
        try:
            tr = dr.FakeDeliveryTransport({
                "chat": ["HTTP_429", "HTTP_500", "DISCONNECTED"],
                "webhook": ["HTTP_400"],
            })
            r_retry = ob.create_and_enqueue(
                incident_id="INC-3", priority="P1", primary_channel="chat",
                recipient="oncall_a", message="Transient errors", idempotency_key="k3",
            )
            ob.process_one("w1", tr)
            clk.advance(10)
            ob.process_one("w1", tr)
            clk.advance(20)
            fin = ob.process_one("w1", tr)
            self.assertEqual(fin["state"], dr.DeliveryState.DEAD_LETTER)
            self.assertEqual(fin["attempt_count"], 3)

            r_400 = ob.create_and_enqueue(
                incident_id="INC-4", priority="P2", primary_channel="webhook",
                recipient="ops", message="Bad payload", idempotency_key="k4",
            )
            fin_400 = ob.process_one("w1", tr)
            self.assertEqual(fin_400["state"], dr.DeliveryState.FAILED)
            self.assertEqual(fin_400["attempt_count"], 1, "HTTP 400 MUST NOT retry!")
            self.assertEqual(fin_400["last_http_status"], 400)
        finally:
            ob.close()

    def test_04_restart_persistence_concurrency_duplicate_delivery_ack_and_crash_recovery(self) -> None:
        """Cases 9, 10, 11, 12, 13: Survives disk SQLite restart, two concurrent workers, duplicate delivery/ack & crash before ack persist."""
        clk = FakeClock()
        with tempfile.TemporaryDirectory() as td:
            db_file = Path(td) / "delivery_outbox.db"
            ob1 = dr.NotificationDeliveryOutbox(db_file, retry_policy={"max_attempts": 3, "base_backoff_sec": 5, "lease_sec": 30}, now_fn=clk)
            try:
                rec = ob1.create_and_enqueue(
                    incident_id="INC-9", priority="P1", primary_channel="chat",
                    recipient="oncall_a", message="Disk restart test", idempotency_key="k9",
                )
                # Case 11: Duplicate enqueue with same idempotency_key returns existing row without creating duplicate
                dup = ob1.create_and_enqueue(
                    incident_id="INC-9", priority="P1", primary_channel="chat",
                    recipient="oncall_a", message="Disk restart test", idempotency_key="k9",
                )
                self.assertEqual(rec["delivery_id"], dup["delivery_id"])

                # Case 13: Crash AFTER transport accepts but BEFORE SQLite persists ack
                tr = dr.FakeDeliveryTransport({"chat": ["OK", "OK"]})
                crashed = ob1.process_one("w1", tr, simulate_crash_before_ack_persist=True)
                self.assertNotEqual(crashed["state"], dr.DeliveryState.DELIVERED)
                self.assertIsNone(crashed["delivery_confirmed_at"])
            finally:
                ob1.close()

            # Case 9 & 10: Restart two independent connections/workers pointing at same SQLite file!
            clk.advance(5)
            ob_w2 = dr.NotificationDeliveryOutbox(db_file, retry_policy={"max_attempts": 3, "lease_sec": 30}, now_fn=clk)
            ob_w3 = dr.NotificationDeliveryOutbox(db_file, retry_policy={"max_attempts": 3, "lease_sec": 30}, now_fn=clk)
            try:
                c2 = ob_w2.claim_next("w2")
                c3 = ob_w3.claim_next("w3")
                self.assertIsNotNone(c2)
                self.assertIsNone(c3, "Concurrent worker w3 MUST NOT double-claim row already leased to w2!")
                # Release lease expiration -> w2 finishes via process_one cleanly on fresh clock
                clk.advance(35)
                res_rec = ob_w2.process_one("w2", tr)
                self.assertEqual(res_rec["state"], dr.DeliveryState.DELIVERED)
                self.assertEqual(len(tr.received_idempotency_keys), 1)

                # Case 12: Duplicate human acknowledgement is idempotent & audited
                a1 = ob_w2.acknowledge_human(rec["delivery_id"], "op_an")
                a2 = ob_w2.acknowledge_human(rec["delivery_id"], "op_an")
                self.assertEqual(a1["human_acknowledged_at"], a2["human_acknowledged_at"])
                actions = [x["action"] for x in ob_w2.audit_log(rec["delivery_id"])]
                self.assertIn("duplicate_human_ack_ignored", actions)
            finally:
                ob_w2.close()
                ob_w3.close()

    def test_05_primary_failure_fallback_channel_and_dlq_manual_replay(self) -> None:
        """Cases 14, 15, 16: Primary channel fails -> switches to configured fallback channel; DLQ manual replay recovers."""
        clk = FakeClock()
        ob = dr.NotificationDeliveryOutbox(
            ":memory:",
            retry_policy={"max_attempts": 2, "fallback_channel": "sms_fallback", "base_backoff_sec": 5},
            now_fn=clk,
        )
        try:
            tr = dr.FakeDeliveryTransport({
                "chat": ["HTTP_500", "HTTP_500"],
                "sms_fallback": ["HTTP_500", "HTTP_500", "OK"],
            })
            rec = ob.create_and_enqueue(
                incident_id="INC-14", priority="P1", primary_channel="chat",
                recipient="oncall_b", message="Primary down", idempotency_key="k14",
            )
            # Exhaust primary channel (2 attempts) -> switches to sms_fallback
            ob.process_one("w1", tr)
            clk.advance(10)
            sw = ob.process_one("w1", tr)
            self.assertEqual(sw["state"], dr.DeliveryState.RETRY_PENDING)
            self.assertEqual(sw["active_channel"], "sms_fallback")

            # Exhaust fallback channel (2 attempts) -> DEAD_LETTER
            ob.process_one("w1", tr)
            clk.advance(30)
            dlq = ob.process_one("w1", tr)
            self.assertEqual(dlq["state"], dr.DeliveryState.DEAD_LETTER)

            # Case 16: Manual replay from DLQ succeeds with full audit trail!
            rep = ob.manual_replay_dead_letter(rec["delivery_id"], actor="steward_1", extra_attempts=2)
            self.assertEqual(rep["state"], dr.DeliveryState.QUEUED)
            done = ob.process_one("w1", tr)
            self.assertEqual(done["state"], dr.DeliveryState.DELIVERED)
            actions = [x["action"] for x in ob.audit_log(rec["delivery_id"])]
            self.assertIn("switch_fallback_channel", actions)
            self.assertIn("move_to_dead_letter", actions)
            self.assertIn("manual_replay", actions)
            self.assertIn("confirm_delivered", actions)
        finally:
            ob.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
