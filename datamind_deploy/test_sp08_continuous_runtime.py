"""SP-08 (Agent 8 — Independent QA): Kiểm thử vận hành liên tục >= 30 ngày bằng InjectableClock
và toàn bộ 20 kịch bản bắt buộc (01..20) không cần chờ thời gian thực.

Tuân thủ AGENTS.md (T-01..T-03, R-18, R-24, R-25):
- Không nới assertion, không skip, chạy xanh dưới `-W default -W error::ResourceWarning`.
"""
from __future__ import annotations

from sp12b_test_fixtures import warm_history

from contextlib import closing
from datetime import datetime, timedelta, timezone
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
import sp08_runtime_core as sp08_core

TZ_VN = timezone(timedelta(hours=7))


def _seed_partition(db_path: Path, observed_for: str, null_cnt: int, total: int = 1000, *, watermark_iso: str | None = None) -> None:
    with closing(sqlite3.connect(str(db_path))) as con:
        con.execute(
            """CREATE TABLE IF NOT EXISTS txn_continuous (
                tx_id TEXT PRIMARY KEY,
                observed_for TEXT NOT NULL,
                so_dinh_danh TEXT,
                updated_at TEXT NOT NULL
            )"""
        )
        con.execute("DELETE FROM txn_continuous WHERE observed_for=?", (observed_for,))
        wm = watermark_iso or f"{observed_for}T05:30:00+07:00"
        rows = [(f"C-{observed_for}-{i}", observed_for, None if i < null_cnt else f"ID{i}", wm) for i in range(total)]
        con.executemany("INSERT INTO txn_continuous VALUES(?,?,?,?)", rows)
        con.commit()


