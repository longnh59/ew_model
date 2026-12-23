# SP-11 — Đặc Tả Trình Hướng Dẫn Cấu Hình Ban Đầu 10 Bước & Hiển Thị Vận Hành (Agent 7)

> **Backend:** `datamind_deploy/om_spm05_service.py` (`get_setup_wizard_state`, `execute_setup_wizard_step`), `datamind_deploy/om_workspace_server.py` (`GET /api/v2/setup-wizard`, `POST /api/v2/setup-wizard/step/<1..10>`)  
> **Frontend (tích hợp trực tiếp vào ứng dụng sẵn có, không tạo app độc lập):** `datamind_deploy/static/spm05/config_center_view.js`, `datamind_deploy/static/spm05/incident_view.js`

---

## 1. Luồng cấu hình ban đầu 10 bước gắn Backend thật

| Bước | Mã bước | Tên bước trên giao diện | Thành phần backend được gọi thật | Xác thực đầu vào & Thử lại |
|---:|---|---|---|---|
| 1 | `om_connection` | Kết nối OpenMetadata | `sp11_om_preflight.run_om_preflight(...)` | Chặn token trần (`R-24`), kiểm tra URL & tương thích phiên bản -> HTTP 400 nếu sai, cho phép Thử lại |
| 2 | `iam_sync` | Đồng bộ người dùng và phân quyền | `self.iam` (`users_by_id`, `teams_by_id`, `OM_TO_EW_ROLE_MAP`) | Xác nhận có danh sách user/team đồng bộ, giữ mở `Q-26` |
| 3 | `source_db` | Kết nối CSDL nguồn | `config_store.list_connections()` & `connector.test_connection()` | Kiểm tra tối thiểu 1 kết nối chỉ đọc hợp lệ (hỗ trợ 7 dialect) |
| 4 | `domain_tables` | Chọn Domain và bảng | `self.fixture["assets"]` / catalog tài sản | Xác nhận domain tồn tại và có bảng thuộc phạm vi |
| 5 | `monitor_template` | Chọn monitor template | `self.catalog_doc["templates"]` (32 mẫu / 16 nhóm DQ) | Kiểm tra mã `alert_code` tồn tại trong danh mục |
| 6 | `sla_config` | Cấu hình SLA | `config_store.update_section("tier_sla", ...)` | Ràng buộc `5..1440` phút (Tier 1), `5..2880` phút (Tier 2), lưu lịch sử audit |
| 7 | `shadow_dry_run` | Chạy thử SHADOW | `scheduler.run_single_monitor(...)` | Thực thi chạy thử không phát cảnh báo ra ngoài |
| 8 | `alert_routing` | Kiểm tra cảnh báo và routing | `notification_escalation` & `outbox.summary_milestones()` | Hiển thị rõ trạng thái `DRY_RUN` (F-89: không coi là `DELIVERED`) |
| 9 | `owner_verification` | Kiểm tra người phụ trách | `reconcile_inactive_owners()` & `_resolve_owner_routing()` | Phát hiện owner nghỉ việc/thiếu owner và chuyển về hàng đợi đội |
| 10 | `activation_gate` | Đánh giá điều kiện kích hoạt | Tổng hợp bước 1..9 + `check_readiness()` + trạng thái PostgreSQL & `Q-26/Q-58/Q-59` | Chỉ cho phép cờ kích hoạt Production khi đủ `9/9`, PostgreSQL sẵn sàng & được phê duyệt |

Mọi thao tác bước đều lưu bền vững vào bảng `sp11_setup_wizard_state`, ghi nhật ký `spm05_audit`, có trạng thái loading (`Đang kiểm tra...`), hiển thị thông báo lỗi cụ thể và nút **Thử lại** khi thất bại.

---

## 2. Cải tiến hiển thị cho người vận hành (`incident_view.js`)
Trên cả **Trung tâm sự cố** và **Hồ sơ chi tiết sự cố**, người vận hành nhìn thấy trực tiếp:
1. **Sự cố mới vs Sự cố tăng mức độ:** Huy hiệu `Sự cố mới` hoặc `Tăng cấp P3 → P1` lấy từ `escalation_history` (F-90).
2. **Kỳ dữ liệu & Hạn SLA:** Hiển thị trực tiếp `observed_for` và `sla_deadline_at` / số phút còn lại hoặc quá hạn.
3. **Trạng thái gửi thông báo thực tế (F-89):** Phân tách tường minh `QUEUED`, `SENDING`, `RETRY_PENDING`, `ACCEPTED`, `DELIVERED`, `FAILED`, `DLQ`, `DRY_RUN`, `SUPPRESSED`.
4. **Bằng chứng phục hồi 7 trạng thái (F-91):** Hiển thị trực tiếp `recovery_verification.recovery_state` & `reason_code` (`RECOVERED`, `PARTIALLY_RECOVERED`, `STILL_FAILING`, `INSUFFICIENT_DATA`, `SOURCE_UNAVAILABLE`, `PENDING_STABILITY`, `DOWNSTREAM_UNRESOLVED`).
5. **Trạng thái downstream, Gợi ý AI & Phê duyệt HITL:** Hiển thị đồng bộ trên cùng hồ sơ sự cố (tuân thủ AGENTS.md `R-08..R-13`: `UI.esc()`, `data-*`, không có `onclick="..."` hay `style="..."` inline).
