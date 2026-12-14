"""OpenMetadataAdapter — Triển khai lớp tích hợp chung (CatalogAdapter) cho OpenMetadata trên Datamind.

Kết nối tới: https://dgna-dev-om.aequitas.dev/api/v1 (biến môi trường OM_BASE_URL, OM_JWT_TOKEN).
Thuần Python stdlib (urllib.request), không cần SDK nặng:
- Đồng bộ danh mục bảng, owner, Tier tag (Tier.Tier1..4), PII tag (MET-27) và upstream lineage.
- Tự động sinh gợi ý monitor theo Tier (kế thừa logic chuẩn của LocalCatalogAdapter).
- Đẩy kết quả sự cố / cảnh báo ngược lại OpenMetadata.
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dq_ew"))

import catalog


class OpenMetadataAdapter(catalog.CatalogAdapter):
    def __init__(self, base_url=None, jwt_token=None, timeout=15):
        self.base_url = (base_url or os.environ.get("OM_BASE_URL", "https://dgna-dev-om.aequitas.dev")).rstrip("/")
        self.jwt_token = jwt_token or os.environ.get("OM_JWT_TOKEN", "")
        self.timeout = timeout
        self.recompute_queue = {}

    def _req(self, method, path, body=None):
        url = f"{self.base_url}/api/v1{path}"
        headers = {"Accept": "application/json"}
        if self.jwt_token:
            headers["Authorization"] = f"Bearer {self.jwt_token}"
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}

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
        """MET-27: đếm cột nghi chứa dữ liệu cá nhân (theo tên chuẩn VN) nhưng chưa gắn tag PII.*."""
        pii_hints = ("so_dinh_danh", "so_dinhdanh", "cccd", "cmnd", "so_dien_thoai", "ho_ten", "dia_chi", "email")
        untagged = 0
        for col in columns or []:
            cname = (col.get("name") or "").lower()
            if any(h in cname for h in pii_hints):
                tags = [t.get("tagFQN", "") for t in (col.get("tags") or [])]
                if not any(tg.startswith("PII.") for tg in tags):
                    untagged += 1
        return untagged

    def fetch_tables_metadata(self, database_schema=None, limit=200):
        """Lấy danh sách bảng kèm owner, Tier, cột, PII untagged từ OpenMetadata."""
        qs = {"fields": "owners,tags,columns", "limit": str(limit)}
        if database_schema:
            qs["databaseSchema"] = database_schema
        res = self._req("GET", f"/tables?{urllib.parse.urlencode(qs)}")
        tables = []
        for item in res.get("data", []):
            owners = item.get("owners") or []
            owner = owners[0].get("name", "") if owners else (item.get("owner") or {}).get("name", "")
            tier = self._extract_tier(item.get("tags"))
            cols = {c["name"]: c.get("dataTypeDisplay", c.get("dataType", "VARCHAR")) for c in item.get("columns", [])}
            tables.append({
                "table_name": item["name"],
                "fqn": item.get("fullyQualifiedName", item["name"]),
                "owner": owner,
                "tier_override": str(tier) if tier else "",
                "schema": cols,
                "pii_untagged_count": self._count_untagged_pii(item.get("columns")),
                "missing_owner": 0 if owner else 1,
            })
        return tables

    def fetch_upstream_lineage(self, table_fqn):
        """Lấy danh sách tên bảng upstream trực tiếp từ OpenMetadata Lineage API."""
        enc = urllib.parse.quote(table_fqn, safe="")
        res = self._req("GET", f"/lineage/table/name/{enc}?upstreamDepth=1&downstreamDepth=0")
        nodes = {n["id"]: n.get("name", "") for n in res.get("nodes", [])}
        entity_id = (res.get("entity") or {}).get("id")
        ups = []
        for edge in res.get("upstreamEdges", []):
            if edge.get("toEntity") == entity_id and edge.get("fromEntity") in nodes:
                ups.append(nodes[edge["fromEntity"]])
        return sorted(set(ups))

    def sync_to_config_store(self, store, database_schema=None):
        """Đồng bộ toàn bộ bảng + lineage + owner + Tier từ OpenMetadata về config.db / PostgreSQL."""
        tables = self.fetch_tables_metadata(database_schema=database_schema)
        synced = 0
        for t in tables:
            ups = self.fetch_upstream_lineage(t["fqn"])
            store.upsert_table({
                "table_name": t["table_name"],
                "tier_override": t["tier_override"],
                "owner": t["owner"],
                "upstream": "|".join(ups),
                "regulator": 1 if t["tier_override"] == "1" else 0,
                "core": 0,
            }, actor="openmetadata_sync")
            synced += 1
        return {"synced_tables": synced, "tables": tables}

    # --- Triển khai 4 thao tác chuẩn của CatalogAdapter ---
    def create_or_update_monitor(self, spec):
        return self._req("PUT", "/dataQuality/testCases", {
            "name": spec["monitor_id"],
            "description": f"dq_ew {spec.get('met_id', '')} ({spec.get('method', '')})",
            "entityLink": f"<#E::table::{spec['table_name']}>",
        })

    def delete_monitor(self, monitor_id):
        enc = urllib.parse.quote(monitor_id, safe="")
        return self._req("DELETE", f"/dataQuality/testCases/name/{enc}")

    def suggest_monitors(self, table_name, tier, schema=None, **opts):
        dummy = catalog.LocalCatalogAdapter(ROOT / "dq_ew")
        return dummy.suggest_monitors(table_name, tier, schema=schema, **opts)

    def request_recompute(self, table_name, reason="openmetadata_event"):
        self.recompute_queue.setdefault(table_name, []).append(reason)
        return len(self.recompute_queue)
