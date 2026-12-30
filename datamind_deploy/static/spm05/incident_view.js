/* SP-M05 (Agent 5): Trung tâm sự cố & Hồ sơ chi tiết sự cố (5 Tab + 6 trạng thái tách bạch + Recovery) */
(function (global) {
  "use strict";

  const PAGE = 30;
  async function renderIncidentCenter(container, state, navigate, shown = PAGE) {
    if (shown === PAGE) container.innerHTML = UI.skeletonBlock(5);
    const f = state.incidentFilters;
    const qs = new URLSearchParams({ bucket: f.bucket, search: f.search, priority: f.priority });
    try {
      const data = await API.get("/api/v2/incidents?" + qs.toString());
      const items = data.incidents || [];
      const buckets = [
        ["all", "Tất cả"],
        ["overdue", "Quá hạn"],
        ["pending_recovery", "Chờ xác minh phục hồi"],
        ["root", "Sự cố gốc"],
        ["impacted", "Bị ảnh hưởng theo"],
        ["closed", "Đã đóng"],
      ];
      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>Sự cố</h1>
            <p class="page-subtitle">Mọi sự cố ở các bảng bạn được xem.</p>
          </div>
        </div>
        <div class="tabs" role="tablist">
          ${buckets.map(function (b) {
            return `<button type="button" role="tab" class="tab-btn ${f.bucket === b[0] ? "active" : ""}" data-inc-bucket="${b[0]}">${UI.esc(b[1])}</button>`;
          }).join("")}
        </div>
        <section class="card">
          <div class="table-toolbar">
            <div class="toolbar-group">
              <input type="search" class="input" id="incSearch" placeholder="Tìm theo tên, bảng hoặc mã sự cố" value="${UI.esc(f.search)}" aria-label="Tìm sự cố">
              <select class="select" id="incPri" aria-label="Lọc ưu tiên">
                <option value="">Mọi mức ưu tiên</option>
                <option value="P1" ${f.priority === "P1" ? "selected" : ""}>P1</option>
                <option value="P2" ${f.priority === "P2" ? "selected" : ""}>P2</option>
                <option value="P3" ${f.priority === "P3" ? "selected" : ""}>P3</option>
              </select>
            </div>
            <span class="small muted">Tổng: <strong class="tabular">${items.length}</strong> sự cố</span>
          </div>
          ${!items.length ? UI.emptyState("Không có sự cố nào trong nhóm này", "Hãy thử đổi bộ lọc trạng thái hoặc từ khóa tìm kiếm.") : `
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th scope="col">Ưu tiên</th>
                  <th scope="col">Sự cố</th>
                  <th scope="col">Hạn xử lý</th>
                  <th scope="col">Trạng thái</th>
                  <th scope="col">Phục hồi</th>
                  <th scope="col">Phụ trách</th>
                </tr>
              </thead>
              <tbody>
                ${items.slice(0, shown).map(function (i) {
                  const escHist = i.escalation_history || [];
                  const lastEsc = escHist.length ? escHist[escHist.length - 1] : null;
                  const origPeriod = (i.original_evidence && (i.original_evidence.observed_for || i.original_evidence.period)) || "—";
                  const [slaCls, slaText] = slaOf(i);
                  const recVer = i.remeasure_evidence && i.remeasure_evidence.recovery_verification;
                  return `<tr>
                    <td><div class="stack-sm">${UI.priorityBadge(i.priority)}${lastEsc ? `<span class="xs muted">Tăng từ ${UI.esc(lastEsc.from_priority)}</span>` : ""}</div></td>
                    <td>
                      <button type="button" class="link-btn" data-open-inc="${UI.esc(i.incident_id)}">${UI.esc(i.title)}</button>
                      <div class="xs muted">${UI.esc(i.asset_name)} · Kỳ ${UI.esc(origPeriod)} · ${UI.esc(UI.unitVi(i.domain))} · ${UI.esc(i.incident_id)}${i.is_root ? "" : " · Có thể do bảng upstream"}</div>
                    </td>
                    <td><span class="badge ${slaCls}">${UI.esc(slaText)}</span></td>
                    <td>${UI.statusBadge(i.incident_status)}</td>
                    <td>${UI.statusBadge(recVer ? recVer.recovery_state : i.recovery_status)}</td>
                    <td class="small">${UI.esc(i.assignee_name || UI.teamVi(i.assignee_id) || "Chưa giao")}</td>
                  </tr>`;
                }).join("")}
              </tbody>
            </table>
          </div>
          ${items.length > shown ? `<div class="row-wrap"><button type="button" class="btn" id="btnMoreInc">Xem thêm ${Math.min(PAGE, items.length - shown)} sự cố</button><span class="small muted">Đang hiện ${shown} trên ${items.length}</span></div>` : ""}`}
        </section>
      `;
      container.querySelector("#btnMoreInc")?.addEventListener("click", () => renderIncidentCenter(container, state, navigate, shown + PAGE));
      container.querySelectorAll("[data-inc-bucket]").forEach(function (b) {
        b.addEventListener("click", function () { f.bucket = b.dataset.incBucket; renderIncidentCenter(container, state, navigate); });
      });
      container.querySelector("#incSearch").addEventListener("change", function (ev) { f.search = ev.target.value; renderIncidentCenter(container, state, navigate); });
      container.querySelector("#incPri").addEventListener("change", function (ev) { f.priority = ev.target.value; renderIncidentCenter(container, state, navigate); });
      container.querySelectorAll("[data-open-inc]").forEach(function (b) {
        b.addEventListener("click", function () { navigate("incident_detail", { incidentId: b.dataset.openInc, tab: "overview" }); });
      });
    } catch (err) {
      container.innerHTML = UI.errorState(err.message);
    }
  }

  const slaOf = UI.slaOf;
  const NOTIFY_VI = { FAILED: "Gửi không thành công", PENDING: "Chờ gửi", NONE: "Không gửi" };

  // Việc kế tiếp theo trạng thái: một nút chính, các thao tác khác nằm trong menu.
  // Người không có quyền làm bước đó thì được cho biết đang chờ ai, thay vì một việc họ không làm được.
  function nextStep(inc, act, data, user, hasAi) {
    const plans = data.plans || [], runs = data.repair_runs || [];
    const has = st => plans.some(p => st.includes(p.state));
    const rec = ((inc.remeasure_evidence || {}).recovery_verification || {});
    const measuredAt = (inc.remeasure_evidence || {}).measured_at || "";
    const fixed = runs.find(x => x.state === "DONE");
    if (inc.incident_status === "RESOLVED") return { text: "Sự cố đã đóng." };
    if (!isClaimed(inc) && inc.recovery_status !== "REMEASURED_PASS") {
      const who = ((data.assignable_users || []).find(u => u.user_id === inc.assignee_id) || {}).display_name;
      if (!act.claim) return { text: `Đang chờ ${who || "đội phụ trách"} tiếp nhận.` };
      return { text: inc.assignee_id === user.user_id ? "Sự cố được giao cho bạn. Tiếp nhận để mọi người biết bạn đang xử lý." : who ? `Đang giao cho ${who} nhưng chưa ai nhận. Bạn có thể tiếp nhận.` : "Tiếp nhận sự cố để bắt đầu xử lý.", btn: "claim" };
    }
    if (runs.some(x => x.state === "UNKNOWN")) return { text: "Chưa biết chắc lần sửa vừa rồi đã xong chưa. Mở phương án và bấm Đối soát, hoặc bấm Kiểm tra lại ở bảng bên dưới.", btn: "plans" };
    if (runs.some(x => x.state === "UNDO_UNKNOWN")) return { text: "Chưa biết chắc dữ liệu đã trả lại xong chưa. Bấm Hoàn tác lần nữa ở bảng bên dưới để kiểm tra và làm tiếp." };
    if (inc.recovery_status === "REMEASURED_PASS") return act.close ? { text: "Đo lại đã đạt. Kiểm tra các bảng downstream rồi đóng sự cố.", btn: "close" } : { text: "Đo lại đã đạt. Đang chờ người có quyền đóng sự cố." };
    if (fixed && Date.parse(fixed.finished_at) > (Date.parse(measuredAt) || 0)) return act.remeasure ? { text: "Dữ liệu đã được sửa. Đo lại để xác nhận.", btn: "remeasure" } : { text: "Dữ liệu đã được sửa. Đang chờ đo lại." };
    const pending = plans.find(p => p.state === "PENDING_APPROVAL");
    if (!pending && !rec.reason_code && (runs[0] || {}).state === "ROLLED_BACK") return { text: "Dữ liệu đã trả về như trước khi sửa nên lỗi vẫn còn. Chạy lại phương án cũ hoặc lập phương án khác.", btn: "plans" };
    if (pending) return act.approve_plan && pending.proposer_id !== user.user_id ? { text: "Có phương án đang chờ bạn duyệt.", btn: "plans", label: "Xem và duyệt" } : { text: "Phương án đang chờ một người khác duyệt.", btn: "plans" };
    if (has(["APPROVED", "SIMULATED"]) && !plans.some(p => p.last_run && p.last_run.mode !== "DRY_RUN")) return act.execute_plan ? { text: "Phương án đã được duyệt và sẵn sàng chạy.", btn: "plans", label: "Xem và chạy" } : { text: "Phương án đã được duyệt. Đang chờ đội vận hành nền tảng chạy.", btn: "plans" };
    // Phương án đã duyệt, chỉ là dữ liệu chưa được sửa xong: việc tiếp theo là sửa rồi đo lại, không phải lập phương án khác
    if (rec.reason_code === "STALE_WATERMARK_NOT_NEWER" && act.remeasure && has(["APPROVED", "SIMULATED", "VERIFIED"])) return { text: UI.reasonVi(rec.reason_code), btn: "remeasure" };
    if (rec.reason_code) return { text: UI.reasonVi(rec.reason_code), btn: act.propose_plan ? "propose" : "plans" };
    if (has(["VERIFIED", "APPROVED", "SIMULATED"])) return act.remeasure ? { text: "Đo lại để biết dữ liệu đã phục hồi chưa.", btn: "remeasure" } : { text: "Đang chờ đo lại." };
    if (has(["DRAFT", "REJECTED"])) return { text: has(["DRAFT"]) ? "Có bản nháp phương án chưa gửi duyệt." : "Phương án bị từ chối. Sửa theo lý do rồi gửi lại.", btn: "plans" };
    if (act.propose_plan) return hasAi && state0.aiReady ? { text: "Nhờ AI đọc số liệu và đề xuất cách sửa, hoặc tự lập phương án.", btn: "askAi" } : { text: "Xem số liệu rồi lập phương án xử lý.", btn: "propose" };
    return { text: "Đang chờ người phụ trách lập phương án." };
  }
  const state0 = { aiReady: false }; // tài khoản đã kết nối mô hình AI chưa

  function repairRunsHtml(data, act) {
    const runs = data.repair_runs || [];
    if (!runs.length) return "";
    return `<section class="card stack-sm" id="repairRuns"><h2 class="card-title">Dữ liệu đã được sửa (${runs.length} lần)</h2>
      <div class="table-wrap"><table class="data-table"><thead><tr><th scope="col">Lúc</th><th scope="col">Trước và sau</th><th scope="col">Kết quả</th></tr></thead>
      <tbody>${runs.map(r => `<tr data-repair-run="${UI.esc(r.repair_id)}"><td>${UI.esc(UI.time(r.finished_at || r.started_at))}</td>
        <td class="tabular">${r.rows_before == null ? "—" : `${UI.metricVi("DQ-02", r.rows_before)} &rarr; ${UI.metricVi("DQ-02", r.rows_after)}`}</td>
        <td>${UI.statusBadge(r.state)}<div class="small">${UI.esc(r.detail)}</div>
          ${act.rollback_repair && ["DONE", "UNDO_UNKNOWN"].includes(r.state) ? `<button type="button" class="btn btn-sm" data-repair-undo="${UI.esc(r.repair_id)}">Hoàn tác</button>` : act.rollback_repair && r.state === "UNKNOWN" ? `<button type="button" class="btn btn-sm" data-repair-check="${UI.esc(r.repair_id)}">Kiểm tra lại</button>` : ""}</td></tr>`).join("")}</tbody></table></div></section>`;
  }

  // Mới mở hoặc mới giao cho cả đội thì chưa ai thật sự nhận việc
  const isClaimed = inc => inc.incident_status !== "NEW" && !["UNASSIGNED", "OWNERLESS_QUEUE", "TEAM_QUEUE"].includes(inc.assignment_status) && inc.assignee_type !== "team";

  function progressHtml(inc, plans) {
    const done = [true, isClaimed(inc), plans.some(p => ["APPROVED", "SIMULATED", "VERIFIED"].includes(p.state)),
      ["REMEASURED_PASS", "VERIFIED"].includes(inc.recovery_status), inc.incident_status === "RESOLVED"];
    const now = done[3] && !done[4] ? 4 : done.indexOf(false);  // đã đo lại đạt thì không cần phương án sửa nữa
    return `<ol class="inc-progress" aria-label="Tiến độ xử lý">${["Phát hiện", "Tiếp nhận", "Duyệt cách sửa", "Đo lại đạt", "Đóng"].map((t, i) =>
      `<li class="${done[i] ? "done" : i === now ? "now" : ""}" ${i === now ? 'aria-current="step"' : ""}><span aria-hidden="true">${done[i] ? "✓" : i + 1}</span>${t}<span class="sr-only">${done[i] ? " (xong)" : i === now ? " (đang làm)" : " (chưa làm)"}</span></li>`).join("")}</ol>`;
  }

  async function renderIncidentDetail(container, state, navigate, incidentId, activeTab) {
    container.innerHTML = UI.skeletonBlock(6);
    const requested = activeTab || state.incidentTab || "overview";
    const hasAi = state.user.permissions.includes("use_ai_advisor");
    const tab = requested === "ai" && !hasAi ? "overview" : requested;
    state.incidentTab = tab;

    try {
      const data = await API.get("/api/v2/incidents/" + encodeURIComponent(incidentId));
      const inc = data.incident;
      const act = data.allowed_actions || {};
      const plans = data.plans || [];
      const dlinks = data.deep_links || {};
      const omLinks = dlinks.ew_to_om || {};
      const slaText = slaOf(inc)[1];
      global.AiAdvisorView.setContext(data);
      const userName = id => ((data.assignable_users || []).find(u => u.user_id === id) || {}).display_name || teamName(id);
      const teamName = id => ((data.assignable_teams || []).find(t => t.team_id === id) || {}).name || id;

      const tabs = [
        ["overview", "Tổng quan"],
        ["evidence", "Số liệu"],
        ["lineage", "Ảnh hưởng"],
        ["ai", "Phương án (" + plans.length + ")"],
        ["history", "Lịch sử (" + (data.audit_timeline || []).length + ")"],
      ];

      if (!hasAi) tabs.splice(3,1);
      const ACTIONS = { claim: ["btnClaim", "Tiếp nhận"], assign: ["btnAssign", "Phân công"], propose: ["btnProposePlan", "Đề xuất phương án"], remeasure: ["btnHeaderRemeasure", "Đo lại dữ liệu"], close: ["btnCloseInc", "Đóng sự cố"], askAi: ["btnAskAiPlan", "Nhờ AI đề xuất cách sửa"] };
      if (hasAi && state.aiReady == null) state.aiReady = await API.get("/api/v2/me/ai-connections").then(ai => (ai.connections || []).some(c => c.enabled), () => false);
      state0.aiReady = !!state.aiReady;
      const step = nextStep(inc, act, data, state.user, hasAi);
      if (step.btn === "plans" && !hasAi) step.btn = "";
      const actionBtn = (k, main) => k === "plans" ? '<button type="button" class="btn btn-primary" data-go-tab="ai">' + (step.label || "Xem phương án") + "</button>"
        : `<button type="button" id="${ACTIONS[k][0]}" ${main ? 'class="btn btn-primary"' : ""}>${ACTIONS[k][1]}</button>`;
      const others = ["assign", "propose", "remeasure", "close"].filter(k => act[k === "propose" ? "propose_plan" : k] && k !== step.btn);
      if (state.aiPanelOpen == null) {
        const ai = hasAi ? await API.get("/api/v2/me/ai-connections") : {};
        state.aiPanelOpen = !!(ai.organization_gateway_available || (ai.connections || []).some(c => c.enabled));
      }
      const related = data.related_incidents || [], info = data.assets_info || {};
      const origins = related.filter(r => r.relation === "upstream" && r.same_period);
      const assetLink = (fqn, type) => `${type && type !== "table" ? UI.esc((info[fqn] || {}).name || fqn.split(".").pop()) : `<button type="button" class="link-btn" data-open-asset="${UI.esc(fqn)}">${UI.esc((info[fqn] || {}).name || fqn.split(".").pop())}</button>`}<div class="mono xs muted">${UI.esc(fqn)}</div>`;
      const relLinks = fqn => related.filter(r => r.asset_fqn === fqn).map(r => `<div class="row-wrap">${UI.priorityBadge(r.priority)}<button type="button" class="link-btn" data-open-related="${UI.esc(r.incident_id)}">${UI.esc(r.title)}</button>${r.same_period ? '<span class="xs muted">cùng kỳ</span>' : ""}</div>`).join("") || '<span class="muted small">Không có</span>';
      const originHtml = origins.length && inc.recovery_status !== "REMEASURED_PASS" ? `<div class="notice-box stack-sm" data-origin><strong>Có thể bắt nguồn từ bảng upstream</strong>
        <p class="small">${origins.length > 1 ? `${origins.length} sự cố` : "Một sự cố"} ở bảng cấp dữ liệu cũng mở trong kỳ này. Xử lý ở đó trước rồi đo lại bảng này.</p>
        ${origins.slice(0, 3).map(r => `<div class="row-wrap">${UI.priorityBadge(r.priority)}<button type="button" class="link-btn" data-open-related="${UI.esc(r.incident_id)}">${UI.esc(r.title)}</button><span class="mono xs muted">${UI.esc(r.asset_fqn.split(".").slice(-2).join("."))}</span></div>`).join("")}</div>` : "";
      const badJobs = (data.jobs || []).filter(j => (j.last_run || {}).status === "FAIL");
      const jobHtml = badJobs.length ? `<div class="notice-box stack-sm" data-failed-job><strong>Job nạp dữ liệu đang lỗi</strong>
        ${badJobs.slice(0, 3).map(j => `<p class="small">${UI.jobLink(j)} chạy lỗi lúc ${UI.esc(UI.time(j.last_run.at) || "chưa rõ")}${j.last_run.failed_task ? `, dừng ở bước <span class="mono">${UI.esc(j.last_run.failed_task)}</span>` : ""}. Chạy lại job rồi đo lại bảng này.</p>`).join("")}</div>` : "";
      let tabBody = "";
      if (tab === "overview") {
        const m = v => UI.metricVi(inc.dq_code, v), rv = (inc.remeasure_evidence || {}).recovery_verification;
        const rng = UI.rangeVi(inc.dq_code, inc.expected_range).replace(/^k/, "K");
        const fromOm = String(inc.monitor_id).startsWith("OM-"); // DEC-78: OpenMetadata chỉ trả đạt/không đạt
        tabBody = `
          <div class="stack-md">
            ${jobHtml}
            ${originHtml}
            <div class="grid-2">
            <section class="card stack-sm">
              <h2 class="card-title">Chuyện gì đã xảy ra?</h2>
              <p>${UI.esc(inc.description_vi)}</p>
              ${fromOm ? `<div class="kv-row"><span>Điều kiện của test case</span><span class="mono xs">${UI.esc(inc.threshold_text)}</span></div>
              <div class="kv-row"><span>OpenMetadata chạy lúc</span><span>${UI.esc(UI.time(inc.original_evidence.measured_at))}</span></div>` : `<div class="kv-row"><span>Đo được</span><strong class="tabular">${UI.esc(m(inc.observed_value))}</strong></div>
              <div class="kv-row"><span>${UI.rangeLabel(inc.dq_code)}</span><span class="tabular">${rng ? UI.esc(rng) : UI.esc(/^Ngưỡng đã đặt/.test(inc.threshold_text || "") ? inc.threshold_text : "Chưa có mức so sánh")}</span></div>`}
              ${inc.deviation_pct != null ? `<div class="kv-row"><span>Lệch</span><span class="tabular">${UI.esc(inc.deviation_pct + "%")}</span></div>` : ""}
              <div class="kv-row"><span>Kỳ dữ liệu</span><span>${UI.esc((inc.original_evidence && (inc.original_evidence.observed_for || inc.original_evidence.period)) || "—")}</span></div>
              <div class="kv-row"><span>Hạn xử lý</span><span>${UI.esc(UI.time(inc.sla_deadline_at) || "—")} (${UI.esc(slaText)})</span></div>
              ${rv ? `<div class="kv-row"><span>Sau khi đo lại</span><span>${UI.statusBadge(rv.recovery_state)}<div class="small">${UI.esc(UI.reasonVi(rv.reason_code))}</div></span></div>` : ""}
              ${(inc.escalation_history || []).length ? `<div class="kv-row"><span>Tăng mức ưu tiên</span><span>${UI.esc(inc.escalation_history.map(e => `${e.from_priority} lên ${e.to_priority} ở kỳ ${e.observed_for}`).join("; "))}</span></div>` : ""}
              ${inc.original_evidence.forecast ? `<div class="kv-row"><span>Dự báo</span><span>Đã báo trước từ kỳ ${UI.esc(inc.original_evidence.forecast.observed_for)}</span></div>` : ""}
              ${data.monitor ? `<div class="kv-row"><span>Giám sát</span><button type="button" class="link-btn" data-open-monitor="${UI.esc(data.monitor.monitor_id)}">${UI.esc(data.monitor.name_vi)}</button></div>` : ""}
              <details class="small"><summary>Thông tin thêm</summary>
                <div class="kv-row"><span>Cách phát hiện</span><span class="mono xs">${UI.esc(inc.threshold_text)}</span></div>
                <div class="kv-row"><span>Thông báo</span>${UI.statusBadge(inc.notification_status, NOTIFY_VI[inc.notification_status])}</div>
                ${inc.om_sync_status === "SYNCED" ? `<div class="kv-row"><span>OpenMetadata</span><span>Đã ghi thành kết quả test case</span></div>` : ""}
                <div class="kv-row"><span>Nguồn</span><span>${UI.esc(UI.originVi(inc.provenance))}</span></div>
              </details>
            </section>
            <section class="card stack-sm">
              <h2 class="card-title">Ảnh hưởng và người phụ trách</h2>
              <div class="kv-row"><span>Bảng</span><button type="button" class="link-btn" data-open-asset="${UI.esc(inc.asset_id || inc.asset_fqn)}">${UI.esc(inc.asset_name)}</button></div>
              <div class="kv-row"><span>Bảng và báo cáo downstream</span><button type="button" class="btn btn-sm btn-ghost" data-go-tab="lineage">${inc.downstreams.length} bảng, báo cáo</button></div>
              <div class="kv-row"><span>Chủ sở hữu</span><span>${UI.esc(userName(inc.owner_id) || "Thiếu chủ sở hữu")}</span></div>
              <div class="kv-row"><span>Đội phụ trách</span><span>${UI.esc((inc.team_id !== "unassigned_owner_escalation" && teamName(inc.team_id)) || "Chưa có đội, quản trị viên đang theo dõi")}</span></div>
              <div class="kv-row"><span>Đang giao cho</span><strong>${UI.esc(userName(inc.assignee_id) || "Chưa tiếp nhận")}</strong></div>
              <div class="kv-row"><span>Nguyên nhân đã xác minh</span><span>${UI.esc((inc.root_causes[0] && inc.root_causes[0].cause) || "Chưa xác định")}</span></div>
              ${omLinks.table_url && (info[inc.asset_fqn] || {}).source !== "EW_LOCAL" ? `
              <div class="kv-row"><span>OpenMetadata</span>${omLinks.configured && /^https?:/.test(omLinks.table_url) ? `<a href="${UI.esc(omLinks.table_url)}" target="_blank" rel="noopener noreferrer">Mở bảng trong OpenMetadata</a>` : '<span class="muted">Chưa có liên kết</span>'}</div>` : ""}
            </section>
            </div>
            ${repairRunsHtml(data, act)}
          </div>`;
      } else if (tab === "evidence") {
        const expHi = Array.isArray(inc.expected_range) ? inc.expected_range[1] : null;
        const expLo = Array.isArray(inc.expected_range) ? inc.expected_range[0] : null;
        const rec = (inc.remeasure_evidence || {}).recovery_verification;
        const rvNote = rec ? `<p class="small">${UI.esc(UI.reasonVi(rec.reason_code))}</p>` : "";
        tabBody = `
          <div class="stack-md">
            <section class="card">
              <div class="card-header"><h2 class="card-title">Số đo qua các kỳ</h2></div>
              ${UI.renderTimeSeriesSvg(data.chart_points, expHi, expLo, { dq: inc.dq_code })}
            </section>
            <div class="grid-2">
              <section class="card stack-sm">
                <h2 class="card-title">Lúc phát hiện</h2>
                <div class="kv-row"><span>Mã bằng chứng</span><strong class="mono">${UI.esc(inc.original_evidence.evidence_id)}</strong></div>
                <div class="kv-row"><span>Kỳ dữ liệu</span><span>${UI.esc(inc.original_evidence.period)}</span></div>
                <div class="kv-row"><span>Đo được</span><strong class="tabular">${UI.esc(UI.metricVi(inc.dq_code, inc.original_evidence.observed_value))}</strong></div>
                <div class="kv-row"><span>Số dòng đã kiểm tra</span><span class="tabular">${inc.denominator == null ? "Không áp dụng" : UI.esc(inc.denominator)}</span></div>
                <div class="kv-row"><span>Nguồn &amp; Detector</span><span class="mono xs">${UI.esc(inc.original_evidence.source || "—")} · ${UI.esc(inc.original_evidence.detector_version || "—")}</span></div>
                ${inc.original_evidence.eta_details ? `<div class="kv-row"><span>Dự báo giờ xong</span><span class="mono xs">Central=${UI.esc(inc.original_evidence.eta_details.central_finish_min)}p · Slack=${UI.esc(inc.original_evidence.eta_details.sla_slack_central_min)}p · ${UI.esc(inc.original_evidence.eta_details.reason_code)}</span></div>` : ""}
                <div class="kv-row"><span>Thời điểm đo</span><span class="xs">${UI.esc(UI.time(inc.original_evidence.measured_at))}</span></div>
              </section>
              <section class="card stack-sm">
                <h2 class="card-title">Đo lại</h2>
                ${inc.remeasure_evidence ? `
                  <div class="kv-row"><span>Mã bằng chứng đo lại</span><strong class="mono">${UI.esc(inc.remeasure_evidence.evidence_id)}</strong></div>
                  <div class="kv-row"><span>Kết quả</span>${UI.statusBadge(inc.remeasure_evidence.status)}</div>
                  <div class="kv-row"><span>Đo được</span><strong class="tabular">${UI.esc(UI.metricVi(inc.dq_code, inc.remeasure_evidence.observed_value))}</strong></div>
                  <div class="kv-row"><span>Nguồn &amp; Detector</span><span class="mono xs">${UI.esc(inc.remeasure_evidence.source || "—")} · ${UI.esc(inc.remeasure_evidence.detector_version || "—")}</span></div>
                  <div class="kv-row"><span>Thời điểm đo lại</span><span class="xs">${UI.esc(UI.time(inc.remeasure_evidence.measured_at))}</span></div>
                  ${rvNote}<details class="small"><summary>Chi tiết kỹ thuật</summary><p class="xs mono">${UI.esc(inc.remeasure_evidence.detail)}</p></details>
                ` : UI.emptyState("Chưa đo lại", "Đo lại sau khi dữ liệu đã được sửa.")}
                ${act.remeasure && !(state.systemInfo && state.systemInfo.runtime_mode !== "DEMO") ? `
                  <div class="form-group">
                    <label for="srcScenarioSel">Giả lập trạng thái nguồn (chỉ có ở bản thử nghiệm)</label>
                    <div class="row-wrap">
                      <select class="select" id="srcScenarioSel">
                        <option value="still_failing" ${inc.source_scenario === "still_failing" ? "selected" : ""}>Nguồn vẫn còn lỗi</option>
                        <option value="partially_fixed" ${inc.source_scenario === "partially_fixed" ? "selected" : ""}>Khắc phục một phần (WARN)</option>
                        <option value="fully_fixed_pass" ${inc.source_scenario === "fully_fixed_pass" ? "selected" : ""}>Đã khắc phục hoàn toàn (PASS)</option>
                        <option value="insufficient_samples" ${inc.source_scenario === "insufficient_samples" ? "selected" : ""}>Thiếu mẫu (INSUFFICIENT_DATA)</option>
                        <option value="source_disconnected" ${inc.source_scenario === "source_disconnected" ? "selected" : ""}>Mất kết nối nguồn (HTTP 503)</option>
                      </select>
                      <button type="button" class="btn btn-sm" id="btnSetSource">Áp dụng nguồn</button>
                    </div>
                  </div>` : ""}
              </section>
            </div>
          </div>`;
      } else if (tab === "lineage") {
        tabBody = `
          <div class="stack-md">
            <section class="card">
              <div class="card-header"><h2 class="card-title">Bảng cấp dữ liệu và bảng dùng dữ liệu</h2></div>
              ${UI.renderLineageSvg(inc.asset_name, data.upstreams, inc.downstreams)}
            </section>
            ${UI.renderJobs(data.jobs || [])}
            <section class="card">
              <div class="card-header"><h2 class="card-title">Bảng upstream (${data.upstreams.length})</h2></div>
              ${!data.upstreams.length ? UI.emptyState("Không có bảng upstream", "Lineage lấy từ OpenMetadata. Bảng này là nguồn đầu tiên hoặc chưa khai báo lineage.") : `
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Bảng</th><th scope="col">Miền</th><th scope="col">Sự cố đang mở</th></tr></thead>
                <tbody>${data.upstreams.map(u => `<tr><td>${assetLink(u)}</td><td>${UI.esc(UI.unitVi((info[u] || {}).domain))}</td><td>${relLinks(u)}</td></tr>`).join("")}</tbody>
              </table></div>`}
            </section>
            <section class="card">
              <div class="card-header"><h2 class="card-title">Danh sách bảng và báo cáo chịu ảnh hưởng (${inc.downstreams.length})</h2></div>
              ${!inc.downstreams.length ? UI.emptyState("Chưa có bảng hay báo cáo nào phía sau", "") : `
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Bảng, báo cáo</th><th scope="col">Loại</th><th scope="col">Miền</th><th scope="col">Sự cố đang mở</th><th scope="col">Trạng thái phục hồi</th></tr></thead>
                <tbody>${inc.downstreams.map(function (d) {
                  const isVer = inc.verified_downstreams.indexOf(d.fqn) >= 0;
                  return `<tr>
                    <td>${assetLink(d.fqn, d.type)}</td>
                    <td>${UI.esc({ table: "Bảng", dashboard: "Dashboard" }[d.type] || d.type)}</td>
                    <td>${UI.esc(UI.unitVi(d.domain))}</td>
                    <td>${relLinks(d.fqn)}</td>
                    <td>${UI.statusBadge(isVer ? "PASS" : d.status, isVer ? "Đã xác minh phục hồi" : "Chưa xác minh")}</td>
                  </tr>`;
                }).join("")}</tbody>
              </table></div>`}
            </section>
          </div>`;
      } else if (tab === "ai") {
        tabBody = repairRunsHtml(data, act) + global.AiAdvisorView.renderPlansTabHtml(inc, plans, act, state.user);
      } else {
        tabBody = `
          <section class="card">
            <div class="card-header"><h2 class="card-title">Lịch sử xử lý</h2></div>
            <div class="timeline">
              ${(data.audit_timeline || []).map(function (a) {
                return `<div class="timeline-item">
                  <div><strong title="${UI.esc(a.action)}">${UI.esc(UI.actionVi(a.action))}</strong> · ${UI.esc(userName(a.actor_id))} (${UI.esc(UI.roleVi(a.actor_role))})</div>
                  <div class="small">${UI.esc(UI.plain(a.detail))}</div>
                  <div class="xs muted">${UI.esc(UI.time(a.recorded_at))}</div>
                </div>`;
              }).join("") || '<p class="small muted">Chưa có sự kiện nào.</p>'}
            </div>
          </section>`;
      }

      container.innerHTML = `
        <div class="page-header">
          <div>
            <div class="row-wrap">
              <button type="button" class="btn btn-sm" data-back-list>&larr; Danh sách</button>
              <span class="mono small muted">${UI.esc(inc.incident_id)}</span>
              ${UI.priorityBadge(inc.priority)}
              ${UI.statusBadge(inc.incident_status)}
            </div>
            <h1>${UI.esc(inc.title)}</h1>
            <p class="page-subtitle"><span class="mono">${UI.esc(inc.asset_fqn)}</span> · Hạn xử lý: <strong>${UI.esc(slaText)}</strong> · Phát hiện ${UI.esc(UI.time(inc.detected_at))}</p>
          </div>
          <div class="row-wrap">
            ${step.btn ? actionBtn(step.btn, true) : ""}
            ${act.ai_diagnose ? `<button type="button" class="btn" id="btnToggleAiPanel">${state.aiPanelOpen ? "Ẩn trợ lý AI" : "Mở trợ lý AI"}</button>` : ""}
            ${others.length ? UI.menu("Thao tác khác", others.map(k => actionBtn(k, false)).join("")) : ""}
          </div>
        </div>

        <section class="card stack-sm">${progressHtml(inc, plans)}<div id="nextStep"><strong>Việc tiếp theo:</strong> ${UI.esc(step.text)}</div></section>

        <div class="incident-layout ${state.aiPanelOpen ? "" : "ai-closed"}">
          <div class="stack-md">
            <div class="tabs" role="tablist">
              ${tabs.map(function (t) {
                return `<button type="button" role="tab" aria-selected="${tab === t[0] ? "true" : "false"}" class="tab-btn ${tab === t[0] ? "active" : ""}" data-switch-tab="${t[0]}">${UI.esc(t[1])}</button>`;
              }).join("")}
            </div>
            ${tabBody}
          </div>
          ${state.aiPanelOpen ? `<aside class="card ai-sticky-drawer" id="incidentAiDrawer" aria-label="Bảng Trợ lý AI điều tra"></aside>` : ""}
        </div>
      `;

      // Bind navigation & tabs
      container.querySelector("[data-back-list]").addEventListener("click", function () { navigate(state.lastListView || "my_workspace"); });
      container.querySelectorAll("[data-switch-tab], [data-go-tab]").forEach(function (btn) {
        btn.addEventListener("click", function () { renderIncidentDetail(container, state, navigate, incidentId, btn.dataset.switchTab || btn.dataset.goTab); });
      });

      const refresh = function (nextTab) { renderIncidentDetail(container, state, navigate, incidentId, nextTab || tab); };

      // Action: Claim
      container.querySelectorAll("[data-open-related]").forEach(b => b.addEventListener("click", () => navigate("incident_detail", { incidentId: b.dataset.openRelated, tab: "overview" })));
      container.querySelectorAll("[data-open-asset]").forEach(b => b.addEventListener("click", () => navigate("asset_detail", { fqn: b.dataset.openAsset })));
      container.querySelector("[data-open-monitor]")?.addEventListener("click", ev => navigate("monitor_config", { tab: "list", monitorId: ev.target.dataset.openMonitor }));
      const btnClaim = container.querySelector("#btnClaim");
      if (btnClaim) btnClaim.addEventListener("click", async function () {
        try {
          await API.post(`/api/v2/incidents/${incidentId}/assign`, {
            assignee_id: state.user.user_id, assignee_type: "user", expected_version: inc.version,
          });
          UI.showToast("Bạn đang phụ trách sự cố này. " + (act.propose_plan ? "Tiếp theo: tìm cách sửa." : ""), "success");
          refresh();
        } catch (err) { UI.showToast(err.message, "error"); }
      });

      // Action: Assign / Transfer Team Modal
      const btnAssign = container.querySelector("#btnAssign");
      if (btnAssign) btnAssign.addEventListener("click", function () {
        const modal = UI.openModal("Phân công xử lý", `
          <div class="form-group">
            <label for="asgnType">Giao cho</label>
            <select class="select" id="asgnType">
              <option value="user">Một người</option>
              <option value="team">Một đội</option>
            </select>
          </div>
          <div class="form-group">
            <label for="asgnTarget">Người hoặc đội nhận</label>
            <select class="select" id="asgnTarget">
              ${(data.assignable_users || []).map(function (u) {
                return `<option value="${UI.esc(u.user_id)}">${UI.esc(u.display_name)} (${UI.esc(UI.roleVi(u.role))})</option>`;
              }).join("")}
            </select>
          </div>
        `, `<button type="button" class="btn" data-close-modal>Hủy</button><button type="button" class="btn btn-primary" id="btnConfirmAssign">Giao việc</button>`);
        const typeSel = modal.querySelector("#asgnType");
        const targetSel = modal.querySelector("#asgnTarget");
        typeSel.addEventListener("change", function () {
          if (typeSel.value === "team") {
            targetSel.innerHTML = (data.assignable_teams || []).map(function (t) {
              return `<option value="${UI.esc(t.team_id)}">${UI.esc(t.name)} (${UI.esc(UI.unitVi(t.domain))})</option>`;
            }).join("");
          } else {
            targetSel.innerHTML = (data.assignable_users || []).map(function (u) {
              return `<option value="${UI.esc(u.user_id)}">${UI.esc(u.display_name)} (${UI.esc(UI.roleVi(u.role))})</option>`;
            }).join("");
          }
        });
        modal.querySelector("#btnConfirmAssign").addEventListener("click", async function () {
          try {
            await API.post(`/api/v2/incidents/${incidentId}/assign`, {
              assignee_id: targetSel.value, assignee_type: typeSel.value, expected_version: inc.version,
            });
            UI.closeModal();
            UI.showToast("Đã giao cho " + targetSel.selectedOptions[0].textContent.split(" (")[0] + ".", "success");
            refresh();
          } catch (err) { UI.showToast(err.message, "error"); }
        });
      });

      // Action: Toggle / Open AI Advisor panel (1 click!)
      const openAiFn = function () {
        state.aiPanelOpen = true;
        refresh();
      };
      const btnToggleAi = container.querySelector("#btnToggleAiPanel");
      if (btnToggleAi) btnToggleAi.addEventListener("click", function () { state.aiPanelOpen = !state.aiPanelOpen; refresh(); });
      container.querySelectorAll("[data-open-ai-now]").forEach(function (b) { b.addEventListener("click", openAiFn); });

      // Action: Propose Plan
      const btnPropose = container.querySelector("#btnProposePlan");
      if (btnPropose) btnPropose.addEventListener("click", function () {
        global.AiAdvisorView.openCreatePlanModal(inc, function () { refresh("ai"); });
      });

      container.querySelector("#btnAskAiPlan")?.addEventListener("click", () => { state.aiAskPlan = true; state.aiPanelOpen = true; refresh(); });
      container.querySelectorAll("[data-repair-undo]").forEach(b => b.addEventListener("click", () =>
        UI.confirmDialog("Trả lại dữ liệu như trước khi sửa?", "Kỳ dữ liệu này sẽ được thay bằng bản sao lưu đã giữ lại. Nếu dữ liệu đã được ghi thêm hoặc sửa sau đó thì hệ thống dừng lại và không thay gì.", async () => {
          try {
            const r = await API.post(`/api/v2/repair-runs/${encodeURIComponent(b.dataset.repairUndo)}/rollback`, {});
            UI.showToast(r.repair.detail, "success");
          } catch (err) { UI.showToast(err.message, "error"); }
          refresh();
        }, "Hoàn tác")));

      container.querySelectorAll("[data-repair-check]").forEach(b => b.addEventListener("click", async () => {
        try { UI.showToast((await API.post(`/api/v2/repair-runs/${encodeURIComponent(b.dataset.repairCheck)}/rollback`, { check_only: true })).repair.detail, "info"); } catch (err) { UI.showToast(err.message, "error"); }
        refresh();
      }));

      // Action: Remeasure & Source State
      const doRemeasure = async function () {
        try {
          const r = await API.post(`/api/v2/incidents/${incidentId}/remeasure`, {});
          const rv = r.remeasure_evidence.recovery_verification || {}, ok = (r.incident || {}).recovery_status === "REMEASURED_PASS" || rv.recovery_state === "RECOVERED";
          UI.showToast(ok ? "Đo lại đã đạt." + (act.close ? " Bạn có thể đóng sự cố." : "") : `Đo lại chưa đạt: ${UI.reasonVi(rv.reason_code) || "xem số liệu bên dưới."}`, ok ? "success" : "warn");
          refresh(ok ? "overview" : "evidence");
        } catch (err) {
          UI.showToast(err.message, "error");
          refresh("evidence");
        }
      };
      const btnHRem = container.querySelector("#btnHeaderRemeasure");
      if (btnHRem) btnHRem.addEventListener("click", doRemeasure);
      const btnSetSrc = container.querySelector("#btnSetSource");
      if (btnSetSrc) btnSetSrc.addEventListener("click", async function () {
        const val = container.querySelector("#srcScenarioSel").value;
        try {
          await API.post(`/api/v2/incidents/${incidentId}/source-state`, { scenario: val });
          UI.showToast("Đã cập nhật trạng thái nguồn giả lập: " + val, "info");
          refresh("evidence");
        } catch (err) { UI.showToast(err.message, "error"); }
      });

      // Action: Close Incident Modal
      const btnClose = container.querySelector("#btnCloseInc");
      if (btnClose) btnClose.addEventListener("click", function () {
        const modal = UI.openModal("Đóng sự cố", `
          <div class="form-group">
            <label for="closeReason">Vì sao đóng</label>
            <select class="select" id="closeReason">
              <option value="đã sửa">Đã sửa và đo lại đạt</option>
              <option value="báo động giả">Báo động giả, dữ liệu vẫn đúng</option>
              <option value="thay đổi có chủ đích">Thay đổi có chủ đích</option>
              <option value="không xử lý">Chấp nhận, không xử lý</option>
            </select>
          </div>
          <div class="form-group">
            <label for="closeNote">Đã kiểm tra những gì</label>
            <textarea class="textarea" id="closeNote" placeholder="Ví dụ: đã đối chiếu số dòng với hệ thống nguồn">${inc.recovery_status === "REMEASURED_PASS" ? UI.esc(`Đo lại lúc ${UI.time(inc.remeasure_evidence.measured_at)} đạt: ${inc.remeasure_evidence.observed_value == null ? String(inc.remeasure_evidence.detail || "").replace(/\.$/, "") : UI.metricVi(inc.dq_code, inc.remeasure_evidence.observed_value)}.`) : ""}</textarea>
            ${UI.help("Bắt buộc. Người xem lại sau này dựa vào ghi chú này.")}
          </div>
          ${inc.downstreams.length ? `
          <div class="form-group">
            <label>Đánh dấu các bảng downstream đã kiểm tra là ổn (${inc.downstreams.length})</label>
            ${UI.help("Đóng với lý do đã sửa thì cần đánh dấu đủ.")}
            <div class="stack-sm">
              ${inc.downstreams.map(function (d) {
                return `<label class="small"><input type="checkbox" class="dn-chk" value="${UI.esc(d.fqn)}"> ${UI.esc(d.name)} (<span class="mono">${UI.esc(d.fqn)}</span>)</label>`;
              }).join("")}
            </div>
          </div>` : ""}
          <div class="inline-error" data-err="_" role="alert"></div>
        `, `<button type="button" class="btn" data-close-modal>Hủy</button><button type="button" class="btn btn-primary" id="btnConfirmClose">Đóng sự cố</button>`);
        modal.querySelector("#btnConfirmClose").addEventListener("click", async function () {
          const checked = Array.from(modal.querySelectorAll(".dn-chk:checked")).map(function (el) { return el.value; });
          try {
            await API.post(`/api/v2/incidents/${incidentId}/close`, {
              close_reason: modal.querySelector("#closeReason").value,
              verification_note: modal.querySelector("#closeNote").value,
              verified_downstreams: checked,
              expected_version: inc.version,
            });
            UI.closeModal();
            UI.showToast("Đã đóng sự cố " + incidentId + ".", "success");
            refresh("overview");
          } catch (err) { UI.fieldErrors(modal, { _: err.message }); }
        });
      });

      // Bind AI Plans Tab buttons & Side AI Panel (SP-12A Sticky Independent-Scroll)
      if (tab === "ai") global.AiAdvisorView.bindPlansTab(container, inc, refresh);
      if (state.aiPanelOpen) {
        const aiBox = container.querySelector("#incidentAiDrawer");
        if (aiBox) global.AiAdvisorView.renderSidePanel(aiBox, inc, state, navigate, refresh);
      }
    } catch (err) {
      container.innerHTML = UI.errorState(err.message);
    }
  }

  global.IncidentView = { renderCenter: renderIncidentCenter, renderDetail: renderIncidentDetail };
})(window);
