# SP-19 — Kế hoạch Thực thi Tích hợp OpenMetadata thật trên Môi trường DEV

> **Trạng thái:** **KẾ HOẠCH CHỜ PHÊ DUYỆT — CHƯA TRIỂN KHAI MÃ NGUỒN SP-19**  
> **Phạm vi tài liệu:** Tài liệu thiết kế và điều phối triển khai cho Agent 3 (OpenMetadata Integration Architect). Không dựng môi trường, không gọi OpenMetadata thật, không yêu cầu token ở bước này.  
> **Cơ sở mã nguồn đã đối chiếu:**
> - [`datamind_deploy/openmetadata_adapter.py`](../datamind_deploy/openmetadata_adapter.py)
> - [`datamind_deploy/om_rest_iam_catalog.py`](../datamind_deploy/om_rest_iam_catalog.py)
> - [`datamind_deploy/om_spm05_iam.py`](../datamind_deploy/om_spm05_iam.py)
> - [`datamind_deploy/sp11_om_preflight.py`](../datamind_deploy/sp11_om_preflight.py)
> - [`datamind_deploy/sp17_om_source_import.py`](../datamind_deploy/sp17_om_source_import.py)
> - [`datamind_deploy/sp06_ai_gateway.py`](../datamind_deploy/sp06_ai_gateway.py)
> - [`datamind_deploy/om_workspace_server.py`](../datamind_deploy/om_workspace_server.py)
> - [`deploy/docker/compose.dev.yml`](../deploy/docker/compose.dev.yml)
> - [`docs/SP07_OPENMETADATA_INTEGRATION.md`](SP07_OPENMETADATA_INTEGRATION.md), [`docs/SP11_OPENMETADATA_SETUP.md`](SP11_OPENMETADATA_SETUP.md), [`docs/SP17_OM_SOURCE_IMPORT.md`](SP17_OM_SOURCE_IMPORT.md)

---

## 1. Phiên bản OpenMetadata cần hỗ trợ

Tham chiếu `OM_VERSION_COMPATIBILITY` trong `sp11_om_preflight.py`:

| Dải phiên bản | Trạng thái | Lưu ý kỹ thuật khi triển khai SP-19 |
|---|---|---|
| `< 1.3.0` | `UNSUPPORTED` | Không tương thích đầy đủ REST v1, `domains`, `lineage` và `incident-manager` |
| `1.3.x` | `SUPPORTED_WITH_WARNINGS` | Chỉ có `owner` đơn lẻ; cần fallback tương thích `_normalize_owners()` |
| **`1.4.x` – `1.6.x`** | **`SUPPORTED` (khuyến nghị `1.5.x`)** | Hỗ trợ đầy đủ REST v1 (`/api/v1`), multi-owner `owners[]`, `domains`, `lineage`, `updatedAfter`, `/system/version` |
| `>= 1.7.x` | `SUPPORTED_WITH_WARNINGS` | Phải chạy `sp11_om_preflight.py --live-probe` xác nhận schema REST trước khi bật |

**Nguyên tắc kiểm tra:** Toàn bộ đường dẫn REST đã tập trung tại `OM_API_PATHS` trong `openmetadata_adapter.py`. Khi đối chiếu phiên bản DEV thật, mọi khác biệt endpoint chỉ sửa tại `OM_API_PATHS` (không rải chuỗi URL trong code).

---

## 2. Cấu hình kết nối qua UI quản trị

**Hiện trạng:**
- Đã có API `POST /api/v2/config/openmetadata/test` và `POST /api/v2/openmetadata/sync`.
- Chưa có màn hình CRUD đầy đủ cho cấu hình OpenMetadata ngay trên UI quản trị (hiện cấu hình qua biến môi trường `OM_BASE_URL`, `OM_BOT_TOKEN`, `OM_API_VERSION`, `DQ_OIDC_ISSUER`, `DQ_OIDC_AUDIENCE`).

