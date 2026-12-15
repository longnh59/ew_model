# Đặc tả đầu vào thu metric và cách tạo đầu vào cho dq_ew

Ngày lập: 15/12/2026.

Căn cứ:
- `Cảnh_báo_sớm_chất_lượng_dữ_liệu.docx` (gọi tắt: tài liệu gốc), mục 5 (danh mục 31 metric, chu kỳ thu K-01..K-06, lưu điểm đo, Tier), mục 7 (khối thu metric, khối điều phối), mục 8 (Bảng 3), mục 10 (chi phí quét).
- Mã nguồn nhánh `main` (`f8df493`): `dq_ew/sources.json`, `dq_ew/db_adapters.py`, `dq_ew/collect_s2.py`, `live_lab/collect_local.py`, `live_lab/domains.py`, `live_lab/config_store.py`.
- `docs/KE_HOACH_KET_NOI_DATAMIND.md`, `docs/KE_HOACH_DINH_DANH_PHAN_QUYEN.md`.

## 1. Đối chiếu cách hiểu với tài liệu gốc

| Cách hiểu | Tài liệu gốc | Kết luận |
|---|---|---|
| Monitor chạy trong luồng orchestrator | Khối điều phối là thành phần của engine. Khối này giữ danh mục và trạng thái monitor, nhận tín hiệu kích hoạt rồi gọi khối thu metric (mục 7, Hình 5). Tín hiệu gồm sự kiện batch/partition hoàn tất (K-01), sự kiện DDL (K-02) và lịch (K-03, K-04). Kiểm tra độ kịp thời phải chạy theo lịch, vì khi dữ liệu không về thì không có sự kiện nào được phát ra | Đúng một phần. Orchestrator của nền tảng (Airflow) là nguồn tín hiệu sự kiện, nguồn log job (MET-19, MET-20, LW-04) và nơi đặt cổng chặn P1. Lịch đánh giá độ kịp thời và trạng thái monitor do khối điều phối của engine giữ, không phụ thuộc DAG nghiệp vụ |
| Metric tính bằng truy vấn trực tiếp vào DB | Khối thu metric ưu tiên đọc metadata, không quét dữ liệu. Khi phải quét thì chỉ quét phần mới, truy vấn chạy tại hệ thống nguồn và chỉ trả con số tổng hợp. Các monitor cùng bảng, cùng kỳ được gộp vào một truy vấn từ template SQL. Truy vấn đo chạy trong resource pool riêng, có giới hạn bộ nhớ, thời gian và số truy vấn đồng thời (mục 7, mục 10) | Đúng với K-01 (MET-01, MET-04, MET-10..MET-18) và K-06 (nạp bù lịch sử). Các nhóm còn lại lấy từ metadata, thống kê hệ thống, catalog, log job, hoặc do job bên ngoài đẩy vào (K-05) |

### 1.1 Nguồn của từng metric

| Loại nguồn | Metric | Chu kỳ (tài liệu gốc) |
|---|---|---|
| SQL push-down trên phần dữ liệu mới | MET-01, MET-04, MET-10, MET-11, MET-12, MET-13, MET-14, MET-15, MET-16, MET-17 | K-01, K-06 |
| Metadata, thống kê hệ thống của nguồn | MET-02, MET-03, MET-05, MET-06, MET-07 (khi có cột thời điểm sự kiện thì là truy vấn nhẹ), MET-08, MET-09, MET-21, MET-22, MET-23 | K-02, K-03 |
| Log job của orchestrator, công cụ nạp | MET-19, MET-20, LOAD_PROGRESS (LW-04) | K-03, định kỳ trong lúc batch chạy |
| Catalog | MET-26, MET-27, lineage, owner, Tier | K-04 |
| Truy vấn nhẹ theo ngày | MET-24, MET-29, MET-30 | K-04 |
| Do job bên ngoài tính rồi đẩy vào | MET-18 (job biến đổi), MET-28 (log truy cập), MET-31 (pipeline feature) | K-05 |
| Engine tự theo dõi | MET-25 (heartbeat) | K-03 |

Tài liệu gốc nêu MV_ACTIVITIES, MV_PLANCACHE và resource pool. Đây là khái niệm của SingleStore, nhưng danh sách hạ tầng Datamind DEV không có SingleStore (Q-15 tại `docs/KE_HOACH_KET_NOI_DATAMIND.md`). Nguồn tương đương cho MET-21, MET-28 trên Datamind: chưa xác định.

