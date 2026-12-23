/* SIM-10, BUG-01 & A.4: Toàn bộ logic giao diện dùng event delegation (không onclick inline, không style inline). */
'use strict';

const ICON = {
  FAIL:'<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm2.7 10.4L8 8.7l-2.7 2.7-.7-.7L7.3 8 4.6 5.3l.7-.7L8 7.3l2.7-2.7.7.7L8.7 8l2.7 2.7z"/></svg>',
  WARN:'<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 1 .5 15h15zM7.4 5.5h1.2v5H7.4zM8 13.2a.8.8 0 1 1 0-1.6.8.8 0 0 1 0 1.6z"/></svg>',
  PASS:'<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zM7 11 4 8l.7-.7L7 9.6l4.3-4.3.7.7z"/></svg>',
  SKIP:'<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2a6 6 0 1 1 0 12A6 6 0 0 1 8 2m0-1a7 7 0 1 0 0 14A7 7 0 0 0 8 1z"/></svg>',
  SHADOW:'<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2a6 6 0 1 1 0 12A6 6 0 0 1 8 2m0-1a7 7 0 1 0 0 14A7 7 0 0 0 8 1z"/></svg>',
  ACTIVE:'<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zM7 11 4 8l.7-.7L7 9.6l4.3-4.3.7.7z"/></svg>'
};

// A.4: Bảng từ vựng trạng thái thống nhất tiếng Việt nghiệp vụ (R-11, R-12)
const LBL = {
  FAIL:'Lỗi', WARN:'Cảnh báo', PASS:'Đạt', SKIP:'Bỏ qua',
  SHADOW:'Đang học', ACTIVE:'Đang cảnh báo', NONE:'Chưa có dữ liệu'
};
const CLOSED_STATUS = 'đã xử lý';
const CLOSE_REASONS = ['đã sửa', 'báo động giả', 'thay đổi có chủ đích', 'không xử lý'];
const INC_STATUS_LBL = {
  'mới':'Mới', 'đã tiếp nhận':'Đã tiếp nhận', 'đã giao':'Đã giao', [CLOSED_STATUS]:'Đã xử lý'
};
const PLAN_STATUS_LBL = {
  DRAFT:'Bản nháp', APPROVED:'Đã duyệt', REJECTED:'Đã từ chối', EXECUTED:'Đã thực thi'
};
function planStatusText(st) { return PLAN_STATUS_LBL[st] || st || '–'; }
const GRID_SYM = { PASS:'✓', WARN:'!', FAIL:'✕', SKIP:'–', NONE:'·' };
const DB_SHORT = { sqlite:'SQLite', duckdb:'DuckDB', postgresql:'PostgreSQL', mysql_singlestore:'SingleStore', sqlserver:'SQL Server', oracle:'Oracle', clickhouse:'ClickHouse' };
const DIALECT_PORTS = { sqlite:0, duckdb:0, postgresql:5432, mysql_singlestore:3306, sqlserver:1433, oracle:1521, clickhouse:8123 };

const nfInt = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 0 });
const nfDec = new Intl.NumberFormat('vi-VN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const RATE_METRICS = new Set(['null_rate', 'rule_fail_rate', 'orphan_rate', 'load_progress', 'metadata_completeness']);
const COUNT_METRICS = new Set(['rows_inserted', 'row_count', 'rows_changed', 'segment_row_count', 'distinct_approx', 'duplicate_count', 'failure_count', 'pii_untagged_count', 'access_volume', 'retention_violation_count', 'missing_periods', 'storage_bytes']);

// BUG-01 / R-08: Escape đầy đủ cả 5 ký tự & < > " '
function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
  }[c]));
}

function fmtMetricVal(val, metric='') {
  if (val == null || Number.isNaN(Number(val))) return '–';
  const n = Number(val);
  if (RATE_METRICS.has(metric)) return nfDec.format(n * 100) + '%';
  if (COUNT_METRICS.has(metric)) return nfInt.format(Math.round(n));
  return nfDec.format(n);
}
function fmtDate(s) {
  if (!s) return '–';
  const d = String(s).slice(0, 10);
  if (/^\d{4}-\d{2}-\d{2}$/.test(d)) return d.split('-').reverse().join('/');
  return esc(s);
}
function fmtDateTime(s) {
  if (!s) return '–';
  const str = String(s);
  if (str.length >= 16 && str[10] === 'T') return `${fmtDate(str)} ${esc(str.slice(11, 16))}`;
  return fmtDate(str);
}
function fmtAge(iso) {
  if (!iso) return '–';
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return '–';
  const mins = Math.max(0, Math.round((Date.now() - t) / 60000));
  if (mins < 60) return `${mins} phút`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 48) return `${hrs} giờ`;
  return `${Math.floor(hrs / 24)} ngày`;
}
function incStatusText(st) { return INC_STATUS_LBL[st] || st || '–'; }
function stHtml(status, count=null) {
  if (status === 'NONE') return '<span class="st NONE" aria-label="Chưa có dữ liệu">–</span>';
  const lbl = LBL[status] || status;
  return `<span class="st ${esc(status)}">${ICON[status] || ''}${esc(lbl)}${count != null ? ' · ' + nfInt.format(count) : ''}</span>`;
}
function domDotClass(did) {
  const known = new Set(['an_sinh','y_te','dan_cu','thue','ngan_hang','giao_duc']);
  return known.has(did) ? `dom-${did}` : '';
}
function domBorderClass(did) {
  const known = new Set(['an_sinh','y_te','dan_cu','thue','ngan_hang','giao_duc']);
  return known.has(did) ? `dom-border-${did}` : '';
}

let S = {
  ov:{}, summary:{}, mx:{}, lineage:{nodes:[],edges:[]}, ml:{}, tables:[], monitors:[],
  monSchema:{}, monStates:{}, defaults:{}, decMeta:{}, defDiff:[], policy:{}, policyMeta:{},
  holidays:[], maint:[], schedules:[], channels:[], sources:{}, incidents:[], audit:[],
  aiHist:{}, llmCfg:{}, runs:[], domains:[], connections:[], dialects:[], assets:[],
  assetsByTable:{}, grid:null, gridAllRows:[], gridCell:null
};
let DD = { table:'src_hoso_trogiup', category:'' };
let OV_DOMAIN = '';
let AF_SEL = { table:'', day:'' };
let AF_TAB = 'detail';
let EXP_GROUP = 'domain';
let EXP_FACET = 'all';
let EXP_FILTER_KEY = '';
let EXP_TABLE = '';
let EXP_QUERY = '';
let EXP_EXPANDED = new Set(['an_sinh']);
let EXP_TREE_HIDDEN = innerWidth < 1620;
document.getElementById('expShell').classList.toggle('tree-hidden', EXP_TREE_HIDDEN);
document.getElementById('expTreeToggleBtn').textContent = EXP_TREE_HIDDEN ? 'Hiện danh mục' : 'Ẩn danh mục';
let LIN_DOMAIN = '';
let LIN_SELECTED = '';
let LINEAGE_MODE = 'fit';
let LINEAGE_ZOOM = 1.0;
const EXPANDED_INC = new Set();
const EXPANDED_MON_GROUPS = new Set();
let MON_GROUPS_INITIALIZED = false;
let SHOW_RAW_MD = false;
let ACTIVE_INC_DRAWER = { id:null, tab:'overview', planId:null };

const chartRequests = new WeakMap();
const chartData = new WeakMap();
let QS_ACTIONS = [];

