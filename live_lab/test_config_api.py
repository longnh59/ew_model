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
                # 1. Ngưỡng điểm: 2+2+1+1+1 = 7 -> Tier 2; 1+0+0+0+0 = 1 -> Tier 4
                store.upsert_table({
                    "table_name": "tbl_score_t2", "c_downstream_user": 2, "c_data_type": 2,
                    "c_deadline": 1, "c_downstream_count": 1, "c_usage": 1,
                    "regulator": 0, "core": 0, "upstream": "", "owner": "u1", "deadline": "", "tier_override": "",
                })
                store.upsert_table({
                    "table_name": "tbl_score_t4", "c_downstream_user": 1, "c_data_type": 0,
                    "c_deadline": 0, "c_downstream_count": 0, "c_usage": 0,
                    "regulator": 0, "core": 0, "upstream": "", "owner": "u1", "deadline": "", "tier_override": "",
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
                # 4. tier_override -> ưu tiên cao nhất
                store.upsert_table({
                    "table_name": "tbl_override_t3", "c_downstream_user": 3, "c_data_type": 3,
                    "c_deadline": 3, "c_downstream_count": 3, "c_usage": 3,
                    "regulator": 1, "core": 1, "upstream": "", "owner": "u1", "deadline": "", "tier_override": "3",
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
