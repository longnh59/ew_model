"""SP-12A (Agent 3 & Agent 4): Sổ đăng ký nhà cung cấp LLM đa nền tảng (11 chính + 4 mở rộng),
Kho mã hóa Credential tiêu chuẩn AES-256-GCM (cryptography / OpenSSL libcrypto) độc lập khóa hạ tầng,
và Lớp mạng chống SSRF / Redirect / Rate-Limit / Rò rỉ API Key.

Nguyên tắc bảo mật bắt buộc:
- KHÔNG lưu API key dạng rõ trong SQLite/PostgreSQL, log, audit, prompt hay LocalStorage.
- KHÔNG trả lại API key sau khi lưu (chỉ trả `key_hint` đã che).
- KHÔNG tự dùng credential có sẵn trên máy hay biến môi trường người dùng chưa cấu hình.
- KHÔNG đánh dấu VERIFIED khi chưa gọi thành công API thật.
- Tách biệt khóa hạ tầng (`EW_AI_VAULT_MASTER_KEY` / `EW_AI_VAULT_KEY_FILE`) khỏi API Key cá nhân của người dùng.
"""
from __future__ import annotations

import base64
from collections import deque
from contextlib import closing
import ctypes
import ctypes.util
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Iterator

TZ_VN = timezone(timedelta(hours=7))


def _now_iso() -> str:
    return datetime.now(TZ_VN).isoformat(timespec="seconds")


# ==============================================================================
# 1. LƯỢC ĐỒ 6 BẢNG CƠ SỞ DỮ LIỆU SP-12A (Agent 4)
# ==============================================================================
SP12A_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS ai_host_request (
    request_id TEXT PRIMARY KEY, owner_user_id TEXT NOT NULL, provider_id TEXT NOT NULL,
    hostname TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
    decided_by TEXT, decided_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ai_host_pending ON ai_host_request(owner_user_id, provider_id, hostname)
    WHERE status='PENDING';
CREATE TABLE IF NOT EXISTS ai_custom_provider (
    provider_id TEXT PRIMARY KEY, display_name TEXT NOT NULL, protocol TEXT NOT NULL,
    endpoint_url TEXT NOT NULL, requires_api_key INTEGER NOT NULL DEFAULT 1,
    updated_by TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_credential_reference (
    credential_ref_id TEXT PRIMARY KEY,
    owner_user_id TEXT NOT NULL,
    key_hint TEXT NOT NULL,
    crypto_backend TEXT NOT NULL,
    key_version INTEGER NOT NULL DEFAULT 1,
    nonce_b64 TEXT NOT NULL,
    ciphertext_b64 TEXT NOT NULL,
    tag_b64 TEXT NOT NULL,
    aad_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    rotated_at TEXT,
    revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS ai_user_connection (
    connection_id TEXT PRIMARY KEY,
    owner_user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    provider_id TEXT NOT NULL,
    endpoint_url TEXT NOT NULL,
    model_id TEXT NOT NULL DEFAULT '',
    credential_ref_id TEXT,
    temperature REAL NOT NULL DEFAULT 0.2,
    max_tokens INTEGER NOT NULL DEFAULT 1200,
    timeout_s REAL NOT NULL DEFAULT 30.0,
    streaming INTEGER NOT NULL DEFAULT 1,
    is_default INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    config_status TEXT NOT NULL DEFAULT 'NOT_CONFIGURED',
    connection_status TEXT NOT NULL DEFAULT 'UNVERIFIED',
    inference_status TEXT NOT NULL DEFAULT 'UNVERIFIED',
    discovered_models_json TEXT NOT NULL DEFAULT '[]',
    last_verified_at TEXT,
    last_latency_ms REAL,
    last_error_clean TEXT,
    last_request_id TEXT,
    last_usage_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_conversation (
    conversation_id TEXT PRIMARY KEY,
    owner_user_id TEXT NOT NULL,
    incident_id TEXT NOT NULL,
    asset_fqn TEXT NOT NULL,
    domain TEXT NOT NULL,
    title TEXT NOT NULL,
    connection_id TEXT,
    model_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    cleared_at TEXT
);

CREATE TABLE IF NOT EXISTS ai_message (
    message_id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    owner_user_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    provider_id TEXT,
    model_id TEXT,
    status_code INTEGER,
    error_code TEXT,
    evidence_refs_json TEXT NOT NULL DEFAULT '[]',
    usage_json TEXT,
    latency_ms REAL,
    request_id TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_inference_audit (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_user_id TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    incident_id TEXT,
    domain TEXT,
    connection_id TEXT,
    provider_id TEXT,
    model_id TEXT,
    action TEXT NOT NULL,
    outcome TEXT NOT NULL,
    error_code TEXT,
    latency_ms REAL,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    request_id TEXT,
    payload_sha256 TEXT,
    recorded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_provider_policy (
    provider_id TEXT PRIMARY KEY,
    allowed INTEGER NOT NULL DEFAULT 1,
    allow_custom_endpoints INTEGER NOT NULL DEFAULT 0,
    allowed_hosts_csv TEXT NOT NULL DEFAULT '',
    max_request_bytes INTEGER NOT NULL DEFAULT 131072,
    max_timeout_s REAL NOT NULL DEFAULT 90.0,
    rate_limit_per_min INTEGER NOT NULL DEFAULT 30,
    require_https_in_prod INTEGER NOT NULL DEFAULT 1,
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


# ==============================================================================
# 2. MÃ HÓA CHUẨN AES-256-GCM (cryptography ưu tiên -> OpenSSL 3.x libcrypto)
# ==============================================================================
class VaultCryptoError(RuntimeError):
    """Lỗi mã hóa / giải mã hoặc toàn vẹn thẻ xác thực AEAD."""


class _OpenSSLAes256Gcm:
    """Wrapper AES-256-GCM gọi trực tiếp thư viện chuẩn OpenSSL `libcrypto` (EVP_aes_256_gcm)."""

    EVP_CTRL_GCM_SET_IVLEN = 0x9
    EVP_CTRL_GCM_GET_TAG = 0x10
    EVP_CTRL_GCM_SET_TAG = 0x11

    def __init__(self) -> None:
        self._lib = self._load_libcrypto()
        self._setup_signatures()

    @staticmethod
    def _load_libcrypto() -> ctypes.CDLL:
        candidates: list[str] = []
        if os.name == "nt":
            py_dir = Path(sys.executable).resolve().parent
            for p in (
                py_dir / "libcrypto-3.dll",
                py_dir / "libcrypto-3-x64.dll",
                py_dir / "DLLs" / "libcrypto-3.dll",
                Path(sys.prefix) / "DLLs" / "libcrypto-3.dll",
                Path(sys.prefix) / "lib" / "libcrypto-3.dll",
            ):
                if p.is_file():
                    candidates.append(str(p))
            for found in py_dir.glob("python-core-*/lib/libcrypto*.dll"):
                candidates.append(str(found))
            candidates.extend(["libcrypto-3-x64.dll", "libcrypto-3.dll", "libcrypto-1_1-x64.dll"])
        else:
            found_u = ctypes.util.find_library("crypto")
            if found_u:
                candidates.append(found_u)
            candidates.extend(["libcrypto.so.3", "libcrypto.so.1.1", "libcrypto.dylib"])
        for c in candidates:
            try:
                lib = ctypes.CDLL(c)
                if hasattr(lib, "EVP_aes_256_gcm") and hasattr(lib, "EVP_CIPHER_CTX_new"):
                    return lib
            except OSError:
                continue
        raise VaultCryptoError("Không tìm thấy thư viện OpenSSL libcrypto hỗ trợ EVP_aes_256_gcm")

    def _setup_signatures(self) -> None:
        lib = self._lib
        lib.EVP_CIPHER_CTX_new.restype = ctypes.c_void_p
        lib.EVP_CIPHER_CTX_new.argtypes = []
        lib.EVP_CIPHER_CTX_free.restype = None
        lib.EVP_CIPHER_CTX_free.argtypes = [ctypes.c_void_p]
        lib.EVP_aes_256_gcm.restype = ctypes.c_void_p
        lib.EVP_aes_256_gcm.argtypes = []
        lib.EVP_EncryptInit_ex.restype = ctypes.c_int
        lib.EVP_EncryptInit_ex.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
        lib.EVP_DecryptInit_ex.restype = ctypes.c_int
        lib.EVP_DecryptInit_ex.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
        lib.EVP_CIPHER_CTX_ctrl.restype = ctypes.c_int
        lib.EVP_CIPHER_CTX_ctrl.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
        lib.EVP_EncryptUpdate.restype = ctypes.c_int
        lib.EVP_EncryptUpdate.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int), ctypes.c_char_p, ctypes.c_int]
        lib.EVP_EncryptFinal_ex.restype = ctypes.c_int
        lib.EVP_EncryptFinal_ex.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int)]
        lib.EVP_DecryptUpdate.restype = ctypes.c_int
        lib.EVP_DecryptUpdate.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int), ctypes.c_char_p, ctypes.c_int]
        lib.EVP_DecryptFinal_ex.restype = ctypes.c_int
        lib.EVP_DecryptFinal_ex.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int)]

    def encrypt(self, key: bytes, nonce: bytes, plaintext: bytes, aad: bytes) -> tuple[bytes, bytes]:
        if len(key) != 32 or len(nonce) != 12:
            raise VaultCryptoError("AES-256-GCM yêu cầu khóa 32 byte và nonce 12 byte")
        ctx = self._lib.EVP_CIPHER_CTX_new()
        if not ctx:
            raise VaultCryptoError("EVP_CIPHER_CTX_new thất bại")
        try:
            cipher = self._lib.EVP_aes_256_gcm()
            if self._lib.EVP_EncryptInit_ex(ctx, cipher, None, None, None) != 1:
                raise VaultCryptoError("EVP_EncryptInit_ex(cipher) thất bại")
            if self._lib.EVP_CIPHER_CTX_ctrl(ctx, self.EVP_CTRL_GCM_SET_IVLEN, len(nonce), None) != 1:
                raise VaultCryptoError("SET_IVLEN thất bại")
            if self._lib.EVP_EncryptInit_ex(ctx, None, None, key, nonce) != 1:
                raise VaultCryptoError("EVP_EncryptInit_ex(key/iv) thất bại")
            out_len = ctypes.c_int(0)
            if aad:
                if self._lib.EVP_EncryptUpdate(ctx, None, ctypes.byref(out_len), aad, len(aad)) != 1:
                    raise VaultCryptoError("EVP_EncryptUpdate(AAD) thất bại")
            out_buf = ctypes.create_string_buffer(len(plaintext) + 16)
            if plaintext:
                if self._lib.EVP_EncryptUpdate(ctx, out_buf, ctypes.byref(out_len), plaintext, len(plaintext)) != 1:
                    raise VaultCryptoError("EVP_EncryptUpdate(plaintext) thất bại")
                ct_len = out_len.value
            else:
                ct_len = 0
            fin_buf = ctypes.create_string_buffer(16)
            fin_len = ctypes.c_int(0)
            if self._lib.EVP_EncryptFinal_ex(ctx, fin_buf, ctypes.byref(fin_len)) != 1:
                raise VaultCryptoError("EVP_EncryptFinal_ex thất bại")
            tag_buf = ctypes.create_string_buffer(16)
            if self._lib.EVP_CIPHER_CTX_ctrl(ctx, self.EVP_CTRL_GCM_GET_TAG, 16, tag_buf) != 1:
                raise VaultCryptoError("GET_TAG thất bại")
            return out_buf.raw[:ct_len] + fin_buf.raw[:fin_len.value], tag_buf.raw[:16]
        finally:
            self._lib.EVP_CIPHER_CTX_free(ctx)

    def decrypt(self, key: bytes, nonce: bytes, ciphertext: bytes, tag: bytes, aad: bytes) -> bytes:
        if len(key) != 32 or len(nonce) != 12 or len(tag) != 16:
            raise VaultCryptoError("Tham số AES-256-GCM không hợp lệ")
        ctx = self._lib.EVP_CIPHER_CTX_new()
        if not ctx:
            raise VaultCryptoError("EVP_CIPHER_CTX_new thất bại")
        try:
            cipher = self._lib.EVP_aes_256_gcm()
            if self._lib.EVP_DecryptInit_ex(ctx, cipher, None, None, None) != 1:
                raise VaultCryptoError("EVP_DecryptInit_ex(cipher) thất bại")
            if self._lib.EVP_CIPHER_CTX_ctrl(ctx, self.EVP_CTRL_GCM_SET_IVLEN, len(nonce), None) != 1:
                raise VaultCryptoError("SET_IVLEN thất bại")
            if self._lib.EVP_DecryptInit_ex(ctx, None, None, key, nonce) != 1:
                raise VaultCryptoError("EVP_DecryptInit_ex(key/iv) thất bại")
            out_len = ctypes.c_int(0)
            if aad:
                if self._lib.EVP_DecryptUpdate(ctx, None, ctypes.byref(out_len), aad, len(aad)) != 1:
                    raise VaultCryptoError("EVP_DecryptUpdate(AAD) thất bại")
            out_buf = ctypes.create_string_buffer(len(ciphertext) + 16)
            if ciphertext:
                if self._lib.EVP_DecryptUpdate(ctx, out_buf, ctypes.byref(out_len), ciphertext, len(ciphertext)) != 1:
                    raise VaultCryptoError("EVP_DecryptUpdate(ciphertext) thất bại")
                pt_len = out_len.value
            else:
                pt_len = 0
            tag_buf = ctypes.create_string_buffer(tag, 16)
            if self._lib.EVP_CIPHER_CTX_ctrl(ctx, self.EVP_CTRL_GCM_SET_TAG, 16, tag_buf) != 1:
                raise VaultCryptoError("SET_TAG thất bại")
            fin_buf = ctypes.create_string_buffer(16)
            fin_len = ctypes.c_int(0)
            if self._lib.EVP_DecryptFinal_ex(ctx, fin_buf, ctypes.byref(fin_len)) != 1:
                raise VaultCryptoError("Xác thực AEAD tag thất bại — dữ liệu mã hóa hoặc khóa chủ không khớp")
            return out_buf.raw[:pt_len] + fin_buf.raw[:fin_len.value]
        finally:
            self._lib.EVP_CIPHER_CTX_free(ctx)