/* Chủ đề sáng / tối */
function applyTheme(t) {
  document.documentElement.setAttribute('data-theme', t);
  const btn = document.getElementById('themeBtn');
  if (btn) btn.textContent = t === 'dark' ? 'Chủ đề sáng' : 'Chủ đề tối';
  localStorage.setItem('dq_theme', t);
}
function toggleTheme() {
  applyTheme(document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark');
}
const _urlParams = new URLSearchParams(location.search);
const _initTheme = _urlParams.get('theme');
const preferredTheme = localStorage.getItem('dq_theme') ||
  (window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
applyTheme(['dark','light'].includes(_initTheme) ? _initTheme : preferredTheme);

/* Toast & thông báo lỗi thân thiện */
function humanizeError(msg) {
  let s = String(msg || 'Lỗi không xác định');
  const map = {
    conn_id:'Mã kết nối', db_type:'Loại CSDL', auth_env_var:'Biến môi trường bí mật',
    table_name:'Tên bảng', database_name:'Tên Database', local_sqlite_path:'Đường dẫn tệp cục bộ',
    assignee:'Người xử lý'
  };
  for (const [k, v] of Object.entries(map)) s = s.replace(new RegExp('\\b' + k + '\\b', 'g'), v);
  return s;
}
function hideToast() {
  clearTimeout(window._tt);
  const el = document.getElementById('toast');
  if (el) el.style.display = 'none';
}
function toast(msg, kind='info') {
  const el = document.getElementById('toast');
  const text = kind === 'err' ? humanizeError(msg) : String(msg || '');
  el.innerHTML = `<div class="toast-row"><span>${esc(text)}</span><button type="button" class="toast-close" data-action="hide-toast" aria-label="Đóng thông báo">×</button></div>`;
  el.className = kind === 'err' ? 'err' : kind === 'ok' ? 'ok' : '';
  el.style.display = 'block';
  clearTimeout(window._tt);
  window._tt = setTimeout(hideToast, kind === 'err' ? 9000 : 4500);
}

async function api(url, method='GET', body=null) {
  const opt = { method, headers: {'Content-Type':'application/json'} };
  if (body !== null) opt.body = JSON.stringify(body);
  const r = await fetch(url, opt);
  const data = await r.json();
  if (r.status === 403) throw new Error('Không đủ quyền thực hiện thao tác này.');
  if (r.status === 409) throw new Error('Xung đột. Hãy làm mới dữ liệu và kiểm tra lại trước khi thao tác.');
  if (!r.ok) throw new Error(data.error || `Lỗi HTTP ${r.status}`);
  return data;
}

/* Điều hướng 5 nhóm nghiệp vụ + Phòng thử Lab (A.7, A.4: 1 kiểu tab thống nhất) */
// D02. Tìm nhanh và điều hướng dùng chung một danh mục.
const WORK = {
  today: ['Giám sát', {overview:'Ca trực',grid:'Lưới theo ngày',matrix:'Phân đoạn'}],
  incidents: ['Sự cố', {incidents:'Hồ sơ sự cố'}],
  assets: ['Tài sản', {tables:'Danh mục & Tier',monitors:'Kiểm tra',lineage:'Phụ thuộc'}],
  audit: ['Báo cáo', {reports:'Lần chạy',handover:'Bàn giao ca',audit:'Lịch sử thay đổi',history:'Lịch sử AI'}],
  settings: ['Thiết lập', {sources:'Nguồn dữ liệu',schedule:'Lịch & bảo trì',defaults:'Ngưỡng',policy:'Chính sách',channels:'Kênh gửi',aiops:'Mô hình ML & LLM'}],
  lab: ['Phòng thử', {lab:'Mô phỏng'}]
};
const PAGES = Object.entries(WORK).flatMap(([ws,[sub,tabs]]) =>
  Object.entries(tabs).map(([page,label]) => ({page,label,sub,ws})));
const gridHome = document.getElementById('gridHome');
gridHome.checked = localStorage.getItem('dq_home') === 'grid';
function currentPage() {
  return location.hash.slice(1) || (gridHome.checked ? 'grid' : 'overview');
}
function go(page) {
  const view = PAGES.find(p => p.page === page && (p.ws !== 'lab' || S.summary.lab_mode === true)) || PAGES[0];
  document.querySelectorAll('main > section').forEach(s => s.classList.toggle('hidden', s.id !== 'p-' + view.page));
  document.querySelectorAll('nav.side a[data-ws]').forEach(a => {
    const selected = a.dataset.ws === view.ws;
    a.classList.toggle('active', selected);
    if (selected) a.setAttribute('aria-current','location');
    else a.removeAttribute('aria-current');
  });
  document.title = view.label + ' · EW';
  const tabs = PAGES.filter(p => p.ws === view.ws);
  const bar = document.getElementById('wsSubbar');
  bar.innerHTML = `<nav class="ws-tabs" aria-label="${esc(view.sub)}">${tabs.map(t =>
    `<a class="ws-tab${t === view ? ' active' : ''}" href="#${t.page}" data-action="nav-page" data-page="${t.page}" ${t === view ? 'aria-current="page"' : ''}>${esc(t.label)}</a>`).join('')}</nav>`;
  bar.classList.toggle('hidden',tabs.length === 1);
  if (view.page === 'grid') {
    revealCell(false);
    rememberGrid();
  }
  if (serverTime && ['overview','handover'].includes(view.page)) renderShift();
}

function navTo(page) {
  if (location.hash !== '#' + page) {
    if (!location.hash) history.replaceState(null,'','#' + currentPage());
    history.pushState(null, '', '#' + page);
  }
  go(page);
  closeMobileNav();
  document.getElementById('mainContent').focus({preventScroll:true});
  window.scrollTo(0,0);
}

function closeMobileNav() {
  document.body.classList.remove('mobile-nav-open');
  document.querySelector('.nav-toggle').setAttribute('aria-expanded',String(innerWidth >= 1180 && !document.body.classList.contains('side-collapsed')));
}

function toggleSidebar() {
  if (innerWidth < 1180) {
    const open = document.body.classList.toggle('mobile-nav-open');
    document.querySelector('.nav-toggle').setAttribute('aria-expanded', String(open));
    if (open) document.querySelector('nav.side a.active').focus();
    return;
  }
  const col = document.body.classList.toggle('side-collapsed');
  document.querySelector('.nav-toggle').setAttribute('aria-expanded',String(!col));
  localStorage.setItem('dq_side_collapsed', col ? '1' : '0');
}
function sizeNav() {
  const saved = localStorage.getItem('dq_side_collapsed');
  document.body.classList.toggle('side-collapsed', innerWidth >= 1180 && (saved === '1' || (!saved && innerWidth < 1440)));
  closeMobileNav();
}
sizeNav();
window.addEventListener('resize', sizeNav);
let opener = null;
let drawerDirty = false;
function modal(active) {
  for (const node of document.querySelectorAll('main, header.shell, nav.side, .skip-link')) node.inert = active;
  document.getElementById('drawer').inert = !active;
  document.body.classList.toggle('modal-open', active);
}

/* Ngăn chi tiết dùng chung */
function openDrawer(kicker, title, bodyHtml, footHtml='') {
  if (document.getElementById('drawer').inert) opener = document.activeElement;
  drawerDirty = false;
  modal(true);
  document.getElementById('dwBody').scrollTop = 0;
  document.getElementById('dwKicker').textContent = kicker;
  document.getElementById('dwTitle').textContent = title;
  document.getElementById('dwBody').innerHTML = bodyHtml;
  document.getElementById('dwFoot').innerHTML = footHtml;
  document.getElementById('drawer').classList.add('open');
  document.getElementById('overlay').classList.add('open');
  document.getElementById('dwClose').focus();
}
function closeDrawer(check=false) {
  if (check && drawerDirty && !confirm('Bỏ phần đang nhập và đóng ngăn này?')) return false;
  modal(false);
  document.getElementById('drawer').classList.remove('open');
  document.getElementById('overlay').classList.remove('open');
  ACTIVE_INC_DRAWER.id = null;
  drawerDirty = false;
  if (opener?.isConnected) opener.focus({preventScroll:true});
  opener = null;
  return true;
}

function openHelpGuide() {
  openDrawer('HƯỚNG DẪN NHANH', 'Quy trình vận hành hằng ngày', `
    <p><b>Giám sát</b> · Chọn thẻ P1 để lọc việc chưa tiếp nhận. Đối chiếu từng kỳ ở Lưới theo ngày và xem theo Phân đoạn.</p>
    <p><b>Sự cố</b> · Mở hồ sơ để tiếp nhận, giao, xem bằng chứng và kế hoạch AI.</p>
    <p><b>Tài sản</b> · Tìm bảng, kiểm tra, Tier và quan hệ phụ thuộc.</p>
    <p><b>Báo cáo</b> · Đối chiếu lần chạy, bàn giao và xem lịch sử.</p>
    <p><b>Thiết lập</b> · Quản lý nguồn, lịch, kênh và xem trước chính sách.</p>
  `, `<button type="button" class="btn primary" data-action="close-drawer">Đã hiểu</button>`);
}

/* Tìm nhanh toàn hệ thống (Ctrl+K) */
function renderQuickSearch(q) {
  const drop = document.getElementById('quickSearchDrop');
  if (!drop) return;
  const term = (q || '').trim().toLowerCase();
  if (!term) { drop.classList.add('hidden'); return; }
  const hits = [];
  PAGES.filter(p => p.ws !== "lab" || S.summary.lab_mode === true).filter(p => p.label.toLowerCase().includes(term) || p.sub.toLowerCase().includes(term)).slice(0, 4)
    .forEach(p => hits.push({ kind:'Trang', label:p.label, sub:p.sub, fn:() => navTo(p.page) }));
  (S.tables || []).filter(t => t.table_name !== '_engine' && t.table_name.toLowerCase().includes(term)).slice(0, 5)
    .forEach(t => hits.push({ kind:'Bảng', label:t.table_name, sub:`${t.domain || 'an_sinh'} · T${t.computed_tier}`, fn:() => jumpToGridTable(t.table_name) }));
  (S.incidents || []).filter(i => i.status !== CLOSED_STATUS && (String(i.id).includes(term) || (i.table_name || '').toLowerCase().includes(term))).slice(0, 4)
    .forEach(i => hits.push({ kind:i.priority, label:`#${i.id} · ${i.table_name}`, sub:incStatusText(i.status), fn:() => { navTo('incidents'); openIncDrawer(i.id); } }));
  QS_ACTIONS = hits;
  drop.innerHTML = hits.length ? hits.map((h, idx) =>
    `<button type="button" class="qsearch-item" data-action="qs-pick" data-idx="${idx}">
      <span><b>${esc(h.label)}</b> <span class="muted">· ${esc(h.sub)}</span></span><span class="tag role">${esc(h.kind)}</span>
    </button>`
  ).join('') : '<div class="qsearch-item muted">Không tìm thấy kết quả phù hợp.</div>';
  drop.classList.remove('hidden');
}

/* Tải toàn bộ dữ liệu */
async function refreshAll() {
  try {
    await fetchWorkspace();
  } catch (error) {
    const box = document.getElementById('loadError');
    box.classList.remove('hidden');
    box.textContent = 'Không thể cập nhật đầy đủ. Dữ liệu có thể đã cũ. Hãy bấm Làm mới. ' + error.message;
    throw error;
  }
}

async function fetchWorkspace() {
  const days = document.getElementById('mxWindow')?.value || 7;
  const linUrl = '/api/lineage-health' + (LIN_DOMAIN ? '?domain=' + encodeURIComponent(LIN_DOMAIN) : '');
  const [summary, lin, ml, tbls, mons, mschema, mstates, defs, decMeta, defDiff, pol, polMeta, hols, mw, schs, chs, srcs, incs, aud, aih, llmc, runs, doms, conns, dials, assets] = await Promise.all([
    api('/api/summary?days=' + days), api(linUrl), api('/api/ml-status'),
    api('/api/tables'), api('/api/monitors'), api('/api/monitor-schema'), api('/api/monitor-state'),
    api('/api/defaults'), api('/api/dec-meta'), api('/api/defaults-diff'),
    api('/api/policy'), api('/api/policy-meta').catch(() => ({})),
    api('/api/holidays'), api('/api/maintenance'), api('/api/schedules'), api('/api/channels'),
    api('/api/sources'), api('/api/incidents?filter=shift'), api('/api/audit'),
    api('/api/ai/history'), api('/api/ai/llm-config'), api('/api/runs'),
    api('/api/domains'), api('/api/connections'), api('/api/db-dialects'),
    api('/api/assets').catch(() => [])
  ]);
  const monStateMap = Object.fromEntries((mstates || []).map(x => [x.monitor_id, x]));
  const assetMap = Object.fromEntries((assets || []).map(a => [a.table_name, a]));
  S = {
    ...S, ov:summary, summary, lineage:lin, ml, tables:tbls, monitors:mons,
    monSchema:mschema || {}, monStates:monStateMap, defaults:defs, decMeta:decMeta || {},
    defDiff:defDiff || [], policy:pol || {}, policyMeta:polMeta || {},
    holidays:hols, maint:mw, schedules:schs, channels:chs || [],
    sources:srcs || {}, incidents:incs, audit:aud, aiHist:aih, llmCfg:llmc,
    runs:runs || [], domains:doms || [], connections:conns || [], dialects:dials || [],
    assets:assets || [], assetsByTable:assetMap
  };

  serverTime = Date.parse(summary.as_of);
  receivedAt = performance.now();
  document.getElementById('environment').textContent = summary.lab_mode ? 'Lab' : 'Vận hành';
  document.getElementById('dataAt').textContent = summary.warehouse_max_day ? 'Kỳ kho · ' + fmtDate(summary.warehouse_max_day) : 'Kỳ kho chưa xác minh';
  document.getElementById('ovSub').textContent = `${nfInt.format(summary.monitored_tables_count)} bảng giám sát · ${nfInt.format(summary.monitors_enabled)} kiểm tra đang bật · Tải lúc ${fmtDateTime(summary.as_of)} (+07)`;
  document.getElementById('navLabItem').classList.toggle('hidden', summary.lab_mode !== true);
  if (currentPage() === 'lab') go('lab');
  const selector = document.getElementById('shiftDomain');
  const previous = selector.value;
  selector.innerHTML = '<option value="">Tất cả</option>' + S.domains.map(d =>
    `<option value="${esc(d.domain_id)}">${esc(d.label || d.domain_id)}</option>`).join('');
  selector.value = previous;
  document.getElementById('loadError').classList.add('hidden');

  if (_urlParams.get('expand') === '1' && EXPANDED_INC.size === 0) {
    const firstParent = (incs || []).find(i => i.parent_id == null && (incs || []).some(c => c.parent_id === i.id));
    if (firstParent) EXPANDED_INC.add(firstParent.id);
  }
  renderShift();
  renderLinDomainFilter();
  renderLineage();
  renderLogs();
  renderTables();
  populateMonFilters();
  renderMonitors();
  renderDefaults();
  renderPolicy();
  renderSched();
  renderChannels();
  renderDomainCards();
  renderConnections();
  renderSources();
  renderIncidents();
  renderAiOps();
  renderRunSelectors();
  renderAudit();
  await loadAfGrid();
  await loadHealthMatrix();
  const units = document.getElementById('unitTable');
  const lastUnit = units.value;
  const names = [...new Set(S.monitors.filter(m => m.metric === 'segment_row_count' && m.enabled).map(m => m.table_name))];
  units.innerHTML = names.map(name => `<option value="${esc(name)}">${esc(name)}</option>`).join('');
  if (names.includes(lastUnit)) units.value = lastUnit;
  else units.value = names[0] || '';
  await loadUnitHeatmap();
  await loadTableDrilldown(DD.table, DD.category, true);
  if (ACTIVE_INC_DRAWER.id) openIncDrawer(ACTIVE_INC_DRAWER.id, ACTIVE_INC_DRAWER.tab, ACTIVE_INC_DRAWER.planId);
}

// D01–05. Chỉ đếm gốc. Một hồ sơ có thể thỏa nhiều bộ lọc.
let shiftFilter = 'all';
let serverTime = 0;
let receivedAt = 0;
const shiftNow = () => serverTime + performance.now() - receivedAt;
const late = iso => Boolean(iso) && Date.parse(iso) < shiftNow();
const pendingP1 = i => i.priority === 'P1' && i.status === 'mới' && !i.acked_at;

function nextDue(i) {
  const ack = i.ack_due && (!i.resolve_due || i.ack_due <= i.resolve_due);
  const iso = ack ? i.ack_due : i.resolve_due;
  if (!iso) return { time: Infinity, html: i.priority === 'P4' ? 'Không áp dụng' : 'Chưa xác định' };
  return {
    time: Date.parse(iso),
    html: `<span class="${late(iso) ? 'late' : ''}">${ack ? 'Nhận' : 'Xử lý'} · ${fmtDateTime(iso)}${late(iso) ? ' · Quá hạn' : ''}</span>`
  };
}

function shiftTable(rows, empty) {
  if (!rows.length) return `<p class="empty-state">${esc(empty)}</p>`;
  return `<table class="shift-table"><thead><tr><th>Ưu tiên</th><th>Sự cố gốc · Kỳ</th>
    <th>Hạn kế tiếp (+07)</th><th>Phụ trách</th><th>Trạng thái</th><th>Hồ sơ</th></tr></thead>
    <tbody>${rows.map(i => `<tr class="${pendingP1(i) ? 'urgent' : ''}">
      <td><span class="tag ${esc(i.priority)}">${esc(i.priority)}</span> <b>#${esc(i.id)}</b></td>
      <td><b>${esc(i.table_name)}</b><small>${fmtDate(i.last_anomaly_for)}${i.children ? ' · ' + i.children + ' sự cố con' : ''}</small></td>
      <td>${nextDue(i).html}</td><td>${esc(i.assignee || 'Chưa giao')}</td>
      <td>${esc(incStatusText(i.status))}</td>
      <td><button type="button" class="btn ghost sm" data-action="open-inc-drawer" data-id="${esc(i.id)}" aria-label="Xem sự cố #${esc(i.id)}">Xem sự cố →</button></td>
    </tr>`).join('')}</tbody></table>`;
}

function renderShift() {
  const summary = S.summary;
  const ready = summary.metrics_available === true;
  const domain = document.getElementById('shiftDomain').value;
  const domains = new Map(S.tables.map(t => [t.table_name, t.domain || 'an_sinh']));
  const children = new Map();
  const open = S.incidents.filter(i => i.status !== CLOSED_STATUS);
  open.filter(i => i.parent_id != null).forEach(i => children.set(i.parent_id, (children.get(i.parent_id) || 0) + 1));
  const all = open.filter(i => i.parent_id == null).map(i => ({...i, children:children.get(i.id)}))
    .sort((a,b) => String(a.priority).localeCompare(String(b.priority)) || nextDue(a).time - nextDue(b).time || a.id - b.id);
  const roots = all.filter(i => !domain || domains.get(i.table_name) === domain);
  const cards = [
    ['p1','P1 chưa tiếp nhận', roots.filter(pendingP1), 'err'],
    ['late','Quá hạn xử lý', roots.filter(i => late(i.resolve_due)), 'warn'],
    ['free','Chưa giao người xử lý', roots.filter(i => !i.assignee), 'info'],
    ['all','Sự cố gốc đang mở',roots,'info']
  ];
  const selected = cards.find(c => c[0] === shiftFilter);
  const empty = !ready ? 'Chưa có kho số đo. Kiểm tra nguồn và lần thu đầu tiên.' :
    !all.length ? 'Không có sự cố gốc đang mở.' : 'Không có sự cố khớp bộ lọc.';
  document.getElementById('navCount').textContent = ready ? nfInt.format(all.length) : '–';
  document.getElementById('priorityStrip').innerHTML = cards.map(([id,label,list,tone]) =>
    `<button type="button" class="pcard p-${list.length ? tone : 'info'}" data-action="shift-filter" data-filter="${id}" aria-pressed="${id === shiftFilter}">
      <span class="lbl">${label}</span><span class="val">${ready ? nfInt.format(list.length) : '–'}</span></button>`).join('');
  document.getElementById('shiftStatus').textContent = ready
    ? `${selected[1]} · ${selected[2].length} hồ sơ · Xếp theo ưu tiên, sau đó theo hạn` : 'Chưa xác minh dữ liệu';
  document.getElementById('shiftQueue').innerHTML = shiftTable(selected[2], empty);
  const note = `<span>Độ mới nguồn và giờ dùng báo cáo <b>chưa xác minh</b></span>
    <button type="button" class="btn ghost sm" data-action="nav-page" data-page="channels">Lỗi gửi toàn hệ thống · ${summary.delivery_available ? summary.failed_deliveries : 'Chưa xác minh'} →</button>`;
  document.getElementById('shiftNote').innerHTML = note;
  document.getElementById('handoverAt').textContent = 'Toàn hệ thống · Ảnh chụp lúc ' + fmtDateTime(summary.as_of) + ' (+07)';
  document.getElementById('handover').innerHTML = `<div class="tile-hd"><h2>Việc còn mở · ${ready ? all.length : '–'}</h2>
    <b>P1 chưa tiếp nhận · ${ready ? all.filter(pendingP1).length : '–'}</b></div>
    <div class="shift-note">${note}</div><div class="tbl-wrap">${shiftTable(all, empty)}</div>`;
}

function showShift(filter) {
  shiftFilter = filter;
  renderShift();
  document.querySelector(`[data-filter="${filter}"]`)?.focus({preventScroll:true});
}

async function loadTimeline(inc) {
  const box = document.getElementById('timeline');
  const label = document.getElementById('caseLabel');
  if (!box || !label) return;
  const [events, status] = await Promise.allSettled([
    api('/api/incidents/timeline?id=' + encodeURIComponent(inc.id)),
    api('/api/downstream-label?table=' + encodeURIComponent(inc.table_name))
  ]);
  if (!box.isConnected) return;
  const action = {ack:'Tiếp nhận',assign:'Giao xử lý',escalate:'Đánh dấu chuyển cấp',open:'Mở hồ sơ',close:'Đã xử lý'};
  const info = events.value;
  const policy = status.value;
  label.textContent = policy ? (policy.labeled ? 'Chưa đủ dữ liệu' : 'Không yêu cầu nhãn') +
    (policy.publish_allowed ? ' · Cho phép công bố' : '') : 'Chưa xác minh';
  const deliveries = (info?.delivery || []).map(d => {
    const max = S.policy.notify_retry?.max_attempts;
    const state = d.status === 'FAILED' ? (max && d.attempts >= max ? 'Hết lượt' : 'Gửi lỗi') :
      d.status === 'SENT' ? 'Hệ thống ghi đã gửi' : 'Chưa xác minh';
    return `<li>${esc(d.transport)} · ${state} · ${esc(d.attempts ?? '–')} lượt</li>`;
  }).join('');
  box.innerHTML = `<h3>Giao nhận</h3><ul>${deliveries || '<li>Chưa có xác nhận từ kênh</li>'}</ul>
    <h3>Dòng thời gian</h3><ol><li>${fmtDateTime(inc.opened_at)} · Mở hồ sơ</li>${(info?.events || []).map(e => `<li>${fmtDateTime(e.at)} · ${esc(action[e.action.split(':')[0]] || e.action)}</li>`).join('')}</ol>`;
}

/* Explore Tree & Daily Health Grid */
function _rowStatus(r) {
  if ((r.fail_sum || 0) > 0) return 'FAIL';
  if ((r.warn_sum || 0) > 0) return 'WARN';
  const cells = Object.values(r.cells || {});
  if (cells.some(c => c.collection_error)) return 'WARN';
  return cells.some(c => c.pass) ? 'PASS' : 'NONE';
}
function _matchFacet(r) {
  const st = _rowStatus(r);
  if (EXP_FACET === 'fail') return st === 'FAIL';
  if (EXP_FACET === 'warn') return st === 'WARN';
  if (EXP_FACET === 'ok') return st === 'PASS';
  return true;
}
function _groupKeyOfRow(r, mode=EXP_GROUP) {
  if (mode === 'dialect') return r.db_type || 'sqlite';
  if (mode === 'tier') return String(r.tier || 3);
  return r.domain || 'an_sinh';
}
function _filteredGridRows(allRows) {
  return (allRows || []).filter(r => {
    if (!_matchFacet(r)) return false;
    if (EXP_FILTER_KEY && _groupKeyOfRow(r, EXP_GROUP) !== EXP_FILTER_KEY) return false;
    if (EXP_TABLE && r.table_name !== EXP_TABLE) return false;
    return true;
  });
}

function renderGridFilterBanner() {
  const b = document.getElementById('afFilterBanner');
  if (!b) return;
  if (!EXP_TABLE && !EXP_FILTER_KEY) { b.classList.add('hidden'); return; }
  const parts = [];
  if (EXP_FILTER_KEY) {
    let lbl = EXP_FILTER_KEY;
    if (EXP_GROUP === 'domain') lbl = (S.domains || []).find(d => d.domain_id === EXP_FILTER_KEY)?.label || EXP_FILTER_KEY;
    else if (EXP_GROUP === 'dialect') lbl = DB_SHORT[EXP_FILTER_KEY] || EXP_FILTER_KEY;
    else if (EXP_GROUP === 'tier') lbl = `Tier ${EXP_FILTER_KEY}`;
    parts.push(`Nhóm: <b>${esc(lbl)}</b>`);
  }
  if (EXP_TABLE) parts.push(`Bảng: <span class="code">${esc(EXP_TABLE)}</span>`);
  b.innerHTML = `<div class="row-between"><span>Đang lọc lưới — ${parts.join(' · ')}</span><button type="button" class="btn secondary sm" data-action="clear-grid-filter">Bỏ lọc</button></div>`;
  b.classList.remove('hidden');
}

function renderExpBreadcrumb() {
  const box = document.getElementById('expBreadcrumb');
  if (!box) return;
  const parts = [`<a href="#grid" data-action="exp-select-group" data-key="">Tất cả tài sản</a>`];
  if (EXP_FILTER_KEY) {
    let lbl = EXP_FILTER_KEY;
    if (EXP_GROUP === 'domain') lbl = (S.domains || []).find(d => d.domain_id === EXP_FILTER_KEY)?.label || EXP_FILTER_KEY;
    else if (EXP_GROUP === 'dialect') lbl = DB_SHORT[EXP_FILTER_KEY] || EXP_FILTER_KEY;
    else if (EXP_GROUP === 'tier') lbl = `Tier ${EXP_FILTER_KEY}`;
    parts.push(`<span>›</span><a href="#grid" data-action="exp-select-group" data-key="${esc(EXP_FILTER_KEY)}">${esc(lbl)}</a>`);
  }
  if (AF_SEL.table) parts.push(`<span>›</span><b>${esc(AF_SEL.table)}</b>`);
  if (EXP_FACET !== 'all') {
    const fLbl = { fail:'Lỗi', warn:'Cảnh báo', ok:'Đạt' }[EXP_FACET] || EXP_FACET;
    parts.push(`<span class="tag role">${esc(fLbl)}</span>`);
  }
  box.innerHTML = parts.join(' ');
}

function renderExploreTree() {
  const body = document.getElementById('expTreeBody');
  if (!body) return;
  const allRows = S.gridAllRows && S.gridAllRows.length ? S.gridAllRows : (S.tables || []).filter(t => t.table_name !== '_engine').map(t => ({
    table_name: t.table_name, domain: t.domain || 'an_sinh',
    domain_label: (S.domains || []).find(d => d.domain_id === (t.domain || 'an_sinh'))?.label || (t.domain || 'an_sinh'),
    db_type: (S.domains || []).find(d => d.domain_id === (t.domain || 'an_sinh'))?.db_type || 'sqlite',
    tier: t.computed_tier || 3, fail_sum: 0, warn_sum: 0, open_incidents: 0, cells: {}
  }));
  const q = (EXP_QUERY || '').trim().toLowerCase();
  const visibleRows = allRows.filter(r => {
    if (!_matchFacet(r)) return false;
    if (!q) return true;
    const db = (DB_SHORT[r.db_type] || r.db_type || '').toLowerCase();
    return r.table_name.toLowerCase().includes(q) || (r.domain_label || '').toLowerCase().includes(q) || db.includes(q);
  });
  const totInc = visibleRows.reduce((a, r) => a + (r.open_incidents || 0), 0);
  const cntBadge = document.getElementById('expTotalCount');
  if (cntBadge) cntBadge.textContent = `${visibleRows.length} bảng`;

  const groups = new Map();
  visibleRows.forEach(r => {
    const k = _groupKeyOfRow(r, EXP_GROUP);
    if (!groups.has(k)) {
      let label = k, badge = '', dotCls = '';
      if (EXP_GROUP === 'domain') {
        label = r.domain_label || k;
        badge = DB_SHORT[r.db_type] || r.db_type || '';
        dotCls = domDotClass(k);
      } else if (EXP_GROUP === 'dialect') {
        label = DB_SHORT[k] || k;
      } else {
        label = `Tier ${k}`;
      }
      groups.set(k, { key: k, label, badge, dotCls, rows: [], inc: 0 });
    }
    const g = groups.get(k);
    g.rows.push(r);
    g.inc += (r.open_incidents || 0);
  });

  let html = `<div role="button" tabindex="0" class="exp-node${!EXP_FILTER_KEY ? ' active' : ''}" data-action="exp-select-group" data-key="">
    <span class="exp-node-lbl">Tất cả (${visibleRows.length} bảng)</span>
    ${totInc ? `<span class="tag role" title="Sự cố gốc đang mở">${totInc}</span>` : ''}
  </div>`;

  for (const g of groups.values()) {
    const isOpen = Boolean(q) || EXP_EXPANDED.has(g.key) || EXP_FILTER_KEY === g.key;
    const isAct = EXP_FILTER_KEY === g.key;
    html += `<div role="button" tabindex="0" class="exp-node${isAct ? ' active' : ''}" data-action="exp-select-group" data-key="${esc(g.key)}">
      <button type="button" class="exp-chev" data-action="exp-toggle-group" data-key="${esc(g.key)}" aria-label="Mở rộng ${esc(g.label)}">${isOpen ? '▾' : '▸'}</button>
      ${g.dotCls ? `<span class="dom-dot ${g.dotCls}"></span>` : ''}
      <span class="exp-node-lbl">${esc(g.label)}</span>
      ${g.badge ? `<span class="db-pill">${esc(g.badge)}</span>` : `<span class="muted">${g.rows.length}</span>`}
      ${g.inc ? `<span class="tag role" title="Sự cố gốc đang mở">${g.inc}</span>` : ''}
    </div>`;
    if (isOpen) {
      g.rows.forEach(r => {
        const st = _rowStatus(r);
        const leafAct = AF_SEL.table === r.table_name ? ' active' : '';
        html += `<div role="button" tabindex="0" class="exp-leaf${leafAct}" data-action="exp-select-table" data-table="${esc(r.table_name)}" title="${esc(r.table_name)} · ${LBL[st] || st}">
          <span class="exp-st ${st}" aria-hidden="true">${GRID_SYM[st] || '·'}</span>
          <span class="exp-node-lbl">${esc(r.table_name)}</span>
          <span class="tag tier">T${r.tier}</span>
          ${r.open_incidents ? `<span class="tag role" title="Sự cố gốc đang mở">${r.open_incidents}</span>` : ''}
        </div>`;
      });
    }
  }
  body.innerHTML = html;
  renderExpBreadcrumb();
}

async function loadAfGrid(useCached=false) {
  const days = document.getElementById('afWindow')?.value || 21;
  let g = S.grid;
  if (!useCached || !g || !S.gridAllRows.length) {
    g = await api(`/api/grid?days=${days}`);
    S.grid = g;
    S.gridAllRows = g.rows || [];
  }
  const ds = g.days || [];
  const rows = _filteredGridRows(S.gridAllRows);
  if (!useCached && S.gridAllRows.length && !rows.length && (EXP_TABLE || EXP_FILTER_KEY)) {
    EXP_TABLE = EXP_FILTER_KEY = OV_DOMAIN = '';
    return loadAfGrid(true);
  }
  renderGridFilterBanner();
  renderExploreTree();
  if (!rows.length || !ds.length) {
    cellVersion++;
    S.gridCell = null;
    document.getElementById('afInspTitle').textContent = 'Chi tiết ô';
    document.getElementById('afInspSub').textContent = '';
    document.getElementById('afGridBox').innerHTML = ds.length ? '<p>Không có bảng nào khớp bộ lọc.</p>' : '<p>Chưa có kỳ đo. Kiểm tra nguồn và lịch thu.</p>';
    document.getElementById('afInspBody').innerHTML = '<div class="muted">Không có ô dữ liệu để hiển thị.</div>';
    return;
  }
  const dayBars = ds.map(d => {
    let bf = 0, bw = 0, bp = 0;
    rows.forEach(r => { const c = r.cells[d]; if (c) { bf += c.fail || 0; bw += c.warn || 0; bp += c.pass || 0; } });
    return { day: d, fail: bf, warn: bw, pass: bp, total: bf + bw + bp };
  });
  const maxBar = Math.max(1, ...dayBars.map(b => b.total || 0));
  const barCells = dayBars.map(b => {
    const hF = b.fail ? Math.max(2, Math.round(36 * b.fail / maxBar)) : 0;
    const hW = b.warn ? Math.max(2, Math.round(36 * b.warn / maxBar)) : 0;
    const hP = b.pass ? Math.max(2, Math.round(36 * b.pass / maxBar)) : 0;
    let yCur = 38;
    const rects = [];
    if (hP) { yCur -= hP; rects.push(`<rect x="2" y="${yCur}" width="16" height="${hP}" fill="var(--support-success)"/>`); }
    if (hW) { yCur -= hW; rects.push(`<rect x="2" y="${yCur}" width="16" height="${hW}" fill="var(--support-warning)"/>`); }
    if (hF) { yCur -= hF; rects.push(`<rect x="2" y="${yCur}" width="16" height="${hF}" fill="var(--support-error)"/>`); }
    return `<td class="af-bar-cell" title="${fmtDate(b.day)}: ${b.fail} lỗi · ${b.warn} cảnh báo · ${b.pass} đạt">
      <svg width="20" height="40" viewBox="0 0 20 40" aria-hidden="true"><rect x="2" y="2" width="16" height="36" fill="var(--layer-02)"/>${rects.join('')}</svg>
    </td>`;
  }).join('');

  // UX-09: Nhãn ngày nằm ngang, hiện cách 3 ngày 1 nhãn đầy đủ
  const dayHdrs = ds.map((d, idx) => {
    const show = (idx === ds.length - 1) || (idx % 3 === 0);
    const lbl = show ? fmtDate(d).slice(0, 5) : '·';
    return `<th scope="col" title="${fmtDate(d)}"><span class="af-day-h">${lbl}</span></th>`;
  }).join('');

  let bodyHtml = '';
  let lastDom = null;
  let firstCell = null;
  rows.forEach(r => {
    if (r.domain !== lastDom) {
      lastDom = r.domain;
      const db = DB_SHORT[r.db_type] || r.db_type || 'SQLite';
      bodyHtml += `<tr class="af-dom-row"><td class="af-sticky ${domBorderClass(r.domain)}"><span class="row-inline"><span class="dom-dot ${domDotClass(r.domain)}"></span>${esc(r.domain_label)} <span class="db-pill">${esc(db)}</span></span></td><td colspan="${ds.length}"></td></tr>`;
    }
    const sqs = ds.map(d => {
      const c = r.cells[d] || { status: 'NONE' };
      const active = (AF_SEL.table === r.table_name && AF_SEL.day === d) ? ' selected' : '';
      if (c.status !== 'NONE' && !firstCell) firstCell = { table: r.table_name, day: d };
      const problem = c.collection_error && !['FAIL','WARN'].includes(c.status);
      const state = problem ? 'ERROR' : c.status;
      const tip = `${r.table_name} · ${fmtDate(d)} · ${c.status === 'PASS' ? 'Có điểm đạt' : LBL[c.status] || c.status}`
        + (c.collection_error ? ' · Có lỗi thu' : '') + (c.shadow ? ' · Đang học' : '')
        + (c.total ? ` · ${c.fail} lỗi, ${c.warn} cảnh báo, ${c.pass} đạt, ${c.skip} bỏ qua` : '');
      const sym = problem ? '?' : (GRID_SYM[c.status] || '·') + (c.shadow ? '○' : '') + (c.collection_error ? '?' : '');
      return `<td><button type="button" class="af-sq ${esc(state)}${active}" data-action="select-grid-cell"
        data-table="${esc(r.table_name)}" data-day="${esc(d)}" tabindex="${active ? 0 : -1}" aria-pressed="${Boolean(active)}"
        title="${esc(tip)}" aria-label="${esc(tip)}">${esc(sym)}</button></td>`;
    }).join('');
    const incTag = r.open_incidents ? ` <span class="tag role" title="Sự cố gốc đang mở">${r.open_incidents}</span>` : '';
    const latestDay = [...ds].reverse().find(d => (r.cells[d] || {}).status && r.cells[d].status !== 'NONE') || ds[ds.length - 1];
    bodyHtml += `<tr><td class="af-sticky"><div class="row-between"><a href="#grid" class="af-tbl-link" data-action="select-grid-cell" data-table="${esc(r.table_name)}" data-day="${esc(latestDay)}">${esc(r.table_name)}</a><span class="nowrap"><span class="tag tier">T${r.tier}</span>${incTag}</span></div></td>${sqs}</tr>`;
  });
  const afBox = document.getElementById('afGridBox');
  afBox.innerHTML = `<table class="af-tbl"><thead><tr><th class="af-sticky" scope="col">Cảnh báo theo ngày</th>${barCells}</tr><tr><th class="af-sticky" scope="col">Bảng dữ liệu</th>${dayHdrs}</tr></thead><tbody>${bodyHtml}</tbody></table>`;
  afBox.scrollLeft = afBox.scrollWidth;

  const stillValid = AF_SEL.table && ds.includes(AF_SEL.day) && rows.some(r => r.table_name === AF_SEL.table);
  if (!stillValid) {
    const worstRow = rows.find(r => r.fail_sum > 0 || r.warn_sum > 0) || rows[0];
    const pickDay = [...ds].reverse().find(d => ['FAIL','WARN'].includes((worstRow.cells[d] || {}).status))
      || [...ds].reverse().find(d => (worstRow.cells[d] || {}).status && worstRow.cells[d].status !== 'NONE')
      || (firstCell ? firstCell.day : ds[ds.length - 1]);
    await selectGridCell(worstRow.table_name, pickDay, false);
  } else if (!useCached || !S.gridCell || S.gridCell.table_name !== AF_SEL.table || S.gridCell.day !== AF_SEL.day) {
    await selectGridCell(AF_SEL.table, AF_SEL.day, false);
  }
}

// Lưu theo mục lịch sử của tab, tránh để từ khóa và tên bảng trong URL.
function rememberGrid() {
  if (currentPage() !== 'grid' || !S.grid) return;
  history.replaceState({table:AF_SEL.table, day:AF_SEL.day, group:EXP_GROUP,
    facet:EXP_FACET, key:EXP_FILTER_KEY, filter:EXP_TABLE, days:document.getElementById('afWindow').value},'');
}
function restoreGrid() {
  const state = history.state;
  if (!state || currentPage() !== 'grid') return;
  AF_SEL = {table:state.table,day:state.day};
  EXP_TABLE = state.filter;
  EXP_GROUP = state.group;
  EXP_FACET = state.facet;
  EXP_FILTER_KEY = state.key;
  OV_DOMAIN = EXP_GROUP === 'domain' ? EXP_FILTER_KEY : '';
  document.getElementById('afWindow').value = state.days;
  document.querySelectorAll('#expFacets button').forEach(b => b.classList.toggle('active', b.dataset.facet === EXP_FACET));
  document.querySelectorAll('#expModeTabs button').forEach(b => b.classList.toggle('active', b.dataset.group === EXP_GROUP));
}

let cellVersion = 0;
async function selectGridCell(table, day, redraw=true) {
  const version = ++cellVersion;
  AF_SEL = {table,day};
  S.gridCell = null;
  const body = document.getElementById('afInspBody');
  body.textContent = 'Đang tải kỳ đo…';
  document.getElementById('afInspTitle').textContent = table + ' · ' + fmtDate(day);
  document.getElementById('afInspSub').textContent = '';
  document.querySelectorAll('#afGridBox button[tabindex="0"], #afGridBox button.selected').forEach(b => {
    b.classList.remove('selected');
    b.tabIndex = -1;
    b.setAttribute('aria-pressed', 'false');
  });
  const selected = document.querySelector(`#afGridBox button[data-table="${CSS.escape(table)}"][data-day="${CSS.escape(day)}"]`);
  if (selected) {
    selected.classList.add('selected');
    selected.tabIndex = 0;
    selected.setAttribute('aria-pressed', 'true');
    if (!redraw) revealCell(false);
  }
  try {
    const data = await api(`/api/grid/cell?table=${encodeURIComponent(table)}&day=${encodeURIComponent(day || '')}`);
    if (version !== cellVersion) return;
    S.gridCell = data;
    AF_SEL.day = data.day || day;
    rememberGrid();
    renderExploreTree();
    renderAfInspector();
    if (redraw && (innerWidth < 1180 || document.activeElement === selected)) document.getElementById('afInspTitle').focus();
  } catch (err) {
    if (version === cellVersion) body.textContent = 'Không đọc được chi tiết. Chọn lại ô để thử lại.';
    throw err;
  }
}

function renderAfInspector(selectedMonitor=null) {
  const d = S.gridCell;
  if (!d) return;
  const db = DB_SHORT[d.db_type] || d.db_type || 'SQLite';
  document.getElementById('afInspTitle').textContent = `${d.table_name} · ${fmtDate(d.day)}`;
  document.getElementById('afInspSub').innerHTML = `${esc(d.domain_label || d.domain)} · <span class="db-pill">${esc(db)}</span> · Tier ${d.tier}`;
  const box = document.getElementById('afInspBody');
  const mons = d.monitors || [];
  const incs = d.incidents || [];

  if (AF_TAB === 'detail') {
    const nF = mons.filter(m => m.status === 'FAIL').length;
    const nW = mons.filter(m => m.status === 'WARN').length;
    const nP = mons.filter(m => m.status === 'PASS').length;
    const coverage = d.collection_errors ? `Có ${d.collection_errors} lỗi thu trong kỳ. Kiểm tra lại nguồn.` :
      mons.length ? 'Độ phủ kiểm tra chưa xác minh.' : 'Chưa có điểm. Chưa xác định nguyên nhân.';
    const mHtml = mons.length ? `<table class="compact"><thead><tr><th scope="col" class="nowrap">Trạng thái</th><th scope="col">Kiểm tra</th><th scope="col" class="num nowrap">Giá trị</th><th scope="col" class="num nowrap">Độ lệch</th></tr></thead><tbody>` +
      mons.map(m => `<tr tabindex="0" class="clickable" data-action="insp-open-chart" data-mid="${esc(m.monitor_id)}" data-seg="${esc(m.segment_key || '')}">
        <td class="nowrap">${stHtml(m.status)}<small>${esc(LBL[m.mode] || m.mode || "–")}</small></td>
        <td class="insp-mon-name"><span class="code">${esc(m.monitor_id)}</span>${m.segment_key ? ` <b>[${esc(m.segment_key)}]</b>` : ''}<small>Thu · ${fmtDateTime(m.collected_at)}</small>${m.status === 'SKIP' ? '<small>' + esc(m.detail || 'Chưa rõ lý do') + '</small>' : ''}</td>
        <td class="num nowrap">${fmtMetricVal(m.value, m.metric)}</td>
        <td class="num nowrap">${m.score != null ? nfDec.format(m.score) : '–'}</td>
      </tr>`).join('') + `</tbody></table>` : '<div class="muted">Không có kết quả kiểm tra trong ngày này.</div>';
    const iHtml = incs.length ? `<div class="mt-4"><h3 class="sub-h3">Sự cố trong kỳ (${incs.length})</h3>` +
      incs.map(inc => `<div role="button" tabindex="0" class="banner clickable mb-2 ${inc.status === CLOSED_STATUS ? 'ok' : inc.priority === 'P1' ? 'err' : 'warn'}" data-action="open-inc-drawer" data-id="${inc.id}">
        <span class="tag ${esc(inc.priority)}">${esc(inc.priority)}</span> <b>#${inc.id}</b> · ${esc(incStatusText(inc.status))} · ${fmtDate(inc.last_anomaly_for)}
      </div>`).join('') + `</div>` : '';
    box.innerHTML = `<div class="row-between mb-3">
      <span class="toolbar"><span class="tag err">Lỗi: ${nF}</span><span class="tag warn">Cảnh báo: ${nW}</span><span class="tag ok">Đạt: ${nP}</span></span>
      <span class="toolbar">
        <button type="button" class="btn secondary sm" data-action="jump-lineage-table" data-table="${esc(d.table_name)}" data-domain="${esc(d.domain)}">Phụ thuộc</button>
        ${incs.length ? `<button type="button" class="btn secondary sm" data-action="open-inc-ai" data-id="${incs[0].id}">Kế hoạch AI (#${incs[0].id})</button>` : ''}
      </span>
    </div><p class="muted">${esc(coverage)}</p>${iHtml}<div class="tbl-wrap">${mHtml}</div>`;
  } else if (AF_TAB === 'monitors') {
    if (!mons.length) { box.innerHTML = '<div class="muted">Chưa có kiểm tra nào chạy cho ô này.</div>'; return; }
    box.innerHTML = `<div class="field"><label>Chọn kiểm tra trong ngày<select id="afMonSel" data-change-action="af-mon-sel">` +
      mons.map(m => `<option data-mid="${esc(m.monitor_id)}" data-seg="${esc(m.segment_key || '')}">${esc(LBL[m.status] || m.status)} · ${esc(m.monitor_id)}${m.segment_key ? ' [' + esc(m.segment_key) + ']' : ''}</option>`).join('') +
      `</select></label></div><div id="afInspChartBox"></div><div id="afInspChartMeta" class="muted mt-2 fs-label"></div>`;
    const index = selectedMonitor ? mons.findIndex(m => m.monitor_id === selectedMonitor.mid && (m.segment_key || '') === selectedMonitor.seg) : 0;
    const selected = mons[Math.max(0,index)];
    document.getElementById('afMonSel').selectedIndex = Math.max(0,index);
    loadLevel3Chart(selected.monitor_id, selected.segment_key || '', 'afInspChartBox', 'afInspChartMeta', null, null, null)
      .catch(err => toast(err.message,'err'));
  } else if (AF_TAB === 'sql') {
    const queries = d.sql_preview || {};
    box.innerHTML = Object.entries(queries).map(([k, sql]) =>
      `<div class="mb-3"><div class="fs-label muted mb-2"><b>${esc(k)}</b> (${esc(db)})</div><pre class="codebox h-scroll-180">${esc(sql)}</pre></div>`
    ).join('') || '<div class="muted">Không có truy vấn SQL mẫu cho bảng này.</div>';
  } else {
    const rec = (S.assetsByTable || {})[d.table_name];
    if (!rec) {
      box.innerHTML = `<div class="banner">Bảng <span class="code">${esc(d.table_name)}</span> chưa có bản ghi đặc tả đồng bộ từ OpenMetadata (đang dùng cấu hình nền).</div>`;
      return;
    }
    const sp = rec.spec || {};
    const prov = rec.provenance || {};
    const pv = f => prov[f]?.source ? `<span class="spec-prov">${esc(prov[f].source)}</span>` : '';
    const rowsSpec = [
      ['Định danh tài sản', rec.asset_fqn, pv('asset_fqn')],
      ['Mã kết nối', sp.connection_id || '–', pv('connection_id')],
      ['Chế độ quét', sp.scan_mode || '–', pv('scan_mode')],
      ['Cột kỳ dữ liệu', sp.period ? `${sp.period.column} (${sp.period.grain || 'day'})` : '–', pv('period')],
      ['Cột khóa', (sp.key_columns || []).join(', ') || '–', pv('key_columns')],
      ['Cột bắt buộc', (sp.required_columns || []).join(', ') || '–', pv('required_columns')],
      ['Cột phân đoạn', (sp.segment_columns || []).map(x => x.column).join(', ') || '–', pv('segment_columns')],
      ['Cột số liệu', (sp.numeric_columns || []).join(', ') || '–', pv('numeric_columns')],
      ['Quy tắc', `${(sp.rules || []).length} quy tắc`, pv('rules')]
    ];
    box.innerHTML = `<div class="banner ${rec.valid ? 'ok' : 'err'} mb-3" title="DEC-SPEC-01">
      <b>Đặc tả chỉ đọc</b> · Nguồn: <span class="code">${esc(rec.source)}</span> (${esc(rec.source_version || '–')}) · ${rec.valid ? 'Hợp lệ' : 'Có lỗi'}
    </div>
    <table class="compact"><thead><tr><th scope="col">Trường</th><th scope="col">Giá trị</th><th scope="col">Nguồn</th></tr></thead><tbody>` +
      rowsSpec.map(([k, v, p]) => `<tr><td>${esc(k)}</td><td class="code wrap-cell">${esc(v)}</td><td>${p}</td></tr>`).join('') + `</tbody></table>`;
  }
}

/* Ma trận, 34 Tỉnh & Biểu đồ chuỗi thời gian */
async function loadHealthMatrix() {
  const days = document.getElementById('mxWindow')?.value || 7;
  S.mx = await api('/api/health-matrix?days=' + days + (OV_DOMAIN ? '&domain=' + encodeURIComponent(OV_DOMAIN) : ''));
  const { categories, rows } = S.mx;
  document.getElementById('mxHead').innerHTML = '<tr><th scope="col">Bảng</th><th scope="col">Tier</th>' + (categories || []).map(c => `<th scope="col">${esc(c.label)}</th>`).join('') + '</tr>';
  document.getElementById('mxBody').innerHTML = (rows || []).map(r => {
    const tds = (categories || []).map(c => {
      const cell = r.cells[c.id] || { status:'NONE' };
      const n = cell.status === 'FAIL' ? cell.fail : cell.status === 'WARN' ? cell.warn : null;
      const sel = (DD.table === r.table_name && DD.category === c.id) ? ' selected' : '';
      const attr = cell.status === 'NONE' ? '' : `role="button" tabindex="0" data-action="drill-cell" data-table="${esc(r.table_name)}" data-cat="${esc(c.id)}"`;
      return `<td class="cell ${cell.status}${sel}" ${attr} title="${esc(cell.hint || LBL[cell.status])}">${stHtml(cell.status, n)}</td>`;
    }).join('');
    return `<tr><td><b>${esc(r.table_name)}</b></td><td><span class="tag tier">T${r.tier}</span></td>${tds}</tr>`;
  }).join('');
}

async function loadUnitHeatmap(dayOverride=null) {
  const tbl = document.getElementById('unitTable').value;
  if (!tbl) {
    document.getElementById('unitDay').innerHTML = '';
    document.getElementById('unitGrid').textContent = 'Chưa có kiểm tra phân đoạn đang bật.';
    return;
  }
  const url = `/api/unit-heatmap?table=${encodeURIComponent(tbl)}` + (dayOverride ? `&day=${encodeURIComponent(dayOverride)}` : '');
  const data = await api(url);
  const daySel = document.getElementById('unitDay');
  if (daySel) daySel.innerHTML = (data.available_days || []).map(d => `<option value="${esc(d)}" ${d === data.day ? 'selected' : ''}>Kỳ ${fmtDate(d)}</option>`).join('');
  const gridEl = document.getElementById('unitGrid');
  if (!gridEl) return;
  gridEl.innerHTML = (data.units || []).map(u => {
    const pct = u.pct_diff != null ? `${u.pct_diff > 0 ? '+' : ''}${nfDec.format(u.pct_diff)}%` : '–';
    const z = u.score != null ? `z = ${nfDec.format(u.score)}` : '';
    return `<div role="button" tabindex="0" class="unit-tile u-${esc(u.status)}" data-action="load-l3-chart" data-mid="${esc(u.monitor_id)}" data-seg="${esc(u.segment_key)}">
      <div class="u-hd"><span>${esc(u.segment_key)}</span>${stHtml(u.status)}</div>
      <div class="u-val">${u.value == null ? 'Chưa có số đo' : nfInt.format(u.value) + ' dòng'}</div>
      <div class="u-diff">Lệch ${pct} · ${z}</div>
    </div>`;
  }).join('') || '<div class="muted">Chưa có dữ liệu phân đoạn cho bảng này.</div>';
}

async function loadTableDrilldown(table, category='', autoOpenFirst=false) {
  const days = document.getElementById('mxWindow')?.value || 7;
  const ttl = document.getElementById('ddTitle');
  if (ttl) ttl.textContent = `Kiểm tra của ${table}` + (category ? ` (${category})` : '');
  const rows = await api(`/api/table-drilldown?table=${encodeURIComponent(table)}&category=${encodeURIComponent(category || '')}&days=${days}`);
  const body = document.getElementById('ddBody');
  if (body) {
    body.innerHTML = rows.map(r => `
      <tr class="clickable" tabindex="0" data-action="load-l3-chart" data-mid="${esc(r.monitor_id)}" data-seg="${esc(r.segment_key || '')}">
        <td class="nowrap">${stHtml(r.worst, r.fail_cnt > 1 ? r.fail_cnt : null)}</td>
        <td><span class="code">${esc(r.monitor_id)}</span>${r.segment_key ? ` <span class="muted">[${esc(r.segment_key)}]</span>` : ''}</td>
        <td class="nowrap">${fmtDate(r.latest_day)}</td>
        <td class="num nowrap">${fmtMetricVal(r.latest_value, r.metric)}</td>
        <td class="num nowrap">${r.score != null ? nfDec.format(r.score) : '–'}</td>
      </tr>`).join('') || '<tr><td colspan="5" class="muted text-center">Không có dữ liệu đánh giá trong cửa sổ này.</td></tr>';
  }
  if (autoOpenFirst && rows.length) loadLevel3Chart(rows[0].monitor_id, rows[0].segment_key);
}

async function loadLevel3Chart(mid, seg='', targetBox='liveChartBox', targetMeta='liveChartMeta', targetTracker='trackerBar', targetTitle='c3Title', targetSub='c3Sub') {
  if (targetTitle && document.getElementById(targetTitle)) document.getElementById(targetTitle).textContent = `${mid}${seg ? ' [' + seg + ']' : ''}`;
  const target = document.getElementById(targetBox);
  if (!target) return;
  const version = (chartRequests.get(target) || 0) + 1;
  chartRequests.set(target,version);
  const pts = await api(`/api/series?monitor_id=${encodeURIComponent(mid)}&segment_key=${encodeURIComponent(seg)}`);
  const boxEl = document.getElementById(targetBox);
  if (boxEl !== target || chartRequests.get(target) !== version) return;
  if (!pts.length) { boxEl.innerHTML = '<p class="muted">Chưa có dữ liệu.</p>'; return; }
  const metric = pts[0].metric || (S.monitors.find(m => m.monitor_id === mid)?.metric) || '';
  const isRate = RATE_METRICS.has(metric);
  const isCount = COUNT_METRICS.has(metric);
  const fails = pts.filter(p => p.status === 'FAIL').length, warns = pts.filter(p => p.status === 'WARN').length;
  if (targetSub && document.getElementById(targetSub)) document.getElementById(targetSub).textContent = `${pts.length} kỳ gần nhất · Lỗi: ${fails} · Cảnh báo: ${warns}` + (isRate ? ' · Miền trục Y: [0% – 100%]' : '');
  if (targetTracker && document.getElementById(targetTracker)) {
    document.getElementById(targetTracker).innerHTML = pts.slice(-45).map(p =>
      `<div class="tr-cell ${esc(p.status)}" title="${fmtDate(p.observed_for)}: ${esc(LBL[p.status] || p.status)} (${fmtMetricVal(p.value, metric)})">${esc(GRID_SYM[p.status] || '')}</div>`
    ).join('');
  }
  const numPts = pts.filter(p => p.value != null);
  if (!numPts.length) { boxEl.innerHTML = '<p class="muted">Kiểm tra dạng so sánh snapshot.</p>'; return; }

  const clampLo = v => v == null ? null : (isRate ? Math.max(0, Math.min(1, v)) : isCount ? Math.max(0, v) : v);
  const clampHi = v => v == null ? null : (isRate ? Math.max(0, Math.min(1, v)) : v);
  const W = 680, H = 264, pL = 74, pR = 40, pT = 16, pB = 34;
  const vals = [];
  numPts.forEach(p => {
    vals.push(p.value);
    if (p.lo != null) vals.push(clampLo(p.lo));
    if (p.hi != null) vals.push(clampHi(p.hi));
  });
  let mn = Math.min(...vals), mx = Math.max(...vals);
  if (isRate) { mn = 0; mx = 1; }
  else if (isCount) { mn = 0; mx = mx <= 0 ? 10 : mx * 1.1; }
  else { if (mn === mx) { mn -= 1; mx += 1; } const sp = mx - mn; mn -= sp * 0.1; mx += sp * 0.1; }

  const x = i => pL + (pts.length === 1 ? 0.5 : i / (pts.length - 1)) * (W - pL - pR);
  const y = v => pT + (1 - (v - mn) / (mx - mn)) * (H - pT - pB);
  let band = '', line = '';
  pts.forEach((p,i) => {
    if (p.value == null) return;
    const prev = pts[i-1];
    const gap = prev && Date.parse(p.observed_for) - Date.parse(prev.observed_for) > 86400000;
    const join = prev && prev.value != null && !gap;
    line += `${join ? 'L' : 'M'}${x(i)},${y(p.value)} `;
    if (join && [p,prev].every(a => a.lo != null && a.hi != null)) {
      band += `<polygon points="${x(i-1)},${y(clampHi(prev.hi))} ${x(i)},${y(clampHi(p.hi))} ${x(i)},${y(clampLo(p.lo))} ${x(i-1)},${y(clampLo(prev.lo))}" fill="var(--chart-band)"/>`;
    }
  });
  const grid = [0, 0.25, 0.5, 0.75, 1].map(f => {
    const v = mn + f * (mx - mn), yy = y(v);
    return `<line x1="${pL}" y1="${yy}" x2="${W - pR}" y2="${yy}" stroke="var(--border-subtle)" stroke-dasharray="3,3"/>` +
           `<text x="${pL - 8}" y="${yy + 4}" text-anchor="end" fill="var(--text-secondary)" class="fs-label">${fmtMetricVal(v, metric)}</text>`;
  }).join('');
  const step = Math.max(1, Math.floor(pts.length / 5));
  const xLbl = pts.map((p, i) => {
    if (!(i % step === 0 || i === pts.length - 1)) return '';
    const anc = i === pts.length - 1 ? 'end' : (i === 0 ? 'start' : 'middle');
    return `<text x="${x(i).toFixed(1)}" y="${H - 10}" text-anchor="${anc}" fill="var(--text-secondary)" class="fs-label">${fmtDate(p.observed_for)}</text>`;
  }).join('');
  chartData.set(boxEl, {pts,metric});
  const dots = pts.map((p, i) => {
    if (p.value == null) return '';
    const cx = x(i), cy = y(p.value);
    if (p.status === 'WARN') {
      const tri = `${cx.toFixed(1)},${(cy - 6).toFixed(1)} ${(cx - 5.5).toFixed(1)},${(cy + 4.5).toFixed(1)} ${(cx + 5.5).toFixed(1)},${(cy + 4.5).toFixed(1)}`;
      return `<polygon class="chart-pt" data-pt-idx="${i}" points="${tri}" fill="var(--support-warning)" stroke="var(--text-on-warning)" stroke-width="0.9"/>`;
    }
    const fill = p.status === 'FAIL' ? 'var(--support-error)' : 'var(--interactive)';
    const r = p.status === 'FAIL' ? 5.2 : 2.5;
    return `<circle class="chart-pt" data-pt-idx="${i}" cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${r}" fill="${fill}"/>`;
  }).join('');
  boxEl.innerHTML = `<svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Biểu đồ chuỗi thời gian ${esc(mid)}">${grid}${band}<path fill="none" stroke="var(--interactive)" stroke-width="2" d="${line}"/>${dots}${xLbl}</svg>`;
  boxEl.innerHTML += `<details><summary>Bảng số đo · ${esc(metric)}</summary><div class="tbl-wrap"><table>
    <thead><tr><th>Kỳ</th><th>Giá trị</th><th>Dải kỳ vọng</th><th>Kết quả</th></tr></thead><tbody>
    ${pts.map(p => `<tr><td>${fmtDate(p.observed_for)}</td><td>${fmtMetricVal(p.value,metric)}</td>
    <td>${fmtMetricVal(p.lo,metric)} – ${fmtMetricVal(p.hi,metric)}</td><td>${stHtml(p.status)}</td></tr>`).join('')}</tbody></table></div></details>`;
  const last = pts.at(-1);
  if (targetMeta && document.getElementById(targetMeta)) document.getElementById(targetMeta).textContent = `Điểm cuối ${fmtDate(last.observed_for)}: ${fmtMetricVal(last.value, metric)} (${LBL[last.status] || last.status}) · ${last.detail || ''}`;
}

/* Lineage SVG (UX-10: tô đậm upstream/downstream khi chọn bảng, cỡ chữ >= 12px) */
function renderLinDomainFilter() {
  const sel = document.getElementById('linDomainFilter');
  if (!sel) return;
  sel.innerHTML = '<option value="">Tất cả lĩnh vực</option>' + (S.domains || []).map(d =>
    `<option value="${esc(d.domain_id)}" ${d.domain_id === LIN_DOMAIN ? 'selected' : ''}>${esc(d.label)} (${esc(DB_SHORT[d.db_type] || d.db_type)})</option>`
  ).join('');
}

function _lineageRelatedSet(target, edges) {
  const rel = new Set([target]);
  const upMap = new Map(), downMap = new Map();
  edges.forEach(e => {
    if (!upMap.has(e.to)) upMap.set(e.to, []);
    upMap.get(e.to).push(e.from);
    if (!downMap.has(e.from)) downMap.set(e.from, []);
    downMap.get(e.from).push(e.to);
  });
  const walk = (adj) => {
    const q = [target];
    while (q.length) {
      const cur = q.shift();
      (adj.get(cur) || []).forEach(nxt => { if (!rel.has(nxt)) { rel.add(nxt); q.push(nxt); } });
    }
  };
  walk(upMap);
  walk(downMap);
  return rel;
}

function renderLineage() {
  const { nodes, edges } = S.lineage || { nodes:[], edges:[] };
  const svgBox = document.getElementById('lineageSvgBox');
  if (!svgBox) return;
  document.getElementById('edgeList').innerHTML = edges.map(e =>
    `<li>${esc(e.from)} → <button type="button" class="btn ghost sm" data-action="lineage-pick" data-table="${esc(e.to)}">${esc(e.to)}</button></li>`).join('') || '<li>Chưa có quan hệ.</li>';
  if (!nodes || !nodes.length) { svgBox.innerHTML = '<div class="muted">Không có bảng nào trong lĩnh vực được chọn.</div>'; return; }
  const lt = document.getElementById('linTitle');
  if (lt) lt.textContent = `Đồ thị phụ thuộc theo tầng — ${nodes.length} bảng${LIN_SELECTED ? ' · Đang theo dõi: ' + LIN_SELECTED : ''}`;
  document.getElementById('linClearSelBtn')?.classList.toggle('hidden', !LIN_SELECTED);

  const byName = Object.fromEntries(nodes.map(n => [n.name, n]));
  const depth = {};
  function getD(name, seen=new Set()) {
    if (depth[name] !== undefined) return depth[name];
    if (seen.has(name)) return 0;
    seen.add(name);
    const n = byName[name];
    const validUp = (n?.upstream || []).filter(u => byName[u]);
    return depth[name] = validUp.length ? 1 + Math.max(...validUp.map(u => getD(u, seen))) : 0;
  }
  nodes.forEach(n => getD(n.name));
  const cols = {};
  nodes.forEach(n => { const d = depth[n.name]; (cols[d] = cols[d] || []).push(n); });
  Object.values(cols).forEach(arr => arr.sort((a, b) => (a.domain || '').localeCompare(b.domain || '') || a.name.localeCompare(b.name)));
  const maxCol = Math.max(...Object.keys(cols).map(Number));
  const colW = 248, nodeW = 216, nodeH = 84, gapY = 16, padX = 16, padTop = 38;
  const maxRows = Math.max(...Object.values(cols).map(a => a.length));
  const W = padX * 2 + maxCol * colW + nodeW;
  const H = Math.max(280, padTop + maxRows * (nodeH + gapY) + 12);
  const pos = {};
  const colHeaders = Object.keys(cols).map(Number).sort((a, b) => a - b).map(c => {
    const x = padX + c * colW;
    return `<text x="${x}" y="22" fill="var(--text-secondary)" font-weight="600" class="fs-label">Tầng ${c + 1} (${cols[c].length} bảng)</text>`;
  }).join('');
  Object.entries(cols).forEach(([c, list]) => {
    const x = padX + Number(c) * colW;
    const availH = H - padTop - 12;
    const blockH = list.length * nodeH + (list.length - 1) * gapY;
    const startY = padTop + Math.max(0, (availH - blockH) / 2);
    list.forEach((n, idx) => { pos[n.name] = { x, y: startY + idx * (nodeH + gapY) }; });
  });

  const relSet = LIN_SELECTED && byName[LIN_SELECTED] ? _lineageRelatedSet(LIN_SELECTED, edges) : null;
  const edgeSvg = edges.map(e => {
    const a = pos[e.from], b = pos[e.to];
    if (!a || !b) return '';
    const x1 = a.x + nodeW, y1 = a.y + nodeH / 2, x2 = b.x, y2 = b.y + nodeH / 2, mx = (x1 + x2) / 2;
    const cls = !relSet ? 'lin-edge' : (relSet.has(e.from) && relSet.has(e.to)) ? 'lin-edge highlight' : 'lin-edge dimmed';
    return `<path class="${cls}" d="M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}"/>`;
  }).join('');
  const nodeSvg = nodes.map(n => {
    const p = pos[n.name];
    const stroke = n.health === 'critical' ? 'var(--support-error)' : n.health === 'warning' ? 'var(--support-warning)' : 'var(--support-success)';
    const fill = n.health === 'critical' ? 'var(--bg-error)' : n.health === 'warning' ? 'var(--bg-warning)' : 'var(--layer-01)';
    const stSym = n.health === 'critical' ? '✕ Lỗi P1' : n.health === 'warning' ? '! Cảnh báo' : '✓ Đạt';
    const dbLbl = DB_SHORT[n.db_type] || n.db_type || 'SQLite';
    const cls = !relSet ? 'lin-node' : relSet.has(n.name) ? 'lin-node' : 'lin-node dimmed';
    const borderStroke = LIN_SELECTED === n.name ? 'var(--interactive)' : 'var(--border-subtle)';
    const borderW = LIN_SELECTED === n.name ? 2 : 1;
    return `<g class="${cls}" transform="translate(${p.x},${p.y})" data-action="lineage-pick" data-table="${esc(n.name)}">
      <rect width="${nodeW}" height="${nodeH}" rx="6" fill="${fill}" stroke="${borderStroke}" stroke-width="${borderW}"/>
      <rect x="0" y="0" width="5" height="${nodeH}" rx="2" fill="${stroke}"/>
      <text x="14" y="24" fill="var(--text-primary)" font-weight="600" class="fs-label">${esc(n.name)}</text>
      <text x="14" y="46" fill="var(--text-secondary)" class="fs-label">${esc(dbLbl)} · T${n.tier} · ${stSym}</text>
      <text x="14" y="68" fill="var(--text-secondary)" class="fs-label">${n.monitors} kiểm tra · ${nfInt.format(n.rows)} dòng${n.open_incidents ? ' · ' + n.open_incidents + ' gốc' : ''}</text>
    </g>`;
  }).join('');
  window._lineageBaseW = W;
  const svgW = LINEAGE_MODE === 'fit' ? '' : ` width="${Math.round(W * LINEAGE_ZOOM)}"`;
  const svgCls = LINEAGE_MODE === 'fit' ? 'lin-svg-fit' : '';
  svgBox.innerHTML = `<svg id="lineageSvg" class="${svgCls}"${svgW} viewBox="0 0 ${W} ${H}" role="img" aria-label="Sơ đồ phụ thuộc gồm ${nodes.length} bảng">${colHeaders}${edgeSvg}${nodeSvg}</svg>`;
}

function inspectTableFromLineage(name) {
  const n = (S.lineage?.nodes || []).find(x => x.name === name);
  if (!n) { jumpToGridTable(name); return; }
  const dbLbl = DB_SHORT[n.db_type] || n.db_type || 'SQLite';
  const relIncs = (S.incidents || []).filter(i => i.table_name === name).slice(0, 6);
  const incHtml = relIncs.map(i => `<div role="button" tabindex="0" class="banner clickable mb-2 ${i.status === CLOSED_STATUS ? 'ok' : i.priority === 'P1' ? 'err' : 'warn'}" data-action="open-inc-drawer" data-id="${i.id}"><span class="tag ${esc(i.priority)}">${esc(i.priority)}</span> #${i.id} · ${esc(incStatusText(i.status))} · ${fmtDate(i.last_anomaly_for)}</div>`).join('') || '<div class="muted">Không có sự cố ghi nhận trên bảng này.</div>';
  openDrawer(`SƠ ĐỒ PHỤ THUỘC · ${n.domain_label || n.domain}`, n.name,
    `<dl class="kv">
      <dt>Hệ CSDL</dt><dd><span class="db-pill">${esc(dbLbl)}</span></dd>
      <dt>Phân hạng / Hạn nạp</dt><dd>Tier ${n.tier} · ${esc(n.deadline || '–')}</dd>
      <dt>Chủ sở hữu</dt><dd>${esc(n.owner || '–')}</dd>
      <dt>Quy mô</dt><dd>${nfInt.format(n.rows || 0)} dòng · ${n.monitors} kiểm tra</dd>
      <dt>Sự cố gốc mở</dt><dd>${n.open_incidents || 0}</dd>
      <dt>Bảng nguồn</dt><dd class="code">${esc((n.upstream || []).join(', ') || '(bảng gốc)')}</dd>
    </dl>
    <h3 class="sub-h3-sp">Sự cố gần đây</h3>${incHtml}`,
    `<button type="button" class="btn primary" data-action="jump-grid-from-drawer" data-table="${esc(name)}">Mở trên lưới theo ngày</button>`);
}

async function jumpToGridTable(name, day='') {
  OV_DOMAIN = '';
  EXP_FILTER_KEY = '';
  EXP_TABLE = name;
  EXP_FACET = 'all';
  document.querySelectorAll('#expFacets .exp-facet').forEach(b => b.classList.toggle('active', b.dataset.facet === 'all'));
  navTo('grid');
  const gRow = (S.gridAllRows || []).find(r => r.table_name === name);
  const ds = S.grid?.days || [];
  let pickDay = '';
  if (gRow && ds.length) {
    pickDay = [...ds].reverse().find(d => ['FAIL','WARN'].includes((gRow.cells[d] || {}).status))
      || [...ds].reverse().find(d => (gRow.cells[d] || {}).status && gRow.cells[d].status !== 'NONE')
      || ds[ds.length - 1];
  }
  if (!day && currentPage() === 'grid' && AF_SEL.table === name && ds.includes(AF_SEL.day)) day = AF_SEL.day;
  if (day && !ds.includes(day)) {
    document.getElementById('afGridBox').innerHTML = '<p>Kỳ ngoài cửa sổ hiển thị. Mở lại lưới để chọn kỳ khác.</p><button type="button" class="btn secondary" data-action="clear-grid-filter">Mở lại lưới</button>';
    await selectGridCell(name,day);
    document.getElementById('afInspSub').prepend('Kỳ ngoài lưới · ');
    document.getElementById('afInspTitle').focus();
    return;
  }
  AF_SEL = { table: name, day: day || pickDay };
  await loadAfGrid(true);
}

/* BẢNG & TIER (POL-08, POL-09, POL-10) */
function renderTables() {
  document.getElementById('tablesBody').innerHTML = (S.tables || []).map(t => {
    const revTag = t.tier_review_due ? ` <span class="tag warn" title="${esc(t.tier_review_reason || 'Đến hạn đánh giá lại Tier')}">Cần đánh giá lại Tier</span>` : '';
    return `<tr>
      <td><b>${esc(t.table_name)}</b>${revTag}</td>
      <td class="num">${t.tier_score ?? 0}</td>
      <td><span class="tag tier">T${t.auto_tier ?? t.computed_tier}</span></td>
      <td><span class="tag tier">T${t.effective_tier ?? t.computed_tier}</span></td>
      <td class="wrap-cell">${esc(t.tier_reason || '–')}</td>
      <td class="nowrap">${esc(t.owner || '–')}</td>
      <td class="wrap-cell">${esc((t.upstream || '–').replace(/\|/g, ', '))}</td>
      <td class="nowrap">${esc(t.deadline || '–')}</td>
      <td class="nowrap">
        <button type="button" class="btn ghost sm" data-action="open-table-drawer" data-table="${esc(t.table_name)}">Sửa</button>
        <button type="button" class="btn ghost sm" data-action="jump-grid-table" data-table="${esc(t.table_name)}">Lưới</button>
      </td>
    </tr>`;
  }).join('');
}

function openTableDrawer(tableName=null) {
  const t = tableName ? (S.tables || []).find(x => x.table_name === tableName) : null;
  const isEdit = !!t;
  const rub = (S.policy && S.policy.tier_rubric) || {};
  const rubHint = k => Object.entries(rub[k] || {}).map(([pt, txt]) => `${pt}: ${txt}`).join(' · ');
  const th = (S.policy && S.policy.tier_thresholds) || {};
  const t1Min = th['1'], t2Min = th['2'], t3Min = th['3'];
  const tierHint = (t1Min != null && t2Min != null && t3Min != null)
    ? `≥${t1Min} T1, ${t2Min}–${t1Min - 1} T2, ${t3Min}–${t2Min - 1} T3, <${t3Min} T4`
    : 'theo tier_thresholds trong policy.json';
  const body = `
    <div class="field"><label>Tên bảng <span class="req">*</span><input id="t_name" type="text" value="${esc(t ? t.table_name : '')}" ${isEdit ? 'readonly' : ''}></label></div>
    <div class="grid2">
      <div class="field"><label>Chủ sở hữu<input id="t_owner" type="text" value="${esc(t ? t.owner : '')}"></label></div>
      <div class="field"><label>Hạn nạp (HH:MM)<input id="t_dl" type="text" value="${esc(t ? t.deadline : '')}"></label></div>
    </div>
    <div class="field"><label>Bảng nguồn (ngăn cách |)<input id="t_up" type="text" value="${esc(t ? t.upstream : '')}"></label></div>
    <div class="grid2">
      <div class="field"><label>Cơ quan quản lý<select id="t_reg"><option value="0" ${!t || !t.regulator ? 'selected' : ''}>Không</option><option value="1" ${t && t.regulator ? 'selected' : ''}>Có (Tier 1)</option></select></label></div>
      <div class="field"><label>Dữ liệu cốt lõi<select id="t_core"><option value="0" ${!t || !t.core ? 'selected' : ''}>Không</option><option value="1" ${t && t.core ? 'selected' : ''}>Có (Tier 1)</option></select></label></div>
    </div>
    <div class="muted fs-label mb-3">5 tiêu chí tính điểm Tier (${esc(tierHint)}). Số bảng hạ nguồn tự tính từ lineage.</div>
    <div class="grid2">
      <div class="field"><label title="${esc(rubHint('c_downstream_user'))}">Người dùng hạ nguồn (0–3)<input id="t_c1" type="number" min="0" max="3" value="${t ? (t.c_downstream_user || 0) : 0}"><span class="muted fs-label">${esc(rubHint('c_downstream_user'))}</span></label></div>
      <div class="field"><label title="${esc(rubHint('c_data_type'))}">Loại dữ liệu (0–3)<input id="t_c2" type="number" min="0" max="3" value="${t ? (t.c_data_type || 0) : 0}"><span class="muted fs-label">${esc(rubHint('c_data_type'))}</span></label></div>
      <div class="field"><label title="${esc(rubHint('c_deadline'))}">Độ gấp hạn nạp (0–3)<input id="t_c3" type="number" min="0" max="3" value="${t ? (t.c_deadline || 0) : 0}"><span class="muted fs-label">${esc(rubHint('c_deadline'))}</span></label></div>
      <div class="field"><label title="${esc(rubHint('c_downstream_count'))}">Số bảng hạ nguồn (tự tính từ lineage)<input id="t_c4" type="number" readonly value="${t ? (t.c_downstream_count || 0) : 0}"><span class="muted fs-label">${t ? `Đang có ${t.downstream_tables_count ?? 0} bảng phía sau` : 'Tự tính khi lưu'}</span></label></div>
      <div class="field"><label title="${esc(rubHint('c_usage'))}">Tần suất sử dụng (0–3)<input id="t_c5" type="number" min="0" max="3" value="${t ? (t.c_usage || 0) : 0}"><span class="muted fs-label">${esc(rubHint('c_usage'))}</span></label></div>
      <div class="field"><label>Ghi đè Tier<input id="t_ovr" type="text" placeholder="Trống = tự tính" value="${esc(t ? t.tier_override : '')}"></label></div>
    </div>
    <div class="field"><label>Lý do ghi đè Tier (bắt buộc khi đặt Ghi đè Tier)<input id="t_ovr_reason" type="text" placeholder="Nêu rõ lý do ghi đè Tier" value="${esc(t ? (t.tier_override_reason || '') : '')}"></label></div>
    ${isEdit && t.tier_confirmed_at ? `<div class="muted fs-label mb-3">Xác nhận Tier gần nhất: <b>${esc(t.tier_confirmed_by || '–')}</b> lúc ${fmtDateTime(t.tier_confirmed_at)}</div>` : ''}
    ${isEdit ? `<div class="toolbar mt-3">
      <button type="button" class="btn secondary sm" data-action="confirm-tier" data-table="${esc(t.table_name)}">Xác nhận Tier</button>
      <button type="button" class="btn secondary sm" data-action="suggest-monitors" data-table="${esc(t.table_name)}" data-tier="${t.effective_tier ?? t.computed_tier}">Gợi ý bộ kiểm tra theo Tier</button>
    </div>` : ''}
  `;
  const foot = (isEdit ? `<button type="button" class="btn danger" data-action="del-table" data-table="${esc(t.table_name)}">Xóa bảng</button>` : `<button type="button" class="btn secondary" data-action="close-drawer">Hủy</button>`) +
    `<button type="button" class="btn primary" data-action="save-table">Lưu cấu hình bảng</button>`;
  openDrawer('Bảng dữ liệu', isEdit ? t.table_name : 'Thêm bảng mới', body, foot);
}

/* KIỂM TRA THEO BẢNG (UX-05: gom nhóm thu gọn theo bảng, không bóp cột) */
function populateMonFilters() {
  const sel = document.getElementById('monTblFilter');
  if (!sel) return;
  const prev = sel.value;
  const tbls = [...new Set((S.monitors || []).map(m => m.table_name))].sort();
  sel.innerHTML = '<option value="">Tất cả bảng</option>' + tbls.map(t => `<option value="${esc(t)}">${esc(t)}</option>`).join('');
  if (prev) sel.value = prev;
}

function renderMonitors() {
  const tf = document.getElementById('monTblFilter')?.value || '';
  const mf = document.getElementById('monMethodFilter')?.value || '';
  const q = (document.getElementById('monSearch')?.value || '').toLowerCase();
  const rows = (S.monitors || []).filter(m =>
    (!tf || m.table_name === tf) &&
    (!mf || m.method === mf) &&
    (!q || `${m.monitor_id} ${m.met_id} ${m.alert_codes} ${m.metric} ${m.column_name} ${m.table_name}`.toLowerCase().includes(q))
  );
  const heroSub = document.getElementById('monHeroSub');
  const metCnt = new Set((S.monitors || []).map(m => m.met_id).filter(Boolean)).size;
  if (heroSub) heroSub.textContent = `Quản lý ${S.monitors.length} kiểm tra (phủ ${metCnt} nhóm chỉ số) gom theo từng bảng, kèm trạng thái Đang học / Đang cảnh báo và số báo nhầm.`;
  document.getElementById('monCountSub').textContent = `Hiển thị ${rows.length} / ${S.monitors.length} kiểm tra`;

  const byTable = new Map();
  rows.forEach(m => {
    if (!byTable.has(m.table_name)) byTable.set(m.table_name, []);
    byTable.get(m.table_name).push(m);
  });
  const tblList = [...byTable.keys()].sort();
  if (!MON_GROUPS_INITIALIZED && tblList.length) {
    EXPANDED_MON_GROUPS.add(tblList[0]);
    MON_GROUPS_INITIALIZED = true;
  }

  const box = document.getElementById('monsGroupedBox');
  if (!box) return;
  if (!tblList.length) { box.innerHTML = '<div class="tile-bd muted text-center">Không có kiểm tra nào phù hợp bộ lọc.</div>'; return; }

  box.innerHTML = tblList.map(tbl => {
    const list = byTable.get(tbl);
    const open = Boolean(tf || q) || EXPANDED_MON_GROUPS.has(tbl);
    const enabledN = list.filter(x => x.enabled).length;
    const shadowN = list.filter(x => (S.monStates[x.monitor_id]?.mode || 'ACTIVE') === 'SHADOW').length;
    const tblHtml = open ? `<div class="mon-group-body tbl-wrap"><table class="compact">
      <thead><tr>
        <th scope="col" class="nowrap">Bật</th>
        <th scope="col">Mã kiểm tra</th>
        <th scope="col">Cột / Chỉ số</th>
        <th scope="col" class="nowrap">Phương pháp</th>
        <th scope="col" class="nowrap">Mùa vụ</th>
        <th scope="col" class="nowrap">Trạng thái học</th>
        <th scope="col" class="nowrap">Mức độ</th>
        <th scope="col" class="nowrap">Mã chuẩn</th>
        <th scope="col" class="nowrap">Sửa</th>
      </tr></thead><tbody>` + list.map(m => {
        const st = (S.monStates && S.monStates[m.monitor_id]) || { mode:'ACTIVE', learned_points:0, false_alarms_in_window:0 };
        const seasLbl = m.seasonality === 'dow' ? 'Theo thứ' : m.seasonality === 'how' ? 'Theo giờ/tuần' : 'Không';
        return `<tr>
          <td><input type="checkbox" ${m.enabled ? 'checked' : ''} data-change-action="toggle-mon" data-mid="${esc(m.monitor_id)}" aria-label="Bật tắt ${esc(m.monitor_id)}"></td>
          <td class="code"><b>${esc(m.monitor_id)}</b></td>
          <td><div>${esc(m.metric)}</div>${m.column_name ? `<div class="muted fs-label">Cột: ${esc(m.column_name)}</div>` : ''}</td>
          <td class="nowrap"><span class="tag role">${esc(m.method)}</span></td>
          <td class="nowrap">${esc(seasLbl)}</td>
          <td class="nowrap"><div>${stHtml(st.mode)}</div><div class="muted fs-label">${st.learned_points} điểm · Báo nhầm: ${st.false_alarms_in_window}</div></td>
          <td class="nowrap">${esc(m.severity)}</td>
          <td class="muted fs-label nowrap" title="Mã MET / Mã cảnh báo">${esc(m.met_id || '–')}${m.alert_codes ? ' · ' + esc(m.alert_codes) : ''}</td>
          <td class="nowrap"><button type="button" class="btn ghost sm" data-action="open-mon-drawer" data-mid="${esc(m.monitor_id)}">Sửa</button></td>
        </tr>`;
      }).join('') + `</tbody></table></div>` : '';
    return `<div class="mon-group">
      <button type="button" class="mon-group-hd" data-action="toggle-mon-group" data-table="${esc(tbl)}">
        <span class="row-inline"><span>${open ? '▾' : '▸'}</span><b>${esc(tbl)}</b><span class="tag role">${list.length} kiểm tra</span></span>
        <span class="row-inline"><span class="tag ok">Đang bật: ${enabledN}</span>${shadowN ? `<span class="tag warn">Đang học: ${shadowN}</span>` : ''}</span>
      </button>${tblHtml}
    </div>`;
  }).join('');
}

function renderMonParamFields(vals=null) {
  const method = document.getElementById('m_method')?.value;
  const schema = (S.monSchema && S.monSchema[method]) || {};
  let cur = vals;
  if (!cur) { try { cur = JSON.parse(document.getElementById('m_params').value || '{}'); } catch { cur = {}; } }
  const box = document.getElementById('m_param_fields');
  if (!box) return;
  const entries = Object.entries(schema);
  if (!entries.length) { box.innerHTML = ''; return; }
  box.innerHTML = `<div class="muted fs-label mt-3 mb-2">Tham số cho phương pháp ${esc(method)}</div>` +
    entries.map(([k, spec]) => {
      const v = cur[k];
      if (spec.type === 'bool') return `<div class="field"><label class="chk-inline"><input type="checkbox" data-mpk="${esc(k)}" data-mpt="bool" ${v ? 'checked' : ''}> ${esc(spec.label)} (${esc(k)})</label></div>`;
      if (spec.type === 'enum') {
        const opts = (spec.required ? [] : ['']).concat(spec.choices);
        return `<div class="field"><label>${esc(spec.label)} (${esc(k)})<select data-mpk="${esc(k)}" data-mpt="enum">${opts.map(c => `<option value="${esc(c)}" ${v === c ? 'selected' : ''}>${esc(c || '— Mặc định —')}</option>`).join('')}</select></label></div>`;
      }
      if (spec.type === 'int_list') return `<div class="field"><label>${esc(spec.label)} (${esc(k)})<input type="text" data-mpk="${esc(k)}" data-mpt="int_list" value="${esc(Array.isArray(v) ? v.join(',') : '')}"></label></div>`;
      return `<div class="field"><label>${esc(spec.label)} (${esc(k)})${spec.required ? ' *' : ''}<input type="${spec.type === 'str' ? 'text' : 'number'}" step="${spec.type === 'int' ? '1' : 'any'}" data-mpk="${esc(k)}" data-mpt="${esc(spec.type)}" value="${esc(v ?? '')}"></label></div>`;
    }).join('');
}

function openMonDrawer(mid=null) {
  const m = mid ? (S.monitors || []).find(x => x.monitor_id === mid) : null;
  const isEdit = !!m;
  const p = m ? JSON.parse(m.params_json || '{}') : {};
  const methods = ['MAD','HOLT_WINTERS','STL','CUSUM','PSI','ETA','DAYS_LEFT','RULE','STATE_DIFF'];
  const body = `
    <div class="field"><label>Mã kiểm tra <span class="req">*</span><input id="m_id" type="text" class="code" value="${esc(m ? m.monitor_id : '')}"></label></div>
    <div class="grid2">
      <div class="field"><label>Bảng <span class="req">*</span><input id="m_tbl" type="text" value="${esc(m ? m.table_name : '')}"></label></div>
      <div class="field"><label>Cột<input id="m_col" type="text" value="${esc(m ? m.column_name : '')}"></label></div>
      <div class="field"><label>Chỉ số (metric) <span class="req">*</span><input id="m_metric" type="text" value="${esc(m ? m.metric : '')}"></label></div>
      <div class="field"><label>Phân đoạn (segment)<input id="m_seg" type="text" value="${esc(m ? m.segment_key : '')}"></label></div>
      <div class="field"><label>Phương pháp<select id="m_method" data-change-action="mon-method-change">${methods.map(x => `<option ${m && m.method === x ? 'selected' : ''}>${x}</option>`).join('')}</select></label></div>
      <div class="field"><label>Mùa vụ<select id="m_season"><option value="dow" ${!m || m.seasonality === 'dow' ? 'selected' : ''}>Theo thứ (dow)</option><option value="how" ${m && m.seasonality === 'how' ? 'selected' : ''}>Theo giờ/tuần (how)</option><option value="none" ${m && m.seasonality === 'none' ? 'selected' : ''}>Không (none)</option></select></label></div>
      <div class="field"><label>Mức độ nghiêm trọng<select id="m_sev">${['Rất cao','Cao','Trung bình','Thấp'].map(x => `<option ${m && m.severity === x ? 'selected' : ''}>${x}</option>`).join('')}</select></label></div>
      <div class="field"><label>Tier áp dụng<input id="m_tiers" type="text" value="${esc(m ? m.tiers : '1|2')}"></label></div>
      <div class="field"><label>Mã cảnh báo<input id="m_acodes" type="text" value="${esc(m ? m.alert_codes : '')}"></label></div>
      <div class="field"><label>Số kỳ liên tiếp<input id="m_consec" type="number" step="1" value="${esc(m ? m.consecutive_n : '')}"></label></div>
    </div>
    <input type="hidden" id="m_met" value="${esc(m ? m.met_id : '')}">
    <div id="m_param_fields"></div>
    <details class="mt-3"><summary class="muted fs-label">Chế độ nâng cao (JSON)</summary><textarea id="m_params" class="code mt-2" rows="4">${esc(JSON.stringify(p, null, 2))}</textarea></details>
  `;
  const foot = (isEdit ? `<button type="button" class="btn danger" data-action="del-mon" data-mid="${esc(m.monitor_id)}">Xóa kiểm tra</button>` : `<button type="button" class="btn secondary" data-action="close-drawer">Hủy</button>`) +
    `<button type="button" class="btn primary" data-action="save-mon">Lưu kiểm tra</button>`;
  openDrawer('Kiểm tra chất lượng', isEdit ? m.monitor_id : 'Thêm kiểm tra mới', body, foot);
  renderMonParamFields(p);
}

/* NGƯỠNG CẢNH BÁO (UX-06: ô số riêng cho từng khóa con + 1 nút Lưu chung kèm xem trước diff) */
const SUB_LABELS = {
  '1':'Tier 1', '2':'Tier 2', '3':'Tier 3', '4':'Tier 4',
  FAIL:'Số kỳ FAIL', WARN:'Số kỳ WARN', k:'Hệ số k', h:'Ngưỡng h', clip:'Giới hạn ±z',
  window_days:'Cửa sổ (ngày)', warn:'Ngưỡng cảnh báo', fail:'Ngưỡng lỗi',
  merge_below:'Gộp nhóm nhỏ', ref_points:'Số kỳ tham chiếu', alpha:'Alpha', beta:'Beta', gamma:'Gamma',
  cv_trigger:'Ngưỡng CV', deadline_day_offset:'Độ trễ ngày', season_len:'Chu kỳ (ngày)', seasonal:'Kiểu mùa vụ',
  false_alarms:'Số báo nhầm', window:'Cửa sổ (kỳ)', P1:'P1 (phút)', P2:'P2 (phút)', P3:'P3 (phút)', P4:'P4 (phút)'
};

function _renderDefaultEditorCell(k, val) {
  if (val === null) {
    return `<input type="text" data-def-key="${esc(k)}" data-def-type="nullable" placeholder="Trống (Chờ xác nhận)" value="">`;
  }
  if (typeof val === 'number') {
    return `<input type="number" step="any" data-def-key="${esc(k)}" data-def-type="number" value="${esc(val)}">`;
  }
  if (typeof val === 'boolean') {
    return `<select data-def-key="${esc(k)}" data-def-type="bool"><option value="true" ${val ? 'selected' : ''}>Bật (true)</option><option value="false" ${!val ? 'selected' : ''}>Tắt (false)</option></select>`;
  }
  if (typeof val === 'string') {
    return `<input type="text" data-def-key="${esc(k)}" data-def-type="string" value="${esc(val)}">`;
  }
  if (val && typeof val === 'object' && !Array.isArray(val)) {
    const items = Object.entries(val).map(([sk, sv]) => {
      const lbl = SUB_LABELS[sk] || sk;
      if (typeof sv === 'boolean') {
        return `<div class="dec-subitem"><span>${esc(lbl)}</span><select data-def-obj="${esc(k)}" data-def-sub="${esc(sk)}" data-def-subtype="bool"><option value="true" ${sv ? 'selected' : ''}>Bật</option><option value="false" ${!sv ? 'selected' : ''}>Tắt</option></select></div>`;
      }
      if (typeof sv === 'number') {
        return `<div class="dec-subitem"><span>${esc(lbl)}</span><input type="number" step="any" data-def-obj="${esc(k)}" data-def-sub="${esc(sk)}" data-def-subtype="number" value="${esc(sv)}"></div>`;
      }
      if (Array.isArray(sv)) {
        return `<div class="dec-subitem"><span>${esc(lbl)}</span><input type="text" data-def-obj="${esc(k)}" data-def-sub="${esc(sk)}" data-def-subtype="numlist" value="${esc(sv.join(', '))}"></div>`;
      }
      return `<div class="dec-subitem"><span>${esc(lbl)}</span><input type="text" data-def-obj="${esc(k)}" data-def-sub="${esc(sk)}" data-def-subtype="string" value="${esc(sv ?? '')}"></div>`;
    }).join('');
    return `<div class="dec-subgrid">${items}</div>`;
  }
  return `<input type="text" class="code" data-def-key="${esc(k)}" data-def-type="json" value="${esc(JSON.stringify(val))}">`;
}

function _collectModifiedDefaults() {
  const changes = [];
  const orig = S.defaults || {};
  const keys = Object.keys(orig).filter(k => !k.startsWith('_') && k !== 'priority' && k !== 'segment_sets' && k !== 'llm_config');
  for (const k of keys) {
    const oldVal = orig[k];
    const scalarEl = document.querySelector(`[data-def-key="${CSS.escape(k)}"]`);
    let newVal = oldVal;
    if (scalarEl) {
      const t = scalarEl.dataset.defType;
      const raw = scalarEl.value.trim();
      if (t === 'nullable') newVal = raw === '' ? null : (Number.isNaN(Number(raw)) ? raw : Number(raw));
      else if (t === 'number') newVal = Number(raw);
      else if (t === 'bool') newVal = raw === 'true';
      else if (t === 'json') newVal = JSON.parse(raw);
      else newVal = raw;
    } else if (oldVal && typeof oldVal === 'object' && !Array.isArray(oldVal)) {
      const obj = {};
      document.querySelectorAll(`[data-def-obj="${CSS.escape(k)}"]`).forEach(el => {
        const sk = el.dataset.defSub, st = el.dataset.defSubtype, raw = el.value.trim();
        if (st === 'bool') obj[sk] = raw === 'true';
        else if (st === 'number') obj[sk] = Number(raw);
        else if (st === 'numlist') obj[sk] = raw.split(',').map(x => Number(x.trim())).filter(x => !Number.isNaN(x));
        else obj[sk] = raw;
      });
      if (Object.keys(obj).length) newVal = obj;
    }
    if (JSON.stringify(newVal) !== JSON.stringify(oldVal)) changes.push({ key:k, before:oldVal, after:newVal });
  }
  return changes;
}

function renderDefaults() {
  const diffs = S.defDiff || [];
  document.getElementById('decDiffBanner').innerHTML = diffs.length ? `<div class="banner warn">
    <b>Cảnh báo lệch cấu hình giữa môi trường cục bộ và cấu hình gốc:</b>
    ${diffs.map(d => `<div class="code mt-2">• ${esc(d.dec_id)} (${esc(d.key)}): hiện tại = ${esc(JSON.stringify(d.live_lab_value))} · gốc = ${esc(JSON.stringify(d.dq_ew_value))} — ${esc(d.note)}</div>`).join('')}
  </div>` : '';
  const keys = Object.keys(S.defaults || {}).filter(k => !k.startsWith('_') && k !== 'priority' && k !== 'segment_sets' && k !== 'llm_config');
  const meta = S.decMeta || {};
  document.getElementById('defBody').innerHTML = keys.map(k => {
    const m = meta[k] || { dec_id:'–', description:'', source:'Tự đặt', range_text:'Chưa xác định' };
    return `<tr>
      <td><div><b>${esc(m.description || k)}</b></div><div class="muted fs-label">${esc(k)}</div></td>
      <td class="nowrap"><span class="tag role">${esc(m.source)}</span></td>
      <td class="nowrap fs-label">${esc(m.range_text || 'Chưa xác định')}</td>
      <td>${_renderDefaultEditorCell(k, S.defaults[k])}</td>
      <td class="code muted nowrap" title="Mã quyết định kỹ thuật">${esc(m.dec_id)}</td>
    </tr>`;
  }).join('');
  const segs = S.defaults.segment_sets || {};
  document.getElementById('segmentEditor').innerHTML = `<table class="compact"><thead><tr><th scope="col">Tên tập</th><th scope="col">Danh sách giá trị (mỗi dòng một mục)</th></tr></thead><tbody>` +
    Object.entries(segs).map(([sn, arr]) => `<tr><td class="code"><b>${esc(sn)}</b> (${arr.length})</td><td><textarea data-seg-name="${esc(sn)}" rows="5">${esc(arr.join('\n'))}</textarea></td></tr>`).join('') + `</tbody></table>`;
}

// D07. Trình so sánh cục bộ, không ghi policy khi chưa có phiên bản và quyền.
function policyFields(obj, path=[]) {
  if (obj !== null && typeof obj === 'object') return Object.entries(obj)
    .flatMap(([key, value]) => policyFields(value, [...path,key]));
  return [{key:path.join(' / '), value:obj}];
}
function previewPolicy(key, proposed) {
  const current = policyFields(S.policy[key]);
  const fields = proposed ? policyFields(proposed) : current;
  const description = S.policyMeta[key]?.description || key;
  const names = {max_attempts:'Số lượt gửi tối đa',fallback_channel:'Kênh dự phòng',interval_days:'Chu kỳ đánh giá (ngày)'};
  const rows = fields.map(({key:path,value},i) => {
    const before = current[i]?.value;
    const name = names[path] || path || description;
    const text = before == null ? 'Chưa xác định' : String(before);
    const input = proposed || value == null ? esc(value ?? 'Chờ quyết định') :
      typeof value === 'boolean' ? `<select data-proposal><option>${value}</option><option>${!value}</option></select>` :
      `<input data-proposal type="${typeof value === 'number' ? 'number' : 'text'}" value="${esc(value)}">`;
    return `<div class="policy-pair"><div>${esc(name)}<small>Hiện tại · ${esc(text)}</small></div>
      <label>Đề xuất ${input}</label></div>`;
  }).join('');
  openDrawer('Chính sách · Xem trước',description,
    `<div class="banner warn">Chưa có phiên bản hiệu lực, số đối tượng ảnh hưởng hoặc quyền phê duyệt. Chỉ mô phỏng trên trình duyệt.</div>
    ${rows || 'Chưa có giá trị để so sánh.'}
    <label class="field">Lý do đề xuất<textarea rows="2"></textarea></label>
    <button type="button" class="btn ghost" data-action="policy-audit">Xem nhật ký →</button>`,
    '<button type="button" class="btn secondary" data-action="close-drawer">Đóng</button><button type="button" class="btn primary" disabled>Lưu nháp · Chờ API</button>');
}


function renderPolicy() {
  const pol = S.policy || {};
  const meta = S.policyMeta || {};
  const pri = pol.priority || S.defaults.priority || {};
  const pOpts = ['P1','P2','P3','P4'];
  const priEl = document.getElementById('priorityEditor');
  if (priEl) {
    priEl.innerHTML = `<table class="compact"><thead><tr><th scope="col">Mức độ</th><th scope="col">T1</th><th scope="col">T2</th><th scope="col">T3</th><th scope="col">T4</th></tr></thead><tbody>` +
      Object.keys(pri).map(sv => `<tr><td><b>${esc(sv)}</b></td>` + [0, 1, 2, 3].map(ti => `<td><select aria-label="${esc(sv)} · Tier ${ti+1}" data-pri-sev="${esc(sv)}" data-pri-ti="${ti}">${pOpts.map(p => `<option ${pri[sv][ti] === p ? 'selected' : ''}>${p}</option>`).join('')}</select></td>`).join('') + `</tr>`).join('') + `</tbody></table>`;
  }
  const bodyEl = document.getElementById('polBody');
  if (!bodyEl) return;
  bodyEl.innerHTML = Object.keys(pol).filter(k => !k.startsWith('_') && k !== 'priority').map(k => {
    const m = meta[k] || { ref:'–', description:k, source:'Tự đặt', status:'', applied_in:'' };
    return `<div class="policy-rule"><div><b>${esc(m.description || k)}</b>
      <small>${esc(m.ref || '')} · ${esc(m.source || 'Chưa xác định')} · ${esc(m.status || '')}</small></div>
      <span class="code">${esc(k)}</span>
      <button type="button" class="btn secondary sm" data-action="preview-policy" data-key="${esc(k)}">Xem trước</button></div>`;
  }).join('') || 'Chưa tải được chính sách.';
}

function previewAndSaveDefaults() {
  let changes;
  try { changes = _collectModifiedDefaults(); }
  catch (e) { toast('Giá trị tham số không hợp lệ: ' + e.message, 'err'); return; }
  if (!changes.length) { toast('Chưa có tham số nào thay đổi.', 'info'); return; }
  window._pendingDefChanges = changes;
  const rows = changes.map(c => `<tr><td class="code">${esc(c.key)}</td><td class="code wrap-cell">${esc(JSON.stringify(c.before))}</td><td class="code wrap-cell"><b>${esc(JSON.stringify(c.after))}</b></td></tr>`).join('');
  openDrawer('XEM TRƯỚC THAY ĐỔI', `Lưu ${changes.length} ngưỡng cảnh báo`,
    `<table class="compact"><thead><tr><th>Tham số</th><th>Trước</th><th>Sau</th></tr></thead><tbody>${rows}</tbody></table>`,
    `<button type="button" class="btn secondary" data-action="close-drawer">Hủy</button><button type="button" class="btn primary" data-action="commit-defaults">Xác nhận lưu (${changes.length})</button>`);
}

/* LỊCH, BẢO TRÌ, KÊNH, KẾT NỐI, NGUỒN, LAB */
function renderSched() {
  document.getElementById('mwBody').innerHTML = (S.maint || []).map(m => `<tr>
    <td class="nowrap">${fmtDate(m.start_date)}</td><td class="nowrap">${fmtDate(m.end_date)}</td>
    <td>${esc(m.table_name)}</td><td>${esc(m.reason)}</td>
    <td class="nowrap"><button type="button" class="btn ghost sm" data-action="del-maint" data-id="${m.id}">Xóa</button></td>
  </tr>`).join('') || '<tr><td colspan="5" class="muted text-center">Chưa có cửa sổ bảo trì nào.</td></tr>';
  document.getElementById('holBody').innerHTML = (S.holidays || []).map(h => `<tr>
    <td class="nowrap">${fmtDate(h.date)}</td><td>${esc(h.label)}</td>
    <td class="nowrap"><button type="button" class="btn ghost sm" data-action="del-hol" data-date="${esc(h.date)}">Xóa</button></td>
  </tr>`).join('');
  document.getElementById('schBody').innerHTML = (S.schedules || []).map(s => `<tr>
    <td><b>${esc(s.job_name)}</b></td><td class="nowrap">${esc(s.schedule_type)}</td>
    <td><input id="sch_${esc(s.job_name)}" type="text" value="${esc(s.run_time)}" class="w-90"></td>
    <td class="nowrap"><button type="button" class="btn secondary sm" data-action="save-sched" data-job="${esc(s.job_name)}">Lưu</button></td>
  </tr>`).join('');
}

function renderChannels() {
  document.getElementById('chBody').innerHTML = (S.channels || []).map(c => `<tr>
    <td><span class="tag ${esc(c.priority)}">${esc(c.priority)}</span></td>
    <td class="nowrap"><span class="tag role">${esc(c.channel_type)}</span></td>
    <td class="nowrap">${esc(c.owner_pattern)}</td>
    <td class="wrap-cell">${esc(c.target)}</td>
    <td class="code nowrap">${esc(c.secret_env_var || '–')}</td>
    <td class="num nowrap">${nfInt.format(c.dedup_minutes)} phút</td>
    <td class="nowrap"><button type="button" class="btn ghost sm" data-action="del-channel" data-id="${c.id}">Xóa</button></td>
  </tr>`).join('') || '<tr><td colspan="7" class="muted text-center">Chưa có kênh thông báo nào.</td></tr>';
}

function renderDomainCards() {
  const box = document.getElementById('domainCardsBox');
  if (!box) return;
  box.innerHTML = (S.domains || []).map(d => {
    const db = DB_SHORT[d.db_type] || d.db_type || 'SQLite';
    const loaded = (d.warehouse_rows || 0) > 0;
    const isBase = d.domain_id === 'an_sinh';
    const actBtn = isBase ? '<span class="tag ok">Lĩnh vực nền mặc định</span>'
      : `<button type="button" class="btn danger sm" data-action="load-single-domain" data-domain="${esc(d.domain_id)}">${loaded ? 'Sinh lại 45 ngày' : 'Sinh dữ liệu (45 ngày)'}</button>`;
    return `<div class="dom-card ${domBorderClass(d.domain_id)}">
      <div class="row-between">
        <b class="row-inline"><span class="dom-dot ${domDotClass(d.domain_id)}"></span>${esc(d.label)}</b><span class="db-pill">${esc(db)}</span>
      </div>
      <div class="muted fs-label">${d.tables_count} bảng · ${d.monitors_count} kiểm tra · ${nfInt.format(d.warehouse_rows || 0)} dòng kho</div>
      <div class="row-between mt-2">
        <span>${d.open_incidents ? `<span class="tag P1">${d.open_incidents} sự cố gốc mở</span>` : loaded ? '<span class="tag ok">Đã nạp</span>' : '<span class="tag role">Chưa nạp</span>'}</span>
        ${actBtn}
      </div>
    </div>`;
  }).join('') || '<div class="muted">Chưa tải danh sách lĩnh vực.</div>';
}

function onConnDialectChange(updatePort=true) {
  const dbSel = document.getElementById('conn_db_type');
  if (!dbSel) return;
  const dbType = dbSel.value || 'sqlite';
  const isLocal = (dbType === 'sqlite' || dbType === 'duckdb');
  const dialInfo = (S.dialects || []).find(d => d.db_type === dbType);
  const defPort = dialInfo && dialInfo.default_port != null ? dialInfo.default_port : (DIALECT_PORTS[dbType] ?? 0);
  const portInp = document.getElementById('conn_port');
  if (updatePort && portInp) portInp.value = defPort;
  ['wrap_conn_host', 'wrap_conn_port', 'wrap_conn_schema', 'wrap_conn_env'].forEach(wid => {
    const wrap = document.getElementById(wid);
    if (!wrap) return;
    wrap.classList.toggle('dimmed', isLocal);
    wrap.querySelectorAll('input').forEach(inp => { inp.disabled = isLocal; });
  });
  const lblDb = document.getElementById('lbl_conn_database');
  const dbInp = document.getElementById('conn_database');
  if (lblDb) lblDb.innerHTML = (isLocal ? 'Đường dẫn tệp CSDL cục bộ' : 'Tên Database') + ' <span class="req">*</span>';
  if (dbInp) dbInp.placeholder = dbType === 'sqlite' ? 'data/olist_warehouse.db' : dbType === 'duckdb' ? 'data/analytics.duckdb' : 'ten_csdl';
}

function renderConnections() {
  const dials = S.dialects || [];
  const dSel = document.getElementById('conn_db_type'), drySel = document.getElementById('dryDbType');
  const opts = dials.map(d => `<option value="${esc(d.db_type)}">${esc(d.label)}</option>`).join('');
  if (dSel && !dSel.innerHTML) dSel.innerHTML = opts;
  if (drySel && !drySel.innerHTML) drySel.innerHTML = opts;
  onConnDialectChange(false);
  const body = document.getElementById('connBody');
  if (!body) return;
  body.innerHTML = (S.connections || []).map(c => `<tr>
    <td class="code nowrap">${esc(c.conn_id)}</td>
    <td>${esc(c.description || c.conn_id)}</td>
    <td class="nowrap"><span class="db-pill">${esc(DB_SHORT[c.db_type] || c.db_type)}</span></td>
    <td class="nowrap">${esc(c.domain)}</td>
    <td class="code">${esc(c.host || 'local')}${c.port ? ':' + c.port : ''} / ${esc(c.database_name || c.local_sqlite_path || '–')}${c.schema_name ? '.' + esc(c.schema_name) : ''}</td>
    <td class="code nowrap">${esc(c.auth_env_var || '–')}</td>
    <td class="nowrap">
      <button type="button" class="btn ghost sm" data-action="test-conn" data-cid="${esc(c.conn_id)}">Kiểm tra</button>
      <button type="button" class="btn ghost sm" data-action="preview-conn-sql" data-db="${esc(c.db_type)}" data-domain="${esc(c.domain)}">Xem SQL</button>
      <button type="button" class="btn ghost sm" data-action="edit-conn" data-cid="${esc(c.conn_id)}">Sửa</button>
      <button type="button" class="btn ghost sm" data-action="del-conn" data-cid="${esc(c.conn_id)}">Xóa</button>
    </td>
  </tr>`).join('') || '<tr><td colspan="7" class="muted text-center">Chưa có kết nối nào.</td></tr>';
}

function renderSources() {
  const srcs = S.sources || {};
  document.getElementById('sourcesJson').value = JSON.stringify(srcs, null, 2);
  const tbls = Object.entries(srcs).filter(([k]) => !k.startsWith('_'));
  document.getElementById('sourcesSummary').innerHTML = tbls.length ? `<table><thead><tr><th scope="col">Bảng</th><th scope="col">Schema</th><th scope="col">Cột phân vùng</th><th scope="col">Cột khóa</th><th scope="col">Trường đồng bộ</th></tr></thead><tbody>` +
    tbls.map(([t, s]) => `<tr><td><b>${esc(t)}</b></td><td>${esc(s.schema || '–')}</td><td>${esc(s.partition_column || '–')}</td><td>${esc(s.key_column || '–')}</td><td class="code">${esc(Object.values(s.sync_fields || {}).join(', ') || '–')}</td></tr>`).join('') + `</tbody></table>` : '<div class="tile-bd muted">Chưa khai báo bảng nguồn nào.</div>';
}

function renderLogs() {
  const body = document.getElementById('logBody');
  if (!body) return;
  body.innerHTML = (S.ov.logs || []).map(l => {
    const info = l.range ? `Kỳ ${l.range} · ${nfInt.format(l.total_warehouse_rows || 0)} dòng · ${l.root_incidents || 0} gốc / ${l.child_incidents || 0} con`
      : l.day ? `Kỳ ${fmtDate(l.day)}${l.metric_points ? ' · +' + l.metric_points + ' điểm' : ''}${l.heartbeat ? ' · heartbeat ' + l.heartbeat : ''}`
      : JSON.stringify(l).slice(0, 80);
    return `<tr><td class="nowrap">${fmtDateTime(l.at)}</td><td><span class="tag role">${esc(l.mode)}</span></td><td class="wrap-cell">${esc(info)}</td></tr>`;
  }).join('') || '<tr><td colspan="3" class="muted text-center">Chưa có nhật ký chạy thử.</td></tr>';
}

/* SỰ CỐ (UX-08: Owner, Tuổi, Quá hạn, Ack/Assign trực tiếp + UX-07: tích hợp AI Ops trong ngăn chi tiết) */
function renderIncidents() {
  const sf = document.getElementById('incStatusFilter')?.value || 'open';
  const pf = document.getElementById('incPriFilter')?.value || '';
  const q = (document.getElementById('incSearch')?.value || '').toLowerCase();
  const pending = new Set((S.aiHist.plans || []).filter(p => p.status === 'DRAFT').map(p => Number(p.incident_id)));
  const matchStatus = i => {
    if (sf === 'pending') return pending.has(i.id);
    const c = i.status === CLOSED_STATUS;
    if (sf === 'open' && c) return false;
    if (sf === 'closed' && !c) return false;
    if (sf === 'suggest_close' && (c || !i.suggest_close)) return false;
    if (sf === 'overdue' && (c || !(late(i.ack_due) || late(i.resolve_due)))) return false;
    return true;
  };
  const matchFilter = i => matchStatus(i) && (!pf || i.priority === pf) && (!q || `${i.id} ${i.table_name} ${i.monitor_ids} ${i.assignee || ''}`.toLowerCase().includes(q));

  const childrenMap = new Map();
  (S.incidents || []).forEach(i => {
    if (i.parent_id != null) {
      if (!childrenMap.has(i.parent_id)) childrenMap.set(i.parent_id, []);
      childrenMap.get(i.parent_id).push(i);
    }
  });
  const roots = (S.incidents || []).filter(i => i.parent_id == null).filter(r => {
    const kids = (childrenMap.get(r.id) || []).filter(matchFilter);
    return matchFilter(r) || kids.length > 0;
  });
  const totalKids = roots.reduce((acc, r) => acc + (childrenMap.get(r.id) || []).filter(matchFilter).length, 0);
  document.getElementById('incSub').textContent = `${roots.length} gốc · ${totalKids} con · Hồ sơ mở và 200 hồ sơ gần nhất`;

  const renderRow = (i, isChild, kidCount=0) => {
    const mons = JSON.parse(i.monitor_ids || '[]');
    const expBtn = (!isChild && kidCount > 0)
      ? `<button type="button" class="expander" data-action="toggle-inc-node" data-id="${i.id}" aria-label="${EXPANDED_INC.has(i.id) ? 'Thu gọn' : 'Mở rộng'} ${kidCount} sự cố con">${EXPANDED_INC.has(i.id) ? '▾' : '▸'}</button>`
      : '<span class="expander-pad"></span>';
    const roleTag = isChild ? '<span class="tag role">Hạ nguồn</span>'
      : kidCount > 0 ? `<span class="tag role">Gốc · ${kidCount} con</span>`
      : '<span class="tag role">Gốc</span>';
    const isClosed = i.status === CLOSED_STATUS;
    const quickBtns = `<button type="button" class="btn secondary sm" data-action="open-inc-drawer" data-id="${i.id}">${isClosed ? 'Xem' : 'Xử lý'}</button>`;
    const ovdBadge = isClosed ? 'Đã đóng' : nextDue(i).html + (i.suggest_close ? ' · Đề xuất đóng' : '');
    return `<tr class="clickable${isChild ? ' child' : ''}" tabindex="0" data-action="open-inc-drawer" data-id="${i.id}">
      <td class="nowrap">${expBtn}#${i.id}</td>
      <td class="wrap-cell"><b>${esc(i.table_name)}</b> ${roleTag}</td>
      <td class="nowrap"><span class="tag ${esc(i.priority)}">${esc(i.priority)}</span></td>
      <td class="nowrap">${esc(incStatusText(i.status))}${i.close_reason ? ' · <b>' + esc(i.close_reason) + '</b>' : ''}</td>
      <td class="nowrap">${esc(i.assignee || 'Chưa giao')}</td>
      <td class="nowrap">${fmtAge(i.opened_at)} · ${ovdBadge}</td>
      <td class="num nowrap">${nfInt.format(i.alert_cnt || 0)}</td>
      <td class="wrap-cell"><span class="code">${esc(mons[0] || '')}</span>${mons.length > 1 ? ` <span class="muted">+${mons.length - 1}</span>` : ''}</td>
      <td class="nowrap">${quickBtns}</td>
    </tr>`;
  };

  document.getElementById('incBody').innerHTML = roots.map(r => {
    const kids = (childrenMap.get(r.id) || []).filter(matchFilter);
    const expanded = EXPANDED_INC.has(r.id) || (!!q && kids.length > 0);
    return renderRow(r, false, kids.length) + (expanded ? kids.map(k => renderRow(k, true, 0)).join('') : '');
  }).join('') || '<tr><td colspan="9" class="muted text-center">Không có sự cố phù hợp bộ lọc.</td></tr>';
}

/* UX-07: Ngăn chi tiết sự cố tích hợp trọn bộ Xử lý + Chẩn đoán & Kế hoạch AI + Lịch sử Agent */
function openIncDrawer(id, tab='overview', planId=null) {
  const inc = (S.incidents || []).find(x => x.id === Number(id));
  if (!inc) { toast('Hồ sơ ngoài phạm vi đang tải. Xem dữ liệu lưu trữ để đối chiếu.', 'err'); return; }
  ACTIVE_INC_DRAWER = { id: inc.id, tab, planId };
  const mons = JSON.parse(inc.monitor_ids || '[]');
  const kids = (S.incidents || []).filter(c => c.parent_id === inc.id);
  const h = S.aiHist || { plans:[], diagnoses:[], agent_runs:[] };
  const incPlans = (h.plans || []).filter(p => Number(p.incident_id) === inc.id);
  const incRuns = (h.agent_runs || []).filter(a => Number(a.incident_id) === inc.id);

  const next = {'mới':'ack','đã tiếp nhận':'assign','đã giao':'close'}[inc.status];
  const verb = {ack:'Tiếp nhận sự cố',assign:'Giao xử lý',close:'Đóng sự cố'}[next];
  const canAct = Boolean(next && S.summary.lab_mode === true && inc.parent_id == null);
  const tabsHtml = `<div class="insp-tabs mb-4" role="group">
    <button type="button" class="insp-tab${tab === 'overview' ? ' active' : ''}" data-action="inc-drawer-tab" data-tab="overview">Bằng chứng</button>
    <button type="button" class="insp-tab${tab === 'ai' ? ' active' : ''}" data-action="inc-drawer-tab" data-tab="ai">Kế hoạch AI (${incPlans.length})</button>
    <button type="button" class="insp-tab${tab === 'runs' ? ' active' : ''}" data-action="inc-drawer-tab" data-tab="runs">Lịch sử AI (${incRuns.length})</button>
  </div>`;

  let bodyHtml = tabsHtml;
  let footHtml = '';

  if (tab === 'overview') {
    const kidsHtml = kids.length ? `<div class="mb-4"><div class="muted fs-label mb-2">Sự cố hạ nguồn bị ảnh hưởng (${kids.length})</div>` +
      kids.map(k => `<div role="button" tabindex="0" class="banner mb-2 clickable" data-action="open-inc-drawer" data-id="${k.id}"><span class="tag ${esc(k.priority)}">${esc(k.priority)}</span> #${k.id} · <b>${esc(k.table_name)}</b> · ${esc(incStatusText(k.status))}</div>`).join('') + `</div>` : '';
    bodyHtml += `
      <div class="banner ${inc.priority === 'P1' && next ? 'err' : ''}">${esc(inc.priority)} · ${esc(incStatusText(inc.status))} · ${esc(inc.assignee || 'Chưa giao')}</div>
      <dl class="kv">
        <dt>Hạn tiếp nhận</dt><dd>${inc.acked_at ? 'Đã nhận · ' + fmtDateTime(inc.acked_at) : inc.ack_due ? fmtDateTime(inc.ack_due) + (late(inc.ack_due) ? ' · Quá hạn' : '') : '–'}</dd>
        <dt>Hạn xử lý</dt><dd>${inc.resolve_due ? fmtDateTime(inc.resolve_due) + (late(inc.resolve_due) ? ' · Quá hạn' : '') : '–'}</dd>
        <dt>Giờ dùng báo cáo</dt><dd>Chưa xác minh</dd>
        <dt>Nhãn API của bảng</dt><dd id="caseLabel">Đang đọc…</dd>
        <dt>Nhãn tại đích</dt><dd>Chưa xác minh</dd>
        <dt>Mức ưu tiên</dt><dd><span class="tag ${esc(inc.priority)}">${esc(inc.priority)}</span> · ${esc(inc.severity)}</dd>
        <dt>Trạng thái</dt><dd>${esc(incStatusText(inc.status))}${inc.close_reason ? ' · <b>' + esc(inc.close_reason) + '</b>' : ''}</dd>
        <dt>Kỳ bất thường</dt><dd class="nowrap">${fmtDate(inc.last_anomaly_for)}</dd>
        <dt>Mở lúc / Tuổi</dt><dd class="nowrap">${fmtDateTime(inc.opened_at)} (${fmtAge(inc.opened_at)})</dd>
        <dt>Người xử lý</dt><dd>${esc(inc.assignee) || '<span class="muted">Chưa giao</span>'}</dd>
        <dt>Số cảnh báo</dt><dd>${nfInt.format(inc.alert_cnt || 0)}</dd>
      </dl>
      <div class="mb-4"><div class="muted fs-label mb-2">Kiểm tra phát hiện</div>${mons.map(m => `<div class="code">${esc(m)}</div>`).join('')}</div>
      ${kidsHtml}
      ${inc.parent_id ? `<button type="button" class="btn secondary" data-action="open-inc-drawer" data-id="${esc(inc.parent_id)}">Về gốc #${esc(inc.parent_id)}</button>` : ''}
      ${canAct ? `
        <div class="field ${next === 'assign' ? '' : 'hidden'}" id="f_assignee"><label>Người xử lý <span class="req">*</span><input id="inc_assignee" type="text" placeholder="Nhập tên hoặc mã người xử lý" value="${esc(inc.assignee || '')}"></label></div>
        <div class="field ${next === 'close' ? '' : 'hidden'}" id="f_reason"><label>Lý do đóng<select id="inc_reason">
          <option value="${CLOSE_REASONS[0]}">Đã sửa (loại điểm lỗi khỏi lịch sử học)</option>
          <option value="${CLOSE_REASONS[1]}">Báo nhầm (giữ điểm, theo dõi tỷ lệ báo nhầm)</option>
          <option value="${CLOSE_REASONS[2]}">Thay đổi có chủ đích (học lại nền mới)</option>
          <option value="${CLOSE_REASONS[3]}">Không xử lý</option>
        </select></label></div>
        <div class="field"><label>Ghi chú / Nguyên nhân gốc<textarea id="inc_note" rows="3"></textarea></label></div>
      ` : next ? '<p class="muted">Chỉ xem · Chờ phân quyền hoặc quy tắc xử lý sự cố con.</p>' : ''}
      <div id="timeline" aria-live="polite">Đang tải lịch sử…</div>`;
    footHtml = `<button type="button" class="btn secondary" data-action="inc-grid" data-table="${esc(inc.table_name)}" data-day="${esc((inc.last_anomaly_for || '').slice(0,10))}">Xem kỳ đo</button>` +
      (canAct ? `<button type="button" class="btn ${next === 'close' ? 'danger' : 'primary'}" data-action="submit-inc-action" data-step="${next}" data-expected="${esc(inc.status)}" data-id="${inc.id}">${verb}</button>` : '');
  } else if (tab === 'ai') {
    const hasApi = Boolean((S.llmCfg || {}).api_url);
    const chosen = planId ? incPlans.find(p => p.id === Number(planId)) : incPlans[0];

    const planPick = incPlans.length > 1 ? `<div class="field"><label>Chọn kế hoạch đã lập<select id="dwPlanPick" data-change-action="dw-plan-pick">${incPlans.map(p => `<option value="${p.id}" ${chosen && p.id === chosen.id ? 'selected' : ''}>Kế hoạch #${p.id} · ${esc(planStatusText(p.status))} · ${esc(p.category)}</option>`).join('')}</select></label></div>` : '';
    let planHtml = '<div class="muted">Chưa có bản nháp kế hoạch cho sự cố này. Kế hoạch chỉ hiển thị khi đã có bản nháp.</div>';
    if (chosen) {
      const ro = 'disabled';
      const stepsRows = (chosen.steps || []).map((s, idx) => `<tr>
        <td><input type="checkbox" aria-label="Chọn bước ${idx+1}" id="ps_en_${idx}" ${s.enabled ? 'checked' : ''} ${ro}></td>
        <td class="code nowrap">${esc(s.tool)}</td>
        <td><input type="text" aria-label="Tên bước ${idx+1}" id="ps_title_${idx}" value="${esc(s.title || '')}" class="w-full" ${ro}></td>
        <td><input type="text" aria-label="Chi tiết bước ${idx+1}" id="ps_det_${idx}" class="code w-full" value="${esc(s.detail || '')}" ${ro}></td>
      </tr>`).join('');
      planHtml = `<div class="banner info mb-3"><b>Kế hoạch #${chosen.id}</b> · <span class="tag info">${esc(planStatusText(chosen.status))}</span> · ${esc(chosen.category)} (${Math.round((chosen.confidence || 0) * 100)}%)</div>
        <div class="field"><label>Nguyên nhân gốc<textarea id="pe_root" rows="2" ${ro}>${esc(chosen.root_cause || '')}</textarea></label></div>
        <div class="grid2">
          <div class="field"><label>Người xử lý<input id="pe_assignee" type="text" value="${esc(chosen.assignee || '')}" ${ro}></label></div>
          <div class="field"><label>Nhãn đóng sự cố<select id="pe_close" ${ro}>${CLOSE_REASONS.map(x => `<option value="${esc(x)}" ${chosen.close_reason === x ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select></label></div>
        </div>
        <div class="field"><label>Câu SQL kiểm chứng (chỉ đọc)<textarea id="pe_sql" class="code" rows="2" ${ro}>${esc(chosen.sql_verify || '')}</textarea></label></div>
        <div class="tbl-wrap mb-3"><table class="compact"><thead><tr><th>Chọn</th><th class="nowrap">Công cụ</th><th>Mô tả</th><th>Chi tiết</th></tr></thead><tbody>${stepsRows}</tbody></table></div>
        <div class="grid2">
          <div class="field"><label>Người phê duyệt <input id="pe_reviewer" type="text" value="${esc(chosen.reviewed_by || '')}" placeholder="Nhập tên người duyệt" ${ro}></label></div>
          <div class="field"><label>Ghi chú phê duyệt<input id="pe_note" type="text" value="${esc(chosen.review_note || '')}" ${ro}></label></div>
        </div>`;
    }
    bodyHtml += `
      <div class="banner warn">Chỉ xem kế hoạch. Cần định danh, phân quyền và kiểm tra phiên bản trước khi duyệt hoặc thực thi.</div>
      <div class="toolbar mb-3">
        ${S.summary.lab_mode && !hasApi ? `<button type="button" class="btn secondary" data-action="draft-plan" data-id="${inc.id}">Tạo nháp cục bộ trong Lab</button>` : ''}
      </div>
      ${planPick}${planHtml}
      <pre id="dwAiConsole" class="codebox hidden mt-3"></pre>`;
    footHtml = `<button type="button" class="btn secondary" data-action="close-drawer">Đóng</button>`;
  } else {
    const runRows = incRuns.map(a => {
      const blob = JSON.parse(a.steps_json || '{}');
      const lines = (blob.trace || [a.summary]).join('\n');
      return `<div class="mb-3"><div class="fs-label mb-2"><b>${fmtDateTime(a.created_at)}</b> · <span class="tag role">${esc(a.mode)}</span> · ${esc(a.summary)}</div><pre class="codebox h-scroll-180">${esc(lines)}</pre></div>`;
    }).join('') || '<div class="muted">Chưa có phiên chạy Agent nào cho sự cố này.</div>';
    bodyHtml += runRows;
    footHtml = `<button type="button" class="btn secondary" data-action="inc-drawer-tab" data-tab="ai">Quay lại Kế hoạch AI</button>`;
  }

  openDrawer(inc.parent_id ? `SỰ CỐ HẠ NGUỒN CỦA #${inc.parent_id}` : 'SỰ CỐ GỐC', `#${inc.id} · ${inc.table_name}`, bodyHtml, footHtml);
  if (tab === 'overview') loadTimeline(inc);
}

/* Thiết lập ML & LLM + Hàng đợi HITL tổng hợp */
function renderAiOps() {
  const c = S.llmCfg || {};
  document.getElementById('llm_url').value = c.api_url || '';
  document.getElementById('llm_model').value = c.model || 'qwen2.5:14b';
  document.getElementById('zeroPiiBadge')?.classList.toggle('hidden', !c.zero_raw_pii_verified);
  document.getElementById('llmStatus').textContent = c.api_url
    ? `Kết nối LLM API (${c.model})${c.api_key_set ? ' · đã đặt biến DQ_LLM_API_KEY' : ' · chưa đặt biến DQ_LLM_API_KEY'}`
    : 'Đang dùng chế độ suy luận cục bộ (không gửi dữ liệu ra ngoài).';

  const h = S.aiHist || { plans:[], agent_runs:[] };
  const stTag = st => st === 'EXECUTED' ? 'ok' : st === 'APPROVED' ? 'info' : st === 'REJECTED' ? 'err' : 'warn';
  document.getElementById('planQueueBody').innerHTML = (h.plans || []).map(p => `<tr class="clickable" data-action="open-inc-ai-plan" data-id="${p.incident_id}" data-pid="${p.id}">
    <td class="code nowrap"><b>#${p.id}</b></td><td class="code nowrap">#${p.incident_id}</td>
    <td class="nowrap"><span class="tag ${stTag(p.status)}">${esc(planStatusText(p.status))}</span></td>
    <td class="nowrap">${esc(p.category)}</td><td class="wrap-cell">${esc(p.assignee || 'Chưa giao')} · ${esc(p.close_reason)}</td><td class="nowrap">${esc(p.reviewed_by || 'Chờ duyệt')}</td>
    <td class="nowrap"><button type="button" class="btn ghost sm" data-action="open-inc-ai-plan" data-id="${p.incident_id}" data-pid="${p.id}">Mở</button></td>
  </tr>`).join('') || '<tr><td colspan="7" class="muted text-center">Chưa có kế hoạch nào.</td></tr>';
  document.getElementById('aiHistBody').innerHTML = (h.agent_runs || []).slice(0, 20).map(a => `<tr class="clickable" tabindex="0" data-action="open-inc-runs" data-id="${a.incident_id}">
    <td class="nowrap">${fmtDateTime(a.created_at)}</td><td class="code nowrap">#${a.incident_id}</td><td class="code nowrap">${esc(a.mode)}</td><td class="wrap-cell">${esc(a.summary)}</td>
  </tr>`).join('') || '<tr><td colspan="4" class="muted text-center">Chưa có phiên thực thi Agent nào.</td></tr>';
}

/* Báo cáo lần chạy (Markdown HTML) & Audit */
function renderMarkdown(md) {
  const inlineFmt = s => esc(s).replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>').replace(/`([^`]+)`/g, '<code>$1</code>');
  const lines = String(md || '').split(/\r?\n/);
  const out = [];
  let inList = false, inTable = false, inCode = false, codeBuf = [];
  const closeBlocks = () => {
    if (inList) { out.push('</ul>'); inList = false; }
    if (inTable) { out.push('</tbody></table>'); inTable = false; }
  };
  for (const ln of lines) {
    if (ln.trim().startsWith('```')) {
      closeBlocks();
      if (inCode) { out.push(`<pre class="codebox">${esc(codeBuf.join('\n'))}</pre>`); inCode = false; codeBuf = []; }
      else inCode = true;
      continue;
    }
    if (inCode) { codeBuf.push(ln); continue; }
    const tr = ln.trim();
    if (!tr) { closeBlocks(); continue; }
    if (tr.startsWith('### ')) { closeBlocks(); out.push(`<h3>${inlineFmt(tr.slice(4))}</h3>`); continue; }
    if (tr.startsWith('## ')) { closeBlocks(); out.push(`<h2>${inlineFmt(tr.slice(3))}</h2>`); continue; }
    if (tr.startsWith('# ')) { closeBlocks(); out.push(`<h1>${inlineFmt(tr.slice(2))}</h1>`); continue; }
    if (tr.startsWith('|') && tr.endsWith('|')) {
      const cells = tr.slice(1, -1).split('|').map(c => c.trim());
      if (cells.every(c => /^:?-{2,}:?$/.test(c))) continue;
      if (!inTable) {
        if (inList) { out.push('</ul>'); inList = false; }
        out.push('<table><thead><tr>' + cells.map(c => `<th>${inlineFmt(c)}</th>`).join('') + '</tr></thead><tbody>');
        inTable = true;
      } else {
        out.push('<tr>' + cells.map(c => `<td>${inlineFmt(c)}</td>`).join('') + '</tr>');
      }
      continue;
    }
    if (tr.startsWith('- ') || tr.startsWith('* ')) {
      if (inTable) { out.push('</tbody></table>'); inTable = false; }
      if (!inList) { out.push('<ul>'); inList = true; }
      out.push(`<li>${inlineFmt(tr.slice(2))}</li>`);
      continue;
    }
    closeBlocks();
    out.push(`<p>${inlineFmt(tr)}</p>`);
  }
  closeBlocks();
  if (inCode) out.push(`<pre class="codebox">${esc(codeBuf.join('\n'))}</pre>`);
  return out.join('');
}

function renderRunSelectors() {
  const rs = document.getElementById('runSelect'), cs = document.getElementById('runCompareSelect');
  if (!rs || !cs) return;
  const prevR = rs.value, prevC = cs.value;
  rs.innerHTML = (S.runs || []).map(r => `<option value="${esc(r.id)}">${esc(r.id)}</option>`).join('') || '<option value="">(chưa có)</option>';
  cs.innerHTML = '<option value="">Lần chạy liền trước</option>' + (S.runs || []).map(r => `<option value="${esc(r.id)}">${esc(r.id)}</option>`).join('');
  if (prevR && (S.runs || []).some(r => r.id === prevR)) rs.value = prevR;
  if (prevC && (S.runs || []).some(r => r.id === prevC)) cs.value = prevC;
  if (rs.value) loadRunReport();
}

async function loadRunReport() {
  const rid = document.getElementById('runSelect')?.value;
  const cid = document.getElementById('runCompareSelect')?.value || '';
  if (!rid) return;
  try {
    const d = await api(`/api/runs/${encodeURIComponent(rid)}/report` + (cid ? `?compare=${encodeURIComponent(cid)}` : ''));
    const md = d.report_md || '(trống)';
    document.getElementById('runReportBox').textContent = md;
    document.getElementById('runReportHtml').innerHTML = renderMarkdown(md);
    document.getElementById('runDiffBox').textContent = d.config_diff || `(không đổi so với ${d.compare_id || 'lần trước'})`;
  } catch (e) {
    document.getElementById('runReportBox').textContent = 'Lỗi tải báo cáo: ' + e.message;
    document.getElementById('runReportHtml').textContent = 'Lỗi tải báo cáo: ' + e.message;
  }
}

function renderAudit() {
  document.getElementById('auditBody').innerHTML = (S.audit || []).map(a => `<tr>
    <td class="nowrap">${fmtDateTime(a.at)}</td><td class="nowrap">${esc(a.actor || 'unknown')}</td><td class="nowrap">${esc(a.entity)}</td>
    <td class="code nowrap">${esc(a.entity_id)}</td><td class="nowrap"><span class="tag role">${esc(a.action)}</span></td>
    <td class="code wrap-cell">${esc((a.after_json || '').slice(0, 90))}</td>
    <td class="nowrap">${a.before_json ? `<button type="button" class="btn ghost sm" disabled>Chờ phân quyền</button>` : '–'}</td>
  </tr>`).join('') || '<tr><td colspan="7" class="muted text-center">Chưa có lịch sử thay đổi.</td></tr>';
}

/* Tác vụ gọi API ghi (có xác nhận cho mọi hành động có tác dụng phụ — R-13) */
async function runDrySql() {
  try {
    const db_type = document.getElementById('dryDbType').value;
    const table_name = document.getElementById('dryTable').value.trim() || 'src_hoso_trogiup';
    const res = await api('/api/connections/dry-run', 'POST', { db_type, table_name });
    const txt = Object.entries(res.queries || {}).map(([k, q]) => `-- [${k}] (${res.db_type})\n${q}`).join('\n\n');
    document.getElementById('drySqlBox').textContent = txt || '(không có câu lệnh)';
  } catch (e) { document.getElementById('drySqlBox').textContent = 'Lỗi sinh SQL: ' + e.message; }
}

function _validateConnForm(isSave=true) {
  const cid = document.getElementById('conn_id').value.trim();
  const dbType = document.getElementById('conn_db_type').value;
  const host = document.getElementById('conn_host').value.trim();
  const dbVal = document.getElementById('conn_database').value.trim();
  const isLocal = (dbType === 'sqlite' || dbType === 'duckdb');
  const errs = [];
  if (isSave && !cid) errs.push('Vui lòng nhập Mã kết nối.');
  if (!dbVal) errs.push(isLocal ? 'Vui lòng nhập đường dẫn tệp CSDL cục bộ.' : 'Vui lòng nhập Tên Database.');
  if (!isLocal && !host) errs.push('Vui lòng nhập Máy chủ (Host) cho kết nối này.');
  const box = document.getElementById('connTestBox');
  if (errs.length) {
    if (box) { box.className = 'banner err mt-3'; box.textContent = errs.join(' '); }
    toast(errs[0], 'err');
    return false;
  }
  return true;
}

/* Event Delegation tập trung (BUG-01 / R-09: 0 onclick inline) */
document.addEventListener('click', async (ev) => {
  const navLink = ev.target.closest('nav.side a[data-page]');
  if (navLink) {
    if (ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
    ev.preventDefault();
    navTo(navLink.dataset.page);
    return;
  }
  if (!ev.target.closest('.qsearch')) document.getElementById('quickSearchDrop')?.classList.add('hidden');

  const el = ev.target.closest('[data-action]');
  if (!el) return;
  const act = el.dataset.action;
  if (el.tagName === 'A' && (ev.ctrlKey || ev.metaKey || ev.shiftKey)) return;
  if (drawerDirty && ['inc-drawer-tab','open-inc-drawer'].includes(act) && !confirm('Bỏ phần đang nhập để đổi hồ sơ?')) return;
  if (el.getAttribute('aria-busy') === 'true') return;
  el.setAttribute('aria-busy','true');

  if (el.tagName === 'A') ev.preventDefault();
  if (['toggle-inc-node','quick-ack','open-inc-ai','open-inc-ai-plan','exp-toggle-group'].includes(act)) ev.stopPropagation();

  try {
    switch (act) {
      case 'toggle-sidebar': toggleSidebar(); break;
      case 'close-mobile-nav': closeMobileNav(); break;
      case 'refresh-all': await refreshAll(); toast('Đã làm mới dữ liệu', 'ok'); break;
      case 'toggle-theme': toggleTheme(); break;
      case 'hide-toast': hideToast(); break;
      case 'close-drawer': closeDrawer(true); break;
      case 'open-help-guide': openHelpGuide(); break;
      case 'nav-page': navTo(el.dataset.page); break;
      case 'qs-pick': {
        const hit = QS_ACTIONS[Number(el.dataset.idx)];
        if (hit) await hit.fn();
        document.getElementById('quickSearchDrop')?.classList.add('hidden');
        document.getElementById('quickSearch').value = '';
        break;
      }
      case 'skip-main': document.getElementById('mainContent').focus(); break;
      case 'shift-filter': showShift(el.dataset.filter); break;
      case 'shift-reset':
        document.getElementById('shiftDomain').value = '';
        showShift('all');
        break;
      case 'nav-channels': navTo('channels'); break;
      case 'exp-group':
        EXP_GROUP = el.dataset.group; EXP_FILTER_KEY = ''; EXP_TABLE = ''; OV_DOMAIN = '';
        document.querySelectorAll('#expModeTabs .exp-mode').forEach(b => b.classList.toggle('active', b.dataset.group === EXP_GROUP));
        renderExploreTree(); await loadAfGrid(true);
        break;
      case 'exp-facet':
        EXP_FACET = el.dataset.facet; EXP_TABLE = '';
        document.querySelectorAll('#expFacets .exp-facet').forEach(b => b.classList.toggle('active', b.dataset.facet === EXP_FACET));
        renderExploreTree(); await loadAfGrid(true);
        break;
      case 'exp-toggle-group':
        if (EXP_EXPANDED.has(el.dataset.key)) EXP_EXPANDED.delete(el.dataset.key);
        else EXP_EXPANDED.add(el.dataset.key);
        renderExploreTree();
        break;
      case 'exp-select-group':
        EXP_FILTER_KEY = el.dataset.key || ''; EXP_TABLE = '';
        if (EXP_FILTER_KEY) EXP_EXPANDED.add(EXP_FILTER_KEY);
        OV_DOMAIN = EXP_GROUP === 'domain' ? EXP_FILTER_KEY : '';
        AF_SEL = { table:'', day:'' };
        renderExploreTree(); await loadAfGrid(true); await loadHealthMatrix();
        break;
      case 'exp-select-table':
        EXP_TABLE = el.dataset.table || '';
        await jumpToGridTable(EXP_TABLE);
        break;
      case 'clear-grid-filter':
        EXP_TABLE = ''; EXP_FILTER_KEY = ''; OV_DOMAIN = '';
        renderExploreTree(); await loadAfGrid(true); await loadHealthMatrix();
        break;
      case 'toggle-exp-tree': {
        EXP_TREE_HIDDEN = !EXP_TREE_HIDDEN;
        document.getElementById('expShell')?.classList.toggle('tree-hidden', EXP_TREE_HIDDEN);
        document.getElementById('expTreeToggleBtn').textContent = EXP_TREE_HIDDEN ? 'Hiện danh mục' : 'Ẩn danh mục';
        break;
      }
      case 'select-grid-cell': await selectGridCell(el.dataset.table, el.dataset.day, true); break;
      case 'insp-tab':
        AF_TAB = el.dataset.tab;
        document.querySelectorAll('#afInspector .insp-tab').forEach(b => b.classList.toggle('active', b.dataset.tab === AF_TAB));
        renderAfInspector();
        break;
      case 'insp-open-chart':
        AF_TAB = 'monitors';
        document.querySelectorAll('#afInspector .insp-tab').forEach(b => b.classList.toggle('active', b.dataset.tab === 'monitors'));
        renderAfInspector(el.dataset);
        break;
      case 'jump-lineage-table':
        LIN_DOMAIN = el.dataset.domain || '';
        LIN_SELECTED = el.dataset.table || '';
        document.getElementById('linDomainFilter').value = LIN_DOMAIN;
        navTo('lineage');
        S.lineage = await api('/api/lineage-health' + (LIN_DOMAIN ? '?domain=' + encodeURIComponent(LIN_DOMAIN) : ''));
        renderLineage();
        break;
      case 'lineage-pick':
        LIN_SELECTED = el.dataset.table || '';
        renderLineage();
        inspectTableFromLineage(LIN_SELECTED);
        break;
      case 'clear-lineage-sel': LIN_SELECTED = ''; renderLineage(); break;
      case 'zoom-lineage': {
        const delta = Number(el.dataset.delta || 0);
        LINEAGE_MODE = 'zoom';
        LINEAGE_ZOOM = delta === 0 ? 1.0 : Math.max(0.6, Math.min(1.6, LINEAGE_ZOOM + delta));
        renderLineage();
        break;
      }
      case 'fit-lineage': LINEAGE_MODE = 'fit'; LINEAGE_ZOOM = 1.0; renderLineage(); break;
      case 'inc-grid':
        if (closeDrawer(true)) await jumpToGridTable(el.dataset.table, el.dataset.day);
        break;
      case 'jump-grid-from-drawer': closeDrawer(); await jumpToGridTable(el.dataset.table); break;
      case 'jump-grid-table': await jumpToGridTable(el.dataset.table); break;

      case 'drill-cell':
        DD = { table:el.dataset.table, category:el.dataset.cat };
        await loadHealthMatrix();
        if (DD.category === 'segment' && [...document.getElementById('unitTable').options].some(o => o.value === DD.table)) {
          document.getElementById('unitTable').value = DD.table;
          await loadUnitHeatmap();
        }
        await loadTableDrilldown(DD.table, DD.category, true);
        break;
      case 'clear-cat-filter': DD.category = ''; await loadHealthMatrix(); await loadTableDrilldown(DD.table, '', true); break;
      case 'load-l3-chart': await loadLevel3Chart(el.dataset.mid, el.dataset.seg || ''); break;

      case 'toggle-inc-node': {
        const id = Number(el.dataset.id);
        if (EXPANDED_INC.has(id)) EXPANDED_INC.delete(id); else EXPANDED_INC.add(id);
        renderIncidents();
        break;
      }
      case 'toggle-all-inc-tree': {
        const roots = (S.incidents || []).filter(i => i.parent_id == null && S.incidents.some(c => c.parent_id === i.id));
        if (EXPANDED_INC.size >= roots.length) EXPANDED_INC.clear(); else roots.forEach(r => EXPANDED_INC.add(r.id));
        renderIncidents();
        break;
      }
      case 'open-inc-drawer': openIncDrawer(Number(el.dataset.id), 'overview'); break;
      case 'open-inc-ai': openIncDrawer(Number(el.dataset.id), 'ai'); break;
      case 'open-inc-ai-plan': openIncDrawer(Number(el.dataset.id), 'ai', Number(el.dataset.pid)); break;
      case 'open-inc-runs': openIncDrawer(Number(el.dataset.id), 'runs'); break;
      case 'inc-drawer-tab': openIncDrawer(ACTIVE_INC_DRAWER.id, el.dataset.tab, ACTIVE_INC_DRAWER.planId); break;
      case 'submit-inc-action': {
        const id = Number(el.dataset.id);
        const iact = el.dataset.step;
        if (iact === 'close' && !document.getElementById('inc_note').value.trim()) {
          document.getElementById('inc_note').focus();
          toast('Cần ghi nguyên nhân trước khi đóng.', 'err'); return;
        }
        if (iact !== 'close' && !confirm(`${el.textContent} #${id} trong Lab?`)) return;
        const assignee = (document.getElementById('inc_assignee')?.value || '').trim();
        if (iact === 'assign' && !assignee) { toast('Vui lòng nhập tên người xử lý.', 'err'); return; }
        if (iact === 'close' && !confirm(`Xác nhận đóng sự cố #${id} với nhãn "${document.getElementById('inc_reason').value}"?`)) return;
        await api('/api/incidents/action', 'POST', {
          id, action:iact, assignee, expected_status:el.dataset.expected,
          reason: document.getElementById('inc_reason')?.value || 'đã sửa',
          note: document.getElementById('inc_note')?.value || ''
        });
        closeDrawer(); toast(`Đã cập nhật sự cố #${id}`, 'ok'); await refreshAll();
        break;
      }

      case 'draft-plan': {
        if (!S.summary.lab_mode || S.llmCfg.api_url || !confirm('Tạo bản nháp trong Lab?')) return;
        const id = Number(el.dataset.id);
        toast(`Đang tạo bản nháp kế hoạch cho sự cố #${id}...`);
        const plan = await api('/api/ai/plan/draft', 'POST', { incident_id: id });
        ACTIVE_INC_DRAWER = { id, tab:'ai', planId:plan.id };
        toast(`Đã tạo Kế hoạch #${plan.id}`, 'ok');
        await refreshAll();
        break;
      }
      case 'open-table-drawer': openTableDrawer(el.dataset.table || null); break;
      case 'save-table':
        await api('/api/tables', 'POST', {
          table_name: document.getElementById('t_name').value, owner: document.getElementById('t_owner').value,
          deadline: document.getElementById('t_dl').value, upstream: document.getElementById('t_up').value,
          regulator: +document.getElementById('t_reg').value, core: +document.getElementById('t_core').value,
          c_downstream_user: +document.getElementById('t_c1').value, c_data_type: +document.getElementById('t_c2').value,
          c_deadline: +document.getElementById('t_c3').value, c_downstream_count: +document.getElementById('t_c4').value,
          c_usage: +document.getElementById('t_c5').value, tier_override: document.getElementById('t_ovr').value,
          tier_override_reason: document.getElementById('t_ovr_reason')?.value || ''
        });
        closeDrawer(); toast('Đã lưu cấu hình bảng', 'ok'); await refreshAll();
        break;
      case 'confirm-tier':
        await api('/api/tables/confirm-tier', 'POST', { table_name: el.dataset.table });
        closeDrawer(); toast(`Đã xác nhận Tier cho bảng ${el.dataset.table}`, 'ok'); await refreshAll();
        break;
      case 'del-table':
        if (!confirm(`Xác nhận xóa bảng '${el.dataset.table}'?`)) return;
        await api('/api/tables?name=' + encodeURIComponent(el.dataset.table), 'DELETE');
        closeDrawer(); toast('Đã xóa bảng ' + el.dataset.table, 'ok'); await refreshAll();
        break;
      case 'suggest-monitors': {
        const r = await api('/api/tables/suggest', 'POST', { table_name:el.dataset.table, tier:Number(el.dataset.tier || 1) });
        toast(`Đã gợi ý thêm ${r.added} kiểm tra cho ${el.dataset.table}`, 'ok'); await refreshAll();
        break;
      }

      case 'toggle-mon-group':
        if (EXPANDED_MON_GROUPS.has(el.dataset.table)) EXPANDED_MON_GROUPS.delete(el.dataset.table);
        else EXPANDED_MON_GROUPS.add(el.dataset.table);
        renderMonitors();
        break;
      case 'toggle-all-mon-groups': {
        const allT = [...new Set((S.monitors || []).map(m => m.table_name))];
        if (EXPANDED_MON_GROUPS.size >= allT.length) EXPANDED_MON_GROUPS.clear();
        else allT.forEach(t => EXPANDED_MON_GROUPS.add(t));
        renderMonitors();
        break;
      }
      case 'open-mon-drawer': openMonDrawer(el.dataset.mid || null); break;
      case 'save-mon': {
        const p = {};
        document.querySelectorAll('#m_param_fields [data-mpk]').forEach(inp => {
          const k = inp.dataset.mpk, t = inp.dataset.mpt;
          if (t === 'bool') { if (inp.checked) p[k] = true; }
          else if (inp.value !== '') {
            if (t === 'int') p[k] = parseInt(inp.value, 10);
            else if (t === 'number') p[k] = parseFloat(inp.value);
            else if (t === 'int_list') p[k] = inp.value.split(',').map(x => parseInt(x.trim(), 10)).filter(x => !Number.isNaN(x));
            else p[k] = inp.value;
          }
        });
        await api('/api/monitors', 'POST', {
          monitor_id: document.getElementById('m_id').value, met_id: document.getElementById('m_met').value,
          alert_codes: document.getElementById('m_acodes').value, table_name: document.getElementById('m_tbl').value,
          column_name: document.getElementById('m_col').value, metric: document.getElementById('m_metric').value,
          segment_key: document.getElementById('m_seg').value, method: document.getElementById('m_method').value,
          seasonality: document.getElementById('m_season').value, severity: document.getElementById('m_sev').value,
          tiers: document.getElementById('m_tiers').value, consecutive_n: document.getElementById('m_consec').value,
          params_json: JSON.stringify(p), enabled: 1
        });
        closeDrawer(); toast('Đã lưu cấu hình kiểm tra', 'ok'); await refreshAll();
        break;
      }
      case 'del-mon':
        if (!confirm(`Xác nhận xóa kiểm tra '${el.dataset.mid}'?`)) return;
        await api('/api/monitors?id=' + encodeURIComponent(el.dataset.mid), 'DELETE');
        closeDrawer(); toast('Đã xóa kiểm tra', 'ok'); await refreshAll();
        break;

      case 'preview-save-defaults': previewAndSaveDefaults(); break;
      case 'commit-defaults': {
        const list = window._pendingDefChanges || [];
        for (const c of list) await api('/api/defaults', 'POST', { key:c.key, value:c.after });
        closeDrawer(); toast(`Đã lưu ${list.length} tham số cảnh báo`, 'ok'); await refreshAll();
        break;
      }
      case 'save-priority-matrix': {
        const mat = {};
        document.querySelectorAll('#priorityEditor select[data-pri-sev]').forEach(sel => {
          const sv = sel.dataset.priSev, ti = +sel.dataset.priTi;
          if (!mat[sv]) mat[sv] = ['P4','P4','P4','P4'];
          mat[sv][ti] = sel.value;
        });
        previewPolicy('priority', mat);
        break;
      }
      case 'preview-policy': previewPolicy(el.dataset.key); break;
      case 'policy-audit': if (closeDrawer(true)) navTo('audit'); break;
      case 'save-segment-sets': {
        const obj = {};
        document.querySelectorAll('#segmentEditor textarea[data-seg-name]').forEach(ta => {
          obj[ta.dataset.segName] = ta.value.split('\n').map(s => s.trim()).filter(Boolean);
        });
        await api('/api/defaults', 'POST', { key:'segment_sets', value:obj });
        toast('Đã lưu tập phân đoạn kỳ vọng', 'ok'); await refreshAll();
        break;
      }
      case 'sync-segment-set': {
        const [source_type, target] = (document.getElementById('segSyncSource').value || 'dm_table:dm_tinh').split(':');
        if (!confirm(`Xác nhận đồng bộ và ghi đè tập phân đoạn kỳ vọng từ nguồn '${target}'?`)) return;
        const r = await api('/api/segment-sets/discover', 'POST', { source_type, target, lookback_days:30, min_day_ratio:0.7, apply:true });
        toast(`Đã đồng bộ tập '${r.set_name}' (${r.count} giá trị)`, 'ok'); await refreshAll();
        break;
      }

      case 'save-maint': {
        const s = document.getElementById('mw_start').value, e = document.getElementById('mw_end').value, t = document.getElementById('mw_tbl').value, r = document.getElementById('mw_reason').value;
        if (!s || !e || !r) { toast('Vui lòng nhập đủ từ ngày, đến ngày và lý do.', 'err'); return; }
        await api('/api/maintenance', 'POST', { start_date:s, end_date:e, table_name:t || '*', reason:r });
        toast('Đã khai báo cửa sổ bảo trì', 'ok'); await refreshAll();
        break;
      }
      case 'del-maint':
        if (!confirm('Xác nhận xóa cửa sổ bảo trì này?')) return;
        await api('/api/maintenance?id=' + Number(el.dataset.id), 'DELETE');
        toast('Đã xóa cửa sổ bảo trì', 'ok'); await refreshAll();
        break;
      case 'save-holiday': {
        const d = document.getElementById('h_date').value, l = document.getElementById('h_label').value;
        if (!d || !l) { toast('Vui lòng nhập ngày và tên ngày lễ.', 'err'); return; }
        await api('/api/holidays', 'POST', { date:d, label:l });
        toast('Đã thêm ngày lễ', 'ok'); await refreshAll();
        break;
      }
      case 'del-hol':
        if (!confirm('Xác nhận xóa ngày lễ ' + fmtDate(el.dataset.date) + '?')) return;
        await api('/api/holidays?date=' + encodeURIComponent(el.dataset.date), 'DELETE');
        await refreshAll();
        break;
      case 'save-sched': {
        const s = (S.schedules || []).find(x => x.job_name === el.dataset.job);
        if (!s) break;
        const copy = { ...s, run_time: document.getElementById('sch_' + s.job_name).value };
        await api('/api/schedules', 'POST', copy);
        toast('Đã lưu lịch chạy', 'ok'); await refreshAll();
        break;
      }

      case 'save-channel':
        await api('/api/channels', 'POST', {
          priority: document.getElementById('ch_pri').value, channel_type: document.getElementById('ch_type').value,
          owner_pattern: document.getElementById('ch_owner').value || '*', target: document.getElementById('ch_target').value,
          secret_env_var: document.getElementById('ch_env').value, dedup_minutes: +document.getElementById('ch_dedup').value || 0, enabled: 1
        });
        toast('Đã lưu kênh thông báo', 'ok'); await refreshAll();
        break;
      case 'del-channel':
        if (!confirm('Xác nhận xóa kênh thông báo này?')) return;
        await api('/api/channels?id=' + Number(el.dataset.id), 'DELETE');
        toast('Đã xóa kênh thông báo', 'ok'); await refreshAll();
        break;

      case 'save-connection': {
        if (!_validateConnForm(true)) return;
        const dbType = document.getElementById('conn_db_type').value;
        const dbVal = document.getElementById('conn_database').value.trim();
        const isLocal = (dbType === 'sqlite' || dbType === 'duckdb');
        await api('/api/connections', 'POST', {
          conn_id: document.getElementById('conn_id').value.trim(),
          description: document.getElementById('conn_desc').value.trim(),
          db_type: dbType, domain: document.getElementById('conn_domain').value.trim() || 'an_sinh',
          host: isLocal ? '' : document.getElementById('conn_host').value.trim(),
          port: isLocal ? 0 : Number(document.getElementById('conn_port').value || 0),
          database_name: dbType === 'sqlite' ? '' : dbVal, local_sqlite_path: isLocal ? dbVal : '',
          schema_name: isLocal ? '' : document.getElementById('conn_schema').value.trim(),
          auth_env_var: isLocal ? '' : document.getElementById('conn_secret_env').value.trim(), enabled: 1
        });
        document.getElementById('connTestBox')?.classList.add('hidden');
        toast('Đã lưu kết nối CSDL', 'ok'); await refreshAll();
        break;
      }
      case 'test-form-connection': {
        if (!_validateConnForm(false)) return;
        const dbType = document.getElementById('conn_db_type').value;
        const dbVal = document.getElementById('conn_database').value.trim();
        const isLocal = (dbType === 'sqlite' || dbType === 'duckdb');
        const res = await api('/api/connections/test', 'POST', {
          conn_id: document.getElementById('conn_id').value.trim(), db_type: dbType,
          host: isLocal ? '' : document.getElementById('conn_host').value.trim(),
          port: isLocal ? 0 : Number(document.getElementById('conn_port').value || 0),
          database_name: dbVal, local_sqlite_path: isLocal ? dbVal : ''
        });
        const box = document.getElementById('connTestBox');
        box.className = `banner mt-3 ${res.ok ? 'ok' : 'warn'}`;
        box.textContent = `${res.db_type}: ${res.message || res.error || ''}`;
        break;
      }
      case 'test-conn': {
        const res = await api('/api/connections/test', 'POST', { conn_id: el.dataset.cid });
        const box = document.getElementById('connTestBox');
        box.className = `banner mt-3 ${res.ok ? 'ok' : 'warn'}`;
        box.textContent = `${el.dataset.cid} (${res.db_type}): ${res.message || res.error || (res.ok ? 'Sẵn sàng' : 'Chưa kết nối')}`;
        break;
      }
      case 'edit-conn': {
        const c = (S.connections || []).find(x => x.conn_id === el.dataset.cid);
        if (!c) break;
        document.getElementById('conn_id').value = c.conn_id || '';
        document.getElementById('conn_desc').value = c.description || '';
        document.getElementById('conn_db_type').value = c.db_type || 'sqlite';
        onConnDialectChange(false);
        document.getElementById('conn_domain').value = c.domain || 'an_sinh';
        document.getElementById('conn_host').value = c.host || '';
        document.getElementById('conn_port').value = c.port || 0;
        document.getElementById('conn_database').value = c.local_sqlite_path || c.database_name || '';
        document.getElementById('conn_schema').value = c.schema_name || '';
        document.getElementById('conn_secret_env').value = c.auth_env_var || '';
        break;
      }
      case 'del-conn':
        if (!confirm(`Xác nhận xóa kết nối '${el.dataset.cid}'?`)) return;
        await api('/api/connections?id=' + encodeURIComponent(el.dataset.cid), 'DELETE');
        toast('Đã xóa kết nối', 'ok'); await refreshAll();
        break;
      case 'preview-conn-sql': {
        document.getElementById('dryDbType').value = el.dataset.db;
        const domTbl = (S.tables || []).find(t => (t.domain || 'an_sinh') === el.dataset.domain);
        if (domTbl) document.getElementById('dryTable').value = domTbl.table_name;
        await runDrySql();
        break;
      }
      case 'run-dry-sql': await runDrySql(); break;
      case 'save-sources':
        await api('/api/sources', 'POST', JSON.parse(document.getElementById('sourcesJson').value));
        toast('Đã lưu khai báo nguồn dữ liệu', 'ok'); await refreshAll();
        break;

      case 'save-llm-cfg':
        await api('/api/ai/llm-config', 'POST', { api_url: document.getElementById('llm_url').value, model: document.getElementById('llm_model').value });
        toast('Đã lưu cấu hình LLM', 'ok'); await refreshAll();
        break;
      case 'run-ml-now': {
        const r = await api('/api/ai/ml-run', 'POST', {});
        document.getElementById('aiMlBox').innerHTML = `
          <div><b>Phân loại cảnh báo:</b> hoạt động=${r.alert_classifier.active ? 'Có' : 'Chưa'}, mẫu=${r.alert_classifier.n}</div>
          <div><b>Đa chiều Tier 1 (${fmtDate(r.latest_day)}):</b> ${Object.entries(r.multivariate_tier1 || {}).map(([t, v]) => `${esc(t)}: ${esc(LBL[v.status] || v.status)}`).join(' · ')}</div>
          <div><b>Dự báo chuỗi mới:</b> <span class="code">${esc((r.cross_series.monitors || []).join(', '))}</span></div>
          <div><b>Dự báo giờ xong:</b> hoạt động=${r.ml_eta.active ? 'Có' : 'Chưa'} (ML MAE=${r.ml_eta.ml_mae_min ?? '–'} · Tuyến tính=${r.ml_eta.linear_mae_min ?? '–'})</div>`;
        toast('Đã hoàn tất đánh giá 4 mô hình ML', 'ok');
        break;
      }

      case 'load-run-report': await loadRunReport(); break;
      case 'toggle-raw-md':
        SHOW_RAW_MD = !SHOW_RAW_MD;
        document.getElementById('runReportHtml')?.classList.toggle('hidden', SHOW_RAW_MD);
        document.getElementById('runReportBox')?.classList.toggle('hidden', !SHOW_RAW_MD);
        document.getElementById('rawMdBtn').textContent = SHOW_RAW_MD ? 'Xem bản định dạng' : 'Xem Markdown gốc';
        break;
      case 'load-all-domains': {
        if (!confirm('Xác nhận sinh lại dữ liệu giả lập 45 ngày cho cả 5 lĩnh vực mới trong kho thử nghiệm?')) return;
        toast('Đang sinh dữ liệu 5 lĩnh vực (45 ngày)...');
        const res = await api('/api/domains/load', 'POST', { days: 45 });
        toast(`Đã sinh ${(res.domains || []).length} lĩnh vực (+${res.metric_points_added || 0} điểm)`, 'ok');
        await refreshAll();
        break;
      }
      case 'load-single-domain': {
        if (!confirm(`Xác nhận sinh lại dữ liệu giả lập 45 ngày cho lĩnh vực '${el.dataset.domain}'?`)) return;
        toast(`Đang sinh dữ liệu lĩnh vực ${el.dataset.domain}...`);
        const res = await api('/api/domains/load', 'POST', { domains:[el.dataset.domain], days:45 });
        toast(`Đã sinh ${el.dataset.domain}: +${res.metric_points_added || 0} điểm`, 'ok');
        await refreshAll();
        break;
      }
      case 'trigger-advance': {
        const days = +document.getElementById('advDays').value || 1;
        const fault = document.getElementById('advFault').value || null;
        if (!confirm(`Xác nhận nạp thử ${days} ngày dữ liệu${fault ? ' kèm kịch bản lỗi ' + fault : ''}?`)) return;
        const res = await api('/api/run', 'POST', { mode:'advance', days, fault });
        document.getElementById('runSummary').textContent = JSON.stringify(res, null, 2);
        toast(`Đã nạp thử ${days} ngày dữ liệu`, 'ok'); await refreshAll();
        break;
      }
      case 'trigger-run': {
        const mode = el.dataset.mode;
        if (!confirm(`Xác nhận chạy thử chu kỳ '${mode}'?`)) return;
        const res = await api('/api/run', 'POST', { mode });
        document.getElementById('runSummary').textContent = JSON.stringify(res, null, 2);
        toast(`Hoàn tất chạy thử ${mode}`, 'ok'); await refreshAll();
        break;
      }
    }
  } catch (err) {
    toast(err.message || 'Thao tác thất bại', 'err');
  } finally {
    el.removeAttribute('aria-busy');
  }
});

document.addEventListener('change', async (ev) => {
  const el = ev.target.closest('[data-change-action]');
  if (!el) return;
  try {
    switch (el.dataset.changeAction) {
      case 'shift-domain': renderShift(); break;
      case 'grid-home': localStorage.setItem('dq_home', gridHome.checked ? 'grid' : 'overview'); break;
      case 'af-window': await loadAfGrid(false); break;
      case 'af-mon-sel': {
        const opt = el.selectedOptions[0];
        if (opt) loadLevel3Chart(opt.dataset.mid, opt.dataset.seg || '', 'afInspChartBox', 'afInspChartMeta', null, null, null);
        break;
      }
      case 'render-incidents': renderIncidents(); break;
      case 'render-monitors': renderMonitors(); break;
      case 'toggle-mon': {
        const m = (S.monitors || []).find(x => x.monitor_id === el.dataset.mid);
        if (m) { await api('/api/monitors', 'POST', { ...m, enabled: el.checked ? 1 : 0 }); await refreshAll(); }
        break;
      }
      case 'mon-method-change': renderMonParamFields(); break;
      case 'load-lineage-domain':
        LIN_DOMAIN = el.value || ''; LIN_SELECTED = '';
        S.lineage = await api('/api/lineage-health' + (LIN_DOMAIN ? '?domain=' + encodeURIComponent(LIN_DOMAIN) : ''));
        renderLineage();
        break;
      case 'refresh-all': await refreshAll(); break;
      case 'load-unit-heatmap': await loadUnitHeatmap(); break;
      case 'load-unit-heatmap-day': await loadUnitHeatmap(el.value); break;
      case 'conn-dialect': onConnDialectChange(true); break;
      case 'run-dry-sql': await runDrySql(); break;
      case 'load-run-report': await loadRunReport(); break;
      case 'dw-plan-pick': openIncDrawer(ACTIVE_INC_DRAWER.id, 'ai', Number(el.value)); break;
    }
  } catch (err) {
    toast(err.message || 'Lỗi xử lý thay đổi', 'err');
  }
});

document.addEventListener('input', (ev) => {
  if (ev.target.id === 'quickSearch') { renderQuickSearch(ev.target.value); return; }
  const el = ev.target.closest('[data-input-action]');
  if (!el) return;
  if (el.dataset.inputAction === 'exp-search') { EXP_QUERY = el.value; renderExploreTree(); }
  else if (el.dataset.inputAction === 'render-incidents') renderIncidents();
  else if (el.dataset.inputAction === 'render-monitors') renderMonitors();
});

document.addEventListener('mousemove', (ev) => {
  const pt = ev.target.closest('.chart-pt');
  const tip = document.getElementById('chartTip');
  if (!pt || !tip) { if (tip && tip.style.display === 'block') tip.style.display = 'none'; return; }
  const data = chartData.get(pt.closest('svg')?.parentElement);
  if (!data) return;
  const CHART_METRIC = data.metric;
  const p = data.pts[Number(pt.dataset.ptIdx)];
  if (!p) return;
  const loStr = p.lo != null ? fmtMetricVal(RATE_METRICS.has(CHART_METRIC) ? Math.max(0, p.lo) : p.lo, CHART_METRIC) : '';
  const hiStr = p.hi != null ? fmtMetricVal(RATE_METRICS.has(CHART_METRIC) ? Math.min(1, p.hi) : p.hi, CHART_METRIC) : '';
  tip.innerHTML = `<b class="nowrap">${fmtDate(p.observed_for)}</b> (${esc(LBL[p.status] || p.status)})<br>Giá trị: <b>${fmtMetricVal(p.value, CHART_METRIC)}</b>` +
    (p.lo != null ? `<br>Dải dự báo: [${loStr}, ${hiStr}]` : '') +
    (p.detail ? `<br><span>${esc(p.detail)}</span>` : '');
  tip.style.left = (ev.clientX + 14) + 'px';
  tip.style.top = (ev.clientY - 12) + 'px';
  tip.style.display = 'block';
});

// D03, D10. Một điểm dừng Tab trên lưới, mũi tên chỉ di chuyển focus.
function revealCell(focus) {
  const cell = document.querySelector('#afGridBox button.selected');
  if (!cell || currentPage() !== 'grid') return;
  if (focus) cell.focus({preventScroll:true});
  cell.scrollIntoView({block:'nearest',inline:'nearest'});
}
function moveGrid(ev) {
  const cell = ev.target;
  const ix = S.grid.days.indexOf(cell.dataset.day);
  const rows = _filteredGridRows(S.gridAllRows);
  const iy = rows.findIndex(r => r.table_name === cell.dataset.table);
  const next = {ArrowLeft:[ix-1,iy], ArrowRight:[ix+1,iy], ArrowUp:[ix,iy-1],
    ArrowDown:[ix,iy+1], Home:[0,iy], End:[S.grid.days.length-1,iy]}[ev.key];
  if (!next) return;
  ev.preventDefault();
  const [x,y] = next;
  if (!rows[y] || !S.grid.days[x]) return;
  const target = document.querySelector(`#afGridBox button[data-table="${CSS.escape(rows[y].table_name)}"][data-day="${CSS.escape(S.grid.days[x])}"]`);
  if (!target) return;
  cell.tabIndex = -1;
  target.tabIndex = 0;
  target.focus();
}
document.getElementById('drawer').addEventListener('input', () => { drawerDirty = true; });
window.addEventListener('beforeunload', ev => {
  if (drawerDirty) { ev.preventDefault(); ev.returnValue = true; }
});
function trapDrawer(ev) {
  const controls = [...document.querySelectorAll('#drawer button, #drawer input, #drawer select, #drawer textarea, #drawer summary, #drawer a[href]')]
    .filter(c => !c.disabled && c.offsetWidth);
  if (ev.shiftKey && ev.target === controls[0]) { ev.preventDefault(); controls.at(-1)?.focus(); }
  if (!ev.shiftKey && ev.target === controls.at(-1)) { ev.preventDefault(); controls[0]?.focus(); }
}


document.addEventListener('keydown', (ev) => {
  if (ev.target.matches('#afGridBox button')) moveGrid(ev);
  if (!document.getElementById('drawer').inert && ev.key === 'Tab') trapDrawer(ev);
  if (document.getElementById('drawer').inert && (ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'k') {
    ev.preventDefault();
    const inp = document.getElementById('quickSearch');
    if (inp) { inp.focus(); inp.select(); }
  }
  if (ev.key === 'Escape') {
    if (!document.getElementById('drawer').inert) closeDrawer(true);
    else if (document.body.classList.contains('mobile-nav-open')) { closeMobileNav(); document.querySelector('.nav-toggle').focus(); }
    else if (ev.target.closest('#afInspector')) revealCell(true);
    document.getElementById('quickSearchDrop').classList.add('hidden');
  }
  if (['Enter',' '].includes(ev.key) && ev.target.matches('tr[tabindex], [role="button"][tabindex]')) {
    ev.preventDefault(); ev.target.click();
  }
});

window.addEventListener('hashchange', () => {
  if (!document.getElementById('drawer').inert && !closeDrawer(true)) {
    const visible = document.querySelector('main > section:not(.hidden)');
    if (visible) history.pushState(null,'','#' + visible.id.slice(2));
    return;
  }
  const restore = currentPage() === 'grid' && history.state && S.grid;
  const previousDays = document.getElementById('afWindow').value;
  if (restore) restoreGrid();
  go(currentPage());
  if (restore) loadAfGrid(previousDays === document.getElementById('afWindow').value)
    .then(() => revealCell(true)).catch(err => toast(err.message, 'err'));
  else if (currentPage() === 'grid') revealCell(true);
});
// Đồng hồ dùng mốc máy chủ. Không tải lại biểu mẫu đang nhập.
setInterval(() => {
  if (!serverTime || document.hidden || !document.getElementById('drawer').inert) return;
  if (!['overview','handover'].includes(currentPage())) return;
  const active = document.activeElement;
  const queue = document.getElementById('shiftQueue');
  const y = queue.scrollTop;
  renderShift();
  queue.scrollTop = y;
  if (!active?.isConnected && active?.dataset) {
    const {filter,id} = active.dataset;
    if (filter) document.querySelector(`[data-filter="${CSS.escape(filter)}"]`)?.focus({preventScroll:true});
    if (id) document.querySelector(`main section:not(.hidden) [data-id="${CSS.escape(id)}"]`)?.focus({preventScroll:true});
  }
},60000);
restoreGrid();
go(currentPage());
refreshAll().catch(err => toast(err.message, 'err'));
