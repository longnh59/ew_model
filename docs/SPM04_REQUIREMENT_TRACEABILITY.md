# SP-M04 — Ma Trận Truy Vết Yêu Cầu (Requirement Traceability Matrix)

- **Nguyên tắc kiểm chứng (Agent 1):** Không đánh dấu đã triển khai chỉ vì có tên trong tài liệu, cấu hình hay tên class. Mọi trạng thái đều dẫn chứng trực tiếp tới `file:line`, hàm/lớp, test case và kết quả chạy thực tế trên baseline `09bd12c` (`246/246 PASS`).
- **Thang trạng thái:** `IMPLEMENTED_AND_TESTED` | `IMPLEMENTED_NOT_TESTED` | `PARTIAL` | `MISSING` | `PENDING_BUSINESS_DECISION` | `OUT_OF_SCOPE`.

---

## 1. Ma Trận Đầy Đủ 55 Use Case (`UC-01..UC-55`)

| UC | Nhóm | Chức năng nghiệp vụ | File:Dòng & Hàm/Lớp thực tế | Test Case xác minh | Trạng thái trước SP-M04 | Khoảng trống / Ghi chú |
|---|---|---|---|---|---|---|
| UC-01 | F-01 | Tính điểm 5 tiêu chí & xếp Tier | `dq_ew/engine.py:140,283` (`score_downstream_count`, `Engine.tier`), `live_lab/config_store.py` | `test_doc.py::test_T10_tier`, `test_config_api.py::test_CFG01`, `test_POL10` | `IMPLEMENTED_AND_TESTED` | Chờ duyệt `Q-43.1..3` |
| UC-02 | F-01 | Quy tắc bắt buộc Tier (regulator/core/upstream) | `dq_ew/engine.py:283-298` (`Engine.tier`) | `test_doc.py::test_T10_tier`, `test_config_api.py::test_CFG01` | `IMPLEMENTED_AND_TESTED` | Định nghĩa core/regulator chờ `Q-43.4` |
| UC-03 | F-01 | Chủ sở hữu xác nhận & ghi đè Tier | `live_lab/config_store.py` (`upsert_table`, `confirm_tier`, `list_tables`) | `test_config_api.py::test_POL08`, `test_POL09`, `test_flow.py::test_POL01_POL08` | `PARTIAL` | `UC-03.O2` chưa chặn sinh monitor trước khi xác nhận Tier |
| UC-04 | F-02 | Sinh bộ monitor theo ma trận Tier | `dq_ew/monitors.csv` (55 monitor), `dq_ew/engine.py:218-235` | `test_doc.py::test_T10_tier`, `test_flow.py::test_FIX05` | `PARTIAL` | Nạp tĩnh từ `monitors.csv`; chưa tự sinh động theo Tier khi xác nhận bảng mới |
| UC-05 | F-02 | Thay đổi Tier → sinh lại monitor | `live_lab/config_store.py` (`upsert_table`), `dq_ew/engine.py:283` | `test_config_api.py::test_POL09` | `PARTIAL` | Đánh dấu review khi đổi lineage; chưa tự tái sinh tập monitor theo `SM-01.T7` |
| UC-06 | F-02 | Chuyển `SHADOW` → `Hoạt động` khi đủ điểm | `dq_ew/engine.py:641-665,703-752,851` (`state`, `set_state`, `_eval`) | `test_doc.py::test_T11_shadow`, `test_improvements.py::test_05` | `IMPLEMENTED_AND_TESTED` | Ngưỡng metric không theo thứ chờ `Q-40` |
| UC-07 | F-02 | Hạ `Hoạt động` → `SHADOW` khi báo động giả kéo dài | `dq_ew/engine.py:667-701` (`_compute_monitor_stats`, `shadow_back`) | `test_doc.py::test_T11_shadow`, `test_flow.py::test_FIX05` | `IMPLEMENTED_AND_TESTED` | Ngưỡng chính thức chờ `Q-39` |
| UC-08 | F-02 | Thay đổi schema → reset baseline & về `SHADOW` | `dq_ew/engine.py:1208-1241` (`STATE_DIFF`, `reset_columns`) | `test_doc.py::test_T12_schema_reset`, `test_spm02_seasonality_drift_schema.py::test_05` | `IMPLEMENTED_AND_TESTED` | Đầy đủ cả legacy và SP-M02 `classify_schema_diff` |
| UC-09 | F-03 | Điều phối thu định kỳ K-01 | `live_lab/scheduler.py` (`run_cycle`), `datamind_deploy/dags/` | `test_flow.py::test_FIX05`, `test_datamind.py::test_airflow_dags_syntax` | `IMPLEMENTED_AND_TESTED` | Offline scheduler + Airflow DAG syntax verified |
| UC-10 | F-03 | Điều phối độ kịp thời / SLA K-03, LW-03 | `dq_ew/monitors.csv:7-12`, `dq_ew/engine.py:1203` | `test_doc.py::test_T2_eta_vi_du_1`, `test_extensions.py::test_T21` | `IMPLEMENTED_AND_TESTED` | Bao phủ `FR01..FR04` |
| UC-11 | F-03 | Kích hoạt theo sự kiện / schema K-02, MET-09 | `dq_ew/engine.py:1208-1241`, `live_lab/scheduler.py` | `test_doc.py::test_T12_schema_reset` | `PARTIAL` | Chạy theo polling/replay; chưa có event listener nguồn thực (offline) |
| UC-12 | F-03 | Hàng đợi tính lại (recompute queue) | `dq_ew/engine.py:1547-1569` (`replay`), `dq_ew/catalog_adapter.py` | `test_extensions.py::test_T20_catalog_adapter_and_recompute_queue` | `IMPLEMENTED_AND_TESTED` | Kiểm chứng qua `test_T20` |
| UC-13 | F-04 | Thu metric theo dialect SQL push-down | `dq_ew/db_adapters.py:38-573` (7 dialects), `dq_ew/collect_s2.py:20-90` | `test_multi_db_domains.py::test_01`, `test_extensions.py::test_T21` | `IMPLEMENTED_AND_TESTED` | Hỗ trợ 7 dialect SQL push-down |
| UC-14 | F-04 | Thu metric không tải toàn bộ bảng vào RAM | `dq_ew/db_adapters.py:745-865` (`fetch_day_sqlite_points`), `dq_ew/collect_s2.py` | `test_improvements.py::test_10`, `test_extensions.py::test_T21` | `IMPLEMENTED_AND_TESTED` | Dùng truy vấn tổng hợp `COUNT/SUM/AVG` |
| UC-15 | F-04 | Thu nhóm K-05 (MET-18, MET-28, MET-31) | `live_lab/scheduler.py` (`--mode k05`), `dq_ew/monitors.csv:36,51,54` | `test_flow.py::test_FIX06_k05_mode_collects_met28` | `IMPLEMENTED_AND_TESTED` | Ghi nhận `MET-28` access volume |
| UC-16 | F-04 | Nạp bù lịch sử K-06 (`SM-01.T1/T3`) | `live_lab/domains.py` (backfill), `dq_ew/engine.py:1547` | `test_multi_db_domains.py::test_03` | `PARTIAL` | Chưa có trạng thái tường minh `NapBu` tách khỏi `SHADOW` trong `monitor_state` |
| UC-17 | F-04 | Giới hạn tài nguyên truy vấn nguồn (`POL-07`) | `dq_ew/db_adapters.py:636-743` (`run_with_source_limits`), `live_lab/collect_local.py` | `test_extensions.py::test_POL07`, `test_flow.py::test_POL07` | `PARTIAL` | Đạt O2–O5 (max 2 concurrent, 300s timeout, bỏ Tier 4); O1 giới hạn RAM chờ `Q-55.4` |
| UC-18 | F-05 | Lưu điểm đo theo khóa & đánh dấu lần chốt | `dq_ew/engine.py:606-633` (`ingest`, `finalize`) | `test_doc.py::test_T1`, `test_extensions.py::test_T23` | `IMPLEMENTED_AND_TESTED` | Lưu theo `(table, col, metric, segment, observed_for)` |
| UC-19 | F-05 | Cờ loại trừ (lễ, sự cố đã xác nhận, nạp bù) | `dq_ew/engine.py:467-581,768-781,1414-1440` (`learn_rows`, `close`) | `test_doc.py::test_T6_close_excludes`, `test_extensions.py::test_T24`, `test_spm02_holiday_calendar.py` | `IMPLEMENTED_AND_TESTED` | Bao phủ lễ, bảo trì và đóng sự cố |
| UC-20 | F-05 | Cửa sổ ổn định (settle window) | `dq_ew/engine.py:846-850` (`settle_minutes`) | `test_extensions.py::test_T23_settle_window_blocks_statistical_allows_static` | `IMPLEMENTED_AND_TESTED` | Chặn thống kê, cho phép rule tĩnh |
| UC-21 | F-06 | Phát hiện bằng quy tắc cố định (`RULE`/`STATE_DIFF`) | `dq_ew/detect.py:114-128`, `dq_ew/rules_validator.py:126-424`, `dq_ew/engine.py:1203-1241` | `test_doc.py::test_T8,T12`, `test_extensions.py::test_T18` | `IMPLEMENTED_AND_TESTED` | Đạt O1–O7; ngưỡng chính thức chờ `Q-51` |
| UC-22 | F-07 | Phát hiện biến động số hàng `LW-01` (`MAD`/`HW`/`STL`) | `dq_ew/detect.py:18-32,235-467`, `dq_ew/engine.py:868-956` | `test_doc.py::test_T1,T9`, `test_extensions.py::test_T13`, `test_spm02_seasonality_drift_schema.py` | `IMPLEMENTED_AND_TESTED` | Có calendar-aware HW & OOS STL |
| UC-23 | F-07 | Phát hiện tăng tỷ lệ NULL `LW-06` (`MAD`) | `dq_ew/detect.py:18-32`, `dq_ew/engine.py:868-915` | `test_doc.py::test_T1_mad_vi_du_2`, `test_improvements.py::test_04` | `IMPLEMENTED_AND_TESTED` | Khớp chính xác Ví dụ 2 Báo cáo gốc |
| UC-24 | F-07 | Quy tắc `MAD = 0` → dùng `1.2533·mean|x-m|` | `dq_ew/detect.py:10-16` (`robust_sigma`) | `test_doc.py::test_T1`, `test_improvements.py::test_04` | `IMPLEMENTED_AND_TESTED` | Có xử lý `s == 0` |
| UC-25 | F-07 | Mẫu số dưới ngưỡng tối thiểu → `SKIP` (`Q-56`) | `dq_ew/engine.py:854-857` (`min_denominator`) | `test_doc.py::test_T1`, `test_config_api.py::test_CFG04` | `IMPLEMENTED_AND_TESTED` | Giá trị chính thức chờ `Q-41` |
| UC-26 | F-07 | Bất thường theo phân đoạn tỉnh `LW-02` | `dq_ew/engine.py:801-830` (`pooled_sigma`), `dq_ew/monitors.csv:6` | `test_doc.py::test_T3_lao_cai` | `IMPLEMENTED_AND_TESTED` | Khớp Tình huống 2 Lào Cai |
| UC-27 | F-07 | Độ kịp thời `LW-03` (`MET-05..07`) | `dq_ew/monitors.csv:7-12`, `dq_ew/engine.py:868,1203` | `benchmarks/early_warning/test_benchmark.py` | `IMPLEMENTED_AND_TESTED` | Mở rộng thêm watermark/lịch ở SP-M04 `DQ-01` |
| UC-28 | F-07 | Dự báo trễ batch `LW-04` (`ETA` / Hybrid / Uncertainty) | `dq_ew/detect.py:79-96`, `dq_ew/eta_strategy.py`, `dq_ew/eta_uncertainty.py`, `dq_ew/engine.py:988-1192` | `test_doc.py::test_T2`, `test_spm02_hybrid_eta.py`, `test_spm02_1_*`, `test_spm03_*` | `IMPLEMENTED_AND_TESTED` | Quyết định `Q-48/59/61` chờ duyệt |
| UC-29 | F-07 | Chậm dần thời gian chạy job `LW-05` (`CUSUM`) | `dq_ew/detect.py:35-59`, `dq_ew/engine.py:958-972` | `test_doc.py::test_T5_cusum_drift`, `test_spm02_seasonality_drift_schema.py::test_03` | `IMPLEMENTED_AND_TESTED` | Ngưỡng lineage chờ `Q-49` |
| UC-30 | F-07 | Trượt dần tỷ lệ NULL `LW-07` (`CUSUM`) | `dq_ew/detect.py:35-59`, `dq_ew/monitors.csv:18,20` | `test_doc.py::test_T5_cusum_drift`, `test_improvements.py::test_06` | `IMPLEMENTED_AND_TESTED` | Hỗ trợ `recovery_reset_n` |
| UC-31 | F-07 | Biến động tổng/trung bình & đối soát `LW-08` | `dq_ew/monitors.csv:24-27,35`, `dq_ew/engine.py:868,1203` | `test_doc.py::test_T8_coverage` | `PARTIAL` | Đối soát trước SP-M04 chỉ là `RULE` float đơn giản; mở rộng `Decimal` đa tầng ở Agent 5 |
| UC-32 | F-07 | Trượt phân phối danh mục `LW-09` (`PSI`) | `dq_ew/detect.py:62-77`, `dq_ew/engine.py:974-986` | `test_doc.py::test_T4_psi` | `IMPLEMENTED_AND_TESTED` | Gộp nhóm `< 1%` vào `"Khác"` |
| UC-33 | F-07 | Bất thường tỷ lệ join/filter `LW-10` (`MET-18`) | `dq_ew/monitors.csv:36-37`, `dq_ew/engine.py:868,1203` | `test_doc.py::test_T8_coverage` | `IMPLEMENTED_AND_TESTED` | Bao phủ `join_dvhc` và `filter_hop_le` |
| UC-34 | F-07 | Dự báo cạn dung lượng `LW-11` (`DAYS_LEFT`) | `dq_ew/detect.py:98-111`, `dq_ew/engine.py:1193-1201` | `test_doc.py::test_T8_coverage`, `benchmarks/early_warning/test_benchmark.py` | `IMPLEMENTED_AND_TESTED` | Cửa sổ 7 & 30 ngày |
| UC-35 | F-07 | Nới dải / độ nhạy theo Tier (`k_fail`) | `dq_ew/engine.py:833-834` (`k_fail`), `dq_ew/defaults.json:3` | `test_doc.py::test_T10_tier` | `IMPLEMENTED_AND_TESTED` | Chờ xác nhận `Q-42` |
| UC-36 | F-08 | Mở sự cố sau `consecutive_n` kỳ bất thường | `dq_ew/engine.py:1268-1279` (`_handle`) | `test_doc.py::test_T2,T5`, `test_spm02_1_engine_parity.py::test_02` | `IMPLEMENTED_AND_TESTED` | Giá trị từng monitor chờ `Q-46` |
| UC-37 | F-08 | Gom nhiều cảnh báo cùng bảng/kỳ thành 1 sự cố | `dq_ew/engine.py:1292-1307` (`_handle`) | `test_doc.py::test_T7_lineage`, `test_flow.py::test_incident_attach_window` | `IMPLEMENTED_AND_TESTED` | Giữ mức ưu tiên cao nhất |
| UC-38 | F-08 | Gom sự cố con theo lineage, không gửi trùng | `dq_ew/engine.py:1309-1323`, `datamind_deploy/om_offline_sync.py` | `test_doc.py::test_T7_lineage`, `test_sp03_integration_sync.py::test_01` | `IMPLEMENTED_AND_TESTED` | Mở rộng 50 bảng + vòng lặp ở Agent 6; `Q-54` chờ duyệt |
| UC-39 | F-08 | Quy tắc 2 kỳ đo (`max_attach_periods`) | `dq_ew/engine.py:1288-1307` | `test_flow.py::test_incident_attach_window`, `test_extensions.py::test_T22` | `IMPLEMENTED_AND_TESTED` | Tính từ `first_anomaly_at` |
| UC-40 | F-08 | Ma trận ưu tiên `Severity × Tier` + `big_deviation` | `dq_ew/engine.py:1280-1283`, `dq_ew/policy.json:15-21` | `test_doc.py::test_T10_tier` | `IMPLEMENTED_AND_TESTED` | Chờ phê duyệt `Q-44.1` |
| UC-41 | F-08 | Vòng đời sự cố 4 trạng thái & lý do đóng | `dq_ew/engine.py:1399-1440` (`ack`, `assign`, `close`) | `test_extensions.py::test_T19`, `test_flow.py::test_FIX08` | `IMPLEMENTED_AND_TESTED` | Quy tắc nhảy/lùi trạng thái chờ `Q-53` |
| UC-42 | F-09 | Định tuyến thông báo, digest, retry, chống PII (`POL-02..05`) | `dq_ew/engine.py:109-138,300-324`, `live_lab/scheduler.py`, `datamind_deploy/delivery_reliability.py` | `test_flow.py::test_POL02,test_POL03_POL04_POL05`, `test_spm03_notification_reliability.py` | `PARTIAL` | Đạt offline O1, O3–O7; kênh thật/danh sách trực chờ `Q-58.*` |
| UC-43 | F-09 | Gắn nhãn `"chưa đủ dữ liệu"` khi mở P1 (`POL-01`/`Q-57`) | `datamind_deploy/notifiers.py`, `live_lab/scheduler.py`, `live_lab/web_app.py` | `test_flow.py::test_FIX07`, `test_POL01_POL08` | `IMPLEMENTED_AND_TESTED` | Đã chốt `Q-57` (gắn nhãn, không chặn) |
| UC-44 | F-10 | Phản hồi đóng sự cố → cập nhật loại trừ / học lại | `dq_ew/engine.py:1414-1450` (`close`, `auto_label`) | `test_doc.py::test_T6_close_excludes` | `IMPLEMENTED_AND_TESTED` | Loại trừ điểm của sự cố đã xác nhận |
| UC-45 | F-10 | Lịch nghiệp vụ ngày lễ & bảo trì khai báo trước | `dq_ew/engine.py:446-581` (`classify_calendar_regime`, `_eval_holiday_safety`, `is_in_maintenance`) | `test_extensions.py::test_T24`, `test_spm02_holiday_calendar.py` | `IMPLEMENTED_AND_TESTED` | Ngưỡng lễ chính thức chờ `Q-52` |
| UC-46 | F-11 | ML `AlertClassifier` (không hạ P1) | `dq_ew/ml_layer.py:76-143`, `dq_ew/engine.py:1327-1335,1605-1634` | `test_extensions.py::test_T14_ml_alert_classifier_and_p1_guard` | `IMPLEMENTED_AND_TESTED` | Bật/tắt chính thức chờ `Q-50` |
| UC-47 | F-11 | ML `MultivariateDetector` (chỉ Tier 1) | `dq_ew/ml_layer.py:145-201`, `dq_ew/engine.py:1586-1602,1636-1651` | `test_extensions.py::test_T15_ml_multivariate_tier1_only` | `IMPLEMENTED_AND_TESTED` | Mở rộng cross-metric không cần ML ở Agent 3 |
| UC-48 | F-11 | ML `CrossSeriesForecaster` & `MLEtaPredictor` shadow gating | `dq_ew/ml_layer.py:203-301`, `dq_ew/engine.py:1653-1690` | `test_extensions.py::test_T16,T17` | `IMPLEMENTED_AND_TESTED` | Điều kiện kích hoạt chờ `Q-50` |
| UC-49 | F-12 | Tích hợp Catalog / OpenMetadata (offline contract) | `datamind_deploy/openmetadata_adapter.py`, `om_iam_catalog.py`, `om_offline_sync.py` | `test_datamind.py`, `test_sp02_iam_catalog.py`, `test_sp03_integration_sync.py` | `PARTIAL` | Đã kiểm chứng offline; xác nhận thực với OM DEV chờ SP-06 |
| UC-50 | F-13 | Giao diện theo dõi chuỗi & dải dự báo một monitor | `live_lab/web_app.py`, `live_lab/ui_template.html` | `test_flow.py::test_UI02,UI05`, `test_sp05c_ui_ux.py` | `IMPLEMENTED_AND_TESTED` | Đóng băng UI trong SP-M04 |
| UC-51 | F-13 | Giao diện cảnh báo & sự cố theo bảng | `live_lab/web_app.py`, `datamind_deploy/om_e2e_service.py` | `test_flow.py::test_UI02,UI_shift_*`, `test_sp05c_ui_ux.py` | `IMPLEMENTED_AND_TESTED` | Đóng băng UI trong SP-M04 |
| UC-52 | F-14 | Kịch bản E2E Tình huống 1: batch nạp trễ | `dq_ew/engine.py:988-1192`, `datamind_deploy/om_e2e_service.py` | `test_doc.py::test_T2_eta_vi_du_1`, `test_sp05b_e2e_workspace.py` | `IMPLEMENTED_AND_TESTED` | Đạt phát hiện lúc 02:30, không cần job fail |
| UC-53 | F-14 | Kịch bản E2E Tình huống 2: 1 tỉnh mất dữ liệu 7 ngày | `dq_ew/engine.py:801-830`, `dq_ew/monitors.csv:6` | `test_doc.py::test_T3_lao_cai` | `IMPLEMENTED_AND_TESTED` | Tổng toàn quốc không báo giả |
| UC-54 | F-14 | Kịch bản E2E nguồn đổi tên cột: 4 tín hiệu → 1 sự cố | `dq_ew/engine.py:1208-1322` | `test_doc.py::test_T7_lineage,test_T12_schema_reset` | `IMPLEMENTED_AND_TESTED` | Đủ 4 tín hiệu gom 1 gốc + reset baseline |
| UC-55 | F-08 | Quá hạn tiếp nhận, quá hạn xử lý & chuyển cấp (`POL-06`) | `dq_ew/engine.py:1452-1545` (`refresh_incident_flags`) | `test_extensions.py::test_POL06_UC55_overdue_and_escalation` | `IMPLEMENTED_AND_TESTED` | Người nhận chuyển cấp chờ `Q-44.6` |

