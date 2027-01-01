"""OpenMetadataAdapter & OpenMetadataAssetSpecSource — Đọc/đồng bộ đặc tả tài sản từ OpenMetadata.

Tất cả đường dẫn API OpenMetadata được tập trung tại OM_API_PATHS để dễ đổi theo phiên bản (SP-1b).
Mọi thông tin xác thực chỉ đọc từ biến môi trường OM_JWT_TOKEN; địa chỉ máy chủ đọc từ OM_BASE_URL.
"""
import base64
import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT / "dq_ew"), str(ROOT / "live_lab")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import asset_spec
import catalog

# Tập trung toàn bộ đường dẫn OpenMetadata API v1 tại một chỗ để dễ chỉnh theo phiên bản OpenMetadata.
OM_API_PATHS = {
    "system_version": "/system/version",
    "tables_list": "/tables",
    "table_by_name": "/tables/name/{fqn}",
    "database_services_list": "/services/databaseServices",
    "databases_list": "/databases",
    "database_schemas_list": "/databaseSchemas",
    "lineage_by_table_name": "/lineage/table/name/{fqn}",
    "users_list": "/users",
    "user_by_name": "/users/name/{name}",
    "teams_list": "/teams",
    "roles_list": "/roles",
    "domains_list": "/domains",
    "pipelines_list": "/pipelines",
    "dashboards_list": "/dashboards",
    "test_result": "/dataQuality/testCases/testCaseResults/{fqn}",
    "test_cases_list": "/dataQuality/testCases",
    "test_incident_status": "/dataQuality/testCases/testCaseIncidentStatus",
    "test_cases_upsert": "/dataQuality/testCases",
    "test_case_by_name": "/dataQuality/testCases/name/{name}",
    "test_definitions": "/dataQuality/testDefinitions",
    "test_definition_by_name": "/dataQuality/testDefinitions/name/{name}",
    "alerts": "/events/subscriptions",
    "permissions": "/permissions/{resource}",
    "classifications_list": "/classifications",
    "classifications_create": "/classifications",
    "classification_by_name": "/classifications/name/{name}",
    "tags_list": "/tags",
    "tags_create": "/tags",
    "types_list": "/metadata/types",
    "type_by_name": "/metadata/types/name/{name}",
    "table_custom_property_add": "/metadata/types/{id}",
}

OM_PROPERTY_MAP = {
    "dq_scan_mode": ("scan_mode", str),
    "dq_period_grain": ("period.grain", str),
    "dq_period_format": ("period.format", str),
    "dq_expected_cadence": ("expected_cadence", str),
    "dq_deadline": ("deadline", str),
    "dq_settle_window_min": ("settle_window_min", int),
    "dq_resource_pool": ("resource_pool", str),
    "dq_query_timeout_s": ("query_timeout_s", int),
    "dq_max_concurrency": ("max_concurrency", int),
    "dq_timezone": ("timezone", str),
    "dq_progress_source": ("progress_source", "json"),
    "dq_retention": ("retention", "json"),
    "dq_c_downstream_user": ("tier_criteria.c_downstream_user", int),
    "dq_c_data_type": ("tier_criteria.c_data_type", int),
    "dq_c_deadline": ("tier_criteria.c_deadline", int),
    "dq_c_downstream_count": ("tier_criteria.c_downstream_count", int),
    "dq_c_usage": ("tier_criteria.c_usage", int),
    "dq_regulator": ("tier_criteria.regulator", int),
    "dq_core": ("tier_criteria.core", int),
}


def api_path(key, **params):
    tpl = OM_API_PATHS[key]
    encoded = {k: urllib.parse.quote(str(v), safe="") for k, v in params.items()}
    return tpl.format(**encoded)


def _identifier(value, field, qualified=False):
    if (not isinstance(value, str) or not value.strip() or value != value.strip()
            or not value.isprintable() or any(c in value for c in "<>") or "::" in value
            or (qualified and ("." not in value or any(not t.strip() for t in value.split("."))))):
        raise ValueError(f"Thiếu hoặc sai {field}")
    return value


