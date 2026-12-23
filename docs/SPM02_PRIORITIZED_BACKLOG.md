# SP-M02 — Backlog Ưu tiên Cải tiến Thuật toán & Mô hình (kèm Acceptance Criteria)

> **Phạm vi:** SP-M01.1 chưa sửa bất kỳ thuật toán hay ngưỡng nào trong `dq_ew/`. Backlog này chuyển toàn bộ phát hiện đã được chứng minh bằng dữ liệu từ Benchmark v2 (`48 template × 30 seed`) thành các hạng mục triển khai có tiêu chí nghiệm thu định lượng rõ ràng cho **SP-M02**. Mọi chính sách nghiệp vụ chưa duyệt đều giữ nhãn **"Chưa xác định"**.

---

## 1. Hạng mục P0 — An toàn P1 & Chống rò rỉ nội bộ mô hình (Bắt buộc trước Pilot/Production)

### M02-01 — Đóng điểm mù P1 ngày lễ (`V2-S36`, GAP-01)
- **Vấn đề:** `dq_ew/engine.py:580-581` trả `SKIP` vô điều kiện khi `excluded=1` → bỏ sót `30/30` ca P1 giảm 65% bản ghi ngày lễ (`V2-S36`).
- **Hướng xử lý:** Thêm cơ chế **Holiday Safety Guard** (cấu hình được trong `policy.json` vì ngưỡng chính thức đang **"Chưa xác định"**): trên bảng Tier 1, ngày lễ vẫn kiểm tra biên sàn khẩn cấp (ví dụ `rows == 0` hoặc sụt giảm quá ngưỡng sàn so với trung vị ngày lễ/ngày thường).
- **Acceptance Criteria (AC):**
  1. `V2-S36` đạt `TP = 30/30` (`P1 missed = 0/30`) trên Benchmark v2.
  2. Ngày lễ bình thường (giảm nhẹ theo mùa lễ) vẫn giữ `0 FP`.
  3. Toàn bộ 173+ test hồi quy cũ tiếp tục PASS.

### M02-02 — Tách mô hình phân loại rủi ro SLA khỏi hồi quy ETA & khắc phục bỏ sót batch đuôi chậm (`V2-S28`, `V2-S39`, GAP-07)
- **Vấn đề:** (a) Trên `V2-S28` (SLA cố định 240p), `ETA`/`MLEtaPredictor` bỏ sót `16/30` ca P1; (b) Trên `V2-S39` (đầu chậm rồi hồi tốc), `ETA` sinh `30/30` FP; (c) Ở chân trời `120m/90m`, `MLEtaPredictor` giảm MAE 16×–21× nhưng lại làm `P1 Missed Rate` tăng từ `1.53% → 18.88%`! (d) `train_ml_eta()` trong `replay()` đọc cả batch tương lai và cổng kích hoạt MAE là in-sample.
- **Hướng xử lý:**
  1. Khóa `cutoff_day` nghiêm ngặt trong `train_ml_eta()` và thay cổng in-sample bằng **walk-forward CV theo `batch_id`**.
  2. Tách riêng **Task 1 (Dự báo thời gian hoàn thành)** và **Task 2 (Xác suất vi phạm SLA `P(finish > SLA)`)** với hàm mất mát bất đối xứng phạt nặng bỏ sót P1 và nhận diện đặc trưng tiến độ phi tuyến theo pha (`progress_pct`, tốc độ gần nhất vs tốc độ tích lũy).
  3. Cân nhắc leo thang `FAIL` khi `rate_eff == 0` (treo job).
- **Acceptance Criteria (AC):**
  1. Trên 5 chân trời `120, 90, 60, 30, 15 phút` của Benchmark v2, mô hình SLA mới không được làm xấu `P1 Missed Rate` so với `Linear ETA` ở bất kỳ chân trời nào (`Δ P1 Missed ≤ 0`).
  2. `V2-S28` tăng tỷ lệ phát hiện từ `14/30 (46.7%)` lên `≥ 27/30 (≥ 90%)` mà không làm tăng FP trên `V2-S29` / `V2-S48` (`0/30`).
  3. Kiểm thử tự động xác minh không rò rỉ batch tương lai trong `replay()`.

