"""SP-06 (Vai trò 5): Scheduler/Outbox Worker (F-60), Structured JSON Logging & SQLite Backup/Restore.

Tuân thủ AGENTS.md (R-01, R-18, R-20, R-23, R-24, R-25):
- Chỉ dùng thư viện chuẩn Python 3.11+.
- Không gửi cảnh báo ra ngoài khi chưa cấp phép (mặc định dry_run=True hoặc FakeDeliveryTransport).
- Mỗi chu kỳ scheduler chạy dưới một khóa toàn cục; yêu cầu trùng trả status='BUSY_409'.
- Backup & restore SQLite sử dụng sqlite3.Connection.backup() + kiểm tra toàn vẹn SHA-256.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
from pathlib import Path
import sqlite3
import sys
import threading
import uuid
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT / "dq_ew"), str(ROOT / "datamind_deploy"), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import delivery_reliability as dr
import notifiers

TZ_VN = timezone(timedelta(hours=7))


class JsonLogFormatter(logging.Formatter):
    """Định dạng log JSON chuẩn cho máy chủ Linux/Docker/Kubernetes (không ghi PII/bí mật)."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(TZ_VN).isoformat(timespec="seconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_json_logging(logger_name: str = "dq_ew_sp06", level: int = logging.INFO) -> logging.Logger:
    log = logging.getLogger(logger_name)
    log.setLevel(level)
    if not any(isinstance(getattr(h, "formatter", None), JsonLogFormatter) for h in log.handlers):
        h = logging.StreamHandler()
        h.setFormatter(JsonLogFormatter())
        log.addHandler(h)
    return log


class NotifierOutboxTransport:
    """F-60: Cầu nối Outbox F-56 với datamind_deploy/notifiers.py (mặc định dry_run=True an toàn)."""

    def __init__(self, *, dry_run: bool = True, webhook_url: str | None = None, smtp_host: str | None = None) -> None:
        self.dry_run = bool(dry_run)
        self.webhook_url = webhook_url
        self.smtp_host = smtp_host
        self.dry_run_log: list[dict[str, Any]] = []

    def send(
        self,
        *,
        channel: str,
        idempotency_key: str,
        priority: str,
        recipient: str,
        message: str,
    ) -> dr.TransportResponse:
        if self.dry_run:
            ack = f"dryrun-{uuid.uuid4().hex[:10]}"
            self.dry_run_log.append({
                "channel": channel,
                "idempotency_key": idempotency_key,
                "priority": priority,
                "recipient": recipient,
                "message": message,
                "ack_id": ack,
            })
            # F-89: Đánh dấu rõ dry_run=True và accepted_by_receiver=False để KHÔNG BAO GIỜ bị coi là DELIVERED thực tế!
            return dr.TransportResponse(
                ok=True, http_status=200, accepted_by_receiver=False, ack_id=ack, dry_run=True,
            )

        try:
            if channel in ("oncall_chat", "chat", "webhook"):
                res = notifiers.send_webhook(message, priority=priority, metadata={"idempotency_key": idempotency_key, "recipient": recipient}, webhook_url=self.webhook_url)
                if res.get("sent"):
                    return dr.TransportResponse(ok=True, http_status=int(res.get("status") or 200), accepted_by_receiver=True, ack_id=f"wh-{idempotency_key[:12]}")
                return dr.TransportResponse(ok=False, http_status=None, accepted_by_receiver=False, retryable=True, error=str(res.get("reason") or "webhook_not_sent"))
            if channel in ("email", "email_digest"):
                res = notifiers.send_email_digest(f"[{priority}] DQ Alert", message, smtp_host=self.smtp_host)
                if res.get("sent"):
                    return dr.TransportResponse(ok=True, http_status=200, accepted_by_receiver=True, ack_id=f"smtp-{idempotency_key[:12]}")
                return dr.TransportResponse(ok=False, http_status=None, accepted_by_receiver=False, retryable=True, error=str(res.get("reason") or "smtp_not_sent"))
            return dr.TransportResponse(ok=False, http_status=400, accepted_by_receiver=False, retryable=False, error=f"unsupported_channel:{channel}")
        except ValueError as exc:
            return dr.TransportResponse(ok=False, http_status=400, accepted_by_receiver=False, retryable=False, error=str(exc))
        except Exception as exc:
            return dr.TransportResponse(ok=False, http_status=503, accepted_by_receiver=False, retryable=True, error=str(exc))


