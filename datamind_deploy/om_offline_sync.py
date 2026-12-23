"""SP-03 & SP-05B (Offline): Transport giả OpenMetadata, Máy trạng thái sự cố, Outbox bền vững & Đối soát.

Thuần offline (không mở socket, không gọi mạng, không dùng token hay máy chủ OM thật).
Tuân thủ hợp đồng SP-01 trong openmetadata_adapter.py và yêu cầu hardening SP-05B:
- Mọi TestCaseResult đều đi qua openmetadata_adapter.preview_test_result(...).
- Tách riêng asset_id, asset_fqn, test_case_id, test_case_fqn, om_incident_id, om_task_id.
- Tách correlation_key khỏi occurrence (tái phát sau Resolved mở occurrence mới + task mới).
- Chuyển cấp P3 -> P2 -> P1, không hạ priority ngoài chính sách, không mất thông báo P1, chống thông báo trùng.
- Không ghi đè trạng thái mới hơn bằng sự kiện đến muộn (đồng hồ đơn điệu theo timestamp + event_version).
- Hỗ trợ hiệu chỉnh cùng timestamp khi tăng event_version và đối soát cả nội dung + phiên bản.
- Không truyền autoCloseIncident (Q-59 đang mở); mọi chính sách chưa chốt đều cấu hình qua IncidentPolicy.
- Outbox tách processing_attempts vs write_attempts, backoff, max_retries, dead-letter queue có audit,
  phân lô batch_size, lease nguyên tử cho nhiều worker đồng thời, và migration/rollback bảo toàn dữ liệu.
"""
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import sqlite3
import threading
import time

import openmetadata_adapter

MIGRATION_ID = "sp03_om_sync_outbox_v1"
MIGRATION_V2_ID = "sp05b_outbox_hardening_v2"
MIGRATION_V3_ID = "sp05c_fake_om_persistence_v3"

# Chỉ 2 trạng thái đã xác nhận được phép đẩy ra OM ở giai đoạn pilot (docs/SP01_OM_OFFLINE.md).
ALLOWED_OUTBOUND_STATUS = {
    "FAIL": "Failed",
    "FAILED": "Failed",
    "PASS": "Success",
    "SUCCESS": "Success",
}
LOCAL_ONLY_STATUS = {"WARN", "SKIP", "SHADOW", "MISSING", "UNKNOWN"}
PRIORITY_RANK = {"P1": 1, "P2": 2, "P3": 3, "P4": 4}

# F-40 / F-41 (SP-M02 Agent 5): Phân tách rõ 7 loại sự kiện tích hợp —
# KHÔNG bao giờ tạo TestCaseResult mới từ thay đổi metadata hoặc lifecycle!
INTEGRATION_EVENT_TYPES = (
    "MeasurementRecorded",
    "MeasurementUnavailable",
    "PriorityChanged",
    "DownstreamChanged",
    "IncidentAcknowledged",
    "IncidentAssigned",
    "IncidentClosed",
)
METADATA_ONLY_EVENT_TYPES = frozenset({
    "PriorityChanged",
    "DownstreamChanged",
    "IncidentAcknowledged",
    "IncidentAssigned",
})


def map_ew_status_to_om(ew_status):
    """F-18: Hợp đồng ánh xạ trạng thái duy nhất SP-01 dùng chung cho toàn bộ integration layer.

    - FAIL/FAILED -> 'Failed'
    - PASS/SUCCESS -> 'Success'
    - WARN/SKIP/SHADOW/MISSING/UNKNOWN hoặc rỗng/None -> None (giữ cục bộ, KHÔNG ép thành Failed/Success).
    """
    st = str(ew_status or "").strip().upper()
    if not st or st in LOCAL_ONLY_STATUS:
        return None
    if st in ALLOWED_OUTBOUND_STATUS:
        return ALLOWED_OUTBOUND_STATUS[st]
    return None


@dataclass(frozen=True)
class IncidentPolicy:
    """Chính sách vòng đời sự cố cấu hình được (không tự chốt Q-59)."""

    allow_priority_downgrade: bool = False
    auto_close_on_success: bool = False  # Q-59 còn mở: mặc định KHÔNG tự đóng
    require_remeasure_success_to_close: bool = True
    require_downstream_verification_to_close: bool = True
    allow_non_fix_close_reasons: tuple = ("báo động giả", "thay đổi có chủ đích", "không xử lý")
    reopen_creates_new_occurrence: bool = True
    evidence_max_age_ms: int | None = None  # F-29: hiệu lực bằng chứng đo lại cấu hình được (None = chưa đặt hạn)
    policy_status: str = "CONFIGURABLE_PENDING_Q59"


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _now_ms():
    return int(time.time() * 1000)


def _stable_uuid(prefix, seed):
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}-{digest}"


