"""SP-22: AI đề nghị ghi phương án — hệ thống chỉ ghi sau khi chính người dùng đó cho phép (DEC-65); tác tử xử lý sự cố cấu hình được (DEC-66).

Luồng: AI trả khối `ew-write` -> kiểm tra -> yêu cầu ghi PENDING -> người dùng Cho phép/Từ chối -> ghi bằng quyền của người dùng, có audit.
AI không duyệt và không chạy phương án. Muốn sửa dữ liệu, AI chỉ chọn được job quản trị viên đã đăng ký cho đúng bảng của sự cố (DEC-71).
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from typing import Any

import om_ai_advisor as ai_adv
import sp18_ai_plans_and_executor as sp18_mod

WRITE_ACTIONS: dict[str, str] = {
    "create_plan": "Tạo phương án mới",
    "update_plan": "Sửa phương án",
    "submit_plan": "Gửi phương án để duyệt",
}
PLAN_TEXT_FIELDS = ("title", "summary", "hypothesis", "success_criteria", "stop_conditions", "rollback_plan")
# Phương án đã duyệt thì AI không được sửa: sửa sẽ hủy phê duyệt của người khác
AI_EDITABLE_STATES = frozenset({"DRAFT", "PENDING_APPROVAL", "REJECTED"})
_BLOCK_RE = re.compile(r"```ew-write\s*\n(.*?)(?:```|\Z)", re.S)
_AGENT_ID_RE = re.compile(r"^[a-z0-9_-]{3,40}$")

SP22_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sp22_ai_write_request (
    request_id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    domain TEXT NOT NULL,
    owner_user_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    message_id TEXT NOT NULL,
    action TEXT NOT NULL,
    plan_id TEXT,
    base_version INTEGER,
    payload_json TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    state TEXT NOT NULL,
    result_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    decided_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_sp22_ai_write_incident ON sp22_ai_write_request(incident_id, owner_user_id, state);
"""


def default_agents() -> dict[str, Any]:
    return {"agents": [
        {
            "agent_id": "dieu-tra", "name": "Điều tra nguyên nhân", "enabled": True,
            "instructions": "Đối chiếu bằng chứng, lịch sử đo và luồng dữ liệu để khoanh vùng nguyên nhân. Nêu rõ điều gì đã có bằng chứng, điều gì còn là giả thuyết và cần kiểm tra thêm gì.",
            "allowed_tools": ["check_registered_source", "verify_downstream_impact"], "allowed_writes": ["create_plan"],
        },
        {
            "agent_id": "lap-phuong-an", "name": "Lập phương án sửa lỗi", "enabled": True,
            "instructions": "Soạn phương án sửa lỗi đủ các bước, điều kiện dừng và cách quay lui. Mỗi bước nêu kết quả cần đạt. Ưu tiên sửa ở nơi phát sinh lỗi. Có job sửa dữ liệu phù hợp thì dùng job đó, ngay sau bước sửa phải có bước đo lại đúng kỳ.",
            "allowed_tools": list(sp18_mod.ALLOWED_PLAN_TOOLS), "allowed_writes": list(WRITE_ACTIONS),
        },
        {
            "agent_id": "kiem-chung", "name": "Kiểm chứng phục hồi", "enabled": True,
            "instructions": "Kiểm tra dữ liệu đã phục hồi chưa: đo lại đúng kỳ xảy ra sự cố, xác minh các bảng và báo cáo phía sau. Chưa đủ bằng chứng thì nói rõ là chưa phục hồi.",
            "allowed_tools": ["remeasure_monitor_period", "verify_downstream_impact"], "allowed_writes": ["update_plan"],
        },
    ]}


