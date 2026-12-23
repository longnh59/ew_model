"""SP-12 Phase 0 (Agents 1 & 2): Kiểm thử hồi quy tái hiện & xác minh F-92..F-95.

- F-92 CRITICAL: Phân tích argv THỰC TẾ trích từ deploy/docker/docker-compose.yml, deploy/docker/Dockerfile
  và deploy/systemd/ew-*.service qua argparse của sp07_worker_cli.py & om_workspace_server.py
  (--role outbox-worker, tên tham số đầy đủ --interval-s, --production-mode, --db-dir).
- F-93 CRITICAL: Khi EW_PRODUCTION_MODE=true và EW_STORAGE_BACKEND=postgresql, web/scheduler/outbox-worker
  PHẢI dùng chung cấu hình runtime + PostgreSQL DSN, TUYỆT ĐỐI KHÔNG tạo spm05_demo.db,
  fail-closed khi thiếu DQ_PG_DSN, kiểm tra quyền thư mục và có readiness riêng cho từng vai trò.
- F-94 CRITICAL: Không mount chung migration UP và DOWN vào /docker-entrypoint-initdb.d;
  tách deploy/migrations/up/ và deploy/migrations/down/ + sp12_migration_runner.py
  (version, SHA-256 checksum, transaction, advisory lock, execution history).
- F-95 HIGH: Đồng bộ dry-run và apply của install.sh, upgrade.sh (đủ 8 bước + rollback tự động)
  và rollback.sh cho cả Docker Compose lẫn systemd.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT / "dq_ew"), str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import om_workspace_server as web_srv
import sp07_worker_cli as worker_cli


def _expand_shell_vars(raw: str) -> str:
    """Thay các biến ${VAR:-default} hoặc ${VAR} bằng giá trị mẫu hợp lệ để kiểm thử argv thật."""
    sample = {
        "EW_BIND_HOST": "127.0.0.1",
        "EW_WEB_PORT": "8766",
        "EW_SCHEDULER_INTERVAL_S": "300",
        "EW_OUTBOX_INTERVAL_S": "15",
        "EW_DATA_DIR": "/var/lib/ew_model",
    }

    def _sub(m):
        name = m.group(1)
        default = m.group(2)
        return sample.get(name, default or "1")

    return re.sub(r"\$\{([A-Za-z0-9_]+)(?::-(.*?))?\}", _sub, raw)


def _extract_systemd_exec_argv(service_path: Path) -> list[str]:
    txt = service_path.read_text(encoding="utf-8")
    m = re.search(r"^ExecStart=(.+)$", txt, re.MULTILINE)
    if not m:
        raise AssertionError(f"Không tìm thấy ExecStart trong {service_path}")
    cmd = _expand_shell_vars(m.group(1).strip())
    tokens = shlex.split(cmd)
    # Bỏ python + đường dẫn script -> lấy phần cờ CLI thật
    return tokens[2:]


def _extract_compose_command_argv(compose_path: Path, service_name: str) -> list[str]:
    txt = compose_path.read_text(encoding="utf-8")
    # Tìm khối service_name (thụt lề đúng 2 dấu cách trong docker-compose.yml) -> dòng command: [...]
    m = re.search(rf"^  {re.escape(service_name)}:\n(.*?)(?=^  \w[\w-]*:|^volumes:|\Z)", txt, re.MULTILINE | re.DOTALL)
    if not m:
        raise AssertionError(f"Không tìm thấy service '{service_name}' trong {compose_path}")
    cm = re.search(r"command:\s*(\[[^\]]+\])", m.group(0))
    if not cm:
        raise AssertionError(f"Không tìm thấy command JSON list cho '{service_name}'")
    arr = json.loads(cm.group(1))
    expanded = [_expand_shell_vars(str(x)) for x in arr]
    return expanded[2:]


def _extract_dockerfile_cmd_argv(dockerfile_path: Path) -> list[str]:
    txt = dockerfile_path.read_text(encoding="utf-8")
    cm = re.search(r"^CMD\s+(\[[^\]]+\])", txt, re.MULTILINE)
    if not cm:
        raise AssertionError(f"Không tìm thấy CMD JSON list trong {dockerfile_path}")
    arr = json.loads(cm.group(1))
    return [str(x) for x in arr][2:]


class TestSP12DeploymentF92F95(unittest.TestCase):
    """Kiểm thử hồi quy đầy đủ F-92, F-93, F-94, F-95."""

    def test_01_f92_exact_argv_from_docker_compose_dockerfile_and_systemd(self):
        """F-92 CRITICAL: Kiểm thử argv THẬT trích từ docker-compose.yml, Dockerfile và systemd units."""
        compose_p = ROOT / "deploy" / "docker" / "docker-compose.yml"
        dockerfile_p = ROOT / "deploy" / "docker" / "Dockerfile"
        sched_svc = ROOT / "deploy" / "systemd" / "ew-scheduler.service"
        outbox_svc = ROOT / "deploy" / "systemd" / "ew-outbox-worker.service"
        web_svc = ROOT / "deploy" / "systemd" / "ew-web.service"

        # 1. Worker CLI parser không cho phép viết tắt cờ (allow_abbrev=False để bắt --interval / --production!)
        w_parser = worker_cli.build_arg_parser() if hasattr(worker_cli, "build_arg_parser") else None
        self.assertIsNotNone(w_parser, "F-92: sp07_worker_cli phải cung cấp build_arg_parser(allow_abbrev=False)")

        for label, argv in (
            ("docker-compose:ew-scheduler", _extract_compose_command_argv(compose_p, "ew-scheduler")),
            ("docker-compose:ew-outbox-worker", _extract_compose_command_argv(compose_p, "ew-outbox-worker")),
            ("systemd:ew-scheduler", _extract_systemd_exec_argv(sched_svc)),
            ("systemd:ew-outbox-worker", _extract_systemd_exec_argv(outbox_svc)),
        ):
            self.assertNotIn("--interval", argv, f"F-92 VIOLATION ({label}): phải dùng tên tham số đầy đủ --interval-s, không viết tắt --interval")
            self.assertNotIn("outbox", argv, f"F-92 VIOLATION ({label}): --role outbox không hợp lệ, phải là outbox-worker")
            parsed = w_parser.parse_args(argv)
            self.assertIn(parsed.role, ("scheduler", "outbox-worker"), label)

        # 2. Web CLI parser cũng phải dùng tên cờ đầy đủ (--production-mode, không viết tắt --production!)
        web_parser = web_srv.build_arg_parser() if hasattr(web_srv, "build_arg_parser") else None
        self.assertIsNotNone(web_parser, "F-92: om_workspace_server phải cung cấp build_arg_parser(allow_abbrev=False)")
        for label, argv in (
            ("Dockerfile:CMD", _extract_dockerfile_cmd_argv(dockerfile_p)),
            ("systemd:ew-web", _extract_systemd_exec_argv(web_svc)),
        ):
            self.assertNotIn("--production", argv, f"F-92 VIOLATION ({label}): phải dùng --production-mode đầy đủ")
            parsed_w = web_parser.parse_args(argv)
            self.assertTrue(parsed_w.production_mode, label)

    def test_02_f93_prod_env_fail_closed_no_demo_sqlite_and_role_readiness(self):
        """F-93 CRITICAL: EW_PRODUCTION_MODE=true + EW_STORAGE_BACKEND=postgresql phải fail-closed khi thiếu DQ_PG_DSN, không tạo spm05_demo.db, và có readiness riêng cho 3 vai trò."""
        with tempfile.TemporaryDirectory(prefix="sp12_f93_") as td:
            env_backup = {k: os.environ.get(k) for k in ("EW_PRODUCTION_MODE", "EW_STORAGE_BACKEND", "DQ_PG_DSN", "EW_DATA_DIR", "DQ_STATE_DIR")}
            try:
                os.environ["EW_PRODUCTION_MODE"] = "true"
                os.environ["EW_STORAGE_BACKEND"] = "postgresql"
                os.environ["DQ_PG_DSN"] = ""
                os.environ["EW_DATA_DIR"] = td
                os.environ["DQ_STATE_DIR"] = td

                # Chạy worker CLI KHÔNG truyền --production-mode nhưng ENV có EW_PRODUCTION_MODE=true -> PHẢI fail-closed (RuntimeError / SystemExit != 0), KHÔNG tạo spm05_demo.db!
                with self.assertRaises((RuntimeError, SystemExit)):
                    worker_cli.main(["--role", "scheduler", "--db-dir", td, "--once"])

                demo_db = Path(td) / "spm05_demo.db"
                self.assertFalse(demo_db.exists(), f"F-93 VIOLATION: Đã tự tạo {demo_db} dù EW_PRODUCTION_MODE=true & EW_STORAGE_BACKEND=postgresql!")

                # Kiểm tra helper cấu hình runtime dùng chung & readiness riêng cho web / scheduler / outbox-worker
                self.assertTrue(hasattr(worker_cli, "resolve_shared_runtime_config"), "F-93: Thiếu resolve_shared_runtime_config dùng chung")
                cfg = worker_cli.resolve_shared_runtime_config(db_dir=td)
                self.assertTrue(cfg["production_mode"])
                self.assertEqual(cfg["storage_backend"], "postgresql")
                self.assertEqual(cfg["state_dir"], td)
                self.assertIsNone(cfg["sqlite_db_path"])

                # Readiness riêng cho từng vai trò (khi thiếu DQ_PG_DSN trong prod -> ready=False!)
                for role in ("web", "scheduler", "outbox-worker"):
                    rdy = worker_cli.check_role_readiness(role, db_dir=td)
                    self.assertEqual(rdy["role"], role)
                    self.assertFalse(rdy["ready"], f"F-93: {role} phải not-ready khi prod thiếu DQ_PG_DSN")
            finally:
                for k, v in env_backup.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

    def test_03_f94_migrations_up_down_separated_and_runner_checksum_lock_history(self):
        """F-94 CRITICAL: Tách thư mục migrations/up và migrations/down; docker-compose chỉ mount up/; migration runner có version, SHA-256 checksum, transaction, advisory lock & history."""
        compose_txt = (ROOT / "deploy" / "docker" / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertNotIn("../migrations:/docker-entrypoint-initdb.d", compose_txt, "F-94 VIOLATION: Mount chung thư mục migrations chứa cả UP và DOWN vào initdb!")
        self.assertIn("../migrations/up:/docker-entrypoint-initdb.d:ro", compose_txt)

        up_dir = ROOT / "deploy" / "migrations" / "up"
        down_dir = ROOT / "deploy" / "migrations" / "down"
        self.assertTrue(up_dir.is_dir(), "Thiếu deploy/migrations/up/")
        self.assertTrue(down_dir.is_dir(), "Thiếu deploy/migrations/down/")
        up_files = sorted(p.name for p in up_dir.glob("*.sql"))
        down_files = sorted(p.name for p in down_dir.glob("*.sql"))
        self.assertTrue(all(n.endswith("_up.sql") for n in up_files) and len(up_files) >= 4, up_files)
        self.assertTrue(all(n.endswith("_down.sql") for n in down_files) and len(down_files) >= 4, down_files)

        # Kiểm thử sp12_migration_runner.py (version, checksum mismatch detection, transaction, advisory lock SQL, history)
        import sp12_migration_runner as mig_runner

        with tempfile.TemporaryDirectory(prefix="sp12_mig_") as td:
            m_up = Path(td) / "up"
            m_dn = Path(td) / "down"
            m_up.mkdir()
            m_dn.mkdir()
            (m_up / "001_init_up.sql").write_text("CREATE TABLE t_mig_a (id INTEGER PRIMARY KEY, name TEXT NOT NULL);\n", encoding="utf-8")
            (m_dn / "001_init_down.sql").write_text("DROP TABLE IF EXISTS t_mig_a;\n", encoding="utf-8")
            (m_up / "002_add_up.sql").write_text("CREATE TABLE t_mig_b (id INTEGER PRIMARY KEY, val TEXT);\n", encoding="utf-8")
            (m_dn / "002_add_down.sql").write_text("DROP TABLE IF EXISTS t_mig_b;\n", encoding="utf-8")

            db_p = Path(td) / "mig_test.db"
            res1 = mig_runner.apply_migrations(db_path=str(db_p), migrations_dir=Path(td), actor="qa-test")
            self.assertEqual(res1["applied_versions"], ["001_init", "002_add"])
            # Chạy lại lần 2 -> idempotent, 0 migration mới
            res2 = mig_runner.apply_migrations(db_path=str(db_p), migrations_dir=Path(td), actor="qa-test")
            self.assertEqual(res2["applied_versions"], [])
            self.assertEqual(len(res2["history"]), 2)

            # Sửa file 001_init_up.sql đã apply -> PHẢI phát hiện sai lệch SHA-256 checksum!
            (m_up / "001_init_up.sql").write_text("CREATE TABLE t_mig_a (id INTEGER PRIMARY KEY, name TEXT, hacked INT);\n", encoding="utf-8")
            with self.assertRaises(mig_runner.MigrationChecksumMismatchError):
                mig_runner.apply_migrations(db_path=str(db_p), migrations_dir=Path(td), actor="qa-test")

            # Rollback 002_add -> xóa bảng t_mig_b và ghi history DOWN
            rb = mig_runner.rollback_migration(db_path=str(db_p), migrations_dir=Path(td), target_version="002_add", actor="qa-test")
            self.assertEqual(rb["rolled_back"], "002_add")
            # Xác nhận mã nguồn PG có pg_advisory_lock
            self.assertIn("pg_advisory_lock", (HERE / "sp12_migration_runner.py").read_text(encoding="utf-8"))

    def test_04_f95_install_upgrade_rollback_dryrun_apply_parity(self):
        """F-95 HIGH: Đồng bộ dry-run và apply của install.sh, upgrade.sh (đủ 8 bước + rollback) và rollback.sh cho Docker & systemd."""
        upgrade_txt = (ROOT / "deploy" / "scripts" / "upgrade.sh").read_text(encoding="utf-8")
        install_txt = (ROOT / "deploy" / "scripts" / "install.sh").read_text(encoding="utf-8")
        rollback_txt = (ROOT / "deploy" / "scripts" / "rollback.sh").read_text(encoding="utf-8")

        # Upgrade phải có đủ 8 bước trong CẢ nhánh dry-run lẫn nhánh apply (preflight, backup+verify, stop/drain, migration runner, deploy, start, health+readiness, rollback on error)
        for token in (
            "preflight.sh",
            "backup.sh",
            "sp12_migration_runner.py",
            "stop.sh",
            "start.sh",
            "healthcheck.sh",
            "--readiness-check",
            "rollback.sh",
            "systemd",
            "docker",
        ):
            self.assertIn(token, upgrade_txt, f"F-95 VIOLATION: upgrade.sh thiếu '{token}'")

        # Kiểm tra install.sh và rollback.sh không còn trỏ vào deploy/migrations/*_up.sql lẫn lộn
        self.assertIn("sp12_migration_runner.py", install_txt, "F-95: install.sh phải dùng sp12_migration_runner.py đồng bộ dry-run/apply")
        self.assertIn("sp12_migration_runner.py", rollback_txt, "F-95: rollback.sh phải dùng sp12_migration_runner.py")
        self.assertNotIn("deploy/migrations/*_up.sql", upgrade_txt)


if __name__ == "__main__":
    unittest.main()
