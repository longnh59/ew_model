/* SP-25: trang Job sửa dữ liệu (DEC-71). Quản trị viên khai báo trước việc được phép làm; AI và người lập phương án chỉ chọn trong danh sách này. */
(function (global) {
  "use strict";

  const OP_HELP = {
    reload_partition: "Dùng khi kỳ lỗi thiếu dòng hoặc sai giá trị, còn bảng nguồn (staging) thì đúng. Mọi dòng của kỳ đó được thay bằng dòng cùng kỳ ở bảng nguồn.",
    remove_duplicates: "Dùng khi cùng một khóa có nhiều dòng. Mỗi khóa trong kỳ chỉ giữ lại dòng mới nhất.",
  };

  function formHtml(job, data, conns) {
    const c = job.config || {}, isEdit = !!job.job_code;
    const f = (id, name, label, v, attrs, help) => `<div class="form-group"><label for="${id}">${label}</label><input class="input" id="${id}" name="${name}" value="${UI.esc(v ?? "")}" autocomplete="off" ${attrs || ""}><span class="inline-error" data-err="${name}"></span>${UI.help(help)}</div>`;
    const usable = conns.filter(x => data.write_dialects.includes(x.db_type) && (x.enabled || x.conn_id === job.conn_id));
    return `<form id="repairForm" class="stack-md" novalidate>
      ${f("rjName", "name_vi", "Tên job", job.name_vi, 'maxlength="120" placeholder="Nạp lại giao dịch ngày"', "Người lập phương án và AI thấy tên này khi chọn cách sửa.")}
      <fieldset class="plain-fieldset stack-sm"><legend>Sửa bảng nào</legend><div class="grid-2">
        <div class="form-group"><label for="rjConn">Kết nối</label><select class="select" id="rjConn" name="conn_id"><option value="">Chọn kết nối</option>${usable.map(x => `<option value="${UI.esc(x.conn_id)}" data-db="${UI.esc(x.db_type)}" ${x.conn_id === job.conn_id ? "selected" : ""}>${UI.esc(x.name)}</option>`).join("")}</select><span class="inline-error" data-err="conn_id"></span>${UI.help("Chỉ hiện các loại cơ sở dữ liệu hỗ trợ sửa.")}</div>
        ${f("rjTable", "table_name", "Bảng cần sửa", [job.schema_name, job.table_name].filter(Boolean).join("."), 'list="rjTables" placeholder="schema.bảng"', '<span id="rjTableNote">Chọn đúng bảng mà giám sát đang đo.</span>')}
        ${f("rjPart", "partition_col", "Cột kỳ dữ liệu (partition)", c.partition_col, 'list="rjCols"', "Job chỉ động vào các dòng của kỳ lỗi, không động vào kỳ khác.")}
      </div><datalist id="rjTables"></datalist><datalist id="rjCols"></datalist><span class="inline-error" data-err="schema_name"></span></fieldset>
      <fieldset class="plain-fieldset stack-sm"><legend>Sửa thế nào</legend>
        <div class="form-group"><label for="rjOp">Cách sửa</label><select class="select" id="rjOp" name="operation">${Object.entries(data.operations).map(([k, t]) => `<option value="${UI.esc(k)}" ${k === job.operation ? "selected" : ""}>${UI.esc(t)}</option>`).join("")}</select><span class="form-help" id="rjOpHelp"></span></div>
        <div class="grid-2" data-op="reload_partition">${f("rjSrc", "source_table", "Bảng nguồn có dữ liệu đúng", [c.source_schema, c.source_table].filter(Boolean).join("."), 'list="rjTables" placeholder="schema.bảng"', "Cần có đủ các cột của bảng cần sửa.")}</div>
        <div class="grid-2" data-op="remove_duplicates">
          ${f("rjKeys", "key_cols", "Các cột khóa", (c.key_cols || []).join(", "), 'placeholder="ma_giao_dich"', "Nhiều cột thì cách nhau bằng dấu phẩy.")}
          ${f("rjOrder", "order_col", "Cột xác định dòng mới nhất", c.order_col, 'list="rjCols"')}</div>
      </fieldset>
      <fieldset class="plain-fieldset stack-sm"><legend>Giới hạn an toàn</legend><div class="grid-2">
        ${f("rjMax", "max_rows", "Tối đa bao nhiêu dòng mỗi lần", c.max_rows, 'type="number" min="1" max="10000000"', "Kỳ nào nhiều hơn số này thì job dừng, không sửa. Đặt cao hơn một chút so với kỳ lớn nhất thường gặp.")}
        ${f("rjBackup", "backup_schema", "Schema chứa bản sao lưu", c.backup_schema, "", "Để trống: cùng schema với bảng cần sửa. Bản sao lưu dùng để hoàn tác, hệ thống không tự xóa.")}
        ${f("rjUser", "username", "Tài khoản ghi", c.username, 'data-remote', "Khác tài khoản chỉ đọc của kết nối. Cần quyền SELECT, INSERT, DELETE trên bảng và CREATE ở schema sao lưu.")}
        ${f("rjPass", "password", "Mật khẩu tài khoản ghi", "", 'type="password" autocomplete="new-password" data-remote', job.password_saved ? "Để trống để giữ mật khẩu đã lưu." : "Được mã hóa trước khi lưu, không hiện lại.")}
      </div></fieldset>
      <label class="small"><input type="checkbox" name="enabled" ${isEdit && !job.enabled ? "" : "checked"}> Cho phép dùng trong phương án</label>
      <div class="inline-error" data-err="_" role="alert"></div><div id="rjProbe" role="status"></div></form>`;
  }

  function openForm(job, data, conns, reload) {
    const modal = UI.openModal(job.job_code ? "Sửa job " + job.name_vi : "Thêm job sửa dữ liệu", formHtml(job, data, conns),
      '<button type="button" class="btn" data-close-modal>Hủy</button><button type="button" class="btn" id="rjCheck">Kiểm tra</button><button type="submit" form="repairForm" class="btn btn-primary">Kiểm tra và lưu</button>');
    const form = modal.querySelector("#repairForm"), q = id => form.querySelector("#" + id);
    let tables = [];
    const syncOp = () => {
      form.querySelectorAll("[data-op]").forEach(el => el.classList.toggle("is-hidden", el.dataset.op !== q("rjOp").value));
      q("rjOpHelp").textContent = OP_HELP[q("rjOp").value] || "";
    };
    const syncCols = () => {
      const t = tables.find(x => [x.schema, x.table].filter(Boolean).join(".") === q("rjTable").value.trim());
      q("rjCols").innerHTML = ((t || {}).columns || []).map(c => `<option value="${UI.esc(c.name)}"></option>`).join("");
    };
    const loadTables = async () => {
      const id = q("rjConn").value, local = q("rjConn").selectedOptions[0]?.dataset.db === "sqlite";
      form.querySelectorAll("[data-remote]").forEach(el => { el.closest(".form-group").classList.toggle("is-hidden", local); });
      if (!id) return;
      q("rjTableNote").textContent = "Đang đọc danh sách bảng…";
      try {
        const r = await API.post(`/api/v2/config/databases/${encodeURIComponent(id)}/discover`, { limit: 500, live_access: true });
        if (!form.isConnected || q("rjConn").value !== id) return;
        tables = r.tables || [];
        q("rjTables").innerHTML = tables.map(t => `<option value="${UI.esc([t.schema, t.table].filter(Boolean).join("."))}"></option>`).join("");
        q("rjTableNote").textContent = r.ok ? "Chọn đúng bảng mà giám sát đang đo." : "Không đọc được danh sách bảng, hãy gõ tên bảng.";
        syncCols();
      } catch (err) { if (form.isConnected) q("rjTableNote").textContent = "Không đọc được danh sách bảng: " + UI.plain(err.message); }
    };
    q("rjOp").addEventListener("change", syncOp);
    q("rjConn").addEventListener("change", loadTables);
    q("rjTable").addEventListener("change", syncCols);
    syncOp();
    loadTables();

    const split = v => { const p = v.trim().split("."); return [p.pop(), p.pop() || ""]; };
    const body = () => {
      const [table_name, schema_name] = split(q("rjTable").value), [source_table, source_schema] = split(q("rjSrc").value);
      return { job_code: job.job_code || "", name_vi: q("rjName").value.trim(), conn_id: q("rjConn").value, table_name, schema_name, operation: q("rjOp").value, partition_col: q("rjPart").value.trim(), source_table, source_schema,
        key_cols: q("rjKeys").value, order_col: q("rjOrder").value.trim(), max_rows: q("rjMax").value, backup_schema: q("rjBackup").value.trim(), username: q("rjUser").value.trim(), password: q("rjPass").value, enabled: form.enabled.checked };
    };
    const buttons = modal.querySelectorAll(".modal-footer button");
    const run = async save => {
      UI.fieldErrors(form, {});
      buttons.forEach(b => { b.disabled = true; });
      q("rjProbe").innerHTML = '<p class="small">Đang kiểm tra tài khoản và đọc thử, chưa thay đổi dữ liệu…</p>';
      try {
        const p = await API.post("/api/v2/repair-jobs/probe", body());
        if (!form.isConnected) return;
        if (!p.ok) {
          q("rjProbe").innerHTML = `${UI.statusBadge("FAIL", "Chưa dùng được")}${p.technical_detail ? `<details><summary class="small">Chi tiết kỹ thuật</summary><pre class="mono xs probe-detail">${UI.esc(p.technical_detail)}</pre></details>` : ""}`;
          UI.fieldErrors(form, { [p.field || "_"]: p.cause });
          return;
        }
        q("rjProbe").innerHTML = `<div class="notice-box small" data-repair-probe="ok">${UI.statusBadge("PASS", "Dùng được")} ${UI.esc(p.description)}
          ${p.period ? ` Thử tính kỳ ${UI.esc(p.period)}: đang có ${UI.metricVi("DQ-02", p.rows_before)}, sau khi sửa còn ${UI.metricVi("DQ-02", p.rows_after)}.` : " Bảng chưa có dữ liệu để thử tính."}
          ${p.write_checked ? "" : " Chưa kiểm tra được quyền ghi của tài khoản; quyền này chỉ biết khi chạy thật."}</div>`;
        if (!save) return;
        const r = await API.post("/api/v2/repair-jobs", body());
        UI.closeModal();
        UI.showToast(`Đã lưu job ${r.job.name_vi}. ${r.job.enabled ? "Job chỉ chạy khi một phương án có bước này được duyệt." : "Job đang tắt."}`, "success");
        reload();
      } catch (err) {
        if (!form.isConnected) return;
        q("rjProbe").innerHTML = "";
        UI.fieldErrors(form, { [(err.payload || {}).field || "_"]: err.message });
      } finally { buttons.forEach(b => { b.disabled = false; }); }
    };
    modal.querySelector("#rjCheck").addEventListener("click", () => run(false));
    form.addEventListener("submit", ev => { ev.preventDefault(); run(true); });
  }

  // Trả HTML và hàm gắn sự kiện để trang Quản trị đặt vào khung chung
  async function load(reload) {
    const [data, src] = await Promise.all([API.get("/api/v2/repair-jobs"), API.get("/api/v2/sources")]);
    const conns = src.connections || [], name = id => (conns.find(c => c.conn_id === id) || {}).name || id;
    const html = `<section class="card stack-sm">
      <div class="card-header"><h2 class="card-title">${data.jobs.length} job</h2><button type="button" class="btn btn-primary" id="btnNewRepair">Thêm job</button></div>
      <ol class="small muted plan-steps"><li>Khai báo ở đây bảng nào được sửa và sửa bằng cách nào.</li><li>Khi có sự cố ở bảng đó, AI hoặc kỹ sư chọn job này trong phương án.</li><li>Một người khác duyệt. Job sao lưu kỳ lỗi, sửa, đếm lại số dòng rồi mới ghi.</li><li>Kết quả không như ý thì bấm Hoàn tác ở trang sự cố.</li></ol>
      ${data.jobs.length ? `<div class="table-wrap"><table class="data-table"><thead><tr><th scope="col">Job</th><th scope="col">Bảng</th><th scope="col">Tối đa mỗi lần</th><th scope="col">Trạng thái</th><th scope="col">Thao tác</th></tr></thead>
        <tbody>${data.jobs.map((j, i) => `<tr data-repair-job="${UI.esc(j.job_code)}"><td><strong>${UI.esc(j.name_vi)}</strong><div class="small muted">${UI.esc(j.description)}</div></td>
          <td class="small"><span class="mono">${UI.esc([j.schema_name, j.table_name].filter(Boolean).join("."))}</span><div class="xs muted">${UI.esc(name(j.conn_id))}</div></td><td class="tabular">${UI.metricVi("DQ-02", j.config.max_rows)}</td>
          <td>${UI.statusBadge(j.enabled ? "PASS" : "INACTIVE", j.enabled ? "Đang dùng" : "Đã tắt")}</td>
          <td><div class="row-wrap"><button type="button" class="btn btn-sm" data-repair-edit="${i}">Sửa</button>${UI.menu("Khác", `<button type="button" data-repair-state="${j.enabled ? "disable" : "enable"}" data-i="${i}">${j.enabled ? "Tắt" : "Bật"}</button><button type="button" class="menu-danger" data-repair-state="delete" data-i="${i}">Xóa</button>`, `Thao tác khác với ${j.name_vi}`)}</div></td></tr>`).join("")}</tbody></table></div>`
      : UI.emptyState("Chưa có job nào", "Khi chưa có job, phương án chỉ gồm các bước đọc, đo lại và việc làm tay.")}</section>`;
    const bind = box => {
      box.querySelector("#btnNewRepair").addEventListener("click", () => openForm({ operation: "reload_partition" }, data, conns, reload));
      box.querySelectorAll("[data-repair-edit]").forEach(b => b.addEventListener("click", () => openForm(data.jobs[b.dataset.repairEdit], data, conns, reload)));
      box.querySelectorAll("[data-repair-state]").forEach(b => b.addEventListener("click", () => {
        const j = data.jobs[b.dataset.i], act = b.dataset.repairState;
        const run = async () => {
          try {
            await API.post(`/api/v2/repair-jobs/${encodeURIComponent(j.job_code)}/state`, { action: act });
            UI.showToast({ enable: "Đã bật ", disable: "Đã tắt ", delete: "Đã xóa " }[act] + j.name_vi, "success");
            reload();
          } catch (err) { UI.showToast(err.message, "error"); }
        };
        if (act === "enable") run();
        else UI.confirmDialog(act === "delete" ? "Xóa job?" : "Tắt job?", `${j.name_vi}. Phương án đã duyệt có dùng job này sẽ không chạy được nữa.`, run, act === "delete" ? "Xóa" : "Tắt");
      }));
    };
    return { html, bind };
  }

  global.RepairJobsView = { load };
})(window);
