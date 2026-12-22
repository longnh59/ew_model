# SP-M01 — Kiểm kê Đầy đủ Thuật toán Phát hiện & Lớp ML (`dq_ew`)

- **Phạm vi kiểm kê:** Đọc trực tiếp mã nguồn `dq_ew/detect.py`, `dq_ew/engine.py`, `dq_ew/ml_layer.py`, `dq_ew/simulate.py`, `dq_ew/rules_validator.py`, `dq_ew/defaults.json`, `dq_ew/policy.json`, `dq_ew/monitors.csv`.
- **Nguyên tắc:** Không sửa bất kỳ dòng mã thuật toán hay ngưỡng nào trong `dq_ew/`; phân loại trung thực theo 6 nhóm năng lực (**A–F**), **không gọi phát hiện bất thường phản ứng là dự báo sớm**.

---

## 1. Phân loại năng lực chuẩn (A – F)

| Ký hiệu | Nhóm năng lực | Định nghĩa nghiêm ngặt |
|---|---|---|
| **A** | **Rule validation** | Kiểm tra ngưỡng/quy tắc tĩnh hoặc so sánh sai khác cấu trúc sau khi sự kiện/kỳ dữ liệu đã sinh ra. |
| **B** | **Anomaly detection** | Phát hiện điểm/phân phối bất thường tại thời điểm hiện tại dựa trên phân phối lịch sử (phản ứng sau khi dữ liệu đã nạp). |
| **C** | **Trend / Drift detection** | Phát hiện xu hướng/trôi dạt tích lũy qua nhiều kỳ; có thể đóng vai trò **chỉ báo sớm dẫn dắt** trước khi chạm ngưỡng cứng SLA nếu drift diễn ra từ từ. |
| **D** | **Forecasting** | Dự báo giá trị tương lai (1 bước hoặc nhiều bước) để định lượng sai số dự báo hoặc ước lượng quỹ đạo. |
| **E** | **Predictive early warning** | **Cảnh báo sớm thực thụ** trước thời điểm vi phạm SLA/hạn chót/ngưỡng tài nguyên dựa trên tiến độ hiện hành hoặc tốc độ tiêu hao (lead time > 0). |
| **F** | **Root cause analysis** | Xác định hoặc khoanh vùng nguyên nhân gốc (theo cấu trúc lineage hoặc phân tích nhân quả). |

### Bảng tổng hợp phân loại 9 phương pháp + 4 thành phần ML

| # | Thành phần | Tệp:Dòng | Phân loại chính xác | Cảnh báo trước sự cố? |
|---|---|---|---|---|
| 1 | `MAD` | `dq_ew/detect.py:10-32`, `dq_ew/engine.py:587-639` | **B. Anomaly detection** | **Không** (phản ứng sau nạp) |
| 2 | `HOLT_WINTERS` | `dq_ew/detect.py:117-173`, `dq_ew/engine.py:641-660` | **D. Forecasting + B. Anomaly detection** | **Không** ở chế độ kiểm tra điểm hiện tại (chỉ dự báo 1 bước để phát hiện lệch) |
| 3 | `STL` | `dq_ew/detect.py:176-221`, `dq_ew/engine.py:641-660` | **D. Forecasting + B. Anomaly detection** | **Không** (phản ứng trên sai số 1 bước) |
| 4 | `CUSUM` | `dq_ew/detect.py:35-45`, `dq_ew/engine.py:662-700` | **C. Trend detection** | **Có điều kiện** (phát hiện drift chậm trước khi vượt ngưỡng cứng, nhưng chỉ phát `WARN` cần `consecutive=3`) |
| 5 | `PSI` | `dq_ew/detect.py:48-62`, `dq_ew/engine.py:702-721` | **B. Anomaly detection** (distribution drift) | **Không** (phản ứng sau khi kỳ nạp xong) |
| 6 | `ETA` | `dq_ew/detect.py:65-81`, `dq_ew/engine.py:723-758` | **E. Predictive early warning** | **CÓ** (dự báo trễ hạn `05:00` từ giữa batch lúc `01:30–03:30`) |
| 7 | `DAYS_LEFT` | `dq_ew/detect.py:84-97`, `dq_ew/engine.py:760-768` | **E. Predictive early warning** + **D. Forecasting** | **CÓ** (dự báo còn `< 14` / `< 3` ngày trước khi đầy dung lượng) |
| 8 | `RULE` | `dq_ew/detect.py:100-105`, `dq_ew/engine.py:770-773` | **A. Rule validation** *(ngoại lệ `OP-05` đếm ngược hạn chứng chỉ là E tất định)* | **Không** (trừ `OP-05` `credential_days_left`) |
| 9 | `STATE_DIFF` | `dq_ew/detect.py:108-114`, `dq_ew/engine.py:775-788` | **A. Rule validation** (so sánh cấu trúc) | **Không** (phản ứng sau khi schema/quyền đã đổi) |
| M1 | `AlertClassifier` | `dq_ew/ml_layer.py:76-141`, `dq_ew/engine.py:872-880, 1150-1179` | **Hậu xử lý giảm nhiễu** (triage xác suất báo động giả) | **Không** (chỉ hạ kênh cảnh báo P2/P3) |
| M2 | `MultivariateDetector` | `dq_ew/ml_layer.py:145-199`, `dq_ew/engine.py:1131-1147, 1181-1196` | **B. Anomaly detection** (đa chiều) | **Không** *(và hiện chưa gắn vào `replay()`/`_handle()`)* |
| M3 | `CrossSeriesForecaster` | `dq_ew/ml_layer.py:203-242`, `dq_ew/engine.py:608-617, 901-942` | **B. Anomaly detection** (cold-start mượn peer) | **Không** (giảm khoảng mù cold-start, vẫn phản ứng sau nạp) |
| M4 | `MLEtaPredictor` | `dq_ew/ml_layer.py:246-301`, `dq_ew/engine.py:743-753, 1198-1235` | **E. Predictive early warning** + **D. Forecasting** | **CÓ** (thay ETA tuyến tính khi batch có hành vi phi tuyến) |

