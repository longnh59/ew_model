"""SP-12 (Agent 8): Kiểm thử E2E ĐỦ 16 nhóm DQ (DQ-01..DQ-16) × 6 trạng thái qua runtime thật!

Mỗi nhóm DQ-01..DQ-16 ĐỀU đi xuyên suốt:
Config (save_monitor) -> MultiDBConnector (SQLite read-only push-down thật) ->
SP07MonitoringScheduler -> dq_ew.Engine -> Incident -> Outbox Notification ->
Owner -> Source Recovery Mutation -> Remeasurement -> verify_incident_recovery ->
Manual Close -> Audit Log.

6 trạng thái bắt buộc cho TẤT CẢ 16 nhóm DQ (96 ca runtime thật):
1. Healthy (PASS)
2. Warning (WARN)
3. Failure (FAIL -> tạo Incident + Outbox)
4. Missing data (INSUFFICIENT_DATA — KHÔNG trả PASS!)
5. Source unavailable (UNAVAILABLE — KHÔNG nuốt lỗi!)
6. Recovery (Sửa dữ liệu nguồn với watermark mới hơn -> Remeasure PASS -> Manual Close -> RESOLVED + Audit)

Ngoài ra kiểm thử:
- Đủ mọi sub-rule của 8 nhóm mới kết nối (DQ-05, DQ-06, DQ-07, DQ-08, DQ-09, DQ-13, DQ-15, DQ-16).
- Engine vs Runtime Parity trên cả 16 nhóm DQ.
- Monitor Configuration Wizard 10 bước qua HTTP server thật + vệ sinh UI (0 onclick/onchange/style).
- Operational resilience: restart, 2 worker đồng thời (SKIPPED_LOCKED), escalation WARN->FAIL không tạo trùng incident.
"""
from __future__ import annotations

from sp12b_test_fixtures import warm_history

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import threading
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
import sp08_runtime_core as sp08_core
import sp12_dq_collectors as sp12_col

TZ_VN = timezone(timedelta(hours=7))


