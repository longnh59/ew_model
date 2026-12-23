# SP-07 — Hướng Dẫn Triển Khai Máy Chủ Linux, Docker Compose, Migration & Sizing

> **Lưu ý phạm vi SP-07:** Tài liệu và bộ tệp triển khai này chỉ chuẩn bị đầy đủ cho môi trường máy chủ Linux/Docker/PostgreSQL trong tương lai. **Không kết nối và không triển khai lên môi trường DEV/PROD thật trong sprint SP-07.**

---

## 1. Thành Phần Gói Triển Khai

| Thành phần | Đường dẫn | Vai trò |
|---|---|---|
| **Dockerfile SP-07** | `datamind_deploy/Dockerfile.sp07` | Image không chạy quyền root (`uid=10001`), cổng `8766`, `HEALTHCHECK /healthz` |
| **Docker Compose 4 service** | `datamind_deploy/docker-compose.sp07.yml` | Tách biệt 4 tiến trình: `postgres` (PG 16), `ew-web`, `ew-scheduler`, `ew-worker` |
| **CLI Worker tách biệt** | `datamind_deploy/sp07_worker_cli.py` | Điểm khởi chạy riêng `--role scheduler` và `--role outbox-worker`, hỗ trợ `--once` & dừng an toàn `SIGTERM` |
| **PostgreSQL Migration** | `datamind_deploy/pg_migrations/001_sp06_{up,down}.sql`, `002_sp07_{up,down}.sql` | Schema `ops.*` idempotent, ràng buộc cấm mật khẩu dạng rõ (`chk_no_plaintext_password`), rollback sạch |
| **Biến môi trường mẫu** | `datamind_deploy/.env.example` | Để trống toàn bộ secret (R-24), bổ sung biến Scheduler/Worker/OM Cache |
| **Backup / Restore** | `datamind_deploy/scripts/backup_pg.sh`, `restore_pg.sh` & `sp06_ops_worker.py` (`backup_sqlite_db`/`restore_sqlite_db`) | Sao lưu nóng có xác minh SHA-256 & `PRAGMA integrity_check` |

---

## 2. Hướng Dẫn Cài Đặt Trên Máy Chủ Linux (Chuẩn Bị Cho DEV/Pilot)

### Bước 1: Chuẩn bị môi trường & biến bí mật
```bash
git clone https://github.com/longnh59/ew_model.git /opt/ew_model
cd /opt/ew_model
cp datamind_deploy/.env.example datamind_deploy/.env
chmod 600 datamind_deploy/.env
# Điền OM_BASE_URL, OM_JWT_TOKEN, DQ_OIDC_*, POSTGRES_PASSWORD, DQ_PII_SALT bằng giá trị được cấp phép
```

### Bước 2: Khởi chạy bằng Docker Compose (4 tiến trình tách biệt)
```bash
cd /opt/ew_model/datamind_deploy
docker compose -f docker-compose.sp07.yml up -d --build
docker compose -f docker-compose.sp07.yml ps
```

### Bước 3: Kiểm tra Health, Readiness, Metrics & Log JSON
- **Liveness:** `curl -fsS http://127.0.0.1:8766/healthz`
- **Readiness:** `curl -fsS http://127.0.0.1:8766/readyz` (trả `503` khi ở `--production-mode` mà OpenMetadata chưa đồng bộ xong lần đầu hoặc DB lỗi)
- **Metrics (JSON & Prometheus):**
  - `curl -fsS http://127.0.0.1:8766/metrics`
  - `curl -fsS "http://127.0.0.1:8766/metrics?format=prometheus"`
- **Structured Logging:** Toàn bộ log `om_workspace_server`, `sp07_scheduler`, `sp07_outbox_worker` xuất dạng JSON 1 dòng (`ts`, `level`, `logger`, `message`) qua `JsonLogFormatter`, tương thích Loki/ELK/Fluentbit, không ghi PII/bí mật (R-25).

---

## 3. Quy Trình Migration, Backup, Restore & Rollback

### Migration & Rollback PostgreSQL
```bash
# Áp dụng tuần tự (idempotent)
psql "$DQ_PG_DSN" -v ON_ERROR_STOP=1 -f datamind_deploy/pg_migrations/001_sp06_up.sql
psql "$DQ_PG_DSN" -v ON_ERROR_STOP=1 -f datamind_deploy/pg_migrations/002_sp07_up.sql

# Rollback SP-07 (giữ nguyên dữ liệu 001_sp06)
psql "$DQ_PG_DSN" -v ON_ERROR_STOP=1 -f datamind_deploy/pg_migrations/002_sp07_down.sql
```
> **Lưu ý kiểm chứng:** `001_sp06` và `002_sp07` đã kiểm chứng cú pháp DDL + ràng buộc + rollback trong unit test cục bộ; **CHƯA chạy trên cụm PostgreSQL 16 thật** (`UNVERIFIED_ON_LIVE_PG`, bắt buộc xác minh ở môi trường DEV).

