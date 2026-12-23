# SP-M05 — Quyết Định Phát Hành & Đánh Giá Mức Độ Sẵn Sàng (Release Decision)

**Sprint:** SP-M05 — OpenMetadata-First Operator Experience & AI-Assisted Incident Management
**Nhánh bàn giao:** `feat/spm05-om-operator-experience`
**Base commit:** `993ff520bfcc63b84ab0f087087bf871683b46a6`

---

## 1. Kết Luận Phát Hành

> **QUYẾT ĐỊNH: `CONDITIONAL PASS (OFFLINE READY — CHƯA SẴN SÀNG PRODUCTION)`**

- **ĐẠT yêu cầu nghiệm thu SP-M05 Offline:** Người vận hành có thể khởi chạy cục bộ tại `http://127.0.0.1:8766/` trên Windows/Linux/macOS, chuyển đổi 12 danh tính mô phỏng OpenMetadata thuộc 6 vai trò, trải nghiệm trọn vẹn quy trình xử lý sự cố (nhận việc -> bằng chứng -> lineage -> AI Advisor -> phương án HITL -> Data Owner duyệt -> đo lại độc lập -> đóng sự cố -> xem audit), cấu hình monitor 6 bước (mặc định `SHADOW`), và giữ nguyên dữ liệu sau khi khởi động lại.
- **KHÔNG tuyên bố Production Ready / KHÔNG tuyên bố đã tích hợp OpenMetadata thực:** Toàn bộ định danh, lineage, transport thông báo và AI Advisor trong SP-M05 chạy trên lớp mô phỏng cục bộ an toàn (SQLite + Fake OpenMetadata + Local AI Fallback).

---

## 2. Bảng Đối Chiếu Tiêu Chí Nghiệm Thu

| # | Tiêu chí bắt buộc | Bằng chứng xác minh | Trạng thái |
|---|---|---|---|
| 1 | Kiến trúc OpenMetadata-first, tối đa 6 nhóm điều hướng chính (`<= 2` cấp) | `SPM05_PRODUCT_ARCHITECTURE.md`, `SPM05_INFORMATION_ARCHITECTURE.md`, `spm05_workspace.html` | **PASS** |
| 2 | 12 danh tính, 5 team, 5 domain, 6 vai trò; kiểm tra RBAC bắt buộc ở backend | `om_spm05_iam.py`, `test_spm05_iam.py` (3/3 PASS) | **PASS** |
| 3 | Chạy xuyên suốt backend + lưu trữ SQLite bền vững sau restart | `om_spm05_service.py`, `test_spm05_journeys.py` (`J25` PASS) | **PASS** |
| 4 | Không nút bấm giả, không hardcode số liệu UI, không tự động thực thi SQL sửa dữ liệu | Mã nguồn `static/spm05/*.js`, `ai_advisor_view.js` (chỉ dry-run) | **PASS** |
| 5 | Bảo toàn toàn bộ 274 test baseline + bổ sung test mới (`281/281 PASS`, 0 warnings) | `SPM05_QA_REPORT.md` (`-W default`) | **PASS** |
| 6 | Không sửa thư mục đóng băng `benchmarks/` và `live_lab/` | `git diff --stat 993ff520..HEAD -- benchmarks/ live_lab/` = trống | **PASS** |
| 7 | Kiểm thử trình duyệt thật `1366x768` & `1920x1080`, 0 console error, 18 ảnh chụp thật | `SPM05_USABILITY_REPORT.md`, `docs/screenshots/spm05/*.png` | **PASS** |
| 8 | Bảo toàn kịch bản chạy `live_lab` cũ & tương thích `/api/v1` | `live_lab` 62/62 PASS; `test_sp05b/c` PASS | **PASS** |
| 9 | Python 3.11 & 3.13 cục bộ | Không cài trên máy Windows cục bộ; đã cấu hình CI matrix | **CONDITIONAL (CI)** |
| 10 | Kiểm thử khả năng sử dụng với người dùng thật tại doanh nghiệp | Chưa thực hiện (mới kiểm thử trình duyệt & heuristic nội bộ) | **OPEN (SP-06)** |

