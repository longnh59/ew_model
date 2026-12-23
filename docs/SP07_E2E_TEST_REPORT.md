# SP-07 — Báo Cáo Kiểm Thử Xuyên Suốt & Hồi Quy Độc Lập (E2E Test Report)

**Vai trò thực hiện:** Agent 8 — Independent QA
**Nhánh phát triển:** `feat/sp07-om-integrated-operations`
**Base commit:** `0088c1a01f04f72db3fca1292760d211871acde7` (`feat/sp06-om-real-execution`)
**Ngày kiểm thử:** `2026-12-23`
**Môi trường cục bộ:** Windows (PowerShell 5.1), `Python 3.12.13` (`-W default` & `-W error::ResourceWarning`), trình duyệt Chromium thực (`BROWSER_HOST_FACTS` xác nhận `http://127.0.0.1:8766`).

---

## 1. Kết Quả Hồi Quy Toàn Hệ Thống (`299/299 PASS`, `-W default`)

Khớp nguyên văn 4 nhóm trong `.github/workflows/ci.yml`:

| Nhóm kiểm thử | Baseline (SP-06) | SP-07 | Pass | Fail | Error | Skip | Cảnh báo (`-W default`) | Thời gian | Trạng thái |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **1. `dq_ew`** (core + extensions + SP-M02..SP-M04) | 82 | **82** | 82 | 0 | 0 | 0 | 0 | `64.53s` | **PASS (THẬT CỤC BỘ)** |
| **2. `live_lab`** (flow + config + AI Ops + multi-DB + asset spec + regression) | 63 | **63** | 63 | 0 | 0 | 0 | 0 | `16.75s` | **PASS (THẬT CỤC BỘ)** |
| **3. `datamind_deploy`** (SP-01..SP-06 + **`test_sp07_integrated_ops`**) | 112 | **116** (+4 suite mới) | 116 | 0 | 0 | 0 | 0 | `32.01s` | **PASS (THẬT + LOOPBACK)** |
| **4. `benchmarks`** (`v1..v2.3` + `enterprise_dq_v1`) | 38 | **38** | 38 | 0 | 0 | 0 | 0 | `221.93s` | **PASS (THẬT CỤC BỘ)** |
| **TỔNG CỘNG (Python 3.12.13)** | **295** | **299** (+4 mới) | **299** | **0** | **0** | **0** | **0 Warning / 0 ResourceWarning** | **`335.21s`** | **299/299 PASS** |

- **Bảo toàn thư mục đóng băng:** `git diff --stat 0088c1a..HEAD -- benchmarks/ live_lab/` = **0 file thay đổi**.
- **Python 3.11 & 3.13:** `BLOCKED (local)` do máy cục bộ chỉ có Python `3.12.13`; đã bổ sung `test_sp07_integrated_ops` vào ma trận CI `.github/workflows/ci.yml` (`python-version: ["3.11", "3.13"]`).

---

## 2. Xác Minh Trọn Vẹn Luồng Xuyên Suốt 14 Bước (`test_01_full_14_step_e2e_closed_loop...`)

| Bước | Hành vi đã xác minh trực tiếp trên SQLite đĩa + HTTP Server + `dq_ew.Engine` | Kết quả |
|---|---|---|
| 1 | Tạo & thay đổi dữ liệu thật trên CSDL SQLite thử nghiệm `banking_live_test.db` (`txn_core_banking`, `85/1000` NULL = `8.5%`) | **PASS** |
| 2 | Khai báo kết nối qua Configuration Center API (`CONN-BANK-LIVE`), Test & Discover bảng thật, tạo monitor `ACTIVE` và chạy `POST /api/v2/scheduler/run` | **PASS** |
| 3 | `SP07MonitoringScheduler` đọc nguồn chỉ đọc (`mode=ro`, `PRAGMA query_only=1`) và đánh giá qua `dq_ew.Engine` (MAD) -> trả `FAIL` | **PASS** |
| 4 | Sinh sự cố `ENGINE_GENERATED` (`INC-SCH-*`) bền vững trong SQLite | **PASS** |
| 5 | Định tuyến giao đúng người phụ trách từ IAM/Ownership (`usr_own_bank` / `usr_de_bank`) & đẩy Outbox | **PASS** |
| 6 | Hiển thị đúng trên API giao diện `GET /api/v2/my-workspace` và `GET /api/v2/incidents/<id>` (`observed_value=0.085`) | **PASS** |
| 7 | Gọi AI Advisor (`POST .../ai-diagnose`): trả về `evidence_id` thật + **Truy vấn kiểm tra chỉ đọc theo dialect** (`SELECT ... so_dinh_danh`), `read_only=True`, `sql_executed=False` | **PASS** |
| 8 | Kỹ sư đề xuất phương án HITL kèm Rollback bắt buộc (`POST .../plans`); chặn tự duyệt `403` | **PASS** |
| 9 | Data Owner phê duyệt phương án (`POST .../transition` -> `APPROVED`) | **PASS** |
| 10 | Sửa dữ liệu CSDL thử nghiệm có kiểm soát (`85` NULL → `19` NULL = `1.9%`) | **PASS** |
| 11 | Gọi `POST .../remeasure`: Collector đọc lại trực tiếp bảng `txn_core_banking` trên SQLite nguồn | **PASS** |
| 12 | `dq_ew.Engine` xác minh phục hồi `PASS` (`0.019`), giữ nguyên `original_evidence` (`0.085`) bất biến, không tự đóng (Q-59) | **PASS** |
| 13 | Đóng thủ công sự cố sau khi xác nhận đủ tài sản downstream -> `RESOLVED` / `VERIFIED` | **PASS** |
| 14 | Đóng server & khởi tạo lại `SPM05OperatorService` cùng tệp SQLite đĩa -> sự cố, kết nối DB và đủ 4 mốc Audit (`scheduler_incident_created`, `ai_diagnose`, `remeasure_incident`, `manual_close_incident`) còn nguyên vẹn | **PASS** |

