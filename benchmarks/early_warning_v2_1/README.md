# SP-M02 — Benchmark v2.1 (Ablation Study A0..A6 & Model Validation)

Bộ benchmark v2.1 mở rộng độc lập dựa trên đúng generator, 48 template và 30 seed cố định của v2 (tách thành **Validation Split: seed 101..115** và **Holdout Split: seed 116..130**), giữ đóng băng hoàn toàn `benchmarks/early_warning/` (v1) và `benchmarks/early_warning_v2/` (v2).

## Phạm vi kiểm chứng (F-39..F-46 & Ablation A0..A6)

- **Ablation A0..A6:** Đo từng feature flag độc lập (`A0` baseline, `A1` Holiday safety, `A2` Hybrid ETA/Stall, `A3` Calendar-aware HW/STL + OOS σ, `A4` CUSUM recovery, `A5` Schema contract classification, `A6` kết hợp tất cả) kèm CPU time, peak memory, SKIP/UNKNOWN và so sánh hồi quy với `A0`.
- **F-39:** Phân rã ETA theo từng loại batch (`linear_late`, `linear_ontime`, `near_deadline`, `early_completion`, `nonlinear_slow_tail`, `nonlinear_slow_start_recover`, `mid_stall`, `mixed_all`, `mixed_excluding_mid_stall`) trên 5 chân trời `120, 90, 60, 30, 15 phút`.
- **F-42:** Tách đủ 4 đơn vị báo động giả (`false_alerts_per_measurement`, `false_alerts_per_monitor_day`, `false_notifications_per_asset_day`, `false_notifications_per_operator_day`).
- **F-43:** Khóa tự động cấm định tuyến theo tên archetype / scenario ID / ground truth.
- **F-44:** Benchmark toàn luồng thực `Collector fixture → Engine → Policy → Incident → Notification`.
- **F-45:** Tái tính chỉ số trực tiếp từ `raw_events_a6.jsonl.gz` đối chiếu khớp 100% với `results.json`.
- **F-46:** Đổi tên `risk_score` chưa hiệu chuẩn; hiệu chuẩn Platt trên Validation Split và đánh giá **Brier Score, ECE, reliability curve** trên Holdout Split.

## Cách chạy

```bash
python -W default benchmarks/early_warning_v2_1/ablation_runner.py
python -W default -m unittest benchmarks.early_warning_v2_1.test_benchmark -v
```