---

## 3. Phân Loại Rạch Ròi Phạm Vi Thực Hiện & Tồn Đọng

### A. Đã chạy End-to-End thật (Offline, có lưu SQLite)
- Luồng phát hiện từ `dq_ew.Engine` thật cho sự cố nguồn gốc `ENGINE_GENERATED` (`INC-001..INC-004`).
- Toàn bộ vòng đời sự cố, chuyển giao có kiểm tra quyền, khóa lạc quan `409 Conflict`, đo lại độc lập tách bằng chứng gốc/đo lại, xác nhận downstream trước khi đóng, lưu audit bền vững.
- Quy trình phương án HITL 8 trạng thái, tách người đề xuất và người phê duyệt, chạy thử dry-run.
- Wizard cấu hình monitor 6 bước đọc trực tiếp danh mục 32 mẫu / 16 nhóm DQ, dry-run và lưu mặc định `SHADOW`.
- Outbox & Dead-Letter Queue (`DeliveryReliabilityStore`) hỗ trợ replay an toàn.

### B. Chạy bằng Fixture / Mock có chủ đích (Cần thay thế ở SP-06 DEV)
- Danh tính OpenMetadata (`12` user / `5` team / `5` domain) và cơ chế chuyển nhanh danh tính demo (`Demo Switch` tự khóa khi `production_mode=True`).
- 26 sự cố mẫu (`WORKFLOW_FIXTURE`) bổ sung độ phủ đầy đủ 16 kịch bản nghiệp vụ & 50 bảng doanh nghiệp.
- AI Advisor chạy ở chế độ `LOCAL_AI_FALLBACK` cục bộ, không gọi LLM bên ngoài.
- Kênh gửi thông báo sử dụng `FakeDeliveryTransport` (`MOCK_DELIVERY`).

### C. Backlog kỹ thuật & Quyết định nghiệp vụ còn chờ phê duyệt (Không tự chốt trong SP-M05)
- **Backlog mô hình từ SP-M03/SP-M04:** `F-53` (độ nhạy `expected_total`), `F-57..F-70` (đã ghi nhận rõ trạng thái/độ tin cậy trên giao diện, không che giấu).
- **Quyết định nghiệp vụ đang mở:** `Q-26` (phân quyền hành động giữa OpenMetadata Policy và EW), `Q-59` (chính sách tự động/bán tự động đóng sự cố), chính sách thời hạn hiệu lực bằng chứng đo lại (TTL), và phê duyệt bật từ `SHADOW` sang `ACTIVE` cho từng monitor mới.

---

## 4. Khuyến Nghị Cho Giai Đoạn Tiếp Theo (SP-06 — Không Triển Khai Trong Sprint Này)

1. **Kết nối OpenMetadata DEV thực:** Thay thế fixture danh tính bằng SSO/OIDC (JWT), đồng bộ thật bảng/column/lineage/owner qua OpenMetadata REST API, bật `production_mode=True`.
2. **Tích hợp AI Gateway nội bộ có kiểm soát:** Kết nối LLM doanh nghiệp đã phê duyệt qua tầng kiểm lọc PII/secret hiện có, giữ nguyên cơ chế fallback cục bộ và tách quyền duyệt HITL.
3. **Thử nghiệm với người dùng thật (Pilot Usability Study):** Mời tối thiểu 4 vai trò (Data Engineer, Data Steward, Data Owner, Business Manager) vận hành trên dữ liệu DEV thật và đo thời gian xử lý sự cố (MTTD/MTTR) trước khi mở rộng quy mô.
4. **Nghiệm thu CI đa phiên bản Python (`3.11`, `3.12`, `3.13`):** Kiểm tra xanh toàn bộ workflow `.github/workflows/ci.yml` trên GitHub Actions trước khi xem xét PR merge.
