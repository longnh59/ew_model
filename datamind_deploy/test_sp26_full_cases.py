"""DEC-79..81: lineage không mất khi đọc lỗi, giám sát tự có mốc so sánh, mẫu T02 đo đúng lỗi của nó."""
from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import unittest

import om_rest_iam_catalog as cat_mod
import sp12_dq_collectors as col
import test_sp22_flow_fixes as base

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy" / "demo_multi_storage"))

DAY, PREV = "2026-12-20", "2026-12-19"


class TestLineage(unittest.TestCase):
    def test_failed_read_keeps_previous_lineage_and_system_tables_are_skipped(self):
        class OM:
            asked, down = [], False

            def __getattr__(self, name):
                return lambda *a, **k: []

            def fetch_tables_raw(self, **k):
                return [{"id": str(i), "name": f.split(".")[-1], "fullyQualifiedName": f} for i, f in enumerate(("s.d.core.a", "s.d.information_schema.b"))]

            def _extract_tier(self, tags):
                return None

            def get_version(self):
                return "2.1.2"

            def fetch_lineage(self, fqn, **k):
                self.asked.append(fqn)
                if self.down:
                    raise OSError("timeout")
                return {"entity_fqn": fqn, "upstream": ["x"], "downstream": [], "edges": [], "nodes": []}

        om = OM()
        c = cat_mod.OpenMetadataRestIamCatalog(om)
        c.sync_all()
        self.assertEqual(om.asked, ["s.d.core.a"])
        om.down = True
        with self.assertLogs(cat_mod.log, "WARNING"):
            self.assertEqual(c.sync_all()["lineage_errors"], 1)
        self.assertEqual(c.lineage_by_fqn["s.d.core.a"]["upstream"], ["x"])


class TestTemplateMetrics(unittest.TestCase):
    def measure(self, dq, ddl, rows, metric, column="", **spec):
        with closing(sqlite3.connect(":memory:")) as con:
            con.execute(f"CREATE TABLE t ({ddl})")
            con.executemany(f"INSERT INTO t VALUES({','.join('?' * len(rows[0]))})", rows)
            got = col.collect_and_compute_dq_on_connection(con, dialect="sqlite", conn_id="c", dq_code=dq, table="t", column=column, metric=metric, observed_for=DAY, rule_spec=spec)
        ev = col.evaluate_dq_via_real_engine(monitor={"monitor_id": "M", "asset_fqn": "t", "alert_code": dq, "dq_code": dq, "tier": 3, "detector": "", "config": {"metric": metric, "rule_spec": spec}},
                                             collected=got, det_params={})
        return ev["status"]

    def test_each_metric_sees_its_own_fault_and_the_sibling_metric_does_not(self):
        base_ddl = "observed_for TEXT, k TEXT, v TEXT, updated_at TEXT"
        row = lambda d, k, v="x": (d, k, v, d + "T20:00:00")
        prev = [row(PREV, f"p{i}") for i in range(100)]
        cross = prev + [row(DAY, f"n{i}") for i in range(90)] + [row(DAY, f"p{i}") for i in range(10)]
        self.assertEqual(self.measure("DQ-04", base_ddl, cross, "duplicate_count", "k"), "PASS")
        self.assertEqual(self.measure("DQ-04", base_ddl, cross, "cross_partition_dup_count", "k"), "FAIL")
        self.assertEqual(self.measure("DQ-04", base_ddl, prev + [row(DAY, f"n{i}") for i in range(90)], "cross_partition_dup_count", "k"), "PASS")

        seg = [row(DAY, f"n{i}", "A" if i % 5 else "") for i in range(5)] + [("2026-12-20", "HN", "x", DAY)] * 80 + [("2026-12-20", "DN", None, DAY)] * 20
        spec = {"segment_col": "k", "expected_segments": ["HN", "DN"], "null_check_col": "v"}
        self.assertEqual(self.measure("DQ-14", base_ddl, seg, "segment_row_count", **spec), "PASS")
        self.assertEqual(self.measure("DQ-14", base_ddl, seg, "segment_null_rate", **spec), "FAIL")

        cats = [row(DAY, "A")] * 70 + [row(DAY, "LA")] * 30
        dist = {"baseline_dist": {"A": 1.0}}
        self.assertEqual(self.measure("DQ-08", base_ddl, cats, "category_distribution", "k", **dist), "WARN")
        self.assertEqual(self.measure("DQ-08", base_ddl, cats, "cardinality_count", "k", **dist), "FAIL")

        jobs = "collected_at TEXT, observed_for TEXT, loaded_rows REAL, rate_per_second REAL, expected_total REAL, batch_started_at TEXT, completed INT, job_status TEXT, watermark_ts TEXT, updated_at TEXT"
        point = lambda h, rate, done, s: (f"{DAY}T0{h}:00:00", DAY, h * 100, rate, 300, f"{DAY}T00:00:00", done, s, DAY, DAY)
        for last, want in ((point(3, 1, 1, "SUCCESS"), "PASS"), (point(2, 0, 0, "RUNNING"), "FAIL"), (point(2, 1, 0, "FAILED"), "FAIL")):
            self.assertEqual(self.measure("DQ-10", jobs, [point(1, 1, 0, "RUNNING"), last], "job_status"), want, last)

        kids = [row(DAY, "a")] * 40 + [row(DAY, "b")]
        fk = {"fk_col": "k", "dim_table": "t", "dim_pk_col": "k"}
        self.assertEqual(self.measure("DQ-07", base_ddl, kids, "cardinality_violation_rate", **fk), "PASS")
        self.assertEqual(self.measure("DQ-07", base_ddl, kids, "cardinality_violation_rate", max_children_per_parent=10, **fk), "FAIL")

        cond = {"rule_type": "conditional_required", "when_col": "k", "when_value": "a", "require_col": "v"}
        self.assertEqual(self.measure("DQ-05", base_ddl, [row(DAY, "a", None)] * 40, "multi_col_fail_rate", **cond), "FAIL")


