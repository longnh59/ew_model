"""Bộ lập lịch chạy thực tế theo đúng chu kỳ K-01..K-06 của plan trên máy cục bộ.

Chế độ chạy:
  python scheduler.py --mode backfill --days 60      # Dựng warehouse.db 60 ngày + ETL 6 tầng + K-06 + replay
  python scheduler.py --mode daily [--slow-batch]    # Chạy 1 kỳ nạp hằng ngày (ETL + K-01/K-02/K-03/K-04 + replay)
  python scheduler.py --mode k03                     # Chu kỳ K-03: kiểm tra metadata & heartbeat định kỳ theo giờ
  python scheduler.py --mode k04                     # Chu kỳ K-04: kiểm tra quản trị & Bộ quy tắc hằng ngày
"""
import argparse
import json
import os
import random
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
ROOT = LAB_DIR.parent
sys.path.insert(0, str(ROOT / "dq_ew"))
sys.path.insert(0, str(LAB_DIR))

import collect_local
import engine
import warehouse_etl

WH_DB = LAB_DIR / "warehouse.db"
MET_DB = LAB_DIR / "metrics.db"
CFG_DIR = LAB_DIR / "config"
RUNS_DIR = LAB_DIR / "runs"
LOG_FILE = LAB_DIR / "scheduler_log.jsonl"
TZ = "+07:00"


def log_event(mode, info):
    rec = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "mode": mode, **info}
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def run_backfill(days=60, seed=42, end_date=None):
    for p in (WH_DB, MET_DB):
        if p.exists():
            os.remove(p)
    wh = warehouse_etl.init_warehouse(WH_DB)
    eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
    rnd = random.Random(seed)
    end_d = date.fromisoformat(end_date) if end_date else (date.today() - timedelta(days=1))
    start_d = end_d - timedelta(days=days - 1)

    total_pts = 0
    for i in range(days):
        day = start_d + timedelta(days=i)
        days_before_end = (end_d - day).days
        fault = warehouse_etl.LIVE_FAULT_PLAN.get(days_before_end)
        drift_elapsed = (21 - days_before_end) if days_before_end <= 21 else 0
        rows = warehouse_etl.generate_day_source_rows(day, rnd, eng.holidays, fault=fault, drift_days_elapsed=drift_elapsed)
        warehouse_etl.run_day_etl(wh, day, rows, fault=fault)
        total_pts += collect_local.collect_all_for_day(wh, eng, str(day))

    eng.con.commit()
    eng.replay(auto_label=False)
    out = eng.write_run(RUNS_DIR, "backfill")

    # Thống kê bản ghi thực tế trong warehouse.db
    table_counts = {}
    for tbl in ("dm_tinh", "dm_dvhc", "dm_loai_giaodich", "src_hoso_trogiup", "raw_giaodich_trogiup",
                "stg_giaodich_trogiup", "core_congdan_huong", "core_chitiet_chitra",
                "fct_chitra_ngay", "rpt_tonghop_tinh_ngay", "ml_feature_congdan", "sandbox_phantich", "etl_job_log"):
        table_counts[tbl] = wh.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]

    s = eng.summary()
    info = {
        "range": f"{start_d}..{end_d}",
        "total_warehouse_rows": sum(table_counts.values()),
        "table_counts": table_counts,
        "metric_points": total_pts,
        "root_incidents": s["root_incidents"],
        "child_incidents": s["child_incidents"],
        "notifications": s["notifications"],
        "run_dir": str(out),
    }
    log_event("backfill", info)
    print(f"[BACKFILL] Hoàn tất {days} ngày ({start_d} .. {end_d})")
    print(f"  Tổng bản ghi thật trong warehouse.db: {info['total_warehouse_rows']:,}")
    for k, v in table_counts.items():
        print(f"    - {k:24s}: {v:,}")
    print(f"  Tổng điểm metric SQL thu được: {total_pts:,}")
    print(f"  Sự cố gốc: {s['root_incidents']} | Sự cố con (gom theo lineage 6 tầng): {s['child_incidents']} | Thông báo: {s['notifications']}")
    print(f"  Báo cáo & Dashboard: {out}")
    return info


