"""Dựng kho dữ liệu SQLite thực tế 6 tầng lineage (warehouse.db) với bản ghi thật và ETL SQL thật.

Chuỗi lineage 6 tầng (12 bảng nghiệp vụ + 1 bảng etl_job_log):
  dm_tinh -> dm_dvhc, dm_loai_giaodich (Layer 0: Danh mục chuẩn)
  src_hoso_trogiup                     (Layer 1: Nguồn BNĐP, đủ 5 trường quản trị đồng bộ RULE-48..52)
    -> raw_giaodich_trogiup            (Layer 2: Raw)
      -> stg_giaodich_trogiup          (Layer 3: Staging join danh mục)
        -> core_congdan_huong          (Layer 4a: Core 3NF Công dân)
        -> core_chitiet_chitra         (Layer 4b: Core 3NF Chi trả)
          -> fct_chitra_ngay           (Layer 5: Fact theo tỉnh/loại/ngày)
            -> rpt_tonghop_tinh_ngay   (Layer 6a: Báo cáo lãnh đạo Tier 1)
            -> ml_feature_congdan      (Layer 6b: Feature store ML)
        -> sandbox_phantich            (Layer 6c: Sandbox Tier 4)
"""
import json
import random
import sqlite3
import time
from datetime import date, datetime, timedelta
from pathlib import Path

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
"""

# 9 lỗi thực tế ở mức bản ghi/DDL được bơm trong quá trình nạp lịch sử (tính theo ngày trước end_date)
LIVE_FAULT_PLAN = {
    18: "missing_lao_cai",
    17: "missing_lao_cai",
    16: "missing_lao_cai",
    14: "null_spike_cccd",
    12: "duplicate_id_banghi",
    10: "expired_dvhc",
    8: "sync_rule_violation",
    6: "category_shift_psi",
    4: "schema_drift_ddl",
    2: "join_fanout_stg",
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
        # 3 mã ĐVHC cũ đã hết hiệu lực sau sáp nhập (con_hieu_luc = 0)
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


def generate_day_source_rows(day, rnd, holidays, fault=None, drift_days_elapsed=0, base_rows=1800):
    """Sinh bản ghi thật cho tầng src_hoso_trogiup của 1 ngày dữ liệu."""
    day_s = str(day)
    vf = 0.6 if day.weekday() == 6 else 1.0
    if day_s in holidays:
        vf *= 0.35
    total = max(250, int(base_rows * vf * (1.0 + rnd.gauss(0, 0.015))))

    # Trọng số 34 tỉnh (Lào Cai ~1.8% tổng số)
    n_other = len(PROVINCES) - 1
    probs = {}
    for p in PROVINCES:
        probs[p] = 0.018 if p == "Lào Cai" else (1.0 - 0.018) / n_other

    # Cơ cấu loại giao dịch (Episode 7: dịch chuyển phân phối PSI)
    if fault == "category_shift_psi":
        cats, cat_w = ["chuyen_khoan", "rut_tien", "thanh_toan"], [0.40, 0.35, 0.25]
    else:
        cats, cat_w = ["chuyen_khoan", "rut_tien", "thanh_toan"], [0.60, 0.30, 0.10]

    # Tỷ lệ null so_dinh_danh (Episode 2) và drift chậm so_dien_thoai (Episode 3)
    null_cccd_p = 0.12 if fault == "null_spike_cccd" else 0.015
    null_phone_p = 0.04 + (0.0025 * drift_days_elapsed if drift_days_elapsed > 0 else 0.0)

    prov_dvhc = {p: [f"{idx:02d}{s:03d}" for s in range(1, 4)] for idx, p in enumerate(PROVINCES, start=1)}
    expired_codes = ["99001", "99002", "99003"]

    rows = []
    seq = 0
    for p in PROVINCES:
        if fault == "missing_lao_cai" and p == "Lào Cai":
            continue  # Mất hoàn toàn dữ liệu Lào Cai ở tầng nguồn!
        cnt = max(10, int(round(total * probs[p] * (1.0 + rnd.gauss(0, 0.02)))))
        for _ in range(cnt):
            seq += 1
            rid = f"BG-{day_s.replace('-', '')}-{seq:06d}"
            sukien = "NEW" if seq % 5 != 0 else "UPDATE"
            phienban = 1 if sukien == "NEW" else 2
            ts_upd = f"{day_s}T{rnd.randint(0, 23):02d}:{rnd.randint(0, 59):02d}:00"
            ngay_cn = day_s

            # Episode 6: vi phạm quy tắc quản trị đồng bộ RULE-49/50/51
            if fault == "sync_rule_violation" and seq % 20 == 0:
                sukien = "DELETE"
                phienban = 0
                ts_upd = f"{day.strftime('%d/%m/%Y')} 08:00"

            cccd = None if rnd.random() < null_cccd_p else f"0{rnd.randint(10, 96)}{rnd.randint(100000000, 999999999)}"
            phone = None if rnd.random() < null_phone_p else f"09{rnd.randint(10000000, 99999999)}"
            ho_ten = f"{rnd.choice(HO_LIST)} {rnd.choice(TEN_LIST)}"
            if fault == "expired_dvhc" and rnd.random() < 0.08:
                ma_dvhc = rnd.choice(expired_codes)
            else:
                ma_dvhc = rnd.choice(prov_dvhc[p])
            so_tien = round(max(100000.0, rnd.gauss(2_500_000, 450_000)), 0)
            loai_gd = rnd.choices(cats, weights=cat_w, k=1)[0]
            rows.append((rid, sukien, phienban, ts_upd, ngay_cn, day_s, cccd, ho_ten, phone, p, ma_dvhc, so_tien, loai_gd))

    # Episode 4: nạp trùng 120 khóa id_banghi
    if fault == "duplicate_id_banghi" and len(rows) >= 120:
        rows.extend(rows[:120])

    return rows


def run_day_etl(con, day, rows, fault=None):
    """Chạy ETL SQL thật qua toàn bộ 6 tầng lineage cho 1 ngày dữ liệu và ghi etl_job_log."""
    day_s = str(day)
    finished = f"{day + timedelta(days=1)}T04:55:00{TZ}"

    # Xóa kỳ cũ nếu chạy lại (idempotent theo ngày)
    for tbl in ("src_hoso_trogiup", "raw_giaodich_trogiup", "stg_giaodich_trogiup",
                "core_chitiet_chitra", "fct_chitra_ngay", "rpt_tonghop_tinh_ngay",
                "ml_feature_congdan", "sandbox_phantich"):
        con.execute(f"DELETE FROM {tbl} WHERE ngay_du_lieu=?", (day_s,))

    # Episode 8: thay đổi DDL thật trên bảng raw_giaodich_trogiup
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

    # Layer 1: src_hoso_trogiup
    t0 = time.perf_counter()
    con.executemany(
        "INSERT INTO src_hoso_trogiup VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", rows
    )
    n_src = len(rows)
    log_job("etl_src", "src_hoso_trogiup", n_src, n_src, t0)

    # Layer 2: src -> raw
    t0 = time.perf_counter()
    raw_cols = [r[1] for r in con.execute("PRAGMA table_info(raw_giaodich_trogiup)")][:13]
    col_list = ",".join(raw_cols)
    con.execute(f"INSERT INTO raw_giaodich_trogiup({col_list}) SELECT {col_list} FROM src_hoso_trogiup WHERE ngay_du_lieu=?", (day_s,))
    n_raw = con.execute("SELECT COUNT(*) FROM raw_giaodich_trogiup WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0]
    log_job("etl_raw", "raw_giaodich_trogiup", n_src, n_raw, t0)

    # Episode 9: join fan-out thật khi dm_loai_giaodich bị trùng 1 dòng khóa
    if fault == "join_fanout_stg":
        con.execute("INSERT INTO dm_loai_giaodich VALUES('chuyen_khoan', 'Chuyển khoản (trùng khóa)')")

    # Layer 3: raw + dm_dvhc + dm_loai_giaodich -> stg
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

    # Layer 4a: stg -> core_congdan_huong (3NF entity)
    t0 = time.perf_counter()
    con.execute("""
        INSERT OR REPLACE INTO core_congdan_huong(id_congdan, so_dinh_danh, ho_ten, ma_tinh, ma_dvhc, ngay_capnhat_cuoi)
        SELECT 'CD_' || so_dinh_danh, so_dinh_danh, MAX(ho_ten), MAX(ma_tinh), MAX(ma_dvhc), ?
        FROM stg_giaodich_trogiup
        WHERE ngay_du_lieu = ? AND so_dinh_danh IS NOT NULL
        GROUP BY so_dinh_danh
    """, (day_s, day_s))
    n_cd = con.execute("SELECT COUNT(*) FROM core_congdan_huong WHERE ngay_capnhat_cuoi=?", (day_s,)).fetchone()[0]
    log_job("etl_core_cd", "core_congdan_huong", n_stg, n_cd, t0)

    # Layer 4b: stg -> core_chitiet_chitra
    t0 = time.perf_counter()
    con.execute("""
        INSERT INTO core_chitiet_chitra
        SELECT id_banghi, CASE WHEN so_dinh_danh IS NOT NULL THEN 'CD_' || so_dinh_danh ELSE NULL END,
               ngay_du_lieu, ma_tinh, loai_giao_dich, so_tien
        FROM stg_giaodich_trogiup
        WHERE ngay_du_lieu = ?
    """, (day_s,))
    n_core = con.execute("SELECT COUNT(*) FROM core_chitiet_chitra WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0]
    log_job("etl_core_ct", "core_chitiet_chitra", n_stg, n_core, t0)

    # Layer 5: core_chitiet_chitra -> fct_chitra_ngay
    t0 = time.perf_counter()
    con.execute("""
        INSERT INTO fct_chitra_ngay
        SELECT ngay_du_lieu, ma_tinh, loai_giao_dich, COUNT(*), SUM(so_tien)
        FROM core_chitiet_chitra
        WHERE ngay_du_lieu = ?
        GROUP BY ngay_du_lieu, ma_tinh, loai_giao_dich
    """, (day_s,))
    n_fct = con.execute("SELECT COUNT(*) FROM fct_chitra_ngay WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0]
    log_job("etl_fct", "fct_chitra_ngay", n_core, n_fct, t0)

    # Layer 6a: fct_chitra_ngay -> rpt_tonghop_tinh_ngay
    t0 = time.perf_counter()
    con.execute("""
        INSERT INTO rpt_tonghop_tinh_ngay
        SELECT ngay_du_lieu, ma_tinh, SUM(so_ban_ghi), SUM(tong_tien)
        FROM fct_chitra_ngay
        WHERE ngay_du_lieu = ?
        GROUP BY ngay_du_lieu, ma_tinh
    """, (day_s,))
    n_rpt = con.execute("SELECT COUNT(*) FROM rpt_tonghop_tinh_ngay WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0]
    log_job("etl_rpt", "rpt_tonghop_tinh_ngay", n_fct, n_rpt, t0)

    # Layer 6b: core_chitiet_chitra -> ml_feature_congdan
    t0 = time.perf_counter()
    con.execute("""
        INSERT INTO ml_feature_congdan
        SELECT ngay_du_lieu, id_congdan, ma_tinh, loai_giao_dich, AVG(so_tien)
        FROM core_chitiet_chitra
        WHERE ngay_du_lieu = ? AND id_congdan IS NOT NULL
        GROUP BY ngay_du_lieu, id_congdan, ma_tinh, loai_giao_dich
    """, (day_s,))
    n_ml = con.execute("SELECT COUNT(*) FROM ml_feature_congdan WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0]
    log_job("etl_ml", "ml_feature_congdan", n_core, n_ml, t0)

    # Layer 6c: stg -> sandbox_phantich (lấy mẫu 10%)
    t0 = time.perf_counter()
    con.execute("""
        INSERT INTO sandbox_phantich
        SELECT ngay_du_lieu, ma_tinh, so_dinh_danh, so_tien
        FROM stg_giaodich_trogiup
        WHERE ngay_du_lieu = ? AND (rowid % 10 = 0)
    """, (day_s,))
    n_sb = con.execute("SELECT COUNT(*) FROM sandbox_phantich WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0]
    log_job("etl_sb", "sandbox_phantich", n_stg, n_sb, t0)
    con.commit()
    return {"src": n_src, "raw": n_raw, "stg": n_stg, "core": n_core, "fct": n_fct, "rpt": n_rpt}
