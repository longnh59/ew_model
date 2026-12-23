# Báo cáo Kiểm chứng Offline SP-02 → SP-05 & Checklist DEV SP-06

> [!IMPORTANT]
> **Cảnh báo phạm vi kiểm chứng:** Toàn bộ trạng thái `PASS` trong báo cáo này là **kết quả giả lập offline** (chạy trên fixture, SQLite trong bộ nhớ, transport giả và mock LLM). **Chưa có hạng mục tích hợp máy chủ thật nào đạt trước SP-06.** Mọi thành phần phụ thuộc máy chủ Datamind / OpenMetadata / IdP đều được đánh dấu **`BLOCKED`**.

- **Nhánh làm việc:** `feat/sp01-om-offline` (tạo từ nền `dd42a9fdf6fbb3f48d4be681ffbf0a5fd4085049`)
- **Môi trường kiểm thử cục bộ:** Windows · Python `3.12.13` (`-W default`) · không cài OpenMetadata, không chạy Docker, không đọc token thật, không gọi mạng ra ngoài.
- **Kiểm tra ranh giới phạm vi (`git diff --stat dd42a9f -- dq_ew/ live_lab/`):** **0 dòng thay đổi** trong `dq_ew/` (giữ nguyên 100% thuật toán phát hiện) và **0 dòng thay đổi** trong `live_lab/` (không phát triển tiếp UI standalone EW).

---

## 1. Tổng hợp Commit theo từng Sprint

| Sprint | Vai trò | Commit | Nội dung chính |
|---|---|---|---|
| **SP-01 (Baseline)** | Hợp đồng nền | `809cc0b` | Áp dụng nguyên bản `SP01_OM_Offline.patch` lên `dd42a9f`; xác nhận `OfflineContractTests` 6/6 PASS (giả lập) trước khi sửa mã. |
| **SP-02** | Agent 1 — IAM & Catalog | `5afdd34` | Thêm `om_iam_catalog.py` + `test_sp02_iam_catalog.py` + 1 dòng `asset_id` trong `openmetadata_adapter.py:192`. Lưu nhiều owner theo `(owner_id, owner_type)`, migration + rollback, kiểm thử đổi tên/trùng tên/thiếu owner/thu hồi quyền/không suy quyền từ owner, đề xuất ma trận quyền `Q-26`. |
| **SP-03** | Agent 2 — Tích hợp | `a24736b` | Thêm `om_offline_sync.py` + `test_sp03_integration_sync.py`. Transport giả cho TestCase & TestCaseResult, bảng ánh xạ ID tách biệt, outbox bền vững, đối soát đọc lại sau timeout, chống thông báo kép, không tự đóng (`Q-59`), phục hồi đúng thứ tự thời gian sau mất kết nối. |
| **SP-04 & SP-05** | Agent 3 — Trải nghiệm & AI | `ca0def5` | Thêm `om_ai_advisor.py`, `prototype_sp05_operator_flow.html`, `test_sp04_sp05_ai_prototype.py`. Trợ lý AI chỉ đọc (cấm SQL/đổi trạng thái, chặn PII/dòng thô, fallback khi mất LLM) và prototype luồng người trực OM-first kèm ảnh chụp trình duyệt và sơ đồ SP-06. |
| **QA & SP-06** | Agent 4 — QA độc lập | *(commit này)* | Tổng hợp kết quả kiểm thử âm, hồi quy toàn repo (`123/123` giả lập), danh mục `BLOCKED`, checklist `SP-06` trên DEV và điều kiện dừng trước `SP-07`. |

---

## 2. Báo cáo chi tiết 4 Agent

### 2.1. Agent 1 — IAM & Catalog (`SP-02`, commit `5afdd34`)

