/* SP-M05 Application Router, Role-Aware Shell, Identity Switch Cache Clear & URL Hash Persistence */
(function () {
  "use strict";

  const state = {
    user: null,
    navigation: [],
    identities: [],
    currentView: "my_workspace",
    lastListView: "my_workspace",
    currentIncidentId: null,
    currentAssetFqn: null,
    incidentTab: "overview",
    aiPanelOpen: true,
    healthMode: "overview",
    healthDomain: "",
    monitorTab: "list",
    govTab: "ops",
    workspaceFilters: { scope: "all", search: "", priority: "", status: "", page: 1 },
    incidentFilters: { bucket: "all", search: "", priority: "" },
    wizard: {
      step: 1, conn_id: "", db_type: "sqlite", asset_fqn: "", table_name: "", discovered_tables: [],
      dq_code: "DQ-03", alert_code: "", name_vi: "", column_name: "", partition_col: "observed_for",
      watermark_col: "updated_at", batch_type: "D-1", baseline_days: 30, threshold: "", consecutive_n: 1,
      min_sample_size: 30, rule_spec: {}, metrics_csv: null, preview: null,
    },
  };

  function initIconsAndTheme() {
    document.getElementById("btnCollapseSidebar").innerHTML = UI.icon("menu");
    document.getElementById("globalSearchIcon").innerHTML = UI.icon("search");
    document.getElementById("btnNotifDrawer").innerHTML = UI.icon("bell");
    document.getElementById("btnThemeToggle").innerHTML = UI.icon("sun");
    const savedTheme = localStorage.getItem("spm05_theme") || "light";
    document.documentElement.setAttribute("data-theme", savedTheme);

    document.getElementById("btnCollapseSidebar").addEventListener("click", function () {
      document.getElementById("appShell").classList.toggle("sidebar-collapsed");
    });
    document.getElementById("btnThemeToggle").addEventListener("click", function () {
      const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      localStorage.setItem("spm05_theme", next);
    });
    document.getElementById("globalSearchInput").addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") {
        state.incidentFilters.search = ev.target.value;
        state.incidentFilters.bucket = "all";
        navigate("incident_center");
      }
    });
    document.getElementById("btnNotifDrawer").addEventListener("click", async function () {
      try {
        const ws = await API.get("/api/v2/my-workspace?scope=all&page=1&page_size=5");
        const p1s = (ws.items || []).filter(function (i) { return i.priority === "P1"; });
        UI.openDrawer("Trung tâm thông báo & Cảnh báo P1", `
          <div class="stack-sm">
            <p class="xs muted">Chỉ hiển thị thông báo thuộc phạm vi quyền hiện tại. Trạng thái gửi thật đọc từ Outbox F-56.</p>
            ${p1s.map(function (i) {
              return `<div class="card stack-sm">
                <div class="row-wrap">${UI.priorityBadge(i.priority)} ${UI.statusBadge(i.notification_status)}</div>
                <strong class="small">${UI.esc(i.incident_id)} · ${UI.esc(i.title)}</strong>
                <button type="button" class="btn btn-sm btn-primary" data-notif-open="${UI.esc(i.incident_id)}">Mở sự cố</button>
              </div>`;
            }).join("") || UI.emptyState("Không có cảnh báo P1 mới", "")}
          </div>
        `);
        document.querySelectorAll("[data-notif-open]").forEach(function (b) {
          b.addEventListener("click", function () { UI.closeDrawer(); navigate("incident_detail", { incidentId: b.dataset.notifOpen }); });
        });
      } catch (err) { UI.showToast(err.message, "error"); }
    });
  }

  function renderNav() {
    const navEl = document.getElementById("sidebarNav");
    navEl.innerHTML = state.navigation.map(function (item) {
      const active = state.currentView === item.id ||
        (item.id === "incident_center" && state.currentView === "incident_detail") ||
        (item.id === "data_health" && state.currentView === "asset_detail");
      return `<button type="button" class="nav-item ${active ? "active" : ""}" data-nav-id="${UI.esc(item.id)}" aria-current="${active ? "page" : "false"}">
        ${UI.icon(item.icon)}
        <span class="nav-label">${UI.esc(item.label)}</span>
      </button>`;
    }).join("");
    navEl.querySelectorAll("[data-nav-id]").forEach(function (btn) {
      btn.addEventListener("click", function () { navigate(btn.dataset.navId); });
    });
  }

  function renderBreadcrumb(parts) {
    const el = document.getElementById("breadcrumb");
    el.innerHTML = parts.map(function (p, idx) {
      return (idx > 0 ? '<span aria-hidden="true">/</span>' : "") + (idx === parts.length - 1 ? `<strong>${UI.esc(p)}</strong>` : `<span>${UI.esc(p)}</span>`);
    }).join("");
  }

  function updateHash(view, params) {
    let h = "#/" + view;
    if (view === "incident_detail" && params && params.incidentId) h = "#/incident/" + encodeURIComponent(params.incidentId);
    else if (view === "asset_detail" && params && params.fqn) h = "#/asset/" + encodeURIComponent(params.fqn);
    if (window.location.hash !== h) history.replaceState(null, "", h);
  }

  function parseInitialHash() {
    const rawHash = (window.location.hash || "").replace(/^#\/?/, "");
    const parts = rawHash.split("?");
    const h = parts[0] || "";
    const qs = new URLSearchParams(parts[1] || window.location.search || "");
    const src = qs.get("source") || "";
    if (h.startsWith("incident/")) return { view: "incident_detail", params: { incidentId: decodeURIComponent(h.slice(9)), source: src } };
    if (h.startsWith("asset/")) return { view: "asset_detail", params: { fqn: decodeURIComponent(h.slice(6)), source: src } };
    if (h) return { view: h, params: { source: src } };
    return { view: "my_workspace", params: { source: src } };
  }

  function navigate(view, params) {
    params = params || {};
    state.currentView = view;
    if (view === "my_workspace" || view === "incident_center") state.lastListView = view;
    if (params.incidentId) state.currentIncidentId = params.incidentId;
    if (params.fqn) state.currentAssetFqn = params.fqn;
    updateHash(view, params);
    renderNav();
    const main = document.getElementById("mainView");

    if (!state.navigation.length) {
      renderBreadcrumb(["Không có quyền truy cập"]);
      main.innerHTML = UI.errorState("Tài khoản hiện tại không được cấp quyền truy cập workspace (HTTP 403). Hãy chọn một danh tính hợp lệ trên thanh công cụ.");
      return;
    }

    if (view === "my_workspace") {
      renderBreadcrumb(["Công việc của tôi"]);
      WorkspaceView.render(main, state, navigate);
    } else if (view === "data_health") {
      renderBreadcrumb(["Sức khỏe dữ liệu"]);
      DataHealthView.render(main, state, navigate, params);
    } else if (view === "asset_detail") {
      renderBreadcrumb(["Sức khỏe dữ liệu", params.fqn || state.currentAssetFqn || "Tài sản"]);
      DataHealthView.renderAsset(main, state, navigate, params.fqn || state.currentAssetFqn);
    } else if (view === "incident_center") {
      renderBreadcrumb(["Trung tâm sự cố"]);
      IncidentView.renderCenter(main, state, navigate);
    } else if (view === "incident_detail") {
      renderBreadcrumb(["Trung tâm sự cố", params.incidentId || state.currentIncidentId]);
      IncidentView.renderDetail(main, state, navigate, params.incidentId || state.currentIncidentId, params.tab);
    } else if (view === "ai_advisor") {
      renderBreadcrumb(["Trợ lý AI"]);
      AiAdvisorView.renderHub(main, state, navigate);
    } else if (view === "monitor_config") {
      renderBreadcrumb(["Cấu hình giám sát"]);
      MonitorGovView.renderMonitors(main, state, navigate, params);
    } else if (view === "governance") {
      renderBreadcrumb(["Quản trị hệ thống"]);
      if (window.ConfigCenterView) ConfigCenterView.render(main, state, navigate, params);
      else MonitorGovView.renderGovernance(main, state, navigate, params);
    } else {
      navigate("my_workspace");
    }
  }

  async function bootstrapWithSession(sessionId, keepHash) {
    // J22: Khi đổi danh tính phải xóa toàn bộ cache & ngữ cảnh sự cố cũ của người trước
    API.setSession(sessionId);
    localStorage.setItem("spm05_session", sessionId);
    state.currentIncidentId = null;
    state.currentAssetFqn = null;
    state.wizard.preview = null;
    UI.closeDrawer();
    UI.closeModal();

    const boot = await API.get("/api/v2/bootstrap");
    state.user = boot.user;
    state.navigation = boot.navigation || [];
    state.identities = (boot.demo && boot.demo.identities) || [];

    document.getElementById("demoBannerText").textContent = (boot.demo && boot.demo.banner) || "Đang sử dụng danh tính mô phỏng OpenMetadata";
    document.getElementById("userContextMeta").textContent = `${boot.user.role} · Team: ${(boot.user.teams || []).join(", ") || "Không"} · Domain: ${(boot.user.domains || []).join(", ") || "Không"}`;

    const sel = document.getElementById("identitySelect");
    if (boot.demo && boot.demo.allow_demo_switch === false) {
      sel.disabled = true;
      sel.innerHTML = `<option value="">Chế độ Production (OIDC)</option>`;
    } else {
      sel.disabled = false;
      sel.innerHTML = state.identities.map(function (u) {
        const tag = u.active ? u.role : (u.role + " · Ngừng HĐ");
        return `<option value="${UI.esc(u.session_id)}" ${u.session_id === sessionId ? "selected" : ""}>${UI.esc(u.display_name)} (${UI.esc(tag)})</option>`;
      }).join("");
    }

    if (keepHash) {
      const init = parseInitialHash();
      navigate(init.view, init.params);
    } else {
      const firstNav = state.navigation.length ? state.navigation[0].id : "my_workspace";
      navigate(firstNav);
    }
  }

  async function start() {
    initIconsAndTheme();
    const sel = document.getElementById("identitySelect");
    sel.addEventListener("change", function () {
      bootstrapWithSession(sel.value, false).catch(function (err) { UI.showToast(err.message, "error"); });
    });
    const savedSess = localStorage.getItem("spm05_session") || "sess-de-bank";
    try {
      await bootstrapWithSession(savedSess, true);
    } catch (_err) {
      await bootstrapWithSession("sess-de-bank", true);
    }
  }

  start();
})();
