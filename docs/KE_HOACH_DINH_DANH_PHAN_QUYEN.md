# Phương án định danh, phân quyền và dữ liệu quyền truy cập cho dq_ew

Ngày lập: 15/12/2026. Commit rà soát: nhánh `claude/datamind-connect-*` trên nền `main` `f8df493`.

Liên quan: `docs/KE_HOACH_KET_NOI_DATAMIND.md` (CON-12, Q-19, Q-20), `docs/KE_HOACH_TEST_UI.md`.

## 1. Phạm vi

Tài liệu tách hai nhu cầu cùng dùng chung một mô hình "chủ thể" (principal):

| Mã | Nhu cầu | Mục đích |
|---|---|---|
| A | Định danh và phân quyền cho chính dq_ew | Ai đăng nhập, ai được sửa cấu hình, xử lý sự cố, nhận thông báo |
| B | Dữ liệu user và quyền của các hệ thống được giám sát | Đầu vào cho MET-28 (khối lượng truy cập), MET-29 (snapshot quyền) và các kiểm tra governance |

Nguyên tắc chung: dq_ew chạy độc lập được. Mọi nguồn user, quyền, kênh gửi đều cắm qua adapter; không nguồn nào là bắt buộc. Nguồn cụ thể trên Datamind được chọn sau (Q-19, Q-20).

## 2. Hiện trạng

| Hạng mục | Hiện trạng | Vị trí |
|---|---|---|
| Xác thực | Không có. Người thao tác lấy từ header `X-DQ-Actor` hoặc tham số `--default-actor`, thiếu thì ghi `unknown`. Header này do client tự gửi, không kiểm chứng | `live_lab/web_app.py` (`_actor`) |
| Phân quyền | Không có. Mọi API ghi (cấu hình, kết nối, kênh, chạy job, xử lý sự cố) mở cho mọi người gọi được | `live_lab/web_app.py` |
| Nhật ký | `cfg_audit_log` ghi actor, giá trị cũ/mới; có khôi phục | `live_lab/config_store.py` |
| Danh bạ user/nhóm | Không có bảng user, nhóm. Định tuyến thông báo dựa trên `owner` dạng chuỗi trong `cfg_tables` và `owner_pattern` trong `cfg_channels` | `config_store.py` |
| Owner từ catalog | `OpenMetadataAdapter` lấy tên owner đầu tiên của bảng | `datamind_deploy/openmetadata_adapter.py` |
| Snapshot quyền (MET-29) | Lab: đọc `db_grants_log`. SingleStore: `information_schema.TABLE_PRIVILEGES`. Payload dạng `{grantee: "quyền1,quyền2"}`, không chuẩn hóa chủ thể | `live_lab/collect_local.py`, `dq_ew/collect_s2.py` |
| Khối lượng truy cập (MET-28) | Lab: phân đoạn theo user × giờ, mã băm SHA-256 tên user (CFG-08) | `live_lab/collect_local.py` |

### Vấn đề

| ID | Vấn đề | Tác động |
|---|---|---|
| IAM-01 | Không xác thực; `X-DQ-Actor` giả mạo được | Nhật ký thao tác không có giá trị kiểm chứng |
| IAM-02 | Không phân quyền theo vai trò hay phạm vi bảng/domain | Người xem cũng sửa được ngưỡng, kết nối, kênh |
| IAM-03 | Không có danh bạ chủ thể; owner là chuỗi tự do | Không định tuyến được thông báo theo nhóm, không biết owner còn hoạt động hay không |
| IAM-04 | Collector, DAG Airflow gọi API không có định danh máy (service account) | Không phân biệt thao tác người và thao tác máy |
| IAM-05 | Snapshot quyền không chuẩn hóa: không có loại chủ thể, tài nguyên, nguồn hệ thống; không ánh xạ tài khoản CSDL với người | Chỉ phát hiện được "có thay đổi", không phát hiện được tài khoản mồ côi hay quyền vượt vai trò |

## 3. Tham chiếu mô hình độc lập, mã nguồn mở

