"""SP-12A (Agents 2, 5, 6 & 7): Dịch vụ Kết nối AI Cá nhân, Xây dựng Ngữ cảnh Điều tra Thật,
Loại bỏ Hoàn toàn Câu trả lời AI Giả (Zero Fake Fallback), Kiểm thử Kết nối 3 Mức Thật &
Hội thoại Điều tra Lưu Bền vững (Streaming + Cancellation).

Nguyên tắc bắt buộc:
- Quyền sở hữu kết nối AI gắn tuyệt đối theo `user_id` từ session backend (không nhận từ client body).
- KHÔNG bao giờ sinh câu trả lời 11 phần cố định hay tự chuyển fallback khi chưa cấu hình hoặc lỗi provider.
- KHÔNG đưa `root_causes` khai báo sẵn của fixture vào ngữ cảnh như nguyên nhân đã xác minh.
- Dữ liệu thống kê của engine được tách riêng tại `get_system_evidence()` ("Bằng chứng hệ thống").
- Kiểm thử kết nối tách 3 mức: `CONFIG_VALID`, `CONNECTION_VERIFIED`, `INFERENCE_VERIFIED` (sinh prompt động tại thời điểm chạy).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import secrets
import sys
import uuid
from typing import Any, Callable, Iterator

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import engine as dq_engine
import om_ai_advisor as ai_adv
import sp06_ai_gateway as gw_mod
import sp12a_llm_vault_and_providers as llm_mod

TZ_VN = timezone(timedelta(hours=7))


def _now_iso() -> str:
    return datetime.now(TZ_VN).isoformat(timespec="seconds")


EVIDENCE_ID_RE = re.compile(r"\bEV-[A-Za-z0-9_-]{3,40}\b")


class PersonalAIService:
    """Quản lý kết nối AI cá nhân, chính sách provider của Admin, ngữ cảnh thật, kiểm thử 3 mức và hội thoại AI."""

    def __init__(self, parent_service: Any, *, state_dir: str | Path | None = None, production_mode: bool = False, allow_ephemeral_key_in_prod: bool = False) -> None:
        self.svc = parent_service
        self.con = parent_service.con
        self._lock = parent_service._lock
        self.production_mode = bool(production_mode)
        self.vault = llm_mod.CredentialVault(state_dir=state_dir, production_mode=self.production_mode, allow_ephemeral_key_in_prod=allow_ephemeral_key_in_prod)
        self.rate_limiter = llm_mod.SlidingWindowRateLimiter()
        with self._lock:
            self._init_schema_and_policies()

    def _init_schema_and_policies(self) -> None:
        if getattr(self.svc, "store", None) is not None:
            self.svc.store.execute_ddl(llm_mod.SP12A_SCHEMA_SQL)
        elif hasattr(self.con, "execute_ddl"):
            self.con.execute_ddl(llm_mod.SP12A_SCHEMA_SQL)
        else:
            self.con.executescript(llm_mod.SP12A_SCHEMA_SQL)

        now = _now_iso()
        for pid, spec in llm_mod.PROVIDER_REGISTRY.items():
            exists = self.con.execute("SELECT 1 FROM ai_provider_policy WHERE provider_id=?", (pid,)).fetchone()
            if not exists:
                self.con.execute(
                    "INSERT INTO ai_provider_policy(provider_id, allowed, allow_custom_endpoints, allowed_hosts_csv, "
                    "max_request_bytes, max_timeout_s, rate_limit_per_min, require_https_in_prod, updated_by, updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        pid,
                        1 if spec["status"] == "SUPPORTED" else 0,
                        1 if spec.get("allow_custom_endpoint_default") else 0,
                        ",".join(spec.get("default_allowed_hosts") or []),
                        131072,
                        90.0,
                        30,
                        0 if spec.get("is_self_hosted") else 1,
                        "system_init",
                        now,
                    ),
                )
        self.con.commit()

    def _auth_user(self, session_id: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        auth = self.svc.iam.authorize(session_id, "view_workspace")
        if not auth["allowed"]:
            return None, {"status_code": auth["status_code"], "error": auth["reason"]}
        return auth["user"], None

    def _get_policy(self, provider_id: str) -> dict[str, Any]:
        r = self.con.execute("SELECT * FROM ai_provider_policy WHERE provider_id=?", (provider_id,)).fetchone()
        if not r:
            return {
                "provider_id": provider_id,
                "allowed": False,
                "allow_custom_endpoints": False,
                "allowed_hosts_csv": "",
                "max_request_bytes": 131072,
                "max_timeout_s": 90.0,
                "rate_limit_per_min": 30,
                "require_https_in_prod": True,
            }
        d = dict(r)
        d["allowed"] = bool(d["allowed"])
        d["allow_custom_endpoints"] = bool(d["allow_custom_endpoints"])
        d["require_https_in_prod"] = bool(d["require_https_in_prod"])
        return d

    def _conn_row_to_public(self, row: Any) -> dict[str, Any]:
        """Chuyển bản ghi kết nối sang JSON công khai — TUYỆT ĐỐI KHÔNG BAO GIỜ chứa API Key bản rõ!"""
        d = dict(row)
        hint = "(chưa cấu hình key)"
        crypto_backend = self.vault.backend_name
        if d.get("credential_ref_id"):
            cr = self.con.execute(
                "SELECT key_hint, crypto_backend, rotated_at FROM ai_credential_reference WHERE credential_ref_id=?",
                (d["credential_ref_id"],),
            ).fetchone()
            if cr:
                hint = str(cr["key_hint"])
                crypto_backend = str(cr["crypto_backend"])
        spec = llm_mod.PROVIDER_REGISTRY.get(d["provider_id"]) or {}
        return {
            "connection_id": d["connection_id"],
            "owner_user_id": d["owner_user_id"],
            "name": d["name"],
            "provider_id": d["provider_id"],
            "provider_name": spec.get("display_name", d["provider_id"]),
            "provider_category": spec.get("category", "cloud"),
            "is_self_hosted": bool(spec.get("is_self_hosted", False)),
            "self_hosted_note_vi": spec.get("self_hosted_note_vi", ""),
            "cost_notice_vi": spec.get("cost_notice_vi", ""),
            "endpoint_url": d["endpoint_url"],
            "model_id": d["model_id"],
            "has_api_key": bool(d.get("credential_ref_id")),
            "key_hint": hint,
            "crypto_backend": crypto_backend,
            "temperature": float(d["temperature"]),
            "max_tokens": int(d["max_tokens"]),
            "timeout_s": float(d["timeout_s"]),
            "streaming": bool(d["streaming"]),
            "is_default": bool(d["is_default"]),
            "enabled": bool(d["enabled"]),
            "config_status": d["config_status"],
            "connection_status": d["connection_status"],
            "inference_status": d["inference_status"],
            "discovered_models": json.loads(d.get("discovered_models_json") or "[]"),
            "last_verified_at": d["last_verified_at"],
            "last_latency_ms": d["last_latency_ms"],
            "last_error_clean": d["last_error_clean"],
            "last_request_id": d["last_request_id"],
            "last_usage": json.loads(d["last_usage_json"]) if d.get("last_usage_json") else None,
            "created_at": d["created_at"],
            "updated_at": d["updated_at"],
        }

    def _decrypt_connection_key(self, row: dict[str, Any], owner_user_id: str) -> str:
        cref_id = row.get("credential_ref_id")
        if not cref_id:
            return ""
        cr = self.con.execute(
            "SELECT * FROM ai_credential_reference WHERE credential_ref_id=? AND owner_user_id=?",
            (cref_id, owner_user_id),
        ).fetchone()
        if not cr:
            raise llm_mod.LLMProviderError("AUTH_FAILED", "Không tìm thấy credential được mã hóa của tài khoản hiện tại", http_status=401)
        try:
            return self.vault.decrypt_secret(dict(cr), expected_owner_user_id=owner_user_id)
        except llm_mod.VaultCryptoError as exc:
            raise llm_mod.LLMProviderError("AUTH_FAILED", f"Không thể giải mã API Key từ kho bảo mật: {exc}", http_status=500) from exc

    def _audit_ai(
        self,
        *,
        owner_user_id: str,
        actor_role: str,
        incident_id: str | None,
        domain: str | None,
        connection_id: str | None,
        provider_id: str | None,
        model_id: str | None,
        action: str,
        outcome: str,
        error_code: str | None = None,
        latency_ms: float | None = None,
        usage: dict[str, Any] | None = None,
        request_id: str | None = None,
        payload_hash: str | None = None,
    ) -> None:
        u = usage or {}
        self.con.execute(
            "INSERT INTO ai_inference_audit(owner_user_id, actor_role, incident_id, domain, connection_id, provider_id, "
            "model_id, action, outcome, error_code, latency_ms, prompt_tokens, completion_tokens, request_id, payload_sha256, recorded_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                owner_user_id, actor_role, incident_id, domain, connection_id, provider_id, model_id,
                action, outcome, error_code, latency_ms,
                u.get("prompt_tokens"), u.get("completion_tokens"), request_id, payload_hash, _now_iso(),
            ),
        )

    # ==========================================================================
    # AGENT 2 & 3: PROVIDER CATALOG + ADMIN POLICY + PERSONAL CONNECTION CRUD
    # ==========================================================================
    def get_providers_and_policies(self, session_id: str) -> dict[str, Any]:
        user, err = self._auth_user(session_id)
        if err:
            return err
        with self._lock:
            providers = []
            for spec in llm_mod.list_providers():
                pol = self._get_policy(spec["provider_id"])
                providers.append({**spec, "policy": pol})
            return {
                "status_code": 200,
                "providers": providers,
                "crypto_backend": self.vault.backend_name,
                "can_manage_policy": "manage_governance" in (user["permissions"] if user else []),
            }

    def update_provider_policy(self, session_id: str, provider_id: str, body: dict[str, Any]) -> dict[str, Any]:
        auth = self.svc.iam.authorize(session_id, "manage_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        if provider_id not in llm_mod.PROVIDER_REGISTRY:
            return {"status_code": 404, "error": f"Không tìm thấy nhà cung cấp '{provider_id}'"}
        with self._lock:
            cur = self._get_policy(provider_id)
            allowed = 1 if bool(body.get("allowed", cur["allowed"])) else 0
            allow_custom = 1 if bool(body.get("allow_custom_endpoints", cur["allow_custom_endpoints"])) else 0
            hosts_csv = str(body.get("allowed_hosts_csv", cur["allowed_hosts_csv"]) or "").strip()
            max_bytes = max(4096, min(1048576, int(body.get("max_request_bytes", cur["max_request_bytes"]))))
            max_to = max(5.0, min(300.0, float(body.get("max_timeout_s", cur["max_timeout_s"]))))
            rl = max(1, min(600, int(body.get("rate_limit_per_min", cur["rate_limit_per_min"]))))
            req_https = 1 if bool(body.get("require_https_in_prod", cur["require_https_in_prod"])) else 0
            now = _now_iso()
            self.con.execute(
                "UPDATE ai_provider_policy SET allowed=?, allow_custom_endpoints=?, allowed_hosts_csv=?, "
                "max_request_bytes=?, max_timeout_s=?, rate_limit_per_min=?, require_https_in_prod=?, updated_by=?, updated_at=? "
                "WHERE provider_id=?",
                (allowed, allow_custom, hosts_csv, max_bytes, max_to, rl, req_https, auth["user"]["user_id"], now, provider_id),
            )
            self._audit_ai(
                owner_user_id=auth["user"]["user_id"], actor_role=auth["user"]["role"],
                incident_id=None, domain=None, connection_id=None, provider_id=provider_id, model_id=None,
                action="update_provider_policy", outcome="OK",
            )
            self.con.commit()
            return {"status_code": 200, "policy": self._get_policy(provider_id)}

    def list_my_connections(self, session_id: str) -> dict[str, Any]:
        user, err = self._auth_user(session_id)
        if err:
            return err
        assert user is not None
        with self._lock:
            rows = self.con.execute(
                "SELECT * FROM ai_user_connection WHERE owner_user_id=? ORDER BY is_default DESC, updated_at DESC",
                (user["user_id"],),
            ).fetchall()
            conns = [self._conn_row_to_public(r) for r in rows]
            return {
                "status_code": 200,
                "owner_user_id": user["user_id"],
                "connections": conns,
                "crypto_backend": self.vault.backend_name,
                "has_active_connection": any(c["enabled"] for c in conns),
            }

    def create_my_connection(self, session_id: str, body: dict[str, Any]) -> dict[str, Any]:
        user, err = self._auth_user(session_id)
        if err:
            return err
        assert user is not None
        owner_id = user["user_id"]  # KHÔNG BAO GIỜ lấy owner_user_id từ body client!

        provider_id = str(body.get("provider_id") or "").strip().lower()
        spec = llm_mod.PROVIDER_REGISTRY.get(provider_id)
        if not spec:
            return {"status_code": 400, "error": f"Nhà cung cấp không hợp lệ: '{provider_id}'"}
        if spec["status"] != "SUPPORTED":
            return {"status_code": 400, "error": f"Nhà cung cấp '{spec['display_name']}' đang ở trạng thái khung mở rộng ({spec['status']})."}

        name = str(body.get("name") or "").strip()
        if not name or len(name) > 120:
            return {"status_code": 400, "error": "Tên kết nối AI phải có từ 1 đến 120 ký tự"}

        endpoint = str(body.get("endpoint_url") or spec.get("default_endpoint") or "").strip()
        model_id = str(body.get("model_id") or "").strip()
        api_key = str(body.get("api_key") or "").strip()
        temperature = float(body.get("temperature", 0.2))
        max_tokens = int(body.get("max_tokens", 1200))
        timeout_s = float(body.get("timeout_s", spec.get("default_timeout_s", 30.0)))
        streaming = 1 if bool(body.get("streaming", True)) else 0
        is_default = 1 if bool(body.get("is_default", False)) else 0

        if not (0.0 <= temperature <= 2.0):
            return {"status_code": 400, "error": "Temperature phải nằm trong khoảng 0.0 đến 2.0"}
        if not (32 <= max_tokens <= 32768):
            return {"status_code": 400, "error": "Max tokens phải nằm trong khoảng 32 đến 32768"}
        if not (3.0 <= timeout_s <= 180.0):
            return {"status_code": 400, "error": "Timeout phải nằm trong khoảng 3 đến 180 giây"}

        with self._lock:
            pol = self._get_policy(provider_id)
            try:
                clean_endpoint = llm_mod.validate_provider_endpoint(
                    endpoint, provider_id=provider_id, policy=pol, production_mode=self.production_mode
                )
            except llm_mod.LLMProviderError as exc:
                return {"status_code": exc.http_status, "error_code": exc.error_code, "error": exc.message}

            if spec["requires_api_key"] and not api_key:
                return {"status_code": 400, "error_code": "AUTH_FAILED", "error": f"Nhà cung cấp '{spec['display_name']}' bắt buộc nhập API Key"}

            now = _now_iso()
            conn_id = f"AIC-{uuid.uuid4().hex[:8].upper()}"
            cref_id: str | None = None
            if api_key:
                cref_id = f"CRED-{uuid.uuid4().hex[:10].upper()}"
                enc = self.vault.encrypt_secret(owner_user_id=owner_id, credential_ref_id=cref_id, secret_value=api_key)
                self.con.execute(
                    "INSERT INTO ai_credential_reference(credential_ref_id, owner_user_id, key_hint, crypto_backend, "
                    "key_version, nonce_b64, ciphertext_b64, tag_b64, aad_hash, created_at, rotated_at, revoked_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        cref_id, owner_id, enc["key_hint"], enc["crypto_backend"], enc["key_version"],
                        enc["nonce_b64"], enc["ciphertext_b64"], enc["tag_b64"], enc["aad_hash"], now, None, None,
                    ),
                )

            # Nếu user chưa có kết nối nào thì tự đánh dấu default
            existing_cnt = self.con.execute("SELECT COUNT(*) FROM ai_user_connection WHERE owner_user_id=?", (owner_id,)).fetchone()[0]
            if existing_cnt == 0:
                is_default = 1
            if is_default:
                self.con.execute("UPDATE ai_user_connection SET is_default=0 WHERE owner_user_id=?", (owner_id,))

            cfg_status = "CONFIG_VALID" if (clean_endpoint and (not spec["requires_api_key"] or bool(cref_id))) else "NOT_CONFIGURED"
            self.con.execute(
                "INSERT INTO ai_user_connection(connection_id, owner_user_id, name, provider_id, endpoint_url, model_id, "
                "credential_ref_id, temperature, max_tokens, timeout_s, streaming, is_default, enabled, config_status, "
                "connection_status, inference_status, discovered_models_json, created_at, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    conn_id, owner_id, name, provider_id, clean_endpoint, model_id, cref_id,
                    temperature, max_tokens, timeout_s, streaming, is_default, 1,
                    cfg_status, "UNVERIFIED", "UNVERIFIED", "[]", now, now,
                ),
            )
            self._audit_ai(
                owner_user_id=owner_id, actor_role=user["role"], incident_id=None, domain=None,
                connection_id=conn_id, provider_id=provider_id, model_id=model_id,
                action="create_connection", outcome="OK",
            )
            self.con.commit()
            row = self.con.execute("SELECT * FROM ai_user_connection WHERE connection_id=?", (conn_id,)).fetchone()
            return {"status_code": 201, "connection": self._conn_row_to_public(row)}

    def update_my_connection(self, session_id: str, connection_id: str, body: dict[str, Any]) -> dict[str, Any]:
        user, err = self._auth_user(session_id)
        if err:
            return err
        assert user is not None
        owner_id = user["user_id"]

        with self._lock:
            row = self.con.execute("SELECT * FROM ai_user_connection WHERE connection_id=?", (connection_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy kết nối AI '{connection_id}'"}
            if str(row["owner_user_id"]) != owner_id:
                return {"status_code": 403, "error": "Không được phép xem hoặc sửa kết nối AI của người dùng khác"}

            cur = dict(row)
            provider_id = str(body.get("provider_id") or cur["provider_id"]).strip().lower()
            spec = llm_mod.PROVIDER_REGISTRY.get(provider_id)
            if not spec or spec["status"] != "SUPPORTED":
                return {"status_code": 400, "error": f"Nhà cung cấp không hợp lệ: '{provider_id}'"}

            name = str(body.get("name") if body.get("name") is not None else cur["name"]).strip()
            endpoint = str(body.get("endpoint_url") if body.get("endpoint_url") is not None else cur["endpoint_url"]).strip()
            model_id = str(body.get("model_id") if body.get("model_id") is not None else cur["model_id"]).strip()
            temperature = float(body.get("temperature", cur["temperature"]))
            max_tokens = int(body.get("max_tokens", cur["max_tokens"]))
            timeout_s = float(body.get("timeout_s", cur["timeout_s"]))
            streaming = 1 if bool(body.get("streaming", bool(cur["streaming"]))) else 0
            enabled = 1 if bool(body.get("enabled", bool(cur["enabled"]))) else 0
            is_default = 1 if bool(body.get("is_default", bool(cur["is_default"]))) else 0

            if not (0.0 <= temperature <= 2.0) or not (32 <= max_tokens <= 32768) or not (3.0 <= timeout_s <= 180.0):
                return {"status_code": 400, "error": "Tham số temperature / max_tokens / timeout_s vượt ngoài khoảng hợp lệ"}

            pol = self._get_policy(provider_id)
            try:
                clean_endpoint = llm_mod.validate_provider_endpoint(
                    endpoint, provider_id=provider_id, policy=pol, production_mode=self.production_mode
                )
            except llm_mod.LLMProviderError as exc:
                return {"status_code": exc.http_status, "error_code": exc.error_code, "error": exc.message}

            now = _now_iso()
            cref_id = cur["credential_ref_id"]
            new_api_key = str(body.get("api_key") or "").strip()
            key_changed = False
            if new_api_key:
                key_changed = True
                if cref_id:
                    self.con.execute("UPDATE ai_credential_reference SET revoked_at=? WHERE credential_ref_id=?", (now, cref_id))
                cref_id = f"CRED-{uuid.uuid4().hex[:10].upper()}"
                enc = self.vault.encrypt_secret(owner_user_id=owner_id, credential_ref_id=cref_id, secret_value=new_api_key)
                self.con.execute(
                    "INSERT INTO ai_credential_reference(credential_ref_id, owner_user_id, key_hint, crypto_backend, "
                    "key_version, nonce_b64, ciphertext_b64, tag_b64, aad_hash, created_at, rotated_at, revoked_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        cref_id, owner_id, enc["key_hint"], enc["crypto_backend"], enc["key_version"],
                        enc["nonce_b64"], enc["ciphertext_b64"], enc["tag_b64"], enc["aad_hash"], now, now, None,
                    ),
                )

            if is_default:
                self.con.execute("UPDATE ai_user_connection SET is_default=0 WHERE owner_user_id=?", (owner_id,))

            # Đổi endpoint/provider/key/model sẽ reset trạng thái xác minh về UNVERIFIED (không giữ VERIFIED cũ!)
            changed_target = (
                provider_id != cur["provider_id"]
                or clean_endpoint != cur["endpoint_url"]
                or key_changed
            )
            conn_st = "UNVERIFIED" if changed_target else cur["connection_status"]
            inf_st = "UNVERIFIED" if (changed_target or model_id != cur["model_id"]) else cur["inference_status"]

            self.con.execute(
                "UPDATE ai_user_connection SET name=?, provider_id=?, endpoint_url=?, model_id=?, credential_ref_id=?, "
                "temperature=?, max_tokens=?, timeout_s=?, streaming=?, is_default=?, enabled=?, config_status='CONFIG_VALID', "
                "connection_status=?, inference_status=?, updated_at=? WHERE connection_id=? AND owner_user_id=?",
                (
                    name, provider_id, clean_endpoint, model_id, cref_id,
                    temperature, max_tokens, timeout_s, streaming, is_default, enabled,
                    conn_st, inf_st, now, connection_id, owner_id,
                ),
            )
            self._audit_ai(
                owner_user_id=owner_id, actor_role=user["role"], incident_id=None, domain=None,
                connection_id=connection_id, provider_id=provider_id, model_id=model_id,
                action="rotate_key" if key_changed else "update_connection", outcome="OK",
            )
            self.con.commit()
            updated = self.con.execute("SELECT * FROM ai_user_connection WHERE connection_id=?", (connection_id,)).fetchone()
            return {"status_code": 200, "connection": self._conn_row_to_public(updated)}

    def delete_my_connection(self, session_id: str, connection_id: str) -> dict[str, Any]:
        user, err = self._auth_user(session_id)
        if err:
            return err
        assert user is not None
        owner_id = user["user_id"]
        with self._lock:
            row = self.con.execute("SELECT * FROM ai_user_connection WHERE connection_id=?", (connection_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy kết nối AI '{connection_id}'"}
            if str(row["owner_user_id"]) != owner_id:
                return {"status_code": 403, "error": "Không được phép xóa kết nối AI của người dùng khác"}
            now = _now_iso()
            if row["credential_ref_id"]:
                self.con.execute("UPDATE ai_credential_reference SET revoked_at=? WHERE credential_ref_id=?", (now, row["credential_ref_id"]))
            self.con.execute("DELETE FROM ai_user_connection WHERE connection_id=? AND owner_user_id=?", (connection_id, owner_id))
            self._audit_ai(
                owner_user_id=owner_id, actor_role=user["role"], incident_id=None, domain=None,
                connection_id=connection_id, provider_id=row["provider_id"], model_id=row["model_id"],
                action="delete_connection", outcome="OK",
            )
            self.con.commit()
            return {"status_code": 200, "deleted": True, "connection_id": connection_id}

    # ==========================================================================
    # AGENT 7: KIỂM THỬ KẾT NỐI 3 MỨC THẬT (CONFIG / CONNECTION / INFERENCE)
    # ==========================================================================
    def test_my_connection(self, session_id: str, connection_id: str, *, level: str = "connection", confirm_cost: bool = False) -> dict[str, Any]:
        """Kiểm thử kết nối AI cá nhân ở 3 mức tách bạch:
        1. `config` -> CONFIG_VALID (kiểm tra cấu trúc & allowlist; không giả mạo kết nối)
        2. `connection` -> CONNECTION_VERIFIED (gọi API thật xác thực & tải danh sách model)
        3. `inference` -> INFERENCE_VERIFIED (sinh prompt động tại runtime, gọi model thật & đo latency/usage)
        """
        user, err = self._auth_user(session_id)
        if err:
            return err
        assert user is not None
        owner_id = user["user_id"]
        lv = str(level or "connection").strip().lower()
        if lv not in ("config", "connection", "inference"):
            return {"status_code": 400, "error": "Mức kiểm thử phải là 'config', 'connection' hoặc 'inference'"}

        with self._lock:
            row = self.con.execute("SELECT * FROM ai_user_connection WHERE connection_id=?", (connection_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy kết nối AI '{connection_id}'"}
            if str(row["owner_user_id"]) != owner_id:
                return {"status_code": 403, "error": "Không được phép kiểm thử kết nối AI của người dùng khác"}
            conn = dict(row)
            pol = self._get_policy(conn["provider_id"])
            spec = llm_mod.PROVIDER_REGISTRY.get(conn["provider_id"]) or {}

        # Mức 1: CONFIG_VALID
        try:
            clean_ep = llm_mod.validate_provider_endpoint(
                conn["endpoint_url"], provider_id=conn["provider_id"], policy=pol, production_mode=self.production_mode
            )
            api_key = self._decrypt_connection_key(conn, owner_id)
            if spec.get("requires_api_key") and not api_key:
                raise llm_mod.LLMProviderError("AUTH_FAILED", "Thiếu API Key bắt buộc cho nhà cung cấp này", http_status=401)
        except llm_mod.LLMProviderError as exc:
            with self._lock:
                self.con.execute(
                    "UPDATE ai_user_connection SET config_status='INVALID', last_error_clean=?, updated_at=? WHERE connection_id=?",
                    (exc.message, _now_iso(), connection_id),
                )
                self._audit_ai(
                    owner_user_id=owner_id, actor_role=user["role"], incident_id=None, domain=None,
                    connection_id=connection_id, provider_id=conn["provider_id"], model_id=conn["model_id"],
                    action=f"test_{lv}", outcome="ERROR", error_code=exc.error_code,
                )
                self.con.commit()
            return {
                "status_code": exc.http_status,
                "ok": False,
                "level": lv,
                "verification_status": "INVALID",
                "error_code": exc.error_code,
                "error": exc.message,
                "provider_id": conn["provider_id"],
                "model_id": conn["model_id"],
            }

        if lv == "config":
            with self._lock:
                self.con.execute(
                    "UPDATE ai_user_connection SET config_status='CONFIG_VALID', last_error_clean=NULL, updated_at=? WHERE connection_id=?",
                    (_now_iso(), connection_id),
                )
                self._audit_ai(
                    owner_user_id=owner_id, actor_role=user["role"], incident_id=None, domain=None,
                    connection_id=connection_id, provider_id=conn["provider_id"], model_id=conn["model_id"],
                    action="test_config", outcome="CONFIG_VALID",
                )
                self.con.commit()
                updated = self._conn_row_to_public(self.con.execute("SELECT * FROM ai_user_connection WHERE connection_id=?", (connection_id,)).fetchone())
            return {
                "status_code": 200,
                "ok": True,
                "level": "config",
                "verification_status": "CONFIG_VALID",
                "provider_id": conn["provider_id"],
                "model_id": conn["model_id"],
                "endpoint_url": clean_ep,
                "message": "Cấu hình hợp lệ về cấu trúc & allowlist (chưa kiểm chứng kết nối mạng hay suy luận thật).",
                "connection": updated,
            }

        # Mức 2: CONNECTION_VERIFIED (gọi API thật để xác thực & tải danh sách model)
        if lv == "connection":
            try:
                disc = llm_mod.discover_provider_models(
                    provider_id=conn["provider_id"],
                    endpoint_url=clean_ep,
                    api_key=api_key,
                    timeout_s=float(conn["timeout_s"]),
                    policy=pol,
                    production_mode=self.production_mode,
                )
            except llm_mod.LLMProviderError as exc:
                with self._lock:
                    self.con.execute(
                        "UPDATE ai_user_connection SET connection_status='ERROR', last_error_clean=?, last_latency_ms=?, "
                        "last_request_id=?, updated_at=? WHERE connection_id=?",
                        (exc.message, exc.latency_ms, exc.request_id, _now_iso(), connection_id),
                    )
                    self._audit_ai(
                        owner_user_id=owner_id, actor_role=user["role"], incident_id=None, domain=None,
                        connection_id=connection_id, provider_id=conn["provider_id"], model_id=conn["model_id"],
                        action="test_connection", outcome="ERROR", error_code=exc.error_code,
                        latency_ms=exc.latency_ms, request_id=exc.request_id,
                    )
                    self.con.commit()
                return {
                    "status_code": exc.http_status,
                    "ok": False,
                    "level": "connection",
                    "verification_status": "ERROR",
                    "error_code": exc.error_code,
                    "error": exc.message,
                    "provider_id": conn["provider_id"],
                    "model_id": conn["model_id"],
                    "latency_ms": exc.latency_ms,
                    "request_id": exc.request_id,
                }

            with self._lock:
                self.con.execute(
                    "UPDATE ai_user_connection SET config_status='CONFIG_VALID', connection_status='CONNECTION_VERIFIED', "
                    "discovered_models_json=?, last_verified_at=?, last_latency_ms=?, last_request_id=?, last_error_clean=NULL, updated_at=? "
                    "WHERE connection_id=?",
                    (
                        json.dumps(disc["models"], ensure_ascii=False),
                        disc["verified_at"], disc["latency_ms"], disc["request_id"], _now_iso(), connection_id,
                    ),
                )
                self._audit_ai(
                    owner_user_id=owner_id, actor_role=user["role"], incident_id=None, domain=None,
                    connection_id=connection_id, provider_id=conn["provider_id"], model_id=conn["model_id"],
                    action="test_connection", outcome="CONNECTION_VERIFIED",
                    latency_ms=disc["latency_ms"], request_id=disc["request_id"],
                )
                self.con.commit()
                updated = self._conn_row_to_public(self.con.execute("SELECT * FROM ai_user_connection WHERE connection_id=?", (connection_id,)).fetchone())
            return {
                "status_code": 200,
                "ok": True,
                "level": "connection",
                "verification_status": "CONNECTION_VERIFIED",
                "provider_id": conn["provider_id"],
                "model_id": conn["model_id"],
                "models": disc["models"],
                "model_count": disc["model_count"],
                "latency_ms": disc["latency_ms"],
                "request_id": disc["request_id"],
                "last_verified_at": disc["verified_at"],
                "connection": updated,
            }

        # Mức 3: INFERENCE_VERIFIED (bắt buộc xác nhận chi phí với cloud + prompt động sinh tại runtime!)
        if not spec.get("is_self_hosted") and not confirm_cost:
            return {
                "status_code": 400,
                "ok": False,
                "level": "inference",
                "error_code": "COST_CONFIRMATION_REQUIRED",
                "error": f"Kiểm thử suy luận thật trên '{spec.get('display_name')}' có thể phát sinh chi phí token. Vui lòng xác nhận (confirm_cost=true).",
                "cost_notice_vi": spec.get("cost_notice_vi", ""),
            }
        if not str(conn["model_id"] or "").strip():
            return {
                "status_code": 400,
                "ok": False,
                "level": "inference",
                "error_code": "MODEL_NOT_FOUND",
                "error": "Chưa chọn model cụ thể. Hãy tải danh sách model hoặc nhập tên model trước khi kiểm thử suy luận.",
            }

        # Sinh dữ liệu động tại thời điểm chạy (không dùng đáp án cố định!)
        nonce = secrets.token_hex(4).upper()
        n_a = secrets.randbelow(80) + 11
        n_b = secrets.randbelow(80) + 11
        ts_now = _now_iso()
        dynamic_prompt = (
            f"Kiểm thử kết nối suy luận trực tiếp EW ({ts_now}). "
            f"Hãy lặp lại đúng mã kiểm chứng [{nonce}] và tính tổng của {n_a} + {n_b}. "
            'Chỉ trả về JSON gồm hai trường "nonce" (chuỗi) và "sum" (số nguyên).'
        )
        try:
            self.rate_limiter.check_and_record(owner_id, int(pol.get("rate_limit_per_min", 30)))
            res = llm_mod.call_provider_chat(
                provider_id=conn["provider_id"],
                endpoint_url=clean_ep,
                model_id=conn["model_id"],
                api_key=api_key,
                messages=[
                    {"role": "system", "content": "Bạn là trợ lý xác minh kết nối LLM của hệ thống EW. Trả lời ngắn gọn, chính xác."},
                    {"role": "user", "content": dynamic_prompt},
                ],
                temperature=0.0,
                max_tokens=120,
                timeout_s=float(conn["timeout_s"]),
                policy=pol,
                production_mode=self.production_mode,
            )
            response = str(res.get("content") or "").strip()
            try:
                answer = json.loads(response)
            except (ValueError, TypeError):
                answer = None
            if not isinstance(answer, dict) or set(answer) != {"nonce", "sum"} or answer["nonce"] != nonce or type(answer["sum"]) is not int or answer["sum"] != n_a + n_b:
                raise llm_mod.LLMProviderError("INFERENCE_CHALLENGE_FAILED",
                    "Phản hồi không khớp mã kiểm chứng hoặc kết quả phép tính.", http_status=422)
        except llm_mod.LLMProviderError as exc:
            with self._lock:
                self.con.execute(
                    "UPDATE ai_user_connection SET inference_status='ERROR', last_error_clean=?, last_latency_ms=?, "
                    "last_request_id=?, updated_at=? WHERE connection_id=?",
                    (exc.message, exc.latency_ms, exc.request_id, _now_iso(), connection_id),
                )
                self._audit_ai(
                    owner_user_id=owner_id, actor_role=user["role"], incident_id=None, domain=None,
                    connection_id=connection_id, provider_id=conn["provider_id"], model_id=conn["model_id"],
                    action="test_inference", outcome="ERROR", error_code=exc.error_code,
                    latency_ms=exc.latency_ms, request_id=exc.request_id,
                )
                self.con.commit()
            return {
                "status_code": exc.http_status,
                "ok": False,
                "level": "inference",
                "verification_status": exc.error_code if exc.error_code == "INFERENCE_CHALLENGE_FAILED" else "ERROR",
                "error_code": exc.error_code,
                "error": exc.message,
                "provider_id": conn["provider_id"],
                "model_id": conn["model_id"],
                "latency_ms": exc.latency_ms,
                "request_id": exc.request_id,
            }

        with self._lock:
            self.con.execute(
                "UPDATE ai_user_connection SET config_status='CONFIG_VALID', connection_status='CONNECTION_VERIFIED', "
                "inference_status='INFERENCE_VERIFIED', last_verified_at=?, last_latency_ms=?, last_request_id=?, "
                "last_usage_json=?, last_error_clean=NULL, updated_at=? WHERE connection_id=?",
                (
                    res["completed_at"], res["latency_ms"], res["request_id"],
                    json.dumps(res["usage"], ensure_ascii=False), _now_iso(), connection_id,
                ),
            )
            self._audit_ai(
                owner_user_id=owner_id, actor_role=user["role"], incident_id=None, domain=None,
                connection_id=connection_id, provider_id=conn["provider_id"], model_id=conn["model_id"],
                action="test_inference", outcome="INFERENCE_VERIFIED",
                latency_ms=res["latency_ms"], usage=res["usage"], request_id=res["request_id"],
            )
            self.con.commit()
            updated = self._conn_row_to_public(self.con.execute("SELECT * FROM ai_user_connection WHERE connection_id=?", (connection_id,)).fetchone())
        return {
            "status_code": 200,
            "ok": True,
            "level": "inference",
            "verification_status": "INFERENCE_VERIFIED",
            "provider_id": conn["provider_id"],
            "model_id": conn["model_id"],
            "challenge_nonce": nonce,
            "challenge_expected_sum": n_a + n_b,
            "response_preview": res["content"][:400],
            "nonce_echoed": nonce in res["content"].upper(),
            "latency_ms": res["latency_ms"],
            "token_usage": res["usage"],
            "request_id": res["request_id"],
            "last_verified_at": res["completed_at"],
            "connection": updated,
        }

    # ==========================================================================
    # AGENT 5: REAL INVESTIGATION CONTEXT BUILDER + SYSTEM EVIDENCE (NO FAKE AI)
    # ==========================================================================
    def _authorize_incident(self, session_id: str, incident_id: str, perm: str = "use_ai_advisor") -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None]:
        row = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone()
        if not row:
            return None, None, {"status_code": 404, "error": f"Không tìm thấy sự cố '{incident_id}'"}
        inc = self.svc._row_to_incident(row)
        auth = self.svc.iam.authorize(session_id, perm, domain=inc["domain"])
        if not auth["allowed"]:
            return None, None, {"status_code": auth["status_code"], "error": auth["reason"]}
        return auth["user"], inc, None

    def build_real_investigation_context(self, user: dict[str, Any], inc: dict[str, Any]) -> dict[str, Any]:
        """Xây dựng ngữ cảnh điều tra 100% từ dữ liệu thực tế trong DB & lineage theo quyền người dùng.

        KHÔNG lấy `inc['root_causes']` khai báo sẵn của fixture làm nguyên nhân đã xác minh!
        KHÔNG truyền PII, secret hay dữ liệu dòng thô.
        """
        orig_ev = inc.get("original_evidence") or {}
        ev_id = str(orig_ev.get("evidence_id") or f"EV-{inc['incident_id']}-ORIG")
        sla_rem = inc.get("sla_minutes_left", inc.get("sla_remaining_min"))
        observed_facts: list[dict[str, Any]] = [
            {
                "evidence_id": ev_id,
                "category": "metric_observation",
                "text": dq_engine.sanitize_notification_message(
                    f"Tài sản {inc['asset_fqn']} (nhóm {inc['dq_code']} / {inc['dq_dimension']}, Tier {inc['tier']}): "
                    f"giá trị đo={inc['observed_value']}, ngưỡng={inc['threshold_text']}, dải kỳ vọng={inc['expected_range']}, "
                    f"mẫu số={inc['denominator']}, kỳ={orig_ev.get('observed_for') or orig_ev.get('partition_date') or 'N/A'}, "
                    f"watermark={orig_ev.get('watermark') or 'N/A'}.",
                    "aggregate_only",
                ),
            },
            {
                "evidence_id": f"EV-{inc['incident_id']}-DET",
                "category": "detector_output",
                "text": dq_engine.sanitize_notification_message(
                    f"Phương pháp={inc['detection_method']} ({inc['detection_type']}), ưu tiên={inc['priority']}, "
                    f"trạng thái={inc['incident_status']}, SLA còn lại={sla_rem} phút, "
                    f"chi tiết gốc={orig_ev.get('detail') or inc['description_vi']}.",
                    "aggregate_only",
                ),
            },
        ]
        if inc.get("remeasure_evidence"):
            rem = inc["remeasure_evidence"]
            observed_facts.append({
                "evidence_id": str(rem.get("evidence_id") or f"EV-{inc['incident_id']}-REM"),
                "category": "remeasurement",
                "text": dq_engine.sanitize_notification_message(
                    f"Đo lại gần nhất ({rem.get('measured_at', 'N/A')}): status={rem.get('status')}, "
                    f"giá trị={rem.get('observed_value')}, watermark={rem.get('watermark', 'N/A')}, chi tiết={rem.get('detail', '')}.",
                    "aggregate_only",
                ),
            })

        # Lịch sử sự cố trước đây trên cùng tài sản (chỉ thuộc phạm vi domain của user!)
        prev_rows = self.con.execute(
            "SELECT incident_id, dq_code, priority, incident_status, observed_value, detected_at, close_reason "
            "FROM spm05_incident WHERE asset_fqn=? AND domain=? AND incident_id != ? ORDER BY detected_at DESC LIMIT 5",
            (inc["asset_fqn"], inc["domain"], inc["incident_id"]),
        ).fetchall()
        previous_incidents = [dict(r) for r in prev_rows]

        # Lịch sử chạy scheduler / pipeline gần nhất trên cùng monitor_id
        run_rows = self.con.execute(
            "SELECT run_id, observed_for, status, started_at, finished_at FROM sp07_scheduler_run "
            "WHERE monitor_id=? ORDER BY started_at DESC LIMIT 5",
            (inc["monitor_id"],),
        ).fetchall()
        pipeline_runs = [dict(r) for r in run_rows]

        # Lineage lọc đúng phạm vi domain của người dùng hiện tại
        ups_raw, _ = self.svc.lineage.traverse_upstream(inc["asset_fqn"])
        allowed_ups = [
            fqn for fqn in (ups_raw or [])
            if self.svc.iam.domain_in_scope(user, (self.svc.fixture["assets"].get(fqn) or {}).get("domain", inc["domain"]))
        ]
        allowed_dns = [
            {"fqn": d["fqn"], "type": d.get("type"), "domain": d.get("domain"), "status": d.get("status")}
            for d in (inc.get("downstreams") or [])
            if self.svc.iam.domain_in_scope(user, d.get("domain", inc["domain"]))
        ]

        # Biểu đồ lịch sử metric gần nhất
        hist_pts = self.svc._build_incident_chart(inc)[-10:]

        # Sinh SQL kiểm tra chỉ đọc theo dialect (tham khảo, KHÔNG tự chạy)
        conn_id = orig_ev.get("conn_id")
        conn_rec = self.svc.config_store.get_connection(conn_id) if conn_id else None
        dialect = (conn_rec["config"].get("db_type") if conn_rec else "sqlite") or "sqlite"
        tbl_short = orig_ev.get("table_name") or inc["asset_fqn"].split(".")[-1]
        period = orig_ev.get("observed_for") or orig_ev.get("partition_date")
        readonly_sql = self.svc.config_store.connector.generate_readonly_inspection_sql(
            db_type=dialect, schema="", table=tbl_short, column=orig_ev.get("column_name") or "",
            observed_for=str(period), metric=inc["metric"],
        ) if conn_rec and period else None

        missing_info = [
            "Nhật ký thực thi chi tiết (job log / stacktrace) trên cụm ETL nguồn chưa được đồng bộ vào EW.",
            "Chưa có xác nhận từ chủ sở hữu nguồn về thay đổi lịch trình hoặc triển khai bản vá mới nhất.",
        ]
        if not readonly_sql:
            missing_info.append("Thiếu kỳ quan sát hoặc cấu hình nguồn để sinh SQL kiểm tra có căn cứ.")
        if not pipeline_runs:
            missing_info.append("Chưa có lịch sử chạy scheduler gần đây cho monitor này.")
        if not inc.get("remeasure_evidence"):
            missing_info.append("Chưa có lần đo lại độc lập (remeasurement) nào sau khi phát hiện sự cố.")

        context = {
            "schema_version": "sp12a_real_context_v1",
            "read_only": True,
            "aggregate_only": True,
            "incident": {
                "incident_id": inc["incident_id"],
                "title": dq_engine.sanitize_notification_message(inc["title"], "aggregate_only"),
                "asset_fqn": inc["asset_fqn"],
                "domain": inc["domain"],
                "dq_code": inc["dq_code"],
                "dq_dimension": inc["dq_dimension"],
                "priority": inc["priority"],
                "tier": inc["tier"],
                "incident_status": inc["incident_status"],
                "recovery_status": inc["recovery_status"],
                "sla_remaining_min": sla_rem,
                "detected_at": inc["detected_at"],
                "provenance": inc["provenance"],
            },
            "metric_observation": {
                "metric": inc["metric"],
                "observed_value": inc["observed_value"],
                "expected_range": inc["expected_range"],
                "threshold_text": inc["threshold_text"],
                "denominator": inc["denominator"],
                "observed_for": orig_ev.get("observed_for") or orig_ev.get("partition_date"),
                "watermark": orig_ev.get("watermark"),
                "detector_method": inc["detection_method"],
            },
            "observed_facts": observed_facts,
            "allowed_evidence_ids": [f["evidence_id"] for f in observed_facts],
            "historical_metrics_tail": hist_pts,
            "baseline": orig_ev.get("baseline"),
            "previous_incidents": previous_incidents,
            "pipeline_runs": pipeline_runs,
            "lineage": {"upstreams": allowed_ups, "downstreams": allowed_dns},
            "remeasurement_evidence": inc.get("remeasure_evidence"),
            "missing_information": missing_info,
            "readonly_inspection_sql_hint": readonly_sql,
            "approved_operational_policies": [
                "HITL bắt buộc: Mọi phương án xử lý phải có bước rollback và được phê duyệt tách người lập/người duyệt.",
                "Chỉ đọc: Tuyệt đối không tự thực thi SQL ghi (INSERT/UPDATE/DELETE/DROP/ALTER) lên dữ liệu nguồn.",
                "Đóng sự cố (Q-59): Không tự đóng sự cố; bắt buộc đo lại độc lập đạt chuẩn và xác nhận downstream.",
            ],
            "excluded_unverified_seed_root_causes": True,
        }
        # Quét PII/bí mật lần cuối trước khi chuyển cho LLM
        ai_adv.scan_for_sensitive_data(context)
        return context

    def get_system_evidence(self, session_id: str, incident_id: str) -> dict[str, Any]:
        """Agent 6: Trả riêng 'Bằng chứng hệ thống' do Engine thống kê tính toán — KHÔNG gắn nhãn AI."""
        with self._lock:
            user, inc, err = self._authorize_incident(session_id, incident_id, perm="view_incidents")
            if err:
                return err
            assert user is not None and inc is not None
            ctx = self.build_real_investigation_context(user, inc)
            return {
                "status_code": 200,
                "label": "Bằng chứng hệ thống (Engine thống kê — KHÔNG phải AI)",
                "is_ai_generated": False,
                "offline_only": not self.svc.production_mode,
                "incident_id": incident_id,
                "observed_facts": ctx["observed_facts"],
                "metric_observation": ctx["metric_observation"],
                "baseline": ctx.get("baseline"),
                "historical_metrics_tail": ctx.get("historical_metrics_tail"),
                "missing_information": ctx["missing_information"],
                "readonly_inspection_sql": ctx["readonly_inspection_sql_hint"],
                "lineage": ctx["lineage"],
                "previous_incidents": ctx["previous_incidents"],
                "pipeline_runs": ctx["pipeline_runs"],
            }

    # ==========================================================================
    # AGENT 2 & 6: HỘI THOẠI ĐIỀU TRA BỀN VỮNG + GỌI LLM THẬT (KHÔNG FAKE!)
    # ==========================================================================
    def list_conversations(self, session_id: str, incident_id: str) -> dict[str, Any]:
        with self._lock:
            user, inc, err = self._authorize_incident(session_id, incident_id, perm="use_ai_advisor")
            if err:
                return err
            assert user is not None and inc is not None
            rows = self.con.execute(
                "SELECT * FROM ai_conversation WHERE owner_user_id=? AND incident_id=? AND asset_fqn=? AND domain=? AND cleared_at IS NULL ORDER BY updated_at DESC",
                (user["user_id"], incident_id, inc["asset_fqn"], inc["domain"]),
            ).fetchall()
            convs = []
            for r in rows:
                c = dict(r)
                msgs = [
                    {
                        **dict(m),
                        "evidence_refs": json.loads(m["evidence_refs_json"] or "[]"),
                        "usage": json.loads(m["usage_json"]) if m["usage_json"] else None,
                    }
                    for m in self.con.execute(
                        "SELECT * FROM ai_message WHERE conversation_id=? AND owner_user_id=? ORDER BY created_at ASC, rowid ASC",
                        (c["conversation_id"], user["user_id"]),
                    ).fetchall()
                ]
                for m in msgs:
                    m.pop("evidence_refs_json", None)
                    m.pop("usage_json", None)
                c["messages"] = msgs
                convs.append(c)
            return {"status_code": 200, "incident_id": incident_id, "conversations": convs}

    def create_conversation(self, session_id: str, incident_id: str, *, connection_id: str | None = None, title: str = "") -> dict[str, Any]:
        with self._lock:
            user, inc, err = self._authorize_incident(session_id, incident_id, perm="use_ai_advisor")
            if err:
                return err
            assert user is not None and inc is not None
            now = _now_iso()
            cid = f"CONV-{uuid.uuid4().hex[:8].upper()}"
            self.con.execute(
                "INSERT INTO ai_conversation(conversation_id, owner_user_id, incident_id, asset_fqn, domain, title, connection_id, model_id, created_at, updated_at, cleared_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,NULL)",
                (cid, user["user_id"], incident_id, inc["asset_fqn"], inc["domain"], title or f"Điều tra {incident_id}", connection_id, None, now, now),
            )
            self.con.commit()
            row = self.con.execute("SELECT * FROM ai_conversation WHERE conversation_id=?", (cid,)).fetchone()
            return {"status_code": 201, "conversation": {**dict(row), "messages": []}}

    def clear_conversation(self, session_id: str, conversation_id: str) -> dict[str, Any]:
        user, err = self._auth_user(session_id)
        if err:
            return err
        assert user is not None
        with self._lock:
            row = self.con.execute("SELECT * FROM ai_conversation WHERE conversation_id=?", (conversation_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy hội thoại '{conversation_id}'"}
            if str(row["owner_user_id"]) != user["user_id"]:
                return {"status_code": 403, "error": "Không được phép xóa hội thoại của người dùng khác"}
            self.con.execute("UPDATE ai_conversation SET cleared_at=?, updated_at=? WHERE conversation_id=?", (_now_iso(), _now_iso(), conversation_id))
            self.con.commit()
            return {"status_code": 200, "cleared": True, "conversation_id": conversation_id}

    def _resolve_active_connection(self, owner_user_id: str, connection_id: str | None, model_override: str | None) -> tuple[dict[str, Any], dict[str, Any], str, str]:
        if connection_id:
            row = self.con.execute("SELECT * FROM ai_user_connection WHERE connection_id=?", (connection_id,)).fetchone()
            if not row:
                raise llm_mod.LLMProviderError("AI_NOT_CONFIGURED", f"Không tìm thấy kết nối AI '{connection_id}'", http_status=412)
            if str(row["owner_user_id"]) != owner_user_id:
                raise llm_mod.LLMProviderError("POLICY_BLOCKED", "Không được phép sử dụng kết nối AI của người dùng khác", http_status=403)
            if not row["enabled"]:
                raise llm_mod.LLMProviderError("AI_NOT_CONFIGURED", "Kết nối AI đã chọn đang bị tắt. Hãy bật lại hoặc chọn kết nối khác.", http_status=412)
            conn = dict(row)
        else:
            row = self.con.execute(
                "SELECT * FROM ai_user_connection WHERE owner_user_id=? AND enabled=1 ORDER BY is_default DESC, updated_at DESC LIMIT 1",
                (owner_user_id,),
            ).fetchone()
            if not row:
                raise llm_mod.LLMProviderError(
                    "AI_NOT_CONFIGURED",
                    "Chưa kết nối mô hình AI. Vui lòng vào Cài đặt cá nhân → Kết nối AI để thiết lập nhà cung cấp LLM của bạn.",
                    http_status=412,
                )
            conn = dict(row)
        pol = self._get_policy(conn["provider_id"])
        api_key = self._decrypt_connection_key(conn, owner_user_id)
        eff_model = str(model_override or conn["model_id"] or "").strip()
        if not eff_model:
            raise llm_mod.LLMProviderError("MODEL_NOT_FOUND", "Kết nối AI chưa chọn model cụ thể. Vui lòng chọn model trong Cài đặt cá nhân.", http_status=400)
        return conn, pol, api_key, eff_model

    def _prepare_chat_call(
        self,
        session_id: str,
        incident_id: str,
        *,
        prompt_text: str,
        connection_id: str | None = None,
        model_id: str | None = None,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        """Xác thực RBAC, quét PII/SQL ghi, dựng Real Investigation Context, lấy kết nối cá nhân và lưu message user."""
        prompt_clean = str(prompt_text or "").strip()
        if not prompt_clean:
            raise llm_mod.LLMProviderError("INVALID_REQUEST", "Vui lòng nhập câu hỏi điều tra cho Trợ lý AI", http_status=400)

        with self._lock:
            user, inc, err = self._authorize_incident(session_id, incident_id, perm="use_ai_advisor")
            if err:
                raise llm_mod.LLMProviderError("POLICY_BLOCKED", err["error"], http_status=err["status_code"])
            assert user is not None and inc is not None

            # Kiểm tra PII/bí mật/SQL ghi trên prompt TRƯỚC khi gọi bất kỳ provider nào!
            try:
                ai_adv.scan_for_sensitive_data({"prompt": prompt_clean})
                if gw_mod.WRITE_SQL_RE.search(prompt_clean):
                    raise llm_mod.LLMProviderError("POLICY_BLOCKED", "Cấm câu lệnh SQL ghi dữ liệu trong yêu cầu Trợ lý AI", http_status=400)
            except ai_adv.SensitiveDataError as exc:
                raise llm_mod.LLMProviderError("POLICY_BLOCKED", str(exc), http_status=400) from exc

            conn, pol, api_key, eff_model = self._resolve_active_connection(user["user_id"], connection_id, model_id)
            self.rate_limiter.check_and_record(user["user_id"], int(pol.get("rate_limit_per_min", 30)))

            real_ctx = self.build_real_investigation_context(user, inc)
            ctx_json = json.dumps(real_ctx, ensure_ascii=False)
            payload_sha = hashlib.sha256((ctx_json + "\n" + prompt_clean).encode("utf-8")).hexdigest()

            # Đảm bảo conversation tồn tại thuộc quyền sở hữu của user
            conv_id = conversation_id
            if conv_id:
                crow = self.con.execute(
                    "SELECT * FROM ai_conversation WHERE conversation_id=? AND owner_user_id=? AND incident_id=? AND asset_fqn=? AND domain=? AND cleared_at IS NULL",
                    (conv_id, user["user_id"], incident_id, inc["asset_fqn"], inc["domain"]),
                ).fetchone()
                if not crow:
                    raise llm_mod.LLMProviderError("POLICY_BLOCKED", "Hội thoại không thuộc sự cố hoặc tài khoản hiện tại.", http_status=403)
            now = _now_iso()
            if not conv_id:
                conv_id = f"CONV-{uuid.uuid4().hex[:8].upper()}"
                self.con.execute(
                    "INSERT INTO ai_conversation(conversation_id, owner_user_id, incident_id, asset_fqn, domain, title, connection_id, model_id, created_at, updated_at, cleared_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,NULL)",
                    (conv_id, user["user_id"], incident_id, inc["asset_fqn"], inc["domain"], f"Điều tra {incident_id}", conn["connection_id"], eff_model, now, now),
                )
            else:
                self.con.execute(
                    "UPDATE ai_conversation SET connection_id=?, model_id=?, updated_at=? WHERE conversation_id=?",
                    (conn["connection_id"], eff_model, now, conv_id),
                )

            # Tải lịch sử hội thoại trước đó (tối đa 12 tin gần nhất)
            prev_msgs = self.con.execute(
                "SELECT role, content FROM ai_message WHERE conversation_id=? AND owner_user_id=? AND error_code IS NULL ORDER BY created_at DESC, rowid DESC LIMIT 12",
                (conv_id, user["user_id"]),
            ).fetchall()
            history_msgs = [{"role": str(r["role"]), "content": str(r["content"])} for r in reversed(prev_msgs)]
            try:
                ai_adv.scan_for_sensitive_data(history_msgs)
            except ai_adv.SensitiveDataError as exc:
                raise llm_mod.LLMProviderError("POLICY_BLOCKED", str(exc), http_status=400) from exc

            user_msg_id = f"MSG-{uuid.uuid4().hex[:8].upper()}"
            self.con.execute(
                "INSERT INTO ai_message(message_id, conversation_id, owner_user_id, role, content, provider_id, model_id, status_code, error_code, evidence_refs_json, usage_json, latency_ms, request_id, created_at) "
                "VALUES(?,?,?,?,?,?,?,200,NULL,'[]',NULL,NULL,NULL,?)",
                (user_msg_id, conv_id, user["user_id"], "user", prompt_clean, conn["provider_id"], eff_model, now),
            )
            self.con.commit()

        system_prompt = (
            "Bạn là Trợ lý điều tra chất lượng dữ liệu (chế độ CHỈ ĐỌC) của hệ thống EW Data Quality. "
            "Trả lời bằng tiếng Việt rõ ràng, chính xác, chỉ dựa trên ngữ cảnh JSON thực tế dưới đây.\n"
            "QUY TẮC BẮT BUỘC:\n"
            "1. Phân tách rõ 5 phần khi phân tích: **Sự kiện đã quan sát (Observed facts)**, **Giả thuyết (Hypotheses)**, "
            "**Thông tin còn thiếu (Missing information)**, **Kiểm tra chỉ đọc đề xuất (Recommended checks)**, và **Đề xuất xử lý HITL (Remediation proposal)**.\n"
            "2. Mọi sự kiện và giả thuyết PHẢI dẫn mã bằng chứng hợp lệ trong `allowed_evidence_ids` (ví dụ `[EV-...]`), "
            "hoặc ghi tường minh `Chưa đủ bằng chứng`. KHÔNG bịa bằng chứng hoặc khẳng định nguyên nhân gốc khi thiếu dữ liệu.\n"
            "3. Tuyệt đối KHÔNG đề xuất tự thực thi SQL ghi (INSERT/UPDATE/DELETE/DROP/ALTER) hay tự đóng sự cố.\n"
            "4. Trả lời đúng câu hỏi cụ thể của người vận hành.\n\n"
            f"NGỮ CẢNH ĐIỀU TRA THỰC TẾ (ĐÃ LỌC PII & TỔNG HỢP):\n{ctx_json}"
        )
        llm_messages = [{"role": "system", "content": system_prompt}, *history_msgs, {"role": "user", "content": prompt_clean}]
        return {
            "user": user,
            "inc": inc,
            "conn": conn,
            "pol": pol,
            "api_key": api_key,
            "model_id": eff_model,
            "conversation_id": conv_id,
            "user_msg_id": user_msg_id,
            "real_ctx": real_ctx,
            "allowed_eids": set(real_ctx["allowed_evidence_ids"]),
            "payload_sha": payload_sha,
            "llm_messages": llm_messages,
        }

    def _save_assistant_outcome(self, prep: dict[str, Any], *, content: str | None, error_code: str | None, status_code: int, usage: dict[str, Any] | None, latency_ms: float | None, request_id: str | None) -> dict[str, Any]:
        cited = sorted({m for m in EVIDENCE_ID_RE.findall(content or "") if m in prep["allowed_eids"]})
        now = _now_iso()
        msg_id = f"MSG-{uuid.uuid4().hex[:8].upper()}"
        with self._lock:
            if content is not None:
                self.con.execute(
                    "INSERT INTO ai_message(message_id, conversation_id, owner_user_id, role, content, provider_id, model_id, status_code, error_code, evidence_refs_json, usage_json, latency_ms, request_id, created_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        msg_id, prep["conversation_id"], prep["user"]["user_id"], "assistant", content,
                        prep["conn"]["provider_id"], prep["model_id"], status_code, error_code,
                        json.dumps(cited), json.dumps(usage or {}), latency_ms, request_id, now,
                    ),
                )
            self.con.execute("UPDATE ai_conversation SET updated_at=? WHERE conversation_id=?", (now, prep["conversation_id"]))
            self._audit_ai(
                owner_user_id=prep["user"]["user_id"], actor_role=prep["user"]["role"],
                incident_id=prep["inc"]["incident_id"], domain=prep["inc"]["domain"],
                connection_id=prep["conn"]["connection_id"], provider_id=prep["conn"]["provider_id"], model_id=prep["model_id"],
                action="incident_ai_chat", outcome="OK" if not error_code else "ERROR", error_code=error_code,
                latency_ms=latency_ms, usage=usage, request_id=request_id, payload_hash=prep["payload_sha"],
            )
            self.con.commit()
        return {
            "message_id": msg_id,
            "conversation_id": prep["conversation_id"],
            "role": "assistant",
            "content": content or "",
            "provider_id": prep["conn"]["provider_id"],
            "model_id": prep["model_id"],
            "evidence_refs": cited,
            "usage": usage or {},
            "latency_ms": latency_ms,
            "request_id": request_id,
            "created_at": now,
        }

    def send_chat_message(
        self,
        session_id: str,
        incident_id: str,
        *,
        prompt_text: str,
        connection_id: str | None = None,
        model_id: str | None = None,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        """Gọi LLM thật (non-streaming) cho điều tra sự cố. KHÔNG BAO GIỜ fallback câu trả lời giả."""
        try:
            prep = self._prepare_chat_call(
                session_id, incident_id, prompt_text=prompt_text,
                connection_id=connection_id, model_id=model_id, conversation_id=conversation_id,
            )
        except llm_mod.LLMProviderError as exc:
            return {"status_code": exc.http_status, "ok": False, "error_code": exc.error_code, "error": exc.message}

        try:
            res = llm_mod.call_provider_chat(
                provider_id=prep["conn"]["provider_id"],
                endpoint_url=prep["conn"]["endpoint_url"],
                model_id=prep["model_id"],
                api_key=prep["api_key"],
                messages=prep["llm_messages"],
                temperature=float(prep["conn"]["temperature"]),
                max_tokens=int(prep["conn"]["max_tokens"]),
                timeout_s=float(prep["conn"]["timeout_s"]),
                policy=prep["pol"],
                production_mode=self.production_mode,
            )
        except llm_mod.LLMProviderError as exc:
            self._save_assistant_outcome(
                prep, content=None, error_code=exc.error_code, status_code=exc.http_status,
                usage=None, latency_ms=exc.latency_ms, request_id=exc.request_id,
            )
            return {
                "status_code": exc.http_status,
                "ok": False,
                "error_code": exc.error_code,
                "error": exc.message,
                "conversation_id": prep["conversation_id"],
                "provider_id": prep["conn"]["provider_id"],
                "model_id": prep["model_id"],
                "latency_ms": exc.latency_ms,
                "request_id": exc.request_id,
            }

        saved_msg = self._save_assistant_outcome(
            prep, content=res["content"], error_code=None, status_code=200,
            usage=res["usage"], latency_ms=res["latency_ms"], request_id=res["request_id"],
        )
        return {
            "status_code": 200,
            "ok": True,
            "mode": "LIVE_PERSONAL_LLM",
            "conversation_id": prep["conversation_id"],
            "message": saved_msg,
            "context_evidence_ids": sorted(prep["allowed_eids"]),
        }

    def stream_chat_message(
        self,
        session_id: str,
        incident_id: str,
        *,
        prompt_text: str,
        connection_id: str | None = None,
        model_id: str | None = None,
        conversation_id: str | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Stream phản hồi LLM thật theo từng token (SSE) và lưu hội thoại khi hoàn tất."""
        try:
            prep = self._prepare_chat_call(
                session_id, incident_id, prompt_text=prompt_text,
                connection_id=connection_id, model_id=model_id, conversation_id=conversation_id,
            )
        except llm_mod.LLMProviderError as exc:
            yield {"event": "error", "status_code": exc.http_status, "error_code": exc.error_code, "error": exc.message}
            return

        yield {
            "event": "meta",
            "conversation_id": prep["conversation_id"],
            "provider_id": prep["conn"]["provider_id"],
            "model_id": prep["model_id"],
            "allowed_evidence_ids": sorted(prep["allowed_eids"]),
        }
        try:
            for ev in llm_mod.stream_provider_chat(
                provider_id=prep["conn"]["provider_id"],
                endpoint_url=prep["conn"]["endpoint_url"],
                model_id=prep["model_id"],
                api_key=prep["api_key"],
                messages=prep["llm_messages"],
                temperature=float(prep["conn"]["temperature"]),
                max_tokens=int(prep["conn"]["max_tokens"]),
                timeout_s=float(prep["conn"]["timeout_s"]),
                policy=prep["pol"],
                production_mode=self.production_mode,
                cancel_check=cancel_check,
            ):
                if ev["event"] == "delta":
                    yield ev
                elif ev["event"] == "cancelled":
                    partial = ev.get("content") or ""
                    if partial.strip():
                        self._save_assistant_outcome(
                            prep, content=partial + "\n\n_(Đã dừng sinh phản hồi theo yêu cầu người dùng)_",
                            error_code="CANCELLED", status_code=200, usage=None, latency_ms=ev.get("latency_ms"), request_id=None,
                        )
                    yield ev
                    return
                elif ev["event"] == "done":
                    saved = self._save_assistant_outcome(
                        prep, content=ev["content"], error_code=None, status_code=200,
                        usage=ev.get("usage"), latency_ms=ev.get("latency_ms"), request_id=ev.get("request_id"),
                    )
                    yield {"event": "done", "message": saved, "conversation_id": prep["conversation_id"]}
        except llm_mod.LLMProviderError as exc:
            self._save_assistant_outcome(
                prep, content=None, error_code=exc.error_code, status_code=exc.http_status,
                usage=None, latency_ms=exc.latency_ms, request_id=exc.request_id,
            )
            yield {
                "event": "error",
                "status_code": exc.http_status,
                "error_code": exc.error_code,
                "error": exc.message,
                "conversation_id": prep["conversation_id"],
                "latency_ms": exc.latency_ms,
                "request_id": exc.request_id,
            }
