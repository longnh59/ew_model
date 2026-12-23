# SP-07 — Quyết Định Bàn Giao & Trạng Thái Sẵn Sàng (Release Decision)

**Sprint:** SP-07 — OpenMetadata Integrated Data Quality Operations
**Nhánh phát triển:** `feat/sp07-om-integrated-operations`
**Base commit:** `0088c1a01f04f72db3fca1292760d211871acde7` (`feat/sp06-om-real-execution`)
**Trạng thái bàn giao:** **`REVIEW` — `LOCAL INTEGRATED OPS VERIFIED / EXTERNAL INFRASTRUCTURE UNVERIFIED (BLOCKED BY SCOPE)`**

---

## 1. Ma Trận Chức Năng Sau SP-07 (Đối Chiếu Phase 0)

| Phân hệ | Trạng thái sau SP-07 | Ghi chú trung thực |
|---|---|---|
| **OpenMetadata REST + OIDC Runtime** (`openmetadata_adapter.py`, `om_rest_iam_catalog.py`, `om_workspace_server.py`) | **`IMPLEMENTED` · `CONNECTED` · `TESTED (LOOPBACK)`** | Đã nối vào startup (`build_production_om_catalog`) và runtime (`sync_openmetadata`, `/readyz`), bổ sung `pipelines`/`dashboards`, retry backoff, TTL cache, incremental sync `updatedAfter`. **Chưa kết nối máy chủ OM DEV & IdP RS256 thật (`BLOCKED`).** |
| **Multi-DB 7-Dialect Connector** (`sp07_config_and_scheduler.py` tái dùng `dq_ew/db_adapters.py`) | **SQLite: `CONNECTED` · `TESTED (REAL LOCAL)`** · **6 Dialect khác: `IMPLEMENTED` · `UNVERIFIED`** | SQLite kiểm chứng thật chỉ đọc (test/discover/collect/remeasure). DuckDB, PostgreSQL, MySQL/SingleStore, SQL Server, Oracle, ClickHouse hỗ trợ cấu hình + SQL dry-run nhưng chưa cài driver/CSDL cục bộ -> gắn nhãn rõ **`UNVERIFIED`**. |
| **Monitoring Scheduler & Engine** (`SP07MonitoringScheduler` + `dq_ew.Engine` + `SP06SchedulerOutboxWorker`) | **`IMPLEMENTED` · `CONNECTED` · `TESTED (REAL LOCAL)`** | Đã nối xuyên suốt `Scheduler -> Collector -> dq_ew.Engine -> Incident -> Owner Routing -> Outbox Worker`, có `BUSY_409`, idempotency, Maintenance Window, phân biệt `SHADOW`/`ACTIVE`/`DISABLED`, khôi phục sau restart. |
| **Operator Experience (6 Nhóm)** (`static/spm05/*.js`) | **`IMPLEMENTED` · `CONNECTED` · `TESTED (BROWSER 1440x900)`** | Đủ 6 nhóm điều hướng tiếng Việt, khối trả lời 5 câu hỏi vận hành trên sự cố, không hiển thị JSON thô, `0` lỗi console, `0` lỗi network, `0px` tràn ngang sau khi vá CSS. |
| **AI Assistant & Dialect Read-Only SQL** (`sp06_ai_gateway.py`, `om_spm05_service.py`, `ai_advisor_view.js`) | **`IMPLEMENTED` · `CONNECTED` · `TESTED (LOOPBACK + FALLBACK)`** | Gắn `evidence_id` xác thực, sinh truy vấn kiểm tra chỉ đọc chuẩn theo dialect, yêu cầu Rollback & duyệt tách quyền HITL, chặn PII/SQL ghi, tự fallback khi LLM lỗi `503`. **Chưa nối LLM Gateway nội bộ thật (`BLOCKED`).** |
| **Configuration Center (12 Phân Hệ + Rollback)** (`SP07ConfigCenterStore`, `config_center_view.js`) | **`IMPLEMENTED` · `CONNECTED` · `TESTED (REAL LOCAL + BROWSER)`** | Đủ 12 phân hệ, cấm mật khẩu rõ (R-24), không tạo user cục bộ trùng OM, lưu bền vững SQLite, có validation, phân quyền, xác nhận thao tác, lịch sử phiên bản & Rollback. |
| **Server Deployment Kit** (`Dockerfile.sp07`, `docker-compose.sp07.yml`, `sp07_worker_cli.py`, `002_sp07_{up,down}.sql`, `/readyz`, `/metrics`) | **`IMPLEMENTED` · `TESTED (LOCAL CLI & DDL)` · `SERVER DEPLOYMENT BLOCKED BY SCOPE`** | Chuẩn bị đủ gói triển khai Linux/Docker/PG/Sizing (100 / 1.000 / 10.000 bảng tách rõ số đo cục bộ vs giả định). **Chưa chạy Docker/PostgreSQL 16 thật trên DEV (`UNVERIFIED`).** |

---

## 2. Kết Luận & Điều Kiện Dừng Tại `REVIEW`

1. **Đạt đầy đủ yêu cầu kỹ thuật SP-07 trong phạm vi cục bộ:**
   - `299/299` test (`295` baseline + `4` suite SP-07 bao phủ trọn vẹn luồng 14 bước + 8 kịch bản lỗi/biên + OM REST/OIDC runtime + Config Center 12 phân hệ) đạt **PASS** với `-W default` và `0` cảnh báo, `0` thay đổi trong `benchmarks/` và `live_lab/`.
   - Kiểm thử trình duyệt thực đạt `0` console error, `0` network error, `0px` tràn ngang tại `1440x900` với 4 ảnh bằng chứng.
2. **Những phần chưa hoàn thành / cần hạ tầng thật (báo cáo trung thực):**
   - Kết nối OpenMetadata DEV thật, IdP/OIDC RS256 JWKS thật, AI Gateway nội bộ thật, kênh thông báo Webhook/SMTP/Kafka thật (`Q-58`), và 6 dialect CSDL chưa có driver cục bộ (`duckdb`, `postgresql`, `mysql_singlestore`, `sqlserver`, `oracle`, `clickhouse`).
   - Chạy thử `docker-compose.sp07.yml` và migration `001_sp06` + `002_sp07` trên cụm PostgreSQL 16 DEV thật và đo tải thực tế quy mô `10.000` bảng.
   - Chạy GitHub Actions CI xác minh Python `3.11` & `3.13`, và chờ phê duyệt nghiệp vụ các mục `Q-26`, `Q-58`, `Q-59`.
3. **Dừng tại trạng thái `REVIEW`:** Đã push nhánh duy nhất `feat/sp07-om-integrated-operations`, không merge vào `main`, không tự triển khai DEV/PROD — sẵn sàng chờ thẩm định độc lập.
