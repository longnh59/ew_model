# Prompt giao việc: SP-1 và SP-1b (đặc tả tài sản đọc từ OpenMetadata)

Dán nguyên phần dưới đây cho người hoặc agent thực hiện. Prompt đọc độc lập được, không cần lịch sử trao đổi trước đó.

---

## Bối cảnh

Repo `longnh59/ew_model` là engine cảnh báo sớm chất lượng dữ liệu (dq_ew). Engine thu metric tổng hợp của bảng, học mức bình thường, mở sự cố và gửi cảnh báo. Cấu trúc:
- `dq_ew/`: lõi engine. Chỉ dùng thư viện chuẩn Python ≥ 3.11.
- `live_lab/`: môi trường thử cục bộ, gồm kho SQLite giả lập 6 tầng, web UI và `config.db`.
- `datamind_deploy/`: phần triển khai lên hạ tầng Datamind (adapter OpenMetadata, DAG Airflow, DDL PostgreSQL).

Đọc trước khi làm, theo thứ tự:
1. `docs/DAC_TA_DAU_VAO_THU_METRIC.md`: toàn bộ, nhất là mục 2 (các trường của đặc tả tài sản), mục 3.1 (DEC-SPEC-01, DEC-SPEC-02: ánh xạ sang OpenMetadata) và mục 5 (SPEC-G1..G9).
2. `docs/KE_HOACH_KET_NOI_DATAMIND.md`: mục 2.2 (CON-04, CON-05, CON-08) và mục 3 (phân vai OpenMetadata / engine).
3. Mã liên quan: `dq_ew/catalog.py`, `dq_ew/db_adapters.py`, `dq_ew/sources.json`, `live_lab/domains.py` (dict `specs`), `live_lab/collect_local.py`, `live_lab/config_store.py`, `datamind_deploy/openmetadata_adapter.py`.

## Quyết định đã chốt (không bàn lại)

- **DEC-SPEC-01:** bản gốc của đặc tả tài sản nằm trên OpenMetadata. Engine giữ bản sao chỉ đọc trong `cfg_assets`. UI của engine dùng để xem.
- **DEC-SPEC-02:** engine chỉ được ghi đề xuất lên OpenMetadata sau khi người có vai trò `steward` bấm áp dụng. Phần ghi này thuộc SP-9, không làm trong task này.
- **Ánh xạ sang OpenMetadata:**
  - Vai trò cột dùng tag cột trong classification `DQ`: `DQ.Period`, `DQ.EventTime`, `DQ.CreatedTime`, `DQ.UpdatedTime`, `DQ.Key`, `DQ.Required`, `DQ.Segment`, `DQ.Numeric`, `DQ.Category`, `DQ.SegmentRef`.
  - Tham số bảng dùng custom property của Table.
  - Quy tắc và đối soát dùng test case.
  - Job nạp lấy từ entity Pipeline và lineage.
  - Kết nối thu lấy theo database service của bảng.
  - Chi tiết từng trường: mục 3.1 của `docs/DAC_TA_DAU_VAO_THU_METRIC.md`.
- **Người duyệt:** Data Steward phê duyệt classification `DQ` và danh sách custom property.
- **Khả năng của OpenMetadata:** phiên bản đang dùng hỗ trợ test definition tùy biến, ghi kết quả test case và Incident Manager qua API. Số hiệu phiên bản chưa xác định, nên mọi đường dẫn API phải gom về một chỗ để đổi được.
- **Chế độ độc lập:** khi không có OpenMetadata, engine đọc đặc tả từ file JSON cùng lược đồ.

## Việc cần làm

### SP-1: lược đồ đặc tả và bản sao `cfg_assets`

