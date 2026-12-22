# SP-M03 — Báo Cáo Đảm Bảo Chất Lượng & Thẩm Định Độc Lập (QA Report)

- **Mã sprint:** SP-M03 — Input Reliability, ETA Robustness & Operational Safety
- **Nhánh:** `feat/spm03-input-reliability-eta-robustness`
- **Base commit:** `16325c57dbf27574b7a3e3071d70ec59cb671521`
- **Vai trò thực hiện:** Agent 7 — Independent QA & Security/Reliability Reviewer (điều phối tuần tự bởi Tech Lead; công bố minh bạch trong Báo cáo tổng kết)

---

## 1. Môi Trường Thực Thi & Phiên Bản Python

| Hạng mục | Giá trị đo thực tế | Trạng thái |
|---|---|---|
| Hệ điều hành | Windows (x64, PowerShell 5.1) | PASS |
| Python cục bộ | `Python 3.12.13` (`C:\Program Files\LibreOffice\program\python.exe`) | PASS |
| Python 3.11 cục bộ | Không có binary cài đặt trên máy cục bộ; đã cấu hình ma trận CI tại `.github/workflows/ci.yml` | **BLOCKED (local)** / CI configured |
| Python 3.13 cục bộ | Không có binary cài đặt trên máy cục bộ; đã cấu hình ma trận CI tại `.github/workflows/ci.yml` | **BLOCKED (local)** / CI configured |
| Cờ cảnh báo Python | `-W default` | PASS |
| Phạm vi mạng / hạ tầng | 100% OFFLINE (không OpenMetadata, không Docker/K8s, không Datamind, không Internet/LLM API) | PASS |

---

## 2. Kết Quả Kiểm Thử Hồi Quy Toàn Hệ Thống (`-W default`)

Toàn bộ các bộ kiểm thử cũ (`221` test từ SP-M02.1) và mới (`25` test SP-M03) được chạy cùng cờ `-W default` (Log gốc: `task-3722`, exit code `0`, tổng thời gian wall-clock `5m25s`):

| Suite | Lệnh thực thi | Pass | Fail | Error | Skip | Warning / ResourceWarning | Runtime |
|---|---|---:|---:|---:|---:|---:|---:|
| `dq_ew` (bao gồm 14 test SP-M03 mới) | `python -W default -m unittest discover -v` (trong `dq_ew/`) | 63 | 0 | 0 | 0 | 0 / 0 | 65.051s |
| `live_lab` (đóng băng mã nguồn) | `python -W default -m unittest live_lab.test_flow live_lab.test_config_api live_lab.test_ai_ops live_lab.test_multi_db_domains live_lab.test_asset_spec live_lab.test_improvements -v` | 62 | 0 | 0 | 0 | 0 / 0 | 17.496s |
| `datamind_deploy` (bao gồm 5 test SP-M03 mới) | `python -W default -m unittest discover -v` (trong `datamind_deploy/`) | 88 | 0 | 0 | 0 | 0 / 0 | 16.303s |
| `benchmarks` (`v1`, `v2`, `v2.1`, `v2.2`, `v2.3`) | `python -W default -m unittest benchmarks.early_warning.test_benchmark benchmarks.early_warning_v2.test_benchmark benchmarks.early_warning_v2_1.test_benchmark benchmarks.early_warning_v2_2.test_benchmark benchmarks.early_warning_v2_3.test_benchmark -v` | 33 | 0 | 0 | 0 | 0 / 0 | 221.263s |
| **Tổng cộng** | | **246** | **0** | **0** | **0** | **0 / 0** | **320.113s** |

Phân tách 25 test mới bổ sung trong SP-M03:
- `dq_ew/test_spm03_input_contracts.py`: `4` test (tương thích ngược, null/NaN/Inf/âm/0, 13 biên timestamp/counter/restart/stale/loaded>total, khóa cô lập `BatchIdentity`).
- `dq_ew/test_spm03_batch_lifecycle.py`: `4` test (tái hiện & chặn F-54, `completed=false` với `loaded >= expected_total`, `FAILED` tại 99%, zero-row hợp lệ, retry/2 batch cùng ngày/qua nửa đêm/metadata trễ/khuyết checkpoint).
- `dq_ew/test_spm03_expected_total.py`: `3` test (11 estimator so sánh, cold-start `<3/7/14/30/60`, Empirical-Bayes conflict shrinkage cho cả thiếu/thừa, xu hướng/mùa vụ/lễ/EOM/EOQ/mâu thuẫn đa nguồn/stale).
- `dq_ew/test_spm03_uncertainty_eta.py`: `3` test (ma trận quyết định 10 tình huống có `reason_code`, tích hợp `Engine` thật cho `-20%` & `+20%`, kiểm tra 5 cờ `spm03` mặc định `false` và chế độ `shadow`).
- `datamind_deploy/test_spm03_notification_reliability.py`: `5` test bao phủ đủ 16 kịch bản lỗi vận chuyển, retry/backoff, idempotency, restart SQLite trên đĩa, 2 worker đồng thời với lease fencing, crash trước ack, fallback channel và manual replay DLQ.
- `benchmarks/early_warning_v2_3/test_benchmark.py`: `6` test (F-55 missing first/middle/last/extra/duplicate/out-of-order/field mismatch, tái hiện baseline `A0/A6/B5/C0..C5`, stress F-53, 13 kịch bản vận hành + online/batch replay + F-56 matrix, sealed holdout manifest disjoint + đối soát raw event log, tái lập tất định).

