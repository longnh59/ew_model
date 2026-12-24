"""Web UI & REST API quản trị cấu hình (config.db) và giám sát Drill-Down 3 tầng cho dq_ew.

Chạy: python web_app.py --port 8765
Mở trình duyệt: http://127.0.0.1:8765
"""
import argparse
import atexit
import difflib
import hmac
import json
import logging
import os
import sqlite3
import sys
import time
import urllib.parse
from collections import defaultdict
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

_LOGGER = logging.getLogger("dq_ew.web_app")
# ponytail: Q-36 chưa chốt giới hạn kích thước request body cuối cùng; mặc định 1 MiB
MAX_BODY_BYTES = int(os.environ.get("DQ_MAX_BODY_BYTES", str(1024 * 1024)))


class _PayloadTooLarge(Exception):
    pass


class _ConflictError(Exception):
    pass


def _is_lab_mode():
    """SIM-07 / UX-03 / R-26: Cho phép chạy chức năng Phòng thử (Lab) khi DQ_LAB_MODE!=0."""
    return os.environ.get("DQ_LAB_MODE", "1").strip().lower() not in ("0", "false", "no")


LAB_DIR = Path(__file__).resolve().parent
ROOT = LAB_DIR.parent
sys.path.insert(0, str(ROOT / "dq_ew"))
sys.path.insert(0, str(LAB_DIR))

import ai_ops
import catalog
import config_store
import db_adapters
import domains
import engine
import scheduler
sys.path.insert(0, str(ROOT / "datamind_deploy"))
import notifiers

# SIM-05: Tái sử dụng chung context manager _db từ ai_ops (không định nghĩa trùng)
_db = ai_ops._db


def _run_with_lock(fn):
    """BUG-04 / R-20: Bảo vệ mọi endpoint chạy đánh giá/nạp dữ liệu bằng khóa không chặn, trả 409 nếu đang bận."""
    if not scheduler.RUN_LOCK.acquire(blocking=False):
        raise _ConflictError("Đang có một chu kỳ thu thập/đánh giá khác đang chạy; vui lòng thử lại sau.")
    try:
        return fn()
    finally:
        scheduler.RUN_LOCK.release()

CFG_DB = LAB_DIR / "config.db"
CFG_DIR = LAB_DIR / "config"
WH_DB = LAB_DIR / "warehouse.db"
MET_DB = LAB_DIR / "metrics.db"
RUNS_DIR = LAB_DIR / "runs"
STATIC_DIR = LAB_DIR / "static"
SOURCES_FILE = ROOT / "dq_ew" / "sources.json"
LOG_FILE = LAB_DIR / "scheduler_log.jsonl"
UI_FILE = LAB_DIR / "ui_template.html"

STORE = config_store.ConfigStore(CFG_DB, CFG_DIR)
atexit.register(STORE.con.close)
DEFAULT_ACTOR = os.environ.get("DQ_DEFAULT_ACTOR", "").strip()
_LAST_INC_REFRESH_SIG = None


def _parse_int_arg(qs, key, default, lo=1, hi=365):
    """Phân tích tham số truy vấn số nguyên an toàn; ném ValueError (400) nếu không hợp lệ."""
    raw = (qs.get(key, [str(default)])[0] or "").strip()
    try:
        val = int(raw)
    except ValueError as exc:
        raise ValueError(f"Tham số '{key}' phải là số nguyên hợp lệ, nhận '{raw}'") from exc
    if val < lo or val > hi:
        raise ValueError(f"Tham số '{key}' phải nằm trong khoảng [{lo}, {hi}]")
    return val

# Nhóm kiểm tra (7 cột Ma trận Sức khỏe Tầng 1)
CATEGORIES = [
    ("freshness", "Độ kịp thời (FR)", {"hours_since_last_load", "load_interval", "event_lag", "missing_periods", "load_progress"}),
    ("volume", "Khối lượng (VO)", {"rows_inserted", "row_count", "rows_changed"}),
    ("segment", "34 Đơn vị / Phân đoạn", {"segment_row_count"}),
    ("dist", "Null / Phân phối", {"null_rate", "distinct_approx", "numeric_profile", "category_distribution", "feature_profile", "multivariate_z"}),
    ("rules", "Quy tắc / Đồng bộ", {"rule_fail_rate", "duplicate_count", "orphan_rate"}),
    ("pipeline", "Pipeline / Đối soát", {"join_ratio", "recon_diff", "job_runtime", "job_status", "failure_count", "storage_bytes", "ingest_lag"}),
    ("gov", "Schema / Quản trị", {"schema_snapshot", "metadata_completeness", "pii_untagged_count", "access_volume", "grant_snapshot", "retention_violation_count", "credential_days_left", "heartbeat"}),
]
METRIC_TO_CAT = {m: cid for cid, _, mset in CATEGORIES for m in mset}


def _latest_dashboard():
    if not RUNS_DIR.exists():
        return None
    runs = sorted((p for p in RUNS_DIR.iterdir() if p.is_dir() and (p / "dashboard.html").exists()), reverse=True)
    return runs[0] / "dashboard.html" if runs else None


def _get_overview():
    wh_rows, wh_days, wh_max = 0, 0, ""
    sq_adp = db_adapters.get_adapter("sqlite")
    if WH_DB.exists():
        with _db(WH_DB, ro=True) as c:
            tbls = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            for tbl in tbls:
                wh_rows += c.execute(f"SELECT COUNT(*) FROM {sq_adp.qid(tbl)}").fetchone()[0]
            if "src_hoso_trogiup" in tbls:
                try:
                    r = c.execute("SELECT COUNT(DISTINCT ngay_du_lieu), MAX(ngay_du_lieu) FROM src_hoso_trogiup").fetchone()
                    wh_days, wh_max = int(r[0] or 0), str(r[1] or "")
                except sqlite3.OperationalError as exc:
                    _LOGGER.warning("Không đọc được ngày dữ liệu từ src_hoso_trogiup: %s", exc)
    met_pts, open_inc, open_p1, total_inc, root_inc, child_inc, met_types = 0, 0, 0, 0, 0, 0, 0
    if MET_DB.exists():
        with _db(MET_DB, ro=True) as c:
            met_pts = c.execute("SELECT COUNT(*) FROM metric_point").fetchone()[0]
            met_types = c.execute("SELECT COUNT(DISTINCT metric) FROM metric_point").fetchone()[0]
            # BUG-09: tính ngày dữ liệu trên toàn bộ metric_point thay vì chỉ 1 bảng của domain an sinh
            mp_r = c.execute(
                "SELECT COUNT(DISTINCT substr(observed_for,1,10)), MAX(substr(observed_for,1,10)) "
                "FROM metric_point WHERE observed_for IS NOT NULL AND observed_for != ''"
            ).fetchone()
            if mp_r and mp_r[0]:
                wh_days, wh_max = int(mp_r[0]), str(mp_r[1] or "")
            total_inc = c.execute("SELECT COUNT(*) FROM incident").fetchone()[0]
            open_inc = c.execute("SELECT COUNT(*) FROM incident WHERE status != ?", (engine.CLOSED,)).fetchone()[0]
            open_p1 = c.execute("SELECT COUNT(*) FROM incident WHERE status != ? AND priority='P1'", (engine.CLOSED,)).fetchone()[0]
            root_inc = c.execute("SELECT COUNT(*) FROM incident WHERE parent_id IS NULL").fetchone()[0]
            child_inc = c.execute("SELECT COUNT(*) FROM incident WHERE parent_id IS NOT NULL").fetchone()[0]
    logs = []
    if LOG_FILE.exists():
        lines = [ln for ln in LOG_FILE.read_text("utf-8").splitlines() if ln.strip()]
        logs = [json.loads(ln) for ln in lines[-15:]][::-1]
    mons = STORE.list_monitors()
    # BUG-10: chỉ gọi _latest_dashboard() một lần
    latest_dash = _latest_dashboard()
    return {
        "warehouse_rows": wh_rows, "warehouse_days": wh_days, "warehouse_max_day": wh_max,
        "metric_points": met_pts, "distinct_metrics": met_types,
        "open_incidents": open_inc, "open_p1": open_p1, "total_incidents": total_inc,
        "root_incidents": root_inc, "child_incidents": child_inc,
        "tables_count": len(STORE.list_tables()),
        "monitors_count": len(mons), "monitors_enabled": sum(1 for m in mons if m["enabled"]),
        "latest_dashboard": str(latest_dash) if latest_dash else None,
        "logs": logs,
    }