def preview_test_result(test_case_fqn, timestamp_ms, status, aggregates):
    """CON-06: Chỉ dựng yêu cầu cho số liệu tổng hợp đã duyệt, không gửi HTTP."""
    fqn = _identifier(test_case_fqn, "TestCase FQN", qualified=True)
    if type(timestamp_ms) is not int or not 10**12 <= timestamp_ms < 10**13:
        raise ValueError("Pilot yêu cầu timestamp mili giây 13 chữ số")
    if status not in ("Failed", "Success"):
        raise ValueError("Pilot chỉ nhận kết quả đã xác nhận")
    if not isinstance(aggregates, dict) or not aggregates:
        raise ValueError("Thiếu số liệu tổng hợp")
    values = []
    for name, value in aggregates.items():
        if (name not in ("observed", "expected", "threshold")
                or type(value) not in (int, float)
                or (type(value) is float and not math.isfinite(value))):
            raise ValueError("Chỉ nhận chỉ số tổng hợp hữu hạn được phép")
        values.append({"name": name, "value": str(value)})
    return "POST", api_path("test_result", fqn=fqn), {
        "timestamp": timestamp_ms, "testCaseStatus": status, "testResultValue": values,
    }


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never forward a catalog request or its credentials to a redirect target."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class OpenMetadataAdapter(catalog.CatalogAdapter):
    def __init__(self, base_url=None, jwt_token=None, timeout=15, max_retries=2, retry_backoff_s=0.15):
        raw_url = base_url if base_url is not None else os.environ.get("OM_BASE_URL", "")
        self.base_url = raw_url.rstrip("/")
        self.jwt_token = jwt_token if jwt_token is not None else os.environ.get("OM_JWT_TOKEN", "")
        self.timeout = timeout
        self.max_retries = max(0, int(max_retries))
        self.retry_backoff_s = max(0.0, float(retry_backoff_s))
        self.recompute_queue = {}
        self._opener = urllib.request.build_opener(NoRedirect())

    def _req(self, method, path, body=None):
        if not self.base_url:
            raise ValueError("Chưa cấu hình OM_BASE_URL cho OpenMetadataAdapter")
        import time
        url = f"{self.base_url}/api/v1{path}"
        headers = {"Accept": "application/json"}
        if self.jwt_token:
            headers["Authorization"] = f"Bearer {self.jwt_token}"
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        last_exc = None
        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(url, data=data, method=method, headers=headers)
            try:
                with self._opener.open(req, timeout=self.timeout) as resp:
                    raw = resp.read().decode("utf-8")
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as exc:
                last_exc = exc
                # Chỉ retry với lỗi tạm thời 429/5xx; không bao giờ retry 400/401/403/404
                if exc.code not in (429, 500, 502, 503, 504) or attempt >= self.max_retries:
                    exc.close()
                    raise
                exc.close()
                time.sleep(self.retry_backoff_s * (2 ** attempt))
            except urllib.error.URLError as exc:
                last_exc = exc
                if attempt >= self.max_retries:
                    raise
                time.sleep(self.retry_backoff_s * (2 ** attempt))
        raise last_exc

    def authenticate_user(self, email: str, password: str) -> dict:
        """Xác thực tài khoản trực tiếp với OpenMetadata POST /api/v1/users/login (mật khẩu base64, không lưu mật khẩu tại EW)."""
        if not self.base_url:
            raise ValueError("Chưa cấu hình OM_BASE_URL cho OpenMetadataAdapter")
        b64_pw = base64.b64encode(password.encode("utf-8")).decode("ascii")
        url = f"{self.base_url}/api/v1/users/login"
        data = json.dumps({"email": email, "password": b64_pw}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            method="POST",
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        with self._opener.open(req, timeout=min(10, self.timeout)) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}

    def fetch_own_table_view_access(self, user_token: str) -> str:
        """ISSUE-01: hỏi OpenMetadata quyền xem bảng của CHÍNH người vừa đăng nhập, bằng token của họ (không dùng token bot).

        Trả allow | conditional | deny | unavailable. Chỉ `allow` được coi là đã xác minh.
        """
        req = urllib.request.Request(
            f"{self.base_url}/api/v1/permissions/table",
            headers={"Accept": "application/json", "Authorization": f"Bearer {user_token}"},
        )
        try:
            with self._opener.open(req, timeout=min(10, self.timeout)) as resp:
                data = json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            exc.close()
            return "deny" if exc.code in (401, 403) else "unavailable"
        except (OSError, ValueError):
            return "unavailable"
        access = {str(p.get("operation")): str(p.get("access") or "").lower()
                  for p in ((data or {}).get("permissions") or []) if isinstance(p, dict)}
        got = access.get("ViewAll") or access.get("All") or ""
        if got == "allow":
            return "allow"
        return "conditional" if got.startswith("conditional") else ("deny" if got else "unavailable")

    def _paginate(self, path_base, query_params=None, page_size=100):
        """CON-08: Đọc toàn bộ các trang kết quả qua paging.after thay vì giới hạn cứng 200."""
        items = []
        after = None
        seen_cursors = set()
        while True:
            qs = dict(query_params or {})
            qs.setdefault("limit", str(page_size))
            if after:
                qs["after"] = after
            q_str = urllib.parse.urlencode(qs)
            sep = "&" if "?" in path_base else "?"
            res = self._req("GET", f"{path_base}{sep}{q_str}")
            batch = res.get("data") or []
            items.extend(batch)
            paging = res.get("paging") or {}
            nxt = paging.get("after")
            if not nxt or nxt in seen_cursors or not batch:
                break
            seen_cursors.add(nxt)
            after = nxt
        return items

    @staticmethod
    def _extract_tier(tags):
        for t in tags or []:
            fqn = t.get("tagFQN", "")
            if fqn.startswith("Tier.Tier"):
                try:
                    return int(fqn.replace("Tier.Tier", ""))
                except ValueError:
                    pass
        return None

    @staticmethod
    def _count_untagged_pii(columns):
        """MET-27: đếm cột nghi chứa dữ liệu cá nhân nhưng chưa gắn tag PII.*."""
        pii_hints = ("so_dinh_danh", "so_dinhdanh", "cccd", "cmnd", "so_dien_thoai", "ho_ten", "dia_chi", "email")
        untagged = 0
        for col in columns or []:
            cname = (col.get("name") or "").lower()
            if any(h in cname for h in pii_hints):
                tags = [t.get("tagFQN", "") for t in (col.get("tags") or [])]
                if not any(tg.startswith("PII.") for tg in tags):
                    untagged += 1
        return untagged

    def fetch_system_version(self):
        """SP-06 (DEV-01): Đọc phiên bản OpenMetadata qua GET /api/v1/system/version (chỉ đọc)."""
        return self._req("GET", api_path("system_version"))

    def fetch_users(self, page_size=100, fields="teams,roles,domains"):
        """SP-06: Lấy danh sách user từ OpenMetadata có phân trang paging.after."""
        return self._paginate(api_path("users_list"), {"fields": fields, "limit": str(page_size)}, page_size=page_size)

    def fetch_user_by_name(self, name, fields="teams,roles,domains"):
        """SP-06: Tra cứu 1 user cụ thể theo tên/định danh OpenMetadata."""
        qs = urllib.parse.urlencode({"fields": fields})
        return self._req("GET", f"{api_path('user_by_name', name=name)}?{qs}")

    def fetch_teams(self, page_size=100, fields="users,defaultRoles,owns,parents"):
        """SP-06: Lấy danh sách team từ OpenMetadata có phân trang đầy đủ."""
        return self._paginate(api_path("teams_list"), {"fields": fields, "limit": str(page_size)}, page_size=page_size)

    def fetch_roles(self, page_size=100, fields="policies"):
        """SP-06: Lấy danh sách role từ OpenMetadata có phân trang đầy đủ."""
        return self._paginate(api_path("roles_list"), {"fields": fields, "limit": str(page_size)}, page_size=page_size)

    def fetch_domains(self, page_size=100, fields="owners,experts"):
        """SP-06: Lấy danh sách domain từ OpenMetadata có phân trang đầy đủ."""
        return self._paginate(api_path("domains_list"), {"fields": fields, "limit": str(page_size)}, page_size=page_size)

    def fetch_pipelines(self, page_size=100, fields="owners,domains,tags,pipelineStatus", updated_after=None):
        """SP-07: Lấy danh sách pipeline từ OpenMetadata có phân trang và hỗ trợ lọc tăng dần."""
        qs = {"fields": fields, "limit": str(page_size)}
        if updated_after:
            qs["updatedAfter"] = str(int(updated_after))
        return self._paginate(api_path("pipelines_list"), qs, page_size=page_size)

    def fetch_dashboards(self, page_size=100, fields="owners,domains,tags", updated_after=None):
        """SP-07: Lấy danh sách dashboard từ OpenMetadata có phân trang và hỗ trợ lọc tăng dần."""
        qs = {"fields": fields, "limit": str(page_size)}
        if updated_after:
            qs["updatedAfter"] = str(int(updated_after))
        return self._paginate(api_path("dashboards_list"), qs, page_size=page_size)

    def fetch_lineage(self, table_fqn, upstream_depth=3, downstream_depth=3):
        """SP-06: Lấy đầy đủ lineage hai chiều (upstream + downstream + nodes/edges) từ OpenMetadata."""
        res = self._req(
            "GET",
            f"{api_path('lineage_by_table_name', fqn=table_fqn)}"
            f"?upstreamDepth={int(upstream_depth)}&downstreamDepth={int(downstream_depth)}",
        )
        nodes_by_id = {n["id"]: n for n in res.get("nodes", []) if "id" in n}
        entity = res.get("entity") or {}
        if "id" in entity:
            nodes_by_id.setdefault(entity["id"], entity)
        entity_id = entity.get("id")

        job = lambda e: ((e.get("lineageDetails") or {}).get("pipeline") or {}).get("fullyQualifiedName") or ""
        ups, downs, edges = [], [], []
        for edge in res.get("upstreamEdges", []):
            from_n = nodes_by_id.get(edge.get("fromEntity"), {})
            to_n = nodes_by_id.get(edge.get("toEntity"), {})
            from_fqn = from_n.get("fullyQualifiedName") or from_n.get("name") or ""
            to_fqn = to_n.get("fullyQualifiedName") or to_n.get("name") or ""
            if from_fqn and to_fqn:
                edges.append({"from": from_fqn, "to": to_fqn, "direction": "upstream", "pipeline": job(edge)})
            if edge.get("toEntity") == entity_id and from_fqn and (from_n.get("entityType") or "").lower() != "pipeline":
                ups.append(from_fqn)
        for edge in res.get("downstreamEdges", []):
            from_n = nodes_by_id.get(edge.get("fromEntity"), {})
            to_n = nodes_by_id.get(edge.get("toEntity"), {})
            from_fqn = from_n.get("fullyQualifiedName") or from_n.get("name") or ""
            to_fqn = to_n.get("fullyQualifiedName") or to_n.get("name") or ""
            if from_fqn and to_fqn:
                edges.append({"from": from_fqn, "to": to_fqn, "direction": "downstream", "pipeline": job(edge)})
            if edge.get("fromEntity") == entity_id and to_fqn:
                downs.append(to_fqn)

        return {
            "entity_fqn": entity.get("fullyQualifiedName") or table_fqn,
            "upstream": sorted(set(ups)),
            "downstream": sorted(set(downs)),
            "edges": edges,
            "nodes": list(nodes_by_id.values()),
        }

    def fetch_database_services(self, page_size=100, fields="owners,domains"):
        """SP-17: Lấy danh sách Database Service từ OM (CHỈ ĐỌC metadata, KHÔNG yêu cầu connection/bí mật)."""
        return self._paginate(api_path("database_services_list"), {"fields": fields, "limit": str(page_size)}, page_size=page_size)

    def fetch_databases(self, service=None, page_size=100, fields="owners,domains,service"):
        """SP-17: Lấy danh sách Database từ OM có phân trang (KHÔNG yêu cầu trường chứa bí mật)."""
        qs = {"fields": fields, "limit": str(page_size)}
        if service:
            qs["service"] = service
        return self._paginate(api_path("databases_list"), qs, page_size=page_size)

    def fetch_database_schemas(self, database=None, page_size=100, fields="owners,domains,database,service"):
        """SP-17: Lấy danh sách Schema từ OM có phân trang."""
        qs = {"fields": fields, "limit": str(page_size)}
        if database:
            qs["database"] = database
        return self._paginate(api_path("database_schemas_list"), qs, page_size=page_size)

    def fetch_tables_raw(self, database_schema=None, page_size=100, fields="owners,tags,columns,extension,tableConstraints,database,service", updated_after=None):
        qs = {"fields": fields, "limit": str(page_size)}
        if database_schema:
            qs["databaseSchema"] = database_schema
        if updated_after:
            qs["updatedAfter"] = str(int(updated_after))
        return self._paginate(api_path("tables_list"), qs, page_size=page_size)

    def fetch_table_raw(self, table_fqn, fields="owners,tags,columns,extension,tableConstraints,database,service"):
        qs = urllib.parse.urlencode({"fields": fields})
        return self._req("GET", f"{api_path('table_by_name', fqn=table_fqn)}?{qs}")

    def fetch_tables_metadata(self, database_schema=None, limit=100):
        """Lấy danh sách bảng kèm owner, Tier, cột, PII untagged từ OpenMetadata (có phân trang đầy đủ — CON-08)."""
        raw_items = self.fetch_tables_raw(database_schema=database_schema, page_size=limit)
        tables = []
        for item in raw_items:
            owners = item.get("owners") or []
            owner = owners[0].get("name", "") if owners else (item.get("owner") or {}).get("name", "")
            tier = self._extract_tier(item.get("tags"))
            cols = {c["name"]: c.get("dataTypeDisplay", c.get("dataType", "VARCHAR")) for c in item.get("columns", [])}
            ext = item.get("extension") or {}
            tables.append({
                "asset_id": item.get("id", ""),
                "table_name": item["name"],
                "fqn": item.get("fullyQualifiedName", item["name"]),
                "owner": owner,
                "owner_refs": [
                    {key: ref[key] for key in ("id", "type", "name", "fullyQualifiedName") if key in ref}
                    for ref in (owners or ([item["owner"]] if item.get("owner") else []))
                ],
                "tier_override": str(tier) if tier else "",
                "schema": cols,
                "extension": ext,
                "pii_untagged_count": self._count_untagged_pii(item.get("columns")),
                "missing_owner": 0 if owner else 1,
            })
        return tables

    def fetch_upstream_lineage(self, table_fqn, upstream_depth=3):
        """Lấy danh sách FQN bảng upstream và thông tin pipeline từ OpenMetadata Lineage API."""
        res = self._req("GET", f"{api_path('lineage_by_table_name', fqn=table_fqn)}?upstreamDepth={int(upstream_depth)}&downstreamDepth=0")
        nodes_by_id = {n["id"]: n for n in res.get("nodes", []) if "id" in n}
        entity = res.get("entity") or {}
        if "id" in entity:
            nodes_by_id.setdefault(entity["id"], entity)
        entity_id = entity.get("id")

        ups = []
        load_jobs = []
        trigger = None
        seen_jobs = set()

        for edge in res.get("upstreamEdges", []):
            from_n = nodes_by_id.get(edge.get("fromEntity"), {})
            to_n = nodes_by_id.get(edge.get("toEntity"), {})
            from_fqn = from_n.get("fullyQualifiedName") or from_n.get("name") or ""
            from_type = (from_n.get("entityType") or "").lower()
            to_id = edge.get("toEntity")

            if to_id == entity_id and from_fqn:
                if from_type == "pipeline":
                    p_key = from_fqn
                    if p_key not in seen_jobs:
                        seen_jobs.add(p_key)
                        load_jobs.append({
                            "system": "airflow" if "airflow" in from_fqn.lower() else "pipeline",
                            "dag_id": from_n.get("name", from_fqn),
                            "pipeline_fqn": from_fqn,
                        })
                    if trigger is None:
                        trigger = {"type": "dataset", "uri": f"om://{from_fqn}"}
                else:
                    ups.append(from_fqn)

            # Cạnh có gắn pipelineDetails (OpenMetadata lineage edge metadata)
            p_details = edge.get("pipeline") or (edge.get("lineageDetails") or {}).get("pipeline")
            if isinstance(p_details, dict) and to_id == entity_id:
                pfqn = p_details.get("fullyQualifiedName") or p_details.get("name") or ""
                if pfqn and pfqn not in seen_jobs:
                    seen_jobs.add(pfqn)
                    load_jobs.append({
                        "system": "airflow" if "airflow" in pfqn.lower() else "pipeline",
                        "dag_id": p_details.get("name", pfqn),
                        "pipeline_fqn": pfqn,
                    })
                    if trigger is None:
                        trigger = {"type": "dataset", "uri": f"om://{pfqn}"}

        return {
            "upstream": sorted(set(ups)),
            "load_jobs": load_jobs,
            "trigger": trigger,
        }

    def fetch_test_cases(self, table_fqn):
        """Lấy toàn bộ test case gắn với bảng (hoặc các cột của bảng) qua entityLink dùng FQN."""
        qs = {"entityLink": f"<#E::table::{table_fqn}>", "includeAllTests": "true", "fields": "testDefinition,testSuite"}
        return self._paginate(api_path("test_cases_list"), qs, page_size=100)

    def sync_to_config_store(self, store, database_schema=None):
        """Đồng bộ bảng từ OpenMetadata vào cfg_tables; giữ nguyên 5 tiêu chí Tier từ custom property (CON-05)."""
        tables = self.fetch_tables_metadata(database_schema=database_schema)
        synced = 0
        for t in tables:
            lin = self.fetch_upstream_lineage(t["fqn"], upstream_depth=1)
            ext = t.get("extension") or {}
            # CON-05: không suy diễn regulator=1 từ Tier 1 và không gán cứng core=0; thiếu thì để None/0 an toàn hoặc trống
            row = {
                "table_name": t["table_name"],
                "tier_override": t["tier_override"],
                "tier_override_reason": "Đồng bộ nhãn Tier từ OpenMetadata" if t["tier_override"] else "",
                "owner": t["owner"],
                "upstream": "|".join(lin["upstream"]),
            }
            for field_name, prop_key in (
                ("c_downstream_user", "dq_c_downstream_user"),
                ("c_data_type", "dq_c_data_type"),
                ("c_deadline", "dq_c_deadline"),
                ("c_downstream_count", "dq_c_downstream_count"),
                ("c_usage", "dq_c_usage"),
                ("regulator", "dq_regulator"),
                ("core", "dq_core"),
            ):
                if prop_key in ext and ext[prop_key] is not None:
                    row[field_name] = int(ext[prop_key])
            store.upsert_table(row, actor="openmetadata_sync")
            synced += 1
        return {"synced_tables": synced, "tables": tables}

    # --- 4 thao tác chuẩn của CatalogAdapter ---
    def create_or_update_monitor(self, spec):
        fqn = _identifier(spec.get("asset_fqn") or spec.get("fullyQualifiedName"),
                          "asset_fqn", qualified=True)
        definition = _identifier(spec.get("test_definition_fqn"), "test_definition_fqn")
        return self._req("PUT", api_path("test_cases_upsert"), {
            "name": _identifier(spec.get("monitor_id"), "monitor_id"),
            "testDefinition": definition,
            "description": f"dq_ew {spec.get('met_id', '')} ({spec.get('method', '')})",
            "entityLink": f"<#E::table::{fqn}>",
        })

    def delete_monitor(self, monitor_id):
        return self._req("DELETE", api_path("test_case_by_name", name=monitor_id))

    def suggest_monitors(self, table_name, tier, schema=None, **opts):
        dummy = catalog.LocalCatalogAdapter(ROOT / "dq_ew")
        return dummy.suggest_monitors(table_name, tier, schema=schema, **opts)

    def request_recompute(self, table_name, reason="openmetadata_event"):
        self.recompute_queue.setdefault(table_name, []).append(reason)
        return len(self.recompute_queue)


