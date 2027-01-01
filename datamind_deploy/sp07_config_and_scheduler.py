"""SP-07 (Agents 2, 3, 6): Configuration Center (12 phân hệ + History/Rollback),
Multi-DB 7-Dialect Read-Only Connector (tái dùng dq_ew/db_adapters.py) và
Monitoring Scheduler kết nối thật Collector -> dq_ew.Engine -> Incident -> Outbox Worker.

Tuân thủ AGENTS.md:
- R-01, R-02: Chỉ dùng thư viện chuẩn Python 3.11+; driver CSDL bên ngoài import lười trong dq_ew/db_adapters.py.
- R-04..R-07: Truy vấn chỉ đọc tham số hóa, kiểm tra định danh regex + adapter.qid(), mode=ro, PRAGMA query_only=1, timeout, fetchmany.
- R-18..R-20: Đóng kết nối với closing(), khóa luồng RLock, khóa chu kỳ scheduler BUSY_409.
- R-24: Cấm lưu mật khẩu/token dạng rõ; chỉ lưu tên biến môi trường (*_env).
- R-28: Kiểm tra khoảng hợp lệ cho mọi tham số detector & SLA; không tự chốt Q-26/Q-58/Q-59.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import importlib.util
import hashlib
import math
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import ssl
from statistics import median
import sys
import threading
import time
import urllib.parse
import uuid
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT / "dq_ew"), str(ROOT / "datamind_deploy"), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import db_adapters
import delivery_reliability as dr
from engine import Engine
import enterprise_lineage as el
import om_spm05_iam as spm05_iam
import sp19_om_pilot as pilot
import sp06_data_collector as col_mod
import sp06_ops_worker as ops_worker
import sp08_runtime_core as sp08_core
import sp12_dq_collectors as sp12_col
import sp12a_llm_vault_and_providers as llm_mod
import sp22_ai_writes as sp22_ai
import sp22_connections as sp22_conn

log = logging.getLogger(__name__)
TZ_VN = timezone(timedelta(hours=7))
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
FORBIDDEN_SECRET_KEYS = ("password", "passwd", "secret", "token", "api_key", "jwt", "access_key")

SP07_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sp07_config_section (
    section TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sp07_config_history (
    history_id INTEGER PRIMARY KEY AUTOINCREMENT,
    section TEXT NOT NULL,
    version INTEGER NOT NULL,
    actor_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    before_json TEXT NOT NULL,
    after_json TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sp07_db_connection (
    conn_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    db_type TEXT NOT NULL,
    config_json TEXT NOT NULL,
    status TEXT NOT NULL,
    verification_status TEXT NOT NULL,
    last_tested_at TEXT,
    last_error TEXT,
    created_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sp22_db_connection_secret (
    conn_id TEXT PRIMARY KEY,
    secret_version TEXT NOT NULL,
    crypto_backend TEXT NOT NULL,
    key_version INTEGER NOT NULL,
    nonce_b64 TEXT NOT NULL,
    ciphertext_b64 TEXT NOT NULL,
    tag_b64 TEXT NOT NULL,
    aad_hash TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sp07_scheduler_run (
    run_id TEXT PRIMARY KEY,
    trigger_type TEXT NOT NULL,
    monitor_id TEXT NOT NULL,
    observed_for TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    status TEXT NOT NULL,
    incident_id TEXT,
    details_json TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_sp07_run_idem ON sp07_scheduler_run(idempotency_key, status);
CREATE INDEX IF NOT EXISTS ix_sp07_run_mon ON sp07_scheduler_run(monitor_id, started_at DESC);
"""


def is_breach(ev: dict[str, Any]) -> bool | None:
    """Kỳ có vượt ngưỡng không; None khi kỳ không cho kết luận (thiếu dữ liệu, lỗi nguồn)."""
    st = ev.get("raw_status") or ev.get("status")
    return st != "PASS" if st in ("PASS", "WARN", "FAIL") else None


def breach_confirmed(previous: list[bool], consecutive_n: int) -> bool:
    """Kỳ hiện tại vượt ngưỡng đã đủ N kỳ liên tiếp chưa; previous xếp mới nhất trước, chỉ gồm kỳ có kết luận."""
    need = max(0, consecutive_n - 1)
    return len(previous) >= need and all(previous[:need])


# DEC-83: tham số dự báo, chờ xác nhận Q-83. horizon = 0 thì tắt
FORECAST_DEFAULTS = {"forecast_min_points": 5, "forecast_horizon": 3, "forecast_consistency": 0.8}
FORECAST_WINDOW = 14  # bằng cửa sổ của Chạy thử và trang Sức khỏe dữ liệu
# Các nhóm đo trạng thái lúc này (độ trễ, schema, job, sự cố upstream, cam kết), không đo lại được cho kỳ đã qua
NO_HISTORY_DQ = ("DQ-01", "DQ-09", "DQ-10", "DQ-12", "DQ-16")


def series_key(mon: dict[str, Any], cfg: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps([mon["asset_fqn"], mon.get("column_name"), cfg], sort_keys=True, default=str).encode()).hexdigest()[:16]


def alert_limit(dq: str, spec: dict[str, Any], ev: dict[str, Any]) -> tuple[str, float] | None:
    """Mức cố định mà vượt qua là báo. So với lịch sử thì mức đổi theo từng kỳ nên không dự báo được."""
    if dq == "DQ-02":
        return ("low", float(spec["min_rows"])) if spec.get("min_rows") is not None else None
    if dq == "DQ-03":
        marks = [float(spec[k]) for k in ("warn_threshold", "fail_threshold") if spec.get(k) is not None]
        return ("high", min(marks)) if marks else None
    rng = ev.get("expected_range")
    return ("high", float(rng[1])) if ev.get("method") == "RULE" and isinstance(rng, list) and len(rng) == 2 and rng[1] else None


def forecast_breach(values: list[float], limit: tuple[str, float] | None, params: dict[str, Any]) -> dict[str, Any] | None:
    """DEC-83: xu hướng Theil-Sen của các kỳ gần nhất có chạm mức báo trong vài kỳ tới không. values xếp cũ trước."""
    cfg = {k: float(params.get(k, v)) for k, v in FORECAST_DEFAULTS.items()}
    n, horizon = len(values), int(cfg["forecast_horizon"])
    if not limit or horizon < 1 or n < int(cfg["forecast_min_points"]):
        return None
    side, mark = limit
    sign = 1.0 if side == "high" else -1.0
    slopes = [sign * (values[j] - values[i]) / (j - i) for i in range(n) for j in range(i + 1, n)]
    slope = median(slopes)
    if slope <= 0 or sum(x > 0 for x in slopes) / len(slopes) < cfg["forecast_consistency"]:
        return None
    # mức hiện tại lấy theo đường xu hướng để một kỳ nhiễu cuối cùng không quyết định kết quả
    level = median(sign * v - slope * i for i, v in enumerate(values)) + slope * (n - 1)
    ahead = max(1, math.floor((sign * mark - level) / slope) + 1)
    if ahead > horizon:
        return None
    return {"periods_ahead": ahead, "limit": mark, "side": side, "points": n, "per_period": round(sign * slope, 8),
            "projected": round(sign * (level + slope * ahead), 8)}


def usable_as_history(dq: str, ev: dict[str, Any], value: Any, denom: Any, det_params: dict[str, Any]) -> bool:
    """Điểm được dùng làm mức tham chiếu. Lập lịch và chạy thử dùng chung để cho cùng kết quả (ISSUE-32)."""
    return (not is_breach(ev) and (ev.get("status") == "PASS" or bool(ev.get("cold_start")))
            and isinstance(value, (int, float)) and math.isfinite(value)
            and (dq == "DQ-02" or (denom or 0) >= int(det_params.get("min_sample_size", 30))))


def _now_dt() -> datetime:
    return datetime.now(TZ_VN)


def _now_iso() -> str:
    return _now_dt().isoformat(timespec="seconds")


def reject_plaintext_secrets(obj: Any, path: str = "") -> None:
    """R-24: Từ chối mọi trường chứa mật khẩu/token dạng rõ; chỉ chấp nhận biến môi trường (*_env)."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            full = f"{path}.{k}" if path else str(k)
            if any(bad in kl for bad in FORBIDDEN_SECRET_KEYS) and not kl.endswith("_env"):
                if v not in (None, ""):
                    raise ValueError(
                        f"Từ chối lưu thông tin nhạy cảm dạng rõ tại '{full}' (R-24). "
                        f"Chỉ được cấu hình tên biến môi trường (ví dụ: password_env / token_env)."
                    )
            reject_plaintext_secrets(v, full)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            reject_plaintext_secrets(item, f"{path}[{idx}]")


def validate_sql_ident(name: str, adapter: db_adapters.BaseAdapter, field: str = "identifier") -> str:
    """R-05: Kiểm tra regex chặt trước khi quote bằng adapter.qid()."""
    s = str(name or "").strip()
    if not IDENT_RE.match(s):
        raise ValueError(f"Định danh SQL '{field}' không hợp lệ: {name!r}")
    return adapter.qid(s)


def default_config_sections(*, om_base_url: str = "", om_version: str = "1.5.0", gateway_url: str = "") -> dict[str, dict[str, Any]]:
    """Giá trị cấu hình mặc định an toàn (R-24 để trống secret, Q-26/Q-58/Q-59 ghi rõ chờ phê duyệt)."""
    return {
        "openmetadata_connection": {
            "base_url": str(om_base_url or os.environ.get("OM_BASE_URL", "")).strip(),
            "public_url": "",
            "om_version": str(om_version or os.environ.get("OM_VERSION", "1.5.0")).strip(),
            "token_env": "OM_BOT_TOKEN" if os.getenv("OM_BOT_TOKEN") or not os.getenv("OM_JWT_TOKEN") else "OM_JWT_TOKEN",
            "pilot_schema": "", "api_version": "v1", "auth_provider": "oidc",
            "oidc_jwks_uri": os.getenv("DQ_OIDC_JWKS_URI", ""),
            "credential_rotation_max_days": None,
            "oidc_issuer": os.environ.get("DQ_OIDC_ISSUER", "").strip(),
            "oidc_audience": os.environ.get("DQ_OIDC_AUDIENCE", "").strip(),
            "oidc_secret_env": "DQ_OIDC_HS256_SECRET",
            "sync_interval_s": 300,
            "cache_ttl_s": 60,
            "incremental_sync": True,
            "open_incident_from_tests": True,  # DEC-78, Q-79
            "max_retries": 2,
        },
        "iam_mapping": {
            "source_of_truth": "OpenMetadata",
            "allow_local_user_creation": False,
            "default_deny": True,
            "policy_note": "Q-26 đang chờ phê duyệt chính thức; không tự nâng quyền vượt ánh xạ OpenMetadata.",
            "role_map": {
                "DataEngineer": "Data Engineer",
                "DataSteward": "Data Steward",
                "DataOwner": "Data Owner",
                "DataConsumer": "Manager",
                "DataPlatformOps": "Data Platform Ops",
                "Admin": "Administrator",
            },
        },
        "detector_parameters": {
            "mad_z_thresh": 3.5,
            "cusum_k": 0.5,
            "cusum_h": 5.0,
            "psi_warn": 0.15,
            "psi_fail": 0.25,
            "eta_slack_warn_min": 15,
            "min_sample_size": 30,
            "consecutive_n_default": 1,
            **FORECAST_DEFAULTS,
        },
        "tier_sla": {
            "tier_1": {"sla_minutes": 30, "ack_minutes": 15, "resolve_minutes": 60, "escalation_team": "team_banking"},
            "tier_2": {"sla_minutes": 60, "ack_minutes": 30, "resolve_minutes": 180, "escalation_team": "team_finance"},
            "tier_3": {"sla_minutes": 240, "ack_minutes": 60, "resolve_minutes": 480, "escalation_team": "team_ecommerce"},
            "tier_4": {"sla_minutes": 1440, "ack_minutes": 240, "resolve_minutes": 1440, "escalation_team": "team_telecom"},
            "policy_note": "Các số mặc định là tạm thời, chờ xác nhận.",
        },
        "scheduler_and_maintenance": {
            "enabled": True,
            "interval_seconds": 300,
            "max_concurrent_monitors": 2,
            "query_timeout_s": 10,
            "default_cadence": "D-1",
            "timezone": "Asia/Ho_Chi_Minh",
            "expected_arrival_hm": "06:00",
            "settle_window_min": 0,
            "retry_backoff_base_s": 30,
            "max_backoff_s": 3600,
            "max_retries": 3,
            "lease_ttl_s": 120,
            "holidays": [],
            "maintenance_windows": [
                {
                    "id": "MW-001",
                    "title": "Bảo trì định kỳ cuối tuần kho Viễn thông",
                    "domain": "telecom",
                    "asset_fqn": "",
                    "start_at": "2026-12-26T00:00:00+07:00",
                    "end_at": "2026-12-26T04:00:00+07:00",
                    "active": True,
                }
            ],
        },
        "notification_escalation": {
            "dry_run": True,
            "primary_channel": "oncall_chat",
            "fallback_channel": "email",
            "webhook_url_env": "DQ_WEBHOOK_URL",
            "smtp_host": "",
            "max_attempts": 3,
            "backoff_seconds": 60,
            "escalation_minutes": 30,
            "policy_note": "Q-58: Mặc định dry_run=True khi chưa được cấp phép gửi cảnh báo ra kênh ngoài.",
        },
        "ai_gateway": {
            "gateway_url": str(gateway_url or os.environ.get("DQ_AI_GATEWAY_URL", "")).strip(),
            "token_env": "DQ_AI_GATEWAY_TOKEN",
            "allowed_hosts": os.environ.get("DQ_AI_GATEWAY_ALLOWED_HOSTS", "").strip(),
            "timeout_s": 5,
            "fallback_enabled": False,
            "read_only": True,
            "block_pii_and_raw_rows": True,
        },
        "remediation_agents": sp22_ai.default_agents(),
    }


def validate_config_section(section: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Kiểm tra hợp lệ chặt chẽ cho từng phân hệ cấu hình (R-24, R-28)."""
    if not isinstance(payload, dict):
        raise ValueError("Dữ liệu cấu hình phải là đối tượng JSON hợp lệ")
    reject_plaintext_secrets(payload)

    if section == "openmetadata_connection":
        opts = pilot.validate_options(payload)
        if not re.fullmatch(r"v?[0-9]{1,3}\.[0-9]{1,3}(?:\.[0-9]{1,4})?", str(payload.get("om_version") or "1.5.0").strip()):
            raise ValueError("Nhập phiên bản OpenMetadata dạng 1.5.4.")
        sync_iv = int(payload.get("sync_interval_s", 300))
        ttl = int(payload.get("cache_ttl_s", 60))
        retries = int(payload.get("max_retries", 2))
        if not (30 <= sync_iv <= 86400):
            raise ValueError("sync_interval_s phải nằm trong khoảng 30..86400 giây")
        if not (0 <= ttl <= 3600):
            raise ValueError("cache_ttl_s phải nằm trong khoảng 0..3600 giây")
        if not (0 <= retries <= 5):
            raise ValueError("max_retries phải nằm trong khoảng 0..5")
        return {
            **opts,
            "om_version": str(payload.get("om_version") or "1.5.0").strip(),
            "oidc_audience": str(payload.get("oidc_audience") or "").strip(),
            "oidc_secret_env": str(payload.get("oidc_secret_env") or "DQ_OIDC_HS256_SECRET").strip(),
            "sync_interval_s": sync_iv,
            "cache_ttl_s": ttl,
            "incremental_sync": bool(payload.get("incremental_sync", True)),
            "open_incident_from_tests": bool(payload.get("open_incident_from_tests", True)),
            "max_retries": retries,
        }

    if section == "iam_mapping":
        if payload.get("allow_local_user_creation") is True:
            raise ValueError("Cấm tạo tài khoản cục bộ trùng với OpenMetadata (OpenMetadata-first)")
        if payload.get("default_deny") is False:
            raise ValueError("Không được tắt chính sách từ chối mặc định (default_deny=True)")
        rmap = payload.get("role_map") or {}
        if not isinstance(rmap, dict) or not rmap:
            raise ValueError("role_map không được rỗng")
        valid_roles = set(spm05_iam.ROLE_PERMISSIONS.keys())
        clean_map = {}
        for k, v in rmap.items():
            if str(v) not in valid_roles:
                raise ValueError(f"Vai trò EW đích '{v}' không hợp lệ (chỉ chấp nhận {sorted(valid_roles)})")
            clean_map[str(k).strip()] = str(v)
        return {
            "source_of_truth": "OpenMetadata",
            "allow_local_user_creation": False,
            "default_deny": True,
            "policy_note": str(payload.get("policy_note") or "Q-26 đang chờ phê duyệt chính thức."),
            "role_map": clean_map,
        }

    if section == "detector_parameters":
        mad_z = float(payload.get("mad_z_thresh", 3.5))
        ck = float(payload.get("cusum_k", 0.5))
        ch = float(payload.get("cusum_h", 5.0))
        pw = float(payload.get("psi_warn", 0.15))
        pf = float(payload.get("psi_fail", 0.25))
        eta_s = int(payload.get("eta_slack_warn_min", 15))
        min_n = int(payload.get("min_sample_size", 30))
        consec = int(payload.get("consecutive_n_default", 1))
        if not (1.5 <= mad_z <= 10.0):
            raise ValueError("mad_z_thresh phải trong khoảng 1.5..10.0")
        if not (0.1 <= ck <= 5.0) or not (1.0 <= ch <= 20.0):
            raise ValueError("cusum_k phải trong 0.1..5.0 và cusum_h phải trong 1.0..20.0")
        if not (0.05 <= pw < pf <= 1.0):
            raise ValueError("psi_warn phải nhỏ hơn psi_fail và nằm trong 0.05..1.0")
        if not (0 <= eta_s <= 180):
            raise ValueError("eta_slack_warn_min phải trong 0..180 phút")
        if not (5 <= min_n <= 10000):
            raise ValueError("min_sample_size phải trong 5..10000")
        if not (1 <= consec <= 10):
            raise ValueError("consecutive_n_default phải trong 1..10")
        fc = {k: float(payload.get(k, v)) for k, v in FORECAST_DEFAULTS.items()}
        if not (3 <= fc["forecast_min_points"] <= FORECAST_WINDOW) or not (0 <= fc["forecast_horizon"] <= 14):
            raise ValueError(f"Dự báo cần từ 3 đến {FORECAST_WINDOW} kỳ đã đo và nhìn trước từ 0 đến 14 kỳ (0: tắt dự báo)")
        if not (0.5 <= fc["forecast_consistency"] <= 1.0):
            raise ValueError("Mức nhất quán của xu hướng phải trong 50% đến 100%")
        return {
            "mad_z_thresh": round(mad_z, 3),
            "cusum_k": round(ck, 3),
            "cusum_h": round(ch, 3),
            "psi_warn": round(pw, 3),
            "psi_fail": round(pf, 3),
            "eta_slack_warn_min": eta_s,
            "min_sample_size": min_n,
            "consecutive_n_default": consec,
            "forecast_min_points": int(fc["forecast_min_points"]),
            "forecast_horizon": int(fc["forecast_horizon"]),
            "forecast_consistency": round(fc["forecast_consistency"], 3),
        }

    if section == "tier_sla":
        clean = {"policy_note": str(payload.get("policy_note") or "")}
        for tk in ("tier_1", "tier_2", "tier_3", "tier_4"):
            cfg = payload.get(tk) or {}
            sla = int(cfg.get("sla_minutes", 60))
            ack = int(cfg.get("ack_minutes", 30))
            res = int(cfg.get("resolve_minutes", 120))
            if sla <= 0 or ack <= 0 or res < ack:
                raise ValueError(f"Hạn xử lý của {tk.replace('tier_', 'mức ')} phải lớn hơn 0 phút.")
            clean[tk] = {
                "sla_minutes": sla,
                "ack_minutes": ack,
                "resolve_minutes": res,
                "escalation_team": str(cfg.get("escalation_team") or "").strip(),
            }
        return clean

    if section == "scheduler_and_maintenance":
        iv = int(payload.get("interval_seconds", 300))
        mc = int(payload.get("max_concurrent_monitors", 2))
        to = int(payload.get("query_timeout_s", 10))
        if not (10 <= iv <= 86400):
            raise ValueError("interval_seconds phải trong khoảng 10..86400")
        if not (1 <= mc <= 16):
            raise ValueError("max_concurrent_monitors phải trong khoảng 1..16")
        if not (1 <= to <= 300):
            raise ValueError("query_timeout_s phải trong khoảng 1..300 giây")
        mws = []
        for idx, mw in enumerate(payload.get("maintenance_windows") or []):
            if not isinstance(mw, dict):
                continue
            title = str(mw.get("title") or "").strip()
            start_at = str(mw.get("start_at") or "").strip()
            end_at = str(mw.get("end_at") or "").strip()
            if not title or not start_at or not end_at:
                raise ValueError("Mỗi cửa sổ bảo trì phải có tiêu đề, start_at và end_at")
            dt_s = datetime.fromisoformat(start_at)
            dt_e = datetime.fromisoformat(end_at)
            if dt_e <= dt_s:
                raise ValueError(f"Cửa sổ bảo trì '{title}' có end_at <= start_at")
            mws.append({
                "id": str(mw.get("id") or f"MW-{idx+1:03d}"),
                "title": title,
                "domain": str(mw.get("domain") or "").strip().lower(),
                "asset_fqn": str(mw.get("asset_fqn") or "").strip(),
                "start_at": start_at,
                "end_at": end_at,
                "active": bool(mw.get("active", True)),
            })
        cadence = str(payload.get("default_cadence") or "D-1").strip()
        if cadence not in sp08_core.BusinessTimeResolver.SUPPORTED_CADENCES:
            raise ValueError(f"default_cadence '{cadence}' không hợp lệ (hỗ trợ {sorted(sp08_core.BusinessTimeResolver.SUPPORTED_CADENCES)})")
        retry_base = int(payload.get("retry_backoff_base_s", 30))
        max_bo = int(payload.get("max_backoff_s", 3600))
        max_ret = int(payload.get("max_retries", 3))
        lease_ttl = int(payload.get("lease_ttl_s", 120))
        settle_m = int(payload.get("settle_window_min", 0))
        if not (0 <= settle_m <= 240) or not (1 <= max_ret <= 10) or not (5 <= lease_ttl <= 3600) or not (1 <= retry_base <= 3600) or not (retry_base <= max_bo <= 86400):
            raise ValueError("Tham số settle_window/retry/backoff/lease vượt khoảng cho phép")
        return {
            "enabled": bool(payload.get("enabled", True)),
            "interval_seconds": iv,
            "max_concurrent_monitors": mc,
            "query_timeout_s": to,
            "default_cadence": cadence,
            "timezone": "Asia/Ho_Chi_Minh",
            "expected_arrival_hm": str(payload.get("expected_arrival_hm") or "06:00").strip(),
            "settle_window_min": settle_m,
            "retry_backoff_base_s": retry_base,
            "max_backoff_s": max_bo,
            "max_retries": max_ret,
            "lease_ttl_s": lease_ttl,
            "holidays": [str(h).strip() for h in (payload.get("holidays") or []) if str(h).strip()],
            "maintenance_windows": mws,
        }

    if section == "notification_escalation":
        ma = int(payload.get("max_attempts", 3))
        bo = int(payload.get("backoff_seconds", 60))
        esc = int(payload.get("escalation_minutes", 30))
        if not (1 <= ma <= 10) or not (5 <= bo <= 3600) or not (5 <= esc <= 1440):
            raise ValueError("Tham số retry/escalation vượt giới hạn cho phép")
        fb = str(payload["fallback_channel"] if "fallback_channel" in payload else "email").strip()
        if fb == dr.OM_CHANNEL or (payload.get("primary_channel") == dr.OM_CHANNEL and not fb):
            raise ValueError("Chọn kênh dự phòng khác OpenMetadata: dự báo, nhắc quá hạn và bảng chưa có trong OpenMetadata vẫn gửi qua kênh này.")
        return {
            "dry_run": bool(payload.get("dry_run", True)),
            "primary_channel": str(payload.get("primary_channel") or "oncall_chat").strip(),
            "fallback_channel": fb,
            "webhook_url_env": str(payload.get("webhook_url_env") or "DQ_WEBHOOK_URL").strip(),
            "smtp_host": str(payload.get("smtp_host") or "").strip(),
            "max_attempts": ma,
            "backoff_seconds": bo,
            "escalation_minutes": esc,
            "policy_note": str(payload.get("policy_note") or "Q-58: Chờ phê duyệt gửi cảnh báo kênh ngoài."),
        }

    if section == "ai_gateway":
        url = str(payload.get("gateway_url") or "").strip()
        if url:
            parsed = urllib.parse.urlparse(url)
            if parsed.scheme not in ("http", "https") or not parsed.hostname:
                raise ValueError("gateway_url phải dùng http:// hoặc https://")
        if payload.get("read_only") is False:
            raise ValueError("AI Gateway bắt buộc chạy chế độ chỉ đọc (read_only=True)")
        to = float(payload.get("timeout_s", 5))
        if not (1.0 <= to <= 60.0):
            raise ValueError("timeout_s của AI Gateway phải trong khoảng 1..60 giây")
        return {
            "gateway_url": url,
            "token_env": str(payload.get("token_env") or "DQ_AI_GATEWAY_TOKEN").strip(),
            "allowed_hosts": str(payload.get("allowed_hosts") or "").strip(),
            "timeout_s": to,
            "fallback_enabled": False,
            "read_only": True,
            "block_pii_and_raw_rows": True,
        }

    if section == "remediation_agents":
        return sp22_ai.validate_agents(payload)

    raise ValueError(f"Phân hệ cấu hình không hỗ trợ: {section}")


