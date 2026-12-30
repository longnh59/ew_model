"""SP-19. Read-only checks on a server-approved catalog, independent of active IAM."""
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from openmetadata_adapter import api_path, NoRedirect
from sp11_om_preflight import check_om_version_compatibility, run_om_preflight

TOKEN_NAMES = ("OM_BOT_TOKEN", "OM_JWT_TOKEN")
LOCAL = {"localhost", "127.0.0.1", "::1"}


def root_url(value, *, production=False, catalog=True):
    url = str(value or "").strip().rstrip("/")
    if not url:
        return ""
    parts = urllib.parse.urlsplit(url)
    if (not parts.hostname or parts.username is not None or parts.password is not None
            or parts.port == 0 or parts.query or parts.fragment or "\\" in url
            or any(c.isspace() for c in url)
            or (parts.scheme != "https" and not (
                not production and parts.scheme == "http" and parts.hostname in LOCAL))):
        raise ValueError("Cần URL HTTPS không chứa tài khoản, tham số hoặc fragment. HTTP chỉ dùng cho loopback lab.")
    return url.removesuffix("/api/v1") if catalog else url


def validate_options(payload):
    ref = str(payload.get("token_env") or "OM_BOT_TOKEN").strip().removeprefix("env:")
    if ref not in TOKEN_NAMES:
        raise ValueError("Chỉ nhận env:OM_BOT_TOKEN hoặc env:OM_JWT_TOKEN.")
    schema = str(payload.get("pilot_schema") or "").strip()
    if schema and not re.fullmatch(r"[\w-]+(?:\.[\w-]+){2}", schema):
        raise ValueError("Nhập schema dạng service.database.schema.")
    provider = payload.get("auth_provider") or "oidc"
    if provider not in ("jwt_bot", "oidc", "saml_oidc_proxy") or payload.get("api_version", "v1") != "v1":
        raise ValueError("Kiểu xác thực hoặc phiên bản API không được hỗ trợ.")
    if payload.get("oidc_secret_env", "DQ_OIDC_HS256_SECRET") != "DQ_OIDC_HS256_SECRET":
        raise ValueError("Chỉ nhận tên biến DQ_OIDC_HS256_SECRET.")
    rotation = payload.get("credential_rotation_max_days")
    if rotation is not None and (type(rotation) is not int or not 1 <= rotation <= 3650):
        raise ValueError("Chu kỳ xoay khóa phải từ 1 đến 3650 ngày hoặc bỏ trống.")
    return dict(base_url=root_url(payload.get("base_url")), public_url=root_url(payload.get("public_url")), token_env=ref, api_version="v1",
                pilot_schema=schema, auth_provider=provider,
                oidc_issuer=root_url(payload.get("oidc_issuer"), catalog=False),
                oidc_jwks_uri=root_url(payload.get("oidc_jwks_uri"), catalog=False),
                credential_rotation_max_days=rotation)


def resolve_approved_om_client_config(cfg, trusted_root, production):
    """SP-21.1 (F-108): Giải quyết cấu hình & token bot OM theo đúng hợp đồng SP-19 đã phê duyệt.

    Không chấp nhận tên biến bí mật ngoài TOKEN_NAMES (OM_BOT_TOKEN, OM_JWT_TOKEN).
    Khóa nội bộ 'token' chỉ dùng trong tiến trình gọi REST, TUYỆT ĐỐI không serialize/log.
    """
    def fail(code, message, http_status=400):
        return dict(ok=False, verification_status=code, error=message, http_status=http_status,
                    base_url="", token_env="", token="")

    try:
        opts = validate_options(cfg or {})
        root = root_url(opts["base_url"], production=production)
        pinned = root_url(trusted_root, production=production)
    except (TypeError, ValueError):
        return fail("INVALID_CONFIG", "Cần kiểm tra lại URL và tham chiếu thông tin xác thực (chỉ nhận OM_BOT_TOKEN hoặc OM_JWT_TOKEN).", 400)
    if not root:
        return fail("UNCONFIGURED", "Chưa cấu hình địa chỉ OpenMetadata.", 412)
    if not pinned or pinned != root:
        return fail("UNAPPROVED_SERVER", "Địa chỉ OpenMetadata chưa khớp máy chủ OM_BASE_URL được phê duyệt.", 403)
    ref = opts["token_env"]
    token = os.getenv(ref, "").strip()
    if not token:
        return fail("NO_CREDENTIAL", f"Máy chủ chưa nạp biến môi trường được duyệt ({ref}) cho bot.", 412)
    return dict(ok=True, verification_status="OK", http_status=200, error="",
                base_url=root, token_env=ref, token=token, auth_provider=opts["auth_provider"],
                pilot_schema=opts["pilot_schema"])