### 1.2 Hệ quả cho thiết kế

Monitor không tự mang câu truy vấn. Mỗi bảng cần một **đặc tả tài sản** (asset spec) khai báo chính xác các đầu vào: kết nối, cột kỳ dữ liệu, cột khóa, cột phân đoạn, quy tắc, job nạp, hạn... Engine sinh **kế hoạch thu** (query plan) từ hai thứ: danh sách monitor đang bật và đặc tả tài sản. Monitor cùng bảng, cùng kỳ, cùng loại nguồn được gộp vào một truy vấn.

## 2. Đặc tả tài sản: các đầu vào cần khai báo

Cột "Nguồn tạo" cho biết ai hoặc cái gì cung cấp giá trị:
- **CAT**: đọc từ catalog.
- **ORC**: đọc từ orchestrator hoặc công cụ nạp.
- **OWN**: chủ sở hữu bảng khai báo.
- **SUG**: engine đề xuất từ profiling, chủ sở hữu xác nhận.
- **DEF**: giá trị mặc định trong `defaults.json`.

### 2.1 Định danh và kết nối

| Trường | Dùng cho | Nguồn tạo | Bắt buộc |
|---|---|---|---|
| `asset_fqn` | Khóa của mọi điểm đo; khớp catalog | CAT | Mọi Tier |
| `connection_id` | Chọn kết nối, dialect SQL | OWN (một lần cho mỗi CSDL/schema) | Mọi Tier |
| `dialect` | Template SQL | Suy từ `connection_id` | Mọi Tier |
| `resource_pool`, `query_timeout_s`, `max_concurrency` | Giới hạn chi phí quét (mục 10 tài liệu gốc) | DEF theo Tier, OWN ghi đè | Mọi Tier |
| `scan_mode` | `metadata_only` / `incremental` / `full` | DEF theo Tier (Tier 3: chỉ thống kê hệ thống cho số hàng) | Mọi Tier |

### 2.2 Kỳ dữ liệu và thời điểm

| Trường | Dùng cho | Nguồn tạo | Bắt buộc |
|---|---|---|---|
| `period_column`, `period_grain` (ngày / giờ / batch), `period_format` | Phạm vi quét phần mới (K-01); khóa `observed_for` | SUG (cột kiểu ngày có tên/độ phân tán phù hợp) → OWN | Tier 1–3 |
| `event_time_column` | MET-07 `event_lag` | SUG → OWN | Khi có monitor FR-03 |
| `created_time_column` | K-06 nạp bù lịch sử khi bảng không có cột kỳ | SUG → OWN | Khi cần K-06 |
| `updated_time_column` | MET-03 `rows_changed` | SUG → OWN | Khi có monitor VO-05 |
| `expected_cadence` (cron hoặc khoảng) | MET-06, MET-08; kỳ dự kiến | ORC (lịch DAG nạp) → OWN xác nhận | Mọi Tier |
| `deadline` | LW-03, LW-04, Tier (tiêu chí "hạn có dữ liệu") | OWN | Khi có hạn |
| `settle_window_min` | Kỳ chưa đóng chỉ đánh giá quy tắc tĩnh | DEF (DEC-11), OWN ghi đè | Mọi Tier |
| `timezone` | Quy đổi `observed_for` | DEF (`+07:00`) | Mọi Tier |

### 2.3 Gắn với pipeline

| Trường | Dùng cho | Nguồn tạo | Bắt buộc |
|---|---|---|---|
| `load_jobs[]` (hệ thống, mã DAG/task/connection) | MET-19, MET-20, LW-05; nguồn sự kiện K-01 | ORC (qua lineage hoặc OpenLineage) → OWN xác nhận | Tier 1–2 |
| `trigger` (mã dataset/asset sự kiện, hoặc lịch) | Kích hoạt K-01 | ORC | Tier 1–2 |
| `progress_source` (bộ đếm trong log job, hoặc truy vấn đếm partition đang nạp) | LW-04 ETA | ORC → OWN | Khi có monitor LW-04 |
| `upstream[]` | Gom sự cố theo lineage; Tier | CAT | Mọi Tier |

### 2.4 Cột

