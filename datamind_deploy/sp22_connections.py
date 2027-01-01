"""SP-22: Kết nối CSDL — mật khẩu mã hóa (DEC-63), kiểm tra theo bước trước khi lưu, đọc cấu trúc bảng để kiểm tra giám sát.

Các hàm ở đây nhận `connector` (sp07 MultiDBConnector) để dùng lại đúng đường mở kết nối chỉ đọc và khám phá metadata.
"""
from __future__ import annotations

from contextlib import closing
import os
import re
import socket
import ssl
import time
from typing import Any

import db_adapters
import sp12_dq_collectors as sp12_col
import sp12a_llm_vault_and_providers as llm_mod

RUNTIME_SECRET_KEY = "_runtime_password"
FILE_DB_TYPES = frozenset({"sqlite", "duckdb"})
# Đổi một trong các trường này là đổi đích nhận mật khẩu: bắt buộc nhập lại (REQ-11)
ENDPOINT_FIELDS = ("db_type", "host", "port", "database", "username", "tls")
# DEC-77: mức mã hóa đường truyền chọn được theo loại CSDL; để trống là theo mặc định của driver.
# SQL Server luôn mã hóa nên chỉ còn mức kiểm chứng chỉ. ponytail: Oracle (TCPS, wallet) chưa có máy để thử, thêm khi có nguồn thật.
TLS_MODES = {"postgresql": ("require", "verify"), "mysql_singlestore": ("require", "verify"), "clickhouse": ("require", "verify"), "sqlserver": ("verify",)}
_IP_RE = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])|(?<![\w:])(?:[0-9a-fA-F]{1,4}:){2,7}[0-9a-fA-F]{1,4}(?![\w:])")


# Bí mật của chính hệ thống: không cho kết nối nguồn mượn tên để gửi giá trị sang máy chủ khác
SYSTEM_SECRET_ENVS = frozenset({
    "EW_PG_PASSWORD", "DQ_PG_DSN", "EW_PG16_TEST_DSN", "OM_BOT_TOKEN", "OM_JWT_TOKEN", "EW_AI_VAULT_MASTER_KEY", "EW_AI_VAULT_KEY_FILE",
    "DQ_OIDC_HS256_SECRET", "DQ_PII_SALT", "DQ_AI_GATEWAY_TOKEN", "DQ_WEBHOOK_URL", "DQ_API_TOKEN", "DQ_LLM_API_KEY",
})


class RuntimeSecret:
    """Mật khẩu chỉ sống trong bộ nhớ lúc mở kết nối; in ra hay json.dumps đều không lộ giá trị (REQ-10)."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "RuntimeSecret(***)"


def tls_options(db_type: str, mode: str) -> dict[str, Any]:
    """Tham số mã hóa cho driver. "require": không mã hóa được thì không kết nối; "verify": thêm kiểm chứng chỉ theo CA của máy chủ (SSL_CERT_FILE nếu có)."""
    if not mode:
        return {}
    verify = mode == "verify"
    if db_type == "postgresql":
        return {"sslmode": "verify-full", "sslrootcert": os.environ.get("SSL_CERT_FILE") or "system"} if verify else {"sslmode": "require"}
    if db_type == "mysql_singlestore":
        ctx = ssl.create_default_context()
        if not verify:
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        return {"ssl": ctx}
    if db_type == "clickhouse":
        ca = os.environ.get("SSL_CERT_FILE")
        return {"secure": True, "verify": verify, **({"ca_cert": ca} if verify and ca else {})}
    return {}


class FieldError(ValueError):
    """Lỗi nhập liệu gắn với ô cần sửa trên giao diện (RULE-04)."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


def safe_technical_detail(exc: BaseException | str, secret: RuntimeSecret | None = None) -> str:
    """Lỗi gốc để tra cứu: bỏ mật khẩu và địa chỉ IP nội bộ (REQ-03, REQ-10)."""
    txt = str(exc)
    if secret is not None and secret.reveal():
        txt = txt.replace(secret.reveal(), "***")
    txt = _IP_RE.sub("[ẩn địa chỉ]", txt)
    head = "" if isinstance(exc, str) else f"{type(exc).__name__}: "
    return (head + " ".join(txt.split()))[:400]


