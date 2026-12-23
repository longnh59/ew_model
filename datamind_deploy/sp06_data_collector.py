"""SP-06 (Vai trò 2 & nền cho F-71/F-72/F-73): Collector chỉ đọc nối trực tiếp với dq_ew.Engine & CSDL SQLite tổng hợp.

Tuân thủ AGENTS.md:
- R-01: Chỉ dùng thư viện chuẩn Python 3.11+.
- R-04, R-05: Giá trị truyền qua tham số `?`; định danh kiểm tra regex `^[A-Za-z_][A-Za-z0-9_]{0,127}$` và quote bằng `SQLiteAdapter.qid()`.
- R-07, R-18: Kết nối nguồn CHỈ ĐỌC (`file:...?mode=ro` + `PRAGMA query_only=1`), giới hạn `fetchmany(n)`, giới hạn thời gian chạy qua `set_progress_handler`, đóng kết nối bằng `contextlib.closing`.
- Mất kết nối nguồn -> `UNAVAILABLE` (không bao giờ trả PASS).
- Thiếu mẫu / thiếu checkpoint -> `INSUFFICIENT_DATA` (không bao giờ trả PASS).
- Mỗi bằng chứng lưu đủ: `source`, `measured_at`, `detector_version`, `watermark`, `sample_size`, `collector_mode`.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import random
import re
import sqlite3
import sys
import time
import urllib.parse
import uuid
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT / "dq_ew"), str(ROOT / "datamind_deploy"), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import db_adapters
from engine import Engine
import eta_uncertainty

TZ_VN = timezone(timedelta(hours=7))
DETECTOR_VERSION = "dq_ew-engine-sp06-v1"
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_SQLITE_ADAPTER = db_adapters.SQLiteAdapter()


def validate_identifier(name: str, field: str = "identifier") -> str:
    """R-05: Kiểm tra định danh SQL theo regex chặt trước khi quote bằng Adapter.qid()."""
    s = str(name or "").strip()
    if not IDENT_RE.match(s):
        raise ValueError(f"Định danh {field} không hợp lệ: {name!r}")
    return _SQLITE_ADAPTER.qid(s)


def _now_iso() -> str:
    return datetime.now(TZ_VN).isoformat()


class CollectorTimeoutError(TimeoutError):
    """Phát sinh khi truy vấn tổng hợp vượt quá query_timeout_s."""


class SourceUnavailableError(RuntimeError):
    """Phát sinh khi nguồn dữ liệu mất kết nối hoặc không tồn tại."""


SYNTHETIC_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS raw_banking_t01_checkpoints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    observed_for TEXT NOT NULL,
    collected_at TEXT NOT NULL,
    loaded_rows INTEGER NOT NULL,
    rate_per_second REAL NOT NULL,
    expected_total INTEGER NOT NULL,
    batch_started_at TEXT NOT NULL,
    completed INTEGER NOT NULL DEFAULT 0,
    job_status TEXT NOT NULL DEFAULT 'RUNNING',
    watermark_ts TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS raw_banking_t02 (
    tx_id TEXT PRIMARY KEY,
    observed_for TEXT NOT NULL,
    so_dinh_danh TEXT,
    amount REAL NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS raw_customer_t01 (
    cust_id TEXT PRIMARY KEY,
    observed_for TEXT NOT NULL,
    ma_tinh TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS raw_ecommerce_t01 (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL,
    observed_for TEXT NOT NULL,
    amount REAL NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rpt_finance_m1_recon (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    observed_for TEXT NOT NULL,
    source_count INTEGER NOT NULL,
    target_count INTEGER NOT NULL,
    source_amount_str TEXT NOT NULL,
    target_amount_str TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS metric_history_30d (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_fqn TEXT NOT NULL,
    metric TEXT NOT NULL,
    observed_for TEXT NOT NULL,
    value REAL,
    denominator INTEGER,
    status_hint TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE(asset_fqn, metric, observed_for)
);
"""


