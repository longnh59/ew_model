"""SP-05B & SP-05C (Offline): Dịch vụ tích hợp xuyên suốt kết nối EW Engine thật với Fake OpenMetadata bền vững.

Các bảo đảm toàn vẹn dữ liệu SP-05C:
- F-16: Lưu bền vững FakeOMTransport + metadata sự cố + trạng thái nguồn trên SQLite; restart toàn tiến trình
  giữ nguyên toàn bộ incident, task, occurrence, assignment, trạng thái đóng, audit, không tạo trùng, không gửi lại thông báo.
- F-17 & F-25: Kiểm tra hợp lệ mọi điều kiện (kể cả close_reason thuộc ew_engine.CLOSE_REASONS) TRƯỚC KHI ghi;
  có hàng đợi đối soát (reconcile_close_states) khi lỗi xảy ra giữa 2 bước ghi; ghi audit cả thao tác thất bại.
- F-18: Dùng chung hợp đồng trạng thái om_offline_sync.map_ew_status_to_om (WARN/SKIP/SHADOW/MISSING giữ cục bộ,
  không ép thành Failed hay Success).
- F-19: Liên kết sự cố với original_result_id và lưu immutable threshold/original evidence snapshot;
  tách bạch original_evidence, remeasurement_evidence và current_health; AI chỉ đọc đúng bằng chứng của kỳ sự cố.
- F-20: Nguồn dữ liệu giả lập có trạng thái độc lập (om_sim_source_state); nhấn đo lại KHÔNG tự nạp dữ liệu sạch
  (hỗ trợ 6 trạng thái nguồn: unfixed_still_fail, partially_fixed, fully_fixed_pass, source_disconnected,
  insufficient_data, new_error_emerged).
- F-21: Khóa tài sản bằng asset_id / FQN (không phụ thuộc tên bảng ngắn).
- F-22: Không bao giờ lấy kết quả của monitor khác làm fallback khi đo lại.
- F-23: Từ chối timestamp không hợp lệ bằng ValueError, không thay bằng time.time().
- F-24: Lọc audit timeline nghiêm ngặt theo quyền và phạm vi domain của phiên hiện tại.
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

VALID_SOURCE_SCENARIOS = (
    "unfixed_still_fail",
    "partially_fixed",
    "fully_fixed_pass",
    "source_disconnected",
    "insufficient_data",
    "new_error_emerged",
)

SOURCE_SCENARIO_LABELS = {
    "unfixed_still_fail": "Chưa khắc phục (vẫn lỗi)",
    "partially_fixed": "Khắc phục một phần (vẫn vượt ngưỡng)",
    "fully_fixed_pass": "Đã khắc phục hoàn toàn (đạt ngưỡng)",
    "source_disconnected": "Mất kết nối nguồn dữ liệu",
    "insufficient_data": "Không đủ dữ liệu để đánh giá",
    "new_error_emerged": "Phát sinh lỗi mới nghiêm trọng hơn",
}


class SystemClock:
    """Đồng hồ hệ thống thực (F-38) có thể thay thế bằng FakeClock khi kiểm thử."""

    def now_ms(self):
        return int(time.time() * 1000)

    def now_iso(self):
        return datetime.fromtimestamp(self.now_ms() / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeClock:
    """Đồng hồ tất định có thể tiêm vào dịch vụ để kiểm thử TTL, restart, clock skew (F-38)."""

    def __init__(self, initial_ms):
        self._now_ms = int(initial_ms)

    def now_ms(self):
        return int(self._now_ms)

    def now_iso(self):
        return datetime.fromtimestamp(self._now_ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def advance_ms(self, delta_ms):
        self._now_ms += int(delta_ms)
        return self._now_ms

    def advance_seconds(self, seconds):
        return self.advance_ms(int(seconds * 1000))

    def set_ms(self, ts_ms):
        self._now_ms = int(ts_ms)
        return self._now_ms


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso_to_ms(iso_str):
    """F-23: Chuyển đổi timestamp ISO-8601 nghiêm ngặt; từ chối chuỗi rỗng/lỗi, KHÔNG dùng thời gian hiện tại."""
    if not isinstance(iso_str, str) or not iso_str.strip():
        raise ValueError(f"Timestamp không hợp lệ hoặc bị thiếu: {iso_str!r}")
    try:
        dt = datetime.fromisoformat(iso_str.strip())
    except ValueError as exc:
        raise ValueError(f"Định dạng timestamp ISO-8601 không hợp lệ: {iso_str!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone(timedelta(hours=7)))
    ms = int(dt.timestamp() * 1000)
    if not (10**12 <= ms < 10**13):
        raise ValueError(f"Timestamp nằm ngoài phạm vi 13 chữ số mili giây: {ms}")
    return ms


def build_dwh_iam_fixture():
    """Fixture IAM/Catalog offline khớp bảng thật trong dq_ew/tables.csv (có thêm bảng cùng tên khác schema/DB)."""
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


def _init_workspace_tables(con):
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS om_workspace_seed_state (
            seed_key TEXT PRIMARY KEY,
            seeded_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS om_workspace_incident_meta (
            correlation_key TEXT PRIMARY KEY,
            ew_incident_id INTEGER NOT NULL,
            table_name TEXT NOT NULL,
            asset_id TEXT NOT NULL,
            asset_fqn TEXT NOT NULL,
            monitor_id TEXT NOT NULL,
            safe_monitor_id TEXT NOT NULL,
            column_name TEXT NOT NULL DEFAULT '',
            metric TEXT NOT NULL,
            operator TEXT NOT NULL DEFAULT '<=',
            period TEXT NOT NULL,
            original_result_id INTEGER,
            original_evidence_json TEXT NOT NULL,
            remeasure_evidence_json TEXT,
            last_ts_ms INTEGER NOT NULL,
            event_version INTEGER NOT NULL DEFAULT 1,
            last_measure_status TEXT NOT NULL DEFAULT 'initial_fail',
            last_success_at_ms INTEGER,
            synced_priority TEXT NOT NULL DEFAULT '',
            synced_downstream_ids_json TEXT NOT NULL DEFAULT '[]',
            synced_ew_status TEXT NOT NULL DEFAULT '',
            event_time_ms INTEGER,
            ingestion_time_ms INTEGER,
            processing_time_ms INTEGER,
            verification_time_ms INTEGER,
            close_time_ms INTEGER,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS om_sim_source_state (
            asset_id TEXT NOT NULL,
            metric TEXT NOT NULL,
            period TEXT NOT NULL,
            scenario TEXT NOT NULL DEFAULT 'unfixed_still_fail',
            custom_value REAL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (asset_id, metric, period)
        );

        CREATE TABLE IF NOT EXISTS om_close_reconcile_queue (
            correlation_key TEXT PRIMARY KEY,
            ew_incident_id INTEGER NOT NULL,
            close_reason TEXT NOT NULL,
            actor_id TEXT NOT NULL,
            verification_note TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'pending',
            last_error TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS om_workflow_conflicts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            correlation_key TEXT NOT NULL,
            ew_incident_id INTEGER NOT NULL,
            conflict_type TEXT NOT NULL,
            ew_status TEXT NOT NULL,
            om_status TEXT NOT NULL,
            source_of_truth TEXT NOT NULL DEFAULT 'openmetadata',
            detail TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'needs_reconcile',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(correlation_key, conflict_type, ew_status, om_status)
        );
        """
    )
    con.commit()
    # Nâng cấp tại chỗ cho DB cũ (F-29, F-37, F-38)
    meta_cols = {row[1] for row in con.execute("PRAGMA table_info(om_workspace_incident_meta)").fetchall()}
    for col_name, col_ddl in (
        ("last_measure_status", "TEXT NOT NULL DEFAULT 'initial_fail'"),
        ("last_success_at_ms", "INTEGER"),
        ("synced_priority", "TEXT NOT NULL DEFAULT ''"),
        ("synced_downstream_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("synced_ew_status", "TEXT NOT NULL DEFAULT ''"),
        ("event_time_ms", "INTEGER"),
        ("ingestion_time_ms", "INTEGER"),
        ("processing_time_ms", "INTEGER"),
        ("verification_time_ms", "INTEGER"),
        ("close_time_ms", "INTEGER"),
    ):
        if col_name not in meta_cols:
            con.execute(f"ALTER TABLE om_workspace_incident_meta ADD COLUMN {col_name} {col_ddl}")
    con.commit()


class OfflineWorkspaceService:
    """Dịch vụ backend E2E dùng EW Engine thật, SQLite bền vững trên đĩa, FakeOMTransport và RBAC/AI SP-05C."""

    def __init__(self, db_dir=None, seed_scenarios=True, clock=None, max_clock_skew_ms=5000):
        self._lock = threading.RLock()
        self.clock = clock if clock is not None else SystemClock()
        self.max_clock_skew_ms = int(max_clock_skew_ms)
        # F-41 Source of Truth: EW owns measurements; OM owns workflow in integrated mode
        self.workflow_source_of_truth = "openmetadata"
        self._tmp_dir_obj = None
        if db_dir is None:
            self._tmp_dir_obj = tempfile.TemporaryDirectory(prefix="ew_sp05c_")
            self.db_dir = Path(self._tmp_dir_obj.name)
        else:
            self.db_dir = Path(db_dir)
            self.db_dir.mkdir(parents=True, exist_ok=True)

        self.ew_db_path = self.db_dir / "ew_engine.db"
        self.om_db_path = self.db_dir / "om_integration.db"

        self.engine = ew_engine.Engine(db=str(self.ew_db_path))
        # R-19: mọi truy cập self.engine.con nằm trong self._lock; mở lại với check_same_thread=False cho HTTP server
        self.engine.con.close()
        self.engine.con = sqlite3.connect(str(self.ew_db_path), check_same_thread=False)
        self.engine.con.row_factory = sqlite3.Row

        self.om_con = sqlite3.connect(str(self.om_db_path), check_same_thread=False)
        self.om_con.row_factory = sqlite3.Row

        self.fixture = build_dwh_iam_fixture()
        self.catalog = om_iam_catalog.CatalogRepository(self.om_con)
        # Chỉ seed bảng fixture nếu chưa có trong catalog (không ghi đè thay đổi đổi tên/bổ sung sau restart)
        for tbl in self.fixture["tables"]:
            if self.catalog.get_by_id(tbl["id"]) is None:
                self.catalog.upsert_table(tbl)
        reports_by_id = {r["id"]: r for r in self.fixture.get("downstream_reports", [])}
        for edge in self.fixture.get("lineage", []):
            rep = reports_by_id.get(edge["downstream_asset_id"], {})
            self.om_con.execute(
                """
                INSERT OR IGNORE INTO om_lineage_edges(
                    upstream_asset_id, downstream_asset_id, downstream_fqn, downstream_name, downstream_type
                ) VALUES(?, ?, ?, ?, ?)
                """,
                (
                    edge["upstream_asset_id"],
                    edge["downstream_asset_id"],
                    rep.get("fqn", edge["downstream_asset_id"]),
                    rep.get("name", edge["downstream_asset_id"]),
                    rep.get("type", "table"),
                ),
            )
        self.om_con.commit()

        self.authorizer = om_iam_catalog.PolicyAuthorizer(self.fixture, audit_con=self.om_con)
        self.policy = om_offline_sync.IncidentPolicy()
        # F-16: FakeOMTransport gắn trực tiếp với SQLite bền vững
        self.transport = om_offline_sync.FakeOMTransport(policy=self.policy, con=self.om_con)
        self.worker = om_offline_sync.OfflineIntegrationWorker(
            self.om_con,
            self.transport,
            worker_id="e2e-workspace-worker",
            policy=self.policy,
        )
        _init_workspace_tables(self.om_con)
        self.advisor = om_ai_advisor.ReadOnlyAIAdvisor(llm_callable=om_ai_advisor.mock_offline_llm)

        # Bản đồ phiên đăng nhập phía server (R-14)
        self.sessions = {
            f"sess-{pid}": pid
            for pid in self.fixture["principals"]
            if self.fixture["principals"][pid]["principal_type"] == "user"
        }
        # F-21: Ánh xạ rõ ràng bảng EW lõi sang asset_id ổn định (không dùng tên ngắn toàn cục dễ trùng)
        self._ew_table_to_asset_id = {
            "raw_giao_dich": "tbl-dwh-raw-gd",
            "stg_giao_dich": "tbl-dwh-stg-gd",
            "mart_bao_cao_ngay": "tbl-dwh-mart-bc",
            "sandbox_phan_tich": "tbl-dwh-sandbox",
        }
        self.incident_meta = {}
        self._load_incident_meta_from_db()

        if seed_scenarios and not self._is_seeded("default_4_scenarios"):
            self.seed_real_engine_scenarios()
            self.sync_engine_incidents_to_om()
            self._mark_seeded("default_4_scenarios")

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

    def _is_seeded(self, seed_key):
        row = self.om_con.execute(
            "SELECT 1 FROM om_workspace_seed_state WHERE seed_key = ?",
            (seed_key,),
        ).fetchone()
        return row is not None

    def _mark_seeded(self, seed_key):
        self.om_con.execute(
            "INSERT OR IGNORE INTO om_workspace_seed_state(seed_key, seeded_at) VALUES(?, ?)",
            (seed_key, _now_iso()),
        )
        self.om_con.commit()

    def _load_incident_meta_from_db(self):
        self.incident_meta = {}
        rows = self.om_con.execute(
            "SELECT * FROM om_workspace_incident_meta ORDER BY ew_incident_id ASC"
        ).fetchall()
        for r in rows:
            d = dict(r)
            d["original_evidence"] = json.loads(d.pop("original_evidence_json"))
            rem_raw = d.pop("remeasure_evidence_json")
            d["remeasurement_evidence"] = json.loads(rem_raw) if rem_raw else None
            ds_raw = d.pop("synced_downstream_ids_json", "[]")
            d["synced_downstream_ids"] = json.loads(ds_raw) if ds_raw else []
            self.incident_meta[d["correlation_key"]] = d

    def _save_incident_meta(self, meta):
        self.om_con.execute(
            """
            INSERT OR REPLACE INTO om_workspace_incident_meta(
                correlation_key, ew_incident_id, table_name, asset_id, asset_fqn,
                monitor_id, safe_monitor_id, column_name, metric, operator, period,
                original_result_id, original_evidence_json, remeasure_evidence_json,
                last_ts_ms, event_version, last_measure_status, last_success_at_ms,
                synced_priority, synced_downstream_ids_json, synced_ew_status,
                event_time_ms, ingestion_time_ms, processing_time_ms,
                verification_time_ms, close_time_ms, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                meta["correlation_key"],
                int(meta["ew_incident_id"]),
                meta["table_name"],
                meta["asset_id"],
                meta["asset_fqn"],
                meta["monitor_id"],
                meta["safe_monitor_id"],
                meta.get("column_name", ""),
                meta["metric"],
                meta.get("operator", "<="),
                meta["period"],
                meta.get("original_result_id"),
                json.dumps(meta["original_evidence"], ensure_ascii=False),
                json.dumps(meta["remeasurement_evidence"], ensure_ascii=False)
                if meta.get("remeasurement_evidence") is not None
                else None,
                int(meta["last_ts_ms"]),
                int(meta["event_version"]),
                str(meta.get("last_measure_status") or "initial_fail"),
                meta.get("last_success_at_ms"),
                str(meta.get("synced_priority") or ""),
                json.dumps(sorted(str(x) for x in (meta.get("synced_downstream_ids") or [])), ensure_ascii=False),
                str(meta.get("synced_ew_status") or ""),
                meta.get("event_time_ms"),
                meta.get("ingestion_time_ms"),
                meta.get("processing_time_ms"),
                meta.get("verification_time_ms"),
                meta.get("close_time_ms"),
                self.clock.now_iso(),
            ),
        )
        self.om_con.commit()
        self.incident_meta[meta["correlation_key"]] = deepcopy(meta)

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

    def _compute_downstream_impacts(self, asset_id, ew_incident_id):
        """Lấy ảnh hưởng downstream thật từ đồ thị lineage của catalog (theo asset_id) + sự cố con của EW Engine."""
        asset = self.catalog.get_by_id(asset_id)
        impacts = list((asset or {}).get("downstream_impacts") or [])

        children = self.engine.con.execute(
            "SELECT id, table_name, monitor_ids, priority, status FROM incident WHERE parent_id = ? ORDER BY id",
            (ew_incident_id,),
        ).fetchall()
        child_by_asset_id = {}
        for c in children:
            c_aid = self._ew_table_to_asset_id.get(c["table_name"])
            if c_aid:
                child_by_asset_id[c_aid] = dict(c)

        enriched = []
        seen_ids = set()
        for imp in impacts:
            entry = dict(imp)
            if imp["id"] in child_by_asset_id:
                entry["correlated_child_incident_id"] = child_by_asset_id[imp["id"]]["id"]
                entry["correlated_status"] = child_by_asset_id[imp["id"]]["status"]
            enriched.append(entry)
            seen_ids.add(imp["id"])
        for c_aid, cdict in child_by_asset_id.items():
            if c_aid not in seen_ids:
                c_asset = self.catalog.get_by_id(c_aid)
                enriched.append({
                    "id": c_aid,
                    "fqn": c_asset["fqn"] if c_asset else f"dwh.public.{cdict['table_name']}",
                    "name": cdict["table_name"],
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

    def _make_evidence_snapshot(self, res_row, monitor_id, agg, op, event_version=1):
        return {
            "result_id": int(res_row["result_id"]) if "result_id" in res_row.keys() else None,
            "monitor_id": monitor_id,
            "period": str(res_row["observed_for"]),
            "collected_at": str(res_row["collected_at"]),
            "status": str(res_row["status"]),
            "operator": op,
            "aggregates": deepcopy(agg),
            "lo": res_row["lo"],
            "hi": res_row["hi"],
            "detail": str(res_row["detail"] or ""),
            "event_version": int(event_version),
        }

    def list_workflow_conflicts(self, state=None):
        """F-41: Liệt kê các xung đột workflow giữa EW và OM cần đối soát."""
        with self._lock:
            if state:
                rows = self.om_con.execute(
                    "SELECT * FROM om_workflow_conflicts WHERE state = ? ORDER BY id DESC", (state,)
                ).fetchall()
            else:
                rows = self.om_con.execute("SELECT * FROM om_workflow_conflicts ORDER BY id DESC").fetchall()
            return [dict(r) for r in rows]

    def sync_engine_incidents_to_om(self):
        """Đọc sự cố gốc thật từ EW Engine, phân tách 7 loại sự kiện (F-40) và phát hiện xung đột workflow (F-41)."""
        with self._lock:
            roots = self.engine.con.execute(
                "SELECT * FROM incident WHERE parent_id IS NULL ORDER BY id ASC"
            ).fetchall()
            synced = []
            skipped_local = []
            needs_reconcile = []
            workflow_conflicts = []
            event_types_emitted = []
            for inc in roots:
                inc_id = inc["id"]
                table_name = inc["table_name"]
                asset_id = self._ew_table_to_asset_id.get(table_name)
                asset = self.catalog.get_by_id(asset_id) if asset_id else None
                if not asset:
                    continue
                corr_key = f"EW-INC-{inc_id:03d}"

                # F-30 + F-37 + F-40 + F-41:
                # - Bảo toàn original_evidence & remeasurement_evidence, không reset event_version.
                # - F-41: Nếu EW tự đóng trực tiếp trong khi OM (source of truth workflow) vẫn mở -> GHI XUNG ĐỘT & needs_reconcile!
                # - F-40: Priority/Downstream thay đổi đi qua enqueue_metadata_event (KHÔNG tạo TestCaseResult mới!).
                if corr_key in self.incident_meta:
                    meta = deepcopy(self.incident_meta[corr_key])
                    ew_priority = str(inc["priority"])
                    ew_status_str = str(inc["status"])
                    ew_impacts = self._compute_downstream_impacts(asset["asset_id"], inc_id)
                    ew_impact_ids = sorted(str(d["id"]) for d in ew_impacts if d.get("id"))

                    prev_priority = str(meta.get("synced_priority") or "")
                    prev_impact_ids = sorted(str(x) for x in (meta.get("synced_downstream_ids") or []))
                    prev_ew_status = str(meta.get("synced_ew_status") or "")

                    om_existing = None
                    try:
                        om_existing = self.transport.get_incident(corr_key)
                    except (ConnectionError, TimeoutError):
                        om_existing = None
                    if not prev_priority and om_existing is not None:
                        prev_priority = str(om_existing.get("priority") or ew_priority)
                        prev_impact_ids = sorted(str(d.get("id")) for d in (om_existing.get("downstream_impacts") or []) if d.get("id"))
                        prev_ew_status = ew_status_str
                        meta["synced_priority"] = prev_priority
                        meta["synced_downstream_ids"] = prev_impact_ids
                        meta["synced_ew_status"] = prev_ew_status
                        self._save_incident_meta(meta)

                    # F-41: Phát hiện xung đột Source-of-Truth (EW đã đóng nhưng OM vẫn đang mở!)
                    om_status_now = str(om_existing.get("status") or "Unknown") if om_existing else "Unknown"
                    if ew_status_str == ew_engine.CLOSED and om_existing is not None and om_status_now != "Resolved":
                        detail = (
                            f"Xung đột workflow (F-41): EW đóng trực tiếp sự cố {corr_key} ('{ew_status_str}') "
                            f"nhưng OM (source_of_truth={self.workflow_source_of_truth}) vẫn ở trạng thái '{om_status_now}'; "
                            "không tạo TestCaseResult giả và không đánh dấu đóng thành công."
                        )
                        now_iso = self.clock.now_iso()
                        self.om_con.execute(
                            """
                            INSERT OR IGNORE INTO om_workflow_conflicts(
                                correlation_key, ew_incident_id, conflict_type, ew_status, om_status,
                                source_of_truth, detail, state, created_at, updated_at
                            ) VALUES(?, ?, 'ew_closed_while_om_open', ?, ?, ?, ?, 'needs_reconcile', ?, ?)
                            """,
                            (corr_key, inc_id, ew_status_str, om_status_now, self.workflow_source_of_truth, detail, now_iso, now_iso),
                        )
                        self.worker._log_reconcile(None, meta["safe_monitor_id"], "workflow_conflict", detail)
                        self.om_con.commit()
                        self.authorizer.record_audit(
                            actor_id="bot-ew-sync",
                            action="sync_workflow_conflict",
                            outcome="needs_reconcile",
                            reason=detail,
                            asset=asset,
                            target_id=corr_key,
                            before_state={"ew_status": prev_ew_status, "om_status": om_status_now},
                            after_state={"ew_status": ew_status_str, "om_status": om_status_now},
                        )
                        conflict_rec = {
                            "correlation_key": corr_key,
                            "ew_incident_id": inc_id,
                            "conflict_type": "ew_closed_while_om_open",
                            "ew_status": ew_status_str,
                            "om_status": om_status_now,
                            "reason": detail,
                        }
                        workflow_conflicts.append(conflict_rec)
                        needs_reconcile.append(conflict_rec)
                        continue

                    priority_changed = ew_priority != prev_priority
                    downstream_changed = ew_impact_ids != prev_impact_ids
                    lifecycle_changed = ew_status_str != prev_ew_status

                    if not (priority_changed or downstream_changed or lifecycle_changed):
                        synced.append(corr_key)
                        continue

                    # F-40: Chỉ phát sự kiện metadata (PriorityChanged / DownstreamChanged / IncidentAcknowledged),
                    # TUYỆT ĐỐI KHÔNG gọi enqueue_ew_result (không tạo TestCaseResult giả!)
                    next_ver = int(meta["event_version"]) + 1
                    proc_ms = self.clock.now_ms()
                    update_ts_ms = max(int(meta["last_ts_ms"]), proc_ms)
                    ev_type = (
                        "PriorityChanged"
                        if priority_changed
                        else ("DownstreamChanged" if downstream_changed else "IncidentAcknowledged")
                    )

                    self.worker.enqueue_metadata_event(
                        monitor_id=meta["safe_monitor_id"],
                        root_incident_key=corr_key,
                        event_type=ev_type,
                        priority=ew_priority,
                        period=meta["period"],
                        timestamp_ms=update_ts_ms,
                        downstream_impacts=ew_impacts,
                        event_version=next_ver,
                    )
                    event_types_emitted.append(ev_type)
                    meta["event_version"] = next_ver
                    meta["last_ts_ms"] = update_ts_ms
                    meta["processing_time_ms"] = proc_ms
                    meta["synced_priority"] = ew_priority
                    meta["synced_downstream_ids"] = ew_impact_ids
                    meta["synced_ew_status"] = ew_status_str
                    self._save_incident_meta(meta)
                    self.authorizer.record_audit(
                        actor_id="bot-ew-sync",
                        action=f"sync_{ev_type}",
                        outcome="enqueued",
                        reason=(
                            f"event_type={ev_type}; priority:{prev_priority}->{ew_priority}; "
                            f"downstream_changed={downstream_changed}; lifecycle:{prev_ew_status}->{ew_status_str}"
                        ),
                        asset=asset,
                        target_id=corr_key,
                        before_state={
                            "priority": prev_priority,
                            "downstream_ids": prev_impact_ids,
                            "ew_status": prev_ew_status,
                        },
                        after_state={
                            "priority": ew_priority,
                            "downstream_ids": ew_impact_ids,
                            "ew_status": ew_status_str,
                            "event_version": next_ver,
                            "event_type": ev_type,
                        },
                    )
                    synced.append(corr_key)
                    continue

                mids = json.loads(inc["monitor_ids"] or "[]")
                primary_mid = mids[0] if mids else ""
                if not primary_mid:
                    reason = f"Sự cố EW #{inc_id} thiếu monitor_ids; không thể xác định result chính xác"
                    self.worker._log_reconcile(None, f"ew_inc_{inc_id}", "missing_exact_monitor_result", reason)
                    self.om_con.commit()
                    self.authorizer.record_audit(
                        actor_id="bot-ew-sync",
                        action="sync_engine_incident",
                        outcome="needs_reconcile",
                        reason=reason,
                        asset=asset,
                        target_id=corr_key,
                    )
                    needs_reconcile.append({"ew_incident_id": inc_id, "correlation_key": corr_key, "reason": reason})
                    continue

                # F-31: CHỈ lấy result khớp chính xác cả incident_id VÀ monitor_id; TUYỆT ĐỐI KHÔNG fallback monitor khác!
                res_row = self.engine.con.execute(
                    """
                    SELECT rowid AS result_id, *
                      FROM result
                     WHERE incident_id = ? AND monitor_id = ?
                     ORDER BY rowid ASC
                     LIMIT 1
                    """,
                    (inc_id, primary_mid),
                ).fetchone()
                if res_row is None:
                    reason = f"Không tìm thấy result khớp (incident_id={inc_id}, monitor_id={primary_mid}); cấm mượn monitor khác (F-31)"
                    self.worker._log_reconcile(None, primary_mid.replace(".", "_"), "missing_exact_monitor_result", reason)
                    self.om_con.commit()
                    self.authorizer.record_audit(
                        actor_id="bot-ew-sync",
                        action="sync_engine_incident",
                        outcome="needs_reconcile",
                        reason=reason,
                        asset=asset,
                        target_id=corr_key,
                    )
                    needs_reconcile.append({"ew_incident_id": inc_id, "correlation_key": corr_key, "monitor_id": primary_mid, "reason": reason})
                    continue

                # F-18: Dùng chung hợp đồng trạng thái SP-01 (không ép WARN -> FAIL hay SKIP -> PASS!)
                om_status = om_offline_sync.map_ew_status_to_om(res_row["status"])
                if om_status is None:
                    skipped_local.append({"ew_incident_id": inc_id, "status": res_row["status"]})
                    continue
                ew_outbound = "FAIL" if om_status == "Failed" else "PASS"

                agg, op = self._extract_threshold_for_result(primary_mid, res_row)
                impacts = self._compute_downstream_impacts(asset["asset_id"], inc_id)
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
                    ew_status=ew_outbound,
                    timestamp_ms=ts_ms,
                    aggregates=agg,
                    downstream_impacts=impacts,
                    event_version=1,
                    is_root_cause=True,
                )

                orig_ev = self._make_evidence_snapshot(res_row, primary_mid, agg, op, event_version=1)
                proc_ms = self.clock.now_ms()
                meta = {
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
                    "original_result_id": orig_ev["result_id"],
                    "original_evidence": orig_ev,
                    "remeasurement_evidence": None,
                    "last_ts_ms": ts_ms,
                    "event_version": 1,
                    "last_measure_status": "verified_fail" if om_status == "Failed" else "verified_pass",
                    "last_success_at_ms": proc_ms if om_status == "Success" else None,
                    "synced_priority": str(inc["priority"]),
                    "synced_downstream_ids": sorted(str(d["id"]) for d in impacts if d.get("id")),
                    "synced_ew_status": str(inc["status"]),
                    "event_time_ms": ts_ms,
                    "ingestion_time_ms": ts_ms,
                    "processing_time_ms": proc_ms,
                    "verification_time_ms": proc_ms if om_status == "Success" else None,
                    "close_time_ms": None,
                }
                self._save_incident_meta(meta)
                # F-20: khởi tạo trạng thái nguồn mặc định là 'unfixed_still_fail' (chưa khắc phục!)
                self.om_con.execute(
                    """
                    INSERT OR IGNORE INTO om_sim_source_state(asset_id, metric, period, scenario, custom_value, updated_at)
                    VALUES(?, ?, ?, 'unfixed_still_fail', NULL, ?)
                    """,
                    (asset["asset_id"], res_row["metric"], str(res_row["observed_for"]), _now_iso()),
                )
                self.om_con.commit()
                event_types_emitted.append("MeasurementRecorded")
                synced.append(corr_key)

            flush_stats = self.worker.flush_outbox()
            return {
                "synced_keys": synced,
                "skipped_local": skipped_local,
                "needs_reconcile": needs_reconcile,
                "workflow_conflicts": workflow_conflicts,
                "event_types_emitted": event_types_emitted,
                "flush": flush_stats,
            }

    # --- F-20: Quản lý trạng thái nguồn dữ liệu giả lập độc lập với chức năng đo lại ---

    def get_source_scenario(self, asset_id, metric, period):
        row = self.om_con.execute(
            "SELECT scenario, custom_value, updated_at FROM om_sim_source_state WHERE asset_id=? AND metric=? AND period=?",
            (asset_id, metric, str(period)),
        ).fetchone()
        if row:
            return {
                "scenario": row["scenario"],
                "label": SOURCE_SCENARIO_LABELS.get(row["scenario"], row["scenario"]),
                "custom_value": row["custom_value"],
                "updated_at": row["updated_at"],
            }
        return {
            "scenario": "unfixed_still_fail",
            "label": SOURCE_SCENARIO_LABELS["unfixed_still_fail"],
            "custom_value": None,
            "updated_at": "",
        }

    def set_source_scenario(self, asset_id, metric, period, scenario, custom_value=None):
        """Thiết lập trạng thái thực tế của nguồn dữ liệu giả lập (tách biệt hoàn toàn khỏi hàm đo lại)."""
        if scenario not in VALID_SOURCE_SCENARIOS:
            raise ValueError(f"Kịch bản nguồn không hợp lệ: {scenario!r}. Cho phép: {VALID_SOURCE_SCENARIOS}")
        with self._lock:
            self.om_con.execute(
                """
                INSERT OR REPLACE INTO om_sim_source_state(asset_id, metric, period, scenario, custom_value, updated_at)
                VALUES(?, ?, ?, ?, ?, ?)
                """,
                (asset_id, metric, str(period), scenario, custom_value, _now_iso()),
            )
            self.om_con.commit()
            return self.get_source_scenario(asset_id, metric, period)

    def _read_simulated_source_measurement(self, meta):
        """Đọc giá trị thực tế hiện có từ nguồn giả lập theo (asset_id, metric, period)."""
        state = self.get_source_scenario(meta["asset_id"], meta["metric"], meta["period"])
        sc = state["scenario"]
        metric = meta["metric"]
        orig_val = float(meta["original_evidence"]["aggregates"].get("observed", 0.0))

        if sc == "source_disconnected":
            return {"ok": False, "kind": "source_disconnected", "error": "Mất kết nối tới nguồn dữ liệu (timeout/refused)."}
        if sc == "insufficient_data":
            return {"ok": False, "kind": "insufficient_data", "error": "Nguồn trả về tập mẫu rỗng/thiếu dữ liệu, không thể kết luận PASS."}

        if state["custom_value"] is not None:
            val = float(state["custom_value"])
        elif sc == "unfixed_still_fail":
            val = orig_val
        elif sc == "partially_fixed":
            partial_map = {
                "null_rate": 0.045,
                "hours_since_last_load": 7.2,
                "duplicate_count": 12.0,
                "job_status": 0.0,
                "recon_diff": 0.02,
            }
            val = partial_map.get(metric, orig_val)
        elif sc == "new_error_emerged":
            worse_map = {
                "null_rate": 0.145,
                "hours_since_last_load": 14.0,
                "duplicate_count": 120.0,
                "job_status": 0.0,
                "recon_diff": 0.18,
            }
            val = worse_map.get(metric, orig_val * 1.5 + 1.0)
        else:  # fully_fixed_pass
            clean_map = {
                "null_rate": 0.020,
                "hours_since_last_load": 1.0,
                "duplicate_count": 0.0,
                "job_status": 1.0,
                "recon_diff": 0.001,
            }
            val = clean_map.get(metric, 0.0)

        return {"ok": True, "scenario": sc, "value": val}

    # --- Phiên & Truy vấn Workspace ---

    def resolve_session(self, session_id):
        sid = str(session_id or "").strip()
        return self.sessions.get(sid)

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

    def _compute_current_health(self, meta):
        """F-19: Tính sức khỏe mới nhất của monitor (có thể ở kỳ mới hơn), tách biệt hoàn toàn với original_evidence."""
        row = self.engine.con.execute(
            """
            SELECT rowid AS result_id, monitor_id, observed_for, collected_at, status, value, lo, hi, detail
              FROM result
             WHERE monitor_id = ?
             ORDER BY observed_for DESC, rowid DESC
             LIMIT 1
            """,
            (meta["monitor_id"],),
        ).fetchone()
        if not row:
            return None
        return {
            "result_id": int(row["result_id"]),
            "monitor_id": row["monitor_id"],
            "period": str(row["observed_for"]),
            "collected_at": str(row["collected_at"]),
            "status": str(row["status"]),
            "observed": float(row["value"]) if row["value"] is not None else None,
            "lo": row["lo"],
            "hi": row["hi"],
            "detail": str(row["detail"] or ""),
        }

    def _build_evidence_bundle(self, corr_key):
        """F-19: Dựng gói bằng chứng gắn chặt với sự cố (original_evidence + remeasurement_evidence cùng kỳ), KHÔNG lấy kỳ khác."""
        meta = self.incident_meta[corr_key]
        inc = self.transport.get_incident(corr_key)
        orig = deepcopy(meta["original_evidence"])
        rem = deepcopy(meta["remeasurement_evidence"]) if meta.get("remeasurement_evidence") else None
        cur_health = self._compute_current_health(meta)

        # Bằng chứng hoạt động cho sự cố: ưu tiên bằng chứng đo lại CỦA CHÍNH SỰ CỐ NÀY nếu đã đo lại, ngược lại dùng bằng chứng gốc!
        active_ev = rem if rem is not None else orig
        active_status = "Success" if active_ev["status"] == "PASS" else ("Failed" if active_ev["status"] == "FAIL" else active_ev["status"])

        res_rows = self.engine.con.execute(
            """
            SELECT rowid AS result_id, monitor_id, table_name, column_name, metric, observed_for,
                   collected_at, status, value, lo, hi, detail
              FROM result
             WHERE monitor_id = ?
             ORDER BY rowid DESC
             LIMIT 20
            """,
            (meta["monitor_id"],),
        ).fetchall()

        safe_col_label = meta["column_name"]
        if safe_col_label in om_ai_advisor.BANNED_KEYS:
            safe_col_label = f"col_{safe_col_label}_masked"

        ai_bundle = {
            "incident_id": corr_key,
            "priority": inc["priority"] if inc else "P2",
            "asset_id": meta["asset_id"],
            "asset_fqn": meta["asset_fqn"],
            "column_name": safe_col_label,
            "period": orig["period"],
            "metric": meta["metric"],
            "operator": active_ev.get("operator") or meta["operator"],
            "status": active_status,
            "aggregates": deepcopy(active_ev["aggregates"]),
            "downstream_impacts": list((inc or {}).get("downstream_impacts") or []),
            "original_result_id": orig.get("result_id"),
            "evidence_event_version": active_ev.get("event_version", 1),
        }
        return ai_bundle, orig, rem, cur_health, [dict(r) for r in res_rows]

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
                if not asset:
                    continue
                auth = self.authorizer.authorize(pid, "view_incident", asset, log_denied=False)
                if not auth["allowed"]:
                    continue
                inc = self.transport.get_incident(corr_key)
                if inc is None:
                    continue
                task = self.transport.tasks.get(inc["task_id"])
                src_state = self.get_source_scenario(meta["asset_id"], meta["metric"], meta["period"])
                waiting_verify = (
                    inc["status"] != "Resolved" and inc.get("latest_result_status") == "Success"
                )
                sla_state = (
                    "completed" if inc["status"] == "Resolved"
                    else ("overdue" if inc["priority"] == "P1" and not (task and task.get("assignee_id")) else "at_risk")
                )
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
                    "waiting_verification": waiting_verify,
                    "sla_state": sla_state,
                    "source_scenario": src_state["scenario"],
                    "source_scenario_label": src_state["label"],
                    "original_observed": meta["original_evidence"]["aggregates"].get("observed"),
                    "original_threshold": meta["original_evidence"]["aggregates"].get("threshold"),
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
                "source_scenarios": SOURCE_SCENARIO_LABELS,
                "policy": {
                    "q26_status": om_iam_catalog.Q26_PROPOSED_PERMISSION_MATRIX["status"],
                    "q59_status": self.policy.policy_status,
                    "auto_close_on_success": self.policy.auto_close_on_success,
                    "require_remeasure_success_to_close": self.policy.require_remeasure_success_to_close,
                    "require_downstream_verification_to_close": self.policy.require_downstream_verification_to_close,
                    "close_reasons": list(ew_engine.CLOSE_REASONS),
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
            ai_bundle, orig_ev, rem_ev, cur_health, history_rows = self._build_evidence_bundle(corr_key)
            tc_fqn = self.worker.get_id_map(meta["safe_monitor_id"])["test_case_fqn"]
            om_results = self.transport.list_test_case_results(tc_fqn)
            occurrences = self.transport.list_occurrences(corr_key)
            ew_inc = dict(
                self.engine.con.execute("SELECT * FROM incident WHERE id = ?", (meta["ew_incident_id"],)).fetchone()
            )
            src_state = self.get_source_scenario(meta["asset_id"], meta["metric"], meta["period"])
            # Tóm tắt tiếng Việt dễ hiểu cho người vận hành
            summary_vi = (
                f"Bảng {asset['fqn']} kỳ {orig_ev['period']} ghi nhận bất thường chỉ số {meta['metric']} "
                f"(đo được {orig_ev['aggregates'].get('observed')} so với ngưỡng {orig_ev['operator']} "
                f"{orig_ev['aggregates'].get('threshold')}), ưu tiên {inc['priority']}, "
                f"ảnh hưởng {len(inc.get('downstream_impacts') or [])} tài sản phụ thuộc."
            )
            return {
                "status_code": 200,
                "incident": inc,
                "task": task,
                "asset": asset,
                "ew_incident": ew_inc,
                "summary_vi": summary_vi,
                "evidence": ai_bundle,
                "original_evidence": orig_ev,
                "remeasurement_evidence": rem_ev,
                "current_health": cur_health,
                "source_state": src_state,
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
            ai_bundle, orig_ev, rem_ev, cur_health, _ = self._build_evidence_bundle(corr_key)
            adv = om_ai_advisor.ReadOnlyAIAdvisor(
                llm_callable=None if simulate_llm_outage else om_ai_advisor.mock_offline_llm
            )
            res = adv.advise_for_principal(pid, asset, ai_bundle, self.authorizer)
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
            return {
                "status_code": 200,
                "advice": res["advice"],
                "evidence_used": {
                    "original_evidence": orig_ev,
                    "remeasurement_evidence": rem_ev,
                    "current_health": cur_health,
                },
            }

    def remeasure_incident(self, session_id, corr_key, event_time_ms=None, ingestion_time_ms=None):
        """F-20, F-22, F-19, F-38: Đọc nguồn có trạng thái độc lập, tách 5 mốc thời gian và chặn kết quả đến muộn."""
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

            # F-38: Chặn kết quả đến muộn (event_time_ms cũ hơn mốc xác minh mới hơn) để không gia hạn TTL sai!
            existing_ver_ms = meta.get("verification_time_ms")
            if event_time_ms is not None and existing_ver_ms is not None and int(event_time_ms) < int(existing_ver_ms):
                self.authorizer.record_audit(
                    actor_id=pid,
                    action="trigger_remeasure",
                    outcome="rejected_late_result",
                    reason=f"event_time_ms={event_time_ms} cũ hơn verification_time_ms={existing_ver_ms}",
                    asset=asset,
                    target_id=corr_key,
                )
                return {
                    "status_code": 409,
                    "error": (
                        f"Từ chối kết quả đo lại đến muộn (event_time_ms={event_time_ms} < "
                        f"verification_time_ms={existing_ver_ms}); không được gia hạn TTL (F-38)"
                    ),
                }

            src_read = self._read_simulated_source_measurement(meta)
            if not src_read["ok"]:
                kind = src_read["kind"]
                http_code = 503 if kind == "source_disconnected" else 422
                # F-29: Cập nhật trạng thái lần đo gần nhất không xác minh được để chặn đóng bằng PASS cũ!
                meta["last_measure_status"] = f"failed_{kind}"
                self._save_incident_meta(meta)
                cur_om_status = self.transport.get_incident(corr_key)["latest_result_status"]
                self.authorizer.record_audit(
                    actor_id=pid,
                    action="trigger_remeasure",
                    outcome=f"failed_{kind}",
                    reason=src_read["error"],
                    asset=asset,
                    target_id=corr_key,
                    before_state={"latest_result_status": cur_om_status},
                    after_state={"latest_result_status": cur_om_status, "last_measure_status": meta["last_measure_status"]},
                )
                return {"status_code": http_code, "error": src_read["error"], "kind": kind}

            measured_val = src_read["value"]
            day_obj = date.fromisoformat(meta["period"])
            kw = {"numerator": measured_val * 1e6, "denominator": 1e6} if meta["metric"] == "null_rate" else {}
            eval_out = self._push_engine_point(
                meta["table_name"],
                meta["metric"],
                day_obj,
                measured_val,
                column=meta["column_name"],
                hh=6,
                mm=min(59, 30 + int(meta["event_version"])),
                **kw,
            )

            # F-22: TUYỆT ĐỐI KHÔNG rơi về eval_out[0] của monitor khác!
            matched = next((r for r in eval_out if r["monitor_id"] == meta["monitor_id"]), None)
            if matched is None:
                meta["last_measure_status"] = "failed_monitor_missing"
                self._save_incident_meta(meta)
                self.authorizer.record_audit(
                    actor_id=pid,
                    action="trigger_remeasure",
                    outcome="failed_monitor_missing",
                    reason=f"Monitor mục tiêu {meta['monitor_id']} không trả kết quả đánh giá",
                    asset=asset,
                    target_id=corr_key,
                    before_state={"latest_result_status": self.transport.get_incident(corr_key)["latest_result_status"]},
                    after_state={"latest_result_status": self.transport.get_incident(corr_key)["latest_result_status"], "last_measure_status": "failed_monitor_missing"},
                )
                return {
                    "status_code": 422,
                    "error": f"Monitor mục tiêu {meta['monitor_id']} không có kết quả đánh giá; không dùng monitor khác thay thế.",
                }

            om_status = om_offline_sync.map_ew_status_to_om(matched["status"])
            if om_status is None:
                meta["last_measure_status"] = "local_only_status"
                self._save_incident_meta(meta)
                self.authorizer.record_audit(
                    actor_id=pid,
                    action="trigger_remeasure",
                    outcome="local_only_status",
                    reason=f"Kết quả đo lại là {matched['status']}; giữ cục bộ theo SP-01, không suy diễn Success",
                    asset=asset,
                    target_id=corr_key,
                    before_state={"latest_result_status": self.transport.get_incident(corr_key)["latest_result_status"]},
                    after_state={"latest_result_status": self.transport.get_incident(corr_key)["latest_result_status"], "last_measure_status": "local_only_status"},
                )
                return {
                    "status_code": 422,
                    "error": f"Kết quả đo lại là {matched['status']} (giữ cục bộ theo SP-01, không đẩy Success sang OM).",
                    "engine_result": matched,
                }

            before_inc = self.transport.get_incident(corr_key)
            meta["event_version"] = int(meta["event_version"]) + 1
            res_row = self.engine.con.execute(
                "SELECT rowid AS result_id, * FROM result WHERE monitor_id = ? ORDER BY rowid DESC LIMIT 1",
                (meta["monitor_id"],),
            ).fetchone()
            res_ts_ms = _iso_to_ms(res_row["collected_at"])
            ev_ts_ms = int(event_time_ms) if event_time_ms is not None else res_ts_ms
            ing_ts_ms = int(ingestion_time_ms) if ingestion_time_ms is not None else self.clock.now_ms()
            proc_ts_ms = self.clock.now_ms()
            ver_ts_ms = proc_ts_ms
            new_ts_ms = max(int(meta["last_ts_ms"]), ev_ts_ms, proc_ts_ms)
            meta["last_ts_ms"] = new_ts_ms
            meta["event_time_ms"] = ev_ts_ms
            meta["ingestion_time_ms"] = ing_ts_ms
            meta["processing_time_ms"] = proc_ts_ms

            agg, op = self._extract_threshold_for_result(meta["monitor_id"], res_row)
            ew_outbound = "PASS" if om_status == "Success" else "FAIL"
            self.worker.enqueue_ew_result(
                monitor_id=meta["safe_monitor_id"],
                root_incident_key=corr_key,
                priority=before_inc["priority"],
                period=meta["period"],
                ew_status=ew_outbound,
                timestamp_ms=new_ts_ms,
                aggregates=agg,
                downstream_impacts=before_inc.get("downstream_impacts") or [],
                event_version=meta["event_version"],
                is_root_cause=True,
            )
            flush_stats = self.worker.flush_outbox()
            after_inc = self.transport.get_incident(corr_key)

            # F-19, F-29, F-38: cập nhật remeasurement_evidence + 5 mốc thời gian tách biệt
            meta["remeasurement_evidence"] = self._make_evidence_snapshot(
                res_row, meta["monitor_id"], agg, op, event_version=meta["event_version"]
            )
            if om_status == "Success":
                meta["last_measure_status"] = "verified_pass"
                meta["last_success_at_ms"] = ver_ts_ms
                meta["verification_time_ms"] = ver_ts_ms
            else:
                meta["last_measure_status"] = "verified_fail"
            self._save_incident_meta(meta)

            self.authorizer.record_audit(
                actor_id=pid,
                action="trigger_remeasure",
                outcome="allowed",
                reason=f"source_{src_read['scenario']}_engine_{matched['status']}",
                asset=asset,
                target_id=corr_key,
                before_state={"latest_result_status": before_inc["latest_result_status"], "status": before_inc["status"]},
                after_state={
                    "latest_result_status": after_inc["latest_result_status"],
                    "status": after_inc["status"],
                    "observed": measured_val,
                    "verification_time_ms": meta.get("verification_time_ms"),
                },
            )
            return {
                "status_code": 200,
                "source_scenario": src_read["scenario"],
                "engine_result": matched,
                "remeasurement_evidence": meta["remeasurement_evidence"],
                "incident": after_inc,
                "flush": flush_stats,
                "timestamps": {
                    "event_time_ms": ev_ts_ms,
                    "ingestion_time_ms": ing_ts_ms,
                    "processing_time_ms": proc_ts_ms,
                    "verification_time_ms": meta.get("verification_time_ms"),
                },
            }

    def close_incident(
        self,
        session_id,
        corr_key,
        verification_note,
        verified_downstream_ids=None,
        close_reason="đã sửa",
        _inject_ew_close_error=False,
        _inject_om_disconnect_before_close=False,
    ):
        """F-17, F-25, F-27, F-29: Validate toàn bộ điều kiện trước ghi; phân biệt pending/remote_confirmed/needs_reconcile/completed."""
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

            try:
                before_inc = self.transport.get_incident(corr_key)
            except (ConnectionError, TimeoutError) as exc:
                self.authorizer.record_audit(
                    actor_id=pid,
                    action="manual_close_incident",
                    outcome="failed_om_offline",
                    reason=str(exc),
                    asset=asset,
                    target_id=corr_key,
                )
                return {"status_code": 503, "error": f"OpenMetadata đang mất kết nối trước khi kiểm tra trạng thái: {exc}"}

            ew_row = self.engine.con.execute(
                "SELECT id, status FROM incident WHERE id = ?",
                (meta["ew_incident_id"],),
            ).fetchone()

            # --- BƯỚC 1: VALIDATE TẤT CẢ ĐIỀU KIỆN TRƯỚC BẤT KỲ GHI NÀO (F-17, F-29, F-38) ---
            # F-38: Dùng đồng hồ tiêm được (self.clock.now_ms()), TUYỆT ĐỐI KHÔNG tự cộng +60000ms vào last_ts_ms!
            close_ts_ms = self.clock.now_ms()
            ver_ref_ms = meta.get("last_success_at_ms")
            if ver_ref_ms is None:
                ver_ref_ms = meta.get("verification_time_ms")
            val_err = None
            if close_reason not in ew_engine.CLOSE_REASONS:
                val_err = f"Lý do đóng không hợp lệ: {close_reason!r}. Chỉ chấp nhận: {ew_engine.CLOSE_REASONS}"
            elif not str(verification_note or "").strip():
                val_err = "Phải có ghi chú xác minh khi đóng sự cố thủ công"
            elif before_inc is None or before_inc["status"] == "Resolved":
                val_err = f"Sự cố {corr_key} đã đóng hoặc không tồn tại trên OM"
            elif ew_row is None or ew_row["status"] == ew_engine.CLOSED:
                val_err = f"Sự cố EW #{meta['ew_incident_id']} đã đóng hoặc không tồn tại"
            else:
                is_non_fix = close_reason in self.policy.allow_non_fix_close_reasons
                if not is_non_fix:
                    last_m = str(meta.get("last_measure_status") or "initial_fail")
                    if self.policy.require_remeasure_success_to_close and before_inc.get("latest_result_status") != "Success":
                        val_err = "Không được đóng sự cố khi chưa có kết quả đo lại thành công (latest_result_status != Success)"
                    elif self.policy.require_remeasure_success_to_close and last_m != "verified_pass":
                        val_err = (
                            f"Không được đóng thông thường vì lần đo gần nhất không xác minh được ({last_m}); "
                            "hãy đo lại PASS hoặc dùng lý do ngoại lệ được duyệt (F-29)"
                        )
                    elif ver_ref_ms is not None and (close_ts_ms - int(ver_ref_ms)) < -self.max_clock_skew_ms:
                        val_err = (
                            f"Phát hiện sai lệch đồng hồ lùi (close_time_ms={close_ts_ms} < "
                            f"verification_time_ms={ver_ref_ms}); từ chối đóng để bảo vệ kiểm tra TTL (F-38)"
                        )
                    elif (
                        self.policy.evidence_max_age_ms is not None
                        and ver_ref_ms is not None
                        and (close_ts_ms - int(ver_ref_ms)) > int(self.policy.evidence_max_age_ms)
                    ):
                        val_err = (
                            f"Bằng chứng đo lại PASS đã hết hiệu lực (tuổi {close_ts_ms - int(ver_ref_ms)}ms > "
                            f"{self.policy.evidence_max_age_ms}ms); cần đo lại mới trước khi đóng (F-29/F-38)"
                        )
                    elif self.policy.require_downstream_verification_to_close:
                        required_ids = {
                            str(d.get("id") or d.get("fqn"))
                            for d in (before_inc.get("downstream_impacts") or [])
                            if d.get("id") or d.get("fqn")
                        }
                        provided = {str(x) for x in (verified_downstream_ids or [])}
                        missing = sorted(required_ids - provided)
                        if missing:
                            val_err = f"Chưa xác minh chạy lại đủ báo cáo/bảng downstream trước khi đóng: {missing}"

            if val_err:
                self.authorizer.record_audit(
                    actor_id=pid,
                    action="manual_close_incident",
                    outcome="rejected_validation",
                    reason=val_err,
                    asset=asset,
                    target_id=corr_key,
                    before_state={
                        "status": before_inc["status"] if before_inc else None,
                        "close_reason": close_reason,
                        "last_measure_status": meta.get("last_measure_status"),
                    },
                    after_state={"status": before_inc["status"] if before_inc else None},
                )
                return {"status_code": 400, "error": val_err}

            # --- BƯỚC 2: GHI HÀNG ĐỢI ĐỐI SOÁT (state='pending') -> ĐÓNG OM -> remote_confirmed -> ĐÓNG EW -> completed ---
            now_iso = _now_iso()
            self.om_con.execute(
                """
                INSERT OR REPLACE INTO om_close_reconcile_queue(
                    correlation_key, ew_incident_id, close_reason, actor_id,
                    verification_note, state, last_error, created_at, updated_at
                ) VALUES(?, ?, ?, ?, ?, 'pending', '', ?, ?)
                """,
                (corr_key, meta["ew_incident_id"], close_reason, pid, verification_note, now_iso, now_iso),
            )
            self.om_con.commit()

            try:
                if _inject_om_disconnect_before_close:
                    self.transport.offline = True
                closed_inc = self.worker.manual_close_incident(
                    corr_key,
                    closed_at_ms=close_ts_ms,
                    actor=pid,
                    verification_note=verification_note,
                    close_reason=close_reason,
                    verified_downstream_ids=verified_downstream_ids or [],
                )
            except (ConnectionError, TimeoutError) as exc:
                self.om_con.execute(
                    "UPDATE om_close_reconcile_queue SET state = 'pending', last_error = ?, updated_at = ? WHERE correlation_key = ?",
                    (str(exc), _now_iso(), corr_key),
                )
                self.om_con.commit()
                self.authorizer.record_audit(
                    actor_id=pid,
                    action="manual_close_incident",
                    outcome="failed_om_offline",
                    reason=str(exc),
                    asset=asset,
                    target_id=corr_key,
                    before_state={"om_status": before_inc["status"], "ew_status": ew_row["status"]},
                    after_state={"om_status": before_inc["status"], "ew_status": ew_row["status"]},
                )
                return {
                    "status_code": 503,
                    "error": f"Mất kết nối OpenMetadata khi đóng sự cố; giữ nguyên EW chưa đóng (F-27): {exc}",
                }

            # OM đã xác nhận đóng thành công -> nâng trạng thái hàng đợi sang remote_confirmed!
            self.om_con.execute(
                "UPDATE om_close_reconcile_queue SET state = 'remote_confirmed', last_error = '', updated_at = ? WHERE correlation_key = ?",
                (_now_iso(), corr_key),
            )
            self.om_con.commit()

            try:
                if _inject_ew_close_error:
                    raise RuntimeError("Simulated EW Engine close failure after OM close")
                self.engine.close(meta["ew_incident_id"], close_reason, root_cause=verification_note, actor=pid)
                self.engine.con.commit()
            except Exception as exc:
                self.om_con.execute(
                    "UPDATE om_close_reconcile_queue SET state = 'needs_reconcile', last_error = ?, updated_at = ? WHERE correlation_key = ?",
                    (str(exc), _now_iso(), corr_key),
                )
                self.om_con.commit()
                self.authorizer.record_audit(
                    actor_id=pid,
                    action="manual_close_incident",
                    outcome="needs_reconcile",
                    reason=str(exc),
                    asset=asset,
                    target_id=corr_key,
                    before_state={"om_status": before_inc["status"], "ew_status": ew_row["status"]},
                    after_state={"om_status": closed_inc["status"], "ew_status": ew_row["status"]},
                )
                return {
                    "status_code": 500,
                    "error": f"Lỗi khi đồng bộ đóng sang EW Engine (OM đã remote_confirmed, đưa vào đối soát): {exc}",
                    "reconcile_pending": True,
                }

            meta["close_time_ms"] = close_ts_ms
            meta["synced_ew_status"] = ew_engine.CLOSED
            self._save_incident_meta(meta)
            self.om_con.execute(
                "UPDATE om_close_reconcile_queue SET state = 'completed', last_error = '', updated_at = ? WHERE correlation_key = ?",
                (self.clock.now_iso(), corr_key),
            )
            self.om_con.commit()
            self.authorizer.record_audit(
                actor_id=pid,
                action="manual_close_incident",
                outcome="allowed",
                reason="manual_verified_close",
                asset=asset,
                target_id=corr_key,
                before_state={"status": before_inc["status"], "latest_result_status": before_inc["latest_result_status"]},
                after_state={
                    "status": closed_inc["status"],
                    "ew_status": ew_engine.CLOSED,
                    "closed_by": pid,
                    "close_time_ms": close_ts_ms,
                },
            )
            return {
                "status_code": 200,
                "incident": closed_inc,
                "timestamps": {
                    "event_time_ms": meta.get("event_time_ms"),
                    "ingestion_time_ms": meta.get("ingestion_time_ms"),
                    "processing_time_ms": meta.get("processing_time_ms"),
                    "verification_time_ms": meta.get("verification_time_ms"),
                    "close_time_ms": close_ts_ms,
                },
            }

    def reconcile_close_states(self):
        """F-27: Luôn ĐỌC LẠI trạng thái OM trước khi đóng EW; OM offline hoặc OM chưa Resolved thì giữ nguyên EW."""
        with self._lock:
            pending = self.om_con.execute(
                """
                SELECT * FROM om_close_reconcile_queue
                 WHERE state IN ('pending', 'remote_confirmed', 'needs_reconcile')
                """
            ).fetchall()
            reconciled = 0
            deferred_offline = 0
            aborted_remote_open = 0

            for row in pending:
                corr_key = row["correlation_key"]
                meta = self.incident_meta.get(corr_key)
                asset = self.catalog.get_by_id(meta["asset_id"]) if meta else None

                # 1. Bắt buộc đọc lại trạng thái thực tế từ OM trước khi quyết định đóng EW!
                try:
                    om_inc = self.transport.get_incident(corr_key)
                except (ConnectionError, TimeoutError) as exc:
                    self.om_con.execute(
                        "UPDATE om_close_reconcile_queue SET last_error = ?, updated_at = ? WHERE correlation_key = ?",
                        (str(exc), _now_iso(), corr_key),
                    )
                    self.om_con.commit()
                    self.authorizer.record_audit(
                        actor_id="bot-ew-sync",
                        action="reconcile_close_state",
                        outcome="deferred_om_offline",
                        reason=str(exc),
                        asset=asset,
                        target_id=corr_key,
                    )
                    deferred_offline += 1
                    continue

                # 2. Nếu OM chưa ở trạng thái Resolved -> KHÔNG được đóng EW, hủy/đóng bản ghi pending lỗi!
                if not om_inc or om_inc.get("status") != "Resolved":
                    self.om_con.execute(
                        """
                        UPDATE om_close_reconcile_queue
                           SET state = 'aborted_remote_open',
                               last_error = 'OM chưa Resolved khi đọc lại đối soát; giữ nguyên EW đang mở',
                               updated_at = ?
                         WHERE correlation_key = ?
                        """,
                        (_now_iso(), corr_key),
                    )
                    self.om_con.commit()
                    self.authorizer.record_audit(
                        actor_id="bot-ew-sync",
                        action="reconcile_close_state",
                        outcome="remote_not_closed",
                        reason=f"OM status={om_inc.get('status') if om_inc else None}; không đóng EW Engine",
                        asset=asset,
                        target_id=corr_key,
                    )
                    aborted_remote_open += 1
                    continue

                # 3. OM đã xác nhận Resolved -> đóng EW idempotent và chuyển completed
                ew_row = self.engine.con.execute(
                    "SELECT status FROM incident WHERE id = ?",
                    (row["ew_incident_id"],),
                ).fetchone()
                if ew_row and ew_row["status"] != ew_engine.CLOSED:
                    self.engine.close(
                        row["ew_incident_id"],
                        row["close_reason"],
                        root_cause=row["verification_note"],
                        actor=row["actor_id"],
                    )
                    self.engine.con.commit()
                self.om_con.execute(
                    "UPDATE om_close_reconcile_queue SET state = 'completed', last_error = '', updated_at = ? WHERE correlation_key = ?",
                    (_now_iso(), corr_key),
                )
                self.om_con.commit()
                self.authorizer.record_audit(
                    actor_id="bot-ew-sync",
                    action="reconcile_close_state",
                    outcome="reconciled",
                    reason="OM đã Resolved; đã đồng bộ đóng EW Engine thành công",
                    asset=asset,
                    target_id=corr_key,
                    before_state={"ew_status": ew_row["status"] if ew_row else None, "queue_state": row["state"]},
                    after_state={"ew_status": ew_engine.CLOSED, "queue_state": "completed"},
                )
                reconciled += 1

            return {
                "reconciled_count": reconciled,
                "deferred_offline": deferred_offline,
                "aborted_remote_open": aborted_remote_open,
            }

    # --- F-24: Audit & Giám sát tích hợp lọc theo quyền ---

    def _can_view_asset_audit(self, pid, asset_id, asset_fqn):
        asset = None
        if asset_id:
            asset = self.catalog.get_by_id(asset_id)
        if asset is None and asset_fqn:
            asset = self.catalog.get_by_fqn(asset_fqn)
        if asset is None:
            return False
        return bool(self.authorizer.authorize(pid, "view_incident", asset, log_denied=False)["allowed"])

    def get_audit_timeline(self, session_id, limit=50):
        """F-24: Chỉ trả về bản ghi audit thuộc tài sản/domain người dùng có quyền xem (hoặc thao tác của chính họ)."""
        with self._lock:
            pid = self.resolve_session(session_id)
            if not pid:
                return {"status_code": 401, "error": "Chưa xác thực phiên đăng nhập"}

            raw_gov = self.authorizer.list_audit_events(limit=max(200, int(limit) * 3))
            scoped_gov = []
            for ev in raw_gov:
                if ev["actor_id"] == pid or self._can_view_asset_audit(pid, ev.get("asset_id"), ev.get("asset_fqn")):
                    scoped_gov.append(ev)
                    if len(scoped_gov) >= int(limit):
                        break

            # Lọc om_reconcile_log theo các monitor thuộc tài sản trong phạm vi quyền
            allowed_monitors = {
                meta["safe_monitor_id"]
                for meta in self.incident_meta.values()
                if self._can_view_asset_audit(pid, meta["asset_id"], meta["asset_fqn"])
            }
            raw_rec = [
                dict(r)
                for r in self.om_con.execute(
                    "SELECT * FROM om_reconcile_log ORDER BY id DESC LIMIT ?",
                    (max(100, int(limit) * 2),),
                ).fetchall()
            ]
            scoped_rec = [r for r in raw_rec if r["monitor_id"] in allowed_monitors][: int(limit)]
            return {"status_code": 200, "governance_audit": scoped_gov, "reconcile_log": scoped_rec}

    def get_integration_monitoring(self, session_id):
        """Dữ liệu cho khu vực 3 (Giám sát tích hợp): Outbox, Retry, DLQ, sức khỏe connector & audit theo quyền."""
        with self._lock:
            pid = self.resolve_session(session_id)
            if not pid:
                return {"status_code": 401, "error": "Chưa xác thực phiên đăng nhập"}
            allowed_assets = {
                meta["asset_id"]
                for meta in self.incident_meta.values()
                if self._can_view_asset_audit(pid, meta["asset_id"], meta["asset_fqn"])
            }
            outbox_rows = [
                dict(r)
                for r in self.om_con.execute(
                    """
                    SELECT id, monitor_id, asset_id, asset_fqn, root_incident_key, priority, period,
                           event_version, om_status, state, processing_attempts, write_attempts,
                           last_error, updated_at
                      FROM om_outbox
                     ORDER BY id DESC
                     LIMIT 50
                    """
                ).fetchall()
                if r["asset_id"] in allowed_assets
            ]
            dlq_rows = [
                dict(r)
                for r in self.om_con.execute(
                    "SELECT * FROM om_dead_letter_queue ORDER BY id DESC LIMIT 30"
                ).fetchall()
                if any(
                    m["safe_monitor_id"] == r["monitor_id"] and m["asset_id"] in allowed_assets
                    for m in self.incident_meta.values()
                )
            ]
            reconcile_close_rows = [
                dict(r)
                for r in self.om_con.execute("SELECT * FROM om_close_reconcile_queue ORDER BY updated_at DESC").fetchall()
                if r["correlation_key"] in self.incident_meta
                and self.incident_meta[r["correlation_key"]]["asset_id"] in allowed_assets
            ]
            source_states = [
                {
                    "asset_id": r["asset_id"],
                    "metric": r["metric"],
                    "period": r["period"],
                    "scenario": r["scenario"],
                    "label": SOURCE_SCENARIO_LABELS.get(r["scenario"], r["scenario"]),
                    "healthy": r["scenario"] != "source_disconnected",
                    "updated_at": r["updated_at"],
                }
                for r in self.om_con.execute("SELECT * FROM om_sim_source_state ORDER BY period DESC").fetchall()
                if r["asset_id"] in allowed_assets
            ]
            audit_res = self.get_audit_timeline(session_id, limit=40)
            return {
                "status_code": 200,
                "sync_health": {
                    "publisher_enabled": self.worker.publisher_enabled,
                    "fake_om_online": not self.transport.offline,
                    "outbox_total": len(outbox_rows),
                    "dlq_count": len(dlq_rows),
                    "pending_close_reconcile": sum(1 for x in reconcile_close_rows if x["state"] != "completed" and x["state"] != "reconciled"),
                },
                "outbox": outbox_rows,
                "dlq": dlq_rows,
                "close_reconcile": reconcile_close_rows,
                "connectors": source_states,
                "audit": audit_res,
            }