# (mẫu trong lỗi của driver, ô cần sửa, nguyên nhân) — so theo thứ tự, mẫu cụ thể đứng trước
_CAUSES: tuple[tuple[str, str, str], ...] = (
    (r"no pg_hba.conf entry.*no encryption", "tls", "Máy chủ chưa cho phép hệ thống này kết nối không mã hóa. Chọn mức Bắt buộc mã hóa; vẫn lỗi thì quản trị CSDL cần mở quyền truy cập mạng."),
    (r"no password supplied|fe_sendauth", "password", "Máy chủ yêu cầu mật khẩu nhưng chưa nhập mật khẩu."),
    (r"password authentication failed|access denied for user|login failed|ora-01017|authentication failed|invalid.*password|wrong password",
     "password", "Tài khoản hoặc mật khẩu không đúng."),
    (r"role .* does not exist|user .* does not exist", "username", "Tài khoản không tồn tại trên máy chủ."),
    (r"database .* does not exist|unknown database|cannot open database|ora-12514|ora-12505", "database", "Không có database này trên máy chủ, hoặc tài khoản không được phép mở."),
    (r"pg_hba|is not allowed to connect", "host", "Máy chủ chưa cho phép hệ thống này kết nối. Cần quản trị CSDL mở quyền truy cập mạng."),
    (r"no such file|không tìm thấy tệp|unable to open database", "path", "Không tìm thấy tệp dữ liệu, hoặc hệ thống không có quyền đọc tệp."),
    (r"file is not a database|not a valid duckdb", "path", "Tệp này không phải tệp cơ sở dữ liệu hợp lệ."),
    (r"name or service not known|could not translate host|getaddrinfo|nodename nor servname|no address associated", "host", "Không tìm thấy máy chủ. Kiểm tra lại tên hoặc địa chỉ."),
    (r"connection refused|refused", "port", "Máy chủ từ chối kết nối ở cổng này. Kiểm tra cổng và dịch vụ CSDL."),
    (r"timed? ?out|timeout|quá thời gian", "host", "Máy chủ không phản hồi trong thời gian chờ. Kiểm tra địa chỉ, cổng và tường lửa."),
    (r"certificate verify failed|certificate has expired|hostname mismatch|does not match host", "tls", "Chứng chỉ của máy chủ không hợp lệ hoặc không khớp tên máy chủ. Dùng đúng tên trong chứng chỉ, hoặc chọn mức Bắt buộc mã hóa."),
    (r"does not support ssl|ssl was required|ssl is required but|máy chủ không hỗ trợ mã hóa", "tls", "Máy chủ không hỗ trợ đường truyền mã hóa."),
    (r"insecure transport|require_secure_transport|ssl connection is required|no encryption", "tls", "Máy chủ bắt buộc đường truyền mã hóa. Chọn mức Bắt buộc mã hóa."),
    (r"ssl|certificate|tls", "tls", "Không thiết lập được kết nối mã hóa với máy chủ."),
    (r"permission denied|command denied to user|not authorized|insufficient privilege", "username", "Tài khoản chưa được cấp đủ quyền cho thao tác này."),
)


def explain_failure(exc: BaseException | str) -> tuple[str, str]:
    """(ô cần sửa, nguyên nhân tiếng Việt). Không nhận ra thì nói là chưa xác định, không đoán."""
    low = str(exc).lower()
    for pat, field, msg in _CAUSES:
        if re.search(pat, low):
            return field, msg
    return "", "Chưa xác định được nguyên nhân. Xem chi tiết kỹ thuật."


