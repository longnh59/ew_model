(function () {
  "use strict";
  const root = document.getElementById("showcaseRoot");
  const statuses = ["PASS", "WARN", "FAIL", "SHADOW", "SKIP", "MAINTENANCE", "INSUFFICIENT_DATA", "NOT_EVALUATED", "UNKNOWN"];
  root.innerHTML = `
    <div>
      <h2 class="card-title">Trạng thái chuẩn (Luôn kèm ký hiệu + nhãn tiếng Việt)</h2>
      <div class="row-wrap">${statuses.map(function (s) { return UI.statusBadge(s); }).join("")}</div>
    </div>
    <div>
      <h2 class="card-title">Mức ưu tiên &amp; Nút thao tác</h2>
      <div class="row-wrap">
        ${UI.priorityBadge("P1")} ${UI.priorityBadge("P2")} ${UI.priorityBadge("P3")} ${UI.priorityBadge("P4")}
        <button type="button" class="btn btn-primary" id="btnShowToast">Toast</button>
        <button type="button" class="btn" id="btnShowDrawer">Drawer</button>
        <button type="button" class="btn btn-danger" id="btnShowModal">Modal xác nhận</button>
      </div>
    </div>
    <div>
      <h2 class="card-title">Biểu đồ SVG lịch sử &amp; Lineage</h2>
      ${UI.renderTimeSeriesSvg([
        { date: "2026-12-16", value: 1.9, status: "PASS" },
        { date: "2026-12-17", value: 2.1, status: "PASS" },
        { date: "2026-12-18", value: 2.0, status: "PASS" },
        { date: "2026-12-19", value: 3.8, status: "WARN" },
        { date: "2026-12-20", value: 7.3, status: "FAIL" },
      ], 5.0, 0.5)}
    </div>
  `;
  document.getElementById("btnToggleTheme").addEventListener("click", function () {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
  });
  document.getElementById("btnShowToast").addEventListener("click", function () { UI.showToast("Thông báo mẫu hệ thống", "success"); });
  document.getElementById("btnShowDrawer").addEventListener("click", function () { UI.openDrawer("Ngăn chi tiết mẫu", "<p>Bấm Escape để đóng drawer và trả focus.</p>"); });
  document.getElementById("btnShowModal").addEventListener("click", function () { UI.confirmDialog("Xác nhận thao tác", "Đây là hộp thoại xác nhận có focus trap.", function () { UI.showToast("Đã xác nhận", "info"); }); });
})();
