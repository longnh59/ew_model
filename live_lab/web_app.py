"""Web UI & REST API quản trị cấu hình (config.db) và vận hành engine cảnh báo sớm dq_ew.

Chạy: python web_app.py --port 8765
Mở trình duyệt: http://127.0.0.1:8765
Thuần Python stdlib (http.server + sqlite3), giao diện nạp từ ui_template.html (chuẩn Primer/Carbon/Grafana).
"""
import argparse
import json
import sqlite3
import sys
import time
import urllib.parse
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
ROOT = LAB_DIR.parent
sys.path.insert(0, str(ROOT / "dq_ew"))
sys.path.insert(0, str(LAB_DIR))

import catalog
import config_store
import engine
import scheduler

CFG_DB = LAB_DIR / "config.db"
CFG_DIR = LAB_DIR / "config"
WH_DB = LAB_DIR / "warehouse.db"
MET_DB = LAB_DIR / "metrics.db"
RUNS_DIR = LAB_DIR / "runs"
LOG_FILE = LAB_DIR / "scheduler_log.jsonl"
UI_FILE = LAB_DIR / "ui_template.html"

STORE = config_store.ConfigStore(CFG_DB, CFG_DIR)


def _latest_dashboard():
    if not RUNS_DIR.exists():
        return None
    runs = sorted((p for p in RUNS_DIR.iterdir() if p.is_dir() and (p / "dashboard.html").exists()), reverse=True)
    return runs[0] / "dashboard.html" if runs else None