# Lỗi khi chạy giám sát: cấu hình hoặc bảng đã đổi, khác với lỗi kết nối ở trên
_RUN_CAUSES: tuple[tuple[str, str], ...] = (
    (r"column .*does not exist|unknown column|no such column|missing columns|unknown_identifier", "Bảng không có một cột mà giám sát này dùng."),
    (r"relation .* does not exist|table .*doesn't exist|no such table|unknown table|unknown_table|không có bảng", "Kết nối này không có bảng cần đo. Kiểm tra bảng có được liên kết với đúng kết nối không."),
    (r"tên (cột|column)|column_name|định danh|identifier", "Chưa chọn cột cần đo, hoặc tên cột không hợp lệ."),
    (r"threshold|ngưỡng|khoảng \[?0", "Ngưỡng đã lưu không hợp lệ."),
    (r"valueerror", "Cấu hình giám sát không hợp lệ."),
)


def explain_run_failure(detail: str) -> str:
    low = detail.lower()
    return next((msg for pat, msg in _RUN_CAUSES if re.search(pat, low)), "") or explain_failure(detail)[1]


def _step(key: str, label: str, status: str, detail: str = "") -> dict[str, str]:
    return {"key": key, "label": label, "status": status, "detail": detail}


def _fetch_one(con: Any, sql: str) -> Any:
    rows = sp12_col._exec_fetch(con, sql, (), row_limit=1)
    return rows[0][0] if rows else None


def _read_only_check(con: Any, db_type: str) -> tuple[str, str]:
    """Kiểm phiên đang chỉ đọc. Chỉ kết luận ở hệ CSDL có câu hỏi trực tiếp; còn lại nói rõ là chưa kiểm được."""
    if db_type in FILE_DB_TYPES:
        return "PASS", "Mở tệp ở chế độ chỉ đọc."
    if db_type == "postgresql":
        if str(_fetch_one(con, "SHOW default_transaction_read_only")).lower() != "on":
            return "FAIL", "Phiên kết nối chưa ở chế độ chỉ đọc."
        if str(_fetch_one(con, "SELECT rolsuper FROM pg_roles WHERE rolname = current_user")).lower() in ("true", "t", "1"):
            return "WARN", "Phiên chỉ đọc, nhưng tài khoản là superuser. Nên dùng tài khoản chỉ có quyền đọc."
        return "PASS", "Phiên kết nối ở chế độ chỉ đọc."
    if db_type == "mysql_singlestore":
        try:
            ro = str(_fetch_one(con, "SELECT @@SESSION.transaction_read_only"))
        except Exception:  # SingleStore và MySQL cũ không có biến này: báo chưa kiểm được thay vì báo đạt
            return "WARN", "Máy chủ không cho biết chế độ chỉ đọc của phiên. Hãy dùng tài khoản chỉ có quyền đọc."
        return ("PASS", "Phiên kết nối ở chế độ chỉ đọc.") if ro == "1" else ("FAIL", "Phiên kết nối chưa ở chế độ chỉ đọc.")
    return "WARN", "Đã yêu cầu chế độ chỉ đọc khi mở kết nối; hệ CSDL này không có cách kiểm trực tiếp. Hãy dùng tài khoản chỉ có quyền đọc."


