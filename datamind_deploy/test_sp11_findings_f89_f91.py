"""SP-11 Phase 0 & Agents 1-3: Kiểm thử hồi quy tái hiện & xác minh F-89, F-90, F-91.

- F-89 CRITICAL: Trạng thái thông báo của incident phải lấy theo đúng delivery_id & trạng thái thực tế
  (QUEUED, SENDING, RETRY_PENDING, ACCEPTED, DELIVERED, FAILED, DLQ, DRY_RUN, SUPPRESSED) — không suy từ processed > 0 và không coi DRY_RUN là DELIVERED.
- F-90 CRITICAL: Chuyển cấp ưu tiên trên sự cố đang mở (P3->P2, P3->P1, P2->P1), giữ bất biến bằng chứng gốc,
  lưu bằng chứng từng kỳ & lịch sử chuyển cấp, áp dụng SLA, gửi thông báo chuyển cấp không bị dedup chặn, không tự hạ ưu tiên.
- F-91 HIGH: verify_incident_recovery fail-closed khi thiếu partition/watermark/timestamp sai/sai nguồn/sai partition/thiếu mẫu/downstream mở/quá hạn TTL,
  và tích hợp trực tiếp vào remeasure_incident + close_incident của om_spm05_service.py (không tự đóng — Q-59).
"""
from __future__ import annotations

from sp12b_test_fixtures import warm_history

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import delivery_reliability as dr
import om_spm05_service as svc_mod
import sp06_ops_worker as ops_mod
import sp08_runtime_core as sp08_core
from sp10_recovery_verifier import RecoveryState, verify_incident_recovery

TZ_VN = timezone(timedelta(hours=7))


def _seed_source_table(
    db_path: Path,
    table: str,
    observed_for: str,
    *,
    null_cnt: int,
    total: int = 1000,
    watermark_iso: str,
) -> None:
    with closing(sqlite3.connect(str(db_path))) as con:
        con.execute(
            f"""CREATE TABLE IF NOT EXISTS {table} (
                tx_id TEXT PRIMARY KEY,
                observed_for TEXT NOT NULL,
                so_dinh_danh TEXT,
                updated_at TEXT NOT NULL
            )"""
        )
        con.execute(f"DELETE FROM {table} WHERE observed_for=?", (observed_for,))
        rows = [
            (f"TX-{observed_for}-{i}", observed_for, None if i < null_cnt else f"ID{i:06d}", watermark_iso)
            for i in range(total)
        ]
        con.executemany(f"INSERT INTO {table} VALUES(?,?,?,?)", rows)
        con.commit()


