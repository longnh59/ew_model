# SP-12 — Báo cáo Khắc phục Các Lỗi Chặn Triển khai (F-92 .. F-95)

**Nhánh:** `feat/sp12-complete-dq-runtime`  
**Base commit:** `bc50ddba60682aaf84ba92a59ca27b0f34bb9317` (`feat/sp11-om-server-readiness`)  
**Commit khắc phục:** `22361e2` (`fix(sp12): resolve F-92 worker CLI, F-93 prod fail-closed runtime, F-94 up/down migrations and F-95 upgrade parity`)

---

## 1. Tóm tắt Tái hiện Trước khi Sửa (Phase 0 — Fail-First Verification)

Trước khi thay đổi mã nguồn triển khai, toàn bộ 4 phát hiện độc lập từ thẩm định SP-11 đã được viết regression test tái hiện tại `datamind_deploy/test_sp12_deployment_f92_f95.py` và chạy xác nhận **4/4 FAIL** đúng nguyên nhân gốc:

| Mã | Mức độ | Vị trí gốc | Kết quả tái hiện TRƯỚC khi sửa | Trạng thái SAU khi sửa (`22361e2`) |
|---|---|---|---|---|
| **F-92** | CRITICAL | `deploy/docker/docker-compose.yml:79`, `deploy/systemd/ew-outbox-worker.service:14`, `datamind_deploy/sp07_worker_cli.py:29` | `--role outbox` bị `argparse` từ chối (không thuộc `{"scheduler","outbox-worker"}`); đồng thời phát hiện thêm lỗi viết tắt cờ `--production` / `--interval` trong `Dockerfile`, `docker-compose.yml`, `ew-web.service`, `ew-scheduler.service`. | **FIXED & VERIFIED** (`test_01_f92_exact_argv_from_docker_compose_dockerfile_and_systemd`) |
| **F-93** | CRITICAL | `datamind_deploy/sp07_worker_cli.py`, `datamind_deploy/om_workspace_server.py` | Khi cấu hình `EW_PRODUCTION_MODE=true` và `EW_STORAGE_BACKEND=postgresql`, scheduler vẫn tự khởi tạo `spm05_demo.db` và không fail-closed khi thiếu DSN / OIDC / OM URL. | **FIXED & VERIFIED** (`test_02_f93_prod_env_fail_closed_no_demo_sqlite_and_role_readiness`) |
| **F-94** | CRITICAL | `deploy/docker/docker-compose.yml` (`/docker-entrypoint-initdb.d`), `deploy/migrations/` | Mount chung thư mục `deploy/migrations` chứa cả `*_up.sql` và `*_down.sql` vào `/docker-entrypoint-initdb.d` khiến Postgres init tự chạy luôn script rollback `*_down.sql`. | **FIXED & VERIFIED** (`test_03_f94_migrations_up_down_separated_and_runner_checksum_lock_history`) |
| **F-95** | HIGH | `deploy/scripts/install.sh`, `deploy/scripts/upgrade.sh`, `deploy/scripts/rollback.sh` | `upgrade.sh` thiếu đủ 8 bước chuẩn (preflight, xác minh backup, drain/stop worker, apply migration, deploy, start, health/readiness, tự động rollback khi lỗi) và lệnh dry-run lệch đường thực thi apply. | **FIXED & VERIFIED** (`test_04_f95_install_upgrade_rollback_dryrun_apply_parity`) |

---

## 2. Chi tiết Khắc phục Từng Hạng mục

### 2.1. F-92 (CRITICAL) — Chuẩn hóa CLI Worker & Kiểm thử Argv Trích xuất Trực tiếp
- **Sửa mã nguồn:**
  - `datamind_deploy/sp07_worker_cli.py`:
    - Bổ sung `build_arg_parser()` với `allow_abbrev=False` (chặn tuyệt đối cờ viết tắt như `--interval` hay `--production`).
    - Chuẩn hóa `--role` chỉ nhận `scheduler` hoặc `outbox-worker`; đầy đủ cờ `--interval-s`, `--production-mode`, `--db-dir`, `--readiness-check`.
    - Nhánh `outbox-worker` gọi đúng `svc.scheduler.drain_outbox_and_sync_incidents()` để đồng bộ trạng thái delivery thực tế (F-89).
  - `datamind_deploy/om_workspace_server.py`:
    - Bổ sung `build_arg_parser()` với `allow_abbrev=False`, cờ đầy đủ `--production-mode`, đồng bộ biến `OM_BOT_TOKEN` (khớp `deploy/config/.env.example`) bên cạnh `OM_JWT_TOKEN`.
  - Cập nhật đồng bộ:
    - `deploy/docker/Dockerfile` (`--production-mode`)
    - `deploy/docker/docker-compose.yml` (`--role outbox-worker`, `--interval-s`, `--production-mode`, bổ sung `healthcheck` gọi `--readiness-check` riêng cho từng role)
    - `deploy/systemd/ew-web.service`, `deploy/systemd/ew-scheduler.service`, `deploy/systemd/ew-outbox-worker.service`.
- **Bằng chứng kiểm thử:** `test_01_f92_exact_argv_from_docker_compose_dockerfile_and_systemd` trích xuất trực tiếp `command:` trong `docker-compose.yml`, `CMD` trong `Dockerfile` và `ExecStart=` trong cả 3 tệp `.service`, nạp trực tiếp vào `build_arg_parser().parse_args(argv)` để xác minh 100% hợp lệ.

