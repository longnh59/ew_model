"""DEV probes. No provider secrets, incident text or model output in the report."""
import argparse
import getpass
import json
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from sp11_om_preflight import run_om_preflight, _NoRedirect, LOOPBACK_HOSTS


def server_checks(payload, now):
    h = payload.get("health") or {}
    c = h.get("components") or {}
    stamp = c.get("om_last_synced_at")
    return {
        "ready": payload.get("ready") is True and h.get("status") == "ok",
        "production": h.get("mode") == "production_om" and h.get("offline_only") is False,
        "storage": c.get("storage_production_safe") is True and c.get("workspace_db") == "ok",
        "source_registered": c.get("synthetic_source_active") is False and (c.get("db_connections_count") or 0) > 0,
        "delivery_transport": c.get("fake_delivery_transport") is False and c.get("outbox_db") == "ok",
        "catalog_synced": c.get("om_rest_catalog_connected") is True and isinstance(stamp, (float, int)) and 0 < stamp <= now,
    }


def om_checks(report):
    counts = report.get("sync_counts", {})
    return {
        "external_probe": report.get("mode") == "EXTERNAL_PROBE" and report.get("ok") is True,
        "bot_present": report.get("credential_rotation", {}).get("env_present") is True,
        "catalog_samples": all(counts.get(k, 0) > 0 for k in ("users", "teams", "roles", "domains", "tables")),
        "lineage_response": isinstance(report.get("checks", {}).get("lineage_sync"), dict) and report["checks"]["lineage_sync"].get("ok") is True,
    }


def ew_request(url, session=None, body=None):
    headers = {"Accept": "application/json"}
    if session:
        headers["Authorization"] = "Bearer " + session
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, headers=headers, data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.build_opener(_NoRedirect()).open(req, timeout=90) as reply:
        return json.load(reply)


def https_base(url):
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or not p.hostname or p.hostname.lower() in LOOPBACK_HOSTS or p.username is not None or p.query or p.fragment:
        raise argparse.ArgumentTypeError("Cần URL HTTPS của máy chủ DEV, không kèm thông tin đăng nhập.")
    return url.rstrip("/")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ew", type=https_base, required=True)
    parser.add_argument("--om", type=https_base, required=True)
    parser.add_argument("--connection-id")
    parser.add_argument("--confirm-inference-cost", action="store_true")
    args = parser.parse_args()
    checks = {}
    try:
        checks["ew"] = server_checks(ew_request(args.ew + "/readyz"), time.time())
    except Exception as exc:
        checks["ew"] = {"error": type(exc).__name__}
    if os.environ.get("OM_BOT_TOKEN"):
        try:
            report = run_om_preflight({"om_base_url": args.om, "auth_provider": "jwt_bot",
                                       "bot_token_ref": "env:OM_BOT_TOKEN"}, dry_run=False, allow_external=True)
            checks["om"] = om_checks(report)
        except Exception as exc:
            checks["om"] = {"error": type(exc).__name__}
    else:
        checks["om"] = {"bot_present": False}
    checks["llm"] = {"inference": False}
    if args.confirm_inference_cost and args.connection_id and re.fullmatch(r"[A-Za-z0-9_-]+", args.connection_id):
        try:
            session = getpass.getpass("Phiên EW của tài khoản kiểm thử (không nhập API key): ").strip()
            if not session:
                raise ValueError("Missing session")
            path = args.ew + "/api/v2/me/ai-connections/" + args.connection_id + "/test"
            result = ew_request(path, session, {"level": "inference", "confirm_cost": True})
            checks["llm"] = {"inference": result.get("ok") is True and result.get("verification_status") == "INFERENCE_VERIFIED"
                            and result.get("connection", {}).get("connection_id") == args.connection_id
                            and result.get("nonce_echoed") is True}
        except Exception as exc:
            checks["llm"] = {"error": type(exc).__name__}
    passed = all(v is True for section in checks.values() for v in section.values())
    print(json.dumps({"at": datetime.now(timezone.utc).isoformat(), "checks": checks,
                      "status": "PROBES_PASS" if passed else "INCOMPLETE"}, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
