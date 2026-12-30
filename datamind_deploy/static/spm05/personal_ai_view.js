/* SP-12A (Agent 2, 3, 4 & 7): Cài đặt cá nhân -> Kết nối AI (Multi-Provider CRUD, 3-Tier Testing, Admin Policy) */
(function (global) {
  "use strict";

  // Một trạng thái duy nhất cho người dùng: dùng được chưa, còn thiếu gì
  function connState(c) {
    if (!c.enabled) return ["CANCELLED", "Đang tắt"];
    if (c.inference_status === "INFERENCE_VERIFIED") return ["PASS", "Dùng được"];
    if ([c.config_status, c.connection_status, c.inference_status].some(v => v === "ERROR" || v === "INVALID")) return ["FAIL", "Chưa dùng được"];
    if (c.connection_status === "CONNECTION_VERIFIED") return ["WARN", c.model_id ? "Nên hỏi thử một câu" : "Cần chọn mô hình"];
    return ["WARN", "Chưa kiểm tra"];
  }

  let previewCounter = 0;
  function providerGroup(p) {
    if (p.provider_id === "internal_enterprise_gateway") return "Gateway nội bộ";
    if (p.custom) return "Do quản trị viên thêm";
    if (p.provider_id === "openai_compatible") return "Tương thích OpenAI";
    return p.is_self_hosted ? "Tự triển khai" : "Đám mây";
  }

  const PROTOCOLS = [["openai_chat", "OpenAI Chat Completions"], ["anthropic_messages", "Anthropic Messages"], ["gemini_rest", "Google Gemini"], ["ollama_chat", "Ollama"]];

  function openProviderModal(p, onSaved) {
    const modal = UI.openModal(p ? "Sửa nhà cung cấp: " + p.display_name : "Thêm nhà cung cấp", `
      <form id="providerForm" class="stack-sm">
        <div class="form-group"><label for="provName">Tên hiển thị</label>
          <input class="input" id="provName" name="display_name" value="${UI.esc(p ? p.display_name : "")}" placeholder="Ví dụ: AI Gateway của Trung tâm dữ liệu"><span class="inline-error" data-err="display_name"></span></div>
        <div class="form-group"><label for="provProto">Kiểu API</label>
          <select class="select" id="provProto" name="protocol" ${p ? "disabled" : ""}>${PROTOCOLS.map(([k, t]) => `<option value="${k}" ${p && p.protocol === k ? "selected" : ""}>${t}</option>`).join("")}</select>
          <span class="form-help">${p ? "Không đổi được sau khi tạo. Cần kiểu khác thì thêm nhà cung cấp mới." : "Phần lớn dịch vụ và proxy dùng OpenAI Chat Completions."}</span><span class="inline-error" data-err="protocol"></span></div>
        <div class="form-group"><label for="provUrl">API URL</label>
          <input class="input mono" id="provUrl" name="endpoint_url" value="${UI.esc(p ? p.default_endpoint : "")}" placeholder="https://ai.example.vn/v1">
          <span class="form-help">Mọi tài khoản được gửi dữ liệu tới máy chủ này. Đổi sang máy chủ khác thì kết nối đang dùng địa chỉ cũ sẽ bị chặn.</span><span class="inline-error" data-err="endpoint_url"></span></div>
        <label class="small"><input type="checkbox" id="provKey" ${!p || p.requires_api_key ? "checked" : ""}> Bắt buộc nhập API key khi tạo kết nối</label>
        <span class="inline-error" data-err="_"></span>
      </form>`, `<button type="button" class="btn" data-close-modal>Hủy</button><button type="submit" form="providerForm" class="btn btn-primary" id="btnSaveProvider">${p ? "Lưu" : "Thêm và cho phép dùng"}</button>`);
    const form = modal.querySelector("#providerForm");
    form.addEventListener("submit", async ev => {
      ev.preventDefault();
      const btn = modal.querySelector("#btnSaveProvider");
      btn.disabled = true;
      const body = { display_name: form.querySelector("#provName").value.trim(), protocol: form.querySelector("#provProto").value,
        endpoint_url: form.querySelector("#provUrl").value.trim(), requires_api_key: form.querySelector("#provKey").checked };
      try {
        if (p) await API.patch("/api/v2/ai/providers/" + encodeURIComponent(p.provider_id), body);
        else await API.post("/api/v2/ai/providers", body);
        UI.closeModal();
        UI.showToast(p ? "Đã lưu nhà cung cấp." : `Đã thêm ${body.display_name}. Mọi tài khoản chọn được khi tạo kết nối AI.`, "success");
        onSaved();
      } catch (err) {
        btn.disabled = false;
        UI.fieldErrors(form, (err.payload || {}).field_errors || { _: err.message });
      }
    });
    form.querySelector("#provName").focus();
  }

  function openConnectionModal(providers, existingConn, onSaved) {
    const isEdit = !!existingConn;
    const supported = providers.filter(function (p) { return p.status === "SUPPORTED"; });
    const initPid = isEdit ? existingConn.provider_id : (supported[0] ? supported[0].provider_id : "openai");
    const findSpec = function (pid) { return providers.find(function (p) { return p.provider_id === pid; }) || supported[0]; };
    const initSpec = findSpec(initPid);

    const modal = UI.openModal(
      isEdit ? "Sửa kết nối AI: " + existingConn.name : "Thêm kết nối AI",
      `
        <div class="stack-sm">
          <div class="grid-2">
            <div class="form-group">
              <label for="aiConnName">Tên kết nối</label>
              <input class="input" id="aiConnName" value="${UI.esc(isEdit ? existingConn.name : "")}" placeholder="Ví dụ: Gemini cá nhân / Ollama nội bộ">
            </div>
            <div class="form-group">
              <label for="aiConnProvider">Nhà cung cấp</label>
              <select class="select" id="aiConnProvider">
                ${["Do quản trị viên thêm", "Đám mây", "Tự triển khai", "Tương thích OpenAI", "Gateway nội bộ"].filter(g => supported.some(p => providerGroup(p) === g)).map(group =>
                  `<optgroup label="${group}">${supported.filter(p => providerGroup(p) === group).map(p =>
                    `<option value="${UI.esc(p.provider_id)}" ${p.provider_id === initPid ? "selected" : ""}>${UI.esc(p.display_name)}</option>`
                  ).join("")}</optgroup>`).join("")}
              </select>
            </div>
          </div>
          <div id="aiSelfHostedNotice" class="notice-box ${initSpec && initSpec.is_self_hosted ? "" : "is-hidden"}">${UI.esc(initSpec ? initSpec.self_hosted_note_vi : "")}</div>
          <div class="form-group">
            <label for="aiConnEndpoint">API URL</label>
            <input class="input mono" id="aiConnEndpoint" value="${UI.esc(isEdit ? existingConn.endpoint_url : (initSpec ? initSpec.default_endpoint : ""))}" placeholder="https://api.openai.com/v1">
            <span class="form-help">Đã điền sẵn theo nhà cung cấp. Chỉ sửa khi bạn dùng máy chủ riêng.</span>
            <div id="aiRoutes" class="stack-sm xs mono"></div>
            <div id="aiPolicyResult" class="small" role="status"></div>
            <div class="row-wrap">
              <button type="button" class="btn btn-sm is-hidden" id="aiRequestHost">Gửi yêu cầu duyệt tên miền</button>
              <button type="button" class="btn btn-sm" id="aiRefreshPolicy">Kiểm tra lại địa chỉ</button>
            </div>
          </div>
          <div class="grid-2">
            <div class="form-group">
              <label for="aiConnModel">Mô hình</label>
              <input class="input mono" id="aiConnModel" list="aiModelDatalist" value="${UI.esc(isEdit ? existingConn.model_id : "")}" placeholder="Ví dụ: gpt-4o-mini / gemini-2.5-flash / llama3.1">
              <datalist id="aiModelDatalist">
                ${((isEdit && existingConn.discovered_models) || []).map(function (m) { return `<option value="${UI.esc(m)}"></option>`; }).join("")}
              </datalist>
              <span class="form-help">Chưa biết tên thì để trống. Lưu xong hệ thống tải danh sách để bạn chọn.</span>
            </div>
            <div class="form-group">
              <label for="aiConnKey">${isEdit ? "Đổi API key (để trống nếu giữ khóa cũ)" : "API key"}</label>
              <input class="input mono" type="password" autocomplete="new-password" id="aiConnKey" placeholder="${isEdit ? "Đang lưu: " + UI.esc(existingConn.key_hint) : "Lấy ở trang quản lý của nhà cung cấp"}">
              <span class="form-help">Được mã hóa khi lưu, không hiện lại, không ai khác dùng được.</span>
            </div>
          </div>
          <details><summary>Tùy chọn nâng cao</summary>
          <div class="grid-3">
            <div class="form-group">
              <label for="aiConnTemp">Độ biến thiên câu trả lời (0 đến 2)</label>
              <input class="input" type="number" step="0.1" min="0" max="2" id="aiConnTemp" value="${UI.esc(isEdit ? existingConn.temperature : 0.2)}">
              <span class="form-help">Thấp: trả lời ổn định, hợp để phân tích sự cố. Cao: đa dạng hơn, dễ lạc đề.</span>
            </div>
            <div class="form-group">
              <label for="aiConnMaxTok">Độ dài tối đa câu trả lời (token)</label>
              <input class="input" type="number" min="32" max="32768" id="aiConnMaxTok" value="${UI.esc(isEdit ? existingConn.max_tokens : 4000)}">
              <span class="form-help">Thấp: rẻ và nhanh, phương án dài có thể bị cắt giữa chừng. Cao: đầy đủ hơn, tốn hơn.</span>
            </div>
            <div class="form-group">
              <label for="aiConnTimeout">Chờ tối đa (giây)</label>
              <input class="input" type="number" min="3" max="180" id="aiConnTimeout" value="${UI.esc(isEdit ? existingConn.timeout_s : (initSpec ? initSpec.default_timeout_s : 30))}">
              <span class="form-help">Quá thời gian này thì dừng và báo lỗi. Mô hình lớn cần chờ lâu hơn.</span>
            </div>
          </div>
          </details>
          <div class="row-wrap">
            <label class="small"><input type="checkbox" id="aiConnStream" ${!isEdit || existingConn.streaming ? "checked" : ""}> Hiện câu trả lời dần khi đang viết</label>
            <label class="small"><input type="checkbox" id="aiConnDefault" ${!isEdit || existingConn.is_default ? "checked" : ""}> Dùng kết nối này mặc định</label>
          </div>
          <div id="aiFormErr" class="inline-error is-hidden"></div>
        </div>
      `,
      `<button type="button" class="btn" data-close-modal>Hủy</button><button type="button" class="btn btn-primary" id="btnSavePersonalAiConn">${isEdit ? "Lưu" : "Lưu và kiểm tra"}</button>`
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
      policy.textContent = "Đang kiểm tra địa chỉ…";
      timer = setTimeout(async () => {
        if (!modal.isConnected) return;
        const payload = endpointData();
        try {
          const addr = new URL(payload.endpoint_url);
          if (addr.username || addr.password || addr.search || addr.hash) throw new Error();
        } catch (_) {
          policy.textContent = "Nhập địa chỉ bắt đầu bằng http hoặc https, không kèm tài khoản hay tham số.";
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
          policy.textContent = data.valid ? "Địa chỉ này được phép dùng." : data.can_request ? (data.can_approve ? `${data.hostname} chưa có trong danh sách được phép.` : `Quản trị viên chưa cho phép ${data.hostname}. Bấm Xin duyệt để gửi yêu cầu.`) : UI.plain(data.error);
          save.disabled = !data.valid;
          if (data.can_request) {
            request.disabled = false;
            request.textContent = (data.can_approve ? "Cho phép với mọi tài khoản: " : "Xin duyệt ") + data.hostname;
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
        const sent = await API.post("/api/v2/me/ai-host-requests", {provider_id: data.provider_id, endpoint_url: data.endpoint_url},
                       {lockKey: "domain-" + ++previewCounter});
        if (sent.status === "APPROVED") { UI.showToast("Đã cho phép tên miền này với mọi tài khoản.", "success"); refreshPreview(); return; }
        if (id === revision) policy.textContent = "Đang chờ quản trị viên duyệt. Sau khi được duyệt, bấm Kiểm tra lại địa chỉ.";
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
        max_tokens: Number(modal.querySelector("#aiConnMaxTok").value || 4000),
        timeout_s: Number(toInp.value || 30),
        streaming: modal.querySelector("#aiConnStream").checked,
        is_default: modal.querySelector("#aiConnDefault").checked,
      };
      const rawKey = modal.querySelector("#aiConnKey").value.trim();
      if (rawKey) payload.api_key = rawKey;
      let savedId = "";
      save.disabled = true;
      try {
        if (isEdit) {
          await API.patch(`/api/v2/me/ai-connections/${encodeURIComponent(existingConn.connection_id)}`, payload);
          UI.showToast("Đã lưu kết nối AI.", "success");
        } else savedId = ((await API.post("/api/v2/me/ai-connections", payload)).connection || {}).connection_id;
        UI.closeModal();
        if (typeof onSaved === "function") onSaved(savedId);
      } catch (err) {
        save.disabled = false;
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
        ["providers", "Nhà cung cấp hỗ trợ (" + providers.length + ")"],
      ];
      if (canPolicy) tabs.push(["policy", "Nhà cung cấp được phép" + ((n => n ? ` (${n} chờ duyệt)` : "")((provData.host_requests || []).filter(r => r.status === "PENDING").length))]);

      let tabHtml = "";
      if (activeTab === "connections") {
        tabHtml = `
          <section class="card stack-md">
            <div class="table-toolbar">
              <p class="small muted">Chỉ bạn dùng được các kết nối này. API key được mã hóa và không hiện lại.</p>
              ${conns.length ? '<button type="button" class="btn btn-primary" id="btnAddPersonalAi">Thêm kết nối AI</button>' : ""}
            </div>

            ${!conns.length ? `
              <div class="ai-unconfigured-box">
                <strong>Chưa có kết nối AI</strong>
                <p class="small muted">AI giúp giải thích sự cố và soạn phương án sửa. Bạn cần API URL và khóa của một nhà cung cấp như OpenAI, Gemini, Claude, DeepSeek, hoặc máy chủ nội bộ như Ollama, vLLM.</p>
                <button type="button" class="btn btn-primary" id="btnAddPersonalAi">Thêm kết nối AI</button>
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
                        </div>
                        ${UI.statusBadge(...connState(c))}
                      </div>
                      <div class="grid-2">
                        <div class="kv-row"><span>API URL</span><span class="mono xs">${UI.esc(c.endpoint_url)}</span></div>
                        <div class="kv-row"><label for="aiModel-${UI.esc(c.connection_id)}">Mô hình</label>${(c.discovered_models || []).length ? `
                          <select class="select" id="aiModel-${UI.esc(c.connection_id)}" data-quick-model-sel="${UI.esc(c.connection_id)}">
                            ${c.discovered_models.includes(c.model_id) ? "" : `<option value="${UI.esc(c.model_id || "")}">${UI.esc(c.model_id || "Chọn mô hình")}</option>`}
                            ${c.discovered_models.map(m => `<option value="${UI.esc(m)}" ${m === c.model_id ? "selected" : ""}>${UI.esc(m)}</option>`).join("")}
                          </select>` : `<strong class="mono xs">${UI.esc(c.model_id || "Chưa chọn")}</strong>`}</div>
                        <div class="kv-row"><span>API key</span><span class="mono xs">${UI.esc(c.key_hint)}</span></div>
                        <div class="kv-row"><span>Kiểm tra gần nhất</span><span>${UI.esc(UI.time(c.last_verified_at) || "Chưa có")}${c.last_latency_ms != null ? ", trả lời sau " + UI.esc((c.last_latency_ms / 1000).toFixed(1)) + " giây" : ""}</span></div>
                      </div>
                      ${c.last_error_clean ? `<div class="inline-error">Lần kiểm tra cuối bị lỗi: ${UI.esc(UI.plain(c.last_error_clean))}</div>` : ""}
                      <div class="row-wrap">
                        ${(needModels => `${!needModels && !c.model_id ? '<span class="small">Chọn mô hình ở trên để dùng.</span>' : `<button type="button" class="btn btn-sm btn-primary" data-test-level="${needModels ? "connection" : "inference"}" data-conn-id="${UI.esc(c.connection_id)}">${needModels ? "Kiểm tra và tải mô hình" : "Hỏi thử một câu"}</button>`}
                        ${UI.menu("Khác", `${needModels ? "" : `<button type="button" data-test-level="connection" data-conn-id="${UI.esc(c.connection_id)}">Tải lại danh sách mô hình</button>`}<button type="button" data-edit-conn="${UI.esc(c.connection_id)}">Sửa hoặc đổi khóa</button><button type="button" data-toggle-conn="${UI.esc(c.connection_id)}" data-next-en="${c.enabled ? "0" : "1"}">${c.enabled ? "Tắt" : "Bật"}</button><button type="button" data-del-conn="${UI.esc(c.connection_id)}">Xóa</button>`)}`)(c.connection_status !== "CONNECTION_VERIFIED")}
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
              <h2 class="card-title">Nhà cung cấp hỗ trợ</h2>
            </div>
            <div class="notice-box">Máy chủ của hệ thống gọi tới AI, không phải trình duyệt của bạn. Dùng Ollama hay vLLM thì nhập địa chỉ mà máy chủ này truy cập được.</div>
            <div class="provider-card-grid">
              ${providers.map(function (p) {
                const isExt = p.status !== "SUPPORTED";
                return `
                  <article class="provider-card">
                    <div class="row-wrap">
                      <strong>${UI.esc(p.display_name)}</strong>
                      <span class="badge ${isExt ? "badge-unknown" : (p.policy && p.policy.allowed ? "badge-pass" : "badge-fail")}">${UI.esc(isExt ? "Chưa hỗ trợ" : (p.policy && p.policy.allowed ? "Được phép" : "Quản trị viên đã chặn"))}</span>
                    </div>
                    <div class="mono xs">${UI.esc(p.default_endpoint || "Bạn tự nhập địa chỉ")}</div>
                    ${!isExt ? `<button type="button" class="btn btn-sm btn-primary" data-add-for-provider="${UI.esc(p.provider_id)}">Thêm kết nối</button>` : `<span class="xs muted">${UI.esc(p.self_hosted_note_vi)}</span>`}
                  </article>`;
              }).join("")}
            </div>
          </section>`;
      } else {
        tabHtml = `
          <section class="card stack-md">
            <div class="card-header">
              <h2 class="card-title">Nhà cung cấp người dùng được phép kết nối</h2>
              <button type="button" class="btn btn-primary" id="btnAddProvider">Thêm nhà cung cấp</button>
            </div>
            <div class="table-wrap"><table class="data-table">
              <thead><tr><th scope="col">Nhà cung cấp</th><th scope="col">Cho phép</th><th scope="col">Cho nhập địa chỉ riêng</th><th scope="col">Tên miền được phép</th><th scope="col">Số lần hỏi mỗi phút</th><th scope="col">Thao tác</th></tr></thead>
              <tbody>
                ${providers.filter(function (p) { return p.status === "SUPPORTED"; }).sort((a, b) => !!b.custom - !!a.custom).map(function (p) {
                  const pol = p.policy || {};
                  return `<tr data-pol-row="${UI.esc(p.provider_id)}">
                    <td><strong>${UI.esc(p.display_name)}</strong><div class="mono xs muted">${UI.esc(p.custom ? "Thêm tay · " + p.default_endpoint : p.provider_id)}</div></td>
                    <td><input type="checkbox" class="pol-allow" ${pol.allowed ? "checked" : ""} aria-label="Cho phép ${UI.esc(p.provider_id)}"></td>
                    <td><input type="checkbox" class="pol-custom" ${pol.allow_custom_endpoints ? "checked" : ""} aria-label="Custom endpoint ${UI.esc(p.provider_id)}"></td>
                    <td><input class="input mono pol-hosts" value="${UI.esc(pol.allowed_hosts_csv || "")}" aria-label="Allowlist hosts ${UI.esc(p.provider_id)}"></td>
                    <td><input class="input pol-rl" type="number" min="1" max="600" value="${UI.esc(pol.rate_limit_per_min || 30)}" aria-label="Rate limit ${UI.esc(p.provider_id)}"></td>
                    <td><div class="row-wrap"><button type="button" class="btn btn-sm btn-primary" data-save-pol="${UI.esc(p.provider_id)}">Lưu</button>
                      ${p.custom ? `<button type="button" class="btn btn-sm" data-edit-provider="${UI.esc(p.provider_id)}">Sửa</button>
                      <button type="button" class="btn btn-sm" data-del-provider="${UI.esc(p.provider_id)}">Xóa</button>` : ""}</div></td>
                  </tr>`;
                }).join("")}
              </tbody>
            </table></div>
          </section>`;
      }

      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>Kết nối AI của tôi</h1>
            <p class="page-subtitle">Nối một mô hình AI để hỏi về sự cố và nhờ soạn phương án sửa.</p>
          </div>
          <button type="button" class="btn" id="btnBackFromAiSettings">&larr; Quay lại</button>
        </div>
        <div class="tabs" role="tablist">
          ${tabs.map(function (t) {
            return `<button type="button" role="tab" class="tab-btn ${activeTab === t[0] ? "active" : ""}" data-pai-tab="${t[0]}">${UI.esc(t[1])}</button>`;
          }).join("")}
        </div>
        ${(provData.host_requests || []).filter(r => activeTab === "policy" ? canPolicy && r.status === "PENDING" :
           activeTab === "connections" && r.status !== "APPROVED" && r.owner_user_id === connData.owner_user_id).map(r =>
          `<div class="row-wrap notice-box">
            <strong>${UI.esc(r.hostname)}</strong> ${UI.esc(r.provider_id)} · ${UI.esc(r.owner_user_id)} ·
            ${UI.esc(({PENDING:"Chờ duyệt", APPROVED:"Đã duyệt", REJECTED:"Từ chối"})[r.status])}
            ${activeTab === "policy" && canPolicy && r.status === "PENDING" ?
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

      container.querySelector("#btnAddProvider")?.addEventListener("click", () => openProviderModal(null, () => reload("policy")));
      container.querySelectorAll("[data-edit-provider]").forEach(b => b.addEventListener("click", () =>
        openProviderModal(providers.find(p => p.provider_id === b.dataset.editProvider), () => reload("policy"))));
      container.querySelectorAll("[data-del-provider]").forEach(b => b.addEventListener("click", () => {
        const p = providers.find(x => x.provider_id === b.dataset.delProvider);
        UI.confirmDialog(`Xóa ${p.display_name}?`, p.connections ? `${p.connections} kết nối AI đang dùng nhà cung cấp này sẽ bị tắt. Chủ kết nối phải chọn nhà cung cấp khác.` : "Chưa có kết nối AI nào dùng nhà cung cấp này.", async () => {
          try {
            await API.del("/api/v2/ai/providers/" + encodeURIComponent(p.provider_id));
            UI.showToast(`Đã xóa ${p.display_name}.`, "success");
            reload("policy");
          } catch (err) { UI.showToast(err.message, "error"); }
        }, "Xóa");
      }));
      container.querySelectorAll("[data-host-id]").forEach(b => {
        b.addEventListener("click", () => {
          const row = provData.host_requests.find(r => r.request_id === b.dataset.hostId);
          const approve = b.dataset.decision === "APPROVED";
          UI.confirmDialog(approve ? "Cho phép tên miền cho mọi tài khoản?" : "Từ chối yêu cầu?",
            row.provider_id + " · " + row.hostname + (approve ? ". Câu hỏi và số liệu tổng hợp của sự cố sẽ được gửi tới máy chủ này. Chỉ cho phép khi biết rõ ai quản lý nó." : ""),
            async () => {
              try {
                await API.post("/api/v2/ai/host-requests/" + encodeURIComponent(row.request_id) + "/decision", {status:b.dataset.decision});
                UI.showToast(approve ? `Đã cho phép ${row.hostname}. Người gửi yêu cầu dùng được ngay.` : `Đã từ chối ${row.hostname}.`, "success");
                reload("policy");
              } catch (err) { UI.showToast(err.message, "error"); }
            }, approve ? "Cho phép" : "Từ chối");
        });
      });
      const addBtn = container.querySelector("#btnAddPersonalAi");
      if (addBtn) addBtn.addEventListener("click", function () { openConnectionModal(providers, null, id => renderPersonalAiSettings(container, state, navigate, { tab: "connections", verify: id })); });

      container.querySelectorAll("[data-add-for-provider]").forEach(function (b) {
        b.addEventListener("click", function () {
          const sp = providers.find(function (x) { return x.provider_id === b.dataset.addForProvider; });
          openConnectionModal(providers, null, id => renderPersonalAiSettings(container, state, navigate, { tab: "connections", verify: id }));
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

      container.querySelectorAll("[data-quick-model-sel]").forEach(sel => sel.addEventListener("change", async () => {
        try {
          await API.patch(`/api/v2/me/ai-connections/${encodeURIComponent(sel.dataset.quickModelSel)}`, { model_id: sel.value });
          UI.showToast(`Đã chọn ${sel.value}. Bấm Hỏi thử một câu để chắc chắn mô hình trả lời được.`, "success");
        } catch (err) { UI.showToast(err.message, "error"); }
        reload("connections");
      }));

      container.querySelectorAll("[data-toggle-conn]").forEach(function (b) {
        b.addEventListener("click", async function () {
          try {
            await API.patch(`/api/v2/me/ai-connections/${encodeURIComponent(b.dataset.toggleConn)}`, { enabled: b.dataset.nextEn === "1" });
            UI.showToast(b.dataset.nextEn === "1" ? "Đã bật kết nối AI." : "Đã tắt kết nối AI.", "success");
            reload("connections");
          } catch (err) { UI.showToast(err.message, "error"); }
        });
      });

      container.querySelectorAll("[data-del-conn]").forEach(function (b) {
        b.addEventListener("click", function () {
          UI.confirmDialog("Xóa kết nối AI?", "API key đã lưu cũng bị xóa. Muốn dùng lại phải nhập khóa mới.", async function () {
            try {
              await API.del(`/api/v2/me/ai-connections/${encodeURIComponent(b.dataset.delConn)}`);
              UI.showToast("Đã xóa kết nối AI", "success");
              reload("connections");
            } catch (err) { UI.showToast(err.message, "error"); }
          }, "Xóa kết nối");
        });
      });

      const runTest = async (cid, level) => {
        const outEl = container.querySelector(`[data-test-output="${cid}"]`);
        if (outEl) outEl.innerHTML = `<span role="status">${level === "inference" ? "Đang hỏi thử, chờ câu trả lời…" : "Đang kết nối và tải danh sách mô hình…"}</span>`;
        try {
          await API.post(`/api/v2/me/ai-connections/${encodeURIComponent(cid)}/test`, { level, confirm_cost: true });
          UI.showToast(level === "inference" ? "Mô hình trả lời đúng. Kết nối AI dùng được." : "Kết nối được. Chọn mô hình rồi bấm Hỏi thử một câu.", "success");
        } catch (err) { UI.showToast(err.message, "error"); }
        if (container.isConnected) reload("connections");
      };
      container.querySelectorAll("[data-test-level]").forEach(b => b.addEventListener("click", () => {
        const { connId, testLevel } = b.dataset;
        if (testLevel !== "inference") { runTest(connId, testLevel); return; }
        UI.confirmDialog("Hỏi thử một câu?", "Hệ thống gửi một phép tính ngắn tới mô hình đã chọn. Nhà cung cấp có thể tính một khoản phí rất nhỏ.", () => runTest(connId, testLevel), "Hỏi thử");
      }));
      if (opts && opts.verify) runTest(opts.verify, "connection"); // vừa lưu xong thì tải mô hình luôn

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
            UI.showToast("Đã lưu, áp dụng ngay cho mọi tài khoản.", "success");
          } catch (err) { UI.showToast(err.message, "error"); }
        });
      });
    } catch (err) {
      container.innerHTML = UI.errorState(err.message);
    }
  }

  global.PersonalAiView = { render: renderPersonalAiSettings };
})(window);
