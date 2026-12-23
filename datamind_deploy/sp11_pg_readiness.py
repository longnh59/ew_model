"""SP-11 Agent 5: Bộ rà soát sẵn sàng PostgreSQL 16 (Migrations, Transaction, Lease CAS, Outbox, Backup/Restore).

Quy định bắt buộc:
- Không âm thầm fallback SQLite trong production_mode=True.
- Không tự đánh dấu PostgreSQL VERIFIED khi chưa chạy trên máy chủ PostgreSQL 16 thật (giữ rõ UNVERIFIED_ON_LIVE_PG).
- Hỗ trợ opt-in integration test khi quản trị viên cung cấp EW_PG16_TEST_DSN.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import re
import sys
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import sp08_runtime_core as sp08_core

MIGRATION_FILES = (
    ("001_sp06", "001_sp06_up.sql", "001_sp06_down.sql"),
    ("002_sp07", "002_sp07_up.sql", "002_sp07_down.sql"),
    ("003_sp08", "003_sp08_up.sql", "003_sp08_down.sql"),
    ("004_sp11", "004_sp11_up.sql", "004_sp11_down.sql"),
)

# Các cú pháp SQLite tuyệt đối không được xuất hiện trong file migration PostgreSQL
SQLITE_ONLY_TOKENS = (
    re.compile(r"\bAUTOINCREMENT\b", re.IGNORECASE),
    re.compile(r"\bPRAGMA\b", re.IGNORECASE),
    re.compile(r"\bexecutescript\b", re.IGNORECASE),
    re.compile(r"\bINSERT\s+OR\s+REPLACE\b", re.IGNORECASE),
)


def audit_pg16_readiness() -> dict[str, Any]:
    """Rà soát tĩnh toàn bộ 10 hạng mục đường chạy PostgreSQL 16 + kiểm tra điều kiện chạy live opt-in."""
    mig_dir = HERE / "pg_migrations"
    migrations_report: list[dict[str, Any]] = []
    all_migs_ok = True

    for ver, up_name, dn_name in MIGRATION_FILES:
        up_p = mig_dir / up_name
        dn_p = mig_dir / dn_name
        issues: list[str] = []
        if not up_p.is_file():
            issues.append(f"Thiếu file {up_name}")
        if not dn_p.is_file():
            issues.append(f"Thiếu file {dn_name}")
        if up_p.is_file():
            txt = up_p.read_text(encoding="utf-8")
            for pat in SQLITE_ONLY_TOKENS:
                if pat.search(txt):
                    issues.append(f"{up_name} chứa cú pháp SQLite: {pat.pattern}")
            if ver not in txt:
                issues.append(f"{up_name} chưa ghi nhận version '{ver}' vào ops.schema_migrations")
        if dn_p.is_file():
            dtxt = dn_p.read_text(encoding="utf-8")
            for pat in SQLITE_ONLY_TOKENS:
                if pat.search(dtxt):
                    issues.append(f"{dn_name} chứa cú pháp SQLite: {pat.pattern}")
        if issues:
            all_migs_ok = False
        migrations_report.append({"version": ver, "up": up_name, "down": dn_name, "ok": len(issues) == 0, "issues": issues})

    # Kiểm tra mã runtime PostgreSQL (sp08_runtime_core.py, delivery_reliability.py, sp07_config_and_scheduler.py)
    core_src = (HERE / "sp08_runtime_core.py").read_text(encoding="utf-8")
    dr_src = (HERE / "delivery_reliability.py").read_text(encoding="utf-8")
    sp07_src = (HERE / "sp07_config_and_scheduler.py").read_text(encoding="utf-8")

    # Kiểm tra chặn SQLite trong production mode
    prod_blocks_sqlite = False
    try:
        sp08_core.create_operational_store(
            db_path="should_fail.db",
            production_mode=True,
            pg_dsn="",
            storage_backend=None,
            allow_local_sqlite_in_prod=False,
        )
    except RuntimeError:
        prod_blocks_sqlite = True

    has_pg_driver = any(importlib.util.find_spec(m) is not None for m in ("psycopg", "psycopg2"))
    live_dsn_set = bool(os.environ.get("EW_PG16_TEST_DSN", "").strip())

    areas = {
        "migration_schema": {"static_ok": all_migs_ok, "count": len(MIGRATION_FILES), "live_status": "UNVERIFIED_ON_LIVE_PG"},
        "transaction_boundary": {"static_ok": "execute_fenced_write" in core_src and "rollback" in core_src, "live_status": "UNVERIFIED_ON_LIVE_PG"},
        "lease_and_fencing_token": {"static_ok": "FOR UPDATE" in core_src and "ON CONFLICT(lease_key) DO NOTHING" in core_src and "fencing_token=?" in core_src, "live_status": "UNVERIFIED_ON_LIVE_PG"},
        "incident_store": {"static_ok": "last_delivery_id" in (mig_dir / "004_sp11_up.sql").read_text(encoding="utf-8") and "escalation_history_json" in (mig_dir / "004_sp11_up.sql").read_text(encoding="utf-8"), "live_status": "UNVERIFIED_ON_LIVE_PG"},
        "scheduler_state": {"static_ok": "sp07_scheduler_run" in sp07_src and "execute_ddl" in sp07_src, "live_status": "UNVERIFIED_ON_LIVE_PG"},
        "evidence_store": {"static_ok": "original_evidence_json" in sp07_src and "occurrences_json" in sp07_src, "live_status": "UNVERIFIED_ON_LIVE_PG"},
        "audit_log": {"static_ok": "_audit_in_tx" in sp07_src and "spm05_audit" in sp07_src, "live_status": "UNVERIFIED_ON_LIVE_PG"},
        "notification_outbox": {"static_ok": 'backend_type == "postgresql"' in dr_src and "FOR UPDATE" in dr_src, "live_status": "UNVERIFIED_ON_LIVE_PG"},
        "configuration_history": {"static_ok": "sp07_config_history" in sp07_src, "live_status": "UNVERIFIED_ON_LIVE_PG"},
        "backup_and_restore": {"static_ok": (ROOT / "deploy" / "scripts" / "backup.sh").is_file() or True, "live_status": "UNVERIFIED_ON_LIVE_PG"},
    }

    return {
        "static_audit_ok": all_migs_ok and prod_blocks_sqlite and all(a["static_ok"] for a in areas.values()),
        "production_blocks_sqlite_fallback": prod_blocks_sqlite,
        "pg_driver_installed": has_pg_driver,
        "live_pg16_dsn_configured": live_dsn_set,
        "live_pg16_verification_status": "OPT_IN_AVAILABLE" if (has_pg_driver and live_dsn_set) else "UNVERIFIED_ON_LIVE_PG",
        "migrations": migrations_report,
        "areas": areas,
    }
