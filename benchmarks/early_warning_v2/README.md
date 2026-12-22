# SP-M01.1 — Independent Early Warning Benchmark Suite v2

Phiên bản Benchmark v2 khắc phục toàn bộ sai lệch phương pháp luận phát hiện sau SP-M01 (**F-32..F-36**), giữ nguyên hoàn toàn `benchmarks/early_warning/` làm **baseline v1** và giữ nguyên 100% thuật toán `dq_ew/`.

## Điểm khác biệt cốt lõi so với v1

1. **Loại bỏ rò rỉ deadline (F-32):** Toàn bộ kịch bản SLA batch đều khai báo hạn cố định `fixed_sla_minutes = 240` (`05:00` từ mốc `01:00`) **trước khi sinh diễn biến batch**; nhãn `breached_sla` chỉ tính sau khi batch kết thúc. Bổ sung đầy đủ 7 dạng batch: `linear_late`, `linear_ontime`, `early_completion`, `near_deadline`, `nonlinear_slow_tail`, `nonlinear_slow_start_recover`, `mid_stall`.
2. **Đánh giá 5 cấp từ raw event log (F-33..F-36):**
   - Cấp 1: Scenario-level (tách khoảng tin cậy Wilson 95% theo **48 mẫu kịch bản độc lập** khỏi biến thiên qua **30 seed**).
   - Cấp 2: Measurement-level (tỷ lệ `SKIPPED`/`UNKNOWN`, `PR-AUC` khi có điểm liên tục hợp lệ).
   - Cấp 3: Alert-event-level (tách rõ `PRE_ANOMALY_FP`, `FP`, `TP`, `EARLY_DETECTION`, `PREDICTIVE_WARNING`, `LATE_DETECTION`, `false alerts/day`).
   - Cấp 4: Incident-level (`alerts_per_incident`).
   - Cấp 5: Notification-level (`duplicate_notifications` chỉ tính khi có đo thông báo thực; các baseline ghi `null` thay vì mặc định `0`).
3. **Thống kê mở rộng 30 seed tiền khai báo (`SEEDS_30 = 101..130`):** Không chọn lại seed; phủ 48 mẫu kịch bản độc lập trên đủ 15 nhóm DQ (gồm chuỗi sạch 120 ngày, mùa vụ tháng/EOM/EOQ, bảo trì, lỗi bán phần -20%, drift+phục hồi, đồng thời nhiều bất thường, và dịch chuyển phân phối train→test).
4. **Không gộp lead time khác miền:** Tách riêng phân vị `P10 / P50 / P90` cho 4 miền `sla_batch`, `storage_capacity`, `gradual_drift`, `reactive_anomalies`.
5. **Tách hai nhiệm vụ ETA đa chân trời (`120, 90, 60, 30, 15 phút` trước SLA):** Hồi quy thời gian hoàn thành (`MAE`/`RMSE`) tách biệt hoàn toàn với phân loại/xác suất vi phạm SLA (`Precision`, `Recall`, `F1`, `P1 Missed Rate`, `Brier`).

## Cách chạy

```bash
python -W default benchmarks/early_warning_v2/runner.py
python -W default -m unittest benchmarks.early_warning_v2.test_benchmark -v
```
