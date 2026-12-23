# SP-M02.1 — Đồng nhất Engine & Benchmark (F-47 & F-50)

- **Repository:** `longnh59/ew_model`
- **Branch:** `feat/spm02-1-engine-parity-alert-precision`
- **Base commit:** `2b49533647769f24ea9a542ab6f3513d77c353d5`
- **Commit triển khai:** `ba3e3aa` (`feat(spm02-1-agent1): unify Engine and Benchmark ETA decision contract and 6-layer parity (F-47, F-50)`)
- **Feature flag:** `spm02_1.engine_parity_contract` (mặc định `false` tại `dq_ew/defaults.json:38-43`).

---

## 1. Tái hiện Sai lệch Gốc (V2-S38 Seed 107 — Trước Sửa)

- **Kịch bản:** Batch `near_deadline` bắt đầu `01:00+07:00`, hạn SLA `05:00+07:00` (`fixed_sla_min = 240.0`), kết thúc thực tế `240.63` phút (`breached_sla = True`).
- **Benchmark v2.1 (`A6`):** Báo `TP` tại `04:00`, `lead_time = 60.0` phút (nhờ `historical_tail_guard` + vòng lặp `consec_warn` riêng trong `ablation_runner.py:347-353`, `notification_measured = False`).
- **Engine thật (`dq_ew/engine.py` trước sửa):**
  - `01:30 WARN` (`elapsed_min` tính từ `01:30` nên `sla_min = 210` thay vì `240`)
  - `02:00 PASS`, `02:30 PASS`, `03:00 PASS`, `03:30 PASS`, `04:00 PASS`
  - `04:30 WARN` (không đạt `consecutive_n = 2` của `LW04.raw.eta` tại `dq_ew/monitors.csv:56`)
  - **Kết quả vận hành:** `0 incident`, `0 notification` (`FN` thực tế!).

---

## 2. Nguyên nhân Gốc Đã Khắc phục

1. **Lệch đồng hồ batch:** `dq_ew/engine.py:920` dùng `first_ts = prev_rows[0]["collected_at"]` (`01:30`) thay vì `batch_started_at` (`01:00`), làm sai cả `elapsed_min` lẫn `fixed_sla_min`.
2. **Hai luồng quyết định tách rời:** Benchmark v2.1 tự viết lại vòng `immediate_trigger` / `consec_warn` thay vì chạy trực tiếp qua `dq_ew.engine.Engine._eval()` + `Engine._handle()`.
3. **Không truyền lịch sử vào Engine:** `Engine._eval()` bỏ trống `historical_batches`, còn Benchmark v2.1 truyền lịch sử tạo theo archetype.
4. **Tính TP vận hành khi chưa có Incident/Notification:** Gộp chung dự báo tầng mô hình với phát hiện vận hành.

---

## 3. Hợp đồng Dùng chung (`dq_ew/eta_strategy.py` & `dq_ew/engine.py`)

Xây dựng hai hàm chuẩn dùng chung cho cả Engine lẫn Benchmark:
- `resolve_batch_clock_and_checkpoints()` (`dq_ew/eta_strategy.py:631`): chuẩn hóa đồng nhất `batch_started_at` (ưu tiên `payload.batch_started_at` > `default_batch_start_hm="01:00"` > `first_observed_at`), `first_observed_at`, `elapsed_min`, `fixed_sla_min`, `deadline_at`, `timezone`, `startup_delay_min`.
- `evaluate_eta_decision()` (`dq_ew/eta_strategy.py:725`): chuẩn hóa `expected_total`, `historical_batches`, `consecutive_n`, `stall_handling`, `immediate_trigger_policy` (`stall`, `deceleration_current_rate`, và `final_window <= 35m` trước hạn SLA khi không còn đủ 2 chu kỳ kiểm tra nữa).
- **Benchmark v2.2 chạy 100% qua `dq_ew.engine.Engine` thật** và đối chiếu từng checkpoint với hợp đồng dùng chung $\rightarrow$ `benchmark_vs_engine_divergences = 0` trên toàn bộ 420 lượt quan sát (`B2..B5`) và 300 lượt Sealed Holdout.

---

## 4. Tách biệt 6 Tầng Đo lường Vận hành (F-50)

Mọi cấu hình trong `benchmarks/early_warning_v2_2/` báo cáo tách bạch 6 tầng (không bao giờ tính một dự báo tầng 1–2 là phát hiện vận hành thành công khi chưa sinh incident/notification):

| Tầng | Định nghĩa | Ví dụ `A0` (420 lượt) | Ví dụ `B2` (420 lượt) | Ví dụ `B5` (420 lượt) |
|---|---|---:|---:|---:|
| **L1 — Model prediction** | Chiến lược ETA dự báo trễ ở $\ge 1$ checkpoint | `TP=200 FP=83 TN=137 FN=0` | `TP=200 FP=83 TN=137 FN=0` | `TP=200 FP=78 TN=142 FN=0` |
| **L2 — Detection result** | Bảng `result` phát `WARN`/`FAIL` ($\ge 1$ lần) | `TP=200 FP=83 TN=137 FN=0` | `TP=200 FP=83 TN=137 FN=0` | `TP=200 FP=45 TN=175 FN=0` |
| **L3 — Policy decision** | `Engine._handle()` đạt ngưỡng mở sự cố | `TP=174 FP=70 TN=150 FN=26` | `TP=200 FP=70 TN=150 FN=0` | `TP=200 FP=7 TN=213 FN=0` |
| **L4 — Incident creation** | Bản ghi thực trong bảng SQLite `incident` | `TP=174 FP=70 TN=150 FN=26` | `TP=200 FP=70 TN=150 FN=0` | `TP=200 FP=7 TN=213 FN=0` |
| **L5 — Notification creation** | Bản ghi thực trong bảng SQLite `notification` | `TP=174 FP=70 TN=150 FN=26` | `TP=200 FP=70 TN=150 FN=0` | `TP=200 FP=7 TN=213 FN=0` |
| **L6 — Notification delivery** | Thông báo chuyển giao thành công (`SENT`) | `TP=174 FP=70 TN=150 FN=26` | `TP=200 FP=70 TN=150 FN=0` | `TP=200 FP=7 TN=213 FN=0` |

**Kiểm chứng V2-S38 Seed 107 sau sửa (`test_spm02_1_engine_parity.py`):** Cả hợp đồng và `Engine` thật khớp 100% timestamp, `elapsed_min`, `fixed_sla_min=240.0`, trạng thái từng mốc, và mở đúng `1 incident` + `1 P1 notification` tại `04:30` (30 phút trước hạn).
