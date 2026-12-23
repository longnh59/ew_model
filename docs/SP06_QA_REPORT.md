# SP-06 — Báo Cáo Kiểm Thử Độc Lập & Bằng Chứng Xác Minh (QA Report)

- **Vai trò thực hiện:** Vai trò 6 — QA độc lập (tuân thủ nghiêm quy tắc không nới assertion, không skip test, chạy `-W default`)
- **Nhánh:** `feat/sp06-om-real-execution`
- **Base commit:** `db5d7c971cfd50446756f05455f13776613ea208` (`main`)
- **Ngày kiểm thử:** `2026-12-23`
- **Phiên bản Python cục bộ:** `Python 3.12.13 (main, Jun 3 2026, 21:22:12) [MSC v.1944 64 bit (AMD64)]` trên Windows (PowerShell 5.1)

---

## 1. Tổng Hợp Kết Quả 4 Nhóm Kiểm Thử CI (`-W default`)

Toàn bộ lệnh chạy khớp nguyên văn `.github/workflows/ci.yml`:

| Nhóm kiểm thử | Baseline (`main`) | SP-06 (`feat/sp06-om-real-execution`) | Pass | Fail | Error | Skip | Cảnh báo (`-W default`) | Thời gian | Trạng thái |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **1. `dq_ew`** (core + extensions + SP-M02..SP-M04) | 82 | **82** | 82 | 0 | 0 | 0 | 0 | `68.64s` | **PASS (THẬT CỤC BỘ)** |
| **2. `live_lab`** (flow + config API + AI Ops + multi-DB + asset spec + regression) | 63 | **63** | 63 | 0 | 0 | 0 | 0 | `17.44s` | **PASS (THẬT CỤC BỘ)** |
| **3. `datamind_deploy`** (SP-01..SP-M05 + **3 suite SP-06 mới**) | 99 | **112** (+13 mới) | 112 | 0 | 0 | 0 | 0 | `28.58s` | **PASS (THẬT + LOOPBACK)** |
| **4. `benchmarks`** (v1..v2.3 + `enterprise_dq_v1`) | 38 | **38** | 38 | 0 | 0 | 0 | 0 | `227.28s` | **PASS (THẬT CỤC BỘ)** |
| **TỔNG CỘNG (Python 3.12.13)** | **282** | **295** (+13 mới) | **295** | **0** | **0** | **0** | **0** | **`341.94s`** | **295/295 PASS** |

> **Ghi chú kỹ thuật minh bạch:**
> - **Python 3.11 & 3.13 cục bộ:** **CHƯA KIỂM CHỨNG CỤC BỘ (`BLOCKED local`)** vì máy Windows cục bộ chỉ cài `Python 3.12.13`; đã cập nhật 3 suite mới vào ma trận `.github/workflows/ci.yml` (`python-version: ["3.11", "3.13"]`) để CI GitHub Actions xác minh sau khi push.
> - **Windows `core.autocrlf`:** Khi checkout `benchmarks/enterprise_dq_v1` ở chế độ LF nguyên bản (`git -c core.autocrlf=false checkout -- benchmarks/enterprise_dq_v1`), `test_02_holdout_manifest_disjoint_seeds_and_sha256_integrity` đạt `PASS` và `git diff --stat -- benchmarks/ live_lab/` là **0 file thay đổi**.

---

## 2. Chi Tiết 13 Kiểm Thử Mới Của SP-06 (3 Suite)

