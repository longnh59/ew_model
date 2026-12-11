"""Web UI & REST API quản trị cấu hình (config.db) và vận hành engine cảnh báo sớm dq_ew.

Chạy: python web_app.py --port 8765
Mở trình duyệt: http://127.0.0.1:8765
Thuần Python stdlib (http.server + sqlite3), không cần cài thư viện ngoài.
"""
import argparse
import json
import sqlite3
import sys
import urllib.parse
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
    met_pts, open_inc, total_inc = 0, 0, 0
    if MET_DB.exists():
        c = sqlite3.connect(str(MET_DB))
        met_pts = c.execute("SELECT COUNT(*) FROM metric_point").fetchone()[0]
        total_inc = c.execute("SELECT COUNT(*) FROM incident").fetchone()[0]
        open_inc = c.execute("SELECT COUNT(*) FROM incident WHERE status != ?", (engine.CLOSED,)).fetchone()[0]
        c.close()
    logs = []
    if LOG_FILE.exists():
        lines = [ln for ln in LOG_FILE.read_text("utf-8").splitlines() if ln.strip()]
        logs = [json.loads(ln) for ln in lines[-12:]][::-1]
    latest = _latest_dashboard()
    return {
        "warehouse_rows": wh_rows,
        "metric_points": met_pts,
        "open_incidents": open_inc,
        "total_incidents": total_inc,
        "tables_count": len(STORE.list_tables()),
        "monitors_count": len(STORE.list_monitors()),
        "latest_dashboard": str(latest) if latest else None,
        "logs": logs,
    }


def _list_incidents():
    if not MET_DB.exists():
        return []
    c = sqlite3.connect(str(MET_DB))
    c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute("SELECT * FROM incident ORDER BY id DESC LIMIT 100")]
    c.close()
    return rows