**Kế hoạch SP-19 (chỉ `Administrator` / `manage_governance`):**
- Thêm tab **Kết nối OpenMetadata** trong khu vực **Quản trị hệ thống (`/#/governance`)** hiển thị:
  - `om_base_url` (bắt buộc `https://` ở DEV/PROD; chỉ cho phép `http://` ở loopback lab)
  - `api_version` (mặc định `v1`)
  - `auth_provider` (`oidc`, `jwt_bot`, `saml_oidc_proxy`)
  - `oidc_issuer`, `oidc_audience`, `oidc_jwks_uri`
  - `bot_token_ref` (**chỉ lưu dạng tham chiếu `env:<TEN_BIEN>`**, chặn tuyệt đối JWT/token thô theo `R-24`)
  - `cache_ttl_s`, `sync_interval_s`, `sync_retry_max_attempts`, `credential_rotation_max_days`
  - Nút **Kiểm tra trước (Preflight)** gọi `sp11_om_preflight.py` logic và nút **Đồng bộ thử** (không tự kích hoạt ghi ngược lên OM).
- Mọi thay đổi cấu hình ghi audit qua `ConfigStore._audit` (`R-30`) và **không** trả giá trị secret thô ra API (`R-24`).

---

## 3. Xác thực và quản lý bí mật

- **Bot token (dịch vụ → OpenMetadata):**
  - Đọc từ biến môi trường (`OM_BOT_TOKEN` hoặc `OM_JWT_TOKEN`), nạp qua Secret Manager / Docker env / systemd `EnvironmentFile` (`chmod 600`).
  - Áp dụng bot tài khoản riêng **ít quyền nhất (read-only metadata + dataQuality chỉ khi được duyệt `DEC-SPEC-02`)**, quay vòng định kỳ (tham chiếu `credential_rotation_max_days`, mặc định 90 ngày — chờ quản trị viên chốt).
- **Người dùng → EW Workspace (OIDC/JWT):**
  - Không dùng `X-DQ-Actor` (`R-14`). Mọi request mang `Authorization: Bearer <token>`.
  - **Khoảng trống hiện tại cần chốt trong SP-19:** `StdlibOIDCVerifier` trong `om_rest_iam_catalog.py` mới hỗ trợ chữ ký đối xứng **HS256** (do ràng buộc stdlib `R-01`). Trên OpenMetadata/IdP DEV thật thường dùng **RS256/ES256 qua JWKS**.
  - **2 phương án được đề xuất để quản trị viên chọn (chưa tự quyết):**
    1. *(Khuyến nghị — giữ lõi stdlib)* Đặt reverse proxy OIDC (`OAuth2-Proxy` / `Envoy` / `Kong`) xác thực RS256/ES256 qua JWKS ở biên, sau đó chuyển claim đã xác minh hoặc HS256 nội bộ tới EW.
    2. *(Chỉ khi được chấp thuận ngoại lệ `R-01`/`R-02`)* Bổ sung `PyJWT[crypto]` vào `datamind_deploy/requirements.txt` để import muộn kiểm tra JWKS/RS256 trực tiếp trong `datamind_deploy/`.
- **Mặc định an toàn:** Token hết hạn, sai `iss`/`aud`, `alg=none`, user đã thu hồi (`jti`/`sub`), hoặc `production_mode=True` thiếu OM → **từ chối `401`/`403`**, `/readyz` trả `503`. Tuyệt đối không fallback sang tài khoản demo.

---

## 4. Đồng bộ Users, Teams, Roles và Owners

Dựa trên `OpenMetadataRestIamCatalog.sync_all()` (`om_rest_iam_catalog.py`):

