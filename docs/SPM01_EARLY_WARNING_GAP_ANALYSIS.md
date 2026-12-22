# SP-M01 — Phân tích Khoảng trống Năng lực Cảnh báo Sớm (Gap Analysis)

Tài liệu này đối chiếu trung thực năng lực hiện hữu của `dq_ew` (được xác minh từ mã nguồn và kết quả benchmark 37 kịch bản × 3 seed) với mục tiêu nghiệp vụ **Cảnh báo sớm chất lượng dữ liệu**.

---

## 1. Nhận định cốt lõi: "Phát hiện bất thường" không phải là "Cảnh báo sớm"

Trong tổng số **9 phương pháp** của `dq_ew/detect.py` và **4 thành phần ML** của `dq_ew/ml_layer.py`:

- **Chỉ có 2 phương pháp (`ETA`, `DAYS_LEFT`) + `MLEtaPredictor` + 1 quy tắc đếm ngược (`OP-05`) là Cảnh báo sớm thực thụ (Nhóm E)** — cảnh báo **trước** khi vi phạm SLA hoặc chạm trần tài nguyên xảy ra.
- **1 phương pháp (`CUSUM`) là Phát hiện xu hướng/trôi dạt (Nhóm C)** — đóng vai trò chỉ báo sớm dẫn dắt cho các suy thoái từ từ (NULL drift, runtime creep) trước khi chạm ngưỡng cứng.
- **6 phương pháp còn lại (`MAD`, `HOLT_WINTERS`, `STL`, `PSI`, `RULE`, `STATE_DIFF`) và 2 thành phần ML (`MultivariateDetector`, `CrossSeriesForecaster`) đều là Phát hiện phản ứng (Nhóm A/B/D+B)** — chỉ phát hiện **sau khi** bảng dữ liệu đã nạp xong hoặc lỗi đã phát sinh (`lead_time ≤ 0`).
- Trong 26 kịch bản bất thường của benchmark: **18/25 kịch bản được phát hiện (72%) là phản ứng sau sự cố**, chỉ **7/25 kịch bản (28%) có lead time dương trước mốc vi phạm** (2 từ `ETA`/`MLEtaPredictor`, 2 từ `DAYS_LEFT`, 2 từ `CUSUM`, và 1 từ `MAD` khi độ trôi tích lũy vượt dải trước mốc -25%).

---

## 2. Danh mục 10 khoảng trống kỹ thuật & mô hình đã có bằng chứng tái hiện