HTML_UI = r"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>DQ Early Warning — Quản trị Cấu hình & Vận hành</title>
<style>
  :root { --bg:#f4f6f9; --card:#fff; --ink:#111827; --muted:#6b7280; --border:#e5e7eb; --blue:#2563eb; --red:#dc2626; --green:#16a34a; --amber:#d97706; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; background:var(--bg); color:var(--ink); }
  header { background:#0f172a; color:#fff; padding:14px 24px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; }
  header h1 { margin:0; font-size:17px; }
  header a { color:#93c5fd; text-decoration:none; font-size:13px; border:1px solid #334155; padding:6px 12px; border-radius:6px; }
  header a:hover { background:#1e293b; }
  main { max-width:1360px; margin:18px auto; padding:0 16px 40px; }
  .tabs { display:flex; gap:6px; flex-wrap:wrap; margin-bottom:16px; }
  .tab { padding:8px 14px; border:1px solid var(--border); background:#fff; border-radius:8px; cursor:pointer; font-size:13px; font-weight:500; }
  .tab.active { background:var(--blue); color:#fff; border-color:var(--blue); }
  .hidden { display:none; }
  .kpis { display:grid; grid-template-columns:repeat(auto-fit,minmax(175px,1fr)); gap:12px; margin-bottom:18px; }
  .kpi { background:var(--card); border:1px solid var(--border); border-radius:10px; padding:14px 16px; }
  .kpi .lbl { font-size:12px; color:var(--muted); }
  .kpi .val { font-size:22px; font-weight:700; margin-top:4px; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:10px; padding:16px 18px; margin-bottom:16px; }
  .card h2 { margin:0 0 12px; font-size:15px; display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap; }
  table { width:100%; border-collapse:collapse; font-size:12.5px; }
  th, td { text-align:left; padding:7px 8px; border-bottom:1px solid var(--border); vertical-align:top; }
  th { background:#f9fafb; font-weight:600; color:#374151; }
  input, select, textarea { padding:6px 8px; border:1px solid #d1d5db; border-radius:6px; font-size:12.5px; font-family:inherit; }
  .btn { padding:6px 12px; border:none; border-radius:6px; cursor:pointer; font-size:12.5px; font-weight:500; background:var(--blue); color:#fff; }
  .btn:hover { opacity:0.9; }
  .btn-sm { padding:4px 8px; font-size:11.5px; }
  .btn-red { background:var(--red); }
  .btn-green { background:var(--green); }
  .btn-gray { background:#4b5563; }
  .grid-form { display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:8px; margin-bottom:10px; }
  .badge { display:inline-block; padding:2px 7px; border-radius:999px; font-size:11px; font-weight:600; }
  .T1,.P1 { background:#fee2e2; color:#991b1b; }
  .T2,.P2 { background:#fef3c7; color:#92400e; }
  .T3,.P3 { background:#dbeafe; color:#1e40af; }
  .T4,.P4 { background:#f3f4f6; color:#374151; }
  #toast { position:fixed; bottom:18px; right:18px; background:#0f172a; color:#fff; padding:10px 16px; border-radius:8px; font-size:13px; display:none; z-index:99; }
  .mono { font-family:ui-monospace,Consolas,monospace; font-size:12px; }
</style>
</head>
<body>
<header>
  <h1>DQ Early Warning — Quản trị Cấu hình (config.db) &amp; Vận hành</h1>
  <div style="display:flex;gap:8px;align-items:center;">
    <a href="/dashboard" target="_blank">Mở Dashboard Phân tích (Hình 6 &amp; 7) ↗</a>
  </div>
</header>
<main>
  <div class="tabs">
    <button class="tab active" onclick="showTab('ops',this)">1. Tổng quan &amp; Chạy ngay</button>
    <button class="tab" onclick="showTab('tables',this)">2. Bảng &amp; Lineage</button>
    <button class="tab" onclick="showTab('monitors',this)">3. Monitors</button>
    <button class="tab" onclick="showTab('defaults',this)">4. Tham số DEC-xx</button>
    <button class="tab" onclick="showTab('sched',this)">5. Ngày lễ &amp; Lịch chạy</button>
    <button class="tab" onclick="showTab('incidents',this)">6. Sự cố &amp; Lịch sử sửa cấu hình</button>
  </div>

  <!-- TAB 1: OPS -->
  <div id="tab-ops">
    <div class="kpis" id="kpis"></div>
    <div class="card">
      <h2>Thao tác chạy thực tế ngay (đọc trực tiếp cấu hình từ config.db)</h2>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button class="btn" onclick="triggerRun('daily')">Chạy Daily Batch (ETL 6 tầng + K-01/K-02)</button>
        <button class="btn btn-gray" onclick="triggerRun('k03')">Chạy K-03 (Metadata &amp; Heartbeat)</button>
        <button class="btn btn-gray" onclick="triggerRun('k04')">Chạy K-04 (Quản trị &amp; Bộ quy tắc)</button>
        <button class="btn btn-green" onclick="triggerRun('replay')">Replay đánh giá &amp; Cập nhật Dashboard</button>
      </div>
      <pre id="runOut" class="mono" style="background:#f8fafc;border:1px solid var(--border);padding:10px;border-radius:6px;margin-top:12px;display:none;white-space:pre-wrap;"></pre>
    </div>
    <div class="card">
      <h2>Nhật ký chạy gần nhất (scheduler_log.jsonl)</h2>
      <table><thead><tr><th>Thời điểm</th><th>Chế độ</th><th>Chi tiết</th></tr></thead><tbody id="logsBody"></tbody></table>
    </div>
  </div>

  <!-- TAB 2: TABLES -->
  <div id="tab-tables" class="hidden">
    <div class="card">
      <h2>Thêm / Cập nhật Bảng &amp; Lineage (lưu vào cfg_tables trong config.db)</h2>
      <div class="grid-form">
        <input id="t_name" placeholder="Tên bảng (vd: fct_moi)"/>
        <input id="t_owner" placeholder="Owner (vd: owner_mart)"/>
        <input id="t_up" placeholder="Upstream (ngăn cách |)"/>
        <input id="t_dl" placeholder="Hạn SLA (vd: 05:00)"/>
        <select id="t_reg"><option value="0">Regulator = 0</option><option value="1">Regulator = 1 (Tier 1)</option></select>
        <select id="t_core"><option value="0">Core = 0</option><option value="1">Core = 1 (Tier 1)</option></select>
        <input id="t_ovr" placeholder="Tier override (trống=tự tính)"/>
      </div>
      <button class="btn" onclick="saveTable()">Lưu bảng vào config.db</button>
    </div>
    <div class="card">
      <h2>Danh mục bảng hiện có</h2>
      <table><thead><tr><th>Bảng</th><th>Tier</th><th>Owner</th><th>Upstream Lineage</th><th>SLA</th><th>Thao tác</th></tr></thead><tbody id="tablesBody"></tbody></table>
    </div>
  </div>

  <!-- TAB 3: MONITORS -->
  <div id="tab-monitors" class="hidden">
    <div class="card">
      <h2>Thêm / Sửa Monitor (lưu vào cfg_monitors trong config.db)</h2>
      <div class="grid-form">
        <input id="m_id" placeholder="monitor_id"/>
        <input id="m_met" placeholder="met_id (vd: MET-01)"/>
        <input id="m_tbl" placeholder="table_name"/>
        <input id="m_col" placeholder="column_name (tùy chọn)"/>
        <input id="m_metric" placeholder="metric (vd: rows_inserted)"/>
        <input id="m_seg" placeholder="segment_key (* hoặc trống)"/>
        <select id="m_method">
          <option>MAD</option><option>HOLT_WINTERS</option><option>STL</option><option>CUSUM</option>
          <option>PSI</option><option>ETA</option><option>DAYS_LEFT</option><option>RULE</option><option>STATE_DIFF</option>
        </select>
        <select id="m_season"><option>dow</option><option>how</option><option>none</option></select>
        <select id="m_sev"><option>Cao</option><option>Trung bình</option><option>Thấp</option><option>Rất cao</option></select>
        <input id="m_tiers" value="1|2" placeholder="tiers (vd: 1|2)"/>
        <input id="m_consec" placeholder="consecutive_n (tùy chọn)"/>
        <input id="m_params" value="{}" placeholder='params JSON, vd {"k_fail": 4.5}'/>
      </div>
      <button class="btn" onclick="saveMonitor()">Lưu Monitor vào config.db</button>
    </div>
    <div class="card">
      <h2>Danh mục Monitor <input id="monSearch" placeholder="Lọc theo bảng hoặc monitor..." oninput="renderMonitors()" style="width:240px;"/></h2>
      <table><thead><tr><th>Trạng thái</th><th>Monitor ID</th><th>Bảng / Cột</th><th>Metric</th><th>Method</th><th>Severity</th><th>Params</th><th>Thao tác</th></tr></thead><tbody id="monsBody"></tbody></table>
    </div>
  </div>

  <!-- TAB 4: DEFAULTS -->
  <div id="tab-defaults" class="hidden">
    <div class="card">
      <h2>Tham số chung DEC-xx (lưu vào cfg_defaults trong config.db)</h2>
      <table><thead><tr><th style="width:220px;">Khóa tham số</th><th>Giá trị JSON</th><th style="width:90px;">Lưu</th></tr></thead><tbody id="defBody"></tbody></table>
    </div>
  </div>

  <!-- TAB 5: HOLIDAYS & SCHEDULES -->
  <div id="tab-sched" class="hidden">
    <div class="card">
      <h2>Lịch nghỉ lễ / nghỉ bù (cfg_holidays — loại khỏi lịch sử học)</h2>
      <div style="display:flex;gap:8px;margin-bottom:10px;flex-wrap:wrap;">
        <input id="h_date" type="date"/>
        <input id="h_label" placeholder="Tên ngày lễ (vd: Tết Dương lịch)"/>
        <button class="btn" onclick="saveHoliday()">Thêm ngày lễ</button>
      </div>
      <table><thead><tr><th>Ngày</th><th>Mô tả</th><th>Thao tác</th></tr></thead><tbody id="holBody"></tbody></table>
    </div>
    <div class="card">
      <h2>Lịch chạy tự động (cfg_schedules — đồng bộ Windows Task Scheduler)</h2>
      <table><thead><tr><th>Tên Job</th><th>Chế độ</th><th>Loại lịch</th><th>Giờ chạy</th><th>Mô tả</th><th>Lưu</th></tr></thead><tbody id="schBody"></tbody></table>
    </div>
  </div>

  <!-- TAB 6: INCIDENTS & AUDIT -->
  <div id="tab-incidents" class="hidden">
    <div class="card">
      <h2>Xử lý sự cố trực tiếp (4 trạng thái: mới → đã tiếp nhận → đã giao → đã xử lý)</h2>
      <table><thead><tr><th>ID</th><th>Gốc/Con</th><th>Bảng</th><th>Ưu tiên</th><th>Trạng thái</th><th>Người xử lý</th><th>Monitor</th><th>Thao tác</th></tr></thead><tbody id="incBody"></tbody></table>
    </div>
    <div class="card">
      <h2>Lịch sử thay đổi cấu hình (cfg_audit_log trong config.db)</h2>
      <table><thead><tr><th>Thời điểm</th><th>Đối tượng</th><th>ID</th><th>Hành động</th><th>Giá trị sau</th></tr></thead><tbody id="auditBody"></tbody></table>
    </div>
  </div>
</main>
<div id="toast"></div>
<script>
let STATE = { tables:[], monitors:[], defaults:{}, holidays:[], schedules:[], incidents:[], audit:[] };
function toast(msg) {
  const el = document.getElementById('toast'); el.textContent = msg; el.style.display = 'block';
  clearTimeout(window._t); window._t = setTimeout(() => el.style.display = 'none', 2800);
}
async function api(url, method='GET', body=null) {
  const opt = { method, headers: {'Content-Type':'application/json'} };
  if (body) opt.body = JSON.stringify(body);
  const r = await fetch(url, opt);
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || 'Lỗi API');
  return data;
}
function showTab(name, btn) {
  ['ops','tables','monitors','defaults','sched','incidents'].forEach(t => document.getElementById('tab-'+t).classList.toggle('hidden', t!==name));
  document.querySelectorAll('.tab').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  refreshAll();
}
async function refreshAll() {
  const [ov, tbls, mons, defs, hols, schs, incs, aud] = await Promise.all([
    api('/api/overview'), api('/api/tables'), api('/api/monitors'), api('/api/defaults'),
    api('/api/holidays'), api('/api/schedules'), api('/api/incidents'), api('/api/audit')
  ]);
  STATE = { ov, tables:tbls, monitors:mons, defaults:defs, holidays:hols, schedules:schs, incidents:incs, audit:aud };
  renderOps(); renderTables(); renderMonitors(); renderDefaults(); renderSched(); renderIncAudit();
}
function renderOps() {
  const o = STATE.ov;
  const items = [
    ['Bản ghi kho thật', o.warehouse_rows.toLocaleString()],
    ['Điểm metric SQL', o.metric_points.toLocaleString()],
    ['Bảng cấu hình', o.tables_count],
    ['Monitor cấu hình', o.monitors_count],
    ['Sự cố đang mở / tổng', o.open_incidents + ' / ' + o.total_incidents],
  ];
  document.getElementById('kpis').innerHTML = items.map(([l,v]) => `<div class="kpi"><div class="lbl">${l}</div><div class="val">${v}</div></div>`).join('');
  document.getElementById('logsBody').innerHTML = o.logs.map(x => `<tr><td class="mono">${x.at}</td><td><b>${x.mode}</b></td><td class="mono">${JSON.stringify(x).slice(0,180)}</td></tr>`).join('');
}
function renderTables() {
  document.getElementById('tablesBody').innerHTML = STATE.tables.map(t => `<tr>
    <td><b>${t.table_name}</b></td>
    <td><span class="badge T${t.computed_tier}">Tier ${t.computed_tier}</span></td>
    <td>${t.owner||''}</td>
    <td class="mono">${t.upstream||'—'}</td>
    <td>${t.deadline||'—'}</td>
    <td>
      <button class="btn btn-sm btn-gray" onclick='fillTable(${JSON.stringify(t)})'>Sửa</button>
      <button class="btn btn-sm btn-green" onclick="suggestFor('${t.table_name}', ${t.computed_tier})">Gợi ý Monitor</button>
      <button class="btn btn-sm btn-red" onclick="delTable('${t.table_name}')">Xóa</button>
    </td>
  </tr>`).join('');
}
function fillTable(t) {
  document.getElementById('t_name').value = t.table_name;
  document.getElementById('t_owner').value = t.owner||'';
  document.getElementById('t_up').value = t.upstream||'';
  document.getElementById('t_dl').value = t.deadline||'';
  document.getElementById('t_reg').value = t.regulator;
  document.getElementById('t_core').value = t.core;
  document.getElementById('t_ovr').value = t.tier_override||'';
}
async function saveTable() {
  try {
    await api('/api/tables', 'POST', {
      table_name: document.getElementById('t_name').value,
      owner: document.getElementById('t_owner').value,
      upstream: document.getElementById('t_up').value,
      deadline: document.getElementById('t_dl').value,
      regulator: +document.getElementById('t_reg').value,
      core: +document.getElementById('t_core').value,
      tier_override: document.getElementById('t_ovr').value,
    });
    toast('Đã lưu bảng vào config.db & đồng bộ config/'); refreshAll();
  } catch(e) { toast('Lỗi: '+e.message); }
}
async function delTable(name) {
  if (!confirm('Xóa bảng ' + name + '?')) return;
  await api('/api/tables?name='+encodeURIComponent(name), 'DELETE');
  toast('Đã xóa bảng ' + name); refreshAll();
}
async function suggestFor(name, tier) {
  const res = await api('/api/tables/suggest', 'POST', { table_name: name, tier });
  toast(`Đã sinh gợi ý ${res.added} monitor mới cho ${name} (Tier ${tier})`);
  refreshAll();
}
function renderMonitors() {
  const q = (document.getElementById('monSearch').value||'').toLowerCase();
  const rows = STATE.monitors.filter(m => !q || m.monitor_id.toLowerCase().includes(q) || m.table_name.toLowerCase().includes(q));
  document.getElementById('monsBody').innerHTML = rows.map(m => `<tr>
    <td><input type="checkbox" ${m.enabled?'checked':''} onchange="toggleMon('${m.monitor_id}', this.checked)"/></td>
    <td class="mono"><b>${m.monitor_id}</b></td>
    <td>${m.table_name}${m.column_name?'.'+m.column_name:''}</td>
    <td class="mono">${m.metric}${m.segment_key?' ['+m.segment_key+']':''}</td>
    <td>${m.method} (${m.seasonality})</td>
    <td>${m.severity}</td>
    <td class="mono">${m.params_json}</td>
    <td>
      <button class="btn btn-sm btn-gray" onclick='fillMon(${JSON.stringify(m)})'>Sửa</button>
      <button class="btn btn-sm btn-red" onclick="delMon('${m.monitor_id}')">Xóa</button>
    </td>
  </tr>`).join('');
}
function fillMon(m) {
  ['id','met','tbl','col','metric','seg','method','season','sev','tiers','consec','params'].forEach((k,i) => {
    const map = ['monitor_id','met_id','table_name','column_name','metric','segment_key','method','seasonality','severity','tiers','consecutive_n','params_json'];
    document.getElementById('m_'+k).value = m[map[i]] ?? '';
  });
}
async function saveMonitor() {
  try {
    await api('/api/monitors', 'POST', {
      monitor_id: document.getElementById('m_id').value,
      met_id: document.getElementById('m_met').value,
      table_name: document.getElementById('m_tbl').value,
      column_name: document.getElementById('m_col').value,
      metric: document.getElementById('m_metric').value,
      segment_key: document.getElementById('m_seg').value,
      method: document.getElementById('m_method').value,
      seasonality: document.getElementById('m_season').value,
      severity: document.getElementById('m_sev').value,
      tiers: document.getElementById('m_tiers').value,
      consecutive_n: document.getElementById('m_consec').value,
      params_json: document.getElementById('m_params').value,
      enabled: 1,
    });
    toast('Đã lưu Monitor vào config.db'); refreshAll();
  } catch(e) { toast('Lỗi JSON/dữ liệu: '+e.message); }
}
async function toggleMon(mid, en) {
  const m = STATE.monitors.find(x => x.monitor_id === mid);
  await api('/api/monitors', 'POST', { ...m, enabled: en ? 1 : 0 });
  toast((en?'Đã bật ':'Đã tắt ') + mid); refreshAll();
}
async function delMon(mid) {
  if (!confirm('Xóa monitor ' + mid + '?')) return;
  await api('/api/monitors?id='+encodeURIComponent(mid), 'DELETE');
  toast('Đã xóa ' + mid); refreshAll();
}
function renderDefaults() {
  const keys = Object.keys(STATE.defaults).filter(k => !k.startsWith('_'));
  document.getElementById('defBody').innerHTML = keys.map(k => `<tr>
    <td class="mono"><b>${k}</b></td>
    <td><input id="def_${k}" class="mono" style="width:100%;" value='${JSON.stringify(STATE.defaults[k]).replace(/'/g,"&#39;")}'/></td>
    <td><button class="btn btn-sm" onclick="saveDef('${k}')">Lưu</button></td>
  </tr>`).join('');
}
async function saveDef(k) {
  try {
    const val = JSON.parse(document.getElementById('def_'+k).value);
    await api('/api/defaults', 'POST', { key: k, value: val });
    toast('Đã cập nhật ' + k + ' vào config.db'); refreshAll();
  } catch(e) { toast('JSON không hợp lệ: '+e.message); }
}
function renderSched() {
  document.getElementById('holBody').innerHTML = STATE.holidays.map(h => `<tr>
    <td class="mono">${h.date}</td><td>${h.label}</td>
    <td><button class="btn btn-sm btn-red" onclick="delHol('${h.date}')">Xóa</button></td>
  </tr>`).join('');
  document.getElementById('schBody').innerHTML = STATE.schedules.map(s => `<tr>
    <td class="mono"><b>${s.job_name}</b></td><td>${s.mode}</td><td>${s.schedule_type}</td>
    <td><input id="sch_${s.job_name}" value="${s.run_time}" style="width:80px;"/></td>
    <td>${s.description}</td>
    <td><button class="btn btn-sm" onclick='saveSch(${JSON.stringify(s)})'>Lưu</button></td>
  </tr>`).join('');
}
async function saveHoliday() {
  const d = document.getElementById('h_date').value, l = document.getElementById('h_label').value;
  if (!d || !l) return toast('Nhập đủ ngày và mô tả');
  await api('/api/holidays', 'POST', { date: d, label: l });
  toast('Đã thêm ngày lễ ' + d); refreshAll();
}
async function delHol(d) { await api('/api/holidays?date='+encodeURIComponent(d), 'DELETE'); toast('Đã xóa ngày lễ'); refreshAll(); }
async function saveSch(s) {
  s.run_time = document.getElementById('sch_'+s.job_name).value;
  await api('/api/schedules', 'POST', s);
  toast('Đã lưu lịch ' + s.job_name + ' vào config.db'); refreshAll();
}
function renderIncAudit() {
  document.getElementById('incBody').innerHTML = STATE.incidents.map(i => `<tr>
    <td>#${i.id}</td><td>${i.parent_id ? 'Con #'+i.parent_id : '<b>Gốc</b>'}</td>
    <td>${i.table_name}</td><td><span class="badge ${i.priority}">${i.priority}</span></td>
    <td>${i.status}${i.close_reason?' · '+i.close_reason:''}</td>
    <td>${i.assignee||'—'}</td><td class="mono">${JSON.parse(i.monitor_ids||'[]').join(', ')}</td>
    <td>${i.status!=='đã xử lý' ? `
      <button class="btn btn-sm btn-gray" onclick="incAct(${i.id},'ack')">Tiếp nhận</button>
      <button class="btn btn-sm" onclick="incAct(${i.id},'assign')">Giao</button>
      <button class="btn btn-sm btn-green" onclick="incAct(${i.id},'close','đã sửa')">Đã sửa</button>
      <button class="btn btn-sm btn-red" onclick="incAct(${i.id},'close','báo động giả')">Báo giả</button>` : '—'}
    </td>
  </tr>`).join('');
  document.getElementById('auditBody').innerHTML = STATE.audit.map(a => `<tr>
    <td class="mono">${a.at}</td><td>${a.entity}</td><td class="mono">${a.entity_id}</td>
    <td><b>${a.action}</b></td><td class="mono">${(a.after_json||'').slice(0,120)}</td>
  </tr>`).join('');
}
async function incAct(id, action, reason='') {
  let assignee = '';
  if (action === 'assign') { assignee = prompt('Giao cho ai?', 'de_long'); if (!assignee) return; }
  await api('/api/incidents/action', 'POST', { id, action, reason, assignee });
  toast(`Đã thực hiện ${action} cho sự cố #${id}`); refreshAll();
}
async function triggerRun(mode) {
  toast('Đang chạy ' + mode + '...');
  const res = await api('/api/run', 'POST', { mode });
  const pre = document.getElementById('runOut'); pre.style.display = 'block';
  pre.textContent = JSON.stringify(res, null, 2);
  toast('Hoàn tất chạy ' + mode); refreshAll();
}
refreshAll();
</script>
</body>
</html>
"""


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
        if u.path == "/":
            return self._send(200, HTML_UI, "text/html; charset=utf-8")
        if u.path == "/dashboard":
            p = _latest_dashboard()
            if p and p.exists():
                return self._send(200, p.read_text("utf-8"), "text/html; charset=utf-8")
            return self._send(404, "Chưa có dashboard.html — hãy chạy Daily hoặc Replay trước.", "text/plain; charset=utf-8")
        routes = {
            "/api/overview": _get_overview,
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
                    eng.ack(iid, actor="web_ui")
                elif act == "assign":
                    eng.assign(iid, data.get("assignee", "de_long"), actor="web_ui")
                elif act == "close":
                    eng.close(iid, data.get("reason", "đã sửa"), actor="web_ui")
                eng.con.commit()
                return self._send(200, {"ok": True})
            if u.path == "/api/run":
                mode = data.get("mode")
                if mode == "daily":
                    return self._send(200, scheduler.run_daily())
                if mode == "k03":
                    return self._send(200, scheduler.run_k03())
                if mode == "k04":
                    return self._send(200, scheduler.run_k04())
                if mode == "replay":
                    eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
                    eng.replay(auto_label=False)
                    out = eng.write_run(RUNS_DIR, "web-replay")
                    return self._send(200, {"ok": True, "run_dir": str(out), "summary": {k: v for k, v in eng.summary().items() if k not in ("per_monitor", "per_episode")}})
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