---

## 3. Xác Minh 8 Kịch Bản Lỗi / Biên & Tích Hợp Runtime (`test_02..test_04`)

| Kịch bản kiểm thử | Phương thức kiểm chứng | Kết quả |
|---|---|---|
| Mất kết nối nguồn (`CONN-MISSING` & `source_disconnected`) | Collector trả `UNAVAILABLE`; đo lại trả `HTTP 503` (không trả `PASS`) | **PASS** |
| Không đủ dữ liệu (`10` dòng `< min_sample_size=30`) | Engine trả `INSUFFICIENT_DATA`, `0` sự cố giả, không trả `PASS` | **PASS** |
| Sai quyền (`Manager`, `NoAccess`, tự duyệt HITL) | Bị chặn cứng `HTTP 403` phía backend | **PASS** |
| Timeout truy vấn SQLite (`set_progress_handler`) | Cơ chế ngắt truy vấn chỉ đọc hoạt động an toàn, không treo tiến trình | **PASS** |
| Trùng lịch chạy & Idempotency | Khóa chu kỳ trả `BUSY_409`; chạy trùng chu kỳ trả `SKIPPED_IDEMPOTENT` | **PASS** |
| Tài sản thiếu owner (`dwh.telecom.aux_telecom_t10`) | Scheduler cảnh báo rõ thiếu owner & chuyển hàng đợi đội (`assignee_type='team'`) | **PASS** |
| LLM Gateway mất kết nối (Loopback HTTP `503`) | Chuyển sang `LOCAL_RULE_FALLBACK` có gắn nhãn rõ | **PASS** |
| Downstream chưa xác minh / còn lỗi | Chặn đóng thủ công (`HTTP 400`), liệt kê tài sản downstream thiếu xác nhận | **PASS** |
| OpenMetadata REST + OIDC Runtime (`test_03`) | Đồng bộ Users/Teams/Roles/Domains/Tables/**Pipelines/Dashboards**/Lineage, tự retry vượt `HTTP 503`, TTL cache hit, Incremental sync `updatedAfter`, Bootstrap OIDC JWT & `/readyz` | **PASS (Loopback HTTP)** |
| Configuration Center 12 phân hệ, 7 Dialect, R-24, Rollback, SHADOW/DISABLED/Maintenance, `/metrics`, CLI Worker `--once`, PG `002_sp07` (`test_04`) | Chặn password rõ (`400 R-24`), `sqlite=VERIFIED_LOCAL` vs 6 dialect `UNVERIFIED`, History & Rollback, `SHADOW` không mở sự cố, `DISABLED` & Maintenance Window bỏ qua, `/readyz` + `/metrics` (JSON & Prometheus), `sp07_worker_cli.py --once` xuất JSON log | **PASS** |

---

## 4. Kiểm Thử Trình Duyệt Thực (`1440x900`) & 4 Ảnh Bằng Chứng

Thực hiện bởi `SP-07 Browser UI QA Verifier` (Chromium thực, `BROWSER_HOST_FACTS` xác nhận `http://127.0.0.1:8766`, `blocked_origins: none`):

- **JS Console Errors:** `0`
- **Network Errors:** `0` (`33/33` & `18/18` requests HTTP `200`)
- **Tràn ngang (`1440x900`):** Trong lượt kiểm thử đầu phát hiện tràn ngang `87px` ở panel Trợ lý AI do thẻ `<pre>` SQL và badge dài chưa xuống dòng -> đã sửa trong `components.css` (`pre.mono` + `#aiSideOutput .badge, aside.card .badge`) và kiểm chứng lại đạt **`0px` tràn ngang (`htmlRightX: 0`)**!
- **4 ảnh bằng chứng đã lưu tại `docs/screenshots/sp07/`:**
  1. `sp07_01_incident_5q_ai_sql.png` — Hồ sơ `INC-001` với khối **Tóm tắt nhanh 5 câu hỏi vận hành**, Trợ lý AI và khung **Truy vấn kiểm tra chỉ đọc (sqlite)** (`0px` tràn ngang).
  2. `sp07_02_config_openmetadata.png` — Tab **1. OpenMetadata & OIDC** trong `Quản trị hệ thống` (trạng thái runtime, Pipelines/Dashboards, form không có JSON thô).
  3. `sp07_03_config_7dialects_discover.png` — Tab **2. Kết nối CSDL (7 Dialect)** hiển thị rõ `VERIFIED_LOCAL` vs `UNVERIFIED` và kết quả khám phá thực 6 bảng từ SQLite.
  4. `sp07_04_config_scheduler_runs.png` — Tab **6. Scheduler & Bảo trì** sau khi bấm **Chạy chu kỳ thu thập ngay** thực thi 10 monitor và cập nhật bảng lịch sử chạy.
