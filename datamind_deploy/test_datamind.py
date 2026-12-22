"""Kiểm thử tự động bộ tích hợp Datamind (không cần cụm K8s/Postgres thật):
- Kiểm tra cú pháp DDL PostgreSQL trong pg_store.py
- Kiểm tra OpenMetadataAdapter với mock HTTP server cục bộ (đọc bảng, Tier, PII untagged, lineage, sync vào config.db)
- Kiểm tra notifiers.py với mock Webhook HTTP server + cổng chặn P1 (check_table_blocked)
- Kiểm tra cú pháp Python của cả 3 Airflow DAGs và sự tồn tại các file K8s YAML
"""
import ast
import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dq_ew"))
sys.path.insert(0, str(ROOT / "live_lab"))
sys.path.insert(0, str(ROOT / "datamind_deploy"))

import config_store
import engine
import notifiers
import om_bootstrap
import openmetadata_adapter
import pg_store


class _MockServer(BaseHTTPRequestHandler):
    received_webhooks = []
    om_writes = []
    table_overrides = {}
    deleted_fqns = set()
    created_cls = False
    created_tags = set()
    created_props = set()

    def log_message(self, fmt, *args):
        pass

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _rich_tables(self):
        t1_period_tag = _MockServer.table_overrides.get("dwh.public.fct_chitra_ngay_period", "ngay_du_lieu")
        t1 = {
            "id": "tbl-1",
            "name": "fct_chitra_ngay",
            "fullyQualifiedName": "dwh.public.fct_chitra_ngay",
            "version": "1.2",
            "service": {"name": "pg_dwh"},
            "databaseSchema": {"name": "public"},
            "owners": [{"name": "owner_mart"}],
            "tags": [{"tagFQN": "Tier.Tier1"}],
            "extension": {
                "dq_scan_mode": "incremental",
                "dq_period_grain": "day",
                "dq_period_format": "YYYY-MM-DD",
                "dq_expected_cadence": "0 2 * * *",
                "dq_deadline": "05:00+1d",
                "dq_settle_window_min": 30,
                "dq_expected_segments": {"fullyQualifiedName": "dwh.public.dim_tinh"},
                "dq_c_downstream_user": 3,
                "dq_c_data_type": 2,
                "dq_regulator": 0,
                "dq_core": 1,
            },
            "tableConstraints": [{"constraintType": "PRIMARY_KEY", "columns": ["id_ct"]}],
            "columns": [
                {"name": "id_ct", "dataType": "VARCHAR", "tags": [{"tagFQN": "DQ.Key"}, {"tagFQN": "DQ.Required"}]},
                {"name": t1_period_tag, "dataType": "DATE", "tags": [{"tagFQN": "DQ.Period"}]},
                {"name": "thoigian_gd", "dataType": "TIMESTAMP", "tags": [{"tagFQN": "DQ.EventTime"}]},
                {"name": "ma_tinh", "dataType": "VARCHAR", "tags": [{"tagFQN": "DQ.Segment"}]},
                {"name": "so_dinh_danh", "dataType": "VARCHAR", "tags": []},
                {"name": "ho_ten", "dataType": "VARCHAR", "tags": [{"tagFQN": "PII.Sensitive"}]},
                {"name": "so_tien", "dataType": "DECIMAL", "tags": [{"tagFQN": "DQ.Numeric"}]},
                {"name": "loai_ct", "dataType": "VARCHAR", "tags": [{"tagFQN": "DQ.Category"}]},
            ],
        }
        t2 = {
            "id": "tbl-2",
            "name": "dim_tinh",
            "fullyQualifiedName": "dwh.public.dim_tinh",
            "version": "1.0",
            "service": {"name": "pg_dwh"},
            "databaseSchema": {"name": "public"},
            "owners": [{"name": "owner_dm"}],
            "tags": [{"tagFQN": "Tier.Tier2"}],
            "extension": {"dq_scan_mode": "metadata_only"},
            "columns": [
                {"name": "ma_tinh", "dataType": "VARCHAR", "tags": [{"tagFQN": "DQ.SegmentRef"}]},
            ],
        }
        t3 = {
            "id": "tbl-3",
            "name": "rpt_tonghop_tinh_ngay",
            "fullyQualifiedName": "dwh.public.rpt_tonghop_tinh_ngay",
            "version": "1.1",
            "service": {"name": "pg_dwh"},
            "databaseSchema": {"name": "public"},
            "owners": [{"name": "owner_bi"}],
            "tags": [{"tagFQN": "Tier.Tier1"}],
            "extension": {"dq_scan_mode": "metadata_only"},
            "columns": [{"name": "ngay_du_lieu", "dataType": "DATE", "tags": []}],
        }
        return [t for t in (t1, t2, t3) if t["fullyQualifiedName"] not in _MockServer.deleted_fqns]

    def do_GET(self):
        import urllib.parse as up
        u = up.urlparse(self.path)
        qs = up.parse_qs(u.query)
        if u.path == "/api/v1/tables":
            all_tbls = self._rich_tables()
            after = qs.get("after", [""])[0]
            if not after:
                page1 = all_tbls[:2]
                nxt = "p2" if len(all_tbls) > 2 else None
                return self._json(200, {"data": page1, "paging": {"after": nxt} if nxt else {}})
            return self._json(200, {"data": all_tbls[2:], "paging": {}})
        if u.path.startswith("/api/v1/tables/name/"):
            fqn = up.unquote(u.path[len("/api/v1/tables/name/"):])
            match = next((t for t in self._rich_tables() if t["fullyQualifiedName"] == fqn), None)
            if not match:
                return self._json(404, {"error": "not found"})
            return self._json(200, match)
        if u.path.startswith("/api/v1/lineage/table/name/"):
            fqn = up.unquote(u.path[len("/api/v1/lineage/table/name/"):])
            if fqn == "dwh.public.fct_chitra_ngay":
                return self._json(200, {
                    "entity": {"id": "tbl-1", "name": "fct_chitra_ngay", "fullyQualifiedName": fqn},
                    "nodes": [
                        {"id": "tbl-0", "name": "core_chitiet_chitra", "fullyQualifiedName": "dwh.public.core_chitiet_chitra", "entityType": "table"},
                        {"id": "tbl-dm", "name": "dm_tinh", "fullyQualifiedName": "dwh.public.dm_tinh", "entityType": "table"},
                        {"id": "pipe-1", "name": "nap_fct_chitra", "fullyQualifiedName": "airflow.nap_fct_chitra", "entityType": "pipeline"},
                    ],
                    "upstreamEdges": [
                        {"fromEntity": "tbl-0", "toEntity": "tbl-1"},
                        {"fromEntity": "tbl-dm", "toEntity": "tbl-1"},
                        {"fromEntity": "pipe-1", "toEntity": "tbl-1"},
                    ],
                })
            return self._json(200, {"entity": {"id": "tbl-x", "name": fqn}, "nodes": [], "upstreamEdges": []})
        if u.path == "/api/v1/dataQuality/testCases":
            link = qs.get("entityLink", [""])[0]
            if "fct_chitra_ngay" in link:
                return self._json(200, {
                    "data": [
                        {
                            "name": "tc_cccd_regex",
                            "entityLink": "<#E::table::dwh.public.fct_chitra_ngay::columns::so_dinh_danh>",
                            "testDefinition": {"name": "columnValuesToMatchRegex"},
                            "parameterValues": [{"name": "regex", "value": "^[0-9]{12}$"}],
                        },
                        {
                            "name": "tc_recon_chitra",
                            "entityLink": "<#E::table::dwh.public.fct_chitra_ngay>",
                            "testDefinition": {"name": "tableReconCheck"},
                            "parameterValues": [
                                {"name": "source_table", "value": "core_chitiet_chitra"},
                                {"name": "source_expr", "value": "SUM(so_tien)"},
                                {"name": "target_expr", "value": "SUM(so_tien)"},
                                {"name": "tolerance", "value": "0.005"},
                            ],
                        },
                    ],
                    "paging": {},
                })
            return self._json(200, {"data": [], "paging": {}})
        if u.path == "/api/v1/classifications/name/DQ":
            if _MockServer.created_cls:
                return self._json(200, {"id": "cls-dq", "name": "DQ"})
            return self._json(404, {"error": "not found"})
        if u.path == "/api/v1/tags":
            data = [{"name": n.split(".")[1], "fullyQualifiedName": n} for n in sorted(_MockServer.created_tags)]
            return self._json(200, {"data": data, "paging": {}})
        if u.path == "/api/v1/metadata/types":
            return self._json(200, {
                "data": [
                    {"id": "type-str", "name": "string"},
                    {"id": "type-int", "name": "integer"},
                    {"id": "type-enum", "name": "enum"},
                    {"id": "type-er", "name": "entityReference"},
                ],
                "paging": {},
            })
        if u.path == "/api/v1/metadata/types/name/table":
            cps = [{"name": n} for n in sorted(_MockServer.created_props)]
            return self._json(200, {"id": "type-table", "name": "table", "customProperties": cps})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        if self.path == "/webhook":
            _MockServer.received_webhooks.append(payload)
            return self._json(200, {"ok": True})
        if self.path == "/api/v1/classifications":
            _MockServer.om_writes.append(("POST", self.path, payload))
            _MockServer.created_cls = True
            return self._json(201, {"id": "cls-dq", "name": payload["name"]})
        if self.path == "/api/v1/tags":
            _MockServer.om_writes.append(("POST", self.path, payload))
            _MockServer.created_tags.add(f"{payload['classification']}.{payload['name']}")
            return self._json(201, {"fullyQualifiedName": f"{payload['classification']}.{payload['name']}"})
        self._json(404, {"error": "not found"})

    def do_PUT(self):
        n = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        _MockServer.om_writes.append(("PUT", self.path, payload))
        if self.path.startswith("/api/v1/metadata/types/"):
            _MockServer.created_props.add(payload["name"])
            return self._json(200, {"ok": True})
        if self.path == "/api/v1/dataQuality/testCases":
            if not all(payload.get(k) for k in ("name", "testDefinition", "entityLink")):
                return self._json(400, {"error": "Thiếu trường TestCase"})
            return self._json(200, {"ok": True, "entityLink": payload.get("entityLink")})
        self._json(404, {"error": "not found"})


