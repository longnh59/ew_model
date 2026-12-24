"""Bộ test API & kiểm tra hợp lệ cấu hình theo KE_HOACH_SUA_LOI.md (CFG-01..CFG-08)."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dq_ew"))
sys.path.insert(0, str(ROOT / "live_lab"))

import config_store


def _make_store(tmp_dir):
    tmp = Path(tmp_dir)
    cfg_dir = tmp / "config"
    shutil.copytree(ROOT / "live_lab" / "config", cfg_dir)
    return config_store.ConfigStore(tmp / "config.db", cfg_dir)


class ConfigApiTests(unittest.TestCase):
    def test_CFG01_tier_four_branches(self):
        """CFG-01: Kiểm tra đủ 4 nhánh luật tính Tier theo dq_ew/README.md §4.3."""
        with tempfile.TemporaryDirectory() as tmp:
            store = _make_store(tmp)
            try:
                # 1. Ngưỡng điểm: 2+2+1+1(từ 1 bảng hạ nguồn)+1 = 7 -> Tier 2; 1+0+0+0+0 = 1 -> Tier 4
                store.upsert_table({
                    "table_name": "tbl_score_t2", "c_downstream_user": 2, "c_data_type": 2,
                    "c_deadline": 1, "c_downstream_count": 0, "c_usage": 1,
                    "regulator": 0, "core": 0, "upstream": "", "owner": "u1", "deadline": "", "tier_override": "",
                })
                store.upsert_table({
                    "table_name": "tbl_score_t4", "c_downstream_user": 1, "c_data_type": 0,
                    "c_deadline": 0, "c_downstream_count": 0, "c_usage": 0,
                    "regulator": 0, "core": 0, "upstream": "tbl_score_t2", "owner": "u1", "deadline": "", "tier_override": "",
                })
                # 2. Regulator / Core -> luôn Tier 1 dù điểm = 0
                store.upsert_table({
                    "table_name": "tbl_reg_t1", "c_downstream_user": 0, "c_data_type": 0,
                    "c_deadline": 0, "c_downstream_count": 0, "c_usage": 0,
                    "regulator": 1, "core": 0, "upstream": "tbl_up_of_t1", "owner": "u1", "deadline": "", "tier_override": "",
                })
                # 3. Upstream của bảng Tier 1 -> không thấp hơn Tier 2 dù điểm = 0
                store.upsert_table({
                    "table_name": "tbl_up_of_t1", "c_downstream_user": 0, "c_data_type": 0,
                    "c_deadline": 0, "c_downstream_count": 0, "c_usage": 0,
                    "regulator": 0, "core": 0, "upstream": "", "owner": "u1", "deadline": "", "tier_override": "",
                })
                # 4. tier_override -> ưu tiên cao nhất (POL-08: kèm lý do bắt buộc)
                store.upsert_table({
                    "table_name": "tbl_override_t3", "c_downstream_user": 3, "c_data_type": 3,
                    "c_deadline": 3, "c_downstream_count": 3, "c_usage": 3,
                    "regulator": 1, "core": 1, "upstream": "", "owner": "u1", "deadline": "",
                    "tier_override": "3", "tier_override_reason": "Kiểm thử nhánh ghi đè Tier",
                })

                tbls = {r["table_name"]: r for r in store.list_tables()}
                self.assertEqual(tbls["tbl_score_t2"]["tier_score"], 7)
                self.assertEqual(tbls["tbl_score_t2"]["effective_tier"], 2)
                self.assertIn("ngưỡng điểm", tbls["tbl_score_t2"]["tier_reason"])

                self.assertEqual(tbls["tbl_score_t4"]["effective_tier"], 4)

                self.assertEqual(tbls["tbl_reg_t1"]["effective_tier"], 1)
                self.assertEqual(tbls["tbl_reg_t1"]["tier_reason"], "regulator/core")

                self.assertEqual(tbls["tbl_up_of_t1"]["effective_tier"], 2)
                self.assertIn("kế thừa", tbls["tbl_up_of_t1"]["tier_reason"])

                self.assertEqual(tbls["tbl_override_t3"]["auto_tier"], 1)
                self.assertEqual(tbls["tbl_override_t3"]["effective_tier"], 3)
                self.assertIn("override", tbls["tbl_override_t3"]["tier_reason"])
            finally:
                store.con.close()

    def test_CFG02_monitor_params_schema_validation(self):
        """CFG-02: Mọi monitor hiện có đều hợp lệ; lưu params sai kiểu/khóa bị từ chối với lỗi rõ tên trường."""
        with tempfile.TemporaryDirectory() as tmp:
            store = _make_store(tmp)
            try:
                # Tất cả 54 monitor hiện tại phải vượt qua validate_monitor_params
                for m in store.list_monitors():
                    import json as _j
                    config_store.validate_monitor_params(m["method"], _j.loads(m["params_json"] or "{}"))

                # Sai kiểu k_fail (chuỗi thay vì số)
                with self.assertRaises(ValueError) as cm1:
                    store.upsert_monitor({
                        "monitor_id": "BAD.mad", "table_name": "src_hoso_trogiup", "metric": "rows_inserted",
                        "method": "MAD", "params_json": '{"k_fail": "abc"}',
                    })
                self.assertIn("params.k_fail", str(cm1.exception))

                # Thiếu op bắt buộc cho RULE
                with self.assertRaises(ValueError) as cm2:
                    store.upsert_monitor({
                        "monitor_id": "BAD.rule", "table_name": "src_hoso_trogiup", "metric": "duplicate_count",
                        "method": "RULE", "params_json": '{"fail": 0}',
                    })
                self.assertIn("params.op", str(cm2.exception))

                # Khóa lạ cho STATE_DIFF
                with self.assertRaises(ValueError) as cm3:
                    store.upsert_monitor({
                        "monitor_id": "BAD.sd", "table_name": "src_hoso_trogiup", "metric": "schema_snapshot",
                        "method": "STATE_DIFF", "params_json": '{"unknown_key": 1}',
                    })
                self.assertIn("params.unknown_key", str(cm3.exception))
            finally:
                store.con.close()

    def test_CFG03_dec_meta_and_validation(self):
        """CFG-03: Metadata DEC-xx đầy đủ; giá trị ngoài khoảng hợp lệ bị máy chủ từ chối."""
        with tempfile.TemporaryDirectory() as tmp:
            store = _make_store(tmp)
            try:
                meta = store.get_dec_meta()
                defs = store.get_defaults()
                for k in defs:
                    if not k.startswith("_"):
                        self.assertIn(k, meta, f"Thiếu metadata DEC cho khóa '{k}'")
                        self.assertIn("dec_id", meta[k])
                        self.assertIn("source", meta[k])
                        self.assertIn("range_status", meta[k])

                # Từ chối fp_tolerance > 1 hoặc < 0
                with self.assertRaises(ValueError):
                    store.set_default("fp_tolerance", 1.5)
                with self.assertRaises(ValueError):
                    store.set_default("fp_tolerance", -0.1)
                # Từ chối sigma_mode sai enum
                with self.assertRaises(ValueError):
                    store.set_default("sigma_mode", "invalid_mode")
                # Từ chối psi.fail < psi.warn
                with self.assertRaises(ValueError):
                    store.set_default("psi", {"warn": 0.3, "fail": 0.1, "merge_below": 0.01, "ref_points": 4})
                # Từ chối priority sai phần tử
                with self.assertRaises(ValueError):
                    store.set_default("priority", {"Cao": ["P1", "P9", "P3", "P4"]})
                # Chấp nhận giá trị hợp lệ
                store.set_default("fp_tolerance", 0.02)
                self.assertEqual(store.get_defaults()["fp_tolerance"], 0.02)
            finally:
                store.con.close()

    def test_CFG09_policy_separate_validated_audited(self):
        """Chính sách vận hành tách khỏi DEC: kiểm tra hợp lệ, ghi audit, xuất policy.json cho engine."""
        import engine
        with tempfile.TemporaryDirectory() as tmp:
            store = _make_store(tmp)
            try:
                self.assertIn("tier_thresholds", store.get_policy())
                self.assertNotIn("tier_thresholds", store.get_defaults())
                with self.assertRaises(ValueError):  # T1 < T2
                    store.set_policy("tier_thresholds", {"1": 5, "2": 7, "3": 3})
                with self.assertRaises(ValueError):  # thiếu khóa "2", "3"
                    store.set_policy("tier_thresholds", {"1": 11})
                with self.assertRaises(ValueError):  # cờ không phải cột cờ thật
                    store.set_policy("tier_force_tier1_flags", ["c_usage"])
                with self.assertRaises(ValueError):  # khóa không khai báo trong policy_meta.json
                    store.set_policy("khoa_la", 1)
                store.set_policy("ack_sla_minutes", {"P1": 15}, actor="tester")
                self.assertEqual(store.list_audit(1)[0]["entity"], "policy")
                e = engine.Engine(cfg_dir=store.cfg_dir)
                self.addCleanup(e.con.close)
                self.assertEqual(e.d["ack_sla_minutes"], {"P1": 15})
            finally:
                store.con.close()

    def test_CFG10_policy_migration_from_old_cfg_defaults(self):
        """config.db cũ: khóa chính sách trong cfg_defaults được chuyển sang cfg_policy, giữ giá trị đã chỉnh."""
        with tempfile.TemporaryDirectory() as tmp:
            store = _make_store(tmp)
            store.con.execute("DELETE FROM cfg_policy")
            store.con.execute("INSERT INTO cfg_defaults VALUES('tier_thresholds', '{\"1\": 12, \"2\": 8, \"3\": 4}', 'x')")
            store.con.commit()
            store.con.close()
            store = config_store.ConfigStore(Path(tmp) / "config.db", Path(tmp) / "config")
            try:
                self.assertEqual(store.get_policy()["tier_thresholds"], {"1": 12, "2": 8, "3": 4})
                self.assertNotIn("tier_thresholds", store.get_defaults())
            finally:
                store.con.close()

    def test_CFG11_policy_new_key_added_to_existing_db(self):
        """DEC-37: config.db đã có cfg_policy nhưng thiếu khóa mới thì khóa được bổ sung, giá trị đã chỉnh giữ nguyên."""
        with tempfile.TemporaryDirectory() as tmp:
            store = _make_store(tmp)
            store.con.execute("DELETE FROM cfg_policy WHERE key='tier_downstream_count_min'")
            store.con.execute("UPDATE cfg_policy SET value_json='{\"1\": 12, \"2\": 8, \"3\": 4}' WHERE key='tier_thresholds'")
            store.con.commit()
            store.con.close()
            store = config_store.ConfigStore(Path(tmp) / "config.db", Path(tmp) / "config")
            try:
                pol = store.get_policy()
                self.assertEqual(pol["tier_downstream_count_min"], {"1": 1, "2": 3, "3": 6})
                self.assertEqual(pol["tier_thresholds"], {"1": 12, "2": 8, "3": 4})
                store.list_tables()
            finally:
                store.con.close()

    def test_CFG04_defaults_diff_detects_min_denominator(self):
        """CFG-04: Giữ nguyên giá trị min_denominator (100 vs 1000) và báo lệch qua get_defaults_diff."""
        with tempfile.TemporaryDirectory() as tmp:
            store = _make_store(tmp)
            try:
                self.assertEqual(store.get_defaults()["min_denominator"], 100)
                diffs = store.get_defaults_diff()
                md = next((d for d in diffs if d["key"] == "min_denominator"), None)
                self.assertIsNotNone(md)
                self.assertEqual(md["live_lab_value"], 100)
                self.assertEqual(md["dq_ew_value"], 1000)
                self.assertEqual(md["dec_id"], "DEC-06")
            finally:
                store.con.close()

    def test_CFG05_channels_crud_no_secrets_and_dedup(self):
        """CFG-05: CRUD kênh thông báo, từ chối lưu bí mật trực tiếp, và chống gửi trùng trong dedup_minutes."""
        with tempfile.TemporaryDirectory() as tmp:
            store = _make_store(tmp)
            try:
                # Từ chối lưu raw secret trong config.db
                with self.assertRaises(ValueError):
                    store.upsert_channel({
                        "priority": "P1", "channel_type": "webhook", "owner_pattern": "de_a",
                        "target": "http://127.0.0.1/hook", "webhook_token": "raw-secret-123",
                    })
                # Lưu kênh hợp lệ chỉ chứa tên biến môi trường
                ch = store.upsert_channel({
                    "priority": "P1", "channel_type": "webhook", "owner_pattern": "de_a",
                    "target": "http://127.0.0.1/hook", "secret_env_var": "DQ_WEBHOOK_TOKEN", "dedup_minutes": 60,
                })
                channels = [ch]
                hist = {}
                # Lần 1 lúc 08:00 -> được gửi
                m1 = config_store.ConfigStore.filter_dedup_channels(channels, "P1", "de_a", hist, "2026-12-01T08:00:00+07:00")
                self.assertEqual(len(m1), 1)
                hist[m1[0][1]] = "2026-12-01T08:00:00+07:00"
                # Lần 2 lúc 08:30 (trong 60 phút) -> bị lọc chống trùng
                m2 = config_store.ConfigStore.filter_dedup_channels(channels, "P1", "de_a", hist, "2026-12-01T08:30:00+07:00")
                self.assertEqual(len(m2), 0)
                # Lần 3 lúc 09:05 (sau 60 phút) -> được gửi lại
                m3 = config_store.ConfigStore.filter_dedup_channels(channels, "P1", "de_a", hist, "2026-12-01T09:05:00+07:00")
                self.assertEqual(len(m3), 1)
                # Owner khác -> không khớp owner_pattern='de_a'
                m4 = config_store.ConfigStore.filter_dedup_channels(channels, "P1", "de_b", hist, "2026-12-01T09:05:00+07:00")
                self.assertEqual(len(m4), 0)
            finally:
                store.con.close()

    def test_CFG06_sources_json_roundtrip_and_no_credentials(self):
        """CFG-06: Đọc/ghi sources.json giữ đúng cấu trúc JSON và từ chối thông tin đăng nhập."""
        with tempfile.TemporaryDirectory() as tmp:
            store = _make_store(tmp)
            try:
                sp = Path(tmp) / "sources.json"
                shutil.copy(ROOT / "dq_ew" / "sources.json", sp)
                orig = store.get_sources(sp)
                self.assertIn("raw_giao_dich", orig)
                self.assertIn("sync_fields", orig["raw_giao_dich"])

                # Từ chối lưu thông tin đăng nhập
                bad = {**orig, "raw_giao_dich": {**orig["raw_giao_dich"], "password": "secret"}}
                with self.assertRaises(ValueError):
                    store.save_sources(bad, sp)

                # Ghi thêm bảng mới và đọc lại khớp hoàn toàn cấu trúc JSON
                updated = {**orig, "stg_test": {"schema": "dwh", "partition_column": "ngay_du_lieu", "null_columns": ["col_a"], "sync_fields": {"id_col": "id"}}}
                store.save_sources(updated, sp)
                reloaded = store.get_sources(sp)
                self.assertEqual(reloaded, updated)
            finally:
                store.con.close()

    def test_CFG07_actor_resolution_and_audit_restore(self):
        """CFG-07: Thiếu X-DQ-Actor ghi 'unknown', có header ghi đúng actor; khôi phục monitor tạo bản ghi audit mới."""
        import json as _j
        import threading
        import urllib.request
        from http.server import ThreadingHTTPServer
        import web_app

        with tempfile.TemporaryDirectory() as tmp:
            store = _make_store(tmp)
            orig = (web_app.STORE, web_app.DEFAULT_ACTOR)
            web_app.STORE = store
            web_app.DEFAULT_ACTOR = ""
            srv = ThreadingHTTPServer(("127.0.0.1", 0), web_app.Handler)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                mon = next(m for m in store.list_monitors() if m["monitor_id"] == "LW02.src.segment_tinh")
                orig_params = _j.loads(mon["params_json"])
                self.assertEqual(orig_params["k_fail"], 4.8)

                # 1. Sửa monitor KHÔNG có X-DQ-Actor -> actor phải là 'unknown'
                edited = {**mon, "params_json": _j.dumps({**orig_params, "k_fail": 5.5})}
                req1 = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/monitors",
                    data=_j.dumps(edited).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req1, timeout=10):
                    pass
                aud1 = store.list_audit(limit=1)[0]
                self.assertEqual(aud1["actor"], "unknown")
                self.assertEqual(aud1["entity"], "monitor")

                # 2. Khôi phục qua /api/audit/restore CÓ header X-DQ-Actor
                req2 = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/audit/restore",
                    data=_j.dumps({"audit_id": aud1["id"]}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "X-DQ-Actor": "reviewer_d"},
                    method="POST",
                )
                with urllib.request.urlopen(req2, timeout=10) as resp:
                    res = _j.loads(resp.read().decode("utf-8"))
                self.assertTrue(res["ok"])

                # 3. Giá trị monitor quay về 4.8 và có bản ghi audit mới ghi lại thao tác khôi phục
                mon_after = next(m for m in store.list_monitors() if m["monitor_id"] == "LW02.src.segment_tinh")
                self.assertEqual(_j.loads(mon_after["params_json"])["k_fail"], 4.8)
                aud2 = store.list_audit(limit=1)[0]
                self.assertEqual(aud2["actor"], "reviewer_d")
                self.assertEqual(aud2["action"], f"restore#{aud1['id']}")
            finally:
                srv.shutdown()
                srv.server_close()
                store.con.close()
                web_app.STORE, web_app.DEFAULT_ACTOR = orig

    def test_CFG08_llm_no_api_key_in_db_and_gv04_segment_hashed(self):
        """CFG-08: Mặc định api_url rỗng, config.db không lưu api_key, và segment_key GV04 được băm SHA-256 trước khi gửi LLM."""
        import json as _j
        import os
        import sqlite3
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        import ai_ops
        import engine

        with tempfile.TemporaryDirectory() as tmp:
            store = _make_store(tmp)
            try:
                # 1. Mặc định api_url rỗng và không lưu api_key vào config.db
                self.assertEqual(store.get_defaults()["llm_config"]["api_url"], "")
                store.set_default("llm_config", {"api_url": "http://127.0.0.1:9999/v1/chat", "model": "qwen2.5:14b", "api_key": "should-never-save"})
                raw_val = store.con.execute("SELECT value_json FROM cfg_defaults WHERE key='llm_config'").fetchone()[0]
                self.assertNotIn("api_key", raw_val)
                self.assertNotIn("should-never-save", raw_val)
            finally:
                store.con.close()

            # 2. Tạo sự cố GV04 (access_volume) với định danh người dùng thật
            met_db = Path(tmp) / "metrics.db"
            wh_db = Path(tmp) / "warehouse.db"
            wh = sqlite3.connect(str(wh_db))
            wh.execute("CREATE TABLE etl_job_log (id INTEGER PRIMARY KEY, ngay_du_lieu TEXT, job_name TEXT, table_name TEXT, rows_in INT, rows_out INT, runtime_ms INT, status TEXT)")
            wh.commit()
            wh.close()

            raw_user = "user_nguyen_van_a_001"
            e = engine.Engine(str(met_db), cfg_dir=ROOT / "live_lab" / "config")
            try:
                # Bơm 6 tuần thứ Hai 09:00 bình thường + 1 điểm đột biến cho GV04
                from datetime import date, timedelta
                base_mon = date(2026, 9, 7)
                for w in range(6):
                    d = base_mon + timedelta(days=7 * w)
                    e.ingest({
                        "table_name": "raw_giaodich_trogiup", "metric": "access_volume",
                        "segment_key": raw_user, "observed_for": f"{d}T09:00",
                        "collected_at": f"{d}T09:59:00+07:00", "value": 100.0 + (w % 2),
                    })
                spike_d = base_mon + timedelta(days=42)
                e.ingest({
                    "table_name": "raw_giaodich_trogiup", "metric": "access_volume",
                    "segment_key": raw_user, "observed_for": f"{spike_d}T09:00",
                    "collected_at": f"{spike_d}T09:59:00+07:00", "value": 50000.0,
                })
                e.replay()
                inc_id = e.con.execute("SELECT id FROM incident ORDER BY id DESC LIMIT 1").fetchone()[0]
            finally:
                e.con.close()

            captured = {"prompt": "", "auth": ""}
            class _MockLlm(BaseHTTPRequestHandler):
                def log_message(self, fmt, *args): pass
                def do_POST(self):
                    n = int(self.headers.get("Content-Length", 0))
                    body = _j.loads(self.rfile.read(n).decode("utf-8"))
                    captured["prompt"] = body["messages"][-1]["content"]
                    captured["auth"] = self.headers.get("Authorization", "")
                    resp = _j.dumps({"choices": [{"message": {"content": _j.dumps({
                        "root_cause": "Truy cập bất thường", "confidence": 0.9, "category": "GV04",
                        "business_impact": "Cần rà soát", "evidence": [], "recommended_actions": [],
                        "sql_verify": "", "suggested_close_reason": "đã sửa",
                    })}}]}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(resp)))
                    self.end_headers()
                    self.wfile.write(resp)

            srv = HTTPServer(("127.0.0.1", 0), _MockLlm)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            old_env = os.environ.get("DQ_LLM_API_KEY")
            os.environ["DQ_LLM_API_KEY"] = "env-secret-token"
            try:
                ai_ops.diagnose_incident(
                    met_db, wh_db, ROOT / "live_lab" / "config", inc_id,
                    llm_cfg={"api_url": f"http://127.0.0.1:{port}/v1/chat/completions", "model": "qwen2.5:14b"},
                )
                self.assertEqual(captured["auth"], "Bearer env-secret-token")
                self.assertNotIn(raw_user, captured["prompt"], "Ngữ cảnh gửi LLM không được chứa segment_key gốc của GV04")
                self.assertIn("usr_", captured["prompt"])
            finally:
                if old_env is None:
                    os.environ.pop("DQ_LLM_API_KEY", None)
                else:
                    os.environ["DQ_LLM_API_KEY"] = old_env
                srv.shutdown()
                srv.server_close()

    def test_POL08_UC03_tier_override_reason_and_confirm(self):
        """POL-08 (UC-03.O1, UC-03.O3): Ghi đè Tier thiếu lý do bị từ chối; có lý do được lưu kèm người & thời điểm; xác nhận Tier ghi người & thời điểm."""
        with tempfile.TemporaryDirectory() as tmp:
            store = _make_store(tmp)
            try:
                # Ghi đè thiếu lý do -> ValueError (API trả 400)
                with self.assertRaises(ValueError):
                    store.upsert_table({"table_name": "tbl_ovr_bad", "tier_override": "2", "owner": "u1"}, actor="steward_a")
                # Ghi đè kèm lý do -> thành công, lưu lý do, người và thời điểm
                store.upsert_table({
                    "table_name": "tbl_ovr_ok", "tier_override": "2",
                    "tier_override_reason": "Bảng dùng cho báo cáo đặc thù quý", "owner": "u1",
                }, actor="steward_a")
                row = next(r for r in store.list_tables() if r["table_name"] == "tbl_ovr_ok")
                self.assertEqual(row["effective_tier"], 2)
                self.assertEqual(row["tier_override_reason"], "Bảng dùng cho báo cáo đặc thù quý")
                self.assertEqual(row["tier_override_by"], "steward_a")
                self.assertTrue(bool(row["tier_override_at"]))
                # UC-03.O1: xác nhận Tier lưu người xác nhận & thời điểm xác nhận
                conf = store.confirm_tier("tbl_ovr_ok", actor="owner_a", at="2026-09-01T08:00:00+07:00")
                self.assertEqual(conf["tier_confirmed_by"], "owner_a")
                self.assertEqual(conf["tier_confirmed_at"], "2026-09-01T08:00:00+07:00")
                self.assertEqual(conf["tier_review_due"], 0)
            finally:
                store.con.close()

    def test_POL09_SM06T4_tier_review_interval_and_lineage(self):
        """POL-09 (SM-06.T4): Đánh dấu đến hạn đánh giá lại Tier sau 90 ngày hoặc ngay khi lineage thay đổi."""
        with tempfile.TemporaryDirectory() as tmp:
            store = _make_store(tmp)
            try:
                store.upsert_table({"table_name": "tbl_rev", "owner": "u1", "upstream": ""}, actor="owner_a")
                store.confirm_tier("tbl_rev", actor="owner_a", at="2026-09-01T08:00:00+07:00")
                # Sau 89 ngày -> chưa đến hạn
                r89 = next(r for r in store.list_tables(now="2026-11-29T08:00:00+07:00") if r["table_name"] == "tbl_rev")
                self.assertEqual(r89["tier_review_due"], 0)
                # Sau đúng 90 ngày -> bật cờ đến hạn đánh giá lại Tier
                r90 = next(r for r in store.list_tables(now="2026-11-30T08:00:00+07:00") if r["table_name"] == "tbl_rev")
                self.assertEqual(r90["tier_review_due"], 1)
                self.assertIn("interval_elapsed", r90["tier_review_reason"])
                # Xác nhận lại -> xóa cờ, rồi đổi lineage -> bật cờ ngay lập tức cho cả bảng sửa lẫn bảng upstream bị ảnh hưởng
                store.confirm_tier("tbl_rev", actor="owner_a", at="2026-12-01T08:00:00+07:00")
                store.confirm_tier("src_hoso_trogiup", actor="owner_src", at="2026-12-01T08:00:00+07:00")
                store.upsert_table({"table_name": "tbl_rev", "owner": "u1", "upstream": "src_hoso_trogiup"}, actor="de")
                by_t = {r["table_name"]: r for r in store.list_tables(now="2026-12-02T08:00:00+07:00")}
                self.assertEqual(by_t["tbl_rev"]["tier_review_due"], 1)
                self.assertEqual(by_t["tbl_rev"]["tier_review_reason"], "lineage_changed")
                self.assertEqual(by_t["src_hoso_trogiup"]["tier_review_due"], 1)
                self.assertEqual(by_t["src_hoso_trogiup"]["tier_review_reason"], "lineage_changed")

                # restore_audit bảng phải giữ nguyên connection_id và 7 cột tier_*
                store.upsert_table({
                    "table_name": "tbl_rest", "owner": "u1", "connection_id": "conn_pg_yte",
                    "tier_override": "2", "tier_override_reason": "Lý do ban đầu",
                }, actor="steward_1")
                store.confirm_tier("tbl_rest", actor="owner_1", at="2026-12-01T09:00:00+07:00")
                store.upsert_table({
                    "table_name": "tbl_rest", "owner": "u2", "connection_id": "conn_pg_yte",
                    "tier_override": "3", "tier_override_reason": "Lý do mới",
                }, actor="steward_2")
                last_aid = store.con.execute(
                    "SELECT id FROM cfg_audit_log WHERE entity='table' AND entity_id='tbl_rest' AND action='update' ORDER BY id DESC LIMIT 1"
                ).fetchone()[0]
                store.restore_audit(last_aid, actor="admin")
                rest = next(r for r in store.list_tables(now="2026-12-02T08:00:00+07:00") if r["table_name"] == "tbl_rest")
                self.assertEqual(rest["owner"], "u1")
                self.assertEqual(rest["connection_id"], "conn_pg_yte")
                self.assertEqual(rest["tier_override"], "2")
                self.assertEqual(rest["tier_override_reason"], "Lý do ban đầu")
                self.assertEqual(rest["tier_confirmed_by"], "owner_1")
            finally:
                store.con.close()

    def test_POL10_UC01_tier_rubric_downstream_count(self):
        """POL-10 (UC-01.O3): Bảng có 0, 2, 3 và 6 bảng phía sau theo lineage lần lượt đạt 0, 1, 2 và 3 điểm."""
        with tempfile.TemporaryDirectory() as tmp:
            store = _make_store(tmp)
            try:
                for name, n_kids in (("t_ds0", 0), ("t_ds2", 2), ("t_ds3", 3), ("t_ds6", 6)):
                    store.upsert_table({"table_name": name, "owner": "u1"})
                    for k in range(n_kids):
                        store.upsert_table({"table_name": f"{name}_k{k}", "upstream": name, "owner": "u1"})
                by_name = {r["table_name"]: r for r in store.list_tables()}
                self.assertEqual((by_name["t_ds0"]["downstream_tables_count"], by_name["t_ds0"]["c_downstream_count"]), (0, 0))
                self.assertEqual((by_name["t_ds2"]["downstream_tables_count"], by_name["t_ds2"]["c_downstream_count"]), (2, 1))
                self.assertEqual((by_name["t_ds3"]["downstream_tables_count"], by_name["t_ds3"]["c_downstream_count"]), (3, 2))
                self.assertEqual((by_name["t_ds6"]["downstream_tables_count"], by_name["t_ds6"]["c_downstream_count"]), (6, 3))
                # DEC-37: mốc phải tăng dần; điểm đổi theo mốc số, không theo câu mô tả tier_rubric
                with self.assertRaises(ValueError):
                    store.set_policy("tier_downstream_count_min", {"1": 3, "2": 1, "3": 6}, actor="tester")
                store.set_policy("tier_downstream_count_min", {"1": 1, "2": 2, "3": 6}, actor="tester")
                self.assertEqual({r["table_name"]: r for r in store.list_tables()}["t_ds2"]["c_downstream_count"], 2)
            finally:
                store.con.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
