"""SP-25: job sửa dữ liệu — từ đề nghị của AI đến lúc dữ liệu được sửa, đo lại đạt và hoàn tác được. Có EW_PG16_TEST_DSN thì chạy thêm trên PostgreSQL thật."""
from __future__ import annotations

from contextlib import closing
import json
import os
import shutil
import sqlite3
import unittest
from unittest.mock import patch
import uuid

import test_sp22_flow_fixes as base  # nạp cả mô-đun: nhập thẳng lớp test thì unittest chạy lại chúng ở đây

ADMIN, DE = base.ADMIN, base.DE
OWNER, OPS, STEWARD = "sess-own-bank", "sess-ops-core", "sess-st-fin"
DAY = "2026-12-20"


class _Flow(base._Base):
    """Bảng don_hang mất 60 dòng ở kỳ DAY, bảng nguồn don_hang_goc còn đủ 100 dòng."""

    def setUp(self):
        super().setUp()
        with closing(sqlite3.connect(self.src)) as c, c:
            c.execute("UPDATE don_hang SET ma='M' || rowid WHERE ma IS NULL")
            c.execute("CREATE TABLE don_hang_goc AS SELECT * FROM don_hang")
            c.execute("DELETE FROM don_hang WHERE observed_for=? AND CAST(substr(ma,2) AS INTEGER) % 5 < 3", (DAY,))
        self.map_table()

    def rows(self, table="don_hang", day=DAY):
        with closing(sqlite3.connect(self.src)) as c:
            return c.execute(f"SELECT * FROM {table} WHERE observed_for=? ORDER BY 2, 3", (day,)).fetchall()

    def incident(self, dq="DQ-02", **kw):
        spec = {"min_rows": 90} if dq == "DQ-02" else {}
        r = self.svc.save_monitor(ADMIN, self.monitor(dq, mode="ACTIVE", rule_spec={**spec, **kw}))
        self.assertIn(r["status_code"], (200, 201), r)
        run = self.svc.scheduler.run_single_monitor("MON-T", observed_for=DAY)
        self.assertTrue(run.get("incident_id"), run)
        return run["incident_id"]

    def job(self, **kw):
        r = self.svc.repair_jobs.save(ADMIN, {"name_vi": "Nạp lại đơn hàng", "conn_id": "CONN-T", "table_name": "don_hang", "operation": "reload_partition",
                                             "partition_col": "observed_for", "source_table": "don_hang_goc", "max_rows": 500, "enabled": True, **kw})
        self.assertEqual(r["status_code"], 201, r)
        return r["job"]["job_code"]

    def approved_plan(self, inc, code, before=()):
        p = self.svc.create_action_plan(DE, inc, {"title": "Nạp lại kỳ lỗi", "submit_for_approval": True, "rollback_plan": "Hoàn tác từ bản sao lưu", "steps": [
            *({"label": t, "tool_code": t, "params": {}} for t in before),
            {"label": "Sửa", "tool_code": "rerun_isolated_registered_job", "params": {"job_code": code}}, {"label": "Đo lại", "tool_code": "remeasure_monitor_period", "params": {}}]})
        self.assertEqual(p["status_code"], 201, p)
        a = self.svc.transition_action_plan(OWNER, p["plan_id"], "approve", expected_version=1)
        self.assertEqual(a["status_code"], 200, a)
        return p["plan_id"]

    def execute(self, pid, session=OPS):
        return self.svc.execute_action_plan(session, pid, {"confirm_execution": True})


