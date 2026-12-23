"""SP-M02 Agent 5 — Regression Tests for Integration Event Correctness (F-40 & F-41).

TDD (T-02): Reproduces F-40 (priority change after PASS + source_disconnected 503
forges Failed TestCaseResult on OM) and F-41 (direct EW close reports sent=1 while
OM stays New with no conflict/reconciliation) on base d1a30f4 before fixing.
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


class SPM02IntegrationEventTests(unittest.TestCase):
    def _seed_single_p3_incident(self, svc):
        svc.engine.con.execute(
            """
            INSERT INTO incident(id, table_name, monitor_ids, parent_id, severity, priority, status, opened_at, first_anomaly_at, last_anomaly_for)
            VALUES(51, 'raw_giao_dich', '["LW06.raw.so_dinh_danh.null"]', NULL, 'Thấp', 'P3', 'mới',
                   '2026-12-01T05:00:00+07:00', '2026-12-01T05:00:00+07:00', '2026-11-30')
            """
        )
        svc.engine.con.execute(
            """
            INSERT INTO result(monitor_id, point_id, table_name, column_name, metric, segment_key, observed_for,
                               collected_at, status, mode, value, lo, hi, score, detail, injected, incident_id)
            VALUES('LW06.raw.so_dinh_danh.null', 1, 'raw_giao_dich', 'so_dinh_danh', 'null_rate', '', '2026-11-30',
                   '2026-12-01T05:00:00+07:00', 'FAIL', 'ACTIVE', 0.073, 0.014, 0.026, 20.5, 'null spike', 0, 51)
            """
        )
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

    def test_01_f40_priority_change_after_pass_and_source_disconnected_never_creates_failed_test_result(self):
        """F-40: PASS -> source_disconnected (503) -> priority change -> sync MUST keep OM Success and NOT create TestCaseResult."""
        svc = om_e2e_service.OfflineWorkspaceService(seed_scenarios=False)
        try:
            self._seed_single_p3_incident(svc)
            key = "EW-INC-051"
            svc.sync_engine_incidents_to_om()
            tc_fqn = svc.worker.get_id_map("LW06_raw_so_dinh_danh_null")["test_case_fqn"]

            # 1) Measure PASS -> OM latest_result_status becomes Success
            svc.set_source_scenario("tbl-dwh-raw-gd", "null_rate", "2026-11-30", "fully_fixed_pass")
            self.assertEqual(svc.remeasure_incident("sess-usr-op-01", key)["status_code"], 200)
            self.assertEqual(svc.transport.get_incident(key)["latest_result_status"], "Success")
            results_count_after_pass = len(svc.transport.list_test_case_results(tc_fqn))

            # 2) Source disconnected -> HTTP 503 (MeasurementUnavailable, NOT a Failed measurement!)
            svc.set_source_scenario("tbl-dwh-raw-gd", "null_rate", "2026-11-30", "source_disconnected")
            r503 = svc.remeasure_incident("sess-usr-op-01", key)
            self.assertEqual(r503["status_code"], 503)
            self.assertEqual(len(svc.transport.list_test_case_results(tc_fqn)), results_count_after_pass)

            # 3) Priority escalates P3 -> P2 -> P1 while source is disconnected -> Sync!
            svc.engine.con.execute("UPDATE incident SET priority = 'P2' WHERE id = 51")
            svc.engine.con.commit()
            svc.sync_engine_incidents_to_om()
            svc.engine.con.execute("UPDATE incident SET priority = 'P1' WHERE id = 51")
            svc.engine.con.commit()
            res_p1 = svc.sync_engine_incidents_to_om()

            om_inc = svc.transport.get_incident(key)
            self.assertEqual(om_inc["priority"], "P1", "Priority must escalate to P1 on OM")
            self.assertEqual(
                om_inc["latest_result_status"],
                "Success",
                "F-40: Priority change during source_disconnected MUST NOT flip OM latest_result_status from Success to Failed!",
            )
            self.assertEqual(
                len(svc.transport.list_test_case_results(tc_fqn)),
                results_count_after_pass,
                "F-40: Metadata/priority changes MUST NOT create new TestCaseResult rows!",
            )
            # Explicit event taxonomy check
            self.assertIn("PriorityChanged", res_p1.get("event_types_emitted", []))
            # No duplicate P1 notifications on repeat sync
            p1_notifs = svc.om_con.execute(
                "SELECT COUNT(*) FROM om_notifications_sent WHERE root_incident_key = ? AND priority = 'P1'",
                (key,),
            ).fetchone()[0]
            self.assertEqual(p1_notifs, 1)
            svc.sync_engine_incidents_to_om()
            p1_notifs_after = svc.om_con.execute(
                "SELECT COUNT(*) FROM om_notifications_sent WHERE root_incident_key = ? AND priority = 'P1'",
                (key,),
            ).fetchone()[0]
            self.assertEqual(p1_notifs_after, 1)
        finally:
            svc.close()

    def test_02_f41_direct_ew_close_records_workflow_conflict_and_never_falsely_reports_synced_success(self):
        """F-41: OM owns workflow in integrated mode; direct EW close while OM=New MUST raise conflict & needs_reconcile."""
        with tempfile.TemporaryDirectory(prefix="spm02_f41_") as td:
            svc = om_e2e_service.OfflineWorkspaceService(db_dir=td, seed_scenarios=False)
            try:
                self._seed_single_p3_incident(svc)
                key = "EW-INC-051"
                svc.sync_engine_incidents_to_om()
                orig_ev = dict(svc.incident_meta[key]["original_evidence"])
                tc_fqn = svc.worker.get_id_map("LW06_raw_so_dinh_danh_null")["test_case_fqn"]
                tc_count_before = len(svc.transport.list_test_case_results(tc_fqn))

                # Assignee change on OM (OM workflow owner) + direct EW close (bypassing OM -> workflow conflict!)
                task_id = svc.transport.get_incident(key)["task_id"]
                self.assertEqual(svc.assign_incident("sess-usr-op-01", key, "usr-st-02", "user")["status_code"], 200)
                svc.engine.close(51, "đã sửa", root_cause="Closed directly in EW", actor="direct-script")
                svc.engine.con.commit()

                sync_res = svc.sync_engine_incidents_to_om()
                # MUST record workflow conflict and needs_reconcile, NOT fabricate a TestCaseResult or claim clean close!
                self.assertTrue(
                    any(c["correlation_key"] == key and c["conflict_type"] == "ew_closed_while_om_open"
                        for c in sync_res.get("workflow_conflicts", [])),
                    f"F-41: Direct EW close while OM open must be flagged in workflow_conflicts: {sync_res}",
                )
                self.assertEqual(
                    len(svc.transport.list_test_case_results(tc_fqn)),
                    tc_count_before,
                    "F-41: Lifecycle conflict MUST NOT create a fake TestCaseResult!",
                )
                self.assertNotEqual(svc.transport.get_incident(key)["status"], "Resolved")
                self.assertEqual(svc.incident_meta[key]["original_evidence"], orig_ev)
                # Concurrent update + restart preserves conflict log and assignee
                self.assertEqual(svc.transport.tasks[task_id]["assignee_id"], "usr-st-02")
            finally:
                svc.close()

            # Restart and verify conflict + evidence persisted cleanly
            svc2 = om_e2e_service.OfflineWorkspaceService(db_dir=td, seed_scenarios=False)
            try:
                conflicts = svc2.list_workflow_conflicts()
                self.assertTrue(any(c["correlation_key"] == key for c in conflicts))
                self.assertEqual(svc2.incident_meta[key]["original_evidence"], orig_ev)
            finally:
                svc2.close()

    def test_03_f40_f41_explicit_event_types_and_om_retry_timeout_without_losing_evidence(self):
        """Verify all 7 explicit event types exist and metadata retry/timeout keeps evidence & zero duplicate notifications."""
        expected = {
            "MeasurementRecorded",
            "MeasurementUnavailable",
            "PriorityChanged",
            "DownstreamChanged",
            "IncidentAcknowledged",
            "IncidentAssigned",
            "IncidentClosed",
        }
        self.assertTrue(expected.issubset(set(om_offline_sync.INTEGRATION_EVENT_TYPES)))

        svc = om_e2e_service.OfflineWorkspaceService(seed_scenarios=False)
        try:
            self._seed_single_p3_incident(svc)
            key = "EW-INC-051"
            svc.sync_engine_incidents_to_om()
            orig_ev = dict(svc.incident_meta[key]["original_evidence"])

            # Simulate transient OM timeout during priority update -> retry succeeds cleanly
            svc.engine.con.execute("UPDATE incident SET priority = 'P1' WHERE id = 51")
            svc.engine.con.commit()
            svc.transport.fail_before_write_once = True
            res_fail = svc.sync_engine_incidents_to_om()
            self.assertEqual(res_fail["flush"]["retryable"], 1)
            # Retry flush succeeds
            res_retry = svc.worker.flush_outbox(now_ms=svc.clock.now_ms() + 60_000)
            self.assertEqual(res_retry["sent"], 1)
            self.assertEqual(svc.transport.get_incident(key)["priority"], "P1")
            self.assertEqual(svc.incident_meta[key]["original_evidence"], orig_ev)
        finally:
            svc.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
