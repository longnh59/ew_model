"""Bộ kiểm thử toàn diện cho ORCH-01 R02 Event-Driven Agent Orchestration.

Bao phủ đầy đủ F01..F06 và toàn bộ kịch bản yêu cầu:
- F01: Xác minh chữ ký mật mã thực tế bằng `git verify-commit` (SSH/GPG thật) + đối chiếu
  trusted signer; từ chối header `gpgsig` giả mạo, commit không ký và người ký không tin cậy.
- F02: Phản hồi CLI `agy -p` fail closed khi JSON lỗi, thiếu `status`, `status != SUCCESS`,
  có `error`, thiếu `conversation_id` hoặc exit != 0.
- F03: Dry-run KHÔNG tiêu thụ `event_id` thật; tách riêng `AuditLog` và `EventLedger`;
  sau dry-run chạy thật cùng `event_id` phải thành công.
- F04: Trước khi kết luận `REVIEW_READY`, fetch remote và xác minh status, report,
  target commit trên remote, `execution_id` và `REVIEW_READY` event; CLI thành công nhưng
  không tạo report/status/event phải fail closed (`EXECUTION_VERIFICATION_FAILED`).
- F05: `CHANGES_REQUESTED` và `TASK_REVISION_READY` cho phép sửa task đang `REVIEW` với
  revision mới có phê duyệt độc lập, và chặn chạy lại revision cũ (`SKIPPED_OLD_REVISION`).
- F06: Fail closed khi thiếu điều kiện cách ly runner hoặc worktree dispatcher bẩn / sai commit.
- Cron 15 phút và event dispatcher dùng chung execution lock (loại trừ lẫn nhau).
- Mất kết nối mạng và runner restart + phục hồi stale lock.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import unittest

from orchestration.event_dispatcher import (
    ALLOWED_CONTROL_BRANCH,
    ALLOWED_REPOSITORY,
    EventDispatcher,
    ExecutionLock,
    GitControlClient,
    SecurityViolationError,
    build_agy_command,
    build_review_ready_event,
    build_static_worker_prompt,
    main as dispatcher_main,
    publish_review_ready,
    sanitize_env,
    validate_agy_headless_response,
    validate_event_payload,
    verify_clean_dispatcher_tree,
    verify_runner_isolation,
)


TRUSTED_AUTHOR = "96105590+longnh59@users.noreply.github.com"
TRUSTED_COMMITTER = "noreply@github.com"
UNTRUSTED_AUTHOR = "attacker@evil.example"
FAKE_BASE_COMMIT = "db5d7c971cfd50446756f05455f13776613ea208"


def _git(repo: Path, *args: str, env: dict[str, str] | None = None) -> str:
    merged_env = dict(os.environ)
    if env:
        merged_env.update(env)
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        env=merged_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def _generate_ssh_keypair(key_dir: Path, name: str) -> tuple[Path, Path]:
    """Tạo cặp khóa Ed25519 thật để ký và kiểm tra bằng `git verify-commit`."""
    key_dir.mkdir(parents=True, exist_ok=True)
    priv = key_dir / name
    pub = key_dir / f"{name}.pub"
    proc = subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(priv), "-C", name],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ssh-keygen failed: {proc.stderr.strip()}")
    return priv, pub


def _forged_header_commit(
    repo: Path,
    message: str,
    *,
    author_email: str = TRUSTED_AUTHOR,
    committer_email: str = TRUSTED_COMMITTER,
) -> str:
    """Tạo commit giả mạo CHỈ có text header gpgsig mà không có chữ ký mật mã hợp lệ (F01)."""
    tree_sha = _git(repo, "write-tree")
    parent_proc = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", "HEAD"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    parent_sha = parent_proc.stdout.strip() if parent_proc.returncode == 0 else ""
    ts = "1798000000 +0700"
    lines = [f"tree {tree_sha}"]
    if parent_sha:
        lines.append(f"parent {parent_sha}")
    lines.append(f"author longnh59 <{author_email}> {ts}")
    lines.append(f"committer GitHub <{committer_email}> {ts}")
    lines.append("gpgsig -----BEGIN SSH SIGNATURE-----")
    lines.append(" U1NIU0lHAAAAAQAAADMAAAALc3NoLWVkMjU1MTkAAAAgFORGEDNOTREALKEY")
    lines.append(" -----END SSH SIGNATURE-----")
    lines.append("")
    lines.append(message)
    raw_commit = ("\n".join(lines) + "\n").encode("utf-8")

    proc = subprocess.run(
        ["git", "-C", str(repo), "hash-object", "-t", "commit", "-w", "--stdin"],
        input=raw_commit,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"hash-object failed: {proc.stderr.decode('utf-8', errors='replace')}")
    commit_sha = proc.stdout.decode("utf-8").strip()
    _git(repo, "update-ref", "HEAD", commit_sha)
    return commit_sha


class OrchestrationFixture:
    """Tạo bare remote + control repo + cặp khóa ký mật mã thật cách ly cho mỗi test."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.origin = root / "origin.git"
        self.work = root / "control_repo"
        self.state = root / "runner_state"
        self.keys_dir = root / "keys"
        self.origin.mkdir(parents=True)
        self.work.mkdir(parents=True)
        self.state.mkdir(parents=True)

        # Tạo 2 khóa thật: khóa tin cậy của owner và khóa của bên ngoài không tin cậy
        self.trusted_priv, self.trusted_pub = _generate_ssh_keypair(self.keys_dir, "trusted_owner")
        self.untrusted_priv, self.untrusted_pub = _generate_ssh_keypair(self.keys_dir, "other_signer")

        self.allowed_signers = self.keys_dir / "allowed_signers"
        trusted_pub_txt = self.trusted_pub.read_text(encoding="utf-8").strip()
        other_pub_txt = self.untrusted_pub.read_text(encoding="utf-8").strip()
        # Cả 2 khóa có mặt trong allowed_signers để test đối chiếu danh tính trusted_signers
        self.allowed_signers.write_text(
            f"{TRUSTED_AUTHOR} {trusted_pub_txt}\n{UNTRUSTED_AUTHOR} {other_pub_txt}\n",
            encoding="utf-8",
            newline="\n",
        )

        _git(self.origin, "init", "--bare")
        _git(self.work, "init")
        _git(self.work, "checkout", "-b", ALLOWED_CONTROL_BRANCH)
        _git(self.work, "remote", "add", "origin", str(self.origin))
        _git(self.work, "config", "user.name", "longnh59")
        _git(self.work, "config", "user.email", TRUSTED_AUTHOR)
        _git(self.work, "config", "gpg.format", "ssh")
        _git(self.work, "config", "gpg.ssh.allowedSignersFile", str(self.allowed_signers))

    def write_and_commit(
        self,
        files: dict[str, bytes | str],
        message: str,
        *,
        author_email: str = TRUSTED_AUTHOR,
        committer_email: str = TRUSTED_COMMITTER,
        sign_mode: str = "trusted",
        push: bool = True,
    ) -> str:
        """sign_mode: 'trusted' | 'untrusted_key' | 'forged_header' | 'unsigned'."""
        for rel, content in files.items():
            abs_path = self.work / rel
            abs_path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                abs_path.write_bytes(content)
            else:
                abs_path.write_text(content, encoding="utf-8", newline="\n")
            _git(self.work, "add", rel)

        env = {
            "GIT_AUTHOR_NAME": "longnh59",
            "GIT_AUTHOR_EMAIL": author_email,
            "GIT_COMMITTER_NAME": "GitHub",
            "GIT_COMMITTER_EMAIL": committer_email,
        }
        if sign_mode == "forged_header":
            sha = _forged_header_commit(
                self.work,
                message,
                author_email=author_email,
                committer_email=committer_email,
            )
        elif sign_mode == "unsigned":
            _git(self.work, "commit", "--no-gpg-sign", "-m", message, env=env)
            sha = _git(self.work, "rev-parse", "HEAD")
        elif sign_mode == "untrusted_key":
            _git(
                self.work,
                "-c",
                f"user.signingkey={self.untrusted_priv}",
                "commit",
                "-S",
                "-m",
                message,
                env=env,
            )
            sha = _git(self.work, "rev-parse", "HEAD")
        else:
            _git(
                self.work,
                "-c",
                f"user.signingkey={self.trusted_priv}",
                "commit",
                "-S",
                "-m",
                message,
                env=env,
            )
            sha = _git(self.work, "rev-parse", "HEAD")

        if push:
            _git(self.work, "push", "origin", ALLOWED_CONTROL_BRANCH)
        return sha

    def push_target_branch_commit(self, target_branch: str, filename: str = "deliverable.txt", body: str = "ok\n") -> str:
        """Tạo commit thật trên nhánh tính năng feat/* và push lên bare origin (không đụng control branch)."""
        wt = self.root / f"wt_{target_branch.replace('/', '_')}"
        if not wt.exists():
            wt.mkdir(parents=True)
            _git(wt, "init")
            _git(wt, "remote", "add", "origin", str(self.origin))
            _git(wt, "config", "user.name", "longnh59")
            _git(wt, "config", "user.email", TRUSTED_AUTHOR)
            _git(wt, "checkout", "-b", target_branch)
        (wt / filename).write_text(body, encoding="utf-8", newline="\n")
        _git(wt, "add", filename)
        _git(wt, "commit", "--no-gpg-sign", "-m", f"feat: update {filename}")
        _git(wt, "push", "origin", f"HEAD:refs/heads/{target_branch}")
        return _git(wt, "rev-parse", "HEAD")

    def setup_valid_task(
        self,
        task_id: str = "SP-07",
        target_branch: str = "feat/sp07-sample",
        instruction_bytes: bytes = b"# SP-07\nImplement verified task cleanly.\n",
        extra_task_overrides: dict | None = None,
    ) -> tuple[str, str]:
        instr_rel = f".agents/tasks/{task_id}.md"
        instr_sha = hashlib.sha256(instruction_bytes).hexdigest()
        task_entry = {
            "task_id": task_id,
            "title": f"Task {task_id}",
            "status": "READY",
            "assigned_to": "antigravity",
            "base_branch": "main",
            "base_commit": FAKE_BASE_COMMIT,
            "target_branch": target_branch,
            "instruction_file": instr_rel,
            "instruction_sha256": instr_sha,
            "approval_required": True,
            "status_file": f".agents/status/{task_id}.json",
            "report_file": f".agents/reports/{task_id}_REPORT.md",
            "attempt_count": 0,
            "max_attempts": 3,
            "auto_merge": False,
            "production_access": False,
            "stop_at": "REVIEW",
        }
        if extra_task_overrides:
            task_entry.update(extra_task_overrides)

        queue_obj = {
            "schema_version": 1,
            "repository": ALLOWED_REPOSITORY,
            "control_branch": ALLOWED_CONTROL_BRANCH,
            "max_concurrent_tasks": 1,
            "tasks": [task_entry],
        }
        ctrl_commit = self.write_and_commit(
            {
                instr_rel: instruction_bytes,
                ".agents/queue/tasks.json": json.dumps(queue_obj, indent=2),
            },
            f"chore: enqueue {task_id}",
        )
        return ctrl_commit, instr_sha

    def add_approval(
        self,
        *,
        task_id: str,
        control_commit: str,
        instruction_sha256: str,
        approved_by: str = "repository_owner",
        approved: bool = True,
        auto_approve_others: bool = False,
        author_email: str = TRUSTED_AUTHOR,
        sign_mode: str = "trusted",
        revision_id: str = "",
        base_review_commit: str = "",
    ) -> str:
        approval_obj: dict = {
            "schema_version": 1,
            "task_id": task_id,
            "repository": ALLOWED_REPOSITORY,
            "control_branch": ALLOWED_CONTROL_BRANCH,
            "control_commit": control_commit,
            "instruction_sha256": instruction_sha256,
            "approved": approved,
            "approved_by": approved_by,
            "approved_at": "2026-12-23T11:30:00+07:00",
            "auto_approve_others": auto_approve_others,
        }
        if revision_id:
            approval_obj["revision_id"] = revision_id
            approval_obj["base_review_commit"] = base_review_commit
            rel = f".agents/approvals/{task_id}-{revision_id}.json"
        else:
            rel = f".agents/approvals/{task_id}.json"
        return self.write_and_commit(
            {rel: json.dumps(approval_obj, indent=2)},
            f"chore: approve {task_id} {revision_id}".strip(),
            author_email=author_email,
            sign_mode=sign_mode,
        )

    def add_event(
        self,
        *,
        event_id: str,
        task_id: str,
        control_commit: str,
        instruction_sha256: str,
        event_type: str = "TASK_DISPATCH",
        source: str = "gpt-chief-architect",
        extra_fields: dict | None = None,
        author_email: str = TRUSTED_AUTHOR,
        sign_mode: str = "trusted",
    ) -> str:
        payload: dict = {
            "schema_version": 1,
            "event_id": event_id,
            "event_type": event_type,
            "source": source,
            "repository": ALLOWED_REPOSITORY,
            "control_branch": ALLOWED_CONTROL_BRANCH,
            "control_commit": control_commit,
            "task_id": task_id,
            "instruction_file": f".agents/tasks/{task_id}.md",
            "instruction_sha256": instruction_sha256,
            "emitted_at": "2026-12-23T11:31:00+07:00",
        }
        if extra_fields:
            payload.update(extra_fields)
        rel = f".agents/events/{event_id}.json"
        self.write_and_commit(
            {rel: json.dumps(payload, indent=2)},
            f"chore: emit {event_id}",
            author_email=author_email,
            sign_mode=sign_mode,
        )
        return rel

    def deliver_full_review_artifacts(self, ctx: dict, *, body: str = "deliverable v1\n") -> str:
        """Mô phỏng worker đẩy nhánh feat/* + status REVIEW + report + sự kiện REVIEW_READY."""
        head_sha = self.push_target_branch_commit(
            ctx["target_branch"],
            filename=f"{ctx['task_id'].lower()}_{ctx.get('revision_id') or 'r01'}.txt",
            body=body,
        )
        publish_review_ready(
            control_repo_dir=self.work,
            task_id=ctx["task_id"],
            status_payload={
                "schema_version": 1,
                "task_id": ctx["task_id"],
                "status": "REVIEW",
                "execution_id": ctx["execution_id"],
                "target_branch": ctx["target_branch"],
                "target_head_commit": head_sha,
                "report_file": ctx["report_file"],
                "auto_merge": False,
                "self_approved": False,
            },
            report_markdown=f"# Báo cáo {ctx['task_id']} {ctx.get('revision_id', '')}\n- Đã kiểm thử đạt.\n",
            target_branch=ctx["target_branch"],
            target_head_commit=head_sha,
            control_commit=ctx["control_commit"],
            instruction_sha256=ctx["instruction_sha256"],
            execution_id=ctx["execution_id"],
            revision_id=ctx.get("revision_id", ""),
            push=True,
        )
        return head_sha

    def make_dispatcher(self, executor=None) -> EventDispatcher:
        policy = {
            "trusted_source_anchor": {
                "allowed_author_emails": [TRUSTED_AUTHOR],
                "allowed_committer_emails": [TRUSTED_COMMITTER],
                "require_verified_signature": True,
                "signature_format": "ssh",
                "ssh_allowed_signers_file": str(self.allowed_signers),
                "trusted_signers": [TRUSTED_AUTHOR],
            },
            "local_approvals": [],
        }
        return EventDispatcher(
            git_client=GitControlClient(self.work),
            state_dir=self.state,
            policy=policy,
            executor=executor,
        )


