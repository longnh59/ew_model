/* SP-12A (Agent 2, 3, 4 & 7): Cài đặt cá nhân -> Kết nối AI (Multi-Provider CRUD, 3-Tier Testing, Admin Policy) */
(function (global) {
  "use strict";

  function statusBadgeForVerify(val) {
    if (val === "INFERENCE_VERIFIED") return '<span class="badge badge-pass">INFERENCE_VERIFIED</span>';
    if (val === "CONNECTION_VERIFIED") return '<span class="badge badge-info">CONNECTION_VERIFIED</span>';
    if (val === "CONFIG_VALID") return '<span class="badge badge-warn">CONFIG_VALID</span>';
    if (val === "ERROR" || val === "INVALID") return '<span class="badge badge-fail">' + UI.esc(val) + "</span>";
    return '<span class="badge badge-unknown">' + UI.esc(val || "UNVERIFIED") + "</span>";
  }

  let previewCounter = 0;
  function providerGroup(p) {
    if (p.provider_id === "internal_enterprise_gateway") return "Gateway nội bộ";
    if (p.provider_id === "openai_compatible") return "Tương thích OpenAI";
    return p.is_self_hosted ? "Tự triển khai" : "Đám mây";
  }

  function openConnectionModal(providers, existingConn, onSaved) {
    const isEdit = !!existingConn;
    const supported = providers.filter(function (p) { return p.status === "SUPPORTED"; });
    const initPid = isEdit ? existingConn.provider_id : (supported[0] ? supported[0].provider_id : "openai");
    const findSpec = function (pid) { return providers.find(function (p) { return p.provider_id === pid; }) || supported[0]; };
    const initSpec = findSpec(initPid);

    const modal = UI.openModal(
      isEdit ? "Chỉnh sửa kết nối AI: " + existingConn.name : "Thêm kết nối mô hình AI cá nhân",
      `
        <div class="stack-sm">
          <div class="grid-2">
            <div class="form-group">
              <label for="aiConnName">Tên kết nối (do bạn đặt)</label>
              <input class="input" id="aiConnName" value="${UI.esc(isEdit ? existingConn.name : "")}" placeholder="Ví dụ: Gemini cá nhân / Ollama nội bộ">
            </div>
            <div class="form-group">
              <label for="aiConnProvider">Nhà cung cấp (Provider)</label>
              <select class="select" id="aiConnProvider">
                ${["Đám mây", "Tự triển khai", "Tương thích OpenAI", "Gateway nội bộ"].map(group =>
                  `<optgroup label="${group}">${supported.filter(p => providerGroup(p) === group).map(p =>
                    `<option value="${UI.esc(p.provider_id)}" ${p.provider_id === initPid ? "selected" : ""}>${UI.esc(p.display_name)}</option>`
                  ).join("")}</optgroup>`).join("")}
              </select>
            </div>
          </div>
          <div id="aiSelfHostedNotice" class="notice-box ${initSpec && initSpec.is_self_hosted ? "" : "is-hidden"}">${UI.esc(initSpec ? initSpec.self_hosted_note_vi : "")}</div>
          <div class="form-group">
            <label for="aiConnEndpoint">Endpoint URL</label>
            <input class="input mono" id="aiConnEndpoint" value="${UI.esc(isEdit ? existingConn.endpoint_url : (initSpec ? initSpec.default_endpoint : ""))}" placeholder="https://api.openai.com/v1">
            <span class="form-help">Dán URL gốc hoặc đường dẫn đầy đủ. EW chỉ kiểm tra chính sách khi nhập.</span>
            <div id="aiRoutes" class="stack-sm xs mono"></div>
            <div id="aiPolicyResult" class="small" role="status"></div>
            <div class="row-wrap">
              <button type="button" class="btn btn-sm is-hidden" id="aiRequestHost">Gửi yêu cầu duyệt tên miền</button>
              <button type="button" class="btn btn-sm" id="aiRefreshPolicy">Kiểm tra lại chính sách</button>
            </div>
          </div>
          <div class="grid-2">
            <div class="form-group">
              <label for="aiConnModel">Model ID (ưu tiên tải từ API thật sau khi lưu)</label>
              <input class="input mono" id="aiConnModel" list="aiModelDatalist" value="${UI.esc(isEdit ? existingConn.model_id : "")}" placeholder="Ví dụ: gpt-4o-mini / gemini-2.5-flash / llama3.1">
              <datalist id="aiModelDatalist">
                ${((isEdit && existingConn.discovered_models) || []).map(function (m) { return `<option value="${UI.esc(m)}"></option>`; }).join("")}
              </datalist>
            </div>
            <div class="form-group">
              <label for="aiConnKey">${isEdit ? "Xoay / Đổi API Key (để trống nếu giữ key hiện tại)" : "API Key (mã hóa AES-256-GCM tại backend)"}</label>
              <input class="input mono" type="password" autocomplete="new-password" id="aiConnKey" placeholder="${isEdit ? "Đang lưu: " + UI.esc(existingConn.key_hint) : "Nhập API Key cá nhân..."}">
              <span class="form-help">Không bao giờ lưu vào LocalStorage và không hiển thị lại sau khi lưu.</span>
            </div>
          </div>
          <div class="grid-3">
            <div class="form-group">
              <label for="aiConnTemp">Temperature (0–2)</label>
              <input class="input" type="number" step="0.1" min="0" max="2" id="aiConnTemp" value="${UI.esc(isEdit ? existingConn.temperature : 0.2)}">
            </div>
            <div class="form-group">
              <label for="aiConnMaxTok">Max tokens</label>
              <input class="input" type="number" min="32" max="32768" id="aiConnMaxTok" value="${UI.esc(isEdit ? existingConn.max_tokens : 1200)}">
            </div>
            <div class="form-group">
              <label for="aiConnTimeout">Timeout (giây)</label>
              <input class="input" type="number" min="3" max="180" id="aiConnTimeout" value="${UI.esc(isEdit ? existingConn.timeout_s : (initSpec ? initSpec.default_timeout_s : 30))}">
            </div>
          </div>
          <div class="row-wrap">
            <label class="small"><input type="checkbox" id="aiConnStream" ${!isEdit || existingConn.streaming ? "checked" : ""}> Bật Streaming phản hồi</label>
            <label class="small"><input type="checkbox" id="aiConnDefault" ${isEdit && existingConn.is_default ? "checked" : ""}> Đặt làm kết nối mặc định của tôi</label>
          </div>
          <div id="aiFormErr" class="inline-error is-hidden"></div>
        </div>
      `,
      `<button type="button" class="btn" data-close-modal>Hủy</button><button type="button" class="btn btn-primary" id="btnSavePersonalAiConn">${isEdit ? "Lưu cập nhật" : "Lưu kết nối AI"}</button>`
    );

    const provSel = modal.querySelector("#aiConnProvider");
    const epInp = modal.querySelector("#aiConnEndpoint");
    const noticeBox = modal.querySelector("#aiSelfHostedNotice");
    const toInp = modal.querySelector("#aiConnTimeout");

    const routes = modal.querySelector("#aiRoutes");
    const policy = modal.querySelector("#aiPolicyResult");
    const request = modal.querySelector("#aiRequestHost");
    const save = modal.querySelector("#btnSavePersonalAiConn");
    const model = modal.querySelector("#aiConnModel");
    const stream = modal.querySelector("#aiConnStream");
    let timer, revision = 0;
    function endpointData() {
      return {provider_id: provSel.value, endpoint_url: epInp.value.trim(), model_id: model.value.trim(), streaming: stream.checked};
    }

    function refreshPreview() {
      const id = ++revision;
      clearTimeout(timer);
      save.disabled = true;
      request.classList.add("is-hidden");
      routes.replaceChildren();
      modal.querySelector("#aiFormErr").classList.add("is-hidden");
      policy.textContent = "Đang kiểm tra chính sách…";
      timer = setTimeout(async () => {
        if (!modal.isConnected) return;
        const payload = endpointData();
        try {
          const addr = new URL(payload.endpoint_url);
          if (addr.username || addr.password || addr.search || addr.hash) throw new Error();
        } catch (_) {
          policy.textContent = "Nhập URL HTTP(S) hợp lệ, bỏ thông tin đăng nhập và tham số.";
          return;
        }
        try {
          const data = await API.post("/api/v2/me/ai-endpoint-preview", payload, {lockKey: "preview-" + ++previewCounter});
          if (id !== revision || !modal.isConnected) return;
          if (data.base) {
            [["Sẽ lưu", data.base], ["GET", data.models], ["POST", data.chat]].forEach(([label, value]) => {
              const line = document.createElement("div");
              line.textContent = label + " " + value;
              routes.appendChild(line);
            });
          }
          policy.textContent = data.valid ? "Được phép lưu. Chưa gọi API. Sau khi lưu, tải model rồi kiểm thử suy luận." : data.error;
          save.disabled = !data.valid;
          if (data.can_request) {
            request.disabled = false;
            request.textContent = "Xin duyệt " + data.hostname;
            request.classList.remove("is-hidden");
          }
        } catch (err) {
          if (id === revision) policy.textContent = err.message;
        }
      }, 250);
    }
    request.addEventListener("click", async () => {
      const id = revision;
      request.disabled = true;
      try {
        const data = endpointData();
        await API.post("/api/v2/me/ai-host-requests", {provider_id: data.provider_id, endpoint_url: data.endpoint_url},
                       {lockKey: "domain-" + ++previewCounter});
        if (id === revision) policy.textContent = "Đang chờ quản trị viên duyệt. Sau khi được duyệt, bấm Kiểm tra lại chính sách.";
      } catch (err) {
        if (id === revision) { policy.textContent = err.message; request.disabled = false; }
      }
    });
    modal.querySelector("#aiRefreshPolicy").addEventListener("click", refreshPreview);
    epInp.addEventListener("input", () => {
      modal.querySelector("#aiModelDatalist").replaceChildren();
      refreshPreview();
    });
    model.addEventListener("input", refreshPreview);
    stream.addEventListener("change", refreshPreview);
    refreshPreview();

    provSel.addEventListener("change", function () {
      const sp = findSpec(provSel.value);
      if (!sp) return;
      epInp.value = (isEdit && sp.provider_id === initPid) ? existingConn.endpoint_url : sp.default_endpoint || "";
      modal.querySelector("#aiConnKey").value = "";
      modal.querySelector("#aiModelDatalist").replaceChildren();
      model.value = "";
      refreshPreview();
      toInp.value = sp.default_timeout_s || 30;
      if (sp.is_self_hosted && sp.self_hosted_note_vi) {
        noticeBox.textContent = sp.self_hosted_note_vi;
        noticeBox.classList.remove("is-hidden");
      } else {
        noticeBox.classList.add("is-hidden");
      }
    });

    modal.querySelector("#btnSavePersonalAiConn").addEventListener("click", async function () {
      const errEl = modal.querySelector("#aiFormErr");
      errEl.classList.add("is-hidden");
      const payload = {
        name: modal.querySelector("#aiConnName").value.trim(),
        provider_id: provSel.value,
        endpoint_url: epInp.value.trim(),
        model_id: modal.querySelector("#aiConnModel").value.trim(),
        temperature: Number(modal.querySelector("#aiConnTemp").value || 0.2),
        max_tokens: Number(modal.querySelector("#aiConnMaxTok").value || 1200),
        timeout_s: Number(toInp.value || 30),
        streaming: modal.querySelector("#aiConnStream").checked,
        is_default: modal.querySelector("#aiConnDefault").checked,
      };
      const rawKey = modal.querySelector("#aiConnKey").value.trim();
      if (rawKey) payload.api_key = rawKey;
      try {
        if (isEdit) {
          await API.patch(`/api/v2/me/ai-connections/${encodeURIComponent(existingConn.connection_id)}`, payload);
          UI.showToast("Đã cập nhật kết nối AI cá nhân (áp dụng ngay, không cần khởi động lại server)", "success");
        } else {
          await API.post("/api/v2/me/ai-connections", payload);
          UI.showToast("Đã lưu cấu hình. Bấm bước 2 để tải model từ API.", "success");
        }
        UI.closeModal();
        if (typeof onSaved === "function") onSaved();
      } catch (err) {
        errEl.textContent = err.message;
        errEl.classList.remove("is-hidden");
      }
    });
  }

  async function renderPersonalAiSettings(container, state, navigate, opts) {
    container.innerHTML = UI.skeletonBlock(5);
    const activeTab = (opts && opts.tab) || state.personalAiTab || "connections";
    state.personalAiTab = activeTab;

    try {
      const [connData, provData] = await Promise.all([
        API.get("/api/v2/me/ai-connections"),
        API.get("/api/v2/ai/providers"),
      ]);
      const conns = connData.connections || [];
      const providers = provData.providers || [];
      const canPolicy = !!provData.can_manage_policy;
      state.aiConnections = conns;

      const tabs = [
        ["connections", "Kết nối AI của tôi (" + conns.length + ")"],
        ["providers", "Danh mục nhà cung cấp (" + providers.length + ")"],
      ];
      if (canPolicy) tabs.push(["policy", "Chính sách Provider (Admin)"]);

      let tabHtml = "";
      if (activeTab === "connections") {
        tabHtml = `
          <section class="card stack-md">
            <div class="table-toolbar">
              <div class="stack-sm">
                <div class="small">Tài khoản sở hữu: <strong>${UI.esc(state.user ? state.user.display_name : connData.owner_user_id)}</strong> (<span class="mono xs">${UI.esc(connData.owner_user_id)}</span>)</div>
                <div class="xs muted">Kho mã hóa chuẩn: <span class="mono">${UI.esc(connData.crypto_backend)}</span> · API Key cá nhân KHÔNG lưu ở LocalStorage, KHÔNG trả bản rõ và không chia sẻ sang tài khoản khác.</div>
              </div>
              <button type="button" class="btn btn-primary" id="btnAddPersonalAi">+ Thêm kết nối AI</button>
            </div>

            ${!conns.length ? `
              <div class="ai-unconfigured-box">
                <strong>Chưa có kết nối mô hình AI nào cho tài khoản của bạn</strong>
                <p class="small muted">Hệ thống KHÔNG tự sinh câu trả lời AI lập trình sẵn. Hãy thêm kết nối tới nhà cung cấp Cloud (OpenAI, Gemini, Claude, DeepSeek, OpenRouter) hoặc Self-Hosted (Ollama, LM Studio, vLLM, LiteLLM) của riêng bạn.</p>
                <button type="button" class="btn btn-primary" id="btnAddPersonalAiEmpty">Thiết lập kết nối AI đầu tiên</button>
              </div>
            ` : `
              <div class="stack-md">
                ${conns.map(function (c) {
                  return `
                    <article class="card stack-sm" data-conn-card="${UI.esc(c.connection_id)}">
                      <div class="card-header">
                        <div class="row-wrap">
                          <strong>${UI.esc(c.name)}</strong>
                          <span class="badge badge-info">${UI.esc(c.provider_name)}</span>
                          ${c.is_default ? '<span class="badge badge-pass">Mặc định</span>' : ""}
                          ${!c.enabled ? '<span class="badge badge-unknown">Đang tắt</span>' : ""}
                        </div>
                        <div class="row-wrap">
                          ${statusBadgeForVerify(c.config_status)}
                          ${statusBadgeForVerify(c.connection_status)}
                          ${statusBadgeForVerify(c.inference_status)}
                        </div>
                      </div>
                      <div class="grid-2">
                        <div class="kv-row"><span>Endpoint</span><span class="mono xs">${UI.esc(c.endpoint_url)}</span></div>
                        <div class="kv-row"><span>Model đã chọn</span><strong class="mono xs">${UI.esc(c.model_id || "(Chưa chọn — bấm Kiểm tra kết nối & Tải Model)")}</strong></div>
                        <div class="kv-row"><span>API Key (đã mã hóa)</span><span class="mono xs">${UI.esc(c.key_hint)}</span></div>
                        <div class="kv-row"><span>Xác minh gần nhất</span><span class="xs">${UI.esc(c.last_verified_at || "Chưa kiểm chứng")}${c.last_latency_ms != null ? " · " + UI.esc(c.last_latency_ms) + " ms" : ""}</span></div>
                        ${c.last_request_id ? `<div class="kv-row"><span>Request ID</span><span class="mono xs">${UI.esc(c.last_request_id)}</span></div>` : ""}
                        ${c.last_usage ? `<div class="kv-row"><span>Token usage gần nhất</span><span class="mono xs">${UI.esc(JSON.stringify(c.last_usage))}</span></div>` : ""}
                      </div>
                      ${c.is_self_hosted ? `<div class="notice-box">${UI.esc(c.self_hosted_note_vi)}</div>` : ""}
                      ${c.last_error_clean ? `<div class="inline-error">Lỗi gần nhất (đã lọc bí mật): ${UI.esc(c.last_error_clean)}</div>` : ""}
                      ${(c.discovered_models || []).length ? `
                        <div class="row-wrap">
                          <span class="xs muted">Model phát hiện từ API (${c.discovered_models.length}):</span>
                          <select class="select" data-quick-model-sel="${UI.esc(c.connection_id)}" aria-label="Chọn model đã tải">
                            ${c.discovered_models.map(function (m) {
                              return `<option value="${UI.esc(m)}" ${m === c.model_id ? "selected" : ""}>${UI.esc(m)}</option>`;
                            }).join("")}
                          </select>
                          <button type="button" class="btn btn-sm" data-apply-model="${UI.esc(c.connection_id)}">Áp dụng model</button>
                        </div>` : ""}
                      <div class="row-wrap">
                        <button type="button" class="btn btn-sm" data-test-level="config" data-conn-id="${UI.esc(c.connection_id)}">1. Kiểm tra cấu hình</button>
                        <button type="button" class="btn btn-sm btn-primary" data-test-level="connection" data-conn-id="${UI.esc(c.connection_id)}">2. Kết nối &amp; Tải Model</button>
                        <button type="button" class="btn btn-sm" data-test-level="inference" data-conn-id="${UI.esc(c.connection_id)}" data-self-hosted="${c.is_self_hosted ? "1" : "0"}">3. Kiểm thử suy luận thật</button>
                        <button type="button" class="btn btn-sm" data-edit-conn="${UI.esc(c.connection_id)}">Sửa / Xoay Key</button>
                        <button type="button" class="btn btn-sm" data-toggle-conn="${UI.esc(c.connection_id)}" data-next-en="${c.enabled ? "0" : "1"}">${c.enabled ? "Tắt" : "Bật"}</button>
                        <button type="button" class="btn btn-sm btn-danger" data-del-conn="${UI.esc(c.connection_id)}">Xóa</button>
                      </div>
                      <div class="xs" data-test-output="${UI.esc(c.connection_id)}"></div>
                    </article>`;
                }).join("")}
              </div>
            `}
          </section>`;
      } else if (activeTab === "providers") {
        tabHtml = `
          <section class="card stack-md">
            <div class="card-header">
              <h2 class="card-title">Danh mục 11 Nhà cung cấp LLM Chính &amp; 4 Khung Mở rộng</h2>
              <span class="xs muted">Ưu tiên tải danh sách model trực tiếp từ API — không hardcode model lỗi thời</span>
            </div>
            <div class="notice-box">Với các dịch vụ Self-Hosted (Ollama, LM Studio, vLLM, LiteLLM), kết nối được thực hiện từ máy chủ Backend EW, KHÔNG gọi từ trình duyệt người dùng.</div>
            <div class="provider-card-grid">
              ${providers.map(function (p) {
                const isExt = p.status !== "SUPPORTED";
                return `
                  <article class="provider-card">
                    <div class="row-wrap">
                      <strong>${UI.esc(p.display_name)}</strong>
                      <span class="badge ${isExt ? "badge-unknown" : (p.policy && p.policy.allowed ? "badge-pass" : "badge-fail")}">${UI.esc(isExt ? "Extension Ready" : (p.policy && p.policy.allowed ? "Cho phép" : "Bị chặn bởi Admin"))}</span>
                    </div>
                    <div class="xs muted">Loại: ${UI.esc(p.category)} · Xác thực: <span class="mono">${UI.esc(p.auth_method)}</span></div>
                    <div class="mono xs">${UI.esc(p.default_endpoint || "(Endpoint tùy chỉnh)")}</div>
                    <div class="row-wrap">
                      ${p.model_discovery_supported ? '<span class="badge badge-info">Model Discovery</span>' : ""}
                      ${p.streaming_supported ? '<span class="badge badge-info">Streaming</span>' : ""}
                      ${p.token_usage_supported ? '<span class="badge badge-info">Token Usage</span>' : ""}
                    </div>
                    ${!isExt ? `<button type="button" class="btn btn-sm btn-primary" data-add-for-provider="${UI.esc(p.provider_id)}">+ Thêm kết nối ${UI.esc(p.provider_id)}</button>` : `<span class="xs muted">${UI.esc(p.self_hosted_note_vi)}</span>`}
                  </article>`;
              }).join("")}
            </div>
          </section>`;
      } else {
        tabHtml = `
          <section class="card stack-md">
            <div class="card-header">
              <h2 class="card-title">Chính sách Nhà cung cấp AI (Chỉ Admin — Không xem được API Key cá nhân)</h2>
            </div>
            <div class="table-wrap"><table class="data-table">
              <thead><tr><th scope="col">Provider</th><th scope="col">Cho phép</th><th scope="col">Custom Endpoint</th><th scope="col">Allowlist Hosts</th><th scope="col">Rate/phút</th><th scope="col">Lưu</th></tr></thead>
              <tbody>
                ${providers.filter(function (p) { return p.status === "SUPPORTED"; }).map(function (p) {
                  const pol = p.policy || {};
                  return `<tr data-pol-row="${UI.esc(p.provider_id)}">
                    <td><strong>${UI.esc(p.display_name)}</strong><div class="mono xs muted">${UI.esc(p.provider_id)}</div></td>
                    <td><input type="checkbox" class="pol-allow" ${pol.allowed ? "checked" : ""} aria-label="Cho phép ${UI.esc(p.provider_id)}"></td>
                    <td><input type="checkbox" class="pol-custom" ${pol.allow_custom_endpoints ? "checked" : ""} aria-label="Custom endpoint ${UI.esc(p.provider_id)}"></td>
                    <td><input class="input mono pol-hosts" value="${UI.esc(pol.allowed_hosts_csv || "")}" aria-label="Allowlist hosts ${UI.esc(p.provider_id)}"></td>
                    <td><input class="input pol-rl" type="number" min="1" max="600" value="${UI.esc(pol.rate_limit_per_min || 30)}" aria-label="Rate limit ${UI.esc(p.provider_id)}"></td>
                    <td><button type="button" class="btn btn-sm btn-primary" data-save-pol="${UI.esc(p.provider_id)}">Lưu</button></td>
                  </tr>`;
                }).join("")}
              </tbody>
            </table></div>
          </section>`;
      }

      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>Cài đặt cá nhân &rarr; Kết nối AI</h1>
            <p class="page-subtitle">Quản lý kết nối LLM theo tài khoản cá nhân (Cloud &amp; Self-Hosted), không cần khai báo API Key qua .env hay khởi động lại server.</p>
          </div>
          <button type="button" class="btn" id="btnBackFromAiSettings">&larr; Quay lại không gian làm việc</button>
        </div>
        <div class="tabs" role="tablist">
          ${tabs.map(function (t) {
            return `<button type="button" role="tab" class="tab-btn ${activeTab === t[0] ? "active" : ""}" data-pai-tab="${t[0]}">${UI.esc(t[1])}</button>`;
          }).join("")}
        </div>
        ${(provData.host_requests || []).filter(r => activeTab === "policy" ? canPolicy :
           activeTab === "connections" && r.owner_user_id === connData.owner_user_id).map(r =>
          `<div class="row-wrap notice-box">
            <strong>${UI.esc(r.hostname)}</strong> ${UI.esc(r.provider_id)} · ${UI.esc(r.owner_user_id)} ·
            ${UI.esc(({PENDING:"Chờ duyệt", APPROVED:"Đã duyệt", REJECTED:"Từ chối"})[r.status])}
            ${activeTab === "policy" && canPolicy && r.status === "PENDING" && r.owner_user_id !== connData.owner_user_id ?
              `<button type="button" class="btn btn-sm" data-host-id="${UI.esc(r.request_id)}" data-decision="APPROVED">Cho phép toàn hệ thống</button>
               <button type="button" class="btn btn-sm" data-host-id="${UI.esc(r.request_id)}" data-decision="REJECTED">Từ chối</button>` : ""}
          </div>`).join("")}
        ${tabHtml}
      `;

      const reload = function (nextTab) { renderPersonalAiSettings(container, state, navigate, { tab: nextTab || activeTab }); };
      container.querySelector("#btnBackFromAiSettings").addEventListener("click", function () {
        navigate(state.lastListView || "my_workspace");
      });
      container.querySelectorAll("[data-pai-tab]").forEach(function (b) {
        b.addEventListener("click", function () { reload(b.dataset.paiTab); });
      });

      container.querySelectorAll("[data-host-id]").forEach(b => {
        b.addEventListener("click", () => {
          const row = provData.host_requests.find(r => r.request_id === b.dataset.hostId);
          const approve = b.dataset.decision === "APPROVED";
          UI.confirmDialog(approve ? "Cho phép tên miền cho mọi tài khoản?" : "Từ chối yêu cầu?",
            row.provider_id + " · " + row.hostname + (approve ? " · Toàn bộ cổng và đường dẫn trên máy chủ. Hãy xác minh quyền sở hữu trước khi duyệt." : ""),
            async () => {
              try {
                await API.post("/api/v2/ai/host-requests/" + encodeURIComponent(row.request_id) + "/decision", {status:b.dataset.decision});
                reload("policy");
              } catch (err) { UI.showToast(err.message, "error"); }
            }, approve ? "Cho phép" : "Từ chối");
        });
      });
      const addBtn = container.querySelector("#btnAddPersonalAi");
      if (addBtn) addBtn.addEventListener("click", function () { openConnectionModal(providers, null, function () { reload("connections"); }); });
      const addEmptyBtn = container.querySelector("#btnAddPersonalAiEmpty");
      if (addEmptyBtn) addEmptyBtn.addEventListener("click", function () { openConnectionModal(providers, null, function () { reload("connections"); }); });

      container.querySelectorAll("[data-add-for-provider]").forEach(function (b) {
        b.addEventListener("click", function () {
          const sp = providers.find(function (x) { return x.provider_id === b.dataset.addForProvider; });
          openConnectionModal(providers, null, function () { reload("connections"); });
          const ps = document.querySelector("#aiConnProvider");
          if (ps && sp) { ps.value = sp.provider_id; ps.dispatchEvent(new Event("change")); }
        });
      });

      container.querySelectorAll("[data-edit-conn]").forEach(function (b) {
        b.addEventListener("click", function () {
          const c = conns.find(function (x) { return x.connection_id === b.dataset.editConn; });
          if (c) openConnectionModal(providers, c, function () { reload("connections"); });
        });
      });

      container.querySelectorAll("[data-apply-model]").forEach(function (b) {
        b.addEventListener("click", async function () {
          const cid = b.dataset.applyModel;
          const sel = container.querySelector(`[data-quick-model-sel="${cid}"]`);
          if (!sel) return;
          try {
            await API.patch(`/api/v2/me/ai-connections/${encodeURIComponent(cid)}`, { model_id: sel.value });
            UI.showToast("Đã chọn model " + sel.value, "success");
            reload("connections");
          } catch (err) { UI.showToast(err.message, "error"); }
        });
      });

      container.querySelectorAll("[data-toggle-conn]").forEach(function (b) {
        b.addEventListener("click", async function () {
          try {
            await API.patch(`/api/v2/me/ai-connections/${encodeURIComponent(b.dataset.toggleConn)}`, { enabled: b.dataset.nextEn === "1" });
            UI.showToast("Đã cập nhật trạng thái kết nối AI", "success");
            reload("connections");
          } catch (err) { UI.showToast(err.message, "error"); }
        });
      });

      container.querySelectorAll("[data-del-conn]").forEach(function (b) {
        b.addEventListener("click", function () {
          UI.confirmDialog("Xóa kết nối AI cá nhân", "Xóa vĩnh viễn kết nối và thu hồi API Key đã mã hóa này?", async function () {
            try {
              await API.del(`/api/v2/me/ai-connections/${encodeURIComponent(b.dataset.delConn)}`);
              UI.showToast("Đã xóa kết nối AI", "success");
              reload("connections");
            } catch (err) { UI.showToast(err.message, "error"); }
          }, "Xóa kết nối");
        });
      });

      container.querySelectorAll("[data-test-level]").forEach(function (b) {
        b.addEventListener("click", function () {
          const cid = b.dataset.connId;
          const level = b.dataset.testLevel;

          const runTest = async function (confirmCost) {
            const outEl = container.querySelector(`[data-test-output="${cid}"]`);
            if (outEl) outEl.innerHTML = '<span class="muted">Đang thực hiện kiểm thử mức ' + UI.esc(level) + "...</span>";
            try {
              const res = await API.post(`/api/v2/me/ai-connections/${encodeURIComponent(cid)}/test`, {
                level: level, confirm_cost: !!confirmCost,
              });
              UI.showToast(`Kiểm thử ${level}: ${res.verification_status}`, "success");
              reload("connections");
            } catch (err) {
              const codeTag = err.payload && err.payload.error_code ? `[${err.payload.error_code}] ` : "";
              if (outEl) outEl.innerHTML = `<div class="inline-error">${UI.esc(codeTag + err.message)}</div>`;
              UI.showToast(codeTag + err.message, "error");
              reload("connections");
            }
          };
          if (level === "inference") {
            UI.confirmDialog(
              "Xác nhận chi phí kiểm thử suy luận thật",
              "Hệ thống sẽ sinh một bài kiểm tra động (nonce + phép tính mới tại thời điểm chạy) và gửi 1 yêu cầu thật tới model đã chọn. Thao tác có thể tiêu tốn một lượng nhỏ token trên tài khoản nhà cung cấp của bạn.",
              function () { runTest(true); },
              "Xác nhận & Chạy thử thật"
            );
          } else {
            runTest(true);
          }
        });
      });

      container.querySelectorAll("[data-save-pol]").forEach(function (b) {
        b.addEventListener("click", async function () {
          const pid = b.dataset.savePol;
          const row = container.querySelector(`[data-pol-row="${pid}"]`);
          if (!row) return;
          try {
            await API.post(`/api/v2/ai/provider-policies/${encodeURIComponent(pid)}`, {
              allowed: row.querySelector(".pol-allow").checked,
              allow_custom_endpoints: row.querySelector(".pol-custom").checked,
              allowed_hosts_csv: row.querySelector(".pol-hosts").value.trim(),
              rate_limit_per_min: Number(row.querySelector(".pol-rl").value || 30),
            });
            UI.showToast("Đã cập nhật chính sách provider " + pid, "success");
          } catch (err) { UI.showToast(err.message, "error"); }
        });
      });
    } catch (err) {
      container.innerHTML = UI.errorState(err.message);
    }
  }

  global.PersonalAiView = { render: renderPersonalAiSettings };
})(window);
