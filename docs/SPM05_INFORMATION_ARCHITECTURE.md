# SP-M05 — Kiến Trúc Thông Tin & Đặc Tả Màn Hình (Information Architecture)

## 1. Product Sitemap (6 Nhóm Điều Hướng Chính, Tối Đa 2 Cấp)

```mermaid
flowchart LR
    HOME["SP-M05 Operator Workspace<br/>(Sidebar trái 232px + Topbar 60px)"]

    HOME --> N1["1. Công việc của tôi"]
    N1 --> N1A["Tổng quan & Danh sách ưu tiên"]
    N1 --> N1B["Chờ tôi phê duyệt / Theo dõi / Gần đây"]

    HOME --> N2["2. Sức khỏe dữ liệu"]
    N2 --> N2A["Tổng quan Domain / Data Product / Bảng / Pipeline"]
    N2 --> N2B["Status Grid 9 trạng thái & Chi tiết Asset"]

    HOME --> N3["3. Trung tâm sự cố"]
    N3 --> N3A["Danh sách sự cố (Gốc / Con / Quá hạn / Chờ phục hồi / Đã đóng)"]
    N3 --> N3B["Hồ sơ chi tiết sự cố (5 Tab + Drawer AI)"]

    HOME --> N4["4. Trợ lý AI"]
    N4 --> N4A["Điều tra & Lịch sử chẩn đoán"]
    N4 --> N4B["Kế hoạch xử lý & Hàng đợi phê duyệt"]

    HOME --> N5["5. Cấu hình giám sát"]
    N5 --> N5A["Danh sách Monitor (Active/Shadow) & 32 mẫu cảnh báo"]
    N5 --> N5B["Monitor Wizard 6 bước / Contract / Reconciliation / Bảo trì"]

    HOME --> N6["6. Quản trị vận hành"]
    N6 --> N6A["User, Team, Role, Ownership & Asset thiếu owner"]
    N6 --> N6B["Tier, SLA, Thông báo, Đồng bộ, Audit & Tình trạng hệ thống"]
```

---

## 2. Đặc Tả Chi Tiết Từng Màn Hình (10 Thuộc Tính Bắt Buộc)