*(Ghi chú về nhóm **F. Root cause analysis**: Lớp thống kê/ML hiện tại **không** thực hiện phân tích nhân quả thống kê. `engine.py:854-863` chỉ thực hiện gộp sự cố cha–con theo đồ thị lineage tĩnh trong `tables.csv`, còn `om_ai_advisor.py` chỉ sinh giả thuyết đọc-chỉ.)*

---

## 2. Kiểm kê chi tiết 15 chiều cho 9 phương pháp phát hiện

### 2.1. `MAD` (Median Absolute Deviation Band)
1. **Bài toán nghiệp vụ:** Phát hiện biến động bất thường điểm đơn của sản lượng (`rows_inserted`, `row_count_delta`, `segment_row_count`), tỷ lệ lỗi (`null_rate`, `rule_fail_rate`), hồ sơ số (`mean`, `p95`, `max`, `sum`), truy cập (`access_volume`), thời gian chạy (`job_runtime`).
2. **Công thức & đầu vào:** `m = median(history)`, `σ = 1.4826 * MAD` (fallback `1.2533 * mean|x-m|`); tùy chọn `pooled_sigma` (`engine.py:542-571`) gộp sai số tương đối/tuyệt đối giữa các mùa; `z = (value - m) / σ`. Đầu vào: lịch sử cùng mùa (`dow`/`how`/`none`), `min_points=5`, `max_points=12`.
3. **Đầu ra:** `(status, m, σ, lo, hi, z)` với `FAIL` khi `|z| > k_fail` (`3.5` Tier 1; `4.0` Tier 2–4; `4.8` cho phân đoạn/truy cập), `WARN` khi `|z| > k_fail - 1`.
4. **Điều kiện sử dụng:** Chuỗi ổn định dừng theo mùa (stationarity theo thứ trong tuần/giờ trong tuần), không có xu hướng dốc mạnh.
5. **Cỡ mẫu tối thiểu:** `min_points = 5` (`defaults.json:7`), tối đa 12 điểm gần nhất (`defaults.json:8`).
6. **Cold-start:** Dưới 5 điểm cùng mùa sẽ gộp lịch sử tất cả mùa (`history_all`) kèm sàn `min_rel_sigma = 0.145` (`engine.py:596-606, 629`), hoặc gọi `CrossSeriesForecaster` nếu bật `cross_series=True` (`engine.py:608-617`); nới độ rộng `1 + 0.30*(10-n)/5` khi `5 ≤ n < 10` (`detect.py:22-24`).
7. **Mùa vụ:** Hỗ trợ tốt mùa vụ tuần (`dow`) và giờ-trong-tuần (`how`), nhưng **không** có mùa vụ tháng/quý/năm.
8. **Ngày lễ:** Bỏ qua hoàn toàn (`SKIP`) khi ngày nằm trong `holidays.csv` hoặc `maintenance.csv` (`engine.py:352, 580-581`) → **điểm mù P1 nếu sự cố thật xảy ra ngày lễ**.
9. **Missing data:** Chỉ lấy các bản ghi `is_final=1, excluded=0, observed_for < cur`; không bị lệch pha như HW/STL vì lọc theo thứ trong tuần (`same_season`).
10. **Mẫu số nhỏ:** Tự `SKIP` khi `denominator < 1000` (`engine.py:584-585`); thêm sàn Poisson `σ ≥ √m` cho `segment_row_count` (`engine.py:634-636`).
11. **Data leakage:** Không rò rỉ tương lai (`observed_for < cur` + `is_final=1` đã qua `settle_minutes=60`).
12. **Độ phức tạp:** `O(n log n)` với `n ≤ 12` (cực nhanh, < 1 ms).
13. **Trường hợp sai:** Mù với drift chậm kéo dài (trung vị trượt theo xu hướng); chuỗi hằng số `σ = 0` nhảy `z = inf` khi đổi cực nhỏ; ngày lễ không khai báo trước gây báo động giả; chuỗi có xu hướng tăng đều gây sai số cao (`MAE = 3,472` trong benchmark).
14. **Khả năng dự báo trước sự cố:** **Không** (chỉ phát hiện sau khi kỳ dữ liệu đã nạp).
15. **Bằng chứng:** `dq_ew/detect.py:10-32`, `dq_ew/engine.py:542-571, 580-639`, `dq_ew/defaults.json:2-13`.