class TestRepairFlow(_Flow):
    def test_ai_suggests_people_decide_data_is_repaired_and_can_be_undone(self):
        inc, code = self.incident(), self.job()
        helper = base.TestAIWrites
        self.inc = inc
        self.svc.create_my_ai_connection(DE, {"name": "LLM", "provider_id": "ollama", "endpoint_url": "http://127.0.0.1:11434", "model_id": "m", "is_default": True})
        plan = {"action": "create_plan", "title": "Nạp lại", "stop_conditions": "Bảng nguồn thiếu dòng", "rollback_plan": "Hoàn tác từ bản sao lưu", "steps": [
            {"label": "Nạp lại", "tool_code": "rerun_isolated_registered_job", "params": {"job_code": code, "partition_date": "1999-01-01"}},
            {"label": "Đo lại", "tool_code": "remeasure_monitor_period", "params": {}}]}
        bad = {**plan, "steps": [{**plan["steps"][0], "params": {"job_code": "SUA-LA"}}]}
        self.assertIn("không dành cho bảng này", helper.ask(self, bad)["write_error"])
        req = helper.ask(self, {**plan, "steps": [{**plan["steps"][0], "params": {"job_code": "Nạp lại đơn hàng"}}, plan["steps"][1]]})["write_request"]  # ghi tên job thay cho mã
        self.assertIn(code, self.system_prompt)
        done = helper.decide(self, req, submit=True)
        self.assertEqual((done["status_code"], done["submitted"]), (200, True), done)
        pid = done["plan_id"]
        self.assertEqual(self.svc.sp18_plans.get_latest_revision(pid)["steps"][0]["params"], {"job_code": code, "partition_date": DAY})

        before, other = self.rows(), self.rows(day="2026-12-19")
        self.assertEqual(self.execute(pid)["status_code"], 400)  # chưa ai duyệt
        self.assertEqual(self.svc.transition_action_plan(DE, pid, "approve")["status_code"], 403)
        self.assertEqual(self.svc.transition_action_plan(OWNER, pid, "approve")["error_code"], "PLAN_VERSION_REQUIRED")
        self.assertEqual(self.svc.transition_action_plan(OWNER, pid, "approve", expected_version=9)["status_code"], 409)
        self.assertEqual(self.svc.transition_action_plan(OWNER, pid, "approve", expected_version=1)["status_code"], 200)
        self.assertEqual(self.execute(pid, DE)["status_code"], 403)
        sim = self.svc.transition_action_plan(OPS, pid, "simulate")
        self.assertIn("sau khi sửa còn 100 dòng", sim["run"]["steps_result"][0]["detail"])
        self.assertEqual(self.rows(), before)

        run = self.execute(pid)["run"]
        self.assertEqual(run["status"], "COMPLETED", run)
        self.assertTrue(run["evidence"]["source_mutated"])
        self.assertEqual((self.rows(), self.rows(day="2026-12-19")), (self.rows("don_hang_goc"), other))
        d = self.svc.get_incident_detail(OPS, inc)
        # DEC-74: bảng nguồn giữ nguyên updated_at cũ nhưng lần sửa đã đăng ký là bằng chứng dữ liệu đã đổi
        self.assertEqual((d["incident"]["recovery_status"], d["repair_runs"][0]["state"]), ("REMEASURED_PASS", "DONE"), d["incident"]["remeasure_evidence"])

        self.assertEqual(self.svc.close_incident(OWNER, inc, close_reason="đã sửa", verification_note="đủ dòng", verified_downstreams=[x["fqn"] for x in d["incident"]["downstreams"]])["status_code"], 200)
        rid = d["repair_runs"][0]["repair_id"]
        facts = self.svc.personal_ai.build_real_investigation_context(self.svc.iam.users_by_id["usr_admin_sys"], d["incident"])["observed_facts"]
        self.assertIn("đã sửa xong, trước 40 dòng, sau 100 dòng", next(x["text"] for x in facts if x["category"] == "data_repair"))  # AI phải biết EW đã sửa, không đoán là nguồn tự khỏi
        self.assertEqual(self.svc.repair_jobs.rollback(DE, rid)["status_code"], 403)
        self.assertEqual(self.svc.repair_jobs.rollback(OPS, rid)["repair"]["state"], "ROLLED_BACK")
        self.assertEqual(self.rows(), before)
        d = self.svc.get_incident_detail(OPS, inc)["incident"]  # kết quả đạt là của dữ liệu đã bị trả về, không được dùng để đóng nữa
        self.assertEqual((d["incident_status"], d["recovery_status"], d["remeasure_evidence"], d["closed_at"]), ("IN_PROGRESS", "UNVERIFIED", None, None))
        self.assertEqual(self.svc.repair_jobs.rollback(OPS, rid)["status_code"], 409)
        self.assertEqual(self.svc.remeasure_incident(STEWARD, inc)["incident"]["recovery_status"], "FAILED")  # DEC-73

    def test_checks_before_the_repair_decide_whether_it_runs(self):
        """Đo trước khi sửa mà vẫn lỗi là xác nhận cần sửa, không phải phương án thất bại; đã đạt thì không đụng dữ liệu."""
        inc, code = self.incident(), self.job()
        checks = ("check_registered_source", "remeasure_monitor_period")
        run = self.execute(self.approved_plan(inc, code, checks))["run"]
        self.assertEqual([s["status"] for s in run["steps_result"]], ["EXECUTED"] * 4, run)
        self.assertEqual(run["status"], "COMPLETED")
        self.assertEqual(run["steps_result"][1]["detail"], f"Đo lại kỳ {DAY}: 40 dòng, vẫn còn lỗi. Chuyển sang bước sửa.")

        run = self.execute(self.approved_plan(inc, code, checks))["run"]
        self.assertEqual([s["status"] for s in run["steps_result"]], ["EXECUTED", "EXECUTED", "SKIPPED", "EXECUTED"], run)
        self.assertEqual(run["status"], "COMPLETED")
        self.assertFalse(run["evidence"]["source_mutated"])
        d = self.svc.get_incident_detail(OPS, inc)
        self.assertEqual(len(d["repair_runs"]), 1)
        self.assertIn("SKIPPED", [s["status"] for p in d["plans"] for s in (p["last_run"] or {"steps": []})["steps"]])

        pid = self.approved_plan(inc, code, checks)
        with patch.object(self.svc.config_store, "test_saved_connection", return_value={"ok": False, "error": "Mất kết nối."}):
            run = self.execute(pid)["run"]
        self.assertEqual([s["status"] for s in run["steps_result"]], ["FAILED", "PENDING", "PENDING", "PENDING"], run)
        self.assertEqual(run["status"], "FAILED")

    def test_duplicates_are_removed_but_blank_keys_stay(self):
        with closing(sqlite3.connect(self.src)) as c, c:
            c.execute("INSERT INTO don_hang SELECT observed_for, ma, '2026-12-20T01:00:00+07:00' FROM don_hang WHERE observed_for=?", (DAY,))
            c.executemany("INSERT INTO don_hang VALUES(?,NULL,?)", [(DAY, "2026-12-20T02:00:00+07:00")] * 2)
        inc = self.incident("DQ-04", fail_threshold=0.05)
        code = self.job(operation="remove_duplicates", key_cols="ma", order_col="updated_at", source_table="")
        run = self.execute(self.approved_plan(inc, code))["run"]
        self.assertEqual(run["steps_result"][0]["status"], "EXECUTED", run)
        rows = self.rows()
        self.assertEqual((len(rows), sum(r[1] is None for r in rows)), (42, 2))
        self.assertTrue(all(r[2].startswith("2026-12-20T20") for r in rows if r[1]))

    def test_nothing_changes_when_a_guard_refuses(self):
        inc = self.incident()
        before = self.rows()
        for why, change, spoil in (
            ("vượt mức", {"max_rows": 99}, ""), ("không có dòng nào", {}, "DELETE FROM don_hang_goc WHERE observed_for='2026-12-20'"), ("thiếu cột", {}, "ALTER TABLE don_hang_goc DROP COLUMN updated_at")):
            pid = self.approved_plan(inc, self.job(**change))
            if spoil:
                with closing(sqlite3.connect(self.src)) as c, c:
                    c.execute(spoil)
            st = self.execute(pid)["run"]["steps_result"][0]
            self.assertEqual(st["status"], "FAILED", st)
            self.assertIn(why, st["detail"])
            self.assertEqual(self.rows(), before)

    def test_job_changed_or_disabled_after_approval_is_blocked(self):
        inc, code = self.incident(), self.job()
        pid = self.approved_plan(inc, code)
        self.assertEqual(self.job(job_code=code, max_rows=400), code)
        self.assertIn("gửi duyệt lại", self.execute(pid)["run"]["steps_result"][0]["detail"])
        pid = self.approved_plan(inc, code)
        self.assertEqual(self.svc.repair_jobs.set_state(ADMIN, code, "disable")["status_code"], 200)
        self.assertIn("đã tắt", self.execute(pid)["run"]["steps_result"][0]["detail"])
        self.assertEqual(self.svc.get_incident_detail(DE, inc)["repair_options"], [])
        other = self.job(table_name="don_hang_goc", source_table="don_hang")
        self.assertIn("không dành cho bảng", self.execute(self.approved_plan(inc, other))["run"]["steps_result"][0]["detail"])

    def repaired(self):
        inc = self.incident()
        code = self.job()
        run = self.execute(self.approved_plan(inc, code))["run"]
        self.assertEqual(run["status"], "COMPLETED", run)
        return inc, code, self.svc.repair_jobs.runs_for_incident(inc)[0]["repair_id"]

    def sql(self, stmt, *a):
        with closing(sqlite3.connect(self.src)) as c, c:
            return c.execute(stmt, a).fetchall()

    def test_undo_refuses_when_values_changed_even_if_row_count_is_the_same(self):
        _inc, _code, rid = self.repaired()
        self.sql("UPDATE don_hang SET updated_at='2026-12-20T23:59:00+07:00' WHERE observed_for=?", DAY)
        after = self.rows()
        r = self.svc.repair_jobs.rollback(OPS, rid)
        self.assertEqual(r["status_code"], 409)
        self.assertIn("ghi thêm hoặc sửa", r["error"])
        self.assertEqual((self.rows(), self.svc.repair_jobs._run_row(rid)["state"]), (after, "DONE"))

    def test_undo_that_lost_its_reply_never_looks_repaired(self):
        inc, _code, rid = self.repaired()
        with self.lossy():
            self.assertEqual(self.svc.repair_jobs.rollback(OPS, rid)["status_code"], 409)
        d = self.svc.get_incident_detail(OPS, inc)
        self.assertEqual((d["repair_runs"][0]["state"], d["incident"]["recovery_status"], len(self.rows())), ("UNDO_UNKNOWN", "UNVERIFIED", 40))
        self.assertEqual(self.svc.repair_jobs.rollback(OPS, rid)["repair"]["state"], "ROLLED_BACK")  # bấm lại: nhận ra đã trả xong
        self.assertEqual(len(self.rows()), 40)

    def test_connection_moved_to_another_database_stops_everything(self):
        inc, code, rid = self.repaired()
        pid = self.approved_plan(inc, code)
        other = str(self.src) + ".khac"
        shutil.copy(self.src, other)
        self.addCleanup(os.remove, other)
        row = self.svc.con.execute("SELECT config_json FROM sp07_db_connection WHERE conn_id='CONN-T'").fetchone()
        self.svc.con.execute("UPDATE sp07_db_connection SET config_json=? WHERE conn_id='CONN-T'", (json.dumps({**json.loads(row["config_json"]), "path": other}),))
        self.svc.con.commit()
        self.assertIn("máy chủ hoặc database khác", self.execute(pid)["run"]["steps_result"][0]["detail"])
        self.assertIn("máy chủ hoặc database khác", self.svc.repair_jobs.rollback(OPS, rid)["error"])

    def test_crash_or_busy_never_locks_the_table_for_good(self):
        inc, code, rid = self.repaired()
        rj, con = self.svc.repair_jobs, self.svc.con
        con.execute("UPDATE sp25_repair_run SET state='RUNNING', rows_after=rows_before WHERE repair_id=?", (rid,))
        con.commit()
        job = rj._row(code)
        go = lambda k: rj.execute(job, DAY, dedup_key=k, incident_id=inc, run_id="R")
        r = go("k1")
        self.assertEqual((r["ok"], r["status"]), (False, "FAILED"))  # chưa đụng gì nên không phải "chưa rõ kết quả"
        con.execute("UPDATE sp25_repair_run SET started_at='2026-01-01T00:00:00+07:00' WHERE repair_id=?", (rid,))
        con.commit()
        self.assertEqual(rj.set_state(ADMIN, code, "delete")["status_code"], 409)
        self.assertEqual(rj.rollback(DE, rid, check_only=True)["status_code"], 403)
        self.assertEqual(rj.rollback(OPS, rid, check_only=True)["repair"]["state"], "DONE")  # số dòng trước và sau bằng nhau vẫn kết luận được
        self.assertTrue(go("k2")["ok"])

    def test_write_errors_do_not_leak_row_values(self):
        inc, code = self.incident(), self.job()
        self.sql(f"CREATE UNIQUE INDEX u ON don_hang(ma) WHERE observed_for='{DAY}'")
        self.sql("INSERT INTO don_hang_goc SELECT * FROM don_hang_goc WHERE observed_for=? LIMIT 1", DAY)
        st = self.execute(self.approved_plan(inc, code))["run"]["steps_result"][0]
        self.assertIn("vi phạm ràng buộc", st["detail"])
        self.assertNotIn("don_hang.", st["detail"])
        self.assertEqual(len(self.rows()), 40)

    def lossy(self):
        real = self.svc.repair_jobs._open

        class Lossy:
            def __init__(self, con): self.con = con
            def __getattr__(self, k): return getattr(self.con, k)
            def commit(self):
                self.con.commit()
                raise OSError("mất kết nối")
        return patch.object(self.svc.repair_jobs, "_open", lambda *a: (lambda c, ad: (Lossy(c), ad))(*real(*a)))

    def test_lost_commit_is_reconciled_not_repeated(self):
        inc = self.incident()
        pid = self.approved_plan(inc, self.job())
        with self.lossy():
            run = self.execute(pid)["run"]
        self.assertEqual(run["status"], "NEEDS_RECONCILE", run)
        r = self.svc.reconcile_plan_run(OPS, run["run_id"])
        self.assertEqual((r["outcome"], r["run"]["status"]), ("EXECUTED", "COMPLETED"), r)
        self.assertEqual(len(self.svc.repair_jobs.runs_for_incident(inc)), 1)

    def test_form_errors_and_permission(self):
        self.assertEqual(self.svc.repair_jobs.save(DE, {})["status_code"], 403)
        ok = {"name_vi": "Thử", "conn_id": "CONN-T", "table_name": "don_hang", "operation": "reload_partition", "partition_col": "observed_for", "source_table": "don_hang_goc", "max_rows": 5}
        for field, value in (("table_name", "a; DROP"), ("source_table", "don_hang"), ("max_rows", ""), ("operation", "xoa_het"), ("conn_id", "LA"), ("name_vi", "")):
            r = self.svc.repair_jobs.save(ADMIN, {**ok, field: value})
            self.assertEqual((r["status_code"], r["field"]), (400, field), r)
        p = self.svc.repair_jobs.probe(ADMIN, {**ok, "max_rows": 500})
        self.assertEqual((p["ok"], p["rows_before"]), (True, 100), p)


