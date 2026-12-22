"""SP-03 (Offline): Transport giả OpenMetadata, ánh xạ ID, Outbox bền vững & Đối soát.

Thuần offline (không mở socket, không gọi mạng, không dùng token hay máy chủ OM thật).
Tuân thủ hợp đồng SP-01 trong openmetadata_adapter.py:
- Mọi TestCaseResult đều đi qua openmetadata_adapter.preview_test_result(...)
- Tách riêng asset_id, asset_fqn, test_case_id, test_case_fqn, om_incident_id, om_task_id.
- Không truyền autoCloseIncident (Q-59 đang mở); Success KHÔNG tự đóng incident.
- WARN / SKIP / SHADOW / MISSING giữ cục bộ, không ép thành Success.
- Một lỗi gốc tạo đúng một việc (1 incident + 1 task), giữ nguyên 3 ảnh hưởng, không mất P1, không phát thông báo kép.
"""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import sqlite3

import openmetadata_adapter

MIGRATION_ID = "sp03_om_sync_outbox_v1"

# Chỉ 2 trạng thái đã xác nhận được phép đẩy ra OM ở giai đoạn pilot (docs/SP01_OM_OFFLINE.md).
ALLOWED_OUTBOUND_STATUS = {
    "FAIL": "Failed",
    "FAILED": "Failed",
    "PASS": "Success",
    "SUCCESS": "Success",
}
LOCAL_ONLY_STATUS = {"WARN", "SKIP", "SHADOW", "MISSING", "UNKNOWN"}


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _stable_uuid(prefix, seed):
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}-{digest}"


def migrate_up(con):
    """Tạo các bảng ánh xạ ID, outbox, chống trùng thông báo và log đối soát (idempotent)."""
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
    con.commit()
    return MIGRATION_ID


def migrate_down(con):
    """Quay lui hoàn toàn schema SP-03."""
    for tbl in ("om_reconcile_log", "om_notifications_sent", "om_outbox", "om_id_map"):
        con.execute(f"DROP TABLE IF EXISTS {tbl}")
    row = con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='om_schema_migrations'"
    ).fetchone()
    if row:
        con.execute("DELETE FROM om_schema_migrations WHERE migration_id = ?", (MIGRATION_ID,))
    con.commit()
    return True


