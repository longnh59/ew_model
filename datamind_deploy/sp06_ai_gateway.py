"""SP-06 (Vai trò 4): Deep link hai chiều theo phiên bản OpenMetadata & Adapter AI Gateway nội bộ.

Tuân thủ AGENTS.md (R-01, R-07, R-24, R-25):
- Chỉ dùng thư viện chuẩn Python (urllib.request, json, os, re).
- AI Gateway CHỈ nhận bằng chứng tổng hợp đã lọc PII/bí mật (qua om_ai_advisor.scan_for_sensitive_data + engine.sanitize_notification_message + engine.hash_user_segment).
- Mọi giả thuyết từ gateway phải dẫn evidence_id có thật trong gói bằng chứng; tự động loại bỏ evidence_id ảo.
- Không bao giờ thực thi SQL ghi dữ liệu; luôn có fallback cục bộ gắn nhãn rõ ràng khi gateway không khả dụng.
- Không commit bí mật; chỉ đọc từ tên biến môi trường (DQ_AI_GATEWAY_URL, DQ_AI_GATEWAY_TOKEN, DQ_AI_GATEWAY_ALLOWED_HOSTS).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT / "dq_ew"), str(ROOT / "datamind_deploy"), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import engine as dq_engine
import om_ai_advisor as ai_adv

WRITE_SQL_RE = re.compile(
    r"\b(?:INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|DROP\s+TABLE|TRUNCATE\s+TABLE|ALTER\s+TABLE|CREATE\s+TABLE)\b",
    re.IGNORECASE,
)


def _om_major_minor(om_version: str) -> tuple[int, int]:
    m = re.search(r"(\d+)\.(\d+)", str(om_version or ""))
    if not m:
        return (1, 5)
    return (int(m.group(1)), int(m.group(2)))


def om_ui_base(om_base_url: str | None) -> str:
    """OM_BASE_URL có thể là địa chỉ API, còn liên kết phải mở được trang giao diện."""
    return re.sub(r"/api(/v\d+)?$", "", str(om_base_url or "").strip().rstrip("/"))


def build_om_deep_links(
    *,
    asset_fqn: str,
    incident_id: str | None = None,
    om_base_url: str | None = None,
    om_version: str = "1.5.0",
    ew_base_url: str = "http://127.0.0.1:8766",
) -> dict[str, Any]:
    """Sinh deep link hai chiều EW <-> OpenMetadata theo phiên bản OpenMetadata."""
    raw_om = om_ui_base(om_base_url if om_base_url is not None else os.environ.get("OM_BASE_URL", ""))
    configured = bool(raw_om)
    eff_om = raw_om or "https://openmetadata.internal.example"
    eff_ew = str(ew_base_url or "http://127.0.0.1:8766").rstrip("/")
    q_fqn = urllib.parse.quote(str(asset_fqn or ""), safe="")
    major, minor = _om_major_minor(om_version)

    # OM >= 1.3 dùng /table/{fqn}/profiler/data-quality; OM 1.2 dùng /table/{fqn}/profiler
    if (major, minor) >= (1, 3):
        quality_path = f"/table/{q_fqn}/profiler/data-quality"
        incidents_path = "/incident-manager"
    else:
        quality_path = f"/table/{q_fqn}/profiler"
        incidents_path = f"/table/{q_fqn}/profiler"

    ew_to_om = {
        "om_version": str(om_version or "1.5.0"),
        "configured": configured,
        "link_status": "CONFIGURED_OPENMETADATA_URL" if configured else "TEMPLATE_OFFLINE_PLACEHOLDER",
        "table_url": f"{eff_om}/table/{q_fqn}",
        "lineage_url": f"{eff_om}/table/{q_fqn}/lineage",
        "quality_url": f"{eff_om}{quality_path}",
        "incident_manager_url": f"{eff_om}{incidents_path}",
    }

    om_to_ew = {
        "workspace_url": f"{eff_ew}/#/my_workspace?source=openmetadata",
        "asset_url": f"{eff_ew}/#/asset/{q_fqn}?source=openmetadata",
        "incident_url": (
            f"{eff_ew}/#/incident/{urllib.parse.quote(str(incident_id), safe='')}?source=openmetadata&asset_fqn={q_fqn}"
            if incident_id else None
        ),
        "resolve_api": (
            f"/api/v2/deeplink/resolve?source=openmetadata&asset_fqn={q_fqn}"
            + (f"&incident_id={urllib.parse.quote(str(incident_id), safe='')}" if incident_id else "")
        ),
    }

    return {
        "asset_fqn": asset_fqn,
        "incident_id": incident_id,
        "ew_to_om": ew_to_om,
        "om_to_ew": om_to_ew,
    }


def validate_gateway_url(url: str, *, allowed_hosts: str | None = None, production_mode: bool = False) -> str:
    """Chống SSRF cho AI Gateway nội bộ (kiểm tra http/https + allowlist DQ_AI_GATEWAY_ALLOWED_HOSTS)."""
    parsed = urllib.parse.urlparse(str(url or "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host:
        raise ValueError("URL AI Gateway phải dùng http:// hoặc https:// và có hostname hợp lệ")
    allow_raw = allowed_hosts if allowed_hosts is not None else os.environ.get("DQ_AI_GATEWAY_ALLOWED_HOSTS", "")
    allow_set = {h.strip().lower() for h in str(allow_raw or "").split(",") if h.strip()}
    if production_mode and not allow_set:
        raise ValueError("Chế độ production bắt buộc khai báo DQ_AI_GATEWAY_ALLOWED_HOSTS cho AI Gateway")
    if allow_set and host not in allow_set:
        raise ValueError(f"Host AI Gateway '{host}' không thuộc danh sách cho phép")
    return parsed.geturl()


def build_sanitized_gateway_payload(
    *,
    incident: dict[str, Any],
    confirmed_facts: list[dict[str, Any]],
    prompt_text: str,
    actor_id: str,
) -> dict[str, Any]:
    """Lọc PII/bí mật/SQL ghi và chỉ giữ tổng hợp trước khi gửi ra AI Gateway nội bộ (R-25)."""
    # Bước 1: Kiểm tra chặn cứng dữ liệu dòng thô, PII, JWT/secret, SQL ghi trong prompt & tiêu đề
    ai_adv.scan_for_sensitive_data({"prompt_text": prompt_text, "title": incident.get("title", "")})
    if WRITE_SQL_RE.search(str(prompt_text or "")):
        raise ai_adv.ReadOnlyViolationError("Cấm yêu cầu thực thi SQL ghi dữ liệu qua AI Gateway")

    safe_prompt = dq_engine.sanitize_notification_message(prompt_text or "Giải thích sự cố và đề xuất kiểm tra", "aggregate_only")
    safe_desc = dq_engine.sanitize_notification_message(incident.get("description_vi", ""), "aggregate_only")
    allowed_eids = [str(f["evidence_id"]) for f in confirmed_facts if f.get("evidence_id")]

    payload = {
        "schema_version": 1,
        "read_only": True,
        "aggregate_only": True,
        "actor_hash": dq_engine.hash_user_segment(actor_id),
        "incident_id": str(incident.get("incident_id") or ""),
        "asset_fqn": str(incident.get("asset_fqn") or ""),
        "domain": str(incident.get("domain") or ""),
        "dq_dimension": str(incident.get("dq_dimension") or ""),
        "priority": str(incident.get("priority") or ""),
        "observed_value": incident.get("observed_value"),
        "expected_range": incident.get("expected_range"),
        "threshold_text": str(incident.get("threshold_text") or ""),
        "denominator": incident.get("denominator"),
        "summary_vi": safe_desc,
        "allowed_evidence_ids": allowed_eids,
        "confirmed_facts": [
            {"evidence_id": str(f["evidence_id"]), "text": dq_engine.sanitize_notification_message(f["text"], "aggregate_only")}
            for f in confirmed_facts
        ],
        "downstream_assets": [
            {"fqn": str(d.get("fqn") or ""), "type": str(d.get("type") or ""), "domain": str(d.get("domain") or "")}
            for d in (incident.get("downstreams") or [])
        ],
        "prompt": safe_prompt,
    }
    # Kiểm tra lại toàn bộ payload đã lọc lần cuối trước khi xuất khỏi tiến trình
    # (bỏ qua actor_hash vì chính hàm này vừa băm SHA-256 một chiều sang usr_<16 hex>;
    # tránh false positive ngẫu nhiên ~0.44% khi chuỗi hex tình cờ chứa 10-12 chữ số liên tiếp).
    ai_adv.scan_for_sensitive_data({k: v for k, v in payload.items() if k != "actor_hash"})
    return payload


class InternalAIGatewayAdapter:
    """Adapter gọi AI Gateway nội bộ qua HTTP (chỉ gửi tổng hợp, dẫn evidence_id, fallback cục bộ có nhãn)."""

    def __init__(
        self,
        *,
        gateway_url: str | None = None,
        token_env: str = "DQ_AI_GATEWAY_TOKEN",
        allowed_hosts: str | None = None,
        timeout_s: float | None = None,
        production_mode: bool = False,
    ) -> None:
        self.gateway_url = (gateway_url if gateway_url is not None else os.environ.get("DQ_AI_GATEWAY_URL", "")).strip()
        self.token_env = token_env
        self.allowed_hosts = allowed_hosts
        self.timeout_s = float(timeout_s if timeout_s is not None else os.environ.get("DQ_AI_GATEWAY_TIMEOUT_S", "5"))
        self.production_mode = bool(production_mode)

    def is_configured(self) -> bool:
        return bool(self.gateway_url)

    def query(
        self,
        *,
        incident: dict[str, Any],
        confirmed_facts: list[dict[str, Any]],
        prompt_text: str,
        actor_id: str,
    ) -> dict[str, Any]:
        """Gửi yêu cầu tổng hợp tới AI Gateway nội bộ; trả về kết quả đã thẩm định evidence_id hoặc báo fallback."""
        payload = build_sanitized_gateway_payload(
            incident=incident,
            confirmed_facts=confirmed_facts,
            prompt_text=prompt_text,
            actor_id=actor_id,
        )
        allowed_eids = set(payload["allowed_evidence_ids"])

        if not self.gateway_url:
            return {
                "ok": False,
                "mode": "LOCAL_EVIDENCE_ADVISOR",
                "fallback_used": True,
                "fallback_reason": "Chưa cấu hình DQ_AI_GATEWAY_URL — chạy chế độ Trợ lý bằng chứng cục bộ",
                "sent_payload_hash": None,
            }

        try:
            url = validate_gateway_url(self.gateway_url, allowed_hosts=self.allowed_hosts, production_mode=self.production_mode)
            headers = {"Content-Type": "application/json; charset=utf-8", "Accept": "application/json"}
            token = os.environ.get(self.token_env, "").strip()
            if token:
                headers["Authorization"] = f"Bearer {token}"
            req = urllib.request.Request(
                url,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                raw = resp.read().decode("utf-8")
                data = json.loads(raw) if raw else {}
        except Exception as exc:
            return {
                "ok": False,
                "mode": "LOCAL_RULE_FALLBACK",
                "fallback_used": True,
                "fallback_reason": f"AI Gateway nội bộ không khả dụng ({exc}) — đã chuyển sang fallback cục bộ",
            }

        if not isinstance(data, dict):
            return {
                "ok": False,
                "mode": "LOCAL_RULE_FALLBACK",
                "fallback_used": True,
                "fallback_reason": "AI Gateway trả định dạng JSON không hợp lệ — đã chuyển sang fallback cục bộ",
            }

        # Chặn SQL ghi hoặc dữ liệu nhạy cảm nếu gateway trả ra nội dung vi phạm
        blocked_actions = []
        for k in ("execute_sql", "sql_to_run", "auto_close", "mutate_state"):
            if data.get(k):
                blocked_actions.append(k)
        raw_text_check = json.dumps(data, ensure_ascii=False)
        if WRITE_SQL_RE.search(raw_text_check):
            return {
                "ok": False,
                "mode": "LOCAL_RULE_FALLBACK",
                "fallback_used": True,
                "fallback_reason": "Phản hồi AI Gateway chứa câu lệnh SQL ghi bị cấm — đã chặn và chuyển sang fallback cục bộ",
                "blocked_actions": blocked_actions + ["write_sql_detected"],
            }
        try:
            ai_adv.scan_for_sensitive_data(data)
        except ai_adv.SensitiveDataError as exc:
            return {
                "ok": False,
                "mode": "LOCAL_RULE_FALLBACK",
                "fallback_used": True,
                "fallback_reason": f"Phản hồi AI Gateway vi phạm chính sách PII/bí mật ({exc}) — đã chuyển sang fallback cục bộ",
            }

        # Thẩm định evidence_id cho từng giả thuyết (bỏ mọi mã không tồn tại trong allowed_evidence_ids!)
        validated_hyps = []
        dropped_eids = []
        for idx, h in enumerate(data.get("hypotheses") or []):
            if not isinstance(h, dict):
                continue
            raw_ids = [str(x) for x in (h.get("evidence_ids") or h.get("evidence_refs") or [])]
            valid_ids = [eid for eid in raw_ids if eid in allowed_eids]
            dropped_eids.extend([eid for eid in raw_ids if eid not in allowed_eids])
            validated_hyps.append({
                "rank": idx + 1,
                "status": "Giả thuyết có bằng chứng" if valid_ids else "Giả thuyết chưa có bằng chứng",
                "cause": str(h.get("cause") or h.get("title") or "Giả thuyết cần xác minh"),
                "evidence_ids": valid_ids,
                "grounded": bool(valid_ids),
                "note": "Nguồn: AI Gateway nội bộ (chỉ đọc, đã thẩm định evidence_id)",
            })

        return {
            "ok": True,
            "mode": "INTERNAL_AI_GATEWAY",
            "fallback_used": False,
            "summary": str(data.get("summary") or ""),
            "hypotheses": validated_hyps,
            "investigation_steps": [str(s) for s in (data.get("investigation_steps") or []) if str(s).strip()],
            "proposed_remediation": [
                {"label": "Đề xuất (Gateway)", "option": str(r.get("option") if isinstance(r, dict) else r)}
                for r in (data.get("proposed_remediation") or [])
                if str(r).strip()
            ],
            "dropped_evidence_ids": dropped_eids,
            "blocked_actions": blocked_actions,
            "model_label": str(data.get("model") or "internal-gateway"),
        }
