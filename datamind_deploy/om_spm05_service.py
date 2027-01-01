"""SP-M05 Backend Service: OpenMetadata-First Operator Experience & AI-Assisted Incident Management (Offline).

Tái sử dụng trực tiếp:
- dq_ew.Engine (lõi phát hiện duy nhất — KHÔNG tạo engine thứ hai)
- dq_ew.operator_summary & dq_ew/config/dq_scenario_catalog.json (32 mẫu cảnh báo, 16 DQ dimensions)
- datamind_deploy.enterprise_lineage (5 domain, 50 bảng, 10 pipeline, 10 báo cáo, 5 dashboard)
- datamind_deploy.om_spm05_iam (12 user, 5 team, 6 vai trò, RBAC backend)
- datamind_deploy.delivery_reliability (NotificationDeliveryOutbox + FakeDeliveryTransport)
- datamind_deploy.om_ai_advisor (guardrails chỉ đọc, chặn PII/raw row/SQL ghi)

Bảo đảm:
- Lưu bền vững SQLite trên đĩa (persistent qua restart) + hỗ trợ reset có xác nhận.
- Khóa luồng threading.RLock() cho mọi truy cập SQLite (AGENTS.md R-18, R-19).
- Phân biệt nguồn gốc sự kiện: ENGINE_GENERATED | WORKFLOW_FIXTURE | SIMULATED_EXTERNAL_EVENT | MOCK_DELIVERY | LOCAL_AI_FALLBACK.
- Khóa xung đột phiên bản (HTTP 409 Conflict) & khóa idempotency chống double-click.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import os
import pathlib
import random
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import uuid

ROOT = pathlib.Path(__file__).resolve().parent.parent
for p in (str(ROOT / "dq_ew"), str(ROOT / "datamind_deploy"), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from engine import Engine
import operator_summary as op_sum
import enterprise_lineage as el
import delivery_reliability as dr
import om_ai_advisor as ai_adv
import om_spm05_iam as iam
import om_rest_iam_catalog as rest_iam_mod
import openmetadata_adapter as om_adapter
import sp06_ai_gateway as gw_mod
import sp06_data_collector as col_mod
import sp07_config_and_scheduler as sp07_mod
import sp08_runtime_core as sp08_core
import sp11_om_preflight as om_preflight
import sp19_om_pilot as pilot
import sp12_dq_collectors as sp12_col
from sp12_migration_runner import PG_MIGRATION_ADVISORY_LOCK_KEY
import sp12a_personal_ai_service as sp12a_ai
import sp17_om_source_import as sp17_mod
import sp22_ai_writes as sp22_ai
import sp22_connections as sp22_conn
import sp18_ai_plans_and_executor as sp18_mod
import sp21_om_governance as sp21_mod
import sp25_repair_jobs as sp25_repair
import sp26_om_tests as sp26
import sp28_om_alerts as sp28
from sp10_recovery_verifier import RecoveryState, verify_incident_recovery

logger = logging.getLogger("om_spm05_service")

_SQLITE_BACKED_ASSETS = frozenset({
    "dwh.banking.raw_banking_t01",
    "dwh.banking.raw_banking_t02",
    "dwh.customer.raw_customer_t01",
    "dwh.ecommerce.raw_ecommerce_t01",
    "mart.finance.rpt_finance_m1",
})

TZ_VN = timezone(timedelta(hours=7))


def _resolve_system_info(production_mode: bool) -> dict:
    """Thông tin phiên bản, nhánh Git, commit SHA và chế độ DEMO/DEV/PROD."""
    def _git_out(args: list[str]) -> str:
        try:
            proc = subprocess.run(
                ["git", "-C", str(ROOT), *args],
                capture_output=True, text=True, timeout=3, check=False,
            )
            return proc.stdout.strip() if proc.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            return ""  # ảnh container không có git: dùng EW_GIT_SHA ghi lúc build

    branch = (os.environ.get("EW_GIT_BRANCH") or "").strip() or _git_out(["rev-parse", "--abbrev-ref", "HEAD"]) or "unknown"
    sha = (os.environ.get("EW_GIT_SHA") or "").strip() or _git_out(["rev-parse", "HEAD"]) or "unknown"
    env_flag = (os.environ.get("EW_ENV") or "").strip().lower()
    if production_mode and env_flag in ("prod", "production"):
        runtime_mode = "PROD"
    elif production_mode:
        runtime_mode = "DEV"
    else:
        runtime_mode = "DEMO"
    return {
        "app_version": "SP-18.3",
        "governance_edition": "SP-21",
        "ui_edition": "OpenMetadata-First Operator Workspace (Official)",
        "git_branch": branch,
        "git_sha": sha,
        "git_short_sha": sha[:8] if sha != "unknown" else "unknown",
        "runtime_mode": runtime_mode,
        "legacy_live_lab_status": "DEPRECATED_UI_RESEARCH_ONLY",
    }

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS spm05_meta (
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sp11_setup_wizard_state (
    wizard_id TEXT PRIMARY KEY,
    current_step INTEGER NOT NULL DEFAULT 1,
    steps_json TEXT NOT NULL DEFAULT '{}',
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS spm05_incident (
    incident_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description_vi TEXT NOT NULL,
    asset_fqn TEXT NOT NULL,
    asset_name TEXT NOT NULL,
    domain TEXT NOT NULL,
    dq_code TEXT NOT NULL,
    dq_dimension TEXT NOT NULL,
    monitor_id TEXT NOT NULL,
    metric TEXT NOT NULL,
    priority TEXT NOT NULL,
    severity TEXT NOT NULL,
    tier INTEGER NOT NULL,
    incident_status TEXT NOT NULL,
    assignment_status TEXT NOT NULL,
    approval_status TEXT NOT NULL,
    notification_status TEXT NOT NULL,
    recovery_status TEXT NOT NULL,
    om_sync_status TEXT NOT NULL,
    is_root INTEGER NOT NULL DEFAULT 1,
    parent_incident_id TEXT,
    owner_id TEXT,
    team_id TEXT,
    assignee_id TEXT,
    assignee_type TEXT,
    observed_value REAL,
    expected_range_json TEXT,
    deviation_pct REAL,
    threshold_text TEXT,
    denominator INTEGER,
    detection_method TEXT NOT NULL,
    detection_type TEXT NOT NULL,
    confidence TEXT NOT NULL,
    provenance TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    sla_deadline_at TEXT NOT NULL,
    sla_minutes_left INTEGER NOT NULL,
    overdue INTEGER NOT NULL DEFAULT 0,
    source_scenario TEXT NOT NULL DEFAULT 'still_failing',
    original_evidence_json TEXT NOT NULL,
    remeasure_evidence_json TEXT,
    downstream_json TEXT NOT NULL,
    verified_downstreams_json TEXT NOT NULL DEFAULT '[]',
    root_causes_json TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    close_reason TEXT,
    close_note TEXT,
    closed_at TEXT,
    last_delivery_id TEXT,
    escalation_history_json TEXT NOT NULL DEFAULT '[]',
    occurrences_json TEXT NOT NULL DEFAULT '[]',
    asset_id TEXT,
    owner_team_id TEXT,
    oncall_team_id TEXT
);

CREATE TABLE IF NOT EXISTS spm05_plan (
    plan_id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    asset_fqn TEXT NOT NULL,
    domain TEXT NOT NULL,
    risk_level TEXT NOT NULL,
    steps_json TEXT NOT NULL,
    evidence_refs_json TEXT NOT NULL,
    success_criteria TEXT NOT NULL,
    rollback_plan TEXT NOT NULL,
    proposer_id TEXT NOT NULL,
    approver_id TEXT,
    state TEXT NOT NULL,
    decision_reason TEXT,
    simulation_result_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    asset_id TEXT
);

CREATE TABLE IF NOT EXISTS spm05_ai_session (
    session_key TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    prompt_text TEXT NOT NULL,
    mode TEXT NOT NULL,
    response_json TEXT NOT NULL,
    feedback_rating TEXT,
    feedback_note TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS spm05_monitor (
    monitor_id TEXT PRIMARY KEY,
    alert_code TEXT NOT NULL,
    dq_code TEXT NOT NULL,
    name_vi TEXT NOT NULL,
    asset_fqn TEXT NOT NULL,
    column_name TEXT,
    domain TEXT NOT NULL,
    detector TEXT NOT NULL,
    mode TEXT NOT NULL,
    tier INTEGER NOT NULL,
    owner_id TEXT,
    team_id TEXT,
    config_json TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    history_json TEXT NOT NULL DEFAULT '[]',
    created_by TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    asset_id TEXT
);

CREATE TABLE IF NOT EXISTS spm05_governance_item (
    item_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    domain TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    owner_source TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS spm05_audit (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    domain TEXT NOT NULL,
    before_state TEXT,
    after_state TEXT,
    detail TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS spm05_idempotency (
    idem_key TEXT PRIMARY KEY,
    response_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def _now_dt():
    return datetime.now(TZ_VN)


def _now_iso():
    return _now_dt().isoformat(timespec="seconds")


def _build_demo_scenarios_through_real_engine(collector=None):
    """Chạy dq_ew.Engine thật & Collector chỉ đọc cho các kịch bản để sinh bằng chứng ENGINE_GENERATED (F-71, F-72)."""
    eng = Engine()
    for flag in eng.d.get("spm04", {}):
        eng.d["spm04"][flag] = True
    eng.d["spm02"]["holiday_calendar_safety"] = True
    eng.d["spm02"]["hybrid_eta_stall"] = True
    eng.d["spm02"]["schema_contract_classification"] = True
    eng.d["spm02_1"]["eta_classification_fix"] = True
    eng.d["spm02_1"]["engine_parity_contract"] = True

    def _run_eval(method, table, metric, payload, *, history=None, params=None):
        eng.tables[table] = {"table_name": table, "tier": 1, "owner": "usr_de_bank", "upstream": ""}
        mid = f"DEMO.{method}.{metric}"
        mon = {"monitor_id": mid, "met_id": method, "alert_codes": method, "table_name": table,
               "column_name": "", "metric": metric, "segment_key": "", "method": method,
               "seasonality": "none", "severity": "Cao", "tiers": "1|2", "consecutive_n": "1",
               "params": params or {}}
        eng.monitors.append(mon)
        eng.by_key[(table, "", metric)].append(mon)
        eng.set_state(mid, mode="ACTIVE")
        if history:
            for i, hv in enumerate(history):
                d = f"2026-12-{i+1:02d}"
                eng.ingest({"table_name": table, "metric": metric, "observed_for": d,
                            "collected_at": f"{d}T06:00:00", "value": float(hv), "payload": {"rows_inserted": hv}})
            eng.finalize()
        pid = eng.ingest({"table_name": table, "metric": metric, "observed_for": "2026-12-20",
                          "collected_at": "2026-12-20T06:00:00", "value": 0.0,
                          "denominator": payload.get("denominator") if isinstance(payload, dict) else None,
                          "payload": payload})
        eng.finalize()
        pt = dict(eng.con.execute("SELECT rowid, * FROM metric_point WHERE rowid=?", (pid,)).fetchone())
        return eng.evaluate(pt)[0]

    # F-71: Đánh giá batch 126 triệu dòng bằng ETA thật từ checkpoint + throughput qua Collector chỉ đọc
    if collector is not None:
        batch_126m = collector.collect_and_evaluate_batch_126m_eta("dwh.banking.raw_banking_t01", observed_for="2026-12-20", deadline_hm="05:00")
        lao_cai = collector.collect_and_evaluate_asset("dwh.customer.raw_customer_t01", metric="segment_row_count")
        null_73 = collector.collect_and_evaluate_asset("dwh.banking.raw_banking_t02", metric="null_rate")
        dup_retry = collector.collect_and_evaluate_asset("dwh.ecommerce.raw_ecommerce_t01", metric="duplicate_count")
        recon_rev = collector.collect_and_evaluate_asset("mart.finance.rpt_finance_m1", metric="recon_diff")
    else:
        batch_126m = _run_eval("DQ_PIPELINE", "dwh.banking.raw_banking_t01", "batch_126m_eta",
                               {"job_status": "RUNNING", "job_runtime_min": 215, "retry_count": 2})
        lao_cai = _run_eval("DQ_COVERAGE", "dwh.customer.raw_customer_t01", "segment_tinh",
                            {"expected_segments": ["HN", "HCM", "LAO_CAI", "DA_NANG"],
                             "segment_counts": {"HN": 48000, "HCM": 62000, "LAO_CAI": 0, "DA_NANG": 19000}})
        null_73 = _run_eval("DQ_COMPLETENESS", "dwh.banking.raw_banking_t02", "null_rate_cccd",
                            {"null_rate": 0.073, "denominator": 24500})
        dup_retry = _run_eval("DQ_UNIQUENESS", "dwh.ecommerce.raw_ecommerce_t01", "dup_tx_retry",
                              {"retry_dup_count": 148, "total_rows": 85000, "key_type": "retry_duplicate"})
        recon_rev = _run_eval("DQ_RECONCILIATION", "mart.finance.rpt_finance_m1", "recon_revenue",
                              {"recon_type": "mart_to_report", "source_count": 42000, "target_count": 42000,
                               "source_amount": "185400000000.00", "target_amount": "183150000000.00"})

    # Chạy 10 kịch bản cốt lõi qua Engine thật (ENGINE_GENERATED)
    engine_results = {
        "batch_126m": batch_126m,
        "lao_cai": lao_cai,
        "null_73": null_73,
        "dup_retry": dup_retry,
        "recon_rev": recon_rev,
        "schema_break": _run_eval("DQ_SCHEMA", "dwh.banking.stg_banking_t04", "schema_compat",
                                  {"prev_schema": {"columns": {"tx_id": {"type": "BIGINT", "nullable": False}, "amount": {"type": "DECIMAL", "precision": 18, "scale": 2}}, "primary_key": ["tx_id"]},
                                   "curr_schema": {"columns": {"tx_id": {"type": "BIGINT", "nullable": False}, "amount": {"type": "DECIMAL", "precision": 12, "scale": 2}}, "primary_key": ["tx_id"]}}),
        "pipe_hung": _run_eval("DQ_PIPELINE", "dwh.telecom.raw_telecom_t01", "pipe_cdr_hung",
                               {"job_status": "HUNG", "job_runtime_min": 260}),
        "fail_rise": _run_eval("DQ_CROSS_METRIC", "dwh.ecommerce.stg_ecommerce_t04", "payment_fail_cusum",
                               {"failure_rate_series": [0.010, 0.011, 0.010, 0.012, 0.011, 0.021, 0.026, 0.032, 0.039, 0.046], "denominator": 18000}),
        "channel_lost": _run_eval("DQ_COVERAGE", "dwh.ecommerce.raw_ecommerce_t02", "sales_channel_cov",
                                  {"expected_segments": ["WEB", "MOBILE_APP", "POS"], "segment_counts": {"WEB": 34000, "POS": 12500}}),
        "contract_missing": _run_eval("DQ_CONTRACT", "dwh.finance.raw_finance_t01", "contract_evidence",
                                      {"missing_observation": True}),
    }
    eng.con.close()
    return engine_results


LINEAGE_REFRESH_S = 900  # DEC-79, chờ xác nhận Q-81


class SPM05OperatorService:
    """Dịch vụ nền tảng SP-M05 hợp nhất (SQLite bền vững, RBAC chặt, AI chỉ đọc, Outbox thật)."""


    def __init__(
        self,
        db_path=":memory:",
        *,
        production_mode=False,
        source_db_path=None,
        om_base_url=None,
        om_version="1.5.0",
        ew_base_url="http://127.0.0.1:8766",
        ai_gateway=None,
        rest_iam_catalog=None,
        clock=None,
        storage_backend=None,
        pg_dsn=None,
        allow_local_sqlite_in_prod=False,
        worker_id="sp08-web-worker",
    ):
        self.db_path = str(db_path)
        self.production_mode = bool(production_mode)
        self.system_info = _resolve_system_info(self.production_mode)
        # Only startup configuration can authorize a network destination.
        self.om_trusted_root = om_base_url or os.environ.get("OM_BASE_URL", "")
        self.om_base_url = om_base_url
        self.om_version = str(om_version or "1.5.0")
        self.ew_base_url = str(ew_base_url or "http://127.0.0.1:8765")
        self.clock = clock or sp08_core.InjectableClock()
        self.worker_id = str(worker_id or "sp08-web-worker")
        self._lock = threading.RLock()
        self.om_tests = sp26.OmTests(self)
        self.om_alerts = sp28.OmAlerts(self)
        self._om_sync_lock = threading.RLock()  # một lần đọc OpenMetadata tại một thời điểm; luôn lấy TRƯỚC _lock
        self._om_refresh_stop = threading.Event()
        self._om_refresh_thread = None
        self._source_tmpdir = None

        # F-78: Tầng lưu trữ OperationalStore — cấm âm thầm fallback SQLite khi production_mode=True
        self.store = sp08_core.create_operational_store(
            db_path=self.db_path,
            production_mode=self.production_mode,
            pg_dsn=pg_dsn,
            storage_backend=storage_backend,
            allow_local_sqlite_in_prod=allow_local_sqlite_in_prod,
            allow_in_memory_prod_test=(rest_iam_catalog is not None),
        )

        # F-77: Tách tuyệt đối DemoSourceProvider và ProductionSourceProvider!
        # Chế độ production_mode=True TUYỆT ĐỐI KHÔNG khởi tạo SyntheticSourceDB!
        if self.production_mode:
            self.source_db = None
            self.collector = None
        else:
            if source_db_path is not None:
                src_path = pathlib.Path(source_db_path)
            elif self.db_path == ":memory:":
                self._source_tmpdir = tempfile.TemporaryDirectory(prefix="sp06_source_")
                src_path = pathlib.Path(self._source_tmpdir.name) / "sp06_source.db"
            else:
                src_path = pathlib.Path(self.db_path).with_name("sp06_source.db")
            self.source_db = col_mod.SyntheticSourceDB(src_path)
            self.collector = col_mod.ReadOnlyMetricCollector(self.source_db)
        self.ai_gateway = ai_gateway or gw_mod.InternalAIGatewayAdapter(production_mode=self.production_mode)

        self.iam = rest_iam_catalog if rest_iam_catalog is not None else iam.SPM05IamDirectory(production_mode=production_mode)
        self.catalog_doc = op_sum.load_scenario_catalog()
        if self.production_mode:
            # SP-06/SP-08: Ngoài chế độ demo không nạp fixture offline!
            self.fixture = {"assets": {}, "users": {}, "teams": {}, "pipelines": [], "dashboards": [], "edges": []}
            if rest_iam_catalog is not None:
                self.fixture["assets"] = dict(rest_iam_catalog.tables_by_fqn)
                self.fixture["users"] = dict(rest_iam_catalog.users_by_id)
                self.fixture["teams"] = dict(rest_iam_catalog.teams_by_id)
        else:
            self.fixture = el.build_enterprise_fixture(num_tables=50)
            # Ánh xạ owner sang 12 user của SP-M05 IAM để đồng bộ quyền
            self._align_fixture_owners()
        self.fixture["assets_by_id"] = {
            str(a["asset_id"]): a
            for a in self.fixture.get("assets", {}).values()
            if a.get("asset_id")
        }
        self.lineage = el.EnterpriseLineageAnalyzer(self.fixture)
        self.con = self.store.connect()
        if self.store.backend_type == "postgresql":
            # scheduler và outbox khởi động cùng lúc sẽ khóa chéo nhau khi nâng cấp schema, nên khởi tạo lần lượt.
            # Khóa theo phiên kết nối: khởi tạo lỗi thì tiến trình thoát và PostgreSQL tự nhả.
            self.con.execute(f"SELECT pg_advisory_lock({PG_MIGRATION_ADVISORY_LOCK_KEY})")
        self.store.execute_ddl(SCHEMA_SQL)
        # SP-11 (F-89/F-90): Migration idempotent thêm cột last_delivery_id, escalation_history_json, occurrences_json cho DB cũ
        if self.store.backend_type != "postgresql":
            inc_cols = {r[1] for r in self.con.execute("PRAGMA table_info(spm05_incident)").fetchall()}
            if "last_delivery_id" not in inc_cols:
                self.con.execute("ALTER TABLE spm05_incident ADD COLUMN last_delivery_id TEXT")
            if "escalation_history_json" not in inc_cols:
                self.con.execute("ALTER TABLE spm05_incident ADD COLUMN escalation_history_json TEXT NOT NULL DEFAULT '[]'")
            if "occurrences_json" not in inc_cols:
                self.con.execute("ALTER TABLE spm05_incident ADD COLUMN occurrences_json TEXT NOT NULL DEFAULT '[]'")
            self.con.commit()
        # F-81: Trên PostgreSQL, Outbox dùng chung PostgresOperationalStore (tuyệt đối không mở SQLite!)
        if self.store.backend_type == "postgresql":
            self.outbox = dr.NotificationDeliveryOutbox(store=self.store)
        else:
            outbox_path = ":memory:" if self.db_path == ":memory:" else str(pathlib.Path(self.db_path).with_name("spm05_outbox.db"))
            self.outbox = dr.NotificationDeliveryOutbox(outbox_path)
        # F-79: Production KHÔNG khởi tạo FakeDeliveryTransport; dùng ProductionNotificationTransport!
        if self.production_mode:
            self.transport = sp08_core.ProductionNotificationTransport(
                dry_run=True,
                webhook_url=os.environ.get("DQ_WEBHOOK_URL") or None,
                smtp_host=os.environ.get("DQ_SMTP_HOST") or None,
                kafka_brokers=os.environ.get("DQ_KAFKA_BROKERS") or None,
                kafka_topic=os.environ.get("DQ_KAFKA_TOPIC", "dq.alerts.out"),
            )
        else:
            self.transport = dr.FakeDeliveryTransport()
        self._explicit_ai_gateway = ai_gateway is not None
        self.config_store = sp07_mod.SP07ConfigCenterStore(
            self.con,
            self._lock,
            om_base_url=str(self.om_base_url or ""),
            om_version=self.om_version,
            gateway_url=self.ai_gateway.gateway_url,
            default_source_db_path=str(self.source_db.db_path) if self.source_db is not None else "",
            store=self.store,
        )
        self._apply_live_config_to_runtime()
        self.sp21 = sp21_mod.SP21GovernanceRuntime(self)
        if not self.production_mode:
            self._ensure_seeded()
            self._backfill_sp21_asset_ids()
            if isinstance(self.iam, iam.SPM05IamDirectory):
                for row in self.con.execute("SELECT k,v FROM spm05_meta WHERE k LIKE 'limits:%'"):
                    self.iam.limits[row["k"][7:]] = json.loads(row["v"])
        self.scheduler = sp07_mod.SP07MonitoringScheduler(self, worker_id=self.worker_id)
        self.sla_engine = sp08_core.SLAEscalationEngine(self, self.clock)
        ai_state_dir = pathlib.Path(self.db_path).parent if (self.db_path and self.db_path != ":memory:") else None
        self.personal_ai = sp12a_ai.PersonalAIService(
            self, state_dir=ai_state_dir, production_mode=self.production_mode,
            allow_ephemeral_key_in_prod=(allow_local_sqlite_in_prod or self.store.backend_type == "sqlite"),
        )
        self.config_store.vault = self.personal_ai.vault  # DEC-63: một khóa chủ cho khóa AI và mật khẩu CSDL
        self.sp17_sources = sp17_mod.SP17OpenMetadataSourceManager(self)
        self.sp18_plans = sp18_mod.SP18PlanAndExecutorService(self)
        self.repair_jobs = sp25_repair.RepairJobs(self)
        self.ai_writes = sp22_ai.AIWriteRequests(self)
        if self.store.backend_type == "postgresql":
            self.con.execute(f"SELECT pg_advisory_unlock({PG_MIGRATION_ADVISORY_LOCK_KEY})")
            self.con.commit()
        self._login_failures: dict[str, list[float]] = {}

    def om_link_base(self) -> str:
        """Địa chỉ OpenMetadata mà trình duyệt mở được. Tên máy nội bộ (Docker) không mở được nên không tạo liên kết."""
        public = self.config_store.get_section("openmetadata_connection")["value"].get("public_url")
        base = gw_mod.om_ui_base(public or self.om_base_url or "")
        host = urllib.parse.urlsplit(base).hostname or ""
        return base if public or "." in host or host == "localhost" else ""

    def _apply_live_config_to_runtime(self):
        """Đồng bộ cấu hình sống từ Configuration Center vào AI Gateway, OM URL và IAM role map."""
        om_cfg = self.config_store.get_section("openmetadata_connection")["value"]
        if om_cfg.get("base_url") and not self.om_base_url:
            self.om_base_url = om_cfg["base_url"]
        if om_cfg.get("om_version"):
            self.om_version = om_cfg["om_version"]
        if not self._explicit_ai_gateway:
            ai_cfg = self.config_store.get_section("ai_gateway")["value"]
            self.ai_gateway = gw_mod.InternalAIGatewayAdapter(
                gateway_url=ai_cfg.get("gateway_url", ""),
                token_env=ai_cfg.get("token_env", "DQ_AI_GATEWAY_TOKEN"),
                allowed_hosts=ai_cfg.get("allowed_hosts", ""),
                timeout_s=float(ai_cfg.get("timeout_s", 5.0)),
                production_mode=self.production_mode,
            )
        if hasattr(self.iam, "role_map"):
            rmap = self.config_store.get_section("iam_mapping")["value"].get("role_map") or {}
            if rmap:
                self.iam.role_map.update(rmap)

    def _revoked(self):
        return getattr(self.iam, "revoked_user_ids", ())

    def _team_for_asset(self, owners, domain):
        """ISSUE-31: nhóm phụ trách phải có thật: nhóm là owner, rồi nhóm duy nhất được giao miền đó."""
        teams = self.iam.teams_by_id
        _people, groups, _gone = el.split_owners(owners, self.iam.users_by_id, teams)
        if groups:
            return groups[0]
        if f"team_{domain}" in teams:
            return f"team_{domain}"
        of_domain = [tid for tid, t in teams.items() if domain and domain in (t.get("domains") or [])]
        return of_domain[0] if len(of_domain) == 1 else None

    def _refresh_fixture_from_rest_catalog(self):
        """Agent 1: Làm mới danh mục tài sản, pipeline, dashboard và lineage từ OpenMetadata REST Catalog."""
        local = self.sp17_sources.local_assets() if hasattr(self, "sp17_sources") else {}  # DEC-84: bảng khai báo tại đây
        if not isinstance(self.iam, rest_iam_mod.OpenMetadataRestIamCatalog):
            self.fixture["assets"].update(local)
            return
        assets, legacy = dict(local), {}
        for fqn, t in self.iam.tables_by_fqn.items():
            raw_id = str(t.get("asset_id") or "")
            # cùng khóa với danh mục SP-21, nếu không một bảng thành hai và giám sát không khớp với bảng
            aid = sp21_mod.canonical_asset_id(self._om_instance(), "table", raw_id) if raw_id and raw_id != fqn else fqn
            legacy[raw_id] = (aid, t.get("domain", ""))
            owner_names = list(t.get("active_owners") or [o.get("name", "") for o in (t.get("owners") or []) if isinstance(o, dict)])
            assets[fqn] = {
                "asset_id": aid,
                "fqn": fqn,
                "name": t.get("name", fqn.split(".")[-1]),
                "type": "table",
                "domain": t.get("domain", ""),
                "tier": t.get("tier", 3),
                "tier_known": t.get("tier_known", True),
                "description": t.get("description", ""),
                "tags": t.get("tags", []),
                "column_details": t.get("column_details", []),
                "owners": owner_names,
                "owner_status": t.get("owner_status", "ACTIVE_OWNER"),
                "team_id": self._team_for_asset(owner_names, t.get("domain")),
                "columns": t.get("columns", []),
                "source": "OPENMETADATA_REST",
            }
        edges = []
        for fqn, lin in self.iam.lineage_by_fqn.items():
            for e in lin.get("edges") or []:
                if e.get("from") and e.get("to"):
                    edges.append((e["from"], e["to"], e.get("pipeline") or "om_lineage"))
        self.fixture = {
            "assets": assets,
            "assets_by_id": {str(a["asset_id"]): a for a in assets.values() if a.get("asset_id")},
            "users": {
                uid: {"user_id": uid, "display_name": u.get("display_name", uid), "team_id": (u["teams"][0] if u.get("teams") else None), "active": u.get("active", True)}
                for uid, u in self.iam.users_by_id.items()
            },
            "teams": dict(self.iam.teams_by_id),
            "pipelines": list(self.iam.pipelines_by_fqn.values()),
            "dashboards": list(self.iam.dashboards_by_fqn.values()),
            "edges": edges,
        }
        self.lineage = el.EnterpriseLineageAnalyzer(self.fixture)
        if self.iam.om_version and self.iam.om_version != "unknown":
            self.om_version = self.iam.om_version
        self._upgrade_legacy_asset_ids(legacy)

    def _upgrade_legacy_asset_ids(self, legacy):
        """Bản trước lưu id trần của OpenMetadata và bỏ trống miền: chuyển sang khóa chuẩn để không mất giám sát, sự cố, luật quyền cũ."""
        targets = [(t, "asset_id", "") for t in ("spm05_monitor", "spm05_incident", "spm05_plan")]
        targets.append(("sp21_om_policy_rule", "resource_scope_id", " AND resource_scope_type='asset_id'"))
        changed = rules = 0
        try:
            for tbl, col, cond in targets:
                rows = self.con.execute(f"SELECT DISTINCT {col} AS k FROM {tbl} WHERE {col} IS NOT NULL AND {col} NOT LIKE '%:%'{cond} ORDER BY {col}").fetchall()
                for r in rows:
                    aid, dom = legacy.get(str(r["k"]), (None, ""))
                    if not aid or aid == r["k"]:
                        continue
                    if cond:
                        self.con.execute(f"UPDATE {tbl} SET {col}=?, om_instance=COALESCE(NULLIF(om_instance,''),?) WHERE {col}=?{cond}", (aid, self._om_instance(), r["k"]))
                        rules += 1
                    else:
                        self.con.execute(f"UPDATE {tbl} SET {col}=?, domain=CASE WHEN domain IN ('','unassigned') AND ?<>'' THEN ? ELSE domain END WHERE {col}=?", (aid, dom, dom, r["k"]))
                    changed += 1
            if changed:
                self._audit("system", "Administrator", "asset_id_upgraded", "asset_catalog", "openmetadata", "all", "RAW_ID", "CANONICAL_3PART", f"Chuyển {changed} khóa bảng cũ sang khóa chuẩn")
            self.con.commit()
        except Exception:
            self.con.rollback()
            raise
        if rules:
            self.sp21.bump_policy_version("asset_id_upgraded")

    def _align_fixture_owners(self):
        dom_owner = {
            "banking": ["usr_own_bank", "usr_de_bank"],
            "ecommerce": ["usr_own_ecom", "usr_de_ecom"],
            "customer": ["usr_own_ecom", "usr_st_cust"],
            "telecom": ["usr_de_tel"],
            "finance": ["usr_own_bank", "usr_st_fin"],
        }
        # Đồng bộ user list trong fixture cho EnterpriseLineageAnalyzer
        self.fixture["users"] = {
            uid: {"user_id": uid, "display_name": u["display_name"], "team_id": (u["teams"][0] if u["teams"] else None), "active": u["active"]}
            for uid, u in self.iam.users_by_id.items()
        }
        self.fixture["teams"] = {tid: dict(t) for tid, t in self.iam.teams_by_id.items()}
        for fqn, a in self.fixture["assets"].items():
            if fqn == "dwh.telecom.aux_telecom_t10":
                a["owners"] = []
                a["team_id"] = None
            elif fqn == "dwh.finance.raw_finance_t02":
                a["owners"] = ["usr_inactive_fin"]
                a["team_id"] = "team_finance"
            elif fqn == "dwh.banking.dwh_banking_t07":
                a["owners"] = ["usr_own_bank", "usr_de_bank", "usr_st_fin"]
                a["team_id"] = "team_banking"
            else:
                a["owners"] = list(dom_owner.get(a["domain"], ["usr_ops_core"]))
                a["team_id"] = f"team_{a['domain']}"

    def close(self):
        self._om_refresh_stop.set()
        if self._om_refresh_thread is not None:
            self._om_refresh_thread.join(timeout=2.0)  # ngoài khóa: luồng này cần khóa để kết thúc lần ghi
        with self._lock:
            if hasattr(self, "scheduler") and self.scheduler is not None:
                try:
                    self.scheduler.stop_background()
                except Exception:
                    pass
            try:
                self.outbox.close()
            except Exception:
                pass
            try:
                self.con.close()
            except Exception:
                pass
            if self._source_tmpdir is not None:
                try:
                    self._source_tmpdir.cleanup()
                except Exception:
                    pass
                self._source_tmpdir = None

    def check_health(self):
        """SP-06/SP-07/SP-08: Kiểm tra sức khỏe thực tế của Store, CSDL nguồn chỉ đọc, Outbox, OM và Scheduler."""
        with self._lock:
            store_h = self.store.check_health()
            db_ok = bool(store_h.get("ok"))
            outbox_ok = bool(self.outbox.con.execute("SELECT 1").fetchone())
            src_ok = True if self.production_mode else bool(self.source_db is not None and self.source_db.db_path.exists())
            om_rest_active = isinstance(self.iam, rest_iam_mod.OpenMetadataRestIamCatalog)
            return {
                "status": "ok" if (db_ok and outbox_ok and src_ok) else "degraded",
                "mode": "production_om" if self.production_mode else "local_demo_verified",
                "offline_only": not self.production_mode,
                "system_info": self.system_info,
                "detector_version": col_mod.DETECTOR_VERSION,
                "components": {
                    "workspace_db": "ok" if db_ok else "error",
                    "storage_backend": self.store.backend_type,
                    "storage_production_safe": self.store.is_production_safe,
                    "source_db_readonly": ("production_registry_only" if self.production_mode else ("ok" if src_ok else "missing")),
                    "synthetic_source_active": self.source_db is not None,
                    "outbox_db": "ok" if outbox_ok else "error",
                    "fake_delivery_transport": isinstance(self.transport, dr.FakeDeliveryTransport),
                    "ai_gateway_configured": self.ai_gateway.is_configured(),
                    "om_rest_catalog_connected": om_rest_active,
                    "om_last_synced_at": getattr(self.iam, "last_synced_at", None),
                    "scheduler_busy": bool(hasattr(self, "scheduler") and self.scheduler._cycle_lock.locked()),
                    "db_connections_count": len(self.config_store.list_connections()),
                },
            }

    def check_readiness(self):
        """SP-07/SP-08 (Agent 7): Readiness probe phản ánh trung thực mọi dependency bắt buộc (/readyz)."""
        h = self.check_health()
        ready = h["status"] == "ok"
        reasons = []
        if not ready:
            reasons.append("Một thành phần lưu trữ cốt lõi chưa sẵn sàng")
        if self.production_mode:
            if not isinstance(self.iam, rest_iam_mod.OpenMetadataRestIamCatalog):
                ready = False
                reasons.append("Chế độ production thiếu kết nối OpenMetadataRestIamCatalog")
            elif self.iam.last_synced_at is None:
                ready = False
                reasons.append("OpenMetadata REST Catalog chưa hoàn tất lần đồng bộ đầu tiên")
            if self.source_db is not None:
                ready = False
                reasons.append("Phát hiện SyntheticSourceDB đang bật trong production (vi phạm F-77)")
            if isinstance(self.transport, dr.FakeDeliveryTransport):
                ready = False
                reasons.append("Phát hiện FakeDeliveryTransport trong production (vi phạm F-79)")
        return {
            "ready": ready,
            "status": "ready" if ready else "not_ready",
            "reasons": reasons,
            "health": h,
        }

    def get_metrics(self):
        """SP-07 (Agent 7): Thu thập chỉ số vận hành thực tế cho /metrics (JSON & Prometheus)."""
        with self._lock:
            inc_total = int(self.con.execute("SELECT COUNT(*) FROM spm05_incident").fetchone()[0])
            inc_open = int(self.con.execute("SELECT COUNT(*) FROM spm05_incident WHERE incident_status != 'RESOLVED'").fetchone()[0])
            inc_p1_open = int(self.con.execute("SELECT COUNT(*) FROM spm05_incident WHERE incident_status != 'RESOLVED' AND priority='P1'").fetchone()[0])
            mon_total = int(self.con.execute("SELECT COUNT(*) FROM spm05_monitor").fetchone()[0])
            mon_active = int(self.con.execute("SELECT COUNT(*) FROM spm05_monitor WHERE mode='ACTIVE'").fetchone()[0])
            mon_shadow = int(self.con.execute("SELECT COUNT(*) FROM spm05_monitor WHERE mode='SHADOW'").fetchone()[0])
            runs_total = int(self.con.execute("SELECT COUNT(*) FROM sp07_scheduler_run").fetchone()[0])
            db_conns = len(self.config_store.list_connections())
            outbox_m = self.outbox.summary_milestones()
            return {
                "incidents_total": inc_total,
                "incidents_open": inc_open,
                "incidents_p1_open": inc_p1_open,
                "monitors_total": mon_total,
                "monitors_active": mon_active,
                "monitors_shadow": mon_shadow,
                "scheduler_runs_total": runs_total,
                "db_connections_total": db_conns,
                "outbox_total": int(outbox_m.get("total", 0)),
                "outbox_delivered": int(outbox_m.get("delivered", 0)),
                "outbox_dead_letter": int(outbox_m.get("dead_letter", 0)),
                "om_sync_count": int(getattr(self.iam, "sync_count", 0)),
            }

    def get_provenance_summary(self, user=None):
        """F-74: Sinh thống kê nguồn sự cố hoàn toàn động từ bảng spm05_incident (đồng bộ API, UI và báo cáo)."""
        with self._lock:
            # ISSUE-33: cùng bộ lọc quyền theo bảng với danh sách sự cố, nếu không tổng sẽ lộ số sự cố bị chặn
            rows = self._scoped_incidents(user) if user is not None else self.con.execute("SELECT provenance, incident_status FROM spm05_incident").fetchall()
            counts = {}
            open_counts = {}
            resolved_counts = {}
            total = 0
            open_total = 0
            for r in rows:
                p = str(r["provenance"])
                counts[p] = counts.get(p, 0) + 1
                total += 1
                if r["incident_status"] == "RESOLVED":
                    resolved_counts[p] = resolved_counts.get(p, 0) + 1
                else:
                    open_counts[p] = open_counts.get(p, 0) + 1
                    open_total += 1
            breakdown = [
                {
                    "provenance": p,
                    "total": counts[p],
                    "open": open_counts.get(p, 0),
                    "resolved": resolved_counts.get(p, 0),
                }
                for p in sorted(counts)
            ]
            return {
                "total": total,
                "open_total": open_total,
                "resolved_total": total - open_total,
                "counts_by_provenance": dict(sorted(counts.items())),
                "breakdown": breakdown,
                "computed_from_db": True,
            }

    def _audit(self, actor_id, actor_role, action, target_type, target_id, domain, before_state, after_state, detail):
        self.con.execute(
            "INSERT INTO spm05_audit(actor_id,actor_role,action,target_type,target_id,domain,before_state,after_state,detail,recorded_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (actor_id, actor_role, action, target_type, target_id, domain, before_state, after_state, detail, _now_iso()),
        )

    def _ensure_seeded(self):
        with self._lock:
            row = self.con.execute("SELECT v FROM spm05_meta WHERE k='seeded_version'").fetchone()
            if row and row["v"] == "spm05-v1":
                return
            self._seed_demo_dataset()

    def _seed_demo_dataset(self):
        """Khởi tạo bộ dữ liệu demo tái lập được: 30 sự cố, 16 kịch bản chuẩn, outbox, kế hoạch, monitor & governance."""
        self.con.executescript(
            "DELETE FROM spm05_incident; DELETE FROM spm05_plan; DELETE FROM spm05_ai_session; "
            "DELETE FROM spm05_monitor; DELETE FROM spm05_governance_item; DELETE FROM spm05_audit; DELETE FROM spm05_idempotency;"
        )
        eng_res = _build_demo_scenarios_through_real_engine(self.collector)
        now = _now_dt()

        def _ds(fqn):
            dns, _ = self.lineage.traverse_downstream(fqn)
            return [
                {"fqn": d, "name": self.fixture["assets"].get(d, {}).get("name", d),
                 "type": self.fixture["assets"].get(d, {}).get("asset_type", "table"),
                 "domain": self.fixture["assets"].get(d, {}).get("domain", "unknown"),
                 "status": "FAIL" if idx == 0 else "IMPACTED"}
                for idx, d in enumerate(dns[:6])
            ]

        # 30 sự cố đa trạng thái phủ đủ 16 tình huống bắt buộc (Mục 7) & 5 domain
        seed_specs = [
            # 1..16: 16 tình huống cốt lõi
            ("INC-001", "Batch giao dịch 126 triệu dòng nguy cơ trễ SLA 05:00",
             "Tiến độ nạp đạt 74 triệu / 126 triệu dòng lúc 03:30; tốc độ giảm 28%, dự báo xong lúc 05:42 (trễ 42 phút so với hạn 05:00).",
             "dwh.banking.raw_banking_t01", "banking", "DQ-10", "PIPELINE_HEALTH", "LW04.raw.eta", "load_progress",
             "P1", "Rất cao", 1, "NEW", "UNASSIGNED", "NOT_REQUIRED", "DELIVERED", "UNVERIFIED", "SYNCED",
             1, None, "usr_own_bank", "team_banking", None, None, 74000000, [118000000, 126000000], -41.2,
             "SLA 05:00 (240 phút)", 126000000, "ETA", "PREDICTIVE", "HIGH", "ENGINE_GENERATED", -18, 22, 0,
             [{"cause": "Tốc độ đọc nguồn core giảm từ 14.2k xuống 9.8k dòng/giây sau 02:00", "confidence": "HIGH", "evidence": ["EV-001-A: checkpoint 02:30 tốc độ giảm 28%", f"EV-001-B: Engine status={eng_res['batch_126m']['status']}"]}]),
            ("INC-002", "Mất toàn bộ dữ liệu tỉnh Lào Cai dù tổng toàn quốc bình thường",
             "Phân đoạn ma_tinh = Lào Cai ghi nhận 0 bản ghi trong kỳ 2026-12-20 trong khi tổng toàn quốc vẫn nằm trong dải bình thường (Simpson's paradox).",
             "dwh.customer.raw_customer_t01", "customer", "DQ-14", "DATA_COVERAGE", "LW02.raw.segment_tinh", "segment_row_count",
             "P1", "Cao", 1, "ACKNOWLEDGED", "ASSIGNED", "NOT_REQUIRED", "DELIVERED", "UNVERIFIED", "SYNCED",
             1, None, "usr_own_ecom", "team_customer", "usr_ops_core", "user", 0, [1850, 2350], -100.0,
             "z-score > 4.8 (pooled MAD)", 129000, "DQ_COVERAGE", "EARLY_DETECTION", "HIGH", "ENGINE_GENERATED", -42, 12, 0,
             [{"cause": "File trích xuất phân vùng tỉnh Lào Cai không về máy chủ staging", "confidence": "HIGH", "evidence": [f"EV-002-A: {eng_res['lao_cai']['detail']}"]}]),
            ("INC-003", "Tỷ lệ NULL cột số định danh tăng đột biến lên 7,3%",
             "Cột so_dinh_danh trên bảng giao dịch nguồn có tỷ lệ NULL 7,3% (ngưỡng lịch sử 1,8% – 2,3%; mẫu số 24.500 bản ghi).",
             "dwh.banking.raw_banking_t02", "banking", "DQ-03", "COMPLETENESS", "LW06.raw.so_dinh_danh.null", "null_rate",
             "P1", "Cao", 1, "NEW", "ASSIGNED", "NOT_REQUIRED", "DELIVERED", "UNVERIFIED", "SYNCED",
             1, None, "usr_own_bank", "team_banking", "usr_de_bank", "user", 0.073, [0.018, 0.023], 259.6,
             "MAD k_fail=3.5 / max 5%", 24500, "DQ_COMPLETENESS", "EARLY_DETECTION", "HIGH", "ENGINE_GENERATED", -35, -5, 1,
             [{"cause": "Nguồn đối tác gửi bản ghi thiếu trường so_dinh_danh sau bản vá 01:15", "confidence": "HIGH", "evidence": [f"EV-003-A: {eng_res['null_73']['detail']}"]}]),
            ("INC-004", "Trùng 148 giao dịch TMĐT do job retry không idempotent",
             "Phát hiện 148 khóa giao dịch bị lặp trong kỳ nạp lại sau sự cố ngắt kết nối ngắn.",
             "dwh.ecommerce.raw_ecommerce_t01", "ecommerce", "DQ-04", "UNIQUENESS", "DQ03.raw.duplicate", "duplicate_count",
             "P1", "Cao", 1, "ASSIGNED", "ASSIGNED", "PENDING_APPROVAL", "DELIVERED", "UNVERIFIED", "SYNCED",
             1, None, "usr_own_ecom", "team_ecommerce", "usr_de_ecom", "user", 148, [0, 0], 100.0,
             "duplicate_count = 0", 85000, "DQ_UNIQUENESS", "DETECTIVE", "HIGH", "ENGINE_GENERATED", -60, 45, 0,
             [{"cause": "Job retry chạy lại partition 2026-12-20 mà không xóa dữ liệu tạm lần chạy 1", "confidence": "HIGH", "evidence": [f"EV-004-A: {eng_res['dup_retry']['detail']}"]}]),
            ("INC-005", "Lệch đối soát doanh thu nguồn – báo cáo tài chính 2,25 tỷ VND",
             "Số lượng giao dịch khớp (42.000) nhưng tổng tiền báo cáo hụt 2,25 tỷ VND so với sổ nguồn (Decimal exact check).",
             "mart.finance.rpt_finance_m1", "finance", "DQ-11", "BUSINESS_RECONCILIATION", "DQ06.mart.recon_so_tien", "recon_diff",
             "P1", "Rất cao", 1, "IN_PROGRESS", "ASSIGNED", "PENDING_APPROVAL", "DELIVERED", "UNVERIFIED", "SYNCED",
             1, None, "usr_own_bank", "team_finance", "usr_de_bank", "user", 2250000000, [0, 0], -1.21,
             "Tolerance 0 VND (Decimal)", 42000, "DQ_RECONCILIATION", "DETECTIVE", "HIGH", "ENGINE_GENERATED", -50, 15, 0,
             [{"cause": "Bộ lọc loại giao dịch hoàn tiền bị sai điều kiện ở tầng staging -> mart", "confidence": "MEDIUM", "evidence": [f"EV-005-A: {eng_res['recon_rev']['detail']}"]}]),
            ("INC-006", "Thay đổi cấu trúc gây gãy tương thích: giảm precision cột amount (18 -> 12)",
             "Cột amount trên bảng stg_banking_t04 giảm độ chính xác từ DECIMAL(18,2) xuống DECIMAL(12,2), phân loại BREAKING.",
             "dwh.banking.stg_banking_t04", "banking", "DQ-09", "SCHEMA_DRIFT", "SC.stg.schema", "schema_snapshot",
             "P1", "Cao", 1, "NEW", "UNASSIGNED", "NOT_REQUIRED", "DELIVERED", "UNVERIFIED", "SYNCED",
             1, None, "usr_own_bank", "team_banking", "usr_de_bank", "user", 1, [0, 0], 100.0,
             "BACKWARD_COMPATIBLE required", None, "DQ_SCHEMA", "PREVENTIVE", "HIGH", "ENGINE_GENERATED", -25, 35, 0,
             [{"cause": "Script DDL nhánh phát triển chạy nhầm lên môi trường staging", "confidence": "MEDIUM", "evidence": [f"EV-006-A: {eng_res['schema_break']['detail']}"]}]),
            ("INC-007", "Pipeline thu thập cước viễn thông bị treo (HUNG) quá 260 phút",
             "Job pipe_telecom_ingest ở trạng thái HUNG không ghi nhận bản ghi mới suốt 4 giờ.",
             "dwh.telecom.raw_telecom_t01", "telecom", "DQ-10", "PIPELINE_HEALTH", "LP01.raw.job_status", "job_status",
             "P1", "Cao", 1, "NEW", "UNASSIGNED", "NOT_REQUIRED", "DELIVERED", "UNVERIFIED", "SYNCED",
             1, None, "usr_de_tel", "team_telecom", "usr_de_tel", "user", 260, [30, 120], 116.7,
             "max_runtime = 180 phút", None, "DQ_PIPELINE", "EARLY_DETECTION", "HIGH", "ENGINE_GENERATED", -80, -20, 1,
             [{"cause": "Khóa bảng (lock contention) trên máy chủ nguồn cước", "confidence": "MEDIUM", "evidence": [f"EV-007-A: {eng_res['pipe_hung']['detail']}"]}]),
            ("INC-008", "Tỷ lệ giao dịch thanh toán thất bại tăng dần 5 kỳ liên tiếp (CUSUM)",
             "Tỷ lệ fail tăng đều từ 1,0% lên 4,6% trong 5 ngày qua, kích hoạt cảnh báo sớm CUSUM.",
             "dwh.ecommerce.stg_ecommerce_t04", "ecommerce", "DQ-15", "CROSS_METRIC_ANOMALY", "M.DQ15.FAIL", "failure_rate",
             "P2", "Cao", 2, "ACKNOWLEDGED", "ASSIGNED", "NOT_REQUIRED", "DELIVERED", "UNVERIFIED", "SYNCED",
             1, None, "usr_own_ecom", "team_ecommerce", "usr_de_ecom", "user", 0.046, [0.009, 0.013], 318.0,
             "CUSUM h=4.5", 18000, "DQ_CROSS_METRIC", "EARLY_DETECTION", "HIGH", "ENGINE_GENERATED", -95, 145, 0,
             [{"cause": "Cổng thanh toán ví điện tử tăng tỷ lệ timeout từ ngày 16/12", "confidence": "MEDIUM", "evidence": [f"EV-008-A: {eng_res['fail_rise']['detail']}"]}]),
            ("INC-009", "Nguồn banking raw_banking_t01 ảnh hưởng đồng thời nhiều báo cáo & 2 dashboard",
             "Lỗi nguồn dữ liệu gốc lan truyền sang stg_banking_t04, dwh_banking_t07, rpt_banking_m1, rpt_finance_m1 và 2 dashboard điều hành.",
             "dwh.banking.raw_banking_t01", "banking", "DQ-12", "LINEAGE_IMPACT", "M.DQ12.CROSS", "lineage_impact",
             "P1", "Rất cao", 1, "IN_PROGRESS", "ASSIGNED", "NOT_REQUIRED", "DELIVERED", "PARTIAL_ROOT_ONLY", "SYNCED",
             1, None, "usr_own_bank", "team_banking", "usr_de_bank", "user", 7, [0, 0], 100.0,
             "0 downstream impacted", None, "DQ_LINEAGE_IMPACT", "EARLY_DETECTION", "HIGH", "WORKFLOW_FIXTURE", -70, 50, 0,
             [{"cause": "Nguồn raw_banking_t01 nạp thiếu kỳ sáng gây lan truyền chéo sang domain Finance", "confidence": "HIGH", "evidence": ["EV-009-A: Đồ thị lineage xác nhận 7 tài sản downstream chịu ảnh hưởng"]}]),
            ("INC-010", "Kênh giao dịch MOBILE_APP mất hoàn toàn dữ liệu kỳ sáng",
             "Kênh WEB và POS đạt sản lượng bình thường nhưng MOBILE_APP = 0 đơn hàng.",
             "dwh.ecommerce.raw_ecommerce_t02", "ecommerce", "DQ-14", "DATA_COVERAGE", "M.DQ14.CHAN", "segment_row_count",
             "P1", "Cao", 1, "NEW", "ASSIGNED", "NOT_REQUIRED", "DELIVERED", "UNVERIFIED", "SYNCED",
             1, None, "usr_own_ecom", "team_ecommerce", "usr_de_ecom", "user", 0, [14000, 18000], -100.0,
             "expected_segments={WEB,MOBILE_APP,POS}", 46500, "DQ_COVERAGE", "EARLY_DETECTION", "HIGH", "ENGINE_GENERATED", -30, 30, 0,
             [{"cause": "Kafka consumer nhánh mobile_app dừng offset lúc 02:10", "confidence": "MEDIUM", "evidence": [f"EV-010-A: {eng_res['channel_lost']['detail']}"]}]),
            ("INC-011", "Cảnh báo độ đầy đủ trên tài sản thiếu chủ sở hữu (aux_telecom_t10)",
             "Tài sản dwh.telecom.aux_telecom_t10 chưa có owner trong OpenMetadata; sự cố được chuyển về hàng đợi quản trị thiếu owner.",
             "dwh.telecom.aux_telecom_t10", "telecom", "DQ-03", "COMPLETENESS", "M.DQ03.NULL", "null_rate",
             "P2", "Trung bình", 4, "NEW", "OWNERLESS_QUEUE", "NOT_REQUIRED", "DELIVERED", "UNVERIFIED", "SYNCED",
             1, None, None, None, None, None, 0.14, [0.0, 0.03], 366.0,
             "max_null_rate=5%", 3200, "DQ_COMPLETENESS", "EARLY_DETECTION", "MEDIUM", "WORKFLOW_FIXTURE", -110, 130, 0,
             [{"cause": "Tài sản chưa gán owner trong OpenMetadata và thiếu xác thực đầu vào", "confidence": "LOW", "evidence": ["EV-011-A: Catalog xác nhận owners=[]"]}]),
            ("INC-012", "Data Contract bảng raw_finance_t01 thiếu bằng chứng kiểm chứng",
             "Hệ thống thu thập không nhận được payload kiểm chứng hợp đồng (trả INSUFFICIENT_DATA, không suy diễn PASS).",
             "dwh.finance.raw_finance_t01", "finance", "DQ-16", "DATA_CONTRACT", "M.DQ16.MISS", "data_contract",
             "P2", "Trung bình", 2, "NEW", "ASSIGNED", "NOT_REQUIRED", "DELIVERED", "UNVERIFIED", "SYNCED",
             1, None, "usr_own_bank", "team_finance", "usr_st_fin", "user", None, None, None,
             "Contract v1.0", None, "DQ_CONTRACT", "PREVENTIVE", "INSUFFICIENT", "ENGINE_GENERATED", -40, 200, 0,
             [{"cause": "Chưa đủ bằng chứng đo từ nguồn dữ liệu hợp đồng", "confidence": "LOW", "evidence": [f"EV-012-A: {eng_res['contract_missing']['detail']}"]}]),
            ("INC-013", "Điều tra lỗi tỷ giá ngoại tệ (Mô phỏng AI provider không khả dụng)",
             "Lệch tỷ giá quy đổi USD/VND trên 18 bút toán; mặc định bật cờ mô phỏng mất kết nối AI để kiểm chứng chế độ fallback bằng chứng.",
             "dwh.finance.stg_finance_t04", "finance", "DQ-06", "CONSISTENCY", "M.DQ06.FX", "unit_currency_mismatch",
             "P2", "Cao", 2, "ACKNOWLEDGED", "ASSIGNED", "NOT_REQUIRED", "DELIVERED", "UNVERIFIED", "SYNCED",
             1, None, "usr_own_bank", "team_finance", "usr_st_fin", "user", 18, [0, 0], 100.0,
             "conflict_count = 0", 1200, "DQ_CONSISTENCY", "DETECTIVE", "HIGH", "LOCAL_AI_FALLBACK", -85, 155, 0,
             [{"cause": "Bảng tỷ giá ngày 20/12 chưa đồng bộ trước khi chạy job quy đổi", "confidence": "MEDIUM", "evidence": ["EV-013-A: 18 bút toán dùng tỷ giá ngày 19/12"]}]),
            ("INC-014", "Thông báo cảnh báo gửi thất bại (Chờ thử lại / DLQ — KHÔNG giả định đã gửi)",
             "Sự cố thiếu partition đã mở nhưng kênh chat trả HTTP 503 liên tiếp; notification đang ở trạng thái DEAD_LETTER trong Outbox.",
             "dwh.banking.raw_banking_t03", "banking", "DQ-03", "COMPLETENESS", "FR04.raw.missing_periods", "missing_partitions",
             "P1", "Cao", 1, "NEW", "UNASSIGNED", "NOT_REQUIRED", "DEAD_LETTER", "UNVERIFIED", "RETRY_PENDING",
             1, None, "usr_own_bank", "team_banking", None, None, 1, [0, 0], 100.0,
             "missing_partitions = 0", None, "DQ_COMPLETENESS", "DETECTIVE", "HIGH", "MOCK_DELIVERY", -55, 5, 0,
             [{"cause": "Thiếu partition ngày 2026-12-20; kênh thông báo chat mất kết nối 3 lần thử", "confidence": "HIGH", "evidence": ["EV-014-A: Outbox state=DEAD_LETTER sau 3 lần retry"]}]),
            ("INC-015", "Sự cố gốc đã phục hồi nhưng bảng downstream vẫn còn lỗi (Chặn đóng tự động)",
             "Bảng nguồn raw_banking_t01 đã đo lại PASS nhưng bảng con dwh_banking_t07 chưa chạy lại nên vẫn FAIL; hệ thống chặn đóng sự cố con.",
             "dwh.banking.dwh_banking_t07", "banking", "DQ-12", "LINEAGE_IMPACT", "M.DQ12.REC", "downstream_recovery",
             "P1", "Cao", 1, "PENDING_RECOVERY", "ASSIGNED", "APPROVED", "DELIVERED", "ROOT_OK_DOWNSTREAM_FAIL", "SYNCED",
             0, "INC-009", "usr_own_bank", "team_banking", "usr_de_bank", "user", 0.062, [0.0, 0.02], 210.0,
             "Tất cả downstream PASS", 15000, "DQ_LINEAGE_IMPACT", "RECOVERY", "HIGH", "WORKFLOW_FIXTURE", -120, 60, 0,
             [{"cause": "Job tổng hợp dwh_banking_t07 chưa chạy lại sau khi raw_banking_t01 phục hồi", "confidence": "HIGH", "evidence": ["EV-015-A: raw_banking_t01=PASS, dwh_banking_t07=FAIL"]}]),
            ("INC-016", "Nhiều bảng downstream chịu ảnh hưởng đồng thời từ sự cố phân phối sản phẩm",
             "PSI phân phối loại giao dịch đạt 0,34 (>0,25), ảnh hưởng trực tiếp 2 báo cáo và 1 dashboard điều hành.",
             "dwh.ecommerce.dwh_ecommerce_t07", "ecommerce", "DQ-08", "DISTRIBUTION_DRIFT", "LW09.loai_gd.psi", "category_distribution",
             "P2", "Trung bình", 1, "IN_PROGRESS", "ASSIGNED", "NOT_REQUIRED", "DELIVERED", "UNVERIFIED", "SYNCED",
             1, None, "usr_own_ecom", "team_ecommerce", "usr_de_ecom", "user", 0.34, [0.0, 0.10], 240.0,
             "PSI < 0.25", 52000, "DQ_DRIFT", "EARLY_DETECTION", "HIGH", "WORKFLOW_FIXTURE", -90, 150, 0,
             [{"cause": "Thay đổi mã phân loại sản phẩm ở nguồn mà chưa cập nhật bảng mapping", "confidence": "MEDIUM", "evidence": ["EV-016-A: PSI=0.34, nhóm mới xuất hiện chiếm 19%"]}]),
        ]

        # Bổ sung 14 sự cố đa trạng thái & đa domain để đạt đúng 30 sự cố (gồm cả RESOLVED, child, overdue, pending recovery)
        extra_specs = [
            ("INC-017", "Watermark bảng khách hàng đứng yên dù job báo SUCCESS", "dwh.customer.raw_customer_t02", "customer", "DQ-01", "FRESHNESS", "DQ_FRESHNESS", "EARLY_DETECTION", "P1", "NEW", "UNASSIGNED", "usr_own_ecom", "team_customer", None, 1, None, -20, 10, 0),
            ("INC-018", "Số dòng nạp bảng cước viễn thông bằng 0 bất thường", "dwh.telecom.raw_telecom_t02", "telecom", "DQ-02", "VOLUME", "DQ_VOLUME", "EARLY_DETECTION", "P1", "ACKNOWLEDGED", "ASSIGNED", "usr_de_tel", "team_telecom", "usr_de_tel", 1, None, -45, -10, 1),
            ("INC-019", "Tăng tỷ lệ chuỗi rỗng cột địa chỉ khách hàng lên 9,2%", "dwh.customer.stg_customer_t04", "customer", "DQ-03", "COMPLETENESS", "DQ_COMPLETENESS", "EARLY_DETECTION", "P2", "IN_PROGRESS", "ASSIGNED", "usr_st_cust", "team_customer", "usr_st_cust", 1, None, -75, 165, 0),
            ("INC-020", "Bản ghi đơn hàng mồ côi thiếu mã danh mục chi nhánh", "dwh.ecommerce.stg_ecommerce_t05", "ecommerce", "DQ-07", "REFERENTIAL_INTEGRITY", "DQ_REFERENTIAL", "DETECTIVE", "P2", "NEW", "ASSIGNED", "usr_own_ecom", "team_ecommerce", "usr_de_ecom", 1, None, -60, 180, 0),
            ("INC-021", "Vi phạm điều kiện đa cột: ngày kết thúc nhỏ hơn ngày bắt đầu", "dwh.finance.stg_finance_t05", "finance", "DQ-05", "VALIDITY", "DQ_VALIDITY", "DETECTIVE", "P2", "PENDING_RECOVERY", "ASSIGNED", "usr_own_bank", "team_finance", "usr_st_fin", 1, None, -130, 110, 0),
            ("INC-022", "Bản ghi giao dịch chứa timestamp tương lai (+3 giờ)", "dwh.banking.raw_banking_t03", "banking", "DQ-13", "DATA_TIMELINESS", "DQ_TIMELINESS", "DETECTIVE", "P2", "ACKNOWLEDGED", "ASSIGNED", "usr_own_bank", "team_banking", "usr_de_bank", 1, None, -65, 175, 0),
            ("INC-023", "Watermark bị lùi ngoài cửa sổ backfill được duyệt", "dwh.telecom.stg_telecom_t04", "telecom", "DQ-13", "DATA_TIMELINESS", "DQ_TIMELINESS", "EARLY_DETECTION", "P1", "NEW", "UNASSIGNED", "usr_de_tel", "team_telecom", "usr_de_tel", 1, None, -30, 30, 0),
            ("INC-024", "Bùng nổ cardinality cột mã chiến dịch gấp 4,8 lần", "dwh.ecommerce.raw_ecommerce_t03", "ecommerce", "DQ-08", "DISTRIBUTION_DRIFT", "DQ_DRIFT", "EARLY_DETECTION", "P3", "NEW", "UNASSIGNED", "usr_own_ecom", "team_ecommerce", None, 1, None, -150, 1290, 0),
            ("INC-025", "Sự cố con: báo cáo banking rpt_banking_m1 chịu ảnh hưởng từ raw_banking_t01", "mart.banking.rpt_banking_m1", "banking", "DQ-12", "LINEAGE_IMPACT", "DQ_LINEAGE_IMPACT", "EARLY_DETECTION", "P1", "IN_PROGRESS", "ASSIGNED", "usr_own_bank", "team_banking", "usr_de_bank", 0, "INC-009", -68, 52, 0),
            ("INC-026", "Số giao dịch tăng +22% nhưng tổng doanh thu giảm -29%", "dwh.ecommerce.dwh_ecommerce_t08", "ecommerce", "DQ-15", "CROSS_METRIC_ANOMALY", "DQ_CROSS_METRIC", "EARLY_DETECTION", "P1", "NEW", "ASSIGNED", "usr_own_ecom", "team_ecommerce", "usr_de_ecom", 1, None, -25, 35, 0),
            ("INC-027", "Tài sản finance có chủ sở hữu cũ đã ngừng hoạt động (Chuyển Team Queue)", "dwh.finance.raw_finance_t02", "finance", "DQ-01", "FRESHNESS", "DQ_FRESHNESS", "EARLY_DETECTION", "P2", "NEW", "INACTIVE_OWNER_FALLBACK", "usr_inactive_fin", "team_finance", None, 1, None, -50, 190, 0),
            ("INC-028", "Đã xử lý: Sai khác số dư đầu kỳ + phát sinh sổ cái ngày 18/12", "mart.finance.rpt_finance_m2", "finance", "DQ-11", "BUSINESS_RECONCILIATION", "DQ_RECONCILIATION", "DETECTIVE", "P1", "RESOLVED", "ASSIGNED", "usr_own_bank", "team_finance", "usr_de_bank", 1, None, -1500, 0, 0),
            ("INC-029", "Đã xử lý: Trùng khóa tổ hợp đơn hàng ngày 19/12", "dwh.ecommerce.stg_ecommerce_t06", "ecommerce", "DQ-04", "UNIQUENESS", "DQ_UNIQUENESS", "DETECTIVE", "P2", "RESOLVED", "ASSIGNED", "usr_own_ecom", "team_ecommerce", "usr_de_ecom", 1, None, -900, 0, 0),
            ("INC-030", "Đã xử lý: Độ trễ nạp dữ liệu khách hàng ngày 19/12", "dwh.customer.dwh_customer_t07", "customer", "DQ-01", "FRESHNESS", "DQ_FRESHNESS", "EARLY_DETECTION", "P2", "RESOLVED", "ASSIGNED", "usr_own_ecom", "team_customer", "usr_st_cust", 1, None, -800, 0, 0),
        ]

        for row in seed_specs:
            (iid, title, desc, fqn, dom, dqc, dqdim, mid, met, pri, sev, tier,
             ist, ast, apst, nst, rst, ost, is_root, par, own, team, asgn, atype,
             obs, expr, devp, thr, den, dmeth, dtype, conf, prov, det_off, sla_left, ovd, rcs) = row
            det_at = (now + timedelta(minutes=det_off)).isoformat(timespec="seconds")
            sla_at = (now + timedelta(minutes=sla_left)).isoformat(timespec="seconds")
            aname = self.fixture["assets"].get(fqn, {}).get("name", fqn)
            orig_ev = {
                "evidence_id": f"EV-{iid}-ORIG",
                "period": "2026-12-20",
                "observed_value": obs,
                "expected_range": expr,
                "threshold": thr,
                "denominator": den,
                "measured_at": det_at,
                "source": self.collector._source_label() if fqn in _SQLITE_BACKED_ASSETS else "dq_ew_engine_fixture",
                "detector_version": col_mod.DETECTOR_VERSION,
                "collector_mode": "READ_ONLY_AGGREGATE" if fqn in _SQLITE_BACKED_ASSETS else "ENGINE_DIRECT",
                "provenance": prov,
                "status": "SKIP" if conf == "INSUFFICIENT" else "FAIL",
            }
            if iid == "INC-001" and isinstance(eng_res.get("batch_126m"), dict):
                b126 = eng_res["batch_126m"]
                orig_ev["eta_details"] = b126.get("eta_details")
                orig_ev["watermark"] = b126.get("watermark")
                orig_ev["sample_size"] = b126.get("sample_size")
                orig_ev["throughput_rps"] = b126.get("throughput_rps")
                orig_ev["engine_detail"] = b126.get("detail")
            a_obj = self.fixture["assets"].get(fqn) or {}
            self.con.execute(
                "INSERT INTO spm05_incident("
                "incident_id,title,description_vi,asset_fqn,asset_name,domain,dq_code,dq_dimension,monitor_id,metric,"
                "priority,severity,tier,incident_status,assignment_status,approval_status,notification_status,recovery_status,"
                "om_sync_status,is_root,parent_incident_id,owner_id,team_id,assignee_id,assignee_type,"
                "observed_value,expected_range_json,deviation_pct,threshold_text,denominator,"
                "detection_method,detection_type,confidence,provenance,"
                "detected_at,sla_deadline_at,sla_minutes_left,overdue,source_scenario,"
                "original_evidence_json,remeasure_evidence_json,downstream_json,verified_downstreams_json,"
                "root_causes_json,version,close_reason,close_note,closed_at,last_delivery_id,"
                "escalation_history_json,occurrences_json,asset_id,owner_team_id,oncall_team_id"
                ") VALUES(" + ",".join(["?"] * 54) + ")",
                (iid, title, desc, fqn, aname, dom, dqc, dqdim, mid, met, pri, sev, tier,
                 ist, ast, apst, nst, rst, ost, is_root, par, own, team, asgn, atype,
                 obs, json.dumps(expr), devp, thr, den, dmeth, dtype, conf, prov,
                 det_at, sla_at, sla_left, ovd, "still_failing",
                 json.dumps(orig_ev, ensure_ascii=False), None,
                 json.dumps(_ds(fqn), ensure_ascii=False), "[]",
                 json.dumps(rcs, ensure_ascii=False), 1, None, None, None,
                 None, "[]", json.dumps([orig_ev], ensure_ascii=False),
                 a_obj.get("asset_id"), team, team),
            )

        for e in extra_specs:
            (iid, title, fqn, dom, dqc, dqdim, dmeth, dtype, pri, ist, ast, own, team, asgn, is_root, par, det_off, sla_left, ovd) = e
            det_at = (now + timedelta(minutes=det_off)).isoformat(timespec="seconds")
            sla_at = (now + timedelta(minutes=sla_left)).isoformat(timespec="seconds")
            aname = self.fixture["assets"].get(fqn, {}).get("name", fqn)
            is_res = (ist == "RESOLVED")
            orig_ev = {"evidence_id": f"EV-{iid}-ORIG", "period": "2026-12-20", "observed_value": 0.08 if not is_res else 0.01,
                       "expected_range": [0.0, 0.02], "threshold": "Ngưỡng hợp đồng", "denominator": 5000, "measured_at": det_at,
                       "provenance": "WORKFLOW_FIXTURE", "status": "FAIL"}
            rem_ev = {"evidence_id": f"EV-{iid}-REM", "period": "2026-12-20", "observed_value": 0.005, "status": "PASS", "measured_at": _now_iso()} if is_res else None
            a_obj = self.fixture["assets"].get(fqn) or {}
            self.con.execute(
                "INSERT INTO spm05_incident("
                "incident_id,title,description_vi,asset_fqn,asset_name,domain,dq_code,dq_dimension,monitor_id,metric,"
                "priority,severity,tier,incident_status,assignment_status,approval_status,notification_status,recovery_status,"
                "om_sync_status,is_root,parent_incident_id,owner_id,team_id,assignee_id,assignee_type,"
                "observed_value,expected_range_json,deviation_pct,threshold_text,denominator,"
                "detection_method,detection_type,confidence,provenance,"
                "detected_at,sla_deadline_at,sla_minutes_left,overdue,source_scenario,"
                "original_evidence_json,remeasure_evidence_json,downstream_json,verified_downstreams_json,"
                "root_causes_json,version,close_reason,close_note,closed_at,last_delivery_id,"
                "escalation_history_json,occurrences_json,asset_id,owner_team_id,oncall_team_id"
                ") VALUES(" + ",".join(["?"] * 54) + ")",
                (iid, title, title + " (Dữ liệu mô phỏng tái lập SP-M05).", fqn, aname, dom, dqc, dqdim, f"M.{dqc}.{iid}", dqc.lower(),
                 pri, "Cao" if pri == "P1" else "Trung bình", 1 if pri == "P1" else 2,
                 ist, ast, "APPROVED" if is_res else "NOT_REQUIRED", "DELIVERED", "VERIFIED" if is_res else "UNVERIFIED", "SYNCED",
                 is_root, par, own, team, asgn, "user" if asgn else None,
                 0.08 if not is_res else 0.005, json.dumps([0.0, 0.02]), 300.0 if not is_res else 0.0,
                 "Ngưỡng chính sách", 5000, dmeth, dtype, "HIGH", "WORKFLOW_FIXTURE",
                 det_at, sla_at, sla_left, ovd, "fully_fixed_pass" if is_res else "still_failing",
                 json.dumps(orig_ev, ensure_ascii=False), json.dumps(rem_ev, ensure_ascii=False) if rem_ev else None,
                 json.dumps(_ds(fqn), ensure_ascii=False), "[]" if not is_res else json.dumps([d["fqn"] for d in _ds(fqn)]),
                 json.dumps([{"cause": "Dấu hiệu bất thường cần kiểm tra đối chiếu nguồn", "confidence": "MEDIUM", "evidence": [f"EV-{iid}-ORIG"]}], ensure_ascii=False),
                 1, "đã sửa" if is_res else None, "Đã đo lại PASS và xác minh đủ downstream" if is_res else None, _now_iso() if is_res else None,
                 None, "[]", json.dumps([orig_ev], ensure_ascii=False),
                 a_obj.get("asset_id"), team, team),
            )

        # Seed 2 kế hoạch xử lý đang chờ Data Owner phê duyệt (hiển thị ngay ở "Chờ tôi phê duyệt")
        for pid, iid, title, fqn, dom, prop, st in (
            ("PLAN-001", "INC-004", "Khử trùng 148 giao dịch lặp và bật idempotent merge", "dwh.ecommerce.raw_ecommerce_t01", "ecommerce", "usr_de_ecom", "PENDING_APPROVAL"),
            ("PLAN-002", "INC-005", "Điều chỉnh điều kiện lọc giao dịch hoàn tiền và đối soát lại", "mart.finance.rpt_finance_m1", "finance", "usr_de_bank", "PENDING_APPROVAL"),
        ):
            self.con.execute(
                "INSERT INTO spm05_plan("
                "plan_id,incident_id,title,summary,asset_fqn,domain,risk_level,steps_json,evidence_refs_json,"
                "success_criteria,rollback_plan,proposer_id,approver_id,state,decision_reason,simulation_result_json,"
                "created_at,updated_at,asset_id"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (pid, iid, title, "Kế hoạch xử lý đề xuất từ điều tra bằng chứng (chỉ mô phỏng dry-run trong SP-M05).",
                 fqn, dom, "MEDIUM",
                 json.dumps(["1. Sao lưu snapshot phân vùng 2026-12-20", "2. Chạy kiểm tra đối chiếu chỉ đọc", "3. Nạp lại phân vùng sạch và đo lại độc lập"], ensure_ascii=False),
                 json.dumps([f"EV-{iid}-ORIG"]), "Đo lại đạt PASS và đối soát chênh lệch = 0",
                 "Khôi phục snapshot phân vùng trước thay đổi trong vòng 5 phút",
                 prop, None, st, None, None, _now_iso(), _now_iso(),
                 (self.fixture["assets"].get(fqn) or {}).get("asset_id")),
            )

        # Seed 10 monitor mặc định (bao gồm cả ACTIVE và SHADOW)
        tpls = self.catalog_doc["templates"]
        demo_mons = [
            ("MON-001", "DQ10-T02", "DQ-10", "Dự báo trễ SLA batch 126 triệu dòng", "dwh.banking.raw_banking_t01", "", "banking", "ETA", "ACTIVE", 1, "usr_own_bank", "team_banking"),
            ("MON-002", "DQ03-T01", "DQ-03", "Giám sát tỷ lệ NULL số định danh", "dwh.banking.raw_banking_t02", "so_dinh_danh", "banking", "DQ_COMPLETENESS", "ACTIVE", 1, "usr_own_bank", "team_banking"),
            ("MON-003", "DQ14-T01", "DQ-14", "Độ phủ phân đoạn 34 tỉnh thành", "dwh.customer.raw_customer_t01", "ma_tinh", "customer", "DQ_COVERAGE", "ACTIVE", 1, "usr_own_ecom", "team_customer"),
            ("MON-004", "DQ04-T01", "DQ-04", "Kiểm tra trùng khóa giao dịch TMĐT", "dwh.ecommerce.raw_ecommerce_t01", "order_id", "ecommerce", "DQ_UNIQUENESS", "ACTIVE", 1, "usr_own_ecom", "team_ecommerce"),
            ("MON-005", "DQ11-T01", "DQ-11", "Đối soát doanh thu nguồn – báo cáo ngày (Decimal)", "mart.finance.rpt_finance_m1", "so_tien", "finance", "DQ_RECONCILIATION", "ACTIVE", 1, "usr_own_bank", "team_finance"),
            ("MON-006", "DQ09-T01", "DQ-09", "Kiểm soát Schema tương thích bảng staging", "dwh.banking.stg_banking_t04", "", "banking", "DQ_SCHEMA", "ACTIVE", 1, "usr_own_bank", "team_banking"),
            ("MON-007", "DQ15-T02", "DQ-15", "Theo dõi tỷ lệ thất bại thanh toán (CUSUM)", "dwh.ecommerce.stg_ecommerce_t04", "status", "ecommerce", "DQ_CROSS_METRIC", "ACTIVE", 2, "usr_own_ecom", "team_ecommerce"),
            ("MON-008", "DQ16-T01", "DQ-16", "Hợp đồng dữ liệu tài chính v1.0", "dwh.finance.raw_finance_t01", "", "finance", "DQ_CONTRACT", "ACTIVE", 1, "usr_own_bank", "team_finance"),
            ("MON-009", "DQ08-T01", "DQ-08", "Chạy thử (SHADOW) trượt phân phối gói cước", "dwh.telecom.raw_telecom_t01", "plan_code", "telecom", "DQ_DRIFT", "SHADOW", 2, "usr_de_tel", "team_telecom"),
            ("MON-010", "DQ06-T02", "DQ-06", "Chạy thử (SHADOW) nhất quán tỷ giá ngoại tệ", "dwh.finance.stg_finance_t04", "fx_rate", "finance", "DQ_CONSISTENCY", "SHADOW", 2, "usr_own_bank", "team_finance"),
        ]
        for m in demo_mons:
            self.con.execute(
                "INSERT INTO spm05_monitor("
                "monitor_id,alert_code,dq_code,name_vi,asset_fqn,column_name,domain,detector,mode,tier,"
                "owner_id,team_id,config_json,version,history_json,created_by,updated_at,asset_id"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (*m, json.dumps({"threshold": "policy.json", "consecutive_n": 1, "schedule": "daily", "template_count_ref": len(tpls)}, ensure_ascii=False),
                 1, "[]", "usr_st_fin", _now_iso(), (self.fixture["assets"].get(m[4]) or {}).get("asset_id")),
            )

        # Seed governance items (Maintenance, Exceptions, Pending Q Decisions)
        gov_items = [
            ("GOV-M01", "maintenance", "telecom", "Bảo trì định kỳ cụm ETL Viễn thông Chủ nhật 01:00–03:00", "APPROVED", "EW_POLICY",
             {"window": "SUN 01:00-03:00", "scope": "domain:telecom", "approved_by": "usr_ops_core"}),
            ("GOV-E01", "exception", "ecommerce", "Ngoại lệ chiến dịch Flash Sale 12.12 cho tỷ lệ giao dịch/doanh thu", "APPROVED", "EW_POLICY",
             {"valid_until": "2026-12-31", "approved_by": "usr_own_ecom", "dimension": "DQ-15"}),
            ("GOV-Q01", "pending_decision", "finance", "Q-M04-01: Chốt tolerance chính thức cho đối soát tài chính DQ-11", "PENDING_APPROVAL", "BUSINESS_DECISION",
             {"question_id": "Q-M04-01", "current_assumption": "0 VND / 0.05 VND (giả định kiểm thử)", "authority": "Finance Controller"}),
            ("GOV-Q02", "pending_decision", "banking", "Q-59: Đóng tự động hay đóng thủ công sự cố trễ batch sau khi nạp xong", "PENDING_APPROVAL", "BUSINESS_DECISION",
             {"question_id": "Q-59", "current_assumption": "Đóng thủ công sau đo lại PASS + xác minh downstream", "authority": "Ops Lead"}),
            ("GOV-Q03", "pending_decision", "finance", "Q-26: Mô hình RBAC mục tiêu trên OpenMetadata DEV", "PENDING_APPROVAL", "OPENMETADATA_DEV",
             {"question_id": "Q-26", "current_assumption": "Fixture offline 6 vai trò / 12 user", "authority": "Security & Data Governance"}),
        ]
        for g in gov_items:
            self.con.execute(
                "INSERT INTO spm05_governance_item VALUES(?,?,?,?,?,?,?,?)",
                (g[0], g[1], g[2], g[3], g[4], g[5], json.dumps(g[6], ensure_ascii=False), _now_iso()),
            )

        # Seed Outbox delivery records (bao gồm 1 bản ghi DELIVERED và 1 bản ghi DEAD_LETTER cho INC-014!)
        self.outbox.create_and_enqueue(
            incident_id="INC-001", priority="P1", primary_channel="oncall_chat",
            recipient="usr_de_bank", message="[P1] Batch 126M dòng nguy cơ trễ SLA 05:00", idempotency_key="seed-inc-001",
        )
        self.outbox.process_one("seed-worker", self.transport)
        # INC-014: mô phỏng lỗi 503 liên tiếp -> DEAD_LETTER (không bao giờ giả định đã gửi!)
        fail_tr = dr.FakeDeliveryTransport(scripted_outcomes={"oncall_chat": ["HTTP_500", "HTTP_500", "HTTP_500"]})
        rec14 = self.outbox.create_and_enqueue(
            incident_id="INC-014", priority="P1", primary_channel="oncall_chat",
            recipient="team_banking", message="[P1] Thiếu partition raw_banking_t03", idempotency_key="seed-inc-014", max_attempts=3,
        )
        for _ in range(3):
            self.outbox.con.execute("UPDATE notification_delivery SET next_retry_at=NULL WHERE delivery_id=?", (rec14["delivery_id"],))
            self.outbox.con.commit()
            self.outbox.process_one("seed-worker", fail_tr)

        prov_stats = self.get_provenance_summary()
        prov_text = ", ".join(f"{k}={v}" for k, v in prov_stats["counts_by_provenance"].items())
        self._audit("system", "System", "seed_demo_dataset", "workspace", "spm05-v1", "all",
                    None, "READY", f"Khởi tạo {prov_stats['total']} sự cố ({prov_text}), 50 bảng, 12 user, 32 mẫu")
        self.con.execute("INSERT OR REPLACE INTO spm05_meta(k,v) VALUES('seeded_version','spm05-v1')")
        self.con.commit()

    def _backfill_sp21_asset_ids(self):
        """SP-21: Điền bổ sung asset_id / owner_team_id / oncall_team_id cho các bản ghi cũ khi nâng cấp DB."""
        assets = self.fixture.get("assets", {})
        with self._lock:
            changed = False
            for r in self.con.execute("SELECT incident_id, asset_fqn, team_id, asset_id, owner_team_id, oncall_team_id FROM spm05_incident").fetchall():
                a = assets.get(r["asset_fqn"]) or {}
                aid = r["asset_id"] or a.get("asset_id")
                ot = r["owner_team_id"] if r["owner_team_id"] is not None else r["team_id"]
                oct_id = r["oncall_team_id"] if r["oncall_team_id"] is not None else r["team_id"]
                if aid != r["asset_id"] or ot != r["owner_team_id"] or oct_id != r["oncall_team_id"]:
                    self.con.execute(
                        "UPDATE spm05_incident SET asset_id=?, owner_team_id=?, oncall_team_id=? WHERE incident_id=?",
                        (aid, ot, oct_id, r["incident_id"]),
                    )
                    changed = True
            for r in self.con.execute("SELECT monitor_id, asset_fqn, asset_id FROM spm05_monitor").fetchall():
                if not r["asset_id"]:
                    aid = (assets.get(r["asset_fqn"]) or {}).get("asset_id")
                    if aid:
                        self.con.execute("UPDATE spm05_monitor SET asset_id=? WHERE monitor_id=?", (aid, r["monitor_id"]))
                        changed = True
            for r in self.con.execute("SELECT plan_id, asset_fqn, asset_id FROM spm05_plan").fetchall():
                if not r["asset_id"]:
                    aid = (assets.get(r["asset_fqn"]) or {}).get("asset_id")
                    if aid:
                        self.con.execute("UPDATE spm05_plan SET asset_id=? WHERE plan_id=?", (aid, r["plan_id"]))
                        changed = True
            if changed:
                self.con.commit()

    def _plan_authors(self, plan_row) -> set[str]:
        """Mọi người từng viết một phiên bản của phương án: người tạo và người sửa đều không được tự duyệt."""
        rows = self.con.execute("SELECT DISTINCT proposer_id FROM sp18_plan_revision WHERE plan_id=?", (plan_row["plan_id"],)).fetchall()
        return {plan_row["proposer_id"], *(r["proposer_id"] for r in rows)}

    def _tables_in_scope(self, user, conn_id, schema) -> set[str]:
        """Tên bảng đã gắn với kết nối và người dùng được cấu hình, dùng khi quy tắc đọc thêm bảng thứ hai."""
        now = self.fixture["assets"]  # miền hiện tại trên OpenMetadata, có thể đã khác lúc gắn
        return {m["physical_table"] for m in self.sp17_sources.list_mappings_for_user(user)
                if m["status"] != "ROLLED_BACK" and m["conn_id"] == conn_id and m["physical_table"]
                and str(m["physical_schema"] or schema).lower() == schema
                and self.iam.domain_in_scope(user, now[m["fqn"]]["domain"] if m["fqn"] in now else m["domain"])}

    def _mapping_missing(self, user, asset_fqn, conn_id) -> bool:
        """DEC-69: kỹ sư chỉ được động vào giám sát của bảng đang gắn với đúng kết nối."""
        if not conn_id or "manage_governance" in user["permissions"]:
            return False
        m = self.sp17_sources.get_mapping_by_fqn(asset_fqn)
        return not m or m["conn_id"] != conn_id

    def _resolve_asset_strict(self, asset_key, *, om_instance=None):
        """SP-21.2 (F-112): Phân giải tài sản ưu tiên canonical asset_id; trả (None, 409_error) nếu bare FQN mơ hồ giữa >=2 OM instance."""
        key = str(asset_key or "").strip()
        if not key:
            return None, None
        inst = str(om_instance or "").strip() or None
        cat_a = self.sp21.catalog.get_asset_by_id(key, om_instance=inst)
        if cat_a:
            doms = sp21_mod.extract_domain_set(domains=cat_a.get("domains"), domain=cat_a.get("primary_domain") or cat_a.get("domain"))
            return {
                **cat_a,
                "domain": doms[0] if doms else "",
                "domains": doms,
                "owners": [o.get("name") or o.get("id") for o in (cat_a.get("owners") or []) if isinstance(o, dict)],
                "team_id": None,
            }, None
        fqn_hits = self.sp21.catalog.find_active_by_fqn(key, om_instance=inst)
        if len(fqn_hits) > 1:
            return None, {
                "status_code": 409,
                "error_code": "AMBIGUOUS_ASSET_FQN",
                "error": f"FQN '{key}' trùng trên {len(fqn_hits)} OpenMetadata instance — vui lòng truyền canonical asset_id hoặc om_instance.",
                "candidates": [h["asset_id"] for h in fqn_hits],
            }
        if len(fqn_hits) == 1:
            cand = fqn_hits[0]
            doms = sp21_mod.extract_domain_set(domains=cand.get("domains"), domain=cand.get("primary_domain") or cand.get("domain"))
            return {
                **cand,
                "domain": doms[0] if doms else "",
                "domains": doms,
                "owners": [o.get("name") or o.get("id") for o in (cand.get("owners") or []) if isinstance(o, dict)],
                "team_id": None,
            }, None
        a = self.fixture.get("assets", {}).get(key)
        if a:
            return a, None
        a = self.fixture.get("assets_by_id", {}).get(key)
        if a:
            return a, None
        return None, None

    def _resolve_asset(self, asset_key, *, om_instance=None):
        asset, _err = self._resolve_asset_strict(asset_key, om_instance=om_instance)
        return asset

    def _pdp_allow(self, user, *, asset_id, domain=None, domains=None, om_instance=None, action, asset_type="table"):
        return self.sp21.pdp.evaluate(
            user,
            asset_id=str(asset_id) if asset_id else None,
            asset_type=asset_type,
            action=action,
            domain=domain,
            domains=domains,
            om_instance=om_instance,
        )

    def _row_to_incident(self, row):
        d = dict(row)
        d["expected_range"] = json.loads(d.pop("expected_range_json") or "null")
        d["original_evidence"] = json.loads(d.pop("original_evidence_json") or "{}")
        rem = d.pop("remeasure_evidence_json")
        d["remeasure_evidence"] = json.loads(rem) if rem else None
        d["downstreams"] = json.loads(d.pop("downstream_json") or "[]")
        d["verified_downstreams"] = json.loads(d.pop("verified_downstreams_json") or "[]")
        # Historical demo narratives, observed metrics and routing warnings are not verified causes.
        candidates = json.loads(d.pop("root_causes_json") or "[]")
        d["root_causes"] = [c for c in candidates if isinstance(c, dict)
                            and c.get("verified") is True and c.get("verified_by")
                            and c.get("evidence") and c.get("cause")]
        d["escalation_history"] = json.loads(d.pop("escalation_history_json", "[]") or "[]")
        d["occurrences"] = json.loads(d.pop("occurrences_json", "[]") or "[]")
        d["is_escalated"] = len(d["escalation_history"]) > 0
        d["is_root"] = bool(d["is_root"])
        d["overdue"] = bool(d["overdue"])
        asset_ref = self.fixture.get("assets", {}).get(d.get("asset_fqn", "")) or {}
        if not d.get("asset_id"):
            d["asset_id"] = asset_ref.get("asset_id")
        if d.get("owner_team_id") is None:
            d["owner_team_id"] = d.get("team_id")
        if d.get("oncall_team_id") is None:
            d["oncall_team_id"] = d.get("team_id")
        d["owner_status"] = "MISSING_OWNER" if not d.get("owner_id") else (asset_ref.get("owner_status") or "ACTIVE_OWNER")
        return d

    def _sort_incidents_priority(self, items):
        pri_ord = {"P1": 0, "P2": 1, "P3": 2, "P4": 3}
        st_ord = {"NEW": 0, "ACKNOWLEDGED": 1, "ASSIGNED": 2, "IN_PROGRESS": 3, "PENDING_RECOVERY": 4, "RESOLVED": 9}
        return sorted(items, key=lambda x: (
            1 if x["incident_status"] == "RESOLVED" else 0,
            pri_ord.get(x["priority"], 9),
            0 if x["overdue"] else 1,
            x["sla_minutes_left"],
            st_ord.get(x["incident_status"], 5),
            x["detected_at"],
        ))

    def _scoped_incidents(self, user, action="view_incidents"):
        rows = self.con.execute("SELECT * FROM spm05_incident").fetchall()
        out = []
        for r in rows:
            inc = self._row_to_incident(r)
            if self._pdp_allow(user, asset_id=inc.get("asset_id"), domain=inc["domain"], action=action)["allowed"]:
                out.append(inc)
        self._mark_roots(out)
        return self._sort_incidents_priority(out)

    @staticmethod
    def _incident_period(inc):
        return str(inc["original_evidence"].get("observed_for") or inc["original_evidence"].get("partition_date") or "")

    def _mark_roots(self, incs):
        """Sự cố đang mở có bảng upstream cũng lỗi cùng kỳ thì là sự cố bị ảnh hưởng, xử lý ở bảng upstream trước."""
        by_fqn = {}
        for i in incs:
            if i["incident_status"] != "RESOLVED":
                by_fqn.setdefault(i["asset_fqn"], []).append(i)
        for fqn, own in by_fqn.items():
            ups = [u for f in self.lineage.traverse_upstream(fqn)[0] for u in by_fqn.get(f, [])]
            for i in own:
                i["caused_by"] = [u["incident_id"] for u in ups if self._incident_period(u) and self._incident_period(u) == self._incident_period(i)]
                i["is_root"] = i["is_root"] and not i["caused_by"]

    def _jobs_feeding(self, fqn, visible_upstreams):
        """DEC-86: job nạp bảng này và các bảng upstream mà người dùng được xem, job lỗi đứng trước."""
        into = {fqn, *visible_upstreams}
        feeds = {}
        for _src, dst, job in self.fixture.get("edges") or []:
            if dst in into:
                feeds.setdefault(job, set()).add(dst)
        base = self.om_link_base()
        jobs = [{**{k: p.get(k) for k in ("fqn", "name", "last_run")}, "feeds": sorted(feeds[p["fqn"]]),
                 "om_url": f"{base}/pipeline/{urllib.parse.quote(p['fqn'], safe='')}" if base else ""}
                for p in self.fixture.get("pipelines") or [] if p.get("fqn") in feeds]
        return sorted(jobs, key=lambda j: ((j["last_run"] or {}).get("status") != "FAIL", j["name"]))

    def _related_incidents(self, user, inc):
        """Sự cố đang mở trên các bảng upstream và downstream mà người dùng được xem."""
        rel = {f: side for side, fs in (("upstream", self.lineage.traverse_upstream(inc["asset_fqn"])[0]), ("downstream", self.lineage.traverse_downstream(inc["asset_fqn"])[0])) for f in fs}
        return [{**{k: i[k] for k in ("incident_id", "title", "asset_fqn", "priority", "incident_status")}, "relation": rel[i["asset_fqn"]], "observed_for": self._incident_period(i),
                 "same_period": bool(self._incident_period(i)) and self._incident_period(i) == self._incident_period(inc)}
                for i in self._scoped_incidents(user) if i["asset_fqn"] in rel and i["incident_status"] != "RESOLVED"]

    # ==========================================================
    # API 1: Session & Identity (Agent 3)
    # ==========================================================
    def set_demo_access(self, session_id, body):
        with self._lock:
            auth = self.iam.authorize(session_id, "manage_governance")
            if self.production_mode or not isinstance(self.iam, iam.SPM05IamDirectory) or not auth["allowed"]:
                return {"status_code": 403, "error": "Chỉ quản trị viên bản thử nghiệm được đổi quyền."}
            bad = {"status_code": 400, "error": "Kiểm tra lại tài khoản, đơn vị, nhóm và quyền."}
            if not isinstance(body, dict) or set(body) != {"user_id","unit","group","denied","version"}:
                return bad
            uid = str(body["user_id"])
            target = self.iam.users_by_id.get(uid)
            if not target or not target["active"] or target["role"] in ("Administrator", "NoAccess"):
                return bad
            old = self.iam.account(target)
            if body["version"] != old["version"]:
                return {"status_code": 409, "error": "Quyền vừa thay đổi. Hãy tải lại trang."}
            denied = body["denied"]
            valid = set(iam.LIMITS).intersection(iam.ROLE_PERMISSIONS[target["role"]])
            if (not isinstance(denied, list) or any(not isinstance(k,str) or k not in valid for k in denied)
                    or str(body["unit"]) not in iam.DEMO_UNITS or str(body["group"]) not in iam.DEMO_GROUPS):
                return bad
            new = dict(unit=body["unit"], group=body["group"], denied=sorted(set(denied)), version=old["version"]+1)
            actor = auth["user"]
            try:
                self.con.execute("INSERT OR REPLACE INTO spm05_meta(k,v) VALUES(?,?)",
                                 ("limits:"+uid, json.dumps(new)))
                self._audit(actor["user_id"], actor["role"], "DEMO_ACCESS", "account", uid, "all",
                            json.dumps(old), json.dumps(new), "Cập nhật giới hạn tài khoản thử nghiệm")
                self.con.commit()
            except Exception:
                self.con.rollback()
                raise
            self.iam.limits[uid] = new
            return {"status_code": 200, "account": new}

    def login_with_om_account(self, body):
        """Xác thực tài khoản Email + Mật khẩu trực tiếp qua OpenMetadata (không lưu mật khẩu cục bộ tại EW)."""
        import time
        import urllib.error

        if not isinstance(self.iam, rest_iam_mod.OpenMetadataRestIamCatalog):
            return {"status_code": 400, "error": "Đăng nhập tài khoản OpenMetadata chỉ khả dụng khi kết nối OpenMetadata REST."}
        if self.iam.adapter is None or self.iam.oidc_verifier is None:
            return {"status_code": 400, "error": "Chưa cấu hình OpenMetadata REST adapter hoặc bộ xác thực phiên phía máy chủ."}

        email_l = str((body or {}).get("email") or "").strip().lower()
        password = str((body or {}).get("password") or "")
        if not email_l or not password:
            return {"status_code": 400, "error": "Vui lòng nhập đầy đủ email và mật khẩu OpenMetadata."}

        now = time.time()
        with self._lock:
            hist = [t for t in self._login_failures.get(email_l, []) if now - t < 300.0]
            if len(hist) >= 5:
                self._login_failures[email_l] = hist
                return {"status_code": 429, "error": "Đăng nhập sai quá nhiều lần. Vui lòng thử lại sau 5 phút."}
            self._login_failures[email_l] = hist

        try:
            om_resp = self.iam.adapter.authenticate_user(email_l, password)
        except urllib.error.HTTPError as exc:
            code = exc.code
            exc.close()
            if code in (400, 401, 403):
                with self._lock:
                    self._login_failures.setdefault(email_l, []).append(time.time())
                return {"status_code": 401, "error": "Email hoặc mật khẩu OpenMetadata không đúng."}
            return {"status_code": 503, "error": f"OpenMetadata trả HTTP {code} khi xác thực tài khoản."}
        except Exception:
            return {"status_code": 503, "error": "Không kết nối được OpenMetadata để xác thực tài khoản."}

        if not isinstance(om_resp, dict) or not str(om_resp.get("accessToken") or "").strip():
            with self._lock:
                self._login_failures.setdefault(email_l, []).append(time.time())
            return {"status_code": 401, "error": "Email hoặc mật khẩu OpenMetadata không đúng."}

        with self._lock:
            self._login_failures.pop(email_l, None)

        matched_uid = self.iam.users_by_lookup.get(email_l)
        if not matched_uid:
            try:
                with self._om_sync_lock, self._lock:
                    self.iam.sync_if_stale(force=True, include_lineage=False)
                    self._refresh_fixture_from_rest_catalog()
            except Exception:
                pass
            matched_uid = self.iam.users_by_lookup.get(email_l)

        if not matched_uid:
            return {"status_code": 403, "error": "Tài khoản chưa được đồng bộ hoặc ánh xạ trong OpenMetadata (từ chối mặc định)."}

        user = self.iam.users_by_id.get(matched_uid)
        if not user or matched_uid in self.iam.revoked_user_ids or not user.get("active"):
            return {"status_code": 403, "error": f"Tài khoản {matched_uid} đã bị thu hồi quyền hoặc ngừng hoạt động."}
        if user.get("role") == "NoAccess" or not user.get("permissions"):
            return {"status_code": 403, "error": f"Tài khoản {matched_uid} chưa được ánh xạ vai trò EW hợp lệ."}

        secret = self.iam.oidc_verifier._get_secret()
        if not secret:
            return {"status_code": 500, "error": "Máy chủ chưa cấu hình khóa ký phiên (DQ_OIDC_HS256_SECRET)."}

        iat = int(time.time())
        ttl = 8 * 3600
        claims = {
            "sub": email_l,
            "email": email_l,
            "preferred_username": user["user_id"],
            "iat": iat,
            "exp": iat + ttl,
            "jti": str(uuid.uuid4()),
            "ew_om_view": self.iam.adapter.fetch_own_table_view_access(str(om_resp["accessToken"])),
        }
        if self.iam.oidc_verifier.issuer:
            claims["iss"] = self.iam.oidc_verifier.issuer
        if self.iam.oidc_verifier.audience:
            claims["aud"] = self.iam.oidc_verifier.audience
        tok = rest_iam_mod.issue_hs256_jwt(claims, secret)

        with self._lock:
            self._audit(
                user["user_id"], user["role"], "auth_login", "session", user["user_id"], "all",
                None, "OPENMETADATA_BASIC_AUTH", "Đăng nhập bằng tài khoản OpenMetadata",
            )
            self.con.commit()

        return {
            "status_code": 200,
            "token": tok,
            "expires_in": ttl,
            "user": {
                "user_id": user["user_id"],
                "display_name": user["display_name"],
                "email": user.get("email", email_l),
                "role": user["role"],
                "domains": user.get("domains", []),
                "permissions": user.get("permissions", []),
            },
        }

    def logout_session(self, session_id):
        """Thu hồi tức thời phiên làm việc hiện tại (jti)."""
        sid = str(session_id or "").strip()
        if isinstance(self.iam, rest_iam_mod.OpenMetadataRestIamCatalog) and sid and self.iam.oidc_verifier is not None:
            try:
                claims = self.iam.oidc_verifier.verify(sid)
                jti = str(claims.get("jti") or "").strip()
                if jti:
                    self.iam.revoke_token(jti)
            except Exception:
                pass
        # Phiên thử nghiệm là mã cố định dùng chung: thu hồi sẽ khóa tài khoản đó với mọi người tới khi khởi động lại.
        return {"status_code": 200, "ok": True}

    def _access_notice(self, user):
        """ISSUE-01: nói rõ vì sao danh sách trống thay vì hiện như không có dữ liệu."""
        if not self.production_mode or user.get("om_permissions_verified"):
            return None
        why = {
            "conditional": "OpenMetadata cấp quyền xem bảng kèm điều kiện, hệ thống chưa kiểm được điều kiện đó.",
            "deny": "OpenMetadata không cấp quyền xem bảng cho tài khoản này.",
            "unavailable": "OpenMetadata chưa trả lời khi hệ thống hỏi quyền xem bảng.",
        }.get(user.get("om_view_access"), "Phiên này chưa được xác minh quyền xem bảng với OpenMetadata.")
        return {
            "reason_code": "UNVERIFIED_OM_USER_PERMISSIONS",
            "message": f"Danh sách bảng, giám sát và sự cố đang bị ẩn. {why}",
            "next_step": "Đăng xuất rồi đăng nhập lại bằng email và mật khẩu OpenMetadata. Nếu vẫn bị ẩn, nhờ quản trị OpenMetadata kiểm tra quyền ViewAll trên bảng.",
        }

    def get_bootstrap(self, session_id):
        ident = self.iam.list_demo_identities()
        user = self.iam.resolve_session(session_id)
        if not user:
            return {"status_code": 401, "error": "Phiên làm việc không hợp lệ", "demo": ident}
        nav = self.iam.get_navigation_for_user(user)
        return {
            "status_code": 200,
            "access_notice": self._access_notice(user),
            "user": user,
            "navigation": nav,
            "demo": ident,
            "domains": list(self.iam.domains_by_id.values()),
            "teams": list(self.iam.teams_by_id.values()),
            "system_info": self.system_info,
        }

    # ==========================================================
    # API 2: My Workspace (Agent 4A)
    # ==========================================================
    def get_my_workspace(self, session_id, *, scope="all", search="", priority="", status="", page=1, page_size=10):
        auth = self.iam.authorize(session_id, "view_workspace")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        user = auth["user"]
        with self._lock:
            all_inc = self._scoped_incidents(user)
            open_inc = [i for i in all_inc if i["incident_status"] != "RESOLVED"]
            my_inc = [i for i in open_inc if i["assignee_id"] == user["user_id"] or i["owner_id"] == user["user_id"]]
            team_inc = [i for i in open_inc if i["team_id"] in set(user["teams"]) or "*" in user["domains"]]
            pending_plans = [
                dict(r) for r in self.con.execute("SELECT * FROM spm05_plan WHERE state='PENDING_APPROVAL'").fetchall()
                if ("approve_plan" in user["permissions"] and user["user_id"] not in self._plan_authors(r))
                and self._pdp_allow(
                    user,
                    asset_id=(dict(r).get("asset_id") or (self.fixture["assets"].get(r["asset_fqn"]) or {}).get("asset_id")),
                    domain=r["domain"],
                    action="approve_plan",
                )["allowed"]
            ]

            base_list = my_inc if scope == "mine" else (team_inc if scope == "team" else open_inc)
            filtered = []
            q = (search or "").strip().lower()
            for i in base_list:
                if priority and i["priority"] != priority:
                    continue
                if status and i["incident_status"] != status:
                    continue
                if q and q not in (i["title"] + " " + i["asset_fqn"] + " " + i["incident_id"] + " " + i["domain"]).lower():
                    continue
                filtered.append(i)

            total = len(filtered)
            p_size = max(1, min(50, int(page_size)))
            p_num = max(1, int(page))
            sliced = filtered[(p_num - 1) * p_size : p_num * p_size]
            name_of = lambda i: (self.iam.users_by_id.get(i) or {}).get("display_name") or (self.iam.teams_by_id.get(i) or {}).get("name") or i
            sliced = [{**i, "assignee_name": name_of(i["assignee_id"])} for i in sliced]
            pending_plans = [{**p, "proposer_name": name_of(p["proposer_id"])} for p in pending_plans]

            kpis = {
                "urgent_p1": sum(1 for i in open_inc if i["priority"] == "P1"),
                "near_or_overdue_sla": sum(1 for i in open_inc if i["overdue"] or i["sla_minutes_left"] <= 30),
                "in_progress": sum(1 for i in open_inc if i["incident_status"] in ("ACKNOWLEDGED", "ASSIGNED", "IN_PROGRESS", "PENDING_RECOVERY")),
                "pending_approvals": len(pending_plans),
            }
            recent_audit = []
            for r in self.con.execute("SELECT * FROM spm05_audit ORDER BY audit_id DESC LIMIT 100").fetchall():
                d_aud = dict(r)
                if d_aud["domain"] == "all":
                    recent_audit.append(d_aud)
                elif d_aud.get("target_type") == "incident":
                    ir = self.con.execute("SELECT asset_id, domain FROM spm05_incident WHERE incident_id=?", (d_aud.get("target_id"),)).fetchone()
                    if ir and self._pdp_allow(user, asset_id=ir["asset_id"], domain=ir["domain"], action="view_audit")["allowed"]:
                        recent_audit.append(d_aud)
                elif self._pdp_allow(user, asset_id=None, domain=d_aud["domain"], action="view_audit")["allowed"]:
                    recent_audit.append(d_aud)
                if len(recent_audit) >= 8:
                    break
            return {
                "status_code": 200,
                "kpis": kpis,
                "items": sliced,
                "total": total,
                "page": p_num,
                "page_size": p_size,
                "pending_plans": pending_plans,
                "forecasts": self._open_forecasts(user),
                "recent_activity": recent_audit,
                "provenance_summary": self.get_provenance_summary(user),
            }

    # ==========================================================
    # API 2b: Thông báo trong ứng dụng
    # ==========================================================
    NOTIFY_ACTIONS = ("scheduler_incident_created", "sync_engine_incident", "incident_priority_escalated", "sla_escalation", "owner_inactive_rerouted",
                      "claim_incident", "assign_incident", "transfer_team", "remeasure_incident", "manual_close_incident", "repair_rolled_back",
                      "plan_submit", "create_action_plan", "plan_approve", "plan_reject", "scheduler_forecast_breach", "ai_host_requested", "ai_host_decided")

    def get_notifications(self, session_id):
        """Việc người dùng cần biết, đọc từ nhật ký: người nhận lấy theo vai trong sự cố và quyền hiện tại nên không cần bảng riêng."""
        auth = self.iam.authorize(session_id, "view_workspace")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        user, uid = auth["user"], auth["user"]["user_id"]
        perms, teams = set(user["permissions"]), set(user["teams"])
        name_of = lambda i: (self.iam.users_by_id.get(i) or {}).get("display_name") or (self.iam.teams_by_id.get(i) or {}).get("name") or i
        with self._lock:
            row = self.con.execute("SELECT v FROM spm05_meta WHERE k=?", (f"notif_seen:{uid}",)).fetchone()
            seen, incs, items = int(row["v"]) if row else 0, {}, []

            def incident(iid):
                if iid not in incs:
                    r = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (iid,)).fetchone()
                    i = self._row_to_incident(r) if r else None
                    incs[iid] = i if i and self._pdp_allow(user, asset_id=i.get("asset_id"), domain=i["domain"], action="view_incidents")["allowed"] else None
                return incs[iid]

            # ponytail: đọc 500 dòng nhật ký gần nhất mỗi lần, thêm bảng thông báo riêng khi số người dùng làm chậm
            acts = (*self.NOTIFY_ACTIONS, *self.RUN_RESULT_VI)
            marks = ",".join("?" * len(acts))
            for r in self.con.execute(f"SELECT * FROM spm05_audit WHERE action IN ({marks}) ORDER BY audit_id DESC LIMIT 500", acts).fetchall():
                act, tid, after = r["action"], r["target_id"], r["after_state"]
                if r["actor_id"] == uid or len(items) >= 30:
                    continue
                who, text, plan = name_of(r["actor_id"]), "", None
                if r["target_type"] == "monitor":
                    m = self.con.execute("SELECT asset_fqn, owner_id, team_id, asset_id, domain FROM spm05_monitor WHERE monitor_id=?", (tid,)).fetchone()
                    to = self.scheduler._resolve_owner_routing(m["asset_fqn"], m["domain"], m["owner_id"], m["team_id"], asset_id=m["asset_id"]) if m else {}  # cùng cách chọn người nhận với sự cố
                    if m and (uid in (to["owner_id"], to["assignee_id"]) or to["team_id"] in teams or "manage_governance" in perms) and self._pdp_allow(user, asset_id=m["asset_id"], domain=m["domain"], action="view_monitors")["allowed"]:
                        items.append({"id": r["audit_id"], "at": r["recorded_at"], "kind": "forecast", "text": "Sắp vượt ngưỡng", "detail": r["detail"], "monitor_id": tid})
                    continue
                if r["target_type"] == "ai_host_request":
                    if (act == "ai_host_requested" and "manage_governance" in perms) or (act == "ai_host_decided" and r["before_state"] == uid):
                        items.append({"id": r["audit_id"], "at": r["recorded_at"], "kind": "approval", "text": r["detail"], "detail": who, "page": "personal_ai_settings"})
                    continue
                iid = tid
                if r["target_type"] in ("plan", "plan_run"):
                    sql = "SELECT * FROM spm05_plan WHERE plan_id=?" if r["target_type"] == "plan" else "SELECT p.* FROM spm05_plan p JOIN sp18_execution_run r ON r.plan_id=p.plan_id WHERE r.run_id=? AND r.mode='REAL_EXECUTION'"
                    plan = self.con.execute(sql, (tid,)).fetchone()
                    iid = plan["incident_id"] if plan else ""
                inc = incident(iid) if iid else None
                if not inc:
                    continue
                direct = uid in (inc["assignee_id"], inc["owner_id"])
                mine = direct or inc["assignee_id"] in teams or inc["team_id"] in teams or ("manage_governance" in perms and not inc["assignee_id"])
                kind = "incident"
                if plan:
                    kind = "plan"
                    authors = self._plan_authors(plan)
                    if act == "plan_submit" or (act == "create_action_plan" and after == "PENDING_APPROVAL"):
                        if plan["state"] == "PENDING_APPROVAL" and "approve_plan" in perms and uid not in authors and self._pdp_allow(user, asset_id=inc.get("asset_id"), domain=inc["domain"], action="approve_plan")["allowed"]:
                            text, kind = f"{who} gửi phương án chờ bạn duyệt", "approval"
                    elif uid in authors or uid == inc["assignee_id"]:
                        if act in ("plan_approve", "plan_reject"):
                            text = f"{who} {'đã duyệt' if act == 'plan_approve' else 'từ chối'} phương án"
                        elif act in self.RUN_RESULT_VI:
                            text = self.RUN_RESULT_VI[act]
                    if not text and act == "plan_approve" and plan["state"] == "APPROVED" and "execute_plan" in perms and self._pdp_allow(user, asset_id=inc.get("asset_id"), domain=inc["domain"], action="execute_plan")["allowed"]:
                        text, kind = "Phương án đã duyệt, chờ bạn chạy", "approval"
                elif act in ("claim_incident", "assign_incident", "transfer_team"):
                    after = str(after).split("/", 1)[-1]  # nhật ký ghi trạng thái/người nhận
                    if after == uid:
                        text = f"{who} giao cho bạn"
                    elif after in teams:
                        text = f"{who} chuyển cho {name_of(after)}"
                    elif direct:
                        text = f"{who} đã tiếp nhận" if act == "claim_incident" else f"{who} giao cho {name_of(after)}"
                elif mine:
                    text = {"scheduler_incident_created": "Sự cố mới", "sync_engine_incident": "Sự cố mới", "incident_priority_escalated": f"Tăng lên mức {after}", "sla_escalation": "Quá hạn, chuyển cấp",
                            "owner_inactive_rerouted": "Đổi người phụ trách", "remeasure_incident": f"{who} đo lại: {'đạt' if after == 'REMEASURED_PASS' else 'chưa đạt'}",
                            "manual_close_incident": f"{who} đã đóng sự cố", "repair_rolled_back": f"{who} đã hoàn tác lần sửa dữ liệu"}.get(act, "")
                if text:
                    items.append({"id": r["audit_id"], "at": r["recorded_at"], "kind": kind, "priority": inc["priority"], "text": text, "detail": inc["title"], "incident_id": iid, "tab": "ai" if plan else "overview"})
            return {"status_code": 200, "items": [{**i, "unread": i["id"] > seen} for i in items], "unread": sum(1 for i in items if i["id"] > seen)}

    RUN_RESULT_VI = {"sp18_run_completed": "Phương án đã chạy xong, hãy đo lại", "sp18_run_failed": "Phương án chạy không thành công", "sp18_run_unverified": "Phương án chạy xong nhưng chưa xác minh được kết quả",
                     "sp18_run_blocked": "Phương án bị chặn", "sp18_run_needs_reconcile": "Chưa rõ kết quả chạy, cần đối soát", "sp18_run_waiting_manual": "Phương án chờ xác nhận bước thủ công"}

    def mark_notifications_seen(self, session_id, last_id):
        auth = self.iam.authorize(session_id, "view_workspace")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        try:
            val = str(max(0, int(last_id)))
        except (TypeError, ValueError):
            return {"status_code": 400, "error": "Thiếu mã thông báo cuối cùng đã xem."}
        with self._lock:
            self.con.execute("INSERT INTO spm05_meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (f"notif_seen:{auth['user']['user_id']}", val))
            self.con.commit()
        return {"status_code": 200}

    # ==========================================================
    # API 3: Data Health, 9-Status Grid & Asset Detail (Agent 4B)
    # ==========================================================
    def get_data_health(self, session_id, *, domain_filter=""):
        auth = self.iam.authorize(session_id, "view_data_health")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        user = auth["user"]
        with self._lock:
            incs = self._scoped_incidents(user)
            open_by_asset = {}
            for i in incs:
                if i["incident_status"] != "RESOLVED":
                    akey = str(i.get("asset_id") or i["asset_fqn"])
                    open_by_asset.setdefault(akey, []).append(i)

            today = self.clock.now().date()
            days = [(today - timedelta(days=i)).isoformat() for i in reversed(range(1, 15))]
            assets = []
            history = self._observed_asset_history(days[0])
            monitored = {str(r["asset_id"] or r["asset_fqn"]) for r in self.con.execute(
                "SELECT asset_id, asset_fqn FROM spm05_monitor WHERE mode IN ('ACTIVE','SHADOW')").fetchall()} | {x["asset_fqn"] for x in self.om_tests.items}
            for fqn, a in sorted(self.fixture["assets"].items()):
                a_doms = sp21_mod.extract_domain_set(domains=a.get("domains"), domain=a.get("domain"))
                if domain_filter and domain_filter not in a_doms:
                    continue
                if not self._pdp_allow(user, asset_id=a.get("asset_id"), domains=a_doms, action="view_data_health")["allowed"]:
                    continue
                a_key = str(a.get("asset_id") or fqn)
                a_incs = open_by_asset.get(a_key, [])
                cells = [self._health_cell(a_key, d, history, asset_fqn=fqn) for d in days]
                # Daily status is a measured run result, independent of incident closure.
                st = cells[-1]["status"]
                assets.append({**{k: v for k, v in a.items() if k != "column_details"}, "status": st, "monitored": bool({a_key, fqn} & monitored),
                    "open_incident_count": len(a_incs),
                    "p1_count": sum(1 for x in a_incs if x["priority"] == "P1"),
                    "data_product": self.iam.domains_by_id.get(a["domain"], {}).get("data_product", ""),
                    "sparkline": [c["observed_value"] for c in cells if c["observed_value"] is not None] if len({mid for ak,_,mid in history if ak == a_key}) == 1 else [],
                })

            # Tổng hợp theo Domain (tỷ lệ thành phần rõ tử/mẫu — không tạo điểm số không công thức!)
            domains_summary = []
            for d_obj in self.iam.domains_by_id.values():
                did = d_obj["id"]
                if not self.iam.domain_in_scope(user, did):
                    continue
                d_assets = [a for a in assets if a["domain"] == did]
                d_open = [i for i in incs if i["domain"] == did and i["incident_status"] != "RESOLVED"]
                evaluated = [a for a in d_assets if a["status"] in ("PASS", "WARN", "FAIL")]
                passing = [a for a in evaluated if a["status"] == "PASS"]
                domains_summary.append({
                    **d_obj,
                    "health_state": self._domain_health_state(d_assets, d_open),
                    "asset_count": len(d_assets),
                    "monitored_count": sum(1 for a in d_assets if a["monitored"]),
                    "evaluated_count": len(evaluated),
                    "pass_count": len(passing),
                    "fail_count": sum(1 for a in d_assets if a["status"] == "FAIL"),
                    "warn_count": sum(1 for a in d_assets if a["status"] == "WARN"),
                    "insufficient_count": sum(1 for a in d_assets if a["status"] == "INSUFFICIENT_DATA"),
                    "not_evaluated_count": sum(1 for a in d_assets if a["status"] == "NOT_EVALUATED"),
                    "pass_ratio_pct": round(100.0 * len(passing) / len(evaluated), 1) if evaluated else None,
                    "formula_note": "Tỷ lệ đạt = pass_count / evaluated_count (không tính NOT_EVALUATED vào mẫu số PASS)",
                    "open_incidents": len(d_open),
                    "p1_incidents": sum(1 for i in d_open if i["priority"] == "P1"),
                })

            # Incident counts and actual measurement status have different semantics.
            dim_summary = []
            scoped_keys = {str(a.get("asset_id") or a["fqn"]) for a in assets}
            for code in op_sum.ALL_16_DQ_DIMENSIONS:
                d_incs = [i for i in incs if i["dq_code"] == code and i["incident_status"] != "RESOLVED"]
                states = [v["status"] for (akey, period, _), v in history.items()
                          if akey in scoped_keys and period == days[-1] and v["dq_code"] == code]
                dim_summary.append({"dq_code":code, "open_count":len(d_incs),
                    "p1_count":sum(1 for i in d_incs if i["priority"]=="P1"),
                    "status":self._aggregate_health_status(states)})

            grid_dates = days
            grid_rows = [{"asset_id": a.get("asset_id"), "asset_fqn": a["fqn"], "name": a["name"], "domain": a["domain"], "tier": a["tier"],
                          "cells": [self._health_cell(str(a.get("asset_id") or a["fqn"]), d, history, asset_fqn=a["fqn"]) for d in days]} for a in assets[:16]]

            return {
                "status_code": 200,
                "domains": domains_summary,
                "assets": assets,
                "dimensions": dim_summary,
                "pipelines": [
                    {**p, "om_url": f"{self.om_link_base()}/pipeline/{urllib.parse.quote(str(p.get('fqn') or ''), safe='')}" if self.om_link_base() else ""} for p in self.fixture["pipelines"]
                    if self._pdp_allow(user, asset_id=p.get("asset_id") or p.get("fqn"), domain=p["domain"], action="view_data_health", asset_type="pipeline")["allowed"]
                ],
                "grid": {"dates": grid_dates, "rows": grid_rows},
            }

    def _domain_health_state(self, assets, open_incidents):
        """ISSUE-35: "Ổn định" chỉ khi mọi bảng đã đo và đều đạt; thiếu dữ liệu thì nói rõ thiếu ở bước nào."""
        has = {a["status"] for a in assets}
        if any(i["priority"] == "P1" for i in open_incidents):
            return "URGENT"
        if "FAIL" in has:
            return "FAILING"
        if "WARN" in has or open_incidents:
            return "ATTENTION"
        if not assets:
            return "NOT_SYNCED" if getattr(self.iam, "last_synced_at", True) is None else "NO_ASSETS"
        if not any(a["monitored"] for a in assets):
            return "NOT_MONITORED"
        if "PASS" not in has:
            return ("LEARNING" if "INSUFFICIENT_DATA" in has else "CANNOT_CHECK" if "UNKNOWN" in has
                    else "TRIAL" if "SHADOW" in has else "NOT_EVALUATED")
        return "STABLE" if has == {"PASS"} else "PARTIAL"

    def get_sync_status(self, session_id):
        auth = self.iam.authorize(session_id, "view_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        with self._lock:
            return {"status_code": 200, **self._sync_status(auth["user"])}

    def _sync_status(self, user):
        """ISSUE-36: ba lớp cùng đọc OpenMetadata nhưng lưu riêng; nêu lớp nào thiếu và bảng rơi ở bước nào."""
        iso = lambda ts: datetime.fromtimestamp(ts, TZ_VN).isoformat(timespec="seconds") if ts else None
        live = isinstance(self.iam, rest_iam_mod.OpenMetadataRestIamCatalog)
        synced = getattr(self.iam, "last_synced_at", None)
        run_state = "OK" if synced else "MISSING" if live else "DEMO"
        assets = list(self.fixture["assets"].values())
        snap = self.sp21.catalog.active_snapshot()
        last = self.con.execute("SELECT status, error_detail, started_at FROM sp21_om_sync_snapshot ORDER BY started_at DESC LIMIT 1").fetchone()
        failed = bool(last and last["status"] == "FAILED")
        expired = bool(snap and snap["expires_at_ms"] and snap["expires_at_ms"] < self.clock.now_ms())
        org = dict((snap or {}).get("counts") or {})
        if snap:  # đồng bộ tăng dần chỉ đếm phần thay đổi, nên đếm lại bảng đang có
            org["tables"] = int(self.con.execute(
                "SELECT COUNT(*) FROM sp21_om_asset_catalog WHERE om_instance=? AND om_entity_type='table' AND catalog_status='ACTIVE'",
                (snap["om_instance"],)).fetchone()[0])
        layers = [
            {"code": "identity", "state": run_state, "synced_at": iso(synced), "counts": {
                "users": len(self.iam.users_by_id), "teams": len(self.iam.teams_by_id), "domains": len(self.iam.domains_by_id),
                "roles": len({r for u in self.iam.users_by_id.values() for r in (u.get("om_roles") or [u.get("role")]) if r})}},
            {"code": "catalog", "state": run_state, "synced_at": iso(synced), "counts": {
                "tables": len(assets), "pipelines": len(self.fixture.get("pipelines") or []), "dashboards": len(self.fixture.get("dashboards") or [])}},
            {"code": "org_snapshot", "state": "FAILED" if failed else "EXPIRED" if expired else "OK" if snap else "MISSING" if live else "DEMO",
             "synced_at": (snap or {}).get("published_at"), "counts": org,
             "error": last["error_detail"] if failed else ""},
        ]
        issues = [x["code"] for x in layers if x["state"] not in ("OK", "DEMO")]
        if live and snap and any(org.get(k) != v for x in layers[:2] for k, v in x["counts"].items() if k in ("users", "teams", "tables")):
            issues.append("count_mismatch")

        mapped = {m["fqn"] for m in self.sp17_sources.list_mappings_for_user(user) if m["status"] != "ROLLED_BACK" and m.get("conn_id")}
        mons = {str(r["asset_id"] or r["asset_fqn"]): None for r in self.con.execute("SELECT asset_id, asset_fqn FROM spm05_monitor WHERE mode IN ('ACTIVE','SHADOW')").fetchall()}
        since = (self.clock.now().date() - timedelta(days=14)).isoformat()
        measured = {k[0] for k, v in self._observed_asset_history(since).items() if v["measured"]}
        hidden, seen = {}, []
        for a in assets:
            doms = sp21_mod.extract_domain_set(domains=a.get("domains"), domain=a.get("domain"))
            d = self._pdp_allow(user, asset_id=a.get("asset_id"), domains=doms, action="view_data_health")
            if d["allowed"]:
                seen.append({str(a.get("asset_id")), a["fqn"]})
            else:
                why = d["reason_vi"] if doms else "Bảng chưa được gán miền trong OpenMetadata."
                hidden[why] = hidden.get(why, 0) + 1
        return {
            "consistent": not issues, "issues": issues, "layers": layers,
            "tables": {"received": len(assets), "visible": len(seen), "mapped": sum(1 for k in seen if k & mapped),
                       "monitored": sum(1 for k in seen if k & mons.keys()), "measured": sum(1 for k in seen if k & measured)},
            "hidden_reasons": [{"reason": k, "count": v} for k, v in sorted(hidden.items(), key=lambda x: -x[1])],
        }

    @staticmethod
    def _aggregate_health_status(states):
        # A period with any known failed monitor is not healthy.
        for status in ("FAIL", "WARN", "INSUFFICIENT_DATA", "UNKNOWN", "MAINTENANCE", "SHADOW", "SKIP", "NOT_EVALUATED"):
            if status in states:
                return status
        return "PASS" if states and all(v == "PASS" for v in states) else "NOT_EVALUATED"

    def _observed_asset_history(self, start_date):
        history = {}
        rows = self.con.execute(
            "SELECT m.asset_id, m.asset_fqn, m.monitor_id, m.config_json, r.observed_for, r.status, r.trigger_type, r.details_json "
            "FROM sp07_scheduler_run r JOIN spm05_monitor m ON r.monitor_id=m.monitor_id "
            "WHERE r.observed_for>=? AND r.finished_at IS NOT NULL ORDER BY r.finished_at, r.run_id",
            (start_date,))
        for row in rows:
            cfg = json.loads(row["config_json"] or "{}")
            details = json.loads(row["details_json"] or "{}")
            col = details.get("collected") or {}
            ev = details.get("evaluated") or {}
            # F-104: Key measurement history strictly by stable asset_id (fallback to asset_fqn ONLY for legacy monitors without asset_id).
            asset_key = str(row["asset_id"] or row["asset_fqn"])
            status = str(row["status"])
            if status.startswith("ALERT_"):
                status = status[6:]
            elif status.startswith("SHADOW_"):
                status = status[7:] if row["trigger_type"] == "history" else "SHADOW"  # kỳ đo bù hiện đúng kết quả đo
            elif status == "SUPPRESSED_MAINTENANCE":
                status = "MAINTENANCE"
            elif status.startswith("SKIPPED") or status == "WAITING_SETTLE":
                # A scheduling/idempotency skip cannot replace an existing measurement.
                key = (asset_key, row["observed_for"], row["monitor_id"])
                if key in history:
                    continue
                status = "SKIP"
            elif status not in ("PASS", "WARN", "FAIL", "INSUFFICIENT_DATA"):
                status = "UNKNOWN"
            # Do not show synthetic lab observations as verified live metrics.
            if not cfg.get("conn_id") and status in ("PASS", "WARN", "FAIL"):
                status = "UNKNOWN"
            history[(asset_key, row["observed_for"], row["monitor_id"])] = {
                "status":status, "observed_value": col.get("observed_value") if cfg.get("conn_id") and col.get("ok") else None,
                "measured": bool(cfg.get("conn_id") and col.get("ok") and col.get("observed_value") is not None),
                "metric":cfg.get("metric"), "dq_code":col.get("dq_code") or cfg.get("dq_code"),
                "asset_fqn": row["asset_fqn"],
            }
        return history

    def _health_cell(self, asset_key, period, history, *, asset_fqn=None):
        vals = [v for (asset, day, _), v in history.items() if asset == asset_key and day == period]
        status = self._aggregate_health_status([v["status"] for v in vals])
        label_fqn = asset_fqn or asset_key
        return {"date":period, "asset_fqn":label_fqn, "asset_id":asset_key, "status":status,
                "observed_value": vals[0]["observed_value"] if len(vals) == 1 else None,
                "detail":f"{label_fqn} kỳ {period}: {status} ({len(vals)} giám sát đã đo)"}

    def get_asset_detail(self, session_id, fqn, *, om_instance=None):
        asset, amb_err = self._resolve_asset_strict(fqn, om_instance=om_instance)
        if amb_err:
            return amb_err
        if not asset:
            return {"status_code": 404, "error": f"Không tìm thấy tài sản {fqn}"}
        eff_fqn = str(asset.get("fqn") or fqn)
        eff_aid = asset.get("asset_id")
        eff_inst = asset.get("om_instance") or om_instance
        eff_doms = sp21_mod.extract_domain_set(domains=asset.get("domains"), domain=asset.get("primary_domain") or asset.get("domain"))
        # F-105: Authorize action without truncating to primary_domain; enforce ALL domains in PDP.
        auth = self.iam.authorize(session_id, "view_asset")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        pdp_dec = self._pdp_allow(auth["user"], asset_id=eff_aid, domains=eff_doms, om_instance=eff_inst, action="view_asset", asset_type=asset.get("asset_type", "table"))
        if not pdp_dec["allowed"]:
            return {"status_code": pdp_dec["http_status"], "error_code": pdp_dec["reason_code"], "error": pdp_dec["reason_vi"]}
        with self._lock:
            ups_raw, _ = self.lineage.traverse_upstream(eff_fqn)
            dns_raw, _ = self.lineage.traverse_downstream(eff_fqn)
            ups, _ = self.sp21.pdp.filter_lineage_graph(auth["user"], ups_raw, [], om_instance=eff_inst)
            dns, _ = self.sp21.pdp.filter_lineage_graph(auth["user"], dns_raw, [], om_instance=eff_inst)
            dashboards = [d for d in dns if self.fixture["assets"].get(d, {}).get("asset_type") == "dashboard"]
            # F-104: Bind incidents and monitors STRICTLY by stable asset_id (NEVER OR asset_fqn!).
            if eff_aid:
                inc_rows = self.con.execute("SELECT * FROM spm05_incident WHERE asset_id=? ORDER BY detected_at DESC", (str(eff_aid),)).fetchall()
                mon_rows = self.con.execute("SELECT * FROM spm05_monitor WHERE asset_id=?", (str(eff_aid),)).fetchall()
            else:
                inc_rows = self.con.execute("SELECT * FROM spm05_incident WHERE asset_id IS NULL AND asset_fqn=? ORDER BY detected_at DESC", (eff_fqn,)).fetchall()
                mon_rows = self.con.execute("SELECT * FROM spm05_monitor WHERE asset_id IS NULL AND asset_fqn=?", (eff_fqn,)).fetchall()
            incs = [
                inc_i for r in inc_rows
                for inc_i in [self._row_to_incident(r)]
                if self._pdp_allow(auth["user"], asset_id=inc_i.get("asset_id"), domains=eff_doms or [inc_i["domain"]], om_instance=eff_inst, action="view_incidents")["allowed"]
            ]
            mons = [
                dict(r) for r in mon_rows
                if self._pdp_allow(auth["user"], asset_id=(r["asset_id"] or eff_aid), domains=eff_doms or [r["domain"]], om_instance=eff_inst, action="view_monitors")["allowed"]
            ]
            today = self.clock.now().date()
            days = [(today-timedelta(days=i)).isoformat() for i in reversed(range(90))]
            history = self._observed_asset_history(days[0])
            hist_key = str(eff_aid or eff_fqn)
            history_90d = [{"date": d, "value": cell["observed_value"], "status": cell["status"]}
                          for d in days for cell in [self._health_cell(hist_key, d, history, asset_fqn=eff_fqn)]
                          if cell["observed_value"] is not None] if len({mid for ak,_,mid in history if ak == hist_key}) == 1 else []
            last = self._last_runs()
            open_of = {i["monitor_id"]: i["incident_id"] for i in incs if i["incident_status"] != "RESOLVED"}
            for m in mons:
                m["last_run"], m["open_incident_id"] = last.get(m["monitor_id"]), open_of.get(m["monitor_id"])
                m["trend"] = [{"date": d, "value": h["observed_value"], "status": h["status"]} for d in days[-30:]
                              for h in [history.get((hist_key, d, m["monitor_id"]))] if h and h["observed_value"] is not None]
            known = self.fixture["assets"].get(eff_fqn) or {}
            asset = {**asset, **{k: known[k] for k in ("description", "column_details", "tags", "tier_known", "tier", "team_id", "source", "conn_id", "schema_name", "table_name") if known.get(k) is not None}}
            name_of = lambda i: (self.iam.users_by_id.get(i) or {}).get("display_name") or (self.iam.teams_by_id.get(i) or {}).get("name") or i
            asset["owner_names"] = [name_of(o) for o in known.get("owners") or asset.get("owners") or []]
            busy = {}
            for i in self._scoped_incidents(auth["user"]):
                if i["incident_status"] != "RESOLVED":
                    busy.setdefault(i["asset_fqn"], []).append(i["incident_id"])
            info = {f: {"name": a.get("name"), "domain": a.get("domain"), "type": a.get("type"), "incidents": busy.get(f, [])} for f in [*ups, *dns] for a in [self.fixture["assets"].get(f) or {}]}
            link = self.sp17_sources.get_mapping_by_fqn(eff_fqn)
            owner_info = self.lineage.resolve_owner(eff_fqn, self._revoked())
            deep_links = gw_mod.build_om_deep_links(
                asset_fqn=eff_fqn,
                om_base_url=self.om_link_base(),
                om_version=self.om_version,
                ew_base_url=self.ew_base_url,
            )
            return {
                "status_code": 200,
                "asset": asset,
                "owner_resolution": owner_info,
                "upstreams": ups,
                "jobs": self._jobs_feeding(eff_fqn, ups),
                "downstreams": dns,
                "impacted_dashboards": dashboards,
                "assets_info": info,
                "linked": bool(link and link.get("conn_id")),
                "om_tests": [x for x in self._om_tests_in_scope(auth["user"]) if x["asset_fqn"] == eff_fqn],
                "monitors": mons,
                "incidents": incs,
                "history_90d": history_90d,
                "deep_links": deep_links,
                "openmetadata_ref": {
                    "fqn": eff_fqn,
                    "uuid": asset["asset_id"],
                    "status": deep_links["ew_to_om"]["link_status"],
                    "table_url": deep_links["ew_to_om"]["table_url"],
                    "lineage_url": deep_links["ew_to_om"]["lineage_url"],
                    "om_version": self.om_version,
                },
            }

    # ==========================================================
    # API 4: Incident Center, Detail & Full Workflow (Agent 5)
    # ==========================================================
    def list_incidents(self, session_id, *, bucket="all", search="", priority=""):
        auth = self.iam.authorize(session_id, "view_incidents")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        with self._lock:
            items = self._scoped_incidents(auth["user"])
            q = (search or "").strip().lower()
            out = []
            for i in items:
                if bucket == "root" and not i["is_root"]:
                    continue
                if bucket == "impacted" and i["is_root"]:
                    continue
                if bucket == "overdue" and not (i["overdue"] and i["incident_status"] != "RESOLVED"):
                    continue
                if bucket == "pending_recovery" and i["incident_status"] != "PENDING_RECOVERY":
                    continue
                if bucket == "closed" and i["incident_status"] != "RESOLVED":
                    continue
                if bucket == "open" and i["incident_status"] == "RESOLVED":
                    continue
                if priority and i["priority"] != priority:
                    continue
                if q and q not in (i["title"] + " " + i["asset_fqn"] + " " + i["incident_id"] + " " + i["dq_dimension"]).lower():
                    continue
                out.append(i)
            return {
                "status_code": 200,
                "incidents": out,
                "total": len(out),
                "provenance_summary": self.get_provenance_summary(auth["user"]),
            }

    def get_incident_detail(self, session_id, incident_id):
        with self._lock:
            row = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy sự cố {incident_id}"}
            inc = self._row_to_incident(row)
            auth = self.iam.authorize(session_id, "view_incidents", domain=inc["domain"])
            if not auth["allowed"]:
                self._audit(auth["user"]["user_id"] if auth["user"] else "anonymous",
                            auth["user"]["role"] if auth["user"] else "Unknown",
                            "access_denied_incident", "incident", incident_id, inc["domain"],
                            None, "DENIED_403", auth["reason"])
                self.con.commit()
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            pdp_inc = self._pdp_allow(auth["user"], asset_id=inc.get("asset_id"), domain=inc["domain"], action="view_incidents")
            if not pdp_inc["allowed"]:
                self._audit(auth["user"]["user_id"], auth["user"]["role"],
                            "access_denied_incident_pdp", "incident", incident_id, inc["domain"],
                            None, pdp_inc["reason_code"], pdp_inc["reason_vi"])
                self.con.commit()
                return {"status_code": pdp_inc["http_status"], "error_code": pdp_inc["reason_code"], "error": pdp_inc["reason_vi"]}
            user = auth["user"]
            plans = [dict(r) for r in self.con.execute("SELECT * FROM spm05_plan WHERE incident_id=? ORDER BY created_at DESC", (incident_id,)).fetchall()]
            for pl in plans:
                pl["steps"] = json.loads(pl.pop("steps_json") or "[]")
                pl["evidence_refs"] = json.loads(pl.pop("evidence_refs_json") or "[]")
                sim = pl.pop("simulation_result_json")
                pl["simulation_result"] = json.loads(sim) if sim else None
                rev = self.sp18_plans.get_latest_revision(pl["plan_id"])
                if rev:
                    pl["version"] = rev["version"]
                    pl["canonical_hash"] = rev.get("canonical_hash")
                    pl["approved_hash"] = rev.get("approved_hash")
                    pl["approved_version"] = rev.get("approved_version")
                    pl["approved_at"] = rev.get("approved_at")
                    pl["source_kind"] = rev.get("source_kind") or "MANUAL"
                    pl["source_message_id"] = rev.get("source_message_id")
                    pl["stop_conditions"] = rev.get("stop_conditions") or ""
                    pl["steps"] = rev.get("steps") or pl["steps"]
            ai_hist = [dict(r) for r in self.con.execute("SELECT * FROM spm05_ai_session WHERE incident_id=? ORDER BY created_at DESC", (incident_id,)).fetchall()]
            for ah in ai_hist:
                ah["response"] = json.loads(ah.pop("response_json") or "{}")
            audit = [dict(r) for r in self.con.execute("SELECT * FROM spm05_audit WHERE target_id=? ORDER BY audit_id DESC LIMIT 30", (incident_id,)).fetchall()]
            ups_raw, _ = self.lineage.traverse_upstream(inc["asset_fqn"])
            ups, _ = self.sp21.pdp.filter_lineage_graph(user, ups_raw, [])
            history_pts = self._build_incident_chart(inc)

            # Xác định hành động hợp lệ theo quyền & trạng thái hiện tại
            perms = set(user["permissions"])
            is_open = inc["incident_status"] != "RESOLVED"
            allowed_actions = {
                "claim": is_open and ("claim_incident" in perms),
                "assign": is_open and ("assign_incident" in perms),
                "ai_diagnose": ("use_ai_advisor" in perms),
                "propose_plan": is_open and ("propose_plan" in perms),
                "approve_plan": is_open and ("approve_plan" in perms),
                "remeasure": is_open and bool({"remeasure_incident", "verify_recovery"} & perms),
                "execute_plan": is_open and ("execute_plan" in perms),
                "rollback_repair": "execute_plan" in perms,
                "close": is_open and ("close_incident" in perms),
            }
            assignable_users = [
                {"user_id": u["user_id"], "display_name": u["display_name"], "role": u["role"], "teams": u["teams"]}
                for u in self.iam.users_by_id.values()
                if u["active"] and self.iam.domain_in_scope(u, inc["domain"]) and u["role"] in ("Data Engineer", "Data Steward", "Data Owner", "Data Platform Ops")
            ]
            # Tạo OperatorIncidentSummary chuẩn SP-M04 (đảm bảo không PII/raw row)
            summary = op_sum.build_operator_incident_summary(
                incident_id=inc["incident_id"],
                business_domain=inc["domain"],
                asset=inc["asset_fqn"],
                dq_dimension=inc["dq_dimension"],
                title=inc["title"],
                priority=inc["priority"],
                observed_value=inc["observed_value"],
                expected_range=inc["expected_range"],
                deviation_pct=inc["deviation_pct"],
                confidence=inc["confidence"],
                detection_type=inc["detection_type"],
                business_impact=[d["name"] for d in inc["downstreams"][:4]],
                root_cause_candidates=inc["root_causes"],
                responsible_team=inc["team_id"] or "unassigned_owner_escalation",
                suggested_actions=["Xác minh nguồn dữ liệu gốc", "Đề xuất & duyệt phương án", "Đo lại và xác nhận downstream"],
                recovery_conditions=["Đo lại đạt PASS", "100% downstream xác nhận phục hồi"],
                openmetadata_refs={"asset_fqn": inc["asset_fqn"], "sync_status": inc["om_sync_status"]},
                # SP-14: Giữ fingerprint và snapshot nội bộ cho đo lại, không gửi sang bản tóm tắt.
                evidence=[{key: val for key, val in inc["original_evidence"].items()
                           if key in ("evidence_id", "status", "observed_value", "expected_range", "denominator",
                                      "baseline", "observed_for", "partition_date", "measured_at", "detector_version")}],
            )
            deep_links = gw_mod.build_om_deep_links(
                asset_fqn=inc["asset_fqn"],
                incident_id=incident_id,
                om_base_url=self.om_link_base(),
                om_version=self.om_version,
                ew_base_url=self.ew_base_url,
            )
            return {
                "status_code": 200,
                "incident": inc,
                "operator_summary": summary,
                "deep_links": deep_links,
                "chart_points": history_pts,
                "upstreams": ups,
                "jobs": self._jobs_feeding(inc["asset_fqn"], ups),
                "related_incidents": self._related_incidents(user, inc),
                "assets_info": {f: {"name": a.get("name"), "domain": a.get("domain"), "source": a.get("source")} for f in [inc["asset_fqn"], *ups, *(d["fqn"] for d in inc["downstreams"])] for a in [self.fixture["assets"].get(f)] if a},
                "monitor": self._monitor_brief(inc["monitor_id"]),
                "forecast_params": self._forecast_params(),
                "plans": [{**p, "last_run": self.sp18_plans.latest_run(p["plan_id"])} for p in plans],
                "repair_options": self.repair_jobs.for_incident(inc) if perms & {"propose_plan", "approve_plan", "execute_plan"} else [],  # người duyệt phải thấy dữ liệu sẽ đổi ra sao
                "repair_runs": self.repair_jobs.runs_for_incident(incident_id),
                "plan_tools": [{"code": k, "label": v["label_vi"]} for k, v in sp18_mod.ALLOWED_PLAN_TOOLS.items()],
                "ai_history": ai_hist,
                "audit_timeline": audit,
                "allowed_actions": allowed_actions,
                "assignable_users": assignable_users,
                "assignable_teams": [t for t in self.iam.teams_by_id.values() if self.iam.domain_in_scope(user, t["domain"])],
            }

    def _forecast_params(self):
        p = self.config_store.get_section("detector_parameters")["value"]
        return {k: p.get(k, v) for k, v in sp07_mod.FORECAST_DEFAULTS.items()}

    def _monitor_brief(self, monitor_id):
        r = self.con.execute("SELECT monitor_id, name_vi, mode FROM spm05_monitor WHERE monitor_id=?", (monitor_id,)).fetchone()
        return dict(r) if r else None

    def _build_incident_chart(self, inc):
        # Do not generate a historical chart from expected ranges.
        evidence = inc.get("original_evidence") or {}
        period = evidence.get("observed_for") or evidence.get("partition_date")
        points = {}
        same = next((k for k in ("baseline_fingerprint", "series_key") if evidence.get(k)), None)  # chỉ nối các kỳ đo cùng cấu hình
        if period and evidence.get("conn_id") and same:
            for row in self.con.execute(
                "SELECT observed_for, details_json FROM sp07_scheduler_run "
                "WHERE monitor_id=? AND observed_for<=? AND finished_at IS NOT NULL "
                "ORDER BY observed_for, finished_at, run_id",
                (inc["monitor_id"], period)):
                details = json.loads(row["details_json"])
                c = details.get("collected") or {}
                ev = details.get("evaluated") or {}
                if c.get(same) != evidence[same]:
                    continue
                if c.get("ok") and c.get("observed_value") is not None:
                    points[row["observed_for"]] = {"date": row["observed_for"],
                        "value": c["observed_value"], "status": ev.get("status")}
        if period and evidence.get("observed_value") is not None:
            points[period] = {"date": period, "value": evidence["observed_value"], "status": evidence.get("status")}
        return list(points.values())[-30:]

    def _check_idempotency(self, idem_key):
        if not idem_key:
            return None
        r = self.con.execute("SELECT response_json FROM spm05_idempotency WHERE idem_key=?", (idem_key,)).fetchone()
        return json.loads(r["response_json"]) if r else None

    def _save_idempotency(self, idem_key, resp):
        if idem_key:
            self.con.execute("INSERT INTO spm05_idempotency VALUES(?,?,?) ON CONFLICT(idem_key) DO UPDATE SET response_json=excluded.response_json, created_at=excluded.created_at",
                             (idem_key, json.dumps(resp, ensure_ascii=False), _now_iso()))

    def claim_or_assign_incident(self, session_id, incident_id, *, assignee_id, assignee_type="user", expected_version=None, idempotency_key=None):
        with self._lock:
            row = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy sự cố {incident_id}"}
            inc = self._row_to_incident(row)
            action = "transfer_team" if assignee_type == "team" else ("claim_incident" if assignee_id == (self.iam.resolve_session(session_id) or {}).get("user_id") else "assign_incident")
            auth = self.iam.authorize(session_id, action, domain=inc["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            pdp_asgn = self._pdp_allow(auth["user"], asset_id=inc.get("asset_id"), domain=inc["domain"], action=action)
            if not pdp_asgn["allowed"]:
                return {"status_code": pdp_asgn["http_status"], "error_code": pdp_asgn["reason_code"], "error": pdp_asgn["reason_vi"]}
            cached = self._check_idempotency(idempotency_key)
            if cached:
                return cached
            if expected_version is not None and int(expected_version) != int(inc["version"]):
                return {"status_code": 409, "error": f"Xung đột phiên bản: sự cố đã được người khác cập nhật (hiện tại v{inc['version']}, bạn gửi v{expected_version}). Vui lòng tải lại.", "current_version": inc["version"]}
            ok_asgn, msg = self.iam.can_user_receive_assignment(assignee_id, assignee_type, inc["domain"])
            if not ok_asgn:
                return {"status_code": 403, "error": f"Không thể giao việc: {msg}"}

            new_status = "ACKNOWLEDGED" if (inc["incident_status"] == "NEW" and assignee_id == auth["user"]["user_id"]) else ("ASSIGNED" if inc["incident_status"] == "NEW" else inc["incident_status"])
            # SP-21.5: Tách owner_team_id và oncall_team_id; chuyển nhóm xử lý KHÔNG thay đổi domain, owner_id hay mở rộng quyền.
            new_oncall_team = assignee_id if assignee_type == "team" else (self.iam.users_by_id[assignee_id]["teams"][0] if self.iam.users_by_id[assignee_id]["teams"] else inc["oncall_team_id"])
            new_ver = inc["version"] + 1
            self.con.execute(
                "UPDATE spm05_incident SET incident_status=?, assignment_status='ASSIGNED', assignee_id=?, assignee_type=?, team_id=?, oncall_team_id=?, version=? WHERE incident_id=?",
                (new_status, assignee_id, assignee_type, new_oncall_team, new_oncall_team, new_ver, incident_id),
            )
            self._audit(auth["user"]["user_id"], auth["user"]["role"], action, "incident", incident_id, inc["domain"],
                        f"{inc['incident_status']}/{inc['assignee_id']}", f"{new_status}/{assignee_id}",
                        f"Giao {assignee_type}:{assignee_id} ({msg})")
            resp = {"status_code": 200, "incident": self._row_to_incident(self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone())}
            self._save_idempotency(idempotency_key, resp)
            self.con.commit()
            return resp

    def resolve_deep_link(self, session_id, *, asset_fqn="", asset_id="", om_instance="", incident_id="", source=""):
        """SP-06 / SP-21.2 (F-112): Kiểm tra quyền phía server & từ chối FQN mơ hồ trước khi mở deep link."""
        with self._lock:
            target_domain = None
            target_domains = []
            target_om_instance = str(om_instance or "").strip() or None
            target_view = "my_workspace"
            resolved_fqn = str(asset_fqn or "").strip()
            resolved_aid = str(asset_id or "").strip()
            resolved_inc = str(incident_id or "").strip()

            target_asset_id = None
            if resolved_inc:
                row = self.con.execute("SELECT domain, asset_fqn, asset_id FROM spm05_incident WHERE incident_id=?", (resolved_inc,)).fetchone()
                if not row:
                    return {"status_code": 404, "error": f"Không tìm thấy sự cố {resolved_inc}"}
                target_domain = row["domain"]
                target_domains = [target_domain] if target_domain else []
                target_asset_id = row["asset_id"] or (self.fixture["assets"].get(row["asset_fqn"]) or {}).get("asset_id")
                resolved_fqn = resolved_fqn or row["asset_fqn"]
                parsed_iaid = sp21_mod.parse_canonical_asset_id(target_asset_id)
                if parsed_iaid:
                    target_om_instance = parsed_iaid[0]
                target_view = "incident_detail"
                req_action = "view_incidents"
            elif resolved_aid or resolved_fqn:
                asset, amb_err = self._resolve_asset_strict(resolved_aid or resolved_fqn, om_instance=target_om_instance)
                if amb_err:
                    return amb_err
                if not asset:
                    return {"status_code": 404, "error": f"Không tìm thấy tài sản {resolved_aid or resolved_fqn}"}
                target_domains = sp21_mod.extract_domain_set(domains=asset.get("domains"), domain=asset.get("primary_domain") or asset.get("domain"))
                target_domain = target_domains[0] if target_domains else ""
                target_asset_id = asset.get("asset_id")
                target_om_instance = asset.get("om_instance") or target_om_instance
                resolved_fqn = asset.get("fqn") or resolved_fqn
                target_view = "asset_detail"
                req_action = "view_asset"
            else:
                target_domains = []
                req_action = "view_workspace"

            auth = self.iam.authorize(session_id, req_action, domain=(target_domain if not resolved_fqn else None))
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            if target_asset_id or target_domain:
                pdp_dl = self._pdp_allow(auth["user"], asset_id=target_asset_id, domain=(target_domain if not resolved_fqn else None), domains=(target_domains if resolved_fqn else None), om_instance=target_om_instance, action=req_action)
                if not pdp_dl["allowed"]:
                    return {"status_code": pdp_dl["http_status"], "error_code": pdp_dl["reason_code"], "error": pdp_dl["reason_vi"]}

            links = gw_mod.build_om_deep_links(
                asset_fqn=resolved_fqn,
                incident_id=resolved_inc or None,
                om_base_url=self.om_link_base(),
                om_version=self.om_version,
                ew_base_url=self.ew_base_url,
            )
            return {
                "status_code": 200,
                "source": source or "openmetadata",
                "target_view": target_view,
                "asset_id": target_asset_id,
                "om_instance": target_om_instance,
                "asset_fqn": resolved_fqn,
                "incident_id": resolved_inc or None,
                "deep_links": links,
            }

    def set_demo_source_state(self, session_id, incident_id, scenario):
        """F-72: Cập nhật dữ liệu thật trên CSDL SQLite tổng hợp theo kịch bản kiểm thử (tách biệt khỏi đo lại — F-20)."""
        with self._lock:
            row = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": "Không tìm thấy sự cố"}
            inc = self._row_to_incident(row)
            auth = self.iam.authorize(session_id, "remeasure_incident", domain=inc["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            if scenario not in ("still_failing", "partially_fixed", "fully_fixed_pass", "source_disconnected", "insufficient_samples"):
                return {"status_code": 400, "error": f"Kịch bản nguồn không hợp lệ: {scenario}"}
            # Ghi thay đổi trực tiếp vào bảng SQLite tổng hợp để phép đo lại thực sự truy vấn & chạy Engine!
            self.source_db.apply_scenario(inc["asset_fqn"], scenario)
            self.con.execute("UPDATE spm05_incident SET source_scenario=? WHERE incident_id=?", (scenario, incident_id))
            self._audit(auth["user"]["user_id"], auth["user"]["role"], "set_demo_source_state", "incident", incident_id, inc["domain"],
                        inc["source_scenario"], scenario, f"Cập nhật dữ liệu nguồn SQLite tổng hợp sang {scenario}")
            self.con.commit()
            return {"status_code": 200, "source_scenario": scenario, "source_db": self.source_db.db_path.name}

    def _recovery_policy_for_incident(self, inc: dict) -> dict:
        """Lấy tham số chính sách xác minh phục hồi cấu hình được (không tự chốt Q-59 hoặc TTL chính thức)."""
        sched_cfg = self.config_store.get_section("scheduler_and_maintenance")["value"] if hasattr(self, "config_store") else {}
        pol: dict = {
            "min_sample_size": int(sched_cfg.get("recovery_min_sample_size", 30)),
            "required_stable_periods": int(sched_cfg.get("recovery_required_stable_periods", 1)),
            "now_iso": self.clock.now().isoformat() if getattr(self, "clock", None) is not None else _now_iso(),
        }
        if sched_cfg.get("recovery_evidence_ttl_minutes") is not None:
            pol["evidence_ttl_minutes"] = float(sched_cfg["recovery_evidence_ttl_minutes"])
        if str(inc.get("monitor_id") or "").startswith("OM-"):
            pol["verdict_only"] = True
        # DEC-74 (Q-75): hai trường hợp mốc cập nhật không mới hơn dù dữ liệu đã được sửa thật
        repaired = self.repair_jobs.repaired_at(inc["incident_id"]) if hasattr(self, "repair_jobs") else None
        if repaired:
            pol["data_changed_at"] = repaired
        elif inc.get("dq_code") == "DQ-13":  # mốc của nhóm này là giờ dữ liệu về lớn nhất; sửa bản ghi về trễ làm mốc lùi lại
            pol["data_changed_at"] = (inc.get("original_evidence") or {}).get("measured_at")
        return pol

    @staticmethod
    def _map_recovery_state_to_status(recovery_state: str, inc_status: str) -> tuple[str, str]:
        """Ánh xạ 7 trạng thái verify_incident_recovery sang (recovery_status, incident_status) — KHÔNG BAO GIỜ tự đóng (Q-59)."""
        keep_resolved = inc_status == "RESOLVED"
        if recovery_state == RecoveryState.RECOVERED:
            return "REMEASURED_PASS", ("RESOLVED" if keep_resolved else "PENDING_RECOVERY")
        if recovery_state == RecoveryState.PARTIALLY_RECOVERED:
            return "PARTIAL_RECOVERY", ("RESOLVED" if keep_resolved else "IN_PROGRESS")
        if recovery_state == RecoveryState.PENDING_STABILITY:
            return "PENDING_STABILITY", ("RESOLVED" if keep_resolved else "IN_PROGRESS")
        if recovery_state == RecoveryState.INSUFFICIENT_DATA:
            return "INSUFFICIENT_DATA", ("RESOLVED" if keep_resolved else "IN_PROGRESS")
        if recovery_state == RecoveryState.SOURCE_UNAVAILABLE:
            return "UNVERIFIED_OFFLINE", ("RESOLVED" if keep_resolved else "IN_PROGRESS")
        if recovery_state == RecoveryState.DOWNSTREAM_UNRESOLVED:
            return "ROOT_OK_DOWNSTREAM_FAIL", ("RESOLVED" if keep_resolved else "PENDING_RECOVERY")
        return "FAILED", ("RESOLVED" if keep_resolved else "IN_PROGRESS")

    def _run_remeasure_internal(self, actor_user, incident_id, *, plan_ctx=None, idempotency_key=None, requested_observed_for=None):
        """SP-18.2 (F-97/F-98/F-100): Luồng đo lại dùng chung; từ chối đo lại chéo kỳ (CROSS_PERIOD_REMEASURE_REJECTED)."""
        with self._lock:
            cached = self._check_idempotency(idempotency_key)
            if cached:
                return cached
            row = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy sự cố {incident_id}"}
            inc = self._row_to_incident(row)
            scen = inc["source_scenario"]
            fqn = inc["asset_fqn"]
            orig_ev = inc.get("original_evidence") or {}
            inc_period = str(orig_ev.get("observed_for") or orig_ev.get("partition_date") or orig_ev.get("period") or "").strip()
            req_period = str(requested_observed_for or "").strip()
            if req_period and inc_period and req_period != inc_period:
                self._audit(
                    actor_user["user_id"], actor_user["role"], "remeasure_cross_period_rejected", "incident",
                    incident_id, inc["domain"], inc_period, req_period,
                    f"Từ chối đo lại chéo kỳ: yêu cầu '{req_period}' != kỳ sự cố '{inc_period}'",
                )
                self.con.commit()
                return {
                    "status_code": 400,
                    "error_code": "CROSS_PERIOD_REMEASURE_REJECTED",
                    "incident_observed_for": inc_period,
                    "requested_observed_for": req_period,
                    "error": f"Không hỗ trợ đo lại chéo kỳ: sự cố thuộc kỳ '{inc_period}', không khớp kỳ yêu cầu '{req_period}'.",
                }
            rec_policy = self._recovery_policy_for_incident(inc)
            now_precise = datetime.now(TZ_VN).isoformat(timespec="microseconds")
            link_meta = {"incident_id": incident_id, "monitor_id": inc["monitor_id"]}
            if plan_ctx:
                link_meta.update({k: v for k, v in plan_ctx.items() if v is not None})

            if str(inc["monitor_id"]).startswith("OM-"):
                return self._remeasure_from_om(actor_user, inc, orig_ev, link_meta, rec_policy, idempotency_key)
            if orig_ev.get("conn_id") and orig_ev.get("table_name"):
                conn_rec = self.config_store.get_connection(orig_ev["conn_id"])
                det_params = self.config_store.get_section("detector_parameters")["value"]
                obs_for = str(orig_ev.get("observed_for") or orig_ev.get("partition_date") or "").strip()
                mon_row = self.con.execute("SELECT * FROM spm05_monitor WHERE monitor_id=?", (inc["monitor_id"],)).fetchone()
                mon_dict = dict(mon_row) if mon_row else {"monitor_id": inc["monitor_id"], "asset_fqn": fqn, "alert_code": inc["dq_code"], "dq_code": inc["dq_code"], "tier": inc["tier"], "detector": inc["detection_method"]}
                mon_dict["config"] = json.loads(mon_dict.get("config_json") or "{}") if "config_json" in mon_dict else {"metric": inc["metric"]}
                if not conn_rec:
                    collected = {"ok": False, "status": "UNAVAILABLE", "detail": f"Không tìm thấy kết nối CSDL {orig_ev['conn_id']}", "source": orig_ev["conn_id"], "measured_at": now_precise}
                else:
                    lin_ctx = None
                    if mon_dict.get("dq_code") == "DQ-12":
                        dn_fqns, _ = self.lineage.traverse_downstream(fqn) if fqn in self.fixture["assets"] else ([], [])
                        up_fqns, _ = self.lineage.traverse_upstream(fqn) if fqn in self.fixture["assets"] else ([], [])
                        watch_fqns = list(set([fqn] + list(up_fqns or [])))
                        ph = ",".join(["?"] * len(watch_fqns))
                        r_cnt = self.con.execute(
                            f"SELECT COUNT(*) AS c FROM spm05_incident WHERE asset_fqn IN ({ph}) AND incident_status NOT IN ('RESOLVED','CLOSED') AND incident_id != ?",
                            (*watch_fqns, incident_id),
                        ).fetchone()
                        act_up = int(r_cnt["c"] or 0) if r_cnt else 0
                        rs_m = mon_dict["config"].get("rule_spec") or {}
                        if not self.production_mode and "active_upstream_incidents_override" in rs_m:
                            act_up = int(rs_m["active_upstream_incidents_override"])
                        lin_ctx = {"downstream_count": len(dn_fqns or []), "active_upstream_incidents": act_up}
                    try:
                        run_cfg = self.config_store.monitor_runtime_config(conn_rec, mon_dict["config"].get("schema_name") or "")
                    except ValueError as exc:
                        return {"status_code": 400, "error_code": "CONNECTION_SECRET_UNAVAILABLE", "error": str(exc)}
                    collected = self.config_store.connector.collect_metric_readonly(
                        orig_ev["conn_id"], run_cfg,
                        table=orig_ev["table_name"],
                        column=orig_ev.get("column_name", ""),
                        metric=inc["metric"],
                        observed_for=obs_for,
                        partition_col=mon_dict["config"].get("partition_col") or "observed_for",
                        dq_code=mon_dict.get("dq_code") or inc.get("dq_code"),
                        rule_spec=mon_dict["config"].get("rule_spec"),
                        now_dt=self.clock.now() if getattr(self, "clock", None) else None,
                        lineage_context=lin_ctx,
                    )
                ev = self.scheduler._evaluate_collected_metric(mon_dict, collected, det_params, observed_for=obs_for, baseline_snapshot=orig_ev.get("baseline_snapshot"))
                rem_status = ev["status"]
                rem_ev = {
                    **{k: v for k, v in ev.items() if k != "engine_raw"},
                    **link_meta,
                    "source": collected.get("source"),
                    "conn_id": orig_ev.get("conn_id"),
                    "table_name": orig_ev.get("table_name"),
                    "dialect": collected.get("dialect", "sqlite"),
                    "observed_for": obs_for,
                    "partition_date": obs_for,
                    "measured_at": now_precise,
                    "watermark": collected.get("watermark") or now_precise,
                    "query_sql": collected.get("query_sql"),
                    "stat_status": rem_status,
                    "evidence_id": f"EV-{incident_id}-REM-{uuid.uuid4().hex[:6].upper()}",
                    "provenance": "REAL_COLLECTOR_ENGINE",
                }
                ver = verify_incident_recovery(original_evidence=orig_ev, remeasure_observation=rem_ev, policy=rec_policy)
                rem_ev["recovery_verification"] = ver
                if ver["recovery_state"] == RecoveryState.SOURCE_UNAVAILABLE:
                    self.con.execute("UPDATE spm05_incident SET remeasure_evidence_json=?, recovery_status='UNVERIFIED_OFFLINE', version=version+1 WHERE incident_id=?", (json.dumps(rem_ev, ensure_ascii=False), incident_id))
                    self._audit(actor_user["user_id"], actor_user["role"], "remeasure_failed_503", "incident", incident_id, inc["domain"], inc["recovery_status"], "UNVERIFIED_OFFLINE", rem_ev["detail"])
                    self.con.commit()
                    return {"status_code": 503, "error": "Nguồn dữ liệu mất kết nối hoặc timeout — không thể xác minh phục hồi", "remeasure_evidence": rem_ev}
                rec_status, new_inc_st = self._map_recovery_state_to_status(ver["recovery_state"], inc["incident_status"])
                self.con.execute("UPDATE spm05_incident SET incident_status=?, recovery_status=?, remeasure_evidence_json=?, version=version+1 WHERE incident_id=?", (new_inc_st, rec_status, json.dumps(rem_ev, ensure_ascii=False), incident_id))
                self._audit(actor_user["user_id"], actor_user["role"], "remeasure_incident", "incident", incident_id, inc["domain"], inc["recovery_status"], rec_status, f"Đọc lại nguồn thực {rem_ev['source']}: {rem_status} -> {ver['recovery_state']} ({ver['reason_code']})")
                resp = {"status_code": 200, "remeasure_evidence": rem_ev, "recovery_verification": ver, "incident": self._row_to_incident(self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone())}
                self._save_idempotency(idempotency_key, resp)
                self.con.commit()
                return resp

            if fqn in _SQLITE_BACKED_ASSETS:
                ev = self.collector.collect_and_evaluate_asset(fqn, metric=inc["metric"])
                rem_status = ev["status"]
                obs_for = str(ev.get("observed_for") or orig_ev.get("observed_for") or orig_ev.get("partition_date") or orig_ev.get("period") or "2026-12-20").strip()
                wm_val = str(ev.get("watermark") or now_precise).strip()
                denom_val = ev.get("denominator") if ev.get("denominator") is not None else (ev.get("sample_size") if ev.get("sample_size") is not None else 0)
                rem_ev = {
                    **ev, **link_meta,
                    "observed_for": obs_for, "partition_date": obs_for,
                    "measured_at": now_precise, "watermark": wm_val,
                    "denominator": int(denom_val or 0), "stat_status": rem_status,
                    "evidence_id": f"EV-{incident_id}-REM-{uuid.uuid4().hex[:6].upper()}",
                    "provenance": "REAL_COLLECTOR_ENGINE",
                }
                ver = verify_incident_recovery(original_evidence=orig_ev, remeasure_observation=rem_ev, policy=rec_policy)
                rem_ev["recovery_verification"] = ver
                if ver["recovery_state"] == RecoveryState.SOURCE_UNAVAILABLE:
                    self.con.execute("UPDATE spm05_incident SET remeasure_evidence_json=?, recovery_status='UNVERIFIED_OFFLINE', version=version+1 WHERE incident_id=?", (json.dumps(rem_ev, ensure_ascii=False), incident_id))
                    self._audit(actor_user["user_id"], actor_user["role"], "remeasure_failed_503", "incident", incident_id, inc["domain"], inc["recovery_status"], "UNVERIFIED_OFFLINE", rem_ev["detail"])
                    self.con.commit()
                    return {"status_code": 503, "error": "Nguồn dữ liệu mất kết nối — không thể xác minh phục hồi", "remeasure_evidence": rem_ev}
                rec_status, new_inc_st = self._map_recovery_state_to_status(ver["recovery_state"], inc["incident_status"])
                self.con.execute("UPDATE spm05_incident SET incident_status=?, recovery_status=?, remeasure_evidence_json=?, version=version+1 WHERE incident_id=?", (new_inc_st, rec_status, json.dumps(rem_ev, ensure_ascii=False), incident_id))
                self._audit(actor_user["user_id"], actor_user["role"], "remeasure_incident", "incident", incident_id, inc["domain"], inc["recovery_status"], rec_status, f"Đọc lại nguồn {rem_ev['source']}: {rem_status} -> {ver['recovery_state']} ({ver['reason_code']})")
                resp = {"status_code": 200, "remeasure_evidence": rem_ev, "recovery_verification": ver, "incident": self._row_to_incident(self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone())}
                self._save_idempotency(idempotency_key, resp)
                self.con.commit()
                return resp

            obs_for = str(orig_ev.get("observed_for") or orig_ev.get("partition_date") or orig_ev.get("period") or "2026-12-20").strip()
            if scen == "source_disconnected":
                rem_ev = {"evidence_id": f"EV-{incident_id}-REM-{uuid.uuid4().hex[:6].upper()}", **link_meta, "status": "UNAVAILABLE",
                          "source": self.collector._source_label(), "detector_version": col_mod.DETECTOR_VERSION,
                          "observed_for": obs_for, "partition_date": obs_for, "watermark": now_precise,
                          "observed_value": None, "denominator": 0, "measured_at": now_precise, "detail": "Mất kết nối nguồn dữ liệu (HTTP 503)"}
                rem_ev["recovery_verification"] = verify_incident_recovery(original_evidence=orig_ev, remeasure_observation=rem_ev, policy=rec_policy)
                self.con.execute("UPDATE spm05_incident SET remeasure_evidence_json=?, recovery_status='UNVERIFIED_OFFLINE', version=version+1 WHERE incident_id=?", (json.dumps(rem_ev, ensure_ascii=False), incident_id))
                self._audit(actor_user["user_id"], actor_user["role"], "remeasure_failed_503", "incident", incident_id, inc["domain"], inc["recovery_status"], "UNVERIFIED_OFFLINE", "Nguồn mất kết nối khi đo lại")
                self.con.commit()
                return {"status_code": 503, "error": "Nguồn dữ liệu mất kết nối — không thể xác minh phục hồi", "remeasure_evidence": rem_ev}
            if scen == "insufficient_samples":
                rem_ev = {"evidence_id": f"EV-{incident_id}-REM-{uuid.uuid4().hex[:6].upper()}", **link_meta, "status": "INSUFFICIENT_DATA",
                          "source": self.collector._source_label(), "detector_version": col_mod.DETECTOR_VERSION,
                          "observed_for": obs_for, "partition_date": obs_for, "watermark": now_precise,
                          "observed_value": None, "sample_size": 0, "denominator": 0, "measured_at": now_precise, "detail": "Thiếu mẫu khi đo lại — không trả PASS"}
                rem_ev["recovery_verification"] = verify_incident_recovery(original_evidence=orig_ev, remeasure_observation=rem_ev, policy=rec_policy)
                self.con.execute("UPDATE spm05_incident SET incident_status='IN_PROGRESS', recovery_status='INSUFFICIENT_DATA', remeasure_evidence_json=?, version=version+1 WHERE incident_id=?", (json.dumps(rem_ev, ensure_ascii=False), incident_id))
                self._audit(actor_user["user_id"], actor_user["role"], "remeasure_incident", "incident", incident_id, inc["domain"], inc["recovery_status"], "INSUFFICIENT_DATA", rem_ev["detail"])
                self.con.commit()
                return {"status_code": 200, "remeasure_evidence": rem_ev, "recovery_verification": rem_ev["recovery_verification"], "incident": self._row_to_incident(self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone())}
            if scen == "fully_fixed_pass":
                exp = inc["expected_range"]
                clean_val = round((exp[0] + exp[1]) / 2.0, 4) if (isinstance(exp, list) and len(exp) == 2 and all(isinstance(x, (int, float)) for x in exp)) else 0.0
                rem_status = "PASS"
                detail = f"Đo lại qua Engine đạt PASS (giá trị mới={clean_val}, bằng chứng gốc giữ nguyên bất biến)"
            elif scen == "partially_fixed":
                clean_val = round(float(inc["observed_value"] or 1.0) * 0.65, 4)
                rem_status = "WARN"
                detail = f"Mới khắc phục một phần (giá trị={clean_val}, vẫn vượt ngưỡng cảnh báo)"
            else:
                clean_val = inc["observed_value"]
                rem_status = "FAIL"
                detail = f"Nguồn chưa khắc phục — đo lại vẫn FAIL (giá trị={clean_val})"
            rem_ev = {"evidence_id": f"EV-{incident_id}-REM-{uuid.uuid4().hex[:6].upper()}", **link_meta, "status": rem_status, "stat_status": rem_status,
                      "source": orig_ev.get("source") or "dq_ew_engine_fixture", "detector_version": col_mod.DETECTOR_VERSION,
                      "observed_for": obs_for, "partition_date": obs_for, "watermark": now_precise,
                      "denominator": int(inc.get("denominator") or 1000), "observed_value": clean_val, "measured_at": now_precise, "detail": detail}
            ver = verify_incident_recovery(original_evidence=orig_ev, remeasure_observation=rem_ev, policy=rec_policy)
            rem_ev["recovery_verification"] = ver
            rec_status, new_inc_st = self._map_recovery_state_to_status(ver["recovery_state"], inc["incident_status"])
            self.con.execute("UPDATE spm05_incident SET incident_status=?, recovery_status=?, remeasure_evidence_json=?, version=version+1 WHERE incident_id=?", (new_inc_st, rec_status, json.dumps(rem_ev, ensure_ascii=False), incident_id))
            self._audit(actor_user["user_id"], actor_user["role"], "remeasure_incident", "incident", incident_id, inc["domain"], inc["recovery_status"], rec_status, detail)
            resp = {"status_code": 200, "remeasure_evidence": rem_ev, "recovery_verification": ver, "incident": self._row_to_incident(self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone())}
            self._save_idempotency(idempotency_key, resp)
            self.con.commit()
            return resp

    def _remeasure_from_om(self, actor_user, inc, orig_ev, link_meta, rec_policy, idempotency_key):
        """DEC-78: sự cố đến từ test case OpenMetadata thì lấy kết quả mới nhất ở đó, EW không đo lại."""
        try:
            x = self.om_tests.latest(inc["monitor_id"])
        except (urllib.error.URLError, OSError, ValueError) as exc:
            logger.warning("Chưa đọc lại được test case %s: %s", inc["monitor_id"], exc)
            return {"status_code": 503, "error": sp26.explain(exc)}
        if not x:
            return {"status_code": 409, "error_code": "OM_TEST_MISSING", "error": "Test case này không còn ở OpenMetadata nên chưa xác minh được. Đóng sự cố với lý do khác “đã sửa” nếu không cần theo dõi nữa."}
        known = [o.get("watermark") or "" for o in inc["occurrences"]] + [orig_ev.get("watermark") or ""]
        if (x["result_at"] or "") <= max(known):
            return {"status_code": 409, "error_code": "OM_TEST_NOT_RERUN",
                    "error": f"OpenMetadata chưa chạy lại test case “{x['name']}” từ lần lỗi gần nhất. Chạy lại test suite trong OpenMetadata rồi bấm Đo lại."}
        period = str(orig_ev.get("observed_for") or "")
        rem_ev = {**self.om_tests.evaluated(x), **link_meta, "stat_status": x["status"], "source": "OpenMetadata", "dialect": "openmetadata",
                  "conn_id": orig_ev.get("conn_id"), "table_name": orig_ev.get("table_name"), "observed_for": period, "partition_date": period,
                  "measured_at": x["result_at"], "watermark": x["result_at"], "evidence_id": f"EV-{inc['incident_id']}-REM-{uuid.uuid4().hex[:6].upper()}",
                  "provenance": "OPENMETADATA_TEST_RESULT"}
        ver = rem_ev["recovery_verification"] = verify_incident_recovery(original_evidence=orig_ev, remeasure_observation=rem_ev, policy=rec_policy)
        rec_status, new_st = self._map_recovery_state_to_status(ver["recovery_state"], inc["incident_status"])
        self.con.execute("UPDATE spm05_incident SET incident_status=?, recovery_status=?, remeasure_evidence_json=?, version=version+1 WHERE incident_id=?",
                         (new_st, rec_status, json.dumps(rem_ev, ensure_ascii=False), inc["incident_id"]))
        self._audit(actor_user["user_id"], actor_user["role"], "remeasure_incident", "incident", inc["incident_id"], inc["domain"], inc["recovery_status"], rec_status,
                    f"Đọc kết quả mới của test case OpenMetadata: {x['status']} -> {ver['recovery_state']}")
        resp = {"status_code": 200, "remeasure_evidence": rem_ev, "recovery_verification": ver,
                "incident": self._row_to_incident(self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (inc["incident_id"],)).fetchone())}
        self._save_idempotency(idempotency_key, resp)
        self.con.commit()
        return resp

    def remeasure_incident(self, session_id, incident_id, *, idempotency_key=None):
        """F-72 & F-91: Đọc lại từ nguồn chỉ đọc, kiểm quyền RBAC và ủy quyền sang `_run_remeasure_internal`."""
        with self._lock:
            row = self.con.execute("SELECT domain FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy sự cố {incident_id}"}
            auth = self.iam.authorize(session_id, "remeasure_incident", domain=row["domain"])
            if not auth["allowed"]:  # DEC-73 (Q-73): người có quyền xác minh phục hồi cũng được đo lại; đo lại chỉ đọc nguồn
                verify = self.iam.authorize(session_id, "verify_recovery", domain=row["domain"])
                auth = verify if verify["allowed"] else auth
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            return self._run_remeasure_internal(auth["user"], incident_id, idempotency_key=idempotency_key)

    def close_incident(self, session_id, incident_id, *, close_reason, verification_note, verified_downstreams=None, expected_version=None):
        """F-91: Đóng thủ công sự cố — chạy trực tiếp verify_incident_recovery (fail-closed), chặn thiếu bằng chứng/watermark/partition/TTL/downstream & xung đột."""
        with self._lock:
            row = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy sự cố {incident_id}"}
            inc = self._row_to_incident(row)
            auth = self.iam.authorize(session_id, "close_incident", domain=inc["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            if expected_version is not None and int(expected_version) != int(inc["version"]):
                return {"status_code": 409, "error": f"Xung đột phiên bản (hiện tại v{inc['version']}). Vui lòng tải lại.", "current_version": inc["version"]}

            valid_reasons = {"đã sửa", "báo động giả", "thay đổi có chủ đích", "không xử lý"}
            if close_reason not in valid_reasons:
                return {"status_code": 400, "error": f"Lý do đóng không hợp lệ: '{close_reason}'. Phải thuộc {sorted(valid_reasons)}"}
            if not str(verification_note or "").strip():
                return {"status_code": 400, "error": "Bắt buộc nhập ghi chú xác minh khi đóng sự cố"}

            # F-91 & F-100: Khi đóng với lý do 'đã sửa', kiểm tra khớp incident/monitor/kỳ observed_for và verify_incident_recovery
            if close_reason == "đã sửa":
                rem_ev = inc.get("remeasure_evidence")
                if not rem_ev or inc["recovery_status"] != "REMEASURED_PASS":
                    return {
                        "status_code": 400,
                        "reason_code": "MISSING_OR_FAILED_REMEASUREMENT",
                        "error": "Không thể đóng sự cố khi chưa đo lại đạt xác minh phục hồi (tránh đóng chỉ dựa trên kết luận AI)",
                    }
                orig_ev = inc.get("original_evidence") or {}
                inc_period = str(orig_ev.get("observed_for") or orig_ev.get("partition_date") or orig_ev.get("period") or "").strip()
                rem_period = str(rem_ev.get("observed_for") or rem_ev.get("partition_date") or "").strip()
                if (rem_ev.get("incident_id") and str(rem_ev["incident_id"]) != str(incident_id)) or \
                   (rem_ev.get("monitor_id") and str(rem_ev["monitor_id"]) != str(inc["monitor_id"])) or \
                   (inc_period and rem_period and rem_period != inc_period):
                    return {
                        "status_code": 400,
                        "error_code": "EVIDENCE_PERIOD_MISMATCH",
                        "reason_code": "EVIDENCE_PERIOD_MISMATCH",
                        "error": f"Bằng chứng đo lại không khớp sự cố/monitor/kỳ ('{rem_period}' != '{inc_period}').",
                    }
                req_dns = {d["fqn"] for d in inc["downstreams"]}
                ver_set = set(verified_downstreams or [])
                missing_dns = sorted(req_dns - ver_set)
                obs_for_close = {**rem_ev, "unresolved_downstreams": missing_dns}
                ver = verify_incident_recovery(
                    original_evidence=inc.get("original_evidence") or {},
                    remeasure_observation=obs_for_close,
                    policy=self._recovery_policy_for_incident(inc),
                )
                if not ver["can_manual_close"]:
                    return {
                        "status_code": 400,
                        "reason_code": ver["reason_code"],
                        "recovery_verification": ver,
                        "error": f"Chặn đóng sự cố ({ver['recovery_state']} / {ver['reason_code']}): {ver['detail']}",
                    }

            self.con.execute(
                "UPDATE spm05_incident SET incident_status='RESOLVED', recovery_status='VERIFIED', "
                "verified_downstreams_json=?, close_reason=?, close_note=?, closed_at=?, version=version+1 WHERE incident_id=?",
                (json.dumps(list(verified_downstreams or [])), close_reason, verification_note, _now_iso(), incident_id),
            )
            self._audit(auth["user"]["user_id"], auth["user"]["role"], "manual_close_incident", "incident", incident_id, inc["domain"],
                        inc["incident_status"], "RESOLVED", f"Đóng thủ công ({close_reason}): {verification_note}")
            self.con.commit()
            self.om_alerts.on_close(inc, close_reason)
            return {"status_code": 200, "incident": self._row_to_incident(self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone())}

    # ==========================================================
    # API 5: AI Advisor (Evidence-Based, Read-Only) & HITL Plans (Agent 6)
    # ==========================================================
    def diagnose_with_ai(self, session_id, incident_id, *, prompt_text="", simulate_unavailable=False, connection_id=None, model_id=None, conversation_id=None):
        """SP-12A (Agent 6): Loại bỏ hoàn toàn câu trả lời AI 11 phần dựng sẵn / fallback giả!

        - Kiểm tra RBAC, PII, SQL ghi trước khi xử lý.
        - Ưu tiên kết nối LLM cá nhân của người dùng hiện tại (`self.personal_ai`).
        - Chỉ gọi gateway doanh nghiệp khi người dùng chọn organization_gateway; nếu lỗi trả mã lỗi tường minh (KHÔNG tự sinh fallback).
        - Nếu chưa cấu hình gì -> trả HTTP 412 `AI_NOT_CONFIGURED` (KHÔNG trả câu trả lời AI giả!).
        """
        with self._lock:
            row = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": "Không tìm thấy sự cố"}
            inc = self._row_to_incident(row)
            auth = self.iam.authorize(session_id, "use_ai_advisor", domain=inc["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            pdp_ai = self._pdp_allow(auth["user"], asset_id=inc.get("asset_id"), domain=inc["domain"], action="use_ai_advisor")
            if not pdp_ai["allowed"]:
                return {"status_code": pdp_ai["http_status"], "error_code": pdp_ai["reason_code"], "error": pdp_ai["reason_vi"]}

            try:
                ai_adv.scan_for_sensitive_data({"prompt": prompt_text, "title": inc["title"]})
                if gw_mod.WRITE_SQL_RE.search(str(prompt_text or "")):
                    return {"status_code": 400, "error_code": "POLICY_BLOCKED", "error": "Cấm câu lệnh SQL ghi dữ liệu trong yêu cầu Trợ lý AI"}
            except ai_adv.SensitiveDataError as exc:
                return {"status_code": 400, "error_code": "POLICY_BLOCKED", "error": str(exc)}

            if simulate_unavailable:
                return {
                    "status_code": 503,
                    "ok": False,
                    "is_ai_generated": False,
                    "error_code": "PROVIDER_UNAVAILABLE",
                    "error": "Nhà cung cấp AI hiện không khả dụng (không tự sinh câu trả lời giả — xem Bằng chứng hệ thống ở tab Bằng chứng).",
                }

            # Ưu tiên 1: Kết nối AI cá nhân của tài khoản đang đăng nhập
            my_conns = self.personal_ai.list_my_connections(session_id)
            if connection_id != "organization_gateway" and (connection_id or (my_conns.get("status_code") == 200 and my_conns.get("has_active_connection"))):
                return self.personal_ai.send_chat_message(
                    session_id, incident_id,
                    prompt_text=prompt_text or "Phân tích sự cố này dựa trên bằng chứng hệ thống",
                    connection_id=connection_id, model_id=model_id, conversation_id=conversation_id,
                )

            # Ưu tiên 2: Enterprise AI Gateway nếu đã cấu hình URL (KHÔNG fallback giả khi lỗi!)
            if connection_id == "organization_gateway" and self.ai_gateway.is_configured():
                real_ctx = self.personal_ai.build_real_investigation_context(auth["user"], inc)
                gw_res = self.ai_gateway.query(
                    incident=inc,
                    confirmed_facts=real_ctx["observed_facts"],
                    prompt_text=prompt_text or "Phân tích sự cố này dựa trên bằng chứng hệ thống",
                    actor_id=auth["user"]["user_id"],
                )
                if not gw_res.get("ok") or not str(gw_res.get("summary") or "").strip():
                    return {
                        "status_code": 503,
                        "ok": False,
                        "error_code": "PROVIDER_UNAVAILABLE",
                        "error": "AI Gateway tổ chức không trả về kết quả hợp lệ. Hãy kiểm tra cấu hình hoặc thử lại.",
                    }
                skey = f"AI-{uuid.uuid4().hex[:10]}"
                resp_obj = {
                    "mode": "INTERNAL_AI_GATEWAY",
                    "mode_banner": f"AI Gateway doanh nghiệp ({gw_res.get('model_label')}) — chỉ nhận dữ liệu tổng hợp đã lọc PII",
                    "read_only": True,
                    "sql_executed": False,
                    "readonly_inspection_sql": real_ctx["readonly_inspection_sql_hint"],
                    "gateway": {
                        "used": True,
                        "fallback_used": False,
                        "dropped_evidence_ids": gw_res.get("dropped_evidence_ids", []),
                        "blocked_actions": gw_res.get("blocked_actions", []),
                    },
                    "prompt_asked": prompt_text or "Phân tích sự cố này dựa trên bằng chứng hệ thống",
                    "content": gw_res.get("summary") or "",
                    "hypotheses": gw_res.get("hypotheses") or [],
                    "investigation_steps": gw_res.get("investigation_steps") or [],
                    "proposed_remediation": gw_res.get("proposed_remediation") or [],
                }
                self.con.execute(
                    "INSERT INTO spm05_ai_session VALUES(?,?,?,?,?,?,?,?,?)",
                    (skey, incident_id, auth["user"]["user_id"], resp_obj["prompt_asked"], resp_obj["mode"],
                     json.dumps(resp_obj, ensure_ascii=False), None, None, _now_iso()),
                )
                self._audit(auth["user"]["user_id"], auth["user"]["role"], "ai_diagnose", "incident", incident_id, inc["domain"],
                            None, resp_obj["mode"], f"Chẩn đoán AI qua Gateway ({resp_obj['mode']})")
                self.con.commit()
                return {"status_code": 200, "ok": True, "session_key": skey, "advice": resp_obj}

            # Chưa cấu hình cả Personal AI lẫn Enterprise Gateway -> ghi audit & trả AI_NOT_CONFIGURED (ZERO fake AI!)
            self._audit(auth["user"]["user_id"], auth["user"]["role"], "ai_diagnose", "incident", incident_id, inc["domain"],
                        None, "AI_NOT_CONFIGURED", "Từ chối sinh câu trả lời AI giả: tài khoản chưa kết nối mô hình LLM")
            self.con.commit()
            return {
                "status_code": 412,
                "ok": False,
                "error_code": "AI_NOT_CONFIGURED",
                "error": "Chưa kết nối mô hình AI. Vui lòng vào Cài đặt cá nhân → Kết nối AI để thiết lập nhà cung cấp LLM của bạn.",
                "system_evidence_endpoint": f"/api/v2/incidents/{incident_id}/system-evidence",
            }

    def submit_ai_feedback(self, session_id, ai_session_key, *, rating, note=""):
        auth = self.iam.authorize(session_id, "use_ai_advisor")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        if rating not in ("helpful", "needs_improvement"):
            return {"status_code": 400, "error": "Đánh giá phải là 'helpful' hoặc 'needs_improvement'"}
        with self._lock:
            r = self.con.execute("SELECT * FROM spm05_ai_session WHERE session_key=?", (ai_session_key,)).fetchone()
            if not r:
                return {"status_code": 404, "error": "Không tìm thấy phiên AI"}
            self.con.execute("UPDATE spm05_ai_session SET feedback_rating=?, feedback_note=? WHERE session_key=?",
                             (rating, note, ai_session_key))
            self._audit(auth["user"]["user_id"], auth["user"]["role"], "ai_feedback", "ai_session", ai_session_key, "all",
                        None, rating, note or f"Phản hồi chất lượng AI: {rating}")
            self.con.commit()
            return {"status_code": 200, "session_key": ai_session_key, "rating": rating}

    def get_ai_hub(self, session_id):
        auth = self.iam.authorize(session_id, "use_ai_advisor")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        user = auth["user"]
        with self._lock:
            sessions = []
            for r in self.con.execute("SELECT * FROM spm05_ai_session ORDER BY created_at DESC LIMIT 60").fetchall():
                d = dict(r)
                ir = self.con.execute("SELECT asset_id, domain FROM spm05_incident WHERE incident_id=?", (d.get("incident_id"),)).fetchone()
                if ir and not self._pdp_allow(user, asset_id=ir["asset_id"], domain=ir["domain"], action="use_ai_advisor")["allowed"]:
                    continue
                d["response"] = json.loads(d.pop("response_json") or "{}")
                sessions.append(d)
                if len(sessions) >= 30:
                    break
            plans = []
            for r in self.con.execute("SELECT * FROM spm05_plan ORDER BY updated_at DESC").fetchall():
                d_r = dict(r)
                p_aid = d_r.get("asset_id") or (self.fixture["assets"].get(d_r["asset_fqn"]) or {}).get("asset_id")
                if self._pdp_allow(user, asset_id=p_aid, domain=d_r["domain"], action="view_incidents")["allowed"]:
                    d_r["steps"] = json.loads(d_r.pop("steps_json") or "[]")
                    d_r["evidence_refs"] = json.loads(d_r.pop("evidence_refs_json") or "[]")
                    sim = d_r.pop("simulation_result_json")
                    d_r["simulation_result"] = json.loads(sim) if sim else None
                    plans.append(d_r)
            return {"status_code": 200, "sessions": sessions, "plans": plans}

    def create_action_plan(self, session_id, incident_id, body):
        with self._lock:
            row = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (incident_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": "Không tìm thấy sự cố"}
            inc = self._row_to_incident(row)
            auth = self.iam.authorize(session_id, "propose_plan", domain=inc["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            pdp_pl = self._pdp_allow(auth["user"], asset_id=inc.get("asset_id"), domain=inc["domain"], action="propose_plan")
            if not pdp_pl["allowed"]:
                return {"status_code": pdp_pl["http_status"], "error_code": pdp_pl["reason_code"], "error": pdp_pl["reason_vi"]}
            if inc["incident_status"] in ("RESOLVED", "CLOSED"):
                return {"status_code": 400, "error": f"Sự cố {incident_id} đã {inc['incident_status']} — không thể tạo kế hoạch mới."}

            idem_key = str(body.get("idempotency_key") or "").strip() or None
            if idem_key:
                dup = self.con.execute("SELECT * FROM sp18_plan_revision WHERE idempotency_key=? ORDER BY version DESC LIMIT 1", (idem_key,)).fetchone()
                if dup:
                    return {"status_code": 200, "deduplicated": True, "plan_id": dup["plan_id"], "state": dup["state"], "version": dup["version"], "canonical_hash": dup["canonical_hash"]}

            title = str(body.get("title") or "").strip()
            rollback_plan = str(body.get("rollback_plan") or "").strip()
            raw_steps = body.get("steps") or []
            submit_now = bool(body.get("submit_for_approval"))
            # SP-18: Mặc định rõ ràng khi propose_now=False -> DRAFT thật (không bắt rollback khi lưu nháp sớm nếu caller ghi rõ draft)
            is_draft = (not submit_now) and (body.get("propose_now", True) is False)
            if not title or not raw_steps or (not is_draft and not rollback_plan):
                return {"status_code": 400, "error": "Bắt buộc nhập tiêu đề, các bước thực hiện và phương án rollback"}
            try:
                norm_steps = sp18_mod.normalize_steps(raw_steps)
            except ValueError as exc:
                return {"status_code": 400, "error": str(exc)}
            joined_steps = " ".join(json.dumps(s, ensure_ascii=False) for s in norm_steps).upper()
            for kw in ("DROP TABLE", "DELETE FROM", "TRUNCATE TABLE", "UPDATE ", "ALTER TABLE"):
                if kw in joined_steps:
                    return {"status_code": 400, "error": f"Cấm câu lệnh SQL thay đổi dữ liệu nguồn ({kw.strip()}) trong luồng SP-M05"}

            init_state = "PENDING_APPROVAL" if submit_now else ("PROPOSED" if body.get("propose_now", True) else "DRAFT")
            pid = f"PLAN-{uuid.uuid4().hex[:6].upper()}"
            now = _now_iso()
            ev_refs = list(body.get("evidence_refs") or [inc["original_evidence"].get("evidence_id", "")])
            rev = {
                "plan_id": pid, "version": 1, "incident_id": incident_id, "asset_fqn": inc["asset_fqn"],
                "domain": inc["domain"], "title": title, "summary": str(body.get("summary") or title),
                "hypothesis": str(body.get("hypothesis") or ""), "risk_level": str(body.get("risk_level") or "MEDIUM").upper(),
                "owner_id": inc.get("owner_id"),
                "scope": {"asset_fqn": inc["asset_fqn"], "domain": inc["domain"], "monitor_id": inc["monitor_id"], "observed_for": str((inc.get("original_evidence") or {}).get("observed_for") or "")},
                "preconditions": list(body.get("preconditions") or []),
                "steps": norm_steps, "evidence_refs": ev_refs,
                "success_criteria": str(body.get("success_criteria") or "Đo lại độc lập đạt PASS và đủ downstream"),
                "stop_conditions": str(body.get("stop_conditions") or "Dừng ngay khi lỗi kết nối hoặc sai lệch vượt ngưỡng"),
                "rollback_plan": rollback_plan, "source_kind": "MANUAL", "state": init_state,
                "proposer_id": auth["user"]["user_id"], "approver_id": None, "approved_version": None,
                "approved_hash": None, "decision_reason": None, "idempotency_key": idem_key,
                "created_at": now, "updated_at": now,
            }
            rev["canonical_hash"] = sp18_mod.canonical_plan_hash(rev)
            self.sp18_plans._insert_revision(rev)
            self.sp18_plans._sync_legacy_plan_table(rev)
            self.con.execute("UPDATE spm05_incident SET approval_status=?, version=version+1 WHERE incident_id=?",
                             (init_state, incident_id))
            self._audit(auth["user"]["user_id"], auth["user"]["role"], "create_action_plan", "plan", pid, inc["domain"],
                        None, init_state, f"Lập kế hoạch v1 cho {incident_id}: {title}")
            self.con.commit()
            return {"status_code": 201, "plan_id": pid, "state": init_state, "version": 1, "canonical_hash": rev["canonical_hash"]}

    def transition_action_plan(self, session_id, plan_id, action, *, reason="", expected_version=None, expected_hash=None):
        """Vòng đời kế hoạch SP-M05/SP-18: kiểm tra version/hash (409), tách người lập/người duyệt, dry-run thật, chặn verify giả."""
        with self._lock:
            row = self.con.execute("SELECT * FROM spm05_plan WHERE plan_id=?", (plan_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy kế hoạch {plan_id}"}
            rev = self.sp18_plans.ensure_revision_for_legacy_plan(plan_id)
            pl = dict(row)
            perm_map = {
                "submit": "propose_plan",
                "approve": "approve_plan",
                "reject": "reject_plan",
                "simulate": "simulate_plan",
                "verify": "remeasure_incident",
                "cancel": "propose_plan",
            }
            req_perm = perm_map.get(action)
            if not req_perm:
                return {"status_code": 400, "error": f"Thao tác kế hoạch không hợp lệ: {action}"}
            if action == "verify":
                auth = self.iam.authorize(session_id, "remeasure_incident", domain=pl["domain"])
                if not auth["allowed"]:
                    auth_own = self.iam.authorize(session_id, "approve_plan", domain=pl["domain"])
                    if auth_own["allowed"]:
                        auth = auth_own
            else:
                auth = self.iam.authorize(session_id, req_perm, domain=pl["domain"])
            if not auth["allowed"]:
                return {"status_code": auth["status_code"], "error": auth["reason"]}
            user = auth["user"]

            inc_row = self.con.execute("SELECT * FROM spm05_incident WHERE incident_id=?", (pl["incident_id"],)).fetchone()
            inc = self._row_to_incident(inc_row) if inc_row else None
            if inc and inc["incident_status"] in ("RESOLVED", "CLOSED") and action not in ("cancel",):
                return {"status_code": 400, "error": f"Sự cố {pl['incident_id']} đã {inc['incident_status']} — không được thay đổi trạng thái kế hoạch."}

            # Kiểm tra xung đột phiên bản / hash đồng thời (HTTP 409)
            if rev and expected_version is not None and int(expected_version) != int(rev["version"]):
                return {"status_code": 409, "error_code": "PLAN_VERSION_CONFLICT", "error": f"Phương án vừa được sửa, hãy đọc lại trước khi quyết định: đang ở v{rev['version']}, bạn đang xem v{expected_version}."}
            if rev and expected_hash and str(expected_hash) != str(rev["canonical_hash"]):
                return {"status_code": 409, "error_code": "PLAN_HASH_CONFLICT", "error": "Nội dung kế hoạch đã thay đổi so với bản băm đã xem."}

            if action == "approve" and expected_version is None and any(s.get("tool_code") == sp18_mod.REPAIR_TOOL for s in (rev or {}).get("steps") or []):
                return {"status_code": 400, "error_code": "PLAN_VERSION_REQUIRED", "error": "Phương án này thay dữ liệu thật nên khi duyệt phải nêu rõ phiên bản đã đọc (expected_version)."}

            # Nguyên tắc tách người lập và người duyệt (ngay cả Administrator cũng không tự duyệt kế hoạch của chính mình!)
            if action in ("approve", "reject") and user["user_id"] in self._plan_authors(pl):
                return {"status_code": 403, "error": "Chính sách tách người lập và người duyệt: không được tự phê duyệt/từ chối kế hoạch do chính bạn tạo hoặc đã sửa"}

            cur = pl["state"]
            sim_json = pl["simulation_result_json"]
            approver = pl["approver_id"]
            approved_ver = rev["approved_version"] if rev else None
            approved_hash = rev["approved_hash"] if rev else None
            approved_at_ts = rev.get("approved_at") if rev else None

            if action == "submit":
                if cur not in ("DRAFT", "PROPOSED"):
                    return {"status_code": 400, "error": f"Không thể gửi duyệt từ trạng thái {cur}"}
                if rev and (not str(rev.get("rollback_plan") or "").strip() or not str(rev.get("stop_conditions") or "").strip() or not rev.get("steps")):
                    return {"status_code": 400, "error": "Bắt buộc bổ sung đầy đủ Các bước, Điều kiện dừng và Phương án rollback trước khi gửi duyệt."}
                nxt = "PENDING_APPROVAL"
            elif action == "approve":
                if cur != "PENDING_APPROVAL":
                    return {"status_code": 400, "error": f"Chỉ phê duyệt kế hoạch đang PENDING_APPROVAL (hiện tại {cur})"}
                nxt = "APPROVED"
                approver = user["user_id"]
                if rev:
                    approved_ver = int(rev["version"])
                    approved_hash = rev["canonical_hash"]
                    approved_at_ts = datetime.now(TZ_VN).isoformat(timespec="microseconds")
                else:
                    approved_at_ts = None
            elif action == "reject":
                if cur != "PENDING_APPROVAL":
                    return {"status_code": 400, "error": f"Chỉ từ chối kế hoạch đang PENDING_APPROVAL (hiện tại {cur})"}
                if not str(reason or "").strip():
                    return {"status_code": 400, "error": "Bắt buộc ghi rõ lý do khi từ chối kế hoạch"}
                nxt = "REJECTED"
                approver = user["user_id"]
                approved_at_ts = rev.get("approved_at") if rev else None
            elif action == "simulate":
                if cur != "APPROVED":
                    return {"status_code": 400, "error": "Chỉ được chạy thử Dry-Run sau khi kế hoạch đã được phê duyệt (APPROVED)"}
                enq = self.sp18_plans.enqueue_execution(
                    session_id, plan_id, mode="DRY_RUN",
                    expected_version=expected_version, expected_hash=expected_hash, run_immediately=True,
                )
                if enq.get("status_code") not in (200, 202):
                    return enq
                run_obj = enq.get("run") or {}
                nxt = "SIMULATED" if run_obj.get("status") == "COMPLETED" else cur
                sim_ev = run_obj.get("evidence") or {}
                return {
                    "status_code": 200 if run_obj.get("status") == "COMPLETED" else 400,
                    "plan_id": plan_id, "state": nxt, "run": run_obj,
                    "simulation_result": sim_ev, "error": run_obj.get("error_clean"),
                }
            elif action == "verify":
                has_completed_real = False
                if rev and cur == "APPROVED":
                    cr = self.con.execute(
                        "SELECT 1 FROM sp18_execution_run WHERE plan_id=? AND plan_version=? AND mode='REAL_EXECUTION' AND status='COMPLETED' LIMIT 1",
                        (plan_id, int(rev["version"])),
                    ).fetchone()
                    has_completed_real = cr is not None
                if cur != "SIMULATED" and not has_completed_real:
                    return {"status_code": 400, "error": "Cần hoàn tất bước Dry-Run kiểm tra điều kiện trước khi xác minh"}
                # SP-18.1/18.2 (F-98 & F-100): Chặn PASS cũ, sai kế hoạch, sai kỳ observed_for/monitor/incident hoặc thiếu downstream!
                rem_ev = (inc or {}).get("remeasure_evidence")
                if not rem_ev:
                    return {"status_code": 400, "error_code": "MISSING_REMEASUREMENT", "error": "Không thể xác minh phục hồi chỉ từ Dry-Run — bắt buộc đo lại độc lập trên nguồn thực."}
                orig_ev = (inc or {}).get("original_evidence") or {}
                inc_period = str(orig_ev.get("observed_for") or orig_ev.get("partition_date") or orig_ev.get("period") or "").strip()
                rem_period = str(rem_ev.get("observed_for") or rem_ev.get("partition_date") or "").strip()
                if inc and (
                    (rem_ev.get("incident_id") and str(rem_ev["incident_id"]) != str(inc["incident_id"]))
                    or (rem_ev.get("monitor_id") and str(rem_ev["monitor_id"]) != str(inc["monitor_id"]))
                    or (inc_period and rem_period != inc_period)
                ):
                    return {
                        "status_code": 400,
                        "error_code": "EVIDENCE_PERIOD_MISMATCH",
                        "error": f"Bằng chứng đo lại không khớp kỳ/monitor/sự cố (đo '{rem_period}', sự cố '{inc_period}').",
                    }
                if rev:
                    if rem_ev.get("plan_id") and (str(rem_ev["plan_id"]) != str(plan_id) or int(rem_ev.get("plan_version") or -1) != int(rev["version"])):
                        return {"status_code": 400, "error_code": "EVIDENCE_PLAN_MISMATCH", "error": "Bằng chứng đo lại thuộc kế hoạch hoặc phiên bản khác."}
                    used_other = self.con.execute(
                        "SELECT plan_id FROM sp18_plan_revision WHERE verified_evidence_id=? AND plan_id != ?",
                        (str(rem_ev.get("evidence_id") or ""), plan_id),
                    ).fetchone()
                    if used_other:
                        return {"status_code": 400, "error_code": "EVIDENCE_PLAN_MISMATCH", "error": f"Bằng chứng '{rem_ev.get('evidence_id')}' đã được dùng để xác minh kế hoạch '{used_other['plan_id']}'."}
                    rem_ts = sp18_mod.parse_iso_ts(rem_ev.get("measured_at"))
                    plan_cutoffs = [sp18_mod.parse_iso_ts(rev.get("created_at")), sp18_mod.parse_iso_ts(rev.get("approved_at"))]
                    lr = self.con.execute(
                        "SELECT run_id, started_at FROM sp18_execution_run WHERE plan_id=? AND plan_version=? AND mode='REAL_EXECUTION' AND started_at IS NOT NULL ORDER BY started_at DESC LIMIT 1",
                        (plan_id, int(rev["version"])),
                    ).fetchone()
                    valid_plan_cutoffs = [c for c in plan_cutoffs if c is not None]
                    if rem_ts is None or (valid_plan_cutoffs and rem_ts <= max(valid_plan_cutoffs)):
                        return {"status_code": 400, "error_code": "STALE_PRE_PLAN_EVIDENCE", "error": "Bằng chứng PASS được tạo TRƯỚC phương án hoặc lần xử lý — bắt buộc đo lại mới sau xử lý."}
                    if lr:
                        lr_ts = sp18_mod.parse_iso_ts(lr["started_at"])
                        same_run = bool(rem_ev.get("run_id") and str(rem_ev["run_id"]) == str(lr["run_id"]))
                        if lr_ts is not None and (rem_ts < lr_ts if same_run else rem_ts <= lr_ts):
                            return {"status_code": 400, "error_code": "STALE_PRE_PLAN_EVIDENCE", "error": "Bằng chứng PASS được tạo TRƯỚC phương án hoặc lần xử lý — bắt buộc đo lại mới sau xử lý."}
                ver_res = verify_incident_recovery(
                    original_evidence=(inc or {}).get("original_evidence") or {},
                    remeasure_observation=rem_ev,
                    policy=self._recovery_policy_for_incident(inc),
                )
                if ver_res["recovery_state"] != RecoveryState.RECOVERED:
                    return {
                        "status_code": 400, "error_code": ver_res["reason_code"],
                        "recovery_verification": ver_res,
                        "error": f"Chặn đánh dấu VERIFIED ({ver_res['recovery_state']}): {ver_res['detail']}",
                    }
                dns = (inc or {}).get("downstreams") or []
                ver_dn_set = set((inc or {}).get("verified_downstreams") or [])
                missing_dns = [d["fqn"] for d in dns if d["fqn"] not in ver_dn_set]
                if missing_dns:
                    return {
                        "status_code": 400, "error_code": "DOWNSTREAM_UNRESOLVED",
                        "unverified_downstreams": missing_dns,
                        "error": f"Còn {len(missing_dns)} downstream chưa xác minh phục hồi — chưa thể đánh dấu VERIFIED.",
                    }
                nxt = "VERIFIED"
                approved_at_ts = rev.get("approved_at") if rev else None
            else:
                nxt = "CANCELLED"
                approved_at_ts = rev.get("approved_at") if rev else None

            now = datetime.now(TZ_VN).isoformat(timespec="microseconds")
            ver_ev_id = str(((inc or {}).get("remeasure_evidence") or {}).get("evidence_id") or "") if nxt == "VERIFIED" else (rev.get("verified_evidence_id") if rev else None)
            self.con.execute(
                "UPDATE spm05_plan SET state=?, approver_id=?, decision_reason=?, simulation_result_json=?, updated_at=? WHERE plan_id=?",
                (nxt, approver, reason or pl["decision_reason"], sim_json, now, plan_id),
            )
            if rev:
                self.con.execute(
                    "UPDATE sp18_plan_revision SET state=?, approver_id=?, approved_version=?, approved_hash=?, approved_at=?, verified_evidence_id=?, decision_reason=?, updated_at=? WHERE plan_id=? AND version=?",
                    (nxt, approver, approved_ver, approved_hash, approved_at_ts, ver_ev_id, reason or pl["decision_reason"], now, plan_id, rev["version"]),
                )
            self.con.execute("UPDATE spm05_incident SET approval_status=?, version=version+1 WHERE incident_id=?",
                             (nxt, pl["incident_id"]))
            self._audit(user["user_id"], user["role"], f"plan_{action}", "plan", plan_id, pl["domain"],
                        cur, nxt, reason or f"Chuyển kế hoạch {plan_id} sang {nxt}")
            self.con.commit()
            return {
                "status_code": 200, "plan_id": plan_id, "state": nxt,
                "version": rev["version"] if rev else 1,
                "canonical_hash": rev["canonical_hash"] if rev else None,
                "simulation_result": json.loads(sim_json) if sim_json else None,
            }

    # SP-18 APIs: AI Drafts, Revisions, Diff, Bounded Execution & Reconciliation
    def create_plan_draft_from_ai(self, session_id, incident_id, body):
        return self.sp18_plans.create_draft_from_ai_response(session_id, incident_id, body)

    def get_plan_detail(self, session_id, plan_id):
        return self.sp18_plans.get_plan_detail_and_diff(session_id, plan_id)

    def update_plan_draft(self, session_id, plan_id, body):
        return self.sp18_plans.update_plan_draft(session_id, plan_id, body)

    def dry_run_action_plan(self, session_id, plan_id, body):
        return self.sp18_plans.enqueue_execution(
            session_id, plan_id, mode="DRY_RUN",
            expected_version=body.get("expected_version"),
            expected_hash=body.get("expected_hash"),
            idempotency_key=body.get("idempotency_key"),
            run_immediately=bool(body.get("run_immediately", True)),
        )

    def execute_action_plan(self, session_id, plan_id, body):
        return self.sp18_plans.enqueue_execution(
            session_id, plan_id, mode="REAL_EXECUTION",
            expected_version=body.get("expected_version"),
            expected_hash=body.get("expected_hash"),
            confirm_execution=bool(body.get("confirm_execution", False)),
            idempotency_key=body.get("idempotency_key"),
            run_immediately=bool(body.get("run_immediately", True)),
        )

    def list_plan_runs(self, session_id, plan_id):
        return self.sp18_plans.list_runs_for_plan(session_id, plan_id)

    def cancel_plan_run(self, session_id, run_id):
        return self.sp18_plans.cancel_run(session_id, run_id)

    def confirm_manual_plan_step(self, session_id, run_id, body):
        return self.sp18_plans.confirm_manual_step(session_id, run_id, step_id=str(body.get("step_id") or ""), note=str(body.get("note") or ""))

    def retry_plan_run(self, session_id, run_id):
        return self.sp18_plans.retry_run(session_id, run_id)

    def reconcile_plan_run(self, session_id, run_id, *, step_id=""):
        return self.sp18_plans.reconcile_run(session_id, run_id, step_id=step_id)

    # ==========================================================
    # API 6: Monitor Wizard (6 Steps, 32 Templates, 16 DQ) & Governance (Agent 7)
    # ==========================================================
    def get_monitor_config_data(self, session_id):
        auth = self.iam.authorize(session_id, "view_monitors")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        user = auth["user"]
        with self._lock:
            mons, last_runs = [], self._last_runs()
            for r in self.con.execute("SELECT * FROM spm05_monitor ORDER BY updated_at DESC").fetchall():
                d_m = dict(r)
                m_aid = d_m.get("asset_id") or (self.fixture["assets"].get(d_m["asset_fqn"]) or {}).get("asset_id")
                if self._pdp_allow(user, asset_id=m_aid, domain=d_m["domain"], action="view_monitors")["allowed"]:
                    d_m["config"] = json.loads(d_m.pop("config_json") or "{}")
                    d_m["history"] = json.loads(d_m.pop("history_json") or "[]")
                    d_m["last_run"] = last_runs.get(d_m["monitor_id"])
                    mons.append(d_m)
            assets = [
                {k: v for k, v in a.items() if k != "column_details"} for a in self.fixture["assets"].values()
                if self._pdp_allow(user, asset_id=a.get("asset_id"), domain=a["domain"], action="view_monitors")["allowed"]
            ]
            # SP-17: Bổ sung tài sản đã nhập từ OpenMetadata (sp17_om_source_mapping) trong phạm vi domain
            seen_fqns = set(self.fixture["assets"])  # gồm cả bảng vừa bị từ chối ở trên, để không thêm lại qua đường này
            mappings = self.sp17_sources.list_mappings_for_user(user)
            for mp in mappings:
                if mp.get("status") == "ROLLED_BACK":
                    continue
                if mp["fqn"] not in seen_fqns:
                    assets.append({
                        "asset_id": sp21_mod.canonical_asset_id(self._om_instance(), "table", mp["om_entity_id"]),
                        "fqn": mp["fqn"],
                        "name": mp["physical_table"] or mp["table_name"],
                        "type": "table",
                        "domain": mp["domain"] or "unassigned",
                        "tier": 3,
                        "owners": mp["owners"],
                        "owner_status": "ACTIVE_OWNER" if mp["owners"] else "MISSING_OWNER",
                        "team_id": f"team_{mp['domain']}" if mp["domain"] else None,
                        "source": "SP17_OM_IMPORT",
                        "mapping_id": mp["mapping_id"],
                        "conn_id": mp["conn_id"],
                        "schema_name": mp["physical_schema"],
                        "table_name": mp["physical_table"],
                    })
                    seen_fqns.add(mp["fqn"])
            # SP-17 (#5): KHÔNG trả cấu hình kết nối thô (host/path/password_env/dsn_env) cho vai chỉ được chọn nguồn!
            can_manage = "manage_governance" in user["permissions"]
            ver_logs = self.sp17_sources._latest_verifications_by_conn()
            last_meas = self.sp17_sources._latest_measurement_by_conn()
            safe_conns = [
                sp17_mod.sanitize_connection_for_role(
                    c, can_manage=can_manage, ver_log=ver_logs.get(c["conn_id"]), last_meas=last_meas.get(c["conn_id"])
                )
                for c in self.config_store.list_connections()
            ]
            return {
                "status_code": 200,
                "monitors": mons,
                "om_tests": {"items": self._om_tests_in_scope(user), "error": self.om_tests.error, "synced_at": self.om_tests.synced_at},
                "templates": self.catalog_doc["templates"],
                "dimensions": list(op_sum.ALL_16_DQ_DIMENSIONS),
                "assets": assets,
                "connections": safe_conns,
                "mappings": [m for m in mappings if m.get("status") != "ROLLED_BACK"],
                "dialect_matrix": sp12_col.get_dialect_support_matrix(),
                "register_options": {
                    "domains": [{"id": i, "name": x.get("name_vi") or x.get("display_name") or x.get("name") or i} for i, x in self.iam.domains_by_id.items()
                                if can_manage or self.iam.domain_in_scope(user, i)],
                    "me": None if can_manage else user["user_id"],
                    "users": [{"id": u["user_id"], "name": u.get("display_name") or u["user_id"]} for u in self.iam.users_by_id.values() if u.get("active")],
                    "teams": [{"id": i, "name": x.get("name") or i} for i, x in self.iam.teams_by_id.items()],
                } if "register_table" in user["permissions"] else None,
                "can_configure": "configure_monitor" in user["permissions"],
                "can_activate": "activate_monitor" in user["permissions"],
                "default_consecutive_n": self.config_store.get_section("detector_parameters")["value"].get("consecutive_n_default", 1),
            }

    def _last_runs(self):
        """Lượt chạy gần nhất có kết luận của từng giám sát, kèm lý do dễ hiểu khi không đo được."""
        out = {}
        for r in self.con.execute(
                "SELECT r.monitor_id, r.status, r.observed_for, r.incident_id, r.started_at, r.details_json FROM sp07_scheduler_run r JOIN "
                "(SELECT monitor_id, MAX(started_at) AS at FROM sp07_scheduler_run WHERE status NOT LIKE 'SKIPPED%' AND trigger_type != 'history' GROUP BY monitor_id) x "
                "ON x.monitor_id=r.monitor_id AND x.at=r.started_at WHERE r.status NOT LIKE 'SKIPPED%' AND r.trigger_type != 'history'").fetchall():
            det = json.loads(r["details_json"] or "{}")
            text = str((det.get("evaluated") or {}).get("detail") or det.get("detail") or "")
            st = str(r["status"]).replace("SHADOW_", "").replace("ALERT_", "")
            run = {"status": st, "observed_for": r["observed_for"], "at": r["started_at"], "incident_id": r["incident_id"], "forecast": det.get("forecast"),
                   "value": (det.get("evaluated") or {}).get("observed_value")}
            if st in ("UNAVAILABLE", "TIMEOUT", "RETRY_EXHAUSTED", "UNVERIFIED"):
                run["cause"], run["technical_detail"] = sp22_conn.explain_run_failure(text), sp22_conn.safe_technical_detail(text)
            out[r["monitor_id"]] = run
        return out

    def _open_forecasts(self, user):
        """DEC-83: giám sát đang đạt nhưng theo xu hướng sẽ vượt ngưỡng, gần nhất xếp trước."""
        runs, out = self._last_runs(), []
        for m in self.con.execute("SELECT monitor_id, name_vi, asset_fqn, asset_id, domain, dq_code, owner_id, mode FROM spm05_monitor WHERE mode IN ('ACTIVE','SHADOW')").fetchall():
            fc = (runs.get(m["monitor_id"]) or {}).get("forecast")
            if fc and self._pdp_allow(user, asset_id=m["asset_id"], domain=m["domain"], action="view_monitors")["allowed"]:
                out.append({**dict(m), "last_run": runs[m["monitor_id"]]})
        return sorted(out, key=lambda x: x["last_run"]["forecast"]["periods_ahead"])

    def _om_tests_in_scope(self, user):
        inc = {r["monitor_id"]: r["incident_id"] for r in self.con.execute(
            "SELECT monitor_id, incident_id FROM spm05_incident WHERE monitor_id LIKE 'OM-%' AND incident_status != 'RESOLVED'").fetchall()}
        out = []
        for x in self.om_tests.items:
            a = self.fixture["assets"].get(x["asset_fqn"])
            if a and self._pdp_allow(user, asset_id=a.get("asset_id"), domain=a["domain"], action="view_monitors")["allowed"]:
                out.append({**x, "incident_id": inc.get(x["monitor_id"])})
        return out

    def monitor_suggestions(self, session_id, asset_fqn):
        """DEC-78: trước khi tạo giám sát, cho biết OpenMetadata đã kiểm tra gì trên bảng này và profile gợi ý gì."""
        auth = self.iam.authorize(session_id, "configure_monitor")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        a = self.fixture["assets"].get(asset_fqn)
        if not a or not self._pdp_allow(auth["user"], asset_id=a.get("asset_id"), domain=a["domain"], action="view_monitors")["allowed"]:
            return {"status_code": 404, "error": "Không tìm thấy bảng này trong phạm vi của bạn."}
        return {"status_code": 200, **self.om_tests.suggest(asset_fqn, self.catalog_doc["templates"])}

    def _why_not_runnable(self, session_id, row):
        """Giám sát hỏng cấu hình mà vẫn bật được thì chỉ lộ ra khi đã lỗi hết lượt thử: kiểm tra như lúc lưu."""
        cfg = json.loads(row["config_json"] or "{}")
        if not cfg.get("conn_id"):
            return None
        need = {"DQ-08": "baseline_dist", "DQ-09": "baseline_schema"}.get(row["dq_code"])
        if need and not (cfg.get("rule_spec") or {}).get(need):
            return {"status_code": 409, "error_code": "MONITOR_NOT_RUNNABLE", "error": "Chưa bật được vì giám sát này chưa có mốc so sánh. Bấm Sửa rồi lưu lại, hệ thống sẽ lấy mốc từ dữ liệu hiện tại."}
        chk = self.preview_monitor_wizard(session_id, {**cfg, "alert_code": row["alert_code"], "asset_fqn": row["asset_fqn"],
                                                       "column_name": row["column_name"], "trial_run": False})
        src = chk.get("source_check") or {}
        why = (chk["error"] if chk.get("status_code") != 200 else next(iter(chk["field_errors"].values()), "")
               or ("" if src.get("reachable", True) else src["cause"]))
        return why and {"status_code": 409, "error_code": "MONITOR_NOT_RUNNABLE", "error": f"Chưa bật được vì giám sát này sẽ không đo được. {why.rstrip('.')}. Bấm Sửa để chỉnh rồi bật lại."}

    def preview_monitor_wizard(self, session_id, body):
        """Bước 5 Wizard: Kiểm tra dữ liệu đầu vào, báo rõ metric còn thiếu & xem trước sự kiện cảnh báo."""
        auth = self.iam.authorize(session_id, "configure_monitor")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        if self.production_mode and isinstance(body.get("rule_spec"), dict) and "active_upstream_incidents_override" in body["rule_spec"]:
            return {"status_code": 400, "error_code": "SIMULATION_ONLY", "error": "Production chỉ sử dụng số sự cố upstream đo được."}
        asset_id_in = str(body.get("asset_id") or "").strip()
        asset_fqn = str(body.get("asset_fqn") or "").strip()
        om_inst_in = str(body.get("om_instance") or "").strip() or None
        alert_code = str(body.get("alert_code") or "")
        mapping_id = str(body.get("mapping_id") or "").strip()
        # F-112: Resolve strictly by canonical asset_id first; reject ambiguous bare FQN with HTTP 409!
        asset, amb_err = self._resolve_asset_strict(asset_id_in or asset_fqn, om_instance=om_inst_in)
        if amb_err:
            return amb_err
        mapped_rec = self.sp17_sources.get_mapping(mapping_id) if mapping_id else self.sp17_sources.get_mapping_by_fqn(asset["fqn"] if asset else asset_fqn)
        if mapping_id and not mapped_rec:
            return {"status_code": 400, "error": f"Không tìm thấy mapping nguồn '{mapping_id}'"}
        if mapping_id and mapped_rec and mapped_rec["status"] == "ROLLED_BACK":
            return {"status_code": 400, "error": f"Mapping '{mapping_id}' đã bị rollback — không thể tạo monitor mới"}
        if not asset and mapped_rec:
            asset = {
                "asset_id": sp21_mod.canonical_asset_id(self._om_instance(), "table", mapped_rec["om_entity_id"]),
                "fqn": mapped_rec["fqn"],
                "name": mapped_rec["physical_table"] or mapped_rec["table_name"],
                "type": "table",
                "domain": mapped_rec["domain"] or "unassigned",
                "tier": 3,
                "owners": mapped_rec["owners"],
                "owner_status": "ACTIVE_OWNER" if mapped_rec["owners"] else "MISSING_OWNER",
                "team_id": f"team_{mapped_rec['domain']}" if mapped_rec["domain"] else None,
            }
        if not asset:
            return {"status_code": 400, "error": f"Chưa chọn tài sản hợp lệ: {asset_id_in or asset_fqn}"}
        asset_fqn = str(asset.get("fqn") or asset_fqn)
        if not self.iam.domain_in_scope(auth["user"], asset["domain"]):
            return {"status_code": 403, "error": f"Bạn không có quyền cấu hình cho domain {asset['domain']}"}
        # SP-17: Xác thực chéo conn_id / mapping_id / schema / table_name / timezone
        req_conn_id = str(body.get("conn_id") or "").strip()
        req_table = str(body.get("table_name") or "").strip()
        req_schema = str(body.get("schema_name") or "").strip()
        req_tz = str(body.get("timezone") or "Asia/Ho_Chi_Minh").strip()
        if req_conn_id and not self.config_store.get_connection(req_conn_id):
            return {"status_code": 400, "error": f"Kết nối nguồn '{req_conn_id}' không tồn tại trong Connection Registry"}
        if mapped_rec:
            mapping_id = mapping_id or mapped_rec["mapping_id"]
            if asset_fqn and mapped_rec["fqn"] != asset_fqn:
                return {"status_code": 400, "error": f"Sai mapping: '{mapping_id}' thuộc '{mapped_rec['fqn']}', không khớp '{asset_fqn}'"}
            if req_conn_id and mapped_rec.get("conn_id") and req_conn_id != mapped_rec["conn_id"]:
                return {"status_code": 400, "error": f"Sai mapping: '{mapping_id}' gắn kết nối '{mapped_rec['conn_id']}', không khớp '{req_conn_id}'"}
            if req_table and mapped_rec.get("physical_table") and req_table != mapped_rec["physical_table"]:
                return {"status_code": 400, "error": f"Sai mapping: bảng vật lý của '{mapping_id}' là '{mapped_rec['physical_table']}', không khớp '{req_table}'"}
            if req_schema and mapped_rec.get("physical_schema") and req_schema != mapped_rec["physical_schema"]:
                return {"status_code": 400, "error": f"Sai mapping: schema của '{mapping_id}' là '{mapped_rec['physical_schema']}', không khớp '{req_schema}'"}
        if req_table and not sp17_mod.IDENT_RE.match(req_table):
            return {"status_code": 400, "error": f"Tên bảng vật lý không hợp lệ: '{req_table}'"}
        if "manage_governance" not in auth["user"]["permissions"]:
            # DEC-69: quyền xét theo miền của bảng đã chọn, nên kỹ sư chỉ đo được bảng quản trị viên đã gắn với kết nối
            schema = ""
            if req_conn_id:
                if not mapped_rec or not mapped_rec.get("conn_id"):
                    return {"status_code": 403, "error_code": "TABLE_NOT_MAPPED", "field": "asset_fqn", "error": f"Bảng '{asset_fqn}' chưa được gắn với kết nối nào. Nhờ quản trị viên gắn bảng này trước."}
                conn = self.config_store.get_connection(req_conn_id)
                schema = sp22_conn.default_schema({**conn["config"], "db_type": conn["db_type"]}, req_schema).lower()
                if req_table != (mapped_rec["physical_table"] or mapped_rec["table_name"]) or schema != str(mapped_rec["physical_schema"] or schema).lower():
                    return {"status_code": 403, "error_code": "TABLE_NOT_MATCHED", "field": "table_name", "error": f"Bảng '{(req_schema + '.') if req_schema else ''}{req_table}' khác bảng đã gắn với '{asset_fqn}'."}
            second = {k: str((body.get("rule_spec") or {}).get(k) or "").strip() for k in ("target_table", "summary_table", "dim_table")}
            allowed = self._tables_in_scope(auth["user"], req_conn_id, schema) if any(second.values()) else set()
            for k, name in second.items():
                if name and name not in allowed:
                    return {"status_code": 403, "error_code": "TABLE_NOT_MATCHED", "field": k, "error": f"Bảng '{name}' chưa được gắn với kết nối này hoặc nằm ngoài miền bạn được phân công. Nhờ quản trị viên gắn bảng này trước."}
        if req_schema and not sp17_mod.IDENT_RE.match(req_schema):
            return {"status_code": 400, "error": f"Tên schema không hợp lệ: '{req_schema}'"}
        if req_tz not in ("Asia/Ho_Chi_Minh", "UTC", "Asia/Bangkok", "Asia/Singapore"):
            return {"status_code": 400, "error": f"Múi giờ chưa được hỗ trợ: '{req_tz}'"}
        tpl = next((t for t in self.catalog_doc["templates"] if t["alert_code"] == alert_code), None)
        if not tpl:
            return {"status_code": 400, "error": f"Không tìm thấy mẫu cảnh báo {alert_code}"}

        provided_metrics = set(body.get("available_metrics") or [])
        required_metrics = list(tpl["required_metrics"])
        missing_metrics = [m for m in required_metrics if m not in provided_metrics]
        owner_info = self.lineage.resolve_owner(asset_fqn, self._revoked())

        warnings = []
        if not owner_info["responsible_owners"] and not owner_info.get("responsible_teams"):
            why = "Bảng chưa có người phụ trách" if owner_info["owner_status"] == "MISSING_OWNER" else "Người phụ trách bảng không còn hoạt động"
            to = owner_info["responsible_team"] if owner_info["responsible_team"] in self.iam.teams_by_id else "hàng chờ quản trị viên giao"
            warnings.append(f"{why}. Sự cố sẽ chuyển về {to}.")
        if "Chưa xác định" in str(tpl.get("threshold_source") or ""):
            warnings.append("Ngưỡng mặc định thuộc nhóm câu hỏi Q đang chờ phê duyệt chính thức — khuyến nghị lưu chế độ SHADOW trước")

        # F-73: Backtest 30 ngày từ lịch sử thực trong SQLite (ở production_mode không có synthetic collector -> báo trung thực!)
        bt_metric = required_metrics[0] if required_metrics else ""
        if self.collector is not None:
            backtest = self.collector.run_30d_backtest(
                asset_fqn,
                metric=bt_metric if not missing_metrics else "",
                detector=tpl["detector"],
            )
        else:
            backtest = {
                "estimated_alerts_30d": None,
                "days_available": 0,
                "insufficient_history": True,
                "source": "production_no_synthetic_fixture",
                "note": "Chưa có dữ liệu lịch sử 30 ngày trong chế độ production — khuyến nghị chạy SHADOW để thu thập baseline thực.",
            }
        if backtest["insufficient_history"]:
            warnings.append(backtest["note"])
        if missing_metrics:
            backtest = {**backtest, "estimated_alerts_30d": 0, "note": f"Thiếu metric bắt buộc: {', '.join(missing_metrics)}"}

        # SP-12 (Agent 7): Trả thêm trạng thái hỗ trợ dialect, tác động downstream & ước tính chi phí truy vấn thực!
        conn_id = str(body.get("conn_id") or "").strip()
        conn_rec = self.config_store.get_connection(conn_id) if conn_id else None
        db_type = (conn_rec["config"].get("db_type") if conn_rec else body.get("db_type")) or "sqlite"
        try:
            spec_in = dict(body.get("rule_spec") or {})
            if body.get("watermark_col") and not spec_in.get("watermark_col"):
                spec_in["watermark_col"] = str(body["watermark_col"]).strip()
            rule_spec_clean = sp12_col.validate_structured_rule_spec(tpl["dq_dimension"], spec_in)
        except ValueError as exc:
            return {"status_code": 400, "error": str(exc), "field": "rule_spec"}
        field_errors, source_check = self._check_monitor_inputs(body, tpl, rule_spec_clean, conn_rec)
        if conn_rec and not field_errors and source_check["reachable"]:
            why = self._fill_baseline(body, tpl, rule_spec_clean, conn_rec, source_check)
            if why:
                field_errors = {"rule_spec": why}
        trial = None
        if body.get("trial_run") and conn_rec and not field_errors:
            trial = (self._trial_run(body, tpl, rule_spec_clean, conn_rec, source_check) if source_check["reachable"]
                     else {"ok": False, "periods": [], "cause": source_check["cause"], "technical_detail": source_check["technical_detail"]})
        if trial:
            with self._lock:
                self._audit(auth["user"]["user_id"], auth["user"]["role"], "monitor_trial_run", "db_connection", conn_id, asset["domain"], None, "OK" if trial.get("ok") else "FAILED", f"Chạy thử {alert_code} trên bảng {req_table or asset_fqn}")
                self.con.commit()
        dialect_info = sp12_col.get_dialect_support_matrix().get(sp12_col.normalize_dialect(db_type))
        q_cost = sp12_col.estimate_query_cost(db_type=db_type, dq_code=tpl["dq_dimension"], rule_spec=rule_spec_clean)
        dn_fqns, _ = self.lineage.traverse_downstream(asset_fqn) if asset_fqn in self.fixture["assets"] else ([], [])

        return {
            "status_code": 200,
            "valid": len(missing_metrics) == 0 and not field_errors,
            "field_errors": field_errors,
            "source_check": source_check,
            "trial": trial,
            "missing_metrics": missing_metrics,
            "required_metrics": required_metrics,
            "asset": asset,
            "template": tpl,
            "expected_recipients": owner_info["responsible_owners"] or [owner_info["responsible_team"]],
            "downstream_impact": {"count": len(dn_fqns or []), "assets": list(dn_fqns or [])[:10]},
            "dialect_support": dialect_info,
            "estimated_query_cost": q_cost,
            "rule_spec_validated": rule_spec_clean,
            "dry_run_preview": {
                **backtest,
                "would_emit_notification": False if body.get("mode", "SHADOW") == "SHADOW" else True,
            },
            "warnings": warnings,
        }

    def _check_monitor_inputs(self, body, tpl, spec, conn_rec):
        """ACT-03: kiểm tra ở máy chủ. Trả (lỗi theo ô, kết quả đọc cấu trúc bảng). Giao diện chỉ là lớp tiện dụng."""
        errs = {}
        dq = tpl["dq_dimension"]
        text = {k: str(body.get(k) or "").strip() for k in ("table_name", "column_name", "partition_col", "watermark_col")}
        for key, label in (("table_name", "Tên bảng"), ("column_name", "Tên cột"), ("partition_col", "Cột kỳ dữ liệu"), ("watermark_col", "Cột thời điểm cập nhật")):
            if text[key] and not sp17_mod.IDENT_RE.match(text[key]):
                errs[key] = f"{label} chỉ gồm chữ không dấu, số và dấu gạch dưới, không bắt đầu bằng số."
        try:
            n = sp12_col.finite_number(1 if body.get("consecutive_n") in (None, "") else body.get("consecutive_n"), "Số kỳ liên tiếp")
            if n != int(n) or not 1 <= n <= 10:  # cùng khoảng với consecutive_n_default trong validate_config_section
                raise ValueError("Số kỳ liên tiếp phải là số nguyên từ 1 đến 10.")
        except ValueError as exc:
            errs["consecutive_n"] = str(exc)
        if not conn_rec:
            if self.production_mode:
                errs["conn_id"] = "Chưa chọn kết nối dữ liệu nên giám sát không đọc được bảng."
            return errs, None
        col_key = sp12_col.COLUMN_REQUIRED_DQ.get(dq)
        needs_col = bool(col_key) and not (dq == "DQ-05" and str(spec.get("rule_type") or "range") in ("business_rule", "conditional_required"))
        column = text["column_name"] or str(spec.get(col_key or "") or "")
        if needs_col and not column:
            errs["column_name"] = "Chọn cột cần giám sát."
        # Bỏ trống thì bộ sinh SQL dùng tên bảng mẫu, tức đo nhầm một bảng người dùng không chọn
        second = {"DQ-07": "dim_table", "DQ-11": "target_table"}.get(dq) or {
            "cross_table_compare": "target_table", "detail_vs_summary_sum": "summary_table"}.get(str(spec.get("consistency_type") or "") if dq == "DQ-06" else "")
        if second and not spec.get(second):
            errs[second] = "Chọn bảng cần đối chiếu."
        if tpl["alert_code"] == "DQ14-T02" and not spec.get("null_check_col"):
            errs["null_check_col"] = "Chọn cột cần kiểm tra để trống."
        if errs:
            return errs, None
        partition = text["partition_col"] or "observed_for"
        table = text["table_name"] or str(body.get("asset_fqn") or "").split(".")[-1]
        try:
            info = sp22_conn.describe_table(self.config_store.connector, self.config_store.runtime_config(conn_rec), table,
                                            schema=str(body.get("schema_name") or ""), partition_col="" if dq == "DQ-09" else partition)
        except ValueError as exc:
            info = {"reachable": False, "exists": False, "columns": [], "cause": str(exc), "technical_detail": ""}
        if not info["reachable"]:
            return errs, info
        if not info["exists"]:
            errs["table_name"] = f"Không có bảng '{table}' trong schema '{info['schema']}', hoặc tài khoản không được đọc bảng này."
            return errs, info
        names = {c["name"] for c in info["columns"]}
        if column and dq != "DQ-09" and column not in names:
            errs["column_name"] = f"Bảng '{table}' không có cột '{column}'."
        if dq != "DQ-09":
            wm = str(spec.get("watermark_col") or "updated_at")
            if partition not in names:
                errs["partition_col"] = f"Bảng '{table}' không có cột kỳ dữ liệu '{partition}'."
            if wm not in names and dq != "DQ-10":
                errs["watermark_col"] = f"Bảng '{table}' không có cột thời điểm cập nhật '{wm}'."
        for k, v in spec.items():
            own = k in ("fk_col", "segment_col", "left_col", "right_col", "when_col", "require_col", "start_date_col", "end_date_col", "source_amount_col", "null_check_col")
            if own and v and str(v) not in names and not (k == "right_col" and spec.get("consistency_type") == "cross_table_compare"):
                errs[k] = f"Bảng '{table}' không có cột '{v}'."
        return errs, info

    def _fill_baseline(self, body, tpl, spec, conn_rec, info):
        """DEC-80: cấu trúc (DQ-09) và phân phối (DQ-08) cần mốc để so. Chưa có thì lấy từ dữ liệu hiện tại. Trả lý do nếu không lấy được."""
        dq, reset = tpl["dq_dimension"], str(spec.pop("reset_baseline", "")).lower() == "true"
        key = {"DQ-08": "baseline_dist", "DQ-09": "baseline_schema"}.get(dq)
        if not key:
            return ""
        column = str(body.get("column_name") or "")
        of_col = str(spec.get("baseline_version") or "").partition("@")
        if spec.get(key) and not reset and not (dq == "DQ-08" and of_col[1] and of_col[0] != column):
            return ""
        spec.pop(key, None)
        latest = str((info or {}).get("latest_period") or "")
        try:
            end = datetime.strptime(latest, "%Y-%m-%d").date()
        except ValueError:
            end = self.clock.now().date() - timedelta(days=1)
        run_cfg = self.config_store.monitor_runtime_config(conn_rec, str(body.get("schema_name") or ""))
        total, seen, deadline = {}, [], time.monotonic() + 15
        # các kỳ trước kỳ mới nhất, để lỗi đang có ở kỳ mới nhất không thành mức bình thường; bảng chỉ có một kỳ thì dùng chính kỳ đó
        for back in ([0] if dq == "DQ-09" else [*range(1, 15), 0]):
            if (back == 0 and seen) or time.monotonic() > deadline:
                break
            day = (end - timedelta(days=back)).isoformat()
            got = self.config_store.connector.collect_metric_readonly(
                conn_rec["conn_id"], run_cfg, table=str(body.get("table_name") or ""), column=column, metric=(tpl["required_metrics"] or [""])[0],
                observed_for=day, partition_col=str(body.get("partition_col") or "observed_for"), dq_code=dq, rule_spec=spec, now_dt=self.clock.now())
            if got.get("status") in ("UNAVAILABLE", "TIMEOUT", "UNVERIFIED"):
                return sp22_conn.explain_failure(got.get("detail") or "")[1]
            if dq == "DQ-09":
                total = got.get("schema_snapshot") or {}
            elif got.get("histogram"):
                for k, v in got["histogram"].items():
                    total[k] = total.get(k, 0) + v
            else:
                continue
            seen.append(day)
        if not total:
            return "Chưa lấy được mốc so sánh vì bảng chưa có dữ liệu."
        if dq == "DQ-08":
            if len(total) > 200:  # ponytail: cột số liên tục cần chia khoảng (numeric_bins), form chưa có ô nhập
                return f"Cột '{column}' có hơn 200 giá trị khác nhau nên không so được cơ cấu. Chọn cột phân loại như kênh, trạng thái, tỉnh."
            n = sum(total.values())
            total = {k: round(v / n, 6) for k, v in total.items()}
        spec[key], spec["baseline_version"] = total, f"{column}@{min(seen)}..{max(seen)}"
        return ""

    def _trial_run(self, body, tpl, spec, conn_rec, info):
        """ACT-07: đọc dữ liệu thật của các kỳ gần nhất rồi đánh giá đúng như khi chạy lập lịch. Không ghi gì."""
        latest = str((info or {}).get("latest_period") or "")
        end = self.clock.now().date() - timedelta(days=1)
        try:
            end = min(end, datetime.strptime(latest, "%Y-%m-%d").date())
        except ValueError:
            pass  # cột kỳ không phải ngày YYYY-MM-DD: thử theo kỳ hôm qua, kết quả sẽ báo 0 dòng
        dq = tpl["dq_dimension"]
        cfg = {"metric": body.get("metric") or (tpl["required_metrics"] or ["null_rate"])[0], "rule_spec": spec}
        if body.get("max_allowed") is not None:
            cfg["max_allowed"] = body["max_allowed"]
        mon = {"monitor_id": "TRIAL", "asset_fqn": str(body.get("asset_fqn") or body.get("table_name")), "alert_code": tpl["alert_code"],
               "dq_code": dq, "tier": int(body.get("tier") or 3), "detector": tpl["detector"], "config": cfg}
        det = self.config_store.get_section("detector_parameters")["value"]
        run_cfg = self.config_store.monitor_runtime_config(conn_rec, str(body.get("schema_name") or ""))
        # 14 kỳ: bằng cửa sổ của trang Sức khỏe dữ liệu, đủ vượt mốc 10 điểm lịch sử của engine
        n_periods = 1 if dq == "DQ-09" else 14
        deadline = time.monotonic() + 20
        n_confirm = int(float(body.get("consecutive_n") or 1))
        periods, history, breaches, cut = [], [], [], False
        for back in reversed(range(n_periods)):
            if time.monotonic() > deadline:
                cut = True
                break
            day = (end - timedelta(days=back)).isoformat()
            got = self.config_store.connector.collect_metric_readonly(
                conn_rec["conn_id"], run_cfg, table=str(body.get("table_name") or ""), column=str(body.get("column_name") or ""),
                metric=cfg["metric"], observed_for=day, partition_col=str(body.get("partition_col") or "observed_for"),
                dq_code=dq, rule_spec=spec, now_dt=self.clock.now())
            if got.get("status") in ("UNAVAILABLE", "TIMEOUT", "UNVERIFIED"):
                return {"ok": False, "cause": sp22_conn.explain_failure(got.get("detail") or "")[1],
                        "technical_detail": sp22_conn.safe_technical_detail(got.get("detail") or ""), "periods": periods}
            got["observed_for"] = day
            got["verified_history"] = list(history)
            ev = sp12_col.evaluate_dq_via_real_engine(monitor=mon, collected=got, det_params=det)
            val, rows = got.get("observed_value"), got.get("denominator")
            # ISSUE-32: quyết định báo động và chọn điểm lịch sử bằng đúng hàm của scheduler
            breach = sp07_mod.is_breach(ev)
            outcome = ""
            if breach:
                outcome = "UNCONFIRMED" if not sp07_mod.breach_confirmed(breaches[::-1], n_confirm) else "OPEN"
                if outcome == "OPEN" and any(p["outcome"] == "OPEN" for p in periods):
                    outcome = "MERGED"  # sự cố của giám sát này đang mở thì kỳ sau ghi thêm vào đó
            if breach is not None:
                breaches.append(breach)
            periods.append({"period": day, "value": val, "rows": rows, "status": ev["status"], "outcome": outcome, "threshold": ev.get("threshold_text"), "detail": ev.get("detail")})
            if sp07_mod.usable_as_history(dq, ev, val, rows, det):
                history.append({"observed_for": day, "value": val, "denominator": rows, "measured_at": got.get("measured_at")})
        read = [p for p in periods if (p["rows"] or 0) > 0]
        return {"ok": bool(read), "periods": periods, "periods_with_data": len(read), "latest_period": periods[-1] if periods else None,
                "over_threshold": sum(1 for p in periods if p["outcome"]), "unconfirmed": sum(1 for p in periods if p["outcome"] == "UNCONFIRMED"),
                "would_alert": sum(1 for p in periods if p["outcome"] in ("OPEN", "MERGED")),
                "would_open_incidents": sum(1 for p in periods if p["outcome"] == "OPEN"), "consecutive_n": n_confirm, "stopped_early": cut,
                "cause": "" if read else "Đọc được bảng nhưng không có dòng nào trong các kỳ vừa thử. Kiểm tra lại cột kỳ dữ liệu."}

    def save_monitor(self, session_id, body):
        """Bước 6 Wizard: Lưu nháp / Lưu SHADOW (mặc định an toàn) / Yêu cầu duyệt / Kích hoạt khi đủ quyền."""
        auth = self.iam.authorize(session_id, "configure_monitor")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        preview = self.preview_monitor_wizard(session_id, {**body, "trial_run": False})
        if preview.get("status_code") != 200:
            return preview
        if preview["field_errors"] and str(body.get("mode") or "SHADOW").upper() != "DRAFT":
            return {"status_code": 400, "error": next(iter(preview["field_errors"].values())), "field_errors": preview["field_errors"]}
        chk = preview["source_check"]
        if self.production_mode and chk and not chk["reachable"] and str(body.get("mode") or "SHADOW").upper() != "DRAFT":
            return {"status_code": 409, "error_code": "SOURCE_UNREADABLE", "error": f"Chưa lưu vì không đọc được bảng nguồn. {chk['cause']}",
                    "technical_detail": chk["technical_detail"]}
        if not preview["valid"] and body.get("mode") == "ACTIVE":
            return {"status_code": 400, "error": f"Không thể kích hoạt vì thiếu metric bắt buộc: {preview['missing_metrics']}"}

        desired_mode = str(body.get("mode") or "SHADOW").upper()
        if desired_mode not in ("DRAFT", "SHADOW", "PENDING_APPROVAL", "ACTIVE", "PAUSED", "DISABLED"):
            return {"status_code": 400, "error": f"Trạng thái monitor không hợp lệ: {desired_mode}"}
        if desired_mode == "ACTIVE" and "activate_monitor" not in auth["user"]["permissions"]:
            return {"status_code": 403, "error": "Vai trò hiện tại không có quyền kích hoạt trực tiếp ACTIVE — vui lòng lưu SHADOW hoặc Gửi duyệt"}
        if desired_mode == "ACTIVE" and not self._connection_is_verified(body.get("conn_id")):
            return {"status_code": 409, "error_code": "CONNECTION_NOT_VERIFIED", "error": "Kết nối dữ liệu chưa kiểm tra đạt nên chưa bật được giám sát chính thức. Hãy bấm “Kiểm tra lại” ở trang Kết nối dữ liệu."}

        asset = preview["asset"]
        tpl = preview["template"]
        mid = str(body.get("monitor_id") or f"MON-{uuid.uuid4().hex[:6].upper()}")
        cfg = {
            "threshold": body.get("threshold") or tpl["threshold_source"],
            "consecutive_n": int(float(body.get("consecutive_n") or 1)),
            "schedule": body.get("schedule") or tpl["evaluation_frequency"],
            "grace_period_min": body.get("grace_period_min") or 0,
            "available_metrics": body.get("available_metrics") or tpl["required_metrics"],
            "conn_id": body.get("conn_id") or "",
            "mapping_id": body.get("mapping_id") or "",
            "schema_name": body.get("schema_name") or "",
            "table_name": body.get("table_name") or asset["name"],
            "timezone": body.get("timezone") or "Asia/Ho_Chi_Minh",
            "metric": body.get("metric") or (tpl["required_metrics"][0] if tpl.get("required_metrics") else "null_rate"),
            "partition_col": body.get("partition_col") or "observed_for",
            "watermark_col": body.get("watermark_col") or "updated_at",
            "baseline_history": body.get("baseline_history"),
            "rule_spec": preview.get("rule_spec_validated") or {},
            **({"max_allowed": body["max_allowed"]} if body.get("max_allowed") is not None else {}),
        }
        with self._lock:
            existing = self.con.execute("SELECT * FROM spm05_monitor WHERE monitor_id=?", (mid,)).fetchone()
            if existing:
                # Sửa chỉ đổi cách đo; đổi bảng hoặc dấu hiệu là một giám sát khác nên phải tạo mới
                if not self.iam.domain_in_scope(auth["user"], existing["domain"]):
                    return {"status_code": 403, "error": "Giám sát nằm ngoài phạm vi miền dữ liệu của bạn."}
                if existing["asset_fqn"] != asset["fqn"] or existing["alert_code"] != tpl["alert_code"]:
                    return {"status_code": 409, "error_code": "MONITOR_IDENTITY_CHANGED", "error": "Không đổi được bảng hoặc dấu hiệu của giám sát đã có. Hãy tạo giám sát mới."}
                hist = json.loads(existing["history_json"] or "[]")
                hist.append({"version": existing["version"], "mode": existing["mode"], "config": json.loads(existing["config_json"]), "column_name": existing["column_name"], "saved_at": existing["updated_at"]})
                new_ver = int(existing["version"]) + 1
                self.con.execute(
                    "UPDATE spm05_monitor SET mode=?, config_json=?, column_name=?, version=?, history_json=?, updated_at=? WHERE monitor_id=?",
                    (desired_mode, json.dumps(cfg, ensure_ascii=False), str(body.get("column_name") or existing["column_name"] or ""), new_ver, json.dumps(hist, ensure_ascii=False), _now_iso(), mid),
                )
                if str(body.get("name_vi") or "").strip():
                    self.con.execute("UPDATE spm05_monitor SET name_vi=? WHERE monitor_id=?", (str(body["name_vi"]).strip()[:200], mid))
                self._audit(auth["user"]["user_id"], auth["user"]["role"], "update_monitor", "monitor", mid, asset["domain"],
                            f"v{existing['version']}/{existing['mode']}", f"v{new_ver}/{desired_mode}", f"Cập nhật monitor {mid}")
            else:
                new_ver = 1
                self.con.execute(
                    "INSERT INTO spm05_monitor("
                    "monitor_id,alert_code,dq_code,name_vi,asset_fqn,column_name,domain,detector,mode,tier,"
                    "owner_id,team_id,config_json,version,history_json,created_by,updated_at,asset_id"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (mid, tpl["alert_code"], tpl["dq_dimension"], body.get("name_vi") or tpl["name_vi"],
                     asset["fqn"], str(body.get("column_name") or ""), asset["domain"], tpl["detector"],
                     desired_mode, int(body.get("tier") or asset.get("tier") or 3), (asset["owners"][0] if asset["owners"] else None), asset["team_id"],
                     json.dumps(cfg, ensure_ascii=False), 1, "[]", auth["user"]["user_id"], _now_iso(), asset.get("asset_id")),
                )
                self._audit(auth["user"]["user_id"], auth["user"]["role"], "create_monitor", "monitor", mid, asset["domain"],
                            None, f"v1/{desired_mode}", f"Tạo monitor từ mẫu {tpl['alert_code']} (chế độ {desired_mode})")
            self.con.commit()
            return {"status_code": 201 if not existing else 200, "monitor_id": mid, "mode": desired_mode, "version": new_ver}

    def _connection_is_verified(self, conn_id):
        """REQ-05: kết quả kiểm tra truy cập còn hiệu lực với đúng cấu hình và mật khẩu hiện tại."""
        rec = self.config_store.get_connection(conn_id) if conn_id else None
        if not rec:
            return not conn_id  # giám sát demo không gắn kết nối vẫn theo luật cũ
        return str(rec["verification_status"]).startswith("VERIFIED") or str(self._public_connection(conn_id)["access_status"]).startswith("VERIFIED")

    def mutate_monitor_state(self, session_id, monitor_id, action):
        """Hỗ trợ Pause / Resume / Shadow / Clone / Rollback cho monitor."""
        auth = self.iam.authorize(session_id, "configure_monitor")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        blocked = None
        if action in ("activate", "shadow", "resume"):  # đọc nguồn ngoài khóa
            row = self.con.execute("SELECT * FROM spm05_monitor WHERE monitor_id=?", (monitor_id,)).fetchone()
            if row and self.iam.domain_in_scope(auth["user"], row["domain"]) and (action == "activate" or row["mode"] != "ACTIVE"):
                blocked = self._why_not_runnable(session_id, row)
        with self._lock:
            row = self.con.execute("SELECT * FROM spm05_monitor WHERE monitor_id=?", (monitor_id,)).fetchone()
            if not row:
                return {"status_code": 404, "error": f"Không tìm thấy monitor {monitor_id}"}
            if not self.iam.domain_in_scope(auth["user"], row["domain"]):
                return {"status_code": 403, "error": "Monitor nằm ngoài phạm vi domain"}
            hist = json.loads(row["history_json"] or "[]")
            src_cfg = hist[-1]["config"] if action == "rollback" and hist else json.loads(row["config_json"] or "{}")
            if action in ("clone", "rollback") and self._mapping_missing(auth["user"], row["asset_fqn"], src_cfg.get("conn_id")):
                return {"status_code": 403, "error_code": "TABLE_NOT_MAPPED", "error": f"Bảng '{row['asset_fqn']}' chưa được gắn với kết nối này. Nhờ quản trị viên gắn bảng trước."}
            if action == "clone":
                new_id = f"MON-{uuid.uuid4().hex[:6].upper()}"
                self.con.execute(
                    "INSERT INTO spm05_monitor("
                    "monitor_id,alert_code,dq_code,name_vi,asset_fqn,column_name,domain,detector,mode,tier,"
                    "owner_id,team_id,config_json,version,history_json,created_by,updated_at,asset_id"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (new_id, row["alert_code"], row["dq_code"], row["name_vi"] + " (Bản sao)",
                     row["asset_fqn"], row["column_name"], row["domain"], row["detector"],
                     "SHADOW", row["tier"], row["owner_id"], row["team_id"], row["config_json"],
                     1, "[]", auth["user"]["user_id"], _now_iso(), row["asset_id"]),
                )
                self._audit(auth["user"]["user_id"], auth["user"]["role"], "clone_monitor", "monitor", new_id, row["domain"],
                            monitor_id, "SHADOW", f"Nhân bản từ {monitor_id} sang SHADOW")
                self.con.commit()
                return {"status_code": 201, "monitor_id": new_id, "mode": "SHADOW"}
            if action == "rollback":
                if not hist:
                    return {"status_code": 400, "error": "Monitor chưa có phiên bản trước để rollback"}
                prev = hist.pop()
                may_activate = "activate_monitor" in auth["user"]["permissions"] and self._connection_is_verified(prev["config"].get("conn_id"))
                if prev["mode"] == "ACTIVE" and not may_activate:
                    prev["mode"] = "SHADOW"  # khôi phục nội dung, không đi vòng qua quyền và điều kiện bật chính thức
                self.con.execute(
                    "UPDATE spm05_monitor SET mode=?, config_json=?, column_name=?, version=?, history_json=?, updated_at=? WHERE monitor_id=?",
                    (prev["mode"], json.dumps(prev["config"], ensure_ascii=False), prev.get("column_name", row["column_name"]), prev["version"], json.dumps(hist, ensure_ascii=False), _now_iso(), monitor_id),
                )
                self._audit(auth["user"]["user_id"], auth["user"]["role"], "rollback_monitor", "monitor", monitor_id, row["domain"],
                            f"v{row['version']}", f"v{prev['version']}", "Rollback phiên bản monitor có xác nhận")
                self.con.commit()
                return {"status_code": 200, "monitor_id": monitor_id, "mode": prev["mode"], "version": prev["version"]}

            mode_map = {"pause": "PAUSED", "disable": "DISABLED", "resume": "SHADOW", "shadow": "SHADOW", "activate": "ACTIVE"}
            if action not in mode_map:
                return {"status_code": 400, "error": f"Hành động monitor không hợp lệ: {action}"}
            if action == "activate" and "activate_monitor" not in auth["user"]["permissions"]:
                return {"status_code": 403, "error": "Chỉ Administrator được phép kích hoạt monitor lên ACTIVE"}
            if action == "activate" and not self._connection_is_verified(json.loads(row["config_json"] or "{}").get("conn_id")):
                return {"status_code": 409, "error_code": "CONNECTION_NOT_VERIFIED", "error": "Kết nối dữ liệu chưa kiểm tra đạt nên chưa bật được giám sát chính thức. Hãy bấm “Kiểm tra lại” ở trang Kết nối dữ liệu."}
            if blocked:
                return blocked
            nxt = mode_map[action]
            hist.append({"version": row["version"], "mode": row["mode"], "config": json.loads(row["config_json"]), "saved_at": row["updated_at"]})
            self.con.execute("UPDATE spm05_monitor SET mode=?, version=version+1, history_json=?, updated_at=? WHERE monitor_id=?",
                             (nxt, json.dumps(hist, ensure_ascii=False), _now_iso(), monitor_id))
            self._audit(auth["user"]["user_id"], auth["user"]["role"], f"monitor_{action}", "monitor", monitor_id, row["domain"],
                        row["mode"], nxt, f"Chuyển monitor {monitor_id} sang {nxt}")
            self.con.commit()
            return {"status_code": 200, "monitor_id": monitor_id, "mode": nxt}

    def get_governance_overview(self, session_id):
        auth = self.iam.authorize(session_id, "view_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        user = auth["user"]
        with self._lock:
            ownerless = [a for a in self.fixture["assets"].values() if not a["owners"] and self.iam.domain_in_scope(user, a["domain"])]
            inactive_owned = [
                a for a in self.fixture["assets"].values()
                if a["owners"] and not any(el.split_owners(a["owners"], self.iam.users_by_id, self.iam.teams_by_id, self._revoked())[:2])
                and self.iam.domain_in_scope(user, a["domain"])
            ]
            gov_items = [dict(r) for r in self.con.execute("SELECT * FROM spm05_governance_item ORDER BY item_id").fetchall()]
            for g in gov_items:
                g["payload"] = json.loads(g.pop("payload_json") or "{}")
            outbox_rows = [dict(r) for r in self.outbox.con.execute("SELECT * FROM notification_delivery ORDER BY created_at DESC LIMIT 30").fetchall()]
            audit_rows = [
                dict(r) for r in self.con.execute("SELECT * FROM spm05_audit ORDER BY audit_id DESC LIMIT 60").fetchall()
                if r["domain"] == "all" or self.iam.domain_in_scope(user, r["domain"])
            ]
            return {
                "status_code": 200,
                "users": [{k:v for k,v in u.items() if k != "session_id"} for u in self.iam.users_by_id.values()],
                "demo_access": ({
                    "units": iam.DEMO_UNITS, "groups": iam.DEMO_GROUPS, "controls": list(iam.LIMITS),
                    "accounts": {uid:self.iam.account(u) for uid,u in self.iam.users_by_id.items()}
                } if not self.production_mode and isinstance(self.iam, iam.SPM05IamDirectory)
                    and "manage_governance" in user["permissions"] else None),
                "teams": list(self.iam.teams_by_id.values()),
                "permission_matrix": self.iam.permission_matrix(),
                "ownerless_assets": ownerless,
                "inactive_owner_assets": inactive_owned,
                "governance_items": gov_items,
                "outbox_deliveries": outbox_rows,
                "provenance_summary": self.get_provenance_summary(user),
                "sync_status": {
                    "mode": "OPENMETADATA_REST_MODE" if self.production_mode else "LOCAL_SYNTHETIC_AND_OM_SIMULATED",
                    "outbox_total": len(outbox_rows),
                    "delivered": sum(1 for x in outbox_rows if x["state"] == "DELIVERED"),
                    "dead_letter": sum(1 for x in outbox_rows if x["state"] == "DEAD_LETTER"),
                    "source_of_truth_note": "User/Team/Ownership/Lineage đồng bộ từ OpenMetadata (chỉ đọc); Policy/SLA/Monitor quản trị bởi EW.",
                },
                "audit_log": audit_rows,
                "can_manage": "manage_governance" in user["permissions"],
                "can_reset_demo": (not self.production_mode) and ("reset_demo" in user["permissions"]),
                "sp21": {
                    "policy_version": self.sp21.policy_version,
                    "teams_count": len(self.sp21.org.list_teams()),
                    "snapshot": self.sp21.catalog.active_snapshot(),
                    "tenant_isolation_supported": False,
                    "q26_status": "OPEN_UNDECIDED",
                },
            }

    # ==========================================================
    # API 9 (SP-21): Khám phá dữ liệu, Cây tổ chức OM & Vì sao có quyền?
    # ==========================================================
    def get_explore_assets(
        self,
        session_id,
        *,
        search="",
        domain="",
        data_product="",
        team="",
        ownership="all",
        asset_type="all",
        service="",
    ):
        auth = self.iam.authorize(session_id, "view_asset")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        user = auth["user"]
        user_teams = set(user.get("teams") or []) | set(self.sp21.org.get_user_effective_teams(user["user_id"]))
        q = (search or "").strip().lower()
        dom_f = (domain or "").strip().lower()
        dp_f = (data_product or "").strip().lower()
        team_f = (team or "").strip()
        svc_f = (service or "").strip().lower()
        own_f = (ownership or "all").strip().lower()
        type_f = (asset_type or "all").strip().lower()

        with self._lock:
            combined: dict[str, dict] = {}
            for fqn, a in self.fixture.get("assets", {}).items():
                aid = str(a.get("asset_id") or fqn)
                parts = fqn.split(".")
                svc_name = a.get("service_name") or (parts[0] if len(parts) >= 4 else "dwh")
                db_name = a.get("database_name") or (parts[1] if len(parts) >= 4 else (parts[0] if len(parts) >= 2 else "default"))
                sch_name = a.get("schema_name") or (parts[2] if len(parts) >= 4 else (parts[1] if len(parts) >= 3 else "public"))
                combined[aid] = {
                    "asset_id": aid,
                    "om_instance": a.get("om_instance") or "",
                    "fqn": fqn,
                    "name": a.get("name") or parts[-1],
                    "asset_type": a.get("asset_type") or a.get("type") or "table",
                    "service_name": svc_name,
                    "database_name": db_name,
                    "schema_name": sch_name,
                    "domain": str(a.get("domain") or "").lower(),
                    "domains": [str(a.get("domain") or "").lower()] if a.get("domain") else [],
                    "data_product": self.iam.domains_by_id.get(a.get("domain", ""), {}).get("data_product", ""),
                    "tier": a.get("tier"),
                    "owners": list(a.get("owners") or []),
                    "team_id": a.get("team_id"),
                    "owner_status": a.get("owner_status") or ("MISSING_OWNER" if not a.get("owners") else "ACTIVE_OWNER"),
                    "domain_status": "MISSING_DOMAIN" if not a.get("domain") else "ASSIGNED",
                    "source": a.get("source") or "DEMO_FIXTURE",
                }
            for ca in self.sp21.catalog.list_assets():
                aid = str(ca["asset_id"])
                fqn = str(ca["fqn"])
                dom_names = [d.get("name", "").lower() for d in (ca.get("domains") or []) if isinstance(d, dict) and d.get("name")]
                dp_names = [d.get("name", "") for d in (ca.get("data_products") or []) if isinstance(d, dict) and d.get("name")]
                own_names = [o.get("name") or o.get("id") for o in (ca.get("owners") or []) if isinstance(o, dict)]
                combined[aid] = {
                    "asset_id": aid,
                    "om_instance": ca.get("om_instance") or "",
                    "fqn": fqn,
                    "name": ca.get("name") or fqn.split(".")[-1],
                    "asset_type": ca.get("asset_type") or "table",
                    "service_name": ca.get("service_name") or "openmetadata",
                    "database_name": ca.get("database_name") or "default",
                    "schema_name": ca.get("schema_name") or "public",
                    "domain": str(ca.get("primary_domain") or "").lower(),
                    "domains": dom_names,
                    "data_product": dp_names[0] if dp_names else "",
                    "tier": ca.get("tier"),
                    "owners": own_names,
                    "team_id": next((o.get("name") for o in (ca.get("owners") or []) if isinstance(o, dict) and str(o.get("type", "")).lower() == "team"), None),
                    "owner_status": ca.get("owner_status") or "MISSING_OWNER",
                    "domain_status": ca.get("domain_status") or "MISSING_DOMAIN",
                    "previous_fqns": ca.get("previous_fqns") or [],
                    "source": ca.get("source") or "OPENMETADATA_REST",
                }

            # Filter EVERY candidate strictly through PDP across ALL domains BEFORE computing facets/counts/tree!
            permitted = [
                item for item in combined.values()
                if self._pdp_allow(
                    user,
                    asset_id=item["asset_id"],
                    domains=item["domains"] or ([item["domain"]] if item["domain"] else []),
                    action="view_asset",
                    asset_type=item["asset_type"],
                )["allowed"]
            ]

            open_incs_by_asset: dict[str, int] = {}
            p1_by_asset: dict[str, int] = {}
            for inc in self._scoped_incidents(user):
                if inc["incident_status"] != "RESOLVED":
                    key = str(inc.get("asset_id") or inc.get("asset_fqn"))
                    open_incs_by_asset[key] = open_incs_by_asset.get(key, 0) + 1
                    if inc["priority"] == "P1":
                        p1_by_asset[key] = p1_by_asset.get(key, 0) + 1

            # Build facets strictly from permitted items
            dom_counts: dict[str, int] = {}
            dp_counts: dict[str, int] = {}
            team_counts: dict[str, int] = {}
            svc_counts: dict[str, int] = {}
            for it in permitted:
                for dm in (it["domains"] or ([it["domain"]] if it["domain"] else ["(chưa gán miền)"])):
                    dom_counts[dm] = dom_counts.get(dm, 0) + 1
                if it["data_product"]:
                    dp_counts[it["data_product"]] = dp_counts.get(it["data_product"], 0) + 1
                if it["team_id"]:
                    team_counts[it["team_id"]] = team_counts.get(it["team_id"], 0) + 1
                svc_counts[it["service_name"]] = svc_counts.get(it["service_name"], 0) + 1

            items = []
            for it in sorted(permitted, key=lambda x: (x["service_name"], x["database_name"], x["schema_name"], x["name"])):
                it_doms = set(it["domains"] or ([it["domain"]] if it["domain"] else []))
                if dom_f and dom_f not in it_doms and not (dom_f == "(chưa gán miền)" and not it_doms):
                    continue
                if dp_f and dp_f not in it["data_product"].lower():
                    continue
                if team_f and it["team_id"] != team_f and team_f not in (it["owners"] or []):
                    continue
                if svc_f and it["service_name"].lower() != svc_f:
                    continue
                if type_f and type_f != "all" and it["asset_type"].lower() != type_f:
                    continue
                if own_f == "mine" and user["user_id"] not in (it["owners"] or []):
                    continue
                if own_f == "my_team":
                    eff_inst_teams = set(user.get("teams") or []) | set(self.sp21.org.get_user_effective_teams(user["user_id"], om_instance=(it.get("om_instance") or None)))
                    if not ((it["team_id"] and it["team_id"] in eff_inst_teams) or bool(set(it["owners"] or []) & eff_inst_teams)):
                        continue
                if q and q not in (it["name"] + " " + it["fqn"] + " " + it["asset_id"] + " " + " ".join(it["domains"])).lower():
                    continue
                items.append({
                    **it,
                    # F-104: Count incidents strictly by stable asset_id (never fallback to FQN).
                    "open_incident_count": open_incs_by_asset.get(it["asset_id"], 0),
                    "p1_count": p1_by_asset.get(it["asset_id"], 0),
                })

            # Build nested tree Service -> Database -> Schema -> Table (plus pipelines & dashboards)
            tree_services: dict[str, dict] = {}
            pipelines_out = []
            dashboards_out = []
            for it in items:
                if it["asset_type"] == "pipeline":
                    pipelines_out.append(it)
                    continue
                if it["asset_type"] == "dashboard":
                    dashboards_out.append(it)
                    continue
                s_node = tree_services.setdefault(it["service_name"], {"name": it["service_name"], "databases": {}})
                d_node = s_node["databases"].setdefault(it["database_name"], {"name": it["database_name"], "schemas": {}})
                sc_node = d_node["schemas"].setdefault(it["schema_name"], {"name": it["schema_name"], "assets": []})
                sc_node["assets"].append({"asset_id": it["asset_id"], "fqn": it["fqn"], "name": it["name"], "open_incident_count": it["open_incident_count"], "p1_count": it["p1_count"]})

            tree_list = [
                {
                    "name": s["name"],
                    "databases": [
                        {
                            "name": d["name"],
                            "schemas": [{"name": sc["name"], "assets": sc["assets"]} for sc in d["schemas"].values()],
                        }
                        for d in s["databases"].values()
                    ],
                }
                for s in tree_services.values()
            ]
            return {
                "status_code": 200,
                "items": items,
                "total": len(items),
                "total_permitted": len(permitted),
                "tree": {"services": tree_list, "pipelines": pipelines_out, "dashboards": dashboards_out},
                "facets": {
                    "domains": [{"id": k, "count": v} for k, v in sorted(dom_counts.items())],
                    "data_products": [{"id": k, "count": v} for k, v in sorted(dp_counts.items())],
                    "teams": [{"id": k, "count": v} for k, v in sorted(team_counts.items())],
                    "services": [{"id": k, "count": v} for k, v in sorted(svc_counts.items())],
                },
                "policy_version": self.sp21.policy_version,
                "snapshot": self.sp21.catalog.active_snapshot(),
                "q26_status": "OPEN_UNDECIDED",
            }

    def get_governance_org(self, session_id, *, om_instance=None):
        auth = self.iam.authorize(session_id, "view_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        teams = self.sp21.org.list_teams(om_instance=om_instance)
        users = self.sp21.org.list_users_with_bindings(om_instance=om_instance)
        snap = self.sp21.catalog.active_snapshot(om_instance=om_instance)
        policies = self.sp21.pdp.list_policy_rules()
        roles = [
            {
                "om_role_name": om_r,
                "ew_role_provisional": ew_r,
                "mapping_status": "PROVISIONAL_Q26_OPEN",
                "ew_permissions": sorted(iam.ROLE_PERMISSIONS.get(ew_r, frozenset())),
            }
            for om_r, ew_r in sorted(sp21_mod.PROVISIONAL_OM_ROLE_MAP.items())
        ]
        # Nếu UI demo chưa gọi sync_om_contract, trả kèm nhãn nguồn rõ ràng (không giả là OM thật)
        source_mode = "OM_SYNCED_SNAPSHOT" if snap else ("DEMO_CONTRACT_READY" if not self.production_mode else "UNSYNCED_PRODUCTION")
        return {
            "status_code": 200,
            "source_mode": source_mode,
            "teams": teams,
            "users": users,
            "roles": roles,
            "policies": policies,
            "snapshot": snap,
            "unsupported_capabilities": (snap.get("unsupported_capabilities") if snap else []),
            "tenant_isolation_supported": False,
            "business_unit_note": "BusinessUnit chỉ là cấp tổ chức trong OpenMetadata, KHÔNG phải ranh giới cô lập multi-tenant.",
            "q26_status": "OPEN_UNDECIDED",
            "policy_version": self.sp21.policy_version,
            "read_only_from_om": True,
            "demo_users": (
                [{"user_id": u["user_id"], "display_name": u["display_name"], "role": u["role"], "teams": u.get("teams", []), "domains": u.get("domains", [])}
                 for u in self.iam.users_by_id.values()]
                if not self.production_mode else []
            ),
            "demo_assets": (
                [{"asset_id": a.get("asset_id"), "fqn": a.get("fqn"), "domain": a.get("domain")}
                 for a in sorted(self.fixture.get("assets", {}).values(), key=lambda x: x.get("fqn", ""))[:50]
                 if self._pdp_allow(auth["user"], asset_id=a.get("asset_id"), domain=a.get("domain"), action="view_asset")["allowed"]]
                if not self.production_mode else []
            ),
            "actions": sorted({a for grp in sp21_mod.ACTION_GROUPS.values() for a in grp} | {"view_raw_rows"}),
        }

    def check_permission_explain(self, session_id, body):
        user = self.iam.resolve_session(session_id)
        if not user:
            return {"status_code": 401, "error": "Phiên đăng nhập không hợp lệ hoặc đã hết hạn."}
        target_uid = str((body or {}).get("target_user_id") or user["user_id"]).strip()
        asset_id = str((body or {}).get("asset_id") or (body or {}).get("asset_fqn") or "").strip()
        om_inst = str((body or {}).get("om_instance") or "").strip() or None
        asset_type = str((body or {}).get("asset_type") or "table").strip()
        action = str((body or {}).get("action") or "view_asset").strip()
        if not asset_id:
            return {"status_code": 400, "error": "Bắt buộc chọn tài sản (asset_id hoặc asset_fqn)."}
        res = self.sp21.pdp.explain_access(
            user, target_user_id=target_uid, asset_id=asset_id, asset_type=asset_type, action=action, om_instance=om_inst,
        )
        with self._lock:
            self._audit(
                user["user_id"], user["role"], "sp21_permission_explain",
                "permission_check", f"{target_uid}:{action}", "all",
                None, str(res.get("decision") or res.get("status_code")),
                f"Tra cứu quyền '{action}' cho '{target_uid}' trên tài sản (redacted={res.get('asset_metadata_redacted')})",
            )
            self.con.commit()
        return res

    def sync_om_contract(self, session_id, body):
        auth = self.iam.authorize(session_id, "manage_sync")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        b = body or {}
        if b.get("load_demo_fixture"):
            if self.production_mode:
                return {"status_code": 403, "error": "Cấm nạp OM_CONTRACT_FIXTURE_DEMO ở chế độ production."}
            res = self.sp21.load_demo_contract_fixture()
            with self._lock:
                self._audit(auth["user"]["user_id"], auth["user"]["role"], "sp21_load_demo_contract", "openmetadata_org", "demo-sp21", "all", None, "LOADED", f"Nạp {res.get('teams_count')} team và {res.get('users_count')} user mẫu hợp đồng")
                self.con.commit()
            return res
        # F-108: Unify OpenMetadata bot token reference and approved server check with SP-19.
        with self._lock:
            section = self.config_store.get_section("openmetadata_connection")
        cfg_val = dict(section.get("value") or {})
        if not cfg_val.get("base_url") and self.om_base_url:
            cfg_val["base_url"] = self.om_base_url
        resolved = pilot.resolve_approved_om_client_config(cfg_val, self.om_trusted_root, self.production_mode)
        if not resolved["ok"]:
            with self._lock:
                self._audit(
                    auth["user"]["user_id"], auth["user"]["role"], "sp21_om_sync_blocked",
                    "openmetadata", str(cfg_val.get("base_url") or "unconfigured"), "all",
                    None, resolved["verification_status"], resolved["error"],
                )
                self.con.commit()
            return {
                "status_code": resolved["http_status"],
                "error_code": resolved["verification_status"],
                "error": resolved["error"],
            }
        ad = om_adapter.OpenMetadataAdapter(base_url=resolved["base_url"], jwt_token=resolved["token"])
        mode = str(b.get("mode") or "full")
        om_inst = str(b.get("om_instance") or "default")
        with self._om_sync_lock:
            res = self.sp21.catalog.sync_from_adapter(
                ad, om_instance=om_inst, mode=mode, now_ms=self.clock.now_ms(),
                created_by=auth["user"]["user_id"],
            )
        return {"status_code": 200 if res.get("status") == "PUBLISHED" else 502, **res}

    def replay_outbox_delivery(self, session_id, delivery_id, *, extra_attempts=2):
        """SP-06 (Vai trò 5): Replay bản ghi DEAD_LETTER/FAILED trong Outbox có kiểm quyền & ghi audit."""
        auth = self.iam.authorize(session_id, "manage_sync")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        with self._lock:
            try:
                rec = self.outbox.manual_replay_dead_letter(delivery_id, auth["user"]["user_id"], extra_attempts=extra_attempts)
            except KeyError as exc:
                return {"status_code": 404, "error": str(exc)}
            except ValueError as exc:
                return {"status_code": 400, "error": str(exc)}
            self._audit(auth["user"]["user_id"], auth["user"]["role"], "replay_outbox_dlq", "delivery", delivery_id, "all",
                        "DEAD_LETTER", rec["state"], f"Đưa bản ghi {delivery_id} quay lại hàng đợi gửi")
            self.con.commit()
            return {"status_code": 200, "delivery": rec}

    def reset_demo(self, session_id, *, confirmed=False):
        if self.production_mode:
            return {"status_code": 403, "error": "Cấm đặt lại dữ liệu demo ở chế độ Production"}
        auth = self.iam.authorize(session_id, "reset_demo")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        if not confirmed:
            return {"status_code": 400, "error": "Bắt buộc xác nhận trước khi đặt lại dữ liệu demo"}
        with self._lock:
            self.source_db.reset_all()
            self.outbox.con.executescript("DELETE FROM notification_delivery; DELETE FROM notification_delivery_audit;")
            self.outbox.con.commit()
            self._seed_demo_dataset()
            return {"status_code": 200, "message": "Đã đặt lại toàn bộ dữ liệu demo về trạng thái ban đầu"}

    # ==========================================================
    # SP-07 APIs: Configuration Center (12 phân hệ), Multi-DB, OM Sync & Scheduler
    # ==========================================================
    def get_config_center(self, session_id):
        """Agent 6: Trả toàn bộ 12 phân hệ cấu hình kèm quyền chỉnh sửa và lịch sử phiên bản."""
        auth = self.iam.authorize(session_id, "view_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        user = auth["user"]
        with self._lock:
            sections = self.config_store.list_all_sections()
            conns = self.config_store.list_connections()
            dialects = self.config_store.connector.list_supported_dialects()
            history = self.config_store.list_history(limit=40)
            sched_st = self.scheduler.get_status(limit=25)
            assets_owner = []
            # SP24-F14: lọc phạm vi trước khi cắt danh sách, nếu không người dùng có thể không thấy bảng của chính mình
            in_scope = [a for a in self.fixture["assets"].values() if self.iam.domain_in_scope(user, a.get("domain"))]
            # UX-08: bảng nghiệp vụ và bảng quan trọng lên trước, schema hệ thống của CSDL xuống cuối
            in_scope.sort(key=lambda a: (any(x in str(a.get("fqn")).split(".") for x in sp17_mod.SYSTEM_SCHEMAS), a.get("tier") or 9, str(a.get("fqn"))))
            for a in in_scope[:300]:
                owners = a.get("owners") or []
                active_owners = sum(el.split_owners(owners, self.iam.users_by_id, self.iam.teams_by_id, self._revoked())[:2], [])
                ost = "MISSING_OWNER" if not owners else ("INACTIVE_OWNER_ONLY" if not active_owners else ("MULTI_OWNER_ACTIVE" if len(active_owners) > 1 else "ACTIVE_OWNER"))
                assets_owner.append({
                    "fqn": a.get("fqn"), "name": a.get("name"), "domain": a.get("domain"),
                    "tier": a.get("tier", 3), "owners": owners, "owner_status": ost, "team_id": a.get("team_id"),
                })
            return {
                "status_code": 200,
                "sections": sections,
                "supported_dialects": dialects,
                "db_connections": conns,
                "assets_ownership": assets_owner,
                "assets_ownership_total": len(in_scope),
                "templates_count": len(self.catalog_doc.get("templates") or []),
                "agent_options": {
                    "tools": [{"code": k, "label": v["label_vi"]} for k, v in sp18_mod.ALLOWED_PLAN_TOOLS.items()],
                    "writes": [{"code": k, "label": v} for k, v in sp22_ai.WRITE_ACTIONS.items()],
                },
                "notification_runtime": self._notification_runtime(),
                "scheduler": sched_st,
                "history": history,
                "om_runtime": {
                    "connected": isinstance(self.iam, rest_iam_mod.OpenMetadataRestIamCatalog) and bool(self.iam.last_synced_at),
                    "rest_enabled": isinstance(self.iam, rest_iam_mod.OpenMetadataRestIamCatalog),
                    "can_sync": "manage_sync" in user["permissions"],
                    "observed_version": getattr(self.iam, "om_version", None),
                    "om_version": self.om_version,
                    "om_base_url": self.om_base_url or "",
                    "last_synced_at": getattr(self.iam, "last_synced_at", None),
                    "last_sync_mode": getattr(self.iam, "last_sync_mode", "offline_demo"),
                    "pipelines_count": len(self.fixture.get("pipelines") or []),
                    "dashboards_count": len(self.fixture.get("dashboards") or []),
                },
                "can_manage": "manage_governance" in user["permissions"],
                "can_run_scheduler": ("manage_sync" in user["permissions"]) or ("configure_monitor" in user["permissions"]),
            }

    def update_config_section(self, session_id, section, payload, *, reason=""):
        auth = self.iam.authorize(session_id, "manage_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        try:
            if section == "openmetadata_connection" and self.production_mode:
                pilot.root_url(payload.get("base_url"), production=True)
                pilot.root_url(payload.get("public_url"), production=True)
            updated = self.config_store.update_section(section, payload, actor_id=auth["user"]["user_id"], reason=reason)
        except (ValueError, KeyError) as exc:
            return {"status_code": 400, "error": str(exc)}
        with self._lock:
            self._apply_live_config_to_runtime()
            self._audit(auth["user"]["user_id"], auth["user"]["role"], "update_config_section", "config", section, "all",
                        f"v{updated['version'] - 1}", f"v{updated['version']}", f"Cập nhật cấu hình '{section}': {reason}")
            self.con.commit()
        return {"status_code": 200, **updated}

    def rollback_config_history(self, session_id, history_id, *, reason=""):
        auth = self.iam.authorize(session_id, "manage_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        try:
            restored = self.config_store.rollback_history(history_id, actor_id=auth["user"]["user_id"], reason=reason)
        except (ValueError, KeyError) as exc:
            return {"status_code": 400, "error": str(exc)}
        with self._lock:
            self._apply_live_config_to_runtime()
            self._audit(auth["user"]["user_id"], auth["user"]["role"], "rollback_config", "config", restored["section"], "all",
                        f"history#{history_id}", f"v{restored['version']}", f"Rollback cấu hình '{restored['section']}'")
            self.con.commit()
        return {"status_code": 200, **restored}

    def test_openmetadata_connection(self, session_id, mode="version"):
        auth = self.iam.authorize(session_id, "manage_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        with self._lock:
            section = self.config_store.get_section("openmetadata_connection")
        result = pilot.inspect_catalog(section["value"], mode, self.om_trusted_root, self.production_mode)
        actor = auth["user"]
        with self._lock:
            self._audit(actor["user_id"], actor["role"], "om_" + mode, "openmetadata",
                        "pilot", "all", None, result["verification_status"],
                        f"v{section['version']} · {result.get('tables', 0)} bảng · không ghi OpenMetadata")
            self.con.commit()
        return {"status_code": 200, **result, "config_version": section["version"]}

    def sync_openmetadata(self, session_id, *, force=True, incremental=False):
        """Agent 1: Kích hoạt đồng bộ OpenMetadata REST Catalog vào runtime sống."""
        auth = self.iam.authorize(session_id, "manage_sync")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        if not isinstance(self.iam, rest_iam_mod.OpenMetadataRestIamCatalog):
            return {"status_code": 400, "error": "Dịch vụ đang chạy chế độ Demo Offline — cần cấu hình OpenMetadataRestIamCatalog để đồng bộ REST"}
        with self._om_sync_lock, self._lock:
            res = self.iam.sync_if_stale(force=bool(force), incremental=bool(incremental))
            self._refresh_fixture_from_rest_catalog()
            sp21_sync = None
            if getattr(self.iam, "adapter", None) is not None and not res.get("cached"):
                sp21_sync = self.sp21.catalog.sync_from_adapter(
                    self.iam.adapter,
                    om_instance=self._om_instance(),
                    mode="incremental" if incremental else "full",
                    now_ms=self.clock.now_ms(),
                    created_by=auth["user"]["user_id"],
                )
                self.om_tests.refresh()
            self._audit(auth["user"]["user_id"], auth["user"]["role"], "sync_openmetadata", "openmetadata", self.om_base_url or "om", "all",
                        None, res.get("sync_mode", "full"), f"Đồng bộ OM: {res.get('tables', 0)} bảng, {res.get('users', 0)} user, {res.get('pipelines', 0)} pipeline, {res.get('dashboards', 0)} dashboard")
            self.con.commit()
            out = {"status_code": 200, "sync": res}
            if sp21_sync is not None:
                out["sp21_sync"] = sp21_sync
                if sp21_sync["status"] != "PUBLISHED":
                    out["warning"] = f"Đã cập nhật người dùng và bảng, nhưng cây tổ chức chưa đồng bộ được: {sp21_sync.get('error', '')}"
            return out

    def _om_instance(self):
        return str(getattr(self.iam, "om_instance", None) or "default")

    def refresh_openmetadata(self, *, publish_org=True):
        """DEC-68: một lần làm mới tự động. Gọi mạng ngoài khóa để không chặn người dùng."""
        with self._om_sync_lock:
            # DEC-79: đọc lại lineage theo chu kỳ dài hơn danh sách bảng vì mỗi bảng tốn một lần gọi
            self.iam.sync_all(include_lineage=time.time() - getattr(self.iam, "lineage_read_at", 0.0) >= LINEAGE_REFRESH_S)
            with self._lock:
                self._refresh_fixture_from_rest_catalog()
            if not publish_org:
                return None
            self.om_tests.refresh()  # chỉ tiến trình web, để một kết quả lỗi không mở hai sự cố
            res = self.sp21.catalog.sync_from_adapter(
                self.iam.adapter, om_instance=self._om_instance(), now_ms=self.clock.now_ms(), created_by="system", skip_unchanged=True)
        if res["status"] != "PUBLISHED":
            raise RuntimeError(f"Cây tổ chức chưa đồng bộ được: {res['error']}")
        return res

    def start_om_refresh(self, *, publish_org=True):
        """Chỉ tiến trình web ghi cây tổ chức; scheduler và outbox chỉ làm mới người dùng, bảng trong bộ nhớ của mình."""
        if not isinstance(self.iam, rest_iam_mod.OpenMetadataRestIamCatalog) or self.iam.adapter is None:
            return
        snap = self.sp21.catalog.active_snapshot(self._om_instance())
        if snap:  # khởi động lại không làm bản đã hết hạn dùng được trở lại
            self.sp21.pdp.set_policy_snapshot_expiry(snap["expires_at_ms"], om_instance=self._om_instance())

        def _loop():
            while not self._om_refresh_stop.is_set():
                wait_s = sp21_mod.SNAPSHOT_TTL_S / 3  # lỗi hai lần liên tiếp vẫn còn lần thứ ba trước khi hết hạn
                try:
                    self.refresh_openmetadata(publish_org=publish_org)
                    wait_s = min(wait_s, float(self.config_store.get_section("openmetadata_connection")["value"].get("sync_interval_s") or wait_s))
                except Exception:
                    logger.exception("Chưa làm mới được dữ liệu OpenMetadata, sẽ thử lại")
                self._om_refresh_stop.wait(wait_s)

        self._om_refresh_thread = threading.Thread(target=_loop, name="om-refresh", daemon=True)
        self._om_refresh_thread.start()

    def _public_connection(self, conn_id, *, can_manage=True):
        rec = self.config_store.get_connection(conn_id)
        return sp17_mod.sanitize_connection_for_role(
            {**rec, **self.config_store.secret_info().get(conn_id, {})}, can_manage=can_manage,
            ver_log=self.sp17_sources._latest_verifications_by_conn().get(conn_id),
            last_meas=self.sp17_sources._latest_measurement_by_conn().get(conn_id),
        )

    def upsert_db_connection(self, session_id, body):
        auth = self.iam.authorize(session_id, "manage_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        body = dict(body or {})
        verify = bool(body.pop("verify", False))
        try:
            rec = self.config_store.upsert_connection(body, actor_id=auth["user"]["user_id"])
        except ValueError as exc:
            return {"status_code": 400, "error": str(exc), "field": getattr(exc, "field", "")}
        pw_note = ", đã đổi mật khẩu" if body.get("password") else ""
        with self._lock:
            self._audit(auth["user"]["user_id"], auth["user"]["role"], "upsert_db_connection", "db_connection", rec["conn_id"], "all",
                        None, rec["db_type"], f"Lưu kết nối CSDL {rec['name']} ({rec['db_type']}, {rec['verification_status']}{pw_note})")
            self.con.commit()
        out = {"status_code": 201}
        if verify:
            out["probe"] = self.probe_saved_db_connection(session_id, rec["conn_id"])
        # giữ khóa verification_status của bản ghi như hợp đồng cũ; config trả ra không có tham chiếu bí mật
        return {**out, "connection": {**self._public_connection(rec["conn_id"]), "verification_status": self.config_store.get_connection(rec["conn_id"])["verification_status"]}}

    def probe_db_connection(self, session_id, body):
        """REQ-02: kiểm tra biểu mẫu CHƯA lưu; không ghi cấu hình, không ghi mật khẩu."""
        auth = self.iam.authorize(session_id, "manage_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        try:
            cfg, prev, password = self.config_store.prepare_connection({**(body or {}), "name": (body or {}).get("name") or "Kiểm tra kết nối"})
            if password:
                cfg[sp22_conn.RUNTIME_SECRET_KEY] = sp22_conn.RuntimeSecret(password)
            elif cfg.get("secret_version"):
                cfg = self.config_store.runtime_config({**prev, "config": cfg}, allow_disabled=True)
        except ValueError as exc:
            return {"status_code": 400, "error": str(exc), "field": getattr(exc, "field", "")}
        res = sp22_conn.probe_connection(self.config_store.connector, cfg)
        with self._lock:
            self._audit(auth["user"]["user_id"], auth["user"]["role"], "probe_db_connection", "db_connection", str((body or {}).get("conn_id") or "(chưa lưu)"), "all",
                        None, res["verification_status"], f"Kiểm tra kết nối {cfg['db_type']} tới {cfg.get('host') or cfg.get('path')}:{cfg.get('port') or ''} trước khi lưu: {'đạt' if res['ok'] else res['cause']}")
            self.con.commit()
        return {"status_code": 200, **res}

    def probe_saved_db_connection(self, session_id, conn_id):
        auth = self.iam.authorize(session_id, "manage_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        try:
            res = self.config_store.probe_saved_connection(conn_id)
        except KeyError as exc:
            return {"status_code": 404, "error": str(exc.args[0])}
        self.sp17_sources.record_verification(
            conn_id=conn_id, conn_cfg=self.config_store.get_connection(conn_id)["config"],
            result={k: v for k, v in res.items() if k not in ("tables", "steps")}, actor_id=auth["user"]["user_id"], mode="live_access")
        with self._lock:
            self._audit(auth["user"]["user_id"], auth["user"]["role"], "test_db_live_access", "db_connection", conn_id, "all",
                        None, res["verification_status"], f"Kiểm tra lại kết nối {conn_id}: {'đạt' if res['ok'] else res['cause']}")
            self.con.commit()
        return {"status_code": 200, **res}

    def _monitors_using_connection(self, conn_id):
        out = []
        for r in self.con.execute("SELECT monitor_id, name_vi, mode, config_json FROM spm05_monitor").fetchall():
            if json.loads(r["config_json"] or "{}").get("conn_id") == conn_id:
                out.append({"monitor_id": r["monitor_id"], "name": r["name_vi"], "mode": r["mode"]})
        return out

    def set_db_connection_state(self, session_id, conn_id, action):
        """Tắt, bật hoặc xóa kết nối. Xóa bị chặn khi còn giám sát hoặc bảng OpenMetadata đang dùng."""
        auth = self.iam.authorize(session_id, "manage_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        if action not in ("enable", "disable", "delete"):
            return {"status_code": 400, "error": f"Thao tác kết nối không hợp lệ: {action}"}
        with self._lock:
            rec = self.config_store.get_connection(conn_id)
            if not rec:
                return {"status_code": 404, "error": f"Không tìm thấy kết nối '{conn_id}'"}
            used = self._monitors_using_connection(conn_id)
            if action == "delete":
                mapped = self.con.execute("SELECT COUNT(*) AS c FROM sp17_om_source_mapping WHERE conn_id=? AND status != 'ROLLED_BACK'", (conn_id,)).fetchone()["c"]
                live = [m for m in used if m["mode"] != "DISABLED"]
                if live or mapped:
                    return {"status_code": 409, "error_code": "CONNECTION_IN_USE", "monitors": live, "mapping_count": int(mapped),
                            "error": f"Chưa xóa được: {len(live)} giám sát và {int(mapped)} bảng OpenMetadata đang dùng kết nối này. Hãy tắt giám sát hoặc gỡ liên kết trước."}
                self.config_store.delete_connection(conn_id)
            else:
                self.config_store.set_connection_enabled(conn_id, action == "enable")
            self._audit(auth["user"]["user_id"], auth["user"]["role"], f"{action}_db_connection", "db_connection", conn_id, "all",
                        rec["status"], {"enable": "CONFIGURED", "disable": "DISABLED", "delete": None}[action],
                        f"{ {'enable': 'Bật', 'disable': 'Tắt', 'delete': 'Xóa'}[action] } kết nối {rec['name']}")
            self.con.commit()
        return {"status_code": 200, "conn_id": conn_id, "action": action, "affected_monitors": used}

    def test_db_connection(self, session_id, conn_id, *, live_access=False):
        auth = self.iam.authorize(session_id, "view_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        try:
            res = self.config_store.test_saved_connection(conn_id, live_access=bool(live_access))
        except KeyError as exc:
            return {"status_code": 404, "error": str(exc)}
        except ValueError as exc:
            return {"status_code": 400, "error": str(exc), "field": "password"}
        conn = self.config_store.get_connection(conn_id)
        if conn:
            vid = self.sp17_sources.record_verification(
                conn_id=conn_id,
                conn_cfg=conn["config"],
                result=res,
                actor_id=auth["user"]["user_id"],
                mode="live_access" if live_access else res.get("mode", "config_check"),
            )
            res["verify_id"] = vid
            with self._lock:
                self._audit(
                    auth["user"]["user_id"], auth["user"]["role"],
                    "test_db_live_access" if live_access else "test_db_config",
                    "db_connection", conn_id, "all",
                    None, res.get("verification_status", "UNVERIFIED"),
                    f"Kiểm tra {'truy cập thật' if live_access else 'cấu hình'} kết nối {conn_id}: ok={res.get('ok')}",
                )
                self.con.commit()
        return {"status_code": 200, **res}

    def discover_db_connection(self, session_id, conn_id, *, schema_filter="", search="", limit=50, offset=0, live_access=False):
        # SP-17: cho phép Data Engineer (configure_monitor) khám phá bảng trên nguồn đã được Admin duyệt
        a_gov = self.iam.authorize(session_id, "view_governance")
        a_mon = self.iam.authorize(session_id, "configure_monitor")
        if not a_gov["allowed"] and not a_mon["allowed"]:
            return {"status_code": a_gov["status_code"], "error": a_gov["reason"]}
        try:
            res = self.config_store.discover_saved_connection(
                conn_id,
                schema_filter=schema_filter,
                search=search,
                limit=limit,
                offset=offset,
                live_access=bool(live_access),
                allow_disabled="manage_governance" in (a_gov if a_gov["allowed"] else a_mon)["user"]["permissions"],
            )
        except KeyError as exc:
            return {"status_code": 404, "error": str(exc)}
        except ValueError as exc:
            return {"status_code": 400, "error": str(exc), "field": "password"}
        return {"status_code": 200, **res}

    # SP-17 APIs: OpenMetadata-First Source Import & Mapping
    def get_sources_overview(self, session_id):
        return self.sp17_sources.get_sources_overview(session_id)

    def browse_om_catalog(self, session_id, *, level="table", service_name="", database_name="", schema_name="", search="", page=1, page_size=20):
        return self.sp17_sources.browse_om_catalog(
            session_id, level=level, service_name=service_name, database_name=database_name,
            schema_name=schema_name, search=search, page=page, page_size=page_size,
        )

    def preview_om_import(self, session_id, body):
        return self.sp17_sources.preview_om_import(session_id, body)

    def commit_om_import(self, session_id, body):
        return self.sp17_sources.commit_om_import(session_id, body)

    def register_local_table(self, session_id, body):
        return self.sp17_sources.register_local_table(session_id, body)

    def rollback_om_mapping(self, session_id, mapping_id, *, reason=""):
        return self.sp17_sources.rollback_mapping(session_id, mapping_id, reason=reason)

    def get_scheduler_status(self, session_id):
        auth = self.iam.authorize(session_id, "view_monitors")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        return {"status_code": 200, **self.scheduler.get_status(limit=30)}

    def _monitors_in_scope(self, user, monitor_ids):
        """SP24-F06: chỉ chạy giám sát thuộc miền của người bấm. Trả (danh sách được chạy, lỗi)."""
        with self._lock:
            rows = self.con.execute("SELECT monitor_id, domain FROM spm05_monitor ORDER BY monitor_id").fetchall()
        mine = [r["monitor_id"] for r in rows if self.iam.domain_in_scope(user, r["domain"])]
        outside = {r["monitor_id"] for r in rows} - set(mine)
        if (monitor_ids and outside.intersection(monitor_ids)) or (not monitor_ids and outside and not mine):
            return [], {"status_code": 403, "error": "Giám sát nằm ngoài phạm vi miền dữ liệu của bạn."}
        return list(monitor_ids or mine), None

    def run_scheduler_cycle(self, session_id, *, observed_for=None, force_rerun=False, monitor_ids=None):
        auth = self.iam.authorize(session_id, "configure_monitor")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        monitor_ids, err = self._monitors_in_scope(auth["user"], monitor_ids)
        if err:
            return err
        res = self.scheduler.run_cycle(
            trigger_type="manual",
            observed_for=observed_for,
            monitor_ids=monitor_ids,
            force_rerun=bool(force_rerun),
            actor_id=auth["user"]["user_id"],
        )
        return res

    def run_single_monitor(self, session_id, monitor_id, *, observed_for=None, force_rerun=True):
        auth = self.iam.authorize(session_id, "configure_monitor")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        _, err = self._monitors_in_scope(auth["user"], [monitor_id])
        if err:
            return err
        try:
            res = self.scheduler.run_single_monitor(
                monitor_id,
                trigger_type="rerun" if force_rerun else "manual",
                observed_for=observed_for,
                force_rerun=bool(force_rerun),
                actor_id=auth["user"]["user_id"],
            )
            if res.get("status") in ("UNAVAILABLE", "SHADOW_UNAVAILABLE", "TIMEOUT", "SHADOW_TIMEOUT", "RETRY_EXHAUSTED"):
                res = {**res, "cause": sp22_conn.explain_run_failure(str((res.get("evaluated") or {}).get("detail") or res.get("detail") or ""))}
            return {"status_code": 200, **res}
        except KeyError as exc:
            return {"status_code": 404, "error": str(exc)}

    def _notification_runtime(self):
        """Kênh nào máy chủ đã khai báo địa chỉ. Địa chỉ webhook là bí mật nên chỉ trả có/không."""
        return {"oncall_chat": bool(os.environ.get("DQ_WEBHOOK_URL")), "email": bool(os.environ.get("DQ_SMTP_HOST") and os.environ.get("DQ_SMTP_TO")), "kafka": bool(os.environ.get("DQ_KAFKA_BROKERS")),
                dr.OM_CHANNEL: self.om_alerts.adapter() is not None}

    def om_alerts_overview(self, session_id):
        auth = self.iam.authorize(session_id, "manage_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        return {"status_code": 200, **self.om_alerts.overview()}

    def create_om_alert(self, session_id, body):
        auth = self.iam.authorize(session_id, "manage_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        res = self.om_alerts.create(body or {})
        with self._lock:
            self._audit(auth["user"]["user_id"], auth["user"]["role"], "om_alert_create", "openmetadata", res.get("name") or "alert", str(body.get("domain") or "all"),
                        None, "CREATED" if res["status_code"] == 200 else "FAILED", res.get("error") or f"Tạo cảnh báo “{body.get('title')}” trong OpenMetadata")
            self.con.commit()
        return res

    def send_test_notification(self, session_id, body):
        """Gửi một tin thử qua đúng kênh đang cấu hình; người bấm thấy ngay kết quả thật (R-23)."""
        auth = self.iam.authorize(session_id, "manage_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        channel = str(body.get("channel") or "")
        if channel not in self._notification_runtime() or channel == dr.OM_CHANNEL:  # OpenMetadata gửi thử ngay trong màn hình cảnh báo của nó
            return {"status_code": 400, "field": "channel", "error": "Kênh thông báo không hợp lệ."}
        actor = auth["user"]
        if not self.production_mode:
            res = {"sent": False, "cause": "Bản thử nghiệm không gửi thông báo ra ngoài."}
        elif not self._notification_runtime()[channel]:
            res = {"sent": False, "cause": "Máy chủ chưa khai báo địa chỉ của kênh này."}
        else:
            # Tin thử không đi qua chế độ mô phỏng: người bấm cần biết kênh có gửi được thật không
            tr = sp08_core.ProductionNotificationTransport(
                dry_run=False, webhook_url=os.environ.get("DQ_WEBHOOK_URL") or None, smtp_host=os.environ.get("DQ_SMTP_HOST") or None,
                kafka_brokers=os.environ.get("DQ_KAFKA_BROKERS") or None, kafka_topic=os.environ.get("DQ_KAFKA_TOPIC", "dq.alerts.out"),
            )
            try:
                r = tr.send(channel=channel, idempotency_key=f"test-{uuid.uuid4().hex}", priority="P3", recipient=actor["user_id"], message="Tin thử từ hệ thống cảnh báo sớm chất lượng dữ liệu.")
                res = {"sent": bool(r.ok), "cause": "" if r.ok else "Kênh không nhận tin. Xem chi tiết kỹ thuật.", "technical_detail": str(r.error or "")[:500]}
            except Exception as exc:  # lỗi mạng/thư viện của từng kênh: trả nguyên nhân cho người bấm, không làm hỏng trang
                res = {"sent": False, "cause": "Không gửi được qua kênh này.", "technical_detail": f"{type(exc).__name__}: {exc}"[:500]}
        with self._lock:
            self._audit(actor["user_id"], actor["role"], "notification_test", "config", channel, "all", None, "SENT" if res["sent"] else "FAILED", res.get("cause") or "Đã gửi tin thử")
            self.con.commit()
        return {"status_code": 200, "channel": channel, **res}

    def test_ai_gateway(self, session_id):
        """SP-12A (Agent 7): KHÔNG trả ok=True khi chưa cấu hình AI Gateway; tách rõ CONFIG_VALID vs kiểm chứng sống."""
        auth = self.iam.authorize(session_id, "manage_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        cfg = self.config_store.get_section("ai_gateway")["value"]
        url = (cfg.get("gateway_url") or "").strip()
        if not url:
            return {
                "status_code": 200,
                "ok": False,
                "verification_status": "NOT_CONFIGURED",
                "error_code": "AI_NOT_CONFIGURED",
                "mode": "NOT_CONFIGURED",
                "error": "Chưa cấu hình URL AI Gateway. Người dùng có thể tự thiết lập kết nối LLM tại Cài đặt cá nhân → Kết nối AI.",
            }
        try:
            gw_mod.validate_gateway_url(url, allowed_hosts=cfg.get("allowed_hosts") or None, production_mode=self.production_mode)
            return {
                "status_code": 200,
                "ok": True,
                "verification_status": "CONFIG_VALID",
                "mode": "CONFIG_VALID",
                "message": f"URL AI Gateway hợp lệ về cấu trúc & allowlist ({url}) — chỉ mới đạt mức CONFIG_VALID, chưa xác minh suy luận thật.",
            }
        except ValueError as exc:
            return {"status_code": 200, "ok": False, "verification_status": "INVALID", "error_code": "POLICY_BLOCKED", "mode": "INVALID_CONFIG", "error": str(exc)}

    # ==========================================================
    # SP-12A APIs: Personal AI Connections, Provider Policy, System Evidence & Real Chat
    # ==========================================================
    def get_ai_providers(self, session_id):
        return self.personal_ai.get_providers_and_policies(session_id)

    def update_ai_provider_policy(self, session_id, provider_id, body):
        return self.personal_ai.update_provider_policy(session_id, provider_id, body)

    def list_my_ai_connections(self, session_id):
        return self.personal_ai.list_my_connections(session_id)

    def create_my_ai_connection(self, session_id, body):
        return self.personal_ai.create_my_connection(session_id, body)

    def update_my_ai_connection(self, session_id, connection_id, body):
        return self.personal_ai.update_my_connection(session_id, connection_id, body)

    def delete_my_ai_connection(self, session_id, connection_id):
        return self.personal_ai.delete_my_connection(session_id, connection_id)

    def test_my_ai_connection(self, session_id, connection_id, *, level="connection", confirm_cost=False):
        return self.personal_ai.test_my_connection(session_id, connection_id, level=level, confirm_cost=confirm_cost)

    def get_incident_system_evidence(self, session_id, incident_id):
        return self.personal_ai.get_system_evidence(session_id, incident_id)

    def list_incident_ai_conversations(self, session_id, incident_id):
        return self.personal_ai.list_conversations(session_id, incident_id)

    def create_incident_ai_conversation(self, session_id, incident_id, *, connection_id=None, title=""):
        return self.personal_ai.create_conversation(session_id, incident_id, connection_id=connection_id, title=title)

    def clear_ai_conversation(self, session_id, conversation_id):
        return self.personal_ai.clear_conversation(session_id, conversation_id)

    def send_incident_ai_chat(self, session_id, incident_id, *, prompt_text="", connection_id=None, model_id=None, conversation_id=None, agent_id=None):
        return self.personal_ai.send_chat_message(
            session_id, incident_id, prompt_text=prompt_text,
            connection_id=connection_id, model_id=model_id, conversation_id=conversation_id, agent_id=agent_id,
        )

    def stream_incident_ai_chat(self, session_id, incident_id, *, prompt_text="", connection_id=None, model_id=None, conversation_id=None, agent_id=None, cancel_check=None):
        return self.personal_ai.stream_chat_message(
            session_id, incident_id, prompt_text=prompt_text,
            connection_id=connection_id, model_id=model_id, conversation_id=conversation_id, agent_id=agent_id,
            cancel_check=cancel_check,
        )

    # ==========================================================
    # SP-08 APIs: Operations Runtime Status, SLA Escalation, Digest, Backfill & Owner Reconciliation
    # ==========================================================
    def get_operations_status(self, session_id):
        """Agent 7: Trả đủ 12 nhóm tín hiệu vận hành liên tục thực tế (không giả tạo)."""
        auth = self.iam.authorize(session_id, "view_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        with self._lock:
            now_dt = self.clock.now()
            sched_cfg = self.config_store.get_section("scheduler_and_maintenance")["value"]
            iv_s = int(sched_cfg.get("interval_seconds", 300))
            runs = [dict(r) for r in self.con.execute("SELECT * FROM sp07_scheduler_run ORDER BY started_at DESC LIMIT 40").fetchall()]
            for r in runs:
                r["details"] = json.loads(r.pop("details_json") or "{}")
            last_run = runs[0] if runs else None
            last_run_at = last_run["started_at"] if last_run else None
            if last_run_at:
                try:
                    l_dt = datetime.fromisoformat(last_run_at)
                    if l_dt.tzinfo is None:
                        l_dt = l_dt.replace(tzinfo=TZ_VN)
                    next_run_at = (l_dt + timedelta(seconds=iv_s)).isoformat(timespec="seconds")
                except Exception:
                    next_run_at = (now_dt + timedelta(seconds=iv_s)).isoformat(timespec="seconds")
            else:
                next_run_at = (now_dt + timedelta(seconds=iv_s)).isoformat(timespec="seconds")

            last_details = (last_run or {}).get("details") or {}
            last_watermark = (last_details.get("collected") or {}).get("watermark")
            last_lag_min = last_details.get("data_lag_minutes")
            skipped_runs = [
                {"run_id": r["run_id"], "monitor_id": r["monitor_id"], "observed_for": r["observed_for"], "status": r["status"], "reason": (r["details"].get("detail") or r["status"])}
                for r in runs if r["status"].startswith("SKIPPED_") or r["status"] in ("SUPPRESSED_MAINTENANCE", "WAITING_SETTLE")
            ][:15]
            scheduler_errors = [
                {"run_id": r["run_id"], "monitor_id": r["monitor_id"], "observed_for": r["observed_for"], "status": r["status"], "detail": ((r["details"].get("evaluated") or {}).get("detail") or r["status"]), "at": r["started_at"]}
                for r in runs if r["status"] in ("UNAVAILABLE", "TIMEOUT", "INTERRUPTED_RECOVERED", "INSUFFICIENT_DATA")
            ][:15]
            conns = self.config_store.list_connections()
            disconnected_sources = [c for c in conns if c.get("status") == "ERROR"]
            pending_retries = [dict(r) for r in self.con.execute("SELECT * FROM sp08_monitor_retry_state ORDER BY next_retry_at ASC LIMIT 30").fetchall()]
            heartbeats = self.scheduler.lease_mgr.list_worker_heartbeats()
            leases = self.scheduler.lease_mgr.list_active_leases()
            escalations = [dict(r) for r in self.con.execute("SELECT * FROM sp08_sla_escalation ORDER BY escalated_at DESC LIMIT 20").fetchall()]
            digests = [dict(r) for r in self.con.execute("SELECT * FROM sp08_digest_log ORDER BY created_at DESC LIMIT 12").fetchall()]
            for d in digests:
                d["summary"] = json.loads(d.pop("summary_json") or "{}")
            rdy = self.check_readiness()
            return {
                "status_code": 200,
                "now": now_dt.isoformat(timespec="seconds"),
                "timezone": "Asia/Ho_Chi_Minh",
                "system_info": self.system_info,
                "last_run_at": last_run_at,
                "next_run_at": next_run_at,
                "last_evaluated_period": last_run["observed_for"] if last_run else None,
                "current_watermark": last_watermark,
                "data_lag_minutes": last_lag_min,
                "skipped_monitors": skipped_runs,
                "disconnected_sources": disconnected_sources,
                "pending_retries": pending_retries,
                "worker_heartbeats": heartbeats,
                "active_leases": leases,
                "outbox_milestones": self.outbox.summary_milestones(),
                "scheduler_errors": scheduler_errors,
                "sla_escalations": escalations,
                "recent_digests": digests,
                "dependencies": {
                    "storage": self.store.check_health(),
                    "openmetadata": {
                        "connected": isinstance(self.iam, rest_iam_mod.OpenMetadataRestIamCatalog),
                        "version": self.om_version,
                        "last_synced_at": getattr(self.iam, "last_synced_at", None),
                    },
                    "llm_gateway": {
                        "configured": self.ai_gateway.is_configured(),
                        "mode": "INTERNAL_AI_GATEWAY" if self.ai_gateway.is_configured() else "NOT_CONFIGURED",
                    },
                    "readiness": rdy,
                },
            }

    def run_sla_check(self, session_id):
        auth = self.iam.authorize(session_id, "manage_sync")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        res = self.sla_engine.check_and_escalate(actor_id=auth["user"]["user_id"])
        return {"status_code": 200, **res}

    def generate_tier_digest(self, session_id, *, period_type="daily", tier=None):
        auth = self.iam.authorize(session_id, "view_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        try:
            res = self.sla_engine.generate_digest(period_type=period_type, tier=tier)
            return {"status_code": 200, **res}
        except ValueError as exc:
            return {"status_code": 400, "error": str(exc)}

    def run_monitor_backfill(self, session_id, monitor_id, *, start_date="", end_date="", cadence=None, history_only=False):
        auth = self.iam.authorize(session_id, "configure_monitor")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        with self._lock:
            row = self.con.execute("SELECT domain FROM spm05_monitor WHERE monitor_id=?", (monitor_id,)).fetchone()
        if row and not self.iam.domain_in_scope(auth["user"], row["domain"]):
            return {"status_code": 403, "error": "Giám sát nằm ngoài phạm vi miền dữ liệu của bạn"}
        try:
            if history_only:
                return {"status_code": 200, **self.scheduler.fill_history(monitor_id, actor_id=auth["user"]["user_id"])}
            res = self.scheduler.run_backfill(monitor_id, start_date, end_date, cadence=cadence, actor_id=auth["user"]["user_id"])
            return {"status_code": 200, **res}
        except (KeyError, ValueError) as exc:
            return {"status_code": 400, "error": str(exc)}

    def reconcile_inactive_owners(self, *, actor_id="sp08_iam_reconciler"):
        """Agent 5 (Scenario 14): Nếu owner/assignee nghỉ việc giữa sự cố đang mở -> tự chuyển sang hàng đợi đội & ghi audit."""
        reassigned = []
        with self._lock:
            rows = self.con.execute(
                "SELECT incident_id, domain, team_id, owner_id, assignee_id, assignee_type FROM spm05_incident WHERE incident_status != 'RESOLVED'"
            ).fetchall()
            for r in rows:
                aid = r["assignee_id"]
                if r["assignee_type"] == "user" and aid:
                    u = self.iam.users_by_id.get(aid)
                    revoked = aid in getattr(self.iam, "revoked_user_ids", set())
                    if (u is None) or (not u.get("active")) or revoked:
                        # DEC-67: chỉ chuyển cho nhóm có thật, nếu không thì để trống cho quản trị viên giao
                        team_q = next((t for t in (r["team_id"], f"team_{r['domain']}") if t in self.iam.teams_by_id), None)
                        self.con.execute(
                            "UPDATE spm05_incident SET assignee_id=?, assignee_type=?, assignment_status=?, version=version+1 WHERE incident_id=?",
                            (team_q, "team" if team_q else None, "TEAM_QUEUE" if team_q else "UNASSIGNED", r["incident_id"]),
                        )
                        self._audit(
                            actor_id, "IAMReconciler", "owner_inactive_rerouted", "incident", r["incident_id"], r["domain"],
                            f"user:{aid}", f"team:{team_q}" if team_q else "UNASSIGNED",
                            f"Người xử lý {aid} đã ngừng hoạt động/thu hồi quyền — " + (f"tự động chuyển về hàng đợi đội {team_q}" if team_q else "chưa có nhóm nhận, cần quản trị viên giao"),
                        )
                        reassigned.append({"incident_id": r["incident_id"], "old_assignee": aid, "new_team": team_q})
            self.con.commit()
        return {"reassigned_count": len(reassigned), "reassigned": reassigned}

    # ==========================================================
    # SP-11 Agent 7: Trình hướng dẫn cấu hình ban đầu 10 bước (Backend thật)
    # ==========================================================
    def _load_wizard_saved_steps(self) -> tuple[int, dict]:
        row = self.con.execute(
            "SELECT current_step, steps_json FROM sp11_setup_wizard_state WHERE wizard_id='default'"
        ).fetchone()
        if not row:
            return 1, {}
        return int(row["current_step"] or 1), json.loads(row["steps_json"] or "{}")

    def get_setup_wizard_state(self, session_id):
        """Trả trạng thái trực tiếp của 10 bước cấu hình ban đầu gắn với backend thật."""
        auth = self.iam.authorize(session_id, "view_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        with self._lock:
            cur_step, saved = self._load_wizard_saved_steps()
            om_sec = self.config_store.get_section("openmetadata_connection")["value"]
            sla_sec = self.config_store.get_section("tier_sla")["value"]
            notif_sec = self.config_store.get_section("notification_escalation")["value"]
            conns = self.config_store.list_connections()
            mons = [dict(r) for r in self.con.execute("SELECT * FROM spm05_monitor ORDER BY monitor_id").fetchall()]
            shadow_mons = [m for m in mons if m["mode"] == "SHADOW"]
            active_mons = [m for m in mons if m["mode"] == "ACTIVE"]
            owner_audit = []
            for m in mons:
                rt = self.scheduler._resolve_owner_routing(m["asset_fqn"], m["domain"], m.get("owner_id"), m.get("team_id"))
                owner_audit.append({
                    "monitor_id": m["monitor_id"],
                    "asset_fqn": m["asset_fqn"],
                    "owner_status": rt["owner_status"],
                    "assignee": f"{rt['assignee_type']}:{rt['assignee_id']}" if rt["assignee_id"] else "UNASSIGNED",
                })
            missing_owners = [o for o in owner_audit if o["owner_status"] != "ACTIVE_OWNER" and o["owner_status"] != "MULTI_OWNER_ACTIVE"]
            rdy = self.check_readiness()
            ob_ms = self.outbox.summary_milestones()

            def _step_obj(no: int, code: str, title: str, auto_ok: bool, summary: str, detail: dict):
                sv = saved.get(str(no)) or {}
                status = sv.get("status") or ("COMPLETED" if auto_ok and not self.production_mode else "PENDING")
                if self.production_mode and ((not auto_ok and no != 10) or not sv.get("sp14_checked")) and status == "COMPLETED":
                    status = "PENDING"
                return {
                    "step": no,
                    "code": code,
                    "title": title,
                    "status": status,
                    "ready": status == "COMPLETED",
                    "summary": sv.get("summary") or summary,
                    "last_error": sv.get("last_error"),
                    "updated_at": sv.get("updated_at"),
                    "detail": detail,
                }

            steps = [
                _step_obj(1, "om_connection", "1. Kết nối OpenMetadata", bool(om_sec.get("base_url")),
                          f"URL: {om_sec.get('base_url') or 'Chưa cấu hình'} · API v1",
                          {"base_url": om_sec.get("base_url"), "auth_provider": om_sec.get("auth_provider", "oidc"), "api_version": "v1"}),
                _step_obj(2, "iam_sync", "2. Đồng bộ người dùng và phân quyền", len(self.iam.users_by_id) > 0,
                          f"{len(self.iam.users_by_id)} người dùng · {len(self.iam.teams_by_id)} đội · Q-26 mở",
                          {"users_count": len(self.iam.users_by_id), "teams_count": len(self.iam.teams_by_id), "q26_status": "OPEN_CONFIGURABLE"}),
                _step_obj(3, "source_db", "3. Kết nối CSDL nguồn", len(conns) > 0,
                          f"{len(conns)} kết nối chỉ đọc đã khai báo (hỗ trợ 7 dialect)",
                          {"connections_count": len(conns), "connections": [{"conn_id": c["conn_id"], "db_type": c["db_type"], "status": c["status"]} for c in conns]}),
                _step_obj(4, "domain_tables", "4. Chọn Domain và bảng", len(self.fixture["assets"]) > 0,
                          f"{len(self.iam.domains_by_id)} domain · {len(self.fixture['assets'])} tài sản dữ liệu",
                          {"domains_count": len(self.iam.domains_by_id), "assets_count": len(self.fixture["assets"])}),
                _step_obj(5, "monitor_template", "5. Chọn monitor template", len(mons) > 0,
                          f"{len(self.catalog_doc['templates'])} mẫu (16 nhóm DQ) · {len(mons)} monitor đã tạo",
                          {"templates_count": len(self.catalog_doc["templates"]), "monitors_count": len(mons)}),
                _step_obj(6, "sla_config", "6. Cấu hình SLA", bool(sla_sec),
                          f"Tier 1: {sla_sec.get('tier_1', {}).get('sla_minutes', 30)}p · Tier 2: {sla_sec.get('tier_2', {}).get('sla_minutes', 60)}p",
                          {"tier_sla": sla_sec}),
                _step_obj(7, "shadow_dry_run", "7. Chạy thử SHADOW", len(shadow_mons) > 0 or bool((saved.get("7") or {}).get("status") == "COMPLETED"),
                          f"{len(shadow_mons)} monitor SHADOW · {len(active_mons)} ACTIVE",
                          {"shadow_monitors": len(shadow_mons), "active_monitors": len(active_mons)}),
                _step_obj(8, "alert_routing", "8. Kiểm tra cảnh báo và routing", bool(notif_sec.get("primary_channel")),
                          f"Kênh: {notif_sec.get('primary_channel')} -> fallback {notif_sec.get('fallback_channel') or 'none'} · dry_run={notif_sec.get('dry_run', True)}",
                          {"notification_config": notif_sec, "outbox_milestones": ob_ms}),
                _step_obj(9, "owner_verification", "9. Kiểm tra người phụ trách", len(owner_audit) > 0 and len(missing_owners) == 0,
                          f"{len(owner_audit) - len(missing_owners)}/{len(owner_audit)} monitor có owner hoạt động · {len(missing_owners)} cần chuyển hàng đợi đội",
                          {"checked": len(owner_audit), "missing_or_inactive": len(missing_owners), "items": owner_audit[:10]}),
                _step_obj(10, "activation_gate", "10. Đánh giá điều kiện kích hoạt", False,
                          "Kiểm tra đủ 9 bước trước + sẵn sàng hạ tầng + phê duyệt Q-26/Q-58/Q-59",
                          {"readiness": rdy, "open_governance_questions": ["Q-26", "Q-58", "Q-59", "F-85_PRIORITY_POLICY", "F-88_TTL"]}),
            ]
            completed_steps = sum(1 for s in steps[:9] if s["ready"])
            steps[9]["detail"]["prerequisites_met"] = f"{completed_steps}/9"
            steps[9]["detail"]["can_activate_production"] = False  # Pending governance approvals cannot be inferred from checks.
            if not self.production_mode and steps[0]["status"] == "COMPLETED":
                steps[0]["summary"] = "Demo · Chỉ kiểm tra cấu hình, chưa kết nối OpenMetadata."
            if steps[9]["status"] != "COMPLETED" and completed_steps == 9:
                steps[9]["summary"] = f"Đạt 9/9 bước nền (lưu ý: storage={self.store.backend_type}, chờ phê duyệt Q-26/Q-58/Q-59 để bật Production)."
            return {
                "status_code": 200,
                "production_mode": self.production_mode,
                "current_step": cur_step,
                "completed_count": sum(1 for s in steps if s["ready"]),
                "total_steps": 10,
                "can_manage": "manage_config" in auth["user"]["permissions"],
                "steps": steps,
            }

    def execute_setup_wizard_step(self, session_id, step_no: int, payload: dict):
        """Thực thi và kiểm tra hợp lệ từng bước (1..10) của trình hướng dẫn cấu hình ban đầu qua backend thật."""
        auth = self.iam.authorize(session_id, "configure_monitor")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        if not (1 <= int(step_no) <= 10):
            return {"status_code": 400, "error": f"Bước thiết lập không hợp lệ: {step_no} (chỉ hỗ trợ 1..10)"}

        body = payload or {}
        now_iso = _now_iso()
        actor = auth["user"]
        result: dict = {}
        err_msg: str | None = None

        if step_no == 1:
            # Kiểm tra kết nối OpenMetadata bằng sp11_om_preflight (mặc định dry_run=True an toàn!)
            om_cfg = {
                "om_base_url": str(body.get("om_base_url") or "http://127.0.0.1:8585").strip(),
                "api_version": str(body.get("api_version") or "v1").strip(),
                "auth_provider": str(body.get("auth_provider") or "oidc").strip(),
                "oidc_issuer": str(body.get("oidc_issuer") or "https://idp.example.internal/realms/datamind").strip(),
                "oidc_audience": str(body.get("oidc_audience") or "ew-dq-workspace").strip(),
                "oidc_jwks_uri": str(body.get("oidc_jwks_uri") or "").strip(),
                "bot_token_ref": str(body.get("bot_token_ref") or "env:OM_BOT_TOKEN").strip(),
                "expected_om_version": str(body.get("expected_om_version") or "1.5.4").strip(),
            }
            if self.production_mode:
                # Probe only the catalog already bound to the server, never a URL submitted by a client.
                if not isinstance(self.iam, rest_iam_mod.OpenMetadataRestIamCatalog) or not self.iam.last_synced_at:
                    return {"status_code": 409, "error": "Chưa đồng bộ được OpenMetadata trên máy chủ."}
                pf = {"ok": True, "mode": "SERVER_CATALOG", "last_sync": self.iam.last_synced_at}
            else:
                pf = om_preflight.run_om_preflight(om_cfg, dry_run=True, allow_external=False)
            result = pf
            if not pf["ok"]:
                err_msg = "; ".join(pf["config_validation"]["errors"]) or pf.get("overall_status", "Preflight OM thất bại")
        elif step_no == 2:
            # Đồng bộ & kiểm tra ánh xạ User/Team/Role từ OpenMetadata/IAM
            result = {
                "users_synced": len(self.iam.users_by_id),
                "teams_synced": len(self.iam.teams_by_id),
                "roles_mapped": len(rest_iam_mod.OM_TO_EW_ROLE_MAP),
                "q26_policy": "OPEN_CONFIGURABLE",
            }
            if result["users_synced"] == 0 or not result["teams_synced"] or not result["roles_mapped"]:
                err_msg = "Chưa có người dùng nào được đồng bộ từ OpenMetadata."
        elif step_no == 3:
            # Kiểm tra kết nối CSDL nguồn (hoặc test 1 conn_id chỉ định)
            conn_id = str(body.get("conn_id") or "").strip()
            conns = self.config_store.list_connections()
            if conn_id:
                rec = self.config_store.get_connection(conn_id)
                if not rec:
                    err_msg = f"Không tìm thấy kết nối CSDL '{conn_id}'."
                else:
                    probe = self.config_store.test_saved_connection(conn_id)
                    result = {k: probe.get(k) for k in ("ok", "verification_status", "latency_ms")}
                    result["conn_id"] = conn_id
                    if not result.get("ok") or result.get("verification_status") not in ("VERIFIED_REMOTE", "VERIFIED_LOCAL"):
                        err_msg = result.get("error") or "Kiểm tra kết nối CSDL thất bại."
            elif conns:
                err_msg = "Hãy chọn một kết nối để kiểm tra trực tiếp."
            else:
                err_msg = "Chưa có kết nối CSDL nguồn nào — hãy khai báo ít nhất 1 kết nối chỉ đọc."
        elif step_no == 4:
            dom = str(body.get("domain") or "").strip()
            assets = [a for a in self.fixture["assets"].values() if (not dom or a.get("domain") == dom)]
            if not assets:
                err_msg = f"Không tìm thấy tài sản nào thuộc domain '{dom}'."
            else:
                result = {"domain": dom or "all", "selected_tables_count": len(assets), "sample_tables": [a["fqn"] for a in assets[:5]]}
        elif step_no == 5:
            alert_code = str(body.get("alert_code") or "DQ03-T01").strip()
            tpl = next((t for t in self.catalog_doc["templates"] if t["alert_code"] == alert_code), None)
            if not tpl:
                err_msg = f"Không tìm thấy monitor template '{alert_code}'."
            else:
                result = {"alert_code": tpl["alert_code"], "dq_dimension": tpl["dq_dimension"], "detector": tpl["detector"], "required_metrics": tpl["required_metrics"]}
        elif step_no == 6:
            current = self.config_store.get_section("tier_sla")["value"]
            t1_sla = int(body.get("tier_1_sla_minutes", current["tier_1"]["sla_minutes"]))
            t2_sla = int(body.get("tier_2_sla_minutes", current["tier_2"]["sla_minutes"]))
            if not (5 <= t1_sla <= 1440) or not (5 <= t2_sla <= 2880):
                err_msg = "Giá trị SLA phải nằm trong khoảng hợp lệ (5..1440 phút cho Tier 1, 5..2880 phút cho Tier 2)."
            else:
                cur_sla = self.config_store.get_section("tier_sla")["value"]
                new_sla = {
                    **cur_sla,
                    "tier_1": {**cur_sla.get("tier_1", {}), "sla_minutes": t1_sla},
                    "tier_2": {**cur_sla.get("tier_2", {}), "sla_minutes": t2_sla},
                }
                if new_sla != cur_sla and "manage_config" not in actor["permissions"]:
                    return {"status_code": 403, "error": "Không có quyền cập nhật SLA."}
                if new_sla != cur_sla:
                    self.config_store.update_section("tier_sla", new_sla, actor_id=actor["user_id"], reason=str(body.get("reason") or "Thiết lập SLA qua Setup Wizard bước 6"))
                result = {"tier_sla": new_sla}
        elif step_no == 7:
            # Chạy thử chế độ SHADOW trên monitor mẫu hoặc tạo monitor SHADOW an toàn
            mid = str(body.get("monitor_id") or "").strip()
            if not mid:
                row = self.con.execute("SELECT monitor_id FROM spm05_monitor WHERE mode='SHADOW' LIMIT 1").fetchone()
                mid = row["monitor_id"] if row else ""
            shadow = self.con.execute("SELECT domain FROM spm05_monitor WHERE monitor_id=? AND mode='SHADOW'", (mid,)).fetchone()
            if not shadow or not self.iam.domain_in_scope(actor, shadow["domain"]):
                err_msg = "Chưa có monitor nào để chạy thử chế độ SHADOW."
            else:
                run_res = self.scheduler.run_single_monitor(mid, trigger_type="manual", actor_id=actor["user_id"])
                result = {"monitor_id": mid, "run_status": run_res.get("status"), "eval_status": run_res.get("eval_status"), "observed_for": run_res.get("observed_for")}
                if self.production_mode and result["run_status"] not in ("SHADOW_PASS", "SHADOW_FAIL", "SHADOW_WARN"):
                    err_msg = "Chưa có kết quả đánh giá SHADOW hợp lệ."
        elif step_no == 8:
            notif_cfg = self.config_store.get_section("notification_escalation")["value"]
            result = {
                "primary_channel": notif_cfg.get("primary_channel"),
                "fallback_channel": notif_cfg.get("fallback_channel"),
                "dry_run": bool(notif_cfg.get("dry_run", True)),
                "outbox_milestones": self.outbox.summary_milestones(),
                "note": "DRY_RUN chỉ mô phỏng an toàn, KHÔNG được coi là DELIVERED thực tế (F-89).",
            }
        elif step_no == 9:
            reconciled = self.reconcile_inactive_owners(actor_id=actor["user_id"])
            mons = [dict(r) for r in self.con.execute("SELECT monitor_id, asset_fqn, domain, owner_id, team_id FROM spm05_monitor").fetchall()]
            checked = [self.scheduler._resolve_owner_routing(m["asset_fqn"], m["domain"], m.get("owner_id"), m.get("team_id")) for m in mons]
            result = {
                "monitors_checked": len(checked),
                "active_owners": sum(1 for c in checked if c["owner_status"] in ("ACTIVE_OWNER", "MULTI_OWNER_ACTIVE")),
                "routed_to_team_queue": sum(1 for c in checked if c["assignee_type"] == "team"),
                "inactive_owners_reconciled": reconciled["reassigned_count"],
            }
        elif step_no == 10:
            st = self.get_setup_wizard_state(session_id)
            prereq_ok = sum(1 for s in st["steps"][:9] if s["ready"])
            rdy = self.check_readiness()
            result = {
                "prerequisites_passed": f"{prereq_ok}/9",
                "readiness": rdy,
                "storage_backend": self.store.backend_type,
                "production_activation_allowed": False,
                "pending_governance_approvals": ["Q-26", "Q-58", "Q-59", "F-85_PRIORITY_POLICY", "F-88_TTL"],
            }
            if not rdy.get("ready"):
                err_msg = "Máy chủ chưa sẵn sàng."
            elif prereq_ok < 9:
                err_msg = f"Mới đạt {prereq_ok}/9 bước tiền điều kiện — cần hoàn tất các bước trước khi kích hoạt."

        with self._lock:
            cur_step, saved = self._load_wizard_saved_steps()
            saved[str(step_no)] = {
                "sp14_checked": True,
                "status": "ERROR" if err_msg else "COMPLETED",
                "last_error": err_msg,
                "summary": err_msg or f"Đã kiểm tra & xác nhận bước {step_no} thành công.",
                "updated_at": now_iso,
                "result": result,
            }
            next_step = min(10, step_no + 1) if not err_msg else step_no
            self.con.execute(
                "INSERT INTO sp11_setup_wizard_state(wizard_id, current_step, steps_json, updated_by, updated_at) "
                "VALUES('default',?,?,?,?) "
                "ON CONFLICT(wizard_id) DO UPDATE SET current_step=excluded.current_step, steps_json=excluded.steps_json, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
                (max(cur_step, next_step), json.dumps(saved, ensure_ascii=False), actor["user_id"], now_iso),
            )
            self._audit(
                actor["user_id"], actor["role"], f"setup_wizard_step_{step_no}", "setup_wizard", f"step-{step_no}", "platform",
                None, "ERROR" if err_msg else "COMPLETED", err_msg or f"Hoàn tất bước {step_no} của Setup Wizard",
            )
            self.con.commit()

        wiz = self.get_setup_wizard_state(session_id)
        return {
            "status_code": 400 if err_msg else 200,
            "ok": err_msg is None,
            "step": step_no,
            "error": err_msg,
            "result": result,
            "wizard": wiz,
        }