def validate_agents(payload: dict[str, Any]) -> dict[str, Any]:
    raw = payload.get("agents")
    if not isinstance(raw, list) or len(raw) > 20:  # giới hạn kỹ thuật của một danh sách chọn, không phải ngưỡng nghiệp vụ
        raise ValueError("Danh sách tác tử phải có từ 0 đến 20 mục.")
    out, seen = [], set()
    for a in raw:
        if not isinstance(a, dict):
            raise ValueError("Mỗi tác tử phải là một đối tượng.")
        aid, name, ins = str(a.get("agent_id") or "").strip(), str(a.get("name") or "").strip(), str(a.get("instructions") or "").strip()
        if not _AGENT_ID_RE.match(aid):
            raise ValueError("Mã tác tử dài 3-40 ký tự, chỉ gồm chữ thường không dấu, số, '-' và '_'.")
        if aid in seen:
            raise ValueError(f"Mã tác tử '{aid}' bị trùng.")
        if not name or len(name) > 80:
            raise ValueError(f"Tác tử '{aid}' cần có tên, tối đa 80 ký tự.")
        if not ins or len(ins) > 4000:
            raise ValueError(f"Tác tử '{name}' cần có hướng dẫn công việc, tối đa 4000 ký tự.")
        ai_adv.scan_for_sensitive_data({"instructions": ins})
        tools, writes = list(a.get("allowed_tools") or []), list(a.get("allowed_writes") or [])
        bad = [t for t in tools if t not in sp18_mod.ALLOWED_PLAN_TOOLS] + [w for w in writes if w not in WRITE_ACTIONS]
        if bad:
            raise ValueError(f"Tác tử '{name}' có quyền không hợp lệ: {', '.join(map(str, bad))}")
        seen.add(aid)
        out.append({"agent_id": aid, "name": name, "instructions": ins, "enabled": bool(a.get("enabled", True)),
                    "allowed_tools": tools, "allowed_writes": writes})
    return {"agents": out}