class CredentialVault:
    """Kho mã hóa API Key cá nhân dùng AES-256-GCM (ưu tiên `cryptography.AESGCM`, kế tiếp OpenSSL `libcrypto`).

    Quản lý khóa hạ tầng độc lập hoàn toàn với API Key của người dùng:
    - Production: BẮT BUỘC khai báo `EW_AI_VAULT_MASTER_KEY` hoặc `EW_AI_VAULT_KEY_FILE` (fail-closed).
    - Local/Demo: Tự sinh tệp khóa ngẫu nhiên CSPRNG ngoài DB (`<state_dir>/.ew_ai_vault.key`, quyền 0600).
    """

    def __init__(self, *, state_dir: str | Path | None = None, production_mode: bool = False, master_key_override: bytes | None = None, allow_ephemeral_key_in_prod: bool = False) -> None:
        self.production_mode = bool(production_mode)
        self.allow_ephemeral_key_in_prod = bool(allow_ephemeral_key_in_prod)
        self.backend_name, self._encryptor = self._init_backend()
        self._key_version = 1
        self._master_key: bytes | None = master_key_override if master_key_override is not None else self._load_or_init_master_key(state_dir)
        if self._master_key is not None and len(self._master_key) != 32:
            raise VaultCryptoError("Master key phải có độ dài chính xác 32 byte (AES-256)")

    @staticmethod
    def _init_backend() -> tuple[str, Any]:
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # type: ignore[import-not-found]
            return "cryptography_aes256_gcm", AESGCM
        except ImportError:
            ossl = _OpenSSLAes256Gcm()
            return "openssl_libcrypto_aes256_gcm", ossl

    @staticmethod
    def _derive_32b_key(raw_secret: str) -> bytes:
        s = raw_secret.strip()
        try:
            dec = base64.urlsafe_b64decode(s.encode("ascii"))
            if len(dec) == 32:
                return dec
        except Exception:
            pass
        if len(s) == 64 and re.fullmatch(r"[0-9a-fA-F]{64}", s):
            return bytes.fromhex(s)
        # PBKDF2-HMAC-SHA256 tiêu chuẩn (200.000 vòng) cho passphrase hạ tầng
        return hashlib.pbkdf2_hmac("sha256", s.encode("utf-8"), b"ew_ai_vault_master_kdf_v1", 200_000, dklen=32)

    def _load_or_init_master_key(self, state_dir: str | Path | None) -> bytes | None:
        env_key = os.environ.get("EW_AI_VAULT_MASTER_KEY", "").strip()
        if env_key:
            return self._derive_32b_key(env_key)
        key_file_env = os.environ.get("EW_AI_VAULT_KEY_FILE", "").strip()
        if key_file_env:
            kf = Path(key_file_env)
            if not kf.is_file():
                raise VaultCryptoError(f"Không tìm thấy tệp khóa hạ tầng EW_AI_VAULT_KEY_FILE: {kf}")
            return self._derive_32b_key(kf.read_text(encoding="utf-8").strip())
        if self.production_mode and not self.allow_ephemeral_key_in_prod:
            # Fail-closed: KHÔNG sinh khóa tạm trên Production; mọi thao tác mã hóa/giải mã sẽ bị từ chối cứng
            return None
        # Local/Demo: tách riêng tệp khóa khỏi DB SQLite
        if state_dir:
            kf = Path(state_dir) / ".ew_ai_vault.key"
            kf.parent.mkdir(parents=True, exist_ok=True)
            if kf.is_file():
                return self._derive_32b_key(kf.read_text(encoding="utf-8").strip())
            gen = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
            kf.write_text(gen, encoding="utf-8")
            try:
                os.chmod(kf, 0o600)
            except OSError:
                pass
            return self._derive_32b_key(gen)
        # In-memory ephemerally isolated key (chỉ dùng cho unit test in-memory)
        return secrets.token_bytes(32)

    @staticmethod
    def make_key_hint(secret_value: str) -> str:
        s = str(secret_value or "").strip()
        if not s:
            return "(không cần key)"
        if len(s) <= 8:
            return "****" + s[-2:]
        return f"{s[:3]}…{s[-4:]}"

    def _require_master_key(self) -> bytes:
        if self._master_key is None or len(self._master_key) != 32:
            raise VaultCryptoError(
                "Chế độ production bắt buộc cấu hình khóa hạ tầng độc lập EW_AI_VAULT_MASTER_KEY hoặc EW_AI_VAULT_KEY_FILE"
            )
        return self._master_key

    def encrypt_secret(self, *, owner_user_id: str, credential_ref_id: str, secret_value: str) -> dict[str, Any]:
        mk = self._require_master_key()
        nonce = secrets.token_bytes(12)
        aad_bytes = f"{owner_user_id}:{credential_ref_id}:v{self._key_version}".encode("utf-8")
        pt = str(secret_value).encode("utf-8")
        if self.backend_name == "cryptography_aes256_gcm":
            ct_plus_tag = self._encryptor(mk).encrypt(nonce, pt, aad_bytes)
            ct, tag = ct_plus_tag[:-16], ct_plus_tag[-16:]
        else:
            ct, tag = self._encryptor.encrypt(mk, nonce, pt, aad_bytes)
        return {
            "credential_ref_id": credential_ref_id,
            "owner_user_id": owner_user_id,
            "key_hint": self.make_key_hint(secret_value),
            "crypto_backend": self.backend_name,
            "key_version": self._key_version,
            "nonce_b64": base64.b64encode(nonce).decode("ascii"),
            "ciphertext_b64": base64.b64encode(ct).decode("ascii"),
            "tag_b64": base64.b64encode(tag).decode("ascii"),
            "aad_hash": hashlib.sha256(aad_bytes).hexdigest(),
        }

    def decrypt_secret(self, record: dict[str, Any], *, expected_owner_user_id: str) -> str:
        mk = self._require_master_key()
        if record.get("revoked_at"):
            raise VaultCryptoError("Credential đã bị thu hồi")
        if str(record.get("owner_user_id")) != str(expected_owner_user_id):
            raise VaultCryptoError("Từ chối giải mã credential không thuộc sở hữu của người dùng hiện tại")
        nonce = base64.b64decode(record["nonce_b64"])
        ct = base64.b64decode(record["ciphertext_b64"])
        tag = base64.b64decode(record["tag_b64"])
        aad_bytes = f"{expected_owner_user_id}:{record['credential_ref_id']}:v{record['key_version']}".encode("utf-8")
        if not hmac.compare_digest(hashlib.sha256(aad_bytes).hexdigest(), str(record["aad_hash"])):
            raise VaultCryptoError("AAD hash không khớp — nghi ngờ giả mạo bản ghi credential")
        if self.backend_name == "cryptography_aes256_gcm":
            from cryptography.exceptions import InvalidTag
            try:
                pt = self._encryptor(mk).decrypt(nonce, ct + tag, aad_bytes)
            except InvalidTag as exc:
                raise VaultCryptoError("Không giải mã được: khóa chủ khác khóa lúc lưu, hoặc bản ghi đã bị sửa") from exc
        else:
            pt = self._encryptor.decrypt(mk, nonce, ct, tag, aad_bytes)
        return pt.decode("utf-8")


