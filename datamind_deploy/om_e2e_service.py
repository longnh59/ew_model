"""SP-05B (Offline): Dịch vụ tích hợp xuyên suốt (End-to-End) kết nối EW Engine thật với Fake OpenMetadata.

Luồng thật (không tạo giả kết quả phát hiện):
  dq_ew.engine.Engine thật
    -> Bản ghi metric_point / result / incident thật (+ tương quan lineage parent_id thật)
    -> EW-to-OM Integration Service
    -> Outbox bền vững (SQLite trên đĩa / bộ nhớ)
    -> FakeOMTransport (TestCase, TestCaseResult, Incident, Task)
    -> Operator Workspace API (RBAC SP-05B + Governance Audit)
    -> ReadOnlyAIAdvisor (chỉ đọc số liệu tổng hợp thật từ Engine)
    -> Đo lại qua EW Engine thật (PASS -> OM Success, không tự đóng theo Q-59)
    -> Xác minh downstream & Đóng thủ công (cập nhật đồng thời FakeOM và EW Engine thật).
"""
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT / "dq_ew"), str(ROOT / "datamind_deploy")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import engine as ew_engine
import om_ai_advisor
import om_iam_catalog
import om_offline_sync

TZ_VN = "+07:00"
# Dữ liệu chuẩn từ dq_ew/test_doc.py (trung vị 2.03%, MAD 0.17%) để Engine thật phát hiện đột biến NULL 7.3%
ORIGINAL_NULL_HIST = [1.84, 1.86, 2.00, 2.06, 2.20, 2.22]


def _iso_to_ms(iso_str):
    try:
        dt = datetime.fromisoformat(str(iso_str))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone(timedelta(hours=7)))
        return int(dt.timestamp() * 1000)
    except Exception:
        return int(time.time() * 1000)


