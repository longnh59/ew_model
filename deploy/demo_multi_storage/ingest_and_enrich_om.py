"""OpenMetadata 2.1.2 Metadata, Governance & Cross-Storage Lineage Publisher (stdlib only).

Idempotently creates/updates in OpenMetadata 2.1.2:
- Domains (Banking, Ecommerce, Digital, Finance)
- Teams (4) & Users (6, matching EW OM_TO_EW_ROLE_MAP; 1 intentionally inactive)
- 4 Services: demo_bank_pg (Postgres), demo_ecom_mysql (Mysql), demo_telemetry_ch (Clickhouse), demo_datalake_minio (MinIO)
- Databases, Schemas, Tables/Views (with descriptions, PII.Sensitive column tags, Tier.Tier1..3 tags, domains[], owners[])
- Storage Containers (datalake-raw, datalake-curated, datalake-reports)
- Cross-Storage Lineage (5 hops deep + column lineage) via PUT /api/v1/lineage
- Optional Metadata Ingestion Pipelines (--register-pipelines)

Supports --dry-run (zero network calls).
"""
from __future__ import annotations

import argparse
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


class OMClient:
    def __init__(self, base_url: str, token: str, timeout_s: float = 15.0) -> None:
        raw = base_url.strip().rstrip("/")
        self.api_root = raw if raw.endswith("/api/v1") else f"{raw}/api/v1"
        self.token = token.strip()
        self.timeout_s = timeout_s
        cafile = os.environ.get("SSL_CERT_FILE") or None
        self.ssl_ctx = ssl.create_default_context(cafile=cafile) if self.api_root.startswith("https://") else None

    def req(self, method: str, path: str, body: dict[str, Any] | list[Any] | None = None, *, content_type: str = "application/json") -> dict[str, Any]:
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

    def safe_put(self, path: str, body: dict[str, Any]) -> tuple[bool, dict[str, Any], str]:
        try:
            return True, self.req("PUT", path, body), ""
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            exc.close()
            return False, {}, f"HTTP {exc.code}: {detail}"
        except Exception as exc:
            return False, {}, f"{type(exc).__name__}: {exc}"

    def safe_get(self, path: str) -> dict[str, Any] | None:
        try:
            return self.req("GET", path)
        except urllib.error.HTTPError as exc:
            exc.close()
            return None
        except Exception:
            return None


def _entity_ref(entity_id: str, entity_type: str, name: str = "") -> dict[str, Any]:
    ref: dict[str, Any] = {"id": entity_id, "type": entity_type}
    if name:
        ref["name"] = name
    return ref


_DOMAIN_TEAM = {
    "Banking": "team_banking_ops",
    "Ecommerce": "team_ecom_data",
    "Digital": "team_digital_platform",
    "Finance": "team_finance_risk",
}


def _owner_refs(
    owner_names: list[str],
    user_ids: dict[str, str],
    team_ids: dict[str, str] | None = None,
    fallback_team: str = "",
) -> list[dict[str, Any]]:
    # Intentionally ownerless assets (empty owners list) stay ownerless.
    if not owner_names:
        return []
    refs = []
    for nm in owner_names:
        uid = user_ids.get(nm)
        if uid:
            refs.append(_entity_ref(uid, "user", nm))
    if not refs and team_ids and fallback_team and fallback_team in team_ids:
        refs.append(_entity_ref(team_ids[fallback_team], "team", fallback_team))
    return refs


def build_dry_run_plan(*, register_pipelines: bool = False) -> dict[str, Any]:
    return {
        "dry_run": True,
        "network_calls_made": 0,
        "domains": [d["name"] for d in spec.DOMAINS],
        "teams": [t["name"] for t in spec.TEAMS],
        "users": [u["name"] for u in spec.USERS],
        "services": [
            {"name": spec.PG_SERVICE, "serviceType": "Postgres"},
            {"name": spec.MYSQL_SERVICE, "serviceType": "Mysql"},
            {"name": spec.CH_SERVICE, "serviceType": "Clickhouse"},
            {"name": spec.MINIO_SERVICE, "serviceType": "MinIO"},
        ],
        "tables_total": len(spec.POSTGRES_TABLES) + len(spec.MYSQL_TABLES) + len(spec.CLICKHOUSE_TABLES),
        "containers_total": len(spec.MINIO_CONTAINERS),
        "lineage_edges_total": len(spec.LINEAGE_EDGES),
        "register_pipelines": register_pipelines,
        "ownerless_tables": [t["name"] for t in spec.POSTGRES_TABLES if not t["owners"]],
        "inactive_owner_tables": [t["name"] for t in spec.CLICKHOUSE_TABLES if "demo_inactive_legacy" in t["owners"]],
    }


