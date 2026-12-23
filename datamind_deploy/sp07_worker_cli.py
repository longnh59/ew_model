"""SP-07 (Agent 7): Điểm khởi chạy tách biệt cho tiến trình Scheduler và Outbox Worker (Docker / Linux systemd).

Chạy độc lập với web service (om_workspace_server.py), dùng chung state DB & cấu hình từ Configuration Center,
ghi log JSON có cấu trúc và dừng an toàn khi nhận SIGTERM/SIGINT.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import om_spm05_service
import om_workspace_server
import sp06_ops_worker


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SP-07 Dedicated Scheduler / Outbox Worker CLI")
    parser.add_argument("--role", choices=("scheduler", "outbox-worker"), required=True)
    parser.add_argument("--db-dir", default=os.environ.get("DQ_STATE_DIR", "/var/lib/dq_ew"))
    parser.add_argument("--interval-s", type=float, default=float(os.environ.get("DQ_WORKER_INTERVAL_S", "30")))
    parser.add_argument("--production-mode", action="store_true")
    parser.add_argument("--allow-local-sqlite", action="store_true")
    parser.add_argument("--worker-id", default=os.environ.get("DQ_WORKER_ID", ""))
    parser.add_argument("--once", action="store_true", help="Chạy đúng 1 chu kỳ rồi thoát (phục vụ kiểm thử & cron)")
    args = parser.parse_args(argv)

    log = sp06_ops_worker.configure_json_logging(f"sp07_{args.role.replace('-', '_')}")
    ddir = Path(args.db_dir)
    ddir.mkdir(parents=True, exist_ok=True)
    db_path = str(ddir / "spm05_demo.db")
    eff_wid = args.worker_id or f"sp08-{args.role}"

    rest_cat = om_workspace_server.build_production_om_catalog(sync_on_startup=True) if args.production_mode else None
    svc = om_spm05_service.SPM05OperatorService(
        db_path=db_path,
        production_mode=args.production_mode,
        rest_iam_catalog=rest_cat,
        allow_local_sqlite_in_prod=args.allow_local_sqlite,
        worker_id=eff_wid,
    )
    if rest_cat is not None and rest_cat.last_synced_at is not None:
        svc._refresh_fixture_from_rest_catalog()

    stop_flag = {"stop": False}

    def _handle_sig(_signum, _frame):
        stop_flag["stop"] = True
        log.info("Nhận tín hiệu dừng tiến trình %s", args.role)

    signal.signal(signal.SIGINT, _handle_sig)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_sig)

    try:
        while not stop_flag["stop"]:
            if args.role == "scheduler":
                res = svc.scheduler.run_cycle(trigger_type="scheduled", actor_id=eff_wid)
                esc = svc.sla_engine.check_and_escalate(actor_id=eff_wid)
                log.info("Hoàn tất chu kỳ scheduler: %s", json.dumps({"status": res.get("status"), "executed": res.get("executed_count", 0), "escalated": esc.get("escalated_count", 0)}, ensure_ascii=False))
            else:
                svc.scheduler.lease_mgr.record_worker_heartbeat(eff_wid, role="outbox-worker", status="RUNNING")
                res = svc.scheduler.outbox_worker.run_drain_cycle(max_batch=20)
                svc.scheduler.lease_mgr.record_worker_heartbeat(eff_wid, role="outbox-worker", status="IDLE", inc_processed=int(res.get("processed", 0)))
                log.info("Hoàn tất chu kỳ outbox-worker: %s", json.dumps({"status": res.get("status"), "processed": res.get("processed", 0)}, ensure_ascii=False))
            if args.once:
                break
            time.sleep(max(1.0, float(args.interval_s)))
    finally:
        svc.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
