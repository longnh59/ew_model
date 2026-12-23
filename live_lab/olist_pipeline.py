"""Pipeline dữ liệu thực tế đa tầng Olist E-Commerce (Bronze -> Silver -> Gold) trên SQLite cục bộ.

Chạy độc lập với cửa sổ ngắn (mặc định 14 ngày) bằng thu thập SQL push-down thực tế (`db_adapters.collect_day_sqlite`)
và đặc tả chuẩn `asset_spec`:
- Bronze: `bronze_olist_orders` (đơn hàng gốc theo 27 bang Brazil, trạng thái đơn, độ trễ duyệt)
- Silver: `silver_olist_order_items` (chi tiết dòng hàng làm sạch, giá, phí ship, quy tắc R_NEG_PRICE)
- Gold  : `gold_olist_daily_gmv` (GMV & ticket trung bình hằng ngày theo bang)

Hỗ trợ cả nạp CSV Olist thật (`--csv-dir`) hoặc bộ sinh dữ liệu phản ánh phân phối thực của Olist (`--days 14 --inject all`).
"""
import argparse
import csv
import json
import random
import sqlite3
import sys
import tempfile
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
ROOT = LAB_DIR.parent
sys.path.insert(0, str(ROOT / "dq_ew"))
sys.path.insert(0, str(LAB_DIR))

import asset_spec  # noqa: E402
import config_store  # noqa: E402
import db_adapters  # noqa: E402
import engine  # noqa: E402

TZ = "+07:00"
END_DAY = date(2026, 12, 10)  # Trước 2026-12-15 để tương thích kiểm tra _clamp_ts (FIX-02)

# 27 đơn vị liên bang Brazil (dữ liệu Olist thực tế: SP chiếm ~42%, RJ ~13%, MG ~12%)
BR_STATES = [
    ("SP", 0.420), ("RJ", 0.130), ("MG", 0.118), ("RS", 0.055), ("PR", 0.051),
    ("SC", 0.037), ("BA", 0.034), ("DF", 0.022), ("ES", 0.021), ("GO", 0.020),
    ("PE", 0.017), ("CE", 0.013), ("PA", 0.010), ("MT", 0.009), ("MA", 0.007),
    ("MS", 0.007), ("PB", 0.005), ("PI", 0.005), ("RN", 0.005), ("AL", 0.004),
    ("SE", 0.004), ("TO", 0.003), ("RO", 0.003), ("AM", 0.002), ("AC", 0.001),
    ("AP", 0.001), ("RR", 0.001),
]
STATUS_WEIGHTS = [
    ("delivered", 0.920),
    ("shipped", 0.035),
    ("processing", 0.020),
    ("canceled", 0.015),
    ("invoiced", 0.010),
]

OLIST_ASSET_SPECS = {  # noqa: E501 - đặc tả chuẩn theo dq_ew/asset_spec.schema.json
    "bronze_olist_orders": {
        "asset_fqn": "ecommerce.olist_bronze.bronze_olist_orders",
        "connection_id": "conn_olist_sqlite",
        "dialect": "sqlite",
        "scan_mode": "incremental",
        "period": {"column": "order_date", "grain": "day", "format": "YYYY-MM-DD"},
        "key_columns": ["order_id"],
        "required_columns": ["customer_id", "customer_state", "order_status"],
        "distinct_columns": ["customer_id"],
        "numeric_columns": ["approved_delay_min"],
        "category_columns": ["order_status"],
        "segment_columns": [
            {
                "column": "customer_state",
                "segment_set": "br_states",
                "expected": {"type": "static", "values": [s for s, _ in BR_STATES]},
            }
        ],
    },
    "silver_olist_order_items": {
        "asset_fqn": "ecommerce.olist_silver.silver_olist_order_items",
        "connection_id": "conn_olist_sqlite",
        "dialect": "sqlite",
        "scan_mode": "incremental",
        "period": {"column": "order_date", "grain": "day", "format": "YYYY-MM-DD"},
        "key_columns": ["order_id"],
        "required_columns": ["product_id", "freight_value"],
        "distinct_columns": ["product_id", "seller_id"],
        "numeric_columns": ["price", "freight_value"],
        "rules": [
            {
                "rule_id": "R_NEG_PRICE",
                "column": "price",
                "kind": "expression",
                "sql": (
                    'SELECT SUM(CASE WHEN "price" <= 0 OR "price" IS NULL THEN 1 ELSE 0 END) AS fail_cnt, '
                    'COUNT(*) AS total_cnt FROM "silver_olist_order_items" WHERE "order_date" = ?'
                ),
            }
        ],
    },
    "gold_olist_daily_gmv": {
        "asset_fqn": "ecommerce.olist_gold.gold_olist_daily_gmv",
        "connection_id": "conn_olist_sqlite",
        "dialect": "sqlite",
        "scan_mode": "incremental",
        "period": {"column": "order_date", "grain": "day", "format": "YYYY-MM-DD"},
        "key_columns": [],
        "required_columns": ["customer_state", "gmv_brl"],
        "numeric_columns": ["gmv_brl", "avg_ticket_brl", "cancel_rate"],
    },
}

