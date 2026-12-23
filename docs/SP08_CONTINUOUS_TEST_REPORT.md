# SP-08 — Báo cáo Kiểm thử Liên tục & Hồi quy Độc lập (`SP08_CONTINUOUS_TEST_REPORT`)

- **Sprint:** SP-08 — Production Runtime & Continuous Data Quality Monitoring
- **Nhánh:** `feat/sp08-continuous-dq-runtime` (base: `feat/sp07-om-integrated-operations` @ `b92b87a2513bde75b52bf3bf7ec0c69437691885`)
- **Môi trường kiểm thử cục bộ:** Windows, Python `3.12.13` (stdlib + SQLite trên đĩa/bộ nhớ). Python `3.11` và `3.13` không có sẵn cục bộ (`BLOCKED_LOCAL`) nhưng đã được cấu hình trong `.github/workflows/ci.yml` để chạy tự động trên GitHub Actions.
- **Nguyên tắc QA độc lập:** Không nới lỏng assertion, không bỏ qua test lỗi để làm xanh CI, không ghi đè thư mục đóng băng `benchmarks/` và `live_lab/`, chạy đầy đủ với cờ `-W default` (và `-W error::ResourceWarning` cho bộ kiểm thử SP-08).

---

## 1. Tổng hợp kết quả hồi quy toàn dự án (`308/308 PASS`, 0 warnings)

| STT | Bộ kiểm thử | Số test nền (SP-07) | Số test SP-08 | Kết quả | Cảnh báo (`-W default`) | Ghi chú |
|---:|---|---:|---:|---|---|---|
| 1 | `dq_ew` (core, extensions, SP-M02..SP-M04) | 82 | 82 | **82/82 PASS** (`66.490s`) | 0 warnings | Không thay đổi thuật toán detection/ML |
| 2 | `live_lab` (flow, config API, AI Ops, multi-DB, asset spec) | 63 | 63 | **63/63 PASS** (`16.808s`) | 0 warnings | `git diff live_lab/` = 0 dòng |
| 3 | `datamind_deploy` (SP-01..SP-08) | 116 | **125** (+9 test SP-08) | **125/125 PASS** (`~37s`) | 0 warnings (`0 ResourceWarning`) | Bao gồm 6 test tái hiện F-75..F-80 & 3 suite (20 kịch bản liên tục 32 ngày) |
| 4 | `benchmarks` (v1, v2, v2.1, v2.2, v2.3, enterprise_dq_v1) | 38 | 38 | **38/38 PASS** (`219.243s`) | 0 warnings | `git diff benchmarks/` = 0 dòng; SHA-256 manifest toàn vẹn |
| **Tổng** | **Toàn bộ CI Suite** | **299** | **308** | **308/308 PASS** | **0 warnings** | **100% PASS, không bỏ qua test nào** |

### Ghi nhận minh bạch trong quá trình hồi quy độc lập

1. **Điều chỉnh dữ liệu seed trong `datamind_deploy/test_sp07_integrated_ops.py` (không nới lỏng assertion):**
   - Trong `test_02_all_eight_mandatory_failure_and_edge_cases`, kịch bản chạy lại lịch ngày `2026-12-22` ở SP-07 trước đây trả về `SKIPPED_IDEMPOTENT` do lỗi **F-76** (lần chạy trước trả `INSUFFICIENT_DATA` vì chưa seed dữ liệu ngày `2026-12-22` nhưng vẫn chặn idempotency).
   - Sau khi sửa F-76 (chỉ terminal business status mới khóa idempotency), test được bổ sung seed dữ liệu hợp lệ cho ngày `2026-12-22` (và `tx_id` duy nhất theo ngày) để kiểm chứng đúng hành vi idempotency sau một lần chạy hoàn thành nghiệp vụ. Toàn bộ assertion ban đầu được giữ nguyên 100%.
2. **Phát hiện và sửa lỗi flaky ngẫu nhiên (~0.44%) ở `datamind_deploy/sp06_ai_gateway.py`:**
   - Trong lúc chạy toàn bộ suite `datamind_deploy`, `test_sp06_ux_ai_ops` từng gặp HTTP `400` (`vietnam_cccd_12_digits`/`vietnam_phone` tại `root.actor_hash`) khi `DQ_PII_SALT` chưa đặt khiến chuỗi SHA-256 `usr_<16 hex>` ngẫu nhiên chứa 10–12 chữ số liên tiếp (~22/5.000 lần chạy).
   - Khắc phục tại `sp06_ai_gateway.py:157-160`: bỏ qua trường `actor_hash` (vốn vừa được chính hàm băm SHA-256 một chiều từ `actor_id`) trong bước quét regex cuối, đồng thời vẫn quét toàn bộ prompt, tiêu đề, mô tả, bằng chứng và mọi trường payload khác.