| Suite / Test method | Phạm vi xác minh | Loại kết quả | Trạng thái |
|---|---|---|---|
| `test_sp06_iam_catalog.py::test_01_paginated_sync_multi_owner_lineage_and_no_demo_switch` | Phân trang `paging.after` cho users/tables, multi-owner, ownerless/inactive owner, lineage 2 chiều, tắt demo switch | **Hợp đồng Loopback HTTP** | **PASS** |
| `test_sp06_iam_catalog.py::test_02_oidc_jwt_verification_and_security_rejections` | Xác thực OIDC/JWT HS256 stdlib: hợp lệ (200), hết hạn `exp`, sai chữ ký, sai `iss`, chặn `alg=none` (401) | **Thật cục bộ (stdlib)** | **PASS** |
| `test_sp06_iam_catalog.py::test_03_fail_closed_missing_mapping_out_of_domain_and_immediate_revocation` | Thiếu ánh xạ OIDC→OM, role chưa ánh xạ (`NoAccess`), ngoài domain, thiếu domain bảng (403), thu hồi tức thời `jti` và khi OM deactivate user | **Hợp đồng Loopback HTTP** | **PASS** |
| `test_sp06_iam_catalog.py::test_04_production_mode_spm05_iam_never_falls_back_to_demo_fixtures` | `production_mode=True` không nạp danh tính fixture offline, từ chối session demo (`401`) | **Thật cục bộ** | **PASS** |
| `test_sp06_collector_business.py::test_01_readonly_collector_enforces_ro_qid_limit_and_watermark` | Cưỡng bức SQLite `mode=ro` + `PRAGMA query_only=1` (chặn `DELETE`), kiểm tra regex R-05, `fetchmany`, watermark, lưu `source`/`measured_at`/`detector_version` | **Thật trên SQLite đĩa** | **PASS** |
| `test_sp06_collector_business.py::test_02_f71_batch_126m_eta_all_five_scenarios` | **F-71** batch 126M dòng qua `eta_uncertainty`: đủ 5 kịch bản (trễ SLA, phục hồi PASS, vẫn lỗi, thiếu checkpoint `INSUFFICIENT_DATA`, mất nguồn `UNAVAILABLE`) | **Thật trên SQLite + Engine** | **PASS** |
| `test_sp06_collector_business.py::test_03_f72_real_sqlite_change_remeasure_immutable_original_and_manual_close` | **F-72**: sửa trực tiếp dòng bảng SQLite `raw_banking_t02` (7.3% → 1.5% NULL) → đo lại chạy lại `dq_ew.Engine` trả `PASS`, giữ bằng chứng gốc bất biến, chặn đóng khi thiếu mẫu/mất nguồn/thiếu downstream, chỉ đóng thủ công khi đủ downstream | **Thật trên SQLite + Engine** | **PASS** |
| `test_sp06_collector_business.py::test_04_f73_real_30d_backtest_with_coverage_no_hardcoded_two` | **F-73**: backtest 30 ngày thực từ `metric_history_30d` (28/30 ngày → 3 cảnh báo; 30/30 → 1 cảnh báo; 3/30 → `insufficient_history=True`, bỏ số cố định `2`) | **Thật trên SQLite** | **PASS** |
| `test_sp06_collector_business.py::test_05_f74_dynamic_provenance_stats_synced_with_database` | **F-74**: đối chiếu 1-1 `SELECT provenance, COUNT(*) GROUP BY provenance` với 3 API và kiểm chứng cập nhật động khi đổi dòng DB | **Thật trên SQLite + API** | **PASS** |
| `test_sp06_ux_ai_ops.py::test_01_ai_gateway_loopback_pii_block_evidence_grounding_and_fallback` | Hợp đồng loopback AI Gateway: lọc tổng hợp + băm `actor_hash`, giữ `evidence_id` thật & loại bỏ `EV-HALLUCINATED-999`, chặn PII/CCCD & SQL ghi (400), chặn SQL ghi trong phản hồi gateway và HTTP 503 → fallback cục bộ có nhãn | **Hợp đồng Loopback HTTP** | **PASS** |
| `test_sp06_ux_ai_ops.py::test_02_bidirectional_om_deeplinks_rbac_409_and_session_revocation` | Deep link 2 chiều theo phiên bản OM (`1.2.4` vs `1.5.4`), `/api/v2/deeplink/resolve` kiểm quyền 401/403/200, HTTP `409 Conflict`, thu hồi phiên tức thời | **Thật trên HTTP Server** | **PASS** |
| `test_sp06_ux_ai_ops.py::test_03_full_e2e_flow_from_om_deeplink_to_sqlite_mutation_remeasure_and_close` | Luồng xuyên suốt: OM deep link → Công việc của tôi → Sự cố → Lineage → AI Gateway → Duyệt tách người (chặn tự duyệt 403, Owner duyệt 200) → Sửa trực tiếp SQLite → Đo lại Engine (`PASS`) → Đóng thủ công đủ downstream (`RESOLVED`) | **Tích hợp E2E Thật + Loopback** | **PASS** |
| `test_sp06_ux_ai_ops.py::test_04_role5_f59_f60_outbox_dlq_replay_pg_migrations_backup_and_healthz` | `/healthz`, F-59 write-ahead attempt reservation, F-60 scheduler worker + `BUSY_409`, DLQ replay API RBAC (403/200), PG migration UP/DOWN `001_sp06`, kiểm tra `.env.example` trống bí mật, backup & restore SQLite kèm SHA-256 & `PRAGMA integrity_check` | **Thật cục bộ + Mock PG Cursor** | **PASS** |

---

## 3. Kiểm Thử Trình Duyệt Thật & Ảnh Bằng Chứng UI (`1440x900`)

Thực hiện bởi `SP-06 Browser UI QA Verifier` trên máy chủ thật chạy bản SP-06 (`http://127.0.0.1:8768/`, xác minh bởi `BROWSER_HOST_FACTS`):