OLIST_TABLES = [
    ("bronze_olist_orders", "", 3, 3, 3, 2, 2, 0, 1, "", "team_ecom_ingest", "05:00"),
    ("silver_olist_order_items", "", 3, 3, 2, 2, 2, 0, 1, "bronze_olist_orders", "team_ecom_etl", "05:30"),
    ("gold_olist_daily_gmv", "", 3, 2, 2, 1, 3, 0, 1, "silver_olist_order_items", "team_bi_gmv", "06:00"),
]

OLIST_MONITORS = [
    ("OL.br.rows", "MET-04", "VO-01", "bronze_olist_orders", "", "rows_inserted", "", "MAD", "dow", "Cao", "1|2", "", "{}"),
    ("OL.br.state_seg", "MET-12", "LW-02", "bronze_olist_orders", "customer_state", "segment_row_count", "*", "MAD", "dow", "Rất cao", "1|2", "", '{"segment_set": "br_states", "k_fail": 4.2}'),
    ("OL.br.status_psi", "MET-19", "LW-09", "bronze_olist_orders", "order_status", "category_distribution", "", "PSI", "dow", "Trung bình", "1|2", "", "{}"),
    ("OL.br.delay_hw", "MET-04", "VO-02", "bronze_olist_orders", "", "rows_inserted", "", "HOLT_WINTERS", "dow", "Cao", "1|2", "", '{"season_len": 7}'),
    ("OL.sv.rows", "MET-04", "VO-01", "silver_olist_order_items", "", "rows_inserted", "", "MAD", "dow", "Cao", "1|2", "", "{}"),
    ("OL.sv.freight_null", "MET-14", "LW-06", "silver_olist_order_items", "freight_value", "null_rate", "", "MAD", "none", "Cao", "1|2", "", "{}"),
    ("OL.sv.freight_cusum", "MET-15", "LW-07", "silver_olist_order_items", "freight_value", "null_rate", "", "CUSUM", "none", "Trung bình", "1|2", "", "{}"),
    ("OL.sv.price_mean", "MET-17", "DI-03", "silver_olist_order_items", "price", "numeric_profile", "mean", "MAD", "none", "Cao", "1|2", "", "{}"),
    ("OL.sv.rule_neg_price", "MET-21", "VN-01", "silver_olist_order_items", "", "rule_fail_rate", "R_NEG_PRICE", "RULE", "none", "Rất cao", "1|2", "", '{"op": "gt", "fail": 0.01, "warn": 0.002}'),
    ("OL.gd.gmv_mean", "MET-17", "DI-03", "gold_olist_daily_gmv", "gmv_brl", "numeric_profile", "mean", "MAD", "dow", "Cao", "1|2", "", "{}"),
]


def _pick_weighted(rnd, items):
    r = rnd.random()
    acc = 0.0
    for k, w in items:
        acc += w
        if r <= acc:
            return k
    return items[-1][0]


def init_olist_schema(con):
    con.executescript(
        """
        DROP TABLE IF EXISTS gold_olist_daily_gmv;
        DROP TABLE IF EXISTS silver_olist_order_items;
        DROP TABLE IF EXISTS bronze_olist_orders;

        CREATE TABLE bronze_olist_orders (
            order_id TEXT PRIMARY KEY,
            customer_id TEXT,
            customer_state TEXT,
            order_status TEXT,
            order_date TEXT,
            approved_delay_min REAL
        );
        CREATE TABLE silver_olist_order_items (
            order_id TEXT,
            order_item_id INTEGER,
            product_id TEXT,
            seller_id TEXT,
            customer_state TEXT,
            price REAL,
            freight_value REAL,
            order_date TEXT,
            PRIMARY KEY (order_id, order_item_id)
        );
        CREATE TABLE gold_olist_daily_gmv (
            order_date TEXT,
            customer_state TEXT,
            orders_cnt INTEGER,
            gmv_brl REAL,
            avg_ticket_brl REAL,
            cancel_rate REAL,
            PRIMARY KEY (order_date, customer_state)
        );
        CREATE INDEX idx_br_date ON bronze_olist_orders(order_date);
        CREATE INDEX idx_sv_date ON silver_olist_order_items(order_date);
        CREATE INDEX idx_gd_date ON gold_olist_daily_gmv(order_date);
        """
    )


