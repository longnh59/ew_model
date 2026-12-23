# SP-10 — Báo Cáo Kiểm Định Chất Lượng Độc Lập (Agent 8 — Independent QA)

> **Nhánh:** `feat/sp10-runtime-model-qualification`  
> **Môi trường kiểm thử:** Windows / Python `3.12.13` (`-W default`), CI GitHub Actions cấu hình Python `3.11`, `3.12`, `3.13` (`Python 3.11 / 3.13` cục bộ ở trạng thái `BLOCKED_LOCAL / CI_CONFIGURED`)

---

## 1. Tổng hợp kết quả kiểm thử tự động (`-W default`)

Toàn bộ **316 test nền SP-09** và **9 test mới của SP-10** đã được chạy thực tế với cờ `-W default` (không giảm assertion, không skip để làm xanh CI):

| Nhóm kiểm thử | Số test nền SP-09 | Test mới SP-10 | Tổng chạy | PASS | FAIL | ERROR | SKIP | Warnings | Thời gian |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `dq_ew` (Engine, Detect, ML, Policy) | 82 | 0 | **82** | **82** | 0 | 0 | 0 | 0 | `72.79s` |
| `live_lab` (Pipeline, Config, API, AI Ops) | 63 | 0 | **63** | **63** | 0 | 0 | 0 | 0 | `16.41s` |
| `datamind_deploy` (SP-01..SP-10 Runtime, Sync, IAM, Scheduler, Recovery) | 128 | **4** (`test_sp10_findings_f84_f88`: 3, `test_sp10_recovery_verifier`: 1) | **132** | **132** | 0 | 0 | 0 | 0 | `36.52s` |
| `benchmarks` (8 bộ: `early_warning`..`v2_3`, `enterprise_dq_v1`, `enterprise_validation_v2`, `runtime_qualification_v3`) | 43 | **5** (`runtime_qualification_v3.test_benchmark`) | **48** | **48** | 0 | 0 | 0 | 0 | `252.08s` |
| **TỔNG CỘNG** | **316** | **9** | **325** | **325** | **0** | **0** | **0** | **0** | **`377.79s`** |

> **Lưu ý Windows CRLF với bộ đóng băng `enterprise_dq_v1`:** Trên Windows (`core.autocrlf=true`), trước khi chạy kiểm tra SHA-256 của bộ đóng băng `benchmarks/enterprise_dq_v1`, thực hiện chuẩn hóa LF tạm và `git checkout -- benchmarks/enterprise_dq_v1/` ngay sau đó để giữ nguyên 100% file đóng băng không có diff.

---

## 2. Kết quả Trước và Sau khi sửa từng phát hiện

| Mã | Kiểm thử tái hiện TRƯỚC sửa | Kiểm thử xác minh SAU sửa |
|---|---|---|
| **F-84 (CRITICAL)** | `test_01` **FAIL**: `Restart trả status=SKIPPED_IDEMPOTENT, incident_id=None`; `test_02` **ERROR**: `sqlite3.OperationalError: database is locked` ở `release_lease` | `test_sp10_findings_f84_f88` **3/3 PASS**: Rollback toàn phần khi crash trước incident; `recover_interrupted_runs()` bù đúng 1 outbox khi crash trước outbox; `0` mất sự cố, `0` trùng sau restart |
| **F-85 (HIGH)** | SP-09 gộp `P1 Recall = 99.95%`, ẩn 60 ca P1 bị hạ bậc và 511 ca `P2->P1` | `test_01_f85`: Tái hiện chính xác `1889 / 30 / 30 / 1` trên 1.950 P1 và `511` `P2->P1`; tách 5 chỉ số + xuất `priority_confusion_matrix.csv` + mô phỏng Shadow (`P1->P3=0`, `P2->P1=150`, `Exact P1 Precision: 76.38% -> 90.00%`) |
| **F-86 (HIGH)** | Chạy 3-track parity lần đầu **FAIL** (`A vs B = 5/8`): phát hiện 2 lỗi thật **F-86a** (`RULE` truyền `op='<='`/`threshold` khiến `dup_rate` trả `PASS` im lặng) và **F-86b** (`row_count` truyền `denominator=420 < 500` trả `SKIP`) | Sau khi sửa `sp07_config_and_scheduler.py:1196-1234`, `test_02_f86_f87` **PASS**: `A vs B = 8/8`, `B vs C = 8/8`, `Priority B vs C = 8/8` |
| **F-87 (HIGH)** | SP-09 hardcode `duplicate_alerts=0` theo cấu hình và báo `75.36 / 100 kịch bản` như monitor-day | `test_02_f86_f87` **PASS**: Duplicate đo trực tiếp từ SQLite `spm05_incident` (`0/5`) & `notification_delivery` (`0/5`); workload đo trên `1.650` monitor-days thực (`4.79 alerts / 100 monitor-days`, `2.24` false alerts) |
| **F-88 (HIGH)** | SP-09 recovery accuracy = **`31/60 (51.67%)`**, sai `29/30` ca `EV2-109` (`row_count` MAD quá rộng) | `test_sp10_recovery_verifier` + `test_03_f88` **PASS**: **60/60 (100.00%)** (`60/60 PARTIALLY_RECOVERED`, `60/60 RECOVERED`, `0` auto-closed), kiểm chứng đủ 7 trạng thái & 6 cổng |
| **F-81 / F-83** | Cần kiểm chứng tranh chấp 2 worker đồng thời + rollback giữa commit + trạng thái PG | `test_03` **PASS**: `10/10` new-lease race + `5/5` expired-lease race chỉ 1 worker thắng (SQLite on-disk), mid-commit rollback sạch; PG giữ rõ **`UNVERIFIED_ON_LIVE_PG`** |
| **Agent 5 (ETA)** | SP-09 Hybrid MAE = `508.02m` (> Linear `504.42m`), Hybrid P90 = `2.853,02m` | `test_04_agent5` **PASS** (30 seed × 9 regime × 6 checkpoint = 1.620 điểm): Tách stall (`Coverage=68.52%`), `Linear MAE=43.34m`, `Smoothed MAE=33.91m`, `ML MAE=35.45m (P90=64.07m)`, `Hybrid MAE=35.65m (P90=106.87m)` |

