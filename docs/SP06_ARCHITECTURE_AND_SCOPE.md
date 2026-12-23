# SP-06 — Kiến Trúc, Phân Công 6 Vai Trò, API & Phạm Vi Tệp

- **Nhánh thực hiện:** `feat/sp06-om-real-execution` (tách từ `main` @ `db5d7c971cfd50446756f05455f13776613ea208`)
- **Chế độ điều phối:** Thực hiện tuần tự chặt chẽ theo 6 vai trò tách biệt (kèm kiểm thử trình duyệt độc lập bởi browser QA subagent), bảo toàn tuyệt đối `benchmarks/` và `live_lab/` (cổng `8765`), tái sử dụng Workspace `8766` và lõi `dq_ew.Engine`.
- **Chiến lược ưu tiên:** OpenMetadata-first; hoãn chế độ standalone.

---

## 1. Phân Công 6 Vai Trò & Phạm Vi Tệp Đã Chốt

| Vai trò | Trách nhiệm chính | Tệp mã nguồn & cấu hình | Tệp kiểm thử |
|---|---|---|---|
| **1. IAM & Catalog** | Adapter REST OpenMetadata cho `users`, `teams`, `roles`, `owners` (multi-owner), `domains`, `tables`, `lineage` 2 chiều có phân trang `paging.after`; xác thực OIDC/JWT bằng thư viện chuẩn (`StdlibOIDCVerifier`); thu hồi quyền tức thời; tắt demo switch & không fallback fixture ngoài chế độ demo; từ chối mặc định (401/403) khi thiếu quyền/mapping. | `datamind_deploy/openmetadata_adapter.py`, `datamind_deploy/om_rest_iam_catalog.py`, `datamind_deploy/om_spm05_iam.py` | `datamind_deploy/test_sp06_iam_catalog.py` |
| **2. Dữ liệu** | Collector chỉ đọc (`file:...?mode=ro` + `PRAGMA query_only=1` + `fetchmany` + timeout `set_progress_handler` + watermark) nối trực tiếp `dq_ew.Engine`; CSDL SQLite cục bộ tổng hợp (`SyntheticSourceDB`, không PII/dữ liệu thật); bằng chứng đủ `source`, `measured_at`, `detector_version`, `watermark`, `sample_size`; mất nguồn (`UNAVAILABLE`) hoặc thiếu mẫu (`INSUFFICIENT_DATA`) không trả `PASS`. | `datamind_deploy/sp06_data_collector.py` | `datamind_deploy/test_sp06_collector_business.py` |
| **3. Nghiệp vụ (`F-71..F-74`)** | `F-71`: ETA từ checkpoint + throughput cho batch 126 triệu dòng qua `eta_uncertainty.evaluate_uncertainty_aware_eta`. `F-72`: Đo lại đọc nguồn SQLite thật & chạy lại `dq_ew.Engine`, giữ `original_evidence` bất biến, chỉ đóng thủ công sau kiểm tra downstream (Q-59). `F-73`: Backtest 30 ngày từ lịch sử thực trong SQLite kèm độ phủ (`days_with_data/30`, `coverage_pct`), bỏ số cố định `2`. `F-74`: Thống kê nguồn sự cố động từ SQL `GROUP BY provenance`, đồng bộ API/UI/báo cáo. | `datamind_deploy/om_spm05_service.py`, `datamind_deploy/sp06_data_collector.py` | `datamind_deploy/test_sp06_collector_business.py` |
| **4. UX & AI** | Luồng OM → Công việc của tôi → Sự cố → Lineage → AI → Duyệt tách người → Đo lại → Đóng; deep link 2 chiều theo phiên bản OM (`1.2.x` vs `1.3+/1.5+`); Adapter AI Gateway nội bộ chỉ gửi tổng hợp đã lọc PII/bí mật (R-25), thẩm định `evidence_id`, cấm SQL ghi, fallback cục bộ có nhãn; HTTP 409 & thu hồi phiên. | `datamind_deploy/sp06_ai_gateway.py`, `datamind_deploy/om_workspace_server.py`, `datamind_deploy/static/spm05/{app,workspace_view,incident_view,data_health_view,monitor_gov_view}.js` | `datamind_deploy/test_sp06_ux_ai_ops.py` |
| **5. Máy chủ & Ops** | Docker Compose mẫu (`docker-compose.sp06.yml`), `.env.example` để trống bí mật (R-24), PostgreSQL migration UP/DOWN (`001_sp06_up.sql`, `001_sp06_down.sql`, `pg_store.py`), `/healthz`, log JSON, backup/restore SQLite & PG, F-59 write-ahead attempt reservation (`delivery_reliability.py`), F-60 scheduler/outbox worker (`sp06_ops_worker.py`), tài liệu Linux & danh mục DEV/Q mở. | `datamind_deploy/delivery_reliability.py`, `datamind_deploy/sp06_ops_worker.py`, `datamind_deploy/pg_store.py`, `datamind_deploy/pg_migrations/001_sp06_{up,down}.sql`, `datamind_deploy/docker-compose.sp06.yml`, `datamind_deploy/.env.example`, `datamind_deploy/scripts/{backup,restore}_pg.sh`, `docs/SP06_SERVER_OPS_GUIDE.md` | `datamind_deploy/test_sp06_ux_ai_ops.py` |
| **6. QA độc lập** | Chạy toàn bộ 282 test nền + 13 test mới SP-06 theo `.github/workflows/ci.yml` với `-W default`, kiểm thử hợp đồng loopback OM & AI Gateway, E2E SQLite → Engine → UI → đo lại, kiểm thử trình duyệt thật `1440x900` và chụp 4 ảnh bằng chứng UI. | `.github/workflows/ci.yml`, `docs/SP06_QA_REPORT.md`, `docs/SP06_RELEASE_DECISION.md`, `docs/screenshots/sp06/*.png` | Toàn bộ 4 suite CI (`295/295`) |

