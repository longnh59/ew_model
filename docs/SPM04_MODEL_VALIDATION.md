# SP-M04 — Báo Cáo Kiểm Định Mô Hình & Hiệu Năng (Model Validation Report)

- **Nguồn dữ liệu đối soát:** `benchmarks/enterprise_dq_v1/results.json`, `dimension_summary.csv`, `scale_results.json`, và tính lại độc lập 100% từ `raw_events.jsonl.gz` (`test_benchmark.py::test_03`).

---

## 1. Kết Quả Tổng Quan & Theo Split (Không Che Khuất Nhóm Kém)

| Tập đánh giá | Tổng mẫu | TP | FP | TN | FN | Precision | Recall | F1 | P1 Missed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **128 Templates (16 DQ Dimensions)** | 128 | 82 | 0 | 45 | 1 | 100.00% | 98.80% | 99.40% | 0.00% (0/61) |
| **Sealed Holdout Combined (48 unseen templates + 16 stochastic × 30 seeds `801..830`)** | 528 | 332 | 0 | 166 | 30 | 100.00% | 91.71% | 95.68% | 0.00% |

> **Giải trình trung thực về 1 FN trên 128 templates và 30 FN trên Sealed Holdout:** Toàn bộ `1 FN` (và `30 FN` lặp qua 30 seeds) phát sinh từ đúng một tình huống khó — **`DQ-02-S004` (`prolonged_volume_decline`)**, nơi chuỗi lịch sử 7 ngày giảm đơn điệu `[10000..9400]`. Do `DQ_VOLUME` dùng `median` của cả 7 ngày làm tham chiếu cho CUSUM, đường trung vị bị trượt xuống giữa xu hướng giảm (`9650`), khiến tổng CUSUM chỉ đạt ~`3.8 < h=4.5`. Đây là giới hạn thống kê thực sự (ghi nhận mã **F-63** trong `SPM04_TECHNICAL_DEBT_BACKLOG.md`); không sửa ground truth hay nới scoring để che giấu.

---

## 2. Kết Quả Tách Riêng Theo 16 Nhóm DQ (`128` Templates)

| DQ | Dimension | Mẫu | TP | FP | TN | FN | Precision | Recall | F1 | Loại năng lực chính |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| DQ-01 | FRESHNESS | 8 | 5 | 0 | 3 | 0 | 100.0% | 100.0% | 100.0% | `EARLY_DETECTION` / `RECOVERY` |
| DQ-02 | VOLUME | 8 | 4 | 0 | 3 | **1** | 100.0% | **80.0%** | **88.89%** | `EARLY_DETECTION` (hạn chế **F-63** trên drift đơn điệu ngắn) |
| DQ-03 | COMPLETENESS | 8 | 6 | 0 | 2 | 0 | 100.0% | 100.0% | 100.0% | `EARLY_DETECTION` / `DETECTIVE` |
| DQ-04 | UNIQUENESS | 8 | 5 | 0 | 3 | 0 | 100.0% | 100.0% | 100.0% | `DETECTIVE` |
| DQ-05 | VALIDITY | 8 | 6 | 0 | 2 | 0 | 100.0% | 100.0% | 100.0% | `DETECTIVE` / `PREVENTIVE` |
| DQ-06 | CONSISTENCY | 8 | 5 | 0 | 3 | 0 | 100.0% | 100.0% | 100.0% | `DETECTIVE` |
| DQ-07 | REFERENTIAL_INTEGRITY | 8 | 6 | 0 | 2 | 0 | 100.0% | 100.0% | 100.0% | `DETECTIVE` / `EARLY_DETECTION` |
| DQ-08 | DISTRIBUTION_DRIFT | 8 | 5 | 0 | 3 | 0 | 100.0% | 100.0% | 100.0% | `EARLY_DETECTION` |
| DQ-09 | SCHEMA_DRIFT | 8 | 5 | 0 | 3 | 0 | 100.0% | 100.0% | 100.0% | `PREVENTIVE` |
| DQ-10 | PIPELINE_HEALTH | 8 | 5 | 0 | 3 | 0 | 100.0% | 100.0% | 100.0% | `EARLY_DETECTION` (`PREDICTIVE` qua ETA SP-M03) |
| DQ-11 | BUSINESS_RECONCILIATION | 8 | 5 | 0 | 3 | 0 | 100.0% | 100.0% | 100.0% | `DETECTIVE` |
| DQ-12 | LINEAGE_IMPACT | 8 | 5 | 0 | 3 | 0 | 100.0% | 100.0% | 100.0% | `EARLY_DETECTION` / `IMPACT` |
| DQ-13 | DATA_TIMELINESS | 8 | 5 | 0 | 3 | 0 | 100.0% | 100.0% | 100.0% | `EARLY_DETECTION` / `DETECTIVE` |
| DQ-14 | DATA_COVERAGE | 8 | 5 | 0 | 3 | 0 | 100.0% | 100.0% | 100.0% | `EARLY_DETECTION` |
| DQ-15 | CROSS_METRIC_ANOMALY | 8 | 5 | 0 | 3 | 0 | 100.0% | 100.0% | 100.0% | `EARLY_DETECTION` |
| DQ-16 | DATA_CONTRACT | 8 | 5 | 0 | 3 | 0 | 100.0% | 100.0% | 100.0% | `PREVENTIVE` / `DETECTIVE` |

