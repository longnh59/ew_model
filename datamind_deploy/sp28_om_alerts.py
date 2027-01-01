"""DEC-85: OpenMetadata là một kênh thông báo. Sự cố của giám sát thành kết quả test case, cảnh báo (Alert) của OpenMetadata gửi tới người nhận.

Chỉ ghi khi quản trị viên chọn kênh này và bật gửi thật. Chỉ ghi số tổng hợp, không ghi dòng dữ liệu (R-25).
"""
from __future__ import annotations

from datetime import datetime
import json
import logging
from typing import Any
import urllib.error
import uuid

import delivery_reliability as dr
import openmetadata_adapter as om_adapter
import sp26_om_tests as sp26

import engine as dq_engine

log = logging.getLogger(__name__)
DEFINITION = sp26.OWN_DEFINITION
RECOVERY = "RECOVERY-"
FAILED_ONLY = {"name": "GetTestCaseStatusUpdates", "effect": "include", "prefixCondition": "AND",
               "arguments": [{"name": "testResultList", "input": ["Failed"]}]}
RECIPIENTS = {"Owners": "Chủ sở hữu bảng", "Admins": "Quản trị viên OpenMetadata", "Followers": "Người theo dõi bảng"}
# Mỗi việc cần một trong các quyền liệt kê
NEEDED = (("tạo test case và ghi kết quả (EditTests trên bảng)", ("table", "EditTests"), ("testCase", "Create")),
          ("tạo loại test (Create trên TestDefinition)", ("testDefinition", "Create")),
          ("tạo cảnh báo (Create trên EventSubscription)", ("eventSubscription", "Create")))
CHANNELS = {"Email": "Email", "Slack": "Slack", "MsTeams": "Microsoft Teams", "GChat": "Google Chat"}


def _ms(iso: str | None) -> int:
    return int(datetime.fromisoformat(str(iso)).timestamp() * 1000)


def explain(exc: BaseException, what: str) -> str:
    code = getattr(exc, "code", None)
    if code in (401, 403):
        return f"Tài khoản đồng bộ chưa có quyền {what} trong OpenMetadata."
    if code == 404:
        return f"OpenMetadata không có đối tượng cần để {what} (HTTP 404)."
    return f"OpenMetadata không nhận yêu cầu {what} ({f'HTTP {code}' if code else type(exc).__name__})."


def describe(alert: dict[str, Any]) -> dict[str, Any] | None:
    """Một cảnh báo ở dạng gọn; None khi không theo dõi test case. Không trả địa chỉ hay khóa của kênh nhận."""
    if "testCase" not in (alert.get("resources") or (alert.get("filteringRules") or {}).get("resources") or []):
        return None
    inp = alert.get("input") or {}
    args = lambda items: [v for f in items or [] for a in f.get("arguments") or [] for v in a.get("input") or []]
    statuses = args(x for x in inp.get("actions") or [] if x.get("name") in ("GetTestCaseStatusUpdates", "GetTestCaseStatusUpdatesUnderSuite"))
    return {
        "name": str(alert.get("name") or ""), "title": str(alert.get("displayName") or alert.get("name") or ""),
        "enabled": alert.get("enabled", True) is not False,
        "on_failed": not inp.get("actions") or "Failed" in statuses,
        "scope": args(inp.get("filters")),
        "to": [f"{RECIPIENTS.get(d.get('category'), 'Địa chỉ khai báo trong OpenMetadata' if d.get('category') == 'External' else str(d.get('category')))}"
               f" qua {CHANNELS.get(d.get('type'), str(d.get('type')))}" for d in alert.get("destinations") or [] if d.get("enabled", True) is not False],
    }


