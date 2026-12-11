"""Pha 2: thu metric K-01/K-02 từ SingleStore cho 1 kỳ dữ liệu. Chỉ số tổng hợp rời SingleStore, không kéo dữ liệu thô.

  pip install singlestoredb
  export S2_HOST=... S2_PORT=3306 S2_USER=... S2_PASSWORD=... S2_DB=... S2_RESOURCE_POOL=dq_monitor
  python collect_s2.py --date 2026-12-01 --dry-run     # in SQL, không kết nối
  python collect_s2.py --date 2026-12-01               # thu + ghi vào dq_ew.db, sau đó: python run.py replay

Metric không lấy từ bảng dữ liệu (job log, catalog, engine PII, MV_ACTIVITIES...) đẩy vào bằng `python run.py push <file.jsonl>` (K-05).
ponytail: chưa thu MET-02 row_count toàn bảng (COUNT(*) toàn bảng tốn kém), thêm khi chọn được nguồn thống kê hệ thống.
"""
import argparse
import json
import os
from datetime import datetime

import engine


def queries(table, spec):
    """Trả [(tên, sql)]; mọi sql nhận đúng 1 tham số %s = kỳ dữ liệu (trừ schema)."""
    t = f"{spec['schema']}.{table}"
    part = spec["partition_column"]
    sel = ["COUNT(*) AS n"]
    for c in spec.get("null_columns", []):
        sel.append(f"SUM(CASE WHEN {c} IS NULL OR {c} = '' THEN 1 ELSE 0 END) AS null__{c}")
    for c in spec.get("distinct_columns", []):
        sel.append(f"APPROX_COUNT_DISTINCT({c}) AS distinct__{c}")
    for c in spec.get("numeric_columns", []):
        sel += [f"AVG({c}) AS mean__{c}", f"APPROX_PERCENTILE({c}, 0.95) AS p95__{c}", f"MAX({c}) AS max__{c}", f"SUM({c}) AS sum__{c}"]
    if spec.get("key_column"):
        sel.append(f"COUNT(*) - APPROX_COUNT_DISTINCT({spec['key_column']}) AS dup_approx")
    q = [("agg", f"SELECT {', '.join(sel)} FROM {t} WHERE {part} = %s")]
    for c in list(spec.get("segment_columns", {})) + spec.get("category_columns", []):
        q.append((f"group__{c}", f"SELECT {c}, COUNT(*) FROM {t} WHERE {part} = %s GROUP BY {c}"))
    if spec.get("key_column"):  # chỉ chạy khi dup_approx > 0
        k = spec["key_column"]
        q.append(("dup_exact", f"SELECT COUNT(*) FROM (SELECT {k} FROM {t} WHERE {part} = %s GROUP BY {k} HAVING COUNT(*) > 1) x"))
    for rid, r in spec.get("rules", {}).items():
        q.append((f"rule__{rid}", r["sql"]))
    sync = spec.get("sync_fields")
    if sync:
        id_c = sync.get("id_col", "id_banghi")
        ev_c = sync.get("event_col", "sukien")
        ver_c = sync.get("version_col", "phienban")
        ts_c = sync.get("ts_col", "thoigian_capnhat")
        dt_c = sync.get("date_col", "ngay_capnhat")
        q.append(("sync_rules", (
            f"SELECT COUNT(*) AS total, "
            f"SUM(CASE WHEN {id_c} IS NULL OR {id_c} = '' THEN 1 ELSE 0 END) AS fail_id, "
            f"SUM(CASE WHEN {ev_c} NOT IN ('NEW','UPDATE','CANCEL') OR {ev_c} IS NULL THEN 1 ELSE 0 END) AS fail_event, "
            f"SUM(CASE WHEN {ver_c} IS NULL OR {ver_c} = 0 THEN 1 ELSE 0 END) AS fail_ver, "
            f"SUM(CASE WHEN {ts_c} IS NULL OR {ts_c} NOT RLIKE '^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}T[0-9]{{2}}:[0-9]{{2}}:[0-9]{{2}}$' THEN 1 ELSE 0 END) AS fail_ts, "
            f"SUM(CASE WHEN {dt_c} IS NULL THEN 1 ELSE 0 END) AS fail_date "
            f"FROM {t} WHERE {part} = %s"
        )))
    q.append(("schema", "SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE FROM information_schema.COLUMNS "
                        "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s"))
    q.append(("table_stats", "SELECT COALESCE(TABLE_ROWS, 0), COALESCE(DATA_LENGTH, 0) + COALESCE(INDEX_LENGTH, 0) "
                             "FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s"))
    q.append(("grants", "SELECT GRANTEE, PRIVILEGE_TYPE FROM information_schema.TABLE_PRIVILEGES "
                        "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s"))
    return q


