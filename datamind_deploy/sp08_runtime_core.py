"""SP-08 (Agents 1, 2, 3, 4, 6): Lõi vận hành liên tục chuẩn Production.

Khắc phục triệt để F-75..F-80:
- F-75: InjectableClock + BusinessTimeResolver (Asia/Ho_Chi_Minh), hỗ trợ D0/D-1/hourly/daily/weekly/monthly,
        ngày lễ, settle window, maintenance window, catch-up & backfill — KHÔNG còn ngày cố định 2026-12-20.
- F-76: Phân tách trạng thái hoàn thành nghiệp vụ vs lỗi kỹ thuật (UNAVAILABLE/TIMEOUT/INSUFFICIENT_DATA/RETRY_PENDING),
        retry backoff cấu hình & tự đánh giá lại khi nguồn phục hồi/dữ liệu đến muộn.
- F-77: Tách biệt tuyệt đối DemoSourceProvider và ProductionSourceProvider (Production không tạo SyntheticSourceDB).
- F-78: OperationalStore abstraction (SQLiteOperationalStore cho local/demo; PostgresOperationalStore cho production;
        không fallback SQLite âm thầm khi production_mode=True).
- F-79: ProductionNotificationTransport (Email/Webhook/Kafka, aggregate_only không PII, dry_run mặc định theo Q-58;
        loại bỏ FakeDeliveryTransport khỏi production) + SLAEscalationEngine + Daily/Weekly Digest.
- F-80: DistributedLeaseManager bền vững trong DB (atomic BEGIN IMMEDIATE / PG ON CONFLICT, fencing_token,
        heartbeat, lease expiry & crash recovery) chống chạy trùng giữa nhiều worker/tiến trình.
"""
from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
import importlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import threading
import uuid
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT / "dq_ew"), str(ROOT / "datamind_deploy"), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import delivery_reliability as dr
import engine as dq_engine
import notifiers
import sp06_ops_worker as ops_worker

TZ_VN = timezone(timedelta(hours=7))

# Phân loại trạng thái chạy rõ ràng (Agent 2 / F-76):
# Chỉ TERMINAL_BUSINESS_STATUSES mới được xem là đã hoàn tất đánh giá nghiệp vụ cho kỳ đó!
TERMINAL_BUSINESS_STATUSES = frozenset({
    "PASS",
    "ALERT_WARN",
    "ALERT_FAIL",
    "SHADOW_PASS",
    "SHADOW_WARN",
    "SHADOW_FAIL",
    # Vi phạm nhưng chưa đủ số kỳ liên tiếp cấu hình (consecutive_n): kỳ đã đánh giá xong, chưa mở sự cố
    "BREACH_UNCONFIRMED",
})

NON_TERMINAL_RETRYABLE_STATUSES = frozenset({
    "UNAVAILABLE",
    "TIMEOUT",
    "INSUFFICIENT_DATA",
    "RETRY_PENDING",
    "SUPPRESSED_MAINTENANCE",
    "WAITING_SETTLE",
    "INTERRUPTED_RECOVERED",
    "RUNNING",
})

EXHAUSTED_RETRY_STATUSES = frozenset({
    "RETRY_EXHAUSTED",
})


class LeaseExpiredOrStolenError(RuntimeError):
    """Phát sinh khi worker mất quyền sở hữu lease (hết hạn hoặc bị worker khác tiếp quản) tại thời điểm ghi nguyên tử."""