### 2.2. `HOLT_WINTERS` (Triple Exponential Smoothing)
1. **Bài toán nghiệp vụ:** Theo dõi chuỗi sản lượng/chỉ số vừa có **xu hướng tuyến tính** vừa có **mùa vụ tuần**.
2. **Công thức & đầu vào:** San mũ ba bậc (`α=0.3, β=0.1, γ=0.2`, `season_len=7`, `seasonal='add'|'mul'`). Khi `7 ≤ n < 14`, dùng fallback hồi quy tuyến tính OLS + MAD phần dư nhân `1.20/1.10` và sàn `1.5%` (`detect.py:123-135`).
3. **Đầu ra:** `(status, forecast, σ, lo, hi, z)` tại thời điểm hiện tại.
4. **Điều kiện sử dụng:** Chuỗi đều đặn hằng ngày không khuyết kỳ, chu kỳ mùa vụ cố định 7 ngày.
5. **Cỡ mẫu tối thiểu:** `7` điểm (fallback tuyến tính), `14` điểm (`2 * m`) cho bản đầy đủ mùa vụ.
6. **Cold-start:** Trả `SKIP` nếu `< 7` điểm (`engine.py:648-650`).
7. **Mùa vụ:** Chỉ hỗ trợ **1 chu kỳ duy nhất** (`season_len=7`), không tách đa mùa vụ (tuần + tháng).
8. **Ngày lễ:** `SKIP` nếu `excluded=1` (`engine.py:580-581`).
9. **Missing data:** **LỖI NGHIÊM TRỌNG — LỆCH PHA MÙA VỤ:** `engine.py:645` nối các bản ghi hiện có thành mảng dày đặc rồi `detect.py:146,162` lấy chỉ số `t % m` theo vị trí mảng thay vì thứ lịch (`weekday`). Chỉ cần khuyết 1 ngày lễ/outage, toàn bộ pha mùa vụ dịch đi 1 ngày và gây báo động giả liên tiếp (đã chứng minh ở kịch bản `S18`: 3 FP liên tiếp với `z = -11.31`!).
10. **Mẫu số nhỏ:** Kế thừa ngưỡng `min_denominator = 1000` tại `engine.py:584-585`.
11. **Data leakage:** Không dùng điểm tương lai; tuy nhiên tại đúng `n == 2*m` (`detect.py:164-168`), fallback tính phần dư **in-sample** dùng `level, trend, seasonals` cuối chuỗi → hơi lạc quan hóa `σ`.
12. **Độ phức tạp:** `O(n)` với `n ≤ 84` (`12 * m`).
13. **Trường hợp sai:** Khuyết 1 ngày gây lệch pha `t % 7`; tham số `α, β, γ` cố định không tối ưu hóa theo chuỗi; không chống outlier mạnh trong bước cập nhật `level/trend/seasonal`.
14. **Khả năng dự báo trước sự cố:** Có thể dùng làm **bộ dự báo 1 bước** (nhóm D), nhưng trong `engine.py:641-660` chỉ dùng để chấm bất thường phản ứng cho `value` đã xảy ra.
15. **Bằng chứng:** `dq_ew/detect.py:117-173`, `dq_ew/engine.py:641-660`.

