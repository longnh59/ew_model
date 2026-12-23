# Báo Cáo Bàn Giao Nhiệm Vụ SP-06 (`REVIEW — LOCAL VERIFICATION PASS / EXTERNAL DEV BLOCKED`)

- **Task ID:** `SP-06`
- **Execution ID:** `exec-sp06-20261223-103500`
- **Trạng thái bàn giao:** **`REVIEW`** (dừng đúng tại `stop_at=REVIEW`, không tự duyệt, không merge `main`, không mở sprint tiếp)
- **Repository:** `https://github.com/longnh59/ew_model`
- **Control branch & commit đã xác minh:** `control/agent-orchestration` @ `861921570078b1fcade28ce8c5c9389a84d16286`
- **Instruction SHA-256 (tính trực tiếp trên raw Git blob):** `a7604b39b9d34f5936f71854857b788602c8d3576ed217e73c21a8380ca75dcc` (**KHỚP 100%**)
- **Base branch / commit:** `main` @ `db5d7c971cfd50446756f05455f13776613ea208`
- **Target branch:** `feat/sp06-om-real-execution`
- **Branch URL:** https://github.com/longnh59/ew_model/tree/feat/sp06-om-real-execution
- **Verified Remote HEAD SHA:** **`0088c1a01f04f72db3fca1292760d211871acde7`**
- **Diff summary:** `33 files changed, 3981 insertions(+), 83 deletions(-)` (`0` file thay đổi trong `benchmarks/` và `live_lab/`)
- **Chế độ thực hiện:** Tuần tự rõ ràng qua đủ **6 vai trò** + kiểm thử trình duyệt độc lập bởi browser QA subagent.

---

## 1. Danh Sách 6 Commit Theo Nhóm Trên `feat/sp06-om-real-execution`

1. `2dc2922` `feat(sp06): add OpenMetadata REST IAM/catalog adapter and stdlib OIDC verifier`
2. `0e38597` `feat(sp06): add read-only SQLite collector and synthetic source DB for Engine execution`
3. `375e58c` `feat(sp06): fix F-71..F-74 and add bidirectional OM deep links and internal AI gateway`
4. `806e181` `feat(sp06): add server compose, empty env template, PG migrations, F-59/F-60 outbox and backup scripts`
5. `35080d8` `test(sp06): add loopback OM/AI contract, F-71..F-74 and ops integration suites to CI`
6. `0088c1a` `docs(sp06): publish architecture, server ops guide, QA report, release decision and UI evidence`

---

## 2. Tóm Tắt Hoàn Thành 6 Vai Trò & Tài Liệu `docs/SP06_*.md`

1. **Vai trò 1 — IAM & Catalog:**
   - Mở rộng `datamind_deploy/openmetadata_adapter.py` (`OM_API_PATHS` + đọc phân trang `users`, `teams`, `roles`, `domains`, `system/version`, `lineage` 2 chiều).
   - Xây dựng `datamind_deploy/om_rest_iam_catalog.py` (`StdlibOIDCVerifier` bằng thư viện chuẩn Python 3.11+, kiểm tra chữ ký HS256/`exp`/`nbf`/`iss`/`aud`/chặn `alg=none`/thu hồi `jti`; `OpenMetadataRestIamCatalog` hỗ trợ multi-owner, phân trang, thu hồi quyền tức thời, tắt demo switch và không fallback fixture khi `production_mode=True`, từ chối 401/403 khi thiếu quyền/mapping).
   - Cập nhật `datamind_deploy/om_spm05_iam.py`: `production_mode=True` không nạp fixture demo + hỗ trợ `revoke_session`/`revoke_user`.
2. **Vai trò 2 — Dữ liệu:**
   - Xây dựng `datamind_deploy/sp06_data_collector.py`: `ReadOnlyMetricCollector` (`file:...?mode=ro` + `PRAGMA query_only=1` + timeout `set_progress_handler` + `fetchmany` + watermark + `validate_identifier`/`qid`) nối thẳng `dq_ew.Engine`, cùng `SyntheticSourceDB` (CSDL SQLite cục bộ dữ liệu tổng hợp không PII). Lưu đủ `source`, `measured_at`, `detector_version` (`dq_ew-engine-sp06-v1`), `watermark`, `sample_size`; mất nguồn (`UNAVAILABLE`) hoặc thiếu mẫu (`INSUFFICIENT_DATA`) không bao giờ trả `PASS`.