def _param_map(tc):
    out = {}
    for p in tc.get("parameterValues") or []:
        if p.get("name"):
            out[p["name"]] = p.get("value")
    return out


def _col_from_entity_link(link):
    # <#E::table::fqn::columns::col_name>
    marker = "::columns::"
    if marker in (link or ""):
        return link.split(marker, 1)[1].rstrip(">")
    return ""


def _parse_test_case(tc):
    tdef = tc.get("testDefinition") or {}
    dname = str(tdef.get("fullyQualifiedName") or tdef.get("name") or tc.get("testDefinitionName") or "").lower()
    params = _param_map(tc)
    col = _col_from_entity_link(tc.get("entityLink", ""))
    rid = tc.get("name") or tc.get("id") or "tc"

    if "recon" in dname or ("source_expr" in params and "target_expr" in params):
        return "recon", {
            "recon_id": rid,
            "source_connection_id": str(params.get("source_connection_id") or ""),
            "source_table": str(params.get("source_table") or ""),
            "source_expr": str(params.get("source_expr") or params.get("sqlExpression") or ""),
            "target_expr": str(params.get("target_expr") or ""),
            "tolerance": float(params.get("tolerance") or 0),
        }

    rule = {"rule_id": rid, "column": col}
    if "regex" in dname or "regex" in params:
        rule["kind"] = "regex"
        rule["pattern"] = str(params.get("regex") or params.get("pattern") or "")
    elif "inset" in dname or "in_set" in dname or "allowedValues" in params:
        vals = params.get("allowedValues") or params.get("values") or []
        if isinstance(vals, str):
            try:
                vals = json.loads(vals)
            except Exception:
                vals = [v.strip() for v in vals.split(",") if v.strip()]
        rule["kind"] = "in_set"
        rule["values"] = list(vals)
    elif "between" in dname or "range" in dname or ("minValue" in params or "maxValue" in params):
        rule["kind"] = "range"
        if params.get("minValue") is not None:
            rule["min"] = float(params["minValue"])
        if params.get("maxValue") is not None:
            rule["max"] = float(params["maxValue"])
    elif "reference" in dname:
        rule["kind"] = "reference"
        rule["table"] = str(params.get("table") or "")
        rule["ref_column"] = str(params.get("ref_column") or "")
        if params.get("where"):
            rule["where"] = str(params["where"])
    else:
        rule["kind"] = "expression"
        if params.get("sqlExpression"):
            rule["sql"] = str(params["sqlExpression"])
        elif params.get("expression"):
            rule["expression"] = str(params["expression"])
    return "rule", rule