---

## 3. Xác Minh TDD Tái Hiện Lỗi Trước Khi Sửa (F-53..F-56)

| Mã lỗi | Vị trí gốc | Tái hiện TRƯỚC khi sửa | Kiểm chứng SAU khi sửa | Test hồi quy | Trạng thái |
|---|---|---|---|---|---|
| **F-53** | `dq_ew/engine.py:996-1030` | `B5` (`C0`) stress `expected_total`: `-20%` P1 missed = `54.17%`, `-10%` = `31.25%`, `-5%` = `18.75%`; `+5%` FAR = `15.79%`, `+10%` = `19.30%`, `+20%` = `28.07%`. | `C5` (có lịch sử, không cộng offset cố định): `-20%` P1 missed `4.17%`, `-10%` `6.25%`, `-5%` `16.67%`; `+5%` FAR `7.02%`, `+10%` `7.02%`, `+20%` `12.28%`. (Lưu ý: `-5%` chưa đạt mục tiêu R&D `<=5%`; single-source không lịch sử vẫn còn `25.00%` tại `-20%` và `29.82%` tại `+20%`.) | `dq_ew/test_spm03_expected_total.py`, `dq_ew/test_spm03_uncertainty_eta.py`, `benchmarks/early_warning_v2_3/test_benchmark.py::test_03` | **PASS** (kèm giới hạn minh bạch tại `-5%` và single-source) |
| **F-54** | `dq_ew/engine.py:371-383` | 3 checkpoint `01:00 loaded=100`, `02:00 loaded=200`, `03:00 loaded=300`, `completed=false`, không `expected_total` -> hàm cũ trả `count=1` (`total=300.0`), làm nhiễm lịch sử. | Bật `strict_batch_completion=true`: `BatchLifecycleState=RUNNING`, `historical_eligible=False`, `count=0`; chỉ nhận batch có bằng chứng hoàn thành hợp lệ và `completed_at < t` & `evidence_observed_at < t`. | `dq_ew/test_spm03_batch_lifecycle.py::test_01..04` | **PASS** |
| **F-55** | `benchmarks/early_warning_v2_2/runner.py:359-361` | Dự kiến 7 checkpoint, Engine trả 6 checkpoint (thiếu checkpoint cuối) -> v2.2 báo `parity_divergences=0` do dùng `zip()`. | `benchmarks/early_warning_v2_3/parity.py::compare_checkpoint_streams()` so sánh bằng khóa ổn định `(batch_id, checkpoint_ts, monitor_id)`: phát hiện đủ thiếu đầu/giữa/cuối, thừa, trùng, sai thứ tự và sai 15 trường quyết định. Trên toàn bộ `C0..C5`, `divergence_count=0`. | `benchmarks/early_warning_v2_3/test_benchmark.py::test_01`, `test_02` | **PASS** |
| **F-56** | `benchmarks/early_warning_v2_2/runner.py:375-378` | Gán cứng `notif_delivered = notif_created`, bỏ qua toàn bộ lỗi mạng/timeout/429/400/DLQ. | `datamind_deploy/delivery_reliability.py` tách 7 trạng thái `CREATED..DEAD_LETTER` và 5 mốc sự kiện (`queued`, `delivery_attempted`, `transport_accepted`, `delivery_confirmed`, `human_acknowledged`), lưu bền vững SQLite + lease fencing + fallback + DLQ replay. 7/7 kịch bản ma trận F-56 đạt đối soát chính xác. | `datamind_deploy/test_spm03_notification_reliability.py::test_01..05`, `benchmarks/early_warning_v2_3/test_benchmark.py::test_04` | **PASS** |

---

## 4. Kiểm Tra Toàn Vẹn Đóng Băng, Không Rò Rỉ & Tái Lập