def _content_hash(tc_fqn, timestamp_ms, om_status, event_version, aggregates):
    canonical = json.dumps(
        {
            "test_case_fqn": tc_fqn,
            "timestamp_ms": int(timestamp_ms),
            "om_status": om_status,
            "event_version": int(event_version),
            "aggregates": aggregates,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _merge_downstream_impacts(existing_list, incoming_list):
    """Hợp nhất danh sách ảnh hưởng downstream theo id/fqn, không làm mất ảnh hưởng đã ghi nhận."""
    merged = {}
    order = []
    for item in list(existing_list or []) + list(incoming_list or []):
        if not isinstance(item, dict):
            continue
        key = str(item.get("id") or item.get("fqn") or "")
        if not key:
            continue
        if key not in merged:
            order.append(key)
        merged[key] = deepcopy(item)
    return [merged[k] for k in order]


def _table_columns(con, table_name):
    return {
        row[1]
        for row in con.execute(f"PRAGMA table_info({table_name})").fetchall()
    }


def migrate_up(con):
    """Tạo schema v1 và nâng cấp lên v2 (SP-05B) bảo toàn dữ liệu hiện có (idempotent)."""
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS om_schema_migrations (
            migration_id TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL,
            description TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS om_id_map (
            monitor_id TEXT PRIMARY KEY,
            asset_id TEXT NOT NULL,
            asset_fqn TEXT NOT NULL,
            test_case_id TEXT NOT NULL UNIQUE,
            test_case_fqn TEXT NOT NULL UNIQUE,
            test_definition_fqn TEXT NOT NULL,
            om_incident_id TEXT NOT NULL DEFAULT '',
            om_task_id TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS om_outbox (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            idempotency_key TEXT NOT NULL UNIQUE,
            monitor_id TEXT NOT NULL,
            asset_id TEXT NOT NULL,
            asset_fqn TEXT NOT NULL,
            test_case_fqn TEXT NOT NULL,
            root_incident_key TEXT NOT NULL,
            priority TEXT NOT NULL,
            period TEXT NOT NULL,
            event_version INTEGER NOT NULL DEFAULT 1,
            timestamp_ms INTEGER NOT NULL,
            om_status TEXT NOT NULL CHECK (om_status IN ('Failed', 'Success')),
            aggregates_json TEXT NOT NULL,
            downstream_impacts_json TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            last_error TEXT NOT NULL DEFAULT '',
            remote_result_id TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS om_notifications_sent (
            dedupe_key TEXT PRIMARY KEY,
            root_incident_key TEXT NOT NULL,
            priority TEXT NOT NULL,
            channel TEXT NOT NULL,
            om_task_id TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            sent_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS om_reconcile_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            outbox_id INTEGER,
            monitor_id TEXT NOT NULL,
            action TEXT NOT NULL,
            detail TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    con.execute(
        """
        INSERT OR IGNORE INTO om_schema_migrations(migration_id, applied_at, description)
        VALUES(?, ?, ?)
        """,
        (MIGRATION_ID, _now_iso(), "SP-03 OM ID map, durable outbox, notification dedupe & reconcile log"),
    )

    # Nâng cấp tại chỗ lên v2 (SP-05B) bảo toàn toàn bộ bản ghi hiện hữu
    cols = _table_columns(con, "om_outbox")
    alter_specs = (
        ("processing_attempts", "INTEGER NOT NULL DEFAULT 0"),
        ("write_attempts", "INTEGER NOT NULL DEFAULT 0"),
        ("content_hash", "TEXT NOT NULL DEFAULT ''"),
        ("next_retry_at_ms", "INTEGER NOT NULL DEFAULT 0"),
        ("claimed_by", "TEXT NOT NULL DEFAULT ''"),
        ("lease_expires_at_ms", "INTEGER NOT NULL DEFAULT 0"),
        ("lease_version", "INTEGER NOT NULL DEFAULT 0"),
        ("event_type", "TEXT NOT NULL DEFAULT 'MeasurementRecorded'"),
    )
    for col_name, col_ddl in alter_specs:
        if col_name not in cols:
            con.execute(f"ALTER TABLE om_outbox ADD COLUMN {col_name} {col_ddl}")

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS om_dead_letter_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            outbox_id INTEGER NOT NULL UNIQUE,
            idempotency_key TEXT NOT NULL,
            monitor_id TEXT NOT NULL,
            root_incident_key TEXT NOT NULL,
            priority TEXT NOT NULL,
            processing_attempts INTEGER NOT NULL,
            write_attempts INTEGER NOT NULL,
            reason TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            dead_lettered_at TEXT NOT NULL
        )
        """
    )
    con.execute(
        """
        INSERT OR IGNORE INTO om_schema_migrations(migration_id, applied_at, description)
        VALUES(?, ?, ?)
        """,
        (MIGRATION_V2_ID, _now_iso(), "SP-05B Outbox reliability: split attempts, backoff, lease, DLQ"),
    )
    con.commit()
    return MIGRATION_V2_ID


def rollback_hardening_v2(con):
    """Quay lui v2 -> v1 BẢO TOÀN TOÀN BỘ DỮ LIỆU hiện hữu trong om_outbox và om_id_map."""
    con.execute("PRAGMA foreign_keys = OFF")
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS om_outbox_v1_backup (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            idempotency_key TEXT NOT NULL UNIQUE,
            monitor_id TEXT NOT NULL,
            asset_id TEXT NOT NULL,
            asset_fqn TEXT NOT NULL,
            test_case_fqn TEXT NOT NULL,
            root_incident_key TEXT NOT NULL,
            priority TEXT NOT NULL,
            period TEXT NOT NULL,
            event_version INTEGER NOT NULL DEFAULT 1,
            timestamp_ms INTEGER NOT NULL,
            om_status TEXT NOT NULL CHECK (om_status IN ('Failed', 'Success')),
            aggregates_json TEXT NOT NULL,
            downstream_impacts_json TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            last_error TEXT NOT NULL DEFAULT '',
            remote_result_id TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        INSERT INTO om_outbox_v1_backup(
            id, idempotency_key, monitor_id, asset_id, asset_fqn, test_case_fqn,
            root_incident_key, priority, period, event_version, timestamp_ms,
            om_status, aggregates_json, downstream_impacts_json, state,
            attempts, last_error, remote_result_id, created_at, updated_at
        )
        SELECT
            id, idempotency_key, monitor_id, asset_id, asset_fqn, test_case_fqn,
            root_incident_key, priority, period, event_version, timestamp_ms,
            om_status, aggregates_json, downstream_impacts_json, state,
            attempts, last_error, remote_result_id, created_at, updated_at
          FROM om_outbox;

        DROP TABLE om_outbox;
        ALTER TABLE om_outbox_v1_backup RENAME TO om_outbox;
        DROP TABLE IF EXISTS om_dead_letter_queue;
        """
    )
    con.execute("DELETE FROM om_schema_migrations WHERE migration_id = ?", (MIGRATION_V2_ID,))
    con.commit()
    con.execute("PRAGMA foreign_keys = ON")
    return True


def migrate_up_v3(con):
    """SP-05C (F-16): Bảng lưu bền vững trạng thái FakeOMTransport trên SQLite (idempotent)."""
    migrate_up(con)
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS om_fake_test_cases (
            tc_fqn TEXT PRIMARY KEY,
            payload_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS om_fake_test_results (
            res_id TEXT PRIMARY KEY,
            tc_fqn TEXT NOT NULL,
            seq INTEGER NOT NULL,
            payload_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS om_fake_incidents (
            inc_id TEXT PRIMARY KEY,
            correlation_key TEXT NOT NULL,
            occurrence_seq INTEGER NOT NULL,
            payload_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS om_fake_tasks (
            task_id TEXT PRIMARY KEY,
            correlation_key TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        """
    )
    con.execute(
        """
        INSERT OR IGNORE INTO om_schema_migrations(migration_id, applied_at, description)
        VALUES(?, ?, ?)
        """,
        (MIGRATION_V3_ID, _now_iso(), "SP-05C persistent FakeOMTransport tables"),
    )
    con.commit()
    return MIGRATION_V3_ID


def rollback_persistence_v3(con):
    """Quay lui v3 -> v2: gỡ bảng om_fake_* nhưng BẢO TOÀN toàn bộ om_outbox, om_id_map, DLQ, audit."""
    for tbl in (
        "om_fake_tasks",
        "om_fake_incidents",
        "om_fake_test_results",
        "om_fake_test_cases",
    ):
        con.execute(f"DROP TABLE IF EXISTS {tbl}")
    row = con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='om_schema_migrations'"
    ).fetchone()
    if row:
        con.execute("DELETE FROM om_schema_migrations WHERE migration_id = ?", (MIGRATION_V3_ID,))
    con.commit()
    return True


def migrate_down(con):
    """Quay lui hoàn toàn toàn bộ bảng SP-03/SP-05B/SP-05C (tương thích kiểm thử SP-03)."""
    for tbl in (
        "om_fake_tasks",
        "om_fake_incidents",
        "om_fake_test_results",
        "om_fake_test_cases",
        "om_dead_letter_queue",
        "om_reconcile_log",
        "om_notifications_sent",
        "om_outbox",
        "om_id_map",
    ):
        con.execute(f"DROP TABLE IF EXISTS {tbl}")
    row = con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='om_schema_migrations'"
    ).fetchone()
    if row:
        con.execute(
            "DELETE FROM om_schema_migrations WHERE migration_id IN (?, ?, ?)",
            (MIGRATION_ID, MIGRATION_V2_ID, MIGRATION_V3_ID),
        )
    con.commit()
    return True


class FakeOMTransport:
    """Transport giả lập OpenMetadata (hỗ trợ lưu bền vững SQLite khi truyền con, thread-safe, tiêm lỗi).

    Mô phỏng:
    - PUT /dataQuality/testCases (tách riêng test_case_id và test_case_fqn, cấm autoCloseIncident).
    - POST /dataQuality/testCases/testCaseResults/{fqn} (hỗ trợ event_version, content_hash,
      chuyển cấp priority, bảo vệ trạng thái mới khỏi dữ liệu cũ, mở occurrence mới khi tái phát sau Resolved,
      hợp nhất downstream impacts).
    - Lưu bền vững vào SQLite (om_fake_*) để phục hồi đầy đủ sau restart toàn tiến trình (F-16).
    - Tiêm lỗi: offline, fail_before_write_once (timeout trước ghi), fail_after_write_once (timeout sau ghi).
    """

    def __init__(self, policy=None, con=None):
        self._lock = threading.RLock()
        self.policy = policy or IncidentPolicy()
        self.con = con
        self.offline = False
        self.fail_before_write_once = False
        self.fail_after_write_once = False
        self.test_cases = {}  # test_case_fqn -> dict
        self.results_by_fqn = {}  # test_case_fqn -> list[dict]
        self.incidents_by_root = {}  # correlation_key -> latest occurrence dict
        self.occurrences_by_root = {}  # correlation_key -> list[dict]
        self.tasks = {}  # task_id -> dict
        self.call_log = []
        if self.con is not None:
            migrate_up_v3(self.con)
            self._load_from_db()

    def _load_from_db(self):
        if self.con is None:
            return
        for row in self.con.execute("SELECT tc_fqn, payload_json FROM om_fake_test_cases").fetchall():
            self.test_cases[row[0]] = json.loads(row[1])
        for row in self.con.execute(
            "SELECT tc_fqn, payload_json FROM om_fake_test_results ORDER BY seq ASC"
        ).fetchall():
            self.results_by_fqn.setdefault(row[0], []).append(json.loads(row[1]))
        for row in self.con.execute(
            "SELECT correlation_key, payload_json FROM om_fake_incidents ORDER BY occurrence_seq ASC"
        ).fetchall():
            inc = json.loads(row[1])
            self.occurrences_by_root.setdefault(row[0], []).append(inc)
            self.incidents_by_root[row[0]] = inc
        for row in self.con.execute("SELECT task_id, payload_json FROM om_fake_tasks").fetchall():
            self.tasks[row[0]] = json.loads(row[1])

    def _persist_test_case(self, record):
        if self.con is None:
            return
        self.con.execute(
            "INSERT OR REPLACE INTO om_fake_test_cases(tc_fqn, payload_json) VALUES(?, ?)",
            (record["fullyQualifiedName"], json.dumps(record, ensure_ascii=False)),
        )
        self.con.commit()

    def _persist_result(self, tc_fqn, record, seq):
        if self.con is None:
            return
        self.con.execute(
            "INSERT OR REPLACE INTO om_fake_test_results(res_id, tc_fqn, seq, payload_json) VALUES(?, ?, ?, ?)",
            (record["id"], tc_fqn, int(seq), json.dumps(record, ensure_ascii=False)),
        )
        self.con.commit()

    def _persist_incident(self, inc):
        if self.con is None or not inc:
            return
        self.con.execute(
            "INSERT OR REPLACE INTO om_fake_incidents(inc_id, correlation_key, occurrence_seq, payload_json) VALUES(?, ?, ?, ?)",
            (
                inc["id"],
                inc["correlation_key"],
                int(inc.get("occurrence_seq", 1)),
                json.dumps(inc, ensure_ascii=False),
            ),
        )
        self.con.commit()

    def _persist_task(self, task):
        if self.con is None or not task:
            return
        self.con.execute(
            "INSERT OR REPLACE INTO om_fake_tasks(task_id, correlation_key, payload_json) VALUES(?, ?, ?)",
            (task["id"], task["correlation_key"], json.dumps(task, ensure_ascii=False)),
        )
        self.con.commit()

    def _check_online(self, op):
        self.call_log.append({"op": op, "offline": self.offline})
        if self.offline:
            raise ConnectionError(f"FakeOMTransport offline during {op}")

    def put_test_case(self, payload, asset_fqn):
        with self._lock:
            self._check_online("PUT testCases")
            if "autoCloseIncident" in payload:
                raise ValueError("Không được tự đặt autoCloseIncident khi Q-59 còn mở")
            name = payload["name"]
            tc_fqn = f"{asset_fqn}.{name}"
            existing = self.test_cases.get(tc_fqn)
            tc_id = existing["id"] if existing else _stable_uuid("tc", tc_fqn)
            record = {
                "id": tc_id,
                "name": name,
                "fullyQualifiedName": tc_fqn,
                "entityLink": payload["entityLink"],
                "testDefinition": payload["testDefinition"],
                "description": payload.get("description", ""),
            }
            self.test_cases[tc_fqn] = record
            self._persist_test_case(record)
            return deepcopy(record)

    def _open_new_occurrence(self, correlation_key, tc_fqn, priority, ts, event_version, downstream_impacts):
        occ_list = self.occurrences_by_root.setdefault(correlation_key, [])
        seq = len(occ_list) + 1
        seed = correlation_key if seq == 1 else f"{correlation_key}#occ{seq}"
        inc_id = _stable_uuid("inc", seed)
        task_id = _stable_uuid("task", seed)
        impacts = _merge_downstream_impacts([], downstream_impacts)
        inc = {
            "id": inc_id,
            "correlation_key": correlation_key,
            "root_incident_key": correlation_key,
            "occurrence_seq": seq,
            "testCaseFQN": tc_fqn,
            "priority": priority,
            "status": "New",
            "opened_at_ms": ts,
            "closed_at_ms": None,
            "task_id": task_id,
            "downstream_impacts": impacts,
            "latest_result_status": "Failed",
            "latest_result_ts_ms": ts,
            "latest_event_version": int(event_version),
            "manual_close_required": True,
            "escalation_history": [{"at_ms": ts, "from": None, "to": priority}],
        }
        self.incidents_by_root[correlation_key] = inc
        occ_list.append(inc)
        self.tasks[task_id] = {
            "id": task_id,
            "incident_id": inc_id,
            "correlation_key": correlation_key,
            "root_incident_key": correlation_key,
            "occurrence_seq": seq,
            "priority": priority,
            "status": "Open",
            "assignee": None,
            "assignee_id": None,
            "assignee_type": None,
            "downstream_impacts": deepcopy(impacts),
        }
        return inc, self.tasks[task_id]

    def post_test_case_result(
        self,
        method,
        path,
        body,
        root_incident_key,
        priority,
        downstream_impacts,
        event_version=1,
        content_hash="",
    ):
        with self._lock:
            self._check_online(f"{method} {path}")
            if method != "POST" or not path.startswith("/dataQuality/testCases/testCaseResults/"):
                raise ValueError(f"Đường dẫn TestCaseResult không hợp lệ: {method} {path}")
            if "autoCloseIncident" in body:
                raise ValueError("Không được tự gửi autoCloseIncident khi Q-59 còn mở")

            # Mô phỏng lỗi/timeout TRƯỚC KHI máy chủ ghi dữ liệu
            if self.fail_before_write_once:
                self.fail_before_write_once = False
                raise TimeoutError("Simulated timeout before server write")

            tc_fqn = path.split("/dataQuality/testCases/testCaseResults/", 1)[1]
            ts = int(body["timestamp"])
            status = body["testCaseStatus"]
            ev_ver = int(event_version)
            agg_dict = {v["name"]: float(v["value"]) for v in body.get("testResultValue") or []}
            c_hash = content_hash or _content_hash(tc_fqn, ts, status, ev_ver, agg_dict)

            results = self.results_by_fqn.setdefault(tc_fqn, [])
            existing_res = next(
                (
                    r
                    for r in results
                    if r["timestamp"] == ts
                    and r["testCaseStatus"] == status
                    and r.get("event_version", 1) == ev_ver
                    and r.get("content_hash", "") == c_hash
                ),
                None,
            )
            if existing_res is None:
                res_id = _stable_uuid("tcr", f"{tc_fqn}:{ts}:{status}:v{ev_ver}:{c_hash}")
                existing_res = {
                    "id": res_id,
                    "testCaseFQN": tc_fqn,
                    "timestamp": ts,
                    "testCaseStatus": status,
                    "event_version": ev_ver,
                    "content_hash": c_hash,
                    "testResultValue": deepcopy(body["testResultValue"]),
                }
                results.append(existing_res)
                self._persist_result(tc_fqn, existing_res, len(results))

            inc = self.incidents_by_root.get(root_incident_key)
            task = None
            state_event = "none"

            if status == "Failed":
                if inc is None:
                    inc, task = self._open_new_occurrence(
                        root_incident_key, tc_fqn, priority, ts, ev_ver, downstream_impacts
                    )
                    state_event = "opened"
                elif inc["status"] == "Resolved":
                    closed_at = inc.get("closed_at_ms") or 0
                    if ts > closed_at and self.policy.reopen_creates_new_occurrence:
                        inc, task = self._open_new_occurrence(
                            root_incident_key, tc_fqn, priority, ts, ev_ver, downstream_impacts
                        )
                        state_event = "reopened_new_occurrence"
                    else:
                        task = self.tasks.get(inc["task_id"])
                        state_event = "stale_after_close"
                else:
                    # Sự cố đang mở: chỉ cập nhật trạng thái nếu sự kiện không cũ hơn mốc mới nhất
                    latest_key = (inc.get("latest_result_ts_ms", 0), inc.get("latest_event_version", 0))
                    incoming_key = (ts, ev_ver)
                    if incoming_key >= latest_key:
                        inc["latest_result_status"] = "Failed"
                        inc["latest_result_ts_ms"] = ts
                        inc["latest_event_version"] = ev_ver

                    # Hợp nhất ảnh hưởng downstream mới phát sinh (không mất ảnh hưởng cũ)
                    merged_impacts = _merge_downstream_impacts(inc.get("downstream_impacts"), downstream_impacts)
                    inc["downstream_impacts"] = merged_impacts

                    # Chuyển cấp priority (không hạ cấp ngoài chính sách)
                    cur_rank = PRIORITY_RANK.get(inc["priority"], 99)
                    new_rank = PRIORITY_RANK.get(priority, 99)
                    if new_rank < cur_rank:
                        old_p = inc["priority"]
                        inc["priority"] = priority
                        inc.setdefault("escalation_history", []).append(
                            {"at_ms": ts, "from": old_p, "to": priority}
                        )
                        state_event = "escalated"
                    elif new_rank > cur_rank and self.policy.allow_priority_downgrade:
                        old_p = inc["priority"]
                        inc["priority"] = priority
                        inc.setdefault("escalation_history", []).append(
                            {"at_ms": ts, "from": old_p, "to": priority}
                        )
                        state_event = "downgraded_by_policy"
                    else:
                        state_event = "updated"

                    task = self.tasks.get(inc["task_id"])
                    if task:
                        task["priority"] = inc["priority"]
                        task["downstream_impacts"] = deepcopy(merged_impacts)

            elif status == "Success":
                if inc is not None and inc["status"] != "Resolved":
                    latest_key = (inc.get("latest_result_ts_ms", 0), inc.get("latest_event_version", 0))
                    incoming_key = (ts, ev_ver)
                    merged_impacts = _merge_downstream_impacts(inc.get("downstream_impacts"), downstream_impacts)
                    inc["downstream_impacts"] = merged_impacts
                    escalated_on_success = False
                    cur_rank = PRIORITY_RANK.get(inc["priority"], 99)
                    new_rank = PRIORITY_RANK.get(priority, 99)
                    if new_rank < cur_rank:
                        old_p = inc["priority"]
                        inc["priority"] = priority
                        inc.setdefault("escalation_history", []).append(
                            {"at_ms": ts, "from": old_p, "to": priority}
                        )
                        escalated_on_success = True
                    elif new_rank > cur_rank and self.policy.allow_priority_downgrade:
                        old_p = inc["priority"]
                        inc["priority"] = priority
                        inc.setdefault("escalation_history", []).append(
                            {"at_ms": ts, "from": old_p, "to": priority}
                        )
                    if incoming_key >= latest_key:
                        # Q-59: Ghi nhận đo lại đạt nhưng KHÔNG tự đóng nếu auto_close_on_success=False
                        inc["latest_result_status"] = "Success"
                        inc["latest_result_ts_ms"] = ts
                        inc["latest_event_version"] = ev_ver
                        inc["remeasured_ok_at_ms"] = ts
                        inc["manual_close_required"] = not self.policy.auto_close_on_success
                        state_event = "escalated" if escalated_on_success else "remeasured_success"
                    else:
                        # Sự kiện Success cũ hơn mốc Failed mới hơn -> giữ nguyên Failed!
                        state_event = "escalated" if escalated_on_success else "ignored_older_success"
                    task = self.tasks.get(inc["task_id"])
                    if task:
                        task["priority"] = inc["priority"]
                        task["downstream_impacts"] = deepcopy(merged_impacts)

            # Lưu bền vững trạng thái incident & task trước khi mô phỏng lỗi sau ghi
            if inc is not None:
                self._persist_incident(inc)
            if task is not None:
                self._persist_task(task)

            # Mô phỏng lỗi/timeout XẢY RA SAU KHI máy chủ đã ghi thành công!
            if self.fail_after_write_once:
                self.fail_after_write_once = False
                raise TimeoutError("Simulated timeout after server write")

            return {
                "result": deepcopy(existing_res),
                "incident": deepcopy(inc) if inc else None,
                "task": deepcopy(task) if task else None,
                "state_event": state_event,
            }

    def patch_incident_metadata(
        self,
        root_incident_key,
        *,
        priority=None,
        downstream_impacts=None,
        event_type="PriorityChanged",
        ts_ms=0,
    ):
        """F-40: Cập nhật priority / downstream_impacts trên OM mà TUYỆT ĐỐI KHÔNG tạo TestCaseResult hay đổi latest_result_status."""
        with self._lock:
            self._check_online(f"PATCH incident/{root_incident_key} ({event_type})")
            self.call_log.append(
                ("PATCH", f"/api/v1/dataQuality/testCases/testCaseIncidentStatus/{root_incident_key}", event_type)
            )
            if self.fail_before_write_once:
                self.fail_before_write_once = False
                raise TimeoutError("Simulated timeout before metadata patch write")

            inc = self.incidents_by_root.get(root_incident_key)
            if inc is None:
                raise KeyError(f"Không tìm thấy incident {root_incident_key}")

            state_event = "metadata_updated"
            if downstream_impacts is not None:
                merged = _merge_downstream_impacts(inc.get("downstream_impacts"), downstream_impacts)
                inc["downstream_impacts"] = merged

            if priority is not None:
                cur_rank = PRIORITY_RANK.get(inc["priority"], 99)
                new_rank = PRIORITY_RANK.get(priority, 99)
                if new_rank < cur_rank:
                    old_p = inc["priority"]
                    inc["priority"] = priority
                    inc.setdefault("escalation_history", []).append(
                        {"at_ms": int(ts_ms), "from": old_p, "to": priority}
                    )
                    state_event = "escalated"
                elif new_rank > cur_rank and self.policy.allow_priority_downgrade:
                    old_p = inc["priority"]
                    inc["priority"] = priority
                    inc.setdefault("escalation_history", []).append(
                        {"at_ms": int(ts_ms), "from": old_p, "to": priority}
                    )
                    state_event = "downgraded_by_policy"

            task = self.tasks.get(inc["task_id"])
            if task:
                task["priority"] = inc["priority"]
                task["downstream_impacts"] = deepcopy(inc.get("downstream_impacts") or [])
                self._persist_task(task)

            self._persist_incident(inc)

            if self.fail_after_write_once:
                self.fail_after_write_once = False
                raise TimeoutError("Simulated timeout after metadata patch write")

            return {
                "result": {"id": f"meta-{event_type}-{inc['id']}-{int(ts_ms)}"},
                "incident": deepcopy(inc),
                "task": deepcopy(task) if task else None,
                "state_event": state_event,
            }

    def list_test_case_results(self, tc_fqn):
        with self._lock:
            self._check_online(f"GET testCaseResults/{tc_fqn}")
            return deepcopy(self.results_by_fqn.get(tc_fqn, []))

    def get_incident(self, root_incident_key):
        with self._lock:
            self._check_online(f"GET incident/{root_incident_key}")
            inc = self.incidents_by_root.get(root_incident_key)
            return deepcopy(inc) if inc else None

    def list_occurrences(self, root_incident_key):
        with self._lock:
            return deepcopy(self.occurrences_by_root.get(root_incident_key, []))

    def assign_task(self, task_id, assignee_id, assignee_type, assignee_name):
        with self._lock:
            self._check_online(f"PATCH task/{task_id}")
            task = self.tasks.get(task_id)
            if not task:
                raise KeyError(f"Không tìm thấy task {task_id}")
            task["assignee_id"] = assignee_id
            task["assignee_type"] = assignee_type
            task["assignee"] = assignee_name
            inc = self.incidents_by_root.get(task["correlation_key"])
            if inc and inc["status"] == "New":
                inc["status"] = "InProgress"
                self._persist_incident(inc)
            self._persist_task(task)
            return deepcopy(task)

    def manual_close_incident(
        self,
        root_incident_key,
        closed_at_ms,
        actor,
        verification_note,
        close_reason="đã sửa",
        verified_downstream_ids=None,
        enforce_policy=False,
    ):
        """Đóng sự cố thủ công. Khi enforce_policy=True (hoặc qua Worker), kiểm tra chặt điều kiện đo lại & downstream."""
        with self._lock:
            self._check_online(f"POST manual_close/{root_incident_key}")
            inc = self.incidents_by_root.get(root_incident_key)
            if not inc:
                raise KeyError(f"Không tìm thấy incident {root_incident_key}")
            if inc["status"] == "Resolved":
                raise ValueError(f"Sự cố {root_incident_key} đã ở trạng thái Resolved")

            if enforce_policy:
                is_non_fix = close_reason in self.policy.allow_non_fix_close_reasons
                if not is_non_fix:
                    if self.policy.require_remeasure_success_to_close and inc.get("latest_result_status") != "Success":
                        raise ValueError(
                            "Không được đóng sự cố khi chưa có kết quả đo lại thành công (latest_result_status != Success)"
                        )
                    if self.policy.require_downstream_verification_to_close:
                        required_ids = {
                            str(d.get("id") or d.get("fqn"))
                            for d in (inc.get("downstream_impacts") or [])
                            if d.get("id") or d.get("fqn")
                        }
                        provided = {str(x) for x in (verified_downstream_ids or [])}
                        missing = sorted(required_ids - provided)
                        if missing:
                            raise ValueError(
                                f"Chưa xác minh chạy lại đủ báo cáo/bảng downstream trước khi đóng: {missing}"
                            )
                if not str(verification_note or "").strip():
                    raise ValueError("Phải có ghi chú xác minh khi đóng sự cố thủ công")

            inc["status"] = "Resolved"
            inc["closed_at_ms"] = int(closed_at_ms)
            inc["closed_by"] = actor
            inc["close_reason"] = close_reason
            inc["verification_note"] = verification_note
            inc["verified_downstream_ids"] = list(verified_downstream_ids or [])
            task = self.tasks.get(inc["task_id"])
            if task:
                task["status"] = "Closed"
                self._persist_task(task)
            self._persist_incident(inc)
            return deepcopy(inc)


class OfflineIntegrationWorker:
    """Worker đồng bộ SP-03 & SP-05B: ánh xạ ID, outbox nguyên tử, backoff, DLQ và đối soát."""

    def __init__(
        self,
        con,
        transport,
        primary_channel="om_inbox",
        publisher_enabled=True,
        worker_id="worker-default",
        base_backoff_ms=0,
        max_retries=5,
        lease_ms=30000,
        policy=None,
    ):
        self.con = con
        self.con.row_factory = sqlite3.Row
        self.transport = transport
        self.primary_channel = primary_channel
        self.publisher_enabled = publisher_enabled
        self.worker_id = worker_id
        self.base_backoff_ms = int(base_backoff_ms)
        self.max_retries = int(max_retries)
        self.lease_ms = int(lease_ms)
        self.policy = policy or getattr(transport, "policy", None) or IncidentPolicy()
        self.transport.policy = self.policy
        self.delivered_notifications = []
        migrate_up(self.con)

    def ensure_test_case(self, monitor_id, asset_id, asset_fqn, test_definition_fqn, met_id="MET-01", method="SLA"):
        """Tạo/cập nhật TestCase qua transport giả và lưu tách biệt các ID trong om_id_map."""
        openmetadata_adapter._identifier(asset_fqn, "asset_fqn", qualified=True)
        openmetadata_adapter._identifier(test_definition_fqn, "test_definition_fqn")
        openmetadata_adapter._identifier(monitor_id, "monitor_id")
        if not str(asset_id or "").strip():
            raise ValueError("Thiếu asset_id (UUID bảng)")

        payload = {
            "name": monitor_id,
            "testDefinition": test_definition_fqn,
            "description": f"dq_ew {met_id} ({method})",
            "entityLink": f"<#E::table::{asset_fqn}>",
        }
        remote = self.transport.put_test_case(payload, asset_fqn=asset_fqn)
        now = _now_iso()
        self.con.execute(
            """
            INSERT INTO om_id_map(
                monitor_id, asset_id, asset_fqn, test_case_id, test_case_fqn,
                test_definition_fqn, om_incident_id, om_task_id, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, '', '', ?)
            ON CONFLICT(monitor_id) DO UPDATE SET
                asset_id = excluded.asset_id,
                asset_fqn = excluded.asset_fqn,
                test_case_id = excluded.test_case_id,
                test_case_fqn = excluded.test_case_fqn,
                test_definition_fqn = excluded.test_definition_fqn,
                updated_at = excluded.updated_at
            """,
            (
                monitor_id,
                asset_id,
                asset_fqn,
                remote["id"],
                remote["fullyQualifiedName"],
                test_definition_fqn,
                now,
            ),
        )
        self.con.commit()
        return self.get_id_map(monitor_id)

    def get_id_map(self, monitor_id):
        row = self.con.execute("SELECT * FROM om_id_map WHERE monitor_id = ?", (monitor_id,)).fetchone()
        return dict(row) if row else None

    def enqueue_metadata_event(
        self,
        *,
        monitor_id,
        root_incident_key,
        event_type,
        priority,
        period,
        timestamp_ms,
        downstream_impacts,
        event_version=1,
    ):
        """F-40: Đưa sự kiện cập nhật metadata (PriorityChanged / DownstreamChanged) vào outbox KHÔNG tạo TestCaseResult."""
        if event_type not in METADATA_ONLY_EVENT_TYPES:
            raise ValueError(f"event_type metadata không hợp lệ: {event_type!r}")
        id_map = self.get_id_map(monitor_id)
        if not id_map:
            raise KeyError(f"Chưa có ánh xạ om_id_map cho monitor_id={monitor_id}")

        ev_ver = int(event_version)
        ds_ids = sorted(str(d.get("id") or d.get("fqn") or "") for d in (downstream_impacts or []))
        c_hash = hashlib.sha256(
            f"{event_type}:{root_incident_key}:{priority}:v{ev_ver}:{','.join(ds_ids)}".encode("utf-8")
        ).hexdigest()[:16]
        idem_key = f"META:{event_type}:{monitor_id}:{period}:v{ev_ver}:{timestamp_ms}:{c_hash}"
        now = _now_iso()
        cur = self.con.execute(
            """
            INSERT OR IGNORE INTO om_outbox(
                idempotency_key, monitor_id, asset_id, asset_fqn, test_case_fqn,
                root_incident_key, priority, period, event_version, timestamp_ms,
                om_status, aggregates_json, downstream_impacts_json, state,
                attempts, processing_attempts, write_attempts, content_hash,
                next_retry_at_ms, claimed_by, lease_expires_at_ms,
                last_error, remote_result_id, created_at, updated_at, event_type
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Success', '{}', ?, 'pending', 0, 0, 0, ?, 0, '', 0, '', '', ?, ?, ?)
            """,
            (
                idem_key,
                monitor_id,
                id_map["asset_id"],
                id_map["asset_fqn"],
                id_map["test_case_fqn"],
                root_incident_key,
                priority,
                period,
                ev_ver,
                int(timestamp_ms),
                json.dumps(downstream_impacts or [], ensure_ascii=False),
                c_hash,
                now,
                now,
                event_type,
            ),
        )
        self.con.commit()
        outbox_row = self.con.execute(
            "SELECT id FROM om_outbox WHERE idempotency_key = ?", (idem_key,)
        ).fetchone()
        return {
            "queued": cur.rowcount == 1,
            "deduplicated": cur.rowcount == 0,
            "idempotency_key": idem_key,
            "outbox_id": outbox_row["id"] if outbox_row else None,
            "event_type": event_type,
        }

    def enqueue_ew_result(
        self,
        *,
        monitor_id,
        root_incident_key,
        priority,
        period,
        ew_status,
        timestamp_ms,
        aggregates,
        downstream_impacts,
        event_version=1,
        is_root_cause=True,
    ):
        """Ghi sự kiện EW vào outbox bền vững trước khi đẩy ra OM."""
        st_upper = str(ew_status or "").strip().upper()
        if st_upper in LOCAL_ONLY_STATUS:
            return {"queued": False, "reason": "local_only_status", "ew_status": st_upper}
        if st_upper not in ALLOWED_OUTBOUND_STATUS:
            raise ValueError(f"Trạng thái EW không hợp lệ: {ew_status!r}")
        if not is_root_cause:
            return {"queued": False, "reason": "child_impact_grouped_under_root"}

        id_map = self.get_id_map(monitor_id)
        if not id_map:
            raise KeyError(f"Chưa có ánh xạ om_id_map cho monitor_id={monitor_id}")

        om_status = ALLOWED_OUTBOUND_STATUS[st_upper]
        openmetadata_adapter.preview_test_result(
            id_map["test_case_fqn"], timestamp_ms, om_status, aggregates
        )

        ev_ver = int(event_version)
        c_hash = _content_hash(id_map["test_case_fqn"], timestamp_ms, om_status, ev_ver, aggregates)
        idem_key = f"{monitor_id}:{period}:v{ev_ver}:{om_status}:{timestamp_ms}:{c_hash}"
        now = _now_iso()
        cur = self.con.execute(
            """
            INSERT OR IGNORE INTO om_outbox(
                idempotency_key, monitor_id, asset_id, asset_fqn, test_case_fqn,
                root_incident_key, priority, period, event_version, timestamp_ms,
                om_status, aggregates_json, downstream_impacts_json, state,
                attempts, processing_attempts, write_attempts, content_hash,
                next_retry_at_ms, claimed_by, lease_expires_at_ms,
                last_error, remote_result_id, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, 0, 0, ?, 0, '', 0, '', '', ?, ?)
            """,
            (
                idem_key,
                monitor_id,
                id_map["asset_id"],
                id_map["asset_fqn"],
                id_map["test_case_fqn"],
                root_incident_key,
                priority,
                period,
                ev_ver,
                int(timestamp_ms),
                om_status,
                json.dumps(aggregates, ensure_ascii=False, sort_keys=True),
                json.dumps(downstream_impacts, ensure_ascii=False),
                c_hash,
                now,
                now,
            ),
        )
        self.con.commit()
        if cur.rowcount == 0:
            return {"queued": False, "duplicate": True, "idempotency_key": idem_key}
        return {
            "queued": True,
            "duplicate": False,
            "outbox_id": cur.lastrowid,
            "idempotency_key": idem_key,
            "content_hash": c_hash,
        }

    def manual_close_incident(
        self,
        root_incident_key,
        closed_at_ms,
        actor,
        verification_note,
        close_reason="đã sửa",
        verified_downstream_ids=None,
    ):
        """Đóng sự cố qua cổng chính sách bắt buộc của Worker (không cho đóng sai điều kiện)."""
        return self.transport.manual_close_incident(
            root_incident_key,
            closed_at_ms=closed_at_ms,
            actor=actor,
            verification_note=verification_note,
            close_reason=close_reason,
            verified_downstream_ids=verified_downstream_ids,
            enforce_policy=True,
        )

    def _log_reconcile(self, outbox_id, monitor_id, action, detail):
        self.con.execute(
            """
            INSERT INTO om_reconcile_log(outbox_id, monitor_id, action, detail, created_at)
            VALUES(?, ?, ?, ?, ?)
            """,
            (outbox_id, monitor_id, action, detail, _now_iso()),
        )

    def _emit_notification_once(self, occurrence_id, root_incident_key, priority, om_task_id, downstream_impacts, event_kind):
        """Phát tối đa 1 thông báo cho mỗi (occurrence_id, mức ưu tiên, kênh chính)."""
        dedupe_key = f"{occurrence_id}:{event_kind}:{priority}:{self.primary_channel}"
        payload = {
            "occurrence_id": occurrence_id,
            "root_incident_key": root_incident_key,
            "priority": priority,
            "event_kind": event_kind,
            "om_task_id": om_task_id,
            "downstream_count": len(downstream_impacts),
            "channel": self.primary_channel,
        }
        cur = self.con.execute(
            """
            INSERT OR IGNORE INTO om_notifications_sent(
                dedupe_key, root_incident_key, priority, channel, om_task_id, payload_json, sent_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?)
            """,
            (
                dedupe_key,
                root_incident_key,
                priority,
                self.primary_channel,
                om_task_id,
                json.dumps(payload, ensure_ascii=False),
                _now_iso(),
            ),
        )
        if cur.rowcount == 1:
            self.delivered_notifications.append(payload)
            return True
        return False

    def _update_id_map_incident(self, monitor_id, incident, task):
        if not incident:
            return
        inc_id = incident.get("id", "")
        task_id = (task or {}).get("id") or incident.get("task_id") or ""
        self.con.execute(
            """
            UPDATE om_id_map
               SET om_incident_id = ?, om_task_id = ?, updated_at = ?
             WHERE monitor_id = ?
            """,
            (inc_id, task_id, _now_iso(), monitor_id),
        )

    def _claim_batch(self, batch_size, now_ms):
        """Nhận lô bản ghi nguyên tử bằng BEGIN IMMEDIATE + lease để an toàn khi 2 worker chạy song song."""
        self.con.execute("BEGIN IMMEDIATE")
        try:
            rows = self.con.execute(
                """
                SELECT * FROM om_outbox
                 WHERE (
                     (state IN ('pending', 'failed_retryable') AND next_retry_at_ms <= ?)
                     OR (state = 'in_progress' AND lease_expires_at_ms <= ?)
                 )
                 ORDER BY timestamp_ms ASC, event_version ASC, id ASC
                 LIMIT ?
                """,
                (now_ms, now_ms, int(batch_size)),
            ).fetchall()

            claimed = []
            lease_until = now_ms + self.lease_ms
            now_iso = _now_iso()
            for r in rows:
                new_proc = int(r["processing_attempts"]) + 1
                new_lease_ver = int(r["lease_version"]) + 1 if "lease_version" in r.keys() else 1
                self.con.execute(
                    """
                    UPDATE om_outbox
                       SET state = 'in_progress',
                           claimed_by = ?,
                           lease_expires_at_ms = ?,
                           lease_version = ?,
                           processing_attempts = ?,
                           attempts = ?,
                           updated_at = ?
                     WHERE id = ?
                    """,
                    (self.worker_id, lease_until, new_lease_ver, new_proc, new_proc, now_iso, r["id"]),
                )
                d = dict(r)
                d["processing_attempts"] = new_proc
                d["attempts"] = new_proc
                d["claimed_by"] = self.worker_id
                d["lease_version"] = new_lease_ver
                claimed.append(d)
            self.con.commit()
            return claimed
        except Exception:
            self.con.rollback()
            raise

    def _owns_lease(self, ob_id, lease_version):
        """F-28 (F-26 ban đầu): Kiểm tra fencing token (claimed_by, lease_version, state='in_progress')."""
        row = self.con.execute(
            """
            SELECT 1 FROM om_outbox
             WHERE id = ? AND claimed_by = ? AND lease_version = ? AND state = 'in_progress'
            """,
            (ob_id, self.worker_id, int(lease_version)),
        ).fetchone()
        return row is not None

    def _fenced_update(self, sql, params):
        """Thực thi UPDATE có điều kiện fencing token; trả True nếu còn giữ lease, False nếu mất lease."""
        cur = self.con.execute(sql, params)
        return cur.rowcount == 1

    def _move_to_dlq(self, row, reason):
        now_iso = _now_iso()
        ok = self._fenced_update(
            """
            UPDATE om_outbox
               SET state = 'dead_letter', last_error = ?, claimed_by = '', lease_expires_at_ms = 0, updated_at = ?
             WHERE id = ? AND claimed_by = ? AND lease_version = ? AND state = 'in_progress'
            """,
            (reason, now_iso, row["id"], self.worker_id, int(row["lease_version"])),
        )
        if not ok:
            return False
        self.con.execute(
            """
            INSERT OR REPLACE INTO om_dead_letter_queue(
                outbox_id, idempotency_key, monitor_id, root_incident_key, priority,
                processing_attempts, write_attempts, reason, payload_json, dead_lettered_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["idempotency_key"],
                row["monitor_id"],
                row["root_incident_key"],
                row["priority"],
                row["processing_attempts"],
                row["write_attempts"],
                reason,
                row["aggregates_json"],
                now_iso,
            ),
        )
        self._log_reconcile(
            row["id"],
            row["monitor_id"],
            "moved_to_dlq",
            f"Vượt ngưỡng max_retries={self.max_retries} (priority={row['priority']}): {reason}",
        )
        return True

    def flush_outbox(self, batch_size=50, now_ms=None):
        """Xả outbox theo thứ tự thời gian (timestamp_ms, event_version, id) có fencing token & đối soát."""
        if not self.publisher_enabled:
            return {
                "publisher_enabled": False,
                "sent": 0,
                "reconciled": 0,
                "ignored_stale": 0,
                "retryable": 0,
                "dead_lettered": 0,
                "lease_lost": 0,
            }

        cur_ms = _now_ms() if now_ms is None else int(now_ms)
        claimed_rows = self._claim_batch(batch_size=batch_size, now_ms=cur_ms)
        return self._process_claimed_rows(claimed_rows, cur_ms=cur_ms)

    def _process_claimed_rows(self, claimed_rows, cur_ms, _force_error=None):
        """Xử lý danh sách bản ghi đã nhận lease; mọi cập nhật trạng thái đều kiểm tra fencing token (F-28)."""
        stats = {
            "publisher_enabled": True,
            "sent": 0,
            "reconciled": 0,
            "ignored_stale": 0,
            "retryable": 0,
            "dead_lettered": 0,
            "lease_lost": 0,
        }

        for idx, row in enumerate(claimed_rows):
            ob_id = row["id"]
            lease_ver = int(row.get("lease_version", 0))
            tc_fqn = row["test_case_fqn"]
            ts = int(row["timestamp_ms"])
            ev_ver = int(row["event_version"])
            status = row["om_status"]
            root_key = row["root_incident_key"]
            impacts = json.loads(row["downstream_impacts_json"])
            aggregates = json.loads(row["aggregates_json"])
            c_hash = row["content_hash"] or _content_hash(tc_fqn, ts, status, ev_ver, aggregates)

            try:
                if _force_error is not None:
                    raise _force_error

                # Kiểm tra fencing token trước khi gọi mạng/ghi nhận
                if not self._owns_lease(ob_id, lease_ver):
                    self._log_reconcile(
                        ob_id,
                        row["monitor_id"],
                        "lease_lost_fenced",
                        f"Worker {self.worker_id} mất lease (v{lease_ver}); bỏ qua xử lý.",
                    )
                    self.con.commit()
                    stats["lease_lost"] += 1
                    continue

                # 1. Kiểm tra sự kiện đến muộn so với incident đã đóng (chỉ bỏ qua khi ts < closed_at_ms!)
                remote_inc = self.transport.get_incident(root_key)
                if (
                    remote_inc
                    and remote_inc.get("status") == "Resolved"
                    and remote_inc.get("closed_at_ms") is not None
                    and ts < int(remote_inc["closed_at_ms"])
                ):
                    ok = self._fenced_update(
                        """
                        UPDATE om_outbox
                           SET state = 'ignored_stale', claimed_by = '', lease_expires_at_ms = 0, updated_at = ?
                         WHERE id = ? AND claimed_by = ? AND lease_version = ? AND state = 'in_progress'
                        """,
                        (_now_iso(), ob_id, self.worker_id, lease_ver),
                    )
                    if not ok:
                        self._log_reconcile(ob_id, row["monitor_id"], "lease_lost_fenced", f"Mất lease v{lease_ver} trước ignored_stale.")
                        self.con.commit()
                        stats["lease_lost"] += 1
                        continue
                    self._log_reconcile(
                        ob_id,
                        row["monitor_id"],
                        "stale_after_close_ignored",
                        f"Sự kiện ts={ts} cũ hơn mốc đóng {remote_inc['closed_at_ms']}; không mở lại incident.",
                    )
                    self.con.commit()
                    stats["ignored_stale"] += 1
                    continue

                # 2. Nếu trước đó đã từng thử ghi (write_attempts > 0) -> đọc lại đối soát CẢ NỘI DUNG + PHIÊN BẢN
                if int(row["write_attempts"]) > 0:
                    existing_results = self.transport.list_test_case_results(tc_fqn)
                    matched = next(
                        (
                            r
                            for r in existing_results
                            if r["timestamp"] == ts
                            and r["testCaseStatus"] == status
                            and int(r.get("event_version", 1)) == ev_ver
                            and r.get("content_hash", "") == c_hash
                        ),
                        None,
                    )
                    if matched is not None:
                        inc_now = self.transport.get_incident(root_key)
                        ok = self._fenced_update(
                            """
                            UPDATE om_outbox
                               SET state = 'reconciled', remote_result_id = ?, last_error = '',
                                   claimed_by = '', lease_expires_at_ms = 0, updated_at = ?
                             WHERE id = ? AND claimed_by = ? AND lease_version = ? AND state = 'in_progress'
                            """,
                            (matched["id"], _now_iso(), ob_id, self.worker_id, lease_ver),
                        )
                        if not ok:
                            self._log_reconcile(ob_id, row["monitor_id"], "lease_lost_fenced", f"Mất lease v{lease_ver} trước reconciled.")
                            self.con.commit()
                            stats["lease_lost"] += 1
                            continue
                        self._update_id_map_incident(row["monitor_id"], inc_now, None)
                        if status == "Failed" and inc_now:
                            self._emit_notification_once(
                                inc_now["id"],
                                root_key,
                                inc_now["priority"],
                                inc_now["task_id"],
                                inc_now.get("downstream_impacts") or impacts,
                                "incident_active",
                            )
                        self._log_reconcile(
                            ob_id,
                            row["monitor_id"],
                            "readback_reconciled",
                            f"Khớp kết quả {matched['id']} (v{ev_ver}, hash={c_hash}) trên OM; bỏ qua ghi trùng.",
                        )
                        self.con.commit()
                        stats["reconciled"] += 1
                        continue

                # 3. Phân luồng theo loại sự kiện (F-40): Metadata/PriorityChanged KHÔNG tạo TestCaseResult!
                ev_type = str(row.get("event_type") or "MeasurementRecorded")
                row["write_attempts"] = int(row["write_attempts"]) + 1
                ok_w = self._fenced_update(
                    """
                    UPDATE om_outbox
                       SET write_attempts = ?, updated_at = ?
                     WHERE id = ? AND claimed_by = ? AND lease_version = ? AND state = 'in_progress'
                    """,
                    (row["write_attempts"], _now_iso(), ob_id, self.worker_id, lease_ver),
                )
                self.con.commit()
                if not ok_w:
                    self._log_reconcile(ob_id, row["monitor_id"], "lease_lost_fenced", f"Mất lease v{lease_ver} trước write_attempts.")
                    self.con.commit()
                    stats["lease_lost"] += 1
                    continue

                if ev_type in METADATA_ONLY_EVENT_TYPES:
                    resp = self.transport.patch_incident_metadata(
                        root_key,
                        priority=row["priority"],
                        downstream_impacts=impacts,
                        event_type=ev_type,
                        ts_ms=ts,
                    )
                else:
                    method, path, body = openmetadata_adapter.preview_test_result(
                        tc_fqn, ts, status, aggregates
                    )
                    resp = self.transport.post_test_case_result(
                        method,
                        path,
                        body,
                        root_key,
                        row["priority"],
                        impacts,
                        event_version=ev_ver,
                        content_hash=c_hash,
                    )
                inc_out = resp["incident"]

                # F-28: Xác minh lại fencing token TRƯỚC KHI ghi 'sent', cập nhật id_map hoặc phát thông báo!
                ok_sent = self._fenced_update(
                    """
                    UPDATE om_outbox
                       SET state = 'sent', remote_result_id = ?, last_error = '',
                           claimed_by = '', lease_expires_at_ms = 0, updated_at = ?
                     WHERE id = ? AND claimed_by = ? AND lease_version = ? AND state = 'in_progress'
                    """,
                    (resp["result"]["id"], _now_iso(), ob_id, self.worker_id, lease_ver),
                )
                if not ok_sent:
                    self._log_reconcile(ob_id, row["monitor_id"], "lease_lost_fenced", f"Mất lease v{lease_ver} trước khi ghi sent.")
                    self.con.commit()
                    stats["lease_lost"] += 1
                    continue

                self._update_id_map_incident(row["monitor_id"], inc_out, resp["task"])
                if inc_out and (
                    resp.get("state_event") == "escalated"
                    or (
                        status == "Failed"
                        and resp.get("state_event") in ("opened", "reopened_new_occurrence", "updated")
                    )
                ):
                    self._emit_notification_once(
                        inc_out["id"],
                        root_key,
                        inc_out["priority"],
                        inc_out["task_id"],
                        inc_out.get("downstream_impacts") or impacts,
                        "incident_active",
                    )
                if resp.get("state_event") == "ignored_older_success":
                    self._log_reconcile(
                        ob_id,
                        row["monitor_id"],
                        "older_success_did_not_override_failed",
                        f"Success ts={ts} cũ hơn mốc Failed mới nhất trên {root_key}; giữ nguyên Failed.",
                    )
                self.con.commit()
                stats["sent"] += 1

            except (ConnectionError, TimeoutError) as exc:
                err_msg = str(exc)
                if int(row["processing_attempts"]) >= self.max_retries:
                    moved = self._move_to_dlq(row, err_msg)
                    if not moved:
                        self._log_reconcile(ob_id, row["monitor_id"], "lease_lost_fenced", f"Worker {self.worker_id} mất lease v{lease_ver} khi lỗi; không ghi DLQ.")
                        self.con.commit()
                        stats["lease_lost"] += 1
                    else:
                        self.con.commit()
                        stats["dead_lettered"] += 1
                else:
                    delay_ms = self.base_backoff_ms * (2 ** max(0, int(row["processing_attempts"]) - 1))
                    next_at = cur_ms + delay_ms
                    ok_retry = self._fenced_update(
                        """
                        UPDATE om_outbox
                           SET state = 'failed_retryable', last_error = ?,
                               next_retry_at_ms = ?, claimed_by = '', lease_expires_at_ms = 0, updated_at = ?
                         WHERE id = ? AND claimed_by = ? AND lease_version = ? AND state = 'in_progress'
                        """,
                        (err_msg, next_at, _now_iso(), ob_id, self.worker_id, lease_ver),
                    )
                    if not ok_retry:
                        self._log_reconcile(ob_id, row["monitor_id"], "lease_lost_fenced", f"Worker {self.worker_id} mất lease v{lease_ver} khi timeout muộn; không ghi đè state.")
                        self.con.commit()
                        stats["lease_lost"] += 1
                    else:
                        self._log_reconcile(ob_id, row["monitor_id"], "retryable_error", err_msg)
                        self.con.commit()
                        stats["retryable"] += 1
                # Nếu mất kết nối hoàn toàn, chỉ trả lại các bản ghi còn lại MÀ WORKER NÀY CÒN GIỮ LEASE!
                if isinstance(exc, ConnectionError):
                    for rem_r in claimed_rows[idx + 1:]:
                        self.con.execute(
                            """
                            UPDATE om_outbox
                               SET state = 'pending',
                                   processing_attempts = MAX(0, processing_attempts - 1),
                                   attempts = MAX(0, attempts - 1),
                                   claimed_by = '',
                                   lease_expires_at_ms = 0
                             WHERE id = ? AND claimed_by = ? AND lease_version = ? AND state = 'in_progress'
                            """,
                            (rem_r["id"], self.worker_id, int(rem_r.get("lease_version", 0))),
                        )
                    self.con.commit()
                    break

        return stats