---

## 2. Kết quả tái hiện & xác minh 6 phát hiện độc lập (`F-75`..`F-80`)

Tệp kiểm thử: `datamind_deploy/test_sp08_findings_repro.py` (chạy bằng `python -W default -W error::ResourceWarning -m unittest test_sp08_findings_repro -v`).

| Mã lỗi | Mức độ | Trước sửa (SP-07 `b92b87a`) | Sau sửa (SP-08) | Tên test hồi quy |
|---|---|---|---|---|
| **F-75** | CRITICAL | **FAIL** — Ngày `2026-12-22` bị dính `2026-12-20` -> `SKIPPED_IDEMPOTENT` | **PASS** — Đánh giá đúng từng kỳ `2026-12-21`, `2026-12-22` theo `BusinessTimeResolver` | `test_f75_no_fixed_2026_12_20_date_advances_across_business_days` |
| **F-76** | HIGH | **FAIL** — Sau `UNAVAILABLE`, phục hồi nguồn vẫn bị `SKIPPED_IDEMPOTENT` | **PASS** — `UNAVAILABLE` lên lịch retry có backoff; khi nguồn phục hồi tự đánh giá ra `ALERT_WARN` không cần `force_rerun` | `test_f76_source_unavailable_does_not_permanently_block_recovery_evaluation` |
| **F-77** | HIGH | **FAIL** — `production_mode=True` vẫn khởi tạo `SyntheticSourceDB` | **PASS** — `source_db is None`, `collector is None` trong production | `test_f77_production_mode_must_not_initialize_synthetic_source_db` |
| **F-78** | HIGH | **FAIL** — `production_mode=True` âm thầm fallback SQLite | **PASS** — Fail-closed (`RuntimeError`) nếu thiếu `operational_store` / `DQ_PG_DSN` | `test_f78_production_mode_rejects_silent_sqlite_fallback_without_pg_store` |
| **F-79** | HIGH | **FAIL** — `production_mode=True` vẫn khởi tạo `FakeDeliveryTransport` | **PASS** — Khởi tạo `ProductionNotificationTransport` (`aggregate_only`, zero PII) | `test_f79_production_mode_must_not_initialize_fake_delivery_transport` |
| **F-80** | HIGH | **FAIL** — Khóa trong tiến trình cho phép 2 worker độc lập chạy trùng | **PASS** — `DistributedLeaseManager` với SQLite `BEGIN IMMEDIATE` + `fencing_token` chặn tuyệt đối chạy trùng | `test_f80_two_independent_workers_cannot_duplicate_same_monitor_period` |

Chi tiết đầy đủ bằng chứng `file:dòng` xem tại [SP08_FINDINGS_F75_F80.md](SP08_FINDINGS_F75_F80.md).

---

## 3. Kết quả kiểm thử mô phỏng vận hành liên tục 32 ngày (20/20 kịch bản bắt buộc)

Tệp kiểm thử: `datamind_deploy/test_sp08_continuous_runtime.py` (`InjectableClock`, mô phỏng liên tục từ `2026-12-15` đến `2027-01-15` theo múi giờ `Asia/Ho_Chi_Minh` mà không chờ thời gian thực; thực thi hoàn tất trong `~3.7s`, 0 warnings).

