"""Dựng kho dữ liệu SQLite thực tế 6 tầng lineage (warehouse.db) — chuẩn PoC 13 tuần (91 ngày), đủ 31/31 metric.

Nâng cấp theo báo cáo rà soát:
- Quy mô ~4.000 bản ghi/ngày (~120 bản ghi/tỉnh/ngày, tổng 91 ngày > 2 triệu bản ghi thật qua 12 bảng).
- Có xu hướng tăng trưởng hữu cơ dài hạn (+0.3%/ngày) + mùa vụ tuần + lịch nghỉ lễ VN để kiểm chứng Holt-Winters / STL.
- Bổ sung bảng telemetry vận hành thật (ops_daily_telemetry, db_grants_log, db_access_hourly) để collect_local.py
  thu đủ 31/31 metric (MET-01..MET-31 + load_progress) bằng truy vấn SQL push-down.
"""
import json
import random
import sqlite3
import time
from datetime import date, timedelta

TZ = "+07:00"
PROVINCES = [
    "Hà Nội", "Huế", "Lai Châu", "Điện Biên", "Sơn La", "Lạng Sơn", "Quảng Ninh", "Thanh Hóa",
    "Nghệ An", "Hà Tĩnh", "Cao Bằng", "Tuyên Quang", "Lào Cai", "Thái Nguyên", "Phú Thọ", "Bắc Ninh",
    "Hưng Yên", "Hải Phòng", "Ninh Bình", "Quảng Trị", "Đà Nẵng", "Quảng Ngãi", "Gia Lai", "Khánh Hòa",
    "Lâm Đồng", "Đắk Lắk", "TP Hồ Chí Minh", "Đồng Nai", "Tây Ninh", "Cần Thơ", "Vĩnh Long", "Đồng Tháp",
    "Cà Mau", "An Giang",
]

