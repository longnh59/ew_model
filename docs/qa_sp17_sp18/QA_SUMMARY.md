# QA_SUMMARY — Diễn tập liên vai và nghiệm thu độc lập SP-17 & SP-18

- **Base SP-16 SHA:** `2114fd970b406c2e2647fc0731a4981a9d36d4c8` (`feat/sp16-database-navigation`)
- **SP-17 SHA:** `f05739872ee83baee421dd2d5707bffa40b4b1e0` (`feat/sp17-om-source-import`)
- **SP-18 Candidate SHA (Round 1):** `8cc92086bd8e19d32fc4798ed75b7515cbb29de3` (`feat/sp18-ai-action-plans`)
- **Môi trường kiểm thử cục bộ:** Windows 11, Python 3.12.13 (`sqlite3`), Chromium thật (subagent `browser`), máy chủ cô lập `http://127.0.0.1:8766` (Round 1/Browser) & `8767` (Round 2), sandbox `%TEMP%`.
- **Giới hạn môi trường ghi nhận trung thực:**
  - Chưa cài `duckdb`, `psycopg2`/`psycopg`, `pymysql`, `pyodbc`, `oracledb`, `clickhouse_connect`, `playwright` trên máy cục bộ.
  - Không có endpoint OpenMetadata DEV thật -> nhánh OM REST chỉ đạt `CONTRACT_PASS` qua máy chủ loopback fixture; OM DEV live = **`BLOCKED`**.
  - Không có API key & phê duyệt chi phí LLM thương mại -> nhánh inference thật = **`BLOCKED`**; kiểm thử hợp đồng dùng test double giao thức gắn nhãn `PROTOCOL_DOUBLE` và kiểm thử luồng duyệt/thực thi bằng phương án thủ công.
  - PostgreSQL 16 thật không chạy cục bộ (kiểm chứng qua job CI `sp13-postgres` trên GitHub Actions).

## Kết quả diễn tập độc lập (Prompt 2)

- **Vòng 1** (`RUN_ID=QA-20261225044855-CEF4`, `SEED=672660`, tệp [`evidence/qa_drill_round1.json`](evidence/qa_drill_round1.json)): **8 PASS / 5 FAIL / 2 BLOCKED**.
  - Điều tra gốc rễ:
    - `A-06` (`403`): do script diễn tập lấy `items[0]` (sắp xếp FQN) trúng thực thể `telecom` thay vì `banking` -> RBAC EW chặn đúng `403`.
    - `B-01` (`INSUFFICIENT_DATA`): đúng hành vi SP-12B không chấp nhận mảng `baseline_history` do client truyền lên — bắt buộc chạy đủ kỳ sạch qua scheduler để tạo lịch sử xác thực trước khi phát hiện.
    - `D-02` / `D-03`: kéo theo do `B-01` chưa tạo sự cố runtime nên fallback sang `INC-003` (nguồn `sp06_source.db` khác DB QA).
- **Vòng 2** (`RUN_ID=QA-20261225044944-621C`, `SEED=509771`, tệp [`evidence/qa_drill_round2.json`](evidence/qa_drill_round2.json)): **13 PASS / 0 FAIL / 2 BLOCKED**.
  - Bảng SQLite mới sinh `qa_orders_9771`, chạy đủ **14 kỳ baseline sạch thực tế** qua scheduler, sau đó chạy kỳ lỗi `24/200 = 0.12` -> EW phát hiện **`ALERT_FAIL`, `observed=0.12`, sinh sự cố mới `INC-SCH-9F8D3E`**.
  - Khắc phục bởi harness QA -> đo lại **`PASS`**, không tự đóng (`auto_closed=False`), đóng thủ công **`RESOLVED`**, khởi động lại server -> giữ nguyên `RESOLVED`, kế hoạch `v3`, `2` lần chạy.
  - **Vòng 3 (Hồi quy sau sửa `BUG-UX-01`/`BUG-UX-02`)** (`RUN_ID=QA-20261225045547-8B1D`, `SEED=545376`, tệp [`evidence/qa_drill_round3_postfix.json`](evidence/qa_drill_round3_postfix.json)): **13 PASS / 0 FAIL / 2 BLOCKED**.
  - Sinh sự cố runtime mới `INC-SCH-4709F5` (`observed=0.12`, khớp oracle độc lập `24/200`).
  - Toàn bộ kiểm thử quyền, chống lộ bí mật, tách người lập/người duyệt, xung đột `409`, dry-run thật, chặn đóng sớm, không tự đóng, đóng thủ công `RESOLVED` và bền vững sau restart đều PASS.
- Hai mục `BLOCKED`: `A-04` (PG16 live cục bộ thiếu driver/server) và `C-02` (Commercial Live LLM thiếu khóa & xác nhận chi phí).

## Kiểm thử trình duyệt Chrome thật & Sửa lỗi UX/A11y

- `0` console error, `0` HTTP `>= 400` API error trên cả `/#/sources` và `/#/incident/INC-003`.
- Ảnh bằng chứng thật:
  - [`evidence/screenshots/sp17_sources_engineer_1366_light.png`](evidence/screenshots/sp17_sources_engineer_1366_light.png)
  - [`evidence/screenshots/sp17_sources_admin_om_picker_1366_light.png`](evidence/screenshots/sp17_sources_admin_om_picker_1366_light.png)
  - [`evidence/screenshots/sp18_incident_plans_ai_1920_dark.png`](evidence/screenshots/sp18_incident_plans_ai_1920_dark.png)
- Đã sửa 3 lỗi UX/A11y phát hiện từ trình duyệt thật (xem [`BUGS.md`](BUGS.md) & [`UX_FINDINGS.md`](UX_FINDINGS.md)) trên nhánh `feat/sp18-ai-action-plans` (cần xác minh lại bằng trình duyệt khi triển khai DEV/CI):
  1. Thêm `aria-selected` cho `[role="tab"]` trong `incident_view.js`.
  2. Thêm `flex-wrap: wrap` cho `.tabs` trong `components.css` (chống cắt tab `5. Lịch sử` ở `1366×768`).
  3. Hỗ trợ phím `Escape` đóng `#omImportPanel` và `#dbForm` trong `config_center_view.js` kèm trả focus về nút mở.

## Kết luận nghiệm thu tách biệt

| Phạm vi | Phán quyết | Điều kiện / Rủi ro còn lại |
|---|---|---|
| **Demo cục bộ (SQLite + OM Offline Fixture)** | **ĐẠT (PASS có ghi chú)** | Đủ bằng chứng SP-17/SP-18 đầu-cuối, 0 console/API error, không lộ mật khẩu/cấu hình thô, không sinh AI giả |
| **Pilot / DEV** | **CHỜ ĐIỀU KIỆN (CONDITIONAL)** | Cần kiểm chứng trên môi trường DEV có: (1) OpenMetadata REST thật + bot chỉ đọc, (2) PostgreSQL 16 + `psycopg`, (3) proxy OIDC/SSO thật, (4) khóa LLM thật & xác nhận chi phí, (5) kênh thông báo thật |
| **Production (PROD)** | **CHẶN (BLOCKED)** | Chưa chốt các quyết định `Q-26`, `Q-57`, `Q-58`, `Q-59`, TTL bằng chứng; chưa qua pentest/HA/restore thực tế |
