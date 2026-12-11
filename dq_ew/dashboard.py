"""Sinh giao diện theo dõi HTML độc lập (Hình 6 & Hình 7 tài liệu) cho mỗi lần chạy replay/report.

Không phụ thuộc thư viện ngoài hay CDN: thuần HTML/CSS/SVG/JS, mở trực tiếp bằng trình duyệt.
Gồm 2 màn hình chính theo mục 7 tài liệu:
- Màn hình 1 (Hình 6): Chuỗi chỉ số theo thời gian của một monitor kèm dải dự báo [lo, hi] và điểm ngoài dải.
- Màn hình 2 (Hình 7): Biểu đồ cảnh báo & sự cố theo ngày, bảng sự cố có lọc, và sơ đồ gom sự cố theo lineage.
"""
import json
from collections import defaultdict


def build_dashboard_data(eng, summary):
    """Trích xuất dữ liệu gọn từ SQLite kho chỉ số để nhúng vào dashboard.html."""
    con = eng.con
    # Chuỗi thời gian theo (monitor_id, segment_key) cho các monitor có dữ liệu số
    series = defaultdict(list)
    for r in con.execute(
        "SELECT monitor_id, table_name, column_name, metric, segment_key, observed_for, status, mode, value, lo, hi, score, detail "
        "FROM result ORDER BY observed_for, collected_at"
    ):
        key = f"{r['monitor_id']}" + (f" [{r['segment_key']}]" if r["segment_key"] else "")
        series[key].append({
            "d": r["observed_for"],
            "v": None if r["value"] is None else round(float(r["value"]), 6),
            "lo": None if r["lo"] is None else round(float(r["lo"]), 6),
            "hi": None if r["hi"] is None else round(float(r["hi"]), 6),
            "st": r["status"],
            "m": r["mode"],
            "z": None if r["score"] is None else round(float(r["score"]), 3),
            "dt": r["detail"] or "",
        })
    # Giữ tối đa 120 điểm gần nhất mỗi chuỗi để HTML nhẹ và mở mượt
    trimmed = {k: v[-120:] for k, v in series.items() if any(p["v"] is not None for p in v)}

    # Cảnh báo và sự cố theo ngày (Hình 7)
    alerts_by_day = defaultdict(int)
    for r in con.execute("SELECT substr(observed_for,1,10) d, COUNT(*) c FROM result WHERE status IN ('WARN','FAIL') AND mode='ACTIVE' GROUP BY d ORDER BY d"):
        alerts_by_day[r["d"]] = r["c"]
    inc_by_day = defaultdict(int)
    incidents = []
    for r in con.execute(
        "SELECT i.*, (SELECT COUNT(*) FROM result res WHERE res.incident_id=i.id AND res.status IN ('WARN','FAIL')) AS alert_cnt "
        "FROM incident i ORDER BY i.id DESC"
    ):
        d = (r["opened_at"] or "")[:10]
        if d:
            inc_by_day[d] += 1
        incidents.append(dict(r))

    days = sorted(set(alerts_by_day) | set(inc_by_day))
    daily_counts = [{"d": d, "alerts": alerts_by_day[d], "incidents": inc_by_day[d]} for d in days]

    tables = [
        {"name": t, "tier": info["tier"], "owner": info.get("owner", ""), "upstream": info.get("upstream", "")}
        for t, info in eng.tables.items()
    ]
    return {
        "summary": {k: v for k, v in summary.items() if k not in ("per_monitor", "per_episode")},
        "per_monitor": summary.get("per_monitor", []),
        "per_episode": summary.get("per_episode", []),
        "series": trimmed,
        "daily_counts": daily_counts,
        "incidents": incidents,
        "tables": tables,
    }


