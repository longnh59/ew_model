"""SP-17: Quản lý Nguồn dữ liệu ưu tiên OpenMetadata (OM Source Picker, Mapping, Preview/Commit & Verification Log).

Tuân thủ AGENTS.md:
- R-01: Chỉ dùng thư viện chuẩn Python 3.11+.
- R-04..R-06: Tham số hóa SQL, kiểm tra định danh regex ^[A-Za-z_][A-Za-z0-9_]{0,127}$.
- R-14: Không dùng header X-DQ-Actor; lọc domain & kiểm tra quyền phía server tại mọi API.
- R-18, R-19: Mọi truy cập DB đi qua `self.service._lock`.
- R-22: Không dùng `except Exception: pass`; luôn trả mã lỗi sạch hoặc ghi trạng thái.
- R-24: TUYỆT ĐỐI KHÔNG đọc/lưu trường `connection.config` chứa mật khẩu/token từ OpenMetadata;
        không trả `password_env`, `dsn_env`, `host`, `path`, `username` thô cho vai không có `manage_governance`.
- R-27: OM là nguồn gốc metadata; EW giữ mapping chỉ đọc, không tự xóa monitor hoặc ghi đè đích đang dùng.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import os
import re
from typing import Any
import urllib.error
import urllib.parse
import uuid

import db_adapters
import om_rest_iam_catalog as rest_iam_mod
import openmetadata_adapter as om_adapter
import sp21_om_governance as sp21_mod
import sp19_om_pilot as pilot
import sp22_connections as sp22_conn

TZ_VN = timezone(timedelta(hours=7))
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
DEFAULT_FRESHNESS_STALE_S = 3600

# Trường connection được phép trả tối thiểu cho vai chỉ có quyền chọn nguồn (không có manage_governance)
_PUBLIC_DIALECT_FILE_TYPES = frozenset({"sqlite", "duckdb"})

SP17_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sp17_om_source_mapping (
    mapping_id TEXT PRIMARY KEY,
    om_instance TEXT NOT NULL,
    om_entity_id TEXT NOT NULL,
    om_entity_type TEXT NOT NULL DEFAULT 'table',
    fqn TEXT NOT NULL,
    service_name TEXT NOT NULL DEFAULT '',
    service_type TEXT NOT NULL DEFAULT '',
    database_name TEXT NOT NULL DEFAULT '',
    schema_name TEXT NOT NULL DEFAULT '',
    table_name TEXT NOT NULL DEFAULT '',
    domain TEXT NOT NULL DEFAULT '',
    owners_json TEXT NOT NULL DEFAULT '[]',
    conn_id TEXT,
    physical_schema TEXT NOT NULL DEFAULT '',
    physical_table TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'LINKED',
    catalog_status TEXT NOT NULL DEFAULT 'PRESENT',
    version INTEGER NOT NULL DEFAULT 1,
    imported_by TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    last_synced_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (om_instance, om_entity_id)
);
CREATE INDEX IF NOT EXISTS ix_sp17_mapping_fqn ON sp17_om_source_mapping(fqn);
CREATE INDEX IF NOT EXISTS ix_sp17_mapping_conn ON sp17_om_source_mapping(conn_id);
CREATE INDEX IF NOT EXISTS ix_sp17_mapping_domain ON sp17_om_source_mapping(domain);

CREATE TABLE IF NOT EXISTS sp17_om_import_audit (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    import_batch_id TEXT NOT NULL,
    om_instance TEXT NOT NULL,
    action TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    status TEXT NOT NULL,
    summary_json TEXT NOT NULL DEFAULT '{}',
    conflict_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_sp17_import_audit_batch ON sp17_om_import_audit(import_batch_id);

CREATE TABLE IF NOT EXISTS sp17_source_verification_log (
    verify_id TEXT PRIMARY KEY,
    conn_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    db_type TEXT NOT NULL,
    ok INTEGER NOT NULL,
    verification_status TEXT NOT NULL,
    driver_installed INTEGER NOT NULL DEFAULT 0,
    detail_json TEXT NOT NULL DEFAULT '{}',
    config_fingerprint TEXT NOT NULL,
    actor_id TEXT NOT NULL DEFAULT '',
    verified_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_sp17_verlog_conn ON sp17_source_verification_log(conn_id, verified_at);
"""

SP17_PG_SCHEMA_SQL = (
    SP17_SCHEMA_SQL
    .replace("audit_id INTEGER PRIMARY KEY AUTOINCREMENT", "audit_id BIGSERIAL PRIMARY KEY")
    .replace("ok INTEGER NOT NULL", "ok BOOLEAN NOT NULL")
    .replace("driver_installed INTEGER NOT NULL DEFAULT 0", "driver_installed BOOLEAN NOT NULL DEFAULT FALSE")
)


def _now_iso() -> str:
    return datetime.now(TZ_VN).isoformat(timespec="seconds")


# Bảng hệ thống của CSDL do bộ thu thập metadata kéo về, không phải dữ liệu nghiệp vụ để giám sát
log = logging.getLogger(__name__)
# Loại dịch vụ ở OpenMetadata -> loại kết nối của EW. Loại không có trong bảng này thì không kết luận.
SERVICE_DB_TYPE = {"postgres": "postgresql", "mysql": "mysql_singlestore", "mariadb": "mysql_singlestore", "singlestore": "mysql_singlestore",
                   "clickhouse": "clickhouse", "mssql": "sqlserver", "oracle": "oracle", "sqlite": "sqlite"}
SYSTEM_SCHEMAS = rest_iam_mod.SYSTEM_SCHEMAS


