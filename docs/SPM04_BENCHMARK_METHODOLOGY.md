# SP-M04 — Phương Pháp Luận Đánh Giá Benchmark Doanh Nghiệp (`enterprise_dq_v1`)

- **Thư mục benchmark:** `benchmarks/enterprise_dq_v1/` (tách biệt hoàn toàn; giữ đóng băng `early_warning/`, `v2/`, `v2_1/`, `v2_2/`, `v2_3/`).
- **Quy mô:** `16` nhóm `DQ-01..DQ-16` × `8` template khác biệt thực sự = **`128` scenario template** trên **5 domain nghiệp vụ** (`BANKING`, `ECOMMERCE`, `CUSTOMER`, `TELECOM`, `FINANCE`), kèm **30 seed tất định** cho các kịch bản stochastic.

---

## 1. Thiết Kế Chống Rò Rỉ & Chống Tự Xác Nhận

1. **Ground truth độc lập:** Toàn bộ nhãn `is_anomaly`, `is_insufficient`, `is_p1`, `expected_root_cause`, `expected_impact` được sinh độc lập trong `scenario_generator.py` trước khi chạy Engine và **không bao giờ** truyền vào `input_metrics` gửi `dq_ew.Engine`.
2. **Thực thi chuỗi vận hành thật:** Mọi kịch bản đều chạy qua `dq_ew.Engine` (SQLite thật), `EnterpriseLineageAnalyzer` (đồ thị 50 bảng thật) và `NotificationDeliveryOutbox` (`FakeDeliveryTransport` thật) — không dùng hàm giả trả về kết quả kỳ vọng.
3. **Phân tách tập dữ liệu & Khóa SHA-256 (`holdout_manifest.json`):**
   - `Development`: template split `dev` + stochastic seeds `1..10`.
   - `Validation`: template split `val` + stochastic seeds `11..20`.
   - `Independent Sealed Holdout`: template split `holdout` (48 template) + stochastic seeds **`801..830`** (30 seed tách biệt hoàn toàn với mọi benchmark cũ `7, 19, 42, 101..130, 201..230, 501..530, 701..730`).
   - Mã băm SHA-256 khóa cứng:
     - `scenario_generator.py`: `5dc9fbcca35e7ded216abc963108b783b0609b43d9b9038a0abeba06e9eb5dc3`
     - `metrics.py`: `861c5ec5b10c1551954f7787d0ec00b21bafe33cc7ea93e6f0b7f6fdd389ef00`
     - `candidate_config`: `757cd422648d9afe7e962753c07ad4f3e5fb5a0c0fe52944d711b594028dddac`
     - `scenario_catalog`: `7a2c924ae67bb70eff2b7511aeb0bdd6100b7b3a6a90d3e9a419076ad6fe2c55`
     - `ground_truth`: `93a318ac1f542673f68820a8127cc11623fcd72a68888849a5f4adae4f856695`

---

## 2. Phân Tách 8 Tầng Kiểm Chứng (`L1..L8`)

| Tầng | Phạm vi kiểm chứng thực tế | Cách xử lý khi không áp dụng |
|---|---|---|
| **L1 Metric Ingestion** | Kiểm tra bản ghi được ghi vào bảng `metric_point` SQLite thật | — |
| **L2 Detection** | Trạng thái `PASS / WARN / FAIL / SKIP` từ `Engine.evaluate()` | — |
| **L3 Risk Classification** | Mức ưu tiên `P1..P4` sau ma trận `Severity × Tier` | `NONE` khi không mở sự cố |
| **L4 Incident Creation** | Bản ghi `incident` tạo ra trong SQLite & tỷ lệ khử trùng sự cố con | — |
| **L5 Root Cause & Impact** | Top-1, Top-3 RCA và Impact Precision/Recall từ `EnterpriseLineageAnalyzer` | Chỉ tính trên mẫu `l5_rca_eligible` |
| **L6 Owner Routing** | Khớp `responsible_owners` / `responsible_team` trên các ca có mapping hợp lệ | Chỉ tính trên mẫu `l6_owner_eligible` |
| **L7 Delivery Confirmation** | Xác nhận trạng thái `DELIVERED` thực từ `NotificationDeliveryOutbox` | Không giả định `delivered == created` |
| **L8 Recovery Verification** | Đo lại độc lập kỳ sau + kiểm tra toàn bộ downstream trên các kịch bản recovery | Ghi rõ `NOT_MEASURED` khi kịch bản không phải ca phục hồi |

---

## 3. Giao Thức Kiểm Thử Hiệu Năng (Scale Benchmark)

Đo thực tế thời gian chạy (`perf_counter`), đỉnh bộ nhớ (`tracemalloc`) và thông lượng (`evals/sec`) tại 3 bậc quy mô **`100`**, **`1.000`** và **`5.000` assets** (2 monitor/asset + 5 sự cố đồng thời trên đồ thị lineage quy mô lớn). Không ngoại suy số đo SQLite offline này thành năng lực Production khi chưa kiểm thử trên cụm thật.
