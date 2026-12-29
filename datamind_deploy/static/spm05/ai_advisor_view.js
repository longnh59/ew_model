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

  // DEC-65: AI chỉ đề nghị; nội dung ghi hiện đủ ở đây và chỉ ghi khi người dùng bấm cho phép.
  const PLAN_FIELDS_VI = { title: "Tiêu đề", summary: "Tóm tắt", hypothesis: "Giả thuyết nguyên nhân", steps: "Các bước", success_criteria: "Tiêu chí hoàn thành", stop_conditions: "Điều kiện dừng", rollback_plan: "Cách quay lui" };
  const WRITE_STATE_VI = { APPROVED: ["PASS", "Đã ghi"], REJECTED: ["INACTIVE", "Đã từ chối"], FAILED: ["FAIL", "Không ghi được"], APPLYING: ["WARN", "Đang ghi"] };

  function planValueHtml(key, v) {
    if (v == null || v === "" || (Array.isArray(v) && !v.length)) return '<span class="muted">(trống)</span>';
    if (key !== "steps") return UI.esc(v);
    const step = x => {
      const params = Object.entries(x.params || {}).map(([k, p]) => `${k} = ${typeof p === "object" ? JSON.stringify(p) : p === "" ? "(trống)" : p}`).join("; ");
      return `<li>${UI.esc(x.label || x)}${x.tool_code && x.tool_code !== "manual_review" ? ` <span class="mono xs muted">${UI.esc(x.tool_code)}${params ? " · " + UI.esc(params) : ""}</span>` : ""}${x.expected_output ? `<div class="xs muted">Cần đạt: ${UI.esc(x.expected_output)}</div>` : ""}</li>`;
    };
    return `<ol>${v.map(step).join("")}</ol>`;
  }

  const WRITE_BUTTON_VI = { create_plan: "Tạo bản nháp phương án", update_plan: "Cập nhật phương án", submit_plan: "Gửi phương án đi duyệt" };

  function writeRequestHtml(r, canWrite) {
    if (r.state !== "PENDING") {
      const [st, txt] = WRITE_STATE_VI[r.state] || ["UNKNOWN", r.state];
      return `<div class="write-card" data-write-state="${UI.esc(r.state)}"><div class="row-wrap">${UI.statusBadge(st, txt)}<span class="small">${UI.esc(r.action_label)} ${UI.esc(r.result.plan_id || "")}</span></div>${r.result.error ? `<div class="inline-error">${UI.esc(r.result.error)}</div>` : ""}</div>`;
    }
    const content = r.submit_content || r.payload; // gửi duyệt: hiện nguyên nội dung của bản sẽ gửi
    return `<div class="write-card stack-sm" data-write-state="PENDING">
      <strong>${UI.esc(r.action_label)}${r.plan_id ? " " + UI.esc(r.plan_id) : ""}: chờ bạn cho phép</strong>
      ${Object.keys(PLAN_FIELDS_VI).filter(k => k in content).map(k => `<div><div class="xs muted">${PLAN_FIELDS_VI[k]}</div>
        ${r.before && k in r.before ? `<div class="write-before"><span class="sr-only">Trước: </span>${planValueHtml(k, r.before[k])}</div>` : ""}
        <div class="${r.before ? "write-after" : ""}">${r.before ? '<span class="sr-only">Sau: </span>' : ""}${planValueHtml(k, content[k])}</div></div>`).join("")}
      ${r.expired ? '<div class="notice-box small">Sự cố đã đóng nên đề nghị này hết hiệu lực.</div>' : r.stale ? '<div class="notice-box small">Phương án đã có bản mới hơn bản AI đọc. Hãy bỏ qua và hỏi lại.</div>' : ""}
      ${canWrite ? `<div class="row-wrap"><button type="button" class="btn btn-sm btn-primary" data-write-decide="approve" data-write-id="${UI.esc(r.request_id)}" data-write-hash="${UI.esc(r.payload_hash)}" ${r.stale || r.expired ? "disabled" : ""}>${UI.esc(WRITE_BUTTON_VI[r.action] || r.action_label)}</button>
        <button type="button" class="btn btn-sm" data-write-decide="reject" data-write-id="${UI.esc(r.request_id)}" data-write-hash="${UI.esc(r.payload_hash)}">Bỏ qua đề xuất</button></div>` : '<div class="small muted">Tài khoản của bạn không có quyền đề xuất phương án.</div>'}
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

    // Mặc định chỉ hỏi đáp (""); tác tử có quyền đề nghị ghi phải do người dùng chọn
    if (!writes.can_write || !writes.agents.some(a => a.agent_id === state.selectedAgentId)) {
      state.selectedAgentId = "";
    }
    const writesOf = mid => writes.requests.filter(r => r.message_id === mid).map(r => writeRequestHtml(r, writes.can_write)).join("");

    const renderMessagesHtml = function (msgs) {
      if (usingOrg) return '<div class="state-box">Cổng AI tổ chức · Mỗi câu hỏi được gửi riêng cùng bằng chứng tổng hợp. Lịch sử cá nhân không được gửi.</div>';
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
            <strong>Sẵn sàng điều tra ${UI.esc(inc.incident_id)}</strong>
            <p class="xs muted">Ngữ cảnh gửi lên LLM chỉ gồm bằng chứng tổng hợp thực tế đã lọc PII/bí mật. Hãy nhập câu hỏi hoặc chọn gợi ý bên dưới.</p>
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
              <span>${isUser ? "Bạn" : UI.esc((m.provider_id || "LLM") + " · " + (m.model_id || ""))}</span>
              <span class="row-wrap">
                ${m.latency_ms != null ? `<span class="mono">${UI.esc(m.latency_ms)}ms</span>` : ""}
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
            <h2 class="card-title">Trợ lý AI điều tra</h2>
            <span class="badge badge-info" id="aiWriteMode"></span>
          </div>
          <div class="row-wrap">
            <button type="button" class="btn btn-sm" id="btnAiNewConv" ${hasConfiguredAi && !usingOrg ? "" : "disabled"} title="Tạo hội thoại mới">+ Mới</button>
            <button type="button" class="btn btn-sm" id="btnAiClearConv" title="Xóa hội thoại hiện tại" ${activeConv ? "" : "disabled"}>Xóa</button>
            <button type="button" class="btn btn-sm" id="btnAiFullscreen" title="Mở rộng / Thu nhỏ toàn màn hình">Toàn màn hình</button>
          </div>
        </div>
        <div class="ai-drawer-controls">
          <select class="select" id="aiDrawerConnSelect" aria-label="Chọn kết nối AI" ${hasConfiguredAi || hasOrg ? "" : "disabled"}>
            ${conns.length ? conns.map(function (c) {
              return `<option value="${UI.esc(c.connection_id)}" ${c.connection_id === selectedConnId ? "selected" : ""}>${UI.esc(c.name)} (${UI.esc(c.provider_id)} · ${UI.esc(c.model_id || "chưa chọn model")})</option>`;
            }).join("") : '<option value="">Chưa kết nối mô hình AI</option>'}
            ${hasOrg ? `<option value="organization_gateway" ${usingOrg ? "selected" : ""}>Cổng AI tổ chức</option>` : ""}
          </select>
          <select class="select" id="aiAgentSelect" aria-label="Chọn tác tử" ${hasConfiguredAi && !usingOrg ? "" : "disabled"}>
            <option value="">Chỉ hỏi đáp</option>
            ${writes.agents.map(a => `<option value="${UI.esc(a.agent_id)}" ${a.agent_id === state.selectedAgentId ? "selected" : ""}>${UI.esc(a.name)}</option>`).join("")}
          </select>
          <button type="button" class="btn btn-sm" id="btnAiOpenSettings">Cấu hình AI</button>
        </div>
        <div class="row-wrap">
          <span class="xs muted">${sysEv.offline_only ? "Môi trường demo" : "Nguồn sự cố"} · ${UI.esc(UI.originVi(inc.provenance) || "Chưa xác định")}</span>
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
        const r = await API.post(`/api/v2/ai/write-requests/${encodeURIComponent(btn.dataset.writeId)}/decision`, { decision: btn.dataset.writeDecide, payload_hash: btn.dataset.writeHash });
        UI.showToast(btn.dataset.writeDecide === "approve" ? `Đã ghi phương án ${r.plan_id}` : "Đã từ chối. Không có gì được ghi.", "success");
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
        ? "Xác minh: " + (c.inference_status || "UNVERIFIED") : "Chưa cấu hình";
    };
    panelEl.querySelector("#aiBaselineStatus").textContent = sysEv && sysEv.baseline
      ? "Lịch sử: " + sysEv.baseline.count + " kỳ (scheduler)" : "Lịch sử thống kê chưa xác minh";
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
            UI.showToast(`Đã tạo bản nháp ${res.plan_id} (phiên bản ${res.version || 1})`, "success");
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

      const chosenConn = usingOrg ? {provider_id: "Cổng AI tổ chức"} : conns.find(function (c) { return c.connection_id === selectedConnId; });
      if (!chosenConn) return;
      appendMsgNode("ai-msg ai-msg-user", "Bạn", `<div>${UI.esc(q)}</div>`);
      promptInp.value = "";
      sendBtn.disabled = true;
      stopBtn.classList.remove("is-hidden");

      const assistantArt = appendMsgNode(
        "ai-msg ai-msg-assistant",
        `${chosenConn.provider_id} · ${chosenConn.model_id || ""}`,
        '<span class="xs muted">Đang gửi ngữ cảnh thực tế tới nhà cung cấp LLM...</span>'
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
            throw new Error(result.error || "Cổng AI không trả về nội dung.");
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
              bodyTarget.innerHTML = `<strong>[${UI.esc(evObj.error_code || "LLM_ERROR")}]</strong> ${UI.esc(evObj.error || "Lỗi gọi nhà cung cấp LLM")}
                <div class="row-wrap"><button type="button" class="btn btn-sm" data-err-open-cfg>Kiểm tra Cài đặt AI</button></div>`;
              const errCfgBtn = bodyTarget.querySelector("[data-err-open-cfg]");
              if (errCfgBtn) errCfgBtn.addEventListener("click", function () { navigate("personal_ai_settings"); });
            } else if (evType === "done" && evObj.message) {
              const m = evObj.message;
              state.activeConversationId = evObj.conversation_id || state.activeConversationId;
              bodyTarget.innerHTML = renderSafeMarkdown(m.content || streamedText, evLookup);
              metaRight.innerHTML = `${m.latency_ms != null ? `<span class="mono">${UI.esc(m.latency_ms)}ms</span>` : ""} <button type="button" class="btn btn-ghost btn-sm" data-copy-msg="${UI.esc(m.content || streamedText)}">Sao chép</button>`;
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
  }

  function parseAllowlistSteps(rawText) {
    const allowed = ["check_registered_source", "remeasure_monitor_period", "verify_downstream_impact", "rerun_isolated_registered_job", "manual_review"];
    return String(rawText || "").split("\n").map(function (ln) {
      const t = ln.trim();
      if (!t) return null;
      if (t.indexOf("|") >= 0) {
        const parts = t.split("|");
        const code = parts[0].trim();
        const lbl = parts.slice(1).join("|").trim();
        return { tool_code: allowed.indexOf(code) >= 0 && code !== "manual_review" ? code : "manual_review", label: lbl || t };
      }
      return { tool_code: "manual_review", label: t };
    }).filter(Boolean);
  }

  function openPlanEditorModal(plan, onDone) {
    const stepsText = (plan.steps || []).map(function (st) {
      if (typeof st === "string") return st;
      return `${st.tool_code || "manual_review"} | ${st.label || ""}`;
    }).join("\n");
    const modal = UI.openModal(`Chỉnh sửa phương án ${plan.plan_id} (v${plan.version} · ${plan.state})`, `
      <div class="stack-sm">
        <div class="xs muted">Nguồn: <strong>${UI.esc(plan.source_kind || "MANUAL")}</strong> ${plan.source_message_id ? `(${UI.esc(plan.source_message_id)})` : ""} · Hash: <span class="mono">${UI.esc(String(plan.canonical_hash || "").slice(0, 12))}</span></div>
        <div class="form-group">
          <label for="edPlanTitle">Tiêu đề phương án</label>
          <input class="input" id="edPlanTitle" value="${UI.esc(plan.title || "")}">
        </div>
        <div class="form-group">
          <label for="edPlanHyp">Giả thuyết nguyên nhân (chưa xác minh)</label>
          <textarea class="textarea" id="edPlanHyp">${UI.esc(plan.hypothesis || "")}</textarea>
        </div>
        <div class="form-group">
          <label for="edPlanRisk">Mức độ rủi ro</label>
          <select class="select" id="edPlanRisk">
            <option value="LOW" ${plan.risk_level === "LOW" ? "selected" : ""}>Thấp</option>
            <option value="MEDIUM" ${plan.risk_level === "MEDIUM" ? "selected" : ""}>Trung bình</option>
            <option value="HIGH" ${plan.risk_level === "HIGH" ? "selected" : ""}>Cao</option>
          </select>
        </div>
        <div class="form-group">
          <label for="edPlanSteps">Các bước (định dạng: <code>tool_code | mô tả</code> — chỉ dùng công cụ allowlist)</label>
          <textarea class="textarea" id="edPlanSteps">${UI.esc(stepsText)}</textarea>
        </div>
        <div class="form-group">
          <label for="edPlanStop">Điều kiện dừng (bắt buộc trước khi gửi duyệt)</label>
          <input class="input" id="edPlanStop" value="${UI.esc(plan.stop_conditions || "")}" placeholder="Ví dụ: Dừng ngay nếu nguồn mất kết nối hoặc sai lệch tăng">
        </div>
        <div class="form-group">
          <label for="edPlanRollback">Cách khôi phục (bắt buộc trước khi gửi duyệt)</label>
          <input class="input" id="edPlanRollback" value="${UI.esc(plan.rollback_plan || "")}" placeholder="Mô tả điều kiện và cách khôi phục">
        </div>
      </div>
    `, `<button type="button" class="btn" data-close-modal>Đóng</button>
        <button type="button" class="btn" id="btnEdSaveDraft">Lưu nháp</button>
        <button type="button" class="btn btn-primary" id="btnEdSubmitApprove">Lưu và gửi duyệt</button>`);

    const parseSteps = function () {
      return parseAllowlistSteps(modal.querySelector("#edPlanSteps").value);
    };

    const doSave = async function (submitAfter) {
      const b1 = modal.querySelector("#btnEdSaveDraft");
      const b2 = modal.querySelector("#btnEdSubmitApprove");
      b1.disabled = true; b2.disabled = true;
      try {
        const upd = await API.patch(`/api/v2/plans/${encodeURIComponent(plan.plan_id)}`, {
          expected_version: plan.version,
          title: modal.querySelector("#edPlanTitle").value,
          hypothesis: modal.querySelector("#edPlanHyp").value,
          risk_level: modal.querySelector("#edPlanRisk").value,
          steps: parseSteps(),
          stop_conditions: modal.querySelector("#edPlanStop").value,
          rollback_plan: modal.querySelector("#edPlanRollback").value,
        });
        if (submitAfter) {
          await API.post(`/api/v2/plans/${encodeURIComponent(plan.plan_id)}/transition`, {
            action: "submit",
            expected_version: upd.plan.version,
            expected_hash: upd.plan.canonical_hash,
          });
          UI.showToast(`Đã lưu v${upd.plan.version} và gửi phê duyệt`, "success");
        } else {
          UI.showToast(`Đã lưu nháp ${plan.plan_id} v${upd.plan.version}`, "success");
        }
        UI.closeModal();
        if (typeof onDone === "function") onDone();
      } catch (err) {
        UI.showToast(err.message, "error");
        b1.disabled = false; b2.disabled = false;
      }
    };
    modal.querySelector("#btnEdSaveDraft").addEventListener("click", function () { doSave(false); });
    modal.querySelector("#btnEdSubmitApprove").addEventListener("click", function () { doSave(true); });
  }

  function openCreatePlanModal(inc, onDone) {
    const idemKey = "manual-" + inc.incident_id + "-" + Date.now() + "-" + Math.random().toString(36).slice(2, 8);
    const modal = UI.openModal("Đề xuất phương án xử lý", `
      <div class="form-group">
        <label for="planTitle">Tiêu đề phương án</label>
        <input class="input" id="planTitle" value="Khắc phục ${UI.esc(inc.asset_name)} và đo lại độc lập">
      </div>
      <div class="form-group">
        <label for="planRisk">Mức độ rủi ro</label>
        <select class="select" id="planRisk">
          <option value="LOW">Thấp</option>
          <option value="MEDIUM" selected>Trung bình</option>
          <option value="HIGH">Cao</option>
        </select>
      </div>
      <div class="form-group">
        <label for="planSteps">Các bước thực hiện (mỗi dòng 1 bước — chỉ đọc, không tự chạy SQL ghi)</label>
        <textarea class="textarea" id="planSteps" placeholder="Nhập các bước dựa trên bằng chứng của sự cố"></textarea>
      </div>
      <div class="form-group">
        <label for="planRollback">Cách khôi phục (bắt buộc khi gửi duyệt)</label>
        <input class="input" id="planRollback" placeholder="Mô tả điều kiện và cách khôi phục">
      </div>
      <label class="small"><input type="checkbox" id="planSubmitNow"> Gửi duyệt ngay — bỏ chọn để lưu nháp</label>
    `, `<button type="button" class="btn" data-close-modal>Hủy</button><button type="button" class="btn btn-primary" id="btnSavePlan">Lưu kế hoạch</button>`);

    const saveBtn = modal.querySelector("#btnSavePlan");
    saveBtn.addEventListener("click", async function () {
      const steps = parseAllowlistSteps(modal.querySelector("#planSteps").value);
      const submitNow = modal.querySelector("#planSubmitNow").checked;
      saveBtn.disabled = true;
      try {
        await API.post(`/api/v2/incidents/${inc.incident_id}/plans`, {
          title: modal.querySelector("#planTitle").value,
          risk_level: modal.querySelector("#planRisk").value,
          steps: steps,
          rollback_plan: modal.querySelector("#planRollback").value,
          submit_for_approval: submitNow,
          propose_now: submitNow,
          idempotency_key: idemKey,
        });
        UI.closeModal();
        UI.showToast(submitNow ? "Đã gửi phương án xử lý" : "Đã lưu bản nháp", "success");
        if (typeof onDone === "function") onDone();
      } catch (err) {
        UI.showToast(err.message, "error");
        saveBtn.disabled = false;
      }
    });
  }

  function renderStepStatusBadge(st) {
    const s = String(st || "UNKNOWN").toUpperCase();
    if (s === "FAILED") {
      return `<span class="badge badge-danger" data-status="FAILED">✕ Thất bại</span>`;
    }
    return UI.statusBadge(s);
  }

  function renderPlanStepItem(st) {
    if (typeof st === "string") return `<li>${UI.esc(st.replace(/^\d+\.\s*/, ""))}</li>`;
    const code = st.tool_code || "manual_review";
    const lbl = st.label || code;
    return `<li><span class="badge badge-info mono">${UI.esc(code)}</span> ${UI.esc(lbl)}</li>`;
  }

  function renderPlansTabHtml(inc, plans, act, user) {
    const perms = (user && user.permissions) || [];
    const canExec = perms.indexOf("execute_plan") >= 0;
    return `
      <section class="card stack-md">
        <div class="card-header">
          <h2 class="card-title">Phương án xử lý &amp; Phê duyệt Human-in-the-Loop (${plans.length})</h2>
          ${act.propose_plan ? `<button type="button" class="btn btn-sm btn-primary" id="btnTabNewPlan">+ Tạo phương án mới</button>` : ""}
        </div>
        ${!plans.length ? UI.emptyState("Chưa có phương án xử lý nào", "Sử dụng Trợ lý AI kết nối thật để điều tra rồi bấm 'Tạo phương án từ câu trả lời này', hoặc tạo thủ công.") : plans.map(function (pl) {
          const isProposer = pl.proposer_id === user.user_id;
          const canApprove = act.approve_plan && pl.state === "PENDING_APPROVAL" && !isProposer;
          const canSubmit = act.propose_plan && (pl.state === "DRAFT" || pl.state === "PROPOSED");
          const canEdit = act.propose_plan && inc.incident_status !== "RESOLVED" && inc.incident_status !== "CLOSED";
          const canSim = (perms.indexOf("simulate_plan") >= 0) && pl.state === "APPROVED";
          const canVerify = (perms.indexOf("remeasure_incident") >= 0 || perms.indexOf("approve_plan") >= 0) && (pl.state === "SIMULATED" || pl.state === "APPROVED") && inc.incident_status !== "RESOLVED";
          const canRunReal = canExec && (pl.state === "APPROVED" || pl.state === "SIMULATED") && inc.incident_status !== "RESOLVED";
          const shortHash = pl.canonical_hash ? String(pl.canonical_hash).slice(0, 12) : "—";
          const shortAppHash = pl.approved_hash ? String(pl.approved_hash).slice(0, 12) : "Chưa duyệt";
          const srcInfo = [pl.source_kind || "MANUAL", pl.source_model || "", pl.source_message_id || pl.source_request_id || ""].filter(Boolean).join(" · ");
          return `<article class="card stack-sm" data-plan-card="${UI.esc(pl.plan_id)}" data-plan-id="${UI.esc(pl.plan_id)}" data-plan-state="${UI.esc(pl.state)}" data-plan-version="${UI.esc(pl.version || 1)}">
            <div class="card-header">
              <strong>${UI.esc(pl.plan_id)} (v${UI.esc(pl.version || 1)}) · ${UI.esc(pl.title)}</strong>
              ${UI.statusBadge(pl.state)}
            </div>
            <div class="xs muted">
              Nguồn AI: <strong class="mono">${UI.esc(srcInfo)}</strong> ·
              Hash hiện tại: <span class="mono">${UI.esc(shortHash)}</span> ·
              Hash đã duyệt: <span class="mono">${UI.esc(shortAppHash)}</span>
            </div>
            <div class="xs muted">
              Người đề xuất: <strong>${UI.esc(pl.proposer_id)}</strong> ·
              Người duyệt: <strong>${UI.esc(pl.approver_id || "Chưa duyệt")}</strong>
              ${pl.approved_at ? ` (${UI.esc(pl.approved_at)})` : ""} ·
              Rủi ro: ${UI.esc(pl.risk_level)}
            </div>
            <ol class="small">${(pl.steps || []).map(renderPlanStepItem).join("")}</ol>
            ${pl.stop_conditions ? `<div class="small"><strong>Điều kiện dừng:</strong> ${UI.esc(pl.stop_conditions)}</div>` : ""}
            <div class="small"><strong>Cách khôi phục:</strong> ${UI.esc(pl.rollback_plan || "Chưa bổ sung (cần điền trước khi gửi duyệt)")}</div>
            ${pl.decision_reason ? `<div class="small"><strong>Lý do phê duyệt / từ chối:</strong> ${UI.esc(pl.decision_reason)}</div>` : ""}
            ${pl.simulation_result ? `<div class="badge badge-pass">${UI.esc(pl.simulation_result.summary || "Đã chạy Dry-Run")}</div>` : ""}
            <div class="row-wrap">
              <button type="button" class="btn btn-sm" data-plan-detail="${UI.esc(pl.plan_id)}">Chi tiết và tiến độ</button>
              ${canEdit ? `<button type="button" class="btn btn-sm" data-plan-edit="${UI.esc(pl.plan_id)}">Chỉnh sửa</button>` : ""}
              ${canSubmit ? `<button type="button" class="btn btn-sm btn-primary" data-plan-act="submit" data-plan-id="${UI.esc(pl.plan_id)}">Gửi phê duyệt</button>` : ""}
              ${canApprove ? `<button type="button" class="btn btn-sm btn-primary" data-plan-act="approve" data-plan-id="${UI.esc(pl.plan_id)}">Phê duyệt</button>` : ""}
              ${canApprove ? `<button type="button" class="btn btn-sm btn-danger" data-plan-act="reject" data-plan-id="${UI.esc(pl.plan_id)}">Từ chối</button>` : ""}
              ${canSim ? `<button type="button" class="btn btn-sm" data-plan-act="simulate" data-plan-id="${UI.esc(pl.plan_id)}">Mô phỏng</button>` : ""}
              ${canRunReal ? `<button type="button" class="btn btn-sm btn-primary" data-plan-execute="${UI.esc(pl.plan_id)}">Chạy tác vụ đã duyệt</button>` : ""}
              ${canVerify && pl.state === "SIMULATED" ? `<button type="button" class="btn btn-sm" data-plan-act="verify" data-plan-id="${UI.esc(pl.plan_id)}">Xác minh phục hồi</button>` : ""}
              ${(pl.state === "PENDING_APPROVAL" && isProposer) ? `<span class="xs muted">Chính sách tách người lập &amp; người duyệt: chuyển sang Data Owner để duyệt.</span>` : ""}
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
    const drawerHtml = `<div class="stack-sm">
      <div class="xs muted">
        Nguồn: <strong class="mono">${UI.esc(srcInfo)}</strong> ·
        Phiên bản: <strong>v${UI.esc(pl.version)}</strong> ·
        Hash: <span class="mono">${UI.esc(String(pl.canonical_hash || "").slice(0, 16))}</span> ·
        Approved Hash: <span class="mono">${UI.esc(pl.approved_hash ? String(pl.approved_hash).slice(0, 16) : "Chưa duyệt")}</span>
      </div>
      <div class="xs muted">
        Người lập: <strong>${UI.esc(pl.proposer_id)}</strong> ·
        Người duyệt: <strong>${UI.esc(pl.approver_id || "—")}</strong>
        ${pl.approved_at ? ` · Duyệt lúc: <span class="mono">${UI.esc(pl.approved_at)}</span>` : ""} ·
        Chat riêng KHÔNG chia sẻ cho người duyệt.
      </div>
      <div><strong>Giả thuyết AI (chưa xác minh):</strong><p class="small">${UI.esc(pl.hypothesis || "Không có")}</p></div>
      <div class="small"><strong>Cách khôi phục:</strong> ${UI.esc(pl.rollback_plan || "Chưa bổ sung")}</div>
      <div><strong>Thay đổi so với bản trước (${diffs.length}):</strong>
        <ul class="xs">${diffs.map(function (d) { return `<li><strong>${UI.esc(d.field)}</strong>: ${UI.esc(JSON.stringify(d.before))} &rarr; ${UI.esc(JSON.stringify(d.after))}</li>`; }).join("") || "<li>Bản đầu tiên</li>"}</ul>
      </div>
      <div><strong>Lịch sử &amp; tiến trình Agent (${runs.length}):</strong>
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
              <strong class="mono xs">${UI.esc(r.run_id)}</strong>
              ${renderStepStatusBadge(r.status)}
              <span class="badge badge-info mono" data-run-progress="${UI.esc(progText)}">Tiến độ: ${UI.esc(progText)}</span>
              <span class="badge badge-info mono">${UI.esc(r.mode)} · v${UI.esc(r.plan_version)} · #${UI.esc(r.attempt_count || 1)}</span>
            </div>
            <div class="xs muted">
              Trace: <span class="mono">${UI.esc(r.trace_id)}</span> · Actor: ${UI.esc(r.actor_id)}
              ${r.external_job_id ? ` · Job: <span class="mono">${UI.esc(r.external_job_id)}</span>` : ""}
            </div>
            <div class="xs muted mono">
              ${UI.esc(r.started_at || "Chờ claim")} &rarr; ${UI.esc(r.finished_at || "Đang chạy / Chờ")}
            </div>
            ${ev.blocked_reason || r.error_clean ? `<div class="badge badge-fail">${UI.esc(ev.blocked_reason || r.error_clean)}</div>` : ""}
            ${(bSnap || aSnap) ? `<div class="grid-2 xs">
              <div><strong>Trước chạy:</strong> ${bSnap ? UI.esc(`${bSnap.incident_status} / ${bSnap.recovery_status} · val=${bSnap.observed_value ?? "N/A"} (${bSnap.status || "—"})`) : "—"}</div>
              <div><strong>Sau chạy:</strong> ${aSnap ? UI.esc(`${aSnap.incident_status} / ${aSnap.recovery_status} · val=${aSnap.observed_value ?? "N/A"} (${aSnap.status || "—"})`) : "—"}</div>
            </div>` : ""}
            ${evIds.length ? `<div class="xs"><strong>Evidence IDs:</strong> <span class="mono">${UI.esc(evIds.join(", "))}</span></div>` : ""}
            ${unvDns.length ? `<div class="xs muted"><strong>Downstream chưa xác minh (${unvDns.length}):</strong> ${UI.esc(unvDns.join(", "))}</div>` : ""}
            <ul class="xs">${stepsList.map(function (sr) {
              return `<li data-step-id="${UI.esc(sr.step_id || "")}" data-step-status="${UI.esc(sr.status || "")}"><strong>${UI.esc(sr.step_id || "")} ${UI.esc(sr.tool_code)}</strong> ${renderStepStatusBadge(sr.status)} <span class="mono muted">${UI.esc(sr.started_at || "Chờ")} &rarr; ${UI.esc(sr.finished_at || "Chưa xong")}</span><br>${UI.esc(sr.detail || "")}</li>`;
            }).join("")}</ul>
            <div class="row-wrap">
              ${canManual ? `<button type="button" class="btn btn-sm btn-primary" data-run-confirm="${UI.esc(r.run_id)}" data-step-id="${UI.esc(awaitingStep.step_id || "")}">Xác nhận bước thủ công</button>` : ""}
              ${canCancel ? `<button type="button" class="btn btn-sm btn-danger" data-run-cancel="${UI.esc(r.run_id)}">Hủy tác vụ</button>` : ""}
              ${canReconcile ? `<button type="button" class="btn btn-sm btn-primary" data-run-reconcile="${UI.esc(r.run_id)}" data-step-id="${UI.esc(reconcileStep.step_id || "")}">Đối soát</button>` : ""}
              ${canRetry ? `<button type="button" class="btn btn-sm" data-run-retry="${UI.esc(r.run_id)}">Thử lại</button>` : ""}
            </div>
          </div>`;
        }).join("") : '<p class="xs muted">Chưa có lần chạy nào.</p>'}
      </div>
    </div>`;
    UI.openDrawer(`Phương án ${pl.plan_id} (v${pl.version}) · Tiến trình Agent`, drawerHtml);
    const drawerEl = document.querySelector(".drawer-body") || document.body;
    drawerEl.querySelectorAll("[data-run-confirm]").forEach(function (b) {
      b.addEventListener("click", function () {
        const rid = b.dataset.runConfirm;
        const sid = b.dataset.stepId;
        UI.confirmDialog("Xác nhận bước thủ công", `Xác nhận đã hoàn tất bước '${sid}' của lần chạy '${rid}'?`, async function () {
          try {
            await API.post(`/api/v2/plan-runs/${encodeURIComponent(rid)}/confirm-manual`, { step_id: sid, note: "Đã xác nhận trên giao diện vận hành" });
            UI.showToast(`Đã xác nhận bước ${sid}`, "success");
            await openPlanRunsDrawer(pid, refreshFn);
            if (typeof refreshFn === "function") refreshFn();
          } catch (err) { UI.showToast(err.message, "error"); }
        }, "Xác nhận");
      });
    });
    drawerEl.querySelectorAll("[data-run-cancel]").forEach(function (b) {
      b.addEventListener("click", function () {
        const rid = b.dataset.runCancel;
        UI.confirmDialog("Hủy tác vụ Agent", `Yêu cầu hủy lần chạy '${rid}'?`, async function () {
          try {
            await API.post(`/api/v2/plan-runs/${encodeURIComponent(rid)}/cancel`, {});
            UI.showToast(`Đã gửi yêu cầu hủy ${rid}`, "warn");
            await openPlanRunsDrawer(pid, refreshFn);
            if (typeof refreshFn === "function") refreshFn();
          } catch (err) { UI.showToast(err.message, "error"); }
        }, "Hủy tác vụ");
      });
    });
    drawerEl.querySelectorAll("[data-run-reconcile]").forEach(function (b) {
      b.addEventListener("click", function () {
        const rid = b.dataset.runReconcile;
        const sid = b.dataset.stepId || "";
        UI.confirmDialog("Đối soát trạng thái job ngoài", `Đối soát trạng thái thực tế bước '${sid || "cần đối soát"}' của lần chạy '${rid}' mà không chạy lặp?`, async function () {
          try {
            await API.post(`/api/v2/plan-runs/${encodeURIComponent(rid)}/reconcile`, { step_id: sid });
            UI.showToast(`Đã đối soát ${rid}`, "success");
            await openPlanRunsDrawer(pid, refreshFn);
            if (typeof refreshFn === "function") refreshFn();
          } catch (err) { UI.showToast(err.message, "error"); }
        }, "Đối soát");
      });
    });
    drawerEl.querySelectorAll("[data-run-retry]").forEach(function (b) {
      b.addEventListener("click", function () {
        const rid = b.dataset.runRetry;
        UI.confirmDialog("Thử lại lần chạy Agent", `Tạo lần chạy thử lại cho '${rid}' trên đúng phiên bản đã duyệt?`, async function () {
          try {
            await API.post(`/api/v2/plan-runs/${encodeURIComponent(rid)}/retry`, {});
            UI.showToast(`Đã xếp hàng thử lại từ ${rid}`, "success");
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
    container.querySelectorAll("[data-plan-execute]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        const pid = btn.dataset.planExecute;
        UI.confirmDialog("Xác nhận chạy tác vụ đã duyệt", `Thực thi kế hoạch '${pid}' đúng phiên bản đã duyệt? (Không tự đóng sự cố sau khi chạy.)`, async function () {
          try {
            const det = await API.get(`/api/v2/plans/${encodeURIComponent(pid)}`);
            const r = await API.post(`/api/v2/plans/${encodeURIComponent(pid)}/execute`, {
              expected_version: det.plan.version,
              expected_hash: det.plan.canonical_hash,
              confirm_execution: true,
              idempotency_key: "exec-" + pid + "-v" + det.plan.version + "-" + Date.now(),
            });
            UI.showToast(`Lần chạy ${(r.run && r.run.run_id) || pid}: ${(r.run && r.run.status) || "OK"}`, (r.run && r.run.status === "COMPLETED") ? "success" : "warn");
            refreshFn();
          } catch (err) { UI.showToast(err.message, "error"); }
        }, "Chạy tác vụ");
      });
    });
    container.querySelectorAll("[data-plan-act]").forEach(function (btn) {
      btn.addEventListener("click", async function () {
        const pid = btn.dataset.planId;
        const act = btn.dataset.planAct;
        if (act === "reject") {
          const m = UI.openModal("Từ chối kế hoạch " + pid, `
            <div class="form-group">
              <label for="rejReason">Lý do từ chối (bắt buộc)</label>
              <textarea class="textarea" id="rejReason" placeholder="Ghi rõ lý do kỹ thuật hoặc nghiệp vụ..."></textarea>
            </div>
          `, `<button type="button" class="btn" data-close-modal>Hủy</button><button type="button" class="btn btn-danger" id="btnConfirmRej">Xác nhận từ chối</button>`);
          m.querySelector("#btnConfirmRej").addEventListener("click", async function () {
            try {
              await API.post(`/api/v2/plans/${pid}/transition`, { action: "reject", reason: m.querySelector("#rejReason").value });
              UI.closeModal();
              UI.showToast("Đã từ chối kế hoạch " + pid, "warn");
              refreshFn();
            } catch (err) { UI.showToast(err.message, "error"); }
          });
          return;
        }
        try {
          await API.post(`/api/v2/plans/${pid}/transition`, { action: act, reason: act === "approve" ? "Đã xác nhận đủ bằng chứng và phương án rollback" : "" });
          UI.showToast("Đã cập nhật kế hoạch " + pid, "success");
          refreshFn();
        } catch (err) { UI.showToast(err.message, "error"); }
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
            <h1>Trợ lý AI &amp; Phương án chờ duyệt</h1>
            <p class="page-subtitle">Tích hợp LLM cá nhân thật (chế độ chỉ đọc, lọc PII/bí mật, không tự sinh câu trả lời giả).</p>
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
                <td><button type="button" class="btn btn-sm btn-primary" data-open-inc="${UI.esc(pl.incident_id)}">Chi tiết &amp; Duyệt</button></td>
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
    renderSidePanel,
    renderPlansTabHtml,
    bindPlansTab,
    openCreatePlanModal,
    renderHub: renderAiHub,
    abortActiveStream,
  };
})(window);
