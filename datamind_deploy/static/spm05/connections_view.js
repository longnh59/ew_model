/* Kết nối dữ liệu: khai báo, kiểm tra và quản lý kết nối trên MỘT trang. Kết quả kiểm tra hiện trong hộp thoại (RULE-01). */
(function (global) {
  "use strict";

  const FILE_TYPES = ["sqlite", "duckdb"];

  // ---- Hộp thoại kiểm tra kết nối: từng bước, nguyên nhân, danh sách bảng
  function stepsHtml(r) {
    const badge = { PASS: ["PASS", "Đạt"], FAIL: ["FAIL", "Lỗi"], WARN: ["WARN", "Lưu ý"], SKIP: ["SKIP", "Chưa chạy"] };
    return `<ol class="probe-steps">${(r.steps || []).map(s => `<li data-probe-step="${UI.esc(s.key)}" data-probe-status="${UI.esc(s.status)}">
      ${UI.statusBadge(...(badge[s.status] || ["UNKNOWN", s.status]))}<div><strong>${UI.esc(s.label)}</strong><div class="small muted">${UI.esc(s.detail)}</div></div></li>`).join("")}</ol>`;
  }

  function tablesHtml(tables, total, canMonitor) {
    if (!tables.length) return '<p class="small muted">Không có bảng nào trong phạm vi tài khoản này đọc được.</p>';
    return `<h3 class="card-title">Bảng đọc được (${UI.esc(tables.length)}/${UI.esc(total)})</h3>
      <div class="table-wrap probe-tables"><table class="data-table"><thead><tr><th scope="col">Bảng</th><th scope="col">Số cột</th>${canMonitor ? '<th scope="col">Thao tác</th>' : ""}</tr></thead>
      <tbody>${tables.map((t, i) => `<tr><td class="mono small" title="${UI.esc((t.columns || []).map(c => c.name).join(", "))}">${UI.esc((t.schema ? t.schema + "." : "") + t.table)}</td><td class="tabular">${UI.esc((t.columns || []).length)}</td>
        ${canMonitor ? `<td><button type="button" class="btn btn-sm" data-probe-monitor="${i}">Tạo giám sát</button></td>` : ""}</tr>`).join("")}</tbody></table></div>`;
  }

  async function probePopup(o) {
    const modal = UI.openModal(o.title, '<p role="status">Đang kiểm tra…</p>', '<button type="button" class="btn" data-close-modal>Đóng</button>');
    const body = modal.querySelector(".modal-body");
    const footer = modal.querySelector(".modal-footer");
    let r;
    try { r = await o.run(); }
    catch (err) {
      if (!modal.isConnected) return;
      const p = err.payload || {};
      if (p.field && o.onField) { UI.closeModal(); o.onField(p.field, err.message); return; }
      body.innerHTML = `<div class="inline-error" role="alert">${UI.esc(err.message)}</div>`;
      return;
    }
    if (o.done) o.done(r);
    if (!modal.isConnected) return;
    const tables = r.tables || [];
    body.innerHTML = `<div class="stack-md" data-probe-result="${r.ok ? "ok" : "fail"}">
      <div role="status">${UI.statusBadge(r.ok ? "PASS" : "FAIL", r.ok ? "Kết nối dùng được" : "Chưa kết nối được")}</div>
      ${r.ok ? "" : `<div class="notice-box"><strong>${UI.esc(r.cause || r.error)}</strong></div>`}
      ${(r.steps || []).length ? stepsHtml(r) : ""}
      ${r.ok ? tablesHtml(tables, r.table_total, !!o.onMonitor) : ""}
      ${r.technical_detail ? `<details><summary class="small">Chi tiết kỹ thuật</summary><pre class="mono xs probe-detail">${UI.esc(r.technical_detail)}</pre></details>` : ""}
    </div>`;
    body.querySelectorAll("[data-probe-monitor]").forEach(b => b.addEventListener("click", () => { UI.closeModal(); o.onMonitor(tables[Number(b.dataset.probeMonitor)]); }));
    if (r.ok && o.onSave) footer.insertAdjacentHTML("beforeend", '<button type="button" class="btn btn-primary" id="probeSave">Lưu kết nối</button>');
    if (!r.ok && r.field && o.onField) footer.insertAdjacentHTML("beforeend", '<button type="button" class="btn btn-primary" id="probeFix">Sửa thông tin</button>');
    footer.querySelector("#probeSave")?.addEventListener("click", () => { UI.closeModal(); o.onSave(); });
    footer.querySelector("#probeFix")?.addEventListener("click", () => { UI.closeModal(); o.onField(r.field, r.cause); });
    (footer.querySelector(".btn-primary") || footer.querySelector("button")).focus();
  }

  function connStatus(c) {
    if (!c.enabled) return ["INACTIVE", "Đã tắt"];
    if (c.access_status === "VERIFIED_LOCAL" || c.access_status === "VERIFIED_REMOTE") return ["PASS", "Dùng được"];
    if (c.access_status === "ACCESS_FAILED") return ["FAIL", "Lỗi kết nối"];
    if (c.access_status === "UNVERIFIED_MISSING_DRIVER") return ["WARN", "Thiếu trình điều khiển"];
    return ["NOT_EVALUATED", "Chưa kiểm tra"];
  }

  async function render(container, state, navigate) {
    const page = document.createElement("div");
    page.className = "stack-md";
    page.innerHTML = UI.skeletonBlock(3);
    container.replaceChildren(page);
    const find = s => page.querySelector(s);
    const reload = () => render(container, state, navigate);
    let data;
    try { data = await API.get("/api/v2/sources"); }
    catch (err) { page.innerHTML = UI.errorState(err.message, "data-retry"); find("[data-retry]").addEventListener("click", reload); return; }
    if (!page.isConnected) return;
    const flags = data.permissions || {};
    const manage = !!flags.can_manage;
    const monitor = !!flags.can_monitor || (state.user.permissions || []).includes("configure_monitor");
    const sources = data.connections || [];
    const drivers = data.supported_dialects || [];
    const mappings = (data.mappings || []).filter(m => m.status !== "ROLLED_BACK");
    const label = t => (drivers.find(d => d.db_type === t) || {}).label || t;

    page.innerHTML = `
      <div class="page-header">
        <div><h1>Kết nối dữ liệu</h1>
          <p class="page-subtitle" id="sourceAccess">${manage ? "Khai báo cơ sở dữ liệu cần giám sát. Kết nối ở đây chỉ đọc; sửa dữ liệu dùng tài khoản riêng ở trang Job sửa dữ liệu." : "Bạn xem được kết nối và bảng. Cần thêm kết nối mới thì gửi yêu cầu cho quản trị viên, không gửi kèm mật khẩu."}</p></div>
        ${manage ? `<div class="row-wrap"><button type="button" class="btn btn-primary" id="newDatabase" aria-expanded="false" aria-controls="dbForm">Thêm kết nối</button>
          <button type="button" class="btn" id="btnOpenOmImport" aria-expanded="false" aria-controls="omImportPanel">Liên kết bảng OpenMetadata</button></div>` : ""}
      </div>
      ${manage ? formHtml(drivers) + omImportPanelHtml(sources) : ""}
      <section class="card stack-sm">
        <h2 class="card-title">Kết nối (${sources.length})</h2>
        ${sources.length ? `<div class="table-wrap"><table class="data-table sources-table">
          <thead><tr><th scope="col">Tên</th><th scope="col">Cơ sở dữ liệu</th><th scope="col">Trạng thái</th><th scope="col">Giám sát</th><th scope="col">Thao tác</th></tr></thead>
          <tbody>${sources.map(c => {
            const cfg = c.config || {};
            const id = UI.esc(c.conn_id);
            const address = cfg.path || [cfg.host, cfg.port].filter(Boolean).join(":") + (cfg.database ? "/" + cfg.database : "");
            const [st, txt] = connStatus(c);
            return `<tr data-conn-row="${id}">
              <td><strong title="${id}">${UI.esc(c.name)}</strong></td>
              <td>${UI.esc(label(c.db_type))}${manage ? `<div class="mono xs muted source-addr" title="${UI.esc(address)}">${UI.esc(address)}</div>` : ""}</td>
              <td data-source-status>${UI.statusBadge(st, txt)}${c.last_verified_at ? `<div class="xs muted">Kiểm tra ${UI.esc(UI.time(c.last_verified_at))}</div>` : ""}</td>
              <td class="tabular">${UI.esc(c.monitor_count ?? "—")}</td>
              <td><div class="row-wrap">
                ${monitor && c.enabled ? `<button type="button" class="btn btn-sm btn-primary" data-db-monitor="${id}">Tạo giám sát</button>` : ""}
                ${flags.can_discover && c.enabled ? `<button type="button" class="btn btn-sm" data-db-disc="${id}">Xem bảng</button>` : ""}
                ${manage ? UI.menu("Khác", `<button type="button" data-db-test="${id}">Kiểm tra lại</button><button type="button" data-db-edit="${id}">Sửa</button>
                  ${c.is_file_db ? "" : `<button type="button" data-db-password="${id}">Đổi mật khẩu</button>`}
                  <button type="button" data-db-state="${c.enabled ? "disable" : "enable"}" data-conn="${id}">${c.enabled ? "Tắt" : "Bật"}</button>
                  <button type="button" class="menu-danger" data-db-state="delete" data-conn="${id}">Xóa</button>`, `Thao tác khác với ${c.name}`) : ""}
              </div></td></tr>`;
          }).join("")}</tbody></table></div>` : UI.emptyState("Chưa có kết nối", manage ? "Bấm Thêm kết nối để bắt đầu." : "Liên hệ quản trị viên để khai báo.")}
      </section>
      ${mappings.length ? `<details class="card"><summary>Bảng đã liên kết với OpenMetadata (${mappings.length})</summary>
        <div class="table-wrap"><table class="data-table"><thead><tr><th scope="col">Bảng trong OpenMetadata</th><th scope="col">Miền và chủ sở hữu</th><th scope="col">Đọc qua</th><th scope="col">Thao tác</th></tr></thead>
        <tbody>${mappings.map(m => `<tr><td class="mono xs"><strong>${UI.esc(m.fqn)}</strong></td>
          <td class="small">${UI.esc(m.domain ? UI.unitVi(m.domain) : "Chưa có miền")}<div class="xs muted">${UI.esc((m.owners || []).join(", ") || "Chưa có chủ sở hữu")}</div></td>
          <td class="small">${UI.esc((sources.find(c => c.conn_id === m.conn_id) || {}).name || m.conn_id || "—")}<div class="mono xs muted">${UI.esc([m.physical_schema, m.physical_table].filter(Boolean).join("."))}</div></td>
          <td><div class="row-wrap">${monitor ? `<button type="button" class="btn btn-sm" data-map-monitor="${UI.esc(m.mapping_id)}">Tạo giám sát</button>` : ""}
            ${manage ? `<button type="button" class="btn btn-sm" data-map-rollback="${UI.esc(m.mapping_id)}">Gỡ liên kết</button>` : ""}</div></td></tr>`).join("")}</tbody></table></div></details>` : ""}`;

    const conn = id => sources.find(c => c.conn_id === id);
    const startMonitor = (connId, extra) => {
      state.wizard = Object.assign(state.newWizard(), { conn_id: connId, db_type: (conn(connId) || {}).db_type || "" }, extra || {});
      navigate("monitor_config", { tab: "wizard" });
    };
    const on = (sel, fn) => page.querySelectorAll(sel).forEach(b => b.addEventListener("click", () => fn(b)));
    const onTable = id => monitor && conn(id)?.enabled ? t => startMonitor(id, { schema_name: t.schema || "", table_name: t.table }) : null;

    const form = manage ? bindForm(page, drivers, reload, { startMonitor, monitor }) : null;
    if (manage) bindOmImportPanel(page, sources, reload);
    on("[data-db-monitor]", b => startMonitor(b.dataset.dbMonitor));
    on("[data-map-monitor]", b => {
      const m = mappings.find(x => x.mapping_id === b.dataset.mapMonitor);
      startMonitor(m.conn_id, { mapping_id: m.mapping_id, asset_fqn: m.fqn, schema_name: m.physical_schema || "", table_name: m.physical_table || "" });
    });
    on("[data-db-disc]", b => probePopup({
      title: "Bảng trong " + conn(b.dataset.dbDisc).name, onMonitor: onTable(b.dataset.dbDisc),
      run: async () => {
        const r = await API.post(`/api/v2/config/databases/${encodeURIComponent(b.dataset.dbDisc)}/discover`, { limit: 200, offset: 0, live_access: true });
        return { ok: r.ok, cause: r.error, tables: r.tables || [], table_total: r.total ?? (r.tables || []).length };
      },
    }));
    on("[data-db-test]", b => probePopup({
      title: "Kiểm tra " + conn(b.dataset.dbTest).name, onMonitor: onTable(b.dataset.dbTest),
      run: () => API.post(`/api/v2/config/databases/${encodeURIComponent(b.dataset.dbTest)}/probe`, {}),
      onField: (f, msg) => form.edit(conn(b.dataset.dbTest), f, msg),
      done: r => {
        const cell = find(`[data-conn-row="${CSS.escape(b.dataset.dbTest)}"] [data-source-status]`);
        if (cell) cell.innerHTML = UI.statusBadge(r.ok ? "PASS" : "FAIL", r.ok ? "Dùng được" : "Lỗi kết nối") + '<div class="xs muted">Vừa kiểm tra</div>';
      },
    }));
    on("[data-db-edit]", b => form.edit(conn(b.dataset.dbEdit)));
    on("[data-db-password]", b => form.edit(conn(b.dataset.dbPassword), "password"));
    on("[data-db-state]", b => {
      const c = conn(b.dataset.conn), act = b.dataset.dbState;
      const run = async () => {
        try {
          await API.post(`/api/v2/config/databases/${encodeURIComponent(c.conn_id)}/state`, { action: act });
          UI.showToast({ enable: "Đã bật ", disable: "Đã tắt ", delete: "Đã xóa " }[act] + c.name, "success");
          reload();
        } catch (err) {
          const using = (err.payload || {}).monitors || [];
          UI.openModal("Chưa " + { enable: "bật", disable: "tắt", delete: "xóa" }[act] + " được " + c.name,
            `<p>${UI.esc(err.message)}</p>${using.length ? `<ul>${using.map(m => `<li>${UI.esc(m.name)} <span class="mono xs muted">${UI.esc(m.monitor_id)}</span></li>`).join("")}</ul>` : ""}`,
            '<button type="button" class="btn" data-close-modal>Đóng</button>');
        }
      };
      if (act === "enable") run();
      else if (act === "disable") UI.confirmDialog("Tắt kết nối " + c.name + "?", c.monitor_count ? `${c.monitor_count} giám sát đang dùng kết nối này sẽ tạm ngừng đo cho tới khi bật lại.` : "Chưa có giám sát nào dùng kết nối này.", run, "Tắt kết nối");
      else UI.confirmDialog("Xóa kết nối " + c.name + "?", "Cấu hình và mật khẩu đã lưu sẽ bị xóa. Không khôi phục được.", run, "Xóa kết nối");
    });
    on("[data-map-rollback]", b => UI.confirmDialog("Gỡ liên kết bảng?", "Giám sát đang chạy không bị xóa.", async () => {
      try {
        await API.post(`/api/v2/sources/mappings/${encodeURIComponent(b.dataset.mapRollback)}/rollback`, { reason: "Gỡ liên kết từ trang Kết nối dữ liệu" });
        UI.showToast("Đã gỡ liên kết", "success");
        reload();
      } catch (err) { UI.showToast(err.message, "error"); }
    }, "Gỡ liên kết"));
  }

  // ---- Biểu mẫu một trang
  function formHtml(drivers) {
    const f = (id, name, text, attrs, help) => `<div class="form-group"><label for="${id}">${text}</label><input class="input" id="${id}" name="${name}" ${attrs || ""}>
      <span class="inline-error" data-err="${name}"></span>${help ? `<span class="form-help">${help}</span>` : ""}</div>`;
    return `<form class="card stack-md is-hidden" id="dbForm" novalidate autocomplete="off">
      <h2 class="card-title" id="dbFormTitle">Thêm kết nối</h2>
      <div class="grid-2">
        ${f("dbName", "name", "Tên kết nối", 'required maxlength="120" placeholder="Kho dữ liệu bán hàng"')}
        <div class="form-group"><label for="dbType">Loại cơ sở dữ liệu</label>
          <select class="select" id="dbType" name="db_type">${drivers.map(d => `<option value="${UI.esc(d.db_type)}">${UI.esc(d.label)}</option>`).join("")}</select>
          <span class="inline-error" data-err="db_type"></span><span id="dbDriver" class="form-help" role="status"></span></div>
      </div>
      <div id="dbFile">${f("dbPath", "path", "Đường dẫn tệp trên máy chủ ứng dụng", "")}</div>
      <fieldset class="plain-fieldset stack-md" id="dbRemote">
        <div class="grid-2">
          ${f("dbHost", "host", "Máy chủ", 'placeholder="db.congty.vn"')}
          ${f("dbPort", "port", "Cổng", 'type="number" min="1" max="65535"')}
          ${f("dbDatabase", "database", "Tên database")}
          ${f("dbSchema", "schema", "Schema (không bắt buộc)")}
          ${f("dbUser", "username", "Tài khoản", 'autocomplete="off"', "Dùng tài khoản chỉ có quyền đọc.")}
          ${f("dbPassword", "password", "Mật khẩu", 'type="password" autocomplete="new-password"', '<span id="dbPasswordHelp"></span>')}
        </div>
      </fieldset>
      <details id="dbAdvanced"><summary>Tùy chọn nâng cao</summary><div class="grid-3">
        ${f("dbConc", "max_concurrency", "Số truy vấn cùng lúc", 'type="number" min="1" max="16" value="2"')}
        ${f("dbTimeout", "query_timeout_s", "Chờ tối đa (giây)", 'type="number" min="0.1" max="300" step="0.1" value="5"')}
        ${f("dbPassEnv", "password_env", "Lấy mật khẩu từ biến môi trường", 'placeholder="DQ_SRC_DB_PASSWORD"', "Chỉ dùng khi máy chủ đã cấp sẵn mật khẩu theo cách này.")}
      </div></details>
      <div class="inline-error" data-err="_" role="alert"></div>
      <div class="row-wrap"><button type="submit" class="btn btn-primary" id="btnProbeDb">Kiểm tra kết nối</button>
        <button type="button" class="btn" id="btnAddDbConn">Lưu, kiểm tra sau</button>
        <button type="button" class="btn btn-ghost" id="dbCancel">Hủy</button></div>
    </form>`;
  }

  function bindForm(page, drivers, reload, ctx) {
    const get = id => page.querySelector("#" + id);
    const val = id => get(id).value.trim();
    const form = get("dbForm");
    let editing = null;
    let errField = "";

    const isFile = () => FILE_TYPES.includes(val("dbType"));
    const applyType = keepPort => {
      const d = drivers.find(x => x.db_type === val("dbType")) || {};
      get("dbRemote").classList.toggle("is-hidden", isFile());
      get("dbFile").classList.toggle("is-hidden", !isFile());
      if (!keepPort) get("dbPort").value = d.default_port || "";
      get("dbDriver").textContent = d.driver_installed ? "" : "Máy chủ ứng dụng chưa cài trình điều khiển cho loại này. Lưu được cấu hình nhưng chưa kết nối được.";
    };
    const open = c => {
      form.reset();
      editing = c || null;
      UI.fieldErrors(form, {});
      const cfg = (c || {}).config || {};
      get("dbFormTitle").textContent = c ? "Sửa kết nối " + c.name : "Thêm kết nối";
      get("dbType").disabled = !!c;
      if (c) {
        get("dbType").value = c.db_type;
        Object.entries({ dbName: c.name, dbPath: cfg.path, dbHost: cfg.host, dbPort: cfg.port || "", dbDatabase: cfg.database, dbSchema: cfg.schema, dbUser: cfg.username,
          dbConc: cfg.max_concurrency, dbTimeout: cfg.query_timeout_s, dbPassEnv: cfg.password_env }).forEach(([k, v]) => { get(k).value = v ?? ""; });
      }
      get("dbPasswordHelp").textContent = c && c.password_saved ? `Đã lưu lúc ${UI.time(c.password_updated_at)}. Để trống nếu không đổi.` : "Được mã hóa khi lưu và không hiển thị lại.";
      applyType(!!c);
      form.classList.remove("is-hidden");
      get("newDatabase").setAttribute("aria-expanded", "true");
      get("dbName").focus();
    };
    const close = () => {
      form.classList.add("is-hidden");
      form.reset();
      get("newDatabase").setAttribute("aria-expanded", "false");
      get("newDatabase").focus();
    };
    const showError = (field, msg) => { errField = field; UI.fieldErrors(form, { [field || "_"]: msg }); };
    const collect = () => {
      const errs = {};
      const need = (id, name, msg) => { if (!val(id)) errs[name] = msg; };
      need("dbName", "name", "Nhập tên kết nối.");
      const p = { name: val("dbName"), db_type: val("dbType"), read_only: true, max_concurrency: Number(val("dbConc") || 2), query_timeout_s: Number(val("dbTimeout") || 5) };
      if (editing) p.conn_id = editing.conn_id;
      if (isFile()) { need("dbPath", "path", "Nhập đường dẫn tệp."); p.path = val("dbPath"); }
      else {
        need("dbHost", "host", "Nhập tên hoặc địa chỉ máy chủ.");
        need("dbDatabase", "database", "Nhập tên database.");
        if (/[\s/@;=]/.test(val("dbHost"))) errs.host = "Chỉ nhập tên hoặc địa chỉ máy chủ, không kèm đường dẫn hay tài khoản.";
        Object.assign(p, { host: val("dbHost"), port: Number(val("dbPort")), database: val("dbDatabase"), schema: val("dbSchema"), username: val("dbUser"), password_env: val("dbPassEnv") });
        // mật khẩu không trim: khoảng trắng đầu/cuối có thể là một phần mật khẩu
        if (get("dbPassword").value) { p.password = get("dbPassword").value; p.password_env = ""; }
      }
      UI.fieldErrors(form, errs);
      return Object.keys(errs).length ? null : p;
    };
    const save = async verify => {
      const payload = collect();
      if (!payload) return;
      const buttons = form.querySelectorAll("button");
      buttons.forEach(b => { b.disabled = true; });
      try {
        const r = await API.post("/api/v2/config/databases", { ...payload, verify });
        await reload();
        const pr = r.probe;
        UI.showToast(!verify ? `Đã lưu ${payload.name}. Kết nối chưa được kiểm tra.` : (pr && pr.ok ? `Đã lưu ${payload.name}. Kết nối dùng được.` : `Đã lưu ${payload.name}, nhưng lần kiểm tra cuối chưa đạt.`), verify && !(pr && pr.ok) ? "warn" : "success");
      } catch (err) {
        buttons.forEach(b => { b.disabled = false; });
        showError((err.payload || {}).field, err.message);
      }
    };

    get("newDatabase").addEventListener("click", () => open(null));
    get("dbCancel").addEventListener("click", close);
    get("dbType").addEventListener("change", () => applyType(false));
    get("btnAddDbConn").addEventListener("click", () => save(false));
    form.addEventListener("keydown", ev => { if (ev.key === "Escape") { ev.stopPropagation(); close(); } });
    form.addEventListener("input", ev => { if (errField && ev.target.name === errField) { errField = ""; UI.fieldErrors(form, {}); } });
    form.addEventListener("submit", ev => {
      ev.preventDefault();
      const payload = collect();
      if (payload) probePopup({ title: "Kiểm tra " + payload.name, run: () => API.post("/api/v2/config/databases/probe", payload), onField: showError, onSave: () => save(true) });
    });
    return { edit: (c, field, msg) => { open(c); if (field) { if (msg) showError(field, msg); else form.querySelector(`[name="${CSS.escape(field)}"]`)?.focus(); } } };
  }

  function omImportPanelHtml(sources) {
    return `<section class="card stack-sm is-hidden" id="omImportPanel" aria-label="Trình nhập tài sản từ OpenMetadata">
      <div class="card-header">
        <h2 class="card-title">Liên kết bảng từ OpenMetadata</h2>
        <button type="button" class="btn btn-sm" id="omImportClose">Đóng</button>
      </div>
      <div class="grid-3">
        <div class="form-group">
          <label for="omPickConn">Kết nối dùng để đọc bảng</label>
          <select class="select" id="omPickConn">
            <option value="">Chọn kết nối</option>
            ${sources.map(c => `<option value="${UI.esc(c.conn_id)}" ${sources.length === 1 ? "selected" : ""}>${UI.esc(c.name)} (${UI.esc(c.db_type)})</option>`).join("")}
          </select>${UI.help("Phải là kết nối tới đúng cơ sở dữ liệu chứa các bảng này.")}
        </div>
        <div class="form-group">
          <label for="omPickSearch">Tìm bảng</label>
          <input type="search" class="input" id="omPickSearch" placeholder="Gõ tên bảng hoặc schema">
        </div>
        <div class="form-group">
          <label for="omPickService">Dịch vụ dữ liệu</label>
          <select class="select" id="omPickService"><option value="">Tất cả</option></select>
        </div>
      </div>
      <div class="row-wrap">
        <button type="button" class="btn btn-sm" id="omPrevPage" disabled>Trang trước</button>
        <span class="xs muted" id="omPageMeta">Chưa tải</span>
        <button type="button" class="btn btn-sm" id="omNextPage" disabled>Trang sau</button>
      </div>
      <div id="omPickerList" class="stack-sm"></div>
      <div id="omImportPreview" class="stack-sm" role="status"></div>
      <div class="row-wrap">
        <button type="button" class="btn btn-primary" id="omCommitBtn" disabled>Liên kết bảng đã chọn</button>
      </div>
    </section>`;
  }

  function bindOmImportPanel(page, sources, reload) {
    const get = id => page.querySelector("#" + id);
    const panel = get("omImportPanel");
    const openBtn = get("btnOpenOmImport");
    if (!panel || !openBtn) return;
    let curPage = 1;
    let lastPreview = null;
    const selected = new Map();

    const toggle = async open => {
      panel.classList.toggle("is-hidden", !open);
      openBtn.setAttribute("aria-expanded", String(open));
      if (open) {
        await loadServices();
        await loadTables(1);
        get("omPickSearch").focus();
      }
    };
    function syncBtn() {
      const n = selected.size;
      lastPreview = null;
      get("omImportPreview").innerHTML = n && !get("omPickConn").value ? '<p class="small">Chọn kết nối dùng để đọc các bảng này.</p>' : "";
      get("omCommitBtn").disabled = !n || !get("omPickConn").value;
      get("omCommitBtn").textContent = n ? `Liên kết ${n} bảng đã chọn` : "Liên kết bảng đã chọn";
    }
    async function loadServices() {
      try {
        const res = await API.get("/api/v2/sources/om-catalog?level=service&page=1&page_size=50");
        const sel = get("omPickService");
        sel.innerHTML = '<option value="">Tất cả</option>' + (res.items || []).map(s => `<option value="${UI.esc(s.service_name)}">${UI.esc(s.service_name)} (${UI.esc(s.table_count)})</option>`).join("");
      } catch (_err) { /* lỗi hiển thị ở loadTables */ }
    }
    async function loadTables(p) {
      curPage = p;
      const listEl = get("omPickerList");
      const metaEl = get("omPageMeta");
      const q = encodeURIComponent(get("omPickSearch").value.trim());
      const svc = encodeURIComponent(get("omPickService").value);
      listEl.innerHTML = UI.skeletonBlock(2);
      try {
        const res = await API.get(`/api/v2/sources/om-catalog?level=table&page=${p}&page_size=10&search=${q}&service_name=${svc}`);
        const items = res.items || [];
        metaEl.textContent = `Trang ${res.page} · ${items.length}/${res.total} bảng`;
        get("omPrevPage").disabled = res.page <= 1;
        get("omNextPage").disabled = !res.has_more;
        if (!items.length) {
          listEl.innerHTML = UI.emptyState("Không có bảng phù hợp", "Thử đổi từ khóa hoặc dịch vụ dữ liệu.");
          return;
        }
        listEl.innerHTML = `<div class="table-wrap"><table class="data-table">
          <thead><tr><th>Chọn</th><th>Bảng</th><th>Miền và chủ sở hữu</th><th>Liên kết</th></tr></thead>
          <tbody>${items.map(it => {
            const checked = selected.has(it.om_entity_id) ? "checked" : "";
            return `<tr>
              <td><input type="checkbox" data-om-pick="${UI.esc(it.om_entity_id)}" ${checked} aria-label="Chọn ${UI.esc(it.fqn)}"></td>
              <td class="mono xs"><strong>${UI.esc(it.fqn)}</strong><div class="muted">${UI.esc(it.service_name)} · ${UI.esc(it.schema_name)}</div></td>
              <td class="xs">${UI.esc(it.domain || "—")}<div class="muted">${UI.esc((it.owners || []).join(", ") || "Chưa có chủ sở hữu")}</div></td>
              <td>${UI.statusBadge(it.link_state === "LINKED" ? "PASS" : (it.link_state === "NOT_LINKED" ? "INFO" : "WARN"), ({LINKED:"Đã liên kết",NOT_LINKED:"Chưa liên kết"})[it.link_state] || it.link_state)}</td>
            </tr>`;
          }).join("")}</tbody></table></div>`;
        listEl.querySelectorAll("[data-om-pick]").forEach(cb => cb.addEventListener("change", () => {
          const item = items.find(x => x.om_entity_id === cb.dataset.omPick);
          if (cb.checked && item) selected.set(item.om_entity_id, item);
          else selected.delete(cb.dataset.omPick);
          syncBtn();
        }));
      } catch (err) {
        metaEl.textContent = "Không tải được danh mục";
        listEl.innerHTML = `<div class="inline-error">${UI.esc(err.message)}</div>`;
      }
    }

    openBtn.addEventListener("click", () => toggle(panel.classList.contains("is-hidden")));
    get("omImportClose").addEventListener("click", () => toggle(false));
    panel.addEventListener("keydown", ev => {
      if (ev.key === "Escape") { toggle(false); openBtn.focus(); }
    });
    let typing;
    get("omPickSearch").addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(() => loadTables(1), 300); });
    get("omPickService").addEventListener("change", () => loadTables(1));
    get("omPickConn").addEventListener("change", syncBtn);
    get("omPrevPage").addEventListener("click", () => loadTables(Math.max(1, curPage - 1)));
    get("omNextPage").addEventListener("click", () => loadTables(curPage + 1));

    // Một lần bấm: máy chủ so trước; chỉ dừng lại hỏi khi có bảng đổi tên hoặc xung đột
    const ACTION = { RENAME_DETECTED: "Đổi tên", CONFLICT_FQN_IN_USE: "Tên bảng đang gắn với mục khác", CONFLICT_TARGET_CHANGE: "Đang gắn với bảng vật lý khác", DUPLICATE_IN_REQUEST: "Chọn trùng" };
    get("omCommitBtn").addEventListener("click", async () => {
      const btn = get("omCommitBtn"), box = get("omImportPreview");
      const body = { conn_id: get("omPickConn").value, entities: Array.from(selected.values()) };
      btn.disabled = true;
      try {
        if (!lastPreview) {
          const r = await API.post("/api/v2/sources/om-import/preview", body), sm = r.summary || {};
          if (r.has_blocking_conflicts || sm.rename_count || sm.conflict_count) {
            box.innerHTML = `<div class="notice-box small"><strong>${r.has_blocking_conflicts ? "Chưa liên kết được. Bỏ chọn các bảng xung đột rồi thử lại." : "Có bảng đã đổi tên trên OpenMetadata. Kiểm tra rồi bấm Liên kết lần nữa."}</strong>
              <ul>${(r.items || []).filter(x => !["NEW_IMPORT", "NO_CHANGE"].includes(x.action)).map(x => `<li>${UI.esc(ACTION[x.action] || x.action)}: <span class="mono">${UI.esc(x.fqn)}</span>. ${UI.esc(UI.plain(x.message))}</li>`).join("")}</ul></div>`;
            lastPreview = r.has_blocking_conflicts ? null : r;
            btn.disabled = !!r.has_blocking_conflicts;
            return;
          }
          lastPreview = r;
        }
        const r = await API.post("/api/v2/sources/om-import/commit", { ...body, expected_versions: lastPreview.expected_versions, confirmed: true });
        UI.showToast(`Đã liên kết ${r.summary.imported_count} bảng. Mở mục Bảng đã liên kết để tạo giám sát.`, "success");
        await reload();
      } catch (err) {
        lastPreview = null;
        box.innerHTML = `<div class="inline-error" role="alert">${UI.esc(UI.plain(err.message))}</div>`;
        btn.disabled = false;
      }
    });
  }

  global.ConnectionsView = { render };
})(window);
