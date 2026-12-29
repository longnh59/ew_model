"""Multi-Storage 90-day Demo Data Seeder for ew-platform-dev-01.

Seeds 4 storage engines + SQLite with deterministic weekday/weekend seasonality,
end-of-month spikes, upward trend, and 11+ real DQ anomalies in the last 7 days:
- PostgreSQL 16 (demo_bank_pg / bank_dwh: raw, stg views, core, mart) + read-only user dwh_ro
- MySQL 8.4 (demo_ecom_mysql / ecom_oltp + ecom_mart views) + read-only user ecom_ro
- ClickHouse 24.8 (demo_telemetry_ch / analytics_olap) + read-only user ch_ro
- MinIO S3 (demo_datalake_minio / datalake-raw, datalake-curated, datalake-reports)
- SQLite (demo_finance_lake.db: 4 finance tables)

Supports --dry-run and --only pg,mysql,clickhouse,minio,sqlite.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import csv
from datetime import date, datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import random
import sqlite3
import sys
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import catalog_spec as spec

TZ_VN = timezone(timedelta(hours=7))

PROVINCES = [
    ("HN", "Hà Nội", "NORTH", "Khu kinh tế Bắc Bộ"),
    ("HCM", "TP. Hồ Chí Minh", "SOUTH", "Đông Nam Bộ"),
    ("DN", "Đà Nẵng", "CENTRAL", "Duyên hải Nam Trung Bộ"),
    ("CT", "Cần Thơ", "SOUTH", "Đồng bằng sông Cửu Long"),
    ("HP", "Hải Phòng", "NORTH", "Khu kinh tế Bắc Bộ"),
    ("BD", "Bình Dương", "SOUTH", "Đông Nam Bộ"),
    ("NA", "Nghệ An", "CENTRAL", "Bắc Trung Bộ"),
    ("KH", "Khánh Hòa", "CENTRAL", "Duyên hải Nam Trung Bộ"),
]
CHANNELS = ["MOBILE", "WEB", "ATM", "POS", "BRANCH"]
TXN_TYPES = ["TRANSFER", "BILL", "QR", "CARD"]
SEGMENTS = ["RETAIL", "AFFLUENT", "SME"]
ECOM_CHANNELS = ["APP_IOS", "APP_ANDROID", "WEB", "MARKETPLACE"]
CARRIERS = ["GHN", "GHTK", "VIETTEL_POST", "JT_EXPRESS"]
PLATFORMS = ["IOS", "ANDROID", "WEB"]
TELCOS = ["VIETTEL", "VINAPHONE", "MOBIFONE"]
OTP_CHANNELS = ["SMS", "ZNS", "SMART_OTP"]


def _season_factor(d: date, day_idx: int, total_days: int) -> float:
    weekday = 1.12 if d.weekday() < 5 else 0.78
    eom = 1.25 if d.day >= 27 else (1.10 if d.day <= 3 else 1.0)
    trend = 0.92 + 0.16 * (day_idx / max(1, total_days - 1))
    return weekday * eom * trend


def _date_series(end_date: date, days: int) -> list[date]:
    start = end_date - timedelta(days=days - 1)
    return [start + timedelta(days=i) for i in range(days)]


def _valid_cccd(rng: random.Random) -> str:
    return "0" + "".join(str(rng.randint(0, 9)) for _ in range(11))


def _valid_phone(rng: random.Random) -> str:
    return "09" + "".join(str(rng.randint(0, 9)) for _ in range(8))


def _safe_sql_ident(name: str) -> str:
    out = "".join(ch for ch in str(name) if ch.isalnum() or ch == "_")
    if not out:
        raise ValueError(f"Invalid SQL identifier: {name!r}")
    return out


# ---------------------------------------------------------------------------
# PostgreSQL 16 Seeder
# ---------------------------------------------------------------------------
def seed_postgres(dates: list[date], rng: random.Random) -> dict[str, int]:
    import psycopg  # type: ignore[import-not-found]
    from psycopg import sql  # type: ignore[import-not-found]

    host = os.environ.get("DEMO_PG_HOST", "127.0.0.1")
    port = int(os.environ.get("DEMO_PG_PORT", "5435"))
    dbname = os.environ.get("DEMO_PG_DB", "bank_dwh")
    admin_user = os.environ.get("DEMO_PG_ADMIN_USER", "dwh_admin")
    admin_pass = os.environ["DEMO_PG_ADMIN_PASS"]
    ro_user = _safe_sql_ident(os.environ.get("DEMO_PG_RO_USER", "dwh_ro"))
    ro_pass = os.environ["DEMO_PG_RO_PASS"]

    dsn = f"host={host} port={port} dbname={dbname} user={admin_user} password={admin_pass}"
    counts: dict[str, int] = {}
    end_d = dates[-1]

    with psycopg.connect(dsn, autocommit=True) as con:
        with con.cursor() as cur:
            for schema in ("raw", "stg", "core", "mart"):
                cur.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")

            # Recreate views then tables cleanly (idempotent re-seed)
            for v in ("mart.rpt_sbv_regulatory_summary", "mart.rpt_executive_revenue_daily",
                      "stg.stg_customer_clean", "stg.stg_payment_enriched", "stg.stg_loan_enriched"):
                cur.execute(f"DROP VIEW IF EXISTS {v}")
            for t in ("mart.rpt_finance_gl_reconciliation", "core.fct_credit_risk_daily",
                      "core.fct_daily_payment", "core.dim_customer_360",
                      "raw.raw_loan_repayment", "raw.raw_payment_txn",
                      "raw.raw_account_master", "raw.raw_customer_kyc", "raw.raw_dim_province"):
                cur.execute(f"DROP TABLE IF EXISTS {t} CASCADE")

            cur.execute("""
                CREATE TABLE raw.raw_dim_province (
                    province_code VARCHAR(16) PRIMARY KEY,
                    province_name VARCHAR(120) NOT NULL,
                    region_code VARCHAR(24) NOT NULL,
                    economic_zone VARCHAR(120) NOT NULL,
                    is_active BOOLEAN NOT NULL DEFAULT TRUE,
                    observed_for DATE NOT NULL,
                    updated_at TIMESTAMP NOT NULL
                );
                CREATE TABLE raw.raw_customer_kyc (
                    cust_id VARCHAR(32) NOT NULL,
                    observed_for DATE NOT NULL,
                    national_id VARCHAR(32),
                    full_name VARCHAR(120) NOT NULL,
                    phone VARCHAR(32),
                    email VARCHAR(120),
                    dob DATE,
                    province_code VARCHAR(16) NOT NULL,
                    branch_code VARCHAR(16) NOT NULL,
                    segment VARCHAR(24) NOT NULL,
                    kyc_status VARCHAR(24) NOT NULL,
                    risk_rating VARCHAR(16) NOT NULL,
                    version_no INT NOT NULL DEFAULT 1,
                    sync_action VARCHAR(4) NOT NULL DEFAULT 'I',
                    updated_at TIMESTAMP NOT NULL
                );
                CREATE INDEX ix_kyc_obs ON raw.raw_customer_kyc(observed_for);

                CREATE TABLE raw.raw_account_master (
                    account_id VARCHAR(32) NOT NULL,
                    cust_id VARCHAR(32) NOT NULL,
                    observed_for DATE NOT NULL,
                    account_type VARCHAR(16) NOT NULL,
                    currency VARCHAR(8) NOT NULL,
                    balance_amt NUMERIC(18,2) NOT NULL,
                    available_amt NUMERIC(18,2) NOT NULL,
                    interest_rate NUMERIC(6,3) NOT NULL,
                    branch_code VARCHAR(16) NOT NULL,
                    province_code VARCHAR(16) NOT NULL,
                    status VARCHAR(16) NOT NULL,
                    opened_date DATE NOT NULL,
                    version_no INT NOT NULL DEFAULT 1,
                    updated_at TIMESTAMP NOT NULL
                );
                CREATE INDEX ix_acc_obs ON raw.raw_account_master(observed_for);

                CREATE TABLE raw.raw_payment_txn (
                    txn_id VARCHAR(40) NOT NULL,
                    account_id VARCHAR(32) NOT NULL,
                    cust_id VARCHAR(32) NOT NULL,
                    observed_for DATE NOT NULL,
                    event_ts TIMESTAMP NOT NULL,
                    amount NUMERIC(18,2) NOT NULL,
                    fee_amt NUMERIC(18,2) NOT NULL,
                    currency VARCHAR(8) NOT NULL,
                    channel VARCHAR(24) NOT NULL,
                    txn_type VARCHAR(24) NOT NULL,
                    province_code VARCHAR(16) NOT NULL,
                    branch_code VARCHAR(16) NOT NULL,
                    status VARCHAR(16) NOT NULL,
                    version_no INT NOT NULL DEFAULT 1,
                    sync_action VARCHAR(4) NOT NULL DEFAULT 'I',
                    updated_at TIMESTAMP NOT NULL
                );
                CREATE INDEX ix_pay_obs ON raw.raw_payment_txn(observed_for);

                CREATE TABLE raw.raw_loan_repayment (
                    repayment_id VARCHAR(40) NOT NULL,
                    loan_id VARCHAR(32) NOT NULL,
                    cust_id VARCHAR(32) NOT NULL,
                    observed_for DATE NOT NULL,
                    due_date DATE NOT NULL,
                    paid_date DATE,
                    principal_amt NUMERIC(18,2) NOT NULL,
                    interest_amt NUMERIC(18,2) NOT NULL,
                    penalty_amt NUMERIC(18,2) NOT NULL,
                    dpd_days INT NOT NULL DEFAULT 0,
                    province_code VARCHAR(16) NOT NULL,
                    status VARCHAR(24) NOT NULL,
                    updated_at TIMESTAMP NOT NULL
                );
                CREATE INDEX ix_loan_obs ON raw.raw_loan_repayment(observed_for);

                CREATE TABLE core.dim_customer_360 (
                    cust_id VARCHAR(32) NOT NULL,
                    observed_for DATE NOT NULL,
                    national_id VARCHAR(32),
                    full_name VARCHAR(120) NOT NULL,
                    province_code VARCHAR(16) NOT NULL,
                    region_code VARCHAR(24) NOT NULL,
                    segment VARCHAR(24) NOT NULL,
                    risk_rating VARCHAR(16) NOT NULL,
                    active_accounts INT NOT NULL,
                    total_balance NUMERIC(18,2) NOT NULL,
                    kyc_complete_flag BOOLEAN NOT NULL,
                    updated_at TIMESTAMP NOT NULL
                );
                CREATE TABLE core.fct_daily_payment (
                    observed_for DATE NOT NULL,
                    province_code VARCHAR(16) NOT NULL,
                    channel VARCHAR(24) NOT NULL,
                    txn_count INT NOT NULL,
                    unique_cust_count INT NOT NULL,
                    gross_amount NUMERIC(18,2) NOT NULL,
                    total_fee NUMERIC(18,2) NOT NULL,
                    net_amount NUMERIC(18,2) NOT NULL,
                    failed_count INT NOT NULL,
                    source_row_count INT NOT NULL,
                    updated_at TIMESTAMP NOT NULL
                );
                CREATE TABLE core.fct_credit_risk_daily (
                    observed_for DATE NOT NULL,
                    province_code VARCHAR(16) NOT NULL,
                    loan_count INT NOT NULL,
                    total_principal NUMERIC(18,2) NOT NULL,
                    total_interest NUMERIC(18,2) NOT NULL,
                    total_penalty NUMERIC(18,2) NOT NULL,
                    avg_dpd NUMERIC(8,2) NOT NULL,
                    npl_count INT NOT NULL,
                    updated_at TIMESTAMP NOT NULL
                );
                CREATE TABLE mart.rpt_finance_gl_reconciliation (
                    recon_id VARCHAR(40) NOT NULL,
                    observed_for DATE NOT NULL,
                    ledger_code VARCHAR(24) NOT NULL,
                    province_code VARCHAR(16) NOT NULL,
                    source_row_count INT NOT NULL,
                    target_row_count INT NOT NULL,
                    source_amount NUMERIC(18,2) NOT NULL,
                    target_amount NUMERIC(18,2) NOT NULL,
                    diff_amount NUMERIC(18,2) NOT NULL,
                    recon_status VARCHAR(24) NOT NULL,
                    updated_at TIMESTAMP NOT NULL
                );
            """)

            # Real SQL views for automatic OpenMetadata view-lineage parsing
            for tdef in spec.POSTGRES_TABLES:
                if tdef["tableType"] == "View":
                    cur.execute(f"CREATE VIEW {tdef['schema']}.{tdef['name']} AS {tdef['viewDefinition']}")

            # 1. Provinces
            prov_rows = [(p[0], p[1], p[2], p[3], True, end_d, datetime.combine(end_d, datetime.min.time()).replace(hour=4)) for p in PROVINCES]
            cur.executemany(
                "INSERT INTO raw.raw_dim_province VALUES (%s,%s,%s,%s,%s,%s,%s)",
                prov_rows,
            )
            counts["raw.raw_dim_province"] = len(prov_rows)

            # 2. Seed 90 days of KYC, Accounts, Payments, Loans, Recon
            kyc_rows: list[tuple[Any, ...]] = []
            acc_rows: list[tuple[Any, ...]] = []
            pay_rows: list[tuple[Any, ...]] = []
            loan_rows: list[tuple[Any, ...]] = []
            dim_rows: list[tuple[Any, ...]] = []
            recon_rows: list[tuple[Any, ...]] = []

            for idx, d in enumerate(dates):
                days_ago = (end_d - d).days
                sf = _season_factor(d, idx, len(dates))
                base_ts = datetime(d.year, d.month, d.day, 4, 30, 0)
                # DQ-01 Freshness: raw_loan_repayment delayed by 6h on D0
                loan_ts = base_ts + timedelta(hours=6 if days_ago == 0 else 0)
                # DQ-15 CUSUM gradual drift on email null rate (0.5% -> 5.0% over last 7 days)
                email_null_p = 0.005 if days_ago >= 7 else (0.005 + (7 - days_ago) * 0.0065)
                # DQ-03 Completeness spike on national_id & phone on D0
                nid_null_p = 0.185 if days_ago == 0 else 0.003

                n_kyc = max(40, int(60 * sf))
                for i in range(n_kyc):
                    cid = f"C{1000 + i:05d}"
                    pcode = PROVINCES[i % len(PROVINCES)][0]
                    nid = None if rng.random() < nid_null_p else _valid_cccd(rng)
                    # DQ-05 Validity: invalid CCCD format on D0
                    if days_ago == 0 and nid is not None and i % 15 == 0:
                        nid = "BAD" + str(rng.randint(100, 999))
                    phone = None if rng.random() < nid_null_p else _valid_phone(rng)
                    email = None if rng.random() < email_null_p else f"{cid.lower()}@bank-demo.local"
                    seg = SEGMENTS[i % len(SEGMENTS)]
                    kyc_rows.append((
                        cid, d, nid, f"Khách hàng {cid}", phone, email,
                        date(1980 + (i % 25), (i % 12) + 1, (i % 27) + 1),
                        pcode, f"BR{pcode}0{(i % 3) + 1}", seg, "VERIFIED",
                        "LOW" if i % 5 else "MEDIUM", 1, "I", base_ts,
                    ))
                    bal = round(rng.uniform(5_000_000, 250_000_000) * sf, 2)
                    acc_rows.append((
                        f"A{1000 + i:05d}", cid, d, "CASA" if i % 3 else "SAVING", "VND",
                        bal, round(bal * 0.95, 2), round(rng.uniform(0.5, 6.2), 3),
                        f"BR{pcode}01", pcode, "ACTIVE", date(2023, 1, 1), 1, base_ts,
                    ))
                    dim_rows.append((
                        cid, d, nid, f"Khách hàng {cid}", pcode,
                        PROVINCES[i % len(PROVINCES)][2], seg, "LOW", 1, bal,
                        bool(nid and phone and email), base_ts,
                    ))

                # DQ-02 Volume drop -45% on D0
                n_pay = max(80, int(420 * sf * (0.55 if days_ago == 0 else 1.0)))
                day_pay_sum = 0.0
                for i in range(n_pay):
                    tid = f"TX{d.strftime('%Y%m%d')}-{i:05d}"
                    cust_i = rng.randint(0, n_kyc - 1)
                    cid = f"C{1000 + cust_i:05d}"
                    aid = f"A{1000 + cust_i:05d}"
                    pcode = PROVINCES[i % len(PROVINCES)][0]
                    # DQ-14 Segment missing: drop HN completely on D0
                    if days_ago == 0 and pcode == "HN":
                        pcode = "HCM"
                    # DQ-07 Referential orphan FK '99' on D0
                    if days_ago == 0 and i % 22 == 0:
                        pcode = "99"
                    # DQ-08 PSI drift on channel and amount in last 3 days
                    if days_ago <= 2:
                        ch = "MOBILE" if rng.random() < 0.72 else rng.choice(CHANNELS)
                        amt = round(rng.uniform(5_000_000, 45_000_000), 2)
                    else:
                        ch = rng.choice(CHANNELS)
                        amt = round(rng.uniform(200_000, 8_000_000), 2)
                    fee = round(amt * 0.002, 2)
                    ccy = "VND"
                    # DQ-05 Validity (negative amount & invalid currency) and DQ-06 Consistency (fee > amount)
                    if days_ago == 0 and i % 25 == 0:
                        amt = -abs(amt)
                    if days_ago == 0 and i % 30 == 0:
                        ccy = "XXX"
                    if days_ago == 0 and i % 28 == 0:
                        fee = abs(amt) + 50_000.0
                    # DQ-04 Uniqueness: ~12% duplicate txn_id on D0
                    if days_ago == 0 and i > 10 and i % 8 == 0:
                        tid = f"TX{d.strftime('%Y%m%d')}-{i - 1:05d}"
                    ev_ts = base_ts - timedelta(minutes=rng.randint(10, 600))
                    pay_rows.append((
                        tid, aid, cid, d, ev_ts, amt, fee, ccy, ch,
                        rng.choice(TXN_TYPES), pcode, f"BR{pcode}01",
                        "FAILED" if rng.random() < (0.09 if days_ago == 0 else 0.015) else "SUCCESS",
                        1, "I", base_ts,
                    ))
                    day_pay_sum += amt

                # Loan repayments
                n_loan = max(30, int(90 * sf))
                for i in range(n_loan):
                    pcode = PROVINCES[i % len(PROVINCES)][0]
                    dpd = 0 if rng.random() > 0.08 else rng.randint(15, 120)
                    loan_rows.append((
                        f"RP{d.strftime('%Y%m%d')}-{i:04d}", f"LN{5000 + i:05d}",
                        f"C{1000 + (i % n_kyc):05d}", d, d, d if dpd == 0 else None,
                        round(rng.uniform(2_000_000, 15_000_000), 2),
                        round(rng.uniform(200_000, 1_500_000), 2),
                        round(dpd * 10_000.0, 2), dpd, pcode,
                        "PAID" if dpd == 0 else "OVERDUE", loan_ts,
                    ))

                # DQ-11 Reconciliation Silent Failure: same row count, mismatched amount on D0
                src_amt = round(day_pay_sum, 2)
                tgt_amt = round(src_amt * (0.915 if days_ago == 0 else 1.0), 2)
                diff = round(src_amt - tgt_amt, 2)
                recon_rows.append((
                    f"REC-{d.strftime('%Y%m%d')}", d, "GL-4110", "ALL",
                    n_pay, n_pay, src_amt, tgt_amt, diff,
                    "MISMATCH" if abs(diff) > 1.0 else "MATCHED", base_ts,
                ))

            cur.executemany("INSERT INTO raw.raw_customer_kyc VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", kyc_rows)
            cur.executemany("INSERT INTO raw.raw_account_master VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", acc_rows)
            cur.executemany("INSERT INTO raw.raw_payment_txn VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", pay_rows)
            cur.executemany("INSERT INTO raw.raw_loan_repayment VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", loan_rows)
            cur.executemany("INSERT INTO core.dim_customer_360 VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", dim_rows)
            cur.executemany("INSERT INTO mart.rpt_finance_gl_reconciliation VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", recon_rows)

            # Populate physical fact tables from SQL aggregates
            cur.execute("""
                INSERT INTO core.fct_daily_payment
                SELECT observed_for, province_code, channel, COUNT(*), COUNT(DISTINCT cust_id),
                       SUM(amount), SUM(fee_amt), SUM(amount - fee_amt),
                       SUM(CASE WHEN status='FAILED' THEN 1 ELSE 0 END), COUNT(*), MAX(updated_at)
                FROM raw.raw_payment_txn
                GROUP BY observed_for, province_code, channel
            """)
            cur.execute("""
                INSERT INTO core.fct_credit_risk_daily
                SELECT observed_for, province_code, COUNT(*), SUM(principal_amt),
                       SUM(interest_amt), SUM(penalty_amt), ROUND(AVG(dpd_days)::numeric, 2),
                       SUM(CASE WHEN dpd_days > 90 THEN 1 ELSE 0 END), MAX(updated_at)
                FROM raw.raw_loan_repayment
                GROUP BY observed_for, province_code
            """)

            # Create / rotate least-privilege read-only user dwh_ro
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (ro_user,))
            if cur.fetchone():
                cur.execute(sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(sql.Identifier(ro_user), sql.Literal(ro_pass)))
            else:
                cur.execute(sql.SQL("CREATE ROLE {} WITH LOGIN PASSWORD {}").format(sql.Identifier(ro_user), sql.Literal(ro_pass)))
            cur.execute(f"GRANT CONNECT ON DATABASE {dbname} TO {ro_user}")
            for schema in ("raw", "stg", "core", "mart"):
                cur.execute(f"GRANT USAGE ON SCHEMA {schema} TO {ro_user}")
                cur.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO {ro_user}")
                cur.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {schema} GRANT SELECT ON TABLES TO {ro_user}")

            counts.update({
                "raw.raw_customer_kyc": len(kyc_rows),
                "raw.raw_account_master": len(acc_rows),
                "raw.raw_payment_txn": len(pay_rows),
                "raw.raw_loan_repayment": len(loan_rows),
                "core.dim_customer_360": len(dim_rows),
                "mart.rpt_finance_gl_reconciliation": len(recon_rows),
            })
    return counts


# ---------------------------------------------------------------------------
# MySQL 8.4 Seeder
# ---------------------------------------------------------------------------
def seed_mysql(dates: list[date], rng: random.Random) -> dict[str, int]:
    import pymysql  # type: ignore[import-not-found]

    host = os.environ.get("DEMO_MYSQL_HOST", "127.0.0.1")
    port = int(os.environ.get("DEMO_MYSQL_PORT", "3307"))
    root_pass = os.environ["DEMO_MYSQL_ROOT_PASS"]
    ro_user = _safe_sql_ident(os.environ.get("DEMO_MYSQL_RO_USER", "ecom_ro"))
    ro_pass = os.environ["DEMO_MYSQL_RO_PASS"]
    end_d = dates[-1]
    counts: dict[str, int] = {}

    con = pymysql.connect(host=host, port=port, user="root", password=root_pass, autocommit=True)
    try:
        with con.cursor() as cur:
            cur.execute("CREATE DATABASE IF NOT EXISTS ecom_oltp CHARACTER SET utf8mb4")
            cur.execute("CREATE DATABASE IF NOT EXISTS ecom_mart CHARACTER SET utf8mb4")

            for v in ("ecom_mart.v_order_fulfillment", "ecom_mart.v_customer_ltv"):
                cur.execute(f"DROP VIEW IF EXISTS {v}")
            for t in ("ecom_mart.rpt_daily_gmv", "ecom_oltp.shipments", "ecom_oltp.payments",
                      "ecom_oltp.order_items", "ecom_oltp.orders", "ecom_oltp.customers"):
                cur.execute(f"DROP TABLE IF EXISTS {t}")

            cur.execute("""
                CREATE TABLE ecom_oltp.customers (
                    customer_id VARCHAR(32) NOT NULL,
                    observed_for DATE NOT NULL,
                    customer_name VARCHAR(120) NOT NULL,
                    customer_email VARCHAR(120),
                    customer_phone VARCHAR(32),
                    province_code VARCHAR(16) NOT NULL,
                    tier_code VARCHAR(24) NOT NULL,
                    channel VARCHAR(24) NOT NULL,
                    is_verified BOOLEAN NOT NULL,
                    updated_at DATETIME NOT NULL,
                    INDEX idx_c_obs (observed_for)
                ) ENGINE=InnoDB;
            """)
            cur.execute("""
                CREATE TABLE ecom_oltp.orders (
                    order_id VARCHAR(40) NOT NULL,
                    customer_id VARCHAR(32) NOT NULL,
                    observed_for DATE NOT NULL,
                    channel VARCHAR(24) NOT NULL,
                    province_code VARCHAR(16) NOT NULL,
                    subtotal_amt DECIMAL(18,2) NOT NULL,
                    discount_amt DECIMAL(18,2) NOT NULL,
                    shipping_fee DECIMAL(18,2) NOT NULL,
                    total_amt DECIMAL(18,2) NOT NULL,
                    currency VARCHAR(8) NOT NULL,
                    order_status VARCHAR(24) NOT NULL,
                    updated_at DATETIME NOT NULL,
                    INDEX idx_o_obs (observed_for)
                ) ENGINE=InnoDB;
            """)
            cur.execute("""
                CREATE TABLE ecom_oltp.order_items (
                    item_id VARCHAR(40) NOT NULL,
                    order_id VARCHAR(40) NOT NULL,
                    observed_for DATE NOT NULL,
                    sku VARCHAR(32) NOT NULL,
                    category VARCHAR(48) NOT NULL,
                    qty INT NOT NULL,
                    unit_price DECIMAL(18,2) NOT NULL,
                    line_total DECIMAL(18,2) NOT NULL,
                    updated_at DATETIME NOT NULL,
                    INDEX idx_oi_obs (observed_for)
                ) ENGINE=InnoDB;
            """)
            cur.execute("""
                CREATE TABLE ecom_oltp.payments (
                    payment_id VARCHAR(40) NOT NULL,
                    order_id VARCHAR(40) NOT NULL,
                    observed_for DATE NOT NULL,
                    payment_method VARCHAR(24) NOT NULL,
                    paid_amt DECIMAL(18,2) NOT NULL,
                    payment_status VARCHAR(24) NOT NULL,
                    gateway_ref VARCHAR(40) NOT NULL,
                    updated_at DATETIME NOT NULL,
                    INDEX idx_p_obs (observed_for)
                ) ENGINE=InnoDB;
            """)
            cur.execute("""
                CREATE TABLE ecom_oltp.shipments (
                    shipment_id VARCHAR(40) NOT NULL,
                    order_id VARCHAR(40) NOT NULL,
                    observed_for DATE NOT NULL,
                    carrier VARCHAR(32) NOT NULL,
                    recipient_phone VARCHAR(32),
                    shipped_at DATETIME NOT NULL,
                    delivered_at DATETIME,
                    delivery_status VARCHAR(24) NOT NULL,
                    updated_at DATETIME NOT NULL,
                    INDEX idx_s_obs (observed_for)
                ) ENGINE=InnoDB;
            """)
            cur.execute("""
                CREATE TABLE ecom_mart.rpt_daily_gmv (
                    observed_for DATE NOT NULL,
                    channel VARCHAR(24) NOT NULL,
                    order_count INT NOT NULL,
                    gmv_amount DECIMAL(18,2) NOT NULL,
                    paid_amount DECIMAL(18,2) NOT NULL,
                    diff_amount DECIMAL(18,2) NOT NULL,
                    shipping_fee_total DECIMAL(18,2) NOT NULL,
                    updated_at DATETIME NOT NULL,
                    INDEX idx_gmv_obs (observed_for)
                ) ENGINE=InnoDB;
            """)
            for tdef in spec.MYSQL_TABLES:
                if tdef["tableType"] == "View":
                    cur.execute(f"CREATE VIEW {tdef['schema']}.{tdef['name']} AS {tdef['viewDefinition']}")

            cust_rows, ord_rows, item_rows, pay_rows, ship_rows, gmv_rows = [], [], [], [], [], []
            for idx, d in enumerate(dates):
                days_ago = (end_d - d).days
                sf = _season_factor(d, idx, len(dates))
                ts = datetime(d.year, d.month, d.day, 5, 0, 0)
                email_null_p = 0.16 if days_ago == 0 else 0.01

                n_cust = max(25, int(40 * sf))
                for i in range(n_cust):
                    cid = f"EC{1000 + i:05d}"
                    email = None if rng.random() < email_null_p else f"{cid.lower()}@ecom.local"
                    cust_rows.append((
                        cid, d, f"Khách TMĐT {cid}", email, _valid_phone(rng),
                        PROVINCES[i % len(PROVINCES)][0], rng.choice(["SILVER", "GOLD", "PLATINUM"]),
                        rng.choice(ECOM_CHANNELS), bool(email), ts,
                    ))

                n_ord = max(60, int(180 * sf))
                ch_stats: dict[str, list[float]] = {}
                for i in range(n_ord):
                    oid = f"ORD{d.strftime('%Y%m%d')}-{i:05d}"
                    # DQ-04 duplicate ~10% order_id on D0
                    if days_ago == 0 and i > 5 and i % 10 == 0:
                        oid = f"ORD{d.strftime('%Y%m%d')}-{i - 1:05d}"
                    ch = rng.choice(ECOM_CHANNELS)
                    # Missing APP_IOS channel on D0
                    if days_ago == 0 and ch == "APP_IOS":
                        ch = "WEB"
                    sub = round(rng.uniform(150_000, 4_500_000), 2)
                    disc = round(sub * rng.uniform(0.0, 0.12), 2)
                    ship_fee = round(rng.choice([15_000, 25_000, 35_000]), 2)
                    if days_ago == 0 and i % 20 == 0:
                        ship_fee = -25_000.0
                    tot = round(sub - disc + ship_fee, 2)
                    ord_rows.append((
                        oid, f"EC{1000 + (i % n_cust):05d}", d, ch,
                        PROVINCES[i % len(PROVINCES)][0], sub, disc, ship_fee, tot, "VND",
                        "COMPLETED", ts,
                    ))
                    item_rows.append((
                        f"IT{d.strftime('%Y%m%d')}-{i:05d}", oid, d,
                        f"SKU-{100 + (i % 50)}", rng.choice(["ELECTRONICS", "FASHION", "HOME", "GROCERY"]),
                        rng.randint(1, 3), sub, sub, ts,
                    ))
                    paid = round(tot * (0.88 if days_ago == 0 and i % 5 == 0 else 1.0), 2)
                    pay_rows.append((
                        f"PM{d.strftime('%Y%m%d')}-{i:05d}", oid, d,
                        rng.choice(["CARD", "EWALLET", "COD", "BANK_QR"]), paid, "PAID",
                        f"GW-{rng.randint(100000, 999999)}", ts,
                    ))
                    shipped_at = ts - timedelta(hours=rng.randint(6, 20))
                    # DQ-06 date order violation: delivered_at < shipped_at on D-1 and D0
                    if days_ago <= 1 and i % 16 == 0:
                        delivered_at = shipped_at - timedelta(hours=5)
                    else:
                        delivered_at = shipped_at + timedelta(hours=rng.randint(4, 36))
                    ship_rows.append((
                        f"SH{d.strftime('%Y%m%d')}-{i:05d}", oid, d,
                        rng.choice(CARRIERS), _valid_phone(rng), shipped_at, delivered_at, "DELIVERED", ts,
                    ))
                    st = ch_stats.setdefault(ch, [0, 0.0, 0.0, 0.0])
                    st[0] += 1
                    st[1] += tot
                    st[2] += paid
                    st[3] += ship_fee

                for ch, st in ch_stats.items():
                    gmv_rows.append((d, ch, int(st[0]), round(st[1], 2), round(st[2], 2), round(st[1] - st[2], 2), round(st[3], 2), ts))

            cur.executemany("INSERT INTO ecom_oltp.customers VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", cust_rows)
            cur.executemany("INSERT INTO ecom_oltp.orders VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", ord_rows)
            cur.executemany("INSERT INTO ecom_oltp.order_items VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)", item_rows)
            cur.executemany("INSERT INTO ecom_oltp.payments VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", pay_rows)
            cur.executemany("INSERT INTO ecom_oltp.shipments VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)", ship_rows)
            cur.executemany("INSERT INTO ecom_mart.rpt_daily_gmv VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", gmv_rows)

            cur.execute(f"CREATE USER IF NOT EXISTS '{ro_user}'@'%%' IDENTIFIED BY %s", (ro_pass,))
            cur.execute(f"ALTER USER '{ro_user}'@'%%' IDENTIFIED BY %s", (ro_pass,))
            cur.execute(f"GRANT SELECT ON ecom_oltp.* TO '{ro_user}'@'%'")
            cur.execute(f"GRANT SELECT ON ecom_mart.* TO '{ro_user}'@'%'")
            cur.execute("FLUSH PRIVILEGES")

            counts = {
                "ecom_oltp.customers": len(cust_rows),
                "ecom_oltp.orders": len(ord_rows),
                "ecom_oltp.order_items": len(item_rows),
                "ecom_oltp.payments": len(pay_rows),
                "ecom_oltp.shipments": len(ship_rows),
                "ecom_mart.rpt_daily_gmv": len(gmv_rows),
            }
    finally:
        con.close()
    return counts


# ---------------------------------------------------------------------------
# ClickHouse 24.8 Seeder
# ---------------------------------------------------------------------------
def seed_clickhouse(dates: list[date], rng: random.Random) -> dict[str, int]:
    import clickhouse_connect  # type: ignore[import-not-found]

    host = os.environ.get("DEMO_CH_HOST", "127.0.0.1")
    port = int(os.environ.get("DEMO_CH_PORT", "8123"))
    dbname = os.environ.get("DEMO_CH_DB", "analytics_olap")
    admin_user = os.environ.get("DEMO_CH_ADMIN_USER", "ch_admin")
    admin_pass = os.environ["DEMO_CH_ADMIN_PASS"]
    ro_user = _safe_sql_ident(os.environ.get("DEMO_CH_RO_USER", "ch_ro"))
    ro_pass = os.environ["DEMO_CH_RO_PASS"].replace("'", "''")
    end_d = dates[-1]

    client = clickhouse_connect.get_client(host=host, port=port, username=admin_user, password=admin_pass)
    try:
        client.command(f"CREATE DATABASE IF NOT EXISTS {dbname}")
        for name in ("v_otp_sla_daily", "rpt_digital_conversion", "agg_channel_funnel_daily",
                     "raw_sms_otp_delivery", "raw_api_gateway_logs", "raw_app_events"):
            client.command(f"DROP TABLE IF EXISTS {dbname}.{name}")

        client.command(f"""
            CREATE TABLE {dbname}.raw_app_events (
                event_id String,
                observed_for Date,
                event_ts DateTime,
                user_id Nullable(String),
                platform String,
                event_name String,
                session_id String,
                province_code String,
                latency_ms Int32,
                updated_at DateTime
            ) ENGINE = MergeTree() ORDER BY (observed_for, platform, event_id)
        """)
        client.command(f"""
            CREATE TABLE {dbname}.raw_api_gateway_logs (
                request_id String,
                observed_for Date,
                event_ts DateTime,
                service_name String,
                endpoint String,
                http_status Int32,
                latency_ms Int32,
                client_platform String,
                error_code String,
                updated_at DateTime
            ) ENGINE = MergeTree() ORDER BY (observed_for, service_name, request_id)
        """)
        client.command(f"""
            CREATE TABLE {dbname}.raw_sms_otp_delivery (
                otp_id String,
                observed_for Date,
                sent_ts DateTime,
                recipient_phone String,
                telco String,
                delivery_status String,
                otp_delivery_ms Int32,
                channel String,
                updated_at DateTime
            ) ENGINE = MergeTree() ORDER BY (observed_for, telco, otp_id)
        """)
        client.command(f"""
            CREATE TABLE {dbname}.agg_channel_funnel_daily (
                observed_for Date,
                platform String,
                views Int32,
                clicks Int32,
                checkouts Int32,
                avg_latency_ms Float64,
                updated_at DateTime
            ) ENGINE = MergeTree() ORDER BY (observed_for, platform)
        """)
        client.command(f"""
            CREATE TABLE {dbname}.rpt_digital_conversion (
                observed_for Date,
                platform String,
                funnel_checkouts Int32,
                otp_success_rate Float64,
                api_error_rate Float64,
                updated_at DateTime
            ) ENGINE = MergeTree() ORDER BY (observed_for, platform)
        """)
        client.command(f"""
            CREATE VIEW {dbname}.v_otp_sla_daily AS
            SELECT observed_for, telco, toInt32(count()) AS total_otp,
                   toInt32(countIf(delivery_status = 'DELIVERED')) AS delivered_otp,
                   avg(otp_delivery_ms) AS avg_delivery_ms
            FROM {dbname}.raw_sms_otp_delivery
            GROUP BY observed_for, telco
        """)

        ev_rows, api_rows, otp_rows, funnel_rows, conv_rows = [], [], [], [], []
        for idx, d in enumerate(dates):
            days_ago = (end_d - d).days
            sf = _season_factor(d, idx, len(dates))
            ts = datetime(d.year, d.month, d.day, 5, 10, 0)
            otp_ts = ts + timedelta(hours=4 if days_ago == 0 else 0)
            uid_null_p = 0.005 if days_ago >= 7 else (0.005 + (7 - days_ago) * 0.012)

            p_counts: dict[str, list[float]] = {p: [0, 0, 0, 0.0, 0] for p in PLATFORMS}
            n_ev = max(120, int(300 * sf))
            for i in range(n_ev):
                plat = rng.choice(PLATFORMS)
                # -60% iOS event drop on D0
                if days_ago == 0 and plat == "IOS" and rng.random() < 0.60:
                    continue
                ev_name = rng.choice(["VIEW", "VIEW", "CLICK", "CHECKOUT"])
                uid = None if rng.random() < uid_null_p else f"U{10000 + (i % 500)}"
                lat = rng.randint(40, 260) if days_ago > 1 else rng.randint(150, 950)
                ev_rows.append((
                    f"EV{d.strftime('%Y%m%d')}-{i:05d}", d, ts - timedelta(minutes=rng.randint(1, 500)),
                    uid, plat, ev_name, f"S{rng.randint(1000, 9999)}",
                    PROVINCES[i % len(PROVINCES)][0], lat, ts,
                ))
                ps = p_counts[plat]
                if ev_name == "VIEW":
                    ps[0] += 1
                elif ev_name == "CLICK":
                    ps[1] += 1
                else:
                    ps[2] += 1
                ps[3] += lat
                ps[4] += 1

            n_api = max(80, int(180 * sf))
            err_5xx = 0
            for i in range(n_api):
                is_err = rng.random() < (0.18 if days_ago == 0 else 0.008)
                code = 502 if is_err else 200
                if is_err:
                    err_5xx += 1
                lat = rng.randint(600, 2400) if days_ago == 0 else rng.randint(35, 220)
                api_rows.append((
                    f"RQ{d.strftime('%Y%m%d')}-{i:05d}", d, ts - timedelta(minutes=rng.randint(1, 400)),
                    rng.choice(["payments-api", "kyc-api", "otp-api"]),
                    rng.choice(["/v1/transfer", "/v1/kyc", "/v1/otp/send"]),
                    code, lat, rng.choice(PLATFORMS), "UPSTREAM_5XX" if is_err else "", ts,
                ))

            n_otp = max(50, int(120 * sf))
            otp_ok = 0
            for i in range(n_otp):
                st = "FAILED" if rng.random() < (0.14 if days_ago == 0 else 0.015) else "DELIVERED"
                if st == "DELIVERED":
                    otp_ok += 1
                dms = rng.randint(800, 4500)
                if days_ago == 0 and i % 14 == 0:
                    dms = -120
                otp_rows.append((
                    f"OTP{d.strftime('%Y%m%d')}-{i:05d}", d, otp_ts - timedelta(minutes=rng.randint(1, 300)),
                    _valid_phone(rng), rng.choice(TELCOS), st, dms, rng.choice(OTP_CHANNELS), otp_ts,
                ))

            api_err_rate = round(err_5xx / max(1, n_api), 4)
            otp_ok_rate = round(otp_ok / max(1, n_otp), 4)
            for plat, ps in p_counts.items():
                avg_l = round(ps[3] / max(1, ps[4]), 2)
                funnel_rows.append((d, plat, int(ps[0]), int(ps[1]), int(ps[2]), avg_l, ts))
                conv_rows.append((d, plat, int(ps[2]), otp_ok_rate, api_err_rate, ts))

        client.insert(f"{dbname}.raw_app_events", ev_rows,
                      column_names=["event_id", "observed_for", "event_ts", "user_id", "platform", "event_name", "session_id", "province_code", "latency_ms", "updated_at"])
        client.insert(f"{dbname}.raw_api_gateway_logs", api_rows,
                      column_names=["request_id", "observed_for", "event_ts", "service_name", "endpoint", "http_status", "latency_ms", "client_platform", "error_code", "updated_at"])
        client.insert(f"{dbname}.raw_sms_otp_delivery", otp_rows,
                      column_names=["otp_id", "observed_for", "sent_ts", "recipient_phone", "telco", "delivery_status", "otp_delivery_ms", "channel", "updated_at"])
        client.insert(f"{dbname}.agg_channel_funnel_daily", funnel_rows,
                      column_names=["observed_for", "platform", "views", "clicks", "checkouts", "avg_latency_ms", "updated_at"])
        client.insert(f"{dbname}.rpt_digital_conversion", conv_rows,
                      column_names=["observed_for", "platform", "funnel_checkouts", "otp_success_rate", "api_error_rate", "updated_at"])

        # Least-privilege read-only user ch_ro via RBAC SELECT-only grants
        # (no user-level SETTINGS readonly lock so EW's clickhouse_connect can send readonly=1).
        client.command(f"DROP USER IF EXISTS {ro_user}")
        client.command(f"CREATE USER {ro_user} IDENTIFIED WITH sha256_password BY '{ro_pass}'")
        client.command(f"GRANT SELECT ON {dbname}.* TO {ro_user}")
        client.command(f"GRANT SELECT ON system.tables TO {ro_user}")
        client.command(f"GRANT SELECT ON system.columns TO {ro_user}")

        return {
            f"{dbname}.raw_app_events": len(ev_rows),
            f"{dbname}.raw_api_gateway_logs": len(api_rows),
            f"{dbname}.raw_sms_otp_delivery": len(otp_rows),
            f"{dbname}.agg_channel_funnel_daily": len(funnel_rows),
            f"{dbname}.rpt_digital_conversion": len(conv_rows),
        }
    finally:
        client.close()


# ---------------------------------------------------------------------------
# MinIO S3 Data Lake Seeder
# ---------------------------------------------------------------------------
def seed_minio(dates: list[date], rng: random.Random) -> dict[str, int]:
    import boto3  # type: ignore[import-not-found]
    from botocore.client import Config  # type: ignore[import-not-found]

    endpoint = os.environ.get("DEMO_MINIO_ENDPOINT", "http://127.0.0.1:9002")
    user = os.environ["DEMO_MINIO_USER"]
    password = os.environ["DEMO_MINIO_PASS"]
    end_d = dates[-1]

    s3 = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=user,
        aws_secret_access_key=password,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        region_name="us-east-1",
    )
    existing = {b["Name"] for b in s3.list_buckets().get("Buckets", [])}
    counts: dict[str, int] = {}

    for cont in spec.MINIO_CONTAINERS:
        bucket = cont["name"]
        if bucket not in existing:
            s3.create_bucket(Bucket=bucket)
        uploaded = 0
        for d in dates:
            days_ago = (end_d - d).days
            for prefix in cont["prefixes"]:
                # Intentional DQ-03 missing partition on D0 for datalake-raw/banking
                if bucket == "datalake-raw" and prefix == "banking" and days_ago == 0:
                    continue
                buf = io.StringIO()
                w = csv.writer(buf)
                w.writerow(["record_id", "observed_for", "domain_source", "amount", "province_code", "status"])
                n_rows = 25
                for i in range(n_rows):
                    # Intentional malformed row in D-1 raw/banking
                    if bucket == "datalake-raw" and prefix == "banking" and days_ago == 1 and i in (3, 7):
                        w.writerow([f"BAD-{i}", d.isoformat(), prefix, "NOT_A_NUMBER", "99", "CORRUPT"])
                    else:
                        w.writerow([f"{prefix[:3].upper()}-{d.strftime('%Y%m%d')}-{i:03d}", d.isoformat(), prefix, round(rng.uniform(100_000, 5_000_000), 2), PROVINCES[i % len(PROVINCES)][0], "OK"])
                payload = buf.getvalue().encode("utf-8")
                s3.put_object(Bucket=bucket, Key=f"{prefix}/dt={d.isoformat()}/part-000.csv", Body=payload, ContentType="text/csv")
                manifest = json.dumps({
                    "bucket": bucket, "prefix": prefix, "observed_for": d.isoformat(),
                    "row_count": n_rows, "sha256": hashlib.sha256(payload).hexdigest(),
                }).encode("utf-8")
                s3.put_object(Bucket=bucket, Key=f"{prefix}/dt={d.isoformat()}/manifest.json", Body=manifest, ContentType="application/json")
                uploaded += 2
        counts[f"s3://{bucket}"] = uploaded
    return counts


# ---------------------------------------------------------------------------
# SQLite Finance Lake Seeder
# ---------------------------------------------------------------------------
def seed_sqlite(dates: list[date], rng: random.Random, sqlite_dir: Path | None = None) -> dict[str, int]:
    out_dir = sqlite_dir or Path(os.environ.get("DEMO_SQLITE_DIR", str(HERE / "sqlite_out")))
    out_dir.mkdir(parents=True, exist_ok=True)
    db_path = out_dir / spec.SQLITE_FILENAME
    end_d = dates[-1]

    with closing(sqlite3.connect(str(db_path))) as con:
        cur = con.cursor()
        for tbl in ("gl_daily_settlement", "nostro_recon_daily", "fee_revenue_audit", "treasury_fx_rates"):
            cur.execute(f"DROP TABLE IF EXISTS {tbl}")
        cur.executescript("""
            CREATE TABLE gl_daily_settlement (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                observed_for TEXT NOT NULL,
                ledger_code TEXT NOT NULL,
                currency TEXT NOT NULL,
                settled_amount REAL NOT NULL,
                tx_count INTEGER NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE nostro_recon_daily (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                observed_for TEXT NOT NULL,
                bank_code TEXT NOT NULL,
                source_amount REAL NOT NULL,
                target_amount REAL NOT NULL,
                diff_amount REAL NOT NULL,
                recon_status TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE fee_revenue_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                observed_for TEXT NOT NULL,
                fee_type TEXT NOT NULL,
                fee_amount REAL NOT NULL,
                waived_amount REAL NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE treasury_fx_rates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                observed_for TEXT NOT NULL,
                pair TEXT NOT NULL,
                mid_rate REAL NOT NULL,
                buy_rate REAL NOT NULL,
                sell_rate REAL NOT NULL,
                updated_at TEXT NOT NULL
            );
        """)
        gl_rows, nostro_rows, fee_rows, fx_rows = [], [], [], []
        for idx, d in enumerate(dates):
            days_ago = (end_d - d).days
            sf = _season_factor(d, idx, len(dates))
            ds = d.isoformat()
            ts = f"{ds}T05:30:00+07:00"
            src_total = round(1_250_000_000.0 * sf * rng.uniform(0.95, 1.05), 2)
            # Intentional reconciliation mismatch on D0
            settled = round(src_total * (0.91 if days_ago == 0 else 1.0), 2)
            gl_rows.append((ds, "GL-1010", "VND", settled, int(850 * sf), ts))
            diff = round(src_total - settled, 2)
            nostro_rows.append((ds, "VCB-NOSTRO", src_total, settled, diff, "MISMATCH" if abs(diff) > 1.0 else "MATCHED", ts))
            for ftype in ("TRANSFER_FEE", "CARD_ANNUAL", "FX_SPREAD"):
                fee_rows.append((ds, ftype, round(rng.uniform(25_000_000, 95_000_000) * sf, 2), round(rng.uniform(0, 2_000_000), 2), ts))
            # Intentional FX outlier on D0 (31,500 vs normal ~25,350)
            usd = 31500.0 if days_ago == 0 else round(25350.0 + rng.uniform(-120, 120), 2)
            fx_rows.append((ds, "USD/VND", usd, round(usd - 80, 2), round(usd + 80, 2), ts))

        cur.executemany("INSERT INTO gl_daily_settlement(observed_for,ledger_code,currency,settled_amount,tx_count,updated_at) VALUES (?,?,?,?,?,?)", gl_rows)
        cur.executemany("INSERT INTO nostro_recon_daily(observed_for,bank_code,source_amount,target_amount,diff_amount,recon_status,updated_at) VALUES (?,?,?,?,?,?,?)", nostro_rows)
        cur.executemany("INSERT INTO fee_revenue_audit(observed_for,fee_type,fee_amount,waived_amount,updated_at) VALUES (?,?,?,?,?)", fee_rows)
        cur.executemany("INSERT INTO treasury_fx_rates(observed_for,pair,mid_rate,buy_rate,sell_rate,updated_at) VALUES (?,?,?,?,?,?)", fx_rows)
        con.commit()
    os.chmod(str(db_path), 0o644)

    return {
        "gl_daily_settlement": len(gl_rows),
        "nostro_recon_daily": len(nostro_rows),
        "fee_revenue_audit": len(fee_rows),
        "treasury_fx_rates": len(fx_rows),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed 90 days of multi-storage DQ demo data")
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--end-date", default="", help="YYYY-MM-DD (defaults to today in Asia/Ho_Chi_Minh)")
    parser.add_argument("--seed", type=int, default=20261229)
    parser.add_argument("--only", default="pg,mysql,clickhouse,minio,sqlite")
    parser.add_argument("--sqlite-dir", default="")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    end_d = date.fromisoformat(args.end_date) if args.end_date else datetime.now(TZ_VN).date()
    dates = _date_series(end_d, max(1, int(args.days)))
    targets = {x.strip().lower() for x in args.only.split(",") if x.strip()}
    rng = random.Random(args.seed)

    if args.dry_run:
        plan = {
            "dry_run": True,
            "days": len(dates),
            "start_date": dates[0].isoformat(),
            "end_date": dates[-1].isoformat(),
            "targets": sorted(targets),
            "seed": args.seed,
            "pg_tables": len(spec.POSTGRES_TABLES),
            "mysql_tables": len(spec.MYSQL_TABLES),
            "clickhouse_tables": len(spec.CLICKHOUSE_TABLES),
            "minio_containers": len(spec.MINIO_CONTAINERS),
            "sqlite_tables": len(spec.SQLITE_TABLES),
            "anomalies_planned": len(spec.DQ_ANOMALY_CATALOG),
        }
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0

    summary: dict[str, Any] = {
        "start_date": dates[0].isoformat(),
        "end_date": dates[-1].isoformat(),
        "days": len(dates),
        "results": {},
    }
    if "pg" in targets or "postgres" in targets:
        summary["results"]["postgresql"] = seed_postgres(dates, rng)
    if "mysql" in targets:
        summary["results"]["mysql"] = seed_mysql(dates, rng)
    if "clickhouse" in targets or "ch" in targets:
        summary["results"]["clickhouse"] = seed_clickhouse(dates, rng)
    if "minio" in targets or "s3" in targets:
        summary["results"]["minio"] = seed_minio(dates, rng)
    if "sqlite" in targets:
        sdir = Path(args.sqlite_dir) if args.sqlite_dir else None
        summary["results"]["sqlite"] = seed_sqlite(dates, rng, sqlite_dir=sdir)

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
