/* SP-M05 (Agent 4A): Màn hình 1 — Công việc của tôi (My Workspace) */
(function (global) {
  "use strict";

  async function renderMyWorkspace(container, state, navigate) {
    container.innerHTML = UI.skeletonBlock(5);
    const f = state.workspaceFilters;
    const request = Symbol();
    container.workspaceRequest = request;
    const qs = new URLSearchParams({
      scope: f.scope, search: f.search, priority: f.priority, status: f.status,
      page: String(f.page), page_size: "10",
    });
    try {
      const data = await API.get("/api/v2/my-workspace?" + qs.toString());
      if (container.workspaceRequest !== request || container.dataset.view !== "my_workspace" || f !== state.workspaceFilters) return;
      const k = data.kpis || {};
      const items = data.items || [];
      const plans = data.pending_plans || [];
      const prov = data.provenance_summary || { breakdown: [], total: 0 };

      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>Công việc của tôi</h1>
            <p class="page-subtitle">Tổng quan toàn bộ phạm vi bạn được phép xem. Bộ lọc chỉ áp dụng cho danh sách sự cố.</p>
          </div>
          <div class="row-wrap">
            <button type="button" class="btn btn-primary" data-ws-saved="p1_urgent">${UI.icon("incident")} Lọc sự cố khẩn cấp</button>
          </div>
        </div>

        <section class="kpi-grid ws-metrics" aria-label="Tổng quan công việc">
          ${[
            ["incident", "Khẩn cấp", k.urgent_p1, "Sự cố P1 đang mở"],
            ["bell", "Sắp hoặc đã quá hạn", k.near_or_overdue_sla, "Còn tối đa 30 phút hoặc đã trễ"],
            ["health", "Đang xử lý", k.in_progress, "Từ tiếp nhận đến chờ phục hồi"],
            ["gov", "Chờ tôi duyệt", k.pending_approvals, "Phương án cần quyết định"]
          ].map(([icon, label, count, hint]) => `
            <div class="kpi-card">
              <span class="metric-icon">${UI.icon(icon)}</span>
              <span class="kpi-label">${label}</span>
              <strong class="kpi-value">${UI.esc(count ?? "—")}</strong>
              <span class="kpi-sub">${hint}</span>
            </div>`).join("")}
        </section>

        ${plans.length ? `
        <section class="card">
          <div class="card-header">
            <h2 class="card-title">Chờ phê duyệt phương án (${plans.length})</h2>
            <button type="button" class="btn btn-sm" data-nav-target="ai_advisor">Xem tất cả phương án</button>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th scope="col">Mã phương án</th><th scope="col">Sự cố</th><th scope="col">Nội dung đề xuất</th><th scope="col">Người lập</th><th scope="col">Trạng thái</th><th scope="col">Thao tác</th></tr></thead>
              <tbody>
                ${plans.map(function (pl) {
                  return `<tr>
                    <td class="mono">${UI.esc(pl.plan_id)}</td>
                    <td class="mono">${UI.esc(pl.incident_id)}</td>
                    <td>${UI.esc(pl.title)}</td>
                    <td>${UI.esc(pl.proposer_name || pl.proposer_id)}</td>
                    <td>${UI.statusBadge(pl.state)}</td>
                    <td><button type="button" class="btn btn-sm btn-primary" data-open-incident="${UI.esc(pl.incident_id)}" data-open-tab="ai">Xem phương án</button></td>
                  </tr>`;
                }).join("")}
              </tbody>
            </table>
          </div>
        </section>` : ""}

        ${(data.forecasts || []).length ? `
        <section class="card stack-sm" id="wsForecasts">
          <div class="card-header"><h2 class="card-title">Sắp vượt ngưỡng (${data.forecasts.length})</h2><span class="small muted">Chưa có sự cố. Xử lý từ bây giờ thì không phải mở sự cố.</span></div>
          <div class="table-wrap"><table class="data-table"><thead><tr><th scope="col">Giám sát</th><th scope="col">Bảng</th><th scope="col">Kỳ gần nhất</th><th scope="col">Dự báo</th></tr></thead>
          <tbody>${data.forecasts.map(m => `<tr>
            <td><button type="button" class="link-btn" data-fc-monitor="${UI.esc(m.monitor_id)}">${UI.esc(m.name_vi)}</button></td>
            <td><button type="button" class="link-btn" data-fc-asset="${UI.esc(m.asset_id || m.asset_fqn)}">${UI.esc(m.asset_fqn.split(".").slice(-2).join("."))}</button></td>
            <td class="tabular">${UI.esc(UI.metricVi(m.dq_code, m.last_run.value))}<div class="xs muted">Kỳ ${UI.esc(m.last_run.observed_for)}</div></td>
            <td class="small">${UI.esc(UI.forecastVi(m.dq_code, m.last_run.forecast))}</td></tr>`).join("")}</tbody></table></div>
        </section>` : ""}

        <section class="card ws-queue" aria-labelledby="queueTitle">
          <div class="card-header">
            <h2 class="card-title" id="queueTitle">Sự cố cần xử lý <span class="ws-total tabular">${UI.esc(data.total)}</span></h2>
            <span class="small muted">Việc gấp và sắp hết hạn ở trên cùng</span>
          </div>
          <div class="table-toolbar">
            <div class="toolbar-group">
              <button type="button" class="btn btn-sm ${f.scope === "all" ? "btn-primary" : ""}" aria-pressed="${f.scope === "all"}" data-ws-scope="all">Tất cả</button>
              <button type="button" class="btn btn-sm ${f.scope === "mine" ? "btn-primary" : ""}" aria-pressed="${f.scope === "mine"}" data-ws-scope="mine">Của tôi</button>
              <button type="button" class="btn btn-sm ${f.scope === "team" ? "btn-primary" : ""}" aria-pressed="${f.scope === "team"}" data-ws-scope="team">Của nhóm</button>
            </div>
            <form class="toolbar-group ws-filter" role="search">
              <input type="search" class="input" id="wsSearch" placeholder="Tìm mã, tiêu đề, bảng..." value="${UI.esc(f.search)}" aria-label="Tìm công việc">
              <select class="select" id="wsPri" aria-label="Lọc mức độ">
                <option value="">Mọi mức độ</option>
                <option value="P1" ${f.priority === "P1" ? "selected" : ""}>P1 · Khẩn cấp</option>
                <option value="P2" ${f.priority === "P2" ? "selected" : ""}>P2 · Cao</option>
                <option value="P3" ${f.priority === "P3" ? "selected" : ""}>P3 · Trung bình</option>
              </select>
              <button class="btn btn-sm" type="submit">${UI.icon("search")} Tìm</button>
              <button class="btn btn-sm btn-ghost" type="button" data-ws-saved="reset">Xóa bộ lọc</button>
            </form>
          </div>

          ${items.length === 0 ? UI.emptyState(f.search || f.priority || f.scope !== "all" ? "Không có sự cố khớp bộ lọc" : "Không có sự cố nào cần xử lý", f.search || f.priority || f.scope !== "all" ? "Bấm Xóa bộ lọc để xem tất cả." : "Khi giám sát phát hiện bất thường, sự cố sẽ hiện ở đây.") : `
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th scope="col">Mức độ</th>
                  <th scope="col">Sự cố</th>
                  <th scope="col">Bảng / Miền</th>
                  <th scope="col">Hạn xử lý</th>
                  <th scope="col">Trạng thái / Phụ trách</th>
                  <th scope="col">Thao tác</th>
                </tr>
              </thead>
              <tbody>
                ${items.map(function (inc) {
                  const [slaCls, slaText] = UI.slaOf(inc);
                  const canClaim = inc.incident_status === "NEW" && state.user.permissions.indexOf("claim_incident") >= 0;
                  return `<tr>
                    <td>${UI.priorityBadge(inc.priority)}</td>
                    <td>
                      <button type="button" class="ws-link" data-open-incident="${UI.esc(inc.incident_id)}">${UI.esc(inc.title)}</button>
                      <div class="xs muted">${UI.esc(inc.incident_id)} · ${UI.esc(UI.originVi(inc.provenance))}</div>
                    </td>
                    <td><span class="mono">${UI.esc(inc.asset_name)}</span><div class="xs muted">${UI.esc(UI.unitVi(inc.domain))}</div></td>
                    <td class="tabular"><span class="badge ${slaCls}">${UI.esc(slaText)}</span></td>
                    <td>${UI.statusBadge(inc.incident_status)}<div class="xs muted">${UI.esc(inc.assignee_name || inc.assignee_id || (inc.assignment_status === "OWNERLESS_QUEUE" ? "Chưa có chủ sở hữu" : "Chưa giao"))}</div></td>
                    <td><div class="ws-actions">
                      ${canClaim ? `<button type="button" class="btn btn-sm btn-primary" data-quick-claim="${UI.esc(inc.incident_id)}" data-ver="${inc.version}">Tiếp nhận</button>` : `<button type="button" class="btn btn-sm" data-open-incident="${UI.esc(inc.incident_id)}">Xem chi tiết</button>`}
                    </div></td>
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

        ${prov.breakdown && prov.breakdown.length ? `
        <details class="card ws-origin">
          <summary>Nguồn sự cố · ${UI.esc(prov.total)} sự cố trong phạm vi truy cập</summary>
          <div class="row-wrap">${prov.breakdown.map(b => `<span class="badge badge-info">${UI.esc(UI.originVi(b.provenance))} · ${UI.esc(b.open)} đang mở / ${UI.esc(b.total)}</span>`).join("")}</div>
        </details>` : ""}
        <section class="card">
          <div class="card-header"><h2 class="card-title">Lịch sử hoạt động gần đây</h2></div>
          <div class="timeline">
            ${(data.recent_activity || []).slice(0, 5).map(function (a) {
              return `<div class="timeline-item small"><strong title="${UI.esc(a.action)}">${UI.esc(UI.actionVi(a.action))}</strong> ${UI.esc(UI.plain(a.detail))} <span class="xs muted">${UI.esc(a.actor_id)}, ${UI.esc(UI.time(a.recorded_at))}</span></div>`;
            }).join("")}
          </div>
        </section>
      `;

      container.querySelectorAll("[data-ws-scope]").forEach(function (btn) {
        btn.addEventListener("click", function () { f.scope = btn.dataset.wsScope; f.page = 1; renderMyWorkspace(container, state, navigate); });
      });
      container.querySelectorAll("[data-fc-monitor]").forEach(b => b.addEventListener("click", () => navigate("monitor_config", { tab: "list", monitorId: b.dataset.fcMonitor })));
      container.querySelectorAll("[data-fc-asset]").forEach(b => b.addEventListener("click", () => navigate("asset_detail", { fqn: b.dataset.fcAsset, tab: "quality" })));
      container.querySelectorAll("[data-ws-saved]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          if (btn.dataset.wsSaved === "p1_urgent") { f.priority = "P1"; f.scope = "all"; f.page = 1; }
          else { f.priority = ""; f.status = ""; f.search = ""; f.scope = "all"; f.page = 1; }
          renderMyWorkspace(container, state, navigate);
        });
      });
      const sInp = container.querySelector("#wsSearch");
      sInp.form.addEventListener("submit", function (event) { event.preventDefault(); f.search = sInp.value.trim(); f.page = 1; renderMyWorkspace(container, state, navigate); });
      const pSel = container.querySelector("#wsPri");
      if (pSel) pSel.addEventListener("change", function () { f.search = sInp.value.trim(); f.priority = pSel.value; f.page = 1; renderMyWorkspace(container, state, navigate); });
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
            navigate("incident_detail", { incidentId: btn.dataset.quickClaim, tab: "overview" }); // nhận xong là vào xử lý luôn
            UI.showToast("Bạn đang phụ trách sự cố này.", "success");
          } catch (err) {
            UI.showToast(err.message, "error");
          }
        });
      });
    } catch (err) {
      if (container.workspaceRequest !== request || container.dataset.view !== "my_workspace") return;
      container.innerHTML = UI.errorState(err.message, 'data-retry-ws="1"');
      const rBtn = container.querySelector("[data-retry-ws]");
      if (rBtn) rBtn.addEventListener("click", function () { renderMyWorkspace(container, state, navigate); });
    }
  }

  global.WorkspaceView = { render: renderMyWorkspace };
})(window);
