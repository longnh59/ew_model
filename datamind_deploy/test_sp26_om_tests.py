"""DEC-78: đồng bộ test case và profile OpenMetadata; giám sát hỏng không bật được; bảng không gắn nhầm kết nối."""
from __future__ import annotations

import json
import unittest
import urllib.error

import test_sp22_flow_fixes as base
import om_rest_iam_catalog as rest_iam
import sp26_om_tests as sp26

ADMIN, FQN = base.ADMIN, base.FQN
T0 = 1766300000000  # 2025-12-21


class _OM:
    def __init__(self):
        self.status, self.ts, self.fail_code = "Failed", T0, None

    def case(self):
        return {"id": "tc1", "name": "ma_not_null", "displayName": "Mã không trống", "fullyQualifiedName": f"{FQN}.ma.ma_not_null",
                "entityLink": f"<#E::table::{FQN}::columns::ma>", "testDefinition": {"name": "columnValuesToBeNotNull"}, "testSuite": {"name": "suite_banking"},
                "parameterValues": [], "testCaseResult": {"timestamp": self.ts, "testCaseStatus": self.status, "result": "Found nullCount=2", "sampleData": "0912345678", "failedRowsPercentage": 2.0}}

    def _paginate(self, path, params):
        if self.fail_code:
            raise urllib.error.HTTPError(path, self.fail_code, "x", {}, None)
        return [self.case(), {**self.case(), "id": "own", "description": "dq_ew MET-01 (x)"}]

    def _req(self, method, path):
        if "tableProfile" in path:
            return {"profile": {"timestamp": T0, "rowCount": 1200}, "columns": [
                {"name": "ma", "profile": {"nullProportion": 0, "uniqueProportion": 0.5}}, {"name": "observed_for", "profile": {"nullProportion": 0, "uniqueProportion": 0.1}},
                {"name": "khoa", "profile": {"nullProportion": 0, "uniqueProportion": 1}}, {"name": "ghi_chu", "profile": {"nullProportion": 0.4, "uniqueProportion": 0.2}}]}
        return self.case()