- **Console errors:** `0`
- **Tràn ngang toàn trang (`1440x900`):** `0` (`PASS`)
- **Kiểm tra tĩnh R-08..R-13:** `0` CDN ngoài, `0` inline `style=`, `0` inline `onclick=`, hộp thoại xác nhận cho thao tác `Gửi lại DLQ` và `Đặt lại dữ liệu Demo`.

| Ảnh bằng chứng | Màn hình & Nội dung đã xác minh |
|---|---|
| `docs/screenshots/sp06/01_sp06_workspace_f74.png` | `Công việc của tôi`: thanh thống kê nguồn sự cố động **F-74** (`14 sự cố` trong phạm vi `banking+finance`: `ENGINE_GENERATED: 5`, `LOCAL_AI_FALLBACK: 1`, `MOCK_DELIVERY: 1`, `WORKFLOW_FIXTURE: 7`). |
| `docs/screenshots/sp06/02_sp06_incident_f71_f72.png` | `INC-001` Tab `2. Bằng chứng`: hiển thị nguồn & detector (`sqlite_readonly:sp06_source.db · dq_ew-engine-sp06-v1`), **F-71** dự báo ETA (`Central=255.69p · Slack=-15.69p · SLA_BREACH_LIKELY`), và bộ chọn 5 kịch bản **F-72** (bao gồm `Thiếu mẫu`). |
| `docs/screenshots/sp06/03_sp06_wizard_f73_backtest.png` | `Monitor Wizard — Bước 5`: hiển thị **F-73** backtest 30 ngày thực tế có độ phủ (`Độ phủ .../30 ngày`), nguồn lịch sử SQLite & phiên bản detector, loại bỏ số cố định `2`. |
| `docs/screenshots/sp06/04_sp06_governance_dlq_f74.png` | `Quản trị vận hành — Đồng bộ & Outbox/DLQ`: hiển thị thống kê động toàn DB (`30 sự cố`: `ENGINE_GENERATED: 10`, `LOCAL_AI_FALLBACK: 1`, `MOCK_DELIVERY: 1`, `WORKFLOW_FIXTURE: 18`) và nút `Gửi lại DLQ` cho bản ghi `INC-014`. |

---

## 4. Phân Biệt Rạch Ròi: Kết Quả Thật vs Mô Phỏng/Loopback vs Chưa Kiểm Chứng (`BLOCKED`)

| Hạng mục | Phân loại | Ghi chú |
|---|---|---|
| `dq_ew.Engine` + `eta_uncertainty` + `ReadOnlyMetricCollector` + `SyntheticSourceDB` (SQLite thật trên đĩa) | **THẬT CỤC BỘ (dữ liệu tổng hợp)** | Truy vấn thật chế độ `mode=ro`, sửa bảng SQLite thật rồi đo lại thật, không dùng dữ liệu thật/PII |
| `StdlibOIDCVerifier` (HS256) + RBAC server-side + HTTP 409 + F-59/F-60 Outbox + Backup/Restore SQLite | **THẬT CỤC BỘ** | Chạy trực tiếp trên SQLite đĩa & HTTP server thật |
| `OpenMetadataRestIamCatalog` & `InternalAIGatewayAdapter` | **MÔ PHỎNG / HỢP ĐỒNG LOOPBACK** | Kiểm thử qua HTTP server loopback cục bộ; **CHƯA kết nối máy chủ OM DEV hay LLM nội bộ thật** |
| `001_sp06_up.sql` / `001_sp06_down.sql` trên cụm PostgreSQL HA thật (`DEV-06`) | **BLOCKED (CHƯA CÓ PG DEV)** | Mới kiểm tra cú pháp DDL & chạy qua mock cursor; cần chạy trên PostgreSQL 16 DEV thật |
| `DEV-01` (OM version thật), `DEV-02` (SSO/IdP RS256 JWKS thật), `DEV-03` (Bot 403 thật), `DEV-04` (Reverse Proxy CORS/CSP), `DEV-05` (`autoCloseIncident` OM thật) | **BLOCKED (CHƯA CÓ MÔI TRƯỜNG DEV)** | Cấm tự truy cập DEV/PROD trong SP-06; bắt buộc xác minh khi được cấp phép DEV |
| Gửi thông báo thật (Webhook/SMTP/Kafka) & gọi LLM thật | **BLOCKED (CHƯA ĐƯỢC CẤP PHÉP RIÊNG & CHỜ Q-58)** | Mặc định `dry_run=True` và không cấu hình URL thật |
| CI Python `3.11` và `3.13` (`DEV-07`) | **BLOCKED (CỤC BỘ) — CHỜ GITHUB ACTIONS** | Máy cục bộ chỉ có Python `3.12.13`; đã đưa đủ 3 suite mới vào `.github/workflows/ci.yml` |
