# SP-09 — Danh mục 120 Kịch bản Kiểm định Doanh nghiệp (`SP09_SCENARIO_CATALOG`)

- **Nguồn chuẩn:** `benchmarks/enterprise_validation_v2/scenarios.py`
- **Tệp xuất CSV đầy đủ:** [scenario_catalog.csv](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_sp09/benchmarks/enterprise_validation_v2/artifacts/scenario_catalog.csv)
- **Tổng số kịch bản độc lập:** **120 kịch bản** (`EV2-001` .. `EV2-120`), vượt yêu cầu tối thiểu 100 kịch bản; gồm **91 kịch bản bất thường thật**, **27 kịch bản kiểm soát âm (negative controls)** và **2 kịch bản thiếu dữ liệu (`INSUFFICIENT_DATA`)**; tách **101 kịch bản `test`** và **19 kịch bản `holdout_novel`**.

---

## 1. Phân bố theo 16 Nhóm Chất lượng Dữ liệu (`DQ-01`..`DQ-16`)

| Nhóm DQ | Tên nghiệp vụ | Số kịch bản | Kịch bản bất thường / Kiểm soát âm | Đại diện tiêu biểu |
|---|---|---:|---:|---|
| `DQ-01` | Freshness & Watermark | 7 | 6 / 1 | `EV2-001` (trễ 95m), `EV2-002` (nạp lại dữ liệu cũ), `EV2-007` (holdout lệch timezone) |
| `DQ-02` | Volume & Row Count | 10 | 6 / 4 | `EV2-008` (-58%), `EV2-009` (0 dòng), `EV2-011` (lễ 2/9 sạch), `EV2-012` (EOM sạch), `EV2-013` (11/11 sạch) |
| `DQ-03` | Completeness / NULL | 8 | 7 / 1 | `EV2-016` (KYC NULL 14.2%), `EV2-018` (drift NULL 12 ngày), `EV2-020` (cold-start 4 ngày + peer) |
| `DQ-04` | Uniqueness / Duplicate | 8 | 6 / 2 | `EV2-023` (duplicate do ETL retry), `EV2-025` (dup nhỏ 0.35% cần rule), `EV2-029` (holdout khóa tổ hợp) |
| `DQ-05` | Validity & Domain Rules | 6 | 5 / 1 | `EV2-030` (số tiền âm), `EV2-031` (sai định dạng KYC), `EV2-035` (holdout lãi suất > 100%) |
| `DQ-06` | Consistency | 6 | 5 / 1 | `EV2-036` (COMPLETED nhưng amount=0), `EV2-038` (lệch tổng đơn vs dòng hàng), `EV2-041` (holdout tỷ giá USD=1) |
| `DQ-07` | Referential Integrity | 6 | 5 / 1 | `EV2-042` (3.2% orphan FK customer_id), `EV2-047` (holdout soft-deleted FK) |
| `DQ-08` | Distribution Drift | 8 | 5 / 3 | `EV2-048` (gradual PSI drift 16 ngày), `EV2-049` (nhảy kênh POS), `EV2-054` (holdout lệch đuôi P99) |
| `DQ-09` | Schema Drift & Contracts | 7 | 5 / 2 | `EV2-055` (xóa cột bắt buộc), `EV2-056` (thu hẹp DECIMAL), `EV2-059` (additive nullable hợp lệ), `EV2-061` (holdout grant) |
| `DQ-10` | Pipeline Health & Silent Failure | 7 | 6 / 1 | `EV2-062` (silent failure: SUCCESS nhưng NULL + lệch doanh thu), `EV2-063` (job treo 260m), `EV2-064` (runtime CUSUM) |
| `DQ-11` | Business Reconciliation | 8 | 7 / 1 | `EV2-069` (sai doanh thu -14.5% nhưng đúng row_count), `EV2-070` (lệch Core vs GL), `EV2-075` (holdout đảo dấu hoàn tiền) |
| `DQ-12` | Batch SLA 126M & Capacity | 8 | 6 / 2 | `EV2-076..080` (5 dạng batch 126M dòng), `EV2-081..082` (DAYS_LEFT dung lượng), `EV2-083` (holdout phình expected_total) |
| `DQ-13` | Timeliness & Backfill | 5 | 3 / 2 | `EV2-084` (D-1 trễ 140m), `EV2-086` (backfill có nhãn sạch), `EV2-088` (holdout trễ dây chuyền) |
| `DQ-14` | Segment Coverage (Simpson) | 7 | 5 / 2 | `EV2-089` (thiếu tỉnh Lào Cai dù tổng ổn), `EV2-090` (mất kênh BRANCH), `EV2-095` (holdout thiếu 2 tỉnh) |
| `DQ-15` | Multivariate & Cross-Metric | 6 | 5 / 1 | `EV2-096..098` (tổ hợp 4 metric lệch 2.2–2.5σ), `EV2-099` (fail rate CUSUM), `EV2-101` (holdout tương quan ngược) |
| `DQ-16` | Cascade, Multi-Incident, Recovery & Limits | 13 | 9 / 4 | `EV2-102..105` (cascade 4 tầng + liên domain), `EV2-106` (3 sự cố đồng thời), `EV2-107..108` (insufficient data), `EV2-109` (partial->full recovery), `EV2-110..111` (lỗi ngữ nghĩa không thể bắt thống kê) |

