"""SP-06 (Vai trò 1): Adapter REST OpenMetadata cho IAM/Catalog & Xác thực OIDC/JWT bằng thư viện chuẩn.

Nguyên tắc bắt buộc (AGENTS.md R-01, R-14, R-24, R-27 & SP-06):
- Chỉ dùng thư viện chuẩn Python 3.11+ (base64, hmac, hashlib, json, time).
- Không dùng header X-DQ-Actor; mọi request xác thực Bearer token / OIDC JWT ánh xạ server-side.
- Ngoài chế độ demo (production_mode=True): tắt chuyển danh tính demo, KHÔNG fallback về fixture offline.
- Thiếu quyền, thiếu ánh xạ role/domain, user ngừng hoạt động hoặc token/user bị thu hồi -> TỪ CHỐI (401/403).
- Hỗ trợ phân trang đầy đủ (paging.after), multi-owner (owners[] + legacy owner), domain, bảng và lineage 2 chiều.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
import urllib.error
from typing import Any

import om_spm05_iam as spm05_iam
import openmetadata_adapter as om_adapter

log = logging.getLogger(__name__)
SYSTEM_SCHEMAS = frozenset({"information_schema", "pg_catalog", "pg_toast", "performance_schema", "mysql", "sys", "system"})


# Ánh xạ tên Role OpenMetadata -> vai trò EW (Q-26 vẫn chờ phê duyệt chính thức; không tự nâng quyền).
OM_TO_EW_ROLE_MAP: dict[str, str] = {
    "DataEngineer": "Data Engineer",
    "Data Engineer": "Data Engineer",
    "DataSteward": "Data Steward",
    "Data Steward": "Data Steward",
    "DataOwner": "Data Owner",
    "Data Owner": "Data Owner",
    "DataConsumer": "Manager",
    "Manager": "Manager",
    "DataPlatformOps": "Data Platform Ops",
    "Data Platform Ops": "Data Platform Ops",
    "Admin": "Administrator",
    "Administrator": "Administrator",
}

# Bảo lưu tương thích ngược cho ánh xạ vai trò tạm thời (Q-26 vẫn OPEN_UNDECIDED; không dùng thứ bậc để cắt bỏ vai trò khác).
def _dedupe_str_list(items: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for x in items:
        s = str(x or "").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


TABLE_FIELDS = "owners,tags,columns,extension,tableConstraints,database,service"


def _extract_domains(entity: dict[str, Any]) -> list[str]:
    doms: list[str] = []
    dom_ref = entity.get("domain")
    if isinstance(dom_ref, dict) and dom_ref.get("name"):
        doms.append(str(dom_ref["name"]).strip().lower())
    elif isinstance(dom_ref, str) and dom_ref.strip():
        doms.append(dom_ref.strip().lower())
    for dref in entity.get("domains") or []:
        if isinstance(dref, dict) and dref.get("name"):
            doms.append(str(dref["name"]).strip().lower())
        elif isinstance(dref, str) and dref.strip():
            doms.append(dref.strip().lower())
    return _dedupe_str_list(doms)


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    if not isinstance(segment, str) or not segment:
        raise ValueError("Đoạn base64url rỗng")
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def issue_hs256_jwt(payload: dict[str, Any], secret: str, *, headers: dict[str, Any] | None = None) -> str:
    """Tạo JWT HS256 chuẩn RFC 7519 bằng thư viện chuẩn (phục vụ kiểm thử OIDC cục bộ)."""
    if not secret:
        raise ValueError("Thiếu khóa ký HS256")
    hdr = {"alg": "HS256", "typ": "JWT", **(headers or {})}
    h_seg = _b64url_encode(json.dumps(hdr, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    p_seg = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signing_input = f"{h_seg}.{p_seg}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_seg}.{p_seg}.{_b64url_encode(sig)}"


class StdlibOIDCVerifier:
    """Kiểm tra OIDC/JWT bằng thư viện chuẩn Python (chặn alg=none, kiểm tra chữ ký, exp/nbf/iss/aud, thu hồi jti).

    # ponytail: Chỉ kiểm chứng chữ ký đối xứng HS256 bằng stdlib (R-01); chữ ký bất đối xứng RS256/ES256
    # với JWKS trên DEV thực cần reverse proxy OIDC (Envoy/OAuth2-Proxy) hoặc gói PyJWT+cryptography ở tầng deploy.
    """

    def __init__(
        self,
        *,
        shared_secret: str | None = None,
        secret_env: str = "DQ_OIDC_HS256_SECRET",
        issuer: str | None = None,
        audience: str | None = None,
        allowed_algs: tuple[str, ...] = ("HS256",),
        clock_skew_s: int = 30,
        now_fn=None,
    ) -> None:
        self._shared_secret = shared_secret
        self.secret_env = secret_env
        self.issuer = issuer if issuer is not None else os.environ.get("DQ_OIDC_ISSUER", "").strip()
        self.audience = audience if audience is not None else os.environ.get("DQ_OIDC_AUDIENCE", "").strip()
        self.allowed_algs = tuple(allowed_algs)
        self.clock_skew_s = max(0, int(clock_skew_s))
        self._now_fn = now_fn or time.time
        self.revoked_jtis: set[str] = set()
        self.revoked_subjects: set[str] = set()

    def _get_secret(self) -> str:
        if self._shared_secret is not None:
            return self._shared_secret
        return os.environ.get(self.secret_env, "")

    def revoke_jti(self, jti: str) -> None:
        if jti:
            self.revoked_jtis.add(str(jti).strip())

    def revoke_subject(self, subject: str) -> None:
        if subject:
            self.revoked_subjects.add(str(subject).strip().lower())

    def verify(self, token: str) -> dict[str, Any]:
        """Xác minh JWT trả về claims hợp lệ hoặc raise ValueError nếu không hợp lệ/hết hạn/thu hồi."""
        raw = str(token or "").strip()
        if raw.startswith("Bearer "):
            raw = raw[len("Bearer "):].strip()
        parts = raw.split(".")
        if len(parts) != 3 or any(not p for p in parts):
            raise ValueError("Token OIDC/JWT không đúng định dạng 3 phần")

        try:
            header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
            claims = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
            sig_bytes = _b64url_decode(parts[2])
        except Exception as exc:
            raise ValueError(f"Không thể giải mã JWT: {exc}") from exc

        if not isinstance(header, dict) or not isinstance(claims, dict):
            raise ValueError("Header hoặc payload JWT không hợp lệ")

        alg = str(header.get("alg") or "").strip()
        if not alg or alg.lower() == "none" or alg not in self.allowed_algs:
            raise ValueError(f"Thuật toán JWT '{alg}' không được phép (chỉ chấp nhận {self.allowed_algs})")

        secret = self._get_secret()
        if not secret:
            raise ValueError(f"Chưa cấu hình khóa xác minh OIDC ({self.secret_env})")

        signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
        expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
        if not hmac.compare_digest(sig_bytes, expected_sig):
            raise ValueError("Chữ ký JWT không hợp lệ")

        now = float(self._now_fn())
        exp = claims.get("exp")
        if exp is None or not isinstance(exp, (int, float)):
            raise ValueError("JWT thiếu trường exp bắt buộc")
        if now > float(exp) + self.clock_skew_s:
            raise ValueError("Phiên OIDC/JWT đã hết hạn (exp)")

        nbf = claims.get("nbf")
        if nbf is not None:
            if not isinstance(nbf, (int, float)) or now + self.clock_skew_s < float(nbf):
                raise ValueError("JWT chưa đến thời điểm hiệu lực (nbf)")

        if self.issuer and str(claims.get("iss") or "") != self.issuer:
            raise ValueError("Issuer (iss) của JWT không khớp cấu hình")

        if self.audience:
            aud = claims.get("aud")
            aud_list = aud if isinstance(aud, list) else ([aud] if aud is not None else [])
            if self.audience not in [str(a) for a in aud_list]:
                raise ValueError("Audience (aud) của JWT không khớp cấu hình")

        jti = str(claims.get("jti") or "").strip()
        if jti and jti in self.revoked_jtis:
            raise ValueError("Token OIDC đã bị thu hồi (revoked jti)")

        sub = str(claims.get("sub") or claims.get("preferred_username") or claims.get("email") or "").strip()
        if not sub:
            raise ValueError("JWT thiếu định danh người dùng (sub/preferred_username/email)")
        if sub.lower() in self.revoked_subjects:
            raise ValueError("Người dùng đã bị thu hồi quyền truy cập")

        return claims


def _last_run(st: Any) -> dict[str, Any] | None:
    """Lần chạy gần nhất của một job: đạt hay lỗi, lúc nào, dừng ở bước nào."""
    if not isinstance(st, dict) or not st.get("executionStatus"):
        return None
    at = st.get("endTime") or st.get("startTime") or st.get("timestamp")
    failed = sorted((t for t in st.get("taskStatus") or [] if t.get("executionStatus") == "Failed"), key=lambda t: t.get("startTime") or 0)
    return {
        "status": {"Successful": "PASS", "Failed": "FAIL", "Pending": "RUNNING"}.get(st["executionStatus"], "UNKNOWN"),
        "at": datetime.fromtimestamp(at / 1000, timezone(timedelta(hours=7))).isoformat(timespec="seconds") if at else None,
        "failed_task": str(failed[0].get("name") or "") if failed else "",
    }


def _normalize_owners(item: dict[str, Any]) -> list[dict[str, str]]:
    """Chuẩn hóa multi-owner (OM 1.5+ owners[]) và legacy single owner (OM <=1.4 owner)."""
    raw_list = item.get("owners")
    if isinstance(raw_list, list) and raw_list:
        refs = raw_list
    elif isinstance(item.get("owner"), dict) and item["owner"]:
        refs = [item["owner"]]
    else:
        refs = []
    out = []
    seen = set()
    for ref in refs:
        if not isinstance(ref, dict):
            continue
        oid = str(ref.get("id") or ref.get("name") or "").strip()
        name = str(ref.get("name") or ref.get("fullyQualifiedName") or oid).strip()
        if not name or (oid, name) in seen:
            continue
        seen.add((oid, name))
        out.append({
            "id": oid or name,
            "name": name,
            "type": str(ref.get("type") or "user"),
            "fullyQualifiedName": str(ref.get("fullyQualifiedName") or name),
        })
    return out


class OpenMetadataRestIamCatalog:
    """Đồng bộ User/Team/Role/Owner/Domain/Table/Lineage từ OpenMetadata REST API & kiểm quyền phía server.

    - production_mode=True: cấm tuyệt đối demo switch và cấm fallback fixture offline.
    - Hỗ trợ thu hồi quyền tức thời (revoke_token / revoke_user / sync lại từ OM khi user bị deactivate/đổi role).
    """

    def __init__(
        self,
        adapter: om_adapter.OpenMetadataAdapter | None = None,
        *,
        oidc_verifier: StdlibOIDCVerifier | None = None,
        production_mode: bool = True,
        role_map: dict[str, str] | None = None,
        cache_ttl_s: float = 60.0,
    ) -> None:
        self.adapter = adapter
        self.oidc_verifier = oidc_verifier
        self.production_mode = bool(production_mode)
        self.cache_ttl_s = max(0.0, float(cache_ttl_s))
        self.role_map = dict(OM_TO_EW_ROLE_MAP)
        if role_map:
            self.role_map.update(role_map)

        self.om_version: str = ""
        self.users_by_id: dict[str, dict[str, Any]] = {}
        self.users_by_lookup: dict[str, str] = {}  # email/name/sub lowercase -> user_id
        self.teams_by_id: dict[str, dict[str, Any]] = {}
        self.roles_by_name: dict[str, dict[str, Any]] = {}
        self.domains_by_id: dict[str, dict[str, Any]] = {}
        self.tables_by_fqn: dict[str, dict[str, Any]] = {}
        self.pipelines_by_fqn: dict[str, dict[str, Any]] = {}
        self.dashboards_by_fqn: dict[str, dict[str, Any]] = {}
        self.lineage_by_fqn: dict[str, dict[str, Any]] = {}
        self.revoked_user_ids: set[str] = set()
        self.last_synced_at: float | None = None
        self.last_sync_cursor_ms: int | None = None
        self.last_sync_mode: str = "never"
        self.sync_count: int = 0

    def _collect_role_bindings(self, om_user: dict[str, Any], team_default_roles: dict[str, list[str]]) -> tuple[list[dict[str, Any]], list[str], str]:
        """Thu thập đầy đủ role trực tiếp & kế thừa từ team (KHÔNG loại bỏ vai trò bằng _ROLE_RANK)."""
        bindings: list[dict[str, Any]] = []
        mapped_roles: list[str] = []
        if om_user.get("isAdmin") is True:
            bindings.append({"om_role": "Admin", "ew_role": "Administrator", "origin": "direct_is_admin", "source_id": str(om_user.get("name") or "")})
            mapped_roles.append("Administrator")
        for r in om_user.get("roles") or []:
            rname = str((r.get("name") if isinstance(r, dict) else r) or "").strip()
            if not rname:
                continue
            mapped = self.role_map.get(rname, "NoAccess")
            bindings.append({"om_role": rname, "ew_role": mapped, "origin": "direct", "source_id": str(om_user.get("name") or "")})
            if mapped != "NoAccess":
                mapped_roles.append(mapped)
        for t in om_user.get("teams") or []:
            tname = str((t.get("name") if isinstance(t, dict) else t) or "").strip()
            for rname in team_default_roles.get(tname, []):
                mapped = self.role_map.get(rname, "NoAccess")
                bindings.append({"om_role": rname, "ew_role": mapped, "origin": "team_default", "source_id": tname})
                if mapped != "NoAccess":
                    mapped_roles.append(mapped)
        ew_roles = _dedupe_str_list(mapped_roles)
        primary = ew_roles[0] if ew_roles else "NoAccess"
        return bindings, ew_roles, primary

    def _map_ew_role(self, om_user: dict[str, Any]) -> str:
        _, _, primary = self._collect_role_bindings(om_user, {})
        return primary

    @staticmethod
    def _fetch_with_domains(fetch, fields: str, **kw) -> list[dict[str, Any]]:
        """OpenMetadata chỉ trả miền khi được yêu cầu; tên trường khác nhau giữa các bản, xin sai thì trả 400."""
        for extra in (",domains", ",domain"):
            try:
                return fetch(fields=fields + extra, **kw)
            except urllib.error.HTTPError as exc:
                if exc.code != 400:
                    raise
                exc.close()
        return fetch(fields=fields, **kw)

    def sync_all(self, *, database_schema: str | None = None, page_size: int = 100, include_lineage: bool = True) -> dict[str, Any]:
        """Đồng bộ toàn bộ thực thể IAM & Catalog từ OpenMetadata REST API (không fallback fixture khi production_mode=True)."""
        if self.adapter is None:
            raise RuntimeError("Thiếu OpenMetadataAdapter — không cho phép fallback fixture ngoài chế độ demo")

        try:
            ver_obj = self.adapter.fetch_system_version()
            self.om_version = str((ver_obj or {}).get("version") or "unknown")
        except Exception:
            self.om_version = "unknown"

        raw_domains = self.adapter.fetch_domains(page_size=page_size)
        raw_roles = self.adapter.fetch_roles(page_size=page_size)
        raw_teams = self._fetch_with_domains(self.adapter.fetch_teams, "users,defaultRoles,owns,parents", page_size=page_size)
        raw_users = self.adapter.fetch_users(page_size=page_size)
        raw_tables = self._fetch_with_domains(self.adapter.fetch_tables_raw, TABLE_FIELDS, database_schema=database_schema, page_size=page_size)

        new_domains: dict[str, dict[str, Any]] = {}
        for d in raw_domains:
            did = str(d.get("name") or d.get("id") or "").strip().lower()
            if not did:
                continue
            new_domains[did] = {
                "id": did,
                "om_id": str(d.get("id") or did),
                "name": str(d.get("displayName") or d.get("name") or did),
                "fqn": str(d.get("fullyQualifiedName") or d.get("name") or did),
                "owners": _normalize_owners(d),
            }

        new_roles: dict[str, dict[str, Any]] = {}
        for r in raw_roles:
            rname = str(r.get("name") or "").strip()
            if not rname:
                continue
            new_roles[rname] = {
                "id": str(r.get("id") or rname),
                "name": rname,
                "ew_role": self.role_map.get(rname, "NoAccess"),
                "policies": [p.get("name", "") for p in (r.get("policies") or []) if isinstance(p, dict)],
            }

        new_teams: dict[str, dict[str, Any]] = {}
        team_domains_by_name: dict[str, list[str]] = {}
        team_default_roles_by_name: dict[str, list[str]] = {}
        for t in raw_teams:
            tid = str(t.get("name") or t.get("id") or "").strip()
            if not tid:
                continue
            dom_list = _extract_domains(t)
            default_roles = [
                str((r.get("name") if isinstance(r, dict) else r) or "").strip()
                for r in (t.get("defaultRoles") or [])
                if (r.get("name") if isinstance(r, dict) else r)
            ]
            new_teams[tid] = {
                "team_id": tid,
                "om_id": str(t.get("id") or tid),
                "name": str(t.get("displayName") or tid),
                "team_type": str(t.get("teamType") or "Group"),
                "domain": dom_list[0] if dom_list else "",
                "domains": dom_list,
                "default_roles": _dedupe_str_list(default_roles),
                "parents": [str(p.get("name") or p.get("id") or "") for p in (t.get("parents") or []) if isinstance(p, dict)],
                "users": [u.get("name", "") for u in (t.get("users") or []) if isinstance(u, dict)],
                "om_managed": True,
            }
            if dom_list:
                team_domains_by_name[tid] = dom_list
            if default_roles:
                team_default_roles_by_name[tid] = _dedupe_str_list(default_roles)

        new_users: dict[str, dict[str, Any]] = {}
        new_lookup: dict[str, str] = {}
        for u in raw_users:
            uid = str(u.get("name") or u.get("id") or "").strip()
            if not uid:
                continue
            deleted = bool(u.get("deleted", False))
            active = (not deleted) and (u.get("isActive", True) is not False)
            teams = [t.get("name", "") for t in (u.get("teams") or []) if isinstance(t, dict) and t.get("name")]
            role_bindings, ew_roles, ew_role = self._collect_role_bindings(u, team_default_roles_by_name)
            doms = _extract_domains(u)
            for tname in teams:
                doms.extend(team_domains_by_name.get(tname, []))
            if ew_role == "Administrator" and not doms:
                doms = ["*"]
            else:
                doms = sorted(set(doms))

            perm_union: set[str] = set()
            if active:
                for er in ew_roles:
                    perm_union.update(spm05_iam.ROLE_PERMISSIONS.get(er, frozenset()))
            perms = sorted(perm_union)
            rec = {
                "user_id": uid,
                "om_id": str(u.get("id") or uid),
                "email": str(u.get("email") or "").strip().lower(),
                "display_name": str(u.get("displayName") or uid),
                "role": ew_role,
                "ew_roles": ew_roles,
                "role_bindings": role_bindings,
                "role_mapping_status": "PROVISIONAL_Q26_OPEN",
                "om_roles": [r.get("name", "") for r in (u.get("roles") or []) if isinstance(r, dict)],
                "teams": teams,
                "domains": doms,
                "active": active,
                "permissions": perms,
                "source": "OPENMETADATA_REST",
            }
            new_users[uid] = rec
            for key in (uid, rec["om_id"], rec["email"]):
                if key:
                    new_lookup[key.lower()] = uid

        new_tables: dict[str, dict[str, Any]] = {}
        new_lineage: dict[str, dict[str, Any]] = {}
        lineage_errors: list[str] = []
        for tbl in raw_tables:
            fqn = str(tbl.get("fullyQualifiedName") or tbl.get("name") or "").strip()
            if not fqn:
                continue
            new_tables[fqn] = self._table_record(tbl, fqn, new_teams, new_users, new_lookup)
            if include_lineage and not SYSTEM_SCHEMAS & set(fqn.lower().split(".")[2:3]):
                try:
                    new_lineage[fqn] = self.adapter.fetch_lineage(fqn, upstream_depth=3, downstream_depth=3)
                except Exception as exc:  # DEC-79: đọc lỗi thì giữ bản trước, không coi là bảng không có lineage
                    lineage_errors.append(f"{fqn}: {type(exc).__name__}")
                    new_lineage[fqn] = self.lineage_by_fqn.get(fqn) or {"entity_fqn": fqn, "upstream": [], "downstream": [], "edges": [], "nodes": []}
            elif fqn in self.lineage_by_fqn:  # bỏ qua lineage là không đọc lại, không phải xóa
                new_lineage[fqn] = self.lineage_by_fqn[fqn]

        # SP-07: Đồng bộ pipelines và dashboards từ OpenMetadata (chịu lỗi 404 nếu OM cũ/mock tối giản chưa bật endpoint)
        new_pipelines = self._read_pipelines(page_size)

        new_dashboards: dict[str, dict[str, Any]] = {}
        try:
            raw_dashes = self.adapter.fetch_dashboards(page_size=page_size)
        except Exception:
            raw_dashes = []
        for db in raw_dashes or []:
            dfqn = str(db.get("fullyQualifiedName") or db.get("name") or "").strip()
            if not dfqn:
                continue
            ddoms = _extract_domains(db)
            new_dashboards[dfqn] = {
                "asset_id": str(db.get("id") or dfqn),
                "fqn": dfqn,
                "name": str(db.get("name") or dfqn.split(".")[-1]),
                "type": "dashboard",
                "domain": ddoms[0] if ddoms else "",
                "domains": ddoms,
                "owners": _normalize_owners(db),
                "lifecycle_status": "DELETED_IN_OM" if bool(db.get("deleted", False)) else "ACTIVE",
                "source": "OPENMETADATA_REST",
            }

        self.domains_by_id = new_domains
        self.roles_by_name = new_roles
        self.teams_by_id = new_teams
        self.users_by_id = new_users
        self.users_by_lookup = new_lookup
        self.tables_by_fqn = new_tables
        self.pipelines_by_fqn = new_pipelines
        self.dashboards_by_fqn = new_dashboards
        self.lineage_by_fqn = new_lineage
        self.last_synced_at = time.time()
        self.last_sync_cursor_ms = int(self.last_synced_at * 1000)
        self.last_sync_mode = "full"
        self.sync_count += 1
        if include_lineage:
            self.lineage_read_at = time.time()
        if lineage_errors:
            log.warning("Không đọc được lineage của %d bảng, giữ bản trước: %s", len(lineage_errors), "; ".join(lineage_errors[:5]))

        return {
            "om_version": self.om_version,
            "sync_mode": "full",
            "lineage_errors": len(lineage_errors),
            "domains": len(self.domains_by_id),
            "roles": len(self.roles_by_name),
            "teams": len(self.teams_by_id),
            "users": len(self.users_by_id),
            "tables": len(self.tables_by_fqn),
            "pipelines": len(self.pipelines_by_fqn),
            "dashboards": len(self.dashboards_by_fqn),
            "lineage_entries": len(self.lineage_by_fqn),
            "owner_health": {
                "multi_owner": sum(1 for t in new_tables.values() if t["owner_status"] == "MULTI_OWNER_ACTIVE"),
                "inactive_owner_only": sum(1 for t in new_tables.values() if t["owner_status"] == "INACTIVE_OWNER_ONLY"),
                "missing_owner": sum(1 for t in new_tables.values() if t["owner_status"] == "MISSING_OWNER"),
            },
        }

    def _read_pipelines(self, page_size: int) -> dict[str, dict[str, Any]]:
        """Job kèm lần chạy gần nhất (DEC-86). Trạng thái chạy không làm đổi `updatedAt` của job nên lần nào cũng đọc đủ."""
        try:
            raw = self.adapter.fetch_pipelines(page_size=page_size)
        except Exception as exc:  # OpenMetadata cũ chưa bật endpoint này
            log.warning("Không đọc được danh sách job, giữ bản trước: %s", exc)
            return self.pipelines_by_fqn
        out: dict[str, dict[str, Any]] = {}
        for p in raw or []:
            pfqn = str(p.get("fullyQualifiedName") or p.get("name") or "").strip()
            if not pfqn:
                continue
            pdoms = _extract_domains(p)
            out[pfqn] = {
                "asset_id": str(p.get("id") or pfqn),
                "fqn": pfqn,
                "name": str(p.get("name") or pfqn.split(".")[-1]),
                "type": "pipeline",
                "domain": pdoms[0] if pdoms else "",
                "domains": pdoms,
                "owners": _normalize_owners(p),
                "lifecycle_status": "DELETED_IN_OM" if bool(p.get("deleted", False)) else "ACTIVE",
                "source": "OPENMETADATA_REST",
                "last_run": _last_run(p.get("pipelineStatus")),
            }
        return out

    def _table_record(self, tbl, fqn, teams, users, lookup) -> dict[str, Any]:
        """Một bảng OpenMetadata theo cấu trúc EW dùng; đồng bộ đầy đủ và tăng dần cùng đi qua đây."""
        owners = _normalize_owners(tbl)
        dom_list = _extract_domains(tbl)
        tier = self.adapter._extract_tier(tbl.get("tags"))
        active_owners, inactive_owners = [], []
        for o in owners:
            if o["type"].lower() == "team":
                if o["name"] in teams:
                    active_owners.append(o["name"])
            else:
                uid = lookup.get(o["name"].lower()) or lookup.get(o["id"].lower())
                if uid and users[uid]["active"]:
                    active_owners.append(uid)
                else:
                    inactive_owners.append(o["name"])
        tag_names = lambda obj: [str(t.get("tagFQN") or t.get("name") or "") for t in (obj.get("tags") or []) if isinstance(t, dict)]
        cols = [c for c in (tbl.get("columns") or []) if isinstance(c, dict)]
        keys = {c for k in (tbl.get("tableConstraints") or []) if isinstance(k, dict) and k.get("constraintType") == "PRIMARY_KEY" for c in (k.get("columns") or [])}
        return {
            "asset_id": str(tbl.get("id") or fqn),
            "fqn": fqn,
            "name": str(tbl.get("name") or fqn.split(".")[-1]),
            "domain": dom_list[0] if dom_list else "",
            "domains": dom_list,
            "tier": tier if tier is not None else 3,
            "tier_known": tier is not None,
            "description": str(tbl.get("description") or ""),
            "tags": [t for t in tag_names(tbl) if t and not t.startswith("Tier.")],
            "owners": owners,
            "active_owners": active_owners,
            "inactive_owners": inactive_owners,
            "owner_status": ("MISSING_OWNER" if not owners else "INACTIVE_OWNER_ONLY" if not active_owners
                             else "MULTI_OWNER_ACTIVE" if len(active_owners) > 1 else "ACTIVE_OWNER"),
            "lifecycle_status": "DELETED_IN_OM" if bool(tbl.get("deleted", False)) else "ACTIVE",
            "columns": [c.get("name", "") for c in cols],
            "column_details": [{"name": str(c.get("name") or ""), "type": str(c.get("dataTypeDisplay") or c.get("dataType") or "").lower(),
                                "description": str(c.get("description") or ""), "tags": tag_names(c),
                                "is_key": c.get("name") in keys or c.get("constraint") == "PRIMARY_KEY"} for c in cols],
            "source": "OPENMETADATA_REST",
        }

    def sync_incremental(self, *, database_schema: str | None = None, page_size: int = 100, include_lineage: bool = True) -> dict[str, Any]:
        """SP-07: Đồng bộ tăng dần theo cursor updatedAfter, giữ nguyên thực thể chưa đổi và cập nhật thay đổi mới."""
        if self.last_sync_cursor_ms is None or not self.tables_by_fqn:
            return self.sync_all(database_schema=database_schema, page_size=page_size, include_lineage=include_lineage)
        if self.adapter is None:
            raise RuntimeError("Thiếu OpenMetadataAdapter — không thể đồng bộ tăng dần")
        cursor = self.last_sync_cursor_ms
        delta_tables = self._fetch_with_domains(self.adapter.fetch_tables_raw, TABLE_FIELDS, database_schema=database_schema, page_size=page_size, updated_after=cursor)
        next_tables = dict(self.tables_by_fqn)
        next_lineage = dict(self.lineage_by_fqn)
        updated_fqns = []
        for tbl in delta_tables or []:
            fqn = str(tbl.get("fullyQualifiedName") or tbl.get("name") or "").strip()
            if not fqn:
                continue
            next_tables[fqn] = self._table_record(tbl, fqn, self.teams_by_id, self.users_by_id, self.users_by_lookup)
            updated_fqns.append(fqn)
            if include_lineage and not SYSTEM_SCHEMAS & set(fqn.lower().split(".")[2:3]):
                try:
                    next_lineage[fqn] = self.adapter.fetch_lineage(fqn, upstream_depth=3, downstream_depth=3)
                except Exception as exc:
                    log.warning("Không đọc được lineage của %s, giữ bản trước: %s", fqn, type(exc).__name__)
                    next_lineage.setdefault(fqn, {"entity_fqn": fqn, "upstream": [], "downstream": [], "edges": [], "nodes": []})

        self.tables_by_fqn = next_tables
        self.lineage_by_fqn = next_lineage
        self.pipelines_by_fqn = self._read_pipelines(page_size)

        self.last_synced_at = time.time()
        self.last_sync_cursor_ms = int(self.last_synced_at * 1000)
        self.last_sync_mode = "incremental"
        self.sync_count += 1
        return {
            "om_version": self.om_version,
            "sync_mode": "incremental",
            "updated_tables": len(updated_fqns),
            "tables": len(self.tables_by_fqn),
            "pipelines": len(self.pipelines_by_fqn),
            "dashboards": len(self.dashboards_by_fqn),
            "users": len(self.users_by_id),
            "teams": len(self.teams_by_id),
            "domains": len(self.domains_by_id),
            "lineage_entries": len(self.lineage_by_fqn),
        }

    def sync_if_stale(self, *, force: bool = False, incremental: bool = False, include_lineage: bool = True) -> dict[str, Any]:
        """SP-07: Dùng cache TTL khi dữ liệu còn mới; đồng bộ lại khi hết hạn hoặc force=True."""
        now = time.time()
        if not force and self.last_synced_at is not None and (now - self.last_synced_at) < self.cache_ttl_s:
            return {
                "cached": True,
                "sync_mode": "cache_hit",
                "age_s": round(now - self.last_synced_at, 2),
                "cache_ttl_s": self.cache_ttl_s,
                "tables": len(self.tables_by_fqn),
                "pipelines": len(self.pipelines_by_fqn),
                "dashboards": len(self.dashboards_by_fqn),
                "users": len(self.users_by_id),
                "teams": len(self.teams_by_id),
                "domains": len(self.domains_by_id),
            }
        res = self.sync_incremental(include_lineage=include_lineage) if incremental else self.sync_all(include_lineage=include_lineage)
        return {"cached": False, **res}

    def resolve_session(self, bearer_token: str) -> dict[str, Any] | None:
        """SP-07: Tương thích hợp đồng resolve_session của SPM05IamDirectory cho /api/v2/bootstrap & runtime."""
        user, code, _msg = self.resolve_user_from_token(bearer_token)
        return user if code == 200 else None

    def validate_assignee(self, assignee_id: str, assignee_type: str, domain: str) -> tuple[bool, str]:
        """SP-07: Kiểm tra người nhận việc/đội nhận việc từ danh mục OpenMetadata thật."""
        if assignee_type == "user":
            u = self.users_by_id.get(assignee_id)
            if not u:
                return False, f"Người dùng '{assignee_id}' không tồn tại trong OpenMetadata"
            if not u.get("active") or assignee_id in self.revoked_user_ids:
                return False, f"Người dùng '{assignee_id}' đã ngừng hoạt động hoặc bị thu hồi quyền"
            if "claim_incident" not in set(u.get("permissions") or []) and "approve_plan" not in set(u.get("permissions") or []):
                return False, f"Người dùng '{assignee_id}' ({u.get('role')}) không có quyền xử lý sự cố"
            if not self.domain_in_scope(u, domain):
                return False, f"Người dùng '{assignee_id}' không thuộc phạm vi domain '{domain}'"
            return True, "OK"
        if assignee_type == "team":
            t = self.teams_by_id.get(assignee_id)
            if not t:
                return False, f"Đội nhóm '{assignee_id}' không tồn tại trong OpenMetadata"
            if t.get("domain") and domain and t["domain"] != domain:
                return False, f"Đội nhóm '{assignee_id}' không phụ trách domain '{domain}'"
            return True, "OK"
        return False, "Loại người nhận phải là 'user' hoặc 'team'"

    def can_user_receive_assignment(self, assignee_id: str, assignee_type: str, domain: str) -> tuple[bool, str]:
        """Tương thích hợp đồng SPM05IamDirectory.can_user_receive_assignment cho om_spm05_service."""
        return self.validate_assignee(assignee_id, assignee_type, domain)

    def permission_matrix(self) -> dict[str, list[str]]:
        """Tương thích hợp đồng SPM05IamDirectory.permission_matrix cho GET /api/v2/governance."""
        return {role: sorted(perms) for role, perms in spm05_iam.ROLE_PERMISSIONS.items()}

    def list_demo_identities(self) -> dict[str, Any]:
        """Ngoài chế độ demo luôn tắt chuyển danh tính và trả danh sách rỗng."""
        return {
            "allow_demo_switch": False,
            "banner": "Chế độ tích hợp OpenMetadata (OIDC/JWT) — tắt chuyển đổi danh tính demo, không dùng fixture",
            "identities": [],
        }

    def revoke_user(self, user_id: str) -> None:
        if user_id:
            self.revoked_user_ids.add(str(user_id).strip())

    def revoke_token(self, jti: str) -> None:
        if self.oidc_verifier is not None:
            self.oidc_verifier.revoke_jti(jti)

    def resolve_user_from_token(self, bearer_token: str) -> tuple[dict[str, Any] | None, int, str]:
        """Xác thực OIDC JWT và ánh xạ sang người dùng OpenMetadata thật (không fallback fixture)."""
        if not bearer_token or not str(bearer_token).strip():
            return None, 401, "Thiếu token xác thực OIDC/JWT"
        if self.oidc_verifier is None:
            return None, 401, "Chưa cấu hình OIDC verifier phía server — từ chối xác thực"
        try:
            claims = self.oidc_verifier.verify(bearer_token)
        except ValueError as exc:
            return None, 401, f"Xác thực OIDC thất bại: {exc}"

        candidates = [
            str(claims.get("sub") or "").strip().lower(),
            str(claims.get("preferred_username") or "").strip().lower(),
            str(claims.get("email") or "").strip().lower(),
        ]
        matched_uid = None
        for cand in candidates:
            if cand and cand in self.users_by_lookup:
                matched_uid = self.users_by_lookup[cand]
                break
        if not matched_uid:
            return None, 403, "Tài khoản OIDC chưa được ánh xạ với người dùng trong OpenMetadata (từ chối mặc định)"

        user = self.users_by_id.get(matched_uid)
        if not user:
            return None, 403, "Không tìm thấy hồ sơ người dùng trong danh mục OpenMetadata"
        if matched_uid in self.revoked_user_ids or not user.get("active"):
            return None, 403, f"Tài khoản {matched_uid} đã bị thu hồi quyền hoặc ngừng hoạt động"
        if user.get("role") == "NoAccess" or not user.get("permissions"):
            return None, 403, f"Tài khoản {matched_uid} chưa được ánh xạ vai trò EW hợp lệ"

        # DEC-64: kết quả hỏi quyền từ OpenMetadata lúc đăng nhập nằm trong phiên do máy chủ ký; vai trò và trạng thái vẫn lấy theo lần đồng bộ mới nhất.
        # ponytail: quyền bảng bị thu hồi trong OpenMetadata có hiệu lực ở lần đăng nhập sau (phiên tối đa 8 giờ); cần tức thời thì hỏi lại theo TTL
        view = str(claims.get("ew_om_view") or "unverified")
        out = {**user, "oidc_jti": claims.get("jti"), "oidc_sub": claims.get("sub"), "om_view_access": view}
        if view == "allow":
            out["om_permissions_verified"] = True
            if claims.get("exp"):
                out["om_verified_until"] = datetime.fromtimestamp(float(claims["exp"]), timezone.utc).isoformat()
        return out, 200, "OK"

    def domain_in_scope(self, user: dict[str, Any] | None, domain: str | None) -> bool:
        if not user or not user.get("active"):
            return False
        doms = user.get("domains") or []
        if "*" in doms:
            return True
        if not domain:
            return bool(doms)
        return str(domain).strip().lower() in {str(d).strip().lower() for d in doms}

    def authorize(
        self,
        bearer_token: str,
        action: str,
        *,
        domain: str | None = None,
        asset_fqn: str | None = None,
    ) -> dict[str, Any]:
        """Kiểm tra quyền chặt chẽ phía server (default-deny khi thiếu quyền, thiếu mapping hoặc ngoài domain)."""
        user, code, msg = self.resolve_user_from_token(bearer_token)
        if not user:
            return {"allowed": False, "status_code": code, "reason": msg, "user": None}

        if action not in set(user.get("permissions") or []):
            return {
                "allowed": False,
                "status_code": 403,
                "reason": f"Vai trò {user['role']} không có quyền '{action}'",
                "user": user,
            }

        eff_domains: list[str] = []
        if domain is not None and str(domain).strip():
            eff_domains.append(str(domain).strip().lower())
        if asset_fqn:
            tbl = self.tables_by_fqn.get(asset_fqn)
            if tbl is None:
                return {
                    "allowed": False,
                    "status_code": 403,
                    "reason": f"Tài sản '{asset_fqn}' chưa có trong catalog OpenMetadata — từ chối truy cập",
                    "user": user,
                }
            if not eff_domains:
                raw_doms = tbl.get("domains") if isinstance(tbl.get("domains"), list) else []
                for item in raw_doms:
                    d_name = str(item.get("name") or item.get("id") or "" if isinstance(item, dict) else item or "").strip().lower()
                    if d_name and d_name not in eff_domains:
                        eff_domains.append(d_name)
                if not eff_domains and tbl.get("domain"):
                    eff_domains.append(str(tbl.get("domain")).strip().lower())
                eff_domains = sorted(set(eff_domains))
            if not eff_domains and "*" not in (user.get("domains") or []):
                return {
                    "allowed": False,
                    "status_code": 403,
                    "reason": f"Tài sản '{asset_fqn}' chưa được gán domain trong OpenMetadata — từ chối mặc định",
                    "user": user,
                }

        if eff_domains and not any(self.domain_in_scope(user, d) for d in eff_domains):
            return {
                "allowed": False,
                "status_code": 403,
                "reason": f"Người dùng {user['user_id']} không thuộc phạm vi các domain {eff_domains}",
                "user": user,
            }

        return {"allowed": True, "status_code": 200, "reason": "OK", "user": user}

    def get_navigation_for_user(self, user: dict[str, Any] | None) -> list[dict[str, Any]]:
        if not user or not user.get("active"):
            return []
        perms = set(user.get("permissions") or [])
        return [
            {k: v for k, v in item.items() if k != "required_perm"}
            for item in spm05_iam.NAV_GROUPS
            if item["required_perm"] in perms
        ]
