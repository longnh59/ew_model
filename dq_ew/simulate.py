"""Sinh chuỗi metric giả lập cho 7 bảng, kết thúc 30/11/2026 (thứ Hai), kèm ground truth.

ponytail: mỗi metric là một chuỗi độc lập; một episode chỉ làm lệch đúng các metric khai báo trong EPISODES,
không lan sang metric khác như dữ liệu thật. Đủ để kiểm tra phương pháp phát hiện, không đủ để kiểm tra tương quan.
"""
import random
from datetime import date, timedelta

TZ = "+07:00"
END = date(2026, 11, 30)
R, S, M, D, L, B = "raw_giao_dich", "stg_giao_dich", "mart_bao_cao_ngay", "dim_dvhc", "log_truy_cap", "sandbox_phan_tich"

# (id, mô tả, ngày bắt đầu, ngày kết thúc) — tính theo số ngày trước END (0 = END)
EPISODES = [
    (1, "LW-02 Lào Cai mất dữ liệu 7 kỳ", 20, 14),
    (2, "LW-06 null số định danh tăng vọt", 13, 13),
    (3, "LW-07 null số điện thoại tăng dần", 48, 0),
    (4, "LW-09 cơ cấu loại giao dịch đổi", 10, 10),
    (5, "LW-04 batch nạp trễ", 5, 5),
    (6, "SC đổi tên cột dia_chi ở nguồn", 30, 27),
    (7, "FR không nạp 1 kỳ", 40, 39),
    (8, "VO/DQ-03 nạp trùng", 35, 35),
    (9, "VO xóa 10 triệu hàng", 33, 33),
    (10, "VO-05 cập nhật hàng loạt", 32, 32),
    (11, "FR-03 event lag tăng", 31, 31),
    (12, "DI-02 số định danh khác nhau giảm", 26, 26),
    (13, "DI-03 so_tien sai đơn vị ×1000", 25, 25),
    (14, "VN mã ĐVHC hết hiệu lực", 24, 24),
    (15, "VN số định danh sai định dạng", 23, 23),
    (16, "VN lỗi Unicode / TCVN3", 22, 22),
    (17, "DQ-04 orphan mã ĐVHC", 21, 21),
    (18, "DQ-06 lệch đối soát tổng tiền", 19, 19),
    (19, "LW-10 join 1-1 nhân dòng", 18, 18),
    (20, "LW-10 bước lọc bỏ quá nhiều", 17, 17),
    (21, "LW-05 batch chậm dần", 41, 0),
    (22, "LP-01 job lỗi", 16, 16),
    (23, "OP-01 lỗi truy vấn tăng", 15, 15),
    (24, "LW-11 dung lượng tăng nhanh", 10, 0),
    (25, "OP-03 ingest lag tăng", 12, 12),
    (26, "OP-05 credential sắp hết hạn", 11, 0),
    (27, "OP-06 collector mất heartbeat", 11, 11),
    (28, "GV-01 bảng thiếu owner", 9, 9),
    (29, "GV-02 cột PII chưa gắn nhãn", 8, 8),
    (30, "GV-04 user đọc bất thường", 7, 7),
    (31, "GV-05 cấp quyền mới trên bảng PII", 6, 6),
    (32, "GV-06 bản ghi quá hạn lưu trữ", 4, 4),
    (33, "ML feature drift", 3, 3),
]

SCHEMA_RAW = {"khoa": "BIGINT", "so_dinh_danh": "VARCHAR(12)", "ho_ten": "VARCHAR(200)", "so_dien_thoai": "VARCHAR(15)",
              "dia_chi": "VARCHAR(500)", "ma_dvhc": "VARCHAR(10)", "ma_tinh": "VARCHAR(5)", "so_tien": "DECIMAL(18,2)",
              "loai_giao_dich": "VARCHAR(30)", "ngay_du_lieu": "DATE"}
SCHEMA_OTHER = {"khoa": "BIGINT", "ma_dvhc": "VARCHAR(10)", "dia_chi": "VARCHAR(500)", "so_tien": "DECIMAL(18,2)"}