class TestSP11FindingsF89F91(unittest.TestCase):
    """Tái hiện đầy đủ F-89, F-90, F-91 (FAIL trước sửa -> PASS sau sửa)."""

    def test_01_f89_delivery_status_http503_dryrun_multibatch_fallback_timeout_reconcile(self):
        """F-89 CRITICAL: HTTP 503 -> RETRY_PENDING (không DELIVERED), DRY_RUN != DELIVERED, nhiều incident cùng batch, fallback, timeout, restart reconciliation."""
        with tempfile.TemporaryDirectory(prefix="sp11_f89_") as td:
            src_db = Path(td) / "src.db"
            ws_db = str(Path(td) / "ws.db")
            clock = sp08_core.InjectableClock(datetime(2026, 12, 22, 7, 0, tzinfo=TZ_VN))
            _seed_source_table(src_db, "tbl_f89", "2026-12-21", null_cnt=120, watermark_iso="2026-12-21T06:00:00+07:00")

            svc = svc_mod.SPM05OperatorService(db_path=ws_db, clock=clock, worker_id="w-f89")
            try:
                svc.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-F89", "name": "F89 SQLite", "db_type": "sqlite",
                    "path": str(src_db), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
                })
                # Tắt dry_run & gắn transport trả HTTP 503 để tái hiện chính xác phát hiện ChatGPT!
                up1 = svc.update_config_section("sess-admin-sys", "notification_escalation", {
                    "dry_run": False, "primary_channel": "oncall_chat", "fallback_channel": "email",
                    "max_attempts": 2, "backoff_seconds": 30, "escalation_minutes": 30,
                }, reason="SP-11 F-89 HTTP 503 test")
                self.assertEqual(up1["status_code"], 200, up1)
                svc.scheduler.outbox_worker.transport = dr.FakeDeliveryTransport(
                    scripted_outcomes={"oncall_chat": ["HTTP_503", "HTTP_503"], "email": ["OK"]}
                )
                # Hỗ trợ HTTP_503 nếu FakeDeliveryTransport chưa có -> dùng transport nhỏ trả 503 thật
                class _ScriptedTransport:
                    def __init__(self, scripts: dict[str, list[tuple]]):
                        self.scripts = {k: list(v) for k, v in scripts.items()}
                        self.dry_run = False
                        self.calls = []

                    def send(self, *, channel, idempotency_key, priority, recipient, message):
                        self.calls.append((channel, idempotency_key))
                        q = self.scripts.get(channel)
                        spec = q.pop(0) if q else ("OK",)
                        kind = spec[0]
                        if kind == "OK":
                            return dr.TransportResponse(ok=True, http_status=200, accepted_by_receiver=True, ack_id=f"ack-{idempotency_key[:8]}")
                        if kind == "HTTP_503":
                            return dr.TransportResponse(ok=False, http_status=503, accepted_by_receiver=False, retryable=True, error="http_503_service_unavailable")
                        if kind == "TIMEOUT_AFTER_ACCEPT":
                            return dr.TransportResponse(ok=False, http_status=None, accepted_by_receiver=True, ack_id=None, retryable=True, error="timeout_after_accept")
                        if kind == "HTTP_400":
                            return dr.TransportResponse(ok=False, http_status=400, accepted_by_receiver=False, retryable=False, error="http_400_bad_request")
                        raise AssertionError(kind)

                tr503 = _ScriptedTransport({"oncall_chat": [("HTTP_503",), ("HTTP_503",)], "email": [("OK",)]})
                svc.scheduler.outbox_worker.transport = tr503
                svc.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-F89-A", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                    "name_vi": "F89 HTTP 503", "column_name": "so_dinh_danh", "conn_id": "CONN-F89",
                    "table_name": "tbl_f89", "metric": "null_rate", "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })

                # 1) Chạy lần 1: kênh chính trả HTTP 503 -> outbox=RETRY_PENDING, incident.notification_status PHẢI là RETRY_PENDING (CẤM DELIVERED!)
                warm_history(svc, "MON-F89-A", "2026-12-21", lambda d,k,n: _seed_source_table(src_db,"tbl_f89",d,null_cnt=k,total=n,watermark_iso=d+"T06:00:00+07:00"))
                r1 = svc.scheduler.run_single_monitor("MON-F89-A", trigger_type="scheduled", now_dt=clock.now())
                inc_id = r1["incident_id"]
                self.assertIsNotNone(inc_id)
                did = r1["notification"]["delivery_id"]
                ob_rec = svc.outbox.get(did)
                inc_row = dict(svc.con.execute("SELECT notification_status FROM spm05_incident WHERE incident_id=?", (inc_id,)).fetchone())
                self.assertEqual(ob_rec["state"], dr.DeliveryState.RETRY_PENDING)
                self.assertEqual(
                    inc_row["notification_status"],
                    "RETRY_PENDING",
                    f"F-89 VIOLATION: Outbox là {ob_rec['state']} (HTTP 503) nhưng incident.notification_status={inc_row['notification_status']}!",
                )

                # 2) Thử lại lần 2 HTTP 503 -> chuyển fallback email -> lần 3 email OK -> lúc này mới được là DELIVERED!
                svc.outbox.con.execute("UPDATE notification_delivery SET next_retry_at='2000-01-01T00:00:00+07:00' WHERE delivery_id=?", (did,))
                svc.outbox.con.commit()
                svc.scheduler.drain_outbox_and_sync_incidents(max_batch=1)
                self.assertEqual(svc.outbox.get(did)["state"], dr.DeliveryState.RETRY_PENDING)
                self.assertEqual(svc.outbox.get(did)["active_channel"], "email")
                inc_row2 = dict(svc.con.execute("SELECT notification_status FROM spm05_incident WHERE incident_id=?", (inc_id,)).fetchone())
                self.assertEqual(inc_row2["notification_status"], "RETRY_PENDING")

                svc.outbox.con.execute("UPDATE notification_delivery SET next_retry_at='2000-01-01T00:00:00+07:00' WHERE delivery_id=?", (did,))
                svc.outbox.con.commit()
                svc.scheduler.drain_outbox_and_sync_incidents(max_batch=1)
                self.assertEqual(svc.outbox.get(did)["state"], dr.DeliveryState.DELIVERED)
                inc_row3 = dict(svc.con.execute("SELECT notification_status FROM spm05_incident WHERE incident_id=?", (inc_id,)).fetchone())
                self.assertEqual(inc_row3["notification_status"], "DELIVERED")

                # 3) DRY_RUN tuyệt đối KHÔNG được báo là DELIVERED!
                up2 = svc.update_config_section("sess-admin-sys", "notification_escalation", {
                    "dry_run": True, "primary_channel": "oncall_chat", "fallback_channel": "email",
                    "max_attempts": 2, "backoff_seconds": 30, "escalation_minutes": 30,
                }, reason="SP-11 F-89 DRY_RUN test")
                self.assertEqual(up2["status_code"], 200, up2)
                svc.scheduler.outbox_worker.transport = ops_mod.NotifierOutboxTransport(dry_run=True)
                svc.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-F89-DRY", "asset_fqn": "dwh.ecommerce.raw_ecommerce_t01", "alert_code": "DQ03-T01",
                    "name_vi": "F89 DryRun", "column_name": "so_dinh_danh", "conn_id": "CONN-F89",
                    "table_name": "tbl_f89", "metric": "null_rate", "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })
                warm_history(svc, "MON-F89-DRY", "2026-12-21", lambda d,k,n: _seed_source_table(src_db,"tbl_f89",d,null_cnt=k,total=n,watermark_iso=d+"T06:00:00+07:00"))
                r_dry = svc.scheduler.run_single_monitor("MON-F89-DRY", trigger_type="scheduled", now_dt=clock.now())
                did_dry = r_dry["notification"]["delivery_id"]
                self.assertEqual(svc.outbox.get(did_dry)["state"], dr.DeliveryState.DRY_RUN)
                inc_dry = dict(svc.con.execute("SELECT notification_status FROM spm05_incident WHERE incident_id=?", (r_dry["incident_id"],)).fetchone())
                self.assertEqual(inc_dry["notification_status"], "DRY_RUN")
                self.assertNotEqual(inc_dry["notification_status"], "DELIVERED")

                # 4) Nhiều incident cùng batch với kết quả khác nhau (OK vs HTTP_503 vs HTTP_400 vs TIMEOUT_AFTER_ACCEPT)
                up3 = svc.update_config_section("sess-admin-sys", "notification_escalation", {
                    "dry_run": False, "primary_channel": "oncall_chat", "fallback_channel": "",
                    "max_attempts": 1, "backoff_seconds": 30, "escalation_minutes": 30,
                }, reason="SP-11 F-89 multi-incident batch test")
                self.assertEqual(up3["status_code"], 200, up3)
                tr_mix = _ScriptedTransport({
                    "oncall_chat": [("OK",), ("HTTP_503",), ("HTTP_400",), ("TIMEOUT_AFTER_ACCEPT",)],
                })
                svc.scheduler.outbox_worker.transport = tr_mix
                # Tạo 4 incident trực tiếp ở trạng thái PENDING_OUTBOX để kiểm chứng reconcile_pending_outbox() trên cả batch!
                base_inc = dict(svc.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (inc_id,)).fetchone())
                batch_ids = []
                for idx in range(4):
                    bid = f"INC-BATCH-{idx}"
                    cols = list(base_inc.keys())
                    vals = dict(base_inc)
                    vals["incident_id"] = bid
                    vals["notification_status"] = "PENDING_OUTBOX"
                    vals["monitor_id"] = f"MON-B-{idx}"
                    svc.con.execute(
                        f"INSERT INTO spm05_incident({','.join(cols)}) VALUES({','.join(['?']*len(cols))})",
                        tuple(vals[c] for c in cols),
                    )
                    batch_ids.append(bid)
                svc.con.commit()
                svc.scheduler.reconcile_pending_outbox()
                st_map = {
                    bid: svc.con.execute("SELECT notification_status FROM spm05_incident WHERE incident_id=?", (bid,)).fetchone()["notification_status"]
                    for bid in batch_ids
                }
                self.assertEqual(st_map["INC-BATCH-0"], "DELIVERED")
                self.assertEqual(st_map["INC-BATCH-1"], "DLQ")  # max_attempts=1 + no fallback -> DEAD_LETTER -> DLQ!
                self.assertEqual(st_map["INC-BATCH-2"], "FAILED")  # HTTP 400 non-retryable -> FAILED!
                self.assertEqual(st_map["INC-BATCH-3"], "ACCEPTED")  # TIMEOUT_AFTER_ACCEPT (accepted_by_receiver=True, no ack)!
            finally:
                svc.close()

    def test_02_f90_priority_escalation_p3_to_p1_p3_to_p2_p2_to_p1_repeat_and_no_auto_downgrade(self):
        """F-90 CRITICAL: MON-001 Tier 1 Ngày 1 WARN->P3, Ngày 2 FAIL->P1; giữ bất biến bằng chứng gốc; thông báo escalation riêng; kiểm thử P3->P2, P2->P1, lặp P1, không tự hạ ưu tiên & tái phát."""
        with tempfile.TemporaryDirectory(prefix="sp11_f90_") as td:
            src_db = Path(td) / "src.db"
            ws_db = str(Path(td) / "ws.db")
            day1 = datetime(2026, 12, 21, 7, 0, tzinfo=TZ_VN)
            day2 = datetime(2026, 12, 22, 7, 0, tzinfo=TZ_VN)
            day3 = datetime(2026, 12, 23, 7, 0, tzinfo=TZ_VN)
            day4 = datetime(2026, 12, 24, 7, 0, tzinfo=TZ_VN)

            # Lịch sử MAD mặc định null_rate: median=0.020, sigma=0.0014826 -> WARN ~0.025 (z~3.37), FAIL ~0.10 (z>>3.5)
            _seed_source_table(src_db, "tbl_f90_t1", "2026-12-20", null_cnt=25, total=1000, watermark_iso="2026-12-20T06:00:00+07:00")
            _seed_source_table(src_db, "tbl_f90_t1", "2026-12-21", null_cnt=120, total=1000, watermark_iso="2026-12-21T06:00:00+07:00")
            _seed_source_table(src_db, "tbl_f90_t1", "2026-12-22", null_cnt=130, total=1000, watermark_iso="2026-12-22T06:00:00+07:00")
            _seed_source_table(src_db, "tbl_f90_t1", "2026-12-23", null_cnt=25, total=1000, watermark_iso="2026-12-23T06:00:00+07:00")

            clock = sp08_core.InjectableClock(day1)
            svc = svc_mod.SPM05OperatorService(db_path=ws_db, clock=clock, worker_id="w-f90")
            try:
                svc.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-F90", "name": "F90 SQLite", "db_type": "sqlite",
                    "path": str(src_db), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
                })
                # Dùng baseline_history để có đúng z_warn (3.2..4.5) tại null_rate=0.025 và z_fail tại 0.12
                svc.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-F90-T1", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                    "name_vi": "F90 Escalation Tier 1", "column_name": "so_dinh_danh", "conn_id": "CONN-F90",
                    "table_name": "tbl_f90_t1", "metric": "null_rate", "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })

                # Ngày 1: WARN -> tạo incident P3
                warm_history(svc, "MON-F90-T1", "2026-12-20", lambda d,k,n: _seed_source_table(src_db,"tbl_f90_t1",d,null_cnt=k,total=n,watermark_iso=d+"T06:00:00+07:00"))
                r1 = svc.scheduler.run_single_monitor("MON-F90-T1", trigger_type="scheduled", now_dt=day1)
                self.assertEqual(r1["eval_status"], "WARN", r1)
                inc_id = r1["incident_id"]
                inc1 = svc.get_incident_detail("sess-admin-sys", inc_id)["incident"]
                self.assertEqual(inc1["priority"], "P3")
                orig_ev_day1 = dict(inc1["original_evidence"])
                notifs_d1 = svc.outbox.con.execute("SELECT * FROM notification_delivery WHERE incident_id=?", (inc_id,)).fetchall()
                self.assertEqual(len(notifs_d1), 1)

                # Ngày 2: FAIL trên cùng incident đang mở -> PHẢI chuyển cấp P3 -> P1!
                clock.set(day2)
                r2 = svc.scheduler.run_single_monitor("MON-F90-T1", trigger_type="scheduled", now_dt=day2)
                self.assertEqual(r2["eval_status"], "FAIL", r2)
                self.assertEqual(r2["incident_id"], inc_id)
                inc2 = svc.get_incident_detail("sess-admin-sys", inc_id)["incident"]
                self.assertEqual(inc2["priority"], "P1", f"F-90 VIOLATION: Ngày 2 FAIL nhưng incident vẫn {inc2['priority']}!")
                self.assertEqual(inc2["severity"], "CRITICAL")
                # Bằng chứng gốc PHẢI giữ nguyên bất biến!
                self.assertEqual(inc2["original_evidence"]["observed_value"], orig_ev_day1["observed_value"])
                self.assertEqual(inc2["original_evidence"]["observed_for"], orig_ev_day1["observed_for"])
                # Phải có lịch sử chuyển cấp & bằng chứng theo kỳ!
                self.assertGreaterEqual(len(inc2.get("escalation_history") or []), 1)
                self.assertEqual(inc2["escalation_history"][-1]["from_priority"], "P3")
                self.assertEqual(inc2["escalation_history"][-1]["to_priority"], "P1")
                self.assertGreaterEqual(len(inc2.get("occurrences") or []), 2)
                # Phải sinh notification chuyển cấp riêng (không bị dedup chặn!)
                notifs_d2 = svc.outbox.con.execute("SELECT * FROM notification_delivery WHERE incident_id=?", (inc_id,)).fetchall()
                self.assertEqual(len(notifs_d2), 2, "Phải tạo notification riêng cho sự kiện chuyển cấp P3->P1!")
                self.assertIn("esc-", notifs_d2[-1]["idempotency_key"])

                # Ngày 3: Lặp lại FAIL (P1 -> P1) -> giữ nguyên P1, lưu occurrence kỳ 3, KHÔNG spam thêm notification trùng!
                clock.set(day3)
                r3 = svc.scheduler.run_single_monitor("MON-F90-T1", trigger_type="scheduled", now_dt=day3)
                self.assertEqual(r3["incident_id"], inc_id)
                notifs_d3 = svc.outbox.con.execute("SELECT * FROM notification_delivery WHERE incident_id=?", (inc_id,)).fetchall()
                self.assertEqual(len(notifs_d3), 2, "Lặp lại cùng mức P1 phải được deduplicate!")

                # Ngày 4: Phục hồi một phần (WARN -> P3) -> KHÔNG ĐƯỢC tự động hạ ưu tiên từ P1 xuống P3!
                clock.set(day4)
                r4 = svc.scheduler.run_single_monitor("MON-F90-T1", trigger_type="scheduled", now_dt=day4)
                inc4 = svc.get_incident_detail("sess-admin-sys", inc_id)["incident"]
                self.assertEqual(inc4["priority"], "P1", "Không được tự động hạ ưu tiên từ P1 xuống P3 khi chưa có quy định!")

                # Kiểm chứng thêm P3 -> P2 (Tier 3) và P2 -> P1 (nâng Tier / escalation) + tái phát sau khi đóng!
                _seed_source_table(src_db, "tbl_f90_t3", "2026-12-20", null_cnt=25, total=1000, watermark_iso="2026-12-20T06:00:00+07:00")
                _seed_source_table(src_db, "tbl_f90_t3", "2026-12-21", null_cnt=120, total=1000, watermark_iso="2026-12-21T06:00:00+07:00")
                svc.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-F90-T3", "asset_fqn": "dwh.customer.raw_customer_t01", "alert_code": "DQ03-T01",
                    "name_vi": "F90 Escalation Tier 3", "column_name": "so_dinh_danh", "conn_id": "CONN-F90",
                    "table_name": "tbl_f90_t3", "metric": "null_rate", "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })
                # Đảm bảo Tier 3 cho monitor này để kiểm chứng P3 -> P2
                svc.con.execute("UPDATE spm05_monitor SET tier=3 WHERE monitor_id='MON-F90-T3'")
                svc.con.commit()
                clock.set(day1)
                warm_history(svc, "MON-F90-T3", "2026-12-20", lambda d,k,n: _seed_source_table(src_db,"tbl_f90_t3",d,null_cnt=k,total=n,watermark_iso=d+"T06:00:00+07:00"))
                rt1 = svc.scheduler.run_single_monitor("MON-F90-T3", trigger_type="scheduled", now_dt=day1)
                inc_t3 = rt1["incident_id"]
                self.assertEqual(svc.get_incident_detail("sess-admin-sys", inc_t3)["incident"]["priority"], "P3")
                clock.set(day2)
                rt2 = svc.scheduler.run_single_monitor("MON-F90-T3", trigger_type="scheduled", now_dt=day2)
                self.assertEqual(rt2["incident_id"], inc_t3)
                self.assertEqual(svc.get_incident_detail("sess-admin-sys", inc_t3)["incident"]["priority"], "P2")

                # Nâng Tier 3 -> Tier 1 rồi chạy ngày 3 FAIL -> kiểm chứng P2 -> P1!
                _seed_source_table(src_db, "tbl_f90_t3", "2026-12-22", null_cnt=125, total=1000, watermark_iso="2026-12-22T06:00:00+07:00")
                svc.con.execute("UPDATE spm05_monitor SET tier=1 WHERE monitor_id='MON-F90-T3'")
                svc.con.commit()
                clock.set(day3)
                rt3 = svc.scheduler.run_single_monitor("MON-F90-T3", trigger_type="scheduled", now_dt=day3)
                self.assertEqual(rt3["incident_id"], inc_t3)
                self.assertEqual(svc.get_incident_detail("sess-admin-sys", inc_t3)["incident"]["priority"], "P1")

                # Tái phát sau khi RESOLVED -> sinh sự cố mới độc lập!
                svc.con.execute("UPDATE spm05_incident SET incident_status='RESOLVED' WHERE incident_id=?", (inc_t3,))
                svc.con.commit()
                _seed_source_table(src_db, "tbl_f90_t3", "2026-12-23", null_cnt=130, total=1000, watermark_iso="2026-12-23T06:00:00+07:00")
                clock.set(day4)
                rt4 = svc.scheduler.run_single_monitor("MON-F90-T3", trigger_type="scheduled", now_dt=day4)
                self.assertNotEqual(rt4["incident_id"], inc_t3, "Tái phát sau khi đã RESOLVED phải mở sự cố mới!")
            finally:
                svc.close()

    def test_03_f91_fail_closed_recovery_verifier_and_runtime_integration(self):
        """F-91 HIGH: Fail-closed khi thiếu partition/watermark/invalid ts/stale wm/wrong source/wrong partition/insuff sample/downstream/expired TTL & tích hợp runtime."""
        orig = {
            "observed_for": "2026-12-21",
            "partition_date": "2026-12-21",
            "watermark": "2026-12-21T06:00:00+07:00",
            "source": "sqlite:CONN-F91",
            "conn_id": "CONN-F91",
            "table_name": "tbl_f91",
            "observed_value": 0.12,
        }
        now_ref = "2026-12-21T09:00:00+07:00"

        # 1. Thiếu partition_date -> FAIL-CLOSED (trước SP-11 trả RECOVERED!)
        r_miss_part = verify_incident_recovery(
            original_evidence=orig,
            remeasure_observation={"status": "PASS", "watermark": "2026-12-21T08:00:00+07:00", "denominator": 1000, "observed_value": 0.018},
        )
        self.assertFalse(r_miss_part["can_manual_close"], f"F-91 VIOLATION: thiếu partition mà vẫn can_manual_close=True ({r_miss_part})")
        self.assertNotEqual(r_miss_part["recovery_state"], RecoveryState.RECOVERED)

        # 2. Thiếu watermark -> FAIL-CLOSED (trước SP-11 trả RECOVERED!)
        r_miss_wm = verify_incident_recovery(
            original_evidence=orig,
            remeasure_observation={"status": "PASS", "partition_date": "2026-12-21", "denominator": 1000, "observed_value": 0.018},
        )
        self.assertFalse(r_miss_wm["can_manual_close"], f"F-91 VIOLATION: thiếu watermark mà vẫn can_manual_close=True ({r_miss_wm})")
        self.assertNotEqual(r_miss_wm["recovery_state"], RecoveryState.RECOVERED)

        # 3. Invalid timestamp -> FAIL-CLOSED
        r_bad_ts = verify_incident_recovery(
            original_evidence=orig,
            remeasure_observation={"status": "PASS", "partition_date": "2026-12-21", "watermark": "not-a-timestamp", "denominator": 1000, "observed_value": 0.018},
        )
        self.assertFalse(r_bad_ts["can_manual_close"])
        self.assertEqual(r_bad_ts["reason_code"], "INVALID_WATERMARK_TIMESTAMP")

        # 4. Watermark bằng hoặc cũ hơn gốc -> FAIL-CLOSED
        r_stale = verify_incident_recovery(
            original_evidence=orig,
            remeasure_observation={"status": "PASS", "partition_date": "2026-12-21", "watermark": "2026-12-21T06:00:00+07:00", "denominator": 1000, "observed_value": 0.018},
        )
        self.assertFalse(r_stale["can_manual_close"])
        self.assertEqual(r_stale["reason_code"], "STALE_WATERMARK_NOT_NEWER")

        # 5. Sai nguồn dữ liệu -> FAIL-CLOSED
        r_wrong_src = verify_incident_recovery(
            original_evidence=orig,
            remeasure_observation={
                "status": "PASS", "partition_date": "2026-12-21", "watermark": "2026-12-21T08:00:00+07:00",
                "source": "sqlite:CONN-OTHER", "conn_id": "CONN-OTHER", "denominator": 1000, "observed_value": 0.018,
            },
        )
        self.assertFalse(r_wrong_src["can_manual_close"])
        self.assertEqual(r_wrong_src["reason_code"], "WRONG_DATA_SOURCE")

        # 6. Sai partition -> FAIL-CLOSED
        r_wrong_part = verify_incident_recovery(
            original_evidence=orig,
            remeasure_observation={"status": "PASS", "partition_date": "2026-12-19", "watermark": "2026-12-21T08:00:00+07:00", "denominator": 1000, "observed_value": 0.018},
        )
        self.assertFalse(r_wrong_part["can_manual_close"])
        self.assertEqual(r_wrong_part["reason_code"], "WRONG_PARTITION_EVIDENCE")

        # 7. Thiếu mẫu -> FAIL-CLOSED
        r_insuff = verify_incident_recovery(
            original_evidence=orig,
            remeasure_observation={"status": "PASS", "partition_date": "2026-12-21", "watermark": "2026-12-21T08:00:00+07:00", "denominator": 10, "observed_value": 0.018},
        )
        self.assertFalse(r_insuff["can_manual_close"])
        self.assertEqual(r_insuff["recovery_state"], RecoveryState.INSUFFICIENT_DATA)

        # 8. Downstream còn lỗi -> FAIL-CLOSED
        r_dn = verify_incident_recovery(
            original_evidence=orig,
            remeasure_observation={
                "status": "PASS", "partition_date": "2026-12-21", "watermark": "2026-12-21T08:00:00+07:00",
                "denominator": 1000, "observed_value": 0.018, "unresolved_downstreams": ["dwh.banking.mart_daily"],
            },
        )
        self.assertFalse(r_dn["can_manual_close"])
        self.assertEqual(r_dn["recovery_state"], RecoveryState.DOWNSTREAM_UNRESOLVED)

        # 9. Bằng chứng quá hạn TTL (khi chính sách TTL được cấu hình) -> FAIL-CLOSED
        r_ttl = verify_incident_recovery(
            original_evidence=orig,
            remeasure_observation={
                "status": "PASS", "partition_date": "2026-12-21", "watermark": "2026-12-21T08:00:00+07:00",
                "measured_at": "2026-12-21T06:30:00+07:00", "denominator": 1000, "observed_value": 0.018,
            },
            policy={"evidence_ttl_minutes": 60, "now_iso": now_ref},
        )
        self.assertFalse(r_ttl["can_manual_close"])
        self.assertEqual(r_ttl["reason_code"], "EVIDENCE_TTL_EXPIRED")

        # 10. Tích hợp trực tiếp vào remeasure_incident & close_incident của om_spm05_service.py!
        with tempfile.TemporaryDirectory(prefix="sp11_f91_rt_") as td:
            src_db = Path(td) / "src.db"
            ws_db = str(Path(td) / "ws.db")
            clock = sp08_core.InjectableClock(datetime(2026, 12, 22, 7, 0, tzinfo=TZ_VN))
            _seed_source_table(src_db, "tbl_f91", "2026-12-21", null_cnt=120, watermark_iso="2026-12-21T06:00:00+07:00")
            svc = svc_mod.SPM05OperatorService(db_path=ws_db, clock=clock, worker_id="w-f91")
            try:
                svc.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-F91", "name": "F91 SQLite", "db_type": "sqlite",
                    "path": str(src_db), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
                })
                svc.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-F91", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                    "name_vi": "F91 Runtime Recovery", "column_name": "so_dinh_danh", "conn_id": "CONN-F91",
                    "table_name": "tbl_f91", "metric": "null_rate", "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })
                warm_history(svc, "MON-F91", "2026-12-21", lambda d,k,n: _seed_source_table(src_db,"tbl_f91",d,null_cnt=k,total=n,watermark_iso=d+"T06:00:00+07:00"))
                run = svc.scheduler.run_single_monitor("MON-F91", trigger_type="scheduled", now_dt=clock.now())
                inc_id = run["incident_id"]

                # Nạp sạch dữ liệu NHƯNG GIỮ NGUYÊN watermark cũ (06:00 == 06:00) -> runtime PHẢI chặn đóng (STILL_FAILING / STALE_WATERMARK_NOT_NEWER)!
                _seed_source_table(src_db, "tbl_f91", "2026-12-21", null_cnt=19, watermark_iso="2026-12-21T06:00:00+07:00")
                rem_stale = svc.remeasure_incident("sess-de-bank", inc_id)
                self.assertEqual(rem_stale["status_code"], 200)
                self.assertIn("recovery_verification", rem_stale["remeasure_evidence"])
                self.assertEqual(rem_stale["remeasure_evidence"]["recovery_verification"]["reason_code"], "STALE_WATERMARK_NOT_NEWER")
                self.assertFalse(rem_stale["remeasure_evidence"]["recovery_verification"]["can_manual_close"])
                req_dns = [d["fqn"] for d in rem_stale["incident"]["downstreams"]]
                cls_stale = svc.close_incident("sess-de-bank", inc_id, close_reason="đã sửa", verification_note="Thử đóng với watermark cũ", verified_downstreams=req_dns)
                self.assertEqual(cls_stale["status_code"], 400, f"F-91 VIOLATION: Cho đóng với watermark cũ! {cls_stale}")

                # Nạp sạch dữ liệu + cập nhật watermark mới hơn (08:30 > 06:00) -> RECOVERED, vẫn KHÔNG tự đóng (Q-59)!
                _seed_source_table(src_db, "tbl_f91", "2026-12-21", null_cnt=19, watermark_iso="2026-12-21T08:30:00+07:00")
                rem_ok = svc.remeasure_incident("sess-de-bank", inc_id)
                self.assertEqual(rem_ok["status_code"], 200)
                self.assertEqual(rem_ok["remeasure_evidence"]["recovery_verification"]["recovery_state"], RecoveryState.RECOVERED)
                self.assertTrue(rem_ok["remeasure_evidence"]["recovery_verification"]["can_manual_close"])
                self.assertFalse(rem_ok["remeasure_evidence"]["recovery_verification"]["auto_closed"])
                self.assertNotEqual(rem_ok["incident"]["incident_status"], "RESOLVED")  # Q-59!

                # Thiếu xác nhận downstream -> chặn 400 (DOWNSTREAM_UNRESOLVED)
                cls_no_dn = svc.close_incident("sess-de-bank", inc_id, close_reason="đã sửa", verification_note="Quên downstream", verified_downstreams=[])
                self.assertEqual(cls_no_dn["status_code"], 400)

                # Xác nhận đủ downstream -> đóng thủ công 200 thành công!
                cls_ok = svc.close_incident("sess-de-bank", inc_id, close_reason="đã sửa", verification_note="Đo lại sạch & xác nhận downstream", verified_downstreams=req_dns)
                self.assertEqual(cls_ok["status_code"], 200, cls_ok)
                self.assertEqual(cls_ok["incident"]["incident_status"], "RESOLVED")
            finally:
                svc.close()


if __name__ == "__main__":
    unittest.main()
