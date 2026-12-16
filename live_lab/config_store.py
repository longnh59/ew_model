"""CSDL lưu trữ cấu hình (config.db - SQLite WAL) kèm audit log và đồng bộ sang thư mục config/.

Bảng trong config.db:
- cfg_defaults  : tham số chung DEC-xx (k_fail, sigma_mode, cusum, psi, eta, ml, ...)
- cfg_policy    : chính sách vận hành (Tier, ưu tiên, SLA, giới hạn nguồn, thông báo), xuất ra policy.json
- cfg_tables    : danh mục bảng, tiêu chí tính Tier, lineage upstream, owner, deadline
- cfg_monitors  : danh mục monitor, method, params, bật/tắt
- cfg_holidays  : lịch nghỉ lễ / nghỉ bù Việt Nam
- cfg_schedules : lịch chạy K-01/K-02, K-03, K-04
- cfg_audit_log : lịch sử mọi thay đổi cấu hình (ai sửa, lúc nào, trước/sau)
"""
import csv
import functools
import json
import logging
import os
import re
import sqlite3
import sys
import threading
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

# BUG-01 / R-05: Định danh bảng/cột/kết nối chỉ chấp nhận ký tự an toàn đúng chuẩn R-05
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")


def _locked(fn):
    """BUG-05 / R-19: Bảo vệ kết nối SQLite dùng chung giữa các thread bằng RLock."""
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return fn(self, *args, **kwargs)
    return wrapper

_DQ_EW_DIR = Path(__file__).resolve().parent.parent / "dq_ew"
if str(_DQ_EW_DIR) not in sys.path:
    sys.path.insert(0, str(_DQ_EW_DIR))

import asset_spec
import db_adapters

