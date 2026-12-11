"""Trình thu metric SQL thật (push-down) từ kho dữ liệu SQLite cục bộ (warehouse.db) vào dq_ew.

Bám sát chu kỳ thu K-01..K-06 trong tài liệu:
- K-01 (sau batch): khối lượng, phân đoạn 34 tỉnh, null_rate, duplicate_count, orphan_rate,
  category_distribution, recon_diff, join_ratio, VN-CCCD, VN-DVHC, SYNC-ID/EVENT/VER/TS.
- K-02 (DDL/Schema): PRAGMA table_info cho các bảng chính.
- K-03 (Metadata): heartbeat của collector, trạng thái job từ etl_job_log.
- K-04 (Quản trị hằng ngày): kiểm tra chuẩn hóa cấu trúc bảng sandbox theo Bộ quy tắc.
"""
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dq_ew"))

import rules_validator

TZ = "+07:00"


def collect_k02_schema(wh, eng, day_s, collected_at):
    """K-02: Thu snapshot cấu trúc bảng bằng PRAGMA table_info."""
    pts = 0
    for tbl in ("raw_giaodich_trogiup", "stg_giaodich_trogiup", "dm_dvhc"):
        cols = {r[1]: f"{r[2]}|{'YES' if r[3] == 0 else 'NO'}" for r in wh.execute(f"PRAGMA table_info({tbl})")}
        eng.ingest({
            "table_name": tbl, "metric": "schema_snapshot",
            "observed_for": day_s, "collected_at": collected_at, "payload": cols,
        })
        pts += 1
    return pts


