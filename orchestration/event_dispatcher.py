"""Event-Driven Agent Orchestration Dispatcher cho longnh59/ew_model (ORCH-01).

Thiết kế theo nguyên tắc fail-closed:
- Theo dõi nhánh control/agent-orchestration (đọc trực tiếp từ Git blob, không tin working tree).
- Nhận sự kiện từ .agents/events/ và phê duyệt độc lập từ .agents/approvals/.
- Xác minh nguồn phát (Git author/committer/gpgsig + issuer), task_id, SHA-256 raw blob,
  control_commit và phê duyệt độc lập trước khi claim hoặc thực thi.
- Tuyệt đối không thực thi trực tiếp câu lệnh từ event payload.
- Đọc .agents/status/<TASK_ID>.json trước .agents/queue/tasks.json; không chạy lại task REVIEW.
- Chống xử lý trùng bằng event_id ledger và global execution lock (tối đa 1 task đồng thời).
- Không auto-merge, không tự phê duyệt, không truy cập production, không bỏ qua quyền CLI.
- Giữ cron 15 phút (ew-model-github-task-watcher) làm fallback độc lập.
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

INBOUND_EVENT_TYPES = frozenset({"TASK_DISPATCH", "TASK_READY", "APPROVAL_GRANTED"})
OUTBOUND_EVENT_TYPES = frozenset({"REVIEW_READY"})

# Các trạng thái không cho phép khởi chạy lại (status-before-queue)
NON_RUNNABLE_STATUSES = frozenset(
    {"CLAIMED", "RUNNING", "TESTING", "REVIEW", "BLOCKED", "DONE", "APPROVED"}
)
ACTIVE_STATUSES = frozenset({"CLAIMED", "RUNNING", "TESTING"})

# Regex chặt chống path traversal và shell injection
EVENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,95}$")
TASK_ID_RE = re.compile(r"^[A-Z][A-Z0-9_-]{1,63}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
COMMIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
TARGET_BRANCH_RE = re.compile(r"^feat/[a-z0-9][a-z0-9._/-]{1,95}$")
INSTRUCTION_FILE_RE = re.compile(r"^\.agents/tasks/[A-Za-z0-9._-]+\.md$")

# Các trường cấm xuất hiện trong event/approval payload (Req 6: không thực thi lệnh từ payload)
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

# Các khóa hợp lệ cho event payload đầu vào (allowlist nghiêm ngặt)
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

# Các nguồn phát được phép cho sự kiện kích hoạt
ALLOWED_EVENT_SOURCES = frozenset(
    {"gpt-chief-architect", "repository-owner", "github-control-plane"}
)

# Danh tính không được tự phê duyệt (Req 5 & 12: phê duyệt độc lập)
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

# Cờ CLI bị cấm tuyệt đối (Req 12: không bỏ qua quyền CLI)
FORBIDDEN_CLI_FLAGS = frozenset(
    {
        "--dangerously-skip-permissions",
        "--skip-permissions",
        "--no-permissions",
        "--allow-all-tools",
        "--yolo",
    }
)

# Tiền tố biến môi trường nhạy cảm / production bị lọc trước khi gọi subprocess (Req 12)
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
)

DEFAULT_TRUSTED_SOURCE_ANCHOR = {
    "allowed_author_emails": [
        "96105590+longnh59@users.noreply.github.com",
        "longnh59@users.noreply.github.com",
    ],
    "allowed_committer_emails": [
        "noreply@github.com",
        "96105590+longnh59@users.noreply.github.com",
    ],
    "require_commit_signature_header": True,
}


class OrchestrationError(Exception):
    """Lỗi nền cho bộ điều phối sự kiện."""


class SecurityViolationError(OrchestrationError):
    """Vi phạm chính sách bảo mật (cờ CLI cấm, payload độc hại, truy cập trái phép)."""


class NetworkUnavailableError(OrchestrationError):
    """Mất kết nối hoặc lỗi mạng khi đồng bộ Git với origin."""


class LockHeldError(OrchestrationError):
    """Không thể chiếm khóa vì đang có tác vụ khác chạy đồng thời."""


@dataclass(frozen=True)
class CommitMetadata:
    """Thông tin xác thực rút trích từ raw Git commit object."""

    sha: str
    author_email: str
    committer_email: str
    has_gpgsig: bool


@dataclass
class DispatchOutcome:
    """Kết quả xử lý một sự kiện điều phối."""

    event_id: str
    task_id: str
    decision: str
    reason: str
    control_commit: str = ""
    execution_id: str = ""
    recorded_in_ledger: bool = True
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "task_id": self.task_id,
            "decision": self.decision,
            "reason": self.reason,
            "control_commit": self.control_commit,
            "execution_id": self.execution_id,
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


def sanitize_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Lọc bỏ biến môi trường production/secret để bảo vệ vùng cách ly (Req 12)."""
    source = dict(os.environ if base_env is None else base_env)
    clean: dict[str, str] = {}
    for key, val in source.items():
        upper = key.upper()
        if any(upper.startswith(prefix) for prefix in SCRUBBED_ENV_PREFIXES):
            continue
        if upper.endswith("_SECRET") or upper.endswith("_PASSWORD") or upper.endswith("_API_KEY"):
            continue
        clean[key] = val
    clean["EW_ORCH_ISOLATED"] = "1"
    clean["EW_PRODUCTION_ACCESS"] = "0"
    return clean