def _rebuild_gold_for_day(con, day_str):
    con.execute("DELETE FROM gold_olist_daily_gmv WHERE order_date = ?", (day_str,))
    con.execute(
        """
        INSERT INTO gold_olist_daily_gmv(order_date, customer_state, orders_cnt, gmv_brl, avg_ticket_brl, cancel_rate)
        SELECT
            b.order_date,
            b.customer_state,
            COUNT(DISTINCT b.order_id) AS orders_cnt,
            COALESCE(SUM(COALESCE(s.price, 0.0) + COALESCE(s.freight_value, 0.0)), 0.0) AS gmv_brl,
            COALESCE(SUM(COALESCE(s.price, 0.0)), 0.0) / MAX(1, COUNT(DISTINCT b.order_id)) AS avg_ticket_brl,
            SUM(CASE WHEN b.order_status = 'canceled' THEN 1.0 ELSE 0.0 END) / MAX(1, COUNT(DISTINCT b.order_id)) AS cancel_rate
        FROM bronze_olist_orders b
        LEFT JOIN silver_olist_order_items s
            ON s.order_id = b.order_id AND s.order_date = b.order_date
        WHERE b.order_date = ?
        GROUP BY b.order_date, b.customer_state
        """,
        (day_str,),
    )


def load_olist_csvs(con, csv_dir):
    """Nạp dữ liệu thật từ bộ Kaggle Olist CSV nếu có (`olist_orders_dataset.csv`, `olist_order_items_dataset.csv`)."""
    cdir = Path(csv_dir)
    orders_csv = cdir / "olist_orders_dataset.csv"
    items_csv = cdir / "olist_order_items_dataset.csv"
    customers_csv = cdir / "olist_customers_dataset.csv"
    if not orders_csv.exists() or not items_csv.exists():
        raise FileNotFoundError(f"Thiếu olist_orders_dataset.csv hoặc olist_order_items_dataset.csv trong {cdir}")

    cust_state = {}
    if customers_csv.exists():
        with customers_csv.open(encoding="utf-8") as f:
            for r in csv.DictReader(f):
                cust_state[r["customer_id"]] = r.get("customer_state", "SP")

    init_olist_schema(con)
    order_meta = {}
    days = set()
    with orders_csv.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            ts = (r.get("order_purchase_timestamp") or "").strip()
            if len(ts) < 10:
                continue
            d = ts[:10]
            oid = r["order_id"]
            cid = r.get("customer_id", "")
            st_code = cust_state.get(cid, "SP")
            status = r.get("order_status", "delivered")
            order_meta[oid] = (st_code, d)
            days.add(d)
            con.execute(
                "INSERT OR IGNORE INTO bronze_olist_orders VALUES(?,?,?,?,?,?)",
                (oid, cid, st_code, status, d, 18.0),
            )

    with items_csv.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            oid = r["order_id"]
            st_code, d = order_meta.get(oid, ("SP", ""))
            if not d:
                continue
            price = float(r["price"]) if r.get("price") else 0.0
            freight = float(r["freight_value"]) if r.get("freight_value") else None
            con.execute(
                "INSERT OR IGNORE INTO silver_olist_order_items VALUES(?,?,?,?,?,?,?,?)",
                (oid, int(r.get("order_item_id") or 1), r.get("product_id", ""), r.get("seller_id", ""), st_code, price, freight, d),
            )

    for d in sorted(days):
        _rebuild_gold_for_day(con, d)
    con.commit()
    return sorted(days)


