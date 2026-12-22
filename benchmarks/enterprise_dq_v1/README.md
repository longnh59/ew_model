# Enterprise Data Quality Benchmark v1 (`benchmarks/enterprise_dq_v1`)

Bộ benchmark độc lập cho **SP-M04 — Enterprise Data Quality Early Warning Coverage** (hoàn toàn OFFLINE, không thay đổi bất kỳ tệp nào trong `benchmarks/early_warning*`).

## Quy mô & Cấu trúc

- **16 nhóm chất lượng dữ liệu:** `DQ-01..DQ-16`.
- **128 scenario template thực sự khác nhau** (`8` template / nhóm × `16` nhóm, trải đều trên **5 domain nghiệp vụ**: `BANKING`, `ECOMMERCE`, `CUSTOMER`, `TELECOM`, `FINANCE`).
- **30 seed tất định** cho các kịch bản stochastic (tách biệt Development `1..10`, Validation `11..20`, Independent Sealed Holdout `801..830`).
- **Kiểm chứng 8 tầng độc lập (`L1..L8`):** Metric ingestion -> Real `dq_ew.Engine` detection -> Risk classification -> SQLite incident creation -> Real `EnterpriseLineageAnalyzer` RCA/Impact -> Owner routing -> Real `NotificationDeliveryOutbox` delivery confirmation -> Recovery verification.
- **Scale Benchmark thực tế:** Đo CPU time, peak memory (`tracemalloc`) và throughput tại `100`, `1.000` và `5.000` assets (không ngoại suy thành kết quả Production).

## Cách chạy

```bash
python -W default benchmarks/enterprise_dq_v1/runner.py
python -W default -m unittest benchmarks.enterprise_dq_v1.test_benchmark -v
```
