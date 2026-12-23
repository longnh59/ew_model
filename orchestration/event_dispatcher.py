"""Event-Driven Agent Orchestration Dispatcher cho longnh59/ew_model (ORCH-01 / R02).

Thiết kế theo nguyên tắc fail-closed (đã khắc phục F01..F06):
- F01: Xác minh chữ ký Git mật mã thực tế bằng `git verify-commit` và đối chiếu
  danh tính/fingerprint người ký với trusted signer (không chỉ kiểm tra header `gpgsig`).
- F02: Phản hồi CLI `agy -p` bắt buộc có `exit=0`, JSON hợp lệ và `status == "SUCCESS"`
  tường minh; thiếu trường hoặc sai định dạng đều fail closed.
- F03: Chế độ `dry-run` tuyệt đối không tiêu thụ `event_id` thật; tách riêng
  `AuditLog` (append-only JSONL) và `EventLedger` (sổ tiêu thụ `event_id` thật).
- F04: Trước khi kết luận `REVIEW_READY`, bắt buộc `git fetch` remote và xác minh
  đủ `status`, `report`, `target_head_commit` trên nhánh đích remote, `execution_id`
  và sự kiện `REVIEW_READY` tương ứng.
- F05: Hỗ trợ `CHANGES_REQUESTED` và `TASK_REVISION_READY` cho phép sửa task đang
  `REVIEW` theo `revision_id` mới đã được phê duyệt độc lập, không chạy lại revision cũ.
- F06: Fail closed khi thiếu điều kiện cách ly runner hoặc mã dispatcher đang nằm
  trong worktree bẩn / không khớp commit đã xác minh.
- Dùng chung `ExecutionLock` giữa event dispatcher và cron 15 phút fallback.
"""

from __future__ import annotations

import argparse
import ctypes
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
from typing import Any, Callable


SCHEMA_VERSION = 1
ALLOWED_REPOSITORY = "longnh59/ew_model"
ALLOWED_CONTROL_BRANCH = "control/agent-orchestration"
ALLOWED_ASSIGNEE = "antigravity"
REQUIRED_STOP_AT = "REVIEW"

# Phân tách sự kiện khởi chạy ban đầu và sự kiện chỉnh sửa revision (F05)
INITIAL_EVENT_TYPES = frozenset({"TASK_DISPATCH", "TASK_READY", "APPROVAL_GRANTED"})
REVISION_EVENT_TYPES = frozenset({"CHANGES_REQUESTED", "TASK_REVISION_READY"})
INBOUND_EVENT_TYPES = INITIAL_EVENT_TYPES | REVISION_EVENT_TYPES
OUTBOUND_EVENT_TYPES = frozenset({"REVIEW_READY"})

# Các trạng thái không cho phép khởi chạy ban đầu (status-before-queue)
NON_RUNNABLE_STATUSES = frozenset(
    {"CLAIMED", "RUNNING", "TESTING", "REVIEW", "BLOCKED", "DONE", "APPROVED", "CHANGES_REQUESTED"}
)
# Các trạng thái cho phép nhận revision mới đã phê duyệt độc lập (F05)
REVISION_ELIGIBLE_STATUSES = frozenset({"REVIEW", "CHANGES_REQUESTED"})
ACTIVE_STATUSES = frozenset({"CLAIMED", "RUNNING", "TESTING"})

# Regex chặt chống path traversal và shell injection
EVENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,95}$")
TASK_ID_RE = re.compile(r"^[A-Z][A-Z0-9_-]{1,63}$")
REVISION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
COMMIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
TARGET_BRANCH_RE = re.compile(r"^feat/[a-z0-9][a-z0-9._/-]{1,95}$")
INSTRUCTION_FILE_RE = re.compile(r"^\.agents/tasks/[A-Za-z0-9._-]+\.md$")

# Các trường cấm xuất hiện trong event/approval payload (Req 6)
FORBIDDEN_PAYLOAD_KEYS = frozenset(
    {
        "command",
        "commands",
        "cmd",
        "shell",
        "script",
        "exec",
        "eval",
        "args",
        "argv",
        "cli_flags",
        "prompt",
        "prompt_override",
        "system_prompt",
        "env",
        "cwd",
        "powershell",
        "bash",
        "sh",
        "run",
    }
)

# Các khóa hợp lệ cho event payload (allowlist nghiêm ngặt)
ALLOWED_EVENT_KEYS = frozenset(
    {
        "schema_version",
        "event_id",
        "event_type",
        "source",
        "issuer",
        "repository",
        "control_branch",
        "control_commit",
        "task_id",
        "instruction_file",
        "instruction_sha256",
        "approval_file",
        "emitted_at",
        "correlation_id",
        "notes",
        # F05: Các trường revision hợp lệ cho CHANGES_REQUESTED / TASK_REVISION_READY
        "revision_id",
        "base_review_commit",
        # Các trường bổ sung của REVIEW_READY outbound
        "execution_id",
        "status",
        "target_branch",
        "target_head_commit",
        "status_file",
        "report_file",
        "auto_merge",
        "self_approved",
    }
)

ALLOWED_EVENT_SOURCES = frozenset(
    {"gpt-chief-architect", "repository-owner", "github-control-plane"}
)

FORBIDDEN_APPROVERS = frozenset(
    {
        "",
        "antigravity",
        "antigravity-worker",
        "antigravity-event-dispatcher",
        "agent",
        "worker",
        "dispatcher",
        "bot",
        "github-actions",
        "github-actions[bot]",
        "self",
    }
)

FORBIDDEN_CLI_FLAGS = frozenset(
    {
        "--dangerously-skip-permissions",
        "--skip-permissions",
        "--no-permissions",
        "--allow-all-tools",
        "--yolo",
    }
)

SCRUBBED_ENV_PREFIXES = (
    "PROD_",
    "PRODUCTION_",
    "DATABASE_URL",
    "PGPASSWORD",
    "PGHOST",
    "PGUSER",
    "PGDATABASE",
    "SMTP_",
    "WEBHOOK_",
    "KAFKA_",
    "AWS_",
    "AZURE_",
    "GCP_",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "OPENAI_",
    "ANTHROPIC_",
    "LLM_",
    "OM_JWT",
    "OPENMETADATA_",
    "RUNNER_TOKEN",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "GH_RUNNER_REG_TOKEN",
)

# Khóa ký web-flow chính thức của GitHub (https://github.com/web-flow.gpg)
GITHUB_WEBFLOW_GPG_KEY_ID = "B5690EEEBB952194"
GITHUB_WEBFLOW_GPG_FINGERPRINT = "968479A1AFF927E37D1A566BB5690EEEBB952194"

DEFAULT_TRUSTED_SOURCE_ANCHOR = {
    "allowed_author_emails": [
        "96105590+longnh59@users.noreply.github.com",
        "longnh59@users.noreply.github.com",
    ],
    "allowed_committer_emails": [
        "noreply@github.com",
        "96105590+longnh59@users.noreply.github.com",
    ],
    "require_verified_signature": True,
    "signature_format": "gpg",
    "trusted_signers": [
        GITHUB_WEBFLOW_GPG_FINGERPRINT,
        GITHUB_WEBFLOW_GPG_KEY_ID,
        "noreply@github.com",
    ],
    "gnupghome": "",
    "ssh_allowed_signers_file": "",
}


class OrchestrationError(Exception):
    """Lỗi nền cho bộ điều phối sự kiện."""


class SecurityViolationError(OrchestrationError):
    """Vi phạm chính sách bảo mật (cờ CLI cấm, payload độc hại, cách ly/chữ ký sai)."""


class NetworkUnavailableError(OrchestrationError):
    """Mất kết nối hoặc lỗi mạng khi đồng bộ Git với origin."""


class LockHeldError(OrchestrationError):
    """Không thể chiếm khóa vì đang có tác vụ khác (event hoặc cron) chạy đồng thời."""


@dataclass(frozen=True)
class CommitMetadata:
    """Thông tin tác giả và người commit rút trích từ raw Git commit object."""

    sha: str
    author_email: str
    committer_email: str


@dataclass(frozen=True)
class CommitSignatureResult:
    """Kết quả xác minh chữ ký mật mã thực tế từ `git verify-commit` (F01)."""

    valid: bool
    status_code: str
    signer: str
    key_id: str
    fingerprint: str
    reason: str


@dataclass
class DispatchOutcome:
    """Kết quả xử lý một sự kiện điều phối."""

    event_id: str
    task_id: str
    decision: str
    reason: str
    control_commit: str = ""
    execution_id: str = ""
    dry_run: bool = False
    recorded_in_ledger: bool = False
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "task_id": self.task_id,
            "decision": self.decision,
            "reason": self.reason,
            "control_commit": self.control_commit,
            "execution_id": self.execution_id,
            "dry_run": self.dry_run,
            "recorded_in_ledger": self.recorded_in_ledger,
            "details": self.details,
        }


def utc_now_iso() -> str:
    """Trả về dấu thời gian UTC chuẩn RFC 3339."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso_timestamp(value: str) -> datetime | None:
    """Phân tích chuỗi thời gian ISO-8601 có múi giờ."""
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _is_forbidden_env_key(key: str) -> bool:
    upper = key.upper()
    if any(upper.startswith(prefix) for prefix in SCRUBBED_ENV_PREFIXES):
        return True
    if upper.endswith("_SECRET") or upper.endswith("_PASSWORD") or upper.endswith("_API_KEY"):
        return True
    return False


def sanitize_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Lọc bỏ biến môi trường production/secret để bảo vệ vùng cách ly (Req 12)."""
    source = dict(os.environ if base_env is None else base_env)
    clean: dict[str, str] = {}
    for key, val in source.items():
        if _is_forbidden_env_key(key):
            continue
        clean[key] = val
    clean["EW_ORCH_ISOLATED"] = "1"
    clean["EW_PRODUCTION_ACCESS"] = "0"
    return clean


def _is_privileged_user() -> bool:
    """Kiểm tra tiến trình có đang chạy bằng quyền quản trị/root hay không (F06)."""
    if os.name == "nt":
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except (AttributeError, OSError):
            return False
    return hasattr(os, "geteuid") and os.geteuid() == 0