class FakeOMTransport:
    """Transport giả lập OpenMetadata trong bộ nhớ (không socket, hỗ trợ tiêm lỗi).

    Mô phỏng:
    - PUT /dataQuality/testCases (tách riêng test_case_id và test_case_fqn, cấm autoCloseIncident).
    - POST /dataQuality/testCases/testCaseResults/{fqn} (ghi kết quả, mở đúng 1 incident + 1 task cho lỗi gốc).
    - GET kết quả và incident để đọc lại đối soát (read-back reconciliation).
    - Tiêm lỗi: offline (mất kết nối) và fail_after_write_once (lỗi/timeout SAU KHI máy chủ đã ghi).
    """

    def __init__(self):
        self.offline = False
        self.fail_after_write_once = False
        self.test_cases = {}  # test_case_fqn -> dict
        self.results_by_fqn = {}  # test_case_fqn -> list[dict]
        self.incidents_by_root = {}  # root_key -> dict (giữ 1 việc gốc + 3 ảnh hưởng)
        self.tasks = {}  # task_id -> dict
        self.call_log = []

    def _check_online(self, op):
        self.call_log.append({"op": op, "offline": self.offline})
        if self.offline:
            raise ConnectionError(f"FakeOMTransport offline during {op}")

    def put_test_case(self, payload, asset_fqn):
        self._check_online("PUT testCases")
        # Q-59: cấm tự thêm autoCloseIncident vào payload tạo TestCase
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
        return deepcopy(record)

    def post_test_case_result(self, method, path, body, root_incident_key, priority, downstream_impacts):
        self._check_online(f"{method} {path}")
        if method != "POST" or not path.startswith("/dataQuality/testCases/testCaseResults/"):
            raise ValueError(f"Đường dẫn TestCaseResult không hợp lệ: {method} {path}")
        if "autoCloseIncident" in body:
            raise ValueError("Không được tự gửi autoCloseIncident khi Q-59 còn mở")

        tc_fqn = path.split("/dataQuality/testCases/testCaseResults/", 1)[1]
        ts = body["timestamp"]
        status = body["testCaseStatus"]
        results = self.results_by_fqn.setdefault(tc_fqn, [])

        # Máy chủ OM giả lưu kết quả (tránh trùng theo cùng cặp fqn + timestamp + status)
        existing_res = next(
            (r for r in results if r["timestamp"] == ts and r["testCaseStatus"] == status),
            None,
        )
        if existing_res is None:
            res_id = _stable_uuid("tcr", f"{tc_fqn}:{ts}:{status}")
            existing_res = {
                "id": res_id,
                "testCaseFQN": tc_fqn,
                "timestamp": ts,
                "testCaseStatus": status,
                "testResultValue": deepcopy(body["testResultValue"]),
            }
            results.append(existing_res)

        inc = self.incidents_by_root.get(root_incident_key)
        task = None
        if status == "Failed":
            if inc is None:
                inc_id = _stable_uuid("inc", root_incident_key)
                task_id = _stable_uuid("task", root_incident_key)
                inc = {
                    "id": inc_id,
                    "root_incident_key": root_incident_key,
                    "testCaseFQN": tc_fqn,
                    "priority": priority,
                    "status": "New",
                    "opened_at_ms": ts,
                    "closed_at_ms": None,
                    "task_id": task_id,
                    "downstream_impacts": deepcopy(downstream_impacts),
                    "latest_result_status": "Failed",
                    "manual_close_required": True,
                }
                self.incidents_by_root[root_incident_key] = inc
                self.tasks[task_id] = {
                    "id": task_id,
                    "incident_id": inc_id,
                    "root_incident_key": root_incident_key,
                    "priority": priority,
                    "status": "Open",
                    "assignee": None,
                    "downstream_impacts": deepcopy(downstream_impacts),
                }
            elif inc["status"] != "Resolved":
                # Cùng lỗi gốc đang mở -> cập nhật bằng chứng, KHÔNG tạo việc mới
                inc["latest_result_status"] = "Failed"
                inc["downstream_impacts"] = deepcopy(downstream_impacts)
            task = self.tasks.get(inc["task_id"])
        elif status == "Success":
            if inc is not None and inc["status"] != "Resolved":
                # Q-59: Ghi nhận đo lại đạt nhưng TUYỆT ĐỐI KHÔNG tự đóng sự cố!
                inc["latest_result_status"] = "Success"
                inc["remeasured_ok_at_ms"] = ts
                inc["manual_close_required"] = True
                task = self.tasks.get(inc["task_id"])

        # Mô phỏng lỗi mạng / timeout XẢY RA SAU KHI máy chủ đã ghi thành công!
        if self.fail_after_write_once:
            self.fail_after_write_once = False
            raise TimeoutError("Simulated timeout after server write")

        return {
            "result": deepcopy(existing_res),
            "incident": deepcopy(inc) if inc else None,
            "task": deepcopy(task) if task else None,
        }

    def list_test_case_results(self, tc_fqn):
        self._check_online(f"GET testCaseResults/{tc_fqn}")
        return deepcopy(self.results_by_fqn.get(tc_fqn, []))

    def get_incident(self, root_incident_key):
        self._check_online(f"GET incident/{root_incident_key}")
        inc = self.incidents_by_root.get(root_incident_key)
        return deepcopy(inc) if inc else None

    def manual_close_incident(self, root_incident_key, closed_at_ms, actor, verification_note):
        self._check_online(f"POST manual_close/{root_incident_key}")
        inc = self.incidents_by_root.get(root_incident_key)
        if not inc:
            raise KeyError(f"Không tìm thấy incident {root_incident_key}")
        inc["status"] = "Resolved"
        inc["closed_at_ms"] = closed_at_ms
        inc["closed_by"] = actor
        inc["verification_note"] = verification_note
        task = self.tasks.get(inc["task_id"])
        if task:
            task["status"] = "Closed"
        return deepcopy(inc)


