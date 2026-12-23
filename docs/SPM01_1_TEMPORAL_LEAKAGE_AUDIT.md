# SP-M01.1 — Báo cáo Kiểm toán Rò rỉ Thời gian & Tính Hợp lệ Benchmark (Temporal Leakage Audit)

## 1. Kiểm toán trực tiếp phát hiện F-32 trên Benchmark v1 (`S28`)

Tại `benchmarks/early_warning/scenarios.py:981` (phiên bản v1 giữ nguyên làm baseline), kịch bản `S28` chứa dòng mã:
```python
deadline_min = actual_finish - 35.0
```
Đây là **rò rỉ thông tin tương lai (outcome-dependent deadline construction)**: hạn SLA bị kéo lùi ngược từ thời điểm hoàn thành thực tế để ép mọi seed thành một ca vi phạm SLA nhân tạo.

### Bằng chứng tái hiện độc lập trên đúng 3 seed v1 `(7, 19, 42)`
Chạy trực tiếp qua `benchmarks/early_warning_v2/runner.py::reproduce_v1_s28_deadline_audit()` và xác minh tự động bởi `test_02_f32_v1_s28_audit_confirms_zero_breaches_under_fixed_240m_sla`:

| Seed (v1) | Batch kiểm thử | Hoàn thành thực tế (`actual_finish_min`) | SLA cố định 05:00 (`fixed_sla_min`) | Có vượt hạn 240 phút? | Hạn bị rò rỉ trong v1 (`actual_finish - 35`) |
|---:|---|---:|---:|:---:|---:|
| **7** | `2026-08-21` | **210.0 phút** (`04:30`) | `240.0 phút` (`05:00`) | **KHÔNG** | `175.0 phút` (`03:55`) |
| **19** | `2026-08-21` | **240.0 phút** (`05:00`) | `240.0 phút` (`05:00`) | **KHÔNG** | `205.0 phút` (`04:25`) |
| **42** | `2026-08-21` | **210.0 phút** (`04:30`) | `240.0 phút` (`05:00`) | **KHÔNG** | `175.0 phút` (`03:55`) |

> **Kết luận kiểm toán F-32:** Với SLA thật `05:00` (`240 phút` từ `01:00`), **0/3 ca của `S28` v1 thực sự vượt hạn**. Kết quả "cứu P1 `+85 phút`" ở `S28` v1 là không hợp lệ về mặt thống kê và đã bị loại bỏ hoàn toàn trong Benchmark v2.

---

## 2. Rà soát toàn bộ 36 kịch bản v1 còn lại về rò rỉ thời gian / điều chỉnh nhãn sau khi biết kết quả

| Nhóm kịch bản v1 | Cơ chế xác định ngưỡng & nhãn | Có rò rỉ tương lai? | Nhận xét kiểm toán |
|---|---|---|---|
| `S01, S02, S08, S10–S15, S23, S24, S26, S32, S34, S35` (`RULE` / `STATE_DIFF`) | Ngưỡng tĩnh trong `dq_ew/monitors.csv` (`>6h`, `>0`, `>0.01`, `>0.001`, `>1.0`, `>0.005`, `<1`) | **Không** | Ngưỡng khai báo trước khi sinh dữ liệu. |
| `S03, S05–S07, S16, S17, S33, S36` (`MAD`) | Lịch sử quá khứ `observed_for < cur` trong `Engine.replay()` | **Không** | Không dùng dữ liệu tương lai; tuy nhiên v1 chỉ báo cáo cấp kịch bản nên bỏ qua pre-anomaly FP (đã khắc phục ở v2). |
| `S04, S25, S30, S31, S37` (`CUSUM` / `DAYS_LEFT` / drift) | Ngưỡng vi phạm nghiệp vụ cố định trước (`null >= 5%`, `runtime >= 120p`, `storage >= 2TB`, `drop >= 25%`) | **Không** | Mốc `actual_breach_at` được xác định từ chuỗi đã sinh theo ngưỡng cố định; **nhưng** cần lưu ý trong v1, `baseline_alerts` gán cứng `lead_time = 0` thay vì tính từ sự kiện thực (đã sửa ở v2). |
| `S18, S20` (`HOLT_WINTERS`, `STL`) | Gọi `detect.holt_winters_band(hist[:idx], ...)` và `stl_band(hist[:idx], ...)` chỉ dùng `[:idx]` | **Không ở bộ gọi benchmark**, **CÓ lạc quan in-sample ở bên trong `dq_ew/detect.py:210`** | `STL` tính `σ` từ phần dư làm mượt tâm 2 phía bên trong cửa sổ lịch sử (đã ghi nhận là GAP-06 ở `dq_ew`, không sửa thuật toán ở SP-M01.1). |
| `S09, S19, S21, S22` (`Multivariate`, `CSF`, `PSI`) | Tách lịch sử quá khứ `< cur` trước điểm kiểm tra | **Không** | Không rò rỉ tương lai. |
| `S27, S29` (`ETA`) | Hạn cố định `05:00` từ `dq_ew/tables.csv` | **Không** | Đúng hợp đồng SLA cố định; mở rộng thêm 4 dạng batch ở v2 (`V2-S38, S39, S40, S48`). |
| **`S28` (`MLEtaPredictor`)** | `deadline_min = actual_finish - 35.0` | **CÓ RÒ RỈ (F-32)** | **Đã sửa triệt để ở `V2-S28`** bằng `fixed_sla_minutes = 240.0` cố định trước. |

---

## 3. Kiểm toán rò rỉ bên trong mã `dq_ew` (giữ nguyên chưa sửa ở SP-M01.1, chuyển backlog SP-M02)

1. **`dq_ew/ml_layer.py:121-125` (`AlertClassifier.fit`):** Cổng kích hoạt Brier đánh giá in-sample trên tập huấn luyện (`X, y`) → kích hoạt sai trên nhiễu nhỏ.
2. **`dq_ew/engine.py:1160-1170` (`train_ml_classifier`):** Tính `fp_rate` gộp cả chính bản ghi đang huấn luyện (target leakage) và suy luận gán cứng `0.1` tại `engine.py:874` (train-serve skew).
3. **`dq_ew/ml_layer.py:282-290` & `dq_ew/engine.py:1096, 1202` (`MLEtaPredictor`):** Cổng kích hoạt MAE in-sample; `train_ml_eta()` trong `replay()` đọc toàn bộ `load_progress` không cắt theo `observed_for < cur_day`.

---

## 4. Kiểm thử tự động chống rò rỉ trong Benchmark v2

Toàn bộ các bất biến chống rò rỉ được khóa tự động trong `benchmarks/early_warning_v2/test_benchmark.py`:
- `test_01_f32_no_deadline_derived_from_actual_finish_in_v2_source`: Phân tích AST xác minh không có lệnh gán nào cho biến `deadline*` tham chiếu `actual_finish` / `finish_min`.
- `test_02_f32_v1_s28_audit_confirms_zero_breaches_under_fixed_240m_sla`: Khóa bằng chứng tái hiện `210 / 240 / 210 phút`.
- `test_05_zero_future_leakage_across_all_three_baselines`: Biến đổi toàn bộ giá trị tương lai (`idx > 25` nhân 80 lần + 999,999) và khẳng định mọi sự kiện đầu ra tại `idx ≤ 25` giống hệt từng bit.
