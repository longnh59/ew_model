"""SP-05B, SP-05C & SP-M05 (Offline): HTTP API & Máy chủ giao diện OpenMetadata-First Operator Workspace.

Tuân thủ AGENTS.md:
- R-14: Không dùng header X-DQ-Actor; xác thực qua session_id ánh xạ phía server (Authorization: Bearer <session_id>).
- R-15: Dùng bảng route khai báo (ROUTES & ROUTES_V2), không nối dài if/elif.
- R-16: Lỗi đầu vào/chính sách trả 400, thiếu phiên 401, thiếu quyền 403, không thấy 404, xung đột 409, mất nguồn 503, 500 có log.
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
import re
from pathlib import Path
import urllib.parse

import om_e2e_service
import om_rest_iam_catalog
import om_spm05_service
import openmetadata_adapter
import sp06_ops_worker

logger = logging.getLogger("om_workspace_server")
HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
UI_HTML_PATH = HERE / "om_workspace_ui.html"
SPM05_HTML_PATH = HERE / "spm05_workspace.html"
SPM05_STATIC_DIR = HERE / "static" / "spm05"
FONTS_STATIC_DIR = REPO_ROOT / "live_lab" / "static" / "fonts"

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".woff2": "font/woff2",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".txt": "text/plain; charset=utf-8",
}


def _extract_session_id(headers, query):
    auth = headers.get("Authorization") or ""
    if auth.startswith("Bearer "):
        return auth[len("Bearer "):].strip()
    return (query.get("session_id") or [""])[0].strip()


# ---------------- Legacy SP-05B / SP-05C /api/v1 handlers (preserved 100%) ----------------
def _h_sessions(svc, _m, _body, _headers, _query):
    return 200, {"sessions": svc.list_sessions()}


def _h_workspace(svc, _m, _body, headers, query):
    sid = _extract_session_id(headers, query)
    res = svc.get_workspace_snapshot(sid)
    return res.get("status_code", 200), res


def _h_incident_detail(svc, m, _body, headers, query):
    sid = _extract_session_id(headers, query)
    direct = (query.get("direct") or ["0"])[0] in ("1", "true", "yes")
    res = svc.get_incident_detail(sid, m.group("key"), direct_url=direct)
    return res.get("status_code", 200), res


def _h_incident_assign(svc, m, body, headers, query):
    sid = _extract_session_id(headers, query)
    aid = body.get("assignee_id")
    atype = body.get("assignee_type")
    if not aid or not atype:
        return 400, {"error": "Thiếu assignee_id hoặc assignee_type bắt buộc (R-17)"}
    res = svc.assign_incident(sid, m.group("key"), aid, atype)
    return res.get("status_code", 200), res


def _h_incident_diagnose(svc, m, body, headers, query):
    sid = _extract_session_id(headers, query)
    outage = bool(body.get("simulate_llm_outage", False))
    res = svc.diagnose_incident(sid, m.group("key"), simulate_llm_outage=outage)
    return res.get("status_code", 200), res


def _h_incident_remeasure(svc, m, _body, headers, query):
    sid = _extract_session_id(headers, query)
    res = svc.remeasure_incident(sid, m.group("key"))
    return res.get("status_code", 200), res


def _h_incident_close(svc, m, body, headers, query):
    sid = _extract_session_id(headers, query)
    note = body.get("verification_note", "")
    verified_ids = body.get("verified_downstream_ids") or []
    reason = body.get("close_reason") or "đã sửa"
    res = svc.close_incident(sid, m.group("key"), note, verified_ids, close_reason=reason)
    return res.get("status_code", 200), res


def _h_source_scenario(svc, m, body, headers, query):
    sid = _extract_session_id(headers, query)
    pid = svc.resolve_session(sid)
    if not pid:
        return 401, {"error": "Chưa xác thực phiên đăng nhập"}
    meta = svc.incident_meta.get(m.group("key"))
    if not meta:
        return 404, {"error": f"Không tìm thấy sự cố {m.group('key')}"}
    asset = svc.catalog.get_by_id(meta["asset_id"])
    auth = svc.authorizer.authorize(pid, "trigger_remeasure", asset)
    if not auth["allowed"]:
        return 403, {"error": "Từ chối thay đổi trạng thái nguồn giả lập", "authz": auth}
    scenario = str(body.get("scenario") or "").strip()
    custom_val = body.get("custom_value")
    updated = svc.set_source_scenario(meta["asset_id"], meta["metric"], meta["period"], scenario, custom_value=custom_val)
    return 200, {"source_state": updated}


def _h_audit(svc, _m, _body, headers, query):
    sid = _extract_session_id(headers, query)
    limit = int((query.get("limit") or ["50"])[0])
    res = svc.get_audit_timeline(sid, limit=limit)
    return res.get("status_code", 200), res


def _h_monitoring(svc, _m, _body, headers, query):
    sid = _extract_session_id(headers, query)
    res = svc.get_integration_monitoring(sid)
    return res.get("status_code", 200), res


ROUTES = (
    ("GET", re.compile(r"^/api/v1/sessions$"), _h_sessions),
    ("GET", re.compile(r"^/api/v1/workspace$"), _h_workspace),
    ("GET", re.compile(r"^/api/v1/incidents/(?P<key>[A-Za-z0-9_-]+)$"), _h_incident_detail),
    ("POST", re.compile(r"^/api/v1/incidents/(?P<key>[A-Za-z0-9_-]+)/assign$"), _h_incident_assign),
    ("POST", re.compile(r"^/api/v1/incidents/(?P<key>[A-Za-z0-9_-]+)/ai-diagnose$"), _h_incident_diagnose),
    ("POST", re.compile(r"^/api/v1/incidents/(?P<key>[A-Za-z0-9_-]+)/remeasure$"), _h_incident_remeasure),
    ("POST", re.compile(r"^/api/v1/incidents/(?P<key>[A-Za-z0-9_-]+)/close$"), _h_incident_close),
    ("POST", re.compile(r"^/api/v1/incidents/(?P<key>[A-Za-z0-9_-]+)/source-scenario$"), _h_source_scenario),
    ("GET", re.compile(r"^/api/v1/audit$"), _h_audit),
    ("GET", re.compile(r"^/api/v1/monitoring$"), _h_monitoring),
)


# ---------------- SP-M05 /api/v2 handlers ----------------
def _v2_bootstrap(svc, _m, _body, headers, query):
    r = svc.get_bootstrap(_extract_session_id(headers, query))
    return r.get("status_code", 200), r


def _v2_my_workspace(svc, _m, _body, headers, query):
    r = svc.get_my_workspace(
        _extract_session_id(headers, query),
        scope=(query.get("scope") or ["all"])[0],
        search=(query.get("search") or [""])[0],
        priority=(query.get("priority") or [""])[0],
        status=(query.get("status") or [""])[0],
        page=int((query.get("page") or ["1"])[0]),
        page_size=int((query.get("page_size") or ["10"])[0]),
    )
    return r.get("status_code", 200), r


def _v2_data_health(svc, _m, _body, headers, query):
    r = svc.get_data_health(_extract_session_id(headers, query), domain_filter=(query.get("domain") or [""])[0])
    return r.get("status_code", 200), r


def _v2_asset_detail(svc, m, _body, headers, query):
    fqn = urllib.parse.unquote(m.group("fqn"))
    r = svc.get_asset_detail(_extract_session_id(headers, query), fqn)
    return r.get("status_code", 200), r


def _v2_incidents_list(svc, _m, _body, headers, query):
    r = svc.list_incidents(
        _extract_session_id(headers, query),
        bucket=(query.get("bucket") or ["all"])[0],
        search=(query.get("search") or [""])[0],
        priority=(query.get("priority") or [""])[0],
    )
    return r.get("status_code", 200), r


def _v2_incident_detail(svc, m, _body, headers, query):
    r = svc.get_incident_detail(_extract_session_id(headers, query), m.group("id"))
    return r.get("status_code", 200), r


def _v2_incident_assign(svc, m, body, headers, query):
    aid = body.get("assignee_id")
    atype = body.get("assignee_type", "user")
    if not aid:
        return 400, {"error": "Thiếu assignee_id bắt buộc (R-17)"}
    r = svc.claim_or_assign_incident(
        _extract_session_id(headers, query), m.group("id"),
        assignee_id=aid, assignee_type=atype,
        expected_version=body.get("expected_version"),
        idempotency_key=body.get("idempotency_key"),
    )
    return r.get("status_code", 200), r


def _v2_incident_source_state(svc, m, body, headers, query):
    r = svc.set_demo_source_state(_extract_session_id(headers, query), m.group("id"), str(body.get("scenario") or ""))
    return r.get("status_code", 200), r


def _v2_incident_remeasure(svc, m, body, headers, query):
    r = svc.remeasure_incident(_extract_session_id(headers, query), m.group("id"), idempotency_key=body.get("idempotency_key"))
    return r.get("status_code", 200), r


def _v2_incident_close(svc, m, body, headers, query):
    r = svc.close_incident(
        _extract_session_id(headers, query), m.group("id"),
        close_reason=str(body.get("close_reason") or ""),
        verification_note=str(body.get("verification_note") or ""),
        verified_downstreams=body.get("verified_downstreams") or [],
        expected_version=body.get("expected_version"),
    )
    return r.get("status_code", 200), r


def _v2_incident_ai(svc, m, body, headers, query):
    r = svc.diagnose_with_ai(
        _extract_session_id(headers, query), m.group("id"),
        prompt_text=str(body.get("prompt_text") or ""),
        simulate_unavailable=bool(body.get("simulate_unavailable", False)),
        connection_id=body.get("connection_id"), model_id=body.get("model_id"), conversation_id=body.get("conversation_id"),
    )
    return r.get("status_code", 200), r


def _v2_incident_create_plan(svc, m, body, headers, query):
    r = svc.create_action_plan(_extract_session_id(headers, query), m.group("id"), body)
    return r.get("status_code", 200), r


def _v2_plan_transition(svc, m, body, headers, query):
    r = svc.transition_action_plan(
        _extract_session_id(headers, query), m.group("id"),
        str(body.get("action") or ""), reason=str(body.get("reason") or ""),
        expected_version=body.get("expected_version"),
        expected_hash=body.get("expected_hash"),
    )
    return r.get("status_code", 200), r


def _v2_incident_plan_from_ai(svc, m, body, headers, query):
    r = svc.create_plan_draft_from_ai(_extract_session_id(headers, query), m.group("id"), body)
    return r.get("status_code", 200), r


def _v2_plan_detail(svc, m, _body, headers, query):
    r = svc.get_plan_detail(_extract_session_id(headers, query), m.group("id"))
    return r.get("status_code", 200), r


def _v2_plan_update(svc, m, body, headers, query):
    r = svc.update_plan_draft(_extract_session_id(headers, query), m.group("id"), body)
    return r.get("status_code", 200), r


def _v2_plan_dry_run(svc, m, body, headers, query):
    r = svc.dry_run_action_plan(_extract_session_id(headers, query), m.group("id"), body)
    return r.get("status_code", 200), r


def _v2_plan_execute(svc, m, body, headers, query):
    r = svc.execute_action_plan(_extract_session_id(headers, query), m.group("id"), body)
    return r.get("status_code", 200), r


def _v2_plan_runs(svc, m, _body, headers, query):
    r = svc.list_plan_runs(_extract_session_id(headers, query), m.group("id"))
    return r.get("status_code", 200), r


def _v2_plan_run_cancel(svc, m, _body, headers, query):
    r = svc.cancel_plan_run(_extract_session_id(headers, query), m.group("id"))
    return r.get("status_code", 200), r


def _v2_plan_run_reconcile(svc, m, body, headers, query):
    r = svc.reconcile_plan_run(_extract_session_id(headers, query), m.group("id"), step_id=str((body or {}).get("step_id") or ""))
    return r.get("status_code", 200), r


def _v2_plan_run_confirm_manual(svc, m, body, headers, query):
    r = svc.confirm_manual_plan_step(_extract_session_id(headers, query), m.group("id"), body)
    return r.get("status_code", 200), r


def _v2_plan_run_retry(svc, m, _body, headers, query):
    r = svc.retry_plan_run(_extract_session_id(headers, query), m.group("id"))
    return r.get("status_code", 200), r


def _v2_ai_hub(svc, _m, _body, headers, query):
    r = svc.get_ai_hub(_extract_session_id(headers, query))
    return r.get("status_code", 200), r


def _v2_ai_feedback(svc, m, body, headers, query):
    r = svc.submit_ai_feedback(
        _extract_session_id(headers, query), m.group("id"),
        rating=str(body.get("rating") or ""), note=str(body.get("note") or ""),
    )
    return r.get("status_code", 200), r


def _v2_monitors_list(svc, _m, _body, headers, query):
    r = svc.get_monitor_config_data(_extract_session_id(headers, query))
    return r.get("status_code", 200), r


def _v2_monitors_preview(svc, _m, body, headers, query):
    r = svc.preview_monitor_wizard(_extract_session_id(headers, query), body)
    return r.get("status_code", 200), r


def _v2_monitors_suggest(svc, _m, _body, headers, query):
    r = svc.monitor_suggestions(_extract_session_id(headers, query), (query.get("asset_fqn") or [""])[0])
    return r.get("status_code", 200), r


def _v2_monitors_save(svc, _m, body, headers, query):
    r = svc.save_monitor(_extract_session_id(headers, query), body)
    return r.get("status_code", 200), r


def _v2_monitor_action(svc, m, body, headers, query):
    r = svc.mutate_monitor_state(_extract_session_id(headers, query), m.group("id"), str(body.get("action") or ""))
    return r.get("status_code", 200), r


def _v2_demo_accounts(svc, *_args):
    if svc.production_mode:
        return 403, {"error": "Đã tắt chế độ thử nghiệm."}
    return 200, {"demo": svc.iam.list_demo_identities()}


def _v2_demo_access(svc, _m, body, headers, query):
    r = svc.set_demo_access(_extract_session_id(headers, query), body)
    return r["status_code"], r


def _v2_governance(svc, _m, _body, headers, query):
    r = svc.get_governance_overview(_extract_session_id(headers, query))
    return r.get("status_code", 200), r


def _v2_demo_reset(svc, _m, body, headers, query):
    r = svc.reset_demo(_extract_session_id(headers, query), confirmed=bool(body.get("confirmed", False)))
    return r.get("status_code", 200), r


def _v2_deeplink_resolve(svc, _m, _body, headers, query):
    r = svc.resolve_deep_link(
        _extract_session_id(headers, query),
        asset_fqn=(query.get("asset_fqn") or [""])[0],
        asset_id=(query.get("asset_id") or [""])[0],
        om_instance=(query.get("om_instance") or [""])[0],
        incident_id=(query.get("incident_id") or [""])[0],
        source=(query.get("source") or ["openmetadata"])[0],
    )
    return r.get("status_code", 200), r


def _v2_outbox_replay(svc, m, body, headers, query):
    r = svc.replay_outbox_delivery(
        _extract_session_id(headers, query),
        m.group("id"),
        extra_attempts=int(body.get("extra_attempts") or 2),
    )
    return r.get("status_code", 200), r


def _v2_provenance_summary(svc, _m, _body, headers, query):
    auth = svc.iam.authorize(_extract_session_id(headers, query), "view_incidents")
    if not auth["allowed"]:
        return auth["status_code"], {"error": auth["reason"]}
    return 200, {"status_code": 200, "provenance_summary": svc.get_provenance_summary(auth["user"])}


# ---------------- SP-07 Configuration Center, Multi-DB, OM Sync & Scheduler handlers ----------------
def _v2_sync_status(svc, _m, _body, headers, query):
    res = svc.get_sync_status(_extract_session_id(headers, query))
    return res["status_code"], res


def _v2_config_center_get(svc, _m, _body, headers, query):
    r = svc.get_config_center(_extract_session_id(headers, query))
    return r.get("status_code", 200), r


def _v2_config_section_update(svc, m, body, headers, query):
    r = svc.update_config_section(
        _extract_session_id(headers, query),
        m.group("section"),
        body.get("value") if isinstance(body.get("value"), dict) else body,
        reason=str(body.get("reason") or ""),
    )
    return r.get("status_code", 200), r


def _v2_config_history_rollback(svc, m, body, headers, query):
    r = svc.rollback_config_history(
        _extract_session_id(headers, query),
        int(m.group("id")),
        reason=str(body.get("reason") or ""),
    )
    return r.get("status_code", 200), r


def _v2_om_test(svc, _m, _body, headers, query):
    r = svc.test_openmetadata_connection(_extract_session_id(headers, query))
    return r.get("status_code", 200), r


def _om_check(mode):
    def handle(svc, _m, body, headers, query):
        if body:
            return 400, {"error": "Chỉ sử dụng cấu hình đã lưu."}
        r = svc.test_openmetadata_connection(_extract_session_id(headers, query), mode)
        return r["status_code"], r
    return handle


def _v2_om_sync(svc, _m, body, headers, query):
    r = svc.sync_openmetadata(
        _extract_session_id(headers, query),
        force=bool(body.get("force", True)),
        incremental=bool(body.get("incremental", False)),
    )
    return r.get("status_code", 200), r


def _v2_db_upsert(svc, _m, body, headers, query):
    r = svc.upsert_db_connection(_extract_session_id(headers, query), body)
    return r.get("status_code", 200), r


def _v2_db_probe(svc, m, body, headers, query):
    sid, conn_id = _extract_session_id(headers, query), m.groupdict().get("id")
    r = svc.probe_saved_db_connection(sid, conn_id) if conn_id else svc.probe_db_connection(sid, body)
    return r.get("status_code", 200), r


def _v2_db_state(svc, m, body, headers, query):
    r = svc.set_db_connection_state(_extract_session_id(headers, query), m.group("id"), str(body.get("action") or ""))
    return r.get("status_code", 200), r


def _v2_db_test(svc, m, body, headers, query):
    r = svc.test_db_connection(
        _extract_session_id(headers, query), m.group("id"),
        live_access=bool(body.get("live_access", False)),
    )
    return r.get("status_code", 200), r


def _v2_db_discover(svc, m, body, headers, query):
    r = svc.discover_db_connection(
        _extract_session_id(headers, query), m.group("id"),
        schema_filter=str(body.get("schema") or (query.get("schema") or [""])[0] or ""),
        search=str(body.get("search") or (query.get("search") or [""])[0] or ""),
        limit=int(body.get("limit") or (query.get("limit") or ["50"])[0] or 50),
        offset=int(body.get("offset") or (query.get("offset") or ["0"])[0] or 0),
        live_access=bool(body.get("live_access", False)),
    )
    return r.get("status_code", 200), r


def _v2_sources_overview(svc, _m, _body, headers, query):
    r = svc.get_sources_overview(_extract_session_id(headers, query))
    return r.get("status_code", 200), r


def _v2_sources_om_catalog(svc, _m, _body, headers, query):
    r = svc.browse_om_catalog(
        _extract_session_id(headers, query),
        level=(query.get("level") or ["table"])[0],
        service_name=(query.get("service_name") or [""])[0],
        database_name=(query.get("database_name") or [""])[0],
        schema_name=(query.get("schema_name") or [""])[0],
        search=(query.get("search") or [""])[0],
        page=int((query.get("page") or ["1"])[0] or 1),
        page_size=int((query.get("page_size") or ["20"])[0] or 20),
    )
    return r.get("status_code", 200), r


def _v2_sources_om_preview(svc, _m, body, headers, query):
    r = svc.preview_om_import(_extract_session_id(headers, query), body)
    return r.get("status_code", 200), r


def _v2_sources_om_commit(svc, _m, body, headers, query):
    r = svc.commit_om_import(_extract_session_id(headers, query), body)
    return r.get("status_code", 200), r


def _v2_sources_mapping_rollback(svc, m, body, headers, query):
    r = svc.rollback_om_mapping(
        _extract_session_id(headers, query), m.group("id"), reason=str(body.get("reason") or ""),
    )
    return r.get("status_code", 200), r


def _v2_local_table(svc, _m, body, headers, query):
    r = svc.register_local_table(_extract_session_id(headers, query), body)
    return r.get("status_code", 200), r


def _v2_notifications(svc, _m, _body, headers, query):
    r = svc.get_notifications(_extract_session_id(headers, query))
    return r.get("status_code", 200), r


def _v2_notifications_seen(svc, _m, body, headers, query):
    r = svc.mark_notifications_seen(_extract_session_id(headers, query), body.get("last_id"))
    return r.get("status_code", 200), r


def _v2_scheduler_status(svc, _m, _body, headers, query):
    r = svc.get_scheduler_status(_extract_session_id(headers, query))
    return r.get("status_code", 200), r


def _v2_scheduler_run(svc, _m, body, headers, query):
    r = svc.run_scheduler_cycle(
        _extract_session_id(headers, query),
        observed_for=body.get("observed_for"),
        force_rerun=bool(body.get("force_rerun", False)),
        monitor_ids=body.get("monitor_ids"),
    )
    return r.get("status_code", 200), r


def _v2_monitor_run(svc, m, body, headers, query):
    r = svc.run_single_monitor(
        _extract_session_id(headers, query),
        m.group("id"),
        observed_for=body.get("observed_for"),
        force_rerun=bool(body.get("force_rerun", True)),
    )
    return r.get("status_code", 200), r


def _v2_ai_gateway_test(svc, _m, _body, headers, query):
    r = svc.test_ai_gateway(_extract_session_id(headers, query))
    return r.get("status_code", 200), r


def _v2_notification_test(svc, _m, body, headers, query):
    r = svc.send_test_notification(_extract_session_id(headers, query), body)
    return r.get("status_code", 200), r


def _v2_om_alerts(svc, _m, _body, headers, query):
    r = svc.om_alerts_overview(_extract_session_id(headers, query))
    return r.get("status_code", 200), r


def _v2_om_alert_create(svc, _m, body, headers, query):
    r = svc.create_om_alert(_extract_session_id(headers, query), body)
    return r.get("status_code", 200), r


def _v2_ops_status(svc, _m, _body, headers, query):
    r = svc.get_operations_status(_extract_session_id(headers, query))
    return r.get("status_code", 200), r


def _v2_ops_sla_check(svc, _m, _body, headers, query):
    r = svc.run_sla_check(_extract_session_id(headers, query))
    return r.get("status_code", 200), r


def _v2_ops_digest(svc, _m, body, headers, query):
    r = svc.generate_tier_digest(
        _extract_session_id(headers, query),
        period_type=str(body.get("period_type") or "daily"),
        tier=body.get("tier"),
    )
    return r.get("status_code", 200), r


def _v2_setup_wizard_get(svc, _m, _body, headers, query):
    r = svc.get_setup_wizard_state(_extract_session_id(headers, query))
    return r.get("status_code", 200), r


def _v2_setup_wizard_step(svc, m, body, headers, query):
    r = svc.execute_setup_wizard_step(_extract_session_id(headers, query), int(m.group("step")), body)
    return r.get("status_code", 200), r


def _v2_monitor_backfill(svc, m, body, headers, query):
    r = svc.run_monitor_backfill(
        _extract_session_id(headers, query),
        m.group("id"),
        start_date=str(body.get("start_date") or ""),
        end_date=str(body.get("end_date") or ""),
        cadence=body.get("cadence"),
        history_only=bool(body.get("history_only")),
    )
    return r.get("status_code", 200), r


# ---------------- SP-12A Personal AI Connections, Provider Policy & Real Chat handlers ----------------
def _v2_host_preview(svc, m, body, headers, query):
    sid = _extract_session_id(headers, query)
    r = svc.personal_ai.endpoint_preview(sid, body)
    return r.get("status_code", 200), r


def _v2_host_request(svc, m, body, headers, query):
    sid = _extract_session_id(headers, query)
    r = svc.personal_ai.endpoint_preview(sid, body, submit=True)
    return r.get("status_code", 200), r


def _v2_host_decision(svc, m, body, headers, query):
    sid = _extract_session_id(headers, query)
    r = svc.personal_ai.decide_host(sid, m.group("rid"), body)
    return r.get("status_code", 200), r


def _v2_ai_providers_get(svc, _m, _body, headers, query):
    r = svc.get_ai_providers(_extract_session_id(headers, query))
    return r.get("status_code", 200), r


def _v2_ai_provider_save(svc, m, body, headers, query):
    r = svc.personal_ai.save_custom_provider(_extract_session_id(headers, query), m.groupdict().get("pid") or "", body)
    return r.get("status_code", 200), r


def _v2_ai_provider_delete(svc, m, _body, headers, query):
    r = svc.personal_ai.delete_custom_provider(_extract_session_id(headers, query), m.group("pid"))
    return r.get("status_code", 200), r


def _v2_ai_provider_policy_update(svc, m, body, headers, query):
    r = svc.update_ai_provider_policy(_extract_session_id(headers, query), m.group("pid"), body)
    return r.get("status_code", 200), r


def _v2_my_ai_conns_list(svc, _m, _body, headers, query):
    r = svc.list_my_ai_connections(_extract_session_id(headers, query))
    return r.get("status_code", 200), r


def _v2_my_ai_conns_create(svc, _m, body, headers, query):
    r = svc.create_my_ai_connection(_extract_session_id(headers, query), body)
    return r.get("status_code", 201), r


def _v2_my_ai_conns_update(svc, m, body, headers, query):
    r = svc.update_my_ai_connection(_extract_session_id(headers, query), m.group("id"), body)
    return r.get("status_code", 200), r


def _v2_my_ai_conns_delete(svc, m, _body, headers, query):
    r = svc.delete_my_ai_connection(_extract_session_id(headers, query), m.group("id"))
    return r.get("status_code", 200), r


def _v2_my_ai_conns_test(svc, m, body, headers, query):
    r = svc.test_my_ai_connection(
        _extract_session_id(headers, query),
        m.group("id"),
        level=str(body.get("level") or "connection"),
        confirm_cost=body.get("confirm_cost") is True,
    )
    return r.get("status_code", 200), r


def _v2_incident_system_evidence(svc, m, _body, headers, query):
    r = svc.get_incident_system_evidence(_extract_session_id(headers, query), m.group("id"))
    return r.get("status_code", 200), r


def _v2_incident_ai_convs_list(svc, m, _body, headers, query):
    r = svc.list_incident_ai_conversations(_extract_session_id(headers, query), m.group("id"))
    return r.get("status_code", 200), r


def _v2_incident_ai_convs_create(svc, m, body, headers, query):
    r = svc.create_incident_ai_conversation(
        _extract_session_id(headers, query), m.group("id"),
        connection_id=body.get("connection_id"), title=str(body.get("title") or ""),
    )
    return r.get("status_code", 201), r


def _v2_ai_conv_clear(svc, m, _body, headers, query):
    r = svc.clear_ai_conversation(_extract_session_id(headers, query), m.group("id"))
    return r.get("status_code", 200), r


def _v2_incident_ai_chat(svc, m, body, headers, query):
    r = svc.send_incident_ai_chat(
        _extract_session_id(headers, query),
        m.group("id"),
        prompt_text=str(body.get("prompt_text") or body.get("message") or ""),
        connection_id=body.get("connection_id"),
        model_id=body.get("model_id"),
        conversation_id=body.get("conversation_id"),
        agent_id=body.get("agent_id"),
    )
    return r.get("status_code", 200), r


def _v2_ai_write_requests(svc, m, _body, headers, query):
    r = svc.ai_writes.list_for_incident(_extract_session_id(headers, query), m.group("id"))
    return r.get("status_code", 200), r


def _v2_ai_write_decide(svc, m, body, headers, query):
    r = svc.ai_writes.decide(_extract_session_id(headers, query), m.group("id"), body)
    return r.get("status_code", 200), r


def _v2_explore_assets(svc, _m, _body, headers, query):
    r = svc.get_explore_assets(
        _extract_session_id(headers, query),
        search=(query.get("search") or [""])[0],
        domain=(query.get("domain") or [""])[0],
        data_product=(query.get("data_product") or [""])[0],
        team=(query.get("team") or [""])[0],
        ownership=(query.get("ownership") or ["all"])[0],
        asset_type=(query.get("asset_type") or ["all"])[0],
        service=(query.get("service") or [""])[0],
    )
    return r.get("status_code", 200), r


def _v2_governance_org(svc, _m, _body, headers, query):
    om_inst = (query.get("om_instance") or [""])[0] or None
    r = svc.get_governance_org(_extract_session_id(headers, query), om_instance=om_inst)
    return r.get("status_code", 200), r


def _v2_governance_permission_check(svc, _m, body, headers, query):
    r = svc.check_permission_explain(_extract_session_id(headers, query), body or {})
    return r.get("status_code", 200), r


def _v2_governance_om_contract_sync(svc, _m, body, headers, query):
    r = svc.sync_om_contract(_extract_session_id(headers, query), body or {})
    return r.get("status_code", 200), r


def _v2_auth_login(svc, _m, body, _headers, _query):
    r = svc.login_with_om_account(body or {})
    return r.get("status_code", 200), r


def _v2_auth_logout(svc, _m, _body, headers, query):
    r = svc.logout_session(_extract_session_id(headers, query))
    return r.get("status_code", 200), r


def _v2_repair_list(svc, _m, _body, headers, query):
    r = svc.repair_jobs.list(_extract_session_id(headers, query))
    return r["status_code"], r


def _v2_repair_save(svc, _m, body, headers, query):
    r = svc.repair_jobs.save(_extract_session_id(headers, query), body)
    return r["status_code"], r


def _v2_repair_probe(svc, _m, body, headers, query):
    r = svc.repair_jobs.probe(_extract_session_id(headers, query), body)
    return r["status_code"], r


def _v2_repair_state(svc, m, body, headers, query):
    r = svc.repair_jobs.set_state(_extract_session_id(headers, query), m.group("id"), str(body.get("action") or ""))
    return r["status_code"], r


def _v2_repair_rollback(svc, m, body, headers, query):
    r = svc.repair_jobs.rollback(_extract_session_id(headers, query), m.group("id"), check_only=bool((body or {}).get("check_only")))
    return r["status_code"], r


ROUTES_V2 = (
    ("GET", re.compile(r"^/api/v2/repair-jobs$"), _v2_repair_list),
    ("POST", re.compile(r"^/api/v2/repair-jobs$"), _v2_repair_save),
    ("POST", re.compile(r"^/api/v2/repair-jobs/probe$"), _v2_repair_probe),
    ("POST", re.compile(r"^/api/v2/repair-jobs/(?P<id>[A-Za-z0-9_-]+)/state$"), _v2_repair_state),
    ("POST", re.compile(r"^/api/v2/repair-runs/(?P<id>[A-Za-z0-9_-]+)/rollback$"), _v2_repair_rollback),
    ("POST", re.compile(r"^/api/v2/auth/login$"), _v2_auth_login),
    ("POST", re.compile(r"^/api/v2/auth/logout$"), _v2_auth_logout),
    ("GET", re.compile(r"^/api/v2/explore/assets$"), _v2_explore_assets),
    ("GET", re.compile(r"^/api/v2/governance/org$"), _v2_governance_org),
    ("POST", re.compile(r"^/api/v2/governance/permission-check$"), _v2_governance_permission_check),
    ("POST", re.compile(r"^/api/v2/governance/om-contract-sync$"), _v2_governance_om_contract_sync),
    ("GET", re.compile(r"^/api/v2/bootstrap$"), _v2_bootstrap),
    ("GET", re.compile(r"^/api/v2/my-workspace$"), _v2_my_workspace),
    ("GET", re.compile(r"^/api/v2/notifications$"), _v2_notifications),
    ("POST", re.compile(r"^/api/v2/notifications/seen$"), _v2_notifications_seen),
    ("POST", re.compile(r"^/api/v2/sources/local-tables$"), _v2_local_table),
    ("GET", re.compile(r"^/api/v2/data-health$"), _v2_data_health),
    ("GET", re.compile(r"^/api/v2/assets/(?P<fqn>.+)$"), _v2_asset_detail),
    ("GET", re.compile(r"^/api/v2/incidents$"), _v2_incidents_list),
    ("GET", re.compile(r"^/api/v2/incidents/(?P<id>[A-Za-z0-9_-]+)$"), _v2_incident_detail),
    ("POST", re.compile(r"^/api/v2/incidents/(?P<id>[A-Za-z0-9_-]+)/assign$"), _v2_incident_assign),
    ("POST", re.compile(r"^/api/v2/incidents/(?P<id>[A-Za-z0-9_-]+)/source-state$"), _v2_incident_source_state),
    ("POST", re.compile(r"^/api/v2/incidents/(?P<id>[A-Za-z0-9_-]+)/remeasure$"), _v2_incident_remeasure),
    ("POST", re.compile(r"^/api/v2/incidents/(?P<id>[A-Za-z0-9_-]+)/close$"), _v2_incident_close),
    ("POST", re.compile(r"^/api/v2/incidents/(?P<id>[A-Za-z0-9_-]+)/ai-diagnose$"), _v2_incident_ai),
    ("POST", re.compile(r"^/api/v2/incidents/(?P<id>[A-Za-z0-9_-]+)/plans$"), _v2_incident_create_plan),
    ("POST", re.compile(r"^/api/v2/incidents/(?P<id>[A-Za-z0-9_-]+)/plans/from-ai$"), _v2_incident_plan_from_ai),
    ("GET", re.compile(r"^/api/v2/plans/(?P<id>[A-Za-z0-9_-]+)$"), _v2_plan_detail),
    ("PATCH", re.compile(r"^/api/v2/plans/(?P<id>[A-Za-z0-9_-]+)$"), _v2_plan_update),
    ("GET", re.compile(r"^/api/v2/plans/(?P<id>[A-Za-z0-9_-]+)/revisions$"), _v2_plan_detail),
    ("POST", re.compile(r"^/api/v2/plans/(?P<id>[A-Za-z0-9_-]+)/transition$"), _v2_plan_transition),
    ("POST", re.compile(r"^/api/v2/plans/(?P<id>[A-Za-z0-9_-]+)/dry-run$"), _v2_plan_dry_run),
    ("POST", re.compile(r"^/api/v2/plans/(?P<id>[A-Za-z0-9_-]+)/execute$"), _v2_plan_execute),
    ("GET", re.compile(r"^/api/v2/plans/(?P<id>[A-Za-z0-9_-]+)/runs$"), _v2_plan_runs),
    ("POST", re.compile(r"^/api/v2/plan-runs/(?P<id>[A-Za-z0-9_-]+)/cancel$"), _v2_plan_run_cancel),
    ("POST", re.compile(r"^/api/v2/plan-runs/(?P<id>[A-Za-z0-9_-]+)/reconcile$"), _v2_plan_run_reconcile),
    ("POST", re.compile(r"^/api/v2/plan-runs/(?P<id>[A-Za-z0-9_-]+)/confirm-manual$"), _v2_plan_run_confirm_manual),
    ("POST", re.compile(r"^/api/v2/plan-runs/(?P<id>[A-Za-z0-9_-]+)/retry$"), _v2_plan_run_retry),
    ("GET", re.compile(r"^/api/v2/ai/hub$"), _v2_ai_hub),
    ("POST", re.compile(r"^/api/v2/ai/sessions/(?P<id>[A-Za-z0-9_-]+)/feedback$"), _v2_ai_feedback),
    ("GET", re.compile(r"^/api/v2/monitors$"), _v2_monitors_list),
    ("GET", re.compile(r"^/api/v2/monitors/suggestions$"), _v2_monitors_suggest),
    ("POST", re.compile(r"^/api/v2/monitors/preview$"), _v2_monitors_preview),
    ("POST", re.compile(r"^/api/v2/monitors$"), _v2_monitors_save),
    ("POST", re.compile(r"^/api/v2/monitors/(?P<id>[A-Za-z0-9_-]+)/action$"), _v2_monitor_action),
    ("POST", re.compile(r"^/api/v2/monitors/(?P<id>[A-Za-z0-9_-]+)/run$"), _v2_monitor_run),
    ("POST", re.compile(r"^/api/v2/monitors/(?P<id>[A-Za-z0-9_-]+)/backfill$"), _v2_monitor_backfill),
    ("GET", re.compile(r"^/api/v2/demo/accounts$"), _v2_demo_accounts),
    ("POST", re.compile(r"^/api/v2/demo/access$"), _v2_demo_access),
    ("GET", re.compile(r"^/api/v2/governance$"), _v2_governance),
    ("POST", re.compile(r"^/api/v2/demo/reset$"), _v2_demo_reset),
    ("GET", re.compile(r"^/api/v2/deeplink/resolve$"), _v2_deeplink_resolve),
    ("POST", re.compile(r"^/api/v2/outbox/(?P<id>[A-Za-z0-9_-]+)/replay$"), _v2_outbox_replay),
    ("GET", re.compile(r"^/api/v2/provenance-summary$"), _v2_provenance_summary),
    ("GET", re.compile(r"^/api/v2/config/center$"), _v2_config_center_get),
    ("GET", re.compile(r"^/api/v2/openmetadata/sync-status$"), _v2_sync_status),
    ("POST", re.compile(r"^/api/v2/config/sections/(?P<section>[a-z_]+)$"), _v2_config_section_update),
    ("POST", re.compile(r"^/api/v2/config/history/(?P<id>[0-9]+)/rollback$"), _v2_config_history_rollback),
    ("POST", re.compile(r"^/api/v2/config/openmetadata/preflight$"), _om_check("preflight")),
    ("POST", re.compile(r"^/api/v2/config/openmetadata/preview$"), _om_check("preview")),
    ("POST", re.compile(r"^/api/v2/config/openmetadata/test$"), _v2_om_test),
    ("POST", re.compile(r"^/api/v2/openmetadata/sync$"), _v2_om_sync),
    ("POST", re.compile(r"^/api/v2/config/databases/probe$"), _v2_db_probe),
    ("POST", re.compile(r"^/api/v2/config/databases/(?P<id>[A-Za-z0-9_-]+)/probe$"), _v2_db_probe),
    ("POST", re.compile(r"^/api/v2/config/databases/(?P<id>[A-Za-z0-9_-]+)/state$"), _v2_db_state),
    ("POST", re.compile(r"^/api/v2/config/databases$"), _v2_db_upsert),
    ("POST", re.compile(r"^/api/v2/config/databases/(?P<id>[A-Za-z0-9_-]+)/test$"), _v2_db_test),
    ("POST", re.compile(r"^/api/v2/config/databases/(?P<id>[A-Za-z0-9_-]+)/discover$"), _v2_db_discover),
    ("GET", re.compile(r"^/api/v2/sources$"), _v2_sources_overview),
    ("GET", re.compile(r"^/api/v2/sources/om-catalog$"), _v2_sources_om_catalog),
    ("POST", re.compile(r"^/api/v2/sources/om-import/preview$"), _v2_sources_om_preview),
    ("POST", re.compile(r"^/api/v2/sources/om-import/commit$"), _v2_sources_om_commit),
    ("POST", re.compile(r"^/api/v2/sources/mappings/(?P<id>[A-Za-z0-9_-]+)/rollback$"), _v2_sources_mapping_rollback),
    ("GET", re.compile(r"^/api/v2/scheduler/status$"), _v2_scheduler_status),
    ("POST", re.compile(r"^/api/v2/scheduler/run$"), _v2_scheduler_run),
    ("POST", re.compile(r"^/api/v2/config/ai-gateway/test$"), _v2_ai_gateway_test),
    ("POST", re.compile(r"^/api/v2/config/notifications/test$"), _v2_notification_test),
    ("GET", re.compile(r"^/api/v2/config/om-alerts$"), _v2_om_alerts),
    ("POST", re.compile(r"^/api/v2/config/om-alerts$"), _v2_om_alert_create),
    ("GET", re.compile(r"^/api/v2/operations/status$"), _v2_ops_status),
    ("POST", re.compile(r"^/api/v2/operations/sla-check$"), _v2_ops_sla_check),
    ("POST", re.compile(r"^/api/v2/operations/digest$"), _v2_ops_digest),
    ("GET", re.compile(r"^/api/v2/setup-wizard$"), _v2_setup_wizard_get),
    ("POST", re.compile(r"^/api/v2/setup-wizard/step/(?P<step>\d+)$"), _v2_setup_wizard_step),
    ("POST", re.compile(r"^/api/v2/me/ai-endpoint-preview$"), _v2_host_preview),
    ("POST", re.compile(r"^/api/v2/me/ai-host-requests$"), _v2_host_request),
    ("POST", re.compile(r"^/api/v2/ai/host-requests/(?P<rid>[0-9a-f]{32})/decision$"), _v2_host_decision),
    ("GET", re.compile(r"^/api/v2/ai/providers$"), _v2_ai_providers_get),
    ("POST", re.compile(r"^/api/v2/ai/providers$"), _v2_ai_provider_save),
    ("PATCH", re.compile(r"^/api/v2/ai/providers/(?P<pid>[A-Za-z0-9_-]+)$"), _v2_ai_provider_save),
    ("DELETE", re.compile(r"^/api/v2/ai/providers/(?P<pid>[A-Za-z0-9_-]+)$"), _v2_ai_provider_delete),
    ("POST", re.compile(r"^/api/v2/ai/provider-policies/(?P<pid>[A-Za-z0-9_-]+)$"), _v2_ai_provider_policy_update),
    ("GET", re.compile(r"^/api/v2/me/ai-connections$"), _v2_my_ai_conns_list),
    ("POST", re.compile(r"^/api/v2/me/ai-connections$"), _v2_my_ai_conns_create),
    ("PATCH", re.compile(r"^/api/v2/me/ai-connections/(?P<id>[A-Za-z0-9_-]+)$"), _v2_my_ai_conns_update),
    ("POST", re.compile(r"^/api/v2/me/ai-connections/(?P<id>[A-Za-z0-9_-]+)$"), _v2_my_ai_conns_update),
    ("DELETE", re.compile(r"^/api/v2/me/ai-connections/(?P<id>[A-Za-z0-9_-]+)$"), _v2_my_ai_conns_delete),
    ("POST", re.compile(r"^/api/v2/me/ai-connections/(?P<id>[A-Za-z0-9_-]+)/test$"), _v2_my_ai_conns_test),
    ("GET", re.compile(r"^/api/v2/incidents/(?P<id>[A-Za-z0-9_-]+)/system-evidence$"), _v2_incident_system_evidence),
    ("GET", re.compile(r"^/api/v2/incidents/(?P<id>[A-Za-z0-9_-]+)/ai-conversations$"), _v2_incident_ai_convs_list),
    ("POST", re.compile(r"^/api/v2/incidents/(?P<id>[A-Za-z0-9_-]+)/ai-conversations$"), _v2_incident_ai_convs_create),
    ("DELETE", re.compile(r"^/api/v2/ai-conversations/(?P<id>[A-Za-z0-9_-]+)$"), _v2_ai_conv_clear),
    ("POST", re.compile(r"^/api/v2/ai-conversations/(?P<id>[A-Za-z0-9_-]+)/clear$"), _v2_ai_conv_clear),
    ("POST", re.compile(r"^/api/v2/incidents/(?P<id>[A-Za-z0-9_-]+)/ai-chat$"), _v2_incident_ai_chat),
    ("GET", re.compile(r"^/api/v2/incidents/(?P<id>[A-Za-z0-9_-]+)/ai-write-requests$"), _v2_ai_write_requests),
    ("POST", re.compile(r"^/api/v2/ai/write-requests/(?P<id>[A-Za-z0-9_-]+)/decision$"), _v2_ai_write_decide),
)


def create_server(host="127.0.0.1", port=0, service=None, *, ui_mode=None, spm05_service=None):
    # Bảo toàn 100% tương thích ngược cho các test SP-05B/SP-05C gọi create_server(service=OfflineWorkspaceService())
    mode = ui_mode or ("legacy" if (service is not None and spm05_service is None) else "spm05")
    legacy_svc = service
    v2_svc = spm05_service
    if mode == "legacy" and legacy_svc is None:
        legacy_svc = om_e2e_service.OfflineWorkspaceService()
    if mode == "spm05" and v2_svc is None:
        v2_svc = om_spm05_service.SPM05OperatorService()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_bytes(self, code, content_type, data, cache_control=None):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            if cache_control:
                self.send_header("Cache-Control", cache_control)
            self.end_headers()
            self.wfile.write(data)

        def _send_json(self, code, payload):
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(code, "application/json; charset=utf-8", raw)

        def _serve_static(self, base_dir, rel_name):
            # Chống path traversal
            if ".." in rel_name or "/" in rel_name or "\\" in rel_name:
                self._send_json(400, {"error": "Đường dẫn tệp tĩnh không hợp lệ"})
                return
            target = (base_dir / rel_name).resolve()
            if not target.exists() or target.parent != base_dir.resolve():
                self._send_json(404, {"error": f"Không tìm thấy tệp tĩnh {rel_name}"})
                return
            suffix = target.suffix.lower()
            ctype = MIME_TYPES.get(suffix, "application/octet-stream")
            cc = "no-store" if suffix in (".html", ".js", ".css") else None
            self._send_bytes(200, ctype, target.read_bytes(), cache_control=cc)

        def _dispatch(self, method):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)

            if method == "GET":
                if path in ("/health", "/healthz"):
                    if v2_svc is not None and hasattr(v2_svc, "check_health"):
                        h = v2_svc.check_health()
                        self._send_json(200 if h.get("status") == "ok" else 503, h)
                    else:
                        self._send_json(200, {"status": "ok", "mode": mode, "offline_only": True})
                    return
                if path == "/readyz":
                    if v2_svc is not None and hasattr(v2_svc, "check_readiness"):
                        rdy = v2_svc.check_readiness()
                        self._send_json(200 if rdy.get("ready") else 503, rdy)
                    else:
                        self._send_json(200, {"ready": True, "status": "ready"})
                    return
                if path == "/metrics":
                    if v2_svc is not None and hasattr(v2_svc, "get_metrics"):
                        mdata = v2_svc.get_metrics()
                        if (query.get("format") or [""])[0] == "prometheus":
                            lines = [f"dq_ew_{k} {v}" for k, v in mdata.items()]
                            self._send_bytes(200, "text/plain; version=0.0.4; charset=utf-8", ("\n".join(lines) + "\n").encode("utf-8"))
                        else:
                            self._send_json(200, mdata)
                    else:
                        self._send_json(200, {})
                    return
                if path in ("/", "/index.html"):
                    html_file = SPM05_HTML_PATH if mode == "spm05" else UI_HTML_PATH
                    if not html_file.exists():
                        self._send_json(404, {"error": f"Không tìm thấy {html_file.name}"})
                        return
                    self._send_bytes(200, "text/html; charset=utf-8", html_file.read_bytes())
                    return
                if path == "/legacy":
                    self._send_bytes(200, "text/html; charset=utf-8", UI_HTML_PATH.read_bytes())
                    return
                if path == "/showcase":
                    self._serve_static(SPM05_STATIC_DIR, "showcase.html")
                    return
                if path.startswith("/static/spm05/"):
                    self._serve_static(SPM05_STATIC_DIR, path[len("/static/spm05/"):])
                    return
                if path.startswith("/static/fonts/"):
                    self._serve_static(FONTS_STATIC_DIR, path[len("/static/fonts/"):])
                    return

            body = {}
            if method in ("POST", "PATCH", "PUT"):
                length = int(self.headers.get("Content-Length") or "0")
                if length > 0:
                    try:
                        body = json.loads(self.rfile.read(length).decode("utf-8"))
                    except ValueError:
                        self._send_json(400, {"error": "Payload JSON không hợp lệ"})
                        return

            # SP-12A: SSE Streaming endpoint cho Trợ lý AI điều tra (POST /api/v2/incidents/<id>/ai-chat/stream)
            if method == "POST" and v2_svc is not None:
                m_stream = re.match(r"^/api/v2/incidents/(?P<id>[A-Za-z0-9_-]+)/ai-chat/stream$", path)
                if m_stream:
                    self._handle_ai_chat_stream(v2_svc, m_stream.group("id"), body, query)
                    return

            if path.startswith("/api/v2/"):
                svc_target = v2_svc
                if svc_target is None:
                    self._send_json(503, {"error": "Dịch vụ SP-M05 chưa được khởi tạo"})
                    return
                for r_method, pattern, handler_fn in ROUTES_V2:
                    if r_method == method:
                        m = pattern.match(path)
                        if m:
                            try:
                                code, payload = handler_fn(svc_target, m, body, self.headers, query)
                                self._send_json(code, payload)
                            except (ValueError, KeyError) as exc:
                                self._send_json(400, {"error": str(exc)})
                            except Exception as exc:
                                logger.exception("Lỗi route v2 %s %s", method, path)
                                self._send_json(500, {"error": f"Lỗi hệ thống nội bộ: {exc}"})
                            return

            if path.startswith("/api/v1/"):
                svc_target = legacy_svc
                if svc_target is None:
                    self._send_json(404, {"error": "API v1 chỉ bật ở chế độ legacy"})
                    return
                for r_method, pattern, handler_fn in ROUTES:
                    if r_method == method:
                        m = pattern.match(path)
                        if m:
                            try:
                                code, payload = handler_fn(svc_target, m, body, self.headers, query)
                                self._send_json(code, payload)
                            except (ValueError, KeyError) as exc:
                                self._send_json(400, {"error": str(exc)})
                            except Exception as exc:
                                logger.exception("Lỗi route v1 %s %s", method, path)
                                self._send_json(500, {"error": f"Lỗi hệ thống nội bộ: {exc}"})
                            return

            self._send_json(404, {"error": f"Không tìm thấy đường dẫn {method} {path}"})

        def _handle_ai_chat_stream(self, svc_target, incident_id, body, query):
            sid = _extract_session_id(self.headers, query)
            cancelled = {"flag": False}
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            try:
                for ev in svc_target.stream_incident_ai_chat(
                    sid,
                    incident_id,
                    prompt_text=str(body.get("prompt_text") or body.get("message") or ""),
                    connection_id=body.get("connection_id"),
                    model_id=body.get("model_id"),
                    conversation_id=body.get("conversation_id"),
                    agent_id=body.get("agent_id"),
                    cancel_check=lambda: cancelled["flag"],
                ):
                    ev_name = str(ev.get("event") or "message")
                    frame = f"event: {ev_name}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n".encode("utf-8")
                    self.wfile.write(frame)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                cancelled["flag"] = True

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def do_PATCH(self):
            self._dispatch("PATCH")

        def do_DELETE(self):
            self._dispatch("DELETE")

    httpd = ThreadingHTTPServer((host, int(port)), Handler)
    httpd.workspace_service = legacy_svc
    httpd.spm05_service = v2_svc
    return httpd


def build_production_om_catalog(om_base_url=None, *, sync_on_startup=True):
    """SP-07 (Agent 1): Khởi tạo & nối OpenMetadataRestIamCatalog + StdlibOIDCVerifier tại startup."""
    eff_url = (om_base_url or os.environ.get("OM_BASE_URL", "")).strip()
    if not eff_url:
        return None
    tok = (os.environ.get("OM_BOT_TOKEN") or os.environ.get("OM_JWT_TOKEN") or "").strip()
    from sp19_om_pilot import root_url
    ad = openmetadata_adapter.OpenMetadataAdapter(base_url=root_url(eff_url), jwt_token=tok)
    verifier = om_rest_iam_catalog.StdlibOIDCVerifier()
    cat = om_rest_iam_catalog.OpenMetadataRestIamCatalog(ad, oidc_verifier=verifier, production_mode=True)
    if sync_on_startup:
        try:
            cat.sync_all(include_lineage=True)
        except Exception as exc:
            logger.warning("Đồng bộ OpenMetadata lúc khởi động chưa thành công (sẽ thử lại ở runtime): %s", exc)
    return cat


def build_arg_parser():
    """SP-12 (F-92): Parser chuẩn với allow_abbrev=False để bắt mọi cờ viết tắt sai như --production."""
    parser = argparse.ArgumentParser(
        description="OpenMetadata-First Operator Workspace Server (SP-M05 / SP-07 / SP-12)",
        allow_abbrev=False,
    )
    parser.add_argument("--mode", choices=("spm05", "legacy"), default="spm05")
    parser.add_argument("--host", default=os.environ.get("EW_BIND_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("EW_WEB_PORT", "8766")))
    parser.add_argument("--db-dir", default=None)
    parser.add_argument("--production-mode", action="store_true")
    parser.add_argument("--allow-local-sqlite", action="store_true", help="Chỉ dùng cho kiểm thử cục bộ; mặc định production bắt buộc DQ_PG_DSN")
    parser.add_argument("--enable-scheduler", action="store_true")
    parser.add_argument("--om-base-url", default=None)
    parser.add_argument("--om-version", default="1.5.0")
    parser.add_argument("--ew-base-url", default=None)
    return parser


def main(argv=None):
    sp06_ops_worker.configure_json_logging("om_workspace_server")
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    legacy_svc = None
    v2_svc = None
    if args.mode == "spm05":
        import sp07_worker_cli as worker_cli

        cfg = worker_cli.resolve_shared_runtime_config(
            production_mode_flag=args.production_mode,
            allow_local_sqlite=args.allow_local_sqlite,
            db_dir=args.db_dir,
        )
        errs = worker_cli.validate_runtime_config_fail_closed(cfg)
        if errs:
            raise RuntimeError(" ; ".join(errs))

        if cfg["production_mode"] and not cfg["allow_local_sqlite"]:
            db_path = ""
        elif args.db_dir:
            ddir = Path(args.db_dir)
            ddir.mkdir(parents=True, exist_ok=True)
            db_path = str(ddir / ("ew_prod_local.db" if cfg["production_mode"] else "spm05_demo.db"))
        else:
            db_path = ":memory:"

        rest_cat = build_production_om_catalog(args.om_base_url, sync_on_startup=True) if cfg["production_mode"] else None
        v2_svc = om_spm05_service.SPM05OperatorService(
            db_path=db_path,
            production_mode=cfg["production_mode"],
            pg_dsn=cfg["pg_dsn"] or None,
            om_base_url=args.om_base_url,
            om_version=args.om_version,
            ew_base_url=args.ew_base_url or f"http://{args.host}:{args.port}",
            rest_iam_catalog=rest_cat,
            allow_local_sqlite_in_prod=cfg["allow_local_sqlite"],
        )
        if rest_cat is not None and rest_cat.last_synced_at is not None:
            v2_svc._refresh_fixture_from_rest_catalog()
        v2_svc.start_om_refresh()
        if args.enable_scheduler:
            v2_svc.scheduler.start_background()
    else:
        legacy_svc = om_e2e_service.OfflineWorkspaceService(db_dir=args.db_dir)

    try:
        httpd = create_server(host=args.host, port=args.port, service=legacy_svc, ui_mode=args.mode, spm05_service=v2_svc)
    except OSError as exc:
        print(f"[LỖI] Không thể mở cổng {args.port} ({exc}). Hãy thử cổng khác bằng --port 8767.", flush=True)
        if v2_svc:
            v2_svc.close()
        if legacy_svc:
            legacy_svc.close()
        raise SystemExit(1)

    actual_port = httpd.server_address[1]
    print(f"SP-M05 OpenMetadata-First Operator Workspace ({args.mode}) running at http://{args.host}:{actual_port}/", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        if v2_svc:
            v2_svc.close()
        if legacy_svc:
            legacy_svc.close()


if __name__ == "__main__":
    main()