---

## 2. Ma Trận 6 State Machine (`SM-01..SM-06`)

| SM | Đối tượng | Các chuyển trạng thái | Mã nguồn kiểm chứng | Test xác minh | Trạng thái |
|---|---|---|---|---|---|
| **SM-01** | Vòng đời monitor | `T1..T8` (Nạp bù, SHADOW, Hoạt động, hạ SHADOW, Schema reset, đổi Tier, Xóa) | `dq_ew/engine.py:641-752,1229-1240` | `test_T11_shadow`, `test_T12_schema_reset`, `test_FIX05` | `PARTIAL` (`T1/T3` chưa tách cột trạng thái `NapBu` riêng; `T7` chưa tự sinh lại monitor) |
| **SM-02** | Điểm đo & kỳ dữ liệu | `T1..T7` (Kỳ chưa đóng, chốt, lễ/sự cố loại trừ, reset baseline, >12 điểm) | `dq_ew/engine.py:606-633,768-787,846-850` | `test_T6`, `test_T23`, `test_T24`, `test_spm02_holiday_calendar` | `IMPLEMENTED_AND_TESTED` |
| **SM-03** | Kết quả đánh giá | `T1..T4` (`PASS`, `WARN`, `FAIL`, `SKIP` khi mẫu số nhỏ) | `dq_ew/detect.py`, `dq_ew/engine.py:854-1242` | `test_T1..T12`, `test_spm02_*`, `test_spm03_*` | `IMPLEMENTED_AND_TESTED` |
| **SM-04** | Vòng đời sự cố | `T1..T9` (Mới, Con, Gắn 2 kỳ, Tiếp nhận, Giao, Đóng, Quá hạn, Chuyển cấp) | `dq_ew/engine.py:1268-1545`, `datamind_deploy/om_offline_sync.py` | `test_T7`, `test_T19`, `test_POL06`, `test_sp05b_sync_hardening` | `IMPLEMENTED_AND_TESTED` (`Q-53/54` chờ duyệt) |
| **SM-05** | Nguy cơ trễ batch (`LW-04`) | `T1..T7` (Đúng hạn, Có nguy cơ, Mở sự cố, Cập nhật, Gắn nhãn P1, Đóng, Hết nguy cơ) | `dq_ew/engine.py:988-1192`, `dq_ew/eta_strategy.py`, `dq_ew/batch_lifecycle.py` | `test_T2`, `test_spm02_1_*`, `test_spm03_*` | `IMPLEMENTED_AND_TESTED` (`Q-59/61` chờ duyệt) |
| **SM-06** | Tier của bảng | `T1..T4` (Đề xuất, Xác nhận, Đổi tiêu chí/lineage, Review sau 90 ngày) | `dq_ew/engine.py:283`, `live_lab/config_store.py` | `test_T10`, `test_POL08`, `test_POL09`, `test_POL10` | `PARTIAL` (`T2` chưa chặn sinh monitor trước xác nhận) |