| Dự án | Cách tổ chức | Điểm lấy cho dq_ew |
|---|---|---|
| Apache Airflow 3 | Auth manager là thành phần thay thế được (Simple, FAB, Keycloak); giao diện kiểm tra quyền theo loại tài nguyên và hành động | Tách lớp xác thực/phân quyền thành interface; bản mặc định đơn giản, bản doanh nghiệp cắm thêm |
| Apache Superset (Flask-AppBuilder) | Kiểu xác thực chọn bằng cấu hình: CSDL nội bộ, LDAP, OAuth/OIDC, `REMOTE_USER` (tin header của reverse proxy); vai trò cố định (Admin, Alpha, Gamma) cộng vai trò tùy biến | Nhiều kiểu xác thực chọn bằng cấu hình; chế độ header chỉ tin proxy đáng tin cậy |
| Grafana | Auth proxy, OAuth chung, LDAP; tổ chức, nhóm (team), RBAC; contact point và notification policy định tuyến theo nhãn | Mô hình định tuyến thông báo theo nhãn tách khỏi danh bạ |
| Prometheus Alertmanager | Cây route khớp nhãn → receiver; gom, ức chế (inhibition), tắt tạm (silence) | Định tuyến khai báo, không phụ thuộc nguồn user |
| OpenMetadata | Nhà cung cấp xác thực cấu hình được (basic, LDAP, OIDC, SAML); user, team phân cấp; role gồm policy, rule có điều kiện như `isOwner()`; bot có token riêng | Quyền theo điều kiện sở hữu tài nguyên; service account có token |
| DataHub | Đăng nhập OIDC, tạo user khi đăng nhập lần đầu (JIT) từ claim nhóm; policy theo tài nguyên và nhóm | JIT provisioning từ claim, không cần đồng bộ trước |
| Apache Ranger | Policy = tài nguyên + user/nhóm + quyền; usersync lấy user/nhóm từ LDAP, Unix hoặc file; audit tập trung | Mô hình chuẩn hóa snapshot quyền (nhu cầu B); usersync có nhiều nguồn cắm được |
| Keycloak | IdP tự host: OIDC, SAML, liên kết LDAP | Phương án IdP tự host nếu Datamind chưa có |
| SCIM 2.0 (RFC 7643, RFC 7644) | Chuẩn mở cho API cấp phát user/nhóm | Điểm nhận user/nhóm đẩy từ bất kỳ IdP nào hỗ trợ SCIM, không viết adapter riêng |
| Open Policy Agent | Policy viết bằng mã (Rego), tách khỏi ứng dụng | Phương án mở rộng khi luật phân quyền phức tạp; không cần ở pha đầu |

Mô tả trên theo tài liệu công khai của từng dự án; chưa đối chiếu phiên bản cụ thể.

## 4. Mô hình dữ liệu chung

| Bảng | Trường chính | Ghi chú |
|---|---|---|
| `iam_principal` | `id`, `type` (user / group / service), `external_id`, `source`, `display_name`, `email`, `status` (active / disabled), `attributes` (JSON), `synced_at` | Một người có thể có nhiều bản ghi từ nhiều nguồn; gộp qua `iam_identity_link` |
| `iam_identity_link` | `principal_id`, `system`, `account_name` | Ánh xạ tài khoản trên hệ thống nguồn (user CSDL, user Airflow...) với chủ thể |
| `iam_membership` | `group_id`, `member_id`, `source` | Nhóm lồng nhau được |
| `iam_role_binding` | `principal_id`, `role`, `scope_type` (global / domain / table / tier), `scope_value`, `source` | Quyền trong dq_ew |
| `iam_api_token` | `principal_id` (service), `token_hash`, `expires_at`, `scopes` | Lưu mã băm, không lưu token gốc |
| `ntf_contact` | `principal_id`, `channel_type`, `target`, `verified` | Kênh nhận của từng chủ thể/nhóm |
| `ntf_route` | `matchers` (priority, tier, domain, table, owner), `receiver` (principal/group/contact), `group_wait`, `repeat_interval`, `order` | Định tuyến theo nhãn, kiểu Alertmanager |
| `gov_grant_snapshot` | `source_system`, `principal_ref`, `principal_type`, `resource` (FQN), `privilege`, `granted_by`, `observed_for` | Chuẩn hóa MET-29 |
| `gov_access_agg` | `source_system`, `principal_hash`, `resource`, `hour`, `count` | Chuẩn hóa MET-28; chỉ lưu tổng hợp |