class AIWriteRequests:
    def __init__(self, svc: Any) -> None:
        self.svc = svc
        self.con = svc.con
        self._lock = svc._lock
        svc.store.execute_ddl(SP22_SCHEMA_SQL)

    # ---- Tác tử
    def agents(self, *, enabled_only: bool = True) -> list[dict[str, Any]]:
        items = self.svc.config_store.get_section("remediation_agents")["value"]["agents"]
        return [a for a in items if a["enabled"] or not enabled_only]

    def agent(self, agent_id: str) -> dict[str, Any] | None:
        return next((a for a in self.agents() if a["agent_id"] == agent_id), None)

    def prompt_for(self, agent: dict[str, Any], incident_id: str, *, can_write: bool) -> str:
        """Phần thêm vào system prompt: vai trò, công cụ được dùng, phương án đang có và cách đề nghị ghi."""
        tools = [
            {"tool_code": t, "label": sp18_mod.ALLOWED_PLAN_TOOLS[t]["label_vi"], "params": list(sp18_mod.ALLOWED_PLAN_TOOLS[t]["allowed_params"])}
            for t in agent["allowed_tools"]
        ]
        jobs = self._repair_options(incident_id) if "rerun_isolated_registered_job" in agent["allowed_tools"] else []
        txt = f"\n\nVAI TRÒ CỦA BẠN: {agent['name']}\n{agent['instructions']}\n"
        if not can_write or not agent["allowed_writes"]:
            return txt + "Bạn không được đề nghị ghi trong vai trò này.\n"
        plans = [self._plan_for_prompt(p) for p in self._plans_of(incident_id) if p["state"] in AI_EDITABLE_STATES]
        return txt + (
            "\nQUYỀN GHI (có người dùng cho phép): bạn được đề nghị ghi phương án. Hệ thống hỏi người dùng rồi mới ghi, nên không nói là đã ghi xong.\n"
            "Khi người dùng muốn tạo, sửa hoặc gửi duyệt phương án, bỏ quy tắc 5 phần: viết tối đa 5 câu nêu nguyên nhân có khả năng nhất và cách sửa, "
            "rồi kết thúc bằng ĐÚNG MỘT khối sau, nội dung là JSON hợp lệ, mỗi trường tối đa 2 câu, "
            "trong câu chữ gọi job bằng name_vi, không ghi mã job hay mã bằng chứng; riêng params.job_code phải là đúng mã job:\n"
            "```ew-write\n"
            '{"action": "create_plan", "title": "...", "summary": "...", "hypothesis": "...", "steps": [{"label": "...", "tool_code": "...", "params": {}, "expected_output": "..."}], '
            '"success_criteria": "...", "stop_conditions": "...", "rollback_plan": "..."}\n'
            "```\n"
            f"action được dùng: {', '.join(agent['allowed_writes'])}. update_plan và submit_plan phải có plan_id; update_plan chỉ gửi các trường cần đổi.\n"
            "Bước làm tay thì để tool_code là \"manual_review\" và params rỗng. Không đưa câu lệnh SQL ghi vào bước nào.\n"
            f"Công cụ được dùng trong steps: {json.dumps(tools, ensure_ascii=False)}\n"
            "create_plan phải điền đủ stop_conditions và rollback_plan, nếu thiếu thì không gửi duyệt được.\n"
            + (f"Job sửa dữ liệu dùng được cho bảng này (tool_code rerun_isolated_registered_job, params chỉ có job_code): {json.dumps(jobs, ensure_ascii=False)}\n"
               "Mỗi job tự sao lưu kỳ dữ liệu trước khi thay và hoàn tác được trên trang sự cố. Chỉ chọn job hợp với nguyên nhân. Tối đa 5 bước. Không thêm bước làm tay để xin duyệt, xác nhận đã duyệt hoặc đóng sự cố vì hệ thống đã có quy trình đó. Đặt một bước đo lại ngay trước job: kỳ đã đạt thì hệ thống tự bỏ qua job, còn lỗi thì chạy job.\n" if jobs else
               "Bảng này chưa có job sửa dữ liệu nào: không dùng rerun_isolated_registered_job, bước sửa để người làm tay.\n") +
            f"Phương án đang có của sự cố: {json.dumps(plans, ensure_ascii=False)}\n"
        )

    def _repair_options(self, incident_id: str) -> list[dict[str, Any]]:
        row = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone()
        return self.svc.repair_jobs.for_incident(self.svc._row_to_incident(row)) if row else []

    @staticmethod
    def _plan_for_prompt(p: dict[str, Any]) -> dict[str, Any]:
        """R-25: phương án do người gõ có thể chứa email, số điện thoại; gặp thì chỉ gửi mã và trạng thái ra LLM."""
        body = {k: p[k] for k in (*PLAN_TEXT_FIELDS, "steps")}
        try:
            ai_adv.scan_for_sensitive_data(body)
        except ai_adv.SensitiveDataError:
            body = {"note": "Nội dung bị ẩn vì có dữ liệu nhạy cảm. Không đề nghị sửa phương án này."}
        return {**{k: p[k] for k in ("plan_id", "version", "state")}, **body}

    def _plans_of(self, incident_id: str) -> list[dict[str, Any]]:
        ids = [r["plan_id"] for r in self.con.execute("SELECT DISTINCT plan_id FROM sp18_plan_revision WHERE incident_id=?", (incident_id,)).fetchall()]
        return [self.svc.sp18_plans.get_latest_revision(i) for i in ids]

    # ---- Nhận đề nghị từ câu trả lời của AI
    def capture(self, *, content: str, message_id: str, user: dict[str, Any], inc: dict[str, Any], agent: dict[str, Any], now: str) -> tuple[str, dict[str, Any] | None, str]:
        """Tách khối ew-write khỏi câu trả lời. Trả (nội dung hiển thị, yêu cầu ghi hoặc None, lý do không nhận). Người gọi giữ khóa và commit."""
        blocks = _BLOCK_RE.findall(content)
        if not blocks:
            return content, None, ""
        clean = _BLOCK_RE.sub("", content).strip() or "AI đề nghị ghi phương án. Xem nội dung ở phần chờ cho phép."
        if len(blocks) > 1:
            return clean, None, "AI gửi nhiều hơn một đề nghị ghi trong một câu trả lời."
        try:
            data = json.loads(blocks[0])
            action, plan_id, base_version, payload = self._validate(data, inc, agent)
        except (ValueError, TypeError) as exc:
            detail = "nội dung không phải JSON hợp lệ" if isinstance(exc, json.JSONDecodeError) else str(exc)
            return clean, None, f"Đề nghị ghi của AI chưa dùng được: {detail}"
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        rid = f"AIW-{uuid.uuid4().hex[:10].upper()}"
        digest = hashlib.sha256(f"{action}|{plan_id}|{base_version}|{body}".encode("utf-8")).hexdigest()
        self.con.execute(
            "INSERT INTO sp22_ai_write_request(request_id, incident_id, domain, owner_user_id, agent_id, message_id, action, plan_id, base_version, payload_json, payload_hash, state, created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,'PENDING',?)",
            (rid, inc["incident_id"], inc["domain"], user["user_id"], agent["agent_id"], message_id, action, plan_id, base_version, body, digest, now),
        )
        self.svc._audit(user["user_id"], user["role"], "ai_write_requested", "ai_write_request", rid, inc["domain"], None, "PENDING",
                        f"Tác tử '{agent['name']}' đề nghị: {WRITE_ACTIONS[action]} (chưa ghi, chờ người dùng cho phép)")
        return clean, self._public(self._row(rid)), ""

    def _validate(self, data: Any, inc: dict[str, Any], agent: dict[str, Any]) -> tuple[str, str | None, int | None, dict[str, Any]]:
        if not isinstance(data, dict):
            raise ValueError("nội dung phải là một đối tượng JSON")
        action = str(data.get("action") or "")
        if action not in agent["allowed_writes"]:
            raise ValueError(f"tác tử '{agent['name']}' không được phép '{WRITE_ACTIONS.get(action, action)}'")
        payload: dict[str, Any] = {}
        for k in PLAN_TEXT_FIELDS:
            if k in data and action != "submit_plan":
                if not isinstance(data[k], str):
                    raise ValueError(f"trường {k} phải là chữ")
                payload[k] = data[k].strip()
        if "steps" in data and action != "submit_plan":
            if not isinstance(data["steps"], list) or not data["steps"]:
                raise ValueError("danh sách bước trống hoặc sai kiểu")
            steps = sp18_mod.normalize_steps(data["steps"])
            outside = sorted({s["tool_code"] for s in steps} - set(agent["allowed_tools"]) - {"manual_review"})
            if outside:
                raise ValueError(f"tác tử '{agent['name']}' không được dùng công cụ {', '.join(outside)}")
            ev = inc.get("original_evidence") or {}
            for i, s in enumerate(steps, start=1):
                s["step_id"] = f"S{i}"
                # Nguồn và kỳ đo luôn theo sự cố: AI không được trỏ phương án sang bảng hoặc kỳ khác
                if s["tool_code"] == "check_registered_source":
                    s["params"] = {"conn_id": str(ev.get("conn_id") or ""), "table_name": str(ev.get("table_name") or inc["asset_name"])}
                elif s["tool_code"] == "remeasure_monitor_period":
                    s["params"] = {"observed_for": str(ev.get("observed_for") or ev.get("partition_date") or "")}
                elif s["tool_code"] == "rerun_isolated_registered_job":
                    code = str(s["params"].get("job_code") or "")
                    jobs = self.svc.repair_jobs.for_incident(inc)
                    named = [j["job_code"] for j in jobs if j["name_vi"] == code]  # mô hình hay ghi tên thay cho mã; khớp đúng một job thì ý định đã rõ, người dùng vẫn đọc lại trước khi gửi
                    code = named[0] if len(named) == 1 else code
                    if code not in {j["job_code"] for j in jobs}:
                        raise ValueError(f"job sửa dữ liệu '{code}' không có hoặc không dành cho bảng này")
                    s["params"] = {"job_code": code, "partition_date": str(ev.get("observed_for") or ev.get("partition_date") or "")}
            payload["steps"] = steps
        try:
            ai_adv.scan_for_sensitive_data(payload)
        except ai_adv.SensitiveDataError as exc:
            raise ValueError(str(exc)) from exc
        if sp18_mod.WRITE_SQL_BLOCK_RE.search(json.dumps(payload, ensure_ascii=False)):
            raise ValueError("có câu lệnh SQL ghi dữ liệu nguồn")
        if action == "create_plan":
            missing = [k for k in ("title", "steps") if not payload.get(k)]
            if missing:
                raise ValueError(f"thiếu {', '.join(missing)}")
            for k in PLAN_TEXT_FIELDS:  # trường AI bỏ trống ghi là trống, không để hệ thống tự điền chữ người dùng chưa thấy
                payload.setdefault(k, "")
            return action, None, None, payload
        plan_id = str(data.get("plan_id") or "")
        cur = self.svc.sp18_plans.get_latest_revision(plan_id)
        if not cur or cur["incident_id"] != inc["incident_id"]:
            raise ValueError("phương án không thuộc sự cố này")
        if cur["state"] not in (AI_EDITABLE_STATES if action == "update_plan" else {"DRAFT"}):
            raise ValueError(f"phương án đang ở trạng thái {cur['state']}")
        if action == "update_plan" and not payload:
            raise ValueError("không có trường nào cần sửa")
        return action, plan_id, int(cur["version"]), payload

    # ---- Người dùng quyết định
    def _row(self, request_id: str) -> dict[str, Any] | None:
        r = self.con.execute("SELECT * FROM sp22_ai_write_request WHERE request_id=?", (request_id,)).fetchone()
        return dict(r) if r else None

    def _incident_closed(self, incident_id: str) -> bool:
        """DEC-70: đề nghị ghi hết hiệu lực khi sự cố đã đóng, không theo thời gian."""
        r = self.con.execute("SELECT incident_status FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone()
        return not r or r["incident_status"] in ("RESOLVED", "CLOSED")

    def _public(self, row: dict[str, Any]) -> dict[str, Any]:
        payload = json.loads(row["payload_json"])
        cur = self.svc.sp18_plans.get_latest_revision(row["plan_id"]) if row["plan_id"] else None
        return {
            **{k: row[k] for k in ("request_id", "incident_id", "agent_id", "message_id", "action", "plan_id", "base_version", "payload_hash", "state", "created_at", "decided_at")},
            "action_label": WRITE_ACTIONS[row["action"]], "payload": payload, "result": json.loads(row["result_json"] or "{}"),
            "before": {k: cur.get(k) for k in payload} if cur and row["state"] == "PENDING" else None,
            "submit_content": {k: cur.get(k) for k in (*PLAN_TEXT_FIELDS, "steps")} if cur and row["state"] == "PENDING" and row["action"] == "submit_plan" else None,
            "expired": row["state"] == "PENDING" and self._incident_closed(row["incident_id"]),
            "stale": bool(row["state"] == "PENDING" and row["plan_id"] and (not cur or int(cur["version"]) != int(row["base_version"]))),
        }

    def list_for_incident(self, session_id: str, incident_id: str) -> dict[str, Any]:
        with self._lock:
            user, _inc, err = self.svc.personal_ai._authorize_incident(session_id, incident_id)
            if err:
                return err
            rows = self.con.execute(
                "SELECT * FROM sp22_ai_write_request WHERE incident_id=? AND owner_user_id=? ORDER BY created_at DESC LIMIT 50",
                (incident_id, user["user_id"]),
            ).fetchall()
            return {"status_code": 200, "requests": [self._public(dict(r)) for r in rows],
                    "agents": [{k: a[k] for k in ("agent_id", "name", "allowed_writes")} for a in self.agents()],
                    "can_write": bool(self.svc.iam.authorize(session_id, "propose_plan", domain=_inc["domain"])["allowed"])}

    def decide(self, session_id: str, request_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Quyền cho phép thuộc về đúng người đã hỏi AI; quyền ghi được kiểm lại tại thời điểm này, không dùng lại kết quả lúc AI đề nghị."""
        decision = str(body.get("decision") or "")
        if decision not in ("approve", "reject"):
            return {"status_code": 400, "error": "decision phải là approve hoặc reject"}
        with self._lock:
            row = self._row(request_id)
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy yêu cầu ghi '{request_id}'"}
            auth = self.svc.iam.authorize(session_id, "propose_plan", domain=row["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            user = auth["user"]
            if user["user_id"] != row["owner_user_id"]:
                return {"status_code": 403, "error": "Chỉ người đã hỏi AI mới được quyết định yêu cầu ghi này."}
            if str(body.get("payload_hash") or "") != row["payload_hash"]:
                return {"status_code": 409, "error_code": "WRITE_REQUEST_CHANGED", "error": "Nội dung bạn xem không khớp yêu cầu đang chờ. Hãy tải lại."}
            agent = self.agent(row["agent_id"])
            if decision == "approve" and (not agent or row["action"] not in agent["allowed_writes"]):
                return {"status_code": 409, "error_code": "AGENT_WRITE_REVOKED", "error": "Tác tử này đã bị tắt hoặc không còn được đề nghị thao tác này."}
            if decision == "approve" and self._incident_closed(row["incident_id"]):
                return {"status_code": 409, "error_code": "WRITE_REQUEST_EXPIRED", "error": "Sự cố đã đóng nên đề nghị ghi này hết hiệu lực."}
            now = sp18_mod._now_iso()
            claimed = self.con.execute(
                "UPDATE sp22_ai_write_request SET state=?, decided_at=? WHERE request_id=? AND state='PENDING'",
                ("APPLYING" if decision == "approve" else "REJECTED", now, request_id),
            ).rowcount
            if not claimed:
                return {"status_code": 409, "error_code": "WRITE_REQUEST_DECIDED", "error": "Yêu cầu ghi này đã được quyết định trước đó."}
            if decision == "reject":
                self.svc._audit(user["user_id"], user["role"], "ai_write_rejected", "ai_write_request", request_id, row["domain"], "PENDING", "REJECTED", "Người dùng từ chối đề nghị ghi của AI")
                self.con.commit()
                return {"status_code": 200, "request": self._public(self._row(request_id))}
            try:
                res = self._apply(session_id, row)
            except Exception as exc:
                self.con.rollback()  # không để phương án ghi dở được lưu cùng trạng thái lỗi
                self._finish(row, user, {"status_code": 500, "error": f"Lỗi hệ thống khi ghi ({type(exc).__name__})"})
                raise
            self._finish(row, user, res)
            ok = res["status_code"] in (200, 201)
            sent: dict[str, Any] = {}
            if ok and body.get("submit") and row["action"] != "submit_plan" and "submit_plan" in agent["allowed_writes"]:
                # Một lần bấm "Cho phép và gửi duyệt": gửi đúng phiên bản vừa ghi. Chưa gửi được thì phương án vẫn ở dạng nháp và lý do được trả về
                r = self.svc.transition_action_plan(session_id, res.get("plan_id") or row["plan_id"], "submit", expected_version=(res.get("plan") or {}).get("version"))
                sent = {"submitted": r["status_code"] == 200, "submit_error": r.get("error") if r["status_code"] != 200 else None}
            return {**sent, "status_code": 200 if ok else res["status_code"], "request": self._public(self._row(request_id)), "plan_id": res.get("plan_id") or row["plan_id"],
                    **({} if ok else {"error": res.get("error"), "error_code": res.get("error_code")})}

    def _apply(self, session_id: str, row: dict[str, Any]) -> dict[str, Any]:
        payload, plans = json.loads(row["payload_json"]), self.svc.sp18_plans
        if row["action"] == "create_plan":
            return plans.create_draft_from_ai_response(
                session_id, row["incident_id"], {"message_id": row["message_id"], "idempotency_key": row["request_id"]}, ai_fields=payload)
        if row["action"] == "update_plan":
            return plans.update_plan_draft(session_id, row["plan_id"], {**payload, "expected_version": row["base_version"]})
        return self.svc.transition_action_plan(session_id, row["plan_id"], "submit", expected_version=row["base_version"])

    def _finish(self, row: dict[str, Any], user: dict[str, Any], res: dict[str, Any]) -> None:
        ok = res["status_code"] in (200, 201)
        state = "APPROVED" if ok else "FAILED"
        summary = {"plan_id": res.get("plan_id") or row["plan_id"], "error": None if ok else res.get("error")}
        self.con.execute("UPDATE sp22_ai_write_request SET state=?, result_json=? WHERE request_id=?",
                         (state, json.dumps(summary, ensure_ascii=False), row["request_id"]))
        self.svc._audit(user["user_id"], user["role"], "ai_write_approved" if ok else "ai_write_failed", "ai_write_request", row["request_id"], row["domain"], "PENDING", state,
                        f"Người dùng cho phép AI ghi: {WRITE_ACTIONS[row['action']]} {summary['plan_id'] or ''}" + ("" if ok else f" — không ghi được: {summary['error']}"))
        self.con.commit()
