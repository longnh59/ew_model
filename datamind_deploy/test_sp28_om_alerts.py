"""DEC-85: sự cố thành kết quả test case ở OpenMetadata, kênh dự phòng khi bị từ chối, không báo trùng."""
from __future__ import annotations

import unittest
import urllib.error

import test_sp22_flow_fixes as base
import sp26_om_tests as sp26

ADMIN, FQN = base.ADMIN, base.FQN


class _OM:
    base_url = "https://om.example"

    def __init__(self):
        self.calls, self.refuse, self.definition, self.deny = [], {}, False, set()

    def _req(self, method, path, body=None):
        self.calls.append((method, path, body))
        for key, code in self.refuse.items():
            if key in f"{method} {path}":
                raise urllib.error.HTTPError(path, code, "x", {}, None)
        if "/testDefinitions/name/" in path and not self.definition:
            raise urllib.error.HTTPError(path, 404, "x", {}, None)
        if path.endswith("/testDefinitions"):
            self.definition = True
        if path.startswith("/permissions/"):
            return {"permissions": [{"operation": o, "access": "deny" if path[13:] in self.deny else "allow"} for o in ("Create", "EditTests")]}
        if path.endswith("/testCases"):
            return {**body, "fullyQualifiedName": f"{FQN}.{body['name']}"}
        return body or {}

    def _paginate(self, path, params):
        return [{"name": "a", "resources": ["testCase"], "input": {"actions": [{"name": "GetTestCaseStatusUpdates", "arguments": [{"name": "testResultList", "input": ["Failed"]}]}]},
                 "destinations": [{"category": "External", "type": "Slack", "config": {"endpoint": "https://hooks.example/secret"}}]},
                {"name": "b", "resources": ["pipeline"]}]

    def results(self):
        return [b["testCaseStatus"] for m, p, b in self.calls if m == "POST" and "testCaseResults" in p]


