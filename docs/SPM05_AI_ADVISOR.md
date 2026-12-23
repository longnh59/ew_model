# SP-M05 — Trợ Lý AI Dựa Trên Bằng Chứng & Phê Duyệt Human-in-the-Loop (AI Advisor)

- **Vai trò:** Agent 6 — AI Product Engineer & Responsible AI Architect
- **Mã nguồn:** `datamind_deploy/om_spm05_service.py` (`diagnose_with_ai`, `create_action_plan`, `transition_action_plan`, `submit_ai_feedback`), `datamind_deploy/static/spm05/ai_advisor_view.js`.

---

## 1. Nguyên Tắc Responsible AI & Guardrail Đã Thực Thi

- **Nhãn minh bạch offline:** Luôn hiển thị `"Trợ lý cục bộ — đang sử dụng dữ liệu mô phỏng (chỉ đọc, không gọi LLM bên ngoài)"`. Khi mô phỏng AI không khả dụng (`simulate_unavailable=True` hoặc kịch bản `INC-013`), chuyển mượt sang chế độ `"AI provider cục bộ không khả dụng — đã chuyển sang chế độ phân tích bằng chứng & quy tắc"`.
- **Cấu trúc phản hồi đủ 11 mục:** Tóm tắt, Đã xác nhận bằng dữ liệu (có `evidence_id` bấm xem được), Nguyên nhân khả dĩ, Bằng chứng hỗ trợ, Thông tin còn thiếu, Phạm vi ảnh hưởng, Các bước kiểm tra, Phương án xử lý, Rủi ro, Điều kiện xác nhận phục hồi, Hành động cần phê duyệt.
- **Không bịa % độ tin cậy:** Ghi rõ chưa có mô hình hiệu chuẩn xác suất nên không sinh phần trăm confidence ảo.
- **Chặn tuyệt đối rủi ro:** Quét PII/secret qua `om_ai_advisor.scan_for_sensitive_data()`; từ chối SQL thay đổi dữ liệu nguồn (`DROP/DELETE/TRUNCATE/UPDATE/ALTER`); AI không bao giờ trực tiếp đổi `incident_status`.

## 2. Vòng Đời Kế Hoạch Xử Lý 8 Trạng Thái & Tách Người Lập / Duyệt

`DRAFT -> PROPOSED -> PENDING_APPROVAL -> APPROVED / REJECTED -> SIMULATED (Dry-Run Only) -> VERIFIED / CANCELLED`.
- Backend cưỡng chế chính sách tách người lập & người duyệt (`proposer_id == approver_id` -> HTTP `403`), kể cả với vai trò `Administrator`.
- Từ chối kế hoạch bắt buộc ghi lý do (`HTTP 400` nếu rỗng).
- Bước thực thi trong SP-M05 luôn chỉ là mô phỏng `DRY_RUN_SIMULATION_ONLY` (`source_mutated=false`).
