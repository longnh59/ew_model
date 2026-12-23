# SP-M01 Independent Early Warning Benchmark Suite

Bộ benchmark độc lập đánh giá năng lực phát hiện bất thường, dự báo chuỗi thời gian và cảnh báo sớm của `dq_ew` mà **không chỉnh sửa bất kỳ thuật toán hay ngưỡng nào trong `dq_ew/`**.

## Cấu trúc thư mục

- [generators.py](generators.py): Bộ sinh dữ liệu độc lập với `dq_ew/simulate.py` (AR(1) + mùa vụ tuần + xu hướng, tỷ lệ lỗi, phân phối danh mục, tiến độ batch tuyến tính & phi tuyến đuôi chậm, dung lượng tuyến tính & hàm mũ, vector z-score đa chiều có tương quan), dùng nhiều seed cố định `(7, 19, 42)`.
- [baselines.py](baselines.py): 3 baseline walk-forward nghiêm ngặt (chỉ dùng quá khứ `< t`, không rò rỉ tương lai): `FixedThresholdBaseline`, `MovingAverageBaseline`, `SeasonalNaiveBaseline`.
- [scenarios.py](scenarios.py): **35 kịch bản** phủ đủ **15 nhóm nghiệp vụ bắt buộc** (gồm 24 kịch bản bất thường/sự cố và 11 kịch bản đối chứng bình thường/biên, trong đó có 11 kịch bản ưu tiên P1), gọi trực tiếp `dq_ew/engine.py`, `dq_ew/detect.py`, `dq_ew/ml_layer.py`.
- [metrics.py](metrics.py): Tách bạch hoàn toàn **Detection Metrics** (`Precision`, `Recall`, `F1`, `FPR`, `FNR`, `P1 missed rate`, `Detection delay`, `Warning lead time`, `Alert volume`, `Duplicate alert rate`, độ phủ theo nhóm) với **Forecasting Metrics** (`MAE`, `RMSE`) và `Brier score`.
- [runner.py](runner.py): Chạy toàn bộ đánh giá đa seed + walk-forward forecasting + kiểm toán `AlertClassifier` và xuất kết quả máy đọc được tại [results.json](results.json).
- [test_benchmark.py](test_benchmark.py): Kiểm thử tất định (deterministic `unittest`), xác minh không rò rỉ dữ liệu tương lai, tái lập kết quả theo seed và độ phủ 15 nhóm.

## Cách chạy

Từ thư mục gốc repository:

```bash
python -W default benchmarks/early_warning/runner.py
python -W default -m unittest benchmarks.early_warning.test_benchmark -v
```

## Lưu ý về ngưỡng nghiệm thu

Bộ benchmark này **không tự đặt ngưỡng nghiệm thu chính thức** cho sản xuất. Các ngưỡng tham chiếu được nêu riêng trong [docs/SPM01_BENCHMARK_DESIGN.md](../../docs/SPM01_BENCHMARK_DESIGN.md) với nhãn rõ ràng **"Đề xuất — Cần phê duyệt"**.
