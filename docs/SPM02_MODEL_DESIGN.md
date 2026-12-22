# SP-M02 — Thiết kế Chi tiết Mô hình & Thuật toán

Tài liệu đặc tả 5 nhóm cải tiến mô hình (`A1..A5`) đã triển khai trong `dq_ew/` dưới cơ chế feature flag. Toàn bộ thuật toán chỉ sử dụng thông tin nhân quả đến thời điểm $t$, không phụ thuộc tên scenario, seed hay ngày kiểm thử cố định.

---

## 1. A1 — Holiday & Calendar Safety (`spm02.holiday_calendar_safety`)

- **Vị trí mã:** `dq_ew/engine.py:322-455`, cấu hình tại `dq_ew/defaults.json:38-45`.
- **Bài toán giải quyết:** Khắc phục điểm mù P1 ngày lễ (`V2-S36`), nơi phiên bản cũ bỏ qua (`SKIP`) toàn bộ ngày có tên trong `holidays.csv` ngay cả khi dữ liệu sụt giảm 65% hoặc mất trắng (`0` bản ghi).

### 1.1 Tách biệt 5 khái niệm vận hành
1. `exclude_from_training`: Ngày lễ và ngày bảo trì được loại khỏi tập huấn luyện đường nền ngày thường để không làm méo trung vị/MAD ngày thường.
2. `exclude_from_detection`: Chỉ áp dụng khi nằm trong `maintenance_scope` đã phê duyệt (`maintenance_approved`), **không** áp dụng vô điều kiện cho ngày lễ.
3. `calendar_regime` (`classify_calendar_regime()` tại `dq_ew/engine.py:322`): Phân loại tường minh 8 chế độ lịch:
   - `maintenance` (cửa sổ bảo trì được duyệt)
   - `holiday` (nằm trong danh mục ngày lễ)
   - `pre_holiday` (1 ngày trước ngày lễ)
   - `post_holiday` (1 ngày sau ngày lễ)
   - `end_of_quarter` (ngày cuối quý: 31/03, 30/06, 30/09, 31/12)
   - `end_of_month` (ngày cuối tháng)
   - `weekend` (thứ 7, Chủ nhật)
   - `weekday` (ngày thường)
4. `maintenance_scope`: Bảo trì có phạm vi bảng/monitor cụ thể; ngày lễ trùng cửa sổ bảo trì được phê duyệt vẫn `SKIP` hợp lệ.
5. `critical_safety_check` (`_eval_holiday_safety()` tại `dq_ew/engine.py:343`): Khi ngày lễ thiếu đủ lịch sử ngày lễ (`n_holiday_hist < min_holiday_history`, mặc định tạm `3`), hệ thống **không** bịa ngưỡng học không có căn cứ, mà thực hiện kiểm tra an toàn P1:
   - Nguồn không phản hồi (`value is None`) $\rightarrow$ `FAIL` (`source_unresponsive_on_holiday`).
   - Mất trắng bản ghi trên metric đếm dòng (`value <= 0`) $\rightarrow$ `FAIL` (`zero_volume_on_holiday`).
   - Sụt giảm sâu vượt ngưỡng cấu hình so với trung vị lịch sử ngày thường gần nhất (`value < ref_median * (1 - severe_drop_ratio)`, tạm `0.50`) $\rightarrow$ `FAIL` (`holiday_severe_drop`).
   - Giảm nhẹ hợp lệ (ví dụ -20% đến -30%) và vượt qua mọi kiểm tra an toàn $\rightarrow$ `SKIP` kèm lý do `insufficient_holiday_history_safety_passed` (tránh cảnh báo giả ngày lễ).

### 1.2 Baseline theo chế độ lịch (`_calendar_regime_history()` tại `dq_ew/engine.py:441`)
- Đối với `end_of_month` / `end_of_quarter`, nếu có đủ lịch sử cùng chế độ (`>= min_regime_history`), Engine ưu tiên so sánh với tập lịch sử cùng chế độ thay vì trộn lẫn với ngày thường.

---

## 2. A2 — Hybrid ETA & Stall Detection (`spm02.hybrid_eta_stall`)

- **Vị trí mã:** `dq_ew/eta_strategy.py:1-479`, tích hợp vào `dq_ew/engine.py:919-965`, cấu hình tại `dq_ew/defaults.json:46-55`.
- **Bài toán giải quyết:** Giải quyết F-39 (méo MAE do `mid_stall` và tỷ lệ bỏ sót P1 cao của `linear_eta` / `ml_eta`), F-43 (cấm chọn mô hình theo archetype/scenario/ground truth), và F-46 (chuẩn hóa `risk_score` và hiệu chuẩn xác suất).