- **Diff:**
  - `datamind_deploy/openmetadata_adapter.py:191-194`: bổ sung `"asset_id": item.get("id", "")` trong `fetch_tables_metadata()` (tương thích ngược 100%).
  - `datamind_deploy/om_iam_catalog.py`:
    - Ma trận đề xuất `Q-26`: `om_iam_catalog.py:18-100` (`Q26_PROPOSED_PERMISSION_MATRIX`, trạng thái `PROPOSED_PENDING_Q26`).
    - Migration lên/xuống có rollback: `om_iam_catalog.py:107-187` (`migrate_up`, `migrate_down`).
    - Fixture tình huống nghiệm thu (`svc.db.sales.orders` 2 owner `team:Ops` + `user:Lan`, 3 báo cáo phụ thuộc, `svc.db.archive.orders` trùng tên thiếu owner, 6 chủ thể gồm ngoài phạm vi & bị thu hồi & chỉ có tên owner & bot): `om_iam_catalog.py:190-335` (`build_sp02_fixture`).
    - Kho catalog khóa bằng `asset_id` (UUID), bảng `om_asset_owners`, lịch sử đổi tên `om_asset_fqn_history`, cạnh lineage `om_lineage_edges`: `om_iam_catalog.py:372-558` (`CatalogRepository`).
    - Kiểm tra quyền RBAC không suy quyền từ owner: `om_iam_catalog.py:561-658` (`PolicyAuthorizer.authorize`).
  - `datamind_deploy/test_sp02_iam_catalog.py:17-182`: 8 ca kiểm thử thuần offline (0 socket).
- **Lệnh kiểm thử:**
  ```powershell
  Set-Location datamind_deploy
  python -W default -m unittest test_datamind.OfflineContractTests test_sp02_iam_catalog -v
  ```
- **Kết quả:** `PASS (giả lập offline)` — **14/14** (6 `OfflineContractTests` + 8 `SP02IamCatalogTests`). **Hạng mục `BLOCKED`:** kiểm tra IdP/SSO thật, thu hồi phiên thật, danh sách Role/Policy trên OM DEV.
- **Rủi ro:**
  - Nếu bảng trên OM chưa có UUID ổn định ở một số connector cũ, cần đối chiếu thêm trong SP-06 trước khi chạy migration trên DB thật.
  - Ma trận quyền `Q-26` mới ở mức **đề xuất**, có thể thay đổi sau khi bộ phận an toàn thông tin phê duyệt.
- **Cách quay lui (Rollback):**
  - Schema: gọi `om_iam_catalog.migrate_down(con)` (`om_iam_catalog.py:170-187`) — gỡ sạch `om_lineage_edges`, `om_asset_fqn_history`, `om_asset_owners`, `om_catalog_assets` và xóa bản ghi `sp02_om_iam_catalog_v1` trong `om_schema_migrations`.
  - Mã nguồn: `git revert 5afdd34`.

#### Ma trận quyền đề xuất theo Q-26 (`PROPOSED_PENDING_Q26`)

| Vai trò (Q-26 đề xuất) | Loại chủ thể | Hành động được phép | Bị từ chối rõ ràng |
|---|---|---|---|
| `viewer` | `user` | `view_catalog`, `view_incident`, `view_evidence_aggregate` | `claim_incident`, `reassign_incident`, `manual_close_incident`, `view_raw_rows`, `publish_test_result` |
| `operator` | `user` | `view_catalog`, `view_incident`, `view_evidence_aggregate`, `claim_incident`, `reassign_incident`, `request_ai_advice`, `trigger_remeasure`, `manual_close_incident` | `view_raw_rows`, `upsert_test_case`, `publish_test_result`, `manage_policies` |
| `steward` | `user` | Quyền `operator` + `edit_asset_metadata`, `approve_tier_override` | `view_raw_rows`, `publish_test_result` |
| `admin` | `user` | Quyền `steward` + `manage_policies` | `view_raw_rows`, `auto_close_without_verification` |
| `bot_sync` | `bot` | `sync_catalog_read`, `upsert_test_case`, `publish_test_result` | `claim_incident`, `reassign_incident`, `manual_close_incident`, `view_raw_rows`, `request_ai_advice`, `manage_policies` |

> **Quy tắc bất biến đã kiểm thử:** Chủ thể chỉ xuất hiện trong `owner_refs` (ví dụ `user-lan-owner-only`) mà không có role/policy hợp lệ vẫn bị từ chối (`reason="owner_does_not_grant_permission"` tại `om_iam_catalog.py:598-605`).

---

### 2.2. Agent 2 — Tích hợp (`SP-03`, commit `a24736b`)