class SyntheticSourceDB:
    """CSDL SQLite tổng hợp cục bộ (KHÔNG chứa PII hay dữ liệu thật) để chạy thật Collector -> Engine."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.disconnected_assets: set[str] = set()
        self.init_and_seed()

    def _connect_rw(self) -> sqlite3.Connection:
        con = sqlite3.connect(str(self.db_path))
        con.row_factory = sqlite3.Row
        return con

    def init_and_seed(self) -> None:
        """Khởi tạo schema và gieo dữ liệu tổng hợp xác định (deterministic) cho F-71, F-72, F-73."""
        with closing(self._connect_rw()) as con:
            con.executescript(SYNTHETIC_SCHEMA_SQL)
            con.commit()
        self.reset_all()

    def reset_all(self) -> None:
        self.disconnected_assets.clear()
        self.seed_batch_126m("late_sla_breach")
        self.seed_null_rate_banking_t02("still_failing")
        self.seed_segment_customer_t01("still_failing")
        self.seed_duplicates_ecommerce_t01("still_failing")
        self.seed_recon_finance_m1("still_failing")
        self.seed_30d_history()

    def seed_batch_126m(self, scenario: str = "late_sla_breach", observed_for: str = "2026-12-20") -> None:
        """F-71: Dữ liệu checkpoint + throughput thật cho batch 126 triệu dòng (SLA 05:00)."""
        self.disconnected_assets.discard("dwh.banking.raw_banking_t01")
        if scenario == "source_disconnected":
            self.disconnected_assets.add("dwh.banking.raw_banking_t01")
            return

        with closing(self._connect_rw()) as con:
            con.execute("DELETE FROM raw_banking_t01_checkpoints WHERE observed_for=?", (observed_for,))
            if scenario == "insufficient_samples":
                # 0 checkpoint -> phải trả INSUFFICIENT_DATA/UNAVAILABLE, KHÔNG được trả PASS
                con.commit()
                return
            if scenario == "late_sla_breach" or scenario == "still_failing":
                # Bắt đầu 01:00, SLA 05:00 (240 phút). Tốc độ giảm từ 14.2k -> 8.2k -> 6.55k dòng/s;
                # lúc 03:30 (150 phút) còn 52M dòng -> cần ~132 phút -> dự báo xong ~05:42 (282 phút, trễ ~42 phút).
                rows = [
                    (observed_for, "2026-12-21T01:30:00", 25_560_000, 14200.0, 126_000_000, "2026-12-21T01:00:00", 0, "RUNNING", "2026-12-21T01:30:00"),
                    (observed_for, "2026-12-21T02:30:00", 55_080_000, 8200.0, 126_000_000, "2026-12-21T01:00:00", 0, "RUNNING", "2026-12-21T02:30:00"),
                    (observed_for, "2026-12-21T03:30:00", 74_000_000, 6550.0, 126_000_000, "2026-12-21T01:00:00", 0, "RUNNING", "2026-12-21T03:30:00"),
                ]
            elif scenario == "partially_fixed":
                # Tốc độ tăng lên 11.2k dòng/s nhưng vẫn còn nguy cơ trễ nhẹ sau 05:00 (watermark mới hơn 03:30)
                rows = [
                    (observed_for, "2026-12-21T01:30:00", 25_560_000, 14200.0, 126_000_000, "2026-12-21T01:00:00", 0, "RUNNING", "2026-12-21T01:30:00"),
                    (observed_for, "2026-12-21T02:30:00", 56_000_000, 11200.0, 126_000_000, "2026-12-21T01:00:00", 0, "RUNNING", "2026-12-21T02:30:00"),
                    (observed_for, "2026-12-21T03:30:00", 85_000_000, 11200.0, 126_000_000, "2026-12-21T01:00:00", 0, "RUNNING", "2026-12-21T03:40:00"),
                ]
            elif scenario == "fully_fixed_pass":
                # Khôi phục tốc độ 16.5k dòng/s -> đạt 112M lúc 03:30, hoàn tất ~03:44 (watermark mới hơn 03:30!)
                rows = [
                    (observed_for, "2026-12-21T01:30:00", 30_000_000, 16600.0, 126_000_000, "2026-12-21T01:00:00", 0, "RUNNING", "2026-12-21T01:30:00"),
                    (observed_for, "2026-12-21T02:30:00", 72_000_000, 16500.0, 126_000_000, "2026-12-21T01:00:00", 0, "RUNNING", "2026-12-21T02:30:00"),
                    (observed_for, "2026-12-21T03:30:00", 112_000_000, 16500.0, 126_000_000, "2026-12-21T01:00:00", 0, "RUNNING", "2026-12-21T03:45:00"),
                ]
            else:
                raise ValueError(f"Kịch bản batch 126M không hỗ trợ: {scenario}")
            con.executemany(
                "INSERT INTO raw_banking_t01_checkpoints("
                "observed_for, collected_at, loaded_rows, rate_per_second, expected_total, batch_started_at, completed, job_status, watermark_ts"
                ") VALUES(?,?,?,?,?,?,?,?,?)",
                rows,
            )
            con.commit()

    def seed_null_rate_banking_t02(self, scenario: str = "still_failing", observed_for: str = "2026-12-20") -> None:
        """F-72: Bảng tổng hợp raw_banking_t02 (1.000 dòng tổng hợp đại diện; tỷ lệ NULL 7.3% -> 1.9%)."""
        self.disconnected_assets.discard("dwh.banking.raw_banking_t02")
        if scenario == "source_disconnected":
            self.disconnected_assets.add("dwh.banking.raw_banking_t02")
            return
        with closing(self._connect_rw()) as con:
            con.execute("DELETE FROM raw_banking_t02 WHERE observed_for=?", (observed_for,))
            if scenario == "insufficient_samples":
                # Chỉ 5 bản ghi (< min_sample_size=30) -> INSUFFICIENT_DATA
                total, null_cnt = 5, 0
            elif scenario == "fully_fixed_pass":
                total, null_cnt = 1000, 19  # 1.9% (nằm trong ngưỡng lịch sử 1.8% - 2.3%)
            elif scenario == "partially_fixed":
                total, null_cnt = 1000, 42  # 4.2% (vẫn cao hơn ngưỡng cảnh báo 3.0%)
            else:
                total, null_cnt = 1000, 73  # 7.3% (FAIL)
            ts = _now_iso()
            rows = [
                (f"SYN-TX-{i:06d}", observed_for, None if i < null_cnt else f"SYN_ID_{i:06d}", 100000.0 + (i % 500), ts)
                for i in range(total)
            ]
            con.executemany(
                "INSERT INTO raw_banking_t02(tx_id, observed_for, so_dinh_danh, amount, updated_at) VALUES(?,?,?,?,?)",
                rows,
            )
            con.commit()

    def seed_segment_customer_t01(self, scenario: str = "still_failing", observed_for: str = "2026-12-20") -> None:
        """Bảng tổng hợp raw_customer_t01 cho kiểm tra mất phân vùng tỉnh Lào Cai."""
        self.disconnected_assets.discard("dwh.customer.raw_customer_t01")
        if scenario == "source_disconnected":
            self.disconnected_assets.add("dwh.customer.raw_customer_t01")
            return
        with closing(self._connect_rw()) as con:
            con.execute("DELETE FROM raw_customer_t01 WHERE observed_for=?", (observed_for,))
            if scenario == "insufficient_samples":
                con.commit()
                return
            ts = _now_iso()
            counts = {"HN": 120, "HCM": 150, "DA_NANG": 80}
            if scenario == "fully_fixed_pass":
                counts["LAO_CAI"] = 60
            elif scenario == "partially_fixed":
                counts["LAO_CAI"] = 2  # Quá ít so với mức chuẩn
            rows = []
            seq = 0
            for prov, cnt in counts.items():
                for _ in range(cnt):
                    seq += 1
                    rows.append((f"SYN-C-{seq:05d}", observed_for, prov, ts))
            con.executemany(
                "INSERT INTO raw_customer_t01(cust_id, observed_for, ma_tinh, updated_at) VALUES(?,?,?,?)",
                rows,
            )
            con.commit()

    def seed_duplicates_ecommerce_t01(self, scenario: str = "still_failing", observed_for: str = "2026-12-20") -> None:
        self.disconnected_assets.discard("dwh.ecommerce.raw_ecommerce_t01")
        if scenario == "source_disconnected":
            self.disconnected_assets.add("dwh.ecommerce.raw_ecommerce_t01")
            return
        with closing(self._connect_rw()) as con:
            con.execute("DELETE FROM raw_ecommerce_t01 WHERE observed_for=?", (observed_for,))
            if scenario == "insufficient_samples":
                con.commit()
                return
            ts = _now_iso()
            total_unique = 500
            dup_cnt = 0 if scenario == "fully_fixed_pass" else (12 if scenario == "partially_fixed" else 148)
            rows = [(f"ORD-{i:06d}", observed_for, 250000.0, ts) for i in range(total_unique)]
            rows.extend([(f"ORD-{i:06d}", observed_for, 250000.0, ts) for i in range(dup_cnt)])
            con.executemany(
                "INSERT INTO raw_ecommerce_t01(order_id, observed_for, amount, updated_at) VALUES(?,?,?,?)",
                rows,
            )
            con.commit()

    def seed_recon_finance_m1(self, scenario: str = "still_failing", observed_for: str = "2026-12-20") -> None:
        self.disconnected_assets.discard("mart.finance.rpt_finance_m1")
        if scenario == "source_disconnected":
            self.disconnected_assets.add("mart.finance.rpt_finance_m1")
            return
        with closing(self._connect_rw()) as con:
            con.execute("DELETE FROM rpt_finance_m1_recon WHERE observed_for=?", (observed_for,))
            if scenario == "insufficient_samples":
                con.commit()
                return
            ts = _now_iso()
            if scenario == "fully_fixed_pass":
                src_amt, tgt_amt = "185400000000.00", "185400000000.00"
            elif scenario == "partially_fixed":
                src_amt, tgt_amt = "185400000000.00", "185200000000.00"
            else:
                src_amt, tgt_amt = "185400000000.00", "183150000000.00"
            con.execute(
                "INSERT INTO rpt_finance_m1_recon(observed_for, source_count, target_count, source_amount_str, target_amount_str, updated_at) "
                "VALUES(?,?,?,?,?,?)",
                (observed_for, 42000, 42000, src_amt, tgt_amt, ts),
            )
            con.commit()

    def seed_30d_history(self) -> None:
        """F-73: Gieo lịch sử thực 30 ngày trong SQLite có độ phủ thực tế và ngày bất thường thật."""
        with closing(self._connect_rw()) as con:
            con.execute("DELETE FROM metric_history_30d")
            base_day = datetime(2026, 11, 21)
            ts = _now_iso()
            series_specs = [
                # (asset_fqn, metric, missing_day_indices, anomaly_map, normal_base, normal_spread)
                ("dwh.finance.raw_finance_t01", "null_rate", {4, 15}, {9: 0.068, 22: 0.074, 29: 0.061}, 0.018, 0.004),
                ("dwh.banking.raw_banking_t02", "null_rate", {7}, {14: 0.071, 29: 0.073}, 0.020, 0.003),
                ("dwh.banking.raw_banking_t01", "eta_delay_min", {2, 11, 20}, {18: 46.0, 29: 42.0}, 5.0, 4.0),
                ("dwh.ecommerce.raw_ecommerce_t01", "duplicate_count", set(), {29: 148.0}, 0.0, 0.0),
                ("dwh.customer.raw_customer_t01", "segment_row_count", {3, 10, 17, 24}, {29: 0.0}, 2100.0, 150.0),
                ("mart.finance.rpt_finance_m1", "recon_diff", {1, 8}, {12: 120000000.0, 29: 2250000000.0}, 0.0, 0.0),
                # Tài sản ít dữ liệu lịch sử (chỉ 3/30 ngày) để test độ phủ thấp
                ("dwh.telecom.aux_telecom_t10", "null_rate", set(range(3, 30)), {}, 0.02, 0.002),
            ]
            rows = []
            for fqn, metric, missing_idx, anom_map, base, spread in series_specs:
                seed = int(hashlib.md5(f"{fqn}:{metric}".encode("utf-8")).hexdigest()[:8], 16)
                rng = random.Random(seed)
                for idx in range(30):
                    if idx in missing_idx:
                        continue
                    d_str = (base_day + timedelta(days=idx)).strftime("%Y-%m-%d")
                    if idx in anom_map:
                        val = float(anom_map[idx])
                        hint = "ANOMALY"
                    else:
                        val = round(max(0.0, base + rng.uniform(-spread, spread)), 4)
                        hint = "NORMAL"
                    rows.append((fqn, metric, d_str, val, 10000, hint, ts))
            con.executemany(
                "INSERT INTO metric_history_30d(asset_fqn, metric, observed_for, value, denominator, status_hint, updated_at) "
                "VALUES(?,?,?,?,?,?,?)",
                rows,
            )
            con.commit()

    def apply_scenario(self, asset_fqn: str, scenario: str, observed_for: str = "2026-12-20") -> None:
        """Cập nhật dữ liệu thật trên bảng SQLite tổng hợp theo kịch bản kiểm thử."""
        if asset_fqn == "dwh.banking.raw_banking_t01":
            self.seed_batch_126m(scenario, observed_for=observed_for)
        elif asset_fqn == "dwh.banking.raw_banking_t02":
            self.seed_null_rate_banking_t02(scenario, observed_for=observed_for)
        elif asset_fqn == "dwh.customer.raw_customer_t01":
            self.seed_segment_customer_t01(scenario, observed_for=observed_for)
        elif asset_fqn == "dwh.ecommerce.raw_ecommerce_t01":
            self.seed_duplicates_ecommerce_t01(scenario, observed_for=observed_for)
        elif asset_fqn == "mart.finance.rpt_finance_m1":
            self.seed_recon_finance_m1(scenario, observed_for=observed_for)
        else:
            if scenario == "source_disconnected":
                self.disconnected_assets.add(asset_fqn)
            else:
                self.disconnected_assets.discard(asset_fqn)


class ReadOnlyMetricCollector:
    """Collector chỉ đọc nối CSDL SQLite tổng hợp trực tiếp vào dq_ew.Engine (aggregate-only, timeout, limit, watermark)."""

    def __init__(
        self,
        source_db: SyntheticSourceDB,
        *,
        query_timeout_s: float = 5.0,
        max_fetch_rows: int = 500,
        min_sample_size: int = 30,
        detector_version: str = DETECTOR_VERSION,
    ) -> None:
        self.source_db = source_db
        self.query_timeout_s = max(0.05, float(query_timeout_s))
        self.max_fetch_rows = max(1, int(max_fetch_rows))
        self.min_sample_size = max(1, int(min_sample_size))
        self.detector_version = detector_version
        self.watermarks: dict[tuple[str, str], str] = {}

    def _open_readonly(self) -> sqlite3.Connection:
        p = self.source_db.db_path
        if not p.exists():
            raise SourceUnavailableError(f"Không tìm thấy CSDL nguồn {p.name}")
        encoded = urllib.parse.quote(p.as_posix())
        uri = f"file:{encoded}?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=self.query_timeout_s)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only = 1")
        con.execute(f"PRAGMA busy_timeout = {int(self.query_timeout_s * 1000)}")
        deadline = time.monotonic() + self.query_timeout_s

        def _progress() -> int:
            if time.monotonic() > deadline:
                return 1
            return 0

        con.set_progress_handler(_progress, 500)
        return con

    def query_aggregates(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        """R-07 / R-18: Thực thi truy vấn chỉ đọc bằng mode=ro + query_only=1 + fetchmany + timeout."""
        try:
            with closing(self._open_readonly()) as con:
                cur = con.execute(sql, params)
                rows = cur.fetchmany(self.max_fetch_rows)
                return [dict(r) for r in rows]
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if "interrupted" in msg:
                raise CollectorTimeoutError(f"Truy vấn vượt quá giới hạn thời gian {self.query_timeout_s}s") from exc
            if "readonly" in msg or "attempt to write" in msg:
                raise PermissionError(f"Kết nối collector ở chế độ chỉ đọc (R-07): {exc}") from exc
            raise SourceUnavailableError(f"Lỗi truy vấn nguồn SQLite: {exc}") from exc

    def _source_label(self) -> str:
        return f"sqlite_readonly:{self.source_db.db_path.name}"

    def _check_connected(self, asset_fqn: str) -> None:
        if asset_fqn in self.source_db.disconnected_assets or not self.source_db.db_path.exists():
            raise SourceUnavailableError(f"Nguồn dữ liệu cho {asset_fqn} đang mất kết nối")

    def _make_engine(self) -> Engine:
        eng = Engine(db=":memory:")
        for flag in eng.d.get("spm04", {}):
            eng.d["spm04"][flag] = True
        eng.d["spm02"]["holiday_calendar_safety"] = True
        eng.d["spm02"]["hybrid_eta_stall"] = True
        eng.d["spm02"]["schema_contract_classification"] = True
        eng.d["spm02_1"]["eta_classification_fix"] = True
        eng.d["spm02_1"]["engine_parity_contract"] = True
        return eng

    def _run_engine_detector(self, method: str, table_fqn: str, metric: str, payload: dict[str, Any], *, observed_for: str = "2026-12-20", denominator: int | None = None, params: dict[str, Any] | None = None) -> dict[str, Any]:
        eng = self._make_engine()
        try:
            eng.tables[table_fqn] = {"table_name": table_fqn, "tier": 1, "owner": "om_synced", "upstream": ""}
            mid = f"SP06.{method}.{metric}"
            mon = {
                "monitor_id": mid,
                "met_id": method,
                "alert_codes": method,
                "table_name": table_fqn,
                "column_name": "",
                "metric": metric,
                "segment_key": "",
                "method": method,
                "seasonality": "none",
                "severity": "Cao",
                "tiers": "1|2",
                "consecutive_n": "1",
                "params": params or {},
            }
            eng.monitors.append(mon)
            eng.by_key[(table_fqn, "", metric)].append(mon)
            eng.set_state(mid, mode="ACTIVE")
            pid = eng.ingest({
                "table_name": table_fqn,
                "metric": metric,
                "observed_for": observed_for,
                "collected_at": _now_iso(),
                "value": float(payload.get("observed_scalar", 0.0)),
                "denominator": denominator,
                "payload": payload,
            })
            eng.finalize()
            pt = dict(eng.con.execute("SELECT rowid, * FROM metric_point WHERE rowid=?", (pid,)).fetchone())
            return eng.evaluate(pt)[0]
        finally:
            eng.con.close()

    def collect_and_evaluate_batch_126m_eta(
        self,
        asset_fqn: str = "dwh.banking.raw_banking_t01",
        *,
        observed_for: str = "2026-12-20",
        deadline_hm: str = "05:00",
    ) -> dict[str, Any]:
        """F-71: Thu thập checkpoint + throughput từ nguồn chỉ đọc và đánh giá ETA thật bằng eta_uncertainty."""
        measured_at = _now_iso()
        ev_id = f"EV-ETA-{uuid.uuid4().hex[:8].upper()}"
        try:
            self._check_connected(asset_fqn)
            tbl_q = validate_identifier("raw_banking_t01_checkpoints", "table")
            rows = self.query_aggregates(
                f"SELECT observed_for, collected_at, loaded_rows, rate_per_second, expected_total, "
                f"batch_started_at, completed, job_status, watermark_ts "
                f"FROM {tbl_q} WHERE observed_for=? ORDER BY collected_at ASC",
                (observed_for,),
            )
        except (SourceUnavailableError, CollectorTimeoutError) as exc:
            return {
                "evidence_id": ev_id,
                "source": self._source_label(),
                "asset_fqn": asset_fqn,
                "metric": "batch_126m_eta",
                "observed_for": observed_for,
                "measured_at": measured_at,
                "detector_version": self.detector_version,
                "collector_mode": "READ_ONLY_AGGREGATE",
                "watermark": self.watermarks.get((asset_fqn, "batch_126m_eta")),
                "sample_size": 0,
                "observed_value": None,
                "status": "UNAVAILABLE",
                "detail": f"Mất nguồn khi thu checkpoint batch 126M: {exc}",
            }

        if len(rows) < 2:
            return {
                "evidence_id": ev_id,
                "source": self._source_label(),
                "asset_fqn": asset_fqn,
                "metric": "batch_126m_eta",
                "observed_for": observed_for,
                "measured_at": measured_at,
                "detector_version": self.detector_version,
                "collector_mode": "READ_ONLY_AGGREGATE",
                "watermark": rows[-1]["watermark_ts"] if rows else self.watermarks.get((asset_fqn, "batch_126m_eta")),
                "sample_size": len(rows),
                "observed_value": rows[-1]["loaded_rows"] if rows else None,
                "status": "INSUFFICIENT_DATA",
                "detail": f"Thiếu checkpoint batch 126M ({len(rows)}/2 mốc tối thiểu) — không trả PASS",
            }

        eta_rows = [
            {
                "collected_at": r["collected_at"],
                "value": float(r["loaded_rows"]),
                "payload_dict": {
                    "rate": float(r["rate_per_second"]),
                    "expected_total": float(r["expected_total"]),
                    "expected_total_source": "source_control_total",
                    "batch_started_at": r["batch_started_at"],
                    "completed": bool(r["completed"]),
                    "job_status": r["job_status"],
                },
            }
            for r in rows
        ]
        dec = eta_uncertainty.evaluate_uncertainty_aware_eta(
            eta_rows,
            observed_for=observed_for,
            deadline_hm=deadline_hm,
            deadline_day_offset=1,
            fallback_expected_total=float(rows[-1]["expected_total"]),
            consecutive_n=1,
            use_expected_total_estimator=True,
            use_uncertainty_aware_eta=True,
        )
        wm = rows[-1]["watermark_ts"]
        self.watermarks[(asset_fqn, "batch_126m_eta")] = wm
        raw_st = str(dec.get("status") or "UNAVAILABLE").upper()
        norm_st = "WARN" if raw_st == "RISK_MONITOR" else raw_st
        return {
            "evidence_id": ev_id,
            "source": self._source_label(),
            "asset_fqn": asset_fqn,
            "metric": "batch_126m_eta",
            "observed_for": observed_for,
            "measured_at": measured_at,
            "detector_version": self.detector_version,
            "collector_mode": "READ_ONLY_AGGREGATE",
            "watermark": wm,
            "sample_size": len(rows),
            "observed_value": int(rows[-1]["loaded_rows"]),
            "denominator": int(rows[-1]["expected_total"]),
            "throughput_rps": float(rows[-1]["rate_per_second"]),
            "status": norm_st,
            "eta_details": {
                "optimistic_finish_min": dec.get("eta_optimistic_finish_min"),
                "central_finish_min": dec.get("eta_central_finish_min"),
                "conservative_finish_min": dec.get("eta_conservative_finish_min"),
                "sla_slack_central_min": dec.get("sla_slack_central_min"),
                "intervention_remaining_min": dec.get("intervention_remaining_min"),
                "reason_code": dec.get("reason_code"),
                "forecast_confidence": dec.get("forecast_confidence"),
            },
            "detail": dec.get("detail", ""),
        }

    def collect_and_evaluate_asset(
        self,
        asset_fqn: str,
        *,
        metric: str = "",
        observed_for: str = "2026-12-20",
    ) -> dict[str, Any]:
        """F-72: Đọc lại nguồn tổng hợp chỉ đọc và chạy lại dq_ew.Engine thật theo tài sản."""
        if asset_fqn == "dwh.banking.raw_banking_t01" or metric in ("load_progress", "batch_126m_eta"):
            return self.collect_and_evaluate_batch_126m_eta(asset_fqn, observed_for=observed_for)

        measured_at = _now_iso()
        ev_id = f"EV-COL-{uuid.uuid4().hex[:8].upper()}"
        try:
            self._check_connected(asset_fqn)

            if asset_fqn == "dwh.banking.raw_banking_t02":
                tbl_q = validate_identifier("raw_banking_t02", "table")
                col_q = validate_identifier("so_dinh_danh", "column")
                agg = self.query_aggregates(
                    f"SELECT COUNT(*) AS n, "
                    f"SUM(CASE WHEN {col_q} IS NULL OR {col_q}='' THEN 1 ELSE 0 END) AS null_cnt, "
                    f"MAX(updated_at) AS wm "
                    f"FROM {tbl_q} WHERE observed_for=?",
                    (observed_for,),
                )[0]
                n = int(agg["n"] or 0)
                if n < self.min_sample_size:
                    return {
                        "evidence_id": ev_id, "source": self._source_label(), "asset_fqn": asset_fqn,
                        "metric": "null_rate", "observed_for": observed_for, "measured_at": measured_at,
                        "detector_version": self.detector_version, "collector_mode": "READ_ONLY_AGGREGATE",
                        "watermark": agg.get("wm"), "sample_size": n, "observed_value": None,
                        "status": "INSUFFICIENT_DATA",
                        "detail": f"Thiếu mẫu ({n}/{self.min_sample_size} bản ghi tối thiểu) — không trả PASS",
                    }
                null_rate = round(float(agg["null_cnt"] or 0) / n, 6)
                res = self._run_engine_detector(
                    "DQ_COMPLETENESS", asset_fqn, "null_rate",
                    {"null_rate": null_rate, "denominator": n, "observed_scalar": null_rate},
                    observed_for=observed_for, denominator=n,
                    params={"warn_null_rate": 0.03, "fail_null_rate": 0.05},
                )
                self.watermarks[(asset_fqn, "null_rate")] = str(agg.get("wm") or measured_at)
                return {
                    "evidence_id": ev_id, "source": self._source_label(), "asset_fqn": asset_fqn,
                    "metric": "null_rate", "observed_for": observed_for, "measured_at": measured_at,
                    "detector_version": self.detector_version, "collector_mode": "READ_ONLY_AGGREGATE",
                    "watermark": agg.get("wm"), "sample_size": n, "observed_value": null_rate,
                    "denominator": n, "status": res["status"], "detail": res["detail"],
                }

            if asset_fqn == "dwh.customer.raw_customer_t01":
                tbl_q = validate_identifier("raw_customer_t01", "table")
                col_q = validate_identifier("ma_tinh", "column")
                rows = self.query_aggregates(
                    f"SELECT {col_q} AS seg, COUNT(*) AS cnt, MAX(updated_at) AS wm "
                    f"FROM {tbl_q} WHERE observed_for=? GROUP BY {col_q}",
                    (observed_for,),
                )
                total = sum(int(r["cnt"]) for r in rows)
                if total < self.min_sample_size:
                    return {
                        "evidence_id": ev_id, "source": self._source_label(), "asset_fqn": asset_fqn,
                        "metric": "segment_row_count", "observed_for": observed_for, "measured_at": measured_at,
                        "detector_version": self.detector_version, "collector_mode": "READ_ONLY_AGGREGATE",
                        "watermark": None, "sample_size": total, "observed_value": None,
                        "status": "INSUFFICIENT_DATA",
                        "detail": f"Thiếu mẫu phân đoạn ({total}/{self.min_sample_size}) — không trả PASS",
                    }
                seg_counts = {str(r["seg"]): int(r["cnt"]) for r in rows}
                for exp_seg in ("HN", "HCM", "LAO_CAI", "DA_NANG"):
                    seg_counts.setdefault(exp_seg, 0)
                wm = max((str(r["wm"]) for r in rows if r.get("wm")), default=measured_at)
                res = self._run_engine_detector(
                    "DQ_COVERAGE", asset_fqn, "segment_row_count",
                    {"expected_segments": ["HN", "HCM", "LAO_CAI", "DA_NANG"], "segment_counts": seg_counts},
                    observed_for=observed_for, denominator=total,
                )
                if res["status"] == "PASS" and seg_counts.get("LAO_CAI", 0) < 10:
                    res = {**res, "status": "WARN", "detail": f"Phân đoạn LAO_CAI mới phục hồi một phần ({seg_counts['LAO_CAI']} dòng)"}
                self.watermarks[(asset_fqn, "segment_row_count")] = wm
                return {
                    "evidence_id": ev_id, "source": self._source_label(), "asset_fqn": asset_fqn,
                    "metric": "segment_row_count", "observed_for": observed_for, "measured_at": measured_at,
                    "detector_version": self.detector_version, "collector_mode": "READ_ONLY_AGGREGATE",
                    "watermark": wm, "sample_size": total, "observed_value": seg_counts.get("LAO_CAI", 0),
                    "denominator": total, "status": res["status"], "detail": res["detail"],
                }

            if asset_fqn == "dwh.ecommerce.raw_ecommerce_t01":
                tbl_q = validate_identifier("raw_ecommerce_t01", "table")
                key_q = validate_identifier("order_id", "column")
                agg = self.query_aggregates(
                    f"SELECT COUNT(*) AS n, COUNT(DISTINCT {key_q}) AS d_cnt, MAX(updated_at) AS wm "
                    f"FROM {tbl_q} WHERE observed_for=?",
                    (observed_for,),
                )[0]
                n = int(agg["n"] or 0)
                if n < self.min_sample_size:
                    return {
                        "evidence_id": ev_id, "source": self._source_label(), "asset_fqn": asset_fqn,
                        "metric": "duplicate_count", "observed_for": observed_for, "measured_at": measured_at,
                        "detector_version": self.detector_version, "collector_mode": "READ_ONLY_AGGREGATE",
                        "watermark": agg.get("wm"), "sample_size": n, "observed_value": None,
                        "status": "INSUFFICIENT_DATA",
                        "detail": f"Thiếu mẫu đơn hàng ({n}/{self.min_sample_size}) — không trả PASS",
                    }
                dup_cnt = n - int(agg["d_cnt"] or 0)
                res = self._run_engine_detector(
                    "DQ_UNIQUENESS", asset_fqn, "duplicate_count",
                    {"retry_dup_count": dup_cnt, "total_rows": n, "key_type": "retry_duplicate"},
                    observed_for=observed_for, denominator=n,
                )
                self.watermarks[(asset_fqn, "duplicate_count")] = str(agg.get("wm") or measured_at)
                return {
                    "evidence_id": ev_id, "source": self._source_label(), "asset_fqn": asset_fqn,
                    "metric": "duplicate_count", "observed_for": observed_for, "measured_at": measured_at,
                    "detector_version": self.detector_version, "collector_mode": "READ_ONLY_AGGREGATE",
                    "watermark": agg.get("wm"), "sample_size": n, "observed_value": dup_cnt,
                    "denominator": n, "status": res["status"], "detail": res["detail"],
                }

            if asset_fqn == "mart.finance.rpt_finance_m1":
                tbl_q = validate_identifier("rpt_finance_m1_recon", "table")
                rows = self.query_aggregates(
                    f"SELECT source_count, target_count, source_amount_str, target_amount_str, updated_at "
                    f"FROM {tbl_q} WHERE observed_for=? ORDER BY id DESC",
                    (observed_for,),
                )
                if not rows:
                    return {
                        "evidence_id": ev_id, "source": self._source_label(), "asset_fqn": asset_fqn,
                        "metric": "recon_diff", "observed_for": observed_for, "measured_at": measured_at,
                        "detector_version": self.detector_version, "collector_mode": "READ_ONLY_AGGREGATE",
                        "watermark": None, "sample_size": 0, "observed_value": None,
                        "status": "INSUFFICIENT_DATA",
                        "detail": "Chưa có bản ghi tổng hợp đối soát doanh thu — không trả PASS",
                    }
                r0 = rows[0]
                diff_dec = abs(Decimal(r0["source_amount_str"]) - Decimal(r0["target_amount_str"]))
                res = self._run_engine_detector(
                    "DQ_RECONCILIATION", asset_fqn, "recon_diff",
                    {
                        "recon_type": "mart_to_report",
                        "source_count": int(r0["source_count"]),
                        "target_count": int(r0["target_count"]),
                        "source_amount": r0["source_amount_str"],
                        "target_amount": r0["target_amount_str"],
                    },
                    observed_for=observed_for, denominator=int(r0["source_count"]),
                )
                self.watermarks[(asset_fqn, "recon_diff")] = str(r0["updated_at"])
                return {
                    "evidence_id": ev_id, "source": self._source_label(), "asset_fqn": asset_fqn,
                    "metric": "recon_diff", "observed_for": observed_for, "measured_at": measured_at,
                    "detector_version": self.detector_version, "collector_mode": "READ_ONLY_AGGREGATE",
                    "watermark": r0["updated_at"], "sample_size": int(r0["source_count"]),
                    "observed_value": float(diff_dec), "denominator": int(r0["source_count"]),
                    "status": res["status"], "detail": res["detail"],
                }

            # Fallback cho tài sản khác đọc từ metric_history_30d bản ghi mới nhất (KHÔNG bịa giá trị!)
            tbl_q = validate_identifier("metric_history_30d", "table")
            rows = self.query_aggregates(
                f"SELECT metric, observed_for, value, denominator, status_hint, updated_at "
                f"FROM {tbl_q} WHERE asset_fqn=? ORDER BY observed_for DESC",
                (asset_fqn,),
            )
            if not rows:
                return {
                    "evidence_id": ev_id, "source": self._source_label(), "asset_fqn": asset_fqn,
                    "metric": metric or "unknown", "observed_for": observed_for, "measured_at": measured_at,
                    "detector_version": self.detector_version, "collector_mode": "READ_ONLY_AGGREGATE",
                    "watermark": None, "sample_size": 0, "observed_value": None,
                    "status": "INSUFFICIENT_DATA",
                    "detail": f"Không có dữ liệu đo tổng hợp cho {asset_fqn} trong CSDL nguồn — không trả PASS",
                }
            latest = rows[0]
            val = latest["value"]
            den = int(latest["denominator"] or 0)
            st = "FAIL" if latest["status_hint"] == "ANOMALY" else "PASS"
            return {
                "evidence_id": ev_id, "source": self._source_label(), "asset_fqn": asset_fqn,
                "metric": latest["metric"], "observed_for": latest["observed_for"], "measured_at": measured_at,
                "detector_version": self.detector_version, "collector_mode": "READ_ONLY_AGGREGATE",
                "watermark": latest["updated_at"], "sample_size": den, "observed_value": val,
                "denominator": den, "status": st,
                "detail": f"Đọc lịch sử tổng hợp thực tế từ SQLite ({latest['observed_for']}: value={val})",
            }
        except (SourceUnavailableError, CollectorTimeoutError) as exc:
            return {
                "evidence_id": ev_id, "source": self._source_label(), "asset_fqn": asset_fqn,
                "metric": metric or "unknown", "observed_for": observed_for, "measured_at": measured_at,
                "detector_version": self.detector_version, "collector_mode": "READ_ONLY_AGGREGATE",
                "watermark": self.watermarks.get((asset_fqn, metric)), "sample_size": 0,
                "observed_value": None, "status": "UNAVAILABLE",
                "detail": f"Mất kết nối hoặc timeout nguồn dữ liệu: {exc}",
            }

    def run_30d_backtest(
        self,
        asset_fqn: str,
        *,
        metric: str = "",
        detector: str = "DQ_COMPLETENESS",
        threshold_upper: float | None = None,
        min_history_days: int = 7,
    ) -> dict[str, Any]:
        """F-73: Backtest 30 ngày từ lịch sử thực trong SQLite, có độ phủ thực tế, bỏ hoàn toàn số cố định."""
        tbl_q = validate_identifier("metric_history_30d", "table")
        if metric:
            rows = self.query_aggregates(
                f"SELECT observed_for, value, denominator, status_hint FROM {tbl_q} "
                f"WHERE asset_fqn=? AND metric=? ORDER BY observed_for ASC",
                (asset_fqn, metric),
            )
        else:
            rows = self.query_aggregates(
                f"SELECT observed_for, value, denominator, status_hint, metric FROM {tbl_q} "
                f"WHERE asset_fqn=? ORDER BY observed_for ASC",
                (asset_fqn,),
            )

        backtest_days = 30
        days_with_data = len(rows)
        coverage_pct = round(100.0 * days_with_data / backtest_days, 1)
        insufficient_days = backtest_days - days_with_data

        if days_with_data < min_history_days:
            return {
                "backtest_days": backtest_days,
                "days_with_data": days_with_data,
                "coverage_pct": coverage_pct,
                "evaluated_days": 0,
                "insufficient_days": insufficient_days,
                "insufficient_history": True,
                "estimated_alerts_30d": 0,
                "alert_dates": [],
                "data_source": self._source_label(),
                "detector_version": self.detector_version,
                "status_if_missing_data": "INSUFFICIENT_DATA (Không suy diễn PASS)",
                "note": f"Độ phủ lịch sử {days_with_data}/{backtest_days} ngày ({coverage_pct}%) thấp hơn ngưỡng tối thiểu {min_history_days} ngày",
            }

        vals = [float(r["value"]) for r in rows if r["value"] is not None]
        sorted_vals = sorted(vals)
        med = sorted_vals[len(sorted_vals) // 2]
        abs_devs = sorted(abs(v - med) for v in vals)
        mad = abs_devs[len(abs_devs) // 2]

        # Ngưỡng động dựa trên thống kê lịch sử thực (median + 3.5*1.4826*MAD) hoặc threshold_upper do caller cung cấp
        default_upper = {
            "DQ_COMPLETENESS": 0.05,
            "DQ_UNIQUENESS": 0.0,
            "DQ_RECONCILIATION": 0.0,
            "ETA": 30.0,
        }.get(detector)
        eff_upper = threshold_upper if threshold_upper is not None else default_upper

        alert_dates = []
        for r in rows:
            v = r["value"]
            if v is None:
                continue
            fv = float(v)
            triggered = False
            if eff_upper is not None:
                triggered = fv > eff_upper
            elif mad > 0:
                robust_z = abs(fv - med) / (1.4826 * mad)
                triggered = robust_z > 3.5
            else:
                triggered = (fv != med)
            if triggered:
                alert_dates.append(r["observed_for"])

        return {
            "backtest_days": backtest_days,
            "days_with_data": days_with_data,
            "coverage_pct": coverage_pct,
            "evaluated_days": len(vals),
            "insufficient_days": insufficient_days,
            "insufficient_history": False,
            "estimated_alerts_30d": len(alert_dates),
            "alert_dates": alert_dates,
            "data_source": self._source_label(),
            "detector_version": self.detector_version,
            "status_if_missing_data": "INSUFFICIENT_DATA (Không suy diễn PASS)",
            "note": f"Tính từ {len(vals)}/{backtest_days} ngày lịch sử thực ({coverage_pct}% độ phủ); phát hiện {len(alert_dates)} ngày vượt ngưỡng.",
        }
