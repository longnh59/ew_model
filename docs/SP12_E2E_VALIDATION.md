# SP-12 — Báo cáo Kiểm thử Xuyên suốt E2E 16 Nhóm DQ & Bền vững Vận hành

**Tệp kiểm thử chính:**
- `datamind_deploy/test_sp12_deployment_f92_f95.py` (4 ca kiểm thử Phase 0: F-92..F-95)
- `datamind_deploy/test_sp12_multi_db_connector.py` (6 ca kiểm thử Agent 6: 7 dialect MultiDBConnector)
- `datamind_deploy/test_sp12_16dq_e2e_matrix.py` (4 ca kiểm thử Agent 7 & Agent 8: 16 DQ × 6 trạng thái = 96 ca runtime thật + 9 sub-rule + Wizard 10 bước HTTP + Resilience)

---

## 1. Kết quả Kiểm chứng 16 Nhóm DQ × 6 Trạng thái (96/96 Ca Runtime Thật)

Mỗi nhóm `DQ-01..DQ-16` trong `test_01_all_16_dq_dimensions_x_6_states_full_live_e2e` **KHÔNG dùng fixture tĩnh và KHÔNG gọi tắt detector**, mà đi xuyên suốt chuỗi runtime thật:
`save_monitor -> MultiDBConnector (SQLite read-only push-down) -> SP07MonitoringScheduler -> dq_ew.Engine -> spm05_incident -> Outbox Notification -> Owner Resolution -> Source DB Recovery Mutation (watermark mới hơn) -> remeasure_incident -> verify_incident_recovery -> close_incident (manual close) -> audit_timeline` + đối chiếu **Engine vs Runtime Parity**.

| Nhóm DQ | Healthy | Warning | Failure (+Incident & Outbox) | Missing Data | Source Unavailable | Recovery -> Manual Close -> Audit | Engine/Runtime Parity |
|---|---|---|---|---|---|---|---|
| **DQ-01** Freshness | `PASS` | `WARN` | `FAIL` (`INC-*` + Outbox) | `INSUFFICIENT_DATA` | `UNAVAILABLE` | `RESOLVED` + Audit | Khớp 100% |
| **DQ-02** Volume | `PASS` | `WARN` | `FAIL` (`INC-*` + Outbox) | `INSUFFICIENT_DATA` | `UNAVAILABLE` | `RESOLVED` + Audit | Khớp 100% |
| **DQ-03** Completeness | `PASS` | `WARN` | `FAIL` (`INC-*` + Outbox) | `INSUFFICIENT_DATA` | `UNAVAILABLE` | `RESOLVED` + Audit | Khớp 100% |
| **DQ-04** Uniqueness | `PASS` | `WARN` | `FAIL` (`INC-*` + Outbox) | `INSUFFICIENT_DATA` | `UNAVAILABLE` | `RESOLVED` + Audit | Khớp 100% |
| **DQ-05** Validity | `PASS` | `WARN` | `FAIL` (`INC-*` + Outbox) | `INSUFFICIENT_DATA` | `UNAVAILABLE` | `RESOLVED` + Audit | Khớp 100% |
| **DQ-06** Consistency | `PASS` | `WARN` | `FAIL` (`INC-*` + Outbox) | `INSUFFICIENT_DATA` | `UNAVAILABLE` | `RESOLVED` + Audit | Khớp 100% |
| **DQ-07** Ref. Integrity | `PASS` | `WARN` | `FAIL` (`INC-*` + Outbox) | `INSUFFICIENT_DATA` | `UNAVAILABLE` | `RESOLVED` + Audit | Khớp 100% |
| **DQ-08** Dist. Drift | `PASS` | `WARN` | `FAIL` (`INC-*` + Outbox) | `INSUFFICIENT_DATA` | `UNAVAILABLE` | `RESOLVED` + Audit | Khớp 100% |
| **DQ-09** Schema Drift | `PASS` | `WARN` | `FAIL` (`INC-*` + Outbox) | `INSUFFICIENT_DATA` | `UNAVAILABLE` | `RESOLVED` + Audit | Khớp 100% |
| **DQ-10** Pipeline ETA | `PASS` | `WARN` | `FAIL` (`INC-*` + Outbox) | `INSUFFICIENT_DATA` | `UNAVAILABLE` | `RESOLVED` + Audit | Khớp 100% |
| **DQ-11** Reconciliation | `PASS` | `WARN` | `FAIL` (`INC-*` + Outbox) | `INSUFFICIENT_DATA` | `UNAVAILABLE` | `RESOLVED` + Audit | Khớp 100% |
| **DQ-12** Lineage Impact | `PASS` | `WARN` | `FAIL` (`INC-*` + Outbox) | `INSUFFICIENT_DATA` | `UNAVAILABLE` | `RESOLVED` + Audit | Khớp 100% |
| **DQ-13** Timeliness | `PASS` | `WARN` | `FAIL` (`INC-*` + Outbox) | `INSUFFICIENT_DATA` | `UNAVAILABLE` | `RESOLVED` + Audit | Khớp 100% |
| **DQ-14** Segment Cov. | `PASS` | `WARN` | `FAIL` (`INC-*` + Outbox) | `INSUFFICIENT_DATA` | `UNAVAILABLE` | `RESOLVED` + Audit | Khớp 100% |
| **DQ-15** Cross-Metric | `PASS` | `WARN` | `FAIL` (`INC-*` + Outbox) | `INSUFFICIENT_DATA` | `UNAVAILABLE` | `RESOLVED` + Audit | Khớp 100% |
| **DQ-16** Data Contract | `PASS` | `WARN` | `FAIL` (`INC-*` + Outbox) | `INSUFFICIENT_DATA` | `UNAVAILABLE` | `RESOLVED` + Audit | Khớp 100% |

