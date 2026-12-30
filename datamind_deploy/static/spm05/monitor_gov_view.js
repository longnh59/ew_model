/* SP-M05 (Agent 7): Cấu hình giám sát (biểu mẫu một trang, chạy thử trước khi lưu) */
(function (global) {
  "use strict";

  const DQ_GOALS_VI = UI.DQ_GOALS_VI = {
    "DQ-01": "Đúng hạn (Freshness)", "DQ-02": "Khối lượng (Volume)",
    "DQ-03": "Đầy đủ (Completeness)", "DQ-04": "Không trùng (Uniqueness)",
    "DQ-05": "Hợp lệ (Validity)", "DQ-06": "Nhất quán (Consistency)",
    "DQ-07": "Tham chiếu (Referential)", "DQ-08": "Phân phối (Drift)",
    "DQ-09": "Cấu trúc (Schema)", "DQ-10": "Luồng nạp dữ liệu (Pipeline)",
    "DQ-11": "Đối soát (Reconciliation)", "DQ-12": "Ảnh hưởng dây chuyền (Lineage)",
    "DQ-13": "Dòng về trễ (Timeliness)", "DQ-14": "Độ phủ (Coverage)",
    "DQ-15": "Liên chỉ số (Cross-metric)", "DQ-16": "Data contract",
  };

  // Trường quy tắc theo từng nhóm. Khóa trùng đúng tên bộ thu đọc (sp12_dq_collectors.py). [khóa, nhãn, kiểu, gợi ý hoặc danh sách lựa chọn, điều kiện hiện]
  // Kiểu: col = cột của bảng đang chọn; id = tên bảng/cột khác; pct = % (gửi dạng tỷ lệ 0..1); num; text; list = nhiều giá trị cách nhau dấu phẩy; pick.
  const pct = (w, f) => [["warn_threshold", "Cảnh báo khi tỷ lệ lỗi từ (%)", "pct", w], ["fail_threshold", "Sự cố khi tỷ lệ lỗi từ (%)", "pct", f]];
  const OPS = ["<=", "<", "=", ">=", ">"].map(o => [o, o]);
  const RULE_FIELDS = {
    "DQ-01": [["warn_lag_min", "Cảnh báo khi dữ liệu trễ quá (phút)", "num", "60"], ["fail_lag_min", "Sự cố khi trễ quá (phút)", "num", "180"]],
    "DQ-02": [["min_rows", "Số dòng tối thiểu mỗi kỳ", "num", "Để trống: chỉ so với lịch sử"]],
    "DQ-03": pct("Để trống: chỉ so với lịch sử", "Để trống: chỉ so với lịch sử"),
    "DQ-04": pct("0", "0.5"),
    "DQ-05": [["rule_type", "Kiểu quy tắc", "pick", [["range", "Trong khoảng giá trị"], ["enum", "Thuộc danh sách cho phép"], ["format", "Đúng định dạng"], ["regex", "Khớp mẫu ký tự"], ["business_rule", "So sánh với giá trị khác"], ["conditional_required", "Bắt buộc có khi thỏa điều kiện"]]],
      ["min_val", "Giá trị nhỏ nhất", "num", "", "range"], ["max_val", "Giá trị lớn nhất", "num", "", "range"],
      ["allowed_values", "Các giá trị cho phép", "list", "SUCCESS, PENDING, FAILED", "enum"],
      ["format_name", "Định dạng", "pick", [["iso_date", "Ngày YYYY-MM-DD"], ["iso_ts", "Ngày giờ ISO"], ["email", "Email"], ["phone_vn", "Số điện thoại Việt Nam"], ["numeric_id", "Mã số 6-20 chữ số"], ["uuid", "UUID"]], "format"],
      ["pattern", "Mẫu ký tự (regex)", "text", "^[A-Z]{2}[0-9]+$", "regex"],
      ["left_col", "Cột so sánh", "col", "", "business_rule"], ["op", "Phải", "pick", OPS, "business_rule"], ["right_value", "Giá trị", "num", "0", "business_rule"],
      ["when_col", "Khi cột", "col", "", "conditional_required"], ["when_value", "Có giá trị", "text", "APPROVED", "conditional_required"], ["require_col", "Thì cột này phải có dữ liệu", "col", "", "conditional_required"],
      ...pct("1", "5")],
    "DQ-06": [["consistency_type", "Kiểu so sánh", "pick", [["column_compare", "Hai cột trong cùng bảng"], ["date_order", "Ngày bắt đầu trước ngày kết thúc"], ["cross_table_compare", "Cùng một khóa ở hai bảng"], ["detail_vs_summary_sum", "Tổng chi tiết với bảng tổng hợp"]]],
      ["left_col", "Cột thứ nhất", "col", "", "column_compare cross_table_compare"], ["op", "Phải", "pick", OPS, "column_compare"], ["right_col", "Cột thứ hai", "col", "", "column_compare cross_table_compare"],
      ["target_table", "Bảng đối chiếu", "id", "", "cross_table_compare"], ["join_key", "Cột khóa chung", "col", "", "cross_table_compare"], ["tolerance", "Sai lệch cho phép", "num", "0.01", "cross_table_compare"],
      ["start_date_col", "Cột ngày bắt đầu", "col", "", "date_order"], ["end_date_col", "Cột ngày kết thúc", "col", "", "date_order"],
      ["detail_amount_col", "Cột tiền ở bảng chi tiết", "col", "", "detail_vs_summary_sum"], ["summary_table", "Bảng tổng hợp", "id", "", "detail_vs_summary_sum"], ["summary_amount_col", "Cột tiền ở bảng tổng hợp", "id", "", "detail_vs_summary_sum"],
      ...pct("1", "5")],
    "DQ-07": [["fk_col", "Cột tham chiếu", "col", ""], ["dim_table", "Bảng danh mục", "id", ""], ["dim_pk_col", "Cột khóa ở bảng danh mục", "id", ""], ["max_children_per_parent", "Số dòng tối đa cho mỗi mã", "num", "Không giới hạn"], ...pct("0.5", "2")],
    "DQ-08": [["warn_psi", "Cảnh báo khi độ lệch phân phối (PSI) từ", "num", "Theo cấu hình chung"], ["fail_psi", "Sự cố khi PSI từ", "num", "Theo cấu hình chung"], ["reset_baseline", "Mốc so sánh", "pick", [["false", "Giữ mốc đang có; chưa có thì lấy từ dữ liệu hiện tại"], ["true", "Lấy mốc mới từ dữ liệu hiện tại"]]]],
    "DQ-09": [["contract_mode", "Mức kiểm soát", "pick", [["backward_compatible", "Chỉ chặn thay đổi gây lỗi"], ["strict", "Mọi thay đổi đều là sự cố"]]],
      ["allow_additive_nullable", "Khi thêm cột mới cho phép trống", "pick", [["true", "Chỉ cảnh báo"], ["false", "Coi là sự cố"]]], ["reset_baseline", "Mốc so sánh", "pick", [["false", "Giữ mốc đang có; chưa có thì lấy từ dữ liệu hiện tại"], ["true", "Lấy mốc mới từ dữ liệu hiện tại"]]]],
    "DQ-11": [["target_table", "Bảng đích để đối soát", "id", ""], ["source_amount_col", "Cột tiền ở bảng này", "col", ""], ["target_amount_col", "Cột tiền ở bảng đích", "id", ""], ...pct("0.5", "2")],
    "DQ-13": [["event_time_col", "Cột thời điểm phát sinh", "col", ""], ["ingestion_time_col", "Cột thời điểm nạp", "col", ""], ["sla_delay_minutes", "Coi là muộn sau (phút)", "num", "60"], ...pct("3", "10")],
    "DQ-14": [["segment_col", "Cột segment", "col", ""], ["expected_segments", "Các segment phải có", "list", "HN, HCM, DN"], ["min_rows_per_segment", "Số dòng tối thiểu mỗi segment", "num", "10"], ["null_check_col", "Cột kiểm tra để trống theo segment", "col", ""]],
    "DQ-15": [["amount_col", "Cột doanh thu", "col", ""], ["null_check_col", "Cột kiểm tra để trống", "col", ""], ["status_col", "Cột trạng thái giao dịch", "col", ""], ["fail_status_value", "Giá trị coi là thất bại", "text", "FAILED"], ["min_history_days", "Số ngày lịch sử tối thiểu", "num", "5"]],
    "DQ-16": [["required_columns", "Các cột bắt buộc có", "list", "order_id, amount"], ["unique_key_col", "Cột không được trùng", "col", ""], ["sla_max_lag_minutes", "Trễ tối đa theo cam kết (phút)", "num", ""], ["contract_version", "Phiên bản data contract", "text", "1.0.0"]],
  };
  // Mỗi tham số làm gì và đổi thì kết quả khác ra sao. Mức mặc định nêu ở đây phải khớp sp12_dq_collectors.py (rule_defaults).
  const RATE_HELP = {
    warn_threshold: "Hạ xuống thì báo sớm hơn nhưng nhiều cảnh báo hơn. Để trống thì dùng mức ghi mờ trong ô.",
    fail_threshold: "Từ mức này sẽ mở sự cố và gửi thông báo. Phải lớn hơn hoặc bằng mức cảnh báo.",
  };
  const RULE_HELP = {
    "DQ-01": { warn_lag_min: "Tính từ lần cập nhật gần nhất của bảng. Đặt dài hơn khoảng cách bình thường giữa hai lần nạp.", fail_lag_min: "Trễ quá mức này sẽ mở sự cố." },
    "DQ-02": { min_rows: "Ít hơn số này là sự cố, không cần chờ có lịch sử. Để 1: kỳ rỗng báo ngay. Để trống: chỉ so với các kỳ trước, kỳ rỗng tính là chưa đủ dữ liệu và không báo." },
    "DQ-03": { warn_threshold: "Mức cố định, có tác dụng ngay. Để trống thì chờ đủ 10 kỳ rồi so với lịch sử.", fail_threshold: "Từ mức này sẽ mở sự cố, kể cả khi lịch sử cho thấy là bình thường." },
    "DQ-05": { op: "Dòng nào không thỏa phép so sánh này bị tính là lỗi.", pattern: "Dòng nào không khớp mẫu bị tính là lỗi.", allowed_values: "Giá trị ngoài danh sách bị tính là lỗi. Phân biệt chữ hoa, chữ thường." },
    "DQ-06": { tolerance: "Chênh nhau trong mức này vẫn coi là khớp. Tăng lên thì bỏ qua sai lệch do làm tròn." },
    "DQ-07": { fk_col: "Mã nào không tìm thấy trong bảng danh mục bị tính là lỗi.", max_children_per_parent: "Mã có nhiều dòng hơn số này trong một kỳ thì mọi dòng của mã đó bị tính là lỗi. Để trống: chỉ kiểm tra mã không tồn tại." },
    "DQ-08": { warn_psi: "PSI đo cơ cấu giá trị thay đổi bao nhiêu so với trước: 0 là không đổi. Hạ xuống thì nhạy hơn.", fail_psi: "Từ mức này sẽ mở sự cố. Phải lớn hơn mức cảnh báo." },
    "DQ-13": { sla_delay_minutes: "Dòng nạp muộn hơn lúc phát sinh quá số phút này bị đếm là trễ. Hai ngưỡng dưới tính trên tỷ lệ dòng trễ." },
    "DQ-14": { expected_segments: "Thiếu bất kỳ segment nào trong danh sách là báo.", min_rows_per_segment: "Segment có ít dòng hơn số này bị coi là thiếu.", null_check_col: "Chỉ dùng cho dấu hiệu tỷ lệ NULL theo segment: lấy segment có tỷ lệ trống cao nhất để so ngưỡng." },
    "DQ-15": { min_history_days: "Chưa đủ số ngày này thì chưa kết luận. Tăng lên thì chắc chắn hơn nhưng phải chờ lâu hơn." },
    "DQ-16": { required_columns: "Thiếu một cột trong danh sách là vi phạm cam kết.", sla_max_lag_minutes: "Để trống thì không kiểm tra độ trễ." },
  };
  const ruleHelp = (dq, key) => (RULE_HELP[dq] || {})[key] || RATE_HELP[key] || "";

  // Nhóm đo trực tiếp trên một cột do người dùng chọn
  const NEEDS_COLUMN = ["DQ-03", "DQ-04", "DQ-05", "DQ-08"];

  function ruleFieldsHtml(dq, spec) {
    return (RULE_FIELDS[dq] || []).map(([key, label, kind, hint, when]) => {
      const id = "rule_" + key;
      let v = spec[key];
      if (kind === "pct" && v != null && v !== "") v = Number((Number(v) * 100).toFixed(6));
      if (Array.isArray(v)) v = v.join(", ");
      const input = kind === "pick"
        ? `<select class="select" id="${id}" name="${key}">${hint.map(([k, t]) => `<option value="${UI.esc(k)}" ${String(v) === k ? "selected" : ""}>${UI.esc(t)}</option>`).join("")}</select>`
        : `<input class="input ${kind === "col" || kind === "id" ? "mono" : ""}" id="${id}" name="${key}" value="${UI.esc(v ?? "")}" placeholder="${UI.esc(hint)}" ${kind === "col" ? 'list="wizCols"' : ""} ${kind === "num" || kind === "pct" ? 'type="number" step="any"' : ""}>`;
      return `<div class="form-group" data-rule="${key}" ${when ? `data-when="${when}"` : ""}><label for="${id}">${label}</label>${input}<span class="inline-error" data-err="${key}"></span>${UI.help(ruleHelp(dq, key))}</div>`;
    }).join("");
  }

  function readRuleFields(form, dq, prev) {
    const spec = {};
    // khóa không có trên form (đặt qua API hoặc OpenMetadata) phải được giữ khi sửa giám sát
    const shown = (RULE_FIELDS[dq] || []).map(f => f[0]);
    Object.keys(prev || {}).forEach(k => { if (!shown.includes(k)) spec[k] = prev[k]; });
    (RULE_FIELDS[dq] || []).forEach(([key, , kind]) => {
      const box = form.querySelector(`[data-rule="${key}"]`);
      const raw = form.querySelector(`#rule_${key}`).value.trim();
      if (box.classList.contains("is-hidden") || raw === "") return;
      spec[key] = kind === "pct" ? Number((Number(raw) / 100).toFixed(8)) : kind === "num" ? Number(raw)
        : kind === "list" ? raw.split(",").map(x => x.trim()).filter(Boolean) : key === "allow_additive_nullable" ? raw === "true" : raw;
    });
    return spec;
  }

  // Kết quả đo gần nhất; không đo được thì nói rõ vì sao và đưa thẳng tới chỗ sửa
  const RUN_STATUS = { PASS: "Bình thường", WARN: "Cảnh báo", FAIL: "Lỗi", INSUFFICIENT_DATA: "Chưa đủ dữ liệu", BREACH_UNCONFIRMED: "Vượt ngưỡng, chờ kỳ sau" };
  function lastRunHtml(m, off) {
    const r = m.last_run;
    if (!r) return `<span class="small muted">${off ? "—" : "Chưa đo lần nào"}</span>`;
    const when = `<div class="xs muted">Kỳ ${UI.esc(r.observed_for)}, đo lúc ${UI.esc(UI.time(r.at))}</div>`;
    if (!r.cause) return UI.statusBadge(RUN_STATUS[r.status] ? r.status : "UNKNOWN", RUN_STATUS[r.status] || r.status)
      + (r.forecast ? `<div class="small" data-forecast><strong>Sắp vượt ngưỡng.</strong> ${UI.esc(UI.forecastVi(m.dq_code, r.forecast))}</div>` : "")
      + (r.incident_id ? `<div><button type="button" class="link-btn small" data-open-inc="${UI.esc(r.incident_id)}">${UI.esc(r.incident_id)}</button></div>` : "") + when;
    return `${UI.statusBadge("FAIL", "Không đo được")}<div class="small">${UI.esc(r.cause)}</div>${when}
      <details><summary class="xs">Chi tiết kỹ thuật</summary><p class="mono xs">${UI.esc(r.technical_detail)}</p></details>`;
  }

  const OM_STATUS = { PASS: ["PASS", "Success"], FAIL: ["FAIL", "Failed"], UNAVAILABLE: ["WARN", "Aborted"], NOT_RUN: ["UNKNOWN", "Chưa chạy"] };
  function omTestsHtml(om) {
    const items = om.items || [];
    return `<section class="card stack-sm">
      <p class="small">Test case, kết quả và lịch chạy do OpenMetadata quản lý. Early Warning chỉ đọc về, không đo lại; kết quả Failed được mở thành sự cố để phân công và xử lý.${om.synced_at ? ` Đồng bộ lúc ${UI.esc(UI.time(om.synced_at))}.` : ""}</p>
      ${om.error ? `<div class="notice-box small" role="alert">${UI.esc(om.error)}${items.length ? " Đang hiện bản đồng bộ trước đó." : ""}</div>` : ""}
      ${items.length ? `<div class="table-wrap"><table class="data-table">
        <thead><tr><th scope="col">Test case</th><th scope="col">Bảng</th><th scope="col">Nhóm ở EW</th><th scope="col">Test definition</th><th scope="col">Kết quả gần nhất</th><th scope="col">Sự cố</th></tr></thead>
        <tbody>${items.map(x => `<tr data-find="${UI.esc([x.name, x.asset_fqn, x.definition, x.test_suite].join(" ").toLowerCase())}">
          <td title="${UI.esc(x.fqn)}"><strong>${UI.esc(x.name)}</strong>${x.test_suite && !x.test_suite.endsWith(".testSuite") ? `<div class="xs muted">${UI.esc(x.test_suite)}</div>` : ""}</td>
          <td class="small" title="${UI.esc(x.asset_fqn)}">${UI.esc(x.asset_fqn.split(".").slice(-2).join("."))}${x.column_name ? `<div class="mono xs muted">${UI.esc(x.column_name)}</div>` : ""}</td>
          <td class="small">${UI.esc(DQ_GOALS_VI[x.dq_code] || x.dq_code)}</td>
          <td class="small">${UI.esc(x.definition)}${x.params.length > 80 ? `<details><summary class="xs">Điều kiện</summary><div class="mono xs muted">${UI.esc(x.params)}</div></details>` : `<div class="mono xs muted">${UI.esc(x.params)}</div>`}</td>
          <td>${UI.statusBadge(...OM_STATUS[x.status])}<div class="xs" title="${UI.esc(x.result)}">${UI.esc(x.result.split(". ")[0])}</div>${x.result_at ? `<div class="xs muted">${UI.esc(UI.time(x.result_at))}</div>` : ""}</td>
          <td>${x.incident_id ? `<button type="button" class="link-btn" data-open-inc="${UI.esc(x.incident_id)}">${UI.esc(x.incident_id)}</button>` : "—"}</td>
        </tr>`).join("")}</tbody></table></div>`
        : om.error ? "" : UI.emptyState("OpenMetadata chưa có test case nào", "Tạo test case ở trang bảng trong OpenMetadata, kết quả tự về đây trong khoảng 2 phút. Hoặc tạo giám sát ngay tại đây.")}
    </section>`;
  }

  const TRIAL_STATUS = { PASS: "Bình thường", WARN: "Vượt ngưỡng cảnh báo", FAIL: "Vượt ngưỡng lỗi", INSUFFICIENT_DATA: "Chưa đủ dữ liệu" };
  const TRIAL_OUTCOME = { UNCONFIRMED: "Chưa đủ số kỳ liên tiếp, chưa báo", OPEN: "Sẽ mở sự cố", MERGED: "Ghi thêm vào sự cố đang mở" };

  function trialHtml(t, dq) {
    const rows = t.periods || [];
    const num = v => typeof v === "number" ? v.toLocaleString("vi-VN", { maximumFractionDigits: 4 }) : "—";
    return `<div class="stack-md" data-trial-result="${t.ok ? "ok" : "fail"}">
      <div>${UI.statusBadge(t.ok ? "PASS" : "FAIL", t.ok ? "Đọc được dữ liệu thật" : "Chưa đọc được dữ liệu")}</div>
      ${t.ok ? `<p>Đã đo thử ${rows.length} kỳ, ${t.periods_with_data} kỳ có dữ liệu. ${t.stopped_early ? " Dừng sớm vì truy vấn chậm." : ""}</p>
        <div class="kv-row"><span>Số kỳ vượt ngưỡng</span><strong class="tabular">${t.over_threshold}</strong></div>
        ${t.consecutive_n > 1 ? `<div class="kv-row"><span>Trong đó chưa đủ ${t.consecutive_n} kỳ liên tiếp</span><strong class="tabular">${t.unconfirmed}</strong></div>` : ""}
        <div class="kv-row"><span>Số kỳ sẽ báo</span><strong class="tabular">${t.would_alert}</strong></div>
        <div class="kv-row"><span>Số sự cố sẽ mở</span><strong class="tabular">${t.would_open_incidents}</strong></div>
        <p class="small">${t.would_alert === 0 ? "Với ngưỡng này, các kỳ vừa đo không có kỳ nào bị báo." : t.would_alert > rows.length / 3 ? "Hơn một phần ba số kỳ bị báo. Nếu dữ liệu vẫn đúng thì ngưỡng đang quá chặt, hãy nới ra." : "Mở bảng bên dưới để xem kỳ nào bị báo có đúng là lỗi không."}</p>` : `<div class="notice-box"><strong>${UI.esc(t.cause)}</strong></div>`}
      ${rows.length ? `<div class="table-wrap probe-tables"><table class="data-table"><thead><tr><th scope="col">Kỳ</th><th scope="col">Số dòng</th><th scope="col">Đo được</th><th scope="col">Kết quả</th><th scope="col">Xử lý</th></tr></thead>
        <tbody>${rows.slice().reverse().map(p => `<tr><td class="tabular">${UI.esc(p.period)}</td><td class="tabular">${num(p.rows)}</td><td class="tabular">${p.value == null ? "—" : UI.esc(UI.metricVi(dq, p.value))}</td><td title="${UI.esc(p.detail || "")}">${UI.statusBadge(p.rows ? p.status : "NOT_EVALUATED", p.rows ? (TRIAL_STATUS[p.status] || p.status) : "Không có dữ liệu")}</td><td class="small">${TRIAL_OUTCOME[p.outcome] || "—"}</td></tr>`).join("")}</tbody></table></div>` : ""}
      ${t.technical_detail ? `<details><summary class="small">Chi tiết kỹ thuật</summary><pre class="mono xs probe-detail">${UI.esc(t.technical_detail)}</pre></details>` : ""}
    </div>`;
  }

  // DEC-83: giám sát mới có ngay số của các kỳ đã qua, không phải chờ nhiều ngày mới có xu hướng
  async function fillHistory(id, container, state, navigate) {
    try {
      const r = await API.post(`/api/v2/monitors/${encodeURIComponent(id)}/backfill`, { history_only: true });
      if (!r.measured) return;
      UI.showToast(`Đã đo thêm ${r.measured} kỳ trước đó để có số so sánh và xu hướng. Lỗi của kỳ cũ không mở sự cố.`, "success");
    } catch (err) { UI.showToast("Giám sát đã lưu nhưng chưa đo được các kỳ trước: " + err.message, "warn"); }
  }

  // DEC-84: bảng chưa có trong OpenMetadata thì khai báo ngay tại đây
  function openRegister(d, conn, tb, onDone) {
    const o = d.data.register_options, opts = xs => xs.map(x => `<option value="${UI.esc(x.id)}">${UI.esc(x.name)}</option>`).join("");
    const box = (name, label, html, help) => `<div class="form-group"><label for="reg_${name}">${label}</label>${html}<span class="inline-error" data-err="${name}"></span>${help ? `<span class="form-help">${help}</span>` : ""}</div>`;
    const modal = UI.openModal("Khai báo bảng chưa có trong OpenMetadata", `<form id="regForm" class="stack-sm" novalidate>
      <p>Bảng <strong class="mono">${UI.esc((tb.schema ? tb.schema + "." : "") + tb.table)}</strong>. Thông tin này chỉ dùng trong Early Warning, không ghi sang OpenMetadata.</p>
      ${box("domain", "Miền dữ liệu", `<select class="select" id="reg_domain" name="domain"><option value="">Chọn miền</option>${opts(o.domains)}</select>`, "Quyết định ai được xem bảng và sự cố của bảng.")}
      ${box("owner_id", "Người phụ trách", `<select class="select" id="reg_owner_id" name="owner_id"><option value="">Không chọn</option>${opts(o.users)}</select>`, "Người nhận sự cố đầu tiên. Có thể chỉ chọn đội.")}
      ${box("team_id", "Đội phụ trách", `<select class="select" id="reg_team_id" name="team_id"><option value="">Không chọn</option>${opts(o.teams)}</select>`)}
      ${box("tier", "Mức quan trọng", '<select class="select" id="reg_tier" name="tier"><option value="">Chưa đặt</option><option value="1">1, quan trọng nhất</option><option value="2">2</option><option value="3">3</option><option value="4">4</option><option value="5">5</option></select>', "Mức càng nhỏ thì hạn xử lý sự cố càng ngắn. Chưa đặt thì tính như mức 3.")}
      ${box("description", "Mô tả", '<textarea class="input" id="reg_description" name="description" rows="2" maxlength="2000"></textarea>')}
      <label class="row-wrap is-hidden" id="regTwinBox"><input type="checkbox" id="reg_twin"> Đây là bảng khác, không phải bảng OpenMetadata đã có</label>
      <div class="inline-error" id="regError" role="alert"></div></form>`, '<button type="button" class="btn" data-close-modal>Hủy</button><button type="submit" form="regForm" class="btn btn-primary">Khai báo</button>');
    // Kỹ sư khai báo bảng của mình: điền sẵn người phụ trách, và miền khi chỉ có một
    if (o.me) modal.querySelector("#reg_owner_id").value = o.me;
    if (o.domains.length === 1) modal.querySelector("#reg_domain").value = o.domains[0].id;
    const form = modal.querySelector("#regForm"), v = n => form.elements[n].value.trim();
    form.addEventListener("submit", async ev => {
      ev.preventDefault();
      const errs = {};
      if (!v("domain")) errs.domain = "Chọn miền dữ liệu.";
      if (!v("owner_id") && !v("team_id")) errs.owner_id = "Chọn người hoặc đội phụ trách.";
      UI.fieldErrors(form, errs);
      if (Object.keys(errs).length) return;
      try {
        const r = await API.post("/api/v2/sources/local-tables", { conn_id: conn, schema_name: tb.schema, table_name: tb.table, domain: v("domain"), owner_id: v("owner_id"), team_id: v("team_id"),
          tier: v("tier") ? Number(v("tier")) : null, description: v("description"), confirmed_not_in_om: modal.querySelector("#reg_twin").checked });
        UI.closeModal();
        UI.showToast("Đã khai báo bảng. Có thể tạo giám sát ngay.", "success");
        onDone(r.asset);
      } catch (err) {
        modal.querySelector("#regError").textContent = err.message;
        modal.querySelector("#regTwinBox").classList.toggle("is-hidden", !(err.payload || {}).can_confirm);
      }
    });
  }

  function bindMonitorForm(container, state, navigate, d) {
    const wiz = d.wiz;
    const form = container.querySelector("#monForm");
    const get = id => form.querySelector("#" + id);
    const val = id => get(id).value.trim();
    const tplNow = () => d.tpls.find(t => t.alert_code === val("wizTpl"));
    let tables = [];

    const splitTable = () => {
      const t = tables.find(x => (x.schema ? x.schema + "." : "") + x.table === val("wizTableName") || x.table === val("wizTableName"));
      if (t) return { schema: t.schema || "", table: t.table, info: t };
      const parts = val("wizTableName").split(".");
      return { table: parts.pop(), schema: parts.pop() || "", info: null };
    };
    const syncTable = () => {
      const t = splitTable();
      const cols = (t.info || {}).columns || [];
      get("wizCols").innerHTML = cols.map(c => `<option value="${UI.esc(c.name)}">${UI.esc(c.type || "")}</option>`).join("");
      // Tên cột mặc định không có trong bảng thì đổi sang cột ngày duy nhất; không chắc thì để trống cho người dùng chọn
      const guess = (id, kind) => {
        if (!cols.length || cols.some(c => c.name === val(id)) || wiz.monitor_id) return;
        const hit = cols.filter(c => kind.test(c.type || ""));
        get(id).value = hit.length === 1 ? hit[0].name : "";
      };
      guess("wizPartCol", /^date$/i);
      guess("wizWmCol", /timestamp|datetime/i);
      if (!t.table || wiz.monitor_id) return;
      // chỉ tự ghép khi có đúng một bảng OpenMetadata cùng tên; nhiều bảng trùng tên thì để người dùng chọn
      const mapped = (d.data.mappings || []).filter(m => m.conn_id === val("wizConn") && m.physical_table === t.table && (!t.schema || m.physical_schema === t.schema)).map(m => m.fqn);
      const linked = d.assets.filter(a => mapped.includes(a.fqn));
      const same = linked.length ? linked : d.assets.filter(a => a.fqn.split(".").pop() === t.table);
      const exact = t.schema ? same.filter(a => a.fqn.endsWith("." + t.schema + "." + t.table)) : [];
      const pick = exact.length === 1 ? exact[0] : same.length === 1 ? same[0] : null;
      const cur = val("wizAsset"), fits = cur && (mapped.includes(cur) || cur.split(".").pop() === t.table);
      if (pick && !(fits && !linked.length)) get("wizAsset").value = pick.fqn;
      else if (!pick && !fits) get("wizAsset").value = "";
      const lost = val("wizConn") && !val("wizAsset") && !same.length;
      const box = get("wizLocal"), key = lost ? val("wizConn") + "|" + (t.schema || "") + "|" + t.table : "";
      if (box.dataset.key !== key) box.innerHTML = lost ? `<div class="notice-box small">Bảng <strong>${UI.esc(t.table)}</strong> chưa có trong OpenMetadata. ${d.data.register_options ? '<button type="button" class="btn btn-sm" id="btnRegister">Khai báo bảng tại đây</button>' : "Nhờ kỹ sư dữ liệu hoặc quản trị viên khai báo bảng này."}</div>` : "";
      box.dataset.key = key; // rời ô nhập thì ô này không được vẽ lại, nếu không cú bấm nút bị mất
      loadOmHints();
    };
    // DEC-78: OpenMetadata đã kiểm tra gì trên bảng này rồi thì không cần tạo lại
    let hintFor = "";
    async function loadOmHints() {
      const fqn = val("wizAsset"), box = get("wizOmHints");
      if (wiz.monitor_id || fqn === hintFor) return;
      hintFor = fqn;
      box.innerHTML = "";
      if (!d.assets.some(a => a.fqn === fqn)) return;
      try {
        const r = await API.get("/api/v2/monitors/suggestions?asset_fqn=" + encodeURIComponent(fqn));
        if (!form.isConnected || hintFor !== fqn) return;
        const tests = r.tests || [], sug = r.suggestions || [];
        box.innerHTML = (r.error ? `<p class="small">${UI.esc(r.error)}</p>` : "")
          + (tests.length ? `<div class="notice-box small"><strong>OpenMetadata đã có ${tests.length} test case trên bảng này, không cần tạo lại:</strong><ul>${tests.map(x => `<li>${UI.esc(x.name)}${x.column_name ? ` (${UI.esc(x.column_name)})` : ""}: ${UI.esc(OM_STATUS[x.status][1])}</li>`).join("")}</ul></div>` : "")
          + (sug.length ? `<p class="small">Gợi ý từ profile của OpenMetadata lúc ${UI.esc(UI.time(r.profiled_at))}. Bấm để điền sẵn:</p><div class="row-wrap">${sug.slice(0, 8).map((x, i) => `<button type="button" class="btn btn-sm" data-om-sug="${i}">${UI.esc(x.text)}</button>`).join("")}</div>` : "");
        box.querySelectorAll("[data-om-sug]").forEach(b => b.addEventListener("click", () => {
          const x = sug[Number(b.dataset.omSug)];
          get("wizTpl").value = x.alert_code;
          syncTemplate({});
          get("wizCol").value = x.column_name;
          get("wizTpl").focus();
        }));
      } catch (err) { if (form.isConnected) box.innerHTML = `<p class="small">Chưa đọc được gợi ý từ OpenMetadata: ${UI.esc(err.message)}</p>`; }
    }
    const loadTables = async () => {
      tables = [];
      get("wizTables").innerHTML = "";
      const id = val("wizConn"), note = get("wizTableNote");
      if (!id) { note.textContent = ""; return; }
      note.textContent = "Đang đọc danh sách bảng…";
      try {
        const r = await API.post(`/api/v2/config/databases/${encodeURIComponent(id)}/discover`, { limit: 500, live_access: true });
        if (!form.isConnected || val("wizConn") !== id) return;
        tables = r.tables || [];
        get("wizTables").innerHTML = tables.map(t => `<option value="${UI.esc((t.schema ? t.schema + "." : "") + t.table)}"></option>`).join("");
        note.textContent = r.ok ? (r.total > tables.length ? `Có ${r.total} bảng, gõ để tìm trong ${tables.length} bảng đầu.` : `Có ${tables.length} bảng đọc được.`) : "Không đọc được danh sách bảng: " + (r.error || "kết nối lỗi");
        syncTable();
      } catch (err) { if (form.isConnected) note.textContent = "Không đọc được danh sách bảng: " + err.message; }
    };
    const syncRuleVisibility = () => {
      const kind = form.querySelector("#rule_rule_type, #rule_consistency_type");
      form.querySelectorAll("[data-when]").forEach(el => el.classList.toggle("is-hidden", !kind || !el.dataset.when.split(" ").includes(kind.value)));
      const dq = (tplNow() || {}).dq_dimension;
      const ownCols = kind && ["business_rule", "conditional_required"].includes(kind.value);
      get("wizColBox").classList.toggle("is-hidden", !NEEDS_COLUMN.includes(dq) || !!ownCols);
    };
    const syncTemplate = spec => {
      const t = tplNow();
      get("wizTplNote").textContent = t ? t.description_vi : "";
      if (t && !wiz.monitor_id && t.dq_dimension === "DQ-02" && !(spec || {}).min_rows) spec = { ...spec, min_rows: 1 }; // Q-74: giám sát mới báo ngay khi kỳ rỗng
      get("wizRules").classList.toggle("is-hidden", !t || !(RULE_FIELDS[t.dq_dimension] || []).length);
      get("wizRuleFields").innerHTML = t ? ruleFieldsHtml(t.dq_dimension, spec || {}) : "";
      syncRuleVisibility();
    };
    const collect = () => {
      const errs = {};
      const t = tplNow(), tb = splitTable();
      if (!val("wizConn")) errs.conn_id = "Chọn kết nối.";
      if (!tb.table) errs.table_name = "Chọn bảng cần giám sát.";
      if (!val("wizPartCol")) errs.partition_col = "Chọn cột cho biết mỗi dòng thuộc kỳ nào.";
      if (!val("wizAsset")) errs.asset_fqn = "Chọn bảng trong danh mục. Bảng chưa có trong OpenMetadata thì khai báo ở ô bên dưới.";
      if (!t) errs.alert_code = "Chọn dấu hiệu cần phát hiện.";
      else if (!get("wizColBox").classList.contains("is-hidden") && !val("wizCol")) errs.column_name = "Chọn cột cần đo.";
      UI.fieldErrors(form, errs);
      if (Object.keys(errs).length) return null;
      const fqn = val("wizAsset"), found = d.assets.find(a => a.fqn === fqn) || {};
      const prev = wiz.saved_config || {};
      return {
        monitor_id: wiz.monitor_id || undefined, asset_id: fqn === wiz.asset_fqn && wiz.asset_id ? wiz.asset_id : (found.asset_id || ""), asset_fqn: fqn,
        mapping_id: prev.mapping_id || found.mapping_id || "", alert_code: t.alert_code, name_vi: val("wizName") || `${t.name_vi} · ${tb.table}`,
        conn_id: val("wizConn"), schema_name: tb.schema, table_name: tb.table,
        column_name: get("wizColBox").classList.contains("is-hidden") ? "" : val("wizCol"),
        partition_col: val("wizPartCol"), watermark_col: val("wizWmCol"), consecutive_n: get("wizConsec").value,
        timezone: prev.timezone || "Asia/Ho_Chi_Minh", available_metrics: t.required_metrics,
        ...(prev.schedule ? { schedule: prev.schedule, grace_period_min: prev.grace_period_min, max_allowed: prev.max_allowed } : {}),
        rule_spec: readRuleFields(form, t.dq_dimension, wiz.rule_spec),
      };
    };
    const showErrors = err => {
      const p = err.payload || {};
      UI.fieldErrors(form, p.field_errors || { [p.field || "_"]: err.message });
    };
    const save = async (payload, mode) => {
      try {
        const r = await API.post("/api/v2/monitors", { ...payload, mode });
        UI.closeModal();
        state.wizard = state.newWizard();
        if (mode !== "DRAFT") fillHistory(r.monitor_id, container, state, navigate);
        UI.showToast(mode === "DRAFT" ? "Đã lưu nháp. Giám sát chưa đo cho tới khi bạn chạy thử và lưu." : r.mode === "ACTIVE" ? "Đã lưu. Giám sát đang chạy chính thức: có bất thường sẽ mở sự cố." : "Đã lưu. Giám sát đang theo dõi thử: vẫn đo nhưng chưa mở sự cố.", "success");
        renderMonitorConfig(container, state, navigate, { tab: "list" });
      } catch (err) { UI.closeModal(); showErrors(err); }
    };

    form.addEventListener("submit", async ev => {
      ev.preventDefault();
      const payload = collect();
      if (!payload) return;
      const btn = get("btnTrial");
      btn.disabled = true;
      btn.textContent = "Đang đo thử…";
      try {
        const r = await API.post("/api/v2/monitors/preview", { ...payload, trial_run: true });
        if (!form.isConnected) return;
        if (Object.keys(r.field_errors || {}).length) { UI.fieldErrors(form, r.field_errors); return; }
        const t = r.trial || { ok: false, periods: [], cause: "Máy chủ chưa đo thử được với kết nối này." };
        // đang chạy chính thức mà sửa thì giữ chế độ cũ nếu người sửa có quyền bật chính thức
        const mode = wiz.saved_mode === "ACTIVE" && d.data.can_activate ? "ACTIVE" : "SHADOW";
        const modal = UI.openModal("Kết quả chạy thử", trialHtml(t, tplNow().dq_dimension) + (t.ok && mode === "SHADOW" ? `<p class="small muted">Theo dõi thử: đo theo lịch nhưng không mở sự cố.${d.data.can_activate ? " Chính thức: có bất thường là mở sự cố và báo người phụ trách." : " Chủ sở hữu dữ liệu sẽ bật chính thức sau."}</p>` : ""), `<button type="button" class="btn" data-close-modal>${t.ok ? "Sửa thêm" : "Đóng"}</button>${t.ok && mode === "SHADOW" && d.data.can_activate ? '<button type="button" class="btn" id="btnFinishActive">Lưu và bật chính thức</button>' : ""}${t.ok ? `<button type="button" class="btn btn-primary" id="btnFinishWizard">${mode === "ACTIVE" ? "Lưu thay đổi" : "Lưu, theo dõi thử"}</button>` : ""}`);
        modal.querySelector("#btnFinishWizard")?.addEventListener("click", ev2 => { ev2.target.disabled = true; save(payload, mode); });
        modal.querySelector("#btnFinishActive")?.addEventListener("click", ev2 => { ev2.target.disabled = true; save(payload, "ACTIVE"); });
        modal.querySelector("#btnFinishWizard")?.focus();
      } catch (err) { if (form.isConnected) showErrors(err); }
      finally { btn.disabled = false; btn.textContent = "Chạy thử trên dữ liệu thật"; }
    });
    get("btnDraft").addEventListener("click", () => { const p = collect(); if (p) save(p, "DRAFT"); });
    get("openSources").addEventListener("click", () => navigate("sources"));
    get("wizConn").addEventListener("change", loadTables);
    get("wizTableName").addEventListener("change", syncTable);
    get("wizLocal").addEventListener("click", ev => {
      if (ev.target.closest("#btnRegister")) openRegister(d, val("wizConn"), splitTable(), a => {
        d.assets.push(a);
        (d.data.mappings ||= []).push({ fqn: a.fqn, conn_id: a.conn_id, physical_schema: a.schema_name, physical_table: a.table_name, mapping_id: a.mapping_id });
        syncTable();
      });
    });
    // Chọn bảng từ danh mục OpenMetadata thì kết nối và tên bảng tự điền
    get("wizAsset").addEventListener("change", () => {
      const at = physicalOf(d.data, val("wizAsset"));
      if (at) {
        get("wizTableName").value = (at.schema_name ? at.schema_name + "." : "") + at.table_name;
        if (at.conn_id && at.conn_id !== val("wizConn")) { get("wizConn").value = at.conn_id; loadTables(); }
        else syncTable();
      }
      loadOmHints();
    });
    get("wizTpl").addEventListener("change", () => syncTemplate({}));
    form.addEventListener("change", ev => { if (ev.target.name === "rule_type" || ev.target.name === "consistency_type") syncRuleVisibility(); });
    syncTemplate(wiz.rule_spec);
    loadTables();
  }

  // Bảng OpenMetadata nằm ở đâu trong nguồn: theo liên kết đã có, chưa có thì theo tên
  function physicalOf(data, fqn) {
    const m = (data.mappings || []).find(x => x.fqn === fqn);
    if (m) return { conn_id: m.conn_id || "", schema_name: m.physical_schema || "", table_name: m.physical_table || "", mapping_id: m.mapping_id };
    const parts = String(fqn).split(".");
    return parts.length > 2 && (data.assets || []).some(a => a.fqn === fqn) ? { conn_id: "", schema_name: parts[parts.length - 2], table_name: parts[parts.length - 1] } : null;
  }

  async function renderMonitorConfig(container, state, navigate, opts) {
    container.innerHTML = UI.skeletonBlock(5);
    const subTab = (opts && opts.tab) || (opts && opts.openWizard ? "wizard" : (state.monitorTab || "list"));
    state.monitorTab = subTab;
    if (opts && opts.prefillAsset) state.wizard = Object.assign(state.newWizard(), { asset_fqn: opts.prefillAsset, asset_id: opts.prefillAssetId || "", table_name: opts.prefillAsset.split(".").pop() });

    try {
      const data = await API.get("/api/v2/monitors");
      const focusId = (opts && opts.monitorId) || "";
      const allMons = data.monitors || [];
      const mons = focusId ? allMons.filter(m => m.monitor_id === focusId) : allMons;
      const tpls = data.templates || [];
      const omTests = data.om_tests || { items: [] };
      const assets = data.assets || [];
      const conns = data.connections || [];
      const wiz = state.wizard;
      if (opts && opts.prefillAsset) Object.assign(wiz, physicalOf(data, opts.prefillAsset) || {});
      const tabs = [
        ["list", "Danh sách (" + allMons.length + ")"],
        ["om_tests", "Test case từ OpenMetadata (" + omTests.items.length + ")"],
        ["wizard", wiz.monitor_id ? "Sửa giám sát" : "Tạo giám sát"],
        ["catalog", "Mẫu cảnh báo (" + tpls.length + ")"],
      ];

      let body = "";
      if (subTab === "list") {
        const modeVi = { ACTIVE: ["PASS", "Chính thức"], SHADOW: ["SHADOW", "Theo dõi thử"], DRAFT: ["DRAFT", "Nháp"], PAUSED: ["INACTIVE", "Tạm dừng"], DISABLED: ["INACTIVE", "Đã tắt"], PENDING_APPROVAL: ["PENDING_APPROVAL", "Chờ duyệt"] };
        body = `
          <section class="card stack-sm">
            <div class="table-toolbar">
              ${focusId ? '<button type="button" class="btn btn-sm" id="btnAllMonitors">Xem tất cả giám sát</button>' : '<span class="small muted">Theo dõi thử: vẫn đo nhưng không mở sự cố.</span>' + (allMons.length > 8 ? '<input type="search" class="input toolbar-search" id="monSearch" placeholder="Lọc theo tên, bảng hoặc nhóm" aria-label="Lọc danh sách giám sát">' : "")}
              ${data.can_configure ? '<button type="button" class="btn btn-primary" id="btnNewMonitor">Tạo giám sát</button>' : ""}
            </div>
            ${mons.length ? `<div class="table-wrap"><table class="data-table">
              <thead><tr><th scope="col">Giám sát</th><th scope="col">Bảng</th><th scope="col">Phát hiện</th><th scope="col">Chế độ</th><th scope="col">Lần đo gần nhất</th>${data.can_configure ? '<th scope="col">Thao tác</th>' : ""}</tr></thead>
              <tbody>
                ${mons.map(function (m) {
                  const id = UI.esc(m.monitor_id), off = ["PAUSED", "DISABLED", "DRAFT"].includes(m.mode);
                  const act = (a, text, cls) => `<button type="button" ${cls ? `class="${cls}"` : ""} data-mon-act="${a}" data-mon-id="${id}">${text}</button>`;
                  return `<tr data-find="${UI.esc([m.name_vi, m.asset_fqn, m.monitor_id, DQ_GOALS_VI[m.dq_code], (modeVi[m.mode] || [])[1]].join(" ").toLowerCase())}">
                    <td><strong>${UI.esc(m.name_vi)}</strong><div class="mono xs muted">${id}</div></td>
                    <td class="small" title="${UI.esc(m.asset_fqn)}"><button type="button" class="link-btn" data-open-asset="${UI.esc(m.asset_id || m.asset_fqn)}">${UI.esc(m.asset_fqn.split(".").slice(-2).join("."))}</button></td>
                    <td class="small">${UI.esc(DQ_GOALS_VI[m.dq_code] || m.dq_code)}</td>
                    <td>${UI.statusBadge(...(modeVi[m.mode] || [m.mode]))}</td>
                    <td>${lastRunHtml(m, off)}</td>
                    ${data.can_configure ? `<td><div class="row-wrap">${(m.last_run || {}).cause && !off ? `<button type="button" class="btn btn-sm btn-primary" data-mon-edit="${id}">Sửa cấu hình</button>` : `<button type="button" class="btn btn-sm" data-mon-run="${id}">Đo ngay</button>`}
                      ${UI.menu("Khác", `${(m.last_run || {}).cause && !off ? `<button type="button" data-mon-run="${id}">Đo ngay</button>` : `<button type="button" data-mon-edit="${id}">Sửa</button>`}
                        ${data.can_activate && m.mode !== "ACTIVE" ? act("activate", "Bật chính thức") : ""}
                        ${off || m.mode === "ACTIVE" ? act("shadow", "Chuyển sang theo dõi thử") : ""}
                        ${m.mode === "DISABLED" ? "" : act("disable", "Tắt")}
                        ${act("clone", "Nhân bản")}
                        ${(m.history || []).length ? act("rollback", "Quay lại bản trước") : ""}`, `Thao tác khác với ${m.name_vi}`)}</div></td>` : ""}
                  </tr>`;
                }).join("")}
              </tbody>
            </table></div>` : UI.emptyState("Chưa có giám sát", data.can_configure ? "Bấm Tạo giám sát để bắt đầu." : "")}
          </section>`;
      } else if (subTab === "om_tests") {
        body = omTestsHtml(omTests);
      } else if (subTab === "catalog") {
        body = `
          <section class="card">
            <div class="card-header"><h2 class="card-title">Các dấu hiệu phát hiện được</h2></div>
            <div class="table-wrap"><table class="data-table">
              <thead><tr><th scope="col">Nhóm</th><th scope="col">Dấu hiệu</th><th scope="col">Kiểu phát hiện</th><th scope="col">Áp dụng</th></tr></thead>
              <tbody>
                ${tpls.map(function (t) {
                  return `<tr>
                    <td class="small" title="${UI.esc(t.dq_dimension)}">${UI.esc(DQ_GOALS_VI[t.dq_dimension])}</td>
                    <td><strong title="${UI.esc(t.alert_code)}">${UI.esc(t.name_vi)}</strong><div class="xs muted">${UI.esc(t.description_vi)}</div></td>
                    <td class="small">${UI.esc({ EARLY_DETECTION: "Phát hiện sớm", DETECTIVE: "Phát hiện khi đã xảy ra", PREVENTIVE: "Ngăn trước khi dùng", PREDICTIVE: "Dự báo" }[t.detection_type] || t.detection_type)}</td>
                    <td>${data.can_configure ? `<button type="button" class="btn btn-sm" data-pick-tpl="${UI.esc(t.alert_code)}">Dùng</button>` : "Chỉ đọc"}</td>
                  </tr>`;
                }).join("")}
              </tbody>
            </table></div>
          </section>`;
      } else {
        const editing = wiz.monitor_id;
        const lock = editing ? "disabled" : "";
        const f = (id, name, label, value, attrs, help) => `<div class="form-group"><label for="${id}">${label}</label><input class="input" id="${id}" name="${name}" value="${UI.esc(value ?? "")}" ${attrs || ""}>
          <span class="inline-error" data-err="${name}"></span>${help ? `<span class="form-help">${help}</span>` : ""}</div>`;
        body = `
          <form class="card stack-md" id="monForm" novalidate>
            ${editing ? `<h2 class="card-title">Sửa ${UI.esc(wiz.name_vi)}</h2>` : ""}
            ${f("wizName", "name_vi", "Tên giám sát", wiz.name_vi, 'maxlength="200" placeholder="Để trống: tự đặt theo dấu hiệu và bảng"', "Tên này hiện trong danh sách, trên sự cố và trong thông báo.")}
            <fieldset class="plain-fieldset stack-sm"><legend class="card-title">1. Bảng cần giám sát</legend>
              ${f("wizAsset", "asset_fqn", "Bảng trong danh mục OpenMetadata", wiz.asset_fqn, `list="wizAssets" autocomplete="off" ${lock} placeholder="Gõ tên bảng để tìm"`, "Chọn ở đây thì kết nối và tên bảng tự điền. Người phụ trách, mức quan trọng và báo cáo downstream lấy từ OpenMetadata.")}
              <div class="grid-3">
                <div class="form-group"><label for="wizConn">Kết nối</label>
                  <select class="select" id="wizConn" name="conn_id"><option value="">Chọn kết nối</option>${conns.filter(c => c.enabled || c.conn_id === wiz.conn_id).map(c => `<option value="${UI.esc(c.conn_id)}" ${c.conn_id === wiz.conn_id ? "selected" : ""}>${UI.esc(c.name)}</option>`).join("")}</select>
                  <span class="inline-error" data-err="conn_id"></span><span class="form-help">Chưa có kết nối cần dùng? <button type="button" class="link-btn" id="openSources">Mở trang Kết nối</button></span></div>
                ${f("wizTableName", "table_name", "Tên bảng trong nguồn", (wiz.schema_name ? wiz.schema_name + "." : "") + wiz.table_name, 'list="wizTables" autocomplete="off" placeholder="Chọn hoặc gõ tên bảng"', '<span id="wizTableNote"></span>')}
                ${f("wizPartCol", "partition_col", "Cột kỳ dữ liệu (partition)", wiz.partition_col, 'list="wizCols"', "Cột ngày cho biết dòng thuộc kỳ nào, ví dụ 2026-01-31. Mỗi kỳ được đo và so sánh riêng.")}
              </div>
              <div id="wizLocal"></div>
              <div id="wizOmHints"></div>
              <datalist id="wizTables"></datalist><datalist id="wizCols"></datalist>
              <datalist id="wizAssets">${assets.map(a => `<option value="${UI.esc(a.fqn)}"></option>`).join("")}</datalist>
            </fieldset>
            <fieldset class="plain-fieldset stack-sm"><legend class="card-title">2. Muốn phát hiện điều gì</legend>
              <div class="grid-2">
                <div class="form-group"><label for="wizTpl">Dấu hiệu bất thường</label>
                  <select class="select" id="wizTpl" name="alert_code" ${lock}><option value="">Chọn dấu hiệu</option>${Object.keys(DQ_GOALS_VI).map(dq => `<optgroup label="${UI.esc(DQ_GOALS_VI[dq])}">${tpls.filter(t => t.dq_dimension === dq).map(t => `<option value="${UI.esc(t.alert_code)}" ${t.alert_code === wiz.alert_code ? "selected" : ""}>${UI.esc(t.name_vi)}</option>`).join("")}</optgroup>`).join("")}</select>
                  <span class="inline-error" data-err="alert_code"></span><span class="form-help" id="wizTplNote"></span></div>
                <div id="wizColBox">${f("wizCol", "column_name", "Cột cần đo", wiz.column_name, 'list="wizCols"', "Tỷ lệ lỗi được tính trên các dòng của cột này trong từng kỳ.")}</div>
              </div>
            </fieldset>
            <fieldset class="plain-fieldset stack-sm" id="wizRules"><legend class="card-title">3. Ngưỡng</legend>
              <div class="grid-3" id="wizRuleFields"></div>
              <span class="inline-error" data-err="rule_spec"></span>
            </fieldset>
            <details ${wiz.consecutive_n > 1 ? "open" : ""}><summary>Tùy chọn nâng cao</summary><div class="grid-3">
              ${f("wizConsec", "consecutive_n", "Báo sau số kỳ lỗi liên tiếp", wiz.monitor_id ? wiz.consecutive_n : (wiz.consecutive_n > 1 ? wiz.consecutive_n : data.default_consecutive_n || 1), 'type="number" min="1" max="10"', "1: lỗi một kỳ là báo ngay. Tăng lên thì ít báo nhầm hơn nhưng biết muộn hơn đúng bằng số kỳ đó.")}
              ${f("wizWmCol", "watermark_col", "Cột thời điểm cập nhật (watermark)", wiz.watermark_col, 'list="wizCols"', "Dùng để biết dữ liệu trễ bao lâu và đã đổi kể từ lúc lỗi hay chưa. Thiếu cột này thì không xác minh phục hồi tự động được.")}
            </div></details>
            <div class="inline-error" data-err="_" role="alert"></div>
            <div class="row-wrap"><button type="submit" class="btn btn-primary" id="btnTrial">Chạy thử trên dữ liệu thật</button>
              <button type="button" class="btn" id="btnDraft">Lưu nháp</button><button type="button" class="btn btn-ghost" data-mon-tab="list">Hủy</button></div>
            <p class="small muted">Chạy thử đo lại các kỳ gần đây để bạn thấy ngưỡng này sẽ báo bao nhiêu lần. Không ghi gì vào bảng, không gửi thông báo.</p>
          </form>`;
      }

      container.innerHTML = `
        <div class="page-header">
          <div>
            <h1>Giám sát</h1>
            <p class="page-subtitle">Mỗi giám sát đo một dấu hiệu trên một bảng theo từng kỳ dữ liệu.</p>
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
          state.wizard = Object.assign(state.newWizard(), { alert_code: b.dataset.pickTpl });
          renderMonitorConfig(container, state, navigate, { tab: "wizard" });
        });
      });
      container.querySelector("#monSearch")?.addEventListener("input", ev => {
        const q = ev.target.value.trim().toLowerCase();
        container.querySelectorAll("tr[data-find]").forEach(tr => tr.classList.toggle("is-hidden", !tr.dataset.find.includes(q)));
      });
      container.querySelectorAll("[data-open-inc]").forEach(b => b.addEventListener("click", () => navigate("incident_detail", { incidentId: b.dataset.openInc })));
      container.querySelectorAll("[data-open-asset]").forEach(b => b.addEventListener("click", () => navigate("asset_detail", { fqn: b.dataset.openAsset, tab: "quality" })));
      container.querySelector("#btnAllMonitors")?.addEventListener("click", () => navigate("monitor_config", { tab: "list" }));
      container.querySelector("#btnNewMonitor")?.addEventListener("click", () => {
        state.wizard = state.newWizard();
        renderMonitorConfig(container, state, navigate, { tab: "wizard" });
      });
      container.querySelectorAll("[data-mon-edit]").forEach(b => b.addEventListener("click", () => {
        const m = mons.find(x => x.monitor_id === b.dataset.monEdit), c = m.config || {};
        state.wizard = Object.assign(state.newWizard(), {
          monitor_id: m.monitor_id, saved_mode: m.mode, saved_config: c, alert_code: m.alert_code, name_vi: m.name_vi, asset_fqn: m.asset_fqn, asset_id: m.asset_id || "",
          conn_id: c.conn_id || "", schema_name: c.schema_name || "", table_name: c.table_name || "", column_name: m.column_name || "",
          partition_col: c.partition_col || "observed_for", watermark_col: c.watermark_col || "updated_at", consecutive_n: c.consecutive_n || 1, rule_spec: c.rule_spec || {},
        });
        renderMonitorConfig(container, state, navigate, { tab: "wizard" });
      }));
      container.querySelectorAll("[data-mon-run]").forEach(b => b.addEventListener("click", async () => {
        const m = mons.find(x => x.monitor_id === b.dataset.monRun);
        const modal = UI.openModal("Đo ngay: " + m.name_vi, '<p role="status">Đang đo…</p>', '<button type="button" class="btn" data-close-modal>Đóng</button>');
        try {
          const r = await API.post(`/api/v2/monitors/${encodeURIComponent(m.monitor_id)}/run`, { force_rerun: true });
          if (!modal.isConnected) return;
          const st = String(r.eval_status || r.status || "UNKNOWN").replace("SHADOW_", "");
          modal.querySelector(".modal-body").innerHTML = `<div class="stack-sm" data-run-result="${UI.esc(r.status)}"><div>${UI.statusBadge(TRIAL_STATUS[st] ? st : "UNKNOWN", { PASS: "Bình thường", WARN: "Cảnh báo", FAIL: "Lỗi", INSUFFICIENT_DATA: "Chưa đủ dữ liệu" }[st] || "Không đo được")}</div>
            <p>${typeof (r.evaluated || {}).observed_value === "number" ? `Kỳ ${UI.esc(r.observed_for || "")} đo được <strong>${UI.esc(UI.metricVi(m.dq_code, r.evaluated.observed_value))}</strong>.${Array.isArray(r.evaluated.expected_range) ? ` ${UI.rangeLabel(m.dq_code)}: ${UI.esc(UI.rangeVi(m.dq_code, r.evaluated.expected_range))}.` : ""}${r.evaluated.limit_text ? ` ${UI.esc(r.evaluated.limit_text)}.` : ""}` : UI.esc(r.cause || UI.plain((r.collected || {}).detail || r.detail || r.reason || ""))}</p>
            ${r.forecast ? `<div class="notice-box small" data-forecast><strong>Sắp vượt ngưỡng.</strong> ${UI.esc(UI.forecastVi(m.dq_code, r.forecast))}</div>` : ""}
            ${(r.evaluated || {}).detail ? `<details><summary class="small">Chi tiết kỹ thuật</summary><p class="mono xs">${UI.esc(r.evaluated.detail)}</p></details>` : ""}
            ${r.incident_id ? `<button type="button" class="btn btn-primary" id="runOpenInc">Mở sự cố ${UI.esc(r.incident_id)}</button>` : ""}</div>`;
          modal.querySelector("#runOpenInc")?.addEventListener("click", () => { UI.closeModal(); navigate("incident_detail", { incidentId: r.incident_id }); });
          if (container.isConnected && state.currentView === "monitor_config") renderMonitorConfig(container, state, navigate, { tab: "list" });
        } catch (err) { if (modal.isConnected) modal.querySelector(".modal-body").innerHTML = `<div class="inline-error" role="alert">${UI.esc(err.message)}</div>`; }
      }));
      container.querySelectorAll("[data-mon-act]").forEach(b => b.addEventListener("click", () => {
        const m = mons.find(x => x.monitor_id === b.dataset.monId), act = b.dataset.monAct;
        const run = async () => {
          try {
            await API.post(`/api/v2/monitors/${encodeURIComponent(m.monitor_id)}/action`, { action: act });
            UI.showToast({ activate: "Đã bật chính thức. Từ kỳ sau có bất thường là mở sự cố.", shadow: "Đã chuyển sang theo dõi thử, không mở sự cố nữa.", disable: "Đã tắt giám sát. Bảng này không còn được đo.", clone: "Đã nhân bản. Bản mới đang theo dõi thử.", rollback: "Đã quay lại bản trước." }[act], "success");
            renderMonitorConfig(container, state, navigate, { tab: "list" });
          } catch (err) { UI.showToast(err.message, "error"); }
        };
        // RULE-03: chỉ hỏi lại với việc làm thay đổi cảnh báo đang chạy
        const ask = {
          activate: ["Bật chính thức?", "Từ kỳ sau, bất thường của giám sát này sẽ mở sự cố và gửi thông báo.", "Bật chính thức"],
          disable: ["Tắt giám sát?", "Bảng này sẽ không còn được đo theo giám sát này cho tới khi bật lại.", "Tắt giám sát"],
          rollback: ["Quay lại bản trước?", "Cấu hình và chế độ chạy trở về đúng bản đã lưu trước đó.", "Quay lại bản trước"],
        }[act] || (act === "shadow" && m.mode === "ACTIVE" ? ["Chuyển sang theo dõi thử?", "Giám sát vẫn đo nhưng ngừng mở sự cố và gửi thông báo.", "Chuyển"] : null);
        if (ask) UI.confirmDialog(ask[0], `${m.name_vi}. ${ask[1]}`, run, ask[2]);
        else run();
      }));
      if (subTab === "wizard") bindMonitorForm(container, state, navigate, { wiz, tpls, assets, conns, data });
    } catch (err) { container.innerHTML = UI.errorState(err.message); }
  }

  global.MonitorGovView = { renderMonitors: renderMonitorConfig };
})(window);