# ==============================================================================
# 3. SỔ ĐĂNG KÝ 11 NHÀ CUNG CẤP CHÍNH + 4 MỞ RỘNG (Agent 3)
# ==============================================================================
SELF_HOSTED_NOTE_VI = (
    "Máy chủ của hệ thống gọi tới địa chỉ này, không phải trình duyệt của bạn. "
    "localhost và 127.0.0.1 là chính máy chủ đó."
)

PROVIDER_REGISTRY: dict[str, dict[str, Any]] = {
    "openai": {
        "provider_id": "openai",
        "display_name": "OpenAI",
        "category": "cloud",
        "protocol": "openai_chat",
        "auth_method": "bearer_header",
        "requires_api_key": True,
        "default_endpoint": "https://api.openai.com/v1",
        "default_allowed_hosts": ["api.openai.com"],
        "allow_custom_endpoint_default": False,
        "model_discovery_supported": True,
        "streaming_supported": True,
        "token_usage_supported": True,
        "structured_output_supported": True,
        "default_timeout_s": 45.0,
        "is_self_hosted": False,
        "self_hosted_note_vi": "",
        "status": "SUPPORTED",
        "cost_notice_vi": "Gọi API OpenAI có thể phát sinh chi phí token theo biểu phí tài khoản của bạn.",
    },
    "gemini": {
        "provider_id": "gemini",
        "display_name": "Google Gemini",
        "category": "cloud",
        "protocol": "gemini_rest",
        "auth_method": "x_goog_api_key_header",
        "requires_api_key": True,
        "default_endpoint": "https://generativelanguage.googleapis.com/v1beta",
        "default_allowed_hosts": ["generativelanguage.googleapis.com"],
        "allow_custom_endpoint_default": False,
        "model_discovery_supported": True,
        "streaming_supported": True,
        "token_usage_supported": True,
        "structured_output_supported": True,
        "default_timeout_s": 45.0,
        "is_self_hosted": False,
        "self_hosted_note_vi": "",
        "status": "SUPPORTED",
        "cost_notice_vi": "Gọi Google Gemini API sử dụng quota/billing gắn với API Key cá nhân của bạn.",
    },
    "anthropic": {
        "provider_id": "anthropic",
        "display_name": "Anthropic Claude",
        "category": "cloud",
        "protocol": "anthropic_messages",
        "auth_method": "x_api_key_header",
        "requires_api_key": True,
        "default_endpoint": "https://api.anthropic.com/v1",
        "default_allowed_hosts": ["api.anthropic.com"],
        "allow_custom_endpoint_default": False,
        "model_discovery_supported": True,
        "streaming_supported": True,
        "token_usage_supported": True,
        "structured_output_supported": True,
        "default_timeout_s": 45.0,
        "is_self_hosted": False,
        "self_hosted_note_vi": "",
        "status": "SUPPORTED",
        "cost_notice_vi": "Gọi Anthropic Claude API phát sinh chi phí token trên tài khoản Anthropic của bạn.",
    },
    "deepseek": {
        "provider_id": "deepseek",
        "display_name": "DeepSeek",
        "category": "cloud",
        "protocol": "openai_chat",
        "auth_method": "bearer_header",
        "requires_api_key": True,
        "default_endpoint": "https://api.deepseek.com/v1",
        "default_allowed_hosts": ["api.deepseek.com"],
        "allow_custom_endpoint_default": False,
        "model_discovery_supported": True,
        "streaming_supported": True,
        "token_usage_supported": True,
        "structured_output_supported": True,
        "default_timeout_s": 45.0,
        "is_self_hosted": False,
        "self_hosted_note_vi": "",
        "status": "SUPPORTED",
        "cost_notice_vi": "Gọi DeepSeek API sử dụng số dư token cá nhân của bạn.",
    },
    "openrouter": {
        "provider_id": "openrouter",
        "display_name": "OpenRouter",
        "category": "cloud",
        "protocol": "openai_chat",
        "auth_method": "bearer_header",
        "requires_api_key": True,
        "default_endpoint": "https://openrouter.ai/api/v1",
        "default_allowed_hosts": ["openrouter.ai"],
        "allow_custom_endpoint_default": False,
        "model_discovery_supported": True,
        "streaming_supported": True,
        "token_usage_supported": True,
        "structured_output_supported": True,
        "default_timeout_s": 45.0,
        "is_self_hosted": False,
        "self_hosted_note_vi": "",
        "status": "SUPPORTED",
        "cost_notice_vi": "OpenRouter tính phí theo model được chọn trên tài khoản OpenRouter của bạn.",
    },
    "ollama": {
        "provider_id": "ollama",
        "display_name": "Ollama (Self-Hosted)",
        "category": "self_hosted",
        "protocol": "ollama_chat",
        "auth_method": "optional_bearer",
        "requires_api_key": False,
        "default_endpoint": "http://127.0.0.1:11434",
        "default_allowed_hosts": ["127.0.0.1", "localhost"],
        "allow_custom_endpoint_default": True,
        "model_discovery_supported": True,
        "streaming_supported": True,
        "token_usage_supported": True,
        "structured_output_supported": True,
        "default_timeout_s": 60.0,
        "is_self_hosted": True,
        "self_hosted_note_vi": SELF_HOSTED_NOTE_VI,
        "status": "SUPPORTED",
        "cost_notice_vi": "Chạy trên hạ tầng Ollama nội bộ (không tính phí cloud, phụ thuộc tài nguyên GPU/CPU server).",
    },
    "lmstudio": {
        "provider_id": "lmstudio",
        "display_name": "LM Studio (Self-Hosted)",
        "category": "self_hosted",
        "protocol": "openai_chat",
        "auth_method": "optional_bearer",
        "requires_api_key": False,
        "default_endpoint": "http://127.0.0.1:1234/v1",
        "default_allowed_hosts": ["127.0.0.1", "localhost"],
        "allow_custom_endpoint_default": True,
        "model_discovery_supported": True,
        "streaming_supported": True,
        "token_usage_supported": True,
        "structured_output_supported": True,
        "default_timeout_s": 60.0,
        "is_self_hosted": True,
        "self_hosted_note_vi": SELF_HOSTED_NOTE_VI,
        "status": "SUPPORTED",
        "cost_notice_vi": "Chạy trên LM Studio nội bộ.",
    },
    "vllm": {
        "provider_id": "vllm",
        "display_name": "vLLM (Self-Hosted)",
        "category": "self_hosted",
        "protocol": "openai_chat",
        "auth_method": "optional_bearer",
        "requires_api_key": False,
        "default_endpoint": "http://127.0.0.1:8000/v1",
        "default_allowed_hosts": ["127.0.0.1", "localhost"],
        "allow_custom_endpoint_default": True,
        "model_discovery_supported": True,
        "streaming_supported": True,
        "token_usage_supported": True,
        "structured_output_supported": True,
        "default_timeout_s": 60.0,
        "is_self_hosted": True,
        "self_hosted_note_vi": SELF_HOSTED_NOTE_VI,
        "status": "SUPPORTED",
        "cost_notice_vi": "Chạy trên máy chủ vLLM nội bộ.",
    },
    "litellm": {
        "provider_id": "litellm",
        "display_name": "LiteLLM Proxy",
        "category": "self_hosted",
        "protocol": "openai_chat",
        "auth_method": "bearer_header",
        "requires_api_key": False,
        "default_endpoint": "http://127.0.0.1:4000/v1",
        "default_allowed_hosts": ["127.0.0.1", "localhost"],
        "allow_custom_endpoint_default": True,
        "model_discovery_supported": True,
        "streaming_supported": True,
        "token_usage_supported": True,
        "structured_output_supported": True,
        "default_timeout_s": 60.0,
        "is_self_hosted": True,
        "self_hosted_note_vi": SELF_HOSTED_NOTE_VI,
        "status": "SUPPORTED",
        "cost_notice_vi": "Định tuyến qua LiteLLM Proxy (chi phí tùy thuộc model đích phía sau proxy).",
    },
    "openai_compatible": {
        "provider_id": "openai_compatible",
        "display_name": "OpenAI-Compatible Custom Endpoint",
        "category": "enterprise",
        "protocol": "openai_chat",
        "auth_method": "optional_bearer",
        "requires_api_key": False,
        "default_endpoint": "",
        "default_allowed_hosts": ["127.0.0.1", "localhost"],
        "allow_custom_endpoint_default": True,
        "model_discovery_supported": True,
        "streaming_supported": True,
        "token_usage_supported": True,
        "structured_output_supported": True,
        "default_timeout_s": 45.0,
        "is_self_hosted": True,
        "self_hosted_note_vi": SELF_HOSTED_NOTE_VI,
        "status": "SUPPORTED",
        "cost_notice_vi": "Tùy theo chính sách của endpoint tương thích OpenAI bạn khai báo.",
    },
    "internal_enterprise_gateway": {
        "provider_id": "internal_enterprise_gateway",
        "display_name": "Internal Enterprise AI Gateway",
        "category": "enterprise",
        "protocol": "openai_chat",
        "auth_method": "bearer_header",
        "requires_api_key": False,
        "default_endpoint": "",
        "default_allowed_hosts": ["127.0.0.1", "localhost"],
        "allow_custom_endpoint_default": True,
        "model_discovery_supported": True,
        "streaming_supported": True,
        "token_usage_supported": True,
        "structured_output_supported": True,
        "default_timeout_s": 45.0,
        "is_self_hosted": True,
        "self_hosted_note_vi": SELF_HOSTED_NOTE_VI,
        "status": "SUPPORTED",
        "cost_notice_vi": "Gọi AI Gateway nội bộ doanh nghiệp theo allowlist quản trị.",
    },
    # 4 extension mở rộng có sẵn khung đặc tả (chưa bật mặc định cho tới khi triển khai signer chuyên biệt)
    "azure_openai": {
        "provider_id": "azure_openai",
        "display_name": "Azure OpenAI (Extension Ready)",
        "category": "extension",
        "protocol": "azure_openai_ext",
        "auth_method": "api_key_header",
        "requires_api_key": True,
        "default_endpoint": "https://<resource>.openai.azure.com/openai/deployments/<deployment>",
        "default_allowed_hosts": [],
        "allow_custom_endpoint_default": True,
        "model_discovery_supported": False,
        "streaming_supported": True,
        "token_usage_supported": True,
        "structured_output_supported": True,
        "default_timeout_s": 45.0,
        "is_self_hosted": False,
        "self_hosted_note_vi": "Khung mở rộng sẵn sàng — cần khai báo deployment endpoint và api-version khi triển khai.",
        "status": "PLANNED_EXTENSION",
        "cost_notice_vi": "Theo đăng ký Azure OpenAI doanh nghiệp.",
    },
    "aws_bedrock": {
        "provider_id": "aws_bedrock",
        "display_name": "AWS Bedrock (Extension Ready)",
        "category": "extension",
        "protocol": "aws_bedrock_ext",
        "auth_method": "aws_sigv4",
        "requires_api_key": True,
        "default_endpoint": "https://bedrock-runtime.<region>.amazonaws.com",
        "default_allowed_hosts": [],
        "allow_custom_endpoint_default": True,
        "model_discovery_supported": False,
        "streaming_supported": True,
        "token_usage_supported": True,
        "structured_output_supported": True,
        "default_timeout_s": 45.0,
        "is_self_hosted": False,
        "self_hosted_note_vi": "Khung mở rộng sẵn sàng — cần AWS SigV4 signer / IAM role trên máy chủ.",
        "status": "PLANNED_EXTENSION",
        "cost_notice_vi": "Theo biểu phí AWS Bedrock.",
    },
    "vertex_ai": {
        "provider_id": "vertex_ai",
        "display_name": "Google Vertex AI (Extension Ready)",
        "category": "extension",
        "protocol": "vertex_ai_ext",
        "auth_method": "gcp_oauth2",
        "requires_api_key": True,
        "default_endpoint": "https://<region>-aiplatform.googleapis.com/v1",
        "default_allowed_hosts": [],
        "allow_custom_endpoint_default": True,
        "model_discovery_supported": False,
        "streaming_supported": True,
        "token_usage_supported": True,
        "structured_output_supported": True,
        "default_timeout_s": 45.0,
        "is_self_hosted": False,
        "self_hosted_note_vi": "Khung mở rộng sẵn sàng — cần OAuth2/Workload Identity trên máy chủ GCP.",
        "status": "PLANNED_EXTENSION",
        "cost_notice_vi": "Theo biểu phí Google Cloud Vertex AI.",
    },
    "mistral": {
        "provider_id": "mistral",
        "display_name": "Mistral AI (Extension Ready)",
        "category": "extension",
        "protocol": "openai_chat",
        "auth_method": "bearer_header",
        "requires_api_key": True,
        "default_endpoint": "https://api.mistral.ai/v1",
        "default_allowed_hosts": ["api.mistral.ai"],
        "allow_custom_endpoint_default": False,
        "model_discovery_supported": True,
        "streaming_supported": True,
        "token_usage_supported": True,
        "structured_output_supported": True,
        "default_timeout_s": 45.0,
        "is_self_hosted": False,
        "self_hosted_note_vi": "Khung mở rộng tương thích OpenAI sẵn sàng kích hoạt qua policy.",
        "status": "PLANNED_EXTENSION",
        "cost_notice_vi": "Theo biểu phí Mistral AI.",
    },
}