class OpenMetadataAssetSpecSource(asset_spec.AssetSpecSource):
    """Đọc và dựng đặc tả tài sản chuẩn (Mục 3.1 DAC_TA_DAU_VAO_THU_METRIC.md) từ OpenMetadata."""

    def __init__(self, adapter, database_schema=None, service_conn_map=None, schema=None):
        self.adapter = adapter
        self.database_schema = database_schema
        self.service_conn_map = dict(service_conn_map or {})
        self.schema = schema if schema is not None else asset_spec.load_schema()

    def _resolve_segment_ref(self, ref_fqn):
        if not ref_fqn:
            return None
        try:
            ref_tbl = self.adapter.fetch_table_raw(ref_fqn, fields="columns,tags")
        except Exception:
            return None
        for col in ref_tbl.get("columns") or []:
            tags = [t.get("tagFQN", "") for t in (col.get("tags") or [])]
            if "DQ.SegmentRef" in tags:
                return {"type": "reference", "table": ref_fqn, "column": col["name"]}
        return {"type": "reference", "table": ref_fqn}

    def build_record(self, item):
        fqn = str(item.get("fullyQualifiedName") or item["name"])
        tname = str(item.get("name") or fqn.split(".")[-1])
        ts = asset_spec.now_iso()
        ver = str(item.get("version") or "0.1")
        prov = {}

        def track(fld, src, ref=""):
            prov[fld] = {"source": src, "version": ver, "synced_at": ts}
            if ref:
                prov[fld]["ref"] = ref

        # 1. Định danh & kết nối từ entity gốc / Database Service
        svc_name = str((item.get("service") or {}).get("name") or "")
        conn_id = self.service_conn_map.get(svc_name) or svc_name or "om_default"
        db_schema_name = str((item.get("databaseSchema") or {}).get("name") or "")
        if not db_schema_name and len(fqn.split(".")) >= 2:
            db_schema_name = fqn.split(".")[-2]

        ext = dict(item.get("extension") or {})
        scan_mode = str(ext.get("dq_scan_mode") or "incremental")

        spec = {
            "asset_fqn": fqn,
            "table_name": tname,
            "connection_id": conn_id,
            "scan_mode": scan_mode,
            "timezone": str(ext.get("dq_timezone") or "+07:00"),
        }
        if db_schema_name:
            spec["schema"] = db_schema_name
            track("schema", "native")
        track("asset_fqn", "native")
        track("table_name", "native")
        track("connection_id", "native" if svc_name else "default")
        track("scan_mode", "custom_property" if "dq_scan_mode" in ext else "default", "dq_scan_mode" if "dq_scan_mode" in ext else "")
        track("timezone", "custom_property" if "dq_timezone" in ext else "default")

        # Owner & Tier
        owners = item.get("owners") or []
        owner = owners[0].get("name", "") if owners else (item.get("owner") or {}).get("name", "")
        if owner:
            spec["owner"] = owner
            track("owner", "native")
        tier = self.adapter._extract_tier(item.get("tags"))
        if tier is not None:
            spec["tier_override"] = str(tier)
            track("tier_override", "tag", f"Tier.Tier{tier}")

        # 2. Cột & vai trò từ tag DQ.* / PII.* / ràng buộc native
        pk_cols = set()
        for con in item.get("tableConstraints") or []:
            ctype = str(con.get("constraintType") or "").upper()
            if ctype in ("PRIMARY_KEY", "UNIQUE"):
                pk_cols.update(con.get("columns") or [])

        cols_schema = {}
        key_cols, req_cols, seg_cols, num_cols, cat_cols, pii_cols = [], [], [], [], [], []
        period_col = ""
        ev_col, cr_col, up_col = "", "", ""

        for col in item.get("columns") or []:
            cname = col["name"]
            cols_schema[cname] = col.get("dataTypeDisplay") or col.get("dataType") or "VARCHAR"
            tags = [t.get("tagFQN", "") for t in (col.get("tags") or [])]

            if any(t.startswith("PII.") for t in tags):
                pii_cols.append(cname)
            if cname in pk_cols or "DQ.Key" in tags:
                key_cols.append(cname)
            if "DQ.Required" in tags or str(col.get("constraint") or "").upper() == "NOT_NULL":
                req_cols.append(cname)
            if "DQ.Period" in tags and not period_col:
                period_col = cname
            if "DQ.EventTime" in tags and not ev_col:
                ev_col = cname
            if "DQ.CreatedTime" in tags and not cr_col:
                cr_col = cname
            if "DQ.UpdatedTime" in tags and not up_col:
                up_col = cname
            if "DQ.Segment" in tags:
                seg_cols.append({"column": cname})
            if "DQ.Numeric" in tags:
                num_cols.append(cname)
            if "DQ.Category" in tags:
                cat_cols.append(cname)

        if cols_schema:
            spec["columns_schema"] = cols_schema
            track("columns_schema", "native")
        if period_col:
            spec["period"] = {"column": period_col}
            if ext.get("dq_period_grain"):
                spec["period"]["grain"] = str(ext["dq_period_grain"])
            if ext.get("dq_period_format"):
                spec["period"]["format"] = str(ext["dq_period_format"])
            track("period", "tag", "DQ.Period")
        if ev_col:
            spec["event_time_column"] = ev_col
            track("event_time_column", "tag", "DQ.EventTime")
        if cr_col:
            spec["created_time_column"] = cr_col
            track("created_time_column", "tag", "DQ.CreatedTime")
        if up_col:
            spec["updated_time_column"] = up_col
            track("updated_time_column", "tag", "DQ.UpdatedTime")
        if key_cols:
            spec["key_columns"] = key_cols
            track("key_columns", "tag" if any("DQ.Key" in [t.get("tagFQN", "") for t in (c.get("tags") or [])] for c in item.get("columns", [])) else "native")
        if req_cols:
            spec["required_columns"] = req_cols
            track("required_columns", "tag" if any("DQ.Required" in [t.get("tagFQN", "") for t in (c.get("tags") or [])] for c in item.get("columns", [])) else "native")
        if seg_cols:
            exp_seg_prop = ext.get("dq_expected_segments")
            if exp_seg_prop:
                ref_fqn = exp_seg_prop.get("fullyQualifiedName") if isinstance(exp_seg_prop, dict) else str(exp_seg_prop)
                exp_obj = self._resolve_segment_ref(ref_fqn)
                if exp_obj:
                    seg_cols[0]["expected"] = exp_obj
            spec["segment_columns"] = seg_cols
            track("segment_columns", "tag", "DQ.Segment")
        if num_cols:
            spec["numeric_columns"] = num_cols
            track("numeric_columns", "tag", "DQ.Numeric")
        if cat_cols:
            spec["category_columns"] = cat_cols
            track("category_columns", "tag", "DQ.Category")
        if pii_cols:
            spec["pii_columns"] = pii_cols
            track("pii_columns", "tag", "PII.*")

        # 3. Custom properties còn lại của Table
        tier_criteria = {}
        for prop_key, (spec_path, typ) in OM_PROPERTY_MAP.items():
            if prop_key not in ext or ext[prop_key] is None or prop_key in ("dq_scan_mode", "dq_timezone", "dq_period_grain", "dq_period_format"):
                continue
            raw_v = ext[prop_key]
            val = json.loads(raw_v) if (typ == "json" and isinstance(raw_v, str)) else typ(raw_v)
            if spec_path.startswith("tier_criteria."):
                ck = spec_path.split(".", 1)[1]
                tier_criteria[ck] = val
            else:
                spec[spec_path] = val
                track(spec_path, "custom_property", prop_key)
        if tier_criteria:
            spec["tier_criteria"] = tier_criteria
            track("tier_criteria", "custom_property")

        # 4. Lineage & Pipeline
        try:
            lin = self.adapter.fetch_upstream_lineage(fqn, upstream_depth=3)
        except Exception:
            lin = {"upstream": [], "load_jobs": [], "trigger": None}
        if lin["upstream"]:
            spec["upstream"] = lin["upstream"]
            track("upstream", "native")
        if lin["load_jobs"]:
            spec["load_jobs"] = lin["load_jobs"]
            track("load_jobs", "pipeline")
        if lin["trigger"]:
            spec["trigger"] = lin["trigger"]
            track("trigger", "pipeline")

        # 5. Test Cases -> rules / recon
        try:
            tcs = self.adapter.fetch_test_cases(fqn)
        except Exception:
            tcs = []
        rules, recon = [], []
        for tc in tcs:
            kind_group, obj = _parse_test_case(tc)
            if kind_group == "recon":
                recon.append(obj)
            else:
                rules.append(obj)
        if rules:
            spec["rules"] = rules
            track("rules", "test_case")
        if recon:
            spec["recon"] = recon
            track("recon", "test_case")

        errs = asset_spec.validate_asset_spec(spec, self.schema)
        return asset_spec.AssetSpecRecord(
            asset_fqn=fqn,
            table_name=tname,
            spec=spec,
            provenance=prov,
            source="openmetadata",
            source_version=ver,
            synced_at=ts,
            valid=(len(errs) == 0),
            errors=errs,
            status="active",
        )

    def list_specs(self):
        raw_items = self.adapter.fetch_tables_raw(database_schema=self.database_schema)
        return [self.build_record(item) for item in raw_items]

    def get_spec(self, asset_fqn):
        item = self.adapter.fetch_table_raw(asset_fqn)
        return self.build_record(item)


