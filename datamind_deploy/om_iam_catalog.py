"""SP-02 (Offline): IAM, Catalog multi-owner storage, migration + rollback, Q-26 RBAC.

Phạm vi thuần offline (chỉ dùng fixture và SQLite cục bộ, không gọi mạng hay OpenMetadata thật).
Nguyên tắc bắt buộc theo docs/SP01_OM_OFFLINE.md:
- Dùng asset_id (UUID) làm khóa ổn định; FQN đầy đủ để gọi API.
- Lưu nhiều owner theo (owner_id, owner_type) gồm cả team và user.
- KHÔNG BAO GIỜ suy ra quyền truy cập từ danh sách owner (owner != permission).
- Phiên người dùng quyết định thao tác xem/nhận việc/đóng; bot chỉ phục vụ đồng bộ kỹ thuật.
- Ma trận quyền dưới đây là ĐỀ XUẤT theo Q-26 (chưa chốt chính thức từ cấp có thẩm quyền).
"""
from copy import deepcopy
from datetime import datetime, timezone
import json
import sqlite3

MIGRATION_ID = "sp02_om_iam_catalog_v1"
DEFAULT_TRIAGE_QUEUE = "dq-triage-unassigned"

# Đề xuất ma trận quyền theo Q-26 (trạng thái: chờ chốt nghiệp vụ / bảo mật trên DEV).
Q26_PROPOSED_PERMISSION_MATRIX = {
    "status": "PROPOSED_PENDING_Q26",
    "note": "Đề xuất theo Q-26 cho thử nghiệm offline; cần xác nhận trên OpenMetadata/IdP tại SP-06.",
    "roles": {
        "viewer": {
            "principal_types": ("user",),
            "actions": (
                "view_catalog",
                "view_incident",
                "view_evidence_aggregate",
            ),
            "denied_explicit": (
                "claim_incident",
                "reassign_incident",
                "manual_close_incident",
                "view_raw_rows",
                "publish_test_result",
            ),
        },
        "operator": {
            "principal_types": ("user",),
            "actions": (
                "view_catalog",
                "view_incident",
                "view_evidence_aggregate",
                "claim_incident",
                "reassign_incident",
                "request_ai_advice",
                "trigger_remeasure",
                "manual_close_incident",
            ),
            "denied_explicit": (
                "view_raw_rows",
                "upsert_test_case",
                "publish_test_result",
                "manage_policies",
            ),
        },
        "steward": {
            "principal_types": ("user",),
            "actions": (
                "view_catalog",
                "view_incident",
                "view_evidence_aggregate",
                "claim_incident",
                "reassign_incident",
                "request_ai_advice",
                "trigger_remeasure",
                "manual_close_incident",
                "edit_asset_metadata",
                "approve_tier_override",
            ),
            "denied_explicit": (
                "view_raw_rows",
                "publish_test_result",
            ),
        },
        "admin": {
            "principal_types": ("user",),
            "actions": (
                "view_catalog",
                "view_incident",
                "view_evidence_aggregate",
                "claim_incident",
                "reassign_incident",
                "request_ai_advice",
                "trigger_remeasure",
                "manual_close_incident",
                "edit_asset_metadata",
                "approve_tier_override",
                "manage_policies",
            ),
            "denied_explicit": (
                "view_raw_rows",
                "auto_close_without_verification",
            ),
        },
        "bot_sync": {
            "principal_types": ("bot",),
            "actions": (
                "sync_catalog_read",
                "upsert_test_case",
                "publish_test_result",
            ),
            "denied_explicit": (
                "claim_incident",
                "reassign_incident",
                "manual_close_incident",
                "view_raw_rows",
                "request_ai_advice",
                "manage_policies",
            ),
        },
    },
}


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def migrate_up(con):
    """Áp dụng schema SP-02 cho kho catalog nhiều owner và lịch sử đổi tên (idempotent)."""
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS om_schema_migrations (
            migration_id TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL,
            description TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS om_catalog_assets (
            asset_id TEXT PRIMARY KEY,
            fqn TEXT NOT NULL UNIQUE,
            table_name TEXT NOT NULL,
            schema_name TEXT NOT NULL,
            domain_fqn TEXT NOT NULL DEFAULT '',
            tier INTEGER,
            missing_owner INTEGER NOT NULL DEFAULT 0,
            triage_queue TEXT NOT NULL DEFAULT '',
            renamed_from_fqn TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS om_asset_owners (
            asset_id TEXT NOT NULL,
            owner_id TEXT NOT NULL,
            owner_type TEXT NOT NULL CHECK (owner_type IN ('user', 'team')),
            owner_name TEXT NOT NULL,
            owner_fqn TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (asset_id, owner_id, owner_type),
            FOREIGN KEY (asset_id) REFERENCES om_catalog_assets(asset_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS om_asset_fqn_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_id TEXT NOT NULL,
            old_fqn TEXT NOT NULL,
            new_fqn TEXT NOT NULL,
            changed_at TEXT NOT NULL,
            FOREIGN KEY (asset_id) REFERENCES om_catalog_assets(asset_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS om_lineage_edges (
            upstream_asset_id TEXT NOT NULL,
            downstream_asset_id TEXT NOT NULL,
            downstream_fqn TEXT NOT NULL,
            downstream_name TEXT NOT NULL,
            downstream_type TEXT NOT NULL DEFAULT 'dashboard',
            PRIMARY KEY (upstream_asset_id, downstream_asset_id),
            FOREIGN KEY (upstream_asset_id) REFERENCES om_catalog_assets(asset_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS om_governance_audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            at TEXT NOT NULL,
            actor_id TEXT NOT NULL,
            actor_type TEXT NOT NULL DEFAULT '',
            action TEXT NOT NULL,
            asset_id TEXT NOT NULL DEFAULT '',
            asset_fqn TEXT NOT NULL DEFAULT '',
            target_id TEXT NOT NULL DEFAULT '',
            outcome TEXT NOT NULL,
            reason TEXT NOT NULL DEFAULT '',
            before_state_json TEXT NOT NULL DEFAULT '{}',
            after_state_json TEXT NOT NULL DEFAULT '{}'
        );
        """
    )
    con.execute(
        """
        INSERT OR IGNORE INTO om_schema_migrations(migration_id, applied_at, description)
        VALUES(?, ?, ?)
        """,
        (MIGRATION_ID, _now_iso(), "SP-02 multi-owner OM catalog, FQN rename history, lineage"),
    )
    con.commit()
    return MIGRATION_ID


def migrate_down(con):
    """Quay lui hoàn toàn schema SP-02 (chỉ gỡ các bảng do SP-02 tạo)."""
    con.execute("PRAGMA foreign_keys = OFF")
    for tbl in (
        "om_governance_audit",
        "om_lineage_edges",
        "om_asset_fqn_history",
        "om_asset_owners",
        "om_catalog_assets",
    ):
        con.execute(f"DROP TABLE IF EXISTS {tbl}")
    row = con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='om_schema_migrations'"
    ).fetchone()
    if row:
        con.execute("DELETE FROM om_schema_migrations WHERE migration_id = ?", (MIGRATION_ID,))
    con.commit()
    con.execute("PRAGMA foreign_keys = ON")
    return True


def build_sp02_fixture():
    """Bộ fixture chuẩn theo tình huống nghiệm thu trong docs/SP01_OM_OFFLINE.md."""
    return {
        "domains": [
            {"id": "dom-sales", "fqn": "sales", "name": "Kinh doanh (Sales)"},
            {"id": "dom-archive", "fqn": "archive", "name": "Lưu trữ (Archive)"},
            {"id": "dom-exec", "fqn": "executive", "name": "Điều hành (Executive)"},
            {"id": "dom-finance", "fqn": "finance", "name": "Tài chính (Finance)"},
        ],
        "teams": [
            {
                "id": "team-ops-001",
                "name": "Ops",
                "fullyQualifiedName": "Ops",
                "teamType": "Group",
                "member_ids": ["user-minh-001", "user-lan-002"],
            },
            {
                "id": "team-fin-002",
                "name": "Finance",
                "fullyQualifiedName": "Finance",
                "teamType": "Group",
                "member_ids": ["user-huy-003"],
            },
        ],
        "policies": [
            {
                "id": "pol-sales-ops",
                "name": "SalesOpsPolicy",
                "effect": "allow",
                "domains": ["sales", "executive"],
                "teams": ["team-ops-001"],
                "roles": ["operator", "steward", "viewer"],
            },
            {
                "id": "pol-fin-ops",
                "name": "FinanceOpsPolicy",
                "effect": "allow",
                "domains": ["finance"],
                "teams": ["team-fin-002"],
                "roles": ["operator", "viewer"],
            },
            {
                "id": "pol-ew-bot",
                "name": "EWSyncBotPolicy",
                "effect": "allow",
                "domains": ["sales", "archive", "executive"],
                "teams": [],
                "roles": ["bot_sync"],
            },
        ],
        "principals": {
            "user-minh-001": {
                "id": "user-minh-001",
                "name": "minh.ops",
                "display_name": "Minh (Trực Ops)",
                "principal_type": "user",
                "team_ids": ["team-ops-001"],
                "roles": ["operator"],
                "active": True,
                "revoked_at": None,
            },
            "user-lan-002": {
                "id": "user-lan-002",
                "name": "lan.steward",
                "display_name": "Lan (Data Steward)",
                "principal_type": "user",
                "team_ids": ["team-ops-001"],
                "roles": ["steward"],
                "active": True,
                "revoked_at": None,
            },
            "user-lan-owner-only": {
                "id": "user-lan-owner-only",
                "name": "lan.owner_no_role",
                "display_name": "Lan (Chỉ ghi owner, chưa cấp role/policy)",
                "principal_type": "user",
                "team_ids": [],
                "roles": [],
                "active": True,
                "revoked_at": None,
            },
            "user-huy-003": {
                "id": "user-huy-003",
                "name": "huy.finance",
                "display_name": "Huy (Ngoài phạm vi - Finance)",
                "principal_type": "user",
                "team_ids": ["team-fin-002"],
                "roles": ["operator"],
                "active": True,
                "revoked_at": None,
            },
            "user-nam-004": {
                "id": "user-nam-004",
                "name": "nam.revoked",
                "display_name": "Nam (Đã thu hồi quyền)",
                "principal_type": "user",
                "team_ids": ["team-ops-001"],
                "roles": ["operator"],
                "active": False,
                "revoked_at": "2026-12-20T00:00:00Z",
            },
            "bot-ew-sync-001": {
                "id": "bot-ew-sync-001",
                "name": "ew-sync-bot",
                "display_name": "Bot đồng bộ EW",
                "principal_type": "bot",
                "team_ids": [],
                "roles": ["bot_sync"],
                "active": True,
                "revoked_at": None,
            },
        },
        "tables": [
            {
                "id": "tbl-sales-orders-001",
                "name": "orders",
                "fullyQualifiedName": "svc.db.sales.orders",
                "databaseSchema": {"name": "sales"},
                "domain": {"fullyQualifiedName": "sales", "name": "Kinh doanh"},
                "tags": [{"tagFQN": "Tier.Tier1"}],
                "owners": [
                    {"id": "team-ops-001", "type": "team", "name": "Ops", "fullyQualifiedName": "Ops"},
                    {"id": "user-lan-002", "type": "user", "name": "Lan", "fullyQualifiedName": "lan.steward"},
                ],
            },
            {
                "id": "tbl-archive-orders-002",
                "name": "orders",
                "fullyQualifiedName": "svc.db.archive.orders",
                "databaseSchema": {"name": "archive"},
                "domain": {"fullyQualifiedName": "archive", "name": "Lưu trữ"},
                "tags": [{"tagFQN": "Tier.Tier3"}],
                "owners": [],
            },
        ],
        "downstream_reports": [
            {
                "id": "rpt-001",
                "fqn": "bi.dash.sales.rpt_daily_orders",
                "name": "Báo cáo đơn hàng ngày",
                "type": "dashboard",
                "domain": "sales",
            },
            {
                "id": "rpt-002",
                "fqn": "bi.dash.sales.rpt_sla_fulfillment",
                "name": "Báo cáo SLA giao vận",
                "type": "dashboard",
                "domain": "sales",
            },
            {
                "id": "rpt-003",
                "fqn": "bi.dash.exec.rpt_revenue_exec",
                "name": "Báo cáo doanh thu điều hành",
                "type": "dashboard",
                "domain": "executive",
            },
        ],
        "lineage": [
            {"upstream_asset_id": "tbl-sales-orders-001", "downstream_asset_id": "rpt-001"},
            {"upstream_asset_id": "tbl-sales-orders-001", "downstream_asset_id": "rpt-002"},
            {"upstream_asset_id": "tbl-sales-orders-001", "downstream_asset_id": "rpt-003"},
        ],
    }


def _extract_tier_from_tags(tags):
    for tag in tags or []:
        fqn = str(tag.get("tagFQN") or "")
        if fqn.startswith("Tier.Tier"):
            try:
                return int(fqn.replace("Tier.Tier", ""))
            except ValueError:
                pass
    return None


def _normalize_owner_refs(table_item):
    raw = table_item.get("owner_refs")
    if raw is None:
        raw = table_item.get("owners")
    if not raw and table_item.get("owner") and isinstance(table_item["owner"], dict):
        raw = [table_item["owner"]]
    out = []
    seen = set()
    for ref in raw or []:
        if not isinstance(ref, dict):
            continue
        oid = str(ref.get("id") or "").strip()
        otype = str(ref.get("type") or "").strip().lower()
        oname = str(ref.get("name") or "").strip()
        ofqn = str(ref.get("fullyQualifiedName") or oname).strip()
        if not oid or otype not in ("user", "team") or not oname:
            raise ValueError(f"owner_ref thiếu id/type/name hợp lệ: {ref!r}")
        key = (oid, otype)
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "id": oid,
            "type": otype,
            "name": oname,
            "fullyQualifiedName": ofqn,
        })
    return out


class CatalogRepository:
    """Kho catalog offline keyed bằng asset_id (UUID) và hỗ trợ nhiều owner."""

    def __init__(self, con, default_triage_queue=DEFAULT_TRIAGE_QUEUE):
        self.con = con
        self.con.row_factory = sqlite3.Row
        self.default_triage_queue = default_triage_queue
        migrate_up(self.con)

    def upsert_table(self, table_item):
        asset_id = str(table_item.get("id") or table_item.get("asset_id") or "").strip()
        fqn = str(table_item.get("fullyQualifiedName") or table_item.get("fqn") or "").strip()
        table_name = str(table_item.get("name") or table_item.get("table_name") or "").strip()
        if not asset_id or not fqn or not table_name:
            raise ValueError("Bảng phải có đủ asset_id (id), fullyQualifiedName (fqn) và name")

        schema_name = str((table_item.get("databaseSchema") or {}).get("name") or "").strip()
        if not schema_name and len(fqn.split(".")) >= 2:
            schema_name = fqn.split(".")[-2]
        dom = table_item.get("domain") or {}
        domain_fqn = str(dom.get("fullyQualifiedName") or dom.get("name") or table_item.get("domain_fqn") or "").strip()
        tier = table_item.get("tier")
        if tier is None:
            tier = _extract_tier_from_tags(table_item.get("tags"))

        owners = _normalize_owner_refs(table_item)
        missing_owner = 0 if owners else 1
        # Thiếu owner -> gắn hàng đợi triage tường minh, KHÔNG đoán owner từ bảng khác/schema.
        triage_queue = self.default_triage_queue if missing_owner else ""
        now = _now_iso()

        existing = self.con.execute(
            "SELECT fqn, renamed_from_fqn FROM om_catalog_assets WHERE asset_id = ?",
            (asset_id,),
        ).fetchone()
        renamed_from = ""
        if existing:
            prev_fqn = existing["fqn"]
            renamed_from = existing["renamed_from_fqn"]
            if prev_fqn != fqn:
                renamed_from = prev_fqn
                self.con.execute(
                    """
                    INSERT INTO om_asset_fqn_history(asset_id, old_fqn, new_fqn, changed_at)
                    VALUES(?, ?, ?, ?)
                    """,
                    (asset_id, prev_fqn, fqn, now),
                )
            self.con.execute(
                """
                UPDATE om_catalog_assets
                   SET fqn = ?, table_name = ?, schema_name = ?, domain_fqn = ?,
                       tier = ?, missing_owner = ?, triage_queue = ?,
                       renamed_from_fqn = ?, status = 'active', updated_at = ?
                 WHERE asset_id = ?
                """,
                (fqn, table_name, schema_name, domain_fqn, tier, missing_owner,
                 triage_queue, renamed_from, now, asset_id),
            )
        else:
            self.con.execute(
                """
                INSERT INTO om_catalog_assets(
                    asset_id, fqn, table_name, schema_name, domain_fqn, tier,
                    missing_owner, triage_queue, renamed_from_fqn, status, updated_at
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
                """,
                (asset_id, fqn, table_name, schema_name, domain_fqn, tier,
                 missing_owner, triage_queue, "", now),
            )

        self.con.execute("DELETE FROM om_asset_owners WHERE asset_id = ?", (asset_id,))
        for ref in owners:
            self.con.execute(
                """
                INSERT INTO om_asset_owners(asset_id, owner_id, owner_type, owner_name, owner_fqn)
                VALUES(?, ?, ?, ?, ?)
                """,
                (asset_id, ref["id"], ref["type"], ref["name"], ref["fullyQualifiedName"]),
            )
        self.con.commit()
        return self.get_by_id(asset_id)

    def sync_fixture(self, fixture):
        reports_by_id = {r["id"]: r for r in fixture.get("downstream_reports", [])}
        synced = []
        for tbl in fixture.get("tables", []):
            synced.append(self.upsert_table(tbl))
        for edge in fixture.get("lineage", []):
            up_id = edge["upstream_asset_id"]
            dn_id = edge["downstream_asset_id"]
            rep = reports_by_id.get(dn_id, {})
            self.con.execute(
                """
                INSERT OR REPLACE INTO om_lineage_edges(
                    upstream_asset_id, downstream_asset_id, downstream_fqn, downstream_name, downstream_type
                ) VALUES(?, ?, ?, ?, ?)
                """,
                (
                    up_id,
                    dn_id,
                    rep.get("fqn", dn_id),
                    rep.get("name", dn_id),
                    rep.get("type", "dashboard"),
                ),
            )
        self.con.commit()
        return synced

    def _hydrate(self, row):
        if row is None:
            return None
        d = dict(row)
        owners = [
            {
                "id": o["owner_id"],
                "type": o["owner_type"],
                "name": o["owner_name"],
                "fullyQualifiedName": o["owner_fqn"],
            }
            for o in self.con.execute(
                """
                SELECT owner_id, owner_type, owner_name, owner_fqn
                  FROM om_asset_owners
                 WHERE asset_id = ?
                 ORDER BY owner_type, owner_id
                """,
                (d["asset_id"],),
            ).fetchall()
        ]
        history = [
            dict(h)
            for h in self.con.execute(
                "SELECT old_fqn, new_fqn, changed_at FROM om_asset_fqn_history WHERE asset_id = ? ORDER BY id",
                (d["asset_id"],),
            ).fetchall()
        ]
        downstream = [
            dict(e)
            for e in self.con.execute(
                """
                SELECT downstream_asset_id AS id, downstream_fqn AS fqn,
                       downstream_name AS name, downstream_type AS type
                  FROM om_lineage_edges
                 WHERE upstream_asset_id = ?
                 ORDER BY downstream_asset_id
                """,
                (d["asset_id"],),
            ).fetchall()
        ]
        d["owner_refs"] = owners
        d["owner"] = owners[0]["name"] if owners else ""
        d["missing_owner"] = bool(d["missing_owner"])
        d["fqn_history"] = history
        d["downstream_impacts"] = downstream
        return d

    def get_by_id(self, asset_id):
        row = self.con.execute(
            "SELECT * FROM om_catalog_assets WHERE asset_id = ?",
            (asset_id,),
        ).fetchone()
        return self._hydrate(row)

    def get_by_fqn(self, fqn, include_renamed_alias=True):
        row = self.con.execute(
            "SELECT * FROM om_catalog_assets WHERE fqn = ?",
            (fqn,),
        ).fetchone()
        if row:
            return self._hydrate(row)
        if include_renamed_alias:
            h = self.con.execute(
                "SELECT asset_id FROM om_asset_fqn_history WHERE old_fqn = ? ORDER BY id DESC LIMIT 1",
                (fqn,),
            ).fetchone()
            if h:
                return self.get_by_id(h["asset_id"])
        return None

    def list_by_short_name(self, table_name):
        rows = self.con.execute(
            "SELECT * FROM om_catalog_assets WHERE table_name = ? ORDER BY fqn",
            (table_name,),
        ).fetchall()
        return [self._hydrate(r) for r in rows]


class PolicyAuthorizer:
    """Bộ kiểm tra quyền RBAC/Policy cục bộ (Đề xuất Q-26 — SP-02 & SP-05B).

    QUY TẮC BẮT BUỘC:
    1. Từ chối mặc định khi thiếu định danh, thiếu action, thiếu asset, thiếu/không xác định domain.
    2. KHÔNG BAO GIỜ suy ra quyền từ owner_refs (kể cả khi principal.id nằm trong owner_refs).
    3. Phải khớp đồng thời: (a) loại chủ thể (user vs bot), (b) vai trò cho phép hành động,
       và (c) chính sách cho phép phạm vi domain/team của tài nguyên.
    4. Biết URL trực tiếp (direct_url=True) không bỏ qua kiểm tra quyền.
    5. Mọi thao tác giao việc/thu hồi/đổi nhóm/từ chối truy cập đều ghi nhận audit có before/after.
    """

    def __init__(self, fixture, matrix=None, audit_con=None):
        self.principals = deepcopy(fixture.get("principals", {}))
        self.policies = deepcopy(fixture.get("policies", []))
        self.teams = {t["id"]: deepcopy(t) for t in fixture.get("teams", [])}
        self.known_domains = {
            str(d.get("fqn") or d.get("name") or "").strip()
            for d in fixture.get("domains", [])
            if str(d.get("fqn") or d.get("name") or "").strip()
        }
        self.matrix = matrix or Q26_PROPOSED_PERMISSION_MATRIX
        self.audit_con = audit_con
        if self.audit_con is not None:
            self.audit_con.row_factory = sqlite3.Row
            migrate_up(self.audit_con)

    def record_audit(
        self,
        *,
        actor_id,
        action,
        outcome,
        reason="",
        asset=None,
        target_id="",
        before_state=None,
        after_state=None,
    ):
        if self.audit_con is None:
            return None
        p = self.principals.get(actor_id or "", {})
        actor_type = p.get("principal_type") or ("system" if actor_id else "anonymous")
        asset_id = str((asset or {}).get("asset_id") or (asset or {}).get("id") or "")
        asset_fqn = str((asset or {}).get("fqn") or (asset or {}).get("fullyQualifiedName") or "")
        cur = self.audit_con.execute(
            """
            INSERT INTO om_governance_audit(
                at, actor_id, actor_type, action, asset_id, asset_fqn, target_id,
                outcome, reason, before_state_json, after_state_json
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _now_iso(),
                str(actor_id or ""),
                actor_type,
                str(action or ""),
                asset_id,
                asset_fqn,
                str(target_id or ""),
                str(outcome),
                str(reason or ""),
                json.dumps(before_state if before_state is not None else {}, ensure_ascii=False, sort_keys=True),
                json.dumps(after_state if after_state is not None else {}, ensure_ascii=False, sort_keys=True),
            ),
        )
        self.audit_con.commit()
        return cur.lastrowid

    def list_audit_events(self, limit=100):
        if self.audit_con is None:
            return []
        rows = self.audit_con.execute(
            "SELECT * FROM om_governance_audit ORDER BY id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["before_state"] = json.loads(d.pop("before_state_json") or "{}")
            d["after_state"] = json.loads(d.pop("after_state_json") or "{}")
            out.append(d)
        return out

    def revoke_principal(self, principal_id, revoked_at=None, actor_id="iam_admin"):
        if principal_id in self.principals:
            before = {
                "active": self.principals[principal_id].get("active"),
                "revoked_at": self.principals[principal_id].get("revoked_at"),
            }
            self.principals[principal_id]["active"] = False
            self.principals[principal_id]["revoked_at"] = revoked_at or _now_iso()
            after = {
                "active": False,
                "revoked_at": self.principals[principal_id]["revoked_at"],
            }
            self.record_audit(
                actor_id=actor_id,
                action="revoke_principal",
                outcome="applied",
                reason="principal_revoked",
                target_id=principal_id,
                before_state=before,
                after_state=after,
            )

    def change_user_teams(self, principal_id, new_team_ids, actor_id="iam_admin"):
        if principal_id not in self.principals:
            raise KeyError(f"Không tìm thấy principal {principal_id}")
        clean_teams = [str(t) for t in (new_team_ids or [])]
        for tid in clean_teams:
            if tid not in self.teams:
                raise ValueError(f"Nhóm không tồn tại: {tid}")
        before = {"team_ids": list(self.principals[principal_id].get("team_ids") or [])}
        self.principals[principal_id]["team_ids"] = clean_teams
        after = {"team_ids": clean_teams}
        self.record_audit(
            actor_id=actor_id,
            action="change_user_teams",
            outcome="applied",
            reason="team_membership_updated",
            target_id=principal_id,
            before_state=before,
            after_state=after,
        )
        return deepcopy(self.principals[principal_id])

    def _finish_decision(self, principal_id, action, asset, decision, log_denied=True):
        if not decision["allowed"] and log_denied:
            self.record_audit(
                actor_id=principal_id,
                action=action or "unknown_action",
                outcome="denied",
                reason=decision["reason"],
                asset=asset,
                before_state={},
                after_state={"allowed": False},
            )
        return decision

    def authorize(self, principal_id, action, asset, direct_url=False, log_denied=True):
        if not principal_id or principal_id not in self.principals:
            return self._finish_decision(
                principal_id, action, asset,
                {
                    "allowed": False,
                    "reason": "missing_or_unknown_principal",
                    "direct_url_bypass_blocked": bool(direct_url),
                    "q26_status": self.matrix["status"],
                },
                log_denied=log_denied,
            )
        if not isinstance(action, str) or not action.strip() or not isinstance(asset, dict):
            return self._finish_decision(
                principal_id, action, asset,
                {
                    "allowed": False,
                    "reason": "missing_asset_or_action",
                    "principal_id": principal_id,
                    "direct_url_bypass_blocked": bool(direct_url),
                    "q26_status": self.matrix["status"],
                },
                log_denied=log_denied,
            )

        principal = self.principals[principal_id]
        if not principal.get("active") or principal.get("revoked_at"):
            return self._finish_decision(
                principal_id, action, asset,
                {
                    "allowed": False,
                    "reason": "principal_revoked",
                    "principal_id": principal_id,
                    "direct_url_bypass_blocked": bool(direct_url),
                    "q26_status": self.matrix["status"],
                },
                log_denied=log_denied,
            )

        ptype = principal.get("principal_type")
        roles = list(principal.get("roles") or [])
        owner_ids = {o.get("id") for o in asset.get("owner_refs", [])}

        # Nếu không có role nào -> từ chối ngay cả khi chủ thể là owner của bảng!
        if not roles:
            return self._finish_decision(
                principal_id, action, asset,
                {
                    "allowed": False,
                    "reason": "owner_does_not_grant_permission" if principal_id in owner_ids else "no_assigned_role",
                    "principal_id": principal_id,
                    "is_listed_owner": principal_id in owner_ids,
                    "direct_url_bypass_blocked": bool(direct_url),
                    "q26_status": self.matrix["status"],
                },
                log_denied=log_denied,
            )

        role_defs = self.matrix["roles"]
        matched_roles = []
        for role_name in roles:
            rdef = role_defs.get(role_name)
            if not rdef:
                continue
            if ptype not in rdef["principal_types"]:
                continue
            if action in rdef["denied_explicit"]:
                return self._finish_decision(
                    principal_id, action, asset,
                    {
                        "allowed": False,
                        "reason": "action_explicitly_denied_for_role",
                        "principal_id": principal_id,
                        "role": role_name,
                        "direct_url_bypass_blocked": bool(direct_url),
                        "q26_status": self.matrix["status"],
                    },
                    log_denied=log_denied,
                )
            if action in rdef["actions"]:
                matched_roles.append(role_name)

        if not matched_roles:
            return self._finish_decision(
                principal_id, action, asset,
                {
                    "allowed": False,
                    "reason": "action_not_permitted_by_role",
                    "principal_id": principal_id,
                    "principal_type": ptype,
                    "direct_url_bypass_blocked": bool(direct_url),
                    "q26_status": self.matrix["status"],
                },
                log_denied=log_denied,
            )

        # BUG-IAM-01 (SP-05B): Domain bị thiếu hoặc không thuộc danh mục domain đã đăng ký -> TỪ CHỐI MẶC ĐỊNH!
        domain_fqn = str(asset.get("domain_fqn") or asset.get("domain") or "").strip()
        if not domain_fqn or (self.known_domains and domain_fqn not in self.known_domains):
            return self._finish_decision(
                principal_id, action, asset,
                {
                    "allowed": False,
                    "reason": "missing_or_unknown_domain",
                    "principal_id": principal_id,
                    "domain_fqn": domain_fqn,
                    "direct_url_bypass_blocked": bool(direct_url),
                    "q26_status": self.matrix["status"],
                },
                log_denied=log_denied,
            )

        p_teams = set(principal.get("team_ids") or [])

        for pol in self.policies:
            if pol.get("effect") != "allow":
                continue
            if domain_fqn not in set(pol.get("domains") or []):
                continue
            if not set(matched_roles).intersection(pol.get("roles") or []):
                continue
            pol_teams = set(pol.get("teams") or [])
            if ptype == "user" and pol_teams and not p_teams.intersection(pol_teams):
                continue
            return {
                "allowed": True,
                "reason": "allowed_by_policy",
                "principal_id": principal_id,
                "matched_roles": matched_roles,
                "policy_id": pol["id"],
                "owner_used_for_authz": False,
                "q26_status": self.matrix["status"],
            }

        return self._finish_decision(
            principal_id, action, asset,
            {
                "allowed": False,
                "reason": "owner_does_not_grant_permission" if principal_id in owner_ids else "out_of_policy_scope",
                "principal_id": principal_id,
                "is_listed_owner": principal_id in owner_ids,
                "direct_url_bypass_blocked": bool(direct_url),
                "q26_status": self.matrix["status"],
            },
            log_denied=log_denied,
        )

    def authorize_evidence_access(self, principal_id, evidence_asset_id, repo, expected_asset_id=None, direct_url=False):
        """Ràng buộc truy cập bằng chứng với asset_id đã xác thực trong CatalogRepository."""
        ev_id = str(evidence_asset_id or "").strip()
        if not ev_id:
            return self._finish_decision(
                principal_id, "view_evidence_aggregate", None,
                {"allowed": False, "reason": "unverified_asset_id", "q26_status": self.matrix["status"]},
            )
        if expected_asset_id and ev_id != str(expected_asset_id).strip():
            return self._finish_decision(
                principal_id, "view_evidence_aggregate", {"asset_id": ev_id},
                {
                    "allowed": False,
                    "reason": "evidence_asset_mismatch",
                    "evidence_asset_id": ev_id,
                    "expected_asset_id": expected_asset_id,
                    "direct_url_bypass_blocked": bool(direct_url),
                    "q26_status": self.matrix["status"],
                },
            )
        verified_asset = repo.get_by_id(ev_id)
        if verified_asset is None:
            return self._finish_decision(
                principal_id, "view_evidence_aggregate", {"asset_id": ev_id},
                {
                    "allowed": False,
                    "reason": "unverified_asset_id",
                    "evidence_asset_id": ev_id,
                    "direct_url_bypass_blocked": bool(direct_url),
                    "q26_status": self.matrix["status"],
                },
            )
        res = self.authorize(principal_id, "view_evidence_aggregate", verified_asset, direct_url=direct_url)
        res["verified_asset_id"] = verified_asset["asset_id"]
        res["verified_asset_fqn"] = verified_asset["fqn"]
        return res

    def validate_and_record_assignment(
        self,
        *,
        actor_id,
        assignee_id,
        assignee_type,
        asset,
        before_state=None,
        action="reassign_incident",
    ):
        """Xác minh cả người giao lẫn người/nhóm nhận trước khi giao việc bằng ID hợp lệ và ghi audit."""
        actor_check = self.authorize(actor_id, action, asset)
        if not actor_check["allowed"]:
            return {
                "allowed": False,
                "reason": f"actor_not_authorized:{actor_check['reason']}",
                "actor_check": actor_check,
            }

        atype = str(assignee_type or "").strip().lower()
        aid = str(assignee_id or "").strip()
        if atype not in ("user", "team") or not aid:
            res = {"allowed": False, "reason": "invalid_assignee_spec"}
            self.record_audit(
                actor_id=actor_id, action=action, outcome="denied",
                reason=res["reason"], asset=asset, target_id=aid,
                before_state=before_state, after_state={},
            )
            return res

        if atype == "user":
            target = self.principals.get(aid)
            if not target or target.get("principal_type") != "user":
                res = {"allowed": False, "reason": "assignee_not_valid_human_user"}
                self.record_audit(
                    actor_id=actor_id, action=action, outcome="denied",
                    reason=res["reason"], asset=asset, target_id=aid,
                    before_state=before_state, after_state={},
                )
                return res
            recip_check = self.authorize(aid, "claim_incident", asset, log_denied=False)
            if not recip_check["allowed"]:
                res = {
                    "allowed": False,
                    "reason": f"recipient_not_authorized:{recip_check['reason']}",
                    "recipient_check": recip_check,
                }
                self.record_audit(
                    actor_id=actor_id, action=action, outcome="denied",
                    reason=res["reason"], asset=asset, target_id=aid,
                    before_state=before_state, after_state={},
                )
                return res
            assignee_info = {
                "id": target["id"],
                "type": "user",
                "name": target.get("display_name") or target["name"],
            }
        else:
            team = self.teams.get(aid)
            if not team:
                res = {"allowed": False, "reason": "assignee_team_not_found"}
                self.record_audit(
                    actor_id=actor_id, action=action, outcome="denied",
                    reason=res["reason"], asset=asset, target_id=aid,
                    before_state=before_state, after_state={},
                )
                return res
            domain_fqn = str((asset or {}).get("domain_fqn") or (asset or {}).get("domain") or "").strip()
            team_allowed = any(
                pol.get("effect") == "allow"
                and domain_fqn in set(pol.get("domains") or [])
                and aid in set(pol.get("teams") or [])
                and bool(set(pol.get("roles") or []).intersection({"operator", "steward", "admin"}))
                for pol in self.policies
            )
            if not domain_fqn or not team_allowed:
                res = {"allowed": False, "reason": "recipient_team_out_of_scope"}
                self.record_audit(
                    actor_id=actor_id, action=action, outcome="denied",
                    reason=res["reason"], asset=asset, target_id=aid,
                    before_state=before_state, after_state={},
                )
                return res
            assignee_info = {"id": team["id"], "type": "team", "name": team["name"]}

        after_state = {"assignee_id": assignee_info["id"], "assignee_type": assignee_info["type"]}
        self.record_audit(
            actor_id=actor_id,
            action=action,
            outcome="allowed",
            reason="assignment_verified",
            asset=asset,
            target_id=assignee_info["id"],
            before_state=before_state,
            after_state=after_state,
        )
        return {
            "allowed": True,
            "reason": "assignment_verified",
            "assignee": assignee_info,
            "q26_status": self.matrix["status"],
        }


def export_q26_matrix_markdown():
    """Xuất bảng markdown ma trận quyền đề xuất theo Q-26 để đưa vào tài liệu kiểm duyệt."""
    lines = [
        "| Vai trò (Q-26 đề xuất) | Loại chủ thể | Hành động được phép | Bị từ chối rõ ràng |",
        "|---|---|---|---|",
    ]
    for role_name, cfg in Q26_PROPOSED_PERMISSION_MATRIX["roles"].items():
        ptypes = ", ".join(cfg["principal_types"])
        allows = ", ".join(cfg["actions"])
        denies = ", ".join(cfg["denied_explicit"])
        lines.append(f"| `{role_name}` | `{ptypes}` | {allows} | {denies} |")
    return "\n".join(lines)