def render_dashboard_html(data, title="DQ Early Warning Dashboard"):
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{title}</title>
<style>
  :root {{ --bg:#f7f8fa; --card:#fff; --ink:#1f2937; --muted:#6b7280; --border:#e5e7eb; --blue:#2563eb; --red:#dc2626; --amber:#d97706; --green:#16a34a; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; background:var(--bg); color:var(--ink); }}
  header {{ background:#0f172a; color:#fff; padding:16px 24px; display:flex; justify-content:space-between; align-items:center; }}
  header h1 {{ margin:0; font-size:18px; font-weight:600; }}
  header span {{ font-size:13px; color:#94a3b8; }}
  main {{ max-width:1280px; margin:20px auto; padding:0 16px 40px; }}
  .kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; margin-bottom:20px; }}
  .kpi {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:14px 16px; }}
  .kpi .lbl {{ font-size:12px; color:var(--muted); }}
  .kpi .val {{ font-size:22px; font-weight:700; margin-top:4px; }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:18px 20px; margin-bottom:20px; }}
  .card h2 {{ margin:0 0 12px; font-size:16px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; }}
  select, input {{ padding:6px 10px; border:1px solid var(--border); border-radius:6px; font-size:13px; background:#fff; }}
  svg {{ width:100%; height:auto; display:block; }}
  table {{ width:100%; border-collapse:collapse; font-size:13px; }}
  th, td {{ text-align:left; padding:8px 10px; border-bottom:1px solid var(--border); }}
  th {{ background:#f9fafb; font-weight:600; color:#374151; }}
  .badge {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:600; }}
  .P1 {{ background:#fee2e2; color:#991b1b; }}
  .P2 {{ background:#fef3c7; color:#92400e; }}
  .P3 {{ background:#dbeafe; color:#1e40af; }}
  .P4 {{ background:#f3f4f6; color:#374151; }}
  .st-ok {{ color:var(--green); font-weight:600; }}
  .st-fail {{ color:var(--red); font-weight:600; }}
  .st-warn {{ color:var(--amber); font-weight:600; }}
  .tabs {{ display:flex; gap:8px; margin-bottom:16px; }}
  .tab {{ padding:8px 14px; border-radius:8px; border:1px solid var(--border); background:#fff; cursor:pointer; font-size:13px; font-weight:500; }}
  .tab.active {{ background:var(--blue); color:#fff; border-color:var(--blue); }}
  .hidden {{ display:none; }}
  .meta {{ font-size:12px; color:var(--muted); margin-top:8px; }}
</style>
</head>
<body>
<header>
  <h1>{title}</h1>
  <span>Engine cảnh báo sớm chất lượng dữ liệu (PoC)</span>
</header>
<main>
  <div class="kpis" id="kpis"></div>
  <div class="tabs">
    <button class="tab active" onclick="showTab('monitor', this)">1. Theo dõi monitor (Hình 6)</button>
    <button class="tab" onclick="showTab('incidents', this)">2. Cảnh báo & Sự cố theo bảng (Hình 7)</button>
    <button class="tab" onclick="showTab('episodes', this)">3. Đối chiếu Episode & Monitor</button>
  </div>

  <div id="tab-monitor" class="card">
    <h2>
      <span>Chuỗi chỉ số &amp; Dải dự báo</span>
      <select id="seriesSelect" onchange="renderSeries()"></select>
    </h2>
    <div id="seriesChart"></div>
    <div id="seriesMeta" class="meta"></div>
  </div>

  <div id="tab-incidents" class="hidden">
    <div class="card">
      <h2>Cảnh báo gộp thành sự cố theo ngày</h2>
      <div id="dailyChart"></div>
    </div>
    <div class="card">
      <h2>
        <span>Danh sách sự cố</span>
        <select id="tableFilter" onchange="renderIncidents()"><option value="">Tất cả bảng</option></select>
      </h2>
      <table>
        <thead><tr><th>ID</th><th>Gốc/Con</th><th>Bảng</th><th>Mở lúc</th><th>Monitor</th><th>Cảnh báo gộp</th><th>Ưu tiên</th><th>Trạng thái / Nhãn</th></tr></thead>
        <tbody id="incBody"></tbody>
      </table>
    </div>
  </div>

  <div id="tab-episodes" class="hidden">
    <div class="card">
      <h2>Kết quả phát hiện Episode lỗi bơm vào</h2>
      <table>
        <thead><tr><th>#</th><th>Mô tả</th><th>Bắt đầu</th><th>Phát hiện lúc</th><th>TTD (giờ)</th><th>Monitor phát hiện</th></tr></thead>
        <tbody id="epBody"></tbody>
      </table>
    </div>
  </div>
</main>
<script>
const DATA = {payload};
function showTab(name, btn) {{
  ['monitor','incidents','episodes'].forEach(t => document.getElementById('tab-'+t).classList.toggle('hidden', t!==name));
  document.querySelectorAll('.tab').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
}}
function renderKpis() {{
  const s = DATA.summary;
  const items = [
    ['Episode phát hiện', (s.episodes_detected ?? 0) + ' / ' + (s.episodes ?? 0)],
    ['FP FAIL rate', ((s.fp_fail_rate ?? 0)*100).toFixed(2) + '%'],
    ['Precision', s.precision != null ? (s.precision*100).toFixed(1) + '%' : '—'],
    ['Sự cố gốc / con', (s.root_incidents ?? 0) + ' / ' + (s.child_incidents ?? 0)],
    ['Báo động giả (sự cố)', s.false_alarm_incidents ?? 0],
    ['Median TTD', s.median_ttd_hours != null ? s.median_ttd_hours + ' giờ' : '—'],
  ];
  document.getElementById('kpis').innerHTML = items.map(([l,v]) =>
    `<div class="kpi"><div class="lbl">${{l}}</div><div class="val">${{v}}</div></div>`).join('');
}}
function initSelectors() {{
  const sel = document.getElementById('seriesSelect');
  const keys = Object.keys(DATA.series).sort();
  sel.innerHTML = keys.map(k => `<option value="${{k}}">${{k}}</option>`).join('');
  const pref = keys.find(k => k.includes('so_dinh_danh.null')) || keys[0];
  if (pref) sel.value = pref;
  const tf = document.getElementById('tableFilter');
  const tbls = [...new Set(DATA.incidents.map(i => i.table_name))].sort();
  tbls.forEach(t => tf.innerHTML += `<option value="${{t}}">${{t}}</option>`);
}}
function renderSeries() {{
  const key = document.getElementById('seriesSelect').value;
  const pts = DATA.series[key] || [];
  if (!pts.length) {{ document.getElementById('seriesChart').innerHTML = '<p>Không có dữ liệu.</p>'; return; }}
  const W = 960, H = 280, padL = 62, padR = 20, padT = 18, padB = 34;
  const vals = [];
  pts.forEach(p => {{ if (p.v!=null) vals.push(p.v); if (p.lo!=null) vals.push(p.lo); if (p.hi!=null) vals.push(p.hi); }});
  let mn = Math.min(...vals), mx = Math.max(...vals);
  if (mn === mx) {{ mn -= 1; mx += 1; }}
  const span = mx - mn; mn -= span*0.08; mx += span*0.08;
  const x = i => padL + (pts.length===1 ? 0.5 : i/(pts.length-1)) * (W - padL - padR);
  const y = v => padT + (1 - (v - mn)/(mx - mn)) * (H - padT - padB);

  let bandPts = [];
  const validBand = pts.map((p,i) => [i,p]).filter(([,p]) => p.lo!=null && p.hi!=null);
  let bandPath = '';
  if (validBand.length >= 2) {{
    const top = validBand.map(([i,p]) => `${{x(i).toFixed(1)}},${{y(p.hi).toFixed(1)}}`).join(' ');
    const bot = validBand.slice().reverse().map(([i,p]) => `${{x(i).toFixed(1)}},${{y(p.lo).toFixed(1)}}`).join(' ');
    bandPath = `<polygon points="${{top}} ${{bot}}" fill="#dbeafe" opacity="0.75"/>`;
  }}
  const linePts = pts.map((p,i) => p.v!=null ? `${{x(i).toFixed(1)}},${{y(p.v).toFixed(1)}}` : '').filter(Boolean).join(' ');
  const dots = pts.map((p,i) => {{
    if (p.v==null) return '';
    const fill = p.st==='FAIL' ? '#dc2626' : p.st==='WARN' ? '#d97706' : '#334155';
    const r = (p.st==='FAIL'||p.st==='WARN') ? 4.5 : 2.3;
    return `<circle cx="${{x(i).toFixed(1)}}" cy="${{y(p.v).toFixed(1)}}" r="${{r}}" fill="${{fill}}"><title>${{p.d}} | val=${{p.v}} | ${{p.st}} | ${{p.dt}}</title></circle>`;
  }}).join('');
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map(f => {{
    const v = mn + f*(mx - mn), yy = y(v);
    return `<line x1="${{padL}}" y1="${{yy}}" x2="${{W-padR}}" y2="${{yy}}" stroke="#e5e7eb" stroke-dasharray="3,3"/>` +
           `<text x="${{padL-6}}" y="${{yy+4}}" text-anchor="end" font-size="11" fill="#6b7280">${{Number(v.toPrecision(4))}}</text>`;
  }}).join('');
  const step = Math.max(1, Math.floor(pts.length/8));
  const xTicks = pts.map((p,i) => (i%step===0 || i===pts.length-1) ?
    `<text x="${{x(i).toFixed(1)}}" y="${{H-10}}" text-anchor="middle" font-size="11" fill="#6b7280">${{p.d.slice(5,10)}}</text>` : '').join('');

  document.getElementById('seriesChart').innerHTML =
    `<svg viewBox="0 0 ${{W}} ${{H}}">${{yTicks}}${{bandPath}}<polyline fill="none" stroke="#1e293b" stroke-width="1.6" points="${{linePts}}"/>${{dots}}${{xTicks}}</svg>`;
  const fails = pts.filter(p => p.st==='FAIL').length, warns = pts.filter(p => p.st==='WARN').length;
  document.getElementById('seriesMeta').textContent = `${{pts.length}} điểm hiển thị · FAIL: ${{fails}} · WARN: ${{warns}} (di chuột vào điểm để xem chi tiết).`;
}}
function renderDaily() {{
  const d = DATA.daily_counts.slice(-45);
  if (!d.length) {{ document.getElementById('dailyChart').innerHTML = '<p>Chưa có cảnh báo.</p>'; return; }}
  const W = 960, H = 200, padL = 40, padR = 16, padT = 16, padB = 30;
  const mx = Math.max(1, ...d.map(x => Math.max(x.alerts, x.incidents)));
  const bw = Math.max(4, (W - padL - padR) / d.length - 3);
  const bars = d.map((x,i) => {{
    const xx = padL + i * ((W - padL - padR)/d.length);
    const ha = (x.alerts/mx)*(H - padT - padB), hi = (x.incidents/mx)*(H - padT - padB);
    return `<rect x="${{xx}}" y="${{H-padB-ha}}" width="${{bw*0.6}}" height="${{ha}}" fill="#cbd5e1"><title>${{x.d}}: ${{x.alerts}} cảnh báo</title></rect>` +
           `<rect x="${{xx+bw*0.6}}" y="${{H-padB-hi}}" width="${{bw*0.4}}" height="${{hi}}" fill="#2563eb"><title>${{x.d}}: ${{x.incidents}} sự cố mới</title></rect>` +
           (i%Math.max(1,Math.floor(d.length/8))===0 ? `<text x="${{xx+bw/2}}" y="${{H-10}}" text-anchor="middle" font-size="10" fill="#6b7280">${{x.d.slice(5)}}</text>` : '');
  }}).join('');
  document.getElementById('dailyChart').innerHTML =
    `<svg viewBox="0 0 ${{W}} ${{H}}">${{bars}}</svg><div class="meta">Xám: số cảnh báo · Xanh dương: số sự cố mới mở</div>`;
}}
function renderIncidents() {{
  const tf = document.getElementById('tableFilter').value;
  const rows = DATA.incidents.filter(i => !tf || i.table_name === tf);
  document.getElementById('incBody').innerHTML = rows.map(i => `<tr>
    <td>#${{i.id}}</td>
    <td>${{i.parent_id ? 'Con của #' + i.parent_id : '<b>Gốc</b>'}}</td>
    <td>${{i.table_name}}</td>
    <td>${{(i.opened_at||'').slice(0,16).replace('T',' ')}}</td>
    <td>${{JSON.parse(i.monitor_ids||'[]').join(', ')}}</td>
    <td>${{i.alert_cnt}}</td>
    <td><span class="badge ${{i.priority}}">${{i.priority}}</span></td>
    <td>${{i.status}}${{i.close_reason ? ' · ' + i.close_reason : ''}}</td>
  </tr>`).join('');
}}
function renderEpisodes() {{
  document.getElementById('epBody').innerHTML = DATA.per_episode.map(e => `<tr>
    <td>${{e.episode}}</td><td>${{e.label}}</td><td>${{(e.start||'').slice(0,16)}}</td>
    <td class="${{e.detected_at?'st-ok':'st-fail'}}">${{e.detected_at ? e.detected_at.slice(0,16) : 'KHÔNG PHÁT HIỆN'}}</td>
    <td>${{e.ttd_hours ?? '—'}}</td><td>${{e.by || ''}}</td>
  </tr>`).join('');
}}
renderKpis(); initSelectors(); renderSeries(); renderDaily(); renderIncidents(); renderEpisodes();
</script>
</body>
</html>"""