SP08_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sp08_worker_lease (
    lease_key TEXT PRIMARY KEY,
    monitor_id TEXT NOT NULL,
    observed_for TEXT NOT NULL,
    worker_id TEXT NOT NULL,
    fencing_token INTEGER NOT NULL DEFAULT 1,
    state TEXT NOT NULL,
    acquired_at TEXT NOT NULL,
    heartbeat_at TEXT NOT NULL,
    lease_expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_sp08_lease_exp ON sp08_worker_lease(state, lease_expires_at);

CREATE TABLE IF NOT EXISTS sp08_worker_heartbeat (
    worker_id TEXT PRIMARY KEY,
    role TEXT NOT NULL,
    status TEXT NOT NULL,
    last_heartbeat_at TEXT NOT NULL,
    current_task TEXT,
    processed_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sp08_monitor_retry_state (
    retry_key TEXT PRIMARY KEY,
    monitor_id TEXT NOT NULL,
    observed_for TEXT NOT NULL,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    max_retries INTEGER NOT NULL DEFAULT 3,
    last_status TEXT NOT NULL,
    last_error TEXT,
    next_retry_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sp08_sla_escalation (
    escalation_key TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    level INTEGER NOT NULL,
    target_team TEXT NOT NULL,
    overdue_minutes INTEGER NOT NULL,
    notified_delivery_id TEXT,
    escalated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sp08_digest_log (
    digest_id TEXT PRIMARY KEY,
    period_type TEXT NOT NULL,
    tier INTEGER NOT NULL,
    business_date TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


# ==========================================================
# Agent 1: InjectableClock & BusinessTimeResolver (F-75)
# ==========================================================
class InjectableClock:
    """Đồng hồ có thể tiêm thời gian cho kiểm thử liên tục >= 30 ngày không cần chờ thời gian thực."""

    def __init__(self, initial_dt: datetime | None = None) -> None:
        self._fixed_dt: datetime | None = self._ensure_tz(initial_dt) if initial_dt is not None else None
        self._lock = threading.Lock()

    @staticmethod
    def _ensure_tz(dt: datetime) -> datetime:
        if dt.tzinfo is None:
            return dt.replace(tzinfo=TZ_VN)
        return dt.astimezone(TZ_VN)

    def now(self) -> datetime:
        with self._lock:
            if self._fixed_dt is not None:
                return self._fixed_dt
            return datetime.now(TZ_VN)

    def now_iso(self) -> str:
        return self.now().isoformat(timespec="seconds")

    def now_ms(self) -> int:
        return int(self.now().timestamp() * 1000)

    def set(self, dt: datetime) -> datetime:
        with self._lock:
            self._fixed_dt = self._ensure_tz(dt)
            return self._fixed_dt

    def advance(self, *, days: int = 0, hours: int = 0, minutes: int = 0, seconds: int = 0) -> datetime:
        with self._lock:
            base = self._fixed_dt if self._fixed_dt is not None else datetime.now(TZ_VN)
            self._fixed_dt = base + timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds)
            return self._fixed_dt

    def use_system_time(self) -> None:
        with self._lock:
            self._fixed_dt = None


class BusinessTimeResolver:
    """Giải quyết thời gian nghiệp vụ theo Asia/Ho_Chi_Minh, tách bạch 6 mốc thời gian (Agent 1 / F-75)."""

    SUPPORTED_CADENCES = frozenset({"D0", "D-1", "hourly", "daily", "weekly", "monthly"})

    @staticmethod
    def resolve_period(
        execution_time: datetime,
        *,
        cadence: str = "D-1",
        expected_arrival_hm: str = "06:00",
        settle_window_min: int = 0,
        holidays: set[str] | None = None,
        explicit_observed_for: str | None = None,
    ) -> dict[str, Any]:
        """Tính execution_time, business_date, observed_for, partition_date, expected_arrival_time, settle_ready."""
        exec_dt = InjectableClock._ensure_tz(execution_time)
        biz_date = exec_dt.date()
        cad = str(cadence or "D-1").strip()
        if cad not in BusinessTimeResolver.SUPPORTED_CADENCES:
            cad = "D-1"

        if explicit_observed_for:
            obs_for = str(explicit_observed_for).strip()
            part_date = obs_for[:10] if len(obs_for) >= 10 else biz_date.isoformat()
        elif cad == "D0":
            obs_for = biz_date.isoformat()
            part_date = obs_for
        elif cad in ("D-1", "daily"):
            target = biz_date - timedelta(days=1)
            obs_for = target.isoformat()
            part_date = obs_for
        elif cad == "hourly":
            prev_hr = exec_dt - timedelta(hours=1)
            obs_for = prev_hr.strftime("%Y-%m-%dT%H")
            part_date = prev_hr.date().isoformat()
        elif cad == "weekly":
            # Đánh giá tuần hoàn tất gần nhất (ISO week)
            prev_wk = biz_date - timedelta(days=7)
            iso_y, iso_w, _ = prev_wk.isocalendar()
            obs_for = f"{iso_y}-W{iso_w:02d}"
            part_date = prev_wk.isoformat()
        else:  # monthly — tháng trước (xử lý đúng chuyển năm tháng 01 -> tháng 12 năm trước!)
            first_of_month = biz_date.replace(day=1)
            prev_month_last = first_of_month - timedelta(days=1)
            obs_for = prev_month_last.strftime("%Y-%m")
            part_date = prev_month_last.isoformat()

        # Tính expected_arrival_time theo expected_arrival_hm trong ngày chạy
        try:
            hh, mm = [int(x) for x in str(expected_arrival_hm or "06:00").split(":")[:2]]
        except Exception:
            hh, mm = 6, 0
        expected_arrival_dt = exec_dt.replace(hour=hh, minute=mm, second=0, microsecond=0)
        settle_until_dt = expected_arrival_dt + timedelta(minutes=max(0, int(settle_window_min or 0)))
        in_settle_window = (int(settle_window_min or 0) > 0) and (expected_arrival_dt <= exec_dt < settle_until_dt)
        hol_set = holidays or set()
        is_holiday = (part_date in hol_set) or (biz_date.isoformat() in hol_set)

        return {
            "execution_time": exec_dt.isoformat(timespec="seconds"),
            "business_date": biz_date.isoformat(),
            "observed_for": obs_for,
            "partition_date": part_date,
            "cadence": cad,
            "expected_arrival_time": expected_arrival_dt.isoformat(timespec="seconds"),
            "settle_until": settle_until_dt.isoformat(timespec="seconds"),
            "in_settle_window": in_settle_window,
            "is_holiday": is_holiday,
            "timezone": "Asia/Ho_Chi_Minh",
        }

    @staticmethod
    def generate_backfill_periods(start_date_str: str, end_date_str: str, *, cadence: str = "D-1") -> list[str]:
        """Sinh danh sách kỳ dữ liệu cho backfill / catch-up (hỗ trợ qua ranh giới tháng/năm)."""
        d0 = date.fromisoformat(start_date_str[:10])
        d1 = date.fromisoformat(end_date_str[:10])
        if d1 < d0:
            raise ValueError("end_date phải >= start_date khi backfill")
        out: list[str] = []
        seen: set[str] = set()
        cur = d0
        while cur <= d1:
            if cadence == "monthly":
                key = cur.strftime("%Y-%m")
            elif cadence == "weekly":
                iy, iw, _ = cur.isocalendar()
                key = f"{iy}-W{iw:02d}"
            elif cadence == "hourly":
                for h in range(24):
                    hk = f"{cur.isoformat()}T{h:02d}"
                    if hk not in seen:
                        seen.add(hk)
                        out.append(hk)
                cur += timedelta(days=1)
                continue
            else:
                key = cur.isoformat()
            if key not in seen:
                seen.add(key)
                out.append(key)
            cur += timedelta(days=1)
        return out

    @staticmethod
    def compute_data_lag_minutes(execution_time: datetime, watermark_iso: str | None) -> float | None:
        if not watermark_iso:
            return None
        try:
            wm = datetime.fromisoformat(str(watermark_iso))
            if wm.tzinfo is None:
                wm = wm.replace(tzinfo=TZ_VN)
            ex = InjectableClock._ensure_tz(execution_time)
            return round(max(0.0, (ex - wm).total_seconds() / 60.0), 2)
        except Exception:
            return None


# ==========================================================
# Agent 3: Operational Storage Abstraction (F-78, F-81)
# ==========================================================
class _DictRow(dict):
    """Hàng kết quả tương thích cả truy cập theo tên cột row['col'], chỉ số row[0] và dict(row)."""

    def __init__(self, columns: list[str], values: tuple[Any, ...]) -> None:
        super().__init__(zip(columns, values))
        self._values = tuple(values)

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)


def _split_sql_statements(script: str) -> list[str]:
    """Tách kịch bản DDL thành từng câu lệnh SQL an toàn (tôn trọng chuỗi nháy đơn và block dollar-quoted $$...$$)."""
    stmts: list[str] = []
    buf: list[str] = []
    in_single = False
    in_dollar = False
    i = 0
    n = len(script)
    while i < n:
        if not in_single and not in_dollar and script.startswith("--", i):
            end = script.find("\n", i)
            if end < 0:
                break
            i = end
        if not in_single and script.startswith("$$", i):
            in_dollar = not in_dollar
            buf.append("$$")
            i += 2
            continue
        ch = script[i]
        if not in_dollar and ch == "'" and not in_single:
            in_single = True
            buf.append(ch)
        elif not in_dollar and ch == "'" and in_single:
            if i + 1 < n and script[i + 1] == "'":
                buf.append("''")
                i += 1
            else:
                in_single = False
                buf.append(ch)
        elif ch == ";" and not in_single and not in_dollar:
            stmt = "".join(buf).strip()
            if stmt:
                stmts.append(stmt)
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


def translate_sqlite_sql_to_postgres(sql: str, *, bind_parameters: bool = True) -> str:
    """Chuyển đổi câu lệnh SQL tham số hóa sang cú pháp PostgreSQL chuẩn (%s, BIGSERIAL, không dùng SQLite rowid)."""
    import re as _re
    out_chars: list[str] = []
    in_single = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'" and not in_single:
            in_single = True
            out_chars.append(ch)
        elif ch == "'" and in_single:
            if i + 1 < n and sql[i + 1] == "'":
                out_chars.append("''")
                i += 1
            else:
                in_single = False
                out_chars.append(ch)
        elif ch == "?" and not in_single and bind_parameters:
            out_chars.append("%s")
        else:
            out_chars.append(ch)
        i += 1
    translated = "".join(out_chars)
    translated = _re.sub(r"\bINTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT\b", "BIGSERIAL PRIMARY KEY", translated, flags=_re.IGNORECASE)
    return translated


class _PostgresCursorResult:
    """Kết quả truy vấn chuẩn hóa từ cursor DB-API 2.0 PostgreSQL (đóng cursor ngay sau khi đọc)."""

    def __init__(self, rows: list[_DictRow], rowcount: int) -> None:
        self._rows = rows
        self._idx = 0
        self.rowcount = rowcount

    def fetchone(self) -> _DictRow | None:
        if self._idx < len(self._rows):
            r = self._rows[self._idx]
            self._idx += 1
            return r
        return None

    def fetchall(self) -> list[_DictRow]:
        rest = self._rows[self._idx:]
        self._idx = len(self._rows)
        return rest

    def __iter__(self):
        return iter(self.fetchall())


class PostgresConnectionAdapter:
    """Adapter DB-API 2.0 cho PostgreSQL: dịch placeholder '?' -> '%s', ánh xạ cột theo cursor.description,
    tuyệt đối KHÔNG gọi API SQLite (executescript / PRAGMA / sqlite3.connect)."""

    backend_type = "postgresql"

    def __init__(self, raw_con: Any) -> None:
        self._raw = raw_con

    def execute(self, sql: str, params: Any = ()) -> _PostgresCursorResult:
        pg_sql = translate_sqlite_sql_to_postgres(sql).strip()
        if pg_sql.upper() in ("BEGIN", "BEGIN IMMEDIATE", "BEGIN EXCLUSIVE"):
            return _PostgresCursorResult([], 0)
        if pg_sql.upper() == "COMMIT":
            self._raw.commit()
            return _PostgresCursorResult([], 0)
        if pg_sql.upper() == "ROLLBACK":
            self._raw.rollback()
            return _PostgresCursorResult([], 0)
        cur = self._raw.cursor()
        try:
            if params:
                cur.execute(pg_sql, tuple(params))
            else:
                cur.execute(pg_sql)
            rows: list[_DictRow] = []
            if getattr(cur, "description", None):
                cols = [d[0] for d in cur.description]
                rows = [_DictRow(cols, r) for r in cur.fetchall()]
            rc = int(getattr(cur, "rowcount", 0) or 0)
            return _PostgresCursorResult(rows, rc)
        finally:
            cur.close()

    def execute_ddl(self, script: str) -> int:
        stmts = _split_sql_statements(script)
        executed = 0
        cur = self._raw.cursor()
        try:
            for stmt in stmts:
                pg_stmt = translate_sqlite_sql_to_postgres(stmt, bind_parameters=False)
                cur.execute(pg_stmt)
                executed += 1
        finally:
            cur.close()
        self._raw.commit()
        return executed

    def commit(self) -> None:
        self._raw.commit()

    def rollback(self) -> None:
        self._raw.rollback()

    def close(self) -> None:
        self._raw.close()


class OperationalStore:
    """Lớp trừu tượng lưu trữ trạng thái vận hành (SQLite cho local/demo; PostgreSQL cho production)."""

    backend_type: str = "base"
    is_production_safe: bool = False
    verification_status: str = "UNVERIFIED"

    def connect(self) -> Any:
        raise NotImplementedError

    def execute_ddl(self, script: str) -> None:
        raise NotImplementedError

    @contextmanager
    def atomic_transaction(self):
        raise NotImplementedError

    def check_health(self) -> dict[str, Any]:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError


class SQLiteOperationalStore(OperationalStore):
    """Triển khai OperationalStore trên SQLite (CHỈ dùng cho local/demo, bật WAL + busy_timeout)."""

    backend_type = "sqlite"
    is_production_safe = False
    verification_status = "VERIFIED_LOCAL"

    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = str(db_path)
        self.con = sqlite3.connect(self.db_path, check_same_thread=False, timeout=10.0)
        self.con.row_factory = sqlite3.Row
        if self.db_path != ":memory:":
            try:
                self.con.execute("PRAGMA journal_mode=WAL")
                self.con.execute("PRAGMA busy_timeout=5000")
            except sqlite3.OperationalError:
                pass
        self.con.execute("PRAGMA foreign_keys=ON")

    def connect(self) -> sqlite3.Connection:
        return self.con

    def execute_ddl(self, script: str) -> None:
        self.con.executescript(script)
        self.con.commit()

    @contextmanager
    def atomic_transaction(self):
        """Giao dịch nguyên tử cho distributed lease (BEGIN IMMEDIATE chống race condition giữa 2 process)."""
        if self.db_path == ":memory:":
            yield self.con
            self.con.commit()
            return
        with closing(sqlite3.connect(self.db_path, timeout=10.0, isolation_level=None)) as tx_con:
            tx_con.row_factory = sqlite3.Row
            tx_con.execute("PRAGMA busy_timeout=5000")
            tx_con.execute("BEGIN IMMEDIATE")
            try:
                yield tx_con
                tx_con.execute("COMMIT")
            except Exception:
                try:
                    tx_con.execute("ROLLBACK")
                except Exception:
                    pass
                raise

    def check_health(self) -> dict[str, Any]:
        try:
            ok = bool(self.con.execute("SELECT 1").fetchone())
            return {"ok": ok, "backend": "sqlite", "verification_status": self.verification_status, "production_safe": False}
        except Exception as exc:
            return {"ok": False, "backend": "sqlite", "error": str(exc), "production_safe": False}

    def close(self) -> None:
        try:
            self.con.close()
        except Exception:
            pass


class PostgresOperationalStore(OperationalStore):
    """Triển khai OperationalStore trên PostgreSQL (bắt buộc cho production — không fallback SQLite âm thầm, F-78 & F-81)."""

    backend_type = "postgresql"
    is_production_safe = True

    def __init__(self, dsn: str, *, connection_factory=None) -> None:
        self.dsn = str(dsn or "").strip()
        if not self.dsn:
            raise ValueError("F-78: Thiếu DQ_PG_DSN để khởi tạo PostgresOperationalStore")
        self._connection_factory = connection_factory
        self.driver_name = self._detect_driver()
        self.raw_con = None
        self.con: PostgresConnectionAdapter | None = None
        if connection_factory is not None:
            self.raw_con = connection_factory(self.dsn)
            # F-81: Không bao giờ đánh dấu LIVE PG VERIFIED khi chạy bằng mock connection_factory!
            self.verification_status = "UNVERIFIED_ON_LIVE_PG_MOCK_API"
        elif self.driver_name:
            mod = importlib.import_module(self.driver_name)
            self.raw_con = mod.connect(self.dsn)
            self.verification_status = "UNVERIFIED_ON_LIVE_PG"
        else:
            self.verification_status = "UNVERIFIED_DRIVER_MISSING"
            raise RuntimeError(
                "F-78: Không tìm thấy driver PostgreSQL (psycopg / psycopg2) trong môi trường hiện tại — "
                "từ chối fallback SQLite âm thầm ở chế độ production (UNVERIFIED_ON_LIVE_PG)."
            )
        self.con = PostgresConnectionAdapter(self.raw_con)

    @staticmethod
    def _detect_driver() -> str | None:
        for name in ("psycopg", "psycopg2"):
            try:
                if importlib.util.find_spec(name) is not None:
                    return name
            except (ModuleNotFoundError, ValueError):
                continue
        return None

    def execute_ddl(self, script: str) -> None:
        if self.con is None:
            raise RuntimeError("F-81: Kết nối PostgreSQL chưa được khởi tạo")
        self.con.execute_ddl(script)

    @contextmanager
    def atomic_transaction(self):
        """Giao dịch nguyên tử trên PostgreSQL (commit khi thành công, rollback khi lỗi — không dùng BEGIN IMMEDIATE SQLite)."""
        if self.con is None:
            raise RuntimeError("F-81: Kết nối PostgreSQL chưa được khởi tạo")
        try:
            yield self.con
            self.con.commit()
        except Exception:
            try:
                self.con.rollback()
            except Exception:
                pass
            raise

    def apply_migrations(self, migration_dir: Path) -> list[str]:
        """Áp dụng lần lượt 001_sp06_up.sql -> 002_sp07_up.sql -> 003_sp08_up.sql trên PostgreSQL."""
        applied = []
        for fname in ("001_sp06_up.sql", "002_sp07_up.sql", "003_sp08_up.sql"):
            fpath = Path(migration_dir) / fname
            if fpath.is_file():
                self.execute_ddl(fpath.read_text(encoding="utf-8"))
                applied.append(fname)
        return applied

    def connect(self) -> PostgresConnectionAdapter:
        if self.con is None:
            raise RuntimeError("F-81: Kết nối PostgreSQL chưa được khởi tạo")
        return self.con

    def check_health(self) -> dict[str, Any]:
        if self.con is None:
            return {"ok": False, "backend": "postgresql", "verification_status": self.verification_status, "error": "Chưa mở kết nối PostgreSQL"}
        try:
            ok = bool(self.con.execute("SELECT 1").fetchone())
            return {"ok": ok, "backend": "postgresql", "driver": self.driver_name or "injected_mock", "verification_status": self.verification_status, "production_safe": True}
        except Exception as exc:
            return {"ok": False, "backend": "postgresql", "error": str(exc), "verification_status": self.verification_status, "production_safe": True}

    def close(self) -> None:
        if self.con is not None:
            try:
                self.con.close()
            except Exception:
                pass


def create_operational_store(
    *,
    db_path: str = ":memory:",
    production_mode: bool = False,
    pg_dsn: str | None = None,
    storage_backend: OperationalStore | None = None,
    allow_local_sqlite_in_prod: bool = False,
    allow_in_memory_prod_test: bool = False,
) -> OperationalStore:
    """Nhà máy chọn tầng lưu trữ vận hành; cấm fallback SQLite âm thầm trong production (F-78)."""
    if storage_backend is not None:
        return storage_backend

    eff_dsn = (pg_dsn if pg_dsn is not None else os.environ.get("DQ_PG_DSN", "")).strip()
    if production_mode:
        if eff_dsn:
            return PostgresOperationalStore(eff_dsn)
        if allow_local_sqlite_in_prod or (allow_in_memory_prod_test and str(db_path) == ":memory:"):
            return SQLiteOperationalStore(db_path)
        raise RuntimeError(
            "F-78: Chế độ production bắt buộc cấu hình DQ_PG_DSN (PostgreSQL operational store). "
            "Hệ thống từ chối fallback âm thầm sang SQLite!"
        )
    return SQLiteOperationalStore(db_path)


# ==========================================================
# Agent 2: Distributed Lease & Heartbeat Manager (F-80)
# ==========================================================
class DistributedLeaseManager:
    """Khóa thực thi phân tán lưu bền vững trong DB (chống trùng nhiều process/worker, heartbeat & crash recovery)."""

    def __init__(self, store: OperationalStore, lock: threading.RLock, clock: InjectableClock) -> None:
        self.store = store
        self._lock = lock
        self.clock = clock

    def ensure_schema(self) -> None:
        with self._lock:
            self.store.execute_ddl(SP08_SCHEMA_SQL)

    def record_worker_heartbeat(self, worker_id: str, *, role: str = "scheduler", status: str = "ALIVE", current_task: str | None = None, inc_processed: int = 0) -> dict[str, Any]:
        now = self.clock.now_iso()
        with self._lock:
            with self.store.atomic_transaction() as tx:
                row = tx.execute("SELECT processed_count FROM sp08_worker_heartbeat WHERE worker_id=?", (worker_id,)).fetchone()
                cnt = (int(row["processed_count"]) if row else 0) + int(inc_processed)
                tx.execute(
                    "INSERT INTO sp08_worker_heartbeat(worker_id, role, status, last_heartbeat_at, current_task, processed_count) "
                    "VALUES(?,?,?,?,?,?) "
                    "ON CONFLICT(worker_id) DO UPDATE SET role=excluded.role, status=excluded.status, "
                    "last_heartbeat_at=excluded.last_heartbeat_at, current_task=excluded.current_task, processed_count=excluded.processed_count",
                    (worker_id, role, status, now, current_task, cnt),
                )
        return {"worker_id": worker_id, "role": role, "status": status, "last_heartbeat_at": now, "processed_count": cnt}

    def acquire_monitor_lease(
        self,
        monitor_id: str,
        observed_for: str,
        *,
        worker_id: str,
        lease_ttl_s: int = 120,
        now_dt: datetime | None = None,
    ) -> dict[str, Any]:
        """Chiếm lease nguyên tử theo (monitor_id, observed_for); tự thu hồi lease hết hạn của worker crash."""
        cur_dt = InjectableClock._ensure_tz(now_dt) if now_dt is not None else self.clock.now()
        now_iso = cur_dt.isoformat(timespec="seconds")
        exp_iso = (cur_dt + timedelta(seconds=max(5, int(lease_ttl_s)))).isoformat(timespec="seconds")
        lease_key = f"{monitor_id}|{observed_for}"

        lock_suffix = " FOR UPDATE" if getattr(self.store, "backend_type", "sqlite") == "postgresql" else ""
        with self._lock:
            with self.store.atomic_transaction() as tx:
                row = tx.execute(f"SELECT * FROM sp08_worker_lease WHERE lease_key=?{lock_suffix}", (lease_key,)).fetchone()
                if row is not None and row["state"] == "HELD":
                    existing_exp = datetime.fromisoformat(str(row["lease_expires_at"]))
                    if existing_exp.tzinfo is None:
                        existing_exp = existing_exp.replace(tzinfo=TZ_VN)
                    if existing_exp > cur_dt and row["worker_id"] != worker_id:
                        return {
                            "acquired": False,
                            "lease_key": lease_key,
                            "held_by": row["worker_id"],
                            "fencing_token": int(row["fencing_token"]),
                            "lease_expires_at": row["lease_expires_at"],
                            "reason": f"Monitor đang được giữ bởi worker '{row['worker_id']}' đến {row['lease_expires_at']}",
                        }
                    old_token = int(row["fencing_token"])
                    new_token = old_token + 1
                    cur = tx.execute(
                        "UPDATE sp08_worker_lease SET worker_id=?, fencing_token=?, state='HELD', acquired_at=?, heartbeat_at=?, lease_expires_at=? "
                        "WHERE lease_key=? AND fencing_token=?",
                        (worker_id, new_token, now_iso, now_iso, exp_iso, lease_key, old_token),
                    )
                    if int(cur.rowcount or 0) != 1:
                        latest = tx.execute("SELECT * FROM sp08_worker_lease WHERE lease_key=?", (lease_key,)).fetchone()
                        return {
                            "acquired": False,
                            "lease_key": lease_key,
                            "held_by": latest["worker_id"] if latest else "unknown",
                            "fencing_token": int(latest["fencing_token"]) if latest else new_token,
                            "lease_expires_at": latest["lease_expires_at"] if latest else exp_iso,
                            "reason": "Lease vừa được worker khác tiếp quản đồng thời (CAS conflict)",
                        }
                    return {
                        "acquired": True,
                        "reclaimed_stale": row["worker_id"] != worker_id,
                        "lease_key": lease_key,
                        "worker_id": worker_id,
                        "fencing_token": new_token,
                        "lease_expires_at": exp_iso,
                    }

                if row is not None:
                    old_token = int(row["fencing_token"])
                    new_token = old_token + 1
                    cur = tx.execute(
                        "UPDATE sp08_worker_lease SET worker_id=?, fencing_token=?, state='HELD', acquired_at=?, heartbeat_at=?, lease_expires_at=? "
                        "WHERE lease_key=? AND fencing_token=?",
                        (worker_id, new_token, now_iso, now_iso, exp_iso, lease_key, old_token),
                    )
                    if int(cur.rowcount or 0) != 1:
                        latest = tx.execute("SELECT * FROM sp08_worker_lease WHERE lease_key=?", (lease_key,)).fetchone()
                        return {
                            "acquired": False,
                            "lease_key": lease_key,
                            "held_by": latest["worker_id"] if latest else "unknown",
                            "fencing_token": int(latest["fencing_token"]) if latest else new_token,
                            "lease_expires_at": latest["lease_expires_at"] if latest else exp_iso,
                            "reason": "Lease vừa được worker khác chiếm đồng thời (CAS conflict)",
                        }
                    return {
                        "acquired": True,
                        "reclaimed_stale": False,
                        "lease_key": lease_key,
                        "worker_id": worker_id,
                        "fencing_token": new_token,
                        "lease_expires_at": exp_iso,
                    }

                # Lease chưa tồn tại: dùng ON CONFLICT DO NOTHING + kiểm tra rowcount để bảo đảm chỉ ĐÚNG 1 worker thắng
                cur = tx.execute(
                    "INSERT INTO sp08_worker_lease(lease_key, monitor_id, observed_for, worker_id, fencing_token, state, acquired_at, heartbeat_at, lease_expires_at) "
                    "VALUES(?,?,?,?,1,'HELD',?,?,?) "
                    "ON CONFLICT(lease_key) DO NOTHING",
                    (lease_key, monitor_id, observed_for, worker_id, now_iso, now_iso, exp_iso),
                )
                if int(cur.rowcount or 0) != 1:
                    latest = tx.execute("SELECT * FROM sp08_worker_lease WHERE lease_key=?", (lease_key,)).fetchone()
                    return {
                        "acquired": False,
                        "lease_key": lease_key,
                        "held_by": latest["worker_id"] if latest else "unknown",
                        "fencing_token": int(latest["fencing_token"]) if latest else 1,
                        "lease_expires_at": latest["lease_expires_at"] if latest else exp_iso,
                        "reason": "Lease mới vừa được worker khác khởi tạo đồng thời",
                    }
                return {
                    "acquired": True,
                    "reclaimed_stale": False,
                    "lease_key": lease_key,
                    "worker_id": worker_id,
                    "fencing_token": 1,
                    "lease_expires_at": exp_iso,
                }

    def renew_lease(self, lease_key: str, *, worker_id: str, fencing_token: int, lease_ttl_s: int = 120, now_dt: datetime | None = None) -> bool:
        """Gia hạn lease chỉ khi worker_id, fencing_token khớp VÀ lease chưa hết hạn (F-83)."""
        cur_dt = InjectableClock._ensure_tz(now_dt) if now_dt is not None else self.clock.now()
        now_iso = cur_dt.isoformat(timespec="seconds")
        exp_iso = (cur_dt + timedelta(seconds=max(5, int(lease_ttl_s)))).isoformat(timespec="seconds")
        with self._lock:
            with self.store.atomic_transaction() as tx:
                if not self._verify_lease_row(tx, lease_key, worker_id=worker_id, fencing_token=fencing_token, cur_dt=cur_dt):
                    return False
                cur = tx.execute(
                    "UPDATE sp08_worker_lease SET heartbeat_at=?, lease_expires_at=? "
                    "WHERE lease_key=? AND worker_id=? AND fencing_token=? AND state='HELD'",
                    (now_iso, exp_iso, lease_key, worker_id, int(fencing_token)),
                )
                return int(cur.rowcount or 0) == 1

    def release_lease(self, lease_key: str, *, worker_id: str, fencing_token: int) -> bool:
        """Giải phóng lease có kiểm tra fencing_token."""
        with self._lock:
            with self.store.atomic_transaction() as tx:
                cur = tx.execute(
                    "UPDATE sp08_worker_lease SET state='RELEASED', heartbeat_at=? "
                    "WHERE lease_key=? AND worker_id=? AND fencing_token=? AND state='HELD'",
                    (self.clock.now_iso(), lease_key, worker_id, int(fencing_token)),
                )
                return int(cur.rowcount or 0) == 1

    @staticmethod
    def _parse_iso_tz(ts_str: str | None) -> datetime | None:
        if not ts_str:
            return None
        try:
            dt = datetime.fromisoformat(str(ts_str))
            return dt.replace(tzinfo=TZ_VN) if dt.tzinfo is None else dt.astimezone(TZ_VN)
        except Exception:
            return None

    def _verify_lease_row(self, tx: Any, lease_key: str, *, worker_id: str, fencing_token: int, cur_dt: datetime) -> bool:
        """Kiểm tra nguyên tử lease còn hiệu lực: state='HELD', worker_id, fencing_token VÀ lease_expires_at > cur_dt (F-83)."""
        lock_suffix = " FOR UPDATE" if getattr(self.store, "backend_type", "sqlite") == "postgresql" else ""
        row = tx.execute(
            f"SELECT worker_id, fencing_token, state, lease_expires_at FROM sp08_worker_lease WHERE lease_key=?{lock_suffix}",
            (lease_key,),
        ).fetchone()
        if not row:
            return False
        if row["state"] != "HELD" or row["worker_id"] != worker_id or int(row["fencing_token"]) != int(fencing_token):
            return False
        exp_dt = self._parse_iso_tz(row["lease_expires_at"])
        if exp_dt is None or exp_dt <= cur_dt:
            return False
        return True

    def verify_fencing_token(self, lease_key: str, *, worker_id: str, fencing_token: int, now_dt: datetime | None = None) -> bool:
        """F-83: Bắt buộc kiểm tra đồng thời worker_id, fencing_token, state='HELD' VÀ lease_expires_at > cur_dt."""
        cur_dt = InjectableClock._ensure_tz(now_dt) if now_dt is not None else self.clock.now()
        with self._lock:
            return self._verify_lease_row(self.store.connect(), lease_key, worker_id=worker_id, fencing_token=fencing_token, cur_dt=cur_dt)

    def execute_fenced_write(
        self,
        lease_key: str,
        *,
        worker_id: str,
        fencing_token: int,
        write_fn,
        now_dt: datetime | None = None,
    ) -> Any:
        """F-83: Xác nhận quyền ghi (worker_id, fencing_token, lease_expires_at > now) VÀ thực thi ghi kết quả
        trong CÙNG một giao dịch nguyên tử; ném LeaseExpiredOrStolenError nếu đã hết hạn hoặc bị worker khác chiếm."""
        cur_dt = InjectableClock._ensure_tz(now_dt) if now_dt is not None else self.clock.now()
        with self._lock:
            with self.store.atomic_transaction() as tx:
                if not self._verify_lease_row(tx, lease_key, worker_id=worker_id, fencing_token=fencing_token, cur_dt=cur_dt):
                    raise LeaseExpiredOrStolenError(
                        f"F-83: Worker '{worker_id}' mất quyền ghi cho lease '{lease_key}' (token={fencing_token}, hết hạn hoặc bị tiếp quản tại {cur_dt.isoformat(timespec='seconds')})"
                    )
                return write_fn(tx)

    def list_active_leases(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self.store.connect().execute("SELECT * FROM sp08_worker_lease ORDER BY heartbeat_at DESC LIMIT 50").fetchall()]

    def list_worker_heartbeats(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self.store.connect().execute("SELECT * FROM sp08_worker_heartbeat ORDER BY last_heartbeat_at DESC LIMIT 30").fetchall()]


# ==========================================================
# Agent 6: Production Notification Transport, SLA Escalation & Digest (F-79)
# ==========================================================
class ProductionNotificationTransport:
    """Transport thông báo chuẩn cho production (Email/Webhook/Kafka, aggregate_only không PII, không phải FakeDeliveryTransport — F-79)."""

    def __init__(self, *, dry_run: bool = True, webhook_url: str | None = None, smtp_host: str | None = None, kafka_brokers: str | None = None, kafka_topic: str = "dq.alerts.out") -> None:
        self.dry_run = bool(dry_run)
        self.webhook_url = webhook_url
        self.smtp_host = smtp_host
        self.kafka_brokers = kafka_brokers
        self.kafka_topic = kafka_topic
        self._inner = ops_worker.NotifierOutboxTransport(dry_run=self.dry_run, webhook_url=webhook_url, smtp_host=smtp_host)
        self.sent_audit_log: list[dict[str, Any]] = []
        self.om_publish: Any = None  # DEC-85: đẩy một sự cố thành kết quả test case

    def send(
        self,
        *,
        channel: str,
        idempotency_key: str,
        priority: str,
        recipient: str,
        message: str,
        incident_id: str = "",
    ) -> dr.TransportResponse:
        # Bắt buộc lọc aggregate_only — không bao giờ truyền PII/raw row qua thông báo (R-25)
        safe_msg = dq_engine.sanitize_notification_message(str(message or ""), "aggregate_only")
        self._inner.dry_run = self.dry_run
        if channel == dr.OM_CHANNEL and not self.dry_run and self.om_publish:
            return self.om_publish(incident_id)
        if channel == "kafka":
            if self.dry_run:
                ack = f"kafka-dryrun-{uuid.uuid4().hex[:10]}"
                self.sent_audit_log.append({"channel": "kafka", "topic": self.kafka_topic, "priority": priority, "recipient": recipient, "message": safe_msg, "ack_id": ack, "dry_run": True})
                return dr.TransportResponse(ok=True, http_status=200, accepted_by_receiver=False, ack_id=ack, dry_run=True)  # F-89: mô phỏng không phải đã giao
            res = notifiers.publish_kafka_alert({"priority": priority, "recipient": recipient, "message": safe_msg, "idempotency_key": idempotency_key}, brokers=self.kafka_brokers, topic=self.kafka_topic)
            if res.get("sent"):
                return dr.TransportResponse(ok=True, http_status=200, accepted_by_receiver=True, ack_id=f"kafka-{idempotency_key[:12]}")
            return dr.TransportResponse(ok=False, http_status=503, accepted_by_receiver=False, retryable=True, error=str(res.get("reason") or "kafka_not_sent"))

        resp = self._inner.send(channel=channel, idempotency_key=idempotency_key, priority=priority, recipient=recipient, message=safe_msg)
        self.sent_audit_log.append({"channel": channel, "priority": priority, "recipient": recipient, "message": safe_msg, "ok": resp.ok, "ack_id": resp.ack_id, "dry_run": self.dry_run})
        return resp


class SLAEscalationEngine:
    """Agent 6: Kiểm tra quá hạn SLA theo phút, chuyển cấp P1/P2/P3 vào Outbox & sinh Digest ngày/tuần (aggregate_only)."""

    def __init__(self, service: Any, clock: InjectableClock) -> None:
        self.service = service
        self.clock = clock

    def check_and_escalate(self, *, now_dt: datetime | None = None, actor_id: str = "sp08_sla_engine") -> dict[str, Any]:
        cur_dt = InjectableClock._ensure_tz(now_dt) if now_dt is not None else self.clock.now()
        now_iso = cur_dt.isoformat(timespec="seconds")
        tier_sla = self.service.config_store.get_section("tier_sla")["value"]
        notif_cfg = self.service.config_store.get_section("notification_escalation")["value"]
        other_ch = dr.channels_for_other_messages(notif_cfg)
        esc_interval_min = max(5, int(notif_cfg.get("escalation_minutes", 30)))
        escalated: list[dict[str, Any]] = []

        with self.service._lock:
            open_rows = self.service.con.execute(
                "SELECT incident_id, title, domain, tier, priority, incident_status, detected_at, sla_deadline_at, team_id, assignee_id "
                "FROM spm05_incident WHERE incident_status != 'RESOLVED'"
            ).fetchall()

            for r in open_rows:
                try:
                    dl = datetime.fromisoformat(r["sla_deadline_at"])
                    if dl.tzinfo is None:
                        dl = dl.replace(tzinfo=TZ_VN)
                except Exception:
                    continue
                mins_left = int((dl - cur_dt).total_seconds() // 60)
                overdue_min = max(0, -mins_left)
                is_overdue = 1 if mins_left < 0 else 0
                self.service.con.execute(
                    "UPDATE spm05_incident SET sla_minutes_left=?, overdue=? WHERE incident_id=?",
                    (mins_left, is_overdue, r["incident_id"]),
                )
                if not is_overdue:
                    continue

                # Mức chuyển cấp: Level 1 ngay khi quá hạn, Level 2 sau +escalation_minutes
                level = 2 if overdue_min >= esc_interval_min else 1
                esc_key = f"{r['incident_id']}|L{level}"
                exists = self.service.con.execute("SELECT 1 FROM sp08_sla_escalation WHERE escalation_key=?", (esc_key,)).fetchone()
                if exists:
                    continue

                tcfg = tier_sla.get(f"tier_{r['tier']}", {})
                target_team = str(tcfg.get("escalation_team") or "")
                if target_team not in self.service.iam.teams_by_id:  # để trống, hoặc đội không còn trong danh mục: báo về đội phụ trách bảng thay vì gửi vào chỗ không có người
                    target_team = str(r["team_id"] or "team_ops")
                safe_msg = dq_engine.sanitize_notification_message(
                    f"[ESCALATION L{level}][{r['priority']}] Sự cố {r['incident_id']} quá hạn SLA {overdue_min} phút — chuyển cấp tới {target_team}",
                    "aggregate_only",
                )
                deliv = self.service.outbox.create_and_enqueue(
                    incident_id=r["incident_id"],
                    idempotency_key=f"esc-{esc_key}",
                    priority=r["priority"],
                    primary_channel=other_ch[0],
                    fallback_channel=other_ch[1],
                    recipient=target_team,
                    message=safe_msg,
                    max_attempts=int(notif_cfg.get("max_attempts", 3)),
                )
                self.service.con.execute(
                    "INSERT INTO sp08_sla_escalation VALUES(?,?,?,?,?,?,?)",
                    (esc_key, r["incident_id"], level, target_team, overdue_min, deliv["delivery_id"], now_iso),
                )
                self.service._audit(
                    actor_id, "SLAEngine", "sla_escalation", "incident", r["incident_id"], r["domain"],
                    f"overdue={overdue_min}m", f"ESCALATED_L{level}", safe_msg,
                )
                escalated.append({
                    "incident_id": r["incident_id"],
                    "priority": r["priority"],
                    "level": level,
                    "overdue_minutes": overdue_min,
                    "target_team": target_team,
                    "delivery_id": deliv["delivery_id"],
                })
            self.service.con.commit()

        drain = self.service.scheduler.outbox_worker.run_drain_cycle(max_batch=20)
        return {"checked_at": now_iso, "escalated_count": len(escalated), "escalations": escalated, "outbox_drain": drain}

    def generate_digest(self, *, period_type: str = "daily", tier: int | None = None, now_dt: datetime | None = None) -> dict[str, Any]:
        """Sinh bản tin tổng hợp (Digest ngày/tuần theo Tier) — chỉ chứa số liệu tổng hợp, 0 PII."""
        if period_type not in ("daily", "weekly"):
            raise ValueError("period_type phải là 'daily' hoặc 'weekly'")
        cur_dt = InjectableClock._ensure_tz(now_dt) if now_dt is not None else self.clock.now()
        biz_date = cur_dt.date().isoformat()
        tiers = [int(tier)] if tier is not None else [1, 2, 3, 4]
        digests = []
        with self.service._lock:
            for t in tiers:
                rows = self.service.con.execute(
                    "SELECT priority, incident_status, overdue, domain FROM spm05_incident WHERE tier=?",
                    (t,),
                ).fetchall()
                summary = {
                    "tier": t,
                    "period_type": period_type,
                    "business_date": biz_date,
                    "aggregate_only": True,
                    "total_incidents": len(rows),
                    "open_incidents": sum(1 for r in rows if r["incident_status"] != "RESOLVED"),
                    "p1_open": sum(1 for r in rows if r["incident_status"] != "RESOLVED" and r["priority"] == "P1"),
                    "overdue_open": sum(1 for r in rows if r["incident_status"] != "RESOLVED" and int(r["overdue"] or 0) == 1),
                    "resolved": sum(1 for r in rows if r["incident_status"] == "RESOLVED"),
                }
                did = f"DIG-{period_type[:1].upper()}-T{t}-{biz_date}-{uuid.uuid4().hex[:4]}"
                self.service.con.execute(
                    "INSERT INTO sp08_digest_log VALUES(?,?,?,?,?,?)",
                    (did, period_type, t, biz_date, json.dumps(summary, ensure_ascii=False), cur_dt.isoformat(timespec="seconds")),
                )
                digests.append({"digest_id": did, **summary})
            self.service.con.commit()
        return {"period_type": period_type, "business_date": biz_date, "digests": digests}
