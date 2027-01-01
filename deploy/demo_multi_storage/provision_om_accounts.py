"""Provision 6 role-based OpenMetadata 2.1.2 accounts for shared login across OM, DGNAmetadata & EW Model.

Authenticates as OpenMetadata Admin via POST /api/v1/users/login (base64 password),
ensures Domains, Teams & OM Roles exist, and creates 6 Basic-Auth accounts with
createPasswordType=ADMIN_CREATE (password read strictly from DEMO_USER_PASSWORD env var).

Supports --dry-run (zero network calls).
"""
from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import ssl
import sys
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import catalog_spec as spec

PROVISION_ACCOUNTS: list[dict[str, Any]] = [
    {
        "name": "de_bank",
        "email": "de.bank@datamind.local",
        "displayName": "Minh (Data Engineer · Banking)",
        "om_role": "DataEngineer",
        "ew_role": "Data Engineer",
        "team": "team_banking_ops",
        "domains": ["Banking"],
        "policy_hint": "DataStewardPolicy",
    },
    {
        "name": "de_ecom",
        "email": "de.ecom@datamind.local",
        "displayName": "Hùng (Data Engineer · Ecommerce)",
        "om_role": "DataEngineer",
        "ew_role": "Data Engineer",
        "team": "team_ecom_data",
        "domains": ["Ecommerce"],
        "policy_hint": "DataStewardPolicy",
    },
    {
        "name": "ops_digital",
        "email": "ops.digital@datamind.local",
        "displayName": "Trang (Data Platform Ops · Digital)",
        "om_role": "DataPlatformOps",
        "ew_role": "Data Platform Ops",
        "team": "team_digital_platform",
        "domains": ["Digital"],
        "policy_hint": "DataStewardPolicy",
    },
    {
        "name": "steward_fin",
        "email": "steward.fin@datamind.local",
        "displayName": "Lan (Data Steward · Finance & Banking)",
        "om_role": "DataSteward",
        "ew_role": "Data Steward",
        "team": "team_finance_risk",
        "domains": ["Finance", "Banking"],
        "policy_hint": "DataStewardPolicy",
    },
    {
        "name": "owner_exec",
        "email": "owner.exec@datamind.local",
        "displayName": "Tuấn (Data Owner · All Domains)",
        "om_role": "DataOwner",
        "ew_role": "Data Owner",
        "team": "team_finance_risk",
        "domains": ["Banking", "Ecommerce", "Digital", "Finance"],
        "policy_hint": "DataStewardPolicy",
    },
    {
        "name": "manager_biz",
        "email": "manager.biz@datamind.local",
        "displayName": "An (Manager · Read-only All Domains)",
        "om_role": "DataConsumer",
        "ew_role": "Manager",
        "team": "team_finance_risk",
        "domains": ["Banking", "Ecommerce", "Digital", "Finance"],
        "policy_hint": "DataConsumerPolicy",
    },
]


class OMAdminClient:
    def __init__(self, base_url: str, admin_token: str = "", timeout_s: float = 15.0) -> None:
        raw = base_url.strip().rstrip("/")
        self.api_root = raw if raw.endswith("/api/v1") else f"{raw}/api/v1"
        self.token = admin_token
        self.timeout_s = timeout_s
        cafile = os.environ.get("SSL_CERT_FILE") or None
        self.ssl_ctx = ssl.create_default_context(cafile=cafile) if self.api_root.startswith("https://") else None

    def req(self, method: str, path: str, body: Any = None, *, content_type: str = "application/json") -> dict[str, Any]:
        url = f"{self.api_root}{path}"
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None
        if body is not None:
            headers["Content-Type"] = content_type
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        r = urllib.request.Request(url, data=data, method=method, headers=headers)
        with urllib.request.urlopen(r, timeout=self.timeout_s, context=self.ssl_ctx) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}

    def login_admin(self, email: str, password: str) -> str:
        b64_pw = base64.b64encode(password.encode("utf-8")).decode("ascii")
        resp = self.req("POST", "/users/login", {"email": email, "password": b64_pw})
        tok = str(resp.get("accessToken") or "").strip()
        if not tok:
            raise RuntimeError("OpenMetadata admin login did not return accessToken")
        self.token = tok
        return tok

    def safe_get(self, path: str) -> dict[str, Any] | None:
        try:
            return self.req("GET", path)
        except urllib.error.HTTPError as exc:
            exc.close()
            return None

    def safe_put(self, path: str, body: dict[str, Any]) -> tuple[bool, dict[str, Any], str]:
        try:
            return True, self.req("PUT", path, body), ""
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            exc.close()
            return False, {}, f"HTTP {exc.code}: {detail}"


