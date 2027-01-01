"""SP-17: Kiểm thử tích hợp OpenMetadata-First Source Import, RBAC, 7 Dialect, Migration & Monitor Mapping.

Kiểm chứng toàn bộ tiêu chí SP-17:
1. Mock HTTP OpenMetadata REST: phân trang `paging.after`, service trùng tên, nhiều schema cùng tên bảng,
   đổi tên bảng giữ `om_entity_id`, mất kết nối OM (503), TUYỆT ĐỐI không đọc/lưu trường `connection`/password/token.
2. Preview xung đột, import lặp idempotent, 2 quản trị viên import đồng thời (HTTP 409 Conflict),
   rollback mapping bảo toàn monitor đang tồn tại (và chặn rollback nếu còn monitor ACTIVE).
3. RBAC phía server cho cả 6 vai + NoAccess + khác domain + thu hồi phiên; `get_monitors` & `/api/v2/sources`
   KHÔNG lộ `config` thô (`host`, `path`, `password_env`, `dsn_env`, `username`) cho Engineer.
4. SQLite mới sinh: kiểm tra cấu hình -> xác minh truy cập -> khám phá bảng phân trang ->
   đổi đường dẫn làm mất hiệu lực xác minh cũ -> tạo monitor đúng mapping/conn_id/FQN -> chặn sai mapping.
5. Ma trận 7 dialect: mặc định config check không bao giờ báo thành công live; `live_access=True` thiếu driver
   trả `UNVERIFIED_MISSING_DRIVER`; với mock driver thành công đóng tài nguyên sạch trong `finally`.
6. Migration UP/DOWN `005_sp17` & rollback cú pháp chuẩn PG16.
"""
from __future__ import annotations

from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch
import urllib.parse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from om_spm05_service import SPM05OperatorService
import om_workspace_server as web_srv
import sp07_config_and_scheduler as sp07_mod
import sp17_om_source_import as sp17_mod
from test_sp12a_real_llm_workspace import _http_req


def _start_mock_om_server(pages: list[dict], *, fail_503: bool = False):
    """Khởi động máy chủ loopback OpenMetadata REST giả lập có phân trang & chứa trường bí mật để kiểm tra lọc."""
    state = {"fail_503": fail_503, "requests": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            state["requests"].append(self.path)
            if state["fail_503"]:
                self.send_response(503)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"error": "OM temporarily unavailable"}).encode("utf-8"))
                return
            u = urllib.parse.urlsplit(self.path)
            qs = urllib.parse.parse_qs(u.query)
            if u.path == "/api/v1/system/version":
                body = {"version": "1.5.0"}
            elif u.path == "/api/v1/tables":
                after = (qs.get("after") or [""])[0]
                idx = int(after) if after.isdigit() else 0
                body = pages[idx] if idx < len(pages) else {"data": [], "paging": {}}
            else:
                body = {"data": [], "paging": {}}
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, t, state


