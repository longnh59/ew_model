/* SP-M05 Reusable Accessible UI Components (Zero external CDN, Zero inline onclick/style) */
(function (global) {
  "use strict";

  function esc(val) {
    return String(val == null ? "" : val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  const ICONS = {
    database: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14a9 3 0 0 0 18 0V5M3 12a9 3 0 0 0 18 0"/></svg>',
    work: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M8 2v4M16 2v4M3 10h18"/></svg>',
    health: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M3 12h4l3-7 4 14 3-7h4"/></svg>',
    incident: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
    ai: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M9 12h6M12 9v6"/></svg>',
    config: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg>',
    gov: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>',
    search: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>',
    bell: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>',
    sun: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/></svg>',
    menu: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="18" x2="21" y2="18"/></svg>',
    close: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>',
  };

  function icon(name) { return ICONS[name] || ""; }

  const STATUS_META = {
    ALIVE: { cls: "badge-info", glyph: "•", label: "Đang hoạt động" },
    IDLE: { cls: "badge-info", glyph: "•", label: "Đang chờ" },
    NOT_SYNCED: { cls: "badge-info", glyph: "•", label: "Chưa đồng bộ" },
    UNAVAILABLE: { cls: "badge-info", glyph: "•", label: "Chưa có dữ liệu" },
    NOT_CONFIGURED: { cls: "badge-info", glyph: "•", label: "Chưa cấu hình" },
    PENDING_SYNC: { cls: "badge-info", glyph: "•", label: "Chờ đồng bộ" },
    INACTIVE: { cls: "badge-info", glyph: "•", label: "Đã tắt" },
    ACTIVE: { cls: "badge-info", glyph: "•", label: "Đang bật" },
    REMEASURED_FAIL: { cls: "badge-info", glyph: "•", label: "Đo lại chưa đạt" },
    REMEASURED_PASS: { cls: "badge-info", glyph: "•", label: "Đo lại đạt" },
    OWNERLESS_QUEUE: { cls: "badge-info", glyph: "•", label: "Chưa có người phụ trách" },
    PARTIAL_ROOT_ONLY: { cls: "badge-info", glyph: "•", label: "Mới phục hồi bảng gốc" },
    SYNCED: { cls: "badge-info", glyph: "•", label: "Đã đồng bộ" },
    NOT_REQUIRED: { cls: "badge-info", glyph: "•", label: "Không cần duyệt" },
    UNASSIGNED: { cls: "badge-info", glyph: "•", label: "Chưa giao" },
    PASS: { cls: "badge-pass", glyph: "✓", label: "Đạt" },
    WARN: { cls: "badge-warn", glyph: "!", label: "Cảnh báo" },
    FAIL: { cls: "badge-fail", glyph: "✕", label: "Lỗi" },
    SHADOW: { cls: "badge-shadow", glyph: "◎", label: "Chạy thử" },
    SKIP: { cls: "badge-skip", glyph: "–", label: "Bỏ qua" },
    MAINTENANCE: { cls: "badge-maint", glyph: "⚙", label: "Bảo trì" },
    INSUFFICIENT_DATA: { cls: "badge-warn", glyph: "?", label: "Thiếu dữ liệu" },
    NOT_EVALUATED: { cls: "badge-not-eval", glyph: "○", label: "Chưa đánh giá" },
    UNKNOWN: { cls: "badge-unknown", glyph: "?", label: "Không xác định" },
    RESOLVED: { cls: "badge-pass", glyph: "✓", label: "Đã xử lý" },
    CLOSED: { cls: "badge-pass", glyph: "✓", label: "Đã đóng" },
    NEW: { cls: "badge-fail", glyph: "●", label: "Mới mở" },
    ACKNOWLEDGED: { cls: "badge-info", glyph: "◐", label: "Đã tiếp nhận" },
    ASSIGNED: { cls: "badge-info", glyph: "→", label: "Đã giao" },
    IN_PROGRESS: { cls: "badge-info", glyph: "▸", label: "Đang xử lý" },
    PENDING_RECOVERY: { cls: "badge-warn", glyph: "↻", label: "Chờ xác minh phục hồi" },
    DELIVERED: { cls: "badge-pass", glyph: "✓", label: "Đã gửi" },
    RETRY_PENDING: { cls: "badge-warn", glyph: "↻", label: "Đang thử lại" },
    FAILED: { cls: "badge-fail", glyph: "✕", label: "Thất bại" },
    DEAD_LETTER: { cls: "badge-fail", glyph: "!", label: "Gửi hỏng" },
    DRAFT: { cls: "badge-unknown", glyph: "✎", label: "Nháp" },
    PROPOSED: { cls: "badge-info", glyph: "◆", label: "Đã đề xuất" },
    PENDING_APPROVAL: { cls: "badge-warn", glyph: "⧗", label: "Chờ phê duyệt" },
    APPROVED: { cls: "badge-pass", glyph: "✓", label: "Đã phê duyệt" },
    REJECTED: { cls: "badge-fail", glyph: "✕", label: "Đã từ chối" },
    SIMULATED: { cls: "badge-info", glyph: "▷", label: "Đã xem trước" },
    VERIFIED: { cls: "badge-pass", glyph: "✓", label: "Đã xác minh" },
    CANCELLED: { cls: "badge-unknown", glyph: "–", label: "Đã hủy" },
    PENDING: { cls: "badge-not-eval", glyph: "○", label: "Chưa chạy" },
    QUEUED: { cls: "badge-info", glyph: "⧗", label: "Đang xếp hàng" },
    RUNNING: { cls: "badge-info", glyph: "▸", label: "Đang chạy" },
    WAITING_MANUAL: { cls: "badge-warn", glyph: "⧗", label: "Chờ xác nhận thủ công" },
    AWAITING_MANUAL_CONFIRMATION: { cls: "badge-warn", glyph: "⧗", label: "Đang chờ xác nhận" },
    MANUAL_CONFIRMED: { cls: "badge-pass", glyph: "✓", label: "Đã xác nhận thủ công" },
    SKIPPED: { cls: "badge-unknown", glyph: "–", label: "Không cần chạy" },
    EXECUTED: { cls: "badge-pass", glyph: "✓", label: "Đã thực hiện" },
    PRECHECK_OK: { cls: "badge-pass", glyph: "✓", label: "Đủ điều kiện" },
    COMPLETED: { cls: "badge-pass", glyph: "✓", label: "Hoàn thành" },
    BLOCKED: { cls: "badge-fail", glyph: "✕", label: "Bị chặn" },
    UNVERIFIED: { cls: "badge-warn", glyph: "?", label: "Chưa xác minh" },
    PENDING_OUTBOX: { cls: "badge-info", glyph: "⧗", label: "Chờ gửi" },
    DRY_RUN: { cls: "badge-info", glyph: "◎", label: "Chưa gửi ra ngoài (đang tắt gửi thật)" },
    NOT_STARTED: { cls: "badge-not-eval", glyph: "○", label: "Chưa đo lại" },
    ASSET_TEAM: { cls: "badge-info", glyph: "•", label: "Đã giao đội" },
    TEAM_QUEUE: { cls: "badge-info", glyph: "•", label: "Chờ đội tiếp nhận" },
    STILL_FAILING: { cls: "badge-fail", glyph: "✕", label: "Vẫn còn lỗi" },
    PARTIALLY_RECOVERED: { cls: "badge-warn", glyph: "!", label: "Đỡ hơn nhưng chưa đạt" },
    PENDING_STABILITY: { cls: "badge-warn", glyph: "⧗", label: "Đạt, chờ thêm kỳ ổn định" },
    RECOVERED: { cls: "badge-pass", glyph: "✓", label: "Đã phục hồi" },
    DOWNSTREAM_UNRESOLVED: { cls: "badge-warn", glyph: "!", label: "Bảng downstream chưa ổn" },
    SOURCE_UNAVAILABLE: { cls: "badge-warn", glyph: "?", label: "Không đọc được nguồn" },
    DONE: { cls: "badge-pass", glyph: "✓", label: "Đã sửa" },
    UNDOING: { cls: "badge-info", glyph: "↺", label: "Đang hoàn tác" },
    UNDO_UNKNOWN: { cls: "badge-unknown", glyph: "?", label: "Chưa rõ đã hoàn tác xong" },
    ROLLED_BACK: { cls: "badge-info", glyph: "↺", label: "Đã hoàn tác" },
    NEEDS_RECONCILE: { cls: "badge-warn", glyph: "↻", label: "Cần đối soát" },
  };

  // Mã lý do của máy chủ -> câu người dùng hiểu và biết phải làm gì tiếp
  const REASON_VI = {
    REAL_EXECUTION: "chạy thật", ALL_RECOVERY_GATES_PASSED: "Mọi điều kiện phục hồi đều đạt.", METRIC_STILL_VIOLATING: "Số đo vẫn vượt ngưỡng. Kiểm tra lại bước sửa.",
    IMPROVED_BUT_OUTSIDE_SLA_OR_BAND: "Số đo đã giảm nhưng chưa về mức bình thường.", AWAITING_CONSECUTIVE_CLEAN_PERIODS: "Cần thêm kỳ đạt liên tiếp trước khi đóng.",
    STALE_WATERMARK_NOT_NEWER: "Bảng chưa có dữ liệu mới kể từ lúc phát hiện lỗi. Hãy sửa hoặc nạp lại dữ liệu rồi đo lại.",
    SAMPLE_BELOW_MINIMUM: "Kỳ này có quá ít dòng để kết luận.", DOWNSTREAM_IMPACTS_STILL_OPEN: "Bảng downstream vẫn còn sự cố chưa đóng.",
    SOURCE_DISCONNECTED_OR_TIMEOUT: "Không kết nối được nguồn. Kiểm tra kết nối rồi đo lại.", WRONG_PARTITION_EVIDENCE: "Kết quả đo không đúng kỳ của sự cố.", WRONG_DATA_SOURCE: "Kết quả đo không đúng bảng của sự cố.",
    MISSING_WATERMARK: "Bảng không có thời điểm cập nhật nên chưa so được trước và sau.", INVALID_WATERMARK_TIMESTAMP: "Thời điểm cập nhật của bảng không đúng định dạng.",
    MISSING_PARTITION_DATE: "Thiếu thông tin kỳ dữ liệu.", EVIDENCE_TTL_EXPIRED: "Kết quả đo lại đã cũ. Hãy đo lại.", INVALID_MEASURED_AT_FOR_TTL: "Không xác định được lúc đo. Hãy đo lại.",
  };
  const reasonVi = code => REASON_VI[code] || STATUS_META[code]?.label || plain(code || "");

  // Tên đội theo mã, nạp một lần lúc đăng nhập; mã không có trong danh mục thì giữ nguyên để còn tra được
  const TEAMS = Object.create(null);
  const setTeams = list => (list || []).forEach(t => { TEAMS[t.team_id] = t.name || t.team_id; });
  const teamVi = id => TEAMS[id] || id;

  // Bỏ mã nội bộ khỏi câu do máy chủ trả về trước khi hiện cho người dùng
  function plain(text) {
    return String(text ?? "").replace(/^BLOCKED(?: \([^)]*\))?:\s*/, "").replace(/\b(?:HTTP )?\((?:HTTP )?\d{3}\)/g, "")
      .replace(/\b[A-Z][A-Z]+(?:_[A-Z]+)*\b/g, w => REASON_VI[w] || (STATUS_META[w] && w !== "NEW" ? "“" + STATUS_META[w].label + "”" : w))
      .replace(/\b(?:team:)?(\w+)\b/g, (w, id) => TEAMS[id] || w);
  }

  const ACTION_VI = {
    claim: "Tiếp nhận sự cố", assign: "Phân công", create_action_plan: "Lập phương án", sp18_plan_edit: "Sửa phương án", sp18_plan_draft_from_ai: "Tạo phương án từ câu trả lời AI", manual_close_incident: "Đóng sự cố",
    remeasure_incident: "Đo lại", remeasure_failed_503: "Đo lại không đọc được nguồn", trigger_remeasure: "Yêu cầu đo lại", ai_diagnose: "Hỏi AI", ai_feedback: "Nhận xét câu trả lời AI", request_ai_advice: "Hỏi AI",
    ai_write_requested: "AI đề nghị phương án", ai_write_approved: "Cho phép AI ghi", ai_write_rejected: "Bỏ qua đề nghị của AI", ai_write_failed: "Không ghi được đề nghị của AI",
    plan_submit: "Gửi duyệt phương án", plan_approve: "Duyệt phương án", plan_reject: "Từ chối phương án", plan_simulate: "Xem trước phương án", plan_verify: "Xác minh phục hồi", plan_cancel: "Hủy phương án", sp18_run_enqueue_dry_run: "Xem trước phương án", sp18_run_enqueue_real_execution: "Chạy phương án",
    sp18_run_cancelled: "Hủy lần chạy", sp18_manual_step_confirmed: "Xác nhận đã làm bước thủ công", sp18_step_reconciled_executed: "Đối soát: bước đã xong", repair_rolled_back: "Hoàn tác dữ liệu", repair_job_saved: "Lưu job sửa dữ liệu", repair_job_enable: "Bật job sửa dữ liệu", repair_job_disable: "Tắt job sửa dữ liệu", repair_job_delete: "Xóa job sửa dữ liệu",
    scheduler_incident_created: "Hệ thống mở sự cố", scheduler_incident_updated: "Hệ thống ghi thêm kỳ lỗi", incident_priority_escalated: "Tăng mức ưu tiên", sla_escalation: "Quá hạn, chuyển cấp", owner_inactive_rerouted: "Chuyển người phụ trách",
    claim_incident: "Tiếp nhận sự cố", assign_incident: "Phân công", transfer_team: "Chuyển cho đội", scheduler_forecast_breach: "Dự báo sắp vượt ngưỡng", monitor_history_filled: "Đo bù các kỳ đã qua",
    local_table_registered: "Khai báo bảng chưa có trong OpenMetadata", ai_host_requested: "Xin dùng máy chủ AI", ai_host_decided: "Quyết định máy chủ AI",
    create_monitor: "Tạo giám sát", update_monitor: "Sửa giám sát", clone_monitor: "Nhân bản giám sát", monitor_activate: "Bật giám sát chính thức", monitor_shadow: "Chuyển giám sát sang theo dõi thử", monitor_disable: "Tắt giám sát", monitor_pause: "Tạm dừng giám sát", rollback_monitor: "Quay lại bản giám sát trước", monitor_trial_run: "Chạy thử giám sát", shadow_monitor_run: "Đo theo dõi thử",
    upsert_db_connection: "Lưu kết nối", probe_db_connection: "Kiểm tra kết nối", test_db_live_access: "Kiểm tra kết nối", update_config_section: "Sửa cấu hình", rollback_config: "Khôi phục cấu hình", scheduler_retry_reset: "Đặt lại lịch thử lại",
    sync_openmetadata: "Đồng bộ OpenMetadata", sp17_om_import: "Liên kết bảng OpenMetadata", sync_engine_incident: "Đồng bộ sự cố", auth_login: "Đăng nhập", notification_test: "Gửi thử thông báo", manual_replay: "Gửi lại thông báo", replay_outbox_dlq: "Gửi lại thông báo", confirm_delivered: "Đã gửi thông báo", record_dry_run: "Ghi nhận thông báo (chưa gửi thật)", enqueue: "Tạo thông báo",
    setup_wizard: "Kiểm tra thiết lập", change_user_teams: "Đổi đội của người dùng", revoke_principal: "Thu hồi quyền", asset_id_upgraded: "Cập nhật mã bảng", sp17_mapping_rollback: "Bỏ liên kết bảng", seed_demo_dataset: "Nạp dữ liệu mẫu", set_demo_source_state: "Đổi trạng thái nguồn giả lập",
  };
  const actionVi = a => ACTION_VI[a] || String(a || "").replace(/^sp\d+_(?:\d+_)?/, "").replaceAll("_", " ");

  // Số đo kèm đơn vị theo nhóm: tỷ lệ hiện %, số dòng và phút hiện số nguyên
  const RATE_DQ = ["DQ-03", "DQ-04", "DQ-05", "DQ-06", "DQ-07", "DQ-11", "DQ-13"];
  function metricVi(dq, v) {
    if (typeof v !== "number") return v == null ? "Không có dữ liệu" : String(v);
    const n = (x, d) => x.toLocaleString("vi-VN", { maximumFractionDigits: d });
    return RATE_DQ.includes(dq) ? n(v * 100, 2) + "%" : dq === "DQ-02" ? n(v, 0) + " dòng" : dq === "DQ-01" ? n(v, 0) + " phút" : n(v, 4);
  }

  // Khoảng bình thường bắt đầu từ 0 thì chỉ có mức trần là đáng nói
  // DQ-02, DQ-03 so với các kỳ đã đo, nhóm khác so với mức cho phép
  const rangeLabel = dq => ["DQ-02", "DQ-03"].includes(dq) ? "Các kỳ trước" : "Bình thường";

  function rangeVi(dq, r) {
    if (!Array.isArray(r)) return "";
    if (r[0] === r[1]) return metricVi(dq, 0);
    return r[0] === 0 && dq !== "DQ-02" ? "không quá " + metricVi(dq, r[1]) : `${metricVi(dq, r[0])} đến ${metricVi(dq, r[1])}`;
  }

  // Hạn xử lý dễ đọc: quá 90 phút thì tính theo giờ, quá 2 ngày thì theo ngày
  function slaOf(i) {
    if (["RESOLVED", "CLOSED"].includes(i.incident_status)) return ["badge-pass", "Đã đóng"];
    const m = Math.abs(i.sla_minutes_left), t = m < 90 ? m + " phút" : m < 2880 ? Math.round(m / 60) + " giờ" : Math.round(m / 1440) + " ngày";
    return i.overdue ? ["badge-fail", "Quá hạn " + t] : [i.sla_minutes_left <= 30 ? "badge-warn" : "badge-info", "Còn " + t];
  }

  function statusBadge(status, customLabel) {
    const key = String(status || "UNKNOWN").toUpperCase();
    const meta = STATUS_META[key] || { cls: "badge-unknown", glyph: "?", label: status || "Không xác định" };
    return `<span class="badge ${meta.cls}" data-status="${esc(key)}" title="${esc(key)}"><span aria-hidden="true">${meta.glyph}</span><span>${esc(customLabel || meta.label)}</span></span>`;
  }

  function priorityBadge(priority) {
    const p = String(priority || "P3").toUpperCase();
    const map = {
      P1: { cls: "badge-p1", glyph: "▲", text: "P1 · Khẩn cấp" },
      P2: { cls: "badge-p2", glyph: "◆", text: "P2 · Cao" },
      P3: { cls: "badge-p3", glyph: "●", text: "P3 · Trung bình" },
      P4: { cls: "badge-p4", glyph: "○", text: "P4 · Thấp" },
    };
    const m = map[p] || map.P3;
    return `<span class="badge ${m.cls}"><span aria-hidden="true">${m.glyph}</span><span>${esc(m.text)}</span></span>`;
  }

  function gridGlyph(status) {
    const m = {
      PASS: "✓", WARN: "!", FAIL: "✕", SHADOW: "S", SKIP: "–",
      MAINTENANCE: "M", INSUFFICIENT_DATA: "?", NOT_EVALUATED: "·", UNKNOWN: "?",
    };
    return m[String(status || "UNKNOWN").toUpperCase()] || "?";
  }

  // DEC-83: dự báo tính từ các kỳ đã đo, chỉ hiện khi giám sát có mức báo cố định
  const forecastVi = (dq, f) => `Theo xu hướng ${f.points} kỳ gần nhất, khoảng ${f.periods_ahead} kỳ nữa sẽ ${f.side === "low" ? "xuống dưới" : "vượt"} ${metricVi(dq, f.limit)}`;

  // opts: dq để đổi đơn vị, forecast để vẽ đoạn dự báo nét đứt
  function renderTimeSeriesSvg(points, thresholdHi, thresholdLo, opts) {
    const { dq, forecast } = opts || {}, unit = v => dq ? metricVi(dq, v) : v;
    const pts = (points || []).filter(function (p) { return p && typeof p.value === "number"; });
    if (!pts.length) {
      return '<div class="state-box small">Chưa có chuỗi điểm đo lịch sử để vẽ biểu đồ.</div>';
    }
    const W = 640, H = 190, PAD = 34;
    const vals = pts.map(function (p) { return p.value; });
    if (typeof thresholdHi === "number") vals.push(thresholdHi);
    if (typeof thresholdLo === "number") vals.push(thresholdLo);
    if (forecast) vals.push(forecast.projected, forecast.limit);
    const total = pts.length + (forecast ? forecast.periods_ahead : 0);
    const minV = Math.min.apply(null, vals);
    const maxV = Math.max.apply(null, vals);
    const span = (maxV - minV) || 1;
    const xOf = function (i) { return PAD + (i / Math.max(1, total - 1)) * (W - PAD * 2); };
    const yOf = function (v) { return H - PAD - ((v - minV) / span) * (H - PAD * 2); };

    const poly = pts.map(function (p, i) { return xOf(i).toFixed(1) + "," + yOf(p.value).toFixed(1); }).join(" ");
    let band = "";
    if (typeof thresholdHi === "number") {
      const yHi = yOf(thresholdHi).toFixed(1);
      band += `<line x1="${PAD}" y1="${yHi}" x2="${W - PAD}" y2="${yHi}" stroke="var(--critical)" stroke-dasharray="5 4" stroke-width="1.5"/>`;
      band += `<text x="${W - PAD}" y="${Math.max(12, Number(yHi) - 4)}" text-anchor="end" fill="var(--critical)" font-size="10">Ngưỡng trên: ${esc(unit(thresholdHi))}</text>`;
    }
    if (typeof thresholdLo === "number") {
      const yLo = yOf(thresholdLo).toFixed(1);
      band += `<line x1="${PAD}" y1="${yLo}" x2="${W - PAD}" y2="${yLo}" stroke="var(--warning)" stroke-dasharray="4 4" stroke-width="1.2"/>`;
    }
    const circles = pts.map(function (p, i) {
      const isBad = p.status === "FAIL" || p.status === "WARN";
      const fill = p.status === "FAIL" ? "var(--critical)" : (p.status === "WARN" ? "var(--warning)" : "var(--primary)");
      const r = isBad ? 5 : 3;
      return `<circle cx="${xOf(i).toFixed(1)}" cy="${yOf(p.value).toFixed(1)}" r="${r}" fill="${fill}"><title>${esc(p.date)}: ${esc(unit(p.value))} (${esc((STATUS_META[p.status] || {}).label || p.status)})</title></circle>`;
    }).join("");

    if (forecast) {
      const last = pts.length - 1;
      if (typeof thresholdHi !== "number" && typeof thresholdLo !== "number") {
        const y = yOf(forecast.limit).toFixed(1);
        band += `<line x1="${PAD}" y1="${y}" x2="${W - PAD}" y2="${y}" stroke="var(--critical)" stroke-dasharray="5 4" stroke-width="1.5"/><text x="${PAD + 4}" y="${Math.max(12, Number(y) - 4)}" fill="var(--critical)" font-size="10">Mức báo: ${esc(unit(forecast.limit))}</text>`;
      }
      band += `<line x1="${xOf(last).toFixed(1)}" y1="${yOf(pts[last].value).toFixed(1)}" x2="${xOf(total - 1).toFixed(1)}" y2="${yOf(forecast.projected).toFixed(1)}" stroke="var(--warning)" stroke-width="2" stroke-dasharray="3 4"/><text x="${W - PAD}" y="${H - 20}" text-anchor="end" fill="var(--warning)" font-size="10">Dự báo</text>`;
    }

    return `<svg class="metric-svg" viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Biểu đồ lịch sử chỉ số">
      <rect x="${PAD}" y="${PAD / 2}" width="${W - PAD * 2}" height="${H - PAD * 1.5}" fill="var(--surface-subtle)" rx="4"/>
      ${band}
      ${dq ? [0, pts.length - 1].filter((i, k) => !k || i).map(i => `<text x="${xOf(i).toFixed(1)}" y="${Math.min(H - PAD + 10, yOf(pts[i].value) + 14).toFixed(1)}" text-anchor="${i ? "end" : "start"}" fill="var(--text-muted)" font-size="10">${esc(unit(pts[i].value))}</text>`).join("") : ""}
      <polyline fill="none" stroke="var(--primary)" stroke-width="2" points="${poly}"/>
      ${circles}
      <text x="${PAD}" y="${H - 8}" fill="var(--text-muted)" font-size="10">${esc(pts[0].date)}</text>
      <text x="${Math.max(PAD + 110, xOf(pts.length - 1)).toFixed(1)}" y="${H - 8}" text-anchor="end" fill="var(--text-muted)" font-size="10">${pts.length > 1 ? esc(pts[pts.length - 1].date) : ""}</text>
    </svg>`;
  }

  function renderSparklineSvg(values) {
    const xs = (values || []).filter(function (v) { return typeof v === "number"; });
    if (xs.length < 2) return '<span class="muted xs">—</span>';
    const W = 90, H = 24, P = 2;
    const lo = Math.min.apply(null, xs), hi = Math.max.apply(null, xs), sp = (hi - lo) || 1;
    const pts = xs.map(function (v, i) {
      const x = P + (i / (xs.length - 1)) * (W - 2 * P);
      const y = H - P - ((v - lo) / sp) * (H - 2 * P);
      return x.toFixed(1) + "," + y.toFixed(1);
    }).join(" ");
    return `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" aria-hidden="true"><polyline fill="none" stroke="var(--primary)" stroke-width="1.6" points="${pts}"/></svg>`;
  }

  // DEC-86: job nạp dữ liệu và lần chạy gần nhất, trạng thái đọc từ OpenMetadata
  const jobLink = j => j.om_url ? `<a href="${esc(j.om_url)}" target="_blank" rel="noopener noreferrer">${esc(j.name)}</a>` : esc(j.name);
  const jobRun = r => r ? `${statusBadge(r.status, { PASS: "Chạy đạt", FAIL: "Chạy lỗi", RUNNING: "Đang chạy" }[r.status])}<div class="xs muted">${esc(time(r.at) || "")}${r.failed_task ? `, dừng ở bước ${esc(r.failed_task)}` : ""}</div>` : '<span class="muted small">Chưa có lần chạy nào</span>';
  function renderJobs(jobs) {
    return `<section class="card stack-sm"><h2 class="card-title">Job nạp dữ liệu (${jobs.length})</h2>${jobs.length ? `<div class="table-wrap"><table class="data-table"><thead><tr><th scope="col">Job</th><th scope="col">Nạp vào bảng</th><th scope="col">Lần chạy gần nhất</th></tr></thead>
      <tbody>${jobs.map(j => `<tr><td>${jobLink(j)}</td><td class="mono xs">${j.feeds.map(f => esc(f.split(".").slice(-2).join("."))).join("<br>")}</td><td>${jobRun(j.last_run)}</td></tr>`).join("")}</tbody></table></div>`
      : '<p class="small muted">OpenMetadata chưa ghi job nào trên lineage của bảng này.</p>'}</section>`;
  }

  function renderLineageSvg(rootName, upstreams, downstreams) {
    const ups = (upstreams || []).slice(0, 4);
    const dns = (downstreams || []).slice(0, 5);
    const rows = Math.max(ups.length, dns.length, 1);
    const H = Math.max(140, rows * 44 + 24);
    const W = 680;
    const midY = H / 2;
    const shortNode = function (raw) {
      const s = String(raw || "");
      const tail = s.split(".").pop() || s;
      return tail.length > 22 ? tail.slice(0, 21) + "…" : tail;
    };
    let svg = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Sơ đồ ảnh hưởng lineage">`;

    ups.forEach(function (u, idx) {
      const y = 26 + idx * 42;
      svg += `<line x1="180" y1="${y}" x2="255" y2="${midY}" stroke="var(--border-strong)" stroke-width="1.5"/>`;
      svg += `<rect x="10" y="${y - 14}" width="170" height="28" rx="5" fill="var(--surface-subtle)" stroke="var(--border)"/>`;
      svg += `<text x="18" y="${y + 4}" font-size="11" fill="var(--text-primary)"><title>${esc(String(u))}</title>${esc(shortNode(u))}</text>`;
    });

    svg += `<rect x="255" y="${midY - 18}" width="175" height="36" rx="6" fill="var(--critical-bg)" stroke="var(--critical)" stroke-width="1.8"/>`;
    svg += `<text x="342" y="${midY + 4}" text-anchor="middle" font-size="11" font-weight="600" fill="var(--critical)"><title>${esc(String(rootName))}</title>${esc(shortNode(rootName))}</text>`;

    dns.forEach(function (d, idx) {
      const y = 26 + idx * 42;
      const label = typeof d === "string" ? d : (d.name || d.fqn || d.id || "");
      svg += `<line x1="430" y1="${midY}" x2="495" y2="${y}" stroke="var(--warning)" stroke-width="1.5"/>`;
      svg += `<rect x="495" y="${y - 14}" width="175" height="28" rx="5" fill="var(--warning-bg)" stroke="var(--warning-border)"/>`;
      svg += `<text x="503" y="${y + 4}" font-size="11" fill="var(--warning)"><title>${esc(String(label))}</title>${esc(shortNode(label))}</text>`;
    });

    svg += "</svg>";
    return svg;
  }

  let _lastFocused = null;
  // Thông báo góc màn hình. Việc xong tự ẩn; cảnh báo và lỗi ở lại đến khi người dùng đóng, chuyển trang hoặc làm lại thành công.
  const TOAST = { success: ["✓", "Xong"], error: ["✕", "Chưa thực hiện được"], warn: ["!", "Cần chú ý"], info: ["i", "Thông tin"] };
  function showToast(msg, kind) {
    const k = TOAST[kind] ? kind : "info";
    let box = document.getElementById("toastContainer");
    if (!box) {
      box = document.createElement("div");
      box.id = "toastContainer";
      box.className = "toast-container";
      document.body.appendChild(box);
      box.addEventListener("click", function (ev) { const b = ev.target.closest("[data-toast-close]"); if (b) b.parentElement.remove(); });
    }
    if (k === "success") clearToasts();
    const text = plain(msg);
    box.querySelectorAll(".toast").forEach(function (t) { if (t.dataset.text === text) t.remove(); });
    const el = document.createElement("div");
    el.className = "toast toast-" + k;
    el.dataset.text = text;
    el.setAttribute("role", k === "error" ? "alert" : "status");
    el.innerHTML = `<span class="toast-glyph" aria-hidden="true">${TOAST[k][0]}</span><div><strong>${TOAST[k][1]}</strong><div>${esc(text)}</div></div><button type="button" class="icon-btn" data-toast-close aria-label="Đóng thông báo">${icon("close")}</button>`;
    box.appendChild(el);
    while (box.children.length > 3) box.firstElementChild.remove();
    if (k === "success" || k === "info") setTimeout(function () { el.remove(); }, 6000);
  }
  function clearToasts() { document.querySelectorAll("#toastContainer .toast").forEach(function (t) { t.remove(); }); }

  // Dòng giải thích dưới ô nhập
  const help = text => text ? `<span class="form-help">${text}</span>` : "";

  function openDrawer(title, bodyHtml) {
    closeDrawer();
    _lastFocused = document.activeElement;
    const backdrop = document.createElement("div");
    backdrop.id = "activeDrawer";
    backdrop.className = "overlay-backdrop";
    backdrop.innerHTML = `<aside class="drawer-panel" role="dialog" aria-modal="true" aria-label="${esc(title)}">
      <div class="drawer-header"><strong>${esc(title)}</strong><button type="button" class="icon-btn" data-close-drawer aria-label="Đóng ngăn chi tiết">${icon("close")}</button></div>
      <div class="drawer-body">${bodyHtml}</div>
    </aside>`;
    backdrop.addEventListener("click", function (ev) {
      if (ev.target === backdrop || ev.target.closest("[data-close-drawer]")) closeDrawer();
    });
    document.body.appendChild(backdrop);
    const closeBtn = backdrop.querySelector("[data-close-drawer]");
    if (closeBtn) closeBtn.focus();
  }

  function closeDrawer() {
    const el = document.getElementById("activeDrawer");
    if (el) {
      el.remove();
      if (_lastFocused && typeof _lastFocused.focus === "function") _lastFocused.focus();
    }
  }

  function openModal(title, bodyHtml, footerHtml) {
    closeModal();
    _lastFocused = document.activeElement;
    const backdrop = document.createElement("div");
    backdrop.id = "activeModal";
    backdrop.className = "modal-backdrop";
    backdrop.innerHTML = `<div class="modal-box" role="dialog" aria-modal="true" aria-label="${esc(title)}">
      <div class="modal-header"><strong>${esc(title)}</strong><button type="button" class="icon-btn" data-close-modal aria-label="Đóng hộp thoại">${icon("close")}</button></div>
      <div class="modal-body">${bodyHtml}</div>
      ${footerHtml ? `<div class="modal-footer">${footerHtml}</div>` : ""}
    </div>`;
    backdrop.addEventListener("click", function (ev) {
      if (ev.target === backdrop || ev.target.closest("[data-close-modal]")) closeModal();
    });
    document.body.appendChild(backdrop);
    const focusables = backdrop.querySelectorAll("button, input, select, textarea, [tabindex]:not([tabindex='-1'])");
    if (focusables.length) focusables[0].focus();
    // Focus trap inside modal
    backdrop.addEventListener("keydown", function (ev) {
      if (ev.key !== "Tab" || !focusables.length) return;
      const first = focusables[0], last = focusables[focusables.length - 1];
      if (ev.shiftKey && document.activeElement === first) { ev.preventDefault(); last.focus(); }
      else if (!ev.shiftKey && document.activeElement === last) { ev.preventDefault(); first.focus(); }
    });
    return backdrop;
  }

  function closeModal() {
    const el = document.getElementById("activeModal");
    if (el) {
      el.remove();
      if (_lastFocused && typeof _lastFocused.focus === "function") _lastFocused.focus();
    }
  }

  function confirmDialog(title, message, onConfirm, confirmLabel) {
    const modal = openModal(
      title,
      `<p>${esc(message)}</p>`,
      `<button type="button" class="btn" data-close-modal>Hủy</button><button type="button" class="btn btn-primary" data-confirm-ok>${esc(confirmLabel || "Xác nhận")}</button>`
    );
    modal.querySelector("[data-confirm-ok]").addEventListener("click", function () {
      closeModal();
      if (typeof onConfirm === "function") onConfirm();
    });
  }

  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") {
      if (document.getElementById("activeModal")) closeModal();
      else if (document.getElementById("activeDrawer")) closeDrawer();
    }
  });

  function emptyState(title, desc) {
    return `<div class="state-box"><strong>${esc(title)}</strong><p class="small muted">${esc(desc || "")}</p></div>`;
  }

  function errorState(msg, retryAttr) {
    return `<div class="state-box state-box-error" role="alert"><strong>Chưa tải được trang này</strong><p class="small">${esc(plain(msg))}</p>${retryAttr ? `<button type="button" class="btn btn-sm" ${retryAttr}>Thử lại</button>` : ""}</div>`;
  }

  function skeletonBlock(lines) {
    let out = '<div class="card" aria-busy="true" aria-label="Đang tải dữ liệu">';
    for (let i = 0; i < (lines || 4); i++) out += '<div class="skeleton-line"></div>';
    return out + "</div>";
  }

  // RULE-04: lỗi nằm ngay dưới ô nhập ([data-err="tên ô"]); lỗi không thuộc ô nào hiện ở [data-err="_"]
  function fieldErrors(root, errs) {
    root.querySelectorAll("[data-err]").forEach(function (el) { el.textContent = ""; });
    root.querySelectorAll("[aria-invalid]").forEach(function (el) { el.removeAttribute("aria-invalid"); });
    let first = null;
    Object.entries(errs || {}).forEach(function ([name, raw]) {
      const msg = plain(raw);
      const key = CSS.escape(name);
      const input = root.querySelector(`[name="${key}"]`);
      const slot = root.querySelector(`[data-err="${key}"]`) || root.querySelector('[data-err="_"]');
      if (slot) slot.textContent = (slot.textContent ? slot.textContent + " " : "") + msg;
      if (!input) return;
      input.setAttribute("aria-invalid", "true");
      const box = input.closest("details");
      if (box) box.open = true;
      first = first || input;
    });
    if (first) first.focus();
  }

  // Nút mở danh sách thao tác phụ. Dùng <details> sẵn có của trình duyệt.
  function menu(label, itemsHtml, ariaLabel) {
    return `<details class="menu"><summary class="btn btn-sm" aria-label="${esc(ariaLabel || label)}">${esc(label)} ▾</summary><div class="menu-list">${itemsHtml}</div></details>`;
  }
  document.addEventListener("toggle", function (ev) {
    const m = ev.target;
    if (!m.classList || !m.classList.contains("menu") || !m.open) return;
    document.querySelectorAll("details.menu[open]").forEach(function (o) { if (o !== m) o.open = false; });
    // vị trí cố định theo màn hình để không bị khung cuộn của bảng cắt mất
    const r = m.getBoundingClientRect(), list = m.querySelector(".menu-list");
    list.style.top = Math.min(r.bottom + 4, window.innerHeight - list.offsetHeight - 8) + "px";
    list.style.left = Math.max(8, r.right - list.offsetWidth) + "px";
  }, true);
  const closeMenus = function (ev) {
    document.querySelectorAll("details.menu[open]").forEach(function (o) { if (ev.type !== "click" || !o.contains(ev.target) || ev.target.closest(".menu-list")) o.open = false; });
  };
  document.addEventListener("click", closeMenus);
  document.addEventListener("scroll", closeMenus, true);

  // Mốc thời gian (ISO hoặc epoch giây) theo giờ Việt Nam; giá trị không phải thời gian thì giữ nguyên.
  function time(v) {
    if (v == null || v === "") return "—";
    const d = typeof v === "number" ? new Date(v * 1000) : (/^\d{4}-\d\d-\d\dT/.test(v) ? new Date(v) : null);
    if (!d || isNaN(d)) return String(v);
    return d.toLocaleString("vi-VN", { timeZone: "Asia/Ho_Chi_Minh", hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit", year: "numeric" });
  }

  global.UI = {
    fieldErrors, menu, time,
    originVi: key => ({ENGINE_GENERATED:"Hệ thống phát hiện",MOCK_DELIVERY:"Mô phỏng gửi tin",WORKFLOW_FIXTURE:"Tình huống thử nghiệm",SYNTHETIC:"Dữ liệu mô phỏng",LIVE:"Nguồn thực"})[key] || key,
    roleVi: value => String(value || "").replace("Data Engineer","Kỹ sư dữ liệu").replace("Data Owner","Chủ sở hữu dữ liệu").replace("Data Steward","Quản lý chất lượng dữ liệu").replace("Data Platform Ops","Vận hành nền tảng").replace("Administrator","Quản trị viên").replace("Manager","Quản lý").replace("scheduler","Hệ thống").replace("System","Hệ thống").replace("NoAccess","Chưa cấp quyền"),
    unitVi: key => ({banking:"Ngân hàng",finance:"Tài chính",customer:"Khách hàng",telecom:"Viễn thông",ecommerce:"Thương mại điện tử",hr:"Nhân sự",public:"Dữ liệu công",central:"Toàn hệ thống",unassigned:"Chưa gán miền"})[key] || key,
    esc, icon, statusBadge, priorityBadge, gridGlyph,
    renderTimeSeriesSvg, renderSparklineSvg, renderLineageSvg, renderJobs, jobLink, jobRun,
    showToast, clearToasts, help, plain, setTeams, teamVi, reasonVi, actionVi, metricVi, rangeVi, rangeLabel, forecastVi, slaOf, openDrawer, closeDrawer, openModal, closeModal, confirmDialog,
    emptyState, errorState, skeletonBlock,
  };
})(window);