class TestEventDispatcherR02(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = Path(tempfile.mkdtemp(prefix="orch01_r02_test_"))
        self.fx = OrchestrationFixture(self._tmpdir)

    def tearDown(self) -> None:
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    # 1. Event hợp lệ + F04 xác minh remote đầy đủ + REVIEW_READY
    def test_valid_event_dispatches_and_verifies_remote_review_ready(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(task_id="SP-07")
        self.fx.add_approval(task_id="SP-07", control_commit=ctrl_commit, instruction_sha256=instr_sha)
        event_rel = self.fx.add_event(
            event_id="evt-sp07-dispatch-001",
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )

        def worker(ctx: dict) -> dict:
            self.fx.deliver_full_review_artifacts(ctx)
            return {"ok": True, "summary": "SUCCESS"}

        dispatcher = self.fx.make_dispatcher(executor=worker)
        outcome = dispatcher.process_event_file(event_rel, fetch=True, dry_run=False)

        self.assertEqual(outcome.decision, "DISPATCHED_REVIEW_READY")
        self.assertTrue(outcome.recorded_in_ledger)
        self.assertIn("remote_verification", outcome.details)
        rv_event = outcome.details["remote_verification"]["review_ready_event"]
        self.assertTrue(rv_event.startswith(".agents/events/"))

        # Quét lại sự kiện REVIEW_READY không tạo vòng lặp
        ignored = dispatcher.process_event_file(rv_event, fetch=False, dry_run=False)
        self.assertEqual(ignored.decision, "IGNORED_OUTBOUND_EVENT")

    # 2. F03: Dry-run KHÔNG tiêu thụ event_id; chạy thật sau đó với cùng event_id phải thành công
    def test_f03_dry_run_does_not_consume_event_id_then_real_run_succeeds(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(task_id="SP-07")
        self.fx.add_approval(task_id="SP-07", control_commit=ctrl_commit, instruction_sha256=instr_sha)
        event_rel = self.fx.add_event(
            event_id="evt-sp07-dry-then-real-001",
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )

        calls = 0

        def worker(ctx: dict) -> dict:
            nonlocal calls
            calls += 1
            self.fx.deliver_full_review_artifacts(ctx)
            return {"ok": True, "summary": "SUCCESS"}

        dispatcher = self.fx.make_dispatcher(executor=worker)
        dry_res = dispatcher.process_event_file(event_rel, fetch=True, dry_run=True)
        self.assertEqual(dry_res.decision, "VERIFIED_DRY_RUN")
        self.assertTrue(dry_res.dry_run)
        self.assertFalse(dry_res.recorded_in_ledger)
        self.assertIsNone(dispatcher.ledger.has_event("evt-sp07-dry-then-real-001"))
        self.assertEqual(calls, 0)

        # AuditLog đã ghi lại lượt dry-run nhưng tách biệt với EventLedger
        audit_entries = dispatcher.audit_log.read_entries()
        self.assertEqual(len(audit_entries), 1)
        self.assertTrue(audit_entries[0]["dry_run"])

        # Chạy thật ngay sau dry-run với CÙNG event_id -> thành công!
        real_res = dispatcher.process_event_file(event_rel, fetch=False, dry_run=False)
        self.assertEqual(real_res.decision, "DISPATCHED_REVIEW_READY")
        self.assertTrue(real_res.recorded_in_ledger)
        self.assertEqual(calls, 1)
        self.assertIsNotNone(dispatcher.ledger.has_event("evt-sp07-dry-then-real-001"))

        # Chạy thật lần nữa -> bị chống trùng bởi EventLedger
        dup_res = dispatcher.process_event_file(event_rel, fetch=False, dry_run=False)
        self.assertEqual(dup_res.decision, "SKIPPED_DUPLICATE_EVENT")
        self.assertEqual(calls, 1)

    # 3. F01: Xác minh mật mã `git verify-commit` thực tế — từ chối header giả mạo, không ký, sai signer
    def test_f01_invalid_signatures_and_untrusted_signer_rejected(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(task_id="SP-07")
        self.fx.add_approval(task_id="SP-07", control_commit=ctrl_commit, instruction_sha256=instr_sha)

        # 3a. Header gpgsig giả mạo (không có chữ ký mật mã hợp lệ)
        forged_hdr_rel = self.fx.add_event(
            event_id="evt-forged-gpgsig-001",
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
            sign_mode="forged_header",
        )
        # 3b. Commit không ký
        unsigned_rel = self.fx.add_event(
            event_id="evt-unsigned-002",
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
            sign_mode="unsigned",
        )
        # 3c. Commit có chữ ký mật mã hợp lệ NHƯNG ký bằng khóa không nằm trong trusted_signers
        wrong_signer_rel = self.fx.add_event(
            event_id="evt-untrusted-key-003",
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
            sign_mode="untrusted_key",
        )

        called = False

        def never_run(_ctx: dict) -> dict:
            nonlocal called
            called = True
            return {"ok": True}

        dispatcher = self.fx.make_dispatcher(executor=never_run)
        r_hdr = dispatcher.process_event_file(forged_hdr_rel, fetch=True, dry_run=False)
        r_uns = dispatcher.process_event_file(unsigned_rel, fetch=False, dry_run=False)
        r_key = dispatcher.process_event_file(wrong_signer_rel, fetch=False, dry_run=False)

        self.assertEqual(r_hdr.decision, "REJECTED_UNTRUSTED_SOURCE")
        self.assertIn("git_verify_commit_failed", r_hdr.reason)
        self.assertEqual(r_uns.decision, "REJECTED_UNTRUSTED_SOURCE")
        self.assertEqual(r_key.decision, "REJECTED_UNTRUSTED_SOURCE")
        self.assertIn("signer_not_in_trusted_list", r_key.reason)
        self.assertFalse(called)

    # 4. F02: CLI trả JSON lỗi, thiếu status, status != SUCCESS hoặc có error -> fail closed
    def test_f02_cli_response_validation_fail_closed(self) -> None:
        cases = [
            (1, '{"status":"SUCCESS","conversation_id":"c1","response":"ok"}', "cli_nonzero_exit"),
            (0, "", "cli_empty_stdout"),
            (0, "not-valid-json", "cli_invalid_json"),
            (0, '["array"]', "cli_json_not_object"),
            (0, '{"conversation_id":"c1","response":"ok"}', "cli_missing_status"),
            (0, '{"status":"FAILED","conversation_id":"c1","response":"err"}', "cli_status_not_success"),
            (0, '{"status":"SUCCESS","error":"boom","conversation_id":"c1","response":"ok"}', "cli_reported_error"),
            (0, '{"status":"SUCCESS","response":"ok"}', "cli_missing_conversation_id"),
            (0, '{"status":"SUCCESS","conversation_id":"c1"}', "cli_missing_response_field"),
        ]
        for rc, out, expected_prefix in cases:
            ok, _parsed, reason = validate_agy_headless_response(rc, out)
            self.assertFalse(ok, f"Case {expected_prefix} must fail closed")
            self.assertTrue(reason.startswith(expected_prefix), f"Got {reason}")

        ok, parsed, reason = validate_agy_headless_response(
            0,
            '{"conversation_id":"conv-123","status":"SUCCESS","response":"ORCH01_OK"}',
        )
        self.assertTrue(ok)
        self.assertEqual(reason, "ok")
        self.assertEqual(parsed["status"], "SUCCESS")

    # 5. F04: CLI báo thành công nhưng không tạo report / thiếu REVIEW_READY -> fail closed
    def test_f04_cli_succeeds_without_report_fails_closed(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(task_id="SP-07")
        self.fx.add_approval(task_id="SP-07", control_commit=ctrl_commit, instruction_sha256=instr_sha)
        event_rel = self.fx.add_event(
            event_id="evt-sp07-missing-report-001",
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )

        def worker_forgets_report(ctx: dict) -> dict:
            head_sha = self.fx.push_target_branch_commit(ctx["target_branch"], "code.txt", "partial\n")
            # Đẩy status REVIEW NHƯNG cố tình KHÔNG tạo .agents/reports/SP-07_REPORT.md
            self.fx.write_and_commit(
                {
                    ".agents/status/SP-07.json": json.dumps(
                        {
                            "schema_version": 1,
                            "task_id": "SP-07",
                            "status": "REVIEW",
                            "execution_id": ctx["execution_id"],
                            "target_branch": ctx["target_branch"],
                            "target_head_commit": head_sha,
                            "report_file": ".agents/reports/SP-07_REPORT.md",
                            "auto_merge": False,
                            "self_approved": False,
                        }
                    )
                },
                "chore: push status without report",
            )
            return {"ok": True, "summary": "SUCCESS"}

        dispatcher = self.fx.make_dispatcher(executor=worker_forgets_report)
        res = dispatcher.process_event_file(event_rel, fetch=True, dry_run=False)
        self.assertEqual(res.decision, "EXECUTION_VERIFICATION_FAILED")
        self.assertIn("remote_report_missing_or_empty", res.reason)

    # 6. F05: CHANGES_REQUESTED / TASK_REVISION_READY cho phép sửa revision mới và chặn revision cũ
    def test_f05_revision_workflow_and_block_old_revision(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(task_id="ORCH-01", target_branch="feat/orch01-rev")
        self.fx.add_approval(task_id="ORCH-01", control_commit=ctrl_commit, instruction_sha256=instr_sha)
        ev_r01 = self.fx.add_event(
            event_id="evt-orch01-r01-001",
            task_id="ORCH-01",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )

        dispatcher = self.fx.make_dispatcher(
            executor=lambda ctx: (self.fx.deliver_full_review_artifacts(ctx), {"ok": True})[1]
        )
        res_r01 = dispatcher.process_event_file(ev_r01, fetch=True, dry_run=False)
        self.assertEqual(res_r01.decision, "DISPATCHED_REVIEW_READY")
        head_r01 = res_r01.details["remote_verification"]["target_head_commit"]

        # Phát CHANGES_REQUESTED với revision_id=R02 và phê duyệt độc lập khớp chính xác
        self.fx.add_approval(
            task_id="ORCH-01",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
            revision_id="R02",
            base_review_commit=head_r01,
        )
        ev_r02 = self.fx.add_event(
            event_id="evt-orch01-changes-r02",
            task_id="ORCH-01",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
            event_type="CHANGES_REQUESTED",
            extra_fields={
                "revision_id": "R02",
                "base_review_commit": head_r01,
                "approval_file": ".agents/approvals/ORCH-01-R02.json",
            },
        )
        res_r02 = dispatcher.process_event_file(ev_r02, fetch=True, dry_run=False)
        self.assertEqual(res_r02.decision, "DISPATCHED_REVIEW_READY")
        head_r02 = res_r02.details["remote_verification"]["target_head_commit"]
        self.assertNotEqual(head_r02, head_r01)

        # Thử phát lại revision cũ R02 với event_id mới -> phải bị chặn SKIPPED_OLD_REVISION
        ev_old_rev = self.fx.add_event(
            event_id="evt-orch01-replay-old-r02",
            task_id="ORCH-01",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
            event_type="TASK_REVISION_READY",
            extra_fields={
                "revision_id": "R02",
                "base_review_commit": head_r02,
            },
        )
        res_old = dispatcher.process_event_file(ev_old_rev, fetch=True, dry_run=False)
        self.assertEqual(res_old.decision, "SKIPPED_OLD_REVISION")

    # 7. F06: Fail closed khi thiếu điều kiện cách ly hoặc mã dispatcher bẩn / sai commit
    def test_f06_isolation_and_clean_dispatcher_tree_fail_closed(self) -> None:
        ok_missing, r_missing = verify_runner_isolation({"PATH": "x"})
        self.assertFalse(ok_missing)
        self.assertIn("EW_ORCH_ISOLATED", r_missing)

        ok_prod, r_prod = verify_runner_isolation(
            {"EW_ORCH_ISOLATED": "1", "EW_PRODUCTION_ACCESS": "1"}
        )
        self.assertFalse(ok_prod)
        self.assertIn("EW_PRODUCTION_ACCESS", r_prod)

        ok_leak, r_leak = verify_runner_isolation(
            {"EW_ORCH_ISOLATED": "1", "EW_PRODUCTION_ACCESS": "0", "PROD_DB_URL": "pg://prod"}
        )
        self.assertFalse(ok_leak)
        self.assertIn("forbidden_env_vars_present", r_leak)

        ok_clean_env, _ = verify_runner_isolation(
            {"EW_ORCH_ISOLATED": "1", "EW_PRODUCTION_ACCESS": "0", "SAFE_VAR": "ok"}
        )
        self.assertTrue(ok_clean_env)

        # Kiểm tra worktree sạch vs bẩn
        self.fx.setup_valid_task(task_id="SP-07")
        head_sha = _git(self.fx.work, "rev-parse", "HEAD")
        ok_tree, _ = verify_clean_dispatcher_tree(self.fx.work, expected_commit=head_sha)
        self.assertTrue(ok_tree)

        ok_wrong_sha, r_sha = verify_clean_dispatcher_tree(self.fx.work, expected_commit="0" * 40)
        self.assertFalse(ok_wrong_sha)
        self.assertIn("dispatcher_commit_mismatch", r_sha)

        # Tạo thay đổi chưa commit -> fail closed!
        (self.fx.work / "unverified_edit.tmp").write_text("dirty", encoding="utf-8")
        ok_dirty, r_dirty = verify_clean_dispatcher_tree(self.fx.work)
        self.assertFalse(ok_dirty)
        self.assertEqual(r_dirty, "dispatcher_worktree_dirty")

    # 8. Cron 15 phút và Event Dispatcher dùng chung execution lock (loại trừ lẫn nhau)
    def test_cron_and_event_concurrent_shared_lock(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(task_id="SP-08", target_branch="feat/sp08-shared-lock")
        self.fx.add_approval(task_id="SP-08", control_commit=ctrl_commit, instruction_sha256=instr_sha)
        event_rel = self.fx.add_event(
            event_id="evt-sp08-shared-lock-001",
            task_id="SP-08",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )

        # Cron 15 phút chiếm khóa dùng chung qua CLI
        rc_acq = dispatcher_main(
            [
                "--state-dir",
                str(self.fx.state),
                "--lock-action",
                "acquire",
                "--lock-task-id",
                "SP-CRON",
                "--lock-execution-id",
                "exec-cron-live-001",
                "--lock-owner-kind",
                "cron_fallback",
            ]
        )
        self.assertEqual(rc_acq, 0)

        # Trong lúc cron giữ khóa, event dispatcher phải nhường (SKIPPED_LOCKED) và KHÔNG tiêu thụ event_id
        dispatcher = self.fx.make_dispatcher(
            executor=lambda ctx: (self.fx.deliver_full_review_artifacts(ctx), {"ok": True})[1]
        )
        res_locked = dispatcher.process_event_file(event_rel, fetch=True, dry_run=False)
        self.assertEqual(res_locked.decision, "SKIPPED_LOCKED")
        self.assertIn("cron_fallback", res_locked.reason)
        self.assertFalse(res_locked.recorded_in_ledger)

        # Cron nhả khóa -> event chạy được và trong lúc event chạy, cron khác thử chiếm khóa phải nhận mã 3
        rc_rel = dispatcher_main(
            [
                "--state-dir",
                str(self.fx.state),
                "--lock-action",
                "release",
                "--lock-execution-id",
                "exec-cron-live-001",
            ]
        )
        self.assertEqual(rc_rel, 0)

        cron_blocked_during_event: list[int] = []

        def worker_checking_cron_exclusion(ctx: dict) -> dict:
            cron_rc = dispatcher_main(
                [
                    "--state-dir",
                    str(self.fx.state),
                    "--lock-action",
                    "acquire",
                    "--lock-task-id",
                    "SP-CRON-2",
                    "--lock-execution-id",
                    "exec-cron-live-002",
                    "--lock-owner-kind",
                    "cron_fallback",
                ]
            )
            cron_blocked_during_event.append(cron_rc)
            self.fx.deliver_full_review_artifacts(ctx)
            return {"ok": True}

        dispatcher2 = self.fx.make_dispatcher(executor=worker_checking_cron_exclusion)
        res_ok = dispatcher2.process_event_file(event_rel, fetch=False, dry_run=False)
        self.assertEqual(res_ok.decision, "DISPATCHED_REVIEW_READY")
        self.assertEqual(cron_blocked_during_event, [3])

    # 9. Status trước queue: không chạy lại SP-06 ở REVIEW
    def test_status_before_queue_never_reruns_review_task(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(
            task_id="SP-06", target_branch="feat/sp06-om-real-execution"
        )
        self.fx.add_approval(task_id="SP-06", control_commit=ctrl_commit, instruction_sha256=instr_sha)
        self.fx.write_and_commit(
            {".agents/status/SP-06.json": json.dumps({"schema_version": 1, "task_id": "SP-06", "status": "REVIEW"})},
            "chore: SP-06 in REVIEW",
        )
        event_rel = self.fx.add_event(
            event_id="evt-sp06-replay-001",
            task_id="SP-06",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )
        dispatcher = self.fx.make_dispatcher(executor=lambda _c: {"ok": True})
        res = dispatcher.process_event_file(event_rel, fetch=True, dry_run=False)
        self.assertEqual(res.decision, "SKIPPED_STATUS_REVIEW")

    # 10. Chặn tiêm lệnh trong payload, sai SHA-256, thiếu/tự phê duyệt
    def test_forged_payload_command_injection_and_sha_and_approval_rejected(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(task_id="SP-07")
        injected_rel = self.fx.add_event(
            event_id="evt-cmd-inject-001",
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
            extra_fields={"command": "rm -rf /"},
        )
        bad_sha_rel = self.fx.add_event(
            event_id="evt-bad-sha-002",
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256="0" * 64,
        )
        no_approval_rel = self.fx.add_event(
            event_id="evt-no-approval-003",
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )
        dispatcher = self.fx.make_dispatcher(executor=lambda _c: {"ok": True})
        self.assertEqual(dispatcher.process_event_file(injected_rel, fetch=True).decision, "REJECTED_INVALID_EVENT")
        self.assertEqual(dispatcher.process_event_file(bad_sha_rel, fetch=False).decision, "REJECTED_SHA256_MISMATCH")
        self.assertEqual(dispatcher.process_event_file(no_approval_rel, fetch=False).decision, "REJECTED_MISSING_APPROVAL")

        self.fx.add_approval(
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
            approved_by="antigravity",
        )
        self_app_rel = self.fx.add_event(
            event_id="evt-self-approve-004",
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )
        res_self = dispatcher.process_event_file(self_app_rel, fetch=True)
        self.assertEqual(res_self.decision, "REJECTED_MISSING_APPROVAL")
        self.assertIn("non_independent_approver", res_self.reason)

    # 11. Mất kết nối mạng -> trì hoãn sạch, phục hồi khi có mạng lại
    def test_network_disconnect_defers_safely_and_recovers_on_reconnect(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(task_id="SP-09", target_branch="feat/sp09-net")
        self.fx.add_approval(task_id="SP-09", control_commit=ctrl_commit, instruction_sha256=instr_sha)
        event_rel = self.fx.add_event(
            event_id="evt-sp09-net-001",
            task_id="SP-09",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )
        original_origin = str(self.fx.origin)
        _git(self.fx.work, "remote", "set-url", "origin", str(self._tmpdir / "nonexistent_remote.git"))

        dispatcher = self.fx.make_dispatcher(
            executor=lambda ctx: (self.fx.deliver_full_review_artifacts(ctx), {"ok": True})[1]
        )
        offline_res = dispatcher.process_event_file(event_rel, fetch=True, dry_run=False)
        self.assertEqual(offline_res.decision, "DEFERRED_NETWORK_ERROR")
        self.assertFalse(offline_res.recorded_in_ledger)
        self.assertFalse((self.fx.state / "locks" / "orchestration.lock").exists())

        _git(self.fx.work, "remote", "set-url", "origin", original_origin)
        online_res = dispatcher.process_event_file(event_rel, fetch=True, dry_run=False)
        self.assertEqual(online_res.decision, "DISPATCHED_REVIEW_READY")

    # 12. Runner restart: phục hồi stale lock + bảo toàn EventLedger
    def test_runner_restart_recovers_stale_lock_and_preserves_dedup_ledger(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(task_id="SP-10", target_branch="feat/sp10-restart")
        self.fx.add_approval(task_id="SP-10", control_commit=ctrl_commit, instruction_sha256=instr_sha)
        ev1 = self.fx.add_event(
            event_id="evt-sp10-before-crash",
            task_id="SP-10",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )

        d1 = self.fx.make_dispatcher(
            executor=lambda ctx: (self.fx.deliver_full_review_artifacts(ctx), {"ok": True})[1]
        )
        self.assertEqual(d1.process_event_file(ev1, fetch=True).decision, "DISPATCHED_REVIEW_READY")

        # Mô phỏng runner crash để lại lock mồ côi
        lock_file = self.fx.state / "locks" / "orchestration.lock"
        lock_file.parent.mkdir(parents=True, exist_ok=True)
        expired_ts = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat().replace("+00:00", "Z")
        lock_file.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "owner_kind": "event_dispatcher",
                    "pid": 999999,
                    "hostname": socket.gethostname(),
                    "event_id": "evt-crashed-run",
                    "task_id": "SP-OLD",
                    "execution_id": "exec-crashed",
                    "acquired_at": expired_ts,
                    "heartbeat_at": expired_ts,
                    "lease_expires_at": expired_ts,
                }
            ),
            encoding="utf-8",
        )

        # Tạo task mới SP-10B cho sự kiện sau restart
        ctrl2, sha2 = self.fx.setup_valid_task(task_id="SP-10B", target_branch="feat/sp10b-after-restart")
        self.fx.add_approval(task_id="SP-10B", control_commit=ctrl2, instruction_sha256=sha2)
        ev2 = self.fx.add_event(
            event_id="evt-sp10b-after-restart",
            task_id="SP-10B",
            control_commit=ctrl2,
            instruction_sha256=sha2,
        )

        d2 = self.fx.make_dispatcher(
            executor=lambda ctx: (self.fx.deliver_full_review_artifacts(ctx), {"ok": True})[1]
        )
        self.assertEqual(d2.process_event_file(ev1, fetch=True).decision, "SKIPPED_DUPLICATE_EVENT")
        res_after = d2.process_event_file(ev2, fetch=False)
        self.assertEqual(res_after.decision, "DISPATCHED_REVIEW_READY")
        self.assertTrue(res_after.details.get("stale_lock_recovered"))
        self.assertEqual(len(list((self.fx.state / "logs" / "stale_locks").glob("stale_*.json"))), 1)
        self.assertFalse(lock_file.exists())

    # 13. Nhánh đích đã tồn tại, task khác đang chạy, policy không an toàn, CLI permissions & env
    def test_existing_branch_active_task_and_security_guards(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(task_id="SP-12", target_branch="feat/sp12-existing")
        self.fx.add_approval(task_id="SP-12", control_commit=ctrl_commit, instruction_sha256=instr_sha)
        ev12 = self.fx.add_event(
            event_id="evt-sp12-branch-exists",
            task_id="SP-12",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )
        self.fx.push_target_branch_commit("feat/sp12-existing")
        dispatcher = self.fx.make_dispatcher(executor=lambda _c: {"ok": True})
        self.assertEqual(dispatcher.process_event_file(ev12, fetch=True).decision, "BLOCKED_EXISTING_TARGET_BRANCH")

        # Chốt chặn cờ bỏ qua quyền CLI và sanitize_env
        prompt = build_static_worker_prompt(
            task_id="SP-11",
            control_commit=FAKE_BASE_COMMIT,
            instruction_file=".agents/tasks/SP-11.md",
            instruction_sha256="a" * 64,
            target_branch="feat/sp11-safe",
            base_commit=FAKE_BASE_COMMIT,
        )
        cmd = build_agy_command("agy.exe", prompt)
        self.assertNotIn("--dangerously-skip-permissions", cmd)
        with self.assertRaises(SecurityViolationError):
            build_agy_command("agy.exe", prompt, extra_flags=["--dangerously-skip-permissions"])

        cleaned = sanitize_env({"PROD_DB": "x", "OPENAI_API_KEY": "k", "SAFE": "1"})
        self.assertNotIn("PROD_DB", cleaned)
        self.assertNotIn("OPENAI_API_KEY", cleaned)
        self.assertEqual(cleaned["EW_ORCH_ISOLATED"], "1")
        self.assertEqual(cleaned["EW_PRODUCTION_ACCESS"], "0")

        ok_nested, reason_nested = validate_event_payload(
            {
                "event_id": "evt-nested-001",
                "event_type": "TASK_DISPATCH",
                "source": "gpt-chief-architect",
                "repository": ALLOWED_REPOSITORY,
                "control_branch": ALLOWED_CONTROL_BRANCH,
                "control_commit": FAKE_BASE_COMMIT,
                "task_id": "SP-07",
                "instruction_sha256": "b" * 64,
                "notes": {"shell": "whoami"},
            }
        )
        self.assertFalse(ok_nested)
        self.assertIn("forbidden_executable_key", reason_nested)

        ev_rr = build_review_ready_event(
            task_id="ORCH-01",
            execution_id="exec-orch01-r02",
            control_commit=FAKE_BASE_COMMIT,
            target_branch="feat/orch01-event-driven-orchestration",
            target_head_commit="1" * 40,
            instruction_sha256="c" * 64,
            status_file=".agents/status/ORCH-01.json",
            report_file=".agents/reports/ORCH-01_REPORT.md",
            revision_id="R02",
        )
        ok_rr, rr_kind = validate_event_payload(ev_rr)
        self.assertTrue(ok_rr)
        self.assertEqual(rr_kind, "outbound_event")
        self.assertEqual(ev_rr["revision_id"], "R02")


if __name__ == "__main__":
    unittest.main()