def ts(day, hh, mm, plus_days=0):
    return f"{day + timedelta(days=plus_days)}T{hh:02d}:{mm:02d}:00{TZ}"


def simulate(eng, weeks=13, inject="all", seed=42):
    rnd = random.Random(seed)
    g = lambda sd: rnd.gauss(0, sd)
    n_days = weeks * 7
    start = END - timedelta(days=n_days - 1)
    active = {e[0] for e in EPISODES} if inject == "all" else set() if inject == "none" else {int(x) for x in str(inject).split(",")}
    eps = {e[0]: e for e in EPISODES if e[0] in active and e[2] < n_days}

    def on(eid, day):
        e = eps.get(eid)
        return eid if e and END - timedelta(days=e[2]) <= day <= END - timedelta(days=e[3]) else 0

    for eid, label, a, b in eps.values():
        eng.con.execute("INSERT INTO ground_truth VALUES(?,?,?,?)",
                        (eid, label, str(END - timedelta(days=a)), str(END - timedelta(days=b)) + ("T14:00" if eid == 30 else "")))

    provinces = eng.d["segment_sets"]["tinh"]
    w = {p: rnd.uniform(0.5, 1.5) for p in provinces if p != "Lào Cai"}
    tot_w = sum(w.values())
    weights = {p: (1 - 1.83 / 126) * v / tot_w for p, v in w.items()} | {"Lào Cai": 1.83 / 126}
    cum = {R: 9.0e9, L: 2.0e8}
    storage = 1.0e12

    def put(table, metric, day, value, hh=5, mm=52, column="", segment="", inj=0, **kw):
        eng.ingest({"table_name": table, "column_name": column, "metric": metric, "segment_key": segment,
                    "observed_for": str(day), "collected_at": ts(day, hh, mm, 1), "value": value, "injected": inj, **kw})

    for i in range(n_days):
        day = start + timedelta(days=i)
        vf = 0.6 if day.weekday() == 6 else 1.0
        if str(day) in eng.holidays:
            vf *= 0.3
        rows = 126e6 * vf * (1 + g(0.015))

        # --- schema (K-02/K-03), thu trước các metric khác ---
        renamed = on(6, day)
        raw_schema = {("dia_chi_thuong_tru" if renamed and END - day > timedelta(days=27) and k == "dia_chi" else k): v for k, v in SCHEMA_RAW.items()}
        put(R, "schema_snapshot", day, None, 5, 30, inj=renamed, payload=raw_schema)
        for t in (S, D, B):
            put(t, "schema_snapshot", day, None, 5, 30, payload=SCHEMA_OTHER)

        # --- khối lượng ---
        seg = {p: rows * wt * (1 + g(0.02)) for p, wt in weights.items()}
        lao = on(1, day)
        if lao:
            rows -= seg.pop("Lào Cai")  # tổng giảm ~1,5%: không được đánh dấu lỗi, kỳ vọng không báo
        eng.ingest_segments({"table_name": R, "column_name": "ma_tinh", "metric": "segment_row_count",
                             "observed_for": str(day), "collected_at": ts(day, 5, 52, 1)}, seg, "tinh",
                            injected={"Lào Cai": lao} if lao else None)
        dup = on(8, day)
        inserted = rows * (2 if dup else 1)
        put(R, "rows_inserted", day, inserted, inj=dup)
        dele = on(9, day)
        cum[R] += inserted - (10e6 if dele else 0)
        put(R, "row_count", day, cum[R], 6, 0, inj=dup or dele)
        cum[L] += 5e6 * vf * (1 + g(0.03))
        put(L, "row_count", day, cum[L], 6, 0)
        e = on(10, day)
        put(S, "rows_changed", day, 2e6 * vf * (1 + g(0.05)) * (20 if e else 1), inj=e)

        # --- độ kịp thời ---
        nl = on(7, day)
        first_nl = nl and day == END - timedelta(days=40)
        put(R, "hours_since_last_load", day, 25.3 if first_nl else 1.3 + g(0.1), 6, 0, inj=nl if first_nl else 0)
        put(R, "load_interval", day, 48.0 if nl and not first_nl else 24 + g(0.15), 6, 0, inj=nl if nl and not first_nl else 0)
        put(R, "missing_periods", day, 1 if first_nl else 0, 6, 0, inj=nl if first_nl else 0)
        put(B, "hours_since_last_load", day, 1.5 + g(0.1), 6, 0)
        e = on(11, day)
        put(R, "event_lag", day, 300 * (1 + g(0.05)) * (5 if e else 1), 6, 0, inj=e)

        # --- null, distinct, profile ---
        e = on(2, day)
        nr = 0.073 if e else 0.02 * (1 + g(0.05))
        put(R, "null_rate", day, nr, column="so_dinh_danh", numerator=nr * rows, denominator=rows, inj=e)
        e = on(3, day)
        drift = 0.0004 * (48 - (END - day).days) / 7 if e else 0
        nr = 0.05 * (1 + g(0.03)) + drift
        put(R, "null_rate", day, nr, column="so_dien_thoai", numerator=nr * rows, denominator=rows, inj=e)
        e = on(6, day) if (END - day).days > 27 else 0
        nr = 0.35 if e else 0.01 * (1 + g(0.05))
        put(S, "null_rate", day, nr, column="dia_chi", numerator=nr * rows, denominator=rows, inj=e)
        put(B, "null_rate", day, 0.02 * (1 + g(0.05)), column="so_dinh_danh", numerator=2e4, denominator=1e6)
        e = on(12, day)
        put(R, "distinct_approx", day, 0.9 * rows * (1 + g(0.01)) * (0.5 if e else 1), column="so_dinh_danh", inj=e)
        e = on(13, day)
        k = 1000 if e else 1
        mean = 2.5e6 * (1 + g(0.02)) * k
        for stat, v in (("mean", mean), ("p95", 9e6 * (1 + g(0.02)) * k), ("max", 5e9 * (1 + g(0.05)) * k), ("sum", mean * rows)):
            put(R, "numeric_profile", day, v, column="so_tien", segment=stat, inj=e)
        e = on(4, day)
        mix = {"chuyen_khoan": 0.45, "rut_tien": 0.35, "thanh_toan": 0.20} if e else {"chuyen_khoan": 0.6, "rut_tien": 0.3, "thanh_toan": 0.1}
        put(R, "category_distribution", day, None, column="loai_giao_dich", inj=e,
            payload={c: rows * s * (1 + g(0.01)) for c, s in mix.items()})

        # --- quy tắc nghiệp vụ, đặc thù VN ---
        for rid, col, base, eid, bad in (("VN-DVHC", "ma_dvhc", 0.0005, 14, 0.03), ("VN-CCCD", "so_dinh_danh", 0.001, 15, 0.02),
                                         ("VN-UNICODE", "ho_ten", 0.0002, 16, 0.015)):
            e = on(eid, day)
            v = bad if e else base * (1 + g(0.1))
            put(R, "rule_fail_rate", day, v, column=col, segment=rid, numerator=v * rows, denominator=rows, inj=e)
        e = on(8, day)
        put(R, "duplicate_count", day, rows if e else 0, column="khoa", inj=e)
        e = on(17, day)
        v = 0.02 if e else 0.0001 * (1 + g(0.2))
        put(S, "orphan_rate", day, v, column="ma_dvhc", numerator=v * rows, denominator=rows, inj=e)
        e = on(18, day)
        put(M, "recon_diff", day, 0.03 if e else g(0.0005), 6, 10, column="so_tien", inj=e)

        # --- luồng, pipeline ---
        e = on(19, day)
        put(S, "join_ratio", day, 3.0 if e else 1.0, segment="join_dvhc", inj=e)
        e = on(20, day)
        put(S, "join_ratio", day, 0.6 if e else 0.97 * (1 + g(0.005)), segment="filter_hop_le", inj=e)
        e = on(21, day)
        slow = 1 + 0.03 * (41 - (END - day).days) / 7 if e else 1
        put(R, "job_runtime", day, 15000 * vf * (1 + g(0.03)) * slow, inj=e)
        e = on(22, day)
        put(R, "job_status", day, 0 if e else 1, inj=e)
        put(S, "job_status", day, 1)

        # --- vận hành ---
        e = on(23, day)
        put(R, "failure_count", day, 20 * (1 + g(0.15)) * (10 if e else 1), 6, 5, inj=e)
        e = on(24, day)
        storage += 2e9 + (7e10 if e else 0)
        put(R, "storage_bytes", day, storage + g(1e8), 6, 5, inj=e)
        e = on(25, day)
        put(R, "ingest_lag", day, 7200 if e else 600 * (1 + g(0.1)), 6, 5, inj=e)
        e = on(26, day)
        put(R, "credential_days_left", day, (END - day).days + 2 + (0 if 26 in eps else 60), 6, 5, segment="conn_nguon", inj=e)
        e = on(27, day)
        put("_engine", "heartbeat", day, 0 if e else 1, 6, 5, segment="collector", inj=e)

        # --- quản trị ---
        e = on(28, day)
        put(B, "metadata_completeness", day, 2 if e else 0, 6, 0, inj=e)
        e = on(29, day)
        put(B, "pii_untagged_count", day, 1 if e else 0, 6, 0, inj=e)
        put(R, "pii_untagged_count", day, 0, 6, 0)
        grant = {"role_bao_cao": "SELECT", "role_etl": "INSERT,SELECT"}
        if 31 in eps and END - day <= timedelta(days=6):
            grant["role_sandbox"] = "SELECT"
        put(R, "grant_snapshot", day, None, 6, 0, inj=on(31, day), payload=grant)
        e = on(32, day)
        put(R, "retention_violation_count", day, 1200 if e else 0, 6, 0, inj=e)
        e = on(33, day)
        dist = {"<18": 5, "18-35": 25, "35-60": 45, ">60": 25} if e else {"<18": 5, "18-35": 40, "35-60": 40, ">60": 15}
        put(M, "feature_profile", day, None, 6, 10, column="nhom_tuoi", segment="dist", inj=e,
            payload={k: v * 1e4 * (1 + g(0.01)) for k, v in dist.items()})
        put(M, "feature_profile", day, 2.5e6 * (1 + g(0.02)) * (1.5 if e else 1), 6, 10, column="so_tien_tb", segment="mean", inj=e)

        # --- truy cập theo giờ (MET-28) ---
        e = on(30, day)
        for h in range(24):
            base = 500 if 8 <= h <= 17 else 50
            for u, scale in (("u01", 1.0), ("u02", 0.6), ("u03", 1.4)):
                spike = e and u == "u02" and h == 14
                eng.ingest({"table_name": R, "metric": "access_volume", "segment_key": u,
                            "observed_for": f"{day}T{h:02d}:00", "collected_at": f"{day}T{h:02d}:59:00{TZ}",
                            "value": base * scale * vf * (1 + g(0.07)) * (50 if spike else 1),
                            "injected": e if spike else 0})

        # --- tiến độ nạp trong đêm (LW-04), đo mỗi 20 phút ---
        e = on(5, day)
        night = day + timedelta(days=1)
        if e:  # ví dụ 1: bắt đầu 01:10; 8.400 hàng/s đến 02:00, 6.700 đến 03:00, sau đó 7.100
            t0, speed = 70, lambda m: 8400 if m < 120 else 6700 if m < 180 else 7100
        else:
            r0 = 8400 * (1 + g(0.01))
            t0, speed = 20, lambda m, r0=r0: r0  # ngày thường xong ~04:30, cách hạn 30 phút
        loaded, m = 0.0, t0
        while loaded < inserted:
            step = [speed(x) for x in range(m, m + 20)]
            loaded = min(inserted, loaded + 60 * sum(step))
            m += 20
            eng.ingest({"table_name": R, "metric": "load_progress", "observed_for": str(day),
                        "collected_at": f"{night}T{m // 60:02d}:{m % 60:02d}:00{TZ}", "value": loaded,
                        "payload": {"rate": sum(step) / 20}, "injected": e or dup})  # nạp trùng ×2 cũng làm batch trễ
    eng.con.commit()
    return start
