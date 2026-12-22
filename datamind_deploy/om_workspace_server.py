"""SP-05B & SP-05C (Offline): HTTP API & Máy chủ giao diện Operator Workspace động (không kết nối OM thật).

Tuân thủ AGENTS.md:
- R-14: Không dùng header X-DQ-Actor; xác thực qua session_id ánh xạ phía server (Authorization: Bearer <session_id>).
- R-15: Dùng bảng route khai báo (ROUTES), không nối dài if/elif.
- R-16: Lỗi đầu vào/chính sách trả 400, thiếu phiên 401, thiếu quyền 403, không thấy 404, 422 thiếu kết quả, 503 mất nguồn, 500 có log.
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import re
from pathlib import Path
import urllib.parse

import om_e2e_service

logger = logging.getLogger("om_workspace_server")
HERE = Path(__file__).resolve().parent
UI_HTML_PATH = HERE / "om_workspace_ui.html"


def _extract_session_id(headers, query):
    auth = headers.get("Authorization") or ""
    if auth.startswith("Bearer "):
        return auth[len("Bearer "):].strip()
    return (query.get("session_id") or [""])[0].strip()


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
    """Endpoint cấu hình trạng thái nguồn giả lập (chỉ phục vụ demo offline tách biệt khỏi đo lại - F-20)."""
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


# R-15: Bảng route khai báo tập trung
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


def create_server(host="127.0.0.1", port=0, service=None):
    svc = service or om_e2e_service.OfflineWorkspaceService()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_json(self, code, payload):
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_html(self, html_bytes):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html_bytes)))
            self.end_headers()
            self.wfile.write(html_bytes)

        def _dispatch(self, method):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)

            if method == "GET" and path in ("/", "/index.html"):
                if not UI_HTML_PATH.exists():
                    self._send_json(404, {"error": "Không tìm thấy file giao diện om_workspace_ui.html"})
                    return
                self._send_html(UI_HTML_PATH.read_bytes())
                return

            body = {}
            if method == "POST":
                length = int(self.headers.get("Content-Length") or "0")
                if length > 0:
                    try:
                        body = json.loads(self.rfile.read(length).decode("utf-8"))
                    except ValueError:
                        self._send_json(400, {"error": "Payload JSON không hợp lệ"})
                        return

            for r_method, pattern, handler_fn in ROUTES:
                if r_method == method:
                    m = pattern.match(path)
                    if m:
                        try:
                            code, payload = handler_fn(svc, m, body, self.headers, query)
                            self._send_json(code, payload)
                        except (ValueError, KeyError) as exc:
                            self._send_json(400, {"error": str(exc)})
                        except Exception as exc:
                            logger.exception("Lỗi xử lý route %s %s", method, path)
                            self._send_json(500, {"error": f"Lỗi hệ thống nội bộ: {exc}"})
                        return

            self._send_json(404, {"error": f"Không tìm thấy đường dẫn {method} {path}"})

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

    httpd = ThreadingHTTPServer((host, int(port)), Handler)
    httpd.workspace_service = svc
    return httpd


def main():
    parser = argparse.ArgumentParser(description="SP-05C Offline OM-First Operator Workspace Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8796)
    parser.add_argument("--db-dir", default=None)
    args = parser.parse_args()

    svc = om_e2e_service.OfflineWorkspaceService(db_dir=args.db_dir)
    httpd = create_server(host=args.host, port=args.port, service=svc)
    actual_port = httpd.server_address[1]
    print(f"SP-05C Offline Workspace running at http://{args.host}:{actual_port}/", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        svc.close()


if __name__ == "__main__":
    main()