class OpenMetadataAssetSync:
    """Đồng bộ toàn bộ (đối soát hằng ngày) và đồng bộ từng entity (webhook event) từ OpenMetadata vào cfg_assets."""

    def __init__(self, spec_source, store):
        self.spec_source = spec_source
        self.store = store

    def sync_full(self, actor="openmetadata_sync"):
        return self.store.sync_assets_from_source(self.spec_source, source_name="openmetadata", actor=actor)

    def sync_entity(self, fqn, actor="openmetadata_event"):
        try:
            rec = self.spec_source.get_spec(fqn)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                self.store.mark_asset_missing(fqn, actor=actor)
                return {"action": "marked_missing", "asset_fqn": fqn}
            raise
        if rec is None:
            self.store.mark_asset_missing(fqn, actor=actor)
            return {"action": "marked_missing", "asset_fqn": fqn}
        saved = self.store.sync_upsert_asset(rec, actor=actor)
        return {"action": "upserted", "asset_fqn": fqn, "valid": saved["valid"]}

    def handle_webhook_event(self, payload, actor="openmetadata_webhook"):
        """Xử lý payload sự kiện từ Event Subscription của OpenMetadata (Table / TestCase / Tag)."""
        ev_type = str(payload.get("eventType") or "").lower()
        entity = payload.get("entity") or {}
        fqn = (
            payload.get("entityFullyQualifiedName")
            or entity.get("fullyQualifiedName")
            or payload.get("fqn")
            or ""
        )
        # Nếu sự kiện thuộc TestCase gắn trên cột/bảng: rút FQN bảng từ entityLink
        if not fqn and entity.get("entityLink"):
            link = str(entity["entityLink"])
            if link.startswith("<#E::table::"):
                body = link[len("<#E::table::"):].rstrip(">")
                fqn = body.split("::columns::", 1)[0]
        if not fqn:
            return {"action": "ignored", "reason": "missing_entity_fqn"}

        if ev_type in ("entitydeleted", "entitysoftdeleted") or entity.get("deleted") is True:
            self.store.mark_asset_missing(fqn, actor=actor)
            return {"action": "marked_missing", "asset_fqn": fqn}

        return self.sync_entity(fqn, actor=actor)