def build_dwh_iam_fixture():
    """Fixture IAM/Catalog offline khớp bảng thật trong dq_ew/tables.csv (không hardcode nhân sự/bảng mẫu cũ)."""
    return {
        "domains": [
            {"id": "dom-core-dwh", "fqn": "core_dwh", "name": "Kho dữ liệu lõi (Core DWH)"},
            {"id": "dom-analytics", "fqn": "analytics", "name": "Phân tích (Analytics)"},
            {"id": "dom-audit", "fqn": "audit_only", "name": "Kiểm toán độc lập (Audit)"},
        ],
        "teams": [
            {
                "id": "team-dwh-ops",
                "name": "DWH Operations",
                "fullyQualifiedName": "DWH_Operations",
                "teamType": "Group",
                "member_ids": ["usr-op-01", "usr-st-02"],
            },
            {
                "id": "team-audit-ext",
                "name": "External Audit",
                "fullyQualifiedName": "External_Audit",
                "teamType": "Group",
                "member_ids": ["usr-aud-03"],
            },
        ],
        "policies": [
            {
                "id": "pol-dwh-ops",
                "name": "DWHOpsDomainPolicy",
                "effect": "allow",
                "domains": ["core_dwh", "analytics"],
                "teams": ["team-dwh-ops"],
                "roles": ["operator", "steward", "viewer"],
            },
            {
                "id": "pol-audit-only",
                "name": "AuditDomainPolicy",
                "effect": "allow",
                "domains": ["audit_only"],
                "teams": ["team-audit-ext"],
                "roles": ["operator", "viewer"],
            },
            {
                "id": "pol-sync-bot",
                "name": "EWSyncBotPolicy",
                "effect": "allow",
                "domains": ["core_dwh", "analytics"],
                "teams": [],
                "roles": ["bot_sync"],
            },
        ],
        "principals": {
            "usr-op-01": {
                "id": "usr-op-01",
                "name": "op.dwh.01",
                "display_name": "Chuyên viên trực DWH 01",
                "principal_type": "user",
                "team_ids": ["team-dwh-ops"],
                "roles": ["operator"],
                "active": True,
                "revoked_at": None,
            },
            "usr-st-02": {
                "id": "usr-st-02",
                "name": "steward.dwh.02",
                "display_name": "Data Steward DWH 02",
                "principal_type": "user",
                "team_ids": ["team-dwh-ops"],
                "roles": ["steward"],
                "active": True,
                "revoked_at": None,
            },
            "usr-aud-03": {
                "id": "usr-aud-03",
                "name": "auditor.ext.03",
                "display_name": "Kiểm toán ngoài phạm vi",
                "principal_type": "user",
                "team_ids": ["team-audit-ext"],
                "roles": ["operator"],
                "active": True,
                "revoked_at": None,
            },
            "usr-rev-04": {
                "id": "usr-rev-04",
                "name": "former.op.04",
                "display_name": "Tài khoản đã thu hồi quyền",
                "principal_type": "user",
                "team_ids": ["team-dwh-ops"],
                "roles": ["operator"],
                "active": False,
                "revoked_at": "2026-12-18T00:00:00Z",
            },
            "usr-own-05": {
                "id": "usr-own-05",
                "name": "owner.norole.05",
                "display_name": "Chủ bảng chưa cấp role/policy",
                "principal_type": "user",
                "team_ids": [],
                "roles": [],
                "active": True,
                "revoked_at": None,
            },
            "bot-ew-sync": {
                "id": "bot-ew-sync",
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
                "id": "tbl-dwh-raw-gd",
                "name": "raw_giao_dich",
                "fullyQualifiedName": "dwh.public.raw_giao_dich",
                "databaseSchema": {"name": "public"},
                "domain": {"fullyQualifiedName": "core_dwh", "name": "Kho dữ liệu lõi"},
                "tags": [{"tagFQN": "Tier.Tier1"}],
                "owners": [
                    {"id": "team-dwh-ops", "type": "team", "name": "DWH Operations", "fullyQualifiedName": "DWH_Operations"},
                    {"id": "usr-st-02", "type": "user", "name": "Data Steward DWH 02", "fullyQualifiedName": "steward.dwh.02"},
                    {"id": "usr-own-05", "type": "user", "name": "Chủ bảng chưa cấp role/policy", "fullyQualifiedName": "owner.norole.05"},
                ],
            },
            {
                "id": "tbl-dwh-stg-gd",
                "name": "stg_giao_dich",
                "fullyQualifiedName": "dwh.public.stg_giao_dich",
                "databaseSchema": {"name": "public"},
                "domain": {"fullyQualifiedName": "core_dwh", "name": "Kho dữ liệu lõi"},
                "tags": [{"tagFQN": "Tier.Tier1"}],
                "owners": [
                    {"id": "team-dwh-ops", "type": "team", "name": "DWH Operations", "fullyQualifiedName": "DWH_Operations"},
                ],
            },
            {
                "id": "tbl-dwh-mart-bc",
                "name": "mart_bao_cao_ngay",
                "fullyQualifiedName": "dwh.public.mart_bao_cao_ngay",
                "databaseSchema": {"name": "public"},
                "domain": {"fullyQualifiedName": "core_dwh", "name": "Kho dữ liệu lõi"},
                "tags": [{"tagFQN": "Tier.Tier1"}],
                "owners": [
                    {"id": "team-dwh-ops", "type": "team", "name": "DWH Operations", "fullyQualifiedName": "DWH_Operations"},
                ],
            },
            {
                "id": "tbl-dwh-sandbox",
                "name": "sandbox_phan_tich",
                "fullyQualifiedName": "dwh.public.sandbox_phan_tich",
                "databaseSchema": {"name": "public"},
                "domain": {"fullyQualifiedName": "analytics", "name": "Phân tích"},
                "tags": [{"tagFQN": "Tier.Tier4"}],
                "owners": [],
            },
        ],
        "downstream_reports": [
            {"id": "tbl-dwh-stg-gd", "fqn": "dwh.public.stg_giao_dich", "name": "Bảng staging giao dịch", "type": "table"},
            {"id": "tbl-dwh-mart-bc", "fqn": "dwh.public.mart_bao_cao_ngay", "name": "Bảng mart báo cáo ngày", "type": "table"},
            {"id": "tbl-dwh-sandbox", "fqn": "dwh.public.sandbox_phan_tich", "name": "Bảng phân tích sandbox", "type": "table"},
        ],
        "lineage": [
            {"upstream_asset_id": "tbl-dwh-raw-gd", "downstream_asset_id": "tbl-dwh-stg-gd"},
            {"upstream_asset_id": "tbl-dwh-raw-gd", "downstream_asset_id": "tbl-dwh-mart-bc"},
            {"upstream_asset_id": "tbl-dwh-raw-gd", "downstream_asset_id": "tbl-dwh-sandbox"},
        ],
    }