def build_dry_run_plan() -> dict[str, Any]:
    return {
        "dry_run": True,
        "network_calls_made": 0,
        "accounts_count": len(PROVISION_ACCOUNTS),
        "accounts": [
            {
                "name": a["name"],
                "email": a["email"],
                "om_role": a["om_role"],
                "ew_role": a["ew_role"],
                "team": a["team"],
                "domains": a["domains"],
            }
            for a in PROVISION_ACCOUNTS
        ],
    }


def provision() -> dict[str, Any]:
    om_url = os.environ.get("OM_BASE_URL", "https://om-tls:8443/api/v1")
    admin_email = os.environ.get("OM_ADMIN_EMAIL", "admin@open-metadata.org").strip()
    admin_password = os.environ.get("OM_ADMIN_PASSWORD", "")
    demo_password = os.environ.get("DEMO_USER_PASSWORD", "")
    if not admin_password:
        raise RuntimeError("Missing OM_ADMIN_PASSWORD environment variable")
    if not demo_password or len(demo_password) < 8:
        raise RuntimeError("DEMO_USER_PASSWORD must be at least 8 characters")

    client = OMAdminClient(om_url)
    client.login_admin(admin_email, admin_password)
    errors: list[str] = []

    # 1. Ensure Domains
    domain_ids: dict[str, str] = {}
    for dom in spec.DOMAINS:
        ok, dobj, err = client.safe_put("/domains", dom)
        if ok and dobj.get("id"):
            domain_ids[dom["name"]] = str(dobj["id"])
        else:
            errors.append(f"domain {dom['name']}: {err}")

    # 2. Discover Policies & Ensure Roles
    policy_names: set[str] = set()
    pol_resp = client.safe_get("/policies?limit=100") or {}
    for p in pol_resp.get("data") or []:
        if p.get("name"):
            policy_names.add(str(p["name"]))

    role_ids: dict[str, str] = {}
    roles_resp = client.safe_get("/roles?limit=100") or {}
    for r in roles_resp.get("data") or []:
        if r.get("name") and r.get("id"):
            role_ids[str(r["name"])] = str(r["id"])

    for acc in PROVISION_ACCOUNTS:
        rname = acc["om_role"]
        if rname in role_ids:
            continue
        # CreateRole.policies của OpenMetadata nhận TÊN chính sách, không nhận id
        pol_list = [p for p in (acc["policy_hint"], "DataStewardPolicy", "DataConsumerPolicy", "OrganizationPolicy") if p in policy_names][:1]
        ok, robj, err = client.safe_put(
            "/roles",
            {
                "name": rname,
                "displayName": acc["ew_role"],
                "description": f"EW Model role mapping: {rname} -> {acc['ew_role']}",
                "policies": pol_list,
            },
        )
        if ok and robj.get("id"):
            role_ids[rname] = str(robj["id"])
        else:
            errors.append(f"role {rname}: {err}")

    # 3. Ensure Teams
    team_ids: dict[str, str] = {}
    for team in spec.TEAMS:
        def_roles = [role_ids[rn] for rn in team["defaultRoles"] if rn in role_ids]
        payload: dict[str, Any] = {
            "name": team["name"],
            "displayName": team["displayName"],
            "teamType": team["teamType"],
            "description": team["description"],
            "defaultRoles": def_roles,
            "domains": [team["domain"]],
        }
        ok, tobj, err = client.safe_put("/teams", payload)
        if not ok and "domains" in err.lower():
            payload.pop("domains", None)
            ok, tobj, err = client.safe_put("/teams", payload)
        if ok and tobj.get("id"):
            team_ids[team["name"]] = str(tobj["id"])
        else:
            errors.append(f"team {team['name']}: {err}")

    # 4. Provision / reconcile 6 demo accounts (never log passwords)
    results: list[dict[str, Any]] = []
    for acc in PROVISION_ACCOUNTS:
        existing = client.safe_get(f"/users/name/{urllib.parse.quote(acc['name'])}")
        rids = [role_ids[acc["om_role"]]] if acc["om_role"] in role_ids else []
        tids = [team_ids[acc["team"]]] if acc["team"] in team_ids else []
        if existing and existing.get("id"):
            uid = str(existing["id"])
            patch_ops = [
                # "add" đặt được cả khi trường chưa có; "replace" làm hỏng cả lần sửa nếu tài khoản chưa có vai trò
                {"op": "add", "path": "/roles", "value": [{"id": rid, "type": "role"} for rid in rids]},
                {"op": "add", "path": "/teams", "value": [{"id": tid, "type": "team"} for tid in tids]},
                {"op": "add", "path": "/domains", "value": [{"id": domain_ids[d], "type": "domain"} for d in acc["domains"] if d in domain_ids]},
            ]
            try:
                client.req("PATCH", f"/users/{uid}", patch_ops, content_type="application/json-patch+json")
                status = "ALREADY_EXISTS_UPDATED"
            except urllib.error.HTTPError as exc:
                errors.append(f"user {acc['email']}: HTTP {exc.code}: {exc.read().decode('utf-8', errors='replace')[:260]}")
                exc.close()
                status = f"ERROR_{exc.code}"
            results.append({"email": acc["email"], "name": acc["name"], "om_role": acc["om_role"], "ew_role": acc["ew_role"], "status": status})
            continue

        create_body: dict[str, Any] = {
            "name": acc["name"],
            "displayName": acc["displayName"],
            "email": acc["email"],
            "isAdmin": False,
            "createPasswordType": "ADMIN_CREATE",
            "password": demo_password,
            "confirmPassword": demo_password,
            "roles": rids,
            "teams": tids,
            "domains": acc["domains"],
        }
        try:
            client.req("POST", "/users", create_body)
            results.append({"email": acc["email"], "name": acc["name"], "om_role": acc["om_role"], "ew_role": acc["ew_role"], "status": "CREATED"})
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:260]
            code = exc.code
            exc.close()
            if code == 400 and "domains" in detail.lower():
                create_body.pop("domains", None)
                try:
                    client.req("POST", "/users", create_body)
                    results.append({"email": acc["email"], "name": acc["name"], "om_role": acc["om_role"], "ew_role": acc["ew_role"], "status": "CREATED_NO_DOMAINS"})
                    continue
                except urllib.error.HTTPError as exc2:
                    detail = exc2.read().decode("utf-8", errors="replace")[:260]
                    code = exc2.code
                    exc2.close()
            errors.append(f"user {acc['email']}: HTTP {code}: {detail}")
            results.append({"email": acc["email"], "name": acc["name"], "om_role": acc["om_role"], "ew_role": acc["ew_role"], "status": f"ERROR_{code}"})

    return {
        "ok": len(errors) == 0,
        "roles_available": sorted(role_ids.keys()),
        "accounts": results,
        "errors_count": len(errors),
        "errors_sample": errors[:10],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Provision 6 role-based OpenMetadata accounts for OM/DGNA/EW")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.dry_run:
        print(json.dumps(build_dry_run_plan(), ensure_ascii=False, indent=2))
        return 0
    print(json.dumps(provision(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
