"""Engine cảnh báo sớm: kho chỉ số (SQLite), cấu hình, Tier, đánh giá monitor, sự cố, báo cáo."""
import csv
import difflib
import hashlib
import json
import logging
import math
import os
import re
import secrets
import shutil
import sqlite3
import statistics as st
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import batch_lifecycle
import detect
import dashboard
import eta_strategy
import eta_uncertainty
import ml_layer

logger = logging.getLogger("dq_ew")
TZ_VN = timezone(timedelta(hours=7))


def now_vn():
    """Thời điểm hiện tại theo múi giờ +07:00 (RB-07)."""
    return datetime.now(TZ_VN)


def now_vn_iso():
    return now_vn().isoformat(timespec="seconds")

HERE = Path(__file__).parent
CRITERIA = ["c_downstream_user", "c_data_type", "c_deadline", "c_downstream_count", "c_usage"]
POSITIVE = ("WARN", "FAIL")
CLOSED = "đã xử lý"
CLOSE_REASONS = ("đã sửa", "báo động giả", "thay đổi có chủ đích", "không xử lý")
CONFIG_FILES = ("defaults.json", "policy.json", "tables.csv", "monitors.csv", "holidays.csv")
OPTIONAL_CONFIG_FILES = ("maintenance.csv",)

SCHEMA = """
CREATE TABLE IF NOT EXISTS metric_point(
  table_name TEXT, column_name TEXT DEFAULT '', metric TEXT, segment_key TEXT DEFAULT '',
  observed_for TEXT, collected_at TEXT, value REAL, numerator REAL, denominator REAL, payload TEXT,
  excluded INTEGER DEFAULT 0, is_final INTEGER DEFAULT 0, injected INTEGER DEFAULT 0, evaluated INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_mp_key ON metric_point(table_name, column_name, metric, segment_key, observed_for);
CREATE INDEX IF NOT EXISTS ix_mp_col ON metric_point(evaluated, collected_at);
CREATE TABLE IF NOT EXISTS monitor_state(
  monitor_id TEXT PRIMARY KEY,
  mode TEXT DEFAULT 'ACTIVE',
  baseline_reset_at TEXT,
  learned_points INTEGER DEFAULT 0,
  last_evaluated_at TEXT,
  false_alarms_in_window INTEGER DEFAULT 0,
  shadow_forced INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS result(
  monitor_id TEXT, point_id INTEGER, table_name TEXT, column_name TEXT, metric TEXT, segment_key TEXT,
  observed_for TEXT, collected_at TEXT, status TEXT, mode TEXT, value REAL, lo REAL, hi REAL, score REAL,
  detail TEXT, injected INTEGER, incident_id INTEGER);
CREATE INDEX IF NOT EXISTS ix_res ON result(monitor_id, segment_key, collected_at);
CREATE TABLE IF NOT EXISTS incident(
  id INTEGER PRIMARY KEY, table_name TEXT, monitor_ids TEXT, parent_id INTEGER, severity TEXT, priority TEXT,
  status TEXT, opened_at TEXT, first_anomaly_at TEXT, last_anomaly_for TEXT,
  closed_at TEXT, close_reason TEXT, root_cause TEXT, assignee TEXT, acked_at TEXT,
  suggest_close INTEGER DEFAULT 0, overdue INTEGER DEFAULT 0,
  overdue_at TEXT, escalated INTEGER DEFAULT 0, escalated_at TEXT, escalated_to TEXT);
CREATE TABLE IF NOT EXISTS incident_event(
  incident_id INTEGER, at TEXT, action TEXT, actor TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS notification(incident_id INTEGER, at TEXT, priority TEXT, channel TEXT, owner TEXT, message TEXT);
CREATE TABLE IF NOT EXISTS ground_truth(episode INTEGER PRIMARY KEY, label TEXT, start TEXT, end TEXT);
CREATE TABLE IF NOT EXISTS collection_error(
  id INTEGER PRIMARY KEY, at TEXT, source_name TEXT, table_name TEXT,
  observed_for TEXT, reason TEXT, detail TEXT);
"""


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def dt(s):
    return datetime.fromisoformat(s)


_NOTIFY_ALLOWED_META_KEYS = frozenset({
    "notification_rowid", "incident_id", "at", "dispatched_at", "priority", "channel",
    "owner", "message", "transport", "table_name", "column_name", "monitor_id",
    "metric", "value", "lo", "hi", "score", "tier", "recipients", "digest_date",
    "report_week", "count", "items", "roles", "owners", "route", "pending_roles",
    "status", "observed_for",
})
_PII_CONTEXT_CCCD_RE = re.compile(r"(?i)(\b(?:cccd|cmnd|so_dinh_danh|id_congdan|ma_dinh_danh)\s*[:=#]?\s*)\d{12}\b")
_PII_PHONE_RE = re.compile(r"(?i)(\b(?:sdt|so_dien_thoai|phone|tel)\s*[:=#]?\s*)?(\b0(?:3|5|7|8|9)\d{8}\b)")
_PII_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PII_ROW_KV_RE = re.compile(r"(?i)\b(?:ho_ten|dia_chi|raw_rows|sample_rows|records)\s*[:=]\s*[^,;|\n]+")
_LOCAL_NOTIF_SALT = secrets.token_hex(16)


def _hash_user_id(raw_uid):
    salt = os.environ.get("DQ_PII_SALT") or _LOCAL_NOTIF_SALT
    return "usr_" + hashlib.sha256(f"{salt}:{raw_uid}".encode("utf-8")).hexdigest()[:16]


def sanitize_notification_message(message, mode="aggregate_only"):
    """POL-04 (UC-42.O7, R-25): Lược bỏ PII/dữ liệu dòng khỏi chuỗi thông báo mà không làm hỏng số liệu tổng hợp 12 chữ số."""
    text = str(message or "")
    if str(mode or "aggregate_only").strip() != "aggregate_only":
        return text
    text = _PII_CONTEXT_CCCD_RE.sub(r"\1[REDACTED_ID]", text)
    text = _PII_PHONE_RE.sub(lambda m: (m.group(1) or "") + "[REDACTED_PHONE]", text)
    text = _PII_EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    text = _PII_ROW_KV_RE.sub("[REDACTED_FIELD]", text)
    return text


def sanitize_notification_metadata(metadata, mode="aggregate_only"):
    """POL-04 (UC-42.O7, R-25): Duyệt đệ quy mọi dict/list lồng, chỉ giữ khóa tổng hợp được phép; loại bỏ dữ liệu dòng thô."""
    if not isinstance(metadata, dict):
        return {}
    if str(mode or "aggregate_only").strip() != "aggregate_only":
        return dict(metadata)

    def _clean_val(val):
        if isinstance(val, str):
            return sanitize_notification_message(val, mode)
        if isinstance(val, dict):
            return {k: _clean_val(v) for k, v in val.items() if k in _NOTIFY_ALLOWED_META_KEYS}
        if isinstance(val, list):
            return [_clean_val(it) for it in val]
        return val

    return {k: _clean_val(v) for k, v in metadata.items() if k in _NOTIFY_ALLOWED_META_KEYS}


def score_downstream_count(count, rubric=None):
    """POL-10 (UC-01.O3, Q-43.2): Quy đổi số bảng phía sau theo lineage thành điểm 0..3 theo thang tier_rubric."""
    n = max(0, int(count or 0))
    if isinstance(rubric, dict):
        dc = rubric.get("c_downstream_count")
        if isinstance(dc, dict) and dc:
            parsed = []
            for k_str, desc in dc.items():
                try:
                    pts = int(k_str)
                except ValueError:
                    continue
                nums = [int(x) for x in re.findall(r"\d+", str(desc))]
                if pts == 0 or not nums:
                    parsed.append((0, 0, pts))
                elif len(nums) >= 2:
                    parsed.append((nums[0], nums[1], pts))
                else:
                    parsed.append((nums[0], None, pts))
            if parsed:
                parsed.sort(key=lambda x: x[2], reverse=True)
                for lo, hi, pts in parsed:
                    if n >= lo and (hi is None or n <= hi):
                        return pts
    # Fallback đọc từ dq_ew/policy.json nếu chưa truyền rubric (R-28)
    if rubric is None:
        pol_p = HERE / "policy.json"
        if pol_p.exists():
            default_rub = json.loads(pol_p.read_text("utf-8")).get("tier_rubric")
            if isinstance(default_rub, dict) and default_rub.get("c_downstream_count"):
                return score_downstream_count(n, default_rub)
    return 0 if n <= 0 else 1 if n <= 2 else 2 if n <= 5 else 3