### 2.1 Tập đặc trưng nhân quả thuần túy tại thời điểm $t$ (`extract_eta_features()` tại `dq_ew/eta_strategy.py:38`)
Tất cả 6 chiến lược chỉ được đọc 10 đặc trưng quan sát đến thời điểm $t$:
1. `current_rate` (tốc độ tức thời)
2. `rolling_rate` (tốc độ trượt trung vị 3 mốc gần nhất)
3. `rate_volatility` (hệ số biến thiên tốc độ `CV`)
4. `rate_acceleration` (gia tốc tốc độ giữa 2 khoảng gần nhất)
5. `elapsed_min` (thời gian đã chạy)
6. `progress_pct` (tỷ lệ hoàn thành $0..1$)
7. `remaining_rows` (số bản ghi còn lại)
8. `checkpoint_gap_min` (khoảng cách giữa 2 checkpoint gần nhất)
9. `stalled_duration_min` (thời lượng tích lũy có tốc độ gần như bằng 0)
10. `hist_median_duration_min` / `hist_median_rate` (lịch sử các batch hoàn tất trước đó)

### 2.2 6 chiến lược ứng viên (`predict_eta_strategy()` tại `dq_ew/eta_strategy.py:239`)
1. `linear_eta`: Dự báo tuyến tính chuẩn $\text{ETA} = \text{remaining} / \text{current\_rate}$.
2. `smoothed_eta`: Tốc độ làm mượt EWMA ($\alpha = 0.35$) kết hợp trung bình tích lũy.
3. `robust_rolling_median_eta`: Dùng trung vị tốc độ trượt để giảm nhiễu tức thời.
4. `stall_detector`: Phát hiện đình trệ riêng biệt khi `current_rate <= stall_rate_abs_floor` hoặc `current_rate <= stall_rate_ratio * baseline_rate` hoặc `stalled_duration_min >= stall_min_duration_min`. Khi đình trệ:
   - Đặt `stall_detected = True`, `eta_remaining_min = None`, `eta_available = False`, `confidence = "LOW_STALLED"`, `status = "FAIL"`.
   - **Không** coi $\text{ETA} = 5{,}000+$ phút là dự báo có độ tin cậy cao và không tự bịa thời điểm hoàn thành.
5. `ml_eta`: Hồi quy Ridge đa biến thuần Python trên đặc trưng nhân quả, kèm cổng kiểm duyệt ngoài mẫu (`fit_oos_gated_ml_eta()` tại `dq_ew/eta_strategy.py:139`):
   - Chỉ được phê duyệt (`approved_for_routing = True`) nếu trên tập walk-forward OOS vừa cải thiện MAE so với linear **vừa** không làm tăng `p1_missed_rate`.
6. `hybrid_eta`: Bộ chọn chiến lược hoàn toàn theo đặc trưng quan sát tại thời điểm $t$:
   - Nếu phát hiện đình trệ (`stall_detected`) $\rightarrow$ phát cảnh báo đình trệ tách riêng (`eta_remaining_min = None`).
   - Nếu tốc độ suy giảm rõ (`rate_acceleration < 0`) hoặc gần hạn $\rightarrow$ chọn ước lượng bảo thủ an toàn P1 (`max(linear, robust)` hoặc kết hợp biên độ không chắc chắn).
   - Nếu biến động cao (`rate_volatility > 0.20`) và không suy giảm $\rightarrow$ dùng `robust_rolling_median_eta` (hoặc pha trộn ML nếu ML đã qua cổng OOS).
   - Trả về `breach_risk_score` (không gọi là xác suất đã hiệu chuẩn nếu chưa đi qua `EmpiricalRiskCalibrator`).

### 2.3 Hiệu chuẩn xác suất (`EmpiricalRiskCalibrator` & `calibration_metrics()` tại `dq_ew/eta_strategy.py:407-479`)
- Fit hàm Platt scaling $\sigma(a \cdot s + b)$ bằng tối ưu hóa log-loss có chính quy hóa L2 **chỉ trên tập Validation**, đánh giá **Brier Score**, **ECE (Expected Calibration Error)** và **Reliability Curve** trên tập **Holdout**.

---

## 3. A3 — Calendar-Aware Seasonality (`spm02.calendar_aware_seasonality`)

- **Vị trí mã:** `dq_ew/detect.py:230-467`, tích hợp tại `dq_ew/engine.py:809-830`.
- **Bài toán giải quyết:** Khắc phục lệch pha Holt-Winters khi khuyết ngày (`V2-S18`) và cảnh báo giả trước sự cố của STL do ước lượng $\sigma$ trong mẫu quá hẹp (`V2-S20`).

