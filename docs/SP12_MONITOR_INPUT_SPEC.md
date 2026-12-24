# SP-12 — Đặc tả Đầu vào & Cấu trúc Quy tắc cho 16 Nhóm Monitor DQ

Tài liệu này quy định hợp đồng dữ liệu đầu vào (`rule_spec`), cột bắt buộc, truy vấn push-down, xử lý thiếu dữ liệu (`INSUFFICIENT_DATA`) và ước tính chi phí cho toàn bộ 16 nhóm DQ trong `datamind_deploy/sp12_dq_collectors.py`.

---

## 1. Quy ước Chung cho Mọi Monitor

- **Bắt buộc xác thực định danh:** Mọi tên `table`, `schema`, `column`, `partition_col`, `watermark_col` phải khớp `^[A-Za-z_][A-Za-z0-9_]{0,127}$`.
- **Cấm SQL tự do:** Bất kỳ khóa nào thuộc `{"raw_sql", "custom_sql", "sql", "where_clause", "sql_expr", "expression"}` trong `rule_spec` đều gây `ValueError` (HTTP 400).
- **Thiếu dữ liệu (`INSUFFICIENT_DATA`):** Khi phân vùng có `n = 0` dòng, `n < min_sample_size` (mặc định 30 cho metric tỷ lệ), thiếu `baseline_schema` (DQ-09), thiếu `baseline_dist` (DQ-08), `< 2` checkpoint (DQ-10), hoặc `< min_history_days` (DQ-15), hệ thống **KHÔNG BAO GIỜ** trả `PASS` mà luôn trả `INSUFFICIENT_DATA`.
- **Nguồn không khả dụng:** Mất kết nối -> `UNAVAILABLE`; quá thời gian -> `TIMEOUT`; thiếu driver dialect -> `UNVERIFIED`.

---

## 2. Đặc tả Chi tiết Từng Nhóm DQ (DQ-01 .. DQ-16)