class OfflineIntegrationWorker:
    """Worker đồng bộ SP-03: quản lý ID map, outbox bền vững, đối soát và chống thông báo kép."""

    def __init__(self, con, transport, primary_channel="om_inbox", publisher_enabled=True):
        self.con = con
        self.con.row_factory = sqlite3.Row
        self.transport = transport
        self.primary_channel = primary_channel
        self.publisher_enabled = publisher_enabled
        self.delivered_notifications = []
        migrate_up(self.con)

    def ensure_test_case(self, monitor_id, asset_id, asset_fqn, test_definition_fqn, met_id="MET-01", method="SLA"):
        """Tạo/cập nhật TestCase qua transport giả và lưu tách biệt các ID trong om_id_map."""
        # Kiểm tra hình thức bằng đúng hàm hợp đồng SP-01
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
        """Ghi sự kiện EW vào outbox bền vững trước khi đẩy ra OM.

        - WARN/SKIP/SHADOW/MISSING -> giữ cục bộ (KHÔNG đẩy ra OM, KHÔNG ép thành Success).
        - Sự cố con (is_root_cause=False) -> gắn kèm vào danh sách ảnh hưởng, KHÔNG tạo việc riêng.
        - Trùng idempotency_key -> bỏ qua an toàn (chống gửi lặp).
        """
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
        # Kiểm tra hợp đồng SP-01 ngay lúc enqueue để không bao giờ đưa dữ liệu rác/dòng thô vào outbox!
        openmetadata_adapter.preview_test_result(
            id_map["test_case_fqn"], timestamp_ms, om_status, aggregates
        )

        idem_key = f"{monitor_id}:{period}:v{int(event_version)}:{om_status}:{timestamp_ms}"
        now = _now_iso()
        cur = self.con.execute(
            """
            INSERT OR IGNORE INTO om_outbox(
                idempotency_key, monitor_id, asset_id, asset_fqn, test_case_fqn,
                root_incident_key, priority, period, event_version, timestamp_ms,
                om_status, aggregates_json, downstream_impacts_json, state,
                attempts, last_error, remote_result_id, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, '', '', ?, ?)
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
                int(event_version),
                timestamp_ms,
                om_status,
                json.dumps(aggregates, ensure_ascii=False, sort_keys=True),
                json.dumps(downstream_impacts, ensure_ascii=False),
                now,
                now,
            ),
        )
        self.con.commit()
        if cur.rowcount == 0:
            return {"queued": False, "duplicate": True, "idempotency_key": idem_key}
        return {"queued": True, "duplicate": False, "outbox_id": cur.lastrowid, "idempotency_key": idem_key}

    def _log_reconcile(self, outbox_id, monitor_id, action, detail):
        self.con.execute(
            """
            INSERT INTO om_reconcile_log(outbox_id, monitor_id, action, detail, created_at)
            VALUES(?, ?, ?, ?, ?)
            """,
            (outbox_id, monitor_id, action, detail, _now_iso()),
        )

    def _emit_primary_notification_once(self, root_incident_key, priority, om_task_id, downstream_impacts):
        """Phát tối đa 1 thông báo trên 1 kênh chính cho 1 lỗi gốc (chống thông báo kép)."""
        dedupe_key = f"{root_incident_key}:incident_opened:{self.primary_channel}"
        payload = {
            "root_incident_key": root_incident_key,
            "priority": priority,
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

    def flush_outbox(self):
        """Đẩy hàng đợi theo đúng thứ tự thời gian (timestamp_ms ASC, id ASC) có đọc lại đối soát."""
        if not self.publisher_enabled:
            return {
                "publisher_enabled": False,
                "sent": 0,
                "reconciled": 0,
                "ignored_stale": 0,
                "retryable": 0,
            }

        rows = self.con.execute(
            """
            SELECT * FROM om_outbox
             WHERE state IN ('pending', 'failed_retryable')
             ORDER BY timestamp_ms ASC, id ASC
            """
        ).fetchall()

        stats = {
            "publisher_enabled": True,
            "sent": 0,
            "reconciled": 0,
            "ignored_stale": 0,
            "retryable": 0,
        }

        for row in rows:
            ob_id = row["id"]
            tc_fqn = row["test_case_fqn"]
            ts = row["timestamp_ms"]
            status = row["om_status"]
            root_key = row["root_incident_key"]
            impacts = json.loads(row["downstream_impacts_json"])
            aggregates = json.loads(row["aggregates_json"])

            try:
                # 1. Kiểm tra sự kiện đến muộn (stale) so với incident đã đóng thủ công
                remote_inc = self.transport.get_incident(root_key)
                if (
                    remote_inc
                    and remote_inc.get("status") == "Resolved"
                    and remote_inc.get("closed_at_ms") is not None
                    and ts < remote_inc["closed_at_ms"]
                ):
                    self.con.execute(
                        "UPDATE om_outbox SET state = 'ignored_stale', updated_at = ? WHERE id = ?",
                        (_now_iso(), ob_id),
                    )
                    self._log_reconcile(
                        ob_id,
                        row["monitor_id"],
                        "stale_after_close_ignored",
                        f"Sự kiện ts={ts} cũ hơn mốc đóng {remote_inc['closed_at_ms']}; không mở lại incident.",
                    )
                    self.con.commit()
                    stats["ignored_stale"] += 1
                    continue

                # 2. Nếu là lần thử lại -> đọc lại kết quả từ OM để đối soát (chống ghi lặp sau timeout)
                if row["attempts"] > 0:
                    existing_results = self.transport.list_test_case_results(tc_fqn)
                    matched = next(
                        (
                            r
                            for r in existing_results
                            if r["timestamp"] == ts and r["testCaseStatus"] == status
                        ),
                        None,
                    )
                    if matched is not None:
                        inc_now = self.transport.get_incident(root_key)
                        self._update_id_map_incident(row["monitor_id"], inc_now, None)
                        if status == "Failed" and inc_now:
                            self._emit_primary_notification_once(
                                root_key, row["priority"], inc_now["task_id"], impacts
                            )
                        self.con.execute(
                            """
                            UPDATE om_outbox
                               SET state = 'reconciled', remote_result_id = ?, last_error = '', updated_at = ?
                             WHERE id = ?
                            """,
                            (matched["id"], _now_iso(), ob_id),
                        )
                        self._log_reconcile(
                            ob_id,
                            row["monitor_id"],
                            "readback_reconciled",
                            f"Phát hiện kết quả {matched['id']} đã tồn tại trên OM sau lỗi trước đó; bỏ qua ghi trùng.",
                        )
                        self.con.commit()
                        stats["reconciled"] += 1
                        continue

                # 3. Dựng yêu cầu chuẩn SP-01 qua preview_test_result rồi gửi qua transport giả
                method, path, body = openmetadata_adapter.preview_test_result(
                    tc_fqn, ts, status, aggregates
                )
                self.con.execute(
                    "UPDATE om_outbox SET attempts = attempts + 1, updated_at = ? WHERE id = ?",
                    (_now_iso(), ob_id),
                )
                self.con.commit()

                resp = self.transport.post_test_case_result(
                    method, path, body, root_key, row["priority"], impacts
                )
                self._update_id_map_incident(row["monitor_id"], resp["incident"], resp["task"])
                if status == "Failed" and resp["incident"]:
                    self._emit_primary_notification_once(
                        root_key, row["priority"], resp["incident"]["task_id"], impacts
                    )
                self.con.execute(
                    """
                    UPDATE om_outbox
                       SET state = 'sent', remote_result_id = ?, last_error = '', updated_at = ?
                     WHERE id = ?
                    """,
                    (resp["result"]["id"], _now_iso(), ob_id),
                )
                self.con.commit()
                stats["sent"] += 1
            except (ConnectionError, TimeoutError) as exc:
                self.con.execute(
                    """
                    UPDATE om_outbox
                       SET state = 'failed_retryable', last_error = ?, updated_at = ?
                     WHERE id = ?
                    """,
                    (str(exc), _now_iso(), ob_id),
                )
                self._log_reconcile(ob_id, row["monitor_id"], "retryable_error", str(exc))
                self.con.commit()
                stats["retryable"] += 1
                # Nếu đang mất kết nối hoàn toàn, dừng vòng lặp để giữ nguyên thứ tự hàng đợi
                if isinstance(exc, ConnectionError):
                    break

        return stats