### 2.3. `STL` (Simplified Median Seasonal-Trend Decomposition)
1. **Bài toán nghiệp vụ:** Tách thành phần xu hướng cục bộ + mùa vụ bền vững bằng trung vị cho chuỗi có xu hướng phi tuyến nhẹ và mùa vụ tuần.
2. **Công thức & đầu vào:** 2 vòng lặp: trung bình trượt tâm độ rộng `m` → trung vị mùa vụ theo `pos = t % m` → khử mùa vụ → hồi quy tuyến tính cục bộ trên cửa sổ `2*m` → ngoại suy xu hướng 1 bước từ đuôi `4*m` điểm (`detect.py:176-221`).
3. **Đầu ra:** `(status, forecast, σ, lo, hi, z)`.
4. **Điều kiện sử dụng:** Chuỗi đều đặn theo ngày, `n ≥ 14`, không khuyết kỳ.
5. **Cỡ mẫu tối thiểu:** `2 * m = 14` (`detect.py:180-181`, `engine.py:648`).
6. **Cold-start:** `SKIP` khi `< 14` điểm.
7. **Mùa vụ:** Chỉ 1 chu kỳ cố định (`season_len=7`).
8. **Ngày lễ:** `SKIP` khi `excluded=1`.
9. **Missing data:** **Cùng lỗi lệch pha `t % m`** như `HOLT_WINTERS` khi khuyết ngày (`detect.py:195, 198, 217`).
10. **Mẫu số nhỏ:** `min_denominator = 1000`.
11. **Data leakage:** **Ước lượng `σ` bị lạc quan (in-sample):** `detect.py:210` tính phần dư `series[t] - trend[t] - seasonal[t % m]` bằng bộ làm mượt tâm hai phía (`trend[t]` dùng cả điểm trước và sau `t` trong lịch sử), khiến `σ` in-sample nhỏ hơn sai số dự báo 1 bước thực tế → gây báo động giả trước bất thường (đã tái hiện ở kịch bản `S20`: 3 pre-anomaly FPs!).
12. **Độ phức tạp:** `O(n * m)` (mỗi điểm hồi quy cục bộ trên cửa sổ `2*m`).
13. **Trường hợp sai:** Báo động giả trên chuỗi nhiễu AR(1) do `σ` in-sample bị bó hẹp; lệch pha khi mất ngày; chậm hơn MAD/HW nếu mở rộng hàng nghìn chuỗi.
14. **Khả năng dự báo trước sự cố:** Dự báo điểm 1 bước tốt nhất trong benchmark (`MAE = 810.58`), nhưng trong `engine.py` vẫn là phát hiện phản ứng trên kỳ đã nạp.
15. **Bằng chứng:** `dq_ew/detect.py:176-221`, `dq_ew/engine.py:641-660`.

### 2.4. `CUSUM` (Two-Sided Clipped Standardized Cumulative Sum)
1. **Bài toán nghiệp vụ:** Phát hiện trôi dạt chậm kéo dài (`null_rate` tăng âm thầm, `job_runtime` chậm dần từng phút mỗi ngày) mà `MAD` đơn điểm bỏ sót.
2. **Công thức & đầu vào:** Chuẩn hóa phần dư theo mùa `z_t = clip(r_t / σ, -3, 3)`; `S+_t = max(0, S+_{t-1} + z_t - k)`, `S-_t = max(0, S-_{t-1} - z_t - k)` với `k = 0.5, h = 5.0, window_days = 56` (`defaults.json:14`, `detect.py:35-45`).
3. **Đầu ra:** Chỉ phát `WARN` hoặc `PASS` (KHÔNG bao giờ phát `FAIL`), `score = max(S+, S-)`.
4. **Điều kiện sử dụng:** Chuỗi đủ lịch sử nền sạch ở nửa đầu cửa sổ 56 ngày để ước lượng `σ`.
5. **Cỡ mẫu tối thiểu:** `min_points = 5` + ít nhất 2 phần dư (`engine.py:686`).
6. **Cold-start:** Nếu lịch sử cùng mùa `< 5`, fallback sang `history_all` (`engine.py:678-685`).
7. **Mùa vụ:** Khử trung vị theo `same_season` (`dow`).
8. **Ngày lễ:** `SKIP` khi `excluded=1`.
9. **Missing data:** Bỏ qua ngày thiếu, dùng các ngày có dữ liệu trong cửa sổ 56 ngày.
10. **Mẫu số nhỏ:** `min_denominator = 1000`.
11. **Data leakage:** Không dùng điểm tương lai; tuy nhiên `engine.py:688-690` ước lượng `σ` từ nửa đầu phần dư (`res[:len(res)//2]`) — nếu drift bắt đầu sớm trong cửa sổ 56 ngày, `σ` bị phình to làm giảm độ nhạy.
12. **Độ phức tạp:** `O(W)` với `W ≤ 56`.
13. **Trường hợp sai:** Chỉ phát `WARN` nên theo `defaults.json:6` cần `consecutive.WARN = 3` mới mở sự cố (trễ thêm 2 ngày); chưa được cấu hình cho `rows_inserted` trong `monitors.csv`; không tự reset sau khi đã báo nếu người vận hành không đóng `"thay đổi có chủ đích"`.
14. **Khả năng dự báo trước sự cố:** **Có vai trò chỉ báo sớm dẫn dắt (Nhóm C)** cho drift từ từ: trong benchmark, `S04` (NULL drift) báo trước ngưỡng 5% tới **18 ngày (`25,920 phút`)** và `S25` (runtime creep) báo trước ngưỡng 120 phút tới **13 ngày (`18,720 phút`)**.
15. **Bằng chứng:** `dq_ew/detect.py:35-45`, `dq_ew/engine.py:662-700`, `dq_ew/defaults.json:6,14`.