3. **Vai trò 3 — Nghiệp vụ (`F-71..F-74`):**
   - **F-71:** Thay thế `DQ_PIPELINE` bằng đánh giá ETA thật từ checkpoint + throughput cho batch 126M dòng qua `eta_uncertainty.evaluate_uncertainty_aware_eta()`, kiểm thử đủ 5 kịch bản (thiếu mẫu, trễ SLA, phục hồi, vẫn lỗi, mất kết nối).
   - **F-72:** Nâng cấp `remeasure_incident()` đọc lại trực tiếp bảng SQLite tổng hợp qua collector chỉ đọc và chạy lại `dq_ew.Engine`, giữ nguyên `original_evidence` bất biến, không tự đóng sự cố (`Q-59`), chỉ đóng thủ công sau khi xác minh đủ 100% downstream.
   - **F-73:** Thay số cố định `2` trong `preview_monitor_wizard()` bằng backtest 30 ngày thực từ `metric_history_30d` kèm độ phủ (`days_with_data/30`, `coverage_pct`, `insufficient_history`).
   - **F-74:** Sinh thống kê nguồn sự cố động từ SQL `GROUP BY provenance` (`get_provenance_summary()`), đồng bộ API `/api/v2/provenance-summary`, UI và báo cáo (`ENGINE_GENERATED=10`, `LOCAL_AI_FALLBACK=1`, `MOCK_DELIVERY=1`, `WORKFLOW_FIXTURE=18`, tổng `30`).
4. **Vai trò 4 — UX & AI:**
   - Xây dựng `datamind_deploy/sp06_ai_gateway.py`: deep link 2 chiều theo phiên bản OM (`1.2.x` vs `1.3+/1.5+`) + `InternalAIGatewayAdapter` chỉ nhận tổng hợp đã lọc PII/bí mật/SQL ghi, thẩm định `evidence_id`, fallback cục bộ có nhãn rõ ràng.
   - Bổ sung `/api/v2/deeplink/resolve` (kiểm quyền 401/403 phía server), `/api/v2/outbox/<id>/replay`, `/api/v2/provenance-summary`, `/healthz`, cập nhật 5 file UI `static/spm05/*.js` (tuân thủ R-08..R-13: `0` inline `style=`, `0` `onclick=`).
5. **Vai trò 5 — Máy chủ & Ops:**
   - Bổ sung `datamind_deploy/docker-compose.sp06.yml`, `datamind_deploy/.env.example` (mọi biến bí mật trống), `datamind_deploy/pg_migrations/001_sp06_{up,down}.sql`, `pg_store.{apply,rollback}_sp06_migration`, `datamind_deploy/scripts/{backup,restore}_pg.sh`, F-59 write-ahead attempt reservation (`delivery_reliability.py`), F-60 scheduler/outbox worker + JSON log + SQLite backup/restore (`sp06_ops_worker.py`).
6. **Vai trò 6 — QA độc lập & Tài liệu:**
   - Xuất đủ 4 tài liệu trên nhánh đích: `docs/SP06_ARCHITECTURE_AND_SCOPE.md`, `docs/SP06_SERVER_OPS_GUIDE.md`, `docs/SP06_QA_REPORT.md`, `docs/SP06_RELEASE_DECISION.md` và `4` ảnh UI tại `docs/screenshots/sp06/`.

---

## 3. Bằng Chứng Kiểm Thử (`Python 3.12.13`, `-W default`)

| Nhóm CI | Kết quả | Thời gian | Warning | Phân loại |
|---|---|---:|---:|---|
| `dq_ew` (core + SP-M02..SP-M04) | **82/82 PASS** | `68.64s` | 0 | Thật cục bộ |
| `live_lab` (giữ nguyên cổng 8765) | **63/63 PASS** | `17.44s` | 0 | Thật cục bộ |
| `datamind_deploy` (99 nền + 13 SP-06 mới) | **112/112 PASS** | `28.58s` | 0 | Thật cục bộ + Hợp đồng Loopback |
| `benchmarks` (v1..v2.3 + `enterprise_dq_v1`) | **38/38 PASS** | `227.28s` | 0 | Thật cục bộ |
| **Tổng cộng** | **295/295 PASS** (`0` fail, `0` error, `0` skip) | **`341.94s`** | **0** | **PASS cục bộ** |
| Trình duyệt thật (`1440x900`) | **4/4 PASS** (`0` console error, `0` tràn ngang) | — | — | `BROWSER_HOST_FACTS` verified |

---

## 4. Hạng Mục `BLOCKED` & Điều Kiện Còn Thiếu (Không Tuyên Bố Tích Hợp Thật Đã Đạt)

1. **`DEV-01..DEV-06` (`BLOCKED`):** Chưa có môi trường OpenMetadata DEV, SSO/IdP RS256 JWKS, Reverse Proxy, PostgreSQL 16 HA DEV thật để xác minh thực địa (toàn bộ kiểm chứng OM/AI hiện là hợp đồng loopback cục bộ; PG migration mới kiểm tra cú pháp & mock cursor).
2. **`DEV-07` (`BLOCKED` cục bộ — chờ GitHub Actions):** Máy cục bộ chỉ cài Python `3.12.13`; cần kiểm tra xanh CI GitHub Actions trên Python `3.11` và `3.13`.
3. **Thông báo & LLM thật (`BLOCKED`):** Chưa được cấp phép riêng; giữ mặc định `dry_run=True` và không cấu hình endpoint/secret ngoài.
4. **Quyết định nghiệp vụ đang mở (không tự chốt):** `Q-26`, `Q-58`, `Q-59`, chính sách TTL bằng chứng đo lại, chính sách duyệt `SHADOW → ACTIVE`, và nợ kỹ thuật `F-63`.