def collect(eng, cur, table, spec, day, now):
    base = {"table_name": table, "observed_for": day, "collected_at": now}
    pts = 0

    def put(**p):
        nonlocal pts
        eng.ingest({**base, **p})
        pts += 1

    run = lambda sql, *a: (cur.execute(sql, a or (day,)), cur.fetchall())[1]
    q = dict(queries(table, spec))
    row = run(q["agg"])[0]
    names = [d[0] for d in cur.description]
    agg = dict(zip(names, row))
    n = float(agg["n"])
    put(metric="rows_inserted", value=n)
    for c in spec.get("null_columns", []):
        v = float(agg[f"null__{c}"] or 0)
        put(metric="null_rate", column_name=c, value=v / n if n else 0, numerator=v, denominator=n)
    for c in spec.get("distinct_columns", []):
        put(metric="distinct_approx", column_name=c, value=float(agg[f"distinct__{c}"] or 0))
    for c in spec.get("numeric_columns", []):
        for stat in ("mean", "p95", "max", "sum"):
            put(metric="numeric_profile", column_name=c, segment_key=stat, value=float(agg[f"{stat}__{c}"] or 0))
    for c, seg_set in spec.get("segment_columns", {}).items():
        eng.ingest_segments({**base, "column_name": c, "metric": "segment_row_count"},
                            {str(k): float(v) for k, v in run(q[f"group__{c}"])}, seg_set)
    for c in spec.get("category_columns", []):
        put(metric="category_distribution", column_name=c, payload={str(k): float(v) for k, v in run(q[f"group__{c}"])})
    if spec.get("key_column"):
        dup = float(run(q["dup_exact"])[0][0]) if agg["dup_approx"] and agg["dup_approx"] > 0 else 0.0
        put(metric="duplicate_count", column_name=spec["key_column"], value=dup)
    for rid, r in spec.get("rules", {}).items():
        fail, total = run(q[f"rule__{rid}"])[0]
        total = float(total or 0)
        put(metric="rule_fail_rate", column_name=r["column"], segment_key=rid,
            value=float(fail or 0) / total if total else 0, numerator=float(fail or 0), denominator=total)
    if "sync_rules" in q:
        sync = spec["sync_fields"]
        sr = run(q["sync_rules"])[0]
        stotal = float(sr[0] or 0)
        for idx, (code, col_key, default_col) in enumerate((
            ("SYNC-ID", "id_col", "id_banghi"),
            ("SYNC-EVENT", "event_col", "sukien"),
            ("SYNC-VER", "version_col", "phienban"),
            ("SYNC-TS", "ts_col", "thoigian_capnhat"),
            ("SYNC-DATE", "date_col", "ngay_capnhat"),
        ), start=1):
            fv = float(sr[idx] or 0)
            put(metric="rule_fail_rate", column_name=sync.get(col_key, default_col), segment_key=code,
                value=fv / stotal if stotal else 0, numerator=fv, denominator=stotal)
    cols = run(q["schema"], spec["schema"], table)
    put(metric="schema_snapshot", payload={c: f"{t}|{nl}" for c, t, nl in cols})
    stats = run(q["table_stats"], spec["schema"], table)
    if stats:
        put(metric="row_count", value=float(stats[0][0] or 0))
        put(metric="storage_bytes", value=float(stats[0][1] or 0))
    grants = run(q["grants"], spec["schema"], table)
    if grants:
        gmap = {}
        for grantee, priv in grants:
            gmap.setdefault(str(grantee), []).append(str(priv))
        put(metric="grant_snapshot", payload={k: ",".join(sorted(set(v))) for k, v in gmap.items()})
    return pts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True, help="kỳ dữ liệu YYYY-MM-DD")
    ap.add_argument("--db", default="dq_ew.db")
    ap.add_argument("--sources", default=str(engine.HERE / "sources.json"))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    sources = json.loads(open(a.sources, encoding="utf-8").read())
    sources = {k: v for k, v in sources.items() if not k.startswith("_")}
    if a.dry_run:
        for table, spec in sources.items():
            for name, sql in queries(table, spec):
                print(f"-- {table}.{name}\n{sql};\n")
        return
    import singlestoredb as s2
    conn = s2.connect(host=os.environ["S2_HOST"], port=int(os.environ.get("S2_PORT", 3306)), user=os.environ["S2_USER"],
                      password=os.environ["S2_PASSWORD"], database=os.environ["S2_DB"])
    cur = conn.cursor()
    if os.environ.get("S2_RESOURCE_POOL"):  # chạy trong resource pool riêng, có giới hạn
        cur.execute(f"SET resource_pool = {os.environ['S2_RESOURCE_POOL']}")
    eng = engine.Engine(a.db)
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    total = sum(collect(eng, cur, t, spec, a.date, now) for t, spec in sources.items())
    eng.ingest({"table_name": "_engine", "metric": "heartbeat", "segment_key": "collector",
                "observed_for": a.date, "collected_at": now, "value": total})
    eng.con.commit()
    print(f"Đã thu {total} điểm cho kỳ {a.date}")


if __name__ == "__main__":
    main()