| Trường | Dùng cho | Nguồn tạo | Bắt buộc |
|---|---|---|---|
| `key_columns[]` | MET-15, LW-06 | SUG (tỷ lệ duy nhất ≈ 1; ràng buộc PK trong catalog) → OWN | Tier 1–2 |
| `required_columns[]` | LW-06 (null, rỗng) | CAT (nullable = false; từ điển dữ liệu) → OWN | Tier 1–2 |
| `segment_columns[]` kèm `expected_segments` (danh mục tĩnh, truy vấn bảng danh mục, hoặc lấy từ lịch sử) | MET-04, LW-02; ghi giá trị 0 cho phân đoạn không có dòng | SUG → OWN | Tier 1; Tier 2 một chiều chính |
| `numeric_columns[]` | MET-12, LW-08 | SUG (cột số không phải khóa) → OWN | Tier 1 |
| `category_columns[]` | MET-13, LW-09 | SUG (số giá trị khác nhau thấp) → OWN | Tier 1 |
| `distinct_columns[]` kèm danh mục kỳ vọng | MET-11 | SUG → OWN | Tier 1–2 |
| `pii_columns[]` | MET-27, MET-29, GOV-03 | CAT (tag PII) và engine PII | Mọi Tier |

### 2.5 Quy tắc

| Trường | Dùng cho | Nguồn tạo |
|---|---|---|
| `rules[]`: `rule_id`, `column`, `kind` (`regex` / `in_set` / `range` / `reference` / `column_pair` / `expression`), tham số | MET-14 (VN-*, DQ-*) | OWN; mẫu dựng sẵn cho quy tắc đặc thù Việt Nam và Bộ quy tắc tích hợp (RULE-xx) |
| Với `reference`: bảng tham chiếu, cột, điều kiện hiệu lực | MET-16, VN-DVHC | OWN |

Quy tắc khai báo theo `kind` để engine tự sinh SQL theo dialect, thay cho chuỗi SQL viết tay. Kiểu `expression` (SQL tự do) chỉ dùng khi không diễn đạt được bằng các kiểu trên, và phải qua bước kiểm tra chỉ đọc (mục 3, bước 5).

### 2.6 Đối soát và biến đổi

| Trường | Dùng cho | Nguồn tạo |
|---|---|---|
| `recon[]`: kết nối nguồn, biểu thức đếm/tổng phía nguồn và phía đích, dung sai | MET-17, LW-08 Tier 2 | OWN |
| `transform_steps[]`: mã job, bước, bảng vào/ra | MET-18, LW-10 (job đẩy vào qua K-05) | ORC → OWN |

### 2.7 Quản trị

| Trường | Dùng cho | Nguồn tạo |
|---|---|---|
| `retention`: cột thời điểm, thời hạn lưu | MET-30 | OWN theo quy định lưu trữ |
| `grant_source`, `access_source` | MET-29, MET-28 | Adapter tại `docs/KE_HOACH_DINH_DANH_PHAN_QUYEN.md` |
| `credentials[]`: mã kết nối, nguồn hạn | MET-24 | OWN / hệ thống quản lý secret |
| 5 tiêu chí Tier, owner | Tier, định tuyến | CAT, OWN xác nhận |

### 2.8 Ví dụ

Bảng trong ví dụ là bảng minh họa của tài liệu gốc, không phải bảng thật.

```json
{
  "asset_fqn": "lakehouse.dwh.raw_giao_dich",
  "connection_id": "dwh_main",
  "scan_mode": "incremental",
  "period": {"column": "ngay_du_lieu", "grain": "day", "format": "YYYY-MM-DD"},
  "event_time_column": "thoigian_giaodich",
  "expected_cadence": "0 1 * * *",
  "deadline": "05:00+1d",
  "load_jobs": [{"system": "airflow", "dag_id": "nap_raw_giao_dich", "task_id": "load"}],
  "trigger": {"type": "dataset", "uri": "lakehouse://dwh/raw_giao_dich"},
  "progress_source": {"type": "job_log_counter", "field": "rows_loaded"},
  "key_columns": ["khoa"],
  "required_columns": ["so_dinh_danh", "ma_dvhc"],
  "segment_columns": [{"column": "ma_tinh", "expected": {"type": "reference", "table": "dwh.dim_tinh", "column": "ma_tinh", "where": "con_hieu_luc = 1"}}],
  "numeric_columns": ["so_tien"],
  "category_columns": ["loai_giao_dich"],
  "rules": [
    {"rule_id": "VN-CCCD", "column": "so_dinh_danh", "kind": "regex", "pattern": "^[0-9]{12}$"},
    {"rule_id": "VN-DVHC", "column": "ma_dvhc", "kind": "reference", "table": "dwh.dim_dvhc", "ref_column": "ma_dvhc", "where": "con_hieu_luc = 1"}
  ]
}
```

