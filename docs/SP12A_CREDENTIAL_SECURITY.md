# SP-12A — Thiết kế Bảo mật Credential, Mã hóa & Chống SSRF

**Mã nguồn:** `datamind_deploy/sp12a_llm_vault_and_providers.py` (`CredentialVault`, `validate_provider_endpoint`, `_NoRedirectHandler`, `SlidingWindowRateLimiter`, `sanitize_error_text`)

---

## 1. Lược đồ 6 Bảng Cơ sở Dữ liệu (`SP12A_SCHEMA_SQL`)

| Tên bảng | Mục đích & Trường khóa chính | Nguyên tắc bảo mật |
|---|---|---|
| `ai_credential_reference` | Lưu bản mã AES-256-GCM của API key (`credential_ref_id`, `owner_user_id`, `key_hint`, `crypto_backend`, `key_version`, `nonce_b64`, `ciphertext_b64`, `tag_b64`, `aad_hash`, `rotated_at`, `revoked_at`) | **0 API key bản rõ**; AAD gắn chặt `owner_user_id:credential_ref_id:v<ver>` chống hoán đổi chủ sở hữu |
| `ai_user_connection` | Metadata kết nối AI cá nhân (`connection_id`, `owner_user_id`, `provider_id`, `endpoint_url`, `model_id`, `credential_ref_id`, 3 trạng thái kiểm chứng, `last_error_clean`) | Chỉ tham chiếu `credential_ref_id`, không lưu key |
| `ai_conversation` | Hội thoại điều tra gắn theo `(owner_user_id, incident_id, asset_fqn, domain)` | Lọc RBAC theo quyền domain của user |
| `ai_message` | Tin nhắn `user`/`assistant`, `evidence_refs_json`, `usage_json`, `latency_ms`, `request_id`, `error_code` | Không lưu raw PII / API key |
| `ai_inference_audit` | Nhật ký kiểm toán mọi thao tác CRUD, test, chat (`payload_sha256`, token counts, latency, outcome) | Chỉ lưu SHA-256 hash payload, không log prompt nhạy cảm hay Authorization header |
| `ai_provider_policy` | Chính sách quản trị theo từng provider (`allowed`, `allow_custom_endpoints`, `allowed_hosts_csv`, `max_request_bytes`, `max_timeout_s`, `rate_limit_per_min`, `require_https_in_prod`) | Chỉ Admin (`manage_governance`) chỉnh sửa; Admin không xem được key cá nhân |

---

## 2. Giải pháp Mã hóa Tiêu chuẩn & Quản lý Khóa Độc lập

- **Thuật toán:** **AES-256-GCM (AEAD)** với nonce 96-bit CSPRNG (`secrets.token_bytes(12)`), authentication tag 128-bit và AAD ràng buộc chủ sở hữu.
- **Thư viện mã hóa tiêu chuẩn:**
  1. Ưu tiên 1: `cryptography.hazmat.primitives.ciphers.aead.AESGCM` (khi gói `cryptography` có sẵn trên máy chủ).
  2. Ưu tiên 2: **OpenSSL 3.x `libcrypto` (`EVP_aes_256_gcm`)** đi kèm sẵn trong bộ cài Python 3.11/3.12/3.13 (`openssl_libcrypto_aes256_gcm`, đã kiểm chứng thực tế trên OpenSSL `3.5.6`: mã hóa/giải mã, chặn sai chủ sở hữu, chặn chỉnh sửa ciphertext/tag).
- **Tách biệt khóa hạ tầng khỏi API Key người dùng:**
  - Production: Bắt buộc cung cấp `EW_AI_VAULT_MASTER_KEY` (khóa 32 byte hoặc passphrase dẫn xuất PBKDF2-HMAC-SHA256 200.000 vòng) hoặc `EW_AI_VAULT_KEY_FILE`. Nếu thiếu -> **fail-closed** (`VaultCryptoError` trên mọi thao tác mã hóa/giải mã).
  - Local/Demo: Tự khởi tạo tệp khóa độc lập `<state_dir>/.ew_ai_vault.key` (quyền `0600`), tách rời khỏi tệp CSDL SQLite.

---

## 3. Kiểm soát Đầu ra Mạng, Chống SSRF & Chống Rò rỉ Bí mật

1. **Chặn SSRF:** `validate_provider_endpoint()` chặn cứng địa chỉ metadata đám mây (`169.254.169.254`, `169.254.170.2`, `100.100.100.200`, `fd00:ec2::254`, `metadata.google.internal`), `0.0.0.0`, link-local, multicast, URL chứa `user:pass@`, HTTP trên Production khi `require_https_in_prod=1`, và private/loopback IP với nhà cung cấp cloud trừ khi Admin đưa vào `allowed_hosts_csv`.
2. **Chặn HTTP Redirect (`_NoRedirectHandler`):** Từ chối toàn bộ mã `301/302/303/307/308` (`POLICY_BLOCKED` HTTP 403) nhằm ngăn kỹ thuật redirect từ host hợp lệ sang metadata IP nội bộ.
3. **Giới hạn tải & tần suất:** `max_request_bytes` (mặc định 128 KB), `max_timeout_s` (mặc định 90s), `SlidingWindowRateLimiter` theo từng user (`rate_limit_per_min`).
4. **Chống rò rỉ API Key & PII:**
   - Gemini gửi key qua header `x-goog-api-key` (không gắn `?key=` lên URL tránh lộ trên proxy/log).
   - `sanitize_error_text()` xóa sạch mọi chuỗi khớp key / `Bearer ...` / `sk-...` / `AIza...` trước khi lưu `last_error_clean` hay trả về UI.
   - `om_ai_advisor.scan_for_sensitive_data()` + `WRITE_SQL_RE` chặn PII/raw rows/SQL ghi trước khi gọi provider.
   - Không lưu API Key vào `localStorage` hay `sessionStorage` trên trình duyệt.
