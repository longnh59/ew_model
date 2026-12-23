# SP-09 — So sánh 5 Cấu hình Hệ thống (`A..E`) & Phân tích Theo Domain/Tier (`SP09_MODEL_COMPARISON`)

- **Thiết kế thử nghiệm:** 5 cấu hình (`A`..`E`) chạy đối chứng trên cùng **30 seed độc lập** (`2001..2030`) × **120 mẫu kịch bản doanh nghiệp** = **3.600 lượt đánh giá/cấu hình** (lưu ý thống kê: 30 seed đo độ ổn định với nhiễu ngẫu nhiên trên 120 mẫu kịch bản độc lập, không coi 3.600 lượt chạy là 3.600 mẫu nghiệp vụ hoàn toàn độc lập).
- **Dữ liệu gốc:** [model_comparison.csv](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_sp09/benchmarks/enterprise_validation_v2/artifacts/model_comparison.csv), [domain_tier_breakdown.csv](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_sp09/benchmarks/enterprise_validation_v2/artifacts/domain_tier_breakdown.csv), [seed_metrics_30.csv](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_sp09/benchmarks/enterprise_validation_v2/artifacts/seed_metrics_30.csv).
- **Biểu đồ:** [chart_model_comparison_a_to_e.svg](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_sp09/benchmarks/enterprise_validation_v2/artifacts/chart_model_comparison_a_to_e.svg), [chart_domain_metrics.svg](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_sp09/benchmarks/enterprise_validation_v2/artifacts/chart_domain_metrics.svg).

---

## 1. Bảng so sánh tổng thể 5 cấu hình (`A..E`, 30 seed, khoảng tin cậy 95%)

| Cấu hình | Precision | Recall | F1-Score | FPR | FNR | P1 Recall | Alert/100 mon-ngày | Dup Alert Rate | RCA Top-1 | Downstream Recall | Recovery Acc | Insuff. Data OK |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **A. Static Threshold Baseline** | 90.67% | 68.32% | 77.92% | 22.07% | 31.68% | 69.49% | 57.14 | 0.00% | 100.0%* | 0.00% | 0.00% | 0 / 60 |
| **B. Statistical Only** | 88.44% | 58.28% | 70.26% | 23.91% | 41.72% | 58.46% | 75.03 | 33.40% | 100.0%* | 0.00% | 51.67% | 0 / 60 |
| **C. Statistical + Business Rules** | 96.65% | 93.08% | 94.83% | 10.11% | 6.92% | 93.33% | 91.28 | 19.99% | 100.0%* | 0.00% | 51.67% | **60 / 60** |
| **D. Statistical + ML** | 90.14% | 62.97% | 74.14% | 21.61% | 37.03% | 65.03% | 78.03 | 32.11% | 99.33%* | 0.00% | 51.67% | 0 / 60 |
| **E. Full Engine (Stats + Rules + ML + Lineage)** | **97.31%** | **96.70%** | **97.01%** | **8.39%** | **3.30%** | **99.95%** | **75.36** | **0.00%** | **99.33%** | **99.47%** | **51.67%** | **60 / 60** |

*\*Ghi chú minh bạch về `RCA Top-1` trên A/B/C/D:* Các cấu hình A..D không có bộ lan truyền lineage nên mặc định trả chính bảng đang kiểm tra (`asset_fqn`) và đạt `0.00%` Downstream Impact Recall; chỉ Full Engine `E` suy luận trên toàn đồ thị 55 bảng bị ảnh hưởng để xác định gốc (`RCA Top-1 = 99.33%`, `RCA Top-3 = 99.33%`) và dự báo đúng **`100.00%` Precision / `99.47%` Recall** các bảng downstream bị tác động.

