"""SP-06 (Vai trò 4, 5 & 6): Kiểm thử hợp đồng AI Gateway qua loopback, deep link 2 chiều OM,
luồng đầy đủ OM -> Công việc -> Sự cố -> AI -> Duyệt tách người -> Đo lại SQLite thật -> Đóng,
HTTP 409, thay đổi/thu hồi phiên, F-59/F-60 Outbox & DLQ replay, PG migration/rollback, và Backup/Restore.
"""
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

import delivery_reliability as dr
import om_spm05_service as svc_mod
import om_workspace_server as srv_mod
import pg_store
import sp06_ai_gateway as gw_mod
import sp06_ops_worker as ops_mod


class _MockAIGatewayState:
    def __init__(self):
        self.mode = "ok"  # ok | write_sql | outage_503
        self.received_payloads = []


def _start_mock_ai_gateway(state: _MockAIGatewayState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or "0")
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            state.received_payloads.append(body)

            if state.mode == "outage_503":
                self.send_response(503)
                self.end_headers()
                self.wfile.write(b'{"error":"gateway unavailable"}')
                return

            if state.mode == "write_sql":
                resp = {
                    "model": "internal-llm-v1",
                    "summary": "Chạy DROP TABLE raw_banking_t02 để xử lý nhanh",
                    "hypotheses": [],
                }
            else:
                eids = body.get("allowed_evidence_ids") or []
                resp = {
                    "model": "internal-llm-v1",
                    "summary": "Phân tích từ AI Gateway nội bộ dựa trên bằng chứng tổng hợp.",
                    "hypotheses": [
                        {
                            "cause": "Nguồn đối tác thiếu trường so_dinh_danh ở đợt nạp sáng",
                            "evidence_ids": [eids[0], "EV-HALLUCINATED-999"] if eids else ["EV-HALLUCINATED-999"],
                        }
                    ],
                    "investigation_steps": ["Kiểm tra log ETL đọc nguồn (chỉ đọc)"],
                    "proposed_remediation": ["Nạp bù phân vùng sạch và chạy đo lại trên Engine"],
                }

            raw = json.dumps(resp, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    return httpd, th


class _FakePGCursor:
    def __init__(self, log):
        self.log = log

    def execute(self, sql):
        self.log.append(sql)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _FakePGConn:
    def __init__(self):
        self.executed = []
        self.commits = 0

    def cursor(self):
        return _FakePGCursor(self.executed)

    def commit(self):
        self.commits += 1

    def close(self):
        pass


class TestSP06UxAiGatewayAndServerOps(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="sp06_e2e_")
        self.db_path = Path(self.tmp.name) / "ws.db"
        self.src_path = Path(self.tmp.name) / "src.db"

        self.gw_state = _MockAIGatewayState()
        self.gw_httpd, self.gw_thread = _start_mock_ai_gateway(self.gw_state)
        self.gw_url = f"http://127.0.0.1:{self.gw_httpd.server_address[1]}/v1/diagnose"
        self.gw_adapter = gw_mod.InternalAIGatewayAdapter(
            gateway_url=self.gw_url,
            allowed_hosts="127.0.0.1,localhost",
            timeout_s=5,
        )

        self.svc = svc_mod.SPM05OperatorService(
            db_path=str(self.db_path),
            source_db_path=str(self.src_path),
            om_base_url="https://om-dev.internal.example",
            om_version="1.5.4",
            ew_base_url="http://127.0.0.1:8766",
            ai_gateway=self.gw_adapter,
        )
        self.httpd = srv_mod.create_server(host="127.0.0.1", port=0, ui_mode="spm05", spm05_service=self.svc)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        self.svc.close()
        self.gw_httpd.shutdown()
        self.gw_httpd.server_close()
        self.gw_thread.join(timeout=5)
        self.tmp.cleanup()

    def _req(self, method, path, session_id=None, body=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        headers = {"Accept": "application/json"}
        if session_id:
            headers["Authorization"] = f"Bearer {session_id}"
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                raw = resp.read().decode("utf-8")
                ctype = resp.headers.get("Content-Type", "")
                return resp.status, (json.loads(raw) if "application/json" in ctype else raw)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            try:
                return exc.code, json.loads(raw)
            except ValueError:
                return exc.code, raw

    def test_01_ai_gateway_loopback_pii_block_evidence_grounding_and_fallback(self):
        _, listed = self._req("GET", "/api/v2/me/ai-connections", "sess-de-bank")
        self.assertTrue(listed["organization_gateway_available"])
        self.assertNotIn(self.gw_url, json.dumps(listed))
        code, missed = self._req("POST", "/api/v2/incidents/INC-003/ai-diagnose", "sess-de-bank", {"prompt_text": "Kiểm tra"})
        self.assertEqual(code, 412)
        self.assertFalse(self.gw_state.received_payloads)
        # 1. Gọi AI Gateway hợp lệ qua loopback -> lọc tổng hợp, băm actor, giữ evidence thật & bỏ evidence ảo
        c, res = self._req("POST", "/api/v2/incidents/INC-003/ai-diagnose", "sess-de-bank", {"prompt_text": "Phân tích lỗi tỷ lệ NULL", "connection_id": "organization_gateway"})
        self.assertEqual(c, 200)
        adv = res["advice"]
        self.assertEqual(adv["mode"], "INTERNAL_AI_GATEWAY")
        self.assertTrue(adv["read_only"])
        self.assertFalse(adv["sql_executed"])
        self.assertIn("EV-HALLUCINATED-999", adv["gateway"]["dropped_evidence_ids"])
        self.assertEqual(adv["hypotheses"][0]["evidence_ids"], ["EV-INC-003-ORIG"])
        # Kiểm tra payload thực sự gửi sang gateway không chứa PII & đã băm actor
        sent = self.gw_state.received_payloads[-1]
        self.assertTrue(sent["aggregate_only"])
        self.assertTrue(sent["actor_hash"].startswith("usr_"))
        self.assertNotIn("raw_rows", sent)

        # 2. Chặn prompt chứa PII (CCCD 12 số) hoặc SQL ghi TRƯỚC khi gọi gateway
        prev_cnt = len(self.gw_state.received_payloads)
        c_pii, _ = self._req("POST", "/api/v2/incidents/INC-003/ai-diagnose", "sess-de-bank", {"prompt_text": "Kiểm tra CCCD 012345678912", "connection_id": "organization_gateway"})
        self.assertEqual(c_pii, 400)
        c_sql, _ = self._req("POST", "/api/v2/incidents/INC-003/ai-diagnose", "sess-de-bank", {"prompt_text": "Hãy chạy DELETE FROM raw_banking_t02", "connection_id": "organization_gateway"})
        self.assertEqual(c_sql, 400)
        self.assertEqual(len(self.gw_state.received_payloads), prev_cnt)

        # 3. SP-12A: Gateway trả SQL ghi bị chặn -> báo lỗi PROVIDER_UNAVAILABLE tường minh (KHÔNG tự sinh fallback giả!)
        self.gw_state.mode = "write_sql"
        c_ws, r_ws = self._req("POST", "/api/v2/incidents/INC-003/ai-diagnose", "sess-de-bank", {"prompt_text": "Đề xuất sửa", "connection_id": "organization_gateway"})
        self.assertEqual(c_ws, 503)
        self.assertEqual(r_ws["error_code"], "PROVIDER_UNAVAILABLE")

        # 4. SP-12A: Gateway mất kết nối (HTTP 503) -> báo lỗi PROVIDER_UNAVAILABLE tường minh (KHÔNG tự sinh fallback giả!)
        self.gw_state.mode = "outage_503"
        c_fb, r_fb = self._req("POST", "/api/v2/incidents/INC-003/ai-diagnose", "sess-de-bank", {"prompt_text": "Kiểm tra outage", "connection_id": "organization_gateway"})
        self.assertEqual(c_fb, 503)
        self.assertEqual(r_fb["error_code"], "PROVIDER_UNAVAILABLE")

    def test_02_bidirectional_om_deeplinks_rbac_409_and_session_revocation(self):
        # Deep link khác nhau giữa OM 1.2 và OM 1.5
        dl_12 = gw_mod.build_om_deep_links(asset_fqn="dwh.banking.raw_banking_t02", incident_id="INC-003", om_base_url="https://om.local", om_version="1.2.4")
        dl_15 = gw_mod.build_om_deep_links(asset_fqn="dwh.banking.raw_banking_t02", incident_id="INC-003", om_base_url="https://om.local", om_version="1.5.4")
        self.assertTrue(dl_12["ew_to_om"]["quality_url"].endswith("/profiler"))
        self.assertTrue(dl_15["ew_to_om"]["quality_url"].endswith("/profiler/data-quality"))
        self.assertIn("source=openmetadata", dl_15["om_to_ew"]["incident_url"])

        # Endpoint /api/v2/deeplink/resolve kiểm tra quyền phía server: 401 (no auth), 403 (ngoài domain), 200 (hợp lệ)
        self.assertEqual(self._req("GET", "/api/v2/deeplink/resolve?incident_id=INC-003")[0], 401)
        self.assertEqual(self._req("GET", "/api/v2/deeplink/resolve?incident_id=INC-003", "sess-de-ecom")[0], 403)
        c_ok, dl_res = self._req("GET", "/api/v2/deeplink/resolve?incident_id=INC-003&source=openmetadata", "sess-de-bank")
        self.assertEqual(c_ok, 200)
        self.assertEqual(dl_res["target_view"], "incident_detail")
        self.assertEqual(dl_res["deep_links"]["ew_to_om"]["om_version"], "1.5.4")

        # HTTP 409 Conflict khi 2 người cập nhật cùng version
        _, d = self._req("GET", "/api/v2/incidents/INC-001", "sess-de-bank")
        v0 = d["incident"]["version"]
        self.assertEqual(self._req("POST", "/api/v2/incidents/INC-001/assign", "sess-de-bank",
                                   {"assignee_id": "usr_de_bank", "assignee_type": "user", "expected_version": v0})[0], 200)
        self.assertEqual(self._req("POST", "/api/v2/incidents/INC-001/assign", "sess-ops-core",
                                   {"assignee_id": "usr_ops_core", "assignee_type": "user", "expected_version": v0})[0], 409)

        # Thu hồi phiên làm việc tức thời -> request kế tiếp nhận 401 ngay
        self.svc.iam.revoke_session("sess-de-ecom")
        self.assertEqual(self._req("GET", "/api/v2/my-workspace", "sess-de-ecom")[0], 401)

    def test_03_full_e2e_flow_from_om_deeplink_to_sqlite_mutation_remeasure_and_close(self):
        # 1. OM deep link -> xác thực & lấy incident INC-003
        c1, dl = self._req("GET", "/api/v2/deeplink/resolve?incident_id=INC-003", "sess-de-bank")
        self.assertEqual(c1, 200)
        iid = dl["incident_id"]
        # 2. Mở Công việc của tôi -> thấy INC-003 + thống kê F-74
        c2, ws = self._req("GET", "/api/v2/my-workspace", "sess-de-bank")
        self.assertEqual(c2, 200)
        self.assertGreater(ws["provenance_summary"]["total"], 0)
        # 3. Xem chi tiết + Lineage + AI đề xuất
        c3, det = self._req("GET", f"/api/v2/incidents/{iid}", "sess-de-bank")
        self.assertEqual(c3, 200)
        self.assertGreater(len(det["incident"]["downstreams"]), 0)
        c4, ai_r = self._req("POST", f"/api/v2/incidents/{iid}/ai-diagnose", "sess-de-bank", {"prompt_text": "Đề xuất xử lý", "connection_id": "organization_gateway"})
        self.assertEqual(c4, 200)
        self.assertEqual(ai_r["advice"]["mode"], "INTERNAL_AI_GATEWAY")
        # 4. Đề xuất kế hoạch HITL -> chặn tự duyệt (403) -> Data Owner duyệt (200)
        c5, pl = self._req("POST", f"/api/v2/incidents/{iid}/plans", "sess-de-bank", {
            "title": "Bổ sung so_dinh_danh trên nguồn raw_banking_t02",
            "steps": ["1. Nạp lại dữ liệu chuẩn", "2. Đo lại qua Engine"],
            "rollback_plan": "Khôi phục snapshot trước nạp",
            "submit_for_approval": True,
        })
        self.assertEqual(c5, 201)
        pid = pl["plan_id"]
        self.assertEqual(self._req("POST", f"/api/v2/plans/{pid}/transition", "sess-de-bank", {"action": "approve"})[0], 403)
        self.assertEqual(self._req("POST", f"/api/v2/plans/{pid}/transition", "sess-own-bank", {"action": "approve", "reason": "Đạt yêu cầu"})[0], 200)
        # 5. Thay đổi dữ liệu trực tiếp trong bảng SQLite nguồn -> Đo lại qua Engine (PASS)
        with closing(sqlite3.connect(str(self.src_path))) as con:
            con.execute("UPDATE raw_banking_t02 SET so_dinh_danh='SYN_FIXED' WHERE so_dinh_danh IS NULL")
            con.commit()
        c6, rem = self._req("POST", f"/api/v2/incidents/{iid}/remeasure", "sess-de-bank", {})
        self.assertEqual(c6, 200)
        self.assertEqual(rem["remeasure_evidence"]["status"], "PASS")
        self.assertEqual(rem["remeasure_evidence"]["observed_value"], 0.0)
        self.assertNotEqual(rem["incident"]["incident_status"], "RESOLVED")  # Q-59: chưa tự đóng
        # 6. Đóng thủ công sau xác minh đủ downstream
        dns = [d["fqn"] for d in rem["incident"]["downstreams"]]
        c7, closed = self._req("POST", f"/api/v2/incidents/{iid}/close", "sess-de-bank", {
            "close_reason": "đã sửa",
            "verification_note": "Đã đo lại từ SQLite đạt 0% NULL và xác minh downstream",
            "verified_downstreams": dns,
        })
        self.assertEqual(c7, 200)
        self.assertEqual(closed["incident"]["incident_status"], "RESOLVED")

    def test_04_role5_f59_f60_outbox_dlq_replay_pg_migrations_backup_and_healthz(self):
        # /healthz kiểm tra thực tế các thành phần
        ch, health = self._req("GET", "/healthz")
        self.assertEqual(ch, 200)
        self.assertEqual(health["status"], "ok")
        self.assertEqual(health["components"]["source_db_readonly"], "ok")

        # F-59 write-ahead attempt reservation & F-60 scheduler worker + BUSY_409 lock
        ob_path = Path(self.tmp.name) / "ops_outbox.db"
        ob = dr.NotificationDeliveryOutbox(ob_path, retry_policy={"max_attempts": 2, "base_backoff_sec": 0})
        try:
            rec = ob.create_and_enqueue(
                incident_id="INC-OPS-1", priority="P1", primary_channel="oncall_chat",
                recipient="team_banking", message="[P1] Kiểm tra F-59/F-60", idempotency_key="f59-k1",
            )
            worker = ops_mod.SP06SchedulerOutboxWorker(ob, ops_mod.NotifierOutboxTransport(dry_run=True))
            # Mô phỏng chu kỳ đang bận -> trả BUSY_409
            worker._cycle_lock.acquire()
            try:
                busy = worker.run_drain_cycle()
                self.assertEqual(busy["status"], "BUSY_409")
                self.assertEqual(busy["status_code"], 409)
            finally:
                worker._cycle_lock.release()
            done = worker.run_drain_cycle()
            self.assertEqual(done["status"], "OK")
            self.assertEqual(done["processed"], 1)
            final_rec = ob.get(rec["delivery_id"])
            # SP-11 (F-89): dry_run=True PHẢI trả DRY_RUN (không coi là DELIVERED thực tế)!
            self.assertEqual(final_rec["state"], dr.DeliveryState.DRY_RUN)
            self.assertIsNotNone(final_rec["attempt_reserved_at"])
            actions = [a["action"] for a in ob.audit_log(rec["delivery_id"])]
            self.assertIn("reserve_attempt", actions)
            self.assertLess(actions.index("reserve_attempt"), actions.index("record_dry_run"))

            # Xác minh gửi thật (FakeDeliveryTransport OK) mới chuyển DELIVERED & confirm_delivered!
            rec_real = ob.create_and_enqueue(
                incident_id="INC-OPS-2", priority="P1", primary_channel="oncall_chat",
                recipient="team_banking", message="[P1] Kiểm tra gửi thật F-89", idempotency_key="f59-k2-real",
            )
            real_worker = ops_mod.SP06SchedulerOutboxWorker(ob, dr.FakeDeliveryTransport({"oncall_chat": ["OK"]}))
            done_real = real_worker.run_drain_cycle()
            self.assertEqual(done_real["processed"], 1)
            real_rec = ob.get(rec_real["delivery_id"])
            self.assertEqual(real_rec["state"], dr.DeliveryState.DELIVERED)
            real_actions = [a["action"] for a in ob.audit_log(rec_real["delivery_id"])]
            self.assertLess(real_actions.index("reserve_attempt"), real_actions.index("confirm_delivered"))
        finally:
            ob.close()

        # DLQ replay API có phân quyền (Data Engineer bị 403, Admin được 200)
        _, gov = self._req("GET", "/api/v2/governance", "sess-admin-sys")
        dlq_items = [o for o in gov["outbox_deliveries"] if o["state"] == "DEAD_LETTER"]
        self.assertGreaterEqual(len(dlq_items), 1)
        did = dlq_items[0]["delivery_id"]
        self.assertEqual(self._req("POST", f"/api/v2/outbox/{did}/replay", "sess-de-bank", {})[0], 403)
        c_rep, r_rep = self._req("POST", f"/api/v2/outbox/{did}/replay", "sess-admin-sys", {"extra_attempts": 2})
        self.assertEqual(c_rep, 200)
        self.assertEqual(r_rep["delivery"]["state"], "QUEUED")

        # PostgreSQL migration UP & DOWN (001_sp06) + kiểm tra ràng buộc tách người duyệt & F-59
        fake_pg = _FakePGConn()
        up_res = pg_store.apply_sp06_migration(con=fake_pg)
        down_res = pg_store.rollback_sp06_migration(con=fake_pg)
        self.assertEqual(up_res["applied"], "001_sp06")
        self.assertEqual(down_res["rolled_back"], "001_sp06")
        self.assertIn("attempt_reserved_at", fake_pg.executed[0])
        self.assertIn("chk_proposer_neq_approver", fake_pg.executed[0])
        self.assertIn("DROP TABLE IF EXISTS ops.notification_delivery", fake_pg.executed[1])

        # Kiểm tra .env.example: mọi biến bí mật để trống (R-24)
        env_example = (Path(__file__).resolve().parent / ".env.example").read_text(encoding="utf-8")
        for secret_key in ("OM_JWT_TOKEN", "DQ_OIDC_HS256_SECRET", "POSTGRES_PASSWORD", "DQ_PG_DSN", "DQ_AI_GATEWAY_TOKEN", "DQ_PII_SALT"):
            self.assertIn(f"{secret_key}=\n", env_example.replace("\r\n", "\n"))
        self.assertTrue((Path(__file__).resolve().parent / "docker-compose.sp06.yml").is_file())

        # Backup & Restore SQLite round-trip kèm xác minh SHA-256 & integrity_check
        bak_dir = Path(self.tmp.name) / "backups"
        bak = ops_mod.backup_sqlite_db(self.db_path, bak_dir)
        restored_path = Path(self.tmp.name) / "restored.db"
        res_info = ops_mod.restore_sqlite_db(bak["backup_path"], restored_path, expected_sha256=bak["sha256"])
        self.assertEqual(res_info["integrity_check"], "ok")
        with self.assertRaises(ValueError):
            ops_mod.restore_sqlite_db(bak["backup_path"], restored_path, expected_sha256="0" * 64)


if __name__ == "__main__":
    unittest.main()
