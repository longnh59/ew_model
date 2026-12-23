# SP-10 — Tổng Hợp Xử Lý Các Phát Hiện Độc Lập F-84..F-88 (và F-81/F-83)

> **Nhánh:** `feat/sp10-runtime-model-qualification`  
> **Cơ sở thẩm định:** Kiểm định độc lập của ChatGPT trên nhánh `feat/sp09-enterprise-model-validation` (`f257756a6ab1f486b1d419fc0cdf877d8c8e273d`)

---

## 1. Bảng tổng hợp Trước & Sau sửa (F-84..F-88 + F-81/F-83)

| Mã | Mức độ | Vị trí gốc | Tái hiện TRƯỚC SP-10 | Khắc phục & Bằng chứng SAU SP-10 | Trạng thái |
|---|---|---|---|---|---|
| **F-84** | **CRITICAL** | `datamind_deploy/sp07_config_and_scheduler.py:1272-1288, 1477-1497` | Crash sau khi commit `ALERT_WARN` và trước tạo incident -> restart trả `SKIPPED_IDEMPOTENT` với `incident_id=None`, mất sự cố vĩnh viễn; lỗi phụ `database is locked` khi crash trước outbox | Hợp nhất incident + evidence + audit + `sp07_scheduler_run` trong **1 giao dịch nguyên tử** (`execute_fenced_write`), thêm `reconcile_pending_outbox()` và chặn skip khi `incident_id IS NULL`. `test_sp10_findings_f84_f88.py` **3/3 PASS** (0 mất sự cố, 0 trùng sau restart) | **FIXED & VERIFIED** |
| **F-85** | **HIGH** | `benchmarks/enterprise_validation_v2/evaluator.py` (gộp Detection Recall & Exact P1) | Trên 1.950 P1: `1.889` đúng P1, `30` P1->P2 (`EV2-083`), `30` P1->P3 (`EV2-078`), `1` bỏ sót (`EV2-102`), và `511` P2->P1 bị che khuất dưới một con số `99.95%` | Tách rõ 5 chỉ số (`Det_P1=99.95%`, `Exact_P1=96.87%`, `Downgrade=3.08%`, `Missed=0.05%`, `False_Esc=35.39%`), xuất đủ ma trận `4×4` + phân tích từng kịch bản + đề xuất Shadow (`P1->P3=0`, `P2->P1: 511->150`, `Exact P1 Prec: 76.38%->90.00%`) chờ duyệt | **QUALIFIED (POLICY OPEN)** |
| **F-86** | **HIGH** | `benchmarks/enterprise_validation_v2/engine_adapter.py` vs `sp07_config_and_scheduler.py:1196-1234` | Adapter SP-09 không chạy qua `dq_ew.Engine`/`Scheduler`. Khi chạy đối chiếu 3 luồng A vs B vs C lần đầu chỉ đạt **5/8**, phát hiện 2 lỗi thật: **F-86a** (`RULE` truyền `op='<='`/`threshold` khiến 100% `dup_rate` trả `PASS` im lặng) và **F-86b** (`row_count` truyền `denominator=420 < 500` khiến tụt bản ghi trả `SKIP`) | Khắc phục F-86a (`op='gt', fail=max_allow`) & F-86b (`denominator=None` cho volume) trong `sp07_config_and_scheduler.py`. Đối chiếu 3 luồng đạt **8/8 (A vs B)**, **8/8 (B vs C)**, **8/8 (Priority B vs C)** đủ 8 trường | **FIXED & VERIFIED** |
| **F-87** | **HIGH** | `benchmarks/enterprise_validation_v2/engine_adapter.py` & `evaluator.py` | Gán cứng `duplicate_alerts=0` theo cấu hình; lấy mật độ cảnh báo trên 100 kịch bản tiêm lỗi (`75.36`) gọi thành "per 100 monitor-days" | Đo duplicate trực tiếp từ bảng SQLite `spm05_incident` (`0/5` trùng) và `notification_delivery` (`0/5` trùng) sau khi chạy lặp 2 lần; đo workload trên **1.650 monitor-days thực tế** (`55 monitor × 30 ngày`) -> **`4.79 alerts / 100 monitor-days`** (`2.24` false alerts) | **FIXED & VERIFIED** |
| **F-88** | **HIGH** | `benchmarks/enterprise_validation_v2/engine_adapter.py:852-878` | Recovery accuracy SP-09 đạt `31/60 (51.67%)` — sai **29/30** ca `EV2-109` (`row_count`) do dải MAD mùa vụ quá rộng chấm `PASS` cho phục hồi một phần (~72–76% nền) | Triển khai `datamind_deploy/sp10_recovery_verifier.py` với **7 trạng thái & 6 cổng** (không tự đóng `Q-59`, TTL cấu hình). Nâng độ chính xác từ **`31/60 (51.67%)` -> `60/60 (100.00%)`** và vượt qua 8/8 ca biên cổng | **FIXED & VERIFIED** |
| **F-81 / F-83** | **CRITICAL / HIGH** | `datamind_deploy/sp08_runtime_core.py` (`DistributedLeaseManager`) | Cần xác nhận tranh chấp 2 worker đồng thời trên lease mới & lease vừa hết hạn, rollback giữa commit, và trạng thái PostgreSQL | Củng cố `ON CONFLICT DO NOTHING` + CAS `WHERE lease_key=? AND fencing_token=?` (`FOR UPDATE` trên PG). Verified `10/10` new-lease race + `5/5` expired-lease race + mid-commit rollback trên SQLite file. Giữ nguyên nhãn **`UNVERIFIED_ON_LIVE_PG`** cho PostgreSQL thật | **SQLITE VERIFIED / PG UNVERIFIED** |

---

## 2. Chi tiết bằng chứng phát hiện phụ (Bonus Bugs) trong SP-10

1. **Lỗi khóa SQLite `database is locked` khi crash trước outbox (phát hiện khi tái hiện F-84):** Đã xử lý triệt để bằng cách đưa toàn bộ bước ghi sự cố + audit + run vào cùng kết nối `tx_con` của `execute_fenced_write` và bảo vệ nhánh `finally` giải phóng lease.
2. **F-86a (`sp07_config_and_scheduler.py:1205`):** Sai hợp đồng `RULE` (`{"op": "<=", "threshold": 0.0}` thay vì `{"op": "gt", "fail": 0.0}`) khiến `dq_ew.detect.rule` luôn trả `PASS` cho mọi monitor `dup_rate`/`duplicate_count` chạy qua scheduler. Đã sửa và kiểm chứng bằng `PAR-03`, `PAR-04`.
3. **F-86b (`sp07_config_and_scheduler.py:1228-1232`):** Truyền `denominator=n` cho metric đếm `row_count` bị chặn bởi `min_denominator=500` của `dq_ew.Engine`, làm tụt bản ghi `1000 -> 420` trả `SKIP`. Đã sửa (`denominator=None` cho volume metrics) và kiểm chứng bằng `PAR-05`.