class TestBaseline(base._Base):
    def test_schema_and_distribution_monitors_get_a_baseline_when_saved(self):
        def spec():
            return json.loads(self.svc.con.execute("SELECT config_json FROM spm05_monitor WHERE monitor_id='MON-T'").fetchone()[0])["rule_spec"]
        self.assertEqual(self.svc.save_monitor(base.ADMIN, self.monitor("DQ-09", column_name=""))["status_code"], 201)
        self.assertEqual(set(spec()["baseline_schema"]), {"observed_for", "ma", "updated_at"})
        with closing(sqlite3.connect(self.src)) as c, c:
            c.execute("ALTER TABLE don_hang ADD COLUMN them TEXT")
        kept = spec()
        self.svc.save_monitor(base.ADMIN, self.monitor("DQ-09", column_name="", rule_spec=kept))
        self.assertNotIn("them", spec()["baseline_schema"], "sửa giám sát không được tự đổi mốc")
        self.svc.save_monitor(base.ADMIN, self.monitor("DQ-09", column_name="", rule_spec={**kept, "reset_baseline": "true"}))
        self.assertIn("them", spec()["baseline_schema"])
        self.assertNotIn("reset_baseline", spec())
        r = self.svc.save_monitor(base.ADMIN, {**self.monitor("DQ-08"), "monitor_id": "MON-D"})
        self.assertEqual(r["status_code"], 201, r)


class TestCasePack(unittest.TestCase):
    def test_every_template_has_a_case_and_lineage_points_to_known_tables(self):
        import sp26_full_cases as pack
        doc = (Path(__file__).resolve().parents[1] / "dq_ew/config/dq_scenario_catalog.json").read_text("utf-8")
        codes = {t["alert_code"] for t in json.loads(doc)["templates"]}
        self.assertEqual({c["code"] for c in pack.CASES}, codes)
        names = set(pack.TABLES) | set(pack.DIMS)
        self.assertEqual({s for _, _, src in pack.TABLES.values() for s in src} - names, set())
        self.assertEqual({c["table"] for c in pack.CASES} - names, set())


if __name__ == "__main__":
    unittest.main()
