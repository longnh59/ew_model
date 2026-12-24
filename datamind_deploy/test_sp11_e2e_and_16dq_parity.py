"""SP-11 Agent 7 & 8: Kiểm thử Setup Wizard 10 bước, Ma trận Parity 16 nhóm DQ trung thực,
Vòng đời E2E đầy đủ (Source -> Collector -> Engine -> Incident -> Escalation -> Notification -> AI -> HITL -> Remeasurement -> Downstream -> Manual Close)
và Crash/Restart tại từng ranh giới ghi.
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
import threading
import unittest
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import delivery_reliability as dr
import om_spm05_service as svc_mod
import om_workspace_server as srv_mod
import sp08_runtime_core as sp08_core
from sp10_recovery_verifier import RecoveryState

TZ_VN = timezone(timedelta(hours=7))


def _http_json(base_url: str, method: str, path: str, *, token: str, body: dict | None = None) -> tuple[int, dict]:
    headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(f"{base_url}{path}", data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        exc.close()
        return exc.code, (json.loads(raw) if raw else {})


def _seed_sqlite_source(db_path: Path, table: str, observed_for: str, *, total: int = 1000, null_cnt: int = 0, dup_cnt: int = 0, watermark_iso: str) -> None:
    with closing(sqlite3.connect(str(db_path))) as con:
        con.execute(
            f"""CREATE TABLE IF NOT EXISTS {table} (
                row_pk INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT NOT NULL,
                observed_for TEXT NOT NULL,
                so_dinh_danh TEXT,
                updated_at TEXT NOT NULL
            )"""
        )
        con.execute(f"DELETE FROM {table} WHERE observed_for=?", (observed_for,))
        rows = []
        for i in range(total):
            oid = "ORD-DUP-0" if i < dup_cnt else f"ORD-{observed_for}-{i}"
            sdd = None if i < null_cnt else f"ID{i:06d}"
            rows.append((oid, observed_for, sdd, watermark_iso))
        con.executemany(f"INSERT INTO {table}(order_id, observed_for, so_dinh_danh, updated_at) VALUES(?,?,?,?)", rows)
        con.commit()


def evaluate_16_dq_runtime_parity() -> dict:
    """Đánh giá trung thực toàn bộ 16 nhóm DQ (DQ-01..DQ-16) qua runtime thật.

    - Nhóm ĐÃ kết nối runtime thực -> chạy dữ liệu thật qua SQLite/Collector/Scheduler -> dq_ew.Engine và kiểm chứng PASS/FAIL.
    - Nhóm CHƯA kết nối SQL push-down thực trong SP07MonitoringScheduler -> ghi tường minh NOT_CONNECTED (không dựng mock để tuyên bố PASS!).
    """
    matrix: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="sp11_16dq_") as td:
        src_db = Path(td) / "src16.db"
        ws_db = str(Path(td) / "ws16.db")
        clock = sp08_core.InjectableClock(datetime(2026, 12, 22, 7, 0, tzinfo=TZ_VN))
        svc = svc_mod.SPM05OperatorService(db_path=ws_db, clock=clock, worker_id="w-16dq")
        try:
            svc.upsert_db_connection("sess-admin-sys", {
                "conn_id": "CONN-16DQ", "name": "16DQ SQLite", "db_type": "sqlite",
                "path": str(src_db), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
            })

            # 1. DQ-01 Freshness / Data Lag (thực tế qua BusinessTimeResolver + watermark SQLite)
            _seed_sqlite_source(src_db, "tbl_dq01", "2026-12-21", total=1000, null_cnt=18, watermark_iso="2026-12-21T02:00:00+07:00")
            svc.save_monitor("sess-admin-sys", {
                "monitor_id": "MON-DQ01", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                "name_vi": "DQ01 Freshness Lag", "column_name": "so_dinh_danh", "conn_id": "CONN-16DQ",
                "table_name": "tbl_dq01", "metric": "null_rate", "mode": "ACTIVE", "available_metrics": ["null_rate"],
            })
            r01 = svc.scheduler.run_single_monitor("MON-DQ01", trigger_type="scheduled", now_dt=clock.now())
            lag01 = r01.get("data_lag_minutes")
            matrix.append({"dq_code": "DQ-01", "name": "Freshness / Data Lag", "runtime_status": "CONNECTED_VERIFIED", "passed": lag01 is not None and lag01 > 60, "evidence": f"data_lag_minutes={lag01}"})

            # 2. DQ-02 Volume (row_count drop thực tế qua Scheduler -> dq_ew.Engine)
            _seed_sqlite_source(src_db, "tbl_dq02", "2026-12-21", total=420, watermark_iso="2026-12-21T06:00:00+07:00")
            svc.save_monitor("sess-admin-sys", {
                "monitor_id": "MON-DQ02", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ02-T01",
                "name_vi": "DQ02 Volume Drop", "column_name": "so_dinh_danh", "conn_id": "CONN-16DQ",
                "table_name": "tbl_dq02", "metric": "row_count", "mode": "ACTIVE", "available_metrics": ["rows_inserted", "row_count"],
            })
            warm_history(svc, "MON-DQ02", "2026-12-21", lambda d,k,n: _seed_sqlite_source(src_db,"tbl_dq02",d,total=n,watermark_iso=d+"T06:00:00+07:00"), volume=True)
            r02 = svc.scheduler.run_single_monitor("MON-DQ02", trigger_type="scheduled", now_dt=clock.now())
            matrix.append({"dq_code": "DQ-02", "name": "Volume (row_count)", "runtime_status": "CONNECTED_VERIFIED", "passed": r02["eval_status"] == "FAIL" and bool(r02["incident_id"]), "evidence": f"eval={r02['eval_status']}, inc={r02['incident_id']}"})

            # 3. DQ-03 Completeness (null_rate thực tế)
            _seed_sqlite_source(src_db, "tbl_dq03", "2026-12-21", total=1000, null_cnt=140, watermark_iso="2026-12-21T06:00:00+07:00")
            svc.save_monitor("sess-admin-sys", {
                "monitor_id": "MON-DQ03", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                "name_vi": "DQ03 Null Rate", "column_name": "so_dinh_danh", "conn_id": "CONN-16DQ",
                "table_name": "tbl_dq03", "metric": "null_rate", "mode": "ACTIVE", "available_metrics": ["null_rate"],
            })
            warm_history(svc, "MON-DQ03", "2026-12-21", lambda d,k,n: _seed_sqlite_source(src_db,"tbl_dq03",d,null_cnt=k,total=n,watermark_iso=d+"T06:00:00+07:00"))
            r03 = svc.scheduler.run_single_monitor("MON-DQ03", trigger_type="scheduled", now_dt=clock.now())
            matrix.append({"dq_code": "DQ-03", "name": "Completeness (null_rate)", "runtime_status": "CONNECTED_VERIFIED", "passed": r03["eval_status"] == "FAIL" and bool(r03["incident_id"]), "evidence": f"eval={r03['eval_status']}, inc={r03['incident_id']}"})

            # 4. DQ-04 Uniqueness (dup_rate thực tế — đã sửa F-86a)
            _seed_sqlite_source(src_db, "tbl_dq04", "2026-12-21", total=1000, dup_cnt=35, watermark_iso="2026-12-21T06:00:00+07:00")
            svc.save_monitor("sess-admin-sys", {
                "monitor_id": "MON-DQ04", "asset_fqn": "dwh.ecommerce.raw_ecommerce_t01", "alert_code": "DQ04-T01",
                "name_vi": "DQ04 Duplicate Key", "column_name": "order_id", "conn_id": "CONN-16DQ",
                "table_name": "tbl_dq04", "metric": "dup_rate", "mode": "ACTIVE", "available_metrics": ["duplicate_count", "dup_rate"],
            })
            r04 = svc.scheduler.run_single_monitor("MON-DQ04", trigger_type="scheduled", now_dt=clock.now())
            matrix.append({"dq_code": "DQ-04", "name": "Uniqueness (dup_rate)", "runtime_status": "CONNECTED_VERIFIED", "passed": r04["eval_status"] == "FAIL" and bool(r04["incident_id"]), "evidence": f"eval={r04['eval_status']}, inc={r04['incident_id']}"})

            # 5..9: Các nhóm đã có detector/benchmark offline nhưng CHƯA nối bộ thu thập SQL push-down trên SP07MonitoringScheduler -> ghi trung thực NOT_CONNECTED!
            for dq_code, name, note in (
                ("DQ-05", "Validity (rule_fail_rate)", "Có detector/benchmark SP-09 nhưng MultiDBConnector chưa nối SQL rule_fail_rate động"),
                ("DQ-06", "Consistency (cross_table_conflict)", "Có detector/benchmark SP-09 nhưng chưa nối truy vấn cross-table động trong scheduler"),
                ("DQ-07", "Referential Integrity (orphan_rate)", "Có detector/benchmark SP-09 nhưng chưa nối SQL JOIN kiểm tra khóa ngoại động"),
                ("DQ-08", "Distribution Drift (PSI)", "Có detect.psi trong dq_ew nhưng MultiDBConnector chưa thu histogram phân phối tự động"),
                ("DQ-09", "Schema Drift (STATE_DIFF)", "Có detect.classify_schema_diff nhưng scheduler chưa định kỳ so sánh schema_snapshot"),
            ):
                matrix.append({"dq_code": dq_code, "name": name, "runtime_status": "NOT_CONNECTED", "passed": None, "evidence": note})

            # 10. DQ-10 Pipeline / Batch 126M ETA (thực tế qua ReadOnlyMetricCollector -> dq_ew.Engine ETA!)
            ev10 = svc.collector.collect_and_evaluate_asset("dwh.banking.raw_banking_t01", metric="batch_eta")
            matrix.append({"dq_code": "DQ-10", "name": "Pipeline / Batch 126M ETA", "runtime_status": "CONNECTED_VERIFIED", "passed": ev10["status"] in ("WARN", "FAIL") and bool(ev10.get("eta_details")), "evidence": f"status={ev10['status']}, eta={ev10.get('eta_details', {}).get('central_finish_min')}"})

            # 11. DQ-11 Reconciliation (thực tế qua ReadOnlyMetricCollector rpt_finance_m1_recon)
            ev11 = svc.collector.collect_and_evaluate_asset("mart.finance.rpt_finance_m1", metric="reconciliation_diff")
            matrix.append({"dq_code": "DQ-11", "name": "Reconciliation (source vs target)", "runtime_status": "CONNECTED_VERIFIED", "passed": ev11["status"] == "FAIL", "evidence": f"status={ev11['status']}, obs={ev11.get('observed_value')}"})

            # 12. DQ-12 Lineage Impact (thực tế qua EnterpriseLineageAnalyzer + spm05_incident.downstream_json)
            inc03 = svc.get_incident_detail("sess-admin-sys", r03["incident_id"])["incident"]
            matrix.append({"dq_code": "DQ-12", "name": "Lineage Impact & Cascade", "runtime_status": "CONNECTED_VERIFIED", "passed": len(inc03["downstreams"]) >= 4, "evidence": f"downstreams={len(inc03['downstreams'])}"})

            # 13. DQ-13 Timeliness (late_arriving_rate / future_ts_count) -> chưa nối SQL collector động
            matrix.append({"dq_code": "DQ-13", "name": "Timeliness (late_arriving_rate)", "runtime_status": "NOT_CONNECTED", "passed": None, "evidence": "Chưa nối SQL đếm bản ghi đến muộn/tương lai trong MultiDBConnector"})

            # 14. DQ-14 Segment Coverage (thực tế qua ReadOnlyMetricCollector raw_customer_t01 mất tỉnh Lào Cai)
            ev14 = svc.collector.collect_and_evaluate_asset("dwh.customer.raw_customer_t01", metric="segment_coverage")
            matrix.append({"dq_code": "DQ-14", "name": "Segment Coverage (missing province)", "runtime_status": "CONNECTED_VERIFIED", "passed": ev14["status"] == "FAIL", "evidence": f"status={ev14['status']}, obs={ev14.get('observed_value')}"})

            # 15..16: Cross-Metric & Data Contract -> chưa nối runtime collector động
            matrix.append({"dq_code": "DQ-15", "name": "Cross-Metric Correlation", "runtime_status": "NOT_CONNECTED", "passed": None, "evidence": "Có MultivariateDetector trong dq_ew/ml_layer.py nhưng chưa nối chu kỳ scheduler"})
            matrix.append({"dq_code": "DQ-16", "name": "Data Contract Enforcement", "runtime_status": "NOT_CONNECTED", "passed": None, "evidence": "Có contract validator offline nhưng chưa nối webhook/registry contract runtime"})
        finally:
            svc.close()

    connected = [m for m in matrix if m["runtime_status"] == "CONNECTED_VERIFIED"]
    not_conn = [m for m in matrix if m["runtime_status"] == "NOT_CONNECTED"]
    return {
        "total_dq_dimensions": len(matrix),
        "connected_verified_count": len(connected),
        "connected_passed_count": sum(1 for m in connected if m["passed"]),
        "not_connected_count": len(not_conn),
        "not_connected_codes": [m["dq_code"] for m in not_conn],
        "matrix": matrix,
    }


class TestSP11E2EAnd16DQParity(unittest.TestCase):
    """Kiểm thử độc lập Agent 7 & Agent 8 cho SP-11."""

    def test_01_setup_wizard_10_steps_http_api_validation_retry_and_ui_hygiene(self):
        """Agent 7: Kiểm thử API 10 bước Setup Wizard qua HTTP thật + validation lỗi + retry + kiểm tra vệ sinh UI (R-08..R-10)."""
        with tempfile.TemporaryDirectory(prefix="sp11_wiz_") as td:
            src_db = Path(td) / "src.db"
            _seed_sqlite_source(src_db, "tbl_wiz", "2026-12-21", total=1000, null_cnt=18, watermark_iso="2026-12-21T06:00:00+07:00")
            svc = svc_mod.SPM05OperatorService(db_path=str(Path(td) / "ws.db"))
            httpd = srv_mod.create_server("127.0.0.1", 0, ui_mode="spm05", spm05_service=svc)
            port = httpd.server_address[1]
            base_url = f"http://127.0.0.1:{port}"
            th = threading.Thread(target=httpd.serve_forever, daemon=True)
            th.start()
            try:
                svc.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-WIZ", "name": "Wizard SQLite", "db_type": "sqlite",
                    "path": str(src_db), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
                })
                code, st0 = _http_json(base_url, "GET", "/api/v2/setup-wizard", token="sess-admin-sys")
                self.assertEqual(code, 200)
                self.assertEqual(st0["total_steps"], 10)
                self.assertEqual(len(st0["steps"]), 10)

                # Bước 1: gửi token trần -> bị chặn 400 (R-24), sau đó retry hợp lệ -> 200!
                c_bad1, r_bad1 = _http_json(base_url, "POST", "/api/v2/setup-wizard/step/1", token="sess-admin-sys", body={
                    "om_base_url": "http://127.0.0.1:8585",
                    "bot_token_ref": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4In0.rawsecret",
                    "dry_run": True,
                })
                self.assertEqual(c_bad1, 400, r_bad1)
                c_ok1, r_ok1 = _http_json(base_url, "POST", "/api/v2/setup-wizard/step/1", token="sess-admin-sys", body={
                    "om_base_url": "http://127.0.0.1:8585",
                    "bot_token_ref": "env:OM_BOT_TOKEN",
                    "dry_run": True,
                })
                self.assertEqual(c_ok1, 200, r_ok1)

                # Bước 6: SLA ngoài biên -> 400, sau đó retry hợp lệ -> 200
                c_bad6, _ = _http_json(base_url, "POST", "/api/v2/setup-wizard/step/6", token="sess-admin-sys", body={"tier_1_sla_minutes": 1})
                self.assertEqual(c_bad6, 400)
                c_ok6, _ = _http_json(base_url, "POST", "/api/v2/setup-wizard/step/6", token="sess-admin-sys", body={"tier_1_sla_minutes": 30, "tier_2_sla_minutes": 60})
                self.assertEqual(c_ok6, 200)

                # Chạy nốt các bước 2, 3, 4, 5, 7, 8, 9, 10
                for step_no, payload in (
                    (2, {}),
                    (3, {"conn_id": "CONN-WIZ"}),
                    (4, {"domain": "banking"}),
                    (5, {"alert_code": "DQ03-T01"}),
                    (7, {}),
                    (8, {}),
                    (9, {}),
                    (10, {}),
                ):
                    sc, rp = _http_json(base_url, "POST", f"/api/v2/setup-wizard/step/{step_no}", token="sess-admin-sys", body=payload)
                    self.assertEqual(sc, 200, f"Step {step_no} failed: {rp}")

                # Kiểm tra vệ sinh UI JS mới (R-09, R-10: không có thuộc tính HTML inline onclick="..." hay style="...")
                for js_name in ("config_center_view.js", "incident_view.js"):
                    src_js = (HERE / "static" / "spm05" / js_name).read_text(encoding="utf-8")
                    self.assertNotIn('onclick="', src_js, f"{js_name} vi phạm R-09")
                    self.assertNotIn('style="', src_js, f"{js_name} vi phạm R-10")
            finally:
                httpd.shutdown()
                httpd.server_close()
                svc.close()

    def test_02_16_dq_dimensions_honest_runtime_parity(self):
        """Agent 8: Mở rộng kiểm định parity toàn bộ 16 nhóm DQ; ghi rõ NOT_CONNECTED cho nhóm chưa nối collector."""
        rep = evaluate_16_dq_runtime_parity()
        self.assertEqual(rep["total_dq_dimensions"], 16)
        self.assertEqual(rep["connected_verified_count"], 8)
        self.assertEqual(rep["connected_passed_count"], 8, rep)
        self.assertEqual(rep["not_connected_count"], 8)
        self.assertEqual(
            rep["not_connected_codes"],
            ["DQ-05", "DQ-06", "DQ-07", "DQ-08", "DQ-09", "DQ-13", "DQ-15", "DQ-16"],
        )

    def test_03_full_e2e_lifecycle_source_to_manual_close_and_restart_persistence(self):
        """Agent 8: Vòng đời E2E đầy đủ Source -> Collector -> Engine -> Incident -> Escalation -> Notification -> AI -> Approval -> Remeasurement -> Downstream -> Manual Close -> Restart."""
        with tempfile.TemporaryDirectory(prefix="sp11_e2e_") as td:
            src_db = Path(td) / "e2e_src.db"
            ws_db = str(Path(td) / "e2e_ws.db")
            d1 = datetime(2026, 12, 21, 7, 0, tzinfo=TZ_VN)
            d2 = datetime(2026, 12, 22, 7, 0, tzinfo=TZ_VN)
            _seed_sqlite_source(src_db, "tbl_e2e", "2026-12-20", total=1000, null_cnt=25, watermark_iso="2026-12-20T06:00:00+07:00")
            _seed_sqlite_source(src_db, "tbl_e2e", "2026-12-21", total=1000, null_cnt=135, watermark_iso="2026-12-21T06:00:00+07:00")

            clock = sp08_core.InjectableClock(d1)
            svc = svc_mod.SPM05OperatorService(db_path=ws_db, clock=clock, worker_id="w-e2e")
            httpd = srv_mod.create_server("127.0.0.1", 0, ui_mode="spm05", spm05_service=svc)
            port = httpd.server_address[1]
            base_url = f"http://127.0.0.1:{port}"
            th = threading.Thread(target=httpd.serve_forever, daemon=True)
            th.start()
            try:
                svc.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-E2E", "name": "E2E SQLite", "db_type": "sqlite",
                    "path": str(src_db), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
                })
                svc.update_config_section("sess-admin-sys", "notification_escalation", {
                    "dry_run": False, "primary_channel": "oncall_chat", "fallback_channel": "email",
                    "max_attempts": 2, "backoff_seconds": 30, "escalation_minutes": 30,
                }, reason="SP-11 E2E notification setup")
                # Kênh chính trả 503 ở lần Escalation (attempt 1 -> RETRY_PENDING, attempt 2 -> fallback email -> DELIVERED!)
                svc.scheduler.outbox_worker.transport = dr.FakeDeliveryTransport({
                    "oncall_chat": ["OK", "HTTP_503", "HTTP_503"],
                    "email": ["OK"],
                })
                svc.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-E2E", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                    "name_vi": "E2E Full Lifecycle", "column_name": "so_dinh_danh", "conn_id": "CONN-E2E",
                    "table_name": "tbl_e2e", "metric": "null_rate", "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })

                # 1. Source (Day 1 WARN) -> Collector -> Engine -> Incident (P3, DELIVERED)
                warm_history(svc, "MON-E2E", "2026-12-20", lambda d,k,n: _seed_sqlite_source(src_db,"tbl_e2e",d,null_cnt=k,total=n,watermark_iso=d+"T06:00:00+07:00"))
                r1 = svc.scheduler.run_single_monitor("MON-E2E", trigger_type="scheduled", now_dt=d1)
                inc_id = r1["incident_id"]
                self.assertEqual(svc.get_incident_detail("sess-admin-sys", inc_id)["incident"]["priority"], "P3")
                self.assertEqual(svc.get_incident_detail("sess-admin-sys", inc_id)["incident"]["notification_status"], "DELIVERED")

                # 2. Day 2 FAIL -> Escalation P3->P1 -> HTTP 503 -> RETRY_PENDING -> Fallback Email -> DELIVERED!
                clock.set(d2)
                r2 = svc.scheduler.run_single_monitor("MON-E2E", trigger_type="scheduled", now_dt=d2)
                self.assertEqual(r2["incident_id"], inc_id)
                inc_esc = svc.get_incident_detail("sess-admin-sys", inc_id)["incident"]
                self.assertEqual(inc_esc["priority"], "P1")
                self.assertTrue(inc_esc["is_escalated"])
                self.assertEqual(inc_esc["notification_status"], "RETRY_PENDING")
                # Xả lần thử 2 (chuyển sang fallback email) rồi xả fallback email -> DELIVERED
                esc_did = inc_esc["last_delivery_id"]
                svc.outbox.con.execute("UPDATE notification_delivery SET next_retry_at='2000-01-01T00:00:00+07:00' WHERE delivery_id=?", (esc_did,))
                svc.outbox.con.commit()
                svc.scheduler.drain_outbox_and_sync_incidents(max_batch=5)
                self.assertEqual(svc.get_incident_detail("sess-admin-sys", inc_id)["incident"]["notification_status"], "DELIVERED")

                # 3. SP-12A: AI chưa cấu hình -> 412 AI_NOT_CONFIGURED (không giả lập AI), Bằng chứng hệ thống tách riêng + HITL Approval
                c_ai, r_ai = _http_json(base_url, "POST", f"/api/v2/incidents/{inc_id}/ai-diagnose", token="sess-de-bank", body={"prompt_text": "Điều tra nguyên nhân tăng NULL"})
                self.assertEqual(c_ai, 412, r_ai)
                self.assertEqual(r_ai["error_code"], "AI_NOT_CONFIGURED")
                c_se, r_se = _http_json(base_url, "GET", f"/api/v2/incidents/{inc_id}/system-evidence", token="sess-de-bank")
                self.assertEqual(c_se, 200, r_se)
                self.assertFalse(r_se["is_ai_generated"])
                c_pl, r_pl = _http_json(base_url, "POST", f"/api/v2/incidents/{inc_id}/plans", token="sess-de-bank", body={
                    "title": "Nạp bù nguồn sạch cho kỳ 2026-12-20",
                    "summary": "Sửa pipeline trích xuất số định danh và nạp bù phân vùng sạch",
                    "risk_level": "MEDIUM",
                    "steps": ["Sửa job ETL", "Nạp bù phân vùng", "Chạy đo lại độc lập"],
                    "evidence_refs": [inc_esc["original_evidence"]["evidence_id"]],
                    "success_criteria": "Tỷ lệ NULL <= 2% và xác minh đủ downstream",
                    "rollback_plan": "Khôi phục snapshot phân vùng trước đó",
                    "submit_for_approval": True,
                })
                self.assertEqual(c_pl, 201, r_pl)
                plan_id = r_pl["plan_id"]
                self.assertEqual(_http_json(base_url, "POST", f"/api/v2/plans/{plan_id}/transition", token="sess-de-bank", body={"action": "approve"})[0], 403)
                c_app, r_app = _http_json(base_url, "POST", f"/api/v2/plans/{plan_id}/transition", token="sess-own-bank", body={"action": "approve", "reason": "Phê duyệt nạp bù có kiểm soát"})
                self.assertEqual(c_app, 200, r_app)

                # 4. Sửa nguồn kỳ gốc 2026-12-20 + watermark mới -> Remeasurement (RECOVERED, auto_closed=False)
                _seed_sqlite_source(src_db, "tbl_e2e", "2026-12-20", total=1000, null_cnt=18, watermark_iso="2026-12-22T09:00:00+07:00")
                c_rem, r_rem = _http_json(base_url, "POST", f"/api/v2/incidents/{inc_id}/remeasure", token="sess-de-bank", body={})
                self.assertEqual(c_rem, 200, r_rem)
                self.assertEqual(r_rem["recovery_verification"]["recovery_state"], RecoveryState.RECOVERED)
                self.assertFalse(r_rem["recovery_verification"]["auto_closed"])
                self.assertNotEqual(r_rem["incident"]["incident_status"], "RESOLVED")

                # 5. Chặn đóng khi thiếu xác minh downstream -> sau đó xác minh đủ downstream -> Đóng thủ công 200!
                self.assertEqual(_http_json(base_url, "POST", f"/api/v2/incidents/{inc_id}/close", token="sess-de-bank", body={
                    "close_reason": "đã sửa", "verification_note": "Thiếu downstream", "verified_downstreams": [],
                })[0], 400)
                req_dns = [d["fqn"] for d in r_rem["incident"]["downstreams"]]
                c_cls, r_cls = _http_json(base_url, "POST", f"/api/v2/incidents/{inc_id}/close", token="sess-de-bank", body={
                    "close_reason": "đã sửa", "verification_note": "Đã nạp sạch & xác minh toàn bộ downstream",
                    "verified_downstreams": req_dns, "expected_version": r_rem["incident"]["version"],
                })
                self.assertEqual(c_cls, 200, r_cls)
                self.assertEqual(r_cls["incident"]["incident_status"], "RESOLVED")
            finally:
                httpd.shutdown()
                httpd.server_close()
                svc.close()

            # 6. Khởi động lại hoàn toàn tiến trình -> xác minh sự cố đã đóng, lịch sử chuyển cấp & audit còn nguyên vẹn
            svc2 = svc_mod.SPM05OperatorService(db_path=ws_db, clock=clock, worker_id="w-e2e-restart")
            try:
                det = svc2.get_incident_detail("sess-admin-sys", inc_id)["incident"]
                self.assertEqual(det["incident_status"], "RESOLVED")
                self.assertEqual(det["priority"], "P1")
                self.assertEqual(len(det["escalation_history"]), 1)
                self.assertEqual(det["original_evidence"]["observed_value"], 0.025)
            finally:
                svc2.close()

    def test_04_crash_and_restart_after_escalation_before_outbox_and_deploy_kit_presence(self):
        """Agent 8 & Agent 6: Crash sau commit escalation P3->P1 trước khi đẩy Outbox -> restart bù đúng 1 thông báo escalation, 0 trùng; xác nhận đủ bộ cài deploy/."""
        with tempfile.TemporaryDirectory(prefix="sp11_crash_esc_") as td:
            src_db = Path(td) / "src.db"
            ws_db = str(Path(td) / "ws.db")
            d1 = datetime(2026, 12, 21, 7, 0, tzinfo=TZ_VN)
            d2 = datetime(2026, 12, 22, 7, 0, tzinfo=TZ_VN)
            _seed_sqlite_source(src_db, "tbl_cr", "2026-12-20", total=1000, null_cnt=25, watermark_iso="2026-12-20T06:00:00+07:00")
            _seed_sqlite_source(src_db, "tbl_cr", "2026-12-21", total=1000, null_cnt=130, watermark_iso="2026-12-21T06:00:00+07:00")

            clock = sp08_core.InjectableClock(d1)
            svc1 = svc_mod.SPM05OperatorService(db_path=ws_db, clock=clock, worker_id="w-cr1")
            try:
                svc1.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-CR", "name": "Crash SQLite", "db_type": "sqlite",
                    "path": str(src_db), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
                })
                svc1.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-CR", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                    "name_vi": "Crash Escalation", "column_name": "so_dinh_danh", "conn_id": "CONN-CR",
                    "table_name": "tbl_cr", "metric": "null_rate", "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })
                warm_history(svc1, "MON-CR", "2026-12-20", lambda d,k,n: _seed_sqlite_source(src_db,"tbl_cr",d,null_cnt=k,total=n,watermark_iso=d+"T06:00:00+07:00"))
                r1 = svc1.scheduler.run_single_monitor("MON-CR", trigger_type="scheduled", now_dt=d1)
                inc_id = r1["incident_id"]

                # Giả lập crash đúng ranh giới sau commit escalation P3->P1, TRƯỚC khi đẩy vào Outbox!
                orig_enq = svc1.outbox.create_and_enqueue
                def _crash_enq(*args, **kwargs):
                    raise RuntimeError("SIMULATED_CRASH_BEFORE_ESCALATION_OUTBOX")
                svc1.outbox.create_and_enqueue = _crash_enq
                clock.set(d2)
                with self.assertRaisesRegex(RuntimeError, "SIMULATED_CRASH_BEFORE_ESCALATION_OUTBOX"):
                    svc1.scheduler.run_single_monitor("MON-CR", trigger_type="scheduled", now_dt=d2)
                svc1.outbox.create_and_enqueue = orig_enq
            finally:
                svc1.close()

            # Restart tiến trình -> recover_interrupted_runs() tự đẩy bù đúng 1 thông báo escalation (idempotent!)
            svc2 = svc_mod.SPM05OperatorService(db_path=ws_db, clock=clock, worker_id="w-cr2")
            try:
                svc2.scheduler.recover_interrupted_runs()
                notifs = svc2.outbox.con.execute("SELECT * FROM notification_delivery WHERE incident_id=?", (inc_id,)).fetchall()
                self.assertEqual(len(notifs), 2)
                self.assertTrue(any("esc-" in n["idempotency_key"] for n in notifs))
                # Gọi lại reconcile lần 2 -> idempotent, 0 bản trùng!
                svc2.scheduler.reconcile_pending_outbox()
                notifs2 = svc2.outbox.con.execute("SELECT * FROM notification_delivery WHERE incident_id=?", (inc_id,)).fetchall()
                self.assertEqual(len(notifs2), 2)
            finally:
                svc2.close()

        # Kiểm tra sự tồn tại đầy đủ của Linux Server Installation Kit (Agent 6)
        required_deploy_files = [
            "deploy/docker/Dockerfile",
            "deploy/docker/docker-compose.yml",
            "deploy/systemd/ew-web.service",
            "deploy/systemd/ew-scheduler.service",
            "deploy/systemd/ew-outbox-worker.service",
            "deploy/config/.env.example",
            "deploy/monitoring/prometheus-scrape.yml",
            "deploy/monitoring/healthcheck.sh",
            "deploy/backup/backup-policy.conf",
            "deploy/migrations/up/004_sp11_up.sql",
            "deploy/migrations/down/004_sp11_down.sql",
            "deploy/scripts/install.sh",
            "deploy/scripts/preflight.sh",
            "deploy/scripts/start.sh",
            "deploy/scripts/stop.sh",
            "deploy/scripts/status.sh",
            "deploy/scripts/upgrade.sh",
            "deploy/scripts/rollback.sh",
            "deploy/scripts/backup.sh",
            "deploy/scripts/restore.sh",
        ]
        for rel in required_deploy_files:
            p = ROOT / rel
            self.assertTrue(p.is_file(), f"Thiếu tệp bộ cài đặt máy chủ: {rel}")
            if rel.endswith(".sh"):
                self.assertIn("DRY_RUN", p.read_text(encoding="utf-8"), f"{rel} phải hỗ trợ chế độ DRY_RUN an toàn")


if __name__ == "__main__":
    unittest.main()
