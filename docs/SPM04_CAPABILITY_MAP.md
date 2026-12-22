# SP-M04 — Bản Đồ Năng Lực Chất Lượng Dữ Liệu Doanh Nghiệp (DQ-01..DQ-16)

## 1. Sơ Đồ Bản Đồ Năng Lực (Enterprise Capability Map)

```mermaid
flowchart TB
    ROOT["Enterprise Data Quality Early Warning<br/>(16 DQ Dimensions)"]

    subgraph CORE["Core DQ Dimensions (Agent 2)"]
        DQ01["DQ-01 Freshness<br/>(EARLY_DETECTION / DETECTIVE)"]
        DQ02["DQ-02 Volume<br/>(EARLY_DETECTION)"]
        DQ03["DQ-03 Completeness<br/>(EARLY_DETECTION / DETECTIVE)"]
        DQ04["DQ-04 Uniqueness<br/>(DETECTIVE)"]
        DQ05["DQ-05 Validity<br/>(DETECTIVE / PREVENTIVE)"]
        DQ06["DQ-06 Consistency<br/>(DETECTIVE)"]
        DQ07["DQ-07 Referential Integrity<br/>(DETECTIVE)"]
    end

    subgraph STAT["Statistical & Cross-Metric (Agent 3)"]
        DQ08["DQ-08 Distribution Drift<br/>(EARLY_DETECTION)"]
        DQ14["DQ-14 Data Coverage<br/>(EARLY_DETECTION)"]
        DQ15["DQ-15 Cross-metric Anomaly<br/>(EARLY_DETECTION)"]
    end

    subgraph PLAT["Pipeline, Schema & Contract (Agent 4)"]
        DQ09["DQ-09 Schema Drift<br/>(PREVENTIVE / EARLY_DETECTION)"]
        DQ10["DQ-10 Pipeline Health<br/>(PREDICTIVE / EARLY_DETECTION)"]
        DQ13["DQ-13 Data Timeliness<br/>(EARLY_DETECTION / DETECTIVE)"]
        DQ16["DQ-16 Data Contract<br/>(PREVENTIVE / DETECTIVE)"]
    end

    subgraph BIZ["Reconciliation & Lineage Impact (Agents 5 & 6)"]
        DQ11["DQ-11 Business Reconciliation<br/>(DETECTIVE)"]
        DQ12["DQ-12 Lineage Impact & RCA<br/>(EARLY_DETECTION / IMPACT)"]
    end

    ROOT --> CORE
    ROOT --> STAT
    ROOT --> PLAT
    ROOT --> BIZ
```

---

## 2. Chuỗi Liên Kết Chuẩn Từ Nghiệp Vụ Đến Bằng Chứng Phục Hồi

`Business Capability -> Business Requirement -> DQ Dimension -> Metric -> Detector -> Monitor -> Incident -> Responsible Party -> Remediation -> Recovery Evidence`

