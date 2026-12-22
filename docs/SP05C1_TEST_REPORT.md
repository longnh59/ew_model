# SP-05C.1 & SP-M01 — Báo cáo Kiểm thử Độc lập (Independent QA)

- **Nhánh kiểm thử:** `feat/sp05c1-integrity-model-assessment`
- **Base commit:** `90e8dd0d0d36a6c9e161d8935e805d20d6629f18`
- **Môi trường cục bộ:** Windows, Python `3.12.13` (`C:\Program Files\LibreOffice\program\python.exe`), chạy toàn bộ với cờ `-W default`.
- **Phiên bản Python 3.11 và 3.13:** Máy cục bộ chỉ có Python `3.12.13`; ma trận CI tại `.github/workflows/ci.yml` đã cập nhật đầy đủ cả 4 nhóm kiểm thử (bao gồm `test_sp05c1_integrity_fixes` và `benchmarks.early_warning.test_benchmark`) chạy trên `python-version: ["3.11", "3.13"]` với `-W default`.

---

## 1. Kết quả tổng hợp 4 bộ kiểm thử (`-W default`)

| # | Bộ kiểm thử | Lệnh thực thi | Kết quả | Thời gian | Cảnh báo (`-W default`) | Trạng thái |
|---|---|---|---|---|---|---|
| 1 | `dq_ew` core & extensions | `python -W default -m unittest test_doc test_extensions` | **26 / 26 OK** | `63.861s` | 0 warnings / 0 `ResourceWarning` | **PASS** |
| 2 | `live_lab` (6 module) | `python -W default -m unittest live_lab.test_flow ... test_improvements` | **62 / 62 OK** | `18.418s` | 0 warnings / 0 `ResourceWarning` | **PASS** |
| 3 | `datamind_deploy` (14 module, gồm SP-05C.1) | `python -W default -m unittest test_datamind ... test_sp05c1_integrity_fixes` | **78 / 78 OK** | `15.529s` | 0 warnings / 0 `ResourceWarning` | **PASS** |
| 4 | `benchmarks/early_warning` (SP-M01) | `python -W default -m unittest benchmarks.early_warning.test_benchmark` | **7 / 7 OK** | `3.689s` | 0 warnings / 0 `ResourceWarning` | **PASS** |
| **Tổng** | **Toàn bộ hệ thống** | **161 test cũ + 5 test SP-05C.1 + 7 test SP-M01** | **173 / 173 OK** | `101.497s` | **0 warnings** | **PASS** |

---

## 2. Xác minh bất biến không sửa thuật toán (`dq_ew/` và `live_lab/`)

Lệnh kiểm tra độc lập:
```bash
git diff --stat 90e8dd0 -- dq_ew/ live_lab/
```
- **Kết quả:** **Rỗng (0 tệp, 0 dòng thay đổi)** — xác nhận tuyệt đối không thay đổi bất kỳ thuật toán, tham số hay ngưỡng nào trong `dq_ew/` và không mở rộng giao diện standalone trong `live_lab/`.

---

## 3. Ma trận kiểm chứng TDD cho F-27..F-31 & F-26

| Mã | Kiểm thử tương ứng | Tái hiện trước sửa (`90e8dd0`) | Sau sửa (`7680151`) | Bằng chứng `file:dòng` | Trạng thái |
|---|---|---|---|---|---|
| **F-27** | `test_f27_close_readback_and_reconcile_when_om_offline_or_unclosed` | **FAIL** (`ConnectionError` / đóng EW khi OM=New) | **PASS** (đọc lại OM, 5 trạng thái đóng, idempotent, audit đầy đủ) | `datamind_deploy/om_e2e_service.py:1315-1460` | **PASS** |
| **F-28 / F-26** | `test_f28_f26_outbox_fencing_token_blocks_stale_worker_with_two_connections` | **ERROR** (`KeyError: 'lease_version'`) | **PASS** (2 SQLite connection độc lập; Worker A mất lease không thể ghi đè `sent` của Worker B) | `datamind_deploy/om_offline_sync.py` (`lease_version`, `_owns_lease`, `_fenced_update`) | **PASS** |
| **F-29** | `test_f29_blocks_normal_close_after_source_disconnected_or_stale_pass` | **FAIL** (`200 != 400`, đóng bằng PASS cũ sau 503) | **PASS** (chặn đóng thường trả 400 khi nguồn 503 hoặc PASS hết hạn `evidence_max_age_ms`) | `datamind_deploy/om_e2e_service.py`, `om_offline_sync.py` | **PASS** |
| **F-30** | `test_f30_repeated_sync_after_restart_preserves_version_and_remeasurement` | **FAIL** (`1 != 2`, reset version và mất bằng chứng đo lại) | **PASS** (restart + sync lặp bảo toàn `event_version=2` & `remeasurement_evidence`) | `datamind_deploy/om_e2e_service.py:668-710` | **PASS** |
| **F-31** | `test_f31_no_cross_monitor_fallback_marks_needs_reconcile_and_audits` | **FAIL** (mượn nhầm `OTHER_MONITOR_WRONG`) | **PASS** (không fallback chéo, ghi `needs_reconcile` + audit) | `datamind_deploy/om_e2e_service.py:612-655` | **PASS** |
| **Ma trận ID** | Rà soát `docs/SP05C_FINDINGS_AND_FIXES.md` | **Trùng F-26** cho UI | **Đã sửa** (`F-26` = Outbox Lease Concurrency; UI = `UX-01`) | `docs/SP05C_FINDINGS_AND_FIXES.md` | **PASS** |

---

## 4. Ma trận kiểm chứng SP-M01 Benchmark & Hạng mục BLOCKED

| Hạng mục | Mô tả kiểm chứng | Kết quả |
|---|---|---|
| Độ phủ 15 nhóm & ≥30 kịch bản | `test_minimum_30_scenarios_and_all_15_groups_covered` (37 kịch bản, 15/15 nhóm, 26 bất thường + 11 đối chứng) | **PASS** |
| Đủ 14 trường bắt buộc mỗi kịch bản | `test_every_scenario_contains_all_required_audit_fields` | **PASS** |
| Chống rò rỉ dữ liệu tương lai | `test_walk_forward_baselines_have_zero_future_leakage` (biến đổi tương lai `t > 25` không làm đổi dự báo `t ≤ 25`) | **PASS** |
| Tính tái lập đa seed | `test_deterministic_reproducibility_for_same_seed` | **PASS** |
| Tách bạch Detection vs Forecasting | `test_detection_and_forecasting_metrics_are_strictly_separated` | **PASS** |
| Phân biệt Predictive vs Reactive | `test_predictive_vs_reactive_distinction_is_explicit` (`S27`, `S30` có `lead_time > 0`; `S03`, `S10` có `lead_time ≤ 0`) | **PASS** |
| Xuất kết quả máy đọc được | `benchmarks/early_warning/results.json` hợp lệ schema | **PASS** |
| Kiểm thử cục bộ trên Python 3.11 & 3.13 | Máy cục bộ chỉ cài Python `3.12.13`; chuyển kiểm chứng sang GitHub Actions CI matrix `["3.11", "3.13"]` | **BLOCKED (local) / CI configured** |
| Tích hợp OpenMetadata thật / Datamind DEV | Ngoài phạm vi SP-05C.1 & SP-M01 (chờ thẩm định độc lập & phê duyệt SP-06) | **BLOCKED (by scope)** |