---

## 3. Ma Trận 10 Chính Sách Vận Hành (`POL-01..POL-10`)

| POL | Khóa `policy.json` | Thành phần mã | Test xác minh | Trạng thái | Quyết định Q chờ |
|---|---|---|---|---|---|
| POL-01 | `p1_label_downstream`, `channels.P1` | `datamind_deploy/notifiers.py`, `live_lab/scheduler.py`, `live_lab/web_app.py` | `test_flow.py::test_FIX07`, `test_POL01_POL08` | `IMPLEMENTED_AND_TESTED` | `Q-57` đã chốt |
| POL-02 | `notify_retry` | `live_lab/scheduler.py`, `datamind_deploy/delivery_reliability.py` | `test_flow.py::test_POL02`, `test_spm03_notification_reliability.py` | `IMPLEMENTED_AND_TESTED` | `Q-58.7` (`fallback_channel=null`) |
| POL-03 | `notify_schedule` | `live_lab/scheduler.py`, `datamind_deploy/notifiers.py` | `test_flow.py::test_POL03_POL04_POL05` | `IMPLEMENTED_AND_TESTED` | `Q-58.4` danh sách nhận |
| POL-04 | `notify_content` | `dq_ew/engine.py:109-138` (`sanitize_notification_*`) | `test_flow.py::test_POL03_POL04_POL05` | `IMPLEMENTED_AND_TESTED` | `R-25` |
| POL-05 | `notify_recipients_by_tier` | `dq_ew/engine.py:300-324` (`resolve_notification_recipients`) | `test_flow.py::test_POL03_POL04_POL05` | `PARTIAL` | `Q-58.5` (`downstream_owner`) |
| POL-06 | `escalation` | `dq_ew/engine.py:1452-1545` (`refresh_incident_flags`) | `test_extensions.py::test_POL06_UC55` | `IMPLEMENTED_AND_TESTED` | `Q-44.6` (`to=null`) |
| POL-07 | `source_limits` | `dq_ew/db_adapters.py:636-743`, `live_lab/collect_local.py` | `test_extensions.py::test_POL07`, `test_flow.py::test_POL07` | `PARTIAL` | `Q-55.1/2/4` |
| POL-08 | `tier_override` | `live_lab/config_store.py` (`upsert_table`) | `test_config_api.py::test_POL08` | `IMPLEMENTED_AND_TESTED` | `Q-43.5` người được ghi đè |
| POL-09 | `tier_review` | `live_lab/config_store.py` (`list_tables`, `confirm_tier`) | `test_config_api.py::test_POL09` | `IMPLEMENTED_AND_TESTED` | `Q-43.7` tự đặt 90 ngày |
| POL-10 | `tier_rubric` | `dq_ew/engine.py:140` (`score_downstream_count`) | `test_config_api.py::test_POL10` | `IMPLEMENTED_AND_TESTED` | `Q-43.2` tự đặt |

