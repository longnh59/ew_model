# SP-M02.1 — Hướng dẫn Feature Flags, Triển khai Shadow & Rollback

Toàn bộ cải tiến của SP-M02.1 nằm dưới khối cờ độc lập `spm02_1` trong `dq_ew/defaults.json:38-55`, **tất cả mặc định `false`** và `recovery_policy_mode` mặc định **`"shadow"`**. Do đó trạng thái ACTIVE mặc định của hệ thống **hoàn toàn không thay đổi** cho tới khi có phê duyệt vận hành.

---

## 1. Bảng Cờ Tính năng SP-M02.1 (`dq_ew/defaults.json:38-55`)

```json
"spm02_1": {
  "eta_classification_fix": false,
  "engine_parity_contract": false,
  "recovery_aware_eta": false,
  "historical_profile_eta": false
},
"spm02_1_eta": {
  "default_batch_start_hm": "01:00",
  "expected_step_min": 30.0,
  "immediate_trigger_on_stall": true,
  "immediate_trigger_on_deceleration": true,
  "immediate_trigger_final_window_min": 35.0,
  "recovery_policy_mode": "shadow",
  "warmup_max_elapsed_ratio": 0.55,
  "warmup_min_time_left_min": 100.0,
  "warmup_max_progress_pct": 0.42,
  "recovery_peak_rate_factor": 2.6,
  "upstream_delay_threshold_min": 40.0
}
```

| Cờ tính năng | Mặc định | Hành vi khi `false` (Rollback) | Hành vi khi `true` |
|---|---:|---|---|
| `spm02_1.eta_classification_fix` | `false` | Giữ cờ tắt ở mức config (hàm `predict_eta_strategy` luôn nhất quán F-48) | Khai báo bật chế độ đánh giá công bằng F-48 |
| `spm02_1.engine_parity_contract` | `false` | Engine chạy nhánh `hybrid_eta_stall` SP-M02 (`A6`) hoặc legacy (`A0`) | Engine dùng hợp đồng chung `evaluate_eta_decision()` (`batch_started_at`, `immediate_trigger`) |
| `spm02_1.recovery_aware_eta` | `false` | Không phân loại `RISK_MONITOR` | Phân loại 7 trạng thái batch; ở chế độ mặc định `"shadow"` chỉ ghi log khuyến nghị, **không đổi P1** |
| `spm02_1.historical_profile_eta` | `false` | Không truy vấn lịch sử batch hoàn tất | Truy vấn nhân quả `Engine._historical_completed_batches()` (chỉ dùng batch `completed_at < t`) |

---

## 2. Lộ trình Bật Có Kiểm soát & Các Quyết định Nghiệp vụ Chờ Duyệt

1. **Giai đoạn 1 (An toàn tuyệt đối):** Bật `engine_parity_contract = true` + `recovery_aware_eta = true` với **`recovery_policy_mode = "shadow"`** (`B3_shadow`): giảm P1 missed trên tập 420 lượt từ `1.0% -> 0.0%` (sửa F-47/F-50) trong khi ghi log đối chiếu `[SHADOW:would_risk_monitor]` mà không chạm chính sách P1.
2. **Giai đoạn 2 (Chỉ sau khi phê duyệt `Q-M02.1-01`):** Chuyển `recovery_policy_mode` từ `"shadow"` sang `"risk_monitor"` (`B3`/`B5`) để giảm 90% thông báo P1 giả/operator-day (`0.875 -> 0.0875`) trong khi vẫn giữ `0.00%` P1 missed.

### Quyết định Nghiệp vụ Chưa Chốt (`Chưa xác định`)
| Mã | Nội dung cần phê duyệt | Trạng thái |
|---|---|---|
| **Q-M02.1-01** | Phê duyệt chuyển `recovery_policy_mode` từ `"shadow"` sang `"risk_monitor"` (chấp nhận trade-off lead time `linear_late` từ 180m về 60m để triệt tiêu P1 giả slow-start) | **Chưa xác định** |
| **Q-M02.1-02** | Chính sách chọn phân vị ước lượng `expected_total` khi nguồn không cung cấp (trung vị vs `p75`/`p80` nhằm tránh bỏ sót P1 khi ước lượng thiếu `-5..-20%`) | **Chưa xác định** |
| **Q-M02.1-03** | Quy định khung `immediate_trigger_final_window_min` (đề xuất tạm `35` phút trước hạn SLA) | **Chưa xác định** |

---

## 3. Quy trình Rollback Tức thì

1. Đặt toàn bộ 4 khóa trong `spm02_1` về `false` tại `dq_ew/defaults.json:38-43` (hoặc giữ `recovery_policy_mode = "shadow"`).
2. Khởi động lại tiến trình `Engine` — không có thay đổi lược đồ SQLite, không cần migration ngược.
3. Chạy xác nhận rollback:

```powershell
python -W default -m unittest dq_ew.test_spm02_1_engine_parity benchmarks.early_warning.test_benchmark benchmarks.early_warning_v2.test_benchmark benchmarks.early_warning_v2_1.test_benchmark -v
```
