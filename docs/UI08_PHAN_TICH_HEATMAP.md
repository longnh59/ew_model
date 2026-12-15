# UI-08: Phân tích hiện tượng lệch dương đồng loạt trên Heatmap 34 tỉnh/thành (`LW02.src.segment_tinh`)

> Phạm vi: Chỉ phân tích định lượng nguyên nhân, **không sửa thuật toán** theo yêu cầu Mục 5 (`UI-08`) của `docs/KE_HOACH_SUA_LOI.md`.

## 1. Số liệu thực đo sau backfill 60 ngày (`2026-10-16` .. `2026-12-14`)

Truy vấn trực tiếp trên bảng `result` của `live_lab/metrics.db` cho bảng `src_hoso_trogiup`, monitor `LW02.src.segment_tinh` (`metric = segment_row_count`, `mode = ACTIVE`) tại kỳ mới nhất **`2026-12-14`** (`day_index = 59`):

| Chỉ tiêu tổng hợp (34 tỉnh/thành) | Giá trị đo được |
|---|---|
| Tổng số tỉnh/thành đánh giá | 34 / 34 |
| Trạng thái | 34 / 34 **PASS** (0 WARN, 0 FAIL) |
| Độ lệch phần trăm so với trung tâm `(value - m) / m` | **+5,84% đến +12,50%** (trung bình **+8,72%**) |
| Điểm lệch `|z|` | **0,71 đến 1,98** |
| Ngưỡng cảnh báo / lỗi của `LW02.src.segment_tinh` | `k_warn = 3,8`; `k_fail = 4,8` |

### Mẫu 6 tỉnh tiêu biểu ngày `2026-12-14`

| Tỉnh/thành | Giá trị (`value`) | Trung vị cùng thứ (`m`) | Độ lệch (`%`) | `σ` (pooled MAD) | `|z|` | Trạng thái |
|---|---:|---:|---:|---:|---:|---|
| An Giang | 142 | 127,0 | +11,81% | 8,51 | 1,76 | PASS |
| Bắc Ninh | 139 | 128,5 | +8,17% | 9,13 | 1,15 | PASS |
| Cao Bằng | 136 | 127,5 | +6,67% | 9,32 | 0,91 | PASS |
| Cà Mau | 139 | 129,5 | +7,34% | 8,51 | 1,12 | PASS |
| Cần Thơ | 145 | 129,5 | +11,97% | 8,93 | 1,74 | PASS |
| Gia Lai | 142 | 130,5 | +8,81% | 9,10 | 1,26 | PASS |

## 2. Nguyên nhân gốc về mặt dữ liệu và toán học

1. **Xu hướng tăng trưởng hữu cơ trong bộ sinh dữ liệu giả lập (`live_lab/warehouse_etl.py`):**
   Hàm `generate_day_source_rows` áp dụng hệ số tăng trưởng tuyến tính `+0,3%/ngày`:
   `growth = 1.0 + 0.003 * day_index`.
   - Tại ngày cuối của đợt backfill 60 ngày (`day_index = 59`), hệ số tăng trưởng đạt `1 + 0,003 × 59 = 1,177` (+17,7% so với ngày đầu).
   - Ở đợt backfill 91 ngày (13 tuần), độ lệch tương ứng tăng lên khoảng +10% đến +14%.

2. **Độ trễ cố hữu của trung vị lịch sử cùng thứ (`MAD`, `seasonality = dow`):**
   - `LW02.src.segment_tinh` so sánh ngày hiện tại với trung vị (`m`) của tối đa `max_points = 12` điểm cùng thứ trong tuần trước đó (trong backfill 60 ngày có 8 điểm cùng thứ, trung vị rơi quanh `day_index ≈ 28..31`, tức `growth ≈ 1,084..1,093`).
   - Độ lệch lý thuyết giữa điểm hiện tại và trung vị lịch sử:
     `(1,177 − 1,087) / 1,087 ≈ +8,28%`, khớp sát với mức trung bình thực đo **+8,72%** trên 34 tỉnh (phần chênh ±3% đến từ nhiễu ngẫu nhiên từng tỉnh).

3. **Tại sao cả 34 tỉnh đều `PASS` dù lệch +5,84%..+12,50%:**
   - Do xu hướng tăng nằm ngay trong cửa sổ lịch sử, phần dư leave-one-out của `pooled_sigma` (DEC-21) mở rộng độ lệch chuẩn `σ` lên khoảng `8,5–9,3` dòng (~6,6%–7,3% của trung vị `m`).
   - Kết hợp với ngưỡng điều chỉnh đa kiểm định `k_fail = 4,8` (`k_warn = 3,8`) cho 34 chuỗi tỉnh, dải `PASS` tương ứng rộng tới `±3,8σ ≈ ±25%..±28%`. Vì vậy `|z|` thực tế chỉ đạt `0,71..1,98`, nhỏ hơn xa ngưỡng `WARN` (`3,8`).

## 3. Kết luận và khuyến nghị (không sửa thuật toán ở giai đoạn này)

- Đây là **đặc tính toán học bình thường** khi áp dụng MAD không khử xu hướng trên chuỗi có xu hướng tăng dài hạn (`+0,3%/ngày`), không phải lỗi tính toán hay lỗi giao diện.
- Khi cần phát hiện lệch nhỏ trên chuỗi có xu hướng tăng trưởng thật ở môi trường production, có thể cân nhắc chuyển monitor tương ứng sang `HOLT_WINTERS` / `STL` (như đã áp dụng cho `LW01.src.rows_inserted`) sau khi đánh giá thực nghiệm về tỷ lệ báo động giả trên dữ liệu thật.