# giao thức -> nhà cung cấp có sẵn lấy làm khuôn cho nhà cung cấp thêm tay
CUSTOM_TEMPLATES = {"openai_chat": "openai_compatible", "anthropic_messages": "anthropic", "gemini_rest": "gemini", "ollama_chat": "ollama"}


def set_custom_providers(rows: list[dict[str, Any]]) -> None:
    """DEC-82: nạp lại nhà cung cấp quản trị viên thêm tay từ CSDL vào danh mục."""
    # ponytail: danh mục nằm trong tiến trình web duy nhất (R-21); nhiều tiến trình thì phải đọc lại theo từng yêu cầu
    for pid in [k for k, v in PROVIDER_REGISTRY.items() if v.get("custom")]:
        del PROVIDER_REGISTRY[pid]
    for r in rows:
        host = urllib.parse.urlsplit(r["endpoint_url"]).hostname or ""
        PROVIDER_REGISTRY[r["provider_id"]] = {
            **PROVIDER_REGISTRY[CUSTOM_TEMPLATES[r["protocol"]]], "provider_id": r["provider_id"], "display_name": r["display_name"], "category": "enterprise",
            "default_endpoint": r["endpoint_url"], "default_allowed_hosts": [host], "allow_custom_endpoint_default": False,
            "requires_api_key": bool(r["requires_api_key"]), "is_self_hosted": False, "self_hosted_note_vi": "", "cost_notice_vi": "", "custom": True,
        }


