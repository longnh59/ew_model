# SP-M05 — Báo Cáo Đánh Giá Khả Năng Sử Dụng & Giao Diện (Usability Report)

**Vai trò thực hiện:** Agent 8 — Independent QA & Usability Evaluator
**URL kiểm thử trực tiếp:** `http://127.0.0.1:8766/`
**Trình duyệt xác minh:** Chromium thực (`BROWSER_HOST_FACTS` xác nhận origin `http://127.0.0.1:8766`, `blocked_origins: none`)

> **Tuyên bố minh bạch bắt buộc:** Báo cáo này dựa trên kiểm thử kỹ thuật giao diện tự động/trình duyệt thực và đánh giá heuristic theo chuẩn vận hành. **Chưa thực hiện nghiên cứu khả năng sử dụng với người dùng thật (human usability testing / user interview) tại doanh nghiệp**; đây là hạng mục khuyến nghị cho giai đoạn Pilot DEV (SP-06).

---

## 1. Kết Quả Đo Đạc Kỹ Thuật Trên Trình Duyệt Thực

| Tiêu chí kiểm tra | Kết quả đo thực tế | Ngưỡng mục tiêu | Đánh giá |
|---|---|---|---|
| **Lỗi JavaScript Console (18 màn hình)** | **0 lỗi** | 0 | **PASS** |
| **Lỗi Network / HTTP 5xx (sau bản vá thread-safe)** | **0 lỗi** (50/50 request thành công) | 0 | **PASS** |
| **Yêu cầu CDN ngoài (External requests)** | **0 request** (font IBM Plex tự host tại `/static/fonts/`) | 0 | **PASS** |
| **Tràn ngang (Horizontal overflow) tại `1366x768`** | **0px** (`scrollWidth 1351px <= clientWidth 1366px`) | 0px | **PASS** |
| **Tràn ngang (Horizontal overflow) tại `1920x1080`** | **0px** (`scrollWidth 1905px <= clientWidth 1920px`) | 0px | **PASS** |
| **Chế độ Sáng / Tối (Light / Dark mode)** | Hoạt động mượt qua token CSS, tương phản chữ rõ ràng | Đạt WCAG 2.1 AA | **PASS** |
| **Điều hướng bàn phím & Modal/Drawer** | Hỗ trợ `Tab`, focus ring `:focus-visible`, focus trap trong modal, phím `Escape` đóng modal/drawer | Hỗ trợ đầy đủ | **PASS** |
| **Ngôn ngữ hiển thị mặc định** | 100% tiếng Việt vận hành (kèm thuật ngữ chuẩn như `SLA`, `P1`, `Lineage`, `Shadow`, `Dry-run`) | Tiếng Việt mặc định | **PASS** |

---

## 2. Đo Số Thao Tác Click Từ Trang Chủ (`Công việc của tôi`)

| Tác vụ vận hành cốt lõi | Số click đo được | Mục tiêu thiết kế | Đánh giá |
|---|---:|---:|---|
| **Mở chi tiết sự cố P1 ưu tiên cao nhất** | **1 click** | `<= 2 click` | **PASS** |
| **Nhận xử lý (Claim) sự cố P1** | **1 click** (từ thanh hành động trực tiếp) | `<= 2 click` | **PASS** |
| **Xem bằng chứng gốc & biểu đồ lịch sử 90 ngày** | **2 click** (Mở sự cố -> Tab Bằng chứng) | `<= 2 click` | **PASS** |
| **Mở Trợ lý AI từ ngay trong trang chi tiết sự cố** | **1 click** (bảng AI gắn trực tiếp bên phải) | `1 click` | **PASS** |
| **Xem sơ đồ ảnh hưởng Lineage & bảng downstream** | **2 click** (Mở sự cố -> Tab Ảnh hưởng Lineage) | `<= 2 click` | **PASS** |

---

## 3. Vòng Điều Chỉnh Sau Kiểm Thử Trình Duyệt (Phase E — Phát Hiện -> Chỉnh Sửa -> Kiểm Chứng Lại)

Trong quá trình rà soát 18 ảnh chụp trình duyệt thực, 4 điểm bất tiện nhỏ đã được phát hiện và sửa ngay trong mã nguồn trước khi đóng sprint:

| # | Phát hiện từ ảnh chụp thực tế | Tệp điều chỉnh | Cách khắc phục | Kiểm chứng sau sửa |
|---|---|---|---|---|
| **1** | Tiêu đề thương hiệu `EW · OpenMetadata` ở sidebar sát nút thu gọn tại chiều rộng `236px` | `tokens.css`, `components.css` | Tăng `--sidebar-w` lên `248px`, giảm `.brand-title` xuống `14px` kèm `text-overflow: ellipsis` | Không còn cắt sát nút thu gọn |
| **2** | Sơ đồ SVG Lineage dùng `.slice(-24)` trên FQN dài làm cắt mất phần đầu tên bảng | `components.js` (`renderLineageSvg`) | Trích xuất tên ngắn sau dấu `.` cuối cùng (`split('.').pop()`) kèm `<title>` đầy đủ khi hover | Nhãn nút hiển thị tên bảng rõ ràng |
| **3** | Các bước kế hoạch HITL có sẵn tiền tố `1. `, `2. ` lồng trong thẻ `<ol>` tạo hiển thị `1. 1. ...` | `ai_advisor_view.js` | Bỏ tiền tố `^\d+\.\s*` trước khi render `<li>` trong `<ol>` | Danh sách bước đánh số sạch một cấp |
| **4** | KPI `Chờ tôi phê duyệt` trên màn hình Data Engineer đếm cả phương án do chính Engineer đó đề xuất (trong khi chính sách cấm tự duyệt) | `om_spm05_service.py` (`get_my_workspace`) | Lọc `pending_plans` đúng điều kiện `"approve_plan" in permissions and proposer_id != user_id` | Engineer thấy `0` chờ duyệt; Data Owner thấy đúng kế hoạch cần duyệt; `test_spm05_journeys` 4/4 PASS |

---

## 4. Danh Mục 18 Ảnh Chụp Màn Hình Thực Tế

Toàn bộ 18 ảnh chụp được lưu trong `docs/screenshots/spm05/`:

1. `01_my_workspace.png` — Công việc của tôi (Data Engineer Banking)
2. `02_data_health.png` — Tổng quan Sức khỏe dữ liệu theo 5 Domain & 16 nhóm DQ
3. `03_grid_view.png` — Lưới trạng thái 14 ngày × 16 bảng (tách biệt 9 trạng thái)
4. `04_asset_detail.png` — Chi tiết tài sản dữ liệu & chuỗi lịch sử
5. `05_incident_center.png` — Trung tâm sự cố (bộ lọc ưu tiên, trạng thái, domain)
6. `06_incident_detail.png` — Hồ sơ sự cố P1 (6 trạng thái tách biệt, thanh tác vụ nhanh)
7. `07_lineage_impact.png` — Sơ đồ ảnh hưởng Lineage & bảng downstream
8. `08_ai_investigation.png` — Trợ lý AI điều tra sự cố 11 phần kèm `evidence_id`
9. `09_action_plan.png` — Đề xuất phương án xử lý HITL (rủi ro & rollback)
10. `10_approval_workflow.png` — Data Owner phê duyệt phương án xử lý
11. `11_recovery_verification.png` — Đo lại độc lập & xác nhận phục hồi trước khi đóng
12. `12_monitor_wizard.png` — Wizard cấu hình monitor 6 bước (32 mẫu / 16 DQ)
13. `13_monitor_preview.png` — Bước 5 chạy thử Dry-run & cảnh báo mặc định `SHADOW`
14. `14_user_team_mapping.png` — Quản trị danh tính User/Team ánh xạ từ OpenMetadata
15. `15_governance_policy.png` — Quản trị chính sách, bảo trì & Outbox/DLQ
16. `16_audit_timeline.png` — Nhật ký kiểm toán (Audit Timeline) theo phạm vi quyền
17. `17_manager_overview.png` — Chế độ Business Manager (chỉ xem tổng quan, ẩn nút kỹ thuật)
18. `18_dark_mode.png` — Chế độ nền tối (Dark Mode) nhất quán qua Design Tokens