| STT | Kịch bản bắt buộc | Cách kiểm chứng thực tế | Kết quả |
|---:|---|---|---|
| 01 | Chạy liên tục qua nhiều ngày | Lặp chu kỳ scheduler hằng ngày qua 32 ngày liên tục bằng `InjectableClock.advance(...)`, ghi watermark tăng dần không dính ngày cố định | **PASS** |
| 02 | Chuyển tháng và chuyển năm | Kiểm chứng chuyển kỳ `2026-12-31` -> `2027-01-01` (`D-1` đánh giá đúng `2026-12-31`, `D0` đánh giá đúng `2027-01-01`), phân biệt đúng kỳ tháng `2026-12` vs `2027-01` | **PASS** |
| 03 | Batch `D-1` đến muộn | Kiểm tra chạy trước `expected_arrival_time` vs dữ liệu đến muộn sau ngưỡng, ghi nhận đúng `data_lag_minutes` và cảnh báo trễ | **PASS** |
| 04 | Dữ liệu đến sau lần kiểm tra đầu tiên | Lần 1 trong `settle_window` trả `SKIPPED_SETTLE_WINDOW` / `INSUFFICIENT_DATA` (non-terminal); khi dữ liệu đến đủ ở lần sau tự động đánh giá thành công | **PASS** |
| 05 | Nguồn mất kết nối rồi phục hồi | Ngắt nguồn -> `UNAVAILABLE` + tạo bản ghi `sp08_monitor_retry_state`; khôi phục nguồn -> tự động đánh giá lại và phát hiện đúng sự cố | **PASS** |
| 06 | Timeout rồi tự retry | Mô phỏng `TimeoutError` -> trả `TIMEOUT` (non-terminal), tăng `retry_count`, áp dụng exponential backoff; vượt backoff tự thử lại và thành công | **PASS** |
| 07 | Không đủ dữ liệu rồi bổ sung đủ mẫu | Kỳ mới chưa đủ `min_rows` -> `INSUFFICIENT_DATA` (không khóa kỳ); chèn thêm dòng đủ mẫu -> đánh giá lại ra trạng thái nghiệp vụ chuẩn | **PASS** |
| 08 | Hai worker chạy cùng một monitor | Hai instance `SPM05OperatorService` cùng trỏ một SQLite trên đĩa, giành lease đồng thời -> chỉ 1 worker lấy được lease, worker còn lại bỏ qua an toàn | **PASS** |
| 09 | Worker chết giữa transaction | Worker A giữ lease (`fencing_token=1`) rồi dừng đột ngột -> hết `lease_ttl_s`, Worker B tiếp quản (`fencing_token=2`) hoàn tất; Worker A sống dậy bị từ chối ghi do `verify_fencing_token` = False | **PASS** |
| 10 | Restart service không mất lịch/trạng thái | Đóng hoàn toàn `SPM05OperatorService`, khởi tạo instance mới từ cùng DB -> watermark, retry state, incident, audit và cấu hình giữ nguyên 100% | **PASS** |
| 11 | Đổi cấu hình monitor khi đang chạy | Cập nhật ngưỡng/trạng thái monitor qua API runtime -> chu kỳ kế tiếp lập tức đọc cấu hình mới và lưu bản ghi `config_history` | **PASS** |
| 12 | Cửa sổ bảo trì kết thúc trong cùng kỳ | Trong cửa sổ bảo trì trả `SKIPPED_MAINTENANCE` (non-terminal); khi hết bảo trì cùng ngày, monitor tự chạy và đánh giá đầy đủ | **PASS** |
| 13 | Backfill kỳ lịch sử | Chạy `run_monitor_backfill` qua nhiều ngày quá khứ (`start_date..end_date`) -> đánh giá độc lập từng kỳ, không làm hỏng watermark ngày hiện tại | **PASS** |
| 14 | Owner nghỉ việc giữa lúc có sự cố | Đồng bộ trạng thái user `active=False` -> `reconcile_inactive_owners` tự chuyển sự cố sang hàng đợi team dự phòng & ghi audit | **PASS** |
| 15 | P1 quá SLA chuyển cấp | Đẩy `InjectableClock` vượt mốc phút SLA -> `SLAEscalationEngine` ghi nhận chuyển cấp `L1 -> L2`, không chuyển cấp trùng; kiểm chứng thêm Digest ngày/tuần theo Tier | **PASS** |
| 16 | Notification lỗi rồi phục hồi | Lần gửi đầu lỗi tạm thời -> vào outbox retry; lần kế tiếp kênh phục hồi -> gửi thành công `DELIVERED` với payload `aggregate_only`, không rò PII | **PASS** |
| 17 | Không tạo incident trùng khi chạy lại | Chạy lại cùng monitor/kỳ lỗi nhiều lần -> tái sử dụng incident hiện có (`correlation_key`), không nhân bản incident hay gửi thông báo trùng | **PASS** |
| 18 | Downstream còn lỗi chặn đóng | Xác minh nguồn PASS nhưng bảng downstream còn sự cố mở -> API đóng sự cố từ chối (HTTP `409`/`400`), buộc xử lý hoặc ngoại lệ có duyệt | **PASS** |
| 19 | Production mode fail-closed khi thiếu thành phần bắt buộc | Khởi tạo `production_mode=True` thiếu `operational_store` / `DQ_PG_DSN` -> ném `RuntimeError`, không âm thầm dùng SQLite; `/readyz` trả `503` khi dependency lỗi | **PASS** |
| 20 | Production mode không khởi tạo dữ liệu giả / mock | Xác nhận `production_mode=True` có `source_db is None`, `collector is None`, `transport` là `ProductionNotificationTransport` (không phải `FakeDeliveryTransport`), không có demo user | **PASS** |