def list_providers() -> list[dict[str, Any]]:
    return [dict(v) for v in PROVIDER_REGISTRY.values()]


# ==============================================================================
# 4. CHỐNG SSRF, CHẶN REDIRECT, LÀM SẠCH LỖI & RATE LIMITER (Agent 4)
# ==============================================================================
BLOCKED_METADATA_IPS = {
    "169.254.169.254",
    "169.254.170.2",
    "100.100.100.200",
    "0.0.0.0",
    "::",
    "fd00:ec2::254",
}

SECRET_LEAK_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9._\-]{8,}|sk-[A-Za-z0-9_\-]{8,}|AIza[A-Za-z0-9_\-]{12,}|x-api-key[\"':\s=]+[A-Za-z0-9._\-]{6,})",
    re.IGNORECASE,
)


def sanitize_error_text(text: str, secret_values: list[str] | None = None) -> str:
    """Làm sạch tuyệt đối mọi dấu vết API Key / Authorization header trước khi lưu log hoặc trả UI."""
    clean = str(text or "").strip()
    for sec in (secret_values or []):
        if sec and len(sec) >= 4:
            clean = clean.replace(sec, "[REDACTED_KEY]")
    clean = SECRET_LEAK_RE.sub("[REDACTED_SECRET]", clean)
    return clean[:500]


class LLMProviderError(RuntimeError):
    def __init__(self, error_code: str, message: str, *, http_status: int = 502, request_id: str | None = None, latency_ms: float | None = None) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.http_status = http_status
        self.request_id = request_id
        self.latency_ms = latency_ms


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Chặn cứng mọi HTTP 3xx redirect nhằm phòng ngừa SSRF bypass allowlist."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        try:
            if fp is not None:
                fp.close()
        except Exception:
            pass
        raise LLMProviderError(
            "POLICY_BLOCKED",
            f"Từ chối chuyển hướng HTTP {code} sang đích không được ủy quyền (chống SSRF)",
            http_status=403,
        )


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler())


def _is_ip_blocked_metadata(ip_str: str) -> bool:
    if ip_str in BLOCKED_METADATA_IPS:
        return True
    try:
        ip_obj = ipaddress.ip_address(ip_str)
        return bool(ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified)
    except ValueError:
        return False


# Mô hình có suy luận thường tiêu hết giới hạn token trước khi viết câu trả lời, nên nói rõ chỗ cần tăng.
EMPTY_REPLY_VI = "Mô hình không trả lời nội dung nào. Nếu là mô hình có suy luận, hãy tăng số token tối đa trong phần Cấu hình AI rồi hỏi lại."


def endpoint_routes(base, protocol, model_id="", stream=False):
    """Dùng chung cho xem trước, tải model và suy luận."""
    if protocol == "ollama_chat":
        return base + "/api/tags", base + "/api/chat"
    if protocol == "gemini_rest":
        action = "streamGenerateContent?alt=sse" if stream else "generateContent"
        chat = f"{base}/models/{urllib.parse.quote(model_id, safe='')}:{action}"
    else:
        chat = base + ("/messages" if protocol == "anthropic_messages" else "/chat/completions")
    return base + "/models", chat


def endpoint_base(raw, protocol):
    try:
        parsed = urllib.parse.urlsplit(raw)
        host = parsed.hostname
        if (not host or parsed.scheme not in ("http", "https") or parsed.port == 0
                or parsed.netloc.endswith(":") or parsed.username is not None
                or len(raw) > 2048 or any(c in "?#;" or ord(c) <= 32 or ord(c) in (92, 127) for c in raw)
                or not re.fullmatch(r"[a-z0-9.:-]+", host)):
            raise ValueError()
    except ValueError:
        raise LLMProviderError("POLICY_BLOCKED", "Kiểm tra URL HTTP(S), tên máy và cổng. Không nhập khóa, thông tin đăng nhập hoặc tham số trong URL.", http_status=400) from None
    path = parsed.path.rstrip("/")
    suffixes = endpoint_routes("", protocol)
    if protocol == "gemini_rest":
        path = re.sub(r"/models/[^/]+:(?:streamGenerateContent|generateContent)$", "", path)
        suffixes = ("/models",)
    for suffix in suffixes:
        if path.endswith(suffix):
            path = path[:-len(suffix)].rstrip("/")
            break
    if any(path.endswith(x) for x in ("/chat/completions", "/messages", "/api/chat", "/api/tags", "/models")):
        raise LLMProviderError("POLICY_BLOCKED", "Đường dẫn API bị lặp hoặc sai giao thức. Hãy nhập URL gốc.", http_status=400)
    return parsed.scheme + "://" + parsed.netloc + path


