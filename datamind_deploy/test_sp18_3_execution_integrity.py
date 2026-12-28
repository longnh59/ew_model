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

    # ==========================================================
    # F-106: Isolate external_job_id per step (NO cross-step reuse)
    # ==========================================================
    def _register_s1_unknown_s2_timeout_pair(
        self,
        svc: SPM05OperatorService,
        job1: str,
        job2: str,
        ext1: str,
        *,
        ext2: str | None = None,
        shared_mode: bool = False,
        rec_seen: list[tuple[str, str]] | None = None,
        call_seen: list[str] | None = None,
        s2_timeout_without_id: bool = True,
    ) -> tuple[list[str], list[tuple[str, str]]]:
        calls = call_seen if call_seen is not None else []
        recs = rec_seen if rec_seen is not None else []

        def _register_one(jcode: str, step_marker: str):
            def _handler(ctx):
                dedup = str(ctx.get("job_dedup_key") or "")
                calls.append(f"{jcode}:{dedup}")
                is_s2 = (":S2:" in dedup) if shared_mode else (jcode == job2)
                if not is_s2:
                    return {
                        "ok": False,
                        "status": "UNKNOWN_OUTCOME",
                        "external_job_id": ext1,
                        "detail": f"Step 1 ({jcode}) mất phản hồi sau khi nhận {ext1}",
                    }
                if s2_timeout_without_id:
                    raise TimeoutError(f"Timeout trước khi nhận external_job_id cho {jcode}")
                return {
                    "ok": False,
                    "status": "UNKNOWN_OUTCOME",
                    "external_job_id": ext2,
                    "detail": f"Step 2 ({jcode}) mất phản hồi sau khi nhận {ext2}",
                }

            def _reconciler(eid):
                recs.append((jcode, eid))
                return {"completed": eid in (ext1, ext2), "detail": f"Reconciled {jcode}/{eid}"}

            svc.sp18_plans.register_isolated_job(
                jcode,
                description_vi=f"F-106 {step_marker}",
                handler=_handler,
                reconciler=_reconciler,
                enabled=True,
            )

        if shared_mode:
            _register_one(job1, "shared")
        else:
            _register_one(job1, "s1")
            _register_one(job2, "s2")
        return calls, recs

    def test_f106_01_s1_reconciled_s2_timeout_without_id_cannot_reuse_s1_id(self):
        calls, recs = self._register_s1_unknown_s2_timeout_pair(
            self.svc, "JOB_F106_1A", "JOB_F106_1B", "EXT-A-01"
        )
        pid = _approve_plan(self.svc, "INC-003", "F106-01 S1 ok S2 timeout no ID", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_1A", "partition_date": "2026-12-20"}, "label": "Ext S1"},
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_1B", "partition_date": "2026-12-20"}, "label": "Ext S2"},
        ])
        ex = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})
        run_id = ex["run"]["run_id"]
        self.assertEqual(ex["run"]["status"], "NEEDS_RECONCILE")
        self.assertEqual(ex["run"]["steps_result"][0]["external_job_id"], "EXT-A-01")

        # Reconcile S1 -> S2 runs and raises TimeoutError BEFORE returning an ID
        rec1 = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")
        self.assertEqual(rec1["status_code"], 200, rec1)
        r_after_s1 = rec1["run"]
        self.assertEqual(r_after_s1["status"], "NEEDS_RECONCILE", r_after_s1)
        self.assertEqual(r_after_s1["evidence"]["progress_text"], "1/2")
        self.assertEqual(r_after_s1["steps_result"][0]["status"], "EXECUTED")
        self.assertEqual(r_after_s1["steps_result"][0]["external_job_id"], "EXT-A-01")
        self.assertTrue(r_after_s1["steps_result"][0].get("reconciled_at"))
        self.assertEqual(r_after_s1["steps_result"][1]["status"], "NEEDS_RECONCILE")
        self.assertIsNone(r_after_s1["steps_result"][1].get("external_job_id"))
        self.assertIsNone(r_after_s1.get("external_job_id"))
        self.assertEqual(recs, [("JOB_F106_1A", "EXT-A-01")])
        self.assertEqual(len(calls), 2)

        # Attempt reconcile S2 -> MUST block 409 MISSING_EXTERNAL_JOB_ID, NEVER reuse EXT-A-01, NEVER rerun handler!
        rec2 = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S2")
        self.assertEqual(rec2["status_code"], 409, rec2)
        self.assertFalse(rec2.get("reconciled"))
        self.assertEqual(rec2.get("error_code"), "MISSING_EXTERNAL_JOB_ID")
        self.assertEqual(recs, [("JOB_F106_1A", "EXT-A-01")])
        self.assertEqual(len(calls), 2)
        self.assertEqual(rec2["run"]["status"], "NEEDS_RECONCILE")
        self.assertEqual(rec2["run"]["evidence"]["progress_text"], "1/2")
        self.assertEqual(rec2["run"]["steps_result"][0]["status"], "EXECUTED")
        self.assertEqual(rec2["run"]["steps_result"][0]["external_job_id"], "EXT-A-01")
        self.assertTrue(rec2["run"]["steps_result"][0].get("reconciled_at"))

    def test_f106_02_two_steps_same_job_code_different_step_id(self):
        # Nhánh A: cùng job_code, S2 timeout không nhận ID -> chặn dùng lại ID S1
        calls_a, recs_a = self._register_s1_unknown_s2_timeout_pair(
            self.svc, "JOB_F106_SHARED_A", "JOB_F106_SHARED_A", "SHARED-A-1",
            shared_mode=True, s2_timeout_without_id=True,
        )
        pid_a = _approve_plan(self.svc, "INC-003", "F106-02A Shared Job No S2 ID", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_SHARED_A", "partition_date": "2026-12-20"}, "label": "S1"},
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_SHARED_A", "partition_date": "2026-12-20"}, "label": "S2"},
        ])
        run_a = self.svc.execute_action_plan("sess-ops-core", pid_a, {"confirm_execution": True})["run"]["run_id"]
        rec_a1 = self.svc.reconcile_plan_run("sess-ops-core", run_a, step_id="S1")
        self.assertEqual(rec_a1["run"]["status"], "NEEDS_RECONCILE")
        self.assertIsNone(rec_a1["run"]["steps_result"][1].get("external_job_id"))
        rec_a2 = self.svc.reconcile_plan_run("sess-ops-core", run_a, step_id="S2")
        self.assertEqual(rec_a2["status_code"], 409, rec_a2)
        self.assertEqual(rec_a2.get("error_code"), "MISSING_EXTERNAL_JOB_ID")
        self.assertEqual(recs_a, [("JOB_F106_SHARED_A", "SHARED-A-1")])
        self.assertEqual(len(calls_a), 2)

        # Nhánh B: cùng job_code, S1 và S2 có ID riêng -> COMPLETED 2/2 với đúng từng ID
        calls_b, recs_b = self._register_s1_unknown_s2_timeout_pair(
            self.svc, "JOB_F106_SHARED_B", "JOB_F106_SHARED_B", "SHARED-B-1",
            ext2="SHARED-B-2", shared_mode=True, s2_timeout_without_id=False,
        )
        pid_b = _approve_plan(self.svc, "INC-003", "F106-02B Shared Job Distinct IDs", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_SHARED_B", "partition_date": "2026-12-20"}, "label": "S1"},
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_SHARED_B", "partition_date": "2026-12-20"}, "label": "S2"},
        ])
        run_b = self.svc.execute_action_plan("sess-ops-core", pid_b, {"confirm_execution": True})["run"]["run_id"]
        rec_b1 = self.svc.reconcile_plan_run("sess-ops-core", run_b, step_id="S1")
        self.assertEqual(rec_b1["run"]["status"], "NEEDS_RECONCILE")
        self.assertEqual(rec_b1["run"]["steps_result"][1]["external_job_id"], "SHARED-B-2")
        rec_b2 = self.svc.reconcile_plan_run("sess-ops-core", run_b, step_id="S2")
        self.assertEqual(rec_b2["status_code"], 200, rec_b2)
        self.assertEqual(rec_b2["run"]["status"], "COMPLETED")
        self.assertEqual(rec_b2["run"]["evidence"]["progress_text"], "2/2")
        self.assertEqual(recs_b, [("JOB_F106_SHARED_B", "SHARED-B-1"), ("JOB_F106_SHARED_B", "SHARED-B-2")])
        self.assertEqual(len(calls_b), 2)

    def test_f106_03_two_steps_different_job_codes(self):
        alpha_recs, beta_recs = [], []
        self.svc.sp18_plans.register_isolated_job(
            "JOB_F106_ALPHA", description_vi="Alpha",
            handler=lambda _c: {"ok": False, "status": "UNKNOWN_OUTCOME", "external_job_id": "ALPHA-1", "detail": "unk"},
            reconciler=lambda eid: (alpha_recs.append(eid), {"completed": eid == "ALPHA-1", "detail": "alpha ok"})[1],
            enabled=True,
        )
        def _beta(_c):
            raise TimeoutError("Beta timeout before ID")
        self.svc.sp18_plans.register_isolated_job(
            "JOB_F106_BETA", description_vi="Beta",
            handler=_beta,
            reconciler=lambda eid: (beta_recs.append(eid), {"completed": True, "detail": "should not run"})[1],
            enabled=True,
        )
        pid = _approve_plan(self.svc, "INC-003", "F106-03 Different job codes", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_ALPHA", "partition_date": "2026-12-20"}, "label": "Alpha"},
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_BETA", "partition_date": "2026-12-20"}, "label": "Beta"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]
        self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")
        rec2 = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S2")
        self.assertEqual(rec2["status_code"], 409, rec2)
        self.assertEqual(rec2.get("error_code"), "MISSING_EXTERNAL_JOB_ID")
        self.assertEqual(alpha_recs, ["ALPHA-1"])
        self.assertEqual(beta_recs, [])
        self.assertEqual(rec2["run"]["status"], "NEEDS_RECONCILE")
        self.assertEqual(rec2["run"]["steps_result"][0]["status"], "EXECUTED")
        self.assertEqual(rec2["run"]["steps_result"][0]["external_job_id"], "ALPHA-1")

    def test_f106_04_restart_before_reconcile_s2_preserves_isolation(self):
        self._register_s1_unknown_s2_timeout_pair(self.svc, "JOB_F106_4A", "JOB_F106_4B", "EXT-4A")
        pid = _approve_plan(self.svc, "INC-003", "F106-04 Restart isolation", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_4A", "partition_date": "2026-12-20"}, "label": "S1"},
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_4B", "partition_date": "2026-12-20"}, "label": "S2"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]
        r1 = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")["run"]
        self.assertEqual(r1["status"], "NEEDS_RECONCILE")
        self.assertEqual(r1["evidence"]["progress_text"], "1/2")
        self.svc.close()

        svc2 = SPM05OperatorService(db_path=str(self.db_path))
        try:
            recs2 = []
            def _bad_rec(eid):
                recs2.append(eid)
                return {"completed": True, "detail": "MUST NOT BE CALLED"}
            svc2.sp18_plans.register_isolated_job(
                "JOB_F106_4B", description_vi="S2", handler=lambda _c: {"ok": False}, reconciler=_bad_rec, enabled=True
            )
            cur = svc2.list_plan_runs("sess-ops-core", pid)["runs"][0]
            self.assertEqual(cur["steps_result"][0]["status"], "EXECUTED")
            self.assertEqual(cur["steps_result"][0]["external_job_id"], "EXT-4A")
            self.assertTrue(cur["steps_result"][0].get("reconciled_at"))
            self.assertEqual(cur["steps_result"][1]["status"], "NEEDS_RECONCILE")
            self.assertIsNone(cur["steps_result"][1].get("external_job_id"))
            self.assertIsNone(cur.get("external_job_id"))

            rec2 = svc2.reconcile_plan_run("sess-ops-core", run_id, step_id="S2")
            self.assertEqual(rec2["status_code"], 409, rec2)
            self.assertEqual(rec2.get("error_code"), "MISSING_EXTERNAL_JOB_ID")
            self.assertEqual(recs2, [])
            self.assertEqual(rec2["run"]["status"], "NEEDS_RECONCILE")
            self.assertEqual(rec2["run"]["evidence"]["progress_text"], "1/2")
        finally:
            svc2.close()
            self.svc = SPM05OperatorService(db_path=str(self.db_path))

    def test_f106_05_missing_external_id_never_invokes_reconciler_with_other_step_id(self):
        recs = []
        self._register_s1_unknown_s2_timeout_pair(
            self.svc, "JOB_F106_5A", "JOB_F106_5B", "EXT-5A", rec_seen=recs
        )
        pid = _approve_plan(self.svc, "INC-003", "F106-05 Guard against run-level/foreign ID", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_5A", "partition_date": "2026-12-20"}, "label": "S1"},
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_5B", "partition_date": "2026-12-20"}, "label": "S2"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]
        self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")

        # Force stale run-level external_job_id (simulating legacy row) while S2 has NO ID
        with self.svc._lock:
            self.svc.con.execute("UPDATE sp18_execution_run SET external_job_id=? WHERE run_id=?", ("EXT-5A", run_id))
            self.svc.con.commit()
        rec_miss = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S2")
        self.assertEqual(rec_miss["status_code"], 409, rec_miss)
        self.assertEqual(rec_miss.get("error_code"), "MISSING_EXTERNAL_JOB_ID")
        self.assertEqual(recs, [("JOB_F106_5A", "EXT-5A")])

        # Force S2.external_job_id to duplicate S1's ID -> MUST reject FOREIGN_EXTERNAL_JOB_ID
        with self.svc._lock:
            row = self.svc.con.execute("SELECT steps_result_json FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()
            st = json.loads(row["steps_result_json"])
            st[1]["external_job_id"] = "EXT-5A"
            self.svc.con.execute("UPDATE sp18_execution_run SET steps_result_json=? WHERE run_id=?", (json.dumps(st), run_id))
            self.svc.con.commit()
        rec_foreign = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S2")
        self.assertEqual(rec_foreign["status_code"], 409, rec_foreign)
        self.assertEqual(rec_foreign.get("error_code"), "FOREIGN_EXTERNAL_JOB_ID")
        self.assertEqual(recs, [("JOB_F106_5A", "EXT-5A")])

    def test_f106_06_s2_with_own_valid_external_id_reconciles_to_completed(self):
        calls, recs = self._register_s1_unknown_s2_timeout_pair(
            self.svc, "JOB_F106_6A", "JOB_F106_6B", "EXT-6A",
            ext2="EXT-6B", s2_timeout_without_id=False,
        )
        pid = _approve_plan(self.svc, "INC-003", "F106-06 Distinct valid IDs", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_6A", "partition_date": "2026-12-20"}, "label": "S1"},
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_6B", "partition_date": "2026-12-20"}, "label": "S2"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]
        rec1 = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")
        self.assertEqual(rec1["run"]["status"], "NEEDS_RECONCILE")
        self.assertEqual(rec1["run"]["steps_result"][0]["external_job_id"], "EXT-6A")
        self.assertEqual(rec1["run"]["steps_result"][1]["external_job_id"], "EXT-6B")

        rec2 = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S2")
        self.assertEqual(rec2["status_code"], 200, rec2)
        self.assertTrue(rec2["reconciled"])
        self.assertEqual(rec2["run"]["status"], "COMPLETED")
        self.assertEqual(rec2["run"]["evidence"]["progress_text"], "2/2")
        self.assertEqual(recs, [("JOB_F106_6A", "EXT-6A"), ("JOB_F106_6B", "EXT-6B")])
        self.assertEqual(len(calls), 2)

    def test_f106_07_duplicate_reconcile_never_advances_to_next_step(self):
        calls, recs = self._register_s1_unknown_s2_timeout_pair(
            self.svc, "JOB_F106_7A", "JOB_F106_7B", "EXT-7A",
            ext2="EXT-7B", s2_timeout_without_id=False,
        )
        pid = _approve_plan(self.svc, "INC-003", "F106-07 Dup & missing step_id", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_7A", "partition_date": "2026-12-20"}, "label": "S1"},
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_7B", "partition_date": "2026-12-20"}, "label": "S2"},
        ])
        run_id = self.svc.execute_action_plan("sess-ops-core", pid, {"confirm_execution": True})["run"]["run_id"]
        # Thiếu step_id trên plan nhiều external step -> 400 MISSING_STEP_ID
        rec_no_sid = self.svc.reconcile_plan_run("sess-ops-core", run_id)
        self.assertEqual(rec_no_sid["status_code"], 400, rec_no_sid)
        self.assertEqual(rec_no_sid.get("error_code"), "MISSING_STEP_ID")
        self.assertEqual(recs, [])

        # Reconcile S1 OK -> S2 NEEDS_RECONCILE
        self.assertEqual(self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")["status_code"], 200)
        # Reconcile lặp S1 -> 409 RECONCILE_STEP_NOT_NEEDED, tuyệt đối không nhảy sang S2!
        rec_dup = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="S1")
        self.assertEqual(rec_dup["status_code"], 409, rec_dup)
        self.assertEqual(rec_dup.get("error_code"), "RECONCILE_STEP_NOT_NEEDED")
        self.assertEqual(recs, [("JOB_F106_7A", "EXT-7A")])
        self.assertEqual(rec_dup["run"]["status"], "NEEDS_RECONCILE")
        self.assertEqual(rec_dup["run"]["steps_result"][1]["status"], "NEEDS_RECONCILE")
        # Thiếu step_id sau khi đã đối soát S1 -> vẫn 400 MISSING_STEP_ID, không nhảy sang S2!
        rec_no_sid2 = self.svc.reconcile_plan_run("sess-ops-core", run_id, step_id="  ")
        self.assertEqual(rec_no_sid2["status_code"], 400, rec_no_sid2)
        self.assertEqual(rec_no_sid2.get("error_code"), "MISSING_STEP_ID")
        self.assertEqual(recs, [("JOB_F106_7A", "EXT-7A")])
        self.assertEqual(len(calls), 2)

    def test_f106_08_http_real_server_and_restart_f106(self):
        recs1 = []
        self._register_s1_unknown_s2_timeout_pair(
            self.svc, "JOB_F106_HTTP_A", "JOB_F106_HTTP_B", "EXT-HTTP-A", rec_seen=recs1
        )
        pid = _approve_plan(self.svc, "INC-003", "F106-08 Real HTTP + restart", [
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_HTTP_A", "partition_date": "2026-12-20"}, "label": "S1"},
            {"tool_code": "rerun_isolated_registered_job", "params": {"job_code": "JOB_F106_HTTP_B", "partition_date": "2026-12-20"}, "label": "S2"},
        ])
        httpd1 = srv_mod.create_server("127.0.0.1", 0, ui_mode="spm05", spm05_service=self.svc)
        th1 = threading.Thread(target=httpd1.serve_forever, daemon=True)
        th1.start()
        try:
            base1 = f"http://127.0.0.1:{httpd1.server_port}"
            st_ex, b_ex = _http_req(base1, "POST", f"/api/v2/plans/{pid}/execute", token="sess-ops-core", body={"confirm_execution": True})
            self.assertEqual(st_ex, 200, b_ex)
            run_id = b_ex["run"]["run_id"]
            st_r1, b_r1 = _http_req(base1, "POST", f"/api/v2/plan-runs/{run_id}/reconcile", token="sess-ops-core", body={"step_id": "S1"})
            self.assertEqual(st_r1, 200, b_r1)
            self.assertEqual(b_r1["run"]["status"], "NEEDS_RECONCILE")
            self.assertEqual(b_r1["run"]["evidence"]["progress_text"], "1/2")
            self.assertIsNone(b_r1["run"]["steps_result"][1].get("external_job_id"))
        finally:
            httpd1.shutdown()
            httpd1.server_close()
            th1.join(timeout=5)
            self.svc.close()

        # Full restart server 2 on same SQLite file
        svc2 = SPM05OperatorService(db_path=str(self.db_path))
        recs2 = []
        svc2.sp18_plans.register_isolated_job(
            "JOB_F106_HTTP_B", description_vi="HTTP S2",
            handler=lambda _c: {"ok": False},
            reconciler=lambda eid: (recs2.append(eid), {"completed": True, "detail": "BAD"})[1],
            enabled=True,
        )
        httpd2 = srv_mod.create_server("127.0.0.1", 0, ui_mode="spm05", spm05_service=svc2)
        th2 = threading.Thread(target=httpd2.serve_forever, daemon=True)
        th2.start()
        try:
            base2 = f"http://127.0.0.1:{httpd2.server_port}"
            st_r2, b_r2 = _http_req(base2, "POST", f"/api/v2/plan-runs/{run_id}/reconcile", token="sess-ops-core", body={"step_id": "S2"})
            self.assertEqual(st_r2, 409, b_r2)
            self.assertFalse(b_r2.get("reconciled"))
            self.assertEqual(b_r2.get("error_code"), "MISSING_EXTERNAL_JOB_ID")
            self.assertEqual(recs2, [])
            self.assertEqual(b_r2["run"]["status"], "NEEDS_RECONCILE")
            self.assertEqual(b_r2["run"]["evidence"]["progress_text"], "1/2")
            self.assertEqual(b_r2["run"]["steps_result"][0]["status"], "EXECUTED")
            self.assertEqual(b_r2["run"]["steps_result"][0]["external_job_id"], "EXT-HTTP-A")
            self.assertTrue(b_r2["run"]["steps_result"][0].get("reconciled_at"))
        finally:
            httpd2.shutdown()
            httpd2.server_close()
            th2.join(timeout=5)
            svc2.close()
            self.svc = SPM05OperatorService(db_path=str(self.db_path))

    # ==========================================================
    # F-107: CI workflow completeness guard (no missing test_*)
    # ==========================================================
    def test_f107_ci_workflow_covers_all_unit_test_modules_and_excludes_env_tests(self):
        ci_text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        # Separate default `test:` job section from special-env jobs
        test_job_section = ci_text.split("\n  sp13-browser:", 1)[0]
        self.assertNotIn("sp13_browser", test_job_section)
        self.assertNotIn("sp14_pg_backend", test_job_section)

        # dq_ew & datamind_deploy: either unittest discover OR every test_*.py explicitly listed
        for suite_dir in ("dq_ew", "datamind_deploy"):
            files = sorted(p.stem for p in (ROOT / suite_dir).glob("test_*.py"))
            uses_discover = (
                f"working-directory: {suite_dir}" in test_job_section
                and "unittest discover" in test_job_section
                and 'test_*.py' in test_job_section
            )
            if not uses_discover:
                missing = [m for m in files if m not in test_job_section]
                self.assertEqual(missing, [], f"Thiếu module test trong CI ({suite_dir}): {missing}")

        # live_lab & benchmarks (namespace dirs without __init__.py)
        for pkg in ("live_lab",):
            files = sorted(f"{pkg}.{p.stem}" for p in (ROOT / pkg).glob("test_*.py"))
            missing = [m for m in files if m not in test_job_section]
            self.assertEqual(missing, [], f"Thiếu module test trong CI ({pkg}): {missing}")
        bm_mods = sorted(
            str(p.relative_to(ROOT).with_suffix("")).replace("\\", ".").replace("/", ".")
            for p in (ROOT / "benchmarks").rglob("test_*.py")
        )
        missing_bm = [m for m in bm_mods if m not in test_job_section]
        self.assertEqual(missing_bm, [], f"Thiếu module benchmark test trong CI: {missing_bm}")


if __name__ == "__main__":
    unittest.main()
