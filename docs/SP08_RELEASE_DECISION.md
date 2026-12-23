# SP-08 — Quyết định Phát hành & Mức độ Sẵn sàng (`SP08_RELEASE_DECISION`)

- **Sprint:** SP-08 — Production Runtime & Continuous Data Quality Monitoring
- **Repository / Nhánh:** `longnh59/ew_model` — `feat/sp08-continuous-dq-runtime`
- **Base commit:** `b92b87a2513bde75b52bf3bf7ec0c69437691885` (`feat/sp07-om-integrated-operations`)
- **Trạng thái cổng phát hành:** **`REVIEW — LOCAL CONTINUOUS RUNTIME VERIFIED / EXTERNAL PG, OM DEV & LIVE INFRA UNVERIFIED`**

---

## 1. Kết luận đánh giá tổng thể

Hệ thống **đạt toàn bộ tiêu chí kiểm thử cục bộ (offline)** của SP-08:
- Khắc phục triệt để và có bằng chứng kiểm thử hồi quy cho cả **6 phát hiện độc lập (`F-75`..`F-80`)**.
- Đạt **308/308 test PASS** (`0` failures, `0` warnings với `-W default`, `0 ResourceWarning` cho SP-08), giữ nguyên 100% mã đóng băng `benchmarks/` và `live_lab/`.
- Đạt **20/20 kịch bản vận hành liên tục 32 ngày** (`2026-12-15` -> `2027-01-15`) qua `InjectableClock`.
- Xác minh hiệu năng thực đo tại các quy mô `100`, `1.000`, `10.000` monitor (tách bạch rõ benchmark metadata/scheduler vs benchmark truy vấn SQLite chỉ đọc thật).
- Xác minh màn hình **Vận hành liên tục** (`12` nhóm tín hiệu) trực tiếp trên trình duyệt thật không lỗi console/HTTP/overflow.

Tuy nhiên, theo đúng nguyên tắc minh bạch kỹ thuật, nhánh hiện tại **CHƯA ĐƯỢC TỰ ĐỘNG PHÊ DUYỆT ĐƯA THẲNG LÊN PRODUCTION** mà **DỪNG Ở TRẠNG THÁI `REVIEW`** để:
1. Thẩm định độc lập kiến trúc và mã nguồn (ChatGPT audit).
2. Thực hiện kiểm thử tích hợp trên môi trường staging/DEV có PostgreSQL 15/16 thật, OpenMetadata DEV thật, nguồn dữ liệu thật và kênh cảnh báo staging.
3. Chốt các quyết định nghiệp vụ mở (`Q-26`, `Q-58`, `Q-59`) từ người có thẩm quyền.

---

## 2. Ma trận hoàn thành theo 6 phát hiện độc lập (`F-75`..`F-80`)

| Mã lỗi | Mức độ | Trạng thái SP-08 | Tóm tắt giải pháp | Bằng chứng kiểm thử |
|---|---|---|---|---|
| **F-75** | CRITICAL | **FIXED & VERIFIED** | Xóa ngày mặc định cố định `2026-12-20`; tích hợp `BusinessTimeResolver` (`Asia/Ho_Chi_Minh`, `D0`/`D-1`/hourly/daily/weekly/monthly, holiday, settle, maintenance, backfill). | `test_sp08_findings_repro.py` (`test_f75`), `test_sp08_continuous_runtime.py` (`01..04`, `13`) |
| **F-76** | HIGH | **FIXED & VERIFIED** | Tách `TERMINAL_BUSINESS_STATUSES` và `NON_TERMINAL_RETRYABLE_STATUSES`; chỉ terminal mới khóa idempotency; lỗi kỹ thuật vào `sp08_monitor_retry_state` có backoff và tự chạy lại khi phục hồi. | `test_sp08_findings_repro.py` (`test_f76`), `test_sp08_continuous_runtime.py` (`05..07`, `12`) |
| **F-77** | HIGH | **FIXED & VERIFIED** | Tách hoàn toàn `DemoSource` vs `ProductionSource`; trong `production_mode=True`, `source_db=None`, `collector=None`, tuyệt đối không khởi tạo `SyntheticSourceDB`. | `test_sp08_findings_repro.py` (`test_f77`), `test_sp08_continuous_runtime.py` (`20`) |
| **F-78** | HIGH | **FIXED & VERIFIED** | Tạo `OperationalStore` (`SQLiteOperationalStore` cho local/demo, `PostgresOperationalStore` cho production); production fail-closed (`RuntimeError`), không âm thầm fallback SQLite. | `test_sp08_findings_repro.py` (`test_f78`), `test_sp08_continuous_runtime.py` (`19`) |
| **F-79** | HIGH | **FIXED & VERIFIED** | Loại `FakeDeliveryTransport` khỏi production; khởi tạo `ProductionNotificationTransport` hỗ trợ Email/Webhook/Kafka `aggregate_only`, chặn PII, mặc định `dry_run=True`. | `test_sp08_findings_repro.py` (`test_f79`), `test_sp08_continuous_runtime.py` (`16`, `20`) |
| **F-80** | HIGH | **FIXED & VERIFIED** | Thay khóa trong tiến trình bằng `DistributedLeaseManager` lưu trong DB (`BEGIN IMMEDIATE` nguyên tử, `fencing_token`, heartbeat, thu hồi lease hết hạn sau crash). | `test_sp08_findings_repro.py` (`test_f80`), `test_sp08_continuous_runtime.py` (`08`, `09`) |