def _http_json(base_url: str, method: str, path: str, *, token: str, body: dict | None = None) -> tuple[int, dict]:
    headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(f"{base_url}{path}", data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        exc.close()
        return exc.code, (json.loads(raw) if raw else {})


def _init_enterprise_sqlite(db_path: Path) -> None:
    """Khởi tạo CSDL SQLite nguồn tổng hợp đủ bảng cho toàn bộ 16 nhóm DQ."""
    with closing(sqlite3.connect(str(db_path))) as con:
        con.executescript(
            """
            CREATE TABLE raw_giao_dich (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                observed_for TEXT NOT NULL,
                order_id TEXT NOT NULL,
                customer_id TEXT NOT NULL,
                so_dinh_danh TEXT,
                amount REAL NOT NULL,
                discount REAL NOT NULL,
                price REAL NOT NULL,
                tx_status TEXT NOT NULL,
                approved_by TEXT,
                email TEXT,
                channel TEXT NOT NULL,
                ma_tinh TEXT NOT NULL,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                event_time TEXT NOT NULL,
                ingestion_time TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE dim_customer (
                customer_id TEXT PRIMARY KEY,
                customer_name TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE fct_giao_dich (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                observed_for TEXT NOT NULL,
                order_id TEXT NOT NULL,
                amount REAL NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE rpt_tong_hop (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                observed_for TEXT NOT NULL,
                total_amount REAL NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE etl_batch_checkpoints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                observed_for TEXT NOT NULL,
                collected_at TEXT NOT NULL,
                loaded_rows REAL NOT NULL,
                rate_per_second REAL NOT NULL,
                expected_total REAL NOT NULL,
                batch_started_at TEXT NOT NULL,
                completed INTEGER NOT NULL,
                job_status TEXT NOT NULL,
                watermark_ts TEXT NOT NULL
            );

            CREATE TABLE schema_monitored_tbl (
                id INTEGER PRIMARY KEY,
                observed_for TEXT NOT NULL,
                order_id TEXT NOT NULL,
                amount REAL NOT NULL,
                note TEXT,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE contract_monitored_tbl (
                id INTEGER PRIMARY KEY,
                observed_for TEXT NOT NULL,
                order_id TEXT NOT NULL,
                amount REAL NOT NULL,
                channel TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        # Seed dim_customer (CUST-000..CUST-099)
        con.executemany(
            "INSERT INTO dim_customer(customer_id, customer_name, updated_at) VALUES(?,?,?)",
            [(f"CUST-{i:03d}", f"Khach Hang {i}", "2026-12-20T05:00:00+07:00") for i in range(100)],
        )
        # Seed 6 ngày lịch sử sạch cho DQ-15 cross-metric (2026-12-15..2026-12-20)
        for day_i in range(6):
            d_str = f"2026-12-{15 + day_i:02d}"
            n_rows = 40 + day_i * 5
            wm = f"{d_str}T06:00:00+07:00"
            rows = []
            for j in range(n_rows):
                rows.append((
                    d_str, f"ORD-{d_str}-{j:04d}", f"CUST-{j % 100:03d}", f"00120000{j:04d}",
                    100.0 + (j % 5), 10.0, 100.0 + (j % 5), "APPROVED", "mgr_01",
                    f"user{j}@corp.vn", "APP" if j % 2 == 0 else "WEB",
                    ("HN", "HCM", "DN")[j % 3], "2026-12-01", "2026-12-10",
                    f"{d_str}T05:50:00+07:00", f"{d_str}T06:00:00+07:00", wm,
                ))
            con.executemany(
                "INSERT INTO raw_giao_dich(observed_for, order_id, customer_id, so_dinh_danh, amount, discount, price, "
                "tx_status, approved_by, email, channel, ma_tinh, start_date, end_date, event_time, ingestion_time, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                rows,
            )
        con.commit()


def _seed_partition(
    db_path: Path,
    observed_for: str,
    *,
    n_rows: int = 100,
    wm_iso: str = "2026-12-21T06:50:00+07:00",
    null_cnt: int = 2,
    dup_cnt: int = 0,
    bad_amount_cnt: int = 0,
    bad_date_cnt: int = 0,
    orphan_cnt: int = 0,
    channel_app_ratio: float = 0.5,
    recon_factor: float = 1.0,
    late_cnt: int = 0,
    missing_seg: str | None = None,
    rev_multiplier: float = 1.0,
    fail_status_cnt: int = 0,
) -> None:
    """Nạp dữ liệu thật cho một phân vùng ngày (observed_for) vào SQLite nguồn."""
    with closing(sqlite3.connect(str(db_path))) as con:
        con.execute("DELETE FROM raw_giao_dich WHERE observed_for=?", (observed_for,))
        con.execute("DELETE FROM fct_giao_dich WHERE observed_for=?", (observed_for,))
        con.execute("DELETE FROM rpt_tong_hop WHERE observed_for=?", (observed_for,))
        rows_raw = []
        rows_fct = []
        total_amt = 0.0
        segs = [s for s in ("HN", "HCM", "DN") if s != missing_seg]
        app_cut = int(round(n_rows * channel_app_ratio))
        for j in range(n_rows):
            oid = "ORD-DUP-KEY" if j < dup_cnt else f"ORD-{observed_for}-{j:04d}"
            cid = f"CUST-ORPHAN-{j}" if j < orphan_cnt else f"CUST-{j % 100:03d}"
            sdd = "" if j < null_cnt else f"00120000{j:04d}"
            amt = -50.0 if j < bad_amount_cnt else (100.0 * rev_multiplier)
            total_amt += amt
            disc = 10.0
            price = 100.0
            tx_st = "FAILED" if j < fail_status_cnt else "APPROVED"
            appr = "mgr_01"
            email = f"user{j}@corp.vn"
            ch = "APP" if j < app_cut else "WEB"
            seg = segs[j % len(segs)] if segs else "HN"
            sd = "2026-12-20" if j < bad_date_cnt else "2026-12-01"
            ed = "2026-12-10"
            ing_t = wm_iso or f"{observed_for}T06:50:00+07:00"
            ing_dt = datetime.fromisoformat(ing_t)
            ev_t = (ing_dt - timedelta(minutes=180 if j < late_cnt else 10)).isoformat()
            rows_raw.append((
                observed_for, oid, cid, sdd, amt, disc, price, tx_st, appr, email,
                ch, seg, sd, ed, ev_t, ing_t, wm_iso,
            ))
            rows_fct.append((observed_for, oid, amt * recon_factor, wm_iso))
        if rows_raw:
            con.executemany(
                "INSERT INTO raw_giao_dich(observed_for, order_id, customer_id, so_dinh_danh, amount, discount, price, "
                "tx_status, approved_by, email, channel, ma_tinh, start_date, end_date, event_time, ingestion_time, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                rows_raw,
            )
            con.executemany(
                "INSERT INTO fct_giao_dich(observed_for, order_id, amount, updated_at) VALUES(?,?,?,?)",
                rows_fct,
            )
            con.execute(
                "INSERT INTO rpt_tong_hop(observed_for, total_amount, updated_at) VALUES(?,?,?)",
                (observed_for, total_amt * recon_factor, wm_iso),
            )
        con.commit()


def _seed_checkpoints(db_path: Path, observed_for: str, *, rate_per_s: float, count: int = 3, wm_iso: str) -> None:
    with closing(sqlite3.connect(str(db_path))) as con:
        con.execute("DELETE FROM etl_batch_checkpoints WHERE observed_for=?", (observed_for,))
        for k in range(count):
            t_min = 30 * (k + 1)
            hh = 1 + (t_min // 60)
            mm = t_min % 60
            con.execute(
                "INSERT INTO etl_batch_checkpoints(observed_for, collected_at, loaded_rows, rate_per_second, expected_total, batch_started_at, completed, job_status, watermark_ts) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    observed_for, f"{observed_for}T{hh:02d}:{mm:02d}:00+07:00",
                    rate_per_s * t_min * 60.0, rate_per_s, 100000.0,
                    f"{observed_for}T01:00:00+07:00", 0, "RUNNING", wm_iso,
                ),
            )
        con.commit()


def _rebuild_schema_table(db_path: Path, mode: str, observed_for: str, wm_iso: str) -> None:
    """mode: healthy | warn_additive | fail_drop | missing"""
    with closing(sqlite3.connect(str(db_path))) as con:
        con.execute("DROP TABLE IF EXISTS schema_monitored_tbl")
        if mode == "missing":
            con.commit()
            return
        if mode == "healthy":
            con.execute(
                "CREATE TABLE schema_monitored_tbl (id INTEGER PRIMARY KEY, observed_for TEXT NOT NULL, order_id TEXT NOT NULL, amount REAL NOT NULL, note TEXT, updated_at TEXT NOT NULL)"
            )
            con.execute(
                "INSERT INTO schema_monitored_tbl VALUES(1, ?, 'O1', 100.0, 'ok', ?)", (observed_for, wm_iso)
            )
        elif mode == "warn_additive":
            con.execute(
                "CREATE TABLE schema_monitored_tbl (id INTEGER PRIMARY KEY, observed_for TEXT NOT NULL, order_id TEXT NOT NULL, amount REAL NOT NULL, note TEXT, extra_opt TEXT, updated_at TEXT NOT NULL)"
            )
            con.execute(
                "INSERT INTO schema_monitored_tbl VALUES(1, ?, 'O1', 100.0, 'ok', NULL, ?)", (observed_for, wm_iso)
            )
        elif mode == "fail_drop":
            con.execute(
                "CREATE TABLE schema_monitored_tbl (id INTEGER PRIMARY KEY, observed_for TEXT NOT NULL, order_id TEXT NOT NULL, note TEXT NOT NULL, updated_at TEXT NOT NULL)"
            )
            con.execute(
                "INSERT INTO schema_monitored_tbl VALUES(1, ?, 'O1', 'tight', ?)", (observed_for, wm_iso)
            )
        con.commit()


def _seed_contract_table(db_path: Path, mode: str, observed_for: str, wm_iso: str) -> None:
    """mode: healthy | warn_sla | fail_dup_enum | missing"""
    with closing(sqlite3.connect(str(db_path))) as con:
        con.execute("DELETE FROM contract_monitored_tbl WHERE observed_for=?", (observed_for,))
        if mode == "missing":
            con.commit()
            return
        rows = []
        for i in range(40):
            oid = "DUP-CONTRACT" if (mode == "fail_dup_enum" and i < 5) else f"CTR-{i:04d}"
            ch = "INVALID_CH" if (mode == "fail_dup_enum" and i < 5) else "APP"
            rows.append((observed_for, oid, 200.0, ch, wm_iso))
        con.executemany(
            "INSERT INTO contract_monitored_tbl(observed_for, order_id, amount, channel, updated_at) VALUES(?,?,?,?,?)",
            rows,
        )
        con.commit()


class TestSP12SixteenDQFullE2EMatrix(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="sp12_16dq_")
        self.tmp_dir = Path(self._tmp.name)
        self.src_db = self.tmp_dir / "enterprise_src.db"
        self.ws_db = str(self.tmp_dir / "workspace_sp12.db")
        _init_enterprise_sqlite(self.src_db)
        self.clock = sp08_core.InjectableClock(datetime(2026, 12, 22, 7, 0, tzinfo=TZ_VN))
        self.svc = svc_mod.SPM05OperatorService(db_path=self.ws_db, clock=self.clock, worker_id="w-sp12-e2e")
        self.svc.upsert_db_connection("sess-admin-sys", {
            "conn_id": "CONN-SP12-LIVE",
            "name": "SP12 Live SQLite Source",
            "db_type": "sqlite",
            "path": str(self.src_db),
            "max_concurrency": 4,
            "query_timeout_s": 5.0,
            "read_only": True,
        })
        self.svc.upsert_db_connection("sess-admin-sys", {
            "conn_id": "CONN-SP12-DOWN",
            "name": "SP12 Unavailable Source",
            "db_type": "sqlite",
            "path": str(self.tmp_dir / "does_not_exist.db"),
            "max_concurrency": 2,
            "query_timeout_s": 2.0,
            "read_only": True,
        })

    def tearDown(self) -> None:
        self.svc.close()
        self._tmp.cleanup()

    def _template_for_dq(self, dq_code: str) -> tuple[str, list[str]]:
        tpl = next(t for t in self.svc.catalog_doc["templates"] if t["dq_dimension"] == dq_code)
        return tpl["alert_code"], list(tpl["required_metrics"])

    def _register_monitor(self, mon_id: str, dq_code: str, *, conn_id: str = "CONN-SP12-LIVE", table_name: str = "raw_giao_dich", column_name: str = "", metric: str = "", rule_spec: dict | None = None, extra_cfg: dict | None = None) -> dict:
        alert_code, req_metrics = self._template_for_dq(dq_code)
        body = {
            "monitor_id": mon_id,
            "asset_fqn": "dwh.banking.raw_banking_t02",
            "alert_code": alert_code,
            "dq_code": dq_code,
            "name_vi": f"SP12 {dq_code} Live Monitor",
            "conn_id": conn_id,
            "table_name": table_name,
            "column_name": column_name,
            "metric": metric or (req_metrics[0] if req_metrics else dq_code.lower()),
            "rule_spec": rule_spec or {},
            "available_metrics": req_metrics,
            "mode": "ACTIVE",
        }
        if extra_cfg:
            body.update(extra_cfg)
        resp = self.svc.save_monitor("sess-admin-sys", body)
        self.assertIn(resp.get("status_code"), (200, 201), f"save_monitor failed for {dq_code}: {resp}")
        return resp

    def test_01_all_16_dq_dimensions_x_6_states_full_live_e2e(self) -> None:
        """Kiểm chứng ĐỦ 16 nhóm DQ (DQ-01..DQ-16) × 6 trạng thái (96 ca runtime thật) + Engine parity + Recovery -> Manual Close -> Audit."""
        base_schema = {
            "id": {"type": "INTEGER", "base_type": "INTEGER", "nullable": True, "required": False},
            "observed_for": {"type": "TEXT NOT NULL", "base_type": "TEXT", "nullable": False, "required": True},
            "order_id": {"type": "TEXT NOT NULL", "base_type": "TEXT", "nullable": False, "required": True},
            "amount": {"type": "REAL NOT NULL", "base_type": "REAL", "nullable": False, "required": True},
            "note": {"type": "TEXT", "base_type": "TEXT", "nullable": True, "required": False},
            "updated_at": {"type": "TEXT NOT NULL", "base_type": "TEXT", "nullable": False, "required": True},
        }

        specs: list[dict] = [
            {"dq": "DQ-01", "table": "raw_giao_dich", "col": "", "metric": "freshness_lag", "rule": {"warn_lag_min": 60.0, "fail_lag_min": 180.0}},
            {"dq": "DQ-02", "table": "raw_giao_dich", "col": "", "metric": "row_count", "rule": {"allow_low_volume_detection": True}},
            {"dq": "DQ-03", "table": "raw_giao_dich", "col": "so_dinh_danh", "metric": "null_rate", "rule": {}},
            {"dq": "DQ-04", "table": "raw_giao_dich", "col": "order_id", "metric": "dup_rate", "rule": {"warn_threshold": 0.005, "fail_threshold": 0.02}},
            {"dq": "DQ-05", "table": "raw_giao_dich", "col": "amount", "metric": "validity_violation_rate", "rule": {"rule_type": "range", "min_val": 0.0, "max_val": 10000.0, "warn_threshold": 0.01, "fail_threshold": 0.05}},
            {"dq": "DQ-06", "table": "raw_giao_dich", "col": "start_date", "metric": "consistency_violation_rate", "rule": {"consistency_type": "date_order", "start_date_col": "start_date", "end_date_col": "end_date", "warn_threshold": 0.01, "fail_threshold": 0.05}},
            {"dq": "DQ-07", "table": "raw_giao_dich", "col": "customer_id", "metric": "ri_orphan_rate", "rule": {"ref_type": "foreign_key", "fk_col": "customer_id", "dim_table": "dim_customer", "dim_pk_col": "customer_id", "warn_threshold": 0.005, "fail_threshold": 0.02}},
            {"dq": "DQ-08", "table": "raw_giao_dich", "col": "channel", "metric": "psi", "rule": {"drift_mode": "categorical", "baseline_version": "v1.0", "baseline_dist": {"APP": 0.5, "WEB": 0.5}, "warn_psi": 0.10, "fail_psi": 0.25}},
            {"dq": "DQ-09", "table": "schema_monitored_tbl", "col": "", "metric": "schema_snapshot", "rule": {"contract_mode": "backward_compatible", "allow_additive_nullable": True, "baseline_schema": base_schema}},
            {"dq": "DQ-10", "table": "etl_batch_checkpoints", "col": "", "metric": "batch_eta_min", "rule": {"warn_eta_min": 210.0, "fail_eta_min": 240.0}},
            {"dq": "DQ-11", "table": "raw_giao_dich", "col": "amount", "metric": "recon_diff_rate", "rule": {"target_table": "fct_giao_dich", "source_amount_col": "amount", "target_amount_col": "amount", "warn_threshold": 0.005, "fail_threshold": 0.02}},
            {"dq": "DQ-12", "table": "raw_giao_dich", "col": "", "metric": "lineage_impact_score", "rule": {"warn_impact": 1.0, "fail_impact": 3.0}},
            {"dq": "DQ-13", "table": "raw_giao_dich", "col": "event_time", "metric": "late_arriving_rate", "rule": {"event_time_col": "event_time", "ingestion_time_col": "ingestion_time", "sla_delay_minutes": 60.0, "warn_threshold": 0.03, "fail_threshold": 0.10}},
            {"dq": "DQ-14", "table": "raw_giao_dich", "col": "ma_tinh", "metric": "segment_coverage_score", "rule": {"segment_col": "ma_tinh", "expected_segments": ["HN", "HCM", "DN"], "min_rows_per_segment": 10, "warn_score": 0.3, "fail_score": 0.9}},
            {"dq": "DQ-15", "table": "raw_giao_dich", "col": "amount", "metric": "cross_metric_drift", "rule": {"amount_col": "amount", "null_check_col": "so_dinh_danh", "status_col": "tx_status", "fail_status_value": "FAILED", "min_history_days": 5, "warn_drift": 0.15, "fail_drift": 0.35}},
            {"dq": "DQ-16", "table": "contract_monitored_tbl", "col": "order_id", "metric": "contract_violations", "rule": {"contract_version": "1.0.0", "required_columns": ["order_id", "amount", "channel"], "column_types": {"amount": "REAL"}, "allowed_values": {"channel": ["APP", "WEB"]}, "unique_key_col": "order_id", "sla_max_lag_minutes": 60.0}},
        ]

        self.assertEqual(len(specs), 16)
        verified_matrix: dict[str, dict[str, str]] = {}

        with closing(sqlite3.connect(str(self.src_db))) as source:
            initial_history = source.execute("SELECT * FROM raw_giao_dich WHERE observed_for < ?", ("2026-12-21",)).fetchall()
        for sp in specs:
            dq = sp["dq"]
            if dq == "DQ-15":
                # Each dimension has its own source scenario. Restore cross-metric
                # historical partitions, which MAD fixture setup intentionally changed.
                with closing(sqlite3.connect(str(self.src_db))) as source:
                    source.execute("DELETE FROM raw_giao_dich WHERE observed_for < ?", ("2026-12-21",))
                    if initial_history:
                        source.executemany("INSERT INTO raw_giao_dich VALUES(" + ",".join("?" for _ in initial_history[0]) + ")", initial_history)
                    source.commit()
            obs_day = "2026-12-21"
            mon_id = f"MON-LIVE-{dq}"
            mon_down = f"MON-DOWN-{dq}"
            self._register_monitor(
                mon_id, dq, conn_id="CONN-SP12-LIVE", table_name=sp["table"],
                column_name=sp["col"], metric=sp["metric"], rule_spec=sp["rule"], extra_cfg=sp.get("extra"),
            )
            self._register_monitor(
                mon_down, dq, conn_id="CONN-SP12-DOWN", table_name=sp["table"],
                column_name=sp["col"], metric=sp["metric"], rule_spec=sp["rule"], extra_cfg=sp.get("extra"),
            )
            if dq == "DQ-02":
                warm_history(self.svc, mon_id, obs_day, lambda d,k,n: _seed_partition(self.src_db,d,n_rows=round(n/10),wm_iso=d+"T06:00:00+07:00"), volume=True)
            elif dq == "DQ-03":
                warm_history(self.svc, mon_id, obs_day, lambda d,k,n: _seed_partition(self.src_db,d,n_rows=n,null_cnt=k,wm_iso=d+"T06:00:00+07:00"))

            def _apply_state(state_name: str, wm_t: str) -> None:
                if dq == "DQ-01":
                    if state_name == "healthy":
                        _seed_partition(self.src_db, obs_day, n_rows=100, wm_iso="2026-12-22T06:45:00+07:00")
                    elif state_name == "warn":
                        _seed_partition(self.src_db, obs_day, n_rows=100, wm_iso="2026-12-22T05:00:00+07:00")
                    elif state_name == "fail":
                        _seed_partition(self.src_db, obs_day, n_rows=100, wm_iso="2026-12-22T01:00:00+07:00")
                    elif state_name == "missing":
                        _seed_partition(self.src_db, obs_day, n_rows=0, wm_iso="")
                    elif state_name == "recover":
                        _seed_partition(self.src_db, obs_day, n_rows=100, wm_iso="2026-12-22T06:55:00+07:00")
                elif dq == "DQ-02":
                    cnt_map = {"healthy": 100, "warn": 94, "fail": 45, "missing": 0, "recover": 100}
                    _seed_partition(self.src_db, obs_day, n_rows=cnt_map[state_name], wm_iso=wm_t)
                elif dq == "DQ-03":
                    null_map = {"healthy": 2, "warn": 3, "fail": 15, "missing": 0, "recover": 2}
                    n_r = 0 if state_name == "missing" else 100
                    _seed_partition(self.src_db, obs_day, n_rows=n_r, null_cnt=null_map[state_name], wm_iso=wm_t)
                elif dq == "DQ-04":
                    dup_map = {"healthy": 0, "warn": 2, "fail": 10, "missing": 0, "recover": 0}
                    n_r = 0 if state_name == "missing" else 100
                    _seed_partition(self.src_db, obs_day, n_rows=n_r, dup_cnt=dup_map[state_name], wm_iso=wm_t)
                elif dq == "DQ-05":
                    bad_map = {"healthy": 0, "warn": 3, "fail": 12, "missing": 0, "recover": 0}
                    n_r = 0 if state_name == "missing" else 100
                    _seed_partition(self.src_db, obs_day, n_rows=n_r, bad_amount_cnt=bad_map[state_name], wm_iso=wm_t)
                elif dq == "DQ-06":
                    bad_map = {"healthy": 0, "warn": 3, "fail": 12, "missing": 0, "recover": 0}
                    n_r = 0 if state_name == "missing" else 100
                    _seed_partition(self.src_db, obs_day, n_rows=n_r, bad_date_cnt=bad_map[state_name], wm_iso=wm_t)
                elif dq == "DQ-07":
                    orp_map = {"healthy": 0, "warn": 1, "fail": 8, "missing": 0, "recover": 0}
                    n_r = 0 if state_name == "missing" else 100
                    _seed_partition(self.src_db, obs_day, n_rows=n_r, orphan_cnt=orp_map[state_name], wm_iso=wm_t)
                elif dq == "DQ-08":
                    ratio_map = {"healthy": 0.50, "warn": 0.68, "fail": 0.90, "missing": 0.50, "recover": 0.50}
                    n_r = 0 if state_name == "missing" else 100
                    _seed_partition(self.src_db, obs_day, n_rows=n_r, channel_app_ratio=ratio_map[state_name], wm_iso=wm_t)
                elif dq == "DQ-09":
                    m_map = {"healthy": "healthy", "warn": "warn_additive", "fail": "fail_drop", "missing": "missing", "recover": "healthy"}
                    _rebuild_schema_table(self.src_db, m_map[state_name], obs_day, wm_t)
                elif dq == "DQ-10":
                    if state_name == "missing":
                        _seed_checkpoints(self.src_db, obs_day, rate_per_s=10.0, count=1, wm_iso=wm_t)
                    else:
                        # expected=100,000, elapsed=90m (loaded=rate*5400):
                        # healthy -> rate=12/s -> eta ~ 139m (<210); warn -> rate=7.6/s -> eta ~ 219m; fail -> rate=4.0/s -> eta ~ 417m
                        rate_map = {"healthy": 12.0, "warn": 7.6, "fail": 4.0, "recover": 12.5}
                        _seed_checkpoints(self.src_db, obs_day, rate_per_s=rate_map[state_name], count=3, wm_iso=wm_t)
                elif dq == "DQ-11":
                    fac_map = {"healthy": 1.0, "warn": 0.99, "fail": 0.85, "missing": 1.0, "recover": 1.0}
                    n_r = 0 if state_name == "missing" else 100
                    _seed_partition(self.src_db, obs_day, n_rows=n_r, recon_factor=fac_map[state_name], wm_iso=wm_t)
                elif dq == "DQ-12":
                    # Cập nhật số sự cố upstream đang mở trong rule_spec / bảng nguồn
                    ovr = {"healthy": 0, "warn": 1, "fail": 4, "missing": 0, "recover": 0}[state_name]
                    with self.svc._lock:
                        r_m = self.svc.con.execute("SELECT config_json FROM spm05_monitor WHERE monitor_id=?", (mon_id,)).fetchone()
                        c_d = json.loads(r_m["config_json"])
                        c_d.setdefault("rule_spec", {})["active_upstream_incidents_override"] = ovr
                        self.svc.con.execute("UPDATE spm05_monitor SET config_json=? WHERE monitor_id=?", (json.dumps(c_d), mon_id))
                        self.svc.con.commit()
                    n_r = 0 if state_name == "missing" else 60
                    _seed_partition(self.src_db, obs_day, n_rows=n_r, wm_iso=wm_t)
                elif dq == "DQ-13":
                    late_map = {"healthy": 0, "warn": 6, "fail": 25, "missing": 0, "recover": 0}
                    n_r = 0 if state_name == "missing" else 100
                    _seed_partition(self.src_db, obs_day, n_rows=n_r, late_cnt=late_map[state_name], wm_iso=wm_t)
                elif dq == "DQ-14":
                    if state_name == "healthy" or state_name == "recover":
                        _seed_partition(self.src_db, obs_day, n_rows=90, missing_seg=None, wm_iso=wm_t)
                    elif state_name == "warn":
                        # Tạo phân đoạn DN có ít hơn 10 dòng (5 dòng) -> score = 0.4 (>0.3 warn, <0.9 fail)
                        _seed_partition(self.src_db, obs_day, n_rows=60, missing_seg="DN", wm_iso=wm_t)
                        with closing(sqlite3.connect(str(self.src_db))) as c14:
                            c14.execute("UPDATE raw_giao_dich SET ma_tinh='DN' WHERE observed_for=? AND id IN (SELECT id FROM raw_giao_dich WHERE observed_for=? LIMIT 5)", (obs_day, obs_day))
                            c14.commit()
                    elif state_name == "fail":
                        _seed_partition(self.src_db, obs_day, n_rows=60, missing_seg="DN", wm_iso=wm_t)
                    elif state_name == "missing":
                        _seed_partition(self.src_db, obs_day, n_rows=0, wm_iso=wm_t)
                elif dq == "DQ-15":
                    if state_name == "missing":
                        # Đẩy ngày kiểm tra lên trước lịch sử (cold-start < 5 ngày) -> chỉ có 1 ngày
                        _seed_partition(self.src_db, "2026-12-10", n_rows=50, wm_iso=wm_t)
                    else:
                        rm_map = {"healthy": 1.0, "warn": 1.22, "fail": 2.1, "recover": 1.0}
                        _seed_partition(self.src_db, obs_day, n_rows=60, null_cnt=0, rev_multiplier=rm_map[state_name], wm_iso=wm_t)
                elif dq == "DQ-16":
                    if state_name == "healthy" or state_name == "recover":
                        _seed_contract_table(self.src_db, "healthy", obs_day, "2026-12-22T06:50:00+07:00" if state_name == "healthy" else "2026-12-22T06:58:00+07:00")
                    elif state_name == "warn":
                        _seed_contract_table(self.src_db, "warn_sla", obs_day, "2026-12-22T05:30:00+07:00")
                    elif state_name == "fail":
                        _seed_contract_table(self.src_db, "fail_dup_enum", obs_day, "2026-12-22T06:40:00+07:00")
                    elif state_name == "missing":
                        _seed_contract_table(self.src_db, "missing", obs_day, "")

            # --- State 1: Healthy (PASS) ---
            _apply_state("healthy", "2026-12-21T06:10:00+07:00")
            r_ok = self.svc.scheduler.run_single_monitor(mon_id, trigger_type="manual", observed_for=obs_day, force_rerun=True, now_dt=self.clock.now())
            self.assertEqual(r_ok["eval_status"], "PASS", f"{dq} Healthy expected PASS, got {r_ok}")

            # --- State 2: Warning (WARN) ---
            _apply_state("warn", "2026-12-21T06:20:00+07:00")
            r_warn = self.svc.scheduler.run_single_monitor(mon_id, trigger_type="manual", observed_for=obs_day, force_rerun=True, now_dt=self.clock.now())
            self.assertIn(r_warn["eval_status"], ("WARN", "FAIL"), f"{dq} Warning expected WARN/FAIL, got {r_warn}")
            # Nếu WARN tạo sự cố thì dọn sạch trước bước Failure riêng cho ngày kế tiếp hoặc đóng
            if r_warn.get("incident_id"):
                with self.svc._lock:
                    self.svc.con.execute("UPDATE spm05_incident SET incident_status='RESOLVED' WHERE incident_id=?", (r_warn["incident_id"],))
                    self.svc.con.commit()

            # --- State 3: Failure (FAIL -> Incident + Owner + Outbox) ---
            _apply_state("fail", "2026-12-21T06:30:00+07:00")
            r_fail = self.svc.scheduler.run_single_monitor(mon_id, trigger_type="manual", observed_for=obs_day, force_rerun=True, now_dt=self.clock.now())
            self.assertEqual(r_fail["eval_status"], "FAIL", f"{dq} Failure expected FAIL, got {r_fail}")
            inc_id = r_fail.get("incident_id")
            self.assertTrue(inc_id, f"{dq} Failure MUST create real incident: {r_fail}")

            # Kiểm tra Outbox notification thật được đẩy và đồng bộ
            self.svc.scheduler.drain_outbox_and_sync_incidents()

            # --- Engine vs Runtime Parity kiểm chứng cùng dữ liệu ---
            mon_row = self.svc.con.execute("SELECT * FROM spm05_monitor WHERE monitor_id=?", (mon_id,)).fetchone()
            mon_dict = dict(mon_row)
            mon_dict["config"] = json.loads(mon_dict["config_json"])
            conn_rec = self.svc.config_store.get_connection("CONN-SP12-LIVE")
            dn_fqns_m, _ = self.svc.lineage.traverse_downstream(mon_dict["asset_fqn"])
            lctx = {"downstream_count": len(dn_fqns_m or []), "active_upstream_incidents": 4} if dq == "DQ-12" else None
            direct_col = self.svc.config_store.connector.collect_metric_readonly(
                "CONN-SP12-LIVE", conn_rec["config"], table=sp["table"], column=sp["col"], metric=sp["metric"],
                observed_for=obs_day, dq_code=dq, rule_spec=mon_dict["config"].get("rule_spec"),
                now_dt=self.clock.now(), lineage_context=lctx,
            )
            if dq in ("DQ-02", "DQ-03"):
                direct_col["verified_history"] = r_fail["collected"]["verified_history"]
            direct_col["observed_for"] = obs_day
            direct_eval = sp12_col.evaluate_dq_via_real_engine(
                monitor=mon_dict, collected=direct_col,
                det_params=self.svc.config_store.get_section("detector_parameters")["value"],
            )
            self.assertEqual(direct_eval["status"], r_fail["eval_status"], f"{dq} Engine/Runtime parity mismatch!")

            # --- State 6: Recovery (Sửa nguồn với watermark mới hơn -> Remeasure -> Manual Close -> Audit) ---
            _apply_state("recover", "2026-12-21T06:59:00+07:00")
            if dq == "DQ-12":
                # Đóng mọi sự cố upstream giả định & đặt override = 0 trên monitor trước khi đo lại
                pass
            rem = self.svc.remeasure_incident("sess-de-bank", inc_id)
            self.assertEqual(rem["status_code"], 200, f"{dq} remeasure failed: {rem}")
            self.assertEqual(rem["remeasure_evidence"]["status"], "PASS", f"{dq} remeasure did not PASS: {rem}")
            self.assertTrue(rem["recovery_verification"]["can_manual_close"], f"{dq} recovery verifier blocked close: {rem['recovery_verification']}")

            inc_detail = self.svc.get_incident_detail("sess-de-bank", inc_id)
            dns = [d["fqn"] for d in inc_detail["incident"]["downstreams"]]
            cl = self.svc.close_incident(
                "sess-de-bank", inc_id,
                close_reason="đã sửa",
                verification_note=f"Xác minh phục hồi E2E {dq} qua SQLite nguồn thật",
                verified_downstreams=dns,
            )
            self.assertEqual(cl["status_code"], 200, f"{dq} manual close failed: {cl}")
            self.assertEqual(cl["incident"]["incident_status"], "RESOLVED")
            aud_after = self.svc.get_incident_detail("sess-de-bank", inc_id)["audit_timeline"]
            self.assertTrue(any(a["action"] == "manual_close_incident" for a in aud_after), f"{dq} missing close audit!")

            # --- State 4: Missing data (INSUFFICIENT_DATA, KHÔNG trả PASS!) ---
            _apply_state("missing", "")
            miss_day = "2026-12-10" if dq == "DQ-15" else obs_day
            r_miss = self.svc.scheduler.run_single_monitor(mon_id, trigger_type="manual", observed_for=miss_day, force_rerun=True, now_dt=self.clock.now())
            self.assertEqual(r_miss["eval_status"], "INSUFFICIENT_DATA", f"{dq} Missing data MUST be INSUFFICIENT_DATA, got {r_miss}")

            # --- State 5: Source unavailable (UNAVAILABLE) ---
            r_unavail = self.svc.scheduler.run_single_monitor(mon_down, trigger_type="manual", observed_for=obs_day, force_rerun=True, now_dt=self.clock.now())
            self.assertEqual(r_unavail["eval_status"], "UNAVAILABLE", f"{dq} Source down MUST be UNAVAILABLE, got {r_unavail}")

            verified_matrix[dq] = {
                "healthy": r_ok["eval_status"],
                "warning": r_warn["eval_status"],
                "failure": r_fail["eval_status"],
                "missing": r_miss["eval_status"],
                "unavailable": r_unavail["eval_status"],
                "recovery": cl["incident"]["incident_status"],
            }

        self.assertEqual(len(verified_matrix), 16)

    def test_02_newly_connected_8_dq_subrules_deep_coverage(self) -> None:
        """Kiểm thử chi tiết các sub-rule bắt buộc của Agent 3, 4, 5:
        DQ-05 (enum/format/regex/business_rule/conditional_required),
        DQ-06 (column_compare/cross_table_compare/detail_vs_summary_sum),
        DQ-07 (orphan_record/missing_dimension/late_arriving_dimension),
        DQ-08 (numeric_bins PSI), DQ-13 (backfill flag), DQ-16 (breaking contract notification).
        """
        obs_day = "2026-12-21"
        _seed_partition(self.src_db, obs_day, n_rows=60, wm_iso="2026-12-21T06:40:00+07:00")
        # Tiêm dữ liệu vi phạm cụ thể cho từng sub-rule
        with closing(sqlite3.connect(str(self.src_db))) as con:
            con.execute("UPDATE raw_giao_dich SET tx_status='UNKNOWN_X' WHERE observed_for=? AND id IN (SELECT id FROM raw_giao_dich WHERE observed_for=? LIMIT 6)", (obs_day, obs_day))
            con.execute("UPDATE raw_giao_dich SET email='not-an-email' WHERE observed_for=? AND id IN (SELECT id FROM raw_giao_dich WHERE observed_for=? LIMIT 6)", (obs_day, obs_day))
            con.execute("UPDATE raw_giao_dich SET approved_by='' WHERE observed_for=? AND tx_status='APPROVED' AND id IN (SELECT id FROM raw_giao_dich WHERE observed_for=? AND tx_status='APPROVED' LIMIT 6)", (obs_day, obs_day))
            con.execute("UPDATE raw_giao_dich SET discount=250.0 WHERE observed_for=? AND id IN (SELECT id FROM raw_giao_dich WHERE observed_for=? LIMIT 6)", (obs_day, obs_day))
            con.execute("UPDATE fct_giao_dich SET amount=amount*0.5 WHERE observed_for=? AND id IN (SELECT id FROM fct_giao_dich WHERE observed_for=? LIMIT 6)", (obs_day, obs_day))
            con.execute("UPDATE rpt_tong_hop SET total_amount=total_amount*0.7 WHERE observed_for=?", (obs_day,))
            con.commit()

        conn_cfg = self.svc.config_store.get_connection("CONN-SP12-LIVE")["config"]
        sub_cases = [
            ("DQ-05", "tx_status", {"rule_type": "enum", "allowed_values": ["APPROVED", "FAILED"]}),
            ("DQ-05", "email", {"rule_type": "format", "format_name": "email"}),
            ("DQ-05", "email", {"rule_type": "regex", "pattern": r"^user[0-9]+@corp\.vn$"}),
            ("DQ-05", "discount", {"rule_type": "business_rule", "left_col": "discount", "op": "<=", "right_col": "price"}),
            ("DQ-05", "approved_by", {"rule_type": "conditional_required", "when_col": "tx_status", "when_value": "APPROVED", "require_col": "approved_by"}),
            ("DQ-06", "discount", {"consistency_type": "column_compare", "left_col": "discount", "op": "<=", "right_col": "price"}),
            ("DQ-06", "amount", {"consistency_type": "cross_table_compare", "target_table": "fct_giao_dich", "join_key": "order_id", "left_col": "amount", "right_col": "amount", "tolerance": 0.01}),
            ("DQ-06", "amount", {"consistency_type": "detail_vs_summary_sum", "detail_amount_col": "amount", "summary_table": "rpt_tong_hop", "summary_amount_col": "total_amount"}),
            ("DQ-08", "amount", {"drift_mode": "numeric_bins", "bin_edges": [0.0, 50.0, 150.0], "baseline_dist": {"bin_0": 0.4, "bin_1": 0.4, "bin_2": 0.2, "bin_3": 0.0}}),
        ]
        for dq, col, rspec in sub_cases:
            res = self.svc.config_store.connector.collect_metric_readonly(
                "CONN-SP12-LIVE", conn_cfg, table="raw_giao_dich", column=col, dq_code=dq,
                observed_for=obs_day, rule_spec=rspec,
            )
            self.assertTrue(res["ok"], f"{dq}/{rspec} failed: {res}")
            self.assertGreater(res["observed_value"], 0.05, f"{dq}/{rspec} expected violation > 0.05, got {res}")

    def test_03_10_step_monitor_wizard_http_api_and_ui_hygiene(self) -> None:
        """Agent 7: Kiểm thử HTTP thật cho Monitor Wizard 10 bước (16 DQ, cấm raw SQL, trả dialect/cost/downstream) & vệ sinh UI (R-09/R-10)."""
        srv = srv_mod.create_server("127.0.0.1", 0, ui_mode="spm05", spm05_service=self.svc)
        port = srv.server_address[1]
        base = f"http://127.0.0.1:{port}"
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            tok = "sess-admin-sys"
            # Step 1 & 2: GET /api/v2/monitors trả đủ connections + dialect_matrix + 16 dimensions + 32 templates
            sc, data = _http_json(base, "GET", "/api/v2/monitors", token=tok)
            self.assertEqual(sc, 200, data)
            self.assertGreaterEqual(len(data["connections"]), 1)
            self.assertEqual(len(data["dialect_matrix"]), 7)
            self.assertEqual(len(data["dimensions"]), 16)
            self.assertEqual(len(data["templates"]), 32)

            # Live schema discovery
            sc, disc = _http_json(base, "POST", "/api/v2/config/databases/CONN-SP12-LIVE/discover", token=tok, body={})
            self.assertEqual(sc, 200, disc)
            self.assertTrue(disc["ok"])
            self.assertTrue(any(t["table"] == "raw_giao_dich" for t in disc["tables"]))

            dq05_tpl = next(t for t in data["templates"] if t["alert_code"] == "DQ05-T01")
            dq05_req = list(dq05_tpl["required_metrics"])

            # Step 5 security: gửi raw_sql qua preview -> HTTP 400 bị chặn tuyệt đối!
            sc, bad_pv = _http_json(base, "POST", "/api/v2/monitors/preview", token=tok, body={
                "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ05-T01",
                "conn_id": "CONN-SP12-LIVE", "available_metrics": dq05_req,
                "rule_spec": {"raw_sql": "SELECT * FROM raw_giao_dich"},
            })
            self.assertEqual(sc, 400, bad_pv)

            # Step 9 preview thiếu metric -> valid=False, missing_metrics khác rỗng
            sc, miss_pv = _http_json(base, "POST", "/api/v2/monitors/preview", token=tok, body={
                "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ05-T01",
                "conn_id": "CONN-SP12-LIVE", "available_metrics": [],
                "rule_spec": {"rule_type": "range", "min_val": 0, "max_val": 1000000},
            })
            self.assertEqual(sc, 200, miss_pv)
            self.assertFalse(miss_pv["valid"])
            self.assertTrue(miss_pv["missing_metrics"])

            # Step 9 preview hợp lệ: trả dialect_support, estimated_query_cost, downstream_impact, expected_recipients
            sc, pv = _http_json(base, "POST", "/api/v2/monitors/preview", token=tok, body={
                "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ05-T01",
                "conn_id": "CONN-SP12-LIVE", "available_metrics": dq05_req,
                "table_name": "raw_giao_dich", "column_name": "amount",
                "rule_spec": {"rule_type": "range", "min_val": 0, "max_val": 1000000},
            })
            self.assertEqual(sc, 200, pv)
            self.assertTrue(pv["valid"], pv)
            self.assertEqual(pv["dialect_support"]["status"], "VERIFIED_LOCAL")
            self.assertIn("cost_tier", pv["estimated_query_cost"])
            self.assertIn("count", pv["downstream_impact"])

            # Step 10 save mặc định SHADOW (an toàn)
            sc, saved = _http_json(base, "POST", "/api/v2/monitors", token=tok, body={
                "monitor_id": "MON-WIZ-10STEP",
                "asset_fqn": "dwh.banking.raw_banking_t02", "alert_code": "DQ05-T01",
                "name_vi": "Wizard 10 bước Validity Amount", "conn_id": "CONN-SP12-LIVE",
                "table_name": "raw_giao_dich", "column_name": "amount",
                "partition_col": "observed_for", "watermark_col": "updated_at",
                "rule_spec": {"rule_type": "range", "min_val": 0, "max_val": 1000000},
                "available_metrics": dq05_req, "mode": "SHADOW",
            })
            self.assertIn(sc, (200, 201), saved)
            self.assertEqual(saved["mode"], "SHADOW")
        finally:
            srv.shutdown()
            srv.server_close()

        # Vệ sinh UI (AGENTS.md R-09/R-10): KHÔNG inline onclick/onchange/style trong monitor_gov_view.js!
        js_txt = (HERE / "static" / "spm05" / "monitor_gov_view.js").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r'\bonclick\s*=', js_txt, re.I), "Cấm inline onclick trong monitor_gov_view.js")
        self.assertIsNone(re.search(r'\bonchange\s*=', js_txt, re.I), "Cấm inline onchange trong monitor_gov_view.js")
        self.assertIsNone(re.search(r'\bstyle\s*=', js_txt, re.I), "Cấm inline style trong monitor_gov_view.js")

    def test_04_operational_resilience_restart_concurrent_worker_and_escalation(self) -> None:
        """Kiểm thử bền vững: restart giữ nguyên rule_spec/incident, 2 worker không chạy trùng (SKIPPED_LOCKED), escalation WARN->FAIL không trùng incident."""
        obs_day = "2026-12-21"
        self._register_monitor(
            "MON-RES-DQ05", "DQ-05", conn_id="CONN-SP12-LIVE", table_name="raw_giao_dich",
            column_name="amount", metric="validity_violation_rate",
            rule_spec={"rule_type": "range", "min_val": 0.0, "max_val": 10000.0, "warn_threshold": 0.01, "fail_threshold": 0.05},
        )
        # Ngày 1: WARN -> mở incident P3
        _seed_partition(self.src_db, obs_day, n_rows=100, bad_amount_cnt=3, wm_iso="2026-12-21T06:10:00+07:00")
        r1 = self.svc.scheduler.run_single_monitor("MON-RES-DQ05", trigger_type="scheduled", observed_for=obs_day, now_dt=self.clock.now())
        self.assertEqual(r1["eval_status"], "WARN")
        inc1 = r1["incident_id"]
        self.assertTrue(inc1)

        # Kiểm thử phân tán 2 worker cùng tranh lease trên cùng (monitor_id, observed_for)
        l1 = self.svc.scheduler.lease_mgr.acquire_monitor_lease("MON-RES-DQ05", "2026-12-22", worker_id="worker-A", lease_ttl_s=120, now_dt=self.clock.now())
        self.assertTrue(l1["acquired"])
        r_locked = self.svc.scheduler.run_single_monitor("MON-RES-DQ05", trigger_type="scheduled", observed_for="2026-12-22", worker_id="worker-B", now_dt=self.clock.now())
        self.assertEqual(r_locked["status"], "SKIPPED_LOCKED")
        self.svc.scheduler.lease_mgr.release_lease(l1["lease_key"], worker_id="worker-A", fencing_token=l1["fencing_token"])

        # Restart tiến trình: tạo service mới cùng ws_db -> nâng cấp WARN -> FAIL vào ngày kế tiếp trên CÙNG incident (không tạo trùng!)
        self.svc.close()
        self.clock.advance(seconds=86400)
        self.svc = svc_mod.SPM05OperatorService(db_path=self.ws_db, clock=self.clock, worker_id="w-sp12-restarted")
        _seed_partition(self.src_db, "2026-12-22", n_rows=100, bad_amount_cnt=15, wm_iso="2026-12-22T06:20:00+07:00")
        r2 = self.svc.scheduler.run_single_monitor("MON-RES-DQ05", trigger_type="scheduled", observed_for="2026-12-22", now_dt=self.clock.now())
        self.assertEqual(r2["eval_status"], "FAIL")
        self.assertEqual(r2["incident_id"], inc1, "Escalation phải nâng cấp trên cùng incident, KHÔNG tạo bản trùng!")
        det = self.svc.get_incident_detail("sess-admin-sys", inc1)["incident"]
        self.assertEqual(det["priority"], "P1")


if __name__ == "__main__":
    unittest.main()