### M02-03 — Sửa lỗi lệch pha lịch ngày ở `HOLT_WINTERS` & `STL` + ước lượng `σ` OOS (`V2-S18`, `V2-S20`, GAP-02/06)
- **Vấn đề:** `detect.py:146,162,195,217` dùng `t % m` theo vị trí mảng → `V2-S18` (khuyết 1 ngày) gây `30/30` FP (`66` sự kiện FP); `STL` (`detect.py:210`) tính `σ` in-sample gây `25` `PRE_ANOMALY_FP` trên `V2-S20` (3 pre-anomaly FP trên seed 7).
- **Hướng xử lý:** Căn mùa vụ theo thứ lịch (`weekday` từ `observed_for`), điền nội suy chỉ cho bước cập nhật nội bộ mà không đánh giá ngày khuyết; tính `σ` của `STL` bằng phần dư dự báo 1 bước walk-forward out-of-sample.
- **Acceptance Criteria (AC):**
  1. `V2-S18` giảm từ `30/30 FP` (`66` sự kiện) xuống `≤ 1/30 FP`.
  2. `V2-S20` giảm `PRE_ANOMALY_FP` từ `25` xuống `≤ 3` trên 30 seed (và `0` trên seed 7) trong khi vẫn giữ `TP = 30/30` và giữ nguyên ưu thế `MAE` của `STL` tại `h = 1, 3, 7 ngày`.

### M02-04 — Sửa 3 lỗi của `AlertClassifier` (in-sample Brier, target leakage, train-serve skew `fp_rate=0.1`, GAP-04)
- **Vấn đề:** `ml_layer.py:121-125` đánh giá Brier in-sample (kích hoạt sai `2/3` seed nhiễu nhỏ); `engine.py:1160-1170` tính `fp_rate` gộp cả mẫu đang huấn luyện; `engine.py:874` gán cứng `fp_rate = 0.1` lúc suy luận làm OOS Brier tệ gấp 2.86×.
- **Hướng xử lý:** Dùng time-ordered cross-validation (`n ≥ 30` đề xuất — chờ phê duyệt), tính `fp_rate` chỉ từ quá khứ nghiêm ngặt `< opened_at`, và truyền đúng `fp_rate` thực của monitor lúc suy luận.
- **Acceptance Criteria (AC):**
  1. `0/30` seed kích hoạt sai trên tập nhiễu thuần mẫu nhỏ (`n = 14`).
  2. Không còn chênh lệch Brier giữa đặc trưng huấn luyện và suy luận (`skew delta == 0.0`).
  3. Giữ nguyên bất biến **tuyệt đối không hạ kênh P1**.

### M02-05 — Nối `MultivariateDetector` vào vòng đời sự cố (`V2-S09`, GAP-05)
- **Vấn đề:** `Engine.replay()` không gọi `run_multivariate_sweep()` và `run_multivariate_sweep()` không gọi `_handle()` nên bất thường đa chiều (`V2-S09`) không bao giờ mở incident/notification.
- **Hướng xử lý:** Thêm cờ cấu hình bật quét đa chiều cho Tier 1 cuối mỗi chu kỳ `replay()`, định tuyến qua `_handle()`, và thay trung bình/hiệp phương sai mẫu bằng ước lượng bền vững chống outlier lịch sử.
- **Acceptance Criteria (AC):**
  1. `V2-S09` mở sự cố thực sự qua `Engine.replay()` trên `30/30` seed với `notification_measured = True`.
  2. Không tăng `false_alerts_per_day` trên chuỗi sạch 120 ngày (`V2-S41`).

---

## 2. Hạng mục P1 — Giảm mạnh Cảnh báo giả Vận hành (`FPR` & `False Alerts/Day`)