def probe_connection(connector: Any, cfg: dict[str, Any], *, table_limit: int = 50) -> dict[str, Any]:
    """REQ-02: driver -> máy chủ -> đăng nhập -> chỉ đọc -> danh sách bảng; dừng ở bước lỗi đầu tiên."""
    import sp07_config_and_scheduler as sp07_mod

    db_type = str(cfg.get("db_type") or "").lower()
    adapter = db_adapters.get_adapter(db_type)
    secret = cfg.get(RUNTIME_SECRET_KEY)
    timeout_s = max(0.5, min(30.0, float(cfg.get("query_timeout_s", 5.0))))
    is_file = db_type in FILE_DB_TYPES
    t0 = time.monotonic()
    labels = {
        "driver": "Driver", "server": "Tệp dữ liệu" if is_file else "Kết nối máy chủ",
        "login": "Mở tệp" if is_file else "Đăng nhập", "read_only": "Quyền chỉ đọc", "tables": "Đọc danh sách bảng",
    }
    steps: list[dict[str, str]] = []

    def done(ok: bool, *, field: str = "", cause: str = "", exc: Any = "", **extra: Any) -> dict[str, Any]:
        for k in list(labels)[len(steps):]:
            steps.append(_step(k, labels[k], "SKIP", "Chưa chạy vì bước trước không đạt."))
        return {
            "ok": ok, "db_type": db_type, "steps": steps, "field": field, "cause": cause,
            "technical_detail": safe_technical_detail(exc, secret) if exc else "",
            "error": cause or None, "mode": "live_access_verified" if ok else "live_access_failed",
            "verification_mode": "LIVE_DB_CONNECTION",
            "verification_status": ("VERIFIED_LOCAL" if is_file else "VERIFIED_REMOTE") if ok else "UNVERIFIED",
            "read_only": True, "driver_installed": steps[0]["status"] == "PASS", "latency_ms": round((time.monotonic() - t0) * 1000, 2), "tables": [], "table_total": 0, **extra,
        }

    if not sp07_mod._is_driver_installed(db_type):
        msg = f"Máy chủ ứng dụng chưa cài driver cho {adapter.label}. Cần quản trị hệ thống cài đặt."
        steps.append(_step("driver", labels["driver"], "FAIL", msg))
        return done(False, field="db_type", cause=msg, exc=f"Thiếu một trong các gói: {', '.join(adapter.driver_modules)}",
                    verification_mode="UNVERIFIED_MISSING_DRIVER")
    steps.append(_step("driver", labels["driver"], "PASS", "Đã cài."))

    con = None
    try:
        if not is_file:
            port = int(cfg.get("port") or adapter.default_port or 0)
            host = str(cfg.get("host") or "")
            try:
                refuse_reserved_host(host, port)
                socket.create_connection((host, port), timeout=timeout_s).close()
            except FieldError as exc:
                steps.append(_step("server", labels["server"], "FAIL", str(exc)))
                return done(False, field=exc.field, cause=str(exc))
            except OSError as exc:
                field, cause = explain_failure(exc)
                steps.append(_step("server", labels["server"], "FAIL", cause))
                return done(False, field=field or "host", cause=cause, exc=exc)
            steps.append(_step("server", labels["server"], "PASS", f"Máy chủ trả lời ở cổng {port}."))
        try:
            con = (connector._open_sqlite_readonly(cfg["path"], timeout_s) if db_type == "sqlite"
                   else connector._open_remote_readonly_connection(db_type, cfg, timeout_s))
            _fetch_one(con, "SELECT 1 FROM DUAL" if db_type == "oracle" else
                       ("SELECT COUNT(*) FROM sqlite_master" if db_type == "sqlite" else "SELECT 1"))
        except Exception as exc:
            field, cause = explain_failure(exc)
            if is_file:
                steps.append(_step("server", labels["server"], "FAIL", cause))
            else:
                steps.append(_step("login", labels["login"], "FAIL", cause))
            return done(False, field=field, cause=cause, exc=exc)
        if is_file:
            steps.append(_step("server", labels["server"], "PASS", "Đọc được tệp."))
        steps.append(_step("login", labels["login"], "PASS", "Mở được tệp." if is_file else "Đăng nhập được."))
        try:
            st, detail = _read_only_check(con, db_type)
        except Exception as exc:
            st, detail = "WARN", f"Chưa kiểm được chế độ chỉ đọc: {safe_technical_detail(exc, secret)}"
        steps.append(_step("read_only", labels["read_only"], st, detail))
        if st == "FAIL":
            return done(False, field="username", cause=detail)
    finally:
        if con is not None:
            con.close()

    disc = connector.discover_schemas_and_tables(cfg, schema_filter="", limit=table_limit, live_access=True)
    if not disc.get("ok"):
        field, cause = explain_failure(disc.get("error") or "")
        steps.append(_step("tables", labels["tables"], "FAIL", cause))
        return done(False, field=field, cause=cause, exc=disc.get("error") or "")
    total = int(disc.get("total") or 0)
    if not total:
        steps.append(_step("tables", labels["tables"], "WARN", "Đăng nhập được nhưng tài khoản không thấy bảng nào."))
        return done(True, cause="")
    steps.append(_step("tables", labels["tables"], "PASS", f"Đọc được {total} bảng."))
    return done(True, tables=[
        {"schema": t["schema"], "table": t["table"], "columns": t["columns"]} for t in disc["tables"]
    ], table_total=total, table_count=total)