TZ_VN = timezone(timedelta(hours=7))
_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS cfg_defaults (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cfg_policy (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cfg_tables (
  table_name TEXT PRIMARY KEY,
  tier_override TEXT DEFAULT '',
  c_downstream_user INTEGER DEFAULT 0,
  c_data_type INTEGER DEFAULT 0,
  c_deadline INTEGER DEFAULT 0,
  c_downstream_count INTEGER DEFAULT 0,
  c_usage INTEGER DEFAULT 0,
  regulator INTEGER DEFAULT 0,
  core INTEGER DEFAULT 0,
  upstream TEXT DEFAULT '',
  owner TEXT DEFAULT '',
  deadline TEXT DEFAULT '',
  updated_at TEXT NOT NULL,
  domain TEXT DEFAULT 'an_sinh',
  connection_id TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS cfg_monitors (
  monitor_id TEXT PRIMARY KEY,
  met_id TEXT DEFAULT '',
  alert_codes TEXT DEFAULT '',
  table_name TEXT NOT NULL,
  column_name TEXT DEFAULT '',
  metric TEXT NOT NULL,
  segment_key TEXT DEFAULT '',
  method TEXT NOT NULL,
  seasonality TEXT DEFAULT 'dow',
  severity TEXT DEFAULT 'Trung bình',
  tiers TEXT DEFAULT '1|2',
  consecutive_n TEXT DEFAULT '',
  params_json TEXT DEFAULT '{}',
  enabled INTEGER DEFAULT 1,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cfg_holidays (
  date TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cfg_maintenance_windows (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  start_date TEXT NOT NULL,
  end_date TEXT NOT NULL,
  table_name TEXT NOT NULL DEFAULT '*',
  reason TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cfg_schedules (
  job_name TEXT PRIMARY KEY,
  mode TEXT NOT NULL,
  schedule_type TEXT NOT NULL,
  run_time TEXT NOT NULL,
  interval_hours INTEGER DEFAULT 24,
  enabled INTEGER DEFAULT 1,
  description TEXT DEFAULT '',
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cfg_channels (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  priority TEXT NOT NULL,
  channel_type TEXT NOT NULL,
  owner_pattern TEXT NOT NULL DEFAULT '*',
  target TEXT NOT NULL,
  secret_env_var TEXT DEFAULT '',
  dedup_minutes INTEGER DEFAULT 60,
  enabled INTEGER DEFAULT 1,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cfg_connections (
  conn_id TEXT PRIMARY KEY,
  db_type TEXT NOT NULL,
  host TEXT DEFAULT '',
  port INTEGER DEFAULT 0,
  database_name TEXT DEFAULT '',
  schema_name TEXT DEFAULT '',
  auth_env_var TEXT DEFAULT '',
  domain TEXT DEFAULT 'an_sinh',
  local_sqlite_path TEXT DEFAULT '',
  enabled INTEGER DEFAULT 1,
  description TEXT DEFAULT '',
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cfg_assets (
  asset_fqn TEXT PRIMARY KEY,
  table_name TEXT DEFAULT '',
  spec_json TEXT NOT NULL,
  provenance_json TEXT NOT NULL DEFAULT '{}',
  source TEXT NOT NULL DEFAULT 'file',
  source_version TEXT DEFAULT '',
  synced_at TEXT NOT NULL,
  valid INTEGER NOT NULL DEFAULT 1,
  errors_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'active'
);

CREATE TABLE IF NOT EXISTS cfg_audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  entity TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  action TEXT NOT NULL,
  actor TEXT DEFAULT 'unknown',
  before_json TEXT,
  after_json TEXT
);
"""

TABLE_FIELDS = [
    "table_name", "tier_override", "c_downstream_user", "c_data_type", "c_deadline",
    "c_downstream_count", "c_usage", "regulator", "core", "upstream", "owner", "deadline",
]
MONITOR_FIELDS = [
    "monitor_id", "met_id", "alert_codes", "table_name", "column_name", "metric",
    "segment_key", "method", "seasonality", "severity", "tiers", "consecutive_n", "params",
]

# CFG-02: Schema kiểm tra params theo từng method
MONITOR_PARAMS_SCHEMA = {
    "MAD": {
        "k_fail": {"type": "number", "min": 0.1, "label": "Ngưỡng k_fail"},
        "min_points": {"type": "int", "min": 1, "label": "Số điểm tối thiểu"},
        "min_denominator": {"type": "int", "min": 0, "label": "Mẫu số tối thiểu"},
        "sigma_mode": {"type": "enum", "choices": ["pooled", "same_season"], "label": "Chế độ tính σ"},
        "transform": {"type": "enum", "choices": ["delta", "none"], "label": "Biến đổi chuỗi"},
        "segment_set": {"type": "str", "label": "Tập phân đoạn (segment_set)"},
        "cross_series": {"type": "bool", "label": "Dự báo chéo nhiều chuỗi"},
    },
    "CUSUM": {
        "k": {"type": "number", "min": 0.01, "label": "Tham số k"},
        "h": {"type": "number", "min": 0.1, "label": "Ngưỡng h"},
        "clip": {"type": "number", "min": 0.1, "label": "Giới hạn clip"},
        "window_days": {"type": "int", "min": 1, "label": "Cửa sổ (ngày)"},
        "min_denominator": {"type": "int", "min": 0, "label": "Mẫu số tối thiểu"},
    },
    "PSI": {
        "warn": {"type": "number", "min": 0.0, "label": "Ngưỡng WARN"},
        "fail": {"type": "number", "min": 0.0, "label": "Ngưỡng FAIL"},
        "merge_below": {"type": "number", "min": 0.0, "max": 0.99, "label": "Gộp nhóm dưới"},
        "ref_points": {"type": "int", "min": 1, "label": "Số kỳ tham chiếu"},
    },
    "ETA": {
        "expected_metric": {"type": "str", "label": "Metric khối lượng dự kiến"},
        "alpha": {"type": "number", "min": 0.01, "max": 1.0, "label": "Hệ số EWMA alpha"},
        "cv_trigger": {"type": "number", "min": 0.0, "label": "Ngưỡng CV kích hoạt"},
        "deadline_day_offset": {"type": "int", "min": 0, "label": "Độ lệch ngày hạn"},
    },
    "DAYS_LEFT": {
        "limit": {"type": "number", "min": 1, "label": "Giới hạn dung lượng"},
        "warn": {"type": "number", "min": 0.1, "label": "Cảnh báo WARN (ngày)"},
        "fail": {"type": "number", "min": 0.0, "label": "Cảnh báo FAIL (ngày)"},
        "windows": {"type": "int_list", "min": 1, "label": "Cửa sổ hồi quy (ngày)"},
    },
    "RULE": {
        "op": {"type": "enum", "choices": ["gt", "ge", "lt", "le", "eq", "ne"], "required": True, "label": "Toán tử so sánh (op)"},
        "fail": {"type": "number", "label": "Ngưỡng FAIL"},
        "warn": {"type": "number", "label": "Ngưỡng WARN"},
        "abs": {"type": "bool", "label": "Lấy trị tuyệt đối"},
        "min_denominator": {"type": "int", "min": 0, "label": "Mẫu số tối thiểu"},
    },
    "STATE_DIFF": {
        "reset_columns": {"type": "bool", "label": "Đặt lại baseline cột khi đổi schema"},
    },
    "HOLT_WINTERS": {
        "season_len": {"type": "int", "min": 2, "label": "Độ dài mùa vụ (season_len)"},
        "alpha": {"type": "number", "min": 0.01, "max": 1.0, "label": "Hệ số mức alpha"},
        "beta": {"type": "number", "min": 0.0, "max": 1.0, "label": "Hệ số xu hướng beta"},
        "gamma": {"type": "number", "min": 0.0, "max": 1.0, "label": "Hệ số mùa vụ gamma"},
        "seasonal": {"type": "enum", "choices": ["add", "mul"], "label": "Kiểu mùa vụ"},
        "k_fail": {"type": "number", "min": 0.1, "label": "Ngưỡng k_fail"},
    },
    "STL": {
        "season_len": {"type": "int", "min": 2, "label": "Độ dài mùa vụ (season_len)"},
        "k_fail": {"type": "number", "min": 0.1, "label": "Ngưỡng k_fail"},
    },
}


def _load_dec_meta(cfg_dir, name="dec_meta.json"):
    p = Path(cfg_dir) / name
    if not p.exists():
        p = Path(__file__).resolve().parent / "config" / name
    return json.loads(p.read_text("utf-8")) if p.exists() else {}


def _check_num(label, v, is_int=False, vmin=None, vmax=None):
    if isinstance(v, bool) or (is_int and not isinstance(v, int)) or (not is_int and not isinstance(v, (int, float))):
        raise ValueError(f"{label}: phải là {'số nguyên' if is_int else 'số'}")
    if vmin is not None and v < vmin:
        raise ValueError(f"{label}: giá trị {v} phải >= {vmin}")
    if vmax is not None and v > vmax:
        raise ValueError(f"{label}: giá trị {v} phải <= {vmax}")


def validate_default_value(key, value, meta=None):
    """CFG-03: Kiểm tra giá trị DEC-xx theo metadata dec_meta.json; từ chối nếu ngoài khoảng hợp lệ."""
    if not meta or key not in meta:
        return value
    spec = meta[key]
    t = spec.get("type")
    if t == "int":
        _check_num(key, value, is_int=True, vmin=spec.get("min"), vmax=spec.get("max"))
    elif t == "number":
        _check_num(key, value, is_int=False, vmin=spec.get("min"), vmax=spec.get("max"))
    elif t == "nullable_int":
        if value is not None:
            _check_num(key, value, is_int=True, vmin=spec.get("min"), vmax=spec.get("max"))
    elif t == "nullable_dict_number":
        if value is not None:
            if not isinstance(value, dict):
                raise ValueError(f"{key}: phải là null hoặc object")
            for k, v in value.items():
                _check_num(f"{key}.{k}", v, is_int=False, vmin=spec.get("min"), vmax=spec.get("max"))
    elif t == "enum":
        if value not in spec["choices"]:
            raise ValueError(f"{key}: giá trị '{value}' phải thuộc {spec['choices']}")
    elif t == "dict_number":
        if not isinstance(value, dict) or not value:
            raise ValueError(f"{key}: phải là object số không rỗng")
        for k, v in value.items():
            _check_num(f"{key}.{k}", v, is_int=False, vmin=spec.get("min"), vmax=spec.get("max"))
    elif t == "dict_int":
        if not isinstance(value, dict) or not value:
            raise ValueError(f"{key}: phải là object số nguyên không rỗng")
        for k, v in value.items():
            _check_num(f"{key}.{k}", v, is_int=True, vmin=spec.get("min"), vmax=spec.get("max"))
        if key == "tier_thresholds" and (set(value) != {"1", "2", "3"} or not value["1"] >= value["2"] >= value["3"]):
            raise ValueError("tier_thresholds: phải có đủ khóa 1, 2, 3 và T1 >= T2 >= T3")
        if key == "tier_downstream_count_min" and (set(value) != {"1", "2", "3"} or not value["1"] <= value["2"] <= value["3"]):
            raise ValueError("tier_downstream_count_min: phải có đủ khóa 1, 2, 3 và mốc 1 <= mốc 2 <= mốc 3")
    elif t == "str_list":
        if not isinstance(value, list) or any(not isinstance(x, str) or not x.strip() for x in value):
            raise ValueError(f"{key}: phải là danh sách chuỗi không rỗng")
        if "choices" in spec and (not value or any(x not in spec["choices"] for x in value)):
            raise ValueError(f"{key}: phải là tập con không rỗng của {spec['choices']}")
    elif t == "dict_str":
        if not isinstance(value, dict) or any(not isinstance(v, str) for v in value.values()):
            raise ValueError(f"{key}: phải là object ánh xạ sang chuỗi")
    elif t == "object":
        if not isinstance(value, dict):
            raise ValueError(f"{key}: phải là object JSON")
        for fk, fspec in (spec.get("fields") or {}).items():
            if fk in value:
                _check_num(f"{key}.{fk}", value[fk], is_int=(fspec.get("type") == "int"),
                           vmin=fspec.get("min"), vmax=fspec.get("max"))
        if key == "psi" and "warn" in value and "fail" in value and value["fail"] < value["warn"]:
            raise ValueError("psi.fail: phải >= psi.warn")
        if key == "shadow_back" and "false_alarms" in value and "window" in value and value["window"] < value["false_alarms"]:
            raise ValueError("shadow_back.window: phải >= shadow_back.false_alarms")
    elif t == "priority_matrix":
        if not isinstance(value, dict) or not value:
            raise ValueError(f"{key}: phải là ma trận object không rỗng")
        valid_p = {"P1", "P2", "P3", "P4"}
        for sev, arr in value.items():
            if not isinstance(arr, list) or len(arr) != 4 or any(x not in valid_p for x in arr):
                raise ValueError(f"{key}.{sev}: phải là mảng 4 phần tử thuộc P1..P4")
    elif t == "segment_sets":
        if not isinstance(value, dict):
            raise ValueError(f"{key}: phải là object các tập phân đoạn")
        for sname, items in value.items():
            if not isinstance(items, list) or any(not isinstance(x, str) or not x.strip() for x in items):
                raise ValueError(f"{key}.{sname}: phải là danh sách chuỗi không rỗng")
    return value


def validate_monitor_params(method, params):
    """CFG-02: Kiểm tra tính hợp lệ của params theo schema từng method; báo lỗi rõ tên trường."""
    if method not in MONITOR_PARAMS_SCHEMA:
        raise ValueError(f"method '{method}' không hợp lệ; phải thuộc {sorted(MONITOR_PARAMS_SCHEMA)}")
    if not isinstance(params, dict):
        raise ValueError("params phải là một đối tượng JSON (object)")
    schema = MONITOR_PARAMS_SCHEMA[method]
    errors = []
    for k, spec in schema.items():
        if spec.get("required") and k not in params:
            errors.append(f"params.{k}: bắt buộc đối với phương pháp {method}")
    for k, v in params.items():
        if k not in schema:
            errors.append(f"params.{k}: khóa không được hỗ trợ cho phương pháp {method}")
            continue
        spec = schema[k]
        t = spec["type"]
        if t == "number":
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                errors.append(f"params.{k}: phải là số thực/nguyên")
                continue
            if "min" in spec and v < spec["min"]:
                errors.append(f"params.{k}: giá trị {v} phải >= {spec['min']}")
            if "max" in spec and v > spec["max"]:
                errors.append(f"params.{k}: giá trị {v} phải <= {spec['max']}")
        elif t == "int":
            if isinstance(v, bool) or not isinstance(v, int):
                errors.append(f"params.{k}: phải là số nguyên")
                continue
            if "min" in spec and v < spec["min"]:
                errors.append(f"params.{k}: giá trị {v} phải >= {spec['min']}")
            if "max" in spec and v > spec["max"]:
                errors.append(f"params.{k}: giá trị {v} phải <= {spec['max']}")
        elif t == "bool":
            if not isinstance(v, bool):
                errors.append(f"params.{k}: phải là kiểu boolean (true/false)")
        elif t == "str":
            if not isinstance(v, str) or not v.strip():
                errors.append(f"params.{k}: phải là chuỗi không rỗng")
        elif t == "enum":
            if v not in spec["choices"]:
                errors.append(f"params.{k}: giá trị '{v}' phải thuộc {spec['choices']}")
        elif t == "int_list":
            if not isinstance(v, list) or not v or any(isinstance(x, bool) or not isinstance(x, int) or x < spec.get("min", 1) for x in v):
                errors.append(f"params.{k}: phải là danh sách số nguyên >= {spec.get('min', 1)}")
    if errors:
        raise ValueError("; ".join(errors))
    return params


def _now():
    return datetime.now(TZ_VN).isoformat(timespec="seconds")


class ConfigStore:
    def __init__(self, db_path, cfg_dir):
        self.db_path = Path(db_path)
        self.cfg_dir = Path(cfg_dir)
        self._lock = threading.RLock()
        self.con = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        with self._lock:
            self.con.executescript(CONFIG_SCHEMA)
            self._migrate_schema()
            self._seed_if_empty()
            self._strip_llm_api_key()
            self._seed_assets_if_empty()

    def _migrate_schema(self):
        t_cols = {r[1] for r in self.con.execute("PRAGMA table_info(cfg_tables)")}
        if "domain" not in t_cols:
            self.con.execute("ALTER TABLE cfg_tables ADD COLUMN domain TEXT DEFAULT 'an_sinh'")
        if "connection_id" not in t_cols:
            self.con.execute("ALTER TABLE cfg_tables ADD COLUMN connection_id TEXT DEFAULT ''")
        # POL-08 & POL-09: Cột lưu lý do ghi đè Tier, xác nhận Tier và đánh giá lại Tier
        for col, ddl in (
            ("tier_override_reason", "TEXT DEFAULT ''"),
            ("tier_override_by", "TEXT DEFAULT ''"),
            ("tier_override_at", "TEXT DEFAULT ''"),
            ("tier_confirmed_by", "TEXT DEFAULT ''"),
            ("tier_confirmed_at", "TEXT DEFAULT ''"),
            ("tier_review_due", "INTEGER DEFAULT 0"),
            ("tier_review_reason", "TEXT DEFAULT ''"),
        ):
            if col not in t_cols:
                self.con.execute(f"ALTER TABLE cfg_tables ADD COLUMN {col} {ddl}")
        # POL-01 (Q-57): Chuyển đổi loại kênh cũ block_downstream sang label_downstream
        self.con.execute(
            "UPDATE cfg_channels SET channel_type='label_downstream' WHERE channel_type='block_downstream'"
        )
        self.con.commit()

    def _seed_assets_if_empty(self):
        assets_dir = self.cfg_dir / "assets"
        if not assets_dir.is_dir():
            return
        cnt = self.con.execute("SELECT COUNT(*) FROM cfg_assets").fetchone()[0]
        if cnt == 0:
            src = asset_spec.FileAssetSpecSource(assets_dir)
            self.sync_assets_from_source(src, actor="seed")

    def _strip_llm_api_key(self):
        """CFG-08: Đảm bảo config.db không bao giờ lưu api_key của LLM."""
        row = self.con.execute("SELECT value_json FROM cfg_defaults WHERE key='llm_config'").fetchone()
        if row:
            val = json.loads(row["value_json"])
            if isinstance(val, dict) and "api_key" in val:
                val.pop("api_key", None)
                self.con.execute("UPDATE cfg_defaults SET value_json=?, updated_at=? WHERE key='llm_config'",
                                 (json.dumps(val, ensure_ascii=False), _now()))
                self.con.commit()

    def _audit(self, entity, entity_id, action, before=None, after=None, actor="unknown"):
        act_name = (actor or "").strip() or "unknown"
        cur = self.con.execute(
            "INSERT INTO cfg_audit_log(at,entity,entity_id,action,actor,before_json,after_json) VALUES(?,?,?,?,?,?,?)",
            (_now(), entity, str(entity_id), action, act_name,
             None if before is None else json.dumps(before, ensure_ascii=False),
             None if after is None else json.dumps(after, ensure_ascii=False)),
        )
        return cur.lastrowid

    def _seed_if_empty(self):
        now = _now()
        if self.con.execute("SELECT COUNT(*) FROM cfg_defaults").fetchone()[0] == 0:
            d = json.loads((self.cfg_dir / "defaults.json").read_text("utf-8"))
            for k, v in d.items():
                self.con.execute("INSERT INTO cfg_defaults VALUES(?,?,?)", (k, json.dumps(v, ensure_ascii=False), now))
        pol = json.loads((self.cfg_dir / "policy.json").read_text("utf-8"))
        if self.con.execute("SELECT COUNT(*) FROM cfg_policy").fetchone()[0] > 0:
            # config.db đã có: chỉ bổ sung khóa chính sách mới (ví dụ DEC-37), không ghi đè giá trị đã chỉnh
            for k, v in pol.items():
                if self.con.execute("SELECT 1 FROM cfg_policy WHERE key=?", (k,)).fetchone() is None:
                    self.con.execute("INSERT INTO cfg_policy VALUES(?,?,?)", (k, json.dumps(v, ensure_ascii=False), now))
                    self._audit("policy", k, "migrate_add", None, v, actor="system")
        else:
            for k, v in pol.items():
                # config.db cũ còn khóa chính sách trong cfg_defaults: giữ giá trị đã chỉnh rồi chuyển sang cfg_policy
                old = self.con.execute("SELECT value_json FROM cfg_defaults WHERE key=?", (k,)).fetchone()
                self.con.execute("INSERT INTO cfg_policy VALUES(?,?,?)",
                                 (k, old["value_json"] if old and k != "_doc" else json.dumps(v, ensure_ascii=False), now))
                self.con.execute("DELETE FROM cfg_defaults WHERE key=? AND key!='_doc'", (k,))
        if self.con.execute("SELECT COUNT(*) FROM cfg_tables").fetchone()[0] == 0:
            with open(self.cfg_dir / "tables.csv", encoding="utf-8", newline="") as f:
                for r in csv.DictReader(f):
                    self.con.execute(
                        "INSERT INTO cfg_tables(table_name,tier_override,c_downstream_user,c_data_type,c_deadline,"
                        "c_downstream_count,c_usage,regulator,core,upstream,owner,deadline,updated_at,domain) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (r["table_name"], r["tier_override"], int(r["c_downstream_user"] or 0),
                         int(r["c_data_type"] or 0), int(r["c_deadline"] or 0),
                         int(r["c_downstream_count"] or 0), int(r["c_usage"] or 0),
                         int(r["regulator"] or 0), int(r["core"] or 0),
                         r["upstream"], r["owner"], r["deadline"], now, "an_sinh"),
                    )
        if self.con.execute("SELECT COUNT(*) FROM cfg_monitors").fetchone()[0] == 0:
            with open(self.cfg_dir / "monitors.csv", encoding="utf-8", newline="") as f:
                for r in csv.DictReader(f):
                    self.con.execute(
                        "INSERT INTO cfg_monitors VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (r["monitor_id"], r["met_id"], r["alert_codes"], r["table_name"], r["column_name"],
                         r["metric"], r["segment_key"], r["method"], r["seasonality"], r["severity"],
                         r["tiers"], r["consecutive_n"], r["params"] or "{}", 1, now),
                    )
        if self.con.execute("SELECT COUNT(*) FROM cfg_holidays").fetchone()[0] == 0:
            with open(self.cfg_dir / "holidays.csv", encoding="utf-8", newline="") as f:
                for r in csv.DictReader(f):
                    self.con.execute("INSERT INTO cfg_holidays VALUES(?,?,?)", (r["date"], r["label"], now))
        if self.con.execute("SELECT COUNT(*) FROM cfg_schedules").fetchone()[0] == 0:
            defaults_sched = [
                ("DQ_EW_Daily_Batch_K01_K02", "daily", "DAILY", "05:00", 24, 1, "ETL 6 tầng + thu metric K-01/K-02 sau batch"),
                ("DQ_EW_Metadata_K03", "k03", "HOURLY", "00:05", 1, 1,
                 "Thu metadata & heartbeat mỗi giờ; gửi bản tin P3 / báo cáo tuần Tier 4 khi tới giờ notify_schedule"),
                ("DQ_EW_Governance_K04", "k04", "DAILY", "06:00", 24, 1, "Kiểm tra quản trị & tuân thủ Bộ quy tắc hằng ngày"),
            ]
            for s in defaults_sched:
                self.con.execute("INSERT INTO cfg_schedules VALUES(?,?,?,?,?,?,?,?)", (*s, now))
        if self.con.execute("SELECT COUNT(*) FROM cfg_channels").fetchone()[0] == 0:
            for pri, ctype, target, dedup in (
                ("P1", "local_outbox", "live_lab/outbox", 60),
                ("P1", "label_downstream", "downstream_label", 0),
                ("P2", "local_outbox", "live_lab/outbox", 120),
                ("P3", "local_outbox", "live_lab/outbox", 1440),
            ):
                self.con.execute(
                    "INSERT INTO cfg_channels(priority,channel_type,owner_pattern,target,secret_env_var,dedup_minutes,enabled,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (pri, ctype, "*", target, "", dedup, 1, now),
                )
        if self.con.execute("SELECT COUNT(*) FROM cfg_connections").fetchone()[0] == 0:
            wh_local = str(self.db_path.parent / "warehouse.db")
            default_conns = (
                ("conn_singlestore_ansinh", "mysql_singlestore", "10.0.10.20", 3306, "dwh_ansinh", "dwh", "S2_PASSWORD", "an_sinh", wh_local, 1, "Kho An sinh xã hội (SingleStore/MySQL push-down)"),
                ("conn_pg_yte", "postgresql", "10.0.10.31", 5432, "bhyt_dwh", "yte", "PG_YTE_PASSWORD", "y_te", wh_local, 1, "Hệ thống Khám chữa bệnh & BHYT (PostgreSQL)"),
                ("conn_oracle_dancu", "oracle", "10.0.10.32", 1521, "ORCL_DANCU", "DC_CORE", "ORA_DANCU_PASSWORD", "dan_cu", wh_local, 1, "CSDL Quốc gia về Dân cư (Oracle)"),
                ("conn_clickhouse_thue", "clickhouse", "10.0.10.33", 8123, "hddt_olap", "thue", "CH_THUE_PASSWORD", "thue", wh_local, 1, "Kho Thuế & Hóa đơn điện tử (ClickHouse)"),
                ("conn_sqlserver_nganhang", "sqlserver", "10.0.10.34", 1433, "PaymentHub", "dbo", "MSSQL_NH_PASSWORD", "ngan_hang", wh_local, 1, "Cổng Thanh toán & Đối soát (SQL Server)"),
                ("conn_duckdb_giaoduc", "duckdb", "local", 0, "giaoduc.duckdb", "main", "", "giao_duc", wh_local, 1, "Kho Phân tích Giáo dục (DuckDB nhúng)"),
            )
            for row in default_conns:
                self.con.execute(
                    "INSERT INTO cfg_connections(conn_id,db_type,host,port,database_name,schema_name,auth_env_var,domain,local_sqlite_path,enabled,description,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (*row, now),
                )
        self.con.commit()

    @_locked
    def export_to_cfg_dir(self):
        """Đồng bộ toàn bộ cấu hình đang bật từ config.db ra thư mục config/ cho Engine và Scheduler."""
        self.cfg_dir.mkdir(parents=True, exist_ok=True)
        # 1. defaults.json (KHÔNG xuất secret/api_key ra file JSON; tách extra_segment_sets sang extra_defaults.json để giữ RB-03)
        d = {r["key"]: json.loads(r["value_json"]) for r in self.con.execute("SELECT key, value_json FROM cfg_defaults ORDER BY rowid")}
        if isinstance(d.get("llm_config"), dict):
            d["llm_config"] = {k: v for k, v in d["llm_config"].items() if k != "api_key"}
        extra_segs = d.pop("extra_segment_sets", None)
        (self.cfg_dir / "defaults.json").write_text(json.dumps(d, ensure_ascii=False, indent=2), "utf-8")
        extra_def_path = self.cfg_dir / "extra_defaults.json"
        if isinstance(extra_segs, dict) and extra_segs:
            extra_def_path.write_text(json.dumps({"segment_sets": extra_segs}, ensure_ascii=False, indent=2), "utf-8")
        elif extra_def_path.exists():
            extra_def_path.unlink()
        (self.cfg_dir / "policy.json").write_text(json.dumps(self.get_policy(), ensure_ascii=False, indent=2), "utf-8")

        # 2. tables.csv (giữ nguyên tập bảng nền an_sinh để bảo toàn RB-03) + extra_tables.csv cho domain mở rộng
        base_tbls = [r for r in self.con.execute("SELECT * FROM cfg_tables WHERE COALESCE(domain,'an_sinh')='an_sinh' ORDER BY rowid")]
        extra_tbls = [r for r in self.con.execute("SELECT * FROM cfg_tables WHERE COALESCE(domain,'an_sinh')!='an_sinh' ORDER BY rowid")]
        base_tbl_names = {r["table_name"] for r in base_tbls}

        with open(self.cfg_dir / "tables.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=TABLE_FIELDS, lineterminator="\n")
            w.writeheader()
            for r in base_tbls:
                w.writerow({k: r[k] for k in TABLE_FIELDS})
        extra_t_path = self.cfg_dir / "extra_tables.csv"
        if extra_tbls:
            with open(extra_t_path, "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=TABLE_FIELDS, lineterminator="\n")
                w.writeheader()
                for r in extra_tbls:
                    w.writerow({k: r[k] for k in TABLE_FIELDS})
        elif extra_t_path.exists():
            extra_t_path.unlink()

        # 3. monitors.csv (54 monitor nền) + extra_monitors.csv (cho bảng ngoài an_sinh)
        all_mons = [dict(r) for r in self.con.execute("SELECT * FROM cfg_monitors WHERE enabled=1 ORDER BY rowid")]
        base_mons = [m for m in all_mons if m["table_name"] in base_tbl_names]
        extra_mons = [m for m in all_mons if m["table_name"] not in base_tbl_names]
        with open(self.cfg_dir / "monitors.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=MONITOR_FIELDS, lineterminator="\n")
            w.writeheader()
            for row in base_mons:
                row["params"] = row["params_json"]
                w.writerow({k: row[k] for k in MONITOR_FIELDS})
        extra_m_path = self.cfg_dir / "extra_monitors.csv"
        if extra_mons:
            with open(extra_m_path, "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=MONITOR_FIELDS, lineterminator="\n")
                w.writeheader()
                for row in extra_mons:
                    row["params"] = row["params_json"]
                    w.writerow({k: row[k] for k in MONITOR_FIELDS})
        elif extra_m_path.exists():
            extra_m_path.unlink()

        # 4. holidays.csv
        with open(self.cfg_dir / "holidays.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["date", "label"])
            for r in self.con.execute("SELECT date, label FROM cfg_holidays ORDER BY date"):
                w.writerow([r["date"], r["label"]])

        # 5. maintenance.csv (khai báo bảo trì / nạp bù chủ động)
        with open(self.cfg_dir / "maintenance.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["start_date", "end_date", "table_name", "reason"])
            for r in self.con.execute("SELECT start_date, end_date, table_name, reason FROM cfg_maintenance_windows ORDER BY start_date"):
                w.writerow([r["start_date"], r["end_date"], r["table_name"], r["reason"]])

    # ---------- CRUD APIs ----------
    def get_dec_meta(self):
        return _load_dec_meta(self.cfg_dir)

    def get_defaults_diff(self, ref_path=None):
        """CFG-04: So sánh giá trị DEC của live_lab với dq_ew/defaults.json (không tự ý đổi giá trị, chờ QF-05)."""
        rp = Path(ref_path) if ref_path else (Path(__file__).resolve().parent.parent / "dq_ew" / "defaults.json")
        if not rp.exists():
            return []
        ref = json.loads(rp.read_text("utf-8"))
        cur = self.get_defaults()
        meta = self.get_dec_meta()
        diffs = []
        for k, ref_v in ref.items():
            if k.startswith("_"):
                continue
            if k in cur and cur[k] != ref_v:
                m = meta.get(k, {})
                diffs.append({
                    "key": k,
                    "dec_id": m.get("dec_id", "—"),
                    "live_lab_value": cur[k],
                    "dq_ew_value": ref_v,
                    "note": "Khác với dq_ew/defaults.json — giữ nguyên theo QF-05 chờ xác nhận." if k == "min_denominator" else "Khác với dq_ew/defaults.json.",
                })
        return diffs

    @_locked
    def get_defaults(self):
        return {r["key"]: json.loads(r["value_json"]) for r in self.con.execute("SELECT key, value_json FROM cfg_defaults ORDER BY rowid")}

    @_locked
    def set_default(self, key, value, actor="unknown"):
        if key == "llm_config" and isinstance(value, dict):
            # CFG-08: api_key chỉ đọc từ biến môi trường DQ_LLM_API_KEY, không lưu trong config.db
            value = {k: v for k, v in value.items() if k != "api_key"}
        if key in self.get_policy_meta():
            raise ValueError(f"Khóa '{key}' thuộc chính sách vận hành; sửa qua /api/policy")
        validate_default_value(key, value, self.get_dec_meta())
        old = self.con.execute("SELECT value_json FROM cfg_defaults WHERE key=?", (key,)).fetchone()
        before = json.loads(old["value_json"]) if old else None
        self.con.execute("INSERT OR REPLACE INTO cfg_defaults VALUES(?,?,?)",
                         (key, json.dumps(value, ensure_ascii=False), _now()))
        self._audit("default", key, "update" if old else "create", before, value, actor)
        self.con.commit()
        self.export_to_cfg_dir()

    @_locked
    def get_policy(self):
        return {r["key"]: json.loads(r["value_json"]) for r in self.con.execute("SELECT key, value_json FROM cfg_policy ORDER BY rowid")}

    def get_policy_meta(self):
        return _load_dec_meta(self.cfg_dir, "policy_meta.json")

    @_locked
    def set_policy(self, key, value, actor="unknown", action=None):
        """Sửa một khóa chính sách vận hành (Q-43/44/55/58); chỉ nhận khóa đã khai báo trong policy_meta.json."""
        meta = self.get_policy_meta()
        if key not in meta:
            raise ValueError(f"Khóa chính sách '{key}' không có trong policy_meta.json")
        validate_default_value(key, value, meta)
        old = self.con.execute("SELECT value_json FROM cfg_policy WHERE key=?", (key,)).fetchone()
        before = json.loads(old["value_json"]) if old else None
        self.con.execute("INSERT OR REPLACE INTO cfg_policy VALUES(?,?,?)", (key, json.dumps(value, ensure_ascii=False), _now()))
        aid = self._audit("policy", key, action or ("update" if old else "create"), before, value, actor)
        self.con.commit()
        self.export_to_cfg_dir()
        return aid

    @_locked
    def list_tables(self, now=None):
        """CFG-01, POL-09 & POL-10: Tính đủ 4 nhánh luật Tier, tự chấm c_downstream_count từ lineage và đánh dấu hạn đánh giá lại Tier."""
        import engine as _eng
        rows = [dict(r) for r in self.con.execute("SELECT * FROM cfg_tables ORDER BY rowid")]
        by_name = {r["table_name"]: r for r in rows}
        pol = self.get_policy()
        th, force, up_max = pol["tier_thresholds"], pol["tier_force_tier1_flags"], pol["tier_upstream_of_tier1_max"]
        ds_mins = pol["tier_downstream_count_min"]
        rev_cfg = pol["tier_review"]
        rev_days = int(rev_cfg["interval_days"])
        criteria = ("c_downstream_user", "c_data_type", "c_deadline", "c_downstream_count", "c_usage")

        # Xây đồ thị ngược để đếm số bảng hạ nguồn (POL-10 / UC-01.O3)
        rev_edges = {}
        for r in rows:
            for u in (r.get("upstream") or "").split("|"):
                u = u.strip()
                if u:
                    rev_edges.setdefault(u, []).append(r["table_name"])

        def downstream_count(tbl_name):
            seen, todo = set(), list(rev_edges.get(tbl_name, []))
            while todo:
                d = todo.pop()
                if d not in seen and d != tbl_name:
                    seen.add(d)
                    todo.extend(rev_edges.get(d, []))
            return len(seen)

        ref_now = datetime.fromisoformat(now) if now else datetime.now(TZ_VN)
        if ref_now.tzinfo is None:
            ref_now = ref_now.replace(tzinfo=TZ_VN)

        memo = {}
        def calc_tier(name, visiting=None):
            if name in memo:
                return memo[name]
            visiting = set() if visiting is None else set(visiting)
            r = by_name[name]
            ds_cnt = downstream_count(name)
            ds_pts = _eng.score_downstream_count(ds_cnt, ds_mins)
            sc = sum(ds_pts if c == "c_downstream_count" else int(r[c] or 0) for c in criteria)
            if any(r.get(f) == 1 for f in force):
                auto_t = 1
                reason = "/".join(force)
            else:
                auto_t = 1 if sc >= th["1"] else 2 if sc >= th["2"] else 3 if sc >= th["3"] else 4
                reason = f"ngưỡng điểm ({sc}đ)"
            if name not in visiting:
                visiting.add(name)
                t1_downstream = []
                for other_name, other_row in by_name.items():
                    if other_name == name:
                        continue
                    ups = [u.strip() for u in (other_row["upstream"] or "").split("|") if u.strip()]
                    if name in ups:
                        eff_other = calc_tier(other_name, visiting)[1]
                        if eff_other == 1:
                            t1_downstream.append(other_name)
                if t1_downstream and auto_t > up_max:
                    auto_t = up_max
                    reason = f"kế thừa từ bảng hạ nguồn T1 ({', '.join(sorted(t1_downstream))})"
            if str(r["tier_override"] or "").strip():
                eff_t = int(str(r["tier_override"]).strip())
                ovr_rsn = str(r.get("tier_override_reason") or "").strip()
                eff_reason = f"override (tự tính T{auto_t}: {reason})" + (f" · lý do: {ovr_rsn}" if ovr_rsn else "")
            else:
                eff_t = auto_t
                eff_reason = reason
            memo[name] = (auto_t, eff_t, sc, eff_reason, ds_cnt, ds_pts)
            return memo[name]

        for r in rows:
            auto_t, eff_t, sc, reason, ds_cnt, ds_pts = calc_tier(r["table_name"])
            r["downstream_tables_count"] = ds_cnt
            r["c_downstream_count"] = ds_pts
            r["tier_score"] = sc
            r["auto_tier"] = auto_t
            r["effective_tier"] = eff_t
            r["computed_tier"] = eff_t
            r["tier_reason"] = reason
            # POL-09 (SM-06.T4): Đánh dấu đến hạn đánh giá lại Tier sau interval_days kể từ lần xác nhận
            review_due = int(r.get("tier_review_due") or 0)
            review_reason = str(r.get("tier_review_reason") or "")
            conf_at = str(r.get("tier_confirmed_at") or "").strip()
            if conf_at and not review_due:
                try:
                    cdt = datetime.fromisoformat(conf_at)
                    if cdt.tzinfo is None:
                        cdt = cdt.replace(tzinfo=TZ_VN)
                    if (ref_now - cdt).days >= rev_days:
                        review_due = 1
                        review_reason = f"interval_elapsed ({rev_days} ngày)"
                except ValueError as exc:
                    _LOGGER.warning("Bỏ qua tier_confirmed_at không hợp lệ cho bảng %s (%s): %s", r.get("table_name"), conf_at, exc)
            r["tier_review_due"] = review_due
            r["tier_review_reason"] = review_reason
        return rows

    @_locked
    def upsert_table(self, data, actor="unknown"):
        name = str(data["table_name"]).strip()
        if not IDENT_RE.match(name):
            raise ValueError(f"BUG-01: Tên bảng '{name}' không hợp lệ (chỉ gồm A-Z, a-z, 0-9, _ và bắt đầu bằng chữ cái hoặc _)")
        old = self.con.execute("SELECT * FROM cfg_tables WHERE table_name=?", (name,)).fetchone()
        before = dict(old) if old else None
        pol = self.get_policy()
        ovr_cfg = pol.get("tier_override") if isinstance(pol.get("tier_override"), dict) else {}
        rev_cfg = pol.get("tier_review") if isinstance(pol.get("tier_review"), dict) else {}
        now = _now()

        ovr_val = str(data.get("tier_override", "") or "").strip()
        ovr_reason = str(data.get("tier_override_reason", "") or "").strip()
        ovr_by = old["tier_override_by"] if old and "tier_override_by" in old.keys() else ""
        ovr_at = old["tier_override_at"] if old and "tier_override_at" in old.keys() else ""
        if ovr_val:
            if ovr_val not in ("1", "2", "3", "4"):
                raise ValueError(f"tier_override phải thuộc 1..4 hoặc để trống, nhận '{ovr_val}'")
            if ovr_cfg.get("allowed") is False:
                raise ValueError("Chính sách tier_override hiện không cho phép ghi đè Tier")
            if not ovr_reason and old and str(old["tier_override"] or "").strip() == ovr_val:
                ovr_reason = str(old["tier_override_reason"] or "").strip()
            if ovr_cfg.get("requires_reason", True) and not ovr_reason:
                raise ValueError("Ghi đè Tier (tier_override) bắt buộc phải nêu lý do (tier_override_reason)")
            if not old or str(old["tier_override"] or "").strip() != ovr_val or str(old["tier_override_reason"] or "").strip() != ovr_reason:
                ovr_by = (actor or "").strip() or "unknown"
                ovr_at = now
        else:
            ovr_reason, ovr_by, ovr_at = "", "", ""

        domain = str(data.get("domain") or (old["domain"] if old and "domain" in old.keys() else "an_sinh")).strip() or "an_sinh"
        conn_id = str(data.get("connection_id") if "connection_id" in data else (old["connection_id"] if old and "connection_id" in old.keys() else "") or "").strip()
        new_up = str(data.get("upstream", "") or "")

        # POL-09 (SM-06.T4): đánh dấu đánh giá lại Tier ngay khi lineage thay đổi
        conf_by = old["tier_confirmed_by"] if old and "tier_confirmed_by" in old.keys() else ""
        conf_at = old["tier_confirmed_at"] if old and "tier_confirmed_at" in old.keys() else ""
        rev_due = int(old["tier_review_due"] or 0) if old and "tier_review_due" in old.keys() else 0
        rev_reason = str(old["tier_review_reason"] or "") if old and "tier_review_reason" in old.keys() else ""
        affected_upstreams = set()
        if rev_cfg.get("on_lineage_change", True):
            old_ups = sorted(u.strip() for u in (old["upstream"] or "").split("|") if u.strip()) if old else []
            new_ups = sorted(u.strip() for u in new_up.split("|") if u.strip())
            if old and old_ups != new_ups:
                rev_due = 1
                rev_reason = "lineage_changed"
                affected_upstreams = set(old_ups) ^ set(new_ups)
            elif not old and new_ups:
                affected_upstreams = set(new_ups)

        vals = (
            name, ovr_val,
            int(data.get("c_downstream_user", 0) or 0), int(data.get("c_data_type", 0) or 0),
            int(data.get("c_deadline", 0) or 0), int(data.get("c_downstream_count", 0) or 0),
            int(data.get("c_usage", 0) or 0), int(data.get("regulator", 0) or 0),
            int(data.get("core", 0) or 0), new_up,
            str(data.get("owner", "")), str(data.get("deadline", "")), now, domain, conn_id,
            ovr_reason, ovr_by, ovr_at, conf_by, conf_at, rev_due, rev_reason,
        )
        self.con.execute(
            "INSERT OR REPLACE INTO cfg_tables(table_name,tier_override,c_downstream_user,c_data_type,c_deadline,"
            "c_downstream_count,c_usage,regulator,core,upstream,owner,deadline,updated_at,domain,connection_id,"
            "tier_override_reason,tier_override_by,tier_override_at,tier_confirmed_by,tier_confirmed_at,"
            "tier_review_due,tier_review_reason) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", vals
        )
        for up_tbl in sorted(affected_upstreams):
            self.con.execute(
                "UPDATE cfg_tables SET tier_review_due=1, tier_review_reason=? WHERE table_name=?",
                ("lineage_changed", up_tbl),
            )
        self._audit(
            "table", name, "update" if old else "create", before,
            {**data, "domain": domain, "connection_id": conn_id, "tier_override_reason": ovr_reason,
             "tier_override_by": ovr_by, "tier_override_at": ovr_at,
             # R-30 / POL-09: ghi lại các bảng upstream bị đánh dấu đánh giá lại Tier do lineage đổi
             # ponytail: khôi phục audit không gỡ cờ của các bảng này; steward gỡ bằng xác nhận Tier
             "tier_review_flagged": sorted(affected_upstreams)},
            actor,
        )
        self.con.commit()
        self.export_to_cfg_dir()

    @_locked
    def confirm_tier(self, table_name, actor="unknown", at=None):
        """POL-08 & POL-09 (UC-03.O1, SM-06.T2/T4): Chủ sở hữu xác nhận Tier kèm người & thời điểm; xóa cờ đến hạn đánh giá lại."""
        name = str(table_name or "").strip()
        old = self.con.execute("SELECT * FROM cfg_tables WHERE table_name=?", (name,)).fetchone()
        if not old:
            raise ValueError(f"Không tìm thấy bảng '{name}'")
        before = dict(old)
        ts = str(at).strip() if at else _now()
        act = (actor or "").strip() or "unknown"
        self.con.execute(
            "UPDATE cfg_tables SET tier_confirmed_by=?, tier_confirmed_at=?, tier_review_due=0, tier_review_reason='', updated_at=? WHERE table_name=?",
            (act, ts, ts, name),
        )
        after = dict(self.con.execute("SELECT * FROM cfg_tables WHERE table_name=?", (name,)).fetchone())
        self._audit("table", name, "confirm_tier", before, after, act)
        self.con.commit()
        return next(r for r in self.list_tables(now=ts) if r["table_name"] == name)

    @_locked
    def delete_table(self, name, actor="unknown"):
        old = self.con.execute("SELECT * FROM cfg_tables WHERE table_name=?", (name,)).fetchone()
        if not old:
            return False
        self.con.execute("DELETE FROM cfg_tables WHERE table_name=?", (name,))
        self._audit("table", name, "delete", dict(old), None, actor)
        self.con.commit()
        self.export_to_cfg_dir()
        return True

    @_locked
    def list_monitors(self):
        return [dict(r) for r in self.con.execute("SELECT * FROM cfg_monitors ORDER BY table_name, monitor_id")]

    @_locked
    def upsert_monitor(self, data, actor="unknown"):
        mid = str(data["monitor_id"]).strip()
        tbl_name = str(data["table_name"]).strip()
        if not IDENT_RE.match(tbl_name):
            raise ValueError(f"BUG-01: Tên bảng '{tbl_name}' không hợp lệ")
        old = self.con.execute("SELECT * FROM cfg_monitors WHERE monitor_id=?", (mid,)).fetchone()
        before = dict(old) if old else None
        method = str(data["method"]).strip()
        prm = data.get("params_json", data.get("params", "{}"))
        if isinstance(prm, dict):
            parsed_prm = prm
        else:
            try:
                parsed_prm = json.loads(prm or "{}")
            except json.JSONDecodeError as exc:
                raise ValueError(f"params_json: JSON không hợp lệ ({exc})") from exc
        validate_monitor_params(method, parsed_prm)
        prm_str = json.dumps(parsed_prm, ensure_ascii=False)
        vals = (
            mid, str(data.get("met_id", "")), str(data.get("alert_codes", "")),
            str(data["table_name"]), str(data.get("column_name", "")), str(data["metric"]),
            str(data.get("segment_key", "")), method, str(data.get("seasonality", "dow")),
            str(data.get("severity", "Trung bình")), str(data.get("tiers", "1|2")),
            str(data.get("consecutive_n", "")), prm_str, int(data.get("enabled", 1)), _now(),
        )
        self.con.execute("INSERT OR REPLACE INTO cfg_monitors VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", vals)
        self._audit("monitor", mid, "update" if old else "create", before, data, actor)
        self.con.commit()
        self.export_to_cfg_dir()

    @_locked
    def delete_monitor(self, mid, actor="unknown"):
        old = self.con.execute("SELECT * FROM cfg_monitors WHERE monitor_id=?", (mid,)).fetchone()
        if not old:
            return False
        self.con.execute("DELETE FROM cfg_monitors WHERE monitor_id=?", (mid,))
        self._audit("monitor", mid, "delete", dict(old), None, actor)
        self.con.commit()
        self.export_to_cfg_dir()
        return True

    @_locked
    def list_holidays(self):
        return [dict(r) for r in self.con.execute("SELECT * FROM cfg_holidays ORDER BY date")]

    @_locked
    def upsert_holiday(self, day, label, actor="unknown"):
        self.con.execute("INSERT OR REPLACE INTO cfg_holidays VALUES(?,?,?)", (day, label, _now()))
        self._audit("holiday", day, "upsert", None, {"date": day, "label": label}, actor)
        self.con.commit()
        self.export_to_cfg_dir()

    @_locked
    def delete_holiday(self, day, actor="unknown"):
        self.con.execute("DELETE FROM cfg_holidays WHERE date=?", (day,))
        self._audit("holiday", day, "delete", {"date": day}, None, actor)
        self.con.commit()
        self.export_to_cfg_dir()

    @_locked
    def list_schedules(self):
        return [dict(r) for r in self.con.execute("SELECT * FROM cfg_schedules ORDER BY job_name")]

    @_locked
    def upsert_schedule(self, data, actor="unknown"):
        name = data["job_name"]
        old = self.con.execute("SELECT * FROM cfg_schedules WHERE job_name=?", (name,)).fetchone()
        self.con.execute(
            "INSERT OR REPLACE INTO cfg_schedules VALUES(?,?,?,?,?,?,?,?)",
            (name, data["mode"], data["schedule_type"], data["run_time"],
             int(data.get("interval_hours", 24)), int(data.get("enabled", 1)),
             data.get("description", ""), _now()),
        )
        self._audit("schedule", name, "update" if old else "create", dict(old) if old else None, data, actor)
        self.con.commit()

    @_locked
    def list_maintenance(self):
        return [dict(r) for r in self.con.execute("SELECT * FROM cfg_maintenance_windows ORDER BY start_date DESC")]

    @_locked
    def add_maintenance(self, start_date, end_date, table_name, reason, actor="unknown"):
        cur = self.con.execute(
            "INSERT INTO cfg_maintenance_windows(start_date,end_date,table_name,reason,updated_at) VALUES(?,?,?,?,?)",
            (start_date, end_date, table_name or "*", reason, _now()),
        )
        self._audit("maintenance", cur.lastrowid, "create", None,
                    {"start_date": start_date, "end_date": end_date, "table_name": table_name, "reason": reason}, actor)
        self.con.commit()
        self.export_to_cfg_dir()
        return cur.lastrowid

    @_locked
    def delete_maintenance(self, mid, actor="unknown"):
        self.con.execute("DELETE FROM cfg_maintenance_windows WHERE id=?", (int(mid),))
        self._audit("maintenance", mid, "delete", {"id": mid}, None, actor)
        self.con.commit()
        self.export_to_cfg_dir()

    # ---------- CFG-05: Kênh thông báo & chống gửi trùng ----------
    VALID_CHANNEL_TYPES = ("local_outbox", "webhook", "email", "ticket", "label_downstream")
    FORBIDDEN_SECRET_KEYS = ("password", "smtp_password", "token", "webhook_token", "api_key", "secret")

    @_locked
    def list_channels(self):
        return [dict(r) for r in self.con.execute("SELECT * FROM cfg_channels ORDER BY priority, id")]

    @_locked
    def upsert_channel(self, data, actor="unknown"):
        for fk in self.FORBIDDEN_SECRET_KEYS:
            if data.get(fk):
                raise ValueError(f"Không được lưu bí mật '{fk}' trong config.db; chỉ khai báo tên biến môi trường ở secret_env_var")
        pri = str(data.get("priority", "")).strip()
        if pri not in ("P1", "P2", "P3", "P4"):
            raise ValueError("priority phải thuộc P1..P4")
        ctype = str(data.get("channel_type", "")).strip()
        if ctype not in self.VALID_CHANNEL_TYPES:
            raise ValueError(f"channel_type phải thuộc {self.VALID_CHANNEL_TYPES}")
        target = str(data.get("target", "")).strip()
        if not target:
            raise ValueError("target không được để trống")
        if ctype == "webhook":
            # BUG-02 / Q-38: Chống SSRF cho URL webhook — bắt buộc http(s), allowlist khi có DQ_WEBHOOK_ALLOWED_HOSTS hoặc ở production
            parsed = urllib.parse.urlparse(target)
            host = (parsed.hostname or "").lower()
            if parsed.scheme not in ("http", "https") or not host:
                raise ValueError("URL webhook phải dùng giao thức http:// hoặc https:// và có hostname hợp lệ")
            allow_env = (os.environ.get("DQ_WEBHOOK_ALLOWED_HOSTS") or "").strip()
            is_prod = os.environ.get("DQ_LAB_MODE", "1").strip().lower() in ("0", "false", "no")
            if is_prod and not allow_env:
                raise ValueError("Ở chế độ production (DQ_LAB_MODE=0) bắt buộc cấu hình DQ_WEBHOOK_ALLOWED_HOSTS cho webhook")
            if allow_env:
                allowed = {h.strip().lower() for h in allow_env.split(",") if h.strip()}
                if host not in allowed:
                    raise ValueError(f"Host webhook '{host}' không nằm trong danh sách cho phép DQ_WEBHOOK_ALLOWED_HOSTS")
        dedup = int(data.get("dedup_minutes", 60) or 0)
        if dedup < 0:
            raise ValueError("dedup_minutes phải >= 0")
        env_var = str(data.get("secret_env_var", "") or "").strip()
        if env_var and not all(ch.isalnum() or ch == "_" for ch in env_var):
            raise ValueError("secret_env_var chỉ được chứa tên biến môi trường (A-Z, 0-9, _)")
        owner_pat = str(data.get("owner_pattern", "*") or "*").strip()
        enabled = int(data.get("enabled", 1))
        now = _now()
        cid = data.get("id")
        if cid:
            old = self.con.execute("SELECT * FROM cfg_channels WHERE id=?", (int(cid),)).fetchone()
            before = dict(old) if old else None
            self.con.execute(
                "UPDATE cfg_channels SET priority=?, channel_type=?, owner_pattern=?, target=?, secret_env_var=?, "
                "dedup_minutes=?, enabled=?, updated_at=? WHERE id=?",
                (pri, ctype, owner_pat, target, env_var, dedup, enabled, now, int(cid)),
            )
            action = "update"
        else:
            before = None
            cur = self.con.execute(
                "INSERT INTO cfg_channels(priority,channel_type,owner_pattern,target,secret_env_var,dedup_minutes,enabled,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (pri, ctype, owner_pat, target, env_var, dedup, enabled, now),
            )
            cid = cur.lastrowid
            action = "create"
        after = {"id": int(cid), "priority": pri, "channel_type": ctype, "owner_pattern": owner_pat,
                 "target": target, "secret_env_var": env_var, "dedup_minutes": dedup, "enabled": enabled}
        self._audit("channel", cid, action, before, after, actor)
        self.con.commit()
        return after

    @_locked
    def delete_channel(self, cid, actor="unknown"):
        old = self.con.execute("SELECT * FROM cfg_channels WHERE id=?", (int(cid),)).fetchone()
        if not old:
            return False
        self.con.execute("DELETE FROM cfg_channels WHERE id=?", (int(cid),))
        self._audit("channel", cid, "delete", dict(old), None, actor)
        self.con.commit()
        return True

    @staticmethod
    def filter_dedup_channels(channels, priority, owner, dedup_history, now_iso):
        """CFG-05: Lọc kênh khớp (priority, owner) và loại bỏ kênh đã gửi trong cửa sổ dedup_minutes."""
        now_dt = datetime.fromisoformat(now_iso)
        if now_dt.tzinfo is None:
            now_dt = now_dt.replace(tzinfo=TZ_VN)
        matched = []
        for ch in channels:
            if not ch.get("enabled") or ch.get("priority") != priority:
                continue
            pat = (ch.get("owner_pattern") or "*").strip()
            if pat != "*" and pat != owner:
                continue
            key = (ch.get("id"), priority, owner, ch.get("target"))
            dedup_min = int(ch.get("dedup_minutes") or 0)
            last_iso = dedup_history.get(key)
            if dedup_min > 0 and last_iso:
                last_dt = datetime.fromisoformat(last_iso)
                if last_dt.tzinfo is None:
                    last_dt = last_dt.replace(tzinfo=TZ_VN)
                if (now_dt - last_dt).total_seconds() / 60.0 < dedup_min:
                    continue
            matched.append((ch, key))
        return matched

    @_locked
    def list_audit(self, limit=50):
        return [dict(r) for r in self.con.execute("SELECT * FROM cfg_audit_log ORDER BY id DESC LIMIT ?", (limit,))]

    @_locked
    def restore_audit(self, audit_id, actor="unknown", sources_path=None):
        """CFG-07: Khôi phục giá trị before_json của 1 bản ghi audit và ghi lại thao tác khôi phục vào audit."""
        row = self.con.execute("SELECT * FROM cfg_audit_log WHERE id=?", (int(audit_id),)).fetchone()
        if not row:
            raise ValueError(f"Không tìm thấy bản ghi audit #{audit_id}")
        if not row["before_json"]:
            raise ValueError(f"Bản ghi audit #{audit_id} không có giá trị before_json để khôi phục")
        before_val = json.loads(row["before_json"])
        entity = row["entity"]
        eid = row["entity_id"]
        now = _now()

        if entity == "monitor":
            cur_row = self.con.execute("SELECT * FROM cfg_monitors WHERE monitor_id=?", (eid,)).fetchone()
            cur_before = dict(cur_row) if cur_row else None
            method = str(before_val["method"]).strip()
            prm = before_val.get("params_json", before_val.get("params", "{}"))
            parsed_prm = prm if isinstance(prm, dict) else json.loads(prm or "{}")
            validate_monitor_params(method, parsed_prm)
            self.con.execute(
                "INSERT OR REPLACE INTO cfg_monitors VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (eid, str(before_val.get("met_id", "")), str(before_val.get("alert_codes", "")),
                 str(before_val["table_name"]), str(before_val.get("column_name", "")), str(before_val["metric"]),
                 str(before_val.get("segment_key", "")), method, str(before_val.get("seasonality", "dow")),
                 str(before_val.get("severity", "Trung bình")), str(before_val.get("tiers", "1|2")),
                 str(before_val.get("consecutive_n", "")), json.dumps(parsed_prm, ensure_ascii=False),
                 int(before_val.get("enabled", 1)), now),
            )
            new_aid = self._audit("monitor", eid, f"restore#{audit_id}", cur_before, before_val, actor)
            self.con.commit()
            self.export_to_cfg_dir()
        elif entity == "table":
            cur_row = self.con.execute("SELECT * FROM cfg_tables WHERE table_name=?", (eid,)).fetchone()
            cur_before = dict(cur_row) if cur_row else None
            def _pick(col, default=""):
                if col in before_val:
                    return before_val[col]
                if cur_before and col in cur_before:
                    return cur_before[col]
                return default
            self.con.execute(
                "INSERT OR REPLACE INTO cfg_tables(table_name,tier_override,c_downstream_user,c_data_type,c_deadline,"
                "c_downstream_count,c_usage,regulator,core,upstream,owner,deadline,updated_at,domain,connection_id,"
                "tier_override_reason,tier_override_by,tier_override_at,tier_confirmed_by,tier_confirmed_at,"
                "tier_review_due,tier_review_reason) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (eid, str(before_val.get("tier_override", "") or ""),
                 int(before_val.get("c_downstream_user", 0) or 0), int(before_val.get("c_data_type", 0) or 0),
                 int(before_val.get("c_deadline", 0) or 0), int(before_val.get("c_downstream_count", 0) or 0),
                 int(before_val.get("c_usage", 0) or 0), int(before_val.get("regulator", 0) or 0),
                 int(before_val.get("core", 0) or 0), str(before_val.get("upstream", "") or ""),
                 str(before_val.get("owner", "") or ""), str(before_val.get("deadline", "") or ""), now,
                 str(_pick("domain", "an_sinh") or "an_sinh"),
                 str(_pick("connection_id", "") or ""),
                 str(_pick("tier_override_reason", "") or ""),
                 str(_pick("tier_override_by", "") or ""),
                 str(_pick("tier_override_at", "") or ""),
                 str(_pick("tier_confirmed_by", "") or ""),
                 str(_pick("tier_confirmed_at", "") or ""),
                 int(_pick("tier_review_due", 0) or 0),
                 str(_pick("tier_review_reason", "") or "")),
            )
            new_aid = self._audit("table", eid, f"restore#{audit_id}", cur_before, before_val, actor)
            self.con.commit()
            self.export_to_cfg_dir()
        elif entity == "default" and eid in self.get_policy_meta():
            # Bản ghi audit cũ của khóa đã chuyển sang chính sách vận hành: khôi phục vào cfg_policy
            new_aid = self.set_policy(eid, before_val, actor, action=f"restore#{audit_id}")
        elif entity == "default":
            validate_default_value(eid, before_val, self.get_dec_meta())
            cur_row = self.con.execute("SELECT value_json FROM cfg_defaults WHERE key=?", (eid,)).fetchone()
            cur_before = json.loads(cur_row["value_json"]) if cur_row else None
            self.con.execute("INSERT OR REPLACE INTO cfg_defaults VALUES(?,?,?)",
                             (eid, json.dumps(before_val, ensure_ascii=False), now))
            new_aid = self._audit("default", eid, f"restore#{audit_id}", cur_before, before_val, actor)
            self.con.commit()
            self.export_to_cfg_dir()
        elif entity == "policy":
            new_aid = self.set_policy(eid, before_val, actor, action=f"restore#{audit_id}")
        elif entity == "channel":
            cur_row = self.con.execute("SELECT * FROM cfg_channels WHERE id=?", (int(eid),)).fetchone()
            cur_before = dict(cur_row) if cur_row else None
            self.con.execute(
                "INSERT OR REPLACE INTO cfg_channels(id,priority,channel_type,owner_pattern,target,secret_env_var,dedup_minutes,enabled,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (int(eid), before_val["priority"], before_val["channel_type"], before_val.get("owner_pattern", "*"),
                 before_val["target"], before_val.get("secret_env_var", ""), int(before_val.get("dedup_minutes", 60)),
                 int(before_val.get("enabled", 1)), now),
            )
            new_aid = self._audit("channel", eid, f"restore#{audit_id}", cur_before, before_val, actor)
            self.con.commit()
        elif entity == "schedule":
            cur_row = self.con.execute("SELECT * FROM cfg_schedules WHERE job_name=?", (eid,)).fetchone()
            cur_before = dict(cur_row) if cur_row else None
            self.con.execute(
                "INSERT OR REPLACE INTO cfg_schedules VALUES(?,?,?,?,?,?,?,?)",
                (eid, before_val["mode"], before_val["schedule_type"], before_val["run_time"],
                 int(before_val.get("interval_hours", 24)), int(before_val.get("enabled", 1)),
                 before_val.get("description", ""), now),
            )
            new_aid = self._audit("schedule", eid, f"restore#{audit_id}", cur_before, before_val, actor)
            self.con.commit()
        elif entity == "sources":
            sp = Path(sources_path) if sources_path else (Path(__file__).resolve().parent.parent / "dq_ew" / "sources.json")
            cur_before = json.loads(sp.read_text("utf-8")) if sp.exists() else None
            self._reject_credentials(before_val)
            sp.write_text(json.dumps(before_val, ensure_ascii=False, indent=2) + "\n", "utf-8")
            new_aid = self._audit("sources", sp.name, f"restore#{audit_id}", cur_before, before_val, actor)
            self.con.commit()
        else:
            raise ValueError(f"Không hỗ trợ khôi phục cho đối tượng '{entity}'")
        return {"restored_audit_id": int(audit_id), "new_audit_id": new_aid, "entity": entity, "entity_id": eid}

    # ---------- CFG-06: Khai báo nguồn dữ liệu pha 2 (dq_ew/sources.json) ----------
    FORBIDDEN_CRED_KEYS = {"password", "passwd", "user", "username", "api_key", "token", "secret", "dsn", "connection_string"}

    @classmethod
    def _reject_credentials(cls, obj, path=""):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if str(k).lower() in cls.FORBIDDEN_CRED_KEYS:
                    raise ValueError(f"Không được lưu thông tin đăng nhập '{path}{k}' trong sources.json")
                cls._reject_credentials(v, f"{path}{k}.")
        elif isinstance(obj, list):
            for i, item in enumerate(obj):
                cls._reject_credentials(item, f"{path}[{i}].")

    def get_sources(self, sources_path=None):
        sp = Path(sources_path) if sources_path else (Path(__file__).resolve().parent.parent / "dq_ew" / "sources.json")
        if not sp.exists():
            return {}
        return json.loads(sp.read_text("utf-8"))

    @_locked
    def save_sources(self, data, sources_path=None, actor="unknown"):
        if not isinstance(data, dict):
            raise ValueError("sources.json phải là đối tượng JSON")
        self._reject_credentials(data)
        for tbl, spec in data.items():
            if tbl.startswith("_"):
                continue
            if not IDENT_RE.match(str(tbl)):
                raise ValueError(f"sources.{tbl}: tên bảng không hợp lệ theo chuẩn định danh R-05")
            if not isinstance(spec, dict):
                raise ValueError(f"sources.{tbl}: phải là object khai báo bảng")
            for scalar_k in ("schema", "partition_column", "key_column"):
                if scalar_k in spec and spec[scalar_k]:
                    if not isinstance(spec[scalar_k], str) or not IDENT_RE.match(spec[scalar_k]):
                        raise ValueError(f"sources.{tbl}.{scalar_k}: định danh '{spec[scalar_k]}' không hợp lệ")
            for list_k in ("null_columns", "distinct_columns", "numeric_columns", "category_columns"):
                if list_k in spec:
                    if not isinstance(spec[list_k], list) or any(not isinstance(x, str) or not IDENT_RE.match(x) for x in spec[list_k]):
                        raise ValueError(f"sources.{tbl}.{list_k}: phải là danh sách định danh cột hợp lệ")
            if "segment_columns" in spec:
                sc = spec["segment_columns"]
                if not isinstance(sc, dict) or any(not isinstance(k, str) or not IDENT_RE.match(k) or not isinstance(v, str) or not IDENT_RE.match(v) for k, v in sc.items()):
                    raise ValueError(f"sources.{tbl}.segment_columns: định danh cột/tập phân đoạn không hợp lệ")
            if "sync_fields" in spec:
                sf = spec["sync_fields"]
                if not isinstance(sf, dict) or any(not isinstance(v, str) or not IDENT_RE.match(v) for v in sf.values()):
                    raise ValueError(f"sources.{tbl}.sync_fields: phải là object ánh xạ tên cột hợp lệ")
            if "rules" in spec:
                rl = spec["rules"]
                if not isinstance(rl, dict):
                    raise ValueError(f"sources.{tbl}.rules: phải là object")
                for rk, rv in rl.items():
                    if isinstance(rv, dict) and rv.get("column") and (not isinstance(rv["column"], str) or not IDENT_RE.match(rv["column"])):
                        raise ValueError(f"sources.{tbl}.rules.{rk}.column: định danh cột không hợp lệ")
        sp = Path(sources_path) if sources_path else (Path(__file__).resolve().parent.parent / "dq_ew" / "sources.json")
        before = json.loads(sp.read_text("utf-8")) if sp.exists() else None
        sp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
        self._audit("sources", sp.name, "update", before, data, actor)
        self.con.commit()
        return data

    # ---------- Kết nối đa CSDL (cfg_connections) ----------
    @_locked
    def list_connections(self):
        return [dict(r) for r in self.con.execute("SELECT * FROM cfg_connections ORDER BY domain, conn_id")]

    @_locked
    def upsert_connection(self, data, actor="unknown"):
        for fk in set(self.FORBIDDEN_SECRET_KEYS) | set(self.FORBIDDEN_CRED_KEYS):
            if data.get(fk):
                raise ValueError(f"Không được lưu bí mật '{fk}' trong config.db; chỉ khai báo tên biến môi trường ở auth_env_var")
        cid = str(data.get("conn_id", "")).strip()
        if not cid or not IDENT_RE.match(cid):
            raise ValueError("conn_id không hợp lệ (chỉ gồm A-Z, a-z, 0-9, _, . và bắt đầu bằng chữ cái hoặc _)")
        db_type = str(data.get("db_type", "")).strip().lower()
        db_adapters.get_adapter(db_type)  # validate dialect
        env_var = str(data.get("auth_env_var", "") or "").strip()
        if env_var and not all(ch.isalnum() or ch == "_" for ch in env_var):
            raise ValueError("auth_env_var chỉ được chứa tên biến môi trường (A-Z, 0-9, _)")
        old = self.con.execute("SELECT * FROM cfg_connections WHERE conn_id=?", (cid,)).fetchone()
        before = dict(old) if old else None
        port_raw = data.get("port", db_adapters.get_adapter(db_type).default_port)
        rec = {
            "conn_id": cid,
            "db_type": db_type,
            "host": str(data.get("host", "") or "").strip(),
            "port": int(port_raw or 0),
            "database_name": str(data.get("database_name", "") or "").strip(),
            "schema_name": str(data.get("schema_name", "") or "").strip(),
            "auth_env_var": env_var,
            "domain": str(data.get("domain", "an_sinh") or "an_sinh").strip(),
            "local_sqlite_path": str(data.get("local_sqlite_path", "") or "").strip(),
            "enabled": int(data.get("enabled", 1)),
            "description": str(data.get("description", "") or "").strip(),
            "updated_at": _now(),
        }
        self.con.execute(
            "INSERT OR REPLACE INTO cfg_connections(conn_id,db_type,host,port,database_name,schema_name,"
            "auth_env_var,domain,local_sqlite_path,enabled,description,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (rec["conn_id"], rec["db_type"], rec["host"], rec["port"], rec["database_name"], rec["schema_name"],
             rec["auth_env_var"], rec["domain"], rec["local_sqlite_path"], rec["enabled"], rec["description"], rec["updated_at"]),
        )
        self._audit("connection", cid, "update" if old else "create", before, rec, actor)
        self.con.commit()
        return rec

    @_locked
    def delete_connection(self, conn_id, actor="unknown"):
        old = self.con.execute("SELECT * FROM cfg_connections WHERE conn_id=?", (conn_id,)).fetchone()
        if not old:
            return False
        self.con.execute("DELETE FROM cfg_connections WHERE conn_id=?", (conn_id,))
        self._audit("connection", conn_id, "delete", dict(old), None, actor)
        self.con.commit()
        return True

    @_locked
    def resolve_connection_for_table(self, table_name):
        """SPEC-G3: Ưu tiên connection_id gắn trực tiếp ở cfg_tables (hoặc cfg_assets), dự phòng theo domain."""
        tbl = self.con.execute("SELECT connection_id, domain FROM cfg_tables WHERE table_name=?", (table_name,)).fetchone()
        cid = (tbl["connection_id"] or "").strip() if tbl and "connection_id" in tbl.keys() else ""
        if not cid:
            ast_row = self.con.execute("SELECT spec_json FROM cfg_assets WHERE table_name=? LIMIT 1", (table_name,)).fetchone()
            if ast_row:
                cid = str(json.loads(ast_row["spec_json"]).get("connection_id") or "").strip()
        if cid:
            c = self.con.execute("SELECT * FROM cfg_connections WHERE conn_id=?", (cid,)).fetchone()
            if c:
                return dict(c)
        dom = (tbl["domain"] if tbl and "domain" in tbl.keys() else "an_sinh") or "an_sinh"
        c = self.con.execute("SELECT * FROM cfg_connections WHERE domain=? ORDER BY conn_id LIMIT 1", (dom,)).fetchone()
        return dict(c) if c else None

    # ---------- Đặc tả tài sản chỉ đọc (cfg_assets — SP-1 / DEC-SPEC-01) ----------
    @staticmethod
    def _decode_asset_row(r):
        if not r:
            return None
        return {
            "asset_fqn": r["asset_fqn"],
            "table_name": r["table_name"],
            "spec": json.loads(r["spec_json"]),
            "provenance": json.loads(r["provenance_json"] or "{}"),
            "source": r["source"],
            "source_version": r["source_version"],
            "synced_at": r["synced_at"],
            "valid": bool(r["valid"]),
            "errors": json.loads(r["errors_json"] or "[]"),
            "status": r["status"],
        }

    @_locked
    def list_assets(self, include_missing=True):
        q = "SELECT * FROM cfg_assets" + ("" if include_missing else " WHERE status='active'") + " ORDER BY asset_fqn"
        return [self._decode_asset_row(r) for r in self.con.execute(q)]

    @_locked
    def get_asset(self, asset_fqn):
        r = self.con.execute("SELECT * FROM cfg_assets WHERE asset_fqn=? OR table_name=? LIMIT 1", (asset_fqn, asset_fqn)).fetchone()
        return self._decode_asset_row(r)

    @_locked
    def sync_upsert_asset(self, rec, actor="asset_sync"):
        """Chỉ job đồng bộ gọi; ghi đặc tả tài sản vào bảng chỉ đọc cfg_assets."""
        if isinstance(rec, asset_spec.AssetSpecRecord):
            fqn = rec.asset_fqn
            tname = rec.table_name
            spec = rec.spec
            prov = rec.provenance
            src = rec.source
            ver = rec.source_version
            synced_at = rec.synced_at
            valid = bool(rec.valid)
            errs = list(rec.errors)
            status = rec.status or "active"
        else:
            spec = dict(rec["spec"])
            errs = list(rec.get("errors") if rec.get("errors") is not None else asset_spec.validate_asset_spec(spec))
            fqn = str(rec.get("asset_fqn") or spec.get("asset_fqn") or "")
            tname = str(rec.get("table_name") or asset_spec.infer_table_name(spec))
            prov = dict(rec.get("provenance") or {})
            src = str(rec.get("source") or "file")
            ver = str(rec.get("source_version") or "")
            synced_at = str(rec.get("synced_at") or asset_spec.now_iso())
            valid = bool(rec.get("valid", len(errs) == 0))
            status = str(rec.get("status") or "active")

        old = self.con.execute("SELECT asset_fqn, source_version, valid, status FROM cfg_assets WHERE asset_fqn=?", (fqn,)).fetchone()
        self.con.execute(
            "INSERT OR REPLACE INTO cfg_assets(asset_fqn,table_name,spec_json,provenance_json,source,source_version,"
            "synced_at,valid,errors_json,status) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                fqn, tname, json.dumps(spec, ensure_ascii=False), json.dumps(prov, ensure_ascii=False),
                src, ver, synced_at, 1 if valid else 0, json.dumps(errs, ensure_ascii=False), status,
            ),
        )
        self._audit(
            "asset", fqn, "update" if old else "create",
            dict(old) if old else None,
            {"asset_fqn": fqn, "source": src, "source_version": ver, "valid": valid, "status": status},
            actor,
        )
        self.con.commit()
        return self.get_asset(fqn)

    @_locked
    def mark_asset_missing(self, asset_fqn, synced_at=None, actor="asset_sync"):
        old = self.con.execute("SELECT * FROM cfg_assets WHERE asset_fqn=?", (asset_fqn,)).fetchone()
        if not old:
            return False
        ts = synced_at or asset_spec.now_iso()
        self.con.execute("UPDATE cfg_assets SET status='missing', synced_at=? WHERE asset_fqn=?", (ts, asset_fqn))
        self._audit("asset", asset_fqn, "mark_missing", {"status": old["status"]}, {"status": "missing"}, actor)
        self.con.commit()
        return True

    @_locked
    def sync_assets_from_source(self, spec_source, source_name=None, actor="asset_sync"):
        """Đồng bộ danh sách AssetSpecRecord từ nguồn vào cfg_assets; đánh dấu missing nếu biến mất khỏi nguồn đó."""
        records = spec_source.list_specs()
        seen_fqns = set()
        inferred_src = source_name or (records[0].source if records else None)
        for rec in records:
            self.sync_upsert_asset(rec, actor=actor)
            seen_fqns.add(rec.asset_fqn)
        missing_count = 0
        if inferred_src:
            for row in self.con.execute("SELECT asset_fqn FROM cfg_assets WHERE source=? AND status='active'", (inferred_src,)).fetchall():
                if row["asset_fqn"] not in seen_fqns:
                    if self.mark_asset_missing(row["asset_fqn"], actor=actor):
                        missing_count += 1
        return {"synced": len(records), "marked_missing": missing_count}
