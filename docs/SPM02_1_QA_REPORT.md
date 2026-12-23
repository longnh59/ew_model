# SP-M02.1 — Báo cáo Kiểm định Độc lập (QA & Release Gate)

- **Repository:** `longnh59/ew_model`
- **Branch:** `feat/spm02-1-engine-parity-alert-precision`
- **Base commit:** `2b49533647769f24ea9a542ab6f3513d77c353d5`
- **Môi trường cục bộ:** Windows, Python `3.12.13` (`-W default`)
- **Môi trường Python 3.11 & 3.13:** **BLOCKED (cục bộ)** — đã bổ sung đầy đủ các module test SP-M02.1 mới vào ma trận CI `.github/workflows/ci.yml` (`python-version: ["3.11", "3.13"]`).

---

## 1. Tổng hợp Kết quả Kiểm thử Toàn Repo (`-W default`)

| Bộ kiểm thử | Test cũ | Test mới SP-M02.1 | Tổng | Kết quả | Thời gian | Cảnh báo (`-W default` / `ResourceWarning`) |
|---|---:|---:|---:|:---:|---:|---:|
| `dq_ew` (8 module, gồm `test_spm02_1_*`) | 41 | +8 | **49** | **PASS** | 66.49s | **0** |
| `live_lab` (6 module flow/API/AI/multi-DB) | 62 | 0 | **62** | **PASS** | 17.55s | **0** |
| `datamind_deploy` (16 module SP-01..SP-M02) | 83 | 0 | **83** | **PASS** | 16.87s | **0** |
| `benchmarks` (`v1`, `v2`, `v2.1`, `v2.2`) | 21 | +6 | **27** | **PASS** | 157.10s | **0** |
| **TỔNG CỘNG** | **207** | **+14** | **221** | **221/221 PASS** | **258.02s** | **0 cảnh báo** |

---

## 2. Xác minh Từng Phát hiện (F-47 đến F-52) & Cổng Liêm chính

| Mã / Tiêu chí | Bằng chứng xác minh | Kết quả |
|---|---|:---:|
| **F-47 & F-50** (Engine-Benchmark Parity + 6 tầng) | `dq_ew/test_spm02_1_engine_parity.py` (`V2-S38` seed 107 khớp 100%) + `Div = 0` trên toàn bộ `B2..B5` (420 quan sát & 300 holdout) | **PASS** |
| **F-48** (ETA Strategy Correctness) | `dq_ew/test_spm02_1_eta_correctness.py` (`linear_eta` 120m: `TP=193, FP=69, FN=3` + 8 trường hợp biên + 5 horizon kèm MedAE) | **PASS** |
| **F-49** (Recovery-Aware ETA + Shadow Default) | `dq_ew/test_spm02_1_recovery_and_history.py` (7 điều kiện batch, `B3_shadow == B2`, `B5` giảm `60 -> 0` P1 giả, giữ 100% `slow_tail`) | **PASS** |
| **F-51** (Operator-Day & 6 phân loại FP notif) | `benchmarks/early_warning_v2_2/test_benchmark.py` (`test_04`: `distinct (operator_id, date) = 80`, `0.875 -> 0.0875` / op-day) | **PASS** |
| **F-52** (Sealed Holdout `501..530` & Manifest SHA-256) | `test_05`: giao với 63 seed cũ bằng `∅`, 300 batch độc lập qua Engine thật (`B5`: `180/180 TP`, `0.00%` P1 missed, `Prec 92.78%`) | **PASS** |
| **Đối chiếu trực tiếp Raw Event Log** | `test_06`: đọc `raw_events_v2_2.jsonl.gz` tự tính lại toàn bộ 6 tầng cho mọi cấu hình `observed` & `sealed_holdout`, khớp 100% `results.json` | **PASS** |
| **Đối chiếu Baseline độc lập 420 lượt (`refresh_ml=False`)** | `A0`: `174 TP, 70 FP, 26 FN`; `A6`: `198 TP, 70 FP, 2 FN` — khớp chính xác 100% qua Engine thật | **PASS** |
| **Đóng băng `v1`, `v2`, `v2.1` & `live_lab`** | `git diff --stat 2b49533 -- benchmarks/early_warning/ benchmarks/early_warning_v2/ benchmarks/early_warning_v2_1/ live_lab/` = 0 dòng | **PASS** |
| **Tính tái lập xác định (Determinism)** | `test_06` chạy 2 lần độc lập trên seeds `(101, 201)` và holdout `(501,)`, toàn bộ 6 tầng khớp 100% | **PASS** |
| **Chống gian lận F-43** | `test_spm02_hybrid_eta.py` (`test_01`): `dq_ew/eta_strategy.py` không chứa tên archetype, scenario ID hay ground truth | **PASS** |

---

## 3. Chuỗi Commit Độc lập Trên Nhánh `feat/spm02-1-engine-parity-alert-precision`

1. `c51a724` — Agent 2: Sửa phân loại ETA F-48, tính nhất quán `breach_predicted` & trạng thái `UNAVAILABLE`
2. `ba3e3aa` — Agent 1: Hợp đồng dùng chung Engine/Benchmark & tách 6 tầng vận hành (F-47, F-50)
3. `f314fbe` — Agent 3 & 4: Mô hình nhận thức phục hồi 7 điều kiện (mặc định `shadow`) & lịch sử nhân quả (F-49)
4. `77cd5e8` — Agent 3 & 4: Sửa đối xứng tăng tốc `acceleration_current_rate` & chống nhiễu `p80` lịch sử hỗn hợp
5. *(commit Benchmark v2.2 & CI)* — Agent 5 & 6: `benchmarks/early_warning_v2_2/` & `.github/workflows/ci.yml`
6. *(commit Tài liệu SP-M02.1)* — 8 tài liệu `docs/SPM02_1_*.md`

**Kết luận Release Gate:** Đạt toàn bộ tiêu chí kiểm định SP-M02.1 (221/221 PASS, 0 cảnh báo, 0 sai lệch Engine–Benchmark, 5/5 mục tiêu R&D đạt trên cả tập quan sát lẫn Sealed Holdout). Dừng chờ thẩm định độc lập; không merge `main`, không triển khai SP-M03, không dựng OpenMetadata.
