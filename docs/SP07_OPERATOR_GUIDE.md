# SP-07 — Hướng Dẫn Vận Hành Hàng Ngày (Operator Guide)

**Ngôn ngữ giao diện:** Tiếng Việt mặc định · **Địa chỉ trải nghiệm cục bộ:** `http://127.0.0.1:8766/`

---

## 1. Cấu Trúc 6 Nhóm Điều Hướng Chính

1. **Công việc của tôi:** Hiển thị đúng sự cố được giao, sự cố P1 sắp/quá hạn SLA, kế hoạch chờ tôi phê duyệt (tách người đề xuất), không lẫn dữ liệu domain ngoài phạm vi.
2. **Sức khỏe dữ liệu:** Tổng quan theo Domain, Data Product, 16 nhóm DQ, lưới 9 trạng thái tách biệt (`PASS`, `WARN`, `FAIL`, `INSUFFICIENT_DATA`, `UNKNOWN`, `MAINTENANCE`, `SHADOW`, `NOT_EVALUATED`, `RECOVERED`) và drill-down tới chi tiết từng bảng.
3. **Trung tâm sự cố:** Toàn bộ sự cố trong phạm vi quyền, lọc theo sự cố gốc, quá hạn SLA, chờ xác minh phục hồi, đã đóng.
4. **Trợ lý AI:** Lịch sử chẩn đoán chỉ đọc, phương án đề xuất HITL chờ phê duyệt, phản hồi chất lượng AI. (AI đồng thời hiển thị ngay bên phải màn hình chi tiết sự cố).
5. **Cấu hình giám sát:** Danh sách monitor (nút **Chạy ngay**, **Sao chép**, **Tắt/Bật Shadow**, **Bật ACTIVE** cho Admin, **Rollback**), Wizard 6 bước kèm Backtest 30 ngày thực (F-73), và danh mục 32 mẫu cảnh báo chuẩn.
6. **Quản trị hệ thống:** Trung tâm cấu hình 12 phân hệ, kết nối OpenMetadata, 7 dialect CSDL chỉ đọc, Scheduler/Bảo trì, Outbox/DLQ replay, AI Gateway, Audit & Rollback cấu hình.

---

## 2. Năm Câu Hỏi Vận Hành Trực Diện Trên Hồ Sơ Sự Cố

Khi mở bất kỳ sự cố nào, khối **Tóm tắt nhanh 5 câu hỏi vận hành** trả lời ngay bằng ngôn ngữ nghiệp vụ (không hiển thị JSON thô):
1. **Đang có vấn đề gì?** Tên sự cố, mức ưu tiên (`P1`–`P3`), giá trị đo thực tế so với dải kỳ vọng.
2. **Ảnh hưởng đến đâu?** Số bảng/báo cáo/dashboard downstream chịu ảnh hưởng và Domain liên quan.
3. **Ai chịu trách nhiệm?** Người đang xử lý, chủ sở hữu OpenMetadata hoặc hàng đợi đội phụ trách (cảnh báo rõ khi thiếu owner / owner nghỉ việc).
4. **Cần làm gì tiếp theo?** Gợi ý bước hành động tiếp theo đúng theo trạng thái hiện tại (Nhận việc → Điều tra AI → Lập phương án HITL → Chờ duyệt → Đo lại → Xác nhận downstream → Đóng).
5. **Đã phục hồi chưa?** Trạng thái phục hồi thực tế từ phép đo lại độc lập (`NOT_STARTED`, `FAILED`, `PARTIAL_RECOVERY`, `INSUFFICIENT_DATA`, `REMEASURED_PASS`, `VERIFIED`).

---

## 3. Quy Trình Xử Lý Sự Cố Chuẩn (Không Bỏ Qua Bước An Toàn)

1. **Nhận sự cố:** Bấm **Nhận xử lý** (nếu người khác đã sửa trước, hệ thống báo xung đột HTTP `409 Conflict` để tải lại, không ghi đè dữ liệu).
2. **Điều tra với Trợ lý AI:** Bấm **Phân tích ngay** ở khung phải -> kiểm tra mục **2. Đã xác nhận bằng dữ liệu** (bấm mã `evidence_id` để đối chiếu) và **Truy vấn kiểm tra chỉ đọc** sinh đúng theo dialect CSDL (không bao giờ tự thực thi SQL ghi).
3. **Lập kế hoạch HITL & Phê duyệt tách người:** Kỹ sư tạo phương án kèm kế hoạch **Rollback** -> Data Owner đăng nhập phê duyệt (hệ thống chặn cứng `403` nếu người lập tự duyệt).
4. **Khắc phục nguồn & Đo lại độc lập:** Sau khi nguồn được sửa có kiểm soát, bấm **Đo lại ngay** -> Collector đọc lại trực tiếp nguồn mới và chạy lại `dq_ew.Engine`. Bằng chứng gốc được giữ **bất biến**; nếu nguồn mất kết nối trả `503`, thiếu mẫu trả `INSUFFICIENT_DATA` (không bao giờ tự trả `PASS`).
5. **Đóng thủ công có xác minh downstream (Q-59):** Chỉ khi phép đo lại đạt `PASS` và toàn bộ tài sản downstream đã được xác nhận phục hồi, người vận hành mới được đóng sự cố kèm ghi chú xác minh. Toàn bộ thao tác được ghi vào **Audit Timeline** bền vững sau khởi động lại.