| Mã GAP | Mức độ | Thành phần & Vị trí | Mô tả khoảng trống | Bằng chứng thực nghiệm (SP-M01) |
|---|---|---|---|---|
| **GAP-01** | **Cao (P1)** | `engine.py:580-581` (`holidays.csv`) | **Điểm mù ngày lễ:** Mọi monitor thống kê (`MAD`, `CUSUM`, `PSI`, `HW`, `STL`) tự động `SKIP` khi `excluded=1`. Một sự cố P1 giảm 65% bản ghi xảy ra đúng ngày lễ bị bỏ sót 100%. | Kịch bản `S36`: `P1_missed = 1/15` (6.67%) trên cả 3 seed; `status=SKIP`. |
| **GAP-02** | **Cao** | `detect.py:146,162,195,217`, `engine.py:645` | **Lệch pha mùa vụ `t % m` khi khuyết ngày:** `HOLT_WINTERS` và `STL` nối mảng các điểm có mặt mà không căn theo lịch ngày (`weekday`). Khuyết 1 ngày nghỉ/outage làm dịch toàn bộ mùa vụ 1 ngày. | Kịch bản `S18`: Chuỗi sạch khuyết 1 ngày thứ Sáu gây **3 FP liên tiếp** (`z = -11.31`). |
| **GAP-03** | **Cao** | `detect.py:113`, `engine.py:788` (`STATE_DIFF`) | **Báo động giả trên tiến hóa schema tương thích ngược:** Thêm cột mới nullable (`added` không rỗng) bị đánh `FAIL P1` ngang với xóa cột/đổi kiểu. | Kịch bản `S24`: Thêm 1 cột `ghi_chu_bo_sung` kích hoạt `FAIL P1` trên cả 3 seed. |
| **GAP-04** | **Cao** | `ml_layer.py:121-125`, `engine.py:874, 1160-1170` (`AlertClassifier`) | **Ba lỗi ML đồng thời:** (1) Cổng kích hoạt Brier đánh giá **in-sample**; (2) Đặc trưng `fp_rate` bị target leakage khi huấn luyện; (3) Suy luận gán cứng `fp_rate = 0.1` (train-serve skew). | Kiểm toán `AlertClassifier`: **2/3 seed kích hoạt sai trên nhiễu thuần** (`OOS Brier 0.3175 > prior 0.2867`); skew làm OOS Brier tệ gấp **2.86×** (`0.0478` vs `0.0167`). |
| **GAP-05** | **Cao** | `engine.py:1092-1114, 1131-1147` (`MultivariateDetector`) | **Đứt dây tích hợp phát hiện đa chiều:** `replay()` không gọi `run_multivariate_sweep()`, và `run_multivariate_sweep()` chỉ ghi `result` chứ không gọi `_handle()` mở sự cố / gửi cảnh báo. | Kịch bản `S09`: `MultivariateDetector` bắt tốt `D² = 24.194 > 20.359` nhưng vận hành `Engine.replay()` không mở incident. |
| **GAP-06** | **Trung bình-Cao** | `detect.py:210` (`STL`) | **Ước lượng `σ` in-sample bị bó hẹp ở `STL`:** Phần dư tính bằng bộ làm mượt tâm hai phía nhỏ hơn sai số dự báo 1 bước out-of-sample → tăng FP trên chuỗi có tự tương quan AR(1). | Kịch bản `S20`: Trước ngày bất thường 42, `STL` phát **3 cảnh báo giả** trên dữ liệu sạch. |
| **GAP-07** | **Trung bình-Cao** | `ml_layer.py:282-290`, `engine.py:1096, 1202` (`MLEtaPredictor`) | **Rò rỉ kiểm định in-sample & rò rỉ replay toàn cục:** `fit()` so sánh `ml_mae < linear_mae` trên tập train; `train_ml_eta()` trong `replay()` đọc cả batch tương lai nếu DB đã nạp sẵn nhiều ngày. | `MLEtaPredictor` có `insample_mae = 11.10` vs `oos_mae = 13.99` (khoảng cách lạc quan ~26%); cần walk-forward CV theo `batch_id`. |
| **GAP-08** | **Trung bình** | `detect.py:84-97` (`DAYS_LEFT`) | **Hồi quy tuyến tính đánh giá thấp tăng trưởng hàm mũ & bỏ qua trạng thái đầy tĩnh:** Tang hàm mũ +2.5%/ngày báo muộn hơn mục tiêu 14 ngày; `slope ≤ 0` trả `inf` ngay cả khi đĩa đã đầy >95%. | Kịch bản `S31`: Cảnh báo trước `12.0 ngày` thay vì `14.0 ngày` do độ dốc OLS trễ pha. |
| **GAP-09** | **Trung bình** | `detect.py:59` (`PSI`) | **Bỏ qua nhóm mới `< 1%` khi chỉ có một phía dương:** Không làm mượt Laplace/ε nên mã lạ hiếm xuất hiện trong kỳ mới bị loại bỏ không tính vào PSI. | Kịch bản `S22`: 120 dòng mã lỗi mới (0.6%) đóng góp `0.0` vào PSI (`max PSI = 0.0024`). |
| **GAP-10** | **Trung bình** | `monitors.csv`, `engine.py:699` (`CUSUM`, `ETA`) | **Thiếu độ phủ cảnh báo sớm đa tầng & cấu hình:** Chưa có `CUSUM` cho `rows_inserted`; `CUSUM` và `ETA` chỉ phát `WARN` (không leo thang `FAIL` khi batch treo `rate=0` hoặc drift vượt giới hạn nghiêm trọng); thiếu dự báo đa mùa vụ (tháng/cuối kỳ chốt sổ); chưa có phân tích nhân quả thống kê (RCA ngoài lineage tĩnh). | Kịch bản `S37` (MAD trễ 8 ngày mới báo drift volume); `LW04.raw.eta` cần `consecutive_n=2` làm trễ 1 chu kỳ đo. |

---

## 3. Khoảng trống năng lực theo bài toán nghiệp vụ lớn (chưa có trong `dq_ew`)

1. **Dự báo vi phạm chất lượng dữ liệu trước kỳ báo cáo (Multi-step DQ Forecasting):** Hiện chưa có mô hình dự báo xu hướng `null_rate`, `orphan_rate`, `recon_diff`, `job_runtime` theo khung chân trời 3–7 ngày tới để trả lời *"nếu không sửa, ngày nào sẽ vượt ngưỡng SLA?"* (ngoài `DAYS_LEFT` cho dung lượng đĩa).
2. **Mô hình hóa ngày lễ & lịch nghiệp vụ (Holiday/Calendar Effect Model):** Hiện dùng cơ chế bật/tắt nhị phân (`excluded=1` → `SKIP`), chưa có hệ số điều chỉnh ngày lễ/đầu tháng/cuối quý như Prophet/seasonal regression.
3. **Cảnh báo sớm chuỗi phụ thuộc liên tầng (Upstream-to-Downstream SLA Risk Propagation):** `ETA` hiện chỉ tính riêng cho từng bảng, chưa lan truyền rủi ro trễ từ bảng `raw` sang dự báo giờ hoàn thành của `stg` và `mart_bao_cao_ngay`.
4. **Kiểm soát thay đổi dữ liệu trước khi phát hành (Pre-merge / Staging Gate):** Các monitor `STATE_DIFF`, `RULE` chỉ chạy sau khi dữ liệu đã vào kho; chưa có cơ chế chặn sớm ở tầng staging cho dữ liệu phá vỡ hợp đồng (Data Contract).
5. **Tự động điều chỉnh ngưỡng / độ nhạy theo phản hồi vận hành (Closed-loop Calibration):** Hiện chỉ có cơ chế cứng chuyển sang `SHADOW` sau `false_alarms >= 3` (`engine.py:973-985`), chưa có tối ưu hóa tham số `k_fail` / `alpha,beta,gamma` có kiểm chứng out-of-sample.
