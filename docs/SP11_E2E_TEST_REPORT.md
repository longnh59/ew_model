# SP-11 — Báo Cáo Kiểm Thử E2E, Ma Trận Parity 16 Nhóm DQ & QA Độc Lập (Agent 8)

> **Nhánh:** `feat/sp11-om-server-readiness`  
> **Môi trường kiểm thử cục bộ:** Windows / Python `3.12.13` (`-W default`), CI GitHub Actions cấu hình Python `3.11` & `3.13`

---

## 1. Tổng hợp kết quả kiểm thử toàn hệ thống (`-W default`)

| Nhóm kiểm thử | Test nền SP-10 | Test mới SP-11 | Tổng chạy | PASS | FAIL | ERROR | SKIP | Warnings | Thời gian |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `dq_ew` | 82 | 0 | **82** | **82** | 0 | 0 | 0 | 0 | `68.53s` |
| `live_lab` | 63 | 0 | **63** | **63** | 0 | 0 | 0 | 0 | `16.91s` |
| `datamind_deploy` | 132 | **13** (`f89_f91`: 3, `om_preflight`: 4, `pg16`: 2, `e2e_16dq`: 4) | **145** | **145** | 0 | 0 | 0 | 0 | `42.27s` |
| `benchmarks` (8 bộ đóng băng) | 48 | 0 | **48** | **48** | 0 | 0 | 0 | 0 | `243.16s` |
| **TỔNG CỘNG** | **325** | **13** | **338** | **338** | **0** | **0** | **0** | **0** | **`370.87s`** |

---

## 2. Ma trận Runtime Parity trung thực trên toàn bộ 16 nhóm DQ (`DQ-01..DQ-16`)

Theo đúng ràng buộc Agent 8, nhóm đã nối runtime thật được chạy dữ liệu thực qua SQLite/Collector/Scheduler → `dq_ew.Engine`; nhóm chưa có bộ thu thập SQL push-down thực trong `SP07MonitoringScheduler` được ghi trung thực **`NOT_CONNECTED`** (không tạo mock giả để tuyên bố PASS):

| Mã DQ | Nhóm chất lượng dữ liệu | Trạng thái Runtime SP-11 | Kết quả thực tế | Bằng chứng / Ghi chú trung thực |
|---|---|---|---|---|
| **DQ-01** | Freshness / Data Lag | **`CONNECTED_VERIFIED`** | **PASS** | `BusinessTimeResolver` + `watermark` SQLite thật (`data_lag_minutes=1740.0`) |
| **DQ-02** | Volume (`row_count`) | **`CONNECTED_VERIFIED`** | **PASS** | Scheduler -> SQLite -> `dq_ew.Engine` (`eval=FAIL`, sinh incident thật) |
| **DQ-03** | Completeness (`null_rate`) | **`CONNECTED_VERIFIED`** | **PASS** | Scheduler -> SQLite -> `dq_ew.Engine` (`eval=FAIL`, sinh incident thật) |
| **DQ-04** | Uniqueness (`dup_rate`) | **`CONNECTED_VERIFIED`** | **PASS** | Scheduler -> SQLite -> `dq_ew.detect.rule` (`eval=FAIL`, sinh incident thật) |
| **DQ-05** | Validity (`rule_fail_rate`) | **`NOT_CONNECTED`** | `N/A` | Đã có detector/benchmark SP-09; `MultiDBConnector` chưa nối SQL rule động |
| **DQ-06** | Consistency (`cross_table_conflict`) | **`NOT_CONNECTED`** | `N/A` | Đã có detector/benchmark SP-09; chưa nối truy vấn cross-table động trong scheduler |
| **DQ-07** | Referential Integrity (`orphan_rate`) | **`NOT_CONNECTED`** | `N/A` | Đã có detector/benchmark SP-09; chưa nối SQL JOIN khóa ngoại động |
| **DQ-08** | Distribution Drift (`PSI`) | **`NOT_CONNECTED`** | `N/A` | Đã có `detect.psi`; chưa thu histogram phân phối định kỳ từ `MultiDBConnector` |
| **DQ-09** | Schema Drift (`STATE_DIFF`) | **`NOT_CONNECTED`** | `N/A` | Đã có `detect.classify_schema_diff`; scheduler chưa định kỳ so sánh `schema_snapshot` |
| **DQ-10** | Pipeline / Batch 126M ETA | **`CONNECTED_VERIFIED`** | **PASS** | `ReadOnlyMetricCollector` -> `dq_ew.Engine` ETA (`status=WARN`, `eta=255.69m > 240m`) |
| **DQ-11** | Reconciliation (`source vs target`) | **`CONNECTED_VERIFIED`** | **PASS** | `ReadOnlyMetricCollector` (`rpt_finance_m1_recon`, `status=FAIL`, lệch `2,25B`) |
| **DQ-12** | Lineage Impact & Cascade | **`CONNECTED_VERIFIED`** | **PASS** | `EnterpriseLineageAnalyzer` -> `spm05_incident.downstream_json` (`4` bảng downstream thật) |
| **DQ-13** | Timeliness (`late_arriving_rate`) | **`NOT_CONNECTED`** | `N/A` | Chưa nối SQL đếm bản ghi đến muộn / timestamp tương lai động |
| **DQ-14** | Segment Coverage (thiếu tỉnh) | **`CONNECTED_VERIFIED`** | **PASS** | `ReadOnlyMetricCollector` (`raw_customer_t01` mất tỉnh Lào Cai -> `FAIL`, đã sửa lỗi phụ `denominator=None`) |
| **DQ-15** | Cross-Metric Correlation | **`NOT_CONNECTED`** | `N/A` | Có `MultivariateDetector` trong `ml_layer.py`, chưa nối chu kỳ scheduler |
| **DQ-16** | Data Contract Enforcement | **`NOT_CONNECTED`** | `N/A` | Có contract validator offline, chưa nối contract registry runtime |

