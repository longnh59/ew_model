# SP-M05 — Báo Cáo Kiểm Thử Độc Lập & Hồi Quy (QA Report)

**Vai trò thực hiện:** Agent 8 — Independent QA & Usability Evaluator (điều phối tuần tự bởi Tech Lead, minh bạch thực tế)
**Nhánh:** `feat/spm05-om-operator-experience`
**Base commit:** `993ff520bfcc63b84ab0f087087bf871683b46a6` (`feat/spm04-enterprise-dq-coverage`)
**Ngày kiểm thử:** 2026-12-23
**Chế độ chạy:** 100% OFFLINE (`127.0.0.1:8766`, SQLite cục bộ, không kết nối OpenMetadata/Datamind/LLM/Internet)

---

## 1. Môi Trường Kiểm Thử & Ma Trận Python

| Môi trường | Phiên bản / Cấu hình | Kết quả | Ghi chú minh bạch |
|---|---|---|---|
| **OS Cục bộ** | Windows (PowerShell 5.1) | PASS | Chạy thật toàn bộ 281 unit/integration tests + live server + Chromium headless |
| **Python 3.12** | `3.12.13` (`C:\Program Files\LibreOffice\program\python.exe`) | **281/281 PASS** | Chạy với `-W default`, **0 Warning**, **0 ResourceWarning** |
| **Python 3.11** | Không cài trên máy cục bộ | **BLOCKED (local)** | Đã cấu hình chạy trên GitHub Actions CI (`.github/workflows/ci.yml`) |
| **Python 3.13** | Không cài trên máy cục bộ | **BLOCKED (local)** | Đã cấu hình chạy trên GitHub Actions CI (`.github/workflows/ci.yml`) |
| **Trình duyệt thật** | Chromium (via built-in browser agent, `BROWSER_HOST_FACTS` verified) | **PASS (18/18 màn hình)** | Playwright Python chưa cài cục bộ (`playwright: False`); đã kiểm thử trình duyệt thật tại `1366x768` và `1920x1080` |

> **Ghi nhận kỹ thuật về Windows `core.autocrlf=true`:** Khi chạy `benchmarks.enterprise_dq_v1.test_benchmark` lần đầu trên Windows, `test_02_holdout_manifest_disjoint_seeds_and_sha256_integrity` báo lệch SHA-256 do Git trên Windows tự động chuyển LF sang CRLF khi checkout file đóng băng `benchmarks/enterprise_dq_v1/*.py`. Sau khi kiểm chứng SHA-256 trên bản LF gốc trong Git (không sửa bất kỳ commit hay nội dung nào trong `benchmarks/`, `git diff --stat -- benchmarks/` = trống), `benchmarks.enterprise_dq_v1` đạt **5/5 PASS (`0.911s`)**. Trên Linux CI (Ubuntu), file được checkout nguyên bản LF.

---

## 2. Kết Quả Hồi Quy Toàn Hệ Thống (`-W default`)

| Nhóm kiểm thử | Lệnh thực thi | Baseline (SP-M04) | SP-M05 | Thời gian | Cảnh báo (`-W default`) | Trạng thái |
|---|---|---:|---:|---:|---:|---|
| **1. `dq_ew`** | `python -W default -m unittest discover -v` (trong `dq_ew/`) | 82 | **82** | 67.79s | 0 | **PASS** |
| **2. `live_lab`** | `python -W default -m unittest discover -v` (trong `live_lab/`) | 62 | **62** | 17.97s | 0 | **PASS** |
| **3. `datamind_deploy`** | `python -W default -m unittest discover -v` (trong `datamind_deploy/`) | 92 | **99** (+7 mới) | 22.37s | 0 | **PASS** |
| **4. `benchmarks` (v1..v2.3 + `enterprise_dq_v1`)** | `python -W default -m unittest benchmarks... -v` | 38 | **38** | 226.41s + 0.91s | 0 | **PASS** |
| **TỔNG CỘNG** | | **274** | **281** (+7 test methods mới) | **~335s** | **0 Warning / 0 ResourceWarning** | **281/281 PASS** |

### Kiểm tra bảo toàn thư mục đóng băng & tương thích ngược
- `git diff --stat 993ff520..HEAD -- benchmarks/ live_lab/`: **0 file thay đổi** (bảo toàn tuyệt đối).
- `test_sp05b_e2e_workspace.py` và `test_sp05c_ui_ux.py`: **PASS nguyên vẹn**, không sửa test cũ, tương thích ngược `/api/v1/*` và `create_server(service=...)`.
- `test_spm03_notification_reliability.py`: **5/5 PASS** sau khi bổ sung `check_same_thread=False` (bảo vệ bằng `threading.RLock`) trong `datamind_deploy/delivery_reliability.py` cho `ThreadingHTTPServer`.