## 3. Quy trình tạo đầu vào

| Bước | Chủ thể | Hành động | Kết quả |
|---|---|---|---|
| IN-01 | Engine | Đồng bộ từ catalog: FQN, schema cột, nullable, PK, owner, Tier, lineage, tag PII | Khung đặc tả có các trường nguồn CAT |
| IN-02 | Engine | Đọc orchestrator: DAG/task ghi vào bảng (qua lineage hoặc OpenLineage), lịch chạy, dataset sự kiện | Trường `load_jobs`, `trigger`, `expected_cadence` ở trạng thái đề xuất |
| IN-03 | Engine | Profiling một lần trên mẫu phần dữ liệu gần nhất, trong resource pool riêng: ứng viên cột kỳ, cột khóa, cột phân đoạn, cột danh mục, cột số | Trường SUG ở trạng thái đề xuất |
| IN-04 | Chủ sở hữu bảng | Khai báo, sửa đặc tả trên OpenMetadata (tag cột, custom property, test case) theo mục 3.1; xem kết quả kiểm tra trên UI của engine | Đặc tả trên OpenMetadata; phiên bản theo lịch sử entity của OpenMetadata |
| IN-05 | Engine | Kiểm tra đặc tả: cột tồn tại và đúng kiểu theo schema catalog; kết nối được; SQL sinh ra chỉ đọc; ước lượng chi phí (EXPLAIN hoặc chạy giới hạn) trong ngưỡng của Tier | Đặc tả hợp lệ hoặc danh sách lỗi |
| IN-06 | Engine | Sinh bộ monitor theo Tier (bảng Tier mục 5 tài liệu gốc) từ đặc tả; monitor tham chiếu cột không có trong đặc tả bị từ chối | Monitor ở chế độ SHADOW |
| IN-07 | Engine | Sinh kế hoạch thu: gộp monitor theo (bảng, kỳ, loại nguồn) thành một truy vấn hoặc một lần đọc metadata | Kế hoạch thu có phiên bản, xem trước được (dry-run) |
| IN-08 | Engine | K-06: nạp bù lịch sử bằng cột kỳ hoặc cột thời điểm tạo, theo cửa sổ học | Monitor đủ DEC-04 thì chuyển ACTIVE |

Khi schema đổi (K-02): engine kiểm tra lại đặc tả (IN-05). Trường tham chiếu cột bị xóa hoặc đổi kiểu được đánh dấu lỗi, monitor liên quan tạm dừng và học lại (T12). Engine đề xuất cập nhật đặc tả cho cột mới.

### 3.1 Nơi lưu đặc tả (DEC-SPEC-01)

Quyết định ngày 15/12/2026 (trả lời Q-28):
- Bản gốc của đặc tả tài sản nằm trên OpenMetadata.
- Engine giữ bản sao chỉ đọc trong `cfg_assets`, đồng bộ từ OpenMetadata.
- UI của engine hiển thị đặc tả, kết quả kiểm tra đặc tả và kế hoạch thu; việc sửa đặc tả thực hiện trên OpenMetadata.

Ánh xạ nhóm trường sang cấu trúc OpenMetadata:

