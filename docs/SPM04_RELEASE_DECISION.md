# SP-M04 — Quyết Định Bàn Giao Offline & Khuyến Nghị SP-M05 (Release Decision)

- **Phạm vi đánh giá:** **OFFLINE ONLY** trên nhánh `feat/spm04-enterprise-dq-coverage`. Không tuyên bố Production Ready; chưa dựng OpenMetadata; chưa kết nối Datamind; chưa merge `main`.

---

## 1. Ma Trận Quyết Định Theo Từng Tiêu Chí Nghiệm Thu

| Nhóm tiêu chí | Hạng mục cụ thể | Kết quả thực tế | Trạng thái |
|---|---|---|---|
| **A. Kỹ thuật bắt buộc** | Bảo toàn 246 test baseline + 0 regression + 0 ResourceWarning | `274/274 PASS` (`246` baseline + `28` SP-M04 mới), `0 warning`, `0 ResourceWarning` (`SPM04_QA_REPORT.md`) | **PASS** |
| **A. Kỹ thuật bắt buộc** | Đóng băng `benchmarks/early_warning*` (`v1..v2.3`) và `live_lab/` | `0` dòng thay đổi | **PASS** |
| **A. Kỹ thuật bắt buộc** | Không kết nối dịch vụ thật / không dữ liệu thật / không secret / feature flag mặc định `false` | 100% offline, 6/6 cờ `spm04=false`, 32/32 template `enabled=false` | **PASS** |
| **A. Môi trường Python** | Kiểm thử Python `3.11` & `3.13` cục bộ | Chỉ có `Python 3.12.13` cục bộ; đã cấu hình CI matrix `["3.11", "3.13"]` | **BLOCKED (local)** |
| **B. Độ phủ ánh xạ** | 100% `UC-01..55`, `SM-01..06`, `POL-01..10`, `16/16` DQ dimensions, `128 >= 120` templates, đủ missing/recovery/normal/anomaly | Đạt 100% mapping coverage; phân biệt rõ phần `PARTIAL` (`UC-03.O2`, `UC-04/05`, `UC-11`, `UC-16`, `UC-17.O1`, `UC-42`, `UC-49`) | **PASS** |
| **C. Mục tiêu R&D** | Overall Precision `>= 90%` | `100.00%` (128 templates) & `100.00%` (528 sealed holdout) | **PASS** |
| **C. Mục tiêu R&D** | Overall Recall `>= 95%` | `98.80%` (128 templates — **PASS**) / `91.71%` (528 sealed holdout — **NOT MET** do `DQ-02-S004` / `F-63`) | **CONDITIONAL PASS** |
| **C. Mục tiêu R&D** | Overall F1 `>= 92%` | `99.40%` (128 templates) & `95.68%` (528 sealed holdout) | **PASS** |
| **C. Mục tiêu R&D** | P1 Missed Rate `<= 2%` | `0.00%` (0/61 trên 128 templates; 0% trên sealed holdout) | **PASS** |
| **C. Mục tiêu R&D** | Root Cause Top-3 `>= 90%`, Impact Recall `>= 90%`, Owner Routing `>= 95%`, Recovery Verification `>= 95%` | `100%` (5/5), `100%` (25/25), `100%` (82/82), `100%` (16/16) | **PASS** |

- **Kết luận tổng thể:** **`CONDITIONAL PASS (OFFLINE READY — CHƯA PHẢI PRODUCTION READY)`** — Đủ điều kiện bàn giao thẩm định độc lập; còn 3 điều kiện mở: (1) xác nhận CI xanh trên Python `3.11`/`3.13`, (2) phê duyệt các câu hỏi nghiệp vụ `Q-*` chưa xác định, (3) xử lý nợ kỹ thuật `F-53`, `F-57..F-64` trước khi triển khai Pilot DEV.

---

## 2. Các Quyết Định Nghiệp Vụ Mới Cần Phê Duyệt Trong SP-M04 (`Chưa xác định`)

Bổ sung vào danh sách `Q-39..Q-61`, `Q-M02.1-01..03`, `Q-M03-01..07`:
- **Q-M04-01:** Ngưỡng tolerance tuyệt đối/tương đối và grace period chính thức cho từng nghiệp vụ đối soát tài chính (`DQ-11`).
- **Q-M04-02:** Danh sách bảng áp dụng chế độ Data Contract nghiêm ngặt (`strict_contract`) và thẩm quyền phê duyệt `approved_contract_change` (`DQ-09`, `DQ-16`).
- **Q-M04-03:** Chính sách nâng mức ưu tiên tự động khi bảng Tier 4 ảnh hưởng trực tiếp tới báo cáo Tier 1 (`DQ-12` kịch bản 13).
- **Q-M04-04:** Số mẫu tối thiểu theo phân đoạn (`min_denominator`) và mức hiệu chỉnh kiểm định bội chính thức cho `DQ-14` Data Coverage.

---

## 3. Khuyến Nghị Cho SP-M05 (Không Tự Triển Khai Trong SP-M04)

1. **Luồng người vận hành hợp nhất (Operator Workspace):** Tiêu thụ trực tiếp `OperatorIncidentSummary` (tiếng Việt, không PII, `approval_required=True`) cùng bảng bằng chứng gốc / đo lại / phạm vi ảnh hưởng downstream từ `enterprise_lineage.py`.
2. **Giao diện cấu hình theo Template:** Đọc `dq_ew/config/dq_scenario_catalog.json` làm thư viện mẫu 16 nhóm DQ để steward chọn bật/tắt theo bảng, vẫn ghi ngưỡng thực tế vào `cfg_monitors`/`cfg_policy` mà không tạo nguồn cấu hình trùng lặp.
3. **Read-Only AI Advisor:** Chỉ nạp `OperatorIncidentSummary` + `root_cause_candidates` có bằng chứng; tuyệt đối giữ nguyên cấm chạy SQL ghi và cấm tự đóng sự cố.
4. **Xác minh thực trên OpenMetadata DEV:** Chạy bài kiểm thử hợp đồng đối chiếu 18 đối tượng tại `SPM04_OPENMETADATA_MAPPING.md` (đặc biệt `Pipeline`, `Dashboard`, `DataProduct`, `TestSuite`, `Lineage`, `Task`) trước khi lên Pilot.