- **Phân trang đầy đủ:** dùng `paging.after` với `page_size=100` (cấu hình được), không cắt ở trang đầu.
- **Users:** chuẩn hóa `name`/`id`/`email`, trạng thái hoạt động `active = (not deleted) and (isActive is not False)`. Không lưu mật khẩu.
- **Teams:** ánh xạ `team_id`, `om_id`, `name`, `domain`, danh sách thành viên `users[]`.
- **Roles:** giữ nguyên `om_roles` và `policies` gốc từ OM để audit; ánh xạ sang vai trò EW thông qua `OM_TO_EW_ROLE_MAP` (xem mục 6).
- **Owners (3 trạng thái rõ ràng):**
  - `ACTIVE_OWNER` / `MULTI_OWNER_ACTIVE`: chuẩn hóa cả mảng `owners[]` (OM >=1.4) và trường `owner` cũ (OM 1.3). Giữ đủ danh sách owner trên hồ sơ, chọn owner đang hoạt động đầu tiên làm người phụ trách mặc định.
  - `INACTIVE_OWNER_ONLY`: **không** giao sự cố cho tài khoản đã nghỉ/bị khóa; chuyển về hàng đợi đội (`team_id`) kèm cờ cảnh báo owner ngừng hoạt động.
  - `MISSING_OWNER`: **không** tự gán cá nhân mặc định (`R-17`); định tuyến về hàng đợi đội/steward để xử lý trực tiếp trên OpenMetadata (`R-27`).

---

## 5. Đồng bộ Database Service, Database, Schema, Table, Column và Lineage

- **Phân cấp đầy đủ:** sử dụng các endpoint trong `OM_API_PATHS`:
  - `/services/databaseServices`
  - `/databases`
  - `/databaseSchemas`
  - `/tables` (kèm `columns`, `tags`, `domain`/`domains`, `owners`)
  - `/pipelines` và `/dashboards` (chịu lỗi mềm `404` nếu cụm OM chưa bật)
  - `/lineage/table/name/{fqn}` với `upstream_depth=3`, `downstream_depth=3` (cấu hình được)
- **Tối ưu SP-19 trên dữ liệu lớn:**
  - Giới hạn `database_schema` hoặc danh sách service được phép nhập để tránh quét toàn bộ catalog doanh nghiệp trong chu kỳ đầu.
  - Tách riêng batch đồng bộ lineage có giới hạn concurrency/timeout và cache TTL (`cache_ttl_s`, mặc định 60s) để tránh tạo tải lên OpenMetadata.
  - Lưu bền vững bản sao metadata chỉ đọc trong PostgreSQL 16 (hiện `OpenMetadataRestIamCatalog` giữ cache trong bộ nhớ — SP-19 sẽ bổ sung bảng snapshot + cursor để phục hồi tức thời sau restart mà vẫn giữ `/readyz` fail-closed khi chưa từng sync).

---

## 6. Mapping quyền OpenMetadata sang EW

> **Lưu ý chính sách (`Q-26` chưa chốt chính thức):** Bảng dưới đây là ánh xạ mặc định cấu hình mở trong `OM_TO_EW_ROLE_MAP` (`om_rest_iam_catalog.py`), **không tự nâng quyền** và cần Data Governance / Quản trị viên xác nhận trước khi bật ở PROD.

| Role trên OpenMetadata | Vai trò EW (`om_spm05_iam.py`) | Quyền chính |
|---|---|---|
| `Admin` / `Administrator` | `Administrator` | Toàn quyền cấu hình, quản trị nguồn (`manage_governance`), sync, duyệt/thực thi |
| `DataPlatformOps` / `Data Platform Ops` | `Data Platform Ops` | Vận hành sự cố, chạy Dry-Run, thực thi/đối soát (`execute_plan`), `manage_sync`, xem governance |
| `DataOwner` / `Data Owner` | `Data Owner` | Phê duyệt/từ chối phương án (`approve_plan`/`reject_plan`), xác minh phục hồi, đóng sự cố, xác nhận Tier |
| `DataEngineer` / `Data Engineer` | `Data Engineer` | Xử lý sự cố, đề xuất/mô phỏng phương án, cấu hình monitor (`configure_monitor`), đo lại |
| `DataSteward` / `Data Steward` | `Data Steward` | Cấu hình monitor, đề xuất phương án, quản lý ngoại lệ, xác minh phục hồi |
| `DataConsumer` / `Manager` | `Manager` | Chỉ đọc (`view_*`), xem KPI/SLA/audit; bị chặn `403` với mọi thao tác ghi |
| Role lạ / không ánh xạ / rỗng | `NoAccess` | **Default-Deny (`403`)** |