- **Diff:**
  - `datamind_deploy/om_offline_sync.py`:
    - Migration lên/xuống có rollback: `om_offline_sync.py:39-127` (`migrate_up`, `migrate_down`) tạo `om_id_map`, `om_outbox`, `om_notifications_sent`, `om_reconcile_log`.
    - Transport giả hỗ trợ tiêm lỗi `offline` và `fail_after_write_once`: `om_offline_sync.py:130-266` (`FakeOMTransport`).
    - Worker đồng bộ tách riêng 4 ID (`asset_id`, `test_case_id`, `om_incident_id`, `om_task_id`), dùng `openmetadata_adapter.preview_test_result(...)`, chống trùng outbox, đọc lại đối soát sau lỗi, chặn mở lại khi gặp sự kiện đến muộn, chống thông báo kép, kill-switch `publisher_enabled`: `om_offline_sync.py:269-515` (`OfflineIntegrationWorker`).
  - `datamind_deploy/test_sp03_integration_sync.py:18-281`: 8 ca kiểm thử thuần offline (0 socket).
- **Lệnh kiểm thử:**
  ```powershell
  Set-Location datamind_deploy
  python -W default -m unittest test_datamind.OfflineContractTests test_sp02_iam_catalog test_sp03_integration_sync -v
  ```
- **Kết quả:** `PASS (giả lập offline)` — **22/22** (6 SP-01 + 8 SP-02 + 8 SP-03). **Hạng mục `BLOCKED`:** hành vi thật của `POST /dataQuality/testCases/testCaseResults/{fqn}`, OM Tasks API và cấu hình `autoCloseIncident` trên máy chủ OM DEV.
- **Rủi ro:**
  - `FakeOMTransport` mô phỏng hành vi theo JSON Schema tham chiếu (`OM 4285f6e`); máy chủ Datamind thực tế có thể khác phiên bản hoặc có cấu hình mặc định `autoCloseIncident=true` ở tầng server.
  - Khi chuyển từ SQLite sang PostgreSQL trên Datamind, cần ánh xạ DDL `om_id_map`/`om_outbox` sang `pg_store.py` tại SP-06.
- **Cách quay lui (Rollback):**
  - Tức thời (không xóa dữ liệu): đặt `worker.publisher_enabled = False` (kill-switch tại `om_offline_sync.py:400-408`) — EW vẫn đo và giữ nguyên hàng đợi cục bộ.
  - Schema: gọi `om_offline_sync.migrate_down(con)` (`om_offline_sync.py:116-127`).
  - Mã nguồn: `git revert a24736b`.

---

### 2.3. Agent 3 — Trải nghiệm & AI (`SP-04` → `SP-05`, commit `ca0def5`)

- **Diff:**
  - `datamind_deploy/om_ai_advisor.py`:
    - Quét và chặn dữ liệu dòng thô, PII (CCCD 12 số, email, SĐT VN), JWT/Bearer, SQL thay đổi dữ liệu trước khi gọi LLM: `om_ai_advisor.py:23-71` (`scan_for_sensitive_data`).
    - Khóa cứng cấm thực thi SQL (`execute_sql`) và cấm tự đổi trạng thái (`mutate_incident_state`): `om_ai_advisor.py:157-166` (`ReadOnlyViolationError`).
    - Tách bạch `facts` / `hypotheses` (kèm `evidence_refs`) / `verification_steps` / `missing_confirmations`, tự lọc bỏ hành động không an toàn nếu LLM gợi ý và fallback nguyên vẹn khi mất LLM: `om_ai_advisor.py:168-259` (`ReadOnlyAIAdvisor.advise`).
    - Gắn kiểm tra quyền SP-02 trước khi cho truy cập AI: `om_ai_advisor.py:261-274` (`advise_for_principal`).
  - `datamind_deploy/prototype_sp05_operator_flow.html`: Prototype thuần HTML/CSS/JS offline (không CDN, không inline `onclick`/`style`, thoát ký tự bằng `esc()`, `<th scope="col">`), mô phỏng trọn vẹn luồng người trực 6 bước + 4 phiên đăng nhập (Minh hợp lệ, Huy ngoài phạm vi 403, Nam thu hồi quyền 403, Lan chỉ có tên owner 403) + nút mô phỏng mất LLM + nút thử chặn CCCD + sơ đồ SVG 6 điểm tích hợp SP-06.
  - `datamind_deploy/test_sp04_sp05_ai_prototype.py:18-149`: 7 ca kiểm thử (5 SP-04 + 2 SP-05 static/security).
