# SP-M01 — Lộ trình Cải tiến Thuật toán & Năng lực Cảnh báo Sớm (SP-M02..SP-M04)

> **Lưu ý quan trọng:** Giai đoạn SP-M01 **chỉ đánh giá và thiết lập bộ benchmark chuẩn**, **KHÔNG chỉnh sửa thuật toán trong `dq_ew/`**. Mọi cải tiến dưới đây chỉ triển khai từ SP-M02 trở đi sau khi được phê duyệt và phải vượt qua bộ kiểm thử hồi quy + bộ benchmark độc lập `benchmarks/early_warning/` với kết quả cải thiện có kiểm chứng.

---

## 1. Giai đoạn P0 — SP-M02: Khắc phục Lỗ hổng Toàn vẹn Mô hình & Điểm mù P1 (Ưu tiên cao nhất)

| # | Hạng mục | Giải quyết GAP | Thay đổi kỹ thuật đề xuất | Tiêu chí kiểm chứng trên Benchmark |
|---|---|---|---|---|
| **M02-1** | **Bảo vệ an toàn ngày lễ (Holiday Safety Guard)** | `GAP-01` | Thay vì `SKIP` tuyệt đối mọi monitor thống kê khi `excluded=1`, bổ sung kiểm tra biên an toàn ngày lễ (ví dụ so sánh với các ngày lễ quá khứ hoặc ngưỡng sàn khẩn cấp có cấu hình cho Tier 1, chẳng hạn sụt `> 50%` hoặc `rows == 0`). | Kịch bản `S36` từ **Missed P1 → Detected** (`p1_missed_rate = 0.0%`), không làm tăng FP ngày lễ bình thường. |
| **M02-2** | **Căn mùa vụ theo lịch ngày cho `HOLT_WINTERS` & `STL` + sửa `σ` OOS** | `GAP-02`, `GAP-06` | Truyền ngày thực (`observed_for`) vào HW/STL để khóa pha theo `weekday` (không dùng `t % m` theo vị trí mảng khi khuyết ngày). Với `STL`, ước lượng `σ` từ phần dư 1-bước walk-forward thay vì phần dư làm mượt tâm in-sample. | `S18`: giảm từ `3 FP → 0 FP`; `S20`: giảm `3 pre-anomaly FP → 0 FP` mà không làm tệ `MAE` 1-step. |
| **M02-3** | **Phân biệt Breaking vs Non-Breaking Schema Change** | `GAP-03` | Trong `STATE_DIFF` (`schema_snapshot`), cho phép cấu hình chính sách: `removed` / `changed` → `FAIL` (P1); `added` (cột mới tương thích ngược) → `PASS` hoặc `INFO/WARN` không mở P1 theo chính sách được duyệt. | `S24`: không còn báo `FAIL P1` trên thêm cột lành tính (`FPR` giảm mạnh); `S23` vẫn `FAIL P1`. |
| **M02-4** | **Sửa rò rỉ kiểm định in-sample & Train-Serve Skew cho `AlertClassifier` & `MLEtaPredictor`** | `GAP-04`, `GAP-07` | (1) Thay cổng kích hoạt in-sample bằng **walk-forward / K-fold CV theo thời gian hoặc theo `batch_id`**; (2) Tính `fp_rate` leave-past-only khi huấn luyện và truyền **đúng `fp_rate` lịch sử của monitor** tại `engine.py:874` thay vì hằng số `0.1`; (3) Thêm tham số `cutoff_day` cho `train_ml_eta()` để cấm học batch tương lai khi `replay()`. | Kiểm toán `AlertClassifier`: `0/3` kích hoạt sai trên nhiễu nhỏ; OOS Brier không bị suy giảm bởi skew. |
| **M02-5** | **Nối `MultivariateDetector` vào vòng đời sự cố & làm bền vững ma trận hiệp phương sai** | `GAP-05` | Tùy chọn cấu hình gọi `run_multivariate_sweep()` sau mỗi kỳ `replay()` cho bảng Tier 1 và định tuyến qua `_handle()` để mở sự cố/cảnh báo; nâng cấp trung bình/hiệp phương sai sang ước lượng bền vững (trimmed/Huber) để không bị outlier cũ làm phình `Σ`. | `S09` mở sự cố thực sự trong `Engine.replay()` mà không tăng FP trên dữ liệu sạch. |

---

## 2. Giai đoạn P1 — SP-M03: Nâng cấp Cảnh báo Sớm Thực thụ (Chuyển dịch từ Reactive sang Predictive)

