"""SP-M01.1 Regression Tests for Agent 4 — Integration Correctness (F-37 & F-38).

TDD (T-02): Reproduces F-37 (lost P3->P2->P1/downstream/lifecycle sync updates)
and F-38 (hardcoded +60000ms close_ts_ms instead of injectable FakeClock and
separated timestamps) on base commit a390d83 before applying fixes.
"""
from datetime import date, timedelta
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "datamind_deploy"))

import om_e2e_service
import om_offline_sync


class SPM011IntegrationFixesTests(unittest.TestCase):
    def test_01_f37_p3_p2_p1_escalation_downstream_and_lifecycle_sync_preserves_evidence_and_idempotency(self):
        """F-37: Sync must propagate P3->P2->P1, downstream, and lifecycle changes while preserving F-30 invariants."""
        svc = om_e2e_service.OfflineWorkspaceService(seed_scenarios=False)
        try:
            # Insert a real P3 root incident + matching result in EW Engine
            svc.engine.con.execute(
                """
                INSERT INTO incident(id, table_name, monitor_ids, parent_id, severity, priority, status, opened_at, first_anomaly_at, last_anomaly_for)
                VALUES(41, 'raw_giao_dich', '["LW06.raw.so_dinh_danh.null"]', NULL, 'Thấp', 'P3', 'mới',
                       '2026-12-01T05:00:00+07:00', '2026-12-01T05:00:00+07:00', '2026-11-30')
                """
            )
            svc.engine.con.execute(
                """
                INSERT INTO result(monitor_id, point_id, table_name, column_name, metric, segment_key, observed_for,
                                   collected_at, status, mode, value, lo, hi, score, detail, injected, incident_id)
                VALUES('LW06.raw.so_dinh_danh.null', 1, 'raw_giao_dich', 'so_dinh_danh', 'null_rate', '', '2026-11-30',
                       '2026-12-01T05:00:00+07:00', 'FAIL', 'ACTIVE', 0.073, 0.014, 0.026, 20.5, 'null spike', 0, 41)
                """
            )
            svc.engine.con.commit()

            # 1) Initial sync -> OM has P3, event_version=1
            res1 = svc.sync_engine_incidents_to_om()
            key = "EW-INC-041"
            self.assertIn(key, res1["synced_keys"])
            self.assertEqual(res1["flush"]["sent"], 1)
            om_inc_1 = svc.transport.get_incident(key)
            self.assertEqual(om_inc_1["priority"], "P3")
            orig_ev = dict(svc.incident_meta[key]["original_evidence"])
            notif_count_p3 = svc.om_con.execute(
                "SELECT COUNT(*) FROM om_notifications_sent WHERE root_incident_key = ?", (key,)
            ).fetchone()[0]

            # 2) Repeat sync with NO changes -> strictly idempotent (sent=0, version stays 1, no duplicate notification)
            res_noop = svc.sync_engine_incidents_to_om()
            self.assertEqual(res_noop["flush"]["sent"], 0)
            self.assertEqual(svc.incident_meta[key]["event_version"], 1)
            self.assertEqual(
                svc.om_con.execute(
                    "SELECT COUNT(*) FROM om_notifications_sent WHERE root_incident_key = ?", (key,)
                ).fetchone()[0],
                notif_count_p3,
            )

            # 3) EW escalates P3 -> P2 and a new downstream impact appears
            svc.engine.con.execute("UPDATE incident SET priority = 'P2', severity = 'Trung bình' WHERE id = 41")
            svc.engine.con.commit()
            svc.om_con.execute(
                """
                INSERT OR IGNORE INTO om_lineage_edges(
                    upstream_asset_id, downstream_asset_id, downstream_fqn, downstream_name, downstream_type
                ) VALUES('tbl-dwh-raw-gd', 'rpt-extra-09', 'bi.reports.extra_09', 'Báo cáo bổ sung 09', 'dashboard')
                """
            )
            svc.om_con.commit()

            res_p2 = svc.sync_engine_incidents_to_om()
            self.assertEqual(res_p2["flush"]["sent"], 1, "F-37: Nâng cấp P3->P2 phải được đẩy sang OM qua outbox")
            om_inc_2 = svc.transport.get_incident(key)
            self.assertEqual(om_inc_2["priority"], "P2")
            self.assertIn("rpt-extra-09", {d["id"] for d in om_inc_2["downstream_impacts"]})
            self.assertEqual(svc.incident_meta[key]["event_version"], 2)
            self.assertEqual(svc.incident_meta[key]["original_evidence"], orig_ev)

            # 4) Remeasure PASS -> stores remeasurement_evidence (event_version=3)
            svc.set_source_scenario("tbl-dwh-raw-gd", "null_rate", "2026-11-30", "fully_fixed_pass")
            # Seed minimal history in engine so LW06 evaluates PASS on clean 0.02
            for idx, v in enumerate(om_e2e_service.ORIGINAL_NULL_HIST):
                d = date(2026, 10, 19) + timedelta(days=idx * 7)
                svc.engine.ingest({
                    "table_name": "raw_giao_dich",
                    "column_name": "so_dinh_danh",
                    "metric": "null_rate",
                    "observed_for": d.isoformat(),
                    "collected_at": f"{d.isoformat()}T05:00:00+07:00",
                    "value": v / 100.0,
                    "numerator": v * 1e4,
                    "denominator": 1e6,
                    "is_final": 1,
                })
            svc.engine.con.execute("UPDATE metric_point SET is_final = 1")
            svc.engine.con.commit()
            r_rem = svc.remeasure_incident("sess-usr-op-01", key)
            self.assertEqual(r_rem["status_code"], 200)
            self.assertEqual(svc.incident_meta[key]["event_version"], 3)
            rem_ev = dict(svc.incident_meta[key]["remeasurement_evidence"])

            # 5) EW escalates P2 -> P1 + lifecycle acked -> sync MUST update OM to P1 WITHOUT losing remeasurement_evidence or resetting version!
            svc.engine.con.execute(
                "UPDATE incident SET priority = 'P1', severity = 'Cao', status = 'đã tiếp nhận' WHERE id = 41"
            )
            svc.engine.con.commit()
            res_p1 = svc.sync_engine_incidents_to_om()
            self.assertEqual(res_p1["flush"]["sent"], 1, "F-37: Nâng cấp P2->P1 phải được đẩy sang OM qua toàn service")
            om_inc_3 = svc.transport.get_incident(key)
            self.assertEqual(om_inc_3["priority"], "P1")
            self.assertEqual(svc.incident_meta[key]["event_version"], 4)
            self.assertEqual(svc.incident_meta[key]["original_evidence"], orig_ev)
            self.assertEqual(svc.incident_meta[key]["remeasurement_evidence"], rem_ev)

            # 6) Repeat sync after P1 -> idempotent (sent=0, no duplicate P1 notification)
            notif_p1 = svc.om_con.execute(
                "SELECT COUNT(*) FROM om_notifications_sent WHERE root_incident_key = ? AND priority = 'P1'", (key,)
            ).fetchone()[0]
            self.assertEqual(notif_p1, 1)
            res_idem = svc.sync_engine_incidents_to_om()
            self.assertEqual(res_idem["flush"]["sent"], 0)
            notif_p1_after = svc.om_con.execute(
                "SELECT COUNT(*) FROM om_notifications_sent WHERE root_incident_key = ? AND priority = 'P1'", (key,)
            ).fetchone()[0]
            self.assertEqual(notif_p1_after, 1)
        finally:
            svc.close()

    def test_02_f38_fake_clock_ttl_boundary_restart_skew_late_result_and_no_plus_60s(self):
        """F-38: Injectable FakeClock with separated timestamps; exact TTL, expiry across restart, clock skew, late result, no +60s."""
        with tempfile.TemporaryDirectory(prefix="spm011_clock_") as td:
            t0 = 1_800_050_000_000  # deterministic epoch ms
            clock = om_e2e_service.FakeClock(t0)
            svc = om_e2e_service.OfflineWorkspaceService(db_dir=td, clock=clock)
            try:
                svc.policy = om_offline_sync.IncidentPolicy(evidence_max_age_ms=600_000)  # 10 min TTL
                svc.worker.policy = svc.policy
                svc.transport.policy = svc.policy

                op = "sess-usr-op-01"
                ws = svc.get_workspace_snapshot(op)
                null_inc = next(i for i in ws["incidents"] if i["metric"] == "null_rate")
                dup_inc = next(i for i in ws["incidents"] if i["metric"] == "duplicate_count")
                key_a = null_inc["correlation_key"]
                key_b = dup_inc["correlation_key"]

                # 1) Remeasure PASS on key_a at t0 + 10_000ms
                clock.advance_ms(10_000)
                t_ver_a = clock.now_ms()
                svc.set_source_scenario(null_inc["asset_id"], null_inc["metric"], null_inc["period"], "fully_fixed_pass")
                r_rem = svc.remeasure_incident(op, key_a)
                self.assertEqual(r_rem["status_code"], 200)
                ts_bundle = r_rem["timestamps"]
                for k in ("event_time_ms", "ingestion_time_ms", "processing_time_ms", "verification_time_ms"):
                    self.assertIn(k, ts_bundle)
                self.assertEqual(ts_bundle["verification_time_ms"], t_ver_a)

                # 2) Close right AT exact TTL boundary (age == 600_000ms) -> MUST PASS, and close_time_ms == clock.now_ms() (NO +60s!)
                det_a = svc.get_incident_detail(op, key_a)
                dn_a = [d["id"] for d in det_a["lineage_impacts"]]
                clock.advance_ms(600_000)
                expected_close_a = clock.now_ms()
                r_close_a = svc.close_incident(op, key_a, verification_note="Đóng đúng biên TTL", verified_downstream_ids=dn_a)
                self.assertEqual(r_close_a["status_code"], 200)
                self.assertEqual(r_close_a["timestamps"]["close_time_ms"], expected_close_a)
                self.assertNotEqual(
                    r_close_a["timestamps"]["close_time_ms"],
                    int(svc.incident_meta[key_a]["last_ts_ms"]) + 60_000,
                    "F-38: Tuyệt đối không tự cộng 60 giây khi đóng",
                )

                # 3) Remeasure PASS on key_b, then test clock skew (negative age) -> MUST REJECT 400
                clock.advance_ms(5_000)
                t_ver_b = clock.now_ms()
                svc.set_source_scenario(dup_inc["asset_id"], dup_inc["metric"], dup_inc["period"], "fully_fixed_pass")
                self.assertEqual(svc.remeasure_incident(op, key_b)["status_code"], 200)
                det_b = svc.get_incident_detail(op, key_b)
                dn_b = [d["id"] for d in det_b["lineage_impacts"]]

                # Simulate severe backwards clock skew (-120s before verification_time_ms)
                clock.set_ms(t_ver_b - 120_000)
                r_skew = svc.close_incident(op, key_b, verification_note="Thử đóng khi đồng hồ lùi", verified_downstream_ids=dn_b)
                self.assertEqual(r_skew["status_code"], 400, "F-38: Sai lệch đồng hồ lùi phải bị từ chối")
                self.assertIn("lệch đồng hồ", r_skew["error"].lower())

                # 4) Late-arriving event_time_ms older than current verification must NOT extend verification_time_ms
                clock.set_ms(t_ver_b + 300_000)
                r_late = svc.remeasure_incident(op, key_b, event_time_ms=t_ver_b - 900_000)
                self.assertEqual(r_late["status_code"], 409, "F-38: Kết quả đến muộn không được ghi đè hoặc gia hạn TTL")
                self.assertEqual(svc.incident_meta[key_b]["verification_time_ms"], t_ver_b)
            finally:
                svc.close()

            # 5) Restart service AFTER TTL expires (t_ver_b + 600_001ms) -> MUST REJECT 400!
            clock.set_ms(t_ver_b + 600_001)
            svc2 = om_e2e_service.OfflineWorkspaceService(db_dir=td, clock=clock)
            try:
                svc2.policy = om_offline_sync.IncidentPolicy(evidence_max_age_ms=600_000)
                svc2.worker.policy = svc2.policy
                svc2.transport.policy = svc2.policy
                det_b2 = svc2.get_incident_detail("sess-usr-op-01", key_b)
                dn_b2 = [d["id"] for d in det_b2["lineage_impacts"]]
                r_exp = svc2.close_incident("sess-usr-op-01", key_b, verification_note="Quá TTL sau restart", verified_downstream_ids=dn_b2)
                self.assertEqual(r_exp["status_code"], 400, "F-38: Hết hạn TTL sau restart phải bị chặn")
            finally:
                svc2.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
