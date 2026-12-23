# SP-11 — Hướng Dẫn Tích Hợp OpenMetadata-First & Preflight (Agent 4)

> **Mã nguồn chính:** `datamind_deploy/sp11_om_preflight.py`, `datamind_deploy/om_rest_iam_catalog.py`, `datamind_deploy/openmetadata_adapter.py`  
> **Kiểm thử:** `datamind_deploy/test_sp11_om_preflight.py` (4/4 PASS)

---

## 1. Kiến trúc OpenMetadata-First
- **OpenMetadata là nguồn sự thật (Source of Truth)** cho: User, Team, Role, Domain, Owner (kể cả multi-owner `owners[]`), Database, Schema, Table, Column, Pipeline, Dashboard, Lineage 2 chiều.
- **EW Engine** chỉ đọc bản sao chỉ đọc metadata và ghi ngược kết quả TestCase/Task/Incident khi có ủy quyền; **không tạo hệ thống tài khoản/mật khẩu cục bộ** ở chế độ Production (`production_mode=True`).

## 2. Cấu hình kết nối bắt buộc

| Tham số | Biến môi trường / Khóa | Quy tắc kiểm tra trong `sp11_om_preflight.py` |
|---|---|---|
| Base URL | `OM_BASE_URL` | Bắt buộc `http://` (loopback) hoặc `https://` (DEV/PROD); chặn gọi ngoài loopback nếu chưa bật `--allow-external` |
| API Version | `OM_API_VERSION` | Hỗ trợ `v1` (`/api/v1`) |
| Auth Provider | `OM_AUTH_PROVIDER` | `oidc`, `jwt_bot`, hoặc `saml_oidc_proxy` |
| OIDC Issuer / Audience / JWKS | `OM_OIDC_ISSUER`, `OM_OIDC_AUDIENCE`, `OM_OIDC_JWKS_URI` | Bắt buộc issuer & audience khi dùng OIDC; kiểm tra JWKS endpoint trả `keys[] > 0` |
| Bot Token Reference | `bot_token_ref = "env:OM_BOT_TOKEN"` | **Bắt buộc dạng `env:<TEN_BIEN>`** — từ chối mọi JWT/token trần (`R-24`) |
| Credential Rotation | `credential_rotation_max_days` (mặc định 90 ngày) | Cảnh báo `ROTATION_OVERDUE` nếu `credential_last_rotated_at` vượt hạn |
| Incremental Sync | `incremental_sync_enabled=True` | Kiểm tra endpoint `/api/v1/tables?updatedAfter=<epoch_ms>` và phân trang `paging.after` |
| Retry & Audit | `sync_retry_max_attempts=3` | Tự thử lại khi HTTP `429/500/502/503/504`/timeout kèm nhật ký kiểm toán `sync_audit[]` |
| Role Mapping (`Q-26`) | `OM_TO_EW_ROLE_MAP` | Ánh xạ cấu hình mở, **chưa chốt cứng `Q-26`** — không tự nâng quyền |

## 3. Ma trận tương thích phiên bản OpenMetadata

| Phiên bản OM | Trạng thái tương thích | Ghi chú vận hành |
|---|---|---|
| `< 1.3.0` | `UNSUPPORTED` | Không tương thích hợp đồng REST v1 / domains / lineage |
| `1.3.x` | `SUPPORTED_WITH_WARNINGS` | Hỗ trợ legacy `owner` đơn lẻ; khuyến nghị nâng lên `1.5.x+` |
| `1.4.x` – `1.6.x` | **`SUPPORTED`** | Khuyến nghị **`1.5.x`**, hỗ trợ đủ `owners[]`, `domains`, `lineage`, `updatedAfter` |
| `1.7.x+` | `SUPPORTED_WITH_WARNINGS` | Cần chạy lại `sp11_om_preflight.py` trước khi bật Production |

## 4. Cách chạy trình kiểm tra trước tích hợp (`sp11_om_preflight.py`)

```bash
# 1. Chế độ Dry-Run an toàn (0 kết nối mạng — mặc định)
python datamind_deploy/sp11_om_preflight.py \
  --om-base-url https://openmetadata.internal.example:8585 \
  --api-version v1 \
  --auth-provider oidc \
  --oidc-issuer https://idp.internal.example/realms/datamind \
  --oidc-audience ew-dq-workspace \
  --bot-token-ref env:OM_BOT_TOKEN \
  --expected-version 1.5.4

# 2. Chế độ Live Probe trên cụm OpenMetadata DEV (CHỈ chạy khi đã được cấp phép!)
export OM_BOT_TOKEN="<from-secret-manager>"
python datamind_deploy/sp11_om_preflight.py \
  --om-base-url https://om-dev.datamind.internal:8585 \
  --oidc-jwks-uri https://idp-dev.datamind.internal/realms/datamind/protocol/openid-connect/certs \
  --live-probe --allow-external
```

> **Trạng thái xác minh hiện tại:** Đã kiểm chứng đầy đủ qua **dry-run (0 network calls)** và **loopback HTTP mock (`127.0.0.1`)** gồm retry HTTP 503 -> 200, JWKS, Users/Teams/Roles/Domains/Tables, Lineage & Incremental sync. Kết nối lên máy chủ **OpenMetadata DEV thật** giữ trạng thái **`UNVERIFIED_ON_LIVE_OM`**.