### Khoảng tin cậy 95% trên 30 seed của Full Engine (`E`)
- **Precision:** `97.31%` (`95% CI: 97.12% .. 97.50%`, SD `0.51%`)
- **Recall:** `96.70%` (`95% CI: 96.59% .. 96.81%`, SD `0.29%`)
- **F1-Score:** `97.01%` (`95% CI: 96.88% .. 97.13%`, SD `0.33%`)
- **FPR:** `8.39%` (`95% CI: 7.75% .. 9.03%`, SD `1.74%`)
- **P1 Recall:** `99.95%` (`1949 / 1950`, `95% CI: 99.84% .. 100.00%`)
- **Test Split vs Holdout Novel Split (Full Engine `E`):**
  - `test` (`n = 3,030` lượt): Precision `96.73%`, Recall `97.30%`, F1 `97.01%`, FPR `9.01%`, P1 Recall `99.93%` (`1529/1530`).
  - `holdout_novel` (`n = 570` lượt, 19 kịch bản lỗi mới hoàn toàn chưa dùng khi thiết kế): Precision **`100.00%`**, Recall **`94.12%`**, F1 **`96.97%`**, FPR **`0.00%`**, P1 Recall **`100.00%`** (`420/420`).

---

## 2. Phân rã Đóng góp Biên (Ablation Delta)

| So sánh | Δ Precision | Δ Recall | Δ F1 | Δ FPR | Δ P1 Recall | Kết luận kiến trúc |
|---|---:|---:|---:|---:|---:|---|
| **C − B (Thêm Business Rules)** | `+8.21%` | `+34.80%` | **`+24.57%`** | **`-13.80%`** | **`+34.87%`** | **Đóng góp lớn nhất** — bắt đối soát doanh thu, mất 1 tỉnh, schema, validity, consistency, calendar guard. |
| **D − B (Chỉ thêm ML, không Rules)** | `+1.70%` | `+4.69%` | `+3.88%` | `-2.30%` | `+6.57%` | Giá trị chuyên biệt (đa chiều Tier 1, cold-start, hạ FP WARN), không thay thế được Business Rules. |
| **E − C (Thêm ML + Lineage trên nền Rules)** | `+0.66%` | `+3.62%` | **`+2.18%`** | **`-1.72%`** | **`+6.62%`** | Hoàn thiện nhóm đa chiều Tier 1 (`DQ-15`), loại cảnh báo trùng (`-19.99%`), thêm Downstream Impact (`+99.47%`). |

---

## 3. Phân tích Full Engine (`E`) theo Domain, Tier và Mức độ

### Theo 5 Domain Doanh nghiệp
| Domain | Số lượt (`30×k`) | Precision | Recall | F1 | FPR | P1 Recall | RCA Top-1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Banking** | 990 | 94.57% | 96.03% | 95.29% | 20.48% | 99.86% | 96.67% |
| **Finance** | 720 | **100.00%** | **100.00%** | **100.00%** | **0.00%** | **100.00%** | **100.00%** |
| **Customer** | 540 | **100.00%** | 91.21% | 95.40% | **0.00%** | **100.00%** | **100.00%** |
| **E-commerce** | 750 | **100.00%** | 95.00% | 97.44% | **0.00%** | **100.00%** | **100.00%** |
| **Telecom** | 600 | 94.12% | **100.00%** | 96.97% | 25.00% | **100.00%** | **100.00%** |

### Theo Tier & Mức độ nghiêm trọng
- **Tier 1** (`n=2,760`): Precision `97.26%`, Recall `98.56%`, F1 `97.91%`, FPR `10.00%`, **P1 Recall `99.95%`**.
- **Tier 2** (`n=540`): Precision `95.86%`, Recall `83.61%`, F1 `89.32%`, FPR `7.22%`, **P1 Recall `100.00%`** (Recall thấp hơn chủ yếu do kịch bản holdout `EV2-035` lãi suất > 100% và lỗi ngữ nghĩa `EV2-111` chưa có rule cụ thể).
- **Tier 3** (`n=210`) & **Tier 4** (`n=90`): Precision `100.00%`, Recall `100.00%`, FPR `0.00%`, xử lý đúng `60/60` trường hợp `INSUFFICIENT_DATA`.
- **Theo Severity:** `P1` Recall = **`99.95%`** (`1949/1950`), `P2` Recall = `91.06%`, `P3` Recall = `75.00%` (lỗi ngữ nghĩa `EV2-110` thuộc `P3`).
