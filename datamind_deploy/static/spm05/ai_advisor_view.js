/* SP-12A (Agent 1 & Agent 6): Sticky Independent-Scroll AI Investigation Workspace (Real LLM Only — Zero Fake Fallback) */
(function (global) {
  "use strict";

  const QUICK_PROMPTS = [
    "Giải thích sự cố này dựa trên bằng chứng hệ thống",
    "Những giả thuyết nguyên nhân gốc có bằng chứng là gì?",
    "Những báo cáo downstream nào chịu ảnh hưởng?",
    "Gợi ý câu lệnh SQL kiểm tra chỉ đọc",
    "Đề xuất phương án xử lý HITL có bước rollback",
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

  async function renderSidePanel(panelEl, inc, state, navigate, refreshFn) {
    abortActiveStream();
    panelEl.innerHTML = `<div class="ai-drawer-header"><strong>Trợ lý AI điều tra</strong></div><div class="ai-chat-history">${UI.skeletonBlock(4)}</div>`;

    const sessionAtRender = API.getSession();
    let conns = [];
    const org = "organization_gateway";
    let hasOrg = false;
    let convs = [];
    let sysEv = null;
    try {
      const [cData, cvData, seData] = await Promise.all([
        API.get("/api/v2/me/ai-connections"),
        API.get(`/api/v2/incidents/${encodeURIComponent(inc.incident_id)}/ai-conversations`),
        API.get(`/api/v2/incidents/${encodeURIComponent(inc.incident_id)}/system-evidence`),
      ]);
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

    const renderMessagesHtml = function (msgs) {
      if (usingOrg) return '<div class="state-box">Cổng AI tổ chức · Mỗi câu hỏi được gửi riêng cùng bằng chứng tổng hợp. Lịch sử cá nhân không được gửi.</div>';
      if (!hasConfiguredAi) {
        return `
          <div class="ai-unconfigured-box" id="aiUnconfiguredState">
            <strong>Chưa kết nối mô hình AI</strong>
            <p class="small muted">Thiết lập LLM để hỏi AI hoặc xem số liệu đã đo.</p>
            <div class="row-wrap">
              <button type="button" class="btn btn-primary" id="btnCtaSetupAi">Thiết lập AI</button>
              <button type="button" class="btn" id="btnViewSystemEvidenceOnly">Xem Bằng chứng hệ thống</button>
            </div>
          </div>`;
      }
      if (!msgs || !msgs.length) {
        return `
          <div class="state-box">
            <strong>Sẵn sàng điều tra ${UI.esc(inc.incident_id)}</strong>
            <p class="xs muted">Ngữ cảnh gửi lên LLM chỉ gồm bằng chứng tổng hợp thực tế đã lọc PII/bí mật (chế độ chỉ đọc). Hãy nhập câu hỏi hoặc chọn gợi ý bên dưới.</p>
          </div>`;
      }
      return msgs.map(function (m) {
        const isUser = m.role === "user";
        const isErr = !!m.error_code && m.error_code !== "CANCELLED";
        const cls = isErr ? "ai-msg ai-msg-error" : (isUser ? "ai-msg ai-msg-user" : "ai-msg ai-msg-assistant");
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
          </article>`;
      }).join("");
    };

    panelEl.innerHTML = `
      <div class="ai-resize-handle" id="aiResizeHandle" title="Kéo để thay đổi chiều rộng khung AI"></div>
      <div class="ai-drawer-header">
        <div class="ai-drawer-header-top">
          <div class="row-wrap">
            <h2 class="card-title">Trợ lý AI điều tra</h2>
            <span class="badge badge-info">Chỉ đọc</span>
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
          <button type="button" class="btn btn-sm" id="btnAiOpenSettings">Cấu hình AI</button>
        </div>
        <div class="row-wrap">
          <span class="xs muted">${sysEv.offline_only ? "Môi trường demo" : "Nguồn sự cố"} · ${UI.esc(inc.provenance || "Chưa xác định")}</span>
          <span class="xs muted" id="aiVerifyStatus"></span>
          <span class="xs muted" id="aiBaselineStatus"></span>
          <button type="button" class="btn btn-sm is-hidden" id="btnAiLatest">Tin nhắn mới nhất</button>
        </div>
      </div>

      <div class="ai-chat-history" id="aiChatHistory" tabindex="0" aria-label="Lịch sử hội thoại điều tra AI">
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
    scrollIfNotPinned();
    bindMessageInteractions(historyEl);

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
              bodyTarget.innerHTML = renderSafeMarkdown(streamedText, evLookup);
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
              bindMessageInteractions(assistantArt);
              const clearBtn = panelEl.querySelector("#btnAiClearConv");
              if (clearBtn) clearBtn.disabled = false;
            }
          }
        }
      } catch (err) {
        if (err && err.name === "AbortError") {
          bodyTarget.innerHTML = renderSafeMarkdown((streamedText || "") + "\n\n_(Đã dừng sinh phản hồi theo yêu cầu người dùng)_", evLookup);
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

  function openCreatePlanModal(inc, onDone) {
    const modal = UI.openModal("Đề xuất phương án xử lý (HITL)", `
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
        <label for="planRollback">Phương án Rollback (bắt buộc)</label>
        <input class="input" id="planRollback" placeholder="Mô tả điều kiện và cách khôi phục">
      </div>
      <label class="small"><input type="checkbox" id="planSubmitNow"> Gửi phê duyệt ngay (PENDING_APPROVAL)</label>
    `, `<button type="button" class="btn" data-close-modal>Hủy</button><button type="button" class="btn btn-primary" id="btnSavePlan">Lưu kế hoạch</button>`);

    modal.querySelector("#btnSavePlan").addEventListener("click", async function () {
      const steps = modal.querySelector("#planSteps").value.split("\n").map(function (x) { return x.trim(); }).filter(Boolean);
      try {
        await API.post(`/api/v2/incidents/${inc.incident_id}/plans`, {
          title: modal.querySelector("#planTitle").value,
          risk_level: modal.querySelector("#planRisk").value,
          steps: steps,
          rollback_plan: modal.querySelector("#planRollback").value,
          submit_for_approval: modal.querySelector("#planSubmitNow").checked,
        });
        UI.closeModal();
        UI.showToast("Đã tạo phương án xử lý HITL", "success");
        if (typeof onDone === "function") onDone();
      } catch (err) { UI.showToast(err.message, "error"); }
    });
  }

  function renderPlansTabHtml(inc, plans, act, user) {
    return `
      <section class="card stack-md">
        <div class="card-header">
          <h2 class="card-title">Phương án xử lý &amp; Phê duyệt Human-in-the-Loop (${plans.length})</h2>
          ${act.propose_plan ? `<button type="button" class="btn btn-sm btn-primary" id="btnTabNewPlan">+ Tạo phương án mới</button>` : ""}
        </div>
        ${!plans.length ? UI.emptyState("Chưa có phương án xử lý nào", "Sử dụng Trợ lý AI kết nối thật để điều tra rồi lập phương án gửi Data Owner phê duyệt.") : plans.map(function (pl) {
          const isProposer = pl.proposer_id === user.user_id;
          const canApprove = act.approve_plan && pl.state === "PENDING_APPROVAL" && !isProposer;
          const canSubmit = act.propose_plan && (pl.state === "DRAFT" || pl.state === "PROPOSED");
          const canSim = (user.permissions.indexOf("simulate_plan") >= 0) && pl.state === "APPROVED";
          return `<article class="card stack-sm">
            <div class="card-header">
              <strong>${UI.esc(pl.plan_id)} · ${UI.esc(pl.title)}</strong>
              ${UI.statusBadge(pl.state)}
            </div>
            <div class="xs muted">Người đề xuất: <strong>${UI.esc(pl.proposer_id)}</strong> · Người duyệt: <strong>${UI.esc(pl.approver_id || "Chưa duyệt")}</strong> · Rủi ro: ${UI.esc(pl.risk_level)}</div>
            <ol class="small">${(pl.steps || []).map(function (st) { return `<li>${UI.esc(String(st).replace(/^\d+\.\s*/, ""))}</li>`; }).join("")}</ol>
            <div class="small"><strong>Rollback:</strong> ${UI.esc(pl.rollback_plan)}</div>
            ${pl.decision_reason ? `<div class="small"><strong>Lý do phê duyệt / từ chối:</strong> ${UI.esc(pl.decision_reason)}</div>` : ""}
            ${pl.simulation_result ? `<div class="badge badge-pass">${UI.esc(pl.simulation_result.summary)}</div>` : ""}
            <div class="row-wrap">
              ${canSubmit ? `<button type="button" class="btn btn-sm btn-primary" data-plan-act="submit" data-plan-id="${UI.esc(pl.plan_id)}">Gửi phê duyệt</button>` : ""}
              ${canApprove ? `<button type="button" class="btn btn-sm btn-primary" data-plan-act="approve" data-plan-id="${UI.esc(pl.plan_id)}">Phê duyệt</button>` : ""}
              ${canApprove ? `<button type="button" class="btn btn-sm btn-danger" data-plan-act="reject" data-plan-id="${UI.esc(pl.plan_id)}">Từ chối</button>` : ""}
              ${canSim ? `<button type="button" class="btn btn-sm" data-plan-act="simulate" data-plan-id="${UI.esc(pl.plan_id)}">Chạy thử Dry-Run</button>` : ""}
              ${(pl.state === "PENDING_APPROVAL" && isProposer) ? `<span class="xs muted">Chính sách tách người lập &amp; người duyệt: chuyển sang Data Owner để duyệt.</span>` : ""}
            </div>
          </article>`;
        }).join("")}
      </section>
    `;
  }

  function bindPlansTab(container, inc, refreshFn) {
    const newBtn = container.querySelector("#btnTabNewPlan");
    if (newBtn) newBtn.addEventListener("click", function () { openCreatePlanModal(inc, refreshFn); });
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
            <h1>Trợ lý AI &amp; Hàng đợi Phê duyệt HITL</h1>
            <p class="page-subtitle">Tích hợp LLM cá nhân thật (chế độ chỉ đọc, lọc PII/bí mật, không tự sinh câu trả lời giả).</p>
          </div>
          <button type="button" class="btn btn-primary" id="btnHubOpenPersonalAi">Cài đặt Kết nối AI (${conns.length})</button>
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
          <h2 class="card-title">Danh sách phương án xử lý HITL (${plans.length})</h2>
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