**Phạm vi Domain:**
- User không phải `Administrator` nếu không có domain/team gắn domain sẽ nhận danh sách `domains=[]` và **không** tự nhận `["*"]`.
- Mọi kiểm tra quyền diễn ra ở backend trên từng request (`R-14`).

---

## 7. Đồng bộ đầy đủ, gia tăng và xử lý xóa

1. **Full Sync (`sync_all`):**
   - Chạy khi startup, khi thiếu `last_sync_cursor_ms`, hoặc khi admin bấm đồng bộ toàn phần (`force=true`).
   - Sử dụng staging dict (`new_domains`, `new_users`, `new_tables`, ...) và chỉ hoán đổi nguyên tử sau khi toàn bộ trang tải xong — tránh ghi đè nửa vời khi mạng lỗi giữa chừng.
2. **Incremental Sync (`sync_incremental`):**
   - Gọi `/api/v1/tables?updatedAfter=<last_sync_cursor_ms>` cùng phân trang `paging.after`.
   - SP-19 cần bổ sung cursor tăng dần riêng cho `users`/`teams`/`pipelines`/`dashboards` và lưu cursor bền vững vào PostgreSQL 16 (không chỉ trong RAM) kèm retry/backoff khi HTTP `429/500/502/503/504`.
3. **Xử lý thực thể bị xóa / đổi tên trên OpenMetadata (Tombstone an toàn):**
   - Dựa trên khóa ổn định `UNIQUE(om_instance, om_entity_id)` trong `sp17_om_source_mapping`:
     - **Đổi tên (`RENAME_DETECTED`):** phát hiện cùng `om_entity_id` nhưng đổi `fqn`, yêu cầu admin xác nhận qua luồng Preview → Commit của SP-17.
     - **Bị xóa / `deleted=true` trên OM:** đánh dấu `catalog_status='DELETED_IN_OM'` (tombstone), **tuyệt đối không tự xóa** monitor, sự cố, bằng chứng hoặc lịch sử audit trong EW (`R-27`).
     - **User bị `deleted=true` / `isActive=false`:** thu hồi quyền truy cập ngay sau lần sync, chuyển sự cố đang giao sang hàng đợi đội.

---

## 8. Phân biệt metadata connection với credential truy vấn dữ liệu nguồn

Nguyên tắc bắt buộc từ `R-24` và `SP-17` (`sp17_om_source_import.py`):

| Tiêu chí | Metadata Connection (OpenMetadata) | Data Source Credential (EW Collector) |
|---|---|---|
| Mục đích | Đọc catalog (service, database, schema, table, column, lineage, user, team, owner) | Chạy truy vấn `SELECT` chỉ đọc thu metric DQ |
| Nơi lưu gốc | OpenMetadata (EW chỉ lưu `OM_BASE_URL` và `env:OM_BOT_TOKEN`) | PostgreSQL / ConfigStore của EW, **chỉ lưu tên biến môi trường** (`password_env`, `dsn_env`) |
| Chính sách nhập từ OM | **Cấm đọc/sao chép** trường `connection.config` chứa mật khẩu/token từ phản hồi OM | Admin EW khai báo tài khoản DB read-only riêng và liên kết vào `sp17_om_source_mapping` |
| Khi sửa đích kết nối | Đổi `OM_BASE_URL` bắt buộc chạy lại preflight | `config_fingerprint` (SHA-256) thay đổi → tự động vô hiệu hóa `last_verified_at` cũ |
| Hiển thị theo vai trò | Không trả token cho bất kỳ vai trò nào | Ẩn `host`, `path`, `username`, `password_env`, `dsn_env` khỏi vai trò thiếu `manage_governance` |

---

## 9. Mapping monitor và sự cố sang OpenMetadata

Tuân thủ **`CON-06`**, **`DEC-SPEC-01/02`**, **`R-25`** và **`R-27`**:

- **Chiều đọc (mặc định SP-19 giai đoạn 1 — read-only metadata):**
  - Đọc custom properties (`OM_PROPERTY_MAP` trong `openmetadata_adapter.py`: `dq_scan_mode`, `dq_period_grain`, `dq_deadline`, `dq_settle_window_min`, `dq_timezone`, `dq_c_*`, ...) và `tags` để suy ra Tier & lịch kiểm tra.
  - Bản gốc đặc tả nằm ở OpenMetadata (`DEC-SPEC-01`).
- **Chiều ghi ngược (CHỈ bật khi steward/owner phê duyệt — `DEC-SPEC-02`, mặc định tắt/dry-run):**
  - Ánh xạ 1 monitor EW ↔ 1 TestCase FQN trên OpenMetadata (`/dataQuality/testCases`).
  - Kết quả đo tổng hợp (`observed`, `expected`, `threshold`, `Success`/`Failed`) đi qua `preview_test_result()` (`CON-06`), **chặn tuyệt đối gửi PII thô hoặc mẫu dòng dữ liệu** (`R-25`).
  - Trạng thái `WARN`, `SKIP`, `SHADOW`, `INSUFFICIENT_DATA`, `UNKNOWN` **giữ cục bộ**, không suy diễn thành `Success` hoặc `Failed` ngoài chính sách SP-01.
  - Sự cố `EW` đồng bộ bằng `outbox` có idempotency key và fencing token; không ghi đè trạng thái mới bằng sự kiện cũ đến muộn.

---

## 10. Deep link hai chiều

Dựa trên `build_om_deep_links()` (`sp06_ai_gateway.py`) và `GET /api/v2/deeplink/resolve` (`om_workspace_server.py`):

- **EW → OpenMetadata:**
  - Table: `{OM_BASE_URL}/table/{fqn}`
  - Lineage: `{OM_BASE_URL}/table/{fqn}/lineage`
  - Data Quality (OM >= 1.3): `{OM_BASE_URL}/table/{fqn}/profiler/data-quality` (OM 1.2 fallback `/profiler`)
  - Incident Manager (OM >= 1.3): `{OM_BASE_URL}/incident-manager`
  - Gắn nhãn nguồn URL (`CONFIGURED_OPENMETADATA_URL` vs `TEMPLATE_OFFLINE_PLACEHOLDER`).
- **OpenMetadata → EW:**
  - URL chuẩn: `{EW_BASE_URL}/#/incident/{incident_id}?source=openmetadata&asset_fqn={fqn}` (hoặc `#/asset/{fqn}`).
  - Endpoint `/api/v2/deeplink/resolve` bắt buộc kiểm tra xác thực OIDC và quyền domain phía server (`401`/`403`) trước khi chuyển hướng.

---

## 11. Kế hoạch triển khai máy chủ DEV

Dựa trên `deploy/docker/compose.dev.yml` và kết quả kiểm chứng CI `sp13-postgres`:

| Giai đoạn | Hạng mục | Rủi ro / Kiểm soát |
|---|---|---|
| **G1 — Preflight mạng & hợp đồng REST** | Chạy `sp11_om_preflight.py --live-probe --allow-external` tới OM DEV (chỉ GET read-only) | Không ghi gì vào OM; xác minh `/system/version`, JWKS, phân trang, `updatedAfter` |
| **G2 — Khởi động stack DEV** | `compose.dev.yml` với PostgreSQL 16 + `web` + `scheduler` + `outbox-worker` + reverse proxy OIDC (`OAuth2-Proxy`/TLS) | Tắt demo (`EW_PRODUCTION_MODE=true`), `EW_STORAGE_BACKEND=postgresql`, `EW_NOTIFICATION_DRY_RUN=true` |
| **G3 — Đồng bộ Catalog chỉ đọc** | Chạy `sync_all` cho 1 service/schema pilot, kiểm tra `/readyz` == `200` và owner health | Không bật ghi ngược TestCase/Incident cho tới khi qua nghiệm thu G4 |
| **G4 — Kiểm thử SP-17 Source Import & Monitor** | Preview → Commit 3–5 bảng thật trên UI `/#/sources`, liên kết tài khoản DB read-only, chạy monitor ở chế độ `SHADOW` | Kiểm tra không lộ `connection.config` hay mật khẩu |
| **G5 — Nghiệm thu liên vai & Ghi ngược (tùy chọn)** | Kiểm thử Admin/DE/Owner/Ops/Manager bằng tài khoản OIDC thật; bật ghi ngược 1 TestCase pilot nếu được duyệt `DEC-SPEC-02` | Theo dõi `outbox` và log kiểm toán |

