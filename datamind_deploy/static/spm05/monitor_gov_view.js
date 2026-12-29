/* SP-M05 (Agent 7): Cấu hình giám sát (Monitor Wizard 6 bước / 32 mẫu / 16 DQ) & Quản trị vận hành */
(function (global) {
  "use strict";

  const DQ_GOALS_VI = {
    "DQ-01": "Đúng hạn (Freshness)", "DQ-02": "Khối lượng (Volume)",
    "DQ-03": "Đầy đủ (Completeness)", "DQ-04": "Không trùng (Uniqueness)",
    "DQ-05": "Hợp lệ (Validity)", "DQ-06": "Nhất quán (Consistency)",
    "DQ-07": "Tham chiếu (Referential)", "DQ-08": "Phân phối (Drift)",
    "DQ-09": "Cấu trúc (Schema)", "DQ-10": "Pipeline Health",
    "DQ-11": "Đối soát (Reconciliation)", "DQ-12": "Ảnh hưởng Lineage",
    "DQ-13": "Timeliness", "DQ-14": "Độ phủ (Coverage)",
    "DQ-15": "Liên chỉ số (Cross-metric)", "DQ-16": "Data Contract",
  };

  function renderStructuredRuleFields(dqCode, ruleSpec) {
    const sp = ruleSpec || {};
    if (dqCode === "DQ-05") {
      const rt = sp.rule_type || "range";
      return `
        <div class="grid-2">
          <div class="form-group">
            <label for="rsRuleType">Loại quy tắc hợp lệ (Validity — KHÔNG nhập SQL tùy ý)</label>
            <select class="select" id="rsRuleType">
              <option value="range" ${rt === "range" ? "selected" : ""}>Khoảng giá trị (Range: min..max)</option>
              <option value="enum" ${rt === "enum" ? "selected" : ""}>Tập giá trị cho phép (Enum)</option>
              <option value="format" ${rt === "format" ? "selected" : ""}>Định dạng chuẩn (Format)</option>
              <option value="regex" ${rt === "regex" ? "selected" : ""}>Biểu thức chính quy (Regex)</option>
              <option value="business_rule" ${rt === "business_rule" ? "selected" : ""}>Quy tắc nghiệp vụ (So sánh hằng)</option>
              <option value="conditional_required" ${rt === "conditional_required" ? "selected" : ""}>Bắt buộc có điều kiện (Conditional Required)</option>
            </select>
          </div>
          <div class="form-group">
            <label for="rsWarnTh">Ngưỡng WARN / FAIL (tỷ lệ lỗi 0..1)</label>
            <div class="row-wrap">
              <input class="input" type="number" step="0.001" id="rsWarnTh" value="${UI.esc(sp.warn_threshold != null ? sp.warn_threshold : 0.01)}" aria-label="Ngưỡng WARN">
              <input class="input" type="number" step="0.001" id="rsFailTh" value="${UI.esc(sp.fail_threshold != null ? sp.fail_threshold : 0.05)}" aria-label="Ngưỡng FAIL">
            </div>
          </div>
          <div class="form-group">
            <label for="rsMinVal">Giá trị nhỏ nhất (min_val) / Giá trị so sánh</label>
            <input class="input" id="rsMinVal" value="${UI.esc(sp.min_val != null ? sp.min_val : 0)}" placeholder="0">
          </div>
          <div class="form-group">
            <label for="rsMaxVal">Giá trị lớn nhất (max_val)</label>
            <input class="input" id="rsMaxVal" value="${UI.esc(sp.max_val != null ? sp.max_val : 1000000000)}" placeholder="1000000000">
          </div>
          <div class="form-group">
            <label for="rsEnumVals">Danh sách Enum (phân tách dấu phẩy)</label>
            <input class="input" id="rsEnumVals" value="${UI.esc((sp.allowed_values || []).join(", "))}" placeholder="SUCCESS, PENDING, FAILED">
          </div>
          <div class="form-group">
            <label for="rsFormatName">Định dạng chuẩn / Regex</label>
            <input class="input mono" id="rsFormatName" value="${UI.esc(sp.format_name || sp.pattern || "iso_date")}" placeholder="iso_date / email / phone_vn / regex">
          </div>
          <div class="form-group">
            <label for="rsCondCol">Cột điều kiện (cho Conditional Required)</label>
            <input class="input mono" id="rsCondCol" value="${UI.esc(sp.cond_col || "")}" placeholder="tx_status">
          </div>
          <div class="form-group">
            <label for="rsCondVal">Giá trị điều kiện</label>
            <input class="input" id="rsCondVal" value="${UI.esc(sp.cond_val || "")}" placeholder="APPROVED">
          </div>
        </div>`;
    }
    if (dqCode === "DQ-06") {
      const ct = sp.consistency_type || "column_compare";
      return `
        <div class="grid-2">
          <div class="form-group">
            <label for="rsConsType">Loại kiểm tra nhất quán (Consistency)</label>
            <select class="select" id="rsConsType">
              <option value="column_compare" ${ct === "column_compare" ? "selected" : ""}>So sánh giữa 2 cột cùng bảng</option>
              <option value="date_order" ${ct === "date_order" ? "selected" : ""}>Kiểm tra logic ngày (start_date &lt;= end_date)</option>
              <option value="cross_table_compare" ${ct === "cross_table_compare" ? "selected" : ""}>So sánh giữa 2 bảng theo khóa</option>
              <option value="detail_vs_summary_sum" ${ct === "detail_vs_summary_sum" ? "selected" : ""}>Tổng chi tiết so với bảng tổng hợp</option>
            </select>
          </div>
          <div class="form-group">
            <label for="rsConsOp">Toán tử hợp lệ</label>
            <select class="select" id="rsConsOp">
              <option value="<=" ${(sp.op || "<=") === "<=" ? "selected" : ""}>&lt;=</option>
              <option value="=" ${sp.op === "=" ? "selected" : ""}>=</option>
              <option value=">=" ${sp.op === ">=" ? "selected" : ""}>&gt;=</option>
              <option value="<" ${sp.op === "<" ? "selected" : ""}>&lt;</option>
              <option value=">" ${sp.op === ">" ? "selected" : ""}>&gt;</option>
            </select>
          </div>
          <div class="form-group">
            <label for="rsLeftCol">Cột trái / Cột ngày bắt đầu</label>
            <input class="input mono" id="rsLeftCol" value="${UI.esc(sp.left_col || "created_at")}">
          </div>
          <div class="form-group">
            <label for="rsRightCol">Cột phải / Cột ngày kết thúc</label>
            <input class="input mono" id="rsRightCol" value="${UI.esc(sp.right_col || "updated_at")}">
          </div>
          <div class="form-group">
            <label for="rsTargetTbl">Bảng đối chiếu / Bảng tổng hợp (nếu có)</label>
            <input class="input mono" id="rsTargetTbl" value="${UI.esc(sp.target_table || "")}" placeholder="fct_tong_hop">
          </div>
          <div class="form-group">
            <label for="rsKeyCol">Cột khóa ghép bảng</label>
            <input class="input mono" id="rsKeyCol" value="${UI.esc(sp.key_col || "order_id")}">
          </div>
        </div>`;
    }
    if (dqCode === "DQ-07") {
      const rt = sp.ref_type || "foreign_key";
      return `
        <div class="grid-2">
          <div class="form-group">
            <label for="rsRefType">Loại toàn vẹn tham chiếu (Referential Integrity)</label>
            <select class="select" id="rsRefType">
              <option value="foreign_key" ${rt === "foreign_key" ? "selected" : ""}>Khóa ngoại (Foreign Key)</option>
              <option value="orphan_record" ${rt === "orphan_record" ? "selected" : ""}>Bản ghi mồ côi (Orphan Record)</option>
              <option value="missing_dimension" ${rt === "missing_dimension" ? "selected" : ""}>Thiếu bảng chiều (Missing Dimension)</option>
              <option value="late_arriving_dimension" ${rt === "late_arriving_dimension" ? "selected" : ""}>Dimension đến muộn (Late Arriving)</option>
            </select>
          </div>
          <div class="form-group">
            <label for="rsFkCol">Cột khóa ngoại (fk_col)</label>
            <input class="input mono" id="rsFkCol" value="${UI.esc(sp.fk_col || "customer_id")}">
          </div>
          <div class="form-group">
            <label for="rsRefTbl">Bảng tham chiếu (ref_table)</label>
            <input class="input mono" id="rsRefTbl" value="${UI.esc(sp.ref_table || "dim_customer")}">
          </div>
          <div class="form-group">
            <label for="rsRefCol">Cột khóa chính đích (ref_col)</label>
            <input class="input mono" id="rsRefCol" value="${UI.esc(sp.ref_col || "customer_id")}">
          </div>
        </div>`;
    }
    if (dqCode === "DQ-08") {
      const dm = sp.drift_mode || "categorical";
      return `
        <div class="grid-2">
          <div class="form-group">
            <label for="rsDriftMode">Chế độ histogram PSI</label>
            <select class="select" id="rsDriftMode">
              <option value="categorical" ${dm === "categorical" ? "selected" : ""}>Phân loại (Categorical bins)</option>
              <option value="numeric_bins" ${dm === "numeric_bins" ? "selected" : ""}>Số liên tục (Numeric bin edges cố định)</option>
            </select>
          </div>
          <div class="form-group">
            <label for="rsBaseVer">Phiên bản Baseline PSI</label>
            <input class="input mono" id="rsBaseVer" value="${UI.esc(sp.baseline_version || "v1.0")}">
          </div>
          <div class="form-group">
            <label for="rsWarnPsi">Ngưỡng WARN PSI</label>
            <input class="input" type="number" step="0.01" id="rsWarnPsi" value="${UI.esc(sp.warn_psi != null ? sp.warn_psi : 0.10)}">
          </div>
          <div class="form-group">
            <label for="rsFailPsi">Ngưỡng FAIL PSI</label>
            <input class="input" type="number" step="0.01" id="rsFailPsi" value="${UI.esc(sp.fail_psi != null ? sp.fail_psi : 0.25)}">
          </div>
        </div>`;
    }
    if (dqCode === "DQ-09") {
      const cm = sp.contract_mode || "backward_compatible";
      return `
        <div class="grid-2">
          <div class="form-group">
            <label for="rsSchemaMode">Chế độ kiểm soát Schema Drift</label>
            <select class="select" id="rsSchemaMode">
              <option value="backward_compatible" ${cm === "backward_compatible" ? "selected" : ""}>Tương thích ngược (Thêm cột nullable = WARN)</option>
              <option value="strict" ${cm === "strict" ? "selected" : ""}>Nghiêm ngặt (Mọi thay đổi cấu trúc = FAIL)</option>
            </select>
          </div>
          <div class="form-group">
            <label for="rsAllowAdd">Cho phép thêm cột nullable (Non-breaking)</label>
            <select class="select" id="rsAllowAdd">
              <option value="true" ${sp.allow_additive_nullable !== false ? "selected" : ""}>Có (WARN)</option>
              <option value="false" ${sp.allow_additive_nullable === false ? "selected" : ""}>Không (FAIL)</option>
            </select>
          </div>
        </div>`;
    }
    if (dqCode === "DQ-13") {
      return `
        <div class="grid-2">
          <div class="form-group">
            <label for="rsEventCol">Cột thời gian phát sinh sự kiện (event_time_col)</label>
            <input class="input mono" id="rsEventCol" value="${UI.esc(sp.event_time_col || "event_time")}">
          </div>
          <div class="form-group">
            <label for="rsIngestCol">Cột thời gian nạp dữ liệu (ingestion_time_col)</label>
            <input class="input mono" id="rsIngestCol" value="${UI.esc(sp.ingestion_time_col || "ingestion_time")}">
          </div>
          <div class="form-group">
            <label for="rsSlaDelay">Ngưỡng trễ SLA (phút)</label>
            <input class="input" type="number" id="rsSlaDelay" value="${UI.esc(sp.sla_delay_minutes != null ? sp.sla_delay_minutes : 60)}">
          </div>
          <div class="form-group">
            <label for="rsFailTh">Ngưỡng tỷ lệ đến muộn FAIL (0..1)</label>
            <input class="input" type="number" step="0.01" id="rsFailTh" value="${UI.esc(sp.fail_threshold != null ? sp.fail_threshold : 0.10)}">
          </div>
        </div>`;
    }
    if (dqCode === "DQ-15") {
      return `
        <div class="grid-2">
          <div class="form-group">
            <label for="rsAmtCol">Cột doanh thu / giá trị (amount_col)</label>
            <input class="input mono" id="rsAmtCol" value="${UI.esc(sp.amount_col || "amount")}">
          </div>
          <div class="form-group">
            <label for="rsNullCol">Cột kiểm tra NULL liên kết (null_check_col)</label>
            <input class="input mono" id="rsNullCol" value="${UI.esc(sp.null_check_col || "so_dinh_danh")}">
          </div>
          <div class="form-group">
            <label for="rsStatusCol">Cột trạng thái giao dịch (status_col)</label>
            <input class="input mono" id="rsStatusCol" value="${UI.esc(sp.status_col || "tx_status")}">
          </div>
          <div class="form-group">
            <label for="rsMinHistDays">Số ngày tối thiểu chống Cold-start</label>
            <input class="input" type="number" min="3" max="90" id="rsMinHistDays" value="${UI.esc(sp.min_history_days != null ? sp.min_history_days : 5)}">
          </div>
        </div>`;
    }
    if (dqCode === "DQ-16") {
      return `
        <div class="grid-2">
          <div class="form-group">
            <label for="rsContractVer">Phiên bản Data Contract</label>
            <input class="input mono" id="rsContractVer" value="${UI.esc(sp.contract_version || "1.0.0")}">
          </div>
          <div class="form-group">
            <label for="rsReqCols">Danh sách cột bắt buộc (phân tách dấu phẩy)</label>
            <input class="input mono" id="rsReqCols" value="${UI.esc((sp.required_columns || ["order_id", "amount", "observed_for"]).join(", "))}">
          </div>
          <div class="form-group">
            <label for="rsUkCol">Cột khóa duy nhất (unique_key_col)</label>
            <input class="input mono" id="rsUkCol" value="${UI.esc(sp.unique_key_col || "order_id")}">
          </div>
          <div class="form-group">
            <label for="rsSlaLag">SLA độ trễ tối đa của Contract (phút)</label>
            <input class="input" type="number" id="rsSlaLag" value="${UI.esc(sp.sla_max_lag_minutes != null ? sp.sla_max_lag_minutes : 120)}">
          </div>
        </div>`;
    }
    return `
      <div class="grid-2">
        <div class="form-group">
          <label for="rsWarnTh">Ngưỡng cảnh báo WARN</label>
          <input class="input" type="number" step="0.001" id="rsWarnTh" value="${UI.esc(sp.warn_threshold != null ? sp.warn_threshold : 0.01)}">
        </div>
        <div class="form-group">
          <label for="rsFailTh">Ngưỡng sự cố FAIL</label>
          <input class="input" type="number" step="0.001" id="rsFailTh" value="${UI.esc(sp.fail_threshold != null ? sp.fail_threshold : 0.05)}">
        </div>
        <div class="form-group">
          <label for="rsTargetTbl">Bảng đối chiếu đích (cho DQ-11 Reconciliation, nếu có)</label>
          <input class="input mono" id="rsTargetTbl" value="${UI.esc(sp.target_table || "")}" placeholder="fct_giao_dich">
        </div>
        <div class="form-group">
          <label for="rsExpSegs">Danh sách phân đoạn kỳ vọng (cho DQ-14, dấu phẩy)</label>
          <input class="input" id="rsExpSegs" value="${UI.esc((sp.expected_segments || []).join(", "))}" placeholder="HN, HCM, DN">
        </div>
      </div>`;
  }

  function captureStructuredRuleSpec(container, dqCode, prevSpec) {
    const sp = Object.assign({}, prevSpec || {});
    const valOf = function (id) { const el = container.querySelector("#" + id); return el ? el.value : null; };
    if (dqCode === "DQ-05") {
      if (valOf("rsRuleType") !== null) sp.rule_type = valOf("rsRuleType");
      if (valOf("rsWarnTh") !== null) sp.warn_threshold = Number(valOf("rsWarnTh"));
      if (valOf("rsFailTh") !== null) sp.fail_threshold = Number(valOf("rsFailTh"));
      if (valOf("rsMinVal") !== null && valOf("rsMinVal") !== "") sp.min_val = Number(valOf("rsMinVal"));
      if (valOf("rsMaxVal") !== null && valOf("rsMaxVal") !== "") sp.max_val = Number(valOf("rsMaxVal"));
      if (valOf("rsEnumVals") !== null && valOf("rsEnumVals").trim()) {
        sp.allowed_values = valOf("rsEnumVals").split(",").map(function (x) { return x.trim(); }).filter(Boolean);
      }
      const fmt = valOf("rsFormatName");
      if (fmt !== null && fmt.trim()) {
        if (sp.rule_type === "regex") sp.pattern = fmt.trim();
        else sp.format_name = fmt.trim();
      }
      if (valOf("rsCondCol")) sp.when_col = valOf("rsCondCol").trim();
      if (valOf("rsCondVal")) sp.when_value = valOf("rsCondVal").trim();
    } else if (dqCode === "DQ-06") {
      if (valOf("rsConsType")) sp.consistency_type = valOf("rsConsType");
      if (valOf("rsConsOp")) sp.op = valOf("rsConsOp");
      if (valOf("rsLeftCol")) sp.left_col = valOf("rsLeftCol").trim();
      if (valOf("rsRightCol")) sp.right_col = valOf("rsRightCol").trim();
      if (valOf("rsTargetTbl")) sp.target_table = valOf("rsTargetTbl").trim();
      if (valOf("rsKeyCol")) sp.key_col = valOf("rsKeyCol").trim();
    } else if (dqCode === "DQ-07") {
      if (valOf("rsRefType")) sp.ref_type = valOf("rsRefType");
      if (valOf("rsFkCol")) sp.fk_col = valOf("rsFkCol").trim();
      if (valOf("rsRefTbl")) sp.dim_table = valOf("rsRefTbl").trim();
      if (valOf("rsRefCol")) sp.dim_pk_col = valOf("rsRefCol").trim();
    } else if (dqCode === "DQ-08") {
      if (valOf("rsDriftMode")) sp.drift_mode = valOf("rsDriftMode");
      if (valOf("rsBaseVer")) sp.baseline_version = valOf("rsBaseVer").trim();
      if (valOf("rsWarnPsi") !== null) sp.warn_psi = Number(valOf("rsWarnPsi"));
      if (valOf("rsFailPsi") !== null) sp.fail_psi = Number(valOf("rsFailPsi"));
    } else if (dqCode === "DQ-09") {
      if (valOf("rsSchemaMode")) sp.contract_mode = valOf("rsSchemaMode");
      if (valOf("rsAllowAdd") !== null) sp.allow_additive_nullable = valOf("rsAllowAdd") === "true";
    } else if (dqCode === "DQ-13") {
      if (valOf("rsEventCol")) sp.event_time_col = valOf("rsEventCol").trim();
      if (valOf("rsIngestCol")) sp.ingestion_time_col = valOf("rsIngestCol").trim();
      if (valOf("rsSlaDelay") !== null) sp.sla_delay_minutes = Number(valOf("rsSlaDelay"));
      if (valOf("rsFailTh") !== null) sp.fail_threshold = Number(valOf("rsFailTh"));
    } else if (dqCode === "DQ-15") {
      if (valOf("rsAmtCol")) sp.amount_col = valOf("rsAmtCol").trim();
      if (valOf("rsNullCol")) sp.null_check_col = valOf("rsNullCol").trim();
      if (valOf("rsStatusCol")) sp.status_col = valOf("rsStatusCol").trim();
      if (valOf("rsMinHistDays") !== null) sp.min_history_days = Number(valOf("rsMinHistDays"));
    } else if (dqCode === "DQ-16") {
      if (valOf("rsContractVer")) sp.contract_version = valOf("rsContractVer").trim();
      if (valOf("rsReqCols")) sp.required_columns = valOf("rsReqCols").split(",").map(function (x) { return x.trim(); }).filter(Boolean);
      if (valOf("rsUkCol")) sp.unique_key_col = valOf("rsUkCol").trim();
      if (valOf("rsSlaLag") !== null) sp.sla_max_lag_minutes = Number(valOf("rsSlaLag"));
    } else {
      if (valOf("rsWarnTh") !== null) sp.warn_threshold = Number(valOf("rsWarnTh"));
      if (valOf("rsFailTh") !== null) sp.fail_threshold = Number(valOf("rsFailTh"));
      if (valOf("rsTargetTbl")) sp.target_table = valOf("rsTargetTbl").trim();
      if (valOf("rsExpSegs") && valOf("rsExpSegs").trim()) {
        sp.expected_segments = valOf("rsExpSegs").split(",").map(function (x) { return x.trim(); }).filter(Boolean);
      }
    }
    return sp;
  }

  async function renderMonitorConfig(container, state, navigate, opts) {
    container.innerHTML = UI.skeletonBlock(5);
    const subTab = (opts && opts.tab) || (opts && opts.openWizard ? "wizard" : (state.monitorTab || "list"));
    state.monitorTab = subTab;
    if (opts && opts.prefillAsset) state.wizard.asset_fqn = opts.prefillAsset;
    if (opts && opts.prefillAssetId) state.wizard.asset_id = opts.prefillAssetId;

    try {
      const data = await API.get("/api/v2/monitors");
      const mons = data.monitors || [];
      const tpls = data.templates || [];
      const assets = data.assets || [];
      const conns = data.connections || [];
      const dialectMatrix = data.dialect_matrix || {};
      const wiz = state.wizard;
      if (!wiz.asset_fqn && assets.length) {
        wiz.asset_fqn = assets[0].fqn;
        wiz.asset_id = assets[0].asset_id || "";
      }
      if (!wiz.conn_id && conns.length) {
        wiz.conn_id = conns[0].conn_id;
        wiz.db_type = conns[0].db_type || "sqlite";
      }

      const tabs = [
        ["list", "Danh sách Monitor (" + mons.length + ")"],
        ["wizard", "Trình hướng dẫn tạo Monitor (10 bước · 16 DQ)"],
        ["catalog", "32 Mẫu cảnh báo & 16 Nhóm DQ"],
      ];

      let body = "";
      if (subTab === "list") {
        body = `
          <section class="card">
            <div class="table-toolbar">
              <div class="toolbar-group">
                <span class="small muted">Monitor ở chế độ <strong>SHADOW</strong> không phát sinh thông báo vận hành.</span>
              </div>
              ${data.can_configure ? `<button type="button" class="btn btn-sm btn-primary" data-mon-tab="wizard">+ Tạo Monitor qua Wizard 10 bước</button>` : `<span class="badge badge-unknown">Chế độ chỉ đọc</span>`}
            </div>
            <div class="table-wrap"><table class="data-table">
              <thead><tr><th scope="col">Mã</th><th scope="col">Tên cảnh báo</th><th scope="col">Tài sản</th><th scope="col">Nhóm DQ</th><th scope="col">Chế độ</th><th scope="col">Phiên bản</th><th scope="col">Thao tác</th></tr></thead>
              <tbody>
                ${mons.map(function (m) {
                  return `<tr>
                    <td class="mono">${UI.esc(m.monitor_id)}</td>
                    <td><strong>${UI.esc(m.name_vi)}</strong><div class="xs muted">Mẫu: ${UI.esc(m.alert_code)} · Detector: ${UI.esc(m.detector)}</div></td>
                    <td class="mono xs">${UI.esc(m.asset_fqn)}${m.asset_id ? `<div class="muted">ID: ${UI.esc(m.asset_id)}</div>` : ""}</td>
                    <td>${UI.esc(m.dq_code)}</td>
                    <td>${UI.statusBadge(m.mode)}</td>
                    <td class="tabular">v${m.version} (${(m.history || []).length} bản cũ)</td>
                    <td class="row-wrap">
                      ${data.can_configure ? `
                        <button type="button" class="btn btn-sm btn-primary" data-mon-run="${UI.esc(m.monitor_id)}">Chạy ngay</button>
                        <button type="button" class="btn btn-sm" data-mon-act="clone" data-mon-id="${UI.esc(m.monitor_id)}">Sao chép</button>
                        <button type="button" class="btn btn-sm" data-mon-act="${m.mode === "PAUSED" || m.mode === "DISABLED" ? "resume" : "disable"}" data-mon-id="${UI.esc(m.monitor_id)}">${m.mode === "PAUSED" || m.mode === "DISABLED" ? "Bật Shadow" : "Tắt"}</button>
                        ${data.can_activate && m.mode !== "ACTIVE" ? `<button type="button" class="btn btn-sm" data-mon-act="activate" data-mon-id="${UI.esc(m.monitor_id)}">Bật ACTIVE</button>` : ""}
                        ${(m.history || []).length ? `<button type="button" class="btn btn-sm btn-danger" data-mon-act="rollback" data-mon-id="${UI.esc(m.monitor_id)}">Rollback</button>` : ""}
                      ` : "—"}
                    </td>
                  </tr>`;
                }).join("")}
              </tbody>
            </table></div>
          </section>`;
      } else if (subTab === "catalog") {
        body = `
          <section class="card">
            <div class="card-header"><h2 class="card-title">Danh mục chuẩn 32 Mẫu cảnh báo (16 Nhóm DQ · SP-12 Full Runtime)</h2></div>
            <div class="table-wrap"><table class="data-table">
              <thead><tr><th scope="col">Mã mẫu</th><th scope="col">Nhóm DQ</th><th scope="col">Tên tiếng Việt</th><th scope="col">Loại phát hiện</th><th scope="col">Metric bắt buộc</th><th scope="col">Áp dụng</th></tr></thead>
              <tbody>
                ${tpls.map(function (t) {
                  return `<tr>
                    <td class="mono">${UI.esc(t.alert_code)}</td>
                    <td><strong>${UI.esc(t.dq_dimension)}</strong></td>
                    <td><div><strong>${UI.esc(t.name_vi)}</strong></div><div class="xs muted">${UI.esc(t.description_vi)}</div></td>
                    <td><span class="badge badge-info">${UI.esc(t.detection_type)}</span></td>
                    <td class="mono xs">${UI.esc((t.required_metrics || []).join(", "))}</td>
                    <td>${data.can_configure ? `<button type="button" class="btn btn-sm btn-primary" data-pick-tpl="${UI.esc(t.alert_code)}" data-pick-dq="${UI.esc(t.dq_dimension)}">Dùng mẫu này</button>` : "Chỉ đọc"}</td>
                  </tr>`;
                }).join("")}
              </tbody>
            </table></div>
          </section>`;
      } else {
        // SP-12 Agent 7: Monitor Configuration Wizard 10 bước có cấu trúc (đủ 16 nhóm DQ, KHÔNG cho nhập SQL tùy ý!)
        const step = wiz.step || 1;
        const stepLabels = [
          "1. Kết nối", "2. Bảng", "3. Loại DQ", "4. Cột", "5. Quy tắc",
          "6. Phân vùng", "7. Baseline", "8. Tier & SLA", "9. Dry-Run", "10. Lưu SHADOW",
        ];
        const selConn = conns.find(function (c) { return c.conn_id === wiz.conn_id; }) || conns[0];
        const selAsset = assets.find(function (a) { return (wiz.asset_id && a.asset_id === wiz.asset_id) || a.fqn === wiz.asset_fqn; }) || assets[0];
        const matchingTpls = tpls.filter(function (t) { return t.dq_dimension === wiz.dq_code; });
        const selTpl = tpls.find(function (t) { return t.alert_code === wiz.alert_code; }) || matchingTpls[0] || tpls[0];
        if (selTpl && !wiz.alert_code) wiz.alert_code = selTpl.alert_code;
        const selDiscTable = (wiz.discovered_tables || []).find(function (tb) { return tb.table === wiz.table_name; });

        let stepHtml = "";
        if (step === 1) {
          stepHtml = `
            <div class="stack-sm">
              <div class="form-group">
                <label for="wizConn">Bước 1 · Chọn kết nối từ Nguồn dữ liệu</label>
                <select class="select" id="wizConn">
                  ${conns.map(function (c) {
                    const dm = dialectMatrix[c.db_type] || {};
                    const st = dm.status || c.verification_status || "UNVERIFIED";
                    return `<option value="${UI.esc(c.conn_id)}" ${c.conn_id === wiz.conn_id ? "selected" : ""}>[${UI.esc(c.db_type)}] ${UI.esc(c.name)} (${UI.esc(st)})</option>`;
                  }).join("") || '<option value="">Chưa có kết nối CSDL</option>'}
                </select>
              </div>
              <div><button type="button" class="btn btn-sm" id="openSources">Xem nguồn dữ liệu và quyền thêm database</button></div>
              ${selConn ? `<div class="kv-row"><span>Dialect &amp; Trạng thái kiểm chứng</span><strong>${UI.esc(selConn.db_type)} · ${UI.esc((dialectMatrix[selConn.db_type] || {}).status || selConn.verification_status || "UNVERIFIED")}</strong></div>
              <div class="kv-row"><span>Quyền thực thi</span><span>Chỉ đọc (Read-Only Push-Down Aggregate · Timeout ${UI.esc((selConn.config || {}).query_timeout_s || 5)}s)</span></div>` : ""}
            </div>`;
        } else if (step === 2) {
          stepHtml = `
            <div class="stack-sm">
              <div class="form-group">
                <label for="wizAsset">Bước 2: Chọn tài sản dữ liệu OpenMetadata (Domain / Schema / Bảng)</label>
                <select class="select" id="wizAsset">
                  ${assets.map(function (a) { return `<option value="${UI.esc(a.fqn)}" ${a.fqn === wiz.asset_fqn ? "selected" : ""}>[${UI.esc(a.domain)}] ${UI.esc(a.fqn)} (Tier ${a.tier})</option>`; }).join("")}
                </select>
              </div>
              <div class="row-wrap">
                <button type="button" class="btn btn-sm" id="btnDiscoverTables">Khám phá bảng thực tế từ kết nối đã chọn</button>
                <span class="xs muted">Đang phát hiện ${(wiz.discovered_tables || []).length} bảng trên nguồn</span>
              </div>
              <div class="form-group">
                <label for="wizTableName">Tên bảng vật lý trên nguồn (đã xác thực định danh)</label>
                <input class="input mono" id="wizTableName" value="${UI.esc(wiz.table_name || (selAsset ? selAsset.fqn.split(".").pop() : ""))}" placeholder="raw_giao_dich">
              </div>
              ${(wiz.discovered_tables || []).length ? `<div class="row-wrap">${wiz.discovered_tables.map(function (tb) {
                return `<button type="button" class="btn btn-sm ${wiz.table_name === tb.table ? "btn-primary" : ""}" data-pick-table="${UI.esc(tb.table)}">${UI.esc(tb.schema)}.${UI.esc(tb.table)} (${tb.row_count} dòng)</button>`;
              }).join("")}</div>` : ""}
            </div>`;
        } else if (step === 3) {
          stepHtml = `
            <div class="stack-md">
              <div>
                <div class="small muted">Chọn 1 trong 16 nhóm chất lượng dữ liệu (DQ-01..DQ-16):</div>
                <div class="grid-3">
                  ${Object.keys(DQ_GOALS_VI).map(function (code) {
                    return `<button type="button" class="btn btn-sm ${wiz.dq_code === code ? "btn-primary" : ""}" data-wiz-dq="${code}">${code} · ${UI.esc(DQ_GOALS_VI[code])}</button>`;
                  }).join("")}
                </div>
              </div>
              <div class="stack-sm">
                <div class="small muted">Mẫu cảnh báo chuẩn thuộc nhóm ${UI.esc(wiz.dq_code)}:</div>
                ${matchingTpls.map(function (t) {
                  const active = wiz.alert_code === t.alert_code;
                  return `<article class="card stack-sm">
                    <div class="card-header"><strong>${UI.esc(t.alert_code)} · ${UI.esc(t.name_vi)}</strong><span class="badge badge-info">${UI.esc(t.detection_type)}</span></div>
                    <p class="small">${UI.esc(t.description_vi)}</p>
                    <div class="xs muted">Metric bắt buộc: <span class="mono">${UI.esc(t.required_metrics.join(", "))}</span></div>
                    <div><button type="button" class="btn btn-sm ${active ? "btn-primary" : ""}" data-wiz-tpl="${UI.esc(t.alert_code)}">${active ? "Đang chọn" : "Chọn mẫu này"}</button></div>
                  </article>`;
                }).join("")}
              </div>
            </div>`;
        } else if (step === 4) {
          const cols = selDiscTable ? (selDiscTable.columns || []) : [];
          stepHtml = `
            <div class="stack-sm">
              <div class="grid-2">
                <div class="form-group">
                  <label for="wizName">Tên hiển thị tiếng Việt</label>
                  <input class="input" id="wizName" value="${UI.esc(wiz.name_vi || selTpl.name_vi)}">
                </div>
                <div class="form-group">
                  <label for="wizCol">Cột áp dụng chính (column_name)</label>
                  <input class="input mono" id="wizCol" value="${UI.esc(wiz.column_name || "")}" placeholder="Ví dụ: so_dinh_danh / amount / order_id">
                </div>
              </div>
              ${cols.length ? `<div class="row-wrap"><span class="xs muted">Cột phát hiện được:</span>${cols.map(function (c) {
                return `<button type="button" class="btn btn-sm ${wiz.column_name === c.name ? "btn-primary" : ""}" data-pick-col="${UI.esc(c.name)}">${UI.esc(c.name)} (${UI.esc(c.type)})</button>`;
              }).join("")}</div>` : '<span class="xs muted">Gợi ý: Bấm "Khám phá bảng" ở Bước 2 để hiện danh sách cột tự động.</span>'}
            </div>`;
        } else if (step === 5) {
          stepHtml = `
            <div class="stack-sm">
              <div class="small muted">Bước 5: Thiết lập quy tắc có cấu trúc cho <strong>${UI.esc(wiz.dq_code)}</strong> — hệ thống tự sinh truy vấn push-down tham số hóa, KHÔNG nhận SQL tùy ý.</div>
              ${renderStructuredRuleFields(wiz.dq_code, wiz.rule_spec)}
            </div>`;
        } else if (step === 6) {
          stepHtml = `
            <div class="grid-2">
              <div class="form-group">
                <label for="wizPartCol">Cột phân vùng (partition_col)</label>
                <input class="input mono" id="wizPartCol" value="${UI.esc(wiz.partition_col || "observed_for")}">
              </div>
              <div class="form-group">
                <label for="wizWmCol">Cột dấu thời gian cập nhật (watermark_col)</label>
                <input class="input mono" id="wizWmCol" value="${UI.esc(wiz.watermark_col || "updated_at")}">
              </div>
              <div class="form-group">
                <label for="wizBatchType">Chu kỳ nghiệp vụ (Timezone Asia/Ho_Chi_Minh)</label>
                <select class="select" id="wizBatchType">
                  <option value="D-1" ${(wiz.batch_type || "D-1") === "D-1" ? "selected" : ""}>D-1 (Dữ liệu ngày hôm qua)</option>
                  <option value="D0" ${wiz.batch_type === "D0" ? "selected" : ""}>D0 (Trong ngày hiện tại)</option>
                  <option value="hourly" ${wiz.batch_type === "hourly" ? "selected" : ""}>Theo giờ (Hourly)</option>
                  <option value="weekly" ${wiz.batch_type === "weekly" ? "selected" : ""}>Theo tuần (Weekly)</option>
                  <option value="monthly" ${wiz.batch_type === "monthly" ? "selected" : ""}>Theo tháng (Monthly)</option>
                </select>
              </div>
            </div>`;
        } else if (step === 7) {
          stepHtml = `
            <div class="grid-2">
              <div class="form-group">
                <label for="wizBaseDays">Cửa sổ lịch sử Baseline (ngày)</label>
                <input class="input" type="number" min="7" max="365" id="wizBaseDays" value="${UI.esc(wiz.baseline_days || 30)}">
              </div>
              <div class="form-group">
                <label for="wizConsec">Số lần bất thường liên tiếp (consecutive_n)</label>
                <input class="input" type="number" min="1" max="10" id="wizConsec" value="${UI.esc(wiz.consecutive_n || 1)}">
              </div>
              <div class="form-group">
                <label for="wizMinSamp">Cỡ mẫu tối thiểu (chống báo giả khi thiếu dữ liệu)</label>
                <input class="input" type="number" min="1" max="100000" id="wizMinSamp" value="${UI.esc(wiz.min_sample_size || 30)}">
              </div>
              <div class="form-group">
                <label for="wizThreshold">Mô tả ngưỡng / Nguồn chính sách</label>
                <input class="input" id="wizThreshold" value="${UI.esc(wiz.threshold || selTpl.threshold_source)}">
              </div>
            </div>
            <div class="form-group">
              <label for="wizMetrics">Metric đầu vào khả dụng trên nguồn (xóa bớt để kiểm thử chặn thiếu metric ở Bước 9)</label>
              <input class="input mono" id="wizMetrics" value="${UI.esc(wiz.metrics_csv != null ? wiz.metrics_csv : selTpl.required_metrics.join(", "))}">
              <span class="form-help">Bắt buộc của mẫu ${UI.esc(selTpl.alert_code)}: ${UI.esc(selTpl.required_metrics.join(", "))}</span>
            </div>`;
        } else if (step === 8) {
          stepHtml = `
            <div class="stack-sm">
              <div class="small muted">Thông tin Tier, Owner và đội phụ trách đồng bộ trực tiếp từ OpenMetadata (chỉ đọc, không tạo tài khoản riêng):</div>
              ${selAsset ? `
                <div class="kv-row"><span>Tài sản OpenMetadata</span><strong class="mono">${UI.esc(selAsset.fqn)}</strong></div>
                <div class="kv-row"><span>Domain &amp; Tier</span><strong>${UI.esc(selAsset.domain)} · Tier ${selAsset.tier}</strong></div>
                <div class="kv-row"><span>Owner hiện có</span><strong>${UI.esc((selAsset.owners || []).join(", ") || "Thiếu owner (tự chuyển về hàng đợi đội)")}</strong></div>
                <div class="kv-row"><span>Đội vận hành (Team)</span><span>${UI.esc(selAsset.team_id || "unassigned_owner_escalation")}</span></div>
              ` : ""}
              <div class="xs muted">Quy tắc SLA &amp; Escalation áp dụng theo cấu hình chính sách của Tier tương ứng; các câu hỏi Q-26/Q-58/Q-59 giữ trạng thái chờ phê duyệt.</div>
            </div>`;
        } else if (step === 9) {
          const pv = wiz.preview;
          stepHtml = `
            <div class="stack-md">
              <div class="row-wrap"><button type="button" class="btn btn-primary" id="btnRunDryPreview">Chạy kiểm tra thử &amp; Backtest (Dry-Run)</button></div>
              ${pv ? `
                <div class="card stack-sm">
                  <div class="row-wrap"><strong>Kết quả thẩm định cấu hình (Bước 9)</strong> ${UI.statusBadge(pv.valid ? "PASS" : "FAIL", pv.valid ? "Đủ dữ liệu đầu vào" : "Thiếu metric bắt buộc")}</div>
                  ${!pv.valid ? `<div class="inline-error">Thiếu metric bắt buộc: ${UI.esc(pv.missing_metrics.join(", "))} — hệ thống chặn kích hoạt ACTIVE!</div>` : ""}
                  <div class="kv-row"><span>Trạng thái hỗ trợ Dialect</span><strong>${UI.esc((pv.dialect_support || {}).dialect || wiz.db_type)} · ${UI.esc((pv.dialect_support || {}).status || "UNVERIFIED")}</strong></div>
                  <div class="kv-row"><span>Ước tính chi phí truy vấn nguồn</span><strong>${UI.esc((pv.estimated_query_cost || {}).cost_tier || "LOW")} — ${UI.esc((pv.estimated_query_cost || {}).note || "")}</strong></div>
                  <div class="kv-row"><span>Người / Đội nhận dự kiến</span><strong>${UI.esc((pv.expected_recipients || []).join(", "))}</strong></div>
                  <div class="kv-row"><span>Tác động Downstream</span><strong>${UI.esc((pv.downstream_impact || {}).count || 0)} tài sản (${UI.esc(((pv.downstream_impact || {}).assets || []).slice(0, 4).join(", ") || "Không có")})</strong></div>
                  <div class="kv-row"><span>Backtest 30 ngày thực tế</span><strong class="tabular">${UI.esc(pv.dry_run_preview.estimated_alerts_30d)} sự kiện · Độ phủ ${UI.esc(pv.dry_run_preview.days_with_data)}/${UI.esc(pv.dry_run_preview.backtest_days)} ngày (${UI.esc(pv.dry_run_preview.coverage_pct)}%)</strong></div>
                  <div class="kv-row"><span>Nguồn lịch sử &amp; Detector</span><span class="mono xs">${UI.esc(pv.dry_run_preview.data_source || "—")} · ${UI.esc(pv.dry_run_preview.detector_version || "—")}</span></div>
                  <div class="kv-row"><span>Xử lý khi thiếu dữ liệu</span><span>${UI.esc(pv.dry_run_preview.status_if_missing_data)}</span></div>
                  ${(pv.warnings || []).map(function (w) { return `<div class="badge badge-warn">${UI.esc(w)}</div>`; }).join("")}
                </div>` : '<p class="small muted">Bấm "Chạy kiểm tra thử &amp; Backtest" để xem metric thiếu, trạng thái dialect, chi phí truy vấn, tác động downstream và đối tượng nhận.</p>'}
            </div>`;
        } else {
          stepHtml = `
            <div class="stack-md">
              <div class="kv-row"><span>Kết nối nguồn</span><strong class="mono">${UI.esc(wiz.conn_id || "mặc định")} (${UI.esc(wiz.db_type || "sqlite")})</strong></div>
              <div class="kv-row"><span>Tài sản &amp; Bảng</span><strong class="mono">${UI.esc(wiz.asset_fqn)} · ${UI.esc(wiz.table_name || "—")}</strong></div>
              <div class="kv-row"><span>Nhóm DQ &amp; Mẫu</span><strong>${UI.esc(wiz.dq_code)} · ${UI.esc(selTpl.alert_code)} (${UI.esc(wiz.name_vi || selTpl.name_vi)})</strong></div>
              <div class="kv-row"><span>Phân vùng / Watermark</span><span class="mono">${UI.esc(wiz.partition_col || "observed_for")} / ${UI.esc(wiz.watermark_col || "updated_at")} (${UI.esc(wiz.batch_type || "D-1")})</span></div>
              <div class="form-group">
                <label for="wizMode">Bước 10: Lưu cấu hình (Mặc định SHADOW an toàn, không tự kích hoạt Production)</label>
                <select class="select" id="wizMode">
                  <option value="SHADOW" selected>Lưu chạy thử (SHADOW — Mặc định an toàn)</option>
                  <option value="DRAFT">Lưu nháp (DRAFT)</option>
                  <option value="PENDING_APPROVAL">Gửi yêu cầu phê duyệt (PENDING_APPROVAL)</option>
                  ${data.can_activate ? '<option value="ACTIVE">Kích hoạt ngay (ACTIVE — Chỉ Admin)</option>' : ""}
                </select>
              </div>
              <button type="button" class="btn btn-primary" id="btnFinishWizard">Lưu cấu hình Monitor</button>
            </div>`;
        }

        body = `
          <section class="card">
            <div class="stepper" role="list">
              ${stepLabels.map(function (lbl, idx) {
                const n = idx + 1;
                const cls = n === step ? "active" : (n < step ? "done" : "");
                return `<div class="step-item ${cls}" role="listitem">${UI.esc(lbl)}</div>`;
              }).join("")}
            </div>
            ${stepHtml}
            <div class="table-toolbar">
              <button type="button" class="btn" id="wizPrev" ${step <= 1 ? "disabled" : ""}>&larr; Bước trước</button>
              <button type="button" class="btn btn-primary" id="wizNext" ${step >= 10 ? "disabled" : ""}>Bước tiếp theo &rarr;</button>
            </div>
          </section>`;
      }

      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>Cấu hình giám sát chất lượng dữ liệu</h1>
            <p class="page-subtitle">Wizard 10 bước có cấu trúc cho đủ 16 nhóm DQ (32 mẫu cảnh báo) — không nhập SQL tùy ý, không nhập JSON thô.</p>
          </div>
        </div>
        <div class="tabs" role="tablist">
          ${tabs.map(function (t) { return `<button type="button" role="tab" class="tab-btn ${subTab === t[0] ? "active" : ""}" data-mon-tab="${t[0]}">${UI.esc(t[1])}</button>`; }).join("")}
        </div>
        ${body}
      `;

      container.querySelectorAll("[data-mon-tab]").forEach(function (b) {
        b.addEventListener("click", function () { renderMonitorConfig(container, state, navigate, { tab: b.dataset.monTab }); });
      });
      container.querySelectorAll("[data-pick-tpl]").forEach(function (b) {
        b.addEventListener("click", function () {
          wiz.dq_code = b.dataset.pickDq;
          wiz.alert_code = b.dataset.pickTpl;
          wiz.step = 4;
          renderMonitorConfig(container, state, navigate, { tab: "wizard" });
        });
      });
      container.querySelectorAll("[data-mon-run]").forEach(function (b) {
        b.addEventListener("click", async function () {
          try {
            const r = await API.post(`/api/v2/monitors/${encodeURIComponent(b.dataset.monRun)}/run`, { force_rerun: true });
            UI.showToast(`Monitor ${b.dataset.monRun}: ${r.status}${r.incident_id ? " (" + r.incident_id + ")" : ""}`, "info");
          } catch (err) { UI.showToast(err.message, "error"); }
        });
      });
      container.querySelectorAll("[data-mon-act]").forEach(function (b) {
        b.addEventListener("click", function () {
          const runAct = async function () {
            try {
              await API.post(`/api/v2/monitors/${b.dataset.monId}/action`, { action: b.dataset.monAct });
              UI.showToast(`Đã thực hiện '${b.dataset.monAct}' trên ${b.dataset.monId}`, "success");
              renderMonitorConfig(container, state, navigate, { tab: "list" });
            } catch (err) { UI.showToast(err.message, "error"); }
          };
          if (b.dataset.monAct === "rollback" || b.dataset.monAct === "activate") UI.confirmDialog("Xác nhận thay đổi Monitor", `Thực hiện '${b.dataset.monAct}' trên ${b.dataset.monId}?`, runAct, "Xác nhận");
          else runAct();
        });
      });

      const openSources = container.querySelector("#openSources");
      if (openSources) openSources.addEventListener("click", () => navigate("sources"));

      // Wizard bindings (10 bước có cấu trúc)
      const captureStepInputs = function () {
        const cSel = container.querySelector("#wizConn");
        if (cSel) {
          wiz.conn_id = cSel.value;
          const foundC = conns.find(function (x) { return x.conn_id === wiz.conn_id; });
          if (foundC) wiz.db_type = foundC.db_type || "sqlite";
        }
        const aSel = container.querySelector("#wizAsset");
        if (aSel) {
          wiz.asset_fqn = aSel.value;
          const foundA = assets.find(function (a) { return a.fqn === wiz.asset_fqn; });
          if (foundA && foundA.asset_id) wiz.asset_id = foundA.asset_id;
        }
        const tbInp = container.querySelector("#wizTableName");
        if (tbInp) wiz.table_name = tbInp.value.trim();
        const nInp = container.querySelector("#wizName");
        if (nInp) wiz.name_vi = nInp.value;
        const cInp = container.querySelector("#wizCol");
        if (cInp) wiz.column_name = cInp.value.trim();
        const pInp = container.querySelector("#wizPartCol");
        if (pInp) wiz.partition_col = pInp.value.trim() || "observed_for";
        const wInp = container.querySelector("#wizWmCol");
        if (wInp) wiz.watermark_col = wInp.value.trim() || "updated_at";
        const bSel = container.querySelector("#wizBatchType");
        if (bSel) wiz.batch_type = bSel.value;
        const bdInp = container.querySelector("#wizBaseDays");
        if (bdInp) wiz.baseline_days = Number(bdInp.value || 30);
        const msInp = container.querySelector("#wizMinSamp");
        if (msInp) wiz.min_sample_size = Number(msInp.value || 30);
        const tInp = container.querySelector("#wizThreshold");
        if (tInp) wiz.threshold = tInp.value;
        const kInp = container.querySelector("#wizConsec");
        if (kInp) wiz.consecutive_n = Number(kInp.value || 1);
        const mInp = container.querySelector("#wizMetrics");
        if (mInp) wiz.metrics_csv = mInp.value;
        if (wiz.step === 5) wiz.rule_spec = captureStructuredRuleSpec(container, wiz.dq_code, wiz.rule_spec);
      };
      const discBtn = container.querySelector("#btnDiscoverTables");
      if (discBtn) discBtn.addEventListener("click", async function () {
        captureStepInputs();
        if (!wiz.conn_id) { UI.showToast("Vui lòng chọn kết nối nguồn ở Bước 1", "warn"); return; }
        try {
          const dr = await API.post(`/api/v2/config/databases/${encodeURIComponent(wiz.conn_id)}/discover`, {});
          wiz.discovered_tables = dr.tables || [];
          UI.showToast(dr.ok ? `Khám phá thành công ${wiz.discovered_tables.length} bảng` : (dr.error || "Dialect UNVERIFIED"), dr.ok ? "success" : "warn");
          renderMonitorConfig(container, state, navigate, { tab: "wizard" });
        } catch (err) { UI.showToast(err.message, "error"); }
      });
      container.querySelectorAll("[data-pick-table]").forEach(function (b) {
        b.addEventListener("click", function () { wiz.table_name = b.dataset.pickTable; renderMonitorConfig(container, state, navigate, { tab: "wizard" }); });
      });
      container.querySelectorAll("[data-pick-col]").forEach(function (b) {
        b.addEventListener("click", function () { wiz.column_name = b.dataset.pickCol; renderMonitorConfig(container, state, navigate, { tab: "wizard" }); });
      });
      container.querySelectorAll("[data-wiz-dq]").forEach(function (b) {
        b.addEventListener("click", function () { wiz.dq_code = b.dataset.wizDq; wiz.alert_code = ""; wiz.rule_spec = {}; wiz.metrics_csv = null; wiz.preview = null; renderMonitorConfig(container, state, navigate, { tab: "wizard" }); });
      });
      container.querySelectorAll("[data-wiz-tpl]").forEach(function (b) {
        b.addEventListener("click", function () { wiz.alert_code = b.dataset.wizTpl; wiz.metrics_csv = null; wiz.preview = null; renderMonitorConfig(container, state, navigate, { tab: "wizard" }); });
      });
      const runPreviewCall = async function () {
        const av = (wiz.metrics_csv || "").split(",").map(function (x) { return x.trim(); }).filter(Boolean);
        const r = await API.post("/api/v2/monitors/preview", {
          asset_id: wiz.asset_id || "", asset_fqn: wiz.asset_fqn, alert_code: wiz.alert_code, conn_id: wiz.conn_id, db_type: wiz.db_type,
          mapping_id: wiz.mapping_id || "", schema_name: wiz.schema_name || "", table_name: wiz.table_name || "",
          timezone: wiz.timezone || "Asia/Ho_Chi_Minh", rule_spec: wiz.rule_spec, available_metrics: av,
        });
        wiz.preview = r;
      };
      const prevBtn = container.querySelector("#wizPrev");
      if (prevBtn) prevBtn.addEventListener("click", function () { captureStepInputs(); wiz.step = Math.max(1, wiz.step - 1); renderMonitorConfig(container, state, navigate, { tab: "wizard" }); });
      const nextBtn = container.querySelector("#wizNext");
      if (nextBtn) nextBtn.addEventListener("click", async function () {
        captureStepInputs();
        wiz.step = Math.min(10, wiz.step + 1);
        if (wiz.step === 9) {
          try { await runPreviewCall(); } catch (err) { UI.showToast(err.message, "error"); }
        }
        renderMonitorConfig(container, state, navigate, { tab: "wizard" });
      });
      const dryBtn = container.querySelector("#btnRunDryPreview");
      if (dryBtn) dryBtn.addEventListener("click", async function () {
        try { await runPreviewCall(); renderMonitorConfig(container, state, navigate, { tab: "wizard" }); } catch (err) { UI.showToast(err.message, "error"); }
      });
      const finBtn = container.querySelector("#btnFinishWizard");
      if (finBtn) finBtn.addEventListener("click", async function () {
        const av = (wiz.metrics_csv || "").split(",").map(function (x) { return x.trim(); }).filter(Boolean);
        const modeVal = container.querySelector("#wizMode").value;
        try {
          const r = await API.post("/api/v2/monitors", {
            asset_id: wiz.asset_id || "", asset_fqn: wiz.asset_fqn, alert_code: wiz.alert_code, name_vi: wiz.name_vi,
            conn_id: wiz.conn_id, mapping_id: wiz.mapping_id || "", schema_name: wiz.schema_name || "",
            table_name: wiz.table_name, column_name: wiz.column_name, timezone: wiz.timezone || "Asia/Ho_Chi_Minh",
            partition_col: wiz.partition_col, watermark_col: wiz.watermark_col, batch_type: wiz.batch_type,
            threshold: wiz.threshold, consecutive_n: wiz.consecutive_n, rule_spec: wiz.rule_spec,
            available_metrics: av, mode: modeVal,
          });
          UI.showToast(`Đã lưu monitor ${r.monitor_id} ở chế độ ${r.mode}`, "success");
          wiz.step = 1; wiz.preview = null;
          renderMonitorConfig(container, state, navigate, { tab: "list" });
        } catch (err) { UI.showToast(err.message, "error"); }
      });
    } catch (err) { container.innerHTML = UI.errorState(err.message); }
  }

  async function renderGovernance(container, state, navigate, opts) {
    container.innerHTML = UI.skeletonBlock(5);
    const subTab = (opts && opts.tab) || state.govTab || "iam";
    state.govTab = subTab;
    try {
      const data = await API.get("/api/v2/governance");
      const tabs = [
        ["iam", "User, Team & Ownership (OpenMetadata)"],
        ["policy", "Chính sách, Bảo trì & Quyết định chờ Q"],
        ["sync", "Đồng bộ & Outbox / DLQ"],
        ["audit", "Nhật ký kiểm toán (" + (data.audit_log || []).length + ")"],
      ];

      let body = "";
      if (subTab === "iam") {
        body = `
          <div class="stack-md">
            <section class="card">
              <div class="card-header"><h2 class="card-title">Danh sách 12 User &amp; 6 Vai trò (Nguồn: OpenMetadata mô phỏng — Chỉ đọc)</h2></div>
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">User ID</th><th scope="col">Tên hiển thị</th><th scope="col">Vai trò</th><th scope="col">Teams</th><th scope="col">Phạm vi Domain</th><th scope="col">Trạng thái</th></tr></thead>
                <tbody>${(data.users || []).map(function (u) {
                  return `<tr><td class="mono">${UI.esc(u.user_id)}</td><td>${UI.esc(u.display_name)}</td><td><strong>${UI.esc(u.role)}</strong></td><td class="mono xs">${UI.esc((u.teams || []).join(", ") || "—")}</td><td class="mono xs">${UI.esc((u.domains || []).join(", ") || "—")}</td><td>${UI.statusBadge(u.active ? "PASS" : "FAIL", u.active ? "Hoạt động" : "Ngừng hoạt động")}</td></tr>`;
                }).join("")}</tbody>
              </table></div>
            </section>
            <div class="grid-2">
              <section class="card">
                <h2 class="card-title">Đội vận hành (Teams · Trạng thái trực)</h2>
                <div class="table-wrap"><table class="data-table">
                  <thead><tr><th scope="col">Team</th><th scope="col">Domain</th><th scope="col">Lịch trực</th></tr></thead>
                  <tbody>${(data.teams || []).map(function (t) {
                    return `<tr><td><strong>${UI.esc(t.name)}</strong><div class="mono xs muted">${UI.esc(t.team_id)}</div></td><td>${UI.esc(t.domain)}</td><td>${UI.statusBadge(t.oncall_assigned ? "PASS" : "WARN", t.oncall_assigned ? "Có người trực" : "Chưa có người trực")}</td></tr>`;
                  }).join("")}</tbody>
                </table></div>
              </section>
              <section class="card stack-sm">
                <h2 class="card-title">Tài sản thiếu Owner / Owner ngừng hoạt động</h2>
                ${(data.ownerless_assets || []).map(function (a) {
                  return `<div class="kv-row"><span class="mono">${UI.esc(a.fqn)}</span>${UI.statusBadge("FAIL", "Thiếu owner")}</div>`;
                }).join("")}
                ${(data.inactive_owner_assets || []).map(function (a) {
                  return `<div class="kv-row"><span class="mono">${UI.esc(a.fqn)}</span>${UI.statusBadge("WARN", "Owner ngừng hoạt động")}</div>`;
                }).join("")}
              </section>
            </div>
          </div>`;
      } else if (subTab === "policy") {
        body = `
          <section class="card">
            <div class="card-header"><h2 class="card-title">Lịch bảo trì, Ngoại lệ đã duyệt &amp; Quyết định Q đang chờ phê duyệt</h2></div>
            <div class="table-wrap"><table class="data-table">
              <thead><tr><th scope="col">Mã</th><th scope="col">Loại</th><th scope="col">Nội dung</th><th scope="col">Nguồn quản lý</th><th scope="col">Trạng thái</th></tr></thead>
              <tbody>${(data.governance_items || []).map(function (g) {
                return `<tr><td class="mono">${UI.esc(g.item_id)}</td><td>${UI.esc(g.kind)}</td><td>${UI.esc(g.title)}</td><td><span class="badge badge-info">${UI.esc(g.owner_source)}</span></td><td>${UI.statusBadge(g.status)}</td></tr>`;
              }).join("")}</tbody>
            </table></div>
          </section>`;
      } else if (subTab === "sync") {
        const s = data.sync_status || {};
        const prov = data.provenance_summary || { breakdown: [], total: 0 };
        body = `
          <div class="stack-md">
            <section class="card stack-sm">
              <h2 class="card-title">Tình trạng đồng bộ, Nguồn sự cố (F-74) &amp; Hàng đợi gửi thông báo (Outbox F-56)</h2>
              <p class="small muted">${UI.esc(s.source_of_truth_note)}</p>
              <div class="row-wrap">
                <span class="badge badge-info">Chế độ: ${UI.esc(s.mode)}</span>
                <span class="badge badge-pass">Đã xác nhận gửi: ${s.delivered}</span>
                <span class="badge badge-fail">Hàng đợi lỗi (DLQ): ${s.dead_letter}</span>
              </div>
              ${prov.breakdown && prov.breakdown.length ? `
              <div class="row-wrap">
                <span class="xs muted">Thống kê nguồn sự cố từ DB (${UI.esc(prov.total)}):</span>
                ${prov.breakdown.map(function (b) {
                  return `<span class="badge badge-info">${UI.esc(b.provenance)}: ${UI.esc(b.total)}</span>`;
                }).join("")}
              </div>` : ""}
            </section>
            <section class="card">
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th scope="col">Delivery ID</th><th scope="col">Sự cố</th><th scope="col">Kênh</th><th scope="col">Số lần thử</th><th scope="col">Trạng thái thực tế</th><th scope="col">Lỗi gần nhất</th><th scope="col">Thao tác</th></tr></thead>
                <tbody>${(data.outbox_deliveries || []).map(function (o) {
                  const canReplay = (o.state === "DEAD_LETTER" || o.state === "FAILED");
                  return `<tr><td class="mono">${UI.esc(o.delivery_id)}</td><td class="mono">${UI.esc(o.incident_id)}</td><td>${UI.esc(o.active_channel)}</td><td class="tabular">${o.attempt_count}/${o.max_attempts}</td><td>${UI.statusBadge(o.state)}</td><td class="xs muted">${UI.esc(o.last_error || "—")}</td><td>${canReplay ? `<button type="button" class="btn btn-sm" data-replay-dlq="${UI.esc(o.delivery_id)}">Gửi lại DLQ</button>` : "—"}</td></tr>`;
                }).join("")}</tbody>
              </table></div>
            </section>
          </div>`;
      } else {
        body = `
          <section class="card">
            <div class="card-header"><h2 class="card-title">Nhật ký kiểm toán (Audit Log — lọc theo phạm vi quyền)</h2></div>
            <div class="table-wrap"><table class="data-table">
              <thead><tr><th scope="col">Thời điểm</th><th scope="col">Người thực hiện</th><th scope="col">Hành động</th><th scope="col">Đối tượng</th><th scope="col">Trước &rarr; Sau</th><th scope="col">Chi tiết</th></tr></thead>
              <tbody>${(data.audit_log || []).map(function (a) {
                return `<tr><td class="xs muted">${UI.esc(a.recorded_at)}</td><td>${UI.esc(a.actor_id)}<div class="xs muted">${UI.esc(a.actor_role)}</div></td><td class="mono xs">${UI.esc(a.action)}</td><td class="mono xs">${UI.esc(a.target_id)}</td><td class="xs">${UI.esc(a.before_state || "—")} &rarr; ${UI.esc(a.after_state || "—")}</td><td class="small">${UI.esc(a.detail)}</td></tr>`;
              }).join("")}</tbody>
            </table></div>
          </section>`;
      }

      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>Quản trị vận hành &amp; OpenMetadata</h1>
            <p class="page-subtitle">Phân biệt rõ trường do OpenMetadata quản lý (User, Team, Ownership) và chính sách do EW Engine quản trị.</p>
          </div>
          ${data.can_reset_demo ? `<button type="button" class="btn btn-danger" id="btnResetDemo">Đặt lại dữ liệu Demo</button>` : ""}
        </div>
        <div class="tabs" role="tablist">
          ${tabs.map(function (t) { return `<button type="button" role="tab" class="tab-btn ${subTab === t[0] ? "active" : ""}" data-gov-tab="${t[0]}">${UI.esc(t[1])}</button>`; }).join("")}
        </div>
        ${body}
      `;

      container.querySelectorAll("[data-gov-tab]").forEach(function (b) {
        b.addEventListener("click", function () { renderGovernance(container, state, navigate, { tab: b.dataset.govTab }); });
      });
      container.querySelectorAll("[data-replay-dlq]").forEach(function (b) {
        b.addEventListener("click", function () {
          const did = b.dataset.replayDlq;
          UI.confirmDialog("Xác nhận gửi lại bản ghi DLQ", `Đưa bản ghi ${did} từ hàng đợi lỗi quay lại QUEUED để thử gửi lại?`, async function () {
            try {
              await API.post(`/api/v2/outbox/${encodeURIComponent(did)}/replay`, { extra_attempts: 2 });
              UI.showToast(`Đã đưa ${did} trở lại hàng đợi QUEUED`, "success");
              renderGovernance(container, state, navigate, { tab: "sync" });
            } catch (err) { UI.showToast(err.message, "error"); }
          }, "Gửi lại");
        });
      });
      const resetBtn = container.querySelector("#btnResetDemo");
      if (resetBtn) resetBtn.addEventListener("click", function () {
        UI.confirmDialog("Xác nhận đặt lại dữ liệu Demo", "Toàn bộ sự cố, kế hoạch, monitor tùy chỉnh và audit trong DB demo sẽ được khôi phục về trạng thái ban đầu.", async function () {
          try {
            await API.post("/api/v2/demo/reset", { confirmed: true });
            UI.showToast("Đã đặt lại dữ liệu demo thành công", "success");
            renderGovernance(container, state, navigate, { tab: subTab });
          } catch (err) { UI.showToast(err.message, "error"); }
        }, "Đặt lại ngay");
      });
    } catch (err) { container.innerHTML = UI.errorState(err.message); }
  }

  global.MonitorGovView = { renderMonitors: renderMonitorConfig, renderGovernance };
})(window);