def verify_runner_isolation(env: dict[str, str] | None = None) -> tuple[bool, str]:
    """Fail closed khi runner thiếu điều kiện cách ly môi trường (F06)."""
    source = dict(os.environ if env is None else env)
    if source.get("EW_ORCH_ISOLATED") != "1":
        return False, "missing_isolation_flag:EW_ORCH_ISOLATED!=1"
    if source.get("EW_PRODUCTION_ACCESS") != "0":
        return False, "unsafe_production_flag:EW_PRODUCTION_ACCESS!=0"
    if _is_privileged_user():
        return False, "privileged_user_forbidden"

    leaked = sorted(k for k in source if _is_forbidden_env_key(k))
    if leaked:
        return False, f"forbidden_env_vars_present:{','.join(leaked)}"
    return True, "ok"


def verify_clean_dispatcher_tree(
    dispatcher_root: Path,
    expected_commit: str = "",
) -> tuple[bool, str]:
    """Fail closed nếu mã dispatcher nằm trong worktree có thay đổi chưa xác minh (F06)."""
    root = dispatcher_root.resolve()
    if not root.is_dir():
        return False, f"dispatcher_root_missing:{root}"

    proc = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain", "--untracked-files=all"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
        shell=False,
    )
    if proc.returncode != 0:
        return False, f"dispatcher_not_git_repo:{proc.stderr.strip()}"
    if proc.stdout.strip():
        return False, "dispatcher_worktree_dirty"

    head_proc = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--verify", "HEAD"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
        shell=False,
    )
    if head_proc.returncode != 0:
        return False, f"dispatcher_head_unreadable:{head_proc.stderr.strip()}"
    actual_head = head_proc.stdout.strip()
    if expected_commit:
        if not COMMIT_SHA_RE.match(expected_commit):
            return False, f"invalid_expected_dispatcher_commit:{expected_commit}"
        if actual_head != expected_commit:
            return False, f"dispatcher_commit_mismatch:actual={actual_head},expected={expected_commit}"
    return True, f"clean_dispatcher_commit:{actual_head}"