class TestOmTests(base._Base):
    def setUp(self):
        super().setUp()
        self.om = _OM()
        self.svc.om_tests._adapter = lambda: self.om

    def incidents(self):
        return [dict(r) for r in self.svc.con.execute("SELECT * FROM spm05_incident WHERE monitor_id='OM-tc1'").fetchall()]

    def test_failed_case_opens_one_incident_and_closes_only_after_om_reruns(self):
        self.svc.om_tests.refresh()
        self.svc.om_tests.refresh()  # cùng một kết quả không mở thêm, không ghi thêm lần gặp
        inc, = self.incidents()
        self.assertEqual((inc["dq_code"], len(json.loads(inc["occurrences_json"]))), ("DQ-03", 1))
        self.assertNotIn("0912345678", json.dumps([inc, self.svc.om_tests.items], ensure_ascii=False))
        shown = self.svc.get_monitor_config_data(ADMIN)["om_tests"]["items"]
        self.assertEqual([(x["name"], x["status"], x["incident_id"]) for x in shown], [("Mã không trống", "FAIL", inc["incident_id"])])
        self.assertEqual(self.svc.get_incident_detail(ADMIN, inc["incident_id"])["status_code"], 200)

        again = self.svc.remeasure_incident(ADMIN, inc["incident_id"])
        self.assertEqual(again["error_code"], "OM_TEST_NOT_RERUN", again)
        self.om.status, self.om.ts = "Success", T0 + 3600_000
        ok = self.svc.remeasure_incident(ADMIN, inc["incident_id"])
        self.assertEqual(ok["incident"]["recovery_status"], "REMEASURED_PASS", ok)
        dns = [d["fqn"] for d in ok["incident"]["downstreams"]]
        self.om.status, self.om.ts = "Failed", T0 + 5400_000  # lỗi lại trước khi đóng: kết quả đạt cũ mất hiệu lực
        self.svc.om_tests.refresh()
        self.assertEqual(self.svc.close_incident(ADMIN, inc["incident_id"], close_reason="đã sửa", verification_note="x", verified_downstreams=dns)["status_code"], 400)
        self.om.status, self.om.ts = "Success", T0 + 6000_000
        self.assertEqual(self.svc.remeasure_incident(ADMIN, inc["incident_id"])["incident"]["recovery_status"], "REMEASURED_PASS")
        closed = self.svc.close_incident(ADMIN, inc["incident_id"], close_reason="đã sửa", verification_note="Đã chạy lại", verified_downstreams=dns)
        self.assertEqual(closed["status_code"], 200, closed)
        self.svc.om_tests.refresh()
        self.assertEqual(len(self.incidents()), 1)
        self.om.status, self.om.ts = "Failed", T0 + 7200_000  # lỗi lại sau khi đóng là sự cố mới
        self.svc.om_tests.refresh()
        self.assertEqual(len(self.incidents()), 2)

    def test_sync_records_a_later_pass_without_a_click(self):
        """DEC-87: đồng bộ thấy test case đạt trở lại thì sự cố chờ xác nhận đóng; lỗi lại thì quay về đang xử lý."""
        self.svc.om_tests.refresh()
        self.om.status, self.om.ts = "Success", T0 + 3600_000
        self.svc.om_tests.refresh()
        self.svc.om_tests.refresh()
        inc, = self.incidents()
        self.assertEqual((inc["incident_status"], inc["recovery_status"]), ("PENDING_RECOVERY", "REMEASURED_PASS"))
        self.om.status, self.om.ts = "Failed", T0 + 7200_000
        self.svc.om_tests.refresh()
        self.assertEqual([(i["incident_status"], i["recovery_status"]) for i in self.incidents()], [("IN_PROGRESS", "PENDING")])

    def test_closed_incident_is_not_reopened_by_the_same_result(self):
        self.svc.om_tests.refresh()
        self.svc.con.execute("UPDATE spm05_incident SET incident_status='RESOLVED' WHERE monitor_id='OM-tc1'")
        self.svc.om_tests.refresh()
        self.assertEqual(len(self.incidents()), 1)

    def test_switch_off_keeps_results_without_incidents_and_errors_are_visible(self):
        sec = self.svc.config_store.get_section("openmetadata_connection")["value"]
        self.svc.config_store.update_section("openmetadata_connection", {**sec, "open_incident_from_tests": False}, actor_id="t", reason="thử")
        self.svc.om_tests.refresh()
        self.assertEqual((len(self.svc.om_tests.items), self.incidents()), (1, []))
        self.om.fail_code = 403
        self.svc.om_tests.refresh()
        self.assertEqual(len(self.svc.om_tests.items), 1)
        self.assertIn("ViewTests", self.svc.get_monitor_config_data(ADMIN)["om_tests"]["error"])

    def test_suggestions_skip_what_openmetadata_already_checks(self):
        self.svc.om_tests.refresh()
        r = self.svc.monitor_suggestions(ADMIN, FQN)
        self.assertEqual(len(r["tests"]), 1)
        self.assertEqual({(x["dq_code"], x["column_name"]) for x in r["suggestions"]}, {("DQ-02", ""), ("DQ-03", "observed_for"), ("DQ-04", "khoa")})
        self.assertEqual(self.svc.monitor_suggestions(ADMIN, "khong.co.bang")["status_code"], 404)

    def test_incident_shows_the_failed_job_behind_the_table(self):
        """DEC-86: job ở bảng upstream chạy lỗi phải hiện trên sự cố; job của bảng người dùng không được xem thì không."""
        self.svc.om_tests.refresh()
        inc, = self.incidents()
        st = {"executionStatus": "Failed", "endTime": T0, "taskStatus": [{"name": "load", "executionStatus": "Failed", "startTime": 2}, {"name": "wait", "executionStatus": "Failed", "startTime": 1}]}
        run = rest_iam._last_run(st)
        self.assertEqual((run["status"], run["failed_task"], run["at"]), ("FAIL", "wait", "2025-12-21T13:53:20+07:00"))
        self.assertIsNone(rest_iam._last_run(None))
        self.svc.fixture["pipelines"] = [{"fqn": "af.dat", "name": "dat", "last_run": rest_iam._last_run({**st, "executionStatus": "Successful", "taskStatus": []})},
                                          {"fqn": "af.etl", "name": "etl", "last_run": run}, {"fqn": "af.an", "name": "an", "last_run": run}]
        self.svc.fixture["edges"] = [*self.svc.fixture["edges"], ("up.x", FQN, "af.dat"), ("src.x", "up.x", "af.etl"), ("src.y", "up.an", "af.an")]
        self.assertEqual([(j["name"], j["feeds"]) for j in self.svc._jobs_feeding(FQN, ["up.x"])], [("etl", ["up.x"]), ("dat", [FQN])])
        self.assertEqual([j["name"] for j in self.svc.get_incident_detail(ADMIN, inc["incident_id"])["jobs"]], ["dat"])

    def test_definition_groups(self):
        for name, dim, want in (("tableRowCountToBeBetween", "", "DQ-02"), ("tableColumnCountToEqual", "", "DQ-09"), ("columnValuesToBeUnique", "", "DQ-04"),
                                ("tableCustomSQLQuery", "Consistency", "DQ-06"), ("tableCustomSQLQuery", {"name": "Timeliness"}, "DQ-01"), ("tableRowInsertedCountToBeBetween", {"name": "Timeliness"}, "DQ-01"),
                                ("columnValuesToBeNotNull", {"name": "Integrity", "inherited": True}, "DQ-03"), ("columnValuesToBeNotNull", None, "DQ-03"), ("tenLa", "", "DQ-05")):
            self.assertEqual(sp26.dq_of(name, dim), want, name)