1. **Thư mục đóng băng (0 dòng thay đổi so với `16325c57dbf27574b7a3e3071d70ec59cb671521`):**
   - `benchmarks/early_warning/`: `0` dòng thay đổi.
   - `benchmarks/early_warning_v2/`: `0` dòng thay đổi.
   - `benchmarks/early_warning_v2_1/`: `0` dòng thay đổi.
   - `benchmarks/early_warning_v2_2/`: `0` dòng thay đổi.
   - `live_lab/`: `0` dòng thay đổi.
2. **Kiểm tra đối soát từ Raw Event Log (`benchmarks/early_warning_v2_3/raw_events_v2_3.jsonl.gz`):**
   - `test_05_new_sealed_holdout_manifest_disjoint_and_raw_event_recomputation` tính lại trực tiếp `TP/FP/TN/FN` và tổng bản ghi từ file `.jsonl.gz` gốc và khẳng định khớp tuyệt đối với `results.json` (`218 TP / 22 FP / 120 TN / 0 FN` cho `C5` trên `360` batch unseen holdout; `182 TP / 37 FP / 105 TN / 36 FN` cho `C0`).
3. **Kiểm tra khóa Manifest Holdout mới (`benchmarks/early_warning_v2_3/holdout_manifest.json`):**
   - Seeds `701..730` tách biệt hoàn toàn với mọi seed đã biết (`7, 19, 42, 101..130, 201..230, 501..530`).
   - Mã băm SHA-256 tổng thể: `68c977512788d2f080fa06a7fe3cac77f60f41d4a7d8b10574aab5ebdd1023ec` khớp 100% khi tái sinh từ `holdout_generator.py`.
4. **Kiểm tra tái lập tất định (`test_06_deterministic_reproducibility`):**
   - Chạy độc lập 2 lần cho ra số liệu giống nhau từng chữ số (`observed`, `stress`, `new_sealed_holdout`, `delivery_matrix`).
5. **Kiểm tra an toàn mặc định & Rollback:**
   - Toàn bộ 5 cờ `spm03` trong `dq_ew/defaults.json` mặc định `false`:
     `strict_batch_completion=false`, `expected_total_estimator=false`, `uncertainty_aware_eta=false`, `adaptive_total_estimation=false`, `delivery_confirmation=false`.
   - `spm02_1_eta.recovery_policy_mode="shadow"` và `spm03_eta.uncertainty_policy_mode="shadow"`.
   - Tắt cờ khôi phục ngay hành vi baseline SP-M02.1 mà không cần rollback schema hay mất dữ liệu.
6. **Kiểm tra bảo mật & vệ sinh mã nguồn:**
   - Không có mật khẩu, token thật, dữ liệu production, PII hay tệp `.db` thật trong diff.
   - Không có thay đổi thuật toán bằng cách hardcode theo `scenario_id`, `seed`, ngày cụ thể hay tên tài sản mẫu.
   - Không có `ResourceWarning`, không rò rỉ kết nối SQLite trong toàn bộ 246 test.

---

## 5. Rủi Ro & Điểm Chưa Đạt Cần Ghi Nhận Trung Thực

1. **Mục tiêu R&D tại sai số `expected_total = -5%`:** P1 missed giảm từ `18.75%` (`C0`) xuống `16.67%` (`C5`), **CHƯA ĐẠT** mục tiêu R&D `<= 5%` vì độ lệch `-5%` nằm trong biên độ dao động tự nhiên `±4%` của lịch sử (`z < 2.0`), nên cơ chế co hồi không ép lệch sang lịch sử để tránh tăng mạnh cảnh báo giả.
2. **Trường hợp Single-Source không có lịch sử (0 batch lịch sử):** Tại `-20%` P1 missed còn `25.00%` và tại `+20%` FAR còn `29.82%` vì không tồn tại nguồn đối chiếu độc lập thứ hai; giải pháp dài hạn yêu cầu nguồn `SOURCE_MANIFEST` / `SOURCE_CONTROL_TOTAL` từ ETL thực tế ở SP-M04.
3. **Python 3.11 & 3.13 cục bộ:** Trạng thái `BLOCKED (local)` do môi trường máy trạm chỉ cài `Python 3.12.13`; đã cập nhật `.github/workflows/ci.yml` để GitHub Actions tự động xác minh trên cả `3.11` và `3.13` ngay khi push.
4. **Quyết định nghiệp vụ chờ duyệt (`Q-M02.1-01..03`, `Q-M03-01..07`):** Toàn bộ được giữ ở trạng thái `"Chưa xác định"` và cấu hình hóa trong `defaults.json`, không tự chốt thay người có thẩm quyền.