### 2.5. `PSI` (Population Stability Index)
1. **Bài toán nghiệp vụ:** Phát hiện dịch chuyển phân phối biến phân loại (`loai_giao_dich`, `nhom_tuoi` cho ML feature).
2. **Công thức & đầu vào:** `PSI = Σ (a_i - e_i) * ln(a_i / e_i)`, gộp các nhóm có tỷ trọng `< 0.01` vào `"Khác"`; so với tổng phân phối của `ref_points = 4` kỳ gần nhất (`defaults.json:15`, `detect.py:48-62`).
3. **Đầu ra:** `FAIL` nếu `PSI ≥ 0.25`, `WARN` nếu `PSI ≥ 0.10`, ngược lại `PASS`.
4. **Điều kiện sử dụng:** Biến phân loại có phân phối tổng hợp (`payload` dạng `{category: count}`).
5. **Cỡ mẫu tối thiểu:** `ref_points = 4` kỳ tham chiếu.
6. **Cold-start:** Fallback gộp `history_all` nếu cùng mùa `< 4` kỳ (`engine.py:707-711`).
7. **Mùa vụ:** Hỗ trợ lọc tham chiếu theo `dow`.
8. **Ngày lễ:** `SKIP` khi `excluded=1`.
9. **Missing data:** Bỏ qua kỳ thiếu, lùi lấy 4 kỳ gần nhất có dữ liệu.
10. **Mẫu số nhỏ:** `min_denominator = 1000`; `detect.py:57` bảo vệ chia 0 bằng `ta = sum(...) or 1`.
11. **Data leakage:** Không có rò rỉ tương lai.
12. **Độ phức tạp:** `O(K)` với `K` là số danh mục.
13. **Trường hợp sai:** **Lỗ hổng `detect.py:59`:** `if oa > 0 and oe > 0:` bỏ qua hoàn toàn nhóm `"Khác"` khi chỉ có một phía dương — tức là nếu xuất hiện mã rác mới chiếm `< 1%` (ví dụ 0.6% ở kịch bản `S22`), giá trị đóng góp vào PSI bằng `0` thay vì làm mượt Laplace/ε! Ngoài ra không đo được drift biến liên tục nếu chưa rời rạc hóa (binning).
14. **Khả năng dự báo trước sự cố:** **Không** (phản ứng sau khi dữ liệu kỳ mới đã nạp).
15. **Bằng chứng:** `dq_ew/detect.py:48-62`, `dq_ew/engine.py:702-721`, `dq_ew/defaults.json:15`.

