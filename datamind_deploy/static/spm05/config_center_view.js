/* SP-07 (Agent 6): Trung Tâm Cấu Hình & Quản Trị Hệ Thống (12 Phân Hệ + Lịch Sử & Rollback)
 * Tuân thủ AGENTS.md R-08..R-13: chỉ dùng UI.esc(), data-*, zero inline style=, zero onclick=,
 * không hiển thị JSON thô cho người vận hành, quyền luôn kiểm ở máy chủ; chỉ hỏi lại với xóa, khôi phục và bật gửi thật (RULE-02/03).
 */
(function (global) {
  "use strict";

  function valOrEmpty(v) {
    return v == null ? "" : String(v);
  }

  const labels = {
    view_workspace:"Công việc và nguồn dữ liệu",view_data_health:"Sức khỏe dữ liệu",view_asset:"Chi tiết tài sản",
    view_incidents:"Trung tâm sự cố",view_monitors:"Cấu hình giám sát",view_governance:"Quản trị hệ thống",
    claim_incident:"Tiếp nhận",assign_incident:"Phân công",remeasure_incident:"Đo lại dữ liệu",close_incident:"Đóng sự cố",
    transfer_team:"Chuyển nhóm",use_ai_advisor:"Trợ lý AI",propose_plan:"Đề xuất phương án",simulate_plan:"Chạy thử",
    approve_plan:"Phê duyệt",reject_plan:"Từ chối",execute_plan:"Thực thi",verify_recovery:"Xác minh phục hồi",
    configure_monitor:"Chỉnh giám sát",register_table:"Khai báo bảng chưa có trong OpenMetadata",activate_monitor:"Bật giám sát",manage_exceptions:"Quản lý ngoại lệ",
    view_audit:"Xem nhật ký",confirm_tier:"Xác nhận mức ưu tiên",manage_sync:"Đồng bộ",manage_governance:"Quản lý cấu hình",
    reset_demo:"Đặt lại dữ liệu thử nghiệm",view_kpi_reports:"Xem báo cáo"
  };

  // ISSUE-36: từng lớp đồng bộ và số bảng rơi ở mỗi bước
  function syncStatusHtml(s) {
    const LAYER = { identity: "Người dùng và quyền", catalog: "Danh mục bảng", org_snapshot: "Cây tổ chức và chính sách" };
    const STATE = { OK: ["PASS", "Đã đồng bộ"], DEMO: ["SHADOW", "Dữ liệu mẫu"], MISSING: ["WARN", "Chưa đồng bộ"], EXPIRED: ["WARN", "Đã hết hạn"], FAILED: ["FAIL", "Lần gần nhất bị lỗi"] };
    const COUNT = { users: "người dùng", teams: "nhóm", roles: "vai trò", domains: "miền", tables: "bảng", pipelines: "luồng xử lý", dashboards: "báo cáo", deleted_in_om: "đã xóa trên OpenMetadata" };
    const STEP = { received: "Có trong danh mục", visible: "Bạn được xem", mapped: "Đã gắn kết nối", monitored: "Đang giám sát", measured: "Đã đo trong 14 ngày" };
    return `<section class="card stack-sm" id="syncStatus" data-sync-consistent="${s.consistent}">
      <div class="card-header"><h2 class="card-title">Tình trạng đồng bộ</h2>${s.layers[0].state === "DEMO" ? UI.statusBadge(...STATE.DEMO) : UI.statusBadge(s.consistent ? "PASS" : "WARN", s.consistent ? "Các lớp khớp nhau" : "Các lớp chưa khớp")}</div>
      <div class="table-wrap"><table class="data-table"><thead><tr><th scope="col">Lớp dữ liệu</th><th scope="col">Trạng thái</th><th scope="col">Lần gần nhất</th><th scope="col">Số lượng</th></tr></thead>
        <tbody>${s.layers.map(l => `<tr><td>${LAYER[l.code]}</td><td>${UI.statusBadge(...STATE[l.state])}${l.error ? `<div class="xs muted">${UI.esc(l.error)}</div>` : ""}</td><td>${UI.esc(UI.time(l.synced_at))}</td>
          <td class="small">${UI.esc(Object.entries(l.counts).map(([k, v]) => `${v} ${COUNT[k] || k}`).join(" · ") || "—")}</td></tr>`).join("")}</tbody></table></div>
      ${s.issues.includes("count_mismatch") ? '<div class="notice-box small">Số người dùng, nhóm hoặc bảng giữa các lớp khác nhau. Hãy đồng bộ lại.</div>' : ""}
      <div class="grid-3">${Object.keys(STEP).map(k => `<div class="kv-row"><span>${STEP[k]}</span><strong class="tabular">${s.tables[k]}</strong></div>`).join("")}</div>
      ${s.hidden_reasons.length ? `<div class="small"><strong>Bảng bạn không thấy:</strong> ${s.hidden_reasons.map(h => `${h.count} bảng: ${UI.esc(h.reason)}`).join(" · ")}</div>` : ""}
    </section>`;
  }

  function accessView(gov, secs, page, selected) {
    const access = gov.demo_access;
    const users = gov.users || [], matrix = gov.permission_matrix || {};
    const tabs = [["iam","Tài khoản"],["units","Đơn vị"],["groups","Nhóm"],["roles","Vai trò"]];
    const E = UI.esc;
    const table = (titles, rows) => `<div class="table-wrap"><table class="data-table"><thead><tr>${titles.map(x=>`<th scope="col">${E(x)}</th>`).join("")}</tr></thead>
      <tbody>${rows.map(row=>`<tr>${row.map(cell=>`<td>${cell}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
    const name = u => E(UI.roleVi(u.display_name));
    const nav = `<div class="row-wrap">${tabs.map(([id,title])=>`<button class="btn btn-sm ${page===id?"btn-primary":""}" aria-pressed="${page===id}" data-gov-tab="${id}">${E(title)}</button>`).join("")}</div>`;
    const account = u => access?.accounts[u.user_id];
    const members = list => list.map(name).join(" · ") || "Chưa có thành viên";
    const role = r => E(UI.roleVi(r));
    let body = "";
    if (page === "units") {
      body = access ? table(["Đơn vị","Nhóm có thành viên","Số tài khoản"],Object.entries(access.units).map(([id,title])=>{
        const list = users.filter(u=>account(u)?.unit===id);
        return [E(title),E([...new Set(list.map(u=>account(u).group))].join(", ") || "—"),list.length];
      })) : UI.emptyState("Chưa có mapping đơn vị","Phạm vi miền dữ liệu được quản lý riêng.");
    } else if (page === "groups") {
      if (access) {
        const rows = [];
        for (const [id,title] of Object.entries(access.units)) for (const [key,group] of Object.entries(access.groups)) {
          const list = users.filter(u=>account(u)?.unit===id && account(u)?.group===key);
          if (list.length) rows.push([E(title),E(key+" · "+group),members(list)]);
        }
        body = table(["Đơn vị","Nhóm chuyên môn","Thành viên"],rows);
      }
      body += `<h3>Nhóm nguồn từ OpenMetadata</h3>`+table(["Nhóm","Miền dữ liệu","Thành viên"],(gov.teams||[]).map(t=>[E(t.name||t.team_id),E(UI.unitVi(t.domain)),members(users.filter(u=>(u.teams||[]).includes(t.team_id)))]));
    } else if (page === "roles") {
      const map = secs.iam_mapping?.value?.role_map || {};
      body = table(["Vai trò","Màn hình","Thao tác và quyền khác"], Object.entries(matrix).map(([r,ps])=>{
        const list = screen => E(ps.filter(k=>["view_workspace","view_data_health","view_monitors","view_governance","view_incidents","use_ai_advisor"].includes(k)===screen).map(k=>labels[k]||k).join(", ")||"—");
        return [role(r),list(true),list(false)];
      }))+`<h3>Mapping từ OpenMetadata</h3>`+table(["Vai trò nguồn","Vai trò hệ thống"],Object.entries(map).map(([k,v])=>[E(k),role(v)]));
    } else if (selected && access) {
      const u = users.find(x=>x.user_id===selected), a = account(u);
      const options = (entries,id)=>Object.entries(entries).map(([key,title])=>`<option value="${E(key)}" ${key===id?"selected":""}>${E(entries===access.groups?key+" · "+title:title)}</option>`).join("");
      const controls = access.controls.filter(k=>matrix[u.role].includes(k));
      const checks = screen=>controls.filter(k=>k.startsWith("view_")===screen).map(k=>`<label><input type="checkbox" name="permission" value="${E(k)}" ${a.denied.includes(k)?"":"checked"}>${E(labels[k])}</label>`).join("");
      body = `<form class="stack-md" id="accessEditor"><h2>${name(u)}</h2>
        <p>${role(u.role)} · Miền dữ liệu: ${E(u.domains.map(d=>d==="*"?"Tất cả":UI.unitVi(d)).join(", "))}</p>
        <div class="access-grid"><div class="form-group"><label for="unit">Đơn vị</label><select class="select" id="unit">${options(access.units,a.unit)}</select></div>
        <div class="form-group"><label for="group">Nhóm chuyên môn</label><select class="select" id="group">${options(access.groups,a.group)}</select></div></div>
        <h3>Màn hình có thể giới hạn</h3><div class="access-grid">${checks(true)||"Theo vai trò"}</div>
        <h3>Thao tác có thể giới hạn</h3><div class="access-grid">${checks(false)||"Theo vai trò"}</div>
        <p class="small muted">Bỏ chọn để thu hẹp quyền. Các quyền còn lại giữ theo vai trò. Tải lại trang của người dùng để cập nhật trình đơn.</p>
        <div class="row-wrap"><button type="submit" class="btn btn-primary">Lưu phân quyền</button><button type="button" class="btn" data-gov-tab="iam">Hủy</button></div></form>`;
    } else {
      body = table(["Tài khoản","Đơn vị / Nhóm","Vai trò","Trạng thái","Quyền"],users.map(u=>{
        const a = account(u);
        return [name(u),a?E(access.units[a.unit]+" / "+a.group):E((u.teams||[]).map(UI.teamVi).join(", ")||"—"),role(u.role),u.active?"Hoạt động":"Đã ngừng",
          a && u.active && !["NoAccess","Administrator"].includes(u.role)?`<button class="btn btn-sm" data-account="${E(u.user_id)}">${a.denied.length?"Đã giới hạn":"Phân quyền"}</button>`:"Theo nguồn"];
      }));
    }
    return `<section class="card stack-md">${nav}<p class="small muted">${access?"Bản thử nghiệm · Đơn vị và nhóm chuyên môn dùng để sắp xếp tài khoản. Miền dữ liệu và vai trò do OpenMetadata cấp.":"Danh mục chỉ đọc · Thay đổi thành viên và vai trò tại OpenMetadata."}</p>${body}</section>`;
  }

  // Trang con nằm ở menu trái (nhóm Quản trị); đây là tên và mô tả của từng trang.
  const PAGES = [
    ["ops", "Tình trạng hệ thống", "Lượt chạy, tiến trình nền và các phần hệ thống đang phụ thuộc."],
    ["om", "OpenMetadata và đăng nhập", "Nơi lấy danh mục bảng, người dùng và quyền."],
    ["iam", "Người dùng và quyền", "Ai được xem và làm gì."],
    ["assets", "Bảng và chủ sở hữu", "Bản sao chỉ đọc từ OpenMetadata."],
    ["detector", "Tham số phát hiện", "Độ nhạy khi so với lịch sử và thời hạn xử lý theo mức quan trọng."],
    ["scheduler", "Lịch chạy", "Bao lâu đo một lần và khi nào tạm nghỉ."],
    ["notify", "Thông báo", "Kênh gửi cảnh báo và các tin đã gửi."],
    ["ai_gateway", "AI Gateway", "Mô hình AI dùng chung của tổ chức."],
    ["agents", "Agent xử lý sự cố", "Vai trò AI giúp điều tra và lập phương án. AI chỉ ghi khi người dùng cho phép."],
    ["repairs", "Job sửa dữ liệu", "Những việc sửa dữ liệu được phép làm. AI và kỹ sư chỉ chọn trong danh sách này."],
    ["audit", "Nhật ký", "Ai đã thay đổi gì, lúc nào."],
    ["wizard", "Thiết lập ban đầu", "Các việc cần xong trước khi chạy chính thức."],
  ];

  const field = (id, name, label, value, attrs, help) => `<div class="form-group"><label for="${id}">${label}</label><input class="input" id="${id}" name="${name}" value="${UI.esc(value ?? "")}" ${attrs || ""}><span class="inline-error" data-err="${name}"></span>${help ? `<span class="form-help">${help}</span>` : ""}</div>`;

  const SECTION_VI = { openmetadata_connection: "OpenMetadata", iam_mapping: "Role mapping", detector_parameters: "Tham số phát hiện", tier_sla: "Thời hạn xử lý", scheduler_and_maintenance: "Lịch chạy", notification_escalation: "Thông báo", ai_gateway: "AI Gateway", remediation_agents: "Agent xử lý sự cố" };

  function runBadge(status) {
    const s = String(status), trial = s.startsWith("SHADOW") ? " (theo dõi thử)" : "";
    const hit = [["BREACH_UNCONFIRMED", "Vi phạm, chưa đủ số kỳ"], ["PASS", "Bình thường"], ["WARN", "Cảnh báo"], ["FAIL", "Lỗi"], ["INSUFFICIENT_DATA", "Chưa đủ dữ liệu"], ["SKIP", "Bỏ qua"]].find(x => s.includes(x[0]));
    return hit ? [hit[0] === "BREACH_UNCONFIRMED" ? "WARN" : hit[0], hit[1] + trial] : ["WARN", s];
  }

  // Tính đúng công thức của engine: mức sự cố = trung vị ± k × độ lệch thường ngày; mức cảnh báo dùng k − 1
  function detectorExample(k, minN, n) {
    if (!(k >= 1.5 && k <= 10)) return "Nhập độ lệch từ 1,5 đến 10 để xem ví dụ.";
    const v = x => Math.max(0, Math.round(x)).toLocaleString("vi-VN");
    return `<strong>Ví dụ với các số đang nhập.</strong> Bảng thường có 1.000 dòng mỗi ngày, ngày thường lệch khoảng 50 dòng:
      <ul><li>Cảnh báo khi dưới ${v(1000 - (k - 1) * 50)} hoặc trên ${v(1000 + (k - 1) * 50)} dòng.</li><li>Sự cố khi dưới ${v(1000 - k * 50)} hoặc trên ${v(1000 + k * 50)} dòng${n > 1 ? `, và lặp lại ${v(n)} kỳ liền` : ""}.</li><li>Kỳ có dưới ${v(minN)} dòng thì không kết luận về tỷ lệ lỗi.</li></ul>`;
  }

  function agentForm(a, options, isNew) {
    const checks = (group, items, chosen) => items.map(o => `<label class="small"><input type="checkbox" name="${group}" value="${UI.esc(o.code)}" ${chosen.includes(o.code) ? "checked" : ""}> ${UI.esc(o.label)}</label>`).join("");
    return `<form id="agentForm" class="stack-sm" novalidate>
      ${field("agName", "name", "Tên agent", a.name, 'maxlength="80"')}
      ${isNew ? field("agId", "agent_id", "Mã", a.agent_id, 'class="mono" maxlength="40" placeholder="kiem-tra-nguon"', "Chữ thường không dấu, số và dấu gạch nối. Không đổi được sau khi tạo.") : ""}
      <div class="form-group"><label for="agIns">Hướng dẫn công việc</label><textarea class="textarea" id="agIns" name="instructions" rows="6" maxlength="4000">${UI.esc(a.instructions)}</textarea><span class="form-help">Không đưa dữ liệu cá nhân hoặc mật khẩu vào đây; nội dung này được gửi tới mô hình AI.</span></div>
      <fieldset class="plain-fieldset stack-sm"><legend>Công cụ được đưa vào phương án</legend>${checks("tools", options.tools, a.allowed_tools)}</fieldset>
      <fieldset class="plain-fieldset stack-sm"><legend>Được đề nghị ghi</legend>${checks("writes", options.writes, a.allowed_writes)}<span class="form-help">Mỗi lần ghi đều chờ người dùng cho phép. AI không duyệt và không tự chạy phương án.</span></fieldset>
      <label class="small"><input type="checkbox" name="enabled" ${a.enabled ? "checked" : ""}> Cho phép dùng</label>
      <div class="inline-error" data-err="_" role="alert"></div></form>`;
  }

  async function renderConfigCenter(container, state, navigate, opts) {
    container.innerHTML = UI.skeletonBlock(6);
    const subTab = (opts && opts.tab) || state.govTab || "ops";
    if (subTab === "db") return navigate("sources");
    state.govTab = subTab;

    try {
      const [gov, cc, ops, wiz] = await Promise.all([
        API.get("/api/v2/governance"),
        API.get("/api/v2/config/center"),
        API.get("/api/v2/operations/status"),
        API.get("/api/v2/setup-wizard"),
      ]);
      const secs = cc.sections || {};
      const canManage = !!cc.can_manage;
      const canRunSched = !!cc.can_run_scheduler;

      const page = ["org_tree","om_users","om_roles","om_policies","why_access","units","groups","roles"].includes(subTab) ? "iam" : subTab;
      const [, pageTitle, pageNote] = PAGES.find(p => p[0] === page) || PAGES[0];
      const omGovTabs = ["org_tree","om_users","om_roles","om_policies","why_access"];
      const isOmGov = omGovTabs.includes(subTab);
      const accessPage = ["iam","units","groups","roles"].includes(subTab);
      let omOrgData = null;
      if (isOmGov) {
        omOrgData = await API.get("/api/v2/governance/org");
      }

      let body = "", bindExtra = null;
      if (subTab === "repairs") {
        const v = await global.RepairJobsView.load(() => renderConfigCenter(container, state, navigate, { tab: "repairs" }));
        body = v.html;
        bindExtra = v.bind;
      } else if (isOmGov && omOrgData) {
        const omNav = `<div class="tabs" role="tablist" data-sp21-gov-tabs>
          ${[
            ["org_tree","Cây tổ chức"],
            ["om_users","Người dùng"],
            ["om_roles","Vai trò"],
            ["om_policies","Chính sách"],
            ["why_access","Vì sao có quyền?"],
          ].map(function (t) {
            return `<button type="button" role="tab" class="tab-btn ${subTab === t[0] ? "active" : ""}" data-gov-tab="${t[0]}" aria-selected="${subTab === t[0]}">${UI.esc(t[1])}</button>`;
          }).join("")}
        </div>`;
        const snap = omOrgData.snapshot;
        const unsup = omOrgData.unsupported_capabilities || [];
        const omBanner = `<div class="row-wrap">
          <span class="badge badge-info">Chỉ đọc từ OpenMetadata</span>
          <span class="badge badge-warn">Q-26 chưa chốt</span>
          <span class="xs muted">Chính sách: <span class="mono">${UI.esc(omOrgData.policy_version || "sp21-v1")}</span> · Nguồn: ${UI.esc({ OM_SYNCED_SNAPSHOT: "OpenMetadata", DEMO_CONTRACT_READY: "Dữ liệu mẫu", UNSYNCED_PRODUCTION: "Chưa đồng bộ cây tổ chức" }[omOrgData.source_mode] || omOrgData.source_mode)}</span>
          ${snap ? `<span class="xs muted">Snapshot: ${UI.esc(snap.om_version)} (${UI.esc(snap.status)})</span>` : ""}
          ${omOrgData.source_mode === "DEMO_CONTRACT_READY" && canManage ? `<button type="button" class="btn btn-sm" id="btnLoadSp21DemoFixture" data-load-sp21-demo>Nạp dữ liệu hợp đồng mẫu</button>` : ""}
        </div>
        <p class="xs muted">${UI.esc(omOrgData.business_unit_note || "BusinessUnit không phải ranh giới cô lập tenant.")}</p>
        ${unsup.length ? `<div class="xs muted">Khả năng chưa hỗ trợ trên phiên bản này: <span class="mono">${UI.esc(unsup.join(", "))}</span></div>` : ""}`;

        let inner = "";
        if (subTab === "org_tree") {
          const teams = omOrgData.teams || [];
          inner = !teams.length
            ? UI.emptyState("Chưa có cây tổ chức OpenMetadata", "Kết nối OpenMetadata thật hoặc (trong chế độ demo) nhấn Nạp dữ liệu hợp đồng mẫu để kiểm chứng.")
            : `<div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Tên nhóm</th><th scope="col">Cấp (teamType)</th><th scope="col">Nhóm cha</th><th scope="col">Vai trò mặc định</th><th scope="col">Trạng thái cây</th></tr></thead>
                <tbody>${teams.map(function (t) {
                  return `<tr>
                    <td><strong>${UI.esc(t.display_name || t.team_name)}</strong><div class="mono xs muted">${UI.esc(t.om_team_id)}</div></td>
                    <td><span class="badge badge-info">${UI.esc(t.team_type)}</span></td>
                    <td class="mono xs">${UI.esc((t.parent_om_team_ids || []).join(", ") || "—")}</td>
                    <td class="xs">${UI.esc((t.default_roles || []).map(function (r) { return r.om_role_name; }).join(", ") || "—")}</td>
                    <td>${UI.statusBadge(t.tree_status === "VALID" ? "PASS" : "FAIL", t.tree_status)}</td>
                  </tr>`;
                }).join("")}</tbody>
              </table></div>`;
        } else if (subTab === "om_users") {
          const oUsers = omOrgData.users || [];
          inner = !oUsers.length
            ? UI.emptyState("Chưa có dữ liệu người dùng OpenMetadata đã đồng bộ", "Không tự động dùng dữ liệu giả ngoài phạm vi đã nạp.")
            : `<div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Người dùng</th><th scope="col">Các nhóm (đa nhóm)</th><th scope="col">Vai trò trực tiếp &amp; kế thừa</th><th scope="col">Trạng thái</th></tr></thead>
                <tbody>${oUsers.map(function (u) {
                  const rbs = (u.role_bindings || []).map(function (r) { return `${r.om_role_name} (${r.grant_mode})`; }).join(", ");
                  return `<tr>
                    <td><strong>${UI.esc(u.display_name || u.user_name)}</strong><div class="mono xs muted">${UI.esc(u.om_user_id)}</div></td>
                    <td class="mono xs">${UI.esc((u.team_ids || []).map(UI.teamVi).join(", ") || "—")}</td>
                    <td class="xs">${UI.esc(rbs || "NoAccess")}</td>
                    <td>${UI.statusBadge(u.active ? "PASS" : "FAIL", u.active ? "Hoạt động" : "Ngừng hoạt động")}</td>
                  </tr>`;
                }).join("")}</tbody>
              </table></div>`;
        } else if (subTab === "om_roles") {
          inner = `<div class="table-wrap"><table class="data-table">
            <thead><tr><th scope="col">Vai trò OpenMetadata</th><th scope="col">Mapping EW (Tạm thời)</th><th scope="col">Trạng thái chính sách</th><th scope="col">Quyền thao tác</th></tr></thead>
            <tbody>${(omOrgData.roles || []).map(function (r) {
              return `<tr>
                <td class="mono"><strong>${UI.esc(r.om_role_name)}</strong></td>
                <td>${UI.esc(r.ew_role_provisional)}</td>
                <td><span class="badge badge-warn">${UI.esc(r.mapping_status)}</span></td>
                <td class="xs muted">${UI.esc((r.ew_permissions || []).join(", ") || "NoAccess")}</td>
              </tr>`;
            }).join("")}</tbody>
          </table></div>`;
        } else if (subTab === "om_policies") {
          const pols = omOrgData.policies || [];
          inner = !pols.length
            ? UI.emptyState("Chưa có quy tắc chính sách bổ sung", "Nguyên tắc đánh giá: DENY ưu tiên hơn ALLOW; thiếu căn cứ -> DEFAULT_DENY.")
            : `<div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Mã</th><th scope="col">Hiệu lực</th><th scope="col">Đối tượng</th><th scope="col">Phạm vi</th><th scope="col">Thao tác</th><th scope="col">Nguồn</th></tr></thead>
                <tbody>${pols.map(function (p) {
                  return `<tr>
                    <td class="mono">${UI.esc(p.policy_id)}<div class="xs muted">${UI.esc(p.policy_name)}</div></td>
                    <td>${UI.statusBadge(p.effect === "DENY" ? "FAIL" : "PASS", p.effect)}</td>
                    <td class="mono xs">${UI.esc(p.subject_type + ":" + p.subject_id)}</td>
                    <td class="mono xs">${UI.esc(p.resource_scope_type + ":" + p.resource_scope_id)}</td>
                    <td class="mono xs">${UI.esc((p.ew_actions || []).join(", "))}</td>
                    <td><span class="badge badge-info">${UI.esc(p.source_type)}</span></td>
                  </tr>`;
                }).join("")}</tbody>
              </table></div>`;
        } else {
          const isAdm = state.user && state.user.role === "Administrator";
          const uOpts = isAdm
            ? (omOrgData.demo_users || []).concat((omOrgData.users || []).map(function (u) { return { user_id: u.om_user_id, display_name: u.display_name || u.user_name }; }))
            : [{ user_id: state.user.user_id, display_name: state.user.display_name || state.user.user_id }];
          const seenU = new Set();
          const uniqU = uOpts.filter(function (u) { if (!u || seenU.has(u.user_id)) return false; seenU.add(u.user_id); return true; });
          const aOpts = omOrgData.demo_assets || [];
          const actOpts = omOrgData.actions || ["view_asset", "view_data_health", "view_incidents", "configure_monitor", "execute_plan", "view_raw_rows"];
          inner = `<form id="whyAccessForm" class="stack-md">
            <div class="grid-3">
              <div class="form-group">
                <label for="whyUserSelect">Người dùng kiểm tra</label>
                <select class="select" id="whyUserSelect" data-why-user ${isAdm ? "" : "disabled"}>
                  ${uniqU.map(function (u) { return `<option value="${UI.esc(u.user_id)}">${UI.esc(u.display_name || u.user_id)} (${UI.esc(u.user_id)})</option>`; }).join("")}
                </select>
              </div>
              <div class="form-group">
                <label for="whyAssetSelect">Tài sản dữ liệu (asset_id)</label>
                <select class="select" id="whyAssetSelect" data-why-asset>
                  ${aOpts.map(function (a) { return `<option value="${UI.esc(a.asset_id)}">${UI.esc(a.fqn)} (${UI.esc(a.domain)})</option>`; }).join("")}
                </select>
              </div>
              <div class="form-group">
                <label for="whyActionSelect">Thao tác</label>
                <select class="select" id="whyActionSelect" data-why-action>
                  ${actOpts.map(function (ac) { return `<option value="${UI.esc(ac)}">${UI.esc(ac)}</option>`; }).join("")}
                </select>
              </div>
            </div>
            <div class="row-wrap">
              <button type="submit" class="btn btn-primary" data-why-submit>Kiểm tra lý do quyền hiệu lực</button>
              ${!isAdm ? `<span class="xs muted">Chỉ Quản trị viên mới được tra cứu quyền của người khác.</span>` : ""}
            </div>
            <div id="whyAccessResult" class="stack-sm" role="status" data-why-result></div>
          </form>`;
        }
        body = `<section class="card stack-md" data-sp21-governance>${omNav}${omBanner}${inner}</section>`;
      } else if (subTab === "wizard") {
        const wSteps = wiz.steps || [];
        const sources = ((wSteps.find(function (s) { return s.step === 3; }) || {}).detail || {}).connections || [];
        body = `
          <div class="stack-md">
            <section class="card stack-sm">
              <div class="card-header">
                <div>
                  <h2 class="card-title">Các bước thiết lập</h2>
                </div>
                <span class="badge badge-info">Tiến độ: ${UI.esc(wiz.completed_count || 0)}/${UI.esc(wiz.total_steps || 10)} bước</span>
              </div>
              <div class="row-wrap">
                <span class="badge badge-info">${wiz.production_mode ? "Catalog máy chủ" : "Demo · Chưa kết nối OM thật"}</span>
                <label for="wizSource">Nguồn kiểm tra bước 3</label>
                <select id="wizSource" class="select"><option value="">Chọn kết nối</option>
                  ${sources.map(function (c) { return `<option value="${UI.esc(c.conn_id)}">${UI.esc(c.conn_id)} · ${UI.esc(c.db_type)}</option>`; }).join("")}
                </select>
                <button type="button" id="wizPersonalAI" class="btn btn-sm">Kết nối AI cá nhân</button>
              </div>
              <div class="row-wrap">${[["om","OpenMetadata"],["iam","Phân quyền"],["db","Thêm nguồn"],["notify","AI Gateway tổ chức"]].map(function (x) { return `<button type="button" class="btn btn-sm" data-wiz-tab="${x[0]}">${x[1]}</button>`; }).join("")}</div>
              <div id="wizStatusBanner" class="stack-sm" role="status"></div>
              <div class="table-wrap">
                <table class="data-table">
                  <thead>
                    <tr>
                      <th scope="col">Bước</th>
                      <th scope="col">Trạng thái</th>
                      <th scope="col">Kết quả kiểm tra</th>
                      <th scope="col">Thao tác</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${wSteps.map(function (st) {
                      const badgeType = st.status === "COMPLETED" ? "PASS" : (st.status === "ERROR" ? "FAIL" : (st.ready ? "PASS" : "WARN"));
                      const badgeTxt = st.status === "ERROR" ? "Lỗi" : (st.ready || st.status === "COMPLETED" ? "Xong" : "Chưa thiết lập");
                      return `<tr>
                        <td><strong>${UI.esc(st.title)}</strong></td>
                        <td>${UI.statusBadge(badgeType, badgeTxt)}</td>
                        <td>
                          <div>${UI.esc(st.summary || "")}</div>
                          ${st.last_error ? `<div class="xs badge badge-fail">${UI.esc(st.last_error)}</div>` : ""}
                        </td>
                        <td>
                          <button type="button" class="btn btn-sm btn-primary" data-wiz-run="${UI.esc(st.step)}">
                            ${st.status === "ERROR" ? "Thử lại" : "Kiểm tra"}
                          </button>
                        </td>
                      </tr>`;
                    }).join("")}
                  </tbody>
                </table>
              </div>
            </section>
          </div>`;
      } else if (subTab === "ops") {
        const deps = ops.dependencies || {};
        const stg = deps.storage || {};
        const omDep = deps.openmetadata || {};
        const llmDep = deps.llm_gateway || {};
        const rdy = deps.readiness || {};
        const ob = ops.outbox_milestones || {};
        const retries = ops.pending_retries || [];
        const hbs = ops.worker_heartbeats || [];
          const skipped = ops.skipped_monitors || [];
        const errs = ops.scheduler_errors || [];
        const disc = ops.disconnected_sources || [];
        const sysInfo = ops.system_info || state.systemInfo || {};
        body = `
          <div class="stack-md">
            <details class="card stack-sm" id="systemInfoCard"><summary>Phiên bản triển khai</summary>
              <div class="grid-4">
                <div class="kv-row"><span>Phiên bản</span><strong class="mono">${UI.esc(sysInfo.app_version || "SP-18.1")}</strong></div>
                <div class="kv-row"><span>Chế độ</span><strong>${UI.esc(sysInfo.runtime_mode || "DEMO")}</strong></div>
                <div class="kv-row"><span>Nhánh mã nguồn</span><strong class="mono xs">${UI.esc(sysInfo.git_branch || "unknown")}</strong></div>
                <div class="kv-row"><span>Bản mã nguồn</span><strong class="mono xs" title="${UI.esc(sysInfo.git_sha || "unknown")}">${UI.esc(sysInfo.git_short_sha || "unknown")}</strong></div>
              </div>
            </details>
            <section class="card stack-sm">
              <div class="card-header">
                <h2 class="card-title">Tình trạng chung</h2>
                <div class="row-wrap">
                  ${UI.statusBadge(rdy.ready ? "PASS" : "FAIL", rdy.ready ? "Sẵn sàng" : "Chưa sẵn sàng")}
                  ${canRunSched ? '<button type="button" class="btn btn-sm btn-primary" id="btnOpsSlaCheck">Kiểm tra sự cố quá hạn</button>' : ""}
                  <button type="button" class="btn btn-sm" id="btnOpsDigestDaily">Tạo bản tin ngày</button>
                </div>
              </div>
              <div class="grid-4">
                <div class="kv-row"><span>Lần chạy gần nhất</span><strong class="xs">${UI.esc(UI.time(ops.last_run_at) || "Chưa chạy")}</strong></div>
                <div class="kv-row"><span>Lần chạy tiếp theo</span><strong class="xs">${UI.esc(UI.time(ops.next_run_at) || "—")}</strong></div>
                <div class="kv-row"><span>Kỳ đã đánh giá</span><strong class="mono">${UI.esc(ops.last_evaluated_period || "—")}</strong></div>
                <div class="kv-row"><span>Dữ liệu mới nhất</span><strong class="xs">${UI.esc(UI.time(ops.current_watermark) || "—")} ${ops.data_lag_minutes != null ? "(trễ " + UI.esc(ops.data_lag_minutes) + " phút)" : ""}</strong></div>
              </div>
              <div class="grid-3">
                <div class="kv-row"><span>Nơi lưu dữ liệu hệ thống</span>${UI.statusBadge(stg.ok ? "PASS" : "FAIL", stg.production_safe ? "PostgreSQL" : "SQLite (chỉ để thử)")}</div>
                <div class="kv-row"><span>OpenMetadata</span>${UI.statusBadge(omDep.connected ? "PASS" : "WARN", omDep.connected ? ("Đã kết nối, bản " + omDep.version) : "Chưa kết nối")}</div>
                <div class="kv-row"><span>AI Gateway</span>${UI.statusBadge(llmDep.configured ? "PASS" : "INACTIVE", llmDep.configured ? "Đã cấu hình" : "Chưa cấu hình")}</div>
              </div>
              <div class="row-wrap">
                <span class="badge badge-info">Thông báo: ${UI.esc(ob.total || 0)}</span>
                <span class="badge badge-pass">Đã gửi: ${UI.esc(ob.delivered || 0)}</span>
                <span class="badge ${ob.dead_letter ? "badge-fail" : "badge-unknown"}">Gửi hỏng: ${UI.esc(ob.dead_letter || 0)}</span>
                <span class="badge ${retries.length ? "badge-warn" : "badge-unknown"}">Chờ đo lại: ${retries.length}</span>
                <span class="badge ${disc.length ? "badge-fail" : "badge-unknown"}">Nguồn mất kết nối: ${disc.length}</span>
                <span class="badge badge-unknown">Giám sát bỏ qua: ${skipped.length}</span>
              </div>
            </section>
            <div class="grid-2">
              <section class="card stack-sm">
                <h2 class="card-title">Tiến trình nền (${hbs.length})</h2>
                ${!hbs.length ? UI.emptyState("Chưa có tiến trình nền nào báo về", "Lịch chạy chưa hoạt động nên giám sát không được đo tự động.") : `
                <div class="table-wrap"><table class="data-table">
                  <thead><tr><th>Tiến trình</th><th>Vai trò</th><th>Trạng thái</th><th>Đã xử lý</th><th>Báo về lúc</th></tr></thead>
                  <tbody>${hbs.map(function (w) {
                    return `<tr><td class="mono xs">${UI.esc(w.worker_id)}</td><td>${UI.esc(/scheduler/i.test(w.role + w.worker_id) ? "Đo theo lịch" : /outbox|notif/i.test(w.role) ? "Gửi thông báo" : w.role)}</td><td>${UI.statusBadge(w.status === "ALIVE" || w.status === "IDLE" ? "PASS" : "WARN", { ALIVE: "Đang chạy", IDLE: "Đang chờ lượt" }[w.status] || w.status)}</td><td class="tabular">${UI.esc(w.processed_count)}</td><td class="xs muted">${UI.esc(UI.time(w.last_heartbeat_at))}</td></tr>`;
                  }).join("")}</tbody>
                </table></div>`}
              </section>
              <section class="card stack-sm">
                <h2 class="card-title">Lỗi đo dữ liệu (${errs.length})</h2>
                ${!retries.length && !errs.length ? UI.emptyState("Không có lỗi đo dữ liệu", "") : `
                <div class="table-wrap"><table class="data-table">
                  <thead><tr><th>Giám sát</th><th>Kỳ</th><th>Trạng thái</th><th>Lần thử / Kế tiếp</th></tr></thead>
                  <tbody>
                    ${retries.map(function (r) {
                      return `<tr><td class="mono xs">${UI.esc(r.monitor_id)}</td><td class="mono xs">${UI.esc(r.observed_for)}</td><td>${UI.statusBadge(...runBadge(r.last_status))}</td><td class="xs">${r.attempt_count}/${r.max_retries} · ${UI.esc(UI.time(r.next_retry_at))}</td></tr>`;
                    }).join("")}
                    ${errs.slice(0, 6).map(function (e) {
                      return `<tr><td class="mono xs">${UI.esc(e.monitor_id)}</td><td class="mono xs">${UI.esc(e.observed_for)}</td><td>${UI.statusBadge("FAIL", "Lỗi")}</td><td class="xs muted"><details><summary>Xem lỗi</summary>${UI.esc(e.detail)}</details></td></tr>`;
                    }).join("")}
                  </tbody>
                </table></div>`}
              </section>
            </div>
            <section class="card stack-sm">
              <h2 class="card-title">Giám sát bị bỏ qua (${skipped.length})</h2>
              ${!skipped.length ? UI.emptyState("Không có giám sát nào bị bỏ qua gần đây", "") : `
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th>Giám sát</th><th>Kỳ</th><th>Trạng thái</th><th>Lý do</th></tr></thead>
                <tbody>${skipped.slice(0, 8).map(function (s) {
                  return `<tr><td class="mono xs">${UI.esc(s.monitor_id)}</td><td class="mono xs">${UI.esc(s.observed_for)}</td><td>${UI.statusBadge("SKIP", "Bỏ qua")}</td><td class="small">${UI.esc(s.reason)}</td></tr>`;
                }).join("")}</tbody>
              </table></div>`}
            </section>
          </div>`;
      } else if (subTab === "om") {
        const om = (secs.openmetadata_connection && secs.openmetadata_connection.value) || {};
        const rt = cc.om_runtime || {};
        body = `
          <div class="stack-md">
            <section class="card stack-sm">
              <div class="card-header">
                <h2 class="card-title">Kết nối OpenMetadata</h2>
                ${UI.statusBadge(rt.connected ? "PASS" : "WARN", rt.connected ? "Đã đồng bộ" : (rt.rest_enabled ? "Chưa đồng bộ" : "Demo ngoại tuyến"))}
              </div>
              <div class="grid-3">
                <div class="kv-row"><span>Phiên bản đã đọc</span><strong>${UI.esc(rt.observed_version || "Chưa xác minh")}</strong></div>
                <div class="kv-row"><span>Lần đồng bộ gần nhất</span><strong>${rt.last_synced_at ? UI.esc(UI.time(rt.last_synced_at)) : "Chưa có"}</strong></div>
                <div class="kv-row"><span>Pipeline / Dashboard</span><strong class="tabular">${UI.esc(rt.pipelines_count)} / ${UI.esc(rt.dashboards_count)}</strong></div>
              </div>
              ${canManage ? `
                <p class="small muted">Ba kiểm tra này dùng cấu hình đã lưu và không ghi gì lên OpenMetadata.</p>
                <div class="row-wrap">
                  <button type="button" class="btn" id="btnOmPreflight" data-om-check="preflight">Kiểm tra cấu hình</button>
                  <button type="button" class="btn" id="btnTestOm" data-om-check="test">Kiểm tra kết nối</button>
                  <button type="button" class="btn btn-primary" id="btnOmPreview" data-om-check="preview">Đọc thử danh mục</button>
                </div>
                <div id="omTestOutput" role="status" aria-live="polite"></div>` : ""}
              ${rt.can_sync && rt.rest_enabled ? '<div class="row-wrap"><button type="button" class="btn btn-sm" id="btnSyncOm">Đồng bộ lại toàn bộ</button><span class="xs muted">Chỉ đọc từ OpenMetadata. Hệ thống cũng tự làm mới khoảng 100 giây một lần.</span></div>' : ""}
            </section>
            ${syncStatusHtml(await API.get("/api/v2/openmetadata/sync-status"))}
            <section class="card stack-sm">
              <div class="card-header">
                <h2 class="card-title">Cấu hình kết nối</h2>
                <span class="badge badge-info">v${UI.esc(secs.openmetadata_connection ? secs.openmetadata_connection.version : 1)}</span>
              </div>
              <div class="grid-2">
                <div class="form-group"><label for="cfgOmUrl">Địa chỉ OpenMetadata</label><input class="input" id="cfgOmUrl" value="${UI.esc(valOrEmpty(om.base_url))}" placeholder="https://openmetadata.internal.example"></div>
                <div class="form-group"><label for="cfgOmPublic">Địa chỉ mở trên trình duyệt</label><input class="input" id="cfgOmPublic" value="${UI.esc(valOrEmpty(om.public_url))}" placeholder="https://openmetadata.congty.vn"><span class="xs muted">Dùng cho các liên kết "Mở trong OpenMetadata". Cần điền khi địa chỉ kết nối là tên máy nội bộ; bỏ trống thì dùng địa chỉ kết nối.</span></div>
                <div class="form-group"><label for="cfgOmVer">Phiên bản OpenMetadata</label><input class="input" id="cfgOmVer" value="${UI.esc(valOrEmpty(om.om_version || "1.5.0"))}"></div>
                <div class="form-group"><label for="cfgOmTokEnv">Khóa bot trên máy chủ</label>
                  <select class="select mono" id="cfgOmTokEnv">${["OM_BOT_TOKEN","OM_JWT_TOKEN"].map(k => `<option ${om.token_env === k ? "selected" : ""} value="${k}">env:${k}</option>`).join("")}</select></div>
                <div class="form-group"><label for="cfgPilot">Schema thử nghiệm</label><input class="input mono" id="cfgPilot" placeholder="service.database.schema" value="${UI.esc(om.pilot_schema)}"></div>
                <div class="form-group"><label for="cfgAuth">Phương thức cần kiểm tra</label>
                  <select class="select" id="cfgAuth">${[["oidc","OIDC"],["jwt_bot","Bot JWT · chỉ đọc danh mục"],["saml_oidc_proxy","SAML qua OIDC proxy"]].map(([k,label]) => `<option ${om.auth_provider === k ? "selected" : ""} value="${k}">${label}</option>`).join("")}</select></div>
                <div class="form-group"><label for="cfgJwks">URL khóa công khai OIDC (JWKS)</label><input id="cfgJwks" class="input" value="${UI.esc(om.oidc_jwks_uri)}"></div>
                <div class="form-group"><label for="cfgRotation">Chu kỳ xoay khóa (ngày)</label><input id="cfgRotation" class="input" type="number" min="1" max="3650" placeholder="Chưa xác định" value="${UI.esc(om.credential_rotation_max_days)}"></div>
                <div class="form-group"><label for="cfgRetries">Số lần thử lại tối đa (0–5)</label><input id="cfgRetries" class="input" type="number" min="0" max="5" value="${UI.esc(om.max_retries ?? 2)}"></div>
                <div class="form-group"><label for="cfgOidcSecEnv">Tên biến môi trường OIDC Secret</label><input class="input mono" readonly id="cfgOidcSecEnv" value="${UI.esc(valOrEmpty(om.oidc_secret_env || "DQ_OIDC_HS256_SECRET"))}"></div>
                <div class="form-group"><label for="cfgOidcIss">OIDC Issuer (iss)</label><input class="input" id="cfgOidcIss" value="${UI.esc(valOrEmpty(om.oidc_issuer))}" placeholder="https://sso.internal.example"></div>
                <div class="form-group"><label for="cfgOidcAud">OIDC Audience (aud)</label><input class="input" id="cfgOidcAud" value="${UI.esc(valOrEmpty(om.oidc_audience))}" placeholder="ew-workspace"></div>
                <div class="form-group"><label for="cfgOmSyncIv">Chu kỳ đồng bộ (giây, 30..86400)</label><input class="input" type="number" id="cfgOmSyncIv" value="${UI.esc(om.sync_interval_s || 300)}"><span class="xs muted">Hệ thống làm mới tối đa sau mỗi 100 giây, để quyền xem bảng (hạn 300 giây) không bị ngắt.</span></div>
                <div class="form-group"><label class="small"><input type="checkbox" id="cfgOmTests" ${om.open_incident_from_tests === false ? "" : "checked"}> Mở sự cố khi test case ở OpenMetadata Failed</label><span class="xs muted">Tắt thì kết quả vẫn hiện ở trang Giám sát nhưng không có sự cố và không gửi thông báo.</span></div>
                <div class="form-group"><label for="cfgOmTtl">Thời gian Cache TTL (giây, 0..3600)</label><input class="input" type="number" id="cfgOmTtl" value="${UI.esc(om.cache_ttl_s ?? 60)}"></div>
              </div>
              <p class="small muted">Địa chỉ phải trùng OM_BASE_URL trên máy chủ. Đổi cấu hình ở đây không đổi cách đăng nhập đang chạy.</p>
              <div class="inline-error" id="omCfgError" role="alert"></div>
              ${canManage ? '<div class="row-wrap"><button type="button" class="btn btn-primary" id="btnSaveOmCfg">Lưu</button></div>' : '<span class="badge badge-unknown">Chế độ chỉ đọc</span>'}
            </section>
          </div>`;
      } else if (accessPage) {
        body = accessView(gov,secs,subTab,opts?.account);
      } else if (subTab === "assets") {
        const list = cc.assets_ownership || [];
        body = `
          <section class="card stack-sm">
            <div class="card-header">
              <h2 class="card-title">${UI.esc(list.length < (cc.assets_ownership_total || 0) ? `${list.length} trong ${cc.assets_ownership_total}` : list.length)} bảng</h2>
              ${list.length > 8 ? '<input type="search" class="input toolbar-search" id="assetFilter" placeholder="Lọc theo tên, miền hoặc chủ sở hữu" aria-label="Lọc bảng">' : ""}
            </div>
            <div class="table-wrap"><table class="data-table">
              <thead><tr><th scope="col">Bảng</th><th scope="col">Miền</th><th scope="col">Mức quan trọng</th><th scope="col">Chủ sở hữu</th><th scope="col">Đội phụ trách</th><th scope="col">Tình trạng</th></tr></thead>
              <tbody>${list.map(function (a) {
                const st = a.owner_status === "MISSING_OWNER" ? "FAIL" : (a.owner_status === "INACTIVE_OWNER_ONLY" ? "WARN" : "PASS");
                return `<tr data-find="${UI.esc([a.fqn, UI.unitVi(a.domain), ...(a.owners || []), "tier " + a.tier].join(" ").toLowerCase())}">
                  <td><strong>${UI.esc(a.name || a.fqn.split(".").pop())}</strong><div class="mono xs muted">${UI.esc(a.fqn)}</div></td>
                  <td>${UI.esc(UI.unitVi(a.domain))}</td>
                  <td class="tabular">${UI.esc(a.tier)}</td>
                  <td class="small">${UI.esc((a.owners || []).map(UI.teamVi).join(", ") || "Chưa gán")}</td>
                  <td class="small" title="${UI.esc(a.team_id || "")}">${UI.esc(UI.teamVi(a.team_id) || "Chưa có đội")}</td>
                  <td>${UI.statusBadge(st, { MISSING_OWNER: "Thiếu chủ sở hữu", INACTIVE_OWNER_ONLY: "Chủ sở hữu đã ngừng hoạt động" }[a.owner_status] || "Đủ")}</td>
                </tr>`;
              }).join("")}</tbody>
            </table></div>
          </section>`;
      } else if (subTab === "detector") {
        const det = (secs.detector_parameters && secs.detector_parameters.value) || {};
        const sla = (secs.tier_sla && secs.tier_sla.value) || {};
        body = `
          <div class="stack-md">
            <section class="card stack-sm">
              <div class="card-header">
                <h2 class="card-title">Độ nhạy chung</h2>
                <button type="button" class="btn btn-sm" id="btnGoTemplates">Xem mẫu giám sát &rarr;</button>
              </div>
              <div class="grid-2">
                ${field("detMadZ", "mad_z_thresh", "Lệch bao nhiêu lần thì là sự cố", det.mad_z_thresh, 'type="number" step="0.1" min="1.5" max="10"', "Áp dụng khi so số dòng và tỷ lệ để trống với các kỳ trước (cần ít nhất 10 kỳ). Giảm: báo sớm hơn, dễ báo nhầm hơn. Tăng: ít báo hơn, dễ bỏ sót lệch nhỏ. Để 3,5: bảng Tier 1 dùng 3,5, các mức còn lại dùng 4. Số khác áp dụng như nhau cho mọi bảng.")}
                ${field("detMinN", "min_sample_size", "Số dòng tối thiểu để kết luận", det.min_sample_size, 'type="number" min="5" max="10000"', "Kỳ có ít dòng hơn thì tỷ lệ lỗi được ghi là chưa đủ dữ liệu, không báo. Giảm: kết luận được với bảng nhỏ nhưng một dòng lỗi đã đẩy tỷ lệ lên cao. Không áp dụng cho kiểm tra số dòng.")}
                ${field("detPsiW", "psi_warn", "Lệch phân phối: cảnh báo từ", det.psi_warn, 'type="number" step="0.01" min="0.05" max="0.5"', "Chỉ số PSI đo cơ cấu giá trị thay đổi so với trước, 0 là không đổi. Giảm: nhạy hơn với thay đổi nhỏ.")}
                ${field("detPsiF", "psi_fail", "Lệch phân phối: sự cố từ", det.psi_fail, 'type="number" step="0.01"', "Từ mức này sẽ mở sự cố. Phải lớn hơn mức cảnh báo.")}
                ${field("detConsec", "consecutive_n_default", "Số kỳ lỗi liên tiếp mới báo", det.consecutive_n_default, 'type="number" min="1" max="10"', "Điền sẵn cho giám sát tạo mới, giám sát đang chạy không đổi. 1: báo ngay kỳ đầu. Tăng: bớt báo nhầm, biết muộn hơn.")}
              </div>
              <h3>Dự báo sắp vượt ngưỡng</h3>
              <p class="small muted">Hệ thống nối các kỳ đã đo thành một đường xu hướng. Kỳ này vẫn đạt nhưng đường đó sắp chạm ngưỡng thì báo trước, chưa mở sự cố. Chỉ áp dụng cho giám sát có ngưỡng cố định.</p>
              <div class="grid-2">
                ${field("detFcHorizon", "forecast_horizon", "Báo trước tối đa bao nhiêu kỳ", det.forecast_horizon ?? 3, 'type="number" min="0" max="14"', "Tăng: biết sớm hơn nhưng dự báo xa kém chắc chắn hơn. 0: tắt dự báo.")}
                ${field("detFcMin", "forecast_min_points", "Số kỳ cần có để dự báo", det.forecast_min_points ?? 5, 'type="number" min="3" max="14"', "Ít kỳ hơn thì chưa dự báo. Tăng: chắc chắn hơn, giám sát mới phải chờ lâu hơn mới có dự báo.")}
                ${field("detFcCons", "forecast_consistency", "Xu hướng phải đều bao nhiêu phần trăm", Math.round((det.forecast_consistency ?? 0.8) * 100), 'type="number" min="50" max="100"', "So từng cặp kỳ, bao nhiêu phần trăm số cặp đi cùng một hướng. Giảm: nhạy hơn, dễ báo nhầm khi số liệu lên xuống thất thường.")}
              </div>
              <div class="live-example" id="detExample" role="status"></div>
              <p class="small muted">Thay đổi có hiệu lực từ lần đo kế tiếp, sự cố đã mở giữ nguyên. Khôi phục số cũ ở trang Nhật ký.</p>
              <div class="inline-error" id="detError" role="alert"></div>
              ${canManage ? '<div class="row-wrap"><button type="button" class="btn btn-primary" id="btnSaveDet">Lưu</button></div>' : ""}
            </section>
            <section class="card stack-sm">
              <div class="card-header"><h2 class="card-title">Thời hạn theo mức quan trọng</h2></div>
              <p class="small muted">Mức quan trọng lấy từ OpenMetadata (Tier), mức 1 là quan trọng nhất. Sự cố P1 luôn dùng hạn của mức 1, P2 dùng hạn của mức 2, còn lại theo mức của bảng.</p>
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Mức</th><th scope="col">Hạn xử lý (phút)</th><th scope="col">Quá hạn thì báo cho</th></tr></thead>
                <tbody>${[1, 2, 3, 4].map(function (n) {
                  const t = sla["tier_" + n] || {}, known = (gov.teams || []).some(x => x.team_id === t.escalation_team);
                  return `<tr><td><strong>Mức ${n}</strong></td>
                    <td><input class="input" type="number" min="1" id="slaMin${n}" aria-label="Hạn xử lý mức ${n}, phút" value="${UI.esc(t.sla_minutes)}" ${canManage ? "" : "disabled"}></td>
                    <td><select class="select" id="slaTeam${n}" aria-label="Đội nhận báo quá hạn mức ${n}" ${canManage ? "" : "disabled"}><option value="">Đội phụ trách bảng</option>${(gov.teams || []).map(x => `<option value="${UI.esc(x.team_id)}" ${x.team_id === t.escalation_team ? "selected" : ""}>${UI.esc(x.name || x.team_id)}</option>`).join("")}</select>
                      ${t.escalation_team && !known ? `<div class="xs muted">Đang đặt ${UI.esc(t.escalation_team)}, đội này không có trong OpenMetadata nên tin sẽ gửi cho đội phụ trách bảng.</div>` : ""}</td></tr>`;
                }).join("")}</tbody>
              </table></div>
              ${UI.help("Giảm số phút thì sự cố bị tính quá hạn sớm hơn và đội nhận tin sớm hơn. Chỉ áp dụng cho sự cố mở sau khi lưu.")}
              <div class="inline-error" id="slaError" role="alert"></div>
              ${canManage ? '<div class="row-wrap"><button type="button" class="btn btn-primary" id="btnSaveSla">Lưu thời hạn</button></div>' : ""}
            </section>
          </div>`;
      } else if (subTab === "scheduler") {
        const sc = cc.scheduler || {};
        const scCfg = sc.config || {};
        const runs = sc.recent_runs || [];
        const mws = scCfg.maintenance_windows || [];
        body = `
          <div class="stack-md">
            <section class="card stack-sm">
              <div class="card-header">
                <h2 class="card-title">Lịch đo tự động</h2>
                ${canRunSched ? '<button type="button" class="btn btn-sm btn-primary" id="btnRunSchedNow">Đo tất cả ngay</button>' : ""}
              </div>
              <div class="grid-3">
                <div class="form-group"><label for="schInterval">Đo lại sau mỗi (giây, 10 đến 86400)</label><input class="input" type="number" id="schInterval" value="${UI.esc(scCfg.interval_seconds || 300)}">${UI.help("300 là 5 phút. Ngắn hơn thì phát hiện sớm hơn nhưng truy vấn vào nguồn nhiều hơn.")}</div>
                <div class="form-group"><label for="schConc">Số giám sát đo cùng lúc (1 đến 16)</label><input class="input" type="number" id="schConc" value="${UI.esc(scCfg.max_concurrent_monitors || 2)}">${UI.help("Tăng thì xong lượt đo nhanh hơn nhưng nguồn chịu nhiều truy vấn cùng lúc hơn.")}</div>
                <div class="form-group"><label for="schCadence">Kỳ dữ liệu mặc định</label>
                  <select class="select" id="schCadence">
                    ${["D-1", "D0", "hourly", "daily", "weekly", "monthly"].map(function (c) { return `<option value="${c}" ${(scCfg.default_cadence || "D-1") === c ? "selected" : ""}>${{ "D-1": "Hôm trước (D-1)", D0: "Trong ngày (D0)", hourly: "Theo giờ", daily: "Theo ngày", weekly: "Theo tuần", monthly: "Theo tháng" }[c]}</option>`; }).join("")}
                  </select>${UI.help("Mỗi lượt đo kiểm tra kỳ nào. Hôm trước (D-1) hợp với dữ liệu nạp qua đêm.")}
                </div>
              </div>
              ${canManage ? '<div class="row-wrap"><button type="button" class="btn btn-primary" id="btnSaveSched">Lưu</button></div>' : ""}
              <div class="inline-error" id="schError" role="alert"></div>
            </section>
            <section class="card stack-sm">
              <h2 class="card-title">Thời gian bảo trì (${mws.length})</h2>
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Mã</th><th scope="col">Nội dung</th><th scope="col">Phạm vi</th><th scope="col">Thời gian</th><th scope="col">Trạng thái</th></tr></thead>
                <tbody>${mws.map(function (w) {
                  return `<tr><td class="mono">${UI.esc(w.id)}</td><td>${UI.esc(w.title)}</td><td class="mono xs">${UI.esc(w.asset_fqn || UI.unitVi(w.domain))}</td><td class="xs">${UI.esc(UI.time(w.start_at))} &rarr; ${UI.esc(UI.time(w.end_at))}</td><td>${UI.statusBadge(w.active ? "MAINTENANCE" : "DISABLED", w.active ? "Đang bật" : "Đã tắt")}</td></tr>`;
                }).join("")}</tbody>
              </table></div>
            </section>
            <section class="card stack-sm">
              <h2 class="card-title">Các lượt đo gần nhất (${runs.length})</h2>
              ${!runs.length ? UI.emptyState("Chưa có lượt đo nào", "") : `
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Mã lượt</th><th scope="col">Giám sát</th><th scope="col">Kích hoạt</th><th scope="col">Kỳ dữ liệu</th><th scope="col">Kết quả</th><th scope="col">Sự cố sinh ra</th><th scope="col">Thời điểm</th></tr></thead>
                <tbody>${runs.map(function (r) {
                  return `<tr><td class="mono xs">${UI.esc(r.run_id)}</td><td class="mono">${UI.esc(r.monitor_id)}</td><td>${UI.esc({ manual: "Bấm tay", schedule: "Theo lịch", scheduled: "Theo lịch" }[r.trigger_type] || r.trigger_type)}</td><td class="mono xs">${UI.esc(r.observed_for)}</td><td>${UI.statusBadge(...runBadge(r.status))}</td><td class="mono xs">${UI.esc(r.incident_id || "—")}</td><td class="xs muted">${UI.esc(UI.time(r.started_at))}</td></tr>`;
                }).join("")}</tbody>
              </table></div>`}
            </section>
          </div>`;
      } else if (subTab === "notify") {
        const nf = (secs.notification_escalation && secs.notification_escalation.value) || {};
        const ready = cc.notification_runtime || {};
        const CH = [["oncall_chat", "Nhóm chat (webhook)"], ["email", "Email"], ["kafka", "Kafka"], ["openmetadata", "OpenMetadata"]];
        const chOpts = (v, list = CH) => list.map(([k, t]) => `<option value="${k}" ${v === k ? "selected" : ""}>${t}${ready[k] ? "" : ` · ${k === "openmetadata" ? "chưa kết nối" : "máy chủ chưa khai báo"}`}</option>`).join("");
        body = `
          <div class="stack-md">
            <section class="card stack-sm">
              <div class="card-header"><h2 class="card-title">Kênh gửi</h2>${UI.statusBadge(nf.dry_run ? "WARN" : "PASS", nf.dry_run ? "Đang mô phỏng, chưa gửi ra ngoài" : "Đang gửi thật")}</div>
              <form id="notifyForm" class="stack-sm" novalidate>
                <div class="grid-3">
                  <div class="form-group"><label for="ntPrimary">Kênh chính</label><select class="select" id="ntPrimary">${chOpts(nf.primary_channel)}</select></div>
                  <div class="form-group"><label for="ntFallback">Kênh dự phòng</label><select class="select" id="ntFallback"><option value="">Không dùng</option>${chOpts(nf.fallback_channel, CH.slice(0, 3))}</select></div>
                  ${field("ntEsc", "escalation_minutes", "Chuyển cấp nếu quá hạn thêm (phút)", nf.escalation_minutes, 'type="number" min="5" max="1440"', "Quá hạn xử lý thêm chừng này phút mà chưa xong thì báo lên đội chuyển cấp.")}
                  ${field("ntMax", "max_attempts", "Số lần thử gửi", nf.max_attempts, 'type="number" min="1" max="10"', "Gửi lỗi hết số lần này thì tin chuyển sang Gửi hỏng và phải bấm gửi lại.")}
                  ${field("ntBackoff", "backoff_seconds", "Chờ giữa hai lần thử (giây)", nf.backoff_seconds, 'type="number" min="5" max="3600"', "Đặt dài hơn nếu kênh nhận hay giới hạn tần suất.")}
                </div>
                <label class="small"><input type="checkbox" id="ntLive" ${nf.dry_run ? "" : "checked"}> Gửi thật ra ngoài hệ thống</label>
                <p class="small muted">Địa chỉ webhook, máy chủ email và người nhận email khai báo trên máy chủ (DQ_WEBHOOK_URL, DQ_SMTP_HOST, DQ_SMTP_TO). Người phụ trách được ghi tên trong nội dung tin.</p>
                <p class="small" id="ntOmNote">Mỗi sự cố được ghi thành kết quả test case Failed của bảng trong OpenMetadata, đóng sự cố thì ghi Success và đóng incident tương ứng ở OpenMetadata. Cảnh báo của OpenMetadata gửi tới người nhận. Dự báo, nhắc quá hạn và bảng chưa có trong OpenMetadata đi kênh dự phòng.</p>
                <div class="inline-error" data-err="_" role="alert"></div>
                ${canManage ? '<div class="row-wrap"><button type="submit" class="btn btn-primary">Lưu</button><button type="button" class="btn" id="btnNotifyTest">Gửi thử kênh chính</button></div>' : ""}
              </form>
            </section>
            ${ready.openmetadata && canManage ? `<section class="card stack-sm" id="omAlerts">
              <div class="card-header"><h2 class="card-title">Cảnh báo trong OpenMetadata</h2><button type="button" class="btn btn-sm" id="btnAddOmAlert" disabled>Thêm cảnh báo</button></div>
              <div id="omAlertsBody"><p role="status" class="small muted">Đang đọc từ OpenMetadata…</p></div>
            </section>` : ""}
            <section class="card stack-sm">
              <h2 class="card-title">Thông báo đã tạo</h2>
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Mã</th><th scope="col">Sự cố</th><th scope="col">Kênh</th><th scope="col">Số lần thử</th><th scope="col">Trạng thái</th><th scope="col">Lỗi gần nhất</th><th scope="col">Thao tác</th></tr></thead>
                <tbody>${(gov.outbox_deliveries || []).map(function (o) {
                  const canReplay = (o.state === "DEAD_LETTER" || o.state === "FAILED");
                  return `<tr><td class="mono">${UI.esc(o.delivery_id)}</td><td class="mono">${UI.esc(o.incident_id)}</td><td>${UI.esc((CH.find(c => c[0] === o.active_channel) || ["", o.active_channel])[1])}</td><td class="tabular">${o.attempt_count}/${o.max_attempts}</td><td>${UI.statusBadge(o.state, o.active_channel === "openmetadata" && o.state === "DELIVERED" ? "OpenMetadata đã nhận" : undefined)}</td><td class="xs muted">${UI.esc(o.last_error || "—")}</td><td>${canReplay ? `<button type="button" class="btn btn-sm" data-replay-dlq="${UI.esc(o.delivery_id)}">Gửi lại</button>` : "—"}</td></tr>`;
                }).join("")}</tbody>
              </table></div>
            </section>
          </div>`;
      } else if (subTab === "ai_gateway") {
        const ai = (secs.ai_gateway && secs.ai_gateway.value) || {};
        body = `
          <div class="stack-md">
            <section class="card stack-sm">
              <div class="card-header">
                <h2 class="card-title">Mô hình AI dùng chung</h2>
                ${canManage ? '<button type="button" class="btn btn-sm" id="btnTestAiGw">Kiểm tra cấu hình</button>' : ""}
              </div>
              <div class="grid-3">
                <div class="form-group"><label for="cfgAiUrl">Địa chỉ AI Gateway</label><input class="input" id="cfgAiUrl" value="${UI.esc(valOrEmpty(ai.gateway_url))}" placeholder="https://ai-gw.internal.example/v1/diagnose"></div>
                <div class="form-group"><label for="cfgAiHosts">Máy chủ được phép gọi (cách nhau dấu phẩy)</label><input class="input mono" id="cfgAiHosts" value="${UI.esc(valOrEmpty(ai.allowed_hosts))}" placeholder="ai-gw.internal.example"></div>
                <div class="form-group"><label for="cfgAiTo">Thời gian chờ (giây, 1 đến 60)</label><input class="input" type="number" id="cfgAiTo" value="${UI.esc(ai.timeout_s || 5)}"></div>
              </div>
              <p class="small muted">Dữ liệu cá nhân và dòng dữ liệu thô luôn bị chặn trước khi gửi tới AI.</p>
              <div class="inline-error" id="aiGwError" role="alert"></div>
              ${canManage ? '<div class="row-wrap"><button type="button" class="btn btn-primary" id="btnSaveAiGw">Lưu</button></div>' : ""}
              <div id="aiGwTestOutput"></div>
            </section>
          </div>`;
      } else if (subTab === "agents") {
        const list = ((secs.remediation_agents || {}).value || {}).agents || [];
        const label = (items, codes) => items.filter(o => codes.includes(o.code)).map(o => o.label).join(", ") || "Không có";
        body = `<section class="card stack-sm">
            <div class="card-header"><h2 class="card-title">${list.length} agent</h2>${canManage ? '<button type="button" class="btn btn-primary" id="btnNewAgent">Thêm agent</button>' : ""}</div>
            <div class="table-wrap"><table class="data-table"><thead><tr><th scope="col">Agent</th><th scope="col">Công cụ</th><th scope="col">Được đề nghị ghi</th><th scope="col">Trạng thái</th>${canManage ? '<th scope="col">Thao tác</th>' : ""}</tr></thead>
              <tbody>${list.map((a, i) => `<tr data-agent-row="${UI.esc(a.agent_id)}"><td><strong>${UI.esc(a.name)}</strong><div class="small muted">${UI.esc(a.instructions)}</div></td>
                <td class="small">${UI.esc(label(cc.agent_options.tools, a.allowed_tools))}</td><td class="small">${UI.esc(label(cc.agent_options.writes, a.allowed_writes))}</td>
                <td>${UI.statusBadge(a.enabled ? "PASS" : "INACTIVE", a.enabled ? "Đang dùng" : "Đã tắt")}</td>
                ${canManage ? `<td><div class="row-wrap"><button type="button" class="btn btn-sm" data-agent-edit="${i}">Sửa</button><button type="button" class="btn btn-sm btn-ghost" data-agent-del="${i}">Xóa</button></div></td>` : ""}</tr>`).join("")}</tbody></table></div>
            ${list.length ? "" : UI.emptyState("Chưa có agent", "Trợ lý AI chỉ trả lời câu hỏi, không đề nghị ghi phương án.")}
          </section>`;
      } else {
        const hist = cc.history || [];
        const who = id => ((gov.users || []).find(u => u.user_id === id) || {}).display_name || id;
        body = `
          <div class="stack-md">
            <section class="card stack-sm">
              <div class="card-header"><h2 class="card-title">Thay đổi cấu hình (${hist.length})</h2></div>
              ${!hist.length ? UI.emptyState("Chưa có thay đổi cấu hình nào được ghi nhận", "") : `
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">#</th><th scope="col">Phần cấu hình</th><th scope="col">Phiên bản</th><th scope="col">Người sửa</th><th scope="col">Lý do</th><th scope="col">Thời điểm</th><th scope="col">Khôi phục</th></tr></thead>
                <tbody>${hist.map(function (h) {
                  return `<tr><td class="tabular">${h.history_id}</td><td>${UI.esc(SECTION_VI[h.section] || h.section)}</td><td class="tabular">v${h.version}</td><td>${UI.esc(who(h.actor_id))}</td><td class="small">${UI.esc(h.reason)}</td><td class="xs muted">${UI.esc(UI.time(h.recorded_at))}</td><td>${canManage ? `<button type="button" class="btn btn-sm" data-cfg-rb="${h.history_id}" data-cfg-sec="${UI.esc(h.section)}">Khôi phục</button>` : "—"}</td></tr>`;
                }).join("")}</tbody>
              </table></div>`}
            </section>
            <section class="card stack-sm">
              <div class="card-header"><h2 class="card-title">Mọi thao tác (${(gov.audit_log || []).length} gần nhất)</h2></div>
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Thời điểm</th><th scope="col">Người thực hiện</th><th scope="col">Hành động</th><th scope="col">Đối tượng</th><th scope="col">Chi tiết</th></tr></thead>
                <tbody>${(gov.audit_log || []).map(function (a) {
                  const detail = UI.plain(a.detail);
                  return `<tr><td class="xs muted">${UI.esc(UI.time(a.recorded_at))}</td><td>${UI.esc(who(a.actor_id))}<div class="xs muted">${UI.esc(UI.roleVi(a.actor_role))}</div></td><td title="${UI.esc(a.action)}">${UI.esc(UI.actionVi(a.action))}</td><td class="mono xs">${UI.esc(a.target_id)}</td><td class="small">${detail.length > 160 ? `${UI.esc(detail.slice(0, 120))}… <details><summary class="xs">Xem hết</summary>${UI.esc(detail)}</details>` : UI.esc(detail)}</td></tr>`;
                }).join("")}</tbody>
              </table></div>
            </section>
          </div>`;
      }

      container.innerHTML = `
        <div class="page-header">
          <div><h1>${pageTitle}</h1><p class="page-subtitle">${pageNote}</p></div>
          ${subTab === "ops" ? '<button type="button" class="btn" data-gov-tab="wizard">Thiết lập ban đầu</button>' : ""}
          ${subTab==="wizard" && gov.can_reset_demo ? '<button type="button" class="btn btn-danger" id="btnResetDemo">Đặt lại dữ liệu Demo</button>' : ""}
        </div>
        ${page === "iam" ? `<div class="tabs" role="tablist">${[["iam","Trong hệ thống này"],["org_tree","Theo OpenMetadata"]].map(([k, t]) => `<button type="button" role="tab" class="tab-btn ${(isOmGov ? "org_tree" : "iam") === k ? "active" : ""}" aria-selected="${(isOmGov ? "org_tree" : "iam") === k}" data-gov-tab="${k}">${t}</button>`).join("")}</div>` : ""}
        ${body}
      `;

      // Bindings
      container.querySelectorAll("[data-gov-tab]").forEach(function (b) {
        b.addEventListener("click", function () { navigate("governance", { tab: b.dataset.govTab }); });
      });

      const show = opts => renderConfigCenter(container,state,navigate,opts);
      const loadDemoBtn = container.querySelector("#btnLoadSp21DemoFixture");
      if (loadDemoBtn) loadDemoBtn.addEventListener("click", async function () {
        try {
          const r = await API.post("/api/v2/governance/om-contract-sync", { load_demo_fixture: true });
          UI.showToast(`Đã nạp ${r.teams_count} team và ${r.users_count} user mẫu hợp đồng (OM_CONTRACT_FIXTURE_DEMO)`, "success");
          show({ tab: subTab });
        } catch (err) { UI.showToast(err.message, "error"); }
      });
      const whyForm = container.querySelector("#whyAccessForm");
      if (whyForm) whyForm.addEventListener("submit", async function (ev) {
        ev.preventDefault();
        const outEl = container.querySelector("#whyAccessResult");
        outEl.innerHTML = UI.skeletonBlock(2);
        try {
          const res = await API.post("/api/v2/governance/permission-check", {
            target_user_id: container.querySelector("#whyUserSelect").value,
            asset_id: container.querySelector("#whyAssetSelect").value,
            action: container.querySelector("#whyActionSelect").value,
          });
          const decBadge = res.allowed ? UI.statusBadge("PASS", "ALLOW") : UI.statusBadge("FAIL", res.decision || "DENY");
          outEl.innerHTML = `<div class="card stack-sm" data-why-card>
            <div class="row-wrap">${decBadge}<strong class="mono">${UI.esc(res.reason_code)}</strong><span class="badge badge-warn">Q-26: ${UI.esc(res.q26_status)}</span></div>
            <p class="small">${UI.esc(res.reason_vi)}</p>
            <div class="kv-row"><span>Quyền trực tiếp (ALLOW)</span><span class="xs">${UI.esc((res.direct_grants || []).map(function (r) { return r.policy_id; }).join(", ") || "Không có")}</span></div>
            <div class="kv-row"><span>Quyền kế thừa từ nhóm (ALLOW)</span><span class="xs">${UI.esc((res.inherited_grants || []).map(function (r) { return r.policy_id + " (" + r.subject_id + ")"; }).join(", ") || "Không có")}</span></div>
            <div class="kv-row"><span>Nguồn từ chối (DENY)</span><span class="xs">${UI.esc((res.deny_sources || []).map(function (r) { return r.policy_id + " (" + r.subject_id + ")"; }).join(", ") || "Không có")}</span></div>
            ${res.asset_metadata_redacted ? `<div class="xs badge badge-warn">Thông tin tài sản đã bị ẩn để tránh rò rỉ metadata ngoài quyền xem.</div>` : ""}
            <div class="xs muted">Chế độ xác minh: ${UI.esc(res.verification_mode)} · Chính sách: <span class="mono">${UI.esc(res.policy_version)}</span></div>
          </div>`;
        } catch (err) {
          outEl.innerHTML = UI.errorState(err.message);
        }
      });
      container.querySelectorAll("[data-account]").forEach(btn=>btn.addEventListener("click",()=>show({tab:"iam",account:btn.dataset.account})));
      container.querySelector("#accessEditor")?.addEventListener("submit",e=>{
        e.preventDefault();
        const form=e.target;
        const payload = {user_id:opts.account,version:gov.demo_access.accounts[opts.account].version,
          unit:form.querySelector("#unit").value,group:form.querySelector("#group").value,
          denied:Array.from(form.querySelectorAll("input[name=permission]:not(:checked)"),el=>el.value)};
        UI.confirmDialog("Lưu phân quyền","Áp dụng thay đổi ngay cho tài khoản thử nghiệm này?",async()=>{
          try {await API.post("/api/v2/demo/access",payload); UI.showToast("Đã cập nhật quyền","success"); show({tab:"iam"});}
          catch(err){UI.showToast(err.message,"error");}
        },"Xác nhận");
      });
      const resetBtn = container.querySelector("#btnResetDemo");
      if (resetBtn) resetBtn.addEventListener("click", function () {
        UI.confirmDialog("Xác nhận đặt lại dữ liệu Demo", "Khôi phục toàn bộ dữ liệu demo về trạng thái ban đầu?", async function () {
          try { await API.post("/api/v2/demo/reset", { confirmed: true }); UI.showToast("Đã đặt lại dữ liệu demo", "success"); renderConfigCenter(container, state, navigate, { tab: subTab }); }
          catch (err) { UI.showToast(err.message, "error"); }
        }, "Đặt lại ngay");
      });

      // Tab 0: Operations Runtime actions
      const opsSlaBtn = container.querySelector("#btnOpsSlaCheck");
      if (opsSlaBtn) opsSlaBtn.addEventListener("click", async function () {
        try {
          const r = await API.post("/api/v2/operations/sla-check", {});
          UI.showToast(`Kiểm tra SLA hoàn tất: chuyển cấp ${r.escalated_count} sự cố quá hạn`, "info");
          renderConfigCenter(container, state, navigate, { tab: "ops" });
        } catch (err) { UI.showToast(err.message, "error"); }
      });
      const opsDigBtn = container.querySelector("#btnOpsDigestDaily");
      if (opsDigBtn) opsDigBtn.addEventListener("click", async function () {
        try {
          const r = await API.post("/api/v2/operations/digest", { period_type: "daily" });
          UI.showToast(`Đã tạo Digest ngày (${(r.digests || []).length} Tier, aggregate-only)`, "success");
          renderConfigCenter(container, state, navigate, { tab: "ops" });
        } catch (err) { UI.showToast(err.message, "error"); }
      });

      // Tab 1: OM actions
      const checks = container.querySelectorAll("[data-om-check]");
      const feedback = container.querySelector("#omTestOutput");
      const formCard = container.querySelector("#cfgOmUrl")?.closest("section");
      if (formCard && !canManage) formCard.querySelectorAll("input,select").forEach(el => { el.disabled = true; });
      let dirty = false;
      if (formCard && canManage) formCard.addEventListener("input", () => {
        dirty = true;
        checks.forEach(el => { el.disabled = true; });
        feedback.textContent = "Lưu thay đổi trước khi kiểm tra.";
      });
      checks.forEach(btn => btn.addEventListener("click", async () => {
        checks.forEach(el => { el.disabled = true; });
        feedback.textContent = "Đang kiểm tra…";
        try {
          const r = await API.post("/api/v2/config/openmetadata/" + btn.dataset.omCheck, {});
          if (dirty) return;
          const label = {preflight:"Cấu hình ngoại tuyến", version:"Phiên bản máy chủ", preview:"Kết quả đọc thử"}[r.mode];
          const c = r.counts;
          const messages = [r.error, ...(r.errors || []), ...(r.warnings || [])].filter(Boolean);
          feedback.innerHTML = `<div class="stack-sm">
            <div class="row-wrap">${UI.statusBadge(r.ok ? "PASS" : "WARN", label + (r.ok ? " · Đạt" : " · Cần kiểm tra"))}
            <span class="small">Cấu hình v${UI.esc(r.config_version)} ${r.om_version ? " · OpenMetadata " + UI.esc(r.om_version) : " · Chưa xác minh kết nối"}</span></div>
            ${r.compatibility === "SUPPORTED_WITH_WARNINGS" ? '<div class="small">Cần kiểm chứng thêm hợp đồng REST của phiên bản này.</div>' : ""}
            ${messages.map(msg => `<div class="small">${UI.esc(msg)}</div>`).join("")}
            ${c ? `<strong>${UI.esc(r.schema)} · ${UI.esc(r.tables)} bảng · ${UI.esc(r.columns)} cột · ${UI.esc(r.missing_owner)} bảng thiếu chủ sở hữu</strong>
              <div class="small muted">Toàn danh mục theo quyền bot · ${[["users","người dùng"],["teams","nhóm"],["roles","vai trò"],["domains","miền"],["database_services","dịch vụ CSDL"]].map(([key, text]) => UI.esc(c[key] ?? "—") + " " + text).join(" · ")}</div>` : ""}
          </div>`;
        } catch (err) { if (!dirty) feedback.textContent = err.message; }
        finally { checks.forEach(el => { el.disabled = dirty; }); }
      }));
      const syncOmBtn = container.querySelector("#btnSyncOm");
      if (syncOmBtn) syncOmBtn.addEventListener("click", () => UI.confirmDialog("Đồng bộ danh mục đang chạy", "Cập nhật metadata của hệ thống theo phạm vi máy chủ?", async function () {
        try {
          const r = await API.post("/api/v2/openmetadata/sync", { force: true, incremental: false });
          UI.showToast(r.warning || "Đã đồng bộ OpenMetadata thành công", r.warning ? "warn" : "success");
          renderConfigCenter(container, state, navigate, { tab: "om" });
        } catch (err) { UI.showToast(err.message, "warn"); }
      }, "Đồng bộ"));
      const saveOmBtn = container.querySelector("#btnSaveOmCfg");
      if (saveOmBtn) saveOmBtn.addEventListener("click", async function () {
        try {
          await API.post("/api/v2/config/sections/openmetadata_connection", {
            reason: "Sửa từ trang quản trị",
            value: {
              base_url: container.querySelector("#cfgOmUrl").value,
              public_url: container.querySelector("#cfgOmPublic").value,
              om_version: container.querySelector("#cfgOmVer").value,
              token_env: container.querySelector("#cfgOmTokEnv").value,
              oidc_secret_env: container.querySelector("#cfgOidcSecEnv").value,
              oidc_issuer: container.querySelector("#cfgOidcIss").value,
              oidc_audience: container.querySelector("#cfgOidcAud").value,
              sync_interval_s: Number(container.querySelector("#cfgOmSyncIv").value || 300),
              cache_ttl_s: Number(container.querySelector("#cfgOmTtl").value || 60),
              open_incident_from_tests: container.querySelector("#cfgOmTests").checked,
              incremental_sync: secs.openmetadata_connection.value.incremental_sync ?? true,
              max_retries: Number(container.querySelector("#cfgRetries").value),
              pilot_schema: container.querySelector("#cfgPilot").value,
              auth_provider: container.querySelector("#cfgAuth").value,
              oidc_jwks_uri: container.querySelector("#cfgJwks").value,
              credential_rotation_max_days: container.querySelector("#cfgRotation").valueAsNumber,
            },
          });
          UI.showToast("Đã lưu cấu hình OpenMetadata", "success");
          renderConfigCenter(container, state, navigate, { tab: "om" });
        } catch (err) { container.querySelector("#omCfgError").textContent = err.message; }
      });

      if (bindExtra) bindExtra(container);
      container.querySelector("#assetFilter")?.addEventListener("input", ev => {
        const q = ev.target.value.trim().toLowerCase();
        container.querySelectorAll("tr[data-find]").forEach(tr => tr.classList.toggle("is-hidden", !tr.dataset.find.includes(q)));
      });
      const live = container.querySelector("#detExample");
      if (live) {
        const draw = () => { live.innerHTML = detectorExample(Number(container.querySelector("#detMadZ").value), Number(container.querySelector("#detMinN").value), Number(container.querySelector("#detConsec").value)); };
        ["#detMadZ", "#detMinN", "#detConsec"].forEach(id => container.querySelector(id).addEventListener("input", draw));
        draw();
      }

      // Tab 5: Detector params
      const goTplBtn = container.querySelector("#btnGoTemplates");
      if (goTplBtn) goTplBtn.addEventListener("click", function () { navigate("monitor_config", { tab: "catalog" }); });
      const saveDetBtn = container.querySelector("#btnSaveDet");
      if (saveDetBtn) saveDetBtn.addEventListener("click", async function () {
        try {
          await API.post("/api/v2/config/sections/detector_parameters", {
            reason: "Sửa từ trang quản trị",
            value: {
              ...secs.detector_parameters.value, // giữ các tham số máy chủ chưa dùng (cusum_k, cusum_h, eta_slack_warn_min)
              mad_z_thresh: Number(container.querySelector("#detMadZ").value),
              psi_warn: Number(container.querySelector("#detPsiW").value),
              psi_fail: Number(container.querySelector("#detPsiF").value),
              min_sample_size: Number(container.querySelector("#detMinN").value),
              consecutive_n_default: Number(container.querySelector("#detConsec").value),
              forecast_horizon: Number(container.querySelector("#detFcHorizon").value),
              forecast_min_points: Number(container.querySelector("#detFcMin").value),
              forecast_consistency: Number(container.querySelector("#detFcCons").value) / 100,
            },
          });
          UI.showToast("Đã lưu độ nhạy. Áp dụng từ lần đo kế tiếp.", "success");
          renderConfigCenter(container, state, navigate, { tab: "detector" });
        } catch (err) { container.querySelector("#detError").textContent = err.message; }
      });

      const saveSlaBtn = container.querySelector("#btnSaveSla");
      if (saveSlaBtn) saveSlaBtn.addEventListener("click", async function () {
        const value = { ...secs.tier_sla.value };
        for (const n of [1, 2, 3, 4]) value["tier_" + n] = { ...value["tier_" + n], sla_minutes: Number(container.querySelector("#slaMin" + n).value), escalation_team: container.querySelector("#slaTeam" + n).value };
        try {
          await API.post("/api/v2/config/sections/tier_sla", { reason: "Sửa từ trang quản trị", value });
          UI.showToast("Đã lưu thời hạn. Áp dụng cho sự cố mở từ bây giờ.", "success");
          renderConfigCenter(container, state, navigate, { tab: "detector" });
        } catch (err) { container.querySelector("#slaError").textContent = UI.plain(err.message); }
      });

      // Tab 6: Scheduler
      const runSchBtn = container.querySelector("#btnRunSchedNow");
      if (runSchBtn) runSchBtn.addEventListener("click", async function () {
        try {
          const r = await API.post("/api/v2/scheduler/run", { force_rerun: true });
          UI.showToast(r.executed_count ? `Đã đo ${r.executed_count} giám sát. Kết quả ở bảng Các lượt đo gần nhất.` : "Không có giám sát nào đang bật để đo.", r.executed_count ? "success" : "warn");
          renderConfigCenter(container, state, navigate, { tab: "scheduler" });
        } catch (err) { UI.showToast(err.message, "error"); }
      });
      const saveSchBtn = container.querySelector("#btnSaveSched");
      if (saveSchBtn) saveSchBtn.addEventListener("click", async function () {
        const curSc = (secs.scheduler_and_maintenance && secs.scheduler_and_maintenance.value) || {};
        try {
          await API.post("/api/v2/config/sections/scheduler_and_maintenance", {
            reason: "Sửa từ trang quản trị",
            value: {
              ...curSc,
              interval_seconds: Number(container.querySelector("#schInterval").value || 300),
              max_concurrent_monitors: Number(container.querySelector("#schConc").value || 2),
              default_cadence: container.querySelector("#schCadence").value || "D-1",
            },
          });
          UI.showToast("Đã lưu lịch chạy. Áp dụng từ lượt kế tiếp.", "success");
          renderConfigCenter(container, state, navigate, { tab: "scheduler" });
        } catch (err) { container.querySelector("#schError").textContent = err.message; }
      });

      // Tab 7: DLQ Replay & AI Gateway
      container.querySelectorAll("[data-replay-dlq]").forEach(function (b) {
        b.addEventListener("click", function () {
          const did = b.dataset.replayDlq;
          UI.confirmDialog("Gửi lại thông báo?", `Thông báo ${did} sẽ được gửi lại ở lượt kế tiếp.`, async function () {
            try {
              await API.post(`/api/v2/outbox/${encodeURIComponent(did)}/replay`, { extra_attempts: 2 });
              UI.showToast("Đã xếp hàng gửi lại. Tin được gửi ở lượt kế tiếp.", "success");
              renderConfigCenter(container, state, navigate, { tab: "notify" });
            } catch (err) { UI.showToast(err.message, "error"); }
          }, "Gửi lại");
        });
      });
      const testAiBtn = container.querySelector("#btnTestAiGw");
      if (testAiBtn) testAiBtn.addEventListener("click", async function () {
        try {
          const r = await API.post("/api/v2/config/ai-gateway/test", {});
          container.querySelector("#aiGwTestOutput").innerHTML = r.ok
            ? `<div class="badge badge-pass">${UI.esc(r.message)}</div>`
            : `<div class="badge badge-fail">${UI.esc(r.error)}</div>`;
        } catch (err) { UI.showToast(err.message, "error"); }
      });
      const saveAiBtn = container.querySelector("#btnSaveAiGw");
      if (saveAiBtn) saveAiBtn.addEventListener("click", async function () {
        try {
          await API.post("/api/v2/config/sections/ai_gateway", {
            reason: "Sửa từ trang quản trị",
            value: {
              gateway_url: container.querySelector("#cfgAiUrl").value,
              token_env: "DQ_AI_GATEWAY_TOKEN",
              allowed_hosts: container.querySelector("#cfgAiHosts").value,
              timeout_s: Number(container.querySelector("#cfgAiTo").value || 5),
              fallback_enabled: false, read_only: true, block_pii_and_raw_rows: true,
            },
          });
          UI.showToast("Đã lưu AI Gateway", "success");
          renderConfigCenter(container, state, navigate, { tab: "ai_gateway" });
        } catch (err) { container.querySelector("#aiGwError").textContent = err.message; }
      });

      const notifyForm = container.querySelector("#notifyForm");
      if (notifyForm) {
        if (!canManage) notifyForm.querySelectorAll("input,select").forEach(el => { el.disabled = true; });
        const nq = id => notifyForm.querySelector(id);
        const saveNotify = async () => {
          try {
            await API.post("/api/v2/config/sections/notification_escalation", { reason: "Sửa từ trang quản trị", value: {
              ...secs.notification_escalation.value, dry_run: !nq("#ntLive").checked, primary_channel: nq("#ntPrimary").value, fallback_channel: nq("#ntFallback").value,
              escalation_minutes: Number(nq("#ntEsc").value), max_attempts: Number(nq("#ntMax").value), backoff_seconds: Number(nq("#ntBackoff").value),
            } });
            UI.showToast("Đã lưu cấu hình thông báo", "success");
            show({ tab: "notify" });
          } catch (err) { UI.fieldErrors(notifyForm, { _: err.message }); }
        };
        notifyForm.addEventListener("submit", ev => {
          ev.preventDefault();
          const cur = secs.notification_escalation.value;
          if (nq("#ntLive").checked && (cur.dry_run || (nq("#ntPrimary").value === "openmetadata" && cur.primary_channel !== "openmetadata"))) UI.confirmDialog("Bắt đầu gửi thật?", nq("#ntPrimary").value === "openmetadata" ? "Từ lượt kế tiếp, Early Warning ghi test case và kết quả vào OpenMetadata, cảnh báo ở đó gửi tới người nhận thật." : "Từ lượt kế tiếp, cảnh báo sẽ được gửi ra ngoài hệ thống tới người nhận thật.", saveNotify, "Gửi thật");
          else saveNotify();
        });
        const syncOm = () => {
          const om = nq("#ntPrimary").value === "openmetadata";
          nq("#ntOmNote").classList.toggle("hidden", !om);
          nq("#btnNotifyTest")?.classList.toggle("hidden", om); // gửi thử nằm trong màn hình cảnh báo của OpenMetadata
        };
        nq("#ntPrimary").addEventListener("change", syncOm);
        syncOm();
        nq("#btnNotifyTest")?.addEventListener("click", async () => {
          const ch = nq("#ntPrimary");
          const modal = UI.openModal("Gửi thử: " + ch.selectedOptions[0].textContent.split(" · ")[0], '<p role="status">Đang gửi…</p>', '<button type="button" class="btn" data-close-modal>Đóng</button>');
          try {
            const r = await API.post("/api/v2/config/notifications/test", { channel: ch.value });
            if (modal.isConnected) modal.querySelector(".modal-body").innerHTML = `<div class="stack-sm"><div>${UI.statusBadge(r.sent ? "PASS" : "FAIL", r.sent ? "Đã gửi" : "Chưa gửi được")}</div><p>${UI.esc(r.cause || "Kiểm tra kênh nhận để chắc chắn tin đã tới.")}</p>${r.technical_detail ? `<details><summary class="small">Chi tiết kỹ thuật</summary><pre class="mono xs probe-detail">${UI.esc(r.technical_detail)}</pre></details>` : ""}</div>`;
          } catch (err) { if (modal.isConnected) modal.querySelector(".modal-body").innerHTML = `<div class="inline-error" role="alert">${UI.esc(err.message)}</div>`; }
        });
      }

      const omBox = container.querySelector("#omAlertsBody");
      if (omBox) {
        const load = async () => {
          let d;
          try { d = await API.get("/api/v2/config/om-alerts"); } catch (err) { omBox.innerHTML = `<div class="inline-error" role="alert">${UI.esc(err.message)}</div>`; return; }
          const live = d.alerts.filter(a => a.enabled && a.on_failed);
          const link = d.manage_url ? `<a href="${UI.esc(d.manage_url)}" target="_blank" rel="noopener noreferrer">Mở trong OpenMetadata</a>` : 'Để có liên kết tới OpenMetadata, điền Địa chỉ mở trên trình duyệt ở Quản trị > OpenMetadata.';
          omBox.innerHTML = `<div class="stack-sm">
            ${d.error ? `<div class="inline-error" role="alert">${UI.esc(d.error)}</div>` : ""}
            ${d.missing.length ? `<div class="inline-error" role="alert">Tài khoản đồng bộ còn thiếu quyền: ${UI.esc(d.missing.join("; "))}.</div>` : ""}
            ${!d.error && !live.length ? '<p class="small">Chưa có cảnh báo nào đang bật cho test case Failed, nên kết quả ghi sang sẽ không tới ai.</p>' : ""}
            ${d.alerts.length ? `<div class="table-wrap"><table class="data-table"><thead><tr><th scope="col">Tên</th><th scope="col">Phạm vi</th><th scope="col">Người nhận</th><th scope="col">Trạng thái</th></tr></thead>
              <tbody>${d.alerts.map(a => `<tr><td>${UI.esc(a.title)}</td><td>${UI.esc(a.scope.join(", ") || "Mọi bảng")}</td><td>${UI.esc(a.to.join("; ") || "Chưa có")}</td><td>${UI.statusBadge(!a.enabled ? "NONE" : a.on_failed ? "PASS" : "WARN", !a.enabled ? "Đang tắt" : a.on_failed ? "Đang bật" : "Không báo khi Failed")}</td></tr>`).join("")}</tbody></table></div>` : ""}
            <p class="small muted">Cảnh báo áp dụng cho cả test case OpenMetadata tự chạy. Sửa, tắt, gửi thử và gửi tới địa chỉ riêng làm trong OpenMetadata. ${link}</p></div>`;
          const btn = container.querySelector("#btnAddOmAlert");
          btn.disabled = false;
          btn.onclick = () => {
            const opts = o => Object.entries(o).map(([k, t]) => `<option value="${UI.esc(k)}">${UI.esc(t)}</option>`).join("");
            const modal = UI.openModal("Thêm cảnh báo", `<form id="omAlertForm" class="stack-sm" novalidate>
              <div class="form-group"><label for="oaTitle">Tên</label><input class="input" id="oaTitle" maxlength="100" value="Lỗi chất lượng dữ liệu"><div class="inline-error" data-err="title" role="alert"></div></div>
              <div class="form-group"><label for="oaDomain">Miền</label><select class="select" id="oaDomain"><option value="">Mọi miền</option>${d.domains.map(x => `<option>${UI.esc(x)}</option>`).join("")}</select><div class="inline-error" data-err="domain" role="alert"></div></div>
              <div class="form-group"><label for="oaTo">Người nhận</label><select class="select" id="oaTo">${opts(d.recipients)}</select></div>
              <div class="form-group"><label for="oaCh">Kênh</label><select class="select" id="oaCh">${opts(d.channels)}</select><p class="small muted">Email dùng máy chủ thư của OpenMetadata. Kênh chat dùng địa chỉ khai báo trong hồ sơ người dùng hoặc nhóm ở OpenMetadata.</p></div>
              <div class="inline-error" data-err="_" role="alert"></div></form>`, '<button type="button" class="btn" data-close-modal>Hủy</button><button type="submit" form="omAlertForm" class="btn btn-primary">Tạo trong OpenMetadata</button>');
            const form = modal.querySelector("form");
            form.addEventListener("submit", async ev => {
              ev.preventDefault();
              const go = modal.querySelector('[type="submit"]');
              go.disabled = true;
              try {
                await API.post("/api/v2/config/om-alerts", { title: form.oaTitle.value, domain: form.oaDomain.value, to: form.oaTo.value, channel: form.oaCh.value });
                UI.closeModal();
                UI.showToast("Đã tạo cảnh báo trong OpenMetadata", "success");
                load();
              } catch (err) { UI.fieldErrors(form, { [err.payload?.field || "_"]: err.message }); go.disabled = false; }
            });
          };
        };
        load();
      }

      if (subTab === "agents" && canManage) {
        const list = secs.remediation_agents.value.agents;
        const saveAgents = async (next, msg) => {
          await API.post("/api/v2/config/sections/remediation_agents", { reason: msg, value: { agents: next } });
          UI.closeModal();
          UI.showToast(msg, "success");
          show({ tab: "agents" });
        };
        const edit = i => {
          const cur = i == null ? { agent_id: "", name: "", instructions: "", enabled: true, allowed_tools: [], allowed_writes: ["create_plan"] } : list[i];
          const modal = UI.openModal(i == null ? "Thêm agent" : "Sửa " + cur.name, agentForm(cur, cc.agent_options, i == null), '<button type="button" class="btn" data-close-modal>Hủy</button><button type="submit" form="agentForm" class="btn btn-primary">Lưu</button>');
          const form = modal.querySelector("#agentForm");
          form.addEventListener("submit", async ev => {
            ev.preventDefault();
            const picked = n => Array.from(form.querySelectorAll(`[name="${n}"]:checked`), el => el.value);
            const a = { agent_id: i == null ? form.querySelector("#agId").value.trim() : cur.agent_id, name: form.querySelector("#agName").value.trim(), instructions: form.querySelector("#agIns").value.trim(),
              enabled: form.querySelector('[name="enabled"]').checked, allowed_tools: picked("tools"), allowed_writes: picked("writes") };
            try { await saveAgents(i == null ? [...list, a] : list.map((x, k) => k === i ? a : x), (i == null ? "Đã thêm agent " : "Đã sửa agent ") + a.name); }
            catch (err) { UI.fieldErrors(form, { _: err.message }); }
          });
        };
        container.querySelector("#btnNewAgent").addEventListener("click", () => edit(null));
        container.querySelectorAll("[data-agent-edit]").forEach(b => b.addEventListener("click", () => edit(Number(b.dataset.agentEdit))));
        container.querySelectorAll("[data-agent-del]").forEach(b => b.addEventListener("click", () => {
          const i = Number(b.dataset.agentDel);
          UI.confirmDialog("Xóa agent?", `${list[i].name} sẽ không còn dùng được. Các đề nghị ghi đang chờ của agent này cũng không ghi được nữa.`, async () => {
            try { await saveAgents(list.filter((_, k) => k !== i), "Đã xóa agent " + list[i].name); } catch (err) { UI.showToast(err.message, "error"); }
          }, "Xóa");
        }));
      }

      // Tab 8: Config Rollback
      const personal = container.querySelector("#wizPersonalAI");
      if (personal) personal.addEventListener("click", function () { navigate("personal_ai_settings"); });
      container.querySelectorAll("[data-wiz-tab]").forEach(function (btn) {
        btn.addEventListener("click", function () { renderConfigCenter(container, state, navigate, {tab: btn.dataset.wizTab}); });
      });
      container.querySelectorAll("[data-wiz-run]").forEach(function (b) {
        b.addEventListener("click", async function () {
          const stepNo = Number(b.dataset.wizRun);
          const origTxt = b.textContent;
          b.disabled = true;
          b.textContent = "Đang kiểm tra...";
          const banner = container.querySelector("#wizStatusBanner");
          try {
            const payload = {};
            if (stepNo === 3) {
              payload.conn_id = container.querySelector("#wizSource").value;
              if (!payload.conn_id) throw new Error("Chọn kết nối nguồn trước khi kiểm tra.");
            }
            const res = await API.post(`/api/v2/setup-wizard/step/${stepNo}`, payload);
            UI.showToast(`Bước ${stepNo} đã đạt.`, "success");
            if (banner) {
              banner.innerHTML = `<div class="badge badge-pass">Bước ${UI.esc(stepNo)} hoàn tất (${UI.esc(res.wizard && res.wizard.completed_count)}/${UI.esc(res.wizard && res.wizard.total_steps)})</div>`;
            }
            renderConfigCenter(container, state, navigate, { tab: "wizard" });
          } catch (err) {
            UI.showToast(`Bước ${stepNo} chưa đạt: ${err.message}`, "error");
            if (banner) {
              banner.innerHTML = `<div class="badge badge-fail">Lỗi bước ${UI.esc(stepNo)}: ${UI.esc(err.message)} — Nhấn "Thử lại" sau khi khắc phục.</div>`;
            }
            b.disabled = false;
            b.textContent = "Thử lại";
          }
        });
      });

      container.querySelectorAll("[data-cfg-rb]").forEach(function (b) {
        b.addEventListener("click", function () {
          const hid = b.dataset.cfgRb;
          const sec = b.dataset.cfgSec;
          UI.confirmDialog("Khôi phục cấu hình?", `${SECTION_VI[sec] || sec} trở về như trước thay đổi #${hid}.`, async function () {
            try {
              await API.post(`/api/v2/config/history/${hid}/rollback`, { reason: `Rollback từ giao diện Quản trị hệ thống (#${hid})` });
              UI.showToast("Đã khôi phục cấu hình cũ. Áp dụng ngay.", "success");
              renderConfigCenter(container, state, navigate, { tab: "audit" });
            } catch (err) { UI.showToast(err.message, "error"); }
          }, "Khôi phục ngay");
        });
      });
    } catch (err) {
      container.innerHTML = UI.errorState(err.message);
    }
  }

  global.ConfigCenterView = { render: renderConfigCenter };
})(window);