def _upsert_db_bundle(
    client: OMClient,
    *,
    service_name: str,
    service_type: str,
    connection_cfg: dict[str, Any],
    db_name: str,
    tables: list[dict[str, Any]],
    user_ids: dict[str, str],
    team_ids: dict[str, str],
    entity_ids: dict[str, str],
    errors: list[str],
) -> dict[str, int]:
    ok, svc_obj, err = client.safe_put(
        "/services/databaseServices",
        {
            "name": service_name,
            "serviceType": service_type,
            "description": f"Multi-Storage DEV Demo ({service_type})",
            "connection": {"config": connection_cfg},
        },
    )
    if not ok:
        errors.append(f"service {service_name}: {err}")
        return {"schemas": 0, "tables": 0}

    ok, db_obj, err = client.safe_put(
        "/databases",
        {"name": db_name, "service": service_name, "description": f"Database {db_name} ({service_name})"},
    )
    if not ok:
        errors.append(f"database {service_name}.{db_name}: {err}")
        return {"schemas": 0, "tables": 0}
    db_fqn = db_obj.get("fullyQualifiedName") or f"{service_name}.{db_name}"

    schemas = sorted({t["schema"] for t in tables})
    sch_ok = 0
    for sch in schemas:
        ok, _, err = client.safe_put(
            "/databaseSchemas",
            {"name": sch, "database": db_fqn, "description": f"Schema {sch}"},
        )
        if ok:
            sch_ok += 1
        else:
            errors.append(f"schema {db_fqn}.{sch}: {err}")

    tbl_ok = 0
    for t in tables:
        sch_fqn = f"{db_fqn}.{t['schema']}"
        payload: dict[str, Any] = {
            "name": t["name"],
            "databaseSchema": sch_fqn,
            "tableType": t.get("tableType", "Regular"),
            "description": t.get("description", ""),
            "columns": t["columns"],
            "tags": [{"tagFQN": t["tier"], "labelType": "Manual", "state": "Confirmed"}],
            "domains": [t["domain"]],
        }
        orefs = _owner_refs(t.get("owners", []), user_ids, team_ids, _DOMAIN_TEAM.get(t["domain"], ""))
        if orefs:
            payload["owners"] = orefs
        if t.get("viewDefinition"):
            payload["viewDefinition"] = t["viewDefinition"]

        ok, tbl_obj, err = client.safe_put("/tables", payload)
        if not ok and "tags" in err.lower():
            # Fallback if PII/Tier classification tags differ in target OM instance
            payload["tags"] = []
            payload["columns"] = [{**c, "tags": []} for c in t["columns"]]
            ok, tbl_obj, err = client.safe_put("/tables", payload)
        if not ok and "domains" in err.lower():
            payload.pop("domains", None)
            ok, tbl_obj, err = client.safe_put("/tables", payload)
        if ok and tbl_obj.get("id"):
            fqn = tbl_obj.get("fullyQualifiedName") or f"{sch_fqn}.{t['name']}"
            entity_ids[fqn] = str(tbl_obj["id"])
            tbl_ok += 1
        else:
            errors.append(f"table {sch_fqn}.{t['name']}: {err}")

    return {"schemas": sch_ok, "tables": tbl_ok}


def _register_metadata_pipeline(client: OMClient, service_name: str, service_fqn: str, errors: list[str]) -> bool:
    payload = {
        "name": f"{service_name}_metadata_demo",
        "displayName": f"Metadata Ingestion ({service_name})",
        "pipelineType": "metadata",
        "service": {"id": service_fqn, "type": "databaseService"},
        "sourceConfig": {
            "config": {
                "type": "DatabaseMetadata",
                "includeTables": True,
                "includeViews": True,
                "includeTags": True,
                "includeOwners": True,
                "markDeletedTables": False,
            }
        },
        "airflowConfig": {"startDate": "2026-12-29T00:00:00Z"},
    }
    ok, _, err = client.safe_put("/services/ingestionPipelines", payload)
    if not ok:
        errors.append(f"pipeline {service_name}: {err}")
    return ok


