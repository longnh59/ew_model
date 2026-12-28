/* SP-M05 (Agent 5): Trung tâm sự cố & Hồ sơ chi tiết sự cố (5 Tab + 6 trạng thái tách bạch + Recovery) */
(function (global) {
  "use strict";

  async function renderIncidentCenter(container, state, navigate) {
    container.innerHTML = UI.skeletonBlock(5);
    const f = state.incidentFilters;
    const qs = new URLSearchParams({ bucket: f.bucket, search: f.search, priority: f.priority });
    try {
      const data = await API.get("/api/v2/incidents?" + qs.toString());
      const items = data.incidents || [];
      const buckets = [
        ["all", "Tất cả"],
        ["root", "Sự cố gốc"],
        ["impacted", "Sự cố ảnh hưởng"],
        ["overdue", "Quá hạn SLA"],
        ["pending_recovery", "Chờ xác minh phục hồi"],
        ["closed", "Đã đóng"],
      ];
      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>Trung tâm sự cố</h1>
            <p class="page-subtitle">Hiển thị toàn bộ sự cố trong phạm vi quyền được OpenMetadata cấp phép.</p>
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
              <input type="search" class="input" id="incSearch" placeholder="Tìm mã sự cố, bảng, nhóm DQ..." value="${UI.esc(f.search)}" aria-label="Tìm sự cố">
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
                  <th scope="col">Ưu tiên / Chuyển cấp</th>
                  <th scope="col">Sự cố &amp; Kỳ dữ liệu</th>
                  <th scope="col">Loại &amp; SLA</th>
                  <th scope="col">Domain / Asset</th>
                  <th scope="col">Trạng thái sự cố</th>
                  <th scope="col">Phục hồi / Thông báo thực tế</th>
                  <th scope="col">Phụ trách</th>
                  <th scope="col">Thao tác</th>
                </tr>
              </thead>
              <tbody>
                ${items.map(function (i) {
                  const escHist = i.escalation_history || [];
                  const lastEsc = escHist.length ? escHist[escHist.length - 1] : null;
                  const origPeriod = (i.original_evidence && (i.original_evidence.observed_for || i.original_evidence.period)) || "—";
                  const slaBadge = i.incident_status === "RESOLVED"
                    ? "Đã đóng"
                    : (i.overdue ? ("Quá hạn " + Math.abs(i.sla_minutes_left) + "p") : ("Hạn SLA còn " + i.sla_minutes_left + "p"));
                  const recVer = i.remeasure_evidence && i.remeasure_evidence.recovery_verification;
                  const recLabel = recVer ? recVer.recovery_state : i.recovery_status;
                  return `<tr>
                    <td class="stack-sm">
                      ${UI.priorityBadge(i.priority)}
                      ${lastEsc ? `<span class="badge badge-fail">Tăng cấp ${UI.esc(lastEsc.from_priority)}&rarr;${UI.esc(lastEsc.to_priority)}</span>` : `<span class="badge badge-info">Sự cố mới</span>`}
                    </td>
                    <td>
                      <button type="button" class="btn btn-ghost btn-sm" data-open-inc="${UI.esc(i.incident_id)}"><strong>${UI.esc(i.incident_id)}</strong> · ${UI.esc(i.title)}</button>
                      <div class="xs muted">${UI.esc(i.dq_code)} · Kỳ: <strong>${UI.esc(origPeriod)}</strong> · Nguồn: ${UI.esc(i.provenance)}</div>
                    </td>
                    <td class="stack-sm">
                      <span class="badge ${i.is_root ? "badge-fail" : "badge-warn"}">${i.is_root ? "Sự cố gốc" : "Ảnh hưởng con"}</span>
                      <span class="xs muted">${UI.esc(slaBadge)}</span>
                    </td>
                    <td><div>${UI.esc(i.domain)}</div><div class="mono xs muted">${UI.esc(i.asset_name)}</div></td>
                    <td>${UI.statusBadge(i.incident_status)}</td>
                    <td class="stack-sm">${UI.statusBadge(recLabel)} ${UI.statusBadge(i.notification_status)}</td>
                    <td>${UI.esc(i.assignee_id || "Chưa giao")}</td>
                    <td><button type="button" class="btn btn-sm btn-primary" data-open-inc="${UI.esc(i.incident_id)}">Mở hồ sơ</button></td>
                  </tr>`;
                }).join("")}
              </tbody>
            </table>
          </div>`}
        </section>
      `;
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
      const ewLinks = dlinks.om_to_ew || {};
      const slaText = inc.incident_status === "RESOLVED" ? "Đã hoàn tất" : (inc.overdue ? `Quá hạn ${Math.abs(inc.sla_minutes_left)} phút` : `Còn ${inc.sla_minutes_left} phút`);

      const tabs = [
        ["overview", "1. Tổng quan"],
        ["evidence", "2. Bằng chứng"],
        ["lineage", "3. Phạm vi ảnh hưởng"],
        ["ai", "4. Phương án xử lý (" + plans.length + ")"],
        ["history", "Lịch sử (" + (data.audit_timeline || []).length + ")"],
      ];

      if (!hasAi) tabs.splice(3,1);
      let tabBody = "";
      if (tab === "overview") {
        const nextStepTxt = inc.incident_status === "RESOLVED"
          ? "Sự cố đã đóng và xác minh phục hồi."
          : (inc.recovery_status === "REMEASURED_PASS"
            ? "Xác nhận đủ tài sản phụ thuộc rồi đóng sự cố thủ công."
            : (inc.assignment_status === "UNASSIGNED"
              ? "Tiếp nhận sự cố và kiểm tra bằng chứng nguồn."
              : (plans.some(function (p) { return p.state === "APPROVED"; })
                ? "Thực hiện phương án đã duyệt, sau đó đo lại độc lập."
                : (plans.some(function (p) { return p.state === "PENDING_APPROVAL"; })
                  ? "Theo dõi yêu cầu phê duyệt trước khi thay đổi nguồn."
                  : "Kiểm tra bằng chứng và ảnh hưởng trước khi đề xuất phương án."))));
        const recoveryTxt = inc.recovery_status === "VERIFIED"
          ? "Đã phục hồi và đóng xác minh"
          : (inc.recovery_status === "REMEASURED_PASS" ? "Đã đo lại PASS — chờ xác nhận downstream" : "Chưa phục hồi (" + inc.recovery_status + ")");
        tabBody = `
          <div class="stack-md">
            <section class="card stack-sm">
              <h2 class="card-title">Tóm tắt nhanh 5 câu hỏi vận hành</h2>
              <div class="kv-row"><span>1. Đang có vấn đề gì?</span><strong>${UI.esc(inc.title)} (${UI.esc(inc.priority)})</strong></div>
              <div class="kv-row"><span>2. Ảnh hưởng đến đâu?</span><strong>${inc.downstreams.length} tài sản phụ thuộc · Miền ${UI.esc(inc.domain)}</strong></div>
              <div class="kv-row"><span>3. Ai chịu trách nhiệm?</span><strong>${UI.esc(inc.assignee_id || inc.owner_id || inc.team_id || "Hàng đợi chưa có chủ sở hữu")}</strong></div>
              <div class="kv-row"><span>4. Cần làm gì tiếp theo?</span><strong>${UI.esc(nextStepTxt)}</strong></div>
              <div class="kv-row"><span>5. Đã phục hồi chưa?</span>${UI.statusBadge(inc.recovery_status === "VERIFIED" || inc.recovery_status === "REMEASURED_PASS" ? "PASS" : "WARN", recoveryTxt)}</div>
            </section>
            <div class="grid-2">
            <section class="card stack-sm">
              <h2 class="card-title">Chuyện gì đã xảy ra? (Ngôn ngữ nghiệp vụ)</h2>
              <p>${UI.esc(inc.description_vi)}</p>
              <div class="kv-row"><span>Giá trị thực tế</span><strong class="tabular">${inc.observed_value == null ? "Thiếu dữ liệu" : UI.esc(inc.observed_value)}</strong></div>
              <div class="kv-row"><span>Dải kỳ vọng</span><span class="tabular">${inc.expected_range ? UI.esc(inc.expected_range.join(" – ")) : "Chưa có"}</span></div>
              <div class="kv-row"><span>Mức sai lệch</span><span class="tabular">${inc.deviation_pct != null ? UI.esc(inc.deviation_pct + "%") : "—"}</span></div>
              <div class="kv-row"><span>Ngưỡng / Quy tắc</span><span>${UI.esc(inc.threshold_text)}</span></div>
              <div class="kv-row"><span>Độ tin cậy &amp; Phương pháp</span><span>${UI.esc(inc.confidence)} · ${UI.esc(inc.detection_method)} (${UI.esc(inc.detection_type)})</span></div>
              <div class="kv-row"><span>Kỳ dữ liệu &amp; Hạn SLA</span><span>${UI.esc((inc.original_evidence && (inc.original_evidence.observed_for || inc.original_evidence.period)) || "—")} · Hạn: ${UI.esc(inc.sla_deadline_at || "—")} (${UI.esc(slaText)})</span></div>
              <div class="kv-row"><span>Trạng thái gửi thông báo thực tế (F-89)</span>${UI.statusBadge(inc.notification_status)}</div>
              ${(inc.escalation_history && inc.escalation_history.length) ? `
              <div class="kv-row"><span>Chuyển cấp ưu tiên (F-90)</span><span class="badge badge-fail">${UI.esc(inc.escalation_history.map(function (e) { return e.from_priority + " -> " + e.to_priority + " (" + e.observed_for + ")"; }).join("; "))}</span></div>` : ""}
              ${(inc.remeasure_evidence && inc.remeasure_evidence.recovery_verification) ? `
              <div class="kv-row"><span>Xác minh phục hồi 7 trạng thái (F-91)</span>${UI.statusBadge(inc.remeasure_evidence.recovery_verification.recovery_state)} <span class="xs muted">${UI.esc(inc.remeasure_evidence.recovery_verification.reason_code)}</span></div>` : ""}
              <div class="kv-row"><span>Nguồn gốc sự kiện</span><span class="badge badge-info">${UI.esc(inc.provenance)}</span></div>
            </section>
            <section class="card stack-sm">
              <h2 class="card-title">Ảnh hưởng &amp; Hành động tiếp theo</h2>
              <div class="kv-row"><span>Tài sản ảnh hưởng trực tiếp</span><strong>${inc.downstreams.length} tài sản phụ thuộc</strong></div>
              <div class="kv-row"><span>Chủ sở hữu (OpenMetadata)</span><span>${UI.esc(inc.owner_id || "Thiếu owner")}</span></div>
              <div class="kv-row"><span>Đội phụ trách</span><span>${UI.esc(inc.team_id || "Hàng đợi quản trị thiếu owner")}</span></div>
              <div class="kv-row"><span>Người đang xử lý</span><strong>${UI.esc(inc.assignee_id || "Chưa tiếp nhận")}</strong></div>
              <div class="kv-row"><span>Nguyên nhân đã xác minh</span><span>${UI.esc((inc.root_causes[0] && inc.root_causes[0].cause) || "Chưa xác định")}</span></div>
              ${omLinks.table_url ? `
              <div class="kv-row"><span>Deep link OpenMetadata (v${UI.esc(omLinks.om_version || "1.5")})</span><span class="mono xs">${UI.esc(omLinks.table_url)}</span></div>
              <div class="kv-row"><span>Liên kết ngược OM &rarr; EW</span><span class="mono xs">${UI.esc(ewLinks.incident_url || "")}</span></div>` : ""}
              <div class="row-wrap">
                <button type="button" class="btn btn-sm" data-switch-tab="evidence">Mở bằng chứng</button>
                <button type="button" class="btn btn-sm" data-switch-tab="lineage">Xem downstream</button>
                <button type="button" class="btn btn-sm btn-primary" data-open-ai-now="1">Phân tích với AI</button>
              </div>
            </section>
            </div>
          </div>`;
      } else if (tab === "evidence") {
        const expHi = Array.isArray(inc.expected_range) ? inc.expected_range[1] : null;
        const expLo = Array.isArray(inc.expected_range) ? inc.expected_range[0] : null;
        tabBody = `
          <div class="stack-md">
            <section class="card">
              <div class="card-header"><h2 class="card-title">Biểu đồ lịch sử chỉ số &amp; điểm bất thường</h2></div>
              ${UI.renderTimeSeriesSvg(data.chart_points, expHi, expLo)}
            </section>
            <div class="grid-2">
              <section class="card stack-sm">
                <h2 class="card-title">Bằng chứng gốc (Bất biến — F-19 / F-72)</h2>
                <div class="kv-row"><span>Mã bằng chứng</span><strong class="mono">${UI.esc(inc.original_evidence.evidence_id)}</strong></div>
                <div class="kv-row"><span>Kỳ dữ liệu</span><span>${UI.esc(inc.original_evidence.period)}</span></div>
                <div class="kv-row"><span>Giá trị gốc</span><strong class="tabular">${inc.original_evidence.observed_value == null ? "Thiếu dữ liệu" : UI.esc(inc.original_evidence.observed_value)}</strong></div>
                <div class="kv-row"><span>Mẫu số</span><span class="tabular">${inc.denominator == null ? "Không áp dụng" : UI.esc(inc.denominator)}</span></div>
                <div class="kv-row"><span>Nguồn &amp; Detector</span><span class="mono xs">${UI.esc(inc.original_evidence.source || "—")} · ${UI.esc(inc.original_evidence.detector_version || "—")}</span></div>
                ${inc.original_evidence.eta_details ? `<div class="kv-row"><span>Dự báo ETA (F-71)</span><span class="mono xs">Central=${UI.esc(inc.original_evidence.eta_details.central_finish_min)}p · Slack=${UI.esc(inc.original_evidence.eta_details.sla_slack_central_min)}p · ${UI.esc(inc.original_evidence.eta_details.reason_code)}</span></div>` : ""}
                <div class="kv-row"><span>Thời điểm đo</span><span class="xs">${UI.esc(inc.original_evidence.measured_at)}</span></div>
              </section>
              <section class="card stack-sm">
                <h2 class="card-title">Bằng chứng đo lại &amp; Xác minh phục hồi (F-72)</h2>
                ${inc.remeasure_evidence ? `
                  <div class="kv-row"><span>Mã bằng chứng đo lại</span><strong class="mono">${UI.esc(inc.remeasure_evidence.evidence_id)}</strong></div>
                  <div class="kv-row"><span>Trạng thái đo lại</span>${UI.statusBadge(inc.remeasure_evidence.status)}</div>
                  <div class="kv-row"><span>Giá trị mới</span><strong class="tabular">${inc.remeasure_evidence.observed_value == null ? "Không khả dụng" : UI.esc(inc.remeasure_evidence.observed_value)}</strong></div>
                  <div class="kv-row"><span>Nguồn &amp; Detector</span><span class="mono xs">${UI.esc(inc.remeasure_evidence.source || "—")} · ${UI.esc(inc.remeasure_evidence.detector_version || "—")}</span></div>
                  <div class="kv-row"><span>Thời điểm đo lại</span><span class="xs">${UI.esc(inc.remeasure_evidence.measured_at)}</span></div>
                  <p class="small muted">${UI.esc(inc.remeasure_evidence.detail)}</p>
                ` : UI.emptyState("Chưa có phép đo lại nào", "Bấm 'Đo lại dữ liệu' sau khi nguồn đã được khắc phục.")}
                ${act.remeasure ? `
                  <div class="form-group">
                    <label for="srcScenarioSel">Trạng thái dữ liệu nguồn SQLite tổng hợp (Tách biệt khỏi nút đo lại — F-20/F-72)</label>
                    <div class="row-wrap">
                      <select class="select" id="srcScenarioSel">
                        <option value="still_failing" ${inc.source_scenario === "still_failing" ? "selected" : ""}>Nguồn chưa khắc phục (vẫn FAIL)</option>
                        <option value="partially_fixed" ${inc.source_scenario === "partially_fixed" ? "selected" : ""}>Khắc phục một phần (WARN)</option>
                        <option value="fully_fixed_pass" ${inc.source_scenario === "fully_fixed_pass" ? "selected" : ""}>Đã khắc phục hoàn toàn (PASS)</option>
                        <option value="insufficient_samples" ${inc.source_scenario === "insufficient_samples" ? "selected" : ""}>Thiếu mẫu (INSUFFICIENT_DATA)</option>
                        <option value="source_disconnected" ${inc.source_scenario === "source_disconnected" ? "selected" : ""}>Mất kết nối nguồn (HTTP 503)</option>
                      </select>
                      <button type="button" class="btn btn-sm" id="btnSetSource">Áp dụng nguồn</button>
                      <button type="button" class="btn btn-sm btn-primary" id="btnRemeasureNow">Đo lại ngay</button>
                    </div>
                  </div>` : ""}
              </section>
            </div>
          </div>`;
      } else if (tab === "lineage") {
        tabBody = `
          <div class="stack-md">
            <section class="card">
              <div class="card-header"><h2 class="card-title">Sơ đồ ảnh hưởng Upstream &rarr; Sự cố &rarr; Downstream</h2></div>
              ${UI.renderLineageSvg(inc.asset_name, data.upstreams, inc.downstreams)}
            </section>
            <section class="card">
              <div class="card-header"><h2 class="card-title">Danh sách tài sản &amp; Dashboard chịu ảnh hưởng (${inc.downstreams.length})</h2></div>
              ${!inc.downstreams.length ? UI.emptyState("Không ghi nhận downstream trực tiếp", "") : `
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Tài sản</th><th scope="col">Loại</th><th scope="col">Domain</th><th scope="col">Trạng thái phục hồi</th></tr></thead>
                <tbody>${inc.downstreams.map(function (d) {
                  const isVer = inc.verified_downstreams.indexOf(d.fqn) >= 0;
                  return `<tr>
                    <td class="mono">${UI.esc(d.fqn)}</td>
                    <td>${UI.esc(d.type)}</td>
                    <td>${UI.esc(d.domain)}</td>
                    <td>${UI.statusBadge(isVer ? "PASS" : d.status, isVer ? "Đã xác minh phục hồi" : "Chưa xác minh")}</td>
                  </tr>`;
                }).join("")}</tbody>
              </table></div>`}
            </section>
          </div>`;
      } else if (tab === "ai") {
        tabBody = global.AiAdvisorView.renderPlansTabHtml(inc, plans, act, state.user);
      } else {
        tabBody = `
          <section class="card">
            <div class="card-header"><h2 class="card-title">Dòng thời gian kiểm toán (Audit Timeline)</h2></div>
            <div class="timeline">
              ${(data.audit_timeline || []).map(function (a) {
                return `<div class="timeline-item">
                  <div><strong>${UI.esc(a.action)}</strong> · ${UI.esc(a.actor_id)} (${UI.esc(a.actor_role)})</div>
                  <div class="small">${UI.esc(a.detail)}</div>
                  <div class="xs muted">${UI.esc(a.before_state || "—")} &rarr; ${UI.esc(a.after_state || "—")} · ${UI.esc(a.recorded_at)}</div>
                </div>`;
              }).join("") || '<p class="small muted">Chưa có sự kiện nào.</p>'}
            </div>
          </section>`;
      }

      container.innerHTML = `
        <div class="page-header">
          <div>
            <div class="row-wrap">
              <button type="button" class="btn btn-sm" data-back-list>&larr; Quay lại danh sách</button>
              <span class="mono small muted">${UI.esc(inc.incident_id)} · v${inc.version}</span>
              ${UI.priorityBadge(inc.priority)}
              ${UI.statusBadge(inc.incident_status)}
            </div>
            <h1>${UI.esc(inc.title)}</h1>
            <p class="page-subtitle">Tài sản: <span class="mono">${UI.esc(inc.asset_fqn)}</span> · SLA: <strong>${UI.esc(slaText)}</strong> · Phát hiện lúc: ${UI.esc(inc.detected_at)}</p>
          </div>
          <div class="row-wrap">
            ${act.claim ? `<button type="button" class="btn btn-primary" id="btnClaim">Tiếp nhận</button>` : ""}
            ${act.ai_diagnose ? `<button type="button" class="btn" id="btnToggleAiPanel">${state.aiPanelOpen ? "Ẩn trợ lý AI" : "Mở trợ lý AI"}</button>` : ""}
            ${act.assign || act.propose_plan || act.remeasure || act.close ? `<details class="extra-actions">
              <summary class="btn">Thao tác khác ▾</summary><div class="card stack-sm">
            ${act.assign ? `<button type="button" class="btn" id="btnAssign">Phân công</button>` : ""}
            ${act.propose_plan ? `<button type="button" class="btn" id="btnProposePlan">Đề xuất xử lý</button>` : ""}
            ${act.remeasure ? `<button type="button" class="btn" id="btnHeaderRemeasure">Đo lại dữ liệu</button>` : ""}
            ${act.close ? `<button type="button" class="btn btn-danger" id="btnCloseInc">Đóng sự cố</button>` : ""}
              </div></details>` : ""}
          </div>
        </div>

        <section class="status-strip" aria-label="6 trạng thái vận hành tách bạch">
          <div class="status-pill-box"><span class="xs muted">1. Sự cố</span>${UI.statusBadge(inc.incident_status)}</div>
          <div class="status-pill-box"><span class="xs muted">2. Phân công</span>${UI.statusBadge(inc.assignment_status)}</div>
          <div class="status-pill-box"><span class="xs muted">3. Phê duyệt</span>${UI.statusBadge(inc.approval_status)}</div>
          <div class="status-pill-box"><span class="xs muted">4. Gửi thông báo</span>${UI.statusBadge(inc.notification_status)}</div>
          <div class="status-pill-box"><span class="xs muted">5. Phục hồi dữ liệu</span>${UI.statusBadge(inc.recovery_status)}</div>
          <div class="status-pill-box"><span class="xs muted">6. Đồng bộ danh mục</span>${UI.statusBadge(inc.om_sync_status)}</div>
        </section>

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
      container.querySelectorAll("[data-switch-tab]").forEach(function (btn) {
        btn.addEventListener("click", function () { renderIncidentDetail(container, state, navigate, incidentId, btn.dataset.switchTab); });
      });

      const refresh = function (nextTab) { renderIncidentDetail(container, state, navigate, incidentId, nextTab || tab); };

      // Action: Claim
      const btnClaim = container.querySelector("#btnClaim");
      if (btnClaim) btnClaim.addEventListener("click", async function () {
        try {
          await API.post(`/api/v2/incidents/${incidentId}/assign`, {
            assignee_id: state.user.user_id, assignee_type: "user", expected_version: inc.version,
          });
          UI.showToast("Đã tiếp nhận sự cố " + incidentId, "success");
          refresh();
        } catch (err) { UI.showToast(err.message, "error"); }
      });

      // Action: Assign / Transfer Team Modal
      const btnAssign = container.querySelector("#btnAssign");
      if (btnAssign) btnAssign.addEventListener("click", function () {
        const modal = UI.openModal("Giao việc / Chuyển đội xử lý", `
          <div class="form-group">
            <label for="asgnType">Loại đối tượng nhận</label>
            <select class="select" id="asgnType">
              <option value="user">Người phụ trách (trong phạm vi domain)</option>
              <option value="team">Đội vận hành (Chuyển giao liên đội)</option>
            </select>
          </div>
          <div class="form-group">
            <label for="asgnTarget">Người / Đội nhận</label>
            <select class="select" id="asgnTarget">
              ${(data.assignable_users || []).map(function (u) {
                return `<option value="${UI.esc(u.user_id)}">${UI.esc(u.display_name)} (${UI.esc(u.role)})</option>`;
              }).join("")}
            </select>
          </div>
        `, `<button type="button" class="btn" data-close-modal>Hủy</button><button type="button" class="btn btn-primary" id="btnConfirmAssign">Xác nhận giao việc</button>`);
        const typeSel = modal.querySelector("#asgnType");
        const targetSel = modal.querySelector("#asgnTarget");
        typeSel.addEventListener("change", function () {
          if (typeSel.value === "team") {
            targetSel.innerHTML = (data.assignable_teams || []).map(function (t) {
              return `<option value="${UI.esc(t.team_id)}">${UI.esc(t.name)} (${UI.esc(t.domain)})</option>`;
            }).join("");
          } else {
            targetSel.innerHTML = (data.assignable_users || []).map(function (u) {
              return `<option value="${UI.esc(u.user_id)}">${UI.esc(u.display_name)} (${UI.esc(u.role)})</option>`;
            }).join("");
          }
        });
        modal.querySelector("#btnConfirmAssign").addEventListener("click", async function () {
          try {
            await API.post(`/api/v2/incidents/${incidentId}/assign`, {
              assignee_id: targetSel.value, assignee_type: typeSel.value, expected_version: inc.version,
            });
            UI.closeModal();
            UI.showToast("Đã cập nhật phân công thành công", "success");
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

      // Action: Remeasure & Source State
      const doRemeasure = async function () {
        try {
          const r = await API.post(`/api/v2/incidents/${incidentId}/remeasure`, {});
          UI.showToast("Đo lại hoàn tất: " + r.remeasure_evidence.status, r.remeasure_evidence.status === "PASS" ? "success" : "warn");
          refresh("evidence");
        } catch (err) {
          UI.showToast(err.message, "error");
          refresh("evidence");
        }
      };
      const btnHRem = container.querySelector("#btnHeaderRemeasure");
      if (btnHRem) btnHRem.addEventListener("click", doRemeasure);
      const btnRemNow = container.querySelector("#btnRemeasureNow");
      if (btnRemNow) btnRemNow.addEventListener("click", doRemeasure);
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
        const modal = UI.openModal("Xác nhận đóng sự cố thủ công", `
          <div class="form-group">
            <label for="closeReason">Lý do đóng sự cố</label>
            <select class="select" id="closeReason">
              <option value="đã sửa">đã sửa (Yêu cầu đo lại PASS + xác minh đủ downstream)</option>
              <option value="báo động giả">báo động giả</option>
              <option value="thay đổi có chủ đích">thay đổi có chủ đích</option>
              <option value="không xử lý">không xử lý</option>
            </select>
          </div>
          <div class="form-group">
            <label for="closeNote">Ghi chú xác minh (bắt buộc)</label>
            <textarea class="textarea" id="closeNote" placeholder="Nêu rõ kết quả kiểm chứng và bằng chứng phục hồi..."></textarea>
          </div>
          ${inc.downstreams.length ? `
          <div class="form-group">
            <label>Xác minh phục hồi các tài sản phụ thuộc (${inc.downstreams.length})</label>
            <div class="stack-sm">
              ${inc.downstreams.map(function (d) {
                return `<label class="small"><input type="checkbox" class="dn-chk" value="${UI.esc(d.fqn)}"> ${UI.esc(d.name)} (<span class="mono">${UI.esc(d.fqn)}</span>)</label>`;
              }).join("")}
            </div>
          </div>` : ""}
        `, `<button type="button" class="btn" data-close-modal>Hủy</button><button type="button" class="btn btn-danger" id="btnConfirmClose">Đóng sự cố</button>`);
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
            UI.showToast("Đã đóng sự cố " + incidentId + " thành công", "success");
            refresh("history");
          } catch (err) { UI.showToast(err.message, "error"); }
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
