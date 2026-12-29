/* SP-M05 (Agent 4B): Màn hình 2 — Sức khỏe dữ liệu (Drill-down, Airflow Grid 9 trạng thái, Asset Detail) */
(function (global) {
  "use strict";

  const ALL_9_STATUSES = [
    ["PASS", "Đạt"], ["WARN", "Cảnh báo"], ["FAIL", "Lỗi"], ["SHADOW", "Chạy thử"],
    ["SKIP", "Bỏ qua"], ["MAINTENANCE", "Bảo trì"], ["INSUFFICIENT_DATA", "Thiếu dữ liệu"],
    ["NOT_EVALUATED", "Chưa đánh giá"], ["UNKNOWN", "Không xác định"],
  ];

  // ISSUE-35: trạng thái của cả miền; "Ổn định" chỉ khi mọi bảng đã đo và đều đạt
  const DOMAIN_STATE = {
    NOT_SYNCED: ["UNKNOWN", "Chưa đồng bộ"], NO_ASSETS: ["NOT_EVALUATED", "Chưa có bảng"], NOT_MONITORED: ["NOT_EVALUATED", "Chưa giám sát"],
    NOT_EVALUATED: ["NOT_EVALUATED", "Chưa đánh giá"], CANNOT_CHECK: ["UNKNOWN", "Không thể kiểm tra"], LEARNING: ["INSUFFICIENT_DATA", "Đang học dữ liệu"], TRIAL: ["SHADOW", "Đang theo dõi thử"],
    PARTIAL: ["INSUFFICIENT_DATA", "Độ phủ chưa đầy đủ"], STABLE: ["PASS", "Ổn định"], ATTENTION: ["WARN", "Cần chú ý"], FAILING: ["FAIL", "Có lỗi"], URGENT: ["FAIL", "Khẩn cấp"],
  };

  async function renderDataHealth(container, state, navigate, opts) {
    container.innerHTML = UI.skeletonBlock(5);
    const mode = (opts && opts.mode) || state.healthMode || "overview";
    state.healthMode = mode;
    const domFilter = (opts && opts.domain !== undefined) ? opts.domain : (state.healthDomain || "");
    state.healthDomain = domFilter;

    try {
      const qs = domFilter ? ("?domain=" + encodeURIComponent(domFilter)) : "";
      const data = await API.get("/api/v2/data-health" + qs);
      const domains = data.domains || [];
      const assets = data.assets || [];
      const dims = data.dimensions || [];
      const grid = data.grid || { dates: [], rows: [] };

      const modes = [
        ["overview", "Theo miền"],
        ["explore", "Khám phá dữ liệu"],
        ["grid", "Theo ngày"],
        ["assets", "Danh sách bảng (" + assets.length + ")"],
        ["dimensions", "Theo dấu hiệu"],
        ["pipelines", "Luồng xử lý (" + (data.pipelines || []).length + ")"],
      ];

      let exploreData = null;
      const ef = state.exploreFilters || { search: "", domain: domFilter || "", data_product: "", team: "", service: "", ownership: "all", asset_type: "all" };
      if (opts && opts.domain !== undefined && mode === "explore") ef.domain = opts.domain;
      state.exploreFilters = ef;

      if (mode === "explore") {
        const eqs = new URLSearchParams();
        if (ef.search) eqs.set("search", ef.search);
        if (ef.domain) eqs.set("domain", ef.domain);
        if (ef.data_product) eqs.set("data_product", ef.data_product);
        if (ef.team) eqs.set("team", ef.team);
        if (ef.service) eqs.set("service", ef.service);
        if (ef.ownership && ef.ownership !== "all") eqs.set("ownership", ef.ownership);
        if (ef.asset_type && ef.asset_type !== "all") eqs.set("asset_type", ef.asset_type);
        exploreData = await API.get("/api/v2/explore/assets" + (eqs.toString() ? ("?" + eqs.toString()) : ""));
      }

      let bodyHtml = "";
      if (mode === "explore") {
        const eItems = (exploreData && exploreData.items) || [];
        const eTree = (exploreData && exploreData.tree) || { services: [], pipelines: [], dashboards: [] };
        const eFacets = (exploreData && exploreData.facets) || { domains: [], data_products: [], teams: [], services: [] };
        const ownChoices = [
          ["all", "Tất cả được phép"],
          ["mine", "Tôi sở hữu"],
          ["my_team", "Nhóm tôi sở hữu"],
          ["readable", "Tôi được xem"],
        ];
        const treeHtml = (eTree.services || []).map(function (sv) {
          return `<details class="explore-tree-node" open>
            <summary><strong>${UI.esc(sv.name)}</strong></summary>
            ${(sv.databases || []).map(function (db) {
              return `<details class="explore-tree-branch" open>
                <summary>${UI.esc(db.name)}</summary>
                ${(db.schemas || []).map(function (sc) {
                  return `<details class="explore-tree-branch">
                    <summary>${UI.esc(sc.name)} <span class="xs muted">(${sc.assets.length})</span></summary>
                    <ul class="explore-tree-list">
                      ${sc.assets.map(function (t) {
                        return `<li><button type="button" class="ws-link xs" data-open-asset="${UI.esc(t.fqn)}" data-open-asset-id="${UI.esc(t.asset_id)}">${UI.esc(t.name)}${t.p1_count > 0 ? " [P1]" : ""}</button></li>`;
                      }).join("")}
                    </ul>
                  </details>`;
                }).join("")}
              </details>`;
            }).join("")}
          </details>`;
        }).join("");
        const manyOm = new Set(eItems.map(it => it.om_instance)).size > 1;
        const pipeCount = (eTree.pipelines || []).length;
        const dashCount = (eTree.dashboards || []).length;
        bodyHtml = `
          <section class="card stack-md" data-sp21-explore>
            <div class="explore-toolbar">
              <input type="search" class="input" id="exploreSearchInput" data-explore-search aria-label="Tìm bảng" placeholder="Tìm tên bảng" value="${UI.esc(ef.search)}">
              <select class="select" id="exploreDomainFilter" data-explore-domain aria-label="Lọc miền">
                <option value="">Tất cả miền</option>
                ${(eFacets.domains || []).map(function (d) { return `<option value="${UI.esc(d.id)}" ${ef.domain === d.id ? "selected" : ""}>${UI.esc(UI.unitVi(d.id))} (${d.count})</option>`; }).join("")}
              </select>
              <select class="select" id="exploreServiceFilter" data-explore-service aria-label="Lọc kho dữ liệu">
                <option value="">Tất cả kho dữ liệu</option>
                ${(eFacets.services || []).map(function (s) { return `<option value="${UI.esc(s.id)}" ${ef.service === s.id ? "selected" : ""}>${UI.esc(s.id)} (${s.count})</option>`; }).join("")}
              </select>
              <select class="select" id="exploreTeamFilter" data-explore-team aria-label="Lọc Đội phụ trách">
                <option value="">Tất cả đội</option>
                ${(eFacets.teams || []).map(function (t) { return `<option value="${UI.esc(t.id)}" ${ef.team === t.id ? "selected" : ""}>${UI.esc(UI.teamVi(t.id))} (${t.count})</option>`; }).join("")}
              </select>
              <select class="select" id="exploreProductFilter" data-explore-product aria-label="Lọc sản phẩm dữ liệu">
                <option value="">Tất cả sản phẩm dữ liệu</option>
                ${(eFacets.data_products || []).map(function (p) { return `<option value="${UI.esc(p.id)}" ${ef.data_product === p.id ? "selected" : ""}>${UI.esc(p.id)} (${p.count})</option>`; }).join("")}
              </select>
            </div>
            <div class="row-wrap" role="group" aria-label="Lọc theo quyền sở hữu">
              ${ownChoices.map(function (pair) {
                return `<button type="button" class="btn btn-sm ${ef.ownership === pair[0] ? "btn-primary" : ""}" data-explore-own="${pair[0]}" aria-pressed="${ef.ownership === pair[0]}">${UI.esc(pair[1])}</button>`;
              }).join("")}
              <span class="xs muted">Đang hiển thị <strong>${eItems.length}</strong> / ${exploreData.total_permitted || 0} bảng bạn được xem</span>
            </div>
            <div class="explore-layout">
              <aside class="explore-tree card" aria-label="Cây danh mục OpenMetadata">
                <h2 class="card-title">Cây danh mục</h2>
                ${treeHtml || `<p class="xs muted">Không có bảng phù hợp bộ lọc hoặc ngoài phạm vi quyền.</p>`}
                ${pipeCount ? `<div class="xs muted">Pipeline: ${pipeCount}</div>` : ""}
                ${dashCount ? `<div class="xs muted">Dashboard: ${dashCount}</div>` : ""}
              </aside>
              <div class="explore-results">
                ${!eItems.length ? UI.emptyState("Không tìm thấy bảng phù hợp", "Thử xóa bộ lọc tìm kiếm hoặc kiểm tra quyền tại Quản trị → Vì sao có quyền?.") : `
                <div class="table-wrap"><table class="data-table">
                  <thead><tr><th scope="col">Bảng</th><th scope="col">Miền / Sản phẩm</th><th scope="col">Chủ sở hữu</th><th scope="col">Sự cố</th><th scope="col">Mở</th></tr></thead>
                  <tbody>${eItems.map(function (it) {
                    const domLabel = (it.domains && it.domains.length) ? it.domains.map(UI.unitVi).join(", ") : "Chưa gán miền";
                    const ownBadge = it.owner_status === "MISSING_OWNER"
                      ? UI.statusBadge("WARN", "Chưa có chủ sở hữu")
                      : (it.owner_status === "INACTIVE_OWNER_ONLY" ? UI.statusBadge("FAIL", "Chủ sở hữu đã ngừng hoạt động") : `<span class="xs">${UI.esc((it.owners || []).map(UI.teamVi).join(", ") || "—")}</span>`);
                    return `<tr>
                      <td><strong>${UI.esc(it.name)}</strong><div class="mono xs muted">${UI.esc(it.fqn)}</div>${manyOm ? `<div class="xs muted">Từ OpenMetadata ${UI.esc(it.om_instance)}</div>` : ""}</td>
                      <td>${UI.esc(domLabel)}${it.data_product ? `<div class="xs muted">${UI.esc(it.data_product)}</div>` : ""}</td>
                      <td>${ownBadge}</td>
                      <td class="tabular">${it.open_incident_count}${it.p1_count > 0 ? " " + UI.priorityBadge("P1") : ""}</td>
                      <td><button type="button" class="btn btn-sm" data-open-asset="${UI.esc(it.fqn)}" data-open-asset-id="${UI.esc(it.asset_id)}">Chi tiết</button></td>
                    </tr>`;
                  }).join("")}</tbody>
                </table></div>`}
              </div>
            </div>
          </section>`;
      } else if (mode === "overview") {
        bodyHtml = `
          <div class="grid-3">
            ${domains.map(function (d) {
              const pct = d.pass_ratio_pct != null ? (d.pass_ratio_pct + "%") : "Chưa đo";
              return `<article class="card stack-sm">
                <div class="card-header">
                  <strong>${UI.esc(d.name_vi || d.name || UI.unitVi(d.id))}</strong>
                  ${UI.statusBadge(...DOMAIN_STATE[d.health_state])}
                </div>
                <div class="xs muted">Sản phẩm dữ liệu: ${UI.esc(d.data_product)}</div>
                <div class="kv-row"><span>Tỷ lệ bảng đạt</span><strong class="tabular">${UI.esc(pct)} (${d.pass_count}/${d.evaluated_count})</strong></div>
                <div class="kv-row"><span>Lỗi / Cảnh báo / Thiếu DL</span><span class="tabular">${d.fail_count} / ${d.warn_count} / ${d.insufficient_count}</span></div>
                <div class="kv-row"><span>Đang giám sát / Tổng số bảng</span><span class="tabular">${d.monitored_count} / ${d.asset_count}</span></div>
                <div class="kv-row"><span>Sự cố mở</span><strong class="tabular">${d.open_incidents}</strong></div>
                <div class="row-wrap">
                  <button type="button" class="btn btn-sm btn-primary" data-drill-domain="${UI.esc(d.id)}">Xem các bảng</button>
                  <button type="button" class="btn btn-sm" data-grid-domain="${UI.esc(d.id)}">Xem theo ngày</button>
                </div>
              </article>`;
            }).join("")}
          </div>
          <p class="xs muted">Tỷ lệ đạt chỉ tính trên các bảng đã đo. Bảng chưa đo hoặc thiếu dữ liệu không được coi là đạt.</p>`;
      } else if (mode === "grid") {
        bodyHtml = `
          <section class="card">
            <div class="grid-legend" aria-label="Chú thích 9 trạng thái">
              ${ALL_9_STATUSES.map(function (pair) {
                return `<span class="legend-item"><span class="grid-cell-btn cell-${pair[0]}" aria-hidden="true">${UI.gridGlyph(pair[0])}</span><span>${UI.esc(pair[1])}</span></span>`;
              }).join("")}
            </div>
            <div class="grid-scroll">
              <table class="status-grid-table">
                <thead>
                  <tr>
                    <th scope="col" class="sticky-col">Bảng</th>
                    ${grid.dates.map(function (dt) { return `<th scope="col">${UI.esc(dt)}</th>`; }).join("")}
                  </tr>
                </thead>
                <tbody>
                  ${grid.rows.map(function (r, rIdx) {
                    return `<tr>
                      <td class="sticky-col">
                        <button type="button" class="btn btn-ghost btn-sm" data-open-asset="${UI.esc(r.asset_fqn)}" data-open-asset-id="${UI.esc(r.asset_id || r.asset_fqn)}"><strong>${UI.esc(r.name)}</strong></button>
                        <div class="xs muted">${UI.esc(UI.unitVi(r.domain))} · Mức quan trọng: ${r.tier ?? "chưa xác định"}</div>
                      </td>
                      ${r.cells.map(function (c, cIdx) {
                        return `<td><button type="button" class="grid-cell-btn cell-${UI.esc(c.status)}" data-grid-cell="${rIdx}:${cIdx}" title="${UI.esc(c.detail)}" aria-label="${UI.esc(c.detail)}">${UI.gridGlyph(c.status)}</button></td>`;
                      }).join("")}
                    </tr>`;
                  }).join("")}
                </tbody>
              </table>
            </div>
          </section>`;
      } else if (mode === "assets") {
        bodyHtml = `
          <section class="card">
            <div class="table-wrap">
              <table class="data-table">
                <thead><tr><th scope="col">Bảng</th><th scope="col">Miền</th><th scope="col">Mức quan trọng</th><th scope="col">Trạng thái</th><th scope="col">14 ngày qua</th><th scope="col">Sự cố mở</th><th scope="col">Chi tiết</th></tr></thead>
                <tbody>
                  ${assets.map(function (a) {
                    return `<tr>
                      <td><strong>${UI.esc(a.fqn.split(".").pop())}</strong><div class="mono xs muted">${UI.esc(a.fqn)}</div></td>
                      <td>${UI.esc(UI.unitVi(a.domain))}</td>
                      <td class="tabular">${a.tier ?? "Chưa xác định"}</td>
                      <td>${UI.statusBadge(a.status)}</td>
                      <td>${UI.renderSparklineSvg(a.sparkline)}</td>
                      <td class="tabular">${a.open_incident_count}</td>
                      <td><button type="button" class="btn btn-sm" data-open-asset="${UI.esc(a.fqn)}" data-open-asset-id="${UI.esc(a.asset_id || a.fqn)}">Mở</button></td>
                    </tr>`;
                  }).join("")}
                </tbody>
              </table>
            </div>
          </section>`;
      } else if (mode === "dimensions") {
        bodyHtml = `
          <div class="grid-3">
            ${dims.map(function (dm) {
              return `<div class="card stack-sm">
                <div class="row-wrap"><strong title="${UI.esc(dm.dq_code)}">${UI.esc(UI.DQ_GOALS_VI[dm.dq_code] || dm.dq_code)}</strong>${UI.statusBadge(dm.status)}</div>
                <div class="small muted">Sự cố đang mở: <strong>${dm.open_count}</strong> (${dm.p1_count} khẩn cấp)</div>
              </div>`;
            }).join("")}
          </div>`;
      } else {
        bodyHtml = !(data.pipelines || []).length ? UI.emptyState("Chưa có luồng xử lý nào", "Danh sách này lấy từ OpenMetadata. Khai báo pipeline ở đó rồi đồng bộ lại.") : `
          <section class="card">
            <div class="table-wrap">
              <table class="data-table">
                <thead><tr><th scope="col">Luồng xử lý</th><th scope="col">Tên đầy đủ</th><th scope="col">Miền</th><th scope="col">Đội phụ trách</th></tr></thead>
                <tbody>
                  ${(data.pipelines || []).map(function (p) {
                    return `<tr><td class="mono">${UI.esc(p.pipeline_id)}</td><td class="mono">${UI.esc(p.fqn)}</td><td>${UI.esc(UI.unitVi(p.domain))}</td><td>${UI.esc(UI.teamVi(p.owner_team))}</td></tr>`;
                  }).join("")}
                </tbody>
              </table>
            </div>
          </section>`;
      }

      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>Sức khỏe dữ liệu</h1>
            <p class="page-subtitle">Bảng nào đang đạt, bảng nào có lỗi, bảng nào chưa được đo.</p>
          </div>
          <div class="row-wrap">
            <select class="select" id="healthDomSelect" aria-label="Lọc theo domain">
              <option value="">Tất cả miền</option>
              ${domains.map(function (d) { return `<option value="${UI.esc(d.id)}" ${domFilter === d.id ? "selected" : ""}>${UI.esc(d.name_vi || d.name || UI.unitVi(d.id))}</option>`; }).join("")}
            </select>
          </div>
        </div>
        <div class="tabs" role="tablist">
          ${modes.map(function (m) {
            return `<button type="button" role="tab" class="tab-btn ${mode === m[0] ? "active" : ""}" data-health-mode="${m[0]}">${UI.esc(m[1])}</button>`;
          }).join("")}
        </div>
        ${bodyHtml}
      `;

      container.querySelector("#healthDomSelect").addEventListener("change", function (ev) {
        renderDataHealth(container, state, navigate, { mode: mode, domain: ev.target.value });
      });
      container.querySelectorAll("[data-health-mode]").forEach(function (btn) {
        btn.addEventListener("click", function () { renderDataHealth(container, state, navigate, { mode: btn.dataset.healthMode }); });
      });
      if (mode === "explore") {
        const rerun = function (patch) {
          state.exploreFilters = Object.assign({}, ef, patch);
          renderDataHealth(container, state, navigate, { mode: "explore", domain: state.exploreFilters.domain });
        };
        const sInp = container.querySelector("#exploreSearchInput");
        if (sInp) {
          sInp.addEventListener("keydown", function (ev) {
            if (ev.key === "Enter") rerun({ search: sInp.value.trim() });
          });
          sInp.addEventListener("search", function () { rerun({ search: sInp.value.trim() }); });
        }
        const dSel = container.querySelector("#exploreDomainFilter");
        if (dSel) dSel.addEventListener("change", function () { rerun({ domain: dSel.value }); });
        const svSel = container.querySelector("#exploreServiceFilter");
        if (svSel) svSel.addEventListener("change", function () { rerun({ service: svSel.value }); });
        const tSel = container.querySelector("#exploreTeamFilter");
        if (tSel) tSel.addEventListener("change", function () { rerun({ team: tSel.value }); });
        const pSel = container.querySelector("#exploreProductFilter");
        if (pSel) pSel.addEventListener("change", function () { rerun({ data_product: pSel.value }); });
        container.querySelectorAll("[data-explore-own]").forEach(function (btn) {
          btn.addEventListener("click", function () { rerun({ ownership: btn.dataset.exploreOwn }); });
        });
      }
      container.querySelectorAll("[data-drill-domain]").forEach(function (btn) {
        btn.addEventListener("click", function () { renderDataHealth(container, state, navigate, { mode: "assets", domain: btn.dataset.drillDomain }); });
      });
      container.querySelectorAll("[data-grid-domain]").forEach(function (btn) {
        btn.addEventListener("click", function () { renderDataHealth(container, state, navigate, { mode: "grid", domain: btn.dataset.gridDomain }); });
      });
      container.querySelectorAll("[data-open-asset]").forEach(function (btn) {
        btn.addEventListener("click", function () { navigate("asset_detail", { fqn: btn.dataset.openAssetId || btn.dataset.openAsset }); });
      });
      container.querySelectorAll("[data-grid-cell]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          const parts = btn.dataset.gridCell.split(":");
          const cell = grid.rows[Number(parts[0])].cells[Number(parts[1])];
          UI.openDrawer("Bằng chứng ô Grid · " + cell.date, `
            <div class="stack-md">
              <div class="kv-row"><span>Bảng</span><strong class="mono">${UI.esc(cell.asset_fqn)}</strong></div>
              ${cell.asset_id ? `<div class="kv-row"><span>Asset ID</span><span class="mono xs">${UI.esc(cell.asset_id)}</span></div>` : ""}
              <div class="kv-row"><span>Ngày dữ liệu</span><strong>${UI.esc(cell.date)}</strong></div>
              <div class="kv-row"><span>Trạng thái</span>${UI.statusBadge(cell.status)}</div>
              <div class="kv-row"><span>Giá trị tổng hợp</span><span class="tabular">${cell.observed_value == null ? "Không có dữ liệu (Không suy diễn PASS)" : UI.esc(cell.observed_value)}</span></div>
              <p class="small muted">${UI.esc(cell.detail)}</p>
              <button type="button" class="btn btn-primary" id="drawerOpenAsset">Mở chi tiết bảng</button>
            </div>
          `);
          const openBtn = document.getElementById("drawerOpenAsset");
          if (openBtn) openBtn.addEventListener("click", function () { UI.closeDrawer(); navigate("asset_detail", { fqn: cell.asset_id || cell.asset_fqn }); });
        });
      });
    } catch (err) {
      container.innerHTML = UI.errorState(err.message);
    }
  }

  async function renderAssetDetail(container, state, navigate, fqn, detailTab) {
    container.innerHTML = UI.skeletonBlock(5);
    const activeTab = detailTab || state.assetDetailTab || "overview";
    state.assetDetailTab = activeTab;
    try {
      const data = await API.get("/api/v2/assets/" + encodeURIComponent(fqn));
      const a = data.asset;
      const own = data.owner_resolution;
      const dTabs = [
        ["overview", "Tổng quan"],
        ["quality", "Chất lượng"],
        ["impact", "Ảnh hưởng"],
        ["incidents", "Sự cố (" + (data.incidents || []).length + ")"],
      ];
      let dBody = "";
      if (activeTab === "overview") {
        dBody = `
          <section class="card stack-sm">
            <h2 class="card-title">Nhận diện &amp; Ownership (Nguồn: ${UI.esc(a.source || "OpenMetadata mô phỏng")})</h2>
            <div class="kv-row"><span>OM asset_id ổn định</span><strong class="mono">${UI.esc(a.asset_id)}</strong></div>
            <div class="kv-row"><span>Owner hoạt động</span><strong>${UI.esc((own.responsible_owners || []).join(", ") || "Chưa gán owner")}</strong></div>
            <div class="kv-row"><span>Đội phụ trách</span><strong>${UI.esc(own.responsible_team || "Chưa gán")}</strong></div>
            <div class="kv-row"><span>Trạng thái ownership</span>${UI.statusBadge(own.owner_status === "MISSING_OWNER" ? "WARN" : "PASS", own.owner_status)}</div>
            <div class="kv-row"><span>Liên kết OpenMetadata (v${UI.esc(data.openmetadata_ref.om_version || "1.5")})</span><span class="badge badge-info">${UI.esc(data.openmetadata_ref.status)}</span></div>
            ${data.deep_links && data.deep_links.ew_to_om ? `<div class="kv-row"><span>OM Table / Lineage</span><span class="mono xs">${UI.esc(data.deep_links.ew_to_om.table_url)}</span></div>` : ""}
          </section>`;
      } else if (activeTab === "quality") {
        dBody = `
          <section class="card stack-sm">
            <div class="card-header"><h2 class="card-title">Lịch sử chất lượng tổng hợp (90 ngày gần nhất)</h2></div>
            ${UI.renderTimeSeriesSvg((data.history_90d || []).slice(-30))}
            <div class="xs muted">Số giám sát của bảng này: <strong>${(data.monitors || []).length}</strong></div>
          </section>`;
      } else if (activeTab === "impact") {
        dBody = `
          <section class="card stack-sm">
            <h2 class="card-title">Ảnh hưởng Lineage &amp; Dashboard (Đã lọc theo quyền hiệu lực)</h2>
            ${UI.renderLineageSvg(a.name, data.upstreams, data.downstreams)}
            <div class="xs muted">Upstream được phép xem: ${UI.esc((data.upstreams || []).join(", ") || "Không có")}</div>
            <div class="xs muted">Downstream được phép xem: ${UI.esc((data.downstreams || []).join(", ") || "Không có")}</div>
            <div class="xs muted">Dashboard bị ảnh hưởng: ${UI.esc((data.impacted_dashboards || []).join(", ") || "Không có")}</div>
          </section>`;
      } else {
        dBody = `
          <section class="card">
            <div class="card-header"><h2 class="card-title">Sự cố liên quan (${(data.incidents || []).length})</h2></div>
            ${!(data.incidents || []).length ? UI.emptyState("Bảng này chưa có sự cố nào", "") : `
            <div class="table-wrap"><table class="data-table">
              <thead><tr><th scope="col">Mã</th><th scope="col">Mức độ</th><th scope="col">Tiêu đề</th><th scope="col">Trạng thái</th><th scope="col">Mở</th></tr></thead>
              <tbody>${data.incidents.map(function (i) {
                return `<tr><td class="mono">${UI.esc(i.incident_id)}</td><td>${UI.priorityBadge(i.priority)}</td><td>${UI.esc(i.title)}</td><td>${UI.statusBadge(i.incident_status)}</td><td><button type="button" class="btn btn-sm" data-open-inc="${UI.esc(i.incident_id)}">Chi tiết</button></td></tr>`;
              }).join("")}</tbody>
            </table></div>`}
          </section>`;
      }
      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>${UI.esc(a.name)}</h1>
            <p class="page-subtitle mono">${UI.esc(a.fqn)} · Miền: ${UI.esc(UI.unitVi(a.domain))} · Mức quan trọng: ${a.tier ?? "chưa xác định"}</p>
          </div>
          <div class="row-wrap">
            <button type="button" class="btn" data-back-health>Quay lại ${state.healthMode === "explore" ? "Khám phá dữ liệu" : "Sức khỏe dữ liệu"}</button>
            <button type="button" class="btn btn-primary" data-create-mon="${UI.esc(a.fqn)}">Thêm giám sát</button>
          </div>
        </div>
        <div class="tabs" role="tablist" data-asset-detail-tabs>
          ${dTabs.map(function (t) {
            return `<button type="button" role="tab" class="tab-btn ${activeTab === t[0] ? "active" : ""}" data-asset-tab="${t[0]}" aria-selected="${activeTab === t[0]}">${UI.esc(t[1])}</button>`;
          }).join("")}
        </div>
        ${dBody}
      `;
      container.querySelector("[data-back-health]").addEventListener("click", function () {
        navigate("data_health", { mode: state.healthMode || "overview", domain: (state.exploreFilters && state.exploreFilters.domain) || state.healthDomain || "" });
      });
      container.querySelectorAll("[data-asset-tab]").forEach(function (btn) {
        btn.addEventListener("click", function () { renderAssetDetail(container, state, navigate, fqn, btn.dataset.assetTab); });
      });
      container.querySelector("[data-create-mon]").addEventListener("click", function () { navigate("monitor_config", { prefillAsset: a.fqn, prefillAssetId: a.asset_id, openWizard: true }); });
      container.querySelectorAll("[data-open-inc]").forEach(function (btn) {
        btn.addEventListener("click", function () { navigate("incident_detail", { incidentId: btn.dataset.openInc }); });
      });
    } catch (err) {
      container.innerHTML = UI.errorState(err.message);
    }
  }

  global.DataHealthView = { render: renderDataHealth, renderAsset: renderAssetDetail };
})(window);