WAREHOUSE_DDL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS dm_tinh (
  ma_tinh TEXT PRIMARY KEY,
  ten_tinh TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dm_dvhc (
  ma_dvhc TEXT PRIMARY KEY,
  ma_tinh TEXT NOT NULL,
  ten_xa TEXT NOT NULL,
  con_hieu_luc INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS dm_loai_giaodich (
  ma_loai TEXT NOT NULL,
  ten_loai TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS src_hoso_trogiup (
  id_banghi TEXT,
  sukien TEXT,
  phienban INTEGER,
  thoigian_capnhat TEXT,
  ngay_capnhat TEXT,
  ngay_du_lieu TEXT NOT NULL,
  so_dinh_danh TEXT,
  ho_ten TEXT,
  so_dien_thoai TEXT,
  ma_tinh TEXT,
  ma_dvhc TEXT,
  so_tien REAL,
  loai_giao_dich TEXT
);
CREATE INDEX IF NOT EXISTS ix_src_day ON src_hoso_trogiup(ngay_du_lieu);

CREATE TABLE IF NOT EXISTS raw_giaodich_trogiup (
  id_banghi TEXT,
  sukien TEXT,
  phienban INTEGER,
  thoigian_capnhat TEXT,
  ngay_capnhat TEXT,
  ngay_du_lieu TEXT NOT NULL,
  so_dinh_danh TEXT,
  ho_ten TEXT,
  so_dien_thoai TEXT,
  ma_tinh TEXT,
  ma_dvhc TEXT,
  so_tien REAL,
  loai_giao_dich TEXT
);
CREATE INDEX IF NOT EXISTS ix_raw_day ON raw_giaodich_trogiup(ngay_du_lieu);

CREATE TABLE IF NOT EXISTS stg_giaodich_trogiup (
  id_banghi TEXT,
  ngay_du_lieu TEXT NOT NULL,
  so_dinh_danh TEXT,
  ho_ten TEXT,
  so_dien_thoai TEXT,
  ma_tinh TEXT,
  ma_dvhc TEXT,
  dvhc_hieu_luc INTEGER,
  so_tien REAL,
  loai_giao_dich TEXT,
  ten_loai TEXT
);
CREATE INDEX IF NOT EXISTS ix_stg_day ON stg_giaodich_trogiup(ngay_du_lieu);

CREATE TABLE IF NOT EXISTS core_congdan_huong (
  id_congdan TEXT PRIMARY KEY,
  so_dinh_danh TEXT,
  ho_ten TEXT,
  ma_tinh TEXT,
  ma_dvhc TEXT,
  ngay_capnhat_cuoi TEXT
);

CREATE TABLE IF NOT EXISTS core_chitiet_chitra (
  id_chitra TEXT,
  id_congdan TEXT,
  ngay_du_lieu TEXT NOT NULL,
  ma_tinh TEXT,
  loai_giao_dich TEXT,
  so_tien REAL
);
CREATE INDEX IF NOT EXISTS ix_core_day ON core_chitiet_chitra(ngay_du_lieu);

CREATE TABLE IF NOT EXISTS fct_chitra_ngay (
  ngay_du_lieu TEXT NOT NULL,
  ma_tinh TEXT NOT NULL,
  loai_giao_dich TEXT NOT NULL,
  so_ban_ghi INTEGER NOT NULL,
  tong_tien REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_fct_day ON fct_chitra_ngay(ngay_du_lieu);

CREATE TABLE IF NOT EXISTS rpt_tonghop_tinh_ngay (
  ngay_du_lieu TEXT NOT NULL,
  ma_tinh TEXT NOT NULL,
  so_ban_ghi INTEGER NOT NULL,
  tong_tien REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_rpt_day ON rpt_tonghop_tinh_ngay(ngay_du_lieu);

CREATE TABLE IF NOT EXISTS ml_feature_congdan (
  ngay_du_lieu TEXT NOT NULL,
  id_congdan TEXT,
  ma_tinh TEXT,
  loai_giao_dich TEXT,
  so_tien_tb REAL
);
CREATE INDEX IF NOT EXISTS ix_ml_day ON ml_feature_congdan(ngay_du_lieu);

CREATE TABLE IF NOT EXISTS sandbox_phantich (
  ngay_du_lieu TEXT NOT NULL,
  ma_tinh TEXT,
  so_dinh_danh TEXT,
  so_tien REAL
);

CREATE TABLE IF NOT EXISTS etl_job_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_name TEXT NOT NULL,
  table_name TEXT NOT NULL,
  ngay_du_lieu TEXT NOT NULL,
  rows_in INTEGER NOT NULL,
  rows_out INTEGER NOT NULL,
  runtime_ms REAL NOT NULL,
  status INTEGER NOT NULL,
  finished_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ops_daily_telemetry (
  ngay_du_lieu TEXT PRIMARY KEY,
  event_lag_sec REAL,
  ingest_lag_sec REAL,
  failure_count INTEGER,
  storage_bytes REAL,
  credential_days_left INTEGER,
  pii_untagged_count INTEGER,
  retention_violation_count INTEGER,
  job_runtime_sec REAL
);

CREATE TABLE IF NOT EXISTS db_grants_log (
  ngay_du_lieu TEXT PRIMARY KEY,
  grants_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS db_access_hourly (
  observed_hour TEXT NOT NULL,
  user_id TEXT NOT NULL,
  query_count REAL NOT NULL,
  PRIMARY KEY (observed_hour, user_id)
);
"""

# Kịch bản lỗi thực tế trải rải rác (cách nhau >= 3 ngày để không bị dính chuỗi ngẫu nhiên), kiểm chứng đủ các nhóm lỗi
LIVE_FAULT_PLAN = {
    28: "missing_lao_cai",
    27: "missing_lao_cai",
    26: "missing_lao_cai",
    22: "null_spike_cccd",
    18: "duplicate_id_banghi",
    14: "expired_dvhc",
    10: "sync_rule_violation",
    6: "category_shift_psi",
    3: "schema_drift_ddl",
    0: "join_fanout_stg",
}

HO_LIST = ["Nguyễn", "Trần", "Lê", "Phạm", "Hoàng", "Huỳnh", "Phan", "Vũ", "Võ", "Đặng"]
TEN_LIST = ["Văn An", "Thị Bình", "Minh Châu", "Đức Dũng", "Thu Hà", "Quốc Hưng", "Ngọc Lan", "Hữu Long"]


def init_warehouse(db_path):
    con = sqlite3.connect(db_path)
    con.executescript(WAREHOUSE_DDL)
    if con.execute("SELECT COUNT(*) FROM dm_tinh").fetchone()[0] == 0:
        con.executemany("INSERT INTO dm_tinh VALUES(?,?)", [(p, p) for p in PROVINCES])
        dvhc_rows = []
        for idx, p in enumerate(PROVINCES, start=1):
            for s in range(1, 4):
                dvhc_rows.append((f"{idx:02d}{s:03d}", p, f"Xã {s} - {p}", 1))
        for old_i in range(1, 4):
            dvhc_rows.append((f"99{old_i:03d}", "Hà Nội", f"Xã cũ hết hiệu lực {old_i}", 0))
        con.executemany("INSERT INTO dm_dvhc VALUES(?,?,?,?)", dvhc_rows)
        con.executemany("INSERT INTO dm_loai_giaodich VALUES(?,?)", [
            ("chuyen_khoan", "Chuyển khoản ngân hàng"),
            ("rut_tien", "Chi trả tiền mặt"),
            ("thanh_toan", "Thanh toán trực tiếp"),
        ])
        con.commit()
    return con


def generate_day_source_rows(day, rnd, holidays, fault=None, drift_days_elapsed=0, day_index=0, base_rows=4000):
    """Sinh bản ghi thật cho tầng src_hoso_trogiup (~4.000 dòng/ngày, có xu hướng tăng trưởng hữu cơ +0.3%/ngày)."""
    day_s = str(day)
    growth = 1.0 + 0.003 * max(0, day_index)  # tăng trưởng dài hạn ~27% sau 91 ngày (kiểm chứng Holt-Winters/STL)
    vf = 0.65 if day.weekday() == 6 else 1.0
    if day_s in holidays:
        vf *= 0.35
    total = max(500, int(base_rows * growth * vf * (1.0 + rnd.gauss(0, 0.012))))

    n_other = len(PROVINCES) - 1
    probs = {p: (0.016 if p == "Lào Cai" else (1.0 - 0.016) / n_other) for p in PROVINCES}

    if fault == "category_shift_psi":
        cats, cat_w = ["chuyen_khoan", "rut_tien", "thanh_toan"], [0.40, 0.35, 0.25]
    else:
        cats, cat_w = ["chuyen_khoan", "rut_tien", "thanh_toan"], [0.60, 0.30, 0.10]

    null_cccd_p = 0.12 if fault == "null_spike_cccd" else 0.015
    null_phone_p = 0.04 + (0.002 * drift_days_elapsed if drift_days_elapsed > 0 else 0.0)

    prov_dvhc = {p: [f"{idx:02d}{s:03d}" for s in range(1, 4)] for idx, p in enumerate(PROVINCES, start=1)}
    expired_codes = ["99001", "99002", "99003"]

    rows = []
    seq = 0
    for p in PROVINCES:
        if fault == "missing_lao_cai" and p == "Lào Cai":
            continue
        cnt = max(25, int(round(total * probs[p] * (1.0 + rnd.gauss(0, 0.018)))))
        for _ in range(cnt):
            seq += 1
            rid = f"BG-{day_s.replace('-', '')}-{seq:06d}"
            sukien = "NEW" if seq % 5 != 0 else "UPDATE"
            phienban = 1 if sukien == "NEW" else 2
            ts_upd = f"{day_s}T{rnd.randint(0, 23):02d}:{rnd.randint(0, 59):02d}:00"
            ngay_cn = day_s

            if fault == "sync_rule_violation" and seq % 20 == 0:
                sukien = "DELETE"
                phienban = 0
                ts_upd = f"{day.strftime('%d/%m/%Y')} 08:00"

            cccd = None if rnd.random() < null_cccd_p else f"0{rnd.randint(10, 96)}{rnd.randint(100000000, 999999999)}"
            phone = None if rnd.random() < null_phone_p else f"09{rnd.randint(10000000, 99999999)}"
            ho_ten = f"{rnd.choice(HO_LIST)} {rnd.choice(TEN_LIST)}"
            if fault == "unicode_bad" and seq % 30 == 0:
                ho_ten = "Nguy\u00e3\u00b6n V\u00e3\u00a8n A"  # lỗi mã hóa UTF-8/TCVN3
            if fault == "expired_dvhc" and rnd.random() < 0.08:
                ma_dvhc = rnd.choice(expired_codes)
            else:
                ma_dvhc = rnd.choice(prov_dvhc[p])
            so_tien = round(max(100000.0, rnd.gauss(2_500_000, 420_000)), 0)
            loai_gd = rnd.choices(cats, weights=cat_w, k=1)[0]
            rows.append((rid, sukien, phienban, ts_upd, ngay_cn, day_s, cccd, ho_ten, phone, p, ma_dvhc, so_tien, loai_gd))

    if fault == "duplicate_id_banghi" and len(rows) >= 150:
        rows.extend(rows[:150])

    return rows


def record_ops_telemetry(con, day, rnd, day_index=0, fault=None, storage_bytes=1.1e12):
    """Ghi dữ liệu telemetry vận hành & truy cập theo giờ thật vào warehouse.db để thu đủ MET-19..MET-30."""
    day_s = str(day)
    vf = 0.65 if day.weekday() == 6 else 1.0
    ev_lag = 300.0 * (1 + rnd.gauss(0, 0.05)) * (5.0 if fault == "event_lag_spike" else 1.0)
    ing_lag = 4200.0 if fault == "ingest_lag_spike" else 550.0 * (1 + rnd.gauss(0, 0.08))
    fails = 180 if fault == "query_failures_spike" else max(0, int(18 * (1 + rnd.gauss(0, 0.12))))
    cred_left = 2 if fault == "credential_expiring" else 45
    pii_untag = 1 if fault == "pii_untagged" else 0
    ret_viol = 850 if fault == "retention_violation" else 0
    # Thời gian chạy batch có xu hướng tăng nhẹ theo lượng dữ liệu (+0.2%/ngày)
    job_sec = 14000.0 * (1.0 + 0.002 * max(0, day_index)) * vf * (1 + rnd.gauss(0, 0.02))

    con.execute(
        "INSERT OR REPLACE INTO ops_daily_telemetry VALUES(?,?,?,?,?,?,?,?,?)",
        (day_s, ev_lag, ing_lag, fails, storage_bytes, cred_left, pii_untag, ret_viol, job_sec),
    )
    grants = {"role_bao_cao": "SELECT", "role_etl": "INSERT,SELECT"}
    if fault == "grant_change":
        grants["role_sandbox"] = "SELECT"
    con.execute("INSERT OR REPLACE INTO db_grants_log VALUES(?,?)", (day_s, json.dumps(grants, ensure_ascii=False)))

    # 24 giờ × 3 user cho MET-28 access_volume
    acc_rows = []
    for h in range(24):
        base = 500.0 if 8 <= h <= 17 else 60.0
        for u, sc in (("u01", 1.0), ("u02", 0.7), ("u03", 1.3)):
            spike = 40.0 if (fault == "access_spike" and u == "u02" and h == 14) else 1.0
            acc_rows.append((f"{day_s}T{h:02d}:00", u, round(base * sc * vf * (1 + rnd.gauss(0, 0.06)) * spike, 1)))
    con.executemany("INSERT OR REPLACE INTO db_access_hourly VALUES(?,?,?)", acc_rows)


def run_day_etl(con, day, rows, fault=None, rnd=None, day_index=0, storage_bytes=1.1e12):
    """Chạy ETL SQL thật qua toàn bộ 6 tầng lineage cho 1 ngày dữ liệu và ghi etl_job_log + telemetry."""
    day_s = str(day)
    finished = f"{day + timedelta(days=1)}T04:55:00{TZ}"

    for tbl in ("src_hoso_trogiup", "raw_giaodich_trogiup", "stg_giaodich_trogiup",
                "core_chitiet_chitra", "fct_chitra_ngay", "rpt_tonghop_tinh_ngay",
                "ml_feature_congdan", "sandbox_phantich"):
        con.execute(f"DELETE FROM {tbl} WHERE ngay_du_lieu=?", (day_s,))

    if fault == "schema_drift_ddl":
        cols = {r[1] for r in con.execute("PRAGMA table_info(raw_giaodich_trogiup)")}
        if "ghi_chu_bo_sung" not in cols:
            con.execute("ALTER TABLE raw_giaodich_trogiup ADD COLUMN ghi_chu_bo_sung TEXT")

    def log_job(job, tbl, r_in, r_out, t0, ok=1):
        con.execute(
            "INSERT INTO etl_job_log(job_name,table_name,ngay_du_lieu,rows_in,rows_out,runtime_ms,status,finished_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (job, tbl, day_s, r_in, r_out, round((time.perf_counter() - t0) * 1000, 2), ok, finished),
        )

    # Layer 1: src
    t0 = time.perf_counter()
    con.executemany("INSERT INTO src_hoso_trogiup VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    n_src = len(rows)
    log_job("etl_src", "src_hoso_trogiup", n_src, n_src, t0)

    # Layer 2: raw
    t0 = time.perf_counter()
    raw_cols = [r[1] for r in con.execute("PRAGMA table_info(raw_giaodich_trogiup)")][:13]
    col_list = ",".join(raw_cols)
    con.execute(f"INSERT INTO raw_giaodich_trogiup({col_list}) SELECT {col_list} FROM src_hoso_trogiup WHERE ngay_du_lieu=?", (day_s,))
    n_raw = con.execute("SELECT COUNT(*) FROM raw_giaodich_trogiup WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0]
    log_job("etl_raw", "raw_giaodich_trogiup", n_src, n_raw, t0)

    if fault == "join_fanout_stg":
        con.execute("INSERT INTO dm_loai_giaodich VALUES('chuyen_khoan', 'Chuyển khoản (trùng khóa)')")

    # Layer 3: stg
    t0 = time.perf_counter()
    con.execute("""
        INSERT INTO stg_giaodich_trogiup
        SELECT r.id_banghi, r.ngay_du_lieu, r.so_dinh_danh, r.ho_ten, r.so_dien_thoai,
               r.ma_tinh, r.ma_dvhc, COALESCE(d.con_hieu_luc, 0), r.so_tien, r.loai_giao_dich, l.ten_loai
        FROM raw_giaodich_trogiup r
        JOIN dm_loai_giaodich l ON l.ma_loai = r.loai_giao_dich
        LEFT JOIN dm_dvhc d ON d.ma_dvhc = r.ma_dvhc
        WHERE r.ngay_du_lieu = ?
    """, (day_s,))
    n_stg = con.execute("SELECT COUNT(*) FROM stg_giaodich_trogiup WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0]
    log_job("etl_stg", "stg_giaodich_trogiup", n_raw, n_stg, t0)

    if fault == "join_fanout_stg":
        con.execute("DELETE FROM dm_loai_giaodich WHERE ten_loai='Chuyển khoản (trùng khóa)'")

    # Layer 4a & 4b: core
    t0 = time.perf_counter()
    con.execute("""
        INSERT OR REPLACE INTO core_congdan_huong(id_congdan, so_dinh_danh, ho_ten, ma_tinh, ma_dvhc, ngay_capnhat_cuoi)
        SELECT 'CD_' || so_dinh_danh, so_dinh_danh, MAX(ho_ten), MAX(ma_tinh), MAX(ma_dvhc), ?
        FROM stg_giaodich_trogiup WHERE ngay_du_lieu = ? AND so_dinh_danh IS NOT NULL GROUP BY so_dinh_danh
    """, (day_s, day_s))
    n_cd = con.execute("SELECT COUNT(*) FROM core_congdan_huong WHERE ngay_capnhat_cuoi=?", (day_s,)).fetchone()[0]
    log_job("etl_core_cd", "core_congdan_huong", n_stg, n_cd, t0)

    t0 = time.perf_counter()
    con.execute("""
        INSERT INTO core_chitiet_chitra
        SELECT id_banghi, CASE WHEN so_dinh_danh IS NOT NULL THEN 'CD_' || so_dinh_danh ELSE NULL END,
               ngay_du_lieu, ma_tinh, loai_giao_dich, so_tien
        FROM stg_giaodich_trogiup WHERE ngay_du_lieu = ?
    """, (day_s,))
    n_core = con.execute("SELECT COUNT(*) FROM core_chitiet_chitra WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0]
    log_job("etl_core_ct", "core_chitiet_chitra", n_stg, n_core, t0)

    # Layer 5: fct
    t0 = time.perf_counter()
    con.execute("""
        INSERT INTO fct_chitra_ngay
        SELECT ngay_du_lieu, ma_tinh, loai_giao_dich, COUNT(*), SUM(so_tien)
        FROM core_chitiet_chitra WHERE ngay_du_lieu = ? GROUP BY ngay_du_lieu, ma_tinh, loai_giao_dich
    """, (day_s,))
    n_fct = con.execute("SELECT COUNT(*) FROM fct_chitra_ngay WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0]
    log_job("etl_fct", "fct_chitra_ngay", n_core, n_fct, t0)

    # Layer 6a, 6b, 6c: rpt, ml, sandbox
    t0 = time.perf_counter()
    con.execute("""
        INSERT INTO rpt_tonghop_tinh_ngay
        SELECT ngay_du_lieu, ma_tinh, SUM(so_ban_ghi), SUM(tong_tien)
        FROM fct_chitra_ngay WHERE ngay_du_lieu = ? GROUP BY ngay_du_lieu, ma_tinh
    """, (day_s,))
    n_rpt = con.execute("SELECT COUNT(*) FROM rpt_tonghop_tinh_ngay WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0]
    log_job("etl_rpt", "rpt_tonghop_tinh_ngay", n_fct, n_rpt, t0)

    t0 = time.perf_counter()
    con.execute("""
        INSERT INTO ml_feature_congdan
        SELECT ngay_du_lieu, id_congdan, ma_tinh, loai_giao_dich, AVG(so_tien)
        FROM core_chitiet_chitra WHERE ngay_du_lieu = ? AND id_congdan IS NOT NULL
        GROUP BY ngay_du_lieu, id_congdan, ma_tinh, loai_giao_dich
    """, (day_s,))
    n_ml = con.execute("SELECT COUNT(*) FROM ml_feature_congdan WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0]
    log_job("etl_ml", "ml_feature_congdan", n_core, n_ml, t0)

    t0 = time.perf_counter()
    con.execute("""
        INSERT INTO sandbox_phantich
        SELECT ngay_du_lieu, ma_tinh, so_dinh_danh, so_tien
        FROM stg_giaodich_trogiup WHERE ngay_du_lieu = ? AND (rowid % 10 = 0)
    """, (day_s,))
    n_sb = con.execute("SELECT COUNT(*) FROM sandbox_phantich WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0]
    log_job("etl_sb", "sandbox_phantich", n_stg, n_sb, t0)

    record_ops_telemetry(con, day, rnd or random.Random(int(day.strftime("%Y%m%d"))),
                         day_index=day_index, fault=fault, storage_bytes=storage_bytes)
    con.commit()
    return {"src": n_src, "raw": n_raw, "stg": n_stg, "core": n_core, "fct": n_fct, "rpt": n_rpt}