def _is_pid_alive(pid: int) -> bool:
    """Kiểm tra tiến trình PID có còn sống trên máy hiện tại hay không."""
    if pid <= 0:
        return False
    if os.name == "nt":
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == 259
            return False
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """Ghi JSON nguyên tử qua tệp tạm rồi os.replace để tránh hỏng khi runner tắt đột ngột."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    data = json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp_path, path)


class ExecutionLock:
    """Khóa thực thi toàn cục dùng chung giữa event dispatcher và cron 15 phút (Req 7, 8, II)."""

    def __init__(
        self,
        lock_file: Path,
        stale_archive_dir: Path | None = None,
        lease_seconds: int = 7200,
    ) -> None:
        self.lock_file = lock_file
        self.stale_archive_dir = stale_archive_dir or (lock_file.parent / "stale_locks")
        self.lease_seconds = max(60, int(lease_seconds))
        self._acquired = False
        self.recovered_stale_lock: dict[str, Any] | None = None

    def read_existing(self) -> dict[str, Any] | None:
        try:
            raw = self.lock_file.read_text(encoding="utf-8")
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {"raw": raw}
        except (OSError, json.JSONDecodeError):
            return None

    def _is_stale(self, info: dict[str, Any] | None) -> tuple[bool, str]:
        if info is None:
            return False, "unreadable_lock"
        now = datetime.now(timezone.utc)
        expires = parse_iso_timestamp(str(info.get("lease_expires_at", "")))
        if expires is not None and now >= expires:
            return True, "lease_expired"

        lock_host = str(info.get("hostname", ""))
        lock_pid = info.get("pid")
        if lock_host == socket.gethostname() and isinstance(lock_pid, int):
            if not _is_pid_alive(lock_pid):
                return True, f"dead_pid:{lock_pid}"
        return False, "active_lock"

    def _archive_stale(self, info: dict[str, Any] | None, reason: str) -> None:
        self.stale_archive_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        archive_path = self.stale_archive_dir / f"stale_{stamp}_{os.getpid()}.json"
        record = {
            "recovered_at": utc_now_iso(),
            "reason": reason,
            "previous_lock": info,
        }
        _atomic_write_json(archive_path, record)
        self.recovered_stale_lock = record

    def acquire(
        self,
        event_id: str,
        task_id: str,
        execution_id: str,
        owner_kind: str = "event_dispatcher",
    ) -> dict[str, Any]:
        """Chiếm khóa độc quyền bằng cờ O_CREAT | O_EXCL."""
        self.lock_file.parent.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        payload = {
            "schema_version": SCHEMA_VERSION,
            "owner_kind": owner_kind,
            "pid": os.getpid(),
            "hostname": socket.gethostname(),
            "event_id": event_id,
            "task_id": task_id,
            "execution_id": execution_id,
            "acquired_at": now.isoformat().replace("+00:00", "Z"),
            "heartbeat_at": now.isoformat().replace("+00:00", "Z"),
            "lease_expires_at": (now + timedelta(seconds=self.lease_seconds))
            .isoformat()
            .replace("+00:00", "Z"),
        }

        for attempt in range(2):
            try:
                fd = os.open(
                    str(self.lock_file),
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                    0o600,
                )
            except FileExistsError:
                existing = self.read_existing()
                stale, reason = self._is_stale(existing)
                if stale and attempt == 0:
                    self._archive_stale(existing, reason)
                    try:
                        self.lock_file.unlink()
                    except FileNotFoundError:
                        pass
                    continue
                holder = existing.get("execution_id") if isinstance(existing, dict) else "unknown"
                holder_kind = existing.get("owner_kind") if isinstance(existing, dict) else "unknown"
                raise LockHeldError(
                    f"Execution lock đang bị giữ bởi {holder_kind}:{holder} ({reason})"
                )

            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
                    fh.flush()
                    os.fsync(fh.fileno())
            except Exception:
                try:
                    self.lock_file.unlink()
                except OSError:
                    pass
                raise
            self._acquired = True
            return payload

        raise LockHeldError("Không thể chiếm execution lock sau khi phục hồi stale lock")

    def release(self, *, execution_id: str | None = None) -> bool:
        """Giải phóng khóa nếu tiến trình hiện tại (hoặc đúng execution_id) là chủ sở hữu."""
        existing = self.read_existing()
        if existing is None:
            self._acquired = False
            return False
        matches_pid = existing.get("pid") == os.getpid()
        matches_exec = execution_id is not None and existing.get("execution_id") == execution_id
        if self._acquired or matches_pid or matches_exec:
            self.lock_file.unlink(missing_ok=True)
            self._acquired = False
            return True
        return False


class AuditLog:
    """Nhật ký kiểm toán append-only (JSONL) tách biệt hoàn toàn với processed ledger (F03)."""

    def __init__(self, audit_file: Path) -> None:
        self.audit_file = audit_file

    def append(self, outcome: DispatchOutcome) -> None:
        self.audit_file.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "timestamp": utc_now_iso(),
            **outcome.to_dict(),
        }
        line = json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n"
        with open(self.audit_file, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())

    def read_entries(self) -> list[dict[str, Any]]:
        if not self.audit_file.is_file():
            return []
        entries: list[dict[str, Any]] = []
        for raw in self.audit_file.read_text(encoding="utf-8").splitlines():
            if raw.strip():
                entries.append(json.loads(raw))
        return entries


class EventLedger:
    """Sổ chống xử lý trùng theo event_id CHỈ ghi sự kiện thật (không ghi dry-run, F03)."""

    def __init__(self, ledger_file: Path) -> None:
        self.ledger_file = ledger_file

    def load(self) -> dict[str, Any]:
        if not self.ledger_file.is_file():
            return {"schema_version": SCHEMA_VERSION, "events": {}}
        try:
            data = json.loads(self.ledger_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise OrchestrationError(f"Không thể đọc event ledger {self.ledger_file}: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("events"), dict):
            raise OrchestrationError(f"Event ledger sai cấu trúc: {self.ledger_file}")
        return data

    def has_event(self, event_id: str) -> dict[str, Any] | None:
        data = self.load()
        entry = data["events"].get(event_id)
        return entry if isinstance(entry, dict) else None

    def record(self, outcome: DispatchOutcome) -> None:
        if outcome.dry_run:
            raise SecurityViolationError("F03: dry-run tuyệt đối không được ghi vào EventLedger")
        data = self.load()
        data["events"][outcome.event_id] = {
            "task_id": outcome.task_id,
            "decision": outcome.decision,
            "reason": outcome.reason,
            "control_commit": outcome.control_commit,
            "execution_id": outcome.execution_id,
            "processed_at": utc_now_iso(),
        }
        _atomic_write_json(self.ledger_file, data)
        outcome.recorded_in_ledger = True


class GitControlClient:
    """Giao tiếp Git an toàn, chỉ đọc từ blob, xác minh chữ ký thực tế và cấm force/main push."""

    def __init__(self, repo_dir: Path, remote_name: str = "origin", timeout_seconds: int = 30) -> None:
        self.repo_dir = repo_dir.resolve()
        self.remote_name = remote_name
        self.timeout_seconds = timeout_seconds

    def _run(
        self,
        args: list[str],
        *,
        text: bool = True,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[Any]:
        cmd = ["git", "-C", str(self.repo_dir), *args]
        run_env = dict(os.environ)
        if extra_env:
            run_env.update(extra_env)
        try:
            return subprocess.run(
                cmd,
                env=run_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=text,
                timeout=self.timeout_seconds,
                check=False,
                shell=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise NetworkUnavailableError(f"Git timeout cho lệnh {args[0]}: {exc}") from exc
        except OSError as exc:
            raise OrchestrationError(f"Không thể gọi git CLI: {exc}") from exc

    def fetch_control(self, control_branch: str = ALLOWED_CONTROL_BRANCH) -> None:
        proc = self._run(["fetch", self.remote_name, control_branch])
        if proc.returncode != 0:
            raise NetworkUnavailableError(
                f"git fetch {self.remote_name} {control_branch} thất bại: {proc.stderr.strip()}"
            )

    def rev_parse(self, ref: str) -> str:
        proc = self._run(["rev-parse", "--verify", ref])
        if proc.returncode != 0:
            raise OrchestrationError(f"Không tìm thấy ref {ref}: {proc.stderr.strip()}")
        sha = proc.stdout.strip()
        if not COMMIT_SHA_RE.match(sha):
            raise OrchestrationError(f"Commit SHA không hợp lệ cho {ref}: {sha}")
        return sha

    def remote_url(self) -> str:
        proc = self._run(["remote", "get-url", self.remote_name])
        if proc.returncode != 0:
            raise OrchestrationError(f"Không đọc được remote {self.remote_name}: {proc.stderr.strip()}")
        return proc.stdout.strip()

    def remote_branch_head(self, branch_name: str) -> str | None:
        """Trả về 40-hex commit SHA của nhánh trên remote, hoặc None nếu nhánh chưa tồn tại."""
        proc = self._run(["ls-remote", "--heads", self.remote_name, branch_name])
        if proc.returncode != 0:
            raise NetworkUnavailableError(
                f"git ls-remote thất bại cho {branch_name}: {proc.stderr.strip()}"
            )
        for line in proc.stdout.splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and parts[1] == f"refs/heads/{branch_name}":
                if COMMIT_SHA_RE.match(parts[0]):
                    return parts[0]
        return None

    def remote_branch_exists(self, branch_name: str) -> bool:
        return self.remote_branch_head(branch_name) is not None

    def cat_file_blob(self, rev: str, rel_path: str) -> bytes | None:
        """Đọc raw bytes của blob trực tiếp từ object database (không chuyển đổi CRLF)."""
        if rel_path.startswith("/") or ".." in rel_path.split("/"):
            raise SecurityViolationError(f"Đường dẫn blob không an toàn: {rel_path}")
        proc = self._run(["cat-file", "blob", f"{rev}:{rel_path}"], text=False)
        if proc.returncode != 0:
            return None
        return proc.stdout

    def list_tree_paths(self, rev: str, dir_path: str) -> list[str]:
        """Liệt kê tất cả tệp trong thư mục của một commit mà không phụ thuộc working tree."""
        proc = self._run(["ls-tree", "-r", "--name-only", rev, "--", dir_path])
        if proc.returncode != 0:
            return []
        return sorted(line.strip() for line in proc.stdout.splitlines() if line.strip())

    def commit_metadata(self, rev: str) -> CommitMetadata:
        """Phân tích author và committer trực tiếp từ raw Git commit object."""
        sha = self.rev_parse(rev)
        proc = self._run(["cat-file", "-p", sha])
        if proc.returncode != 0:
            raise OrchestrationError(f"Không đọc được commit object {sha}: {proc.stderr.strip()}")
        author_email = ""
        committer_email = ""
        for line in proc.stdout.splitlines():
            if line == "":
                break
            if line.startswith("author "):
                m = re.search(r"<([^>]+)>", line)
                if m:
                    author_email = m.group(1).strip().lower()
            elif line.startswith("committer "):
                m = re.search(r"<([^>]+)>", line)
                if m:
                    committer_email = m.group(1).strip().lower()
        return CommitMetadata(
            sha=sha,
            author_email=author_email,
            committer_email=committer_email,
        )

    def verify_commit_signature(
        self,
        rev: str,
        *,
        signature_format: str = "gpg",
        gnupghome: str = "",
        ssh_allowed_signers_file: str = "",
    ) -> CommitSignatureResult:
        """Xác minh chữ ký mật mã thực tế bằng `git verify-commit` (F01).

        Tuyệt đối không chấp nhận commit chỉ dựa vào sự tồn tại của header `gpgsig`.
        """
        sha = self.rev_parse(rev)
        git_cfg: list[str] = []
        extra_env: dict[str, str] = {}

        if signature_format == "ssh":
            if not ssh_allowed_signers_file or not Path(ssh_allowed_signers_file).is_file():
                return CommitSignatureResult(
                    valid=False,
                    status_code="E",
                    signer="",
                    key_id="",
                    fingerprint="",
                    reason="missing_ssh_allowed_signers_file",
                )
            git_cfg.extend(
                [
                    "-c",
                    "gpg.format=ssh",
                    "-c",
                    f"gpg.ssh.allowedSignersFile={Path(ssh_allowed_signers_file).resolve()}",
                ]
            )
        elif signature_format == "gpg":
            if gnupghome:
                resolved_gpg = Path(gnupghome).resolve()
                # Git for Windows dung MSYS2 gpg.exe yeu cau duong dan POSIX (/c/...)
                if os.name == "nt" and resolved_gpg.drive:
                    drive_letter = resolved_gpg.drive.rstrip(":").lower()
                    tail = resolved_gpg.as_posix().split(":", 1)[1]
                    extra_env["GNUPGHOME"] = f"/{drive_letter}{tail}"
                else:
                    extra_env["GNUPGHOME"] = str(resolved_gpg)
        else:
            return CommitSignatureResult(
                valid=False,
                status_code="E",
                signer="",
                key_id="",
                fingerprint="",
                reason=f"unsupported_signature_format:{signature_format}",
            )

        verify_proc = self._run([*git_cfg, "verify-commit", "--raw", sha], extra_env=extra_env)
        show_proc = self._run(
            [*git_cfg, "show", "-s", "--format=%G?%n%GS%n%GK%n%GF", sha],
            extra_env=extra_env,
        )
        lines = show_proc.stdout.splitlines() if show_proc.returncode == 0 else []
        status_code = lines[0].strip() if len(lines) > 0 else "E"
        signer = lines[1].strip() if len(lines) > 1 else ""
        key_id = lines[2].strip() if len(lines) > 2 else ""
        fingerprint = lines[3].strip() if len(lines) > 3 else ""

        # Chỉ chấp nhận khi `git verify-commit` thoát 0 VÀ mã trạng thái mật mã là G hoặc U
        if verify_proc.returncode != 0 or status_code not in ("G", "U"):
            err_detail = (verify_proc.stderr or verify_proc.stdout or "").strip().splitlines()
            short_err = err_detail[-1] if err_detail else "verify_commit_failed"
            return CommitSignatureResult(
                valid=False,
                status_code=status_code or "E",
                signer=signer,
                key_id=key_id,
                fingerprint=fingerprint,
                reason=f"git_verify_commit_failed:code={status_code}:rc={verify_proc.returncode}:{short_err}",
            )

        return CommitSignatureResult(
            valid=True,
            status_code=status_code,
            signer=signer,
            key_id=key_id,
            fingerprint=fingerprint,
            reason="ok",
        )

    def last_commit_touching(self, rev: str, rel_path: str) -> str:
        """Lấy commit gần nhất chỉnh sửa tệp rel_path tính đến rev."""
        proc = self._run(["log", "-n", "1", "--format=%H", rev, "--", rel_path])
        if proc.returncode != 0 or not proc.stdout.strip():
            raise OrchestrationError(f"Không xác định được commit nguồn cho {rel_path} tại {rev}")
        return proc.stdout.strip()

    def is_ancestor(self, ancestor_sha: str, descendant_sha: str) -> bool:
        proc = self._run(["merge-base", "--is-ancestor", ancestor_sha, descendant_sha])
        return proc.returncode == 0

    def non_force_push_control(self, control_branch: str = ALLOWED_CONTROL_BRANCH) -> None:
        """Đẩy cập nhật lên nhánh điều phối KHÔNG force và KHÔNG bao giờ lên main."""
        if control_branch in ("main", "master") or control_branch != ALLOWED_CONTROL_BRANCH:
            raise SecurityViolationError(f"Từ chối push lên nhánh không hợp lệ: {control_branch}")
        proc = self._run(["push", self.remote_name, f"HEAD:{control_branch}"])
        if proc.returncode != 0:
            raise NetworkUnavailableError(
                f"Non-force push lên {control_branch} thất bại (conflict hoặc mất mạng): {proc.stderr.strip()}"
            )


def load_trust_policy(policy_file: Path | None) -> dict[str, Any]:
    """Đọc chính sách nguồn tin cậy từ approvals.json cục bộ nếu có, fallback mặc định an toàn."""
    anchor = dict(DEFAULT_TRUSTED_SOURCE_ANCHOR)
    local_approvals: list[dict[str, Any]] = []
    if policy_file is not None and policy_file.is_file():
        data = json.loads(policy_file.read_text(encoding="utf-8"))
        dp = data.get("delegation_policy") or {}
        if isinstance(dp.get("trusted_source_anchor"), dict):
            t = dp["trusted_source_anchor"]
            anchor["allowed_author_emails"] = [
                e.lower() for e in t.get("allowed_author_emails", anchor["allowed_author_emails"])
            ]
            anchor["allowed_committer_emails"] = [
                e.lower()
                for e in t.get("allowed_committer_emails", anchor["allowed_committer_emails"])
            ]
            if "require_verified_signature" in t:
                anchor["require_verified_signature"] = bool(t["require_verified_signature"])
            elif "require_commit_signature_header" in t:
                anchor["require_verified_signature"] = bool(t["require_commit_signature_header"])
            if "signature_format" in t:
                anchor["signature_format"] = str(t["signature_format"])
            if "trusted_signers" in t and isinstance(t["trusted_signers"], list):
                anchor["trusted_signers"] = [str(s) for s in t["trusted_signers"]]
            if "gnupghome" in t:
                anchor["gnupghome"] = str(t["gnupghome"])
            if "ssh_allowed_signers_file" in t:
                anchor["ssh_allowed_signers_file"] = str(t["ssh_allowed_signers_file"])
        if isinstance(data.get("approvals"), list):
            local_approvals = [item for item in data["approvals"] if isinstance(item, dict)]
    return {
        "trusted_source_anchor": anchor,
        "local_approvals": local_approvals,
    }


def _signer_matches_trusted(sig: CommitSignatureResult, trusted_signers: list[str]) -> bool:
    """Đối chiếu danh tính người ký / key ID / fingerprint với danh sách trusted_signers (F01)."""
    normalized_trusted = [s.strip().lower() for s in trusted_signers if isinstance(s, str) and s.strip()]
    if not normalized_trusted:
        return False

    signer_low = sig.signer.strip().lower()
    key_id_low = sig.key_id.strip().lower()
    fp_low = sig.fingerprint.strip().lower()

    for expected in normalized_trusted:
        if expected == fp_low and fp_low:
            return True
        if expected == key_id_low and key_id_low:
            return True
        if expected == signer_low and signer_low:
            return True
        # Hỗ trợ khớp email bên trong chuỗi UID dạng "Name <email@domain>"
        if "@" in expected and f"<{expected}>" in signer_low:
            return True
    return False


def verify_commit_trusted(
    git_client: GitControlClient,
    rev: str,
    anchor: dict[str, Any],
) -> tuple[bool, str]:
    """Xác minh đầy đủ author/committer + chữ ký mật mã `git verify-commit` + trusted signer (F01)."""
    meta = git_client.commit_metadata(rev)
    allowed_authors = {e.lower() for e in anchor.get("allowed_author_emails", [])}
    allowed_committers = {e.lower() for e in anchor.get("allowed_committer_emails", [])}

    if meta.author_email.lower() not in allowed_authors:
        return False, f"author_not_trusted:{meta.author_email}"
    if meta.committer_email.lower() not in allowed_committers:
        return False, f"committer_not_trusted:{meta.committer_email}"

    require_sig = bool(anchor.get("require_verified_signature", True))
    if not require_sig:
        return False, "signature_verification_cannot_be_disabled"

    trusted_signers = anchor.get("trusted_signers")
    if not isinstance(trusted_signers, list) or not trusted_signers:
        return False, "missing_trusted_signers_policy"

    sig = git_client.verify_commit_signature(
        meta.sha,
        signature_format=str(anchor.get("signature_format", "gpg")),
        gnupghome=str(anchor.get("gnupghome", "")),
        ssh_allowed_signers_file=str(anchor.get("ssh_allowed_signers_file", "")),
    )
    if not sig.valid:
        return False, sig.reason

    if not _signer_matches_trusted(sig, trusted_signers):
        return (
            False,
            f"signer_not_in_trusted_list:signer={sig.signer},key={sig.key_id},fp={sig.fingerprint}",
        )
    return True, f"verified_signer:{sig.signer or sig.key_id or sig.fingerprint}"


def validate_event_payload(payload: Any) -> tuple[bool, str]:
    """Kiểm tra chặt schema event payload và chặn tuyệt đối các khóa thực thi lệnh (Req 6 & F05)."""
    if not isinstance(payload, dict):
        return False, "event_not_json_object"

    stack: list[Any] = [payload]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            for key, value in current.items():
                if not isinstance(key, str):
                    return False, "non_string_key"
                if key.lower() in FORBIDDEN_PAYLOAD_KEYS:
                    return False, f"forbidden_executable_key:{key}"
                if isinstance(value, (dict, list)):
                    stack.append(value)
        elif isinstance(current, list):
            for item in current:
                if isinstance(item, (dict, list)):
                    stack.append(item)

    unknown = set(payload.keys()) - ALLOWED_EVENT_KEYS
    if unknown:
        return False, f"unknown_event_keys:{','.join(sorted(unknown))}"

    event_id = payload.get("event_id")
    if not isinstance(event_id, str) or not EVENT_ID_RE.match(event_id):
        return False, "invalid_event_id"

    event_type = payload.get("event_type")
    if event_type in OUTBOUND_EVENT_TYPES:
        return True, "outbound_event"
    if event_type not in INBOUND_EVENT_TYPES:
        return False, f"unsupported_event_type:{event_type}"

    source = payload.get("source")
    if not isinstance(source, str) or source not in ALLOWED_EVENT_SOURCES:
        return False, f"untrusted_event_source:{source}"

    if payload.get("repository") != ALLOWED_REPOSITORY:
        return False, f"repository_mismatch:{payload.get('repository')}"

    if payload.get("control_branch") != ALLOWED_CONTROL_BRANCH:
        return False, f"control_branch_mismatch:{payload.get('control_branch')}"

    task_id = payload.get("task_id")
    if not isinstance(task_id, str) or not TASK_ID_RE.match(task_id):
        return False, f"invalid_task_id:{task_id}"

    ctrl_commit = payload.get("control_commit")
    if not isinstance(ctrl_commit, str) or not COMMIT_SHA_RE.match(ctrl_commit):
        return False, "invalid_control_commit"

    sha256_val = payload.get("instruction_sha256")
    if not isinstance(sha256_val, str) or not SHA256_RE.match(sha256_val):
        return False, "invalid_instruction_sha256"

    instr_file = payload.get("instruction_file")
    if instr_file is not None:
        if not isinstance(instr_file, str) or not INSTRUCTION_FILE_RE.match(instr_file):
            return False, "invalid_instruction_file"

    # F05: Sự kiện revision bắt buộc có revision_id và base_review_commit hợp lệ
    if event_type in REVISION_EVENT_TYPES:
        rev_id = payload.get("revision_id")
        if not isinstance(rev_id, str) or not REVISION_ID_RE.match(rev_id):
            return False, "invalid_or_missing_revision_id"
        base_rev = payload.get("base_review_commit")
        if not isinstance(base_rev, str) or not COMMIT_SHA_RE.match(base_rev):
            return False, "invalid_or_missing_base_review_commit"

    return True, "ok"


def validate_target_branch(branch_name: Any) -> bool:
    """Chỉ chấp nhận nhánh tính năng feat/* hợp lệ, cấm main/master và ký tự nguy hiểm."""
    if not isinstance(branch_name, str):
        return False
    if not TARGET_BRANCH_RE.match(branch_name):
        return False
    if ".." in branch_name or "//" in branch_name or branch_name.endswith(".") or branch_name.endswith(".lock"):
        return False
    return True


def build_static_worker_prompt(
    *,
    task_id: str,
    control_commit: str,
    instruction_file: str,
    instruction_sha256: str,
    target_branch: str,
    base_commit: str,
    revision_id: str = "",
    base_review_commit: str = "",
) -> str:
    """Tạo prompt tĩnh cố định chỉ chứa định danh đã kiểm chứng (Req 6 & F05)."""
    if not TASK_ID_RE.match(task_id):
        raise SecurityViolationError(f"Invalid task_id: {task_id}")
    if not COMMIT_SHA_RE.match(control_commit):
        raise SecurityViolationError(f"Invalid control_commit: {control_commit}")
    if not INSTRUCTION_FILE_RE.match(instruction_file):
        raise SecurityViolationError(f"Invalid instruction_file: {instruction_file}")
    if not SHA256_RE.match(instruction_sha256):
        raise SecurityViolationError(f"Invalid instruction_sha256: {instruction_sha256}")
    if not validate_target_branch(target_branch):
        raise SecurityViolationError(f"Invalid target_branch: {target_branch}")
    if not COMMIT_SHA_RE.match(base_commit):
        raise SecurityViolationError(f"Invalid base_commit: {base_commit}")
    if revision_id and not REVISION_ID_RE.match(revision_id):
        raise SecurityViolationError(f"Invalid revision_id: {revision_id}")
    if base_review_commit and not COMMIT_SHA_RE.match(base_review_commit):
        raise SecurityViolationError(f"Invalid base_review_commit: {base_review_commit}")

    revision_line = ""
    if revision_id:
        revision_line = (
            f"- Revision mode: {revision_id} continuing from base_review_commit {base_review_commit}\n"
        )

    return (
        f"Execute verified task {task_id} for repository {ALLOWED_REPOSITORY}.\n"
        f"- Control branch: {ALLOWED_CONTROL_BRANCH}\n"
        f"- Verified control_commit: {control_commit}\n"
        f"- Verified instruction_file: {instruction_file}\n"
        f"- Verified instruction_sha256: {instruction_sha256}\n"
        f"- Base commit: {base_commit}\n"
        f"- Target branch: {target_branch}\n"
        f"{revision_line}"
        "- Rules: Read status before queue. Work only inside an isolated worktree. "
        "Run full CI unittest suite with -W default. Do not auto-merge, do not self-approve, "
        "do not access production, do not bypass CLI permissions. Stop at REVIEW and emit REVIEW_READY."
    )


def build_agy_command(
    agy_binary: str,
    prompt: str,
    *,
    output_format: str = "json",
    print_timeout: str = "30m",
    extra_flags: list[str] | None = None,
) -> list[str]:
    """Tạo lệnh gọi Antigravity CLI (agy -p) an toàn và cấm cờ bỏ qua quyền (Req 1 & 12)."""
    if output_format not in ("text", "json", "stream-json"):
        raise ValueError(f"output_format không hợp lệ: {output_format}")
    cmd = [
        agy_binary,
        "-p",
        prompt,
        "--output-format",
        output_format,
        "--print-timeout",
        print_timeout,
    ]
    if extra_flags:
        for flag in extra_flags:
            flag_name = flag.split("=", 1)[0].strip().lower()
            if flag_name in FORBIDDEN_CLI_FLAGS or "dangerously" in flag_name:
                raise SecurityViolationError(f"Cấm sử dụng cờ bỏ qua quyền CLI: {flag}")
            cmd.append(flag)
    for token in cmd:
        low = token.split("=", 1)[0].strip().lower()
        if low in FORBIDDEN_CLI_FLAGS or "dangerously-skip-permissions" in low:
            raise SecurityViolationError(f"Phát hiện cờ CLI bị cấm: {token}")
    return cmd


def validate_agy_headless_response(
    returncode: int,
    stdout: str,
    stderr: str = "",
) -> tuple[bool, dict[str, Any], str]:
    """Xác thực phản hồi CLI `agy -p` theo nguyên tắc fail-closed (F02).

    Bắt buộc:
    - returncode == 0
    - stdout là JSON object hợp lệ
    - trường `status` có mặt tường minh và bằng "SUCCESS"
    - không có trường `error` khác rỗng
    - có `conversation_id` (chuỗi không rỗng) và `response` (kiểu str)
    """
    if returncode != 0:
        return False, {}, f"cli_nonzero_exit:{returncode}"

    raw = (stdout or "").strip()
    if not raw:
        return False, {}, "cli_empty_stdout"

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        return False, {}, f"cli_invalid_json:{exc.msg}"

    if not isinstance(parsed, dict):
        return False, {}, "cli_json_not_object"

    if "status" not in parsed:
        return False, parsed, "cli_missing_status"
    if parsed.get("status") != "SUCCESS":
        return False, parsed, f"cli_status_not_success:{parsed.get('status')}"

    if parsed.get("error"):
        return False, parsed, f"cli_reported_error:{parsed.get('error')}"

    conv_id = parsed.get("conversation_id")
    if not isinstance(conv_id, str) or not conv_id.strip():
        return False, parsed, "cli_missing_conversation_id"

    if not isinstance(parsed.get("response"), str):
        return False, parsed, "cli_missing_response_field"

    return True, parsed, "ok"


def invoke_agy_headless(
    agy_binary: str,
    prompt: str,
    *,
    cwd: Path,
    timeout_seconds: int = 1800,
    extra_flags: list[str] | None = None,
) -> dict[str, Any]:
    """Chạy `agy -p` trong môi trường đã lọc sạch và thẩm định phản hồi JSON fail-closed (F02)."""
    cmd = build_agy_command(agy_binary, prompt, output_format="json", extra_flags=extra_flags)
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        env=sanitize_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout_seconds,
        check=False,
        shell=False,
    )
    ok, parsed, reason = validate_agy_headless_response(proc.returncode, proc.stdout, proc.stderr)
    return {
        "ok": ok,
        "returncode": proc.returncode,
        "parsed": parsed,
        "reason": reason,
        "summary": "SUCCESS" if ok else reason,
        "stderr": proc.stderr.strip(),
    }


def build_review_ready_event(
    *,
    task_id: str,
    execution_id: str,
    control_commit: str,
    target_branch: str,
    target_head_commit: str,
    instruction_sha256: str,
    status_file: str,
    report_file: str,
    revision_id: str = "",
    emitted_at: str | None = None,
) -> dict[str, Any]:
    """Tạo payload sự kiện REVIEW_READY chuẩn khi task hoàn tất và dừng tại REVIEW (Req 11 & F05)."""
    ts = emitted_at or utc_now_iso()
    compact_ts = re.sub(r"[^0-9]", "", ts)[:14]
    rev_part = f"-{revision_id.lower()}" if revision_id else ""
    event_id = f"evt-{task_id.lower()}{rev_part}-review-ready-{compact_ts}"
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "event_id": event_id,
        "event_type": "REVIEW_READY",
        "source": "antigravity-event-dispatcher",
        "repository": ALLOWED_REPOSITORY,
        "control_branch": ALLOWED_CONTROL_BRANCH,
        "control_commit": control_commit,
        "task_id": task_id,
        "execution_id": execution_id,
        "status": "REVIEW",
        "target_branch": target_branch,
        "target_head_commit": target_head_commit,
        "instruction_sha256": instruction_sha256,
        "status_file": status_file,
        "report_file": report_file,
        "emitted_at": ts,
        "auto_merge": False,
        "self_approved": False,
    }
    if revision_id:
        payload["revision_id"] = revision_id
    return payload


class EventDispatcher:
    """Bộ điều phối sự kiện chính cho nhánh control/agent-orchestration (ORCH-01 R02)."""

    def __init__(
        self,
        *,
        git_client: GitControlClient,
        state_dir: Path,
        policy: dict[str, Any],
        executor: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        control_ref: str = "origin/control/agent-orchestration",
        lease_seconds: int = 7200,
    ) -> None:
        self.git = git_client
        self.state_dir = state_dir.resolve()
        self.policy = policy
        self.executor = executor
        self.control_ref = control_ref
        self.audit_log = AuditLog(self.state_dir / "logs" / "audit_events.jsonl")
        self.ledger = EventLedger(self.state_dir / "processed_events.json")
        self.lock = ExecutionLock(
            lock_file=self.state_dir / "locks" / "orchestration.lock",
            stale_archive_dir=self.state_dir / "logs" / "stale_locks",
            lease_seconds=lease_seconds,
        )

    def _finalize(self, outcome: DispatchOutcome, *, consume_ledger: bool) -> DispatchOutcome:
        """Ghi AuditLog cho mọi lượt; chỉ ghi EventLedger khi không phải dry-run và cần tiêu thụ (F03)."""
        if consume_ledger and not outcome.dry_run and EVENT_ID_RE.match(outcome.event_id):
            self.ledger.record(outcome)
        else:
            outcome.recorded_in_ledger = False
        self.audit_log.append(outcome)
        return outcome

    def _read_json_blob(self, rev: str, rel_path: str) -> dict[str, Any] | None:
        raw = self.git.cat_file_blob(rev, rel_path)
        if raw is None:
            return None
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise OrchestrationError(f"JSON không hợp lệ tại {rev}:{rel_path}: {exc}") from exc
        if not isinstance(obj, dict):
            raise OrchestrationError(f"Nội dung không phải JSON object tại {rev}:{rel_path}")
        return obj

    def _find_independent_approval(
        self,
        *,
        ctrl_head: str,
        task_id: str,
        control_commit: str,
        instruction_sha256: str,
        preferred_path: str | None = None,
        revision_id: str = "",
        base_review_commit: str = "",
    ) -> tuple[bool, str, dict[str, Any] | None]:
        """Xác minh phê duyệt độc lập từ .agents/approvals/ với chữ ký `git verify-commit` (F01 & F05)."""
        anchor = self.policy["trusted_source_anchor"]
        candidate_paths: list[str] = []
        if preferred_path and preferred_path.startswith(".agents/approvals/") and preferred_path.endswith(".json"):
            candidate_paths.append(preferred_path)
        if revision_id:
            rev_default = f".agents/approvals/{task_id}-{revision_id}.json"
            if rev_default not in candidate_paths:
                candidate_paths.append(rev_default)
        default_path = f".agents/approvals/{task_id}.json"
        if default_path not in candidate_paths:
            candidate_paths.append(default_path)
        for p in self.git.list_tree_paths(ctrl_head, ".agents/approvals"):
            if p.endswith(".json") and p not in candidate_paths:
                candidate_paths.append(p)

        rejection_reasons: list[str] = []
        for path in candidate_paths:
            approval = self._read_json_blob(ctrl_head, path)
            if approval is None:
                continue
            if approval.get("task_id") != task_id:
                continue

            # F05: Nếu là revision, chỉ khớp bản phê duyệt đúng revision_id và base_review_commit
            if revision_id:
                if approval.get("revision_id") != revision_id:
                    rejection_reasons.append(f"{path}:revision_id_mismatch")
                    continue
                if approval.get("base_review_commit") != base_review_commit:
                    rejection_reasons.append(f"{path}:base_review_commit_mismatch")
                    continue

            try:
                app_commit_sha = self.git.last_commit_touching(ctrl_head, path)
            except OrchestrationError as exc:
                rejection_reasons.append(f"{path}:commit_lookup_failed:{exc}")
                continue

            trusted, trust_reason = verify_commit_trusted(self.git, app_commit_sha, anchor)
            if not trusted:
                rejection_reasons.append(f"{path}:untrusted_approval_commit:{trust_reason}")
                continue

            if approval.get("approved") is not True:
                rejection_reasons.append(f"{path}:approved_not_true")
                continue

            approver = str(approval.get("approved_by", "")).strip().lower()
            if approver in FORBIDDEN_APPROVERS:
                rejection_reasons.append(f"{path}:non_independent_approver:{approver}")
                continue

            if approval.get("auto_approve_others") is not False:
                rejection_reasons.append(f"{path}:auto_approve_others_must_be_false")
                continue

            if approval.get("repository") != ALLOWED_REPOSITORY:
                rejection_reasons.append(f"{path}:repository_mismatch")
                continue

            if approval.get("control_branch") != ALLOWED_CONTROL_BRANCH:
                rejection_reasons.append(f"{path}:control_branch_mismatch")
                continue

            if approval.get("control_commit") != control_commit:
                rejection_reasons.append(f"{path}:control_commit_mismatch")
                continue

            if approval.get("instruction_sha256") != instruction_sha256:
                rejection_reasons.append(f"{path}:instruction_sha256_mismatch")
                continue

            return True, f"verified_git_approval:{path}@{app_commit_sha}({trust_reason})", approval

        # Fallback: kiểm tra local owner approvals.json nếu chủ sở hữu đã ký cục bộ
        for local_item in self.policy.get("local_approvals", []):
            if local_item.get("task_id") != task_id:
                continue
            if revision_id:
                if (
                    local_item.get("revision_id") != revision_id
                    or local_item.get("base_review_commit") != base_review_commit
                ):
                    continue
            approver = str(local_item.get("approved_by", "")).strip().lower()
            if (
                local_item.get("repository") == ALLOWED_REPOSITORY
                and local_item.get("control_branch") == ALLOWED_CONTROL_BRANCH
                and local_item.get("control_commit") == control_commit
                and local_item.get("instruction_sha256") == instruction_sha256
                and local_item.get("auto_approve_others") is False
                and approver not in FORBIDDEN_APPROVERS
            ):
                return True, "verified_local_owner_approval", local_item

        if rejection_reasons:
            return False, ";".join(rejection_reasons), None
        return False, "missing_independent_approval", None

    def _find_any_active_task(self, ctrl_head: str) -> str | None:
        """Kiểm tra toàn bộ .agents/status/*.json xem có task nào đang chạy hay không (Req 7)."""
        for status_path in self.git.list_tree_paths(ctrl_head, ".agents/status"):
            if not status_path.endswith(".json"):
                continue
            status_obj = self._read_json_blob(ctrl_head, status_path)
            if not status_obj:
                continue
            st = str(status_obj.get("status", "")).upper()
            if st in ACTIVE_STATUSES:
                return f"{status_obj.get('task_id', status_path)}:{st}"
        return None

    def verify_remote_review_delivery(
        self,
        *,
        task_id: str,
        execution_id: str,
        target_branch: str,
        revision_id: str = "",
        base_review_commit: str = "",
    ) -> tuple[bool, str, dict[str, Any]]:
        """F04: Fetch remote và xác minh đủ status, report, target commit, execution_id và REVIEW_READY."""
        try:
            self.git.fetch_control(ALLOWED_CONTROL_BRANCH)
            remote_target_head = self.git.remote_branch_head(target_branch)
        except NetworkUnavailableError as exc:
            return False, f"post_run_remote_fetch_failed:{exc}", {}

        if not remote_target_head:
            return False, f"remote_target_branch_missing:{target_branch}", {}

        ctrl_head = self.git.rev_parse(self.control_ref)
        status_rel = f".agents/status/{task_id}.json"
        status_obj = self._read_json_blob(ctrl_head, status_rel)
        if status_obj is None:
            return False, f"remote_status_missing:{status_rel}", {}

        if status_obj.get("task_id") != task_id:
            return False, "remote_status_task_id_mismatch", {}
        if status_obj.get("status") != "REVIEW":
            return False, f"remote_status_not_review:{status_obj.get('status')}", {}
        if status_obj.get("execution_id") != execution_id:
            return (
                False,
                f"remote_execution_id_mismatch:expected={execution_id},actual={status_obj.get('execution_id')}",
                {},
            )
        if status_obj.get("target_branch") != target_branch:
            return False, "remote_status_target_branch_mismatch", {}
        if status_obj.get("auto_merge") is True or status_obj.get("self_approved") is True:
            return False, "remote_status_violates_no_automerge_or_self_approval", {}

        declared_head = str(status_obj.get("target_head_commit", ""))
        if not COMMIT_SHA_RE.match(declared_head):
            return False, "remote_status_invalid_target_head_commit", {}
        if declared_head != remote_target_head:
            return (
                False,
                f"remote_target_head_mismatch:status={declared_head},remote={remote_target_head}",
                {},
            )

        if revision_id:
            if status_obj.get("revision_id") != revision_id:
                return False, f"remote_status_revision_mismatch:{status_obj.get('revision_id')}", {}
            if base_review_commit and declared_head == base_review_commit:
                return False, "remote_revision_did_not_advance_target_head", {}

        # Xác minh tệp báo cáo tồn tại và không rỗng trên remote control branch
        report_rel = str(status_obj.get("report_file") or f".agents/reports/{task_id}_REPORT.md")
        if not report_rel.startswith(".agents/reports/") or not report_rel.endswith(".md"):
            return False, f"remote_report_path_invalid:{report_rel}", {}
        report_blob = self.git.cat_file_blob(ctrl_head, report_rel)
        if report_blob is None or not report_blob.decode("utf-8", errors="replace").strip():
            return False, f"remote_report_missing_or_empty:{report_rel}", {}

        # Xác minh sự kiện REVIEW_READY tương ứng trên remote control branch
        matched_event_path = ""
        for ev_path in self.git.list_tree_paths(ctrl_head, ".agents/events"):
            if not ev_path.endswith(".json"):
                continue
            ev_obj = self._read_json_blob(ctrl_head, ev_path)
            if not ev_obj:
                continue
            if (
                ev_obj.get("event_type") == "REVIEW_READY"
                and ev_obj.get("task_id") == task_id
                and ev_obj.get("execution_id") == execution_id
                and ev_obj.get("status") == "REVIEW"
                and ev_obj.get("target_branch") == target_branch
                and ev_obj.get("target_head_commit") == declared_head
                and ev_obj.get("auto_merge") is False
                and ev_obj.get("self_approved") is False
                and (not revision_id or ev_obj.get("revision_id") == revision_id)
            ):
                matched_event_path = ev_path
                break

        if not matched_event_path:
            return False, f"remote_review_ready_event_missing_for:{execution_id}", {}

        return (
            True,
            "verified_remote_review_delivery",
            {
                "control_head": ctrl_head,
                "status_file": status_rel,
                "report_file": report_rel,
                "target_head_commit": declared_head,
                "review_ready_event": matched_event_path,
            },
        )

    def process_event_file(
        self,
        event_rel_path: str,
        *,
        fetch: bool = True,
        dry_run: bool = False,
    ) -> DispatchOutcome:
        """Xử lý một tệp sự kiện trên nhánh control/agent-orchestration."""
        if not event_rel_path.startswith(".agents/events/") or not event_rel_path.endswith(".json"):
            return self._finalize(
                DispatchOutcome(
                    event_id="invalid",
                    task_id="",
                    decision="REJECTED_INVALID_PATH",
                    reason=f"Đường dẫn sự kiện ngoài .agents/events/*.json: {event_rel_path}",
                    dry_run=dry_run,
                ),
                consume_ledger=False,
            )

        # Bước 0: Đồng bộ remote (mất mạng -> trì hoãn, không ghi ledger)
        if fetch:
            try:
                self.git.fetch_control(ALLOWED_CONTROL_BRANCH)
            except NetworkUnavailableError as exc:
                return self._finalize(
                    DispatchOutcome(
                        event_id=Path(event_rel_path).stem,
                        task_id="",
                        decision="DEFERRED_NETWORK_ERROR",
                        reason=str(exc),
                        dry_run=dry_run,
                    ),
                    consume_ledger=False,
                )

        ctrl_head = self.git.rev_parse(self.control_ref)
        event_obj = self._read_json_blob(ctrl_head, event_rel_path)
        if event_obj is None:
            return self._finalize(
                DispatchOutcome(
                    event_id=Path(event_rel_path).stem,
                    task_id="",
                    decision="REJECTED_MISSING_EVENT",
                    reason=f"Không tìm thấy {event_rel_path} tại {ctrl_head}",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=False,
            )

        # Bước 1: Kiểm tra schema & cấm khóa thực thi lệnh (Req 6)
        valid, reason = validate_event_payload(event_obj)
        event_id = str(event_obj.get("event_id") or Path(event_rel_path).stem)
        task_id = str(event_obj.get("task_id") or "")
        if not valid:
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="REJECTED_INVALID_EVENT",
                    reason=reason,
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=True,
            )

        if reason == "outbound_event":
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="IGNORED_OUTBOUND_EVENT",
                    reason=f"Bỏ qua sự kiện đầu ra {event_obj.get('event_type')}",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=False,
            )

        event_type = str(event_obj["event_type"])
        is_revision = event_type in REVISION_EVENT_TYPES
        revision_id = str(event_obj.get("revision_id") or "") if is_revision else ""
        base_review_commit = str(event_obj.get("base_review_commit") or "") if is_revision else ""

        # Bước 2: Chống xử lý trùng theo event_id thật (Req 8 & F03)
        prior = self.ledger.has_event(event_id)
        if prior is not None:
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="SKIPPED_DUPLICATE_EVENT",
                    reason=f"event_id đã được xử lý trước đó ({prior.get('decision')} lúc {prior.get('processed_at')})",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                    details={"prior": prior},
                ),
                consume_ledger=False,
            )

        # Bước 3: F01 — Xác minh mật mã `git verify-commit` & trusted signer cho event commit
        anchor = self.policy["trusted_source_anchor"]
        event_commit_sha = self.git.last_commit_touching(ctrl_head, event_rel_path)
        trusted, trust_reason = verify_commit_trusted(self.git, event_commit_sha, anchor)
        if not trusted:
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="REJECTED_UNTRUSTED_SOURCE",
                    reason=f"Commit sự kiện {event_commit_sha} không vượt qua xác minh chữ ký nguồn tin cậy: {trust_reason}",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=True,
            )

        declared_ctrl_commit = event_obj["control_commit"]
        try:
            self.git.rev_parse(declared_ctrl_commit)
        except OrchestrationError as exc:
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="REJECTED_INVALID_CONTROL_COMMIT",
                    reason=str(exc),
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=True,
            )

        if not self.git.is_ancestor(declared_ctrl_commit, ctrl_head):
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="REJECTED_CONTROL_COMMIT_NOT_ANCESTOR",
                    reason=f"control_commit {declared_ctrl_commit} không thuộc lịch sử {ctrl_head}",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=True,
            )

        ctrl_trusted, ctrl_trust_reason = verify_commit_trusted(self.git, declared_ctrl_commit, anchor)
        if not ctrl_trusted:
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="REJECTED_UNTRUSTED_CONTROL_COMMIT",
                    reason=f"control_commit {declared_ctrl_commit} không vượt qua xác minh chữ ký: {ctrl_trust_reason}",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=True,
            )

        # Bước 4: ĐỌC STATUS TRƯỚC QUEUE (Req 9 & F05)
        status_path = f".agents/status/{task_id}.json"
        existing_status = self._read_json_blob(ctrl_head, status_path)
        if is_revision:
            if existing_status is None:
                return self._finalize(
                    DispatchOutcome(
                        event_id=event_id,
                        task_id=task_id,
                        decision="REJECTED_REVISION_MISSING_STATUS",
                        reason=f"Sự kiện {event_type} yêu cầu {status_path} đang tồn tại ở REVIEW/CHANGES_REQUESTED",
                        control_commit=ctrl_head,
                        dry_run=dry_run,
                    ),
                    consume_ledger=True,
                )
            st = str(existing_status.get("status", "")).upper()
            if st not in REVISION_ELIGIBLE_STATUSES:
                return self._finalize(
                    DispatchOutcome(
                        event_id=event_id,
                        task_id=task_id,
                        decision=f"SKIPPED_STATUS_{st}",
                        reason=f"Task {task_id} đang ở trạng thái {st}, không đủ điều kiện nhận revision",
                        control_commit=ctrl_head,
                        dry_run=dry_run,
                    ),
                    consume_ledger=True,
                )
            # Không tự chạy lại revision cũ (F05)
            completed_revs = set(existing_status.get("completed_revisions") or [])
            current_rev = str(existing_status.get("revision_id") or "")
            if revision_id == current_rev or revision_id in completed_revs:
                return self._finalize(
                    DispatchOutcome(
                        event_id=event_id,
                        task_id=task_id,
                        decision="SKIPPED_OLD_REVISION",
                        reason=f"Revision {revision_id} của {task_id} đã được hoàn tất trước đó",
                        control_commit=ctrl_head,
                        dry_run=dry_run,
                    ),
                    consume_ledger=True,
                )
            current_target_head = str(existing_status.get("target_head_commit") or "")
            if current_target_head != base_review_commit:
                return self._finalize(
                    DispatchOutcome(
                        event_id=event_id,
                        task_id=task_id,
                        decision="REJECTED_REVISION_BASE_MISMATCH",
                        reason=(
                            f"base_review_commit ({base_review_commit}) không khớp "
                            f"target_head_commit hiện tại ({current_target_head})"
                        ),
                        control_commit=ctrl_head,
                        dry_run=dry_run,
                    ),
                    consume_ledger=True,
                )
        else:
            if existing_status is not None:
                st = str(existing_status.get("status", "")).upper()
                if st in NON_RUNNABLE_STATUSES:
                    return self._finalize(
                        DispatchOutcome(
                            event_id=event_id,
                            task_id=task_id,
                            decision=f"SKIPPED_STATUS_{st}",
                            reason=f"Status hiện tại của {task_id} là {st}; đọc status trước queue nên dừng ngay",
                            control_commit=ctrl_head,
                            dry_run=dry_run,
                        ),
                        consume_ledger=True,
                    )

        # Kiểm tra toàn cục không có task nào khác đang chạy (Req 7)
        active_other = self._find_any_active_task(ctrl_head)
        if active_other is not None:
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="DEFERRED_ANOTHER_TASK_ACTIVE",
                    reason=f"Đang có tác vụ hoạt động ({active_other}); chỉ cho phép tối đa 1 tác vụ đồng thời",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=False,
            )

        # Bước 5: Đọc queue (.agents/queue/tasks.json) tại ctrl_head
        queue_obj = self._read_json_blob(ctrl_head, ".agents/queue/tasks.json")
        if queue_obj is None:
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="REJECTED_MISSING_QUEUE",
                    reason="Không tìm thấy .agents/queue/tasks.json trên control branch",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=False,
            )

        if (
            queue_obj.get("repository") != ALLOWED_REPOSITORY
            or queue_obj.get("control_branch") != ALLOWED_CONTROL_BRANCH
            or int(queue_obj.get("max_concurrent_tasks", 0)) != 1
        ):
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="REJECTED_QUEUE_POLICY_MISMATCH",
                    reason="Queue repository/control_branch/max_concurrent_tasks không khớp chính sách",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=True,
            )

        queue_task = None
        for item in queue_obj.get("tasks", []):
            if isinstance(item, dict) and item.get("task_id") == task_id:
                queue_task = item
                break

        if queue_task is None:
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="REJECTED_TASK_NOT_IN_QUEUE",
                    reason=f"task_id {task_id} không tồn tại trong .agents/queue/tasks.json",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=True,
            )

        # Với revision, queue có thể là READY hoặc CHANGES_REQUESTED
        allowed_queue_statuses = {"READY", "CHANGES_REQUESTED"} if is_revision else {"READY"}
        if queue_task.get("status") not in allowed_queue_statuses:
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="SKIPPED_QUEUE_NOT_READY",
                    reason=f"Trạng thái trong queue là {queue_task.get('status')}",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=True,
            )

        if (
            queue_task.get("assigned_to") != ALLOWED_ASSIGNEE
            or queue_task.get("stop_at") != REQUIRED_STOP_AT
            or queue_task.get("auto_merge") is not False
            or queue_task.get("production_access") is not False
        ):
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="REJECTED_UNSAFE_TASK_POLICY",
                    reason="Task vi phạm ràng buộc an toàn (assigned_to/stop_at/auto_merge/production_access)",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=True,
            )

        target_branch = queue_task.get("target_branch")
        if not validate_target_branch(target_branch):
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="REJECTED_INVALID_TARGET_BRANCH",
                    reason=f"target_branch không hợp lệ hoặc không thuộc feat/*: {target_branch}",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=True,
            )

        base_commit = str(queue_task.get("base_commit", ""))
        if not COMMIT_SHA_RE.match(base_commit):
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="REJECTED_INVALID_BASE_COMMIT",
                    reason=f"base_commit không hợp lệ: {base_commit}",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=True,
            )

        # Bước 6: Kiểm tra raw Git blob SHA-256 của instruction_file (Req 5)
        instruction_file = str(queue_task.get("instruction_file", ""))
        if not INSTRUCTION_FILE_RE.match(instruction_file):
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="REJECTED_INVALID_INSTRUCTION_FILE",
                    reason=f"instruction_file không hợp lệ: {instruction_file}",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=True,
            )

        if event_obj.get("instruction_file") and event_obj["instruction_file"] != instruction_file:
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="REJECTED_INSTRUCTION_FILE_MISMATCH",
                    reason="instruction_file trong event không khớp với queue",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=True,
            )

        expected_sha = str(queue_task.get("instruction_sha256", ""))
        if event_obj["instruction_sha256"] != expected_sha:
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="REJECTED_SHA256_MISMATCH",
                    reason="instruction_sha256 giữa event và queue không khớp",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=True,
            )

        blob_at_head = self.git.cat_file_blob(ctrl_head, instruction_file)
        blob_at_ctrl = self.git.cat_file_blob(declared_ctrl_commit, instruction_file)
        if blob_at_head is None or blob_at_ctrl is None:
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="REJECTED_MISSING_INSTRUCTION_BLOB",
                    reason=f"Không đọc được blob {instruction_file}",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=True,
            )

        actual_head_sha = hashlib.sha256(blob_at_head).hexdigest()
        actual_ctrl_sha = hashlib.sha256(blob_at_ctrl).hexdigest()
        if actual_head_sha != expected_sha or actual_ctrl_sha != expected_sha:
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="REJECTED_SHA256_MISMATCH",
                    reason=(
                        f"Raw blob SHA-256 không khớp (expected={expected_sha}, "
                        f"ctrl={actual_ctrl_sha}, head={actual_head_sha})"
                    ),
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=True,
            )

        # Bước 7: Xác minh phê duyệt độc lập (F01 + F05)
        approved, approval_reason, approval_obj = self._find_independent_approval(
            ctrl_head=ctrl_head,
            task_id=task_id,
            control_commit=declared_ctrl_commit,
            instruction_sha256=expected_sha,
            preferred_path=event_obj.get("approval_file"),
            revision_id=revision_id,
            base_review_commit=base_review_commit,
        )
        if not approved:
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="REJECTED_MISSING_APPROVAL",
                    reason=f"Thiếu phê duyệt độc lập hợp lệ: {approval_reason}",
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=True,
            )

        # Bước 8: Kiểm tra target_branch trên remote (initial phải chưa tồn tại; revision phải khớp base_review_commit)
        try:
            remote_head = self.git.remote_branch_head(target_branch)
        except NetworkUnavailableError as exc:
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="DEFERRED_NETWORK_ERROR",
                    reason=str(exc),
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=False,
            )

        if is_revision:
            if remote_head is None:
                return self._finalize(
                    DispatchOutcome(
                        event_id=event_id,
                        task_id=task_id,
                        decision="REJECTED_REVISION_MISSING_BRANCH",
                        reason=f"Nhánh đích {target_branch} chưa tồn tại trên remote cho revision {revision_id}",
                        control_commit=ctrl_head,
                        dry_run=dry_run,
                    ),
                    consume_ledger=True,
                )
            if remote_head != base_review_commit:
                return self._finalize(
                    DispatchOutcome(
                        event_id=event_id,
                        task_id=task_id,
                        decision="REJECTED_REVISION_REMOTE_HEAD_MISMATCH",
                        reason=f"Remote HEAD ({remote_head}) không khớp base_review_commit ({base_review_commit})",
                        control_commit=ctrl_head,
                        dry_run=dry_run,
                    ),
                    consume_ledger=True,
                )
        else:
            if remote_head is not None:
                return self._finalize(
                    DispatchOutcome(
                        event_id=event_id,
                        task_id=task_id,
                        decision="BLOCKED_EXISTING_TARGET_BRANCH",
                        reason=f"Nhánh đích {target_branch} đã tồn tại trên remote; dừng theo claim_policy",
                        control_commit=ctrl_head,
                        dry_run=dry_run,
                    ),
                    consume_ledger=True,
                )

        # Bước 9: Chiếm execution lock dùng chung (Req 7, 8 & Cron shared lock)
        rev_tag = f"-{revision_id.lower()}" if revision_id else ""
        execution_id = f"exec-{task_id.lower()}{rev_tag}-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        try:
            self.lock.acquire(
                event_id=event_id,
                task_id=task_id,
                execution_id=execution_id,
                owner_kind="event_dispatcher",
            )
        except LockHeldError as exc:
            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="SKIPPED_LOCKED",
                    reason=str(exc),
                    control_commit=ctrl_head,
                    dry_run=dry_run,
                ),
                consume_ledger=False,
            )

        try:
            worker_prompt = build_static_worker_prompt(
                task_id=task_id,
                control_commit=declared_ctrl_commit,
                instruction_file=instruction_file,
                instruction_sha256=expected_sha,
                target_branch=target_branch,
                base_commit=base_commit,
                revision_id=revision_id,
                base_review_commit=base_review_commit,
            )
            dispatch_ctx = {
                "event_id": event_id,
                "event_type": event_type,
                "task_id": task_id,
                "revision_id": revision_id,
                "base_review_commit": base_review_commit,
                "execution_id": execution_id,
                "control_commit": declared_ctrl_commit,
                "control_head": ctrl_head,
                "instruction_file": instruction_file,
                "instruction_sha256": expected_sha,
                "base_commit": base_commit,
                "target_branch": target_branch,
                "status_file": f".agents/status/{task_id}.json",
                "report_file": f".agents/reports/{task_id}_REPORT.md",
                "approval_verification": approval_reason,
                "approved_by": approval_obj.get("approved_by") if approval_obj else "",
                "worker_prompt": worker_prompt,
                "stale_lock_recovered": self.lock.recovered_stale_lock is not None,
            }

            # F03: dry-run tuyệt đối không tiêu thụ event_id vào EventLedger
            if dry_run or self.executor is None:
                return self._finalize(
                    DispatchOutcome(
                        event_id=event_id,
                        task_id=task_id,
                        decision="VERIFIED_DRY_RUN",
                        reason="Vượt qua toàn bộ kiểm tra bảo mật & phê duyệt (dry-run, không tiêu thụ event_id)",
                        control_commit=declared_ctrl_commit,
                        execution_id=execution_id,
                        dry_run=True,
                        details=dispatch_ctx,
                    ),
                    consume_ledger=False,
                )

            exec_result = self.executor(dispatch_ctx)
            exec_ok = isinstance(exec_result, dict) and exec_result.get("ok") is True
            if not exec_ok:
                err_reason = (
                    str(exec_result.get("reason") or exec_result.get("summary") or "executor_failed")
                    if isinstance(exec_result, dict)
                    else "executor_returned_non_dict"
                )
                return self._finalize(
                    DispatchOutcome(
                        event_id=event_id,
                        task_id=task_id,
                        decision="EXECUTION_FAILED",
                        reason=err_reason,
                        control_commit=declared_ctrl_commit,
                        execution_id=execution_id,
                        dry_run=False,
                        details={
                            "approval": approval_reason,
                            "executor_result": exec_result,
                            "stale_lock_recovered": self.lock.recovered_stale_lock is not None,
                        },
                    ),
                    consume_ledger=True,
                )

            # F04: Fetch remote và xác minh đầy đủ status, report, target commit, execution_id, REVIEW_READY
            verified_ok, verify_reason, verify_details = self.verify_remote_review_delivery(
                task_id=task_id,
                execution_id=execution_id,
                target_branch=target_branch,
                revision_id=revision_id,
                base_review_commit=base_review_commit,
            )
            if not verified_ok:
                return self._finalize(
                    DispatchOutcome(
                        event_id=event_id,
                        task_id=task_id,
                        decision="EXECUTION_VERIFICATION_FAILED",
                        reason=f"F04 xác minh đầu ra remote thất bại: {verify_reason}",
                        control_commit=declared_ctrl_commit,
                        execution_id=execution_id,
                        dry_run=False,
                        details={
                            "approval": approval_reason,
                            "executor_result": exec_result,
                            "verification_reason": verify_reason,
                            "stale_lock_recovered": self.lock.recovered_stale_lock is not None,
                        },
                    ),
                    consume_ledger=True,
                )

            return self._finalize(
                DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="DISPATCHED_REVIEW_READY",
                    reason=f"Thực thi thành công và đã xác minh đầy đủ đầu ra remote ({verify_details['review_ready_event']})",
                    control_commit=declared_ctrl_commit,
                    execution_id=execution_id,
                    dry_run=False,
                    details={
                        "approval": approval_reason,
                        "executor_result": exec_result,
                        "remote_verification": verify_details,
                        "stale_lock_recovered": self.lock.recovered_stale_lock is not None,
                    },
                ),
                consume_ledger=True,
            )
        finally:
            self.lock.release()

    def scan_and_dispatch(self, *, fetch: bool = True, dry_run: bool = False) -> list[DispatchOutcome]:
        """Quét toàn bộ .agents/events/*.json trên control branch và xử lý tối đa 1 task."""
        if fetch:
            try:
                self.git.fetch_control(ALLOWED_CONTROL_BRANCH)
            except NetworkUnavailableError as exc:
                return [
                    self._finalize(
                        DispatchOutcome(
                            event_id="scan",
                            task_id="",
                            decision="DEFERRED_NETWORK_ERROR",
                            reason=str(exc),
                            dry_run=dry_run,
                        ),
                        consume_ledger=False,
                    )
                ]

        ctrl_head = self.git.rev_parse(self.control_ref)
        event_paths = [
            p for p in self.git.list_tree_paths(ctrl_head, ".agents/events") if p.endswith(".json")
        ]
        outcomes: list[DispatchOutcome] = []
        for path in event_paths:
            res = self.process_event_file(path, fetch=False, dry_run=dry_run)
            outcomes.append(res)
            if res.decision in ("DISPATCHED_REVIEW_READY", "VERIFIED_DRY_RUN"):
                break
        return outcomes


def publish_review_ready(
    *,
    control_repo_dir: Path,
    task_id: str,
    status_payload: dict[str, Any],
    report_markdown: str,
    target_branch: str,
    target_head_commit: str,
    control_commit: str,
    instruction_sha256: str,
    execution_id: str,
    revision_id: str = "",
    push: bool = False,
) -> dict[str, Path]:
    """Ghi status REVIEW, report và phát sự kiện REVIEW_READY trên nhánh điều phối (Req 11 & F05)."""
    if not TASK_ID_RE.match(task_id):
        raise ValueError(f"task_id không hợp lệ: {task_id}")
    if status_payload.get("status") != "REVIEW":
        raise SecurityViolationError("publish_review_ready chỉ được ghi trạng thái REVIEW")
    if not report_markdown.strip():
        raise ValueError("report_markdown không được để trống")

    repo = control_repo_dir.resolve()
    status_rel = f".agents/status/{task_id}.json"
    report_rel = f".agents/reports/{task_id}_REPORT.md"

    enriched_status = dict(status_payload)
    enriched_status.setdefault("report_file", report_rel)
    enriched_status.setdefault("auto_merge", False)
    enriched_status.setdefault("self_approved", False)
    if revision_id:
        enriched_status["revision_id"] = revision_id
        completed = list(enriched_status.get("completed_revisions") or [])
        if revision_id not in completed:
            completed.append(revision_id)
        enriched_status["completed_revisions"] = completed

    event_payload = build_review_ready_event(
        task_id=task_id,
        execution_id=execution_id,
        control_commit=control_commit,
        target_branch=target_branch,
        target_head_commit=target_head_commit,
        instruction_sha256=instruction_sha256,
        status_file=status_rel,
        report_file=report_rel,
        revision_id=revision_id,
    )
    event_rel = f".agents/events/{event_payload['event_id']}.json"

    status_abs = repo / status_rel
    report_abs = repo / report_rel
    event_abs = repo / event_rel

    _atomic_write_json(status_abs, enriched_status)
    report_abs.parent.mkdir(parents=True, exist_ok=True)
    report_abs.write_text(report_markdown, encoding="utf-8", newline="\n")
    _atomic_write_json(event_abs, event_payload)

    if push:
        git_client = GitControlClient(repo)
        add_proc = git_client._run(["add", status_rel, report_rel, event_rel])
        if add_proc.returncode != 0:
            raise OrchestrationError(f"git add thất bại: {add_proc.stderr.strip()}")
        msg = f"chore(orchestration): deliver {task_id} REVIEW status, report and REVIEW_READY event"
        commit_proc = git_client._run(["commit", "-m", msg])
        if commit_proc.returncode != 0:
            raise OrchestrationError(f"git commit thất bại: {commit_proc.stderr.strip()}")
        git_client.non_force_push_control(ALLOWED_CONTROL_BRANCH)

    return {
        "status_file": status_abs,
        "report_file": report_abs,
        "event_file": event_abs,
    }


def _find_agy_binary(explicit_path: str | None = None) -> str | None:
    if explicit_path and Path(explicit_path).is_file():
        return str(Path(explicit_path).resolve())
    found = shutil.which("agy")
    if found:
        return found
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        candidate = Path(local_app) / "agy" / "bin" / "agy.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def _handle_lock_cli(args: argparse.Namespace) -> int:
    """Giao diện khóa dùng chung cho cron 15 phút fallback (Req II)."""
    lock = ExecutionLock(
        lock_file=Path(args.state_dir).resolve() / "locks" / "orchestration.lock",
        stale_archive_dir=Path(args.state_dir).resolve() / "logs" / "stale_locks",
    )
    if args.lock_action == "status":
        info = lock.read_existing()
        print(json.dumps({"locked": info is not None, "lock": info}, indent=2, ensure_ascii=False))
        return 0
    if args.lock_action == "acquire":
        if not args.lock_task_id or not args.lock_execution_id:
            sys.stderr.write("Error: acquire cần --lock-task-id và --lock-execution-id\n")
            return 2
        try:
            payload = lock.acquire(
                event_id=args.lock_event_id or f"cron-{args.lock_task_id.lower()}",
                task_id=args.lock_task_id,
                execution_id=args.lock_execution_id,
                owner_kind=args.lock_owner_kind,
            )
            print(json.dumps({"acquired": True, "lock": payload}, indent=2, ensure_ascii=False))
            return 0
        except LockHeldError as exc:
            print(json.dumps({"acquired": False, "reason": str(exc)}, indent=2, ensure_ascii=False))
            return 3
    if args.lock_action == "release":
        released = lock.release(execution_id=args.lock_execution_id or None)
        print(json.dumps({"released": released}, indent=2, ensure_ascii=False))
        return 0 if released else 1
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="ORCH-01 R02 Event-Driven Agent Orchestration Dispatcher"
    )
    parser.add_argument("--control-repo", default="", help="Đường dẫn repo/worktree control")
    parser.add_argument("--state-dir", required=True, help="Thư mục lưu state/lock/log cách ly")
    parser.add_argument("--policy-file", default="", help="Đường dẫn approvals.json cục bộ (tùy chọn)")
    parser.add_argument("--event-file", default="", help="Đường dẫn tương đối .agents/events/*.json")
    parser.add_argument("--control-ref", default="origin/control/agent-orchestration")
    parser.add_argument("--no-fetch", action="store_true", help="Không gọi git fetch trước khi đọc")
    parser.add_argument("--dry-run", action="store_true", help="Chỉ xác minh, không chạy agy -p và không ghi ledger")
    parser.add_argument("--agy-bin", default="", help="Đường dẫn rõ ràng tới agy.exe")
    parser.add_argument("--workdir", default="", help="Thư mục làm việc cho agy -p")
    # F06: Fail-closed isolation & clean dispatcher code verification
    parser.add_argument("--require-isolated", action="store_true", help="Fail closed nếu thiếu điều kiện cách ly")
    parser.add_argument("--dispatcher-root", default="", help="Thư mục mã dispatcher cần kiểm tra sạch")
    parser.add_argument("--expected-dispatcher-commit", default="", help="Commit SHA đã xác minh của dispatcher")
    # Shared lock CLI cho cron 15 phút fallback
    parser.add_argument("--lock-action", choices=["status", "acquire", "release"], default="")
    parser.add_argument("--lock-task-id", default="")
    parser.add_argument("--lock-event-id", default="")
    parser.add_argument("--lock-execution-id", default="")
    parser.add_argument("--lock-owner-kind", default="cron_fallback")
    args = parser.parse_args(argv)

    if args.lock_action:
        return _handle_lock_cli(args)

    if not args.control_repo:
        sys.stderr.write("Error: thiếu --control-repo\n")
        return 2

    # F06: Kiểm tra cách ly & worktree dispatcher sạch trước khi xử lý bất kỳ sự kiện nào
    if args.require_isolated:
        iso_ok, iso_reason = verify_runner_isolation()
        if not iso_ok:
            sys.stderr.write(f"Security halt (F06 isolation): {iso_reason}\n")
            return 4

    if args.dispatcher_root:
        clean_ok, clean_reason = verify_clean_dispatcher_tree(
            Path(args.dispatcher_root),
            expected_commit=args.expected_dispatcher_commit,
        )
        if not clean_ok:
            sys.stderr.write(f"Security halt (F06 dispatcher tree): {clean_reason}\n")
            return 4

    policy_path = Path(args.policy_file) if args.policy_file else None
    policy = load_trust_policy(policy_path)
    git_client = GitControlClient(Path(args.control_repo))

    executor = None
    if not args.dry_run:
        agy_bin = _find_agy_binary(args.agy_bin or None)
        if not agy_bin:
            sys.stderr.write("Error: không tìm thấy Antigravity CLI (agy).\n")
            return 2
        workdir = Path(args.workdir) if args.workdir else Path(args.control_repo)

        def _run_agy(ctx: dict[str, Any]) -> dict[str, Any]:
            return invoke_agy_headless(agy_bin, ctx["worker_prompt"], cwd=workdir)

        executor = _run_agy

    dispatcher = EventDispatcher(
        git_client=git_client,
        state_dir=Path(args.state_dir),
        policy=policy,
        executor=executor,
        control_ref=args.control_ref,
    )

    if args.event_file:
        outcomes = [
            dispatcher.process_event_file(
                args.event_file,
                fetch=not args.no_fetch,
                dry_run=args.dry_run,
            )
        ]
    else:
        outcomes = dispatcher.scan_and_dispatch(
            fetch=not args.no_fetch,
            dry_run=args.dry_run,
        )

    print(json.dumps([o.to_dict() for o in outcomes], indent=2, ensure_ascii=False))
    if any(
        o.decision in ("DEFERRED_NETWORK_ERROR", "EXECUTION_FAILED", "EXECUTION_VERIFICATION_FAILED")
        for o in outcomes
    ):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
