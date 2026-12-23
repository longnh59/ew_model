/* SP-M05 (Agent 7): Cấu hình giám sát (Monitor Wizard 6 bước / 32 mẫu / 16 DQ) & Quản trị vận hành */
(function (global) {
  "use strict";

  const DQ_GOALS_VI = {
    "DQ-01": "Đúng hạn (Freshness)", "DQ-02": "Khối lượng (Volume)",
    "DQ-03": "Đầy đủ (Completeness)", "DQ-04": "Không trùng (Uniqueness)",
    "DQ-05": "Hợp lệ (Validity)", "DQ-06": "Nhất quán (Consistency)",
    "DQ-07": "Tham chiếu (Referential)", "DQ-08": "Phân phối (Drift)",
    "DQ-09": "Cấu trúc (Schema)", "DQ-10": "Pipeline Health",
    "DQ-11": "Đối soát (Reconciliation)", "DQ-12": "Ảnh hưởng Lineage",
    "DQ-13": "Timeliness", "DQ-14": "Độ phủ (Coverage)",
    "DQ-15": "Liên chỉ số (Cross-metric)", "DQ-16": "Data Contract",
  };

  async function renderMonitorConfig(container, state, navigate, opts) {
    container.innerHTML = UI.skeletonBlock(5);
    const subTab = (opts && opts.tab) || (opts && opts.openWizard ? "wizard" : (state.monitorTab || "list"));
    state.monitorTab = subTab;
    if (opts && opts.prefillAsset) state.wizard.asset_fqn = opts.prefillAsset;

    try {
      const data = await API.get("/api/v2/monitors");
      const mons = data.monitors || [];
      const tpls = data.templates || [];
      const assets = data.assets || [];
      const wiz = state.wizard;
      if (!wiz.asset_fqn && assets.length) wiz.asset_fqn = assets[0].fqn;

      const tabs = [
        ["list", "Danh sách Monitor (" + mons.length + ")"],
        ["wizard", "Trình hướng dẫn tạo Monitor (6 bước)"],
        ["catalog", "32 Mẫu cảnh báo & 16 Nhóm DQ"],
      ];

      let body = "";
      if (subTab === "list") {
        body = `
          <section class="card">
            <div class="table-toolbar">
              <div class="toolbar-group">
                <span class="small muted">Monitor ở chế độ <strong>SHADOW</strong> không phát sinh thông báo vận hành.</span>
              </div>
              ${data.can_configure ? `<button type="button" class="btn btn-sm btn-primary" data-mon-tab="wizard">+ Tạo Monitor qua Wizard</button>` : `<span class="badge badge-unknown">Chế độ chỉ đọc</span>`}
            </div>
            <div class="table-wrap"><table class="data-table">
              <thead><tr><th scope="col">Mã</th><th scope="col">Tên cảnh báo</th><th scope="col">Tài sản</th><th scope="col">Nhóm DQ</th><th scope="col">Chế độ</th><th scope="col">Phiên bản</th><th scope="col">Thao tác</th></tr></thead>
              <tbody>
                ${mons.map(function (m) {
                  return `<tr>
                    <td class="mono">${UI.esc(m.monitor_id)}</td>
                    <td><strong>${UI.esc(m.name_vi)}</strong><div class="xs muted">Mẫu: ${UI.esc(m.alert_code)} · Detector: ${UI.esc(m.detector)}</div></td>
                    <td class="mono xs">${UI.esc(m.asset_fqn)}</td>
                    <td>${UI.esc(m.dq_code)}</td>
                    <td>${UI.statusBadge(m.mode)}</td>
                    <td class="tabular">v${m.version} (${(m.history || []).length} bản cũ)</td>
                    <td class="row-wrap">
                      ${data.can_configure ? `
                        <button type="button" class="btn btn-sm btn-primary" data-mon-run="${UI.esc(m.monitor_id)}">Chạy ngay</button>
                        <button type="button" class="btn btn-sm" data-mon-act="clone" data-mon-id="${UI.esc(m.monitor_id)}">Sao chép</button>
                        <button type="button" class="btn btn-sm" data-mon-act="${m.mode === "PAUSED" || m.mode === "DISABLED" ? "resume" : "disable"}" data-mon-id="${UI.esc(m.monitor_id)}">${m.mode === "PAUSED" || m.mode === "DISABLED" ? "Bật Shadow" : "Tắt"}</button>
                        ${data.can_activate && m.mode !== "ACTIVE" ? `<button type="button" class="btn btn-sm" data-mon-act="activate" data-mon-id="${UI.esc(m.monitor_id)}">Bật ACTIVE</button>` : ""}
                        ${(m.history || []).length ? `<button type="button" class="btn btn-sm btn-danger" data-mon-act="rollback" data-mon-id="${UI.esc(m.monitor_id)}">Rollback</button>` : ""}
                      ` : "—"}
                    </td>
                  </tr>`;
                }).join("")}
              </tbody>
            </table></div>
          </section>`;
      } else if (subTab === "catalog") {
        body = `
          <section class="card">
            <div class="card-header"><h2 class="card-title">Danh mục chuẩn 32 Mẫu cảnh báo (16 Nhóm DQ · SP-M04)</h2></div>
            <div class="table-wrap"><table class="data-table">
              <thead><tr><th scope="col">Mã mẫu</th><th scope="col">Nhóm DQ</th><th scope="col">Tên tiếng Việt</th><th scope="col">Loại phát hiện</th><th scope="col">Metric bắt buộc</th><th scope="col">Áp dụng</th></tr></thead>
              <tbody>
                ${tpls.map(function (t) {
                  return `<tr>
                    <td class="mono">${UI.esc(t.alert_code)}</td>
                    <td><strong>${UI.esc(t.dq_dimension)}</strong></td>
                    <td><div><strong>${UI.esc(t.name_vi)}</strong></div><div class="xs muted">${UI.esc(t.description_vi)}</div></td>
                    <td><span class="badge badge-info">${UI.esc(t.detection_type)}</span></td>
                    <td class="mono xs">${UI.esc((t.required_metrics || []).join(", "))}</td>
                    <td>${data.can_configure ? `<button type="button" class="btn btn-sm btn-primary" data-pick-tpl="${UI.esc(t.alert_code)}" data-pick-dq="${UI.esc(t.dq_dimension)}">Dùng mẫu này</button>` : "Chỉ đọc"}</td>
                  </tr>`;
                }).join("")}
              </tbody>
            </table></div>
          </section>`;
      } else {
        // Monitor Wizard 6 bước
        const step = wiz.step || 1;
        const stepLabels = ["1. Chọn tài sản", "2. Mục tiêu DQ", "3. Mẫu cảnh báo", "4. Cấu hình", "5. Kiểm tra thử", "6. Xác nhận"];
        const selAsset = assets.find(function (a) { return a.fqn === wiz.asset_fqn; }) || assets[0];
        const matchingTpls = tpls.filter(function (t) { return t.dq_dimension === wiz.dq_code; });
        const selTpl = tpls.find(function (t) { return t.alert_code === wiz.alert_code; }) || matchingTpls[0] || tpls[0];
        if (selTpl && !wiz.alert_code) wiz.alert_code = selTpl.alert_code;

        let stepHtml = "";
        if (step === 1) {
          stepHtml = `
            <div class="form-group">
              <label for="wizAsset">Chọn tài sản dữ liệu (Domain / Bảng / Báo cáo từ OpenMetadata)</label>
              <select class="select" id="wizAsset">
                ${assets.map(function (a) { return `<option value="${UI.esc(a.fqn)}" ${a.fqn === wiz.asset_fqn ? "selected" : ""}>[${UI.esc(a.domain)}] ${UI.esc(a.fqn)} (Tier ${a.tier})</option>`; }).join("")}
              </select>
            </div>
            ${selAsset ? `<div class="kv-row"><span>Owner hiện có</span><strong>${UI.esc((selAsset.owners || []).join(", ") || "Thiếu owner")}</strong></div>
            <div class="kv-row"><span>Tier / Team</span><span>Tier ${selAsset.tier} · ${UI.esc(selAsset.team_id || "Chưa gán đội")}</span></div>` : ""}`;
        } else if (step === 2) {
          stepHtml = `
            <div class="grid-3">
              ${Object.keys(DQ_GOALS_VI).map(function (code) {
                return `<button type="button" class="btn ${wiz.dq_code === code ? "btn-primary" : ""}" data-wiz-dq="${code}">${code} · ${UI.esc(DQ_GOALS_VI[code])}</button>`;
              }).join("")}
            </div>`;
        } else if (step === 3) {
          stepHtml = `
            <div class="stack-sm">
              ${matchingTpls.map(function (t) {
                const active = wiz.alert_code === t.alert_code;
                return `<article class="card stack-sm">
                  <div class="card-header"><strong>${UI.esc(t.alert_code)} · ${UI.esc(t.name_vi)}</strong><span class="badge badge-info">${UI.esc(t.detection_type)}</span></div>
                  <p class="small">${UI.esc(t.description_vi)}</p>
                  <div class="xs muted">Metric bắt buộc: <span class="mono">${UI.esc(t.required_metrics.join(", "))}</span> · Phương pháp: ${UI.esc(t.detector)}</div>
                  <div><button type="button" class="btn btn-sm ${active ? "btn-primary" : ""}" data-wiz-tpl="${UI.esc(t.alert_code)}">${active ? "Đang chọn" : "Chọn mẫu này"}</button></div>
                </article>`;
              }).join("")}
            </div>`;
        } else if (step === 4) {
          stepHtml = `
            <div class="grid-2">
              <div class="form-group">
                <label for="wizName">Tên hiển thị tiếng Việt</label>
                <input class="input" id="wizName" value="${UI.esc(wiz.name_vi || selTpl.name_vi)}">
              </div>
              <div class="form-group">
                <label for="wizCol">Cột áp dụng (nếu cần)</label>
                <input class="input" id="wizCol" value="${UI.esc(wiz.column_name || "")}" placeholder="Ví dụ: so_dinh_danh">
              </div>
              <div class="form-group">
                <label for="wizThreshold">Ngưỡng / Nguồn ngưỡng</label>
                <input class="input" id="wizThreshold" value="${UI.esc(wiz.threshold || selTpl.threshold_source)}">
              </div>
              <div class="form-group">
                <label for="wizConsec">Số lần bất thường liên tiếp</label>
                <input class="input" type="number" min="1" max="10" id="wizConsec" value="${UI.esc(wiz.consecutive_n || 1)}">
              </div>
            </div>
            <div class="form-group">
              <label for="wizMetrics">Metric sẵn có trên nguồn (phân tách bằng dấu phẩy — xóa bớt để thử báo lỗi thiếu metric ở Bước 5)</label>
              <input class="input mono" id="wizMetrics" value="${UI.esc(wiz.metrics_csv != null ? wiz.metrics_csv : selTpl.required_metrics.join(", "))}">
              <span class="form-help">Yêu cầu bắt buộc của mẫu ${UI.esc(selTpl.alert_code)}: ${UI.esc(selTpl.required_metrics.join(", "))}</span>
            </div>`;
        } else if (step === 5) {
          const pv = wiz.preview;
          stepHtml = `
            <div class="stack-md">
              <div class="row-wrap"><button type="button" class="btn btn-primary" id="btnRunDryPreview">Chạy kiểm tra thử (Dry-Run)</button></div>
              ${pv ? `
                <div class="card stack-sm">
                  <div class="row-wrap"><strong>Kết quả kiểm tra đầu vào</strong> ${UI.statusBadge(pv.valid ? "PASS" : "FAIL", pv.valid ? "Đủ metric bắt buộc" : "Thiếu metric bắt buộc")}</div>
                  ${!pv.valid ? `<div class="inline-error">Thiếu metric bắt buộc: ${UI.esc(pv.missing_metrics.join(", "))} — không thể kích hoạt ACTIVE khi thiếu dữ liệu đầu vào!</div>` : ""}
                  <div class="kv-row"><span>Người / Đội nhận dự kiến</span><strong>${UI.esc((pv.expected_recipients || []).join(", "))}</strong></div>
                  <div class="kv-row"><span>Backtest 30 ngày thực tế (F-73)</span><strong class="tabular">${UI.esc(pv.dry_run_preview.estimated_alerts_30d)} sự kiện · Độ phủ ${UI.esc(pv.dry_run_preview.days_with_data)}/${UI.esc(pv.dry_run_preview.backtest_days)} ngày (${UI.esc(pv.dry_run_preview.coverage_pct)}%)</strong></div>
                  <div class="kv-row"><span>Nguồn lịch sử &amp; Detector</span><span class="mono xs">${UI.esc(pv.dry_run_preview.data_source || "—")} · ${UI.esc(pv.dry_run_preview.detector_version || "—")}</span></div>
                  <div class="kv-row"><span>Xử lý khi thiếu dữ liệu</span><span>${UI.esc(pv.dry_run_preview.status_if_missing_data)}</span></div>
                  ${(pv.warnings || []).map(function (w) { return `<div class="badge badge-warn">${UI.esc(w)}</div>`; }).join("")}
                </div>` : '<p class="small muted">Bấm "Chạy kiểm tra thử" để xác minh metric đầu vào và đối tượng nhận thông báo.</p>'}
            </div>`;
        } else {
          stepHtml = `
            <div class="stack-md">
              <div class="kv-row"><span>Tài sản</span><strong class="mono">${UI.esc(wiz.asset_fqn)}</strong></div>
              <div class="kv-row"><span>Mẫu cảnh báo</span><strong>${UI.esc(selTpl.alert_code)} · ${UI.esc(wiz.name_vi || selTpl.name_vi)}</strong></div>
              <div class="form-group">
                <label for="wizMode">Trạng thái lưu (Mặc định SHADOW an toàn, không tự kích hoạt Production)</label>
                <select class="select" id="wizMode">
                  <option value="SHADOW" selected>Lưu chạy thử (SHADOW — Khuyến nghị)</option>
                  <option value="DRAFT">Lưu nháp (DRAFT)</option>
                  <option value="PENDING_APPROVAL">Gửi yêu cầu phê duyệt (PENDING_APPROVAL)</option>
                  ${data.can_activate ? '<option value="ACTIVE">Kích hoạt ngay (ACTIVE — Chỉ Admin)</option>' : ""}
                </select>
              </div>
              <button type="button" class="btn btn-primary" id="btnFinishWizard">Lưu cấu hình Monitor</button>
            </div>`;
        }

        body = `
          <section class="card">
            <div class="stepper" role="list">
              ${stepLabels.map(function (lbl, idx) {
                const n = idx + 1;
                const cls = n === step ? "active" : (n < step ? "done" : "");
                return `<div class="step-item ${cls}" role="listitem">${UI.esc(lbl)}</div>`;
              }).join("")}
            </div>
            ${stepHtml}
            <div class="table-toolbar">
              <button type="button" class="btn" id="wizPrev" ${step <= 1 ? "disabled" : ""}>&larr; Bước trước</button>
              <button type="button" class="btn btn-primary" id="wizNext" ${step >= 6 ? "disabled" : ""}>Bước tiếp theo &rarr;</button>
            </div>
          </section>`;
      }

      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>Cấu hình giám sát chất lượng dữ liệu</h1>
            <p class="page-subtitle">Tạo monitor qua Wizard 6 bước từ 32 mẫu cảnh báo chuẩn (16 nhóm DQ) không cần viết mã Python/JSON.</p>
          </div>
        </div>
        <div class="tabs" role="tablist">
          ${tabs.map(function (t) { return `<button type="button" role="tab" class="tab-btn ${subTab === t[0] ? "active" : ""}" data-mon-tab="${t[0]}">${UI.esc(t[1])}</button>`; }).join("")}
        </div>
        ${body}
      `;

      container.querySelectorAll("[data-mon-tab]").forEach(function (b) {
        b.addEventListener("click", function () { renderMonitorConfig(container, state, navigate, { tab: b.dataset.monTab }); });
      });
      container.querySelectorAll("[data-pick-tpl]").forEach(function (b) {
        b.addEventListener("click", function () {
          wiz.dq_code = b.dataset.pickDq;
          wiz.alert_code = b.dataset.pickTpl;
          wiz.step = 4;
          renderMonitorConfig(container, state, navigate, { tab: "wizard" });
        });
      });
      container.querySelectorAll("[data-mon-run]").forEach(function (b) {
        b.addEventListener("click", async function () {
          try {
            const r = await API.post(`/api/v2/monitors/${encodeURIComponent(b.dataset.monRun)}/run`, { force_rerun: true });
            UI.showToast(`Monitor ${b.dataset.monRun}: ${r.status}${r.incident_id ? " (" + r.incident_id + ")" : ""}`, "info");
          } catch (err) { UI.showToast(err.message, "error"); }
        });
      });
      container.querySelectorAll("[data-mon-act]").forEach(function (b) {
        b.addEventListener("click", function () {
          const runAct = async function () {
            try {
              await API.post(`/api/v2/monitors/${b.dataset.monId}/action`, { action: b.dataset.monAct });
              UI.showToast(`Đã thực hiện '${b.dataset.monAct}' trên ${b.dataset.monId}`, "success");
              renderMonitorConfig(container, state, navigate, { tab: "list" });
            } catch (err) { UI.showToast(err.message, "error"); }
          };
          if (b.dataset.monAct === "rollback" || b.dataset.monAct === "activate") UI.confirmDialog("Xác nhận thay đổi Monitor", `Thực hiện '${b.dataset.monAct}' trên ${b.dataset.monId}?`, runAct, "Xác nhận");
          else runAct();
        });
      });

      // Wizard bindings
      const captureStepInputs = function () {
        const aSel = container.querySelector("#wizAsset");
        if (aSel) wiz.asset_fqn = aSel.value;
        const nInp = container.querySelector("#wizName");
        if (nInp) wiz.name_vi = nInp.value;
        const cInp = container.querySelector("#wizCol");
        if (cInp) wiz.column_name = cInp.value;
        const tInp = container.querySelector("#wizThreshold");
        if (tInp) wiz.threshold = tInp.value;
        const kInp = container.querySelector("#wizConsec");
        if (kInp) wiz.consecutive_n = Number(kInp.value || 1);
        const mInp = container.querySelector("#wizMetrics");
        if (mInp) wiz.metrics_csv = mInp.value;
      };
      container.querySelectorAll("[data-wiz-dq]").forEach(function (b) {
        b.addEventListener("click", function () { wiz.dq_code = b.dataset.wizDq; wiz.alert_code = ""; wiz.metrics_csv = null; wiz.preview = null; renderMonitorConfig(container, state, navigate, { tab: "wizard" }); });
      });
      container.querySelectorAll("[data-wiz-tpl]").forEach(function (b) {
        b.addEventListener("click", function () { wiz.alert_code = b.dataset.wizTpl; wiz.metrics_csv = null; wiz.preview = null; renderMonitorConfig(container, state, navigate, { tab: "wizard" }); });
      });
      const prevBtn = container.querySelector("#wizPrev");
      if (prevBtn) prevBtn.addEventListener("click", function () { captureStepInputs(); wiz.step = Math.max(1, wiz.step - 1); renderMonitorConfig(container, state, navigate, { tab: "wizard" }); });
      const nextBtn = container.querySelector("#wizNext");
      if (nextBtn) nextBtn.addEventListener("click", async function () {
        captureStepInputs();
        wiz.step = Math.min(6, wiz.step + 1);
        if (wiz.step === 5) {
          const av = (wiz.metrics_csv || "").split(",").map(function (x) { return x.trim(); }).filter(Boolean);
          try {
            wiz.preview = await API.post("/api/v2/monitors/preview", {
              asset_fqn: wiz.asset_fqn, alert_code: wiz.alert_code, available_metrics: av,
            });
          } catch (err) { UI.showToast(err.message, "error"); }
        }
        renderMonitorConfig(container, state, navigate, { tab: "wizard" });
      });
      const dryBtn = container.querySelector("#btnRunDryPreview");
      if (dryBtn) dryBtn.addEventListener("click", async function () {
        const av = (wiz.metrics_csv || "").split(",").map(function (x) { return x.trim(); }).filter(Boolean);
        try {
          wiz.preview = await API.post("/api/v2/monitors/preview", {
            asset_fqn: wiz.asset_fqn, alert_code: wiz.alert_code, available_metrics: av,
          });
          renderMonitorConfig(container, state, navigate, { tab: "wizard" });
        } catch (err) { UI.showToast(err.message, "error"); }
      });
      const finBtn = container.querySelector("#btnFinishWizard");
      if (finBtn) finBtn.addEventListener("click", async function () {
        const av = (wiz.metrics_csv || "").split(",").map(function (x) { return x.trim(); }).filter(Boolean);
        const modeVal = container.querySelector("#wizMode").value;
        try {
          const r = await API.post("/api/v2/monitors", {
            asset_fqn: wiz.asset_fqn, alert_code: wiz.alert_code, name_vi: wiz.name_vi,
            column_name: wiz.column_name, threshold: wiz.threshold, consecutive_n: wiz.consecutive_n,
            available_metrics: av, mode: modeVal,
          });
          UI.showToast(`Đã lưu monitor ${r.monitor_id} ở chế độ ${r.mode}`, "success");
          wiz.step = 1; wiz.preview = null;
          renderMonitorConfig(container, state, navigate, { tab: "list" });
        } catch (err) { UI.showToast(err.message, "error"); }
      });
    } catch (err) { container.innerHTML = UI.errorState(err.message); }
  }

  async function renderGovernance(container, state, navigate, opts) {
    container.innerHTML = UI.skeletonBlock(5);
    const subTab = (opts && opts.tab) || state.govTab || "iam";
    state.govTab = subTab;
    try {
      const data = await API.get("/api/v2/governance");
      const tabs = [
        ["iam", "User, Team & Ownership (OpenMetadata)"],
        ["policy", "Chính sách, Bảo trì & Quyết định chờ Q"],
        ["sync", "Đồng bộ & Outbox / DLQ"],
        ["audit", "Nhật ký kiểm toán (" + (data.audit_log || []).length + ")"],
      ];

      let body = "";
      if (subTab === "iam") {
        body = `
          <div class="stack-md">
            <section class="card">
              <div class="card-header"><h2 class="card-title">Danh sách 12 User &amp; 6 Vai trò (Nguồn: OpenMetadata mô phỏng — Chỉ đọc)</h2></div>
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">User ID</th><th scope="col">Tên hiển thị</th><th scope="col">Vai trò</th><th scope="col">Teams</th><th scope="col">Phạm vi Domain</th><th scope="col">Trạng thái</th></tr></thead>
                <tbody>${(data.users || []).map(function (u) {
                  return `<tr><td class="mono">${UI.esc(u.user_id)}</td><td>${UI.esc(u.display_name)}</td><td><strong>${UI.esc(u.role)}</strong></td><td class="mono xs">${UI.esc((u.teams || []).join(", ") || "—")}</td><td class="mono xs">${UI.esc((u.domains || []).join(", ") || "—")}</td><td>${UI.statusBadge(u.active ? "PASS" : "FAIL", u.active ? "Hoạt động" : "Ngừng hoạt động")}</td></tr>`;
                }).join("")}</tbody>
              </table></div>
            </section>
            <div class="grid-2">
              <section class="card">
                <h2 class="card-title">Đội vận hành (Teams · Trạng thái trực)</h2>
                <div class="table-wrap"><table class="data-table">
                  <thead><tr><th scope="col">Team</th><th scope="col">Domain</th><th scope="col">Lịch trực</th></tr></thead>
                  <tbody>${(data.teams || []).map(function (t) {
                    return `<tr><td><strong>${UI.esc(t.name)}</strong><div class="mono xs muted">${UI.esc(t.team_id)}</div></td><td>${UI.esc(t.domain)}</td><td>${UI.statusBadge(t.oncall_assigned ? "PASS" : "WARN", t.oncall_assigned ? "Có người trực" : "Chưa có người trực")}</td></tr>`;
                  }).join("")}</tbody>
                </table></div>
              </section>
              <section class="card stack-sm">
                <h2 class="card-title">Tài sản thiếu Owner / Owner ngừng hoạt động</h2>
                ${(data.ownerless_assets || []).map(function (a) {
                  return `<div class="kv-row"><span class="mono">${UI.esc(a.fqn)}</span>${UI.statusBadge("FAIL", "Thiếu owner")}</div>`;
                }).join("")}
                ${(data.inactive_owner_assets || []).map(function (a) {
                  return `<div class="kv-row"><span class="mono">${UI.esc(a.fqn)}</span>${UI.statusBadge("WARN", "Owner ngừng hoạt động")}</div>`;
                }).join("")}
              </section>
            </div>
          </div>`;
      } else if (subTab === "policy") {
        body = `
          <section class="card">
            <div class="card-header"><h2 class="card-title">Lịch bảo trì, Ngoại lệ đã duyệt &amp; Quyết định Q đang chờ phê duyệt</h2></div>
            <div class="table-wrap"><table class="data-table">
              <thead><tr><th scope="col">Mã</th><th scope="col">Loại</th><th scope="col">Nội dung</th><th scope="col">Nguồn quản lý</th><th scope="col">Trạng thái</th></tr></thead>
              <tbody>${(data.governance_items || []).map(function (g) {
                return `<tr><td class="mono">${UI.esc(g.item_id)}</td><td>${UI.esc(g.kind)}</td><td>${UI.esc(g.title)}</td><td><span class="badge badge-info">${UI.esc(g.owner_source)}</span></td><td>${UI.statusBadge(g.status)}</td></tr>`;
              }).join("")}</tbody>
            </table></div>
          </section>`;
      } else if (subTab === "sync") {
        const s = data.sync_status || {};
        const prov = data.provenance_summary || { breakdown: [], total: 0 };
        body = `
          <div class="stack-md">
            <section class="card stack-sm">
              <h2 class="card-title">Tình trạng đồng bộ, Nguồn sự cố (F-74) &amp; Hàng đợi gửi thông báo (Outbox F-56)</h2>
              <p class="small muted">${UI.esc(s.source_of_truth_note)}</p>
              <div class="row-wrap">
                <span class="badge badge-info">Chế độ: ${UI.esc(s.mode)}</span>
                <span class="badge badge-pass">Đã xác nhận gửi: ${s.delivered}</span>
                <span class="badge badge-fail">Hàng đợi lỗi (DLQ): ${s.dead_letter}</span>
              </div>
              ${prov.breakdown && prov.breakdown.length ? `
              <div class="row-wrap">
                <span class="xs muted">Thống kê nguồn sự cố từ DB (${UI.esc(prov.total)}):</span>
                ${prov.breakdown.map(function (b) {
                  return `<span class="badge badge-info">${UI.esc(b.provenance)}: ${UI.esc(b.total)}</span>`;
                }).join("")}
              </div>` : ""}
            </section>
            <section class="card">
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Delivery ID</th><th scope="col">Sự cố</th><th scope="col">Kênh</th><th scope="col">Số lần thử</th><th scope="col">Trạng thái thực tế</th><th scope="col">Lỗi gần nhất</th><th scope="col">Thao tác</th></tr></thead>
                <tbody>${(data.outbox_deliveries || []).map(function (o) {
                  const canReplay = (o.state === "DEAD_LETTER" || o.state === "FAILED");
                  return `<tr><td class="mono">${UI.esc(o.delivery_id)}</td><td class="mono">${UI.esc(o.incident_id)}</td><td>${UI.esc(o.active_channel)}</td><td class="tabular">${o.attempt_count}/${o.max_attempts}</td><td>${UI.statusBadge(o.state)}</td><td class="xs muted">${UI.esc(o.last_error || "—")}</td><td>${canReplay ? `<button type="button" class="btn btn-sm" data-replay-dlq="${UI.esc(o.delivery_id)}">Gửi lại DLQ</button>` : "—"}</td></tr>`;
                }).join("")}</tbody>
              </table></div>
            </section>
          </div>`;
      } else {
        body = `
          <section class="card">
            <div class="card-header"><h2 class="card-title">Nhật ký kiểm toán (Audit Log — lọc theo phạm vi quyền)</h2></div>
            <div class="table-wrap"><table class="data-table">
              <thead><tr><th scope="col">Thời điểm</th><th scope="col">Người thực hiện</th><th scope="col">Hành động</th><th scope="col">Đối tượng</th><th scope="col">Trước &rarr; Sau</th><th scope="col">Chi tiết</th></tr></thead>
              <tbody>${(data.audit_log || []).map(function (a) {
                return `<tr><td class="xs muted">${UI.esc(a.recorded_at)}</td><td>${UI.esc(a.actor_id)}<div class="xs muted">${UI.esc(a.actor_role)}</div></td><td class="mono xs">${UI.esc(a.action)}</td><td class="mono xs">${UI.esc(a.target_id)}</td><td class="xs">${UI.esc(a.before_state || "—")} &rarr; ${UI.esc(a.after_state || "—")}</td><td class="small">${UI.esc(a.detail)}</td></tr>`;
              }).join("")}</tbody>
            </table></div>
          </section>`;
      }

      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>Quản trị vận hành &amp; OpenMetadata</h1>
            <p class="page-subtitle">Phân biệt rõ trường do OpenMetadata quản lý (User, Team, Ownership) và chính sách do EW Engine quản trị.</p>
          </div>
          ${data.can_reset_demo ? `<button type="button" class="btn btn-danger" id="btnResetDemo">Đặt lại dữ liệu Demo</button>` : ""}
        </div>
        <div class="tabs" role="tablist">
          ${tabs.map(function (t) { return `<button type="button" role="tab" class="tab-btn ${subTab === t[0] ? "active" : ""}" data-gov-tab="${t[0]}">${UI.esc(t[1])}</button>`; }).join("")}
        </div>
        ${body}
      `;

      container.querySelectorAll("[data-gov-tab]").forEach(function (b) {
        b.addEventListener("click", function () { renderGovernance(container, state, navigate, { tab: b.dataset.govTab }); });
      });
      container.querySelectorAll("[data-replay-dlq]").forEach(function (b) {
        b.addEventListener("click", function () {
          const did = b.dataset.replayDlq;
          UI.confirmDialog("Xác nhận gửi lại bản ghi DLQ", `Đưa bản ghi ${did} từ hàng đợi lỗi quay lại QUEUED để thử gửi lại?`, async function () {
            try {
              await API.post(`/api/v2/outbox/${encodeURIComponent(did)}/replay`, { extra_attempts: 2 });
              UI.showToast(`Đã đưa ${did} trở lại hàng đợi QUEUED`, "success");
              renderGovernance(container, state, navigate, { tab: "sync" });
            } catch (err) { UI.showToast(err.message, "error"); }
          }, "Gửi lại");
        });
      });
      const resetBtn = container.querySelector("#btnResetDemo");
      if (resetBtn) resetBtn.addEventListener("click", function () {
        UI.confirmDialog("Xác nhận đặt lại dữ liệu Demo", "Toàn bộ sự cố, kế hoạch, monitor tùy chỉnh và audit trong DB demo sẽ được khôi phục về trạng thái ban đầu.", async function () {
          try {
            await API.post("/api/v2/demo/reset", { confirmed: true });
            UI.showToast("Đã đặt lại dữ liệu demo thành công", "success");
            renderGovernance(container, state, navigate, { tab: subTab });
          } catch (err) { UI.showToast(err.message, "error"); }
        }, "Đặt lại ngay");
      });
    } catch (err) { container.innerHTML = UI.errorState(err.message); }
  }

  global.MonitorGovView = { renderMonitors: renderMonitorConfig, renderGovernance };
})(window);