| # | Hạng mục | Giải quyết GAP | Thay đổi kỹ thuật đề xuất |
|---|---|---|---|
| **M03-1** | **Mở rộng `CUSUM` & Leo thang mức độ (`WARN → FAIL`)** | `GAP-10` | Bổ sung monitor `CUSUM` cho `rows_inserted` (chặn kịch bản boiling-frog `S37`); bổ sung ngưỡng leo thang `h_fail` cho `CUSUM` và nhánh `rate_eff == 0` / dự báo trễ vượt ngưỡng nặng cho `ETA` để chuyển từ `WARN` lên `FAIL`. |
| **M03-2** | **Nâng cấp `DAYS_LEFT` hỗ trợ tăng trưởng phi tuyến & trần tĩnh** | `GAP-08` | Chạy song song OLS tuyến tính và hồi quy log-tuyến tính (`log(storage)`) chọn mô hình có sai số OOS nhỏ hơn; bổ sung kiểm tra tỷ lệ sử dụng tĩnh (`current / limit ≥ 0.95` → `FAIL` ngay cả khi `slope ≤ 0`). |
| **M03-3** | **Lan truyền rủi ro SLA theo Lineage (`Upstream → Downstream ETA`)** | Thiếu năng lực liên tầng | Khi `raw_giao_dich` dự báo xong muộn lúc `05:30`, tự động cộng thời lượng chạy lịch sử của `stg_giao_dich` và `mart_bao_cao_ngay` để cảnh báo sớm cho chủ sở hữu báo cáo downstream **trước khi `stg` bắt đầu chạy**. |
| **M03-4** | **Dự báo đa bước (3–7 ngày) cho các chỉ số DQ có xu hướng** | Thiếu multi-step DQ forecast | Áp dụng mô hình dự báo xu hướng (`HW`/`STL` đã căn lịch) kết hợp khoảng tin cậy dự báo để ước lượng `"số ngày còn lại trước khi null_rate hoặc job_runtime chạm ngưỡng SLA"`. |
| **M03-5** | **Làm mượt Laplace / ε cho `PSI` & Hỗ trợ biến liên tục** | `GAP-09` | Thay nhánh bỏ qua `if oa > 0 and oe > 0` (`detect.py:59`) bằng làm mượt `ε = 1e-4` kèm cờ báo `"new_unseen_category"` khi xuất hiện mã mới lạ; bổ sung quantile binning cho drift biến số liên tục. |

---

## 3. Giai đoạn P2 — SP-M04: Mở rộng Mùa vụ Phức hợp & Hiệu chuẩn Khép kín

1. **Đa mùa vụ (Weekly + Monthly / End-of-Month / Quarterly):** Hỗ trợ chu kỳ chốt sổ cuối tháng/cuối quý cho dữ liệu tài chính–an sinh xã hội.
2. **Mô hình hóa ngày lễ định lượng (Holiday Multiplier):** Học hệ số giảm/tăng đặc thù từng nhóm ngày lễ (Tết, 30/4, 2/9) thay vì chỉ loại trừ nhị phân.
3. **Kiểm chứng định kỳ với bộ Benchmark mở rộng:** Bổ sung dữ liệu ẩn danh hóa từ nguồn thực tế (khi được phê duyệt SP-06) vào `benchmarks/early_warning/` để đánh giá lại toàn bộ mô hình trước khi bật tự động trên môi trường sản xuất.

---

## 4. Các quyết định nghiệp vụ còn mở (Chờ phê duyệt — KHÔNG tự chốt)

- **Q-26 / Q-59:** Giữ nguyên trạng thái chờ phê duyệt từ cấp có thẩm quyền (không tự chốt trong SP-05C.1 hay SP-M01).
- **Chính sách schema `added` (`S24`):** Cần xác nhận cột mới tương thích ngược sẽ trả `PASS` (chỉ log audit) hay `INFO`/`WARN` không tạo sự cố P1.
- **Ngưỡng an toàn ngày lễ (`S36`):** Cần xác nhận mức giảm tối thiểu trong ngày lễ để vẫn kích hoạt cảnh báo P1 (ví dụ `rows == 0` hoặc giảm `> 60%`).
- **Ngưỡng nghiệm thu chính thức cho Benchmark:** Các đề xuất ở Mục 4 của [docs/SPM01_BENCHMARK_DESIGN.md](SPM01_BENCHMARK_DESIGN.md) đang ở trạng thái **chờ phê duyệt**.
