# SP-M05 — Hành Trình Người Dùng & Service Blueprint (User Journeys)

## 1. User Journey Xuyên Suốt Xử Lý Sự Cố P1 (Mermaid)

```mermaid
flowchart LR
    S1["1. Chọn danh tính Engineer<br/>(1 click)"] --> S2["2. Công việc của tôi<br/>Thấy P1 trên đầu (<=2 thao tác)"]
    S2 --> S3["3. Tiếp nhận P1<br/>(claim, ghi Audit)"]
    S3 --> S4["4. Mở AI Advisor<br/>(1 click từ Hồ sơ sự cố)"]
    S4 --> S5["5. Tạo kế hoạch & gửi duyệt<br/>(PROPOSED -> PENDING_APPROVAL)"]
    S5 --> S6["6. Đổi sang Data Owner<br/>Phê duyệt đúng thẩm quyền (APPROVED)"]
    S6 --> S7["7. Chạy thử Dry-Run & Đo lại<br/>(SIMULATED -> REMEASURE PASS)"]
    S7 --> S8["8. Xác nhận phục hồi Downstream<br/>& Đóng thủ công (RESOLVED + Audit)"]
```

## 2. Service Blueprint (Frontstage vs Backstage vs Storage)

```mermaid
flowchart TB
    subgraph FRONT["Frontstage (Giao diện trình duyệt — Tiếng Việt)"]
        F1["Người dùng chọn vai trò / Bấm hành động"]
        F2["Hiển thị trạng thái tách bạch, toast & bằng chứng"]
    end
    subgraph BACK["Backstage (om_workspace_server + om_spm05_service)"]
        B1["Xác thực session_id + RBAC Backend (401/403)"]
        B2["Kiểm tra version (409 Conflict) + Idempotency"]
        B3["Thực thi dq_ew.Engine / EnterpriseLineage / Local AI / Outbox"]
    end
    subgraph STORE["Persistence & Audit (SQLite)"]
        D1[("Bảng sự cố, kế hoạch HITL, monitor, audit log, outbox")]
    end
    F1 --> B1 --> B2 --> B3 --> D1 --> F2
```

---

## 3. Danh Mục 30 Hành Trình Kiểm Thử Bắt Buộc (`J01..J30`)

| ID | Vai trò | Kịch bản kiểm chứng | Điều kiện đạt |
|---|---|---|---|
| **J01** | Data Engineer | Chọn danh tính Engineer & xem công việc cá nhân | Hiện đúng việc trong phạm vi, `<= 2` thao tác tới P1 |
| **J02** | Data Engineer | Tiếp nhận sự cố P1 | Trạng thái chuyển sang `Đã tiếp nhận`, ghi Audit |
| **J03** | Data Engineer | Điều tra tình huống batch 126 triệu dòng trễ SLA | Thấy ETA, tiến độ, bằng chứng `ENGINE_GENERATED` |
| **J04** | Data Engineer | Điều tra mất dữ liệu tỉnh Lào Cai | Thấy cảnh báo phân đoạn `LAO_CAI` dù tổng bình thường |
| **J05** | Data Engineer | Điều tra tỷ lệ NULL tăng lên 7,3% | Thấy bằng chứng gốc `7.3%`, biểu đồ SVG & ngưỡng |
| **J06** | Data Engineer | Xem bảng nguồn ảnh hưởng nhiều dashboard | Tab Lineage hiện rõ danh sách báo cáo & dashboard downstream |
| **J07** | Data Engineer | Giao việc cho người khác cùng team | Thành công 200, cập nhật assignee & Audit |
| **J08** | Platform Ops | Chuyển giao giữa 2 team có quyền | Thành công 200, kiểm tra quyền người nhận ở backend |
| **J09** | Data Engineer | Yêu cầu AI phân tích từ trang sự cố (1 click) | Trả đủ 11 mục có evidence ID, gắn nhãn cục bộ, không % ảo |
| **J10** | Data Engineer | Mô phỏng AI không khả dụng -> fallback bằng chứng | Hiện banner fallback, vẫn xem được facts & bước kiểm tra |
| **J11** | Data Engineer | Tạo phương án xử lý (`DRAFT` -> `PROPOSED`) | Lưu bền vững SQLite với rollback plan & phạm vi |
| **J12** | Data Engineer | Gửi yêu cầu phê duyệt (`PENDING_APPROVAL`) | Chặn Engineer tự phê duyệt khi tách người lập/duyệt (403) |
| **J13** | Data Owner | Từ chối phương án kèm lý do bắt buộc | Thiếu lý do -> 400; có lý do -> `REJECTED` + Audit |
| **J14** | Data Owner | Phê duyệt đúng quyền (`APPROVED`) + Dry-Run (`SIMULATED`) | Chỉ chạy mô phỏng, không sửa dữ liệu nguồn |
| **J15** | Data Engineer | Đo lại nhưng nguồn dữ liệu vẫn lỗi (`FAIL`) | Trạng thái phục hồi vẫn `FAILED`, chặn đóng (400) |
| **J16** | Data Engineer | Đo lại thành công (`PASS`), xác minh downstream & đóng sự cố | Đóng thành công `Resolved` + đồng bộ EW + Audit |
| **J17** | Data Steward | Tạo monitor mới qua Wizard 6 bước từ 32 mẫu | Lưu `SHADOW` mặc định (không auto-activate Production) |
| **J18** | Data Steward | Cấu hình thiếu metric bắt buộc ở Bước 5 Dry-Run | Trả phản hồi lỗi rõ ràng tên metric bị thiếu |
| **J19** | Manager | Xem báo cáo tổng hợp & thử sửa cấu hình | Xem OK 200; mọi POST cấu hình bị backend từ chối 403 |
| **J20** | Administrator | Kiểm tra Audit log, User/Team mapping & trạng thái đồng bộ | Thấy đủ audit, outbox, DLQ, nguồn quản trị OM vs EW |
| **J21** | Unauthorized User | Mở trực tiếp sự cố ngoài phạm vi | Backend trả HTTP `403`, không rò thông tin |
| **J22** | Any User | Đổi danh tính demo & kiểm tra xóa sạch cache UI | Không còn chi tiết sự cố của user trước |
| **J23** | 2 Concurrent Users | Hai người cập nhật cùng sự cố với version cũ | Người thứ hai nhận HTTP `409 Conflict` kèm thông báo rõ |
| **J24** | Data Engineer | Refresh trình duyệt trên URL sự cố / bộ lọc | Khôi phục đúng màn hình & trạng thái từ URL/backend |
| **J25** | Ops / Admin | Restart local server SQLite trên đĩa | Giữ nguyên sự cố đã đóng, kế hoạch đã duyệt, monitor & audit |
| **J26** | Steward / Ops | Kiểm tra ô dữ liệu thiếu / `NOT_EVALUATED` trên Grid | Không bao giờ tô màu xanh `PASS`, có ký hiệu & chữ riêng |
| **J27** | Platform Ops | Notification gửi thất bại / chưa xác nhận | Không hiển thị là "Đã gửi thành công", hiện rõ `RETRY`/`FAILED`/`DLQ` |
| **J28** | Platform Ops | Asset không có owner (`aux_telecom_t10`) | Đưa vào hàng chờ `Thiếu owner` / team escalation |
| **J29** | Data Steward | Monitor ở chế độ `SHADOW` phát hiện bất thường | Không sinh notification vận hành |
| **J30** | Data Engineer | Sự cố gốc đã phục hồi nhưng downstream còn lỗi | Chặn đóng tự động downstream; yêu cầu xác minh từng downstream |
