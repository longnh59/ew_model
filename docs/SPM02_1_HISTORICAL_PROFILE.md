# SP-M02.1 — Hồ sơ Lịch sử Nhân quả & Độ nhạy Dữ liệu `expected_total` (Agent 4)

- **Feature flag:** `spm02_1.historical_profile_eta` (mặc định `false` tại `dq_ew/defaults.json:42`)
- **Thành phần mã:** `Engine._historical_completed_batches()` (`dq_ew/engine.py:324`), `eta_strategy.extract_eta_features()` (`dq_ew/eta_strategy.py:106-168`).
- **Kiểm thử:** `dq_ew/test_spm02_1_recovery_and_history.py` (`test_03`).

---

## 1. Hợp đồng Lịch sử Nhân quả Thống nhất Giữa Engine & Benchmark

1. **Chỉ dùng batch đã hoàn tất trước thời điểm dự báo:** Truy vấn SQL lọc nghiêm ngặt `observed_for < cur_observed_for AND collected_at < cur_collected_at` và chỉ nhận các batch đã hoàn tất (`completed=True` hoặc `loaded >= 0.98 * expected_total`).
2. **Cấm tạo lịch sử theo archetype kiểm thử:** Trong Benchmark v2.2 (`B4`, `B5`), Engine được nạp 8 batch lịch sử hỗn hợp cố định (`MIXED_HISTORY_SCHEDULE`), hoàn toàn độc lập với loại batch đang kiểm thử.
3. **Chuẩn hóa theo quy mô batch (`batch size changes`):** Thay vì so khớp `rate_per_s` thô, bước tìm điểm tương đồng lịch sử chuẩn hóa thành tốc độ tương đối `current_rate / expected_total`, cho phép thích ứng khi kích thước batch tăng giảm (ví dụ `size_surge_2x_late`).
4. **Chống nhiễu ngoại lai từ lịch sử hỗn hợp (`77cd5e8`):** Khi kiểm chứng `B4` trên lịch sử hỗn hợp, nhánh `historical_tail_guard` cũ (dùng phân vị `p80` của lịch sử hỗn hợp) đã gây thêm `+27` FP trên nhóm `near_deadline` (`FP: 70 -> 97`). Sau khi yêu cầu kiểm chứng thêm `hist_tail_ratio_median < 0.75` (tức phần lớn batch lịch sử thực sự chậm ở cuối chứ không phải 1 ngoại lai), `B4` trở về sạch sẽ (`FP = 70`, `FN = 0`).
5. **Bất biến với dữ liệu tương lai:** `test_03` nạp thêm 2 batch tương lai cực đoan (5 triệu dòng, tốc độ 10/s) sau `2026-07-20` và khẳng định kết quả ETA tại `2026-07-20` giống hệt từng ký tự.
6. **Ước lượng `expected_total` khi không biết trước:** Khi `payload.expected_total` bị bỏ trống, Engine tự suy diễn nhân quả từ trung vị `rows_inserted` lịch sử hoặc trung vị `expected_total` của các batch `load_progress` đã hoàn tất trước đó; nếu cả hai đều trống (cold start tuyệt đối), trả `UNAVAILABLE` (không bao giờ suy diễn `PASS`).

---

## 2. Kiểm thử Độ nhạy Sai lệch `expected_total` ($\pm 5\%, \pm 10\%, \pm 20\%$) trên Engine Thật (`B5`)

Thực thi trên 105 batch (7 archetype × 15 seeds `101..115`) qua `dq_ew.engine.Engine` thật (`B5`):

| Mức sai lệch `expected_total` | TP | FP | TN | FN | Operational Prec | Operational Rec | P1 Missed Rate | False Alarm Rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`-20%`** (ước lượng thiếu 20%) | 22 | 5 | 52 | **26** | 0.8148 | 0.4583 | **0.5417** | 0.0877 |
| **`-10%`** (ước lượng thiếu 10%) | 33 | 2 | 55 | **15** | 0.9429 | 0.6875 | **0.3125** | 0.0351 |
| **`-5%`** (ước lượng thiếu 5%) | 39 | 2 | 55 | **9** | 0.9512 | 0.8125 | **0.1875** | 0.0351 |
| **`0%`** (chính xác) | **48** | **2** | **55** | **0** | **0.9600** | **1.0000** | **0.0000** | **0.0351** |
| **`+5%`** (ước lượng thừa 5%) | 48 | 9 | 48 | 0 | 0.8421 | 1.0000 | **0.0000** | 0.1579 |
| **`+10%`** (ước lượng thừa 10%) | 48 | 11 | 46 | 0 | 0.8136 | 1.0000 | **0.0000** | 0.1930 |
| **`+20%`** (ước lượng thừa 20%) | 48 | 16 | 41 | 0 | 0.7500 | 1.0000 | **0.0000** | 0.2807 |

### Phát hiện Khoa học Quan trọng & Kiến nghị SP-M03
- Độ nhạy với sai lệch `expected_total` **bất đối xứng rất mạnh**:
  - Ước lượng **thừa** (+5% đến +20%) giữ **0% P1 missed**, chỉ tăng dần FAR (`3.5% -> 28.1%`).
  - Ước lượng **thiếu** (-5% đến -20%) làm **P1 missed tăng vọt từ 0% lên 18.75% / 31.25% / 54.17%** vì khi `loaded >= reported_total` sớm hơn thực tế, hệ thống tưởng batch đã hoàn thành.
- **Kiến nghị SP-M03 (`Q-M02.1-02` — Chưa xác định):** Khi `expected_total` không có sẵn từ nguồn (ETL metadata), nên dùng phân vị trên (ví dụ `p75`/`p80` theo cùng thứ/chế độ lịch) kết hợp cờ hoàn tất thật từ `job_status` thay vì dùng trung vị thuần túy.
