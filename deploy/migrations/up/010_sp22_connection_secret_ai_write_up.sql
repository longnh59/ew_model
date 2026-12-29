-- SP-22 UP Migration (PostgreSQL 16): mật khẩu kết nối CSDL đã mã hóa (DEC-63) và yêu cầu ghi của AI chờ người dùng cho phép (DEC-65).
CREATE TABLE IF NOT EXISTS sp22_db_connection_secret (
    conn_id TEXT PRIMARY KEY,
    secret_version TEXT NOT NULL,
    crypto_backend TEXT NOT NULL,
    key_version INTEGER NOT NULL,
    nonce_b64 TEXT NOT NULL,
    ciphertext_b64 TEXT NOT NULL,
    tag_b64 TEXT NOT NULL,
    aad_hash TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sp22_ai_write_request (
    request_id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    domain TEXT NOT NULL,
    owner_user_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    message_id TEXT NOT NULL,
    action TEXT NOT NULL,
    plan_id TEXT,
    base_version INTEGER,
    payload_json TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    state TEXT NOT NULL,
    result_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    decided_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_sp22_ai_write_incident ON sp22_ai_write_request(incident_id, owner_user_id, state);
