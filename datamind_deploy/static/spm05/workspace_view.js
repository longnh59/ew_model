/* SP-M05 (Agent 4A): Màn hình 1 — Công việc của tôi (My Workspace) */
(function (global) {
  "use strict";

  async function renderMyWorkspace(container, state, navigate) {
    container.innerHTML = UI.skeletonBlock(5);
    const f = state.workspaceFilters;
    const qs = new URLSearchParams({
      scope: f.scope, search: f.search, priority: f.priority, status: f.status,
      page: String(f.page), page_size: "10",
    });
    try {
      const data = await API.get("/api/v2/my-workspace?" + qs.toString());
      const k = data.kpis || {};
      const items = data.items || [];
      const plans = data.pending_plans || [];
      const prov = data.provenance_summary || { breakdown: [], total: 0 };

      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>Công việc của tôi</h1>
            <p class="page-subtitle">Sắp xếp ưu tiên tự động: P1 &rarr; Quá hạn &rarr; Sắp hết SLA &rarr; Chưa tiếp nhận.</p>
          </div>
          <div class="row-wrap">
            <button type="button" class="btn btn-sm" data-ws-saved="p1_urgent">Chế độ xem: P1 khẩn cấp</button>
            <button type="button" class="btn btn-sm" data-ws-saved="reset">Mặc định</button>
          </div>
        </div>

        <section class="kpi-grid" aria-label="Tổng quan công việc">
          <div class="kpi-card">
            <span class="kpi-label">Sự cố khẩn cấp (P1)</span>
            <span class="kpi-value tabular">${UI.esc(k.urgent_p1)}</span>
            <span class="kpi-sub">Ưu tiên xử lý ngay trong phạm vi</span>
          </div>
          <div class="kpi-card">
            <span class="kpi-label">Sắp quá hạn / Quá hạn SLA</span>
            <span class="kpi-value tabular">${UI.esc(k.near_or_overdue_sla)}</span>
            <span class="kpi-sub">Còn &le; 30 phút hoặc đã vượt hạn</span>
          </div>
          <div class="kpi-card">
            <span class="kpi-label">Đang xử lý</span>
            <span class="kpi-value tabular">${UI.esc(k.in_progress)}</span>
            <span class="kpi-sub">Đã tiếp nhận / đang khắc phục</span>
          </div>
          <div class="kpi-card">
            <span class="kpi-label">Chờ tôi phê duyệt</span>
            <span class="kpi-value tabular">${UI.esc(k.pending_approvals)}</span>
            <span class="kpi-sub">Kế hoạch xử lý HITL cần duyệt</span>
          </div>
        </section>

        ${prov.breakdown && prov.breakdown.length ? `
        <section class="card stack-sm" aria-label="Thống kê nguồn sự cố động (F-74)">
          <div class="row-wrap">
            <strong class="small">Nguồn sự cố thực tế trong DB (${UI.esc(prov.total)} sự cố):</strong>
            ${prov.breakdown.map(function (b) {
              return `<span class="badge badge-info">${UI.esc(b.provenance)}: <strong class="tabular">${UI.esc(b.total)}</strong> (Mở: ${UI.esc(b.open)})</span>`;
            }).join("")}
          </div>
        </section>` : ""}

        ${plans.length ? `
        <section class="card">
          <div class="card-header">
            <h2 class="card-title">Chờ phê duyệt phương án (${plans.length})</h2>
            <button type="button" class="btn btn-sm" data-nav-target="ai_advisor">Mở hàng đợi Trợ lý AI</button>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th scope="col">Mã kế hoạch</th><th scope="col">Sự cố</th><th scope="col">Nội dung đề xuất</th><th scope="col">Người lập</th><th scope="col">Trạng thái</th><th scope="col">Thao tác</th></tr></thead>
              <tbody>
                ${plans.map(function (pl) {
                  return `<tr>
                    <td class="mono">${UI.esc(pl.plan_id)}</td>
                    <td class="mono">${UI.esc(pl.incident_id)}</td>
                    <td>${UI.esc(pl.title)}</td>
                    <td>${UI.esc(pl.proposer_id)}</td>
                    <td>${UI.statusBadge(pl.state)}</td>
                    <td><button type="button" class="btn btn-sm btn-primary" data-open-incident="${UI.esc(pl.incident_id)}" data-open-tab="ai">Xem &amp; Duyệt</button></td>
                  </tr>`;
                }).join("")}
              </tbody>
            </table>
          </div>
        </section>` : ""}

        <section class="card">
          <div class="table-toolbar">
            <div class="toolbar-group">
              <button type="button" class="btn btn-sm ${f.scope === "all" ? "btn-primary" : ""}" data-ws-scope="all">Tất cả phạm vi</button>
              <button type="button" class="btn btn-sm ${f.scope === "mine" ? "btn-primary" : ""}" data-ws-scope="mine">Việc cá nhân</button>
              <button type="button" class="btn btn-sm ${f.scope === "team" ? "btn-primary" : ""}" data-ws-scope="team">Việc của Team</button>
            </div>
            <div class="toolbar-group">
              <input type="search" class="input" id="wsSearch" placeholder="Tìm mã, tiêu đề, bảng..." value="${UI.esc(f.search)}" aria-label="Tìm công việc">
              <select class="select" id="wsPri" aria-label="Lọc mức độ">
                <option value="">Mọi mức độ</option>
                <option value="P1" ${f.priority === "P1" ? "selected" : ""}>P1 · Khẩn cấp</option>
                <option value="P2" ${f.priority === "P2" ? "selected" : ""}>P2 · Cao</option>
                <option value="P3" ${f.priority === "P3" ? "selected" : ""}>P3 · Trung bình</option>
              </select>
            </div>
          </div>

          ${items.length === 0 ? UI.emptyState("Không có sự cố tồn đọng khớp bộ lọc", "Thử nới bộ lọc hoặc chuyển sang tab Việc của Team.") : `
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th scope="col">Mức độ</th>
                  <th scope="col">Sự cố</th>
                  <th scope="col">Tài sản (Asset)</th>
                  <th scope="col">Domain</th>
                  <th scope="col">SLA còn lại</th>
                  <th scope="col">Phụ trách</th>
                  <th scope="col">Trạng thái</th>
                  <th scope="col">Hành động tiếp theo</th>
                </tr>
              </thead>
              <tbody>
                ${items.map(function (inc) {
                  const slaText = inc.overdue ? `Quá hạn ${Math.abs(inc.sla_minutes_left)} phút` : `Còn ${inc.sla_minutes_left} phút`;
                  const slaCls = inc.overdue ? "badge-fail" : (inc.sla_minutes_left <= 30 ? "badge-warn" : "badge-info");
                  const canClaim = inc.incident_status === "NEW" && state.user.permissions.indexOf("claim_incident") >= 0;
                  return `<tr>
                    <td>${UI.priorityBadge(inc.priority)}</td>
                    <td>
                      <button type="button" class="btn btn-ghost btn-sm" data-open-incident="${UI.esc(inc.incident_id)}"><strong>${UI.esc(inc.incident_id)}</strong> · ${UI.esc(inc.title)}</button>
                      <div class="xs muted">${UI.esc(inc.dq_code)} · ${UI.esc(inc.provenance)}</div>
                    </td>
                    <td class="mono">${UI.esc(inc.asset_name)}</td>
                    <td>${UI.esc(inc.domain)}</td>
                    <td class="tabular"><span class="badge ${slaCls}">${UI.esc(slaText)}</span></td>
                    <td>${UI.esc(inc.assignee_id || (inc.assignment_status === "OWNERLESS_QUEUE" ? "Hàng đợi thiếu owner" : "Chưa giao"))}</td>
                    <td>${UI.statusBadge(inc.incident_status)}</td>
                    <td class="row-wrap">
                      ${canClaim ? `<button type="button" class="btn btn-sm btn-primary" data-quick-claim="${UI.esc(inc.incident_id)}" data-ver="${inc.version}">Tiếp nhận</button>` : ""}
                      <button type="button" class="btn btn-sm" data-open-incident="${UI.esc(inc.incident_id)}">Điều tra</button>
                    </td>
                  </tr>`;
                }).join("")}
              </tbody>
            </table>
          </div>
          <div class="pagination">
            <span>Hiển thị ${items.length} / ${data.total} sự cố (Trang ${data.page})</span>
            <div class="row-wrap">
              <button type="button" class="btn btn-sm" data-ws-page="${Math.max(1, data.page - 1)}" ${data.page <= 1 ? "disabled" : ""}>Trước</button>
              <button type="button" class="btn btn-sm" data-ws-page="${data.page + 1}" ${data.page * data.page_size >= data.total ? "disabled" : ""}>Sau</button>
            </div>
          </div>`}
        </section>

        <section class="card">
          <div class="card-header"><h2 class="card-title">Lịch sử hoạt động gần đây</h2></div>
          <div class="timeline">
            ${(data.recent_activity || []).slice(0, 5).map(function (a) {
              return `<div class="timeline-item small"><strong>${UI.esc(a.action)}</strong> · <span class="mono">${UI.esc(a.target_id)}</span> — ${UI.esc(a.detail)} <span class="xs muted">(${UI.esc(a.actor_id)} · ${UI.esc(a.recorded_at)})</span></div>`;
            }).join("")}
          </div>
        </section>
      `;

      container.querySelectorAll("[data-ws-scope]").forEach(function (btn) {
        btn.addEventListener("click", function () { f.scope = btn.dataset.wsScope; f.page = 1; renderMyWorkspace(container, state, navigate); });
      });
      container.querySelectorAll("[data-ws-saved]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          if (btn.dataset.wsSaved === "p1_urgent") { f.priority = "P1"; f.scope = "all"; f.page = 1; }
          else { f.priority = ""; f.status = ""; f.search = ""; f.scope = "all"; f.page = 1; }
          renderMyWorkspace(container, state, navigate);
        });
      });
      const sInp = container.querySelector("#wsSearch");
      if (sInp) sInp.addEventListener("change", function () { f.search = sInp.value; f.page = 1; renderMyWorkspace(container, state, navigate); });
      const pSel = container.querySelector("#wsPri");
      if (pSel) pSel.addEventListener("change", function () { f.priority = pSel.value; f.page = 1; renderMyWorkspace(container, state, navigate); });
      container.querySelectorAll("[data-ws-page]").forEach(function (btn) {
        btn.addEventListener("click", function () { f.page = Number(btn.dataset.wsPage); renderMyWorkspace(container, state, navigate); });
      });
      container.querySelectorAll("[data-open-incident]").forEach(function (btn) {
        btn.addEventListener("click", function () { navigate("incident_detail", { incidentId: btn.dataset.openIncident, tab: btn.dataset.openTab || "overview" }); });
      });
      container.querySelectorAll("[data-nav-target]").forEach(function (btn) {
        btn.addEventListener("click", function () { navigate(btn.dataset.navTarget); });
      });
      container.querySelectorAll("[data-quick-claim]").forEach(function (btn) {
        btn.addEventListener("click", async function () {
          try {
            await API.post(`/api/v2/incidents/${btn.dataset.quickClaim}/assign`, {
              assignee_id: state.user.user_id, assignee_type: "user", expected_version: Number(btn.dataset.ver),
            });
            UI.showToast(`Đã tiếp nhận sự cố ${btn.dataset.quickClaim}`, "success");
            renderMyWorkspace(container, state, navigate);
          } catch (err) {
            UI.showToast(err.message, "error");
          }
        });
      });
    } catch (err) {
      container.innerHTML = UI.errorState(err.message, 'data-retry-ws="1"');
      const rBtn = container.querySelector("[data-retry-ws]");
      if (rBtn) rBtn.addEventListener("click", function () { renderMyWorkspace(container, state, navigate); });
    }
  }

  global.WorkspaceView = { render: renderMyWorkspace };
})(window);