---

## 3. Ma Trận Kiểm Thử 30 User Journey (`J01..J30`)

Mọi hành trình được kiểm chứng tự động end-to-end qua HTTP server thực tại `datamind_deploy/test_spm05_journeys.py` (`test_01..test_04`) và `datamind_deploy/test_spm05_iam.py` (`test_01..test_03`):

| Mã | Hành trình kiểm thử | Phương thức xác minh | Kết quả |
|---|---|---|---|
| **J01** | Data Engineer mở Công việc của tôi, thấy P1 cần xử lý ngay | `GET /api/v2/workspace` + Browser (`01_my_workspace.png`) | **PASS** |
| **J02** | Chuyển sang Sức khỏe dữ liệu, lọc theo domain, mở Grid | `GET /api/v2/data-health` + Browser (`02_data_health.png`, `03_grid_view.png`) | **PASS** |
| **J03** | Từ ô Grid đỏ drill-down tới tài sản và sự cố tương ứng | `GET /api/v2/assets/<fqn>` + Browser (`04_asset_detail.png`) | **PASS** |
| **J04** | Nhận xử lý (Claim) sự cố P1, cập nhật trạng thái & audit | `POST /api/v2/incidents/INC-001/claim` | **PASS** |
| **J05** | Xem bằng chứng gốc, chuỗi thời gian 90 ngày, nguồn gốc phát hiện | `GET /api/v2/incidents/INC-001` (`evidence`, `provenance`) | **PASS** |
| **J06** | Xem lineage impact và danh sách bảng/dashboard downstream | `GET /api/v2/incidents/INC-001` (`lineage`) + Browser (`07_lineage_impact.png`) | **PASS** |
| **J07** | Chuyển giao sự cố cho user/team hợp lệ | `POST /api/v2/incidents/INC-002/assign` | **PASS** |
| **J08** | Từ chối chuyển giao cho người không quyền hoặc inactive owner (`403`/`400`) | `POST /api/v2/incidents/INC-002/assign` (`usr_no_access`, `usr_inactive_fin`) | **PASS** |
| **J09** | Gọi AI Advisor giải thích sự cố, trả về 11 phần kèm `evidence_id` có thể kiểm chứng | `POST /api/v2/incidents/INC-001/ai-diagnose` + Browser (`08_ai_investigation.png`) | **PASS** |
| **J10** | Mô phỏng AI không khả dụng, hiển thị fallback cục bộ rõ ràng | `POST /api/v2/incidents/INC-001/ai-diagnose` (`simulate_unavailable=true`) | **PASS** |
| **J11** | Đề xuất phương án xử lý HITL kèm rủi ro và kế hoạch rollback | `POST /api/v2/incidents/INC-001/plans` + Browser (`09_action_plan.png`) | **PASS** |
| **J12** | Data Owner phê duyệt phương án (người lập bị chặn tự duyệt `403`) | `POST /api/v2/plans/<id>/transition` (`approve`) + Browser (`10_approval_workflow.png`) | **PASS** |
| **J13** | Data Owner từ chối phương án kèm lý do bắt buộc | `POST /api/v2/plans/<id>/transition` (`reject`) | **PASS** |
| **J14** | Đo lại chất lượng thất bại (`FAIL`), giữ nguyên bằng chứng gốc & chặn đóng | `POST /api/v2/incidents/INC-001/remeasure` (`still_failing`) | **PASS** |
| **J15** | Đo lại chất lượng thành công (`PASS`), lưu bằng chứng phục hồi tách biệt | `POST /api/v2/incidents/INC-001/remeasure` (`recovered`) + Browser (`11_recovery_verification.png`) | **PASS** |
| **J16** | Đóng sự cố thủ công sau khi xác nhận downstream & ghi đầy đủ audit | `POST /api/v2/incidents/INC-001/close` | **PASS** |
| **J17** | Data Steward cấu hình monitor mới qua wizard 6 bước, chạy thử dry-run & mặc định `SHADOW` | `POST /api/v2/monitors/preview` + `POST /api/v2/monitors` + Browser (`12_monitor_wizard.png`, `13_monitor_preview.png`) | **PASS** |
| **J18** | Business Manager xem sức khỏe tổng quan, không thấy/không được thực hiện nút can thiệp kỹ thuật | `GET /api/v2/data-health` + `POST claim/close -> 403` + Browser (`17_manager_overview.png`) | **PASS** |
| **J19** | Platform Admin xem mapping user/team, chính sách & lịch sử audit | `GET /api/v2/governance` + Browser (`14_user_team_mapping.png`, `15_governance_policy.png`, `16_audit_timeline.png`) | **PASS** |
| **J20** | Platform Admin kiểm tra sự cố DLQ (`INC-014`) và kích hoạt replay outbox an toàn | `POST /api/v2/outbox/<id>/replay` | **PASS** |
| **J21** | Viewer chỉ xem được dữ liệu trong phạm vi, bị từ chối mọi mutation (`403`) | `POST claim/plan/monitor/reset -> 403` | **PASS** |
| **J22** | User không được cấp quyền (`usr_no_access`) nhận `403` rõ ràng trên mọi API nghiệp vụ | `GET /api/v2/workspace -> 403` | **PASS** |
| **J23** | Data Engineer domain Banking không thấy/không thao tác được sự cố domain Finance (`403`) | `GET /api/v2/incidents/INC-003 -> 403` | **PASS** |
| **J24** | Xung đột cập nhật đồng thời (`expected_version` cũ) trả về `409 Conflict` | `POST /api/v2/incidents/.../claim` với `expected_version=0` | **PASS** |
| **J25** | Khởi động lại ứng dụng giữ nguyên toàn bộ sự cố, phương án HITL, monitor và audit trong SQLite | Tạo instance `SPM05WorkspaceService` thứ 2 cùng `db_dir` | **PASS** |
| **J26** | Lưới 9 trạng thái tách biệt rõ `PASS`, `WARN`, `FAIL`, `INSUFFICIENT_DATA`, `UNKNOWN`, `MAINTENANCE`, `SHADOW`, `NOT_EVALUATED`, `RECOVERED` | Kiểm tra tập trạng thái trên `/api/v2/data-health` | **PASS** |
| **J27** | Sự cố không có owner hoạt động (`INC-013`, `usr_inactive_fin`) cảnh báo rõ trên hồ sơ | Kiểm tra `owner_warning` trên `INC-013` | **PASS** |
| **J28** | Cố đóng sự cố khi chưa đo lại `PASS` hoặc chưa đủ xác nhận downstream bị chặn (`409`/`400`) | `POST /api/v2/incidents/.../close` | **PASS** |
| **J29** | Ngăn chặn chuyển đổi danh tính demo khi `production_mode=True` (`403`) | `test_03_production_mode_disables_demo_identity_switch` | **PASS** |
| **J30** | Tuân thủ quy tắc giao diện an toàn (0 CDN ngoài, 0 `style=""`, 0 `onclick=`, tự host font) | Quét tự động toàn bộ HTML/CSS/JS của SP-M05 | **PASS** |