def refuse_reserved_host(host: str, port: int) -> None:
    """Địa chỉ nội bộ của hạ tầng đám mây (169.254.x.x...) không bao giờ là máy chủ CSDL; CSDL trong mạng nội bộ vẫn hợp lệ."""
    if any(llm_mod._is_ip_blocked_metadata(str(a[4][0])) for a in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)):
        raise FieldError("host", "Địa chỉ này thuộc dải dành riêng của hạ tầng, không phải máy chủ CSDL.")


def refuse_reserved_dsn(params: dict[str, Any]) -> None:
    """DSN tự mang địa chỉ máy chủ (có thể nhiều địa chỉ, có thể là hostaddr) nên phải kiểm tra riêng."""
    for host in f"{params.get('host') or ''},{params.get('hostaddr') or ''}".split(","):
        if host and not host.startswith("/"):
            refuse_reserved_host(host, 0)


def default_schema(cfg: dict[str, Any], schema: str = "") -> str:
    """Schema thực dùng để tra metadata khi người dùng không chỉ định."""
    d = str(cfg.get("db_type") or "").lower()
    explicit = str(schema or cfg.get("schema") or "").strip()
    if explicit:
        return explicit
    if d in ("mysql_singlestore", "clickhouse"):
        return str(cfg.get("database") or "")
    return {"sqlite": "main", "duckdb": "main", "sqlserver": "dbo", "oracle": str(cfg.get("username") or "").upper()}.get(d, "public")


def describe_table(connector: Any, cfg: dict[str, Any], table: str, *, schema: str = "", partition_col: str = "") -> dict[str, Any]:
    """Đọc cột thật của bảng và kỳ dữ liệu mới nhất. `reachable=False` khi không mở được nguồn."""
    db_type = str(cfg.get("db_type") or "").lower()
    adapter = db_adapters.get_adapter(db_type)
    secret = cfg.get(RUNTIME_SECRET_KEY)
    timeout_s = max(0.5, min(30.0, float(cfg.get("query_timeout_s", 5.0))))
    sch = default_schema(cfg, schema)
    try:
        con = (connector._open_sqlite_readonly(cfg["path"], timeout_s) if db_type == "sqlite"
               else connector._open_remote_readonly_connection(db_type, cfg, timeout_s))
    except Exception as exc:
        field, cause = explain_failure(exc)
        return {"reachable": False, "exists": False, "columns": [], "cause": cause, "technical_detail": safe_technical_detail(exc, secret)}
    with closing(con):
        try:
            snap = sp12_col._table_schema_snapshot(con, sp12_col.normalize_dialect(db_type), adapter, table, sch)
            cols = [{"name": k, "type": v["base_type"], "nullable": v["nullable"]} for k, v in snap.items()]
            latest = None
            if partition_col and partition_col in snap:
                qt = adapter.qualified_table(sch if db_type != "sqlite" else "", table)
                latest = _fetch_one(con, f"SELECT MAX({sp12_col.qid_checked(partition_col, adapter, 'partition_col')}) FROM {qt}")
        except Exception as exc:
            return {"reachable": False, "exists": False, "columns": [], "cause": "Không đọc được cấu trúc bảng.",
                    "technical_detail": safe_technical_detail(exc, secret)}
    return {"reachable": True, "exists": bool(cols), "columns": cols, "schema": sch,
            "latest_period": str(latest)[:10] if latest is not None else None}