- **Lệnh kiểm thử:**
  ```powershell
  Set-Location datamind_deploy
  python -W default -m unittest test_sp04_sp05_ai_prototype -v
  ```
- **Kết quả:** `PASS (giả lập offline)` — **7/7** unit tests + **PASS xác minh trình duyệt cục bộ** (0 lỗi JS console, đã phát hiện và sửa triệt để lỗi nhãn mũi tên SVG bị đè; xác minh lại `0 overlap` qua ảnh chụp cuối). **Hạng mục `BLOCKED`:** tích hợp deep-link qua Reverse Proxy thật và khung nhúng/liên kết thực tế trên giao diện OpenMetadata DEV.
- **Bằng chứng ảnh chụp trình duyệt (host-verified):**
  - Màn hình hoàn tất đóng thủ công bước 6 (trước khi chỉnh SVG): `browser_evidence/b3abe1dc-6a76-45b1-8ec5-6e6f64d0e9b1/final_step_14.png`
  - Màn hình AI chỉ đọc + Bước 6 + Sơ đồ SP-06 sau khi chỉnh hết đè chữ (`0 overlap`): `browser_evidence/b3abe1dc-6a76-45b1-8ec5-6e6f64d0e9b1/final_step_20.png`
- **Rủi ro:**
  - Bộ lọc regex PII ở SP-04 là lớp phòng thủ bổ sung; lớp bảo vệ chính vẫn phải đảm bảo dữ liệu đi vào `evidence_bundle` ngay từ nguồn đã là số liệu tổng hợp.
- **Cách quay lui (Rollback):**
  - Gỡ/tắt `llm_callable=None` (trợ lý tự rơi về chế độ chỉ hiển thị `facts` và `verification_steps`), hoặc `git revert ca0def5`.

---

### 2.4. Agent 4 — QA Độc lập (Kiểm thử âm, hồi quy & ranh giới `BLOCKED`)

- **Các lệnh hồi quy đã chạy thực tế (Python `3.12.13`, `-W default`):**
  1. `(cd dq_ew && python -W default -m unittest test_doc test_extensions -v)` → **26/26 OK** (`62.202s`)
  2. `(cd live_lab && python -W default -m unittest test_flow test_config_api test_ai_ops test_multi_db_domains test_asset_spec test_improvements -v)` → **62/62 OK** (`19.004s`)
  3. `(cd datamind_deploy && python -W default -m unittest test_datamind test_sp02_iam_catalog test_sp03_integration_sync test_sp04_sp05_ai_prototype -v)` → **35/35 OK** (`1.423s`)
  - **Tổng cộng:** **123/123 OK (giả lập offline / loopback mock)**, 0 lỗi, 0 cảnh báo bỏ qua.
- **Kiểm tra phạm vi bắt buộc:**
  - `git diff --stat dd42a9f -- dq_ew/ live_lab/` → **trống** (0 thay đổi thuật toán EW và 0 thay đổi UI standalone).
  - Python 3.11 / 3.13: **không cài trên máy cục bộ** (chỉ có Python `3.12.13`) → ghi nhận công khai để chạy lại trên CI ma trận 3.11/3.12/3.13.

#### Danh mục hạng mục `BLOCKED` (chưa thể chứng minh offline)