def compute_connection_fingerprint(cfg: dict[str, Any]) -> str:
    """Băm SHA-256 trên tham số định tuyến và tham chiếu bí mật (KHÔNG chứa mật khẩu rõ)."""
    payload = {
        "db_type": str(cfg.get("db_type") or "").strip().lower(),
        "path": str(cfg.get("path") or "").strip(),
        "host": str(cfg.get("host") or "").strip().lower(),
        "port": int(cfg.get("port") or 0),
        "database": str(cfg.get("database") or "").strip(),
        "schema": str(cfg.get("schema") or "").strip(),
        "username": str(cfg.get("username") or "").strip(),
        "password_env": str(cfg.get("password_env") or "").strip(),
        "dsn_env": str(cfg.get("dsn_env") or "").strip(),
        "read_only": bool(cfg.get("read_only", True)),
    }
    if cfg.get("tls"):
        payload["tls"] = cfg["tls"]
    if cfg.get("secret_version"):  # đổi mật khẩu đã lưu cũng làm kết quả kiểm tra cũ hết hiệu lực
        payload["secret_version"] = str(cfg["secret_version"])
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _sanitize_url(url: str) -> str:
    """Loại bỏ userinfo/query/fragment có nguy cơ lộ bí mật trước khi trả cho UI."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        p = urllib.parse.urlsplit(raw)
        host = p.hostname or ""
        if not host:
            return ""
        port_part = f":{p.port}" if p.port else ""
        return f"{p.scheme}://{host}{port_part}{p.path}".rstrip("/")
    except Exception:
        return ""


def _parse_fqn_parts(fqn: str, fallback_name: str = "") -> tuple[str, str, str, str]:
    parts = [p for p in str(fqn or "").split(".") if p]
    if len(parts) >= 4:
        return parts[0], parts[1], parts[2], parts[-1]
    if len(parts) == 3:
        return parts[0], "", parts[1], parts[2]
    if len(parts) == 2:
        return "", "", parts[0], parts[1]
    return "", "", "main", (parts[0] if parts else fallback_name)


def _strip_secret_fields(item: dict[str, Any]) -> dict[str, Any]:
    """Đảm bảo không bao giờ giữ trường `connection`/password/token đọc từ metadata OM."""
    if not isinstance(item, dict):
        return {}
    banned = {"connection", "password", "passwd", "secret", "token", "jwt", "apikey", "api_key", "credentials", "connectionoptions"}
    return {k: v for k, v in item.items() if str(k).lower() not in banned}


def _extract_domain_name(item: dict[str, Any]) -> str:
    dom = item.get("domain")
    if isinstance(dom, dict):
        return str(dom.get("name") or dom.get("fullyQualifiedName") or "").strip().lower()
    if isinstance(dom, str):
        return dom.strip().lower()
    doms = item.get("domains")
    if isinstance(doms, list) and doms:
        d0 = doms[0]
        if isinstance(d0, dict):
            return str(d0.get("name") or d0.get("fullyQualifiedName") or "").strip().lower()
        return str(d0).strip().lower()
    return ""


def _extract_owner_names(item: dict[str, Any]) -> list[str]:
    out: list[str] = []
    owners = item.get("owners")
    if isinstance(owners, list):
        for o in owners:
            if isinstance(o, dict):
                nm = str(o.get("name") or o.get("fullyQualifiedName") or o.get("id") or "").strip()
                if nm and nm not in out:
                    out.append(nm)
            elif isinstance(o, str) and o.strip() and o.strip() not in out:
                out.append(o.strip())
    single = item.get("owner")
    if not out and isinstance(single, dict):
        nm = str(single.get("name") or single.get("fullyQualifiedName") or single.get("id") or "").strip()
        if nm:
            out.append(nm)
    return out


def sanitize_connection_for_role(conn: dict[str, Any], *, can_manage: bool, ver_log: dict[str, Any] | None = None, last_meas: dict[str, Any] | None = None, linked_count: int = 0) -> dict[str, Any]:
    """Tách bạch 6 trạng thái nguồn & tối thiểu hóa cấu hình khi người gọi không có `manage_governance`."""
    cfg = conn.get("config") or {}
    db_type = str(conn.get("db_type") or cfg.get("db_type") or "").lower()
    fp = compute_connection_fingerprint(cfg)
    import sp07_config_and_scheduler as sp07_mod
    driver_ok = sp07_mod._is_driver_installed(db_type)
    file_db = db_type in _PUBLIC_DIALECT_FILE_TYPES

    # Kiểm tra hiệu lực log xác minh gần nhất theo config_fingerprint (đổi đích/credential làm mất hiệu lực!)
    ver_valid = bool(ver_log and ver_log.get("config_fingerprint") == fp)
    if ver_valid and ver_log:
        access_ok = bool(ver_log.get("ok"))
        v_stat = str(ver_log.get("verification_status") or "UNVERIFIED")
        access_status = v_stat if access_ok else (
            "UNVERIFIED_MISSING_DRIVER" if not driver_ok else (
                "CONFIG_VALID_ONLY" if ver_log.get("mode") == "dry_run_ready" else "ACCESS_FAILED"
            )
        )
        last_verified_at = ver_log.get("verified_at")
    else:
        access_status = "UNVERIFIED_MISSING_DRIVER" if not driver_ok else "UNVERIFIED"
        last_verified_at = None

    disc_status = "SUPPORTED" if (file_db and driver_ok) else ("REMOTE_OPT_IN" if driver_ok else "DRIVER_MISSING")
    out: dict[str, Any] = {
        "conn_id": conn.get("conn_id"),
        "name": conn.get("name"),
        "db_type": db_type,
        "status": conn.get("status") or "CONFIGURED",
        "verification_status": conn.get("verification_status") or "UNVERIFIED",
        "config_status": "CONFIG_VALID" if cfg else "MISSING",
        "driver_status": "INSTALLED" if driver_ok else "MISSING",
        "driver_installed": driver_ok,
        "access_status": access_status,
        "discovery_status": disc_status,
        "last_measurement_status": (last_meas or {}).get("status") or "NOT_MEASURED",
        "last_measurement_at": (last_meas or {}).get("at"),
        "last_tested_at": conn.get("last_tested_at"),
        "last_verified_at": last_verified_at,
        "last_error": conn.get("last_error"),
        "fingerprint_short": fp[:12],
        "linked_mappings_count": int(linked_count),
        "is_file_db": file_db,
        "read_only": True,
        "enabled": conn.get("status") != "DISABLED",
        "password_saved": bool(cfg.get("secret_version")),
        "password_updated_at": conn.get("password_updated_at"),
    }
    if can_manage:
        out["config"] = {
            "db_type": db_type,
            "name": cfg.get("name", ""),
            "host": cfg.get("host", ""),
            "port": cfg.get("port", 0),
            "database": cfg.get("database", ""),
            "schema": cfg.get("schema", ""),
            "path": cfg.get("path", ""),
            "username": cfg.get("username", ""),
            "password_env": cfg.get("password_env", ""),
            "dsn_env": cfg.get("dsn_env", ""),
            "max_concurrency": cfg.get("max_concurrency", 2),
            "query_timeout_s": cfg.get("query_timeout_s", 5.0),
            "row_limit": cfg.get("row_limit", 10000),
            "read_only": True,
        }
        out["created_by"] = conn.get("created_by")
        out["updated_at"] = conn.get("updated_at")
    return out


class SP17OpenMetadataSourceManager:
    """Quản lý khám phá catalog OpenMetadata, xem trước xung đột, nhập/cập nhật mapping và nhật ký xác minh."""

    def __init__(self, service: Any, *, stale_after_s: int = DEFAULT_FRESHNESS_STALE_S) -> None:
        self.svc = service
        self.con = service.con
        self.store = service.store
        self._lock = service._lock
        self.stale_after_s = max(60, int(stale_after_s))
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        with self._lock:
            ddl = SP17_PG_SCHEMA_SQL if getattr(self.store, "backend_type", "sqlite") == "postgresql" else SP17_SCHEMA_SQL
            if hasattr(self.store, "execute_ddl"):
                self.store.execute_ddl(ddl)
            else:
                self.con.executescript(ddl)
            self.con.commit()

    def _om_instance_id(self) -> str:
        url = _sanitize_url(str(self.svc.om_base_url or ""))
        if url:
            return url
        return "om-offline-fixture" if not self.svc.production_mode else "om-unconfigured"

    def _build_om_adapter(self) -> om_adapter.OpenMetadataAdapter | None:
        cfg = self.svc.config_store.get_section("openmetadata_connection")["value"]
        url = str(cfg.get("base_url") or self.svc.om_base_url or "").strip()
        if not url:
            return None
        url = pilot.root_url(url, production=self.svc.production_mode)
        if not url or url != pilot.root_url(self.svc.om_trusted_root, production=self.svc.production_mode):
            raise ValueError("Cần phê duyệt máy chủ OpenMetadata trước khi đọc danh mục.")
        tok_env = pilot.validate_options(cfg)["token_env"]
        token = os.environ.get(tok_env, "")
        return om_adapter.OpenMetadataAdapter(base_url=url, jwt_token=token, timeout=5, max_retries=int(cfg.get("max_retries", 1)))

    def get_catalog_status(self) -> dict[str, Any]:
        """Trả trạng thái môi trường & độ mới catalog OM (KHÔNG lộ token/bí mật)."""
        cfg = self.svc.config_store.get_section("openmetadata_connection")["value"]
        raw_url = str(cfg.get("base_url") or self.svc.om_base_url or "").strip()
        safe_url = _sanitize_url(raw_url)
        is_rest = isinstance(self.svc.iam, rest_iam_mod.OpenMetadataRestIamCatalog)
        last_sync = getattr(self.svc.iam, "last_synced_at", None)
        freshness_s: int | None = None
        is_stale = False
        if last_sync:
            try:
                dt = (datetime.fromtimestamp(last_sync, timezone.utc) if isinstance(last_sync, (int, float))
                      else datetime.fromisoformat(str(last_sync).replace("Z", "+00:00")))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=TZ_VN)
                freshness_s = max(0, int((datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds()))
                is_stale = freshness_s > self.stale_after_s
            except Exception:
                freshness_s = None
        if is_rest:
            mode = "OM_REST_LIVE"
            env_label = "OpenMetadata REST (đã cấu hình)"
            hint = "" if not is_stale else "Dữ liệu catalog đã cũ — bấm Đồng bộ để làm mới."
        elif raw_url:
            mode = "OM_REST_CONFIGURED"
            env_label = "Đã cấu hình URL OpenMetadata (chưa đồng bộ REST runtime)"
            hint = "Kiểm tra kết nối OpenMetadata hoặc sử dụng nút Thêm thủ công nếu OM tạm ngừng."
        elif self.svc.production_mode:
            mode = "UNCONFIGURED"
            env_label = "Chưa cấu hình OpenMetadata (Production)"
            hint = "Cấu hình OM_BASE_URL và OM_BOT_TOKEN hoặc thêm kết nối chỉ đọc thủ công."
        else:
            mode = "OFFLINE_FIXTURE"
            env_label = "Catalog mô phỏng Offline (Demo)"
            hint = "Chưa kết nối OpenMetadata thật — đang duyệt danh mục giả lập cục bộ để thử nghiệm luồng."
        return {
            "om_instance": self._om_instance_id(),
            "catalog_mode": mode,
            "environment_label": env_label,
            "om_base_url": safe_url,
            "om_version": self.svc.om_version,
            "last_synced_at": last_sync,
            "freshness_seconds": freshness_s,
            "is_stale": is_stale,
            "error_clean": None,
            "remediation_hint_vi": hint,
            "can_use_manual_fallback": True,
        }

    def record_verification(
        self,
        *,
        conn_id: str,
        conn_cfg: dict[str, Any],
        result: dict[str, Any],
        actor_id: str = "",
        mode: str = "config_check",
    ) -> str:
        """Ghi nhật ký kiểm tra cấu hình / truy cập thật kèm fingerprint không chứa mật khẩu."""
        vid = f"VER-{uuid.uuid4().hex[:10].upper()}"
        fp = compute_connection_fingerprint(conn_cfg)
        safe_detail = {
            "message": str(result.get("message") or result.get("error") or ""),
            "latency_ms": result.get("latency_ms"),
            "table_count": result.get("table_count"),
            "mode": result.get("mode") or mode,
            "required_drivers": result.get("required_drivers"),
            "read_only": bool(result.get("read_only", True)),
        }
        now = _now_iso()
        ok_val = True if bool(result.get("ok")) else False
        drv_val = True if bool(result.get("driver_installed")) else False
        is_pg = getattr(self.store, "backend_type", "sqlite") == "postgresql"
        with self._lock:
            self.con.execute(
                "INSERT INTO sp17_source_verification_log("
                "verify_id, conn_id, mode, db_type, ok, verification_status, driver_installed, detail_json, config_fingerprint, actor_id, verified_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    vid, conn_id, mode, str(result.get("db_type") or conn_cfg.get("db_type") or ""),
                    (ok_val if is_pg else int(ok_val)),
                    str(result.get("verification_status") or "UNVERIFIED"),
                    (drv_val if is_pg else int(drv_val)),
                    json.dumps(safe_detail, ensure_ascii=False),
                    fp, actor_id, now,
                ),
            )
            self.con.commit()
        return vid

    def _latest_verifications_by_conn(self) -> dict[str, dict[str, Any]]:
        rows = self.con.execute(
            "SELECT * FROM sp17_source_verification_log ORDER BY verified_at DESC"
        ).fetchall()
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            cid = str(r["conn_id"])
            if cid not in out:
                d = dict(r)
                d["ok"] = bool(d["ok"])
                d["driver_installed"] = bool(d["driver_installed"])
                d["detail"] = json.loads(d.pop("detail_json") or "{}")
                out[cid] = d
            elif out[cid]["mode"] == "config_check" and r["mode"] != "config_check" and r["config_fingerprint"] == out[cid]["config_fingerprint"]:
                # ISSUE-13: kiểm cấu hình (không mở kết nối) không được che kết quả truy cập thật của cùng cấu hình
                d = dict(r)
                d["ok"], d["driver_installed"] = bool(d["ok"]), bool(d["driver_installed"])
                d["detail"] = json.loads(d.pop("detail_json") or "{}")
                out[cid] = d
        return out

    def _latest_measurement_by_conn(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        try:
            rows = self.con.execute(
                "SELECT monitor_id, status, started_at, details_json FROM sp07_scheduler_run ORDER BY started_at DESC LIMIT 200"
            ).fetchall()
            mon_conn = {}
            for mr in self.con.execute("SELECT monitor_id, config_json FROM spm05_monitor").fetchall():
                cfg = json.loads(mr["config_json"] or "{}")
                if cfg.get("conn_id"):
                    mon_conn[str(mr["monitor_id"])] = str(cfg["conn_id"])
            for r in rows:
                cid = mon_conn.get(str(r["monitor_id"]))
                if cid and cid not in out:
                    out[cid] = {"status": str(r["status"]), "at": str(r["started_at"]), "monitor_id": str(r["monitor_id"])}
        except Exception as exc:
            # Nếu bảng scheduler chưa sẵn sàng vẫn trả rỗng có log ở mức debug/ghi nhận không giấu lỗi im lặng
            out["__note__"] = {"status": f"UNAVAILABLE:{type(exc).__name__}", "at": None}
        out.pop("__note__", None)
        return out

    def _load_om_entities_normalized(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Đọc danh sách bảng từ OpenMetadata REST API (nếu có) hoặc fixture offline, TUYỆT ĐỐI bỏ trường bí mật."""
        cat_status = self.get_catalog_status()
        try:
            ad = self._build_om_adapter()
        except ValueError:
            return [], {**cat_status, "catalog_mode": "UNREACHABLE",
                        "error_clean": "Kiểm tra OM_BASE_URL và tham chiếu bot trên máy chủ."}
        raw_tables: list[dict[str, Any]] = []
        source_mode = cat_status["catalog_mode"]
        om_error: str | None = None

        if ad is not None:
            try:
                try:
                    raw_list = ad.fetch_tables_raw(
                        page_size=100,
                        fields="owners,domains,tags,columns,database,service",
                    )
                except urllib.error.HTTPError as exc:
                    if exc.code != 400:
                        raise
                    raw_list = ad.fetch_tables_raw(
                        page_size=100,
                        fields="owners,tags,columns,database,service",
                    )
                for raw in raw_list:
                    clean = _strip_secret_fields(raw)
                    fqn = str(clean.get("fullyQualifiedName") or clean.get("name") or "").strip()
                    if not fqn:
                        continue
                    svc_obj = _strip_secret_fields(clean.get("service") or {})
                    db_obj = _strip_secret_fields(clean.get("database") or {})
                    sch_obj = _strip_secret_fields(clean.get("databaseSchema") or {})
                    f_svc, f_db, f_sch, f_tbl = _parse_fqn_parts(fqn, str(clean.get("name") or ""))
                    raw_tables.append({
                        "om_entity_id": str(clean.get("id") or f"om-tbl-{hashlib.sha256(fqn.encode('utf-8')).hexdigest()[:12]}"),
                        "om_entity_type": "table",
                        "fqn": fqn,
                        "service_name": str(svc_obj.get("name") or f_svc or "om_service"),
                        "service_type": str(clean.get("serviceType") or svc_obj.get("type") or "Database"),
                        "database_name": str(db_obj.get("name") or f_db or "default"),
                        "schema_name": str(sch_obj.get("name") or f_sch or "public"),
                        "table_name": str(clean.get("name") or f_tbl),
                        "domain": _extract_domain_name(clean),
                        "owners": _extract_owner_names(clean),
                        "columns_count": len(clean.get("columns") or []),
                        "columns": [
                            {"name": str(c.get("name") or ""), "type": str(c.get("dataTypeDisplay") or c.get("dataType") or "")}
                            for c in (clean.get("columns") or [])[:50]
                            if isinstance(c, dict) and c.get("name")
                        ],
                    })
                source_mode = "OM_REST_LIVE"
                cat_status["catalog_mode"] = "OM_REST_LIVE"
                cat_status["last_synced_at"] = _now_iso()
            except Exception as exc:
                om_error = f"Không kết nối được OpenMetadata ({type(exc).__name__}): {str(exc)[:220]}"
                source_mode = "UNREACHABLE"
                cat_status["catalog_mode"] = "UNREACHABLE"
                cat_status["error_clean"] = om_error
                cat_status["remediation_hint_vi"] = "Kiểm tra OM_BASE_URL, quyền bot token chỉ đọc, hoặc chuyển sang Thêm thủ công."
                return [], cat_status
        elif isinstance(self.svc.iam, rest_iam_mod.OpenMetadataRestIamCatalog) and self.svc.iam.tables_by_fqn:
            for fqn, t in self.svc.iam.tables_by_fqn.items():
                f_svc, f_db, f_sch, f_tbl = _parse_fqn_parts(fqn, str(t.get("name") or ""))
                raw_tables.append({
                    "om_entity_id": str(t.get("asset_id") or t.get("id") or f"om-id-{hashlib.sha256(fqn.encode('utf-8')).hexdigest()[:12]}"),
                    "om_entity_type": "table",
                    "fqn": fqn,
                    "service_name": str(t.get("service_name") or f_svc or "om_rest"),
                    "service_type": str(t.get("service_type") or "Database"),
                    "database_name": str(t.get("database_name") or f_db or "default"),
                    "schema_name": str(t.get("schema_name") or f_sch or "public"),
                    "table_name": str(t.get("name") or f_tbl),
                    "domain": str(t.get("domain") or "").lower(),
                    "owners": list(t.get("active_owners") or []),
                    "columns_count": len(t.get("columns") or []),
                    "columns": [
                        {"name": str(c.get("name") or c) if isinstance(c, dict) else str(c), "type": str(c.get("dataType") or "") if isinstance(c, dict) else ""}
                        for c in (t.get("columns") or [])[:50]
                    ],
                })
            source_mode = "OM_REST_LIVE"
        elif not self.svc.production_mode:
            # Offline fixture demo (gắn nhãn rõ OFFLINE_FIXTURE, KHÔNG mạo danh OM thật!)
            for fqn, a in sorted((self.svc.fixture.get("assets") or {}).items()):
                f_svc, f_db, f_sch, f_tbl = _parse_fqn_parts(fqn, str(a.get("name") or ""))
                dom = str(a.get("domain") or "").lower()
                raw_tables.append({
                    "om_entity_id": str(a.get("asset_id") or f"fixture-{hashlib.sha256(fqn.encode('utf-8')).hexdigest()[:12]}"),
                    "om_entity_type": "table",
                    "fqn": fqn,
                    "service_name": f_svc or f"svc_{dom or 'core'}",
                    "service_type": "DemoCatalog",
                    "database_name": f_db or (dom or "warehouse"),
                    "schema_name": f_sch or "main",
                    "table_name": str(a.get("name") or f_tbl),
                    "domain": dom,
                    "owners": list(a.get("owners") or []),
                    "columns_count": len(a.get("columns") or []),
                    "columns": [
                        {"name": str(c.get("name") or c) if isinstance(c, dict) else str(c), "type": str(c.get("type") or "") if isinstance(c, dict) else ""}
                        for c in (a.get("columns") or [])[:50]
                    ],
                })
            source_mode = "OFFLINE_FIXTURE"
        else:
            source_mode = "UNCONFIGURED"
            cat_status["remediation_hint_vi"] = "Chưa cấu hình OpenMetadata REST trong chế độ Production — hãy cấu hình OM hoặc dùng Thêm thủ công."

        cat_status["catalog_mode"] = source_mode
        return raw_tables, cat_status

    def _row_to_mapping(self, row: Any) -> dict[str, Any]:
        d = dict(row)
        d["owners"] = json.loads(d.pop("owners_json") or "[]")
        return d

    def list_mappings_for_user(self, user: dict[str, Any]) -> list[dict[str, Any]]:
        rows = self.con.execute("SELECT * FROM sp17_om_source_mapping ORDER BY updated_at DESC, mapping_id ASC").fetchall()
        out = []
        for r in rows:
            m = self._row_to_mapping(r)
            if self.svc.iam.domain_in_scope(user, m.get("domain")):
                out.append(m)
        return out

    def get_mapping(self, mapping_id: str) -> dict[str, Any] | None:
        r = self.con.execute("SELECT * FROM sp17_om_source_mapping WHERE mapping_id=?", (mapping_id,)).fetchone()
        return self._row_to_mapping(r) if r else None

    def get_mapping_by_fqn(self, fqn: str) -> dict[str, Any] | None:
        r = self.con.execute(
            "SELECT * FROM sp17_om_source_mapping WHERE fqn=? AND status != 'ROLLED_BACK' ORDER BY version DESC LIMIT 1",
            (fqn,),
        ).fetchone()
        return self._row_to_mapping(r) if r else None

    def get_sources_overview(self, session_id: str) -> dict[str, Any]:
        """API chính màn hình /#/sources: lọc domain và tối thiểu hóa cấu hình theo quyền phía server."""
        auth = self.svc.iam.authorize(session_id, "view_workspace")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        user = auth["user"]
        perms = set(user.get("permissions") or [])
        can_manage = "manage_governance" in perms
        can_monitor = "configure_monitor" in perms
        can_discover = can_manage or ("view_governance" in perms) or can_monitor

        with self._lock:
            secrets_by_conn = self.svc.config_store.secret_info()
            raw_conns = [{**c, **secrets_by_conn.get(c["conn_id"], {})} for c in self.svc.config_store.list_connections()]
            ver_logs = self._latest_verifications_by_conn()
            last_meas = self._latest_measurement_by_conn()
            mappings = self.list_mappings_for_user(user)
            link_counts: dict[str, int] = {}
            for m in mappings:
                if m.get("conn_id") and m.get("status") != "ROLLED_BACK":
                    link_counts[m["conn_id"]] = link_counts.get(m["conn_id"], 0) + 1
            conns = [
                sanitize_connection_for_role(
                    c,
                    can_manage=can_manage,
                    ver_log=ver_logs.get(c["conn_id"]),
                    last_meas=last_meas.get(c["conn_id"]),
                    linked_count=link_counts.get(c["conn_id"], 0),
                )
                for c in raw_conns
            ]
            if can_manage or can_monitor:
                for c in conns:
                    c["monitor_count"] = len(self.svc._monitors_using_connection(c["conn_id"]))
            dialects = self.svc.config_store.connector.list_supported_dialects()
            import_audits = []
            if can_manage:
                for r in self.con.execute("SELECT * FROM sp17_om_import_audit ORDER BY audit_id DESC LIMIT 20").fetchall():
                    ad = dict(r)
                    ad["summary"] = json.loads(ad.pop("summary_json") or "{}")
                    ad["conflicts"] = json.loads(ad.pop("conflict_json") or "[]")
                    import_audits.append(ad)
            return {
                "status_code": 200,
                "catalog": self.get_catalog_status(),
                "connections": conns,
                "mappings": mappings,
                "supported_dialects": dialects if can_manage else [
                    {"db_type": d["db_type"], "label": d["label"], "driver_installed": d["driver_installed"]}
                    for d in dialects
                ],
                "import_history": import_audits,
                "permissions": {
                    "can_manage": can_manage,
                    "can_monitor": can_monitor,
                    "can_discover": can_discover,
                    "can_import_om": can_manage,
                },
            }

    def browse_om_catalog(
        self,
        session_id: str,
        *,
        level: str = "table",
        service_name: str = "",
        database_name: str = "",
        schema_name: str = "",
        search: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        """Duyệt phân cấp Service -> Database -> Schema -> Table có tìm kiếm, phân trang và lọc domain phía server."""
        auth = self.svc.iam.authorize(session_id, "view_workspace")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        user = auth["user"]
        lvl = str(level or "table").strip().lower()
        if lvl not in ("service", "database", "schema", "table"):
            return {"status_code": 400, "error": f"Cấp duyệt không hợp lệ: {lvl} (chỉ nhận service|database|schema|table)"}
        p = max(1, int(page or 1))
        ps = max(1, min(100, int(page_size or 20)))

        entities, cat_status = self._load_om_entities_normalized()
        if cat_status["catalog_mode"] == "UNREACHABLE":
            return {
                "status_code": 503,
                "catalog_state": "UNREACHABLE",
                "catalog": cat_status,
                "level": lvl,
                "items": [],
                "total": 0,
                "page": p,
                "page_size": ps,
                "has_more": False,
                "error": cat_status["error_clean"],
                "remediation_hint_vi": cat_status["remediation_hint_vi"],
            }

        with self._lock:
            existing_rows = self.con.execute("SELECT * FROM sp17_om_source_mapping WHERE status != 'ROLLED_BACK'").fetchall()
            by_entity_id = {str(r["om_entity_id"]): self._row_to_mapping(r) for r in existing_rows}
            by_fqn = {str(r["fqn"]): self._row_to_mapping(r) for r in existing_rows}

        # Lọc domain phía server trước khi tổng hợp cấp phân tầng (chặn lộ tài sản ngoài phạm vi!)
        in_scope = [e for e in entities if self.svc.iam.domain_in_scope(user, e.get("domain"))]
        visible = [e for e in in_scope if str(e.get("schema_name") or "").lower() not in SYSTEM_SCHEMAS]
        received = {"total": len(entities), "out_of_scope": len(entities) - len(in_scope), "system": len(in_scope) - len(visible)}
        if service_name:
            visible = [e for e in visible if e["service_name"] == service_name]
        if database_name:
            visible = [e for e in visible if e["database_name"] == database_name]
        if schema_name:
            visible = [e for e in visible if e["schema_name"] == schema_name]
        q = str(search or "").strip().lower()
        if q:
            visible = [
                e for e in visible
                if q in e["fqn"].lower() or q in e["table_name"].lower() or q in e["schema_name"].lower() or q in e["service_name"].lower() or q in e["domain"].lower()
            ]

        if lvl == "service":
            grouped: dict[str, dict[str, Any]] = {}
            for e in visible:
                k = f"{e['service_type']}::{e['service_name']}"
                g = grouped.setdefault(k, {"service_name": e["service_name"], "service_type": e["service_type"], "table_count": 0, "domains": set()})
                g["table_count"] += 1
                if e["domain"]:
                    g["domains"].add(e["domain"])
            all_items = [{"service_name": v["service_name"], "service_type": v["service_type"], "table_count": v["table_count"], "domains": sorted(v["domains"])} for v in sorted(grouped.values(), key=lambda x: x["service_name"])]
        elif lvl == "database":
            grouped = {}
            for e in visible:
                k = (e["service_name"], e["database_name"])
                g = grouped.setdefault(k, {"service_name": e["service_name"], "database_name": e["database_name"], "table_count": 0})
                g["table_count"] += 1
            all_items = sorted(grouped.values(), key=lambda x: (x["service_name"], x["database_name"]))
        elif lvl == "schema":
            grouped = {}
            for e in visible:
                k = (e["service_name"], e["database_name"], e["schema_name"])
                g = grouped.setdefault(k, {"service_name": e["service_name"], "database_name": e["database_name"], "schema_name": e["schema_name"], "table_count": 0})
                g["table_count"] += 1
            all_items = sorted(grouped.values(), key=lambda x: (x["service_name"], x["database_name"], x["schema_name"]))
        else:
            all_items = []
            for e in sorted(visible, key=lambda x: (x["fqn"], x["om_entity_id"])):
                mp = by_entity_id.get(e["om_entity_id"]) or by_fqn.get(e["fqn"])
                if mp and mp["om_entity_id"] == e["om_entity_id"] and mp["fqn"] != e["fqn"]:
                    link_state = "RENAME_DETECTED"
                elif mp and mp["om_entity_id"] == e["om_entity_id"]:
                    link_state = "LINKED"
                elif mp:
                    link_state = "CONFLICT_FQN"
                else:
                    link_state = "NOT_LINKED"
                all_items.append({
                    **e,
                    "link_state": link_state,
                    "mapping_id": mp["mapping_id"] if mp else None,
                    "linked_conn_id": mp["conn_id"] if mp else None,
                    "mapping_version": mp["version"] if mp else 0,
                })

        total = len(all_items)
        start = (p - 1) * ps
        page_items = all_items[start : start + ps]
        return {
            "status_code": 200,
            "catalog_state": "READY" if total > 0 else "EMPTY",
            "catalog": cat_status,
            "level": lvl,
            "filters": {"service_name": service_name, "database_name": database_name, "schema_name": schema_name, "search": search},
            "items": page_items,
            "total": total,
            "page": p,
            "page_size": ps,
            "has_more": (start + ps) < total,
            "received": received,
        }

    def _unfit_tables(self, conn: dict[str, Any], entities: list[Any]) -> dict[str, tuple[str, str]]:
        """Bảng không đọc được qua kết nối đã chọn: {om_entity_id: (mã, lý do)}. Không mở được nguồn thì không kết luận."""
        out: dict[str, tuple[str, str]] = {}
        db_type = str(conn["db_type"]).lower()
        cfg = None
        if not self.svc.production_mode:  # bản demo dùng một tệp SQLite thay cho mọi nguồn
            return out
        for ent in entities:
            if not isinstance(ent, dict):
                continue
            eid = str(ent.get("om_entity_id") or ent.get("id") or "").strip()
            fqn = str(ent.get("fqn") or ent.get("fullyQualifiedName") or "")
            want = SERVICE_DB_TYPE.get(str(ent.get("service_type") or "").lower())
            if want and want != db_type:
                out[eid] = ("DB_TYPE_MISMATCH", f"Bảng nằm ở {ent['service_type']}, còn kết nối “{conn['name']}” là {db_adapters.get_adapter(db_type).label}. Chọn hoặc tạo kết nối đúng loại.")
                continue
            if cfg is False:
                continue
            _, _, sch, tbl = _parse_fqn_parts(fqn, str(ent.get("table_name") or ""))
            sch, tbl = str(ent.get("physical_schema") or ent.get("schema_name") or sch), str(ent.get("physical_table") or ent.get("table_name") or tbl)
            if not IDENT_RE.match(tbl) or (sch and not IDENT_RE.match(sch)):
                continue
            try:
                cfg = cfg or self.svc.config_store.runtime_config(conn)
                info = sp22_conn.describe_table(self.svc.config_store.connector, cfg, tbl, schema=sch)
            except ValueError as exc:
                log.info("Chưa kiểm tra được bảng khi liên kết: %s", exc)
                info = {"reachable": False}
            if not info["reachable"]:
                cfg = False  # một lần không mở được thì thôi, không bắt người dùng chờ từng bảng
            elif not info["exists"]:
                out[eid] = ("TABLE_NOT_IN_SOURCE", f"Kết nối “{conn['name']}” không có bảng {sch}.{tbl}, hoặc tài khoản không được đọc bảng này.")
        return out

    def _classify_import_items(self, user: dict[str, Any], entities: list[dict[str, Any]], conn_id: str, om_instance: str, unfit: dict[str, tuple[str, str]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """So sánh từng thực thể chọn nhập với mapping & monitor hiện tại để phát hiện xung đột, đổi tên, trùng lặp."""
        plan_items: list[dict[str, Any]] = []
        conflicts: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        seen_fqns: set[str] = set()

        for raw in entities:
            ent = _strip_secret_fields(raw)
            eid = str(ent.get("om_entity_id") or ent.get("id") or "").strip()
            fqn = str(ent.get("fqn") or ent.get("fullyQualifiedName") or "").strip()
            if not eid or not fqn:
                conflicts.append({"om_entity_id": eid, "fqn": fqn, "code": "INVALID_ENTITY", "message": "Thiếu om_entity_id hoặc FQN"})
                continue
            if eid in seen_ids or fqn in seen_fqns:
                plan_items.append({"om_entity_id": eid, "fqn": fqn, "action": "DUPLICATE_IN_REQUEST", "skip": True, "message": "Thực thể lặp lại trong cùng yêu cầu — bỏ qua bản trùng."})
                continue
            seen_ids.add(eid)
            seen_fqns.add(fqn)

            f_svc, f_db, f_sch, f_tbl = _parse_fqn_parts(fqn, str(ent.get("table_name") or ""))
            dom = str(ent.get("domain") or "").strip().lower()
            owners = _extract_owner_names(ent)
            phys_schema = str(ent.get("physical_schema") or ent.get("schema_name") or f_sch or "main").strip()
            phys_table = str(ent.get("physical_table") or ent.get("table_name") or f_tbl).strip()

            if not self.svc.iam.domain_in_scope(user, dom):
                conflicts.append({"om_entity_id": eid, "fqn": fqn, "code": "DOMAIN_OUT_OF_SCOPE", "message": f"Không có quyền trên domain '{dom or 'chưa gán'}'"})
                continue
            if eid in unfit:
                conflicts.append({"om_entity_id": eid, "fqn": fqn, "code": unfit[eid][0], "message": unfit[eid][1]})
                continue
            if not IDENT_RE.match(phys_table):
                conflicts.append({"om_entity_id": eid, "fqn": fqn, "code": "INVALID_TABLE_IDENT", "message": f"Tên bảng vật lý không hợp lệ: '{phys_table}'"})
                continue
            if phys_schema and not IDENT_RE.match(phys_schema):
                conflicts.append({"om_entity_id": eid, "fqn": fqn, "code": "INVALID_SCHEMA_IDENT", "message": f"Tên schema vật lý không hợp lệ: '{phys_schema}'"})
                continue

            cur_by_id = self.con.execute(
                "SELECT * FROM sp17_om_source_mapping WHERE om_instance=? AND om_entity_id=?",
                (om_instance, eid),
            ).fetchone()
            cur_by_fqn = self.con.execute(
                "SELECT * FROM sp17_om_source_mapping WHERE fqn=? AND status != 'ROLLED_BACK'",
                (fqn,),
            ).fetchone()
            mon_cnt = int(
                self.con.execute("SELECT COUNT(*) FROM spm05_monitor WHERE asset_fqn=?", (fqn,)).fetchone()[0]
            )

            action = "NEW_IMPORT"
            expected_ver = 0
            existing_mapping_id = None
            conflict_code = None
            msg = "Sẽ tạo ánh xạ mới."

            if cur_by_id and cur_by_id["status"] != "ROLLED_BACK":
                existing_mapping_id = str(cur_by_id["mapping_id"])
                expected_ver = int(cur_by_id["version"])
                if cur_by_id["fqn"] != fqn:
                    action = "RENAME_DETECTED"
                    conflict_code = "RENAME_REQUIRES_CONFIRM"
                    msg = f"Phát hiện đổi tên FQN từ '{cur_by_id['fqn']}' sang '{fqn}' (giữ nguyên om_entity_id). Không tự đổi đích monitor đang chạy."
                elif (cur_by_id["conn_id"] or "") != conn_id or cur_by_id["physical_table"] != phys_table or cur_by_id["physical_schema"] != phys_schema:
                    action = "CONFLICT_TARGET_CHANGE"
                    conflict_code = "TARGET_IN_USE" if mon_cnt > 0 else "TARGET_CHANGED"
                    msg = f"Mapping đang trỏ {cur_by_id['conn_id']}:{cur_by_id['physical_schema']}.{cur_by_id['physical_table']}; xác nhận để đổi sang {conn_id}:{phys_schema}.{phys_table}."
                else:
                    action = "NO_CHANGE"
                    msg = "Ánh xạ đã tồn tại và không đổi (import lặp an toàn)."
            elif cur_by_fqn and str(cur_by_fqn["om_entity_id"]) != eid:
                action = "CONFLICT_FQN_IN_USE"
                conflict_code = "FQN_OWNED_BY_OTHER_ENTITY"
                existing_mapping_id = str(cur_by_fqn["mapping_id"])
                expected_ver = int(cur_by_fqn["version"])
                msg = f"FQN '{fqn}' đã liên kết với thực thể OM khác ({cur_by_fqn['om_entity_id']}). Từ chối ghi đè tự động."
                conflicts.append({"om_entity_id": eid, "fqn": fqn, "code": conflict_code, "message": msg})

            item = {
                "om_entity_id": eid,
                "om_entity_type": str(ent.get("om_entity_type") or "table"),
                "fqn": fqn,
                "service_name": str(ent.get("service_name") or f_svc),
                "service_type": str(ent.get("service_type") or "Database"),
                "database_name": str(ent.get("database_name") or f_db),
                "schema_name": str(ent.get("schema_name") or f_sch),
                "table_name": str(ent.get("table_name") or f_tbl),
                "domain": dom,
                "owners": owners,
                "owner_warning": "MISSING_OWNER" if not owners else None,
                "conn_id": conn_id,
                "physical_schema": phys_schema,
                "physical_table": phys_table,
                "active_monitors_count": mon_cnt,
                "existing_mapping_id": existing_mapping_id,
                "expected_version": expected_ver,
                "action": action,
                "conflict_code": conflict_code,
                "message": msg,
                "skip": action == "CONFLICT_FQN_IN_USE",
            }
            plan_items.append(item)
        return plan_items, conflicts

    def preview_om_import(self, session_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Xem trước thay đổi & xung đột trước khi nhập từ OpenMetadata (yêu cầu `manage_governance`)."""
        auth = self.svc.iam.authorize(session_id, "manage_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        conn_id = str(body.get("conn_id") or "").strip()
        entities = body.get("entities") or []
        if not conn_id:
            return {"status_code": 400, "error": "Bắt buộc chọn kết nối EW chỉ đọc (conn_id) trước khi xem trước."}
        if not isinstance(entities, list) or not entities:
            return {"status_code": 400, "error": "Chưa chọn thực thể OpenMetadata nào để nhập."}
        conn = self.svc.config_store.get_connection(conn_id)
        if not conn:
            return {"status_code": 404, "error": f"Không tìm thấy kết nối EW '{conn_id}'."}

        om_instance = self._om_instance_id()
        unfit = self._unfit_tables(conn, entities)
        with self._lock:
            items, conflicts = self._classify_import_items(auth["user"], entities, conn_id, om_instance, unfit)
            summary = {
                "new_count": sum(1 for x in items if x["action"] == "NEW_IMPORT"),
                "no_change_count": sum(1 for x in items if x["action"] == "NO_CHANGE"),
                "rename_count": sum(1 for x in items if x["action"] == "RENAME_DETECTED"),
                "conflict_count": len(conflicts) + sum(1 for x in items if x["action"] in ("CONFLICT_TARGET_CHANGE", "CONFLICT_FQN_IN_USE")),
            }
            expected_versions = {x["om_entity_id"]: x["expected_version"] for x in items if x.get("om_entity_id") and not x.get("skip")}
            token_src = json.dumps({"om_instance": om_instance, "conn_id": conn_id, "ev": expected_versions}, sort_keys=True)
            preview_token = hashlib.sha256(token_src.encode("utf-8")).hexdigest()[:16]
            return {
                "status_code": 200,
                "om_instance": om_instance,
                "conn_id": conn_id,
                "preview_token": preview_token,
                "expected_versions": expected_versions,
                "items": items,
                "conflicts": conflicts,
                "summary": summary,
                "has_blocking_conflicts": any(c["code"] in ("DOMAIN_OUT_OF_SCOPE", "INVALID_ENTITY", "INVALID_TABLE_IDENT", "INVALID_SCHEMA_IDENT", "FQN_OWNED_BY_OTHER_ENTITY", "DB_TYPE_MISMATCH", "TABLE_NOT_IN_SOURCE") for c in conflicts),
            }

    def local_assets(self) -> dict[str, dict[str, Any]]:
        """DEC-84: bảng chưa có trong OpenMetadata, khai báo ngay trong EW. Cùng cấu trúc với bảng đồng bộ về."""
        out = {}
        for r in self.con.execute("SELECT * FROM sp17_om_source_mapping WHERE om_entity_type='local_table' AND status != 'ROLLED_BACK'").fetchall():
            m = self._row_to_mapping(r)
            meta = self.con.execute("SELECT v FROM spm05_meta WHERE k=?", (f"local_asset:{m['mapping_id']}",)).fetchone()
            info = json.loads(meta["v"]) if meta else {}
            out[m["fqn"]] = {
                "asset_id": sp21_mod.canonical_asset_id(self.svc._om_instance(), "table", m["om_entity_id"]), "fqn": m["fqn"], "name": m["physical_table"], "type": "table",
                "domain": m["domain"], "tier": info.get("tier") or 3, "tier_known": bool(info.get("tier")), "description": info.get("description") or "", "tags": [],
                "owners": m["owners"], "owner_status": "ACTIVE_OWNER" if m["owners"] else "MISSING_OWNER", "team_id": info.get("team_id"),
                "columns": [c["name"] for c in info.get("columns") or []], "column_details": info.get("columns") or [], "source": "EW_LOCAL",
                "mapping_id": m["mapping_id"], "conn_id": m["conn_id"], "schema_name": m["physical_schema"], "table_name": m["physical_table"],
            }
        return out

    def register_local_table(self, session_id: str, body: dict[str, Any]) -> dict[str, Any]:
        auth = self.svc.iam.authorize(session_id, "register_table")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        user, iam = auth["user"], self.svc.iam
        can_manage = "manage_governance" in user["permissions"]
        mine = lambda dom: can_manage or iam.domain_in_scope(user, dom or "unassigned")
        text = lambda k: str(body.get(k) or "").strip()
        sch, tbl, domain, team, owner = text("schema_name"), text("table_name"), text("domain"), text("team_id"), text("owner_id")
        bad = lambda msg: {"status_code": 400, "error": msg}
        conn = self.svc.config_store.get_connection(text("conn_id"))
        if not conn:
            return bad("Chọn một kết nối đã lưu.")
        if not IDENT_RE.match(tbl) or (sch and not IDENT_RE.match(sch)):
            return bad("Tên schema hoặc bảng không hợp lệ.")
        if domain not in iam.domains_by_id:
            return bad("Chọn miền dữ liệu có trong OpenMetadata.")
        if not mine(domain):
            return {"status_code": 403, "error": "Bạn chỉ khai báo được bảng thuộc miền dữ liệu của mình."}
        if owner and not (iam.users_by_id.get(owner) or {}).get("active"):
            return bad("Người phụ trách không có hoặc đã ngừng hoạt động.")
        if team and team not in iam.teams_by_id:
            return bad("Đội phụ trách không có trong OpenMetadata.")
        if not owner and not team:
            return bad("Chọn người hoặc đội phụ trách, nếu không sự cố của bảng này không có người nhận.")
        tier = body.get("tier")
        if tier not in (None, "", 1, 2, 3, 4, 5):
            return bad("Mức quan trọng phải từ 1 đến 5.")
        cfg = self.svc.config_store.runtime_config(conn)
        info = sp22_conn.describe_table(self.svc.config_store.connector, cfg, tbl, schema=sch)
        if not info["reachable"]:
            return bad(f"Chưa đọc được bảng qua kết nối “{conn['name']}”: {info['cause']}")
        if not info["exists"]:
            return bad(f"Kết nối “{conn['name']}” không có bảng {info['schema']}.{tbl}, hoặc tài khoản không được đọc bảng này.")
        sch = info["schema"]
        with self._lock:
            used = self.con.execute("SELECT fqn, domain, status FROM sp17_om_source_mapping WHERE conn_id=? AND LOWER(physical_schema)=LOWER(?) AND LOWER(physical_table)=LOWER(?) ORDER BY status='ROLLED_BACK'", (conn["conn_id"], sch, tbl)).fetchone()
            if used and not mine(used["domain"]):  # kể cả bảng đã gỡ: không được kéo bảng của miền khác về miền mình
                return {"status_code": 409, "error_code": "TABLE_IN_OTHER_DOMAIN", "error": "Bảng này đã được gắn với miền dữ liệu khác. Liên hệ quản trị viên."}
            if used and used["status"] != "ROLLED_BACK":
                return {"status_code": 409, "error_code": "TABLE_ALREADY_LINKED", "error": f"Bảng này đã có trong hệ thống: {used['fqn']}.", "fqn": used["fqn"]}
            twins = [(f, mine(a.get("domain"))) for f, a in self.svc.fixture["assets"].items() if a.get("source") != "EW_LOCAL" and f.lower().endswith(f".{sch}.{tbl}".lower())]
            if twins and not can_manage:  # xác nhận "đây là bảng khác" là việc của quản trị viên, nếu không sẽ lách được phân quyền theo miền
                seen = next((f for f, ok in twins if ok), None)
                return {"status_code": 409, "error_code": "OM_TABLE_EXISTS", "error": f"OpenMetadata đã có {seen or 'bảng cùng tên ở miền dữ liệu khác'}. Nhờ quản trị viên liên kết bảng đó, hoặc khai báo giúp nếu đây là bảng khác."}
            if twins and not body.get("confirmed_not_in_om"):
                return {"status_code": 409, "error_code": "OM_TABLE_EXISTS", "can_confirm": True, "error": f"OpenMetadata đã có {twins[0][0]}. Hãy liên kết bảng đó. Chỉ thêm mới nếu đây là bảng khác ở hệ thống khác.", "fqn": twins[0][0]}
            db = re.sub(r"\W", "_", str(cfg.get("database") or "main")) if conn["db_type"] != "sqlite" else "main"
            fqn, now = f"{conn['conn_id']}.{db}.{sch}.{tbl}", _now_iso()
            old = self.con.execute("SELECT mapping_id FROM sp17_om_source_mapping WHERE fqn=? AND om_entity_type='local_table'", (fqn,)).fetchone()
            mid = old["mapping_id"] if old else f"MAP-{uuid.uuid4().hex[:8].upper()}"
            owners = json.dumps([owner or team], ensure_ascii=False)
            if old:  # khai báo lại bảng từng gỡ: giữ mã cũ để giám sát và sự cố cũ vẫn khớp
                self.con.execute("UPDATE sp17_om_source_mapping SET domain=?, owners_json=?, status='LINKED', version=version+1, updated_by=?, updated_at=? WHERE mapping_id=?", (domain, owners, user["user_id"], now, mid))
            else:
                self.con.execute(
                    "INSERT INTO sp17_om_source_mapping(mapping_id, om_instance, om_entity_id, om_entity_type, fqn, service_name, service_type, database_name, schema_name, table_name, domain, owners_json, "
                    "conn_id, physical_schema, physical_table, status, catalog_status, version, imported_by, updated_by, last_synced_at, created_at, updated_at) VALUES(?,?,?,'local_table',?,?,?,?,?,?,?,?,?,?,?,'LINKED','PRESENT',1,?,?,?,?,?)",
                    (mid, self._om_instance_id(), f"ew-{uuid.uuid4().hex}", fqn, conn["conn_id"], conn["db_type"], db, sch, tbl, domain, owners, conn["conn_id"], sch, tbl, user["user_id"], user["user_id"], now, now, now))
            meta = {"description": text("description")[:2000], "tier": int(tier) if tier else None, "team_id": team or None, "columns": [{"name": c["name"], "type": c["type"]} for c in info["columns"]]}
            self.con.execute("INSERT INTO spm05_meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (f"local_asset:{mid}", json.dumps(meta, ensure_ascii=False)))
            self.svc._audit(user["user_id"], user["role"], "local_table_registered", "source_mapping", mid, domain, None, "LINKED", f"Khai báo bảng {fqn} chưa có trong OpenMetadata")
            self.con.commit()
            asset = self.local_assets()[fqn]
            self.svc.fixture["assets"][fqn] = asset
            return {"status_code": 201, "asset": asset}

    def commit_om_import(self, session_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Thực thi nhập nguyên tử mapping OM <-> EW (kiểm tra confirm, expected_versions chống 409 đồng thời)."""
        auth = self.svc.iam.authorize(session_id, "manage_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        if not body.get("confirmed"):
            return {"status_code": 400, "error": "Bắt buộc xác nhận trước khi lưu ánh xạ OpenMetadata."}
        conn_id = str(body.get("conn_id") or "").strip()
        entities = body.get("entities") or []
        resolve_conflict = bool(body.get("resolve_conflict", False))
        client_expected = body.get("expected_versions") if isinstance(body.get("expected_versions"), dict) else None
        if not conn_id or not isinstance(entities, list) or not entities:
            return {"status_code": 400, "error": "Thiếu conn_id hoặc danh sách thực thể cần nhập."}
        conn = self.svc.config_store.get_connection(conn_id)
        if not conn:
            return {"status_code": 404, "error": f"Không tìm thấy kết nối EW '{conn_id}'."}

        om_instance = self._om_instance_id()
        batch_id = f"IMP-{uuid.uuid4().hex[:8].upper()}"
        user = auth["user"]
        now = _now_iso()
        imported: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []

        unfit = self._unfit_tables(conn, entities)
        with self._lock:
            items, conflicts = self._classify_import_items(user, entities, conn_id, om_instance, unfit)
            # Kiểm tra xung đột phiên bản đồng thời (2 quản trị viên cùng nhập!)
            if client_expected is not None:
                for it in items:
                    eid = it["om_entity_id"]
                    if eid in client_expected and int(client_expected[eid]) != int(it["expected_version"]):
                        return {
                            "status_code": 409,
                            "error_code": "IMPORT_VERSION_CONFLICT",
                            "error": f"Xung đột đồng thời trên thực thể '{it['fqn']}': phiên bản hiện tại v{it['expected_version']}, bạn xem trước v{client_expected[eid]}. Vui lòng xem trước lại.",
                        }

            for it in items:
                if it.get("skip") or it["action"] == "DUPLICATE_IN_REQUEST":
                    skipped.append({"fqn": it["fqn"], "reason": it["message"]})
                    continue
                if it["action"] in ("RENAME_DETECTED", "CONFLICT_TARGET_CHANGE") and not resolve_conflict:
                    skipped.append({"fqn": it["fqn"], "reason": it["message"] + " (chưa bật resolve_conflict)"})
                    continue

                eid = it["om_entity_id"]
                if it["existing_mapping_id"]:
                    mid = it["existing_mapping_id"]
                    if it["action"] == "NO_CHANGE":
                        self.con.execute(
                            "UPDATE sp17_om_source_mapping SET last_synced_at=?, catalog_status='PRESENT' WHERE mapping_id=?",
                            (now, mid),
                        )
                    else:
                        new_ver = int(it["expected_version"]) + 1
                        self.con.execute(
                            "UPDATE sp17_om_source_mapping SET fqn=?, service_name=?, service_type=?, database_name=?, "
                            "schema_name=?, table_name=?, domain=?, owners_json=?, conn_id=?, physical_schema=?, physical_table=?, "
                            "status='LINKED', catalog_status='PRESENT', version=?, updated_by=?, last_synced_at=?, updated_at=? "
                            "WHERE mapping_id=?",
                            (
                                it["fqn"], it["service_name"], it["service_type"], it["database_name"],
                                it["schema_name"], it["table_name"], it["domain"], json.dumps(it["owners"], ensure_ascii=False),
                                conn_id, it["physical_schema"], it["physical_table"],
                                new_ver, user["user_id"], now, now, mid,
                            ),
                        )
                else:
                    mid = f"MAP-{uuid.uuid4().hex[:8].upper()}"
                    cur_rolled = self.con.execute(
                        "SELECT mapping_id, version FROM sp17_om_source_mapping WHERE om_instance=? AND om_entity_id=?",
                        (om_instance, eid),
                    ).fetchone()
                    if cur_rolled:
                        mid = str(cur_rolled["mapping_id"])
                        new_ver = int(cur_rolled["version"]) + 1
                        self.con.execute(
                            "UPDATE sp17_om_source_mapping SET fqn=?, service_name=?, service_type=?, database_name=?, "
                            "schema_name=?, table_name=?, domain=?, owners_json=?, conn_id=?, physical_schema=?, physical_table=?, "
                            "status='LINKED', catalog_status='PRESENT', version=?, updated_by=?, last_synced_at=?, updated_at=? "
                            "WHERE mapping_id=?",
                            (
                                it["fqn"], it["service_name"], it["service_type"], it["database_name"],
                                it["schema_name"], it["table_name"], it["domain"], json.dumps(it["owners"], ensure_ascii=False),
                                conn_id, it["physical_schema"], it["physical_table"],
                                new_ver, user["user_id"], now, now, mid,
                            ),
                        )
                    else:
                        self.con.execute(
                            "INSERT INTO sp17_om_source_mapping("
                            "mapping_id, om_instance, om_entity_id, om_entity_type, fqn, service_name, service_type, "
                            "database_name, schema_name, table_name, domain, owners_json, conn_id, physical_schema, physical_table, "
                            "status, catalog_status, version, imported_by, updated_by, last_synced_at, created_at, updated_at"
                            ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (
                                mid, om_instance, eid, it["om_entity_type"], it["fqn"], it["service_name"], it["service_type"],
                                it["database_name"], it["schema_name"], it["table_name"], it["domain"], json.dumps(it["owners"], ensure_ascii=False),
                                conn_id, it["physical_schema"], it["physical_table"],
                                "LINKED", "PRESENT", 1, user["user_id"], user["user_id"], now, now, now,
                            ),
                        )
                rec = self.get_mapping(mid)
                if rec:
                    imported.append(rec)
                    # Đảm bảo fixture runtime nhận diện được asset mới nhập để tạo monitor ngay (không sửa enterprise_lineage tĩnh!)
                    if rec["fqn"] not in self.svc.fixture["assets"]:
                        self.svc.fixture["assets"][rec["fqn"]] = {
                            "asset_id": sp21_mod.canonical_asset_id(self.svc._om_instance(), "table", rec["om_entity_id"]),
                            "fqn": rec["fqn"],
                            "name": rec["physical_table"],
                            "type": "table",
                            "domain": rec["domain"] or "unassigned",  # không đoán miền: chỉ người có phạm vi toàn bộ thấy, giống luật bảng OpenMetadata chưa gán miền
                            "tier": 3,
                            "owners": rec["owners"],
                            "owner_status": "ACTIVE_OWNER" if rec["owners"] else "MISSING_OWNER",
                            "team_id": f"team_{rec['domain']}" if rec["domain"] else None,
                            "columns": [],
                            "source": "SP17_OM_IMPORT",
                        }

            summary = {"imported_count": len(imported), "skipped_count": len(skipped), "conflict_count": len(conflicts)}
            self.con.execute(
                "INSERT INTO sp17_om_import_audit(import_batch_id, om_instance, action, actor_id, status, summary_json, conflict_json, created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (
                    batch_id, om_instance, "om_import_commit", user["user_id"],
                    "PARTIAL" if (skipped or conflicts) and imported else ("COMPLETED" if imported else "NO_CHANGES"),
                    json.dumps(summary, ensure_ascii=False),
                    json.dumps(conflicts, ensure_ascii=False),
                    now,
                ),
            )
            self.svc._audit(
                user["user_id"], user["role"], "sp17_om_import", "source_mapping", batch_id, "all",
                None, "LINKED", f"Nhập {len(imported)} nguồn từ OpenMetadata liên kết {conn_id} (bỏ qua {len(skipped)})",
            )
            self.con.commit()

        return {
            "status_code": 200,
            "import_batch_id": batch_id,
            "imported": imported,
            "skipped": skipped,
            "conflicts": conflicts,
            "summary": summary,
        }

    def rollback_mapping(self, session_id: str, mapping_id: str, *, reason: str = "") -> dict[str, Any]:
        """Thu hồi ánh xạ OM <-> EW an toàn (KHÔNG tự xóa monitor đang hoạt động!)."""
        auth = self.svc.iam.authorize(session_id, "manage_governance")
        if not auth["allowed"]:
            return {"status_code": auth["status_code"], "error": auth["reason"]}
        user = auth["user"]
        with self._lock:
            mp = self.get_mapping(mapping_id)
            if not mp:
                return {"status_code": 404, "error": f"Không tìm thấy ánh xạ '{mapping_id}'"}
            active_mons = int(
                self.con.execute(
                    "SELECT COUNT(*) FROM spm05_monitor WHERE asset_fqn=? AND mode='ACTIVE'",
                    (mp["fqn"],),
                ).fetchone()[0]
            )
            if active_mons > 0:
                return {
                    "status_code": 409,
                    "error_code": "MAPPING_IN_USE_BY_ACTIVE_MONITOR",
                    "error": f"Không thể rollback mapping '{mapping_id}': còn {active_mons} monitor ACTIVE đang gắn với '{mp['fqn']}'. Hãy tạm dừng monitor trước.",
                }
            new_ver = int(mp["version"]) + 1
            now = _now_iso()
            self.con.execute(
                "UPDATE sp17_om_source_mapping SET status='ROLLED_BACK', version=?, updated_by=?, updated_at=? WHERE mapping_id=?",
                (new_ver, user["user_id"], now, mapping_id),
            )
            self.svc._audit(
                user["user_id"], user["role"], "sp17_mapping_rollback", "source_mapping", mapping_id, mp["domain"] or "all",
                mp["status"], "ROLLED_BACK", reason.strip() or f"Rollback ánh xạ {mp['fqn']} (không xóa monitor cũ)",
            )
            self.con.commit()
            if mp["om_entity_type"] == "local_table":
                self.svc.fixture["assets"].pop(mp["fqn"], None)
            return {"status_code": 200, "mapping": self.get_mapping(mapping_id)}