### 2.6. `ETA` (Estimated Time of Arrival — Dự báo trễ SLA giữa batch)
1. **Bài toán nghiệp vụ:** Cảnh báo sớm khi batch nạp ban đêm đang chạy chậm và có nguy cơ vượt hạn `05:00` (`LW04.raw.eta`).
2. **Công thức & đầu vào:** Tốc độ hiệu dụng `rate_eff = smoothed_rate(rates, α=0.3, cv_trigger=0.3)` (`detect.py:65-72`); `ETA = now + (expected_total - loaded) / rate_eff`; `late = (ETA - deadline)/60` (`detect.py:75-81`).
3. **Đầu ra:** `WARN` nếu `late > 0`, `PASS` nếu `≤ 0`; yêu cầu `consecutive_n = 2` trong `monitors.csv:56` để mở sự cố.
4. **Điều kiện sử dụng:** Bảng có khai báo `deadline` trong `tables.csv` và collector đẩy `load_progress` định kỳ nhiều mốc trong lúc batch đang chạy.
5. **Cỡ mẫu tối thiểu:** `1` mốc tiến độ (nếu có `expected_total` trong payload hoặc `≥ 1` kỳ lịch sử `rows_inserted`).
6. **Cold-start:** Nếu thiếu cả `expected_total` và lịch sử `rows_inserted`, trả `SKIP` (`engine.py:735-736`).
7. **Mùa vụ:** `expected_total` mặc định lấy trung vị `rows_inserted` cùng `dow` (`engine.py:731-733`).
8. **Ngày lễ:** **KHÔNG bị `SKIP`** khi `excluded=1` (`engine.py:580` không liệt kê `ETA`) — điểm cộng tốt cho SLA!
9. **Missing data:** Phụ thuộc collector đẩy checkpoint đúng giờ; nếu mất checkpoint không thể tính tốc độ.
10. **Mẫu số nhỏ:** Không áp dụng `min_denominator`.
11. **Data leakage:** Không có ở nhánh tuyến tính (`collected_at < p["collected_at"]` tại `engine.py:727`).
12. **Độ phức tạp:** `O(C)` với `C` là số checkpoint trong 1 đêm (~3–10).
13. **Trường hợp sai:** Giả định tốc độ không đổi (tuyến tính) thất bại nặng trên batch phi tuyến có giai đoạn đuôi chậm (`S28`: Linear ETA báo `145p` bỏ sót trễ hạn trong khi thực tế `210p > 175p`; `OOS MAE = 53.16 phút`); chỉ trả `WARN` không tự nâng lên `FAIL` kể cả khi `rate_eff == 0` (treo job); `consecutive_n = 2` làm trễ cảnh báo 1 chu kỳ lấy mẫu.
14. **Khả năng dự báo trước sự cố:** **CÓ — Cảnh báo sớm thực thụ (Nhóm E)** (`S27`: mở sự cố lúc `02:30`, trước hạn `05:00` tới **`+150 phút`**).
15. **Bằng chứng:** `dq_ew/detect.py:65-81`, `dq_ew/engine.py:723-758`, `dq_ew/monitors.csv:56`.

### 2.7. `DAYS_LEFT` (Dự báo số ngày còn lại trước ngưỡng dung lượng)
1. **Bài toán nghiệp vụ:** Cảnh báo sớm dung lượng lưu trữ (`LW11.raw.storage`) trước khi chạm trần 2 TB.
2. **Công thức & đầu vào:** Hồi quy tuyến tính OLS độ dốc tăng trưởng trên 2 cửa sổ gần nhất `7` ngày và `30` ngày (`len >= 3`); lấy `min((limit - current) / slope)` (`detect.py:84-97`).
3. **Đầu ra:** `FAIL` nếu `< 3` ngày (kèm `bump=True`), `WARN` nếu `< 14` ngày, ngược lại `PASS` (`engine.py:766-768`).
4. **Điều kiện sử dụng:** Chuỗi dung lượng tích lũy có ít nhất 3 ngày lịch sử.
5. **Cỡ mẫu tối thiểu:** `3` điểm (`detect.py:92`).
6. **Cold-start:** Dưới 3 điểm trả `inf` (`PASS`).
7. **Mùa vụ:** Không tách mùa vụ.
8. **Ngày lễ:** Không bị `SKIP` bởi `excluded=1`.
9. **Missing data:** Tính theo `toordinal()` thực tế nên **chịu được ngày khuyết** (điểm cộng lớn so với HW/STL!).
10. **Mẫu số nhỏ:** Không áp dụng.
11. **Data leakage:** Không có (`observed_for < cur`).
12. **Độ phức tạp:** `O(W)` với `W ≤ 30`.
13. **Trường hợp sai:** Đánh giá thấp tốc độ tăng trưởng **hàm mũ** (`S31`: báo muộn 2 ngày so với mục tiêu 14 ngày); nhạy với đợt nạp bù (backfill) ngắn 3 ngày trên cửa sổ 7 ngày gây báo động giả; trả `inf` khi `slope ≤ 0` kể cả khi đĩa đã đầy `98%`!
14. **Khả năng dự báo trước sự cố:** **CÓ — Cảnh báo sớm thực thụ (Nhóm E)** (`S30`: báo trước **`14 ngày` / `20,160 phút`**).
15. **Bằng chứng:** `dq_ew/detect.py:84-97`, `dq_ew/engine.py:760-768`, `dq_ew/defaults.json:17`.