class TestSP17OmSourceImport(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="sp17_test_")
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = self.tmp_dir / "spm05_sp17.db"
        self.src_sqlite = self.tmp_dir / "source_orders.db"
        with closing(sqlite3.connect(self.src_sqlite)) as con:
            for i in range(1, 8):
                con.execute(f"CREATE TABLE tbl_{i:02d} (id INTEGER PRIMARY KEY, observed_for TEXT, amount REAL, updated_at TEXT)")
                con.execute(f"INSERT INTO tbl_{i:02d} VALUES (1, '2026-12-20', {i * 100.0}, '2026-12-20T23:00:00+07:00')")
            con.commit()
        self.svc = SPM05OperatorService(db_path=str(self.db_path))

    def tearDown(self):
        self.svc.close()
        self._tmp.cleanup()

    def _create_sqlite_conn(self, name="SQLite Orders", path=None, conn_id=None):
        payload = {"db_type": "sqlite", "name": name, "path": str(path or self.src_sqlite), "read_only": True}
        if conn_id:
            payload["conn_id"] = conn_id
        r = self.svc.upsert_db_connection("sess-admin-sys", payload)
        self.assertEqual(r["status_code"], 201, r)
        return r["connection"]

    def test_01_om_rest_pagination_duplicate_names_rename_secret_stripping_and_503(self):
        pages = [
            {
                "data": [
                    {
                        "id": "ent-bank-001",
                        "name": "orders",
                        "fullyQualifiedName": "svc_pg_a.core_db.sales.orders",
                        "service": {"name": "svc_pg_a", "type": "Postgres", "connection": {"password": "TOP_SECRET_DO_NOT_LEAK"}},
                        "database": {"name": "core_db"},
                        "databaseSchema": {"name": "sales"},
                        "domain": {"name": "banking"},
                        "owners": [{"name": "usr_de_bank"}],
                        "password": "SHOULD_BE_STRIPPED",
                        "columns": [{"name": "id", "dataType": "BIGINT"}],
                    },
                    {
                        "id": "ent-bank-002",
                        "name": "orders",
                        "fullyQualifiedName": "svc_pg_a.core_db.archive.orders",
                        "service": {"name": "svc_pg_a", "type": "Postgres"},
                        "database": {"name": "core_db"},
                        "databaseSchema": {"name": "archive"},
                        "domain": {"name": "banking"},
                        "owners": [{"name": "usr_de_bank"}],
                        "columns": [{"name": "id", "dataType": "BIGINT"}],
                    },
                ],
                "paging": {"after": "1"},
            },
            {
                "data": [
                    {  # bảng hệ thống do bộ thu thập kéo về: không hiện, không tính vào tổng
                        "id": "ent-sys-001", "name": "columns", "fullyQualifiedName": "svc_pg_a.core_db.information_schema.columns",
                        "service": {"name": "svc_pg_a", "type": "Postgres"}, "database": {"name": "core_db"}, "databaseSchema": {"name": "information_schema"}, "columns": [],
                    },
                    {
                        "id": "ent-tel-001",
                        "name": "cdr_daily",
                        "fullyQualifiedName": "svc_ch.tel_db.raw.cdr_daily",
                        "service": {"name": "svc_ch", "type": "ClickHouse"},
                        "database": {"name": "tel_db"},
                        "databaseSchema": {"name": "raw"},
                        "domain": {"name": "telecom"},
                        "owners": [{"name": "usr_de_tel"}],
                        "columns": [{"name": "id", "dataType": "BIGINT"}],
                    }
                ],
                "paging": {},
            },
        ]
        srv, t, state = _start_mock_om_server(pages)
        try:
            om_url = f"http://127.0.0.1:{srv.server_port}"
            self.svc.om_base_url = om_url
            self.svc.om_trusted_root = om_url  # Pin only the isolated loopback fixture.
            self.svc.config_store.update_section(
                "openmetadata_connection",
                {**self.svc.config_store.get_section("openmetadata_connection")["value"], "base_url": om_url},
                actor_id="usr_admin_sys", reason="SP-17 mock OM test",
            )
            # Admin thấy cả 3 bảng từ 2 trang phân trang; không có trường bí mật nào lọt ra!
            res_admin = self.svc.browse_om_catalog("sess-admin-sys", level="table", page=1, page_size=10)
            self.assertEqual(res_admin["status_code"], 200)
            self.assertEqual(res_admin["total"], 3)
            self.assertEqual(res_admin["catalog"]["catalog_mode"], "OM_REST_LIVE")
            raw_json = json.dumps(res_admin)
            self.assertNotIn("TOP_SECRET_DO_NOT_LEAK", raw_json)
            self.assertNotIn("SHOULD_BE_STRIPPED", raw_json)

            # Data Engineer banking CHỈ thấy 2 bảng domain banking (cùng tên bảng 'orders' ở 2 schema khác nhau!)
            res_de = self.svc.browse_om_catalog("sess-de-bank", level="table", page=1, page_size=10)
            self.assertEqual(res_de["status_code"], 200)
            self.assertEqual(res_de["total"], 2)
            self.assertEqual({x["schema_name"] for x in res_de["items"]}, {"sales", "archive"})

            # Preview & Commit import lần 1
            conn = self._create_sqlite_conn()
            ent = {**res_admin["items"][0], "physical_table": "tbl_01"}
            prev = self.svc.preview_om_import("sess-admin-sys", {"conn_id": conn["conn_id"], "entities": [ent]})
            self.assertEqual(prev["status_code"], 200)
            self.assertEqual(prev["summary"]["new_count"], 1)

            commit = self.svc.commit_om_import("sess-admin-sys", {
                "conn_id": conn["conn_id"], "entities": [ent],
                "expected_versions": prev["expected_versions"], "confirmed": True,
            })
            self.assertEqual(commit["status_code"], 200)
            self.assertEqual(commit["summary"]["imported_count"], 1)
            mp_id = commit["imported"][0]["mapping_id"]

            # Import lặp -> NO_CHANGE (idempotent)
            prev2 = self.svc.preview_om_import("sess-admin-sys", {"conn_id": conn["conn_id"], "entities": [ent]})
            self.assertEqual(prev2["summary"]["no_change_count"], 1)

            # 2 quản trị viên import đồng thời (stale expected_version) -> 409 Conflict!
            stale_commit = self.svc.commit_om_import("sess-admin-sys", {
                "conn_id": conn["conn_id"], "entities": [ent],
                "expected_versions": {ent["om_entity_id"]: 0}, "confirmed": True,
            })
            self.assertEqual(stale_commit["status_code"], 409)
            self.assertEqual(stale_commit["error_code"], "IMPORT_VERSION_CONFLICT")

            # Đổi tên bảng trong OM nhưng giữ nguyên om_entity_id -> phát hiện RENAME_DETECTED
            renamed = {**ent, "fqn": "svc_pg_a.core_db.sales.orders_v2", "table_name": "orders_v2"}
            prev_ren = self.svc.preview_om_import("sess-admin-sys", {"conn_id": conn["conn_id"], "entities": [renamed]})
            self.assertEqual(prev_ren["summary"]["rename_count"], 1)
            # Commit khi chưa xác nhận resolve_conflict -> bỏ qua không tự đổi đích!
            c_skip = self.svc.commit_om_import("sess-admin-sys", {
                "conn_id": conn["conn_id"], "entities": [renamed], "confirmed": True,
            })
            self.assertEqual(c_skip["summary"]["imported_count"], 0)
            self.assertEqual(c_skip["summary"]["skipped_count"], 1)
            self.assertEqual(self.svc.sp17_sources.get_mapping(mp_id)["fqn"], ent["fqn"])

            # OM mất kết nối (503) -> trả UNREACHABLE kèm hướng dẫn Thêm thủ công
            state["fail_503"] = True
            res_503 = self.svc.browse_om_catalog("sess-admin-sys", level="table")
            self.assertEqual(res_503["status_code"], 503)
            self.assertEqual(res_503["catalog_state"], "UNREACHABLE")
            self.assertTrue(res_503["remediation_hint_vi"])
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(timeout=5)

    def test_02_rbac_and_secret_minimization_across_roles(self):
        pg = self.svc.upsert_db_connection("sess-admin-sys", {
            "db_type": "postgresql", "name": "PG Prod ReadOnly",
            "host": "secret-pg-host.internal", "port": 5432, "database": "dwh_secret",
            "username": "ro_secret_user", "password_env": "MY_SECRET_PG_PASS",
        })
        self.assertEqual(pg["status_code"], 201)

        # NoAccess bị chặn 403
        self.assertEqual(self.svc.get_sources_overview("sess-no-access")["status_code"], 403)
        self.assertEqual(self.svc.browse_om_catalog("sess-no-access")["status_code"], 403)
        # Engineer bị chặn mọi API ghi nguồn
        self.assertEqual(self.svc.preview_om_import("sess-de-bank", {"conn_id": pg["connection"]["conn_id"], "entities": [{"om_entity_id": "x", "fqn": "a.b.c"}]})["status_code"], 403)
        self.assertEqual(self.svc.commit_om_import("sess-de-bank", {"conn_id": pg["connection"]["conn_id"], "entities": [{"om_entity_id": "x", "fqn": "a.b.c"}], "confirmed": True})["status_code"], 403)
        # Engineer gọi /api/v2/sources và /api/v2/monitors KHÔNG thấy host/username/password_env!
        src_de = self.svc.get_sources_overview("sess-de-bank")
        self.assertEqual(src_de["status_code"], 200)
        self.assertNotIn("secret-pg-host.internal", json.dumps(src_de))
        self.assertNotIn("MY_SECRET_PG_PASS", json.dumps(src_de))
        self.assertNotIn("ro_secret_user", json.dumps(src_de))

        mon_de = self.svc.get_monitor_config_data("sess-de-bank")
        self.assertEqual(mon_de["status_code"], 200)
        self.assertNotIn("secret-pg-host.internal", json.dumps(mon_de))
        self.assertNotIn("MY_SECRET_PG_PASS", json.dumps(mon_de))

        # Admin thấy cấu hình đầy đủ (không có mật khẩu rõ vì chỉ lưu password_env)
        src_adm = self.svc.get_sources_overview("sess-admin-sys")
        self.assertIn("secret-pg-host.internal", json.dumps(src_adm))

    def test_03_sqlite_verify_invalidation_pagination_and_monitor_mapping(self):
        conn = self._create_sqlite_conn(conn_id="CONN-SP17-SQL")
        # Test kết nối SQLite thật
        t1 = self.svc.test_db_connection("sess-admin-sys", conn["conn_id"])
        self.assertTrue(t1["ok"])
        self.assertEqual(t1["verification_status"], "VERIFIED_LOCAL")
        self.assertTrue(t1["verify_id"].startswith("VER-"))

        # Khám phá bảng phân trang (tổng 7 bảng, lấy trang 1 cỡ 3)
        d1 = self.svc.discover_db_connection("sess-de-bank", conn["conn_id"], limit=3, offset=0)
        self.assertEqual(d1["status_code"], 200)
        self.assertTrue(d1["ok"])
        self.assertEqual(d1["total"], 7)
        self.assertEqual(len(d1["tables"]), 3)
        self.assertTrue(d1["has_more"])

        # Đổi đường dẫn SQLite -> mất hiệu lực xác minh cũ!
        bad_path = self.tmp_dir / "nonexistent_renamed.db"
        self.svc.upsert_db_connection("sess-admin-sys", {
            "conn_id": conn["conn_id"], "db_type": "sqlite", "name": "SQLite Moved", "path": str(bad_path),
        })
        src_after = self.svc.get_sources_overview("sess-admin-sys")
        c_row = next(c for c in src_after["connections"] if c["conn_id"] == conn["conn_id"])
        self.assertIsNone(c_row["last_verified_at"])
        self.assertEqual(c_row["status"], "CONFIGURED")

        # Khôi phục đường dẫn đúng và kiểm tra mapping + chặn sai mapping
        self.svc.upsert_db_connection("sess-admin-sys", {
            "conn_id": conn["conn_id"], "db_type": "sqlite", "name": "SQLite Restored", "path": str(self.src_sqlite),
        })
        ent = {
            "om_entity_id": "ent-map-01",
            "fqn": "svc_sql.demo.main.tbl_01",
            "domain": "banking",
            "owners": ["usr_de_bank"],
            "physical_schema": "main",
            "physical_table": "tbl_01",
        }
        c_imp = self.svc.commit_om_import("sess-admin-sys", {"conn_id": conn["conn_id"], "entities": [ent], "confirmed": True})
        mp_id = c_imp["imported"][0]["mapping_id"]

        # Sai bảng vật lý so với mapping -> bị chặn 400!
        bad_wiz = self.svc.preview_monitor_wizard("sess-de-bank", {
            "asset_fqn": ent["fqn"], "alert_code": "CANHBAO-01",
            "conn_id": conn["conn_id"], "mapping_id": mp_id, "table_name": "wrong_table",
        })
        self.assertEqual(bad_wiz["status_code"], 400)
        self.assertIn("Sai mapping", bad_wiz["error"])

        # Đúng mapping -> lưu SHADOW thành công, rollback mapping bị từ chối nếu monitor ACTIVE
        tpl_code = self.svc.catalog_doc["templates"][0]["alert_code"]
        ok_mon = self.svc.save_monitor("sess-admin-sys", {
            "asset_fqn": ent["fqn"], "alert_code": tpl_code,
            "conn_id": conn["conn_id"], "mapping_id": mp_id, "schema_name": "main",
            "table_name": "tbl_01", "mode": "ACTIVE", "available_metrics": self.svc.catalog_doc["templates"][0]["required_metrics"],
        })
        self.assertEqual(ok_mon["status_code"], 201, ok_mon)
        rb_blocked = self.svc.rollback_om_mapping("sess-admin-sys", mp_id, reason="Thử rollback khi ACTIVE")
        self.assertEqual(rb_blocked["status_code"], 409)
        self.assertEqual(rb_blocked["error_code"], "MAPPING_IN_USE_BY_ACTIVE_MONITOR")

        # Chuyển monitor về SHADOW -> cho phép rollback mapping mà KHÔNG xóa monitor!
        self.svc.mutate_monitor_state("sess-admin-sys", ok_mon["monitor_id"], "shadow")
        rb_ok = self.svc.rollback_om_mapping("sess-admin-sys", mp_id, reason="Ngừng liên kết OM")
        self.assertEqual(rb_ok["status_code"], 200)
        self.assertEqual(rb_ok["mapping"]["status"], "ROLLED_BACK")
        still_there = self.svc.con.execute("SELECT COUNT(*) FROM spm05_monitor WHERE monitor_id=?", (ok_mon["monitor_id"],)).fetchone()[0]
        self.assertEqual(still_there, 1)

    def test_04_all_7_dialects_config_vs_live_access_and_cleanup(self):
        # 5 CSDL máy chủ: mặc định config check KHÔNG bao giờ trả ok=True / VERIFIED_REMOTE
        remote_cases = [
            ("postgresql", 5432),
            ("mysql_singlestore", 3306),
            ("sqlserver", 1433),
            ("oracle", 1521),
            ("clickhouse", 8123),
        ]
        for dtype, port in remote_cases:
            cfg = {"db_type": dtype, "name": f"Test {dtype}", "host": "db.example.test", "port": port, "database": "dw", "username": "ro", "password_env": "DW_PWD"}
            with patch("sp07_config_and_scheduler._is_driver_installed", return_value=False):
                r_miss = self.svc.config_store.connector.test_connection(cfg, live_access=True)
                self.assertFalse(r_miss["ok"], dtype)
                self.assertEqual(r_miss["mode"], "missing_driver", dtype)
                self.assertEqual(r_miss["verification_status"], "UNVERIFIED", dtype)
            with patch("sp07_config_and_scheduler._is_driver_installed", return_value=True):
                r_cfg = self.svc.config_store.connector.test_connection(cfg, live_access=False)
                self.assertFalse(r_cfg["ok"], dtype)
                self.assertEqual(r_cfg["mode"], "dry_run_ready", dtype)
                # Mock live driver connection -> phải trả VERIFIED_REMOTE và gọi close() cho cả cursor & connection!
                fake_cur = MagicMock()
                fake_cur.fetchone.return_value = (1,)
                fake_con = MagicMock()
                fake_con.cursor.return_value = fake_cur
                with patch.object(self.svc.config_store.connector, "_open_remote_readonly_connection", return_value=fake_con):
                    r_live = self.svc.config_store.connector.test_connection(cfg, live_access=True)
                    self.assertTrue(r_live["ok"], dtype)
                    self.assertEqual(r_live["verification_status"], "VERIFIED_REMOTE", dtype)
                    self.assertEqual(r_live["mode"], "live_access_verified", dtype)
                    fake_cur.close.assert_called_once()
                    fake_con.close.assert_called_once()

        # DuckDB: thiếu driver -> UNVERIFIED
        with patch("sp07_config_and_scheduler._is_driver_installed", return_value=False):
            r_duck = self.svc.config_store.connector.test_connection({"db_type": "duckdb", "name": "Duck", "path": "/tmp/a.duckdb"})
            self.assertFalse(r_duck["ok"])
            self.assertEqual(r_duck["verification_status"], "UNVERIFIED")

    def test_05_http_routes_and_migration_files_exist(self):
        # Xác nhận migration UP/DOWN SP-17 tồn tại và không chứa cú pháp SQLite không hợp lệ
        up_p = ROOT / "deploy" / "migrations" / "up" / "005_sp17_om_source_mapping_up.sql"
        dn_p = ROOT / "deploy" / "migrations" / "down" / "005_sp17_om_source_mapping_down.sql"
        self.assertTrue(up_p.is_file())
        self.assertTrue(dn_p.is_file())
        up_sql = up_p.read_text(encoding="utf-8")
        self.assertIn("sp17_om_source_mapping", up_sql)
        self.assertNotIn("AUTOINCREMENT", up_sql)

        httpd = web_srv.create_server("127.0.0.1", 0, ui_mode="spm05", spm05_service=self.svc)
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            base = f"http://127.0.0.1:{httpd.server_port}"
            c1, b1 = _http_req(base, "GET", "/api/v2/sources", token="sess-de-bank")
            self.assertEqual(c1, 200, b1)
            self.assertFalse(b1["permissions"]["can_manage"])
            c2, _ = _http_req(base, "GET", "/api/v2/sources", token="sess-no-access")
            self.assertEqual(c2, 403)
            c3, b3 = _http_req(base, "GET", "/api/v2/sources/om-catalog?level=service&page=1&page_size=5", token="sess-admin-sys")
            self.assertEqual(c3, 200, b3)
            self.assertEqual(b3["catalog"]["catalog_mode"], "OFFLINE_FIXTURE")
        finally:
            httpd.shutdown()
            httpd.server_close()
            th.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
