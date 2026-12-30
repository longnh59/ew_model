"""SP-M03 Agent 6 — Durable Offline Notification Delivery Confirmation & Reliability (F-56).

Extends the existing SQLite outbox architecture (no external endpoints, no secrets, no PII).
Strictly separates:
  - States: CREATED -> QUEUED -> SENDING -> DELIVERED | RETRY_PENDING | FAILED | DEAD_LETTER
  - Milestones: queued, delivery_attempted, transport_accepted, delivery_confirmed, human_acknowledged
  - Delivery semantics: at-least-once with idempotency_key deduplication (never falsely claims exactly-once).
"""
from __future__ import annotations

import json
import sqlite3
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

_DQ_EW_DIR = Path(__file__).resolve().parent.parent / "dq_ew"
if str(_DQ_EW_DIR) not in sys.path:
    sys.path.insert(0, str(_DQ_EW_DIR))

import engine as dq_engine  # noqa: E402

TZ_VN = timezone(timedelta(hours=7))


class DeliveryState:
    CREATED = "CREATED"
    QUEUED = "QUEUED"
    SENDING = "SENDING"
    ACCEPTED = "ACCEPTED"
    DELIVERED = "DELIVERED"
    RETRY_PENDING = "RETRY_PENDING"
    FAILED = "FAILED"
    DEAD_LETTER = "DEAD_LETTER"
    DLQ = "DLQ"
    DRY_RUN = "DRY_RUN"
    SUPPRESSED = "SUPPRESSED"

    ALL = (
        CREATED,
        QUEUED,
        SENDING,
        ACCEPTED,
        DELIVERED,
        RETRY_PENDING,
        FAILED,
        DEAD_LETTER,
        DLQ,
        DRY_RUN,
        SUPPRESSED,
    )


OM_CHANNEL = "openmetadata"  # DEC-85


def channels_for_other_messages(cfg: dict[str, Any]) -> tuple[str, str]:
    """Kênh cho tin không phải kết quả đo (dự báo, quá hạn, cạn lần thử): OpenMetadata không nhận được nên đi kênh dự phòng."""
    primary, fallback = str(cfg.get("primary_channel") or "oncall_chat"), str(cfg.get("fallback_channel", "email") or "")
    return (fallback, "") if primary == OM_CHANNEL else (primary, fallback)


def map_delivery_state_to_incident_status(rec: dict[str, Any] | None) -> str:
    """F-89: Ánh xạ chính xác trạng thái từ bản ghi notification_delivery thực tế sang incident.notification_status.

    Phân biệt rõ 9 trạng thái vận hành:
    QUEUED, SENDING, RETRY_PENDING, ACCEPTED, DELIVERED, FAILED, DLQ, DRY_RUN, SUPPRESSED.
    """
    if not rec:
        return "QUEUED"
    st = str(rec.get("state") or "").upper()
    if st == DeliveryState.DRY_RUN:
        return "DRY_RUN"
    if st == DeliveryState.SUPPRESSED:
        return "SUPPRESSED"
    if st == DeliveryState.DELIVERED:
        # Chỉ trả DELIVERED khi có xác nhận gửi thật (delivery_confirmed_at != None), không phải DRY_RUN!
        if rec.get("delivery_confirmed_at"):
            return "DELIVERED"
        return "ACCEPTED" if rec.get("transport_accepted_at") else "QUEUED"
    if st == DeliveryState.ACCEPTED:
        return "ACCEPTED"
    if st == DeliveryState.FAILED:
        return "FAILED"
    if st in (DeliveryState.DEAD_LETTER, DeliveryState.DLQ):
        if rec.get("transport_accepted_at") and not rec.get("delivery_confirmed_at"):
            return "ACCEPTED"
        return "DLQ"
    if st == DeliveryState.RETRY_PENDING:
        if rec.get("transport_accepted_at") and not rec.get("delivery_confirmed_at"):
            return "ACCEPTED"
        return "RETRY_PENDING"
    if st == DeliveryState.SENDING:
        return "SENDING"
    return "QUEUED"