def _is_pid_alive(pid: int) -> bool:
    """Kiểm tra tiến trình PID có còn sống trên máy hiện tại hay không."""
    if pid <= 0:
        return False
    if os.name == "nt":
        # PROCESS_QUERY_LIMITED_INFORMATION = 0x1000, STILL_ACTIVE = 259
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
    """Khóa thực thi toàn cục trên đĩa đảm bảo chỉ 1 task chạy đồng thời (Req 7 & 8).

    Hỗ trợ phục hồi an toàn sau runner restart nếu PID cũ trên cùng máy đã chết
    hoặc lease đã hết hạn.
    """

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

    def _read_existing(self) -> dict[str, Any] | None:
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

    def acquire(self, event_id: str, task_id: str, execution_id: str) -> dict[str, Any]:
        """Chiếm khóa độc quyền bằng cờ O_CREAT | O_EXCL."""
        self.lock_file.parent.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        payload = {
            "schema_version": SCHEMA_VERSION,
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
                existing = self._read_existing()
                stale, reason = self._is_stale(existing)
                if stale and attempt == 0:
                    self._archive_stale(existing, reason)
                    try:
                        self.lock_file.unlink()
                    except FileNotFoundError:
                        pass
                    continue
                holder = existing.get("execution_id") if isinstance(existing, dict) else "unknown"
                raise LockHeldError(
                    f"Execution lock đang bị giữ bởi {holder} ({reason})"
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

    def release(self) -> None:
        """Giải phóng khóa nếu tiến trình hiện tại là chủ sở hữu."""
        if not self._acquired:
            return
        try:
            existing = self._read_existing()
            if existing is None or existing.get("pid") == os.getpid():
                self.lock_file.unlink(missing_ok=True)
        finally:
            self._acquired = False


class EventLedger:
    """Sổ chống xử lý trùng theo event_id, bền vững qua runner restart (Req 8 & 13)."""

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


class GitControlClient:
    """Giao tiếp Git an toàn, chỉ đọc từ blob và cấm tuyệt đối force/main push."""

    def __init__(self, repo_dir: Path, remote_name: str = "origin", timeout_seconds: int = 30) -> None:
        self.repo_dir = repo_dir.resolve()
        self.remote_name = remote_name
        self.timeout_seconds = timeout_seconds

    def _run(self, args: list[str], text: bool = True) -> subprocess.CompletedProcess[Any]:
        cmd = ["git", "-C", str(self.repo_dir), *args]
        try:
            return subprocess.run(
                cmd,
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

    def remote_branch_exists(self, branch_name: str) -> bool:
        proc = self._run(["ls-remote", "--heads", self.remote_name, branch_name])
        if proc.returncode != 0:
            raise NetworkUnavailableError(
                f"git ls-remote thất bại cho {branch_name}: {proc.stderr.strip()}"
            )
        return bool(proc.stdout.strip())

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
        """Phân tích author, committer và gpgsig trực tiếp từ raw Git commit object."""
        sha = self.rev_parse(rev)
        proc = self._run(["cat-file", "-p", sha])
        if proc.returncode != 0:
            raise OrchestrationError(f"Không đọc được commit object {sha}: {proc.stderr.strip()}")
        author_email = ""
        committer_email = ""
        has_gpgsig = False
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
            elif line.startswith("gpgsig "):
                has_gpgsig = True
        return CommitMetadata(
            sha=sha,
            author_email=author_email,
            committer_email=committer_email,
            has_gpgsig=has_gpgsig,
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
            anchor["require_commit_signature_header"] = bool(
                t.get("require_commit_signature_header", True)
            )
        if isinstance(data.get("approvals"), list):
            local_approvals = [item for item in data["approvals"] if isinstance(item, dict)]
    return {
        "trusted_source_anchor": anchor,
        "local_approvals": local_approvals,
    }


def verify_commit_trusted(meta: CommitMetadata, anchor: dict[str, Any]) -> tuple[bool, str]:
    """Xác minh danh tính commit theo trusted_source_anchor (author, committer, gpgsig)."""
    allowed_authors = {e.lower() for e in anchor.get("allowed_author_emails", [])}
    allowed_committers = {e.lower() for e in anchor.get("allowed_committer_emails", [])}
    require_sig = bool(anchor.get("require_commit_signature_header", True))

    if meta.author_email.lower() not in allowed_authors:
        return False, f"author_not_trusted:{meta.author_email}"
    if meta.committer_email.lower() not in allowed_committers:
        return False, f"committer_not_trusted:{meta.committer_email}"
    if require_sig and not meta.has_gpgsig:
        return False, "missing_commit_signature_gpgsig"
    return True, "ok"


def validate_event_payload(payload: Any) -> tuple[bool, str]:
    """Kiểm tra chặt schema event payload và chặn tuyệt đối các khóa thực thi lệnh (Req 6)."""
    if not isinstance(payload, dict):
        return False, "event_not_json_object"

    # Quét đệ quy để chắc chắn không có khóa thực thi lệnh ở bất kỳ cấp lồng nào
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
) -> str:
    """Tạo prompt tĩnh cố định chỉ chứa định danh đã kiểm chứng (Req 6).

    Tuyệt đối không chèn văn bản tự do hay câu lệnh từ event payload.
    """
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

    return (
        f"Execute verified task {task_id} for repository {ALLOWED_REPOSITORY}.\n"
        f"- Control branch: {ALLOWED_CONTROL_BRANCH}\n"
        f"- Verified control_commit: {control_commit}\n"
        f"- Verified instruction_file: {instruction_file}\n"
        f"- Verified instruction_sha256: {instruction_sha256}\n"
        f"- Base commit: {base_commit}\n"
        f"- Target branch: {target_branch}\n"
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
    # Kiểm tra kép lần cuối trên toàn bộ argv
    for token in cmd:
        low = token.split("=", 1)[0].strip().lower()
        if low in FORBIDDEN_CLI_FLAGS or "dangerously-skip-permissions" in low:
            raise SecurityViolationError(f"Phát hiện cờ CLI bị cấm: {token}")
    return cmd


def invoke_agy_headless(
    agy_binary: str,
    prompt: str,
    *,
    cwd: Path,
    timeout_seconds: int = 1800,
    extra_flags: list[str] | None = None,
) -> dict[str, Any]:
    """Chạy `agy -p` trong môi trường biến đã làm sạch (không có secret production)."""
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
    parsed: dict[str, Any] = {}
    if proc.stdout.strip():
        try:
            obj = json.loads(proc.stdout.strip())
            if isinstance(obj, dict):
                parsed = obj
        except json.JSONDecodeError:
            parsed = {"raw_stdout": proc.stdout.strip()}
    return {
        "returncode": proc.returncode,
        "parsed": parsed,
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
    emitted_at: str | None = None,
) -> dict[str, Any]:
    """Tạo payload sự kiện REVIEW_READY chuẩn khi task hoàn tất và dừng tại REVIEW (Req 11)."""
    ts = emitted_at or utc_now_iso()
    compact_ts = re.sub(r"[^0-9]", "", ts)[:14]
    event_id = f"evt-{task_id.lower()}-review-ready-{compact_ts}"
    return {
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


class EventDispatcher:
    """Bộ điều phối sự kiện chính cho nhánh control/agent-orchestration."""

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
        self.ledger = EventLedger(self.state_dir / "processed_events.json")
        self.lock = ExecutionLock(
            lock_file=self.state_dir / "locks" / "orchestration.lock",
            stale_archive_dir=self.state_dir / "logs" / "stale_locks",
            lease_seconds=lease_seconds,
        )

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
        ctrl_head: str,
        task_id: str,
        control_commit: str,
        instruction_sha256: str,
        preferred_path: str | None = None,
    ) -> tuple[bool, str, dict[str, Any] | None]:
        """Xác minh phê duyệt độc lập từ .agents/approvals/ (và commit nguồn tin cậy)."""
        anchor = self.policy["trusted_source_anchor"]
        candidate_paths: list[str] = []
        if preferred_path and preferred_path.startswith(".agents/approvals/") and preferred_path.endswith(".json"):
            candidate_paths.append(preferred_path)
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

            # Kiểm tra nguồn commit của chính tệp phê duyệt (chống tự tạo phê duyệt)
            try:
                app_commit_sha = self.git.last_commit_touching(ctrl_head, path)
                app_meta = self.git.commit_metadata(app_commit_sha)
            except OrchestrationError as exc:
                rejection_reasons.append(f"{path}:commit_lookup_failed:{exc}")
                continue

            trusted, trust_reason = verify_commit_trusted(app_meta, anchor)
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

            return True, f"verified_git_approval:{path}@{app_commit_sha}", approval

        # Fallback: kiểm tra local owner approvals.json nếu chủ sở hữu đã ký cục bộ
        for local_item in self.policy.get("local_approvals", []):
            if local_item.get("task_id") != task_id:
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

    def process_event_file(
        self,
        event_rel_path: str,
        *,
        fetch: bool = True,
        dry_run: bool = False,
    ) -> DispatchOutcome:
        """Xử lý một tệp sự kiện trên nhánh control/agent-orchestration."""
        if not event_rel_path.startswith(".agents/events/") or not event_rel_path.endswith(".json"):
            return DispatchOutcome(
                event_id="invalid",
                task_id="",
                decision="REJECTED_INVALID_PATH",
                reason=f"Đường dẫn sự kiện ngoài .agents/events/*.json: {event_rel_path}",
                recorded_in_ledger=False,
            )

        # Bước 0: Đồng bộ remote (nếu mất mạng -> trì hoãn, KHÔNG đánh dấu đã xử lý)
        if fetch:
            try:
                self.git.fetch_control(ALLOWED_CONTROL_BRANCH)
            except NetworkUnavailableError as exc:
                return DispatchOutcome(
                    event_id=Path(event_rel_path).stem,
                    task_id="",
                    decision="DEFERRED_NETWORK_ERROR",
                    reason=str(exc),
                    recorded_in_ledger=False,
                )

        ctrl_head = self.git.rev_parse(self.control_ref)
        event_obj = self._read_json_blob(ctrl_head, event_rel_path)
        if event_obj is None:
            return DispatchOutcome(
                event_id=Path(event_rel_path).stem,
                task_id="",
                decision="REJECTED_MISSING_EVENT",
                reason=f"Không tìm thấy {event_rel_path} tại {ctrl_head}",
                control_commit=ctrl_head,
                recorded_in_ledger=False,
            )

        # Bước 1: Kiểm tra schema & cấm khóa thực thi lệnh (Req 6)
        valid, reason = validate_event_payload(event_obj)
        event_id = str(event_obj.get("event_id") or Path(event_rel_path).stem)
        task_id = str(event_obj.get("task_id") or "")
        if not valid:
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="REJECTED_INVALID_EVENT",
                reason=reason,
                control_commit=ctrl_head,
            )
            if EVENT_ID_RE.match(event_id):
                self.ledger.record(outcome)
            else:
                outcome.recorded_in_ledger = False
            return outcome

        # Bỏ qua sự kiện đầu ra (ví dụ REVIEW_READY) để tránh vòng lặp tự kích hoạt
        if reason == "outbound_event":
            return DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="IGNORED_OUTBOUND_EVENT",
                reason=f"Bỏ qua sự kiện đầu ra {event_obj.get('event_type')}",
                control_commit=ctrl_head,
                recorded_in_ledger=False,
            )

        # Bước 2: Chống xử lý trùng theo event_id (Req 8)
        prior = self.ledger.has_event(event_id)
        if prior is not None:
            return DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="SKIPPED_DUPLICATE_EVENT",
                reason=f"event_id đã được xử lý trước đó ({prior.get('decision')} lúc {prior.get('processed_at')})",
                control_commit=ctrl_head,
                recorded_in_ledger=False,
                details={"prior": prior},
            )

        # Bước 3: Kiểm tra nguồn phát commit tạo tệp sự kiện (Req 5)
        anchor = self.policy["trusted_source_anchor"]
        event_commit_sha = self.git.last_commit_touching(ctrl_head, event_rel_path)
        event_commit_meta = self.git.commit_metadata(event_commit_sha)
        trusted, trust_reason = verify_commit_trusted(event_commit_meta, anchor)
        if not trusted:
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="REJECTED_UNTRUSTED_SOURCE",
                reason=f"Commit sự kiện {event_commit_sha} không vượt qua kiểm tra nguồn tin cậy: {trust_reason}",
                control_commit=ctrl_head,
            )
            self.ledger.record(outcome)
            return outcome

        # Kiểm tra control_commit mà sự kiện tham chiếu cũng thuộc lịch sử và tin cậy
        declared_ctrl_commit = event_obj["control_commit"]
        try:
            declared_meta = self.git.commit_metadata(declared_ctrl_commit)
        except OrchestrationError as exc:
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="REJECTED_INVALID_CONTROL_COMMIT",
                reason=str(exc),
                control_commit=ctrl_head,
            )
            self.ledger.record(outcome)
            return outcome

        if not self.git.is_ancestor(declared_ctrl_commit, ctrl_head):
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="REJECTED_CONTROL_COMMIT_NOT_ANCESTOR",
                reason=f"control_commit {declared_ctrl_commit} không thuộc lịch sử {ctrl_head}",
                control_commit=ctrl_head,
            )
            self.ledger.record(outcome)
            return outcome

        ctrl_trusted, ctrl_trust_reason = verify_commit_trusted(declared_meta, anchor)
        if not ctrl_trusted:
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="REJECTED_UNTRUSTED_CONTROL_COMMIT",
                reason=f"control_commit {declared_ctrl_commit} không tin cậy: {ctrl_trust_reason}",
                control_commit=ctrl_head,
            )
            self.ledger.record(outcome)
            return outcome

        # Bước 4: ĐỌC STATUS TRƯỚC QUEUE — Không bao giờ chạy lại task REVIEW/CLAIMED/... (Req 9)
        status_path = f".agents/status/{task_id}.json"
        existing_status = self._read_json_blob(ctrl_head, status_path)
        if existing_status is not None:
            st = str(existing_status.get("status", "")).upper()
            if st in NON_RUNNABLE_STATUSES:
                outcome = DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision=f"SKIPPED_STATUS_{st}",
                    reason=f"Status hiện tại của {task_id} là {st}; đọc status trước queue nên dừng ngay",
                    control_commit=ctrl_head,
                )
                self.ledger.record(outcome)
                return outcome

        # Kiểm tra không có task nào khác đang chạy trên control branch (Req 7)
        active_other = self._find_any_active_task(ctrl_head)
        if active_other is not None:
            return DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="DEFERRED_ANOTHER_TASK_ACTIVE",
                reason=f"Đang có tác vụ hoạt động ({active_other}); chỉ cho phép tối đa 1 tác vụ đồng thời",
                control_commit=ctrl_head,
                recorded_in_ledger=False,
            )

        # Bước 5: Đọc queue (.agents/queue/tasks.json) tại ctrl_head
        queue_obj = self._read_json_blob(ctrl_head, ".agents/queue/tasks.json")
        if queue_obj is None:
            return DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="REJECTED_MISSING_QUEUE",
                reason="Không tìm thấy .agents/queue/tasks.json trên control branch",
                control_commit=ctrl_head,
                recorded_in_ledger=False,
            )

        if (
            queue_obj.get("repository") != ALLOWED_REPOSITORY
            or queue_obj.get("control_branch") != ALLOWED_CONTROL_BRANCH
            or int(queue_obj.get("max_concurrent_tasks", 0)) != 1
        ):
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="REJECTED_QUEUE_POLICY_MISMATCH",
                reason="Queue repository/control_branch/max_concurrent_tasks không khớp chính sách",
                control_commit=ctrl_head,
            )
            self.ledger.record(outcome)
            return outcome

        queue_task = None
        for item in queue_obj.get("tasks", []):
            if isinstance(item, dict) and item.get("task_id") == task_id:
                queue_task = item
                break

        if queue_task is None:
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="REJECTED_TASK_NOT_IN_QUEUE",
                reason=f"task_id {task_id} không tồn tại trong .agents/queue/tasks.json",
                control_commit=ctrl_head,
            )
            self.ledger.record(outcome)
            return outcome

        # Kiểm tra các ràng buộc an toàn trên mục queue (Req 12)
        if queue_task.get("status") != "READY":
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="SKIPPED_QUEUE_NOT_READY",
                reason=f"Trạng thái trong queue là {queue_task.get('status')}, không phải READY",
                control_commit=ctrl_head,
            )
            self.ledger.record(outcome)
            return outcome

        if (
            queue_task.get("assigned_to") != ALLOWED_ASSIGNEE
            or queue_task.get("stop_at") != REQUIRED_STOP_AT
            or queue_task.get("auto_merge") is not False
            or queue_task.get("production_access") is not False
        ):
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="REJECTED_UNSAFE_TASK_POLICY",
                reason="Task vi phạm ràng buộc an toàn (assigned_to/stop_at/auto_merge/production_access)",
                control_commit=ctrl_head,
            )
            self.ledger.record(outcome)
            return outcome

        target_branch = queue_task.get("target_branch")
        if not validate_target_branch(target_branch):
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="REJECTED_INVALID_TARGET_BRANCH",
                reason=f"target_branch không hợp lệ hoặc không thuộc feat/*: {target_branch}",
                control_commit=ctrl_head,
            )
            self.ledger.record(outcome)
            return outcome

        base_commit = str(queue_task.get("base_commit", ""))
        if not COMMIT_SHA_RE.match(base_commit):
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="REJECTED_INVALID_BASE_COMMIT",
                reason=f"base_commit không hợp lệ: {base_commit}",
                control_commit=ctrl_head,
            )
            self.ledger.record(outcome)
            return outcome

        # Bước 6: Kiểm tra raw Git blob SHA-256 của instruction_file tại cả control_commit và ctrl_head (Req 5)
        instruction_file = str(queue_task.get("instruction_file", ""))
        if not INSTRUCTION_FILE_RE.match(instruction_file):
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="REJECTED_INVALID_INSTRUCTION_FILE",
                reason=f"instruction_file không hợp lệ: {instruction_file}",
                control_commit=ctrl_head,
            )
            self.ledger.record(outcome)
            return outcome

        if event_obj.get("instruction_file") and event_obj["instruction_file"] != instruction_file:
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="REJECTED_INSTRUCTION_FILE_MISMATCH",
                reason="instruction_file trong event không khớp với queue",
                control_commit=ctrl_head,
            )
            self.ledger.record(outcome)
            return outcome

        expected_sha = str(queue_task.get("instruction_sha256", ""))
        if event_obj["instruction_sha256"] != expected_sha:
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="REJECTED_SHA256_MISMATCH",
                reason="instruction_sha256 giữa event và queue không khớp",
                control_commit=ctrl_head,
            )
            self.ledger.record(outcome)
            return outcome

        blob_at_head = self.git.cat_file_blob(ctrl_head, instruction_file)
        blob_at_ctrl = self.git.cat_file_blob(declared_ctrl_commit, instruction_file)
        if blob_at_head is None or blob_at_ctrl is None:
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="REJECTED_MISSING_INSTRUCTION_BLOB",
                reason=f"Không đọc được blob {instruction_file}",
                control_commit=ctrl_head,
            )
            self.ledger.record(outcome)
            return outcome

        actual_head_sha = hashlib.sha256(blob_at_head).hexdigest()
        actual_ctrl_sha = hashlib.sha256(blob_at_ctrl).hexdigest()
        if actual_head_sha != expected_sha or actual_ctrl_sha != expected_sha:
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="REJECTED_SHA256_MISMATCH",
                reason=(
                    f"Raw blob SHA-256 không khớp (expected={expected_sha}, "
                    f"ctrl={actual_ctrl_sha}, head={actual_head_sha})"
                ),
                control_commit=ctrl_head,
            )
            self.ledger.record(outcome)
            return outcome

        # Bước 7: Xác minh phê duyệt độc lập (Req 5 & 12)
        approved, approval_reason, approval_obj = self._find_independent_approval(
            ctrl_head=ctrl_head,
            task_id=task_id,
            control_commit=declared_ctrl_commit,
            instruction_sha256=expected_sha,
            preferred_path=event_obj.get("approval_file"),
        )
        if not approved:
            # Chưa có phê duyệt -> KHÔNG khóa vĩnh viễn event nếu là thiếu phê duyệt?
            # Ghi nhận REJECTED_APPROVAL_REQUIRED; khi chủ sở hữu push .agents/approvals/<TASK>.json
            # kèm sự kiện APPROVAL_GRANTED mới (event_id mới), dispatcher sẽ kiểm tra lại sạch sẽ.
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="REJECTED_MISSING_APPROVAL",
                reason=f"Thiếu phê duyệt độc lập hợp lệ: {approval_reason}",
                control_commit=ctrl_head,
            )
            self.ledger.record(outcome)
            return outcome

        # Bước 8: Kiểm tra target_branch chưa tồn tại trên remote (chống ghi đè nhánh sẵn có)
        try:
            branch_exists = self.git.remote_branch_exists(target_branch)
        except NetworkUnavailableError as exc:
            return DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="DEFERRED_NETWORK_ERROR",
                reason=str(exc),
                control_commit=ctrl_head,
                recorded_in_ledger=False,
            )

        if branch_exists:
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="BLOCKED_EXISTING_TARGET_BRANCH",
                reason=f"Nhánh đích {target_branch} đã tồn tại trên remote; dừng theo claim_policy",
                control_commit=ctrl_head,
            )
            self.ledger.record(outcome)
            return outcome

        # Bước 9: Chiếm execution lock toàn cục (Req 7 & 8)
        execution_id = f"exec-{task_id.lower()}-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        try:
            self.lock.acquire(event_id=event_id, task_id=task_id, execution_id=execution_id)
        except LockHeldError as exc:
            return DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision="SKIPPED_LOCKED",
                reason=str(exc),
                control_commit=ctrl_head,
                recorded_in_ledger=False,
            )

        try:
            worker_prompt = build_static_worker_prompt(
                task_id=task_id,
                control_commit=declared_ctrl_commit,
                instruction_file=instruction_file,
                instruction_sha256=expected_sha,
                target_branch=target_branch,
                base_commit=base_commit,
            )
            dispatch_ctx = {
                "event_id": event_id,
                "task_id": task_id,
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

            if dry_run or self.executor is None:
                outcome = DispatchOutcome(
                    event_id=event_id,
                    task_id=task_id,
                    decision="VERIFIED_DRY_RUN",
                    reason="Vượt qua toàn bộ kiểm tra bảo mật & phê duyệt (chế độ dry-run)",
                    control_commit=declared_ctrl_commit,
                    execution_id=execution_id,
                    details=dispatch_ctx,
                )
                self.ledger.record(outcome)
                return outcome

            exec_result = self.executor(dispatch_ctx)
            exec_ok = bool(exec_result.get("ok", False))
            decision = "DISPATCHED_REVIEW_READY" if exec_ok else "EXECUTION_FAILED"
            outcome = DispatchOutcome(
                event_id=event_id,
                task_id=task_id,
                decision=decision,
                reason=str(exec_result.get("summary", "Hoàn tất thực thi")),
                control_commit=declared_ctrl_commit,
                execution_id=execution_id,
                details={
                    "approval": approval_reason,
                    "executor_result": exec_result,
                    "stale_lock_recovered": self.lock.recovered_stale_lock is not None,
                },
            )
            self.ledger.record(outcome)
            return outcome
        finally:
            self.lock.release()

    def scan_and_dispatch(self, *, fetch: bool = True, dry_run: bool = False) -> list[DispatchOutcome]:
        """Quét toàn bộ .agents/events/*.json trên control branch và xử lý tối đa 1 task."""
        if fetch:
            try:
                self.git.fetch_control(ALLOWED_CONTROL_BRANCH)
            except NetworkUnavailableError as exc:
                return [
                    DispatchOutcome(
                        event_id="scan",
                        task_id="",
                        decision="DEFERRED_NETWORK_ERROR",
                        reason=str(exc),
                        recorded_in_ledger=False,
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
            # Chỉ cho phép tối đa 1 task được thực thi trong một lượt quét (Req 7)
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
    push: bool = False,
) -> dict[str, Path]:
    """Ghi status REVIEW, report và phát sự kiện REVIEW_READY trên nhánh điều phối (Req 11).

    Đảm bảo không tự phê duyệt (self_approved=False), không auto_merge, không push main.
    """
    if not TASK_ID_RE.match(task_id):
        raise ValueError(f"task_id không hợp lệ: {task_id}")
    if status_payload.get("status") != "REVIEW":
        raise SecurityViolationError("publish_review_ready chỉ được ghi trạng thái REVIEW")
    if not report_markdown.strip():
        raise ValueError("report_markdown không được để trống")

    repo = control_repo_dir.resolve()
    status_rel = f".agents/status/{task_id}.json"
    report_rel = f".agents/reports/{task_id}_REPORT.md"

    event_payload = build_review_ready_event(
        task_id=task_id,
        execution_id=execution_id,
        control_commit=control_commit,
        target_branch=target_branch,
        target_head_commit=target_head_commit,
        instruction_sha256=instruction_sha256,
        status_file=status_rel,
        report_file=report_rel,
    )
    event_rel = f".agents/events/{event_payload['event_id']}.json"

    status_abs = repo / status_rel
    report_abs = repo / report_rel
    event_abs = repo / event_rel

    _atomic_write_json(status_abs, status_payload)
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="ORCH-01 Event-Driven Agent Orchestration Dispatcher"
    )
    parser.add_argument("--control-repo", required=True, help="Đường dẫn repo/worktree control")
    parser.add_argument("--state-dir", required=True, help="Thư mục lưu state/lock/log cách ly")
    parser.add_argument("--policy-file", default="", help="Đường dẫn approvals.json cục bộ (tùy chọn)")
    parser.add_argument("--event-file", default="", help="Đường dẫn tương đối .agents/events/*.json")
    parser.add_argument("--control-ref", default="origin/control/agent-orchestration")
    parser.add_argument("--no-fetch", action="store_true", help="Không gọi git fetch trước khi đọc")
    parser.add_argument("--dry-run", action="store_true", help="Chỉ xác minh, không chạy agy -p")
    parser.add_argument("--agy-bin", default="", help="Đường dẫn rõ ràng tới agy.exe")
    parser.add_argument("--workdir", default="", help="Thư mục làm việc cho agy -p")
    args = parser.parse_args(argv)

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
            res = invoke_agy_headless(agy_bin, ctx["worker_prompt"], cwd=workdir)
            parsed = res.get("parsed") or {}
            ok = res["returncode"] == 0 and parsed.get("status", "SUCCESS") == "SUCCESS"
            return {
                "ok": ok,
                "returncode": res["returncode"],
                "conversation_id": parsed.get("conversation_id", ""),
                "summary": parsed.get("error") or parsed.get("status") or "completed",
            }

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
    if any(o.decision in ("DEFERRED_NETWORK_ERROR", "EXECUTION_FAILED") for o in outcomes):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
