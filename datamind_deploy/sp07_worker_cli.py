"""SP-07 & SP-12 (F-92/F-93): Điểm khởi chạy dùng chung cho Scheduler và Outbox Worker (Docker / Linux systemd).

Cải tiến bắt buộc SP-12:
- F-92: Cấm viết tắt tham số CLI (`allow_abbrev=False`), chuẩn hóa `--role outbox-worker` & `--interval-s`.
- F-93: Dùng chung `resolve_shared_runtime_config` giữa web, scheduler và outbox-worker:
  - Tôn trọng `EW_PRODUCTION_MODE=true` và `EW_STORAGE_BACKEND=postgresql` từ môi trường lẫn cờ CLI.
  - TUYỆT ĐỐI KHÔNG tạo `spm05_demo.db` ngoài chế độ demo.
  - Production thiếu `DQ_PG_DSN` hoặc chọn SQLite khi chưa bật `--allow-local-sqlite` -> FAIL-CLOSED (`RuntimeError`).
  - Kiểm tra quyền thư mục trạng thái & cung cấp `check_role_readiness(role)` riêng cho web, scheduler, outbox-worker (`--readiness-check`).
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import sys
import time
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import om_spm05_service
import om_workspace_server
import sp06_ops_worker


def _env_truthy(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


def resolve_shared_runtime_config(
    *,
    production_mode_flag: bool = False,
    allow_local_sqlite: bool = False,
    db_dir: str | None = None,
    pg_dsn: str | None = None,
) -> dict[str, Any]:
    """F-93: Hợp nhất cấu hình runtime cho web, scheduler và outbox-worker (không tạo demo DB ở production!)."""
    prod_mode = bool(production_mode_flag or _env_truthy("EW_PRODUCTION_MODE", False))
    env_backend = str(os.environ.get("EW_STORAGE_BACKEND") or ("postgresql" if prod_mode else "sqlite")).strip().lower()
    eff_dsn = (pg_dsn if pg_dsn is not None else os.environ.get("DQ_PG_DSN", "")).strip()
    eff_state_dir = str(
        db_dir
        or os.environ.get("EW_DATA_DIR")
        or os.environ.get("DQ_STATE_DIR")
        or "/var/lib/ew_model"
    ).strip()

    # Chỉ tạo đường dẫn SQLite khi chạy chế độ demo HOẶC bật cờ kiểm thử cục bộ rõ ràng
    if prod_mode and not allow_local_sqlite:
        sqlite_db_path = None
        storage_backend = env_backend or "postgresql"
    elif prod_mode and allow_local_sqlite:
        sqlite_db_path = str(Path(eff_state_dir) / "ew_prod_local.db")
        storage_backend = "sqlite"
    else:
        sqlite_db_path = str(Path(eff_state_dir) / "spm05_demo.db")
        storage_backend = "sqlite"

    return {
        "production_mode": prod_mode,
        "storage_backend": storage_backend,
        "pg_dsn_configured": bool(eff_dsn),
        "pg_dsn": eff_dsn,
        "state_dir": eff_state_dir,
        "sqlite_db_path": sqlite_db_path,
        "allow_local_sqlite": bool(allow_local_sqlite),
        "timezone": os.environ.get("TZ", "Asia/Ho_Chi_Minh"),
    }


def validate_runtime_config_fail_closed(cfg: dict[str, Any]) -> list[str]:
    """Kiểm tra tính hợp lệ runtime — trả danh sách lỗi chặn khởi động (fail-closed) cho Production."""
    errors: list[str] = []
    if cfg["production_mode"] and not cfg["allow_local_sqlite"]:
        if cfg["storage_backend"] != "postgresql":
            errors.append(
                f"F-93: Chế độ production yêu cầu EW_STORAGE_BACKEND=postgresql (hiện tại='{cfg['storage_backend']}')."
            )
        if not cfg["pg_dsn_configured"]:
            errors.append(
                "F-93: Chế độ production bắt buộc cấu hình DQ_PG_DSN hợp lệ — từ chối fallback SQLite demo."
            )
    state_p = Path(cfg["state_dir"])
    if state_p.exists() and not os.access(str(state_p), os.R_OK | os.W_OK):
        errors.append(f"Thư mục trạng thái '{cfg['state_dir']}' không có quyền đọc/ghi cho service user hiện tại.")
    return errors


def check_role_readiness(
    role: str,
    *,
    production_mode_flag: bool = False,
    allow_local_sqlite: bool = False,
    db_dir: str | None = None,
) -> dict[str, Any]:
    """F-93: Kiểm tra readiness riêng biệt cho từng vai trò (`web`, `scheduler`, `outbox-worker`)."""
    if role not in ("web", "scheduler", "outbox-worker"):
        raise ValueError(f"Vai trò readiness không hợp lệ: {role}")
    cfg = resolve_shared_runtime_config(
        production_mode_flag=production_mode_flag,
        allow_local_sqlite=allow_local_sqlite,
        db_dir=db_dir,
    )
    errors = validate_runtime_config_fail_closed(cfg)
    checks: dict[str, Any] = {
        "config_valid": len(errors) == 0,
        "production_mode": cfg["production_mode"],
        "storage_backend": cfg["storage_backend"],
        "pg_dsn_configured": cfg["pg_dsn_configured"],
        "state_dir": cfg["state_dir"],
        "demo_db_forbidden": cfg["production_mode"] and cfg["sqlite_db_path"] is None,
    }
    if role == "web":
        checks["bind_port"] = int(os.environ.get("EW_WEB_PORT", "8766"))
    elif role == "scheduler":
        checks["interval_s"] = float(os.environ.get("EW_SCHEDULER_INTERVAL_S", os.environ.get("DQ_WORKER_INTERVAL_S", "300")))
    elif role == "outbox-worker":
        checks["interval_s"] = float(os.environ.get("EW_OUTBOX_INTERVAL_S", os.environ.get("DQ_WORKER_INTERVAL_S", "15")))
        checks["dry_run"] = _env_truthy("EW_NOTIFICATION_DRY_RUN", True)

    return {
        "role": role,
        "ready": len(errors) == 0,
        "status": "READY" if len(errors) == 0 else "NOT_READY",
        "errors": errors,
        "checks": checks,
    }


def build_arg_parser() -> argparse.ArgumentParser:
    """F-92: Parser chuẩn với allow_abbrev=False để bắt mọi cờ viết tắt sai như --interval."""
    parser = argparse.ArgumentParser(
        description="SP-07/SP-12 Dedicated Scheduler / Outbox Worker CLI",
        allow_abbrev=False,
    )
    parser.add_argument("--role", choices=("scheduler", "outbox-worker"), required=True)
    parser.add_argument("--db-dir", default=None)
    parser.add_argument("--interval-s", type=float, default=float(os.environ.get("DQ_WORKER_INTERVAL_S", "30")))
    parser.add_argument("--production-mode", action="store_true")
    parser.add_argument("--allow-local-sqlite", action="store_true")
    parser.add_argument("--worker-id", default=os.environ.get("DQ_WORKER_ID", ""))
    parser.add_argument("--once", action="store_true", help="Chạy đúng 1 chu kỳ rồi thoát (phục vụ kiểm thử & cron)")
    parser.add_argument("--readiness-check", action="store_true", help="Kiểm tra readiness riêng của worker rồi thoát")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.readiness_check:
        rdy = check_role_readiness(
            args.role,
            production_mode_flag=args.production_mode,
            allow_local_sqlite=args.allow_local_sqlite,
            db_dir=args.db_dir,
        )
        print(json.dumps(rdy, ensure_ascii=False))
        return 0 if rdy["ready"] else 1

    cfg = resolve_shared_runtime_config(
        production_mode_flag=args.production_mode,
        allow_local_sqlite=args.allow_local_sqlite,
        db_dir=args.db_dir,
    )
    errors = validate_runtime_config_fail_closed(cfg)
    if errors:
        raise RuntimeError(" ; ".join(errors))

    log = sp06_ops_worker.configure_json_logging(f"sp07_{args.role.replace('-', '_')}")
    if cfg["sqlite_db_path"] is not None:
        ddir = Path(cfg["state_dir"])
        ddir.mkdir(parents=True, exist_ok=True)
        db_path = cfg["sqlite_db_path"]
    else:
        db_path = ""
    eff_wid = args.worker_id or f"sp12-{args.role}"

    rest_cat = om_workspace_server.build_production_om_catalog(sync_on_startup=True) if cfg["production_mode"] else None
    svc = om_spm05_service.SPM05OperatorService(
        db_path=db_path,
        production_mode=cfg["production_mode"],
        pg_dsn=cfg["pg_dsn"] or None,
        rest_iam_catalog=rest_cat,
        allow_local_sqlite_in_prod=cfg["allow_local_sqlite"],
        worker_id=eff_wid,
    )
    if rest_cat is not None and rest_cat.last_synced_at is not None:
        svc._refresh_fixture_from_rest_catalog()
    if not args.once:
        svc.start_om_refresh(publish_org=False)

    stop_flag = {"stop": False}

    def _handle_sig(_signum, _frame):
        stop_flag["stop"] = True
        log.info("Nhận tín hiệu dừng tiến trình %s", args.role)

    signal.signal(signal.SIGINT, _handle_sig)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_sig)

    try:
        while not stop_flag["stop"]:
            try:
                if args.role == "scheduler":
                    svc.scheduler.lease_mgr.record_worker_heartbeat(eff_wid, role="scheduler", status="RUNNING")
                    res = svc.scheduler.run_cycle(trigger_type="scheduled", actor_id=eff_wid)
                    esc = svc.sla_engine.check_and_escalate(actor_id=eff_wid)
                    svc.scheduler.lease_mgr.record_worker_heartbeat(eff_wid, role="scheduler", status="IDLE")
                    log.info(
                        "Hoàn tất chu kỳ scheduler: %s",
                        json.dumps({"status": res.get("status"), "executed": res.get("executed_count", 0), "errors": res.get("error_count", 0), "escalated": esc.get("escalated_count", 0)}, ensure_ascii=False),
                    )
                else:
                    svc.scheduler.lease_mgr.record_worker_heartbeat(eff_wid, role="outbox-worker", status="RUNNING")
                    res = svc.scheduler.drain_outbox_and_sync_incidents(max_batch=20)
                    svc.scheduler.lease_mgr.record_worker_heartbeat(eff_wid, role="outbox-worker", status="IDLE", inc_processed=int(res.get("processed", 0)))
                    log.info(
                        "Hoàn tất chu kỳ outbox-worker: %s",
                        json.dumps({"status": res.get("status"), "processed": res.get("processed", 0)}, ensure_ascii=False),
                    )
            except Exception:
                # ISSUE-02: một chu kỳ lỗi không được làm tiến trình thoát rồi khởi động lại liên tục
                log.exception("Chu kỳ %s lỗi — thử lại ở chu kỳ sau", args.role)
                if args.once:
                    raise
                try:
                    svc.scheduler.lease_mgr.record_worker_heartbeat(eff_wid, role=args.role, status="ERROR")
                except Exception:
                    log.exception("Không ghi được trạng thái lỗi của tiến trình")
            if args.once:
                break
            time.sleep(max(1.0, float(args.interval_s)))
    finally:
        svc.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