## 5. Phương án nhu cầu A: định danh và phân quyền của dq_ew

### 5.1 Xác thực: adapter `AuthProvider`

| Chế độ | Cách làm | Phụ thuộc | Dùng khi |
|---|---|---|---|
| `none` | Như hiện tại, chỉ cho bind `127.0.0.1` | Không | Lab trên máy cá nhân |
| `local` | Tài khoản trong `iam_principal`, mật khẩu băm PBKDF2 (`hashlib`), phiên bằng cookie ký HMAC | Thư viện chuẩn | Chạy độc lập, chưa có IdP |
| `trusted_header` | Reverse proxy (Envoy, oauth2-proxy) xác thực rồi gửi header user, nhóm; dq_ew chỉ nhận header từ dải IP proxy khai báo | Thư viện chuẩn | Có gateway xác thực sẵn |
| `oidc` | Authorization code + PKCE; xác minh chữ ký JWT; JIT tạo chủ thể từ claim, ánh xạ claim nhóm sang vai trò | Thư viện ngoài cho kiểm chữ ký JWT (tùy chọn) | Có IdP OIDC (Keycloak hoặc tương đương) |
| `ldap` | Bind kiểm mật khẩu, đọc nhóm | Thư viện ngoài (tùy chọn) | Có LDAP/AD |

Service account (collector, DAG Airflow, hệ thống gửi metric) dùng token Bearer trong `iam_api_token`, độc lập với chế độ xác thực người dùng.

### 5.2 Phân quyền: vai trò cộng phạm vi

| Vai trò | Hành động |
|---|---|
| `viewer` | Xem dashboard, sự cố, cấu hình |
| `operator` | `viewer` + tiếp nhận, giao, đóng sự cố, gắn nhãn |
| `steward` | `operator` + sửa monitor, tham số của bảng trong phạm vi; duyệt monitor đề xuất |
| `admin` | Toàn bộ, gồm `defaults`, kết nối, kênh, vai trò |
| `service:collector` | Chỉ gọi `push` và đọc cấu hình thu |
| `service:orchestrator` | Chỉ gọi `run`, `gate` |

- Phạm vi: `global`, `domain`, `tier`, `table`. Ví dụ `steward` trên domain `thue`.
- Điều kiện sở hữu: owner của bảng (từ bất kỳ nguồn danh bạ nào) được quyền `steward` trên bảng đó, kiểu `isOwner()` của OpenMetadata. Bật/tắt bằng cấu hình.
- Kiểm tra quyền đặt ở một hàm duy nhất `authorize(principal, action, resource)` gọi trước mọi API ghi. Luật lưu dạng dữ liệu, sau này thay được bằng OPA mà không sửa API.
- Mọi quyết định cho phép/từ chối của API ghi được ghi vào `cfg_audit_log` kèm chủ thể, chế độ xác thực, IP nguồn.

### 5.3 Nguồn danh bạ: adapter `DirectoryProvider`

| Adapter | Chiều | Ghi chú |
|---|---|---|
| `local` | Nhập tay trên UI, nhập/xuất CSV | Mặc định khi chạy độc lập |
| `scim` | Nguồn đẩy vào: dq_ew mở `/scim/v2/Users`, `/scim/v2/Groups` | Không cần viết adapter cho từng IdP |
| `oidc_jit` | Tạo/cập nhật khi người dùng đăng nhập | Không có danh sách trước khi đăng nhập |
| `ldap` | dq_ew kéo định kỳ | |
| `catalog` | Kéo user, team, owner từ catalog (OpenMetadata, DataHub...) qua `CatalogAdapter` | Dùng lại adapter đã có |
| `file` | Đọc file JSON/CSV theo lịch | Cho môi trường không mở API |

Nhiều nguồn chạy cùng lúc. Mỗi bản ghi giữ `source`. Thứ tự ưu tiên khi trùng thuộc tính là cấu hình (Q-23). Chủ thể biến mất khỏi nguồn được chuyển `disabled`, không xóa, để giữ lịch sử nhật ký.

