# SP-M01.1 — Báo cáo Khắc phục Sai lệch Benchmark & Lỗi Tích hợp (F-32..F-38)

- **Repository:** `longnh59/ew_model`
- **Nhánh:** `feat/spm01-1-benchmark-validity-integration-fixes`
- **Base commit:** `a390d8351d80078dfb5733799f6d830b7b72348e`
- **Bất biến tuân thủ:** Không thay đổi thuật toán/ngưỡng trong `dq_ew/`; giữ nguyên `benchmarks/early_warning/` làm **baseline v1**; xây dựng **benchmark v2** tách biệt tại `benchmarks/early_warning_v2/`; không mở rộng UI, không dựng OpenMetadata/Docker, không kết nối Datamind, không merge `main`.

---

## 1. Tổng hợp 7 phát hiện (F-32 đến F-38) và kết quả khắc phục

| Mã | Nhóm | Vị trí gốc | Vấn đề tái hiện | Giải pháp tại SP-M01.1 | Regression Test | Trạng thái |
|---|---|---|---|---|---|---|
| **F-32** | Benchmark Validity | `benchmarks/early_warning/scenarios.py:960-1005` (`S28`) | Dùng kết quả tương lai `deadline_min = actual_finish - 35.0`. Với SLA cố định 240 phút (05:00), các seed v1 hoàn thành `210, 240, 210 phút` → **0 ca vượt hạn**. | Xây dựng `benchmarks/early_warning_v2/generators.py::generate_fixed_sla_batch` với `fixed_sla_minutes = 240.0` khai báo **trước khi sinh batch**; `breached_sla` tính sau hoàn thành; đủ 7 dạng batch (tuyến tính trễ/đúng hạn/sớm, sát hạn, đuôi chậm, đầu chậm phục hồi, treo giữa chừng). | `test_01_f32_no_deadline_derived_from_actual_finish_in_v2_source`, `test_02_f32_v1_s28_audit_confirms_zero_breaches_under_fixed_240m_sla`, `test_03_f32_fixed_sla_batch_archetypes_*` | **PASS** |
| **F-33** | Event-Level Metrics | `benchmarks/early_warning/metrics.py` | Chỉ đánh giá cấp scenario (nhị phân), che lấp pre-anomaly FP và post-recovery FP (ví dụ `S20` có 3 pre-anomaly FP + 1 TP nhưng chỉ hiện 1 TP ở cấp kịch bản). | Thiết kế bộ đánh giá **5 cấp** (`scenario`, `measurement`, `alert_event`, `incident`, `notification`) trên `RawMeasurementEvent`, tách rõ 10 nhãn (`TP`, `FP`, `TN`, `FN`, `PRE_ANOMALY_FP`, `LATE_DETECTION`, `EARLY_DETECTION`, `PREDICTIVE_WARNING`, `SKIPPED`, `UNKNOWN`). | `test_04_f33_s20_explicitly_reports_all_4_alert_events_3_pre_anomaly_fp_and_1_tp` | **PASS** |
| **F-34** | Unified Baseline Eval | `benchmarks/early_warning/runner.py:249-265` | Gán cứng `lead_time_min = 0.0`, `detection_delay_min = 0.0` cho baseline; không chạy chung hàm đánh giá sự kiện với EW Engine. | `benchmarks/early_warning_v2/baselines.py` phát cùng `RawMeasurementEvent` (có `score` liên tục để tính PR-AUC) và chạy qua đúng cùng `evaluators.py::classify_events` + `summarize_scenario_from_events`. | `test_05_zero_future_leakage_across_all_three_baselines`, `test_07_five_level_metrics_*` | **PASS** |
| **F-35** | Notification Accounting | `benchmarks/early_warning/metrics.py` | Mặc định `duplicate_alert_count = 0` cả với baseline/kịch bản không có hệ thống thông báo. | Tách rõ `notification_measured: bool`; các mô hình/kịch bản không đi qua tầng thông báo trả `null` (`None`) thay vì `0` giả tạo. | `test_07_five_level_metrics_*` (`assertIsNone(ft["level_5_notification"]["duplicate_notifications"])`) | **PASS** |
| **F-36** | Domain Lead Time & CI | `benchmarks/early_warning/metrics.py` | Gộp trung bình lead time giữa storage (ngày), drift (ngày), SLA batch (phút) thành 1 con số `17,109 phút`; không tách khoảng tin cậy theo đơn vị quan sát độc lập. | Tách riêng phân vị `P10 / P50 / P90` theo 4 miền (`sla_batch`, `storage_capacity`, `gradual_drift`, `reactive_anomalies`); tính Wilson 95% CI theo **48 mẫu kịch bản độc lập** tách riêng với độ lệch chuẩn qua **30 seed**. | `test_07_five_level_metrics_*`, `test_08_full_30_seed_artifacts_*` | **PASS** |
| **F-37** | Integration Sync | `datamind_deploy/om_e2e_service.py:626-629` | Nhánh `if corr_key in self.incident_meta: continue` bỏ qua hoàn toàn cập nhật priority (`P3 → P2 → P1`), downstream impacts và lifecycle sau lần sync đầu; thêm lỗi `om_offline_sync.py:643,1306` không phát thông báo chuyển cấp khi `status == "Success"`. | So sánh delta thực tế `(priority, downstream_ids, ew_status)` với trạng thái đã đồng bộ (`synced_*`), tăng `event_version += 1`, bảo toàn bất biến `original_evidence` & `remeasurement_evidence`, phát thông báo chuyển cấp duy nhất 1 lần (idempotent khi không đổi). | `datamind_deploy/test_spm01_1_integration_fixes.py::test_01_f37_*` | **PASS** |
| **F-38** | Injectable Clock & TTL | `datamind_deploy/om_e2e_service.py:1349` | Tự cộng `close_ts_ms = int(meta["last_ts_ms"]) + 60000`, làm vô hiệu kiểm tra TTL thực tế và không tách 5 mốc thời gian. | Bổ sung `SystemClock` & `FakeClock` tiêm vào `OfflineWorkspaceService(..., clock=clock)`; tách 5 mốc (`event_time_ms`, `ingestion_time_ms`, `processing_time_ms`, `verification_time_ms`, `close_time_ms`); kiểm thử biên TTL chính xác, hết hạn sau restart, lệch đồng hồ lùi (HTTP 400), kết quả đến muộn (HTTP 409), không cộng +60s. | `datamind_deploy/test_spm01_1_integration_fixes.py::test_02_f38_*` | **PASS** |

---

## 2. Chi tiết bằng chứng TDD trước / sau sửa cho F-37 & F-38

- **Trước sửa (`a390d83`):**
  - `test_01_f37`: **FAIL** (`AssertionError: 0 != 1 : F-37: Nâng cấp P3->P2 phải được đẩy sang OM qua outbox`).
  - `test_02_f38`: **ERROR** (`AttributeError: module 'om_e2e_service' has no attribute 'FakeClock'`).
- **Sau sửa (Commit `6843f64`):**
  - Cả `test_01_f37` (đồng bộ `P3 → P2 → P1`, cập nhật downstream, bảo toàn `original_evidence` và `remeasurement_evidence`, idempotent 0 thông báo trùng) và `test_02_f38` (biên TTL chính xác `600,000 ms`, quá hạn sau restart `600,001 ms`, clock skew lùi `-120,000 ms`, kết quả đến muộn `HTTP 409`, `close_time_ms == clock.now_ms()`) đều **PASS** cùng toàn bộ 78 test `datamind_deploy` cũ (**80/80 OK**).