| Nhóm trường (mục 2) | Cấu trúc trên OpenMetadata | Ghi chú |
|---|---|---|
| `asset_fqn`, schema cột, kiểu, nullable, PK, owner, Tier, lineage | Thuộc tính gốc của entity Table: `fullyQualifiedName`, `columns`, `tableConstraints`, `owners`, tag `Tier.*`, lineage | Có sẵn sau ingestion |
| `connection_id`, `dialect` | Database service của bảng | Engine ánh xạ service → kết nối thu trong cấu hình engine; thông tin đăng nhập không lưu trên OpenMetadata |
| Vai trò cột: cột kỳ, cột thời điểm sự kiện/tạo/cập nhật, khóa, bắt buộc, phân đoạn, số, danh mục | Tag trên cột, thuộc một classification riêng của engine (ví dụ `DQ.Period`, `DQ.EventTime`, `DQ.CreatedTime`, `DQ.UpdatedTime`, `DQ.Key`, `DQ.Required`, `DQ.Segment`, `DQ.Numeric`, `DQ.Category`) | Tag cột là cơ chế gốc, không phụ thuộc custom property kiểu bảng |
| `pii_columns` | Tag `PII.*` (tự phân loại hoặc gắn tay) | Có sẵn |
| `period_grain`, `expected_cadence`, `deadline`, `settle_window_min`, `scan_mode`, `resource_pool`, `query_timeout_s` | Custom property của Table (kiểu enum, string, integer, time) | Tên và kiểu custom property cố định trong một bản đăng ký của engine |
| `expected_segments` | Custom property tham chiếu entity (bảng danh mục) kèm tag `DQ.SegmentRef` trên cột mã của bảng danh mục | |
| `load_jobs`, `trigger` | Entity Pipeline và cạnh lineage có pipeline (từ ingestion Airflow hoặc OpenLineage) | Engine suy `trigger` từ pipeline ghi vào bảng |
| `progress_source` | Custom property của Table | |
| `rules` | Test case của bảng/cột theo test definition có sẵn (regex, tập giá trị, khoảng, khóa duy nhất, SQL tùy biến) hoặc test definition của engine | Engine đọc định nghĩa test case, tự sinh SQL push-down và ghi kết quả ngược lại (DM-6) |
| `recon` | Test case đối soát (so sánh bảng hoặc SQL tùy biến) | |
| `retention` | Custom property của Table | |
| 5 tiêu chí Tier | Custom property của Table | Trả lời một phần Q-17 |

Tham số phát hiện (`k_fail`, `consecutive_n`, mùa vụ, SHADOW/ACTIVE) và lịch sử metric không thuộc đặc tả. Phần này giữ trong engine.

Luồng đồng bộ:
- Engine nhận sự kiện thay đổi entity Table, tag, test case qua event subscription của OpenMetadata; cập nhật `cfg_assets`, kiểm tra lại đặc tả (IN-05), sinh lại kế hoạch thu (IN-07).
- Engine đối soát toàn bộ hằng ngày để bù sự kiện bị mất.
- Mỗi trường trong `cfg_assets` lưu nguồn (thuộc tính gốc / tag / custom property / test case), phiên bản entity và thời điểm đồng bộ.
- Đề xuất từ profiling (IN-03) và từ orchestrator (IN-02) hiển thị trên UI của engine. Người có vai trò `steward` trên bảng bấm áp dụng thì engine ghi đề xuất (tag cột, custom property, test case) lên OpenMetadata bằng tài khoản dịch vụ của engine, ghi nhật ký người áp dụng, rồi đồng bộ lại `cfg_assets` từ OpenMetadata (DEC-SPEC-02). Engine không ghi đề xuất khi chưa có thao tác áp dụng.

Khi chạy độc lập không có OpenMetadata, `CatalogAdapter` dùng nguồn file JSON theo cùng lược đồ; UI và kế hoạch thu không đổi.

Phiên bản OpenMetadata đang dùng hỗ trợ test definition tùy biến, ghi kết quả test case và Incident Manager qua API (trả lời Q-16, 15/12/2026). Số hiệu phiên bản: chưa xác định.

Classification `DQ` và danh sách custom property của engine trên OpenMetadata do Data Steward phê duyệt và quản lý (trả lời Q-34, 15/12/2026).

## 4. Thực thi theo đặc tả

| Tín hiệu | Engine làm | Đầu vào dùng |
|---|---|---|
| Sự kiện dataset/batch xong (K-01) | Lấy kỳ vừa nạp; chạy kế hoạch thu phần dữ liệu mới; đánh giá quy tắc tĩnh ngay; ghi `is_final` sau `settle_window` rồi mới đánh giá bất thường | `trigger`, `period`, `connection_id`, cột, `rules` |
| Lịch K-03 | Đọc metadata, thống kê hệ thống, log job; tính MET-05, MET-08 kể cả khi không có sự kiện | `expected_cadence`, `deadline`, `load_jobs` |
| Định kỳ trong lúc batch chạy | Đọc tiến độ, tính ETA (LW-04) | `progress_source`, khối lượng dự kiến từ LW-01, `deadline` |
| Sự kiện DDL (K-02) | Snapshot schema, kiểm tra lại đặc tả | Catalog |
| Lịch K-04 | Catalog, quyền, lưu trữ, hạn credential | Mục 2.7 |
| Job ngoài đẩy vào (K-05) | Nhận điểm đo theo hợp đồng `push` | `transform_steps`, `access_source` |