class TestOmChannel(base._Base):
    def setUp(self):
        super().setUp()
        self.om = _OM()
        self.svc.om_alerts.adapter = lambda: self.om
        self.chat = []
        tr = self.svc.scheduler.outbox_worker.transport
        inner = tr._inner.send
        tr._inner.send = lambda **k: self.chat.append(k["channel"]) or inner(**{**k})
        self.svc.save_monitor(ADMIN, self.monitor(mode="ACTIVE", rule_spec={"fail_threshold": 0.01}))

    def cfg(self, **kw):
        cur = self.svc.config_store.get_section("notification_escalation")["value"]
        return self.svc.update_config_section(ADMIN, "notification_escalation", {**cur, "dry_run": False, "primary_channel": "openmetadata", "fallback_channel": "email", **kw}, reason="test")

    def breach(self, day="2026-12-20"):
        return self.svc.scheduler.run_single_monitor("MON-T", observed_for=day)["incident_id"]

    def row(self, iid):
        return self.svc.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (iid,)).fetchone()

    def test_incident_becomes_one_failed_result_and_closing_makes_it_pass(self):
        self.assertEqual(self.cfg()["status_code"], 200)
        iid = self.breach()
        self.assertEqual((self.row(iid)["notification_status"], self.row(iid)["om_sync_status"]), ("DELIVERED", "SYNCED"))
        self.breach("2026-12-21")  # cùng sự cố, OpenMetadata không báo lần nữa
        self.assertEqual((self.om.results(), self.chat), (["Failed"], []))
        case = next(b for m, p, b in self.om.calls if m == "PUT")
        self.assertEqual((case["entityLink"], case["testDefinition"]), (f"<#E::table::{FQN}>", sp26.OWN_DEFINITION))
        self.assertIsNone(sp26.normalize({**case, "description": "người dùng đã sửa", "testDefinition": {"name": case["testDefinition"]}}))  # không đọc ngược thành sự cố thứ hai
        self.assertEqual(self.svc.close_incident(ADMIN, iid, close_reason="báo động giả", verification_note="x")["status_code"], 200)
        self.svc.scheduler.outbox_worker.transport.dry_run = True  # như tiến trình gửi nền vừa khởi động
        self.svc.scheduler.drain_outbox_and_sync_incidents()
        self.assertEqual(self.om.results(), ["Failed", "Success"])
        done = [b for m, p, b in self.om.calls if p.endswith("/testCaseIncidentStatus")]  # incident OpenMetadata tự mở cũng đóng theo
        self.assertEqual([(b["testCaseResolutionStatusType"], b["testCaseResolutionStatusDetails"]["testCaseFailureReason"]) for b in done], [("Resolved", "FalsePositive")])
        self.om.refuse = {"testCaseIncidentStatus": 403}
        self.assertIn("đóng incident", self.svc.om_alerts.publish("RECOVERY-" + iid).error)

    def test_unhandled_close_keeps_failed(self):
        self.assertEqual(self.cfg()["status_code"], 200)
        self.svc.close_incident(ADMIN, self.breach(), close_reason="không xử lý", verification_note="x")
        self.svc.scheduler.drain_outbox_and_sync_incidents()
        self.assertEqual(self.om.results(), ["Failed"])
        self.assertFalse([p for m, p, b in self.om.calls if p.endswith("/testCaseIncidentStatus")])

    def test_refusal_goes_to_the_fallback_channel_at_once_and_outage_is_retried(self):
        self.assertEqual(self.cfg()["status_code"], 200)
        self.om.refuse = {"PUT": 403}
        iid = self.breach()
        self.assertEqual(self.chat, ["email"])
        self.assertNotEqual((self.row(iid)["notification_status"], self.row(iid)["om_sync_status"]), ("DELIVERED", "SYNCED"))
        self.om.refuse = {"PUT": 503}
        r = self.svc.om_alerts.publish(iid)
        self.assertEqual((r.ok, r.retryable, r.use_fallback), (False, True, False))

    def test_other_messages_use_the_fallback_channel_and_dry_run_writes_nothing(self):
        self.assertIn("kênh dự phòng", self.cfg(fallback_channel="")["error"])
        self.assertEqual(self.cfg()["status_code"], 200)
        self.assertEqual(base.svc_mod.dr.channels_for_other_messages(self.svc.config_store.get_section("notification_escalation")["value"]), ("email", ""))
        self.cfg(dry_run=True)
        self.assertEqual(self.row(self.breach())["notification_status"], "DRY_RUN")
        self.assertEqual(self.om.calls, [])

    def test_alert_list_hides_addresses_and_create_validates(self):
        self.om.deny = {"eventSubscription", "testCase"}  # table.EditTests vẫn đủ để ghi test case
        out = self.svc.om_alerts_overview(ADMIN)
        self.assertEqual([a["name"] for a in out["alerts"]], ["a"])
        self.assertNotIn("hooks.example", str(out))
        self.assertEqual(out["missing"], ["tạo cảnh báo (Create trên EventSubscription)"])
        self.assertEqual(self.svc.om_alerts_overview(base.DE)["status_code"], 403)
        good = {"title": "Lỗi dữ liệu", "to": "Owners", "channel": "Email"}
        self.assertEqual(self.svc.create_om_alert(ADMIN, {**good, "to": "External"})["field"], "to")
        self.assertEqual(self.svc.create_om_alert(ADMIN, {**good, "domain": "lạ"})["field"], "domain")
        self.assertEqual(self.svc.create_om_alert(ADMIN, good)["status_code"], 200)
        self.assertEqual(self.om.calls[-1][2]["destinations"], [{"category": "Owners", "type": "Email", "enabled": True}])


    def test_links_use_browser_address(self):
        store, self.svc.om_base_url = self.svc.config_store, "https://om-tls:8443/api/v1"
        self.assertEqual(self.svc.om_link_base(), "")  # tên máy Docker: không tạo liên kết hỏng
        cfg = {**store.get_section("openmetadata_connection")["value"], "public_url": "https://om.example.vn/"}
        store.update_section("openmetadata_connection", cfg, actor_id="t", reason="thử")
        self.assertEqual(self.svc.om_link_base(), "https://om.example.vn")
        with self.assertRaises(ValueError):
            store.update_section("openmetadata_connection", {**cfg, "public_url": "javascript:alert(1)"}, actor_id="t", reason="thử")


if __name__ == "__main__":
    unittest.main()