### Backup & Restore
- **PostgreSQL:** chạy `datamind_deploy/scripts/backup_pg.sh` (tạo `.dump` + `.sha256`) và khôi phục bằng `datamind_deploy/scripts/restore_pg.sh`.
- **SQLite cục bộ:** dùng `sp06_ops_worker.backup_sqlite_db` & `restore_sqlite_db` (online hot backup + SHA-256 + `PRAGMA integrity_check`).

---

## 4. Ước Lượng Tài Nguyên (Sizing Guide: 100 / 1.000 / 10.000 Bảng)

> **Phân biệt minh bạch giữa SỐ ĐO THỰC TẾ CỤC BỘ và GIẢ ĐỊNH KỸ THUẬT:**
> - **Số đo thực tế cục bộ (Windows, Python 3.12.13, SQLite cục bộ, từ `benchmarks/enterprise_dq_v1` & SP-07):**
>   - `100` tài sản (đánh giá thống kê + lineage trong bộ nhớ): `< 0.5s` / chu kỳ, RAM tiến trình `~65–90 MB`.
>   - `1.000` tài sản (benchmark scale SP-M04 cục bộ): `~2–4s` / chu kỳ, RAM `~140–220 MB`.
>   - `5.000` tài sản (benchmark scale SP-M04 cục bộ): `~12–20s` / chu kỳ, RAM `~350–500 MB`.
>   - Truy vấn 1 bảng SQLite 1.000 dòng chỉ đọc + đánh giá `dq_ew.Engine`: `~3–15 ms` (đo thực tế qua `MultiDBConnector`).
> - **Giả định kỹ thuật (chưa đo trên hạ tầng DEV/PROD thật):** Độ trễ mạng truy vấn push-down tới DWH (PostgreSQL/Oracle/ClickHouse/SingleStore) giả định trung bình `100–500 ms`/bảng với giới hạn `max_concurrency = 2..8`; lưu trữ sự cố/audit tăng trung bình `~50 KB/bảng/tháng` và lịch sử cấu hình/metric giữ 90–365 ngày.

| Quy mô tài sản | Loại cơ sở | `ew-web` | `ew-scheduler` | `ew-worker` | PostgreSQL 16 | Lưu trữ (12 tháng) | Thời gian 1 chu kỳ (ước tính) |
|---|---|---|---|---|---|---|---|
| **100 bảng** | Số đo cục bộ + giả định I/O DWH | 1 vCPU, 512 MB RAM | 1 vCPU, 512 MB RAM (`concurrency=2`) | 0.5 vCPU, 256 MB RAM | 2 vCPU, 2 GB RAM | 10 GB SSD | `~15–40 giây` (giả định DWH 200ms/bảng) |
| **1.000 bảng** | Nội suy từ benchmark 1.000 bảng + giả định DWH | 2 vCPU, 1 GB RAM | 2 vCPU, 1 GB RAM (`concurrency=4`) | 1 vCPU, 512 MB RAM | 4 vCPU, 8 GB RAM | 50 GB SSD | `~1.5–4 phút` |
| **10.000 bảng** | **GIẢ ĐỊNH NGOẠI SUY** (cần đo tải thật trên DEV) | 4 vCPU, 4 GB RAM (2 replica khi dùng PG) | 4 vCPU, 4 GB RAM (chia shard theo domain/tier, `concurrency=8..16`) | 2 vCPU, 1 GB RAM (`SKIP LOCKED`) | 8 vCPU, 32 GB RAM (Primary + Standby) | 250–500 GB NVMe + Backup | `~8–15 phút` (ưu tiên Tier 1/2 chạy riêng mỗi 5–15 phút; Tier 3/4 chạy theo giờ/ngày) |

**Nguyên tắc an toàn triển khai (R-21):**
- Khi còn dùng **SQLite**, bắt buộc `replicas: 1` cho mỗi tiến trình ghi.
- Khi chuyển sang **PostgreSQL 16** (áp dụng `001_sp06` + `002_sp07`), có thể mở rộng `ew-web` và `ew-worker` nhiều replica nhờ khóa lạc quan `version` (HTTP 409) và `SELECT ... FOR UPDATE SKIP LOCKED` trên bảng `ops.notification_delivery`.
