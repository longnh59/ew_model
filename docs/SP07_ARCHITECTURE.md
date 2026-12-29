# SP-07 — Kiến Trúc Vận Hành Chất Lượng Dữ Liệu Tích Hợp OpenMetadata

**Nhánh phát triển:** `feat/sp07-om-integrated-operations`
**Base commit:** `0088c1a01f04f72db3fca1292760d211871acde7` (`feat/sp06-om-real-execution`)
**Định hướng bắt buộc:** OpenMetadata-first, tái sử dụng duy nhất lõi `dq_ew.Engine`, không tạo ứng dụng độc lập mới, không khôi phục ORCH-01, không kết nối máy chủ DEV/PROD thật trong sprint này.

---

## 1. Kiến Trúc Tổng Thể (C4 Container)

```mermaid
flowchart TB
  subgraph Users["Người vận hành (OIDC/JWT hoặc Demo Switch khi Offline)"]
    OP["Data Engineer / Steward / Owner / Ops / Manager / Admin"]
  end

  subgraph OM["OpenMetadata Platform (Nguồn chuẩn Governance)"]
    OMAPI["OpenMetadata REST API v1\nUsers, Teams, Roles, Domains,\nTables, Pipelines, Dashboards, Lineage"]
    IDP["Enterprise IdP / OIDC\n(HS256 stdlib / Proxy RS256)"]
  end

  subgraph EW["EW Integrated Operations Stack (SP-07)"]
    WEB["ew-web (om_workspace_server.py)\nUI 6 nhóm + Config Center 12 mục\n/api/v2/* + /healthz + /readyz + /metrics"]
    SCHED["ew-scheduler (SP07MonitoringScheduler)\nLịch thu thập, chạy tay, chạy lại,\nMaintenance Window, Lock BUSY_409"]
    WORK["ew-worker (SP06SchedulerOutboxWorker)\nXả Outbox Retry/Fallback/DLQ (F-59/F-60)"]
    CORE["dq_ew.Engine + db_adapters (7 dialect)\nPhát hiện bất thường, ETA, Backtest, Đo lại"]
    AIGW["InternalAIGatewayAdapter\nLọc PII/Secret, Evidence Grounding,\nDialect Read-Only SQL, Fallback"]
    STATE[("State Store\nSQLite (local) / PostgreSQL 16 (server)\nMigrations 001_sp06 + 002_sp07")]
  end

  subgraph Sources["CSDL Nguồn Dữ Liệu (Chỉ Đọc)"]
    SRC_SQLITE[("SQLite Test/Local DB\n(VERIFIED_LOCAL)")]
    SRC_OTHER[("DuckDB / PG / MySQL-SingleStore /\nSQL Server / Oracle / ClickHouse\n(UNVERIFIED cục bộ — Dry-run SQL)")]
  end

  OP --> WEB
  IDP -.->|"Bearer OIDC JWT"| WEB
  OMAPI <-->|"Sync phân trang + tăng dần + retry + cache\nDeep link 2 chiều"| WEB
  WEB --> STATE
  SCHED --> CORE
  SCHED --> STATE
  CORE -->|"Read-Only Queries (R-05, R-07)"| SRC_SQLITE
  CORE -.->|"Dialect SQL / Driver lười (R-02)"| SRC_OTHER
  SCHED -->|"ACTIVE Incident -> Outbox"| WORK
  WORK --> STATE
  WEB --> AIGW
```

---

## 2. Quy Trình Xuyên Suốt 14 Bước (Closed-Loop Operations)

1. **Cấu hình nguồn & giám sát:** Quản trị/Steward khai báo kết nối OpenMetadata, kết nối CSDL (mật khẩu mã hóa trong CSDL hoặc tên biến môi trường, R-24, DEC-63), tham số detector, Tier/SLA, lịch chạy và tạo monitor qua Wizard 6 bước (mặc định `SHADOW`, Admin phê duyệt lên `ACTIVE`).
2. **Thu thập tự động theo lịch:** `SP07MonitoringScheduler` kiểm tra cửa sổ bảo trì, giữ khóa toàn cục (chặn chồng chéo `BUSY_409`), gọi `MultiDBConnector` thực thi truy vấn chỉ đọc (`mode=ro`, `PRAGMA query_only=1`, timeout, `fetchmany`).
3. **Phát hiện bằng lõi duy nhất:** Dữ liệu tổng hợp và lịch sử được đưa vào `dq_ew.Engine` để tính trạng thái (`PASS`, `WARN`, `FAIL`, `INSUFFICIENT_DATA`, `UNAVAILABLE`), ETA từ checkpoint thực hoặc backtest lịch sử thực.
4. **Sinh sự cố & định tuyến trách nhiệm:**
   - Monitor `DISABLED`: bỏ qua.
   - Monitor `SHADOW`: ghi nhật ký đánh giá shadow, **không** mở sự cố và **không** gửi thông báo.
   - Monitor `ACTIVE` phát hiện bất thường: sinh sự cố `ENGINE_GENERATED` idempotent (chống trùng theo `monitor_id + observed_for`), gán đúng chủ sở hữu/đội phụ trách từ OpenMetadata (xử lý đủ multi-owner, owner nghỉ việc, thiếu owner) và đẩy thông báo vào `NotificationDeliveryOutbox` để `SP06SchedulerOutboxWorker` xả có retry/DLQ.