**Biến môi trường chính trên DEV:** `EW_PRODUCTION_MODE`, `EW_STORAGE_BACKEND`, `EW_NOTIFICATION_DRY_RUN`, `DQ_PG_DSN`, `EW_PG_PASSWORD`, `OM_BASE_URL`, `OM_BOT_TOKEN`, `DQ_OIDC_ISSUER`, `DQ_OIDC_AUDIENCE`, `DQ_OIDC_HS256_SECRET` (hoặc cấu hình OIDC proxy), `DQ_PII_SALT`, `EW_AI_VAULT_MASTER_KEY`.

---

## 12. Checklist thông tin cần quản trị viên cung cấp

> *(Không gửi token/mật khẩu qua chat hoặc commit vào Git; chỉ cung cấp tên biến môi trường và kênh nạp bí mật an toàn.)*

| STT | Hạng mục | Ví dụ / Định dạng cần cung cấp | Bắt buộc cho SP-19 |
|---|---|---|---|
| 1 | **OpenMetadata Base URL (DEV)** | `https://om-dev.<domain>/api/v1` (kèm xác nhận firewall từ máy chủ EW DEV) | Bắt buộc |
| 2 | **Phiên bản OpenMetadata thực tế** | Ví dụ `1.5.4` | Bắt buộc |
| 3 | **Tên tài khoản Bot (read-only) & tên biến môi trường chứa token** | Ví dụ `ew-dq-reader-bot`, biến `OM_BOT_TOKEN` (cách nhận qua Vault/Secret Manager) | Bắt buộc |
| 4 | **Chính sách OIDC / IdP** | Issuer URL, Audience, JWKS URI, thuật toán ký (`RS256`/`ES256`/`HS256`), quyết định dùng OAuth2-Proxy hay `PyJWT[crypto]` | Bắt buộc |
| 5 | **Xác nhận bảng mapping Role (`Q-26`)** | Danh sách tên role OM thực tế → vai trò EW (`Administrator`, `Data Platform Ops`, `Data Owner`, `Data Engineer`, `Data Steward`, `Manager`, `NoAccess`) | Bắt buộc |
| 6 | **Phạm vi Domain / Database Service / Schema pilot** | Ví dụ 1–2 service & schema để thử đồng bộ đầu tiên | Bắt buộc |
| 7 | **Tài khoản DB nguồn chỉ đọc cho EW Collector** | Host/port/db/schema + tên biến `password_env`/`dsn_env` (tách riêng khỏi OM metadata connection) | Bắt buộc để chạy DQ |
| 8 | **Kế hoạch URL EW DEV & TLS** | Ví dụ `https://ew-dev.<domain>` (cho redirect URI OIDC và deep link OM → EW) | Bắt buộc |
| 9 | **Phê duyệt ghi ngược TestCase/Incident (`DEC-SPEC-02`)** | `Chỉ đọc (khuyến nghị G1–G4)` hoặc `Cho phép ghi kết quả tổng hợp lên namespace pilot` | Tùy chọn |
| 10 | **Chu kỳ đồng bộ & thời hạn quay vòng token** | `sync_interval_s`, `cache_ttl_s`, `credential_rotation_max_days` (chờ chốt, không tự đặt cứng) | Khuyến nghị |
| 11 | **Môi trường LLM nội bộ (nếu kiểm thử AI thật)** | Endpoint + chính sách mạng (tuân thủ SP-12A/SP-15, không dùng key cá nhân) | Tùy chọn |

---