def run_daily(day_s=None, fault=None, slow_batch=False):
    wh = warehouse_etl.init_warehouse(WH_DB)
    eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
    day = date.fromisoformat(day_s) if day_s else date.today()
    day_s = str(day)
    rnd = random.Random(int(day.strftime("%Y%m%d")))
    rows = warehouse_etl.generate_day_source_rows(day, rnd, eng.holidays, fault=fault)

    # Nếu bật --slow-batch: ghi các mốc load_progress giữa batch (LW-04 ETA) trước khi batch kết thúc
    if slow_batch:
        night = day + timedelta(days=1)
        expected = len(rows)
        for hhmm, pct, rate in (("01:30", 0.10, 0.08), ("02:30", 0.30, 0.07), ("03:30", 0.50, 0.075)):
            eng.ingest({
                "table_name": "raw_giaodich_trogiup", "metric": "load_progress",
                "observed_for": day_s, "collected_at": f"{night}T{hhmm}:00{TZ}",
                "value": expected * pct, "payload": {"rate": rate, "expected_total": float(expected)},
            })

    counts = warehouse_etl.run_day_etl(wh, day, rows, fault=fault)
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    pts = collect_local.collect_all_for_day(wh, eng, day_s, collected_at=now_iso)
    eng.con.commit()
    eng.replay(auto_label=False)
    out = eng.write_run(RUNS_DIR, f"daily-{day_s}")

    # Kiểm tra bất thường đa chiều ML #2 trên tầng nguồn Tier 1
    mv = eng.check_multivariate("src_hoso_trogiup", day_s)
    s = eng.summary()
    info = {
        "day": day_s, "fault": fault, "slow_batch": slow_batch,
        "etl_counts": counts, "metric_points": pts,
        "root_incidents": s["root_incidents"], "child_incidents": s["child_incidents"],
        "multivariate_src": mv.get("status"), "run_dir": str(out),
    }
    log_event("daily", info)
    print(f"[DAILY {day_s}] ETL={counts} | metric_pts={pts} | root={s['root_incidents']} child={s['child_incidents']} | ML-multivariate={mv.get('status')}")
    print(f"  Dashboard cập nhật tại: {out / 'dashboard.html'}")
    return info


def run_k03():
    wh = sqlite3.connect(WH_DB)
    eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
    day_s = str(date.today())
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    total_rows = wh.execute("SELECT COUNT(*) FROM raw_giaodich_trogiup").fetchone()[0]
    collect_local.collect_k03_metadata(wh, eng, day_s, now_iso, 1)
    eng.con.commit()
    eng.replay(auto_label=False)
    info = {"day": day_s, "raw_total_rows": total_rows, "heartbeat": "OK"}
    log_event("k03", info)
    print(f"[K-03 {now_iso}] Heartbeat OK | raw_giaodich_trogiup total_rows={total_rows:,}")
    return info


def run_k04():
    wh = sqlite3.connect(WH_DB)
    eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
    day_s = str(date.today())
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    collect_local.collect_k04_governance(wh, eng, day_s, now_iso)
    eng.con.commit()
    eng.replay(auto_label=False)
    info = {"day": day_s, "governance": "OK"}
    log_event("k04", info)
    print(f"[K-04 {now_iso}] Governance & Rulebook audit OK cho kỳ {day_s}")
    return info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["backfill", "daily", "k03", "k04"], required=True)
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--date", default=None)
    ap.add_argument("--fault", default=None)
    ap.add_argument("--slow-batch", action="store_true")
    a = ap.parse_args()
    if a.mode == "backfill":
        run_backfill(days=a.days, end_date=a.date)
    elif a.mode == "daily":
        run_daily(day_s=a.date, fault=a.fault, slow_batch=a.slow_batch)
    elif a.mode == "k03":
        run_k03()
    elif a.mode == "k04":
        run_k04()


if __name__ == "__main__":
    main()
