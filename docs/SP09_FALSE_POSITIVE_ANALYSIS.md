# SP-09 — Phân tích Báo động Giả (False Positive Analysis)

- **Nguồn thực đo:** `benchmarks/enterprise_validation_v2/artifacts/summary.json` (`fp_analysis["A".."E"]`)
- **Mục tiêu:** Giải thích minh bạch toàn bộ nguyên nhân gây báo động giả (FPR) ở từng cấu hình, không che giấu hay chỉnh dữ liệu để làm đẹp chỉ số.

---

## 1. Diễn biến Tỷ lệ Báo động Giả (FPR) từ Cấu hình `A` đến `E`

| Cấu hình | Tổng số FP (trên 870 lượt sạch) | FPR (30 seed) | Nguồn FP chủ yếu |
|---|---:|---:|---|
| **A. Static Threshold Baseline** | 192 | **22.07%** | Ngày lễ 2/9, chốt sổ cuối tháng (EOM), siêu sale 11/11 & 12/12, additive nullable schema, thiếu dữ liệu (`INSUFFICIENT_DATA`), batch `slow_start_recover`. |
| **B. Statistical Only** | 208 | **23.91%** | Không có luật lịch ngày lễ/EOM/siêu sale (`EV2-011`, `012`, `013`, `115`, `120` nổ FP 90–100%), batch `slow_start_recover`, trùng lặp 3 detector (`33.40%` duplicate alert). |
| **C. Statistical + Business Rules** | 88 | **10.11%** | Giảm mạnh `-13.80%` FPR nhờ Calendar Guard (xóa 100% FP ngày lễ 2/9, EOM, 11/11, 12/12) và `INSUFFICIENT_DATA` guard. |
| **D. Statistical + ML** | 188 | **21.61%** | `AlertClassifier` hạ được một phần FP mức WARN (`-2.30%` so với B), nhưng không thể tắt các FP có mức FAIL (`is_fail=True`) của ngày lễ/EOM/sự kiện nếu thiếu lịch nghiệp vụ. |
| **E. Full Engine** | **73** | **8.39%** | Chỉ còn **3 kịch bản** gây FP trong tổng số 29 kịch bản kiểm soát âm (chi tiết ở Mục 2). |

---

## 2. Bóc tách 100% các trường hợp FP còn lại của Full Engine (`E`)

Toàn bộ `73` lượt FP (trên `870` lượt sạch của 30 seed) của Full Engine `E` tập trung đúng ở **3 kịch bản** sau:

| Mã kịch bản | Nhóm DQ | Domain | Số seed FP / 30 | Tỷ lệ FP | Nguyên nhân kỹ thuật thực sự (từ mã `dq_ew` hiện hành) | Hướng xử lý khuyến nghị (chưa tự đổi thuật toán trong SP-09) |
|---|---|---|---:|---:|---|---|
| **`EV2-040`** (`consistency_clean`) | `DQ-06` | Telecom | **30 / 30** | 100.0% | `dq_core_dimensions.evaluate_consistency` áp luật nghiêm ngặt `conflict_count > 0 -> FAIL`; kịch bản sạch có nhiễu `0.01%` (~100 dòng xung đột/1 triệu dòng) vẫn bị báo `FAIL`. | Cho phép cấu hình `max_conflict_rate` theo chính sách từng bảng (ví dụ `0.0005` cho Tier 2/3, `0.0` cho sổ cái tài chính Tier 1). |
| **`EV2-079`** (`batch_126m_slow_start_recover`) | `DQ-12` | Banking | **30 / 30** | 100.0% | Batch 126M dòng chạy chậm 60 phút đầu (`0.68x`) rồi tăng tốc về đích đúng hạn; bộ ETA vẫn kích hoạt cảnh báo sớm ở mốc phút 30–60 trước khi gia tốc phục hồi đủ rõ. | Kích hoạt `recovery_policy_mode` sau khi được phê duyệt chính thức (hiện giữ ở `shadow` theo nguyên tắc an toàn P1 của SP-M02.1). |
| **`EV2-116`** (`tier2_dup_clean`) | `DQ-04` | Banking | **13 / 30** | 43.3% | Nhiễu nền `dup_rate` trên bảng Tier 2 đôi lúc vượt nhẹ ngưỡng `0.002` khi độ lệch chuẩn Gaussian ngẫu nhiên rơi vào đuôi dương. | Kết hợp `consecutive_n = 2` hoặc ngưỡng dung sai phân tầng theo Tier cho duplicate nền không phải khóa chính giao dịch. |

---

## 3. Hiệu quả kiểm soát các nguồn FP kinh điển

- **Ngày lễ Việt Nam (`EV2-011` Quốc khánh 2/9, `EV2-115`):** `0/60` FP trên C & E (so với `55/60` FP trên B thuần thống kê), đồng thời vẫn giữ **100% Recall** trên kịch bản sự cố sập nguồn thật xảy ra vào dịp cao điểm (`EV2-015`).
- **Chốt sổ cuối tháng (`EV2-012`) & Siêu sale (`EV2-013` 11/11, `EV2-120` 12/12):** `0/90` FP trên C & E (so với `90/90` FP trên B).
- **Additive Nullable Schema (`EV2-059`) & Backfill có nhãn (`EV2-086`) & Dung sai đối soát 0.008% (`EV2-073`):** `0/90` FP trên C & E.
- **Thiếu dữ liệu (`EV2-107`, `EV2-108`):** `0/60` FP và `60/60` gắn nhãn chuẩn `INSUFFICIENT_DATA` trên C & E.
- **Giảm cảnh báo trùng (`duplicate_alert_rate`):** giảm từ **`33.40%`** (B) và **`19.99%`** (C) xuống **`0.00%`** trên Full Engine (E) nhờ cơ chế gộp cảnh báo đa detector trên cùng sự cố.