5. **Điều tra & Trợ lý AI:** Người vận hành mở sự cố trên 1 màn hình trả lời đủ 5 câu hỏi vận hành; gọi AI Advisor nhận phân tích gắn `evidence_id` xác thực + truy vấn kiểm tra chỉ đọc theo dialect + đề xuất kèm phương án rollback (tự động fallback khi mất LLM).
6. **Phê duyệt HITL tách quyền:** Kỹ sư lập kế hoạch xử lý -> Data Owner phê duyệt (người lập bị chặn tự duyệt `403`) -> không tự chạy SQL ghi nguồn.
7. **Khắc phục, đo lại nguồn thực & đóng thủ công:** Sau khi dữ liệu nguồn được sửa có kiểm soát, người vận hành bấm **Đo lại** -> Collector đọc lại trực tiếp nguồn mới & chạy lại `dq_ew.Engine` -> xác minh phục hồi (`REMEASURED_PASS`, giữ nguyên `original_evidence` bất biến) -> xác nhận đủ tài sản downstream -> đóng thủ công và lưu kiểm toán bền vững qua restart.

---

## 3. Phân Công 8 Vai Trò Trong SP-07

| Vai trò | Phạm vi mã nguồn chính |
|---|---|
| **Agent 1 — OpenMetadata** | `datamind_deploy/openmetadata_adapter.py`, `datamind_deploy/om_rest_iam_catalog.py`, `datamind_deploy/om_workspace_server.py` |
| **Agent 2 — Data Connectivity** | `datamind_deploy/sp07_config_and_scheduler.py` (`MultiDBConnector` tái dùng `dq_ew/db_adapters.py`) |
| **Agent 3 — Monitoring Engine** | `datamind_deploy/sp07_config_and_scheduler.py` (`SP07MonitoringScheduler`), `datamind_deploy/om_spm05_service.py` |
| **Agent 4 — Operator Experience** | `datamind_deploy/static/spm05/{app,workspace_view,data_health_view,incident_view}.js`, `datamind_deploy/om_spm05_iam.py` |
| **Agent 5 — AI Assistant** | `datamind_deploy/sp06_ai_gateway.py`, `datamind_deploy/static/spm05/ai_advisor_view.js`, `datamind_deploy/om_spm05_service.py` |
| **Agent 6 — Configuration Center** | `datamind_deploy/sp07_config_and_scheduler.py` (`SP07ConfigCenterStore`), `datamind_deploy/static/spm05/config_center_view.js`, `datamind_deploy/static/spm05/monitor_gov_view.js`, `datamind_deploy/spm05_workspace.html` |
| **Agent 7 — Server Deployment** | `datamind_deploy/docker-compose.sp07.yml`, `datamind_deploy/Dockerfile`, `datamind_deploy/sp07_worker_cli.py`, `datamind_deploy/pg_migrations/002_sp07_{up,down}.sql`, `datamind_deploy/.env.example`, `docs/SP07_SERVER_DEPLOYMENT.md` |
| **Agent 8 — Independent QA** | `datamind_deploy/test_sp07_integrated_ops.py`, `.github/workflows/ci.yml`, Browser QA, `docs/SP07_E2E_TEST_REPORT.md`, `docs/SP07_RELEASE_DECISION.md` |

---

## 4. Ràng Buộc An Toàn & Tuân Thủ (`AGENTS.md`)

- **R-01 / R-02:** `dq_ew/` và `datamind_deploy/` lõi chỉ dùng thư viện chuẩn Python 3.11+; driver CSDL bên ngoài import lười trong `db_adapters.py`.
- **R-04..R-07:** Mọi truy vấn chỉ đọc dùng tham số hóa, `validate_identifier` + `adapter.qid()`, `mode=ro` + `PRAGMA query_only=1` + timeout + `fetchmany`.
- **R-08..R-13:** UI thoát ký tự qua `esc()`, gắn sự kiện bằng `data-*`, không `style=""`, không `onclick=`, không CDN ngoài, có hộp xác nhận cho thao tác thay đổi cấu hình/rollback/reset/replay.
- **R-14..R-20:** Không dùng `X-DQ-Actor`, khai báo route tập trung trong `ROUTES_V2`, đóng kết nối SQLite chuẩn, khóa luồng `RLock` và khóa chu kỳ `BUSY_409`.
- **R-24 / R-25 / R-28:** Cấm lưu mật khẩu/token dạng rõ (chỉ lưu tên biến môi trường hoặc bản mã theo DEC-63); chặn PII/bí mật trước khi ra AI Gateway; không tự chốt các quyết định `Q-26`, `Q-58`, `Q-59`.
