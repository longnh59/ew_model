"""CLI của PoC. Ví dụ:
  python run.py simulate --weeks 13 --inject all     # tạo lại dq_ew.db + ground_truth.csv
  python run.py replay --auto-label                   # đánh giá, mở/gom sự cố, ghi runs/<thời điểm>/
  python run.py incidents                             # liệt kê sự cố đang mở
  python run.py label 3 "đã sửa" --root-cause "..."   # đóng sự cố (lý do: đã sửa | báo động giả | thay đổi có chủ đích | không xử lý)
  python run.py report                                # ghi lại báo cáo sau khi gắn nhãn tay
  python run.py push points.jsonl                     # nạp metric từ hệ thống khác (K-05), mỗi dòng 1 điểm JSON
  python run.py replay --live                         # dữ liệu thật: áp settle window theo giờ hiện tại
"""
import argparse
import csv
import json
import os
from datetime import datetime

import catalog
import engine
import rules_validator
import simulate


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default="dq_ew.db")
    ap.add_argument("--runs", default="runs")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("simulate")
    s.add_argument("--weeks", type=int, default=13)
    s.add_argument("--inject", default="all", help="all | none | danh sách episode, vd 1,2,5")
    s.add_argument("--seed", type=int, default=42)
    r = sub.add_parser("replay")
    r.add_argument("--auto-label", action="store_true", help="chỉ cho dữ liệu giả lập: đóng sự cố theo ground truth")
    r.add_argument("--name", default="", help="hậu tố tên thư mục lần chạy")
    r.add_argument("--live", action="store_true", help="chỉ chốt điểm đã qua settle window tính từ bây giờ")
    pu = sub.add_parser("push")
    pu.add_argument("file", help="JSON lines: table_name, metric, observed_for, collected_at, value, [column_name, segment_key, numerator, denominator, payload]")
    lb = sub.add_parser("label")
    lb.add_argument("incident_id", type=int)
    lb.add_argument("reason", choices=engine.CLOSE_REASONS)
    lb.add_argument("--root-cause", default="")
    ak = sub.add_parser("ack")
    ak.add_argument("incident_id", type=int)
    ak.add_argument("--actor", default="")
    ak.add_argument("--note", default="")
    asg = sub.add_parser("assign")
    asg.add_argument("incident_id", type=int)
    asg.add_argument("assignee")
    asg.add_argument("--actor", default="")
    asg.add_argument("--note", default="")
    sg = sub.add_parser("suggest")
    sg.add_argument("table_name")
    sg.add_argument("--tier", type=int, default=1)
    vs = sub.add_parser("validate-sync")
    vs.add_argument("file", help="JSON lines chứa bản ghi có trường id_banghi, sukien, phienban, thoigian_capnhat, ngay_capnhat")
    sub.add_parser("incidents")
    sub.add_parser("report")
    a = ap.parse_args()

    if a.cmd == "simulate" and os.path.exists(a.db):
        os.remove(a.db)
    eng = engine.Engine(a.db)

    if a.cmd == "simulate":
        start = simulate.simulate(eng, a.weeks, a.inject, a.seed)
        with open("ground_truth.csv", "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["episode", "label", "start", "end"])
            w.writerows(eng.con.execute("SELECT * FROM ground_truth ORDER BY episode"))
        n = eng.con.execute("SELECT COUNT(*) FROM metric_point").fetchone()[0]
        print(f"Đã sinh {n} điểm từ {start} đến {simulate.END}; ground truth: ground_truth.csv")
    elif a.cmd == "replay":
        eng.replay(auto_label=a.auto_label, now=datetime.now().astimezone().isoformat() if a.live else None)
        out = eng.write_run(a.runs, a.name)
        s = eng.summary()
        print(f"Lần chạy: {out}")
        print(f"recall_episode={s['recall_episode']} precision={s['precision']} fp_fail_rate={s['fp_fail_rate']} "
              f"sự cố gốc={s['root_incidents']} con={s['child_incidents']} thông báo={s['notifications']}")
    elif a.cmd == "push":
        with open(a.file, encoding="utf-8") as f:
            n = sum(1 for line in f if line.strip() and eng.ingest(json.loads(line)))
        print(f"Đã nạp {n} điểm")
    elif a.cmd == "label":
        eng.close(a.incident_id, a.reason, a.root_cause)
        eng.con.commit()
        print(f"Đã đóng sự cố {a.incident_id}: {a.reason}")
    elif a.cmd == "ack":
        eng.ack(a.incident_id, a.actor, a.note)
        eng.con.commit()
        print(f"Đã tiếp nhận sự cố {a.incident_id}")
    elif a.cmd == "assign":
        eng.assign(a.incident_id, a.assignee, a.actor, a.note)
        eng.con.commit()
        print(f"Đã giao sự cố {a.incident_id} cho {a.assignee}")
    elif a.cmd == "suggest":
        adp = catalog.LocalCatalogAdapter(eng.cfg_dir)
        sugs = adp.suggest_monitors(a.table_name, a.tier, schema=simulate.SCHEMA_RAW, key_column="khoa",
                                    segment_column="ma_tinh", has_deadline=True)
        print(f"Gợi ý {len(sugs)} monitor cho {a.table_name} (Tier {a.tier}):")
        for m in sugs:
            print(f"  - {m['monitor_id']} ({m['met_id']} / {m['method']})")
    elif a.cmd == "validate-sync":
        with open(a.file, encoding="utf-8") as f:
            recs = [json.loads(line) for line in f if line.strip()]
        rep = rules_validator.validate_sync_records(recs)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    elif a.cmd == "incidents":
        for r in eng.con.execute("SELECT id, parent_id, table_name, priority, severity, status, assignee, opened_at, monitor_ids FROM incident WHERE status!=?", (engine.CLOSED,)):
            print(dict(r))
    elif a.cmd == "report":
        print(f"Báo cáo: {eng.write_run(a.runs, 'report')}")
    eng.con.commit()


if __name__ == "__main__":
    main()
