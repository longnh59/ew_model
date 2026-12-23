# SP-M01.1 — Báo cáo Kiểm thử & Thẩm định Độc lập (Independent QA Report)

- **Nhánh:** `feat/spm01-1-benchmark-validity-integration-fixes`
- **Base commit:** `a390d8351d80078dfb5733799f6d830b7b72348e`
- **Môi trường cục bộ:** Windows, Python `3.12.13` (`C:\Program Files\LibreOffice\program\python.exe`), chạy toàn bộ với cờ `-W default`.
- **Phiên bản Python 3.11 & 3.13:** Không cài cục bộ trên máy này → đánh dấu **BLOCKED (local)**; đã cập nhật đầy đủ `.github/workflows/ci.yml` matrix `["3.11", "3.13"]` chạy toàn bộ 5 bộ kiểm thử (bao gồm `test_spm01_1_integration_fixes` và `benchmarks.early_warning_v2.test_benchmark`) với `-W default`.

---

## 1. Kết quả toàn bộ 5 bộ kiểm thử (`-W default`)

| # | Bộ kiểm thử | Kết quả | Thời gian | Cảnh báo (`-W default`) | Trạng thái |
|---|---|---|---|---|---|
| 1 | `dq_ew` (`test_doc`, `test_extensions`) | **26 / 26 OK** | `63.855s` | 0 warnings / 0 `ResourceWarning` | **PASS** |
| 2 | `live_lab` (6 module) | **62 / 62 OK** | `18.045s` | 0 warnings / 0 `ResourceWarning` | **PASS** |
| 3 | `datamind_deploy` (15 module, gồm `test_sp05c1_integrity_fixes` + `test_spm01_1_integration_fixes`) | **80 / 80 OK** | `16.109s` | 0 warnings / 0 `ResourceWarning` | **PASS** |
| 4 | `benchmarks.early_warning` (Benchmark v1 giữ nguyên baseline) | **7 / 7 OK** | *(gộp bước 5)* | 0 warnings / 0 `ResourceWarning` | **PASS** |
| 5 | `benchmarks.early_warning_v2` (Benchmark v2 anti-leakage & 5-level QA) | **8 / 8 OK** | `12.990s` *(v1+v2)* | 0 warnings / 0 `ResourceWarning` | **PASS** |
| **Tổng** | **173 test cũ + 2 test F-37/F-38 + 8 test Benchmark v2** | **183 / 183 OK** | **`110.999s`** | **0 warnings** | **PASS** |

---

## 2. Xác minh bất biến không sửa thuật toán & không sửa Benchmark v1

Lệnh kiểm tra độc lập:
```bash
git diff --stat a390d83 -- dq_ew/ live_lab/ benchmarks/early_warning/
```
- **Kết quả:** **Rỗng (0 tệp, 0 dòng thay đổi)** — xác nhận tuyệt đối giữ nguyên thuật toán `dq_ew/`, giữ nguyên `live_lab/`, và giữ nguyên hoàn toàn `benchmarks/early_warning/` làm **baseline v1**.

---

## 3. Kiểm chứng tái lập tuyệt đối (2 lần chạy độc lập khác tiến trình)

Chạy `python -W default benchmarks/early_warning_v2/runner.py` hai lần liên tiếp ở hai tiến trình Python riêng biệt (xác minh không phụ thuộc `PYTHONHASHSEED`):

| Artifact đầu ra | Kích thước | SHA-256 Lần 1 == SHA-256 Lần 2 | Mã SHA-256 xác minh |
|---|---:|:---:|---|
| `benchmarks/early_warning_v2/results.json` | `60,368 bytes` | **MATCH (`True`)** | `B1E5B43023C2F4A0BAE043F48F72B2D39CCFFB878CA96E2F28F23F1959763881` |
| `benchmarks/early_warning_v2/raw_events.jsonl.gz` | `1,324,178 bytes` | **MATCH (`True`)** | `69FFB62F1CC1D0AF5A1DA90EC14E1AC87D5CA978F618B161A2FE347B231BEE02` |
| `benchmarks/early_warning_v2/scenario_results.csv` | `755,928 bytes` | **Khớp 1,440 dòng `ew_engine` + 2,970 dòng baseline** | Verified by `test_08` |

---

## 4. Checklist Kiểm định Độc lập (Agent 6)

| Hạng mục kiểm định | Bằng chứng kiểm chứng | Kết quả |
|---|---|---|
| Giữ nguyên 173 test cũ (gồm benchmark v1) | 26 + 62 + 78 + 7 = 173/173 PASS | **PASS** |
| Regression test đầy đủ F-32..F-38 | `test_spm01_1_integration_fixes.py` (F-37, F-38) + `benchmarks/early_warning_v2/test_benchmark.py` (F-32..F-36) | **PASS** |
| Không rò rỉ tương lai (`F-32`, baselines) | AST audit `test_01` + future-mutation test `test_05` | **PASS** |
| Baseline dùng cùng dữ liệu & cùng hàm đánh giá | `scenario_registry.py::_run_univariate_engine_and_baselines` gọi cùng `evaluators.py` | **PASS** |
| Không hardcode kết quả mong đợi | Mọi kết quả sinh runtime từ `Engine`/`detect`/`ml_layer`; `test_08` đối chiếu trực tiếp từ `raw_events.jsonl.gz` | **PASS** |
| Kiểm tra điều kiện mất P1 | Xác minh `47/520` ca P1 bị bỏ sót (`30` ở `V2-S36`, `16` ở `V2-S28`, `1` ở `V2-S38`) & chứng minh `MLEta` tăng P1 missed từ `1.53% → 18.88%` dù giảm MAE 16× | **PASS** |
| Kiểm thử trên Python 3.11 & 3.13 cục bộ | Máy cục bộ chỉ cài Python `3.12.13`; đã kích hoạt CI matrix `["3.11", "3.13"]` | **BLOCKED (local) / CI ready** |
| Bằng chứng trên dữ liệu vận hành thực tế (Datamind DEV/Prod) | Ngoài phạm vi SP-M01.1 (chưa kết nối Datamind, chưa dựng OpenMetadata) | **BLOCKED (by scope)** |