def _get_overview():
    wh_rows = 0
    if WH_DB.exists():
        c = sqlite3.connect(str(WH_DB))
        for (tbl,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            wh_rows += c.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
        c.close()
    met_pts, open_inc, open_p1, total_inc, root_inc, child_inc = 0, 0, 0, 0, 0, 0
    if MET_DB.exists():
        c = sqlite3.connect(str(MET_DB))
        met_pts = c.execute("SELECT COUNT(*) FROM metric_point").fetchone()[0]
        total_inc = c.execute("SELECT COUNT(*) FROM incident").fetchone()[0]
        open_inc = c.execute("SELECT COUNT(*) FROM incident WHERE status != ?", (engine.CLOSED,)).fetchone()[0]
        open_p1 = c.execute("SELECT COUNT(*) FROM incident WHERE status != ? AND priority='P1'", (engine.CLOSED,)).fetchone()[0]
        root_inc = c.execute("SELECT COUNT(*) FROM incident WHERE parent_id IS NULL").fetchone()[0]
        child_inc = c.execute("SELECT COUNT(*) FROM incident WHERE parent_id IS NOT NULL").fetchone()[0]
        c.close()
    logs = []
    if LOG_FILE.exists():
        lines = [ln for ln in LOG_FILE.read_text("utf-8").splitlines() if ln.strip()]
        logs = [json.loads(ln) for ln in lines[-15:]][::-1]
    mons = STORE.list_monitors()
    return {
        "warehouse_rows": wh_rows,
        "metric_points": met_pts,
        "open_incidents": open_inc,
        "open_p1": open_p1,
        "total_incidents": total_inc,
        "root_incidents": root_inc,
        "child_incidents": child_inc,
        "tables_count": len(STORE.list_tables()),
        "monitors_count": len(mons),
        "monitors_enabled": sum(1 for m in mons if m["enabled"]),
        "latest_dashboard": str(_latest_dashboard()) if _latest_dashboard() else None,
        "logs": logs,
    }


def _get_lineage_health():
    """Trả về danh sách node & cạnh lineage kèm số bản ghi thật, số monitor và trạng thái sự cố."""
    tables = STORE.list_tables()
    mons_by_tbl = defaultdict(int)
    for m in STORE.list_monitors():
        if m["enabled"]:
            mons_by_tbl[m["table_name"]] += 1

    wh_counts = {}
    if WH_DB.exists():
        c = sqlite3.connect(str(WH_DB))
        for (tbl,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            wh_counts[tbl] = c.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
        c.close()

    inc_state = {}  # table -> {open, root_p1, child}
    if MET_DB.exists():
        c = sqlite3.connect(str(MET_DB))
        c.row_factory = sqlite3.Row
        for r in c.execute("SELECT table_name, parent_id, priority FROM incident WHERE status != ?", (engine.CLOSED,)):
            st = inc_state.setdefault(r["table_name"], {"open": 0, "root_p1": 0, "child": 0})
            st["open"] += 1
            if r["parent_id"] is None and r["priority"] == "P1":
                st["root_p1"] += 1
            elif r["parent_id"] is not None:
                st["child"] += 1
        c.close()

    nodes, edges = [], []
    for t in tables:
        name = t["table_name"]
        if name == "_engine":
            continue
        ups = [u.strip() for u in (t["upstream"] or "").split("|") if u.strip()]
        st = inc_state.get(name, {"open": 0, "root_p1": 0, "child": 0})
        health = "critical" if st["root_p1"] > 0 else "warning" if st["open"] > 0 else "healthy"
        nodes.append({
            "name": name, "tier": t["computed_tier"], "owner": t["owner"], "deadline": t["deadline"],
            "rows": wh_counts.get(name, 0), "monitors": mons_by_tbl.get(name, 0),
            "open_incidents": st["open"], "health": health, "upstream": ups,
        })
        for u in ups:
            edges.append({"from": u, "to": name})
    return {"nodes": nodes, "edges": edges}


def _list_series_keys():
    """Liệt kê các chuỗi (monitor_id, segment_key) có dữ liệu số trong metrics.db để vẽ Hình 6."""
    if not MET_DB.exists():
        return []
    c = sqlite3.connect(str(MET_DB))
    c.row_factory = sqlite3.Row
    rows = c.execute(
        "SELECT monitor_id, table_name, column_name, metric, segment_key, COUNT(*) n, "
        "SUM(status='FAIL') fails, SUM(status='WARN') warns "
        "FROM result WHERE value IS NOT NULL "
        "GROUP BY monitor_id, table_name, column_name, metric, segment_key "
        "ORDER BY fails DESC, warns DESC, table_name, monitor_id, segment_key"
    ).fetchall()
    c.close()
    return [dict(r) for r in rows]


def _get_series(monitor_id, segment_key="", limit=90):
    if not MET_DB.exists():
        return []
    c = sqlite3.connect(str(MET_DB))
    c.row_factory = sqlite3.Row
    rows = c.execute(
        "SELECT observed_for, collected_at, status, mode, value, lo, hi, score, detail "
        "FROM result WHERE monitor_id=? AND segment_key=? ORDER BY observed_for DESC, collected_at DESC LIMIT ?",
        (monitor_id, segment_key, limit),
    ).fetchall()
    c.close()
    return [dict(r) for r in reversed(rows)]


def _list_incidents():
    if not MET_DB.exists():
        return []
    c = sqlite3.connect(str(MET_DB))
    c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute(
        "SELECT i.*, (SELECT COUNT(*) FROM result res WHERE res.incident_id=i.id AND res.status IN ('WARN','FAIL')) AS alert_cnt "
        "FROM incident i ORDER BY i.id DESC LIMIT 120"
    )]
    c.close()
    return rows


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, payload, ctype="application/json; charset=utf-8"):
        body = payload.encode("utf-8") if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(u.query)
        if u.path == "/":
            return self._send(200, UI_FILE.read_text("utf-8"), "text/html; charset=utf-8")
        if u.path == "/dashboard":
            p = _latest_dashboard()
            if p and p.exists():
                return self._send(200, p.read_text("utf-8"), "text/html; charset=utf-8")
            return self._send(404, "Chưa có dashboard.html — hãy chạy Daily hoặc Replay trước.", "text/plain; charset=utf-8")
        if u.path == "/api/series":
            mid = qs.get("monitor_id", [""])[0]
            seg = qs.get("segment_key", [""])[0]
            return self._send(200, _get_series(mid, seg))
        routes = {
            "/api/overview": _get_overview,
            "/api/lineage-health": _get_lineage_health,
            "/api/series-list": _list_series_keys,
            "/api/tables": STORE.list_tables,
            "/api/monitors": STORE.list_monitors,
            "/api/defaults": STORE.get_defaults,
            "/api/holidays": STORE.list_holidays,
            "/api/schedules": STORE.list_schedules,
            "/api/incidents": _list_incidents,
            "/api/audit": STORE.list_audit,
        }
        if u.path in routes:
            return self._send(200, routes[u.path]())
        self._send(404, {"error": "Not found"})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        try:
            data = self._body()
            if u.path == "/api/tables":
                STORE.upsert_table(data)
                return self._send(200, {"ok": True})
            if u.path == "/api/tables/suggest":
                adp = catalog.LocalCatalogAdapter(CFG_DIR)
                sugs = adp.suggest_monitors(data["table_name"], int(data.get("tier", 1)), key_column="id_banghi")
                existing = {m["monitor_id"] for m in STORE.list_monitors()}
                added = 0
                for s in sugs:
                    if s["monitor_id"] not in existing:
                        STORE.upsert_monitor(s, actor="catalog_suggest")
                        added += 1
                return self._send(200, {"ok": True, "added": added})
            if u.path == "/api/monitors":
                STORE.upsert_monitor(data)
                return self._send(200, {"ok": True})
            if u.path == "/api/defaults":
                STORE.set_default(data["key"], data["value"])
                return self._send(200, {"ok": True})
            if u.path == "/api/holidays":
                STORE.upsert_holiday(data["date"], data["label"])
                return self._send(200, {"ok": True})
            if u.path == "/api/schedules":
                STORE.upsert_schedule(data)
                return self._send(200, {"ok": True})
            if u.path == "/api/incidents/action":
                eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
                iid = int(data["id"])
                act = data["action"]
                if act == "ack":
                    eng.ack(iid, actor="web_ui", note=data.get("note", ""))
                elif act == "assign":
                    eng.assign(iid, data.get("assignee", "de_long"), actor="web_ui", note=data.get("note", ""))
                elif act == "close":
                    eng.close(iid, data.get("reason", "đã sửa"), root_cause=data.get("note", ""), actor="web_ui")
                eng.con.commit()
                return self._send(200, {"ok": True})
            if u.path == "/api/run":
                t0 = time.perf_counter()
                mode = data.get("mode")
                if mode == "daily":
                    res = scheduler.run_daily(
                        day_s=data.get("date") or None,
                        fault=data.get("fault") or None,
                        slow_batch=bool(data.get("slow_batch", False)),
                    )
                elif mode == "k03":
                    res = scheduler.run_k03()
                elif mode == "k04":
                    res = scheduler.run_k04()
                elif mode == "replay":
                    eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
                    eng.replay(auto_label=False)
                    out = eng.write_run(RUNS_DIR, "web-replay")
                    res = {"ok": True, "run_dir": str(out), "summary": {k: v for k, v in eng.summary().items() if k not in ("per_monitor", "per_episode")}}
                else:
                    return self._send(400, {"error": f"mode không hợp lệ: {mode}"})
                res["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 1)
                return self._send(200, res)
            return self._send(404, {"error": "Unknown endpoint"})
        except Exception as exc:
            return self._send(400, {"error": str(exc)})

    def do_DELETE(self):
        u = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(u.query)
        if u.path == "/api/tables":
            STORE.delete_table(qs.get("name", [""])[0])
            return self._send(200, {"ok": True})
        if u.path == "/api/monitors":
            STORE.delete_monitor(qs.get("id", [""])[0])
            return self._send(200, {"ok": True})
        if u.path == "/api/holidays":
            STORE.delete_holiday(qs.get("date", [""])[0])
            return self._send(200, {"ok": True})
        self._send(404, {"error": "Unknown endpoint"})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"DQ Early Warning Config UI đang chạy tại http://{a.host}:{a.port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
