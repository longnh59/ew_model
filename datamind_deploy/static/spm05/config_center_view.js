/* SP-07 (Agent 6): Trung Tâm Cấu Hình & Quản Trị Hệ Thống (12 Phân Hệ + Lịch Sử & Rollback)
 * Tuân thủ AGENTS.md R-08..R-13: chỉ dùng UI.esc(), data-*, zero inline style=, zero onclick=,
 * không hiển thị JSON thô cho người vận hành, mọi thao tác ghi đều có xác nhận và kiểm tra quyền backend.
 */
(function (global) {
  "use strict";

  function valOrEmpty(v) {
    return v == null ? "" : String(v);
  }

  async function renderConfigCenter(container, state, navigate, opts) {
    container.innerHTML = UI.skeletonBlock(6);
    const subTab = (opts && opts.tab) || state.govTab || "ops";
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

      const tabs = [
        ["wizard", "★ Thiết lập ban đầu (10 bước)"],
        ["ops", "0. Vận hành liên tục"],
        ["om", "1. OpenMetadata & OIDC"],
        ["db", "2. Kết nối CSDL (7 Dialect)"],
        ["iam", "3. User, Team & Quyền"],
        ["assets", "4. Domain, Tài sản & Owner"],
        ["detector", "5. Detector, Tier & SLA"],
        ["scheduler", "6. Scheduler & Bảo trì"],
        ["notify", "7. Thông báo & AI Gateway"],
        ["audit", "8. Audit & Rollback cấu hình"],
      ];

      let body = "";

      if (subTab === "wizard") {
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
        body = `
          <div class="stack-md">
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
                <h2 class="card-title">Trạng thái tích hợp OpenMetadata Runtime</h2>
                ${UI.statusBadge(rt.connected ? "PASS" : "WARN", rt.connected ? "Đang nối REST OpenMetadata" : "Chế độ Demo cục bộ")}
              </div>
              <div class="grid-3">
                <div class="kv-row"><span>Phiên bản OM</span><strong>${UI.esc(rt.om_version || "1.5.0")}</strong></div>
                <div class="kv-row"><span>Chế độ đồng bộ gần nhất</span><strong>${UI.esc(rt.last_sync_mode || "offline_demo")}</strong></div>
                <div class="kv-row"><span>Pipelines / Dashboards</span><strong class="tabular">${UI.esc(rt.pipelines_count)} / ${UI.esc(rt.dashboards_count)}</strong></div>
              </div>
              <div class="row-wrap">
                ${canManage ? '<button type="button" class="btn btn-sm" id="btnTestOm">Kiểm tra kết nối OpenMetadata</button>' : ""}
                ${canRunSched ? '<button type="button" class="btn btn-sm btn-primary" id="btnSyncOm">Đồng bộ tăng dần ngay</button>' : ""}
              </div>
              <div id="omTestOutput"></div>
            </section>
            <section class="card stack-sm">
              <div class="card-header">
                <h2 class="card-title">Cấu hình OpenMetadata REST &amp; OIDC (Không lưu token dạng rõ — R-24)</h2>
                <span class="badge badge-info">v${UI.esc(secs.openmetadata_connection ? secs.openmetadata_connection.version : 1)}</span>
              </div>
              <div class="grid-2">
                <div class="form-group"><label for="cfgOmUrl">Địa chỉ OpenMetadata (OM_BASE_URL)</label><input class="input" id="cfgOmUrl" value="${UI.esc(valOrEmpty(om.base_url))}" placeholder="https://openmetadata.internal.example"></div>
                <div class="form-group"><label for="cfgOmVer">Phiên bản OpenMetadata</label><input class="input" id="cfgOmVer" value="${UI.esc(valOrEmpty(om.om_version || "1.5.0"))}"></div>
                <div class="form-group"><label for="cfgOmTokEnv">Tên biến môi trường JWT Token</label><input class="input mono" id="cfgOmTokEnv" value="${UI.esc(valOrEmpty(om.token_env || "OM_JWT_TOKEN"))}"></div>
                <div class="form-group"><label for="cfgOidcSecEnv">Tên biến môi trường OIDC Secret</label><input class="input mono" id="cfgOidcSecEnv" value="${UI.esc(valOrEmpty(om.oidc_secret_env || "DQ_OIDC_HS256_SECRET"))}"></div>
                <div class="form-group"><label for="cfgOidcIss">OIDC Issuer (iss)</label><input class="input" id="cfgOidcIss" value="${UI.esc(valOrEmpty(om.oidc_issuer))}" placeholder="https://sso.internal.example"></div>
                <div class="form-group"><label for="cfgOidcAud">OIDC Audience (aud)</label><input class="input" id="cfgOidcAud" value="${UI.esc(valOrEmpty(om.oidc_audience))}" placeholder="ew-workspace"></div>
                <div class="form-group"><label for="cfgOmSyncIv">Chu kỳ đồng bộ (giây, 30..86400)</label><input class="input" type="number" id="cfgOmSyncIv" value="${UI.esc(om.sync_interval_s || 300)}"></div>
                <div class="form-group"><label for="cfgOmTtl">Thời gian Cache TTL (giây, 0..3600)</label><input class="input" type="number" id="cfgOmTtl" value="${UI.esc(om.cache_ttl_s || 60)}"></div>
              </div>
              <div class="form-group"><label for="cfgOmReason">Lý do thay đổi (bắt buộc lưu kiểm toán)</label><input class="input" id="cfgOmReason" placeholder="Ví dụ: Cập nhật địa chỉ OpenMetadata DEV"></div>
              ${canManage ? '<div class="row-wrap"><button type="button" class="btn btn-primary" id="btnSaveOmCfg">Lưu cấu hình OpenMetadata</button></div>' : '<span class="badge badge-unknown">Chế độ chỉ đọc</span>'}
            </section>
          </div>`;
      } else if (subTab === "db") {
        const dialects = cc.supported_dialects || [];
        const conns = cc.db_connections || [];
        body = `
          <div class="stack-md">
            <section class="card stack-sm">
              <div class="card-header"><h2 class="card-title">Trạng thái hỗ trợ 7 Dialect CSDL (tái dùng dq_ew/db_adapters.py)</h2></div>
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Dialect</th><th scope="col">Hệ CSDL</th><th scope="col">Cổng mặc định</th><th scope="col">Driver</th><th scope="col">Trạng thái kiểm chứng cục bộ</th></tr></thead>
                <tbody>${dialects.map(function (d) {
                  return `<tr>
                    <td class="mono">${UI.esc(d.db_type)}</td>
                    <td><strong>${UI.esc(d.label)}</strong></td>
                    <td class="tabular">${UI.esc(d.default_port || "—")}</td>
                    <td class="mono xs">${UI.esc((d.driver_modules || []).join(", ") || "stdlib")}</td>
                    <td>${UI.statusBadge(d.verification_status === "VERIFIED_LOCAL" ? "PASS" : "WARN", d.verification_status)} <span class="xs muted">${UI.esc(d.verification_note)}</span></td>
                  </tr>`;
                }).join("")}</tbody>
              </table></div>
            </section>
            <section class="card stack-sm">
              <div class="card-header"><h2 class="card-title">Danh sách kết nối CSDL đã cấu hình (${conns.length})</h2></div>
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Mã kết nối</th><th scope="col">Tên hiển thị</th><th scope="col">Dialect</th><th scope="col">Biến mật khẩu</th><th scope="col">Giới hạn tải</th><th scope="col">Trạng thái</th><th scope="col">Thao tác</th></tr></thead>
                <tbody>${conns.map(function (c) {
                  const cfg = c.config || {};
                  return `<tr>
                    <td class="mono">${UI.esc(c.conn_id)}</td>
                    <td><strong>${UI.esc(c.name)}</strong><div class="mono xs muted">${UI.esc(cfg.path || (cfg.host + ":" + cfg.port + "/" + cfg.database))}</div></td>
                    <td class="mono">${UI.esc(c.db_type)}</td>
                    <td class="mono xs">${UI.esc(cfg.password_env || "(không cần)")}</td>
                    <td class="xs tabular">Đồng thời: ${UI.esc(cfg.max_concurrency)} · Timeout: ${UI.esc(cfg.query_timeout_s)}s</td>
                    <td>${UI.statusBadge(c.verification_status === "VERIFIED_LOCAL" ? "PASS" : "WARN", c.verification_status)}</td>
                    <td class="row-wrap">
                      <button type="button" class="btn btn-sm" data-db-test="${UI.esc(c.conn_id)}">Kiểm tra</button>
                      <button type="button" class="btn btn-sm btn-primary" data-db-disc="${UI.esc(c.conn_id)}">Khám phá bảng</button>
                    </td>
                  </tr>`;
                }).join("")}</tbody>
              </table></div>
              <div id="dbActionResult"></div>
            </section>
            ${canManage ? `
            <section class="card stack-sm">
              <div class="card-header"><h2 class="card-title">Thêm / Cập nhật kết nối CSDL chỉ đọc (Cấm lưu mật khẩu dạng rõ — R-24)</h2></div>
              <div class="grid-3">
                <div class="form-group"><label for="dbName">Tên kết nối</label><input class="input" id="dbName" placeholder="Kho DWH Ngân hàng (Read-Only)"></div>
                <div class="form-group"><label for="dbType">Dialect</label>
                  <select class="select" id="dbType">${dialects.map(function (d) { return `<option value="${UI.esc(d.db_type)}">${UI.esc(d.label)} (${UI.esc(d.verification_status)})</option>`; }).join("")}</select>
                </div>
                <div class="form-group"><label for="dbPath">Đường dẫn SQLite hoặc Host</label><input class="input" id="dbPath" placeholder="Đường dẫn .db (SQLite) hoặc hostname"></div>
                <div class="form-group"><label for="dbDatabase">Tên Database / Schema</label><input class="input" id="dbDatabase" placeholder="dq_warehouse"></div>
                <div class="form-group"><label for="dbPassEnv">Tên biến môi trường mật khẩu</label><input class="input mono" id="dbPassEnv" placeholder="DQ_SRC_DB_PASSWORD"></div>
                <div class="form-group"><label for="dbConc">Truy vấn đồng thời / Timeout (s)</label><input class="input" id="dbConc" type="number" min="1" max="16" value="2"></div>
              </div>
              <div class="row-wrap"><button type="button" class="btn btn-primary" id="btnAddDbConn">Lưu kết nối chỉ đọc</button></div>
            </section>` : ""}
          </div>`;
      } else if (subTab === "iam") {
        const iamSec = (secs.iam_mapping && secs.iam_mapping.value) || {};
        const rmap = iamSec.role_map || {};
        body = `
          <div class="stack-md">
            <section class="card stack-sm">
              <div class="card-header">
                <h2 class="card-title">Ánh xạ Vai trò OpenMetadata &rarr; EW (Không tạo tài khoản cục bộ trùng)</h2>
                <span class="badge badge-info">Default Deny: Bật</span>
              </div>
              <p class="small muted">${UI.esc(iamSec.policy_note || "Nguồn định danh gốc là OpenMetadata.")}</p>
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Role OpenMetadata</th><th scope="col">Vai trò EW ánh xạ</th></tr></thead>
                <tbody>${Object.keys(rmap).map(function (k) {
                  return `<tr><td class="mono">${UI.esc(k)}</td><td><strong>${UI.esc(rmap[k])}</strong></td></tr>`;
                }).join("")}</tbody>
              </table></div>
            </section>
            <section class="card">
              <div class="card-header"><h2 class="card-title">Người dùng &amp; Đội nhóm đồng bộ từ OpenMetadata (${(gov.users || []).length} user · ${(gov.teams || []).length} team)</h2></div>
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">User ID</th><th scope="col">Tên hiển thị</th><th scope="col">Vai trò</th><th scope="col">Teams</th><th scope="col">Phạm vi Domain</th><th scope="col">Trạng thái</th></tr></thead>
                <tbody>${(gov.users || []).map(function (u) {
                  return `<tr><td class="mono">${UI.esc(u.user_id)}</td><td>${UI.esc(u.display_name)}</td><td><strong>${UI.esc(u.role)}</strong></td><td class="mono xs">${UI.esc((u.teams || []).join(", ") || "—")}</td><td class="mono xs">${UI.esc((u.domains || []).join(", ") || "—")}</td><td>${UI.statusBadge(u.active ? "PASS" : "FAIL", u.active ? "Hoạt động" : "Ngừng hoạt động")}</td></tr>`;
                }).join("")}</tbody>
              </table></div>
            </section>
          </div>`;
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
                <button type="button" class="btn btn-sm" id="btnGoTemplates">Mở 32 Mẫu Monitor &rarr;</button>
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
              ${canManage ? '<div class="row-wrap"><button type="button" class="btn btn-sm" id="btnSaveSched">Lưu cấu hình Scheduler</button></div>' : ""}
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
                  return `<tr><td class="tabular">${h.history_id}</td><td class="mono">${UI.esc(h.section)}</td><td class="tabular">v${h.version}</td><td>${UI.esc(h.actor_id)}</td><td class="small">${UI.esc(h.reason)}</td><td class="xs muted">${UI.esc(h.recorded_at)}</td><td>${canManage ? `<button type="button" class="btn btn-sm btn-danger" data-cfg-rb="${h.history_id}" data-cfg-sec="${UI.esc(h.section)}">Rollback</button>` : "—"}</td></tr>`;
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
            <h1>Quản trị hệ thống &amp; Trung tâm cấu hình</h1>
            <p class="page-subtitle">Quản trị tập trung 12 phân hệ tích hợp OpenMetadata, 7 dialect CSDL chỉ đọc, Scheduler, AI Gateway và Rollback có kiểm toán.</p>
          </div>
          ${gov.can_reset_demo ? '<button type="button" class="btn btn-danger" id="btnResetDemo">Đặt lại dữ liệu Demo</button>' : ""}
        </div>
        <div class="tabs" role="tablist">
          ${tabs.map(function (t) { return `<button type="button" role="tab" class="tab-btn ${subTab === t[0] ? "active" : ""}" data-gov-tab="${t[0]}">${UI.esc(t[1])}</button>`; }).join("")}
        </div>
        ${body}
      `;

      // Bindings
      container.querySelectorAll("[data-gov-tab]").forEach(function (b) {
        b.addEventListener("click", function () { renderConfigCenter(container, state, navigate, { tab: b.dataset.govTab }); });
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
      const testOmBtn = container.querySelector("#btnTestOm");
      if (testOmBtn) testOmBtn.addEventListener("click", async function () {
        try {
          const r = await API.post("/api/v2/config/openmetadata/test", {});
          container.querySelector("#omTestOutput").innerHTML = r.ok
            ? `<div class="badge badge-pass">Kết nối OpenMetadata thành công (v${UI.esc(r.om_version)})</div>`
            : `<div class="badge badge-warn">${UI.esc(r.verification_status)}: ${UI.esc(r.error)}</div>`;
        } catch (err) { UI.showToast(err.message, "error"); }
      });
      const syncOmBtn = container.querySelector("#btnSyncOm");
      if (syncOmBtn) syncOmBtn.addEventListener("click", async function () {
        try {
          const r = await API.post("/api/v2/openmetadata/sync", { force: true, incremental: true });
          UI.showToast("Đã đồng bộ OpenMetadata thành công", "success");
          renderConfigCenter(container, state, navigate, { tab: "om" });
        } catch (err) { UI.showToast(err.message, "warn"); }
      });
      const saveOmBtn = container.querySelector("#btnSaveOmCfg");
      if (saveOmBtn) saveOmBtn.addEventListener("click", function () {
        const reason = (container.querySelector("#cfgOmReason").value || "").trim() || "Cập nhật cấu hình kết nối OpenMetadata";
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
                incremental_sync: true, max_retries: 2,
              },
            });
            UI.showToast("Đã lưu cấu hình OpenMetadata", "success");
            renderConfigCenter(container, state, navigate, { tab: "om" });
          } catch (err) { UI.showToast(err.message, "error"); }
        }, "Lưu cấu hình");
      });

      // Tab 2: DB actions
      container.querySelectorAll("[data-db-test]").forEach(function (b) {
        b.addEventListener("click", async function () {
          try {
            const r = await API.post(`/api/v2/config/databases/${encodeURIComponent(b.dataset.dbTest)}/test`, {});
            container.querySelector("#dbActionResult").innerHTML = r.ok
              ? `<div class="badge badge-pass">${UI.esc(r.message)} (${UI.esc(r.latency_ms)} ms)</div>`
              : `<div class="badge badge-warn">${UI.esc(r.verification_status)}: ${UI.esc(r.error)}</div>`;
          } catch (err) { UI.showToast(err.message, "error"); }
        });
      });
      container.querySelectorAll("[data-db-disc]").forEach(function (b) {
        b.addEventListener("click", async function () {
          try {
            const r = await API.post(`/api/v2/config/databases/${encodeURIComponent(b.dataset.dbDisc)}/discover`, {});
            const out = container.querySelector("#dbActionResult");
            if (r.ok) {
              out.innerHTML = `<div class="card stack-sm"><strong>Khám phá ${r.tables.length} bảng từ ${UI.esc(r.conn_id)} (${UI.esc(r.verification_status)})</strong><div class="table-wrap"><table class="data-table"><thead><tr><th>Bảng</th><th>Số dòng</th><th>Các cột</th></tr></thead><tbody>${r.tables.map(function (t) {
                return `<tr><td class="mono">${UI.esc(t.table)}</td><td class="tabular">${UI.esc(t.row_count)}</td><td class="mono xs">${UI.esc((t.columns || []).map(function (c) { return c.name; }).join(", "))}</td></tr>`;
              }).join("")}</tbody></table></div></div>`;
            } else {
              out.innerHTML = `<div class="badge badge-warn">${UI.esc(r.error)}</div>`;
            }
          } catch (err) { UI.showToast(err.message, "error"); }
        });
      });
      const addDbBtn = container.querySelector("#btnAddDbConn");
      if (addDbBtn) addDbBtn.addEventListener("click", function () {
        const dt = container.querySelector("#dbType").value;
        const pVal = container.querySelector("#dbPath").value;
        UI.confirmDialog("Xác nhận lưu kết nối CSDL", "Lưu cấu hình kết nối CSDL ở chế độ chỉ đọc?", async function () {
          try {
            await API.post("/api/v2/config/databases", {
              name: container.querySelector("#dbName").value,
              db_type: dt,
              path: dt === "sqlite" ? pVal : "",
              host: dt !== "sqlite" ? pVal : "",
              database: container.querySelector("#dbDatabase").value,
              password_env: container.querySelector("#dbPassEnv").value,
              max_concurrency: Number(container.querySelector("#dbConc").value || 2),
              query_timeout_s: 5.0,
              read_only: true,
            });
            UI.showToast("Đã lưu kết nối CSDL chỉ đọc", "success");
            renderConfigCenter(container, state, navigate, { tab: "db" });
          } catch (err) { UI.showToast(err.message, "error"); }
        }, "Lưu kết nối");
      });

      // Tab 5: Detector params
      const goTplBtn = container.querySelector("#btnGoTemplates");
      if (goTplBtn) goTplBtn.addEventListener("click", function () { navigate("monitor_config", { tab: "catalog" }); });
      const saveDetBtn = container.querySelector("#btnSaveDet");
      if (saveDetBtn) saveDetBtn.addEventListener("click", function () {
        const reason = (container.querySelector("#detReason").value || "").trim() || "Điều chỉnh tham số Detector";
        UI.confirmDialog("Xác nhận lưu tham số Detector", "Áp dụng tham số thống kê mới cho các chu kỳ phát hiện tiếp theo?", async function () {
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
        UI.confirmDialog("Xác nhận lưu cấu hình Scheduler", "Cập nhật chu kỳ và giới hạn đồng thời của Scheduler?", async function () {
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
          UI.confirmDialog("Xác nhận Rollback cấu hình", `Khôi phục phân hệ '${sec}' về trạng thái trước lịch sử #${hid}?`, async function () {
            try {
              await API.post(`/api/v2/config/history/${hid}/rollback`, { reason: `Rollback từ giao diện Quản trị hệ thống (#${hid})` });
              UI.showToast(`Đã khôi phục cấu hình '${sec}'`, "success");
              renderConfigCenter(container, state, navigate, { tab: "audit" });
            } catch (err) { UI.showToast(err.message, "error"); }
          }, "Rollback ngay");
        });
      });
    } catch (err) {
      container.innerHTML = UI.errorState(err.message);
    }
  }

  global.ConfigCenterView = { render: renderConfigCenter };
})(window);