def inspect_catalog(cfg, mode, trusted_root, production):
    """Only saved settings. Never change role maps, active cursor, or source mappings."""
    def fail(code, message):
        return dict(ok=False, verification_status=code, error=message, mode=mode)

    try:
        opts = validate_options(cfg)
        root = root_url(opts["base_url"], production=production)
        pinned = root_url(trusted_root, production=production)
    except (TypeError, ValueError):
        return fail("INVALID_CONFIG", "Cần kiểm tra lại URL và tham chiếu thông tin xác thực.")
    if not root:
        return fail("UNCONFIGURED", "Chưa cấu hình địa chỉ OpenMetadata.")
    ref = opts["token_env"]
    if mode == "preflight":
        result = run_om_preflight({
            **{k: v for k, v in opts.items() if v is not None}, "om_base_url": root, "expected_om_version": cfg.get("om_version"),
            "oidc_audience": cfg.get("oidc_audience"), "bot_token_ref": "env:" + ref,
        }, dry_run=True)
        validation = result["config_validation"]
        errors = list(validation["errors"])
        warnings = list(validation["warnings"])
        if result.get("version_compatibility", {}).get("status") == "SUPPORTED_WITH_WARNINGS":
            warnings.append("Phiên bản dự kiến cần kiểm chứng hợp đồng REST.")
        if not result["ok"] and not errors:
            errors.append("Phiên bản dự kiến chưa được hỗ trợ.")
        if pinned != root:
            errors.append("Địa chỉ chưa khớp máy chủ OM_BASE_URL được phép.")
        if not os.getenv(ref, "").strip():
            errors.append("Máy chủ chưa nạp thông tin xác thực cho bot.")
        if not opts["pilot_schema"]:
            warnings.append("Cần chọn schema trước khi đồng bộ thử.")
        if opts["credential_rotation_max_days"] is None:
            warnings.append("Chưa chốt chu kỳ xoay khóa.")
        return dict(ok=not errors, mode=mode, network_calls_made=0, errors=errors, warnings=warnings,
                    verification_status="DRY_RUN_READY" if not errors else "BLOCKED_CONFIG")
    if mode not in ("version", "preview"):
        return fail("INVALID_MODE", "Thao tác không hợp lệ.")
    if not pinned or pinned != root:
        return fail("UNAPPROVED_SERVER", "Địa chỉ phải khớp OM_BASE_URL của máy chủ EW.")
    token = os.getenv(ref, "").strip()
    if not token:
        return fail("NO_CREDENTIAL", "Máy chủ chưa nạp thông tin xác thực cho bot.")
    schema = opts["pilot_schema"]
    if mode == "preview" and not schema:
        return fail("MISSING_SCOPE", "Khai báo schema pilot trước khi đồng bộ thử.")

    opener = urllib.request.build_opener(NoRedirect())
    deadline = time.monotonic() + 25
    def get(key, **params):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        path = root + "/api/v1" + api_path(key)
        if params:
            path += "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(path, headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
        with opener.open(req, timeout=min(remaining, 5)) as response:
            raw = response.read(2_097_153)
        if len(raw) > 2_097_152:
            raise ValueError
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError
        return result

    try:
        version = check_om_version_compatibility(get("system_version").get("version"))
        if not version["compatible"]:
            return fail("UNSUPPORTED", "Không xác định được phiên bản OM tương thích.")
        out = dict(ok=True, mode=mode, om_version=version["version"], compatibility=version["status"],
                   verification_status="CONNECTED")
        if mode == "version":
            return out
        counts = {}
        # Check access to each collection without persisting identities or granting rights.
        for key in ("users", "teams", "roles", "domains", "database_services"):
            page = get(key + "_list", limit=1)
            if not isinstance(page.get("data"), list):
                raise ValueError
            total = (page.get("paging") or {}).get("total")
            counts[key] = total if type(total) is int and total >= 0 else None
        seen, cursors = set(), set()
        params = dict(databaseSchema=schema, fields="owners,columns" if (version.get("major", 1), version.get("minor", 0)) >= (1, 4) else "owner,columns", limit=50)
        columns = unowned = 0
        for _ in range(20):
            page = get("tables_list", **params)
            rows = page.get("data")
            if not isinstance(rows, list) or len(rows) > 50:
                raise ValueError
            for table in rows:
                fqn = table.get("fullyQualifiedName")
                if not isinstance(fqn, str) or fqn.rpartition(".")[0] != schema:
                    return fail("SCOPE_MISMATCH", "OpenMetadata trả bảng ngoài schema pilot.")
                if fqn in seen:
                    raise ValueError
                seen.add(fqn)
                if not isinstance(table.get("columns"), list):
                    raise ValueError
                columns += len(table["columns"])
                unowned += int(not (table.get("owners") or table.get("owner")))
            paging = page.get("paging") or {}
            cursor = paging.get("after")
            if not cursor:
                if paging.get("total") is not None and paging["total"] != len(seen):
                    raise ValueError
                break
            if not rows or not isinstance(cursor, str) or cursor in cursors:
                raise ValueError
            cursors.add(cursor)
            params["after"] = cursor
        else:
            return fail("LIMIT", "Vượt 20 trang. Hãy thu hẹp phạm vi thử.")
        if not seen:
            return fail("EMPTY_SCOPE", "Không có bảng đọc được trong schema pilot.")
        return {**out, "verification_status": "PREVIEW_ONLY", "counts": counts, "tables": len(seen),
                "columns": columns, "missing_owner": unowned, "schema": schema}
    except urllib.error.HTTPError as exc:
        exc.close()
        return fail("HTTP_ERROR", f"OpenMetadata trả HTTP {exc.code}. Kiểm tra quyền đọc và đường dẫn API.")
    except (OSError, ValueError, TypeError, AttributeError, KeyError, http.client.HTTPException):
        return fail("INCOMPLETE", "Hết thời gian hoặc phản hồi không đầy đủ. Không áp dụng dữ liệu.")