### 2.8. `RULE` (Static Threshold Comparison)
1. **Bài toán nghiệp vụ:** Kiểm tra ngưỡng cứng nghiệp vụ/kỹ thuật (`duplicate_count > 0`, `orphan_rate > 0.001`, `recon_diff > 0.005`, `join_ratio > 1.0`, `job_status < 1`, `hours_since_last_load > 6`, `VN-CCCD`, `VN-UNICODE`, `credential_days_left < 14`).
2. **Công thức & đầu vào:** Toán tử `gt/lt/ge/le/eq/ne` (`detect.py:6-7, 100-105`), hỗ trợ `abs=True` (`engine.py:771`).
3. **Đầu ra:** `FAIL`, `WARN`, hoặc `PASS`.
4. **Điều kiện sử dụng:** Có quy tắc nghiệp vụ rõ ràng, không đổi theo mùa vụ.
5. **Cỡ mẫu tối thiểu:** `1` điểm (không cần lịch sử).
6. **Cold-start:** Hoạt động ngay từ ngày đầu (không cold-start).
7. **Mùa vụ:** Không hỗ trợ.
8. **Ngày lễ:** Vẫn chạy bình thường trong ngày lễ (`engine.py:580` không loại trừ `RULE`).
9. **Missing data:** Chỉ đánh giá khi có bản ghi gửi vào (nếu collector chết hẳn, cần `OP06.engine.heartbeat`).
10. **Mẫu số nhỏ:** Áp dụng `min_denominator = 1000` nếu bản ghi có trường `denominator`.
11. **Data leakage:** Không có.
12. **Độ phức tạp:** `O(1)`.
13. **Trường hợp sai:** Cứng nhắc với dữ liệu có tăng trưởng/mùa vụ; không cảnh báo trước khi vi phạm (trừ ngoại lệ đếm ngược tất định `OP-05` hạn chứng chỉ).
14. **Khả năng dự báo trước sự cố:** **Không** (Nhóm A phản ứng; riêng `OP-05` là đếm ngược ngày hết hạn).
15. **Bằng chứng:** `dq_ew/detect.py:6-7, 100-105`, `dq_ew/engine.py:770-773`.

### 2.9. `STATE_DIFF` (Structural Snapshot Diff)
1. **Bài toán nghiệp vụ:** Phát hiện thay đổi cấu trúc bảng (`schema_snapshot`) và phân quyền (`grant_snapshot`).
2. **Công thức & đầu vào:** So sánh 2 dict JSON `{col: type}`: `added`, `removed`, `changed`; `is_changed = any(diff.values())` (`detect.py:108-114`). Nếu `reset_columns=True`, tự reset baseline cho các cột bị `removed`/`changed` (`engine.py:783-787`).
3. **Đầu ra:** `FAIL` nếu có bất kỳ khác biệt nào, ngược lại `PASS`.
4. **Điều kiện sử dụng:** Cần snapshot định kỳ dạng JSON ổn định.
5. **Cỡ mẫu tối thiểu:** `2` snapshot (snapshot đầu trả `PASS` `"snapshot đầu tiên"`).
6. **Cold-start:** Snapshot đầu tiên làm gốc.
7. **Mùa vụ / Ngày lễ / Missing data / Mẫu số nhỏ / Leakage:** Không áp dụng mùa vụ; chạy cả ngày lễ; so với snapshot liền trước bất kể khoảng cách ngày; không leakage.
8. **Độ phức tạp:** `O(|keys|)`.
9. **Trường hợp sai:** **Báo động giả trên tiến hóa schema tương thích ngược (`S24`)**: mọi cột mới thêm vào (`added` không rỗng) đều bị đánh `FAIL P1` ngang với xóa cột/đổi kiểu (`detect.py:113`, `engine.py:788`).
10. **Khả năng dự báo trước sự cố:** **Không** (phản ứng sau khi DDL/GRANT đã thực thi).
11. **Bằng chứng:** `dq_ew/detect.py:108-114`, `dq_ew/engine.py:775-788`.

---

## 3. Kiểm kê chi tiết 4 thành phần ML (`dq_ew/ml_layer.py`)

### M1. `AlertClassifier` (`ml_layer.py:76-141`, `engine.py:872-880, 1150-1179`)
- **Bài toán & công thức:** Hồi quy logistic có chính quy hóa L2 (`lr=0.1, l2=0.1, epochs=300`) trên 6 đặc trưng `[1, fp_rate, |z|/10, is_fail, is_weekend, count/5, sev_idx/2]` để dự đoán xác suất sự cố thật `p_real`. Nếu `p_real < 0.35`, hạ kênh cảnh báo về `daily_digest` (nhưng **cấm hạ P1** tại `ml_layer.py:139`).
- **Cỡ mẫu & Cold-start:** `min_samples = 10` sự cố đã đóng và phải đủ cả 2 lớp (`0` và `1`).
- **3 Lỗ hổng nghiêm trọng phát hiện từ mã nguồn:**
  1. **Rò rỉ kiểm định in-sample (`ml_layer.py:121-125`):** Điều kiện kích hoạt `self.active = brier_ml < brier_base * 0.95` được đánh giá **ngay trên tập huấn luyện `X, y`**! Với `n = 14` và 7 tham số, mô hình quá khớp trên nhiễu ngẫu nhiên vẫn vượt cổng kích hoạt tới **2/3 seed** trong benchmark, làm OOS Brier tệ hơn prior (`0.3175` vs `0.2867`).
  2. **Rò rỉ mục tiêu (Target leakage) trong đặc trưng huấn luyện (`engine.py:1160-1170`):** `fp_rate` của mỗi monitor được tính trên toàn bộ `rows` bao gồm cả chính dòng `r` đang huấn luyện!
  3. **Lệch train–serve (Train-serve skew) (`engine.py:874`):** Lúc huấn luyện dùng `fp_rate` lịch sử thực, nhưng lúc suy luận lại **gán cứng `0.1` (`self._ml_clf.featurize(0.1, ...)`)** — làm OOS Brier suy giảm gần **3 lần** (`0.0478` vs `0.0167`)!