def build_realistic_olist_db(db_path, days=14, inject="all", seed=42):
    """Dựng 3 tầng Bronze -> Silver -> Gold Olist sát thực tế trên SQLite với kịch bản lỗi tùy chọn."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path))
    init_olist_schema(con)
    rnd = random.Random(seed)
    start_day = END_DAY - timedelta(days=days - 1)
    all_days = []

    fault_set = (
        {"sp_outage", "freight_null_spike", "status_psi_shift", "price_drift", "neg_price_rule"}
        if inject == "all"
        else set()
        if inject == "none"
        else {x.strip() for x in str(inject).split(",") if x.strip()}
    )

    for i in range(days):
        day = start_day + timedelta(days=i)
        day_str = str(day)
        all_days.append(day_str)
        # Mùa vụ thật của TMĐT Brazil: cuối tuần giảm ~28%, đầu tuần cao
        dow_mult = 0.72 if day.weekday() == 6 else 0.80 if day.weekday() == 5 else 1.0 + 0.05 * (day.weekday() == 0)
        n_orders = int(round(360 * dow_mult * (1.0 + rnd.gauss(0, 0.02))))

        is_sp_outage = ("sp_outage" in fault_set) and (i == days - 1)
        is_null_spike = ("freight_null_spike" in fault_set) and (i >= days - 2)
        is_psi_shift = ("status_psi_shift" in fault_set) and (i == days - 1)
        is_price_drift = ("price_drift" in fault_set) and (i == days - 1)
        is_neg_price = ("neg_price_rule" in fault_set) and (i == days - 1)

        if is_psi_shift:
            st_weights = [("delivered", 0.45), ("canceled", 0.35), ("processing", 0.12), ("shipped", 0.05), ("invoiced", 0.03)]
        else:
            st_weights = STATUS_WEIGHTS

        for k in range(n_orders):
            state = _pick_weighted(rnd, BR_STATES)
            if is_sp_outage and state == "SP":
                continue  # Kịch bản 1: mất dữ liệu bang SP ở Bronze -> lan xuống Silver & Gold
            oid = f"ol_{day_str}_{k:05d}"
            cid = f"cu_{rnd.randint(1, 20000):05d}"
            status = _pick_weighted(rnd, st_weights)
            delay = max(2.0, rnd.gauss(18.0, 4.0))
            con.execute(
                "INSERT INTO bronze_olist_orders VALUES(?,?,?,?,?,?)",
                (oid, cid, state, status, day_str, round(delay, 2)),
            )

            # Mỗi đơn ~1.15 item ở Silver
            n_items = 2 if rnd.random() < 0.15 else 1
            for item_idx in range(1, n_items + 1):
                pid = f"pr_{rnd.randint(1, 450):04d}"
                sid = f"se_{rnd.randint(1, 120):03d}"
                if is_neg_price and k % 12 == 0:
                    price = -15.0  # Vi phạm quy tắc giá âm
                else:
                    price = max(12.0, rnd.gauss(120.0, 22.0)) * (4.2 if is_price_drift else 1.0)
                null_prob = 0.28 if is_null_spike else 0.015
                freight = None if rnd.random() < null_prob else round(max(6.0, rnd.gauss(19.5, 4.5)), 2)
                con.execute(
                    "INSERT INTO silver_olist_order_items VALUES(?,?,?,?,?,?,?,?)",
                    (oid, item_idx, pid, sid, state, round(price, 2), freight, day_str),
                )

        _rebuild_gold_for_day(con, day_str)

    con.commit()
    con.close()
    return all_days


def setup_olist_cfg_dir(cfg_dir):
    cfg_dir = Path(cfg_dir)
    cfg_dir.mkdir(parents=True, exist_ok=True)
    defaults = json.loads((ROOT / "dq_ew" / "defaults.json").read_text("utf-8"))
    defaults["segment_sets"]["br_states"] = [s for s, _ in BR_STATES]
    defaults["min_denominator"] = 50
    (cfg_dir / "defaults.json").write_text(json.dumps(defaults, ensure_ascii=False, indent=2), "utf-8")
    (cfg_dir / "policy.json").write_text((ROOT / "dq_ew" / "policy.json").read_text("utf-8"), "utf-8")

    with (cfg_dir / "holidays.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "name"])

    with (cfg_dir / "tables.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "table_name", "tier_override", "c_downstream_user", "c_data_type", "c_deadline",
            "c_downstream_count", "c_usage", "regulator", "core", "upstream", "owner", "deadline",
        ])
        for row in OLIST_TABLES:
            w.writerow(row)

    with (cfg_dir / "monitors.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "monitor_id", "met_id", "alert_codes", "table_name", "column_name", "metric",
            "segment_key", "method", "seasonality", "severity", "tiers", "consecutive_n", "params",
        ])
        for row in OLIST_MONITORS:
            w.writerow(row)
    return cfg_dir


def run_pipeline(days=14, inject="all", db_path=None, metrics_db=None, csv_dir=None, seed=42, register_live=False):
    """Chạy trọn pipeline: nạp Olist SQLite 3 tầng -> thu SQL push-down -> đánh giá ngắn hạn -> trả summary."""
    schema = asset_spec.load_schema()
    spec_errors = {}
    for tbl, spec in OLIST_ASSET_SPECS.items():
        errs = asset_spec.validate_asset_spec(spec, schema)
        if errs:
            spec_errors[tbl] = errs
    if spec_errors:
        raise ValueError(f"Asset spec không hợp lệ: {spec_errors}")

    with tempfile.TemporaryDirectory() as tmp_cfg:
        cfg_dir = setup_olist_cfg_dir(tmp_cfg)
        wh_path = Path(db_path) if db_path else (LAB_DIR / "olist_warehouse.db")
        met_path = Path(metrics_db) if metrics_db else (LAB_DIR / "olist_metrics.db")
        if met_path.exists():
            met_path.unlink()

        if csv_dir:
            wh_path.parent.mkdir(parents=True, exist_ok=True)
            wcon = sqlite3.connect(str(wh_path))
            all_days = load_olist_csvs(wcon, csv_dir)
            wcon.close()
        else:
            all_days = build_realistic_olist_db(wh_path, days=days, inject=inject, seed=seed)

        eng = engine.Engine(str(met_path), cfg_dir=cfg_dir)
        total_pts = 0
        try:
            for d_str in all_days:
                col_at = f"{date.fromisoformat(d_str) + timedelta(days=1)}T05:50:00{TZ}"
                for tbl in ("bronze_olist_orders", "silver_olist_order_items", "gold_olist_daily_gmv"):
                    total_pts += db_adapters.collect_day_sqlite(eng, wh_path, tbl, OLIST_ASSET_SPECS[tbl], d_str, col_at)
            eng.con.commit()
            eng.replay(auto_label=False)

            incidents = [dict(r) for r in eng.con.execute(
                "SELECT id, table_name, monitor_ids, parent_id, severity, priority, status, last_anomaly_for "
                "FROM incident ORDER BY id"
            )]
            alerts_last = [dict(r) for r in eng.con.execute(
                "SELECT monitor_id, table_name, segment_key, status, mode, value, score, detail "
                "FROM result WHERE substr(observed_for,1,10)=? AND status IN ('WARN','FAIL') ORDER BY status, monitor_id",
                (all_days[-1],),
            )]
            active_mons = eng.con.execute(
                "SELECT COUNT(DISTINCT monitor_id) FROM monitor_state WHERE mode='ACTIVE'"
            ).fetchone()[0]
        finally:
            eng.con.close()

    if register_live:
        store = config_store.ConfigStore(LAB_DIR / "config.db", LAB_DIR / "config")
        store.upsert_connection({
            "conn_id": "conn_olist_sqlite",
            "db_type": "sqlite",
            "domain": "an_sinh",
            "local_sqlite_path": str(wh_path),
            "description": "Olist E-Commerce 3-layer SQLite (Bronze->Silver->Gold)",
            "enabled": 1,
        }, actor="olist_pipeline")
        store.con.close()

    wcon = sqlite3.connect(str(wh_path))
    row_counts = {
        t: wcon.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        for t in ("bronze_olist_orders", "silver_olist_order_items", "gold_olist_daily_gmv")
    }
    wcon.close()

    return {
        "days": len(all_days),
        "day_range": [all_days[0], all_days[-1]] if all_days else [],
        "inject": inject,
        "warehouse_db": str(wh_path),
        "metrics_db": str(met_path),
        "row_counts": row_counts,
        "metric_points": total_pts,
        "active_monitors": int(active_mons),
        "total_monitors": len(OLIST_MONITORS),
        "incident_count": len(incidents),
        "root_incidents": sum(1 for x in incidents if x["parent_id"] is None),
        "child_incidents": sum(1 for x in incidents if x["parent_id"] is not None),
        "incidents": incidents,
        "last_day_alerts": alerts_last,
    }


def main():
    p = argparse.ArgumentParser(description="Chạy pipeline dữ liệu thật 3 tầng Olist (SQLite -> dq_ew)")
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--inject", default="all", help="all | none | sp_outage,freight_null_spike,...")
    p.add_argument("--csv-dir", default=None, help="Thư mục chứa olist_orders_dataset.csv thật (tùy chọn)")
    p.add_argument("--db-path", default=None)
    p.add_argument("--metrics-db", default=None)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--register-live", action="store_true", help="Đăng ký conn_olist_sqlite vào config.db")
    args = p.parse_args()
    out = run_pipeline(
        days=args.days,
        inject=args.inject,
        db_path=args.db_path,
        metrics_db=args.metrics_db,
        csv_dir=args.csv_dir,
        seed=args.seed,
        register_live=args.register_live,
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
