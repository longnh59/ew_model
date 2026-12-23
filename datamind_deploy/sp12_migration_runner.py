"""SP-12 Agent 2 (F-94 CRITICAL): Trình chạy Migration có Version, SHA-256 Checksum, Transaction, Advisory Lock & Execution History.

Khắc phục triệt để F-94:
- Tách biệt thư mục `migrations/up/` và `migrations/down/` (không bao giờ chạy nhầm DOWN khi initdb).
- Xác minh SHA-256 checksum đối với toàn bộ migration đã áp dụng (phát hiện mọi chỉnh sửa trái phép).
- Chạy từng migration trong một giao dịch nguyên tử (rollback toàn phần nếu lỗi).
- Dùng `pg_advisory_lock(77412026)` / `pg_advisory_unlock(77412026)` trên PostgreSQL 16 (và `BEGIN IMMEDIATE` trên SQLite cục bộ) chống 2 tiến trình migrate đồng thời.
- Lưu lịch sử thực thi đầy đủ (version, direction UP/DOWN, checksum_sha256, status, actor, elapsed_ms, applied_at).
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import sp08_runtime_core as sp08_core

TZ_VN = timezone(timedelta(hours=7))
PG_MIGRATION_ADVISORY_LOCK_KEY = 77412026


class MigrationChecksumMismatchError(RuntimeError):
    """Ném ra khi tệp migration đã được áp dụng trước đó bị thay đổi nội dung (sai SHA-256)."""


def _sha256_text(text: str) -> str:
    # Chuẩn hóa CRLF -> LF để checksum nhất quán giữa Linux và Windows!
    norm = text.replace("\r\n", "\n").encode("utf-8")
    return hashlib.sha256(norm).hexdigest()


def _discover_migrations(migrations_dir: Path, direction: str) -> list[tuple[str, Path]]:
    sub = migrations_dir / direction
    suffix = f"_{direction}.sql"
    if not sub.is_dir():
        raise FileNotFoundError(f"Không tìm thấy thư mục migration '{sub}'")
    out: list[tuple[str, Path]] = []
    for p in sorted(sub.glob(f"*{suffix}")):
        ver = p.name[: -len(suffix)]
        out.append((ver, p))
    return out


def _ensure_history_table(con: Any, *, is_pg: bool) -> None:
    if is_pg:
        con.execute("CREATE SCHEMA IF NOT EXISTS ops")
        con.execute(
            """CREATE TABLE IF NOT EXISTS ops.schema_migration_history (
                history_id BIGSERIAL PRIMARY KEY,
                version TEXT NOT NULL,
                direction TEXT NOT NULL CHECK (direction IN ('UP', 'DOWN')),
                checksum_sha256 TEXT NOT NULL,
                status TEXT NOT NULL,
                actor TEXT NOT NULL,
                elapsed_ms DOUBLE PRECISION NOT NULL DEFAULT 0,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )"""
        )
        con.commit()
    else:
        con.execute(
            """CREATE TABLE IF NOT EXISTS schema_migration_history (
                history_id INTEGER PRIMARY KEY AUTOINCREMENT,
                version TEXT NOT NULL,
                direction TEXT NOT NULL CHECK (direction IN ('UP', 'DOWN')),
                checksum_sha256 TEXT NOT NULL,
                status TEXT NOT NULL,
                actor TEXT NOT NULL,
                elapsed_ms REAL NOT NULL DEFAULT 0,
                applied_at TEXT NOT NULL
            )"""
        )
        con.commit()


def _current_applied_map(con: Any, *, is_pg: bool) -> dict[str, str]:
    tbl = "ops.schema_migration_history" if is_pg else "schema_migration_history"
    rows = con.execute(
        f"SELECT version, direction, checksum_sha256 FROM {tbl} WHERE status='SUCCESS' ORDER BY history_id ASC"
    ).fetchall()
    applied: dict[str, str] = {}
    for r in rows:
        ver = r["version"]
        if r["direction"] == "UP":
            applied[ver] = r["checksum_sha256"]
        elif r["direction"] == "DOWN":
            applied.pop(ver, None)
    return applied


def _list_history(con: Any, *, is_pg: bool) -> list[dict[str, Any]]:
    tbl = "ops.schema_migration_history" if is_pg else "schema_migration_history"
    return [dict(r) for r in con.execute(f"SELECT * FROM {tbl} ORDER BY history_id ASC").fetchall()]


def _open_migration_connection(*, db_path: str | None, pg_dsn: str | None) -> tuple[Any, bool, Any]:
    if pg_dsn:
        store = sp08_core.PostgresOperationalStore(pg_dsn)
        return store.connect(), True, store
    if not db_path:
        raise ValueError("Cần truyền --pg-dsn (PostgreSQL) hoặc --db-path (SQLite kiểm thử cục bộ)")
    con = sqlite3.connect(db_path, timeout=15.0)
    con.row_factory = sqlite3.Row
    return con, False, None


def apply_migrations(
    *,
    migrations_dir: Path | None = None,
    db_path: str | None = None,
    pg_dsn: str | None = None,
    actor: str = "sp12_migration_runner",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Áp dụng tuần tự các migration UP với xác minh SHA-256, transaction và PostgreSQL advisory lock."""
    mdir = Path(migrations_dir or (ROOT / "deploy" / "migrations"))
    up_list = _discover_migrations(mdir, "up")

    if dry_run:
        return {
            "ok": True,
            "mode": "DRY_RUN",
            "migrations_dir": str(mdir),
            "planned_up_migrations": [
                {"version": ver, "file": p.name, "checksum_sha256": _sha256_text(p.read_text(encoding="utf-8"))}
                for ver, p in up_list
            ],
            "advisory_lock_key": PG_MIGRATION_ADVISORY_LOCK_KEY,
        }

    con, is_pg, store = _open_migration_connection(db_path=db_path, pg_dsn=pg_dsn)
    applied_now: list[str] = []
    tbl = "ops.schema_migration_history" if is_pg else "schema_migration_history"
    try:
        if is_pg:
            con.execute(f"SELECT pg_advisory_lock({PG_MIGRATION_ADVISORY_LOCK_KEY})")
        _ensure_history_table(con, is_pg=is_pg)
        applied_map = _current_applied_map(con, is_pg=is_pg)

        for ver, path in up_list:
            sql_text = path.read_text(encoding="utf-8")
            digest = _sha256_text(sql_text)
            if ver in applied_map:
                if applied_map[ver] != digest:
                    raise MigrationChecksumMismatchError(
                        f"Migration '{ver}' bị sai lệch SHA-256 checksum (recorded={applied_map[ver]}, current={digest})"
                    )
                continue

            t0 = time.monotonic()
            now_iso = datetime.now(TZ_VN).isoformat(timespec="seconds")
            try:
                if is_pg:
                    for stmt in sp08_core._split_sql_statements(sql_text):
                        con.execute(stmt)
                else:
                    con.execute("BEGIN IMMEDIATE")
                    for stmt in sp08_core._split_sql_statements(sql_text):
                        con.execute(stmt)
                elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
                con.execute(
                    f"INSERT INTO {tbl}(version, direction, checksum_sha256, status, actor, elapsed_ms, applied_at) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (ver, "UP", digest, "SUCCESS", actor, elapsed_ms, now_iso),
                )
                con.commit()
                applied_now.append(ver)
            except Exception:
                con.rollback()
                raise

        return {
            "ok": True,
            "backend": "postgresql" if is_pg else "sqlite",
            "applied_versions": applied_now,
            "current_applied": sorted(_current_applied_map(con, is_pg=is_pg).keys()),
            "history": _list_history(con, is_pg=is_pg),
        }
    finally:
        if is_pg:
            try:
                con.execute(f"SELECT pg_advisory_unlock({PG_MIGRATION_ADVISORY_LOCK_KEY})")
                con.commit()
            except Exception:
                pass
        if store is not None:
            store.close()
        else:
            con.close()