### M02-06 — Phân biệt Breaking vs Additive Schema Change trong `STATE_DIFF` (`V2-S24`, GAP-03)
- **Vấn đề:** `V2-S24` (thêm 1 cột nullable tương thích ngược) gây `30/30` FP mức P1.
- **Hướng xử lý:** Tách chính sách cấu hình được (chính sách chính thức **"Chưa xác định"**): `removed` / `changed` → `FAIL P1`; `added` → `PASS` hoặc `INFO/WARN` không mở P1 kèm bản ghi audit.
- **Acceptance Criteria (AC):** `V2-S24` giảm từ `30/30` FP xuống `0/30` FP P1; `V2-S23` vẫn giữ `30/30` TP P1.

### M02-07 — Cơ chế hồi phục / tự suy giảm cho `CUSUM` sau khi dữ liệu trở lại sạch (`V2-S45`)
- **Vấn đề:** Trong Benchmark v2, `V2-S45` (drift rồi phục hồi hoàn toàn) phát hiện đúng `30/30` drift nhưng sinh **`399` sự kiện FP kéo dài sau hồi phục** vì `S+` tích lũy không tự xả nhanh trong cửa sổ 56 ngày.
- **Hướng xử lý:** Bổ sung cơ chế decay/reset có kiểm soát (ví dụ reset `S+`/`S-` sau `N` ngày liên tiếp phần dư nằm trong `[-k, +k]`, hoặc gắn vào vòng đời đóng sự cố `"đã sửa"`).
- **Acceptance Criteria (AC):** `V2-S45` giữ `TP = 30/30` ở pha drift và giảm `post-recovery FP` ít nhất **80%** (từ `399` xuống `< 80` sự kiện trên 30 seed).

### M02-08 — Hỗ trợ Mùa vụ Tháng / Cuối tháng / Cuối quý (`V2-S42`) & Chế độ Regime Shift (`V2-S47`)
- **Vấn đề:** `V2-S42` (EOM/EOQ hợp lệ) gây `30/30` FP (`64` sự kiện); `V2-S47` (tăng trưởng +25% vĩnh viễn) gây `30/30` FP (`580` sự kiện).
- **Hướng xử lý:** Bổ sung gắn cờ lịch `is_eom` / `is_eoq` (so sánh cùng nhóm cuối tháng/cuối quý quá khứ hoặc hệ số nhân lịch); đề xuất cơ chế gợi ý `"thay đổi có chủ đích"` sau khi sự cố ổn định ở mặt bằng mới (chỉ do người vận hành duyệt, không tự đóng).
- **Acceptance Criteria (AC):** `V2-S42` giảm FP từ `30/30` xuống `≤ 3/30` khi có ≥ 3 chu kỳ cuối tháng lịch sử.

---

## 3. Hạng mục P2 — Nâng cấp Năng lực Dự báo Sớm & Phân tích Mở rộng (SP-M03+)

### M02-09 — Nâng cấp `DAYS_LEFT` cho tăng trưởng hàm mũ & ngưỡng đầy tĩnh (`V2-S31`, GAP-08)
- **AC:** Chạy song song OLS tuyến tính + log-linear chọn theo sai số OOS, thêm quy tắc tĩnh `usage >= 95% → FAIL` ngay cả khi `slope ≤ 0`; `V2-S31` tăng P50 lead time từ `12 ngày` lên `≥ 13.5 ngày`.

### M02-10 — Làm mượt Laplace / ε cho mã mới `< 1%` trong `PSI` (`V2-S22`, GAP-09)
- **AC:** Thay `if oa > 0 and oe > 0` (`detect.py:59`) bằng làm mượt `ε = 1e-4` kèm metadata `unseen_categories`; mã rác mới lạ không còn đóng góp `0.0`.

### M02-11 — Lan truyền rủi ro SLA theo Lineage (`raw → stg → mart`) & Dự báo ngày vượt ngưỡng cho Drift (`V2-S37`)
- **AC:** Bổ sung dự báo thời điểm chạm ngưỡng (`days_to_sla_breach`) cho các monitor `CUSUM`/`MAD` có xu hướng, thay vì chỉ báo lệch tĩnh như `V2-S37` hiện tại; lan truyền ETA trễ từ upstream sang cảnh báo sớm downstream trước khi job downstream chạy.