1. Tạo `dq_ew/asset_spec.schema.json` (JSON Schema draft 2020-12) cho đặc tả tài sản theo mục 2 của `docs/DAC_TA_DAU_VAO_THU_METRIC.md`. Ví dụ ở mục 2.8 phải hợp lệ theo lược đồ.
2. Tạo `dq_ew/asset_spec.py`, chỉ dùng thư viện chuẩn:
   - Hàm kiểm tra đặc tả theo lược đồ. Không thêm thư viện `jsonschema`: tự viết bộ kiểm tra cho đúng các kiểu, trường bắt buộc và enum mà lược đồ dùng.
   - Lớp `AssetSpecSource` có hai bản triển khai: `FileAssetSpecSource` (đọc thư mục file JSON) và `OpenMetadataAssetSpecSource` (làm trong SP-1b).
   - Mỗi trường giữ nguồn gốc (`native`, `tag`, `custom_property`, `test_case`, `pipeline`, `file`, `default`), phiên bản entity và thời điểm đồng bộ.
3. Thêm bảng `cfg_assets` vào `live_lab/config_store.py`, và bảng tương ứng trong `datamind_deploy/pg_store.py`:
   - khóa là `asset_fqn`;
   - cột `spec_json`, `provenance_json`, `source`, `source_version`, `synced_at`, `valid`, `errors_json`.
   - API web và UI không có thao tác ghi vào bảng này. Chỉ job đồng bộ được ghi.
4. Thêm trường `connection_id` theo bảng (SPEC-G3). Giữ cơ chế gắn kết nối theo `domain` hiện có làm giá trị dự phòng.
5. Chuyển `dq_ew/sources.json` và dict `specs` trong `live_lab/domains.py` sang file đặc tả (ví dụ `live_lab/config/assets/*.json`), để code thu metric đọc qua `FileAssetSpecSource`:
   - giữ tương thích, không xóa đường đọc cũ nếu đang có test dùng;
   - quy tắc dạng chuỗi SQL trong `sources.json` tạm để ở `kind: "expression"`. Chuyển sang khai báo theo loại là việc của SP-4, không làm ở đây;
   - bỏ giá trị mặc định ngầm `ngay_du_lieu` cho cột kỳ trong `db_adapters.py` (SPEC-G9): thiếu cột kỳ thì báo lỗi rõ.
6. Thêm endpoint đọc `GET /api/assets` và `GET /api/assets/<fqn>` trong `live_lab/web_app.py`. Endpoint trả đặc tả, nguồn từng trường và lỗi kiểm tra. Không thêm endpoint ghi.

### SP-1b: đọc đặc tả từ OpenMetadata

1. Tạo `datamind_deploy/om_spec_registry.json`: danh sách tag trong classification `DQ` và danh sách custom property của Table (tên, kiểu, mô tả, trường đặc tả tương ứng). Data Steward duyệt file này.
2. Tạo `datamind_deploy/om_bootstrap.py`: script tạo classification, tag và custom property từ file đăng ký.
   - Mặc định chạy dry-run, chỉ in các request sẽ gửi.
   - Chỉ gửi thật khi có cờ `--apply`.
   - Chạy lại nhiều lần không tạo trùng.
3. Viết `OpenMetadataAssetSpecSource`, đặt trong `datamind_deploy/openmetadata_adapter.py` hoặc file mới cùng thư mục:
   - đọc Table kèm `columns`, `tags`, `owners`, `extension` (custom property), `tableConstraints`;
   - đọc test case của bảng, Pipeline và lineage;
   - dựng đặc tả theo ánh xạ mục 3.1 rồi kiểm tra theo lược đồ.
4. Sửa các lỗi đã ghi nhận trong adapter hiện có:
   - phân trang khi liệt kê bảng, thay giới hạn cứng 200 (CON-08);
   - bỏ suy diễn `regulator = 1` từ Tier 1 và `core = 0` cố định; 5 tiêu chí Tier đọc từ custom property, thiếu thì để trống (CON-05);
   - `entityLink` dùng FQN.
5. Viết hàm đồng bộ:
   - `sync_full()` đối soát toàn bộ;
   - `sync_entity(fqn)` dùng khi nhận sự kiện. Khung nhận webhook event subscription là đủ; hàm xử lý phải test được bằng payload mẫu.
   - Kết quả ghi vào `cfg_assets`. Bảng biến mất khỏi OpenMetadata thì đánh dấu, không xóa.
