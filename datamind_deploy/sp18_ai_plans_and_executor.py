"""SP-18 / SP-18.1: Từ phản hồi AI đến phương án hành động có người duyệt & Worker thực thi thật có giới hạn.

Khắc phục triệt để F-96, F-97, F-98:
- F-96 (Execution Integrity): Worker chỉ đọc đúng `(plan_id, plan_version)` đã duyệt; kiểm tra lại
  version == latest, approved_hash == canonical_hash == recomputed_hash, quyền sống của actor,
  trạng thái sự cố mở, lease & fencing_token tại claim, trước execute và trước TỪNG bước.
- F-97 (Real Tool Execution): `check_registered_source` kiểm tra kết nối & bảng thật; `remeasure_monitor_period`
  gọi luồng đo lại thật sinh evidence mới; `verify_downstream_impact` kiểm chứng từng downstream theo sự cố mở;
  `manual_review` dừng `WAITING_MANUAL` chờ xác nhận; không bao giờ ghi `COMPLETED` nếu bước lỗi/chưa xác minh!
- F-98 (Evidence & Recovery): Lưu `approved_at`, `verified_evidence_id`; chặn tuyệt đối bằng chứng `PASS`
  sinh trước kế hoạch (`STALE_PRE_PLAN_EVIDENCE`), sai kế hoạch/phiên bản (`EVIDENCE_PLAN_MISMATCH`), hoặc
  còn downstream chưa xác minh (`DOWNSTREAM_UNRESOLVED`). Giữ bất biến bằng chứng gốc và không tự đóng sự cố.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
import sqlite3
from typing import Any, Callable
import uuid

from sp10_recovery_verifier import RecoveryState, verify_incident_recovery
import sp12_dq_collectors as sp12_col
import sp22_connections as sp22_conn

TZ_VN = timezone(timedelta(hours=7))

# Danh sách công cụ cố định (allowlist) — cấm LLM đăng ký thêm tool hoặc chạy SQL/shell tùy ý!
ALLOWED_PLAN_TOOLS: dict[str, dict[str, Any]] = {
    "check_registered_source": {
        "label_vi": "Kiểm tra kết nối và bảng nguồn",
        "category": "diagnostic",
        "mutates_source": False,
        "enabled_by_default": True,
        "allowed_params": ("conn_id", "table_name"),
    },
    "remeasure_monitor_period": {
        "label_vi": "Đo lại đúng kỳ xảy ra sự cố",
        "category": "verification",
        "mutates_source": False,
        "enabled_by_default": True,
        "allowed_params": ("observed_for",),
    },
    "verify_downstream_impact": {
        "label_vi": "Kiểm tra các bảng downstream",
        "category": "verification",
        "mutates_source": False,
        "enabled_by_default": True,
        "allowed_params": ("include_resolved",),
    },
    "rerun_isolated_registered_job": {
        "label_vi": "Sửa dữ liệu bằng job quản trị viên đã đăng ký",
        "category": "isolated_remediation",
        "mutates_source": True,
        "mutates_isolated_target": True,
        "enabled_by_default": False,
        "allowed_params": ("job_code", "partition_date"),
    },
}

WRITE_SQL_BLOCK_RE = re.compile(
    r"\b(DROP\s+TABLE|DELETE\s+FROM|TRUNCATE\s+TABLE|UPDATE\s+\w+\s+SET|INSERT\s+INTO|ALTER\s+TABLE|EXEC\s+|xp_cmdshell)\b",
    re.IGNORECASE,
)
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")

SP18_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sp18_plan_revision (
    revision_id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    canonical_hash TEXT NOT NULL,
    incident_id TEXT NOT NULL,
    asset_fqn TEXT NOT NULL,
    domain TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    hypothesis TEXT NOT NULL DEFAULT '',
    risk_level TEXT NOT NULL DEFAULT 'MEDIUM',
    owner_id TEXT,
    scope_json TEXT NOT NULL DEFAULT '{}',
    preconditions_json TEXT NOT NULL DEFAULT '[]',
    steps_json TEXT NOT NULL DEFAULT '[]',
    evidence_refs_json TEXT NOT NULL DEFAULT '[]',
    success_criteria TEXT NOT NULL DEFAULT '',
    stop_conditions TEXT NOT NULL DEFAULT '',
    rollback_plan TEXT NOT NULL DEFAULT '',
    source_kind TEXT NOT NULL DEFAULT 'MANUAL',
    source_conversation_id TEXT,
    source_message_id TEXT,
    source_provider_id TEXT,
    source_model_id TEXT,
    source_request_id TEXT,
    state TEXT NOT NULL DEFAULT 'DRAFT',
    proposer_id TEXT NOT NULL,
    approver_id TEXT,
    approved_version INTEGER,
    approved_hash TEXT,
    approved_at TEXT,
    verified_evidence_id TEXT,
    decision_reason TEXT,
    idempotency_key TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (plan_id, version)
);
CREATE INDEX IF NOT EXISTS ix_sp18_plan_rev_inc ON sp18_plan_revision(incident_id, plan_id);
CREATE INDEX IF NOT EXISTS ix_sp18_plan_rev_idem ON sp18_plan_revision(idempotency_key);

CREATE TABLE IF NOT EXISTS sp18_execution_run (
    run_id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL,
    plan_version INTEGER NOT NULL,
    approved_hash TEXT NOT NULL,
    incident_id TEXT NOT NULL,
    domain TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    trace_id TEXT NOT NULL,
    idempotency_key TEXT UNIQUE,
    worker_id TEXT,
    fencing_token INTEGER NOT NULL DEFAULT 0,
    lease_expires_at TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    max_retries INTEGER NOT NULL DEFAULT 1,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    external_job_id TEXT,
    steps_result_json TEXT NOT NULL DEFAULT '[]',
    evidence_json TEXT NOT NULL DEFAULT '{}',
    error_clean TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    updated_at TEXT NOT NULL,
    om_verified_until TEXT
);
CREATE INDEX IF NOT EXISTS ix_sp18_run_plan ON sp18_execution_run(plan_id, created_at);
CREATE INDEX IF NOT EXISTS ix_sp18_run_status ON sp18_execution_run(status, lease_expires_at);

CREATE TABLE IF NOT EXISTS sp18_isolated_job_registry (
    job_code TEXT PRIMARY KEY,
    description_vi TEXT NOT NULL,
    target_env TEXT NOT NULL DEFAULT 'isolated_sandbox',
    enabled INTEGER NOT NULL DEFAULT 0,
    config_json TEXT NOT NULL DEFAULT '{}',
    created_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

SP18_PG_SCHEMA_SQL = SP18_SCHEMA_SQL.replace(
    "revision_id INTEGER PRIMARY KEY AUTOINCREMENT",
    "revision_id BIGSERIAL PRIMARY KEY",
).replace(
    "cancel_requested INTEGER NOT NULL DEFAULT 0",
    "cancel_requested BOOLEAN NOT NULL DEFAULT FALSE",
).replace(
    "enabled INTEGER NOT NULL DEFAULT 0",
    "enabled BOOLEAN NOT NULL DEFAULT FALSE",
)


REPAIR_TOOL = "rerun_isolated_registered_job"
DONE_STEP = {"EXECUTED", "MANUAL_CONFIRMED", "SKIPPED"}  # SKIPPED: đo lại đã đạt nên không cần sửa


def _now_dt() -> datetime:
    return datetime.now(TZ_VN)


def _now_iso() -> str:
    return _now_dt().isoformat(timespec="microseconds")


def parse_iso_ts(val: str | None) -> datetime | None:
    raw = str(val or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=TZ_VN)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def create_isolated_derived_partition_job(
    *,
    source_db_path: str | Any,
    source_table: str,
    target_db_path: str | Any,
    target_table: str,
    key_columns: tuple[str, ...] = ("customer_email", "observed_for", "updated_at"),
    partition_col: str = "observed_for",
) -> tuple[Callable[[dict[str, Any]], dict[str, Any]], Callable[[str], dict[str, Any]], dict[str, Any]]:
    """Tạo registered job thật tái tạo phân vùng bảng dẫn xuất trong môi trường SQLite cô lập.

    - Chỉ đọc bảng đầu vào sạch (`mode=ro`), chỉ ghi bảng dẫn xuất cô lập theo đúng `partition_date`.
    - Idempotent theo `job_dedup_key` (gọi lặp/2 worker không gây ghi lặp).
    """
    for nm in (source_table, target_table, partition_col, *key_columns):
        if not IDENT_RE.match(str(nm)):
            raise ValueError(f"Định danh SQL không hợp lệ trong isolated job: {nm}")
    src_path = str(source_db_path)
    tgt_path = str(target_db_path)
    if src_path == tgt_path and source_table == target_table:
        raise ValueError("Cấm ghi đè trực tiếp lên chính bảng nguồn đầu vào.")

    state: dict[str, Any] = {"execution_count": 0, "jobs": {}, "dedup": {}}
    cols_sql = ", ".join(f'"{c}"' for c in key_columns)
    ph_sql = ", ".join("?" for _ in key_columns)

    def _handler(ctx: dict[str, Any]) -> dict[str, Any]:
        dedup_key = str(ctx.get("job_dedup_key") or "").strip()
        p_date = str(ctx.get("partition_date") or "").strip()
        if not p_date:
            return {"ok": False, "detail": "Thiếu partition_date cho job tái tạo phân vùng cô lập."}
        if dedup_key and dedup_key in state["dedup"]:
            prev_id = state["dedup"][dedup_key]
            return {
                "ok": True,
                "external_job_id": prev_id,
                "detail": f"Đã thực thi trước đó (idempotent dedup={prev_id}).",
                "evidence": state["jobs"][prev_id]["evidence"],
            }

        # Đọc số dòng & NULL trước khi tái tạo trên bảng dẫn xuất
        with closing(sqlite3.connect(tgt_path)) as tcon:
            before_rows = int(tcon.execute(f'SELECT COUNT(*) FROM "{target_table}" WHERE "{partition_col}"=?', (p_date,)).fetchone()[0])
            chk_col = key_columns[0]
            before_nulls = int(tcon.execute(f'SELECT COUNT(*) FROM "{target_table}" WHERE "{partition_col}"=? AND "{chk_col}" IS NULL', (p_date,)).fetchone()[0])

        # Đọc dữ liệu sạch từ bảng nguồn bằng kết nối chỉ đọc
        src_uri = f"file:{src_path.replace(chr(92), '/')}?mode=ro"
        with closing(sqlite3.connect(src_uri, uri=True)) as scon:
            scon.execute("PRAGMA query_only = 1")
            clean_rows = scon.execute(
                f'SELECT {cols_sql} FROM "{source_table}" WHERE "{partition_col}"=?',
                (p_date,),
            ).fetchall()

        # Tái tạo nguyên tử phân vùng đích cô lập (DELETE + INSERT trong 1 transaction)
        with closing(sqlite3.connect(tgt_path)) as tcon:
            tcon.execute("BEGIN IMMEDIATE")
            try:
                tcon.execute(f'DELETE FROM "{target_table}" WHERE "{partition_col}"=?', (p_date,))
                tcon.executemany(f'INSERT INTO "{target_table}"({cols_sql}) VALUES({ph_sql})', clean_rows)
                tcon.commit()
            except Exception:
                tcon.rollback()
                raise
            after_rows = int(tcon.execute(f'SELECT COUNT(*) FROM "{target_table}" WHERE "{partition_col}"=?', (p_date,)).fetchone()[0])
            after_nulls = int(tcon.execute(f'SELECT COUNT(*) FROM "{target_table}" WHERE "{partition_col}"=? AND "{chk_col}" IS NULL', (p_date,)).fetchone()[0])

        state["execution_count"] += 1
        ext_id = f"ISOJOB-{uuid.uuid4().hex[:8].upper()}"
        ev = {
            "partition_date": p_date,
            "target_table": target_table,
            "before_rows": before_rows,
            "before_nulls": before_nulls,
            "after_rows": after_rows,
            "after_nulls": after_nulls,
            "source_rows_copied": len(clean_rows),
            "executed_at": _now_iso(),
        }
        state["jobs"][ext_id] = {"completed": True, "evidence": ev}
        if dedup_key:
            state["dedup"][dedup_key] = ext_id
        return {
            "ok": True,
            "external_job_id": ext_id,
            "detail": f"Đã tái tạo phân vùng '{p_date}' trên '{target_table}': dòng {before_rows}->{after_rows}, NULL({chk_col}) {before_nulls}->{after_nulls}.",
            "evidence": ev,
        }

    def _reconciler(ext_id: str) -> dict[str, Any]:
        rec = state["jobs"].get(ext_id)
        if rec and rec.get("completed"):
            return {"completed": True, "detail": f"Đối soát {ext_id}: phân vùng cô lập đã tái tạo hoàn tất."}
        return {"completed": False, "failed": False, "detail": f"Không tìm thấy job {ext_id} trong registry cô lập."}

    return _handler, _reconciler, state


def normalize_steps(raw_steps: Any) -> list[dict[str, Any]]:
    """Chuẩn hóa bước thực hiện thành schema có định kiểu; hỗ trợ tương thích ngược với chuỗi text cũ."""
    if not isinstance(raw_steps, list):
        return []
    out: list[dict[str, Any]] = []
    for idx, s in enumerate(raw_steps, start=1):
        if isinstance(s, dict):
            tool = str(s.get("tool_code") or "").strip()
            params = s.get("params") if isinstance(s.get("params"), dict) else {}
            if tool and tool != "manual_review" and tool not in ALLOWED_PLAN_TOOLS:
                raise ValueError(f"Công cụ '{tool}' không nằm trong danh sách cho phép (allowlist).")
            if tool and tool != "manual_review":
                allowed_p = set(ALLOWED_PLAN_TOOLS[tool]["allowed_params"])
                unknown_p = [k for k in params.keys() if k not in allowed_p]
                if unknown_p:
                    raise ValueError(f"Tham số không hợp lệ cho công cụ '{tool}': {unknown_p}")
            step_obj = {
                "step_id": str(s.get("step_id") or f"S{idx}"),
                "label": str(s.get("label") or s.get("title") or (ALLOWED_PLAN_TOOLS[tool]["label_vi"] if (tool and tool != "manual_review") else f"Bước {idx}")).strip(),
                "tool_code": tool or "manual_review",
                "params": params,
                "expected_output": str(s.get("expected_output") or "Xác nhận kết quả không có lỗi mới").strip(),
            }
        else:
            txt = str(s or "").strip()
            if not txt:
                continue
            step_obj = {
                "step_id": f"S{idx}",
                "label": txt,
                "tool_code": "manual_review",
                "params": {},
                "expected_output": "Người vận hành kiểm tra và xác nhận kết quả",
            }
        if WRITE_SQL_BLOCK_RE.search(json.dumps(step_obj, ensure_ascii=False)):
            raise ValueError("Cấm câu lệnh SQL thay đổi dữ liệu nguồn trong phương án xử lý.")
        out.append(step_obj)
    return out


def canonical_plan_hash(plan_dict: dict[str, Any]) -> str:
    """Tính SHA-256 chuẩn hóa trên nội dung phương án, nguồn, kỳ đo, phạm vi, bước và rollback."""
    canonical = {
        "incident_id": str(plan_dict.get("incident_id") or ""),
        "asset_fqn": str(plan_dict.get("asset_fqn") or ""),
        "domain": str(plan_dict.get("domain") or ""),
        "title": str(plan_dict.get("title") or "").strip(),
        "summary": str(plan_dict.get("summary") or "").strip(),
        "hypothesis": str(plan_dict.get("hypothesis") or "").strip(),
        "risk_level": str(plan_dict.get("risk_level") or "MEDIUM").upper(),
        "scope": plan_dict.get("scope") or {},
        "preconditions": list(plan_dict.get("preconditions") or []),
        "steps": list(plan_dict.get("steps") or []),
        "evidence_refs": sorted(str(x) for x in (plan_dict.get("evidence_refs") or []) if x),
        "success_criteria": str(plan_dict.get("success_criteria") or "").strip(),
        "stop_conditions": str(plan_dict.get("stop_conditions") or "").strip(),
        "rollback_plan": str(plan_dict.get("rollback_plan") or "").strip(),
    }
    raw = json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _compute_revision_diff(prev_rev: dict[str, Any] | None, cur_rev: dict[str, Any]) -> list[dict[str, Any]]:
    if not prev_rev:
        return [{"field": "created", "before": None, "after": f"v{cur_rev['version']}"}]
    keys = (
        "title", "summary", "hypothesis", "risk_level", "scope", "preconditions",
        "steps", "evidence_refs", "success_criteria", "stop_conditions", "rollback_plan", "state",
    )
    diffs = []
    for k in keys:
        if prev_rev.get(k) != cur_rev.get(k):
            diffs.append({"field": k, "before": prev_rev.get(k), "after": cur_rev.get(k)})
    return diffs


def _step_to_legacy_str(step: dict[str, Any], idx: int) -> str:
    if step.get("tool_code") and step["tool_code"] != "manual_review":
        return f"{idx}. [{step['tool_code']}] {step.get('label', '')}".strip()
    lbl = str(step.get("label") or "").strip()
    return lbl if re.match(r"^\d+\.", lbl) else f"{idx}. {lbl}"


class SP18PlanAndExecutorService:
    """Quản lý vòng đời phiên bản phương án xử lý từ phản hồi AI và hàng đợi thực thi thật có giới hạn."""

    def __init__(self, service: Any) -> None:
        self.svc = service
        self.con = service.con
        self.store = service.store
        self._lock = service._lock
        self._is_pg = getattr(self.store, "backend_type", "sqlite") == "postgresql"
        self.isolated_job_handlers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {}
        self.isolated_job_reconcilers: dict[str, Callable[[str], dict[str, Any]]] = {}
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        with self._lock:
            ddl = SP18_PG_SCHEMA_SQL if self._is_pg else SP18_SCHEMA_SQL
            if hasattr(self.store, "execute_ddl"):
                self.store.execute_ddl(ddl)
            else:
                self.con.executescript(ddl)
            # Idempotent upgrade cho DB SP-18 cũ thiếu approved_at / verified_evidence_id
            if not self._is_pg:
                cols = {r[1] for r in self.con.execute("PRAGMA table_info(sp18_plan_revision)").fetchall()}
                if "approved_at" not in cols:
                    self.con.execute("ALTER TABLE sp18_plan_revision ADD COLUMN approved_at TEXT")
                if "verified_evidence_id" not in cols:
                    self.con.execute("ALTER TABLE sp18_plan_revision ADD COLUMN verified_evidence_id TEXT")
            else:
                self.con.execute("ALTER TABLE sp18_plan_revision ADD COLUMN IF NOT EXISTS approved_at TEXT")
                self.con.execute("ALTER TABLE sp18_plan_revision ADD COLUMN IF NOT EXISTS verified_evidence_id TEXT")
            # SP24-F11: hạn dùng kết quả hỏi quyền OpenMetadata của phiên đã tạo lượt chạy
            if self._is_pg:
                self.con.execute("ALTER TABLE sp18_execution_run ADD COLUMN IF NOT EXISTS om_verified_until TEXT")
            elif "om_verified_until" not in {r[1] for r in self.con.execute("PRAGMA table_info(sp18_execution_run)").fetchall()}:
                self.con.execute("ALTER TABLE sp18_execution_run ADD COLUMN om_verified_until TEXT")
            self.con.commit()

    def list_allowed_tools(self) -> list[dict[str, Any]]:
        return [{"tool_code": code, **meta} for code, meta in ALLOWED_PLAN_TOOLS.items()]

    def register_isolated_job(
        self,
        job_code: str,
        *,
        description_vi: str,
        handler: Callable[[dict[str, Any]], dict[str, Any]],
        reconciler: Callable[[str], dict[str, Any]] | None = None,
        enabled: bool = False,
        actor_id: str = "system",
    ) -> None:
        if not re.match(r"^[A-Za-z0-9_-]{3,64}$", job_code):
            raise ValueError(f"job_code không hợp lệ: {job_code}")
        self.isolated_job_handlers[job_code] = handler
        if reconciler is not None:
            self.isolated_job_reconcilers[job_code] = reconciler
        now = _now_iso()
        en_val = bool(enabled) if self._is_pg else int(bool(enabled))
        with self._lock:
            self.con.execute(
                "INSERT INTO sp18_isolated_job_registry(job_code, description_vi, target_env, enabled, config_json, created_by, updated_at) "
                "VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(job_code) DO UPDATE SET description_vi=excluded.description_vi, enabled=excluded.enabled, updated_at=excluded.updated_at",
                (job_code, description_vi, "isolated_sandbox", en_val, "{}", actor_id, now),
            )
            self.con.commit()

    def _resolve_job(self, step: dict[str, Any], plan: dict[str, Any], inc: dict[str, Any]) -> tuple[Any, Any, str]:
        """Trả (chạy thật, xem trước, lý do chặn). Bộ xử lý trong tiến trình được ưu tiên; còn lại là job sửa dữ liệu khai báo trên giao diện (DEC-71)."""
        params, ev = step.get("params") or {}, inc.get("original_evidence") or {}
        jcode = str(params.get("job_code") or "")
        if jcode in self.isolated_job_handlers:
            jrow = self.con.execute("SELECT enabled FROM sp18_isolated_job_registry WHERE job_code=?", (jcode,)).fetchone()
            if jrow and bool(jrow["enabled"]):
                return self.isolated_job_handlers[jcode], None, ""
            return None, None, f"BLOCKED: Job cô lập '{jcode}' đang tắt mặc định hoặc chưa có adapter được cấp quyền."
        period = str(params.get("partition_date") or ev.get("observed_for") or "")
        try:
            job = self.svc.repair_jobs.resolve(jcode, inc["incident_id"], period, plan.get("approved_at"))
        except ValueError as exc:
            return None, None, f"BLOCKED: {exc}"
        return (lambda c: self.svc.repair_jobs.execute(job, period, dedup_key=f"{c['job_dedup_key']}:{c['run_id']}", incident_id=inc["incident_id"], run_id=c["run_id"]),
                lambda: self.svc.repair_jobs.preview(job, period), "")

    def _row_to_rev(self, row: Any) -> dict[str, Any]:
        d = dict(row)
        d["scope"] = json.loads(d.pop("scope_json") or "{}")
        d["preconditions"] = json.loads(d.pop("preconditions_json") or "[]")
        d["steps"] = json.loads(d.pop("steps_json") or "[]")
        d["evidence_refs"] = json.loads(d.pop("evidence_refs_json") or "[]")
        return d

    def _row_to_run(self, row: Any) -> dict[str, Any]:
        d = dict(row)
        d["cancel_requested"] = bool(d.get("cancel_requested"))
        d["steps_result"] = json.loads(d.pop("steps_result_json") or "[]")
        d["evidence"] = json.loads(d.pop("evidence_json") or "{}")
        return d

    def latest_run(self, plan_id: str) -> dict[str, Any] | None:
        """Lần chạy gần nhất, chỉ phần cần để hiện tiến độ và kết quả từng bước trên thẻ phương án."""
        r = self.con.execute("SELECT * FROM sp18_execution_run WHERE plan_id=? ORDER BY created_at DESC LIMIT 1", (plan_id,)).fetchone()
        if not r:
            return None
        d = self._row_to_run(r)
        steps = [{k: s.get(k) for k in ("step_id", "tool_code", "label", "status", "detail")} for s in d["steps_result"]]
        return {**{k: d.get(k) for k in ("run_id", "status", "mode", "plan_version", "started_at", "finished_at", "error_clean")}, "blocked_reason": d["evidence"].get("blocked_reason"), "steps": steps}

    def get_revision(self, plan_id: str, version: int) -> dict[str, Any] | None:
        """F-96: Đọc chính xác revision theo `(plan_id, version)` — KHÔNG dùng latest thay cho version đã duyệt."""
        r = self.con.execute(
            "SELECT * FROM sp18_plan_revision WHERE plan_id=? AND version=? LIMIT 1",
            (plan_id, int(version)),
        ).fetchone()
        return self._row_to_rev(r) if r else None

    def get_latest_revision(self, plan_id: str) -> dict[str, Any] | None:
        r = self.con.execute(
            "SELECT * FROM sp18_plan_revision WHERE plan_id=? ORDER BY version DESC LIMIT 1",
            (plan_id,),
        ).fetchone()
        return self._row_to_rev(r) if r else None

    def _insert_revision(self, rev: dict[str, Any]) -> None:
        self.con.execute(
            "INSERT INTO sp18_plan_revision("
            "plan_id, version, canonical_hash, incident_id, asset_fqn, domain, title, summary, hypothesis, "
            "risk_level, owner_id, scope_json, preconditions_json, steps_json, evidence_refs_json, "
            "success_criteria, stop_conditions, rollback_plan, source_kind, source_conversation_id, "
            "source_message_id, source_provider_id, source_model_id, source_request_id, state, "
            "proposer_id, approver_id, approved_version, approved_hash, approved_at, verified_evidence_id, "
            "decision_reason, idempotency_key, created_at, updated_at"
            ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                rev["plan_id"], int(rev["version"]), rev["canonical_hash"], rev["incident_id"], rev["asset_fqn"],
                rev["domain"], rev["title"], rev["summary"], rev["hypothesis"], rev["risk_level"], rev.get("owner_id"),
                json.dumps(rev["scope"], ensure_ascii=False),
                json.dumps(rev["preconditions"], ensure_ascii=False),
                json.dumps(rev["steps"], ensure_ascii=False),
                json.dumps(rev["evidence_refs"], ensure_ascii=False),
                rev["success_criteria"], rev["stop_conditions"], rev["rollback_plan"],
                rev["source_kind"], rev.get("source_conversation_id"), rev.get("source_message_id"),
                rev.get("source_provider_id"), rev.get("source_model_id"), rev.get("source_request_id"),
                rev["state"], rev["proposer_id"], rev.get("approver_id"), rev.get("approved_version"),
                rev.get("approved_hash"), rev.get("approved_at"), rev.get("verified_evidence_id"),
                rev.get("decision_reason"), rev.get("idempotency_key"),
                rev["created_at"], rev["updated_at"],
            ),
        )

    def _sync_legacy_plan_table(self, rev: dict[str, Any], *, sim_result_json: str | None = None) -> None:
        legacy_steps = [_step_to_legacy_str(s, i) for i, s in enumerate(rev["steps"], start=1)]
        exists = self.con.execute("SELECT 1 FROM spm05_plan WHERE plan_id=?", (rev["plan_id"],)).fetchone()
        if exists:
            if sim_result_json is not None:
                self.con.execute(
                    "UPDATE spm05_plan SET title=?, summary=?, risk_level=?, steps_json=?, evidence_refs_json=?, "
                    "success_criteria=?, rollback_plan=?, approver_id=?, state=?, decision_reason=?, simulation_result_json=?, updated_at=? WHERE plan_id=?",
                    (
                        rev["title"], rev["summary"], rev["risk_level"], json.dumps(legacy_steps, ensure_ascii=False),
                        json.dumps(rev["evidence_refs"], ensure_ascii=False), rev["success_criteria"], rev["rollback_plan"],
                        rev.get("approver_id"), rev["state"], rev.get("decision_reason"), sim_result_json, rev["updated_at"], rev["plan_id"],
                    ),
                )
            else:
                self.con.execute(
                    "UPDATE spm05_plan SET title=?, summary=?, risk_level=?, steps_json=?, evidence_refs_json=?, "
                    "success_criteria=?, rollback_plan=?, approver_id=?, state=?, decision_reason=?, updated_at=? WHERE plan_id=?",
                    (
                        rev["title"], rev["summary"], rev["risk_level"], json.dumps(legacy_steps, ensure_ascii=False),
                        json.dumps(rev["evidence_refs"], ensure_ascii=False), rev["success_criteria"], rev["rollback_plan"],
                        rev.get("approver_id"), rev["state"], rev.get("decision_reason"), rev["updated_at"], rev["plan_id"],
                    ),
                )
        else:
            aid_val = None
            inc_row_a = self.con.execute("SELECT asset_id FROM spm05_incident WHERE incident_id=?", (rev["incident_id"],)).fetchone()
            if inc_row_a is not None:
                try:
                    aid_val = inc_row_a["asset_id"]
                except Exception:
                    aid_val = None
            if not aid_val:
                aid_val = (self.svc.fixture.get("assets", {}).get(rev["asset_fqn"]) or {}).get("asset_id")
            self.con.execute(
                "INSERT INTO spm05_plan("
                "plan_id,incident_id,title,summary,asset_fqn,domain,risk_level,steps_json,evidence_refs_json,"
                "success_criteria,rollback_plan,proposer_id,approver_id,state,decision_reason,simulation_result_json,"
                "created_at,updated_at,asset_id"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    rev["plan_id"], rev["incident_id"], rev["title"], rev["summary"], rev["asset_fqn"], rev["domain"],
                    rev["risk_level"], json.dumps(legacy_steps, ensure_ascii=False),
                    json.dumps(rev["evidence_refs"], ensure_ascii=False),
                    rev["success_criteria"] or "Đo lại độc lập đạt PASS và đủ downstream",
                    rev["rollback_plan"], rev["proposer_id"], rev.get("approver_id"), rev["state"],
                    rev.get("decision_reason"), sim_result_json, rev["created_at"], rev["updated_at"], aid_val,
                ),
            )

    def ensure_revision_for_legacy_plan(self, plan_id: str) -> dict[str, Any] | None:
        rev = self.get_latest_revision(plan_id)
        if rev:
            return rev
        row = self.con.execute("SELECT * FROM spm05_plan WHERE plan_id=?", (plan_id,)).fetchone()
        if not row:
            return None
        pl = dict(row)
        steps = normalize_steps(json.loads(pl["steps_json"] or "[]"))
        ev_refs = json.loads(pl["evidence_refs_json"] or "[]")
        new_rev = {
            "plan_id": pl["plan_id"], "version": 1, "incident_id": pl["incident_id"], "asset_fqn": pl["asset_fqn"],
            "domain": pl["domain"], "title": pl["title"], "summary": pl["summary"], "hypothesis": "",
            "risk_level": pl["risk_level"], "owner_id": None,
            "scope": {"asset_fqn": pl["asset_fqn"], "domain": pl["domain"]}, "preconditions": [],
            "steps": steps, "evidence_refs": ev_refs, "success_criteria": pl["success_criteria"],
            "stop_conditions": "Dừng ngay nếu phát hiện lỗi kết nối hoặc chỉ số lệch ngưỡng nghiêm trọng hơn",
            "rollback_plan": pl["rollback_plan"], "source_kind": "MANUAL", "state": pl["state"],
            "proposer_id": pl["proposer_id"], "approver_id": pl["approver_id"],
            "approved_version": 1 if pl["state"] in ("APPROVED", "SIMULATED", "VERIFIED") else None,
            "approved_hash": None, "approved_at": pl["updated_at"] if pl["state"] in ("APPROVED", "SIMULATED", "VERIFIED") else None,
            "verified_evidence_id": None, "decision_reason": pl["decision_reason"], "idempotency_key": None,
            "created_at": pl["created_at"], "updated_at": pl["updated_at"],
        }
        new_rev["canonical_hash"] = canonical_plan_hash(new_rev)
        if new_rev["approved_version"] is not None:
            new_rev["approved_hash"] = new_rev["canonical_hash"]
        self._insert_revision(new_rev)
        return new_rev

    def _check_actor_live_permission(
        self,
        actor_id: str,
        required_perm: str,
        domain: str,
        *,
        asset_id: str | None = None,
        asset_fqn: str | None = None,
        om_verified: bool = False,
    ) -> tuple[bool, dict[str, Any] | None, str]:
        """F-96 & SP-21.6: Kiểm tra lại quyền SỐNG của actor qua PDP (chặn user bị thu hồi/hết quyền/mất nhóm)."""
        import om_spm05_iam as iam_mod
        u = self.svc.iam.users_by_id.get(actor_id)
        if not u:
            return False, None, f"Tài khoản '{actor_id}' không còn tồn tại trong IAM."
        if actor_id in getattr(self.svc.iam, "revoked_users", set()) or actor_id in getattr(self.svc.iam, "revoked_user_ids", set()):
            return False, None, f"Tài khoản '{actor_id}' đã bị thu hồi quyền."
        if not u.get("active", False):
            return False, None, f"Tài khoản '{actor_id}' đã ngừng hoạt động."
        perms = iam_mod.ROLE_PERMISSIONS.get(u.get("role", ""), frozenset())
        if required_perm not in perms:
            return False, None, f"Vai trò '{u.get('role')}' không còn quyền '{required_perm}'."
        if not self.svc.iam.domain_in_scope(u, domain):
            return False, None, f"Tài khoản '{actor_id}' không còn phạm vi trên domain '{domain}'."
        sp21 = getattr(self.svc, "sp21", None)
        if sp21 is not None:
            pdp_res = sp21.pdp.evaluate(
                {**u, "permissions": sorted(perms), "om_permissions_verified": om_verified or bool(u.get("om_permissions_verified"))},
                asset_id=asset_id,
                domain=domain,
                asset_type="table",
                action=required_perm,
            )
            if not pdp_res["allowed"]:
                return False, None, f"PDP từ chối '{required_perm}' ({pdp_res['reason_code']}): {pdp_res['reason_vi']}"
        return True, {**u, "permissions": sorted(perms)}, "OK"

    @staticmethod
    def _run_om_verified(run_row: dict[str, Any]) -> bool:
        until = parse_iso_ts(run_row.get("om_verified_until"))
        return until is not None and datetime.now(timezone.utc) < until

    def _renew_run_verification(self, run_data: dict[str, Any], user: dict[str, Any]) -> dict[str, Any] | None:
        """Lượt chạy chờ người qua đêm: người tạo lượt chạy đăng nhập lại thì gia hạn; người khác thì giữ nguyên trạng thái và báo rõ, không chuyển BLOCKED."""
        if not self.svc.production_mode or self._run_om_verified(run_data):
            return None
        if user["user_id"] == run_data["actor_id"] and user.get("om_permissions_verified"):
            run_data["om_verified_until"] = user.get("om_verified_until")
            self.con.execute("UPDATE sp18_execution_run SET om_verified_until=? WHERE run_id=?", (run_data["om_verified_until"], run_data["run_id"]))
            return None
        return {"status_code": 409, "error_code": "OM_REVERIFY_REQUIRED", "run": run_data,
                "error": f"Phiên đã tạo lượt chạy này hết hạn. {run_data['actor_id']} cần đăng nhập lại và tự xác nhận bước này."}

    def _validate_run_authorization_and_approval(
        self,
        run_row: dict[str, Any],
        *,
        worker_id: str | None = None,
        fencing_token: int | None = None,
    ) -> tuple[bool, dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None, str]:
        """F-96 Guard dùng chung tại claim, đầu execute_run và trước TỪNG bước."""
        if worker_id is not None and str(run_row.get("worker_id") or "") != worker_id:
            return False, None, None, None, "Worker không khớp quyền sở hữu lease."
        if fencing_token is not None and int(run_row.get("fencing_token") or 0) != int(fencing_token):
            return False, None, None, None, "Fencing token không khớp (worker mất lease)."
        if run_row.get("cancel_requested"):
            return False, None, None, None, "Tác vụ đã có yêu cầu hủy."
        lease_exp = parse_iso_ts(run_row.get("lease_expires_at"))
        if worker_id is not None and lease_exp is not None and datetime.now(timezone.utc) > lease_exp:
            return False, None, None, None, "Lease của worker đã hết hạn."

        rev = self.get_revision(run_row["plan_id"], int(run_row["plan_version"]))
        latest = self.get_latest_revision(run_row["plan_id"])
        if not rev or not latest:
            return False, None, None, None, f"Không tìm thấy phiên bản kế hoạch {run_row['plan_id']} v{run_row['plan_version']}."
        if int(latest["version"]) != int(rev["version"]):
            return False, None, None, None, (
                f"BLOCKED (F-96): Kế hoạch đã sửa sang v{latest['version']} ({latest['state']}); "
                f"phê duyệt cũ cho v{rev['version']} đã mất hiệu lực."
            )
        if rev["state"] not in ("APPROVED", "SIMULATED"):
            return False, None, None, None, f"BLOCKED (F-96): Phiên bản v{rev['version']} không còn ở trạng thái APPROVED/SIMULATED ({rev['state']})."
        recomputed = canonical_plan_hash(rev)
        if (
            int(rev.get("approved_version") or -1) != int(rev["version"])
            or not rev.get("approved_hash")
            or rev["approved_hash"] != rev["canonical_hash"]
            or rev["canonical_hash"] != run_row["approved_hash"]
            or recomputed != rev["canonical_hash"]
        ):
            return False, None, None, None, "BLOCKED (F-96): Bản băm canonical_hash / approved_hash không khớp — chặn thực thi."

        inc_row = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (run_row["incident_id"],)).fetchone()
        if not inc_row:
            return False, None, None, None, f"Không tìm thấy sự cố '{run_row['incident_id']}'."
        inc = self.svc._row_to_incident(inc_row)
        if inc["incident_status"] in ("RESOLVED", "CLOSED"):
            return False, None, None, None, f"BLOCKED: Sự cố '{run_row['incident_id']}' đã {inc['incident_status']}."

        req_perm = "simulate_plan" if run_row["mode"] == "DRY_RUN" else "execute_plan"
        # SP24-F11: bộ chạy nền không có phiên đăng nhập. Lượt chạy chỉ được tạo khi phiên đã xác minh quyền xem bảng (enqueue_execution),
        # nên dùng lại kết quả đó đến khi phiên ấy hết hạn; vai trò, miền, thu hồi vẫn kiểm theo lần đồng bộ mới nhất
        ok_perm, actor_user, perm_msg = self._check_actor_live_permission(
            str(run_row["actor_id"]),
            req_perm,
            str(run_row["domain"]),
            asset_id=inc.get("asset_id"),
            asset_fqn=inc.get("asset_fqn"),
            om_verified=self._run_om_verified(run_row),
        )
        if not ok_perm:
            return False, None, None, None, f"BLOCKED (F-96 IAM): {perm_msg}"

        return True, rev, inc, actor_user, "OK"

    def create_draft_from_ai_response(self, session_id: str, incident_id: str, body: dict[str, Any], *, ai_fields: dict[str, Any] | None = None) -> dict[str, Any]:
        """`ai_fields`: các trường AI soạn mà người dùng đã cho phép ghi (sp22_ai_writes); chỉ truyền từ phía máy chủ."""
        idem_key = str(body.get("idempotency_key") or "").strip() or None
        source_kind = str(body.get("source_kind") or "personal_ai").strip().lower()
        msg_id = str(body.get("message_id") or "").strip()
        gw_session_key = str(body.get("session_key") or "").strip()

        with self._lock:
            row_inc = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone()
            if not row_inc:
                return {"status_code": 404, "error": f"Không tìm thấy sự cố '{incident_id}'"}
            inc = self.svc._row_to_incident(row_inc)
            auth = self.svc.iam.authorize(session_id, "propose_plan", domain=inc["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            user = auth["user"]
            if inc["incident_status"] in ("RESOLVED", "CLOSED"):
                return {"status_code": 400, "error": f"Sự cố {incident_id} đã {inc['incident_status']} — không thể tạo phương án mới."}

            if idem_key:
                dup = self.con.execute("SELECT * FROM sp18_plan_revision WHERE idempotency_key=? ORDER BY version DESC LIMIT 1", (idem_key,)).fetchone()
                if dup:
                    return {"status_code": 200, "deduplicated": True, "plan": self._row_to_rev(dup), "plan_id": dup["plan_id"], "state": dup["state"]}

            src_conv_id = src_msg_id = src_provider = src_model = src_req_id = None
            ai_content = ""
            if source_kind == "personal_ai":
                if not msg_id:
                    return {"status_code": 400, "error": "Thiếu message_id phản hồi AI để tạo bản nháp."}
                mrow = self.con.execute("SELECT * FROM ai_message WHERE message_id=?", (msg_id,)).fetchone()
                if not mrow:
                    return {"status_code": 404, "error": f"Không tìm thấy phản hồi AI '{msg_id}'."}
                if str(mrow["owner_user_id"]) != user["user_id"]:
                    return {"status_code": 403, "error": "Không được phép tạo phương án từ phản hồi AI của tài khoản khác."}
                if str(mrow["role"]) != "assistant":
                    return {"status_code": 400, "error": "Chỉ được tạo phương án từ phản hồi hoàn tất của trợ lý AI."}
                if mrow["error_code"]:
                    return {"status_code": 400, "error": f"Không thể dùng phản hồi AI bị lỗi hoặc dừng giữa chừng ({mrow['error_code']})."}
                crow = self.con.execute("SELECT * FROM ai_conversation WHERE conversation_id=?", (mrow["conversation_id"],)).fetchone()
                if not crow or str(crow["incident_id"]) != incident_id or str(crow["owner_user_id"]) != user["user_id"]:
                    return {"status_code": 403, "error": "Phản hồi AI không thuộc sự cố hoặc tài khoản hiện tại."}
                ai_content = str(mrow["content"] or "").strip()
                if not ai_content:
                    return {"status_code": 400, "error": "Phản hồi AI rỗng — không thể tạo bản nháp."}
                src_conv_id, src_msg_id = str(mrow["conversation_id"]), str(mrow["message_id"])
                src_provider, src_model = str(mrow["provider_id"] or ""), str(mrow["model_id"] or "")
                src_req_id = str(mrow["request_id"] or "") if mrow["request_id"] else None
            elif source_kind == "organization_gateway":
                if not gw_session_key:
                    return {"status_code": 400, "error": "Phản hồi AI Gateway tổ chức thiếu mã tham chiếu (session_key) ổn định — không thể chuyển đổi an toàn."}
                srow = self.con.execute("SELECT * FROM spm05_ai_session WHERE session_key=?", (gw_session_key,)).fetchone()
                if not srow:
                    return {"status_code": 404, "error": f"Không tìm thấy phiên AI Gateway '{gw_session_key}'."}
                if str(srow["actor_id"]) != user["user_id"] or str(srow["incident_id"]) != incident_id:
                    return {"status_code": 403, "error": "Phiên AI Gateway không thuộc tài khoản hoặc sự cố hiện tại."}
                resp_obj = json.loads(srow["response_json"] or "{}")
                ai_content = str(resp_obj.get("content") or "").strip()
                if not ai_content:
                    return {"status_code": 400, "error": "Phiên AI Gateway không có nội dung hợp lệ."}
                src_msg_id, src_provider, src_model = gw_session_key, "organization_gateway", str(srow["mode"] or "INTERNAL_AI_GATEWAY")
            else:
                return {"status_code": 400, "error": f"Nguồn phản hồi AI không hợp lệ: {source_kind}"}

            real_ctx = self.svc.personal_ai.build_real_investigation_context(user, inc)
            ev_ids = list(real_ctx.get("allowed_evidence_ids") or [])
            orig_ev = inc.get("original_evidence") or {}
            if orig_ev.get("evidence_id") and orig_ev["evidence_id"] not in ev_ids:
                ev_ids.append(orig_ev["evidence_id"])
            obs_for = str(orig_ev.get("observed_for") or orig_ev.get("partition_date") or "")
            pid = f"PLAN-{uuid.uuid4().hex[:6].upper()}"
            now = _now_iso()
            default_steps = [
                {"step_id": "S1", "label": "Kiểm tra kết nối & bảng vật lý nguồn đã đăng ký", "tool_code": "check_registered_source", "params": {"conn_id": str(orig_ev.get("conn_id") or ""), "table_name": str(orig_ev.get("table_name") or inc["asset_name"])}, "expected_output": "Xác nhận nguồn chỉ đọc khả dụng và bảng tồn tại"},
                {"step_id": "S2", "label": "Đo lại monitor đúng kỳ phát sinh sự cố", "tool_code": "remeasure_monitor_period", "params": {"observed_for": obs_for}, "expected_output": "Sinh evidence mới đạt PASS"},
                {"step_id": "S3", "label": "Xác minh trạng thái từng downstream theo lineage", "tool_code": "verify_downstream_impact", "params": {"include_resolved": False}, "expected_output": "Tất cả downstream đều được xác minh"},
            ]
            rev = {
                "plan_id": pid, "version": 1, "incident_id": incident_id, "asset_fqn": inc["asset_fqn"], "domain": inc["domain"],
                "title": str(body.get("title") or f"Phương án điều tra {incident_id} ({inc['asset_name']})").strip(),
                "summary": f"Nháp tạo từ phản hồi AI ({src_msg_id}) — tách bạch dữ kiện hệ thống & giả thuyết chưa xác minh.",
                "hypothesis": ai_content[:1200], "risk_level": str(body.get("risk_level") or "MEDIUM").upper(),
                "owner_id": inc.get("owner_id"),
                "scope": {"asset_fqn": inc["asset_fqn"], "domain": inc["domain"], "monitor_id": inc["monitor_id"], "observed_for": obs_for},
                "preconditions": ["Xác nhận kết nối nguồn chỉ đọc hợp lệ", "Người duyệt khác người lập phương án"],
                "steps": default_steps, "evidence_refs": ev_ids,
                "success_criteria": "Đo lại độc lập đúng kỳ đạt PASS và xác minh đủ downstream",
                "stop_conditions": "", "rollback_plan": "",
                "source_kind": source_kind.upper(), "source_conversation_id": src_conv_id,
                "source_message_id": src_msg_id, "source_provider_id": src_provider,
                "source_model_id": src_model, "source_request_id": src_req_id,
                "state": "DRAFT", "proposer_id": user["user_id"], "approver_id": None,
                "approved_version": None, "approved_hash": None, "approved_at": None, "verified_evidence_id": None,
                "decision_reason": None, "idempotency_key": idem_key, "created_at": now, "updated_at": now,
            }
            rev.update(ai_fields or {})
            rev["canonical_hash"] = canonical_plan_hash(rev)
            self._insert_revision(rev)
            self._sync_legacy_plan_table(rev)
            self.svc._audit(user["user_id"], user["role"], "sp18_plan_draft_from_ai", "plan", pid, inc["domain"], None, "DRAFT", f"Tạo nháp v1 từ phản hồi AI {src_msg_id} (model={src_model})")
            self.con.commit()
            return {
                "status_code": 201, "plan_id": pid, "state": "DRAFT", "version": 1,
                "canonical_hash": rev["canonical_hash"], "plan": rev,
                "observed_facts": real_ctx.get("observed_facts") or [],
                "missing_fields": [k for k in ("rollback_plan", "stop_conditions") if not rev[k]],
                "notice_vi": "Bản nháp đang ở trạng thái DRAFT. Vui lòng bổ sung Điều kiện dừng và Phương án Rollback trước khi gửi duyệt.",
            }

    def update_plan_draft(self, session_id: str, plan_id: str, body: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            cur = self.ensure_revision_for_legacy_plan(plan_id)
            if not cur:
                return {"status_code": 404, "error": f"Không tìm thấy kế hoạch '{plan_id}'"}
            auth = self.svc.iam.authorize(session_id, "propose_plan", domain=cur["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            inc_row = self.con.execute("SELECT incident_status FROM spm05_incident WHERE incident_id=?", (cur["incident_id"],)).fetchone()
            if inc_row and inc_row["incident_status"] in ("RESOLVED", "CLOSED"):
                return {"status_code": 400, "error": "Sự cố đã đóng — không thể chỉnh sửa kế hoạch."}
            exp_ver = body.get("expected_version")
            if exp_ver is not None and int(exp_ver) != int(cur["version"]):
                return {"status_code": 409, "error_code": "PLAN_VERSION_CONFLICT", "error": f"Xung đột phiên bản kế hoạch: hiện tại v{cur['version']}, bạn gửi v{exp_ver}."}
            try:
                steps = normalize_steps(body["steps"]) if "steps" in body else list(cur["steps"])
            except ValueError as exc:
                return {"status_code": 400, "error": str(exc)}

            now = _now_iso()
            next_ver = int(cur["version"]) + 1
            nxt = {
                **cur,
                "proposer_id": auth["user"]["user_id"],  # người viết bản mới nhất là người lập: không được tự duyệt nội dung mình vừa sửa
                "version": next_ver,
                "title": str(body.get("title") if "title" in body else cur["title"]).strip(),
                "summary": str(body.get("summary") if "summary" in body else cur["summary"]).strip(),
                "hypothesis": str(body.get("hypothesis") if "hypothesis" in body else cur["hypothesis"]).strip(),
                "risk_level": str(body.get("risk_level") if "risk_level" in body else cur["risk_level"]).upper(),
                "scope": body.get("scope") if isinstance(body.get("scope"), dict) else dict(cur["scope"]),
                "preconditions": list(body.get("preconditions")) if isinstance(body.get("preconditions"), list) else list(cur["preconditions"]),
                "steps": steps,
                "evidence_refs": list(body.get("evidence_refs")) if isinstance(body.get("evidence_refs"), list) else list(cur["evidence_refs"]),
                "success_criteria": str(body.get("success_criteria") if "success_criteria" in body else cur["success_criteria"]).strip(),
                "stop_conditions": str(body.get("stop_conditions") if "stop_conditions" in body else cur["stop_conditions"]).strip(),
                "rollback_plan": str(body.get("rollback_plan") if "rollback_plan" in body else cur["rollback_plan"]).strip(),
                "state": "DRAFT", "approver_id": None, "approved_version": None, "approved_hash": None,
                "approved_at": None, "verified_evidence_id": None, "decision_reason": None, "idempotency_key": None,
                "updated_at": now,
            }
            if not nxt["title"]:
                return {"status_code": 400, "error": "Tiêu đề phương án không được để trống."}
            nxt["canonical_hash"] = canonical_plan_hash(nxt)
            self._insert_revision(nxt)
            self._sync_legacy_plan_table(nxt)
            # F-96: Chặn mọi tác vụ QUEUED cũ ngay khi kế hoạch được sửa sang phiên bản mới!
            cur_blk = self.con.execute(
                "UPDATE sp18_execution_run SET status='BLOCKED', error_clean=?, finished_at=?, updated_at=? "
                "WHERE plan_id=? AND plan_version<? AND status='QUEUED'",
                (f"BLOCKED (F-96): Kế hoạch đã sửa sang v{next_ver} — hủy tác vụ đang chờ của phiên bản cũ.", now, now, plan_id, next_ver),
            )
            blocked_old_runs = int(cur_blk.rowcount or 0)
            self.con.execute("UPDATE spm05_incident SET approval_status='DRAFT', version=version+1 WHERE incident_id=?", (cur["incident_id"],))
            prev_state = cur["state"]
            note = f"Cập nhật phương án lên v{next_ver}"
            if prev_state in ("APPROVED", "SIMULATED", "PENDING_APPROVAL"):
                note += f" (đã vô hiệu hóa trạng thái {prev_state} cũ; chặn {blocked_old_runs} run đang chờ)"
            self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_plan_edit", "plan", plan_id, cur["domain"], prev_state, "DRAFT", note)
            self.con.commit()
            return {"status_code": 200, "plan": nxt, "diff": _compute_revision_diff(cur, nxt), "approval_invalidated": prev_state in ("APPROVED", "SIMULATED"), "blocked_queued_runs": blocked_old_runs}

    def get_plan_detail_and_diff(self, session_id: str, plan_id: str) -> dict[str, Any]:
        with self._lock:
            cur = self.ensure_revision_for_legacy_plan(plan_id)
            if not cur:
                return {"status_code": 404, "error": f"Không tìm thấy kế hoạch '{plan_id}'"}
            auth = self.svc.iam.authorize(session_id, "view_incidents", domain=cur["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            rows = self.con.execute("SELECT * FROM sp18_plan_revision WHERE plan_id=? ORDER BY version ASC", (plan_id,)).fetchall()
            revs = [self._row_to_rev(r) for r in rows]
            prev = revs[-2] if len(revs) >= 2 else None
            runs = [
                self._row_to_run(r)
                for r in self.con.execute("SELECT * FROM sp18_execution_run WHERE plan_id=? ORDER BY created_at DESC", (plan_id,)).fetchall()
            ]
            return {
                "status_code": 200, "plan": cur, "revisions": revs,
                "diff_from_previous": _compute_revision_diff(prev, cur),
                "runs": runs, "allowed_tools": self.list_allowed_tools(), "private_chat_shared": False,
            }

    def enqueue_execution(
        self,
        session_id: str,
        plan_id: str,
        *,
        mode: str = "DRY_RUN",
        expected_version: int | None = None,
        expected_hash: str | None = None,
        confirm_execution: bool = False,
        idempotency_key: str | None = None,
        run_immediately: bool = True,
        worker_id: str = "sp18-inline-worker",
    ) -> dict[str, Any]:
        mode_u = str(mode or "DRY_RUN").upper()
        if mode_u not in ("DRY_RUN", "REAL_EXECUTION"):
            return {"status_code": 400, "error": f"Chế độ thực thi không hợp lệ: {mode_u}"}
        req_perm = "simulate_plan" if mode_u == "DRY_RUN" else "execute_plan"
        idem = str(idempotency_key or "").strip() or None

        with self._lock:
            cur = self.ensure_revision_for_legacy_plan(plan_id)
            if not cur:
                return {"status_code": 404, "error": f"Không tìm thấy kế hoạch '{plan_id}'"}
            auth = self.svc.iam.authorize(session_id, req_perm, domain=cur["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            user = auth["user"]

            if idem:
                ex_run = self.con.execute("SELECT * FROM sp18_execution_run WHERE idempotency_key=?", (idem,)).fetchone()
                if ex_run:
                    return {"status_code": 200, "deduplicated": True, "run": self._row_to_run(ex_run)}

            inc_row = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (cur["incident_id"],)).fetchone()
            if not inc_row or inc_row["incident_status"] in ("RESOLVED", "CLOSED"):
                return {"status_code": 400, "error": "Sự cố không tồn tại hoặc đã đóng — từ chối thực thi."}
            sp21 = getattr(self.svc, "sp21", None)
            if sp21 is not None:
                dec = sp21.pdp.evaluate(user, asset_id=inc_row["asset_id"], domain=cur["domain"], asset_type="table", action=req_perm)
                if not dec["allowed"]:
                    return {"status_code": 403, "error_code": dec["reason_code"], "error": dec["reason_vi"]}
            if cur["state"] not in ("APPROVED", "SIMULATED"):
                return {"status_code": 400, "error": f"Chỉ được thực thi kế hoạch đã phê duyệt (APPROVED/SIMULATED); hiện tại '{cur['state']}'."}
            if expected_version is not None and int(expected_version) != int(cur["version"]):
                return {"status_code": 409, "error_code": "PLAN_VERSION_CONFLICT", "error": f"Kế hoạch đã đổi sang v{cur['version']} (bạn gửi v{expected_version})."}
            if expected_hash and str(expected_hash) != str(cur["canonical_hash"]):
                return {"status_code": 409, "error_code": "PLAN_HASH_CONFLICT", "error": "Nội dung kế hoạch không khớp bản băm đã duyệt."}
            if cur.get("approved_hash") and cur["approved_hash"] != cur["canonical_hash"]:
                return {"status_code": 409, "error_code": "APPROVAL_STALE", "error": "Phê duyệt cũ đã mất hiệu lực do nội dung thay đổi."}

            has_isolated_job = any(s.get("tool_code") == "rerun_isolated_registered_job" for s in cur["steps"])
            if mode_u == "REAL_EXECUTION" and has_isolated_job and not confirm_execution:
                return {"status_code": 400, "error": "Bắt buộc xác nhận thực thi riêng (confirm_execution=true) cho tác vụ chạy lại job cô lập."}

            run_id = f"RUN-{uuid.uuid4().hex[:8].upper()}"
            trace_id = f"TRC-{uuid.uuid4().hex[:10].upper()}"
            now = _now_iso()
            cancel_val = False if self._is_pg else 0
            self.con.execute(
                "INSERT INTO sp18_execution_run("
                "run_id, plan_id, plan_version, approved_hash, incident_id, domain, mode, status, actor_id, trace_id, "
                "idempotency_key, worker_id, fencing_token, lease_expires_at, attempt_count, max_retries, cancel_requested, "
                "external_job_id, steps_result_json, evidence_json, error_clean, created_at, started_at, finished_at, updated_at, om_verified_until"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,0,NULL,0,1,?,NULL,'[]','{}',NULL,?,NULL,NULL,?,?)",
                (
                    run_id, plan_id, int(cur["version"]), cur["canonical_hash"], cur["incident_id"], cur["domain"],
                    mode_u, "QUEUED", user["user_id"], trace_id, idem, None, cancel_val, now, now, user.get("om_verified_until"),
                ),
            )
            self.svc._audit(user["user_id"], user["role"], f"sp18_run_enqueue_{mode_u.lower()}", "plan_run", run_id, cur["domain"], None, "QUEUED", f"Xếp hàng {mode_u} cho {plan_id} v{cur['version']} (trace={trace_id})")
            self.con.commit()

        if run_immediately:
            claimed = self.claim_next_run(worker_id=worker_id, target_run_id=run_id)
            if claimed:
                res_run = self.execute_run(run_id, worker_id=worker_id, fencing_token=claimed["fencing_token"])
                return {"status_code": 200, "run": res_run}
        row = self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()
        return {"status_code": 202, "run": self._row_to_run(row)}

    def claim_next_run(self, *, worker_id: str, lease_ttl_s: int = 60, target_run_id: str | None = None) -> dict[str, Any] | None:
        """Nhận tác vụ nguyên tử kèm kiểm tra F-96 (approval/version/hash/IAM/incident) ngay khi claim."""
        with self._lock:
            now_dt = _now_dt()
            now_iso = now_dt.isoformat(timespec="microseconds")
            exp_iso = (now_dt + timedelta(seconds=max(5, int(lease_ttl_s)))).isoformat(timespec="microseconds")
            if target_run_id:
                row = self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (target_run_id,)).fetchone()
            else:
                row = self.con.execute("SELECT * FROM sp18_execution_run WHERE status='QUEUED' ORDER BY created_at ASC LIMIT 1").fetchone()
            if not row or row["status"] != "QUEUED":
                return None

            r_dict = self._row_to_run(row)
            ok_guard, _rev, _inc, _actor, guard_msg = self._validate_run_authorization_and_approval(r_dict)
            if not ok_guard:
                self.con.execute(
                    "UPDATE sp18_execution_run SET status='BLOCKED', error_clean=?, finished_at=?, updated_at=? WHERE run_id=? AND status='QUEUED'",
                    (guard_msg, now_iso, now_iso, row["run_id"]),
                )
                self.svc._audit(worker_id, "BoundedExecutor", "sp18_run_blocked_at_claim", "plan_run", row["run_id"], row["domain"], "QUEUED", "BLOCKED", guard_msg)
                self.con.commit()
                return None

            new_fence = int(row["fencing_token"] or 0) + 1
            cur = self.con.execute(
                "UPDATE sp18_execution_run SET status='CLAIMED', worker_id=?, fencing_token=?, lease_expires_at=?, "
                "attempt_count=attempt_count+1, updated_at=? WHERE run_id=? AND status='QUEUED' AND fencing_token=?",
                (worker_id, new_fence, exp_iso, now_iso, row["run_id"], int(row["fencing_token"] or 0)),
            )
            self.con.commit()
            if int(cur.rowcount or 0) != 1:
                return None
            return self._row_to_run(self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (row["run_id"],)).fetchone())

    def _init_pending_steps(self, plan: dict[str, Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for idx, step in enumerate(plan["steps"]):
            out.append({
                "step_id": str(step.get("step_id") or f"S{idx + 1}"),
                "step_index": idx,
                "tool_code": str(step.get("tool_code") or "manual_review"),
                "label": str(step.get("label") or ""),
                "status": "PENDING",
                "started_at": None,
                "finished_at": None,
                "detail": "Chưa thực hiện",
            })
        return out

    @staticmethod
    def _progress_meta(mode: str, steps_res: list[dict[str, Any]], expected_step_count: int) -> dict[str, Any]:
        done_set = {"PRECHECK_OK"} if mode == "DRY_RUN" else DONE_STEP
        total = max(int(expected_step_count or 0), len(steps_res))
        completed = sum(1 for s in steps_res if str(s.get("status") or "") in done_set)
        pending = sum(1 for s in steps_res if str(s.get("status") or "") in ("PENDING", "AWAITING_MANUAL_CONFIRMATION"))
        waiting_step = next((s.get("step_id") for s in steps_res if s.get("status") == "AWAITING_MANUAL_CONFIRMATION"), None)
        return {
            "total_steps": total,
            "completed_steps": completed,
            "pending_steps": pending,
            "progress_text": f"{completed}/{total}",
            "waiting_step_id": waiting_step,
        }

    def _execute_steps_loop(
        self,
        *,
        run_id: str,
        worker_id: str,
        fencing_token: int,
        run_data: dict[str, Any],
        plan: dict[str, Any],
        inc: dict[str, Any],
        actor_user: dict[str, Any],
        results: list[dict[str, Any]],
        before_snapshot: dict[str, Any],
        evidence_ids: list[str],
    ) -> dict[str, Any]:
        mode = run_data["mode"]
        orig_ev = inc.get("original_evidence") or {}
        err_msg: str | None = None
        done_set = {"PRECHECK_OK"} if mode == "DRY_RUN" else DONE_STEP

        # Đảm bảo steps_result luôn có đủ toàn bộ các bước theo kế hoạch
        if len(results) < len(plan["steps"]):
            existing_ids = {str(r.get("step_id") or "") for r in results}
            for idx, step in enumerate(plan["steps"]):
                sid = str(step.get("step_id") or f"S{idx + 1}")
                if sid not in existing_ids:
                    results.append({
                        "step_id": sid, "step_index": idx,
                        "tool_code": str(step.get("tool_code") or "manual_review"),
                        "label": str(step.get("label") or ""),
                        "status": "PENDING", "started_at": None, "finished_at": None,
                        "detail": "Chưa thực hiện",
                    })

        for idx, step in enumerate(plan["steps"]):
            sid = str(step.get("step_id") or f"S{idx + 1}")
            st_res = results[idx]
            # F-99: TUYỆT ĐỐI KHÔNG chạy lại bước đã hoàn tất!
            if str(st_res.get("status") or "") in done_set:
                continue

            # F-96: Kiểm tra lại quyền, approval, version, hash, incident & fencing token TRƯỚC MỖI BƯỚC!
            with self._lock:
                cur_row = self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()
                if not cur_row:
                    break
                cur_rd = self._row_to_run(cur_row)
                ok_step, _p_chk, inc_fresh, _u_chk, msg_chk = self._validate_run_authorization_and_approval(
                    cur_rd, worker_id=worker_id, fencing_token=fencing_token
                )
                if cur_rd.get("cancel_requested"):
                    err_msg = "Người vận hành đã hủy tác vụ giữa chừng."
                    st_res.update({"status": "CANCELLED", "detail": err_msg, "finished_at": _now_iso()})
                    break
                if not ok_step:
                    err_msg = msg_chk
                    st_res.update({"status": "BLOCKED", "detail": msg_chk, "finished_at": _now_iso()})
                    break
                inc = inc_fresh or inc
                orig_ev = inc.get("original_evidence") or {}
                # Mỗi bước có trọn 60 giây: bước trước chậm không được làm bước sau mất chỗ sau khi dữ liệu đã đổi
                self.con.execute("UPDATE sp18_execution_run SET lease_expires_at=? WHERE run_id=? AND worker_id=? AND fencing_token=?",
                                 ((datetime.now(timezone.utc) + timedelta(seconds=60)).isoformat(timespec="microseconds"), run_id, worker_id, int(fencing_token)))
                self.con.commit()

            step_ext_job_id: str | None = None
            t_code = str(step.get("tool_code") or "manual_review")
            params = step.get("params") or {}
            st_start = _now_iso()
            # Bước sửa dữ liệu còn ở phía sau: đo trước khi sửa là để xác nhận lỗi, không phải để nghiệm thu
            repairs_ahead = [r for r, s in zip(results[idx + 1:], plan["steps"][idx + 1:]) if s.get("tool_code") == REPAIR_TOOL and r.get("status") not in DONE_STEP]
            st_res.update({"step_id": sid, "step_index": idx, "tool_code": t_code, "label": str(step.get("label") or ""), "started_at": st_start})

            if mode == "DRY_RUN":
                if t_code == "rerun_isolated_registered_job":
                    jcode = str(params.get("job_code") or "")
                    _handler, preview, why = self._resolve_job(step, plan, inc)
                    st_res.update({"status": "BLOCKED" if why else "PRECHECK_OK", "job_code": jcode,
                                   "detail": why or f"Job cô lập '{jcode}' đã đăng ký và sẵn sàng (dry-run không ghi dữ liệu)."})
                    if preview:
                        try:
                            pv = preview()
                            st_res.update({"detail": pv["detail"], "evidence": {k: pv[k] for k in ("rows_before", "rows_after")}})
                        except Exception as exc:
                            why = str(exc) if isinstance(exc, ValueError) else f"Không xem trước được: {sp22_conn.explain_failure(exc)[1]}"
                            st_res.update({"status": "BLOCKED", "detail": why})
                    if st_res["status"] == "BLOCKED":
                        err_msg = st_res["detail"]
                        st_res["finished_at"] = _now_iso()
                        break
                elif t_code == "check_registered_source":
                    cid = str(params.get("conn_id") or orig_ev.get("conn_id") or "")
                    conn_ok = bool(cid and self.svc.config_store.get_connection(cid))
                    st_res["status"] = "PRECHECK_OK" if conn_ok else "UNVERIFIED"
                    st_res["detail"] = f"Kết nối '{cid}' tồn tại trong registry (chỉ đọc)." if conn_ok else "Chưa liên kết conn_id nguồn đã đăng ký."
                else:
                    st_res["status"] = "PRECHECK_OK"
                    st_res["detail"] = f"Đủ điều kiện chạy bước '{t_code}' trên {inc['asset_fqn']} (dry-run không đổi dữ liệu)."
            else:
                if t_code == "check_registered_source":
                    cid = str(params.get("conn_id") or orig_ev.get("conn_id") or "").strip()
                    tbl = str(params.get("table_name") or orig_ev.get("table_name") or "").strip()
                    src_cid = str(orig_ev.get("conn_id") or "")
                    conn = self.svc.config_store.get_connection(cid) if cid else None
                    if src_cid and cid != src_cid:
                        st_res["status"] = "FAILED"
                        st_res["detail"] = f"Kết nối '{cid}' không phải nguồn của sự cố ('{src_cid}')."
                    elif conn and str(conn.get("status") or "").upper() == "DISABLED":
                        st_res["status"] = "FAILED"
                        st_res["detail"] = f"Kết nối '{cid}' đang tắt; quản trị viên cần bật lại trước khi kiểm tra nguồn."
                    elif not conn:
                        st_res["status"] = "UNVERIFIED"
                        st_res["detail"] = f"Chưa đăng ký hoặc không tìm thấy kết nối '{cid or 'rỗng'}' để kiểm tra nguồn thật."
                    else:
                        # SP24-F13: đây là lượt thực thi đã được duyệt và bước đo lại cũng mở kết nối thật; trước đây chỉ xem cấu hình nên CSDL máy chủ luôn "chưa xác minh"
                        disc: dict[str, Any] = {}
                        try:
                            tr = self.svc.config_store.test_saved_connection(cid, live_access=True)
                            if tr.get("ok") and tbl:
                                disc = self.svc.config_store.discover_saved_connection(cid, live_access=True, search=tbl, limit=50)
                                if disc.get("error"):
                                    tr = {**tr, "ok": False, "error": disc["error"]}
                        except ValueError as exc:  # thiếu mật khẩu, kho khóa hoặc kết nối vừa bị tắt: ghi vào bước, không để lượt chạy kẹt ở RUNNING
                            tr = {"ok": False, "error": str(exc)}
                        if tr.get("mode") == "missing_driver":
                            st_res["status"] = "UNVERIFIED"
                            st_res["detail"] = str(tr.get("error") or "Thiếu driver kết nối nguồn.")
                        elif tr.get("mode") == "dry_run_ready":
                            st_res["status"] = "UNVERIFIED"
                            st_res["detail"] = "CSDL máy chủ mới kiểm tra cấu hình — chưa xác minh truy cập thật."
                        elif tr.get("ok"):
                            # Chỉ so tên bảng thì bảng cùng tên ở schema khác sẽ bị nhận nhầm
                            schema = str(orig_ev.get("schema_name") or "")
                            tbl_ok = not tbl or any(t.get("table") == tbl and (not schema or t.get("schema") == schema) for t in (disc.get("tables") or []))
                            st_res["status"] = "EXECUTED" if tbl_ok else "FAILED"
                            st_res["detail"] = (
                                f"Kết nối được và bảng {tbl} đọc được." if tbl else "Kết nối được."
                                if tbl_ok else f"Kết nối '{cid}' mở được nhưng không tìm thấy bảng '{tbl}'."
                            )
                        else:
                            st_res["status"] = "FAILED"
                            st_res["detail"] = str(tr.get("error") or "Không thể truy cập nguồn dữ liệu.")
                        st_res["evidence"] = {"conn_id": cid, "table_name": tbl, "ok": tr.get("ok"), "verification_status": tr.get("verification_status")}

                elif t_code == "remeasure_monitor_period":
                    req_obs = str(params.get("observed_for") or "").strip() or None
                    rem_resp = self.svc._run_remeasure_internal(
                        actor_user, inc["incident_id"],
                        plan_ctx={"plan_id": run_data["plan_id"], "plan_version": run_data["plan_version"], "run_id": run_id},
                        requested_observed_for=req_obs,
                    )
                    if rem_resp.get("error_code") == "CROSS_PERIOD_REMEASURE_REJECTED":
                        st_res["status"] = "BLOCKED"
                        st_res["error_code"] = "CROSS_PERIOD_REMEASURE_REJECTED"
                        st_res["detail"] = str(rem_resp.get("error") or "Từ chối đo lại chéo kỳ.")
                        st_res["evidence"] = {
                            "incident_id": inc["incident_id"],
                            "monitor_id": inc["monitor_id"],
                            "plan_id": run_data["plan_id"],
                            "plan_version": run_data["plan_version"],
                            "run_id": run_id,
                            "incident_observed_for": rem_resp.get("incident_observed_for"),
                            "requested_observed_for": rem_resp.get("requested_observed_for"),
                        }
                        err_msg = st_res["detail"]
                        st_res["finished_at"] = _now_iso()
                        break

                    rem_ev = rem_resp.get("remeasure_evidence") or {}
                    ev_id = rem_ev.get("evidence_id")
                    actual_obs = str(rem_ev.get("observed_for") or rem_ev.get("partition_date") or "").strip()
                    if ev_id:
                        evidence_ids.append(ev_id)
                    r_stat = str(rem_ev.get("status") or rem_ev.get("stat_status") or "UNKNOWN").upper()
                    val = rem_ev.get("observed_value")
                    measured = sp12_col.plain_value(inc["dq_code"], val) if isinstance(val, (int, float)) else "không có số đo"
                    if rem_resp.get("status_code") == 503 or r_stat == "UNAVAILABLE":
                        st_res["status"] = "FAILED"
                        st_res["detail"] = str(rem_resp.get("error") or "Nguồn mất kết nối khi đo lại.")
                    elif r_stat == "PASS":
                        st_res["status"] = "EXECUTED"
                        st_res["detail"] = f"Đo lại kỳ {actual_obs}: {measured}, đã đạt."
                        for r in repairs_ahead:
                            r.update({"status": "SKIPPED", "finished_at": _now_iso(), "detail": f"Không sửa vì kỳ {actual_obs} đo lại đã đạt."})
                    elif repairs_ahead and r_stat in ("WARN", "FAIL", "INSUFFICIENT_DATA"):
                        st_res["status"] = "EXECUTED"
                        st_res["detail"] = f"Đo lại kỳ {actual_obs}: {measured}, vẫn còn lỗi. Chuyển sang bước sửa."
                    elif r_stat in ("INSUFFICIENT_DATA", "SKIP", "UNKNOWN"):
                        st_res["status"] = "UNVERIFIED"
                        st_res["detail"] = f"Đo lại kỳ {actual_obs}: chưa đủ dữ liệu để kết luận."
                    else:
                        st_res["status"] = "FAILED"
                        st_res["detail"] = f"Đo lại kỳ {actual_obs}: {measured}, vẫn chưa đạt."
                    st_res["evidence"] = {
                        "evidence_id": ev_id,
                        "incident_id": rem_ev.get("incident_id") or inc["incident_id"],
                        "monitor_id": rem_ev.get("monitor_id") or inc["monitor_id"],
                        "plan_id": rem_ev.get("plan_id") or run_data["plan_id"],
                        "plan_version": rem_ev.get("plan_version") or run_data["plan_version"],
                        "run_id": rem_ev.get("run_id") or run_id,
                        "observed_for": actual_obs,
                        "measured_at": rem_ev.get("measured_at"),
                        "status": r_stat,
                        "observed_value": rem_ev.get("observed_value"),
                        "source": rem_ev.get("source"),
                    }

                elif t_code == "verify_downstream_impact":
                    dns = inc.get("downstreams") or []
                    ver_set = set(inc.get("verified_downstreams") or [])
                    open_dn_incs = []
                    if dns:
                        dn_fqns = [d["fqn"] for d in dns]
                        ph = ",".join(["?"] * len(dn_fqns))
                        open_rows = self.con.execute(
                            f"SELECT incident_id, asset_fqn FROM spm05_incident WHERE asset_fqn IN ({ph}) AND incident_status NOT IN ('RESOLVED','CLOSED') AND incident_id != ?",
                            (*dn_fqns, inc["incident_id"]),
                        ).fetchall()
                        open_dn_incs = [dict(r) for r in open_rows]
                    unver = [d["fqn"] for d in dns if d["fqn"] not in ver_set]
                    if open_dn_incs:
                        st_res["status"] = "FAILED"
                        st_res["detail"] = f"Còn {len(open_dn_incs)} sự cố đang mở ở bảng downstream."
                    elif unver:
                        st_res["status"] = "UNVERIFIED"
                        st_res["detail"] = f"Còn {len(unver)}/{len(dns)} bảng downstream chưa được xác nhận là đã phục hồi."
                    else:
                        st_res["status"] = "EXECUTED"
                        st_res["detail"] = f"Đã kiểm tra {len(dns)} bảng và báo cáo downstream, không có sự cố mở." if dns else "Không có bảng hay báo cáo nào phía sau."
                    st_res["evidence"] = {"downstream_count": len(dns), "unverified_downstreams": unver, "open_downstream_incidents": open_dn_incs}

                elif t_code == "rerun_isolated_registered_job":
                    jcode = str(params.get("job_code") or "")
                    handler, _preview, why = self._resolve_job(step, plan, inc)
                    if handler is None:
                        st_res["status"] = "BLOCKED"
                        st_res["detail"] = why
                        err_msg = st_res["detail"]
                        st_res["finished_at"] = _now_iso()
                        break
                    dedup_key = f"{run_data['plan_id']}:v{run_data['plan_version']}:{sid}:{jcode}:{params.get('partition_date') or ''}"
                    other_ext_ids = {
                        str(r.get("external_job_id") or "").strip()
                        for j, r in enumerate(results)
                        if j != idx and str(r.get("external_job_id") or "").strip()
                    }
                    # F-106: Reset định danh cho mỗi external step mới, tuyệt đối không thừa kế từ run/bước trước
                    step_ext_job_id = None
                    st_res["job_code"] = jcode
                    st_res["job_dedup_key"] = dedup_key
                    st_res["external_job_id"] = None
                    st_res["external_job_id_verified"] = False
                    try:
                        jres = handler({
                            "run_id": run_id, "trace_id": run_data["trace_id"], "job_dedup_key": dedup_key,
                            "partition_date": params.get("partition_date") or orig_ev.get("observed_for") or "",
                            "asset_fqn": inc["asset_fqn"],
                        })
                        raw_ext_id = str(jres.get("external_job_id") or "").strip() or None
                        if raw_ext_id and raw_ext_id in other_ext_ids:
                            step_ext_job_id = None
                            st_res["external_job_id"] = None
                            st_res["external_job_id_verified"] = False
                            st_res["status"] = "NEEDS_RECONCILE"
                            st_res["detail"] = f"Trùng external_job_id '{raw_ext_id}' với bước khác — từ chối gắn định danh và giữ NEEDS_RECONCILE."
                            err_msg = st_res["detail"]
                            st_res["finished_at"] = None
                            with self._lock:
                                pm = self._progress_meta(mode, results, len(plan["steps"]))
                                cp_ev = {**run_data.get("evidence", {}), "mode": mode, "step_count": len(results), **pm, "before_snapshot": before_snapshot, "evidence_ids": list(dict.fromkeys(str(e) for e in evidence_ids if e))}
                                self.con.execute(
                                    "UPDATE sp18_execution_run SET steps_result_json=?, evidence_json=?, external_job_id=NULL, updated_at=? WHERE run_id=? AND worker_id=? AND fencing_token=?",
                                    (json.dumps(results, ensure_ascii=False), json.dumps(cp_ev, ensure_ascii=False), _now_iso(), run_id, worker_id, int(fencing_token)),
                                )
                                self.con.commit()
                            break
                        step_ext_job_id = raw_ext_id
                        st_res["external_job_id"] = step_ext_job_id
                        st_res["external_job_id_verified"] = bool(step_ext_job_id)
                        if jres.get("status") == "UNKNOWN_OUTCOME":
                            st_res["status"] = "NEEDS_RECONCILE"
                            st_res["detail"] = str(jres.get("detail") or "Mất phản hồi sau khi job ngoài đã nhận — cần đối soát trước khi thử lại.")
                            err_msg = st_res["detail"]
                            st_res["finished_at"] = None
                            with self._lock:
                                pm = self._progress_meta(mode, results, len(plan["steps"]))
                                cp_ev = {**run_data.get("evidence", {}), "mode": mode, "step_count": len(results), **pm, "before_snapshot": before_snapshot, "evidence_ids": list(dict.fromkeys(str(e) for e in evidence_ids if e))}
                                self.con.execute(
                                    "UPDATE sp18_execution_run SET steps_result_json=?, evidence_json=?, external_job_id=?, updated_at=? WHERE run_id=? AND worker_id=? AND fencing_token=?",
                                    (json.dumps(results, ensure_ascii=False), json.dumps(cp_ev, ensure_ascii=False), step_ext_job_id, _now_iso(), run_id, worker_id, int(fencing_token)),
                                )
                                self.con.commit()
                            break
                        st_res["status"] = "EXECUTED" if jres.get("ok") else "FAILED"
                        st_res["detail"] = str(jres.get("detail") or "")
                        st_res["evidence"] = jres.get("evidence") or {}
                        if not jres.get("ok"):
                            err_msg = st_res["detail"]
                            st_res["finished_at"] = _now_iso()
                            break
                    except Exception as exc:
                        step_ext_job_id = None
                        st_res["external_job_id"] = None
                        st_res["external_job_id_verified"] = False
                        st_res["status"] = "NEEDS_RECONCILE"
                        st_res["detail"] = f"Lỗi không rõ trạng thái job ngoài ({type(exc).__name__}): {str(exc)[:180]}"
                        err_msg = st_res["detail"]
                        st_res["finished_at"] = None
                        with self._lock:
                            pm = self._progress_meta(mode, results, len(plan["steps"]))
                            cp_ev = {**run_data.get("evidence", {}), "mode": mode, "step_count": len(results), **pm, "before_snapshot": before_snapshot, "evidence_ids": list(dict.fromkeys(str(e) for e in evidence_ids if e))}
                            self.con.execute(
                                "UPDATE sp18_execution_run SET steps_result_json=?, evidence_json=?, external_job_id=NULL, updated_at=? WHERE run_id=? AND worker_id=? AND fencing_token=?",
                                (json.dumps(results, ensure_ascii=False), json.dumps(cp_ev, ensure_ascii=False), _now_iso(), run_id, worker_id, int(fencing_token)),
                            )
                            self.con.commit()
                        break
                else:
                    st_res["status"] = "AWAITING_MANUAL_CONFIRMATION"
                    st_res["detail"] = f"Chờ người vận hành xác nhận thủ công bước: {step.get('label', '')}"
                    st_res["finished_at"] = None
                    # F-99: Lưu checkpoint toàn bộ tiến độ (bao gồm các bước PENDING còn lại) trước khi tạm dừng!
                    with self._lock:
                        pm = self._progress_meta(mode, results, len(plan["steps"]))
                        cp_ev = {**run_data.get("evidence", {}), "mode": mode, "step_count": len(results), **pm, "before_snapshot": before_snapshot, "evidence_ids": list(dict.fromkeys(str(e) for e in evidence_ids if e))}
                        self.con.execute(
                            "UPDATE sp18_execution_run SET steps_result_json=?, evidence_json=?, updated_at=? WHERE run_id=? AND worker_id=? AND fencing_token=?",
                            (json.dumps(results, ensure_ascii=False), json.dumps(cp_ev, ensure_ascii=False), _now_iso(), run_id, worker_id, int(fencing_token)),
                        )
                        self.con.commit()
                    break

            st_res["finished_at"] = _now_iso()
            if st_res["status"] == "FAILED" and repairs_ahead:
                err_msg = st_res["detail"] + " Dừng trước bước sửa, dữ liệu chưa bị thay đổi."
                break
            # F-99 & F-106: Checkpoint ngay sau mỗi bước xong; chỉ gắn step_ext_job_id của chính bước vừa chạy
            with self._lock:
                pm = self._progress_meta(mode, results, len(plan["steps"]))
                cp_ev = {**run_data.get("evidence", {}), "mode": mode, "step_count": len(results), **pm, "before_snapshot": before_snapshot, "evidence_ids": list(dict.fromkeys(str(e) for e in evidence_ids if e))}
                self.con.execute(
                    "UPDATE sp18_execution_run SET steps_result_json=?, evidence_json=?, external_job_id=?, updated_at=? WHERE run_id=? AND worker_id=? AND fencing_token=?",
                    (json.dumps(results, ensure_ascii=False), json.dumps(cp_ev, ensure_ascii=False), step_ext_job_id, _now_iso(), run_id, worker_id, int(fencing_token)),
                )
                self.con.commit()

        overall = self._aggregate_run_status(mode, results, len(plan["steps"]))
        pm = self._progress_meta(mode, results, len(plan["steps"]))
        # F-106: Khi đang NEEDS_RECONCILE, external_job_id cấp run chỉ phản ánh bước cần đối soát (có thể None)
        reconcile_steps = [r for r in results if str(r.get("status") or "") == "NEEDS_RECONCILE"]
        if reconcile_steps:
            final_ext_id = str(reconcile_steps[0].get("external_job_id") or "").strip() or None
        else:
            ext_vals = [
                str(r.get("external_job_id") or "").strip()
                for r in results
                if r.get("tool_code") == "rerun_isolated_registered_job" and str(r.get("external_job_id") or "").strip()
            ]
            final_ext_id = ext_vals[-1] if ext_vals else None
        with self._lock:
            inc_end_row = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (run_data["incident_id"],)).fetchone()
            inc_end = self.svc._row_to_incident(inc_end_row) if inc_end_row else inc
        end_rem = inc_end.get("remeasure_evidence") or {}
        after_snapshot = {
            "incident_status": inc_end["incident_status"],
            "recovery_status": inc_end["recovery_status"],
            "observed_value": end_rem.get("observed_value", before_snapshot.get("observed_value")),
            "status": end_rem.get("status", before_snapshot.get("status")),
            "latest_evidence_id": end_rem.get("evidence_id"),
            "unverified_downstreams": [d["fqn"] for d in (inc_end.get("downstreams") or []) if d["fqn"] not in (inc_end.get("verified_downstreams") or [])],
            "captured_at": _now_iso(),
        }
        evidence_summary = {
            "mode": mode,
            "source_mutated": any(r.get("tool_code") == "rerun_isolated_registered_job" and (r.get("evidence") or {}).get("repair_id") and r.get("status") == "EXECUTED" for r in results),
            "step_count": len(results),
            **pm,
            "executed_at": after_snapshot["captured_at"],
            "before_snapshot": before_snapshot,
            "after_snapshot": after_snapshot,
            "evidence_ids": list(dict.fromkeys(str(eid) for eid in evidence_ids if eid)),
            "unverified_downstreams": list(dict.fromkeys(after_snapshot["unverified_downstreams"])),
            "blocked_reason": err_msg if overall in ("BLOCKED", "FAILED", "NEEDS_RECONCILE") else None,
            "summary": (
                f"Dry-run kiểm tra {pm['progress_text']} bước: {overall} (không ghi dữ liệu nguồn)."
                if mode == "DRY_RUN"
                else f"Thực thi {pm['progress_text']} bước trên v{run_data['plan_version']}: {overall} (không tự đóng sự cố)."
            ),
        }
        return self._finish_run(run_id, worker_id, fencing_token, overall, results, evidence_summary, err_msg, final_ext_id)

    def execute_run(self, run_id: str, *, worker_id: str, fencing_token: int) -> dict[str, Any]:
        """F-96, F-97, F-99 & F-100: Thực thi thật từng bước trên đúng revision đã duyệt, persist đầy đủ PENDING."""
        with self._lock:
            row = self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()
            if not row:
                raise KeyError(f"Không tìm thấy run '{run_id}'")
            run_data = self._row_to_run(row)
            if str(run_data.get("worker_id") or "") != worker_id or int(run_data.get("fencing_token") or 0) != int(fencing_token):
                raise RuntimeError("Worker mất quyền sở hữu lease (fencing_token không khớp).")
            if run_data.get("cancel_requested"):
                now = _now_iso()
                self.con.execute("UPDATE sp18_execution_run SET status='CANCELLED', finished_at=?, updated_at=?, error_clean='Đã hủy trước khi thực thi' WHERE run_id=?", (now, now, run_id))
                self.con.commit()
                return self._row_to_run(self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone())

            ok_guard, plan, inc, actor_user, guard_msg = self._validate_run_authorization_and_approval(
                run_data, worker_id=worker_id, fencing_token=fencing_token
            )
            if not ok_guard or not plan or not inc or not actor_user:
                return self._finish_run(run_id, worker_id, fencing_token, "BLOCKED", [], {"mode": run_data["mode"], "blocked_reason": guard_msg}, guard_msg, None)

            started_at = _now_iso()
            results = self._init_pending_steps(plan)
            pm = self._progress_meta(run_data["mode"], results, len(plan["steps"]))
            orig_ev = inc.get("original_evidence") or {}
            prev_rem = inc.get("remeasure_evidence") or {}
            before_snapshot = {
                "incident_status": inc["incident_status"],
                "recovery_status": inc["recovery_status"],
                "observed_value": prev_rem.get("observed_value", orig_ev.get("observed_value")),
                "status": prev_rem.get("status", orig_ev.get("status")),
                "original_evidence_id": orig_ev.get("evidence_id"),
                "unverified_downstreams": [d["fqn"] for d in (inc.get("downstreams") or []) if d["fqn"] not in (inc.get("verified_downstreams") or [])],
                "captured_at": started_at,
            }
            init_ev = {"mode": run_data["mode"], **pm, "before_snapshot": before_snapshot, "evidence_ids": []}
            self.con.execute(
                "UPDATE sp18_execution_run SET status='RUNNING', started_at=?, steps_result_json=?, evidence_json=?, updated_at=? WHERE run_id=?",
                (started_at, json.dumps(results, ensure_ascii=False), json.dumps(init_ev, ensure_ascii=False), started_at, run_id),
            )
            self.con.commit()
            run_data["started_at"] = started_at
            run_data["evidence"] = init_ev

        return self._execute_steps_loop(
            run_id=run_id, worker_id=worker_id, fencing_token=fencing_token,
            run_data=run_data, plan=plan, inc=inc, actor_user=actor_user,
            results=results, before_snapshot=before_snapshot, evidence_ids=[],
        )

    @staticmethod
    def _aggregate_run_status(mode: str, results: list[dict[str, Any]], expected_step_count: int | None = None) -> str:
        statuses = [str(r.get("status") or "") for r in results]
        s_set = set(statuses)
        if not results:
            return "FAILED"
        if "BLOCKED" in s_set:
            return "BLOCKED"
        if "NEEDS_RECONCILE" in s_set:
            return "NEEDS_RECONCILE"
        if "CANCELLED" in s_set:
            return "CANCELLED"
        if "FAILED" in s_set:
            return "FAILED"
        if "AWAITING_MANUAL_CONFIRMATION" in s_set:
            return "WAITING_MANUAL"
        if "UNVERIFIED" in s_set:
            return "UNVERIFIED"
        if "PENDING" in s_set:
            return "RUNNING"
        target_n = int(expected_step_count) if expected_step_count is not None else len(results)
        if target_n <= 0 or len(results) < target_n:
            return "UNVERIFIED"
        if mode == "DRY_RUN" and s_set <= {"PRECHECK_OK"}:
            return "COMPLETED"
        if mode == "REAL_EXECUTION" and s_set <= DONE_STEP:
            return "COMPLETED"
        return "UNVERIFIED"

    def _finish_run(self, run_id: str, worker_id: str, fencing_token: int, status: str, steps_res: list[dict[str, Any]], ev: dict[str, Any], err_msg: str | None, ext_job_id: str | None) -> dict[str, Any]:
        now = _now_iso()
        with self._lock:
            self.con.execute(
                "UPDATE sp18_execution_run SET status=?, steps_result_json=?, evidence_json=?, error_clean=?, "
                "external_job_id=?, finished_at=?, updated_at=? WHERE run_id=? AND worker_id=? AND fencing_token=?",
                (
                    status, json.dumps(steps_res, ensure_ascii=False), json.dumps(ev, ensure_ascii=False),
                    err_msg, ext_job_id, (None if status in ("WAITING_MANUAL", "NEEDS_RECONCILE") else now), now, run_id, worker_id, int(fencing_token),
                ),
            )
            run_row = self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()
            # F-96: Chỉ cập nhật SIMULATED lên đúng (plan_id, plan_version) nếu nó vẫn là latest!
            if run_row and run_row["mode"] == "DRY_RUN" and status == "COMPLETED":
                rev = self.get_revision(run_row["plan_id"], int(run_row["plan_version"]))
                latest = self.get_latest_revision(run_row["plan_id"])
                if rev and latest and int(latest["version"]) == int(rev["version"]) and rev["state"] == "APPROVED":
                    rev_upd = {**rev, "state": "SIMULATED", "updated_at": now}
                    self.con.execute(
                        "UPDATE sp18_plan_revision SET state='SIMULATED', updated_at=? WHERE plan_id=? AND version=?",
                        (now, rev["plan_id"], rev["version"]),
                    )
                    self._sync_legacy_plan_table(rev_upd, sim_result_json=json.dumps({**ev, "mode": "REAL_DRY_RUN_PRECHECK"}, ensure_ascii=False))
                    self.con.execute("UPDATE spm05_incident SET approval_status='SIMULATED', version=version+1 WHERE incident_id=?", (rev["incident_id"],))
            self.svc._audit(
                worker_id, "BoundedExecutor", f"sp18_run_{status.lower()}", "plan_run", run_id,
                str(run_row["domain"]) if run_row else "all", "RUNNING", status, ev.get("summary") or err_msg or status,
            )
            self.con.commit()
            return self._row_to_run(run_row)

    def confirm_manual_step(self, session_id: str, run_id: str, *, step_id: str = "", note: str = "") -> dict[str, Any]:
        """F-99 & F-105: Xác nhận bước thủ công (WAITING_MANUAL) với hợp đồng step_id bắt buộc,
        chống trùng/đồng thời bằng fencing token, kiểm tra lại revision/hash/IAM, sau đó TỰ ĐỘNG resume các bước PENDING còn lại!"""
        req_step_id = str(step_id or "").strip()
        with self._lock:
            row = self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy run '{run_id}'"}
            auth = self.svc.iam.authorize(session_id, "execute_plan", domain=row["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            # SP-21.6: Kiểm tra PDP cho caller trên đúng asset_id của sự cố trước khi chấp nhận xác nhận thủ công
            sp21 = getattr(self.svc, "sp21", None)
            inc_for_pdp = self.con.execute("SELECT asset_id, asset_fqn FROM spm05_incident WHERE incident_id=?", (row["incident_id"],)).fetchone()
            if sp21 is not None and inc_for_pdp is not None:
                pdp_caller = sp21.pdp.evaluate(
                    auth["user"],
                    asset_id=inc_for_pdp["asset_id"],
                    domain=row["domain"],
                    asset_type="table",
                    action="execute_plan",
                )
                if not pdp_caller["allowed"]:
                    now_blk = _now_iso()
                    blk_msg = f"BLOCKED (SP-21 PDP): Caller '{auth['user']['user_id']}' bị từ chối ({pdp_caller['reason_code']}): {pdp_caller['reason_vi']}"
                    self.con.execute(
                        "UPDATE sp18_execution_run SET status='BLOCKED', error_clean=?, finished_at=?, updated_at=? WHERE run_id=? AND status='WAITING_MANUAL'",
                        (blk_msg, now_blk, now_blk, run_id),
                    )
                    self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_run_blocked_at_manual_resume", "plan_run", run_id, row["domain"], "WAITING_MANUAL", "BLOCKED", blk_msg)
                    self.con.commit()
                    return {
                        "status_code": 403,
                        "error_code": pdp_caller["reason_code"],
                        "error": blk_msg,
                        "run": self._row_to_run(self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()),
                    }
            if not req_step_id:
                self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_manual_confirm_rejected", "plan_run", run_id, row["domain"], row["status"], row["status"], "Từ chối xác nhận thủ công: thiếu step_id (MISSING_STEP_ID)")
                self.con.commit()
                return {"status_code": 400, "error_code": "MISSING_STEP_ID", "error": "Bắt buộc truyền step_id cần xác nhận thủ công."}
            if not str(note or "").strip():
                return {"status_code": 400, "error_code": "MISSING_CONFIRM_NOTE", "error": "Bắt buộc nhập ghi chú xác nhận cho bước thủ công."}
            run_data = self._row_to_run(row)
            steps = list(run_data["steps_result"])
            target_step = next((s for s in steps if str(s.get("step_id") or "") == req_step_id), None)
            if target_step is None:
                self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_manual_confirm_rejected", "plan_run", run_id, row["domain"], row["status"], row["status"], f"step_id không hợp lệ: {req_step_id}")
                self.con.commit()
                return {"status_code": 409, "error_code": "INVALID_STEP_ID", "error": f"Không tồn tại bước '{req_step_id}' trong lần chạy '{run_id}'.", "run": run_data}
            t_stat = str(target_step.get("status") or "")
            if t_stat == "MANUAL_CONFIRMED":
                self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_manual_confirm_rejected", "plan_run", run_id, row["domain"], row["status"], row["status"], f"Bước '{req_step_id}' đã được xác nhận trước đó (STEP_ALREADY_CONFIRMED)")
                self.con.commit()
                return {"status_code": 409, "error_code": "STEP_ALREADY_CONFIRMED", "error": f"Bước '{req_step_id}' đã được xác nhận trước đó — không chuyển sang bước tiếp theo.", "run": run_data}
            if row["status"] != "WAITING_MANUAL":
                return {
                    "status_code": 409,
                    "error_code": "MANUAL_CONFIRM_CONFLICT",
                    "error": f"Run '{run_id}' không còn chờ xác nhận thủ công (trạng thái hiện tại: '{row['status']}').",
                    "run": run_data,
                }
            if t_stat != "AWAITING_MANUAL_CONFIRMATION":
                self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_manual_confirm_rejected", "plan_run", run_id, row["domain"], row["status"], row["status"], f"Bước '{req_step_id}' đang ở '{t_stat}', chưa chờ xác nhận")
                self.con.commit()
                return {"status_code": 409, "error_code": "MANUAL_STEP_NOT_AWAITING", "error": f"Bước '{req_step_id}' không ở trạng thái chờ xác nhận thủ công (hiện tại: '{t_stat}').", "run": run_data}

            stale = self._renew_run_verification(run_data, auth["user"])
            if stale:
                return stale
            ok_guard, plan, inc, actor_user, guard_msg = self._validate_run_authorization_and_approval(run_data)
            now_dt = _now_dt()
            now = now_dt.isoformat(timespec="microseconds")
            if not ok_guard or not plan or not inc or not actor_user:
                self.con.execute(
                    "UPDATE sp18_execution_run SET status='BLOCKED', error_clean=?, finished_at=?, updated_at=? WHERE run_id=? AND status='WAITING_MANUAL'",
                    (guard_msg, now, now, run_id),
                )
                self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_run_blocked_at_manual_resume", "plan_run", run_id, row["domain"], "WAITING_MANUAL", "BLOCKED", guard_msg)
                self.con.commit()
                return {
                    "status_code": 409,
                    "error_code": "APPROVAL_INVALIDATED",
                    "error": guard_msg,
                    "run": self._row_to_run(self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()),
                }

            old_fence = int(row["fencing_token"] or 0)
            new_fence = old_fence + 1
            resume_worker = f"sp18-resume-{auth['user']['user_id']}"
            exp_iso = (now_dt + timedelta(seconds=60)).isoformat(timespec="microseconds")
            cur = self.con.execute(
                "UPDATE sp18_execution_run SET status='RUNNING', worker_id=?, fencing_token=?, lease_expires_at=?, updated_at=? "
                "WHERE run_id=? AND status='WAITING_MANUAL' AND fencing_token=?",
                (resume_worker, new_fence, exp_iso, now, run_id, old_fence),
            )
            if int(cur.rowcount or 0) != 1:
                self.con.rollback()
                return {
                    "status_code": 409,
                    "error_code": "MANUAL_CONFIRM_CONFLICT",
                    "error": "Xác nhận bị xung đột đồng thời hoặc đã được xử lý trước đó.",
                }

            target_step["status"] = "MANUAL_CONFIRMED"
            target_step["confirmed_by"] = auth["user"]["user_id"]
            target_step["confirmed_at"] = now
            target_step["detail"] = f"Đã xác nhận thủ công bởi {auth['user']['user_id']}: {note.strip()}"
            target_step["finished_at"] = now

            ev = dict(run_data.get("evidence") or {})
            pm = self._progress_meta(run_data["mode"], steps, len(plan["steps"]))
            ev.update({**pm, "executed_at": now})
            self.con.execute(
                "UPDATE sp18_execution_run SET steps_result_json=?, evidence_json=?, updated_at=? WHERE run_id=? AND worker_id=? AND fencing_token=?",
                (json.dumps(steps, ensure_ascii=False), json.dumps(ev, ensure_ascii=False), now, run_id, resume_worker, new_fence),
            )
            self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_manual_step_confirmed", "plan_run", run_id, row["domain"], "WAITING_MANUAL", "RUNNING", f"[{req_step_id}] {note.strip()}")
            self.con.commit()

            before_snapshot = ev.get("before_snapshot") or {}
            evidence_ids = list(ev.get("evidence_ids") or [])
            run_data["evidence"] = ev
            run_data["worker_id"] = resume_worker
            run_data["fencing_token"] = new_fence
            run_data["actor_id"] = actor_user["user_id"]

        resumed_run = self._execute_steps_loop(
            run_id=run_id, worker_id=resume_worker, fencing_token=new_fence,
            run_data=run_data, plan=plan, inc=inc, actor_user=actor_user,
            results=steps, before_snapshot=before_snapshot, evidence_ids=evidence_ids,
        )
        return {"status_code": 200, "run": resumed_run}

    def retry_run(self, session_id: str, run_id: str) -> dict[str, Any]:
        """Chỉ cho phép retry tác vụ FAILED/BLOCKED/UNVERIFIED trên đúng phiên bản còn hiệu lực; CẤM retry mù NEEDS_RECONCILE!"""
        with self._lock:
            row = self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy run '{run_id}'"}
            if row["status"] == "NEEDS_RECONCILE":
                return {"status_code": 400, "error": "Cấm retry mù tác vụ đang NEEDS_RECONCILE — hãy bấm Đối soát trước."}
            if row["status"] not in ("FAILED", "UNVERIFIED", "CANCELLED"):
                return {"status_code": 400, "error": f"Không thể retry tác vụ ở trạng thái '{row['status']}'."}
            return self.enqueue_execution(
                session_id, row["plan_id"], mode=row["mode"],
                expected_version=int(row["plan_version"]), expected_hash=row["approved_hash"],
                confirm_execution=True, run_immediately=True,
            )

    def cancel_run(self, session_id: str, run_id: str) -> dict[str, Any]:
        with self._lock:
            row = self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy run '{run_id}'"}
            auth = self.svc.iam.authorize(session_id, "execute_plan", domain=row["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            sp21 = getattr(self.svc, "sp21", None)
            inc_for_pdp = self.con.execute("SELECT asset_id FROM spm05_incident WHERE incident_id=?", (row["incident_id"],)).fetchone()
            if sp21 is not None and inc_for_pdp is not None:
                pdp_caller = sp21.pdp.evaluate(
                    auth["user"],
                    asset_id=inc_for_pdp["asset_id"],
                    domain=row["domain"],
                    asset_type="table",
                    action="execute_plan",
                )
                if not pdp_caller["allowed"]:
                    return {"status_code": 403, "error_code": pdp_caller["reason_code"], "error": pdp_caller["reason_vi"]}
            c_val = True if self._is_pg else 1
            now = _now_iso()
            if row["status"] in ("QUEUED", "CLAIMED", "WAITING_MANUAL", "NEEDS_RECONCILE"):
                self.con.execute("UPDATE sp18_execution_run SET cancel_requested=?, status='CANCELLED', finished_at=?, updated_at=? WHERE run_id=?", (c_val, now, now, run_id))
                self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_run_cancelled", "plan_run", run_id, row["domain"], row["status"], "CANCELLED", "Hủy tác vụ theo yêu cầu người vận hành")
            else:
                self.con.execute("UPDATE sp18_execution_run SET cancel_requested=?, updated_at=? WHERE run_id=?", (c_val, now, run_id))
            self.con.commit()
            return {"status_code": 200, "run": self._row_to_run(self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone())}

    def reconcile_run(self, session_id: str, run_id: str, *, step_id: str = "") -> dict[str, Any]:
        """F-104: Đối soát đúng (step_id, job_code, external_job_id), chỉ cập nhật bước được đối soát,
        chống trùng/đồng thời bằng fencing token, kiểm tra F-96 & resume các bước còn lại qua _execute_steps_loop."""
        req_step_id = str(step_id or "").strip()
        with self._lock:
            row = self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy run '{run_id}'"}
            auth = self.svc.iam.authorize(session_id, "execute_plan", domain=row["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            # SP-21.6: Kiểm tra PDP cho caller trên đúng asset_id của sự cố trước khi đối soát
            sp21 = getattr(self.svc, "sp21", None)
            inc_for_pdp = self.con.execute("SELECT asset_id FROM spm05_incident WHERE incident_id=?", (row["incident_id"],)).fetchone()
            if sp21 is not None and inc_for_pdp is not None:
                pdp_caller = sp21.pdp.evaluate(
                    auth["user"],
                    asset_id=inc_for_pdp["asset_id"],
                    domain=row["domain"],
                    asset_type="table",
                    action="execute_plan",
                )
                if not pdp_caller["allowed"]:
                    now_blk = _now_iso()
                    blk_msg = f"BLOCKED (SP-21 PDP): Caller '{auth['user']['user_id']}' bị từ chối ({pdp_caller['reason_code']}): {pdp_caller['reason_vi']}"
                    self.con.execute(
                        "UPDATE sp18_execution_run SET status='BLOCKED', error_clean=?, finished_at=?, updated_at=? WHERE run_id=? AND status='NEEDS_RECONCILE'",
                        (blk_msg, now_blk, now_blk, run_id),
                    )
                    self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_run_blocked_at_reconcile", "plan_run", run_id, row["domain"], "NEEDS_RECONCILE", "BLOCKED", blk_msg)
                    self.con.commit()
                    return {
                        "status_code": 403,
                        "reconciled": False,
                        "error_code": pdp_caller["reason_code"],
                        "error": blk_msg,
                        "run": self._row_to_run(self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()),
                    }
            run_data = self._row_to_run(row)
            if run_data["status"] == "CANCELLED" or run_data.get("cancel_requested"):
                self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_run_reconcile_rejected", "plan_run", run_id, run_data["domain"], run_data["status"], run_data["status"], "Không thể đối soát tác vụ đã CANCELLED")
                self.con.commit()
                return {"status_code": 409, "reconciled": False, "error_code": "RUN_CANCELLED", "error": "Không thể đối soát tác vụ đã bị hủy (CANCELLED).", "run": run_data}
            if run_data["status"] != "NEEDS_RECONCILE":
                self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_run_reconcile_rejected", "plan_run", run_id, run_data["domain"], run_data["status"], run_data["status"], f"Run không ở trạng thái NEEDS_RECONCILE ({run_data['status']})")
                self.con.commit()
                return {"status_code": 409, "reconciled": False, "error_code": "RECONCILE_STATE_CONFLICT", "error": f"Chỉ được đối soát run đang ở NEEDS_RECONCILE (hiện tại: '{run_data['status']}').", "run": run_data}

            stale = self._renew_run_verification(run_data, auth["user"])
            if stale:
                return stale
            ok_guard, plan, inc, actor_user, guard_msg = self._validate_run_authorization_and_approval(run_data)
            now_dt = _now_dt()
            now = now_dt.isoformat(timespec="microseconds")
            if not ok_guard or not plan or not inc or not actor_user:
                self.con.execute(
                    "UPDATE sp18_execution_run SET status='BLOCKED', error_clean=?, finished_at=?, updated_at=? WHERE run_id=? AND status='NEEDS_RECONCILE'",
                    (guard_msg, now, now, run_id),
                )
                self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_run_blocked_at_reconcile", "plan_run", run_id, run_data["domain"], "NEEDS_RECONCILE", "BLOCKED", guard_msg)
                self.con.commit()
                return {
                    "status_code": 409, "reconciled": False, "error_code": "APPROVAL_INVALIDATED", "error": guard_msg,
                    "run": self._row_to_run(self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()),
                }

            steps = list(run_data["steps_result"])
            ext_step_count = sum(1 for ps in plan["steps"] if str(ps.get("tool_code") or "") == "rerun_isolated_registered_job")
            any_reconciled = any(s.get("reconciled_at") for s in steps)
            if not req_step_id and (ext_step_count > 1 or any_reconciled):
                self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_run_reconcile_rejected", "plan_run", run_id, run_data["domain"], run_data["status"], run_data["status"], "Thiếu step_id khi đối soát kế hoạch nhiều external step hoặc sau bước đã đối soát")
                self.con.commit()
                return {
                    "status_code": 400, "reconciled": False, "error_code": "MISSING_STEP_ID",
                    "error": "Bắt buộc truyền step_id khi đối soát kế hoạch có nhiều bước job ngoài hoặc sau khi đã đối soát bước trước.",
                    "run": run_data,
                }
            target_step = None
            target_idx = -1
            step_found = False
            for idx, s in enumerate(steps):
                sid = str(s.get("step_id") or "")
                if req_step_id:
                    if sid == req_step_id:
                        target_step = s
                        target_idx = idx
                        step_found = True
                        break
                elif str(s.get("status") or "") == "NEEDS_RECONCILE":
                    target_step = s
                    target_idx = idx
                    step_found = True
                    break
            if req_step_id and not step_found:
                return {
                    "status_code": 409, "reconciled": False, "error_code": "INVALID_STEP_ID",
                    "error": f"Không tồn tại bước '{req_step_id}' trong lần chạy '{run_id}'.",
                    "run": run_data,
                }
            if target_step is None or str(target_step.get("status") or "") != "NEEDS_RECONCILE":
                return {
                    "status_code": 409, "reconciled": False, "error_code": "RECONCILE_STEP_NOT_NEEDED",
                    "error": f"Bước '{req_step_id or 'NEEDS_RECONCILE'}' không ở trạng thái cần đối soát.",
                    "run": run_data,
                }
            target_step_id = str(target_step.get("step_id") or f"S{target_idx + 1}")
            pstep = plan["steps"][target_idx] if target_idx < len(plan["steps"]) else {}
            if str(target_step.get("tool_code") or pstep.get("tool_code") or "") != "rerun_isolated_registered_job":
                return {
                    "status_code": 409, "reconciled": False, "error_code": "RECONCILE_STEP_NOT_EXTERNAL",
                    "error": f"Bước '{target_step_id}' không phải bước job ngoài cần đối soát.",
                    "run": run_data,
                }
            plan_jcode = str((pstep.get("params") or {}).get("job_code") or "").strip()
            jcode = str(target_step.get("job_code") or plan_jcode).strip()
            if plan_jcode and jcode != plan_jcode:
                return {
                    "status_code": 409, "reconciled": False, "error_code": "JOB_CODE_MISMATCH",
                    "error": f"job_code bước '{target_step_id}' không khớp kế hoạch đã duyệt ({jcode} != {plan_jcode}).",
                    "run": run_data,
                }
            # F-106: CHỈ lấy external_job_id của chính bước được đối soát — CẤM fallback sang external_job_id của run!
            ext_id = str(target_step.get("external_job_id") or "").strip() or None
            other_ext_ids = {
                str(s.get("external_job_id") or "").strip()
                for i, s in enumerate(steps)
                if i != target_idx and str(s.get("external_job_id") or "").strip()
            }
            if ext_id and ext_id in other_ext_ids:
                self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_run_reconcile_foreign_external_id", "plan_run", run_id, run_data["domain"], "NEEDS_RECONCILE", "NEEDS_RECONCILE", f"step={target_step_id} job={jcode} trùng external_job_id={ext_id} với bước khác")
                self.con.commit()
                return {
                    "status_code": 409, "reconciled": False, "outcome": "FOREIGN_EXTERNAL_JOB_ID",
                    "error_code": "FOREIGN_EXTERNAL_JOB_ID", "step_id": target_step_id, "job_code": jcode, "run": run_data,
                    "error": f"Từ chối đối soát: external_job_id '{ext_id}' thuộc bước khác — giữ nguyên NEEDS_RECONCILE.",
                }
            if not ext_id:
                self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_run_reconcile_missing_external_id", "plan_run", run_id, run_data["domain"], "NEEDS_RECONCILE", "NEEDS_RECONCILE", f"Thiếu external_job_id riêng cho step={target_step_id} job={jcode}")
                self.con.commit()
                return {
                    "status_code": 409, "reconciled": False, "outcome": "MISSING_EXTERNAL_JOB_ID",
                    "error_code": "MISSING_EXTERNAL_JOB_ID", "step_id": target_step_id, "job_code": jcode, "run": run_data,
                    "error": f"Chưa có external_job_id đã xác minh cho bước '{target_step_id}' ({jcode}) — giữ nguyên NEEDS_RECONCILE, không dùng ID của bước khác hoặc tự chạy lại.",
                }
            reconciler = self.isolated_job_reconcilers.get(jcode) or (self.svc.repair_jobs.reconcile if ext_id.startswith("SDL-") else None)
            if reconciler is None:
                self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_run_reconcile_unavailable", "plan_run", run_id, run_data["domain"], "NEEDS_RECONCILE", "NEEDS_RECONCILE", f"Thiếu reconciler cho step={target_step_id} job={jcode}")
                self.con.commit()
                return {
                    "status_code": 409, "reconciled": False, "outcome": "UNAVAILABLE",
                    "error_code": "RECONCILER_UNAVAILABLE", "step_id": target_step_id, "job_code": jcode, "run": run_data,
                    "error": "Chưa có bộ đối soát cho tác vụ ngoài — giữ nguyên NEEDS_RECONCILE để kiểm tra thủ công.",
                }

            old_fence = int(row["fencing_token"] or 0)
            new_fence = old_fence + 1
            rec_worker = f"sp18-reconcile-{auth['user']['user_id']}"
            exp_iso = (now_dt + timedelta(seconds=60)).isoformat(timespec="microseconds")
            cur = self.con.execute(
                "UPDATE sp18_execution_run SET status='RUNNING', worker_id=?, fencing_token=?, lease_expires_at=?, updated_at=? "
                "WHERE run_id=? AND status='NEEDS_RECONCILE' AND fencing_token=?",
                (rec_worker, new_fence, exp_iso, now, run_id, old_fence),
            )
            if int(cur.rowcount or 0) != 1:
                self.con.rollback()
                return {"status_code": 409, "reconciled": False, "error_code": "RECONCILE_CONFLICT", "error": "Đối soát bị xung đột đồng thời hoặc đã được xử lý trước đó."}
            self.con.commit()

        # Gọi reconciler ngoài lock để tránh giữ khóa DB lâu
        try:
            chk = reconciler(ext_id) or {}
        except Exception as exc:
            chk = {"completed": False, "failed": False, "detail": f"Lỗi khi đối soát ({type(exc).__name__}): {str(exc)[:180]}"}

        done_at = _now_iso()
        with self._lock:
            # SP-21.6: Tái kiểm tra quyền PDP sau khi reconciler ngoài lock hoàn tất (đọc lại row mới có worker_id/fencing_token vừa cập nhật!)
            fresh_row = self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()
            fresh_run = self._row_to_run(fresh_row) if fresh_row is not None else run_data
            ok_post, _, _, _, post_msg = self._validate_run_authorization_and_approval(
                fresh_run, worker_id=rec_worker, fencing_token=new_fence
            )
            if not ok_post:
                ev_blk = dict(run_data.get("evidence") or {})
                ev_blk.update({"executed_at": done_at, "blocked_reason": post_msg})
                self.con.execute(
                    "UPDATE sp18_execution_run SET status='BLOCKED', evidence_json=?, error_clean=?, finished_at=?, updated_at=? WHERE run_id=? AND worker_id=? AND fencing_token=?",
                    (json.dumps(ev_blk, ensure_ascii=False), post_msg, done_at, done_at, run_id, rec_worker, new_fence),
                )
                self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_run_blocked_after_reconciler", "plan_run", run_id, run_data["domain"], "RUNNING", "BLOCKED", post_msg)
                self.con.commit()
                return {
                    "status_code": 409,
                    "reconciled": False,
                    "error_code": "APPROVAL_INVALIDATED",
                    "error": post_msg,
                    "run": self._row_to_run(self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()),
                }
            ev = dict(run_data.get("evidence") or {})
            before_snapshot = ev.get("before_snapshot") or {}
            evidence_ids = list(ev.get("evidence_ids") or [])
            if chk.get("completed"):
                target_step.update({
                    "status": "EXECUTED",
                    "job_code": jcode,
                    "external_job_id": ext_id,
                    "reconciled_by": auth["user"]["user_id"],
                    "reconciled_at": done_at,
                    "finished_at": done_at,
                    "detail": str(chk.get("detail") or f"Đã đối soát hoàn tất job '{jcode}' ({ext_id})."),
                })
                if isinstance(chk.get("evidence"), dict):
                    target_step["evidence"] = chk["evidence"]
                pm = self._progress_meta(run_data["mode"], steps, len(plan["steps"]))
                ev.update({**pm, "executed_at": done_at})
                self.con.execute(
                    "UPDATE sp18_execution_run SET steps_result_json=?, evidence_json=?, external_job_id=NULL, error_clean=NULL, updated_at=? "
                    "WHERE run_id=? AND worker_id=? AND fencing_token=?",
                    (json.dumps(steps, ensure_ascii=False), json.dumps(ev, ensure_ascii=False), done_at, run_id, rec_worker, new_fence),
                )
                self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_step_reconciled_executed", "plan_run", run_id, run_data["domain"], "NEEDS_RECONCILE", "RUNNING", f"[{target_step_id}/{jcode}/{ext_id}] {target_step['detail']}")
                self.con.commit()
                run_data["evidence"] = ev
                run_data["worker_id"] = rec_worker
                run_data["fencing_token"] = new_fence
                run_data["external_job_id"] = None
                run_data["actor_id"] = actor_user["user_id"]
                resume_flag = True
            elif chk.get("failed"):
                err_detail = str(chk.get("detail") or f"Đối soát xác nhận job '{jcode}' ({ext_id}) thất bại.")
                target_step.update({
                    "status": "FAILED",
                    "job_code": jcode,
                    "external_job_id": ext_id,
                    "reconciled_by": auth["user"]["user_id"],
                    "reconciled_at": done_at,
                    "finished_at": done_at,
                    "detail": err_detail,
                })
                pm = self._progress_meta(run_data["mode"], steps, len(plan["steps"]))
                ev.update({**pm, "executed_at": done_at, "blocked_reason": err_detail, "summary": f"Đối soát {target_step_id} ({ext_id}) FAILED — dừng các bước còn lại ({pm['progress_text']})."})
                resume_flag = False
                final_run = self._finish_run(run_id, rec_worker, new_fence, "FAILED", steps, ev, err_detail, ext_id)
                return {"status_code": 200, "reconciled": True, "outcome": "FAILED", "step_id": target_step_id, "run": final_run}
            else:
                unk_detail = str(chk.get("detail") or f"Chưa rõ trạng thái job '{jcode}' ({ext_id}) — giữ NEEDS_RECONCILE.")
                target_step.update({
                    "status": "NEEDS_RECONCILE",
                    "job_code": jcode,
                    "external_job_id": ext_id,
                    "last_reconcile_at": done_at,
                    "detail": unk_detail,
                })
                pm = self._progress_meta(run_data["mode"], steps, len(plan["steps"]))
                ev.update({**pm, "executed_at": done_at, "blocked_reason": unk_detail})
                self.con.execute(
                    "UPDATE sp18_execution_run SET status='NEEDS_RECONCILE', steps_result_json=?, evidence_json=?, external_job_id=?, error_clean=?, finished_at=NULL, updated_at=? "
                    "WHERE run_id=? AND worker_id=? AND fencing_token=?",
                    (json.dumps(steps, ensure_ascii=False), json.dumps(ev, ensure_ascii=False), ext_id, unk_detail, done_at, run_id, rec_worker, new_fence),
                )
                self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_run_reconcile_unknown", "plan_run", run_id, run_data["domain"], "NEEDS_RECONCILE", "NEEDS_RECONCILE", f"[{target_step_id}/{jcode}/{ext_id}] {unk_detail}")
                self.con.commit()
                latest_run = self._row_to_run(self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone())
                return {"status_code": 200, "reconciled": False, "outcome": "UNKNOWN", "step_id": target_step_id, "run": latest_run, "detail": unk_detail}

        if resume_flag:
            resumed_run = self._execute_steps_loop(
                run_id=run_id, worker_id=rec_worker, fencing_token=new_fence,
                run_data=run_data, plan=plan, inc=inc, actor_user=actor_user,
                results=steps, before_snapshot=before_snapshot, evidence_ids=evidence_ids,
            )
            return {"status_code": 200, "reconciled": True, "outcome": "EXECUTED", "step_id": target_step_id, "run": resumed_run}

    def list_runs_for_plan(self, session_id: str, plan_id: str) -> dict[str, Any]:
        with self._lock:
            cur = self.ensure_revision_for_legacy_plan(plan_id)
            if not cur:
                return {"status_code": 404, "error": f"Không tìm thấy kế hoạch '{plan_id}'"}
            auth = self.svc.iam.authorize(session_id, "view_incidents", domain=cur["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            rows = self.con.execute("SELECT * FROM sp18_execution_run WHERE plan_id=? ORDER BY created_at DESC", (plan_id,)).fetchall()
            return {"status_code": 200, "runs": [self._row_to_run(r) for r in rows]}

    def recover_stale_runs(self) -> int:
        now_iso = _now_iso()
        with self._lock:
            cur = self.con.execute(
                "UPDATE sp18_execution_run SET status='NEEDS_RECONCILE', error_clean='Worker dừng khi đang chạy — cần đối soát trước khi thử lại', updated_at=? "
                "WHERE status IN ('CLAIMED','RUNNING') AND (lease_expires_at IS NULL OR lease_expires_at < ?)",
                (now_iso, now_iso),
            )
            self.con.commit()
            return int(cur.rowcount or 0)
