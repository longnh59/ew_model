# SP-11 — Checklist Thông Tin Hạ Tầng Chủ Dự Án Cần Cung Cấp Để Triển Khai DEV

> **Mục đích:** Gom toàn bộ đầu vào hạ tầng, bảo mật và quyết định nghiệp vụ còn thiếu để đội triển khai có thể cài đặt trên máy chủ DEV Linux và đóng toàn bộ trạng thái `UNVERIFIED` trước Pilot.  
> **Lưu ý bảo mật:** Không gửi mật khẩu/token trực tiếp qua chat hoặc file git — cung cấp qua hệ thống quản lý bí mật (Vault / K8s Secret / biến môi trường máy chủ).

---

## 1. Hạ tầng máy chủ Linux DEV
- [ ] **Địa chỉ host / IP nội bộ & hệ điều hành:** Ubuntu 22.04/24.04 hoặc RHEL 8/9, kiến trúc `x86_64`/`arm64`.
- [ ] **Chế độ triển khai ưu tiên:** Docker Compose (`deploy/docker/`) hay Linux systemd (`deploy/systemd/`).
- [ ] **Tài nguyên cấp phát:** tối thiểu `4 vCPU / 8 GB RAM / 50 GB SSD` cho Pilot (~100 bảng); múi giờ `Asia/Ho_Chi_Minh`.
- [ ] **Tên miền nội bộ & chứng chỉ TLS:** URL truy cập web (`https://ew-dq-dev...`), chứng chỉ CA nội bộ (nếu self-signed).
- [ ] **Cổng mạng & Firewall:** mở luồng từ máy chủ EW tới: PostgreSQL 16 (`5432`), OpenMetadata (`8585`/`443`), IdP/OIDC (`443`), các CSDL nguồn chỉ đọc, và kênh thông báo nội bộ (nếu bật).

## 2. Cơ sở dữ liệu vận hành PostgreSQL 16 (Đóng `UNVERIFIED_ON_LIVE_PG`)
- [ ] **Host, Port, Database name:** VD `pg16-dev.datamind.internal:5432/dq_ew` (và 1 DB test riêng `dq_ew_test` cho `EW_PG16_TEST_DSN`).
- [ ] **Tài khoản ứng dụng:** quyền tạo/cập nhật schema `ops`, `config`, `metrics` và chạy `001..004_up.sql` (cấp mật khẩu qua Vault/Secret).
- [ ] **Chính sách TLS (`sslmode=require`/`verify-full`)** và quyền chạy `pg_dump` / đường dẫn lưu backup `/var/backups/ew_model`.

## 3. Tích hợp OpenMetadata DEV & OIDC (Đóng `UNVERIFIED_ON_LIVE_OM`)
- [ ] **OpenMetadata Base URL & phiên bản thực tế:** VD `https://om-dev.datamind.internal:8585` (xác nhận thuộc `1.4.x–1.6.x`).
- [ ] **OpenMetadata Bot Account & JWT Token reference (`OM_BOT_TOKEN`):** quyền đọc Users, Teams, Roles, Domains, Tables, Columns, Pipelines, Dashboards, Lineage (và quyền ghi TestCase/Task nếu bật ghi ngược).
- [ ] **Thông tin OIDC / SSO:** `OM_OIDC_ISSUER`, `OM_OIDC_AUDIENCE`, `OM_OIDC_JWKS_URI` (và cấu hình OAuth2-Proxy/Envoy nếu xác thực RS256 ở tầng proxy).
- [ ] **Ma trận ánh xạ Role OpenMetadata → EW (`Q-26`):** xác nhận chính thức vai trò nào được kích hoạt monitor `ACTIVE`, phê duyệt HITL, replay DLQ và đóng sự cố.

## 4. Kết nối CSDL nguồn chỉ đọc cho Pilot (1–2 Dialect đầu tiên)
- [ ] **Danh sách 10–30 bảng Pilot (Tier 1 & Tier 2)** kèm Domain, Owner trên OpenMetadata, cột phân vùng (`partition_col`) và cột thời gian cập nhật (`watermark_col`).
- [ ] **Tài khoản READ-ONLY (`SELECT` trên bảng Pilot / metadata)** cho từng dialect mục tiêu (SingleStore / PostgreSQL / Oracle / ClickHouse / SQL Server / Trino) — tuyệt đối không cấp quyền `INSERT/UPDATE/DELETE/DDL`.
- [ ] **Giới hạn tải nguồn cho phép (`UC-17`):** `max_concurrency` và `query_timeout_s` tối đa trên mỗi cụm CSDL nguồn.

## 5. Kênh thông báo & AI Gateway nội bộ
- [ ] **Chính sách gửi thông báo (`Q-58`):** giữ `EW_NOTIFICATION_DRY_RUN=true` trong 2 tuần SHADOW đầu hay bật kênh DEV sandbox (Webhook / SMTP / Kafka topic nào)?
- [ ] **AI Gateway nội bộ (tùy chọn):** `DQ_AI_GATEWAY_URL`, danh sách `allowed_hosts`, tên biến `DQ_AI_GATEWAY_TOKEN` (chỉ nhận dữ liệu tổng hợp không PII; nếu chưa có sẽ chạy `LOCAL_EVIDENCE_FALLBACK`).

## 6. Phê duyệt các quyết định nghiệp vụ mở (Trước khi bật `ACTIVE` / Production)
- [ ] **`Q-26`:** Ma trận phân quyền chính thức theo Role OpenMetadata.
- [ ] **`Q-58`:** Khung giờ gửi, kênh chính/dự phòng và định dạng digest ngày/tuần.
- [ ] **`Q-59`:** Xác nhận tiếp tục đóng thủ công 100% hay cho phép đóng tự động với Tier thấp.
- [ ] **Chính sách ưu tiên `F-85`:** Phê duyệt hoặc từ chối đề xuất Shadow (`Tier 2 FAIL -> P2`, `Batch SLA Tier 3-4 -> min P2`).
- [ ] **Chính sách phục hồi `F-88 / F-91`:** Chốt thời hạn hiệu lực bằng chứng đo lại (`recovery_evidence_ttl_minutes`) và số kỳ ổn định liên tiếp (`recovery_required_stable_periods`) theo Tier.