---

## 3. Chỉ Số Chuyên Sâu Tầng L5–L8 (Kèm Tử Số / Mẫu Số / 95% CI)

| Chỉ số | Kết quả | Tử số / Mẫu số | Wilson 95% CI |
|---|---:|---|---|
| Early Warning Recall | 97.06% | 33 / 34 | [85.08%, 99.48%] |
| Lead Time (P10 / P50 / P90) | 80 / 105 / 120 phút | `eligible_count = 33` | — |
| Time to Detect (P50 / P90) | 15 / 15 phút | `eligible_count = 33` | — |
| Root Cause Top-1 Accuracy | 100.00% | 5 / 5 | [56.55%, 100.0%] |
| Root Cause Top-3 Accuracy | 100.00% | 5 / 5 | [56.55%, 100.0%] |
| Impact Precision & Recall | 100.00% / 100.00% | 25 / 25 & 25 / 25 | [86.68%, 100.0%] |
| Owner Routing Accuracy | 100.00% | 82 / 82 | [95.52%, 100.0%] |
| Incident Deduplication Ratio | 33.33% | 3 / 9 | — |
| False Notifications / Operator-day | 0.0000 | 0 / 5 distinct operator-days | — |
| Delivery Confirmation Rate (L7) | 100.00% | 82 / 82 | [95.52%, 100.0%] |
| Recovery Verification Accuracy (L8) | 100.00% | 16 / 16 | [80.64%, 100.0%] |
| Insufficient Data Handling Rate | 100.00% | 16 / 16 (0 ca suy diễn thành PASS) | [80.64%, 100.0%] |

---

## 4. Kết Quả Kiểm Thử Hiệu Năng Quy Mô (Offline Synthetic Scale Benchmark)

| Assets | Tổng thực thể Catalog | Cạnh Lineage | Số phép đo Monitor | Runtime (s) | Peak Memory (MB) | Throughput (evals/s) |
|---:|---:|---:|---:|---:|---:|---:|
| 100 | 115 | 122 | 200 | 0.1015 | 0.427 | 1,969.72 |
| 1,000 | 1,015 | 1,022 | 2,000 | 0.9474 | 2.935 | 2,111.01 |
| 5,000 | 5,015 | 5,022 | 10,000 | 4.9098 | 14.140 | 2,036.72 |

> **Giới hạn kiểm chứng hiệu năng:** Số liệu đo trên SQLite in-memory đơn tiến trình (không có độ trễ mạng hay I/O truy vấn DB nguồn Production); không dùng để ngoại suy trực tiếp sang cụm Production.