### 5.4 Gửi thông báo: tách định tuyến khỏi danh bạ

1. Sự cố có nhãn: `priority`, `tier`, `domain`, `table`, `owner`, `monitor`.
2. `ntf_route` khớp nhãn theo thứ tự, trả receiver là chủ thể, nhóm hoặc contact.
3. Receiver là nhóm thì mở rộng theo `iam_membership`, lấy `ntf_contact` của từng thành viên.
4. Gửi qua `Notifier` đã có (webhook, SMTP, Kafka), có thể cắm thêm loại kênh; ghi nhật ký giao nhận.
5. Gom theo `group_wait`, nhắc lại theo `repeat_interval`; chuyển cấp (escalation) khi quá hạn tiếp nhận (ngưỡng: Chưa xác định).

`cfg_channels.owner_pattern` hiện có được chuyển thành một route.

### 5.5 Xuất dữ liệu user/quyền ra ngoài

- API đọc `GET /api/iam/principals`, `/api/iam/bindings` (yêu cầu `admin`).
- Sự kiện thay đổi vai trò, token, chủ thể phát qua webhook hoặc Kafka topic `dq.iam.events` để hệ thống SIEM/audit khác thu.

## 6. Phương án nhu cầu B: dữ liệu quyền và truy cập của hệ thống được giám sát

### 6.1 Hợp đồng nhận dữ liệu

Hai loại điểm đo mới, nhận qua `push` (HTTP, Kafka `dq.metrics.in` hoặc file) như metric khác:

| Metric | Payload | Ghi chú |
|---|---|---|
| `grant_snapshot` (chuẩn hóa) | Danh sách `{principal_ref, principal_type, resource, privilege, granted_by}` cho một `source_system` tại một `observed_for` | Thay payload `{grantee: quyền}` hiện tại; giữ tương thích bằng bộ chuyển đổi |
| `access_agg` | `{principal_hash, resource, hour, count}` | Chỉ số tổng hợp; mã băm theo CFG-08; không nhận log thô |

### 6.2 Adapter nguồn `GrantSource`, `AccessSource`

| Adapter | Nguồn | Trạng thái |
|---|---|---|
| `information_schema` | `TABLE_PRIVILEGES` / `role_table_grants` của MySQL, SingleStore, PostgreSQL... qua `db_adapters` | Đã có cho SingleStore; mở rộng theo dialect |
| `ranger` | API xuất policy của Apache Ranger | Khi nguồn dùng Ranger |
| `catalog` | Role, policy của catalog | Tùy chọn |
| `log_query` | Truy vấn đếm trên OpenSearch, Loki hoặc bảng audit | Nguồn cụ thể chờ Q-19 |
| `file` | File JSON do hệ thống khác xuất | Cho nguồn không cho kết nối trực tiếp |

### 6.3 Kiểm tra mới khi có danh bạ (A) và quyền (B)

| ID | Kiểm tra | Điều kiện FAIL | Mã liên quan |
|---|---|---|---|
| GOV-01 | Tài khoản mồ côi | Quyền cấp cho tài khoản không ánh xạ được với chủ thể nào trong danh bạ | MET-29 |
| GOV-02 | Quyền sau khi vô hiệu hóa | Chủ thể `disabled` vẫn còn quyền trên hệ thống nguồn | MET-29 |
| GOV-03 | Quyền trên bảng chứa dữ liệu cá nhân | Thêm quyền đọc trên bảng có tag PII cho chủ thể ngoài nhóm được phép | MET-29, MET-27 |
| GOV-04 | Truy cập bất thường | Giữ MAD theo giờ trong tuần như hiện có, thêm nhãn "tài khoản dịch vụ / người" để đặt ngưỡng riêng | MET-28 |

Danh sách nhóm được phép đọc dữ liệu cá nhân là thông tin nghiệp vụ, chưa xác định (Q-24).

## 7. Đánh đổi