**Tổng kết 16 nhóm DQ:** **`8/16 CONNECTED_VERIFIED (8/8 PASS)`** · **`8/16 NOT_CONNECTED (công khai rõ ràng)`**.

---

## 3. Kiểm thử vòng đời E2E đầy đủ & Crash/Restart tại từng ranh giới

### 3.1. Vòng đời E2E khép kín (`test_03_full_e2e_lifecycle_source_to_manual_close_and_restart_persistence`)
Đã kiểm chứng xuyên suốt trên HTTP server thật (`127.0.0.1`) + SQLite trên đĩa:
1. **Source (Ngày 1 WARN)** → **Collector** → **Engine** → **Incident (`P3`, `DELIVERED`)**.
2. **Source (Ngày 2 FAIL)** → **Escalation (`P3 -> P1`)**, bằng chứng gốc bất biến (`0.025`), lưu occurrence kỳ 2.
3. **Notification Escalation:** Kênh chính `oncall_chat` trả **HTTP 503** → Outbox & Incident phản ánh **`RETRY_PENDING`** (không `DELIVERED` giả!) → thử lại chuyển **fallback `email` OK** → cập nhật **`DELIVERED`**.
4. **AI Advisor** (`POST /api/v2/incidents/{id}/ai-diagnose`, chỉ đọc dựa trên bằng chứng) → **HITL Plan** (`POST /plans` bởi DE) → chặn tự duyệt (`403`) → **Data Owner phê duyệt (`200`)**.
5. **Sửa nguồn + Watermark mới** → **Remeasurement** (`verify_incident_recovery` → `RECOVERED`, `auto_closed=False`, không tự đóng theo `Q-59`).
6. **Downstream Verification:** thiếu downstream bị chặn `400` → xác nhận đủ downstream → **Manual Close (`200 RESOLVED`)**.
7. **Full Process Restart:** khởi động lại tiến trình với cùng DB trên đĩa → xác nhận sự cố `RESOLVED`, `priority=P1`, `len(escalation_history)==1`, `original_evidence` bất biến & audit đầy đủ.

### 3.2. Kiểm thử Crash/Restart & Vệ sinh mã nguồn
- **Crash sau commit escalation `P3->P1`, trước khi đẩy Outbox (`test_04`):** `recover_interrupted_runs()` bù đúng 1 thông báo escalation có `idempotency_key` `esc-*`; gọi `reconcile_pending_outbox()` lần 2 sinh `0` bản trùng.
- **Setup Wizard 10 bước (`test_01`):** kiểm chứng HTTP `GET /api/v2/setup-wizard` & `POST /api/v2/setup-wizard/step/1..10`, gồm validation `400` khi truyền secret trần ở bước 1 và SLA ngoài biên ở bước 6 + retry `200`, và xác minh `config_center_view.js` / `incident_view.js` có `0` thuộc tính inline `onclick="..."` và `style="..."`.
- **Toàn vẹn thư mục đóng băng:** `0` thay đổi trong `dq_ew/`, `live_lab/`, `benchmarks/*`.
