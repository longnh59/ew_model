# SP-14 — Vận hành DEV trên PostgreSQL 16

Bản nền main a4fe20c. Dùng stack này cho DEV tách biệt. Không dùng volume hoặc DSN của production. Chỉ web được publish trên loopback. PostgreSQL không mở cổng ra ngoài mạng Compose.

## Chuẩn bị

Cần Docker Compose v2, endpoint OpenMetadata được cấp quyền đọc và proxy xác thực do đơn vị vận hành quản lý. Proxy phải xác thực người dùng, loại bỏ Authorization do client tự khai và chuyển Bearer JWT đúng issuer, audience và chữ ký HS256 cho EW. Chưa có màn hình đăng nhập IdP gốc hoặc trình xác minh JWKS bất đối xứng trong gói này.

Đặt tệp cấu hình ngoài checkout với mode 0600, ví dụ /etc/ew/dev.env. Các trường bắt buộc gồm EW_PG_PASSWORD, OM_BASE_URL (HTTPS), OM_BOT_TOKEN, DQ_OIDC_ISSUER, DQ_OIDC_AUDIENCE, DQ_OIDC_HS256_SECRET, DQ_PII_SALT và EW_AI_VAULT_MASTER_KEY (khóa ngẫu nhiên 32 byte dạng hex, giữ ổn định và sao lưu bảo mật). Cổng dùng chung tùy chọn đọc DQ_AI_GATEWAY_URL, DQ_AI_GATEWAY_ALLOWED_HOSTS, DQ_AI_GATEWAY_TOKEN ở lần khởi tạo. Các API key cá nhân nhập trong giao diện và lưu qua vault. Không đưa tệp env, token hay bản xuất cấu hình có giá trị thật vào Git hoặc báo cáo.

## Khởi chạy từ thư mục gốc

```bash
docker compose --env-file /etc/ew/dev.env -f deploy/docker/compose.dev.yml config --quiet
export EW_GIT_SHA="$(git rev-parse HEAD)" EW_GIT_BRANCH="$(git rev-parse --abbrev-ref HEAD)"
docker compose --env-file /etc/ew/dev.env -f deploy/docker/compose.dev.yml up -d --build
docker compose --env-file /etc/ew/dev.env -f deploy/docker/compose.dev.yml ps
curl -fsS http://127.0.0.1:8766/readyz
```

Web tạo bảng runtime ở schema public trong DB ewdev. Các migration 001–004 tại schema ops chạy khi PostgreSQL khởi tạo volume mới. Hai schema hiện có cấu trúc khác nhau. Không trỏ search_path runtime sang ops, không tự động chuyển dữ liệu giữa hai schema. Role khởi tạo Compose là tài khoản quản trị của PostgreSQL trong môi trường DEV. Cần tách quyền migration và runtime, rà soát phân quyền và chuyển đổi dữ liệu trước PROD. Scheduler và outbox chờ web ready. Worker readiness chỉ kiểm tra cấu hình, cần kiểm tra heartbeat, log và lịch chạy riêng. Kênh gửi mặc định dry-run.

Nếu web chưa ready, kiểm tra log đồng bộ catalog và quyền bot. Sửa cấu hình rồi tạo lại container web, scheduler, outbox. Dừng bằng lệnh sau và giữ nguyên volume. Khi quay lại bản trước cần kiểm tra tương thích schema và khôi phục bản sao đã thử nghiệm trên DB tách biệt.

```bash
docker compose --env-file /etc/ew/dev.env -f deploy/docker/compose.dev.yml down
```

## Nghiệm thu

1. Vào Quản trị → Thiết lập ban đầu. Kiểm tra catalog đã đồng bộ từ server và ánh xạ user/team. Bước 1 kiểm tra dấu đồng bộ đã có, chưa chứng minh dữ liệu còn mới. Trên demo chỉ kiểm tra cấu hình.
2. Thêm nguồn đọc, chọn kết nối tại bước 3, chạy kiểm tra. Thiếu driver hoặc UNVERIFIED phải báo lỗi. Chạy bước 7 với monitor SHADOW, không thay bằng ACTIVE. Trạng thái hoàn thành các bước không cấp quyền kích hoạt production.
3. Trong sự cố, chọn Kết nối AI cá nhân hoặc chọn rõ Cổng AI tổ chức nếu tài khoản được cấp quyền. Cổng dùng chung xử lý từng câu hỏi độc lập. Không gửi lịch sử cá nhân. Khi dịch vụ lỗi không sinh câu trả lời thay thế. Cấu hình LLM tùy chọn, không phải điều kiện để xem bằng chứng.
4. Dùng [quy trình SP-13](SP13_OPERATIONAL_ACCEPTANCE.md) với endpoint được phê duyệt. Kiểm chứng nguồn, sự cố, người phụ trách, duyệt khác người lập, đo lại và đóng thủ công. Không gửi PII hoặc API key vào chat.
5. CI chạy backend trên DB tạm, IAM/OM loopback và token kiểm thử. Kiểm tra HTTP, từ chối phiên demo, outbox và tính bền vững khi mở lại service. CI build image, kiểm tra cấu hình Compose và chạy lại bài kiểm tra backend trong image. Chưa chứng minh cụm DEV đích, IdP, provider LLM hoặc kênh giao nhận thực.

### Kiểm tra bổ sung trên CI

Job PostgreSQL còn chạy compose.dev.yml cùng lớp cấu hình compose.ci.yml trong project riêng của GitHub Actions. Catalog HTTP mô phỏng chỉ phục vụ trong mạng CI. CI kiểm tra /readyz, backend PostgreSQL và bản ghi IDLE của hai worker trong public.sp08_worker_heartbeat. Volume CI tạm bị xóa sau khi chạy. Trên máy chủ DEV chỉ dùng compose.dev.yml và endpoint OpenMetadata của đơn vị triển khai.