def _get_downstream_label(table_name):
    """POL-01 (Q-57, UC-43.O1–O4): Trả trạng thái gắn nhãn 'chưa đủ dữ liệu' cho bảng/báo cáo phía sau khi có P1 mở."""
    tbl = (table_name or "").strip()
    if not tbl:
        raise ValueError("Thiếu tham số 'table'")
    if not MET_DB.exists():
        pol = STORE.get_policy()
        scope = str(pol.get("p1_label_downstream") or "all").strip()
        return {
            "table": tbl,
            "labeled": False,
            "label": None,
            "blocked": False,
            "publish_allowed": True,
            "policy_scope": scope,
            "p1_incidents": [],
            "blocking_incidents": [],
        }
    eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
    try:
        return {"table": tbl, **notifiers.get_downstream_label_status(eng, tbl)}
    finally:
        eng.con.close()


def _get_summary(window_days=7):
    """UI-02 / UX-02: Endpoint tổng hợp duy nhất cung cấp toàn bộ KPI và badge điều hướng nhất quán."""
    ov = _get_overview()
    open_root = open_root_p1 = open_child = open_suggest_close = open_overdue = failed_deliveries = 0
    has_deliv = False
    tables_with_fail = 0
    monitored_tables = len([t for t in STORE.list_tables() if t["table_name"] != "_engine"])
    if MET_DB.exists():
        with _db(MET_DB, ro=True) as c:
            open_root = c.execute(
                "SELECT COUNT(*) FROM incident WHERE parent_id IS NULL AND status != ?", (engine.CLOSED,)
            ).fetchone()[0]
            open_root_p1 = c.execute(
                "SELECT COUNT(*) FROM incident WHERE parent_id IS NULL AND status != ? AND priority = 'P1'",
                (engine.CLOSED,),
            ).fetchone()[0]
            open_child = c.execute(
                "SELECT COUNT(*) FROM incident WHERE parent_id IS NOT NULL AND status != ?", (engine.CLOSED,)
            ).fetchone()[0]
            inc_cols = {r[1] for r in c.execute("PRAGMA table_info(incident)")}
            if "suggest_close" in inc_cols:
                open_suggest_close = c.execute(
                    "SELECT COUNT(*) FROM incident WHERE parent_id IS NULL AND status != ? AND suggest_close = 1", (engine.CLOSED,)
                ).fetchone()[0]
            if "overdue" in inc_cols:
                open_overdue = c.execute(
                    "SELECT COUNT(*) FROM incident WHERE parent_id IS NULL AND status != ? AND overdue = 1", (engine.CLOSED,)
                ).fetchone()[0]
            # BUG-06: đếm số cảnh báo gửi thất bại để hiển thị trên trang Hôm nay
            has_deliv = c.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='notification_delivery'"
            ).fetchone()
            if has_deliv:
                failed_deliveries = c.execute(
                    "SELECT COUNT(*) FROM notification_delivery WHERE status='FAILED'"
                ).fetchone()[0]
            max_day = c.execute("SELECT MAX(substr(observed_for,1,10)) FROM result").fetchone()[0] or ""
            if max_day:
                tables_with_fail = c.execute(
                    "SELECT COUNT(DISTINCT table_name) FROM result "
                    "WHERE mode='ACTIVE' AND status='FAIL' AND table_name != '_engine' "
                    "AND julianday(?) - julianday(substr(observed_for,1,10)) < ?",
                    (max_day, int(window_days)),
                ).fetchone()[0]
    return {
        "open_root_incidents": int(open_root),
        "open_root_p1": int(open_root_p1),
        "open_child_incidents": int(open_child),
        "open_incidents": int(ov["open_incidents"]),
        "total_incidents": int(ov["total_incidents"]),
        "open_suggest_close": int(open_suggest_close),
        "open_overdue": int(open_overdue),
        "failed_deliveries": int(failed_deliveries),
        "delivery_available": bool(has_deliv),
        "lab_mode": _is_lab_mode(),
        "metrics_available": MET_DB.exists(),
        "as_of": engine.now_vn_iso(),
        "tables_with_fail": int(tables_with_fail),
        "monitored_tables_count": int(monitored_tables),
        "window_days": int(window_days),
        "warehouse_rows": int(ov["warehouse_rows"]),
        "warehouse_days": int(ov["warehouse_days"]),
        "warehouse_max_day": ov["warehouse_max_day"],
        "metric_points": int(ov["metric_points"]),
        "distinct_metrics": int(ov["distinct_metrics"]),
        "tables_count": int(ov["tables_count"]),
        "monitors_count": int(ov["monitors_count"]),
        "monitors_enabled": int(ov["monitors_enabled"]),
        "logs": ov["logs"],
    }


def _domain_db_map():
    return {c["domain"]: c["db_type"] for c in STORE.list_connections()}


