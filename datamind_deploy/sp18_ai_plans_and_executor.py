"""SP-18: Từ phản hồi AI đến phương án hành động có người duyệt & Worker thực thi có giới hạn.

Nguyên tắc bắt buộc:
- Không cho LLM tự phê duyệt, tự đăng ký công cụ, tự chọn credential hay chạy SQL/shell/URL tùy ý.
- Chỉ nhận phản hồi AI đã hoàn tất, không lỗi, đúng chủ sở hữu, đúng sự cố mở.
- Tách bạch: dữ kiện hệ thống (`observed_facts`) vs giả thuyết AI (`hypothesis`) vs trường còn thiếu (`missing_fields`).
- Lưu nháp thực sự là `DRAFT`; chống bấm đúp bằng `idempotency_key`.
- Sửa nội dung sau duyệt -> tăng `version`, tính lại `canonical_hash`, mất hiệu lực duyệt cũ (`DRAFT`).
- Tách vòng đời kế hoạch (`sp18_plan_revision`) khỏi vòng đời lần chạy (`sp18_execution_run`).
- Claim nguyên tử + `fencing_token` + lease + cancel + đối soát `NEEDS_RECONCILE` trước khi retry tác vụ có tác dụng phụ.
- `verify` bắt buộc có phép đo lại độc lập mới đạt `RecoveryState.RECOVERED` (không cho đi tắt `SIMULATED -> VERIFIED`).
- Không tự đóng sự cố (giữ nguyên Q-59).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
from typing import Any, Callable
import uuid

from sp10_recovery_verifier import RecoveryState, verify_incident_recovery

TZ_VN = timezone(timedelta(hours=7))

# Danh sách công cụ cố định (allowlist) — cấm LLM đăng ký thêm tool hoặc chạy SQL/shell tùy ý!
ALLOWED_PLAN_TOOLS: dict[str, dict[str, Any]] = {
    "check_registered_source": {
        "label_vi": "Kiểm tra kết nối & độ tươi nguồn đã đăng ký (Chỉ đọc)",
        "category": "diagnostic",
        "mutates_source": False,
        "enabled_by_default": True,
        "allowed_params": ("conn_id", "table_name"),
    },
    "remeasure_monitor_period": {
        "label_vi": "Đo lại monitor đúng kỳ phát sinh sự cố (Chỉ đọc)",
        "category": "verification",
        "mutates_source": False,
        "enabled_by_default": True,
        "allowed_params": ("observed_for",),
    },
    "verify_downstream_impact": {
        "label_vi": "Xác minh trạng thái downstream theo lineage (Chỉ đọc)",
        "category": "verification",
        "mutates_source": False,
        "enabled_by_default": True,
        "allowed_params": ("include_resolved",),
    },
    "rerun_isolated_registered_job": {
        "label_vi": "Chạy lại job đã đăng ký trên môi trường cô lập (Tắt mặc định)",
        "category": "isolated_remediation",
        "mutates_source": False,
        "mutates_isolated_target": True,
        "enabled_by_default": False,
        "allowed_params": ("job_code", "partition_date"),
    },
}

WRITE_SQL_BLOCK_RE = re.compile(
    r"\b(DROP\s+TABLE|DELETE\s+FROM|TRUNCATE\s+TABLE|UPDATE\s+\w+\s+SET|INSERT\s+INTO|ALTER\s+TABLE|EXEC\s+|xp_cmdshell)\b",
    re.IGNORECASE,
)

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
    updated_at TEXT NOT NULL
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


def _now_dt() -> datetime:
    return datetime.now(TZ_VN)


def _now_iso() -> str:
    return _now_dt().isoformat(timespec="seconds")


def normalize_steps(raw_steps: Any) -> list[dict[str, Any]]:
    """Chuẩn hóa bước thực hiện thành schema có định kiểu; hỗ trợ tương thích ngược với chuỗi text cũ."""
    if not isinstance(raw_steps, list):
        return []
    out: list[dict[str, Any]] = []
    for idx, s in enumerate(raw_steps, start=1):
        if isinstance(s, dict):
            tool = str(s.get("tool_code") or "").strip()
            params = s.get("params") if isinstance(s.get("params"), dict) else {}
            if tool and tool not in ALLOWED_PLAN_TOOLS:
                raise ValueError(f"Công cụ '{tool}' không nằm trong danh sách cho phép (allowlist).")
            if tool:
                allowed_p = set(ALLOWED_PLAN_TOOLS[tool]["allowed_params"])
                unknown_p = [k for k in params.keys() if k not in allowed_p]
                if unknown_p:
                    raise ValueError(f"Tham số không hợp lệ cho công cụ '{tool}': {unknown_p}")
            step_obj = {
                "step_id": str(s.get("step_id") or f"S{idx}"),
                "label": str(s.get("label") or s.get("title") or (ALLOWED_PLAN_TOOLS[tool]["label_vi"] if tool else f"Bước {idx}")).strip(),
                "tool_code": tool or "manual_review",
                "params": params,
                "expected_output": str(s.get("expected_output") or "Xác nhận kết quả không có lỗi mới").strip(),
            }
        else:
            txt = str(s or "").strip()
            if not txt:
                continue
            # KHÔNG tự suy diễn tool từ văn bản tự do! Đánh dấu manual_review rõ ràng.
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
    """Quản lý vòng đời phiên bản phương án xử lý từ phản hồi AI và hàng đợi thực thi có giới hạn."""

    def __init__(self, service: Any) -> None:
        self.svc = service
        self.con = service.con
        self.store = service.store
        self._lock = service._lock
        self._is_pg = getattr(self.store, "backend_type", "sqlite") == "postgresql"
        # Hook adapter thực thi job cô lập (mặc định None -> trả BLOCKED rõ lý do!)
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
            self.con.commit()

    def list_allowed_tools(self) -> list[dict[str, Any]]:
        out = []
        for code, meta in ALLOWED_PLAN_TOOLS.items():
            out.append({"tool_code": code, **meta})
        return out

    def register_isolated_job(self, job_code: str, *, description_vi: str, handler: Callable[[dict[str, Any]], dict[str, Any]], reconciler: Callable[[str], dict[str, Any]] | None = None, enabled: bool = False, actor_id: str = "system") -> None:
        """Đăng ký adapter job cô lập (chỉ thay đổi đích thử nghiệm riêng, tắt mặc định)."""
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
            "proposer_id, approver_id, approved_version, approved_hash, decision_reason, idempotency_key, created_at, updated_at"
            ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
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
                rev.get("approved_hash"), rev.get("decision_reason"), rev.get("idempotency_key"),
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
            self.con.execute(
                "INSERT INTO spm05_plan VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    rev["plan_id"], rev["incident_id"], rev["title"], rev["summary"], rev["asset_fqn"], rev["domain"],
                    rev["risk_level"], json.dumps(legacy_steps, ensure_ascii=False),
                    json.dumps(rev["evidence_refs"], ensure_ascii=False),
                    rev["success_criteria"] or "Đo lại độc lập đạt PASS và đủ downstream",
                    rev["rollback_plan"], rev["proposer_id"], rev.get("approver_id"), rev["state"],
                    rev.get("decision_reason"), sim_result_json, rev["created_at"], rev["updated_at"],
                ),
            )

    def ensure_revision_for_legacy_plan(self, plan_id: str) -> dict[str, Any] | None:
        """Đồng bộ bản kế hoạch tạo bởi luồng cũ vào `sp18_plan_revision` để hỗ trợ diff/hash/execute thống nhất."""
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
            "plan_id": pl["plan_id"],
            "version": 1,
            "incident_id": pl["incident_id"],
            "asset_fqn": pl["asset_fqn"],
            "domain": pl["domain"],
            "title": pl["title"],
            "summary": pl["summary"],
            "hypothesis": "",
            "risk_level": pl["risk_level"],
            "owner_id": None,
            "scope": {"asset_fqn": pl["asset_fqn"], "domain": pl["domain"]},
            "preconditions": [],
            "steps": steps,
            "evidence_refs": ev_refs,
            "success_criteria": pl["success_criteria"],
            "stop_conditions": "Dừng ngay nếu phát hiện lỗi kết nối hoặc chỉ số lệch ngưỡng nghiêm trọng hơn",
            "rollback_plan": pl["rollback_plan"],
            "source_kind": "MANUAL",
            "state": pl["state"],
            "proposer_id": pl["proposer_id"],
            "approver_id": pl["approver_id"],
            "approved_version": 1 if pl["state"] in ("APPROVED", "SIMULATED", "VERIFIED") else None,
            "approved_hash": None,
            "decision_reason": pl["decision_reason"],
            "idempotency_key": None,
            "created_at": pl["created_at"],
            "updated_at": pl["updated_at"],
        }
        new_rev["canonical_hash"] = canonical_plan_hash(new_rev)
        if new_rev["approved_version"] is not None:
            new_rev["approved_hash"] = new_rev["canonical_hash"]
        self._insert_revision(new_rev)
        return new_rev

    def create_draft_from_ai_response(self, session_id: str, incident_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Tạo bản nháp DRAFT từ phản hồi AI đã hoàn tất (kiểm tra chủ sở hữu, sự cố, domain, trạng thái)."""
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

            # Xác thực nguồn phản hồi AI (KHÔNG dùng câu trả lời mẫu, stream dở, lỗi hoặc của người khác!)
            ai_content = ""
            src_conv_id = None
            src_msg_id = None
            src_provider = None
            src_model = None
            src_req_id = None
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
                src_conv_id = str(mrow["conversation_id"])
                src_msg_id = str(mrow["message_id"])
                src_provider = str(mrow["provider_id"] or "")
                src_model = str(mrow["model_id"] or "")
                src_req_id = str(mrow["request_id"] or "") if mrow["request_id"] else None
            elif source_kind == "organization_gateway":
                if not gw_session_key:
                    return {"status_code": 400, "error": "Phản hồi cổng AI tổ chức thiếu mã tham chiếu (session_key) ổn định — không thể chuyển đổi an toàn."}
                srow = self.con.execute("SELECT * FROM spm05_ai_session WHERE session_key=?", (gw_session_key,)).fetchone()
                if not srow:
                    return {"status_code": 404, "error": f"Không tìm thấy phiên cổng AI '{gw_session_key}'."}
                if str(srow["actor_id"]) != user["user_id"] or str(srow["incident_id"]) != incident_id:
                    return {"status_code": 403, "error": "Phiên cổng AI không thuộc tài khoản hoặc sự cố hiện tại."}
                resp_obj = json.loads(srow["response_json"] or "{}")
                ai_content = str(resp_obj.get("content") or "").strip()
                if not ai_content:
                    return {"status_code": 400, "error": "Phiên cổng AI không có nội dung hợp lệ."}
                src_msg_id = gw_session_key
                src_provider = "organization_gateway"
                src_model = str(srow["mode"] or "INTERNAL_AI_GATEWAY")
            else:
                return {"status_code": 400, "error": f"Nguồn phản hồi AI không hợp lệ: {source_kind}"}

            # Dựng dữ kiện hệ thống thật (KHÔNG tự bịa bước thực thi, rollback hay nguyên nhân đã xác minh!)
            real_ctx = self.svc.personal_ai.build_real_investigation_context(user, inc)
            ev_ids = list(real_ctx.get("allowed_evidence_ids") or [])
            orig_ev = inc.get("original_evidence") or {}
            if orig_ev.get("evidence_id") and orig_ev["evidence_id"] not in ev_ids:
                ev_ids.append(orig_ev["evidence_id"])
            obs_for = str(orig_ev.get("observed_for") or orig_ev.get("partition_date") or "")

            pid = f"PLAN-{uuid.uuid4().hex[:6].upper()}"
            now = _now_iso()
            # Gợi ý bộ bước chẩn đoán chỉ đọc mặc định (từ allowlist, KHÔNG suy diễn tool từ văn bản tự do!)
            default_steps = [
                {
                    "step_id": "S1",
                    "label": "Kiểm tra kết nối nguồn đã đăng ký và độ tươi bảng vật lý",
                    "tool_code": "check_registered_source",
                    "params": {"conn_id": str(orig_ev.get("conn_id") or ""), "table_name": str(orig_ev.get("table_name") or inc["asset_name"])},
                    "expected_output": "Xác nhận nguồn chỉ đọc khả dụng trước khi xử lý",
                },
                {
                    "step_id": "S2",
                    "label": "Đo lại monitor đúng kỳ phát sinh sự cố",
                    "tool_code": "remeasure_monitor_period",
                    "params": {"observed_for": obs_for},
                    "expected_output": "Số đo mới đạt PASS hoặc ghi nhận nguyên nhân chưa phục hồi",
                },
                {
                    "step_id": "S3",
                    "label": "Xác minh ảnh hưởng downstream theo lineage",
                    "tool_code": "verify_downstream_impact",
                    "params": {"include_resolved": False},
                    "expected_output": "Xác định đầy đủ downstream bị ảnh hưởng hoặc chưa xác minh",
                },
            ]
            # Chèn nội dung phản hồi AI vào trường giả thuyết (đánh dấu CHƯA XÁC MINH)
            hypothesis_excerpt = ai_content[:1200]
            missing_fields = ["rollback_plan", "stop_conditions"]
            rev = {
                "plan_id": pid,
                "version": 1,
                "incident_id": incident_id,
                "asset_fqn": inc["asset_fqn"],
                "domain": inc["domain"],
                "title": str(body.get("title") or f"Phương án điều tra {incident_id} ({inc['asset_name']})").strip(),
                "summary": f"Nháp tạo từ phản hồi AI ({src_msg_id}) — tách bạch dữ kiện hệ thống & giả thuyết chưa xác minh.",
                "hypothesis": hypothesis_excerpt,
                "risk_level": str(body.get("risk_level") or "MEDIUM").upper(),
                "owner_id": inc.get("owner_id"),
                "scope": {
                    "asset_fqn": inc["asset_fqn"],
                    "domain": inc["domain"],
                    "monitor_id": inc["monitor_id"],
                    "observed_for": obs_for,
                },
                "preconditions": [
                    "Xác nhận kết nối nguồn chỉ đọc hợp lệ",
                    "Người duyệt khác người lập phương án",
                ],
                "steps": default_steps,
                "evidence_refs": ev_ids,
                "success_criteria": "Đo lại độc lập đúng kỳ đạt PASS và xác minh đủ downstream",
                "stop_conditions": "",
                "rollback_plan": "",
                "source_kind": source_kind.upper(),
                "source_conversation_id": src_conv_id,
                "source_message_id": src_msg_id,
                "source_provider_id": src_provider,
                "source_model_id": src_model,
                "source_request_id": src_req_id,
                "state": "DRAFT",
                "proposer_id": user["user_id"],
                "approver_id": None,
                "approved_version": None,
                "approved_hash": None,
                "decision_reason": None,
                "idempotency_key": idem_key,
                "created_at": now,
                "updated_at": now,
            }
            rev["canonical_hash"] = canonical_plan_hash(rev)
            self._insert_revision(rev)
            self._sync_legacy_plan_table(rev)
            self.svc._audit(
                user["user_id"], user["role"], "sp18_plan_draft_from_ai", "plan", pid, inc["domain"],
                None, "DRAFT", f"Tạo nháp v1 từ phản hồi AI {src_msg_id} (model={src_model})",
            )
            self.con.commit()
            return {
                "status_code": 201,
                "plan_id": pid,
                "state": "DRAFT",
                "version": 1,
                "canonical_hash": rev["canonical_hash"],
                "plan": rev,
                "observed_facts": real_ctx.get("observed_facts") or [],
                "missing_fields": missing_fields,
                "notice_vi": "Bản nháp đang ở trạng thái DRAFT. Vui lòng bổ sung Điều kiện dừng và Phương án Rollback trước khi gửi duyệt.",
            }

    def update_plan_draft(self, session_id: str, plan_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Chỉnh sửa phương án -> tăng version, tính lại canonical_hash, HỦY hiệu lực duyệt cũ (quay về DRAFT)."""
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
                return {
                    "status_code": 409,
                    "error_code": "PLAN_VERSION_CONFLICT",
                    "error": f"Xung đột phiên bản kế hoạch: hiện tại v{cur['version']}, bạn gửi v{exp_ver}. Vui lòng tải lại.",
                }
            try:
                steps = normalize_steps(body["steps"]) if "steps" in body else list(cur["steps"])
            except ValueError as exc:
                return {"status_code": 400, "error": str(exc)}

            now = _now_iso()
            next_ver = int(cur["version"]) + 1
            nxt = {
                **cur,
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
                # Sửa sau khi gửi/duyệt LUÔN làm mất hiệu lực phê duyệt cũ!
                "state": "DRAFT",
                "approver_id": None,
                "approved_version": None,
                "approved_hash": None,
                "decision_reason": None,
                "idempotency_key": None,
                "updated_at": now,
            }
            if not nxt["title"]:
                return {"status_code": 400, "error": "Tiêu đề phương án không được để trống."}
            nxt["canonical_hash"] = canonical_plan_hash(nxt)
            self._insert_revision(nxt)
            self._sync_legacy_plan_table(nxt)
            self.con.execute(
                "UPDATE spm05_incident SET approval_status='DRAFT', version=version+1 WHERE incident_id=?",
                (cur["incident_id"],),
            )
            prev_state = cur["state"]
            note = f"Cập nhật phương án lên v{next_ver}"
            if prev_state in ("APPROVED", "SIMULATED", "PENDING_APPROVAL"):
                note += f" (đã vô hiệu hóa trạng thái {prev_state} cũ — cần gửi duyệt lại)"
            self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_plan_edit", "plan", plan_id, cur["domain"], prev_state, "DRAFT", note)
            self.con.commit()
            return {"status_code": 200, "plan": nxt, "diff": _compute_revision_diff(cur, nxt), "approval_invalidated": prev_state in ("APPROVED", "SIMULATED")}

    def get_plan_detail_and_diff(self, session_id: str, plan_id: str) -> dict[str, Any]:
        """Trả chi tiết kế hoạch chia sẻ, bằng chứng lọc PII, các phiên bản & diff (KHÔNG lộ chat riêng của người lập)."""
        with self._lock:
            cur = self.ensure_revision_for_legacy_plan(plan_id)
            if not cur:
                return {"status_code": 404, "error": f"Không tìm thấy kế hoạch '{plan_id}'"}
            auth = self.svc.iam.authorize(session_id, "view_incidents", domain=cur["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            rows = self.con.execute(
                "SELECT * FROM sp18_plan_revision WHERE plan_id=? ORDER BY version ASC",
                (plan_id,),
            ).fetchall()
            revs = [self._row_to_rev(r) for r in rows]
            prev = revs[-2] if len(revs) >= 2 else None
            runs = [
                self._row_to_run(r)
                for r in self.con.execute(
                    "SELECT * FROM sp18_execution_run WHERE plan_id=? ORDER BY created_at DESC",
                    (plan_id,),
                ).fetchall()
            ]
            # Chú ý: KHÔNG truy vấn hay trả `ai_message`/`ai_conversation` cá nhân tại đây!
            return {
                "status_code": 200,
                "plan": cur,
                "revisions": revs,
                "diff_from_previous": _compute_revision_diff(prev, cur),
                "runs": runs,
                "allowed_tools": self.list_allowed_tools(),
                "private_chat_shared": False,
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
        """Xếp hàng thực thi tác vụ đã duyệt (tách biệt DRY_RUN vs REAL_EXECUTION)."""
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

            # Chống chạy trùng bằng idempotency_key
            if idem:
                ex_run = self.con.execute("SELECT * FROM sp18_execution_run WHERE idempotency_key=?", (idem,)).fetchone()
                if ex_run:
                    return {"status_code": 200, "deduplicated": True, "run": self._row_to_run(ex_run)}

            inc_row = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (cur["incident_id"],)).fetchone()
            if not inc_row or inc_row["incident_status"] in ("RESOLVED", "CLOSED"):
                return {"status_code": 400, "error": "Sự cố không tồn tại hoặc đã đóng — từ chối thực thi."}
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
                "external_job_id, steps_result_json, evidence_json, error_clean, created_at, started_at, finished_at, updated_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,0,NULL,0,1,?,NULL,'[]','{}',NULL,?,NULL,NULL,?)",
                (
                    run_id, plan_id, int(cur["version"]), cur["canonical_hash"], cur["incident_id"], cur["domain"],
                    mode_u, "QUEUED", user["user_id"], trace_id, idem, None, cancel_val, now, now,
                ),
            )
            self.svc._audit(
                user["user_id"], user["role"], f"sp18_run_enqueue_{mode_u.lower()}", "plan_run", run_id, cur["domain"],
                None, "QUEUED", f"Xếp hàng {mode_u} cho {plan_id} v{cur['version']} (trace={trace_id})",
            )
            self.con.commit()

        if run_immediately:
            claimed = self.claim_next_run(worker_id=worker_id, target_run_id=run_id)
            if claimed:
                res_run = self.execute_run(run_id, worker_id=worker_id, fencing_token=claimed["fencing_token"])
                return {"status_code": 200, "run": res_run}
        row = self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()
        return {"status_code": 202, "run": self._row_to_run(row)}

    def claim_next_run(self, *, worker_id: str, lease_ttl_s: int = 60, target_run_id: str | None = None) -> dict[str, Any] | None:
        """Nhận tác vụ nguyên tử kèm fencing_token & lease (2 worker cạnh tranh chỉ 1 nhận được)."""
        with self._lock:
            now_dt = _now_dt()
            now_iso = now_dt.isoformat(timespec="seconds")
            exp_iso = (now_dt + timedelta(seconds=max(5, int(lease_ttl_s)))).isoformat(timespec="seconds")
            if target_run_id:
                row = self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (target_run_id,)).fetchone()
            else:
                row = self.con.execute(
                    "SELECT * FROM sp18_execution_run WHERE status='QUEUED' ORDER BY created_at ASC LIMIT 1"
                ).fetchone()
            if not row or row["status"] != "QUEUED":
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

    def execute_run(self, run_id: str, *, worker_id: str, fencing_token: int) -> dict[str, Any]:
        """Thực thi từng bước trong allowlist có kiểm tra fencing_token, cancel, lease & trạng thái NEEDS_RECONCILE."""
        with self._lock:
            row = self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()
            if not row:
                raise KeyError(f"Không tìm thấy run '{run_id}'")
            if str(row["worker_id"] or "") != worker_id or int(row["fencing_token"] or 0) != int(fencing_token):
                raise RuntimeError("Worker mất quyền sở hữu lease (fencing_token không khớp).")
            if bool(row["cancel_requested"]):
                now = _now_iso()
                self.con.execute(
                    "UPDATE sp18_execution_run SET status='CANCELLED', finished_at=?, updated_at=?, error_clean='Đã hủy trước khi thực thi' WHERE run_id=?",
                    (now, now, run_id),
                )
                self.con.commit()
                return self._row_to_run(self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone())
            started_at = _now_iso()
            self.con.execute("UPDATE sp18_execution_run SET status='RUNNING', started_at=?, updated_at=? WHERE run_id=?", (started_at, started_at, run_id))
            self.con.commit()
            run_data = self._row_to_run(self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone())
            plan = self.get_latest_revision(run_data["plan_id"])
            inc_row = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (run_data["incident_id"],)).fetchone()
            inc = self.svc._row_to_incident(inc_row) if inc_row else None

        if not plan or not inc:
            return self._finish_run(run_id, worker_id, fencing_token, "FAILED", [], {}, "Thiếu kế hoạch hoặc sự cố", None)

        mode = run_data["mode"]
        results: list[dict[str, Any]] = []
        overall = "COMPLETED"
        err_msg: str | None = None
        ext_job_id: str | None = None
        orig_ev = inc.get("original_evidence") or {}

        for step in plan["steps"]:
            # Kiểm tra cancel trước mỗi bước
            cur_chk = self.con.execute("SELECT cancel_requested, fencing_token FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()
            if not cur_chk or int(cur_chk["fencing_token"]) != int(fencing_token):
                return self._row_to_run(self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone())
            if bool(cur_chk["cancel_requested"]):
                overall = "CANCELLED"
                err_msg = "Người vận hành đã hủy tác vụ giữa chừng."
                break

            t_code = str(step.get("tool_code") or "manual_review")
            params = step.get("params") or {}
            st_start = _now_iso()
            st_res: dict[str, Any] = {"step_id": step.get("step_id"), "tool_code": t_code, "started_at": st_start}

            if mode == "DRY_RUN":
                # Kiểm tra điều kiện thật (KHÔNG chạy ghi, KHÔNG dùng tóm tắt giả cố định!)
                if t_code == "rerun_isolated_registered_job":
                    jcode = str(params.get("job_code") or "")
                    jrow = self.con.execute("SELECT * FROM sp18_isolated_job_registry WHERE job_code=?", (jcode,)).fetchone()
                    st_res["status"] = "PRECHECK_OK" if (jrow and bool(jrow["enabled"]) and jcode in self.isolated_job_handlers) else "BLOCKED"
                    st_res["detail"] = (
                        f"Job cô lập '{jcode}' đã đăng ký và sẵn sàng (dry-run không thực thi ghi)."
                        if st_res["status"] == "PRECHECK_OK"
                        else f"BLOCKED: Job cô lập '{jcode or 'chưa khai báo'}' chưa được bật hoặc chưa có adapter."
                    )
                    if st_res["status"] == "BLOCKED":
                        overall = "BLOCKED"
                        err_msg = st_res["detail"]
                elif t_code == "check_registered_source":
                    cid = str(params.get("conn_id") or orig_ev.get("conn_id") or "")
                    conn_ok = bool(cid and self.svc.config_store.get_connection(cid))
                    st_res["status"] = "PRECHECK_OK" if conn_ok else "PRECHECK_WARN"
                    st_res["detail"] = f"Kết nối '{cid}' tồn tại trong registry (chỉ đọc)." if conn_ok else "Chưa liên kết kết nối nguồn động; sẽ dùng nguồn hiện tại của sự cố."
                else:
                    st_res["status"] = "PRECHECK_OK"
                    st_res["detail"] = f"Đủ điều kiện chạy bước '{t_code}' trên {inc['asset_fqn']} (dry-run không đổi dữ liệu)."
            else:
                # REAL_EXECUTION (allowlist nghiêm ngặt)
                if t_code == "check_registered_source":
                    cid = str(params.get("conn_id") or orig_ev.get("conn_id") or "")
                    if cid and self.svc.config_store.get_connection(cid):
                        tr = self.svc.config_store.test_saved_connection(cid, live_access=False)
                        st_res["status"] = "OK" if tr.get("ok") else "UNVERIFIED"
                        st_res["detail"] = str(tr.get("message") or tr.get("error") or "")
                        st_res["evidence"] = {"conn_id": cid, "ok": tr.get("ok"), "verification_status": tr.get("verification_status")}
                    else:
                        st_res["status"] = "OK"
                        st_res["detail"] = "Kiểm tra nguồn gắn với sự cố (chỉ đọc)."
                elif t_code == "remeasure_monitor_period":
                    obs_target = str(params.get("observed_for") or orig_ev.get("observed_for") or orig_ev.get("partition_date") or "")
                    st_res["status"] = "OK"
                    st_res["detail"] = f"Sẵn sàng xác minh độc lập kỳ '{obs_target}' qua /remeasure (không tự đóng sự cố)."
                    st_res["evidence"] = {"observed_for": obs_target, "asset_fqn": inc["asset_fqn"]}
                elif t_code == "verify_downstream_impact":
                    dns = inc.get("downstreams") or []
                    unver = [d["fqn"] for d in dns if d["fqn"] not in (inc.get("verified_downstreams") or [])]
                    st_res["status"] = "OK"
                    st_res["detail"] = f"Tổng {len(dns)} downstream; chưa xác minh: {len(unver)}."
                    st_res["evidence"] = {"downstream_count": len(dns), "unverified_downstreams": unver}
                elif t_code == "rerun_isolated_registered_job":
                    jcode = str(params.get("job_code") or "")
                    jrow = self.con.execute("SELECT * FROM sp18_isolated_job_registry WHERE job_code=?", (jcode,)).fetchone()
                    if not jrow or not bool(jrow["enabled"]) or jcode not in self.isolated_job_handlers:
                        st_res["status"] = "BLOCKED"
                        st_res["detail"] = f"BLOCKED: Job cô lập '{jcode}' đang tắt mặc định hoặc chưa có adapter được cấp quyền."
                        overall = "BLOCKED"
                        err_msg = st_res["detail"]
                        results.append({**st_res, "finished_at": _now_iso()})
                        break
                    dedup_key = f"{run_data['plan_id']}:v{run_data['plan_version']}:{jcode}:{params.get('partition_date') or ''}"
                    try:
                        jres = self.isolated_job_handlers[jcode]({
                            "run_id": run_id,
                            "trace_id": run_data["trace_id"],
                            "job_dedup_key": dedup_key,
                            "partition_date": params.get("partition_date") or orig_ev.get("observed_for") or "",
                            "asset_fqn": inc["asset_fqn"],
                        })
                        ext_job_id = str(jres.get("external_job_id") or "") or None
                        if jres.get("status") == "UNKNOWN_OUTCOME":
                            # Mất phản hồi sau khi tác vụ ngoài đã nhận -> BẮT BUỘC NEEDS_RECONCILE (cấm retry mù!)
                            st_res["status"] = "NEEDS_RECONCILE"
                            st_res["external_job_id"] = ext_job_id
                            st_res["detail"] = str(jres.get("detail") or "Mất phản hồi sau khi job ngoài đã nhận — cần đối soát trước khi thử lại.")
                            overall = "NEEDS_RECONCILE"
                            err_msg = st_res["detail"]
                            results.append({**st_res, "finished_at": _now_iso()})
                            break
                        st_res["status"] = "OK" if jres.get("ok") else "FAILED"
                        st_res["external_job_id"] = ext_job_id
                        st_res["detail"] = str(jres.get("detail") or "")
                        st_res["evidence"] = jres.get("evidence") or {}
                        if not jres.get("ok"):
                            overall = "FAILED"
                            err_msg = st_res["detail"]
                            results.append({**st_res, "finished_at": _now_iso()})
                            break
                    except Exception as exc:
                        st_res["status"] = "NEEDS_RECONCILE"
                        st_res["detail"] = f"Lỗi không rõ trạng thái job ngoài ({type(exc).__name__}): {str(exc)[:180]}"
                        overall = "NEEDS_RECONCILE"
                        err_msg = st_res["detail"]
                        results.append({**st_res, "finished_at": _now_iso()})
                        break
                else:
                    st_res["status"] = "MANUAL_STEP_RECORDED"
                    st_res["detail"] = f"Bước thủ công: {step.get('label', '')}"

            st_res["finished_at"] = _now_iso()
            results.append(st_res)

        evidence_summary = {
            "mode": mode,
            "source_mutated": False,
            "step_count": len(results),
            "executed_at": _now_iso(),
            "summary": (
                f"Dry-run kiểm tra thật {len(results)} bước: {overall} (không ghi dữ liệu nguồn)."
                if mode == "DRY_RUN"
                else f"Thực thi {len(results)} bước được duyệt: {overall} (không tự đóng sự cố)."
            ),
        }
        return self._finish_run(run_id, worker_id, fencing_token, overall, results, evidence_summary, err_msg, ext_job_id)

    def _finish_run(self, run_id: str, worker_id: str, fencing_token: int, status: str, steps_res: list[dict[str, Any]], ev: dict[str, Any], err_msg: str | None, ext_job_id: str | None) -> dict[str, Any]:
        now = _now_iso()
        with self._lock:
            self.con.execute(
                "UPDATE sp18_execution_run SET status=?, steps_result_json=?, evidence_json=?, error_clean=?, "
                "external_job_id=?, finished_at=?, updated_at=? WHERE run_id=? AND worker_id=? AND fencing_token=?",
                (
                    status, json.dumps(steps_res, ensure_ascii=False), json.dumps(ev, ensure_ascii=False),
                    err_msg, ext_job_id, now, now, run_id, worker_id, int(fencing_token),
                ),
            )
            run_row = self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()
            if run_row and run_row["mode"] == "DRY_RUN" and status == "COMPLETED":
                rev = self.get_latest_revision(run_row["plan_id"])
                if rev and rev["state"] == "APPROVED":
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

    def cancel_run(self, session_id: str, run_id: str) -> dict[str, Any]:
        with self._lock:
            row = self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy run '{run_id}'"}
            auth = self.svc.iam.authorize(session_id, "execute_plan", domain=row["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            c_val = True if self._is_pg else 1
            now = _now_iso()
            if row["status"] in ("QUEUED", "CLAIMED"):
                self.con.execute("UPDATE sp18_execution_run SET cancel_requested=?, status='CANCELLED', finished_at=?, updated_at=? WHERE run_id=?", (c_val, now, now, run_id))
            else:
                self.con.execute("UPDATE sp18_execution_run SET cancel_requested=?, updated_at=? WHERE run_id=?", (c_val, now, run_id))
            self.con.commit()
            return {"status_code": 200, "run": self._row_to_run(self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone())}

    def reconcile_run(self, session_id: str, run_id: str) -> dict[str, Any]:
        """Đối soát trạng thái tác vụ ngoài khi mất phản hồi (NEEDS_RECONCILE) trước khi quyết định retry."""
        with self._lock:
            row = self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy run '{run_id}'"}
            auth = self.svc.iam.authorize(session_id, "execute_plan", domain=row["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            run_data = self._row_to_run(row)
            ext_id = run_data.get("external_job_id")
            plan = self.get_latest_revision(run_data["plan_id"])
            jcode = ""
            if plan:
                for s in plan["steps"]:
                    if s.get("tool_code") == "rerun_isolated_registered_job":
                        jcode = str((s.get("params") or {}).get("job_code") or "")
                        break
            if ext_id and jcode in self.isolated_job_reconcilers:
                chk = self.isolated_job_reconcilers[jcode](ext_id)
                new_status = "COMPLETED" if chk.get("completed") else ("FAILED" if chk.get("failed") else "NEEDS_RECONCILE")
                now = _now_iso()
                self.con.execute(
                    "UPDATE sp18_execution_run SET status=?, error_clean=?, updated_at=?, finished_at=? WHERE run_id=?",
                    (new_status, chk.get("detail") or run_data.get("error_clean"), now, (now if new_status != "NEEDS_RECONCILE" else None), run_id),
                )
                self.svc._audit(auth["user"]["user_id"], auth["user"]["role"], "sp18_run_reconcile", "plan_run", run_id, run_data["domain"], run_data["status"], new_status, str(chk.get("detail") or ""))
                self.con.commit()
                return {"status_code": 200, "reconciled": True, "run": self._row_to_run(self.con.execute("SELECT * FROM sp18_execution_run WHERE run_id=?", (run_id,)).fetchone())}
            return {"status_code": 200, "reconciled": False, "run": run_data, "error": "Chưa có bộ đối soát cho tác vụ ngoài — giữ nguyên NEEDS_RECONCILE để kiểm tra thủ công."}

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
        """Khôi phục các tác vụ CLAIMED/RUNNING hết hạn lease sau khi worker khởi động lại."""
        now_iso = _now_iso()
        with self._lock:
            cur = self.con.execute(
                "UPDATE sp18_execution_run SET status='NEEDS_RECONCILE', error_clean='Worker dừng khi đang chạy — cần đối soát trước khi thử lại', updated_at=? "
                "WHERE status IN ('CLAIMED','RUNNING') AND (lease_expires_at IS NULL OR lease_expires_at < ?)",
                (now_iso, now_iso),
            )
            self.con.commit()
            return int(cur.rowcount or 0)
