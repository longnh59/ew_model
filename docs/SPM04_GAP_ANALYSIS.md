# SP-M04 — Phân Tích Khoảng Trống Nghiệp Vụ (Enterprise DQ Gap Analysis)

- **Mốc đánh giá:** Base `09bd12c` (sau SP-M03) so với mục tiêu độ phủ 16 nhóm `DQ-01..DQ-16` của SP-M04.
- **Lưu ý phân biệt:** Các mục thuộc yêu cầu gốc (Báo cáo + `UC-01..55`) được tách rõ với các mở rộng doanh nghiệp đề xuất trong SP-M04.

---

## 1. Bảng Khoảng Trống Theo 16 Nhóm DQ

| Mã DQ | Hiện trạng trước SP-M04 (mã thực tế) | Khoảng trống cần bổ sung trong SP-M04 | Nguồn yêu cầu | Agent phụ trách |
|---|---|---|---|---|
| **DQ-01 Freshness** | Có `FR01..FR03` (`hours_since_last_load`, `load_interval`, `event_lag`) dùng `RULE`/`MAD`. | Chưa phát hiện riêng tình huống *job thành công nhưng watermark đứng yên*, cập nhật sai lịch, thiếu bản ghi trong cửa sổ thời gian. | Gốc (`UC-27`) + Mở rộng SP-M04 | Agent 2 |
| **DQ-02 Volume** | Mạnh (`MAD`, `HW`, `STL`, `CUSUM`, ngày lễ, EOM/EOQ). | Chưa có detector riêng cho tải lặp nhiều lần (`reload_count`) trong cùng kỳ & tổng hợp phân biệt missing vs zero vs ngày lễ hợp lệ. | Gốc (`UC-22`) + Mở rộng SP-M04 | Agent 2 |
| **DQ-03 Completeness** | Có `null_rate` (`MAD`/`CUSUM`), `missing_periods` (`FR04`). | Thiếu kiểm tra `empty_string_rate`, `default_value_rate` bất thường, thiếu trường bắt buộc, thiếu nhóm nghiệp vụ và một phần batch chưa tải. | Gốc (`UC-23,30`) + Mở rộng SP-M04 | Agent 2 |
| **DQ-04 Uniqueness** | Có `DQ03.raw.duplicate` (`duplicate_count > 0`). | Thiếu phân biệt duplicate primary/business/composite key, duplicate do retry, duplicate xuyên partition, hỗ trợ ngưỡng tuyệt đối + tương đối & mẫu số 0. | Gốc (`UC-21`) + Mở rộng SP-M04 | Agent 2 |
| **DQ-05 Validity** | Có `rules_validator.py` (rule sync/dictionary) & `VN-DVHC/CCCD/UNICODE`. | Thiếu validator tổng quát cho định dạng, miền giá trị, ngày không hợp lệ, số âm cấm, độ dài, precision/scale và luật điều kiện giữa nhiều cột. | Gốc (`UC-21`) + Mở rộng SP-M04 | Agent 2 |
| **DQ-06 Consistency** | **MISSING** (chưa có detector nhất quán đa bảng/trạng thái/đơn vị). | Bổ sung `DQ_CONSISTENCY`: cùng đối tượng khác thông tin, mâu thuẫn giữa các bảng, trạng thái không đồng nhất, lệch tỷ giá/đơn vị đo. | Mở rộng đề xuất SP-M04 | Agent 2 |
| **DQ-07 Referential Integrity** | Có `DQ04.stg.orphan_dvhc` (`orphan_rate > 0.001`). | Thiếu phân biệt late-arriving dimension (grace period), thiếu dimension, khóa hết hiệu lực, quan hệ cha–con và cardinality ngoài dự kiến (1-N). | Gốc (`MET-16`) + Mở rộng SP-M04 | Agent 2 |
| **DQ-08 Distribution Drift** | Có `PSI`, `MAD` trên `mean/p95/max`, `CUSUM` + holiday safety. | Thiếu phát hiện đồng thời *mean ổn định nhưng tail p95/p99 tăng mạnh*, cardinality explosion, nhóm mới/mất nhóm, phân biệt migration/chính sách đã duyệt. | Gốc (`UC-32`) + Mở rộng SP-M04 | Agent 3 |
| **DQ-09 Schema Drift** | Có `STATE_DIFF` & `classify_schema_diff` (7 loại). | Cần bổ sung đủ 10 trường hợp (giảm độ dài, giảm precision, đổi nullable, đổi primary key, đổi partition) và phân loại chuẩn 4 mức `BACKWARD_COMPATIBLE / CONDITIONALLY_COMPATIBLE / BREAKING / UNKNOWN`. | Gốc (`UC-08,21`) + Mở rộng SP-M04 | Agent 4 |
| **DQ-10 Pipeline Health** | Có `job_status`, `job_runtime`, `failure_count`, `ETA`. | Thiếu tổng hợp 10 kịch bản pipeline (không khởi chạy, treo, retry liên tục, upstream chưa xong, job OK nhưng 0 dòng, chạy trùng, bỏ qua batch, lỗi dependency). *(Không tối ưu thêm ETA trong SP-M04.)* | Gốc (`UC-28,29`) + Mở rộng SP-M04 | Agent 4 |
| **DQ-11 Business Reconciliation** | Chỉ có 1 rule `DQ06.mart.recon_so_tien` so sánh float đơn lẻ. | Thiếu framework đối soát aggregate dùng `Decimal` (không dùng float cho tiền), hỗ trợ 8 loại đối soát (Source->Target, Opening+Movement=Closing, Parent-Child...), tolerance tuyệt đối/tương đối/kết hợp, grace period, ngoại lệ đã duyệt, 7 trạng thái kết quả. | Gốc (`UC-31`) + Mở rộng SP-M04 | Agent 5 |
| **DQ-12 Lineage Impact & RCA** | Có `Engine.upstream/downstream`, `om_iam_catalog` (nhỏ). | Thiếu fixture doanh nghiệp 5 domain / 50 bảng / 10 pipeline / 10 mart / 5 dashboard / 10 user / 5 team; thiếu xử lý vòng lặp lineage, thiếu liên kết, 2 nguồn cùng lỗi, owner không hoạt động, Tier 4 ảnh hưởng báo cáo quan trọng, và 6 nhãn RCA chuẩn. | Gốc (`UC-38`) + Mở rộng SP-M04 | Agent 6 |
| **DQ-13 Data Timeliness** | Có `event_lag` (`FR03`). | Thiếu phát hiện riêng late arriving data, out-of-order, sai business date, timestamp tương lai, watermark bị lùi, backfill, đến sau giờ báo cáo và sai timezone. | Gốc (`MET-07`) + Mở rộng SP-M04 | Agent 4 |
| **DQ-14 Data Coverage** | Có `LW02` (`segment_row_count` theo tỉnh). | Thiếu phân tích Simpson's paradox (tổng ổn nhưng 1 tỉnh/kênh mất hoặc NULL tăng theo phân đoạn), kiểm soát multiple testing / small-sample & bảo vệ PII trên segment key. | Gốc (`UC-26`) + Mở rộng SP-M04 | Agent 3 |
| **DQ-15 Cross-metric Anomaly** | Có `MultivariateDetector` (chỉ Tier 1, cần >=14 kỳ). | Thiếu kiểm tra liên chỉ số có giải thích nghiệp vụ (tx tăng nhưng revenue giảm, khách tăng nhưng tx thành công giảm, tỷ lệ fail/hoàn trả tăng dần) hoạt động ngay cả khi không dùng ML. | Gốc (`UC-47`) + Mở rộng SP-M04 | Agent 3 |
| **DQ-16 Data Contract** | **MISSING** (chưa có validator hợp đồng dữ liệu hợp nhất). | Xây dựng `DQ_CONTRACT` kiểm chứng đủ 12 trường hợp đồng (required cols, datatype, freshness, schema version, NULL, dup, domain values, partition coverage, business rule, owner, effective date, version); không tự sửa contract khi drift. | Mở rộng đề xuất SP-M04 | Agent 4 |

---

## 2. Khoảng Trống Kiến Trúc & Vận Hành Chưa Thuộc Phạm Vi Tự Chốt

1. **Danh mục cảnh báo chuẩn (`dq_ew/config/dq_scenario_catalog.json`) & `OperatorIncidentSummary`:** Chưa tồn tại trước SP-M04 → triển khai ở Commit 2 như template dùng chung, không tạo nguồn cấu hình cạnh tranh với `defaults.json`, `policy.json`, `monitors.csv`.
2. **Nợ kỹ thuật từ SP-M03 (`F-53` tại `-5%`, `F-57..F-62`):** Theo phạm vi SP-M04 không mở sprint sửa lỗi riêng SP-M03.1; ghi nhận đầy đủ trong `docs/SPM04_TECHNICAL_DEBT_BACKLOG.md` và đánh dấu `AFFECTED`/`BLOCKED` nếu tác động đến benchmark mới.
3. **Các quyết định nghiệp vụ chưa duyệt (`Q-39..Q-61`, `Q-M02.1-01..03`, `Q-M03-01..07`, và các `Q-M04-*` mới):** Giữ trạng thái `Chưa xác định`, chỉ ghi giả định kiểm thử trong fixture/benchmark.
