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

import db_adapters
import engine


def queries(table, spec):
    """SIM-03: Ủy quyền sinh SQL push-down SingleStore/MySQL cho db_adapters.build_queries."""
    return list(db_adapters.build_queries("mysql_singlestore", table, spec).items())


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
    try:
        import singlestoredb as s2
    except ImportError as exc:
        raise RuntimeError(
            "Thiếu driver 'singlestoredb'. Cài đặt bằng: pip install singlestoredb"
        ) from exc
    eng = engine.Engine(a.db)
    limits = db_adapters.resolve_source_limits(eng.d.get("source_limits"), os.environ.get("S2_SOURCE_NAME", "default"))
    timeout_s = max(1, int(limits["statement_timeout_s"]))
    adp = db_adapters.get_adapter("mysql_singlestore")
    conn = s2.connect(host=os.environ["S2_HOST"], port=int(os.environ.get("S2_PORT", 3306)), user=os.environ["S2_USER"],
                      password=os.environ["S2_PASSWORD"], database=os.environ["S2_DB"],
                      **adp.driver_timeout_kwargs(timeout_s))
    try:
        cur = conn.cursor()
        pool = (os.environ.get("S2_RESOURCE_POOL") or "").strip()
        if pool:  # chạy trong resource pool riêng, có giới hạn (R-05, R-06, UC-17.O1)
            import re
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", pool):
                raise ValueError(f"S2_RESOURCE_POOL không hợp lệ: {pool!r}")
            cur.execute(f"SET resource_pool = {adp.qid(pool)}")
        tsql = adp.statement_timeout_sql(timeout_s)
        if tsql:
            cur.execute(tsql)
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        source_name = os.environ.get("S2_SOURCE_NAME", "default")
        constrained = os.environ.get("DQ_RESOURCE_CONSTRAINED", "0").strip() in ("1", "true", "yes")
        tasks = [
            {
                "table_name": t,
                "tier": int((eng.tables.get(t) or {}).get("tier", 4)),
                "fn": (lambda _ts, _t=t, _s=spec: collect(eng, cur, _t, _s, a.date, now)),
            }
            for t, spec in sources.items()
        ]
        # Một cursor SingleStore không thread-safe -> chạy tuần tự theo thứ tự Tier nhưng vẫn tôn trọng timeout & skip Tier 4
        single_limits = {"default": {**limits, "max_concurrent": 1}}
        run_res = db_adapters.run_with_source_limits(
            tasks, single_limits, source_name="default", resource_constrained=constrained,
            error_sink=lambda rec: eng.log_collection_error(source_name, rec["table_name"], a.date, rec["reason"], rec["detail"], at=now),
        )
        total = sum(int(r["result"] or 0) for r in run_res["results"])
        eng.ingest({"table_name": "_engine", "metric": "heartbeat", "segment_key": "collector",
                    "observed_for": a.date, "collected_at": now, "value": total})
        eng.con.commit()
        print(f"Đã thu {total} điểm cho kỳ {a.date}")
    finally:
        eng.con.close()
        conn.close()


if __name__ == "__main__":
    main()
