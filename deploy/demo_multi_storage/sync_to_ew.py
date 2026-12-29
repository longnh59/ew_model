"""Sync OpenMetadata 2.1.2 catalog -> EW Model & register 4 live read-only DB connections.

Steps:
1. Mint short-lived HS256 OIDC admin JWT from DQ_OIDC_* env vars (never printed or logged).
2. POST /api/v2/openmetadata/sync to pull all 4 services, tables, domains, users, teams & lineage.
3. POST /api/v2/config/databases for PostgreSQL, MySQL, ClickHouse & SQLite (using password_env, zero plaintext secrets).
4. POST /api/v2/config/databases/{id}/test with live_access=true on each connection.
5. Create starter DQ monitors across all 4 engines and trigger initial evaluations on observed_for (default: today VN).

Supports --dry-run (zero network calls).
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import ssl
import sys
import time
from typing import Any
import urllib.error
import urllib.request
import uuid

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import catalog_spec as spec

TZ_VN = timezone(timedelta(hours=7))


def _b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _mint_admin_jwt() -> str:
    secret = os.environ["DQ_OIDC_HS256_SECRET"]
    issuer = os.environ["DQ_OIDC_ISSUER"]
    audience = os.environ["DQ_OIDC_AUDIENCE"]
    email = os.environ.get("EW_ADMIN_EMAIL", "admin@open-metadata.org")
    now = int(time.time())
    hdr = _b64u(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    pld = _b64u(json.dumps({
        "iss": issuer, "aud": audience, "sub": email, "email": email,
        "preferred_username": email.split("@")[0],
        "iat": now, "exp": now + 1800, "jti": str(uuid.uuid4()),
    }, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = _b64u(hmac.new(secret.encode("utf-8"), f"{hdr}.{pld}".encode("ascii"), hashlib.sha256).digest())
    return f"{hdr}.{pld}.{sig}"


def build_ew_connections() -> list[dict[str, Any]]:
    """Build 4 read-only EW database connection payloads (strictly password_env, zero plaintext passwords)."""
    sqlite_mount = os.environ.get("EW_SQLITE_CONTAINER_PATH", f"/var/lib/ew_model/demo_sqlite/{spec.SQLITE_FILENAME}")
    return [
        {
            "conn_id": spec.PG_SERVICE,
            "name": "Demo Bank DWH (PostgreSQL 16)",
            "db_type": "postgresql",
            "host": os.environ.get("DEMO_PG_HOST", "demo_bank_pg"),
            "port": int(os.environ.get("DEMO_PG_PORT", "5432")),
            "database": os.environ.get("DEMO_PG_DB", "bank_dwh"),
            "schema": "raw",
            "username": os.environ.get("DEMO_PG_RO_USER", "dwh_ro"),
            "password_env": "DEMO_PG_RO_PASS",
            "max_concurrency": 2,
            "query_timeout_s": 10.0,
            "row_limit": 50000,
            "read_only": True,
        },
        {
            "conn_id": spec.MYSQL_SERVICE,
            "name": "Demo Ecommerce OLTP (MySQL 8.4)",
            "db_type": "mysql_singlestore",
            "host": os.environ.get("DEMO_MYSQL_HOST", "demo_ecom_mysql"),
            "port": int(os.environ.get("DEMO_MYSQL_PORT", "3306")),
            "database": "ecom_oltp",
            "schema": "ecom_oltp",
            "username": os.environ.get("DEMO_MYSQL_RO_USER", "ecom_ro"),
            "password_env": "DEMO_MYSQL_RO_PASS",
            "max_concurrency": 2,
            "query_timeout_s": 10.0,
            "row_limit": 50000,
            "read_only": True,
        },
        {
            "conn_id": spec.CH_SERVICE,
            "name": "Demo Telemetry OLAP (ClickHouse 24.8)",
            "db_type": "clickhouse",
            "host": os.environ.get("DEMO_CH_HOST", "demo_telemetry_ch"),
            "port": int(os.environ.get("DEMO_CH_PORT", "8123")),
            "database": os.environ.get("DEMO_CH_DB", "analytics_olap"),
            "schema": os.environ.get("DEMO_CH_DB", "analytics_olap"),
            "username": os.environ.get("DEMO_CH_RO_USER", "ch_ro"),
            "password_env": "DEMO_CH_RO_PASS",
            "max_concurrency": 2,
            "query_timeout_s": 10.0,
            "row_limit": 50000,
            "read_only": True,
        },
        {
            "conn_id": spec.SQLITE_CONN_ID,
            "name": "Demo Finance Lake (SQLite Read-Only)",
            "db_type": "sqlite",
            "path": sqlite_mount,
            "schema": "main",
            "max_concurrency": 2,
            "query_timeout_s": 5.0,
            "row_limit": 50000,
            "read_only": True,
        },
    ]


class EWClient:
    def __init__(self, base_url: str, token: str, timeout_s: float = 30.0) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self.token = token
        self.timeout_s = timeout_s
        cafile = os.environ.get("SSL_CERT_FILE") or None
        self.ssl_ctx = ssl.create_default_context(cafile=cafile) if self.base_url.startswith("https://") else None

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        url = f"{self.base_url}{path}"
        headers = {"Accept": "application/json", "Authorization": f"Bearer {self.token}"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s, context=self.ssl_ctx) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            code = exc.code
            exc.close()
            try:
                return code, json.loads(raw)
            except Exception:
                return code, {"error": raw[:300]}


def run_sync(*, observed_for: str, run_monitors: bool = True) -> dict[str, Any]:
    ew_url = os.environ.get("EW_API_URL", "http://web:8766")
    client = EWClient(ew_url, _mint_admin_jwt())

    # 1. Sync OpenMetadata -> EW
    sc_sync, res_sync = client.call("POST", "/api/v2/openmetadata/sync", {"force": True})

    # 2. Register & live-test 4 read-only connections
    conn_results: list[dict[str, Any]] = []
    for conn in build_ew_connections():
        sc_u, res_u = client.call("POST", "/api/v2/config/databases", conn)
        sc_t, res_t = client.call("POST", f"/api/v2/config/databases/{conn['conn_id']}/test", {"live_access": True})
        conn_results.append({
            "conn_id": conn["conn_id"],
            "db_type": conn["db_type"],
            "upsert_http": sc_u,
            "test_http": sc_t,
            "test_ok": bool(res_t.get("ok")),
            "verification_status": res_t.get("verification_status"),
            "message": res_t.get("message") or res_t.get("error") or res_u.get("error"),
        })

    # 3. Create starter monitors & optionally run initial evaluations
    mon_results: list[dict[str, Any]] = []
    for m in spec.STARTER_MONITORS:
        sc_m, res_m = client.call("POST", "/api/v2/monitors", m)
        entry: dict[str, Any] = {
            "monitor_id": m["monitor_id"],
            "save_http": sc_m,
            "error": res_m.get("error") if sc_m >= 400 else None,
        }
        if run_monitors and sc_m in (200, 201):
            sc_r, res_r = client.call(
                "POST",
                f"/api/v2/monitors/{m['monitor_id']}/run",
                {"observed_for": observed_for, "force_rerun": True},
            )
            entry["run_http"] = sc_r
            entry["run_status"] = (res_r.get("run") or {}).get("status") or res_r.get("status")
        mon_results.append(entry)

    return {
        "observed_for": observed_for,
        "om_sync_http": sc_sync,
        "om_sync": res_sync.get("sync"),
        "connections": conn_results,
        "monitors": mon_results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync OpenMetadata 2.1.2 into EW Model and configure live monitors")
    parser.add_argument("--observed-for", default="")
    parser.add_argument("--skip-runs", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    obs = args.observed_for or datetime.now(TZ_VN).date().isoformat()
    if args.dry_run:
        conns = build_ew_connections()
        print(json.dumps({
            "dry_run": True,
            "network_calls_made": 0,
            "observed_for": obs,
            "connections": conns,
            "monitors_count": len(spec.STARTER_MONITORS),
            "run_monitors": not args.skip_runs,
        }, ensure_ascii=False, indent=2))
        return 0

    print(json.dumps(run_sync(observed_for=obs, run_monitors=not args.skip_runs), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
