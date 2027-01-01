"""SP-21 — Tổ chức, danh mục, quyền sở hữu và điểm quyết định quyền hiệu lực theo OpenMetadata.

Nguyên tắc bắt buộc (AGENTS.md R-01..R-30):
- Chỉ dùng thư viện chuẩn Python 3.11+.
- Không phát minh endpoint OpenMetadata ngoài OM_API_PATHS (openmetadata_adapter.py).
- Q-26 giữ trạng thái OPEN_UNDECIDED; vai trò chưa ánh xạ -> NoAccess / DEFAULT_DENY.
- Không dùng quyền bot đồng bộ để thay thế quyền hiệu lực của người dùng.
- BusinessUnit != Tenant != Domain (tenant_isolation_supported = False).
- Không mở quyền đọc hàng dữ liệu thô (RAW_ROW_ACCESS_FORBIDDEN).
"""
from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
import threading
import time
import uuid
from typing import Any

import om_spm05_iam as spm05_iam

TZ_VN = timezone(timedelta(hours=7))

TEAM_TYPE_RANK = {
    "Organization": 0,
    "BusinessUnit": 1,
    "Division": 2,
    "Department": 3,
    "Group": 4,
}

# Ánh xạ tạm thời theo hợp đồng (Q-26 vẫn CHƯA CHỐT — không tự nâng quyền cho vai trò lạ)
PROVISIONAL_OM_ROLE_MAP = {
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

# 5 nhóm thao tác chuẩn SP-21.3 <-> action EW
ACTION_GROUPS = {
    "view_metadata": frozenset({"view_workspace", "view_asset", "view_monitors", "view_governance"}),
    "view_aggregates": frozenset({"view_data_health", "view_incidents", "view_kpi_reports", "view_audit", "use_ai_advisor"}),
    "configure_monitor": frozenset({"configure_monitor", "activate_monitor", "register_table"}),
    "handle_incident": frozenset({
        "claim_incident", "assign_incident", "transfer_team", "propose_plan", "simulate_plan",
        "remeasure_incident", "verify_recovery", "close_incident", "manage_exceptions", "confirm_tier",
    }),
    "execute_action": frozenset({"approve_plan", "reject_plan", "execute_plan", "manage_sync", "manage_governance", "reset_demo"}),
}

ACTION_TO_OM_OPS = {
    "view_workspace": ("ViewBasic",),
    "view_asset": ("ViewBasic",),
    "view_monitors": ("ViewBasic",),
    "view_governance": ("ViewBasic",),
    "view_data_health": ("ViewBasic", "ViewDataProfile"),
    "view_incidents": ("ViewBasic", "ViewTests"),
    "view_kpi_reports": ("ViewBasic", "ViewTests"),
    "view_audit": ("ViewBasic",),
    "use_ai_advisor": ("ViewBasic", "ViewTests"),
    "configure_monitor": ("ViewBasic", "ViewTests"),
    "activate_monitor": ("ViewBasic", "ViewTests"),
    "register_table": ("ViewBasic", "ViewTests"),
    "claim_incident": ("ViewBasic", "ViewTests"),
    "assign_incident": ("ViewBasic", "ViewTests"),
    "transfer_team": ("ViewBasic", "ViewTests"),
    "propose_plan": ("ViewBasic", "ViewTests"),
    "simulate_plan": ("ViewBasic", "ViewTests"),
    "remeasure_incident": ("ViewBasic", "ViewTests"),
    "verify_recovery": ("ViewBasic", "ViewTests"),
    "close_incident": ("ViewBasic", "ViewTests"),
    "manage_exceptions": ("ViewBasic", "ViewTests"),
    "confirm_tier": ("ViewBasic", "ViewTests"),
    "approve_plan": ("ViewBasic", "ViewTests"),
    "reject_plan": ("ViewBasic", "ViewTests"),
    "execute_plan": ("ViewBasic", "ViewTests"),
    "manage_sync": ("ViewBasic", "EditAll"),
    "manage_governance": ("ViewBasic", "EditAll"),
    "reset_demo": ("ViewBasic", "EditAll"),
}

RAW_ROW_FORBIDDEN_ACTIONS = frozenset({
    "view_raw_rows", "query_raw_sample", "ViewSampleData", "read_row_data", "export_raw_rows",
})

SP21_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sp21_om_team (
    team_pk TEXT PRIMARY KEY,
    om_instance TEXT NOT NULL DEFAULT 'default',
    om_team_id TEXT NOT NULL,
    team_name TEXT NOT NULL,
    fqn TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    team_type TEXT NOT NULL,
    parent_om_team_ids_json TEXT NOT NULL DEFAULT '[]',
    primary_parent_om_team_id TEXT,
    default_roles_json TEXT NOT NULL DEFAULT '[]',
    domains_json TEXT NOT NULL DEFAULT '[]',
    deleted INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    tree_status TEXT NOT NULL DEFAULT 'VALID',
    tree_error TEXT NOT NULL DEFAULT '',
    om_version TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'OPENMETADATA_REST',
    synced_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (om_instance, om_team_id)
);
CREATE TABLE IF NOT EXISTS sp21_om_user_membership (
    membership_pk TEXT PRIMARY KEY,
    om_instance TEXT NOT NULL DEFAULT 'default',
    om_user_id TEXT NOT NULL,
    user_name TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    user_active INTEGER NOT NULL DEFAULT 1,
    user_deleted INTEGER NOT NULL DEFAULT 0,
    om_team_id TEXT NOT NULL DEFAULT '',
    membership_type TEXT NOT NULL,
    via_om_team_id TEXT NOT NULL DEFAULT '',
    om_roles_json TEXT NOT NULL DEFAULT '[]',
    domains_json TEXT NOT NULL DEFAULT '[]',
    is_admin INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    source TEXT NOT NULL DEFAULT 'OPENMETADATA_REST',
    om_version TEXT NOT NULL DEFAULT '',
    synced_at TEXT NOT NULL,
    sync_status TEXT NOT NULL DEFAULT 'ACTIVE',
    UNIQUE (om_instance, om_user_id, om_team_id, membership_type, via_om_team_id)
);
CREATE TABLE IF NOT EXISTS sp21_om_sync_snapshot (
    snapshot_id TEXT PRIMARY KEY,
    om_instance TEXT NOT NULL,
    om_version TEXT NOT NULL,
    contract_profile TEXT NOT NULL,
    sync_mode TEXT NOT NULL,
    status TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 0,
    sync_cursor_ms INTEGER,
    pages_fetched INTEGER NOT NULL DEFAULT 0,
    counts_json TEXT NOT NULL DEFAULT '{}',
    unsupported_capabilities_json TEXT NOT NULL DEFAULT '[]',
    error_code TEXT NOT NULL DEFAULT '',
    error_detail TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    published_at TEXT,
    expires_at_ms INTEGER,
    created_by TEXT NOT NULL DEFAULT 'system'
);
CREATE TABLE IF NOT EXISTS sp21_om_asset_catalog (
    asset_id TEXT PRIMARY KEY,
    om_instance TEXT NOT NULL,
    om_entity_id TEXT NOT NULL,
    om_entity_type TEXT NOT NULL,
    fqn TEXT NOT NULL,
    previous_fqns_json TEXT NOT NULL DEFAULT '[]',
    name TEXT NOT NULL,
    service_name TEXT NOT NULL DEFAULT '',
    service_type TEXT NOT NULL DEFAULT '',
    database_name TEXT NOT NULL DEFAULT '',
    schema_name TEXT NOT NULL DEFAULT '',
    columns_json TEXT NOT NULL DEFAULT '[]',
    domains_json TEXT NOT NULL DEFAULT '[]',
    primary_domain TEXT NOT NULL DEFAULT '',
    domain_status TEXT NOT NULL DEFAULT 'MISSING_DOMAIN',
    data_products_json TEXT NOT NULL DEFAULT '[]',
    owners_json TEXT NOT NULL DEFAULT '[]',
    owner_status TEXT NOT NULL DEFAULT 'MISSING_OWNER',
    owner_policy_note TEXT NOT NULL DEFAULT '',
    tier INTEGER,
    tags_json TEXT NOT NULL DEFAULT '[]',
    extension_json TEXT NOT NULL DEFAULT '{}',
    om_updated_at_ms INTEGER,
    catalog_status TEXT NOT NULL DEFAULT 'ACTIVE',
    deleted_at TEXT,
    snapshot_id TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'OPENMETADATA_REST',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (om_instance, om_entity_type, om_entity_id)
);
CREATE TABLE IF NOT EXISTS sp21_om_policy_rule (
    rule_id TEXT PRIMARY KEY,
    policy_version TEXT NOT NULL DEFAULT 'sp21-v1',
    policy_id TEXT NOT NULL,
    policy_name TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'SIMULATED_OFFLINE',
    subject_type TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    grant_origin TEXT NOT NULL DEFAULT 'DIRECT',
    grant_via_json TEXT NOT NULL DEFAULT '[]',
    resource_type TEXT NOT NULL DEFAULT 'all',
    resource_scope_type TEXT NOT NULL,
    resource_scope_id TEXT NOT NULL,
    om_operations_json TEXT NOT NULL DEFAULT '[]',
    ew_actions_json TEXT NOT NULL DEFAULT '[]',
    effect TEXT NOT NULL,
    condition_expr TEXT NOT NULL DEFAULT '',
    condition_supported INTEGER NOT NULL DEFAULT 1,
    expires_at_ms INTEGER,
    synced_at_ms INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    om_instance TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS sp21_sp20_limit_backup (
    backup_id TEXT PRIMARY KEY,
    migration_batch_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    legacy_meta_key TEXT NOT NULL,
    unit TEXT NOT NULL,
    group_code TEXT NOT NULL,
    denied_json TEXT NOT NULL DEFAULT '[]',
    expanded_denied_json TEXT NOT NULL DEFAULT '[]',
    sp20_version INTEGER NOT NULL DEFAULT 0,
    raw_payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'BACKED_UP',
    production_mode INTEGER NOT NULL DEFAULT 0,
    migrated_by TEXT NOT NULL,
    backed_up_at TEXT NOT NULL,
    rolled_back_at TEXT,
    UNIQUE (migration_batch_id, user_id)
);
CREATE TABLE IF NOT EXISTS sp21_asset_id_migration_map (
    new_asset_id TEXT PRIMARY KEY,
    old_asset_id TEXT NOT NULL,
    om_instance TEXT NOT NULL,
    om_entity_type TEXT NOT NULL,
    om_entity_id TEXT NOT NULL,
    migrated_at TEXT NOT NULL
);
"""


def canonical_asset_id(om_instance: str, entity_type: str, om_entity_id: str) -> str:
    """SP-21.1 (F-106): Định danh tài sản chuẩn hóa duy nhất theo (om_instance, entity_type, om_entity_id)."""
    inst = str(om_instance or "default").strip()
    etype = str(entity_type or "").strip().lower()
    eid = str(om_entity_id or "").strip()
    if not inst or not etype or not eid:
        raise ValueError("canonical_asset_id yêu cầu đủ om_instance, entity_type và om_entity_id")
    return f"{inst}:{etype}:{eid}"


def parse_canonical_asset_id(asset_id: str | None) -> tuple[str, str, str] | None:
    """SP-21.2 (F-109/F-112): Phân tích khóa 3 phần (om_instance, entity_type, om_entity_id); trả None nếu không phải khóa chuẩn."""
    s = str(asset_id or "").strip()
    parts = s.split(":", 2)
    if len(parts) == 3 and all(p.strip() for p in parts):
        return parts[0].strip(), parts[1].strip().lower(), parts[2].strip()
    return None


def extract_domain_set(domains: Any = None, domain: str | None = None) -> list[str]:
    """SP-21.1 (F-105): Chuẩn hóa tập domain duy nhất, đã sắp xếp (bất biến theo thứ tự đầu vào)."""
    out: set[str] = set()
    if isinstance(domains, (list, tuple, set)):
        for item in domains:
            if isinstance(item, dict):
                val = str(item.get("name") or item.get("id") or "").strip().lower()
            else:
                val = str(item or "").strip().lower()
            if val:
                out.add(val)
    elif isinstance(domains, str) and domains.strip():
        out.add(domains.strip().lower())
    if domain is not None and str(domain).strip():
        out.add(str(domain).strip().lower())
    return sorted(out)


def _now_iso() -> str:
    return datetime.now(TZ_VN).isoformat(timespec="seconds")


def _now_ms() -> int:
    return int(time.time() * 1000)


def detect_contract_profile(version_str: str) -> str:
    raw = str(version_str or "").strip()
    m = re.match(r"^v?(\d+)\.(\d+)", raw)
    if not m:
        return "unknown"
    major, minor = int(m.group(1)), int(m.group(2))
    if major >= 2:
        return "om_2_1"
    if major == 1 and minor >= 5:
        return "om_1_5"
    return "om_1_5" if major == 1 else "unknown"


def _normalize_domain_refs(entity: dict[str, Any], profile: str) -> tuple[list[dict[str, str]], str]:
    """Chuẩn hóa domain đơn (1.5) hoặc domains[] đa miền (2.1+) mà không mất tham chiếu hay suy diễn."""
    refs: list[dict[str, str]] = []
    seen: set[str] = set()
    raw_list = entity.get("domains") if isinstance(entity.get("domains"), list) else []
    raw_single = entity.get("domain") if isinstance(entity.get("domain"), dict) else None
    src_label = "domains_list" if raw_list else ("single_domain" if raw_single else "missing")
    for item in (raw_list or ([raw_single] if raw_single else [])):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("id") or "").strip().lower()
        if not name or name in seen:
            continue
        seen.add(name)
        refs.append({
            "id": str(item.get("id") or name),
            "name": name,
            "fqn": str(item.get("fullyQualifiedName") or item.get("fqn") or name),
            "source": src_label,
        })
    if not refs:
        return [], "MISSING_DOMAIN"
    return refs, ("MULTI_DOMAIN" if len(refs) > 1 else "DIRECT")


def _normalize_owners_list(entity: dict[str, Any], active_users: dict[str, dict[str, Any]], active_teams: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], str, str]:
    raw_owners = entity.get("owners") if isinstance(entity.get("owners"), list) else []
    if not raw_owners and isinstance(entity.get("owner"), dict):
        raw_owners = [entity["owner"]]
    norm: list[dict[str, Any]] = []
    active_cnt = 0
    user_cnt = 0
    team_cnt = 0
    for o in raw_owners:
        if not isinstance(o, dict):
            continue
        oid = str(o.get("id") or o.get("name") or "").strip()
        oname = str(o.get("name") or oid).strip()
        otype = str(o.get("type") or "user").strip().lower()
        if not oid and not oname:
            continue
        if otype == "team":
            team_cnt += 1
            tinfo = active_teams.get(oid) or active_teams.get(oname)
            is_act = bool(tinfo and tinfo.get("active", True)) if active_teams else True
            ttype = str((tinfo or {}).get("team_type") or o.get("teamType") or "")
        else:
            user_cnt += 1
            uinfo = active_users.get(oid) or active_users.get(oname)
            if uinfo is not None:
                is_act = bool(uinfo.get("active", True)) and not bool(uinfo.get("deleted", False))
            else:
                is_act = bool(o.get("isActive", True)) and not bool(o.get("deleted", False))
            ttype = ""
        if is_act:
            active_cnt += 1
        norm.append({
            "id": oid,
            "name": oname,
            "type": otype,
            "team_type": ttype,
            "fqn": str(o.get("fullyQualifiedName") or oname),
            "active": is_act,
            "source": "owners_list" if entity.get("owners") is not None else "legacy_owner",
        })
    if not norm:
        return [], "MISSING_OWNER", ""
    if active_cnt == 0:
        return norm, "INACTIVE_OWNER_ONLY", "Chỉ còn owner ngừng hoạt động/bị xóa — không tự gán theo domain."
    if user_cnt > 0 and team_cnt > 0 and len(norm) > 1:
        # Still record MULTI_OWNER_ACTIVE when both active, with explicit note about unverified combo rule on remote OM
        return norm, "MULTI_OWNER_ACTIVE", "Tổ hợp nhiều loại owner (User + Team) — cần xác minh Data Asset Rules trên phiên bản OM thực tế."
    if active_cnt > 1:
        return norm, "MULTI_OWNER_ACTIVE", ""
    return norm, "ACTIVE_OWNER", ""


def _parse_tier_nullable(tags: list[dict[str, Any]] | None) -> int | None:
    for t in tags or []:
        if not isinstance(t, dict):
            continue
        fqn = str(t.get("tagFQN") or t.get("name") or "")
        m = re.search(r"Tier\.Tier([1-5])", fqn, re.IGNORECASE)
        if m:
            return int(m.group(1))
    return None


def _role_binding_record(role_name: str, *, om_role_id: str = "", grant_mode: str, source_type: str, source_id: str, source_name: str, via_group_id: str = "", team_path: list[str] | None = None, source_system: str = "OPENMETADATA_REST", active: bool = True) -> dict[str, Any]:
    ew_role = PROVISIONAL_OM_ROLE_MAP.get(role_name)
    return {
        "om_role_id": om_role_id or role_name,
        "om_role_name": role_name,
        "ew_role": ew_role,
        "mapping_status": "MAPPED_PROVISIONAL_Q26" if ew_role else "UNMAPPED_PENDING_Q26",
        "grant_mode": grant_mode,
        "source_type": source_type,
        "source_id": source_id,
        "source_name": source_name,
        "via_group_id": via_group_id,
        "team_path": list(team_path or []),
        "source_system": source_system,
        "active": bool(active),
    }


def build_sp21_demo_org_fixture() -> dict[str, Any]:
    """Dữ liệu mẫu hợp đồng có nhãn rõ OM_CONTRACT_FIXTURE_DEMO (chỉ dùng offline/demo)."""
    return {
        "source": "OM_CONTRACT_FIXTURE_DEMO",
        "synthetic_fixture": True,
        "om_version": "2.1.0",
        "teams": [
            {"id": "om-team-org-001", "name": "enterprise_root", "displayName": "Tập đoàn (Demo)", "teamType": "Organization", "parents": [], "defaultRoles": [], "domains": []},
            {"id": "om-team-bu-bank", "name": "ngan_hang", "displayName": "Ngân hàng", "teamType": "BusinessUnit", "parents": [{"id": "om-team-org-001"}], "defaultRoles": [], "domains": []},
            # Bỏ cấp Division hợp lệ: BusinessUnit -> Department
            {"id": "om-team-dept-data", "name": "phong_du_lieu", "displayName": "Phòng Dữ liệu", "teamType": "Department", "parents": [{"id": "om-team-bu-bank"}], "defaultRoles": [{"id": "r-st", "name": "DataSteward"}], "domains": [{"name": "banking"}]},
            {"id": "om-team-grp-de", "name": "group_de", "displayName": "Group DE", "teamType": "Group", "parents": [{"id": "om-team-dept-data"}], "defaultRoles": [{"id": "r-de", "name": "DataEngineer"}], "domains": [{"name": "banking"}]},
            {"id": "om-team-grp-bi", "name": "group_bi", "displayName": "Group BI", "teamType": "Group", "parents": [{"id": "om-team-dept-data"}], "defaultRoles": [{"id": "r-bi", "name": "DataConsumer"}], "domains": [{"name": "banking"}]},
        ],
        "users": [
            {
                "id": "om-usr-eng-001", "name": "eng_bank_01", "displayName": "Kỹ sư Đa Nhóm DE+BI (Demo)",
                "email": "eng.bank@demo.invalid", "isActive": True, "deleted": False,
                "teams": [{"id": "om-team-grp-de", "name": "group_de"}, {"id": "om-team-grp-bi", "name": "group_bi"}],
                "roles": [{"id": "r-de", "name": "DataEngineer"}],
                "domains": [{"name": "banking"}],
            },
            {
                "id": "om-usr-inactive-001", "name": "old_owner_01", "displayName": "Thành viên Ngừng hoạt động (Demo)",
                "email": "old.owner@demo.invalid", "isActive": False, "deleted": False,
                "teams": [{"id": "om-team-grp-de", "name": "group_de"}],
                "roles": [{"id": "r-own", "name": "DataOwner"}],
                "domains": [{"name": "banking"}],
            },
        ],
    }


class SP21OrgIdentityGraph:
    """SP-21.1: Quản lý cây tổ chức Team, membership đa nhóm, đa vai trò kèm nguồn & vô hiệu cache."""

    def __init__(self, runtime: "SP21GovernanceRuntime"):
        self.rt = runtime
        self.con = runtime.con
        self._lock = runtime._lock
        self._is_pg = runtime._is_pg

    def _b(self, val: bool):
        return bool(val) if self._is_pg else (1 if val else 0)

    def ingest_teams(self, raw_teams: list[dict[str, Any]], *, om_instance: str = "default", om_version: str = "2.1.0", source: str = "OPENMETADATA_REST", commit: bool = True, replace_instance: bool = False, _locked: bool = False) -> dict[str, Any]:
        now = _now_iso()
        seen_ids: dict[str, int] = {}
        duplicate_ids: list[str] = []
        raw_by_id: dict[str, dict[str, Any]] = {}
        for t in raw_teams or []:
            tid = str(t.get("id") or t.get("name") or "").strip()
            if not tid:
                continue
            seen_ids[tid] = seen_ids.get(tid, 0) + 1
            if seen_ids[tid] > 1:
                if tid not in duplicate_ids:
                    duplicate_ids.append(tid)
                continue
            raw_by_id[tid] = t

        parsed: dict[str, dict[str, Any]] = {}
        for tid, t in raw_by_id.items():
            ttype = str(t.get("teamType") or "Group").strip()
            parents = []
            for p in t.get("parents") or []:
                pid = str((p.get("id") if isinstance(p, dict) else p) or (p.get("name") if isinstance(p, dict) else "") or "").strip()
                if pid:
                    parents.append(pid)
            d_refs, _ = _normalize_domain_refs(t, detect_contract_profile(om_version))
            d_roles = []
            for r in t.get("defaultRoles") or []:
                rname = str((r.get("name") if isinstance(r, dict) else r) or "").strip()
                if rname:
                    d_roles.append({
                        "om_role_id": str((r.get("id") if isinstance(r, dict) else rname) or rname),
                        "om_role_name": rname,
                        "ew_role": PROVISIONAL_OM_ROLE_MAP.get(rname),
                        "q26_mapped": rname in PROVISIONAL_OM_ROLE_MAP,
                    })
            deleted = bool(t.get("deleted", False))
            active = not deleted
            tree_status = "VALID"
            tree_error = ""
            if tid in duplicate_ids:
                tree_status = "DUPLICATE_ID_REJECTED"
                tree_error = f"Trùng ID Team '{tid}' trong payload đồng bộ"
                active = False
            elif ttype not in TEAM_TYPE_RANK:
                tree_status = "INVALID_LEVEL_SKIP"
                tree_error = f"teamType không hợp lệ: '{ttype}'"
                active = False
            else:
                for pid in parents:
                    if pid == tid:
                        tree_status = "CYCLE_REJECTED"
                        tree_error = f"Team '{tid}' tự tham chiếu làm cha"
                        active = False
                        break
                    p_obj = raw_by_id.get(pid)
                    if not p_obj or bool(p_obj.get("deleted", False)):
                        tree_status = "ORPHAN_MISSING_PARENT"
                        tree_error = f"Thiếu hoặc đã xóa Team cha '{pid}'"
                        active = False
                        break
                    p_type = str(p_obj.get("teamType") or "Group").strip()
                    if p_type not in TEAM_TYPE_RANK or TEAM_TYPE_RANK[p_type] >= TEAM_TYPE_RANK[ttype]:
                        tree_status = "INVALID_LEVEL_SKIP"
                        tree_error = f"Thứ bậc không hợp lệ: {p_type} -> {ttype}"
                        active = False
                        break

            parsed[tid] = {
                "team_pk": f"{om_instance}:{tid}",
                "om_instance": om_instance,
                "om_team_id": tid,
                "team_name": str(t.get("name") or tid),
                "fqn": str(t.get("fullyQualifiedName") or t.get("name") or tid),
                "display_name": str(t.get("displayName") or t.get("name") or tid),
                "team_type": ttype,
                "parent_om_team_ids": parents,
                "primary_parent_om_team_id": parents[0] if parents else None,
                "default_roles": d_roles,
                "domains": d_refs,
                "deleted": deleted,
                "active": active,
                "tree_status": tree_status,
                "tree_error": tree_error,
                "om_version": om_version,
                "source": source,
                "synced_at": now,
                "updated_at": now,
            }

        # Cycle detection across all edges via DFS
        for tid in list(parsed.keys()):
            visiting: set[str] = set()
            def _has_cycle(node_id: str) -> bool:
                if node_id in visiting:
                    return True
                node = parsed.get(node_id)
                if not node:
                    return False
                visiting.add(node_id)
                for pid in node["parent_om_team_ids"]:
                    if _has_cycle(pid):
                        return True
                visiting.discard(node_id)
                return False
            if _has_cycle(tid):
                parsed[tid]["tree_status"] = "CYCLE_REJECTED"
                parsed[tid]["tree_error"] = f"Phát hiện chu trình cha-con chứa '{tid}'"
                parsed[tid]["active"] = False

        ctx_lock = nullcontext() if _locked else self._lock
        with ctx_lock:
            if replace_instance:
                self.con.execute("DELETE FROM sp21_om_team WHERE om_instance=?", (om_instance,))
            for item in parsed.values():
                self.con.execute("DELETE FROM sp21_om_team WHERE team_pk=?", (item["team_pk"],))
                self.con.execute(
                    "INSERT INTO sp21_om_team("
                    "team_pk,om_instance,om_team_id,team_name,fqn,display_name,team_type,"
                    "parent_om_team_ids_json,primary_parent_om_team_id,default_roles_json,domains_json,"
                    "deleted,active,tree_status,tree_error,om_version,source,synced_at,updated_at"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        item["team_pk"], item["om_instance"], item["om_team_id"], item["team_name"],
                        item["fqn"], item["display_name"], item["team_type"],
                        json.dumps(item["parent_om_team_ids"], ensure_ascii=False),
                        item["primary_parent_om_team_id"],
                        json.dumps(item["default_roles"], ensure_ascii=False),
                        json.dumps(item["domains"], ensure_ascii=False),
                        self._b(item["deleted"]), self._b(item["active"]),
                        item["tree_status"], item["tree_error"], item["om_version"],
                        item["source"], item["synced_at"], item["updated_at"],
                    ),
                )
            if commit:
                self.con.commit()
        if commit:
            self.rt.bump_policy_version("teams_synced")
        return {"teams": list(parsed.values()), "duplicate_ids": duplicate_ids}

    def ingest_users(self, raw_users: list[dict[str, Any]], *, om_instance: str = "default", om_version: str = "2.1.0", source: str = "OPENMETADATA_REST", commit: bool = True, replace_instance: bool = False, _locked: bool = False) -> list[dict[str, Any]]:
        now = _now_iso()
        out_users: list[dict[str, Any]] = []

        ctx_lock = nullcontext() if _locked else self._lock
        with ctx_lock:
            teams_map = {t["om_team_id"]: t for t in self._list_teams_unlocked(om_instance=om_instance)}
            teams_by_name = {t["team_name"]: t for t in teams_map.values()}
            prior_users: dict[str, dict[str, Any]] = {}
            if replace_instance:
                for pr in self.con.execute(
                    "SELECT om_user_id, user_name, email, display_name, is_admin, domains_json FROM sp21_om_user_membership WHERE om_instance=?",
                    (om_instance,),
                ).fetchall():
                    prior_users.setdefault(str(pr["om_user_id"]), {
                        "om_user_id": str(pr["om_user_id"]),
                        "user_name": str(pr["user_name"] or pr["om_user_id"]),
                        "email": str(pr["email"] or ""),
                        "display_name": str(pr["display_name"] or pr["om_user_id"]),
                        "is_admin": bool(pr["is_admin"]),
                        "domains_json": str(pr["domains_json"] or "[]"),
                    })
                self.con.execute("DELETE FROM sp21_om_user_membership WHERE om_instance=?", (om_instance,))
            seen_uids: set[str] = set()
            for u in raw_users or []:
                uid = str(u.get("id") or u.get("name") or "").strip()
                uname = str(u.get("name") or uid).strip()
                if not uid:
                    continue
                seen_uids.add(uid)
                deleted = bool(u.get("deleted", False))
                u_active = (not deleted) and (u.get("isActive", True) is not False)
                u_sync_status = "DELETED_IN_OM" if deleted else ("INACTIVE_IN_OM" if not u_active else "ACTIVE")
                is_admin = bool(u.get("isAdmin", False))
                d_refs, _ = _normalize_domain_refs(u, detect_contract_profile(om_version))
                # Clear prior memberships for this user on same om_instance
                self.con.execute("DELETE FROM sp21_om_user_membership WHERE om_instance=? AND om_user_id=?", (om_instance, uid))

                bindings: list[dict[str, Any]] = []
                # 1. Direct user roles
                direct_roles = []
                for r in u.get("roles") or []:
                    rname = str((r.get("name") if isinstance(r, dict) else r) or "").strip()
                    rid = str((r.get("id") if isinstance(r, dict) else rname) or rname)
                    if rname:
                        rb = _role_binding_record(
                            rname, om_role_id=rid, grant_mode="DIRECT", source_type="USER_ROLE",
                            source_id=uid, source_name=uname, source_system=source, active=u_active,
                        )
                        direct_roles.append(rb)
                        bindings.append(rb)
                self.con.execute(
                    "INSERT INTO sp21_om_user_membership("
                    "membership_pk,om_instance,om_user_id,user_name,email,display_name,user_active,user_deleted,"
                    "om_team_id,membership_type,via_om_team_id,om_roles_json,domains_json,is_admin,active,source,om_version,synced_at,sync_status"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        f"{om_instance}:{uid}::DIRECT_USER_ROLE:", om_instance, uid, uname,
                        str(u.get("email") or "").strip().lower(), str(u.get("displayName") or uname),
                        self._b(u_active), self._b(deleted), "", "DIRECT_USER_ROLE", "",
                        json.dumps(direct_roles, ensure_ascii=False), json.dumps(d_refs, ensure_ascii=False),
                        self._b(is_admin), self._b(u_active), source, om_version, now, u_sync_status,
                    ),
                )

                # 2. Direct team memberships + valid ancestor inheritance (never sideways or upward)
                team_ids: list[str] = []
                for tref in u.get("teams") or []:
                    t_key = str((tref.get("id") if isinstance(tref, dict) else tref) or (tref.get("name") if isinstance(tref, dict) else "") or "").strip()
                    t_obj = teams_map.get(t_key) or teams_by_name.get(t_key)
                    if not t_obj:
                        continue
                    tid = t_obj["om_team_id"]
                    if tid not in team_ids:
                        team_ids.append(tid)
                    mem_active = u_active and bool(t_obj["active"]) and t_obj["tree_status"] == "VALID"
                    t_roles = []
                    for dr in t_obj["default_roles"]:
                        rb = _role_binding_record(
                            dr["om_role_name"], om_role_id=dr["om_role_id"], grant_mode="INHERITED",
                            source_type="TEAM_DEFAULT_ROLE", source_id=tid, source_name=t_obj["display_name"],
                            via_group_id=tid, team_path=[tid], source_system=source, active=mem_active,
                        )
                        t_roles.append(rb)
                        bindings.append(rb)
                    self.con.execute(
                        "INSERT INTO sp21_om_user_membership("
                        "membership_pk,om_instance,om_user_id,user_name,email,display_name,user_active,user_deleted,"
                        "om_team_id,membership_type,via_om_team_id,om_roles_json,domains_json,is_admin,active,source,om_version,synced_at,sync_status"
                        ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            f"{om_instance}:{uid}:{tid}:DIRECT_TEAM:{tid}", om_instance, uid, uname,
                            str(u.get("email") or "").strip().lower(), str(u.get("displayName") or uname),
                            self._b(u_active), self._b(deleted), tid, "DIRECT_TEAM", tid,
                            json.dumps(t_roles, ensure_ascii=False), json.dumps(d_refs, ensure_ascii=False),
                            self._b(is_admin), self._b(mem_active), source, om_version, now, u_sync_status,
                        ),
                    )
                    # Traverse valid ancestors strictly upward for inherited default roles
                    visited = {tid}
                    stack = [(pid, [tid]) for pid in t_obj["parent_om_team_ids"]]
                    while stack:
                        anc_id, path = stack.pop()
                        if anc_id in visited:
                            continue
                        visited.add(anc_id)
                        anc = teams_map.get(anc_id)
                        if not anc or anc["tree_status"] != "VALID" or not anc["active"]:
                            continue
                        cur_path = path + [anc_id]
                        anc_roles = []
                        for dr in anc["default_roles"]:
                            rb = _role_binding_record(
                                dr["om_role_name"], om_role_id=dr["om_role_id"], grant_mode="INHERITED",
                                source_type="ANCESTOR_TEAM_DEFAULT_ROLE", source_id=anc_id, source_name=anc["display_name"],
                                via_group_id=tid, team_path=cur_path, source_system=source, active=mem_active,
                            )
                            anc_roles.append(rb)
                            bindings.append(rb)
                        pk = f"{om_instance}:{uid}:{anc_id}:INHERITED_TEAM:{tid}"
                        self.con.execute("DELETE FROM sp21_om_user_membership WHERE membership_pk=?", (pk,))
                        self.con.execute(
                            "INSERT INTO sp21_om_user_membership("
                            "membership_pk,om_instance,om_user_id,user_name,email,display_name,user_active,user_deleted,"
                            "om_team_id,membership_type,via_om_team_id,om_roles_json,domains_json,is_admin,active,source,om_version,synced_at,sync_status"
                            ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (
                                pk, om_instance, uid, uname,
                                str(u.get("email") or "").strip().lower(), str(u.get("displayName") or uname),
                                self._b(u_active), self._b(deleted), anc_id, "INHERITED_TEAM", tid,
                                json.dumps(anc_roles, ensure_ascii=False), json.dumps(d_refs, ensure_ascii=False),
                                self._b(is_admin), self._b(mem_active), source, om_version, now, u_sync_status,
                            ),
                        )
                        for pid in anc["parent_om_team_ids"]:
                            stack.append((pid, cur_path))

                out_users.append({
                    "om_user_id": uid, "user_name": uname, "team_ids": team_ids,
                    "role_bindings": bindings, "active": u_active, "deleted": deleted,
                    "sync_status": u_sync_status, "source": source,
                })
            # F-111: Full snapshot preserves tombstone rows for disappeared users so active sessions are revoked immediately.
            # Incremental deltas (replace_instance=False) NEVER mark omitted users deleted.
            if replace_instance:
                for missing_uid, pinfo in prior_users.items():
                    if missing_uid in seen_uids:
                        continue
                    self.con.execute(
                        "INSERT INTO sp21_om_user_membership("
                        "membership_pk,om_instance,om_user_id,user_name,email,display_name,user_active,user_deleted,"
                        "om_team_id,membership_type,via_om_team_id,om_roles_json,domains_json,is_admin,active,source,om_version,synced_at,sync_status"
                        ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            f"{om_instance}:{missing_uid}::DIRECT_USER_ROLE:", om_instance, missing_uid, pinfo["user_name"],
                            pinfo["email"], pinfo["display_name"],
                            self._b(False), self._b(True), "", "DIRECT_USER_ROLE", "",
                            "[]", pinfo["domains_json"],
                            self._b(False), self._b(False), source, om_version, now, "MISSING_IN_FULL_SNAPSHOT",
                        ),
                    )
            if commit:
                self.con.commit()
        if commit:
            self.rt.bump_policy_version("users_synced")
        return out_users

    def assign_user_to_teams(self, user_id: str, team_ids: list[str], *, om_instance: str = "demo-sp21") -> dict[str, Any]:
        """Cập nhật danh sách nhóm trực tiếp cho user (phục vụ kiểm thử thu hồi nhóm A03/A02 & đồng bộ)."""
        now = _now_iso()
        teams_map = {t["om_team_id"]: t for t in self.list_teams(om_instance=om_instance)}
        clean_tids = [t for t in dict.fromkeys(str(x).strip() for x in (team_ids or []) if str(x).strip()) if t in teams_map]
        with self._lock:
            self.con.execute(
                "DELETE FROM sp21_om_user_membership WHERE om_instance=? AND om_user_id=? AND membership_type IN ('DIRECT_TEAM','INHERITED_TEAM')",
                (om_instance, user_id),
            )
            for tid in clean_tids:
                t_obj = teams_map[tid]
                roles = [
                    _role_binding_record(
                        dr["om_role_name"], om_role_id=dr["om_role_id"], grant_mode="INHERITED",
                        source_type="TEAM_DEFAULT_ROLE", source_id=tid, source_name=t_obj["display_name"],
                        via_group_id=tid, team_path=[tid], source_system=t_obj["source"], active=bool(t_obj["active"]),
                    )
                    for dr in t_obj["default_roles"]
                ]
                self.con.execute(
                    "INSERT INTO sp21_om_user_membership("
                    "membership_pk,om_instance,om_user_id,user_name,email,display_name,user_active,user_deleted,"
                    "om_team_id,membership_type,via_om_team_id,om_roles_json,domains_json,is_admin,active,source,om_version,synced_at"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        f"{om_instance}:{user_id}:{tid}:DIRECT_TEAM:{tid}", om_instance, user_id, user_id,
                        "", user_id, self._b(True), self._b(False), tid, "DIRECT_TEAM", tid,
                        json.dumps(roles, ensure_ascii=False), "[]", self._b(False),
                        self._b(bool(t_obj["active"])), t_obj["source"], t_obj["om_version"], now,
                    ),
                )
            self.con.commit()
        new_ver = self.rt.bump_policy_version(f"user_teams_updated:{user_id}")
        return {"user_id": user_id, "team_ids": clean_tids, "policy_version": new_ver}

    def get_user_effective_teams(self, user_id: str, om_instance: str | None = None) -> list[str]:
        with self._lock:
            if om_instance:
                rows = self.con.execute(
                    "SELECT DISTINCT om_team_id FROM sp21_om_user_membership WHERE om_instance=? AND om_user_id=? AND active=? AND user_active=? AND user_deleted=? AND om_team_id!=''",
                    (om_instance, user_id, self._b(True), self._b(True), self._b(False)),
                ).fetchall()
            else:
                rows = self.con.execute(
                    "SELECT DISTINCT om_team_id FROM sp21_om_user_membership WHERE om_user_id=? AND active=? AND user_active=? AND user_deleted=? AND om_team_id!=''",
                    (user_id, self._b(True), self._b(True), self._b(False)),
                ).fetchall()
        return sorted(str(r["om_team_id"]) for r in rows if r["om_team_id"])

    def get_user_effective_roles(self, user_id: str, om_instance: str | None = None) -> list[str]:
        with self._lock:
            if om_instance:
                rows = self.con.execute(
                    "SELECT om_roles_json FROM sp21_om_user_membership WHERE om_instance=? AND om_user_id=? AND active=? AND user_active=? AND user_deleted=?",
                    (om_instance, user_id, self._b(True), self._b(True), self._b(False)),
                ).fetchall()
            else:
                rows = self.con.execute(
                    "SELECT om_roles_json FROM sp21_om_user_membership WHERE om_user_id=? AND active=? AND user_active=? AND user_deleted=?",
                    (user_id, self._b(True), self._b(True), self._b(False)),
                ).fetchall()
        out: set[str] = set()
        for r in rows:
            for rb in json.loads(r["om_roles_json"] or "[]"):
                if isinstance(rb, dict) and rb.get("active", True) and rb.get("om_role_name"):
                    out.add(str(rb["om_role_name"]))
        return sorted(out)

    def get_user_lifecycle(self, user_id: str, om_instance: str | None = None) -> dict[str, Any]:
        """SP-21.2 (F-111): Kiểm tra trạng thái sống của user theo đúng om_instance (từ chối ngay khi inactive/deleted/missing)."""
        if not om_instance:
            return {"known": False, "active": True, "deleted": False, "sync_status": "UNKNOWN"}
        with self._lock:
            rows = self.con.execute(
                "SELECT user_active, user_deleted, sync_status FROM sp21_om_user_membership WHERE om_instance=? AND om_user_id=?",
                (om_instance, user_id),
            ).fetchall()
        if not rows:
            return {"known": False, "active": True, "deleted": False, "sync_status": "UNKNOWN"}
        any_deleted = any(bool(r["user_deleted"]) for r in rows)
        all_inactive = all(not bool(r["user_active"]) for r in rows)
        sync_st = str(rows[0]["sync_status"] or ("DELETED_IN_OM" if any_deleted else ("INACTIVE_IN_OM" if all_inactive else "ACTIVE")))
        return {
            "known": True,
            "active": (not any_deleted) and (not all_inactive),
            "deleted": any_deleted,
            "sync_status": sync_st,
        }

    def _list_teams_unlocked(self, om_instance: str | None = None) -> list[dict[str, Any]]:
        if om_instance:
            rows = self.con.execute("SELECT * FROM sp21_om_team WHERE om_instance=? ORDER BY team_type, display_name", (om_instance,)).fetchall()
        else:
            rows = self.con.execute("SELECT * FROM sp21_om_team ORDER BY om_instance, team_type, display_name").fetchall()
        out = []
        for r in rows:
            out.append({
                "team_pk": r["team_pk"], "om_instance": r["om_instance"], "om_team_id": r["om_team_id"],
                "team_name": r["team_name"], "fqn": r["fqn"], "display_name": r["display_name"],
                "team_type": r["team_type"],
                "parent_om_team_ids": json.loads(r["parent_om_team_ids_json"] or "[]"),
                "primary_parent_om_team_id": r["primary_parent_om_team_id"],
                "default_roles": json.loads(r["default_roles_json"] or "[]"),
                "domains": json.loads(r["domains_json"] or "[]"),
                "deleted": bool(r["deleted"]), "active": bool(r["active"]),
                "tree_status": r["tree_status"], "tree_error": r["tree_error"],
                "om_version": r["om_version"], "source": r["source"],
                "synced_at": r["synced_at"], "updated_at": r["updated_at"],
            })
        return out

    def list_teams(self, om_instance: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            return self._list_teams_unlocked(om_instance=om_instance)

    def list_users_with_bindings(self, om_instance: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if om_instance:
                rows = self.con.execute("SELECT * FROM sp21_om_user_membership WHERE om_instance=? ORDER BY om_user_id", (om_instance,)).fetchall()
            else:
                rows = self.con.execute("SELECT * FROM sp21_om_user_membership ORDER BY om_instance, om_user_id").fetchall()
        grouped: dict[tuple[str, str], dict[str, Any]] = {}
        for r in rows:
            key = (str(r["om_instance"]), str(r["om_user_id"]))
            rec = grouped.setdefault(key, {
                "om_instance": key[0], "om_user_id": key[1], "user_name": r["user_name"],
                "email": r["email"], "display_name": r["display_name"],
                "active": bool(r["user_active"]), "deleted": bool(r["user_deleted"]),
                "is_admin": bool(r["is_admin"]), "team_ids": [], "inherited_team_ids": [],
                "role_bindings": [], "domains": json.loads(r["domains_json"] or "[]"),
                "source": r["source"], "om_version": r["om_version"],
                "sync_status": r["sync_status"] if "sync_status" in r.keys() else "ACTIVE",
            })
            if r["membership_type"] == "DIRECT_TEAM" and r["om_team_id"] and r["om_team_id"] not in rec["team_ids"]:
                rec["team_ids"].append(r["om_team_id"])
            if r["membership_type"] == "INHERITED_TEAM" and r["om_team_id"] and r["om_team_id"] not in rec["inherited_team_ids"]:
                rec["inherited_team_ids"].append(r["om_team_id"])
            rec["role_bindings"].extend(json.loads(r["om_roles_json"] or "[]"))
        return list(grouped.values())


SNAPSHOT_TTL_S = 300  # DEC-68: quá hạn này mà chưa làm mới được thì từ chối quyền theo cây tổ chức


class SP21CatalogStore:
    """SP-21.2: Lưu trữ catalog chuẩn hóa OM 1.5.0 & 2.1.0 với atomic snapshot, rename-safe asset_id & soft-delete."""

    def __init__(self, runtime: "SP21GovernanceRuntime"):
        self.rt = runtime
        self.con = runtime.con
        self._lock = runtime._lock
        self._is_pg = runtime._is_pg
        self._published: dict[str, tuple[str, str]] = {}  # om_instance -> (snapshot_id, mã băm nội dung)

    def _b(self, val: bool):
        return bool(val) if self._is_pg else (1 if val else 0)

    def _fetch_all_strict(self, adapter, path: str, *, page_size: int = 100, extra_params: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], int]:
        """Phân trang nghiêm ngặt: cursor lặp, lỗi HTTP hoặc rỗng bất thường khi còn after -> raise RuntimeError."""
        items: list[dict[str, Any]] = []
        seen_cursors: set[str] = set()
        after: str | None = None
        pages = 0
        while True:
            params = {"limit": str(page_size), **(extra_params or {})}
            if after:
                params["after"] = after
            from urllib.parse import urlencode
            qs_str = urlencode(params)
            req_path = f"{path}?{qs_str}" if qs_str else path
            resp = adapter._req("GET", req_path)
            if not isinstance(resp, dict) or not isinstance(resp.get("data"), list):
                raise RuntimeError(f"Hợp đồng REST không hợp lệ tại {path}")
            pages += 1
            batch = resp["data"]
            items.extend(batch)
            paging = resp.get("paging") or {}
            nxt = paging.get("after")
            if not nxt:
                break
            if str(nxt) in seen_cursors:
                raise RuntimeError(f"Phát hiện cursor lặp '{nxt}' tại {path}")
            if not batch:
                raise RuntimeError(f"Trang rỗng bất thường dù còn cursor '{nxt}' tại {path}")
            seen_cursors.add(str(nxt))
            after = str(nxt)
            if pages > 1000:
                raise RuntimeError(f"Vượt ngưỡng số trang tối đa tại {path}")
        return items, pages

    def sync_from_adapter(
        self,
        adapter,
        *,
        om_instance: str = "default",
        mode: str = "full",
        page_size: int = 100,
        ttl_s: int = SNAPSHOT_TTL_S,
        now_ms: int | None = None,
        created_by: str = "system",
        skip_unchanged: bool = False,
    ) -> dict[str, Any]:
        eff_now_ms = int(now_ms if now_ms is not None else _now_ms())
        now_iso = _now_iso()
        snap_id = f"SNAP-{uuid.uuid4().hex[:10].upper()}"
        unsupported: list[str] = ["effective_user_permission_evaluation"]
        om_version = "unknown"
        profile = "unknown"
        total_pages = 0
        try:
            ver_obj = adapter.fetch_system_version()
            om_version = str((ver_obj or {}).get("version") or "unknown")
            profile = detect_contract_profile(om_version)
            if profile == "om_1_5":
                unsupported.extend(["multi_domain_on_assets", "data_products_inline_field"])
                entity_fields = "owners,tags,columns,domain,database,service,databaseSchema"
                lite_fields = "owners,tags,domain"
                team_fields = "defaultRoles,parents"  # tên trường miền của đội ở bản 1.x chưa xác định, xin sai thì OpenMetadata trả 400
            else:
                unsupported.extend(["singular_domain_field", "owner_rule_validation_endpoint"])
                entity_fields = "owners,tags,columns,domains,dataProducts,database,service,databaseSchema"
                lite_fields = "owners,tags,domains,dataProducts"
                team_fields = "defaultRoles,parents,domains"

            extra_inc: dict[str, Any] = {}
            prev_snap = self.active_snapshot(om_instance)
            if mode == "incremental" and prev_snap and prev_snap.get("sync_cursor_ms"):
                extra_inc["updatedAfter"] = str(int(prev_snap["sync_cursor_ms"]))

            # OpenMetadata chỉ trả đội, vai trò, miền, đội cha khi được yêu cầu qua `fields`
            raw_users, p_u = self._fetch_all_strict(adapter, "/users", page_size=page_size, extra_params={"fields": "teams,roles,domains"})
            raw_teams, p_t = self._fetch_all_strict(adapter, "/teams", page_size=page_size, extra_params={"fields": team_fields})
            raw_tables, p_tb = self._fetch_all_strict(adapter, "/tables", page_size=page_size, extra_params={"fields": entity_fields, **extra_inc})
            total_pages += p_u + p_t + p_tb

            # Pipelines / Dashboards: tolerate only HTTP 404 (record unsupported capability); propagate 5xx/auth/cursor errors!
            raw_pipes: list[dict[str, Any]] = []
            try:
                raw_pipes, p_pl = self._fetch_all_strict(adapter, "/pipelines", page_size=page_size, extra_params={"fields": lite_fields, **extra_inc})
                total_pages += p_pl
            except Exception as exc:
                if "404" in str(exc):
                    unsupported.append("pipelines_endpoint_404")
                else:
                    raise
            raw_dashes: list[dict[str, Any]] = []
            try:
                raw_dashes, p_db = self._fetch_all_strict(adapter, "/dashboards", page_size=page_size, extra_params={"fields": lite_fields, **extra_inc})
                total_pages += p_db
            except Exception as exc:
                if "404" in str(exc):
                    unsupported.append("dashboards_endpoint_404")
                else:
                    raise

            # Index users & teams strictly from this fetched batch
            users_idx: dict[str, dict[str, Any]] = {}
            for u in raw_users:
                uid = str(u.get("id") or u.get("name") or "").strip()
                uname = str(u.get("name") or uid).strip()
                rec = {"id": uid, "name": uname, "active": (not bool(u.get("deleted"))) and (u.get("isActive", True) is not False), "deleted": bool(u.get("deleted"))}
                if uid:
                    users_idx[uid] = rec
                if uname:
                    users_idx[uname] = rec
            teams_idx: dict[str, dict[str, Any]] = {}
            for t in raw_teams:
                tid = str(t.get("id") or t.get("name") or "").strip()
                tname = str(t.get("name") or tid).strip()
                rec = {"id": tid, "name": tname, "team_type": str(t.get("teamType") or "Group"), "active": not bool(t.get("deleted"))}
                if tid:
                    teams_idx[tid] = rec
                if tname:
                    teams_idx[tname] = rec

            # Build normalized assets for table, pipeline, dashboard (strict UUID check!)
            staged: list[dict[str, Any]] = []
            for etype, batch in (("table", raw_tables), ("pipeline", raw_pipes), ("dashboard", raw_dashes)):
                for item in batch:
                    eid = str(item.get("id") or "").strip()
                    if not eid:
                        raise RuntimeError(f"Thực thể '{etype}' thiếu id ổn định (không fallback sang FQN)")
                    fqn = str(item.get("fullyQualifiedName") or item.get("name") or "").strip()
                    if not fqn:
                        raise RuntimeError(f"Thực thể '{etype}:{eid}' thiếu FQN")
                    asset_id = canonical_asset_id(om_instance, etype, eid)
                    d_refs, d_status = _normalize_domain_refs(item, profile)
                    owners, o_status, o_note = _normalize_owners_list(item, users_idx, teams_idx)
                    dps = []
                    for dp in item.get("dataProducts") or []:
                        if isinstance(dp, dict):
                            dps.append({
                                "id": str(dp.get("id") or dp.get("name") or ""),
                                "name": str(dp.get("name") or ""),
                                "fqn": str(dp.get("fullyQualifiedName") or dp.get("fqn") or dp.get("name") or ""),
                                "domain_fqn": str(((dp.get("domain") or {}).get("fullyQualifiedName")) if isinstance(dp.get("domain"), dict) else ""),
                            })
                    svc_obj = item.get("service") if isinstance(item.get("service"), dict) else {}
                    db_obj = item.get("database") if isinstance(item.get("database"), dict) else {}
                    sc_obj = item.get("databaseSchema") if isinstance(item.get("databaseSchema"), dict) else {}
                    parts = fqn.split(".")
                    svc_name = str(svc_obj.get("name") or (parts[0] if len(parts) >= 4 else ""))
                    db_name = str(db_obj.get("name") or (parts[1] if len(parts) >= 4 else ""))
                    sc_name = str(sc_obj.get("name") or (parts[2] if len(parts) >= 4 else ""))
                    deleted = bool(item.get("deleted", False))
                    staged.append({
                        "asset_id": asset_id, "om_instance": om_instance, "om_entity_id": eid,
                        "om_entity_type": etype, "fqn": fqn, "name": str(item.get("name") or parts[-1]),
                        "service_name": svc_name, "service_type": str(svc_obj.get("type") or ""),
                        "database_name": db_name, "schema_name": sc_name,
                        "columns": [c.get("name", "") for c in (item.get("columns") or []) if isinstance(c, dict)],
                        "domains": d_refs, "primary_domain": d_refs[0]["name"] if d_refs else "",
                        "domain_status": d_status, "data_products": dps,
                        "owners": owners, "owner_status": o_status, "owner_policy_note": o_note,
                        "tier": _parse_tier_nullable(item.get("tags")),
                        "tags": [t.get("tagFQN") or t.get("name") or "" for t in (item.get("tags") or []) if isinstance(t, dict)],
                        "extension": item.get("extension") if isinstance(item.get("extension"), dict) else {},
                        "om_updated_at_ms": int(item["updatedAt"]) if str(item.get("updatedAt", "")).isdigit() else None,
                        "catalog_status": "DELETED_IN_OM" if deleted else "ACTIVE",
                        "deleted_at": now_iso if deleted else None,
                    })

            counts = {
                "teams": len(raw_teams),
                "users": len(raw_users),
                "tables": sum(1 for x in staged if x["om_entity_type"] == "table" and x["catalog_status"] == "ACTIVE"),
                "pipelines": sum(1 for x in staged if x["om_entity_type"] == "pipeline" and x["catalog_status"] == "ACTIVE"),
                "dashboards": sum(1 for x in staged if x["om_entity_type"] == "dashboard" and x["catalog_status"] == "ACTIVE"),
                "deleted_in_om": sum(1 for x in staged if x["catalog_status"] == "DELETED_IN_OM"),
            }
            exp_ms = eff_now_ms + max(1, int(ttl_s)) * 1000
            user_keys = ("id", "name", "email", "displayName", "deleted", "isActive", "isAdmin", "roles", "teams", "domain", "domains")
            digest = hashlib.sha256(json.dumps([
                om_version, [{k: u.get(k) for k in user_keys} for u in raw_users], raw_teams,
                [{k: v for k, v in a.items() if k != "deleted_at"} for a in staged],
            ], sort_keys=True, default=str).encode("utf-8")).hexdigest()
            if skip_unchanged and mode == "full":
                # Làm mới định kỳ: OpenMetadata không đổi thì chỉ gia hạn, không ghi lại cả danh mục trong khi giữ khóa
                with self._lock:
                    cur = self.active_snapshot(om_instance)
                    if cur and self._published.get(om_instance) == (cur["snapshot_id"], digest):
                        self.con.execute(
                            "UPDATE sp21_om_sync_snapshot SET started_at=?, published_at=?, sync_cursor_ms=?, expires_at_ms=? WHERE snapshot_id=?",
                            (now_iso, now_iso, eff_now_ms, exp_ms, cur["snapshot_id"]),
                        )
                        self.con.commit()
                        self.rt.pdp.set_policy_snapshot_expiry(exp_ms, om_instance=om_instance)
                        return {
                            "status": "PUBLISHED", "unchanged": True, "snapshot_id": cur["snapshot_id"], "om_instance": om_instance,
                            "om_version": om_version, "contract_profile": profile, "sync_mode": mode, "counts": counts,
                            "unsupported_capabilities": sorted(set(unsupported)), "pages_fetched": total_pages, "expires_at_ms": exp_ms,
                        }
            # Atomic publish of org tree (teams, users, memberships, roles) + catalog + snapshot in a SINGLE DB transaction (F-84 / F-107)
            with self._lock:
                self.rt.org.ingest_teams(
                    raw_teams, om_instance=om_instance, om_version=om_version,
                    source="OPENMETADATA_REST", commit=False,
                    replace_instance=(mode == "full"), _locked=True,
                )
                self.rt.org.ingest_users(
                    raw_users, om_instance=om_instance, om_version=om_version,
                    source="OPENMETADATA_REST", commit=False,
                    replace_instance=(mode == "full"), _locked=True,
                )
                existing_rows = self.con.execute(
                    "SELECT asset_id, fqn, previous_fqns_json, created_at FROM sp21_om_asset_catalog WHERE om_instance=?",
                    (om_instance,),
                ).fetchall()
                existing_map = {str(r["asset_id"]): dict(r) for r in existing_rows}
                seen_asset_ids: set[str] = set()
                for a in staged:
                    seen_asset_ids.add(a["asset_id"])
                    prev = existing_map.get(a["asset_id"])
                    prev_fqns = json.loads(prev["previous_fqns_json"] or "[]") if prev else []
                    if prev and prev["fqn"] != a["fqn"]:
                        if prev["fqn"] not in prev_fqns:
                            prev_fqns.append(prev["fqn"])
                        # F-104: update FQN strictly by stable asset_id (never by old FQN)
                        for _tbl in ("spm05_monitor", "spm05_incident", "spm05_plan"):
                            self.con.execute(
                                f"UPDATE {_tbl} SET asset_fqn=? WHERE asset_id=?",
                                (a["fqn"], a["asset_id"]),
                            )
                    created_at = prev["created_at"] if prev else now_iso
                    self.con.execute("DELETE FROM sp21_om_asset_catalog WHERE asset_id=?", (a["asset_id"],))
                    self.con.execute(
                        "INSERT INTO sp21_om_asset_catalog("
                        "asset_id,om_instance,om_entity_id,om_entity_type,fqn,previous_fqns_json,name,"
                        "service_name,service_type,database_name,schema_name,columns_json,domains_json,primary_domain,"
                        "domain_status,data_products_json,owners_json,owner_status,owner_policy_note,tier,tags_json,"
                        "extension_json,om_updated_at_ms,catalog_status,deleted_at,snapshot_id,source,created_at,updated_at"
                        ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            a["asset_id"], a["om_instance"], a["om_entity_id"], a["om_entity_type"], a["fqn"],
                            json.dumps(prev_fqns, ensure_ascii=False), a["name"], a["service_name"], a["service_type"],
                            a["database_name"], a["schema_name"], json.dumps(a["columns"], ensure_ascii=False),
                            json.dumps(a["domains"], ensure_ascii=False), a["primary_domain"], a["domain_status"],
                            json.dumps(a["data_products"], ensure_ascii=False),
                            json.dumps(a["owners"], ensure_ascii=False), a["owner_status"], a["owner_policy_note"],
                            a["tier"], json.dumps(a["tags"], ensure_ascii=False), json.dumps(a["extension"], ensure_ascii=False),
                            a["om_updated_at_ms"], a["catalog_status"], a["deleted_at"], snap_id, "OPENMETADATA_REST",
                            created_at, now_iso,
                        ),
                    )
                if mode == "full":
                    for old_id in set(existing_map.keys()) - seen_asset_ids:
                        self.con.execute(
                            "UPDATE sp21_om_asset_catalog SET catalog_status='DELETED_IN_OM', deleted_at=?, updated_at=? WHERE asset_id=?",
                            (now_iso, now_iso, old_id),
                        )
                        counts["deleted_in_om"] += 1
                self.con.execute("UPDATE sp21_om_sync_snapshot SET is_active=? WHERE om_instance=?", (self._b(False), om_instance))
                self.con.execute(
                    "INSERT INTO sp21_om_sync_snapshot("
                    "snapshot_id,om_instance,om_version,contract_profile,sync_mode,status,is_active,sync_cursor_ms,"
                    "pages_fetched,counts_json,unsupported_capabilities_json,error_code,error_detail,started_at,published_at,expires_at_ms,created_by"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        snap_id, om_instance, om_version, profile, mode, "PUBLISHED", self._b(True), eff_now_ms,
                        total_pages, json.dumps(counts, ensure_ascii=False),
                        json.dumps(sorted(set(unsupported)), ensure_ascii=False),
                        "", "", now_iso, now_iso, exp_ms, created_by,
                    ),
                )
                self.con.commit()
                # đồng bộ tăng dần không xóa thực thể đã biến mất, nên không được coi là bản đầy đủ để so
                self._published[om_instance] = (snap_id, digest if mode == "full" else "")
            self.rt.pdp.set_policy_snapshot_expiry(exp_ms, om_instance=om_instance)
            self.rt.bump_policy_version(f"catalog_published:{snap_id}")
            return {
                "status": "PUBLISHED", "snapshot_id": snap_id, "om_instance": om_instance,
                "om_version": om_version, "contract_profile": profile, "sync_mode": mode,
                "counts": counts, "unsupported_capabilities": sorted(set(unsupported)),
                "pages_fetched": total_pages, "expires_at_ms": exp_ms,
            }
        except Exception as exc:
            err_msg = str(exc)[:300]
            with self._lock:
                self.con.rollback()
                self.con.execute(
                    "INSERT INTO sp21_om_sync_snapshot("
                    "snapshot_id,om_instance,om_version,contract_profile,sync_mode,status,is_active,sync_cursor_ms,"
                    "pages_fetched,counts_json,unsupported_capabilities_json,error_code,error_detail,started_at,published_at,expires_at_ms,created_by"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        snap_id, om_instance, om_version, profile, mode, "FAILED", self._b(False), None,
                        total_pages, "{}", json.dumps(sorted(set(unsupported)), ensure_ascii=False),
                        type(exc).__name__, err_msg, now_iso, None, None, created_by,
                    ),
                )
                self.con.commit()
            return {
                "status": "FAILED", "snapshot_id": snap_id, "om_instance": om_instance,
                "om_version": om_version, "contract_profile": profile, "sync_mode": mode,
                "error_code": type(exc).__name__, "error": err_msg,
                "unsupported_capabilities": sorted(set(unsupported)),
            }

    def active_snapshot(self, om_instance: str | None = None) -> dict[str, Any] | None:
        with self._lock:
            if om_instance:
                r = self.con.execute(
                    "SELECT * FROM sp21_om_sync_snapshot WHERE om_instance=? AND is_active=? AND status='PUBLISHED' ORDER BY published_at DESC LIMIT 1",
                    (om_instance, self._b(True)),
                ).fetchone()
            else:
                r = self.con.execute(
                    "SELECT * FROM sp21_om_sync_snapshot WHERE is_active=? AND status='PUBLISHED' ORDER BY published_at DESC LIMIT 1",
                    (self._b(True),),
                ).fetchone()
        if not r:
            return None
        return {
            "snapshot_id": r["snapshot_id"], "om_instance": r["om_instance"],
            "om_version": r["om_version"], "contract_profile": r["contract_profile"],
            "sync_mode": r["sync_mode"], "status": r["status"], "sync_cursor_ms": r["sync_cursor_ms"],
            "counts": json.loads(r["counts_json"] or "{}"),
            "unsupported_capabilities": json.loads(r["unsupported_capabilities_json"] or "[]"),
            "published_at": r["published_at"], "expires_at_ms": r["expires_at_ms"],
        }

    def _row_to_asset(self, r) -> dict[str, Any]:
        return {
            "asset_id": r["asset_id"], "om_instance": r["om_instance"],
            "om_entity_id": r["om_entity_id"], "om_entity_type": r["om_entity_type"],
            "asset_type": r["om_entity_type"], "fqn": r["fqn"],
            "previous_fqns": json.loads(r["previous_fqns_json"] or "[]"),
            "name": r["name"], "service_name": r["service_name"], "service_type": r["service_type"],
            "database_name": r["database_name"], "schema_name": r["schema_name"],
            "columns": json.loads(r["columns_json"] or "[]"),
            "domains": json.loads(r["domains_json"] or "[]"),
            "primary_domain": r["primary_domain"], "domain_status": r["domain_status"],
            "data_products": json.loads(r["data_products_json"] or "[]"),
            "owners": json.loads(r["owners_json"] or "[]"),
            "owner_status": r["owner_status"], "owner_policy_note": r["owner_policy_note"],
            "tier": r["tier"], "tags": json.loads(r["tags_json"] or "[]"),
            "catalog_status": r["catalog_status"], "deleted_at": r["deleted_at"],
            "snapshot_id": r["snapshot_id"], "source": r["source"],
        }

    def get_asset_by_id(self, asset_id: str, *, om_instance: str | None = None) -> dict[str, Any] | None:
        key = str(asset_id or "").strip()
        if not key:
            return None
        with self._lock:
            r = self.con.execute("SELECT * FROM sp21_om_asset_catalog WHERE asset_id=?", (key,)).fetchone()
            if r:
                return self._row_to_asset(r)
            # F-106: Backward-compatible 2-part lookup (entity_type:om_entity_id) ONLY when unambiguous.
            if key.count(":") == 1:
                etype, eid = key.split(":", 1)
                if om_instance:
                    r2 = self.con.execute(
                        "SELECT * FROM sp21_om_asset_catalog WHERE om_instance=? AND om_entity_type=? AND om_entity_id=?",
                        (om_instance, etype, eid),
                    ).fetchone()
                    return self._row_to_asset(r2) if r2 else None
                rows = self.con.execute(
                    "SELECT * FROM sp21_om_asset_catalog WHERE om_entity_type=? AND om_entity_id=?",
                    (etype, eid),
                ).fetchall()
                # Fail closed (None) if ambiguous across >= 2 OpenMetadata instances
                if len(rows) == 1:
                    return self._row_to_asset(rows[0])
        return None

    def find_active_by_fqn(self, fqn: str, *, om_instance: str | None = None) -> list[dict[str, Any]]:
        """SP-21.2 (F-112): Trả toàn bộ tài sản ACTIVE khớp FQN (lọc theo om_instance nếu có) để phát hiện mơ hồ."""
        target = str(fqn or "").strip()
        if not target:
            return []
        with self._lock:
            if om_instance:
                rows = self.con.execute(
                    "SELECT * FROM sp21_om_asset_catalog WHERE fqn=? AND om_instance=? AND catalog_status='ACTIVE' ORDER BY asset_id",
                    (target, om_instance),
                ).fetchall()
            else:
                rows = self.con.execute(
                    "SELECT * FROM sp21_om_asset_catalog WHERE fqn=? AND catalog_status='ACTIVE' ORDER BY asset_id",
                    (target,),
                ).fetchall()
        return [self._row_to_asset(r) for r in rows]

    def list_assets(self, *, om_instance: str | None = None, include_deleted: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            clauses = []
            params: list[Any] = []
            if om_instance:
                clauses.append("om_instance=?")
                params.append(om_instance)
            if not include_deleted:
                clauses.append("catalog_status='ACTIVE'")
            where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
            rows = self.con.execute(f"SELECT * FROM sp21_om_asset_catalog {where} ORDER BY om_entity_type, fqn", tuple(params)).fetchall()
        return [self._row_to_asset(r) for r in rows]


class SP21PolicyDecisionPoint:
    """SP-21.3: Điểm quyết định quyền duy nhất phía server (DENY > ALLOW > DEFAULT_DENY, Q-26 OPEN_UNDECIDED)."""

    def __init__(self, runtime: "SP21GovernanceRuntime"):
        self.rt = runtime
        self.con = runtime.con
        self._lock = runtime._lock
        self._is_pg = runtime._is_pg
        self._snapshot_expires_at_ms: int | None = None
        self._snapshot_expiry_by_instance: dict[str, int | None] = {}

    def _b(self, val: bool):
        return bool(val) if self._is_pg else (1 if val else 0)

    def set_policy_snapshot_expiry(self, expires_at_ms: int | None, *, om_instance: str | None = None) -> None:
        val = int(expires_at_ms) if expires_at_ms is not None else None
        if om_instance:
            self._snapshot_expiry_by_instance[str(om_instance).strip()] = val
        else:
            self._snapshot_expires_at_ms = val

    def add_policy_rule(
        self,
        *,
        policy_id: str,
        policy_name: str,
        subject_type: str,
        subject_id: str,
        resource_scope_type: str,
        resource_scope_id: str,
        ew_actions: list[str],
        effect: str,
        source_type: str = "SIMULATED_OFFLINE",
        grant_origin: str = "DIRECT",
        grant_via: list[str] | None = None,
        resource_type: str = "all",
        condition_expr: str = "",
        condition_supported: bool = True,
        expires_at_ms: int | None = None,
        require_explicit_allow: bool = False,
        om_instance: str | None = None,
    ) -> dict[str, Any]:
        rule_id = f"RULE-{uuid.uuid4().hex[:8].upper()}"
        now_ms = _now_ms()
        eff = effect.upper()
        if eff not in ("ALLOW", "DENY"):
            raise ValueError("effect chỉ nhận ALLOW hoặc DENY")
        via = list(grant_via or [])
        if require_explicit_allow and "explicit_allow_required" not in via:
            via.append("explicit_allow_required")
        eff_inst = str(om_instance or "").strip()
        if not eff_inst and resource_scope_type == "asset_id":
            parsed_aid = parse_canonical_asset_id(resource_scope_id)
            if parsed_aid:
                eff_inst = parsed_aid[0]
        with self._lock:
            self.con.execute(
                "INSERT INTO sp21_om_policy_rule("
                "rule_id,policy_version,policy_id,policy_name,source_type,subject_type,subject_id,"
                "grant_origin,grant_via_json,resource_type,resource_scope_type,resource_scope_id,"
                "om_operations_json,ew_actions_json,effect,condition_expr,condition_supported,expires_at_ms,synced_at_ms,active,om_instance"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    rule_id, self.rt.policy_version, policy_id, policy_name, source_type,
                    subject_type.upper(), subject_id, grant_origin.upper(), json.dumps(via, ensure_ascii=False),
                    resource_type, resource_scope_type, resource_scope_id,
                    json.dumps(list(ACTION_TO_OM_OPS.get(ew_actions[0], ("ViewBasic",))) if ew_actions else [], ensure_ascii=False),
                    json.dumps(list(ew_actions), ensure_ascii=False),
                    eff, condition_expr, self._b(condition_supported), expires_at_ms, now_ms, self._b(True), eff_inst,
                ),
            )
            self.con.commit()
        self.rt.bump_policy_version(f"policy_rule_added:{policy_id}")
        return {"rule_id": rule_id, "policy_id": policy_id, "effect": eff, "om_instance": eff_inst}

    def remove_policy_rule(self, policy_id: str) -> int:
        with self._lock:
            cur = self.con.execute("DELETE FROM sp21_om_policy_rule WHERE policy_id=?", (policy_id,))
            self.con.commit()
        self.rt.bump_policy_version(f"policy_rule_removed:{policy_id}")
        return int(cur.rowcount or 0)

    def list_policy_rules(self, *, om_instance: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if om_instance is not None:
                rows = self.con.execute(
                    "SELECT * FROM sp21_om_policy_rule WHERE active=? AND (om_instance='' OR om_instance=?) ORDER BY policy_id, rule_id",
                    (self._b(True), str(om_instance).strip()),
                ).fetchall()
            else:
                rows = self.con.execute("SELECT * FROM sp21_om_policy_rule WHERE active=? ORDER BY policy_id, rule_id", (self._b(True),)).fetchall()
        return [{
            "rule_id": r["rule_id"], "policy_version": r["policy_version"],
            "policy_id": r["policy_id"], "policy_name": r["policy_name"],
            "source_type": r["source_type"], "subject_type": r["subject_type"],
            "subject_id": r["subject_id"], "grant_origin": r["grant_origin"],
            "grant_via": json.loads(r["grant_via_json"] or "[]"),
            "resource_type": r["resource_type"], "resource_scope_type": r["resource_scope_type"],
            "resource_scope_id": r["resource_scope_id"],
            "om_operations": json.loads(r["om_operations_json"] or "[]"),
            "ew_actions": json.loads(r["ew_actions_json"] or "[]"),
            "effect": r["effect"], "condition_expr": r["condition_expr"],
            "condition_supported": bool(r["condition_supported"]),
            "expires_at_ms": r["expires_at_ms"], "synced_at_ms": r["synced_at_ms"],
            "om_instance": r["om_instance"] if "om_instance" in r.keys() else "",
        } for r in rows]

    def _result(self, *, allowed: bool, decision: str, reason_code: str, http_status: int, reason_vi: str, om_decision: str, ew_decision: str, limit_decision: str, now_ms: int, matched_rules=None, unverified_conditions=None) -> dict[str, Any]:
        return {
            "allowed": bool(allowed),
            "decision": decision,
            "reason_code": reason_code,
            "http_status": int(http_status),
            "reason_vi": reason_vi,
            "policy_version": self.rt.policy_version,
            "evaluated_at_ms": now_ms,
            "om_decision": om_decision,
            "ew_decision": ew_decision,
            "limit_decision": limit_decision,
            "matched_rules": list(matched_rules or []),
            "unverified_conditions": list(unverified_conditions or []),
            "q26_status": "OPEN_UNDECIDED",
        }

    def evaluate(self, subject: dict[str, Any] | None, *, asset_id: str | None, asset_type: str = "table", action: str, domain: str | None = None, domains: list[Any] | None = None, om_instance: str | None = None, context: dict[str, Any] | None = None, policy_version: str | None = None) -> dict[str, Any]:
        ctx = context or {}
        now_ms = int(ctx.get("now_ms") if ctx.get("now_ms") is not None else _now_ms())

        if not subject:
            return self._result(allowed=False, decision="DENY", reason_code="UNAUTHENTICATED", http_status=401, reason_vi="Chưa xác thực chủ thể.", om_decision="UNCHECKED", ew_decision="DENY", limit_decision="UNCHECKED", now_ms=now_ms)
        if str(subject.get("principal_type") or "user").lower() == "bot":
            return self._result(allowed=False, decision="DENY", reason_code="BOT_TOKEN_FORBIDDEN_FOR_USER_AUTHZ", http_status=403, reason_vi="Không được dùng token bot đồng bộ để kiểm quyền người dùng.", om_decision="DENY", ew_decision="DENY", limit_decision="UNCHECKED", now_ms=now_ms)
        if not subject.get("active", False) or subject.get("revoked", False):
            return self._result(allowed=False, decision="DENY", reason_code="PRINCIPAL_INACTIVE_OR_REVOKED", http_status=403, reason_vi="Tài khoản đã ngừng hoạt động hoặc bị thu hồi.", om_decision="DENY", ew_decision="DENY", limit_decision="UNCHECKED", now_ms=now_ms)
        if action in RAW_ROW_FORBIDDEN_ACTIONS:
            return self._result(allowed=False, decision="DENY", reason_code="RAW_ROW_ACCESS_FORBIDDEN", http_status=403, reason_vi="Hệ thống cấm đọc hoặc xuất dữ liệu dòng thô.", om_decision="DENY", ew_decision="DENY", limit_decision="DENY", now_ms=now_ms)
        if policy_version is not None and str(policy_version) != str(self.rt.policy_version):
            return self._result(allowed=False, decision="DENY", reason_code="POLICY_VERSION_MISMATCH", http_status=403, reason_vi="Phiên bản chính sách đã thay đổi — cần kiểm tra lại.", om_decision="DENY", ew_decision="UNCHECKED", limit_decision="UNCHECKED", now_ms=now_ms)

        # F-109: Resolve target om_instance strictly from argument, canonical asset_id, or catalog row
        eff_domains = extract_domain_set(domains=domains, domain=domain)
        asset_known = False
        cat_asset = None
        target_instance = str(om_instance or "").strip() or None
        if not target_instance and asset_id:
            parsed_aid = parse_canonical_asset_id(asset_id)
            if parsed_aid:
                target_instance = parsed_aid[0]
        if asset_id:
            cat_asset = self.rt.catalog.get_asset_by_id(asset_id, om_instance=target_instance)
            if not cat_asset:
                cat_asset = self.rt.svc.fixture.get("assets_by_id", {}).get(asset_id)
            if cat_asset:
                asset_known = True
                if not target_instance and cat_asset.get("om_instance"):
                    target_instance = str(cat_asset["om_instance"]).strip() or None
                if not eff_domains:
                    eff_domains = extract_domain_set(
                        domains=cat_asset.get("domains"),
                        domain=cat_asset.get("primary_domain") or cat_asset.get("domain"),
                    )

        # F-109: Per-instance snapshot expiry check; if global expiry is also set, honor the stricter (earlier) deadline.
        exp_candidates = [
            v for v in (
                self._snapshot_expiry_by_instance.get(target_instance) if target_instance else None,
                self._snapshot_expires_at_ms,
            )
            if v is not None
        ]
        exp_ms = min(exp_candidates) if exp_candidates else None
        if exp_ms is not None and now_ms > exp_ms:
            return self._result(allowed=False, decision="DENY", reason_code="POLICY_SNAPSHOT_EXPIRED", http_status=403, reason_vi="Snapshot quyền OpenMetadata đã hết hạn — từ chối an toàn.", om_decision="DENY", ew_decision="UNCHECKED", limit_decision="UNCHECKED", now_ms=now_ms)

        # Production fail-closed when OM per-user effective permission has not been verified!
        if self.rt.svc.production_mode and not subject.get("om_permissions_verified", False):
            return self._result(
                allowed=False, decision="DENY", reason_code="UNVERIFIED_OM_USER_PERMISSIONS", http_status=403,
                reason_vi="Chưa xác minh được quyền hiệu lực theo người dùng từ OpenMetadata thật — từ chối an toàn (không dùng quyền bot đồng bộ).",
                om_decision="UNVERIFIED", ew_decision="UNCHECKED", limit_decision="UNCHECKED", now_ms=now_ms,
            )

        uid = str(subject.get("user_id") or "")
        # F-111: Immediately deny active sessions if user became inactive, deleted, or missing in a full snapshot for target_instance
        if target_instance:
            lc = self.rt.org.get_user_lifecycle(uid, om_instance=target_instance)
            if lc["known"] and (lc["deleted"] or not lc["active"]):
                return self._result(
                    allowed=False, decision="DENY", reason_code="PRINCIPAL_INACTIVE_OR_REVOKED", http_status=403,
                    reason_vi=f"Tài khoản '{uid}' đã ngừng hoạt động hoặc bị xóa khỏi '{target_instance}' ({lc['sync_status']}).",
                    om_decision="DENY", ew_decision="DENY", limit_decision="UNCHECKED", now_ms=now_ms,
                )

        # F-109: Strictly isolate effective teams & roles to target_instance (no cross-instance bleed)
        subject_teams = set(subject.get("teams") or [])
        subject_teams.update(self.rt.org.get_user_effective_teams(uid, om_instance=target_instance))
        subject_roles = set(subject.get("om_roles") or [])
        if target_instance:
            subject_roles.update(self.rt.org.get_user_effective_roles(uid, om_instance=target_instance))
        if subject.get("role"):
            subject_roles.add(str(subject["role"]))

        rules = self.list_policy_rules(om_instance=target_instance if target_instance else "")
        if not target_instance:
            # Demo fixture assets without om_instance still respect legacy global ("") and demo-sp21 rules
            rules = self.list_policy_rules()
        matched_allows: list[dict[str, Any]] = []
        matched_denies: list[dict[str, Any]] = []
        unverified_conds: list[dict[str, Any]] = []
        explicit_allow_required_for_asset = False
        expired_allow_seen = False

        for r in rules:
            # Scope match
            sc_t = r["resource_scope_type"]
            sc_id = r["resource_scope_id"]
            if sc_t == "asset_id" and asset_id != sc_id:
                continue
            if sc_t == "domain" and (not eff_domains or str(sc_id).strip().lower() not in eff_domains):
                continue
            if sc_t != "all" and sc_t not in ("asset_id", "domain"):
                continue
            # Action match (supports both single EW action and ACTION_GROUPS names such as view_metadata)
            acts = set(r["ew_actions"] or [])
            act_match = (
                "*" in acts
                or action in acts
                or (action in ACTION_GROUPS and bool(acts & ACTION_GROUPS[action]))
                or any(a in ACTION_GROUPS and action in ACTION_GROUPS[a] for a in acts)
            )
            if not act_match:
                continue
            if r["effect"] == "ALLOW" and "explicit_allow_required" in (r["grant_via"] or []):
                explicit_allow_required_for_asset = True
            # Subject match
            st = r["subject_type"]
            sid = r["subject_id"]
            sub_match = (
                (st == "USER" and sid in (uid, subject.get("om_id", "")))
                or (st == "TEAM" and sid in subject_teams)
                or (st == "ROLE" and sid in subject_roles)
            )
            if r["expires_at_ms"] is not None and now_ms > int(r["expires_at_ms"]):
                if sub_match and r["effect"] == "ALLOW":
                    expired_allow_seen = True
                continue
            if not sub_match:
                continue
            if not r["condition_supported"]:
                unverified_conds.append(r)
                if r["effect"] == "DENY":
                    return self._result(
                        allowed=False, decision="DENY", reason_code="UNVERIFIED_CONDITION", http_status=403,
                        reason_vi=f"Quy tắc DENY '{r['policy_id']}' có điều kiện chưa hỗ trợ — từ chối an toàn.",
                        om_decision="UNVERIFIED", ew_decision="UNCHECKED", limit_decision="UNCHECKED", now_ms=now_ms,
                        matched_rules=[r], unverified_conditions=unverified_conds,
                    )
                continue
            if r["effect"] == "DENY":
                matched_denies.append(r)
            else:
                matched_allows.append(r)

        if matched_denies:
            d0 = matched_denies[0]
            return self._result(
                allowed=False, decision="DENY", reason_code="EXPLICIT_DENY", http_status=403,
                reason_vi=f"Bị từ chối bởi chính sách '{d0['policy_id']}' ({d0['subject_type']}:{d0['subject_id']}) — DENY ưu tiên hơn ALLOW.",
                om_decision="DENY", ew_decision="UNCHECKED", limit_decision="UNCHECKED", now_ms=now_ms,
                matched_rules=matched_denies + matched_allows, unverified_conditions=unverified_conds,
            )

        if unverified_conds and not matched_allows:
            return self._result(
                allowed=False, decision="DENY", reason_code="UNVERIFIED_CONDITION", http_status=403,
                reason_vi="Chỉ tồn tại quy tắc ALLOW mang điều kiện chưa xác minh — từ chối an toàn.",
                om_decision="UNVERIFIED", ew_decision="UNCHECKED", limit_decision="UNCHECKED", now_ms=now_ms,
                matched_rules=unverified_conds, unverified_conditions=unverified_conds,
            )

        if explicit_allow_required_for_asset and not matched_allows:
            rc = "PERMISSION_EXPIRED" if expired_allow_seen else "DEFAULT_DENY"
            rv = "Quy tắc ALLOW trên tài sản này đã hết hạn — từ chối an toàn." if expired_allow_seen else "Không còn nhóm hoặc quy tắc ALLOW hợp lệ trên tài sản này."
            return self._result(
                allowed=False, decision="DENY", reason_code=rc, http_status=403,
                reason_vi=rv,
                om_decision="DEFAULT_DENY", ew_decision="UNCHECKED", limit_decision="UNCHECKED", now_ms=now_ms,
                matched_rules=[], unverified_conditions=unverified_conds,
            )

        # Layer 2: EW business permission (supports ACTION_GROUPS names)
        ew_perms = set(subject.get("permissions") or [])
        has_ew_perm = (bool(ew_perms & ACTION_GROUPS[action]) if action in ACTION_GROUPS else (action in ew_perms))
        if not has_ew_perm:
            role_name = str(subject.get("role") or "NoAccess")
            code = "Q26_ROLE_UNMAPPED" if role_name == "NoAccess" else "EW_PERMISSION_DENIED"
            return self._result(
                allowed=False, decision="DENY", reason_code=code, http_status=403,
                reason_vi=f"Vai trò EW '{role_name}' không có quyền thực hiện '{action}'.",
                om_decision=("ALLOW" if matched_allows else "IMPLICIT_DEMO_SCOPE"),
                ew_decision="DENY", limit_decision="UNCHECKED", now_ms=now_ms,
                matched_rules=matched_allows, unverified_conditions=unverified_conds,
            )

        # Layer 3: Domain scope across ALL asset domains (order-invariant; missing domain -> DEFAULT_DENY for non-wildcard users)
        if not matched_allows:
            if eff_domains:
                if not any(self.rt.svc.iam.domain_in_scope(subject, d) for d in eff_domains):
                    return self._result(
                        allowed=False, decision="DEFAULT_DENY", reason_code="DOMAIN_SCOPE_DENIED", http_status=403,
                        reason_vi=f"Tài khoản '{uid}' không có phạm vi trên các miền {eff_domains}.",
                        om_decision="DEFAULT_DENY", ew_decision="ALLOW", limit_decision="PASS", now_ms=now_ms,
                        matched_rules=[], unverified_conditions=unverified_conds,
                    )
            elif asset_known and "*" not in (subject.get("domains") or []):
                return self._result(
                    allowed=False, decision="DEFAULT_DENY", reason_code="MISSING_DOMAIN_DENIED", http_status=403,
                    reason_vi=f"Tài sản '{asset_id}' chưa được gán miền dữ liệu — từ chối mặc định.",
                    om_decision="DEFAULT_DENY", ew_decision="ALLOW", limit_decision="PASS", now_ms=now_ms,
                    matched_rules=[], unverified_conditions=unverified_conds,
                )

        return self._result(
            allowed=True, decision="ALLOW", reason_code="ALLOW", http_status=200,
            reason_vi="Đủ quyền hiệu lực (OM + EW + giới hạn cá nhân).",
            om_decision=("ALLOW" if matched_allows else "DEMO_DOMAIN_SCOPE"),
            ew_decision="ALLOW", limit_decision="PASS", now_ms=now_ms,
            matched_rules=matched_allows, unverified_conditions=unverified_conds,
        )

    def explain_access(self, requester: dict[str, Any] | None, *, target_user_id: str, asset_id: str, asset_type: str = "table", action: str = "view_asset", om_instance: str | None = None, context: dict[str, Any] | None = None) -> dict[str, Any]:
        if not requester or not requester.get("active"):
            return {"status_code": 401, "error": "Chưa xác thực người yêu cầu."}
        req_uid = str(requester.get("user_id") or "")
        is_admin = requester.get("role") == "Administrator" and "manage_governance" in (requester.get("permissions") or [])
        if target_user_id != req_uid and not is_admin:
            return {"status_code": 403, "error_code": "FORBIDDEN_INSPECT_OTHER_SUBJECT", "error": "Chỉ Quản trị viên mới được tra cứu quyền của người khác."}

        # Look up target subject (no auto-grant!)
        target = self.rt.svc.iam.users_by_id.get(target_user_id)
        if not target:
            om_u = next((u for u in self.rt.org.list_users_with_bindings(om_instance=om_instance) if u["om_user_id"] == target_user_id), None)
            if om_u:
                target = {
                    "user_id": om_u["om_user_id"], "om_id": om_u["om_user_id"], "display_name": om_u["display_name"],
                    "role": "NoAccess", "active": om_u["active"], "teams": om_u["team_ids"],
                    "domains": [d["name"] for d in om_u["domains"]], "permissions": [], "om_roles": [r["om_role_name"] for r in om_u["role_bindings"]],
                }
        if not target:
            return {"status_code": 404, "error": f"Không tìm thấy người dùng '{target_user_id}'."}
        if hasattr(self.rt.svc.iam, "effective"):
            target_full = {**target, "permissions": self.rt.svc.iam.effective(target)}
        else:
            target_full = dict(target)
        # Quyền xem bảng chỉ được hỏi OpenMetadata lúc chính người đó đăng nhập. Tra người khác thì phải giả định, và nói rõ trong kết quả.
        assumed = self.rt.svc.production_mode and target_user_id != req_uid
        target_full["revoked"] = target_user_id in getattr(self.rt.svc.iam, "revoked_user_ids", ())
        target_full["om_permissions_verified"] = assumed or bool(requester.get("om_permissions_verified"))

        # Look up asset domain from catalog or fixture (F-112: fail closed 409 on ambiguous bare FQN)
        asset_obj = self.rt.catalog.get_asset_by_id(asset_id, om_instance=om_instance)
        if not asset_obj:
            fqn_hits = self.rt.catalog.find_active_by_fqn(asset_id, om_instance=om_instance)
            if len(fqn_hits) > 1:
                return {
                    "status_code": 409,
                    "error_code": "AMBIGUOUS_ASSET_FQN",
                    "error": f"FQN '{asset_id}' trùng trên nhiều OpenMetadata instance — vui lòng truyền canonical asset_id hoặc om_instance.",
                    "candidates": [h["asset_id"] for h in fqn_hits],
                }
            if len(fqn_hits) == 1:
                asset_obj = fqn_hits[0]
        if not asset_obj:
            asset_obj = self.rt.svc.fixture.get("assets_by_id", {}).get(asset_id)
        if not asset_obj:
            asset_obj = next((a for a in self.rt.svc.fixture.get("assets", {}).values() if a.get("asset_id") == asset_id or a.get("fqn") == asset_id), None)
        eff_asset_id = str((asset_obj or {}).get("asset_id") or asset_id)
        eff_om_inst = (asset_obj or {}).get("om_instance") or om_instance
        eff_domains = extract_domain_set(
            domains=(asset_obj or {}).get("domains"),
            domain=(asset_obj or {}).get("primary_domain") or (asset_obj or {}).get("domain"),
        )
        eff_domain = eff_domains[0] if eff_domains else None

        # Anti-oracle: check if requester can see this asset BEFORE exposing asset metadata!
        req_view = self.evaluate(requester, asset_id=eff_asset_id, asset_type=asset_type, action="view_asset", domains=eff_domains, om_instance=eff_om_inst, context=context)
        redacted = (not req_view["allowed"]) or (asset_obj is None)
        asset_summary = None if redacted else {
            "asset_id": eff_asset_id, "om_instance": eff_om_inst, "fqn": asset_obj.get("fqn"), "name": asset_obj.get("name"),
            "asset_type": asset_obj.get("asset_type", "table"), "domain": eff_domain, "domains": eff_domains,
            "owner_status": asset_obj.get("owner_status"),
        }

        dec = self.evaluate(target_full, asset_id=eff_asset_id, asset_type=asset_type, action=action, domains=eff_domains, om_instance=eff_om_inst, context=context)
        matched = dec.get("matched_rules") or []
        if assumed and dec["allowed"]:
            dec = {**dec, "om_decision": "UNVERIFIED", "reason_vi": f"{dec['reason_vi']} Kết quả này chỉ đúng khi OpenMetadata cho người đó xem bảng; hệ thống kiểm tra điều đó lúc họ đăng nhập."}
        return {
            "status_code": 200,
            **dec,
            "target_subject_id": target_user_id,
            "asset_id": None if redacted else eff_asset_id,
            "asset_metadata_redacted": redacted,
            "asset_summary": asset_summary,
            "action": action,
            "direct_grants": [r for r in matched if r["effect"] == "ALLOW" and r["grant_origin"] == "DIRECT"],
            "inherited_grants": [r for r in matched if r["effect"] == "ALLOW" and r["grant_origin"] == "INHERITED"],
            "deny_sources": [r for r in matched if r["effect"] == "DENY"],
            "personal_limits": self.rt.svc.iam.account(target) if hasattr(self.rt.svc.iam, "account") and not self.rt.svc.production_mode else None,
            "verification_mode": ("ASSUMES_OM_VIEW" if assumed else "OM_SESSION" if target_full["om_permissions_verified"] else "UNVERIFIED") if self.rt.svc.production_mode else "OFFLINE_DECLARED_SIM",
        }

    def filter_lineage_graph(self, subject: dict[str, Any] | None, nodes: list[str], edges: list[dict[str, Any]] | None = None, *, om_instance: str | None = None) -> tuple[list[str], list[dict[str, Any]]]:
        allowed_nodes: list[str] = []
        assets_by_fqn = self.rt.svc.fixture.get("assets", {})
        for n in nodes or []:
            cat_a = self.rt.catalog.get_asset_by_id(n, om_instance=om_instance)
            if not cat_a:
                hits = self.rt.catalog.find_active_by_fqn(n, om_instance=om_instance)
                if len(hits) > 1:
                    # F-112: Ambiguous FQN without om_instance MUST fail closed (exclude from lineage graph)
                    continue
                if len(hits) == 1:
                    cat_a = hits[0]
            a = cat_a or assets_by_fqn.get(n)
            aid = str(a["asset_id"]) if a else str(n)
            eff_inst = (a or {}).get("om_instance") or om_instance
            doms = extract_domain_set(domains=(a or {}).get("domains"), domain=(a or {}).get("primary_domain") or (a or {}).get("domain")) if a else []
            if self.evaluate(subject, asset_id=aid, asset_type=str((a or {}).get("asset_type") or "table"), action="view_asset", domains=doms or None, om_instance=eff_inst)["allowed"]:
                allowed_nodes.append(n)
        allowed_set = set(allowed_nodes)
        allowed_edges = [
            e for e in (edges or [])
            if e.get("from") in allowed_set and e.get("to") in allowed_set
        ]
        return allowed_nodes, allowed_edges


class SP21GovernanceRuntime:
    """Facade hợp nhất SP-21.1 / SP-21.2 / SP-21.3 gắn trực tiếp vào SPM05OperatorService."""

    def __init__(self, svc):
        self.svc = svc
        self.con = svc.con
        self._lock = svc._lock
        self._is_pg = bool(getattr(svc.store, "backend_type", "") == "postgresql")
        self.policy_version = "sp21-v1"
        self._ver_seq = 1
        self.ensure_schema()
        self.org = SP21OrgIdentityGraph(self)
        self.catalog = SP21CatalogStore(self)
        self.pdp = SP21PolicyDecisionPoint(self)

    def bump_policy_version(self, reason: str = "") -> str:
        self._ver_seq += 1
        self.policy_version = f"sp21-v{self._ver_seq}"
        return self.policy_version

    def ensure_schema(self) -> None:
        with self._lock:
            if self._is_pg:
                import pathlib as _pl
                import sp08_runtime_core as sp08_core
                up_sql_path = _pl.Path(__file__).resolve().parent.parent / "deploy" / "migrations" / "up" / "007_sp21_om_governance_up.sql"
                if up_sql_path.is_file():
                    raw_pg_sql = up_sql_path.read_text(encoding="utf-8")
                    # Execute only CREATE TABLE / CREATE INDEX for sp21_* here; handle ALTER TABLE safely via information_schema below
                    pg_stmts = [
                        s for s in sp08_core._split_sql_statements(raw_pg_sql)
                        if not s.strip().upper().startswith("ALTER TABLE")
                        and "ix_spm05_" not in s
                    ]
                    for stmt in pg_stmts:
                        self.con.execute(stmt)
                else:
                    for stmt in sp08_core._split_sql_statements(SP21_SCHEMA_SQL):
                        self.con.execute(stmt)
                try:
                    existing_cols = {
                        (str(r["table_name"]), str(r["column_name"]))
                        for r in self.con.execute(
                            "SELECT table_name, column_name FROM information_schema.columns "
                            "WHERE table_schema = current_schema() AND table_name IN ('spm05_incident','spm05_monitor','spm05_plan','sp21_om_policy_rule','sp21_om_user_membership')"
                        ).fetchall()
                    }
                    has_info_schema = True
                except Exception:
                    existing_cols = set()
                    has_info_schema = False
                up_008_path = _pl.Path(__file__).resolve().parent.parent / "deploy" / "migrations" / "up" / "008_sp21_1_canonical_asset_id_up.sql"
                if up_008_path.is_file():
                    for stmt in sp08_core._split_sql_statements(up_008_path.read_text(encoding="utf-8")):
                        if stmt.strip().upper().startswith("DO $$") and not has_info_schema:
                            continue
                        self.con.execute(stmt)
                if has_info_schema:
                    up_009_path = _pl.Path(__file__).resolve().parent.parent / "deploy" / "migrations" / "up" / "009_sp21_2_instance_isolation_up.sql"
                    if up_009_path.is_file():
                        for stmt in sp08_core._split_sql_statements(up_009_path.read_text(encoding="utf-8")):
                            self.con.execute(stmt)
                    for tbl, col in (
                        ("spm05_incident", "asset_id"),
                        ("spm05_incident", "owner_team_id"),
                        ("spm05_incident", "oncall_team_id"),
                        ("spm05_monitor", "asset_id"),
                        ("spm05_plan", "asset_id"),
                    ):
                        if (tbl, col) not in existing_cols:
                            self.con.execute(f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS {col} TEXT")
                    self.con.execute("CREATE INDEX IF NOT EXISTS ix_spm05_inc_asset_id ON spm05_incident(asset_id)")
                    self.con.execute("CREATE INDEX IF NOT EXISTS ix_spm05_mon_asset_id ON spm05_monitor(asset_id)")
            else:
                self.con.executescript(SP21_SCHEMA_SQL)
                for tbl, col, ddl in (
                    ("spm05_incident", "asset_id", "TEXT"),
                    ("spm05_incident", "owner_team_id", "TEXT"),
                    ("spm05_incident", "oncall_team_id", "TEXT"),
                    ("spm05_monitor", "asset_id", "TEXT"),
                    ("spm05_plan", "asset_id", "TEXT"),
                    ("sp21_om_policy_rule", "om_instance", "TEXT NOT NULL DEFAULT ''"),
                    ("sp21_om_user_membership", "sync_status", "TEXT NOT NULL DEFAULT 'ACTIVE'"),
                ):
                    cols = {r["name"] for r in self.con.execute(f"PRAGMA table_info({tbl})").fetchall()}
                    if col not in cols:
                        self.con.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {ddl}")
            self.con.commit()

    def load_demo_contract_fixture(self) -> dict[str, Any]:
        if self.svc.production_mode:
            return {"status_code": 403, "error": "Cấm nạp OM_CONTRACT_FIXTURE_DEMO ở chế độ production."}
        fx = build_sp21_demo_org_fixture()
        t_res = self.org.ingest_teams(fx["teams"], om_instance="demo-sp21", om_version=fx["om_version"], source=fx["source"])
        u_res = self.org.ingest_users(fx["users"], om_instance="demo-sp21", om_version=fx["om_version"], source=fx["source"])
        return {
            "status_code": 200, "source": fx["source"], "synthetic_fixture": True,
            "teams_count": len(t_res["teams"]), "users_count": len(u_res), "om_version": fx["om_version"],
        }

    def backup_sp20_limits(self, *, migrated_by: str = "system") -> dict[str, Any]:
        if self.svc.production_mode:
            return {"status_code": 403, "error": "SP-20 demo limits không hoạt động ở chế độ production."}
        batch_id = f"SP20BK-{uuid.uuid4().hex[:8].upper()}"
        now = _now_iso()
        count = 0
        with self._lock:
            rows = self.con.execute("SELECT k, v FROM spm05_meta WHERE k LIKE 'limits:%'").fetchall()
            for r in rows:
                uid = str(r["k"]).split(":", 1)[1]
                payload = json.loads(r["v"] or "{}")
                denied = list(payload.get("denied") or [])
                expanded = set(denied)
                for k in denied:
                    expanded.update(spm05_iam.LIMITS.get(k, ()))
                self.con.execute(
                    "INSERT INTO sp21_sp20_limit_backup("
                    "backup_id,migration_batch_id,user_id,legacy_meta_key,unit,group_code,"
                    "denied_json,expanded_denied_json,sp20_version,raw_payload_json,status,production_mode,migrated_by,backed_up_at"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        f"BK-{uuid.uuid4().hex[:8].upper()}", batch_id, uid, str(r["k"]),
                        str(payload.get("unit") or "central"), str(payload.get("group") or "BIZ"),
                        json.dumps(denied, ensure_ascii=False), json.dumps(sorted(expanded), ensure_ascii=False),
                        int(payload.get("version") or 0), str(r["v"] or "{}"),
                        "BACKED_UP", 0, migrated_by, now,
                    ),
                )
                count += 1
            self.con.commit()
        return {"status_code": 200, "migration_batch_id": batch_id, "backed_up_count": count}

    def restore_sp20_limits(self, batch_id: str, *, actor_id: str = "system") -> dict[str, Any]:
        if self.svc.production_mode:
            return {"status_code": 403, "error": "Cấm khôi phục SP-20 demo limits ở chế độ production."}
        now = _now_iso()
        restored = 0
        with self._lock:
            rows = self.con.execute("SELECT * FROM sp21_sp20_limit_backup WHERE migration_batch_id=?", (batch_id,)).fetchall()
            if not rows:
                return {"status_code": 404, "error": f"Không tìm thấy batch backup '{batch_id}'"}
            for r in rows:
                payload = json.loads(r["raw_payload_json"] or "{}")
                self.con.execute("DELETE FROM spm05_meta WHERE k=?", (r["legacy_meta_key"],))
                self.con.execute("INSERT INTO spm05_meta(k, v) VALUES(?, ?)", (r["legacy_meta_key"], r["raw_payload_json"]))
                if hasattr(self.svc.iam, "limits"):
                    self.svc.iam.limits[str(r["user_id"])] = payload
                self.con.execute("UPDATE sp21_sp20_limit_backup SET status='ROLLED_BACK', rolled_back_at=? WHERE backup_id=?", (now, r["backup_id"]))
                restored += 1
            self.svc._audit(actor_id, "Administrator", "sp21_sp20_limits_restored", "sp20_backup", batch_id, "all", "BACKED_UP", "ROLLED_BACK", f"Khôi phục {restored} giới hạn SP-20 không nâng quyền")
            self.con.commit()
        self.bump_policy_version(f"sp20_restored:{batch_id}")
        return {"status_code": 200, "migration_batch_id": batch_id, "restored_count": restored}

    def migrate_legacy_asset_ids(self, *, actor_id: str = "system") -> dict[str, Any]:
        """SP-21.1 / SP-21.2 (F-106/F-110): Chuyển đổi & đối soát idempotent asset_id 2 phần -> 3 phần trên TOÀN BỘ 5 bảng nghiệp vụ."""
        now = _now_iso()
        migrated = 0
        reconciled_refs = 0
        skipped_conflicts = 0
        with self._lock:
            rows = self.con.execute(
                "SELECT asset_id, om_instance, om_entity_type, om_entity_id FROM sp21_om_asset_catalog"
            ).fetchall()
            legacy_rows = [
                r for r in rows
                if str(r["asset_id"]) == f"{r['om_entity_type']}:{r['om_entity_id']}"
            ]
            for r in legacy_rows:
                old_id = str(r["asset_id"])
                new_id = canonical_asset_id(r["om_instance"], r["om_entity_type"], r["om_entity_id"])
                exists = self.con.execute("SELECT 1 FROM sp21_om_asset_catalog WHERE asset_id=?", (new_id,)).fetchone()
                if exists:
                    skipped_conflicts += 1
                    continue
                self.con.execute("DELETE FROM sp21_asset_id_migration_map WHERE new_asset_id=?", (new_id,))
                self.con.execute(
                    "INSERT INTO sp21_asset_id_migration_map(new_asset_id,old_asset_id,om_instance,om_entity_type,om_entity_id,migrated_at) "
                    "VALUES(?,?,?,?,?,?)",
                    (new_id, old_id, r["om_instance"], r["om_entity_type"], r["om_entity_id"], now),
                )
                self.con.execute("UPDATE sp21_om_asset_catalog SET asset_id=?, updated_at=? WHERE asset_id=?", (new_id, now, old_id))
                migrated += 1

            # F-110: Always reconcile ALL unambiguous entries recorded in sp21_asset_id_migration_map
            # (covers SQL 008 running on catalog before Python helper or interrupted upgrades).
            map_rows = self.con.execute(
                "SELECT new_asset_id, old_asset_id, om_instance FROM sp21_asset_id_migration_map"
            ).fetchall()
            old_counts: dict[str, int] = {}
            for mr in map_rows:
                oid = str(mr["old_asset_id"])
                old_counts[oid] = old_counts.get(oid, 0) + 1
            for mr in map_rows:
                old_id = str(mr["old_asset_id"])
                new_id = str(mr["new_asset_id"])
                if old_counts[old_id] != 1:
                    continue
                for _tbl in ("spm05_monitor", "spm05_incident", "spm05_plan"):
                    cur = self.con.execute(f"UPDATE {_tbl} SET asset_id=? WHERE asset_id=?", (new_id, old_id))
                    reconciled_refs += int(cur.rowcount or 0)
                cur_pol = self.con.execute(
                    "UPDATE sp21_om_policy_rule SET resource_scope_id=? WHERE resource_scope_type='asset_id' AND resource_scope_id=?",
                    (new_id, old_id),
                )
                reconciled_refs += int(cur_pol.rowcount or 0)
            if migrated or reconciled_refs:
                self.svc._audit(
                    actor_id, "Administrator", "sp21_2_asset_id_migrated",
                    "asset_catalog", "migration-008", "all",
                    "LEGACY_2PART", "CANONICAL_3PART",
                    f"Chuyển đổi {migrated} asset_id, đối soát {reconciled_refs} tham chiếu (bỏ qua xung đột: {skipped_conflicts})",
                )
            self.con.commit()
        if migrated or reconciled_refs:
            self.bump_policy_version("asset_id_migrated")
        return {
            "status_code": 200,
            "migrated_count": migrated,
            "reconciled_refs": reconciled_refs,
            "skipped_conflicts": skipped_conflicts,
        }

    def rollback_canonical_asset_ids(self, *, actor_id: str = "system") -> dict[str, Any]:
        """SP-21.1 / SP-21.2 (F-106/F-110): Rollback asset_id trên TOÀN BỘ 5 bảng nghiệp vụ khi không xung đột khóa chính."""
        now = _now_iso()
        restored = 0
        restored_refs = 0
        skipped_conflicts = 0
        with self._lock:
            rows = self.con.execute(
                "SELECT new_asset_id, old_asset_id, om_instance, om_entity_type, om_entity_id FROM sp21_asset_id_migration_map"
            ).fetchall()
            old_counts: dict[str, int] = {}
            for r in rows:
                old_id = str(r["old_asset_id"])
                old_counts[old_id] = old_counts.get(old_id, 0) + 1
            for r in rows:
                new_id = str(r["new_asset_id"])
                old_id = str(r["old_asset_id"])
                if old_counts[old_id] != 1:
                    skipped_conflicts += 1
                    continue
                exists_old = self.con.execute("SELECT 1 FROM sp21_om_asset_catalog WHERE asset_id=?", (old_id,)).fetchone()
                if exists_old:
                    skipped_conflicts += 1
                    continue
                cur = self.con.execute(
                    "UPDATE sp21_om_asset_catalog SET asset_id=?, updated_at=? WHERE asset_id=?",
                    (old_id, now, new_id),
                )
                if cur.rowcount:
                    for _tbl in ("spm05_monitor", "spm05_incident", "spm05_plan"):
                        c_ref = self.con.execute(f"UPDATE {_tbl} SET asset_id=? WHERE asset_id=?", (old_id, new_id))
                        restored_refs += int(c_ref.rowcount or 0)
                    c_pol = self.con.execute(
                        "UPDATE sp21_om_policy_rule SET resource_scope_id=? WHERE resource_scope_type='asset_id' AND resource_scope_id=?",
                        (old_id, new_id),
                    )
                    restored_refs += int(c_pol.rowcount or 0)
                    self.con.execute("DELETE FROM sp21_asset_id_migration_map WHERE new_asset_id=?", (new_id,))
                    restored += 1
            if restored or restored_refs:
                self.svc._audit(
                    actor_id, "Administrator", "sp21_2_asset_id_rolled_back",
                    "asset_catalog", "migration-008", "all",
                    "CANONICAL_3PART", "LEGACY_2PART",
                    f"Khôi phục {restored} asset_id, {restored_refs} tham chiếu về dạng 2 phần cũ (bỏ qua xung đột: {skipped_conflicts})",
                )
            self.con.commit()
        if restored or restored_refs:
            self.bump_policy_version("asset_id_rolled_back")
        return {
            "status_code": 200,
            "restored_count": restored,
            "restored_refs": restored_refs,
            "skipped_conflicts": skipped_conflicts,
        }
