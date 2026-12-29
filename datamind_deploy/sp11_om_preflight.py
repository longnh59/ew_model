"""SP-11 Agent 4: Trình kiểm tra trước tích hợp OpenMetadata (Preflight, Version Compatibility, OIDC/JWKS, Sync Audit & Retry).

Nguyên tắc bắt buộc (AGENTS.md R-01, R-14, R-24, R-27 & SP-11):
- Chỉ dùng thư viện chuẩn Python 3.11+ (urllib, http.client, json, os, re, time, argparse).
- KHÔNG dựng OpenMetadata thật, KHÔNG kết nối máy chủ bên ngoài khi chưa được cấp phép rõ (`allow_external=False` mặc định!).
- Hỗ trợ đầy đủ:
  1. Dry-run hoàn toàn ngoại tuyến (`mode="dry_run"`).
  2. Loopback HTTP mock (`127.0.0.1` / `localhost`, `mode="loopback"` hoặc `mode="live"` khi cho phép).
  3. Kiểm tra tương thích phiên bản OpenMetadata (`1.3.x`..`1.6.x` -> SUPPORTED / SUPPORTED_WITH_WARNINGS / UNSUPPORTED).
  4. Cấu hình đầy đủ: OM Base URL, API version, Auth provider, OIDC issuer/audience/JWKS, Bot token reference (`env:...`, chặn token trần!),
     User/Team/Role mapping (`Q-26` cấu hình mở), Domain/Owner/Asset sync, Lineage sync, Incremental sync (`updatedAt`),
     Connection health, Credential rotation policy, Sync audit & retry (`503`/timeout backoff).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import om_rest_iam_catalog as rest_iam

TZ_VN = timezone(timedelta(hours=7))
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
RAW_SECRET_PATTERNS = (
    re.compile(r"^eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$"),  # JWT thô
    re.compile(r"^(?:sk|tok|pat|om_bot)_[A-Za-z0-9_-]{8,}$", re.IGNORECASE),
)

# Ma trận tương thích phiên bản OpenMetadata chính thức cho SP-11
OM_VERSION_COMPATIBILITY = {
    (1, 3): ("SUPPORTED_WITH_WARNINGS", "OpenMetadata 1.3.x: Hỗ trợ legacy owner đơn lẻ + phân trang v1; khuyến nghị nâng lên 1.5.x+ cho multi-owner owners[]."),
    (1, 4): ("SUPPORTED", "OpenMetadata 1.4.x: Hỗ trợ đầy đủ REST v1, domains, multi-owner owners[], lineage & incremental updatedAt."),
    (1, 5): ("SUPPORTED", "OpenMetadata 1.5.x: Phiên bản khuyến nghị — tương thích đầy đủ REST v1, OIDC, multi-owner, lineage & domains."),
    (1, 6): ("SUPPORTED", "OpenMetadata 1.6.x: Tương thích đầy đủ REST v1, kiểm tra thêm trường mới không phá vỡ hợp đồng."),
    (2, 0): ("SUPPORTED", "OpenMetadata 2.0.x: Tương thích REST v1, multi-owner owners[] và đa miền domains[] (bỏ trường số ít domain)."),
    (2, 1): ("SUPPORTED", "OpenMetadata 2.1.x: Tương thích REST v1, multi-owner owners[] và đa miền domains[] (bỏ trường số ít domain)."),
}


def check_om_version_compatibility(version_str: str) -> dict[str, Any]:
    """Kiểm tra khả năng tương thích phiên bản OpenMetadata (semver major.minor.patch)."""
    raw = str(version_str or "").strip()
    m = re.match(r"^v?(\d+)\.(\d+)(?:\.(\d+))?", raw)
    if not m:
        return {
            "version": raw,
            "status": "UNSUPPORTED",
            "compatible": False,
            "detail": f"Không đọc được chuỗi phiên bản OpenMetadata hợp lệ: '{raw}'",
        }
    major, minor = int(m.group(1)), int(m.group(2))
    patch = int(m.group(3) or 0)
    if (major, minor) in OM_VERSION_COMPATIBILITY:
        st, note = OM_VERSION_COMPATIBILITY[(major, minor)]
        return {
            "version": f"{major}.{minor}.{patch}",
            "major": major,
            "minor": minor,
            "patch": patch,
            "status": st,
            "compatible": True,
            "detail": note,
        }
    if (major == 1 and minor > 6) or (major == 2 and minor > 1):
        return {
            "version": f"{major}.{minor}.{patch}",
            "major": major,
            "minor": minor,
            "patch": patch,
            "status": "SUPPORTED_WITH_WARNINGS",
            "compatible": True,
            "detail": f"OpenMetadata {major}.{minor}.{patch} mới hơn ngưỡng kiểm thử 2.1.x — cần chạy lại hợp đồng REST trước khi kích hoạt.",
        }
    return {
        "version": f"{major}.{minor}.{patch}",
        "major": major,
        "minor": minor,
        "patch": patch,
        "status": "UNSUPPORTED",
        "compatible": False,
        "detail": f"OpenMetadata {major}.{minor}.{patch} nằm ngoài phạm vi hỗ trợ (yêu cầu >= 1.3.0).",
    }


def _looks_like_raw_secret(val: str) -> bool:
    s = str(val or "").strip()
    if not s:
        return False
    if s.startswith("env:"):
        return False
    return any(p.match(s) for p in RAW_SECRET_PATTERNS)


def validate_om_integration_config(cfg: dict[str, Any], *, allow_external: bool = False) -> dict[str, Any]:
    """Kiểm tra đầy đủ cấu hình OpenMetadata-first (chặn secret trần & chặn gọi mạng ngoài mặc định)."""
    errors: list[str] = []
    warnings: list[str] = []

    base_url = str(cfg.get("om_base_url") or "").strip().rstrip("/")
    api_ver = str(cfg.get("api_version") or "v1").strip().lstrip("/")
    auth_provider = str(cfg.get("auth_provider") or "oidc").strip().lower()
    oidc_issuer = str(cfg.get("oidc_issuer") or "").strip()
    oidc_audience = str(cfg.get("oidc_audience") or "").strip()
    oidc_jwks_uri = str(cfg.get("oidc_jwks_uri") or "").strip()
    bot_token_ref = str(cfg.get("bot_token_ref") or "env:OM_BOT_TOKEN").strip()
    rot_max_days = int(cfg.get("credential_rotation_max_days", 90))
    last_rotated = str(cfg.get("credential_last_rotated_at") or "").strip()
    role_mapping = cfg.get("role_mapping") or dict(rest_iam.OM_TO_EW_ROLE_MAP)

    parsed = urllib.parse.urlparse(base_url) if base_url else None
    is_loopback = bool(parsed and (parsed.hostname or "").lower() in LOOPBACK_HOSTS)
    if not base_url or not parsed or parsed.scheme not in ("http", "https") or not parsed.hostname:
        errors.append("om_base_url phải là URL http:// hoặc https:// hợp lệ.")
    elif not is_loopback and parsed.scheme != "https":
        warnings.append("Kết nối OpenMetadata ngoài loopback nên bắt buộc dùng HTTPS/TLS.")
    if not is_loopback and not allow_external and not cfg.get("dry_run", True):
        errors.append("Chặn kết nối ra máy chủ OpenMetadata ngoài loopback khi chưa bật allow_external=True.")

    if api_ver not in ("v1", "api/v1"):
        errors.append(f"api_version '{api_ver}' không được hỗ trợ (chỉ hỗ trợ v1).")

    if auth_provider not in ("oidc", "jwt_bot", "saml_oidc_proxy"):
        errors.append(f"auth_provider '{auth_provider}' không hợp lệ (hỗ trợ: oidc, jwt_bot, saml_oidc_proxy).")

    if auth_provider in ("oidc", "saml_oidc_proxy"):
        if not oidc_issuer:
            errors.append("Thiếu oidc_issuer khi auth_provider sử dụng OIDC.")
        if not oidc_audience:
            errors.append("Thiếu oidc_audience khi auth_provider sử dụng OIDC.")
        if not oidc_jwks_uri:
            warnings.append("Chưa cấu hình oidc_jwks_uri — cần cung cấp trước khi xác thực RS256/ES256 trên DEV.")

    # R-24: Cấm lưu bot token trần trong cấu hình — chỉ cho phép tham chiếu biến môi trường env:VAR_NAME!
    if _looks_like_raw_secret(bot_token_ref) or not bot_token_ref.startswith("env:"):
        errors.append("bot_token_ref phải ở dạng tham chiếu biến môi trường 'env:TEN_BIEN' (cấm lưu token trần — R-24).")
    else:
        env_name = bot_token_ref[4:].strip()
        if not re.match(r"^[A-Z][A-Z0-9_]{2,64}$", env_name):
            errors.append(f"Tên biến môi trường trong bot_token_ref không hợp lệ: '{env_name}'.")

    # Kiểm tra chính sách xoay vòng credential
    rotation_status = "UNCONFIGURED"
    if last_rotated:
        try:
            rot_dt = datetime.fromisoformat(last_rotated)
            if rot_dt.tzinfo is None:
                rot_dt = rot_dt.replace(tzinfo=TZ_VN)
            age_days = (datetime.now(TZ_VN) - rot_dt.astimezone(TZ_VN)).days
            if age_days > rot_max_days:
                warnings.append(f"Bot credential đã quá hạn xoay vòng ({age_days} ngày > {rot_max_days} ngày) — cần rotate token.")
                rotation_status = "ROTATION_OVERDUE"
            else:
                rotation_status = "OK"
        except ValueError:
            errors.append(f"credential_last_rotated_at không đúng định dạng ISO-8601: '{last_rotated}'.")
    else:
        warnings.append("Chưa khai báo credential_last_rotated_at — khuyến nghị theo dõi chu kỳ xoay vòng token.")

    if not isinstance(role_mapping, dict) or not role_mapping:
        errors.append("Thiếu role_mapping ánh xạ Role OpenMetadata -> EW (Q-26).")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "is_loopback": is_loopback,
        "normalized": {
            "om_base_url": base_url,
            "api_version": "v1" if api_ver in ("v1", "api/v1") else api_ver,
            "auth_provider": auth_provider,
            "oidc_issuer": oidc_issuer,
            "oidc_audience": oidc_audience,
            "oidc_jwks_uri": oidc_jwks_uri,
            "bot_token_ref": bot_token_ref,
            "credential_rotation_max_days": rot_max_days,
            "credential_rotation_status": rotation_status,
            "role_mapping_count": len(role_mapping) if isinstance(role_mapping, dict) else 0,
            "incremental_sync_enabled": bool(cfg.get("incremental_sync_enabled", True)),
            "sync_retry_max_attempts": max(1, int(cfg.get("sync_retry_max_attempts", 3))),
            "q26_status": "OPEN_CONFIGURABLE_NOT_HARDCODED",
        },
    }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _http_get_json_with_retry(
    url: str,
    *,
    headers: dict[str, str],
    timeout_s: float = 4.0,
    max_attempts: int = 3,
    backoff_s: float = 0.05,
) -> tuple[bool, int | None, Any, list[dict[str, Any]]]:
    """Gọi GET JSON với retry 503/timeout và trả về nhật ký kiểm toán đầy đủ từng lần thử."""
    attempts_log: list[dict[str, Any]] = []
    for att in range(1, max(1, max_attempts) + 1):
        t0 = time.monotonic()
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.build_opener(_NoRedirect()).open(req, timeout=timeout_s) as resp:
                raw = resp.read().decode("utf-8")
                data = json.loads(raw) if raw else {}
                ms = round((time.monotonic() - t0) * 1000, 2)
                attempts_log.append({"attempt": att, "url": url, "http_status": resp.status, "ok": True, "latency_ms": ms})
                return True, resp.status, data, attempts_log
        except urllib.error.HTTPError as exc:
            ms = round((time.monotonic() - t0) * 1000, 2)
            code = exc.code
            exc.close()
            attempts_log.append({"attempt": att, "url": url, "http_status": code, "ok": False, "latency_ms": ms, "error": f"HTTP {code}"})
            if code in (429, 500, 502, 503, 504) and att < max_attempts:
                time.sleep(backoff_s * att)
                continue
            return False, code, {"error": f"HTTP {code}"}, attempts_log
        except Exception as exc:
            ms = round((time.monotonic() - t0) * 1000, 2)
            attempts_log.append({"attempt": att, "url": url, "http_status": None, "ok": False, "latency_ms": ms, "error": str(exc)})
            if att < max_attempts:
                time.sleep(backoff_s * att)
                continue
            return False, None, {"error": str(exc)}, attempts_log
    return False, None, {"error": "exhausted"}, attempts_log


def run_om_preflight(
    cfg: dict[str, Any],
    *,
    dry_run: bool = True,
    allow_external: bool = False,
    timeout_s: float = 4.0,
) -> dict[str, Any]:
    """Chạy trình kiểm tra trước tích hợp OpenMetadata (hỗ trợ dry-run và loopback HTTP mock)."""
    started_at = datetime.now(TZ_VN).isoformat(timespec="seconds")
    val = validate_om_integration_config({**cfg, "dry_run": dry_run}, allow_external=allow_external)
    audit_events: list[dict[str, Any]] = [
        {"step": "config_validation", "ok": val["valid"], "errors": val["errors"], "warnings": val["warnings"], "at": started_at}
    ]

    if not val["valid"]:
        return {
            "ok": False,
            "mode": "DRY_RUN" if dry_run else "PROBE",
            "overall_status": "BLOCKED_CONFIG",
            "config_validation": val,
            "checks": {},
            "sync_audit": audit_events,
            "started_at": started_at,
        }

    norm = val["normalized"]
    base = norm["om_base_url"]
    api_prefix = f"{base}/api/{norm['api_version']}"

    if dry_run:
        # Chế độ dry-run tuyệt đối KHÔNG mở socket hay gửi HTTP ra ngoài!
        ver_check = check_om_version_compatibility(str(cfg.get("expected_om_version") or "1.5.0"))
        dom_field = "domains" if (ver_check.get("major", 1), ver_check.get("minor", 5)) >= (1, 6) else "domain"
        planned_endpoints = {
            "version_and_health": f"{api_prefix}/system/version",
            "oidc_jwks": norm["oidc_jwks_uri"] or "(chưa cấu hình)",
            "users_sync": f"{api_prefix}/users?limit=100",
            "teams_sync": f"{api_prefix}/teams?limit=100",
            "roles_sync": f"{api_prefix}/roles?limit=100",
            "domains_sync": f"{api_prefix}/domains?limit=100",
            "tables_sync": f"{api_prefix}/tables?fields=owners,{dom_field},columns&limit=100",
            "lineage_sync": f"{api_prefix}/lineage/table/name/<fqn>?upstreamDepth=3&downstreamDepth=3",
            "incremental_sync_probe": f"{api_prefix}/tables?fields=owners,{dom_field}&updatedAfter=<epoch_ms>",
        }
        audit_events.append({
            "step": "dry_run_plan",
            "ok": ver_check["compatible"],
            "network_calls_made": 0,
            "at": datetime.now(TZ_VN).isoformat(timespec="seconds"),
        })
        return {
            "ok": ver_check["compatible"],
            "mode": "DRY_RUN",
            "overall_status": "DRY_RUN_READY" if ver_check["compatible"] else "VERSION_UNSUPPORTED",
            "network_calls_made": 0,
            "config_validation": val,
            "version_compatibility": ver_check,
            "planned_endpoints": planned_endpoints,
            "credential_rotation": {
                "status": norm["credential_rotation_status"],
                "bot_token_ref": norm["bot_token_ref"],
                "env_present": bool(os.environ.get(norm["bot_token_ref"][4:])),
            },
            "checks": {
                "connection_health": "DRY_RUN_SKIPPED",
                "oidc_jwks": "DRY_RUN_SKIPPED",
                "user_team_role_sync": "DRY_RUN_SKIPPED",
                "domain_owner_asset_sync": "DRY_RUN_SKIPPED",
                "lineage_sync": "DRY_RUN_SKIPPED",
                "incremental_sync": "DRY_RUN_SKIPPED",
            },
            "sync_audit": audit_events,
            "started_at": started_at,
        }

    # Chế độ probe thực (loopback mock hoặc DEV khi allow_external=True)
    token_env = norm["bot_token_ref"][4:]
    token_val = os.environ.get(token_env, "") or str(cfg.get("_loopback_test_token") or "")
    headers = {"Accept": "application/json"}
    if token_val:
        headers["Authorization"] = f"Bearer {token_val}"
    max_att = norm["sync_retry_max_attempts"]

    checks: dict[str, Any] = {}
    all_ok = True

    # 1. Version & Connection Health
    ok_v, code_v, data_v, log_v = _http_get_json_with_retry(f"{api_prefix}/system/version", headers=headers, timeout_s=timeout_s, max_attempts=max_att)
    ver_str = (data_v.get("version") if isinstance(data_v, dict) else "") or ""
    ver_compat = check_om_version_compatibility(ver_str) if ok_v else {"compatible": False, "status": "UNREACHABLE", "detail": str(data_v)}
    checks["connection_health"] = {"ok": ok_v, "http_status": code_v, "version_compatibility": ver_compat, "attempts": len(log_v)}
    audit_events.append({"step": "connection_health", "ok": ok_v and ver_compat["compatible"], "attempts": log_v})
    if not (ok_v and ver_compat["compatible"]):
        all_ok = False

    # 2. OIDC JWKS check (nếu cấu hình & trong phạm vi loopback hoặc allow_external)
    if norm["oidc_jwks_uri"]:
        jwks_parsed = urllib.parse.urlparse(norm["oidc_jwks_uri"])
        if (jwks_parsed.hostname or "").lower() in LOOPBACK_HOSTS or allow_external:
            ok_j, code_j, data_j, log_j = _http_get_json_with_retry(norm["oidc_jwks_uri"], headers={"Accept": "application/json"}, timeout_s=timeout_s, max_attempts=max_att)
            keys_cnt = len(data_j.get("keys") or []) if isinstance(data_j, dict) else 0
            checks["oidc_jwks"] = {"ok": ok_j and keys_cnt > 0, "http_status": code_j, "keys_count": keys_cnt, "attempts": len(log_j)}
            audit_events.append({"step": "oidc_jwks", "ok": ok_j and keys_cnt > 0, "attempts": log_j})
            if not (ok_j and keys_cnt > 0):
                all_ok = False
        else:
            checks["oidc_jwks"] = {"ok": False, "status": "BLOCKED_EXTERNAL_JWKS", "detail": "Chặn gọi JWKS ngoài loopback khi allow_external=False"}
            all_ok = False
    else:
        checks["oidc_jwks"] = {"ok": True, "status": "NOT_CONFIGURED_WARN"}

    # 3. User, Team, Role, Domain, Asset sync
    dom_field = "domains" if (ver_compat.get("major", 1), ver_compat.get("minor", 5)) >= (1, 6) else "domain"
    endpoint_specs = [
        ("users", f"{api_prefix}/users?limit=50"),
        ("teams", f"{api_prefix}/teams?limit=50"),
        ("roles", f"{api_prefix}/roles?limit=50"),
        ("domains", f"{api_prefix}/domains?limit=50"),
        ("tables", f"{api_prefix}/tables?fields=owners,{dom_field},columns&limit=50"),
    ]
    first_table_fqn = None
    sync_counts: dict[str, int] = {}
    for key, url in endpoint_specs:
        ok_e, code_e, data_e, log_e = _http_get_json_with_retry(url, headers=headers, timeout_s=timeout_s, max_attempts=max_att)
        items = (data_e.get("data") if isinstance(data_e, dict) else None) or []
        if not isinstance(data_e, dict) or not isinstance(data_e.get("data"), list) or not all(isinstance(x, dict) for x in items):
            ok_e, items = False, []
        sync_counts[key] = len(items)
        checks[f"sync_{key}"] = {"ok": ok_e, "http_status": code_e, "count": len(items), "attempts": len(log_e)}
        audit_events.append({"step": f"sync_{key}", "ok": ok_e, "count": len(items), "attempts": log_e})
        if key == "tables" and items and isinstance(items[0], dict):
            first_table_fqn = items[0].get("fullyQualifiedName")
        if not ok_e:
            all_ok = False

    # 4. Lineage sync
    if first_table_fqn:
        lin_url = f"{api_prefix}/lineage/table/name/{urllib.parse.quote(first_table_fqn, safe='')}?upstreamDepth=2&downstreamDepth=2"
        ok_l, code_l, data_l, log_l = _http_get_json_with_retry(lin_url, headers=headers, timeout_s=timeout_s, max_attempts=max_att)
        ok_l = ok_l and isinstance(data_l, dict) and all(isinstance(data_l.get(k), list) for k in ("downstreamEdges", "upstreamEdges"))
        edges = data_l["downstreamEdges"] + data_l["upstreamEdges"] if ok_l else []
        checks["lineage_sync"] = {"ok": ok_l, "http_status": code_l, "sample_fqn": first_table_fqn, "edges_count": len(edges), "attempts": len(log_l)}
        audit_events.append({"step": "lineage_sync", "ok": ok_l, "edges_count": len(edges), "attempts": log_l})
        if not ok_l:
            all_ok = False
    else:
        checks["lineage_sync"] = {"ok": False, "detail": "Không có bảng nào để kiểm tra endpoint lineage"}
        all_ok = False

    # 5. Incremental sync probe
    if norm["incremental_sync_enabled"]:
        inc_url = f"{api_prefix}/tables?fields=owners,{dom_field}&updatedAfter=1700000000000&limit=20"
        ok_i, code_i, data_i, log_i = _http_get_json_with_retry(inc_url, headers=headers, timeout_s=timeout_s, max_attempts=max_att)
        inc_items = (data_i.get("data") if isinstance(data_i, dict) else None) or []
        if not isinstance(data_i, dict) or not isinstance(data_i.get("data"), list):
            ok_i, inc_items = False, []
        checks["incremental_sync"] = {"ok": ok_i, "http_status": code_i, "delta_count": len(inc_items), "attempts": len(log_i)}
        audit_events.append({"step": "incremental_sync", "ok": ok_i, "delta_count": len(inc_items), "attempts": log_i})
        if not ok_i:
            all_ok = False

    return {
        "ok": all_ok,
        "mode": "LOOPBACK_PROBE" if val["is_loopback"] else "EXTERNAL_PROBE",
        "overall_status": "PREFLIGHT_PASS" if all_ok else "PREFLIGHT_FAILED",
        "config_validation": val,
        "version_compatibility": ver_compat,
        "sync_counts": sync_counts,
        "credential_rotation": {
            "status": norm["credential_rotation_status"],
            "bot_token_ref": norm["bot_token_ref"],
            "env_present": bool(token_val),
        },
        "checks": checks,
        "sync_audit": audit_events,
        "started_at": started_at,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SP-11 OpenMetadata Preflight & Version Compatibility Checker")
    parser.add_argument("--om-base-url", default="http://127.0.0.1:8585", help="Base URL của OpenMetadata")
    parser.add_argument("--api-version", default="v1", help="Phiên bản API OpenMetadata (mặc định v1)")
    parser.add_argument("--auth-provider", default="oidc", choices=("oidc", "jwt_bot", "saml_oidc_proxy"))
    parser.add_argument("--oidc-issuer", default="https://idp.example.internal/realms/datamind")
    parser.add_argument("--oidc-audience", default="ew-dq-workspace")
    parser.add_argument("--oidc-jwks-uri", default="")
    parser.add_argument("--bot-token-ref", default="env:OM_BOT_TOKEN")
    parser.add_argument("--expected-version", default="1.5.0")
    parser.add_argument("--live-probe", action="store_true", help="Thực thi probe thật (mặc định là --dry-run an toàn)")
    parser.add_argument("--allow-external", action="store_true", help="Cho phép kết nối ngoài loopback (chỉ dùng khi được cấp phép)")
    args = parser.parse_args(argv)

    res = run_om_preflight(
        {
            "om_base_url": args.om_base_url,
            "api_version": args.api_version,
            "auth_provider": args.auth_provider,
            "oidc_issuer": args.oidc_issuer,
            "oidc_audience": args.oidc_audience,
            "oidc_jwks_uri": args.oidc_jwks_uri,
            "bot_token_ref": args.bot_token_ref,
            "expected_om_version": args.expected_version,
        },
        dry_run=not args.live_probe,
        allow_external=args.allow_external,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