| Mã | Hạng mục | Trạng thái | Lý do chưa thể chứng minh offline | Sprint giải tỏa |
|---|---|---|---|---|
| **BLK-01** | Phiên bản máy chủ OpenMetadata & JSON Schema thực tế | `BLOCKED` | Chưa được phép kết nối Datamind DEV; mã chỉ đối chiếu theo tham chiếu `OM 4285f6e`. | `SP-06` |
| **BLK-02** | Xác thực SSO / IdP & thu hồi phiên người dùng thực tế | `BLOCKED` | Offline chỉ mô phỏng bảng `principals` trong bộ nhớ; chưa kiểm thử token/cookie IdP thật. | `SP-06` |
| **BLK-03** | Phân quyền tối thiểu (least-privilege) của tài khoản Bot đồng bộ | `BLOCKED` | Cần kiểm tra Role/Policy thật của bot trên OM DEV và xác nhận bot bị HTTP 403 khi thử gọi API ngoài phạm vi. | `SP-06` |
| **BLK-04** | Deep-link từ OM sang bằng chứng EW qua Reverse Proxy | `BLOCKED` | Chưa có Reverse Proxy / CORS / SSO forwarding thật để xác minh 403 khi người ngoài phạm vi mở URL trực tiếp. | `SP-06` |
| **BLK-05** | OpenMetadata Tasks API & luồng tạo/giao việc thật | `BLOCKED` | `FakeOMTransport` giả lập cấu trúc incident/task; cần xác nhận endpoint và payload Tasks API đúng phiên bản OM DEV. | `SP-06` |
| **BLK-06** | Hành vi máy chủ `autoCloseIncident` (`Q-59`) | `BLOCKED` | Phải kiểm chứng trực tiếp trên OM DEV xem gửi `TestCaseResult=Success` có bị máy chủ tự đóng incident hay không. | `SP-06` |
| **BLK-07** | Chốt nghiệp vụ `Q-26` (ma trận quyền) & `Q-59` (thẩm quyền đóng) | `BLOCKED` | Quyết định quản trị thuộc cấp có thẩm quyền, agent không được tự phê duyệt. | Trước `SP-07` |

---

## 3. Sơ đồ điểm tích hợp cần xác minh tại SP-06

```mermaid
flowchart LR
    EW["EW Core & Outbox\n(om_id_map + om_outbox\nChỉ số tổng hợp, 0 raw rows)"]
    OM["OpenMetadata Server (DEV)\n[2] Phiên bản & Schema thật\n[3] Quyền Bot tối thiểu\n[6] Tasks API & autoCloseIncident"]
    UI["Người trực & Trợ lý AI (OM-First)\n[1] SSO/IdP & Policy Q-26 thật\n[5] Reverse Proxy Deep-Link\nAI chỉ đọc, cấm SQL/đổi trạng thái"]

    EW -->|"[4] PUT TestCase / POST TestCaseResult\n+ Read-back Reconcile"| OM
    OM -->|"[1][5][6] Incident / Task Queue\n+ RBAC Session"| UI
    UI -.->|"[5] Deep-link đọc bằng chứng tổng hợp\n(403 nếu ngoài phạm vi)"| EW
```

---

## 4. Checklist Kiểm chứng trên DEV (`SP-06`)

Thực hiện tuần tự từ **chỉ đọc** sang **ghi trên không gian thử nghiệm (sandbox)**, không thử trên dữ liệu sản xuất:

### Giai đoạn A — Khám phá chỉ đọc (Read-Only Discovery)
- [ ] **SP06-A1 (`BLK-01`):** Gọi `GET /api/v1/system/version` trên OM DEV, ghi lại phiên bản chính xác và đối chiếu các đường dẫn trong `datamind_deploy/openmetadata_adapter.py:24-40` (`OM_API_PATHS`).
- [ ] **SP06-A2 (`BLK-01`):** Kiểm tra trường `owners` (mảng nhiều owner gồm `team` và `user`) và `id` (UUID bảng) trong `GET /api/v1/tables?fields=owners,tags,columns,extension,domain`.
- [ ] **SP06-A3 (`BLK-03`):** Xác nhận token của Bot đồng bộ chỉ đọc từ biến môi trường / Secret Manager (không commit, không log token), thử gọi API quản trị / đọc dữ liệu thô để xác nhận OM trả **403**.