class OfflineContractTests(unittest.TestCase):
    def setUp(self):
        from unittest.mock import Mock
        self.adapter = openmetadata_adapter.OpenMetadataAdapter(base_url="", jwt_token="")
        self.adapter._req = Mock()
        self.spec = dict(monitor_id="EW01", asset_fqn="svc.db.sales.orders",
                         test_definition_fqn="fixtureDefinition")

    def test_case_payload(self):
        self.adapter.create_or_update_monitor(self.spec)
        method, path, body = self.adapter._req.call_args.args
        self.assertEqual((method, path), ("PUT", "/dataQuality/testCases"))
        self.assertEqual(body["testDefinition"], "fixtureDefinition")
        self.assertEqual(body["entityLink"], "<#E::table::svc.db.sales.orders>")
        self.assertEqual(body["name"], "EW01")

    def test_invalid_case_never_sent(self):
        for delta in [dict(asset_fqn=None, table_name="orders"), dict(asset_fqn="orders"),
                      dict(test_definition_fqn=" "), dict(monitor_id=None)]:
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                self.adapter.create_or_update_monitor({**self.spec, **delta})
        self.adapter._req.assert_not_called()

    def test_owners_and_same_short_name(self):
        refs = [dict(id="1", type="team", name="Ops"), dict(id="2", type="user", name="Lan")]
        self.adapter.fetch_tables_raw = lambda **kw: [
            dict(name="orders", fullyQualifiedName="svc.db." + schema + ".orders",
                 owners=owners, columns=[], tags=[])
            for schema, owners in [("sales", refs), ("archive", [])]]
        first, second = self.adapter.fetch_tables_metadata()
        self.assertEqual(first["owner_refs"], refs)
        self.assertEqual(second["owner_refs"], [])
        self.assertNotEqual(first["fqn"], second["fqn"])

    def test_result_preview(self):
        for status in ("Failed", "Success"):
            method, path, body = openmetadata_adapter.preview_test_result(
                "svc.db.sales.orders.EW/01", 1800000000000, status, {"observed": 0})
            self.assertEqual(method, "POST")
            self.assertEqual(path, "/dataQuality/testCases/testCaseResults/svc.db.sales.orders.EW%2F01")
            self.assertEqual(body, dict(timestamp=1800000000000, testCaseStatus=status,
                                        testResultValue=[dict(name="observed", value="0")]))

    def test_no_implicit_success(self):
        for status in ("WARN", "SKIP", "SHADOW", "UNKNOWN", None):
            with self.subTest(status=status), self.assertRaises(ValueError):
                openmetadata_adapter.preview_test_result("a.b.c.d.e", 1800000000000, status,
                                                         {"observed": 1})

    def test_invalid_result(self):
        for values in [{}, {"email": 1}, {"observed": "raw"}, {"observed": True},
                       {"expected": float("nan")}, {"threshold": float("inf")}]:
            with self.subTest(values=values), self.assertRaises(ValueError):
                openmetadata_adapter.preview_test_result("a.b.c.d.e", 1800000000000, "Failed", values)
        with self.assertRaises(ValueError):
            openmetadata_adapter.preview_test_result("a.b.c.d.e", 1800000000, "Failed", {"observed": 1})


class DatamindIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), _MockServer)
        cls.port = cls.srv.server_address[1]
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def test_pg_ddl_completeness(self):
        ddl = pg_store.POSTGRES_DDL
        for token in (
            "CREATE SCHEMA IF NOT EXISTS config",
            "CREATE SCHEMA IF NOT EXISTS metrics",
            "config.cfg_defaults", "config.cfg_tables", "config.cfg_assets", "connection_id",
            "config.cfg_monitors", "config.cfg_holidays", "config.cfg_schedules", "config.cfg_audit_log",
            "metrics.metric_point", "metrics.result", "metrics.incident",
            "metrics.incident_event", "metrics.notification",
        ):
            self.assertIn(token, ddl)

    def test_openmetadata_adapter_sync(self):
        _MockServer.deleted_fqns.clear()
        _MockServer.table_overrides.clear()
        adp = openmetadata_adapter.OpenMetadataAdapter(
            base_url=f"http://127.0.0.1:{self.port}", jwt_token="mock-jwt"
        )
        with tempfile.TemporaryDirectory() as td:
            cfg_dir = Path(td) / "cfg"
            cfg_dir.mkdir()
            for fname in ("defaults.json", "policy.json", "tables.csv", "monitors.csv", "holidays.csv"):
                (cfg_dir / fname).write_text((ROOT / "live_lab" / "config" / fname).read_text("utf-8"), "utf-8")
            store = config_store.ConfigStore(Path(td) / "config.db", cfg_dir)
            res = adp.sync_to_config_store(store)
            # CON-08: Đọc đủ 3 bảng qua 2 trang phân trang
            self.assertEqual(res["synced_tables"], 3)
            t = res["tables"][0]
            self.assertEqual(t["table_name"], "fct_chitra_ngay")
            self.assertEqual(t["tier_override"], "1")
            self.assertEqual(t["pii_untagged_count"], 1)
            tbl_row = next(x for x in store.list_tables() if x["table_name"] == "fct_chitra_ngay")
            self.assertEqual(tbl_row["upstream"], "dwh.public.core_chitiet_chitra|dwh.public.dm_tinh")
            # CON-05: Không suy diễn regulator = 1 từ Tier 1; đọc đúng giá trị custom property (0)
            self.assertEqual(tbl_row["regulator"], 0)
            self.assertEqual(tbl_row["core"], 1)
            # entityLink dùng FQN
            put_tc = adp.create_or_update_monitor({
                "monitor_id": "M1",
                "test_definition_fqn": "fixtureDefinition",
                "table_name": "fct_chitra_ngay",
                "asset_fqn": "dwh.public.fct_chitra_ngay",
            })
            self.assertEqual(put_tc["entityLink"], "<#E::table::dwh.public.fct_chitra_ngay>")
            store.con.close()

    def test_openmetadata_asset_spec_sync_and_webhook(self):
        _MockServer.deleted_fqns.clear()
        _MockServer.table_overrides.clear()
        adp = openmetadata_adapter.OpenMetadataAdapter(
            base_url=f"http://127.0.0.1:{self.port}", jwt_token="mock-jwt"
        )
        om_src = openmetadata_adapter.OpenMetadataAssetSpecSource(adp, service_conn_map={"pg_dwh": "conn_pg_dwh"})
        with tempfile.TemporaryDirectory() as td:
            cfg_dir = Path(td) / "cfg"
            cfg_dir.mkdir()
            for fname in ("defaults.json", "policy.json", "tables.csv", "monitors.csv", "holidays.csv"):
                (cfg_dir / fname).write_text((ROOT / "live_lab" / "config" / fname).read_text("utf-8"), "utf-8")
            store = config_store.ConfigStore(Path(td) / "config.db", cfg_dir)
            try:
                syncer = openmetadata_adapter.OpenMetadataAssetSync(om_src, store)
                summary = syncer.sync_full()
                self.assertEqual(summary["synced"], 3)

                ast_rec = store.get_asset("dwh.public.fct_chitra_ngay")
                self.assertTrue(ast_rec["valid"], ast_rec["errors"])
                sp = ast_rec["spec"]
                self.assertEqual(sp["connection_id"], "conn_pg_dwh")
                self.assertEqual(sp["period"]["column"], "ngay_du_lieu")
                self.assertEqual(sp["period"]["grain"], "day")
                self.assertEqual(sp["segment_columns"][0]["expected"]["column"], "ma_tinh")
                self.assertEqual(sp["load_jobs"][0]["dag_id"], "nap_fct_chitra")
                self.assertEqual(sp["rules"][0]["kind"], "regex")
                self.assertEqual(sp["recon"][0]["recon_id"], "tc_recon_chitra")
                prov = ast_rec["provenance"]
                self.assertEqual(prov["period"]["source"], "tag")
                self.assertEqual(prov["deadline"]["source"], "custom_property")
                self.assertEqual(prov["load_jobs"]["source"], "pipeline")
                self.assertEqual(prov["rules"]["source"], "test_case")

                # Sự kiện đổi tag cột cập nhật cfg_assets
                _MockServer.table_overrides["dwh.public.fct_chitra_ngay_period"] = "ngay_hachtoan"
                syncer.handle_webhook_event({
                    "eventType": "entityUpdated",
                    "entityFullyQualifiedName": "dwh.public.fct_chitra_ngay",
                })
                updated = store.get_asset("dwh.public.fct_chitra_ngay")
                self.assertEqual(updated["spec"]["period"]["column"], "ngay_hachtoan")

                # Bảng bị xóa trên OpenMetadata -> đánh dấu missing, KHÔNG xóa khỏi cfg_assets
                syncer.handle_webhook_event({
                    "eventType": "entityDeleted",
                    "entityFullyQualifiedName": "dwh.public.rpt_tonghop_tinh_ngay",
                })
                missing_rec = store.get_asset("dwh.public.rpt_tonghop_tinh_ngay")
                self.assertIsNotNone(missing_rec)
                self.assertEqual(missing_rec["status"], "missing")
            finally:
                store.con.close()

    def test_om_bootstrap_dry_run_and_idempotent_apply(self):
        _MockServer.om_writes.clear()
        _MockServer.created_cls = False
        _MockServer.created_tags.clear()
        _MockServer.created_props.clear()

        dry = om_bootstrap.bootstrap_registry(base_url=f"http://127.0.0.1:{self.port}", jwt_token="mock-jwt", apply=False)
        self.assertFalse(dry["apply"])
        self.assertEqual(len(_MockServer.om_writes), 0, "Dry-run không được gửi request ghi")
        self.assertEqual(len(dry["planned_requests"]), 1 + 10 + 20)

        first = om_bootstrap.bootstrap_registry(base_url=f"http://127.0.0.1:{self.port}", jwt_token="mock-jwt", apply=True)
        self.assertTrue(first["apply"])
        self.assertEqual(first["executed_count"], 31)
        self.assertEqual(len(_MockServer.om_writes), 31)

        _MockServer.om_writes.clear()
        second = om_bootstrap.bootstrap_registry(base_url=f"http://127.0.0.1:{self.port}", jwt_token="mock-jwt", apply=True)
        self.assertEqual(second["executed_count"], 0, "Chạy --apply lần 2 không được tạo trùng")
        self.assertEqual(len(_MockServer.om_writes), 0)

    def test_webhook_notifier_and_p1_gate(self):
        import scheduler
        _MockServer.received_webhooks.clear()
        e = engine.Engine()
        try:
            e.ingest({"table_name": "raw_giao_dich", "metric": "job_status", "observed_for": "2026-12-01",
                      "collected_at": "2026-12-02T05:00:00+07:00", "value": 0})
            e.replay()
            # POL-01 (Q-57, UC-43.O1): P1 gắn nhãn 'chưa đủ dữ liệu' cho bảng phía sau theo lineage, KHÔNG chặn publish
            gate = notifiers.get_downstream_label_status(e, "mart_bao_cao_ngay")
            self.assertTrue(gate["labeled"])
            self.assertEqual(gate["label"], notifiers.DOWNSTREAM_LABEL_TEXT)
            self.assertFalse(gate["blocked"])
            self.assertTrue(gate["publish_allowed"])
            self.assertEqual(gate["p1_incidents"][0]["table_name"], "raw_giao_dich")
            # UC-43.O2: bảng không có quan hệ lineage với raw_giao_dich không bị gắn nhãn
            unrel = notifiers.get_downstream_label_status(e, "log_truy_cap")
            self.assertFalse(unrel["labeled"])
            self.assertIsNone(unrel["label"])
            # Kiểm tra phạm vi hard_deadline_only
            e.d["p1_label_downstream"] = "hard_deadline_only"
            e.tables["mart_bao_cao_ngay"]["deadline"] = ""
            self.assertFalse(notifiers.get_downstream_label_status(e, "mart_bao_cao_ngay")["labeled"])
            e.d["p1_label_downstream"] = "all"
            # SIM-02: Kiểm tra gửi webhook thật qua đường gửi duy nhất scheduler.dispatch_outbox
            with tempfile.TemporaryDirectory() as td:
                res = scheduler.dispatch_outbox(
                    e,
                    outbox_dir=td,
                    channels_cfg=[{
                        "enabled": 1, "priority": "P1", "channel_type": "webhook",
                        "target": f"http://127.0.0.1:{self.port}/webhook",
                    }],
                )
            self.assertEqual(res["dispatched"], 1)
            self.assertEqual(res["failed"], 0)
            self.assertEqual(len(_MockServer.received_webhooks), 1)
            self.assertIn("[P1]", _MockServer.received_webhooks[0]["text"])
            # UC-43.O4: đóng sự cố P1 thì nhãn được gỡ
            p1_id = gate["p1_incidents"][0]["id"]
            e.close(p1_id, "đã sửa", actor="tester")
            e.con.commit()
            after_close = notifiers.get_downstream_label_status(e, "mart_bao_cao_ngay")
            self.assertFalse(after_close["labeled"])
            self.assertIsNone(after_close["label"])
            # UC-43.O3: sự cố P2–P4 không gây gắn nhãn
            e.con.execute(
                "INSERT INTO incident(table_name, monitor_ids, parent_id, severity, priority, status, opened_at, first_anomaly_at, last_anomaly_for) "
                "VALUES('raw_giao_dich', '[\"M.p2\"]', NULL, 'Cao', 'P2', 'mới', '2026-12-02T05:10:00+07:00', '2026-12-02T05:10:00+07:00', '2026-12-01')"
            )
            e.con.commit()
            self.assertFalse(notifiers.get_downstream_label_status(e, "mart_bao_cao_ngay")["labeled"])
        finally:
            e.con.close()

    def test_airflow_dags_syntax_and_k8s_files(self):
        dags_dir = ROOT / "datamind_deploy" / "airflow_dags"
        dags = list(dags_dir.glob("dag_*.py"))
        self.assertEqual(len(dags), 3)
        for p in dags:
            ast.parse(p.read_text("utf-8"), filename=str(p))
        k8s_files = list((ROOT / "datamind_deploy" / "k8s").glob("*.yaml"))
        self.assertEqual(len(k8s_files), 4)
        self.assertTrue((ROOT / "datamind_deploy" / "Dockerfile").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