---

## 2. Ánh xạ Đầy đủ 15 Kịch bản Bắt buộc

| STT | Kịch bản bắt buộc | Mã kịch bản | Nhóm DQ | Domain | Mức độ kỳ vọng |
|---:|---|---|---|---|---|
| 1 | Batch 126 triệu dòng | `EV2-076` (+ `077..080`, `083`) | `DQ-12` | Banking / Telecom / E-commerce / Finance | `P1` (late) / `NONE` (clean) |
| 2 | Thiếu dữ liệu một tỉnh | `EV2-089` (+ `091`, `095`) | `DQ-14` | E-commerce (`mart_gmv_province`, tỉnh Lào Cai) | `P1` |
| 3 | Sai doanh thu nhưng đúng row count | `EV2-069` (+ `070`, `075`) | `DQ-11` | Finance (`core_revenue_recon`, lệch `-14.5%`) | `P1` |
| 4 | Dữ liệu cũ được nạp lại | `EV2-002` | `DQ-01` | Finance (`raw_gl_journal`, watermark tụt 30h) | `P1` |
| 5 | Duplicate do retry | `EV2-023` (+ `024`, `026`) | `DQ-04` | Banking (`raw_core_txn`, `3.8%` trùng lặp) | `P1` |
| 6 | Schema drift | `EV2-055` (+ `056..061`) | `DQ-09` | Banking (`stg_core_txn_clean`, xóa cột bắt buộc) | `P1` |
| 7 | Referential integrity | `EV2-042` (+ `043..047`) | `DQ-07` | Banking (`core_payment_ledger`, `3.2%` orphan FK) | `P1` |
| 8 | Reconciliation | `EV2-070` (+ `069..075`, `117`) | `DQ-11` | Banking / Finance / E-commerce / Telecom | `P1` |
| 9 | Silent failure | `EV2-062` (+ `068`) | `DQ-10` | Banking (`stg_core_txn_clean`, `SUCCESS` nhưng hỏng) | `P1` |
| 10 | Gradual drift | `EV2-048` (+ `018`, `050`, `064`) | `DQ-08` | E-commerce (`core_order_revenue`, PSI 16 ngày) | `P2` |
| 11 | Segment loss | `EV2-090` (+ `089`, `092`) | `DQ-14` | Banking (`raw_core_txn`, mất kênh `BRANCH`) | `P1` |
| 12 | Root cause và cascade lineage | `EV2-102` (+ `103..105`, `117`, `118`) | `DQ-16` | Banking -> Finance (4 tầng + liên domain) | `P1` |
| 13 | Holiday false positive | `EV2-011` (+ `053`, `115`) | `DQ-02` | Banking (Quốc khánh `2026-09-02`, control âm) | `NONE` |
| 14 | Insufficient data | `EV2-107`, `EV2-108` | `DQ-16` | Customer (`n=12`), Finance (`n=0, None`) | `NONE` (`INSUFFICIENT_DATA`) |
| 15 | Multiple simultaneous incidents | `EV2-106` (+ `118`) | `DQ-16` | Banking + E-commerce + Finance đồng thời | `P1` |

Mọi kịch bản trong `SCENARIO_CATALOG` đều cung cấp đầy đủ 8 trường chuẩn bắt buộc: `scenario_id`, `business_context`, `ground_truth`, `expected_priority`, `affected_assets`, `onset_time`, `expected_detection_window`, và `recovery_time`.