def run_publish(*, register_pipelines: bool = False) -> dict[str, Any]:
    om_url = os.environ.get("OM_BASE_URL", "https://om-tls:8443/api/v1")
    token = os.environ.get("OM_BOT_TOKEN") or os.environ.get("OM_JWT_TOKEN") or ""
    if not token:
        raise RuntimeError("Missing OM_BOT_TOKEN environment variable")

    client = OMClient(om_url, token)
    ver = client.req("GET", "/system/version")
    errors: list[str] = []

    # 1. Domains
    domain_ok = 0
    for dom in spec.DOMAINS:
        ok, _, err = client.safe_put("/domains", dom)
        if ok:
            domain_ok += 1
        else:
            errors.append(f"domain {dom['name']}: {err}")

    # 2. Roles lookup
    role_ids: dict[str, str] = {}
    roles_resp = client.safe_get("/roles?limit=100") or {}
    for r in roles_resp.get("data") or []:
        if r.get("name") and r.get("id"):
            role_ids[r["name"]] = str(r["id"])

    # 3. Teams (OM 2.1.2 CreateTeam.defaultRoles expects role UUID strings)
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

    # 4. Users (load existing OM users; skip HTTP 403 gracefully when bot is non-admin)
    user_ids: dict[str, str] = {}
    existing_users_resp = client.safe_get("/users?limit=100") or {}
    for eu in existing_users_resp.get("data") or []:
        if eu.get("name") and eu.get("id"):
            user_ids[str(eu["name"])] = str(eu["id"])

    users_skipped_non_admin: list[str] = []
    for u in spec.USERS:
        if u["name"] in user_ids:
            continue
        existing = client.safe_get(f"/users/name/{urllib.parse.quote(u['name'])}")
        if existing and existing.get("id"):
            user_ids[u["name"]] = str(existing["id"])
            continue
        payload = {
            "name": u["name"],
            "email": u["email"],
            "displayName": u["displayName"],
            "roles": [role_ids[rn] for rn in u["roles"] if rn in role_ids],
            "teams": [team_ids[tn] for tn in u["teams"] if tn in team_ids],
            "domains": u["domains"],
        }
        try:
            uobj = client.req("POST", "/users", payload)
            if uobj.get("id"):
                user_ids[u["name"]] = str(uobj["id"])
                if not u.get("active", True):
                    # Soft-delete inactive user to test inactive-owner governance
                    client.safe_get(f"/users/{uobj['id']}")
                    try:
                        client.req("DELETE", f"/users/{uobj['id']}?hardDelete=false")
                    except Exception:
                        pass
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:240]
            code = exc.code
            exc.close()
            if code == 403:
                users_skipped_non_admin.append(u["name"])
            else:
                errors.append(f"user {u['name']}: HTTP {code}: {detail}")

    entity_ids: dict[str, str] = {}
    service_stats: dict[str, Any] = {}

    # 5. Services + Databases + Schemas + Tables/Views (passwords passed only if env provided; OM metadata browse works without storing admin creds)
    pg_conn = {
        "type": "Postgres",
        "scheme": "postgresql+psycopg2",
        "username": os.environ.get("DEMO_PG_RO_USER", "dwh_ro"),
        "authType": {"password": os.environ.get("DEMO_PG_RO_PASS", "placeholder_ro")},
        "hostPort": f"{os.environ.get('DEMO_PG_HOST', 'demo_bank_pg')}:5432",
        "database": spec.PG_DB,
    }
    service_stats[spec.PG_SERVICE] = _upsert_db_bundle(
        client, service_name=spec.PG_SERVICE, service_type="Postgres",
        connection_cfg=pg_conn, db_name=spec.PG_DB, tables=spec.POSTGRES_TABLES,
        user_ids=user_ids, team_ids=team_ids, entity_ids=entity_ids, errors=errors,
    )

    mysql_conn = {
        "type": "Mysql",
        "scheme": "mysql+pymysql",
        "username": os.environ.get("DEMO_MYSQL_RO_USER", "ecom_ro"),
        "authType": {"password": os.environ.get("DEMO_MYSQL_RO_PASS", "placeholder_ro")},
        "hostPort": f"{os.environ.get('DEMO_MYSQL_HOST', 'demo_ecom_mysql')}:3306",
    }
    service_stats[spec.MYSQL_SERVICE] = _upsert_db_bundle(
        client, service_name=spec.MYSQL_SERVICE, service_type="Mysql",
        connection_cfg=mysql_conn, db_name=spec.MYSQL_DB, tables=spec.MYSQL_TABLES,
        user_ids=user_ids, team_ids=team_ids, entity_ids=entity_ids, errors=errors,
    )

    ch_conn = {
        "type": "Clickhouse",
        "scheme": "clickhouse+http",
        "username": os.environ.get("DEMO_CH_RO_USER", "ch_ro"),
        "password": os.environ.get("DEMO_CH_RO_PASS", "placeholder_ro"),
        "hostPort": f"{os.environ.get('DEMO_CH_HOST', 'demo_telemetry_ch')}:8123",
    }
    service_stats[spec.CH_SERVICE] = _upsert_db_bundle(
        client, service_name=spec.CH_SERVICE, service_type="Clickhouse",
        connection_cfg=ch_conn, db_name=spec.CH_DB, tables=spec.CLICKHOUSE_TABLES,
        user_ids=user_ids, team_ids=team_ids, entity_ids=entity_ids, errors=errors,
    )

    # 6. MinIO Storage Service & Containers
    storage_ok = 0
    ok_st, _, err_st = client.safe_put(
        "/services/storageServices",
        {
            "name": spec.MINIO_SERVICE,
            "serviceType": "S3",
            "description": "MinIO S3 Data Lake (DEV Demo)",
            "connection": {
                "config": {
                    "type": "S3",
                    "awsConfig": {
                        "endPointURL": os.environ.get("DEMO_MINIO_ENDPOINT", "http://demo-datalake-minio:9000"),
                        "awsRegion": "us-east-1",
                        "enabled": False,
                    },
                    "bucketNames": [c["name"] for c in spec.MINIO_CONTAINERS],
                }
            },
        },
    )
    if not ok_st:
        errors.append(f"storageService {spec.MINIO_SERVICE}: {err_st}")
    else:
        for cont in spec.MINIO_CONTAINERS:
            cpayload: dict[str, Any] = {
                "name": cont["name"],
                "service": spec.MINIO_SERVICE,
                "prefix": "/",
                "fileFormats": ["csv", "json"],
                "description": cont["description"],
                "dataModel": {"isPartitioned": True, "columns": cont["columns"]},
                "domains": [cont["domain"]],
                "tags": [{"tagFQN": cont["tier"], "labelType": "Manual", "state": "Confirmed"}],
            }
            orefs = _owner_refs(cont.get("owners", []), user_ids, team_ids, _DOMAIN_TEAM.get(cont["domain"], ""))
            if orefs:
                cpayload["owners"] = orefs
            ok_c, cobj, err_c = client.safe_put("/containers", cpayload)
            if not ok_c and "tags" in err_c.lower():
                cpayload["tags"] = []
                cpayload["dataModel"]["columns"] = [{**c, "tags": []} for c in cont["columns"]]
                ok_c, cobj, err_c = client.safe_put("/containers", cpayload)
            if not ok_c and "domains" in err_c.lower():
                cpayload.pop("domains", None)
                ok_c, cobj, err_c = client.safe_put("/containers", cpayload)
            if ok_c and cobj.get("id"):
                fqn = cobj.get("fullyQualifiedName") or f"{spec.MINIO_SERVICE}.{cont['name']}"
                entity_ids[fqn] = str(cobj["id"])
                storage_ok += 1
            else:
                errors.append(f"container {cont['name']}: {err_c}")
    service_stats[spec.MINIO_SERVICE] = {"containers": storage_ok}

    # 7. Cross-Storage Lineage
    lin_ok = 0
    for edge in spec.LINEAGE_EDGES:
        from_id = entity_ids.get(edge["from"])
        to_id = entity_ids.get(edge["to"])
        if not from_id or not to_id:
            errors.append(f"lineage skipped (missing id): {edge['from']} -> {edge['to']}")
            continue
        col_lin = []
        for cm in edge.get("columns") or []:
            col_lin.append({
                "fromColumns": [f"{edge['from']}.{cm['from']}"],
                "toColumn": f"{edge['to']}.{cm['to']}",
            })
        edge_body: dict[str, Any] = {
            "fromEntity": _entity_ref(from_id, edge["from_type"]),
            "toEntity": _entity_ref(to_id, edge["to_type"]),
        }
        if col_lin:
            edge_body["lineageDetails"] = {"columnsLineage": col_lin, "source": "Manual"}
        ok_l, _, err_l = client.safe_put("/lineage", {"edge": edge_body})
        if ok_l:
            lin_ok += 1
        else:
            errors.append(f"lineage {edge['from']} -> {edge['to']}: {err_l}")

    # 8. Optional Airflow metadata ingestion pipelines
    pipe_ok = 0
    if register_pipelines:
        for svc_name in (spec.PG_SERVICE, spec.MYSQL_SERVICE, spec.CH_SERVICE):
            sobj = client.safe_get(f"/services/databaseServices/name/{urllib.parse.quote(svc_name)}")
            if sobj and sobj.get("id"):
                if _register_metadata_pipeline(client, svc_name, str(sobj["id"]), errors):
                    pipe_ok += 1

    return {
        "om_version": ver.get("version"),
        "domains_ok": domain_ok,
        "teams_ok": len(team_ids),
        "users_ok": len(user_ids),
        "users_skipped_non_admin": users_skipped_non_admin,
        "services": service_stats,
        "lineage_edges_ok": lin_ok,
        "lineage_edges_total": len(spec.LINEAGE_EDGES),
        "pipelines_registered": pipe_ok,
        "errors_count": len(errors),
        "errors_sample": errors[:10],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish multi-storage demo metadata & lineage to OpenMetadata 2.1.2")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--register-pipelines", action="store_true")
    args = parser.parse_args(argv)

    if args.dry_run:
        print(json.dumps(build_dry_run_plan(register_pipelines=args.register_pipelines), ensure_ascii=False, indent=2))
        return 0
    print(json.dumps(run_publish(register_pipelines=args.register_pipelines), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