def _list_domains():
    tables = [t for t in STORE.list_tables() if t["table_name"] != "_engine"]
    mons = STORE.list_monitors()
    tbl_dom = {t["table_name"]: (t.get("domain") or "an_sinh") for t in tables}
    wh_counts = defaultdict(int)
    sq_adp = db_adapters.get_adapter("sqlite")
    if WH_DB.exists():
        with _db(WH_DB, ro=True) as c:
            for (tbl,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
                dom = tbl_dom.get(tbl)
                if dom:
                    wh_counts[dom] += c.execute(f"SELECT COUNT(*) FROM {sq_adp.qid(tbl)}").fetchone()[0]
    inc_counts = defaultdict(int)
    if MET_DB.exists():
        with _db(MET_DB, ro=True) as c:
            # UX-02: thống nhất đếm sự cố gốc đang mở (parent_id IS NULL)
            for tbl, cnt in c.execute(
                "SELECT table_name, COUNT(*) FROM incident WHERE parent_id IS NULL AND status != ? GROUP BY table_name",
                (engine.CLOSED,),
            ):
                dom = tbl_dom.get(tbl)
                if dom:
                    inc_counts[dom] += int(cnt)
    t_by_dom = defaultdict(int)
    for t in tables:
        t_by_dom[t.get("domain") or "an_sinh"] += 1
    m_by_dom = defaultdict(int)
    for m in mons:
        m_by_dom[tbl_dom.get(m["table_name"], "an_sinh")] += 1

    out = []
    for did, meta in domains.DOMAINS.items():
        expected_t = 12 if did == "an_sinh" else len(meta.get("tables", []))
        expected_m = 54 if did == "an_sinh" else len(meta.get("monitors", []))
        rows_n = int(wh_counts.get(did, 0))
        out.append({
            "domain_id": did,
            "label": meta["label"],
            "db_type": meta["db_type"],
            "conn_id": meta["conn_id"],
            "description": meta["description"],
            "tables_count": int(t_by_dom.get(did, 0) or expected_t),
            "monitors_count": int(m_by_dom.get(did, 0) or expected_m),
            "warehouse_rows": rows_n,
            "open_incidents": int(inc_counts.get(did, 0)),
            "loaded": rows_n > 0 and t_by_dom.get(did, 0) > 0,
        })
    return out


def _get_health_matrix(window_days=7, domain=None):
    """Tầng 1 Drill-Down: Ma trận (Bảng × 7 Nhóm kiểm tra) phản ánh ngay trạng thái trong N ngày gần nhất."""
    dom_db = _domain_db_map()
    tables = [t for t in STORE.list_tables() if t["table_name"] != "_engine" and (not domain or (t.get("domain") or "an_sinh") == domain)]
    if not MET_DB.exists():
        return {"categories": [{"id": c[0], "label": c[1]} for c in CATEGORIES], "rows": [], "max_day": ""}
    with _db(MET_DB, ro=True) as c:
        max_day = c.execute("SELECT MAX(substr(observed_for,1,10)) FROM result").fetchone()[0] or ""
        rows = c.execute("""
            SELECT table_name, metric, monitor_id, segment_key, status, observed_for, value, lo, hi, score, detail
            FROM result
            WHERE mode='ACTIVE' AND status!='SKIP'
              AND julianday(?) - julianday(substr(observed_for,1,10)) < ?
            ORDER BY observed_for DESC, collected_at DESC
        """, (max_day, window_days)).fetchall()

    # Gom theo (table_name, category_id)
    grid = defaultdict(lambda: {"fail": 0, "warn": 0, "pass": 0, "top": None, "monitors": set()})
    for r in rows:
        cid = METRIC_TO_CAT.get(r["metric"], "gov")
        cell = grid[(r["table_name"], cid)]
        cell["monitors"].add(r["monitor_id"])
        st = r["status"]
        if st == "FAIL":
            cell["fail"] += 1
            if cell["top"] is None or cell["top"]["status"] != "FAIL":
                cell["top"] = dict(r)
        elif st == "WARN":
            cell["warn"] += 1
            if cell["top"] is None:
                cell["top"] = dict(r)
        else:
            cell["pass"] += 1

    out_rows = []
    for t in tables:
        tname = t["table_name"]
        cells = {}
        t_fail = t_warn = 0
        for cid, _, _ in CATEGORIES:
            g = grid.get((tname, cid))
            if not g or (g["fail"] + g["warn"] + g["pass"]) == 0:
                cells[cid] = {"status": "NONE", "fail": 0, "warn": 0, "pass": 0, "hint": ""}
            else:
                st = "FAIL" if g["fail"] > 0 else "WARN" if g["warn"] > 0 else "PASS"
                t_fail += g["fail"]
                t_warn += g["warn"]
                top = g["top"]
                hint = f"{top['segment_key'] or top['monitor_id']} ({top['observed_for'][:10]})" if top else ""
                cells[cid] = {"status": st, "fail": g["fail"], "warn": g["warn"], "pass": g["pass"], "hint": hint}
        out_rows.append({
            "table_name": tname,
            "domain": t.get("domain") or "an_sinh",
            "db_type": dom_db.get(t.get("domain") or "an_sinh", "sqlite"),
            "tier": t["computed_tier"],
            "owner": t["owner"],
            "fail": t_fail,
            "warn": t_warn,
            "cells": cells,
        })
    # Sắp xếp bảng đang có FAIL/WARN lên đầu để nhận diện ngay (Exception-First)
    out_rows.sort(key=lambda x: (-x["fail"], -x["warn"], x["tier"], x["table_name"]))
    return {"categories": [{"id": c[0], "label": c[1]} for c in CATEGORIES], "rows": out_rows, "max_day": max_day, "window_days": window_days}


def _get_unit_heatmap(table_name="src_hoso_trogiup", day=None):
    """Tầng 2 Drill-Down: Lưới Heatmap 34 Đơn vị/Tỉnh (sắp xếp tỉnh lỗi lên đầu, hiện % lệch và z-score)."""
    if not MET_DB.exists():
        return {"table_name": table_name, "day": "", "available_days": [], "units": []}
    with _db(MET_DB, ro=True) as c:
        avail = [r[0] for r in c.execute(
            "SELECT DISTINCT observed_for FROM result WHERE table_name=? AND metric='segment_row_count' AND mode='ACTIVE' ORDER BY observed_for DESC LIMIT 30",
            (table_name,),
        )]
        if not avail:
            return {"table_name": table_name, "day": "", "available_days": [], "units": []}
        target_day = day if day in avail else avail[0]
        rows = c.execute("""
            SELECT monitor_id, segment_key, observed_for, status, value, lo, hi, score, detail
            FROM result
            WHERE table_name=? AND metric='segment_row_count' AND observed_for=? AND mode='ACTIVE'
            ORDER BY collected_at DESC
        """, (table_name, target_day)).fetchall()

    # Lấy điểm chốt cuối cho mỗi tỉnh
    by_seg = {}
    for r in rows:
        if r["segment_key"] not in by_seg:
            d = dict(r)
            mid_val = (d["lo"] + d["hi"]) / 2.0 if (d["lo"] is not None and d["hi"] is not None) else None
            pct = ((d["value"] - mid_val) / mid_val * 100.0) if (mid_val and mid_val > 0 and d["value"] is not None) else None
            d["expected"] = round(mid_val, 1) if mid_val is not None else None
            d["pct_diff"] = round(pct, 1) if pct is not None else None
            by_seg[r["segment_key"]] = d

    order_map = {"FAIL": 0, "WARN": 1, "PASS": 2, "SKIP": 3}
    units = sorted(by_seg.values(), key=lambda x: (order_map.get(x["status"], 9), -(x["score"] or 0), x["segment_key"]))
    return {"table_name": table_name, "day": target_day, "available_days": avail, "units": units}


def _get_table_drilldown(table_name, category=None, window_days=7):
    """Tầng 2 Drill-Down: Danh sách tất cả monitor/metric của 1 bảng (lọc theo category) xếp FAIL/WARN lên đầu."""
    if not MET_DB.exists():
        return []
    with _db(MET_DB, ro=True) as c:
        max_day = c.execute("SELECT MAX(substr(observed_for,1,10)) FROM result").fetchone()[0] or ""
        rows = c.execute("""
            SELECT monitor_id, table_name, column_name, metric, segment_key, observed_for, status, value, lo, hi, score, detail, incident_id
            FROM result
            WHERE table_name=? AND mode='ACTIVE' AND status!='SKIP'
              AND julianday(?) - julianday(substr(observed_for,1,10)) < ?
            ORDER BY observed_for DESC, collected_at DESC
        """, (table_name, max_day, window_days)).fetchall()

    agg = {}
    for r in rows:
        if category and METRIC_TO_CAT.get(r["metric"], "gov") != category:
            continue
        k = (r["monitor_id"], r["segment_key"])
        if k not in agg:
            agg[k] = {
                "monitor_id": r["monitor_id"], "table_name": r["table_name"], "column_name": r["column_name"],
                "metric": r["metric"], "segment_key": r["segment_key"], "latest_day": r["observed_for"],
                "latest_status": r["status"], "latest_value": r["value"], "lo": r["lo"], "hi": r["hi"],
                "score": r["score"], "detail": r["detail"], "incident_id": r["incident_id"],
                "fail_cnt": 0, "warn_cnt": 0, "worst": "PASS",
            }
        item = agg[k]
        if r["status"] == "FAIL":
            item["fail_cnt"] += 1
            item["worst"] = "FAIL"
            if item["latest_status"] != "FAIL":
                item["latest_day"], item["latest_value"], item["score"], item["detail"] = r["observed_for"], r["value"], r["score"], r["detail"]
        elif r["status"] == "WARN":
            item["warn_cnt"] += 1
            if item["worst"] != "FAIL":
                item["worst"] = "WARN"

    rank = {"FAIL": 0, "WARN": 1, "PASS": 2}
    return sorted(agg.values(), key=lambda x: (rank.get(x["worst"], 9), -x["fail_cnt"], -x["warn_cnt"], -(x["score"] or 0)))


def _get_lineage_health(domain=None):
    dom_db = _domain_db_map()
    tables = [t for t in STORE.list_tables() if not domain or (t.get("domain") or "an_sinh") == domain]
    mons_by_tbl = defaultdict(int)
    for m in STORE.list_monitors():
        if m["enabled"]:
            mons_by_tbl[m["table_name"]] += 1
    wh_counts = {}
    sq_adp = db_adapters.get_adapter("sqlite")
    if WH_DB.exists():
        with _db(WH_DB, ro=True) as c:
            for (tbl,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
                wh_counts[tbl] = c.execute(f"SELECT COUNT(*) FROM {sq_adp.qid(tbl)}").fetchone()[0]
    inc_state = {}
    if MET_DB.exists():
        with _db(MET_DB, ro=True) as c:
            for r in c.execute("SELECT table_name, parent_id, priority FROM incident WHERE status != ?", (engine.CLOSED,)):
                st = inc_state.setdefault(r["table_name"], {"open_root": 0, "open": 0, "root_p1": 0, "child": 0})
                st["open"] += 1
                if r["parent_id"] is None:
                    st["open_root"] += 1
                    if r["priority"] == "P1":
                        st["root_p1"] += 1
                else:
                    st["child"] += 1
    nodes, edges = [], []
    for t in tables:
        name = t["table_name"]
        if name == "_engine":
            continue
        ups = [u.strip() for u in (t["upstream"] or "").split("|") if u.strip()]
        st = inc_state.get(name, {"open_root": 0, "open": 0, "root_p1": 0, "child": 0})
        health = "critical" if st["root_p1"] > 0 else "warning" if st["open"] > 0 else "healthy"
        dom = t.get("domain") or "an_sinh"
        nodes.append({
            "name": name, "domain": dom, "domain_label": domains.DOMAINS.get(dom, {}).get("label", dom),
            "db_type": dom_db.get(dom, "sqlite"),
            "tier": t["computed_tier"], "owner": t["owner"], "deadline": t["deadline"],
            "rows": wh_counts.get(name, 0), "monitors": mons_by_tbl.get(name, 0),
            "open_incidents": st["open_root"], "open_child_incidents": st["child"],
            "health": health, "upstream": ups,
        })
        for u in ups:
            edges.append({"from": u, "to": name})
    return {"nodes": nodes, "edges": edges}


def _get_ml_status():
    if not MET_DB.exists():
        return {}
    eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
    try:
        clf = eng.train_ml_classifier()
        eta = eng.train_ml_eta("raw_giaodich_trogiup")
        max_d = eng.con.execute("SELECT MAX(substr(observed_for,1,10)) FROM result").fetchone()[0] or ""
        mv = eng.check_multivariate("src_hoso_trogiup", max_d) if max_d else {"status": "SKIP"}
    finally:
        eng.con.close()
    return {
        "alert_classifier": clf.metrics,
        "multivariate_src": mv,
        "ml_eta_raw": {"active": eta.active, "ml_mae": eta.ml_mae, "linear_mae": eta.linear_mae},
        "cross_series_enabled": any(json.loads(m["params_json"] or "{}").get("cross_series") for m in STORE.list_monitors()),
        "trend_methods_active": [m["monitor_id"] for m in STORE.list_monitors() if m["method"] in ("HOLT_WINTERS", "STL") and m["enabled"]],
    }


def _get_series(monitor_id, segment_key="", limit=95):
    if not MET_DB.exists():
        return []
    with _db(MET_DB, ro=True) as c:
        rows = c.execute(
            "SELECT observed_for, collected_at, metric, status, mode, value, lo, hi, score, detail "
            "FROM result WHERE monitor_id=? AND segment_key=? ORDER BY observed_for DESC, collected_at DESC LIMIT ?",
            (monitor_id, segment_key, limit),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


def _get_grid(window_days=21, domain=None):
    """Dữ liệu Grid sức khỏe (Bảng × Ngày) kèm biểu đồ cột cảnh báo theo ngày và nhóm Domain."""
    dom_db = _domain_db_map()
    tables = [t for t in STORE.list_tables() if t["table_name"] != "_engine" and (not domain or (t.get("domain") or "an_sinh") == domain)]
    days_list = []
    agg = {}
    open_inc_map = defaultdict(int)
    errors = set()
    if MET_DB.exists():
        with _db(MET_DB, ro=True) as c:
            days_list = [r[0] for r in c.execute(
                "SELECT substr(observed_for,1,10) AS d FROM result WHERE observed_for != '' "
                "UNION SELECT substr(observed_for,1,10) AS d FROM collection_error WHERE observed_for != '' "
                "ORDER BY d DESC LIMIT ?",
                (int(window_days),),
            ).fetchall()]
            days_list.reverse()
            if days_list:
                d0 = days_list[0]
                errors = set(map(tuple, c.execute(
                    "SELECT DISTINCT table_name, substr(observed_for,1,10) FROM collection_error WHERE observed_for >= ?",
                    (d0,),
                )))
                # D04: cùng khóa và thứ tự với ngăn chi tiết, kể cả khi thu lại trong ngày.
                for r in c.execute(
                    "SELECT table_name, d, status, mode FROM ("
                    "SELECT table_name, substr(observed_for,1,10) d, status, mode, "
                    "ROW_NUMBER() OVER (PARTITION BY table_name, substr(observed_for,1,10), monitor_id, "
                    "COALESCE(segment_key,'') ORDER BY collected_at DESC, rowid DESC) AS rn "
                    "FROM result WHERE observed_for >= ?) WHERE rn=1",
                    (d0,),
                ):
                    key = (r["table_name"], r["d"])
                    bucket = agg.setdefault(key, {"fail": 0, "warn": 0, "pass": 0, "skip": 0, "total": 0})
                    bucket["shadow"] = bucket.get("shadow", 0) + int(r["mode"] == "SHADOW")
                    st = (r["status"] or "SKIP").upper()
                    if st == "FAIL":
                        bucket["fail"] += 1
                    elif st == "WARN":
                        bucket["warn"] += 1
                    elif st == "PASS":
                        bucket["pass"] += 1
                    else:
                        bucket["skip"] += 1
                    bucket["total"] += 1
            # UX-02: thống nhất đếm sự cố gốc đang mở (parent_id IS NULL)
            for r in c.execute(
                "SELECT table_name, COUNT(*) AS cnt FROM incident WHERE parent_id IS NULL AND status != ? GROUP BY table_name",
                (engine.CLOSED,),
            ):
                open_inc_map[r["table_name"]] = int(r["cnt"] or 0)

    tbl_names_set = {t["table_name"] for t in tables}
    day_bars = []
    for d in days_list:
        bf, bw, bp = 0, 0, 0
        for tname in tbl_names_set:
            b = agg.get((tname, d))
            if b:
                bf += b["fail"]
                bw += b["warn"]
                bp += b["pass"]
        day_bars.append({"day": d, "fail": bf, "warn": bw, "pass": bp, "total": bf + bw + bp})

    dom_order = {"an_sinh": 0, "y_te": 1, "dan_cu": 2, "thue": 3, "ngan_hang": 4, "giao_duc": 5}
    rows = []
    for t in tables:
        name = t["table_name"]
        dom = t.get("domain") or "an_sinh"
        cells = {}
        tot_fail, tot_warn = 0, 0
        for d in days_list:
            b = agg.get((name, d))
            if not b:
                cells[d] = {"status": "NONE", "fail": 0, "warn": 0, "pass": 0, "skip": 0, "total": 0}
            else:
                st = "FAIL" if b["fail"] else "WARN" if b["warn"] else "PASS" if b["pass"] else "SKIP"
                cells[d] = {"status": st, **b}
                tot_fail += b["fail"]
                tot_warn += b["warn"]
            cells[d]["collection_error"] = (name, d) in errors
        rows.append({
            "table_name": name,
            "domain": dom,
            "domain_label": domains.DOMAINS.get(dom, {}).get("label", dom),
            "db_type": dom_db.get(dom, "sqlite"),
            "tier": int(t.get("computed_tier") or t.get("tier") or 3),
            "open_incidents": open_inc_map.get(name, 0),
            "fail_sum": tot_fail,
            "warn_sum": tot_warn,
            "cells": cells,
        })
    rows.sort(key=lambda r: (dom_order.get(r["domain"], 99), -r["fail_sum"], -r["warn_sum"], r["tier"], r["table_name"]))
    return {"days": days_list, "day_bars": day_bars, "rows": rows}


def _get_grid_cell(table_name, day=""):
    """Chi tiết 1 ô (Bảng × Ngày) cho Split Inspector bên phải Airflow Grid."""
    tbl_row = next((t for t in STORE.list_tables() if t["table_name"] == table_name), None)
    dom = (tbl_row or {}).get("domain") or "an_sinh"
    dom_db = _domain_db_map()
    db_type = dom_db.get(dom, "sqlite")
    tier = int((tbl_row or {}).get("computed_tier") or (tbl_row or {}).get("tier") or 3)
    conns = [c for c in STORE.list_connections() if c.get("domain") == dom]
    conn_id = conns[0]["conn_id"] if conns else "conn_an_sinh_sqlite"

    monitors, incidents = [], []
    error_count = 0
    eff_day = day
    if MET_DB.exists():
        with _db(MET_DB, ro=True) as c:
            if not eff_day:
                r_max = c.execute(
                    "SELECT MAX(substr(observed_for,1,10)) AS d FROM result WHERE table_name=?",
                    (table_name,),
                ).fetchone()
                eff_day = (r_max["d"] if r_max and r_max["d"] else "")
            if eff_day:
                error_count = c.execute(
                    "SELECT COUNT(*) FROM collection_error WHERE table_name=? AND substr(observed_for,1,10)=?",
                    (table_name, eff_day),
                ).fetchone()[0]
                res_rows = c.execute(
                    "SELECT monitor_id, segment_key, metric, status, mode, value, lo, hi, score, detail, observed_for, collected_at, incident_id "
                    "FROM result WHERE table_name=? AND substr(observed_for,1,10)=? "
                    "ORDER BY collected_at DESC, rowid DESC",
                    (table_name, eff_day),
                ).fetchall()
                dedup = {}
                for r in res_rows:
                    dk = (r["monitor_id"], r["segment_key"] or "")
                    if dk not in dedup:
                        dedup[dk] = dict(r)
                rank_map = {"FAIL": 0, "WARN": 1, "PASS": 2}
                monitors = sorted(
                    dedup.values(),
                    key=lambda x: (
                        rank_map.get(x["status"], 3),
                        -abs(x["score"] or 0.0),
                        x["monitor_id"],
                        x["segment_key"] or "",
                    ),
                )
            inc_rows = c.execute(
                "SELECT id, table_name, monitor_ids, parent_id, severity, priority, status, opened_at, first_anomaly_at, last_anomaly_for, close_reason, root_cause, suggest_close, overdue "
                "FROM incident WHERE table_name=? AND id IN (SELECT incident_id FROM result "
                "WHERE table_name=? AND substr(observed_for,1,10)=?) ORDER BY id DESC",
                (table_name, table_name, eff_day),
            ).fetchall()
            incidents = [dict(r) for r in inc_rows]

    spec = dict(domains.DOMAINS.get(dom, {}).get("specs", {}).get(table_name) or {})
    if not spec:
        srcs = STORE.get_sources(SOURCES_FILE)
        spec = dict(srcs.get(table_name) or {"schema": "dwh", "partition_column": "ngay_du_lieu", "key_column": "id_banghi"})
    if conns and conns[0].get("schema_name"):
        spec.setdefault("schema", conns[0]["schema_name"])
    sql_preview = db_adapters.build_queries(db_type, table_name, spec)

    return {
        "table_name": table_name,
        "day": eff_day,
        "collection_errors": error_count,
        "domain": dom,
        "domain_label": domains.DOMAINS.get(dom, {}).get("label", dom),
        "db_type": db_type,
        "conn_id": conn_id,
        "tier": tier,
        "monitors": monitors,
        "incidents": incidents,
        "sql_preview": sql_preview,
    }


def _list_monitor_states():
    """FIX-05: Đọc trạng thái SHADOW/ACTIVE, số điểm đã học, lần đánh giá cuối và báo động giả DEC-15."""
    mons = {m["monitor_id"]: m for m in STORE.list_monitors()}
    states = {}
    if MET_DB.exists():
        eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
        try:
            rows = eng.con.execute(
                "SELECT monitor_id, mode, baseline_reset_at, learned_points, last_evaluated_at, false_alarms_in_window, shadow_forced "
                "FROM monitor_state ORDER BY monitor_id"
            ).fetchall()
            if not rows:
                eng.refresh_monitor_states()
                eng.con.commit()
                rows = eng.con.execute(
                    "SELECT monitor_id, mode, baseline_reset_at, learned_points, last_evaluated_at, false_alarms_in_window, shadow_forced "
                    "FROM monitor_state ORDER BY monitor_id"
                ).fetchall()
            for r in rows:
                states[r["monitor_id"]] = dict(r)
        finally:
            eng.con.close()
    out = []
    all_ids = sorted(set(mons.keys()) | set(states.keys()))
    for mid in all_ids:
        st = states.get(mid, {})
        m = mons.get(mid, {})
        out.append({
            "monitor_id": mid,
            "table_name": m.get("table_name", ""),
            "method": m.get("method", ""),
            "mode": st.get("mode", "SHADOW" if m.get("method") in ("MAD", "CUSUM", "PSI", "HOLT_WINTERS", "STL") else "ACTIVE"),
            "baseline_reset_at": st.get("baseline_reset_at"),
            "learned_points": int(st.get("learned_points") or 0),
            "last_evaluated_at": st.get("last_evaluated_at"),
            "false_alarms_in_window": int(st.get("false_alarms_in_window") or 0),
            "shadow_forced": int(st.get("shadow_forced") or 0),
        })
    return out


def _discover_segment_set(source_type, target, lookback_days=30, min_day_ratio=0.7):
    """Tự động sinh tập phân đoạn kỳ vọng từ bảng danh mục (dm_*) hoặc lịch sử partition N ngày."""
    if not WH_DB.exists():
        raise ValueError("Chưa có warehouse.db cục bộ")
    with _db(WH_DB, ro=True) as c:
        if source_type == "dm_table":
            presets = {
                "dm_tinh": ("tinh", "SELECT ten_tinh FROM dm_tinh ORDER BY ten_tinh"),
                "dm_loai_giaodich": ("loai_giao_dich", "SELECT ma_loai FROM dm_loai_giaodich ORDER BY ma_loai"),
                "dm_dvhc": ("dvhc_hieu_luc", "SELECT ma_dvhc FROM dm_dvhc WHERE con_hieu_luc=1 ORDER BY ma_dvhc"),
            }
            if target not in presets:
                raise ValueError(f"Bảng danh mục không hỗ trợ: {target}")
            set_name, sql = presets[target]
            vals = [str(r[0]) for r in c.execute(sql).fetchall() if r[0] is not None and str(r[0]).strip()]
            return {"set_name": set_name, "source": f"dm_table:{target}", "values": vals, "count": len(vals)}
        if source_type == "partition_history":
            allowed = {
                "src_hoso_trogiup.ma_tinh": ("src_hoso_trogiup", "ma_tinh", "tinh"),
                "src_hoso_trogiup.loai_giao_dich": ("src_hoso_trogiup", "loai_giao_dich", "loai_giao_dich"),
                "raw_giaodich_trogiup.ma_tinh": ("raw_giaodich_trogiup", "ma_tinh", "tinh_raw"),
            }
            if target not in allowed:
                raise ValueError(f"Nguồn partition không hỗ trợ: {target}")
            tbl, col, set_name = allowed[target]
            days = [r[0] for r in c.execute(
                f"SELECT DISTINCT ngay_du_lieu FROM {tbl} ORDER BY ngay_du_lieu DESC LIMIT ?", (int(lookback_days),)
            ).fetchall()]
            if not days:
                return {"set_name": set_name, "source": f"partition_history:{target}", "values": [], "count": 0, "days_scanned": 0}
            ph = ",".join("?" * len(days))
            rows = c.execute(
                f"SELECT {col}, COUNT(DISTINCT ngay_du_lieu) AS dc FROM {tbl} "
                f"WHERE ngay_du_lieu IN ({ph}) AND {col} IS NOT NULL AND {col}!='' GROUP BY {col} ORDER BY {col}",
                days,
            ).fetchall()
            min_days = max(1, int(len(days) * float(min_day_ratio)))
            vals = [str(r[0]) for r in rows if int(r[1]) >= min_days]
            return {
                "set_name": set_name,
                "source": f"partition_history:{target} ({len(days)} ngày, ngưỡng >= {min_days} ngày)",
                "values": vals,
                "count": len(vals),
                "days_scanned": len(days),
            }
        raise ValueError(f"source_type không hợp lệ: {source_type}")


def _list_runs():
    """FIX-08: Liệt kê các lần chạy đã lưu trong live_lab/runs/ (mới nhất lên đầu)."""
    if not RUNS_DIR.exists():
        return []
    out = []
    for p in sorted((d for d in RUNS_DIR.iterdir() if d.is_dir()), reverse=True):
        rep = p / "report.md"
        sum_f = p / "summary.json"
        if not rep.exists() and not sum_f.exists():
            continue
        summary = {}
        if sum_f.exists():
            try:
                raw_s = json.loads(sum_f.read_text("utf-8"))
                summary = {k: v for k, v in raw_s.items() if k not in ("per_monitor", "per_episode")}
            except Exception as exc:
                _LOGGER.warning("Không đọc được summary.json ở %s: %s", p.name, exc)
        out.append({
            "id": p.name,
            "has_report": rep.exists(),
            "has_dashboard": (p / "dashboard.html").exists(),
            "summary": summary,
        })
    return out


def _get_run_report(run_id, compare_id=None):
    """FIX-08: Trả report.md và diff cấu hình giữa hai lần chạy."""
    if not run_id or "/" in run_id or "\\" in run_id or ".." in run_id:
        raise ValueError("Mã lần chạy không hợp lệ")
    run_dir = RUNS_DIR / run_id
    if not run_dir.exists() or not run_dir.is_dir():
        raise FileNotFoundError(f"Không tìm thấy lần chạy '{run_id}'")
    rep_path = run_dir / "report.md"
    sum_path = run_dir / "summary.json"
    report_md = rep_path.read_text("utf-8") if rep_path.exists() else ""
    summary = json.loads(sum_path.read_text("utf-8")) if sum_path.exists() else {}

    # Tìm lần chạy so sánh (compare_id chỉ định hoặc lần chạy liền trước)
    all_runs = sorted(d.name for d in RUNS_DIR.iterdir() if d.is_dir() and (d / "config").exists())
    if not compare_id and run_id in all_runs:
        idx = all_runs.index(run_id)
        compare_id = all_runs[idx - 1] if idx > 0 else None
    diff_lines = []
    if compare_id and "/" not in compare_id and "\\" not in compare_id and ".." not in compare_id:
        prev_dir = RUNS_DIR / compare_id
        if prev_dir.exists():
            for fname in engine.CONFIG_FILES:
                a = prev_dir / "config" / fname
                b = run_dir / "config" / fname
                if a.exists() and b.exists():
                    diff_lines.extend(difflib.unified_diff(
                        a.read_text("utf-8").splitlines(),
                        b.read_text("utf-8").splitlines(),
                        fromfile=f"{compare_id}/{fname}",
                        tofile=f"{run_id}/{fname}",
                        lineterm="",
                    ))
    return {
        "id": run_id,
        "compare_id": compare_id,
        "report_md": report_md,
        "summary": {k: v for k, v in summary.items() if k not in ("per_monitor", "per_episode")},
        "config_diff": "\n".join(diff_lines),
    }


def _shift_deadlines(row, policy):
    """D01: hai hạn tính từ lúc mở theo đồng hồ 24x7 của POL-06."""
    due = {"ack_due": None, "resolve_due": None}
    if row["status"] == engine.CLOSED or not row["opened_at"]:
        return due
    start = engine.dt(row["opened_at"])
    if start.tzinfo is None:
        start = start.replace(tzinfo=engine.TZ_VN)
    for kind in ("ack", "resolve"):
        if kind == "ack" and (row["status"] != "mới" or row["acked_at"]):
            continue
        minutes = (policy.get(kind + "_sla_minutes") or {}).get(row["priority"])
        if minutes is not None:
            at = start + timedelta(minutes=float(minutes))
            due[kind + "_due"] = at.astimezone(engine.TZ_VN).isoformat(timespec="seconds")
    return due


def _check_shift_action(con, iid, action, expected, note):
    """Kiểm tra và chuyển trạng thái trong cùng giao dịch ghi của UI."""
    con.execute("BEGIN IMMEDIATE")
    current = con.execute("SELECT status FROM incident WHERE id=?", (iid,)).fetchone()
    if not current or current[0] != expected:
        raise _ConflictError("Hồ sơ đã thay đổi. Hãy làm mới và xem lại người xử lý.")
    if {"mới": "ack", "đã tiếp nhận": "assign", "đã giao": "close"}.get(expected) != action:
        raise ValueError("Thao tác không đúng bước xử lý.")
    if action == "close" and not (note or "").strip():
        raise ValueError("Cần ghi nguyên nhân trước khi đóng.")


def _incident_timeline(iid):
    """Chỉ trả mốc và kết quả giao nhận, không trả đích, thông điệp hay ghi chú thô."""
    if not MET_DB.exists():
        return {"events": [], "delivery": []}
    with _db(MET_DB, ro=True) as con:
        events = [dict(r) for r in con.execute(
            "SELECT at,action FROM incident_event WHERE incident_id=? ORDER BY at,rowid", (iid,))]
        delivery = []
        columns = {r[1] for r in con.execute("PRAGMA table_info(notification_delivery_channel)")}
        if "attempts" in columns:
            delivery = [dict(r) for r in con.execute(
                "SELECT d.dispatched_at,d.transport,d.status,d.attempts FROM notification n "
                "JOIN notification_delivery_channel d ON d.notification_rowid=n.rowid "
                "WHERE n.incident_id=? ORDER BY d.dispatched_at DESC", (iid,))]
    return {"events": events, "delivery": delivery}


def _list_incidents(flag_filter=None):
    global _LAST_INC_REFRESH_SIG
    if not MET_DB.exists():
        return []
    eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
    try:
        st = MET_DB.stat()
        sig = (str(MET_DB.resolve()), st.st_mtime_ns, st.st_size, time.strftime("%Y-%m-%dT%H:%M"))
        if _LAST_INC_REFRESH_SIG != sig:
            eng.refresh_incident_flags()
            eng.con.commit()
            st2 = MET_DB.stat()
            _LAST_INC_REFRESH_SIG = (str(MET_DB.resolve()), st2.st_mtime_ns, st2.st_size, time.strftime("%Y-%m-%dT%H:%M"))
        where, params = "", ()
        if flag_filter == "suggest_close":
            where, params = "WHERE i.suggest_close = 1 AND i.status != ?", (engine.CLOSED,)
        elif flag_filter == "overdue":
            where, params = "WHERE i.overdue = 1 AND i.status != ?", (engine.CLOSED,)
        if flag_filter == "shift":
            # Giữ đủ hồ sơ mở và gốc liên quan kể cả khi nằm ngoài 200 dòng gần nhất.
            rows = [dict(r) for r in eng.con.execute(
                "WITH recent AS (SELECT id FROM incident ORDER BY id DESC LIMIT 200), "
                "picked AS (SELECT id,parent_id FROM incident WHERE status!=? OR id IN recent), "
                "counts AS (SELECT incident_id, COUNT(*) AS n FROM result "
                "WHERE status IN ('WARN','FAIL') AND incident_id IS NOT NULL GROUP BY incident_id) "
                "SELECT i.*,COALESCE(c.n,0) alert_cnt FROM incident i LEFT JOIN counts c ON c.incident_id=i.id "
                "WHERE i.id IN (SELECT id FROM picked UNION SELECT parent_id FROM picked) ORDER BY i.id DESC",
                (engine.CLOSED,))]
            for row in rows:
                row.update(_shift_deadlines(row, eng.d))
        else:
            rows = [dict(r) for r in eng.con.execute(
                f"SELECT i.*, (SELECT COUNT(*) FROM result res WHERE res.incident_id=i.id AND res.status IN ('WARN','FAIL')) AS alert_cnt "
                f"FROM incident i {where} ORDER BY i.id DESC LIMIT 200",
                params,
            )]
    finally:
        eng.con.close()
    return rows


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, payload, ctype="application/json; charset=utf-8"):
        body = payload.encode("utf-8") if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, code, raw_bytes, ctype, extra_headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw_bytes)))
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw_bytes)

    def _body(self):
        # BUG-12: Giới hạn kích thước request body chống cạn RAM
        raw_len = (self.headers.get("Content-Length") or "0").strip()
        try:
            n = int(raw_len)
        except ValueError as exc:
            raise ValueError("Content-Length không hợp lệ") from exc
        if n < 0:
            raise ValueError("Content-Length không hợp lệ")
        if n > MAX_BODY_BYTES:
            if n <= 65536:
                try:
                    self.rfile.read(n)
                except OSError as exc:
                    _LOGGER.debug("Không thể đọc hết body quá cỡ trước khi trả 413: %s", exc)
            raise _PayloadTooLarge(f"Kích thước dữ liệu vượt giới hạn {MAX_BODY_BYTES} byte")
        obj = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        if not isinstance(obj, dict):
            raise ValueError("Payload JSON phải là đối tượng (object)")
        return obj

    def _actor(self):
        """CFG-07: Lấy actor từ header X-DQ-Actor hoặc cấu hình khởi động; thiếu thì ghi 'unknown'."""
        return (self.headers.get("X-DQ-Actor") or "").strip() or DEFAULT_ACTOR or "unknown"

    def _authorize_write(self, path, method):
        """R-14 / IAM-01: Điểm kiểm tra quyền chung cho mọi thao tác ghi (POST/DELETE).

        Fail-closed ở production (DQ_LAB_MODE=0): bắt buộc cấu hình DQ_API_TOKEN và gửi Bearer token hợp lệ.
        Ở chế độ lab cục bộ, nếu đặt DQ_API_TOKEN thì vẫn kiểm tra Bearer token nghiêm ngặt.
        """
        expected = os.environ.get("DQ_API_TOKEN", "").strip()
        if not _is_lab_mode() and not expected:
            raise PermissionError(
                f"Ở chế độ production (DQ_LAB_MODE=0) bắt buộc cấu hình DQ_API_TOKEN cho thao tác {method} {path}"
            )
        if expected:
            auth = (self.headers.get("Authorization") or "").strip()
            token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
            if not token or not hmac.compare_digest(token, expected):
                raise PermissionError(f"Thiếu hoặc sai mã xác thực Bearer cho thao tác {method} {path}")
        return self._actor()

    def _dispatch_safe(self, fn):
        """BUG-08 / R-16: Bọc xử lý ngoại lệ thống nhất cho GET/POST/DELETE."""
        try:
            return fn()
        except _PayloadTooLarge as exc:
            return self._send(413, {"error": str(exc)})
        except _ConflictError as exc:
            return self._send(409, {"error": str(exc)})
        except PermissionError as exc:
            return self._send(403, {"error": str(exc)})
        except FileNotFoundError as exc:
            return self._send(404, {"error": str(exc)})
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            return self._send(400, {"error": str(exc)})
        except Exception:
            _LOGGER.exception("Lỗi máy chủ nội bộ tại %s %s", self.command, self.path)
            return self._send(500, {"error": "Lỗi máy chủ nội bộ"})

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        self._dispatch_safe(self._handle_get)

    def _handle_get(self):
        u = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(u.query)
        if u.path == "/":
            return self._send(200, UI_FILE.read_text("utf-8"), "text/html; charset=utf-8")
        if u.path.startswith("/static/"):
            rel = urllib.parse.unquote(u.path[len("/static/"):])
            base = STATIC_DIR.resolve()
            target = (base / rel).resolve()
            if not str(target).startswith(str(base)) or not target.is_file():
                return self._send(404, {"error": "Not found"})
            ext_map = {
                ".woff2": "font/woff2",
                ".woff": "font/woff",
                ".css": "text/css; charset=utf-8",
                ".js": "application/javascript; charset=utf-8",
                ".txt": "text/plain; charset=utf-8",
                ".svg": "image/svg+xml",
            }
            ext = target.suffix.lower()
            ctype = ext_map.get(ext, "application/octet-stream")
            cc = "public, max-age=86400" if ext in (".woff2", ".woff") else "no-cache"
            return self._send_bytes(200, target.read_bytes(), ctype, {"Cache-Control": cc})
        if u.path == "/dashboard":
            p = _latest_dashboard()
            if p and p.exists():
                return self._send(200, p.read_text("utf-8"), "text/html; charset=utf-8")
            return self._send(404, "Chưa có dashboard.html", "text/plain; charset=utf-8")
        if u.path.startswith("/api/runs/") and u.path.endswith("/report"):
            run_id = urllib.parse.unquote(u.path[len("/api/runs/"):-len("/report")])
            cmp_id = qs.get("compare", [None])[0]
            return self._send(200, _get_run_report(run_id, compare_id=cmp_id))
        if u.path.startswith("/api/assets/"):
            fqn = urllib.parse.unquote(u.path[len("/api/assets/"):])
            asset = STORE.get_asset(fqn)
            if not asset:
                return self._send(404, {"error": f"Không tìm thấy đặc tả tài sản '{fqn}'"})
            return self._send(200, asset)

        def _llm_cfg():
            cfg = STORE.get_defaults().get("llm_config", {"api_url": "", "model": "qwen2.5:14b"})
            api_key_in_db = isinstance(cfg, dict) and bool(cfg.get("api_key"))
            env_key_set = bool(os.environ.get("DQ_LLM_API_KEY", "").strip())
            return {
                "api_url": (cfg.get("api_url") or "").strip(),
                "model": (cfg.get("model") or "qwen2.5:14b").strip(),
                "api_key_set": env_key_set,
                "api_key_source": "env:DQ_LLM_API_KEY",
                "api_key_in_db": api_key_in_db,
                "user_segment_hashed": True,
                "zero_raw_pii_verified": (not api_key_in_db),
            }

        routes = {
            "/healthz": lambda: {"ok": True},
            "/api/downstream-label": lambda: _get_downstream_label(qs.get("table", [""])[0]),
            "/api/summary": lambda: _get_summary(_parse_int_arg(qs, "days", 7)),
            "/api/health-matrix": lambda: _get_health_matrix(_parse_int_arg(qs, "days", 7), domain=qs.get("domain", [None])[0] or None),
            "/api/grid": lambda: _get_grid(_parse_int_arg(qs, "days", 21), domain=qs.get("domain", [None])[0] or None),
            "/api/grid/cell": lambda: _get_grid_cell(qs.get("table", ["src_hoso_trogiup"])[0], qs.get("day", [""])[0]),
            "/api/lineage-health": lambda: _get_lineage_health(domain=qs.get("domain", [None])[0] or None),
            "/api/unit-heatmap": lambda: _get_unit_heatmap(qs.get("table", ["src_hoso_trogiup"])[0], qs.get("day", [None])[0]),
            "/api/table-drilldown": lambda: _get_table_drilldown(
                qs.get("table", ["src_hoso_trogiup"])[0],
                qs.get("category", [None])[0] or None,
                _parse_int_arg(qs, "days", 7),
            ),
            "/api/series": lambda: _get_series(qs.get("monitor_id", [""])[0], qs.get("segment_key", [""])[0]),
            "/api/ai/history": lambda: ai_ops.list_ai_history(MET_DB),
            "/api/ai/llm-config": _llm_cfg,
            "/api/incidents/timeline": lambda: _incident_timeline(int(qs.get("id", [""])[0])),
            "/api/incidents": lambda: _list_incidents(qs.get("filter", [None])[0]),
            "/api/runs": _list_runs,
            "/api/assets": lambda: STORE.list_assets(include_missing=True),
            "/api/overview": _get_overview,
            "/api/domains": _list_domains,
            "/api/ml-status": _get_ml_status,
            "/api/tables": STORE.list_tables,
            "/api/monitors": STORE.list_monitors,
            "/api/monitor-schema": lambda: config_store.MONITOR_PARAMS_SCHEMA,
            "/api/monitor-state": _list_monitor_states,
            "/api/defaults": STORE.get_defaults,
            "/api/dec-meta": STORE.get_dec_meta,
            "/api/defaults-diff": STORE.get_defaults_diff,
            "/api/policy": STORE.get_policy,
            "/api/policy-meta": STORE.get_policy_meta,
            "/api/holidays": STORE.list_holidays,
            "/api/maintenance": STORE.list_maintenance,
            "/api/schedules": STORE.list_schedules,
            "/api/channels": STORE.list_channels,
            "/api/connections": STORE.list_connections,
            "/api/db-dialects": db_adapters.list_dialects,
            "/api/sources": lambda: STORE.get_sources(SOURCES_FILE),
            "/api/audit": STORE.list_audit,
        }
        if u.path in routes:
            return self._send(200, routes[u.path]())
        return self._send(404, {"error": "Not found"})

    def _reject_assets_write(self):
        try:
            n = int(self.headers.get("Content-Length") or "0")
            if 0 < n <= MAX_BODY_BYTES:
                self.rfile.read(n)
        except (ValueError, OSError) as exc:
            _LOGGER.debug("Bỏ qua lỗi đọc body khi từ chối 405: %s", exc)
        return self._send(405, {
            "error": "cfg_assets là bản sao chỉ đọc từ OpenMetadata/file (DEC-SPEC-01); API web không hỗ trợ ghi trực tiếp."
        })

    def do_POST(self):
        self._dispatch_safe(self._handle_post)

    def _handle_post(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/api/assets" or u.path.startswith("/api/assets/"):
            return self._reject_assets_write()
        actor = self._authorize_write(u.path, "POST")
        data = self._body()

        def _post_llm_config():
            new_cfg = {
                "api_url": data.get("api_url", "").strip(),
                "model": data.get("model", "qwen2.5:14b").strip() or "qwen2.5:14b",
            }
            STORE.set_default("llm_config", new_cfg, actor=actor)
            return {"ok": True}

        def _post_tables_suggest():
            adp = catalog.LocalCatalogAdapter(CFG_DIR)
            sugs = adp.suggest_monitors(data["table_name"], int(data.get("tier", 1)), key_column="id_banghi")
            existing = {m["monitor_id"] for m in STORE.list_monitors()}
            added = 0
            for s in sugs:
                if s["monitor_id"] not in existing:
                    STORE.upsert_monitor(s, actor=actor)
                    added += 1
            return {"ok": True, "added": added}

        def _post_seg_discover():
            res = _discover_segment_set(
                data.get("source_type", "dm_table"),
                data.get("target", "dm_tinh"),
                lookback_days=int(data.get("lookback_days", 30)),
                min_day_ratio=float(data.get("min_day_ratio", 0.7)),
            )
            if data.get("apply"):
                segs = dict(STORE.get_defaults().get("segment_sets") or {})
                segs[res["set_name"]] = res["values"]
                STORE.set_default("segment_sets", segs, actor=actor)
                res["applied"] = True
            return res

        def _post_conn_test():
            cfg = data
            if data.get("conn_id") and not data.get("db_type"):
                conns = {c["conn_id"]: c for c in STORE.list_connections()}
                if data["conn_id"] not in conns:
                    raise FileNotFoundError(f"Không tìm thấy kết nối '{data['conn_id']}'")
                cfg = conns[data["conn_id"]]
            return db_adapters.test_connection(cfg)

        def _post_domains_load():
            # SIM-07 / UX-03 / R-26 & R-20: chặn sinh dữ liệu giả ở production, giữ RUN_LOCK chống chồng lệnh
            if not _is_lab_mode():
                raise PermissionError("Chức năng nạp dữ liệu giả lập (Phòng thử Lab) bị tắt khi DQ_LAB_MODE=0")
            dids = data.get("domains") or list(domains.NEW_DOMAIN_IDS)
            days = int(data.get("days", 45))
            res = _run_with_lock(lambda: domains.backfill_domains(WH_DB, MET_DB, CFG_DIR, STORE, domain_ids=dids, days=days))
            return {"ok": True, **res}

        def _post_conn_dry_run():
            db_type = (data.get("db_type") or "").strip().lower()
            schema = (data.get("schema") or "").strip()
            if data.get("conn_id"):
                conns = {c["conn_id"]: c for c in STORE.list_connections()}
                c = conns.get(data["conn_id"])
                if c:
                    db_type = db_type or c["db_type"]
                    schema = schema or c["schema_name"]
            db_type = db_type or "postgresql"
            tbl = (data.get("table_name") or "raw_giao_dich").strip()
            spec = data.get("spec")
            if not spec:
                srcs = STORE.get_sources(SOURCES_FILE)
                spec = dict(srcs.get(tbl) or srcs.get("raw_giao_dich") or {
                    "schema": schema or "dwh",
                    "partition_column": "ngay_du_lieu",
                    "key_column": "id_banghi",
                    "segment_columns": {"ma_tinh": "tinh"},
                    "null_columns": ["so_dinh_danh"],
                    "distinct_columns": ["so_dinh_danh"],
                    "numeric_columns": ["so_tien"],
                    "category_columns": ["loai_giao_dich"],
                })
            if schema:
                spec = {**spec, "schema": schema}
            queries = db_adapters.build_queries(db_type, tbl, spec)
            return {"db_type": db_type, "table_name": tbl, "schema": spec.get("schema", ""), "queries": queries}

        def _post_incident_action():
            eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
            try:
                iid = int(data["id"])
                act = data["action"]
                if "expected_status" in data:
                    _check_shift_action(eng.con, iid, act, data["expected_status"], data.get("note"))
                if act == "ack":
                    eng.ack(iid, actor=actor, note=data.get("note", ""))
                elif act == "assign":
                    # BUG-09 / R-17: bắt buộc truyền assignee, không tự gán định danh cá nhân mặc định
                    assignee = str(data.get("assignee") or "").strip()
                    if not assignee:
                        raise ValueError("Thiếu tên người xử lý (assignee)")
                    eng.assign(iid, assignee, actor=actor, note=data.get("note", ""))
                elif act == "close":
                    reason = data.get("reason", "đã sửa")
                    if reason not in engine.CLOSE_REASONS:
                        raise ValueError(f"Lý do đóng phải thuộc {engine.CLOSE_REASONS}")
                    eng.close(iid, reason, root_cause=data.get("note", ""), actor=actor)
                else:
                    raise ValueError(f"Hành động không hợp lệ: {act}")
                eng.con.commit()
                row = eng.con.execute("SELECT * FROM incident WHERE id=?", (iid,)).fetchone()
            finally:
                eng.con.close()
            return {"ok": True, "incident": dict(row) if row else None}

        def _post_run():
            mode = data.get("mode")
            if mode in ("advance", "daily") or data.get("fault") or data.get("slow_batch"):
                if not _is_lab_mode():
                    raise PermissionError(f"Chế độ giả lập '{mode}' của Phòng thử (Lab) bị tắt khi DQ_LAB_MODE=0")

            def _exec():
                t0 = time.perf_counter()
                if mode == "advance":
                    res = scheduler.run_advance(
                        n_days=int(data.get("days", 1)),
                        fault=data.get("fault") or None,
                        slow_batch=bool(data.get("slow_batch", False)),
                    )
                elif mode == "daily":
                    res = scheduler.run_daily(
                        day_s=data.get("date") or None,
                        fault=data.get("fault") or None,
                        slow_batch=bool(data.get("slow_batch", False)),
                    )
                elif mode == "k03":
                    res = scheduler.run_k03()
                elif mode == "k04":
                    res = scheduler.run_k04()
                elif mode == "k05":
                    res = scheduler.run_k05(day_s=data.get("date") or None)
                elif mode == "replay":
                    eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
                    try:
                        eng.replay(auto_label=False)
                        out = eng.write_run(RUNS_DIR, "web-replay")
                        res = {
                            "ok": True,
                            "run_dir": str(out),
                            "summary": {k: v for k, v in eng.summary().items() if k not in ("per_monitor", "per_episode")},
                        }
                    finally:
                        eng.con.close()
                else:
                    raise ValueError(f"mode không hợp lệ: {mode}")
                res["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 1)
                return res

            return _run_with_lock(_exec)

        # SIM-06 / R-15: Bảng route POST khai báo tập trung
        post_routes = {
            "/api/ai/llm-config": _post_llm_config,
            "/api/ai/ml-run": lambda: _run_with_lock(lambda: ai_ops.run_ml_pipeline(MET_DB, CFG_DIR)),
            "/api/ai/plan/draft": lambda: ai_ops.create_action_plan(
                MET_DB, WH_DB, CFG_DIR, int(data["incident_id"]),
                llm_cfg=STORE.get_defaults().get("llm_config", {}),
            ),
            "/api/ai/plan/review": lambda: ai_ops.review_action_plan(
                MET_DB, int(data["plan_id"]), data["decision"],
                edits=data.get("edits"), reviewer=data.get("reviewer") or actor,
                review_note=data.get("review_note", ""),
            ),
            "/api/ai/plan/execute": lambda: _run_with_lock(lambda: ai_ops.execute_approved_plan(MET_DB, WH_DB, CFG_DIR, int(data["plan_id"]))),
            "/api/ai/diagnose": lambda: ai_ops.diagnose_incident(
                MET_DB, WH_DB, CFG_DIR, int(data["incident_id"]),
                llm_cfg=STORE.get_defaults().get("llm_config", {}),
            ),
            "/api/ai/agent-run": lambda: ai_ops.run_remediation_agent(
                MET_DB, WH_DB, CFG_DIR, int(data["incident_id"]),
                execute=False, allow_backfill=False,
                llm_cfg=STORE.get_defaults().get("llm_config", {}),
            ),
            "/api/tables": lambda: (STORE.upsert_table(data, actor=actor), {"ok": True})[1],
            "/api/tables/confirm-tier": lambda: {"ok": True, "table": STORE.confirm_tier(data["table_name"], actor=actor)},
            "/api/tables/suggest": _post_tables_suggest,
            "/api/monitors": lambda: (STORE.upsert_monitor(data, actor=actor), {"ok": True})[1],
            "/api/defaults": lambda: (STORE.set_default(data["key"], data["value"], actor=actor), {"ok": True})[1],
            "/api/policy": lambda: (STORE.set_policy(data["key"], data["value"], actor=actor), {"ok": True})[1],
            "/api/segment-sets/discover": _post_seg_discover,
            "/api/holidays": lambda: (STORE.upsert_holiday(data["date"], data["label"], actor=actor), {"ok": True})[1],
            "/api/maintenance": lambda: {"ok": True, "id": STORE.add_maintenance(data["start_date"], data["end_date"], data.get("table_name", "*"), data["reason"], actor=actor)},
            "/api/schedules": lambda: (STORE.upsert_schedule(data, actor=actor), {"ok": True})[1],
            "/api/channels": lambda: {"ok": True, "channel": STORE.upsert_channel(data, actor=actor)},
            "/api/connections": lambda: {"ok": True, "connection": STORE.upsert_connection(data, actor=actor)},
            "/api/connections/test": _post_conn_test,
            "/api/domains/load": _post_domains_load,
            "/api/connections/dry-run": _post_conn_dry_run,
            "/api/sources": lambda: {"ok": True, "sources": STORE.save_sources(data, SOURCES_FILE, actor=actor)},
            "/api/audit/restore": lambda: {"ok": True, **STORE.restore_audit(int(data["audit_id"]), actor=actor, sources_path=SOURCES_FILE)},
            "/api/incidents/action": _post_incident_action,
            "/api/run": _post_run,
        }
        if u.path in post_routes:
            return self._send(200, post_routes[u.path]())
        return self._send(404, {"error": "Unknown endpoint"})

    def do_PUT(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/api/assets" or u.path.startswith("/api/assets/"):
            return self._reject_assets_write()
        self._send(405, {"error": "Method Not Allowed"})

    def do_PATCH(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/api/assets" or u.path.startswith("/api/assets/"):
            return self._reject_assets_write()
        self._send(405, {"error": "Method Not Allowed"})

    def do_DELETE(self):
        self._dispatch_safe(self._handle_delete)

    def _handle_delete(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/api/assets" or u.path.startswith("/api/assets/"):
            return self._reject_assets_write()
        qs = urllib.parse.parse_qs(u.query)
        actor = self._authorize_write(u.path, "DELETE")
        # SIM-06 / R-15: Bảng route DELETE khai báo tập trung
        delete_routes = {
            "/api/tables": lambda: STORE.delete_table(qs.get("name", [""])[0], actor=actor),
            "/api/monitors": lambda: STORE.delete_monitor(qs.get("id", [""])[0], actor=actor),
            "/api/holidays": lambda: STORE.delete_holiday(qs.get("date", [""])[0], actor=actor),
            "/api/maintenance": lambda: STORE.delete_maintenance(qs.get("id", ["0"])[0], actor=actor),
            "/api/channels": lambda: STORE.delete_channel(qs.get("id", ["0"])[0], actor=actor),
            "/api/connections": lambda: STORE.delete_connection(qs.get("id", [""])[0], actor=actor),
        }
        if u.path in delete_routes:
            delete_routes[u.path]()
            return self._send(200, {"ok": True})
        return self._send(404, {"error": "Unknown endpoint"})


def main():
    global DEFAULT_ACTOR
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--default-actor", default="", help="Tên actor mặc định khi thiếu header X-DQ-Actor")
    a = ap.parse_args()
    if a.default_actor:
        DEFAULT_ACTOR = a.default_actor.strip()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"DQ Early Warning Config UI đang chạy tại http://{a.host}:{a.port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