---

## 4. Kiểm Kê Nhanh Detector, Metric & Integration Adapter Hiện Có

- **9 phương pháp core (`dq_ew/detect.py`):** `MAD`, `HOLT_WINTERS`, `STL`, `CUSUM`, `PSI`, `ETA`, `DAYS_LEFT`, `RULE`, `STATE_DIFF` — đều đã nối trong `dq_ew/engine.py:868-1242` và có test.
- **4 thành phần ML (`dq_ew/ml_layer.py`):** `AlertClassifier`, `MultivariateDetector`, `CrossSeriesForecaster`, `MLEtaPredictor` — đều đã nối có điều kiện và có test (`test_T14..T17`).
- **4 module SP-M02..M03 ETA & Contracts (`dq_ew/`):** `eta_strategy.py`, `eta_contracts.py`, `batch_lifecycle.py`, `expected_total.py`, `eta_uncertainty.py` — tất cả bảo vệ bằng cờ `false` mặc định.
- **55 monitor (`dq_ew/monitors.csv`):** phủ `MET-01..MET-31` và `LOAD_PROGRESS`.
- **6 adapter/service tích hợp offline (`datamind_deploy/`):** `openmetadata_adapter.py`, `om_iam_catalog.py`, `om_offline_sync.py`, `om_e2e_service.py`, `om_ai_advisor.py`, `delivery_reliability.py`.