class OmAlerts:
    def __init__(self, svc: Any) -> None:
        self.svc = svc

    def adapter(self) -> Any:
        return getattr(self.svc.iam, "adapter", None)

    # ---------- Kết quả đo -> test case ----------
    def publish(self, incident_id: str) -> dr.TransportResponse:
        """Một sự cố (hoặc RECOVERY-<sự cố> khi đã đóng) thành một kết quả test case. Gửi lại không tạo kết quả trùng vì giữ nguyên thời điểm đo."""
        closed = incident_id.startswith(RECOVERY)
        iid = incident_id.removeprefix(RECOVERY)
        with self.svc._lock:
            row = self.svc.con.execute(
                "SELECT i.*, m.name_vi FROM spm05_incident i LEFT JOIN spm05_monitor m ON m.monitor_id=i.monitor_id WHERE i.incident_id=?", (iid,)).fetchone()
        adapter = self.adapter()
        if row is None or adapter is None:
            return dr.TransportResponse(ok=False, http_status=None, accepted_by_receiver=False, use_fallback=True, error="Chưa kết nối OpenMetadata.")
        if row["monitor_id"].startswith("OM-"):  # kết quả này do chính OpenMetadata đo và đã có ở đó
            return dr.TransportResponse(ok=True, http_status=200, accepted_by_receiver=True, ack_id=f"om-{iid}")
        if row["incident_status"] == "RESOLVED" and not closed:
            return dr.TransportResponse(ok=False, http_status=None, accepted_by_receiver=False, suppressed=True, error="Sự cố đã đóng trước khi gửi.")
        last = json.loads(row["occurrences_json"] or "[]")[-1:] or [json.loads(row["original_evidence_json"] or "{}")]
        text = f"Đã đóng ở Early Warning: {row['close_reason']}." if closed else f"[{row['priority']}] {row['description_vi']}"
        result: dict[str, Any] = {
            "timestamp": _ms(row["closed_at"] if closed else last[0].get("measured_at") or row["detected_at"]),
            "testCaseStatus": "Success" if closed else "Failed",
            "result": dq_engine.sanitize_notification_message(f"{text} Mã sự cố {iid}.", "aggregate_only"),
            "testResultValue": [] if closed or row["observed_value"] is None else [{"name": "observed_value", "value": str(row["observed_value"])}],
        }
        what = "ghi test case và kết quả test"
        try:
            self._ensure_definition(adapter)
            tc = adapter._req("PUT", om_adapter.api_path("test_cases_upsert"), {
                "name": f"ew_{row['monitor_id']}", "displayName": row["name_vi"] or row["title"], "testDefinition": DEFINITION,
                "description": f"dq_ew giám sát {row['monitor_id']}, đo ở Early Warning.",
                # ponytail: test case mức bảng cho cả giám sát theo cột (tên cột nằm trong tên giám sát); tách mức cột khi cần lọc theo cột
                "entityLink": f"<#E::table::{row['asset_fqn']}>", "parameterValues": []})
            adapter._req("POST", om_adapter.api_path("test_result", fqn=tc["fullyQualifiedName"]), result)
            if closed:  # OpenMetadata tự mở incident khi Failed nhưng không tự đóng khi Success; gửi lại không đổi gì
                what = "đóng incident của test case"
                adapter._req("POST", om_adapter.api_path("test_incident_status"), {
                    "testCaseReference": tc["fullyQualifiedName"], "testCaseResolutionStatusType": "Resolved",
                    "testCaseResolutionStatusDetails": {"testCaseFailureReason": "FalsePositive" if row["close_reason"] == "báo động giả" else "Other",
                                                        "testCaseFailureComment": result["result"]}})
        except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
            log.warning("Chưa đẩy được sự cố %s sang OpenMetadata: %s", iid, exc)
            code = getattr(exc, "code", None)
            refused = code is not None and code < 500 and code != 429  # thiếu quyền, bảng không có ở OpenMetadata: thử lại cũng vậy
            return dr.TransportResponse(ok=False, http_status=code, accepted_by_receiver=False, retryable=not refused, use_fallback=refused, error=explain(exc, what))
        with self.svc._lock:
            self.svc.con.execute("UPDATE spm05_incident SET om_sync_status='SYNCED' WHERE incident_id=?", (iid,))
            self.svc.con.commit()
        return dr.TransportResponse(ok=True, http_status=200, accepted_by_receiver=True, ack_id=f"om-{incident_id}")

    @staticmethod
    def _ensure_definition(adapter: Any) -> None:
        try:
            adapter._req("GET", om_adapter.api_path("test_definition_by_name", name=DEFINITION))
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise
            adapter._req("POST", om_adapter.api_path("test_definitions"), {
                "name": DEFINITION, "displayName": "Giám sát Early Warning", "entityType": "TABLE",
                "description": "Kết quả do Early Warning đo và đẩy sang. OpenMetadata không tự chạy.",
                "testPlatforms": ["Other"], "parameterDefinition": []})  # "Other": bộ chạy test của OpenMetadata bỏ qua

    def on_close(self, inc: dict[str, Any], close_reason: str) -> None:
        """Đóng sự cố thì test case tương ứng trở lại Success; "không xử lý" thì dữ liệu vẫn lỗi nên giữ Failed."""
        if close_reason == "không xử lý" or inc["monitor_id"].startswith("OM-"):
            return
        sent = self.svc.outbox.con.execute("SELECT 1 FROM notification_delivery WHERE incident_id=? AND active_channel=? AND state=?",
                                    (inc["incident_id"], dr.OM_CHANNEL, dr.DeliveryState.DELIVERED)).fetchone()
        if sent:
            self.svc.outbox.create_and_enqueue(
                incident_id=RECOVERY + inc["incident_id"], idempotency_key=f"om-close-{inc['incident_id']}", priority=inc["priority"],
                primary_channel=dr.OM_CHANNEL, fallback_channel="", recipient="", message=f"Đóng sự cố {inc['incident_id']}")

    # ---------- Cảnh báo (Alert) ----------
    def overview(self) -> dict[str, Any]:
        """Cảnh báo test case đang có và những quyền còn thiếu. Chỉ đọc."""
        out: dict[str, Any] = {"connected": self.adapter() is not None, "alerts": [], "missing": [], "error": "", "manage_url": "",
                               "domains": sorted({str(d.get("fqn") or d.get("name")) for d in getattr(self.svc.iam, "domains_by_id", {}).values()} - {"None", ""}),
                               "recipients": RECIPIENTS, "channels": CHANNELS}
        adapter = self.adapter()
        if adapter is None:
            out["error"] = "Chưa kết nối OpenMetadata."
            return out
        base = self.svc.om_link_base()
        out["manage_url"] = f"{base}/observability/alerts" if base else ""
        try:
            raw = adapter._paginate(om_adapter.api_path("alerts"), {"alertType": "Observability", "fields": "filteringRules"})
            out["alerts"] = [x for x in map(describe, raw) if x]
        except (urllib.error.URLError, OSError, ValueError) as exc:
            log.warning("Chưa đọc được cảnh báo OpenMetadata: %s", exc)
            out["error"] = explain(exc, "xem cảnh báo")
        for label, *options in NEEDED:
            if self._denied(adapter, options):
                out["missing"].append(label)
        return out

    @staticmethod
    def _denied(adapter: Any, options: list[tuple[str, str]]) -> bool:
        """Chỉ True khi OpenMetadata trả lời rõ là không cho; không hỏi được thì không kết luận."""
        for resource, operation in options:
            try:
                perms = adapter._req("GET", om_adapter.api_path("permissions", resource=resource)).get("permissions") or []
            except (urllib.error.URLError, OSError, ValueError) as exc:
                log.warning("Chưa hỏi được quyền %s: %s", resource, exc)
                return False
            access = {str(p.get("operation")): str(p.get("access") or "").lower() for p in perms}
            if (access.get(operation) or access.get("All") or "") not in ("deny", "notallow"):
                return False
        return True

    def create(self, body: dict[str, Any]) -> dict[str, Any]:
        """Tạo cảnh báo gửi tới người có sẵn trong OpenMetadata, nên không cần địa chỉ hay khóa của kênh nhận."""
        title = " ".join(str(body.get("title") or "").split())
        domain, to, channel = (str(body.get(k) or "") for k in ("domain", "to", "channel"))
        if not 3 <= len(title) <= 100:
            return {"status_code": 400, "field": "title", "error": "Nhập tên cảnh báo từ 3 đến 100 ký tự."}
        if to not in RECIPIENTS or channel not in CHANNELS:
            return {"status_code": 400, "field": "to" if to not in RECIPIENTS else "channel", "error": "Chọn người nhận và kênh trong danh sách."}
        adapter = self.adapter()
        if adapter is None:
            return {"status_code": 409, "error": "Chưa kết nối OpenMetadata."}
        if domain and domain not in self.overview()["domains"]:
            return {"status_code": 400, "field": "domain", "error": "Miền không còn trong OpenMetadata."}
        filters = [{"name": "filterByDomain", "effect": "include", "prefixCondition": "AND", "arguments": [{"name": "domainList", "input": [domain]}]}] if domain else []
        try:
            made = adapter._req("POST", om_adapter.api_path("alerts"), {
                "name": f"dq-ew-{uuid.uuid4().hex[:8]}", "displayName": title, "description": "Tạo từ Early Warning.", "alertType": "Observability",
                "resources": ["testCase"], "enabled": True, "input": {"filters": filters, "actions": [FAILED_ONLY]},
                "destinations": [{"category": to, "type": channel, "enabled": True}]})
        except (urllib.error.URLError, OSError, ValueError) as exc:
            log.warning("Chưa tạo được cảnh báo OpenMetadata: %s", exc)
            return {"status_code": 502, "error": explain(exc, "tạo cảnh báo (Create trên EventSubscription)")}
        return {"status_code": 200, "name": str(made.get("name") or "")}