### 3.1 Holt-Winters căn theo lịch ngày thực (`holt_winters_band()` tại `dq_ew/detect.py:235`)
- Thay `idx % 7` bằng thứ lịch thực `date.weekday()` (`0..6`).
- Khởi tạo thành phần mùa vụ theo từng thứ sau khi khử xu hướng ban đầu (`base_i = init_level + trend * (o_i - ord0)`).
- Khi có ngày khuyết (`gap = cur_ord - prev_ord > 1`), trạng thái `level + trend * gap` tiến đúng số ngày lịch thực, **không điền `0`** cho ngày thiếu.
- Áp dụng biên lệch chuẩn bền vững cắt tỉa 90% cho sai số dự báo 1 bước.

### 3.2 STL căn theo lịch ngày & ước lượng $\sigma$ walk-forward ngoài mẫu (`stl_band()` tại `dq_ew/detect.py:422`)
- Căn nhóm mùa vụ theo `weekday 0..6` khi có `dates` & `target_date`.
- Khi `oos_sigma=True`, tính sai số dự báo 1 bước ngoài mẫu (`series[k] - forecast(series[:k])`) trên cửa sổ trượt gần nhất, nhân hệ số hiệu chỉnh cỡ mẫu hữu hạn $(1 + 1.5 / n_{\text{oos}})$ và chặn dưới bền vững, triệt tiêu tình trạng overfitting phần dư trong mẫu gây cảnh báo giả trước sự cố ở `V2-S20`.

---

## 4. A4 — CUSUM Recovery & Regime Guard (`spm02.cusum_recovery_and_regime`)

- **Vị trí mã:** `dq_ew/detect.py:35-100`, tích hợp tại `dq_ew/engine.py:867-875`, cấu hình tại `dq_ew/defaults.json:56-60`.
- **Bài toán giải quyết:** Khắc phục tình trạng CUSUM giữ bộ tích lũy $S^+, S^-$ ở mức cao rất lâu sau khi dữ liệu đã phục hồi sạch (`V2-S45`), nhưng **tuyệt đối không** tự học một sự cố/dịch chuyển kéo dài chưa được nghiệp vụ xác nhận thành bình thường (`V2-S47`).

### 4.1 Cơ chế phục hồi có kiểm soát
- Tại mỗi bước: nếu điểm quan sát nằm trong vùng sạch ($|z_t| \le z_{\text{clean}}$, tạm `1.2`), bộ tích lũy suy giảm có kiểm soát (`decay_factor = 0.65`) và tăng bộ đếm chuỗi sạch `clean_streak`.
- Khi `clean_streak >= clean_streak_reset_n` (tạm `4` ngày sạch liên tiếp), reset $S^+ = 0, S^- = 0$ để chấm dứt cảnh báo dư âm hậu phục hồi.
- Nếu sự cố/dịch chuyển vẫn tiếp diễn ($|z_t| > z_{\text{clean}}$), `clean_streak` về `0` và đường nền $\mu_0, \sigma_0$ **không** được tự cập nhật (bảo toàn phát hiện đối với `V2-S47` cho tới khi có xác nhận nghiệp vụ chính thức).

---

## 5. A5 — Schema & Contract Classification (`spm02.schema_contract_classification`)

- **Vị trí mã:** `dq_ew/detect.py:148-227`, tích hợp tại `dq_ew/engine.py:1003-1025`, cấu hình tại `dq_ew/defaults.json:61-72`.
- **Bài toán giải quyết:** Khắc phục cảnh báo giả khi thêm cột tùy chọn (`V2-S24`) nhưng vẫn bắt chặt các thay đổi phá vỡ hợp đồng dữ liệu và phân quyền.

### 5.1 7 nhóm biến đổi được phân biệt tường minh (`classify_schema_diff()`)
| Loại biến đổi | Điều kiện nhận diện | Mức trạng thái (mặc định `additive_allowed`) | Chế độ `strict` / có hợp đồng downstream |
|---|---|---|---|
| `added_nullable` | Thêm cột cho phép NULL / có default | `PASS` (không phá vỡ) | `FAIL` nếu bảng ở chế độ `strict` |
| `added_required` | Thêm cột `NOT NULL` không có default | `FAIL` (breaking) | `FAIL` |
| `removed` | Xóa cột hiện hữu | `FAIL` (breaking) | `FAIL` |
| `type_changed` | Thay đổi kiểu dữ liệu cột | `FAIL` (breaking) | `FAIL` |
| `renamed` | Đổi tên cột (xóa 1 + thêm 1 cùng kiểu) | `FAIL` (breaking) | `FAIL` |
| `grant_changed` | Thay đổi phân quyền truy cập (`grants` payload) | `FAIL` (breaking) | `FAIL` |
| `contract_violation` | Vi phạm danh sách cột bắt buộc hoặc hợp đồng downstream | `FAIL` (breaking) | `FAIL` |