---

## 2. Hợp Đồng API Bổ Sung & Mở Rộng (Workspace 8766 — `/api/v2/*`)

Mọi API mới đều khai báo trong bảng `ROUTES_V2` (`datamind_deploy/om_workspace_server.py:309-335`, tuân thủ R-15) và không sử dụng `X-DQ-Actor` (R-14):

| Endpoint | Quyền yêu cầu | Vai trò |
|---|---|---|
| `GET /healthz` | Công khai (readiness/liveness) | Trả trạng thái thực tế của `workspace_db`, `source_db_readonly`, `outbox_db`, `detector_version` |
| `GET /api/v2/deeplink/resolve` | `view_incidents` / `view_asset` / `view_workspace` theo domain đích | Xác thực quyền phía server trước khi điều hướng deep link từ OpenMetadata → EW (401/403 nếu thiếu quyền) |
| `POST /api/v2/outbox/<id>/replay` | `manage_sync` (`Administrator`, `Data Platform Ops`) | Đưa bản ghi `DEAD_LETTER`/`FAILED` quay lại `QUEUED` có kiểm toán |
| `GET /api/v2/provenance-summary` | `view_incidents` (lọc theo phạm vi domain) | Trả thống kê nguồn sự cố tính động từ bảng `spm05_incident` (`F-74`) |
| `GET /api/v2/incidents/<id>` (mở rộng) | `view_incidents` + domain | Bổ sung `deep_links` 2 chiều theo phiên bản OM, `original_evidence.eta_details` (`F-71`), `source`/`detector_version` (`F-72`) |
| `POST /api/v2/incidents/<id>/remeasure` (nâng cấp) | `remeasure_incident` + domain | Truy vấn chỉ đọc SQLite tổng hợp & chạy lại `dq_ew.Engine`, trả `503` khi mất nguồn, `INSUFFICIENT_DATA` khi thiếu mẫu (`F-72`) |
| `POST /api/v2/monitors/preview` (nâng cấp) | `configure_monitor` + domain | Chạy backtest 30 ngày thực từ bảng `metric_history_30d` kèm `days_with_data`, `coverage_pct`, `estimated_alerts_30d` (`F-73`) |

---

## 3. Điểm Tham Chiếu Mã Nguồn Cốt Lõi (`file:line`)

- `datamind_deploy/openmetadata_adapter.py:24-46` — Bảng `OM_API_PATHS` tập trung (bổ sung `system_version`, `users`, `teams`, `roles`, `domains`).
- `datamind_deploy/openmetadata_adapter.py:177-237` — Các hàm đọc phân trang `fetch_users`, `fetch_teams`, `fetch_roles`, `fetch_domains`, `fetch_lineage` 2 chiều.
- `datamind_deploy/om_rest_iam_catalog.py:72-182` — `StdlibOIDCVerifier` kiểm tra chữ ký HS256, `exp`/`nbf`/`iss`/`aud`, chặn `alg=none`, thu hồi `jti`/subject.
- `datamind_deploy/om_rest_iam_catalog.py:209-444` — `OpenMetadataRestIamCatalog`: đồng bộ phân trang, multi-owner, tắt demo switch, default-deny khi thiếu quyền/mapping.
- `datamind_deploy/sp06_data_collector.py:42-48` — `validate_identifier` (regex R-05 + `SQLiteAdapter.qid()`).
- `datamind_deploy/sp06_data_collector.py:345-384` — `ReadOnlyMetricCollector._open_readonly` & `query_aggregates` (`mode=ro`, `PRAGMA query_only=1`, timeout `set_progress_handler`, `fetchmany`).
- `datamind_deploy/sp06_data_collector.py:432-520` — `collect_and_evaluate_batch_126m_eta` (**F-71**).
- `datamind_deploy/sp06_data_collector.py:522-682` — `collect_and_evaluate_asset` (**F-72**) và `run_30d_backtest` (**F-73**, lines `684-755`).
- `datamind_deploy/om_spm05_service.py:372-406` — `get_provenance_summary` (**F-74**).
- `datamind_deploy/om_spm05_service.py:1219-1335` — `remeasure_incident` nối collector chỉ đọc + `dq_ew.Engine` (**F-72**).
- `datamind_deploy/sp06_ai_gateway.py:42-93` — `build_om_deep_links` 2 chiều theo phiên bản OM.
- `datamind_deploy/sp06_ai_gateway.py:113-267` — `build_sanitized_gateway_payload` & `InternalAIGatewayAdapter` (lọc PII/SQL ghi, thẩm định `evidence_id`, fallback có nhãn).
- `datamind_deploy/delivery_reliability.py:317-327` — Write-ahead attempt reservation (**F-59**).
- `datamind_deploy/sp06_ops_worker.py:93-130` — `SP06SchedulerOutboxWorker` với khóa `BUSY_409` (**F-60**), backup/restore SQLite (lines `141-182`).
