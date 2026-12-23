"""SP-05C.1 Regression Tests cho Giai đoạn A (F-27, F-28/F-26, F-29, F-30, F-31).

Thiết kế theo quy tắc T-02: tái hiện toàn bộ 5 lỗi trên nền 90e8dd0 trước khi sửa, sau đó xác minh xanh.
Thuần offline (không dựng OpenMetadata, không kết nối Datamind, không sửa thuật toán dq_ew/).
"""
from contextlib import closing
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "datamind_deploy"))

import om_e2e_service
import om_iam_catalog
import om_offline_sync


class SP05C1IntegrityFixesTests(unittest.TestCase):
    def test_01_f27_close_disconnect_before_om_write_never_closes_ew_on_reconcile(self):
        svc = om_e2e_service.OfflineWorkspaceService()
        try:
            op = "sess-usr-op-01"
            ws = svc.get_workspace_snapshot(op)
            target = next(i for i in ws["incidents"] if i["metric"] == "null_rate")
            key = target["correlation_key"]

            # Khắc phục nguồn -> đo lại PASS
            svc.set_source_scenario(target["asset_id"], target["metric"], target["period"], "fully_fixed_pass")
            self.assertEqual(svc.remeasure_incident(op, key)["status_code"], 200)
            det = svc.get_incident_detail(op, key)
            dn_ids = [d["id"] for d in det["lineage_impacts"]]

            # 1) Ngắt kết nối OM TRƯỚC KHI OM kiểm tra trạng thái -> 503 an toàn
            svc.transport.offline = True
            res_pre = svc.close_incident(
                op, key, verification_note="Xác minh đủ", verified_downstream_ids=dn_ids
            )
            self.assertEqual(res_pre["status_code"], 503)
            svc.transport.offline = False

            # 2) Ngắt kết nối OM ĐÚNG LÚC sau khi ghi hàng đợi pending nhưng TRƯỚC KHI OM ghi nhận manual_close_incident!
            res = svc.close_incident(
                op,
                key,
                verification_note="Xác minh đủ",
                verified_downstream_ids=dn_ids,
                _inject_om_disconnect_before_close=True,
            )
            self.assertEqual(res["status_code"], 503)
            q_pend = svc.om_con.execute(
                "SELECT state FROM om_close_reconcile_queue WHERE correlation_key = ?", (key,)
            ).fetchone()
            self.assertEqual(q_pend["state"], "pending")

            # Khi OM vẫn offline -> reconcile_close_states() KHÔNG được đóng EW Engine!
            rec_off = svc.reconcile_close_states()
            self.assertEqual(rec_off["reconciled_count"], 0)
            ew_row_off = svc.engine.con.execute(
                "SELECT status FROM incident WHERE id = ?",
                (svc.incident_meta[key]["ew_incident_id"],),
            ).fetchone()
            self.assertNotEqual(ew_row_off["status"], "đã xử lý", "F-27: OM đang offline, tuyệt đối không được đóng EW")

            # OM online trở lại NHƯNG OM vẫn ở trạng thái New/InProgress (chưa từng đóng!)
            svc.transport.offline = False
            self.assertNotEqual(svc.transport.get_incident(key)["status"], "Resolved")
            rec_open = svc.reconcile_close_states()
            self.assertEqual(rec_open["reconciled_count"], 0, "F-27: OM chưa Resolved -> không được coi là thành công")
            ew_row_open = svc.engine.con.execute(
                "SELECT status FROM incident WHERE id = ?",
                (svc.incident_meta[key]["ew_incident_id"],),
            ).fetchone()
            self.assertNotEqual(ew_row_open["status"], "đã xử lý", "F-27: OM=New/InProgress thì EW không được chuyển 'đã xử lý'")

            # Gọi reconcile lần 2 phải idempotent
            self.assertEqual(svc.reconcile_close_states()["reconciled_count"], 0)

            # Kiểm tra phân biệt trạng thái pending / remote_confirmed / needs_reconcile / completed khi lỗi xảy ra SAU OM close
            res_mid = svc.close_incident(
                op,
                key,
                verification_note="Đóng lại khi OM online",
                verified_downstream_ids=dn_ids,
                _inject_ew_close_error=True,
            )
            self.assertEqual(res_mid["status_code"], 500)
            q_row = svc.om_con.execute(
                "SELECT state FROM om_close_reconcile_queue WHERE correlation_key = ?", (key,)
            ).fetchone()
            self.assertEqual(q_row["state"], "needs_reconcile")

            # Bây giờ OM thật sự đã Resolved -> reconcile đọc lại OM và đóng EW nhất quán
            rec_ok = svc.reconcile_close_states()
            self.assertEqual(rec_ok["reconciled_count"], 1)
            self.assertEqual(svc.reconcile_close_states()["reconciled_count"], 0, "Retry reconcile phải idempotent")
            q_done = svc.om_con.execute(
                "SELECT state FROM om_close_reconcile_queue WHERE correlation_key = ?", (key,)
            ).fetchone()
            self.assertEqual(q_done["state"], "completed")
        finally:
            svc.close()

    def test_02_f28_f26_stale_worker_after_lease_expiry_cannot_overwrite_worker_b_sent_state(self):
        """F-28 (F-26 ban đầu): 2 SQLite connection độc lập + lịch thực thi có kiểm soát (Worker A chậm -> B xong -> A timeout muộn)."""
        with tempfile.TemporaryDirectory(prefix="sp05c1_fence_") as td:
            db_path = Path(td) / "fencing.db"
            tr = om_offline_sync.FakeOMTransport()

            with closing(sqlite3.connect(str(db_path), timeout=10.0)) as con_a, closing(
                sqlite3.connect(str(db_path), timeout=10.0)
            ) as con_b:
                fixture = om_iam_catalog.build_sp02_fixture()
                cat = om_iam_catalog.CatalogRepository(con_a)
                cat.sync_fixture(fixture)
                orders = cat.get_by_fqn("svc.db.sales.orders")

                wa = om_offline_sync.OfflineIntegrationWorker(con_a, tr, worker_id="worker-A", lease_ms=5000)
                wb = om_offline_sync.OfflineIntegrationWorker(con_b, tr, worker_id="worker-B", lease_ms=5000)
                wa.ensure_test_case("EW01_fence", orders["asset_id"], orders["fqn"], "ew_sla")
                q = wa.enqueue_ew_result(
                    monitor_id="EW01_fence",
                    root_incident_key="FENCE-01",
                    priority="P1",
                    period="2026-12-22",
                    ew_status="FAIL",
                    timestamp_ms=1800020000000,
                    aggregates={"observed": 145.0, "threshold": 45.0},
                    downstream_impacts=orders["downstream_impacts"],
                )
                ob_id = q["outbox_id"]

                # Bước 1: Worker A nhận lease tại t=10000 (lease_version=1, hết hạn tại t=15000)
                claimed_a = wa._claim_batch(batch_size=1, now_ms=10000)
                self.assertEqual(len(claimed_a), 1)
                self.assertEqual(claimed_a[0]["lease_version"], 1)

                # Bước 2-4: Worker A bị chậm -> quá hạn lease (t=16000) -> Worker B trên connection độc lập nhận lại (lease_version=2) và gửi thành công!
                stats_b = wb.flush_outbox(batch_size=1, now_ms=16000)
                self.assertEqual(stats_b["sent"], 1)
                row_after_b = con_b.execute(
                    "SELECT state, lease_version, claimed_by FROM om_outbox WHERE id = ?", (ob_id,)
                ).fetchone()
                self.assertEqual(row_after_b["state"], "sent")
                self.assertEqual(row_after_b["lease_version"], 2)

                # Bước 5: Worker A tỉnh dậy với lỗi TimeoutError muộn -> cố xử lý nốt claimed_a (lease_version=1 đã cũ)!
                # KHÔNG ĐƯỢC ghi đè state='sent' của Worker B thành 'failed_retryable' hay 'dead_letter'!
                stats_a = wa._process_claimed_rows(claimed_a, cur_ms=17000, _force_error=TimeoutError("Late timeout on worker A"))
                self.assertEqual(stats_a["lease_lost"], 1)

                row_final = con_b.execute(
                    "SELECT state, lease_version, last_error FROM om_outbox WHERE id = ?", (ob_id,)
                ).fetchone()
                self.assertEqual(row_final["state"], "sent", "F-28: Worker A mất lease KHÔNG được ghi đè state='sent' của Worker B")
                self.assertEqual(row_final["lease_version"], 2)
                self.assertEqual(row_final["last_error"], "")

    def test_03_f29_pass_then_source_disconnected_blocks_normal_close_and_supports_evidence_expiry(self):
        svc = om_e2e_service.OfflineWorkspaceService()
        try:
            op = "sess-usr-op-01"
            ws = svc.get_workspace_snapshot(op)
            target = next(i for i in ws["incidents"] if i["metric"] == "null_rate")
            key = target["correlation_key"]

            # 1) Đo lại PASS thành công
            svc.set_source_scenario(target["asset_id"], target["metric"], target["period"], "fully_fixed_pass")
            self.assertEqual(svc.remeasure_incident(op, key)["status_code"], 200)
            det = svc.get_incident_detail(op, key)
            dn_ids = [d["id"] for d in det["lineage_impacts"]]

            # 2) Nguồn sau đó mất kết nối -> đo lại trả HTTP 503
            svc.set_source_scenario(target["asset_id"], target["metric"], target["period"], "source_disconnected")
            r503 = svc.remeasure_incident(op, key)
            self.assertEqual(r503["status_code"], 503)

            # 3) Thử đóng thông thường (close_reason="đã sửa") bằng PASS cũ -> PHẢI BỊ CHẶN HTTP 400!
            r_close = svc.close_incident(
                op, key, verification_note="Thử đóng bằng PASS cũ sau khi mất kết nối 503", verified_downstream_ids=dn_ids
            )
            self.assertEqual(r_close["status_code"], 400, "F-29: Lần đo mới nhất 503 không xác minh được thì phải chặn đóng thông thường")
            self.assertNotEqual(svc.transport.get_incident(key)["status"], "Resolved")

            # 4) Kiểm tra hiệu lực bằng chứng cấu hình được (evidence_max_age_ms): PASS quá hạn cũng bị chặn
            svc.set_source_scenario(target["asset_id"], target["metric"], target["period"], "fully_fixed_pass")
            self.assertEqual(svc.remeasure_incident(op, key)["status_code"], 200)
            svc.policy = om_offline_sync.IncidentPolicy(evidence_max_age_ms=1000)
            svc.worker.policy = svc.policy
            svc.transport.policy = svc.policy
            # Giả lập thời điểm đóng cách last_success_at_ms > 1000ms
            meta = svc.incident_meta[key]
            meta["last_success_at_ms"] = int(meta["last_ts_ms"]) - 500000
            svc._save_incident_meta(meta)
            r_expired = svc.close_incident(
                op, key, verification_note="Bằng chứng PASS đã hết hạn", verified_downstream_ids=dn_ids
            )
            self.assertEqual(r_expired["status_code"], 400, "F-29: Bằng chứng PASS hết hạn theo chính sách phải bị chặn")

            # 5) Đóng bằng lý do ngoại lệ được duyệt (ví dụ 'báo động giả') vẫn cho phép theo chính sách cấu hình
            r_exc = svc.close_incident(
                op,
                key,
                verification_note="Đã duyệt ngoại lệ báo động giả",
                verified_downstream_ids=dn_ids,
                close_reason="báo động giả",
            )
            self.assertEqual(r_exc["status_code"], 200)
        finally:
            svc.close()

    def test_04_f30_repeat_sync_after_remeasure_and_restart_preserves_event_version_and_remeasure_evidence(self):
        with tempfile.TemporaryDirectory(prefix="sp05c1_f30_") as td:
            svc = om_e2e_service.OfflineWorkspaceService(db_dir=td)
            try:
                op = "sess-usr-op-01"
                ws = svc.get_workspace_snapshot(op)
                target = next(i for i in ws["incidents"] if i["metric"] == "null_rate")
                key = target["correlation_key"]
                svc.set_source_scenario(target["asset_id"], target["metric"], target["period"], "fully_fixed_pass")
                self.assertEqual(svc.remeasure_incident(op, key)["status_code"], 200)
                before_meta = dict(svc.incident_meta[key])
                self.assertEqual(before_meta["event_version"], 2)
                self.assertIsNotNone(before_meta["remeasurement_evidence"])

                # Gọi sync_engine_incidents_to_om() lặp lại nhiều lần -> KHÔNG được reset version về 1 hay xóa remeasurement_evidence!
                svc.sync_engine_incidents_to_om()
                svc.sync_engine_incidents_to_om()
                after_meta = svc.incident_meta[key]
                self.assertEqual(after_meta["event_version"], 2, "F-30: sync lặp không được reset event_version về 1")
                self.assertIsNotNone(after_meta["remeasurement_evidence"], "F-30: sync lặp không được xóa remeasurement_evidence")
                self.assertEqual(after_meta["original_evidence"], before_meta["original_evidence"])
            finally:
                svc.close()

            # Restart và sync lại tiếp -> vẫn giữ nguyên event_version=2 & remeasurement_evidence!
            svc2 = om_e2e_service.OfflineWorkspaceService(db_dir=td)
            try:
                svc2.sync_engine_incidents_to_om()
                m2 = svc2.incident_meta[key]
                self.assertEqual(m2["event_version"], 2)
                self.assertIsNotNone(m2["remeasurement_evidence"])
                self.assertAlmostEqual(m2["remeasurement_evidence"]["aggregates"]["observed"], 0.02, places=4)
            finally:
                svc2.close()

    def test_05_f31_missing_exact_monitor_result_never_borrows_other_monitor_and_records_audit(self):
        svc = om_e2e_service.OfflineWorkspaceService(seed_scenarios=False)
        try:
            # Chèn 1 sự cố EW chỉ định monitor_id = 'LW06.raw.so_dinh_danh.null' NHƯNG bảng result chỉ có kết quả của monitor KHÁC!
            svc.engine.con.execute(
                """
                INSERT INTO incident(id, table_name, monitor_ids, parent_id, severity, priority, status, opened_at, first_anomaly_at, last_anomaly_for)
                VALUES(99, 'raw_giao_dich', '["LW06.raw.so_dinh_danh.null"]', NULL, 'Cao', 'P1', 'mới', '2026-12-22T05:00:00+07:00', '2026-12-22T05:00:00+07:00', '2026-12-21')
                """
            )
            svc.engine.con.execute(
                """
                INSERT INTO result(monitor_id, point_id, table_name, column_name, metric, segment_key, observed_for, collected_at, status, mode, value, lo, hi, score, detail, injected, incident_id)
                VALUES('OTHER_MONITOR_WRONG', 1, 'raw_giao_dich', '', 'rows_inserted', '', '2026-12-21', '2026-12-22T05:00:00+07:00', 'FAIL', 'ACTIVE', 100.0, 500.0, 900.0, -5.0, 'wrong monitor', 0, 99)
                """
            )
            svc.engine.con.commit()

            sync_res = svc.sync_engine_incidents_to_om()
            self.assertNotIn("EW-INC-099", sync_res["synced_keys"], "F-31: Không được mượn kết quả của monitor khác để tạo bằng chứng sai")
            self.assertNotIn("EW-INC-099", svc.incident_meta)
            self.assertTrue(
                any(x["ew_incident_id"] == 99 for x in sync_res.get("needs_reconcile", [])),
                "F-31: Phải ghi nhận trạng thái needs_reconcile khi không khớp monitor_id",
            )
            audits = svc.authorizer.list_audit_events(limit=10)
            self.assertTrue(
                any(a["action"] == "sync_engine_incident" and a["outcome"] == "needs_reconcile" for a in audits),
                "F-31: Phải có bản ghi audit cho sự cố thiếu result khớp monitor_id",
            )
        finally:
            svc.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
