# SP-M03 — Hướng dẫn Feature Flags, Chế độ Vận hành & Rollback

Toàn bộ 5 cờ tính năng SP-M03 tại `dq_ew/defaults.json:44-50` đều có giá trị mặc định **`false`**, đồng thời cả `spm02_1_eta.recovery_policy_mode` và `spm03_eta.uncertainty_policy_mode` đều giữ mặc định **`"shadow"`**.

---

## 1. Bảng Cấu hình Tập trung (`dq_ew/defaults.json:44-62`)

```json
"spm03": {
  "strict_batch_completion": false,
  "expected_total_estimator": false,
  "uncertainty_aware_eta": false,
  "adaptive_total_estimation": false,
  "delivery_confirmation": false
},
"spm03_eta": {
  "default_estimator_method": "adaptive_weighted",
  "conflict_rel_threshold": 0.04,
  "conflict_z_threshold": 2.0,
  "max_metadata_stale_min": 180.0,
  "min_history_for_interval": 3,
  "interval_z_factor": 1.64,
  "min_valid_dq_ratio": 0.20,
  "min_checkpoints_near_sla": 2,
  "near_sla_window_min": 45.0,
  "uncertainty_policy_mode": "shadow"
}
```

---

## 2. Phân biệt 3 Chế độ Triển khai

| Chế độ | Cấu hình | Tác động tới cảnh báo ACTIVE | Notification ngoài |
|---|---|---|---|
| **Compatibility mode (Mặc định)** | Toàn bộ `spm03.* = false` | Giữ nguyên 100% hành vi trước SP-M03 (tương thích ngược toàn bộ 221 test cũ) | Không thay đổi |
| **Shadow mode** | Bật cờ `spm03.*` với `recovery_policy_mode="shadow"` và `uncertainty_policy_mode="shadow"` | Không thay đổi quyết định ACTIVE P1 hiện hành; chỉ ghi `reason_code`, khoảng ETA & khuyến nghị vào log/detail | Không phát sinh notification phụ |
| **Experimental active mode** | Chỉ bật sau khi phê duyệt các `Q-M02.1-*` & `Q-M03-*` (`recovery_policy_mode="risk_monitor"`, `uncertainty_policy_mode="active"`) | Kích hoạt co cụm xung đột `expected_total`, `RISK_MONITOR` & xác nhận delivery outbox | Qua kênh đã cấu hình trong `policy.json` |

---

## 3. Quy trình Bật Từng bước & Rollback Tức thì

### Lộ trình bật khuyến nghị (sau phê duyệt)
1. **Bước 1 (An toàn không đổi hành vi P1):** Bật `strict_batch_completion = true` (triệt tiêu F-54 ngay lập tức) + `delivery_confirmation = true` (truy vết xác nhận delivery F-56).
2. **Bước 2 (Shadow quan sát):** Bật `expected_total_estimator = true`, `uncertainty_aware_eta = true`, `adaptive_total_estimation = true` với `uncertainty_policy_mode = "shadow"`.
3. **Bước 3 (Chỉ sau phê duyệt nghiệp vụ):** Chuyển `uncertainty_policy_mode = "active"` và `recovery_policy_mode = "risk_monitor"`.

### Rollback tức thì (0 downtime, 0 migration ngược)
1. Đặt 5 cờ trong `spm03` về `false` tại `dq_ew/defaults.json:44-50`.
2. Khởi động lại tiến trình `Engine`. Schema bảng `metric_point`/`result`/`incident`/`notification` của `dq_ew` **không hề thay đổi**, còn bảng `notification_delivery` / `notification_delivery_audit` hoàn toàn độc lập dạng additive.
3. Xác minh sau rollback:
```powershell
python -W default -m unittest dq_ew.test_spm03_uncertainty_eta benchmarks.early_warning_v2_2.test_benchmark -v
```