def _is_driver_installed(db_type: str) -> bool:
    if db_type == "sqlite":
        return True
    adapter = db_adapters.get_adapter(db_type)
    mods = getattr(adapter, "driver_modules", ()) or ()
    for m in mods:
        try:
            if importlib.util.find_spec(m) is not None:
                return True
        except (ModuleNotFoundError, ValueError):
            continue
    return False


class MultiDBConnector:
    """Agent 2: Kết nối chỉ đọc 7 dialect tái dùng trực tiếp dq_ew/db_adapters.py."""

    def __init__(self) -> None:
        self._sem_lock = threading.Lock()
        self._semaphores: dict[str, threading.Semaphore] = {}

    def _get_semaphore(self, conn_id: str, max_concurrency: int) -> threading.Semaphore:
        key = f"{conn_id}:{max(1, int(max_concurrency))}"
        with self._sem_lock:
            if key not in self._semaphores:
                self._semaphores[key] = threading.Semaphore(max(1, int(max_concurrency)))
            return self._semaphores[key]

    @staticmethod
    def list_supported_dialects() -> list[dict[str, Any]]:
        """Liệt kê đủ 7 dialect từ dq_ew/db_adapters.py kèm trạng thái cài đặt driver thực tế."""
        out = []
        for dtype, inst in db_adapters.ADAPTERS.items():
            installed = _is_driver_installed(dtype)
            out.append({
                "db_type": dtype,
                "label": inst.label,
                "default_port": inst.default_port,
                "driver_modules": list(inst.driver_modules),
                "driver_installed": installed,
                "tls_modes": list(sp22_conn.TLS_MODES.get(dtype, ())),
                "verification_status": "VERIFIED_LOCAL" if (dtype == "sqlite" and installed) else "UNVERIFIED",
                "verification_note": (
                    "Kiểm chứng thực tế bằng truy vấn SQLite chỉ đọc cục bộ"
                    if (dtype == "sqlite" and installed)
                    else "Driver hoặc môi trường CSDL chưa sẵn có cục bộ — hỗ trợ cấu hình và sinh SQL dry-run (UNVERIFIED)"
                ),
            })
        return out

    @staticmethod
    def validate_connection_payload(body: dict[str, Any]) -> dict[str, Any]:
        """Kiểm tra cấu hình kết nối DB mới/cập nhật, cấm mật khẩu rõ (R-24)."""
        if not isinstance(body, dict):
            raise ValueError("Payload kết nối CSDL không hợp lệ")
        reject_plaintext_secrets(body)
        db_type = str(body.get("db_type") or "").strip().lower()
        if db_type not in db_adapters.ADAPTERS:
            raise ValueError(f"Dialect '{db_type}' không hỗ trợ. 7 dialect hợp lệ: {sorted(db_adapters.ADAPTERS.keys())}")
        name = str(body.get("name") or "").strip()
        if not name:
            raise ValueError("Bắt buộc nhập tên kết nối CSDL")
        max_conc = int(body.get("max_concurrency", 2))
        timeout_s = float(body.get("query_timeout_s", 5.0))
        row_limit = int(body.get("row_limit", 10000))
        if not (1 <= max_conc <= 16):
            raise ValueError("max_concurrency phải trong khoảng 1..16")
        if not (0.1 <= timeout_s <= 300.0):
            raise ValueError("query_timeout_s phải trong khoảng 0.1..300 giây")
        if not (10 <= row_limit <= 500000):
            raise ValueError("row_limit phải trong khoảng 10..500000")
        if body.get("read_only") is False:
            raise ValueError("Kết nối thu thập metric bắt buộc bật chế độ chỉ đọc (read_only=True)")

        cfg = {
            "db_type": db_type,
            "name": name,
            "host": str(body.get("host") or ("localhost" if db_type != "sqlite" else "")).strip(),
            "port": int(body.get("port") or db_adapters.ADAPTERS[db_type].default_port or 0),
            "database": str(body.get("database") or "").strip(),
            "schema": str(body.get("schema") or ("main" if db_type == "sqlite" else "")).strip(),
            "path": str(body.get("path") or "").strip(),
            "username": str(body.get("username") or "").strip(),
            "password_env": str(body.get("password_env") or "").strip(),
            "max_concurrency": max_conc,
            "query_timeout_s": timeout_s,
            "row_limit": row_limit,
            "read_only": True,
        }
        tls = str(body.get("tls") or "").strip()
        if tls and tls not in sp22_conn.TLS_MODES.get(db_type, ()):
            raise sp22_conn.FieldError("tls", "Loại cơ sở dữ liệu này không có mức mã hóa đã chọn.")
        if tls:
            cfg["tls"] = tls
        if cfg["password_env"] in sp22_conn.SYSTEM_SECRET_ENVS:
            raise sp22_conn.FieldError("password", "Biến môi trường này là bí mật của chính hệ thống, không dùng cho kết nối nguồn.")
        if db_type == "sqlite" and not cfg["path"]:
            raise ValueError("Kết nối SQLite bắt buộc khai báo đường dẫn tệp (path)")
        return cfg

    @staticmethod
    def _open_sqlite_readonly(path: str, timeout_s: float) -> sqlite3.Connection:
        p = Path(path).resolve()
        if not p.is_file():
            raise col_mod.SourceUnavailableError(f"Không tìm thấy tệp SQLite nguồn: {p}")
        uri = f"file:{urllib.parse.quote(p.as_posix())}?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=max(0.5, float(timeout_s)))
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only = 1")
        deadline = time.monotonic() + max(0.05, float(timeout_s))

        def _guard() -> int:
            return 1 if time.monotonic() > deadline else 0

        con.set_progress_handler(_guard, 2000)
        return con

    def test_connection(self, conn_cfg: dict[str, Any], *, live_access: bool = False) -> dict[str, Any]:
        """Kiểm tra kết nối CSDL CHỈ ĐỌC.

        SP-16/SP-17 (RB-06):
        - Mặc định (`live_access=False`): với SQLite/DuckDB đọc tệp cục bộ thật; với 5 CSDL máy chủ
          chỉ kiểm tra tham số cấu hình (`mode='dry_run_ready'`, `ok=False`, `verification_status='UNVERIFIED'`).
        - Chỉ khi người có quyền chủ động chọn `live_access=True`: mới mở kết nối chỉ đọc thực tế qua
          driver DB-API, chạy `SELECT 1` (Oracle: `SELECT 1 FROM DUAL`) và đóng tài nguyên trong `finally`.
        """
        reject_plaintext_secrets({k: v for k, v in conn_cfg.items() if k != sp22_conn.RUNTIME_SECRET_KEY})
        db_type = str(conn_cfg.get("db_type") or "").lower()
        adapter = db_adapters.get_adapter(db_type)
        t0 = time.monotonic()

        if db_type == "sqlite":
            try:
                with closing(self._open_sqlite_readonly(conn_cfg["path"], float(conn_cfg.get("query_timeout_s", 5.0)))) as con:
                    row = con.execute("SELECT 1 AS ok").fetchone()
                    tbl_cnt = con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%'").fetchone()[0]
                return {
                    "ok": bool(row and row["ok"] == 1),
                    "db_type": db_type,
                    "verification_status": "VERIFIED_LOCAL",
                    "verification_mode": "LIVE_DB_CONNECTION",
                    "read_only": True,
                    "table_count": int(tbl_cnt),
                    "latency_ms": round((time.monotonic() - t0) * 1000, 2),
                    "message": f"Kết nối SQLite chỉ đọc thành công ({tbl_cnt} bảng/view).",
                }
            except sqlite3.OperationalError as exc:
                msg = "Truy vấn kiểm tra kết nối quá thời gian (timeout)" if "interrupted" in str(exc).lower() else str(exc)
                return {
                    "ok": False,
                    "db_type": db_type,
                    "verification_status": "VERIFIED_LOCAL",
                    "verification_mode": "LIVE_DB_CONNECTION",
                    "error": msg,
                    "latency_ms": round((time.monotonic() - t0) * 1000, 2),
                }
            except Exception as exc:
                return {
                    "ok": False,
                    "db_type": db_type,
                    "verification_status": "VERIFIED_LOCAL",
                    "verification_mode": "LIVE_DB_CONNECTION",
                    "error": str(exc),
                    "latency_ms": round((time.monotonic() - t0) * 1000, 2),
                }

        if db_type == "duckdb" and _is_driver_installed("duckdb"):
            try:
                import duckdb  # type: ignore[import-not-found]
                with closing(duckdb.connect(str(conn_cfg.get("path") or ":memory:"), read_only=bool(conn_cfg.get("path")))) as con:
                    row = con.execute("SELECT 1").fetchone()
                    tbl_cnt = con.execute(
                        "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema NOT IN ('information_schema','pg_catalog')"
                    ).fetchone()[0]
                return {
                    "ok": bool(row and row[0] == 1),
                    "db_type": db_type,
                    "verification_status": "VERIFIED_LOCAL",
                    "verification_mode": "LIVE_DB_CONNECTION",
                    "read_only": True,
                    "driver_installed": True,
                    "table_count": int(tbl_cnt),
                    "latency_ms": round((time.monotonic() - t0) * 1000, 2),
                    "message": f"Kết nối DuckDB chỉ đọc thành công ({tbl_cnt} bảng).",
                }
            except Exception as exc:
                return {
                    "ok": False,
                    "db_type": db_type,
                    "verification_status": "VERIFIED_LOCAL",
                    "verification_mode": "LIVE_DB_CONNECTION",
                    "driver_installed": True,
                    "error": str(exc),
                    "latency_ms": round((time.monotonic() - t0) * 1000, 2),
                }

        installed = _is_driver_installed(db_type)
        sample_sql = adapter.build_table_stats_sql(conn_cfg.get("schema") or "public", "sample_table")
        if not installed:
            return {
                "ok": False,
                "db_type": db_type,
                "verification_status": "UNVERIFIED",
                "verification_mode": "UNVERIFIED_MISSING_DRIVER",
                "mode": "missing_driver",
                "driver_installed": False,
                "required_drivers": list(adapter.driver_modules),
                "dry_run_sql": sample_sql,
                "error": f"UNVERIFIED: Driver {list(adapter.driver_modules)} chưa cài đặt trong môi trường hiện tại.",
                "latency_ms": round((time.monotonic() - t0) * 1000, 2),
            }
        # SP-16/SP-17 (RB-06): mặc định chỉ kiểm tra cấu hình, không tự kết nối máy chủ từ xa.
        if not live_access:
            res = db_adapters.test_connection({**conn_cfg, "database_name": conn_cfg.get("database", "")})
            return {
                "ok": False,
                "db_type": db_type,
                "verification_status": "UNVERIFIED",
                "verification_mode": "DRY_RUN_CONFIG_ONLY",
                "mode": res.get("mode", "invalid"),
                "detail": res,
                "driver_installed": True,
                "error": res.get("error") or "Cấu hình hợp lệ. Chưa kết nối tới máy chủ CSDL (chọn Kiểm tra truy cập thật để xác minh).",
                "latency_ms": round((time.monotonic() - t0) * 1000, 2),
            }
        # SP-17: Người có quyền chủ động yêu cầu Kiểm tra truy cập thật (chỉ đọc + timeout + đóng tài nguyên)
        timeout_s = max(0.5, min(30.0, float(conn_cfg.get("query_timeout_s", 5.0))))
        probe_sql = "SELECT 1 FROM DUAL" if db_type == "oracle" else "SELECT 1"
        try:
            with closing(self._open_remote_readonly_connection(db_type, conn_cfg, timeout_s)) as con:
                is_mock_con = "mock" in type(con).__module__.lower() or "fake" in type(con).__name__.lower()
                cur = con.cursor() if hasattr(con, "cursor") else None
                try:
                    if cur is not None:
                        cur.execute(probe_sql)
                        row = cur.fetchone()
                    else:
                        qr = con.query(probe_sql)
                        row = qr.result_rows[0] if getattr(qr, "result_rows", None) else None
                finally:
                    if cur is not None and hasattr(cur, "close"):
                        cur.close()
            ok = bool(row and row[0] == 1)
            vmode = "MOCK_DRIVER" if is_mock_con else "LIVE_DB_CONNECTION"
            return {
                "ok": ok,
                "db_type": db_type,
                "verification_status": "VERIFIED_REMOTE" if ok else "UNVERIFIED",
                "verification_mode": vmode,
                "mode": "live_access_verified" if ok else "live_access_failed",
                "driver_installed": True,
                "read_only": True,
                "probe_sql": probe_sql,
                "message": f"Truy vấn chỉ đọc thật ({probe_sql}) trên {db_type} thành công." if ok else "Truy vấn kiểm tra không trả giá trị kỳ vọng.",
                "latency_ms": round((time.monotonic() - t0) * 1000, 2),
            }
        except Exception as exc:
            return {
                "ok": False,
                "db_type": db_type,
                "verification_status": "UNVERIFIED",
                "verification_mode": "LIVE_DB_CONNECTION",
                "mode": "live_access_failed",
                "driver_installed": True,
                "read_only": True,
                "error": f"Không truy cập được {db_type}: {sp22_conn.safe_technical_detail(exc, conn_cfg.get(sp22_conn.RUNTIME_SECRET_KEY))}",
                "latency_ms": round((time.monotonic() - t0) * 1000, 2),
            }

    def discover_schemas_and_tables(
        self,
        conn_cfg: dict[str, Any],
        *,
        schema_filter: str = "",
        search: str = "",
        limit: int = 50,
        offset: int = 0,
        live_access: bool = False,
    ) -> dict[str, Any]:
        """Khám phá schema, bảng và cột bằng metadata chỉ đọc có phân trang (tránh quét toàn bảng trên CSDL máy chủ)."""
        db_type = str(conn_cfg.get("db_type") or "").lower()
        adapter = db_adapters.get_adapter(db_type)
        lim = max(1, min(200, int(limit or 50)))
        off = max(0, int(offset or 0))
        q_search = str(search or "").strip().lower()
        sch_filter = str(schema_filter or "").strip()

        if db_type == "sqlite":
            try:
                with closing(self._open_sqlite_readonly(conn_cfg["path"], float(conn_cfg.get("query_timeout_s", 5.0)))) as con:
                    rows = con.execute(
                        "SELECT name, type FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name"
                    ).fetchall()
                    matched = []
                    for r in rows:
                        tname = str(r["name"])
                        if not IDENT_RE.match(tname):
                            continue
                        if q_search and q_search not in tname.lower():
                            continue
                        if sch_filter and sch_filter != "main":
                            continue
                        matched.append((tname, r["type"]))
                    total = len(matched)
                    page_rows = matched[off : off + lim]
                    tables = []
                    for tname, rtype in page_rows:
                        qt = adapter.qid(tname)
                        cols = [
                            {"name": str(c["name"]), "type": str(c["type"] or "TEXT"), "nullable": not bool(c["notnull"])}
                            for c in con.execute(f"PRAGMA table_info({qt})").fetchall()
                        ]
                        cnt = int(con.execute(f"SELECT COUNT(*) FROM {qt}").fetchone()[0])
                        tables.append({"schema": "main", "table": tname, "type": rtype, "row_count": cnt, "columns": cols})
                return {
                    "ok": True,
                    "db_type": db_type,
                    "verification_status": "VERIFIED_LOCAL",
                    "verification_mode": "LIVE_DB_CONNECTION",
                    "schemas": ["main"],
                    "tables": tables,
                    "total": total,
                    "limit": lim,
                    "offset": off,
                    "has_more": (off + lim) < total,
                }
            except Exception as exc:
                return {"ok": False, "db_type": db_type, "verification_status": "VERIFIED_LOCAL", "verification_mode": "LIVE_DB_CONNECTION", "error": str(exc), "schemas": [], "tables": [], "total": 0, "limit": lim, "offset": off, "has_more": False}

        if db_type == "duckdb" and _is_driver_installed("duckdb"):
            try:
                import duckdb  # type: ignore[import-not-found]
                with closing(duckdb.connect(str(conn_cfg.get("path") or ":memory:"), read_only=bool(conn_cfg.get("path")))) as con:
                    rows = con.execute(
                        "SELECT table_schema, table_name, table_type FROM information_schema.tables "
                        "WHERE table_schema NOT IN ('information_schema','pg_catalog') ORDER BY table_schema, table_name"
                    ).fetchall()
                    schemas_set: set[str] = set()
                    matched = []
                    for sch, tname, ttype in rows:
                        if not IDENT_RE.match(str(tname)):
                            continue
                        schemas_set.add(str(sch))
                        if sch_filter and str(sch) != sch_filter:
                            continue
                        if q_search and q_search not in str(tname).lower() and q_search not in str(sch).lower():
                            continue
                        matched.append((str(sch), str(tname), str(ttype)))
                    total = len(matched)
                    tables = []
                    for sch, tname, ttype in matched[off : off + lim]:
                        cols_r = con.execute(
                            "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                            "WHERE table_schema = ? AND table_name = ? ORDER BY ordinal_position",
                            (sch, tname),
                        ).fetchall()
                        cols = [{"name": str(c[0]), "type": str(c[1]), "nullable": str(c[2]).upper() != "NO"} for c in cols_r]
                        qt = adapter.qid(tname)
                        qs = adapter.qid(sch)
                        cnt = int(con.execute(f"SELECT COUNT(*) FROM {qs}.{qt}").fetchone()[0])
                        tables.append({"schema": sch, "table": tname, "type": ttype, "row_count": cnt, "columns": cols})
                return {
                    "ok": True,
                    "db_type": db_type,
                    "verification_status": "VERIFIED_LOCAL",
                    "schemas": sorted(schemas_set) or ["main"],
                    "tables": tables,
                    "total": total,
                    "limit": lim,
                    "offset": off,
                    "has_more": (off + lim) < total,
                }
            except Exception as exc:
                return {"ok": False, "db_type": db_type, "verification_status": "VERIFIED_LOCAL", "error": str(exc), "schemas": [], "tables": [], "total": 0, "limit": lim, "offset": off, "has_more": False}

        remote_meta_specs = {
            "postgresql": (
                "SELECT table_schema, table_name, table_type FROM information_schema.tables "
                "WHERE table_schema NOT IN ('information_schema','pg_catalog') ORDER BY table_schema, table_name",
                "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position",
                "public",
            ),
            "mysql_singlestore": (
                "SELECT table_schema, table_name, table_type FROM information_schema.tables "
                "WHERE table_schema NOT IN ('information_schema','mysql','performance_schema','sys') ORDER BY table_schema, table_name",
                "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position",
                "default",
            ),
            "sqlserver": (
                "SELECT TABLE_SCHEMA, TABLE_NAME, TABLE_TYPE FROM INFORMATION_SCHEMA.TABLES "
                "WHERE TABLE_SCHEMA NOT IN ('INFORMATION_SCHEMA','sys') ORDER BY TABLE_SCHEMA, TABLE_NAME",
                "SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE FROM INFORMATION_SCHEMA.COLUMNS "
                "WHERE TABLE_SCHEMA = ? AND TABLE_NAME = ? ORDER BY ORDINAL_POSITION",
                "dbo",
            ),
            "oracle": (
                "SELECT OWNER, TABLE_NAME, 'BASE TABLE' FROM ALL_TABLES "
                "WHERE OWNER NOT IN ('SYS','SYSTEM','OUTLN','DBSNMP','XDB') ORDER BY OWNER, TABLE_NAME",
                "SELECT COLUMN_NAME, DATA_TYPE, NULLABLE FROM ALL_TAB_COLUMNS "
                "WHERE OWNER = :1 AND TABLE_NAME = :2 ORDER BY COLUMN_ID",
                "HR",
            ),
            "clickhouse": (
                "SELECT database, name, engine FROM system.tables "
                "WHERE database NOT IN ('system','information_schema','INFORMATION_SCHEMA') ORDER BY database, name",
                "SELECT name, type, position FROM system.columns "
                "WHERE database = %(sch)s AND table = %(tbl)s ORDER BY position",
                "default",
            ),
        }
        if db_type in remote_meta_specs:
            installed = _is_driver_installed(db_type)
            if not installed:
                return {
                    "ok": False,
                    "db_type": db_type,
                    "verification_status": "UNVERIFIED",
                    "verification_mode": "UNVERIFIED_MISSING_DRIVER",
                    "schemas": [conn_cfg.get("schema") or remote_meta_specs[db_type][2]],
                    "tables": [],
                    "total": 0,
                    "limit": lim,
                    "offset": off,
                    "has_more": False,
                    "dry_run_schema_sql": adapter.build_schema_sql(conn_cfg.get("schema") or remote_meta_specs[db_type][2], "<table_name>"),
                    "error": f"UNVERIFIED: Driver {list(adapter.driver_modules)} chưa cài đặt cục bộ; hiển thị SQL khám phá dry-run.",
                }
            if not live_access:
                return {
                    "ok": False,
                    "db_type": db_type,
                    "verification_status": "UNVERIFIED",
                    "verification_mode": "DRY_RUN_CONFIG_ONLY",
                    "schemas": [conn_cfg.get("schema") or remote_meta_specs[db_type][2]],
                    "tables": [],
                    "total": 0,
                    "limit": lim,
                    "offset": off,
                    "has_more": False,
                    "dry_run_schema_sql": adapter.build_schema_sql(conn_cfg.get("schema") or remote_meta_specs[db_type][2], "<table_name>"),
                    "error": f"Cấu hình '{db_type}' hợp lệ. Chọn truy cập thật để khám phá metadata chỉ đọc.",
                }
            tbl_sql, col_sql, default_sch = remote_meta_specs[db_type]
            timeout_s = max(0.5, min(30.0, float(conn_cfg.get("query_timeout_s", 5.0))))
            try:
                with closing(self._open_remote_readonly_connection(db_type, conn_cfg, timeout_s)) as con:
                    is_mock_con = "mock" in type(con).__module__.lower() or "fake" in type(con).__name__.lower()
                    if hasattr(con, "cursor"):
                        with closing(con.cursor()) as cur:
                            cur.execute(tbl_sql)
                            rows = cur.fetchall()
                            schemas_set: set[str] = set()
                            matched = []
                            for sch, tname, ttype in rows:
                                s_str, t_str = str(sch), str(tname)
                                if not IDENT_RE.match(t_str):
                                    continue
                                schemas_set.add(s_str)
                                if sch_filter and s_str != sch_filter:
                                    continue
                                if q_search and q_search not in t_str.lower() and q_search not in s_str.lower():
                                    continue
                                matched.append((s_str, t_str, str(ttype)))
                            total = len(matched)
                            tables = []
                            for sch, tname, ttype in matched[off : off + lim]:
                                cur.execute(col_sql, (sch, tname))
                                cols = [
                                    {
                                        "name": str(c[0]),
                                        "type": str(c[1]),
                                        "nullable": (str(c[2]).upper() not in ("NO", "N")),
                                    }
                                    for c in cur.fetchall()
                                ]
                                tables.append({"schema": sch, "table": tname, "type": ttype, "row_count": None, "columns": cols})
                    else:
                        # ClickHouse client API (.query)
                        qr = con.query(tbl_sql)
                        rows = getattr(qr, "result_rows", None) or []
                        schemas_set = set()
                        matched = []
                        for sch, tname, ttype in rows:
                            s_str, t_str = str(sch), str(tname)
                            if not IDENT_RE.match(t_str):
                                continue
                            schemas_set.add(s_str)
                            if sch_filter and s_str != sch_filter:
                                continue
                            if q_search and q_search not in t_str.lower() and q_search not in s_str.lower():
                                continue
                            matched.append((s_str, t_str, str(ttype)))
                        total = len(matched)
                        tables = []
                        for sch, tname, ttype in matched[off : off + lim]:
                            cqr = con.query(col_sql, parameters={"sch": sch, "tbl": tname})
                            cols = [
                                {"name": str(c[0]), "type": str(c[1]), "nullable": "Nullable(" in str(c[1])}
                                for c in (getattr(cqr, "result_rows", None) or [])
                            ]
                            tables.append({"schema": sch, "table": tname, "type": ttype, "row_count": None, "columns": cols})
                vmode = "MOCK_DRIVER" if is_mock_con else "LIVE_DB_CONNECTION"
                return {
                    "ok": True,
                    "db_type": db_type,
                    "verification_status": ("UNVERIFIED" if is_mock_con else "VERIFIED_REMOTE"),
                    "verification_mode": vmode,
                    "schemas": sorted(schemas_set) or [conn_cfg.get("schema") or default_sch],
                    "tables": tables,
                    "total": total,
                    "limit": lim,
                    "offset": off,
                    "has_more": (off + lim) < total,
                    "note": "Khám phá metadata chỉ đọc có phân trang (không quét toàn bảng COUNT(*)).",
                }
            except Exception as exc:
                return {
                    "ok": False,
                    "db_type": db_type,
                    "verification_status": "UNVERIFIED",
                    "verification_mode": "LIVE_DB_CONNECTION",
                    "schemas": [conn_cfg.get("schema") or default_sch],
                    "tables": [],
                    "total": 0,
                    "limit": lim,
                    "offset": off,
                    "has_more": False,
                    "error": f"Không khám phá được {db_type}: {sp22_conn.safe_technical_detail(exc, conn_cfg.get(sp22_conn.RUNTIME_SECRET_KEY))}",
                }

        return {
            "ok": False,
            "db_type": db_type,
            "verification_status": "UNVERIFIED",
            "verification_mode": "UNVERIFIED_MISSING_DRIVER",
            "schemas": [conn_cfg.get("schema") or "public"],
            "tables": [],
            "total": 0,
            "limit": lim,
            "offset": off,
            "has_more": False,
            "dry_run_schema_sql": adapter.build_schema_sql(conn_cfg.get("schema") or "public", "<table_name>"),
            "error": f"UNVERIFIED: Dialect '{db_type}' chưa có kết nối thực cục bộ; hiển thị SQL khám phá dry-run.",
        }

    def generate_readonly_inspection_sql(self, *, db_type: str, schema: str, table: str, column: str = "", observed_for: str = "", metric: str = "null_rate", partition_col: str = "observed_for") -> str:
        """Agent 5: Sinh câu lệnh SQL kiểm tra CHỈ ĐỌC chuẩn theo dialect (dùng adapter.qid + R-05)."""
        dtype = db_type if db_type in db_adapters.ADAPTERS else "sqlite"
        adapter = db_adapters.get_adapter(dtype)
        qt = validate_sql_ident(table, adapter, "table")
        full_tbl = f"{validate_sql_ident(schema, adapter, 'schema')}.{qt}" if (schema and dtype != "sqlite" and IDENT_RE.match(schema)) else qt
        qp = validate_sql_ident(partition_col, adapter, "partition_col")
        limit_clause = "FETCH FIRST 50 ROWS ONLY" if dtype == "oracle" else ("TOP 50 " if dtype == "sqlserver" else "LIMIT 50")
        p_val = str(observed_for or "2026-12-20").replace("'", "''")

        if metric == "null_rate" and column and IDENT_RE.match(column):
            qc = validate_sql_ident(column, adapter, "column")
            return (
                f"-- READ-ONLY INSPECTION ({adapter.label})\n"
                f"SELECT {qp}, COUNT(*) AS total_rows, "
                f"SUM(CASE WHEN {qc} IS NULL OR {qc} = '' THEN 1 ELSE 0 END) AS null_rows "
                f"FROM {full_tbl} WHERE {qp} = '{p_val}' GROUP BY {qp};"
            )
        if metric in ("duplicate_count", "dup_rate") and column and IDENT_RE.match(column):
            qc = validate_sql_ident(column, adapter, "column")
            if dtype == "sqlserver":
                return f"-- READ-ONLY INSPECTION ({adapter.label})\nSELECT {limit_clause}{qc}, COUNT(*) AS dup_cnt FROM {full_tbl} WHERE {qp} = '{p_val}' GROUP BY {qc} HAVING COUNT(*) > 1;"
            return f"-- READ-ONLY INSPECTION ({adapter.label})\nSELECT {qc}, COUNT(*) AS dup_cnt FROM {full_tbl} WHERE {qp} = '{p_val}' GROUP BY {qc} HAVING COUNT(*) > 1 {limit_clause};"
        return (
            f"-- READ-ONLY INSPECTION ({adapter.label})\n"
            f"SELECT {qp}, COUNT(*) AS row_count FROM {full_tbl} WHERE {qp} = '{p_val}' GROUP BY {qp};"
        )

    @staticmethod
    def _open_remote_readonly_connection(db_type: str, conn_cfg: dict[str, Any], timeout_s: float) -> Any:
        """SP-12 Agent 6: Mở kết nối CHỈ ĐỌC DB-API 2.0 cho dialect ngoài SQLite khi driver khả dụng.
        KHÔNG lưu password dạng rõ: dùng mật khẩu giải mã tại runtime (DEC-63), không có thì đọc biến môi trường `password_env`.
        """
        dtype = sp12_col.normalize_dialect(db_type)
        pwd_env = str(conn_cfg.get("password_env") or "").strip()
        secret = conn_cfg.get(sp22_conn.RUNTIME_SECRET_KEY)
        password = secret.reveal() if secret is not None else (os.environ.get(pwd_env, "") if pwd_env else "")
        host = str(conn_cfg.get("host") or "127.0.0.1")
        port = int(conn_cfg.get("port") or 0)
        database = str(conn_cfg.get("database") or "")
        username = str(conn_cfg.get("username") or "")
        timeout_int = max(1, int(timeout_s))
        tls = sp22_conn.tls_options(dtype, str(conn_cfg.get("tls") or ""))
        if dtype != "duckdb":
            sp22_conn.refuse_reserved_host(host, port)

        if dtype == "duckdb":
            import duckdb  # type: ignore[import-not-found]
            return duckdb.connect(str(conn_cfg.get("path") or ":memory:"), read_only=bool(conn_cfg.get("path")))

        if dtype == "postgresql":
            dsn = str(conn_cfg.get("dsn") or "").strip()
            if not dsn and conn_cfg.get("dsn_env"):
                dsn = os.environ.get(str(conn_cfg["dsn_env"]), "")
            # Truyền từng tham số riêng: ghép chuỗi DSN thì mật khẩu có dấu cách/nháy bị hiểu thành tùy chọn kết nối
            target = {} if dsn else {"host": host, "port": port or 5432, "dbname": database, "user": username, "password": password, **tls}
            try:
                import psycopg  # type: ignore[import-not-found]
                if dsn:
                    from psycopg.conninfo import conninfo_to_dict
                    sp22_conn.refuse_reserved_dsn(conninfo_to_dict(dsn))
                con = psycopg.connect(dsn, connect_timeout=timeout_int, autocommit=True, **target)
            except ImportError:
                import psycopg2  # type: ignore[import-not-found]
                if dsn:
                    from psycopg2.extensions import parse_dsn
                    sp22_conn.refuse_reserved_dsn(parse_dsn(dsn))
                con = psycopg2.connect(dsn or None, connect_timeout=timeout_int, **target)
                con.autocommit = True
            with closing(con.cursor()) as cur:
                cur.execute("SET default_transaction_read_only = on")
                cur.execute(f"SET statement_timeout = {max(500, int(timeout_s * 1000))}")
            return con

        if dtype == "mysql_singlestore":
            import pymysql  # type: ignore[import-not-found]
            con = pymysql.connect(
                host=host, port=port or 3306, user=username, password=password, database=database,
                connect_timeout=timeout_int, read_timeout=timeout_int, write_timeout=timeout_int, autocommit=True, **tls,
            )
            if tls and not isinstance(con._sock, ssl.SSLSocket):  # PyMySQL 1.x lặng lẽ bỏ mã hóa khi máy chủ không hỗ trợ
                con.close()
                raise ValueError("Máy chủ không hỗ trợ mã hóa")
            with closing(con.cursor()) as cur:
                cur.execute("SET SESSION TRANSACTION READ ONLY")
            return con

        if dtype == "sqlserver":
            import pyodbc  # type: ignore[import-not-found]
            quote = lambda v: "{" + str(v).replace("}", "}}") + "}"  # chặn ';' trong giá trị chèn thêm tùy chọn ODBC
            cs = f"DRIVER={{ODBC Driver 18 for SQL Server}};SERVER={host},{port or 1433};DATABASE={quote(database)};UID={quote(username)};PWD={quote(password)};ApplicationIntent=ReadOnly;Encrypt=yes;TrustServerCertificate={'no' if conn_cfg.get('tls') == 'verify' else 'yes'}"
            con = pyodbc.connect(cs, timeout=timeout_int, readonly=True)
            con.timeout = timeout_int
            return con

        if dtype == "oracle":
            import oracledb  # type: ignore[import-not-found]
            con = oracledb.connect(user=username, password=password, dsn=f"{host}:{port or 1521}/{database}")
            con.call_timeout = max(500, int(timeout_s * 1000))
            with closing(con.cursor()) as cur:
                cur.execute("SET TRANSACTION READ ONLY")
            return con

        if dtype == "clickhouse":
            import clickhouse_connect  # type: ignore[import-not-found]
            return clickhouse_connect.get_client(
                host=host, port=port or 8123, username=username, password=password, database=database,
                connect_timeout=timeout_int, send_receive_timeout=timeout_int, settings={"readonly": 1}, **tls,
            )

        raise ValueError(f"Dialect không được hỗ trợ: {db_type}")

    def collect_metric_readonly(
        self,
        conn_id: str,
        conn_cfg: dict[str, Any],
        *,
        table: str,
        column: str = "",
        metric: str = "null_rate",
        observed_for: str = "2026-12-20",
        partition_col: str = "observed_for",
        timeout_override_s: float | None = None,
        dq_code: str = "",
        rule_spec: dict[str, Any] | None = None,
        now_dt: datetime | None = None,
        lineage_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """SP-12 Agents 3-6: Thực thi truy vấn tổng hợp push-down CHỈ ĐỌC cho cả 16 nhóm DQ & 7 dialect
        (có giới hạn concurrency, timeout, parameter binding và cleanup tài nguyên)."""
        db_type = sp12_col.normalize_dialect(str(conn_cfg.get("db_type") or "sqlite"))
        adapter = db_adapters.get_adapter(db_type)
        validate_sql_ident(table, adapter, "table")
        validate_sql_ident(partition_col, adapter, "partition_col")
        eff_dq = sp12_col.resolve_dq_code({"dq_code": dq_code, "metric": metric, "config": {"metric": metric, "dq_code": dq_code}}, explicit_dq_code=dq_code)
        timeout_s = float(timeout_override_s if timeout_override_s is not None else conn_cfg.get("query_timeout_s", 5.0))
        row_limit = int(conn_cfg.get("row_limit", 10000))
        sem = self._get_semaphore(conn_id, int(conn_cfg.get("max_concurrency", 2)))
        schema = str(conn_cfg.get("schema") or "")
        t0 = time.monotonic()

        # Kiểm tra cấu trúc rule trước khi mở kết nối (cấm SQL tùy ý!)
        validated_spec = sp12_col.validate_structured_rule_spec(eff_dq, rule_spec)
        sql_preview, params_preview = sp12_col.build_pushdown_sql_preview(
            db_type=db_type,
            dq_code=eff_dq,
            table=table,
            column=column,
            observed_for=observed_for,
            partition_col=partition_col,
            schema=schema,
            rule_spec=validated_spec,
        )

        # Với các dialect ngoài SQLite: nếu driver chưa cài đặt thì trả UNVERIFIED trung thực kèm SQL push-down
        if db_type != "sqlite" and not _is_driver_installed(db_type):
            return {
                "ok": False,
                "status": "UNVERIFIED",
                "verification_status": "UNVERIFIED",
                "driver_installed": False,
                "required_drivers": list(adapter.driver_modules),
                "observed_value": None,
                "denominator": 0,
                "source": f"{db_type}:{conn_id}",
                "dialect": db_type,
                "dq_code": eff_dq,
                "query_sql": sql_preview,
                "query_params": list(params_preview),
                "measured_at": _now_iso(),
                "detail": f"UNVERIFIED: Dialect '{db_type}' chưa cài driver {list(adapter.driver_modules)} trong môi trường cục bộ.",
            }

        with sem:
            try:
                if db_type == "sqlite":
                    with closing(self._open_sqlite_readonly(conn_cfg["path"], timeout_s)) as con:
                        res = sp12_col.collect_and_compute_dq_on_connection(
                            con,
                            dialect="sqlite",
                            conn_id=f"{Path(conn_cfg['path']).name}:{table}",
                            dq_code=eff_dq,
                            table=table,
                            column=column,
                            metric=metric,
                            observed_for=observed_for,
                            partition_col=partition_col,
                            schema=schema,
                            rule_spec=validated_spec,
                            row_limit=row_limit,
                            now_dt=now_dt,
                            lineage_context=lineage_context,
                        )
                    res["source"] = f"sqlite_readonly:{Path(conn_cfg['path']).name}:{table}"
                    res["verification_status"] = "VERIFIED_LOCAL"
                    res["dq_code"] = eff_dq
                    res["latency_ms"] = round((time.monotonic() - t0) * 1000, 2)
                    if res.get("status") == "OK":
                        res["status"] = "COLLECTED"
                    return res

                with closing(self._open_remote_readonly_connection(db_type, conn_cfg, timeout_s)) as con:
                    res = sp12_col.collect_and_compute_dq_on_connection(
                        con,
                        dialect=db_type,
                        conn_id=f"{conn_id}:{table}",
                        dq_code=eff_dq,
                        table=table,
                        column=column,
                        metric=metric,
                        observed_for=observed_for,
                        partition_col=partition_col,
                        schema=schema,
                        rule_spec=validated_spec,
                        row_limit=row_limit,
                        now_dt=now_dt,
                        lineage_context=lineage_context,
                    )
                res["verification_status"] = "VERIFIED_LOCAL" if db_type == "duckdb" else "VERIFIED_LIVE"
                res["dq_code"] = eff_dq
                res["latency_ms"] = round((time.monotonic() - t0) * 1000, 2)
                if res.get("status") == "OK":
                    res["status"] = "COLLECTED"
                return res
            except col_mod.SourceUnavailableError as exc:
                return {
                    "ok": False,
                    "status": "UNAVAILABLE",
                    "observed_value": None,
                    "denominator": 0,
                    "measured_at": _now_iso(),
                    "source": f"{db_type}_readonly:{conn_id}:{table}",
                    "dialect": db_type,
                    "dq_code": eff_dq,
                    "detail": str(exc),
                }
            except sqlite3.OperationalError as exc:
                is_to = "interrupted" in str(exc).lower()
                return {
                    "ok": False,
                    "status": "TIMEOUT" if is_to else "UNAVAILABLE",
                    "observed_value": None,
                    "denominator": 0,
                    "measured_at": _now_iso(),
                    "source": f"sqlite_readonly:{conn_id}:{table}",
                    "dialect": "sqlite",
                    "dq_code": eff_dq,
                    "detail": "Truy vấn vượt quá giới hạn timeout" if is_to else str(exc),
                }
            except Exception as exc:
                is_to = "timeout" in str(exc).lower() or "canceling statement" in str(exc).lower()
                return {
                    "ok": False,
                    "status": "TIMEOUT" if is_to else "UNAVAILABLE",
                    "observed_value": None,
                    "denominator": 0,
                    "measured_at": _now_iso(),
                    "source": f"{db_type}_readonly:{conn_id}:{table}",
                    "dialect": db_type,
                    "dq_code": eff_dq,
                    "detail": str(exc),
                }


class SP07ConfigCenterStore:
    """Agent 6: Kho cấu hình 12 phân hệ bền vững (SQLite local/demo hoặc PostgreSQL OperationalStore — F-81) có lịch sử phiên bản & Rollback."""

    def __init__(self, con: Any, lock: threading.RLock, *, om_base_url: str = "", om_version: str = "1.5.0", gateway_url: str = "", default_source_db_path: str = "", store: Any = None) -> None:
        self.con = con
        self.store = store
        self._lock = lock
        self.connector = MultiDBConnector()
        self.vault: Any = None  # CredentialVault dùng chung với khóa AI cá nhân; service gán sau khi khởi tạo
        with self._lock:
            if self.store is not None:
                self.store.execute_ddl(SP07_SCHEMA_SQL)
            elif hasattr(self.con, "execute_ddl"):
                self.con.execute_ddl(SP07_SCHEMA_SQL)
            else:
                self.con.executescript(SP07_SCHEMA_SQL)
            self._ensure_defaults(om_base_url=om_base_url, om_version=om_version, gateway_url=gateway_url, default_source_db_path=default_source_db_path)
            self.con.commit()

    def _ensure_defaults(self, *, om_base_url: str, om_version: str, gateway_url: str, default_source_db_path: str) -> None:
        defaults = default_config_sections(om_base_url=om_base_url, om_version=om_version, gateway_url=gateway_url)
        now = _now_iso()
        for sec, val in defaults.items():
            exists = self.con.execute("SELECT 1 FROM sp07_config_section WHERE section=?", (sec,)).fetchone()
            if not exists:
                self.con.execute(
                    "INSERT INTO sp07_config_section(section, value_json, version, updated_by, updated_at) VALUES(?,?,?,?,?)",
                    (sec, json.dumps(val, ensure_ascii=False), 1, "system_init", now),
                )
        if default_source_db_path:
            c_exists = self.con.execute("SELECT 1 FROM sp07_db_connection WHERE conn_id=?", ("CONN-SQLITE-SYNTH",)).fetchone()
            if not c_exists:
                cfg = {
                    "db_type": "sqlite",
                    "name": "CSDL SQLite Thử Nghiệm Cục Bộ (Chỉ Đọc)",
                    "host": "",
                    "port": 0,
                    "database": Path(default_source_db_path).name,
                    "schema": "main",
                    "path": str(default_source_db_path),
                    "username": "",
                    "password_env": "",
                    "max_concurrency": 2,
                    "query_timeout_s": 5.0,
                    "row_limit": 10000,
                    "read_only": True,
                }
                self.con.execute(
                    "INSERT INTO sp07_db_connection VALUES(?,?,?,?,?,?,?,?,?,?)",
                    ("CONN-SQLITE-SYNTH", cfg["name"], "sqlite", json.dumps(cfg, ensure_ascii=False),
                     "ACTIVE", "VERIFIED_LOCAL", now, None, "system_init", now),
                )

    def get_section(self, section: str) -> dict[str, Any]:
        with self._lock:
            row = self.con.execute("SELECT * FROM sp07_config_section WHERE section=?", (section,)).fetchone()
            if not row:
                raise KeyError(f"Không tìm thấy phân hệ cấu hình '{section}'")
            return {
                "section": row["section"],
                "value": json.loads(row["value_json"]),
                "version": int(row["version"]),
                "updated_by": row["updated_by"],
                "updated_at": row["updated_at"],
            }

    def list_all_sections(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            rows = self.con.execute("SELECT * FROM sp07_config_section ORDER BY section").fetchall()
            return {
                r["section"]: {
                    "value": json.loads(r["value_json"]),
                    "version": int(r["version"]),
                    "updated_by": r["updated_by"],
                    "updated_at": r["updated_at"],
                }
                for r in rows
            }

    def update_section(self, section: str, payload: dict[str, Any], *, actor_id: str, reason: str) -> dict[str, Any]:
        clean = validate_config_section(section, payload)
        if not str(reason or "").strip():
            raise ValueError("Bắt buộc nhập lý do thay đổi cấu hình để lưu lịch sử kiểm toán")
        with self._lock:
            cur = self.con.execute("SELECT * FROM sp07_config_section WHERE section=?", (section,)).fetchone()
            if not cur:
                raise KeyError(f"Phân hệ cấu hình '{section}' không tồn tại")
            before_json = cur["value_json"]
            new_ver = int(cur["version"]) + 1
            after_json = json.dumps(clean, ensure_ascii=False)
            now = _now_iso()
            self.con.execute(
                "UPDATE sp07_config_section SET value_json=?, version=?, updated_by=?, updated_at=? WHERE section=?",
                (after_json, new_ver, actor_id, now, section),
            )
            self.con.execute(
                "INSERT INTO sp07_config_history(section, version, actor_id, reason, before_json, after_json, recorded_at) VALUES(?,?,?,?,?,?,?)",
                (section, new_ver, actor_id, reason.strip(), before_json, after_json, now),
            )
            self.con.commit()
            return {"section": section, "version": new_ver, "value": clean, "updated_by": actor_id, "updated_at": now}

    def list_history(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.con.execute("SELECT * FROM sp07_config_history ORDER BY history_id DESC LIMIT ?", (int(limit),)).fetchall()
            return [
                {
                    "history_id": int(r["history_id"]),
                    "section": r["section"],
                    "version": int(r["version"]),
                    "actor_id": r["actor_id"],
                    "reason": r["reason"],
                    "before": json.loads(r["before_json"]),
                    "after": json.loads(r["after_json"]),
                    "recorded_at": r["recorded_at"],
                }
                for r in rows
            ]

    def rollback_history(self, history_id: int, *, actor_id: str, reason: str = "") -> dict[str, Any]:
        with self._lock:
            row = self.con.execute("SELECT * FROM sp07_config_history WHERE history_id=?", (int(history_id),)).fetchone()
            if not row:
                raise KeyError(f"Không tìm thấy bản ghi lịch sử cấu hình #{history_id}")
            target_before = json.loads(row["before_json"])
            rb_reason = reason.strip() or f"Rollback phân hệ {row['section']} về trạng thái trước phiên bản v{row['version']}"
            return self.update_section(row["section"], target_before, actor_id=actor_id, reason=rb_reason)

    # --- Database Connections (7 dialects) ---
    def list_connections(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.con.execute("SELECT * FROM sp07_db_connection ORDER BY conn_id").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["config"] = json.loads(d.pop("config_json"))
                out.append(d)
            return out

    def get_connection(self, conn_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self.con.execute("SELECT * FROM sp07_db_connection WHERE conn_id=?", (conn_id,)).fetchone()
            if not r:
                return None
            d = dict(r)
            d["config"] = json.loads(d.pop("config_json"))
            return d

    # ---- DEC-63: mật khẩu CSDL do người dùng nhập, mã hóa AES-256-GCM, gắn với conn_id (REQ-07..REQ-13) ----
    def _encrypt_password(self, conn_id: str, password: str) -> dict[str, Any]:
        if self.vault is None:
            raise ValueError("Chưa có kho mã hóa để lưu mật khẩu")
        try:
            return self.vault.encrypt_secret(owner_user_id="db_connection", credential_ref_id=conn_id, secret_value=password)
        except llm_mod.VaultCryptoError as exc:
            raise sp22_conn.FieldError(
                "password",
                "Máy chủ chưa có khóa chủ để mã hóa mật khẩu nên không lưu. Quản trị hệ thống cần đặt EW_AI_VAULT_MASTER_KEY "
                "hoặc EW_AI_VAULT_KEY_FILE cho cả tiến trình web và scheduler.",
            ) from exc

    def secret_info(self) -> dict[str, dict[str, Any]]:
        """Chỉ trả thời điểm và người cập nhật; không bao giờ trả giá trị, kể cả một phần (REQ-08)."""
        with self._lock:
            return {r["conn_id"]: {"password_updated_at": r["updated_at"], "password_updated_by": r["updated_by"]}
                    for r in self.con.execute("SELECT conn_id, updated_at, updated_by FROM sp22_db_connection_secret").fetchall()}

    def runtime_config(self, conn: dict[str, Any], *, allow_disabled: bool = False) -> dict[str, Any]:
        """Cấu hình để mở kết nối: kèm mật khẩu giải mã trong RuntimeSecret nếu có. KHÔNG trả ra API."""
        if conn.get("status") == "DISABLED" and not allow_disabled:  # chỉ quản trị viên kiểm tra lại mới được mở kết nối đã tắt
            raise ValueError(f"Kết nối '{conn['conn_id']}' đang tắt nên không đọc được dữ liệu.")
        cfg = dict(conn["config"])
        if not cfg.get("secret_version"):
            return cfg
        with self._lock:
            row = self.con.execute("SELECT * FROM sp22_db_connection_secret WHERE conn_id=?", (conn["conn_id"],)).fetchone()
        if not row or row["secret_version"] != cfg["secret_version"] or self.vault is None:
            raise ValueError(f"Không tìm thấy mật khẩu đã lưu của kết nối '{conn['conn_id']}'. Hãy nhập lại mật khẩu.")
        rec = {**dict(row), "owner_user_id": "db_connection", "credential_ref_id": conn["conn_id"]}
        try:
            cfg[sp22_conn.RUNTIME_SECRET_KEY] = sp22_conn.RuntimeSecret(self.vault.decrypt_secret(rec, expected_owner_user_id="db_connection"))
        except llm_mod.VaultCryptoError as exc:
            raise ValueError("Không giải mã được mật khẩu kết nối: khóa chủ của tiến trình này thiếu hoặc khác khóa lúc lưu.") from exc
        return cfg

    def monitor_runtime_config(self, conn: dict[str, Any], schema_name: str = "") -> dict[str, Any]:
        """Như runtime_config, nhưng dùng schema của giám sát khi bảng nằm ngoài schema mặc định của kết nối."""
        cfg = self.runtime_config(conn)
        if schema_name:
            cfg["schema"] = schema_name
        return cfg

    def prepare_connection(self, body: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None, str]:
        """Kiểm tra biểu mẫu. Trả (cấu hình đã chuẩn hóa, bản ghi hiện có, mật khẩu mới nhập hoặc '')."""
        body = dict(body or {})
        password = body.pop("password", None)
        password = "" if password is None else str(password)
        cid = str(body.get("conn_id") or "").strip()
        existing = self.get_connection(cid) if cid else None
        cfg = self.connector.validate_connection_payload(body)
        if cfg["db_type"] not in sp22_conn.FILE_DB_TYPES and existing:
            old = existing["config"]
            moved = [f for f in sp22_conn.ENDPOINT_FIELDS if str(old.get(f) or "") != str(cfg.get(f) or "")]
            if old.get("secret_version") and not password and not cfg["password_env"]:
                if moved:
                    raise sp22_conn.FieldError("password", "Bạn đã đổi máy chủ, cổng, database hoặc tài khoản. Hãy nhập lại mật khẩu.")
                cfg["secret_version"] = old["secret_version"]
        return cfg, existing, password

    def upsert_connection(self, body: dict[str, Any], *, actor_id: str) -> dict[str, Any]:
        with self._lock:  # đọc bản cũ và ghi trong cùng một khóa, nếu không lần lưu song song làm lệch phiên bản mật khẩu
            return self._upsert_connection(body, actor_id=actor_id)

    def _upsert_connection(self, body: dict[str, Any], *, actor_id: str) -> dict[str, Any]:
        cfg, prev, password = self.prepare_connection(body)
        cid = str(body.get("conn_id") or f"CONN-{cfg['db_type'].upper()}-{uuid.uuid4().hex[:5].upper()}").strip()
        if not re.match(r"^[A-Za-z0-9_-]{3,64}$", cid):
            raise ValueError("conn_id chỉ được gồm chữ, số, '-' và '_' (3..64 ký tự)")
        now = _now_iso()
        enc = None
        if password:
            enc = self._encrypt_password(cid, password)
            cfg["secret_version"] = uuid.uuid4().hex  # đổi mật khẩu -> đổi fingerprint -> kết quả kiểm tra cũ hết hiệu lực (REQ-12)
            cfg["password_env"] = ""
        installed = _is_driver_installed(cfg["db_type"])
        ver_status = "VERIFIED_LOCAL" if (cfg["db_type"] == "sqlite" and installed) else "UNVERIFIED"
        import sp17_om_source_import as sp17_mod
        new_fp = sp17_mod.compute_connection_fingerprint(cfg)
        status_val, tested_at, last_err = "CONFIGURED", None, None
        if prev:
            if sp17_mod.compute_connection_fingerprint(prev["config"]) == new_fp:
                status_val, ver_status = prev["status"], prev["verification_status"]
                tested_at, last_err = prev["last_tested_at"], prev["last_error"]
            elif prev["status"] == "DISABLED":
                status_val = "DISABLED"
        with self._lock:
            self.con.execute(
                "INSERT INTO sp07_db_connection(conn_id, name, db_type, config_json, status, verification_status, last_tested_at, last_error, created_by, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(conn_id) DO UPDATE SET name=excluded.name, db_type=excluded.db_type, config_json=excluded.config_json, "
                "status=excluded.status, verification_status=excluded.verification_status, last_tested_at=excluded.last_tested_at, "
                "last_error=excluded.last_error, updated_at=excluded.updated_at",
                (cid, cfg["name"], cfg["db_type"], json.dumps(cfg, ensure_ascii=False), status_val, ver_status, tested_at, last_err, actor_id, now),
            )
            if enc:
                self.store_secret(cid, cfg["secret_version"], enc, actor_id, now)
            elif not cfg.get("secret_version"):
                self.con.execute("DELETE FROM sp22_db_connection_secret WHERE conn_id=?", (cid,))
            self.con.commit()
            return self.get_connection(cid)

    def store_secret(self, ref: str, version: str, enc: dict[str, Any], actor_id: str, now: str) -> None:
        """Lưu bản mã mật khẩu CSDL. Người gọi giữ khóa và commit. `ref` là mã kết nối hoặc `REPAIR:<mã job>` (tài khoản ghi của job sửa dữ liệu)."""
        self.con.execute(
            "INSERT INTO sp22_db_connection_secret(conn_id, secret_version, crypto_backend, key_version, nonce_b64, ciphertext_b64, tag_b64, aad_hash, updated_by, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(conn_id) DO UPDATE SET secret_version=excluded.secret_version, "
            "crypto_backend=excluded.crypto_backend, key_version=excluded.key_version, nonce_b64=excluded.nonce_b64, "
            "ciphertext_b64=excluded.ciphertext_b64, tag_b64=excluded.tag_b64, aad_hash=excluded.aad_hash, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
            (ref, version, enc["crypto_backend"], enc["key_version"], enc["nonce_b64"], enc["ciphertext_b64"], enc["tag_b64"], enc["aad_hash"], actor_id, now),
        )

    def set_connection_enabled(self, conn_id: str, enabled: bool) -> dict[str, Any]:
        with self._lock:
            if not self.get_connection(conn_id):
                raise KeyError(f"Không tìm thấy kết nối CSDL '{conn_id}'")
            self.con.execute("UPDATE sp07_db_connection SET status=?, updated_at=? WHERE conn_id=?",
                             ("CONFIGURED" if enabled else "DISABLED", _now_iso(), conn_id))
            self.con.commit()
            return self.get_connection(conn_id)

    def delete_connection(self, conn_id: str) -> None:
        with self._lock:
            self.con.execute("DELETE FROM sp22_db_connection_secret WHERE conn_id=?", (conn_id,))
            self.con.execute("DELETE FROM sp07_db_connection WHERE conn_id=?", (conn_id,))
            self.con.commit()

    def _record_test_result(self, conn_id: str, res: dict[str, Any]) -> None:
        with self._lock:
            self.con.execute(
                "UPDATE sp07_db_connection SET status=CASE WHEN status='DISABLED' THEN status ELSE ? END, verification_status=?, last_tested_at=?, last_error=? WHERE conn_id=?",
                ("CONNECTED" if res["ok"] else "ERROR", res.get("verification_status", "UNVERIFIED"), _now_iso(), res.get("error"), conn_id),
            )
            self.con.commit()

    def probe_saved_connection(self, conn_id: str) -> dict[str, Any]:
        """Kiểm tra theo bước bằng truy cập thật và ghi kết quả."""
        conn = self.get_connection(conn_id)
        if not conn:
            raise KeyError(f"Không tìm thấy kết nối CSDL '{conn_id}'")
        try:
            res = sp22_conn.probe_connection(self.connector, self.runtime_config(conn, allow_disabled=True))
        except ValueError as exc:
            res = {"ok": False, "steps": [], "field": "password", "cause": str(exc), "error": str(exc), "technical_detail": "",
                   "mode": "live_access_failed", "verification_status": "UNVERIFIED", "tables": [], "table_total": 0}
        self._record_test_result(conn_id, res)
        return {"conn_id": conn_id, **res}

    def test_saved_connection(self, conn_id: str, *, live_access: bool = False) -> dict[str, Any]:
        conn = self.get_connection(conn_id)
        if not conn:
            raise KeyError(f"Không tìm thấy kết nối CSDL '{conn_id}'")
        res = self.connector.test_connection(self.runtime_config(conn, allow_disabled=True) if live_access else conn["config"], live_access=bool(live_access))
        if res.get("mode") == "dry_run_ready":
            return {"conn_id": conn_id, **res}
        self._record_test_result(conn_id, res)
        return {"conn_id": conn_id, **res}

    def discover_saved_connection(
        self,
        conn_id: str,
        *,
        schema_filter: str = "",
        search: str = "",
        limit: int = 50,
        offset: int = 0,
        live_access: bool = False,
        allow_disabled: bool = False,
    ) -> dict[str, Any]:
        conn = self.get_connection(conn_id)
        if not conn:
            raise KeyError(f"Không tìm thấy kết nối CSDL '{conn_id}'")
        return {
            "conn_id": conn_id,
            **self.connector.discover_schemas_and_tables(
                self.runtime_config(conn, allow_disabled=allow_disabled) if live_access else conn["config"],
                schema_filter=schema_filter,
                search=search,
                limit=limit,
                offset=offset,
                live_access=bool(live_access),
            ),
        }


class SP07MonitoringScheduler:
    """Agent 1/2/3: Scheduler động theo lịch nghiệp vụ (F-75), retry non-terminal (F-76), distributed lease (F-80) -> dq_ew.Engine -> Incident -> Outbox Worker."""

    def __init__(self, service: Any, *, worker_id: str | None = None) -> None:
        self.service = service
        self.clock = getattr(service, "clock", None) or sp08_core.InjectableClock()
        self.worker_id = worker_id or getattr(service, "worker_id", "sp08-scheduler-worker")
        self._cycle_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._bg_thread: threading.Thread | None = None
        self.logger = ops_worker.configure_json_logging("sp07_scheduler")
        self.lease_mgr = sp08_core.DistributedLeaseManager(self.service.store, self.service._lock, self.clock)
        self.lease_mgr.ensure_schema()
        outbox_transport = (
            self.service.transport
            if isinstance(self.service.transport, sp08_core.ProductionNotificationTransport)
            else sp08_core.ProductionNotificationTransport(dry_run=True)
        )
        if getattr(self.service, "om_alerts", None):
            outbox_transport.om_publish = self.service.om_alerts.publish
        self.outbox_worker = ops_worker.SP06SchedulerOutboxWorker(
            self.service.outbox,
            outbox_transport,
            worker_id=f"{self.worker_id}-outbox",
        )
        self.recover_interrupted_runs()

    def acquire_monitor_lease(self, monitor_id: str, observed_for: str, *, worker_id: str | None = None, lease_ttl_s: int = 120, now_dt: datetime | None = None) -> dict[str, Any]:
        return self.lease_mgr.acquire_monitor_lease(monitor_id, observed_for, worker_id=worker_id or self.worker_id, lease_ttl_s=lease_ttl_s, now_dt=now_dt)

    def renew_monitor_lease(self, lease_key: str, *, worker_id: str | None = None, fencing_token: int, lease_ttl_s: int = 120, now_dt: datetime | None = None) -> bool:
        return self.lease_mgr.renew_lease(lease_key, worker_id=worker_id or self.worker_id, fencing_token=fencing_token, lease_ttl_s=lease_ttl_s, now_dt=now_dt)

    def release_monitor_lease(self, lease_key: str, *, worker_id: str | None = None, fencing_token: int) -> bool:
        return self.lease_mgr.release_lease(lease_key, worker_id=worker_id or self.worker_id, fencing_token=fencing_token)

    def recover_interrupted_runs(self) -> int:
        """Khôi phục trạng thái sau restart (F-84):
        1. Gắn nhãn mọi chu kỳ RUNNING bị ngắt đột ngột -> INTERRUPTED_RECOVERED.
        2. Đánh dấu mọi ALERT_WARN/ALERT_FAIL không có incident_id -> NEEDS_RECONCILE_NO_INCIDENT (không cho SKIPPED_IDEMPOTENT!).
        3. Đối soát tự động mọi incident đang ở notification_status='PENDING_OUTBOX' để bù bản ghi Outbox idempotent.
        """
        with self.service._lock:
            now_iso = self.clock.now_iso()
            cur = self.service.con.execute(
                "UPDATE sp07_scheduler_run SET status='INTERRUPTED_RECOVERED', finished_at=? WHERE status='RUNNING'",
                (now_iso,),
            )
            recovered = int(cur.rowcount or 0)
            self.service.con.execute(
                "UPDATE sp07_scheduler_run SET status='NEEDS_RECONCILE_NO_INCIDENT' "
                "WHERE status IN ('ALERT_WARN','ALERT_FAIL') AND (incident_id IS NULL OR incident_id = '')"
            )
            self.service.con.commit()
        self.reconcile_pending_outbox()
        return recovered

    def _sync_incident_notification_status(
        self,
        incident_id: str,
        delivery_id: str,
        *,
        con: Any = None,
        commit: bool = True,
    ) -> str:
        """F-89: Đọc chính xác bản ghi delivery_id trong Outbox và cập nhật incident.notification_status thực tế."""
        rec = self.service.outbox.get(delivery_id)
        mapped = dr.map_delivery_state_to_incident_status(rec)
        target = con if con is not None else self.service.con
        target.execute(
            "UPDATE spm05_incident SET notification_status=?, last_delivery_id=? WHERE incident_id=?",
            (mapped, delivery_id, incident_id),
        )
        if commit and con is None:
            target.commit()
        return mapped

    def drain_outbox_and_sync_incidents(self, *, max_batch: int = 20) -> dict[str, Any]:
        """F-89: Xả Outbox và đồng bộ trạng thái từng incident theo đúng delivery_id thực tế vừa xử lý."""
        if hasattr(self.outbox_worker.transport, "dry_run"):  # tiến trình gửi nền khởi động ở chế độ mô phỏng; công tắc nằm ở cấu hình
            with self.service._lock:
                self.outbox_worker.transport.dry_run = bool(self.service.config_store.get_section("notification_escalation")["value"].get("dry_run", True))
        drain = self.outbox_worker.run_drain_cycle(max_batch=max_batch)
        synced: dict[str, str] = {}
        if drain.get("items"):
            with self.service._lock:
                for it in drain["items"]:
                    inc_id = it.get("incident_id")
                    did = it.get("delivery_id")
                    if inc_id and did:
                        synced[inc_id] = self._sync_incident_notification_status(inc_id, did, con=self.service.con, commit=False)
                self.service.con.commit()
        drain["synced_incident_statuses"] = synced
        return drain

    def reconcile_pending_outbox(self) -> int:
        """F-84 & F-89: Đối soát & đẩy bù thông báo vào Outbox (idempotent) và đồng bộ trạng thái theo đúng từng delivery_id."""
        reconciled = 0
        with self.service._lock:
            pending_rows = self.service.con.execute(
                "SELECT incident_id, monitor_id, asset_fqn, domain, priority, title, observed_value, assignee_id, team_id, original_evidence_json, escalation_history_json "
                "FROM spm05_incident WHERE notification_status='PENDING_OUTBOX'"
            ).fetchall()
            if not pending_rows:
                return 0
            notif_cfg = self.service.config_store.get_section("notification_escalation")["value"]
            if hasattr(self.outbox_worker.transport, "dry_run"):
                self.outbox_worker.transport.dry_run = bool(notif_cfg.get("dry_run", True))
            enqueued_pairs: list[tuple[str, str]] = []
            for inc in pending_rows:
                ev = json.loads(inc["original_evidence_json"] or "{}")
                esc_hist = json.loads(inc["escalation_history_json"] or "[]")
                obs_for = str(ev.get("observed_for") or self.clock.now().date().isoformat())
                recipient = str(inc["assignee_id"] or inc["team_id"] or "team_ops")
                if esc_hist:
                    last_esc = esc_hist[-1]
                    idem_k = f"esc-{inc['incident_id']}-{last_esc['from_priority']}-to-{last_esc['to_priority']}-{last_esc.get('observed_for', obs_for)}"
                    msg = f"[ESCALATION {last_esc['from_priority']}->{last_esc['to_priority']}] {inc['title']} ({inc['asset_fqn']}): obs={inc['observed_value']}"
                else:
                    idem_k = f"sched-{inc['incident_id']}-{obs_for}"
                    msg = f"[{inc['priority']}] {inc['title']} ({inc['asset_fqn']}): obs={inc['observed_value']}"
                deliv = self.service.outbox.create_and_enqueue(
                    incident_id=inc["incident_id"],
                    idempotency_key=idem_k,
                    priority=inc["priority"],
                    primary_channel=notif_cfg.get("primary_channel", "oncall_chat"),
                    fallback_channel=notif_cfg.get("fallback_channel", "email"),
                    recipient=recipient,
                    message=msg,
                    max_attempts=int(notif_cfg.get("max_attempts", 3)),
                )
                enqueued_pairs.append((inc["incident_id"], deliv["delivery_id"]))
                reconciled += 1
            # Xả cả batch và đồng bộ từng incident theo ĐÚNG delivery_id của nó (KHÔNG dùng processed > 0!)
            self.outbox_worker.run_drain_cycle(max_batch=max(20, len(enqueued_pairs) * 2))
            for iid, did in enqueued_pairs:
                self._sync_incident_notification_status(iid, did, con=self.service.con, commit=False)
            self.service.con.commit()
        return reconciled

    def start_background(self, interval_s: float | None = None) -> None:
        if self._bg_thread and self._bg_thread.is_alive():
            return
        self._stop_event.clear()

        def _loop():
            while not self._stop_event.is_set():
                cfg = self.service.config_store.get_section("scheduler_and_maintenance")["value"]
                iv = float(interval_s if interval_s is not None else cfg.get("interval_seconds", 300))
                if cfg.get("enabled", True):
                    try:
                        # F-75: Không còn ngày cố định — tự giải quyết kỳ theo thời gian hiện tại (Asia/Ho_Chi_Minh)
                        self.run_cycle(trigger_type="scheduled")
                    except Exception:
                        self.logger.exception("Lỗi chu kỳ scheduler nền")
                self._stop_event.wait(max(5.0, iv))

        self._bg_thread = threading.Thread(target=_loop, name="sp07-monitoring-scheduler", daemon=True)
        self._bg_thread.start()

    def stop_background(self) -> None:
        self._stop_event.set()
        if self._bg_thread and self._bg_thread.is_alive():
            self._bg_thread.join(timeout=2.0)

    def is_in_maintenance(self, domain: str, asset_fqn: str, now_dt: datetime | None = None) -> dict[str, Any] | None:
        cfg = self.service.config_store.get_section("scheduler_and_maintenance")["value"]
        cur = now_dt or _now_dt()
        for mw in cfg.get("maintenance_windows") or []:
            if not mw.get("active", True):
                continue
            try:
                s = datetime.fromisoformat(mw["start_at"])
                e = datetime.fromisoformat(mw["end_at"])
                if s.tzinfo is None:
                    s = s.replace(tzinfo=TZ_VN)
                if e.tzinfo is None:
                    e = e.replace(tzinfo=TZ_VN)
            except ValueError:
                continue
            if not (s <= cur <= e):
                continue
            mw_dom = (mw.get("domain") or "").lower()
            mw_fqn = mw.get("asset_fqn") or ""
            if (mw_fqn and mw_fqn == asset_fqn) or (not mw_fqn and mw_dom and mw_dom == (domain or "").lower()):
                return mw
        return None

    def _resolve_owner_routing(self, asset_fqn: str, domain: str, fallback_owner: str | None = None, fallback_team: str | None = None, *, asset_id: str | None = None) -> dict[str, Any]:
        """Xác định người phụ trách từ OpenMetadata/IAM (ưu tiên tra cứu theo canonical asset_id trước FQN)."""
        asset = None
        if asset_id and hasattr(self.service, "sp21"):
            asset = self.service.sp21.catalog.get_asset_by_id(asset_id)
        if not asset:
            asset = self.service.fixture["assets"].get(asset_fqn) or {}
        iam = self.service.iam
        people, groups, gone = el.split_owners(
            asset.get("owners") or ([fallback_owner] if fallback_owner else []),
            iam.users_by_id, iam.teams_by_id, getattr(iam, "revoked_user_ids", set()))
        # Chỉ chuyển cho nhóm có thật; không tự đặt tên nhóm theo miền dữ liệu
        candidates = [*groups, asset.get("team_id"), fallback_team, f"team_{domain}"]
        team_id = next((t for t in candidates if t and t in iam.teams_by_id), None)
        queue = {"assignee_id": team_id, "assignee_type": "team" if team_id else None, "team_id": team_id or el.UNASSIGNED_QUEUE}
        to_queue = f"chuyển hàng đợi đội {team_id}" if team_id else "chưa có nhóm nhận, cần quản trị viên giao"
        if people or groups:
            return {
                **queue, **({"assignee_id": people[0], "assignee_type": "user"} if people else {}),
                "owner_id": (people or groups)[0],
                "owner_status": "MULTI_OWNER_ACTIVE" if len(people) + len(groups) > 1 else "ACTIVE_OWNER",
                "warning": None,
            }
        if gone:
            return {**queue, "owner_id": gone[0], "owner_status": "INACTIVE_OWNER_ONLY",
                    "warning": f"Chủ sở hữu {gone[0]} đã ngừng hoạt động — {to_queue}"}
        return {**queue, "owner_id": None, "owner_status": "MISSING_OWNER",
                "warning": f"Tài sản {asset_fqn} chưa có owner trên OpenMetadata — {to_queue}"}

    def _evaluate_collected_metric(self, monitor: dict[str, Any], collected: dict[str, Any], det_params: dict[str, Any], *, observed_for: str | None = None, eligible: bool = True, baseline_snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
        cfg = monitor.get("config") or {}
        dq = sp12_col.resolve_dq_code(monitor)
        if observed_for:
            collected["observed_for"] = observed_for
        # DEC-83: chỉ nối các kỳ đo cùng một cách thành một chuỗi; sửa cột hay ngưỡng thì bắt đầu chuỗi mới
        collected["series_key"] = series_key(monitor, cfg)
        if dq in ("DQ-02", "DQ-03") and cfg.get("conn_id") and observed_for:
            # Config/source identity is hashed, never expose connection credentials.
            conn = self.service.config_store.get_connection(cfg["conn_id"])
            # Đổi mật khẩu không đổi nguồn dữ liệu nên không được xóa lịch sử nền
            conn_identity = {k: v for k, v in conn["config"].items() if k != "secret_version"} if conn else None
            fingerprint = hashlib.sha256(json.dumps(
                [monitor["asset_fqn"], monitor.get("column_name"), cfg,
                 conn_identity, {k: v for k, v in det_params.items() if k not in FORECAST_DEFAULTS}],  # đổi tham số dự báo không làm mất lịch sử nền
                sort_keys=True, default=str).encode()).hexdigest()
            collected["baseline_fingerprint"] = fingerprint
            collected["baseline_eligible"] = eligible
            if baseline_snapshot:
                if baseline_snapshot.get("fingerprint") != fingerprint:
                    collected = {**collected, "status": "INSUFFICIENT_DATA", "observed_value": None,
                                 "detail": "Cấu hình hoặc nguồn đã thay đổi so với baseline gốc"}
                else:
                    collected["verified_history"] = baseline_snapshot.get("points") or []
                return sp12_col.evaluate_dq_via_real_engine(monitor=monitor, collected=collected, det_params=det_params)
            history = {}
            rejected = set()
            with self.service._lock:
                rows = self.service.con.execute(
                    "SELECT observed_for, incident_id, details_json FROM sp07_scheduler_run "
                    "WHERE monitor_id=? AND observed_for<? AND finished_at IS NOT NULL "
                    "ORDER BY observed_for DESC, finished_at DESC, run_id DESC",
                    (monitor["monitor_id"], observed_for)).fetchall()
            for row in rows:
                period = row["observed_for"]
                details = json.loads(row["details_json"])
                old = details.get("collected") or {}
                ev = details.get("evaluated") or {}
                if old.get("baseline_fingerprint") != fingerprint:
                    continue
                if row["incident_id"] or is_breach(ev):
                    rejected.add(period)
                if period in history or not old.get("baseline_eligible") or not old.get("ok"):
                    continue
                value, denom = old.get("observed_value"), old.get("denominator")
                if usable_as_history(dq, ev, value, denom, det_params):
                    history[period] = {"observed_for": period, "value": value,
                                       "denominator": denom, "measured_at": old["measured_at"]}
            collected["verified_history"] = [history[k] for k in sorted(history) if k not in rejected]
        return sp12_col.evaluate_dq_via_real_engine(monitor=monitor, collected=collected, det_params=det_params)

    def run_single_monitor(
        self,
        monitor_id: str,
        *,
        trigger_type: str = "manual",
        observed_for: str | None = None,
        force_rerun: bool = False,
        actor_id: str = "sp08_scheduler",
        now_dt: datetime | None = None,
        timeout_override_s: float | None = None,
        worker_id: str | None = None,
    ) -> dict[str, Any]:
        """Thực thi trọn vẹn 1 monitor: Business Time (F-75) -> Retry/Idempotency (F-76) -> Distributed Lease (F-80) -> Collect -> Engine -> Incident/Outbox."""
        exec_dt = sp08_core.InjectableClock._ensure_tz(now_dt) if now_dt is not None else self.clock.now()
        start_clock_dt = self.clock.now()
        eff_worker = worker_id or self.worker_id
        self.lease_mgr.record_worker_heartbeat(eff_worker, role="scheduler", status="RUNNING", current_task=monitor_id)

        with self.service._lock:
            row = self.service.con.execute("SELECT * FROM spm05_monitor WHERE monitor_id=?", (monitor_id,)).fetchone()
            if not row:
                raise KeyError(f"Không tìm thấy monitor '{monitor_id}'")
            mon = dict(row)
            mon["config"] = json.loads(mon.pop("config_json") or "{}")
            cfg = mon["config"]

            sched_cfg = self.service.config_store.get_section("scheduler_and_maintenance")["value"]
            det_params = self.service.config_store.get_section("detector_parameters")["value"]

            # F-75: Giải quyết kỳ dữ liệu động từ execution_time (Asia/Ho_Chi_Minh) & cadence của monitor
            time_ctx = sp08_core.BusinessTimeResolver.resolve_period(
                exec_dt,
                cadence=cfg.get("cadence") or sched_cfg.get("default_cadence") or "D-1",
                expected_arrival_hm=cfg.get("expected_arrival_hm") or sched_cfg.get("expected_arrival_hm") or "06:00",
                settle_window_min=int(cfg.get("settle_window_min") if cfg.get("settle_window_min") is not None else sched_cfg.get("settle_window_min", 0)),
                holidays=set(sched_cfg.get("holidays") or []),
                explicit_observed_for=observed_for,
            )
            eff_obs = time_ctx["observed_for"]
            mode = str(mon.get("mode") or "SHADOW").upper()
            if trigger_type == "history" and mode == "ACTIVE":
                mode = "SHADOW"  # đo bù kỳ đã qua chỉ để có xu hướng, không mở sự cố cho lỗi cũ
            idem_key = f"{monitor_id}|{eff_obs}|{time_ctx['partition_date']}"
            run_id = f"RUN-{uuid.uuid4().hex[:8].upper()}"
            started = exec_dt.isoformat(timespec="seconds")

            conn_off = bool(cfg.get("conn_id")) and (self.service.config_store.get_connection(cfg["conn_id"]) or {}).get("status") == "DISABLED"
            if mode in ("DISABLED", "PAUSED", "DRAFT") or conn_off:
                res = {"run_id": run_id, "monitor_id": monitor_id, "mode": mode, "observed_for": eff_obs, "time_context": time_ctx, "status": "SKIPPED_DISABLED", "incident_id": None, "detail": "Kết nối dữ liệu đang tắt" if conn_off else f"Monitor đang ở trạng thái {mode}"}
                self._save_run(run_id, trigger_type, monitor_id, eff_obs, idem_key, "SKIPPED_DISABLED", None, res, started, started)
                self.service.con.commit()
                return res

            mw = self.is_in_maintenance(mon["domain"], mon["asset_fqn"], now_dt=exec_dt)
            if mw:
                res = {"run_id": run_id, "monitor_id": monitor_id, "mode": mode, "observed_for": eff_obs, "time_context": time_ctx, "status": "SUPPRESSED_MAINTENANCE", "maintenance_window": mw["id"], "incident_id": None, "detail": f"Trong cửa sổ bảo trì: {mw['title']}"}
                self._save_run(run_id, trigger_type, monitor_id, eff_obs, idem_key, "SUPPRESSED_MAINTENANCE", None, res, started, started)
                self.service.con.commit()
                return res

            if time_ctx["in_settle_window"] and not force_rerun:
                res = {"run_id": run_id, "monitor_id": monitor_id, "mode": mode, "observed_for": eff_obs, "time_context": time_ctx, "status": "WAITING_SETTLE", "incident_id": None, "detail": f"Đang trong settle window tới {time_ctx['settle_until']}"}
                self._save_run(run_id, trigger_type, monitor_id, eff_obs, idem_key, "WAITING_SETTLE", None, res, started, started)
                self.service.con.commit()
                return res

            # F-76 & F-84: Chỉ TERMINAL_BUSINESS_STATUSES đã hoàn tất đầy đủ (với ALERT_* bắt buộc có incident_id!)
            # mới được coi là hoàn tất nghiệp vụ (idempotent). Không bao giờ skip nếu ALERT_* bị thiếu incident_id!
            if trigger_type == "scheduled" and not force_rerun:
                term_placeholders = ",".join(["?"] * len(sp08_core.TERMINAL_BUSINESS_STATUSES))
                dup = self.service.con.execute(
                    f"SELECT run_id, status, incident_id FROM sp07_scheduler_run "
                    f"WHERE idempotency_key=? AND status IN ({term_placeholders}) "
                    f"AND (status NOT IN ('ALERT_WARN','ALERT_FAIL') OR (incident_id IS NOT NULL AND incident_id != '')) LIMIT 1",
                    (idem_key, *sorted(sp08_core.TERMINAL_BUSINESS_STATUSES)),
                ).fetchone()
                if dup:
                    return {
                        "run_id": dup["run_id"],
                        "monitor_id": monitor_id,
                        "mode": mode,
                        "observed_for": eff_obs,
                        "time_context": time_ctx,
                        "status": "SKIPPED_IDEMPOTENT",
                        "incident_id": dup["incident_id"],
                        "detail": f"Đã hoàn tất đánh giá nghiệp vụ kỳ {eff_obs} ({dup['status']})",
                    }
                # F-76 & F-82: Kiểm tra trạng thái retry (tách rõ initial attempt + max_retries -> tối đa 1 + max_retries lần gọi)
                r_state = self.service.con.execute(
                    "SELECT * FROM sp08_monitor_retry_state WHERE retry_key=?", (idem_key,)
                ).fetchone()
                if r_state is not None:
                    prev_att = int(r_state["attempt_count"])
                    rec_max_ret = int(r_state["max_retries"])
                    max_total_attempts = 1 + max(0, rec_max_ret)
                    if r_state["last_status"] == "RETRY_EXHAUSTED" or prev_att >= max_total_attempts:
                        return {
                            "run_id": run_id,
                            "monitor_id": monitor_id,
                            "mode": mode,
                            "observed_for": eff_obs,
                            "time_context": time_ctx,
                            "status": "RETRY_EXHAUSTED",
                            "attempt_count": prev_att,
                            "retry_count": max(0, prev_att - 1),
                            "max_retries": rec_max_ret,
                            "incident_id": None,
                            "detail": (
                                f"Đã vượt giới hạn thử lại ({max(0, prev_att - 1)}/{rec_max_ret} retry, tổng {prev_att} lần gọi). "
                                f"Cần kiểm tra nguồn và gọi reset_retry_state hoặc force_rerun để phục hồi có kiểm soát."
                            ),
                        }
                    nxt_dt = datetime.fromisoformat(r_state["next_retry_at"])
                    if nxt_dt.tzinfo is None:
                        nxt_dt = nxt_dt.replace(tzinfo=TZ_VN)
                    if exec_dt < nxt_dt:
                        return {
                            "run_id": run_id,
                            "monitor_id": monitor_id,
                            "mode": mode,
                            "observed_for": eff_obs,
                            "time_context": time_ctx,
                            "status": "RETRY_PENDING",
                            "attempt_count": prev_att,
                            "retry_count": max(0, prev_att - 1),
                            "max_retries": rec_max_ret,
                            "next_retry_at": r_state["next_retry_at"],
                            "incident_id": None,
                            "detail": f"Chờ backoff tới {r_state['next_retry_at']} (lần gọi {prev_att}/{max_total_attempts}, retry {max(0, prev_att - 1)}/{rec_max_ret})",
                        }
            elif force_rerun:
                # Phục hồi có kiểm soát bằng force_rerun: xóa trạng thái RETRY_EXHAUSTED cũ kèm audit
                prev_ex = self.service.con.execute("SELECT last_status FROM sp08_monitor_retry_state WHERE retry_key=?", (idem_key,)).fetchone()
                if prev_ex is not None and prev_ex["last_status"] == "RETRY_EXHAUSTED":
                    self.service.con.execute("DELETE FROM sp08_monitor_retry_state WHERE retry_key=?", (idem_key,))
                    self.service._audit(actor_id, "Scheduler", "scheduler_retry_reset", "monitor", monitor_id, mon["domain"],
                                        "RETRY_EXHAUSTED", "RESET_BY_FORCE_RERUN", f"Phục hồi có kiểm soát bằng force_rerun cho kỳ {eff_obs}")
                    self.service.con.commit()

        # F-80: Chiếm distributed lease bền vững trong DB (chống trùng giữa nhiều worker/process)
        lease = self.lease_mgr.acquire_monitor_lease(
            monitor_id, eff_obs, worker_id=eff_worker, lease_ttl_s=int(sched_cfg.get("lease_ttl_s", 120)), now_dt=exec_dt
        )
        if not lease["acquired"]:
            return {
                "run_id": run_id,
                "monitor_id": monitor_id,
                "mode": mode,
                "observed_for": eff_obs,
                "time_context": time_ctx,
                "status": "SKIPPED_LOCKED",
                "held_by": lease.get("held_by"),
                "incident_id": None,
                "detail": lease.get("reason") or "Monitor đang được worker khác thực thi",
            }

        lease_key = lease["lease_key"]
        fencing_token = int(lease["fencing_token"])
        try:
            with self.service._lock:
                self._save_run(run_id, trigger_type, monitor_id, eff_obs, idem_key, "RUNNING", None, {"mode": mode, "worker_id": eff_worker, "fencing_token": fencing_token, "time_context": time_ctx}, started, None)
                self.service.con.commit()

            # Thu thập nguồn chỉ đọc (F-77: Production không bao giờ đọc SyntheticSourceDB!)
            conn_id = cfg.get("conn_id")
            table_name = cfg.get("table_name") or mon["asset_fqn"].split(".")[-1]
            metric = cfg.get("metric") or "null_rate"
            eff_dq = sp12_col.resolve_dq_code(mon)
            rule_spec = cfg.get("rule_spec") if isinstance(cfg.get("rule_spec"), dict) else {}
            lineage_ctx: dict[str, Any] | None = None
            if eff_dq == "DQ-12":
                fqn_m = mon["asset_fqn"]
                dn_list, _ = self.service.lineage.traverse_downstream(fqn_m) if hasattr(self.service, "lineage") else ([], [])
                up_list, _ = self.service.lineage.traverse_upstream(fqn_m) if hasattr(self.service, "lineage") else ([], [])
                up_set = set(up_list or []) | {fqn_m}
                with self.service._lock:
                    open_rows = self.service.con.execute(
                        "SELECT asset_fqn FROM spm05_incident WHERE incident_status NOT IN ('CLOSED','RESOLVED')"
                    ).fetchall()
                active_up = sum(1 for r in open_rows if str(r[0]) in up_set)
                # Hỗ trợ ngưỡng nguồn mở rộng từ rule_spec (nếu cấu hình kiểm tra upstream cụ thể)
                if not self.service.production_mode and "active_upstream_incidents_override" in rule_spec:
                    active_up = int(rule_spec["active_upstream_incidents_override"])
                lineage_ctx = {"downstream_count": len(dn_list or []), "active_upstream_incidents": active_up}
            collected: dict[str, Any]
            try:
                if conn_id:
                    conn_rec = self.service.config_store.get_connection(conn_id)
                    if not conn_rec:
                        collected = {"ok": False, "status": "UNAVAILABLE", "detail": f"Không tìm thấy kết nối CSDL '{conn_id}'", "source": conn_id, "measured_at": started}
                    else:
                        run_cfg = self.service.config_store.monitor_runtime_config(conn_rec, cfg.get("schema_name") or "")
                        collected = self.service.config_store.connector.collect_metric_readonly(
                            conn_id, run_cfg,
                            table=table_name,
                            column=mon.get("column_name") or cfg.get("column_name") or "",
                            metric=metric,
                            observed_for=time_ctx["partition_date"],
                            partition_col=cfg.get("partition_col") or "observed_for",
                            timeout_override_s=timeout_override_s,
                            dq_code=eff_dq,
                            rule_spec=rule_spec,
                            now_dt=exec_dt,
                            lineage_context=lineage_ctx,
                        )
                    evaluated = self._evaluate_collected_metric(mon, collected, det_params, observed_for=eff_obs, eligible=not time_ctx["in_settle_window"])
                elif self.service.collector is not None and not self.service.production_mode:
                    ev = self.service.collector.collect_and_evaluate_asset(mon["asset_fqn"], metric=metric, observed_for=eff_obs)
                    collected = {
                        "ok": ev["status"] not in ("UNAVAILABLE", "TIMEOUT"),
                        "status": ev["status"],
                        "observed_value": ev.get("observed_value"),
                        "denominator": ev.get("denominator") or ev.get("sample_size") or 0,
                        "watermark": ev.get("watermark", ""),
                        "measured_at": ev.get("measured_at", started),
                        "source": ev.get("source", "sqlite_readonly"),
                        "dialect": "sqlite",
                    }
                    evaluated = {
                        "status": ev["status"],
                        "observed_value": ev.get("observed_value"),
                        "denominator": ev.get("denominator") or ev.get("sample_size") or 0,
                        "threshold_text": ev.get("threshold_text") or "Engine threshold",
                        "expected_range": ev.get("expected_range"),
                        "detail": ev.get("detail", ""),
                        "detector_version": ev.get("detector_version", col_mod.DETECTOR_VERSION),
                        "method": mon.get("detector") or "ENGINE",
                    }
                else:
                    collected = {"ok": False, "status": "UNAVAILABLE", "detail": "Production mode yêu cầu cấu hình conn_id hợp lệ trong Connection Registry (F-77)", "source": "unconfigured_production_source", "measured_at": started}
                    evaluated = self._evaluate_collected_metric(mon, collected, det_params, observed_for=eff_obs, eligible=not time_ctx["in_settle_window"])
            except Exception as exc:
                # ISSUE-02: cấu hình hỏng của một giám sát chỉ làm hỏng lượt chạy của chính nó (vẫn theo retry/backoff)
                log.exception("Giám sát %s kỳ %s lỗi khi thu thập hoặc đánh giá", monitor_id, eff_obs)
                collected = {"ok": False, "status": "UNAVAILABLE", "observed_value": None, "denominator": 0,
                             "measured_at": started, "source": conn_id or "", "dq_code": eff_dq,
                             "error_code": "MONITOR_CONFIG_ERROR" if isinstance(exc, ValueError) else "MONITOR_RUNTIME_ERROR",
                             "detail": f"Giám sát không chạy được: {type(exc).__name__}: {str(exc)[:300]}"}
                evaluated = sp12_col.evaluate_dq_via_real_engine(monitor=mon, collected=collected, det_params=det_params)

            # F-83: Tính thời điểm ghi bằng exec_dt + độ trôi thực tế của clock trong lúc thu thập
            # (vừa giữ nguyên ngữ nghĩa khi truyền now_dt lịch sử, vừa bắt chính xác lease hết hạn khi worker chạy chậm!)
            elapsed_collect = self.clock.now() - start_clock_dt
            write_dt = exec_dt + (elapsed_collect if elapsed_collect > timedelta(0) else timedelta(0))
            if not self.lease_mgr.verify_fencing_token(lease_key, worker_id=eff_worker, fencing_token=fencing_token, now_dt=write_dt):
                return {"run_id": run_id, "monitor_id": monitor_id, "mode": mode, "observed_for": eff_obs, "status": "LEASE_LOST_ABORTED", "incident_id": None, "detail": "Worker đã mất lease hoặc lease hết hạn trước khi ghi kết quả (F-83)"}

            eval_status = evaluated["status"]
            if eval_status in ("FAIL", "WARN") and mode != "SHADOW" and not self._breach_is_confirmed(monitor_id, eff_obs, int(cfg.get("consecutive_n") or 1)):
                evaluated = {**evaluated, "raw_status": eval_status, "status": "BREACH_UNCONFIRMED",
                             "detail": f"{evaluated.get('detail', '')} — chưa đủ {int(cfg['consecutive_n'])} kỳ vi phạm liên tiếp nên chưa mở sự cố"}
                eval_status = "BREACH_UNCONFIRMED"
            incident_id = None
            notif_result = None
            forecast, forecast_is_new = self._forecast_for_run(mon, eff_obs, evaluated, det_params, collected.get("series_key")) if eval_status == "PASS" else (None, False)
            lag_min = sp08_core.BusinessTimeResolver.compute_data_lag_minutes(write_dt, collected.get("watermark"))

            # F-83 & F-84: Xác nhận quyền ghi (worker_id, fencing_token, lease_expires_at > now) VÀ ghi NGUYÊN TỬ
            # toàn bộ (spm05_incident + evidence + spm05_audit + sp07_scheduler_run + retry_state) trong CÙNG MỘT GIAO DỊCH!
            # Nếu crash ở bất kỳ bước nào trước commit -> rollback toàn phần, không bao giờ còn ALERT_* có incident_id=None!
            outbox_task: dict[str, Any] | None = None

            def _atomic_persist(tx_con):
                nonlocal incident_id, outbox_task
                if mode == "SHADOW":
                    r_stat = f"SHADOW_{eval_status}"
                elif eval_status in ("FAIL", "WARN"):
                    r_stat = f"ALERT_{eval_status}"
                elif eval_status == "PASS":
                    r_stat = "PASS"
                else:
                    r_stat = eval_status  # UNAVAILABLE | TIMEOUT | INSUFFICIENT_DATA | UNVERIFIED

                retry_meta: dict[str, Any] = {}
                if r_stat in sp08_core.TERMINAL_BUSINESS_STATUSES or evaluated.get("cold_start"):
                    tx_con.execute("DELETE FROM sp08_monitor_retry_state WHERE retry_key=?", (idem_key,))
                elif r_stat in ("UNAVAILABLE", "TIMEOUT", "INSUFFICIENT_DATA") and trigger_type != "history":
                    prev_r = tx_con.execute("SELECT attempt_count FROM sp08_monitor_retry_state WHERE retry_key=?", (idem_key,)).fetchone()
                    att = (int(prev_r["attempt_count"]) if prev_r else 0) + 1
                    retry_cnt = max(0, att - 1)
                    max_ret = int(sched_cfg.get("max_retries", 3))
                    base_bo = int(sched_cfg.get("retry_backoff_base_s", 30))
                    max_bo = int(sched_cfg.get("max_backoff_s", 3600))
                    backoff_s = min(max_bo, base_bo * (2 ** max(0, att - 1)))
                    exhausted = att >= (1 + max(0, max_ret))
                    persisted_retry_status = "RETRY_EXHAUSTED" if exhausted else r_stat
                    next_retry = (write_dt + timedelta(seconds=backoff_s)).isoformat(timespec="seconds")
                    tx_con.execute(
                        "INSERT INTO sp08_monitor_retry_state VALUES(?,?,?,?,?,?,?,?,?) "
                        "ON CONFLICT(retry_key) DO UPDATE SET attempt_count=excluded.attempt_count, max_retries=excluded.max_retries, "
                        "last_status=excluded.last_status, last_error=excluded.last_error, next_retry_at=excluded.next_retry_at, updated_at=excluded.updated_at",
                        (idem_key, monitor_id, eff_obs, att, max_ret, persisted_retry_status, evaluated.get("detail", ""), next_retry, started),
                    )
                    retry_meta = {
                        "attempt_count": att,
                        "retry_count": retry_cnt,
                        "max_retries": max_ret,
                        "backoff_seconds": backoff_s,
                        "exhausted": exhausted,
                    }
                    if exhausted:
                        r_stat = "RETRY_EXHAUSTED"

                # F-84: Ghi sự cố, bằng chứng gốc và audit NGUYÊN TỬ trong cùng transaction với sp07_scheduler_run!
                if trigger_type == "history":
                    pass  # fill_history ghi một dòng nhật ký cho cả đợt
                elif mode == "SHADOW":
                    self._audit_in_tx(
                        tx_con, actor_id, "Scheduler", "shadow_monitor_run", "monitor", monitor_id, mon["domain"],
                        None, r_stat, f"Chạy SHADOW kỳ {eff_obs} (không mở sự cố): {evaluated['detail']}",
                        ts_iso=write_dt.isoformat(timespec="seconds"),
                    )
                elif eval_status in ("FAIL", "WARN"):
                    incident_id, outbox_task = self._open_or_update_incident_from_engine(
                        mon, collected, evaluated, eff_obs, actor_id,
                        exec_dt=write_dt, time_ctx=time_ctx, tx_con=tx_con, defer_outbox=True,
                    )
                elif r_stat == "RETRY_EXHAUSTED":
                    self._audit_in_tx(
                        tx_con, actor_id, "Scheduler", "scheduler_retry_exhausted", "monitor", monitor_id, mon["domain"],
                        eval_status, "RETRY_EXHAUSTED",
                        f"Monitor {monitor_id} kỳ {eff_obs} cạn retry ({retry_meta.get('retry_count')}/{retry_meta.get('max_retries')}, tổng {retry_meta.get('attempt_count')} lần gọi): {evaluated.get('detail', '')}",
                        ts_iso=write_dt.isoformat(timespec="seconds"),
                    )
                    notif_cfg = self.service.config_store.get_section("notification_escalation")["value"]
                    outbox_task = {
                        "kind": "retry_exhausted",
                        "incident_id": f"OPS-RETRY-{monitor_id}",
                        "idempotency_key": f"retry-exhausted|{idem_key}",
                        "priority": "P2",
                        **dict(zip(("primary_channel", "fallback_channel"), dr.channels_for_other_messages(notif_cfg))),
                        "recipient": str(mon.get("team_id") or "team_ops"),
                        "message": f"[OPS-RETRY_EXHAUSTED] Monitor {monitor_id} ({mon['asset_fqn']}) kỳ {eff_obs} thất bại sau {retry_meta.get('attempt_count')} lần thử ({eval_status}).",
                        "max_attempts": int(notif_cfg.get("max_attempts", 3)),
                    }
                elif forecast_is_new:
                    when = f"trong {forecast['periods_ahead']} kỳ tới"
                    self._audit_in_tx(
                        tx_con, actor_id, "Scheduler", "scheduler_forecast_breach", "monitor", monitor_id, mon["domain"], "PASS", "FORECAST",
                        f"{mon['name_vi']}: kỳ {eff_obs} vẫn đạt nhưng theo xu hướng {forecast['points']} kỳ gần nhất sẽ vượt ngưỡng {when}.",
                        ts_iso=write_dt.isoformat(timespec="seconds"),
                    )
                    notif_cfg = self.service.config_store.get_section("notification_escalation")["value"]
                    route = self._resolve_owner_routing(mon["asset_fqn"], mon["domain"], mon.get("owner_id"), mon.get("team_id"), asset_id=mon.get("asset_id"))
                    outbox_task = {
                        "kind": "forecast",
                        "incident_id": f"FORECAST-{monitor_id}",
                        "idempotency_key": f"forecast|{idem_key}",
                        "priority": "P3",
                        **dict(zip(("primary_channel", "fallback_channel"), dr.channels_for_other_messages(notif_cfg))),
                        "recipient": str(route["assignee_id"] or route["team_id"]),
                        "message": f"[DỰ BÁO] {mon['name_vi']} ({mon['asset_fqn']}): kỳ {eff_obs} vẫn đạt, theo xu hướng sẽ vượt ngưỡng {when}.",
                        "max_attempts": int(notif_cfg.get("max_attempts", 3)),
                    }

                det_payload = {
                    "mode": mode,
                    "worker_id": eff_worker,
                    "fencing_token": fencing_token,
                    "time_context": time_ctx,
                    "data_lag_minutes": lag_min,
                    "collected": {k: v for k, v in collected.items() if k != "verified_history"},
                    "evaluated": {k: v for k, v in evaluated.items() if k != "engine_raw"},
                    "forecast": forecast,
                    "retry_meta": retry_meta,
                    "notification_pending": bool(outbox_task and outbox_task.get("kind") == "incident"),
                    "notification": None,
                }
                self._save_run(
                    run_id, trigger_type, monitor_id, eff_obs, idem_key, r_stat, incident_id, det_payload,
                    started, write_dt.isoformat(timespec="seconds"), update=True, con=tx_con,
                )
                return r_stat, retry_meta

            try:
                run_status, retry_meta = self.lease_mgr.execute_fenced_write(
                    lease_key,
                    worker_id=eff_worker,
                    fencing_token=fencing_token,
                    write_fn=_atomic_persist,
                    now_dt=write_dt,
                )
            except sp08_core.LeaseExpiredOrStolenError as exc:
                return {"run_id": run_id, "monitor_id": monitor_id, "mode": mode, "observed_for": eff_obs, "status": "LEASE_LOST_ABORTED", "incident_id": None, "detail": str(exc)}

            # Đẩy Outbox idempotent sau khi transaction chính đã commit an toàn (nếu crash ở đây -> PENDING_OUTBOX tự đối soát sau restart!)
            if outbox_task:
                if outbox_task.get("deduplicated"):
                    notif_result = {"deduplicated": True}
                else:
                    notif_cfg = self.service.config_store.get_section("notification_escalation")["value"]
                    self.outbox_worker.transport.dry_run = bool(notif_cfg.get("dry_run", True))
                    deliv = self.service.outbox.create_and_enqueue(
                        incident_id=outbox_task["incident_id"],
                        idempotency_key=outbox_task["idempotency_key"],
                        priority=outbox_task["priority"],
                        primary_channel=outbox_task["primary_channel"],
                        fallback_channel=outbox_task["fallback_channel"],
                        recipient=outbox_task["recipient"],
                        message=outbox_task["message"],
                        max_attempts=int(outbox_task["max_attempts"]),
                    )
                    if outbox_task.get("kind") == "incident":
                        drain = self.drain_outbox_and_sync_incidents(max_batch=10)
                        with self.service._lock:
                            actual_st = self._sync_incident_notification_status(
                                outbox_task["incident_id"], deliv["delivery_id"],
                            )
                        notif_result = {
                            "delivery_id": deliv["delivery_id"],
                            "delivery_status": actual_st,
                            "is_escalation": bool(outbox_task.get("is_escalation", False)),
                            "drain": drain,
                        }
                    else:
                        notif_result = {"delivery_id": deliv["delivery_id"], "operational_alert": outbox_task["kind"].upper()}

            self.lease_mgr.record_worker_heartbeat(eff_worker, role="scheduler", status="IDLE", current_task=None, inc_processed=1)
            return {
                "run_id": run_id,
                "monitor_id": monitor_id,
                "mode": mode,
                "observed_for": eff_obs,
                "time_context": time_ctx,
                "data_lag_minutes": lag_min,
                "status": run_status,
                "eval_status": eval_status,
                "incident_id": incident_id,
                "forecast": forecast,
                "retry_meta": retry_meta,
                "collected": collected,
                "evaluated": {k: v for k, v in evaluated.items() if k != "engine_raw"},
                "notification": notif_result,
            }
        finally:
            try:
                self.lease_mgr.release_lease(lease_key, worker_id=eff_worker, fencing_token=fencing_token)
            except Exception:
                pass

    def _forecast_for_run(self, mon, observed_for, evaluated, det_params, key) -> tuple[dict[str, Any] | None, bool]:
        """Dự báo cho kỳ vừa đo, kèm cờ lần đầu xuất hiện (chỉ báo một lần cho cả đợt tăng, và không báo khi đang theo dõi thử)."""
        limit = alert_limit(sp12_col.resolve_dq_code(mon), mon["config"].get("rule_spec") or {}, evaluated)
        value = evaluated.get("observed_value")
        if not limit or not isinstance(value, (int, float)):
            return None, False
        with self.service._lock:
            rows = self.service.con.execute(
                "SELECT observed_for, details_json FROM sp07_scheduler_run WHERE monitor_id=? AND observed_for<=? AND finished_at IS NOT NULL "
                "ORDER BY observed_for DESC, finished_at DESC, run_id DESC LIMIT 100", (mon["monitor_id"], observed_for)).fetchall()
        points, known, seen = [], None, set()
        for r in rows:
            det = json.loads(r["details_json"] or "{}")
            ev = det.get("evaluated") or {}
            if (det.get("collected") or {}).get("series_key") != key:
                continue
            if known is None and is_breach(ev) is not None:
                known = bool(det.get("forecast")) and det.get("mode") == "ACTIVE"  # đo bù và theo dõi thử chưa báo cho ai
            if r["observed_for"] == observed_for or r["observed_for"] in seen:
                continue
            seen.add(r["observed_for"])
            if is_breach(ev):
                break  # xu hướng chỉ tính từ sau lần vượt ngưỡng gần nhất
            if isinstance(ev.get("observed_value"), (int, float)) and is_breach(ev) is False:
                points.append(float(ev["observed_value"]))
            if len(points) >= FORECAST_WINDOW - 1:
                break
        fc = forecast_breach(points[::-1] + [float(value)], limit, det_params)
        return fc, bool(fc) and not known and str(mon.get("mode")).upper() == "ACTIVE"

    def _breach_is_confirmed(self, monitor_id: str, observed_for: str, consecutive_n: int) -> bool:
        """Đủ N kỳ vi phạm liên tiếp? Kỳ hiện tại là 1; N-1 kỳ đã đánh giá gần nhất trước đó đều phải vi phạm."""
        if consecutive_n <= 1:
            return True
        with self.service._lock:
            rows = self.service.con.execute(
                "SELECT observed_for, details_json FROM sp07_scheduler_run WHERE monitor_id=? AND observed_for<? "
                "AND finished_at IS NOT NULL ORDER BY observed_for DESC, finished_at DESC, run_id DESC",
                (monitor_id, observed_for),
            ).fetchall()
        seen: dict[str, bool] = {}
        for r in rows:
            if len(seen) >= consecutive_n - 1:
                break
            if r["observed_for"] in seen:
                continue
            ev = json.loads(r["details_json"] or "{}").get("evaluated") or {}
            if is_breach(ev) is not None:
                seen[r["observed_for"]] = is_breach(ev)
        return breach_confirmed(list(seen.values()), consecutive_n)

    def _audit_in_tx(
        self,
        con: Any,
        actor_id: str,
        role: str,
        action: str,
        target_type: str,
        target_id: str,
        domain: str,
        before_val: str | None,
        after_val: str | None,
        detail: str,
        *,
        ts_iso: str,
    ) -> None:
        con.execute(
            "INSERT INTO spm05_audit(actor_id, actor_role, action, target_type, target_id, domain, before_state, after_state, detail, recorded_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (actor_id, role, action, target_type, target_id, domain, before_val, after_val, detail, ts_iso),
        )

    def _open_or_update_incident_from_engine(
        self,
        mon: dict[str, Any],
        collected: dict[str, Any],
        evaluated: dict[str, Any],
        observed_for: str,
        actor_id: str,
        *,
        exec_dt: datetime | None = None,
        time_ctx: dict[str, Any] | None = None,
        tx_con: Any = None,
        defer_outbox: bool = False,
    ) -> tuple[str, dict[str, Any] | None]:
        """Sinh hoặc cập nhật sự cố ENGINE_GENERATED nguyên tử & idempotent (F-84), gán đúng owner & chuẩn bị Outbox."""
        con = tx_con if tx_con is not None else self.service.con
        if mon.get("asset_id"):
            existing = con.execute(
                "SELECT incident_id, version, priority, severity, sla_minutes_left, sla_deadline_at, escalation_history_json, occurrences_json "
                "FROM spm05_incident WHERE monitor_id=? AND (asset_id=? OR asset_id=(SELECT asset_id FROM spm05_monitor WHERE monitor_id=?)) AND incident_status != 'RESOLVED' LIMIT 1",
                (mon["monitor_id"], str(mon["asset_id"]), mon["monitor_id"]),  # khóa bảng có thể vừa được chuyển trong lúc đang đo
            ).fetchone()
        else:
            existing = con.execute(
                "SELECT incident_id, version, priority, severity, sla_minutes_left, sla_deadline_at, escalation_history_json, occurrences_json "
                "FROM spm05_incident WHERE monitor_id=? AND asset_id IS NULL AND asset_fqn=? AND incident_status != 'RESOLVED' LIMIT 1",
                (mon["monitor_id"], mon["asset_fqn"]),
            ).fetchone()

        prio = "P1" if (evaluated["status"] == "FAIL" and int(mon.get("tier") or 2) <= 2) else ("P2" if evaluated["status"] == "FAIL" else "P3")
        sev = "CRITICAL" if prio == "P1" else ("HIGH" if prio == "P2" else "MEDIUM")
        prio_rank = {"P1": 1, "P2": 2, "P3": 3, "P4": 4}
        routing = self._resolve_owner_routing(mon["asset_fqn"], mon["domain"], mon.get("owner_id"), mon.get("team_id"), asset_id=mon.get("asset_id"))
        cur_dt = exec_dt or self.clock.now()
        now = cur_dt.isoformat(timespec="seconds")
        notif_cfg = self.service.config_store.get_section("notification_escalation")["value"]
        tier_sla_cfg = self.service.config_store.get_section("tier_sla")["value"]
        sla_tier_key = "tier_1" if prio == "P1" else ("tier_2" if prio == "P2" else f"tier_{mon.get('tier', 3)}")
        sla_min_policy = int((tier_sla_cfg.get(sla_tier_key) or tier_sla_cfg.get(f"tier_{mon.get('tier', 2)}") or {"sla_minutes": 60}).get("sla_minutes", 60))

        if existing:
            inc_id = existing["incident_id"]
            old_prio = str(existing["priority"] or "P3")
            old_rank = prio_rank.get(old_prio, 9)
            new_rank = prio_rank.get(prio, 9)
            occ_list = json.loads(existing["occurrences_json"] or "[]")
            esc_list = json.loads(existing["escalation_history_json"] or "[]")
            occ_ev_id = f"EV-{inc_id}-OCC-{len(occ_list) + 1}"
            occ_entry = {
                "evidence_id": occ_ev_id,
                "observed_for": observed_for,
                "partition_date": observed_for,
                "status": evaluated["status"],
                "evaluated_priority": prio,
                "observed_value": evaluated["observed_value"],
                "denominator": evaluated["denominator"],
                "watermark": collected.get("watermark", ""),
                "measured_at": collected.get("measured_at", now),
                "detail": evaluated["detail"],
            }
            occ_list.append(occ_entry)

            # F-90: Chuyển cấp ưu tiên trên sự cố đang mở khi mức độ tăng (P3->P2, P3->P1, P2->P1)!
            # Tuyệt đối giữ bất biến original_evidence_json và KHÔNG tự động hạ ưu tiên (new_rank > old_rank)!
            if new_rank < old_rank:
                new_sla_min = min(int(existing["sla_minutes_left"] or sla_min_policy), sla_min_policy)
                new_deadline = (cur_dt + timedelta(minutes=new_sla_min)).isoformat(timespec="seconds")
                esc_entry = {
                    "from_priority": old_prio,
                    "to_priority": prio,
                    "from_severity": existing["severity"],
                    "to_severity": sev,
                    "observed_for": observed_for,
                    "evidence_id": occ_ev_id,
                    "sla_minutes_applied": new_sla_min,
                    "escalated_at": now,
                    "reason": f"Tăng mức độ nghiêm trọng kỳ {observed_for}: {evaluated['detail']}",
                }
                esc_list.append(esc_entry)
                con.execute(
                    "UPDATE spm05_incident SET priority=?, severity=?, observed_value=?, denominator=?, "
                    "sla_deadline_at=?, sla_minutes_left=?, notification_status='PENDING_OUTBOX', "
                    "escalation_history_json=?, occurrences_json=?, version=version+1 WHERE incident_id=?",
                    (
                        prio, sev, evaluated["observed_value"], evaluated["denominator"],
                        new_deadline, new_sla_min,
                        json.dumps(esc_list, ensure_ascii=False), json.dumps(occ_list, ensure_ascii=False),
                        inc_id,
                    ),
                )
                self._audit_in_tx(
                    con, actor_id, "Scheduler", "incident_priority_escalated", "incident", inc_id, mon["domain"],
                    old_prio, prio, f"Chuyển cấp ưu tiên {old_prio}->{prio} kỳ {observed_for} (giữ bất biến bằng chứng gốc): {evaluated['detail']}",
                    ts_iso=now,
                )
                esc_outbox_spec = {
                    "kind": "incident",
                    "is_escalation": True,
                    "incident_id": inc_id,
                    "idempotency_key": f"esc-{inc_id}-{old_prio}-to-{prio}-{observed_for}",
                    "priority": prio,
                    "primary_channel": notif_cfg.get("primary_channel", "oncall_chat"),
                    "fallback_channel": notif_cfg.get("fallback_channel", "email"),
                    "recipient": str(routing["assignee_id"] or routing["team_id"]),
                    "message": f"[ESCALATION {old_prio}->{prio}] {mon['name_vi']} ({mon['asset_fqn']}): obs={evaluated['observed_value']}",
                    "max_attempts": int(notif_cfg.get("max_attempts", 3)),
                }
                if defer_outbox:
                    return inc_id, esc_outbox_spec
                if hasattr(self.outbox_worker.transport, "dry_run"):
                    self.outbox_worker.transport.dry_run = bool(notif_cfg.get("dry_run", True))
                deliv = self.service.outbox.create_and_enqueue(
                    incident_id=esc_outbox_spec["incident_id"],
                    idempotency_key=esc_outbox_spec["idempotency_key"],
                    priority=esc_outbox_spec["priority"],
                    primary_channel=esc_outbox_spec["primary_channel"],
                    fallback_channel=esc_outbox_spec["fallback_channel"],
                    recipient=esc_outbox_spec["recipient"],
                    message=esc_outbox_spec["message"],
                    max_attempts=int(esc_outbox_spec["max_attempts"]),
                )
                drain = self.outbox_worker.run_drain_cycle(max_batch=10)
                actual_st = self._sync_incident_notification_status(inc_id, deliv["delivery_id"], con=con, commit=False)
                return inc_id, {"delivery_id": deliv["delivery_id"], "delivery_status": actual_st, "is_escalation": True, "drain": drain}

            # Mức ưu tiên bằng nhau hoặc thấp hơn (không tự động hạ ưu tiên!) -> cập nhật occurrence, dedup thông báo
            con.execute(
                "UPDATE spm05_incident SET observed_value=?, denominator=?, occurrences_json=?, version=version+1 WHERE incident_id=?",
                (evaluated["observed_value"], evaluated["denominator"], json.dumps(occ_list, ensure_ascii=False), inc_id),
            )
            self._audit_in_tx(
                con, actor_id, "Scheduler", "scheduler_incident_updated", "incident", inc_id, mon["domain"],
                old_prio, old_prio, f"Cập nhật phát hiện kỳ {observed_for} (giữ nguyên mức {old_prio}, đánh giá mới={prio}): {evaluated['detail']}",
                ts_iso=now,
            )
            return inc_id, {"deduplicated": True}

        inc_id = f"INC-SCH-{uuid.uuid4().hex[:6].upper()}"
        orig_ev = {
            "evidence_id": f"EV-{inc_id}-ORIG",
            "status": evaluated["status"],
            "observed_value": evaluated["observed_value"],
            "expected_range": evaluated.get("expected_range"),
            "denominator": evaluated["denominator"],
            "threshold_text": evaluated["threshold_text"],
            "baseline": evaluated.get("baseline"),
            "baseline_fingerprint": collected.get("baseline_fingerprint"),
            "series_key": collected.get("series_key"),
            "baseline_snapshot": {"fingerprint": collected.get("baseline_fingerprint"),
                                  "points": evaluated.get("baseline_snapshot", [])} if evaluated.get("baseline") else None,
            "source": collected.get("source"),
            "dialect": collected.get("dialect", "sqlite"),
            "conn_id": (mon.get("config") or {}).get("conn_id"),
            "schema_name": (mon.get("config") or {}).get("schema_name") or "",
            "table_name": (mon.get("config") or {}).get("table_name") or mon["asset_fqn"].split(".")[-1],
            "column_name": mon.get("column_name") or (mon.get("config") or {}).get("column_name") or "",
            "watermark": collected.get("watermark", ""),
            "measured_at": collected.get("measured_at", now),
            "detector_version": evaluated["detector_version"],
            "observed_for": observed_for,
            "partition_date": observed_for,
            "query_sql": collected.get("query_sql"),
            "detail": evaluated["detail"],
        }
        prev = con.execute("SELECT observed_for, details_json FROM sp07_scheduler_run WHERE monitor_id=? AND observed_for<? AND finished_at IS NOT NULL "
                           "ORDER BY observed_for DESC, finished_at DESC, run_id DESC LIMIT 1", (mon["monitor_id"], observed_for)).fetchone()
        prev_det = json.loads(prev["details_json"] or "{}") if prev else {}
        foreseen = prev_det.get("forecast") if prev_det.get("mode") == "ACTIVE" else None
        if foreseen:
            orig_ev["forecast"] = {**foreseen, "observed_for": prev["observed_for"]}
        # Tìm downstream từ lineage thật / fixture
        boards = getattr(self.service.iam, "dashboards_by_fqn", None) or {}
        dns = []
        if mon["asset_fqn"] in self.service.fixture["assets"]:
            down_fqns, _ = self.service.lineage.traverse_downstream(mon["asset_fqn"])
            for dfqn in down_fqns or []:
                da = self.service.fixture["assets"].get(dfqn) or {}
                dns.append({"fqn": dfqn, "name": da.get("name") or dfqn.split(".")[-1], "type": (boards.get(dfqn) or da).get("type", "table"), "domain": da.get("domain", mon["domain"]), "status": "AT_RISK"})
        elif hasattr(self.service.iam, "lineage_by_fqn") and mon["asset_fqn"] in self.service.iam.lineage_by_fqn:
            for dfqn in self.service.iam.lineage_by_fqn[mon["asset_fqn"]].get("downstream") or []:
                dns.append({"fqn": dfqn, "name": dfqn.split(".")[-1], "type": (boards.get(dfqn) or {}).get("type", "table"), "domain": mon["domain"], "status": "AT_RISK"})

        root_causes = [
            {
                "cause": f"Phát hiện thực tế trên nguồn {collected.get('source')} (metric={mon['config'].get('metric', 'null_rate')}, obs={evaluated['observed_value']})",
                "evidence": [orig_ev["evidence_id"]],
            }
        ]
        if routing["warning"]:
            root_causes.append({"cause": routing["warning"], "evidence": [orig_ev["evidence_id"]]})

        sla_cfg = self.service.config_store.get_section("tier_sla")["value"].get(f"tier_{mon.get('tier', 2)}", {"sla_minutes": 60})
        sla_min = int(sla_cfg.get("sla_minutes", 60))
        deadline = (cur_dt + timedelta(minutes=sla_min)).isoformat(timespec="seconds")

        aid_val = mon.get("asset_id") or (self.service.fixture.get("assets", {}).get(mon["asset_fqn"]) or {}).get("asset_id")
        con.execute(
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
            (
                inc_id,
                mon["name_vi"] if mon["asset_fqn"].split(".")[-1] in mon["name_vi"] else f"{mon['name_vi']} · {mon['asset_fqn'].split('.')[-1]}",
                (sp12_col.plain_incident_text(mon["dq_code"], evaluated["observed_value"], evaluated.get("expected_range"), str(observed_for), evaluated.get("limit_text") or "") or (evaluated["detail"] if evaluated["method"] == "OPENMETADATA_TEST" else f"Kỳ {observed_for}: {evaluated['detail']}")) + (f" · {routing['warning']}" if routing["warning"] else ""),
                mon["asset_fqn"], mon["asset_fqn"].split(".")[-1], mon["domain"],
                mon["dq_code"], mon["dq_code"], mon["monitor_id"], (mon.get("config") or {}).get("metric", "null_rate"),
                prio, sev, int(mon.get("tier") or 2),
                "NEW", "ASSIGNED" if routing["assignee_id"] else "UNASSIGNED", "NONE", "PENDING_OUTBOX", "NOT_STARTED", "PENDING",
                1, None, routing["owner_id"], routing["team_id"], routing["assignee_id"], routing["assignee_type"],
                evaluated["observed_value"], json.dumps(evaluated.get("expected_range")), None,  # SP24-F15: chưa tính mức lệch thì để trống, không ghi 0%
                evaluated["threshold_text"], evaluated["denominator"],
                evaluated["method"], "EARLY_DETECTION" if foreseen else "DETECTIVE", "HIGH", "ENGINE_GENERATED",
                now, deadline, sla_min, 0, "still_failing",
                json.dumps(orig_ev, ensure_ascii=False), None,
                json.dumps(dns, ensure_ascii=False), "[]",
                json.dumps(root_causes, ensure_ascii=False), 1, None, None, None,
                None, "[]", json.dumps([orig_ev], ensure_ascii=False),
                aid_val, routing["team_id"], routing["team_id"],
            ),
        )
        self._audit_in_tx(
            con, actor_id, "Scheduler", "scheduler_incident_created", "incident", inc_id, mon["domain"],
            None, "NEW", f"Sinh sự cố tự động {prio} từ monitor {mon['monitor_id']}, " + (f"giao cho {routing['assignee_type']}:{routing['assignee_id']}" if routing["assignee_id"] else "chưa có người nhận"),
            ts_iso=now,
        )

        notif_cfg = self.service.config_store.get_section("notification_escalation")["value"]
        outbox_spec = {
            "kind": "incident",
            "incident_id": inc_id,
            "idempotency_key": f"sched-{inc_id}-{observed_for}",
            "priority": prio,
            "primary_channel": notif_cfg.get("primary_channel", "oncall_chat"),
            "fallback_channel": notif_cfg.get("fallback_channel", "email"),
            "recipient": str(routing["assignee_id"] or routing["team_id"]),
            "message": f"[{prio}] {mon['name_vi']} ({mon['asset_fqn']}): obs={evaluated['observed_value']}",
            "max_attempts": int(notif_cfg.get("max_attempts", 3)),
        }
        if defer_outbox:
            return inc_id, outbox_spec

        if hasattr(self.outbox_worker.transport, "dry_run"):
            self.outbox_worker.transport.dry_run = bool(notif_cfg.get("dry_run", True))
        deliv = self.service.outbox.create_and_enqueue(
            incident_id=outbox_spec["incident_id"],
            idempotency_key=outbox_spec["idempotency_key"],
            priority=outbox_spec["priority"],
            primary_channel=outbox_spec["primary_channel"],
            fallback_channel=outbox_spec["fallback_channel"],
            recipient=outbox_spec["recipient"],
            message=outbox_spec["message"],
            max_attempts=int(outbox_spec["max_attempts"]),
        )
        drain = self.outbox_worker.run_drain_cycle(max_batch=10)
        actual_st = self._sync_incident_notification_status(inc_id, deliv["delivery_id"], con=con, commit=False)
        return inc_id, {"delivery_id": deliv["delivery_id"], "delivery_status": actual_st, "drain": drain}

    def reset_retry_state(
        self,
        monitor_id: str,
        observed_for: str,
        *,
        actor_id: str = "usr_ops_core",
        reason: str = "Phục hồi có kiểm soát sau khi xử lý lỗi nguồn",
        partition_date: str | None = None,
    ) -> dict[str, Any]:
        """F-82: Cơ chế phục hồi có kiểm soát cho monitor đã rơi vào RETRY_EXHAUSTED (kèm audit)."""
        p_date = str(partition_date or observed_for)[:10]
        idem_key = f"{monitor_id}|{observed_for}|{p_date}"
        with self.service._lock:
            row = self.service.con.execute("SELECT * FROM sp08_monitor_retry_state WHERE retry_key=?", (idem_key,)).fetchone()
            prev_st = row["last_status"] if row else None
            self.service.con.execute("DELETE FROM sp08_monitor_retry_state WHERE retry_key=?", (idem_key,))
            mon = self.service.con.execute("SELECT domain FROM spm05_monitor WHERE monitor_id=?", (monitor_id,)).fetchone()
            dom = mon["domain"] if mon else "platform"
            self.service._audit(
                actor_id, "Scheduler", "scheduler_retry_reset", "monitor", monitor_id, dom,
                prev_st, "RESET", f"Reset trạng thái retry kỳ {observed_for}: {reason}",
            )
            self.service.con.commit()
            return {"reset": bool(row), "retry_key": idem_key, "previous_status": prev_st, "actor_id": actor_id, "reason": reason}

    def _save_run(self, run_id, trigger_type, monitor_id, observed_for, idem_key, status, incident_id, details, started_at, finished_at, update=False, con=None):
        target = con if con is not None else self.service.con
        if update:
            target.execute(
                "UPDATE sp07_scheduler_run SET status=?, incident_id=?, details_json=?, finished_at=? WHERE run_id=?",
                (status, incident_id, json.dumps(details, ensure_ascii=False), finished_at, run_id),
            )
        else:
            target.execute(
                "INSERT INTO sp07_scheduler_run VALUES(?,?,?,?,?,?,?,?,?,?)",
                (run_id, trigger_type, monitor_id, observed_for, idem_key, status, incident_id, json.dumps(details, ensure_ascii=False), started_at, finished_at),
            )

    def run_backfill(self, monitor_id: str, start_date: str, end_date: str, *, cadence: str | None = None, actor_id: str = "sp08_backfill") -> dict[str, Any]:
        """Agent 1: Chạy backfill lịch sử theo dải ngày (hỗ trợ qua ranh giới tháng/năm)."""
        with self.service._lock:
            row = self.service.con.execute("SELECT config_json FROM spm05_monitor WHERE monitor_id=?", (monitor_id,)).fetchone()
            if not row:
                raise KeyError(f"Không tìm thấy monitor '{monitor_id}'")
            cfg = json.loads(row["config_json"] or "{}")
            sched_cfg = self.service.config_store.get_section("scheduler_and_maintenance")["value"]
        eff_cad = cadence or cfg.get("cadence") or sched_cfg.get("default_cadence") or "D-1"
        periods = sp08_core.BusinessTimeResolver.generate_backfill_periods(start_date, end_date, cadence=eff_cad)
        results = [
            self.run_single_monitor(monitor_id, trigger_type="backfill", observed_for=p, force_rerun=True, actor_id=actor_id)
            for p in periods
        ]
        return {"monitor_id": monitor_id, "cadence": eff_cad, "periods_count": len(periods), "periods": periods, "results": results}

    def fill_history(self, monitor_id: str, *, actor_id: str) -> dict[str, Any]:
        """Đo bù các kỳ chưa có số để giám sát mới có ngay mức so sánh và xu hướng. Không mở sự cố, không gửi thông báo."""
        with self.service._lock:
            row = self.service.con.execute("SELECT * FROM spm05_monitor WHERE monitor_id=?", (monitor_id,)).fetchone()
            if not row:
                raise KeyError(f"Không tìm thấy monitor '{monitor_id}'")
            mon = dict(row)
            cfg = json.loads(mon["config_json"] or "{}")
            sched = self.service.config_store.get_section("scheduler_and_maintenance")["value"]
            series = series_key(mon, cfg)
            done = {r["observed_for"] for r in self.service.con.execute(
                "SELECT observed_for, details_json FROM sp07_scheduler_run WHERE monitor_id=? AND finished_at IS NOT NULL ORDER BY observed_for DESC LIMIT 200", (monitor_id,)).fetchall()
                if (json.loads(r["details_json"] or "{}").get("collected") or {}).get("series_key") == series}
        if sp12_col.resolve_dq_code({**mon, "config": cfg}) in NO_HISTORY_DQ or (cfg.get("cadence") or sched.get("default_cadence") or "D-1") != "D-1" or not cfg.get("conn_id"):
            return {"monitor_id": monitor_id, "periods": [], "results": [], "reason": "Dấu hiệu này đo trạng thái hiện tại nên không có số của các kỳ đã qua."}
        # kỳ đang đến hạn để lịch chạy đo, nếu không thì lỗi của kỳ này sẽ không mở sự cố
        due = sp08_core.BusinessTimeResolver.resolve_period(self.clock.now(), cadence="D-1", expected_arrival_hm=cfg.get("expected_arrival_hm") or sched.get("expected_arrival_hm") or "06:00")["observed_for"]
        end = datetime.strptime(due[:10], "%Y-%m-%d").date()
        periods = [p for p in ((end - timedelta(days=i)).isoformat() for i in range(FORECAST_WINDOW - 1, 0, -1)) if p not in done]
        results = [self.run_single_monitor(monitor_id, trigger_type="history", observed_for=p, force_rerun=True, actor_id=actor_id) for p in periods]
        ok = sum(1 for x in results if (x.get("evaluated") or {}).get("observed_value") is not None)
        with self.service._lock:
            self.service._audit(actor_id, "Scheduler", "monitor_history_filled", "monitor", monitor_id, mon["domain"], None, str(ok), f"Đo bù {ok}/{len(periods)} kỳ đã qua, không mở sự cố")
            self.service.con.commit()
        return {"monitor_id": monitor_id, "periods": periods, "measured": ok, "results": [{"observed_for": x.get("observed_for"), "status": x.get("status")} for x in results]}

    def run_cycle(self, *, trigger_type: str = "manual", observed_for: str | None = None, monitor_ids: list[str] | None = None, force_rerun: bool = False, actor_id: str = "sp08_scheduler", now_dt: datetime | None = None) -> dict[str, Any]:
        """Chạy 1 chu kỳ thu thập dưới khóa toàn cục (chống chạy trùng BUSY_409 — R-20)."""
        if not self._cycle_lock.acquire(blocking=False):
            return {"status": "BUSY_409", "status_code": 409, "error": "Một chu kỳ giám sát khác đang thực thi — từ chối chạy trùng (R-20)"}
        try:
            with self.service._lock:
                if monitor_ids:
                    targets = list(monitor_ids)
                else:
                    targets = [
                        r["monitor_id"]
                        for r in self.service.con.execute("SELECT monitor_id FROM spm05_monitor ORDER BY monitor_id").fetchall()
                    ]
            results = []
            for mid in targets:
                try:
                    results.append(
                        self.run_single_monitor(mid, trigger_type=trigger_type, observed_for=observed_for, force_rerun=force_rerun, actor_id=actor_id, now_dt=now_dt)
                    )
                except Exception as exc:
                    # ISSUE-02: lỗi ngoài dự kiến ở một giám sát không được dừng các giám sát còn lại
                    log.exception("Chu kỳ %s: giám sát %s lỗi", trigger_type, mid)
                    results.append({"monitor_id": mid, "status": "ERROR", "incident_id": None, "detail": f"{type(exc).__name__}: {str(exc)[:300]}"})
            drain = self.drain_outbox_and_sync_incidents(max_batch=20)
            return {
                "status": "OK",
                "status_code": 200,
                "trigger_type": trigger_type,
                "executed_count": len(results),
                "error_count": sum(1 for r in results if r.get("status") == "ERROR"),
                "results": results,
                "outbox_drain": drain,
            }
        finally:
            self._cycle_lock.release()

    def get_status(self, limit: int = 30) -> dict[str, Any]:
        with self.service._lock:
            rows = self.service.con.execute("SELECT * FROM sp07_scheduler_run ORDER BY started_at DESC LIMIT ?", (int(limit),)).fetchall()
            runs = []
            for r in rows:
                d = dict(r)
                d["details"] = json.loads(d.pop("details_json") or "{}")
                runs.append(d)
            cfg = self.service.config_store.get_section("scheduler_and_maintenance")["value"]
            return {
                "background_running": bool(self._bg_thread and self._bg_thread.is_alive()),
                "busy": self._cycle_lock.locked(),
                "config": cfg,
                "recent_runs": runs,
                "outbox_milestones": self.service.outbox.summary_milestones(),
            }