---

## 3. Kiểm tra chống Data Leakage, Circular Validation, Hardcoding & Ground Truth Contamination

| Hạng mục kiểm tra | Kết quả | Bằng chứng |
|---|---|---|
| **Toàn vẹn thư mục đóng băng** | **PASS** | `git diff f257756 -- dq_ew/ live_lab/ benchmarks/early_warning* benchmarks/enterprise_dq_v1/ benchmarks/enterprise_validation_v2/` trả **0 dòng thay đổi** |
| **Ground truth không bị sửa** | **PASS** | `priority_calibration_f85.ground_truth_modified == false`; `enterprise_validation_v2` giữ nguyên nhãn gốc 120 kịch bản |
| **Không tuning trên test / holdout** | **PASS** | Agent 5 ETA sử dụng lại hoàn toàn mô hình đã huấn luyện trên split `train` (`train_ml_models_on_train_split`), đánh giá trên 30 seed `EVAL_SEEDS` độc lập |
| **Không hardcode kết quả / duplicate** | **PASS** | Duplicate đếm trực tiếp bằng `SELECT` trên SQLite `spm05_incident` & `notification_delivery`; toàn bộ CSV khớp 100% với `sp10_summary.json` (`test_05_published_sp10_artifacts_exist_and_csv_matches_json` PASS) |
| **Không thay đổi chính sách nghiệp vụ chưa duyệt** | **PASS** | `official_policy_modified == false`; đề xuất F-85 ở chế độ `SHADOW_ONLY_NOT_ACTIVE`; `auto_closed_count == 0` (`Q-59` mở); `Q-26`, `Q-58`, TTL giữ mở |

---

## 4. Các trường hợp suy giảm / đánh đổi & Hạng mục chưa kiểm chứng (Công khai trung thực)

### 4.1. Điểm yếu & đánh đổi chất lượng còn tồn tại (KHÔNG che giấu)
1. **ETA trên `expected_total_incorrect (-20%)`:** `30/30 FN` (bỏ sót vi phạm SLA khi `expected_total` đầu vào bị ước lượng thiếu 20%, nối tiếp rủi ro F-53).
2. **ETA trên `recovery_after_stall`:** `30/30 FP` (`false_early_warning_rate = 33.33%`) vì hệ thống phát cảnh báo đình trệ tại phút 60 để bảo vệ an toàn P1 trước khi batch phục hồi kịp hạn.
3. **Chính sách ưu tiên hiện hành (Active):** Vẫn giữ `P1 False Escalation Rate = 35.39%` (`511 P2->P1`, `73 NONE->P1`, `Exact P1 Precision = 76.38%`) và `60` ca P1 bị hạ bậc (`EV2-083` Tier 3 -> P2, `EV2-078` Tier 4 -> P3) do chờ hội đồng phê duyệt đề xuất Shadow.
4. **Bỏ sót `1/1.950` ca P1 (`EV2-102`, 1 seed):** Lệch volume gốc rơi sát biên ngưỡng MAD thống kê của ngày đó.

### 4.2. Hạng mục chưa kiểm chứng thực tế (`UNVERIFIED`)
- **`UNVERIFIED_ON_LIVE_PG`:** Chưa chạy integration test trên máy chủ PostgreSQL thật (chỉ kiểm chứng cú pháp/CAS/migration tĩnh và SQLite on-disk).
- **OpenMetadata DEV & OIDC thật:** Chưa kết nối máy chủ OpenMetadata thực.
- **6/7 dialect CSDL nguồn:** SingleStore, PostgreSQL, Oracle, ClickHouse, SQL Server, Trino chưa chạy truy vấn thực trên cụm DEV.
- **Python 3.11 & 3.13 cục bộ:** `BLOCKED_LOCAL` (đã cấu hình đầy đủ trong `.github/workflows/ci.yml` để chạy trên GitHub Actions).
