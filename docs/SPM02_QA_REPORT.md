# SP-M02 — Báo cáo Kiểm định Độc lập (QA & Release Gate)

- **Branch:** `feat/spm02-early-warning-model-improvements`
- **Base commit:** `d1a30f41064dbbaa5e6d966a1039a94df6d864aa`
- **Môi trường kiểm thử cục bộ:** Windows, Python `3.12.13` (`-W default`)
- **Môi trường Python 3.11 & 3.13:** **BLOCKED (cục bộ)** — máy cục bộ không cài sẵn Python 3.11 và 3.13; đã cập nhật đầy đủ toàn bộ module kiểm thử mới vào ma trận CI `.github/workflows/ci.yml` (`python-version: ["3.11", "3.13"]`) để kiểm định tự động trên GitHub Actions ngay sau khi push.

---

## 1. Tổng hợp Kết quả Kiểm thử (`-W default`)

| Bộ kiểm thử | Số test cũ | Số test mới SP-M02 | Tổng test | Kết quả | Thời gian | Cảnh báo (`-W default` / `ResourceWarning`) |
|---|---:|---:|---:|:---:|---:|---:|
| `dq_ew` (`test_doc`, `test_extensions`, `test_spm02_*`) | 26 | +15 | **41** | **PASS** | 66.41s | **0** |
| `live_lab` (6 module flow, API, AI ops, multi-DB, asset spec) | 62 | 0 | **62** | **PASS** | 18.57s | **0** |
| `datamind_deploy` (16 module SP-01..SP-M02) | 80 | +3 | **83** | **PASS** | 20.66s | **0** |
| `benchmarks` v1 & v2 (đóng băng) | 15 | 0 | **15** | **PASS** | 13.30s | **0** |
| `benchmarks` v2.1 (Ablation `A0..A6`, F-39..F-46) | 0 | +6 | **6** | **PASS** | 98.98s | **0** |
| **TỔNG CỘNG** | **183** | **+24** | **207** | **207/207 PASS** | **217.92s** | **0 cảnh báo** |

---

## 2. Xác minh Các Cổng An toàn & Liêm chính Khoa học

| Tiêu chí Release Gate | Phương pháp xác minh | Kết quả |
|---|---|:---:|
| Bảo toàn 183 kiểm thử cũ | Chạy toàn bộ 183 test cũ với `-W default` | **PASS (183/183)** |
| Đóng băng benchmark v1, v2 & UI `live_lab` | `git diff --stat d1a30f4 -- benchmarks/early_warning/ benchmarks/early_warning_v2/ live_lab/` | **PASS (0 dòng thay đổi)** |
| Regression tests cho F-39 đến F-46 | `test_spm02_hybrid_eta.py`, `test_spm02_integration_events.py`, `benchmarks/early_warning_v2_1/test_benchmark.py` | **PASS** |
| Chống rò rỉ dữ liệu tương lai & routing gian lận (F-43) | Kiểm tra AST/mã nguồn `dq_ew/eta_strategy.py` + walk-forward test v1/v2/v2.1 | **PASS** |
| Tái tính chỉ số từ raw event log (F-45) | Đọc `raw_events_a6.jsonl.gz` tái tính L2/L3 so khớp 100% `results.json` | **PASS** |
| Tách tập Validation (`101..115`) & Holdout (`116..130`) | `test_05` xác minh hai tập rời nhau, Platt chỉ fit trên Validation | **PASS** |
| Tính tái lập xác định (Determinism) | `test_06` chạy 2 lần độc lập trên seeds `(101, 102)`, kết quả khớp 100% | **PASS** |
| Không hồi quy an toàn P1 ở mọi cấu hình `A0..A6` | `p1_safety_regression = False` trên tất cả `A1..A6`; `A6` giảm P1 missed `9.04% -> 0.00%` | **PASS** |
| Không hardcode ngày lễ `2026-09-01` / tên scenario | Kiểm tra mã nguồn `dq_ew/engine.py`, `dq_ew/detect.py`, `dq_ew/eta_strategy.py` | **PASS** |
| Không tự chốt chính sách nghiệp vụ (Q-26, Q-59, Q-M02-*) | Ghi rõ `"Chưa xác định"` tại `docs/SPM02_ARCHITECTURE.md` | **PASS** |
| Kiểm thử đa phiên bản Python 3.11 & 3.13 | Cục bộ chỉ có Python 3.12.13; đã cấu hình `.github/workflows/ci.yml` matrix 3.11 & 3.13 | **BLOCKED (local) / CI Ready** |

---

## 3. Đánh giá Trung thực Mức độ Đạt Mục tiêu R&D & Giới hạn Tồn đọng

- **4/8 mục tiêu R&D ĐẠT trên cả All 30 Seeds và Holdout:**
  - Scenario Recall: **`100.0%`** ($\ge 97\%$)
  - P1 Missed Rate: **`0.00%`** ($\le 2\%$)
  - V2-S36 Missed: **`0/30`** (`= 0`)
  - V2-S28 Recall: **`100.0%`** ($\ge 85\%$)
- **4/8 mục tiêu R&D CHƯA ĐẠT (ghi nhận trung thực, không nới lỏng test):**
  - Scenario F1: **`92.06%`** all / **`92.51%`** holdout (mục tiêu $\ge 93\%$)
  - Scenario Precision: **`85.29%`** all / **`86.06%`** holdout (mục tiêu $\ge 90\%$)
  - Scenario FPR: **`29.62%`** all / **`28.14%`** holdout (mục tiêu $\le 15\%$)
  - Event Precision: **`82.19%`** all / **`82.16%`** holdout (mục tiêu $\ge 85\%$)
- **Nguyên nhân gốc đã định lượng:** `V2-S47` (cố ý không tự học regime shift kéo dài chưa có xác nhận nghiệp vụ) chiếm `57.3%` tổng FP sự kiện (`580/1,012`); kế đến là `V2-S39` (chậm đầu phục hồi), `V2-S41/S42` (chuỗi dài 60 ngày với `k_warn = 2.5`) và `V2-S18` (21/30 seed còn dư nhẹ sau khoảng khuyết nhiều ngày).

---

## 4. Danh sách Commit trên Nhánh `feat/spm02-early-warning-model-improvements`

| STT | Commit | Phạm vi |
|---|---|---|
| 1 | `a172e1a` | Agent 5 — Integration Events F-40 & F-41 (7 event types, workflow conflict) |
| 2 | `0222714` | Agent 2 — Holiday & Calendar Safety (`A1`, `dq_ew/defaults.json`, `dq_ew/engine.py`) |
| 3 | `71b9148` | Agent 3 — Hybrid ETA, Stall Detection & Risk Calibration (`A2`, `dq_ew/eta_strategy.py`) |
| 4 | `6291106` | Agent 4 — Calendar-Aligned HW/STL OOS, CUSUM Recovery & Schema Contract (`A3..A5`, `dq_ew/detect.py`) |
| 5 | `a3daaa7` | Agent 1 & 6 — Benchmark v2.1 Ablation Study (`A0..A6`, F-39..F-46) & `.github/workflows/ci.yml` |
| 6 | *(commit tài liệu SP-M02)* | 8 tài liệu bắt buộc `docs/SPM02_*.md` |

**Kết luận Release Gate:** Đủ điều kiện bàn giao thẩm định độc lập trên nhánh `feat/spm02-early-warning-model-improvements`. Chưa merge `main`, chưa triển khai Production, chưa dựng OpenMetadata.
