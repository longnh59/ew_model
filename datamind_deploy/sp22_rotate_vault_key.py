"""SP-22 (Q-63): kiểm tra hoặc đổi khóa chủ mã hóa mật khẩu CSDL và khóa AI.

Dừng web, scheduler và outbox trước khi đổi khóa. Khóa đọc từ biến môi trường, không truyền qua tham số lệnh:
- `EW_AI_VAULT_MASTER_KEY` (hoặc `EW_AI_VAULT_KEY_FILE`): khóa đang dùng.
- `EW_AI_VAULT_NEW_MASTER_KEY`: khóa mới, chỉ cần khi chạy `--rotate`.
"""
from __future__ import annotations

import argparse
import os
from typing import Any

import sp08_runtime_core as core
from sp12a_llm_vault_and_providers import CredentialVault, VaultCryptoError

_FIELDS = ("crypto_backend", "key_version", "nonce_b64", "ciphertext_b64", "tag_b64", "aad_hash")


def process_secrets(con: Any, old: CredentialVault, new: CredentialVault | None = None) -> dict[str, int]:
    """Giải mã thử mọi bí mật bằng khóa `old`. Có `new` thì mã hóa lại tất cả trong một giao dịch. Lỗi một mục thì không ghi gì."""
    rows = [("sp22_db_connection_secret", "conn_id", {**dict(r), "owner_user_id": "db_connection", "credential_ref_id": r["conn_id"]})
            for r in con.execute("SELECT * FROM sp22_db_connection_secret").fetchall()]
    rows += [("ai_credential_reference", "credential_ref_id", dict(r))
             for r in con.execute("SELECT * FROM ai_credential_reference WHERE revoked_at IS NULL").fetchall()]
    count: dict[str, int] = {"sp22_db_connection_secret": 0, "ai_credential_reference": 0}
    try:
        for table, pk, rec in rows:
            try:
                plain = old.decrypt_secret(rec, expected_owner_user_id=rec["owner_user_id"])
            except VaultCryptoError as exc:
                raise VaultCryptoError(f"{table} '{rec[pk]}': {exc}") from exc
            if new is not None:
                enc = new.encrypt_secret(owner_user_id=rec["owner_user_id"], credential_ref_id=rec["credential_ref_id"], secret_value=plain)
                con.execute(f"UPDATE {table} SET {', '.join(f + '=?' for f in _FIELDS)} WHERE {pk}=?", (*(enc[f] for f in _FIELDS), rec[pk]))
            count[table] += 1
    except Exception:
        con.rollback()
        raise
    con.commit()
    return count


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Kiểm tra hoặc đổi khóa chủ (EW_AI_VAULT_MASTER_KEY)", allow_abbrev=False)
    ap.add_argument("--rotate", action="store_true", help="Mã hóa lại bằng EW_AI_VAULT_NEW_MASTER_KEY; bỏ trống thì chỉ kiểm tra khóa đang dùng")
    args = ap.parse_args(argv)
    new = None
    if args.rotate:
        raw = os.environ.get("EW_AI_VAULT_NEW_MASTER_KEY", "").strip()
        if not raw:
            ap.error("Thiếu EW_AI_VAULT_NEW_MASTER_KEY")
        new = CredentialVault(master_key_override=CredentialVault._derive_32b_key(raw))
    store = core.create_operational_store(production_mode=True)
    try:
        n = process_secrets(store.connect(), CredentialVault(production_mode=True), new)
    except VaultCryptoError as exc:
        print(f"LỖI, chưa ghi gì: {exc}")
        return 1
    finally:
        store.close()
    print(f"{'Đã mã hóa lại' if new else 'Khóa đang dùng đọc được'}: {n['sp22_db_connection_secret']} mật khẩu CSDL, {n['ai_credential_reference']} khóa AI.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