## 5. Hiện trạng mã nguồn so với đặc tả

| ID | Hiện trạng | Vị trí | Vấn đề |
|---|---|---|---|
| SPEC-G1 | Đầu vào thu nằm ở 4 nơi: `sources.json` (collect_s2), từ điển `specs` trong `domains.py`, SQL viết tay theo từng bảng trong `collect_local.py`, `monitors.csv`. Không có cấu trúc đặc tả chung | các file nêu | Không có một nguồn đúng cho đầu vào; sửa một nơi không cập nhật nơi khác |
| SPEC-G2 | Kế hoạch thu không sinh từ monitor. `sources.json` liệt kê cột thu độc lập với `monitors.csv`; README chỉ ghi "phải khớp", không có bước kiểm tra | `collect_s2.py`, `db_adapters.build_queries` | Monitor có thể không có dữ liệu, hoặc thu metric không monitor nào dùng |
| SPEC-G3 | Không có liên kết bảng → kết nối. `cfg_connections` gắn theo `domain`; `cfg_tables` không có `connection_id` | `config_store.py` | Không xác định được bảng chạy trên kết nối nào khi một domain có nhiều CSDL |
| SPEC-G4 | Thiếu các trường `event_time_column`, `created_time_column`, `updated_time_column`, `expected_cadence`, `settle_window` theo bảng, `load_jobs`, `trigger`, `progress_source`, `required_columns`, `recon`, `retention` | — | Không thu được MET-03, MET-06..MET-08, LW-04 trên dữ liệu thật; không chạy được K-06 |
| SPEC-G5 | Quy tắc viết bằng chuỗi SQL có `%s`, theo cú pháp một dialect (`RLIKE`) | `sources.json` | Không chuyển được dialect; khó kiểm tra an toàn |
| SPEC-G6 | Danh mục phân đoạn kỳ vọng lấy từ `segment_sets` cố định hoặc từ bảng `dm_*` của lab | `defaults.json`, `config_store.py` | Chưa khai báo được nguồn danh mục thật theo bảng |
| SPEC-G7 | Không có `resource_pool`, `query_timeout`, giới hạn đồng thời, ước lượng chi phí trước khi chạy | `db_adapters.py` | Truy vấn đo có thể ảnh hưởng hệ thống nguồn (mục 10 tài liệu gốc) |
| SPEC-G8 | Không kiểm tra đặc tả với schema thật trước khi chạy | — | Lỗi cấu hình chỉ lộ ra khi truy vấn thất bại |
| SPEC-G9 | `period_column` mặc định `ngay_du_lieu` khi không khai báo | `db_adapters.py` | Mặc định ngầm có thể quét sai phạm vi |

Phần đã đúng hướng: `build_agg_sql` đã gộp nhiều metric của một bảng, một kỳ vào một truy vấn; `db_adapters` đã tách template SQL theo dialect; hợp đồng `push` đã có cho K-05.

## 6. Kế hoạch bổ sung