---

## 3. Ma trận hoàn thành theo 8 Agent chuyên trách

| Agent | Phạm vi | Trạng thái cục bộ | Trạng thái hạ tầng thật |
|---|---|---|---|
| **Agent 1 — Business Time & Scheduler** | `BusinessTimeResolver`, `InjectableClock`, D0/D-1/hourly/daily/weekly/monthly, holiday, settle, maintenance, catch-up, backfill, period idempotency | **VERIFIED** | Sẵn sàng staging |
| **Agent 2 — Reliability** | Phân tách trạng thái terminal vs non-terminal, retry backoff, tự phục hồi, `DistributedLeaseManager` + fencing token + heartbeat + crash recovery | **VERIFIED** | PG lease DDL `003_sp08_up.sql` chờ xác minh live PG |
| **Agent 3 — PostgreSQL Operational Store** | `OperationalStore` abstraction, fail-closed production, migration `003_sp08_up/down.sql`, optimistic locking | **UNIT_VERIFIED** | **UNVERIFIED_ON_LIVE_PG** |
| **Agent 4 — Data Source Execution** | Tách Demo/Prod source, Connection Registry + secret env, 7 dialect read-only, partition pruning, timeout/concurrency | **SQLITE_VERIFIED** | **6 dialects UNVERIFIED** |
| **Agent 5 — OpenMetadata & IAM** | REST + OIDC runtime, không demo user ngoài demo, `reconcile_inactive_owners`, backend RBAC | **MOCK_REST_VERIFIED** | **UNVERIFIED_ON_LIVE_OM** |
| **Agent 6 — Notification & Escalation** | `ProductionNotificationTransport` (Email/Webhook/Kafka `aggregate_only`), `SLAEscalationEngine` theo phút, daily/weekly Tier digests | **DRY_RUN_VERIFIED** | **UNVERIFIED_ON_LIVE_EXT** |
| **Agent 7 — Operations & Server** | UI `0. Vận hành liên tục` (12 tín hiệu), `/api/v2/operations/*`, `/readyz` phản ánh dependency thật, `/metrics`, JSON logging, Docker Compose & worker CLI | **VERIFIED_LOCAL** | Chờ kiểm thử container trên Linux staging |
| **Agent 8 — Independent QA** | 308/308 PASS (`-W default`), 20 kịch bản 32 ngày, scale benchmark 100/1k/10k, browser QA thật | **VERIFIED_LOCAL** | Python 3.11/3.13 chờ CI GitHub Actions |

---

## 4. Quyết định nghiệp vụ mở (KHÔNG tự chốt)

- **Q-26 (Quyền xác nhận/đóng sự cố giữa Data Owner / Data Steward / Ops):** Giữ cấu hình theo chính sách RBAC hiện hành, tách người đề xuất và người phê duyệt; chờ ban quản trị dữ liệu chốt chính thức.
- **Q-58 (Ngưỡng thời gian chuyển cấp SLA chính thức theo từng Tier & lịch nghỉ ngoài giờ):** Toàn bộ mốc phút chuyển cấp và lịch Digest được cấu hình hóa trong policy, không hardcode quy định nghiệp vụ cố định.
- **Q-59 (Chính sách tự đóng sự cố sau khi đo lại PASS):** Giữ nguyên nguyên tắc **không tự đóng** khi đo lại PASS (yêu cầu xác nhận thủ công và kiểm tra downstream sạch), chờ phê duyệt nếu muốn ngoại lệ theo Tier.

---

## 5. Ràng buộc tuân thủ & Các bước tiếp theo sau cổng `REVIEW`

- **Tuân thủ tuyệt đối:** Không merge vào `main`, không force push, không khôi phục ORCH-01, không thay đổi thuật toán detection/ML, không sửa `benchmarks/` hay `live_lab/`, không commit secret/`.db`/PII, không kết nối máy chủ DEV/PROD.
- **Điều kiện để chuyển từ `REVIEW` -> `STAGING PILOT`:**
  1. Hoàn tất thẩm định độc lập (ChatGPT audit) đối với nhánh `feat/sp08-continuous-dq-runtime`.
  2. Chạy CI GitHub Actions xanh trên cả Python `3.11` và `3.13`.
  3. Chạy `001..003` migration và bộ integration test trên PostgreSQL 15/16 thật + OpenMetadata DEV thật.
  4. Chạy thử nghiệm 72 giờ ở chế độ `dry_run=True` trên hạ tầng staging trước khi bật gửi cảnh báo thật.