6. Gom mọi đường dẫn API OpenMetadata vào một chỗ (hằng số hoặc dict) để đổi được theo phiên bản.

## Ràng buộc

- Lõi `dq_ew/` chỉ dùng thư viện chuẩn. HTTP dùng `urllib.request`.
- Không lưu token, mật khẩu trong file hay trong `cfg_assets`. Token OpenMetadata lấy từ biến môi trường `OM_JWT_TOKEN`.
- Không đọc hay lưu dữ liệu thô của bảng; chỉ đọc metadata.
- Không đổi hành vi phát hiện:
  - giữ nguyên `detect.py` và logic đánh giá trong `engine.py`;
  - 21 test T1–T21 và toàn bộ test hiện có phải xanh.
- Không đổi số liệu cơ sở trong `dq_ew/README.md` §5.
- Thời điểm lưu theo ISO 8601 có offset `+07:00`.
- Comment trong mã và tài liệu viết bằng tiếng Việt; thuật ngữ kỹ thuật giữ tiếng Anh khi là tên chuẩn.
- Không tự đặt con số, ngưỡng hay tên trường ngoài phạm vi tài liệu. Chỗ nào thiếu thông tin thì ghi "Chưa xác định" và liệt kê ở cuối PR.

## Kiểm thử bắt buộc

Chạy đúng như CI (`.github/workflows/`):

```bash
cd dq_ew && python -m unittest test_doc test_extensions -v
```

```bash
python -m unittest live_lab.test_flow live_lab.test_config_api live_lab.test_ai_ops live_lab.test_multi_db_domains -v
```

```bash
cd datamind_deploy && python -m unittest test_datamind -v
```

Thêm test mới:
- **Lược đồ:** ví dụ mục 2.8 hợp lệ; đặc tả thiếu cột kỳ hoặc sai kiểu bị từ chối và có thông báo lỗi chỉ ra trường bị sai.
- **Chuyển đổi:** đặc tả chuyển từ `sources.json` và `domains.py` cho ra cùng tập điểm metric như trước, khi chạy backfill live lab với cùng seed.
- **OpenMetadata:** dùng mock HTTP server (theo cách `datamind_deploy/test_datamind.py` đang làm). Tạo một bảng có tag `DQ.*`, custom property, test case, pipeline. Kiểm tra:
  - đặc tả dựng ra đúng và nguồn từng trường đúng;
  - phân trang qua ít nhất 2 trang;
  - đổi tag cột trong payload sự kiện thì `cfg_assets` cập nhật;
  - bảng bị xóa thì được đánh dấu, không bị xóa.
- **Bootstrap:** dry-run không gửi request ghi; chạy `--apply` hai lần không tạo trùng.
- **API web:** `GET /api/assets` trả đúng; mọi phương thức ghi vào `/api/assets` bị từ chối.

## Không làm trong task này

- SP-3 (sinh kế hoạch thu từ monitor), SP-4 (quy tắc theo loại), SP-9 (UI và nút áp dụng đề xuất).
- Xác thực và phân quyền (IAM-P1). Endpoint mới chỉ đọc nên chưa cần.
- Kết nối thật tới OpenMetadata DEV. Chỉ dùng mock; không ghi địa chỉ máy chủ hay token thật vào mã hoặc test.

## Bàn giao

- Một PR dạng draft vào `main`. Mô tả PR gồm:
  - danh sách file thay đổi;
  - kết quả 3 lệnh test;
  - các điểm "Chưa xác định";
  - danh sách đường dẫn API OpenMetadata đã dùng, để đối chiếu khi có số hiệu phiên bản.
- Cập nhật `docs/DAC_TA_DAU_VAO_THU_METRIC.md`: đánh dấu SP-1, SP-1b đã làm, ghi tên file thực tế.