| Lựa chọn | Phương án | Đánh đổi | Điều kiện chọn |
|---|---|---|---|
| Xác thực mặc định khi triển khai cụm | `trusted_header` qua Envoy | Không thêm thư viện; phụ thuộc cấu hình gateway, phải khóa dải IP proxy | Gateway đã có xác thực OIDC |
| | `oidc` trong dq_ew | Độc lập gateway; cần thư viện kiểm chữ ký JWT, trái nguyên tắc chỉ dùng thư viện chuẩn của lõi | Chưa có gateway xác thực; chấp nhận phụ thuộc tùy chọn |
| Nguồn danh bạ | SCIM nhận đẩy | Chuẩn mở, một điểm nhận cho mọi IdP; IdP phải hỗ trợ SCIM | IdP có SCIM |
| | Kéo từ LDAP/catalog | Không đòi hỏi IdP; phải viết adapter theo nguồn | IdP không có SCIM |
| Luật phân quyền | Bảng vai trò + phạm vi trong dq_ew | Đơn giản, đủ cho 6 vai trò | Pha đầu |
| | OPA | Linh hoạt, tách policy; thêm một dịch vụ để vận hành | Luật phức tạp hoặc dùng chung với hệ thống khác |

## 8. Kế hoạch

| Bước | Nội dung | Điều kiện hoàn thành |
|---|---|---|
| IAM-P1 | Bảng `iam_*`, hàm `authorize`, 6 vai trò, phạm vi; chế độ `none` và `local`; token service account; bỏ tin `X-DQ-Actor` khi không ở chế độ `none` | Test: `viewer` gọi API ghi bị từ chối 403; `steward` domain A không sửa được monitor domain B; collector chỉ gọi được `push` |
| IAM-P2 | Chế độ `trusted_header` có khóa dải IP proxy; ánh xạ nhóm trong header sang vai trò | Test: header từ IP ngoài dải bị bỏ qua |
| IAM-P3 | `DirectoryProvider`: `local`, `file`, `catalog`; điểm nhận SCIM | Test SCIM tạo, sửa, vô hiệu hóa user/nhóm theo RFC 7644; chủ thể biến mất khỏi nguồn chuyển `disabled` |
| IAM-P4 | `ntf_route`, `ntf_contact`; chuyển `owner_pattern` sang route; gom và nhắc lại | Test: P1 bảng domain A đến đúng thành viên nhóm owner; không gửi trùng trong `group_wait` |
| IAM-P5 | Chuẩn hóa `grant_snapshot`, `access_agg`; bộ chuyển đổi payload cũ; adapter `information_schema` đa dialect, `file` | Dữ liệu lab cũ và payload SingleStore chuyển được sang dạng mới; T1–T21 vẫn xanh |
| IAM-P6 | Kiểm tra GOV-01..GOV-04 | Test với dữ liệu giả lập có tài khoản mồ côi, tài khoản đã vô hiệu hóa |
| IAM-P7 | Chế độ `oidc`, `ldap`; adapter `ranger`, `log_query` | Theo kết quả Q-19, Q-20 |
| IAM-P8 | Sự kiện `dq.iam.events`; trang quản trị chủ thể, vai trò, route trên UI | Thao tác trên UI ghi đủ nhật ký |

IAM-P1 là điều kiện của DM-2 trong `docs/KE_HOACH_KET_NOI_DATAMIND.md`. IAM-P1 đến IAM-P6 không phụ thuộc hạ tầng Datamind và chạy được ở chế độ độc lập. Thời lượng từng bước: Chưa xác định.

## 9. Cần xác nhận

| ID | Nội dung |
|---|---|
| Q-23 | Thứ tự ưu tiên khi nhiều nguồn danh bạ cùng có một người (ví dụ IdP và catalog khác email) |
| Q-24 | Danh sách nhóm được phép đọc bảng có dữ liệu cá nhân (đầu vào GOV-03) |
| Q-25 | Mã định danh user (tên đăng nhập, email) trong log truy cập có được lưu dạng băm hay phải ẩn hoàn toàn; khóa băm do ai quản lý |
| Q-26 | Danh sách 6 vai trò và quyền của từng vai trò (mục 5.2) có phù hợp tổ chức vận hành không |
| Q-27 | Có yêu cầu chuyển cấp thông báo và lịch trực (on-call) không; ngưỡng thời gian chuyển cấp |
