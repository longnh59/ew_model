# SP-12 — Danh mục Bàn giao Sang Giai đoạn Tích hợp DEV (DEV Handover Checklist)

Tài liệu này liệt kê đầy đủ các bước bắt buộc trước và trong khi triển khai nhánh `feat/sp12-complete-dq-runtime` lên máy chủ DEV thật.

---

## 1. Điều kiện Tiền đề Hạ tầng DEV (Phía Hạ tầng / Datamind cung cấp)

- [ ] Máy chủ Linux (Ubuntu 22.04+ hoặc RHEL 8/9), tối thiểu 4 vCPU, 8 GB RAM, 50 GB đĩa trống, đồng bộ NTP & múi giờ `Asia/Ho_Chi_Minh`.
- [ ] PostgreSQL 16 chuyên dụng cho Operational Store (tài khoản ứng dụng riêng, quyền DDL trên schema `ew_ops`, thiết lập sao lưu tự động).
- [ ] OpenMetadata Server (phiên bản tương thích đã khai báo trong `sp11_om_preflight.py`) kèm tài khoản Ingestion/Bot Token (`OM_BOT_TOKEN`).
- [ ] Nhà cung cấp OIDC (Keycloak / Azure AD / Okta) cấp `OIDC_ISSUER`, `OIDC_AUDIENCE`, `OIDC_JWKS_URL`.
- [ ] Tài khoản **CHỈ ĐỌC (`READ-ONLY`)** cho từng CSDL dữ liệu nguồn cần giám sát (PostgreSQL, SingleStore/MySQL, SQL Server, Oracle, ClickHouse, DuckDB) — lưu mật khẩu qua Secret Manager / biến môi trường (`*_ENV`), **không** lưu dạng rõ.
- [ ] Cài đặt đúng driver Python cho các dialect thực sự sử dụng trên DEV:
  - PostgreSQL: `psycopg[binary]` (bắt buộc cho Operational Store + nguồn PG)
  - DuckDB: `duckdb`
  - SingleStore/MySQL: `pymysql`
  - SQL Server: `pyodbc` + ODBC Driver 18
  - Oracle: `oracledb`
  - ClickHouse: `clickhouse-connect`

---

## 2. Trình tự Cài đặt & Xác minh Trên Máy chủ DEV

1. **Sao chép cấu hình môi trường:**
   ```bash
   cp deploy/config/.env.example /etc/ew_model/ew_model.env
   # Điền EW_PRODUCTION_MODE=true, EW_STORAGE_BACKEND=postgresql, EW_POSTGRES_DSN,
   # OM_BASE_URL, OM_BOT_TOKEN, OIDC_ISSUER, EW_STATE_DIR=/var/lib/ew_model
   ```
2. **Kiểm tra trước cài đặt (Preflight):**
   ```bash
   bash deploy/scripts/preflight.sh
   python3 datamind_deploy/sp11_om_preflight.py --mode dry-run
   ```
3. **Diễn tập cài đặt chế độ Dry-Run -> Apply:**
   ```bash
   bash deploy/scripts/install.sh --mode docker --dry-run
   bash deploy/scripts/install.sh --mode docker --apply
   ```
4. **Xác minh Migration UP & Readiness từng dịch vụ:**
   ```bash
   python3 datamind_deploy/sp12_migration_runner.py --dsn "$EW_POSTGRES_DSN" --migrations-dir deploy/migrations/up --action status
   python3 datamind_deploy/sp07_worker_cli.py --role scheduler --production-mode --readiness-check
   python3 datamind_deploy/sp07_worker_cli.py --role outbox-worker --production-mode --readiness-check
   ```
5. **Chạy kiểm thử tích hợp PostgreSQL 16 thật (Opt-In):**
   ```bash
   EW_PG16_TEST_DSN="$EW_POSTGRES_DSN" python3 -W default -m unittest \
     datamind_deploy.test_sp11_pg16_integration \
     datamind_deploy.test_sp12_multi_db_connector -v
   ```
6. **Chạy 10 bước Setup Wizard & tạo Monitor đầu tiên ở chế độ `SHADOW`:**
   - Kết nối OpenMetadata DEV -> đồng bộ User/Team/Domain/Asset/Lineage thật.
   - Cấu hình 1 kết nối nguồn READ-ONLY -> Test Connection -> Schema Discovery.
   - Tạo ít nhất 1 monitor ở chế độ `SHADOW` qua Wizard 10 bước -> chạy Dry-Run Backtest -> xác nhận chi phí truy vấn & không tạo tải bất thường trên nguồn.

---

## 3. Các Quyết định Nghiệp vụ Còn Mở (KHÔNG Tự Chốt Trong Mã Nguồn)

Các câu hỏi chính sách sau vẫn giữ nguyên trạng thái cấu hình hóa / chờ hội đồng nghiệp vụ phê duyệt trước khi bật `ACTIVE` trên Production:

- **Q-26:** Quy tắc ánh xạ vai trò & phân quyền cuối cùng giữa OpenMetadata Role và EW Action Matrix.
- **Q-58:** Chính sách ngưỡng SLA chuyển cấp chính thức theo từng Tier nghiệp vụ.
- **Q-59:** Cho phép hay cấm tự động đóng sự cố sau phục hồi (hiện giữ nguyên **CHỈ ĐÓNG THỦ CÔNG** theo chính sách an toàn mặc định).
- **Evidence TTL:** Thời hạn hiệu lực bằng chứng đo lại (`evidence_ttl_minutes`, hiện cấu hình được, không hardcode).
- **F-85 Priority Policy:** Quy tắc phân cấp ưu tiên chi tiết giữa P1/P2 cho từng nhóm DQ.
