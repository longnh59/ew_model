/* SP-07 (Agent 6): Trung Tâm Cấu Hình & Quản Trị Hệ Thống (12 Phân Hệ + Lịch Sử & Rollback)
 * Tuân thủ AGENTS.md R-08..R-13: chỉ dùng UI.esc(), data-*, zero inline style=, zero onclick=,
 * không hiển thị JSON thô cho người vận hành, mọi thao tác ghi đều có xác nhận và kiểm tra quyền backend.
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
    configure_monitor:"Chỉnh giám sát",activate_monitor:"Bật giám sát",manage_exceptions:"Quản lý ngoại lệ",
    view_audit:"Xem nhật ký",confirm_tier:"Xác nhận mức ưu tiên",manage_sync:"Đồng bộ",manage_governance:"Quản lý cấu hình",
    reset_demo:"Đặt lại dữ liệu thử nghiệm",view_kpi_reports:"Xem báo cáo"
  };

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
      })) : UI.emptyState("Chưa có ánh xạ đơn vị","Phạm vi miền dữ liệu được quản lý riêng.");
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
      }))+`<h3>Ánh xạ từ OpenMetadata</h3>`+table(["Vai trò nguồn","Vai trò hệ thống"],Object.entries(map).map(([k,v])=>[E(k),role(v)]));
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
        return [name(u),a?E(access.units[a.unit]+" / "+a.group):E((u.teams||[]).join(", ")||"—"),role(u.role),u.active?"Hoạt động":"Đã ngừng",
          a && u.active && !["NoAccess","Administrator"].includes(u.role)?`<button class="btn btn-sm" data-account="${E(u.user_id)}">${a.denied.length?"Đã giới hạn":"Phân quyền"}</button>`:"Theo nguồn"];
      }));
    }
    return `<section class="card stack-md">${nav}<p class="small muted">${access?"Bản thử nghiệm · Đơn vị và nhóm chuyên môn dùng để sắp xếp tài khoản. Miền dữ liệu và vai trò do OpenMetadata cấp.":"Danh mục chỉ đọc · Thay đổi thành viên và vai trò tại OpenMetadata."}</p>${body}</section>`;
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

      const omGovTabs = ["org_tree","om_users","om_roles","om_policies","why_access"];
      const isOmGov = omGovTabs.includes(subTab);
      const accessPage = ["iam","units","groups","roles"].includes(subTab);
      const tabs = [["ops","Vận hành"],["om","OpenMetadata & OIDC"],["iam","Phân quyền"],["org_tree","Tổ chức OM"],["audit","Nhật ký"]];
      const more = [["wizard","Thiết lập ban đầu"],["db","Nguồn dữ liệu"],["assets","Miền và chủ sở hữu"],["detector","Phát hiện và thời hạn"],["scheduler","Lịch chạy và bảo trì"],["notify","Thông báo và cổng AI"]];
      let omOrgData = null;
      if (isOmGov) {
        omOrgData = await API.get("/api/v2/governance/org");
      }

      let body = "";
      if (isOmGov && omOrgData) {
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
          <span class="xs muted">Chính sách: <span class="mono">${UI.esc(omOrgData.policy_version || "sp21-v1")}</span> · Nguồn: ${UI.esc(omOrgData.source_mode || "DEMO_CONTRACT_READY")}</span>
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
                    <td class="mono xs">${UI.esc((u.team_ids || []).join(", ") || "—")}</td>
                    <td class="xs">${UI.esc(rbs || "NoAccess")}</td>
                    <td>${UI.statusBadge(u.active ? "PASS" : "FAIL", u.active ? "Hoạt động" : "Ngừng hoạt động")}</td>
                  </tr>`;
                }).join("")}</tbody>
              </table></div>`;
        } else if (subTab === "om_roles") {
          inner = `<div class="table-wrap"><table class="data-table">
            <thead><tr><th scope="col">Vai trò OpenMetadata</th><th scope="col">Ánh xạ EW (Tạm thời)</th><th scope="col">Trạng thái chính sách</th><th scope="col">Quyền thao tác</th></tr></thead>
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
                  <h2 class="card-title">Trình hướng dẫn cấu hình ban đầu (10 bước · Backend thật)</h2>
                  <p class="xs muted">Hoàn tất từng bước theo thứ tự: kết nối OpenMetadata, đồng bộ quyền, CSDL nguồn, mẫu monitor, SLA, chạy thử SHADOW và cổng kích hoạt.</p>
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
              <div class="row-wrap">${[["om","OpenMetadata"],["iam","Phân quyền"],["db","Thêm nguồn"],["notify","Cổng AI tổ chức"]].map(function (x) { return `<button type="button" class="btn btn-sm" data-wiz-tab="${x[0]}">${x[1]}</button>`; }).join("")}</div>
              <div id="wizStatusBanner" class="stack-sm" role="status"></div>
              <div class="table-wrap">
                <table class="data-table">
                  <thead>
                    <tr>
                      <th scope="col">Bước</th>
                      <th scope="col">Trạng thái</th>
                      <th scope="col">Tóm tắt kiểm tra backend</th>
                      <th scope="col">Thao tác</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${wSteps.map(function (st) {
                      const badgeType = st.status === "COMPLETED" ? "PASS" : (st.status === "ERROR" ? "FAIL" : (st.ready ? "PASS" : "WARN"));
                      const badgeTxt = st.status === "COMPLETED" ? "ĐÃ XÁC NHẬN" : (st.status === "ERROR" ? "LỖI — THỬ LẠI" : (st.ready ? "SẴN SÀNG" : "CHỜ THIẾT LẬP"));
                      return `<tr>
                        <td><strong>${UI.esc(st.title)}</strong><div class="xs muted mono">${UI.esc(st.code)}</div></td>
                        <td>${UI.statusBadge(badgeType, badgeTxt)}</td>
                        <td>
                          <div>${UI.esc(st.summary || "")}</div>
                          ${st.last_error ? `<div class="xs badge badge-fail">${UI.esc(st.last_error)}</div>` : ""}
                        </td>
                        <td>
                          <button type="button" class="btn btn-sm btn-primary" data-wiz-run="${UI.esc(st.step)}">
                            ${st.status === "ERROR" ? "Thử lại" : "Kiểm tra &amp; Lưu"}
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
        const leases = ops.active_leases || [];
        const skipped = ops.skipped_monitors || [];
        const errs = ops.scheduler_errors || [];
        const disc = ops.disconnected_sources || [];
        const sysInfo = ops.system_info || state.systemInfo || {};
        body = `
          <div class="stack-md">
            <section class="card stack-sm" id="systemInfoCard">
              <div class="card-header">
                <h2 class="card-title">Thông tin hệ thống &amp; Phiên bản triển khai</h2>
                ${UI.statusBadge(sysInfo.runtime_mode === "PROD" ? "PASS" : (sysInfo.runtime_mode === "DEV" ? "WARN" : "INFO"), sysInfo.runtime_mode || "DEMO")}
              </div>
              <div class="grid-4">
                <div class="kv-row"><span>Phiên bản</span><strong class="mono">${UI.esc(sysInfo.app_version || "SP-18.1")}</strong></div>
                <div class="kv-row"><span>Chế độ vận hành</span><strong>${UI.esc(sysInfo.runtime_mode || "DEMO")}</strong></div>
                <div class="kv-row"><span>Git Branch</span><strong class="mono xs">${UI.esc(sysInfo.git_branch || "unknown")}</strong></div>
                <div class="kv-row"><span>Commit SHA</span><strong class="mono xs" title="${UI.esc(sysInfo.git_sha || "unknown")}">${UI.esc(sysInfo.git_short_sha || "unknown")}</strong></div>
              </div>
              <p class="xs muted">Giao diện vận hành chính thức duy nhất: <strong>OpenMetadata-First Operator Workspace</strong>. Giao diện <code>live_lab</code> cũ đã ngừng phát triển và chỉ giữ lại phục vụ nghiên cứu &amp; regression test.</p>
            </section>
            <section class="card stack-sm">
              <div class="card-header">
                <h2 class="card-title">Trạng thái vận hành liên tục &amp; Phụ thuộc hệ thống (${UI.esc(ops.timezone || "Asia/Ho_Chi_Minh")})</h2>
                <div class="row-wrap">
                  ${UI.statusBadge(rdy.ready ? "PASS" : "FAIL", rdy.ready ? "READY (/readyz)" : "NOT READY")}
                  ${canRunSched ? '<button type="button" class="btn btn-sm btn-primary" id="btnOpsSlaCheck">Kiểm tra SLA &amp; Chuyển cấp</button>' : ""}
                  <button type="button" class="btn btn-sm" id="btnOpsDigestDaily">Sinh Digest ngày</button>
                </div>
              </div>
              <div class="grid-4">
                <div class="kv-row"><span>Lần chạy gần nhất</span><strong class="xs">${UI.esc(ops.last_run_at || "Chưa chạy")}</strong></div>
                <div class="kv-row"><span>Lần chạy tiếp theo</span><strong class="xs">${UI.esc(ops.next_run_at || "—")}</strong></div>
                <div class="kv-row"><span>Kỳ đã đánh giá</span><strong class="mono">${UI.esc(ops.last_evaluated_period || "—")}</strong></div>
                <div class="kv-row"><span>Watermark / Độ trễ</span><strong class="xs">${UI.esc(ops.current_watermark || "—")} (${ops.data_lag_minutes != null ? UI.esc(ops.data_lag_minutes + " phút") : "—"})</strong></div>
              </div>
              <div class="grid-3">
                <div class="kv-row"><span>Storage (${UI.esc(stg.backend || "sqlite")})</span>${UI.statusBadge(stg.ok ? "PASS" : "FAIL", stg.production_safe ? "PostgreSQL Production" : "SQLite Local/Demo")}</div>
                <div class="kv-row"><span>OpenMetadata Catalog</span>${UI.statusBadge(omDep.connected ? "PASS" : "WARN", omDep.connected ? ("REST v" + omDep.version) : "Chế độ Demo cục bộ")}</div>
                <div class="kv-row"><span>LLM Gateway</span>${UI.statusBadge(llmDep.configured ? "PASS" : "WARN", llmDep.mode || "NOT_CONFIGURED")}</div>
              </div>
              <div class="row-wrap">
                <span class="badge badge-info">Outbox: ${UI.esc(ob.total || 0)}</span>
                <span class="badge badge-pass">Đã gửi: ${UI.esc(ob.delivered || 0)}</span>
                <span class="badge badge-fail">DLQ: ${UI.esc(ob.dead_letter || 0)}</span>
                <span class="badge badge-warn">Retry đang chờ: ${retries.length}</span>
                <span class="badge badge-fail">Nguồn mất kết nối: ${disc.length}</span>
                <span class="badge badge-unknown">Monitor bỏ qua: ${skipped.length}</span>
              </div>
            </section>
            <div class="grid-2">
              <section class="card stack-sm">
                <h2 class="card-title">Worker Heartbeat &amp; Distributed Leases (${hbs.length} worker · ${leases.length} lease)</h2>
                ${!hbs.length ? UI.emptyState("Chưa ghi nhận worker heartbeat", "Chạy chu kỳ Scheduler để ghi nhận heartbeat & lease.") : `
                <div class="table-wrap"><table class="data-table">
                  <thead><tr><th>Worker</th><th>Vai trò</th><th>Trạng thái</th><th>Đã xử lý</th><th>Heartbeat</th></tr></thead>
                  <tbody>${hbs.map(function (w) {
                    return `<tr><td class="mono xs">${UI.esc(w.worker_id)}</td><td>${UI.esc(w.role)}</td><td>${UI.statusBadge(w.status === "ALIVE" || w.status === "IDLE" ? "PASS" : "WARN", w.status)}</td><td class="tabular">${UI.esc(w.processed_count)}</td><td class="xs muted">${UI.esc(w.last_heartbeat_at)}</td></tr>`;
                  }).join("")}</tbody>
                </table></div>`}
              </section>
              <section class="card stack-sm">
                <h2 class="card-title">Hàng đợi Retry &amp; Lỗi thu thập (${retries.length} retry · ${errs.length} lỗi)</h2>
                ${!retries.length && !errs.length ? UI.emptyState("Không có lỗi thu thập hoặc retry đang chờ", "") : `
                <div class="table-wrap"><table class="data-table">
                  <thead><tr><th>Monitor</th><th>Kỳ</th><th>Trạng thái</th><th>Lần thử / Kế tiếp</th></tr></thead>
                  <tbody>
                    ${retries.map(function (r) {
                      return `<tr><td class="mono xs">${UI.esc(r.monitor_id)}</td><td class="mono xs">${UI.esc(r.observed_for)}</td><td>${UI.statusBadge("WARN", r.last_status)}</td><td class="xs">${r.attempt_count}/${r.max_retries} · ${UI.esc(r.next_retry_at)}</td></tr>`;
                    }).join("")}
                    ${errs.slice(0, 6).map(function (e) {
                      return `<tr><td class="mono xs">${UI.esc(e.monitor_id)}</td><td class="mono xs">${UI.esc(e.observed_for)}</td><td>${UI.statusBadge("FAIL", e.status)}</td><td class="xs muted">${UI.esc(e.detail)}</td></tr>`;
                    }).join("")}
                  </tbody>
                </table></div>`}
              </section>
            </div>
            <section class="card stack-sm">
              <h2 class="card-title">Monitor bị bỏ qua &amp; Lý do (${skipped.length})</h2>
              ${!skipped.length ? UI.emptyState("Không có monitor bị bỏ qua gần đây", "") : `
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th>Monitor</th><th>Kỳ</th><th>Trạng thái</th><th>Lý do</th></tr></thead>
                <tbody>${skipped.slice(0, 8).map(function (s) {
                  return `<tr><td class="mono xs">${UI.esc(s.monitor_id)}</td><td class="mono xs">${UI.esc(s.observed_for)}</td><td>${UI.statusBadge("UNKNOWN", s.status)}</td><td class="small">${UI.esc(s.reason)}</td></tr>`;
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
                ${UI.statusBadge(rt.connected ? "PASS" : "WARN", rt.connected ? "Đã đồng bộ REST" : (rt.rest_enabled ? "Chưa đồng bộ" : "Demo ngoại tuyến"))}
              </div>
              <div class="grid-3">
                <div class="kv-row"><span>Phiên bản đã đọc</span><strong>${UI.esc(rt.observed_version || "Chưa xác minh")}</strong></div>
                <div class="kv-row"><span>Lần đồng bộ gần nhất</span><strong>${rt.last_synced_at ? UI.esc(new Date(rt.last_synced_at * 1000).toLocaleString("vi-VN")) : "Chưa có"}</strong></div>
                <div class="kv-row"><span>Pipeline / Dashboard</span><strong class="tabular">${UI.esc(rt.pipelines_count)} / ${UI.esc(rt.dashboards_count)}</strong></div>
              </div>
              ${canManage ? `
                <p class="small muted">Các bước dưới đây dùng cấu hình đã lưu. Kiểm tra ngoại tuyến không gọi mạng. Đồng bộ thử chỉ đếm metadata của schema đã chọn, không đổi quyền hay ghi lên OpenMetadata.</p>
                <div class="row-wrap">
                  <button type="button" class="btn" id="btnOmPreflight" data-om-check="preflight">1. Kiểm tra ngoại tuyến</button>
                  <button type="button" class="btn" id="btnTestOm" data-om-check="test">2. Kiểm tra phiên bản</button>
                  <button type="button" class="btn btn-primary" id="btnOmPreview" data-om-check="preview">3. Đồng bộ thử</button>
                </div>
                <div id="omTestOutput" role="status" aria-live="polite"></div>` : ""}
              ${rt.can_sync && rt.rest_enabled ? '<div class="row-wrap"><button type="button" class="btn btn-sm" id="btnSyncOm">Đồng bộ tăng dần vào hệ thống</button><span class="xs muted">Dùng catalog đang chạy, không giới hạn theo schema thử.</span></div>' : ""}
            </section>
            <section class="card stack-sm">
              <div class="card-header">
                <h2 class="card-title">Cấu hình thử nghiệm · REST v1 và OIDC</h2>
                <span class="badge badge-info">v${UI.esc(secs.openmetadata_connection ? secs.openmetadata_connection.version : 1)}</span>
              </div>
              <div class="grid-2">
                <div class="form-group"><label for="cfgOmUrl">Địa chỉ OpenMetadata (OM_BASE_URL)</label><input class="input" id="cfgOmUrl" value="${UI.esc(valOrEmpty(om.base_url))}" placeholder="https://openmetadata.internal.example"></div>
                <div class="form-group"><label for="cfgOmVer">Phiên bản OpenMetadata</label><input class="input" id="cfgOmVer" value="${UI.esc(valOrEmpty(om.om_version || "1.5.0"))}"></div>
                <div class="form-group"><label for="cfgOmTokEnv">Tham chiếu khóa bot trên máy chủ</label>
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
                <div class="form-group"><label for="cfgOmSyncIv">Chu kỳ đồng bộ (giây, 30..86400)</label><input class="input" type="number" id="cfgOmSyncIv" value="${UI.esc(om.sync_interval_s || 300)}"></div>
                <div class="form-group"><label for="cfgOmTtl">Thời gian Cache TTL (giây, 0..3600)</label><input class="input" type="number" id="cfgOmTtl" value="${UI.esc(om.cache_ttl_s ?? 60)}"></div>
              </div>
              <p class="small muted">URL phải khớp OM_BASE_URL của máy chủ. Không dán mật khẩu hoặc token. Lưu cấu hình không thay thế cơ chế đăng nhập hoặc catalog đang chạy.</p>
              <div class="form-group"><label for="cfgOmReason">Lý do thay đổi (bắt buộc lưu kiểm toán)</label><input class="input" id="cfgOmReason" placeholder="Ví dụ: Cập nhật địa chỉ OpenMetadata DEV"></div>
              ${canManage ? '<div class="row-wrap"><button type="button" class="btn btn-primary" id="btnSaveOmCfg">Lưu cấu hình OpenMetadata</button></div>' : '<span class="badge badge-unknown">Chế độ chỉ đọc</span>'}
            </section>
          </div>`;
      } else if (accessPage) {
        body = accessView(gov,secs,subTab,opts?.account);
      } else if (subTab === "assets") {
        const list = cc.assets_ownership || [];
        body = `
          <section class="card stack-sm">
            <div class="card-header">
              <h2 class="card-title">Danh mục Domain, Tài sản &amp; Trạng thái Chủ sở hữu (${list.length} tài sản)</h2>
              <span class="badge badge-info">Bản sao chỉ đọc từ OpenMetadata (R-27)</span>
            </div>
            <div class="table-wrap"><table class="data-table">
              <thead><tr><th scope="col">Tài sản (FQN)</th><th scope="col">Domain</th><th scope="col">Tier</th><th scope="col">Chủ sở hữu</th><th scope="col">Đội phụ trách</th><th scope="col">Tình trạng Owner</th></tr></thead>
              <tbody>${list.map(function (a) {
                const st = a.owner_status === "MISSING_OWNER" ? "FAIL" : (a.owner_status === "INACTIVE_OWNER_ONLY" ? "WARN" : "PASS");
                return `<tr>
                  <td class="mono xs">${UI.esc(a.fqn)}</td>
                  <td>${UI.esc(a.domain)}</td>
                  <td class="tabular">Tier ${UI.esc(a.tier)}</td>
                  <td class="mono xs">${UI.esc((a.owners || []).join(", ") || "Chưa gán")}</td>
                  <td class="mono xs">${UI.esc(a.team_id || "—")}</td>
                  <td>${UI.statusBadge(st, a.owner_status)}</td>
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
                <h2 class="card-title">Tham số Detector thống kê &amp; Danh mục ${UI.esc(cc.templates_count || 32)} Mẫu Monitor</h2>
                <button type="button" class="btn btn-sm" id="btnGoTemplates">Xem mẫu giám sát &rarr;</button>
              </div>
              <div class="grid-4">
                <div class="form-group"><label for="detMadZ">Ngưỡng MAD z-score (1.5..10)</label><input class="input" type="number" step="0.1" id="detMadZ" value="${UI.esc(det.mad_z_thresh || 3.5)}"></div>
                <div class="form-group"><label for="detCusumK">CUSUM k (0.1..5)</label><input class="input" type="number" step="0.1" id="detCusumK" value="${UI.esc(det.cusum_k || 0.5)}"></div>
                <div class="form-group"><label for="detCusumH">CUSUM h (1..20)</label><input class="input" type="number" step="0.5" id="detCusumH" value="${UI.esc(det.cusum_h || 5.0)}"></div>
                <div class="form-group"><label for="detMinN">Cỡ mẫu tối thiểu (5..10000)</label><input class="input" type="number" id="detMinN" value="${UI.esc(det.min_sample_size || 30)}"></div>
                <div class="form-group"><label for="detPsiW">PSI Cảnh báo (0.05..0.5)</label><input class="input" type="number" step="0.01" id="detPsiW" value="${UI.esc(det.psi_warn || 0.15)}"></div>
                <div class="form-group"><label for="detPsiF">PSI Lỗi (&gt; PSI Cảnh báo)</label><input class="input" type="number" step="0.01" id="detPsiF" value="${UI.esc(det.psi_fail || 0.25)}"></div>
                <div class="form-group"><label for="detEtaSlack">Biên cảnh báo ETA (phút)</label><input class="input" type="number" id="detEtaSlack" value="${UI.esc(det.eta_slack_warn_min || 15)}"></div>
                <div class="form-group"><label for="detConsec">Số kỳ liên tiếp mặc định</label><input class="input" type="number" id="detConsec" value="${UI.esc(det.consecutive_n_default || 1)}"></div>
              </div>
              <div class="form-group"><label for="detReason">Lý do điều chỉnh tham số</label><input class="input" id="detReason" placeholder="Ví dụ: Giảm độ nhạy MAD cho bảng khối lượng nhỏ"></div>
              ${canManage ? '<div class="row-wrap"><button type="button" class="btn btn-primary" id="btnSaveDet">Lưu tham số Detector</button></div>' : ""}
            </section>
            <section class="card stack-sm">
              <div class="card-header"><h2 class="card-title">Chính sách Phân tầng Tier &amp; SLA</h2></div>
              <p class="xs muted">${UI.esc(sla.policy_note || "")}</p>
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Tier</th><th scope="col">SLA phát hiện (phút)</th><th scope="col">Hạn tiếp nhận (phút)</th><th scope="col">Hạn xử lý xong (phút)</th><th scope="col">Đội chuyển cấp</th></tr></thead>
                <tbody>${["tier_1", "tier_2", "tier_3", "tier_4"].map(function (tk) {
                  const t = sla[tk] || {};
                  return `<tr><td><strong>${UI.esc(tk.toUpperCase())}</strong></td><td class="tabular">${UI.esc(t.sla_minutes)}</td><td class="tabular">${UI.esc(t.ack_minutes)}</td><td class="tabular">${UI.esc(t.resolve_minutes)}</td><td class="mono xs">${UI.esc(t.escalation_team)}</td></tr>`;
                }).join("")}</tbody>
              </table></div>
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
                <h2 class="card-title">Bộ lập lịch thu thập &amp; Phát hiện tự động (Monitoring Scheduler)</h2>
                ${canRunSched ? '<button type="button" class="btn btn-sm btn-primary" id="btnRunSchedNow">Chạy chu kỳ thu thập ngay</button>' : ""}
              </div>
              <div class="grid-3">
                <div class="form-group"><label for="schInterval">Chu kỳ chạy (giây, 10..86400)</label><input class="input" type="number" id="schInterval" value="${UI.esc(scCfg.interval_seconds || 300)}"></div>
                <div class="form-group"><label for="schConc">Monitor chạy đồng thời (1..16)</label><input class="input" type="number" id="schConc" value="${UI.esc(scCfg.max_concurrent_monitors || 2)}"></div>
                <div class="form-group"><label for="schCadence">Lịch nghiệp vụ mặc định (F-75)</label>
                  <select class="select" id="schCadence">
                    ${["D-1", "D0", "hourly", "daily", "weekly", "monthly"].map(function (c) { return `<option value="${c}" ${(scCfg.default_cadence || "D-1") === c ? "selected" : ""}>${c}</option>`; }).join("")}
                  </select>
                </div>
              </div>
              <div class="form-group"><label for="schReason">Lý do cập nhật lịch chạy</label><input class="input" id="schReason" placeholder="Ví dụ: Điều chỉnh chu kỳ thu thập định kỳ"></div>
              ${canManage ? '<div class="row-wrap"><button type="button" class="btn btn-sm" id="btnSaveSched">Lưu lịch chạy</button></div>' : ""}
            </section>
            <section class="card stack-sm">
              <h2 class="card-title">Cửa sổ bảo trì đang cấu hình (${mws.length})</h2>
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Mã</th><th scope="col">Nội dung</th><th scope="col">Phạm vi</th><th scope="col">Thời gian</th><th scope="col">Trạng thái</th></tr></thead>
                <tbody>${mws.map(function (w) {
                  return `<tr><td class="mono">${UI.esc(w.id)}</td><td>${UI.esc(w.title)}</td><td class="mono xs">${UI.esc(w.asset_fqn || w.domain)}</td><td class="xs">${UI.esc(w.start_at)} &rarr; ${UI.esc(w.end_at)}</td><td>${UI.statusBadge(w.active ? "MAINTENANCE" : "DISABLED", w.active ? "Đang bật" : "Đã tắt")}</td></tr>`;
                }).join("")}</tbody>
              </table></div>
            </section>
            <section class="card stack-sm">
              <h2 class="card-title">Lịch sử thực thi Scheduler gần nhất (${runs.length})</h2>
              ${!runs.length ? UI.emptyState("Chưa có lượt chạy Scheduler nào", "Bấm 'Chạy chu kỳ thu thập ngay' để kiểm chứng luồng Collector -> Engine -> Incident.") : `
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Run ID</th><th scope="col">Monitor</th><th scope="col">Kích hoạt</th><th scope="col">Kỳ dữ liệu</th><th scope="col">Kết quả</th><th scope="col">Sự cố sinh ra</th><th scope="col">Thời điểm</th></tr></thead>
                <tbody>${runs.map(function (r) {
                  return `<tr><td class="mono xs">${UI.esc(r.run_id)}</td><td class="mono">${UI.esc(r.monitor_id)}</td><td>${UI.esc(r.trigger_type)}</td><td class="mono xs">${UI.esc(r.observed_for)}</td><td>${UI.statusBadge(r.status.indexOf("PASS") >= 0 ? "PASS" : (r.status.indexOf("SHADOW") >= 0 ? "SHADOW" : "WARN"), r.status)}</td><td class="mono xs">${UI.esc(r.incident_id || "—")}</td><td class="xs muted">${UI.esc(r.started_at)}</td></tr>`;
                }).join("")}</tbody>
              </table></div>`}
            </section>
          </div>`;
      } else if (subTab === "notify") {
        const nf = (secs.notification_escalation && secs.notification_escalation.value) || {};
        const ai = (secs.ai_gateway && secs.ai_gateway.value) || {};
        const prov = gov.provenance_summary || { breakdown: [], total: 0 };
        body = `
          <div class="stack-md">
            <section class="card stack-sm">
              <div class="card-header">
                <h2 class="card-title">Thông báo, Chuyển cấp &amp; Hàng đợi Outbox / DLQ</h2>
                <span class="badge badge-info">${nf.dry_run ? "Chế độ Dry-Run an toàn (Q-58)" : "Gửi kênh cấu hình"}</span>
              </div>
              <div class="row-wrap">
                <span class="xs muted">Nguồn sự cố thực tế từ DB (${UI.esc(prov.total)}):</span>
                ${(prov.breakdown || []).map(function (b) { return `<span class="badge badge-info">${UI.esc(b.provenance)}: ${UI.esc(b.total)}</span>`; }).join("")}
              </div>
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Delivery ID</th><th scope="col">Sự cố</th><th scope="col">Kênh</th><th scope="col">Số lần thử</th><th scope="col">Trạng thái</th><th scope="col">Lỗi gần nhất</th><th scope="col">Thao tác</th></tr></thead>
                <tbody>${(gov.outbox_deliveries || []).map(function (o) {
                  const canReplay = (o.state === "DEAD_LETTER" || o.state === "FAILED");
                  return `<tr><td class="mono">${UI.esc(o.delivery_id)}</td><td class="mono">${UI.esc(o.incident_id)}</td><td>${UI.esc(o.active_channel)}</td><td class="tabular">${o.attempt_count}/${o.max_attempts}</td><td>${UI.statusBadge(o.state)}</td><td class="xs muted">${UI.esc(o.last_error || "—")}</td><td>${canReplay ? `<button type="button" class="btn btn-sm" data-replay-dlq="${UI.esc(o.delivery_id)}">Gửi lại DLQ</button>` : "—"}</td></tr>`;
                }).join("")}</tbody>
              </table></div>
            </section>
            <section class="card stack-sm">
              <div class="card-header">
                <h2 class="card-title">Cấu hình AI Gateway nội bộ (Chỉ đọc · Chặn PII/Raw Row · Chọn kết nối rõ ràng)</h2>
                ${canManage ? '<button type="button" class="btn btn-sm" id="btnTestAiGw">Kiểm tra cấu hình AI</button>' : ""}
              </div>
              <div class="grid-3">
                <div class="form-group"><label for="cfgAiUrl">URL AI Gateway nội bộ (để trống = chưa cấu hình)</label><input class="input" id="cfgAiUrl" value="${UI.esc(valOrEmpty(ai.gateway_url))}" placeholder="https://ai-gw.internal.example/v1/diagnose"></div>
                <div class="form-group"><label for="cfgAiHosts">Allowlist Host (phân tách bằng dấu phẩy)</label><input class="input mono" id="cfgAiHosts" value="${UI.esc(valOrEmpty(ai.allowed_hosts))}" placeholder="ai-gw.internal.example"></div>
                <div class="form-group"><label for="cfgAiTo">Timeout (giây, 1..60)</label><input class="input" type="number" id="cfgAiTo" value="${UI.esc(ai.timeout_s || 5)}"></div>
              </div>
              <div class="form-group"><label for="cfgAiReason">Lý do thay đổi AI Gateway</label><input class="input" id="cfgAiReason" placeholder="Ví dụ: Cập nhật timeout AI Gateway nội bộ"></div>
              ${canManage ? '<div class="row-wrap"><button type="button" class="btn btn-primary" id="btnSaveAiGw">Lưu cấu hình AI Gateway</button></div>' : ""}
              <div id="aiGwTestOutput"></div>
            </section>
          </div>`;
      } else {
        const hist = cc.history || [];
        body = `
          <div class="stack-md">
            <section class="card stack-sm">
              <div class="card-header"><h2 class="card-title">Lịch sử thay đổi cấu hình &amp; Khôi phục (Rollback — ${hist.length} bản ghi)</h2></div>
              ${!hist.length ? UI.emptyState("Chưa có thay đổi cấu hình nào được ghi nhận", "Mọi thay đổi trên Trung tâm Cấu hình sẽ được lưu phiên bản để hỗ trợ Rollback.") : `
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">#</th><th scope="col">Phân hệ</th><th scope="col">Phiên bản</th><th scope="col">Người sửa</th><th scope="col">Lý do</th><th scope="col">Thời điểm</th><th scope="col">Khôi phục</th></tr></thead>
                <tbody>${hist.map(function (h) {
                  return `<tr><td class="tabular">${h.history_id}</td><td class="mono">${UI.esc(h.section)}</td><td class="tabular">v${h.version}</td><td>${UI.esc(h.actor_id)}</td><td class="small">${UI.esc(h.reason)}</td><td class="xs muted">${UI.esc(h.recorded_at)}</td><td>${canManage ? `<button type="button" class="btn btn-sm btn-danger" data-cfg-rb="${h.history_id}" data-cfg-sec="${UI.esc(h.section)}">Khôi phục</button>` : "—"}</td></tr>`;
                }).join("")}</tbody>
              </table></div>`}
            </section>
            <section class="card stack-sm">
              <div class="card-header"><h2 class="card-title">Nhật ký kiểm toán toàn hệ thống (Audit Log — ${(gov.audit_log || []).length} bản ghi)</h2></div>
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Thời điểm</th><th scope="col">Người thực hiện</th><th scope="col">Hành động</th><th scope="col">Đối tượng</th><th scope="col">Trước &rarr; Sau</th><th scope="col">Chi tiết</th></tr></thead>
                <tbody>${(gov.audit_log || []).map(function (a) {
                  return `<tr><td class="xs muted">${UI.esc(a.recorded_at)}</td><td>${UI.esc(a.actor_id)}<div class="xs muted">${UI.esc(a.actor_role)}</div></td><td class="mono xs">${UI.esc(a.action)}</td><td class="mono xs">${UI.esc(a.target_id)}</td><td class="xs">${UI.esc(a.before_state || "—")} &rarr; ${UI.esc(a.after_state || "—")}</td><td class="small">${UI.esc(a.detail)}</td></tr>`;
                }).join("")}</tbody>
              </table></div>
            </section>
          </div>`;
      }

      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>Quản trị hệ thống</h1>
            <p class="page-subtitle">Kết nối danh mục, phân quyền và theo dõi vận hành.</p>
          </div>
          ${subTab==="wizard" && gov.can_reset_demo ? '<button type="button" class="btn btn-danger" id="btnResetDemo">Đặt lại dữ liệu Demo</button>' : ""}
        </div>
        <div class="tabs" role="tablist">
          ${tabs.map(function (t) { return `<button type="button" role="tab" class="tab-btn ${(accessPage?"iam":(isOmGov?"org_tree":subTab)) === t[0] ? "active" : ""}" data-gov-tab="${t[0]}">${UI.esc(t[1])}</button>`; }).join("")}
          <select class="select" id="moreSettings" aria-label="Cấu hình khác"><option value="">Cấu hình khác…</option>${more.map(([k,v])=>`<option value="${k}" ${k===subTab?"selected":""}>${UI.esc(v)}</option>`).join("")}</select>
        </div>
        ${body}
      `;

      // Bindings
      container.querySelectorAll("[data-gov-tab]").forEach(function (b) {
        b.addEventListener("click", function () { renderConfigCenter(container, state, navigate, { tab: b.dataset.govTab }); });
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
            ${res.asset_metadata_redacted ? `<div class="xs badge badge-warn">Thông tin tài sản đã bị ẩn để tránh rò rỉ siêu dữ liệu ngoài quyền xem.</div>` : ""}
            <div class="xs muted">Chế độ xác minh: ${UI.esc(res.verification_mode)} · Chính sách: <span class="mono">${UI.esc(res.policy_version)}</span></div>
          </div>`;
        } catch (err) {
          outEl.innerHTML = UI.errorState(err.message);
        }
      });
      container.querySelector("#moreSettings").addEventListener("change",e=>{if(e.target.value) show({tab:e.target.value});});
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
          const r = await API.post("/api/v2/openmetadata/sync", { force: true, incremental: true });
          UI.showToast("Đã đồng bộ OpenMetadata thành công", "success");
          renderConfigCenter(container, state, navigate, { tab: "om" });
        } catch (err) { UI.showToast(err.message, "warn"); }
      }, "Đồng bộ"));
      const saveOmBtn = container.querySelector("#btnSaveOmCfg");
      if (saveOmBtn) saveOmBtn.addEventListener("click", function () {
        const reason = (container.querySelector("#cfgOmReason").value || "").trim();
        if (!reason) { container.querySelector("#cfgOmReason").focus(); UI.showToast("Nhập lý do thay đổi.", "warn"); return; }
        UI.confirmDialog("Xác nhận lưu cấu hình OpenMetadata", "Cập nhật thông số kết nối OpenMetadata và ghi lịch sử phiên bản?", async function () {
          try {
            await API.post("/api/v2/config/sections/openmetadata_connection", {
              reason: reason,
              value: {
                base_url: container.querySelector("#cfgOmUrl").value,
                om_version: container.querySelector("#cfgOmVer").value,
                token_env: container.querySelector("#cfgOmTokEnv").value,
                oidc_secret_env: container.querySelector("#cfgOidcSecEnv").value,
                oidc_issuer: container.querySelector("#cfgOidcIss").value,
                oidc_audience: container.querySelector("#cfgOidcAud").value,
                sync_interval_s: Number(container.querySelector("#cfgOmSyncIv").value || 300),
                cache_ttl_s: Number(container.querySelector("#cfgOmTtl").value || 60),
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
          } catch (err) { UI.showToast(err.message, "error"); }
        }, "Lưu cấu hình");
      });

      // Tab 5: Detector params
      const goTplBtn = container.querySelector("#btnGoTemplates");
      if (goTplBtn) goTplBtn.addEventListener("click", function () { navigate("monitor_config", { tab: "catalog" }); });
      const saveDetBtn = container.querySelector("#btnSaveDet");
      if (saveDetBtn) saveDetBtn.addEventListener("click", function () {
        const reason = (container.querySelector("#detReason").value || "").trim() || "Điều chỉnh tham số Detector";
        UI.confirmDialog("Lưu tham số phát hiện", "Áp dụng tham số thống kê mới cho các chu kỳ phát hiện tiếp theo?", async function () {
          try {
            await API.post("/api/v2/config/sections/detector_parameters", {
              reason: reason,
              value: {
                mad_z_thresh: Number(container.querySelector("#detMadZ").value),
                cusum_k: Number(container.querySelector("#detCusumK").value),
                cusum_h: Number(container.querySelector("#detCusumH").value),
                psi_warn: Number(container.querySelector("#detPsiW").value),
                psi_fail: Number(container.querySelector("#detPsiF").value),
                eta_slack_warn_min: Number(container.querySelector("#detEtaSlack").value),
                min_sample_size: Number(container.querySelector("#detMinN").value),
                consecutive_n_default: Number(container.querySelector("#detConsec").value),
              },
            });
            UI.showToast("Đã lưu tham số Detector và ghi lịch sử", "success");
            renderConfigCenter(container, state, navigate, { tab: "detector" });
          } catch (err) { UI.showToast(err.message, "error"); }
        }, "Lưu tham số");
      });

      // Tab 6: Scheduler
      const runSchBtn = container.querySelector("#btnRunSchedNow");
      if (runSchBtn) runSchBtn.addEventListener("click", async function () {
        try {
          const r = await API.post("/api/v2/scheduler/run", { force_rerun: true });
          UI.showToast(`Hoàn tất chu kỳ Scheduler: đã chạy ${r.executed_count} monitor`, "success");
          renderConfigCenter(container, state, navigate, { tab: "scheduler" });
        } catch (err) { UI.showToast(err.message, "error"); }
      });
      const saveSchBtn = container.querySelector("#btnSaveSched");
      if (saveSchBtn) saveSchBtn.addEventListener("click", function () {
        const curSc = (secs.scheduler_and_maintenance && secs.scheduler_and_maintenance.value) || {};
        const reason = (container.querySelector("#schReason").value || "").trim() || "Cập nhật cấu hình Scheduler";
        UI.confirmDialog("Lưu lịch chạy", "Cập nhật chu kỳ và giới hạn đồng thời của Scheduler?", async function () {
          try {
            await API.post("/api/v2/config/sections/scheduler_and_maintenance", {
              reason: reason,
              value: {
                ...curSc,
                interval_seconds: Number(container.querySelector("#schInterval").value || 300),
                max_concurrent_monitors: Number(container.querySelector("#schConc").value || 2),
                default_cadence: container.querySelector("#schCadence").value || "D-1",
              },
            });
            UI.showToast("Đã lưu cấu hình Scheduler", "success");
            renderConfigCenter(container, state, navigate, { tab: "scheduler" });
          } catch (err) { UI.showToast(err.message, "error"); }
        }, "Lưu lịch chạy");
      });

      // Tab 7: DLQ Replay & AI Gateway
      container.querySelectorAll("[data-replay-dlq]").forEach(function (b) {
        b.addEventListener("click", function () {
          const did = b.dataset.replayDlq;
          UI.confirmDialog("Xác nhận gửi lại DLQ", `Đưa bản ghi ${did} quay lại hàng đợi QUEUED?`, async function () {
            try {
              await API.post(`/api/v2/outbox/${encodeURIComponent(did)}/replay`, { extra_attempts: 2 });
              UI.showToast(`Đã đưa ${did} trở lại QUEUED`, "success");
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
      if (saveAiBtn) saveAiBtn.addEventListener("click", function () {
        const reason = (container.querySelector("#cfgAiReason").value || "").trim() || "Cập nhật cấu hình AI Gateway";
        UI.confirmDialog("Xác nhận lưu cấu hình AI Gateway", "Áp dụng cấu hình AI Gateway chỉ đọc mới?", async function () {
          try {
            await API.post("/api/v2/config/sections/ai_gateway", {
              reason: reason,
              value: {
                gateway_url: container.querySelector("#cfgAiUrl").value,
                token_env: "DQ_AI_GATEWAY_TOKEN",
                allowed_hosts: container.querySelector("#cfgAiHosts").value,
                timeout_s: Number(container.querySelector("#cfgAiTo").value || 5),
                fallback_enabled: false, read_only: true, block_pii_and_raw_rows: true,
              },
            });
            UI.showToast("Đã lưu cấu hình AI Gateway", "success");
            renderConfigCenter(container, state, navigate, { tab: "notify" });
          } catch (err) { UI.showToast(err.message, "error"); }
        }, "Lưu AI Gateway");
      });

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
            UI.showToast(`Bước ${stepNo}: Đã xác nhận thành công`, "success");
            if (banner) {
              banner.innerHTML = `<div class="badge badge-pass">Bước ${UI.esc(stepNo)} hoàn tất (${UI.esc(res.wizard && res.wizard.completed_count)}/${UI.esc(res.wizard && res.wizard.total_steps)})</div>`;
            }
            renderConfigCenter(container, state, navigate, { tab: "wizard" });
          } catch (err) {
            UI.showToast(`Bước ${stepNo} lỗi: ${err.message}`, "error");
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
          UI.confirmDialog("Xác nhận khôi phục cấu hình", `Khôi phục phân hệ '${sec}' về trạng thái trước lịch sử #${hid}?`, async function () {
            try {
              await API.post(`/api/v2/config/history/${hid}/rollback`, { reason: `Rollback từ giao diện Quản trị hệ thống (#${hid})` });
              UI.showToast(`Đã khôi phục cấu hình '${sec}'`, "success");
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
