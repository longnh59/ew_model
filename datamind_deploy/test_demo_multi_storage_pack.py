"""Tests for the isolated Multi-Storage DEV Demo Pack (deploy/demo_multi_storage/)."""
from __future__ import annotations

from contextlib import closing, redirect_stdout
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PACK_DIR = ROOT / "deploy" / "demo_multi_storage"
for _p in (str(ROOT / "dq_ew"), str(HERE), str(PACK_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import catalog_spec as spec
import ingest_and_enrich_om as om_pub
import seed_all_sources as seeder
import sync_to_ew as ew_sync


class TestDemoMultiStoragePack(unittest.TestCase):
    def test_01_catalog_spec_completeness_and_governance(self):
        total_entities = (
            len(spec.POSTGRES_TABLES)
            + len(spec.MYSQL_TABLES)
            + len(spec.CLICKHOUSE_TABLES)
            + len(spec.MINIO_CONTAINERS)
            + len(spec.SQLITE_TABLES)
        )
        self.assertGreaterEqual(total_entities, 28)
        self.assertEqual(len(spec.DOMAINS), 4)
        self.assertEqual(len(spec.TEAMS), 4)
        self.assertGreaterEqual(len(spec.USERS), 6)
        self.assertGreaterEqual(len(spec.LINEAGE_EDGES), 18)
        self.assertGreaterEqual(len(spec.DQ_ANOMALY_CATALOG), 10)

        # Core banking tables have >= 12 columns
        for tname in ("raw_customer_kyc", "raw_account_master", "raw_payment_txn", "raw_loan_repayment"):
            t = next(x for x in spec.POSTGRES_TABLES if x["name"] == tname)
            self.assertGreaterEqual(len(t["columns"]), 12, tname)

        # OM 2.1.2 requires dataLength > 0 on CHAR/VARCHAR/BINARY/VARBINARY columns
        for group in (spec.POSTGRES_TABLES, spec.MYSQL_TABLES, spec.CLICKHOUSE_TABLES, spec.MINIO_CONTAINERS):
            for ent in group:
                for col in ent["columns"]:
                    if str(col.get("dataType", "")).upper() in ("CHAR", "VARCHAR", "BINARY", "VARBINARY"):
                        dl = col.get("dataLength")
                        self.assertIsInstance(dl, int, f"{ent['name']}.{col['name']} missing int dataLength")
                        self.assertGreater(dl, 0, f"{ent['name']}.{col['name']} invalid dataLength={dl}")

        # Governance edge cases: ownerless + inactive owner
        ownerless = [t["name"] for t in spec.POSTGRES_TABLES if not t["owners"]]
        self.assertIn("raw_loan_repayment", ownerless)
        inactive_users = {u["name"] for u in spec.USERS if not u.get("active", True)}
        self.assertTrue(inactive_users)
        inactive_owned = [t["name"] for t in spec.CLICKHOUSE_TABLES if set(t["owners"]) & inactive_users]
        self.assertIn("raw_api_gateway_logs", inactive_owned)

        # Cross-storage lineage spans all 4 OM services
        joined = " ".join(e["from"] + " " + e["to"] for e in spec.LINEAGE_EDGES)
        for svc in (spec.PG_SERVICE, spec.MYSQL_SERVICE, spec.CH_SERVICE, spec.MINIO_SERVICE):
            self.assertIn(svc, joined, f"Missing lineage coverage for {svc}")

    def test_02_sqlite_90d_seed_with_real_anomalies(self):
        with tempfile.TemporaryDirectory(prefix="demo_sqlite_") as tmp:
            rc = seeder.main([
                "--days", "90",
                "--end-date", "2026-12-29",
                "--seed", "20261229",
                "--only", "sqlite",
                "--sqlite-dir", tmp,
            ])
            self.assertEqual(rc, 0)
            db_path = Path(tmp) / spec.SQLITE_FILENAME
            self.assertTrue(db_path.is_file())
            with closing(sqlite3.connect(str(db_path))) as con:
                tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                self.assertTrue({"gl_daily_settlement", "nostro_recon_daily", "fee_revenue_audit", "treasury_fx_rates"} <= tables)
                day_cnt = con.execute("SELECT COUNT(DISTINCT observed_for) FROM nostro_recon_daily").fetchone()[0]
                self.assertEqual(day_cnt, 90)
                d0_status, d0_diff = con.execute(
                    "SELECT recon_status, diff_amount FROM nostro_recon_daily WHERE observed_for='2026-12-29'"
                ).fetchone()
                self.assertEqual(d0_status, "MISMATCH")
                self.assertGreater(abs(d0_diff), 1000.0)
                d0_fx = con.execute(
                    "SELECT mid_rate FROM treasury_fx_rates WHERE observed_for='2026-12-29' AND pair='USD/VND'"
                ).fetchone()[0]
                self.assertGreater(d0_fx, 30000.0)

    def test_03_all_scripts_dry_run_make_zero_network_calls(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("Network call forbidden in dry-run")):
            for mod, extra_args in (
                (seeder, ["--days", "90", "--dry-run"]),
                (om_pub, ["--dry-run", "--register-pipelines"]),
                (ew_sync, ["--dry-run"]),
            ):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = mod.main(extra_args)
                self.assertEqual(rc, 0, mod.__name__)
                data = json.loads(buf.getvalue())
                self.assertTrue(data.get("dry_run"), f"{mod.__name__} missing dry_run=True")
                if "network_calls_made" in data:
                    self.assertEqual(data["network_calls_made"], 0)

    def test_04_ew_connections_use_password_env_and_readonly(self):
        conns = ew_sync.build_ew_connections()
        self.assertEqual(len(conns), 4)
        self.assertEqual({c["db_type"] for c in conns}, {"postgresql", "mysql_singlestore", "clickhouse", "sqlite"})
        for c in conns:
            self.assertTrue(c["read_only"])
            self.assertNotIn("password", c)
            self.assertNotIn("dsn", c)
            if c["db_type"] != "sqlite":
                self.assertTrue(c.get("password_env", "").startswith("DEMO_"))

    def test_05_compose_and_hygiene_localhost_only(self):
        compose_txt = (PACK_DIR / "docker-compose.yml").read_text(encoding="utf-8")
        # Every published port must bind strictly to 127.0.0.1
        for line in compose_txt.splitlines():
            s = line.strip()
            if s.startswith('- "') and ":" in s and any(ch.isdigit() for ch in s):
                if s.endswith('"') and ("5432" in s or "3306" in s or "8123" in s or "9000" in s or "9001" in s):
                    self.assertIn("127.0.0.1:", s, f"Port must bind to localhost only: {s}")
        self.assertTrue((PACK_DIR / "Dockerfile.seeder").is_file())
        self.assertTrue((PACK_DIR / "Dockerfile.ew-multidb").is_file())
        self.assertTrue((PACK_DIR / "compose.ew-multidb.yml").is_file())
        self.assertTrue((PACK_DIR / "run_demo_setup.sh").is_file())
        self.assertTrue((PACK_DIR / "README.md").is_file())

        # Ensure dry_run plan matches catalog counts
        plan = om_pub.build_dry_run_plan(register_pipelines=True)
        self.assertEqual(plan["tables_total"], 28)
        self.assertEqual(plan["containers_total"], 3)

    def test_06_starter_monitors_pass_ew_rule_validation(self):
        import operator_summary as op
        import sp12_dq_collectors as sp12

        tpls = {t["alert_code"]: t for t in op.load_scenario_catalog()["templates"]}
        for m in spec.STARTER_MONITORS:
            self.assertIn(m["alert_code"], tpls, m["monitor_id"])
            dq_code = tpls[m["alert_code"]]["dq_dimension"]
            sp12.validate_structured_rule_spec(dq_code, m.get("rule_spec"))


if __name__ == "__main__":
    unittest.main()