class SP06SchedulerOutboxWorker:
    """F-60: Worker điều phối chu kỳ xả Outbox Retry/Fallback/DLQ có khóa chống chạy trùng (R-20)."""

    def __init__(self, outbox: dr.NotificationDeliveryOutbox, transport: Any, *, worker_id: str = "sp06-scheduler-worker") -> None:
        self.outbox = outbox
        self.transport = transport
        self.worker_id = worker_id
        self._cycle_lock = threading.Lock()
        self.logger = configure_json_logging("sp06_ops_worker")

    def run_drain_cycle(self, *, max_batch: int = 20) -> dict[str, Any]:
        """Xả tối đa max_batch bản ghi đến hạn trong Outbox; trả BUSY_409 nếu chu kỳ khác đang chạy."""
        if not self._cycle_lock.acquire(blocking=False):
            return {"status": "BUSY_409", "status_code": 409, "processed": 0, "detail": "Chu kỳ outbox khác đang chạy"}
        processed = []
        try:
            for _ in range(max(1, int(max_batch))):
                item = self.outbox.process_one(self.worker_id, self.transport)
                if item is None:
                    break
                processed.append({
                    "delivery_id": item["delivery_id"],
                    "incident_id": item["incident_id"],
                    "state": item["state"],
                    "attempt_count": item["attempt_count"],
                    "attempt_reserved_at": item.get("attempt_reserved_at"),
                })
            milestones = self.outbox.summary_milestones()
            return {
                "status": "OK",
                "status_code": 200,
                "processed": len(processed),
                "items": processed,
                "milestones": milestones,
            }
        finally:
            self._cycle_lock.release()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def backup_sqlite_db(src_db: str | Path, backup_dir: str | Path) -> dict[str, Any]:
    """Sao lưu nóng (online hot backup) SQLite + sinh tệp kiểm tra SHA-256."""
    src = Path(src_db).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Không tìm thấy CSDL nguồn để sao lưu: {src}")
    out_dir = Path(backup_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(TZ_VN).strftime("%Y%m%d_%H%M%S")
    dest = out_dir / f"{src.stem}_{ts}.bak.db"
    with closing(sqlite3.connect(str(src))) as s_con, closing(sqlite3.connect(str(dest))) as d_con:
        s_con.backup(d_con)
    digest = _sha256_file(dest)
    sha_file = dest.with_suffix(".db.sha256")
    sha_file.write_text(f"{digest}  {dest.name}\n", encoding="utf-8")
    return {
        "backup_path": str(dest),
        "sha256_path": str(sha_file),
        "sha256": digest,
        "bytes": dest.stat().st_size,
    }


def restore_sqlite_db(backup_file: str | Path, target_db: str | Path, *, expected_sha256: str | None = None) -> dict[str, Any]:
    """Khôi phục SQLite từ bản sao lưu có xác minh SHA-256 và kiểm tra PRAGMA integrity_check."""
    bak = Path(backup_file).resolve()
    if not bak.is_file():
        raise FileNotFoundError(f"Không tìm thấy tệp sao lưu: {bak}")
    actual_sha = _sha256_file(bak)
    if expected_sha256 and actual_sha.lower() != expected_sha256.strip().lower():
        raise ValueError(f"SHA-256 bản sao lưu không khớp (expected={expected_sha256}, actual={actual_sha})")

    tgt = Path(target_db).resolve()
    tgt.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(bak))) as s_con, closing(sqlite3.connect(str(tgt))) as d_con:
        s_con.backup(d_con)
    with closing(sqlite3.connect(str(tgt))) as v_con:
        chk = v_con.execute("PRAGMA integrity_check").fetchone()[0]
    if chk != "ok":
        raise RuntimeError(f"Kiểm tra toàn vẹn sau khôi phục thất bại: {chk}")
    return {
        "restored_path": str(tgt),
        "sha256_verified": actual_sha,
        "integrity_check": chk,
    }
