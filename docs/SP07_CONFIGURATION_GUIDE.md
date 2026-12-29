# SP-07 — Hướng Dẫn Trung Tâm Cấu Hình Hệ Thống (Configuration Center Guide)

**Vị trí trên giao diện:** Nhóm điều hướng thứ 6 — **Quản trị hệ thống** (`#/governance`), quản trị tập trung bởi `ConfigCenterView` (`datamind_deploy/static/spm05/config_center_view.js`) và lưu bền vững trong SQLite/PostgreSQL qua `SP07ConfigCenterStore` (`datamind_deploy/sp07_config_and_scheduler.py`).

---

## 1. Quy Tắc An Toàn Chung Cho Mọi Cấu Hình

1. **Phân quyền backend bắt buộc:** Chỉ vai trò có quyền `manage_governance` (`Administrator`) được ghi thay đổi cấu hình hoặc Rollback; `Manager` và các vai trò chỉ xem nhận `403 Forbidden` khi gọi API ghi.
2. **Cấm lưu mật khẩu/token dạng rõ (R-24):** Hàm `reject_plaintext_secrets()` chặn cứng mọi trường `password`, `secret`, `token`, `api_key`, `jwt` nếu không kết thúc bằng `_env`. Ngoại lệ duy nhất là trường `password` của kết nối CSDL: hệ thống mã hóa ngay khi nhận và chỉ lưu bản mã (DEC-63, `docs/SP22_THAO_TAC_VA_AI_GHI.md`). Các bí mật khác chỉ lưu **tên biến môi trường** (ví dụ `OM_JWT_TOKEN`).
3. **Không tạo tài khoản cục bộ trùng OpenMetadata:** Mục `iam_mapping` khóa cứng `allow_local_user_creation=False` và `default_deny=True`.
4. **Kiểm tra hợp lệ (Validation), xác nhận thao tác (R-13) & Rollback:** Mọi cập nhật đều kiểm tra khoảng hợp lệ trước khi ghi, lưu snapshot trước/sau vào `sp07_config_history` và cho phép khôi phục 1 chạm kèm kiểm toán. Hộp xác nhận chỉ dùng cho xóa, tắt, bật chính thức, khôi phục, phê duyệt và bật gửi thông báo thật (RULE-02, RULE-03).

---

## 2. Bản Đồ 12 Phân Hệ Quản Trị Trong Configuration Center

| # | Phân hệ yêu cầu | Tab trên giao diện | Endpoint API |
|---|---|---|---|
| 1 | **OpenMetadata Connection** | `1. OpenMetadata & OIDC` | `POST /api/v2/config/sections/openmetadata_connection`, `POST /api/v2/config/openmetadata/test`, `POST /api/v2/openmetadata/sync` |
| 2 | **Database Connections (7 Dialect)** | `2. Kết nối CSDL (7 Dialect)` | `POST /api/v2/config/databases`, `POST /api/v2/config/databases/<id>/test`, `POST /api/v2/config/databases/<id>/discover` |
| 3 | **User, Team, Role, Permission Mapping** | `3. User, Team & Quyền` | `GET /api/v2/governance`, `POST /api/v2/config/sections/iam_mapping` |
| 4 | **Domain, Asset, Owner** | `4. Domain, Tài sản & Owner` | `GET /api/v2/config/center` (bản sao chỉ đọc từ OpenMetadata — R-27) |
| 5 | **Monitor Template (32 mẫu / 16 DQ)** | `5. Detector, Tier & SLA` + nút sang `Cấu hình giám sát` | `GET /api/v2/monitors` |
| 6 | **Detector Parameters** | `5. Detector, Tier & SLA` | `POST /api/v2/config/sections/detector_parameters` |
| 7 | **Tier & SLA** | `5. Detector, Tier & SLA` | `POST /api/v2/config/sections/tier_sla` |
| 8 | **Scheduler & Maintenance Window** | `6. Scheduler & Bảo trì` | `POST /api/v2/config/sections/scheduler_and_maintenance`, `GET /api/v2/scheduler/status`, `POST /api/v2/scheduler/run` |
| 9 | **Notification & Escalation** | `7. Thông báo & AI Gateway` | `POST /api/v2/config/sections/notification_escalation`, `POST /api/v2/outbox/<id>/replay` |
| 10 | **AI Gateway** | `7. Thông báo & AI Gateway` | `POST /api/v2/config/sections/ai_gateway`, `POST /api/v2/config/ai-gateway/test` |
| 11 | **Audit Log** | `8. Audit & Rollback cấu hình` | `GET /api/v2/governance` (lọc theo phạm vi quyền) |
| 12 | **Configuration History & Rollback** | `8. Audit & Rollback cấu hình` | `POST /api/v2/config/history/<id>/rollback` |

---

## 3. Trạng Thái 7 Dialect CSDL Trong SP-07

| Dialect (`db_type`) | Trạng thái cục bộ | Khả năng kiểm chứng |
|---|---|---|
| `sqlite` | **`VERIFIED_LOCAL`** | Kết nối chỉ đọc thực (`mode=ro`, `PRAGMA query_only=1`, timeout, `fetchmany`), khám phá schema/bảng thực, thu thập metric & đo lại thực |
| `duckdb`, `postgresql`, `mysql_singlestore`, `sqlserver`, `oracle`, `clickhouse` | **`UNVERIFIED`** | Đầy đủ cấu hình, kiểm tra R-24, sinh SQL push-down chỉ đọc theo dialect qua `dq_ew/db_adapters.py`; chưa cài driver/máy chủ CSDL cục bộ nên `test`/`discover` trả rõ nhãn `UNVERIFIED` |
