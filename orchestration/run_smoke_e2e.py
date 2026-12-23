"""Kiểm thử smoke end-to-end độc lập ORCH-SMOKE-01 (ORCH-01 R02, mục III).

Chạy toàn bộ luồng thật trong một bare Git repository cách ly hoàn toàn (không chạm
nhánh production hay SP-06):
  Signed Git Event (ORCH-SMOKE-01)
  -> EventDispatcher (F01 git verify-commit + SHA-256 + phê duyệt độc lập + ExecutionLock)
  -> Antigravity CLI thật (`agy -p --output-format json`, không bỏ qua quyền CLI, F02 fail-closed)
  -> Commit & push non-force nhánh `feat/orch-smoke-01`
  -> Cập nhật status `REVIEW`, ghi report & phát sự kiện `REVIEW_READY`
  -> F04 Remote Fetch & Verification Gate.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

from orchestration.event_dispatcher import (
    ALLOWED_CONTROL_BRANCH,
    ALLOWED_REPOSITORY,
    EventDispatcher,
    GitControlClient,
    _find_agy_binary,
    invoke_agy_headless,
    publish_review_ready,
)
from orchestration.test_event_dispatcher import OrchestrationFixture, TRUSTED_AUTHOR


def run_orch_smoke_01() -> dict:
    agy_bin = _find_agy_binary()
    if not agy_bin:
        raise RuntimeError("Không tìm thấy Antigravity CLI (agy.exe) để chạy ORCH-SMOKE-01.")

    tmpdir = Path(tempfile.mkdtemp(prefix="orch_smoke_01_"))
    try:
        fx = OrchestrationFixture(tmpdir)
        instruction_bytes = (
            b"# ORCH-SMOKE-01\n"
            b"Independent end-to-end orchestration smoke verification task.\n"
            b"Do not touch SP-06 or production.\n"
        )
        ctrl_commit, instr_sha = fx.setup_valid_task(
            task_id="ORCH-SMOKE-01",
            target_branch="feat/orch-smoke-01",
            instruction_bytes=instruction_bytes,
        )
        fx.add_approval(
            task_id="ORCH-SMOKE-01",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
            approved_by="repository_owner",
        )
        event_rel = fx.add_event(
            event_id="evt-orch-smoke-01-20261223",
            task_id="ORCH-SMOKE-01",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )

        cli_evidence: dict = {}

        def real_agy_smoke_executor(ctx: dict) -> dict:
            # Gọi thật `agy -p` với prompt tĩnh đã kiểm chứng và KHÔNG bỏ qua quyền CLI (Req 12 & F02)
            smoke_prompt = (
                "You are running an isolated ORCH-SMOKE-01 verification check. "
                "Do not run shell commands or modify files. "
                f"Reply with exactly: SMOKE_OK:{ctx['task_id']}:{ctx['execution_id']}"
            )
            res = invoke_agy_headless(
                agy_bin,
                smoke_prompt,
                cwd=fx.work,
                timeout_seconds=90,
                extra_flags=["--disable-slash-commands"],
            )
            cli_evidence.update(
                {
                    "ok": res["ok"],
                    "returncode": res["returncode"],
                    "reason": res["reason"],
                    "conversation_id": res["parsed"].get("conversation_id", ""),
                    "status": res["parsed"].get("status", ""),
                    "duration_seconds": res["parsed"].get("duration_seconds"),
                    "response_preview": res["parsed"].get("response", "").strip()[:120],
                }
            )
            if not res["ok"]:
                return res

            # Đẩy commit thật lên nhánh feat/orch-smoke-01 trên bare origin cách ly
            target_head = fx.push_target_branch_commit(
                ctx["target_branch"],
                filename="orch_smoke_01_evidence.json",
                body=json.dumps(
                    {
                        "task_id": ctx["task_id"],
                        "execution_id": ctx["execution_id"],
                        "cli_conversation_id": cli_evidence["conversation_id"],
                        "cli_status": cli_evidence["status"],
                        "instruction_sha256": ctx["instruction_sha256"],
                    },
                    indent=2,
                )
                + "\n",
            )

            # Cập nhật status REVIEW, ghi report & phát sự kiện REVIEW_READY lên origin/control
            publish_review_ready(
                control_repo_dir=fx.work,
                task_id=ctx["task_id"],
                status_payload={
                    "schema_version": 1,
                    "task_id": ctx["task_id"],
                    "status": "REVIEW",
                    "repository": ALLOWED_REPOSITORY,
                    "control_branch": ALLOWED_CONTROL_BRANCH,
                    "execution_id": ctx["execution_id"],
                    "target_branch": ctx["target_branch"],
                    "target_head_commit": target_head,
                    "instruction_sha256": ctx["instruction_sha256"],
                    "report_file": ctx["report_file"],
                    "auto_merge": False,
                    "self_approved": False,
                },
                report_markdown=(
                    f"# ORCH-SMOKE-01 Report\n\n"
                    f"- Execution ID: `{ctx['execution_id']}`\n"
                    f"- Target Branch: `{ctx['target_branch']}` @ `{target_head}`\n"
                    f"- Antigravity CLI conversation: `{cli_evidence['conversation_id']}` (`status={cli_evidence['status']}`)\n"
                ),
                target_branch=ctx["target_branch"],
                target_head_commit=target_head,
                control_commit=ctx["control_commit"],
                instruction_sha256=ctx["instruction_sha256"],
                execution_id=ctx["execution_id"],
                push=True,
            )
            return res

        dispatcher = fx.make_dispatcher(executor=real_agy_smoke_executor)

        # Bước A (F03): Chạy dry-run trước, xác nhận KHÔNG tiêu thụ event_id
        dry_outcome = dispatcher.process_event_file(event_rel, fetch=True, dry_run=True)
        if dry_outcome.decision != "VERIFIED_DRY_RUN" or dry_outcome.recorded_in_ledger:
            raise RuntimeError(f"Dry-run failed expectations: {dry_outcome.to_dict()}")

        # Bước B: Chạy thật cùng event_id -> Event -> Dispatcher -> agy -> Git -> Report -> REVIEW_READY -> F04 Verify
        real_outcome = dispatcher.process_event_file(event_rel, fetch=False, dry_run=False)
        if real_outcome.decision != "DISPATCHED_REVIEW_READY":
            raise RuntimeError(f"Real smoke dispatch failed: {real_outcome.to_dict()}")

        # Bước C: Chạy lặp lại cùng event_id -> phải SKIPPED_DUPLICATE_EVENT
        dup_outcome = dispatcher.process_event_file(event_rel, fetch=False, dry_run=False)
        if dup_outcome.decision != "SKIPPED_DUPLICATE_EVENT":
            raise RuntimeError(f"Duplicate check failed: {dup_outcome.to_dict()}")

        return {
            "smoke_task_id": "ORCH-SMOKE-01",
            "signer_verified": TRUSTED_AUTHOR,
            "instruction_sha256": instr_sha,
            "dry_run_decision": dry_outcome.decision,
            "real_run_decision": real_outcome.decision,
            "duplicate_run_decision": dup_outcome.decision,
            "execution_id": real_outcome.execution_id,
            "cli_evidence": cli_evidence,
            "remote_verification": real_outcome.details.get("remote_verification", {}),
            "audit_log_entries": len(dispatcher.audit_log.read_entries()),
        }
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    summary = run_orch_smoke_01()
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    sys.exit(0)