---

## 2. Lỗi Thực tế Đã Được Bộ Kiểm thử E2E Phát hiện và Sửa Ngay Trong SP-12

1. **URL route `discover` lệch trong UI Wizard (`monitor_gov_view.js`):** `test_03` gọi HTTP thật phát hiện route đúng là `POST /api/v2/config/databases/<id>/discover` (không phải `/api/v2/config/db-connections/...`) -> đã sửa đồng bộ trước khi commit.
2. **So sánh metadata `DQ-09` (`sp12_dq_collectors.py`):** `dq_ew.detect.classify_schema_diff` so sánh trực tiếp giá trị từng cột nên trường phụ `"pk"` gây `type_changed` giả và `non_breaking_additive_nullable` trả `PASS` thay vì `WARN` -> đã chuẩn hóa bản đồ `{col: type_str}` và nâng `non_breaking_additive_nullable` lên `WARN` theo `warn_on_non_breaking`.
3. **Truy vấn bảng sự cố `DQ-12` (`sp07_config_and_scheduler.py`):** nhánh `DQ-12` dùng tên bảng cũ `incidents` thay vì `spm05_incident` và `graph.downstreams` thay vì `lineage.traverse_downstream` -> đã sửa thống nhất hoàn toàn với `om_spm05_service.py`.

---

## 3. Kiểm thử Chuyên sâu Sub-Rule, Wizard 10 Bước & Bền vững Vận hành

- **9 sub-rule bổ sung (`test_02`):** `DQ-05` (`enum`, `format`, `regex`, `business_rule`, `conditional_required`), `DQ-06` (`column_compare`, `cross_table_compare`, `detail_vs_summary_sum`), `DQ-08` (`numeric_bins` PSI) — **9/9 PASS**.
- **Monitor Wizard 10 bước HTTP + Vệ sinh UI (`test_03`):** kiểm chứng `GET /api/v2/monitors` (16 dimensions, 32 templates, 7 dialect matrix, connections), `POST /api/v2/config/databases/<id>/discover`, chặn `raw_sql` với HTTP 400, chặn thiếu metric (`valid=False`), xem trước đủ `dialect_support` / `estimated_query_cost` / `downstream_impact`, lưu mặc định `SHADOW`, và 0 vi phạm `onclick=`/`onchange=`/`style=` trong `monitor_gov_view.js` — **PASS**.
- **Bền vững vận hành (`test_04`):** restart tiến trình giữ nguyên `rule_spec` và incident; 2 worker tranh cùng lease trả `SKIPPED_LOCKED` (0 trùng); escalation `WARN -> FAIL` trên `DQ-05` nâng cấp cùng incident lên `P1` không sinh bản trùng — **PASS**.