@unittest.skipUnless(os.environ.get("EW_PG16_TEST_DSN"), "Cần EW_PG16_TEST_DSN")
class TestRepairPostgres(base._Base):
    """Cùng luồng trên PostgreSQL thật: tài khoản ghi riêng, khóa bảng, sao lưu, từ chối bảng xóa theo."""

    def test_separate_writer_account(self):
        import psycopg
        from psycopg.conninfo import conninfo_to_dict
        d = conninfo_to_dict(os.environ["EW_PG16_TEST_DSN"])
        sch, pw = f"t25_{uuid.uuid4().hex[:8]}", uuid.uuid4().hex
        ro, rw = sch + "_ro", sch + "_rw"
        with psycopg.connect(os.environ["EW_PG16_TEST_DSN"], autocommit=True) as c:
            def drop():
                with psycopg.connect(os.environ["EW_PG16_TEST_DSN"], autocommit=True) as x:
                    x.execute(f"DROP SCHEMA {sch} CASCADE")
                    x.execute(f"DROP ROLE {ro}")
                    x.execute(f"DROP ROLE {rw}")
            c.execute(f"CREATE SCHEMA {sch}")
            for role in (ro, rw):
                c.execute(f"CREATE ROLE {role} LOGIN PASSWORD '{pw}'")
                c.execute(f"GRANT USAGE ON SCHEMA {sch} TO {role}")
            self.addCleanup(drop)
            for t in ("don", "goc"):
                c.execute(f"CREATE TABLE {sch}.{t}(ma text, observed_for date, updated_at timestamp)")
            c.execute(f"INSERT INTO {sch}.goc SELECT i::text, '{DAY}', '{DAY} 10:00' FROM generate_series(1,50) i")
            c.execute(f"INSERT INTO {sch}.don SELECT * FROM {sch}.goc WHERE ma::int<=20")
            c.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA {sch} TO {ro}, {rw}")
            r = self.svc.upsert_db_connection(ADMIN, {"conn_id": "CONN-PG", "name": "PG", "db_type": "postgresql", "host": d.get("host") or "127.0.0.1", "port": int(d.get("port") or 5432),
                                                      "database": d["dbname"], "schema": sch, "username": ro, "password": pw})
            self.assertEqual(r["status_code"], 201, r)
            body = {"name_vi": "Nạp lại", "conn_id": "CONN-PG", "table_name": "don", "operation": "reload_partition", "partition_col": "observed_for", "source_table": "goc",
                    "schema_name": sch, "max_rows": 100, "username": rw, "password": pw, "enabled": True}
            rj = self.svc.repair_jobs
            self.assertEqual(rj.save(ADMIN, {**body, "username": ro})["field"], "username")
            self.assertIn("INSERT, DELETE", rj.probe(ADMIN, body)["cause"])
            c.execute(f"GRANT INSERT, DELETE ON {sch}.don TO {rw}")
            self.assertIn("CREATE", rj.probe(ADMIN, body)["cause"])
            c.execute(f"GRANT CREATE ON SCHEMA {sch} TO {rw}")
            # khóa bảng SHARE ROW EXCLUSIVE cần quyền DELETE trở lên: tài khoản trên đã đủ
            p = rj.probe(ADMIN, body)
            self.assertEqual((p["ok"], p["rows_before"], p["rows_after"]), (True, 20, 50), p)
            saved = rj.save(ADMIN, body)["job"]
            self.assertNotIn(pw, str(self.svc.con.execute("SELECT * FROM sp25_repair_job").fetchall()[0]["config_json"]))
            self.assertNotIn("password", saved["config"])
            job = rj._row(saved["job_code"])
            count = lambda t="don": c.execute(f"SELECT count(*) FROM {sch}.{t}").fetchone()[0]
            c.execute(f"CREATE TABLE {sch}.con(ma text)")
            c.execute(f"ALTER TABLE {sch}.don ADD CONSTRAINT u UNIQUE(ma)")
            c.execute(f"ALTER TABLE {sch}.con ADD FOREIGN KEY(ma) REFERENCES {sch}.don(ma) ON DELETE CASCADE")
            run = lambda k: rj.execute(job, DAY, dedup_key=k, incident_id="INC-001", run_id="R")
            self.assertIn("xóa theo", run("a")["detail"])
            c.execute(f"DROP TABLE {sch}.con")
            res = run("b")
            self.assertTrue(res["ok"], res)
            self.assertEqual((count(), count(res["evidence"]["backup_table"].split(".")[-1])), (50, 20))
            self.assertEqual(run("b")["external_job_id"], res["external_job_id"])  # cùng khóa thì không sửa lần hai
            c.execute(f"DELETE FROM {sch}.don WHERE ma='1'")
            self.assertIn("ghi thêm", rj.rollback(ADMIN, res["external_job_id"])["error"])
            c.execute(f"INSERT INTO {sch}.don SELECT * FROM {sch}.goc WHERE ma='1'")
            self.assertEqual(rj.rollback(ADMIN, res["external_job_id"])["status_code"], 200)
            self.assertEqual(count(), 20)
            c.execute(f"ALTER TABLE {sch}.don DROP CONSTRAINT u")
            c.execute(f"INSERT INTO {sch}.don VALUES('1','{DAY}',NULL)")
            dup = rj._row(rj.save(ADMIN, {**body, "operation": "remove_duplicates", "key_cols": "ma", "order_col": "updated_at"})["job"]["job_code"])
            res = rj.execute(dup, DAY, dedup_key="d", incident_id="INC-001", run_id="R")
            self.assertEqual((res["ok"], count()), (True, 20), res)
            self.assertIsNotNone(c.execute(f"SELECT updated_at FROM {sch}.don WHERE ma='1'").fetchone()[0])  # PostgreSQL xếp NULL lên đầu khi DESC
            new_pw = uuid.uuid4().hex  # đổi mật khẩu tài khoản ghi rồi vẫn hoàn tác được
            c.execute(f"ALTER ROLE {rw} PASSWORD '{new_pw}'")
            rj.save(ADMIN, {**body, "operation": "remove_duplicates", "key_cols": "ma", "order_col": "updated_at", "job_code": dup["job_code"], "password": new_pw})
            self.assertEqual(rj.rollback(ADMIN, res["external_job_id"])["status_code"], 200)
            self.assertEqual(count(), 21)


if __name__ == "__main__":
    unittest.main()
