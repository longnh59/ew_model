"""SP-12A (Agent 8): Bộ kiểm thử độc lập toàn diện cho Real LLM Integration,
Personal AI Settings, Encrypted AES-256-GCM Vault, 11-Provider Registry,
Real Investigation Context, Zero Fake Fallback, 3-Tier Real Testing & SSE Streaming.

Lưu ý phân loại trung thực (SP-12A QA):
- Các kiểm thử giao thức loopback HTTP trong tệp này thuộc nhóm `UNIT_PASS` / `CONTRACT_PASS` / `MOCK_PASS`.
- KHÔNG cộng dồn `MOCK_PASS` thành `LIVE_INFERENCE_VERIFIED` đối với API cloud thật (khi chưa có API key thật của người dùng).
"""
from __future__ import annotations

from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import om_spm05_service as svc_mod
import om_workspace_server as srv_mod
import sp12a_llm_vault_and_providers as llm_mod


def _http_req(base_url: str, method: str, path: str, *, token: str = "", body: dict | None = None) -> tuple[int, dict]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(f"{base_url}{path}", data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        exc.close()
        try:
            return exc.code, (json.loads(raw) if raw else {})
        except ValueError:
            return exc.code, {"error": raw}


class _LoopbackProviderState:
    def __init__(self) -> None:
        self.mode = "ok"  # ok | auth_401 | model_404 | rate_429 | timeout | empty | redirect_302 | stream_ok
        self.received: list[dict] = []


def _start_loopback_provider(state: _LoopbackProviderState) -> tuple[ThreadingHTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _json(self, code: int, obj: dict, extra_headers: dict | None = None):
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            try:
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("x-request-id", "req-loopback-sp12a-01")
                for k, v in (extra_headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                pass

        def do_GET(self):
            if state.mode == "redirect_302":
                self.send_response(302)
                self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
                self.end_headers()
                return
            if state.mode == "auth_401":
                auth_val = self.headers.get("Authorization") or self.headers.get("x-api-key") or self.headers.get("x-goog-api-key") or ""
                self._json(401, {"error": f"Invalid credential {auth_val}"})
                return
            if self.path.endswith("/api/tags"):
                self._json(200, {"models": [{"name": "llama3.1:8b"}, {"name": "qwen2.5:14b"}]})
                return
            if self.headers.get("x-goog-api-key"):
                self._json(200, {"models": [{"name": "models/gemini-2.5-flash"}, {"name": "models/gemini-2.5-pro"}]})
                return
            self._json(200, {"data": [{"id": "live-model-alpha"}, {"id": "live-model-beta"}]})

        def do_POST(self):
            ln = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(ln).decode("utf-8") if ln > 0 else "{}"
            body = json.loads(raw)
            state.received.append({"path": self.path, "headers": dict(self.headers), "body": body})

            if state.mode == "redirect_302":
                self.send_response(302)
                self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
                self.end_headers()
                return
            if state.mode == "auth_401":
                self._json(401, {"error": f"Unauthorized key: {self.headers.get('Authorization', '')}"})
                return
            if state.mode == "model_404":
                self._json(404, {"error": "The model does not exist"})
                return
            if state.mode == "rate_429":
                self._json(429, {"error": "Rate limit exceeded"})
                return
            if state.mode == "timeout":
                time.sleep(3.8)
                self._json(200, {"choices": [{"message": {"content": "too late"}}]})
                return
            if state.mode == "empty":
                self._json(200, {"choices": [{"message": {"content": ""}}]})
                return

            # Xác định prompt cuối cùng để trả lời động (không cố định!)
            user_text = ""
            if "contents" in body:  # Gemini
                user_text = body["contents"][-1]["parts"][0]["text"]
            elif "messages" in body:
                user_text = body["messages"][-1]["content"]

            reply = f"Phản hồi từ model cho câu hỏi: {user_text[:120]}"
            m_nonce = re.search(r"\[([0-9A-F]{8})\]", user_text)
            m_sum = re.search(r"tổng của (\d+)\s*\+\s*(\d+)", user_text)
            if m_nonce and m_sum:
                reply = json.dumps({"nonce": m_nonce.group(1), "sum": int(m_sum.group(1)) + int(m_sum.group(2))})
            elif "EV-" in raw:
                eids = sorted(set(re.findall(r"EV-[A-Za-z0-9_-]+", raw)))[:2]
                reply = f"**Sự kiện đã quan sát**: Dẫn chứng {', '.join(eids)} cho câu hỏi '{user_text[:60]}'.\n```sql\nSELECT COUNT(*) FROM tbl_rand;\n```"

            if body.get("stream") or "streamGenerateContent" in self.path:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("x-request-id", "req-stream-sp12a-01")
                self.end_headers()
                words = reply.split(" ")
                try:
                    for idx, w in enumerate(words):
                        tok = (w + (" " if idx < len(words) - 1 else ""))
                        if self.path.endswith("/api/chat"):
                            line = json.dumps({"message": {"content": tok}, "done": False}) + "\n"
                        else:
                            line = "data: " + json.dumps({"id": "chatcmpl-stream", "choices": [{"delta": {"content": tok}}]}) + "\n\n"
                        self.wfile.write(line.encode("utf-8"))
                        self.wfile.flush()
                        if state.mode == "stream_slow":
                            time.sleep(0.05)
                    if self.path.endswith("/api/chat"):
                        self.wfile.write((json.dumps({"message": {"content": ""}, "done": True, "prompt_eval_count": 20, "eval_count": 15}) + "\n").encode("utf-8"))
                    else:
                        self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                    pass
                return

            if ":generateContent" in self.path:
                self._json(200, {
                    "candidates": [{"content": {"parts": [{"text": reply}]}}],
                    "usageMetadata": {"promptTokenCount": 42, "candidatesTokenCount": 18, "totalTokenCount": 60},
                })
                return
            if self.path.endswith("/messages"):
                self._json(200, {
                    "id": "msg_anthropic_01",
                    "content": [{"type": "text", "text": reply}],
                    "usage": {"input_tokens": 50, "output_tokens": 22},
                })
                return
            if self.path.endswith("/api/chat"):
                self._json(200, {
                    "message": {"role": "assistant", "content": reply},
                    "done": True, "prompt_eval_count": 30, "eval_count": 14,
                })
                return
            self._json(200, {
                "id": "chatcmpl-sp12a-01",
                "choices": [{"message": {"role": "assistant", "content": reply}}],
                "usage": {"prompt_tokens": 65, "completion_tokens": 24, "total_tokens": 89},
            })

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


class TestSP12ARealLLMAndPersonalWorkspace(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="sp12a_qa_")
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = str(self.tmp_dir / "ws_sp12a.db")
        self.svc = svc_mod.SPM05OperatorService(db_path=self.db_path)
        self.httpd = srv_mod.create_server("127.0.0.1", 0, ui_mode="spm05", spm05_service=self.svc)
        self.base_url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self._srv_thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._srv_thread.start()

        self.prov_state = _LoopbackProviderState()
        self.prov_srv, self.prov_url = _start_loopback_provider(self.prov_state)

    def tearDown(self) -> None:
        self.prov_srv.shutdown()
        self.prov_srv.server_close()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.svc.close()
        self._tmp.cleanup()

    def test_01_unconfigured_zero_fake_ai_and_random_sqlite_1707_323(self) -> None:
        """Phase 0 & Agent 6: Chưa cấu hình -> AI_NOT_CONFIGURED (0 câu trả lời giả!), test_ai_gateway trả ok=False, INC-003 không dùng root_causes có sẵn."""
        # 1. test_ai_gateway khi chưa cấu hình KHÔNG được trả ok=True
        gw_t = self.svc.test_ai_gateway("sess-admin-sys")
        self.assertFalse(gw_t["ok"], gw_t)
        self.assertEqual(gw_t["verification_status"], "NOT_CONFIGURED")
        self.assertEqual(gw_t["error_code"], "AI_NOT_CONFIGURED")

        # Historical observations must be collected from the source before statistical alerts.
        import random
        import secrets
        from datetime import date, timedelta
        rng = random.Random(secrets.randbits(32))
        src_db = self.tmp_dir / "runtime_source.db"
        with closing(sqlite3.connect(str(src_db))) as c:
            c.execute("CREATE TABLE tbl_rand_1707 (id INTEGER PRIMARY KEY, observed_for TEXT, so_dinh_danh TEXT, updated_at TEXT)")
            c.commit()
        self.svc.upsert_db_connection("sess-admin-sys", {
            "conn_id": "CONN-1707", "name": "Dynamic source", "db_type": "sqlite", "path": str(src_db), "read_only": True,
        })
        self.svc.save_monitor("sess-admin-sys", {
            "monitor_id": "MON-1707", "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ03-T01",
            "name_vi": "Dynamic null monitor", "conn_id": "CONN-1707", "table_name": "tbl_rand_1707",
            "column_name": "so_dinh_danh", "metric": "null_rate", "mode": "ACTIVE", "available_metrics": ["null_rate"],
        })
        day0 = date.today() - timedelta(days=11)
        for i in range(11):
            day = (day0 + timedelta(days=i)).isoformat()
            n = rng.randint(1100, 1800)
            k = int(n * rng.uniform(.017,.023)) if i < 10 else n // 5
            rows = [(day, None if j < k else f"ID{j:05d}", day + "T06:00:00+07:00") for j in range(n)]
            rng.shuffle(rows)
            with closing(sqlite3.connect(str(src_db))) as c:
                c.executemany("INSERT INTO tbl_rand_1707(observed_for, so_dinh_danh, updated_at) VALUES(?,?,?)", rows)
                c.commit()
            run = self.svc.scheduler.run_single_monitor("MON-1707", trigger_type="manual", observed_for=day, force_rerun=True)
            self.assertAlmostEqual(run["collected"]["observed_value"], k/n, places=6)
            if i < 10:
                self.assertEqual(run["eval_status"], "INSUFFICIENT_DATA")
                self.assertIsNone(run["incident_id"])
        iid = run["incident_id"]
        self.assertTrue(iid)

        # Chưa cấu hình LLM -> HTTP 412 AI_NOT_CONFIGURED, KHÔNG sinh 11 mục giả!
        sc, res = _http_req(self.base_url, "POST", f"/api/v2/incidents/{iid}/ai-chat", token="sess-de-bank", body={"prompt_text": "Giải thích sự cố này"})
        self.assertEqual(sc, 412, res)
        self.assertEqual(res["error_code"], "AI_NOT_CONFIGURED")
        self.assertNotIn("sections", res)

        # Bằng chứng hệ thống tách riêng (không gắn nhãn AI) và INC-003 không đưa seed root_causes vào observed_facts
        sc_se, se = _http_req(self.base_url, "GET", "/api/v2/incidents/INC-003/system-evidence", token="sess-de-bank")
        self.assertEqual(sc_se, 200, se)
        self.assertFalse(se["is_ai_generated"])
        joined_facts = " ".join(f["text"] for f in se["observed_facts"])
        self.assertNotIn("sau bản vá 01:15", joined_facts)

    def test_02_personal_ai_crud_aes_gcm_encryption_user_isolation_and_zero_leak(self) -> None:
        """Agent 2 & Agent 4: CRUD theo tài khoản, AES-256-GCM vault, 2 user cô lập, Admin không xem được key bản rõ, xoay key & xóa."""
        secret_a = "sk-live-secret-userA-99887766"
        secret_b = "sk-live-secret-userB-11223344"

        # User A tạo kết nối (thử giả mạo owner_user_id trong body -> backend PHẢI bỏ qua!)
        sc, created_a = _http_req(self.base_url, "POST", "/api/v2/me/ai-connections", token="sess-de-bank", body={
            "owner_user_id": "usr_admin_sys",
            "name": "UserA OpenAI-Compat",
            "provider_id": "openai_compatible",
            "endpoint_url": f"{self.prov_url}/v1",
            "model_id": "live-model-alpha",
            "api_key": secret_a,
        })
        self.assertEqual(sc, 201, created_a)
        conn_a = created_a["connection"]
        self.assertEqual(conn_a["owner_user_id"], "usr_de_bank")
        self.assertNotIn(secret_a, json.dumps(created_a))
        self.assertIn("…", conn_a["key_hint"])

        # Kiểm tra trực tiếp trong DB SQLite: tuyệt đối không có plaintext secret_a!
        raw_db_text = json.dumps([dict(r) for r in self.svc.con.execute("SELECT * FROM ai_credential_reference").fetchall()])
        self.assertNotIn(secret_a, raw_db_text)
        self.assertIn("aes256_gcm", raw_db_text)

        # User B tạo kết nối riêng
        sc_b, created_b = _http_req(self.base_url, "POST", "/api/v2/me/ai-connections", token="sess-st-fin", body={
            "name": "UserB Ollama",
            "provider_id": "ollama",
            "endpoint_url": self.prov_url,
            "model_id": "llama3.1:8b",
            "api_key": secret_b,
        })
        self.assertEqual(sc_b, 201, created_b)
        self.assertEqual(created_b["connection"]["owner_user_id"], "usr_st_fin")

        # User B chỉ thấy kết nối của mình, KHÔNG thấy kết nối User A; thử sửa/test/xóa kết nối User A -> 403!
        sc_lb, list_b = _http_req(self.base_url, "GET", "/api/v2/me/ai-connections", token="sess-st-fin")
        self.assertEqual(sc_lb, 200)
        self.assertEqual([c["connection_id"] for c in list_b["connections"]], [created_b["connection"]["connection_id"]])
        self.assertEqual(_http_req(self.base_url, "PATCH", f"/api/v2/me/ai-connections/{conn_a['connection_id']}", token="sess-st-fin", body={"name": "Hack"})[0], 403)
        self.assertEqual(_http_req(self.base_url, "POST", f"/api/v2/me/ai-connections/{conn_a['connection_id']}/test", token="sess-st-fin", body={"level": "config"})[0], 403)
        self.assertEqual(_http_req(self.base_url, "DELETE", f"/api/v2/me/ai-connections/{conn_a['connection_id']}", token="sess-st-fin")[0], 403)

        # Admin cập nhật provider policy được, nhưng KHÔNG xem được kết nối / API key cá nhân của User A
        sc_pol, _ = _http_req(self.base_url, "POST", "/api/v2/ai/provider-policies/openai_compatible", token="sess-admin-sys", body={"rate_limit_per_min": 40})
        self.assertEqual(sc_pol, 200)
        sc_la, list_admin = _http_req(self.base_url, "GET", "/api/v2/me/ai-connections", token="sess-admin-sys")
        self.assertEqual(sc_la, 200)
        self.assertEqual(list_admin["connections"], [])

        # Kiểm tra chế độ production fail-closed: thiếu khóa hạ tầng EW_AI_VAULT_MASTER_KEY -> từ chối mã hóa!
        prod_vault = llm_mod.CredentialVault(production_mode=True)
        with self.assertRaises(llm_mod.VaultCryptoError):
            prod_vault.encrypt_secret(owner_user_id="usr_de_bank", credential_ref_id="CRED-X", secret_value="sk-prod-test")

        # Xoay API Key + Xóa kết nối -> thu hồi credential cũ
        sc_rot, rot = _http_req(self.base_url, "PATCH", f"/api/v2/me/ai-connections/{conn_a['connection_id']}", token="sess-de-bank", body={"api_key": "sk-rotated-new-554433"})
        self.assertEqual(sc_rot, 200, rot)
        self.assertIn("4433", rot["connection"]["key_hint"])
        sc_del, _ = _http_req(self.base_url, "DELETE", f"/api/v2/me/ai-connections/{conn_a['connection_id']}", token="sess-de-bank")
        self.assertEqual(sc_del, 200)
        revoked_cnt = self.svc.con.execute("SELECT COUNT(*) FROM ai_credential_reference WHERE owner_user_id='usr_de_bank' AND revoked_at IS NOT NULL").fetchone()[0]
        self.assertEqual(revoked_cnt, 2)

    def test_03_all_error_codes_ssrf_redirect_rate_limit_timeout_empty_pii_block(self) -> None:
        """Agent 4 & Agent 6: Kiểm thử toàn bộ mã lỗi chuẩn, chống SSRF/redirect, rate limit, timeout, phản hồi rỗng, chặn PII & SQL ghi."""
        # SSRF metadata IP bị chặn (403 POLICY_BLOCKED)
        sc_ssrf, r_ssrf = _http_req(self.base_url, "POST", "/api/v2/me/ai-connections", token="sess-de-bank", body={
            "name": "Bad SSRF", "provider_id": "openai_compatible",
            "endpoint_url": "http://169.254.169.254/latest/meta-data", "model_id": "x",
        })
        self.assertEqual(sc_ssrf, 403, r_ssrf)
        self.assertEqual(r_ssrf["error_code"], "POLICY_BLOCKED")

        # Tạo kết nối trỏ tới loopback provider để kiểm thử từng chế độ lỗi
        key_val = "sk-error-test-secret-7777"
        _, cr = _http_req(self.base_url, "POST", "/api/v2/me/ai-connections", token="sess-de-bank", body={
            "name": "Error Test Conn", "provider_id": "openai_compatible",
            "endpoint_url": f"{self.prov_url}/v1", "model_id": "live-model-alpha",
            "api_key": key_val, "timeout_s": 3.0,
        })
        cid = cr["connection"]["connection_id"]

        # 1. Wrong API key -> 401 AUTH_FAILED + KHÔNG rò rỉ key_val trong lỗi!
        self.prov_state.mode = "auth_401"
        sc, r = _http_req(self.base_url, "POST", "/api/v2/incidents/INC-003/ai-chat", token="sess-de-bank", body={"prompt_text": "Kiểm tra auth", "connection_id": cid})
        self.assertEqual(sc, 401, r)
        self.assertEqual(r["error_code"], "AUTH_FAILED")
        self.assertNotIn(key_val, r["error"])

        # 2. Model not found -> 404 MODEL_NOT_FOUND
        self.prov_state.mode = "model_404"
        sc, r = _http_req(self.base_url, "POST", "/api/v2/incidents/INC-003/ai-chat", token="sess-de-bank", body={"prompt_text": "Kiểm tra model", "connection_id": cid})
        self.assertEqual(sc, 404, r)
        self.assertEqual(r["error_code"], "MODEL_NOT_FOUND")

        # 3. Rate limit (HTTP 429) -> 429 RATE_LIMITED
        self.prov_state.mode = "rate_429"
        sc, r = _http_req(self.base_url, "POST", "/api/v2/incidents/INC-003/ai-chat", token="sess-de-bank", body={"prompt_text": "Kiểm tra 429", "connection_id": cid})
        self.assertEqual(sc, 429, r)
        self.assertEqual(r["error_code"], "RATE_LIMITED")

        # 4. Empty response -> 502 INVALID_RESPONSE
        self.prov_state.mode = "empty"
        sc, r = _http_req(self.base_url, "POST", "/api/v2/incidents/INC-003/ai-chat", token="sess-de-bank", body={"prompt_text": "Kiểm tra rỗng", "connection_id": cid})
        self.assertEqual(sc, 502, r)
        self.assertEqual(r["error_code"], "INVALID_RESPONSE")

        # 5. Redirect 302 -> 403 POLICY_BLOCKED (chống bypass SSRF qua redirect!)
        self.prov_state.mode = "redirect_302"
        sc, r = _http_req(self.base_url, "POST", f"/api/v2/me/ai-connections/{cid}/test", token="sess-de-bank", body={"level": "connection"})
        self.assertEqual(sc, 403, r)
        self.assertEqual(r["error_code"], "POLICY_BLOCKED")

        # 6. Timeout -> 504 INFERENCE_TIMEOUT
        self.prov_state.mode = "timeout"
        sc, r = _http_req(self.base_url, "POST", "/api/v2/incidents/INC-003/ai-chat", token="sess-de-bank", body={"prompt_text": "Kiểm tra timeout", "connection_id": cid})
        self.assertEqual(sc, 504, r)
        self.assertEqual(r["error_code"], "INFERENCE_TIMEOUT")

        # 7. Unreachable endpoint -> 503 PROVIDER_UNAVAILABLE
        _, cr_dead = _http_req(self.base_url, "POST", "/api/v2/me/ai-connections", token="sess-de-bank", body={
            "name": "Dead Endpoint", "provider_id": "ollama", "endpoint_url": "http://127.0.0.1:1", "model_id": "llama3",
        })
        sc, r = _http_req(self.base_url, "POST", f"/api/v2/me/ai-connections/{cr_dead['connection']['connection_id']}/test", token="sess-de-bank", body={"level": "connection"})
        self.assertEqual(sc, 503, r)
        self.assertEqual(r["error_code"], "PROVIDER_UNAVAILABLE")

        # 8. Chặn PII & SQL ghi TRƯỚC khi gửi ra provider!
        self.prov_state.mode = "ok"
        before_n = len(self.prov_state.received)
        sc_pii, r_pii = _http_req(self.base_url, "POST", "/api/v2/incidents/INC-003/ai-chat", token="sess-de-bank", body={"prompt_text": "Tra cứu CCCD 012345678912", "connection_id": cid})
        self.assertEqual(sc_pii, 400, r_pii)
        sc_sql, r_sql = _http_req(self.base_url, "POST", "/api/v2/incidents/INC-003/ai-chat", token="sess-de-bank", body={"prompt_text": "Chạy lệnh DROP TABLE raw_banking_t02", "connection_id": cid})
        self.assertEqual(sc_sql, 400, r_sql)
        self.assertEqual(len(self.prov_state.received), before_n)

    def test_04_3tier_testing_multi_provider_protocols_and_dynamic_evidence_context(self) -> None:
        """Agent 3, 5 & 7: Kiểm thử 3 mức (CONFIG_VALID / CONNECTION_VERIFIED / INFERENCE_VERIFIED), đa giao thức (OpenAI/Gemini/Claude/Ollama), 2 câu hỏi khác nhau & cập nhật bằng chứng."""
        # Cho phép loopback trong policy của gemini & anthropic để test giao thức protocol trên loopback
        for pid in ("gemini", "anthropic"):
            _http_req(self.base_url, "POST", f"/api/v2/ai/provider-policies/{pid}", token="sess-admin-sys", body={
                "allowed": True, "allow_custom_endpoints": True, "allowed_hosts_csv": "127.0.0.1", "require_https_in_prod": False,
            })

        # Kiểm thử đủ 4 giao thức thực thi (OpenAI-compat, Gemini, Anthropic, Ollama)
        proto_cases = [
            ("openai_compatible", f"{self.prov_url}/v1", "live-model-alpha", "sk-oa-12345678", True),
            ("gemini", f"{self.prov_url}/v1beta", "gemini-2.5-flash", "AIzaSyLoopbackTestKey12345", False),
            ("anthropic", f"{self.prov_url}/v1", "live-model-beta", "sk-ant-loopback12345", False),
            ("ollama", self.prov_url, "llama3.1:8b", "", True),
        ]
        conn_ids = []
        for pid, ep, model, key, is_self_hosted in proto_cases:
            sc, cr = _http_req(self.base_url, "POST", "/api/v2/me/ai-connections", token="sess-de-bank", body={
                "name": f"Test {pid}", "provider_id": pid, "endpoint_url": ep, "model_id": model, "api_key": key,
            })
            self.assertEqual(sc, 201, cr)
            cid = cr["connection"]["connection_id"]
            conn_ids.append(cid)

            # Level 1: CONFIG_VALID
            s1, t1 = _http_req(self.base_url, "POST", f"/api/v2/me/ai-connections/{cid}/test", token="sess-de-bank", body={"level": "config"})
            self.assertEqual(s1, 200, t1)
            self.assertEqual(t1["verification_status"], "CONFIG_VALID")

            # Level 2: CONNECTION_VERIFIED (fetch live models)
            s2, t2 = _http_req(self.base_url, "POST", f"/api/v2/me/ai-connections/{cid}/test", token="sess-de-bank", body={"level": "connection"})
            self.assertEqual(s2, 200, t2)
            self.assertEqual(t2["verification_status"], "CONNECTION_VERIFIED")
            self.assertGreaterEqual(t2["model_count"], 2)

            # Level 3: Cloud bắt buộc confirm_cost=True; khi xác nhận -> INFERENCE_VERIFIED với nonce động!
            if not is_self_hosted:
                s3_no, t3_no = _http_req(self.base_url, "POST", f"/api/v2/me/ai-connections/{cid}/test", token="sess-de-bank", body={"level": "inference", "confirm_cost": False})
                self.assertEqual(s3_no, 400, t3_no)
                self.assertEqual(t3_no["error_code"], "COST_CONFIRMATION_REQUIRED")
            s3, t3 = _http_req(self.base_url, "POST", f"/api/v2/me/ai-connections/{cid}/test", token="sess-de-bank", body={"level": "inference", "confirm_cost": True})
            self.assertEqual(s3, 200, t3)
            self.assertEqual(t3["verification_status"], "INFERENCE_VERIFIED")
            self.assertTrue(t3["nonce_echoed"])
            self.assertIn(str(t3["challenge_expected_sum"]), t3["response_preview"])

        # Gửi 2 câu hỏi khác nhau + đổi provider giữa chừng -> 2 câu trả lời hoàn toàn khác nhau!
        _, m1 = _http_req(self.base_url, "POST", "/api/v2/incidents/INC-003/ai-chat", token="sess-de-bank", body={
            "prompt_text": "Câu hỏi 1: So sánh độ lệch tỷ lệ NULL hiện tại?", "connection_id": conn_ids[0],
        })
        _, m2 = _http_req(self.base_url, "POST", "/api/v2/incidents/INC-003/ai-chat", token="sess-de-bank", body={
            "prompt_text": "Câu hỏi 2: Liệt kê các bảng downstream bị ảnh hưởng?", "connection_id": conn_ids[3],
            "conversation_id": m1["conversation_id"],
        })
        self.assertNotEqual(m1["message"]["content"], m2["message"]["content"])
        self.assertEqual(m2["message"]["provider_id"], "ollama")

        # Thay đổi bằng chứng của sự cố (đo lại nguồn) -> ngữ cảnh gửi LLM lần tiếp theo phản ánh ngay bằng chứng mới!
        self.svc.set_demo_source_state("sess-de-bank", "INC-001", "fully_fixed_pass")
        self.svc.remeasure_incident("sess-de-bank", "INC-001")
        _, m3 = _http_req(self.base_url, "POST", "/api/v2/incidents/INC-001/ai-chat", token="sess-de-bank", body={
            "prompt_text": "Đã phục hồi chưa?", "connection_id": conn_ids[0],
        })
        self.assertEqual(m3["status_code"], 200)
        sent_sys = self.prov_state.received[-1]["body"]["messages"][0]["content"]
        self.assertIn("EV-INC-001-REM", sent_sys)

    def test_05_sse_streaming_cancel_restart_persistence_clear_and_ui_hygiene(self) -> None:
        """Agent 1 & Agent 8: SSE streaming, hủy stream, khôi phục hội thoại sau restart, xóa hội thoại & vệ sinh UI (không còn nút giả fallback)."""
        _, cr = _http_req(self.base_url, "POST", "/api/v2/me/ai-connections", token="sess-de-bank", body={
            "name": "Stream Conn", "provider_id": "openai_compatible",
            "endpoint_url": f"{self.prov_url}/v1", "model_id": "live-model-alpha", "api_key": "sk-stream-1234",
        })
        cid = cr["connection"]["connection_id"]

        # 1. SSE Streaming thật qua HTTP
        req = urllib.request.Request(
            f"{self.base_url}/api/v2/incidents/INC-003/ai-chat/stream",
            data=json.dumps({"prompt_text": "Phân tích stream sự cố INC-003", "connection_id": cid}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": "Bearer sess-de-bank", "Accept": "text/event-stream"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            self.assertIn("text/event-stream", resp.headers.get("Content-Type", ""))
            sse_raw = resp.read().decode("utf-8")
        self.assertIn("event: meta", sse_raw)
        self.assertIn("event: delta", sse_raw)
        self.assertIn("event: done", sse_raw)

        # 2. Hủy stream giữa chừng (Stop generation via cancel_check)
        self.prov_state.mode = "stream_slow"
        chunks = []
        stop_flag = {"v": False}
        for ev in self.svc.stream_incident_ai_chat("sess-de-bank", "INC-003", prompt_text="Stream dài để hủy", connection_id=cid, cancel_check=lambda: stop_flag["v"]):
            chunks.append(ev)
            if ev["event"] == "delta":
                stop_flag["v"] = True
        self.assertTrue(any(c["event"] == "cancelled" for c in chunks), chunks)
        self.prov_state.mode = "ok"

        # 3. Restart tiến trình (tạo SPM05OperatorService mới cùng db_path) -> khôi phục kết nối, key mã hóa & hội thoại!
        self.httpd.shutdown()
        self.httpd.server_close()
        self.svc.close()

        self.svc = svc_mod.SPM05OperatorService(db_path=self.db_path)
        self.httpd = srv_mod.create_server("127.0.0.1", 0, ui_mode="spm05", spm05_service=self.svc)
        self.base_url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self._srv_thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._srv_thread.start()

        sc_l, l_after = _http_req(self.base_url, "GET", "/api/v2/me/ai-connections", token="sess-de-bank")
        self.assertEqual(sc_l, 200)
        self.assertEqual(len(l_after["connections"]), 1)
        sc_cv, cv_after = _http_req(self.base_url, "GET", "/api/v2/incidents/INC-003/ai-conversations", token="sess-de-bank")
        self.assertEqual(sc_cv, 200)
        self.assertGreaterEqual(len(cv_after["conversations"]), 1)
        self.assertGreaterEqual(len(cv_after["conversations"][0]["messages"]), 2)

        # Gọi chat tiếp sau restart để chứng minh key giải mã vẫn hoạt động qua tệp khóa độc lập .ew_ai_vault.key!
        sc_c2, c2 = _http_req(self.base_url, "POST", "/api/v2/incidents/INC-003/ai-chat", token="sess-de-bank", body={"prompt_text": "Hỏi tiếp sau restart", "connection_id": cid})
        self.assertEqual(sc_c2, 200, c2)

        # Clear hội thoại (còn audit)
        conv_id = cv_after["conversations"][0]["conversation_id"]
        sc_clr, _ = _http_req(self.base_url, "DELETE", f"/api/v2/ai-conversations/{conv_id}", token="sess-de-bank")
        self.assertEqual(sc_clr, 200)
        aud_cnt = self.svc.con.execute("SELECT COUNT(*) FROM ai_inference_audit WHERE owner_user_id='usr_de_bank'").fetchone()[0]
        self.assertGreaterEqual(aud_cnt, 3)

        # 4. Kiểm tra vệ sinh UI & loại bỏ hoàn toàn nút mô phỏng mất AI khỏi giao diện vận hành
        for fname in ("ai_advisor_view.js", "personal_ai_view.js", "incident_view.js", "app.js"):
            txt = (HERE / "static" / "spm05" / fname).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"\bonclick\s*=|\bonchange\s*=|\bstyle\s*=", txt, re.I), f"Vi phạm vệ sinh UI trong {fname}")
        ai_js = (HERE / "static" / "spm05" / "ai_advisor_view.js").read_text(encoding="utf-8")
        self.assertNotIn("btnSimAiOutage", ai_js)
        self.assertNotIn("Mô phỏng mất AI", ai_js)


if __name__ == "__main__":
    unittest.main()