| Màn hình | Đối tượng chính | Mục tiêu | Dữ liệu đầu vào | Hành động chính | Hành động phụ | Quyền cần thiết | Trạng thái rỗng | Trạng thái lỗi | Trạng thái thành công | Chuyển tiếp |
|---|---|---|---|---|---|---|---|---|---|---|
| **1. Công việc của tôi** | Engineer, Steward, Owner, Ops | Nhìn thấy ngay việc cần làm trong `<= 2` thao tác | `/api/v2/my-workspace` (4 KPI, danh sách ưu tiên P1 -> quá hạn -> SLA) | Mở sự cố, Tiếp nhận ngay, Mở mục chờ duyệt | Lọc Cá nhân/Team, Tìm kiếm, Saved view, Phân trang | `view_workspace` (mọi role trừ user không quyền) | "Hiện không có công việc tồn đọng trong phạm vi của bạn" | Banner lỗi kèm nút thử lại, giữ ngữ cảnh | Cập nhật danh sách & toast xác nhận | -> Hồ sơ sự cố / Hàng đợi phê duyệt |
| **2. Sức khỏe dữ liệu** | Steward, Owner, Manager, Ops, Engineer | Drill-down Enterprise -> Domain -> Data Product -> DB -> Table -> Column -> Monitor -> Incident | `/api/v2/data-health` + `/api/v2/data-health/grid` | Chuyển chế độ (Overview/Domain/Asset/Grid/Dimension/Trend/Lineage), bấm ô Grid mở drawer | Lọc theo domain, tier, 16 DQ dimension | `view_data_health` (lọc theo domain scope) | "Không có tài sản khớp bộ lọc" | Trạng thái lỗi mạng có retry | Mở drawer bằng chứng ô Grid hoặc trang Chi tiết Asset | -> Chi tiết Asset / Hồ sơ sự cố |
| **2B. Chi tiết Asset** | Engineer, Steward, Owner | Xem owner, tier, 90 ngày chất lượng, upstream/downstream/dashboard & monitor | `/api/v2/assets/:id` | Mở sự cố đang mở, Tạo monitor mới cho asset này | Xem liên kết OpenMetadata (mô phỏng), xem lịch sử sự cố | `view_asset` (domain scope) | "Tài sản chưa có sự cố nào" | 403 nếu ngoài domain hoặc 404 | Hiển thị biểu đồ SVG 90 ngày + lineage | -> Hồ sơ sự cố / Monitor Wizard |
| **3. Trung tâm sự cố** | Ops, Engineer, Steward, Owner | Quản trị toàn bộ sự cố theo phạm vi quyền (Gốc, Con, Quá hạn, Chờ phục hồi, Đã đóng) | `/api/v2/incidents` | Lọc nhanh theo nhóm trạng thái, mở chi tiết sự cố | Tìm kiếm, phân trang, sắp xếp theo SLA | `view_incidents` | "Không tìm thấy sự cố phù hợp" | Thông báo lỗi rõ mã HTTP | Mở Hồ sơ sự cố | -> Hồ sơ chi tiết sự cố |
| **3B. Hồ sơ sự cố (5 Tab + Drawer AI)** | Engineer, Ops, Steward, Owner | Trả lời ngay 5 câu hỏi vận hành và hoàn tất trọn vòng đời trên 1 màn hình | `/api/v2/incidents/:id` | Tiếp nhận, Giao việc, Phân tích AI (1 click), Đề xuất phương án, Đo lại, Đóng sự cố | Xem 5 tab (Tổng quan, Bằng chứng, Lineage, AI & Phương án, Lịch sử), chuyển trạng thái nguồn giả lập | `claim`, `assign`, `diagnose`, `propose_plan`, `approve_plan`, `remeasure`, `close` (kiểm tra từng action tại backend) | "Chưa có bằng chứng đo lại" / "Chưa có kế hoạch xử lý" | 409 Conflict khi 2 người sửa đồng thời; 400 nếu đóng thiếu bằng chứng; 403 ngoài phạm vi | Cập nhật trạng thái tách bạch (Incident / Assignment / Approval / Notification / Recovery / Sync) + ghi Audit | -> Quay lại danh sách (giữ nguyên bộ lọc) |
| **4. Trợ lý AI** | Engineer, Steward, Owner | Điều tra tập trung, xem lịch sử chẩn đoán, lập & phê duyệt kế hoạch HITL | `/api/v2/ai/hub` + `/api/v2/plans` | Chạy chẩn đoán (có nút mô phỏng mất AI), gửi phê duyệt, Phê duyệt / Từ chối / Chạy thử Dry-Run | Gửi phản hồi chất lượng AI (Hữu ích / Cần cải thiện) | `use_ai_advisor`, `propose_plan`, `approve_plan` | "Chưa có phiên chẩn đoán AI nào" | Banner "AI cục bộ không khả dụng — chuyển sang chế độ bằng chứng & rule" | Ghi kế hoạch mới, lưu quyết định duyệt & phản hồi | -> Hồ sơ sự cố tương ứng |
| **5. Cấu hình giám sát & Wizard 6 bước** | Steward, Engineer, Admin | Tạo monitor từ 32 mẫu / 16 DQ không cần viết mã; quản lý Shadow/Active/Rollback | `/api/v2/monitors`, `/api/v2/catalog/templates` | Chạy Wizard 6 bước (Tài sản -> Mục tiêu -> Mẫu -> Cấu hình -> Kiểm tra thử -> Xác nhận) | Clone, Pause, Resume, Shadow, Xem lịch sử phiên bản & Rollback, Xem Contract/Reconciliation/Bảo trì | `configure_monitor` (Manager bị chặn 403) | "Chưa có monitor tùy chỉnh nào" | Inline validation báo rõ metric còn thiếu ở Bước 5 | Lưu Draft / Shadow / Chờ duyệt kèm mã phiên bản | -> Sức khỏe dữ liệu / Chi tiết Asset |
| **6. Quản trị vận hành** | Admin, Ops, Manager (chỉ đọc) | Theo dõi User/Team/Role từ OpenMetadata, Ownership, Tier, SLA, Thông báo, Đồng bộ & Audit | `/api/v2/governance/*`, `/api/v2/audit` | Xem User/Team/Role mapping, xử lý Asset thiếu owner, xem Audit, xem Sync/Outbox/DLQ, Reset Demo | Xem Pending Q decisions, Maintenance calendar, Approved exceptions | `view_governance` (ghi chính sách yêu cầu `manage_governance`) | "Không có bản ghi audit nào khớp bộ lọc" | 403 khi role không đủ quyền chỉnh sửa | Hiển thị rõ nguồn quản lý từng trường (OpenMetadata vs EW Policy) | -> Chi tiết Asset / Sự cố |