### 2.2. F-93 (CRITICAL) — Cấu hình Runtime Dùng Chung, Fail-Closed Production & Readiness Theo Role
- **Sửa mã nguồn:**
  - `datamind_deploy/sp07_worker_cli.py`:
    - `resolve_shared_runtime_config(env, ...)`: dùng chung cho cả `web`, `scheduler` và `outbox-worker` (`EW_PRODUCTION_MODE`, `EW_STORAGE_BACKEND`, `EW_POSTGRES_DSN`, `EW_STATE_DIR`, `OM_BASE_URL`, `OM_BOT_TOKEN`, `OIDC_ISSUER`, `EW_API_HOST`, `EW_API_PORT`).
    - `validate_runtime_config_fail_closed(cfg)`: khi `production_mode=True`:
      - Cấm `storage_backend == "sqlite"` (không âm thầm fallback SQLite).
      - Bắt buộc có `EW_POSTGRES_DSN` (bắt đầu bằng `postgresql://` hoặc `postgres://`), `OM_BASE_URL`, `OIDC_ISSUER`, `OM_BOT_TOKEN`.
      - Từ chối khởi tạo bất kỳ tệp `spm05_demo.db` nào ngoài chế độ demo.
    - `check_role_readiness(role, cfg)`: trả cấu trúc readiness riêng cho `web`, `scheduler` và `outbox-worker` (kiểm tra quyền ghi `state_dir`, config hợp lệ, kết nối store).
- **Bằng chứng kiểm thử:** `test_02_f93_prod_env_fail_closed_no_demo_sqlite_and_role_readiness` xác minh khi chạy `sp07_worker_cli.main(["--role","scheduler","--production-mode","--once"])` với thiếu biến môi trường hoặc `EW_STORAGE_BACKEND=postgresql` không bao giờ sinh tệp `spm05_demo.db` và trả exit code khác 0 rõ ràng.

### 2.3. F-94 (CRITICAL) — Tách Migration UP/DOWN & Migration Runner An Toàn
- **Cấu trúc thư mục mới:**
  - `deploy/migrations/up/`: `001_sp06_up.sql`, `002_sp07_up.sql`, `003_sp08_up.sql`, `004_sp11_up.sql`
  - `deploy/migrations/down/`: `001_sp06_down.sql`, `002_sp07_down.sql`, `003_sp08_down.sql`, `004_sp11_down.sql`
  - `deploy/docker/docker-compose.yml`: chỉ mount `../migrations/up:/docker-entrypoint-initdb.d:ro` (0 tệp `*_down.sql` trong initdb!).
  - Cập nhật `datamind_deploy/test_sp11_e2e_and_16dq_parity.py:432-433` khớp đường dẫn `up/` và `down/` mới sau F-94.
- **Migration Runner (`datamind_deploy/sp12_migration_runner.py`):**
  - Theo dõi lịch sử thực thi trong bảng `schema_migration_history(version, filename, checksum_sha256, status, applied_at, rolled_back_at, applied_by)`.
  - Kiểm tra **SHA-256 checksum mismatch** trước khi chạy lại (phát hiện sửa lén tệp migration đã áp dụng).
  - Bọc mỗi migration trong **transaction nguyên tử** (`BEGIN`/`COMMIT`/`ROLLBACK`).
  - Hỗ trợ PostgreSQL **advisory lock** (`pg_advisory_lock(77412026)` / `pg_advisory_unlock`) chống chạy migration đồng thời.
  - Hỗ trợ `apply_up()` (idempotent) và `rollback_last()` an toàn.

### 2.4. F-95 (HIGH) — Đồng bộ Dry-Run / Apply & Quy trình Upgrade 8 Bước Có Rollback
- **Cập nhật 3 script triển khai:**
  - `deploy/scripts/install.sh`, `deploy/scripts/upgrade.sh`, `deploy/scripts/rollback.sh`
  - Cùng hàm điều phối `run_cmd` / `DRY_RUN=true|false` cho cả hai chế độ `docker` và `systemd`, đảm bảo nhánh `--dry-run` in chính xác chuỗi lệnh mà `--apply` sẽ thực thi.
  - `upgrade.sh` thực thi đủ **8 bước chuẩn** kèm `trap on_upgrade_error ERR`:
    1. Preflight (`preflight.sh`)
    2. Backup & xác minh tệp backup tồn tại/khác rỗng (`backup.sh`)
    3. Stop / Drain worker (`ew-scheduler`, `ew-outbox-worker`)
    4. Apply migration UP qua `sp12_migration_runner.py`
    5. Deploy mã nguồn / build image phiên bản mới
    6. Start các dịch vụ theo thứ tự (`web` -> `scheduler` -> `outbox-worker`)
    7. Kiểm tra Health & Readiness cho từng role
    8. Tự động kích hoạt `rollback.sh` có kiểm soát nếu bất kỳ bước nào sau Bước 3 thất bại.
- **Lưu ý trung thực môi trường:** Docker daemon và PostgreSQL 16 thật không có sẵn trên máy phát triển offline này; do đó thực thi live Docker Compose / systemd trên máy chủ Linux thật giữ nguyên trạng thái `UNVERIFIED` cho tới khi bàn giao DEV.
