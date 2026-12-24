# SP-12 — Thẩm định Bộ Cài đặt & Nâng cấp Máy chủ Linux (Installation Qualification)

**Phạm vi:** Docker Compose (`deploy/docker/`) và Linux systemd (`deploy/systemd/`), các script vận hành (`deploy/scripts/`), và hệ thống migration (`deploy/migrations/up/`, `deploy/migrations/down/`, `datamind_deploy/sp12_migration_runner.py`).

---

## 1. Hạng mục Đã Kiểm chứng Cục bộ (`VERIFIED_LOCAL`)

| Hạng mục | Bằng chứng tự động (`test_sp12_deployment_f92_f95.py`) | Kết quả |
|---|---|---|
| Trích xuất `argv` trực tiếp từ `docker-compose.yml` (`ew-scheduler`, `ew-outbox-worker`) nạp vào `sp07_worker_cli.build_arg_parser()` (`allow_abbrev=False`) | `test_01_f92_exact_argv_from_docker_compose_dockerfile_and_systemd` | **PASS** |
| Trích xuất `CMD` từ `Dockerfile` và `ExecStart=` từ `ew-web.service`, `ew-scheduler.service`, `ew-outbox-worker.service` nạp vào parser | `test_01_f92_exact_argv_from_docker_compose_dockerfile_and_systemd` | **PASS** |
| Fail-closed Production (`EW_PRODUCTION_MODE=true`, `EW_STORAGE_BACKEND=postgresql`): không sinh `spm05_demo.db`, từ chối khởi chạy khi thiếu DSN / OIDC / OM URL / OM Bot Token | `test_02_f93_prod_env_fail_closed_no_demo_sqlite_and_role_readiness` | **PASS** |
| Readiness check riêng từng vai trò (`web`, `scheduler`, `outbox-worker`) qua `check_role_readiness()` & `--readiness-check` | `test_02_f93_prod_env_fail_closed_no_demo_sqlite_and_role_readiness` | **PASS** |
| Tách `deploy/migrations/up/` và `deploy/migrations/down/`; `docker-compose.yml` chỉ mount `../migrations/up:/docker-entrypoint-initdb.d:ro` (0 tệp `*_down.sql`) | `test_03_f94_migrations_up_down_separated_and_runner_checksum_lock_history` | **PASS** |
| `SP12MigrationRunner`: version ordering, SHA-256 checksum mismatch detection, transaction nguyên tử, lịch sử `schema_migration_history`, `apply_up()` idempotent, `rollback_last()`, PG advisory lock `pg_advisory_lock(77412026)` | `test_03_f94_migrations_up_down_separated_and_runner_checksum_lock_history` | **PASS** |
| Đồng bộ `--dry-run` và `--apply` cho `install.sh`, `upgrade.sh`, `rollback.sh` (hỗ trợ cả `docker` và `systemd`) | `test_04_f95_install_upgrade_rollback_dryrun_apply_parity` | **PASS** |
| `upgrade.sh` đầy đủ 8 bước (Preflight -> Backup & verify -> Drain/stop worker -> Migration UP -> Deploy -> Start -> Health/Readiness -> Automatic Rollback trap khi lỗi) | `test_04_f95_install_upgrade_rollback_dryrun_apply_parity` | **PASS** |

---

## 2. Hạng mục Chưa Kiểm chứng Hạ tầng Thực (`UNVERIFIED` — Chờ Máy chủ DEV)

Tuân thủ nguyên tắc không cài Docker/Postgres và không kết nối hạ tầng thật trong SP-12 offline:

| Hạng mục hạ tầng thực | Trạng thái | Điều kiện để nâng lên `VERIFIED_LIVE` trên DEV |
|---|---|---|
| `docker compose up -d` & container healthchecks thực tế | `UNVERIFIED` | Chạy `deploy/scripts/install.sh --mode docker --dry-run` rồi `--apply` trên Linux DEV có Docker Engine >= 24. |
| PostgreSQL 16 thật: initdb `migrations/up/`, `SP12MigrationRunner` với `pg_advisory_lock`, `test_sp11_pg16_integration.py` + `test_sp12_multi_db_connector.py:test_06` | `UNVERIFIED` | Khai báo `EW_PG16_TEST_DSN` trỏ về PostgreSQL 16 DEV, cài `psycopg`, chạy unittest opt-in. |
| Linux `systemd` (`systemctl daemon-reload`, user `ewsvc`, quyền thư mục `/var/lib/ew_model`) | `UNVERIFIED` | Chạy `deploy/scripts/install.sh --mode systemd --apply` trên Ubuntu/RHEL DEV. |
| `upgrade.sh --apply` & `rollback.sh --apply` trong tình huống lỗi migration thật | `UNVERIFIED` | Diễn tập nâng cấp/rollback trên cụm DEV trước khi mở rộng pilot. |
| OpenMetadata Server thật + OIDC IdP + Webhook/Email/Teams thật | `UNVERIFIED` | Chạy `datamind_deploy/sp11_om_preflight.py` kết nối trực tiếp OM DEV và xác minh sync thật. |