DELIVERY_SCHEMA = """
CREATE TABLE IF NOT EXISTS notification_delivery (
    delivery_id TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE NOT NULL,
    incident_id TEXT NOT NULL,
    priority TEXT NOT NULL,
    primary_channel TEXT NOT NULL,
    fallback_channel TEXT,
    active_channel TEXT NOT NULL,
    recipient TEXT NOT NULL,
    message TEXT NOT NULL,
    state TEXT NOT NULL,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    next_retry_at TEXT,
    claimed_by TEXT,
    lease_version INTEGER NOT NULL DEFAULT 0,
    lease_expires_at TEXT,
    created_at TEXT NOT NULL,
    queued_at TEXT,
    attempt_reserved_at TEXT,
    last_attempted_at TEXT,
    transport_accepted_at TEXT,
    delivery_confirmed_at TEXT,
    human_acknowledged_at TEXT,
    human_acknowledged_by TEXT,
    ack_id TEXT,
    last_http_status INTEGER,
    last_error TEXT
);

CREATE TABLE IF NOT EXISTS notification_delivery_audit (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    delivery_id TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    state_before TEXT,
    state_after TEXT NOT NULL,
    channel TEXT,
    attempt_no INTEGER NOT NULL DEFAULT 0,
    detail TEXT,
    recorded_at TEXT NOT NULL
);
"""


@dataclass
class TransportResponse:
    ok: bool
    http_status: int | None
    accepted_by_receiver: bool
    ack_id: str | None = None
    retryable: bool = False
    error: str | None = None
    duplicate_suppressed: bool = False
    dry_run: bool = False
    suppressed: bool = False
    use_fallback: bool = False  # kênh từ chối hẳn: chuyển ngay sang kênh dự phòng thay vì dừng


class FakeDeliveryTransport:
    """Deterministic offline transport for testing all 16 failure, retry, timeout, duplicate & fallback cases."""

    def __init__(self, scripted_outcomes: dict[str, list[str]] | None = None) -> None:
        # Maps channel -> list of outcome tokens consumed sequentially (default: "OK")
        self.scripted: dict[str, list[str]] = {k: list(v) for k, v in (scripted_outcomes or {}).items()}
        self.received_idempotency_keys: dict[str, dict[str, Any]] = {}
        self.send_log: list[dict[str, Any]] = []

    def send(
        self,
        *,
        channel: str,
        idempotency_key: str,
        priority: str,
        recipient: str,
        message: str,
    ) -> TransportResponse:
        queue = self.scripted.get(channel)
        outcome = queue.pop(0) if queue else "OK"
        self.send_log.append({
            "channel": channel,
            "idempotency_key": idempotency_key,
            "priority": priority,
            "recipient": recipient,
            "outcome": outcome,
        })

        # Receiver-side idempotency deduplication (handles duplicate delivery & post-crash retry safely!)
        if idempotency_key in self.received_idempotency_keys and outcome == "OK":
            prev = self.received_idempotency_keys[idempotency_key]
            return TransportResponse(
                ok=True,
                http_status=200,
                accepted_by_receiver=True,
                ack_id=prev["ack_id"],
                retryable=False,
                duplicate_suppressed=True,
            )

        if outcome == "OK":
            ack = f"ack-{uuid.uuid4().hex[:10]}"
            self.received_idempotency_keys[idempotency_key] = {"ack_id": ack, "channel": channel}
            return TransportResponse(ok=True, http_status=200, accepted_by_receiver=True, ack_id=ack)
        if outcome == "TIMEOUT_BEFORE_SEND":
            return TransportResponse(ok=False, http_status=None, accepted_by_receiver=False, retryable=True, error="timeout_before_send")
        if outcome == "TIMEOUT_AFTER_ACCEPT":
            # Receiver accepted & stored idempotency_key, but client timed out waiting for ack!
            ack = f"ack-{uuid.uuid4().hex[:10]}"
            self.received_idempotency_keys.setdefault(idempotency_key, {"ack_id": ack, "channel": channel})
            return TransportResponse(ok=False, http_status=None, accepted_by_receiver=True, ack_id=None, retryable=True, error="timeout_after_accept")
        if outcome == "HTTP_429":
            return TransportResponse(ok=False, http_status=429, accepted_by_receiver=False, retryable=True, error="http_429_rate_limited")
        if outcome == "HTTP_500":
            return TransportResponse(ok=False, http_status=500, accepted_by_receiver=False, retryable=True, error="http_500_internal_error")
        if outcome == "HTTP_503":
            return TransportResponse(ok=False, http_status=503, accepted_by_receiver=False, retryable=True, error="http_503_service_unavailable")
        if outcome == "HTTP_400":
            return TransportResponse(ok=False, http_status=400, accepted_by_receiver=False, retryable=False, error="http_400_bad_request")
        if outcome == "DISCONNECTED":
            return TransportResponse(ok=False, http_status=None, accepted_by_receiver=False, retryable=True, error="connection_reset")
        raise ValueError(f"Unknown fake transport outcome: {outcome}")


