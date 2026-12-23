# SP-07 — Tài Liệu Tích Hợp OpenMetadata (REST API, OIDC, Sync & Deep Links)

**Phạm vi:** Agent 1 — OpenMetadata Integration
**Mã nguồn cốt lõi:**
- `datamind_deploy/openmetadata_adapter.py`
- `datamind_deploy/om_rest_iam_catalog.py`
- `datamind_deploy/om_workspace_server.py` (`build_production_om_catalog`, `/api/v2/openmetadata/sync`, `/api/v2/config/openmetadata/test`, `/api/v2/deeplink/resolve`)
- `datamind_deploy/om_spm05_service.py` (`_refresh_fixture_from_rest_catalog`, `sync_openmetadata`)
- `datamind_deploy/sp06_ai_gateway.py` (`build_om_deep_links`)

---

## 1. Luồng Kết Nối Runtime Tại Startup & Khi Vận Hành

1. **Khởi động (`om_workspace_server.py::build_production_om_catalog`):**
   - Khi chạy với `--production-mode` và cấu hình `OM_BASE_URL` (hoặc `--om-base-url`), máy chủ tự động khởi tạo `OpenMetadataAdapter` + `StdlibOIDCVerifier` + `OpenMetadataRestIamCatalog(production_mode=True)`.
   - Gọi `sync_all(include_lineage=True)` lúc khởi động và nạp trực tiếp danh mục `users`, `teams`, `roles`, `domains`, `tables`, `pipelines`, `dashboards`, `lineage` vào `SPM05OperatorService._refresh_fixture_from_rest_catalog()`.
   - Nếu lần đồng bộ đầu thất bại do mạng, tiến trình không crash nhưng `/readyz` trả HTTP `503 not_ready` cho đến khi đồng bộ thành công (không fallback về fixture demo!).
2. **Đồng bộ tại Runtime (`POST /api/v2/openmetadata/sync`):**
   - Yêu cầu quyền `manage_sync` (`Administrator` hoặc `Data Platform Ops`).
   - Hỗ trợ **TTL Cache** (`cache_ttl_s`, mặc định `60s`): khi `force=false` và dữ liệu còn mới, trả `sync_mode="cache_hit"` mà không gọi lại OM.
   - Hỗ trợ **Đồng bộ tăng dần (`incremental=true`)**: gửi `updatedAfter=<last_sync_cursor_ms>` tới `/api/v1/tables`, hợp nhất các bảng mới/thay đổi và cập nhật lineage mà không xóa các thực thể chưa thay đổi.
   - Hỗ trợ **Retry có Backoff (`OpenMetadataAdapter._req`)**: tự động thử lại tối đa `max_retries` lần với exponential backoff khi gặp HTTP `429`, `500`, `502`, `503`, `504` hoặc `URLError`; **không bao giờ retry** lỗi `400`, `401`, `403`, `404` và luôn đóng socket `exc.close()` tránh rò rỉ tài nguyên.

---

## 2. Xác Thực OIDC & Kiểm Quyền Phía Backend

- **Không dùng `X-DQ-Actor` (R-14):** Mọi request dùng `Authorization: Bearer <token>`.
- **Chế độ Production (`production_mode=True`):**
  - Tắt hoàn toàn danh sách chuyển đổi danh tính demo (`allow_demo_switch: False`, `identities: []`).
  - `StdlibOIDCVerifier` kiểm tra chữ ký HS256, `exp`, `nbf`, `iss`, `aud`, chặn cứng `alg=none`, kiểm tra danh sách thu hồi `jti` và `sub`.
  - Lưu ý minh bạch: xác thực chữ ký bất đối xứng `RS256`/`ES256` qua JWKS trên môi trường DEV thực cần reverse proxy OIDC (`OAuth2-Proxy`/`Envoy`) hoặc `PyJWT+cryptography` ở tầng triển khai (được ghi rõ là `BLOCKED` cho tới khi có môi trường DEV).
- **Default-Deny:** Mọi tài khoản OIDC chưa có trong OpenMetadata, user bị deactivate, role không nằm trong `role_map`, hoặc truy cập tài sản ngoài phạm vi domain đều bị từ chối HTTP `401`/`403`.

---

## 3. Xử Lý Multi-Owner, Owner Nghỉ Việc & Thiếu Owner

Trong cả `OpenMetadataRestIamCatalog` và `SP07MonitoringScheduler._resolve_owner_routing`:
- **`MULTI_OWNER_ACTIVE`:** Chuẩn hóa cả mảng `owners[]` (OM 1.5+) lẫn trường `owner` cũ (OM <=1.4); chọn owner đang hoạt động đầu tiên làm người phụ trách mặc định và giữ đủ danh sách owner trên hồ sơ.
- **`INACTIVE_OWNER_ONLY`:** Phát hiện owner đã ngừng hoạt động/bị thu hồi quyền -> không giao cho tài khoản đã khóa, tự động định tuyến sang hàng đợi đội (`team_id`) và gắn cảnh báo rõ trên sự cố.
- **`MISSING_OWNER`:** Tài sản chưa có owner trên OpenMetadata -> định tuyến sang hàng đợi đội/quản trị và hiển thị nổi bật trong mục **4. Domain, Tài sản & Owner** để Data Steward xử lý trên OpenMetadata (R-27).

---

## 4. Deep Link Hai Chiều OpenMetadata ↔ EW

- **EW → OpenMetadata (`build_om_deep_links`):**
  - Tự động điều chỉnh đường dẫn theo phiên bản OM: `OM >= 1.3` trỏ `/table/{fqn}/profiler/data-quality` & `/incident-manager`; `OM 1.2` trỏ `/table/{fqn}/profiler`.
  - Gắn nhãn rõ `CONFIGURED_OPENMETADATA_URL` khi đã cấu hình `OM_BASE_URL` hoặc `TEMPLATE_OFFLINE_PLACEHOLDER` khi chạy offline.
- **OpenMetadata → EW (`GET /api/v2/deeplink/resolve`):**
  - Kiểm tra quyền phía backend trước khi cho phép chuyển tới `incident_detail` hoặc `asset_detail` (`401`/`403` nếu không đủ quyền hoặc ngoài domain).
