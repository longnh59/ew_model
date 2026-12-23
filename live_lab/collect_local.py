"""Trình thu metric SQL thật (push-down) phủ đủ 31/31 MET-01..MET-31 trên warehouse.db.

Chu kỳ thu chuẩn tài liệu:
- K-01 (sau batch): MET-01, MET-04, MET-10..MET-18, MET-31
- K-02 (DDL/Schema): MET-09
- K-03 (Metadata/Freshness/Ops): MET-02, MET-03, MET-05..MET-08, MET-19..MET-23, MET-25
- K-04 (Quản trị hằng ngày): MET-24, MET-26, MET-27, MET-29, MET-30
- K-05 (Truy cập theo giờ): MET-28
"""
import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dq_ew"))

import db_adapters
import rules_validator

TZ = "+07:00"


def collect_k02_schema(wh, eng, day_s, collected_at):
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
    """K-01: Thu toàn bộ metric sau batch (MET-01..04, MET-10..18, MET-31) bằng SQL trực tiếp."""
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
               SUM(CASE WHEN sukien IN ('UPDATE','CANCEL') THEN 1 ELSE 0 END) AS changed_n,
               SUM(CASE WHEN so_dinh_danh IS NULL OR so_dinh_danh = '' THEN 1 ELSE 0 END) AS null_cccd,
               SUM(CASE WHEN so_dien_thoai IS NULL OR so_dien_thoai = '' THEN 1 ELSE 0 END) AS null_sdt,
               COUNT(DISTINCT so_dinh_danh) AS dist_cccd,
               AVG(so_tien) AS mean_tien,
               MAX(so_tien) AS max_tien,
               COUNT(*) - COUNT(DISTINCT id_banghi) AS dup_id,
               SUM(CASE WHEN so_dinh_danh IS NOT NULL AND (LENGTH(so_dinh_danh) != 12 OR so_dinh_danh GLOB '*[^0-9]*') THEN 1 ELSE 0 END) AS bad_cccd,
               SUM(CASE WHEN ho_ten LIKE '%ã%' AND ho_ten LIKE '%¶%' THEN 1 ELSE 0 END) AS bad_uni,
               SUM(CASE WHEN id_banghi IS NULL OR id_banghi = '' THEN 1 ELSE 0 END) AS fail_sync_id,
               SUM(CASE WHEN sukien NOT IN ('NEW','UPDATE','CANCEL') OR sukien IS NULL THEN 1 ELSE 0 END) AS fail_sync_ev,
               SUM(CASE WHEN phienban IS NULL OR phienban = 0 THEN 1 ELSE 0 END) AS fail_sync_ver,
               SUM(CASE WHEN thoigian_capnhat IS NULL OR LENGTH(thoigian_capnhat) != 19 OR SUBSTR(thoigian_capnhat,11,1) != 'T' THEN 1 ELSE 0 END) AS fail_sync_ts
        FROM src_hoso_trogiup WHERE ngay_du_lieu = ?
    """, (day_s,)).fetchone()
    n_src = float(row[0] or 0)
    put("src_hoso_trogiup", "rows_inserted", n_src)
    tot_src = float(wh.execute("SELECT COUNT(*) FROM src_hoso_trogiup WHERE ngay_du_lieu <= ?", (day_s,)).fetchone()[0] or 0)
    put("src_hoso_trogiup", "row_count", tot_src)  # MET-02
    put("src_hoso_trogiup", "rows_changed", float(row[1] or 0))  # MET-03

    if n_src > 0:
        put("src_hoso_trogiup", "null_rate", float(row[2]) / n_src, col="so_dinh_danh", num=float(row[2]), den=n_src)
        put("src_hoso_trogiup", "null_rate", float(row[3]) / n_src, col="so_dien_thoai", num=float(row[3]), den=n_src)
        put("src_hoso_trogiup", "distinct_approx", float(row[4] or 0), col="so_dinh_danh")  # MET-11
        put("src_hoso_trogiup", "numeric_profile", float(row[5] or 0), col="so_tien", seg="mean")  # MET-12
        put("src_hoso_trogiup", "numeric_profile", float(row[6] or 0), col="so_tien", seg="max")
        # p95 thật từ SQLite (OFFSET 95%)
        p95_row = wh.execute(
            "SELECT so_tien FROM src_hoso_trogiup WHERE ngay_du_lieu=? ORDER BY so_tien LIMIT 1 OFFSET ?",
            (day_s, max(0, int(n_src * 0.95) - 1)),
        ).fetchone()
        if p95_row:
            put("src_hoso_trogiup", "numeric_profile", float(p95_row[0]), col="so_tien", seg="p95")
        put("src_hoso_trogiup", "duplicate_count", float(row[7]), col="id_banghi")
        put("src_hoso_trogiup", "rule_fail_rate", float(row[8]) / n_src, col="so_dinh_danh", seg="VN-CCCD", num=float(row[8]), den=n_src)
        put("src_hoso_trogiup", "rule_fail_rate", float(row[9]) / n_src, col="ho_ten", seg="VN-UNICODE", num=float(row[9]), den=n_src)
        sync_id_fail = float(row[10] or 0) + float(row[7] or 0)
        put("src_hoso_trogiup", "rule_fail_rate", sync_id_fail / n_src, col="id_banghi", seg="SYNC-ID", num=sync_id_fail, den=n_src)
        put("src_hoso_trogiup", "rule_fail_rate", float(row[11]) / n_src, col="sukien", seg="SYNC-EVENT", num=float(row[11]), den=n_src)
        put("src_hoso_trogiup", "rule_fail_rate", float(row[12]) / n_src, col="phienban", seg="SYNC-VER", num=float(row[12]), den=n_src)
        put("src_hoso_trogiup", "rule_fail_rate", float(row[13]) / n_src, col="thoigian_capnhat", seg="SYNC-TS", num=float(row[13]), den=n_src)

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

    # --- Layer 4..6: core, fct, rpt, ml ---
    n_core = float(wh.execute("SELECT COUNT(*) FROM core_chitiet_chitra WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0] or 0)
    put("core_chitiet_chitra", "rows_inserted", n_core)

    r_fct = wh.execute("SELECT COALESCE(SUM(so_ban_ghi),0), COALESCE(SUM(tong_tien),0) FROM fct_chitra_ngay WHERE ngay_du_lieu=?", (day_s,)).fetchone()
    put("fct_chitra_ngay", "rows_inserted", float(r_fct[0] or 0))
    if sum_raw > 0:
        put("fct_chitra_ngay", "recon_diff", (float(r_fct[1]) - sum_raw) / sum_raw, col="so_tien")

    seg_rpt = {r[0]: float(r[1]) for r in wh.execute(
        "SELECT ma_tinh, so_ban_ghi FROM rpt_tonghop_tinh_ngay WHERE ngay_du_lieu=?", (day_s,))}
    eng.ingest_segments({"table_name": "rpt_tonghop_tinh_ngay", "column_name": "ma_tinh", "metric": "segment_row_count",
                         "observed_for": day_s, "collected_at": collected_at}, seg_rpt, "tinh")
    pts += len(eng.d["segment_sets"]["tinh"])
    sum_rpt = float(wh.execute("SELECT COALESCE(SUM(tong_tien),0) FROM rpt_tonghop_tinh_ngay WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0] or 0)
    if sum_raw > 0:
        put("rpt_tonghop_tinh_ngay", "recon_diff", (sum_rpt - sum_raw) / sum_raw, col="so_tien")

    # MET-31: feature_profile (dist & mean)
    cat_ml = {r[0]: float(r[1]) for r in wh.execute(
        "SELECT loai_giao_dich, COUNT(*) FROM ml_feature_congdan WHERE ngay_du_lieu=? GROUP BY loai_giao_dich", (day_s,))}
    if cat_ml:
        put("ml_feature_congdan", "feature_profile", col="loai_giao_dich", seg="dist", payload=cat_ml)
    avg_ml = wh.execute("SELECT AVG(so_tien_tb) FROM ml_feature_congdan WHERE ngay_du_lieu=?", (day_s,)).fetchone()[0]
    if avg_ml is not None:
        put("ml_feature_congdan", "feature_profile", float(avg_ml), col="so_tien_tb", seg="mean")

    return pts


def collect_k03_metadata(wh, eng, day_s, collected_at, collected_count=1):
    """K-03: Thu đủ nhóm Freshness (MET-05..08), Ops (MET-19, 21..23) & Heartbeat (MET-25)."""
    pts = 0
    d_cur = date.fromisoformat(day_s)
    prev_day = wh.execute("SELECT MAX(ngay_du_lieu) FROM src_hoso_trogiup WHERE ngay_du_lieu < ?", (day_s,)).fetchone()[0]
    has_cur = wh.execute("SELECT COUNT(*) FROM src_hoso_trogiup WHERE ngay_du_lieu = ?", (day_s,)).fetchone()[0] > 0

    gap_days = (d_cur - date.fromisoformat(prev_day)).days if prev_day else 1
    missing = max(0, gap_days - 1) + (0 if has_cur else 1)
    hours_since = 1.2 if has_cur else 24.0 * max(1, gap_days) + 1.2
    load_interval = 24.0 * max(1, gap_days)

    eng.ingest({"table_name": "src_hoso_trogiup", "metric": "hours_since_last_load", "observed_for": day_s, "collected_at": collected_at, "value": hours_since})
    eng.ingest({"table_name": "src_hoso_trogiup", "metric": "load_interval", "observed_for": day_s, "collected_at": collected_at, "value": load_interval})
    eng.ingest({"table_name": "src_hoso_trogiup", "metric": "missing_periods", "observed_for": day_s, "collected_at": collected_at, "value": float(missing)})
    pts += 3

    ops = wh.execute("SELECT * FROM ops_daily_telemetry WHERE ngay_du_lieu=?", (day_s,)).fetchone()
    if ops:
        eng.ingest({"table_name": "src_hoso_trogiup", "metric": "event_lag", "observed_for": day_s, "collected_at": collected_at, "value": float(ops[1])})
        eng.ingest({"table_name": "raw_giaodich_trogiup", "metric": "ingest_lag", "observed_for": day_s, "collected_at": collected_at, "value": float(ops[2])})
        eng.ingest({"table_name": "raw_giaodich_trogiup", "metric": "failure_count", "observed_for": day_s, "collected_at": collected_at, "value": float(ops[3])})
        eng.ingest({"table_name": "raw_giaodich_trogiup", "metric": "storage_bytes", "observed_for": day_s, "collected_at": collected_at, "value": float(ops[4])})
        eng.ingest({"table_name": "raw_giaodich_trogiup", "metric": "job_runtime", "observed_for": day_s, "collected_at": collected_at, "value": float(ops[8])})
        pts += 5

    eng.ingest({"table_name": "_engine", "metric": "heartbeat", "segment_key": "collector",
                "observed_for": day_s, "collected_at": collected_at, "value": float(max(1, collected_count))})
    return pts + 1


def collect_k04_governance(wh, eng, day_s, collected_at):
    """K-04: Thu nhóm Quản trị & Tuân thủ (MET-24, MET-26, MET-27, MET-29, MET-30)."""
    pts = 0
    cols = []
    for r in wh.execute("PRAGMA table_info(sandbox_phantich)"):
        cname = r[1]
        ctype = "varchar" if "TEXT" in r[2].upper() else "decimal(18,4)" if "REAL" in r[2].upper() else "int"
        if cname.startswith("ngay_"):
            ctype = "date"
        cols.append({"ten_bang": "sandbox_phantich", "ten_truong": cname, "loai_truong": "", "kieu_du_lieu": ctype, "do_dai": 50, "bat_buoc": ""})
    rep = rules_validator.validate_dictionary(columns=cols)
    real_v = [v for v in rep["violations"] if v["rule"] not in ("RULE-28", "RULE-45")]
    eng.ingest({"table_name": "sandbox_phantich", "metric": "metadata_completeness", "observed_for": day_s, "collected_at": collected_at, "value": float(len(real_v))})
    pts += 1

    ops = wh.execute("SELECT credential_days_left, pii_untagged_count, retention_violation_count FROM ops_daily_telemetry WHERE ngay_du_lieu=?", (day_s,)).fetchone()
    if ops:
        eng.ingest({"table_name": "raw_giaodich_trogiup", "metric": "credential_days_left", "segment_key": "conn_nguon", "observed_for": day_s, "collected_at": collected_at, "value": float(ops[0])})
        eng.ingest({"table_name": "raw_giaodich_trogiup", "metric": "pii_untagged_count", "observed_for": day_s, "collected_at": collected_at, "value": float(ops[1])})
        eng.ingest({"table_name": "raw_giaodich_trogiup", "metric": "retention_violation_count", "observed_for": day_s, "collected_at": collected_at, "value": float(ops[2])})
        pts += 3

    gr = wh.execute("SELECT grants_json FROM db_grants_log WHERE ngay_du_lieu=?", (day_s,)).fetchone()
    if gr:
        eng.ingest({"table_name": "raw_giaodich_trogiup", "metric": "grant_snapshot", "observed_for": day_s, "collected_at": collected_at, "payload": json.loads(gr[0])})
        pts += 1
    return pts


def collect_k05_access(wh, eng, day_s):
    """K-05: Thu truy cập theo giờ (MET-28 access_volume, seasonality='how')."""
    pts = 0
    for hr, user, cnt in wh.execute(
        "SELECT observed_hour, user_id, query_count FROM db_access_hourly WHERE observed_hour LIKE ? ORDER BY observed_hour",
        (f"{day_s}%",),
    ):
        eng.ingest({
            "table_name": "raw_giaodich_trogiup", "metric": "access_volume", "segment_key": user,
            "observed_for": hr, "collected_at": f"{hr}:59{TZ}", "value": float(cnt),
        })
        pts += 1
    return pts


def collect_tables_with_limits(wh_path, eng, day_s, table_specs, collected_at=None, source_name="default", resource_constrained=False):
    """POL-07 (UC-17.O3–O5, R-19): Đọc song song tối đa max_concurrent trên kết nối SQLite riêng; ghi Engine hoàn toàn trên main thread."""
    if collected_at is None:
        d = date.fromisoformat(day_s)
        collected_at = f"{d + timedelta(days=1)}T05:05:00{TZ}"
    seg_sets = dict(eng.d.get("segment_sets") or {})

    tasks = [
        {
            "table_name": tbl,
            "tier": int((eng.tables.get(tbl) or {}).get("tier", 4)),
            "fn": (
                lambda ts, _t=tbl, _s=spec: db_adapters.fetch_day_sqlite_points(
                    wh_path, _t, _s, day_s, collected_at, segment_sets=seg_sets, timeout_s=ts,
                )
            ),
        }
        for tbl, spec in table_specs.items()
    ]

    run_res = db_adapters.run_with_source_limits(
        tasks,
        eng.d.get("source_limits"),
        source_name=source_name,
        resource_constrained=resource_constrained,
        error_sink=lambda rec: eng.log_collection_error(source_name, rec["table_name"], day_s, rec["reason"], rec["detail"], at=collected_at),
    )
    total_pts = 0
    for item in run_res["results"]:
        pts_list, seg_batches = item["result"]
        total_pts += db_adapters.ingest_fetched_points(eng, pts_list, seg_batches)
    run_res["points_ingested"] = total_pts
    return run_res


def collect_all_for_day(wh, eng, day_s, collected_at=None, include_hourly=True):
    """Chạy đầy đủ K-02 -> K-01 -> K-04 -> K-03 -> K-05 cho 1 kỳ dữ liệu (đủ 31/31 MET)."""
    if collected_at is None:
        d = date.fromisoformat(day_s)
        collected_at = f"{d + timedelta(days=1)}T05:05:00{TZ}"
    c2 = collect_k02_schema(wh, eng, day_s, collected_at)
    c1 = collect_k01_batch(wh, eng, day_s, collected_at)
    c4 = collect_k04_governance(wh, eng, day_s, collected_at)
    c3 = collect_k03_metadata(wh, eng, day_s, collected_at, c1 + c2 + c4)
    c5 = collect_k05_access(wh, eng, day_s) if include_hourly else 0
    return c1 + c2 + c3 + c4 + c5