class TestRunnable(base._Base):
    def shown(self):
        return next(m for m in self.svc.get_monitor_config_data(ADMIN)["monitors"] if m["monitor_id"] == "MON-T")

    def test_broken_monitor_cannot_be_switched_on_and_list_says_why(self):
        self.assertEqual(self.svc.save_monitor(ADMIN, self.monitor())["status_code"], 201)
        cfg = json.loads(self.svc.con.execute("SELECT config_json FROM spm05_monitor WHERE monitor_id='MON-T'").fetchone()[0])
        for broken in ({**cfg, "rule_spec": {"warn_threshold": 9}}, {**cfg, "partition_col": "created_at"}, {**cfg, "table_name": "khong_co"}):
            self.svc.con.execute("UPDATE spm05_monitor SET mode='DISABLED', config_json=? WHERE monitor_id='MON-T'", (json.dumps(broken),))
            for act in ("activate", "shadow"):
                r = self.svc.mutate_monitor_state(ADMIN, "MON-T", act)
                self.assertEqual(r.get("error_code"), "MONITOR_NOT_RUNNABLE", (act, r))
        self.svc.con.execute("UPDATE spm05_monitor SET mode='ACTIVE' WHERE monitor_id='MON-T'")
        self.svc.con.commit()
        self.svc.scheduler.run_single_monitor("MON-T", observed_for="2026-12-20")
        run = self.shown()["last_run"]
        self.assertIn("không có bảng", run["cause"], run)
        self.svc.con.execute("UPDATE spm05_monitor SET mode='DISABLED', config_json=? WHERE monitor_id='MON-T'", (json.dumps(cfg),))
        self.assertEqual(self.svc.mutate_monitor_state(ADMIN, "MON-T", "activate")["status_code"], 200)

    def test_rename_when_editing(self):
        self.svc.save_monitor(ADMIN, self.monitor())
        self.svc.save_monitor(ADMIN, self.monitor(name_vi="Mã đơn không trống"))
        self.assertEqual(self.shown()["name_vi"], "Mã đơn không trống")

    def test_table_is_not_linked_to_a_connection_that_cannot_read_it(self):
        ent = lambda table, kind: {"om_entity_id": f"e-{table}-{kind}", "fqn": f"s.d.main.{table}", "domain": "banking", "owners": [],
                                   "service_type": kind, "physical_schema": "main", "physical_table": table}
        self.svc.production_mode = True
        self.addCleanup(setattr, self.svc, "production_mode", False)
        ents = [ent("don_hang", "Mysql"), ent("khong_co", "SQLite"), ent("don_hang", "SQLite")]
        conn = self.svc.config_store.get_connection("CONN-T")
        got = self.svc.sp17_sources._unfit_tables(conn, ents)
        self.assertEqual({k: v[0] for k, v in got.items()}, {"e-don_hang-Mysql": "DB_TYPE_MISMATCH", "e-khong_co-SQLite": "TABLE_NOT_IN_SOURCE"})


if __name__ == "__main__":
    unittest.main()