def rollback_migration(
    *,
    target_version: str,
    migrations_dir: Path | None = None,
    db_path: str | None = None,
    pg_dsn: str | None = None,
    actor: str = "sp12_migration_runner",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Rollback có kiểm soát 1 phiên bản migration (từ thư mục `down/`) kèm lịch sử thực thi."""
    mdir = Path(migrations_dir or (ROOT / "deploy" / "migrations"))
    down_map = dict(_discover_migrations(mdir, "down"))
    if target_version not in down_map:
        raise FileNotFoundError(f"Không tìm thấy tệp migration DOWN cho phiên bản '{target_version}'")
    down_path = down_map[target_version]
    sql_text = down_path.read_text(encoding="utf-8")
    digest = _sha256_text(sql_text)

    if dry_run:
        return {
            "ok": True,
            "mode": "DRY_RUN",
            "target_version": target_version,
            "down_file": down_path.name,
            "checksum_sha256": digest,
        }

    con, is_pg, store = _open_migration_connection(db_path=db_path, pg_dsn=pg_dsn)
    tbl = "ops.schema_migration_history" if is_pg else "schema_migration_history"
    try:
        if is_pg:
            con.execute(f"SELECT pg_advisory_lock({PG_MIGRATION_ADVISORY_LOCK_KEY})")
        _ensure_history_table(con, is_pg=is_pg)
        t0 = time.monotonic()
        now_iso = datetime.now(TZ_VN).isoformat(timespec="seconds")
        try:
            if is_pg:
                for stmt in sp08_core._split_sql_statements(sql_text):
                    con.execute(stmt)
            else:
                con.execute("BEGIN IMMEDIATE")
                for stmt in sp08_core._split_sql_statements(sql_text):
                    con.execute(stmt)
            elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
            con.execute(
                f"INSERT INTO {tbl}(version, direction, checksum_sha256, status, actor, elapsed_ms, applied_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (target_version, "DOWN", digest, "SUCCESS", actor, elapsed_ms, now_iso),
            )
            con.commit()
        except Exception:
            con.rollback()
            raise
        return {
            "ok": True,
            "backend": "postgresql" if is_pg else "sqlite",
            "rolled_back": target_version,
            "current_applied": sorted(_current_applied_map(con, is_pg=is_pg).keys()),
            "history": _list_history(con, is_pg=is_pg),
        }
    finally:
        if is_pg:
            try:
                con.execute(f"SELECT pg_advisory_unlock({PG_MIGRATION_ADVISORY_LOCK_KEY})")
                con.commit()
            except Exception:
                pass
        if store is not None:
            store.close()
        else:
            con.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SP-12 Transactional Migration Runner (UP/DOWN + Checksum + Lock)", allow_abbrev=False)
    parser.add_argument("action", choices=("up", "down"))
    parser.add_argument("--migrations-dir", default=str(ROOT / "deploy" / "migrations"))
    parser.add_argument("--pg-dsn", default=os.environ.get("DQ_PG_DSN", ""))
    parser.add_argument("--db-path", default=None)
    parser.add_argument("--target-version", default="")
    parser.add_argument("--actor", default="sp12_migration_runner")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    if args.action == "up":
        res = apply_migrations(
            migrations_dir=Path(args.migrations_dir),
            db_path=args.db_path,
            pg_dsn=args.pg_dsn or None,
            actor=args.actor,
            dry_run=args.dry_run,
        )
    else:
        if not args.target_version:
            raise SystemExit("Cần truyền --target-version khi chạy rollback down")
        res = rollback_migration(
            target_version=args.target_version,
            migrations_dir=Path(args.migrations_dir),
            db_path=args.db_path,
            pg_dsn=args.pg_dsn or None,
            actor=args.actor,
            dry_run=args.dry_run,
        )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
