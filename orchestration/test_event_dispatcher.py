"""Bộ kiểm thử toàn diện cho ORCH-01 Event-Driven Agent Orchestration.

Bao phủ đủ 5 nhóm kịch bản bắt buộc (Req 13) và các chốt chặn bảo mật (Req 5-12):
1. Event hợp lệ + phát sự kiện REVIEW_READY.
2. Event trùng (chống xử lý trùng bằng event_id và execution lock).
3. Event giả mạo (sai nguồn commit, thiếu gpgsig, sai SHA-256 raw blob, thiếu phê duyệt
   độc lập, tự phê duyệt, chèn trường lệnh vào payload, nhánh đích không thuộc feat/*,
   cờ CLI --dangerously-skip-permissions, rò rỉ biến môi trường production).
4. Đọc status trước queue (không chạy lại task REVIEW như SP-06, chỉ 1 task đồng thời).
5. Mất kết nối mạng (defer sạch, không làm bẩn ledger, phục hồi khi có mạng lại).
6. Runner restart (giữ bền vững event ledger, phục hồi stale lock khi PID cũ chết/hết hạn).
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
    LockHeldError,
    SecurityViolationError,
    build_agy_command,
    build_review_ready_event,
    build_static_worker_prompt,
    publish_review_ready,
    sanitize_env,
    validate_event_payload,
)


TRUSTED_AUTHOR = "96105590+longnh59@users.noreply.github.com"
TRUSTED_COMMITTER = "noreply@github.com"
UNTRUSTED_AUTHOR = "attacker@evil.example"
FAKE_BASE_COMMIT = "db5d7c971cfd50446756f05455f13776613ea208"
FAKE_TARGET_HEAD = "1111111111111111111111111111111111111111"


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


def _commit_with_optional_gpgsig(
    repo: Path,
    message: str,
    *,
    author_email: str = TRUSTED_AUTHOR,
    committer_email: str = TRUSTED_COMMITTER,
    include_gpgsig: bool = True,
) -> str:
    """Tạo commit object thật trong Git (có thể gắn header gpgsig để test xác minh nguồn)."""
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
    if include_gpgsig:
        lines.append("gpgsig -----BEGIN PGP SIGNATURE-----")
        lines.append(" ")
        lines.append(" iQIzBAABCAAdFiEEtestSignatureHeaderForUnitTestOnly")
        lines.append(" -----END PGP SIGNATURE-----")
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
    """Tạo bộ bare remote + control clone cách ly hoàn toàn cho mỗi test."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.origin = root / "origin.git"
        self.work = root / "control_repo"
        self.state = root / "runner_state"
        self.origin.mkdir(parents=True)
        self.work.mkdir(parents=True)
        self.state.mkdir(parents=True)

        _git(self.origin, "init", "--bare")
        _git(self.work, "init")
        _git(self.work, "checkout", "-b", ALLOWED_CONTROL_BRANCH)
        _git(self.work, "remote", "add", "origin", str(self.origin))
        _git(self.work, "config", "user.name", "longnh59")
        _git(self.work, "config", "user.email", TRUSTED_AUTHOR)

    def write_and_commit(
        self,
        files: dict[str, bytes | str],
        message: str,
        *,
        author_email: str = TRUSTED_AUTHOR,
        committer_email: str = TRUSTED_COMMITTER,
        include_gpgsig: bool = True,
        push: bool = True,
    ) -> str:
        for rel, content in files.items():
            abs_path = self.work / rel
            abs_path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                abs_path.write_bytes(content)
            else:
                abs_path.write_text(content, encoding="utf-8", newline="\n")
            _git(self.work, "add", rel)
        sha = _commit_with_optional_gpgsig(
            self.work,
            message,
            author_email=author_email,
            committer_email=committer_email,
            include_gpgsig=include_gpgsig,
        )
        if push:
            _git(self.work, "push", "origin", ALLOWED_CONTROL_BRANCH)
        return sha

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
        include_gpgsig: bool = True,
    ) -> str:
        approval_obj = {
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
        return self.write_and_commit(
            {f".agents/approvals/{task_id}.json": json.dumps(approval_obj, indent=2)},
            f"chore: approve {task_id}",
            author_email=author_email,
            include_gpgsig=include_gpgsig,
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
        include_gpgsig: bool = True,
    ) -> str:
        payload = {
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
            include_gpgsig=include_gpgsig,
        )
        return rel

    def make_dispatcher(self, executor=None) -> EventDispatcher:
        policy = {
            "trusted_source_anchor": {
                "allowed_author_emails": [TRUSTED_AUTHOR],
                "allowed_committer_emails": [TRUSTED_COMMITTER],
                "require_commit_signature_header": True,
            },
            "local_approvals": [],
        }
        return EventDispatcher(
            git_client=GitControlClient(self.work),
            state_dir=self.state,
            policy=policy,
            executor=executor,
        )


class TestEventDispatcher(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = Path(tempfile.mkdtemp(prefix="orch01_test_"))
        self.fx = OrchestrationFixture(self._tmpdir)

    def tearDown(self) -> None:
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    # 1. Event hợp lệ + phát sự kiện REVIEW_READY
    def test_valid_event_dispatches_and_emits_review_ready(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(task_id="SP-07")
        self.fx.add_approval(
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )
        event_rel = self.fx.add_event(
            event_id="evt-sp07-dispatch-001",
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )

        captured_contexts: list[dict] = []

        def fake_executor(ctx: dict) -> dict:
            captured_contexts.append(ctx)
            # Khi hoàn tất, cập nhật status REVIEW, report và phát sự kiện REVIEW_READY
            publish_review_ready(
                control_repo_dir=self.fx.work,
                task_id="SP-07",
                status_payload={
                    "schema_version": 1,
                    "task_id": "SP-07",
                    "status": "REVIEW",
                    "execution_id": ctx["execution_id"],
                    "target_branch": ctx["target_branch"],
                    "target_head_commit": FAKE_TARGET_HEAD,
                },
                report_markdown="# Báo cáo SP-07\n- Kiểm thử đạt.\n",
                target_branch=ctx["target_branch"],
                target_head_commit=FAKE_TARGET_HEAD,
                control_commit=ctrl_commit,
                instruction_sha256=instr_sha,
                execution_id=ctx["execution_id"],
                push=True,
            )
            return {"ok": True, "summary": "REVIEW_READY emitted"}

        dispatcher = self.fx.make_dispatcher(executor=fake_executor)
        outcome = dispatcher.process_event_file(event_rel, fetch=True, dry_run=False)

        self.assertEqual(outcome.decision, "DISPATCHED_REVIEW_READY")
        self.assertEqual(len(captured_contexts), 1)
        self.assertIn("Execute verified task SP-07", captured_contexts[0]["worker_prompt"])

        # Xác minh status REVIEW, report và sự kiện REVIEW_READY đã lên origin/control
        git_client = GitControlClient(self.fx.work)
        git_client.fetch_control(ALLOWED_CONTROL_BRANCH)
        head = git_client.rev_parse("origin/control/agent-orchestration")
        status_blob = json.loads(git_client.cat_file_blob(head, ".agents/status/SP-07.json").decode("utf-8"))
        self.assertEqual(status_blob["status"], "REVIEW")
        report_blob = git_client.cat_file_blob(head, ".agents/reports/SP-07_REPORT.md")
        self.assertIsNotNone(report_blob)

        events = git_client.list_tree_paths(head, ".agents/events")
        review_events = [p for p in events if "review-ready" in p]
        self.assertEqual(len(review_events), 1)
        ev_payload = json.loads(git_client.cat_file_blob(head, review_events[0]).decode("utf-8"))
        self.assertEqual(ev_payload["event_type"], "REVIEW_READY")
        self.assertFalse(ev_payload["auto_merge"])
        self.assertFalse(ev_payload["self_approved"])

        # Quét lại sự kiện REVIEW_READY phải bị bỏ qua (không tự kích hoạt vòng lặp)
        ignored = dispatcher.process_event_file(review_events[0], fetch=False, dry_run=False)
        self.assertEqual(ignored.decision, "IGNORED_OUTBOUND_EVENT")

    # 2. Event trùng theo event_id
    def test_duplicate_event_id_is_skipped(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(task_id="SP-07")
        self.fx.add_approval(task_id="SP-07", control_commit=ctrl_commit, instruction_sha256=instr_sha)
        event_rel = self.fx.add_event(
            event_id="evt-sp07-dup-001",
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )

        calls = 0

        def fake_executor(_ctx: dict) -> dict:
            nonlocal calls
            calls += 1
            return {"ok": True, "summary": "done"}

        dispatcher = self.fx.make_dispatcher(executor=fake_executor)
        first = dispatcher.process_event_file(event_rel, fetch=True, dry_run=False)
        second = dispatcher.process_event_file(event_rel, fetch=False, dry_run=False)

        self.assertEqual(first.decision, "DISPATCHED_REVIEW_READY")
        self.assertEqual(second.decision, "SKIPPED_DUPLICATE_EVENT")
        self.assertEqual(calls, 1)

    # 3. Event giả mạo & chốt chặn bảo mật (nguồn, chữ ký, SHA-256, phê duyệt, payload lệnh)
    def test_forged_untrusted_source_and_missing_gpgsig_rejected(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(task_id="SP-07")
        self.fx.add_approval(task_id="SP-07", control_commit=ctrl_commit, instruction_sha256=instr_sha)

        # 3a. Tác giả giả mạo
        forged_author_rel = self.fx.add_event(
            event_id="evt-forged-author-001",
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
            author_email=UNTRUSTED_AUTHOR,
            include_gpgsig=True,
        )
        # 3b. Thiếu chữ ký gpgsig
        unsigned_rel = self.fx.add_event(
            event_id="evt-unsigned-002",
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
            author_email=TRUSTED_AUTHOR,
            include_gpgsig=False,
        )

        called = False

        def never_run(_ctx: dict) -> dict:
            nonlocal called
            called = True
            return {"ok": True}

        dispatcher = self.fx.make_dispatcher(executor=never_run)
        r1 = dispatcher.process_event_file(forged_author_rel, fetch=True, dry_run=False)
        r2 = dispatcher.process_event_file(unsigned_rel, fetch=False, dry_run=False)

        self.assertEqual(r1.decision, "REJECTED_UNTRUSTED_SOURCE")
        self.assertEqual(r2.decision, "REJECTED_UNTRUSTED_SOURCE")
        self.assertFalse(called)

    def test_forged_payload_command_injection_and_sha_and_approval_rejected(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(task_id="SP-07")

        # 3c. Event chứa khóa thực thi lệnh (Req 6)
        injected_rel = self.fx.add_event(
            event_id="evt-cmd-inject-001",
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
            extra_fields={"command": "rm -rf /"},
        )
        # 3d. Sai SHA-256
        bad_sha_rel = self.fx.add_event(
            event_id="evt-bad-sha-002",
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256="0" * 64,
        )
        # 3e. Thiếu phê duyệt độc lập (chỉ có READY)
        no_approval_rel = self.fx.add_event(
            event_id="evt-no-approval-003",
            task_id="SP-07",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )

        dispatcher = self.fx.make_dispatcher(executor=lambda _c: {"ok": True})
        self.assertEqual(
            dispatcher.process_event_file(injected_rel, fetch=True).decision,
            "REJECTED_INVALID_EVENT",
        )
        self.assertEqual(
            dispatcher.process_event_file(bad_sha_rel, fetch=False).decision,
            "REJECTED_SHA256_MISMATCH",
        )
        self.assertEqual(
            dispatcher.process_event_file(no_approval_rel, fetch=False).decision,
            "REJECTED_MISSING_APPROVAL",
        )

        # 3f. Tự phê duyệt bởi chính agent -> phải từ chối!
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

    # 4. Đọc status trước queue & không chạy lại task REVIEW (bảo vệ SP-06)
    def test_status_before_queue_never_reruns_review_task(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(
            task_id="SP-06",
            target_branch="feat/sp06-om-real-execution",
        )
        self.fx.add_approval(task_id="SP-06", control_commit=ctrl_commit, instruction_sha256=instr_sha)
        # Ghi nhận status REVIEW giống trạng thái thực tế của SP-06 dù tasks.json vẫn ghi READY
        self.fx.write_and_commit(
            {
                ".agents/status/SP-06.json": json.dumps(
                    {"schema_version": 1, "task_id": "SP-06", "status": "REVIEW"},
                    indent=2,
                )
            },
            "chore: SP-06 in REVIEW",
        )
        event_rel = self.fx.add_event(
            event_id="evt-sp06-replay-001",
            task_id="SP-06",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )

        executed = False
        dispatcher = self.fx.make_dispatcher(executor=lambda _c: {"ok": True})
        res = dispatcher.process_event_file(event_rel, fetch=True, dry_run=False)
        self.assertEqual(res.decision, "SKIPPED_STATUS_REVIEW")
        self.assertFalse(executed)

    # 5. Khóa thực thi đồng thời — chỉ 1 task chạy tại một thời điểm (Req 7 & 8)
    def test_concurrent_execution_lock_allows_only_one_task(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(task_id="SP-08", target_branch="feat/sp08-lock")
        self.fx.add_approval(task_id="SP-08", control_commit=ctrl_commit, instruction_sha256=instr_sha)
        event_rel = self.fx.add_event(
            event_id="evt-sp08-lock-001",
            task_id="SP-08",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )

        lock_file = self.fx.state / "locks" / "orchestration.lock"
        holder_lock = ExecutionLock(lock_file)
        holder_lock.acquire(event_id="evt-active-000", task_id="SP-07", execution_id="exec-sp07-live")
        try:
            dispatcher = self.fx.make_dispatcher(executor=lambda _c: {"ok": True})
            res = dispatcher.process_event_file(event_rel, fetch=True, dry_run=False)
            self.assertEqual(res.decision, "SKIPPED_LOCKED")
            # Không ghi event vào ledger để sau khi lock nhả vẫn xử lý được
            self.assertFalse(res.recorded_in_ledger)
            self.assertIsNone(dispatcher.ledger.has_event("evt-sp08-lock-001"))
        finally:
            holder_lock.release()

        # Sau khi lock nhả, event hợp lệ chạy bình thường
        dispatcher2 = self.fx.make_dispatcher(executor=lambda _c: {"ok": True})
        res2 = dispatcher2.process_event_file(event_rel, fetch=False, dry_run=False)
        self.assertEqual(res2.decision, "DISPATCHED_REVIEW_READY")

    # 6. Mất kết nối mạng (Req 13)
    def test_network_disconnect_defers_safely_and_recovers_on_reconnect(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(task_id="SP-09", target_branch="feat/sp09-net")
        self.fx.add_approval(task_id="SP-09", control_commit=ctrl_commit, instruction_sha256=instr_sha)
        event_rel = self.fx.add_event(
            event_id="evt-sp09-net-001",
            task_id="SP-09",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )

        # Mô phỏng mất kết nối tới origin
        original_origin = str(self.fx.origin)
        _git(self.fx.work, "remote", "set-url", "origin", str(self._tmpdir / "nonexistent_remote.git"))

        dispatcher = self.fx.make_dispatcher(executor=lambda _c: {"ok": True})
        offline_res = dispatcher.process_event_file(event_rel, fetch=True, dry_run=False)
        self.assertEqual(offline_res.decision, "DEFERRED_NETWORK_ERROR")
        self.assertFalse(offline_res.recorded_in_ledger)
        self.assertFalse((self.fx.state / "locks" / "orchestration.lock").exists())

        # Khôi phục kết nối mạng -> xử lý lại thành công
        _git(self.fx.work, "remote", "set-url", "origin", original_origin)
        online_res = dispatcher.process_event_file(event_rel, fetch=True, dry_run=False)
        self.assertEqual(online_res.decision, "DISPATCHED_REVIEW_READY")

    # 7. Runner restart: phục hồi stale lock khi PID cũ chết + giữ nguyên event ledger (Req 13)
    def test_runner_restart_recovers_stale_lock_and_preserves_dedup_ledger(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(task_id="SP-10", target_branch="feat/sp10-restart")
        self.fx.add_approval(task_id="SP-10", control_commit=ctrl_commit, instruction_sha256=instr_sha)
        ev1 = self.fx.add_event(
            event_id="evt-sp10-before-crash",
            task_id="SP-10",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )

        # Phiên runner 1 xử lý ev1 xong
        d1 = self.fx.make_dispatcher(executor=lambda _c: {"ok": True})
        self.assertEqual(d1.process_event_file(ev1, fetch=True).decision, "DISPATCHED_REVIEW_READY")

        # Mô phỏng runner crash để lại lock mồ côi (PID đã chết và lease hết hạn)
        lock_file = self.fx.state / "locks" / "orchestration.lock"
        lock_file.parent.mkdir(parents=True, exist_ok=True)
        expired_ts = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat().replace("+00:00", "Z")
        lock_file.write_text(
            json.dumps(
                {
                    "schema_version": 1,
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

        # Có sự kiện mới đến trong lúc runner khởi động lại
        ev2 = self.fx.add_event(
            event_id="evt-sp10-after-restart",
            task_id="SP-10",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )

        # Phiên runner 2 khởi động mới hoàn toàn
        d2 = self.fx.make_dispatcher(executor=lambda _c: {"ok": True})
        # ev1 vẫn bị chống xử lý trùng nhờ ledger bền vững
        self.assertEqual(d2.process_event_file(ev1, fetch=True).decision, "SKIPPED_DUPLICATE_EVENT")
        # ev2 tự phục hồi stale lock (lưu archive) và chạy thành công
        res_after = d2.process_event_file(ev2, fetch=False)
        self.assertEqual(res_after.decision, "DISPATCHED_REVIEW_READY")
        self.assertTrue(res_after.details.get("stale_lock_recovered"))
        stale_archives = list((self.fx.state / "logs" / "stale_locks").glob("stale_*.json"))
        self.assertEqual(len(stale_archives), 1)
        self.assertFalse(lock_file.exists())

    # 8. Chốt chặn CLI permissions & lọc biến môi trường production (Req 12)
    def test_cli_permissions_never_bypassed_and_env_scrubbed(self) -> None:
        prompt = build_static_worker_prompt(
            task_id="SP-11",
            control_commit=FAKE_BASE_COMMIT,
            instruction_file=".agents/tasks/SP-11.md",
            instruction_sha256="a" * 64,
            target_branch="feat/sp11-safe",
            base_commit=FAKE_BASE_COMMIT,
        )
        cmd = build_agy_command("agy.exe", prompt)
        self.assertEqual(cmd[0:2], ["agy.exe", "-p"])
        self.assertNotIn("--dangerously-skip-permissions", cmd)

        with self.assertRaises(SecurityViolationError):
            build_agy_command("agy.exe", prompt, extra_flags=["--dangerously-skip-permissions"])

        dirty_env = {
            "PATH": "C:\\Windows\\System32",
            "PROD_DB_URL": "postgres://prod",
            "DATABASE_URL": "postgres://secret",
            "OPENAI_API_KEY": "sk-test",
            "MY_CUSTOM_SECRET": "topsecret",
            "SAFE_VAR": "keep-me",
        }
        cleaned = sanitize_env(dirty_env)
        self.assertNotIn("PROD_DB_URL", cleaned)
        self.assertNotIn("DATABASE_URL", cleaned)
        self.assertNotIn("OPENAI_API_KEY", cleaned)
        self.assertNotIn("MY_CUSTOM_SECRET", cleaned)
        self.assertEqual(cleaned["SAFE_VAR"], "keep-me")
        self.assertEqual(cleaned["EW_ORCH_ISOLATED"], "1")
        self.assertEqual(cleaned["EW_PRODUCTION_ACCESS"], "0")

    def test_validate_event_payload_blocks_nested_executable_keys(self) -> None:
        ok, reason = validate_event_payload(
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
        self.assertFalse(ok)
        self.assertIn("forbidden_executable_key", reason)

    def test_review_ready_event_format(self) -> None:
        ev = build_review_ready_event(
            task_id="ORCH-01",
            execution_id="exec-orch01-20261223",
            control_commit=FAKE_BASE_COMMIT,
            target_branch="feat/orch01-event-driven-orchestration",
            target_head_commit=FAKE_TARGET_HEAD,
            instruction_sha256="c" * 64,
            status_file=".agents/status/ORCH-01.json",
            report_file=".agents/reports/ORCH-01_REPORT.md",
        )
        self.assertEqual(ev["event_type"], "REVIEW_READY")
        self.assertEqual(ev["status"], "REVIEW")
        self.assertFalse(ev["auto_merge"])
        self.assertFalse(ev["self_approved"])
        ok, reason = validate_event_payload(ev)
        self.assertTrue(ok)
        self.assertEqual(reason, "outbound_event")

    def test_existing_remote_target_branch_blocks_dispatch(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(
            task_id="SP-12", target_branch="feat/sp12-existing"
        )
        self.fx.add_approval(
            task_id="SP-12", control_commit=ctrl_commit, instruction_sha256=instr_sha
        )
        event_rel = self.fx.add_event(
            event_id="evt-sp12-branch-exists",
            task_id="SP-12",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )
        # Tạo sẵn nhánh đích trên bare remote origin
        _git(self.fx.work, "push", "origin", f"HEAD:refs/heads/feat/sp12-existing")

        dispatcher = self.fx.make_dispatcher(executor=lambda _c: {"ok": True})
        res = dispatcher.process_event_file(event_rel, fetch=True, dry_run=False)
        self.assertEqual(res.decision, "BLOCKED_EXISTING_TARGET_BRANCH")

    def test_active_remote_status_defers_second_concurrent_task(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(
            task_id="SP-13", target_branch="feat/sp13-second"
        )
        self.fx.add_approval(
            task_id="SP-13", control_commit=ctrl_commit, instruction_sha256=instr_sha
        )
        self.fx.write_and_commit(
            {
                ".agents/status/SP-99.json": json.dumps(
                    {"schema_version": 1, "task_id": "SP-99", "status": "RUNNING"},
                    indent=2,
                )
            },
            "chore: SP-99 running",
        )
        event_rel = self.fx.add_event(
            event_id="evt-sp13-concurrent",
            task_id="SP-13",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )

        dispatcher = self.fx.make_dispatcher(executor=lambda _c: {"ok": True})
        res = dispatcher.process_event_file(event_rel, fetch=True, dry_run=False)
        self.assertEqual(res.decision, "DEFERRED_ANOTHER_TASK_ACTIVE")
        self.assertFalse(res.recorded_in_ledger)

    def test_unsafe_queue_policies_rejected(self) -> None:
        ctrl_commit, instr_sha = self.fx.setup_valid_task(
            task_id="SP-14",
            target_branch="main",
            extra_task_overrides={"auto_merge": True, "production_access": True},
        )
        self.fx.add_approval(
            task_id="SP-14", control_commit=ctrl_commit, instruction_sha256=instr_sha
        )
        event_rel = self.fx.add_event(
            event_id="evt-sp14-unsafe",
            task_id="SP-14",
            control_commit=ctrl_commit,
            instruction_sha256=instr_sha,
        )
        dispatcher = self.fx.make_dispatcher(executor=lambda _c: {"ok": True})
        res = dispatcher.process_event_file(event_rel, fetch=True, dry_run=False)
        self.assertEqual(res.decision, "REJECTED_UNSAFE_TASK_POLICY")


if __name__ == "__main__":
    unittest.main()