| Mã DQ | Nhóm nghiệp vụ | Loại năng lực chính | Metric đại diện | Detector hiện có / mở rộng SP-M04 | Nguồn xác định Responsible Party | Điều kiện Recovery Evidence |
|---|---|---|---|---|---|---|
| **DQ-01** | Freshness (Độ tươi mới) | `EARLY_DETECTION` / `DETECTIVE` | `hours_since_last_load`, `load_interval`, `watermark_age`, `window_record_count` | `RULE`, `MAD` + `DQ_FRESHNESS` (Agent 2) | Owner bảng / Pipeline owner (`om_iam_catalog`) | Watermark tăng mới & độ trễ trở lại dưới ngưỡng SLA |
| **DQ-02** | Volume (Sản lượng) | `EARLY_DETECTION` | `rows_inserted`, `row_count`, `rows_changed`, `reload_count` | `MAD`, `HOLT_WINTERS`, `STL`, `CUSUM` + `DQ_VOLUME` (Agent 2) | Owner bảng & Data Engineering | Số dòng nạp kỳ sau nằm trong dải lịch sử theo lịch nghiệp vụ |
| **DQ-03** | Completeness (Độ đầy đủ) | `EARLY_DETECTION` / `DETECTIVE` | `null_rate`, `empty_string_rate`, `default_value_rate`, `missing_partitions`, `batch_completeness_ratio` | `MAD`, `CUSUM`, `RULE` + `DQ_COMPLETENESS` (Agent 2) | Owner bảng / Nguồn cấp dữ liệu | Tỷ lệ NULL/rỗng/mặc định giảm về ngưỡng; đủ partition & nhóm |
| **DQ-04** | Uniqueness (Tính duy nhất) | `DETECTIVE` | `duplicate_count`, `duplicate_rate`, `cross_partition_dup_count`, `retry_dup_count` | `RULE` + `DQ_UNIQUENESS` (Agent 2) | Pipeline owner / ETL team | Khử trùng xong & đo lại `duplicate_count == 0` (hoặc dưới ngưỡng) |
| **DQ-05** | Validity (Tính hợp lệ) | `DETECTIVE` / `PREVENTIVE` | `rule_fail_rate`, `format_fail_rate`, `range_fail_rate`, `domain_fail_rate`, `multi_col_fail_rate` | `RULE`, `rules_validator` + `DQ_VALIDITY` (Agent 2) | Data Steward / Source System Owner | Sửa bản ghi/rule nguồn & tỷ lệ lỗi quay về ngưỡng hợp lệ |
| **DQ-06** | Consistency (Tính nhất quán) | `DETECTIVE` | `cross_table_conflict_rate`, `state_conflict_rate`, `unit_currency_mismatch_count` | `DQ_CONSISTENCY` (Agent 2 — mới) | Domain Steward & Data Engineering | Không còn xung đột trạng thái/đơn vị giữa các bảng liên quan |
| **DQ-07** | Referential Integrity (Toàn vẹn tham chiếu) | `DETECTIVE` | `orphan_rate`, `missing_dim_count`, `expired_ref_rate`, `cardinality_violation_rate` | `RULE` + `DQ_REFERENTIAL` (Agent 2) | Master Data Steward / ETL owner | Nạp đủ dimension & đo lại `orphan_rate` đạt ngưỡng |
| **DQ-08** | Distribution Drift (Trượt phân phối) | `EARLY_DETECTION` | `category_distribution`, `numeric_profile` (`mean/p95/p99`), `cardinality_count` | `PSI`, `MAD`, `CUSUM` + `DQ_DRIFT` (Agent 3) | Data Science / Domain Steward | Phân phối ổn định trở lại hoặc được xác nhận là thay đổi hợp lệ (`approved_change`) |
| **DQ-09** | Schema Drift (Biến đổi cấu trúc) | `PREVENTIVE` / `EARLY_DETECTION` | `schema_snapshot`, `pk_partition_spec` | `STATE_DIFF`, `classify_schema_diff` + `DQ_SCHEMA` (Agent 4) | Data Platform / Upstream Owner | Khôi phục schema tương thích hoặc duyệt phiên bản contract mới |
| **DQ-10** | Pipeline Health (Sức khỏe pipeline) | `PREDICTIVE` / `EARLY_DETECTION` | `load_progress`, `job_status`, `job_runtime`, `failure_count`, `retry_count`, `dependency_status` | `ETA`, `DAYS_LEFT`, `CUSUM`, `RULE` + `DQ_PIPELINE` (Agent 4) | Data Engineering / Oncall | Job chạy thành công hoàn toàn, hết treo/retry & dữ liệu đạt chất lượng |
| **DQ-11** | Business Reconciliation (Đối soát nghiệp vụ) | `DETECTIVE` | `recon_diff`, `recon_amount_decimal`, `opening_movement_closing` | `RULE` + `DQ_RECONCILIATION` (`Decimal`, Agent 5) | Finance Controller / Domain Owner | Chênh lệch nguồn–đích nằm trong `MATCHED`/`WITHIN_TOLERANCE` sau đối soát lại |
| **DQ-12** | Lineage Impact & RCA (Lan truyền & nguyên nhân gốc) | `EARLY_DETECTION` / `IMPACT` | `lineage_graph`, `upstream_incidents`, `downstream_assets` | `Engine.upstream/downstream` + `enterprise_lineage.py` (Agent 6) | Root Cause Owner + Downstream Impacted Teams | Cả nguồn gốc lẫn toàn bộ bảng downstream chịu ảnh hưởng đều xác minh đạt |
| **DQ-13** | Data Timeliness (Tính đúng thời điểm) | `EARLY_DETECTION` / `DETECTIVE` | `event_lag`, `late_arriving_rate`, `out_of_order_rate`, `future_ts_count`, `watermark_regression` | `MAD`, `RULE` + `DQ_TIMELINESS` (Agent 4) | Streaming/ETL Owner | Độ trễ sự kiện & watermark trở về bình thường, xử lý xong dữ liệu đến muộn |
| **DQ-14** | Data Coverage (Độ phủ phân đoạn) | `EARLY_DETECTION` | `segment_row_count`, `segment_null_rate`, `expected_segment_set` | `MAD` (`pooled_sigma`), `RULE` + `DQ_COVERAGE` (Agent 3) | Domain Owner / Regional Data Owner | Toàn bộ phân đoạn kỳ vọng (tỉnh, kênh bán, sản phẩm) có dữ liệu đủ ngưỡng |
| **DQ-15** | Cross-metric Anomaly (Bất thường liên chỉ số) | `EARLY_DETECTION` | `cross_metric_ratio` (tx vs revenue, customers vs success_tx, fail_rate, return_rate) | `MultivariateDetector` + `DQ_CROSS_METRIC` (Agent 3) | Business Analyst / Product & Data Ops | Mối quan hệ giữa các chỉ số kinh doanh trở lại miền bình thường |
| **DQ-16** | Data Contract (Hợp đồng dữ liệu) | `PREVENTIVE` / `DETECTIVE` | `contract_validation_payload` (schema, freshness, NULL, dup, domain, partition, business rule) | `DQ_CONTRACT` (Agent 4 — mới) | Contract Owner (`owner_team`) | Toàn bộ điều khoản bắt buộc của phiên bản contract đang hiệu lực đạt `PASS` |