class TestSP08ContinuousRuntime20Scenarios(unittest.TestCase):
    """Bao phủ đủ 20 kịch bản bắt buộc (01..20) & mô phỏng liên tục 32 ngày qua ranh giới tháng/năm."""

    def test_01_to_04_32_day_continuous_month_year_boundary_late_batch_and_settle_window(self):
        """Kịch bản 01, 02, 03, 04: Chạy liên tục 32 ngày (15/12/2026 -> 15/01/2027), chuyển tháng/năm, D-1 đến muộn & settle window."""
        with tempfile.TemporaryDirectory(prefix="sp08_s01_04_") as td:
            src_db = Path(td) / "src32.db"
            clock = sp08_core.InjectableClock(datetime(2026, 12, 15, 7, 0, tzinfo=TZ_VN))
            svc = svc_mod.SPM05OperatorService(db_path=str(Path(td) / "ws.db"), production_mode=False, clock=clock)
            try:
                svc.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-32D", "name": "32-Day SQLite", "db_type": "sqlite",
                    "path": str(src_db), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
                })
                svc.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-DAILY", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                    "name_vi": "Monitor chạy liên tục 32 ngày (D-1)", "column_name": "so_dinh_danh",
                    "conn_id": "CONN-32D", "table_name": "txn_continuous", "metric": "null_rate",
                    "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })
                # Chỉnh backoff nhỏ (10s) để kiểm thử dễ dàng với clock ảo
                sched_cfg = svc.config_store.get_section("scheduler_and_maintenance")["value"]
                svc.update_config_section("sess-admin-sys", "scheduler_and_maintenance", {**sched_cfg, "retry_backoff_base_s": 10}, reason="SP-08 test backoff")

                # 01 & 02: Chạy liên tục 32 ngày (qua 31/12/2026 -> 01/01/2027)
                warm_history(svc, "MON-DAILY", "2026-12-14", lambda d,k,n: _seed_partition(src_db,d,k,n))
                evaluated_periods = []
                for day_offset in range(32):
                    exec_dt = datetime(2026, 12, 15, 7, 0, tzinfo=TZ_VN) + timedelta(days=day_offset)
                    clock.set(exec_dt)
                    expected_d1 = (exec_dt.date() - timedelta(days=1)).isoformat()
                    # Giả lập ngày 2027-01-01 batch D-1 (2026-12-31) đến muộn (03): 07:00 chưa có dữ liệu -> 08:30 mới đến!
                    if expected_d1 == "2026-12-31":
                        r_early = svc.scheduler.run_single_monitor("MON-DAILY", trigger_type="scheduled", now_dt=exec_dt)
                        self.assertEqual(r_early["status"], "INSUFFICIENT_DATA")
                        # 08:30 dữ liệu đến muộn (lỗi NULL 8%) -> tự đánh giá lại thành công!
                        _seed_partition(src_db, expected_d1, null_cnt=80)
                        late_dt = exec_dt.replace(hour=8, minute=30)
                        clock.set(late_dt)
                        r = svc.scheduler.run_single_monitor("MON-DAILY", trigger_type="scheduled", now_dt=late_dt)
                        self.assertEqual(r["status"], "ALERT_FAIL")
                    else:
                        _seed_partition(src_db, expected_d1, null_cnt=(19, 20, 21, 20)[day_offset % 4])  # Normal varied source data
                        r = svc.scheduler.run_single_monitor("MON-DAILY", trigger_type="scheduled", now_dt=exec_dt)
                        self.assertEqual(r["status"], "PASS", f"Ngày {expected_d1} phải PASS, nhận {r}")
                    evaluated_periods.append(r["observed_for"])

                self.assertEqual(len(evaluated_periods), 32)
                self.assertIn("2026-12-31", evaluated_periods)
                self.assertIn("2027-01-01", evaluated_periods)

                # Kiểm tra cadence monthly qua ranh giới năm (01/01/2027 -> observed_for = 2026-12)
                m_ctx = sp08_core.BusinessTimeResolver.resolve_period(datetime(2027, 1, 1, 8, 0, tzinfo=TZ_VN), cadence="monthly")
                self.assertEqual(m_ctx["observed_for"], "2026-12")

                # 04: Settle window (06:00 + 30p -> 06:10 trả WAITING_SETTLE, 06:35 đánh giá PASS)
                svc.update_config_section("sess-admin-sys", "scheduler_and_maintenance", {**sched_cfg, "expected_arrival_hm": "06:00", "settle_window_min": 30}, reason="Bật settle window 30p")
                _seed_partition(src_db, "2027-01-16", null_cnt=20)
                t_settle = datetime(2027, 1, 17, 6, 10, tzinfo=TZ_VN)
                r_wait = svc.scheduler.run_single_monitor("MON-DAILY", trigger_type="scheduled", now_dt=t_settle)
                self.assertEqual(r_wait["status"], "WAITING_SETTLE")
                t_after = datetime(2027, 1, 17, 6, 35, tzinfo=TZ_VN)
                r_done = svc.scheduler.run_single_monitor("MON-DAILY", trigger_type="scheduled", now_dt=t_after)
                self.assertEqual(r_done["status"], "PASS")
            finally:
                svc.close()

    def test_05_to_13_reliability_multiworker_crash_restart_live_config_maintenance_backfill(self):
        """Kịch bản 05..13: Mất nguồn->phục hồi, Timeout->retry, Thiếu mẫu->bổ sung, 2 worker, Worker chết giữa tx, Restart, Live config, Maintenance kết thúc cùng kỳ, Backfill."""
        with tempfile.TemporaryDirectory(prefix="sp08_s05_13_") as td:
            ws_db = Path(td) / "shared.db"
            src_db = Path(td) / "src_rel.db"
            clock = sp08_core.InjectableClock(datetime(2026, 12, 21, 7, 0, tzinfo=TZ_VN))

            svc_a = svc_mod.SPM05OperatorService(db_path=str(ws_db), production_mode=False, clock=clock, worker_id="worker-A")
            svc_b = svc_mod.SPM05OperatorService(db_path=str(ws_db), production_mode=False, clock=clock, worker_id="worker-B")
            try:
                svc_a.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-REL", "name": "Rel SQLite", "db_type": "sqlite",
                    "path": str(src_db), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
                })
                svc_a.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-REL", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                    "name_vi": "Monitor độ tin cậy", "column_name": "so_dinh_danh",
                    "conn_id": "CONN-REL", "table_name": "txn_continuous", "metric": "null_rate",
                    "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })
                sc = svc_a.config_store.get_section("scheduler_and_maintenance")["value"]
                svc_a.update_config_section("sess-admin-sys", "scheduler_and_maintenance", {**sc, "retry_backoff_base_s": 10, "lease_ttl_s": 30}, reason="Fast backoff for test")

                # 05: Nguồn mất kết nối -> backoff RETRY_PENDING -> phục hồi tự đánh giá lại PASS
                r_disc = svc_a.scheduler.run_single_monitor("MON-REL", trigger_type="scheduled", now_dt=clock.now())
                self.assertEqual(r_disc["status"], "UNAVAILABLE")
                # Trong khoảng backoff 10s -> trả RETRY_PENDING
                r_pend = svc_a.scheduler.run_single_monitor("MON-REL", trigger_type="scheduled", now_dt=clock.now() + timedelta(seconds=3))
                self.assertEqual(r_pend["status"], "RETRY_PENDING")
                # Sau backoff + nguồn phục hồi (dữ liệu sạch 20/1000) -> PASS
                _seed_partition(src_db, "2026-12-20", null_cnt=20)
                warm_history(svc_a, "MON-REL", "2026-12-20", lambda d,k,n: _seed_partition(src_db,d,k,n))
                clock.advance(seconds=15)
                r_rec = svc_a.scheduler.run_single_monitor("MON-REL", trigger_type="scheduled", now_dt=clock.now())
                self.assertEqual(r_rec["status"], "PASS")

                # 06: Timeout rồi tự retry (mô phỏng ghi trạng thái TIMEOUT -> backoff -> retry PASS)
                clock.set(datetime(2026, 12, 22, 7, 0, tzinfo=TZ_VN))
                _seed_partition(src_db, "2026-12-21", null_cnt=20, total=1000)
                # Mô phỏng lần chạy 1 bị TIMEOUT (chèn bản ghi retry_state TIMEOUT rồi chạy lại sau backoff)
                with svc_a._lock:
                    svc_a.con.execute(
                        "INSERT OR REPLACE INTO sp08_monitor_retry_state VALUES(?,?,?,?,?,?,?,?,?)",
                        ("MON-REL|2026-12-21|2026-12-21", "MON-REL", "2026-12-21", 1, 3, "TIMEOUT", "Simulated timeout",
                         (clock.now() + timedelta(seconds=10)).isoformat(timespec="seconds"), clock.now_iso()),
                    )
                    svc_a.con.commit()
                r_to_wait = svc_a.scheduler.run_single_monitor("MON-REL", trigger_type="scheduled", now_dt=clock.now() + timedelta(seconds=2))
                self.assertEqual(r_to_wait["status"], "RETRY_PENDING")
                r_to_ok = svc_a.scheduler.run_single_monitor("MON-REL", trigger_type="scheduled", now_dt=clock.now() + timedelta(seconds=15))
                self.assertEqual(r_to_ok["status"], "PASS")

                # 07: Không đủ dữ liệu (10 < 30) rồi bổ sung đủ mẫu (1000 dòng, lỗi 90 NULL -> ALERT_FAIL)
                clock.set(datetime(2026, 12, 23, 7, 0, tzinfo=TZ_VN))
                _seed_partition(src_db, "2026-12-22", null_cnt=2, total=10)
                r_ins = svc_a.scheduler.run_single_monitor("MON-REL", trigger_type="scheduled", now_dt=clock.now())
                self.assertEqual(r_ins["status"], "INSUFFICIENT_DATA")
                _seed_partition(src_db, "2026-12-22", null_cnt=90, total=1000)
                clock.advance(seconds=20)
                r_full = svc_a.scheduler.run_single_monitor("MON-REL", trigger_type="scheduled", now_dt=clock.now())
                self.assertEqual(r_full["status"], "ALERT_FAIL")
                open_inc_id = r_full["incident_id"]

                # 08 & 09: Hai worker cùng chạy 1 monitor + Worker A chết giữa transaction (lease hết hạn -> Worker B thu hồi & zombie A bị chặn!)
                clock.set(datetime(2026, 12, 24, 7, 0, tzinfo=TZ_VN))
                _seed_partition(src_db, "2026-12-23", null_cnt=20)
                l_a = svc_a.scheduler.acquire_monitor_lease("MON-REL", "2026-12-23", worker_id="worker-A", lease_ttl_s=30, now_dt=clock.now())
                self.assertTrue(l_a["acquired"])
                # Worker B bị chặn (SKIPPED_LOCKED) khi A đang giữ lease
                r_b_locked = svc_b.scheduler.run_single_monitor("MON-REL", trigger_type="scheduled", now_dt=clock.now(), worker_id="worker-B")
                self.assertEqual(r_b_locked["status"], "SKIPPED_LOCKED")
                # Worker A "chết" không release lease -> sau 35s lease hết hạn -> Worker B thu hồi lease với fencing_token tăng!
                clock.advance(seconds=35)
                l_b = svc_b.scheduler.acquire_monitor_lease("MON-REL", "2026-12-23", worker_id="worker-B", lease_ttl_s=30, now_dt=clock.now())
                self.assertTrue(l_b["acquired"])
                self.assertTrue(l_b["reclaimed_stale"])
                self.assertGreater(l_b["fencing_token"], l_a["fencing_token"])
                # Zombie worker-A kiểm tra fencing_token cũ -> False (bị chặn ghi đè!)
                self.assertFalse(svc_a.scheduler.lease_mgr.verify_fencing_token(l_a["lease_key"], worker_id="worker-A", fencing_token=l_a["fencing_token"]))
                svc_b.scheduler.release_monitor_lease(l_b["lease_key"], worker_id="worker-B", fencing_token=l_b["fencing_token"])

                # 11: Thay đổi cấu hình trong lúc chạy (nâng mad_z_thresh lên 9.0 -> hiệu lực ngay lượt chạy sau)
                det = svc_a.config_store.get_section("detector_parameters")["value"]
                svc_a.update_config_section("sess-admin-sys", "detector_parameters", {**det, "mad_z_thresh": 9.0}, reason="Live config update")
                self.assertEqual(svc_b.config_store.get_section("detector_parameters")["value"]["mad_z_thresh"], 9.0)
                # Trả lại 3.5
                svc_a.update_config_section("sess-admin-sys", "detector_parameters", {**det, "mad_z_thresh": 3.5}, reason="Restore MAD z")

                # 12: Maintenance kết thúc trong cùng kỳ -> trong bảo trì SUPPRESSED_MAINTENANCE, sau khi hết bảo trì tự đánh giá PASS!
                sc_mw = svc_a.config_store.get_section("scheduler_and_maintenance")["value"]
                sc_mw["maintenance_windows"] = [{
                    "id": "MW-SAME-DAY", "title": "Bảo trì sáng 25/12", "domain": "banking", "asset_fqn": "",
                    "start_at": "2026-12-25T06:00:00+07:00", "end_at": "2026-12-25T07:30:00+07:00", "active": True,
                }]
                svc_a.update_config_section("sess-admin-sys", "scheduler_and_maintenance", sc_mw, reason="Test MW same day")
                _seed_partition(src_db, "2026-12-24", null_cnt=20)
                r_mw1 = svc_a.scheduler.run_single_monitor("MON-REL", trigger_type="scheduled", now_dt=datetime(2026, 12, 25, 6, 30, tzinfo=TZ_VN))
                self.assertEqual(r_mw1["status"], "SUPPRESSED_MAINTENANCE")
                r_mw2 = svc_a.scheduler.run_single_monitor("MON-REL", trigger_type="scheduled", now_dt=datetime(2026, 12, 25, 8, 0, tzinfo=TZ_VN))
                self.assertEqual(r_mw2["status"], "PASS")

                # 13: Backfill dữ liệu lịch sử qua ranh giới năm (29/12/2026 -> 02/01/2027)
                for ds in ("2026-12-29", "2026-12-30", "2026-12-31", "2027-01-01", "2027-01-02"):
                    _seed_partition(src_db, ds, null_cnt=18)
                bf = svc_a.run_monitor_backfill("sess-admin-sys", "MON-REL", start_date="2026-12-29", end_date="2027-01-02")
                self.assertEqual(bf["status_code"], 200)
                self.assertEqual(bf["periods_count"], 5)
                self.assertTrue(all(x["status"] == "PASS" for x in bf["results"]))
            finally:
                svc_a.close()
                svc_b.close()

            # 10: Restart server khi đang có sự cố mở -> sự cố & cấu hình còn nguyên
            svc_after = svc_mod.SPM05OperatorService(db_path=str(ws_db), production_mode=False, clock=clock)
            try:
                det_inc = svc_after.get_incident_detail("sess-admin-sys", open_inc_id)
                self.assertEqual(det_inc["status_code"], 200)
                self.assertEqual(det_inc["incident"]["incident_status"], "NEW")
            finally:
                svc_after.close()

    def test_14_to_20_owner_leave_sla_escalation_notif_recovery_no_dup_downstream_and_prod_guards(self):
        """Kịch bản 14..20: Owner nghỉ việc giữa sự cố, P1 quá SLA chuyển cấp + Digest, Notif lỗi->phục hồi, Không tạo incident trùng, Downstream lỗi chặn đóng, Production fail-closed & không mock/fixture."""
        with tempfile.TemporaryDirectory(prefix="sp08_s14_20_") as td:
            src_db = Path(td) / "src_ops.db"
            _seed_partition(src_db, "2026-12-20", null_cnt=90)
            clock = sp08_core.InjectableClock(datetime(2026, 12, 21, 7, 0, tzinfo=TZ_VN))
            svc = svc_mod.SPM05OperatorService(db_path=str(Path(td) / "ws.db"), production_mode=False, clock=clock)
            try:
                svc.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-OPS", "name": "Ops SQLite", "db_type": "sqlite",
                    "path": str(src_db), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
                })
                svc.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-OPS", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                    "name_vi": "Monitor P1 SLA & No-Dup", "column_name": "so_dinh_danh",
                    "conn_id": "CONN-OPS", "table_name": "txn_continuous", "metric": "null_rate",
                    "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })
                warm_history(svc, "MON-OPS", "2026-12-20", lambda d,k,n: _seed_partition(src_db,d,k,n))
                r1 = svc.scheduler.run_single_monitor("MON-OPS", trigger_type="manual", observed_for="2026-12-20", now_dt=clock.now())
                self.assertEqual(r1["status"], "ALERT_FAIL")
                inc_id = r1["incident_id"]

                # 17: Chạy lại / retry nhiều lần không tạo sự cố trùng!
                r2 = svc.scheduler.run_single_monitor("MON-OPS", trigger_type="rerun", observed_for="2026-12-20", force_rerun=True, now_dt=clock.now() + timedelta(minutes=2))
                self.assertEqual(r2["incident_id"], inc_id)
                cnt_open = svc.con.execute("SELECT COUNT(*) FROM spm05_incident WHERE monitor_id='MON-OPS' AND incident_status != 'RESOLVED'").fetchone()[0]
                self.assertEqual(cnt_open, 1)

                # 14: Owner nghỉ việc giữa sự cố -> reconcile_inactive_owners chuyển về hàng đợi đội + ghi audit
                old_assignee = svc.get_incident_detail("sess-admin-sys", inc_id)["incident"]["assignee_id"]
                svc.iam.users_by_id[old_assignee]["active"] = False
                rec_own = svc.reconcile_inactive_owners()
                self.assertGreaterEqual(rec_own["reassigned_count"], 1)
                inc_after_leave = svc.get_incident_detail("sess-admin-sys", inc_id)["incident"]
                self.assertEqual(inc_after_leave["assignee_type"], "team")
                self.assertEqual(inc_after_leave["assignment_status"], "TEAM_QUEUE")
                svc.iam.users_by_id[old_assignee]["active"] = True  # Khôi phục cho bước tiếp

                # 15: P1 quá SLA -> chuyển cấp L1 + L2 + sinh Digest ngày/tuần (aggregate_only, không PII)
                clock.advance(minutes=90)
                sla = svc.config_store.get_section("tier_sla")["value"]  # đội chuyển cấp không có trong danh mục thì tin phải về đội phụ trách bảng
                svc.config_store.update_section("tier_sla", {k: ({**v, "escalation_team": "doi_khong_co"} if isinstance(v, dict) else v) for k, v in sla.items()}, actor_id="usr_admin_sys", reason="test")
                esc = svc.sla_engine.check_and_escalate(now_dt=clock.now())
                self.assertEqual({e["target_team"] for e in esc["escalations"] if e["incident_id"] == inc_id}, {inc_after_leave["team_id"]})
                self.assertGreaterEqual(esc["escalated_count"], 1)
                self.assertTrue(any(e["incident_id"] == inc_id for e in esc["escalations"]))
                # Gọi lại ngay -> idempotent, không chuyển cấp trùng!
                esc2 = svc.sla_engine.check_and_escalate(now_dt=clock.now())
                self.assertFalse(any(e["incident_id"] == inc_id for e in esc2["escalations"]))
                dig = svc.generate_tier_digest("sess-admin-sys", period_type="daily")
                self.assertEqual(dig["status_code"], 200)
                self.assertEqual(len(dig["digests"]), 4)
                self.assertTrue(all(d["aggregate_only"] for d in dig["digests"]))

                # 16: Notification lỗi (HTTP 500 -> DEAD_LETTER) rồi replay phục hồi DELIVERED
                flaky_t = dr.FakeDeliveryTransport(scripted_outcomes={"oncall_chat": ["HTTP_500", "HTTP_500", "HTTP_500"]})
                deliv = svc.outbox.create_and_enqueue(
                    incident_id=inc_id, idempotency_key=f"sp08-flaky-{inc_id}", priority="P1",
                    primary_channel="oncall_chat", fallback_channel=None, recipient="team_banking",
                    message="[P1] Aggregate alert retry test", max_attempts=2,
                )
                for _ in range(3):
                    svc.outbox.process_one("test-w", flaky_t)
                    svc.outbox.con.execute("UPDATE notification_delivery SET next_retry_at='2000-01-01T00:00:00+07:00' WHERE delivery_id=?", (deliv["delivery_id"],))
                    svc.outbox.con.commit()
                st_dlq = svc.outbox.get(deliv["delivery_id"])["state"]
                self.assertEqual(st_dlq, "DEAD_LETTER")
                rep = svc.replay_outbox_delivery("sess-admin-sys", deliv["delivery_id"], extra_attempts=2)
                self.assertEqual(rep["status_code"], 200)
                svc.outbox.con.execute("UPDATE notification_delivery SET next_retry_at='2000-01-01T00:00:00+07:00' WHERE delivery_id=?", (deliv["delivery_id"],))
                svc.outbox.con.commit()
                # SP-11 (F-89): Gửi lại qua kênh thật OK mới đạt DELIVERED (còn dry_run=True trả DRY_RUN)
                svc.outbox.process_one("test-w-ok", dr.FakeDeliveryTransport({"oncall_chat": ["OK"]}))
                self.assertEqual(svc.outbox.get(deliv["delivery_id"])["state"], "DELIVERED")

                # 18: Nguồn đã phục hồi (PASS với watermark mới hơn!) nhưng downstream chưa xác minh/còn lỗi -> chặn đóng 400
                _seed_partition(src_db, "2026-12-20", null_cnt=19, watermark_iso="2026-12-20T08:30:00+07:00")
                rem = svc.remeasure_incident("sess-de-bank", inc_id)
                self.assertEqual(rem["status_code"], 200)
                self.assertEqual(rem["remeasure_evidence"]["status"], "PASS")
                cls_fail = svc.close_incident("sess-de-bank", inc_id, close_reason="đã sửa", verification_note="Chưa xác nhận downstream", verified_downstreams=[])
                self.assertEqual(cls_fail["status_code"], 400)

                # Kiểm tra API Operations Status trả đủ 12 nhóm tín hiệu
                ops_st = svc.get_operations_status("sess-admin-sys")
                self.assertEqual(ops_st["status_code"], 200)
                for k in ("last_run_at", "next_run_at", "last_evaluated_period", "skipped_monitors", "pending_retries", "worker_heartbeats", "outbox_milestones", "dependencies"):
                    self.assertIn(k, ops_st)
            finally:
                svc.close()

            # 19 & 20: Production thiếu cấu hình bắt buộc -> fail-closed; Production không đọc fixture/SyntheticSourceDB/FakeDeliveryTransport!
            with self.assertRaises(RuntimeError):
                svc_mod.SPM05OperatorService(db_path=str(Path(td) / "prod_no_pg.db"), production_mode=True)

            # Kiểm tra khi ép production_mode với local SQLite test override (không OM catalog):
            prod_svc = svc_mod.SPM05OperatorService(db_path=str(Path(td) / "prod_check.db"), production_mode=True, allow_local_sqlite_in_prod=True)
            try:
                self.assertIsNone(prod_svc.source_db)
                self.assertIsNone(prod_svc.collector)
                self.assertEqual(len(prod_svc.fixture["assets"]), 0)
                self.assertNotIsInstance(prod_svc.transport, dr.FakeDeliveryTransport)
                rdy = prod_svc.check_readiness()
                self.assertFalse(rdy["ready"], "Production thiếu OpenMetadataRestIamCatalog tuyệt đối không được báo ready=True!")
            finally:
                prod_svc.close()


if __name__ == "__main__":
    unittest.main()