class Engine:
    def __init__(self, db=":memory:", cfg_dir=HERE, feature_flags=None, eta_cfg_overrides=None):
        self.con = sqlite3.connect(db)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(SCHEMA)
        self._migrate_schema()
        self.cfg_dir = Path(cfg_dir)
        self.d = json.loads((self.cfg_dir / "defaults.json").read_text("utf-8"))
        # Chính sách vận hành (Tier, ưu tiên, SLA, thông báo) tách ở policy.json; khóa trùng thì policy.json thắng
        pol_path = self.cfg_dir / "policy.json"
        if not pol_path.exists():
            pol_path = HERE / "policy.json"
        self.d.update(json.loads(pol_path.read_text("utf-8")))
        if isinstance(feature_flags, dict):
            spm02_1_keys = set((self.d.get("spm02_1") or {}).keys())
            spm03_keys = set((self.d.get("spm03") or {}).keys())
            for k, v in feature_flags.items():
                if k in spm03_keys:
                    self.d.setdefault("spm03", {})[k] = bool(v)
                elif k in spm02_1_keys:
                    self.d.setdefault("spm02_1", {})[k] = bool(v)
                else:
                    self.d.setdefault("spm02", {})[k] = bool(v)
        if isinstance(eta_cfg_overrides, dict):
            s3_keys = set((self.d.get("spm03_eta") or {}).keys())
            for k, v in eta_cfg_overrides.items():
                if k in s3_keys:
                    self.d.setdefault("spm03_eta", {})[k] = v
                else:
                    self.d.setdefault("spm02_1_eta", {})[k] = v
        extra_def_path = self.cfg_dir / "extra_defaults.json"
        if extra_def_path.exists():
            extra_def = json.loads(extra_def_path.read_text("utf-8"))
            if isinstance(extra_def.get("segment_sets"), dict):
                self.d.setdefault("segment_sets", {}).update(extra_def["segment_sets"])
        self.tables = {r["table_name"]: r for r in read_csv(self.cfg_dir / "tables.csv")}
        extra_tbl_path = self.cfg_dir / "extra_tables.csv"
        if extra_tbl_path.exists():
            for r in read_csv(extra_tbl_path):
                if r["table_name"] not in self.tables:
                    self.tables[r["table_name"]] = r
        for name in self.tables:
            self.tables[name]["tier"] = self.tier(name)
        self.holidays = {r["date"] for r in read_csv(self.cfg_dir / "holidays.csv")}
        maint_path = self.cfg_dir / "maintenance.csv"
        self.maintenance = read_csv(maint_path) if maint_path.exists() else []
        self.monitors, self.inactive = [], []
        seen_mids = set()
        mon_rows = read_csv(self.cfg_dir / "monitors.csv")
        extra_mon_path = self.cfg_dir / "extra_monitors.csv"
        if extra_mon_path.exists():
            mon_rows.extend(read_csv(extra_mon_path))
        for m in mon_rows:
            if m["monitor_id"] in seen_mids or m["table_name"] not in self.tables:
                continue
            seen_mids.add(m["monitor_id"])
            m["params"] = json.loads(m["params"] or "{}")
            tier = self.tables[m["table_name"]]["tier"]
            (self.monitors if str(tier) in m["tiers"].split("|") else self.inactive).append(m)
        self.by_key = defaultdict(list)
        for m in self.monitors:
            self.by_key[(m["table_name"], m["column_name"], m["metric"])].append(m)
        self.mon_by_id = {m["monitor_id"]: m for m in self.monitors}
        self._sigma_cache = {}
        self._ml_clf = None
        self._ml_eta = {}
        self._in_replay = False
        self._last_eval_state = {}

    def _migrate_schema(self):
        """Bổ sung cột mới cho CSDL cũ một cách an toàn (idempotent)."""
        ms_cols = {r[1] for r in self.con.execute("PRAGMA table_info(monitor_state)")}
        for col, ddl in (
            ("learned_points", "INTEGER DEFAULT 0"),
            ("last_evaluated_at", "TEXT"),
            ("false_alarms_in_window", "INTEGER DEFAULT 0"),
            ("shadow_forced", "INTEGER DEFAULT 0"),
        ):
            if col not in ms_cols:
                self.con.execute(f"ALTER TABLE monitor_state ADD COLUMN {col} {ddl}")
        inc_cols = {r[1] for r in self.con.execute("PRAGMA table_info(incident)")}
        for col, ddl in (
            ("suggest_close", "INTEGER DEFAULT 0"),
            ("overdue", "INTEGER DEFAULT 0"),
            ("overdue_at", "TEXT"),
            ("escalated", "INTEGER DEFAULT 0"),
            ("escalated_at", "TEXT"),
            ("escalated_to", "TEXT"),
        ):
            if col not in inc_cols:
                self.con.execute(f"ALTER TABLE incident ADD COLUMN {col} {ddl}")

    # ---------- Tier (DEC-16, POL-10) ----------
    def downstream(self, name):
        """POL-10 (UC-01.O3): Tập tất cả bảng nằm phía sau `name` theo quan hệ lineage (bắc cầu)."""
        rev = defaultdict(list)
        for tbl, row in self.tables.items():
            for u in (row.get("upstream") or "").split("|"):
                u = u.strip()
                if u:
                    rev[u].append(tbl)
        seen, todo = [], list(rev.get(name, []))
        while todo:
            d = todo.pop()
            if d not in seen and d != name:
                seen.append(d)
                todo.extend(rev.get(d, []))
        return seen

    def tier(self, name):
        r = self.tables[name]
        if r["tier_override"]:
            return int(r["tier_override"])
        if any(r.get(f) == "1" for f in self.d["tier_force_tier1_flags"]):
            t = 1
        else:
            # POL-10 (UC-01.O3): tự tính điểm tiêu chí c_downstream_count từ lineage theo tier_rubric
            ds_pts = score_downstream_count(len(self.downstream(name)), self.d.get("tier_rubric"))
            score = sum(ds_pts if c == "c_downstream_count" else int(r[c] or 0) for c in CRITERIA)
            th = self.d["tier_thresholds"]
            t = 1 if score >= th["1"] else 2 if score >= th["2"] else 3 if score >= th["3"] else 4
        for other, row in self.tables.items():  # bảng upstream của bảng Tier 1 không thấp hơn Tier 2
            if name in row["upstream"].split("|") and self.tier(other) == 1:
                t = min(t, self.d["tier_upstream_of_tier1_max"])
        return t

    def resolve_notification_recipients(self, table_name):
        """POL-05 (UC-42.O2): Định tuyến người nhận theo Tier từ notify_recipients_by_tier; downstream_owner chờ Q-58.5."""
        tbl = self.tables.get(table_name) or {}
        tier = int(tbl.get("tier") or (self.tier(table_name) if table_name in self.tables else 4))
        by_tier = self.d.get("notify_recipients_by_tier") if isinstance(self.d.get("notify_recipients_by_tier"), dict) else {}
        roles = list(by_tier.get(str(tier)) or [])
        owners = []
        pending_roles = []
        route = "direct"
        if "owner" in roles and tbl.get("owner"):
            owners.append(str(tbl["owner"]).strip())
        if "downstream_owner" in roles:
            # Q-58.5 chưa xác định nguồn xác định người dùng phía sau -> đánh dấu chờ, không tự đặt danh tính
            pending_roles.append("downstream_owner")
        if "daily_digest" in roles and not owners:
            route = "daily_digest"
        elif "weekly_report" in roles and not owners:
            route = "weekly_report"
        return {
            "tier": tier,
            "roles": roles,
            "owners": owners,
            "route": route,
            "pending_roles": pending_roles,
        }

    def upstream(self, name):
        seen, todo = [], [u for u in self.tables[name]["upstream"].split("|") if u]
        while todo:
            u = todo.pop()
            if u not in seen and u in self.tables:
                seen.append(u)
                todo += [x for x in self.tables[u]["upstream"].split("|") if x]
        return seen

    def flag(self, name):
        """Đọc trạng thái feature flag SP-M02 / SP-M02.1 / SP-M03 / SP-M04 (mặc định False để rollback tức thì)."""
        if name in (self.d.get("spm04") or {}):
            return bool(self.d["spm04"][name])
        if name in (self.d.get("spm03") or {}):
            return bool(self.d["spm03"][name])
        if name in (self.d.get("spm02_1") or {}):
            return bool(self.d["spm02_1"][name])
        return bool((self.d.get("spm02") or {}).get(name, False))

    def _historical_completed_batches(
        self,
        table_name,
        metric,
        before_observed_for,
        before_collected_at,
        *,
        deadline_hm,
        deadline_day_offset=1,
        default_batch_start_hm="01:00",
        max_batches=40,
    ):
        """SP-M02.1 (Agent 1 & 4): Truy vấn lịch sử các batch ĐÃ HOÀN TẤT hoàn toàn trước thời điểm dự báo.

        Bảo đảm nhân quả tuyệt đối:
          - Chỉ lấy điểm có observed_for < before_observed_for VÀ collected_at < before_collected_at.
          - Chỉ coi batch đã hoàn tất khi thời điểm checkpoint cuối < before_collected_at.
          - Không bao giờ lọc theo archetype hay thông tin tương lai.
        """
        rows = self.con.execute(
            "SELECT observed_for, collected_at, value, payload, segment_key, excluded FROM metric_point "
            "WHERE table_name=? AND metric=? AND excluded=0 AND observed_for<? AND collected_at<? "
            "ORDER BY observed_for, collected_at",
            (table_name, metric, before_observed_for, before_collected_at),
        ).fetchall()
        if not rows:
            return []
        if self.flag("strict_batch_completion"):
            raw_list = [
                {
                    "observed_for": x["observed_for"],
                    "collected_at": x["collected_at"],
                    "value": x["value"],
                    "segment_key": x["segment_key"],
                    "excluded": x["excluded"],
                    "payload_dict": json.loads(x["payload"] or "{}"),
                }
                for x in rows
            ]
            eligible, _ = batch_lifecycle.extract_eligible_historical_batches(
                raw_list,
                table_name=table_name,
                before_collected_at=before_collected_at,
                deadline_hm=deadline_hm,
                deadline_day_offset=deadline_day_offset,
                default_batch_start_hm=default_batch_start_hm,
                max_batches=max_batches,
            )
            return eligible
        by_day = defaultdict(list)
        for x in rows:
            by_day[x["observed_for"]].append({
                "observed_for": x["observed_for"],
                "collected_at": x["collected_at"],
                "value": x["value"],
                "payload_dict": json.loads(x["payload"] or "{}"),
            })
        out = []
        for obs_day in sorted(by_day.keys())[-max_batches:]:
            day_rows = by_day[obs_day]
            if len(day_rows) < 2:
                continue
            # Chỉ giữ batch đã hoàn tất (có cờ completed hoặc đạt >=98% expected_total hoặc đã có mốc kết thúc riêng)
            last_pl = day_rows[-1]["payload_dict"]
            exp_tot = last_pl.get("expected_total")
            if exp_tot is None:
                # Ước lượng tổng số dòng thực tế của batch lịch sử từ mốc cuối đã hoàn tất
                exp_tot = float(day_rows[-1]["value"] or 0.0)
            else:
                exp_tot = float(exp_tot)
            if exp_tot <= 0:
                continue
            last_val = float(day_rows[-1]["value"] or 0.0)
            is_done = bool(last_pl.get("completed")) or (last_val >= 0.98 * exp_tot)
            if not is_done:
                continue
            clk = eta_strategy.resolve_batch_clock_and_checkpoints(
                day_rows,
                observed_for=obs_day,
                deadline_hm=deadline_hm,
                deadline_day_offset=deadline_day_offset,
                default_batch_start_hm=default_batch_start_hm,
                expected_total=exp_tot,
            )
            if not clk.get("valid"):
                continue
            fin_min = float(clk["checkpoints"][-1]["elapsed_min"])
            cps_hist = []
            for cp in clk["checkpoints"]:
                cps_hist.append({
                    **cp,
                    "actual_remaining_min": max(0.0, fin_min - float(cp["elapsed_min"])),
                })
            out.append({
                "batch_id": f"{table_name}:{obs_day}",
                "observed_for": obs_day,
                "completed_at": day_rows[-1]["collected_at"],
                "actual_finish_min": fin_min,
                "expected_total": exp_tot,
                "checkpoints": cps_hist,
            })
        return out

    def classify_calendar_regime(self, table_name, day_str):
        """SP-M02 Agent 2: Phân loại chế độ lịch độc lập với exclude_from_training/detection."""
        d10 = str(day_str or "")[:10]
        if self.is_in_maintenance(table_name, d10):
            return "maintenance"
        if d10 in self.holidays:
            return "holiday"
        d_obj = dt(d10).date()
        if (d_obj + timedelta(days=1)).isoformat() in self.holidays:
            return "pre_holiday"
        if (d_obj - timedelta(days=1)).isoformat() in self.holidays:
            return "post_holiday"
        is_eom = (d_obj + timedelta(days=1)).month != d_obj.month
        if is_eom and d_obj.month in (3, 6, 9, 12):
            return "end_of_quarter"
        if is_eom:
            return "end_of_month"
        if d_obj.weekday() >= 5:
            return "weekend"
        return "weekday"

    def _eval_holiday_safety(self, mon, p, r, regime):
        """SP-M02 Agent 2: Tách exclude_from_training vs exclude_from_detection + critical_safety_check cho ngày lễ."""
        cfg = self.d.get("holiday_safety") or {}
        table = p["table_name"]
        tier = self.tables.get(table, {}).get("tier", 4)
        min_hol = int(cfg.get("min_holiday_history", 3))
        tier_max = int(cfg.get("tier_critical_max", 1))
        val = p.get("value")

        # 1. Kiểm tra lịch sử ngày lễ quá khứ (chỉ dùng các kỳ ngày lễ trước observed_for)
        hol_rows = [
            float(x["value"])
            for x in self.con.execute(
                "SELECT observed_for, value FROM metric_point "
                "WHERE table_name=? AND column_name=? AND metric=? AND segment_key=? "
                "AND is_final=1 AND observed_for<? ORDER BY observed_for",
                (table, p["column_name"], p["metric"], p["segment_key"], p["observed_for"]),
            ).fetchall()
            if x["value"] is not None and str(x["observed_for"])[:10] in self.holidays
        ][-self.d["max_points"]:]

        if len(hol_rows) >= min_hol and val is not None:
            kf = self.k_fail(mon)
            status, m, s, lo, hi, z = detect.mad_band(
                hol_rows, float(val), kf, kf - self.d["k_warn_offset"], small_sample_t=True, min_rel_sigma=0.10
            )
            return {
                **r,
                "status": status,
                "value": float(val),
                "lo": lo,
                "hi": hi,
                "score": abs(z),
                "detail": f"[regime={regime}] holiday_baseline n={len(hol_rows)} m={m:.6g} σ={s:.4g} z={z:.2f}",
                "bump": abs(z) >= self.d["big_deviation_factor"] * kf,
            }

        # 2. Thiếu lịch sử ngày lễ: KHÔNG tự bịa ngưỡng học; chạy critical_safety_check cho bảng Tier quan trọng!
        if tier <= tier_max:
            norm_hist, _ = self.history_all(mon, p)
            metric = p["metric"]
            drop_ratio = float(cfg.get("critical_drop_ratio", 0.50))
            spike_factor = float(cfg.get("critical_spike_factor", 3.0))
            if val is None:
                return {
                    **r,
                    "status": "FAIL",
                    "score": 99.0,
                    "detail": f"[regime={regime}] critical_safety_check: thiếu dữ liệu / nguồn không phản hồi ngày lễ",
                    "bump": True,
                }
            fval = float(val)
            is_vol_metric = metric in ("rows_inserted", "segment_row_count", "rows_changed", "row_count")
            is_rate_metric = metric in ("null_rate", "orphan_rate", "rule_fail_rate")
            if is_vol_metric:
                if fval <= 0.0:
                    return {
                        **r,
                        "status": "FAIL",
                        "value": fval,
                        "score": 99.0,
                        "detail": f"[regime={regime}] critical_safety_check: mất toàn bộ dữ liệu ngày lễ (val={fval})",
                        "bump": True,
                    }
                if norm_hist:
                    norm_med = st.median(norm_hist)
                    floor_safe = norm_med * (1.0 - drop_ratio)
                    if norm_med > 0 and fval < floor_safe:
                        z_like = abs(norm_med - fval) / max(norm_med * 0.1, 1e-6)
                        return {
                            **r,
                            "status": "FAIL",
                            "value": fval,
                            "lo": floor_safe,
                            "score": z_like,
                            "detail": f"[regime={regime}] critical_safety_check: giảm >{int(drop_ratio*100)}% ngày lễ ({fval:.0f} < {floor_safe:.0f})",
                            "bump": True,
                        }
            elif is_rate_metric and norm_hist:
                norm_med = max(st.median(norm_hist), 0.005)
                ceil_safe = max(0.05, norm_med * spike_factor)
                if fval > ceil_safe:
                    return {
                        **r,
                        "status": "FAIL",
                        "value": fval,
                        "hi": ceil_safe,
                        "score": fval / max(norm_med, 1e-6),
                        "detail": f"[regime={regime}] critical_safety_check: đột biến tỷ lệ lỗi ngày lễ ({fval:.4f} > {ceil_safe:.4f})",
                        "bump": True,
                    }

        return {
            **r,
            "status": "SKIP",
            "detail": f"[regime={regime}] thiếu lịch sử ngày lễ (n={len(hol_rows)}<{min_hol}); đạt critical_safety_check",
        }

    def _calendar_regime_history(self, mon, p, regime):
        """Lấy lịch sử cùng chế độ lịch (end_of_month / end_of_quarter) strictly < observed_for."""
        rows, _ = self.learn_rows(mon, p)
        if regime == "end_of_quarter":
            same = [v for o, v in rows if self.classify_calendar_regime(p["table_name"], o) in ("end_of_quarter", "end_of_month")]
        else:
            same = [v for o, v in rows if self.classify_calendar_regime(p["table_name"], o) == regime]
        return same[-self.d["max_points"]:]

    def is_in_maintenance(self, table_name, day_str):
        """Kiểm tra kỳ dữ liệu có nằm trong cửa sổ bảo trì / nạp bù chủ động (14,2% nguyên nhân theo tài liệu)."""
        d = day_str[:10]
        for w in self.maintenance:
            tbl = (w.get("table_name") or "*").strip()
            if tbl in ("*", table_name) and w.get("start_date", "") <= d <= w.get("end_date", ""):
                return True
        return False

    # ---------- Kho chỉ số ----------
    def _clamp_ts(self, ts_str, context=""):
        """FIX-02: kẹp mọi thời điểm lớn hơn hiện tại (+07:00) và ghi cảnh báo log."""
        if not ts_str:
            return now_vn_iso()
        cur_now = now_vn()
        parsed = dt(ts_str)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=TZ_VN)
        if parsed > cur_now:
            clamped = cur_now.isoformat(timespec="seconds")
            logger.warning("FIX-02: clamped future timestamp %s -> %s (%s)", ts_str, clamped, context)
            return clamped
        return ts_str

    def log_collection_error(self, source_name, table_name, observed_for, reason, detail="", at=None):
        """POL-07 (UC-17.O4–O5): Ghi nhận lỗi/bỏ qua khi truy vấn đo vượt giới hạn tài nguyên nguồn."""
        ts = at or now_vn_iso()
        self.con.execute(
            "INSERT INTO collection_error(at, source_name, table_name, observed_for, reason, detail) VALUES(?,?,?,?,?,?)",
            (ts, str(source_name or "default"), str(table_name or ""), str(observed_for or ""), str(reason or ""), str(detail or "")),
        )

    def ingest(self, p):
        p = {"column_name": "", "segment_key": "", "numerator": None, "denominator": None,
             "payload": None, "injected": 0, **p}
        p["collected_at"] = self._clamp_ts(p["collected_at"], f"{p.get('table_name')}.{p.get('metric')}")
        d10 = p["observed_for"][:10]
        excluded = 1 if (d10 in self.holidays or self.is_in_maintenance(p["table_name"], d10)) else p.get("excluded", 0)
        payload = p["payload"] if p["payload"] is None or isinstance(p["payload"], str) else json.dumps(p["payload"], ensure_ascii=False)
        cur = self.con.execute(
            "INSERT INTO metric_point(table_name,column_name,metric,segment_key,observed_for,collected_at,value,"
            "numerator,denominator,payload,excluded,injected) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (p["table_name"], p["column_name"], p["metric"], p["segment_key"], p["observed_for"], p["collected_at"],
             p.get("value"), p["numerator"], p["denominator"], payload, excluded, p["injected"]))
        return cur.lastrowid

    def ingest_segments(self, base, counts, segment_set, injected=None):
        """Ghi 1 điểm cho mỗi phân đoạn kỳ vọng; phân đoạn không có dòng ghi 0 (LW-02). injected: {segment: episode}."""
        injected = injected or {}
        for seg in list(self.d["segment_sets"][segment_set]) + [s for s in counts if s not in self.d["segment_sets"][segment_set]]:
            self.ingest({**base, "segment_key": seg, "value": counts.get(seg, 0), "injected": injected.get(seg, 0)})

    def finalize(self, now=None):
        """Lần thu cuối của mỗi kỳ, đã qua settle window → is_final=1. load_progress không bao giờ dùng để học."""
        cutoff = "9999" if now is None else (dt(now) - timedelta(minutes=self.d["settle_minutes"])).isoformat()
        self.con.execute(
            "UPDATE metric_point SET is_final = (r.rn = 1 AND metric_point.collected_at <= ?) "
            "FROM (SELECT rowid AS id, ROW_NUMBER() OVER (PARTITION BY table_name,column_name,metric,segment_key,observed_for "
            "ORDER BY collected_at DESC, rowid DESC) AS rn FROM metric_point WHERE metric != 'load_progress') r "
            "WHERE r.id = metric_point.rowid", (cutoff,))

    def _state_row(self, mid):
        return self.con.execute(
            "SELECT mode, baseline_reset_at, learned_points, last_evaluated_at, false_alarms_in_window, shadow_forced "
            "FROM monitor_state WHERE monitor_id=?", (mid,)
        ).fetchone()

    def state(self, mid):
        r = self._state_row(mid)
        if not r:
            return ("ACTIVE", None)
        eff = "SHADOW" if r["shadow_forced"] else "ACTIVE"
        return (eff, r["baseline_reset_at"])

    def set_state(self, mid, mode=None, reset=None):
        self._sigma_cache.clear()
        r = self._state_row(mid)
        old_mode = r["mode"] if r else "ACTIVE"
        old_reset = r["baseline_reset_at"] if r else None
        old_learned = r["learned_points"] if r else 0
        old_eval = r["last_evaluated_at"] if r else None
        old_fa = r["false_alarms_in_window"] if r else 0
        old_forced = r["shadow_forced"] if r else 0
        new_mode = mode or old_mode
        new_forced = 1 if mode == "SHADOW" else (0 if mode == "ACTIVE" else old_forced)
        self.con.execute(
            "INSERT INTO monitor_state(monitor_id, mode, baseline_reset_at, learned_points, last_evaluated_at, false_alarms_in_window, shadow_forced) "
            "VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(monitor_id) DO UPDATE SET mode=excluded.mode, baseline_reset_at=excluded.baseline_reset_at, "
            "shadow_forced=excluded.shadow_forced",
            (mid, new_mode, reset or old_reset, old_learned, old_eval, old_fa, new_forced),
        )

    def _compute_monitor_stats(self, mon, reset_at):
        mid = mon["monitor_id"]
        if mon["segment_key"] in ("", "*"):
            if reset_at:
                learned = self.con.execute(
                    "SELECT COUNT(DISTINCT observed_for) FROM metric_point "
                    "WHERE table_name=? AND column_name=? AND metric=? AND is_final=1 AND excluded=0 AND observed_for>=?",
                    (mon["table_name"], mon["column_name"], mon["metric"], reset_at),
                ).fetchone()[0]
            else:
                learned = self.con.execute(
                    "SELECT COUNT(DISTINCT observed_for) FROM metric_point "
                    "WHERE table_name=? AND column_name=? AND metric=? AND is_final=1 AND excluded=0",
                    (mon["table_name"], mon["column_name"], mon["metric"]),
                ).fetchone()[0]
        else:
            if reset_at:
                learned = self.con.execute(
                    "SELECT COUNT(DISTINCT observed_for) FROM metric_point "
                    "WHERE table_name=? AND column_name=? AND metric=? AND segment_key=? AND is_final=1 AND excluded=0 AND observed_for>=?",
                    (mon["table_name"], mon["column_name"], mon["metric"], mon["segment_key"], reset_at),
                ).fetchone()[0]
            else:
                learned = self.con.execute(
                    "SELECT COUNT(DISTINCT observed_for) FROM metric_point "
                    "WHERE table_name=? AND column_name=? AND metric=? AND segment_key=? AND is_final=1 AND excluded=0",
                    (mon["table_name"], mon["column_name"], mon["metric"], mon["segment_key"]),
                ).fetchone()[0]
        sb = self.d["shadow_back"]
        fa = self.con.execute(
            "SELECT COUNT(DISTINCT i.id) FROM (SELECT incident_id FROM result WHERE monitor_id=? ORDER BY collected_at DESC LIMIT ?) r "
            "JOIN incident i ON i.id=r.incident_id WHERE i.close_reason='báo động giả'",
            (mid, sb["window"]),
        ).fetchone()[0]
        return int(learned or 0), int(fa or 0)

    def _record_monitor_state(self, mon, res_mode, collected_at):
        mid = mon["monitor_id"]
        if self._in_replay:
            self._last_eval_state[mid] = (res_mode, collected_at)
            return
        r = self._state_row(mid)
        reset_at = r["baseline_reset_at"] if r else None
        forced = int(r["shadow_forced"]) if r else 0
        learned, fa = self._compute_monitor_stats(mon, reset_at)
        eff_mode = "SHADOW" if forced else res_mode
        self.con.execute(
            "INSERT INTO monitor_state(monitor_id, mode, baseline_reset_at, learned_points, last_evaluated_at, false_alarms_in_window, shadow_forced) "
            "VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(monitor_id) DO UPDATE SET mode=excluded.mode, learned_points=excluded.learned_points, "
            "last_evaluated_at=excluded.last_evaluated_at, false_alarms_in_window=excluded.false_alarms_in_window",
            (mid, eff_mode, reset_at, learned, collected_at, fa, forced),
        )

    def refresh_monitor_states(self):
        """FIX-05: đồng bộ bảng monitor_state cho toàn bộ monitor (kể cả chưa có điểm hoặc inactive theo Tier)."""
        all_mons = list(self.monitors) + list(self.inactive)
        for mon in all_mons:
            mid = mon["monitor_id"]
            r = self._state_row(mid)
            reset_at = r["baseline_reset_at"] if r else None
            forced = int(r["shadow_forced"]) if r else 0
            learned, fa = self._compute_monitor_stats(mon, reset_at)
            if mid in self._last_eval_state:
                last_mode, last_at = self._last_eval_state[mid]
            else:
                last_res = self.con.execute(
                    "SELECT mode, collected_at FROM result WHERE monitor_id=? ORDER BY collected_at DESC, rowid DESC LIMIT 1",
                    (mid,),
                ).fetchone()
                if last_res:
                    last_mode, last_at = last_res["mode"], last_res["collected_at"]
                else:
                    default_mode = "SHADOW" if mon["method"] in ("MAD", "CUSUM", "PSI", "HOLT_WINTERS", "STL") else "ACTIVE"
                    last_mode = r["mode"] if r else default_mode
                    last_at = r["last_evaluated_at"] if r else None
            eff_mode = "SHADOW" if forced else last_mode
            self.con.execute(
                "INSERT INTO monitor_state(monitor_id, mode, baseline_reset_at, learned_points, last_evaluated_at, false_alarms_in_window, shadow_forced) "
                "VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(monitor_id) DO UPDATE SET mode=excluded.mode, learned_points=excluded.learned_points, "
                "last_evaluated_at=COALESCE(excluded.last_evaluated_at, monitor_state.last_evaluated_at), "
                "false_alarms_in_window=excluded.false_alarms_in_window",
                (mid, eff_mode, reset_at, learned, last_at, fa, forced),
            )
        self._last_eval_state.clear()

    def _final_series(self, table, column, metric, segment, before):
        return self.con.execute(
            "SELECT rowid, observed_for, value, payload, excluded FROM metric_point WHERE table_name=? AND column_name=? "
            "AND metric=? AND segment_key=? AND is_final=1 AND observed_for<? ORDER BY observed_for",
            (table, column, metric, segment, before)).fetchall()

    @staticmethod
    def season_key(o, season):
        x = dt(o)
        return x.weekday() if season == "dow" else (x.weekday(), x.hour) if season == "how" else 0

    def same_season(self, a, b, season):
        return self.season_key(a, season) == self.season_key(b, season)

    def learn_rows(self, mon, p, metric=None, value_of=lambda r: r["value"]):
        """Điểm dùng để học: đã chốt, không loại trừ, sau baseline reset (mọi mùa vụ). Trả ([(observed_for, value)], current)."""
        _, reset = self.state(mon["monitor_id"])
        rows = self._final_series(p["table_name"], p["column_name"], metric or p["metric"], p["segment_key"], p["observed_for"])
        cur = value_of(p)
        if mon["params"].get("transform") == "delta":  # ponytail: delta theo điểm chốt liền trước, kể cả điểm bị loại trừ
            vals = [r["value"] for r in rows]
            if not vals:
                return [], None
            cur = p["value"] - vals[-1]
            rows = [(r, r["value"] - vals[i - 1]) for i, r in enumerate(rows) if i > 0]
        else:
            rows = [(r, value_of(r)) for r in rows]
        return [(r["observed_for"], v) for r, v in rows if not r["excluded"] and (not reset or r["observed_for"] >= reset)], cur

    def history(self, mon, p, season=None, **kw):
        """Lịch sử cùng mùa vụ, tối đa max_points. Trả (values, current)."""
        season = season or mon["seasonality"]
        rows, cur = self.learn_rows(mon, p, **kw)
        return [v for o, v in rows if self.same_season(o, p["observed_for"], season)][-self.d["max_points"]:], cur

    def history_all(self, mon, p, **kw):
        """Lịch sử gộp mọi mùa vụ (cold-start fallback khi cùng mùa vụ chưa đủ min_points)."""
        rows, cur = self.learn_rows(mon, p, **kw)
        limit = int(self.d["max_points"]) * 7
        return [v for _, v in rows][-limit:], cur

    def history_same_hour(self, mon, p, **kw):
        """Lịch sử cùng giờ trong ngày across mọi thứ (fallback cấp 1 cho seasonality='how')."""
        rows, cur = self.learn_rows(mon, p, **kw)
        h = dt(p["observed_for"]).hour
        return [v for o, v in rows if dt(o).hour == h][-self.d["max_points"]:], cur

    def pooled_sigma(self, mon, p):
        """DEC-21: σ từ MAD của phần dư leave-one-out (mỗi điểm trừ trung vị các điểm khác cùng mùa vụ), gộp mọi mùa vụ
        trong cửa sổ max_points tuần. Ổn định hơn σ tính từ 5–12 điểm cùng thứ. None nếu không đủ phần dư."""
        key = (mon["monitor_id"], p["segment_key"], p["observed_for"][:10])
        if key in self._sigma_cache:  # ponytail: cache theo ngày; với season 'how' bỏ qua các điểm mới trong cùng ngày
            return self._sigma_cache[key]
        rows, _ = self.learn_rows(mon, p)
        start = (dt(p["observed_for"][:10]) - timedelta(weeks=self.d["max_points"])).date().isoformat()
        groups = defaultdict(list)
        for o, v in rows:
            if o >= start:
                groups[self.season_key(o, mon["seasonality"])].append(v)
        pairs = []  # (phần dư, trung vị các điểm khác)
        for g in groups.values():
            g = g[-self.d["max_points"]:]
            for i, x in enumerate(g):
                others = g[:i] + g[i + 1:]
                if len(others) >= self.d["min_points"] - 1:
                    m = st.median(others)
                    pairs.append((x - m, m))
        if len(pairs) < self.d["min_points"]:
            s = None
        elif all(m > 0 for _, m in pairs):  # nhiễu tỷ lệ với mức (ngày thường / CN / theo giờ khác nhau) → σ tương đối
            rel = [r / m for r, m in pairs]
            s = ("rel", detect.robust_sigma(rel, st.median(rel)))
        else:
            res = [r for r, _ in pairs]
            s = ("abs", detect.robust_sigma(res, st.median(res)))
        self._sigma_cache[key] = s
        return s

    # ---------- Đánh giá ----------
    def k_fail(self, mon):
        return mon["params"].get("k_fail", self.d["k_fail"][str(self.tables[mon["table_name"]]["tier"])])

    def _eval(self, mon, p):
        method, prm, d = mon["method"], mon["params"], self.d
        r = {"status": "PASS", "value": p["value"], "lo": None, "hi": None, "score": None, "detail": "", "bump": False}
        if method in ("MAD", "CUSUM", "PSI", "HOLT_WINTERS", "STL") and p["excluded"]:
            if not self.flag("holiday_calendar_safety"):
                return {**r, "status": "SKIP", "detail": "ngày lễ / bảo trì chủ động / điểm loại trừ"}
            regime = self.classify_calendar_regime(p["table_name"], p["observed_for"])
            if regime == "maintenance" or str(p["observed_for"])[:10] not in self.holidays:
                return {**r, "status": "SKIP", "detail": f"[regime={regime}] bảo trì được phê duyệt / điểm loại trừ"}
            return self._eval_holiday_safety(mon, p, r, regime)
        if method in ("MAD", "CUSUM", "PSI", "HOLT_WINTERS", "STL") and p.get("is_final") == 0 and p.get("_enforce_settle"):
            return {**r, "status": "SKIP", "detail": "kỳ chưa đóng (chưa qua settle window), chỉ chạy quy tắc tĩnh"}
        if p["denominator"] is not None and p["denominator"] < prm.get("min_denominator", d["min_denominator"]):
            return {**r, "status": "SKIP", "detail": f"mẫu số {p['denominator']:.0f} < tối thiểu"}

        if method == "MAD":
            # SP-M02 Agent 2: Calendar-aware EOM / EOQ baseline (tránh báo động giả mùa chốt sổ cuối tháng/quý)
            if self.flag("holiday_calendar_safety") and (d.get("holiday_safety") or {}).get("eom_eoq_enabled", True):
                cal_reg = self.classify_calendar_regime(p["table_name"], p["observed_for"])
                if cal_reg in ("end_of_month", "end_of_quarter") and p["value"] is not None:
                    eom_min = int((d.get("holiday_safety") or {}).get("eom_eoq_min_history", 2))
                    eom_hist = self._calendar_regime_history(mon, p, cal_reg)
                    if len(eom_hist) >= eom_min:
                        kf = self.k_fail(mon)
                        status, m, s, lo, hi, z = detect.mad_band(
                            eom_hist, float(p["value"]), kf, kf - d["k_warn_offset"],
                            small_sample_t=True, min_rel_sigma=0.12,
                        )
                        return {
                            **r,
                            "status": status,
                            "value": float(p["value"]),
                            "lo": lo,
                            "hi": hi,
                            "score": abs(z),
                            "detail": f"[regime={cal_reg}] m={m:.6g} σ={s:.4g} z={z:.2f} (n={len(eom_hist)})",
                            "bump": abs(z) >= d["big_deviation_factor"] * kf,
                        }
            hist, cur = self.history(mon, p)
            kf = self.k_fail(mon)
            min_pts = prm.get("min_points", d["min_points"])
            is_cs_seg = bool(prm.get("cross_series") and p["segment_key"])
            if is_cs_seg and len(hist) >= min_pts and sum(1 for x in hist if x > 0) < min_pts:
                # Chuỗi cross_series bị 0-padding phần lớn lịch sử → chuyển sang CrossSeriesForecaster
                hist = []
            used_cold_pooled = False
            if cur is not None and len(hist) < min_pts and mon.get("seasonality", "none") != "none":
                if mon.get("seasonality") == "how":
                    hour_hist, _ = self.history_same_hour(mon, p)
                    if len(hour_hist) >= min_pts:
                        hist = hour_hist
                        used_cold_pooled = True
                else:
                    all_hist, _ = self.history_all(mon, p)
                    if len(all_hist) >= min_pts and (not is_cs_seg or sum(1 for x in all_hist if x > 0) >= min_pts):
                        hist = all_hist
                        used_cold_pooled = True
            if cur is None or len(hist) < min_pts:
                # ML thành phần 3: dự báo chung nhiều chuỗi (cold-start) nếu bật
                if cur is not None and is_cs_seg:
                    own_rows, _ = self.learn_rows(mon, p)
                    own_vals = [v for _, v in own_rows]
                    peers = self._peer_series(mon, p)
                    ratio = self._peer_season_ratio(mon, p) if mon.get("seasonality", "none") != "none" else 1.0
                    cs = ml_layer.CrossSeriesForecaster(
                        min_own=d.get("ml", {}).get("cross_series_min_own", 2)
                    )
                    band = cs.forecast_band(own_vals, peers, cur, kf, kf - d["k_warn_offset"], target_season_ratio=ratio)
                    if band:
                        status, m, s, lo, hi, z = band
                        return {**r, "status": status, "value": cur, "lo": lo, "hi": hi, "score": abs(z),
                                "detail": f"cross_series m={m:.6g} σ={s:.4g} z={z:.2f}",
                                "bump": abs(z) >= d["big_deviation_factor"] * kf}
                return {**r, "status": "SKIP", "detail": f"chưa đủ lịch sử ({len(hist)} điểm)"}
            pooled = self.pooled_sigma(mon, p) if (not used_cold_pooled and prm.get("sigma_mode", d["sigma_mode"]) == "pooled") else None
            sigma = None
            if pooled:
                sigma = pooled[1] * abs(st.median(hist)) if pooled[0] == "rel" else pooled[1]
            small_t = sigma is None and len(hist) < 10
            min_rel = 0.145 if used_cold_pooled else (0.015 if small_t else 0.0)
            status, m, s, lo, hi, z = detect.mad_band(
                hist, cur, kf, kf - d["k_warn_offset"], sigma,
                small_sample_t=small_t, min_rel_sigma=min_rel,
            )
            if p["metric"] == "segment_row_count" and m >= 0 and s < math.sqrt(max(m, 1.0)):
                # Sàn nhiễu Poisson cho số đếm nhỏ (phân đoạn ít bản ghi): σ ≥ √m
                status, m, s, lo, hi, z = detect.mad_band(hist, cur, kf, kf - d["k_warn_offset"], math.sqrt(max(m, 1.0)))
            tag = " [cold-start-pooled]" if used_cold_pooled else ""
            return {**r, "status": status, "value": cur, "lo": lo, "hi": hi, "score": abs(z),
                    "detail": f"m={m:.6g} σ={s:.4g} z={z:.2f}{tag}", "bump": abs(z) >= d["big_deviation_factor"] * kf}

        if method in ("HOLT_WINTERS", "STL"):
            cfg = {**d.get("holt_winters" if method == "HOLT_WINTERS" else "stl", {}), **prm}
            mlen = int(cfg.get("season_len", 7))
            rows, cur = self.learn_rows(mon, p)
            tail_rows = rows[-(d["max_points"] * mlen):]
            series = [v for _, v in tail_rows]
            dates_hist = [o for o, _ in tail_rows] if self.flag("calendar_aware_seasonality") else None
            target_d = p["observed_for"] if self.flag("calendar_aware_seasonality") else None
            min_req = mlen if method == "HOLT_WINTERS" else 2 * mlen
            if cur is None or len(series) < min_req:
                return {**r, "status": "SKIP", "detail": f"{method} chưa đủ {min_req} điểm ({len(series)})"}
            kf = self.k_fail(mon)
            if method == "HOLT_WINTERS":
                status, m, s, lo, hi, z = detect.holt_winters_band(
                    series, cur, kf, kf - d["k_warn_offset"],
                    season_len=mlen, alpha=cfg.get("alpha", 0.3), beta=cfg.get("beta", 0.1),
                    gamma=cfg.get("gamma", 0.2), seasonal=cfg.get("seasonal", "add"),
                    dates=dates_hist, target_date=target_d,
                )
            else:
                status, m, s, lo, hi, z = detect.stl_band(
                    series, cur, kf, kf - d["k_warn_offset"], season_len=mlen,
                    dates=dates_hist, target_date=target_d, oos_sigma=self.flag("calendar_aware_seasonality"),
                )
            return {**r, "status": status, "value": cur, "lo": lo, "hi": hi, "score": abs(z),
                    "detail": f"{method} m={m:.6g} σ={s:.4g} z={z:.2f}",
                    "bump": abs(z) >= d["big_deviation_factor"] * kf}

        if method == "CUSUM":
            c = {**d["cusum"], **prm}
            _, reset = self.state(mon["monitor_id"])
            rows = [(x["observed_for"], x["value"], x["excluded"]) for x in
                    self._final_series(p["table_name"], p["column_name"], p["metric"], p["segment_key"], p["observed_for"])
                    if not reset or x["observed_for"] >= reset] + [(p["observed_for"], p["value"], 0)]
            start = (dt(p["observed_for"][:10]) - timedelta(days=c["window_days"])).date().isoformat()
            min_pts = prm.get("min_points", d["min_points"])
            res = []
            first_base = None
            used_fallback = False
            for i, (o, v, ex) in enumerate(rows):
                if o < start or ex:
                    continue
                prev = [pv for po, pv, pe in rows[:i] if not pe and self.same_season(po, o, mon["seasonality"])][-d["max_points"]:]
                if len(prev) < min_pts and mon["seasonality"] != "none":
                    prev_all = [pv for _, pv, pe in rows[:i] if not pe][-d["max_points"]:]
                    if len(prev_all) >= min_pts:
                        prev = prev_all
                        used_fallback = True
                if len(prev) >= min_pts:
                    if first_base is None:
                        first_base = list(prev)
                    res.append(v - st.median(prev))
            if len(res) < 2:
                return {**r, "status": "SKIP", "detail": f"chưa đủ phần dư ({len(res)})"}
            n_base = max(2, len(res) // 2)
            base_res = res[:n_base]
            sigma = detect.robust_sigma(base_res, st.median(base_res))
            if first_base:
                sigma_fb = detect.robust_sigma(first_base, st.median(first_base))
                if sigma <= 0:
                    sigma = sigma_fb
                elif sigma_fb > 0:
                    sigma = max(sigma, 0.5 * sigma_fb)
            rec_cfg = d.get("cusum_recovery") or {}
            rec_n = int(rec_cfg.get("recovery_reset_n", 3)) if self.flag("cusum_recovery_and_regime") else 0
            rec_dec = float(rec_cfg.get("decay_factor", 0.5)) if self.flag("cusum_recovery_and_regime") else 1.0
            score, breached = detect.cusum(res, sigma, c["k"], c["h"], c["clip"], recovery_reset_n=rec_n, decay_factor=rec_dec)
            tag = " [cold-start-pooled]" if used_fallback else ""
            if self.flag("cusum_recovery_and_regime") and breached:
                persist_n = int(rec_cfg.get("regime_shift_persist_days", 10))
                if len(res) >= persist_n and (all(x > 0 for x in res[-persist_n:]) or all(x < 0 for x in res[-persist_n:])):
                    tag += " [regime_shift_candidate: chờ xác nhận nghiệp vụ]"
            return {**r, "status": "WARN" if breached else "PASS", "score": score, "hi": c["h"],
                    "detail": f"CUSUM={score:.2f} h={c['h']} n={len(res)}{tag}"}

        if method == "PSI":
            c = {**d["psi"], **prm}
            hist, cur = self.history(mon, p, value_of=lambda x: json.loads(x["payload"]))
            hist = hist[-c["ref_points"]:]
            used_cold_pooled = False
            if len(hist) < c["ref_points"] and mon.get("seasonality", "none") != "none":
                all_hist, _ = self.history_all(mon, p, value_of=lambda x: json.loads(x["payload"]))
                if len(all_hist) >= c["ref_points"]:
                    hist = all_hist[-c["ref_points"]:]
                    used_cold_pooled = True
            if len(hist) < c["ref_points"]:
                return {**r, "status": "SKIP", "detail": f"chưa đủ {c['ref_points']} kỳ tham chiếu"}
            expected = defaultdict(float)
            for h in hist:
                for k, v in h.items():
                    expected[k] += v
            val = detect.psi(cur, expected, c["merge_below"])
            status = "FAIL" if val >= c["fail"] else "WARN" if val >= c["warn"] else "PASS"
            tag = " [cold-start-pooled]" if used_cold_pooled else ""
            return {**r, "status": status, "value": val, "score": val, "hi": c["fail"], "detail": f"PSI={val:.3f}{tag}"}

        if method == "ETA":
            c = {**d["eta"], **prm}
            pl = json.loads(p["payload"] or "{}")
            prev_rows = self.con.execute(
                "SELECT collected_at, value, payload FROM metric_point WHERE table_name=? AND metric=? AND observed_for=? AND collected_at<? "
                "ORDER BY collected_at", (p["table_name"], p["metric"], p["observed_for"], p["collected_at"])
            ).fetchall()
            expected = pl.get("expected_total")
            if expected is None:
                vol = {"monitor_id": mon["monitor_id"], "seasonality": "dow", "params": {}}
                hist, _ = self.history(vol, {**p, "column_name": "", "segment_key": ""}, metric=c["expected_metric"])
                expected = st.median(hist) if hist else None
            deadline_hm = self.tables[p["table_name"]]["deadline"]
            if self.flag("engine_parity_contract"):
                if not deadline_hm:
                    return {**r, "status": "UNAVAILABLE", "detail": "[PARITY:UNAVAILABLE] thiếu hạn SLA của bảng"}
                pcfg = {**(d.get("spm02_1_eta") or {}), **prm}
                all_rows = [
                    {
                        "collected_at": x["collected_at"],
                        "value": x["value"],
                        "payload_dict": json.loads(x["payload"] or "{}"),
                    }
                    for x in prev_rows
                ] + [{
                    "collected_at": p["collected_at"],
                    "value": p["value"],
                    "payload_dict": pl,
                }]
                hist_batches = None
                if self.flag("historical_profile_eta"):
                    hist_batches = self._historical_completed_batches(
                        p["table_name"],
                        p["metric"],
                        p["observed_for"],
                        p["collected_at"],
                        deadline_hm=deadline_hm,
                        deadline_day_offset=c["deadline_day_offset"],
                        default_batch_start_hm=str(pcfg.get("default_batch_start_hm", "01:00")),
                    )
                consec_n = int(mon["consecutive_n"]) if mon["consecutive_n"] else d["consecutive"]["WARN"]
                if (
                    self.flag("expected_total_estimator")
                    or self.flag("uncertainty_aware_eta")
                    or self.flag("adaptive_total_estimation")
                ):
                    dec = eta_uncertainty.evaluate_uncertainty_aware_eta(
                        all_rows,
                        observed_for=p["observed_for"],
                        deadline_hm=deadline_hm,
                        deadline_day_offset=c["deadline_day_offset"],
                        fallback_expected_total=float(expected) if expected is not None else None,
                        strategy=prm.get("strategy", "hybrid_eta"),
                        historical_batches=hist_batches,
                        ml_model=self._ml_eta.get(p["table_name"]),
                        hybrid_cfg=d.get("hybrid_eta"),
                        parity_cfg=pcfg,
                        spm03_cfg={**(d.get("spm03_eta") or {}), **prm},
                        consecutive_n=consec_n,
                        recovery_aware=self.flag("recovery_aware_eta"),
                        use_expected_total_estimator=self.flag("expected_total_estimator") or self.flag("adaptive_total_estimation"),
                        use_uncertainty_aware_eta=self.flag("uncertainty_aware_eta"),
                        use_adaptive_total_estimation=self.flag("adaptive_total_estimation"),
                        holidays=self.holidays,
                    )
                    eff_tot = dec.get("effective_expected_total") or expected
                    return {
                        **r,
                        "status": dec["status"],
                        "score": dec["score"],
                        "value": (float(p["value"]) / float(eff_tot)) if (p["value"] is not None and eff_tot) else None,
                        "detail": dec["detail"],
                        "bump": dec["bump"],
                        "immediate_trigger": dec["immediate_trigger"],
                        "reason_code": dec["reason_code"],
                        "eta_decision": dec,
                    }
                if expected is None and hist_batches:
                    expected = st.median([hb["expected_total"] for hb in hist_batches if hb.get("expected_total")])
                dec = eta_strategy.evaluate_eta_decision(
                    all_rows,
                    observed_for=p["observed_for"],
                    deadline_hm=deadline_hm,
                    deadline_day_offset=c["deadline_day_offset"],
                    expected_total=float(expected) if expected is not None else None,
                    strategy=prm.get("strategy", "hybrid_eta"),
                    historical_batches=hist_batches,
                    ml_model=self._ml_eta.get(p["table_name"]),
                    hybrid_cfg=d.get("hybrid_eta"),
                    parity_cfg=pcfg,
                    consecutive_n=consec_n,
                    recovery_aware=self.flag("recovery_aware_eta"),
                )
                return {
                    **r,
                    "status": dec["status"],
                    "score": dec["score"],
                    "value": (float(p["value"]) / float(expected)) if (p["value"] is not None and expected) else None,
                    "detail": dec["detail"],
                    "bump": dec["bump"],
                    "immediate_trigger": dec["immediate_trigger"],
                    "eta_decision": dec,
                }
            rates = [json.loads(x["payload"])["rate"] for x in prev_rows] + [pl["rate"]]
            if expected is None or not deadline_hm:
                return {**r, "status": "SKIP", "detail": "thiếu khối lượng dự kiến hoặc hạn"}
            now = dt(p["collected_at"])
            hh, mm = map(int, deadline_hm.split(":"))
            deadline = (dt(p["observed_for"][:10]) + timedelta(days=c["deadline_day_offset"])).replace(
                hour=hh, minute=mm, tzinfo=now.tzinfo)
            if self.flag("hybrid_eta_stall"):
                first_ts = dt(prev_rows[0]["collected_at"]) if prev_rows else now
                sla_min = max(1.0, (deadline - first_ts).total_seconds() / 60.0)
                cps = []
                for x in prev_rows:
                    xpl = json.loads(x["payload"] or "{}")
                    cps.append({
                        "elapsed_min": max(0.0, (dt(x["collected_at"]) - first_ts).total_seconds() / 60.0),
                        "loaded": float(x["value"] or 0.0),
                        "total": float(expected),
                        "rate_per_s": float(xpl.get("rate") or 0.0),
                        "is_weekend": dt(p["observed_for"][:10]).weekday() >= 5,
                    })
                cps.append({
                    "elapsed_min": max(0.0, (now - first_ts).total_seconds() / 60.0),
                    "loaded": float(p["value"] or 0.0),
                    "total": float(expected),
                    "rate_per_s": float(pl.get("rate") or 0.0),
                    "is_weekend": dt(p["observed_for"][:10]).weekday() >= 5,
                })
                hyb = eta_strategy.predict_eta_strategy(
                    cps,
                    expected_total=float(expected),
                    fixed_sla_min=sla_min,
                    strategy=prm.get("strategy", "hybrid_eta"),
                    ml_model=self._ml_eta.get(p["table_name"]),
                    cfg=d.get("hybrid_eta"),
                )
                det_msg = (
                    f"[HYBRID:{hyb['selected_method']}] STALL detected (conf={hyb['eta_confidence']})"
                    if hyb["stall_detected"]
                    else f"[HYBRID:{hyb['selected_method']}] rem={hyb['eta_remaining_min']}p, margin={hyb['late_margin_min']:+.1f}p, risk_score={hyb['breach_risk_score']}"
                )
                return {
                    **r,
                    "status": hyb["status"],
                    "score": hyb["late_margin_min"] if hyb["late_margin_min"] is not None else 999.0,
                    "value": p["value"] / expected,
                    "detail": det_msg,
                    "bump": hyb["status"] == "FAIL",
                }
            rate_eff = detect.smoothed_rate(rates, c["alpha"], c["cv_trigger"])
            # ML thành phần 4: dùng MLEtaPredictor nếu đã huấn luyện và MAE < công thức tuyến tính
            ml_pred = self._ml_eta.get(p["table_name"])
            used_ml = False
            if ml_pred and ml_pred.active and rate_eff > 0:
                first_row = self.con.execute(
                    "SELECT MIN(collected_at) FROM metric_point WHERE table_name=? AND metric=? AND observed_for=?",
                    (p["table_name"], p["metric"], p["observed_for"]),
                ).fetchone()
                elapsed = (now - dt(first_row[0])).total_seconds() / 60.0 if first_row and first_row[0] else 0.0
                e = ml_pred.predict_eta(now, elapsed, expected, p["value"], rate_eff, dt(p["observed_for"][:10]).weekday() >= 5)
                used_ml = e is not None
            else:
                e = detect.eta(now, expected, p["value"], rate_eff)
            late = math.inf if e is None else (e - deadline).total_seconds() / 60
            tag = " [ML-ETA]" if used_ml else ""
            return {**r, "status": "WARN" if late > 0 else "PASS", "score": late, "value": p["value"] / expected,
                    "detail": ("ETA không xác định" if e is None else f"ETA {e:%H:%M}{tag}") + f", so hạn {late:+.0f} phút"}

        if method == "DAYS_LEFT":
            c = {**d["days_left"], **prm}
            start = (dt(p["observed_for"][:10]) - timedelta(days=max(c["windows"]))).date().isoformat()
            rows = [x for x in self._final_series(p["table_name"], p["column_name"], p["metric"], p["segment_key"], p["observed_for"])
                    if x["observed_for"] >= start]
            series = [(dt(x["observed_for"][:10]).toordinal(), x["value"]) for x in rows] + [(dt(p["observed_for"][:10]).toordinal(), p["value"])]
            left = detect.days_left(series, c["limit"], c["windows"])
            status = "FAIL" if left < c["fail"] else "WARN" if left < c["warn"] else "PASS"
            return {**r, "status": status, "score": left, "detail": f"còn {left:.1f} ngày", "bump": left < c["fail"]}

        if method == "RULE":
            v = abs(p["value"]) if prm.get("abs") else p["value"]
            return {**r, "status": detect.rule(v, prm["op"], prm.get("fail"), prm.get("warn")), "score": v,
                    "hi": prm.get("fail"), "detail": f"{v:.6g} {prm['op']} {prm.get('fail')}?"}

        if method == "STATE_DIFF":
            prev = self.con.execute(
                "SELECT payload FROM metric_point WHERE table_name=? AND column_name=? AND metric=? AND segment_key=? "
                "AND collected_at<? ORDER BY collected_at DESC LIMIT 1",
                (p["table_name"], p["column_name"], p["metric"], p["segment_key"], p["collected_at"])).fetchone()
            if prev is None:
                return {**r, "detail": "snapshot đầu tiên"}
            prev_pl = json.loads(prev["payload"])
            cur_pl = json.loads(p["payload"])
            if self.flag("schema_contract_classification"):
                sc_cfg = {**(d.get("schema_contract") or {}), **prm}
                strict_tables = set(sc_cfg.get("strict_tables") or [])
                has_strict = (p["table_name"] in strict_tables) or bool(sc_cfg.get("strict_contract", False))
                status, diff = detect.classify_schema_diff(
                    prev_pl,
                    cur_pl,
                    metric=p["metric"],
                    contract_mode=str(sc_cfg.get("contract_mode", "backward_compatible")),
                    allow_additive_nullable=bool(sc_cfg.get("allow_additive_nullable", True)),
                    has_strict_contract=has_strict,
                )
                if diff.get("breaking") and prm.get("reset_columns"):
                    cols = set(diff.get("removed") or []) | set(diff.get("changed") or [])
                    for m in self.monitors:
                        if m["table_name"] == p["table_name"] and m["column_name"] in cols:
                            self.set_state(m["monitor_id"], reset=p["observed_for"])
                return {**r, "status": status, "detail": json.dumps(diff, ensure_ascii=False)}
            changed, diff = detect.state_diff(prev_pl, cur_pl)
            if changed and prm.get("reset_columns"):  # schema đổi → học lại từ đầu cho cột bị đổi/xóa
                cols = set(diff["removed"]) | set(diff["changed"])
                for m in self.monitors:
                    if m["table_name"] == p["table_name"] and m["column_name"] in cols:
                        self.set_state(m["monitor_id"], reset=p["observed_for"])
            return {**r, "status": "FAIL" if changed else "PASS", "detail": json.dumps(diff, ensure_ascii=False)}

        if method in ("DQ_FRESHNESS", "DQ_VOLUME", "DQ_COMPLETENESS", "DQ_UNIQUENESS",
                      "DQ_VALIDITY", "DQ_CONSISTENCY", "DQ_REFERENTIAL"):
            if not self.flag("dq_core_dimensions"):
                return {**r, "status": "SKIP", "detail": "spm04.dq_core_dimensions đang tắt"}
            import dq_core_dimensions
            hist, _ = self.history(mon, p)
            res_core = dq_core_dimensions.dispatch_core_dimension(method, p.get("payload") or "{}", history=hist, params=prm)
            return {**r, **res_core}

        if method in ("DQ_DRIFT", "DQ_COVERAGE", "DQ_CROSS_METRIC"):
            if not self.flag("dq_statistical"):
                return {**r, "status": "SKIP", "detail": "spm04.dq_statistical đang tắt"}
            import dq_statistical
            res_st = dq_statistical.dispatch_statistical_dq(method, p.get("payload") or "{}", params=prm)
            return {**r, **res_st}

        if method in ("DQ_SCHEMA", "DQ_PIPELINE", "DQ_TIMELINESS", "DQ_CONTRACT"):
            if not self.flag("dq_pipeline_contract"):
                return {**r, "status": "SKIP", "detail": "spm04.dq_pipeline_contract đang tắt"}
            import dq_pipeline_contract
            res_pc = dq_pipeline_contract.dispatch_pipeline_contract(method, p.get("payload") or "{}", params=prm)
            return {**r, **res_pc}

        if method == "DQ_RECONCILIATION":
            if not self.flag("dq_reconciliation"):
                return {**r, "status": "SKIP", "detail": "spm04.dq_reconciliation đang tắt"}
            import dq_reconciliation
            res_rec = dq_reconciliation.dispatch_reconciliation(p.get("payload") or "{}", params=prm)
            return {**r, **res_rec}

        raise ValueError(f"method không hỗ trợ: {method}")

    def evaluate(self, p):
        p = dict(p)
        out = []
        for mon in self.by_key.get((p["table_name"], p["column_name"], p["metric"]), []):
            if mon["segment_key"] not in ("*", p["segment_key"]):
                continue
            res = self._eval(mon, p)
            mode, _ = self.state(mon["monitor_id"])
            res["mode"] = "SHADOW" if res["status"] == "SKIP" else mode
            rid = self.con.execute(
                "INSERT INTO result(monitor_id,point_id,table_name,column_name,metric,segment_key,observed_for,collected_at,"
                "status,mode,value,lo,hi,score,detail,injected) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mon["monitor_id"], p.get("rowid"), p["table_name"], p["column_name"], p["metric"], p["segment_key"],
                 p["observed_for"], p["collected_at"], res["status"], res["mode"], res["value"], res["lo"], res["hi"],
                 None if res["score"] is None or math.isinf(res["score"]) else res["score"], res["detail"], p["injected"])).lastrowid
            res["incident_id"] = self._handle(mon, res, p)
            self._record_monitor_state(mon, res["mode"], p["collected_at"])
            out.append({**res, "monitor_id": mon["monitor_id"], "rowid": rid})
        if p.get("rowid"):
            self.con.execute("UPDATE metric_point SET evaluated=1 WHERE rowid=?", (p["rowid"],))
        return out

    # ---------- Sự cố ----------
    def _handle(self, mon, res, p):
        if res["mode"] == "SHADOW" or res["status"] not in POSITIVE:
            return None
        d = self.d
        n = int(mon["consecutive_n"]) if mon["consecutive_n"] else d["consecutive"][res["status"]]
        if self.flag("engine_parity_contract") and res.get("immediate_trigger"):
            n = 1
        recent = self.con.execute(
            "SELECT rowid, status, mode, collected_at FROM result WHERE monitor_id=? AND segment_key=? "
            "ORDER BY collected_at DESC, rowid DESC LIMIT ?", (mon["monitor_id"], p["segment_key"], n)).fetchall()
        if len(recent) < n or any(x["status"] not in POSITIVE or x["mode"] == "SHADOW" for x in recent):
            return None
        order = d["severity_order"]
        sev = order[min(order.index(mon["severity"]) + res["bump"], len(order) - 1)]
        tier = self.tables[mon["table_name"]]["tier"]
        pri = d["priority"][sev][tier - 1]
        ids = [x["rowid"] for x in recent]
        table = mon["table_name"]

        # FIX-01: cửa sổ gắn (DEC-12) và giới hạn tổng thời lượng tính từ first_anomaly_at (QF-01), không trượt theo last_anomaly_for
        max_attach = d.get("max_attach_periods")
        if max_attach is None:
            max_attach = d["attach_periods"]
        cur_ts = p["collected_at"][:19]
        cands = self.con.execute(
            "SELECT * FROM incident WHERE table_name=? AND status!=? "
            "AND ABS(julianday(?) - julianday(substr(first_anomaly_at,1,19))) <= ? "
            "ORDER BY id DESC", (table, CLOSED, cur_ts, max_attach)).fetchall()
        inc = None
        for c_inc in cands:
            existing_mids = set(json.loads(c_inc["monitor_ids"]))
            if p["observed_for"][:10] == (c_inc["last_anomaly_for"] or "")[:10] or mon["monitor_id"] in existing_mids:
                inc = c_inc
                break
        if inc:  # DEC-12: gắn vào sự cố đang mở trong cửa sổ từ first_anomaly_at, không gửi thông báo mới
            mids = sorted(set(json.loads(inc["monitor_ids"])) | {mon["monitor_id"]})
            sev = max(sev, inc["severity"], key=order.index)
            self.con.execute("UPDATE incident SET monitor_ids=?, severity=?, priority=?, last_anomaly_for=MAX(last_anomaly_for, ?) WHERE id=?",
                             (json.dumps(mids), sev, min(pri, inc["priority"]), p["observed_for"], inc["id"]))
            iid = inc["id"]
        else:
            up = self.upstream(table)
            parent = None
            if up:
                # FIX-01: kiểm tra khoảng cách tính từ first_anomaly_at của sự cố cha upstream (<= max_attach)
                row = self.con.execute(
                    f"SELECT id, parent_id FROM incident WHERE status!=? AND table_name IN ({','.join('?' * len(up))}) "
                    "AND ABS(julianday(?) - julianday(substr(first_anomaly_at,1,19))) <= ? ORDER BY id DESC LIMIT 1",
                    (CLOSED, *up, cur_ts, max_attach)).fetchone()
                parent = row and (row["parent_id"] or row["id"])
            iid = self.con.execute(
                "INSERT INTO incident(table_name,monitor_ids,parent_id,severity,priority,status,opened_at,first_anomaly_at,last_anomaly_for) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (table, json.dumps([mon["monitor_id"]]), parent, sev, pri, "mới", p["collected_at"],
                 recent[-1]["collected_at"], p["observed_for"])).lastrowid
            if parent is None and pri in d["channels"] and pri != "P4":
                channel = d["channels"][pri]
                ml_note = ""
                # ML thành phần 1: chấm xác suất sự cố thật, hạ kênh cảnh báo xác suất thấp về daily_digest (KHÔNG áp dụng P1)
                if self._ml_clf and self._ml_clf.active:
                    x_feat = self._ml_clf.featurize(
                        0.1, res.get("score") or 0.0, res["status"] == "FAIL",
                        dt(p["collected_at"]).weekday() >= 5, len(ids), order.index(sev),
                    )
                    prob = self._ml_clf.predict_proba(x_feat)
                    ml_note = f" [ML p_real={prob:.2f}]"
                    if self._ml_clf.should_demote(pri, prob, d.get("ml", {}).get("demote_threshold", 0.35)):
                        channel = "daily_digest"
                col_tag = f".{mon['column_name']}" if mon.get("column_name") else ""
                # POL-04 / R-25: Băm định danh người dùng (GV04 / access_volume) nếu xuất hiện trong detail
                det_txt = str(res["detail"] or "")
                raw_seg = str(p.get("segment_key") or "")
                if raw_seg and (mon.get("metric") == "access_volume" or str(mon.get("monitor_id") or "").startswith("GV04.")):
                    det_txt = det_txt.replace(raw_seg, _hash_user_id(raw_seg))
                raw_msg = f"[{pri}] {table}{col_tag}: {mon['monitor_id']} {res['status']} kỳ {p['observed_for']} — {det_txt}{ml_note}"
                safe_msg = sanitize_notification_message(raw_msg, d.get("notify_content", "aggregate_only"))
                # POL-05 (UC-42.O2): Tôn trọng tuyến theo Tier (không fallback sang owner bảng khi Tier 3/4 chỉ đi digest/weekly)
                recip = self.resolve_notification_recipients(table)
                if recip["route"] in ("daily_digest", "weekly_report") and pri != "P1":
                    channel = recip["route"]
                    owner_str = recip["route"]
                else:
                    owner_str = recip["owners"][0] if recip["owners"] else self.tables[table]["owner"]
                self.con.execute("INSERT INTO notification VALUES(?,?,?,?,?,?)",
                                 (iid, p["collected_at"], pri, channel, owner_str, safe_msg))
        self.con.execute(f"UPDATE result SET incident_id=? WHERE rowid IN ({','.join('?' * len(ids))})", (iid, *ids))
        return iid

    def _peer_season_ratio(self, mon, p):
        """Tính tỷ số mùa vụ của kỳ hiện tại so với trung vị chung từ các chuỗi đồng cấp (peers)."""
        season = mon.get("seasonality", "none")
        if season == "none":
            return 1.0
        rows = self.con.execute(
            "SELECT segment_key, observed_for, value FROM metric_point WHERE table_name=? AND column_name=? AND metric=? "
            "AND segment_key!=? AND is_final=1 AND excluded=0 AND observed_for<? ORDER BY observed_for",
            (p["table_name"], p["column_name"], p["metric"], p["segment_key"], p["observed_for"]),
        ).fetchall()
        all_by = defaultdict(list)
        same_by = defaultdict(list)
        for r in rows:
            if r["value"] is None or float(r["value"]) <= 0:
                continue
            v = float(r["value"])
            all_by[r["segment_key"]].append(v)
            if self.same_season(r["observed_for"], p["observed_for"], season):
                same_by[r["segment_key"]].append(v)
        ratios = []
        for sk, all_v in all_by.items():
            same_v = same_by.get(sk) or []
            if len(all_v) >= 5 and same_v:
                med_all = st.median(all_v)
                if med_all > 0:
                    ratios.append(st.median(same_v) / med_all)
        if not ratios:
            return 1.0
        return max(0.3, min(3.0, st.median(ratios)))

    def _peer_series(self, mon, p):
        """Lấy chuỗi lịch sử các segment_key tương tự cùng monitor để phục vụ CrossSeriesForecaster."""
        rows = self.con.execute(
            "SELECT segment_key, value FROM metric_point WHERE table_name=? AND column_name=? AND metric=? "
            "AND segment_key!=? AND is_final=1 AND excluded=0 AND observed_for<? ORDER BY observed_for",
            (p["table_name"], p["column_name"], p["metric"], p["segment_key"], p["observed_for"]),
        ).fetchall()
        by_seg = defaultdict(list)
        for r in rows:
            if r["value"] is not None:
                by_seg[r["segment_key"]].append(float(r["value"]))
        return list(by_seg.values())

    def ack(self, iid, actor="", note="", at=None):
        """Chuyển sự cố sang trạng thái 'đã tiếp nhận' (vòng đời 4 trạng thái)."""
        ts_now = self._clamp_ts(at, "ack") if at else now_vn_iso()
        self.con.execute("UPDATE incident SET status='đã tiếp nhận', acked_at=?, overdue=0, overdue_at=NULL WHERE id=? AND status!=?",
                         (ts_now, iid, CLOSED))
        self.con.execute("INSERT INTO incident_event VALUES(?,?,?,?,?)", (iid, ts_now, "ack", actor, note))

    def assign(self, iid, assignee, actor="", note="", at=None):
        """Chuyển sự cố sang trạng thái 'đã giao' cho người xử lý."""
        ts_now = self._clamp_ts(at, "assign") if at else now_vn_iso()
        self.con.execute("UPDATE incident SET status='đã giao', assignee=?, overdue=0, overdue_at=NULL WHERE id=? AND status!=?",
                         (assignee, iid, CLOSED))
        self.con.execute("INSERT INTO incident_event VALUES(?,?,?,?,?)",
                         (iid, ts_now, "assign", actor, f"assignee={assignee}" + (f"; {note}" if note else "")))

    def close(self, iid, reason, root_cause="", at=None, actor=""):
        if reason not in CLOSE_REASONS:
            raise ValueError(f"lý do đóng phải thuộc {CLOSE_REASONS}")
        ts_now = self._clamp_ts(at, "close") if at else now_vn_iso()
        self.con.execute("UPDATE incident SET status=?, close_reason=?, root_cause=?, closed_at=?, suggest_close=0, overdue=0 WHERE id=?",
                         (CLOSED, reason, root_cause, ts_now, iid))
        self.con.execute("INSERT INTO incident_event VALUES(?,?,?,?,?)", (iid, ts_now, f"close:{reason}", actor, root_cause))
        mids = json.loads(self.con.execute("SELECT monitor_ids FROM incident WHERE id=?", (iid,)).fetchone()[0])
        self._sigma_cache.clear()
        if reason == "đã sửa":  # điểm lỗi thật không được học ở lần sau
            self.con.execute("UPDATE metric_point SET excluded=1 WHERE rowid IN (SELECT point_id FROM result WHERE incident_id=? AND status IN ('WARN','FAIL'))", (iid,))
        elif reason == "thay đổi có chủ đích":  # học lại từ điểm thay đổi
            for mid, first in self.con.execute("SELECT monitor_id, MIN(observed_for) FROM result WHERE incident_id=? GROUP BY monitor_id", (iid,)).fetchall():
                self.set_state(mid, reset=first)
        elif reason == "báo động giả":  # DEC-15
            sb = self.d["shadow_back"]
            for mid in mids:
                n = self.con.execute(
                    "SELECT COUNT(DISTINCT i.id) FROM (SELECT incident_id FROM result WHERE monitor_id=? ORDER BY collected_at DESC LIMIT ?) r "
                    "JOIN incident i ON i.id=r.incident_id WHERE i.close_reason='báo động giả'", (mid, sb["window"])).fetchone()[0]
                if n >= sb["false_alarms"]:
                    self.set_state(mid, mode="SHADOW")
                self.con.execute(
                    "INSERT INTO monitor_state(monitor_id, mode, false_alarms_in_window, shadow_forced) VALUES(?,?,?,?) "
                    "ON CONFLICT(monitor_id) DO UPDATE SET false_alarms_in_window=excluded.false_alarms_in_window",
                    (mid, "SHADOW" if n >= sb["false_alarms"] else "ACTIVE", int(n), 1 if n >= sb["false_alarms"] else 0),
                )

    def auto_label(self, day):
        """Chỉ dùng với dữ liệu giả lập: đóng sự cố theo ground truth như người xử lý thật."""
        ends = {r["episode"]: r["end"] for r in self.con.execute("SELECT episode, end FROM ground_truth")}
        for inc in self.con.execute("SELECT id FROM incident WHERE status!=?", (CLOSED,)).fetchall():
            eps = {r[0] for r in self.con.execute("SELECT DISTINCT injected FROM result WHERE incident_id=? AND status IN ('WARN','FAIL')", (inc["id"],))}
            if eps == {0}:
                self.close(inc["id"], "báo động giả", at=day)
            elif all(e == 0 or ends.get(e, "9999") < day for e in eps):
                self.close(inc["id"], "đã sửa", at=day)

    def refresh_incident_flags(self, now=None):
        """FIX-03 & POL-06 (UC-55, SM-04.T7–T9): cập nhật cờ 'đề xuất đóng', 'quá hạn' và 'chuyển cấp'. Engine KHÔNG tự đóng sự cố."""
        n_pass_raw = self.d.get("suggest_close_pass_n")
        n_pass = int(n_pass_raw) if (n_pass_raw is not None and str(n_pass_raw).strip() != "") else None
        sla = self.d.get("ack_sla_minutes") or {}
        rsla = self.d.get("resolve_sla_minutes") or {}  # Q-44.3: thời hạn xử lý xong, tính từ lúc mở
        esc_cfg = self.d.get("escalation") if isinstance(self.d.get("escalation"), dict) else {}
        esc_after = esc_cfg.get("after_overdue_minutes")
        esc_to = esc_cfg.get("to")
        has_sla = bool(sla or rsla)
        if not n_pass and not has_sla:
            return
        ref_now = dt(now) if now else now_vn()
        if ref_now.tzinfo is None:
            ref_now = ref_now.replace(tzinfo=TZ_VN)
        ref_iso = ref_now.isoformat(timespec="seconds")

        open_incs = self.con.execute(
            "SELECT id, monitor_ids, priority, status, opened_at, acked_at, suggest_close, overdue, overdue_at, escalated, escalated_at, escalated_to "
            "FROM incident WHERE status != ?", (CLOSED,)
        ).fetchall()
        for inc in open_incs:
            sc_val = int(inc["suggest_close"] or 0)
            ov_val = int(inc["overdue"] or 0)
            ov_at = inc["overdue_at"]
            esc_val = int(inc["escalated"] or 0)
            esc_at = inc["escalated_at"]
            esc_target = inc["escalated_to"]

            if n_pass and n_pass > 0:
                pairs = self.con.execute(
                    "SELECT DISTINCT monitor_id, segment_key FROM result WHERE incident_id=? AND status IN ('WARN','FAIL')",
                    (inc["id"],),
                ).fetchall()
                if not pairs:
                    mids = json.loads(inc["monitor_ids"] or "[]")
                    pairs = [{"monitor_id": m, "segment_key": ""} for m in mids]
                if pairs:
                    all_ok = True
                    for pr in pairs:
                        recent = self.con.execute(
                            "SELECT status FROM result WHERE monitor_id=? AND segment_key=? AND status!='SKIP' "
                            "ORDER BY collected_at DESC, rowid DESC LIMIT ?",
                            (pr["monitor_id"], pr["segment_key"], n_pass),
                        ).fetchall()
                        if len(recent) < n_pass or any(r["status"] != "PASS" for r in recent):
                            all_ok = False
                            break
                    sc_val = 1 if all_ok else 0
                else:
                    sc_val = 0

            if has_sla and inc["opened_at"]:
                # ponytail: tính theo đồng hồ 24/7 (sla_calendar), giờ hành chính khi Q-44.4 chốt khác
                op_dt = dt(inc["opened_at"])
                if op_dt.tzinfo is None:
                    op_dt = op_dt.replace(tzinfo=TZ_VN)
                elapsed_min = (ref_now - op_dt).total_seconds() / 60.0
                ack_lim = sla.get(inc["priority"]) if inc["status"] == "mới" and not inc["acked_at"] else None
                res_lim = rsla.get(inc["priority"])
                breached_lims = [float(lim) for lim in (ack_lim, res_lim) if lim is not None and elapsed_min > float(lim)]
                if breached_lims:
                    ov_val = 1
                    # Mốc bắt đầu quá hạn xác định theo hạn SLA nhỏ nhất đã bị vượt (khớp mốc phút UC-55)
                    overdue_since = op_dt + timedelta(minutes=min(breached_lims))
                    if not ov_at:
                        ov_at = overdue_since.isoformat(timespec="seconds")
                    # POL-06 (UC-55.O2, SM-04.T9): quá hạn vượt after_overdue_minutes -> đánh dấu chuyển cấp & ghi lịch sử
                    if esc_after is not None and not esc_val:
                        ov_elapsed = (ref_now - overdue_since).total_seconds() / 60.0
                        if ov_elapsed > float(esc_after):
                            esc_val = 1
                            esc_at = ref_iso
                            esc_target = str(esc_to).strip() if esc_to else None
                            note_txt = (
                                f"Chuyển cấp sau {int(esc_after)} phút quá hạn"
                                + (f" tới {esc_target}" if esc_target else " (to=null, chỉ đánh dấu theo Q-44.6)")
                            )
                            self.con.execute(
                                "INSERT INTO incident_event VALUES(?,?,?,?,?)",
                                (inc["id"], ref_iso, "escalate", "engine", note_txt),
                            )
                            # Khi escalation.to là null: chỉ đánh dấu và ghi lịch sử, KHÔNG gửi thông báo
                else:
                    ov_val = 0
                    ov_at = None
            elif has_sla:
                ov_val = 0
                ov_at = None

            self.con.execute(
                "UPDATE incident SET suggest_close=?, overdue=?, overdue_at=?, escalated=?, escalated_at=?, escalated_to=? WHERE id=?",
                (sc_val, ov_val, ov_at, esc_val, esc_at, esc_target, inc["id"]),
            )

    def replay(self, auto_label=False, now=None, refresh_ml=True):
        """Đánh giá mọi điểm chưa đánh giá theo thứ tự thu."""
        self.finalize(now)
        if refresh_ml and self.d.get("ml", {}).get("enabled", True):
            self.refresh_ml_models()
        day = None
        enforce_settle = now is not None
        self._in_replay = True
        try:
            for row in self.con.execute("SELECT rowid, * FROM metric_point WHERE evaluated=0 ORDER BY collected_at, rowid").fetchall():
                if auto_label and day and row["collected_at"][:10] != day:
                    self.auto_label(day)
                day = row["collected_at"][:10]
                p = dict(row)
                p["_enforce_settle"] = enforce_settle
                self.evaluate(p)
            if auto_label and day:
                self.auto_label(day)
        finally:
            self._in_replay = False
        self.refresh_monitor_states()
        self.refresh_incident_flags(now=now)
        self.con.commit()

    def refresh_ml_models(self):
        """Cập nhật bộ phân loại cảnh báo (ML #1) và dự báo ETA (ML #4) từ lịch sử đã chốt."""
        try:
            self._ml_clf = self.train_ml_classifier()
        except Exception as exc:
            # BUG-11 / R-22: ghi log thay vì nuốt lỗi huấn luyện ML
            logger.warning("BUG-11: lỗi huấn luyện AlertClassifier: %s", exc)
            self._ml_clf = None
        for tbl in self.tables:
            if self.tables[tbl].get("deadline"):
                try:
                    self._ml_eta[tbl] = self.train_ml_eta(tbl)
                except Exception as exc:
                    logger.warning("BUG-11: lỗi huấn luyện MLEta cho bảng %s: %s", tbl, exc)

    def run_multivariate_sweep(self, observed_for):
        """Chạy phát hiện bất thường đa chiều (ML #2) cho tất cả bảng Tier 1 tại 1 kỳ."""
        out = {}
        for tbl, info in self.tables.items():
            if info.get("tier") == 1 and tbl != "_engine":
                res = self.check_multivariate(tbl, observed_for)
                out[tbl] = res
                if res.get("status") in ("WARN", "FAIL"):
                    mid = f"ML02.{tbl}.multivariate"
                    self.con.execute(
                        "INSERT INTO result(monitor_id,point_id,table_name,column_name,metric,segment_key,observed_for,collected_at,"
                        "status,mode,value,lo,hi,score,detail,injected) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (mid, None, tbl, "", "multivariate_z", "", observed_for, self._clamp_ts(f"{observed_for}T23:59:00+07:00", mid),
                         res["status"], "ACTIVE", res["mahalanobis_sq"], None, res["fail_th"], res["mahalanobis_sq"],
                         f"D²={res['mahalanobis_sq']} (df={res['df']}) top={res['top_contributors']}", 0),
                    )
        return out

    # ---------- Lớp học máy (tầng 2) ----------
    def train_ml_classifier(self):
        """Huấn luyện bộ phân loại cảnh báo (ML #1) từ các sự cố đã đóng."""
        ml_cfg = self.d.get("ml", {})
        clf = ml_layer.AlertClassifier(min_samples=ml_cfg.get("classifier_min_samples", 10))
        rows = self.con.execute(
            "SELECT id, table_name, monitor_ids, severity, opened_at, close_reason FROM incident "
            "WHERE status=? AND close_reason IN ('đã sửa','báo động giả','thay đổi có chủ đích')",
            (CLOSED,),
        ).fetchall()
        # Tính tỷ lệ báo động giả lịch sử theo monitor
        mon_tot, mon_fp = defaultdict(int), defaultdict(int)
        for r in rows:
            for mid in json.loads(r["monitor_ids"] or "[]"):
                mon_tot[mid] += 1
                if r["close_reason"] == "báo động giả":
                    mon_fp[mid] += 1
        X, y = [], []
        sev_ord = self.d["severity_order"]
        for r in rows:
            mids = json.loads(r["monitor_ids"] or "[]")
            fp_rate = st.fmean(mon_fp[m] / max(mon_tot[m], 1) for m in mids) if mids else 0.0
            res = self.con.execute(
                "SELECT MAX(ABS(score)) z, MAX(status='FAIL') is_f, COUNT(*) cnt FROM result WHERE incident_id=?",
                (r["id"],),
            ).fetchone()
            is_wknd = dt(r["opened_at"]).weekday() >= 5 if r["opened_at"] else False
            sev_idx = sev_ord.index(r["severity"]) if r["severity"] in sev_ord else 1
            X.append(clf.featurize(fp_rate, res["z"] or 0.0, bool(res["is_f"]), is_wknd, res["cnt"] or 1, sev_idx))
            y.append(0 if r["close_reason"] == "báo động giả" else 1)
        return clf.fit(X, y)

    def check_multivariate(self, table_name, observed_for):
        """Kiểm tra bất thường đa chiều (ML #2) cho bảng Tier 1 trên vector z-score cùng kỳ."""
        if self.tables.get(table_name, {}).get("tier") != 1:
            return {"status": "SKIP", "reason": "chỉ áp dụng cho bảng Tier 1"}
        rows = self.con.execute(
            "SELECT observed_for, monitor_id, score FROM result WHERE table_name=? AND mode='ACTIVE' "
            "AND status!='SKIP' AND score IS NOT NULL AND segment_key='' AND observed_for<=? ORDER BY observed_for",
            (table_name, observed_for),
        ).fetchall()
        by_day = defaultdict(dict)
        for r in rows:
            by_day[r["observed_for"]][r["monitor_id"]] = float(r["score"])
        curr = by_day.pop(observed_for, {})
        hist = [by_day[d] for d in sorted(by_day)]
        det = ml_layer.MultivariateDetector(min_history=self.d.get("ml", {}).get("multivariate_min_history", 14))
        return det.evaluate(hist, curr)

    def train_ml_eta(self, table_name):
        """Huấn luyện mô hình dự báo giờ xong batch (ML #4); chỉ bật nếu MAE < công thức tuyến tính."""
        ml_cfg = self.d.get("ml", {})
        pred = ml_layer.MLEtaPredictor(min_batches=ml_cfg.get("eta_min_batches", 10))
        rows = self.con.execute(
            "SELECT observed_for, collected_at, value, payload FROM metric_point "
            "WHERE table_name=? AND metric='load_progress' ORDER BY observed_for, collected_at",
            (table_name,),
        ).fetchall()
        by_day = defaultdict(list)
        for r in rows:
            by_day[r["observed_for"]].append(r)
        samples = []
        for day, pts in by_day.items():
            if len(pts) < 3:
                continue
            t_start = dt(pts[0]["collected_at"])
            t_end = dt(pts[-1]["collected_at"])
            total_rows = float(pts[-1]["value"] or 0.0)
            if total_rows <= 0:
                continue
            is_wknd = dt(day).weekday() >= 5
            for p in pts[:-1]:
                pl = json.loads(p["payload"] or "{}")
                rate = float(pl.get("rate") or 0.0)
                if rate <= 0:
                    continue
                t_cur = dt(p["collected_at"])
                samples.append({
                    "batch_id": day,
                    "elapsed_min": (t_cur - t_start).total_seconds() / 60.0,
                    "progress_pct": float(p["value"] or 0.0) / total_rows,
                    "remaining_rows": max(0.0, total_rows - float(p["value"] or 0.0)),
                    "rate_per_s": rate,
                    "is_weekend": is_wknd,
                    "actual_remaining_min": max(0.0, (t_end - t_cur).total_seconds() / 60.0),
                })
        return pred.fit(samples)

    # ---------- Báo cáo ----------
    def summary(self):
        q = lambda sql, *a: self.con.execute(sql, a).fetchall()
        active = "mode='ACTIVE' AND status!='SKIP'"
        per_mon = []
        pairs = defaultdict(set)  # (monitor) -> episodes có điểm khớp
        for r in q("SELECT DISTINCT monitor_id, injected FROM result WHERE injected>0"):
            pairs[r[0]].add(r[1])
        for m in self.monitors:
            mid = m["monitor_id"]
            row = q(f"SELECT COUNT(*) n, SUM(status='WARN') w, SUM(status='FAIL') f, SUM(status IN ('WARN','FAIL') AND injected>0) tp, "
                    f"SUM(status IN ('WARN','FAIL') AND injected=0) fp FROM result WHERE monitor_id=? AND {active}", mid)[0]
            det = {r[0] for r in q(f"SELECT DISTINCT injected FROM result WHERE monitor_id=? AND injected>0 AND status IN ('WARN','FAIL') AND {active}", mid)}
            skip = q("SELECT COUNT(*) FROM result WHERE monitor_id=? AND status='SKIP'", mid)[0][0]
            n, tp, fp = row["n"] or 0, row["tp"] or 0, row["fp"] or 0
            per_mon.append({"monitor_id": mid, "met_id": m["met_id"], "method": m["method"], "eval": n, "skip": skip,
                            "warn": row["w"] or 0, "fail": row["f"] or 0, "tp": tp, "fp": fp,
                            "precision": round(tp / (tp + fp), 3) if tp + fp else None,
                            "episodes": len(pairs[mid]), "detected": len(det & pairs[mid]),
                            "mode": self.state(mid)[0]})
        episodes = []
        for g in q("SELECT * FROM ground_truth ORDER BY episode"):
            start = q("SELECT MIN(collected_at) FROM metric_point WHERE injected=?", g["episode"])[0][0]
            first = q(f"SELECT MIN(collected_at), GROUP_CONCAT(DISTINCT monitor_id) FROM result WHERE injected=? AND status IN ('WARN','FAIL') AND {active}", g["episode"])[0]
            ttd = (dt(first[0]) - dt(start)).total_seconds() / 3600 if first[0] and start else None
            episodes.append({"episode": g["episode"], "label": g["label"], "start": start, "detected_at": first[0],
                             "ttd_hours": None if ttd is None else round(ttd, 2), "by": first[1]})
        tot = q(f"SELECT COUNT(*), SUM(status='FAIL' AND injected=0), SUM(status IN ('WARN','FAIL') AND injected>0), "
                f"SUM(status IN ('WARN','FAIL') AND injected=0), SUM(injected=0) FROM result WHERE {active}")[0]
        inc = q("SELECT COUNT(*), SUM(parent_id IS NULL), SUM(parent_id IS NOT NULL), SUM(close_reason='báo động giả') FROM incident")[0]
        ttds = [e["ttd_hours"] for e in episodes if e["ttd_hours"] is not None]
        n_clean = tot[4] or 0
        return {
            "evaluations_active": tot[0], "fail_on_clean": tot[1] or 0,
            "fp_fail_rate": round((tot[1] or 0) / n_clean, 4) if n_clean else 0.0,
            "tp": tot[2] or 0, "fp": tot[3] or 0,
            "precision": round((tot[2] or 0) / ((tot[2] or 0) + (tot[3] or 0)), 3) if (tot[2] or tot[3]) else None,
            "episodes": len(episodes), "episodes_detected": len(ttds),
            "recall_episode": round(len(ttds) / len(episodes), 3) if episodes else None,
            "median_ttd_hours": round(st.median(ttds), 2) if ttds else None,
            "alerts": (tot[2] or 0) + (tot[3] or 0), "incidents": inc[0], "root_incidents": inc[1] or 0,
            "child_incidents": inc[2] or 0, "false_alarm_incidents": inc[3] or 0,
            "notifications": dict(q("SELECT priority, COUNT(*) FROM notification GROUP BY priority")),
            "inactive_by_tier": [m["monitor_id"] for m in self.inactive],
            "per_monitor": per_mon, "per_episode": episodes,
        }

    def write_run(self, runs_dir, label=""):
        runs = Path(runs_dir)
        runs.mkdir(exist_ok=True)
        prev = sorted(p for p in runs.iterdir() if p.is_dir())
        prev = prev[-1] if prev else None
        out = runs / (datetime.now().strftime("%Y%m%d-%H%M%S") + (f"-{label}" if label else ""))
        (out / "config").mkdir(parents=True)
        for f in CONFIG_FILES:
            shutil.copy(self.cfg_dir / f, out / "config" / f)
        for t in ("result", "incident", "notification"):
            cur = self.con.execute(f"SELECT * FROM {t}")
            with open(out / f"{t}s.csv", "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow([c[0] for c in cur.description])
                w.writerows(cur)
        s = self.summary()
        (out / "summary.json").write_text(json.dumps(s, ensure_ascii=False, indent=2), "utf-8")
        (out / "report.md").write_text(self.report_md(s, prev, out), "utf-8")
        dash_data = dashboard.build_dashboard_data(self, s)
        (out / "dashboard.html").write_text(dashboard.render_dashboard_html(dash_data, f"DQ Early Warning — {out.name}"), "utf-8")
        return out

    def report_md(self, s, prev, out):
        L = [f"# Báo cáo lần chạy {out.name}", "",
             "## Tổng quan", "",
             "| Chỉ số | Giá trị |", "|---|---|"]
        keys = ["evaluations_active", "fail_on_clean", "fp_fail_rate", "tp", "fp", "precision", "episodes",
                "episodes_detected", "recall_episode", "median_ttd_hours", "alerts", "incidents", "root_incidents",
                "child_incidents", "false_alarm_incidents", "notifications"]
        ps = json.loads((prev / "summary.json").read_text("utf-8")) if prev and (prev / "summary.json").exists() else None
        for k in keys:
            L.append(f"| {k} | {s[k]}" + (f" (lần trước: {ps.get(k)})" if ps and ps.get(k) != s[k] else "") + " |")
        L += ["", f"Ngưỡng chấp nhận fp_fail_rate (DEC-20): ≤ {self.d['fp_tolerance']} → "
              + ("ĐẠT" if s["fp_fail_rate"] <= self.d["fp_tolerance"] else "KHÔNG ĐẠT"), "",
              "## Theo monitor", "",
              "| monitor | MET | method | eval | skip | warn | fail | TP | FP | precision | episode phát hiện | mode |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for m in s["per_monitor"]:
            L.append(f"| {m['monitor_id']} | {m['met_id']} | {m['method']} | {m['eval']} | {m['skip']} | {m['warn']} | "
                     f"{m['fail']} | {m['tp']} | {m['fp']} | {m['precision']} | {m['detected']}/{m['episodes']} | {m['mode']} |")
        L += ["", "## Theo episode lỗi bơm vào", "", "| # | loại | bắt đầu | phát hiện lúc | sau (giờ) | monitor |", "|---|---|---|---|---|---|"]
        for e in s["per_episode"]:
            L.append(f"| {e['episode']} | {e['label']} | {e['start']} | {e['detected_at'] or 'KHÔNG PHÁT HIỆN'} | {e['ttd_hours']} | {e['by'] or ''} |")
        L += ["", "## Monitor không bật do Tier", "", ", ".join(s["inactive_by_tier"]) or "(không có)", "",
              "## Thay đổi cấu hình so với lần trước", ""]
        if prev:
            diff = []
            for f in CONFIG_FILES:
                a, b = prev / "config" / f, out / "config" / f
                if a.exists():
                    diff += difflib.unified_diff(a.read_text("utf-8").splitlines(), b.read_text("utf-8").splitlines(),
                                                 f"{prev.name}/{f}", f"{out.name}/{f}", lineterm="")
            L += ["```diff", *diff, "```"] if diff else ["(không đổi)"]
        else:
            L.append("(lần chạy đầu tiên)")
        L += ["", "## Gợi ý hiệu chỉnh", "",
              "- FP cao ở một monitor: tăng `k_fail` (params) hoặc `consecutive_n` của monitor đó.",
              "- Episode không phát hiện hoặc phát hiện muộn: giảm `k_fail`/`consecutive_n`; drift chậm thì thêm monitor CUSUM.",
              "- FP dồn vào ngày lễ/cuối tuần: bổ sung holidays.csv, kiểm tra seasonality.",
              "- Quá nhiều thông báo: kiểm tra cột upstream trong tables.csv."]
        return "\n".join(L) + "\n"