### Giai đoạn B — Kiểm tra phân quyền SSO & Deep-Link (`BLK-02`, `BLK-04`)
- [ ] **SP06-B1:** Đăng nhập bằng tài khoản thuộc nhóm Ops → xem được 1 việc gốc + 3 ảnh hưởng, nhận việc, giao lại.
- [ ] **SP06-B2:** Đăng nhập bằng tài khoản ngoài phạm vi (Finance) và mở trực tiếp URL sự cố + URL bằng chứng EW qua Reverse Proxy → bắt buộc nhận **HTTP 403**.
- [ ] **SP06-B3:** Thu hồi quyền 1 tài khoản thử nghiệm trên IdP/OM → xác nhận phiên hiện tại bị từ chối trong đúng SLA thu hồi phiên.
- [ ] **SP06-B4:** Gắn 1 tài khoản chỉ nằm trong `owners` nhưng không gán Role/Policy → xác nhận OM & EW vẫn **từ chối** (không suy quyền từ owner).

### Giai đoạn C — Ghi thử nghiệm & Đối soát trên Sandbox (`BLK-05`, `BLK-06`)
- [ ] **SP06-C1:** Chạy `PUT /api/v1/dataQuality/testCases` trên 1 bảng sandbox (`orders` giả lập), xác nhận `test_case_id != asset_id` và `test_case_fqn != asset_fqn`.
- [ ] **SP06-C2:** Gửi `POST /api/v1/dataQuality/testCases/testCaseResults/{fqn}` với `Failed` (chỉ có `observed`, `expected`, `threshold`, timestamp 13 chữ số) → xác nhận chỉ tạo **1 incident/task** gắn đúng 3 ảnh hưởng.
- [ ] **SP06-C3 (`BLK-06` / `Q-59`):** Gửi tiếp `TestCaseResult=Success` → **kiểm tra máy chủ OM có tự đóng incident không**. Nếu OM tự đóng mặc định, phải tắt `autoCloseIncident` hoặc khóa cấu hình theo quyết định `Q-59` trước khi đi tiếp.
- [ ] **SP06-C4:** Gửi lặp cùng `timestamp` + mô phỏng timeout sau ghi + mô phỏng ngắt mạng 5 phút → xác nhận đọc lại đối soát không tạo trùng kết quả, không tạo việc thứ 2, không phát thông báo kép, không mất cảnh báo P1.
- [ ] **SP06-C5:** Bật kill-switch `publisher_enabled=False` → xác nhận dừng ghi OM tức thời trong khi EW vẫn đo và lưu outbox bình thường.

### Giai đoạn D — AI Chỉ đọc & Độ an toàn dữ liệu
- [ ] **SP06-D1:** Kiểm tra luồng AI trên DEV với kết nối LLM bị ngắt → người trực vẫn xem nguyên vẹn bằng chứng tổng hợp và checklist xác minh.
- [ ] **SP06-D2:** Kiểm tra nhật ký gọi LLM trên DEV xác nhận **0 dòng dữ liệu thô / 0 PII** được gửi đi và **0 câu lệnh SQL** được thực thi từ AI.

---

## 5. Điều kiện dừng bắt buộc trước khi sang `SP-07` (Go / No-Go Gate)

**DỪNG NGAY (KHÔNG chuyển sang SP-07 / Pilot thực tế)** nếu xảy ra bất kỳ điều kiện nào sau đây:
1. Bất kỳ hạng mục `BLK-01` đến `BLK-06` nào ở `SP-06` có kết quả **`FAIL`** hoặc chưa có bằng chứng kiểm thử trên DEV.
2. **`Q-26`** (ma trận phân quyền chính thức) hoặc **`Q-59`** (quy định đóng sự cố khi đo lại `Success`) chưa có phê duyệt bằng văn bản từ cấp có thẩm quyền.
3. Phát hiện bất kỳ kịch bản nào làm: (a) suy quyền từ owner, (b) người ngoài phạm vi / bị thu hồi quyền xem được bằng chứng qua URL trực tiếp, (c) rơi mất sự cố P1, (d) tự đóng sự cố khi chưa xác minh báo cáo phụ thuộc, (e) phát thông báo kép, hoặc (f) rò rỉ dữ liệu dòng thô/PII sang OM hoặc LLM.
4. Quy trình quay lui (`publisher_enabled=False`, `migrate_down`, `git revert`) chưa được diễn tập thành công ít nhất 1 lần trên DEV.
5. Chưa chạy lại bộ hồi quy đầy đủ trên đủ các phiên bản Python mục tiêu của môi trường vận hành (ví dụ CI 3.11 / 3.12 / 3.13).
