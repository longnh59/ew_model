/* SP-M05 Application Router, Role-Aware Shell, Identity Switch Cache Clear & URL Hash Persistence */
(function () {
  "use strict";

  function newWizard() {
    return {
      step: 1, conn_id: "", db_type: "sqlite", mapping_id: "", schema_name: "", asset_fqn: "", table_name: "", discovered_tables: [],
      dq_code: "DQ-03", alert_code: "", name_vi: "", column_name: "", partition_col: "observed_for",
      watermark_col: "updated_at", timezone: "Asia/Ho_Chi_Minh", batch_type: "D-1", baseline_days: 30, threshold: "", consecutive_n: 1,
      min_sample_size: 30, rule_spec: {}, metrics_csv: null, preview: null,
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
    aiPanelOpen: true,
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
      if (narrow.matches && event.target.closest("[data-nav-id]")) {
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
    let previousGroup = "";
    navEl.innerHTML = state.navigation.map(function (item) {
      const group = ["sources", "monitor_config"].includes(item.id) ? "Dữ liệu & giám sát" :
        (item.id === "governance" ? "Hệ thống" : "Vận hành");
      const heading = group === previousGroup ? "" : `<div class="nav-section">${group}</div>`;
      previousGroup = group;
      const active = state.currentView === item.id ||
        (item.id === "incident_center" && state.currentView === "incident_detail") ||
        (item.id === "data_health" && state.currentView === "asset_detail");
      return `${heading}<button type="button" title="${UI.esc(item.label)}" aria-label="${UI.esc(item.label)}" class="nav-item ${active ? "active" : ""}" data-nav-id="${UI.esc(item.id)}" aria-current="${active ? "page" : "false"}">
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
    state.currentView = view;
    if (view === "my_workspace" || view === "incident_center") state.lastListView = view;
    if (params.incidentId) state.currentIncidentId = params.incidentId;
    if (params.fqn) state.currentAssetFqn = params.fqn;
    updateHash(view, params);
    renderNav();
    const main = document.getElementById("mainView");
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
    } else if (view === "personal_ai_settings") {
      renderBreadcrumb(["Cài đặt cá nhân", "Kết nối AI"]);
      PersonalAiView.render(main, state, navigate, params);
    } else if (view === "sources") {
      renderBreadcrumb(["Nguồn dữ liệu"]);
      ConfigCenterView.renderSources(main, state, navigate);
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
    state.incidentTab = "overview";
    state.govTab = "ops";
    state.aiPanelOpen = boot.user.permissions.includes("use_ai_advisor");
    for (const id of ["btnMenuAiHub","btnMenuPersonalAi"]) document.getElementById(id).classList.toggle("is-hidden", !state.aiPanelOpen);
    if (boot.demo?.allow_demo_switch) sessionStorage.setItem("spm05_session", sessionId);
    document.getElementById("loginPage").classList.add("is-hidden");
    document.getElementById("accessForm").replaceChildren();
    document.getElementById("appShell").classList.remove("is-hidden");
    state.navigation = boot.navigation || [];
    state.identities = (boot.demo && boot.demo.identities) || [];

    const avBtn = document.getElementById("btnUserAvatar");
    const avName = document.getElementById("avatarUserName");
    const avRole = document.getElementById("avatarUserRole");
    if (avBtn && boot.user) {
      const parts = String(boot.user.display_name || "U").trim().split(/\s+/);
      avBtn.textContent = (parts.length >= 2 ? (parts[0][0] + parts[parts.length - 1][0]) : parts[0].slice(0, 2)).toUpperCase();
    }
    if (avName && boot.user) avName.textContent = boot.user.display_name || boot.user.user_id;
    if (avRole && boot.user) avRole.textContent = `${UI.roleVi(boot.user.role)} · ${(boot.user.domains || []).join(", ") || "Không"}`;

    document.getElementById("demoBannerText").textContent = boot.demo?.allow_demo_switch ? "Bản thử nghiệm · Tài khoản mô phỏng" : "Đã đăng nhập qua hệ thống định danh";
    document.getElementById("userContextMeta").textContent = `${UI.roleVi(boot.user.role)} · ${boot.user.organization ? UI.unitVi(boot.user.organization.unit)+" / "+boot.user.organization.group : (boot.user.teams || []).join(", ")}`;
    const sysInfoEl = document.getElementById("systemBuildInfo");
    if (sysInfoEl && boot.system_info) {
      const si = boot.system_info;
      state.systemInfo = si;
      sysInfoEl.textContent = `${si.app_version || "SP-18.1"} · ${si.runtime_mode || "DEMO"} · ${si.git_branch || "unknown"}@${si.git_short_sha || "unknown"}`;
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
        sessionStorage.removeItem("spm05_session");
        API.setSession("");
        error.textContent = "Không mở được phiên. Kiểm tra tài khoản và quyền truy cập.";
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
            <label class="form-group">Email tài khoản<input id="loginEmail" class="input" type="email" autocomplete="username" placeholder="admin@open-metadata.org" required></label>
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
    } catch (_) { form.textContent = "Không kết nối được máy chủ. Hãy tải lại trang."; }
  }
  start();
})();
