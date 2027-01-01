/* SP-12A (Agent 1 & Agent 6): Sticky Independent-Scroll AI Investigation Workspace (Real LLM Only — Zero Fake Fallback) */
(function (global) {
  "use strict";

  const QUICK_PROMPTS = [
    "Giải thích sự cố này dựa trên bằng chứng hệ thống",
    "Những giả thuyết nguyên nhân gốc có bằng chứng là gì?",
    "Những báo cáo downstream nào chịu ảnh hưởng?",
    "Gợi ý câu lệnh SQL kiểm tra chỉ đọc",
    "Đề xuất phương án cần phê duyệt và cách khôi phục",
    "Điều kiện bắt buộc để xác minh phục hồi là gì?",
  ];

  let _activeAbortController = null;

  function abortActiveStream() {
    if (_activeAbortController) {
      try { _activeAbortController.abort(); } catch (_e) {}
      _activeAbortController = null;
    }
  }

  function renderSafeMarkdown(rawText, evidenceLookup) {
    const src = String(rawText || "");
    const parts = src.split(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g);
    let html = "";
    for (let i = 0; i < parts.length; i += 3) {
      const prose = parts[i] || "";
      if (prose.trim()) {
        const blocks = prose.split(/\n{2,}/);
        blocks.forEach(function (blk) {
          const lines = blk.split("\n").filter(function (l) { return l.trim().length > 0; });
          if (!lines.length) return;
          const isList = lines.every(function (l) { return /^\s*(?:[-*]|\d+\.)\s+/.test(l); });
          const fmtInline = function (lineStr) {
            let safe = UI.esc(lineStr);
            safe = safe.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
            safe = safe.replace(/`([^`]+)`/g, '<code class="ai-inline-code">$1</code>');
            safe = safe.replace(/\b(EV-[A-Za-z0-9_-]{3,40})\b/g, function (_m, eid) {
              const tip = (evidenceLookup && evidenceLookup[eid]) || "Mở chi tiết bằng chứng hệ thống";
              return `<button type="button" class="ai-ev-chip" data-ev-open="${UI.esc(eid)}" data-ev-desc="${UI.esc(tip)}">${UI.esc(eid)}</button>`;
            });
            return safe;
          };
          if (isList) {
            const ordered = /^\s*\d+\./.test(lines[0]);
            const tag = ordered ? "ol" : "ul";
            html += `<${tag}>` + lines.map(function (l) {
              return "<li>" + fmtInline(l.replace(/^\s*(?:[-*]|\d+\.)\s+/, "")) + "</li>";
            }).join("") + `</${tag}>`;
          } else {
            html += "<p>" + lines.map(fmtInline).join("<br>") + "</p>";
          }
        });
      }
      if (i + 2 < parts.length) {
        const lang = (parts[i + 1] || "text").toUpperCase();
        const codeText = parts[i + 2] || "";
        html += `
          <div class="ai-code-wrap">
            <div class="ai-code-head">
              <span class="mono">${UI.esc(lang)} · Chỉ đọc</span>
              <button type="button" class="btn btn-ghost btn-sm" data-copy-code="${UI.esc(codeText)}">Sao chép</button>
            </div>
            <pre class="ai-code-pre">${UI.esc(codeText)}</pre>
          </div>`;
      }
    }
    return `<div class="ai-md-body">${html || "<p></p>"}</div>`;
  }

  function bindMessageInteractions(rootEl) {
    rootEl.querySelectorAll("[data-ev-open]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        UI.openDrawer(
          "Bằng chứng hệ thống: " + btn.dataset.evOpen,
          `<p class="small">${UI.esc(btn.dataset.evDesc)}</p><p class="xs muted">Bằng chứng tổng hợp do Engine tính toán — không chứa dữ liệu dòng thô hay PII.</p>`
        );
      });
    });
    rootEl.querySelectorAll("[data-copy-code]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(btn.dataset.copyCode).then(function () {
            UI.showToast("Đã sao chép đoạn mã", "success");
          });
        }
      });
    });
    rootEl.querySelectorAll("[data-copy-msg]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(btn.dataset.copyMsg).then(function () {
            UI.showToast("Đã sao chép nội dung phản hồi", "success");
          });
        }
      });
    });
  }

  // Dữ liệu của sự cố đang mở, do trang sự cố đặt trước khi vẽ: tên bước, job sửa dữ liệu dùng được, tên người
  let ctx = { tools: [], repairs: [], name: id => id };
  function setContext(data) {
    const users = data.assignable_users || [];
    ctx = { tools: data.plan_tools || [], repairs: data.repair_options || [], name: id => (users.find(u => u.user_id === id) || {}).display_name || id };
  }
  const REPAIR = "rerun_isolated_registered_job";
  const toolVi = st => {
    if (st.tool_code === REPAIR) return "Sửa dữ liệu" + (ctx.repairs.find(j => j.job_code === (st.params || {}).job_code) ? ": " + ctx.repairs.find(j => j.job_code === st.params.job_code).name_vi : "");
    if (!st.tool_code || st.tool_code === "manual_review") return "Làm tay";
    return (ctx.tools.find(t => t.code === st.tool_code) || {}).label || st.tool_code;
  };
  // Một bước: việc gì, làm bằng cách nào, và với bước sửa dữ liệu thì nói rõ dữ liệu sẽ đổi ra sao
  function stepHtml(st) {
    if (typeof st === "string") return `<li>${UI.esc(st.replace(/^\d+\.\s*/, ""))}</li>`;
    const job = st.tool_code === REPAIR && ctx.repairs.find(j => j.job_code === (st.params || {}).job_code);
    return `<li><strong>${UI.esc(st.label || toolVi(st))}</strong>${toolVi(st) === st.label ? "" : ` <span class="badge ${st.tool_code === REPAIR ? "badge-warn" : "badge-info"}">${UI.esc(toolVi(st))}</span>`}
      ${job ? `<div class="small">${UI.esc(job.description)} Dữ liệu cũ được sao lưu trước khi sửa.</div>` : ""}
      ${st.expected_output ? `<div class="xs muted">Cần đạt: ${UI.esc(st.expected_output)}</div>` : ""}</li>`;
  }

  // DEC-65: AI chỉ đề nghị; nội dung ghi hiện đủ ở đây và chỉ ghi khi người dùng bấm cho phép.
  const PLAN_FIELDS_VI = { title: "Tiêu đề", summary: "Tóm tắt", hypothesis: "Nguyên nhân có thể (chưa xác minh)", steps: "Các bước", success_criteria: "Thế nào là xong", stop_conditions: "Khi nào phải dừng", rollback_plan: "Cách quay lại như cũ" };
  const WRITE_STATE_VI = { APPROVED: ["PASS", "Đã ghi"], REJECTED: ["INACTIVE", "Đã từ chối"], FAILED: ["FAIL", "Không ghi được"], APPLYING: ["WARN", "Đang ghi"] };

  function planValueHtml(key, v) {
    if (v == null || v === "" || (Array.isArray(v) && !v.length)) return '<span class="muted">(trống)</span>';
    return key !== "steps" ? UI.esc(v) : `<ol class="plan-steps">${v.map(stepHtml).join("")}</ol>`;
  }

  // Hai lựa chọn cho phép: ghi rồi gửi duyệt luôn (một lần bấm), hoặc chỉ ghi nháp để sửa thêm
  const WRITE_BUTTON_VI = { create_plan: ["Đồng ý và gửi duyệt", "Lưu nháp để sửa thêm"], update_plan: ["Đồng ý và gửi duyệt", "Chỉ cập nhật bản nháp"], submit_plan: ["Gửi duyệt", ""] };

  function writeRequestHtml(r, canWrite) {
    if (r.state !== "PENDING") {
      const [st, txt] = WRITE_STATE_VI[r.state] || ["UNKNOWN", r.state];
      return `<div class="write-card" data-write-state="${UI.esc(r.state)}"><div class="row-wrap">${UI.statusBadge(st, txt)}<span class="small">${UI.esc(r.action_label)} ${UI.esc(r.result.plan_id || "")}</span></div>${r.result.error ? `<div class="inline-error">${UI.esc(r.result.error)}</div>` : ""}</div>`;
    }
    if (r.expired) return `<div class="write-card" data-write-state="EXPIRED"><div class="row-wrap">${UI.statusBadge("DISABLED", "Hết hiệu lực")}<span class="small">${UI.esc(r.action_label)}. Sự cố đã đóng nên không cần trả lời đề nghị này.</span></div></div>`;
    const content = r.submit_content || r.payload; // gửi duyệt: hiện nguyên nội dung của bản sẽ gửi
    return `<div class="write-card stack-sm" data-write-state="PENDING">
      <strong>AI đề nghị: ${UI.esc(r.action_label.toLowerCase())}${r.plan_id ? " " + UI.esc(r.plan_id) : ""}. Bạn đồng ý không?</strong>
      ${Object.keys(PLAN_FIELDS_VI).filter(k => k in content).map(k => `<div><div class="xs muted">${PLAN_FIELDS_VI[k]}</div>
        ${r.before && k in r.before ? `<div class="write-before"><span class="sr-only">Trước: </span>${planValueHtml(k, r.before[k])}</div>` : ""}
        <div class="${r.before ? "write-after" : ""}">${r.before ? '<span class="sr-only">Sau: </span>' : ""}${planValueHtml(k, content[k])}</div></div>`).join("")}
      ${r.stale ? '<div class="notice-box small">Phương án đã có bản mới hơn bản AI đọc. Hãy bỏ qua và hỏi lại.</div>' : ""}
      ${canWrite ? `<div class="row-wrap">${(r.stale ? [] : WRITE_BUTTON_VI[r.action] || [r.action_label, ""]).map((t, i) => t && `<button type="button" class="btn btn-sm ${i ? "" : "btn-primary"}" data-write-decide="approve" ${i ? "" : "data-write-submit"} data-write-id="${UI.esc(r.request_id)}" data-write-hash="${UI.esc(r.payload_hash)}" ${r.stale || r.expired ? "disabled" : ""}>${UI.esc(t)}</button>`).join("")}
        <button type="button" class="btn btn-sm" data-write-decide="reject" data-write-id="${UI.esc(r.request_id)}" data-write-hash="${UI.esc(r.payload_hash)}">Bỏ qua</button></div>
        <div class="xs muted">Dữ liệu chưa thay đổi ở bước này. Phương án chỉ chạy sau khi một người khác duyệt.</div>` : '<div class="small muted">Tài khoản của bạn không có quyền đề xuất phương án.</div>'}
      <div class="inline-error" role="alert"></div>
    </div>`;
  }

  const visibleReply = text => String(text || "").replace(/```ew-write[\s\S]*$/, "\n\n_Đang soạn đề nghị ghi phương án…_");

  async function renderSidePanel(panelEl, inc, state, navigate, refreshFn) {
    abortActiveStream();
    panelEl.innerHTML = `<div class="ai-drawer-header"><strong>Trợ lý AI điều tra</strong></div><div class="ai-chat-history">${UI.skeletonBlock(4)}</div>`;

    const sessionAtRender = API.getSession();
    let conns = [];
    const org = "organization_gateway";
    let hasOrg = false;
    let convs = [];
    let sysEv = null;
    let writes = { requests: [], agents: [], can_write: false };
    try {
      const [cData, cvData, seData, wData] = await Promise.all([
        API.get("/api/v2/me/ai-connections"),
        API.get(`/api/v2/incidents/${encodeURIComponent(inc.incident_id)}/ai-conversations`),
        API.get(`/api/v2/incidents/${encodeURIComponent(inc.incident_id)}/system-evidence`),
        API.get(`/api/v2/incidents/${encodeURIComponent(inc.incident_id)}/ai-write-requests`),
      ]);
      writes = wData;
      conns = (cData.connections || []).filter(function (c) { return c.enabled; });
      hasOrg = cData.organization_gateway_available === true;
      convs = cvData.conversations || [];
      sysEv = seData;
      state.aiConnections = conns;
    } catch (err) {
      panelEl.innerHTML = `<div class="ai-drawer-header"><strong>Trợ lý AI điều tra</strong></div><div class="ai-chat-history">${UI.errorState(err.message)}</div>`;
      return;
    }

    const evLookup = {};
    ((sysEv && sysEv.observed_facts) || []).forEach(function (f) {
      evLookup[f.evidence_id] = f.text;
    });

    let activeConv = null;
    let selectedConnId = state.selectedAiConnId && conns.some(function (c) { return c.connection_id === state.selectedAiConnId; })
      ? state.selectedAiConnId
      : (conns[0] ? conns[0].connection_id : "");
    if (hasOrg && state.selectedAiConnId === org) selectedConnId = org;
    const usingOrg = selectedConnId === org;
    const matching = convs.filter(function (c) { return c.connection_id === selectedConnId; });
    activeConv = matching.find(function (c) { return c.conversation_id === state.activeConversationId; }) || matching[0] || null;
    state.activeConversationId = activeConv ? activeConv.conversation_id : null;
    if (usingOrg) {
      activeConv = null;
      state.activeConversationId = null;
    }
    state.selectedAiConnId = selectedConnId;
    const hasConfiguredAi = !!selectedConnId;

    const canProposePlan = !!(state.user && (state.user.permissions || []).indexOf("propose_plan") >= 0 && inc.incident_status !== "RESOLVED" && inc.incident_status !== "CLOSED");

    // Mặc định chỉ hỏi đáp (""); agent có quyền đề nghị ghi phải do người dùng chọn
    if (!writes.can_write || !writes.agents.some(a => a.agent_id === state.selectedAgentId)) {
      state.selectedAgentId = "";
    }
    const canAskPlan = canProposePlan && writes.can_write && !usingOrg && writes.agents.some(a => a.allowed_writes.includes("create_plan"));
    const writesOf = mid => writes.requests.filter(r => r.message_id === mid).map(r => writeRequestHtml(r, writes.can_write)).join("");

    const renderMessagesHtml = function (msgs) {
      if (usingOrg) return '<div class="state-box">AI Gateway tổ chức · Mỗi câu hỏi được gửi riêng cùng bằng chứng tổng hợp. Lịch sử cá nhân không được gửi.</div>';
      if (!hasConfiguredAi) {
        return `
          <div class="ai-unconfigured-box" id="aiUnconfiguredState">
            <strong>Chưa kết nối mô hình AI</strong>
            <p class="small muted">Thiết lập LLM để hỏi AI hoặc xem số liệu đã đo.</p>
            <div class="row-wrap">
              <button type="button" class="btn btn-primary" id="btnCtaSetupAi">Thiết lập AI</button>
              <button type="button" class="btn" id="btnViewSystemEvidenceOnly">Xem bằng chứng</button>
            </div>
          </div>`;
      }
      if (!msgs || !msgs.length) {
        return `
          <div class="state-box">
            <strong>Hỏi AI về sự cố này</strong>
            <p class="small muted">AI chỉ nhận số liệu tổng hợp, không nhận dòng dữ liệu thô hay thông tin cá nhân.</p>
            ${canAskPlan ? '<button type="button" class="btn btn-primary" data-ask-plan>Nhờ AI đề xuất cách sửa</button>' : ""}
          </div>`;
      }
      return msgs.map(function (m) {
        const isUser = m.role === "user";
        const isErr = !!m.error_code;
        const cls = (isErr && m.error_code !== "CANCELLED") ? "ai-msg ai-msg-error" : (isUser ? "ai-msg ai-msg-user" : "ai-msg ai-msg-assistant");
        const canDraftFromMsg = !isUser && !isErr && canProposePlan && m.message_id && String(m.content || "").trim().length > 0;
        return `
          <article class="${cls}">
            <div class="ai-msg-meta">
              <span>${isUser ? "Bạn" : UI.esc(m.model_id || "Trợ lý AI")}</span>
              <span class="row-wrap">
                ${m.latency_ms != null ? `<span>${UI.esc((m.latency_ms / 1000).toFixed(1))} giây</span>` : ""}
                ${!isUser ? `<button type="button" class="btn btn-ghost btn-sm" data-copy-msg="${UI.esc(m.content)}">Sao chép</button>` : ""}
              </span>
            </div>
            ${isUser ? `<div>${UI.esc(m.content)}</div>` : renderSafeMarkdown(m.content, evLookup)}
            ${m.write_error ? `<div class="inline-error">${UI.esc(m.write_error)}</div>` : ""}
            ${isUser ? "" : writesOf(m.message_id)}
            ${canDraftFromMsg && !writes.requests.some(r => r.message_id === m.message_id) ? `<div class="row-wrap"><button type="button" class="btn btn-sm" data-plan-from-msg="${UI.esc(m.message_id)}" data-plan-source-kind="personal_ai">Tạo phương án từ câu trả lời này</button></div>` : ""}
          </article>`;
      }).join("");
    };

    panelEl.innerHTML = `
      <div class="ai-resize-handle" id="aiResizeHandle" title="Kéo để thay đổi chiều rộng khung AI"></div>
      <div class="ai-drawer-header">
        <div class="ai-drawer-header-top">
          <div class="row-wrap">
            <h2 class="card-title">Trợ lý AI</h2>
            <span class="badge badge-info" id="aiWriteMode"></span>
          </div>
          <div class="row-wrap">
            <button type="button" class="btn btn-sm" id="btnAiOpenSettings">Cấu hình AI</button>
            ${UI.menu("Khác", `<button type="button" id="btnAiFullscreen">Toàn màn hình</button><button type="button" id="btnAiNewConv" ${hasConfiguredAi && !usingOrg ? "" : "disabled"}>Hội thoại mới</button><button type="button" id="btnAiClearConv" ${activeConv ? "" : "disabled"}>Xóa hội thoại này</button>`)}
          </div>
        </div>
        <div class="ai-drawer-controls">
          <select class="select" id="aiDrawerConnSelect" aria-label="Chọn kết nối AI" ${hasConfiguredAi || hasOrg ? "" : "disabled"}>
            ${conns.length ? conns.map(function (c) {
              return `<option value="${UI.esc(c.connection_id)}" ${c.connection_id === selectedConnId ? "selected" : ""}>${UI.esc(c.name)} (${UI.esc(c.model_id || "chưa chọn mô hình")})</option>`;
            }).join("") : '<option value="">Chưa kết nối mô hình AI</option>'}
            ${hasOrg ? `<option value="organization_gateway" ${usingOrg ? "selected" : ""}>AI Gateway tổ chức</option>` : ""}
          </select>
          <select class="select" id="aiAgentSelect" aria-label="Chọn agent" ${hasConfiguredAi && !usingOrg ? "" : "disabled"}>
            <option value="">Chỉ hỏi đáp</option>
            ${writes.agents.map(a => `<option value="${UI.esc(a.agent_id)}" ${a.agent_id === state.selectedAgentId ? "selected" : ""}>${UI.esc(a.name)}</option>`).join("")}
          </select>
        </div>
        <div class="row-wrap">
          ${sysEv.offline_only ? `<span class="xs muted">Môi trường demo · ${UI.esc(UI.originVi(inc.provenance) || "Chưa xác định")}</span>` : ""}
          <span class="xs muted" id="aiVerifyStatus"></span>
          <span class="xs muted" id="aiBaselineStatus"></span>
          <button type="button" class="btn btn-sm is-hidden" id="btnAiLatest">Tin nhắn mới nhất</button>
        </div>
      </div>

      <div class="ai-chat-history" id="aiChatHistory" tabindex="0" aria-label="Lịch sử hội thoại điều tra AI">
        ${writes.requests.filter(r => r.state === "PENDING" && !(activeConv && activeConv.messages.some(m => m.message_id === r.message_id))).map(r => writeRequestHtml(r, writes.can_write)).join("")}
        ${renderMessagesHtml(activeConv ? activeConv.messages : [])}
      </div>

      <div class="ai-drawer-composer">
        ${hasConfiguredAi ? `
        <div class="ai-quick-chips" aria-label="Gợi ý câu hỏi prompt">
          ${canAskPlan ? '<button type="button" class="btn btn-sm btn-primary" data-ask-plan>Đề xuất cách sửa</button>' : ""}
          ${QUICK_PROMPTS.map(function (q) {
            return `<button type="button" class="btn btn-sm" data-prompt-chip="${UI.esc(q)}">${UI.esc(q)}</button>`;
          }).join("")}
        </div>` : ""}
        <div class="ai-composer-row">
          <textarea class="textarea" id="aiPromptInput" rows="2" placeholder="${hasConfiguredAi ? "Nhập câu hỏi điều tra (Enter gửi, Shift+Enter xuống dòng)..." : "Cần thiết lập kết nối AI cá nhân trước khi trò chuyện..."}" ${hasConfiguredAi ? "" : "disabled"}></textarea>
          <button type="button" class="btn btn-primary" id="btnAiSend" ${hasConfiguredAi ? "" : "disabled"}>Gửi</button>
          <button type="button" class="btn btn-danger is-hidden" id="btnAiStop">Dừng</button>
        </div>
      </div>
    `;

    const historyEl = panelEl.querySelector("#aiChatHistory");
    const promptInp = panelEl.querySelector("#aiPromptInput");
    const sendBtn = panelEl.querySelector("#btnAiSend");
    const stopBtn = panelEl.querySelector("#btnAiStop");
    const connSel = panelEl.querySelector("#aiDrawerConnSelect");

    // Giữ vị trí đọc khi người dùng tự cuộn lên đọc lại lịch sử
    let userPinnedUp = false;
    const latestBtn = panelEl.querySelector("#btnAiLatest");
    latestBtn.addEventListener("click", function () {
      userPinnedUp = false;
      historyEl.scrollTop = historyEl.scrollHeight;
      latestBtn.classList.add("is-hidden");
    });
    const agentSel = panelEl.querySelector("#aiAgentSelect");
    const showWriteMode = () => {
      const a = usingOrg ? null : writes.agents.find(x => x.agent_id === agentSel.value);
      panelEl.querySelector("#aiWriteMode").textContent = a && a.allowed_writes.length && writes.can_write ? "Ghi khi bạn cho phép" : "Chỉ đọc";
    };
    agentSel.addEventListener("change", () => { state.selectedAgentId = agentSel.value; showWriteMode(); });
    showWriteMode();
    historyEl.addEventListener("click", async ev => {
      const btn = ev.target.closest("[data-write-decide]");
      if (!btn) return;
      const card = btn.closest(".write-card");
      card.querySelectorAll("button").forEach(b => { b.disabled = true; });
      try {
        const r = await API.post(`/api/v2/ai/write-requests/${encodeURIComponent(btn.dataset.writeId)}/decision`, { decision: btn.dataset.writeDecide, payload_hash: btn.dataset.writeHash, submit: "writeSubmit" in btn.dataset });
        if (btn.dataset.writeDecide !== "approve") UI.showToast("Đã bỏ qua đề nghị. Không có gì được ghi.", "success");
        else if (r.submit_error) UI.showToast(`Đã lưu nháp ${r.plan_id} nhưng chưa gửi duyệt được: ${r.submit_error} Bấm Chỉnh sửa để bổ sung.`, "warn");
        else UI.showToast(r.submitted || (r.request || {}).action === "submit_plan" ? `Đã gửi duyệt ${r.plan_id}. Chờ một người khác duyệt.` : `Đã lưu nháp ${r.plan_id}. Kiểm tra rồi gửi duyệt.`, "success");
        if (btn.dataset.writeDecide === "approve" && typeof refreshFn === "function") refreshFn("ai");
        else card.outerHTML = writeRequestHtml(r.request, writes.can_write);
      } catch (err) {
        card.querySelector(".inline-error").textContent = err.message;
        card.querySelectorAll("button").forEach(b => { b.disabled = false; });
      }
    });
    const showVerification = function () {
      const c = conns.find(function (item) { return item.connection_id === selectedConnId; });
      panelEl.querySelector("#aiVerifyStatus").textContent = usingOrg ? "Cổng tổ chức · Theo từng câu hỏi" : c
        ? (c.inference_status === "INFERENCE_VERIFIED" ? "Mô hình đã kiểm tra" : "Mô hình chưa kiểm tra") : "Chưa cấu hình";
    };
    panelEl.querySelector("#aiBaselineStatus").textContent = sysEv && sysEv.baseline
      ? "Có số đo của " + sysEv.baseline.count + " kỳ trước" : "Chưa có số đo của các kỳ trước";
    showVerification();
    historyEl.addEventListener("scroll", function () {
      const distFromBottom = historyEl.scrollHeight - historyEl.scrollTop - historyEl.clientHeight;
      userPinnedUp = distFromBottom > 48;
      latestBtn.classList.toggle("is-hidden", !userPinnedUp);
    });
    const scrollIfNotPinned = function () {
      if (!userPinnedUp) historyEl.scrollTop = historyEl.scrollHeight;
    };
    const bindDraftFromMsgButtons = function (scopeEl) {
      scopeEl.querySelectorAll("[data-plan-from-msg]").forEach(function (btn) {
        if (btn.dataset.boundDraft === "1") return;
        btn.dataset.boundDraft = "1";
        btn.addEventListener("click", async function () {
          const sk = btn.dataset.planSourceKind || "personal_ai";
          const mid = btn.dataset.planFromMsg;
          btn.disabled = true;
          try {
            const payload = { source_kind: sk, idempotency_key: "from-ai-" + mid };
            if (sk === "organization_gateway") payload.session_key = mid;
            else payload.message_id = mid;
            const res = await API.post(`/api/v2/incidents/${encodeURIComponent(inc.incident_id)}/plans/from-ai`, payload);
            UI.showToast(`Đã tạo bản nháp ${res.plan_id}. Kiểm tra các bước rồi gửi duyệt.`, "success");
            openPlanEditorModal(res.plan, function () { if (typeof refreshFn === "function") refreshFn("ai"); });
          } catch (err) {
            UI.showToast(err.message, "error");
          } finally {
            btn.disabled = false;
          }
        });
      });
    };

    scrollIfNotPinned();
    bindMessageInteractions(historyEl);
    bindDraftFromMsgButtons(historyEl);

    // Kéo thả đổi chiều rộng khung AI (mặc định 420px, kéo 340..680px)
    const handleEl = panelEl.querySelector("#aiResizeHandle");
    if (handleEl) {
      handleEl.addEventListener("mousedown", function (ev) {
        ev.preventDefault();
        handleEl.classList.add("dragging");
        const startX = ev.clientX;
        const startW = panelEl.getBoundingClientRect().width;
        const onMove = function (mv) {
          const nextW = Math.max(340, Math.min(680, Math.round(startW + (startX - mv.clientX))));
          document.documentElement.style.setProperty("--ai-drawer-w", nextW + "px");
        };
        const onUp = function () {
          handleEl.classList.remove("dragging");
          window.removeEventListener("mousemove", onMove);
          window.removeEventListener("mouseup", onUp);
        };
        window.addEventListener("mousemove", onMove);
        window.addEventListener("mouseup", onUp);
      });
    }

    // Header actions
    panelEl.querySelector("#btnAiOpenSettings").addEventListener("click", function () {
      navigate("personal_ai_settings");
    });
    const ctaSetup = panelEl.querySelector("#btnCtaSetupAi");
    if (ctaSetup) ctaSetup.addEventListener("click", function () { navigate("personal_ai_settings"); });
    const btnSysEv = panelEl.querySelector("#btnViewSystemEvidenceOnly");
    if (btnSysEv) btnSysEv.addEventListener("click", function () {
      if (typeof refreshFn === "function") refreshFn("evidence");
    });

    panelEl.querySelector("#btnAiFullscreen").addEventListener("click", function (ev) {
      const isFull = panelEl.classList.toggle("ai-drawer-fullscreen");
      ev.currentTarget.textContent = isFull ? "Thu nhỏ" : "Toàn màn hình";
    });

    if (connSel) connSel.addEventListener("change", function () {
      abortActiveStream();
      state.selectedAiConnId = connSel.value;
      state.activeConversationId = null;
      renderSidePanel(panelEl, inc, state, navigate, refreshFn);
    });

    panelEl.querySelector("#btnAiNewConv").addEventListener("click", async function () {
      abortActiveStream();
      try {
        const res = await API.post(`/api/v2/incidents/${encodeURIComponent(inc.incident_id)}/ai-conversations`, {
          connection_id: selectedConnId || null,
        });
        state.activeConversationId = res.conversation.conversation_id;
        renderSidePanel(panelEl, inc, state, navigate, refreshFn);
      } catch (err) { UI.showToast(err.message, "error"); }
    });

    panelEl.querySelector("#btnAiClearConv").addEventListener("click", function () {
      if (!activeConv) return;
      UI.confirmDialog("Xóa hội thoại điều tra AI", "Bạn có chắc muốn xóa cuộc hội thoại hiện tại? Lịch sử audit hệ thống vẫn được lưu giữ.", async function () {
        abortActiveStream();
        try {
          await API.del(`/api/v2/ai-conversations/${encodeURIComponent(activeConv.conversation_id)}`);
          state.activeConversationId = null;
          UI.showToast("Đã xóa hội thoại", "success");
          renderSidePanel(panelEl, inc, state, navigate, refreshFn);
        } catch (err) { UI.showToast(err.message, "error"); }
      }, "Xóa hội thoại");
    });

    const appendMsgNode = function (cls, metaLabel, bodyHtml) {
      const emptyBox = historyEl.querySelector(".state-box");
      if (emptyBox) emptyBox.remove();
      const art = document.createElement("article");
      art.className = cls;
      art.innerHTML = `<div class="ai-msg-meta"><span>${UI.esc(metaLabel)}</span><span class="ai-msg-meta-right"></span></div><div class="ai-msg-content">${bodyHtml}</div>`;
      historyEl.appendChild(art);
      scrollIfNotPinned();
      return art;
    };

    const sendPrompt = async function (text) {
      const q = String(text || "").trim();
      if (!q || !hasConfiguredAi || sendBtn.disabled || sessionAtRender !== API.getSession()) return;
      abortActiveStream();

      const chosenConn = usingOrg ? {provider_id: "AI Gateway tổ chức"} : conns.find(function (c) { return c.connection_id === selectedConnId; });
      if (!chosenConn) return;
      appendMsgNode("ai-msg ai-msg-user", "Bạn", `<div>${UI.esc(q)}</div>`);
      promptInp.value = "";
      sendBtn.disabled = true;
      stopBtn.classList.remove("is-hidden");

      const assistantArt = appendMsgNode(
        "ai-msg ai-msg-assistant",
        chosenConn.model_id || "Trợ lý AI",
        '<span class="small muted">AI đang đọc số liệu của sự cố…</span>'
      );
      const bodyTarget = assistantArt.querySelector(".ai-msg-content");
      const metaRight = assistantArt.querySelector(".ai-msg-meta-right");

      const ctrl = new AbortController();
      _activeAbortController = ctrl;
      let streamedText = "";

      try {
        const headers = { "Content-Type": "application/json", "Accept": "text/event-stream" };
        if (API.getSession()) headers["Authorization"] = "Bearer " + API.getSession();
        if (usingOrg) {
          headers.Accept = "application/json";
          const response = await fetch(`/api/v2/incidents/${encodeURIComponent(inc.incident_id)}/ai-diagnose`, {
            method: "POST", headers, signal: ctrl.signal,
            body: JSON.stringify({prompt_text: q, connection_id: org}),
          });
          const result = await response.json();
          if (ctrl.signal.aborted || !panelEl.isConnected || API.getSession() !== sessionAtRender) return;
          if (!response.ok || !result.advice || !result.advice.content) {
            throw new Error(result.error || "AI Gateway không trả về nội dung.");
          }
          bodyTarget.innerHTML = renderSafeMarkdown(result.advice.content, evLookup);
          if (canProposePlan && result.session_key) {
            const btnWrap = document.createElement("div");
            btnWrap.className = "row-wrap";
            btnWrap.innerHTML = `<button type="button" class="btn btn-sm" data-plan-from-msg="${UI.esc(result.session_key)}" data-plan-source-kind="organization_gateway">Tạo phương án từ câu trả lời này</button>`;
            assistantArt.appendChild(btnWrap);
            bindDraftFromMsgButtons(assistantArt);
          }
          return;
        }
        const resp = await fetch(`/api/v2/incidents/${encodeURIComponent(inc.incident_id)}/ai-chat/stream`, {
          method: "POST",
          headers: headers,
          signal: ctrl.signal,
          body: JSON.stringify({
            prompt_text: q,
            connection_id: selectedConnId || null,
            conversation_id: state.activeConversationId || null,
            agent_id: agentSel.value || null,
          }),
        });
        if (!resp.body) throw new Error("Trình duyệt không hỗ trợ đọc stream phản hồi");
        const reader = resp.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buf = "";

        while (true) {
          const chunk = await reader.read();
          if (chunk.done || ctrl.signal.aborted || !panelEl.isConnected || state.currentIncidentId !== inc.incident_id) break;
          buf += decoder.decode(chunk.value, { stream: true });
          const frames = buf.split("\n\n");
          buf = frames.pop() || "";
          for (let f = 0; f < frames.length; f++) {
            const lines = frames[f].split("\n");
            let evType = "message";
            let dataStr = "";
            lines.forEach(function (ln) {
              if (ln.startsWith("event:")) evType = ln.slice(6).trim();
              else if (ln.startsWith("data:")) dataStr += ln.slice(5).trim();
            });
            if (!dataStr) continue;
            let evObj = {};
            try { evObj = JSON.parse(dataStr); } catch (_e) { continue; }
            if (evType === "meta" && evObj.conversation_id) {
              state.activeConversationId = evObj.conversation_id;
            } else if (evType === "delta" && evObj.delta) {
              streamedText += evObj.delta;
              bodyTarget.innerHTML = renderSafeMarkdown(visibleReply(streamedText), evLookup);
              scrollIfNotPinned();
            } else if (evType === "error") {
              assistantArt.className = "ai-msg ai-msg-error";
              bodyTarget.innerHTML = `<strong title="${UI.esc(evObj.error_code || "LLM_ERROR")}">AI chưa trả lời được.</strong> ${UI.esc(evObj.error || "Kiểm tra kết nối AI rồi thử lại.")}
                <div class="row-wrap"><button type="button" class="btn btn-sm" data-err-open-cfg>Mở cài đặt AI</button></div>`;
              const errCfgBtn = bodyTarget.querySelector("[data-err-open-cfg]");
              if (errCfgBtn) errCfgBtn.addEventListener("click", function () { navigate("personal_ai_settings"); });
            } else if (evType === "done" && evObj.message) {
              const m = evObj.message;
              state.activeConversationId = evObj.conversation_id || state.activeConversationId;
              bodyTarget.innerHTML = renderSafeMarkdown(m.content || streamedText, evLookup);
              metaRight.innerHTML = `${m.latency_ms != null ? `<span>${UI.esc((m.latency_ms / 1000).toFixed(1))} giây</span>` : ""} <button type="button" class="btn btn-ghost btn-sm" data-copy-msg="${UI.esc(m.content || streamedText)}">Sao chép</button>`;
              if (m.write_request || m.write_error) {
                bodyTarget.insertAdjacentHTML("beforeend", m.write_request ? writeRequestHtml(m.write_request, writes.can_write) : `<div class="inline-error">${UI.esc(m.write_error)}</div>`);
              } else if (canProposePlan && m.message_id) {
                const btnWrap = document.createElement("div");
                btnWrap.className = "row-wrap";
                btnWrap.innerHTML = `<button type="button" class="btn btn-sm" data-plan-from-msg="${UI.esc(m.message_id)}" data-plan-source-kind="personal_ai">Tạo phương án từ câu trả lời này</button>`;
                assistantArt.appendChild(btnWrap);
                bindDraftFromMsgButtons(assistantArt);
              }
              bindMessageInteractions(assistantArt);
              const clearBtn = panelEl.querySelector("#btnAiClearConv");
              if (clearBtn) clearBtn.disabled = false;
            }
          }
        }
      } catch (err) {
        if (err && err.name === "AbortError") {
          bodyTarget.innerHTML = renderSafeMarkdown(visibleReply(streamedText) + "\n\n_(Đã dừng sinh phản hồi theo yêu cầu người dùng)_", evLookup);
        } else {
          assistantArt.className = "ai-msg ai-msg-error";
          bodyTarget.textContent = "Lỗi kết nối stream AI: " + (err ? err.message : "Không xác định");
        }
      } finally {
        if (_activeAbortController === ctrl) _activeAbortController = null;
        sendBtn.disabled = false;
        stopBtn.classList.add("is-hidden");
        scrollIfNotPinned();
      }
    };

    sendBtn.addEventListener("click", function () { sendPrompt(promptInp.value); });
    stopBtn.addEventListener("click", function () { abortActiveStream(); });
    promptInp.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" && !ev.shiftKey) {
        ev.preventDefault();
        sendPrompt(promptInp.value);
      }
    });
    panelEl.querySelectorAll("[data-prompt-chip]").forEach(function (chip) {
      chip.addEventListener("click", function () {
        promptInp.value = chip.dataset.promptChip;
        sendPrompt(chip.dataset.promptChip);
      });
    });
    // Một lần bấm: chọn agent được đề nghị ghi rồi gửi yêu cầu. Phương án vẫn chỉ được ghi khi người dùng đồng ý.
    const askPlan = () => {
      agentSel.value = (writes.agents.find(a => a.agent_id === "lap-phuong-an") || writes.agents.find(a => a.allowed_writes.includes("create_plan"))).agent_id;
      state.selectedAgentId = agentSel.value;
      showWriteMode();
      sendPrompt("Đọc bằng chứng của sự cố này, nêu nguyên nhân có thể và lập phương án sửa đầy đủ các bước, rồi đề nghị ghi phương án.");
    };
    panelEl.querySelectorAll("[data-ask-plan]").forEach(b => b.addEventListener("click", askPlan));
    if (state.aiAskPlan) { state.aiAskPlan = false; if (canAskPlan) askPlan(); }
  }

  // Soạn và sửa phương án dùng chung một biểu mẫu. Bước được chọn từ danh sách, không gõ mã công cụ.
  function openPlanForm(inc, plan, onDone) {
    const idemKey = "manual-" + (inc || plan).incident_id + "-" + Date.now() + "-" + Math.random().toString(36).slice(2, 8);
    const oneJob = ctx.repairs.length === 1 && ctx.repairs[0];
    const jobStep = j => ({ tool_code: REPAIR, label: j.name_vi, params: { job_code: j.job_code } });
    const measure = { tool_code: "remeasure_monitor_period", label: "Đo lại để biết đã phục hồi chưa", params: {} };
    let steps = plan ? (plan.steps || []).map(s => typeof s === "string" ? { tool_code: "manual_review", label: s, params: {} } : { ...s, tool_code: s.tool_code || "manual_review" })
      : [oneJob ? jobStep(oneJob) : { tool_code: "manual_review", label: "", params: {} }, measure];
    const p = plan || { title: `Khắc phục ${inc.asset_name}`, risk_level: "MEDIUM", stop_conditions: "Dừng khi một bước không thành công hoặc số đo xấu hơn trước.", rollback_plan: oneJob ? "Bấm Hoàn tác ở trang sự cố để trả lại dữ liệu đã sao lưu." : "" };
    const kinds = [...ctx.tools.filter(t => t.code !== REPAIR && t.code !== "manual_review").map(t => [t.code, t.label]), ["manual_review", "Việc làm tay (người thực hiện xác nhận)"]];
    const f = (id, name, label, v, helpText, area) => `<div class="form-group"><label for="${id}">${label}</label>${area ? `<textarea class="textarea" id="${id}" name="${name}" rows="2">${UI.esc(v || "")}</textarea>` : `<input class="input" id="${id}" name="${name}" value="${UI.esc(v || "")}">`}<span class="inline-error" data-err="${name}"></span>${UI.help(helpText)}</div>`;
    const modal = UI.openModal(plan ? `Sửa phương án ${plan.plan_id}` : "Lập phương án xử lý", `<form id="planForm" class="stack-md" novalidate>
      ${f("planTitle", "title", "Tên phương án", p.title)}
      <fieldset class="plain-fieldset stack-sm"><legend>Các bước, chạy lần lượt từ trên xuống</legend>
        <ol class="step-list" id="planSteps"></ol>
        <span class="inline-error" data-err="steps"></span>
        <button type="button" class="btn btn-sm" id="planAddStep">Thêm bước</button>
        ${ctx.repairs.length ? "" : UI.help("Bảng này chưa có job sửa dữ liệu, nên phần sửa phải làm tay. Quản trị viên thêm được ở Quản trị → Job sửa dữ liệu.")}
      </fieldset>
      ${f("planRollback", "rollback_plan", "Nếu kết quả không như ý thì quay lại bằng cách nào", p.rollback_plan, "Người duyệt đọc mục này trước khi đồng ý.", true)}
      <details ${plan ? "open" : ""}><summary>Thông tin thêm</summary><div class="stack-sm">
        ${f("planHyp", "hypothesis", "Nguyên nhân có thể", p.hypothesis, "", true)}
        ${f("planStop", "stop_conditions", "Khi nào phải dừng", p.stop_conditions)}
        <div class="form-group"><label for="planRisk">Mức rủi ro</label><select class="select" id="planRisk">${[["LOW", "Thấp: chỉ đọc và đo lại"], ["MEDIUM", "Trung bình: sửa một kỳ, hoàn tác được"], ["HIGH", "Cao: ảnh hưởng nhiều bảng hoặc khó hoàn tác"]].map(([k, t]) => `<option value="${k}" ${p.risk_level === k ? "selected" : ""}>${t}</option>`).join("")}</select></div>
      </div></details>
      <div class="inline-error" data-err="_" role="alert"></div></form>`,
    `<button type="button" class="btn" data-close-modal>Hủy</button><button type="button" class="btn" id="btnSavePlan">Lưu nháp</button><button type="submit" form="planForm" class="btn btn-primary" id="btnSubmitPlan">Gửi duyệt</button>`);
    const form = modal.querySelector("#planForm"), list = modal.querySelector("#planSteps");
    const kindOf = s => s.tool_code === REPAIR ? "job:" + (s.params || {}).job_code : s.tool_code;
    const draw = focusAt => {
      list.innerHTML = steps.map((s, i) => {
        const known = kindOf(s), opts = [...ctx.repairs.map(j => ["job:" + j.job_code, "Sửa dữ liệu: " + j.name_vi]), ...kinds];
        const job = ctx.repairs.find(j => "job:" + j.job_code === known);
        if (!opts.some(o => o[0] === known)) opts.unshift([known, toolVi(s) + " (không còn dùng được)"]);
        return `<li class="step-row" data-step="${i}"><div class="step-row-main">
          <select class="select" data-step-kind aria-label="Loại việc của bước ${i + 1}">${opts.map(([k, t]) => `<option value="${UI.esc(k)}" ${k === known ? "selected" : ""}>${UI.esc(t)}</option>`).join("")}</select>
          <input class="input" data-step-label value="${UI.esc(s.label || "")}" placeholder="Mô tả việc cần làm" aria-label="Mô tả bước ${i + 1}">
          ${job ? UI.help(UI.esc(job.description) + " Tự sao lưu trước khi sửa.") : ""}</div>
          <div class="step-row-act"><button type="button" class="icon-btn" data-step-up aria-label="Đưa bước ${i + 1} lên trên" ${i ? "" : "disabled"}>↑</button><button type="button" class="icon-btn" data-step-del aria-label="Bỏ bước ${i + 1}" ${steps.length > 1 ? "" : "disabled"}>✕</button></div></li>`;
      }).join("");
      if (focusAt != null) list.querySelector(`[data-step="${focusAt}"] [data-step-label]`)?.focus();
    };
    const at = ev => Number(ev.target.closest("[data-step]").dataset.step);
    list.addEventListener("input", ev => { if (ev.target.matches("[data-step-label]")) steps[at(ev)].label = ev.target.value; });
    list.addEventListener("change", ev => {
      if (!ev.target.matches("[data-step-kind]")) return;
      const i = at(ev), k = ev.target.value, job = ctx.repairs.find(j => "job:" + j.job_code === k);
      steps[i] = job ? jobStep(job) : { tool_code: k, label: k === "manual_review" ? "" : kinds.find(x => x[0] === k)[1], params: {} };
      if (job && !form.planRollback.value.trim()) form.planRollback.value = "Bấm Hoàn tác ở trang sự cố để trả lại dữ liệu đã sao lưu.";
      draw(i);
    });
    list.addEventListener("click", ev => {
      if (ev.target.closest("[data-step-up]")) { const i = at(ev); [steps[i - 1], steps[i]] = [steps[i], steps[i - 1]]; draw(i - 1); }
      if (ev.target.closest("[data-step-del]")) { steps.splice(at(ev), 1); draw(); }
    });
    modal.querySelector("#planAddStep").addEventListener("click", () => { steps.push({ tool_code: "manual_review", label: "", params: {} }); draw(steps.length - 1); });
    draw();

    const save = async submit => {
      const v = id => form.querySelector("#" + id).value.trim(), errs = {};
      if (!v("planTitle")) errs.title = "Đặt tên cho phương án.";
      if (steps.some(s => !String(s.label || "").trim())) errs.steps = "Ghi việc cần làm cho từng bước, hoặc bỏ bước trống.";
      if (submit && !v("planRollback")) errs.rollback_plan = "Cần ghi cách quay lại trước khi gửi duyệt.";
      if (submit && !v("planStop")) errs.stop_conditions = "Cần ghi khi nào phải dừng trước khi gửi duyệt.";
      UI.fieldErrors(form, errs);
      if (Object.keys(errs).length) return;
      const buttons = modal.querySelectorAll(".modal-footer button");
      buttons.forEach(b => { b.disabled = true; });
      const body = { title: v("planTitle"), hypothesis: v("planHyp"), risk_level: v("planRisk"), steps, stop_conditions: v("planStop"), rollback_plan: v("planRollback") };
      try {
        let pid = plan && plan.plan_id;
        if (plan) {
          const upd = await API.patch(`/api/v2/plans/${encodeURIComponent(pid)}`, { ...body, expected_version: plan.version });
          plan = upd.plan; // gửi duyệt lỗi thì lần bấm sau vẫn đúng phiên bản
          if (submit) await API.post(`/api/v2/plans/${encodeURIComponent(pid)}/transition`, { action: "submit", expected_version: plan.version, expected_hash: plan.canonical_hash });
        } else {
          pid = (await API.post(`/api/v2/incidents/${encodeURIComponent(inc.incident_id)}/plans`, { ...body, submit_for_approval: submit, propose_now: submit, idempotency_key: idemKey })).plan_id;
        }
        UI.closeModal();
        UI.showToast(submit ? `Đã gửi duyệt ${pid}. Chờ một người khác duyệt.` : `Đã lưu nháp ${pid}. Chưa ai duyệt được cho đến khi bạn gửi.`, "success");
        if (typeof onDone === "function") onDone();
      } catch (err) {
        buttons.forEach(b => { b.disabled = false; });
        UI.fieldErrors(form, { _: err.message });
      }
    };
    modal.querySelector("#btnSavePlan").addEventListener("click", () => save(false));
    form.addEventListener("submit", ev => { ev.preventDefault(); save(true); });
  }
  const openPlanEditorModal = (plan, onDone) => openPlanForm(null, plan, onDone);
  const openCreatePlanModal = (inc, onDone) => openPlanForm(inc, null, onDone);

  const renderStepStatusBadge = st => UI.statusBadge(st);
  const RISK_VI = { LOW: "Thấp", MEDIUM: "Trung bình", HIGH: "Cao" };
  const DONE_STEP = ["EXECUTED", "MANUAL_CONFIRMED", "PRECHECK_OK"];

  // Kết quả lần chạy gần nhất ngay trên thẻ phương án: từng bước ra sao, dừng ở đâu, cần làm gì tiếp
  function lastRunHtml(run) {
    if (!run) return "";
    const dry = run.mode === "DRY_RUN", done = run.steps.filter(s => DONE_STEP.includes(s.status)).length;
    const why = run.blocked_reason || run.error_clean;
    return `<section class="run-box stack-sm" data-last-run="${UI.esc(run.status)}"><div class="row-wrap"><strong>${dry ? "Xem trước (chưa thay đổi gì)" : "Lần chạy gần nhất"}</strong>${UI.statusBadge(run.status)}<span class="small muted">${done}/${run.steps.length} bước · ${UI.esc(UI.time(run.finished_at || run.started_at))}</span></div>
      <ul class="run-steps small">${run.steps.map(s => `<li>${renderStepStatusBadge(s.status)} <span><strong>${UI.esc(s.label || toolVi(s))}</strong>${s.detail ? `<br>${UI.esc(UI.plain(s.detail))}` : ""}</span></li>`).join("")}</ul>
      ${why && !run.steps.some(s => s.detail === why) ? `<div class="inline-error">${UI.esc(UI.plain(why))}</div>` : ""}</section>`;
  }

  function renderPlansTabHtml(inc, plans, act, user) {
    const perms = (user && user.permissions) || [];
    const isOpen = !["RESOLVED", "CLOSED"].includes(inc.incident_status);
    return `
      <section class="stack-md">
        <div class="card-header">
          <h2 class="card-title">Phương án xử lý (${plans.length})</h2>
          ${act.propose_plan ? `<button type="button" class="btn btn-sm" id="btnTabNewPlan">Tự lập phương án</button>` : ""}
        </div>
        ${!plans.length ? UI.emptyState("Chưa có phương án nào", act.propose_plan ? "Nhờ AI đề xuất ở khung bên phải, hoặc bấm Tự lập phương án." : "Kỹ sư dữ liệu hoặc người quản lý chất lượng sẽ lập phương án.") : plans.map(pl => {
          const id = UI.esc(pl.plan_id), mine = pl.proposer_id === user.user_id, st = pl.state, ready = ["APPROVED", "SIMULATED"].includes(st) && isOpen;
          const can = {
            approve: act.approve_plan && st === "PENDING_APPROVAL" && !mine, submit: act.propose_plan && ["DRAFT", "PROPOSED"].includes(st), edit: act.propose_plan && isOpen,
            simulate: perms.includes("simulate_plan") && st === "APPROVED" && isOpen, run: perms.includes("execute_plan") && ready,
            verify: (perms.includes("remeasure_incident") || perms.includes("approve_plan")) && st === "SIMULATED" && isOpen,
          };
          const wait = st === "PENDING_APPROVAL" && mine ? "Bạn là người lập nên cần một người khác duyệt." : st === "PENDING_APPROVAL" && !can.approve ? "Đang chờ chủ sở hữu dữ liệu duyệt." : ready && !can.run ? "Đã duyệt. Đội vận hành nền tảng sẽ chạy phương án." : "";
          const btn = (a, text, cls) => `<button type="button" class="btn btn-sm ${cls || ""}" data-plan-act="${a}" data-plan-id="${id}">${text}</button>`;
          const ran = (pl.last_run || {}).status === "COMPLETED" && pl.last_run.mode !== "DRY_RUN" && pl.last_run.plan_version === pl.version;
          const repairs = (pl.steps || []).some(s => s.tool_code === REPAIR);
          return `<article class="card stack-sm" data-plan-card="${id}" data-plan-id="${id}" data-plan-state="${UI.esc(st)}" data-plan-version="${UI.esc(pl.version || 1)}" data-plan-hash="${UI.esc(pl.canonical_hash || "")}">
            <div class="card-header"><div><strong>${UI.esc(pl.title)}</strong><div class="xs muted">${id} · ${String(pl.source_kind || "").includes("AI") ? "AI đề xuất, " : ""}${UI.esc(ctx.name(pl.proposer_id))} lập${pl.approver_id ? ` · ${UI.esc(ctx.name(pl.approver_id))} ${st === "REJECTED" ? "từ chối" : "duyệt"} ${UI.esc(pl.approved_at ? UI.time(pl.approved_at) : "")}` : ""}</div></div>${UI.statusBadge(st)}</div>
            <ol class="plan-steps">${(pl.steps || []).map(stepHtml).join("")}</ol>
            ${st === "REJECTED" && pl.decision_reason ? `<div class="notice-box small"><strong>Lý do từ chối:</strong> ${UI.esc(pl.decision_reason)}</div>` : ""}
            <div class="small"><span class="muted">Quay lại bằng cách:</span> ${UI.esc(pl.rollback_plan || "Chưa ghi. Cần có trước khi gửi duyệt.")}</div>
            ${pl.stop_conditions ? `<div class="small"><span class="muted">Dừng khi:</span> ${UI.esc(pl.stop_conditions)}</div>` : ""}
            <div class="small"><span class="muted">Rủi ro:</span> ${UI.esc(RISK_VI[pl.risk_level] || pl.risk_level)}</div>
            ${lastRunHtml(pl.last_run)}
            ${wait ? `<div class="small muted">${wait}</div>` : ""}
            <div class="row-wrap">
              ${can.submit ? btn("submit", "Gửi duyệt", "btn-primary") : ""}
              ${can.approve && perms.includes("execute_plan") ? `<button type="button" class="btn btn-sm btn-primary" data-plan-approve-run="${id}" ${repairs ? "data-repairs" : ""}>Duyệt và chạy</button>` : ""}
              ${can.approve ? btn("approve", "Duyệt", perms.includes("execute_plan") ? "" : "btn-primary") + btn("reject", "Từ chối") : ""}
              ${can.run ? `<button type="button" class="btn btn-sm ${ran ? "" : "btn-primary"}" data-plan-execute="${id}" ${repairs ? "data-repairs" : ""}>${ran ? "Chạy lại" : "Chạy phương án"}</button>` : ""}
              ${can.simulate ? btn("simulate", "Xem trước kết quả") : ""}
              ${can.verify ? btn("verify", "Xác minh phục hồi") : ""}
              ${can.edit ? `<button type="button" class="btn btn-sm" data-plan-edit="${id}">Chỉnh sửa</button>` : ""}
              <button type="button" class="btn btn-sm btn-ghost" data-plan-detail="${id}">Chi tiết và lịch sử chạy</button>
            </div>
          </article>`;
        }).join("")}
      </section>
    `;
  }

  async function openPlanRunsDrawer(pid, refreshFn) {
    const det = await API.get(`/api/v2/plans/${encodeURIComponent(pid)}`);
    const pl = det.plan;
    const diffs = det.diff_from_previous || [];
    const runs = det.runs || [];
    const srcInfo = [pl.source_kind || "MANUAL", pl.source_model || "", pl.source_message_id || pl.source_request_id || ""].filter(Boolean).join(" · ");
    const FIELD_VI = { ...PLAN_FIELDS_VI, risk_level: "Mức rủi ro" };
    const showVal = v => Array.isArray(v) ? v.map(x => x && x.label || String(x)).join("; ") : v == null || v === "" ? "(trống)" : String(v);
    const drawerHtml = `<div class="stack-sm">
      ${pl.hypothesis ? `<div><strong>Nguyên nhân có thể (chưa xác minh)</strong><p class="small">${UI.esc(pl.hypothesis)}</p></div>` : ""}
      ${diffs.length ? `<div><strong>Đã đổi so với bản trước</strong><ul class="small">${diffs.map(d => `<li><strong>${UI.esc(FIELD_VI[d.field] || d.field)}</strong>: ${UI.esc(showVal(d.before))} &rarr; ${UI.esc(showVal(d.after))}</li>`).join("")}</ul></div>` : ""}
      <details class="small"><summary>Thông tin kỹ thuật</summary>
        <div class="xs muted">Nguồn: <span class="mono">${UI.esc(srcInfo)}</span><br>Phiên bản: v${UI.esc(pl.version)} · Mã nội dung: <span class="mono">${UI.esc(String(pl.canonical_hash || "").slice(0, 16))}</span> · Mã đã duyệt: <span class="mono">${UI.esc(pl.approved_hash ? String(pl.approved_hash).slice(0, 16) : "chưa duyệt")}</span><br>Nội dung chat riêng với AI không chia sẻ cho người duyệt.</div>
      </details>
      <div class="stack-sm"><strong>Các lần chạy (${runs.length})</strong>
        ${runs.length ? runs.map(function (r) {
          const ev = r.evidence || {};
          const bSnap = ev.before_snapshot || null;
          const aSnap = ev.after_snapshot || null;
          const evIds = ev.evidence_ids || [];
          const unvDns = ev.unverified_downstreams || [];
          const awaitingStep = (r.steps_result || []).find(function (s) { return s.status === "AWAITING_MANUAL_CONFIRMATION"; });
          const reconcileStep = (r.steps_result || []).find(function (s) { return s.status === "NEEDS_RECONCILE"; });
          const canManual = r.status === "WAITING_MANUAL" && awaitingStep;
          const canCancel = (r.status === "QUEUED" || r.status === "RUNNING" || r.status === "WAITING_MANUAL" || r.status === "NEEDS_RECONCILE");
          const canReconcile = r.status === "NEEDS_RECONCILE" && reconcileStep;
          const canRetry = (r.status === "FAILED" || r.status === "UNVERIFIED" || r.status === "BLOCKED");
          const stepsList = r.steps_result || [];
          const totalN = ev.total_steps || stepsList.length;
          const doneN = ev.completed_steps != null ? ev.completed_steps : stepsList.filter(function (s) { return s.status === "EXECUTED" || s.status === "MANUAL_CONFIRMED" || s.status === "PRECHECK_OK"; }).length;
          const progText = ev.progress_text || `${doneN}/${totalN}`;
          return `<div class="card stack-sm" data-run-card="${UI.esc(r.run_id)}" data-run-id="${UI.esc(r.run_id)}" data-run-status="${UI.esc(r.status)}">
            <div class="row-wrap">
                            ${renderStepStatusBadge(r.status)}
              <span class="badge badge-info " data-run-progress="${UI.esc(progText)}">${UI.esc(progText)} bước</span>
              <span class="small muted">${r.mode === "DRY_RUN" ? "Xem trước" : "Chạy thật"} · ${UI.esc(ctx.name(r.actor_id))}</span>
            </div>
            <div class="xs muted">${UI.esc(r.started_at ? UI.time(r.started_at) : "Chờ đến lượt")} &rarr; ${UI.esc(r.finished_at ? UI.time(r.finished_at) : "chưa xong")}</div>
            ${ev.blocked_reason || r.error_clean ? `<div class="inline-error">${UI.esc(UI.plain(ev.blocked_reason || r.error_clean))}</div>` : ""}
            ${(bSnap && aSnap) ? `<div class="small">Số đo: ${UI.esc(bSnap.observed_value ?? "chưa có")} &rarr; <strong>${UI.esc(aSnap.observed_value ?? "chưa có")}</strong> ${UI.statusBadge(aSnap.recovery_status)}</div>` : ""}
            <details class="xs"><summary>Mã theo dõi</summary><span class="mono">${UI.esc([r.run_id, r.trace_id, r.external_job_id, ...evIds].filter(Boolean).join(" · "))}</span></details>
            ${unvDns.length ? `<div class="xs muted"><strong>Bảng downstream chưa kiểm tra (${unvDns.length}):</strong> ${UI.esc(unvDns.join(", "))}</div>` : ""}
            <ul class="xs">${stepsList.map(function (sr) {
              return `<li data-step-id="${UI.esc(sr.step_id || "")}" data-step-status="${UI.esc(sr.status || "")}">${renderStepStatusBadge(sr.status)} <strong>${UI.esc(sr.label || toolVi(sr))}</strong><br>${UI.esc(UI.plain(sr.detail || ""))}</li>`;
            }).join("")}</ul>
            <div class="row-wrap">
              ${canManual ? `<button type="button" class="btn btn-sm btn-primary" data-run-confirm="${UI.esc(r.run_id)}" data-step-id="${UI.esc(awaitingStep.step_id || "")}">Đã làm xong bước này</button>` : ""}
              ${canCancel ? `<button type="button" class="btn btn-sm btn-danger" data-run-cancel="${UI.esc(r.run_id)}">Hủy lần chạy</button>` : ""}
              ${canReconcile ? `<button type="button" class="btn btn-sm btn-primary" data-run-reconcile="${UI.esc(r.run_id)}" data-step-id="${UI.esc(reconcileStep.step_id || "")}">Đối soát</button>` : ""}
              ${canRetry ? `<button type="button" class="btn btn-sm" data-run-retry="${UI.esc(r.run_id)}">Thử lại</button>` : ""}
            </div>
          </div>`;
        }).join("") : '<p class="xs muted">Chưa có lần chạy nào.</p>'}
      </div>
    </div>`;
    UI.openDrawer(`${pl.title} · ${pl.plan_id}`, drawerHtml);
    const drawerEl = document.querySelector(".drawer-body") || document.body;
    drawerEl.querySelectorAll("[data-run-confirm]").forEach(function (b) {
      b.addEventListener("click", function () {
        const rid = b.dataset.runConfirm;
        const sid = b.dataset.stepId;
        UI.confirmDialog("Bước này đã làm xong?", "Phương án sẽ chạy tiếp bước sau ngay khi bạn xác nhận.", async function () {
          try {
            await API.post(`/api/v2/plan-runs/${encodeURIComponent(rid)}/confirm-manual`, { step_id: sid, note: "Đã xác nhận trên giao diện vận hành" });
            UI.showToast("Đã xác nhận. Phương án chạy tiếp các bước sau.", "success");
            await openPlanRunsDrawer(pid, refreshFn);
            if (typeof refreshFn === "function") refreshFn();
          } catch (err) { UI.showToast(err.message, "error"); }
        }, "Xác nhận");
      });
    });
    drawerEl.querySelectorAll("[data-run-cancel]").forEach(function (b) {
      b.addEventListener("click", function () {
        const rid = b.dataset.runCancel;
        UI.confirmDialog("Hủy lần chạy?", "Các bước chưa chạy sẽ không chạy nữa. Bước đã xong giữ nguyên kết quả.", async function () {
          try {
            await API.post(`/api/v2/plan-runs/${encodeURIComponent(rid)}/cancel`, {});
            UI.showToast("Đã hủy lần chạy.", "success");
            await openPlanRunsDrawer(pid, refreshFn);
            if (typeof refreshFn === "function") refreshFn();
          } catch (err) { UI.showToast(err.message, "error"); }
        }, "Hủy lần chạy");
      });
    });
    drawerEl.querySelectorAll("[data-run-reconcile]").forEach(function (b) {
      b.addEventListener("click", function () {
        const rid = b.dataset.runReconcile;
        const sid = b.dataset.stepId || "";
        UI.confirmDialog("Kiểm tra lại kết quả?", "Hệ thống đọc lại dữ liệu để biết bước này đã xong hay chưa. Không chạy lặp.", async function () {
          try {
            await API.post(`/api/v2/plan-runs/${encodeURIComponent(rid)}/reconcile`, { step_id: sid });
            UI.showToast("Đã kiểm tra lại. Xem kết quả từng bước bên dưới.", "success");
            await openPlanRunsDrawer(pid, refreshFn);
            if (typeof refreshFn === "function") refreshFn();
          } catch (err) { UI.showToast(err.message, "error"); }
        }, "Đối soát");
      });
    });
    drawerEl.querySelectorAll("[data-run-retry]").forEach(function (b) {
      b.addEventListener("click", function () {
        const rid = b.dataset.runRetry;
        UI.confirmDialog("Chạy lại?", "Chạy lại phương án từ đầu, đúng nội dung đã duyệt.", async function () {
          try {
            await API.post(`/api/v2/plan-runs/${encodeURIComponent(rid)}/retry`, {});
            UI.showToast("Đã chạy lại. Xem kết quả bên dưới.", "success");
            await openPlanRunsDrawer(pid, refreshFn);
            if (typeof refreshFn === "function") refreshFn();
          } catch (err) { UI.showToast(err.message, "error"); }
        }, "Thử lại");
      });
    });
  }

  function bindPlansTab(container, inc, refreshFn) {
    const newBtn = container.querySelector("#btnTabNewPlan");
    if (newBtn) newBtn.addEventListener("click", function () { openCreatePlanModal(inc, refreshFn); });
    container.querySelectorAll("[data-plan-edit]").forEach(function (btn) {
      btn.addEventListener("click", async function () {
        try {
          const det = await API.get(`/api/v2/plans/${encodeURIComponent(btn.dataset.planEdit)}`);
          openPlanEditorModal(det.plan, refreshFn);
        } catch (err) { UI.showToast(err.message, "error"); }
      });
    });
    container.querySelectorAll("[data-plan-detail]").forEach(function (btn) {
      btn.addEventListener("click", async function () {
        try {
          await openPlanRunsDrawer(btn.dataset.planDetail, refreshFn);
        } catch (err) { UI.showToast(err.message, "error"); }
      });
    });
    // Duyệt và chạy đúng bản đang hiện trên màn hình; ai sửa sau đó thì máy chủ từ chối thay vì chạy bản chưa ai đọc
    const seen = btn => { const d = btn.closest("[data-plan-card]").dataset; return { expected_version: Number(d.planVersion), expected_hash: d.planHash }; };
    const runPlan = async (pid, ver) => {
      const r = await API.post(`/api/v2/plans/${encodeURIComponent(pid)}/execute`, {
        ...ver, confirm_execution: true, idempotency_key: "exec-" + pid + "-v" + ver.expected_version + "-" + Date.now(),
      });
      const st = (r.run || {}).status;
      const [msg, kind] = { COMPLETED: ["Phương án đã chạy xong mọi bước. Xem kết quả ở thẻ phương án.", "success"], WAITING_MANUAL: ["Đang chờ người làm bước thủ công. Làm xong thì mở Chi tiết và xác nhận.", "warn"], QUEUED: ["Đã xếp hàng, phương án sẽ chạy ngay khi tới lượt.", "info"], RUNNING: ["Phương án đang chạy.", "info"], NEEDS_RECONCILE: ["Chưa biết chắc bước cuối đã xong chưa. Mở Chi tiết và bấm Đối soát.", "warn"] }[st]
        || ["Phương án dừng giữa chừng. " + UI.plain((r.run || {}).error_clean || "Xem bước bị lỗi ở thẻ phương án."), "error"];
      UI.showToast(msg, kind);
      refreshFn("ai");
    };
    const confirmRun = (pid, repairs, ver, before) => UI.confirmDialog(before ? "Duyệt và chạy phương án?" : "Chạy phương án?", repairs ? "Dữ liệu của kỳ lỗi sẽ được thay thật, sau khi đã sao lưu. Có thể hoàn tác ở trang sự cố." : "Các bước chạy lần lượt theo đúng nội dung đã duyệt. Dữ liệu nguồn không bị thay đổi.", async () => {
      try { if (before) await before(); await runPlan(pid, ver); } catch (err) { UI.showToast(err.message, "error"); refreshFn("ai"); }
    }, before ? "Duyệt và chạy" : "Chạy");
    container.querySelectorAll("[data-plan-execute]").forEach(btn => btn.addEventListener("click", () => confirmRun(btn.dataset.planExecute, "repairs" in btn.dataset, seen(btn))));
    container.querySelectorAll("[data-plan-approve-run]").forEach(btn => btn.addEventListener("click", () => {
      const pid = btn.dataset.planApproveRun;
      confirmRun(pid, "repairs" in btn.dataset, seen(btn), () => API.post(`/api/v2/plans/${pid}/transition`, { action: "approve", ...seen(btn), reason: "Đã đọc các bước và cách quay lại" }));
    }));
    container.querySelectorAll("[data-plan-act]").forEach(function (btn) {
      btn.addEventListener("click", async function () {
        const pid = btn.dataset.planId;
        const act = btn.dataset.planAct, ver = seen(btn);
        if (act === "reject") {
          const m = UI.openModal("Từ chối phương án " + pid, `
            <div class="form-group">
              <label for="rejReason">Cần sửa gì ở phương án này?</label>
              <textarea class="textarea" id="rejReason" placeholder="Ví dụ: ghi rõ cách quay lại nếu số dòng không khớp"></textarea><span class="inline-error" data-err="_" role="alert"></span>
            </div>
          `, `<button type="button" class="btn" data-close-modal>Hủy</button><button type="button" class="btn btn-danger" id="btnConfirmRej">Từ chối</button>`);
          m.querySelector("#btnConfirmRej").addEventListener("click", async function () {
            try {
              await API.post(`/api/v2/plans/${pid}/transition`, { action: "reject", ...ver, reason: m.querySelector("#rejReason").value });
              UI.closeModal();
              UI.showToast(`Đã từ chối ${pid}. Người lập sẽ thấy lý do và sửa lại.`, "success");
              refreshFn();
            } catch (err) { UI.fieldErrors(m, { _: err.message }); }
          });
          return;
        }
        try {
          await API.post(`/api/v2/plans/${pid}/transition`, { action: act, ...ver, reason: act === "approve" ? "Đã đọc các bước và cách quay lại" : "" });
          UI.showToast({ submit: "Đã gửi duyệt. Chờ một người khác duyệt.", approve: "Đã duyệt. Người vận hành có thể chạy phương án.", simulate: "Đã xem trước. Kết quả từng bước ở thẻ phương án, dữ liệu chưa thay đổi.", verify: "Đã xác minh phục hồi. Có thể đóng sự cố." }[act] || "Đã cập nhật phương án.", "success");
        } catch (err) { UI.showToast(err.message, "error"); }
        refreshFn();
      });
    });
  }

  async function renderAiHub(container, state, navigate) {
    container.innerHTML = UI.skeletonBlock(5);
    try {
      const [data, connData] = await Promise.all([
        API.get("/api/v2/ai/hub"),
        API.get("/api/v2/me/ai-connections"),
      ]);
      const plans = data.plans || [];
      const conns = connData.connections || [];
      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>Phương án và trợ lý AI</h1>
            <p class="page-subtitle">Phương án của mọi sự cố bạn xem được. Mở sự cố để duyệt, chạy hoặc hỏi AI.</p>
          </div>
          <button type="button" class="btn btn-primary" id="btnHubOpenPersonalAi">Kết nối AI (${conns.length})</button>
        </div>
        ${!conns.length ? `
          <section class="card">
            <div class="ai-unconfigured-box">
              <strong>Chưa kết nối mô hình AI cho tài khoản của bạn</strong>
              <p class="small muted">Thiết lập kết nối Cloud (OpenAI, Gemini, Claude, DeepSeek, OpenRouter) hoặc Self-Hosted (Ollama, LM Studio, vLLM, LiteLLM) tại Cài đặt cá nhân.</p>
              <button type="button" class="btn btn-primary" id="btnHubSetupAiCta">Thiết lập AI</button>
            </div>
          </section>` : ""}
        <section class="card stack-md">
          <h2 class="card-title">Danh sách phương án xử lý (${plans.length})</h2>
          ${!plans.length ? UI.emptyState("Chưa có phương án nào", "") : `
          <div class="table-wrap"><table class="data-table">
            <thead><tr><th scope="col">Mã kế hoạch</th><th scope="col">Sự cố</th><th scope="col">Nội dung</th><th scope="col">Người lập / Duyệt</th><th scope="col">Trạng thái</th><th scope="col">Mở</th></tr></thead>
            <tbody>${plans.map(function (pl) {
              return `<tr>
                <td class="mono">${UI.esc(pl.plan_id)}</td>
                <td class="mono">${UI.esc(pl.incident_id)}</td>
                <td>${UI.esc(pl.title)}</td>
                <td class="small">${UI.esc(pl.proposer_id)} / ${UI.esc(pl.approver_id || "—")}</td>
                <td>${UI.statusBadge(pl.state)}</td>
                <td><button type="button" class="btn btn-sm btn-primary" data-open-inc="${UI.esc(pl.incident_id)}">Mở</button></td>
              </tr>`;
            }).join("")}</tbody>
          </table></div>`}
        </section>
      `;
      container.querySelector("#btnHubOpenPersonalAi").addEventListener("click", function () { navigate("personal_ai_settings"); });
      const cta = container.querySelector("#btnHubSetupAiCta");
      if (cta) cta.addEventListener("click", function () { navigate("personal_ai_settings"); });
      container.querySelectorAll("[data-open-inc]").forEach(function (b) {
        b.addEventListener("click", function () { navigate("incident_detail", { incidentId: b.dataset.openInc, tab: "ai" }); });
      });
    } catch (err) { container.innerHTML = UI.errorState(err.message); }
  }

  global.AiAdvisorView = {
    setContext,
    renderSidePanel,
    renderPlansTabHtml,
    bindPlansTab,
    openCreatePlanModal,
    renderHub: renderAiHub,
    abortActiveStream,
  };
})(window);
