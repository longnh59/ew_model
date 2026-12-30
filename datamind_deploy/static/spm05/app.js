/* SP-M05 Application Router, Role-Aware Shell, Identity Switch Cache Clear & URL Hash Persistence */
(function () {
  "use strict";

  function newWizard() {
    return {
      monitor_id: "", conn_id: "", mapping_id: "", schema_name: "", table_name: "", asset_fqn: "", asset_id: "", alert_code: "", name_vi: "", column_name: "",
      partition_col: "observed_for", watermark_col: "updated_at", consecutive_n: 1, rule_spec: {},
    };
  }

  const state = {
    user: null,
    navigation: [],
    identities: [],
    currentView: "my_workspace",
    lastListView: "my_workspace",
    currentIncidentId: null,
    currentAssetFqn: null,
    incidentTab: "overview",
    aiPanelOpen: null, // null: mở sẵn khi đã có mô hình AI
    selectedAgentId: null,
    aiConnections: [],
    selectedAiConnId: "",
    activeConversationId: null,
    personalAiTab: "connections",
    healthMode: "overview",
    healthDomain: "",
    monitorTab: "list",
    govTab: "ops",
    workspaceFilters: { scope: "all", search: "", priority: "", status: "", page: 1 },
    incidentFilters: { bucket: "all", search: "", priority: "" },
    newWizard, wizard: newWizard(),
  };

  function initIconsAndTheme() {
    document.getElementById("btnCollapseSidebar").innerHTML = UI.icon("menu");
    document.getElementById("globalSearchIcon").innerHTML = UI.icon("search");
    document.getElementById("btnNotifDrawer").innerHTML = UI.icon("bell");
    document.getElementById("btnThemeToggle").innerHTML = UI.icon("sun");
    const savedTheme = localStorage.getItem("spm05_theme") || "light";
    document.documentElement.setAttribute("data-theme", savedTheme);

    const shell = document.getElementById("appShell");
    const toggle = document.getElementById("btnCollapseSidebar");
    const narrow = window.matchMedia("(max-width: 760px)");
    const nav = document.getElementById("sidebarNav");
    nav.setAttribute("aria-label", "Chức năng theo quyền truy cập");
    toggle.setAttribute("aria-controls", "sidebarNav");
    function setCompact(compact) {
      shell.classList.toggle("sidebar-collapsed", compact);
      toggle.setAttribute("aria-expanded", String(!compact));
      toggle.title = compact ? "Mở điều hướng" : "Thu gọn điều hướng";
      toggle.setAttribute("aria-label", toggle.title);
    }
    const tablet = window.matchMedia("(max-width: 1100px)");
    setCompact(tablet.matches);
    tablet.addEventListener("change", () => setCompact(tablet.matches));
    narrow.addEventListener("change", () => setCompact(tablet.matches));
    toggle.addEventListener("click", () => setCompact(!shell.classList.contains("sidebar-collapsed")));
    nav.addEventListener("click", function (event) {
      if (narrow.matches && event.target.closest("[data-nav-id], [data-gov-tab]")) {
        setCompact(true);
        toggle.focus();
      }
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && narrow.matches && !shell.classList.contains("sidebar-collapsed")) {
        setCompact(true);
        toggle.focus();
      }
    });
    document.getElementById("btnThemeToggle").addEventListener("click", function () {
      const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      localStorage.setItem("spm05_theme", next);
    });
    // SP-12A: Avatar -> Cài đặt cá nhân -> Kết nối AI
    const avatarBtn = document.getElementById("btnUserAvatar");
    const avatarDrop = document.getElementById("avatarDropdown");
    if (avatarBtn && avatarDrop) {
      avatarBtn.addEventListener("click", function (ev) {
        ev.stopPropagation();
        const isHidden = avatarDrop.classList.toggle("is-hidden");
        avatarBtn.setAttribute("aria-expanded", isHidden ? "false" : "true");
      });
      document.addEventListener("click", function () {
        avatarDrop.classList.add("is-hidden");
        avatarBtn.setAttribute("aria-expanded", "false");
      });
      const btnPersAi = document.getElementById("btnMenuPersonalAi");
      if (btnPersAi) btnPersAi.addEventListener("click", function () {
        avatarDrop.classList.add("is-hidden");
        navigate("personal_ai_settings");
      });
      const btnHub = document.getElementById("btnMenuAiHub");
      if (btnHub) btnHub.addEventListener("click", function () {
        avatarDrop.classList.add("is-hidden");
        navigate("ai_advisor");
      });
    }
    document.getElementById("globalSearchInput").addEventListener("keydown", ev => {
      if (ev.key !== "Enter" || !ev.target.value.trim()) return;
      ev.preventDefault(); // nếu không, chính phím Enter này sẽ bấm nút Đóng vừa được focus trong ngăn kết quả
      globalSearch(ev.target.value.trim());
    });
    document.getElementById("btnNotifDrawer").addEventListener("click", openNotifications);
    setInterval(() => { if (!document.hidden && state.user) refreshNotifications(); }, 60000);
  }

  // Số chưa đọc trên chuông; mở ngăn là đã đọc
  async function refreshNotifications() {
    try {
      const n = await API.get("/api/v2/notifications");
      state.notifications = n;
      const btn = document.getElementById("btnNotifDrawer");
      btn.innerHTML = UI.icon("bell") + (n.unread ? `<span class="notif-badge" aria-hidden="true">${n.unread > 9 ? "9+" : n.unread}</span>` : "");
      btn.setAttribute("aria-label", n.unread ? `Thông báo, ${n.unread} chưa đọc` : "Thông báo");
      return n;
    } catch (err) { console.warn("Chưa đọc được thông báo:", err.message); return null; }
  }

  async function openNotifications() {
    const n = await refreshNotifications();
    if (!n) { UI.showToast("Chưa đọc được thông báo. Thử lại sau ít phút.", "error"); return; }
    UI.openDrawer("Thông báo", n.items.length ? `<div class="stack-sm">${n.items.map((x, i) => `<button type="button" class="search-hit ${x.unread ? "is-unread" : ""}" data-notif="${i}">
        <span class="row-wrap">${x.priority ? UI.priorityBadge(x.priority) : ""}<strong>${UI.esc(x.text)}</strong>${x.unread ? '<span class="badge badge-info">Mới</span>' : ""}</span>
        <span class="small">${UI.esc(UI.plain(x.detail))}</span><span class="xs muted">${UI.esc(UI.time(x.at))}</span></button>`).join("")}</div>`
      : UI.emptyState("Chưa có thông báo", "Sự cố mới, việc được giao, phương án chờ duyệt và dự báo sẽ hiện ở đây."));
    document.querySelectorAll("[data-notif]").forEach(b => b.addEventListener("click", () => {
      const x = n.items[Number(b.dataset.notif)];
      UI.closeDrawer();
      if (x.monitor_id) navigate("monitor_config", { tab: "list", monitorId: x.monitor_id });
      else if (x.incident_id) navigate("incident_detail", { incidentId: x.incident_id, tab: x.tab });
      else navigate(x.page);
    }));
    if (n.unread) {
      await API.post("/api/v2/notifications/seen", { last_id: n.items[0].id }).catch(err => console.warn("Chưa lưu được trạng thái đã đọc:", err.message));
      refreshNotifications();
    }
  }

  async function globalSearch(q) {
    UI.openDrawer(`Kết quả cho “${q}”`, `<div id="searchResult" role="status">${UI.skeletonBlock(4)}</div>`);
    const may = id => state.navigation.some(n => n.id === id);
    const get = (ok, path) => ok ? API.get(path).catch(err => ({ failed: err.message })) : Promise.resolve({});
    const term = q.toLowerCase(), hit = (...xs) => xs.some(x => String(x || "").toLowerCase().includes(term));
    const [inc, ast, mon] = await Promise.all([
      get(may("incident_center"), "/api/v2/incidents?" + new URLSearchParams({ bucket: "all", search: q })),
      get(may("data_health"), "/api/v2/explore/assets?" + new URLSearchParams({ search: q })),
      get(may("monitor_config"), "/api/v2/monitors"),
    ]);
    const box = document.getElementById("searchResult");
    if (!box) return; // người dùng đã đóng ngăn kết quả
    const mons = (mon.monitors || []).filter(m => hit(m.name_vi, m.asset_fqn, m.monitor_id));
    const group = (title, res, rows) => res.failed ? `<h3>${title}</h3><div class="inline-error">${UI.esc(res.failed)}</div>` : rows.length ? `<h3>${title} (${rows.length})</h3><div class="stack-sm">${rows.slice(0, 10).join("")}</div>` : "";
    const row = (kind, id, main, sub) => `<button type="button" class="search-hit" data-hit="${kind}" data-hit-id="${UI.esc(id)}"><strong>${UI.esc(main)}</strong><span class="small muted">${UI.esc(sub)}</span></button>`;
    box.innerHTML = (group("Bảng", ast, (ast.items || []).filter(a => hit(a.name, a.fqn)).map(a => row("asset", a.fqn, a.name, a.fqn)))
      + group("Giám sát", mon, mons.map(m => row("monitor", m.monitor_id, m.name_vi, m.asset_fqn)))
      + group("Sự cố", inc, (inc.incidents || inc.items || []).map(i => row("incident", i.incident_id, i.title, i.incident_id)))) || UI.emptyState("Không tìm thấy", "Thử tên bảng, tên giám sát hoặc mã sự cố.");
    box.querySelectorAll("[data-hit]").forEach(b => b.addEventListener("click", () => {
      UI.closeDrawer();
      if (b.dataset.hit === "asset") navigate("asset_detail", { fqn: b.dataset.hitId });
      else if (b.dataset.hit === "incident") navigate("incident_detail", { incidentId: b.dataset.hitId });
      else navigate("monitor_config", { tab: "list", monitorId: b.dataset.hitId });
    }));
  }

  // Trang con của Quản trị: đi thẳng từ menu trái thay vì qua hai tầng tab.
  const ADMIN_PAGES = [["ops", "Tình trạng hệ thống", "health"], ["om", "OpenMetadata", "database"], ["iam", "Người dùng và quyền", "gov"], ["assets", "Bảng và chủ sở hữu", "database"], ["detector", "Tham số phát hiện", "config"],
    ["scheduler", "Lịch chạy", "work"], ["notify", "Thông báo", "bell"], ["ai_gateway", "AI Gateway", "ai"], ["agents", "Agent xử lý sự cố", "ai"], ["repairs", "Job sửa dữ liệu", "config"], ["audit", "Nhật ký", "search"]];
  const IAM_PAGES = ["units", "groups", "roles", "org_tree", "om_users", "om_roles", "om_policies", "why_access"];

  // Người chỉ xem (ví dụ Quản lý) không thấy các trang chỉ có nút cấu hình; Job sửa dữ liệu chỉ dành cho quản trị viên
  const adminPages = () => {
    const may = p => (state.user?.permissions || []).includes(p);
    const viewOnly = !["manage_governance", "manage_sync", "execute_plan", "configure_monitor"].some(may);
    return ADMIN_PAGES.filter(([id]) => (!viewOnly || ["assets", "detector", "audit"].includes(id)) && (id !== "repairs" || may("manage_governance")));
  };

  function renderNav() {
    const navEl = document.getElementById("sidebarNav");
    const top = navEl.scrollTop;
    const items = id => state.navigation.filter(n => n.id === id);
    const button = (label, icon, active, attrs) => `<button type="button" title="${UI.esc(label)}" aria-label="${UI.esc(label)}" class="nav-item ${active ? "active" : ""}" ${attrs} aria-current="${active ? "page" : "false"}">${UI.icon(icon)}<span class="nav-label">${UI.esc(label)}</span></button>`;
    const isOn = id => state.currentView === id || (id === "incident_center" && state.currentView === "incident_detail") || (id === "data_health" && state.currentView === "asset_detail");
    const tab = IAM_PAGES.includes(state.govTab) ? "iam" : state.govTab === "wizard" ? "ops" : state.govTab;
    const group = (title, html) => html ? `<div class="nav-section">${title}</div>${html}` : "";
    const plain = ids => ids.flatMap(items).map(n => button(n.label, n.icon, isOn(n.id), `data-nav-id="${UI.esc(n.id)}"`)).join("");
    navEl.innerHTML = group("Vận hành", plain(["my_workspace", "incident_center", "data_health"]))
      + group("Thiết lập giám sát", plain(["sources", "monitor_config"]))
      + (items("governance").length ? `<details class="nav-group" ${state.currentView === "governance" || state.adminNavOpen ? "open" : ""}><summary class="nav-item" title="Quản trị">${UI.icon("gov")}<span class="nav-label">Quản trị</span></summary>` + adminPages().map(([id, label, icon]) => button(label, icon, state.currentView === "governance" && tab === id, id === "ops" ? 'data-nav-id="governance"' : `data-gov-tab="${id}"`)).join("") + "</details>" : "");
    navEl.scrollTop = top;
    const adminNav = navEl.querySelector(".nav-group > summary");
    if (adminNav) adminNav.addEventListener("click", () => { state.adminNavOpen = !adminNav.parentElement.open; });
    navEl.querySelectorAll("[data-nav-id], [data-gov-tab]").forEach(btn => btn.addEventListener("click", () =>
      navigate(btn.dataset.navId || "governance", btn.dataset.navId === "governance" ? { tab: "ops" } : { tab: btn.dataset.govTab })));
  }

  function renderBreadcrumb(parts) {
    const el = document.getElementById("breadcrumb");
    el.innerHTML = parts.map(function (p, idx) {
      return (idx > 0 ? '<span aria-hidden="true">/</span>' : "") + (idx === parts.length - 1 ? `<strong>${UI.esc(p)}</strong>` : `<span>${UI.esc(p)}</span>`);
    }).join("");
  }

  let replaceHash = true; // lần mở đầu tiên và khi bấm Back: sửa địa chỉ tại chỗ, không thêm mục lịch sử
  function updateHash(view, params) {
    let h = "#/" + view;
    if (view === "incident_detail" && params && params.incidentId) h = "#/incident/" + encodeURIComponent(params.incidentId);
    else if (view === "asset_detail" && params && params.fqn) h = "#/asset/" + encodeURIComponent(params.fqn);
    else if (view === "governance" && params.tab && params.tab !== "ops") h = "#/governance/" + params.tab;
    if (window.location.hash !== h) history[replaceHash || !window.location.hash ? "replaceState" : "pushState"](null, "", h);
    replaceHash = false;
  }

  function parseInitialHash() {
    const rawHash = (window.location.hash || "").replace(/^#\/?/, "");
    const parts = rawHash.split("?");
    const h = parts[0] || "";
    const qs = new URLSearchParams(parts[1] || window.location.search || "");
    const src = qs.get("source") || "";
    if (h.startsWith("incident/")) return { view: "incident_detail", params: { incidentId: decodeURIComponent(h.slice(9)), source: src } };
    if (h.startsWith("asset/")) return { view: "asset_detail", params: { fqn: decodeURIComponent(h.slice(6)), source: src } };
    if (h.startsWith("governance")) {
      const tab = h.slice(11);
      return { view: "governance", params: { tab: ADMIN_PAGES.some(p => p[0] === tab) || IAM_PAGES.includes(tab) ? tab : "ops", source: src } };
    }
    if (h) return { view: h, params: { source: src } };
    return { view: "my_workspace", params: { source: src } };
  }

  function navigate(view, params) {
    params = params || {};
    if (state.currentView === "incident_detail" && (view !== "incident_detail" ||
        (params.incidentId && params.incidentId !== state.currentIncidentId))) {
      if (window.AiAdvisorView) window.AiAdvisorView.abortActiveStream();
      state.activeConversationId = null;
    }
    const parent = {incident_detail:"incident_center",asset_detail:"data_health",personal_ai_settings:"ai_advisor"}[view] || view;
    if (state.navigation.length && !state.navigation.some(n => n.id === parent)) {
      view = state.navigation[0].id;
      params = {};
      UI.showToast("Trang này nằm ngoài quyền truy cập của bạn.", "error");
    }
    const old_view = state.currentView;
    state.currentView = view;
    if (view === "my_workspace" || view === "incident_center") state.lastListView = view;
    if (params.incidentId) state.currentIncidentId = params.incidentId;
    if (params.fqn) state.currentAssetFqn = params.fqn;
    if (view === "governance") {
      const pages = adminPages().map(p => p[0]);
      state.govTab = params.tab || state.govTab;
      if (ADMIN_PAGES.some(p => p[0] === state.govTab) && !pages.includes(state.govTab)) state.govTab = pages[0];
      params = { ...params, tab: state.govTab };
    }
    if (old_view !== view) UI.clearToasts();
    updateHash(view, params);
    renderNav();
    // Thay hẳn khung nội dung: màn hình cũ còn chờ máy chủ sẽ ghi vào khung đã gỡ, không đè lên trang mới.
    const old = document.getElementById("mainView");
    const main = old.cloneNode(false);
    old.replaceWith(main);
    main.dataset.view = view;
    window.scrollTo(0, 0);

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
      DataHealthView.renderAsset(main, state, navigate, params.fqn || state.currentAssetFqn, params.tab || "overview");
    } else if (view === "incident_center") {
      renderBreadcrumb(["Sự cố"]);
      IncidentView.renderCenter(main, state, navigate);
    } else if (view === "incident_detail") {
      renderBreadcrumb(["Sự cố", params.incidentId || state.currentIncidentId]);
      IncidentView.renderDetail(main, state, navigate, params.incidentId || state.currentIncidentId, params.tab);
    } else if (view === "ai_advisor") {
      renderBreadcrumb(["Trợ lý AI"]);
      AiAdvisorView.renderHub(main, state, navigate);
    } else if (view === "personal_ai_settings") {
      renderBreadcrumb(["Cài đặt cá nhân", "Kết nối AI"]);
      PersonalAiView.render(main, state, navigate, params);
    } else if (view === "sources") {
      renderBreadcrumb(["Kết nối dữ liệu"]);
      ConnectionsView.render(main, state, navigate);
    } else if (view === "monitor_config") {
      renderBreadcrumb(["Giám sát"]);
      MonitorGovView.renderMonitors(main, state, navigate, params);
    } else if (view === "governance") {
      renderBreadcrumb(["Quản trị", ADMIN_PAGES.find(p => p[0] === state.govTab)?.[1] || (IAM_PAGES.includes(state.govTab) ? "Người dùng và quyền" : "Thiết lập ban đầu")]);
      ConfigCenterView.render(main, state, navigate, params);
    } else {
      navigate("my_workspace");
    }
  }

  async function bootstrapWithSession(sessionId, keepHash) {
    // J22 + SP-12A: Khi đổi danh tính phải dừng stream AI, xóa toàn bộ cache, đóng hội thoại cũ & ngữ cảnh người trước
    if (window.AiAdvisorView && typeof window.AiAdvisorView.abortActiveStream === "function") {
      window.AiAdvisorView.abortActiveStream();
    }
    API.setSession(sessionId);
    state.workspaceFilters = { scope: "all", search: "", priority: "", status: "", page: 1 };
    document.getElementById("globalSearchInput").value = "";

    state.currentIncidentId = null;
    state.currentAssetFqn = null;
    state.aiConnections = [];
    state.selectedAiConnId = "";
    state.activeConversationId = null;
    state.wizard = newWizard();
    UI.closeDrawer();
    UI.closeModal();

    const boot = await API.get("/api/v2/bootstrap");
    if (!boot.user || !boot.user.active) throw new Error("Tài khoản đã ngừng hoạt động.");
    state.user = boot.user;
    UI.setTeams(boot.teams);
    state.incidentTab = "overview";
    state.govTab = "ops";
    state.aiPanelOpen = null;
    state.selectedAgentId = null;
    for (const id of ["btnMenuAiHub","btnMenuPersonalAi"]) document.getElementById(id).classList.toggle("is-hidden", !boot.user.permissions.includes("use_ai_advisor"));
    const notice = document.getElementById("accessNotice");
    notice.classList.toggle("is-hidden", !boot.access_notice);
    notice.innerHTML = boot.access_notice ? `<strong>${UI.esc(boot.access_notice.message)}</strong> ${UI.esc(boot.access_notice.next_step)}` : "";
    sessionStorage.setItem("spm05_session", sessionId); // DEC-75: giữ phiên khi F5, mất khi đóng tab hoặc đăng xuất
    document.getElementById("loginPage").classList.add("is-hidden");
    document.getElementById("accessForm").replaceChildren();
    document.getElementById("appShell").classList.remove("is-hidden");
    state.navigation = boot.navigation || [];
    state.identities = (boot.demo && boot.demo.identities) || [];
    refreshNotifications();

    const avBtn = document.getElementById("btnUserAvatar");
    const avName = document.getElementById("avatarUserName");
    const avRole = document.getElementById("avatarUserRole");
    if (avBtn && boot.user) {
      const parts = String(boot.user.display_name || "U").trim().split(/\s+/);
      avBtn.textContent = (parts.length >= 2 ? (parts[0][0] + parts[parts.length - 1][0]) : parts[0].slice(0, 2)).toUpperCase();
    }
    if (avName && boot.user) avName.textContent = boot.user.display_name || boot.user.user_id;
    if (avRole && boot.user) avRole.textContent = `${UI.roleVi(boot.user.role)} · ${(boot.user.domains || []).map(d => d === "*" ? "Tất cả miền" : UI.unitVi(d)).join(", ") || "Chưa có miền"}`;

    document.getElementById("demoBannerText").textContent = boot.demo?.allow_demo_switch ? "Bản thử nghiệm · Tài khoản mô phỏng" : "";
    document.getElementById("demoBanner").classList.toggle("is-hidden", !boot.demo?.allow_demo_switch);
    document.getElementById("userContextMeta").textContent = `${UI.roleVi(boot.user.role)} · ${boot.user.organization ? UI.unitVi(boot.user.organization.unit)+" / "+boot.user.organization.group : (boot.user.teams || []).join(", ")}`;
    const sysInfoEl = document.getElementById("systemBuildInfo");
    if (sysInfoEl && boot.system_info) {
      const si = boot.system_info;
      state.systemInfo = si;
      sysInfoEl.textContent = `${si.app_version || "SP-18.1"} · ${si.runtime_mode || "DEMO"} · ${(si.git_sha || "unknown") === "unknown" ? "chưa ghi nhận mã phiên bản" : si.git_short_sha}`;
      sysInfoEl.title = `Branch: ${si.git_branch || "unknown"} | Commit: ${si.git_sha || "unknown"} | Mode: ${si.runtime_mode || "DEMO"}`;
    }

    const sel = document.getElementById("identitySelect");
    if (!boot.demo?.allow_demo_switch) {
      sel.closest(".identity-picker").classList.add("is-hidden");
      sel.disabled = true;
      sel.innerHTML = `<option value="">Chế độ Production (OIDC)</option>`;
    } else {
      sel.disabled = false;
      sel.innerHTML = state.identities.map(function (u) {
        const tag = u.active ? "" : " · Đã ngừng";
        return `<option value="${UI.esc(u.session_id)}" ${u.active ? "" : "disabled"} ${u.session_id === sessionId ? "selected" : ""}>${UI.esc(UI.roleVi(u.display_name))}${UI.esc(tag)}</option>`;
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
    window.addEventListener("hashchange", function () {
      if (!state.user) return;
      const next = parseInitialHash();
      replaceHash = true;
      UI.closeModal(); UI.closeDrawer();
      navigate(next.view, next.params);
    });
    const sel = document.getElementById("identitySelect");
    sel.addEventListener("change", function () {
      sessionStorage.setItem("spm05_session", sel.value);
      history.replaceState(null,"",location.pathname);
      location.reload();
    });
    document.getElementById("signOut").addEventListener("click", async () => {
      try { await API.post("/api/v2/auth/logout", {}); } catch (_) {}
      sessionStorage.removeItem("spm05_session");
      API.setSession("");
      history.replaceState(null,"",location.pathname);
      location.reload();
    });
    const form = document.getElementById("accessForm");
    const error = document.getElementById("loginError");
    const enter = async sid => {
      error.textContent = "";
      try { await bootstrapWithSession(sid,true); }
      catch (err) {
        if (err.unavailable) { // lỗi máy chủ, không phải lỗi tài khoản: giữ phiên để thử lại
          error.innerHTML = `${UI.esc(err.message)} <button type="button" class="btn btn-sm" id="retryEnter">Thử lại</button>`;
          document.getElementById("retryEnter").addEventListener("click", () => enter(sid));
          return;
        }
        sessionStorage.removeItem("spm05_session");
        API.setSession("");
        error.textContent = err.status === 401 ? "Phiên đã hết hạn. Hãy đăng nhập lại." : "Tài khoản không vào được hệ thống: " + err.message;
      }
    };
    try {
      const health = await API.get("/healthz");
      if (health.offline_only === true) {
        const boot = await API.get("/api/v2/demo/accounts");
        if (!boot?.demo?.allow_demo_switch) throw new Error();
        const users = boot.demo.identities.filter(u => u.active && u.permission_count);
        form.innerHTML = `<div class="muted small">Môi trường thử nghiệm · Chọn tài khoản để xem màn hình và thao tác theo vai trò.</div>
          <label class="form-group">Tài khoản thử nghiệm<select id="loginUser" class="select">${users.map(u=>`<option value="${UI.esc(u.session_id)}">${UI.esc(UI.roleVi(u.display_name))}</option>`).join("")}</select></label>
          <button class="btn btn-primary" id="loginDemo">Vào không gian làm việc</button>
          <button class="btn" id="skipDemo">Bỏ qua đăng nhập · Kỹ sư dữ liệu</button>`;
        document.getElementById("loginDemo").addEventListener("click", () => enter(document.getElementById("loginUser").value));
        document.getElementById("skipDemo").addEventListener("click", () => enter("sess-de-bank"));
        const saved = sessionStorage.getItem("spm05_session");
        if (saved) await enter(saved);
      } else {
        form.innerHTML = `<p class="small muted">Đăng nhập bằng tài khoản <strong>OpenMetadata</strong> của bạn (EW không lưu mật khẩu cục bộ).</p>
          <form id="omAccountLoginForm" class="stack-md">
            <label class="form-group">Email tài khoản<input id="loginEmail" class="input" type="email" autocomplete="username" placeholder="ten@congty.vn" required></label>
            <label class="form-group">Mật khẩu<input id="loginPassword" class="input" type="password" autocomplete="current-password" required></label>
            <button id="loginSubmit" class="btn btn-primary" type="submit">Đăng nhập</button>
          </form>
          <details class="small stack-sm">
            <summary class="muted">Hoặc đăng nhập bằng Mã truy cập OIDC (SSO/JWT)</summary>
            <form id="oidcTokenLoginForm" class="stack-md">
              <label class="form-group">Mã truy cập OIDC<input id="loginOidcToken" class="input" type="password" autocomplete="off" required></label>
              <button class="btn" type="submit">Đăng nhập bằng mã OIDC</button>
            </form>
          </details>`;
        form.querySelector("#omAccountLoginForm").addEventListener("submit", async e => {
          e.preventDefault();
          error.textContent = "";
          const emailInput = form.querySelector("#loginEmail");
          const passInput = form.querySelector("#loginPassword");
          const btn = form.querySelector("#loginSubmit");
          const email = emailInput.value.trim();
          const password = passInput.value;
          passInput.value = "";
          if (!email || !password) return;
          btn.disabled = true;
          try {
            const res = await API.post("/api/v2/auth/login", { email, password });
            if (!res?.token) throw new Error("Không nhận được phiên đăng nhập.");
            await enter(res.token);
          } catch (err) {
            error.textContent = err?.message || "Đăng nhập thất bại. Vui lòng kiểm tra email và mật khẩu.";
          } finally {
            btn.disabled = false;
          }
        });
        form.querySelector("#oidcTokenLoginForm").addEventListener("submit", e => {
          e.preventDefault();
          const input = form.querySelector("#loginOidcToken");
          const token = input.value.trim();
          input.value = "";
          if (token) enter(token);
        });
        const saved = sessionStorage.getItem("spm05_session");
        if (saved) await enter(saved);
      }
    } catch (err) {
      form.innerHTML = `<p>${UI.esc(err.message || "Máy chủ chưa sẵn sàng.")}</p><button type="button" class="btn btn-primary" id="retryStart">Thử lại</button>`;
      document.getElementById("retryStart").addEventListener("click", () => location.reload());
    }
  }
  start();
})();