| Nhóm DQ | Tham số cấu trúc (`rule_spec`) | Đầu vào cột/bảng nguồn | Chi phí truy vấn (`cost_tier`) | Logic Engine (`dq_ew.Engine`) |
|---|---|---|---|---|
| **DQ-01** Freshness | `watermark_col`, `warn_lag_min` (60), `fail_lag_min` (180) | `partition_col`, `watermark_col` | `LOW` (1 partition aggregate) | `RULE` trên độ trễ phút `now - MAX(watermark_col)` |
| **DQ-02** Volume | `baseline_history`, `allow_low_volume_detection` | `partition_col`, `watermark_col` | `LOW` (`COUNT(*)`) | `MAD` 2 chiều trên `row_count` |
| **DQ-03** Completeness | `baseline_history`, `min_sample_size` (30) | `column`, `partition_col`, `watermark_col` | `LOW` (single scan) | `MAD` hướng cao trên `null_rate` |
| **DQ-04** Uniqueness | `warn_threshold`, `fail_threshold`, `max_allowed` | `column` (key), `partition_col` | `MEDIUM` (`COUNT(DISTINCT)`) | `RULE` trên `dup_rate` hoặc `duplicate_count` |
| **DQ-05** Validity | `rule_type` ∈ `{range, enum, format, regex, business_rule, conditional_required}`, `min_val`/`max_val`, `allowed_values`, `format_name`/`pattern`, `left_col`/`op`/`right_col|right_value`, `when_col`/`when_value`/`require_col`, `warn_threshold`, `fail_threshold` | `column` + cột điều kiện (nếu có) | `LOW` (single scan push-down) | `RULE` trên `violation_rate` |
| **DQ-06** Consistency | `consistency_type` ∈ `{column_compare, cross_table_compare, date_order, detail_vs_summary_sum}`, `left_col`, `right_col`, `op`, `start_date_col`, `end_date_col`, `target_table`, `join_key`, `tolerance`, `detail_amount_col`, `summary_table`, `summary_amount_col` | Cột nguồn (+ bảng đích/tổng hợp nếu có) | `LOW`–`HIGH` (HIGH khi `cross_table_compare` JOIN) | `RULE` trên tỷ lệ mâu thuẫn / chênh lệch tổng tương đối |
| **DQ-07** Ref. Integrity | `ref_type` ∈ `{foreign_key, orphan_record, missing_dimension, late_arriving_dimension}`, `fk_col`, `dim_table`, `dim_pk_col`, `warn_threshold`, `fail_threshold` | `fk_col`, bảng `dim_table(dim_pk_col)` | `HIGH` (`LEFT JOIN` theo partition) | `RULE` trên tỷ lệ bản ghi mồ côi `orphan_rate` |
| **DQ-08** Dist. Drift | `drift_mode` ∈ `{categorical, numeric_bins}`, `bin_edges`, `baseline_dist`, `baseline_version`, `warn_psi` (0.10), `fail_psi` (0.25), `min_sample_size` | `column`, `partition_col` | `MEDIUM` (`GROUP BY` histogram) | `dq_ew.detect.psi` -> `RULE` |
| **DQ-09** Schema Drift | `baseline_schema`, `contract_mode` ∈ `{backward_compatible, strict}`, `allow_additive_nullable`, `has_strict_contract`, `warn_on_non_breaking` | Metadata bảng (`PRAGMA` / `information_schema`) | `LOW` (chỉ đọc metadata) | `dq_ew.detect.classify_schema_diff` + kiểm tra siết `nullable: True -> False` |
| **DQ-10** Pipeline ETA | `warn_eta_min` (230), `fail_eta_min` (240) | Bảng checkpoint (`collected_at`, `loaded_rows`, `rate_per_second`, `expected_total`, `batch_started_at`, `watermark_ts`) | `LOW` (bảng checkpoint nhỏ) | Tính ETA hoàn thành thực từ tiến độ -> `RULE` |
| **DQ-11** Reconciliation | `target_table`, `source_amount_col`, `target_amount_col`, `warn_threshold`, `fail_threshold` | Bảng nguồn & bảng đích cùng `partition_col` | `MEDIUM` (2 aggregate `SUM`) | `RULE` trên sai lệch tương đối `|src-tgt|/max(|src|,1)` |
| **DQ-12** Lineage Impact | `warn_impact` (1.0), `fail_impact` (3.0) | Đồ thị lineage OpenMetadata + bảng sự cố mở `spm05_incident` | `LOW` | `RULE` trên điểm tác động `active_upstream_incidents × max(1, downstream_count)` |
| **DQ-13** Timeliness | `event_time_col`, `ingestion_time_col`, `sla_delay_minutes`, `is_backfill`, `warn_threshold`, `fail_threshold` | `event_time_col`, `ingestion_time_col`, `partition_col` | `LOW` (single scan) | `RULE` trên `(late_cnt + future_cnt) / n` |
| **DQ-14** Segment Cov. | `segment_col`, `expected_segments`, `min_rows_per_segment`, `warn_score`, `fail_score` | `segment_col`, `partition_col` | `MEDIUM` (`GROUP BY segment_col`) | `RULE` trên `missing*1.0 + low*0.4` |
| **DQ-15** Cross-Metric | `amount_col`, `null_check_col`, `status_col`, `fail_status_value`, `min_history_days` (5), `warn_drift`, `fail_drift` | Các cột tổng hợp theo nhiều ngày `business_date` | `MEDIUM` (`GROUP BY partition_col`) | Tỷ lệ doanh thu/khối lượng + độ lệch tương quan Pearson + nhảy NULL/FAIL -> `RULE` |
| **DQ-16** Data Contract | `contract_version`, `required_columns`, `column_types`, `allowed_values`, `unique_key_col`, `sla_max_lag_minutes` | Metadata schema + aggregate ràng buộc khóa/enum/SLA | `MEDIUM` (metadata + partition check) | Phân loại `FAIL` (breaking contract) / `WARN` (SLA nhẹ) / `PASS` |