def collect_k01_batch(wh, eng, day_s, collected_at):
    """K-01: Thu toàn bộ metric sau batch bằng truy vấn SQL tổng hợp trực tiếp trên warehouse.db."""
    pts = 0

    def put(tbl, metric, value=None, col="", seg="", num=None, den=None, payload=None):
        nonlocal pts
        eng.ingest({
            "table_name": tbl, "column_name": col, "metric": metric, "segment_key": seg,
            "observed_for": day_s, "collected_at": collected_at,
            "value": value, "numerator": num, "denominator": den, "payload": payload,
        })
        pts += 1

    # --- Layer 1: src_hoso_trogiup ---
    row = wh.execute("""
        SELECT COUNT(*) AS n,
               SUM(CASE WHEN so_dinh_danh IS NULL OR so_dinh_danh = '' THEN 1 ELSE 0 END) AS null_cccd,
               SUM(CASE WHEN so_dien_thoai IS NULL OR so_dien_thoai = '' THEN 1 ELSE 0 END) AS null_sdt,
               COUNT(*) - COUNT(DISTINCT id_banghi) AS dup_id,
               SUM(CASE WHEN so_dinh_danh IS NOT NULL AND (LENGTH(so_dinh_danh) != 12 OR so_dinh_danh GLOB '*[^0-9]*') THEN 1 ELSE 0 END) AS bad_cccd,
               SUM(CASE WHEN id_banghi IS NULL OR id_banghi = '' THEN 1 ELSE 0 END) AS fail_sync_id,
               SUM(CASE WHEN sukien NOT IN ('NEW','UPDATE','CANCEL') OR sukien IS NULL THEN 1 ELSE 0 END) AS fail_sync_ev,
               SUM(CASE WHEN phienban IS NULL OR phienban = 0 THEN 1 ELSE 0 END) AS fail_sync_ver,
               SUM(CASE WHEN thoigian_capnhat IS NULL OR LENGTH(thoigian_capnhat) != 19 OR SUBSTR(thoigian_capnhat,11,1) != 'T' THEN 1 ELSE 0 END) AS fail_sync_ts
        FROM src_hoso_trogiup WHERE ngay_du_lieu = ?
    """, (day_s,)).fetchone()
    n_src = float(row[0] or 0)
    put("src_hoso_trogiup", "rows_inserted", n_src)
    if n_src > 0:
        put("src_hoso_trogiup", "null_rate", float(row[1]) / n_src, col="so_dinh_danh", num=float(row[1]), den=n_src)
        put("src_hoso_trogiup", "null_rate", float(row[2]) / n_src, col="so_dien_thoai", num=float(row[2]), den=n_src)
        put("src_hoso_trogiup", "duplicate_count", float(row[3]), col="id_banghi")
        put("src_hoso_trogiup", "rule_fail_rate", float(row[4]) / n_src, col="so_dinh_danh", seg="VN-CCCD", num=float(row[4]), den=n_src)
        # SYNC-ID tính cả null + trùng khóa
        sync_id_fail = float(row[5] or 0) + float(row[3] or 0)
        put("src_hoso_trogiup", "rule_fail_rate", sync_id_fail / n_src, col="id_banghi", seg="SYNC-ID", num=sync_id_fail, den=n_src)
        put("src_hoso_trogiup", "rule_fail_rate", float(row[6]) / n_src, col="sukien", seg="SYNC-EVENT", num=float(row[6]), den=n_src)
        put("src_hoso_trogiup", "rule_fail_rate", float(row[7]) / n_src, col="phienban", seg="SYNC-VER", num=float(row[7]), den=n_src)
        put("src_hoso_trogiup", "rule_fail_rate", float(row[8]) / n_src, col="thoigian_capnhat", seg="SYNC-TS", num=float(row[8]), den=n_src)

    bad_dvhc = wh.execute("""
        SELECT SUM(CASE WHEN d.ma_dvhc IS NULL THEN 1 ELSE 0 END), COUNT(*)
        FROM src_hoso_trogiup s
        LEFT JOIN dm_dvhc d ON d.ma_dvhc = s.ma_dvhc AND d.con_hieu_luc = 1
        WHERE s.ngay_du_lieu = ?
    """, (day_s,)).fetchone()
    if bad_dvhc[1]:
        put("src_hoso_trogiup", "rule_fail_rate", float(bad_dvhc[0] or 0) / float(bad_dvhc[1]),
            col="ma_dvhc", seg="VN-DVHC", num=float(bad_dvhc[0] or 0), den=float(bad_dvhc[1]))

    seg_src = {r[0]: float(r[1]) for r in wh.execute(
        "SELECT ma_tinh, COUNT(*) FROM src_hoso_trogiup WHERE ngay_du_lieu=? GROUP BY ma_tinh", (day_s,))}
    eng.ingest_segments({"table_name": "src_hoso_trogiup", "column_name": "ma_tinh", "metric": "segment_row_count",
                         "observed_for": day_s, "collected_at": collected_at}, seg_src, "tinh")
    pts += len(eng.d["segment_sets"]["tinh"])

    cat_src = {r[0]: float(r[1]) for r in wh.execute(
        "SELECT loai_giao_dich, COUNT(*) FROM src_hoso_trogiup WHERE ngay_du_lieu=? GROUP BY loai_giao_dich", (day_s,))}
    if cat_src:
        put("src_hoso_trogiup", "category_distribution", col="loai_giao_dich", payload=cat_src)

    # --- Layer 2: raw_giaodich_trogiup ---
    r_raw = wh.execute("""
        SELECT COUNT(*),
               SUM(CASE WHEN so_dinh_danh IS NULL OR so_dinh_danh = '' THEN 1 ELSE 0 END),
               COALESCE(SUM(so_tien), 0)
        FROM raw_giaodich_trogiup WHERE ngay_du_lieu = ?
    """, (day_s,)).fetchone()
    n_raw = float(r_raw[0] or 0)
    sum_raw = float(r_raw[2] or 0)
    put("raw_giaodich_trogiup", "rows_inserted", n_raw)
    if n_raw > 0:
        put("raw_giaodich_trogiup", "null_rate", float(r_raw[1]) / n_raw, col="so_dinh_danh", num=float(r_raw[1]), den=n_raw)
        put("raw_giaodich_trogiup", "numeric_profile", sum_raw, col="so_tien", seg="sum")
    seg_raw = {r[0]: float(r[1]) for r in wh.execute(
        "SELECT ma_tinh, COUNT(*) FROM raw_giaodich_trogiup WHERE ngay_du_lieu=? GROUP BY ma_tinh", (day_s,))}
    eng.ingest_segments({"table_name": "raw_giaodich_trogiup", "column_name": "ma_tinh", "metric": "segment_row_count",
                         "observed_for": day_s, "collected_at": collected_at}, seg_raw, "tinh")
    pts += len(eng.d["segment_sets"]["tinh"])

    j_raw = wh.execute(
        "SELECT status FROM etl_job_log WHERE table_name='raw_giaodich_trogiup' AND ngay_du_lieu=? ORDER BY id DESC LIMIT 1",
        (day_s,),
    ).fetchone()
    put("raw_giaodich_trogiup", "job_status", float(j_raw[0]) if j_raw else 0.0)

    # --- Layer 3: stg_giaodich_trogiup ---
    j_stg = wh.execute(
        "SELECT rows_in, rows_out FROM etl_job_log WHERE job_name='etl_stg' AND ngay_du_lieu=? ORDER BY id DESC LIMIT 1",
        (day_s,),
    ).fetchone()
    if j_stg and j_stg[0] > 0:
        put("stg_giaodich_trogiup", "join_ratio", float(j_stg[1]) / float(j_stg[0]), seg="etl_stg")
    r_stg = wh.execute("""
        SELECT COUNT(*),
               SUM(CASE WHEN dvhc_hieu_luc = 0 THEN 1 ELSE 0 END),
               SUM(CASE WHEN so_dinh_danh IS NULL OR so_dinh_danh = '' THEN 1 ELSE 0 END)
        FROM stg_giaodich_trogiup WHERE ngay_du_lieu = ?
    """, (day_s,)).fetchone()
    n_stg = float(r_stg[0] or 0)
    if n_stg > 0:
        put("stg_giaodich_trogiup", "orphan_rate", float(r_stg[1]) / n_stg, col="ma_dvhc", num=float(r_stg[1]), den=n_stg)
        put("stg_giaodich_trogiup", "null_rate", float(r_stg[2]) / n_stg, col="so_dinh_danh", num=float(r_stg[2]), den=n_stg)

    # --- Layer 4: core_chitiet_chitra ---
    n_core = float(wh.execute("SELECT COUNT(*) FROM core_chitiet_chitra WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0] or 0)
    put("core_chitiet_chitra", "rows_inserted", n_core)

    # --- Layer 5: fct_chitra_ngay ---
    r_fct = wh.execute("SELECT COALESCE(SUM(so_ban_ghi),0), COALESCE(SUM(tong_tien),0) FROM fct_chitra_ngay WHERE ngay_du_lieu=?", (day_s,)).fetchone()
    put("fct_chitra_ngay", "rows_inserted", float(r_fct[0] or 0))
    if sum_raw > 0:
        put("fct_chitra_ngay", "recon_diff", (float(r_fct[1]) - sum_raw) / sum_raw, col="so_tien")

    # --- Layer 6a: rpt_tonghop_tinh_ngay ---
    seg_rpt = {r[0]: float(r[1]) for r in wh.execute(
        "SELECT ma_tinh, so_ban_ghi FROM rpt_tonghop_tinh_ngay WHERE ngay_du_lieu=?", (day_s,))}
    eng.ingest_segments({"table_name": "rpt_tonghop_tinh_ngay", "column_name": "ma_tinh", "metric": "segment_row_count",
                         "observed_for": day_s, "collected_at": collected_at}, seg_rpt, "tinh")
    pts += len(eng.d["segment_sets"]["tinh"])
    sum_rpt = float(wh.execute("SELECT COALESCE(SUM(tong_tien),0) FROM rpt_tonghop_tinh_ngay WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0] or 0)
    if sum_raw > 0:
        put("rpt_tonghop_tinh_ngay", "recon_diff", (sum_rpt - sum_raw) / sum_raw, col="so_tien")

    # --- Layer 6b: ml_feature_congdan ---
    cat_ml = {r[0]: float(r[1]) for r in wh.execute(
        "SELECT loai_giao_dich, COUNT(*) FROM ml_feature_congdan WHERE ngay_du_lieu=? GROUP BY loai_giao_dich", (day_s,))}
    if cat_ml:
        put("ml_feature_congdan", "category_distribution", col="loai_giao_dich", payload=cat_ml)

    return pts


def collect_k03_metadata(wh, eng, day_s, collected_at, collected_count):
    """K-03: Ghi heartbeat collector sau mỗi chu kỳ thu."""
    eng.ingest({
        "table_name": "_engine", "metric": "heartbeat", "segment_key": "collector",
        "observed_for": day_s, "collected_at": collected_at, "value": float(collected_count),
    })
    return 1


def collect_k04_governance(wh, eng, day_s, collected_at):
    """K-04: Kiểm tra tuân thủ Bộ quy tắc đặt tên/cấu trúc trên bảng sandbox_phantich."""
    cols = []
    for r in wh.execute("PRAGMA table_info(sandbox_phantich)"):
        cname = r[1]
        ctype = "varchar" if "TEXT" in r[2].upper() else "decimal(18,4)" if "REAL" in r[2].upper() else "int"
        if cname.startswith("ngay_"):
            ctype = "date"
        cols.append({
            "ten_bang": "sandbox_phantich", "ten_truong": cname,
            "loai_truong": "", "kieu_du_lieu": ctype, "do_dai": 50, "bat_buoc": "",
        })
    # Đếm số lỗi nghiêm trọng trên tên trường (bỏ qua RULE-28 PK vì sandbox không bắt buộc PK)
    rep = rules_validator.validate_dictionary(columns=cols)
    real_v = [v for v in rep["violations"] if v["rule"] not in ("RULE-28", "RULE-45")]
    eng.ingest({
        "table_name": "sandbox_phantich", "metric": "metadata_completeness",
        "observed_for": day_s, "collected_at": collected_at, "value": float(len(real_v)),
    })
    return 1


def collect_all_for_day(wh, eng, day_s, collected_at=None):
    """Chạy đầy đủ K-02 (trước) -> K-01 -> K-04 -> K-03 cho 1 kỳ dữ liệu."""
    if collected_at is None:
        d = date.fromisoformat(day_s)
        collected_at = f"{d + timedelta(days=1)}T05:05:00{TZ}"
    c2 = collect_k02_schema(wh, eng, day_s, collected_at)
    c1 = collect_k01_batch(wh, eng, day_s, collected_at)
    c4 = collect_k04_governance(wh, eng, day_s, collected_at)
    c3 = collect_k03_metadata(wh, eng, day_s, collected_at, c1 + c2 + c4)
    return c1 + c2 + c3 + c4
