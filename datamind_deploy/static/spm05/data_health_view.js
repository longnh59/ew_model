/* SP-M05 (Agent 4B): Màn hình 2 — Sức khỏe dữ liệu (Drill-down, Airflow Grid 9 trạng thái, Asset Detail) */
(function (global) {
  "use strict";

  const ALL_9_STATUSES = [
    ["PASS", "Đạt"], ["WARN", "Cảnh báo"], ["FAIL", "Lỗi"], ["SHADOW", "Chạy thử"],
    ["SKIP", "Bỏ qua"], ["MAINTENANCE", "Bảo trì"], ["INSUFFICIENT_DATA", "Thiếu dữ liệu"],
    ["NOT_EVALUATED", "Chưa đánh giá"], ["UNKNOWN", "Không xác định"],
  ];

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
        ["overview", "Tổng quan Domain"],
        ["grid", "Status Grid (Airflow)"],
        ["assets", "Danh sách tài sản (" + assets.length + ")"],
        ["dimensions", "16 Nhóm chất lượng"],
        ["pipelines", "Pipeline (" + (data.pipelines || []).length + ")"],
      ];

      let bodyHtml = "";
      if (mode === "overview") {
        bodyHtml = `
          <div class="grid-3">
            ${domains.map(function (d) {
              const pct = d.pass_ratio_pct != null ? (d.pass_ratio_pct + "%") : "Chưa đo";
              return `<article class="card stack-sm">
                <div class="card-header">
                  <strong>${UI.esc(d.name_vi)}</strong>
                  ${d.p1_incidents > 0 ? UI.priorityBadge("P1") : UI.statusBadge("PASS", "Ổn định")}
                </div>
                <div class="xs muted">Data Product: ${UI.esc(d.data_product)}</div>
                <div class="kv-row"><span>Tỷ lệ tài sản đạt</span><strong class="tabular">${UI.esc(pct)} (${d.pass_count}/${d.evaluated_count})</strong></div>
                <div class="kv-row"><span>Lỗi / Cảnh báo / Thiếu DL</span><span class="tabular">${d.fail_count} / ${d.warn_count} / ${d.insufficient_count}</span></div>
                <div class="kv-row"><span>Chưa đánh giá (tách khỏi PASS)</span><span class="tabular">${d.not_evaluated_count}</span></div>
                <div class="kv-row"><span>Sự cố mở</span><strong class="tabular">${d.open_incidents}</strong></div>
                <div class="row-wrap">
                  <button type="button" class="btn btn-sm btn-primary" data-drill-domain="${UI.esc(d.id)}">Drill-down tài sản</button>
                  <button type="button" class="btn btn-sm" data-grid-domain="${UI.esc(d.id)}">Xem Grid</button>
                </div>
              </article>`;
            }).join("")}
          </div>
          <p class="xs muted">Ghi chú minh bạch: Tỷ lệ đạt = pass_count / evaluated_count. Các tài sản NOT_EVALUATED và INSUFFICIENT_DATA không được tính là PASS.</p>`;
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
                    <th scope="col" class="sticky-col">Tài sản / Bảng</th>
                    ${grid.dates.map(function (dt) { return `<th scope="col">${UI.esc(dt)}</th>`; }).join("")}
                  </tr>
                </thead>
                <tbody>
                  ${grid.rows.map(function (r, rIdx) {
                    return `<tr>
                      <td class="sticky-col">
                        <button type="button" class="btn btn-ghost btn-sm" data-open-asset="${UI.esc(r.asset_fqn)}"><strong>${UI.esc(r.name)}</strong></button>
                        <div class="xs muted">${UI.esc(r.domain)} · Tier ${r.tier}</div>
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
                <thead><tr><th scope="col">Tài sản (FQN)</th><th scope="col">Loại</th><th scope="col">Domain</th><th scope="col">Tier</th><th scope="col">Trạng thái</th><th scope="col">Xu hướng 14 ngày</th><th scope="col">Sự cố mở</th><th scope="col">Chi tiết</th></tr></thead>
                <tbody>
                  ${assets.map(function (a) {
                    return `<tr>
                      <td class="mono">${UI.esc(a.fqn)}</td>
                      <td>${UI.esc(a.asset_type)}</td>
                      <td>${UI.esc(a.domain)}</td>
                      <td>Tier ${a.tier}</td>
                      <td>${UI.statusBadge(a.status)}</td>
                      <td>${UI.renderSparklineSvg(a.sparkline)}</td>
                      <td class="tabular">${a.open_incident_count}</td>
                      <td><button type="button" class="btn btn-sm" data-open-asset="${UI.esc(a.fqn)}">Mở tài sản</button></td>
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
                <div class="row-wrap"><strong>${UI.esc(dm.dq_code)}</strong>${UI.statusBadge(dm.status)}</div>
                <div class="small muted">Sự cố đang mở: <strong>${dm.open_count}</strong> (P1: ${dm.p1_count})</div>
              </div>`;
            }).join("")}
          </div>`;
      } else {
        bodyHtml = `
          <section class="card">
            <div class="table-wrap">
              <table class="data-table">
                <thead><tr><th scope="col">Pipeline ID</th><th scope="col">FQN</th><th scope="col">Domain</th><th scope="col">Đội phụ trách</th></tr></thead>
                <tbody>
                  ${(data.pipelines || []).map(function (p) {
                    return `<tr><td class="mono">${UI.esc(p.pipeline_id)}</td><td class="mono">${UI.esc(p.fqn)}</td><td>${UI.esc(p.domain)}</td><td>${UI.esc(p.owner_team)}</td></tr>`;
                  }).join("")}
                </tbody>
              </table>
            </div>
          </section>`;
      }

      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>Sức khỏe dữ liệu doanh nghiệp</h1>
            <p class="page-subtitle">Drill-down: Enterprise &rarr; Domain &rarr; Data Product &rarr; Bảng &rarr; Monitor &rarr; Sự cố.</p>
          </div>
          <div class="row-wrap">
            <select class="select" id="healthDomSelect" aria-label="Lọc theo domain">
              <option value="">Tất cả Domain được phép</option>
              ${domains.map(function (d) { return `<option value="${UI.esc(d.id)}" ${domFilter === d.id ? "selected" : ""}>${UI.esc(d.name_vi)}</option>`; }).join("")}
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
      container.querySelectorAll("[data-drill-domain]").forEach(function (btn) {
        btn.addEventListener("click", function () { renderDataHealth(container, state, navigate, { mode: "assets", domain: btn.dataset.drillDomain }); });
      });
      container.querySelectorAll("[data-grid-domain]").forEach(function (btn) {
        btn.addEventListener("click", function () { renderDataHealth(container, state, navigate, { mode: "grid", domain: btn.dataset.gridDomain }); });
      });
      container.querySelectorAll("[data-open-asset]").forEach(function (btn) {
        btn.addEventListener("click", function () { navigate("asset_detail", { fqn: btn.dataset.openAsset }); });
      });
      container.querySelectorAll("[data-grid-cell]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          const parts = btn.dataset.gridCell.split(":");
          const cell = grid.rows[Number(parts[0])].cells[Number(parts[1])];
          UI.openDrawer("Bằng chứng ô Grid · " + cell.date, `
            <div class="stack-md">
              <div class="kv-row"><span>Tài sản</span><strong class="mono">${UI.esc(cell.asset_fqn)}</strong></div>
              <div class="kv-row"><span>Ngày dữ liệu</span><strong>${UI.esc(cell.date)}</strong></div>
              <div class="kv-row"><span>Trạng thái</span>${UI.statusBadge(cell.status)}</div>
              <div class="kv-row"><span>Giá trị tổng hợp</span><span class="tabular">${cell.observed_value == null ? "Không có dữ liệu (Không suy diễn PASS)" : UI.esc(cell.observed_value)}</span></div>
              <p class="small muted">${UI.esc(cell.detail)}</p>
              <button type="button" class="btn btn-primary" id="drawerOpenAsset">Mở chi tiết tài sản</button>
            </div>
          `);
          const openBtn = document.getElementById("drawerOpenAsset");
          if (openBtn) openBtn.addEventListener("click", function () { UI.closeDrawer(); navigate("asset_detail", { fqn: cell.asset_fqn }); });
        });
      });
    } catch (err) {
      container.innerHTML = UI.errorState(err.message);
    }
  }

  async function renderAssetDetail(container, state, navigate, fqn) {
    container.innerHTML = UI.skeletonBlock(5);
    try {
      const data = await API.get("/api/v2/assets/" + encodeURIComponent(fqn));
      const a = data.asset;
      const own = data.owner_resolution;
      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>${UI.esc(a.name)}</h1>
            <p class="page-subtitle mono">${UI.esc(a.fqn)} · Domain: ${UI.esc(a.domain)} · Tier ${a.tier} · OM UUID: ${UI.esc(a.asset_id)}</p>
          </div>
          <div class="row-wrap">
            <button type="button" class="btn" data-back-health>Quay lại Sức khỏe dữ liệu</button>
            <button type="button" class="btn btn-primary" data-create-mon="${UI.esc(a.fqn)}">Cấu hình Monitor mới</button>
          </div>
        </div>
        <div class="grid-2">
          <section class="card stack-sm">
            <h2 class="card-title">Nhận diện &amp; Ownership (Nguồn: OpenMetadata mô phỏng)</h2>
            <div class="kv-row"><span>Owner hoạt động</span><strong>${UI.esc((own.responsible_owners || []).join(", ") || "Chưa gán owner")}</strong></div>
            <div class="kv-row"><span>Đội phụ trách</span><strong>${UI.esc(own.responsible_team)}</strong></div>
            <div class="kv-row"><span>Trạng thái ownership</span>${UI.statusBadge(own.owner_status === "MISSING_OWNER" ? "WARN" : "PASS", own.owner_status)}</div>
            <div class="kv-row"><span>Liên kết OpenMetadata (v${UI.esc(data.openmetadata_ref.om_version || "1.5")})</span><span class="badge badge-info">${UI.esc(data.openmetadata_ref.status)}</span></div>
            ${data.deep_links && data.deep_links.ew_to_om ? `<div class="kv-row"><span>OM Table / Lineage</span><span class="mono xs">${UI.esc(data.deep_links.ew_to_om.table_url)}</span></div>` : ""}
          </section>
          <section class="card stack-sm">
            <h2 class="card-title">Ảnh hưởng Lineage &amp; Dashboard</h2>
            ${UI.renderLineageSvg(a.name, data.upstreams, data.downstreams)}
            <div class="xs muted">Dashboard bị ảnh hưởng: ${UI.esc((data.impacted_dashboards || []).join(", ") || "Không có")}</div>
          </section>
        </div>
        <section class="card">
          <div class="card-header"><h2 class="card-title">Lịch sử chất lượng tổng hợp (90 ngày gần nhất)</h2></div>
          ${UI.renderTimeSeriesSvg(data.history_90d.slice(-30))}
        </section>
        <section class="card">
          <div class="card-header"><h2 class="card-title">Sự cố liên quan (${(data.incidents || []).length})</h2></div>
          ${!(data.incidents || []).length ? UI.emptyState("Chưa có sự cố nào trên tài sản này", "") : `
          <div class="table-wrap"><table class="data-table">
            <thead><tr><th scope="col">Mã</th><th scope="col">Mức độ</th><th scope="col">Tiêu đề</th><th scope="col">Trạng thái</th><th scope="col">Mở</th></tr></thead>
            <tbody>${data.incidents.map(function (i) {
              return `<tr><td class="mono">${UI.esc(i.incident_id)}</td><td>${UI.priorityBadge(i.priority)}</td><td>${UI.esc(i.title)}</td><td>${UI.statusBadge(i.incident_status)}</td><td><button type="button" class="btn btn-sm" data-open-inc="${UI.esc(i.incident_id)}">Chi tiết</button></td></tr>`;
            }).join("")}</tbody>
          </table></div>`}
        </section>
      `;
      container.querySelector("[data-back-health]").addEventListener("click", function () { navigate("data_health"); });
      container.querySelector("[data-create-mon]").addEventListener("click", function () { navigate("monitor_config", { prefillAsset: a.fqn, openWizard: true }); });
      container.querySelectorAll("[data-open-inc]").forEach(function (btn) {
        btn.addEventListener("click", function () { navigate("incident_detail", { incidentId: btn.dataset.openInc }); });
      });
    } catch (err) {
      container.innerHTML = UI.errorState(err.message);
    }
  }

  global.DataHealthView = { render: renderDataHealth, renderAsset: renderAssetDetail };
})(window);
