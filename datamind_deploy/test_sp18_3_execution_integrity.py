"""SP-18.3 Regression Tests (RED -> GREEN): F-104 reconcile_run step-level resume & F-105 strict step_id contract.

Phạm vi bắt buộc:
- F-104 (10 ca): External->Manual->Remeasure, External->External->Remeasure, reconcile success/failed/unknown,
  duplicate reconcile, concurrent reconcile, restart before reconcile, revision changed before reconcile,
  cancelled run cannot be reconciled into COMPLETED.
- F-105 (3 ca): HTTP thực tế missing/blank/invalid/already-confirmed step_id, duplicate confirm trên
  Manual S1->Manual S2->Auto S3, concurrent 2 phiên Ops/Admin xác nhận S1, Owner verify RBAC.
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from om_spm05_service import SPM05OperatorService
import om_workspace_server as srv_mod


def _http_req(base: str, method: str, path: str, *, token: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = {"error": raw}
        return int(err.code), parsed


def _approve_plan(svc: SPM05OperatorService, incident_id: str, title: str, steps: list[dict]) -> str:
    cr = svc.create_action_plan("sess-de-bank", incident_id, {
        "title": title,
        "steps": steps,
        "rollback_plan": "Giữ nguyên dữ liệu nguồn, kiểm tra lại phân vùng cô lập",
        "stop_conditions": "Dừng ngay khi lỗi kết nối hoặc sai lệch vượt ngưỡng",
        "submit_for_approval": True,
    })
    assert cr.get("status_code") == 201, cr
    pid = cr["plan_id"]
    ap = svc.transition_action_plan("sess-own-bank", pid, "approve", expected_version=1, reason="Phê duyệt SP-18.3")
    assert ap.get("status_code") == 200, ap
    return pid


class TestSP183ExecutionIntegrity(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="sp18_3_")
        self.tmp_dir = pathlib.Path(self._tmp.name)
        self.db_path = self.tmp_dir / "spm05_sp18_3.db"
        self.svc = SPM05OperatorService(db_path=str(self.db_path))

    def tearDown(self):
        try:
            self.svc.close()
        finally:
            self._tmp.cleanup()

    def _register_unknown_job(
        self,
        svc: SPM05OperatorService,
        job_code: str,
        ext_id: str,
        *,
        outcome_ref: dict,
        calls: dict | None = None,
        rec_calls: dict | None = None,
        fix_source: bool = False,
    ) -> tuple[dict, dict]:
        call_box = calls if calls is not None else {"n": 0}
        rec_box = rec_calls if rec_calls is not None else {"n": 0}

        def _handler(_ctx):
            call_box["n"] += 1
            if fix_source:
                svc.set_demo_source_state("sess-de-bank", "INC-003", "fully_fixed_pass")
            return {
                "ok": False,
                "status": "UNKNOWN_OUTCOME",
                "external_job_id": ext_id,
                "detail": f"Mất phản hồi từ job ngoài {ext_id}",
            }

        def _reconciler(eid):
            rec_box["n"] += 1
            self.assertEqual(eid, ext_id)
            return dict(outcome_ref)

        svc.sp18_plans.register_isolated_job(
            job_code,
            description_vi=f"Job kiểm thử SP-18.3 {job_code}",
            handler=_handler,
            reconciler=_reconciler,
            enabled=True,
        )
        return call_box, rec_box

    # ==========================================================
    # F-104: reconcile_run step-level resume & state guards
    # ==========================================================
    def test_f104_01_external_manual_remeasure(self):
        calls, rec_calls = self._register_unknown_job(
            self.svc, "JOB_F104_01", "EXT-F104-01",
            outcome_ref={"completed": True, "detail": "Job EXT-F104-01 hoàn tất phía đích cô lập"},
            fix_source=True,
        )
        pid = _approve_plan(self.svc, "INC-003", "F104-01 Ext->Manual->Remeasure", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F104_01", "partition_date": "2026-12-20"}, "label": "Chạy job ngoài"},
            {"tool_code": "manual_review", "label": "Kiểm tra thủ công sau job"},
            {"tool_code": "remeasure_monitor_period", "label": "Đo lại chất lượng dữ liệu"},
        ])
        ex = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})
        r0 = ex["run"]
        run_id = r0["run_id"]
        self.assertEqual(r0["status"], "NEEDS_RECONCILE", r0)
        self.assertEqual(r0["evidence"]["progress_text"], "0/3")
        self.assertEqual([s["status"] for s in r0["steps_result"]], ["NEEDS_RECONCILE", "PENDING", "PENDING"])
        self.assertEqual(calls["n"], 1)

        rec = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")
        self.assertEqual(rec["status_code"], 200, rec)
        self.assertTrue(rec["reconciled"], rec)
        self.assertEqual(rec["outcome"], "EXECUTED", rec)
        r1 = rec["run"]
        self.assertEqual(r1["status"], "WAITING_MANUAL", f"F-104: must NOT report COMPLETED after S1 reconcile: {r1}")
        self.assertEqual(r1["evidence"]["progress_text"], "1/3")
        self.assertEqual([s["status"] for s in r1["steps_result"]], ["EXECUTED", "AWAITING_MANUAL_CONFIRMATION", "PENDING"])
        self.assertEqual(calls["n"], 1)
        self.assertEqual(rec_calls["n"], 1)

        cf = self.svc.confirm_manual_plan_step("sess-ops-core", run_id, {"step_id": "S2", "note": "Đã kiểm tra xong S2"})
        self.assertEqual(cf["status_code"], 200, cf)
        r2 = cf["run"]
        self.assertEqual(r2["status"], "COMPLETED", r2)
        self.assertEqual(r2["evidence"]["progress_text"], "3/3")
        self.assertEqual([s["status"] for s in r2["steps_result"]], ["EXECUTED", "MANUAL_CONFIRMED", "EXECUTED"])
        s3_ev = r2["steps_result"][2]["evidence"]
        self.assertTrue(str(s3_ev.get("evidence_id") or "").startswith("EV-INC-003-REM-"))
        self.assertEqual(s3_ev["run_id"], run_id)
        self.assertEqual(calls["n"], 1)

    def test_f104_02_external_external_remeasure(self):
        c1, rc1 = self._register_unknown_job(
            self.svc, "JOB_F104_A", "EXT-A",
            outcome_ref={"completed": True, "detail": "Job A hoàn tất"},
        )
        c2, rc2 = self._register_unknown_job(
            self.svc, "JOB_F104_B", "EXT-B",
            outcome_ref={"completed": True, "detail": "Job B hoàn tất"},
            fix_source=True,
        )
        pid = _approve_plan(self.svc, "INC-003", "F104-02 Ext->Ext->Remeasure", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F104_A", "partition_date": "2026-12-20"}, "label": "Job A"},
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F104_B", "partition_date": "2026-12-20"}, "label": "Job B"},
            {"tool_code": "remeasure_monitor_period", "label": "Đo lại cuối"},
        ])
        ex = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})
        r0 = ex["run"]
        run_id = r0["run_id"]
        self.assertEqual(r0["status"], "NEEDS_RECONCILE")
        self.assertEqual(r0["steps_result"][0]["external_job_id"], "EXT-A")
        self.assertEqual([s["status"] for s in r0["steps_result"]], ["NEEDS_RECONCILE", "PENDING", "PENDING"])

        rec1 = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")
        r1 = rec1["run"]
        self.assertEqual(r1["status"], "NEEDS_RECONCILE", r1)
        self.assertEqual(r1["evidence"]["progress_text"], "1/3")
        self.assertEqual([s["status"] for s in r1["steps_result"]], ["EXECUTED", "NEEDS_RECONCILE", "PENDING"])
        self.assertEqual(r1["steps_result"][1]["external_job_id"], "EXT-B")
        self.assertEqual((c1["n"], c2["n"], rc1["n"], rc2["n"]), (1, 1, 1, 0))

        rec2 = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S2")
        r2 = rec2["run"]
        self.assertEqual(r2["status"], "COMPLETED", r2)
        self.assertEqual(r2["evidence"]["progress_text"], "3/3")
        self.assertEqual([s["status"] for s in r2["steps_result"]], ["EXECUTED", "EXECUTED", "EXECUTED"])
        self.assertEqual((c1["n"], c2["n"], rc1["n"], rc2["n"]), (1, 1, 1, 1))

    def test_f104_03_reconcile_success(self):
        self._register_unknown_job(
            self.svc, "JOB_F104_03", "EXT-F104-03",
            outcome_ref={"completed": True, "detail": "Đã đối soát thành công"},
        )
        pid = _approve_plan(self.svc, "INC-003", "F104-03 Single External", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F104_03", "partition_date": "2026-12-20"}, "label": "Single Job"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]
        rec = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")
        self.assertEqual(rec["status_code"], 200)
        self.assertTrue(rec["reconciled"])
        self.assertEqual(rec["run"]["status"], "COMPLETED")
        self.assertEqual(rec["run"]["evidence"]["progress_text"], "1/1")
        s1 = rec["run"]["steps_result"][0]
        self.assertEqual(s1["status"], "EXECUTED")
        self.assertEqual(s1["reconciled_by"], "usr_ops_core")
        self.assertTrue(bool(s1.get("reconciled_at")))

    def test_f104_04_reconcile_failed(self):
        self._register_unknown_job(
            self.svc, "JOB_F104_04", "EXT-F104-04",
            outcome_ref={"completed": False, "failed": True, "detail": "Job thất bại trên đích cô lập"},
        )
        pid = _approve_plan(self.svc, "INC-003", "F104-04 Reconcile Failed", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F104_04", "partition_date": "2026-12-20"}, "label": "Fail Job"},
            {"tool_code": "manual_review", "label": "Không được chạy"},
            {"tool_code": "remeasure_monitor_period", "label": "Không được chạy"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]
        rec = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")
        self.assertEqual(rec["status_code"], 200)
        self.assertTrue(rec["reconciled"])
        self.assertEqual(rec["outcome"], "FAILED")
        r1 = rec["run"]
        self.assertEqual(r1["status"], "FAILED")
        self.assertEqual([s["status"] for s in r1["steps_result"]], ["FAILED", "PENDING", "PENDING"])

    def test_f104_05_reconcile_unknown(self):
        state_ref = {"completed": False, "failed": False, "detail": "Job vẫn đang xử lý"}
        self._register_unknown_job(self.svc, "JOB_F104_05", "EXT-F104-05", outcome_ref=state_ref)
        pid = _approve_plan(self.svc, "INC-003", "F104-05 Reconcile Unknown", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F104_05", "partition_date": "2026-12-20"}, "label": "Unknown Job"},
            {"tool_code": "manual_review", "label": "Chờ"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]
        rec1 = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")
        self.assertEqual(rec1["status_code"], 200)
        self.assertFalse(rec1["reconciled"])
        self.assertEqual(rec1["outcome"], "UNKNOWN")
        self.assertEqual(rec1["run"]["status"], "NEEDS_RECONCILE")
        self.assertEqual([s["status"] for s in rec1["run"]["steps_result"]], ["NEEDS_RECONCILE", "PENDING"])

        # Khi job đích hoàn tất -> đối soát lại tiếp tục được bình thường sang WAITING_MANUAL!
        state_ref.update({"completed": True, "failed": False, "detail": "Job đã xong"})
        rec2 = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")
        self.assertTrue(rec2["reconciled"])
        self.assertEqual(rec2["run"]["status"], "WAITING_MANUAL")
        self.assertEqual([s["status"] for s in rec2["run"]["steps_result"]], ["EXECUTED", "AWAITING_MANUAL_CONFIRMATION"])

    def test_f104_06_duplicate_reconcile(self):
        _, rec_calls = self._register_unknown_job(
            self.svc, "JOB_F104_06", "EXT-F104-06",
            outcome_ref={"completed": True, "detail": "OK"},
        )
        pid = _approve_plan(self.svc, "INC-003", "F104-06 Duplicate Reconcile", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F104_06", "partition_date": "2026-12-20"}, "label": "Ext"},
            {"tool_code": "manual_review", "label": "Manual"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]
        rec1 = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")
        self.assertEqual(rec1["status_code"], 200)
        rec2 = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")
        self.assertEqual(rec2["status_code"], 409, rec2)
        self.assertEqual(rec2.get("error_code"), "RECONCILE_STATE_CONFLICT")
        self.assertEqual(rec_calls["n"], 1)

    def test_f104_07_concurrent_reconcile(self):
        _, rec_calls = self._register_unknown_job(
            self.svc, "JOB_F104_07", "EXT-F104-07",
            outcome_ref={"completed": True, "detail": "OK"},
        )
        pid = _approve_plan(self.svc, "INC-003", "F104-07 Concurrent Reconcile", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F104_07", "partition_date": "2026-12-20"}, "label": "Ext"},
            {"tool_code": "manual_review", "label": "Manual"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]

        barrier = threading.Barrier(2)
        outs = []

        def _worker(tok):
            barrier.wait()
            outs.append(self.svc.reconcile_plan_run(tok, run_id, step_id="S1"))

        t1 = threading.Thread(target=_worker, args=("sess-ops-core",))
        t2 = threading.Thread(target=_worker, args=("sess-admin-sys",))
        t1.start(); t2.start(); t1.join(); t2.join()
        self.assertEqual(sorted(o["status_code"] for o in outs), [200, 409], outs)
        self.assertEqual(rec_calls["n"], 1)

    def test_f104_08_restart_before_reconcile(self):
        self._register_unknown_job(
            self.svc, "JOB_F104_08", "EXT-F104-08",
            outcome_ref={"completed": True, "detail": "OK"},
            fix_source=False,
        )
        pid = _approve_plan(self.svc, "INC-003", "F104-08 Restart Before Reconcile", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F104_08", "partition_date": "2026-12-20"}, "label": "Ext"},
            {"tool_code": "manual_review", "label": "Manual"},
            {"tool_code": "remeasure_monitor_period", "label": "Remeasure"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]
        self.svc.close()

        self.svc = SPM05OperatorService(db_path=str(self.db_path))
        self._register_unknown_job(
            self.svc, "JOB_F104_08", "EXT-F104-08",
            outcome_ref={"completed": True, "detail": "OK sau restart"},
        )
        rec = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")
        self.assertEqual(rec["status_code"], 200, rec)
        self.assertEqual(rec["run"]["status"], "WAITING_MANUAL")
        self.assertEqual(rec["run"]["evidence"]["progress_text"], "1/3")
        # Sau restart, nguồn demo SQLite vẫn ở trạng thái still_failing (0.073 FAIL) -> bắt buộc trả FAILED 2/3, KHÔNG giả COMPLETED!
        cf = self.svc.confirm_manual_plan_step("sess-ops-core", run_id, {"step_id": "S2", "note": "Post-restart OK"})
        self.assertEqual(cf["status_code"], 200, cf)
        self.assertEqual(cf["run"]["status"], "FAILED", cf["run"])
        self.assertEqual(cf["run"]["evidence"]["progress_text"], "2/3")
        self.assertEqual([s["status"] for s in cf["run"]["steps_result"]], ["EXECUTED", "MANUAL_CONFIRMED", "FAILED"])
        self.assertTrue(str((cf["run"]["steps_result"][2].get("evidence") or {}).get("evidence_id") or "").startswith("EV-INC-003-REM-"))

    def test_f104_09_revision_changed_before_reconcile(self):
        _, rec_calls = self._register_unknown_job(
            self.svc, "JOB_F104_09", "EXT-F104-09",
            outcome_ref={"completed": True, "detail": "Should not run"},
        )
        pid = _approve_plan(self.svc, "INC-003", "F104-09 Rev Changed", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F104_09", "partition_date": "2026-12-20"}, "label": "Ext"},
            {"tool_code": "manual_review", "label": "Manual"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]
        self.svc.update_plan_draft("sess-de-bank", pid, {"expected_version": 1, "title": "Edited v2 Draft"})
        rec = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")
        self.assertEqual(rec["status_code"], 409, rec)
        self.assertEqual(rec.get("error_code"), "APPROVAL_INVALIDATED")
        self.assertEqual(rec["run"]["status"], "BLOCKED")
        self.assertEqual(rec_calls["n"], 0)
        self.assertEqual(rec["run"]["steps_result"][1]["status"], "PENDING")

    def test_f104_10_cancelled_run_cannot_be_reconciled_into_completed(self):
        _, rec_calls = self._register_unknown_job(
            self.svc, "JOB_F104_10", "EXT-F104-10",
            outcome_ref={"completed": True, "detail": "Must never complete"},
        )
        pid = _approve_plan(self.svc, "INC-003", "F104-10 Cancelled", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F104_10", "partition_date": "2026-12-20"}, "label": "Ext"},
            {"tool_code": "manual_review", "label": "Manual"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]
        cn = self.svc.cancel_plan_run("sess-ops-core", run_id)
        self.assertEqual(cn["status_code"], 200)
        self.assertEqual(cn["run"]["status"], "CANCELLED")
        rec = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")
        self.assertEqual(rec["status_code"], 409, rec)
        self.assertEqual(rec.get("error_code"), "RUN_CANCELLED")
        self.assertEqual(rec["run"]["status"], "CANCELLED")
        self.assertEqual(rec_calls["n"], 0)

    # ==========================================================
    # F-105: confirm_manual_step strict step_id contract & HTTP
    # ==========================================================
    def test_f105_01_missing_invalid_and_already_confirmed_step_id_http(self):
        s3_calls = {"n": 0}
        def _s3_handler(_ctx):
            s3_calls["n"] += 1
            return {"ok": True, "external_job_id": "S3-OK", "detail": "S3 ran"}
        self.svc.sp18_plans.register_isolated_job("JOB_F105_S3", description_vi="S3 guard", handler=_s3_handler, enabled=True)
        pid = _approve_plan(self.svc, "INC-003", "F105-01 Manual S1->S2->Auto S3", [
            {"tool_code": "manual_review", "label": "Manual S1"},
            {"tool_code": "manual_review", "label": "Manual S2"},
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F105_S3", "partition_date": "2026-12-20"}, "label": "Auto S3"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]

        httpd = srv_mod.create_server("127.0.0.1", 0, ui_mode="spm05", spm05_service=self.svc)
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            base = f"http://127.0.0.1:{httpd.server_port}"
            c_miss, b_miss = _http_req(base, "POST", f"/api/v2/plan-runs/{run_id}/confirm-manual", token="sess-ops-core", body={"note": "No step_id"})
            self.assertEqual(c_miss, 400, b_miss)
            self.assertEqual(b_miss.get("error_code"), "MISSING_STEP_ID")

            c_blank, b_blank = _http_req(base, "POST", f"/api/v2/plan-runs/{run_id}/confirm-manual", token="sess-ops-core", body={"step_id": "   ", "note": "Blank"})
            self.assertEqual(c_blank, 400, b_blank)
            self.assertEqual(b_blank.get("error_code"), "MISSING_STEP_ID")

            c_bad, b_bad = _http_req(base, "POST", f"/api/v2/plan-runs/{run_id}/confirm-manual", token="sess-ops-core", body={"step_id": "S99", "note": "Invalid"})
            self.assertEqual(c_bad, 409, b_bad)
            self.assertEqual(b_bad.get("error_code"), "INVALID_STEP_ID")

            c_early, b_early = _http_req(base, "POST", f"/api/v2/plan-runs/{run_id}/confirm-manual", token="sess-ops-core", body={"step_id": "S2", "note": "Too early"})
            self.assertEqual(c_early, 409, b_early)
            self.assertEqual(b_early.get("error_code"), "MANUAL_STEP_NOT_AWAITING")

            # Confirm S1 once -> pauses at S2 WAITING_MANUAL (1/3), S3 PENDING
            c_ok1, b_ok1 = _http_req(base, "POST", f"/api/v2/plan-runs/{run_id}/confirm-manual", token="sess-ops-core", body={"step_id": "S1", "note": "Confirmed S1"})
            self.assertEqual(c_ok1, 200, b_ok1)
            r1 = b_ok1["run"]
            self.assertEqual(r1["status"], "WAITING_MANUAL")
            self.assertEqual(r1["evidence"]["progress_text"], "1/3")
            self.assertEqual([s["status"] for s in r1["steps_result"]], ["MANUAL_CONFIRMED", "AWAITING_MANUAL_CONFIRMATION", "PENDING"])
            self.assertEqual(s3_calls["n"], 0)

            # Duplicate identical request for S1 -> MUST return 409, MUST NOT confirm S2 or run S3!
            c_dup, b_dup = _http_req(base, "POST", f"/api/v2/plan-runs/{run_id}/confirm-manual", token="sess-ops-core", body={"step_id": "S1", "note": "Confirmed S1"})
            self.assertEqual(c_dup, 409, b_dup)
            self.assertEqual(b_dup.get("error_code"), "STEP_ALREADY_CONFIRMED")
            cur = self.svc.list_plan_runs("sess-ops-core", pid)["runs"][0]
            self.assertEqual(cur["status"], "WAITING_MANUAL")
            self.assertEqual([s["status"] for s in cur["steps_result"]], ["MANUAL_CONFIRMED", "AWAITING_MANUAL_CONFIRMATION", "PENDING"])
            self.assertEqual(s3_calls["n"], 0)
        finally:
            httpd.shutdown()
            httpd.server_close()
            th.join(timeout=5)

    def test_f105_02_concurrent_two_ops_sessions_confirm_s1(self):
        s3_calls = {"n": 0}
        def _s3_handler(_ctx):
            s3_calls["n"] += 1
            return {"ok": True, "external_job_id": "S3-CONC", "detail": "S3 ran"}
        self.svc.sp18_plans.register_isolated_job("JOB_F105_CONC", description_vi="S3 conc", handler=_s3_handler, enabled=True)
        pid = _approve_plan(self.svc, "INC-003", "F105-02 Concurrent S1", [
            {"tool_code": "manual_review", "label": "Manual S1"},
            {"tool_code": "manual_review", "label": "Manual S2"},
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F105_CONC", "partition_date": "2026-12-20"}, "label": "Auto S3"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]

        barrier = threading.Barrier(2)
        outs = []

        def _worker(tok):
            barrier.wait()
            outs.append(self.svc.confirm_manual_plan_step(tok, run_id, {"step_id": "S1", "note": f"Confirm by {tok}"}))

        t1 = threading.Thread(target=_worker, args=("sess-ops-core",))
        t2 = threading.Thread(target=_worker, args=("sess-admin-sys",))
        t1.start(); t2.start(); t1.join(); t2.join()
        self.assertEqual(sorted(o["status_code"] for o in outs), [200, 409], outs)
        cur = self.svc.list_plan_runs("sess-ops-core", pid)["runs"][0]
        self.assertEqual(cur["status"], "WAITING_MANUAL")
        self.assertEqual(cur["evidence"]["progress_text"], "1/3")
        self.assertEqual([s["status"] for s in cur["steps_result"]], ["MANUAL_CONFIRMED", "AWAITING_MANUAL_CONFIRMATION", "PENDING"])
        self.assertEqual(s3_calls["n"], 0)

    def test_f105_03_owner_can_verify_after_ops_execution_and_iam_still_enforced(self):
        self.svc.set_demo_source_state("sess-de-bank", "INC-003", "fully_fixed_pass")
        pid = _approve_plan(self.svc, "INC-003", "F105-03 Owner Verify", [
            {"tool_code": "remeasure_monitor_period", "label": "Đo lại PASS"},
        ])
        sim = self.svc.transition_action_plan("sess-ops-core", pid, "simulate")
        self.assertEqual(sim["status_code"], 200)
        ex = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})
        self.assertEqual(ex["run"]["status"], "COMPLETED")

        # Mark downstreams verified on INC-003 so verify passes all recovery gates
        inc = self.svc.get_incident_detail("sess-de-bank", "INC-003")["incident"]
        dns = [d["fqn"] for d in inc["downstreams"]]
        self.svc.con.execute("UPDATE spm05_incident SET verified_downstreams_json=? WHERE incident_id='INC-003'", (json.dumps(dns),))
        self.svc.con.commit()

        # Manager still forbidden
        m_res = self.svc.transition_action_plan("sess-mgr-exec", pid, "verify")
        self.assertEqual(m_res["status_code"], 403, m_res)

        # Data Owner allowed to verify
        o_res = self.svc.transition_action_plan("sess-own-bank", pid, "verify")
        self.assertEqual(o_res["status_code"], 200, o_res)
        self.assertEqual(o_res["state"], "VERIFIED")


if __name__ == "__main__":
    unittest.main()