| Bước | Nội dung | Xử lý | Điều kiện hoàn thành |
|---|---|---|---|
| **SP-1 (Đã xong)** | Lược đồ `dq_ew/asset_spec.schema.json`, kiểm tra & `FileAssetSpecSource` trong `dq_ew/asset_spec.py`; `cfg_assets` + `connection_id` trong `live_lab/config_store.py` và `datamind_deploy/pg_store.py`; bỏ mặc định cột kỳ ngầm trong `dq_ew/db_adapters.py`; chuyển đặc tả sang `live_lab/config/assets/*.json`; API chỉ đọc `/api/assets` trong `live_lab/web_app.py` | SPEC-G1, SPEC-G3, SPEC-G4, SPEC-G9 | Đạt (`live_lab/test_asset_spec.py`, giữ nguyên T1–T24 & equivalence backfill) |
| **SP-1b (Đã xong)** | Bản đăng ký `datamind_deploy/om_spec_registry.json`; script `datamind_deploy/om_bootstrap.py` (dry-run & `--apply`); `OpenMetadataAssetSpecSource` + `OpenMetadataAssetSync` + `OM_API_PATHS` trong `datamind_deploy/openmetadata_adapter.py` (sửa CON-05, CON-08, entityLink FQN) | DEC-SPEC-01, CON-04, CON-05, CON-08 | Đạt (`datamind_deploy/test_datamind.py` với mock HTTP server) |
| SP-2 | Bộ kiểm tra đặc tả: cột tồn tại và đúng kiểu, kết nối, quy tắc hợp lệ; monitor chỉ được tham chiếu cột có trong đặc tả | SPEC-G2, SPEC-G8 | Test: đặc tả sai tên cột bị từ chối kèm thông báo cụ thể |
| SP-3 | Bộ sinh kế hoạch thu từ (monitor đang bật × đặc tả): gộp theo bảng, kỳ, loại nguồn; xem trước SQL theo dialect | SPEC-G2 | Số truy vấn mỗi bảng mỗi kỳ không tăng theo số monitor; dry-run hiển thị đủ SQL |
| SP-4 | Quy tắc khai báo theo `kind`, sinh SQL theo dialect; mẫu sẵn cho VN-CCCD, VN-DVHC, unicode, nhóm trường đồng bộ RULE-48..52 | SPEC-G5 | Cùng một quy tắc sinh đúng SQL cho ít nhất SQLite, PostgreSQL, MySQL/SingleStore và dialect của nguồn Datamind (Q-15) |
| SP-5 | Giới hạn chi phí: timeout, giới hạn đồng thời, resource pool khi dialect hỗ trợ, ước lượng chi phí theo Tier | SPEC-G7 | Truy vấn vượt ngưỡng bị dừng và ghi MET-21 của engine |
| SP-6 | Profiling đề xuất (IN-03) và đề xuất từ orchestrator (IN-02) | — | Đề xuất đúng cột kỳ, cột khóa trên dữ liệu lab của 6 domain |
| SP-7 | Danh mục phân đoạn kỳ vọng theo đặc tả (tĩnh / bảng tham chiếu / lịch sử) | SPEC-G6 | LW-02 ghi 0 cho phân đoạn có trong danh mục nhưng không có dòng |
| SP-8 | Kích hoạt K-01 theo `trigger`, K-03 theo `expected_cadence`, LW-04 theo `progress_source`; `settle_window` theo bảng | SPEC-G4 | Kịch bản Tình huống 1 và 2 của tài liệu gốc chạy trên lab qua đặc tả, kết quả như mục 8 tài liệu gốc |
| SP-9 | UI xem đặc tả: từng trường kèm nguồn trên OpenMetadata và liên kết tới vị trí sửa; kết quả kiểm tra đặc tả; thay đổi giữa các phiên bản; dry-run kế hoạch thu; danh sách đề xuất, nút áp dụng lên OpenMetadata cho vai trò `steward` | DEC-SPEC-01, DEC-SPEC-02 | Chủ sở hữu xem được đầy đủ đặc tả và lỗi; `steward` áp dụng đề xuất thì thay đổi xuất hiện trên OpenMetadata và quay về `cfg_assets` qua đồng bộ; người không có vai trò `steward` không thấy nút áp dụng; mỗi lần áp dụng có nhật ký |

SP-1 đến SP-4 làm trước, vì các bước còn lại dựa trên đặc tả. SP-1 đến SP-7 chạy được trên lab, không phụ thuộc hạ tầng Datamind. Thời lượng từng bước: Chưa xác định.

## 7. Cần xác nhận

| ID | Nội dung |
|---|---|
| Q-28 | Đã chốt (DEC-SPEC-01, 15/12/2026): bản gốc trên OpenMetadata; UI của engine dùng để xem |
| Q-33 | Đã chốt (DEC-SPEC-02, 15/12/2026): engine được ghi đề xuất lên OpenMetadata sau khi người có vai trò `steward` bấm áp dụng trên UI |
| Q-34 | Đã chốt (15/12/2026): Data Steward phê duyệt và quản lý classification `DQ` và danh sách custom property của engine trên OpenMetadata |
| Q-29 | Ai duyệt đặc tả: chủ sở hữu bảng, đội quản trị dữ liệu, hay cả hai |
| Q-30 | Ngưỡng chi phí cho truy vấn đo theo Tier (thời gian chạy, bộ nhớ, số truy vấn đồng thời) |
| Q-31 | Job nạp trên Datamind có ghi bộ đếm tiến độ (số hàng đã nạp) vào log hoặc metric không; nếu không thì LW-04 dùng truy vấn đếm partition đang nạp |
| Q-32 | Nguồn danh mục chính thức cho phân đoạn (tỉnh, đơn vị, nguồn) trên Datamind |
