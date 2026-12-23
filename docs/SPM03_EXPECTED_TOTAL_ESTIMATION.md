# SP-M03 — Ước lượng `expected_total` Bền vững & Đối soát Đa nguồn (Agent 3 — F-53)

- **Commits:** `f33236b`, `46153fe`
- **Module:** `dq_ew/expected_total.py` (tái sử dụng `detect.robust_sigma`)
- **Kiểm thử:** `dq_ew/test_spm03_expected_total.py`

---

## 1. Thứ tự Ưu tiên Nguồn & Đối soát Xung đột

1. **`ETL_METADATA` / `MANUAL_OVERRIDE`** (kiểm tra độ mới `data_freshness` và mâu thuẫn với lịch sử).
2. **`SOURCE_MANIFEST` / `SOURCE_CONTROL_TOTAL`** (đối chứng độc lập: nếu khớp với ETL $\rightarrow$ xác nhận `corroborated`; nếu lệch $>4\%$ $\rightarrow$ cờ `TOTAL_SOURCE_CONFLICT` và đối chiếu với lịch sử).
3. **`HISTORICAL_PROFILE`** (chỉ từ các batch hoàn thành hợp lệ trước `eval_time`).
4. **`STATISTICAL_FORECAST`** (hồ sơ mùa vụ theo thứ/lễ/cuối tháng/cuối quý).
5. **`UNKNOWN` / `INSUFFICIENT`** (`point_estimate=None` — tuyệt đối không bịa số liệu).

---

## 2. So sánh 11 Phương pháp Thống kê Đã Triển khai (`compare_historical_estimators()`)

| Phương pháp | Công thức / Bản chất | Điểm mạnh | Giới hạn | Vai trò runtime |
|---|---|---|---|---|
| `median` | Trung vị toàn chuỗi lịch sử | Bền vững với ngoại lai | Chậm theo xu hướng tăng/giảm | Baseline tham chiếu |
| `trimmed_mean` | Trung bình cắt 10% hai đầu | Ổn định trên nhiễu nhẹ | Kém hơn median khi có outlier lớn | So sánh |
| `robust_mad` | $\text{median} \pm 1.4826 \cdot \text{MAD}$ | Ước lượng độ phân tán bền vững | Có thể bằng 0 khi chuỗi ít biến động | Tính biên `sigma` |
| `p60 / p75 / p80 / p90` | Phân vị tuyến tính trên lịch sử | Giảm rủi ro ước lượng thiếu | Tăng false alarm nếu dùng cố định | So sánh (không chốt cứng `Q-M02.1-02`) |
| `dow_profile` | Trung vị cùng thứ trong tuần ($n_{\text{dow}} \ge 3$) | Bắt tốt chu kỳ tuần | Cold-start chậm (cần $\ge 21$ ngày) | Thành phần adaptive |
| `rolling_profile` | Trung vị cửa sổ trượt 10 batch + độ dốc có chặn $\pm 20\%$ | Theo sát xu hướng & regime shift | Nhạy hơn khi cỡ mẫu nhỏ | Thành phần adaptive |
| `regime_profile` | Trung vị cùng chế độ lịch (`eom|eoq`, `holiday`, `weekend`) | Bắt đột biến cuối tháng/cuối quý | Cần $\ge 2$ kỳ cùng chế độ | Thành phần adaptive |
| `adaptive_weighted` | Tổ hợp trọng số theo độ mới + chế độ lịch + DOW | Cân bằng bias/variance tốt nhất | Cần $\ge 3$ batch lịch sử | **Mặc định đề xuất** |
| `prediction_interval` | Khoảng sai số dự báo 1 bước walk-forward ngoài mẫu | Phản ánh đúng độ bất định thực tế | Cần $\ge 3$ batch lịch sử | Sinh `[lower_bound, upper_bound]` |

---

## 3. Công thức Co cụm Empirical-Bayes Khi Có Mâu thuẫn Nguồn (Giải quyết F-53 Không Cộng Độ lệch Cố định)

Khi nguồn metadata báo `primary_v` mâu thuẫn với phân phối lịch sử (`|rel_diff| > 4%` và `z_diff >= 2.0`), không có xác nhận từ nguồn thứ hai, không phải đột biến quy mô lớn ($>35\%$, ví dụ tăng gấp đôi `size_surge_2x_late`) và `loaded_rows` chưa vượt biên lịch sử:

$$w_{\text{hist}} = \min\!\left(0.88,\; \frac{n_{\text{hist}}}{n_{\text{hist}} + 1.5}\right), \qquad \hat{T}_{\text{point}} = (1 - w_{\text{hist}})\cdot T_{\text{reported}} + w_{\text{hist}}\cdot \hat{T}_{\text{hist}}$$

$$\hat{T}_{\text{low}} = \min(T_{\text{reported}}, \text{PI}_{\text{lo}}), \qquad \hat{T}_{\text{high}} = \max(T_{\text{reported}}, \text{PI}_{\text{hi}})$$

- **Khi metadata đúng ($0\%$ sai số):** `source_conflict = False` $\rightarrow$ $\hat{T}_{\text{point}} = T_{\text{reported}}$ (**không cộng bất kỳ tỷ lệ cố định nào**!).
- **Khi metadata thiếu (`-10%`, `-20%`, `-30%`):** $\hat{T}_{\text{point}}$ co về vùng lịch sử và nếu `loaded_rows > point` ở batch đang chạy, sàn vật lý `max(loaded * 1.08, hist)` ngăn kết luận hoàn thành giả.
- **Khi metadata thừa (`+5%`, `+10%`, `+20%`, `+30%`):** $\hat{T}_{\text{point}}$ co về vùng lịch sử giúp cắt giảm mạnh cảnh báo giả.
- **Khi không có lịch sử (Single-Source-Only):** Không suy diễn giá trị thật vô căn cứ; gán `confidence = LOW`, `reason_code = INSUFFICIENT_HISTORY`, biên bất định $\pm 10\%$.
