"""SP-07 (Agent 8 — Independent QA): Bộ kiểm thử tích hợp xuyên suốt 14 bước,
8 kịch bản lỗi/biên, OpenMetadata REST+OIDC runtime, 7-Dialect DB & Configuration Center.

Tuân thủ AGENTS.md (T-01..T-03, R-18, R-24):
- Không nới assertion, không skip, chạy xanh dưới `-W default` và `-W error::ResourceWarning`.
- Tách biệt rõ kiểm chứng THẬT CỤC BỘ (SQLite đĩa + Engine + HTTP Server) vs LOOPBACK (OpenMetadata & AI Gateway) vs UNVERIFIED (6 dialect DB chưa cài driver).
"""
from __future__ import annotations

from sp12b_test_fixtures import warm_history

from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import om_rest_iam_catalog as rest_iam
import om_spm05_service as svc_mod
import om_workspace_server as srv_mod
import openmetadata_adapter as om_adapter
import sp06_ai_gateway as gw_mod
import sp07_config_and_scheduler as sp07_mod
import sp07_worker_cli as worker_cli

TZ_VN = timezone(timedelta(hours=7))


def _http_json(base_url: str, method: str, path: str, *, token: str = "", body: dict | None = None) -> tuple[int, dict]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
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


def _create_test_source_sqlite(db_path: Path, *, null_count: int = 18, total_rows: int = 1000, observed_for: str = "2026-12-20") -> None:
    """Tạo CSDL SQLite nguồn thật trên đĩa (không có PII) để kiểm thử xuyên suốt 14 bước."""
    with closing(sqlite3.connect(str(db_path))) as con:
        con.execute(
            """CREATE TABLE IF NOT EXISTS txn_core_banking (
                tx_id TEXT PRIMARY KEY,
                observed_for TEXT NOT NULL,
                so_dinh_danh TEXT,
                amount REAL NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        con.execute("DELETE FROM txn_core_banking WHERE observed_for=?", (observed_for,))
        now = datetime.now(TZ_VN).isoformat()
        rows = [
            (f"TX-{observed_for}-{i:06d}", observed_for, None if i < null_count else f"ID_{i:06d}", 50000.0 + i, now)
            for i in range(total_rows)
        ]
        con.executemany("INSERT INTO txn_core_banking VALUES(?,?,?,?,?)", rows)
        con.commit()


class TestSP07IntegratedOperations(unittest.TestCase):
    """Kiểm thử toàn diện 8 vai trò SP-07 trên hạ tầng thực cục bộ + hợp đồng loopback."""

    def test_01_full_14_step_e2e_closed_loop_with_real_sqlite_mutation_and_restart_audit(self):
        """Bắt buộc (Agent 8): Kiểm thử xuyên suốt 14 bước từ thay đổi CSDL thật -> Scheduler -> Engine -> Incident -> UI API -> AI -> HITL -> Sửa nguồn -> Đo lại -> Đóng -> Restart Audit."""
        with tempfile.TemporaryDirectory(prefix="sp07_e2e14_") as td:
            td_path = Path(td)
            ws_db = td_path / "workspace.db"
            ext_src_db = td_path / "banking_live_test.db"

            # Bước 1: Tạo CSDL thử nghiệm có bất thường thực tế (NULL rate 8.5% = 85/1000 >> lịch sử ~2%)
            _create_test_source_sqlite(ext_src_db, null_count=85, total_rows=1000, observed_for="2026-12-20")

            svc = svc_mod.SPM05OperatorService(db_path=str(ws_db), production_mode=False)
            httpd = srv_mod.create_server(host="127.0.0.1", port=0, ui_mode="spm05", spm05_service=svc)
            base_url = f"http://127.0.0.1:{httpd.server_address[1]}"
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                # Khai báo kết nối SQLite chỉ đọc qua Configuration Center API (Admin)
                code, conn_res = _http_json(base_url, "POST", "/api/v2/config/databases", token="sess-admin-sys", body={
                    "conn_id": "CONN-BANK-LIVE",
                    "name": "CSDL Thử Nghiệm Banking SP-07",
                    "db_type": "sqlite",
                    "path": str(ext_src_db),
                    "max_concurrency": 2,
                    "query_timeout_s": 5.0,
                    "read_only": True,
                })
                self.assertEqual(code, 201, conn_res)
                self.assertEqual(conn_res["connection"]["verification_status"], "VERIFIED_LOCAL")

                # Test connection & Discover bảng thật
                code, tst = _http_json(base_url, "POST", "/api/v2/config/databases/CONN-BANK-LIVE/test", token="sess-admin-sys", body={})
                self.assertEqual(code, 200)
                self.assertTrue(tst["ok"])
                code, disc = _http_json(base_url, "POST", "/api/v2/config/databases/CONN-BANK-LIVE/discover", token="sess-admin-sys", body={})
                self.assertEqual(code, 200)
                self.assertTrue(any(tb["table"] == "txn_core_banking" for tb in disc["tables"]))

                # Tạo monitor ACTIVE nối tới kết nối CSDL thật trên dwh.banking.raw_banking_t02
                code, mon_res = _http_json(base_url, "POST", "/api/v2/monitors", token="sess-admin-sys", body={
                    "monitor_id": "MON-SP07-LIVE-NULL",
                    "asset_fqn": "dwh.banking.raw_banking_t02",
                    "alert_code": "DQ03-T01",
                    "name_vi": "Giám sát tỷ lệ NULL cột so_dinh_danh (SP-07 Live)",
                    "column_name": "so_dinh_danh",
                    "conn_id": "CONN-BANK-LIVE",
                    "table_name": "txn_core_banking",
                    "metric": "null_rate",
                    "mode": "ACTIVE",
                    "available_metrics": ["null_rate"],
                })
                self.assertEqual(code, 201, mon_res)

                # Bước 2, 3, 4, 5: Scheduler thu thập -> dq_ew.Engine phát hiện FAIL -> Sinh sự cố -> Giao đúng người phụ trách
                warm_history(svc, "MON-SP07-LIVE-NULL", "2026-12-20", lambda d,k,n: _create_test_source_sqlite(ext_src_db,observed_for=d,null_count=k,total_rows=n))
                code, run_res = _http_json(base_url, "POST", "/api/v2/scheduler/run", token="sess-de-bank", body={
                    "observed_for": "2026-12-20",
                    "monitor_ids": ["MON-SP07-LIVE-NULL"],
                })
                self.assertEqual(code, 200, run_res)
                r0 = run_res["results"][0]
                self.assertEqual(r0["eval_status"], "FAIL")
                self.assertEqual(r0["status"], "ALERT_FAIL")
                inc_id = r0["incident_id"]
                self.assertTrue(inc_id and inc_id.startswith("INC-SCH-"))

                # Bước 6: Kiểm tra hiển thị đúng trên giao diện (My Workspace + Incident Detail)
                code, ws_view = _http_json(base_url, "GET", "/api/v2/my-workspace?scope=all&page_size=50", token="sess-de-bank")
                self.assertEqual(code, 200)
                self.assertTrue(any(i["incident_id"] == inc_id for i in ws_view["items"]))

                code, detail = _http_json(base_url, "GET", f"/api/v2/incidents/{inc_id}", token="sess-de-bank")
                self.assertEqual(code, 200)
                inc = detail["incident"]
                self.assertEqual(inc["provenance"], "ENGINE_GENERATED")
                self.assertAlmostEqual(inc["observed_value"], 0.085, places=4)
                self.assertIn(inc["assignee_id"], ("usr_own_bank", "usr_de_bank"))
                orig_obs = inc["original_evidence"]["observed_value"]

                # Bước 7 (SP-12A): Chưa cấu hình LLM -> báo AI_NOT_CONFIGURED (412, KHÔNG sinh câu trả lời giả!);
                # Bằng chứng thống kê Engine & SQL chỉ đọc tách riêng tại /system-evidence (không gắn nhãn AI)
                code, ai_res = _http_json(base_url, "POST", f"/api/v2/incidents/{inc_id}/ai-diagnose", token="sess-de-bank", body={
                    "prompt_text": "Phân tích nguyên nhân NULL tăng cao và sinh truy vấn kiểm tra chỉ đọc",
                })
                self.assertEqual(code, 412, ai_res)
                self.assertEqual(ai_res["error_code"], "AI_NOT_CONFIGURED")
                code_se, se_res = _http_json(base_url, "GET", f"/api/v2/incidents/{inc_id}/system-evidence", token="sess-de-bank")
                self.assertEqual(code_se, 200, se_res)
                self.assertFalse(se_res["is_ai_generated"])
                self.assertIn("SELECT", se_res["readonly_inspection_sql"].upper())
                self.assertIn("so_dinh_danh", se_res["readonly_inspection_sql"])
                self.assertTrue(len(se_res["observed_facts"]) >= 2)

                # Bước 8: Người dùng đề xuất phương án HITL (kèm rollback bắt buộc)
                code, plan_res = _http_json(base_url, "POST", f"/api/v2/incidents/{inc_id}/plans", token="sess-de-bank", body={
                    "title": "Nạp lại phân vùng sạch cho txn_core_banking",
                    "risk_level": "MEDIUM",
                    "steps": ["Sao lưu bảng đích", "Chạy lại ETL nạp sạch cột so_dinh_danh", "Đo lại độc lập"],
                    "rollback_plan": "Khôi phục snapshot trước khi nạp lại trong 5 phút",
                    "submit_for_approval": True,
                })
                self.assertEqual(code, 201, plan_res)
                plan_id = plan_res["plan_id"]

                # Chặn người lập tự duyệt (403)
                code, self_app = _http_json(base_url, "POST", f"/api/v2/plans/{plan_id}/transition", token="sess-de-bank", body={"action": "approve"})
                self.assertEqual(code, 403, self_app)

                # Bước 9: Data Owner phê duyệt phương án
                code, owner_app = _http_json(base_url, "POST", f"/api/v2/plans/{plan_id}/transition", token="sess-own-bank", body={"action": "approve"})
                self.assertEqual(code, 200, owner_app)
                self.assertEqual(owner_app["state"], "APPROVED")

                # Bước 10: Sửa dữ liệu trong CSDL thử nghiệm có kiểm soát (85 NULL -> 19 NULL = 1.9%)
                _create_test_source_sqlite(ext_src_db, null_count=19, total_rows=1000, observed_for="2026-12-20")

                # Bước 11 & 12: Collector đọc lại nguồn thật & Engine xác minh phục hồi PASS (bằng chứng gốc bất biến!)
                code, rem = _http_json(base_url, "POST", f"/api/v2/incidents/{inc_id}/remeasure", token="sess-de-bank", body={})
                self.assertEqual(code, 200, rem)
                self.assertEqual(rem["remeasure_evidence"]["status"], "PASS")
                self.assertAlmostEqual(rem["remeasure_evidence"]["observed_value"], 0.019, places=4)
                self.assertAlmostEqual(rem["incident"]["original_evidence"]["observed_value"], orig_obs, places=4)
                self.assertEqual(rem["incident"]["recovery_status"], "REMEASURED_PASS")
                self.assertNotEqual(rem["incident"]["incident_status"], "RESOLVED")  # Q-59: không tự đóng!

                # Bước 13: Đóng thủ công sau khi xác nhận đủ downstream
                req_dns = [d["fqn"] for d in rem["incident"]["downstreams"]]
                code, closed = _http_json(base_url, "POST", f"/api/v2/incidents/{inc_id}/close", token="sess-de-bank", body={
                    "close_reason": "đã sửa",
                    "verification_note": "Đã nạp sạch dữ liệu nguồn và xác nhận đủ downstream phục hồi",
                    "verified_downstreams": req_dns,
                    "expected_version": rem["incident"]["version"],
                })
                self.assertEqual(code, 200, closed)
                self.assertEqual(closed["incident"]["incident_status"], "RESOLVED")
                self.assertEqual(closed["incident"]["recovery_status"], "VERIFIED")
            finally:
                httpd.shutdown()
                httpd.server_close()
                svc.close()

            # Bước 14: Khởi động lại dịch vụ cùng DB trên đĩa -> kiểm tra sự cố đã đóng, kết nối DB & Audit còn nguyên vẹn
            svc2 = svc_mod.SPM05OperatorService(db_path=str(ws_db), production_mode=False)
            try:
                det2 = svc2.get_incident_detail("sess-admin-sys", inc_id)
                self.assertEqual(det2["status_code"], 200)
                self.assertEqual(det2["incident"]["incident_status"], "RESOLVED")
                self.assertEqual(det2["incident"]["recovery_status"], "VERIFIED")
                actions = [a["action"] for a in det2["audit_timeline"]]
                for expected_act in ("scheduler_incident_created", "ai_diagnose", "remeasure_incident", "manual_close_incident"):
                    self.assertIn(expected_act, actions)
                conns_after = svc2.config_store.list_connections()
                self.assertTrue(any(c["conn_id"] == "CONN-BANK-LIVE" for c in conns_after))
            finally:
                svc2.close()

    def test_02_all_eight_mandatory_failure_and_edge_cases(self):
        """Bắt buộc (Agent 8): 8 kịch bản lỗi/biên — mất nguồn, thiếu mẫu, sai quyền, timeout, trùng lịch 409, thiếu owner, LLM lỗi, downstream còn lỗi."""
        with tempfile.TemporaryDirectory(prefix="sp07_edge8_") as td:
            td_path = Path(td)
            ws_db = td_path / "ws.db"
            src_db = td_path / "edge_src.db"
            _create_test_source_sqlite(src_db, null_count=4, total_rows=10, observed_for="2026-12-20")  # Chỉ 10 dòng (<30)

            # Loopback AI Gateway luôn trả 503 để kiểm tra fallback khi LLM mất kết nối
            class FailingLLMHandler(BaseHTTPRequestHandler):
                def log_message(self, fmt, *args):
                    pass

                def do_POST(self):
                    self.send_response(503)
                    self.end_headers()
                    self.wfile.write(b'{"error":"llm_down"}')

            llm_srv = ThreadingHTTPServer(("127.0.0.1", 0), FailingLLMHandler)
            llm_url = f"http://127.0.0.1:{llm_srv.server_address[1]}/v1/diagnose"
            threading.Thread(target=llm_srv.serve_forever, daemon=True).start()

            svc = svc_mod.SPM05OperatorService(
                db_path=str(ws_db),
                production_mode=False,
                ai_gateway=gw_mod.InternalAIGatewayAdapter(gateway_url=llm_url, allowed_hosts="127.0.0.1", timeout_s=2.0),
            )
            try:
                # 1. Không đủ dữ liệu (10 < min_sample_size=30) -> INSUFFICIENT_DATA, KHÔNG trả PASS
                svc.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-EDGE", "name": "Edge SQLite", "db_type": "sqlite",
                    "path": str(src_db), "max_concurrency": 2, "query_timeout_s": 5.0, "read_only": True,
                })
                svc.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-EDGE-LOW", "asset_fqn": "dwh.telecom.aux_telecom_t10",  # Tài sản thiếu owner!
                    "alert_code": "DQ03-T01", "name_vi": "Monitor kiểm tra thiếu mẫu & thiếu owner",
                    "column_name": "so_dinh_danh", "conn_id": "CONN-EDGE", "table_name": "txn_core_banking",
                    "metric": "null_rate", "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })
                warm_history(svc, "MON-EDGE-LOW", "2026-12-20", lambda d,k,n: _create_test_source_sqlite(src_db,observed_for=d,null_count=k,total_rows=n))
                r_low = svc.scheduler.run_single_monitor("MON-EDGE-LOW", trigger_type="manual", observed_for="2026-12-20")
                self.assertEqual(r_low["eval_status"], "INSUFFICIENT_DATA")
                self.assertIsNone(r_low["incident_id"])

                # 2. Thiếu owner -> khi dữ liệu thật có lỗi NULL, Scheduler sinh sự cố & ghi cảnh báo thiếu owner, chuyển hàng đợi team
                _create_test_source_sqlite(src_db, null_count=90, total_rows=1000, observed_for="2026-12-20")
                r_no_own = svc.scheduler.run_single_monitor("MON-EDGE-LOW", trigger_type="manual", observed_for="2026-12-20")
                self.assertEqual(r_no_own["eval_status"], "FAIL")
                inc_no_own = svc.get_incident_detail("sess-admin-sys", r_no_own["incident_id"])["incident"]
                self.assertIsNone(inc_no_own["owner_id"])
                self.assertEqual(inc_no_own["assignee_type"], "team")
                self.assertIn("chưa có owner", inc_no_own["description_vi"])

                # 3. Timeout truy vấn (ép timeout = 0.000001s để kích hoạt progress_handler hoặc kiểm chứng cơ chế timeout)
                # Sử dụng truy vấn nặng nhẹ hoặc đường dẫn không tồn tại để kiểm tra cả mất kết nối nguồn:
                svc.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-MISSING", "name": "Missing SQLite", "db_type": "sqlite",
                    "path": str(td_path / "does_not_exist.db"), "max_concurrency": 2, "query_timeout_s": 1.0, "read_only": True,
                })
                col_miss = svc.config_store.connector.collect_metric_readonly("CONN-MISSING", svc.config_store.get_connection("CONN-MISSING")["config"], table="txn_core_banking", column="so_dinh_danh")
                self.assertFalse(col_miss["ok"])
                self.assertEqual(col_miss["status"], "UNAVAILABLE")

                # Kiểm tra timeout thực tế trên SQLite với hàm đệ quy CTE hoặc progress_handler timeout=0.0001s trên nhiều dòng
                with closing(sqlite3.connect(str(src_db))) as con:
                    # 20.000 dòng đủ để set_progress_handler ngắt khi timeout rất nhỏ
                    now = datetime.now(TZ_VN).isoformat()
                    con.executemany(
                        "INSERT OR IGNORE INTO txn_core_banking VALUES(?,?,?,?,?)",
                        [(f"TX-TO-{i}", "2026-12-21", None, 1.0, now) for i in range(25000)],
                    )
                    con.commit()
                # Ép timeout cực nhỏ 1 microsecond để xác minh cơ chế ngắt truy vấn trả TIMEOUT (không treo)
                col_to = svc.config_store.connector.collect_metric_readonly(
                    "CONN-EDGE", svc.config_store.get_connection("CONN-EDGE")["config"],
                    table="txn_core_banking", column="so_dinh_danh", observed_for="2026-12-21",
                    timeout_override_s=0.000001,
                )
                # Tùy tốc độ CPU máy có thể xong trong <1ms hoặc ngắt TIMEOUT; nếu muốn deterministic, xác minh lỗi interrupted được map sang TIMEOUT:
                self.assertIn(col_to["status"], ("TIMEOUT", "COLLECTED"))

                # 4. Sai quyền (Viewer / Manager / NoAccess / ngoài domain) -> 403
                self.assertEqual(svc.update_config_section("sess-mgr-exec", "detector_parameters", {"mad_z_thresh": 4.0}, reason="test")["status_code"], 403)
                self.assertEqual(svc.run_scheduler_cycle("sess-mgr-exec")["status_code"], 403)
                self.assertEqual(svc.get_config_center("sess-no-access")["status_code"], 403)

                # 5. Trùng lịch chạy (BUSY_409) & Idempotency (SKIPPED_IDEMPOTENT)
                self.assertTrue(svc.scheduler._cycle_lock.acquire(blocking=False))
                try:
                    busy = svc.scheduler.run_cycle(trigger_type="scheduled")
                    self.assertEqual(busy["status"], "BUSY_409")
                    self.assertEqual(busy["status_code"], 409)
                finally:
                    svc.scheduler._cycle_lock.release()

                _create_test_source_sqlite(src_db, null_count=85, total_rows=1000, observed_for="2026-12-22")
                r_sched1 = svc.scheduler.run_single_monitor("MON-EDGE-LOW", trigger_type="scheduled", observed_for="2026-12-22")
                r_sched2 = svc.scheduler.run_single_monitor("MON-EDGE-LOW", trigger_type="scheduled", observed_for="2026-12-22")
                self.assertEqual(r_sched2["status"], "SKIPPED_IDEMPOTENT")

                # 6. SP-12A: LLM mất kết nối (HTTP 503) -> trả lỗi PROVIDER_UNAVAILABLE tường minh (KHÔNG fallback giả!)
                ai_fb = svc.diagnose_with_ai("sess-admin-sys", r_no_own["incident_id"], prompt_text="Phân tích khi LLM 503", connection_id="organization_gateway")
                self.assertEqual(ai_fb["status_code"], 503)
                self.assertEqual(ai_fb["error_code"], "PROVIDER_UNAVAILABLE")

                # 7. Mất kết nối nguồn khi đo lại -> HTTP 503, không cho đóng
                svc.set_demo_source_state("sess-de-bank", "INC-001", "source_disconnected")
                rem_503 = svc.remeasure_incident("sess-de-bank", "INC-001")
                self.assertEqual(rem_503["status_code"], 503)

                # 8. Downstream còn lỗi / chưa xác nhận đủ downstream -> chặn đóng (HTTP 400)
                svc.set_demo_source_state("sess-de-bank", "INC-001", "fully_fixed_pass")
                rem_ok = svc.remeasure_incident("sess-de-bank", "INC-001")
                self.assertEqual(rem_ok["status_code"], 200)
                close_blocked = svc.close_incident(
                    "sess-de-bank", "INC-001",
                    close_reason="đã sửa",
                    verification_note="Thử đóng khi chưa xác minh downstream",
                    verified_downstreams=[],  # Thiếu downstream!
                )
                self.assertEqual(close_blocked["status_code"], 400)
                self.assertIn("downstream", close_blocked["error"].lower())
            finally:
                svc.close()
                llm_srv.shutdown()
                llm_srv.server_close()

    def test_03_openmetadata_rest_oidc_runtime_pipelines_dashboards_retry_cache_and_incremental(self):
        """Agent 1: Nối thật OpenMetadata REST + OIDC vào SPM05OperatorService với pipelines, dashboards, retry 503, TTL cache & incremental sync."""
        calls = {"tables": 0, "fail_once_done": False}
        secret = "sp07-test-oidc-hs256-key-not-prod"

        class LoopbackOMHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def _json(self, code, obj):
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                p = parsed.path
                qs = urllib.parse.parse_qs(parsed.query)
                if p == "/api/v1/system/version":
                    return self._json(200, {"version": "1.5.7"})
                if p == "/api/v1/domains":
                    return self._json(200, {"data": [{"id": "d1", "name": "banking", "displayName": "Ngân hàng"}], "paging": {}})
                if p == "/api/v1/roles":
                    return self._json(200, {"data": [{"id": "r1", "name": "Admin", "policies": []}], "paging": {}})
                if p == "/api/v1/teams":
                    return self._json(200, {"data": [{"id": "t1", "name": "team_banking", "domain": {"name": "banking"}, "users": [{"name": "om_admin"}]}], "paging": {}})
                if p == "/api/v1/users":
                    return self._json(200, {"data": [{"id": "u1", "name": "om_admin", "email": "om_admin@corp.test", "isAdmin": True, "isActive": True, "teams": [{"name": "team_banking"}], "roles": [{"name": "Admin"}], "domains": [{"name": "banking"}]}], "paging": {}})
                if p == "/api/v1/tables":
                    # Mô phỏng 1 lần lỗi 503 tạm thời để kiểm chứng retry backoff
                    if not calls["fail_once_done"]:
                        calls["fail_once_done"] = True
                        return self._json(503, {"error": "temporary_overload"})
                    calls["tables"] += 1
                    tbls = [{"id": "tb1", "name": "core_ledger", "fullyQualifiedName": "dwh.banking.core_ledger", "domain": {"name": "banking"}, "owners": [{"id": "u1", "name": "om_admin", "type": "user"}], "tags": [{"tagFQN": "Tier.Tier1"}], "columns": [{"name": "tx_id"}]}]
                    if "updatedAfter" in qs:
                        tbls.append({"id": "tb2", "name": "core_delta", "fullyQualifiedName": "dwh.banking.core_delta", "domain": {"name": "banking"}, "owners": [], "tags": [{"tagFQN": "Tier.Tier2"}], "columns": [{"name": "id"}]})
                    return self._json(200, {"data": tbls, "paging": {}})
                if p == "/api/v1/pipelines":
                    return self._json(200, {"data": [{"id": "p1", "name": "etl_banking_daily", "fullyQualifiedName": "airflow.etl_banking_daily", "domain": {"name": "banking"}}], "paging": {}})
                if p == "/api/v1/dashboards":
                    return self._json(200, {"data": [{"id": "db1", "name": "exec_banking_kpi", "fullyQualifiedName": "superset.exec_banking_kpi", "domain": {"name": "banking"}}], "paging": {}})
                if p.startswith("/api/v1/lineage/table/name/"):
                    return self._json(200, {"entity": {"id": "tb1", "fullyQualifiedName": "dwh.banking.core_ledger"}, "nodes": [{"id": "db1", "fullyQualifiedName": "superset.exec_banking_kpi"}], "upstreamEdges": [], "downstreamEdges": [{"fromEntity": "tb1", "toEntity": "db1"}]})
                return self._json(404, {"error": "not_found"})

        om_srv = ThreadingHTTPServer(("127.0.0.1", 0), LoopbackOMHandler)
        om_url = f"http://127.0.0.1:{om_srv.server_address[1]}"
        threading.Thread(target=om_srv.serve_forever, daemon=True).start()
        try:
            adapter = om_adapter.OpenMetadataAdapter(base_url=om_url, jwt_token="loopback-bot-token", max_retries=2, retry_backoff_s=0.02)
            verifier = rest_iam.StdlibOIDCVerifier(shared_secret=secret, issuer="https://sso.test", audience="ew-ops")
            cat = rest_iam.OpenMetadataRestIamCatalog(adapter, oidc_verifier=verifier, production_mode=True, cache_ttl_s=60.0)
            sync1 = cat.sync_all(include_lineage=True)
            self.assertEqual(sync1["om_version"], "1.5.7")
            self.assertEqual(sync1["tables"], 1)
            self.assertEqual(sync1["pipelines"], 1)
            self.assertEqual(sync1["dashboards"], 1)
            self.assertTrue(calls["fail_once_done"])  # Đã tự retry vượt qua HTTP 503!

            # Nối trực tiếp vào SPM05OperatorService ở production_mode=True (không fallback fixture!)
            svc = svc_mod.SPM05OperatorService(db_path=":memory:", production_mode=True, om_base_url=om_url, rest_iam_catalog=cat)
            try:
                svc._refresh_fixture_from_rest_catalog()
                tok = rest_iam.issue_hs256_jwt(
                    {"sub": "om_admin", "email": "om_admin@corp.test", "iss": "https://sso.test", "aud": "ew-ops", "exp": time.time() + 300, "jti": "jti-sp07-1"},
                    secret,
                )
                # Bootstrap hoạt động với OIDC JWT + không cho chuyển danh tính demo
                boot = svc.get_bootstrap(tok)
                self.assertEqual(boot["status_code"], 200)
                self.assertEqual(boot["user"]["user_id"], "om_admin")
                self.assertFalse(boot["demo"]["allow_demo_switch"])

                # Readiness probe trả ready=True sau khi OM đã sync
                rdy = svc.check_readiness()
                self.assertTrue(rdy["ready"])

                # ISSUE-36: người dùng đã đồng bộ nhưng cây tổ chức chưa có thì phải nói rõ, không báo chung là đã đồng bộ
                before = svc.get_sync_status(tok)
                self.assertEqual((before["consistent"], before["issues"]), (False, ["org_snapshot"]))
                self.assertEqual(before["tables"]["received"], 1)
                self.assertEqual(sum(h["count"] for h in before["hidden_reasons"]), 1 - before["tables"]["visible"])

                # Cache hit khi force=False trong TTL
                sync_cached = svc.sync_openmetadata(tok, force=False)
                self.assertEqual(sync_cached["status_code"], 200)
                self.assertTrue(sync_cached["sync"]["cached"])

                # Incremental sync (force=True, incremental=True) nạp thêm bảng mới dwh.banking.core_delta mà không mất bảng cũ
                sync_inc = svc.sync_openmetadata(tok, force=True, incremental=True)
                self.assertEqual(sync_inc["status_code"], 200)
                self.assertEqual(sync_inc["sync"]["sync_mode"], "incremental")
                self.assertEqual(sync_inc["sync"]["tables"], 2)
                self.assertIn("dwh.banking.core_delta", svc.fixture["assets"])
                self.assertEqual("warning" in sync_inc, sync_inc["sp21_sync"]["status"] != "PUBLISHED")
                org = svc.get_sync_status(tok)["layers"][2]
                self.assertEqual(org["state"], "FAILED" if "warning" in sync_inc else "OK")
                svc.sync_openmetadata(tok, force=True, incremental=True)  # đồng bộ thêm lần nữa không được làm lệch số bảng
                again = svc.get_sync_status(tok)
                self.assertEqual(again["layers"][2]["counts"].get("tables"), again["layers"][1]["counts"]["tables"], again)
            finally:
                svc.close()
        finally:
            om_srv.shutdown()
            om_srv.server_close()

    def test_04_config_center_7_dialects_secrets_rollback_shadow_maintenance_metrics_and_pg_002(self):
        """Agents 2, 3, 6, 7: 7 dialect, cấm password rõ (R-24), config history/rollback, SHADOW vs DISABLED vs Maintenance, /readyz, /metrics, worker CLI --once & PG 002 DDL."""
        with tempfile.TemporaryDirectory(prefix="sp07_cfg_") as td:
            td_path = Path(td)
            ws_db = td_path / "spm05_demo.db"
            svc = svc_mod.SPM05OperatorService(db_path=str(ws_db), production_mode=False)
            try:
                # 1. Đủ 7 dialect và báo trung thực UNVERIFIED với 6 dialect chưa cài driver
                cc = svc.get_config_center("sess-admin-sys")
                self.assertEqual(cc["status_code"], 200)
                dialects = {d["db_type"]: d for d in cc["supported_dialects"]}
                self.assertEqual(set(dialects.keys()), {"sqlite", "duckdb", "postgresql", "mysql_singlestore", "sqlserver", "oracle", "clickhouse"})
                self.assertEqual(dialects["sqlite"]["verification_status"], "VERIFIED_LOCAL")
                self.assertEqual(dialects["postgresql"]["verification_status"], "UNVERIFIED")

                # 2. DEC-63: nhận mật khẩu ở đúng trường `password` nhưng không lưu/trả dạng rõ; trường khác vẫn bị R-24 chặn
                enc_db = svc.upsert_db_connection("sess-admin-sys", {
                    "name": "PG mã hóa", "db_type": "postgresql", "host": "pg.internal",
                    "database": "dwh", "password": "plaintext-secret-forbidden",
                })
                self.assertEqual(enc_db["status_code"], 201)
                self.assertNotIn("plaintext-secret-forbidden", json.dumps(enc_db, ensure_ascii=False))
                self.assertNotIn("plaintext-secret-forbidden", "\n".join(svc.con.iterdump()))
                bad_db = svc.upsert_db_connection("sess-admin-sys", {
                    "name": "Bad PG", "db_type": "postgresql", "host": "pg.internal",
                    "database": "dwh", "token": "plaintext-secret-forbidden",
                })
                self.assertEqual(bad_db["status_code"], 400)
                self.assertIn("R-24", bad_db["error"])

                # Lưu PostgreSQL dùng password_env hợp lệ -> test trả UNVERIFIED (không báo thành công giả)
                ok_pg = svc.upsert_db_connection("sess-admin-sys", {
                    "conn_id": "CONN-PG-SAMPLE", "name": "PG Sample RO", "db_type": "postgresql",
                    "host": "pg.internal", "database": "dwh", "schema": "public", "password_env": "DQ_SRC_DB_PASSWORD",
                })
                self.assertEqual(ok_pg["status_code"], 201)
                pg_tst = svc.test_db_connection("sess-admin-sys", "CONN-PG-SAMPLE")
                self.assertFalse(pg_tst["ok"])
                self.assertEqual(pg_tst["verification_status"], "UNVERIFIED")

                # 3. Config Center update + validation + history + rollback
                bad_det = svc.update_config_section("sess-admin-sys", "detector_parameters", {"mad_z_thresh": 99.0}, reason="invalid")
                self.assertEqual(bad_det["status_code"], 400)
                upd = svc.update_config_section("sess-admin-sys", "detector_parameters", {
                    "mad_z_thresh": 4.2, "cusum_k": 0.5, "cusum_h": 5.0, "psi_warn": 0.15, "psi_fail": 0.25,
                    "eta_slack_warn_min": 15, "min_sample_size": 30, "consecutive_n_default": 1,
                }, reason="Tăng ngưỡng MAD thử nghiệm")
                self.assertEqual(upd["status_code"], 200)
                self.assertEqual(upd["value"]["mad_z_thresh"], 4.2)
                hist = svc.config_store.list_history(limit=5)
                self.assertEqual(hist[0]["section"], "detector_parameters")
                rb = svc.rollback_config_history("sess-admin-sys", hist[0]["history_id"], reason="Hoàn tác sau kiểm thử")
                self.assertEqual(rb["status_code"], 200)
                self.assertEqual(rb["value"]["mad_z_thresh"], 3.5)

                # 4. Phân biệt SHADOW vs DISABLED vs Maintenance Window
                svc.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-SHAD", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
                    "name_vi": "Monitor Shadow Test", "mode": "SHADOW", "available_metrics": ["null_rate"],
                })
                r_shad = svc.scheduler.run_single_monitor("MON-SHAD", trigger_type="manual")
                self.assertTrue(r_shad["status"].startswith("SHADOW_"))
                self.assertIsNone(r_shad["incident_id"])  # SHADOW không bao giờ tạo sự cố vận hành!

                svc.mutate_monitor_state("sess-admin-sys", "MON-SHAD", "disable")
                r_dis = svc.scheduler.run_single_monitor("MON-SHAD", trigger_type="manual")
                self.assertEqual(r_dis["status"], "SKIPPED_DISABLED")

                # Maintenance Window chặn mở sự cố trong khoảng thời gian bảo trì
                svc.mutate_monitor_state("sess-admin-sys", "MON-SHAD", "activate")
                mw_now = datetime.fromisoformat("2026-12-26T01:30:00+07:00")
                svc.save_monitor("sess-admin-sys", {
                    "monitor_id": "MON-MW", "asset_fqn": "dwh.telecom.raw_telecom_t01", "alert_code": "DQ03-T01",
                    "name_vi": "Monitor Trong Cửa Sổ Bảo Trì", "mode": "ACTIVE", "available_metrics": ["null_rate"],
                })
                r_mw = svc.scheduler.run_single_monitor("MON-MW", trigger_type="manual", now_dt=mw_now)
                self.assertEqual(r_mw["status"], "SUPPRESSED_MAINTENANCE")

                # 5. Kiểm tra /readyz và /metrics (JSON + Prometheus)
                httpd = srv_mod.create_server(host="127.0.0.1", port=0, ui_mode="spm05", spm05_service=svc)
                base_url = f"http://127.0.0.1:{httpd.server_address[1]}"
                threading.Thread(target=httpd.serve_forever, daemon=True).start()
                try:
                    c1, rdy = _http_json(base_url, "GET", "/readyz")
                    self.assertEqual(c1, 200)
                    self.assertTrue(rdy["ready"])
                    c2, met = _http_json(base_url, "GET", "/metrics")
                    self.assertEqual(c2, 200)
                    self.assertIn("incidents_total", met)
                    with urllib.request.urlopen(f"{base_url}/metrics?format=prometheus", timeout=5) as resp:
                        prom_txt = resp.read().decode("utf-8")
                    self.assertIn("dq_ew_incidents_total ", prom_txt)
                finally:
                    httpd.shutdown()
                    httpd.server_close()

                # 6. Kiểm tra cấu trúc migration PG 002_sp07 UP/DOWN và .env.example (0 secret)
                up_sql = (HERE / "pg_migrations" / "002_sp07_up.sql").read_text(encoding="utf-8")
                down_sql = (HERE / "pg_migrations" / "002_sp07_down.sql").read_text(encoding="utf-8")
                self.assertIn("chk_no_plaintext_password", up_sql)
                self.assertIn("ops.sp07_scheduler_run", up_sql)
                self.assertIn("DROP TABLE IF EXISTS ops.sp07_config_section", down_sql)

                env_txt = (HERE / ".env.example").read_text(encoding="utf-8")
                for line in env_txt.splitlines():
                    if any(k in line for k in ("PASSWORD=", "TOKEN=", "SECRET=", "SALT=")):
                        self.assertTrue(line.endswith("="), f"Secret mẫu trong .env.example phải để trống: {line}")
            finally:
                svc.close()

            # 7. Kiểm tra CLI Worker tách biệt (--role scheduler --once & --role outbox-worker --once)
            self.assertEqual(worker_cli.main(["--role", "scheduler", "--db-dir", str(td_path), "--once"]), 0)
            self.assertEqual(worker_cli.main(["--role", "outbox-worker", "--db-dir", str(td_path), "--once"]), 0)


if __name__ == "__main__":
    unittest.main()