### M2. `MultivariateDetector` (`ml_layer.py:145-199`, `engine.py:1131-1147, 1181-1196`)
- **Bài toán & công thức:** Phát hiện phá vỡ tương quan đa chiều trên bảng Tier 1 bằng khoảng cách Mahalanobis `D² = (x - μ)^T Σ_s^{-1} (x - μ)` với ma trận hiệp phương sai co rút (`shrinkage = 0.25`) và ngưỡng χ² xấp xỉ Wilson–Hilferty (`z = 2.576` WARN, `3.291` FAIL).
- **Cỡ mẫu & Cold-start:** `min_history = 14` ngày có đủ vector z-score, tối thiểu `2` monitor chung.
- **Lỗ hổng phát hiện từ mã nguồn:**
  1. **Đứt kết nối vận hành:** `Engine.replay()` (`engine.py:1092-1114`) **không tự gọi** `run_multivariate_sweep()`, và chính `run_multivariate_sweep()` (`engine.py:1131-1147`) chỉ chèn dòng vào bảng `result` mà **không gọi `_handle()`** → không mở sự cố và không gửi thông báo!
  2. **Không bền vững trước outlier lịch sử:** Dùng trung bình và hiệp phương sai mẫu (`fmean`), nên một vài ngày dị biệt cũ chưa bị loại trừ sẽ làm phình `Σ` và giảm độ nhạy.

### M3. `CrossSeriesForecaster` (`ml_layer.py:203-242`, `engine.py:608-617, 901-942`)
- **Bài toán & công thức:** Giải bài toán cold-start cho phân đoạn/tỉnh mới chỉ có `2..4` điểm lịch sử bằng cách mượn độ phân tán tương đối (`rel_sigma = 1.4826 * MAD((x - pm)/pm)`) từ các chuỗi đồng cấp (`peer_series`), nhân với `own_med * target_season_ratio`.
- **Cỡ mẫu:** `min_own = 2`, `min_peer_residuals = 10`, sàn `min_rel_sigma = 0.03`.
- **Điểm mạnh / yếu:** Bắt tốt sự cố cold-start mà MAD thuần phải `SKIP` (`S19`: `FAIL z = -5.37` với chỉ 3 điểm lịch sử). Tuy nhiên giả định đồng nhất phương sai tương đối giữa các tỉnh lớn và tỉnh nhỏ (tỉnh nhỏ có nhiễu tương đối cao hơn theo định luật Poisson).

### M4. `MLEtaPredictor` (`ml_layer.py:246-301`, `engine.py:743-753, 1198-1235`)
- **Bài toán & công thức:** Hồi quy Ridge (`ridge = 1.0`) trên 7 đặc trưng `[1, elapsed_h, progress_pct, rem_M/100, 1000/rate, lin_h, is_weekend]` dự báo số phút còn lại của batch.
- **Cỡ mẫu:** `min_batches = 10` và tối thiểu `20` mẫu checkpoint.
- **Điểm mạnh / Lỗ hổng:**
  1. **Hiệu quả rất cao trên batch phi tuyến:** Trong benchmark walk-forward, giảm OOS MAE tới **73.7%** trên batch đuôi chậm (`53.16 phút` → `13.99 phút`) và cứu kịch bản P1 `S28` (+85 phút lead time).
  2. **Rò rỉ kiểm định in-sample (`ml_layer.py:282-290`):** Cổng kích hoạt `self.ml_mae < self.linear_mae` so sánh trên chính tập huấn luyện thay vì cross-validation theo batch.
  3. **Rò rỉ thời gian khi chạy `replay()` toàn cục (`engine.py:1096, 1202-1206`):** `train_ml_eta()` đọc toàn bộ `load_progress` trong DB không giới hạn `observed_for < cur_day`; nếu gọi `replay()` trên dữ liệu lịch sử nạp sẵn nhiều ngày, mô hình sẽ học cả batch tương lai!
