/* SP-M05 (Agent 6): Trợ lý AI dựa trên bằng chứng (Read-Only) & Vòng đời phê duyệt HITL 8 trạng thái */
(function (global) {
  "use strict";

  const QUICK_PROMPTS = [
    "Giải thích sự cố này",
    "Vì sao hệ thống phát cảnh báo?",
    "Nguyên nhân có khả năng cao nhất là gì?",
    "Những báo cáo nào bị ảnh hưởng?",
    "Có sự cố tương tự trước đây không?",
    "Tôi nên kiểm tra gì trước?",
    "Đề xuất phương án xử lý",
    "Làm sao xác minh dữ liệu đã phục hồi?",
  ];

  function renderAdviceCard(advice, sessionKey) {
    const s = advice.sections || {};
    const facts = s["2_confirmed_facts"] || [];
    const hyps = s["3_prioritized_hypotheses"] || [];
    const missing = s["5_missing_information"] || [];
    const impacts = s["6_impact_scope"] || [];
    const steps = s["7_investigation_steps"] || [];
    const remeds = s["8_proposed_remediation"] || [];
    const risks = s["9_risks"] || [];
    const recovs = s["10_recovery_conditions"] || [];

    return `
      <div class="stack-sm">
        <div class="badge ${advice.mode === "LOCAL_RULE_FALLBACK" ? "badge-warn" : "badge-info"}">${UI.esc(advice.mode_banner)}</div>
        <div class="small"><strong>1. Tóm tắt sự cố:</strong> ${UI.esc(s["1_summary"])}</div>
        <div>
          <strong class="small">2. Đã xác nhận bằng dữ liệu:</strong>
          ${facts.map(function (f) {
            return `<div class="small"><span class="badge badge-pass">Đã xác nhận</span> <button type="button" class="btn btn-ghost btn-sm mono" data-ev-popup="${UI.esc(f.evidence_id)}" data-ev-text="${UI.esc(f.text)}">${UI.esc(f.evidence_id)}</button> ${UI.esc(f.text)}</div>`;
          }).join("")}
        </div>
        <div>
          <strong class="small">3. Nguyên nhân khả dĩ &amp; 4. Bằng chứng hỗ trợ:</strong>
          ${hyps.map(function (h) {
            return `<div class="small"><span class="badge badge-warn">Giả thuyết #${h.rank}</span> ${UI.esc(h.cause)} <span class="xs muted">(${UI.esc((h.evidence_ids || []).join(", "))} · ${UI.esc(h.note)})</span></div>`;
          }).join("")}
        </div>
        <div>
          <strong class="small">5. Thông tin còn thiếu:</strong>
          <ul class="small">${missing.map(function (m) { return `<li><span class="badge badge-unknown">Chưa đủ dữ liệu</span> ${UI.esc(m)}</li>`; }).join("")}</ul>
        </div>
        <div class="small"><strong>6. Phạm vi ảnh hưởng:</strong> ${UI.esc(impacts.join(" · "))}</div>
        <div class="small"><strong>7. Các bước kiểm tra đề xuất:</strong><ol>${steps.map(function (x) { return `<li>${UI.esc(x)}</li>`; }).join("")}</ol></div>
        ${advice.readonly_inspection_sql ? `
        <div class="card stack-sm">
          <div class="row-wrap"><strong class="small">Truy vấn kiểm tra chỉ đọc (${UI.esc(advice.sql_dialect || "sqlite")})</strong><span class="badge badge-pass">Không tự thực thi</span></div>
          <pre class="mono xs">${UI.esc(advice.readonly_inspection_sql)}</pre>
        </div>` : ""}
        <div class="small"><strong>8. Phương án xử lý:</strong><ul>${remeds.map(function (r) { return `<li><span class="badge badge-info">${UI.esc(r.label)}</span> ${UI.esc(r.option)}</li>`; }).join("")}</ul></div>
        <div class="small"><strong>9. Rủi ro:</strong><ul>${risks.map(function (x) { return `<li>${UI.esc(x)}</li>`; }).join("")}</ul></div>
        <div class="small"><strong>10. Điều kiện xác nhận phục hồi:</strong><ul>${recovs.map(function (x) { return `<li>${UI.esc(x)}</li>`; }).join("")}</ul></div>
        <div class="small"><strong>11. Hành động cần phê duyệt:</strong> ${UI.esc(s["11_approval_required"])}</div>
        ${sessionKey ? `
        <div class="row-wrap">
          <span class="xs muted">Phản hồi chất lượng AI:</span>
          <button type="button" class="btn btn-sm" data-ai-fb="${UI.esc(sessionKey)}" data-fb-val="helpful">Hữu ích</button>
          <button type="button" class="btn btn-sm" data-ai-fb="${UI.esc(sessionKey)}" data-fb-val="needs_improvement">Cần cải thiện</button>
        </div>` : ""}
      </div>
    `;
  }

  function bindEvidenceAndFeedback(container) {
    container.querySelectorAll("[data-ev-popup]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        UI.openDrawer("Chi tiết bằng chứng " + btn.dataset.evPopup, `<p class="small">${UI.esc(btn.dataset.evText)}</p><p class="xs muted">Chỉ hiển thị số liệu tổng hợp, không có dữ liệu dòng thô hay PII.</p>`);
      });
    });
    container.querySelectorAll("[data-ai-fb]").forEach(function (btn) {
      btn.addEventListener("click", async function () {
        try {
          await API.post(`/api/v2/ai/sessions/${btn.dataset.aiFb}/feedback`, { rating: btn.dataset.fbVal });
          UI.showToast("Đã ghi nhận phản hồi chất lượng AI", "success");
        } catch (err) { UI.showToast(err.message, "error"); }
      });
    });
  }

  function renderSidePanel(panelEl, inc, aiHistory, refreshFn) {
    const latest = aiHistory && aiHistory.length ? aiHistory[0] : null;
    panelEl.innerHTML = `
      <div class="card-header">
        <h2 class="card-title">Trợ lý AI điều tra</h2>
        <span class="badge badge-info">Chỉ đọc</span>
      </div>
      <div class="xs muted">Trợ lý cục bộ — đang sử dụng dữ liệu mô phỏng. Không tự thực thi SQL ghi hoặc tự đóng sự cố.</div>
      <div class="row-wrap">
        ${QUICK_PROMPTS.map(function (q) {
          return `<button type="button" class="btn btn-sm" data-quick-q="${UI.esc(q)}">${UI.esc(q)}</button>`;
        }).join("")}
      </div>
      <div class="row-wrap">
        <button type="button" class="btn btn-sm btn-primary" id="btnRunAiNow">Phân tích ngay</button>
        <button type="button" class="btn btn-sm" id="btnSimAiOutage">Mô phỏng mất AI (Fallback)</button>
      </div>
      <div id="aiSideOutput">
        ${latest ? renderAdviceCard(latest.response, latest.session_key) : UI.emptyState("Chưa chạy phân tích AI", "Chọn một câu hỏi nhanh hoặc bấm 'Phân tích ngay'.")}
      </div>
    `;

    const runPrompt = async function (qText, outage) {
      const outEl = panelEl.querySelector("#aiSideOutput");
      outEl.innerHTML = UI.skeletonBlock(4);
      try {
        const r = await API.post(`/api/v2/incidents/${inc.incident_id}/ai-diagnose`, {
          prompt_text: qText, simulate_unavailable: !!outage,
        });
        outEl.innerHTML = renderAdviceCard(r.advice, r.session_key);
        bindEvidenceAndFeedback(outEl);
      } catch (err) {
        outEl.innerHTML = UI.errorState(err.message);
      }
    };

    panelEl.querySelectorAll("[data-quick-q]").forEach(function (b) {
      b.addEventListener("click", function () { runPrompt(b.dataset.quickQ, false); });
    });
    panelEl.querySelector("#btnRunAiNow").addEventListener("click", function () { runPrompt("Giải thích sự cố này và đề xuất phương án xử lý", false); });
    panelEl.querySelector("#btnSimAiOutage").addEventListener("click", function () { runPrompt("Kiểm tra chế độ fallback khi AI không khả dụng", true); });
    bindEvidenceAndFeedback(panelEl);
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
        <label for="planSteps">Các bước thực hiện (mỗi dòng 1 bước — chỉ dry-run trong SP-M05)</label>
        <textarea class="textarea" id="planSteps">1. Kiểm tra bằng chứng gốc và sao lưu snapshot phân vùng
2. Nạp bù phân vùng dữ liệu sạch trên luồng ETL chuẩn
3. Chạy đo lại độc lập và xác nhận phục hồi downstream</textarea>
      </div>
      <div class="form-group">
        <label for="planRollback">Phương án Rollback (bắt buộc)</label>
        <input class="input" id="planRollback" value="Khôi phục snapshot phân vùng trước thao tác trong vòng 5 phút">
      </div>
      <label class="small"><input type="checkbox" id="planSubmitNow" checked> Gửi phê duyệt ngay (PENDING_APPROVAL)</label>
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
        ${!plans.length ? UI.emptyState("Chưa có phương án xử lý nào", "Sử dụng Trợ lý AI để điều tra rồi tạo phương án gửi Data Owner phê duyệt.") : plans.map(function (pl) {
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
      const data = await API.get("/api/v2/ai/hub");
      const plans = data.plans || [];
      const sessions = data.sessions || [];
      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>Trợ lý AI &amp; Hàng đợi Phê duyệt HITL</h1>
            <p class="page-subtitle">Trợ lý cục bộ dựa trên bằng chứng — chỉ đọc, không gọi LLM bên ngoài, không tự sửa dữ liệu nguồn.</p>
          </div>
        </div>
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
        <section class="card stack-md">
          <h2 class="card-title">Lịch sử chẩn đoán AI (${sessions.length})</h2>
          ${!sessions.length ? UI.emptyState("Chưa có phiên chẩn đoán nào", "Mở một sự cố bất kỳ và bấm 'Trợ lý AI' để bắt đầu điều tra.") : `
          <div class="table-wrap"><table class="data-table">
            <thead><tr><th scope="col">Phiên</th><th scope="col">Sự cố</th><th scope="col">Câu hỏi</th><th scope="col">Chế độ</th><th scope="col">Đánh giá</th><th scope="col">Thời điểm</th></tr></thead>
            <tbody>${sessions.map(function (s) {
              return `<tr>
                <td class="mono">${UI.esc(s.session_key)}</td>
                <td><button type="button" class="btn btn-ghost btn-sm mono" data-open-inc="${UI.esc(s.incident_id)}">${UI.esc(s.incident_id)}</button></td>
                <td>${UI.esc(s.prompt_text)}</td>
                <td><span class="badge badge-info">${UI.esc(s.mode)}</span></td>
                <td>${UI.esc(s.feedback_rating || "Chưa đánh giá")}</td>
                <td class="xs muted">${UI.esc(s.created_at)}</td>
              </tr>`;
            }).join("")}</tbody>
          </table></div>`}
        </section>
      `;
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
  };
})(window);