class NotificationDeliveryOutbox:
    """Durable notification outbox (SQLite local/demo hoặc PostgreSQL OperationalStore — F-81) with confirmation, retry, fallback, lease fencing & DLQ."""

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        *,
        retry_policy: dict[str, Any] | None = None,
        notify_content: str = "aggregate_only",
        now_fn=None,
        store: Any = None,
    ) -> None:
        self.db_path = str(db_path)
        self._store = store
        if store is not None and getattr(store, "backend_type", "sqlite") == "postgresql":
            self.backend_type = "postgresql"
            self._owns_con = False
            self.con = store.connect()
            store.execute_ddl(DELIVERY_SCHEMA)
        else:
            self.backend_type = "sqlite"
            self._owns_con = True
            self.con = sqlite3.connect(self.db_path, check_same_thread=False)
            self.con.row_factory = sqlite3.Row
            self.con.executescript(DELIVERY_SCHEMA)
            # F-59: Idempotent migration cho SQLite DB cũ chưa có cột attempt_reserved_at
            cols = {r[1] for r in self.con.execute("PRAGMA table_info(notification_delivery)")}
            if "attempt_reserved_at" not in cols:
                self.con.execute("ALTER TABLE notification_delivery ADD COLUMN attempt_reserved_at TEXT")
            self.con.commit()
        pol = retry_policy or {}
        self.max_attempts = max(1, int(pol.get("max_attempts", 3)))
        self.fallback_channel = pol.get("fallback_channel")
        self.base_backoff_sec = int(pol.get("base_backoff_sec", 30))
        self.lease_sec = int(pol.get("lease_sec", 60))
        self.notify_content = notify_content
        self._now_fn = now_fn or (lambda: datetime.now(TZ_VN))

    def close(self) -> None:
        if not getattr(self, "_owns_con", True):
            return
        try:
            self.con.close()
        except sqlite3.Error:
            pass

    def _now_iso(self) -> str:
        return self._now_fn().isoformat()

    def _audit(
        self,
        delivery_id: str,
        actor: str,
        action: str,
        before: str | None,
        after: str,
        channel: str | None = None,
        attempt_no: int = 0,
        detail: str = "",
    ) -> None:
        self.con.execute(
            "INSERT INTO notification_delivery_audit(delivery_id, actor, action, state_before, state_after, channel, attempt_no, detail, recorded_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (delivery_id, actor, action, before, after, channel, attempt_no, detail, self._now_iso()),
        )

    def create_and_enqueue(
        self,
        *,
        incident_id: str,
        priority: str,
        primary_channel: str,
        recipient: str,
        message: str,
        idempotency_key: str,
        fallback_channel: str | None = None,
        max_attempts: int | None = None,
        auto_queue: bool = True,
    ) -> dict[str, Any]:
        """Create a sanitized notification record (CREATED) and optionally enqueue it (QUEUED)."""
        # Idempotent creation: if idempotency_key already exists, return existing record without duplicating!
        existing = self.con.execute(
            "SELECT * FROM notification_delivery WHERE idempotency_key=?", (idempotency_key,)
        ).fetchone()
        if existing:
            return dict(existing)

        safe_msg = dq_engine.sanitize_notification_message(message, self.notify_content)
        did = f"del-{uuid.uuid4().hex[:12]}"
        now_iso = self._now_iso()
        fb = fallback_channel if fallback_channel is not None else self.fallback_channel
        ma = max(1, int(max_attempts)) if max_attempts is not None else self.max_attempts
        init_state = DeliveryState.QUEUED if auto_queue else DeliveryState.CREATED
        q_at = now_iso if auto_queue else None

        self.con.execute(
            "INSERT INTO notification_delivery("
            "delivery_id, idempotency_key, incident_id, priority, primary_channel, fallback_channel, active_channel, "
            "recipient, message, state, attempt_count, max_attempts, created_at, queued_at"
            ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (did, idempotency_key, str(incident_id), priority, primary_channel, fb, primary_channel,
             recipient, safe_msg, init_state, 0, ma, now_iso, q_at),
        )
        self._audit(did, "system", "create", None, DeliveryState.CREATED, primary_channel, 0, f"idem={idempotency_key}")
        if auto_queue:
            self._audit(did, "system", "enqueue", DeliveryState.CREATED, DeliveryState.QUEUED, primary_channel, 0, "queued_for_delivery")
        self.con.commit()
        return self.get(did)  # type: ignore[return-value]

    enqueue = create_and_enqueue

    def get(self, delivery_id: str) -> dict[str, Any] | None:
        r = self.con.execute("SELECT * FROM notification_delivery WHERE delivery_id=?", (delivery_id,)).fetchone()
        return dict(r) if r else None

    def audit_log(self, delivery_id: str) -> list[dict[str, Any]]:
        return [
            dict(r)
            for r in self.con.execute(
                "SELECT * FROM notification_delivery_audit WHERE delivery_id=? ORDER BY audit_id", (delivery_id,)
            ).fetchall()
        ]

    def claim_next(self, worker_id: str) -> dict[str, Any] | None:
        """Atomically claim one eligible QUEUED / RETRY_PENDING / expired-lease SENDING row with fencing token."""
        now_dt = self._now_fn()
        now_iso = now_dt.isoformat()
        exp_iso = (now_dt + timedelta(seconds=self.lease_sec)).isoformat()
        order_col = "delivery_id" if self.backend_type == "postgresql" else "rowid"
        lock_clause = " FOR UPDATE" if self.backend_type == "postgresql" else ""
        if self.backend_type != "postgresql":
            self.con.execute("BEGIN IMMEDIATE")
        try:
            row = self.con.execute(
                "SELECT * FROM notification_delivery "
                "WHERE (state IN (?, ?) AND (next_retry_at IS NULL OR next_retry_at <= ?)) "
                "   OR (state = ? AND lease_expires_at IS NOT NULL AND lease_expires_at <= ?) "
                f"ORDER BY created_at, {order_col} LIMIT 1{lock_clause}",
                (DeliveryState.QUEUED, DeliveryState.RETRY_PENDING, now_iso, DeliveryState.SENDING, now_iso),
            ).fetchone()
            if not row:
                self.con.rollback()
                return None
            new_ver = int(row["lease_version"]) + 1
            cur = self.con.execute(
                "UPDATE notification_delivery SET state=?, claimed_by=?, lease_version=?, lease_expires_at=? "
                "WHERE delivery_id=? AND lease_version=?",
                (DeliveryState.SENDING, worker_id, new_ver, exp_iso, row["delivery_id"], row["lease_version"]),
            )
            if cur.rowcount != 1:
                self.con.rollback()
                return None
            self._audit(row["delivery_id"], worker_id, "claim", row["state"], DeliveryState.SENDING, row["active_channel"], int(row["attempt_count"]), f"lease_v={new_ver}")
            self.con.commit()
            return self.get(row["delivery_id"])
        except Exception:
            self.con.rollback()
            raise

    def process_one(
        self,
        worker_id: str,
        transport: FakeDeliveryTransport,
        *,
        simulate_crash_before_ack_persist: bool = False,
    ) -> dict[str, Any] | None:
        """Claim and attempt delivery of one notification with strict confirmation, backoff, fallback & DLQ."""
        item = self.claim_next(worker_id)
        if item is None:
            return None

        did = item["delivery_id"]
        lease_v = int(item["lease_version"])
        attempt_no = int(item["attempt_count"]) + 1
        chan = item["active_channel"]
        now_dt = self._now_fn()
        now_iso = now_dt.isoformat()

        # F-59: Write-ahead attempt reservation TRƯỚC khi gọi transport.send để tránh vượt max_attempts khi crash giữa chừng
        res_cur = self.con.execute(
            "UPDATE notification_delivery SET attempt_count=?, attempt_reserved_at=?, last_attempted_at=? "
            "WHERE delivery_id=? AND claimed_by=? AND lease_version=? AND state=?",
            (attempt_no, now_iso, now_iso, did, worker_id, lease_v, DeliveryState.SENDING),
        )
        if res_cur.rowcount != 1:
            return self.get(did)
        self._audit(did, worker_id, "reserve_attempt", DeliveryState.SENDING, DeliveryState.SENDING, chan, attempt_no, f"write_ahead_attempt={attempt_no}")
        self.con.commit()

        resp = transport.send(
            channel=chan,
            idempotency_key=item["idempotency_key"],
            priority=item["priority"],
            recipient=item["recipient"],
            message=item["message"],
            **({"incident_id": item["incident_id"]} if chan == OM_CHANNEL else {}),
        )

        # Simulate worker crash AFTER transport accepted, BEFORE persisting confirmation to SQLite!
        if simulate_crash_before_ack_persist:
            # Record that attempt happened / lease expired without confirming DELIVERED
            self.con.execute(
                "UPDATE notification_delivery SET attempt_count=?, last_attempted_at=?, lease_expires_at=?, last_error=? "
                "WHERE delivery_id=? AND claimed_by=? AND lease_version=?",
                (attempt_no, now_iso, now_iso, "worker_crash_before_ack_persist", did, worker_id, lease_v),
            )
            self._audit(did, worker_id, "crash_before_ack_persist", DeliveryState.SENDING, DeliveryState.SENDING, chan, attempt_no, "unconfirmed_crash")
            self.con.commit()
            return self.get(did)

        # F-89: DRY_RUN và SUPPRESSED tuyệt đối KHÔNG được ghi nhận là DELIVERED thực tế!
        if getattr(resp, "dry_run", False):
            cur = self.con.execute(
                "UPDATE notification_delivery SET state=?, attempt_count=?, last_attempted_at=?, "
                "transport_accepted_at=NULL, delivery_confirmed_at=NULL, ack_id=?, last_http_status=?, last_error=NULL, "
                "claimed_by=NULL, lease_expires_at=NULL "
                "WHERE delivery_id=? AND claimed_by=? AND lease_version=? AND state=?",
                (DeliveryState.DRY_RUN, attempt_no, now_iso, resp.ack_id, resp.http_status,
                 did, worker_id, lease_v, DeliveryState.SENDING),
            )
            if cur.rowcount == 1:
                self._audit(
                    did, worker_id, "record_dry_run", DeliveryState.SENDING, DeliveryState.DRY_RUN,
                    chan, attempt_no, f"dry_run_ack={resp.ack_id} (không gửi kênh ngoài thực tế)",
                )
                self.con.commit()
            return self.get(did)

        if getattr(resp, "suppressed", False):
            cur = self.con.execute(
                "UPDATE notification_delivery SET state=?, attempt_count=?, last_attempted_at=?, "
                "transport_accepted_at=NULL, delivery_confirmed_at=NULL, last_http_status=?, last_error=?, "
                "claimed_by=NULL, lease_expires_at=NULL "
                "WHERE delivery_id=? AND claimed_by=? AND lease_version=? AND state=?",
                (DeliveryState.SUPPRESSED, attempt_no, now_iso, resp.http_status, resp.error,
                 did, worker_id, lease_v, DeliveryState.SENDING),
            )
            if cur.rowcount == 1:
                self._audit(
                    did, worker_id, "record_suppressed", DeliveryState.SENDING, DeliveryState.SUPPRESSED,
                    chan, attempt_no, str(resp.error or "suppressed_by_policy"),
                )
                self.con.commit()
            return self.get(did)

        # Fenced state update checking claimed_by + lease_version!
        if resp.ok and resp.ack_id:
            cur = self.con.execute(
                "UPDATE notification_delivery SET state=?, attempt_count=?, last_attempted_at=?, "
                "transport_accepted_at=?, delivery_confirmed_at=?, ack_id=?, last_http_status=?, last_error=NULL, "
                "claimed_by=NULL, lease_expires_at=NULL "
                "WHERE delivery_id=? AND claimed_by=? AND lease_version=? AND state=?",
                (DeliveryState.DELIVERED, attempt_no, now_iso, now_iso, now_iso, resp.ack_id, resp.http_status,
                 did, worker_id, lease_v, DeliveryState.SENDING),
            )
            if cur.rowcount == 1:
                self._audit(
                    did, worker_id, "confirm_delivered", DeliveryState.SENDING, DeliveryState.DELIVERED,
                    chan, attempt_no, f"ack_id={resp.ack_id} dup_suppressed={resp.duplicate_suppressed}",
                )
                self.con.commit()
            return self.get(did)

        # Delivery did NOT get confirmed ack! NEVER mark DELIVERED!
        acc_at = now_iso if resp.accepted_by_receiver else item["transport_accepted_at"]
        max_att = int(item["max_attempts"])
        has_fallback = bool(item["fallback_channel"]) and (chan == item["primary_channel"])

        go_fallback = has_fallback and resp.use_fallback
        if not resp.retryable and not go_fallback:
            # Non-retryable (e.g. HTTP 400) -> terminal FAILED (and DEAD_LETTER)
            next_state = DeliveryState.FAILED
            self.con.execute(
                "UPDATE notification_delivery SET state=?, attempt_count=?, last_attempted_at=?, "
                "transport_accepted_at=?, last_http_status=?, last_error=?, claimed_by=NULL, lease_expires_at=NULL "
                "WHERE delivery_id=? AND claimed_by=? AND lease_version=?",
                (next_state, attempt_no, now_iso, acc_at, resp.http_status, resp.error, did, worker_id, lease_v),
            )
            self._audit(did, worker_id, "fail_non_retryable", DeliveryState.SENDING, next_state, chan, attempt_no, str(resp.error))
            self.con.commit()
            return self.get(did)

        if attempt_no >= max_att or go_fallback:
            if has_fallback:
                # Escalate to configured fallback channel with fresh attempt budget on fallback!
                fb_ch = item["fallback_channel"]
                self.con.execute(
                    "UPDATE notification_delivery SET state=?, active_channel=?, attempt_count=?, max_attempts=?, "
                    "last_attempted_at=?, transport_accepted_at=?, next_retry_at=?, last_http_status=?, last_error=?, "
                    "claimed_by=NULL, lease_expires_at=NULL "
                    "WHERE delivery_id=? AND claimed_by=? AND lease_version=?",
                    (DeliveryState.RETRY_PENDING, fb_ch, attempt_no, attempt_no + max(1, self.max_attempts),
                     now_iso, acc_at, now_iso, resp.http_status, f"primary_exhausted:{resp.error}->fallback:{fb_ch}",
                     did, worker_id, lease_v),
                )
                self._audit(did, worker_id, "switch_fallback_channel", DeliveryState.SENDING, DeliveryState.RETRY_PENDING, fb_ch, attempt_no, f"from={chan}")
                self.con.commit()
                return self.get(did)

            # Exhausted max_attempts -> DEAD_LETTER!
            self.con.execute(
                "UPDATE notification_delivery SET state=?, attempt_count=?, last_attempted_at=?, "
                "transport_accepted_at=?, last_http_status=?, last_error=?, claimed_by=NULL, lease_expires_at=NULL "
                "WHERE delivery_id=? AND claimed_by=? AND lease_version=?",
                (DeliveryState.DEAD_LETTER, attempt_no, now_iso, acc_at, resp.http_status, resp.error, did, worker_id, lease_v),
            )
            self._audit(did, worker_id, "move_to_dead_letter", DeliveryState.SENDING, DeliveryState.DEAD_LETTER, chan, attempt_no, str(resp.error))
            self.con.commit()
            return self.get(did)

        # Schedule exponential backoff retry
        backoff_s = self.base_backoff_sec * (2 ** (attempt_no - 1))
        retry_at = (now_dt + timedelta(seconds=backoff_s)).isoformat()
        self.con.execute(
            "UPDATE notification_delivery SET state=?, attempt_count=?, last_attempted_at=?, "
            "transport_accepted_at=?, next_retry_at=?, last_http_status=?, last_error=?, claimed_by=NULL, lease_expires_at=NULL "
            "WHERE delivery_id=? AND claimed_by=? AND lease_version=?",
            (DeliveryState.RETRY_PENDING, attempt_no, now_iso, acc_at, retry_at, resp.http_status, resp.error, did, worker_id, lease_v),
        )
        self._audit(did, worker_id, "schedule_retry", DeliveryState.SENDING, DeliveryState.RETRY_PENDING, chan, attempt_no, f"err={resp.error} next={retry_at}")
        self.con.commit()
        return self.get(did)

    def acknowledge_human(self, delivery_id: str, actor: str) -> dict[str, Any]:
        """Idempotent human acknowledgement (explicitly separate from transport delivery confirmation!)."""
        item = self.get(delivery_id)
        if not item:
            raise KeyError(f"Unknown delivery_id: {delivery_id}")
        if item["human_acknowledged_at"]:
            # Duplicate human ack is idempotent and audited!
            self._audit(delivery_id, actor, "duplicate_human_ack_ignored", item["state"], item["state"], item["active_channel"], int(item["attempt_count"]), "already_acked")
            self.con.commit()
            return item
        now_iso = self._now_iso()
        self.con.execute(
            "UPDATE notification_delivery SET human_acknowledged_at=?, human_acknowledged_by=? WHERE delivery_id=?",
            (now_iso, actor, delivery_id),
        )
        self._audit(delivery_id, actor, "human_acknowledge", item["state"], item["state"], item["active_channel"], int(item["attempt_count"]), "operator_acked")
        self.con.commit()
        return self.get(delivery_id)  # type: ignore[return-value]

    def manual_replay_dead_letter(self, delivery_id: str, actor: str, *, extra_attempts: int = 2) -> dict[str, Any]:
        """Requeue a DEAD_LETTER or FAILED notification manually with audit trail."""
        item = self.get(delivery_id)
        if not item:
            raise KeyError(f"Unknown delivery_id: {delivery_id}")
        if item["state"] not in (DeliveryState.DEAD_LETTER, DeliveryState.FAILED):
            raise ValueError(f"Cannot replay delivery in state {item['state']}")
        new_max = int(item["attempt_count"]) + max(1, int(extra_attempts))
        now_iso = self._now_iso()
        self.con.execute(
            "UPDATE notification_delivery SET state=?, max_attempts=?, next_retry_at=?, claimed_by=NULL, lease_expires_at=NULL "
            "WHERE delivery_id=?",
            (DeliveryState.QUEUED, new_max, now_iso, delivery_id),
        )
        self._audit(delivery_id, actor, "manual_replay", item["state"], DeliveryState.QUEUED, item["active_channel"], int(item["attempt_count"]), f"new_max={new_max}")
        self.con.commit()
        return self.get(delivery_id)  # type: ignore[return-value]

    def summary_milestones(self) -> dict[str, Any]:
        """Return strictly separated counts across all 5 milestones (never equating them!)."""
        rows = [dict(r) for r in self.con.execute("SELECT * FROM notification_delivery").fetchall()]
        return {
            "total_created": len(rows),
            "queued": sum(1 for r in rows if r["queued_at"] is not None),
            "delivery_attempted": sum(1 for r in rows if int(r["attempt_count"]) > 0),
            "transport_accepted": sum(1 for r in rows if r["transport_accepted_at"] is not None),
            "delivery_confirmed": sum(1 for r in rows if r["state"] == DeliveryState.DELIVERED and r["delivery_confirmed_at"] is not None),
            "human_acknowledged": sum(1 for r in rows if r["human_acknowledged_at"] is not None),
            "retry_pending": sum(1 for r in rows if r["state"] == DeliveryState.RETRY_PENDING),
            "failed": sum(1 for r in rows if r["state"] == DeliveryState.FAILED),
            "dead_letter": sum(1 for r in rows if r["state"] in (DeliveryState.DEAD_LETTER, DeliveryState.DLQ)),
            "dry_run": sum(1 for r in rows if r["state"] == DeliveryState.DRY_RUN),
            "suppressed": sum(1 for r in rows if r["state"] == DeliveryState.SUPPRESSED),
            "accepted_unconfirmed": sum(
                1 for r in rows if r["transport_accepted_at"] is not None and r["delivery_confirmed_at"] is None
            ),
        }