def validate_provider_endpoint(
    url: str,
    *,
    provider_id: str,
    policy: dict[str, Any],
    production_mode: bool = False,
) -> str:
    """Kiểm tra chặt chẽ URL endpoint theo chính sách nhà cung cấp & chống SSRF."""
    if not policy.get("allowed", True):
        raise LLMProviderError("POLICY_BLOCKED", f"Nhà cung cấp '{provider_id}' đang bị tắt trong chính sách quản trị", http_status=403)
    raw = str(url or "").strip()
    if not raw:
        raise LLMProviderError("AI_NOT_CONFIGURED", "Chưa khai báo địa chỉ Endpoint cho kết nối AI", http_status=400)
    raw = endpoint_base(raw, PROVIDER_REGISTRY[provider_id]["protocol"])
    parsed = urllib.parse.urlparse(raw)
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    if scheme not in ("http", "https") or not host:
        raise LLMProviderError("POLICY_BLOCKED", "Endpoint phải dùng giao thức http:// hoặc https:// và có hostname hợp lệ", http_status=400)
    if parsed.username or parsed.password:
        raise LLMProviderError("POLICY_BLOCKED", "Cấm nhúng username/password trực tiếp trong URL endpoint", http_status=400)
    if scheme != "https" and re.search(r"[.][a-z]{2,}$", host):
        raise LLMProviderError("POLICY_BLOCKED", "Tên miền dịch vụ AI cần dùng HTTPS.", http_status=403)
    if production_mode and policy.get("require_https_in_prod", True) and scheme != "https":
        raise LLMProviderError("POLICY_BLOCKED", "Môi trường Production bắt buộc dùng HTTPS cho kết nối AI", http_status=403)

    # Chặn tuyệt đối địa chỉ metadata đám mây & link-local (kể cả khi viết dạng IP trực tiếp)
    if _is_ip_blocked_metadata(host) or host in ("metadata.google.internal", "metadata"):
        raise LLMProviderError("POLICY_BLOCKED", f"Chặn địa chỉ metadata/link-local '{host}' (chống SSRF)", http_status=403)

    allow_hosts = {h.strip().lower() for h in str(policy.get("allowed_hosts_csv") or "").split(",") if h.strip()}
    spec = PROVIDER_REGISTRY.get(provider_id) or {}
    default_hosts = {h.lower() for h in (spec.get("default_allowed_hosts") or [])}
    effective_allow = allow_hosts if allow_hosts else default_hosts

    if not policy.get("allow_custom_endpoints", False) and host not in default_hosts:
        raise LLMProviderError(
            "POLICY_BLOCKED",
            f"Host '{host}' không thuộc allowlist {sorted(default_hosts)} của nhà cung cấp '{provider_id}'",
            http_status=403,
        )
    if host not in effective_allow:
        raise LLMProviderError(
            "POLICY_BLOCKED",
            f"Host '{host}' không thuộc allowlist quản trị {sorted(effective_allow)}",
            http_status=403,
        )

    # Nếu host là IP trực tiếp (không nằm trong allowlist quản trị rõ ràng) -> chặn private/loopback với cloud provider
    try:
        ip_direct = ipaddress.ip_address(host)
        if not spec.get("is_self_hosted", False) and (ip_direct.is_private or ip_direct.is_loopback) and host not in allow_hosts:
            raise LLMProviderError("POLICY_BLOCKED", f"Chặn IP nội bộ '{host}' cho nhà cung cấp cloud '{provider_id}' (chống SSRF)", http_status=403)
    except ValueError:
        pass

    return raw.rstrip("/")