## 13. Tiêu chí nghiệm thu bằng OpenMetadata thật

Chỉ đánh dấu **SP-19 PASS** khi toàn bộ các bằng chứng sau được thu thập từ **cụm OpenMetadata DEV thật** (tuyệt đối không chấp nhận mock/loopback làm bằng chứng nghiệm thu):

1. `sp11_om_preflight.py --live-probe --allow-external` đạt `compatible=true`, tải được `/system/version`, JWKS và danh sách entities có phân trang.
2. `/readyz` trả HTTP `200` với `om_rest_catalog_connected=true`, `storage_backend="postgresql"`, `synthetic_source_active=false`.
3. Đăng nhập thật bằng ít nhất 4 vai trò (`Admin`, `Data Engineer`, `Data Owner`, `Manager/NoAccess`):
   - `Manager` bị chặn `403` khi gọi API ghi.
   - User ngoài domain bị chặn `403` khi mở sự cố hoặc deep link ngoài phạm vi.
   - User bị deactivate/xóa trên OM mất quyền ngay sau chu kỳ đồng bộ.
4. Đồng bộ đầy đủ & tăng dần (`sync_all` → sửa 1 bảng trên OM → `sync_incremental`) cập nhật đúng metadata, giữ nguyên bảng khác, không rò rỉ `connection.config` hay mật khẩu.
5. Xử lý owner đúng cho cả 3 trường hợp thực tế (hoặc fixture riêng trên OM DEV): `MULTI_OWNER_ACTIVE`, `INACTIVE_OWNER_ONLY`, `MISSING_OWNER`.
6. Thực thể bị xóa trên OM chuyển sang `catalog_status='DELETED_IN_OM'`, không xóa monitor/sự cố/lịch sử EW.
7. Luồng SP-17 Preview → Commit trên OM catalog thật tạo mapping bền vững trong PostgreSQL 16 sau khi restart cả 3 container (`web`, `scheduler`, `outbox`).
8. Deep link 2 chiều mở đúng trang bảng/lineage/DQ trên OM thật và quay về đúng sự cố trên EW có kiểm tra quyền.
9. (Nếu bật `DEC-SPEC-02`) ghi ngược 1 TestCase tổng hợp `CON-06` lên OM DEV, xác minh không chứa PII thô và có bản ghi audit + outbox đối chiếu.
10. Không có bí mật/token trong log container, response API, git diff hoặc ảnh chụp nghiệm thu.

---

## 14. Cơ chế rollback

| Tình huống | Thao tác rollback | Tác động dữ liệu |
|---|---|---|
| **Ghi ngược TestCase/Incident gây lỗi trên OM** | Tắt cờ ghi ngược (đưa về read-only metadata) và dừng `outbox-worker` | Không ảnh hưởng metadata gốc hoặc lịch sử EW |
| **Ánh xạ nguồn SP-17 sai đích** | Gọi `POST /api/v2/sources/mappings/{mapping_id}/rollback` (đưa monitor `ACTIVE` về `SHADOW` trước nếu cần) | Không xóa monitor hay dữ liệu đo cũ |
| **Phiên bản OM nâng cấp làm hỏng sync** | Giữ snapshot catalog hợp lệ cuối cùng trong PG16, chuyển sang `OM_READ_ONLY_DEGRADED` (tạm dừng incremental), khôi phục cấu hình `OM_API_PATHS` / version cũ | `/readyz` phản ánh rõ trạng thái suy giảm; không fallback demo |
| **Sự cố schema DB EW khi triển khai SP-19** | Chạy script backup PG16 + migration DOWN (`deploy/migrations/down/00x_*.sql`) theo đúng thứ tự ngược và quay về image tag SP-18.3 | Bảo toàn dữ liệu sao lưu; không mất audit sự cố cũ |
| **Lộ bot token / khóa OIDC** | Thu hồi token trên OM/IdP ngay lập tức, nạp token mới vào Secret Manager, khởi động lại container để xóa cache in-memory | Ghi audit sự cố bảo mật & xác nhận token cũ trả `401` |