---

## 4. Kiểm thử giao diện vận hành thực tế trên trình duyệt (Browser QA)

- **Máy chủ chạy trực tiếp:** `http://127.0.0.1:8766/#/governance` (chế độ `spm05`, SQLite demo cục bộ).
- **Khung hình kiểm thử:** `1440x900` (xác minh bởi browser subagent có `BROWSER_HOST_FACTS`).
- **Kết quả kiểm tra:**
  - `0` lỗi JavaScript console.
  - `0` phản hồi HTTP `>= 400`.
  - `0px` tràn ngang trang (`horizontal overflow = 0`).
  - Không hiển thị JSON thô cho người vận hành (`hasRawJson = false`).
  - Xác nhận hiển thị đủ 12 nhóm tín hiệu vận hành thực tế tại tab mặc định **`0. Vận hành liên tục`**:
    1. Lần chạy gần nhất & lần chạy tiếp theo.
    2. Kỳ dữ liệu đánh giá động (`2026-12-22`, xác nhận không còn dính `2026-12-20` của F-75).
    3. Watermark hiện tại & độ trễ dữ liệu.
    4. Monitor bị bỏ qua kèm lý do cụ thể.
    5. Nguồn mất kết nối & danh sách retry đang chờ kèm `next_retry_at` (`7` retry đang chờ, xác nhận F-76 trên UI).
    6. Worker heartbeat & lease đang giữ (`10` lease).
    7. Outbox backlog & DLQ.
    8. Lỗi scheduler/thu thập.
    9. Trạng thái thật của PostgreSQL, OpenMetadata, LLM Gateway.
    10. Thao tác trực tiếp **Kiểm tra chuyển cấp SLA** (`escalated_count: 3`) và **Tạo bản tin Digest ngày** (4 Tier).
- **Bằng chứng ảnh chụp:** [sp08_01_operations_runtime.png](screenshots/sp08/sp08_01_operations_runtime.png) (`158,622 bytes`).

---

## 5. Giới hạn kiểm thử cục bộ & Hạng mục `UNVERIFIED`

| Hạng mục | Trạng thái | Lý do & Điều kiện xác minh tiếp theo |
|---|---|---|
| PostgreSQL live integration (`PostgresOperationalStore` + migration `001..003` trên PG 15/16 thật) | **UNVERIFIED_ON_LIVE_PG** | Không có server PostgreSQL và driver `psycopg` trong môi trường offline; đã kiểm thử unit/SQL syntax/mock connection & migration rollback logic. |
| 6 DB dialect ngoài SQLite (SingleStore, PostgreSQL nguồn, Oracle, ClickHouse, SQL Server, DuckDB) | **UNVERIFIED** | Không cài driver/server các CSDL ngoài trong môi trường offline; chỉ SQLite được thực thi truy vấn thật. |
| OpenMetadata DEV thực tế & OIDC IdP thật | **UNVERIFIED_ON_LIVE_OM** | Đã kiểm chứng qua loopback HTTP mock REST + JWT/JWKS trong test; chưa kết nối cụm DEV Datamind. |
| SMTP / Webhook / Kafka broker thật & LLM Gateway thật | **UNVERIFIED_ON_LIVE_EXT** | Mặc định `dry_run=True`, cấm gửi thông báo/gọi API ra Internet trong SP-08. |
| Python 3.11 & 3.13 cục bộ | **BLOCKED_LOCAL (CI_CONFIGURED)** | Máy chạy Windows chỉ cài Python `3.12.13`; `.github/workflows/ci.yml` đã cấu hình matrix `["3.11", "3.13"]`. |