class OfflineWorkspaceService:
    """Dịch vụ backend E2E dùng EW Engine thật, SQLite trên đĩa, FakeOMTransport và RBAC/AI SP-05B."""

    def __init__(self, db_dir=None, seed_scenarios=True):
        self._lock = threading.RLock()
        self._tmp_dir_obj = None
        if db_dir is None:
            self._tmp_dir_obj = tempfile.TemporaryDirectory(prefix="ew_sp05b_")
            self.db_dir = Path(self._tmp_dir_obj.name)
        else:
            self.db_dir = Path(db_dir)
            self.db_dir.mkdir(parents=True, exist_ok=True)

        self.ew_db_path = self.db_dir / "ew_engine.db"
        self.om_db_path = self.db_dir / "om_integration.db"

        self.engine = ew_engine.Engine(db=str(self.ew_db_path))
        # R-19: mọi truy cập self.engine.con đều nằm trong self._lock; mở lại với check_same_thread=False cho HTTP server
        self.engine.con.close()
        self.engine.con = sqlite3.connect(str(self.ew_db_path), check_same_thread=False)
        self.engine.con.row_factory = sqlite3.Row
        self.om_con = sqlite3.connect(str(self.om_db_path), check_same_thread=False)
        self.om_con.row_factory = sqlite3.Row

        self.fixture = build_dwh_iam_fixture()
        self.catalog = om_iam_catalog.CatalogRepository(self.om_con)
        self.catalog.sync_fixture(self.fixture)
        self.authorizer = om_iam_catalog.PolicyAuthorizer(self.fixture, audit_con=self.om_con)

        self.policy = om_offline_sync.IncidentPolicy()
        self.transport = om_offline_sync.FakeOMTransport(policy=self.policy)
        self.worker = om_offline_sync.OfflineIntegrationWorker(
            self.om_con,
            self.transport,
            worker_id="e2e-workspace-worker",
            policy=self.policy,
        )
        self.advisor = om_ai_advisor.ReadOnlyAIAdvisor(llm_callable=om_ai_advisor.mock_offline_llm)

        # Bản đồ phiên đăng nhập phía server (không tin cậy header actor giả mạo từ client - R-14)
        self.sessions = {
            f"sess-{pid}": pid for pid in self.fixture["principals"] if self.fixture["principals"][pid]["principal_type"] == "user"
        }
        # Ánh xạ correlation_key <-> metadata EW Incident thật
        self.incident_meta = {}
        self._table_to_fqn = {
            t["name"]: t["fullyQualifiedName"] for t in self.fixture["tables"]
        }

        if seed_scenarios:
            self.seed_real_engine_scenarios()
            self.sync_engine_incidents_to_om()

    def close(self):
        with self._lock:
            try:
                self.engine.con.close()
            finally:
                try:
                    self.om_con.close()
                finally:
                    if self._tmp_dir_obj is not None:
                        self._tmp_dir_obj.cleanup()
                        self._tmp_dir_obj = None

    def _push_engine_point(self, table, metric, day, value, column="", segment="", hh=5, mm=52, **kw):
        self.engine.ingest({
            "table_name": table,
            "column_name": column,
            "metric": metric,
            "segment_key": segment,
            "observed_for": str(day),
            "collected_at": f"{day + timedelta(days=1)}T{hh:02d}:{mm:02d}:00{TZ_VN}",
            "value": value,
            **kw,
        })
        self.engine.finalize()
        row = self.engine.con.execute("SELECT rowid, * FROM metric_point ORDER BY rowid DESC LIMIT 1").fetchone()
        return self.engine.evaluate(row)

    def seed_real_engine_scenarios(self):
        """Chạy 4 tình huống thật trên dq_ew.engine.Engine (không tạo giả kết quả phát hiện)."""
        with self._lock:
            # 1) Tỷ lệ NULL đột biến từ dữ liệu chuẩn test_doc.py (kỳ 2026-11-30)
            day_null = date(2026, 11, 30)
            for idx, pct in enumerate(ORIGINAL_NULL_HIST):
                self._push_engine_point(
                    "raw_giao_dich",
                    "null_rate",
                    day_null - timedelta(weeks=len(ORIGINAL_NULL_HIST) - idx),
                    pct / 100.0,
                    column="so_dinh_danh",
                    numerator=pct * 1e4,
                    denominator=1e6,
                )
            self._push_engine_point(
                "raw_giao_dich",
                "null_rate",
                day_null,
                0.073,
                column="so_dinh_danh",
                numerator=73e3,
                denominator=1e6,
            )

            # 2) Trễ batch thật (hours_since_last_load = 9.5 > 6, kỳ 2026-12-08)
            day_delay = date(2026, 12, 8)
            self._push_engine_point("raw_giao_dich", "hours_since_last_load", day_delay, 9.5)

            # 3) Trùng khóa thật (duplicate_count = 42 > 0, kỳ 2026-12-15)
            day_dup = date(2026, 12, 15)
            self._push_engine_point("raw_giao_dich", "duplicate_count", day_dup, 42.0, column="khoa")

            # 4) Lan truyền qua lineage thật (kỳ 2026-12-21): raw_giao_dich -> stg_giao_dich -> mart_bao_cao_ngay
            day_lin = date(2026, 12, 21)
            self._push_engine_point("raw_giao_dich", "job_status", day_lin, 0.0, hh=5, mm=10)
            self._push_engine_point("stg_giao_dich", "job_status", day_lin, 0.0, hh=5, mm=15)
            self._push_engine_point("mart_bao_cao_ngay", "recon_diff", day_lin, 0.05, column="so_tien", hh=5, mm=20)
            self.engine.con.commit()

    def _compute_downstream_impacts(self, table_name, ew_incident_id):
        """Lấy ảnh hưởng downstream thật từ đồ thị lineage của EW Engine + catalog."""
        fqn = self._table_to_fqn.get(table_name)
        asset = self.catalog.get_by_fqn(fqn) if fqn else None
        impacts = list((asset or {}).get("downstream_impacts") or [])

        # Bổ sung thông tin sự cố con đã tương quan (parent_id = ew_incident_id) từ EW Engine thật
        children = self.engine.con.execute(
            "SELECT id, table_name, monitor_ids, priority, status FROM incident WHERE parent_id = ? ORDER BY id",
            (ew_incident_id,),
        ).fetchall()
        child_by_table = {c["table_name"]: dict(c) for c in children}
        enriched = []
        seen = set()
        for imp in impacts:
            tshort = imp["fqn"].split(".")[-1]
            entry = dict(imp)
            if tshort in child_by_table:
                entry["correlated_child_incident_id"] = child_by_table[tshort]["id"]
                entry["correlated_status"] = child_by_table[tshort]["status"]
            enriched.append(entry)
            seen.add(tshort)
        for tshort, cdict in child_by_table.items():
            if tshort not in seen:
                enriched.append({
                    "id": f"tbl-ew-{tshort}",
                    "fqn": self._table_to_fqn.get(tshort, f"dwh.public.{tshort}"),
                    "name": tshort,
                    "type": "table",
                    "correlated_child_incident_id": cdict["id"],
                    "correlated_status": cdict["status"],
                })
        return enriched

    def _extract_threshold_for_result(self, monitor_id, res_row):
        mon = self.engine.mon_by_id.get(monitor_id, {})
        params = mon.get("params") or {}
        metric = res_row["metric"]
        val = float(res_row["value"]) if res_row["value"] is not None else 0.0
        lo = res_row["lo"]
        hi = res_row["hi"]
        agg = {"observed": val}
        op = "<="
        if hi is not None:
            agg["threshold"] = float(hi)
            if lo is not None:
                agg["expected"] = round((float(lo) + float(hi)) / 2.0, 6)
        elif "fail" in params:
            agg["threshold"] = float(params["fail"])
            pop = str(params.get("op") or "gt").lower()
            op = ">=" if pop == "lt" else "<="
        elif metric == "job_status":
            agg["threshold"] = 1.0
            agg["expected"] = 1.0
            op = ">="
        else:
            agg["threshold"] = 0.0
        return agg, op

    def sync_engine_incidents_to_om(self):
        """Đọc các sự cố gốc thật từ dq_ew.engine.Engine và đẩy qua Outbox sang FakeOMTransport."""
        with self._lock:
            roots = self.engine.con.execute(
                "SELECT * FROM incident WHERE parent_id IS NULL ORDER BY id ASC"
            ).fetchall()
            synced = []
            for inc in roots:
                inc_id = inc["id"]
                table_name = inc["table_name"]
                fqn = self._table_to_fqn.get(table_name)
                asset = self.catalog.get_by_fqn(fqn) if fqn else None
                if not asset:
                    continue
                mids = json.loads(inc["monitor_ids"] or "[]")
                primary_mid = mids[0] if mids else f"EW_{table_name}"
                res_row = self.engine.con.execute(
                    "SELECT * FROM result WHERE incident_id = ? ORDER BY rowid DESC LIMIT 1",
                    (inc_id,),
                ).fetchone()
                if res_row is None:
                    continue

                agg, op = self._extract_threshold_for_result(primary_mid, res_row)
                impacts = self._compute_downstream_impacts(table_name, inc_id)
                corr_key = f"EW-INC-{inc_id:03d}"
                ts_ms = _iso_to_ms(res_row["collected_at"])
                mon_def = self.engine.mon_by_id.get(primary_mid, {})
                safe_mon_id = primary_mid.replace(".", "_")

                self.worker.ensure_test_case(
                    monitor_id=safe_mon_id,
                    asset_id=asset["asset_id"],
                    asset_fqn=asset["fqn"],
                    test_definition_fqn=f"ew_{res_row['metric']}",
                    met_id=mon_def.get("met_id", "MET"),
                    method=mon_def.get("method", "RULE"),
                )
                self.worker.enqueue_ew_result(
                    monitor_id=safe_mon_id,
                    root_incident_key=corr_key,
                    priority=inc["priority"],
                    period=str(res_row["observed_for"]),
                    ew_status="FAIL" if res_row["status"] in ("FAIL", "WARN") else "PASS",
                    timestamp_ms=ts_ms,
                    aggregates=agg,
                    downstream_impacts=impacts,
                    event_version=1,
                    is_root_cause=True,
                )
                self.incident_meta[corr_key] = {
                    "correlation_key": corr_key,
                    "ew_incident_id": inc_id,
                    "table_name": table_name,
                    "asset_id": asset["asset_id"],
                    "asset_fqn": asset["fqn"],
                    "monitor_id": primary_mid,
                    "safe_monitor_id": safe_mon_id,
                    "column_name": res_row["column_name"] or "",
                    "metric": res_row["metric"],
                    "operator": op,
                    "period": str(res_row["observed_for"]),
                    "last_ts_ms": ts_ms,
                    "event_version": 1,
                }
                synced.append(corr_key)

            flush_stats = self.worker.flush_outbox()
            return {"synced_keys": synced, "flush": flush_stats}

    def resolve_session(self, session_id):
        sid = str(session_id or "").strip()
        if sid in self.sessions:
            return self.sessions[sid]
        return None

    def list_sessions(self):
        out = []
        for sid, pid in self.sessions.items():
            p = self.authorizer.principals[pid]
            out.append({
                "session_id": sid,
                "principal_id": pid,
                "name": p["name"],
                "display_name": p["display_name"],
                "roles": list(p.get("roles") or []),
                "team_ids": list(p.get("team_ids") or []),
                "active": bool(p.get("active")),
            })
        return out

    def _build_evidence_bundle(self, corr_key):
        meta = self.incident_meta[corr_key]
        inc = self.transport.get_incident(corr_key)
        res_rows = self.engine.con.execute(
            """
            SELECT monitor_id, table_name, column_name, metric, observed_for, collected_at, status, value, lo, hi, detail
              FROM result
             WHERE monitor_id = ?
             ORDER BY rowid DESC
             LIMIT 12
            """,
            (meta["monitor_id"],),
        ).fetchall()
        latest_res = dict(res_rows[0]) if res_rows else {}
        agg = {}
        if latest_res:
            agg, op = self._extract_threshold_for_result(meta["monitor_id"], latest_res)
        else:
            op = meta["operator"]

        # Đảm bảo tên cột nhạy cảm trong payload không bị nhầm thành dữ liệu dòng: dùng metric/col_tag trung lập
        safe_col_label = meta["column_name"]
        if safe_col_label in om_ai_advisor.BANNED_KEYS:
            safe_col_label = f"col_{safe_col_label}_masked"

        return {
            "incident_id": corr_key,
            "priority": inc["priority"] if inc else "P2",
            "asset_id": meta["asset_id"],
            "asset_fqn": meta["asset_fqn"],
            "column_name": safe_col_label,
            "period": meta["period"],
            "metric": meta["metric"],
            "operator": op,
            "status": inc["latest_result_status"] if inc else "Failed",
            "aggregates": agg,
            "downstream_impacts": list((inc or {}).get("downstream_impacts") or []),
        }, [dict(r) for r in res_rows]

    def get_workspace_snapshot(self, session_id):
        with self._lock:
            pid = self.resolve_session(session_id)
            if not pid:
                return {"status_code": 401, "error": "Thiếu hoặc sai phiên đăng nhập (session_id)"}
            principal = self.authorizer.principals[pid]

            visible_incidents = []
            my_tasks = []
            team_queue = []
            p_teams = set(principal.get("team_ids") or [])

            for corr_key, meta in sorted(self.incident_meta.items()):
                asset = self.catalog.get_by_id(meta["asset_id"])
                auth = self.authorizer.authorize(pid, "view_incident", asset, log_denied=False)
                if not auth["allowed"]:
                    continue
                inc = self.transport.get_incident(corr_key)
                task = self.transport.tasks.get(inc["task_id"]) if inc else None
                item = {
                    "correlation_key": corr_key,
                    "ew_incident_id": meta["ew_incident_id"],
                    "om_incident_id": inc["id"],
                    "om_task_id": inc["task_id"],
                    "occurrence_seq": inc["occurrence_seq"],
                    "asset_id": asset["asset_id"],
                    "asset_fqn": asset["fqn"],
                    "table_name": meta["table_name"],
                    "domain_fqn": asset["domain_fqn"],
                    "monitor_id": meta["monitor_id"],
                    "metric": meta["metric"],
                    "period": meta["period"],
                    "priority": inc["priority"],
                    "incident_status": inc["status"],
                    "latest_result_status": inc["latest_result_status"],
                    "task_status": task["status"] if task else "Open",
                    "assignee_id": task["assignee_id"] if task else None,
                    "assignee_type": task["assignee_type"] if task else None,
                    "assignee": task["assignee"] if task else "Chưa giao",
                    "downstream_count": len(inc.get("downstream_impacts") or []),
                    "owner_refs": asset["owner_refs"],
                }
                visible_incidents.append(item)
                if item["assignee_id"] == pid:
                    my_tasks.append(item)
                if item["assignee_id"] is None or item["assignee_id"] in p_teams or item["assignee_type"] == "team":
                    team_queue.append(item)

            assignable_users = [
                {
                    "id": u["id"],
                    "type": "user",
                    "name": u["display_name"],
                    "roles": list(u.get("roles") or []),
                    "active": bool(u.get("active")),
                }
                for u in self.authorizer.principals.values()
                if u.get("principal_type") == "user"
            ]
            assignable_teams = [
                {"id": t["id"], "type": "team", "name": t["name"]}
                for t in self.authorizer.teams.values()
            ]
            outbox_summary = {
                row["state"]: row["cnt"]
                for row in self.om_con.execute(
                    "SELECT state, COUNT(*) AS cnt FROM om_outbox GROUP BY state"
                ).fetchall()
            }
            return {
                "status_code": 200,
                "principal": {
                    "id": pid,
                    "name": principal["name"],
                    "display_name": principal["display_name"],
                    "roles": list(principal.get("roles") or []),
                    "team_ids": list(principal.get("team_ids") or []),
                    "active": bool(principal.get("active")),
                },
                "my_tasks": my_tasks,
                "team_queue": team_queue,
                "incidents": visible_incidents,
                "assignable_users": assignable_users,
                "assignable_teams": assignable_teams,
                "outbox_summary": outbox_summary,
                "policy": {
                    "q26_status": om_iam_catalog.Q26_PROPOSED_PERMISSION_MATRIX["status"],
                    "q59_status": self.policy.policy_status,
                    "auto_close_on_success": self.policy.auto_close_on_success,
                    "require_remeasure_success_to_close": self.policy.require_remeasure_success_to_close,
                    "require_downstream_verification_to_close": self.policy.require_downstream_verification_to_close,
                },
            }

    def get_incident_detail(self, session_id, corr_key, direct_url=False):
        with self._lock:
            pid = self.resolve_session(session_id)
            if not pid:
                return {"status_code": 401, "error": "Chưa xác thực phiên đăng nhập"}
            meta = self.incident_meta.get(corr_key)
            if not meta:
                return {"status_code": 404, "error": f"Không tìm thấy sự cố {corr_key}"}
            ev_auth = self.authorizer.authorize_evidence_access(
                pid,
                evidence_asset_id=meta["asset_id"],
                repo=self.catalog,
                expected_asset_id=meta["asset_id"],
                direct_url=direct_url,
            )
            if not ev_auth["allowed"]:
                return {"status_code": 403, "error": "Từ chối truy cập theo chính sách RBAC", "authz": ev_auth}

            asset = self.catalog.get_by_id(meta["asset_id"])
            inc = self.transport.get_incident(corr_key)
            task = self.transport.tasks.get(inc["task_id"])
            evidence_bundle, history_rows = self._build_evidence_bundle(corr_key)
            tc_fqn = self.worker.get_id_map(meta["safe_monitor_id"])["test_case_fqn"]
            om_results = self.transport.list_test_case_results(tc_fqn)
            occurrences = self.transport.list_occurrences(corr_key)
            ew_inc = dict(
                self.engine.con.execute("SELECT * FROM incident WHERE id = ?", (meta["ew_incident_id"],)).fetchone()
            )
            return {
                "status_code": 200,
                "incident": inc,
                "task": task,
                "asset": asset,
                "ew_incident": ew_inc,
                "evidence": evidence_bundle,
                "history": history_rows,
                "om_results": om_results,
                "occurrences": occurrences,
                "lineage_impacts": inc.get("downstream_impacts") or [],
            }

    def assign_incident(self, session_id, corr_key, assignee_id, assignee_type):
        with self._lock:
            pid = self.resolve_session(session_id)
            if not pid:
                return {"status_code": 401, "error": "Chưa xác thực phiên đăng nhập"}
            meta = self.incident_meta.get(corr_key)
            if not meta:
                return {"status_code": 404, "error": f"Không tìm thấy sự cố {corr_key}"}
            asset = self.catalog.get_by_id(meta["asset_id"])
            inc = self.transport.get_incident(corr_key)
            task = self.transport.tasks.get(inc["task_id"])
            action = "claim_incident" if (assignee_type == "user" and assignee_id == pid) else "reassign_incident"
            before_state = {"assignee_id": task["assignee_id"], "assignee_type": task["assignee_type"]}
            check = self.authorizer.validate_and_record_assignment(
                actor_id=pid,
                assignee_id=assignee_id,
                assignee_type=assignee_type,
                asset=asset,
                before_state=before_state,
                action=action,
            )
            if not check["allowed"]:
                return {"status_code": 403, "error": f"Từ chối giao việc: {check['reason']}", "authz": check}
            updated = self.transport.assign_task(
                task["id"],
                assignee_id=check["assignee"]["id"],
                assignee_type=check["assignee"]["type"],
                assignee_name=check["assignee"]["name"],
            )
            return {"status_code": 200, "task": updated, "authz": check}

    def diagnose_incident(self, session_id, corr_key, simulate_llm_outage=False):
        with self._lock:
            pid = self.resolve_session(session_id)
            if not pid:
                return {"status_code": 401, "error": "Chưa xác thực phiên đăng nhập"}
            meta = self.incident_meta.get(corr_key)
            if not meta:
                return {"status_code": 404, "error": f"Không tìm thấy sự cố {corr_key}"}
            asset = self.catalog.get_by_id(meta["asset_id"])
            evidence_bundle, _ = self._build_evidence_bundle(corr_key)
            adv = om_ai_advisor.ReadOnlyAIAdvisor(
                llm_callable=None if simulate_llm_outage else om_ai_advisor.mock_offline_llm
            )
            res = adv.advise_for_principal(pid, asset, evidence_bundle, self.authorizer)
            if not res["allowed"]:
                return {"status_code": 403, "error": "Từ chối yêu cầu trợ lý AI", "authz": res["authz"]}
            self.authorizer.record_audit(
                actor_id=pid,
                action="request_ai_advice",
                outcome="allowed",
                reason="llm_fallback" if simulate_llm_outage else "ai_advised_read_only",
                asset=asset,
                target_id=corr_key,
                before_state={"incident_status": self.transport.get_incident(corr_key)["status"]},
                after_state={"incident_status": self.transport.get_incident(corr_key)["status"], "sql_executed": False},
            )
            return {"status_code": 200, "advice": res["advice"]}

    def remeasure_incident(self, session_id, corr_key):
        """Nạp điểm đo lại sạch vào EW Engine thật -> PASS -> đẩy Outbox -> OM TestCaseResult=Success (chưa tự đóng)."""
        with self._lock:
            pid = self.resolve_session(session_id)
            if not pid:
                return {"status_code": 401, "error": "Chưa xác thực phiên đăng nhập"}
            meta = self.incident_meta.get(corr_key)
            if not meta:
                return {"status_code": 404, "error": f"Không tìm thấy sự cố {corr_key}"}
            asset = self.catalog.get_by_id(meta["asset_id"])
            auth = self.authorizer.authorize(pid, "trigger_remeasure", asset)
            if not auth["allowed"]:
                return {"status_code": 403, "error": "Từ chối quyền đo lại", "authz": auth}

            # Chọn giá trị đo lại hợp lệ theo metric thật của EW Engine
            clean_values = {
                "null_rate": 0.020,
                "hours_since_last_load": 1.0,
                "duplicate_count": 0.0,
                "job_status": 1.0,
                "recon_diff": 0.001,
            }
            clean_val = clean_values.get(meta["metric"], 0.0)
            day_obj = date.fromisoformat(meta["period"])
            kw = {"numerator": 20e3, "denominator": 1e6} if meta["metric"] == "null_rate" else {}
            eval_out = self._push_engine_point(
                meta["table_name"],
                meta["metric"],
                day_obj,
                clean_val,
                column=meta["column_name"],
                hh=6,
                mm=30,
                **kw,
            )
            matched = next((r for r in eval_out if r["monitor_id"] == meta["monitor_id"]), eval_out[0] if eval_out else None)
            if not matched or matched["status"] != "PASS":
                return {"status_code": 400, "error": f"EW Engine đo lại chưa đạt PASS: {matched}"}

            before_inc = self.transport.get_incident(corr_key)
            meta["event_version"] += 1
            new_ts_ms = max(meta["last_ts_ms"] + 60000, _iso_to_ms(matched.get("collected_at") or ""))
            meta["last_ts_ms"] = new_ts_ms

            res_row = self.engine.con.execute(
                "SELECT * FROM result WHERE monitor_id = ? ORDER BY rowid DESC LIMIT 1",
                (meta["monitor_id"],),
            ).fetchone()
            agg, _ = self._extract_threshold_for_result(meta["monitor_id"], res_row)
            self.worker.enqueue_ew_result(
                monitor_id=meta["safe_monitor_id"],
                root_incident_key=corr_key,
                priority=before_inc["priority"],
                period=meta["period"],
                ew_status="PASS",
                timestamp_ms=new_ts_ms,
                aggregates=agg,
                downstream_impacts=before_inc.get("downstream_impacts") or [],
                event_version=meta["event_version"],
                is_root_cause=True,
            )
            flush_stats = self.worker.flush_outbox()
            after_inc = self.transport.get_incident(corr_key)
            self.authorizer.record_audit(
                actor_id=pid,
                action="trigger_remeasure",
                outcome="allowed",
                reason="engine_remeasured_pass_manual_close_required",
                asset=asset,
                target_id=corr_key,
                before_state={"latest_result_status": before_inc["latest_result_status"], "status": before_inc["status"]},
                after_state={"latest_result_status": after_inc["latest_result_status"], "status": after_inc["status"]},
            )
            return {
                "status_code": 200,
                "engine_result": matched,
                "incident": after_inc,
                "flush": flush_stats,
            }

    def close_incident(self, session_id, corr_key, verification_note, verified_downstream_ids=None, close_reason="đã sửa"):
        with self._lock:
            pid = self.resolve_session(session_id)
            if not pid:
                return {"status_code": 401, "error": "Chưa xác thực phiên đăng nhập"}
            meta = self.incident_meta.get(corr_key)
            if not meta:
                return {"status_code": 404, "error": f"Không tìm thấy sự cố {corr_key}"}
            asset = self.catalog.get_by_id(meta["asset_id"])
            auth = self.authorizer.authorize(pid, "manual_close_incident", asset)
            if not auth["allowed"]:
                return {"status_code": 403, "error": "Từ chối quyền đóng sự cố", "authz": auth}

            before_inc = self.transport.get_incident(corr_key)
            try:
                closed_inc = self.worker.manual_close_incident(
                    corr_key,
                    closed_at_ms=meta["last_ts_ms"] + 60000,
                    actor=pid,
                    verification_note=verification_note,
                    close_reason=close_reason,
                    verified_downstream_ids=verified_downstream_ids or [],
                )
            except ValueError as exc:
                self.authorizer.record_audit(
                    actor_id=pid,
                    action="manual_close_incident",
                    outcome="rejected_policy",
                    reason=str(exc),
                    asset=asset,
                    target_id=corr_key,
                    before_state={"status": before_inc["status"], "latest_result_status": before_inc["latest_result_status"]},
                    after_state={"status": before_inc["status"]},
                )
                return {"status_code": 400, "error": str(exc)}

            # Đồng bộ đóng sự cố trên EW Engine thật
            self.engine.close(meta["ew_incident_id"], close_reason, root_cause=verification_note, actor=pid)
            self.engine.con.commit()
            self.authorizer.record_audit(
                actor_id=pid,
                action="manual_close_incident",
                outcome="allowed",
                reason="manual_verified_close",
                asset=asset,
                target_id=corr_key,
                before_state={"status": before_inc["status"], "latest_result_status": before_inc["latest_result_status"]},
                after_state={"status": closed_inc["status"], "closed_by": pid},
            )
            return {"status_code": 200, "incident": closed_inc}

    def get_audit_timeline(self, session_id, limit=50):
        with self._lock:
            pid = self.resolve_session(session_id)
            if not pid:
                return {"status_code": 401, "error": "Chưa xác thực phiên đăng nhập"}
            gov_events = self.authorizer.list_audit_events(limit=limit)
            rec_rows = [
                dict(r)
                for r in self.om_con.execute(
                    "SELECT * FROM om_reconcile_log ORDER BY id DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            ]
            return {"status_code": 200, "governance_audit": gov_events, "reconcile_log": rec_rows}