---

## 4. Các Lỗi Phát Hiện Trong QA & Đã Khắc Phục Trước Khi Đóng Sprint

1. **Lỗi SQLite Threading trên `ThreadingHTTPServer` (`delivery_reliability.py`):**
   - *Phát hiện:* Khi mở tab `Quản trị vận hành` (`/api/v2/governance`) từ nhiều thread đồng thời, `sqlite3.ProgrammingError: SQLite objects created in a thread can only be used in that same thread` phát sinh ở `DeliveryReliabilityStore`.
   - *Khắc phục:* Truyền `check_same_thread=False` khi mở kết nối trong `datamind_deploy/delivery_reliability.py` (đồng bộ truy cập bằng `threading.RLock`).
   - *Kiểm chứng sau sửa:* `test_spm03_notification_reliability` (5/5 PASS), `test_spm05_journeys` (4/4 PASS), trình duyệt mở tab Governance trả về HTTP `200`, `0` lỗi network.
2. **4 lỗi hiển thị/nghiệp vụ phát hiện qua Browser QA thực tế (Phase E):**
   - Xem chi tiết tại [SPM05_USABILITY_REPORT.md](file:///C:/Users/longph/.gemini/antigravity/scratch/dq_ew_spm05/docs/SPM05_USABILITY_REPORT.md): (a) độ rộng brand sidebar, (b) cắt nhãn tên bảng trong SVG Lineage, (c) trùng số thứ tự `1. 1.` trong bước kế hoạch HITL, (d) KPI `Chờ tôi phê duyệt` đếm cả kế hoạch do chính người đề xuất tạo (đã sửa lọc đúng `"approve_plan" in permissions and proposer_id != user_id`).
