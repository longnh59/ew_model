# SP-09 — Đánh giá Hiệu quả Cảnh báo Sớm (`SP09_EARLY_WARNING_EFFECTIVENESS`)

- **Nguồn thực đo:** [model_comparison.csv](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_sp09/benchmarks/enterprise_validation_v2/artifacts/model_comparison.csv), [summary.json](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_sp09/benchmarks/enterprise_validation_v2/artifacts/summary.json)
- **Biểu đồ:** [chart_eta_rca_recovery.svg](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_sp09/benchmarks/enterprise_validation_v2/artifacts/chart_eta_rca_recovery.svg)
- **Nguyên tắc phân tách:** Tuyệt đối **không gộp chung** một giá trị Lead Time trung bình cho Batch SLA (phút), Storage Capacity (ngày) và Gradual Drift (ngày). Phân tách rõ bài toán **dự báo sớm (Predictive Early Warning)** với **phát hiện sự cố đã xảy ra (Detective)**.

---

## 1. Hiệu quả Dự báo Sớm theo từng Bài toán (Full Engine `E`, 30 seed)

| Loại bài toán cảnh báo sớm | Phương pháp chính | Đơn vị đo | Lead Time trung bình | P50 / Khoảng tin cậy 95% | Đánh giá khả năng can thiệp vận hành |
|---|---|---|---:|---|---|
| **Batch SLA 126 triệu dòng (`DQ-12`)** | `ETA` + Stall Detection + `MLEtaPredictor` | **Phút trước hạn SLA 05:00** | **165.25 phút** | P50 = `150.0` phút · `95% CI: 163.14 .. 167.36` phút | **Đủ sớm để can thiệp** (trước hạn 1.7–3.5 giờ; Banking `210m`, E-commerce `173m`, Telecom slow-tail `105m`). |
| **Cạn dung lượng lưu trữ (`DAYS_LEFT`)** | `detect.days_left` (cửa sổ 7 & 30 ngày) | **Ngày trước chạm trần** | **6.27 ngày** | `95% CI: 6.25 .. 6.30` ngày (Telecom `8.54d`, Banking `4.00d`) | **Đủ sớm để mở rộng ổ đĩa / dọn phân vùng** mà Static Threshold (`>90%`) bỏ sót 100% ở `A`. |
| **Trôi chất lượng dần (`CUSUM` / `PSI`)** | `detect.cusum` & `detect.psi` | **Ngày trước đỉnh drift** | **6.71 ngày** | `95% CI: 6.64 .. 6.78` ngày (Detection delay trung bình `0.22` ngày trên toàn bộ lỗi) | **Đủ sớm** để chặn lan truyền sang báo cáo cuối kỳ; bắt trôi NULL/runtime/fail-rate mà ngưỡng tĩnh `A` bỏ sót hoặc bắt trễ. |

---

## 2. Đánh giá Dự báo Thời điểm Hoàn thành Batch 126M dòng (ETA MAE & P90 AE @120 phút)

| Nhóm batch / Domain | Linear / Smoothed MAE (phút) | Linear P90 AE (phút) | ML (`MLEtaPredictor`) MAE (phút) | ML P90 AE (phút) | Phân tích nguyên nhân |
|---|---:|---:|---:|---:|---|
| **Toàn bộ batch 126M (gồm `mid_stall`)** | **504.42** | **2,853.02** | **32.59** | **66.64** | Khi batch đình trệ (`mid_stall`), tốc độ tức thời gần 0 khiến ngoại suy tuyến tính phình lên hàng nghìn phút (khớp phát hiện F-39 từ SP-M02). |
| **Banking (`linear_late` + `slow_start_recover`)** | **4.84** | **9.07** | 31.70 | 52.63 | Trên batch tuyến tính ổn định, Linear ETA chính xác hơn ML rất nhiều (`4.84m` vs `31.70m`) -> **không được dùng MAE tổng để bỏ Linear ETA**. |
| **Finance (`linear_ontime`)** | **2.44** | **5.14** | 34.50 | 35.70 | Tương tự Banking: Linear ETA gần như tuyệt đối trên batch đều. |
| **Telecom (`slow_tail_late`)** | 80.91 | 82.57 | **67.37** | **70.35** | Khi batch giảm tốc phi tuyến nửa cuối, ML ETA cải thiện ~17% so với Linear. |
| **E-commerce (`mid_stall` + `expected_total_drift`)** | 1,466.74 | 2,963.19 | **15.13** | **28.83** | ML ETA ổn định vượt trội khi gặp đình trệ tạm thời (`mid_stall`), trong khi Hybrid bảo toàn phát hiện stall tức thời để không lỡ P1. |
| **Holdout Novel (`expected_total` phình `+18%`)** | 43.43 | 47.62 | **27.68** | **29.23** | Hybrid đạt `36.34m` MAE và **100% Recall** (`196m` lead time trung bình). |

---

## 3. Hiệu quả Truy vết Nguyên nhân Gốc (RCA), Ảnh hưởng Downstream & Phục hồi

| Năng lực vận hành | Cấu hình A..D | Full Engine (`E`, 30 seed) | Nhận xét |
|---|---|---:|---|
| **Root Cause Top-1 Accuracy** (trên 150 lượt cascade đa tầng) | 99.3–100%* (chỉ trả chính bảng đang soi, không có đồ thị) | **99.33%** (`95% CI: 97.97% .. 100%`) | Xác định đúng bảng gốc gây lỗi trên chuỗi 4 tầng Banking->Finance, Customer->All, E-commerce->Finance, Telecom->Finance. |
| **Root Cause Top-3 Accuracy** | — | **99.33%** | Chỉ sai 1/150 lượt khi tín hiệu tầng gốc trùng ngày nhiễu biến động thấp (`EV2-102`). |
| **Downstream Impact Precision / Recall** | `0.00% / 0.00%` | **`100.00%` / `99.47%`** | Liệt kê chính xác toàn bộ bảng `stg`/`core`/`mart`/`rpt` chịu ảnh hưởng liên domain. |
| **Recovery Detection Accuracy (Partial vs Full)** | A: `0.00%` · B/C/D: `51.67%` | **51.67%** (`95% CI: 48.26% .. 55.08%`) | **Điểm yếu thực tế cần minh bạch:** phân biệt tốt phục hồi một phần vs hoàn toàn trên `volume` (`100%`), nhưng yếu trên `freshness_delay` (`42m` sau phục hồi một phần dễ lọt vào dải MAD rộng của độ trễ nền). |