class SlidingWindowRateLimiter:
    """Giới hạn tần suất gọi LLM theo từng người dùng (chống lạm dụng/chi phí đột biến)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def check_and_record(self, user_id: str, limit_per_min: int) -> None:
        if limit_per_min <= 0:
            return
        now = time.monotonic()
        with self._lock:
            q = self._buckets.setdefault(user_id, deque())
            while q and now - q[0] > 60.0:
                q.popleft()
            if len(q) >= limit_per_min:
                raise LLMProviderError(
                    "RATE_LIMITED",
                    f"Vượt giới hạn tốc độ gọi AI cá nhân ({limit_per_min} lượt/phút). Vui lòng thử lại sau ít phút.",
                    http_status=429,
                )
            q.append(now)


# ==============================================================================
# 5. ADAPTER GỌI API THẬT ĐA NHÀ CUNG CẤP (Models Discovery + Chat + SSE Stream)
# ==============================================================================
def _map_http_error(exc: urllib.error.HTTPError, *, secret_values: list[str], latency_ms: float) -> LLMProviderError:
    code = int(getattr(exc, "code", 502) or 502)
    req_id = exc.headers.get("x-request-id") or exc.headers.get("request-id") or exc.headers.get("anthropic-request-id") if exc.headers else None
    try:
        raw_body = exc.read().decode("utf-8", errors="replace")
    except Exception:
        raw_body = str(exc)
    finally:
        try:
            exc.close()
        except Exception:
            pass
    clean_body = sanitize_error_text(raw_body, secret_values)
    low = clean_body.lower()
    if code in (401, 403):
        return LLMProviderError("AUTH_FAILED", f"Xác thực thất bại với nhà cung cấp (HTTP {code}): {clean_body}", http_status=401, request_id=req_id, latency_ms=latency_ms)
    if code == 404 or ("model" in low and ("not found" in low or "does not exist" in low)):
        return LLMProviderError("MODEL_NOT_FOUND", f"Model không tồn tại hoặc không có quyền truy cập (HTTP {code}): {clean_body}", http_status=404, request_id=req_id, latency_ms=latency_ms)
    if code == 429:
        return LLMProviderError("RATE_LIMITED", f"Vượt giới hạn quota / tốc độ của nhà cung cấp (HTTP 429): {clean_body}", http_status=429, request_id=req_id, latency_ms=latency_ms)
    if code >= 500:
        return LLMProviderError("PROVIDER_UNAVAILABLE", f"Nhà cung cấp gặp lỗi máy chủ (HTTP {code}): {clean_body}", http_status=503, request_id=req_id, latency_ms=latency_ms)
    return LLMProviderError("PROVIDER_UNAVAILABLE", f"Lỗi gọi API nhà cung cấp (HTTP {code}): {clean_body}", http_status=502, request_id=req_id, latency_ms=latency_ms)


def _map_url_or_timeout_error(exc: Exception, *, secret_values: list[str], latency_ms: float) -> LLMProviderError:
    if isinstance(exc, LLMProviderError):
        return exc
    if isinstance(exc, (TimeoutError, socket.timeout)) or "timed out" in str(exc).lower():
        return LLMProviderError("INFERENCE_TIMEOUT", f"Quá thời gian chờ phản hồi từ nhà cung cấp ({round(latency_ms)} ms)", http_status=504, latency_ms=latency_ms)
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason).lower():
            return LLMProviderError("INFERENCE_TIMEOUT", f"Quá thời gian kết nối tới nhà cung cấp ({round(latency_ms)} ms)", http_status=504, latency_ms=latency_ms)
        return LLMProviderError("PROVIDER_UNAVAILABLE", f"Không thể kết nối endpoint nhà cung cấp: {sanitize_error_text(str(reason), secret_values)}", http_status=503, latency_ms=latency_ms)
    return LLMProviderError("PROVIDER_UNAVAILABLE", f"Lỗi kết nối nhà cung cấp: {sanitize_error_text(str(exc), secret_values)}", http_status=503, latency_ms=latency_ms)


def _auth_headers(provider_id: str, api_key: str) -> dict[str, str]:
    headers = {"Accept": "application/json", "Content-Type": "application/json; charset=utf-8"}
    spec = PROVIDER_REGISTRY.get(provider_id) or {}
    am = spec.get("auth_method")
    if api_key:
        if am == "x_goog_api_key_header":
            headers["x-goog-api-key"] = api_key
        elif am == "x_api_key_header":
            headers["x-api-key"] = api_key
            headers["anthropic-version"] = "2023-06-01"
        elif am == "api_key_header":
            headers["api-key"] = api_key
        else:
            headers["Authorization"] = f"Bearer {api_key}"
    elif am == "x_api_key_header":
        headers["anthropic-version"] = "2023-06-01"
    return headers


def discover_provider_models(
    *,
    provider_id: str,
    endpoint_url: str,
    api_key: str,
    timeout_s: float,
    policy: dict[str, Any],
    production_mode: bool = False,
) -> dict[str, Any]:
    """Gọi API thật của nhà cung cấp để xác thực kết nối & tải danh sách model hiện có."""
    spec = PROVIDER_REGISTRY.get(provider_id)
    if not spec:
        raise LLMProviderError("POLICY_BLOCKED", f"Nhà cung cấp không được hỗ trợ: {provider_id}", http_status=400)
    if spec["status"] != "SUPPORTED":
        raise LLMProviderError("POLICY_BLOCKED", f"Nhà cung cấp '{provider_id}' đang ở trạng thái mở rộng ({spec['status']}), chưa kích hoạt thực thi.", http_status=400)
    if spec["requires_api_key"] and not str(api_key or "").strip():
        raise LLMProviderError("AUTH_FAILED", f"Nhà cung cấp '{spec['display_name']}' bắt buộc nhập API Key.", http_status=401)

    base = validate_provider_endpoint(endpoint_url, provider_id=provider_id, policy=policy, production_mode=production_mode)
    eff_to = min(float(timeout_s or spec["default_timeout_s"]), float(policy.get("max_timeout_s", 90.0)))
    proto = spec["protocol"]
    url, _ = endpoint_routes(base, proto)
    headers = _auth_headers(provider_id, api_key)
    req = urllib.request.Request(url, headers=headers, method="GET")
    t0 = time.monotonic()
    secrets_list = [api_key] if api_key else []
    try:
        with closing(_NO_REDIRECT_OPENER.open(req, timeout=eff_to)) as resp:
            raw = resp.read(2 * 1024 * 1024).decode("utf-8", errors="replace")
            req_id = resp.headers.get("x-request-id") or resp.headers.get("request-id") or resp.headers.get("anthropic-request-id")
        lat = round((time.monotonic() - t0) * 1000.0, 1)
    except urllib.error.HTTPError as exc:
        raise _map_http_error(exc, secret_values=secrets_list, latency_ms=round((time.monotonic() - t0) * 1000.0, 1)) from exc
    except Exception as exc:
        raise _map_url_or_timeout_error(exc, secret_values=secrets_list, latency_ms=round((time.monotonic() - t0) * 1000.0, 1)) from exc

    try:
        data = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError as exc:
        raise LLMProviderError("INVALID_RESPONSE", "Nhà cung cấp trả JSON không hợp lệ khi tải danh sách model", http_status=502, request_id=req_id, latency_ms=lat) from exc

    models: list[str] = []
    if proto == "ollama_chat":
        for m in (data.get("models") or []):
            name = m.get("name") or m.get("model")
            if name:
                models.append(str(name))
    elif proto == "gemini_rest":
        for m in (data.get("models") or []):
            name = str(m.get("name") or "")
            if name.startswith("models/"):
                name = name[7:]
            if name:
                models.append(name)
    else:
        items = data.get("data") if isinstance(data, dict) else (data if isinstance(data, list) else [])
        for m in (items or []):
            mid = m.get("id") if isinstance(m, dict) else str(m)
            if mid:
                models.append(str(mid))

    return {
        "ok": True,
        "provider_id": provider_id,
        "endpoint_url": base,
        "models": sorted(set(models)),
        "model_count": len(set(models)),
        "latency_ms": lat,
        "request_id": req_id,
        "verified_at": _now_iso(),
    }


def _build_chat_request(
    *,
    provider_id: str,
    endpoint_url: str,
    model_id: str,
    api_key: str,
    messages: list[dict[str, str]],
    temperature: float,
    max_tokens: int,
    stream: bool,
    policy: dict[str, Any],
    production_mode: bool,
) -> tuple[urllib.request.Request, str, int]:
    spec = PROVIDER_REGISTRY.get(provider_id)
    if not spec or spec["status"] != "SUPPORTED":
        raise LLMProviderError("POLICY_BLOCKED", f"Nhà cung cấp '{provider_id}' chưa được hỗ trợ thực thi", http_status=400)
    if spec["requires_api_key"] and not str(api_key or "").strip():
        raise LLMProviderError("AUTH_FAILED", f"Thiếu API Key cho nhà cung cấp '{spec['display_name']}'", http_status=401)
    if not str(model_id or "").strip():
        raise LLMProviderError("MODEL_NOT_FOUND", "Chưa chọn model cụ thể cho kết nối AI", http_status=400)

    base = validate_provider_endpoint(endpoint_url, provider_id=provider_id, policy=policy, production_mode=production_mode)
    proto = spec["protocol"]
    headers = _auth_headers(provider_id, api_key)
    sys_parts = [m["content"] for m in messages if m["role"] == "system"]
    chat_msgs = [m for m in messages if m["role"] != "system"]

    _, url = endpoint_routes(base, proto, model_id, stream)
    if proto == "gemini_rest":
        body: dict[str, Any] = {
            "contents": [
                {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                for m in chat_msgs
            ],
            "generationConfig": {"temperature": float(temperature), "maxOutputTokens": int(max_tokens)},
        }
        if sys_parts:
            body["systemInstruction"] = {"parts": [{"text": "\n\n".join(sys_parts)}]}
    elif proto == "anthropic_messages":
        body = {
            "model": model_id,
            "max_tokens": int(max_tokens),
            "temperature": float(temperature),
            "stream": bool(stream),
            "messages": [{"role": m["role"], "content": m["content"]} for m in chat_msgs],
        }
        if sys_parts:
            body["system"] = "\n\n".join(sys_parts)
    elif proto == "ollama_chat":
        body = {
            "model": model_id,
            "stream": bool(stream),
            "messages": messages,
            "options": {"temperature": float(temperature), "num_predict": int(max_tokens)},
        }
    else:
        body = {
            "model": model_id,
            "messages": messages,
            "temperature": float(temperature),
            "max_tokens": int(max_tokens),
            "stream": bool(stream),
        }

    encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
    max_bytes = int(policy.get("max_request_bytes", 131072))
    if len(encoded) > max_bytes:
        raise LLMProviderError(
            "POLICY_BLOCKED",
            f"Kích thước yêu cầu ({len(encoded)} bytes) vượt giới hạn chính sách ({max_bytes} bytes)",
            http_status=413,
        )
    req = urllib.request.Request(url, data=encoded, headers=headers, method="POST")
    return req, proto, len(encoded)


def _was_cut(obj: dict[str, Any]) -> bool:
    """Nhà cung cấp báo câu trả lời dừng vì chạm giới hạn token, không phải vì đã viết xong."""
    first = lambda v: v[0] if isinstance(v, list) and v and isinstance(v[0], dict) else {}
    reasons = (obj.get("done_reason"), obj.get("stop_reason"), (obj.get("delta") or {}).get("stop_reason") if isinstance(obj.get("delta"), dict) else None,
               first(obj.get("choices")).get("finish_reason"), first(obj.get("candidates")).get("finishReason"))
    return any(r in ("length", "max_tokens", "MAX_TOKENS") for r in reasons)


def call_provider_chat(
    *,
    provider_id: str,
    endpoint_url: str,
    model_id: str,
    api_key: str,
    messages: list[dict[str, str]],
    temperature: float = 0.2,
    max_tokens: int = 1200,
    timeout_s: float = 30.0,
    policy: dict[str, Any],
    production_mode: bool = False,
) -> dict[str, Any]:
    """Gọi suy luận thật (non-streaming) tới nhà cung cấp LLM; không bao giờ fallback câu trả lời giả."""
    req, proto, _ = _build_chat_request(
        provider_id=provider_id, endpoint_url=endpoint_url, model_id=model_id, api_key=api_key,
        messages=messages, temperature=temperature, max_tokens=max_tokens, stream=False,
        policy=policy, production_mode=production_mode,
    )
    eff_to = min(float(timeout_s or 30.0), float(policy.get("max_timeout_s", 90.0)))
    secrets_list = [api_key] if api_key else []
    t0 = time.monotonic()
    try:
        with closing(_NO_REDIRECT_OPENER.open(req, timeout=eff_to)) as resp:
            raw = resp.read(4 * 1024 * 1024).decode("utf-8", errors="replace")
            req_id = resp.headers.get("x-request-id") or resp.headers.get("request-id") or resp.headers.get("anthropic-request-id")
        lat = round((time.monotonic() - t0) * 1000.0, 1)
    except urllib.error.HTTPError as exc:
        raise _map_http_error(exc, secret_values=secrets_list, latency_ms=round((time.monotonic() - t0) * 1000.0, 1)) from exc
    except Exception as exc:
        raise _map_url_or_timeout_error(exc, secret_values=secrets_list, latency_ms=round((time.monotonic() - t0) * 1000.0, 1)) from exc

    if not raw.strip():
        raise LLMProviderError("INVALID_RESPONSE", "Nhà cung cấp trả phản hồi rỗng", http_status=502, request_id=req_id, latency_ms=lat)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LLMProviderError("INVALID_RESPONSE", "Nhà cung cấp trả JSON không hợp lệ", http_status=502, request_id=req_id, latency_ms=lat) from exc

    content = ""
    cut = _was_cut(data)
    usage: dict[str, Any] = {}
    if proto == "gemini_rest":
        cands = data.get("candidates") or []
        parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
        content = "".join(str(p.get("text") or "") for p in parts)
        um = data.get("usageMetadata") or {}
        if um:
            usage = {
                "prompt_tokens": um.get("promptTokenCount"),
                "completion_tokens": um.get("candidatesTokenCount"),
                "total_tokens": um.get("totalTokenCount"),
            }
    elif proto == "anthropic_messages":
        blocks = data.get("content") or []
        content = "".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
        um = data.get("usage") or {}
        if um:
            usage = {
                "prompt_tokens": um.get("input_tokens"),
                "completion_tokens": um.get("output_tokens"),
                "total_tokens": (int(um.get("input_tokens") or 0) + int(um.get("output_tokens") or 0)),
            }
        req_id = req_id or data.get("id")
    elif proto == "ollama_chat":
        content = str((data.get("message") or {}).get("content") or data.get("response") or "")
        if data.get("prompt_eval_count") is not None or data.get("eval_count") is not None:
            pt = int(data.get("prompt_eval_count") or 0)
            ct = int(data.get("eval_count") or 0)
            usage = {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct}
    else:
        choices = data.get("choices") or []
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            content = str(msg.get("content") or choices[0].get("text") or "")
        um = data.get("usage") or {}
        if um:
            usage = {
                "prompt_tokens": um.get("prompt_tokens"),
                "completion_tokens": um.get("completion_tokens"),
                "total_tokens": um.get("total_tokens"),
            }
        req_id = req_id or data.get("id")

    content = content.strip()
    if not content:
        raise LLMProviderError("INVALID_RESPONSE", EMPTY_REPLY_VI, http_status=502, request_id=req_id, latency_ms=lat)

    return {
        "ok": True,
        "content": content,
        "provider_id": provider_id,
        "model_id": model_id,
        "usage": usage,
        "cut": cut,
        "latency_ms": lat,
        "request_id": req_id,
        "completed_at": _now_iso(),
    }


def stream_provider_chat(
    *,
    provider_id: str,
    endpoint_url: str,
    model_id: str,
    api_key: str,
    messages: list[dict[str, str]],
    temperature: float = 0.2,
    max_tokens: int = 1200,
    timeout_s: float = 30.0,
    policy: dict[str, Any],
    production_mode: bool = False,
    cancel_check: Callable[[], bool] | None = None,
) -> Iterator[dict[str, Any]]:
    """Stream từng token thật từ provider (SSE hoặc NDJSON); hỗ trợ dừng giữa chừng (Stop generation)."""
    req, proto, _ = _build_chat_request(
        provider_id=provider_id, endpoint_url=endpoint_url, model_id=model_id, api_key=api_key,
        messages=messages, temperature=temperature, max_tokens=max_tokens, stream=True,
        policy=policy, production_mode=production_mode,
    )
    eff_to = min(float(timeout_s or 30.0), float(policy.get("max_timeout_s", 90.0)))
    secrets_list = [api_key] if api_key else []
    t0 = time.monotonic()
    full_chunks: list[str] = []
    cut = False
    usage: dict[str, Any] = {}
    req_id: str | None = None
    try:
        with closing(_NO_REDIRECT_OPENER.open(req, timeout=eff_to)) as resp:
            req_id = resp.headers.get("x-request-id") or resp.headers.get("request-id") or resp.headers.get("anthropic-request-id")
            ctype = (resp.headers.get("Content-Type") or "").lower()
            # Nếu provider trả JSON thường dù yêu cầu stream (ví dụ gateway nội bộ) -> đọc toàn bộ rồi phát 1 chunk
            if "application/json" in ctype and proto != "ollama_chat":
                raw_all = resp.read(4 * 1024 * 1024).decode("utf-8", errors="replace")
                parsed_json = json.loads(raw_all) if raw_all.strip() else {}
                choices = parsed_json.get("choices") or []
                txt = str(((choices[0].get("message") or {}).get("content") or "")) if choices else ""
                if txt:
                    full_chunks.append(txt)
                    yield {"event": "delta", "delta": txt}
                usage = parsed_json.get("usage") or {}
                cut = _was_cut(parsed_json)
            else:
                for raw_line in resp:
                    if cancel_check and cancel_check():
                        yield {"event": "cancelled", "content": "".join(full_chunks), "latency_ms": round((time.monotonic() - t0) * 1000.0, 1)}
                        return
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    if proto == "ollama_chat":
                        obj = json.loads(line)
                        cut = cut or _was_cut(obj)
                        delta = str((obj.get("message") or {}).get("content") or obj.get("response") or "")
                        if delta:
                            full_chunks.append(delta)
                            yield {"event": "delta", "delta": delta}
                        if obj.get("done"):
                            if obj.get("prompt_eval_count") is not None or obj.get("eval_count") is not None:
                                pt = int(obj.get("prompt_eval_count") or 0)
                                ct = int(obj.get("eval_count") or 0)
                                usage = {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct}
                            break
                        continue
                    if not line.startswith("data:"):
                        continue
                    payload_str = line[5:].strip()
                    if payload_str == "[DONE]":
                        break
                    try:
                        obj = json.loads(payload_str)
                    except json.JSONDecodeError:
                        continue
                    cut = cut or _was_cut(obj)
                    delta = ""
                    if proto == "gemini_rest":
                        cands = obj.get("candidates") or []
                        parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
                        delta = "".join(str(p.get("text") or "") for p in parts)
                        if obj.get("usageMetadata"):
                            um = obj["usageMetadata"]
                            usage = {"prompt_tokens": um.get("promptTokenCount"), "completion_tokens": um.get("candidatesTokenCount"), "total_tokens": um.get("totalTokenCount")}
                    elif proto == "anthropic_messages":
                        if obj.get("type") == "content_block_delta":
                            delta = str((obj.get("delta") or {}).get("text") or "")
                        elif obj.get("type") == "message_delta" and obj.get("usage"):
                            usage["completion_tokens"] = obj["usage"].get("output_tokens")
                        elif obj.get("type") == "message_start" and (obj.get("message") or {}).get("usage"):
                            usage["prompt_tokens"] = obj["message"]["usage"].get("input_tokens")
                    else:
                        choices = obj.get("choices") or []
                        if choices and isinstance(choices[0], dict):
                            delta = str((choices[0].get("delta") or {}).get("content") or (choices[0].get("message") or {}).get("content") or "")
                        if obj.get("usage"):
                            usage = obj["usage"]
                        req_id = req_id or obj.get("id")
                    if delta:
                        full_chunks.append(delta)
                        yield {"event": "delta", "delta": delta}
    except urllib.error.HTTPError as exc:
        raise _map_http_error(exc, secret_values=secrets_list, latency_ms=round((time.monotonic() - t0) * 1000.0, 1)) from exc
    except Exception as exc:
        raise _map_url_or_timeout_error(exc, secret_values=secrets_list, latency_ms=round((time.monotonic() - t0) * 1000.0, 1)) from exc

    full_text = "".join(full_chunks).strip()
    lat = round((time.monotonic() - t0) * 1000.0, 1)
    if not full_text:
        raise LLMProviderError("INVALID_RESPONSE", EMPTY_REPLY_VI, http_status=502, request_id=req_id, latency_ms=lat)
    yield {
        "event": "done",
        "content": full_text,
        "usage": usage,
        "cut": cut,
        "latency_ms": lat,
        "request_id": req_id,
        "completed_at": _now_iso(),
    }
