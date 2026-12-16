# Phương án kết nối dq_ew với hạ tầng Datamind DEV

Ngày rà soát: 15/12/2026. Commit rà soát: `f8df493` (nhánh `main`).

Căn cứ:
- `Datamind_Hạ_Tầng_-_Danh_sách_các_cụm_DEV_.xlsx` (3 sheet: danh sách VM, K8s Cluster, K8s POD), mã hệ thống `DATAMIND-0019092`.
- Mã nguồn hiện tại: `dq_ew/`, `live_lab/`, `datamind_deploy/`.
- `docs/KE_HOACH_TEST_UI.md` (GAP-xx, ENH-xx, Q-01 đến Q-14).

---

## 1. Hiện trạng hạ tầng liên quan

| Nhóm | Thành phần | Trạng thái trong danh sách | Vai trò đối với dq_ew |
|---|---|---|---|
| Quản trị siêu dữ liệu | OpenMetadata Server, OpenMetadata Ingestion | Đã cài | Nguồn danh mục bảng, cột, owner, Tier, tag PII, lineage, profiler; nơi hiển thị kết quả kiểm tra và sự cố |
| Điều phối | Airflow Scheduler, Web/API, Workers | Đã cài | Kích hoạt thu metric và đánh giá; nguồn MET-19, MET-20, LOAD_PROGRESS; nơi đặt cổng chặn P1 |
| Tích hợp | Airbyte, Apache Hop, Debezium Connect | Đã cài | Nguồn trạng thái job nạp, số bản ghi, độ trễ CDC (MET-01, MET-07, MET-20, MET-23) |
| Truyền dữ liệu | Apache Kafka (3 broker, VM) | Có VM | Kênh nhận metric (`push`) và kênh phát cảnh báo; nguồn consumer lag |
| Xử lý | Spark Operator, Spark Executor Pool, Flink | Đã cài | Chạy truy vấn đẩy xuống (push-down) cho metric cột và RULE trên lakehouse |
| Xử lý | dbt Runner | Chưa xác định | Kết quả test dbt là nguồn RULE (MET-14) |
| Lakehouse | Iceberg REST Catalog | Chưa xác định | Metadata snapshot của bảng Iceberg: số bản ghi thêm, tổng bản ghi, dung lượng, thời điểm commit |
| Lưu trữ | Ceph (3 node, VM) | Có VM | Nơi lưu dữ liệu lakehouse; nguồn dung lượng (MET-22) |
| CSDL | PostgreSQL HA (2 node + witness, VM) | Có VM | Kho cấu hình, metric, kết quả, sự cố của dq_ew (thay SQLite) |
| Tìm kiếm, log | OpenSearch (3 node), OpenSearch Dashboards; Loki, Fluent Bit | OpenSearch có VM; Loki, Fluent Bit chưa xác định | Nguồn log truy cập (MET-28) nếu log truy cập được đẩy vào đây |
| Giám sát | Prometheus, Alertmanager, Grafana | Chưa xác định | Nguồn heartbeat, dung lượng; kênh định tuyến cảnh báo |
| Phân tích | Superset | Đã cài | Báo cáo trên schema `metrics` của dq_ew |
| Cổng | Envoy Gateway, APIM, Load Balancer | Envoy đã cài; APIM, LB có VM | Công bố UI/API của dq_ew; xác thực |

"Chưa xác định" nghĩa là cột Trạng thái trong danh sách đang để trống. Danh sách không có SingleStore, trong khi `collect_s2.py` và `sources.json` được viết cho SingleStore (Q-15). Cột Version của các phần mềm cũng đang trống (Q-16).

## 2. Hiện trạng mã nguồn so với hạ tầng

### 2.1 Phần đã có

| Thành phần | File | Nội dung |
|---|---|---|
| Giao diện catalog trung lập | `dq_ew/catalog.py` | `CatalogAdapter` với 4 thao tác; `LocalCatalogAdapter` ghi `monitors.csv` |
| Adapter OpenMetadata | `datamind_deploy/openmetadata_adapter.py` | Đọc bảng, owner, Tier, cột; đếm cột PII chưa gắn tag theo tên cột; đọc upstream lineage 1 cấp; ghi bảng vào `config.db` |
| Adapter CSDL | `dq_ew/db_adapters.py` | Sinh SQL push-down cho 7 dialect: SQLite, DuckDB, PostgreSQL, MySQL/SingleStore, SQL Server, Oracle, ClickHouse |
| Kênh cảnh báo | `datamind_deploy/notifiers.py` | Webhook, SMTP, Kafka (`dq.alerts.out`), hàm `check_table_blocked` |
| DAG Airflow | `datamind_deploy/airflow_dags/` | 3 DAG gọi `POST /api/run` theo lịch cố định |
| Kho PostgreSQL | `datamind_deploy/pg_store.py` | DDL schema `config`, `metrics`; hàm chuyển cấu hình từ SQLite sang PostgreSQL |
| Triển khai | `datamind_deploy/Dockerfile`, `k8s/` | Deployment 2 replica, Service, HTTPRoute, NetworkPolicy |
| Test | `datamind_deploy/test_datamind.py` | 4 test với mock HTTP; đạt |

### 2.2 Vấn đề

| ID | Vấn đề | Vị trí | Tác động | Mức độ |
|---|---|---|---|---|
| CON-01 | `POST /api/run {"mode": "daily"}` gọi `scheduler.run_daily`, hàm này sinh dữ liệu giả lập bằng `warehouse_etl.generate_day_source_rows` rồi thu metric từ `warehouse.db` (SQLite). DAG trên Airflow do đó chạy trên dữ liệu giả lập, không chạm dữ liệu Datamind | `live_lab/scheduler.py`, `airflow_dags/*.py` | Bản triển khai chưa giám sát dữ liệu thật | Nghiêm trọng |
| CON-02 | Engine chỉ dùng SQLite (`sqlite3.connect` trong `engine.py`). `pg_store.py` chỉ có DDL và hàm chuyển cấu hình, engine không đọc/ghi PostgreSQL. Deployment không gắn volume; 2 replica giữ 2 bản SQLite riêng và mất khi pod khởi động lại | `dq_ew/engine.py`, `k8s/01-deployment.yaml` | Lịch sử học, sự cố, nhãn không bền vững và không nhất quán giữa replica | Nghiêm trọng |
| CON-03 | Không có adapter cho nơi chứa dữ liệu thật của Datamind: Iceberg (REST Catalog), Spark SQL. `db_adapters.py` không có dialect Spark/Iceberg; PostgreSQL trong danh sách là CSDL của nền tảng, chưa rõ có chứa dữ liệu nghiệp vụ | `dq_ew/db_adapters.py` | Không thu được K-01, K-02 | Nghiêm trọng |
| CON-04 | Danh mục bảng, monitor vẫn tự sinh và lưu tại `tables.csv`, `monitors.csv`, `config.db`. `sync_to_config_store` chỉ được gọi trong test, không có job nào đồng bộ định kỳ hay theo sự kiện từ OpenMetadata | `openmetadata_adapter.py`, `scheduler.py` | Danh mục của dq_ew lệch với catalog | Cao |
| CON-05 | `sync_to_config_store` gán `regulator = 1` khi Tier = 1 và `core = 0` cố định. 5 tiêu chí Tier bị ghi đè bằng giá trị suy ra từ Tier | `openmetadata_adapter.py` | Sai dữ liệu đầu vào tính Tier; tiêu chí "regulator" không suy ra được từ Tier | Cao |
| CON-06 | `create_or_update_monitor` gửi `PUT /dataQuality/testCases` thiếu định nghĩa test (test definition), test suite; `entityLink` dùng tên bảng ngắn thay vì FQN. Không có hàm đẩy kết quả từng lần đánh giá (test case result) và trạng thái sự cố sang OpenMetadata | `openmetadata_adapter.py` | Kết quả dq_ew không hiện trên OpenMetadata | Cao |
| CON-07 | MET-27 đếm cột PII theo danh sách tên cột cố định; không dùng tag do OpenMetadata tự phân loại và không dùng engine PII tiếng Việt hiện có | `openmetadata_adapter.py` | Bỏ sót cột PII đặt tên khác mẫu | Trung bình |
| CON-08 | `fetch_tables_metadata` chỉ lấy 200 bảng đầu, không phân trang; lineage chỉ lấy 1 cấp | `openmetadata_adapter.py` | Thiếu bảng khi danh mục lớn | Trung bình |
| CON-09 | DAG `check_p1_gate` chặn khi có bất kỳ P1 nào đang mở trên toàn hệ thống, không theo bảng; cổng nằm sau bước thu metric trong cùng DAG nên không chặn DAG nghiệp vụ khác. `check_table_blocked` (theo bảng và upstream) chưa được công bố qua API | `dag_dq_ew_k01_k02.py`, `notifiers.py` | Cổng chặn sai phạm vi | Cao |
| CON-10 | DAG chạy theo cron cố định (05:00, mỗi giờ, 06:00), không theo sự kiện hoàn tất pipeline | `airflow_dags/` | Đánh giá trước khi dữ liệu nạp xong hoặc trễ so với thời điểm nạp | Trung bình |
| CON-11 | NetworkPolicy chỉ mở egress tới PostgreSQL, Kafka, OpenSearch và DNS; không mở tới OpenMetadata, Airflow API, Iceberg REST Catalog, Spark, Prometheus, cổng 443 | `k8s/03-networkpolicy.yaml` | Adapter OpenMetadata và các nguồn khác bị chặn khi chạy trên cụm | Cao |
| CON-12 | UI/API công bố qua HTTPRoute `dgna-dev-dq.aequitas.dev` không có xác thực; API có thao tác ghi cấu hình và chạy job | `k8s/02-service-gateway.yaml`, `live_lab/web_app.py` | Bất kỳ ai truy cập được hostname đều sửa được cấu hình | Cao |
| CON-13 | Image chứa toàn bộ `live_lab` (ETL giả lập, dữ liệu mẫu) và chạy `live_lab/web_app.py` làm tiến trình chính | `Dockerfile` | Mã lab lẫn vào bản triển khai | Trung bình |
| CON-14 | Registry `registry.internal.aequitas.dev`, hostname webhook, SMTP trong manifest không có trong danh sách hạ tầng | `README.md`, `k8s/00-secret.yaml` | Chưa kiểm chứng | Chờ xác nhận |
| CON-15 | Chưa có nguồn cho MET-28 (log truy cập), MET-29 (quyền), MET-22 (dung lượng Ceph), MET-25 (heartbeat) trên hạ tầng thật | — | Các monitor governance và vận hành chưa có dữ liệu | Trung bình |

## 3. Nguyên tắc phân vai

OpenMetadata là nguồn chính thức (source of truth) cho danh mục. dq_ew chỉ giữ phần OpenMetadata không có: tham số phát hiện, trạng thái học, kết quả, sự cố, nhãn phản hồi.

| Thông tin | Nguồn chính thức | dq_ew |
|---|---|---|
| Bảng, cột, kiểu dữ liệu, FQN | OpenMetadata | Bản sao chỉ đọc, đồng bộ theo sự kiện |
| Owner, domain | OpenMetadata | Bản sao chỉ đọc; dùng định tuyến thông báo |
| Tier | OpenMetadata (tag `Tier.TierN`) | Khi có tag: dùng tag (tương đương `tier_override`). Khi chưa có: tính từ 5 tiêu chí và đề xuất gắn tag, không tự ghi |
| 5 tiêu chí Tier (regulator, core, ...) | OpenMetadata (custom property của bảng) | Bản sao chỉ đọc (Q-17) |
| Lineage | OpenMetadata (từ ingestion và OpenLineage của Airflow/Spark) | Bản sao chỉ đọc, nhiều cấp |
| Tag PII | OpenMetadata (tự phân loại và gắn tay) | Đối chiếu với engine PII (ENH-R5) |
| Profile bảng/cột (row count, null, distinct, min/max/mean) | OpenMetadata profiler, nếu đủ tần suất và phạm vi | Đọc làm metric; thiếu thì tự thu bằng Spark |
| Danh sách monitor được bật | OpenMetadata (test case, test suite) | Tham số phát hiện (`k_fail`, `params`, mùa vụ) giữ ở dq_ew, gắn theo FQN test case |
| Lịch sử metric, trạng thái SHADOW/ACTIVE, kết quả | dq_ew (PostgreSQL) | Đẩy kết quả tóm tắt sang OpenMetadata |
| Sự cố và nhãn đóng | Đồng bộ hai chiều dq_ew ↔ OpenMetadata Incident Manager | Nhãn đóng là đầu vào học lại |

## 4. Luồng kết nối đề xuất

```mermaid
flowchart LR
  subgraph SRC[Nguồn và nạp]
    AB[Airbyte / Hop / Debezium] --> KF[Kafka]
    KF --> SP[Spark / Flink]
    SP --> IC[(Iceberg trên Ceph)]
    AF[Airflow] --> SP
  end
  subgraph CAT[Catalog]
    OM[OpenMetadata]
  end
  IC -- ingestion, profiler --> OM
  AF -- OpenLineage --> OM
  OM -- sự kiện thay đổi --> DQ
  subgraph DQ[dq_ew]
    SYNC[Đồng bộ danh mục] --> COL[Thu metric]
    COL --> EVAL[Đánh giá + sự cố]
  end
  IC -- snapshot metadata --> COL
  OM -- profile --> COL
  AF -- dag run, task --> COL
  AB -- job status --> COL
  SP -- SQL push-down --> COL
  EVAL --> PG[(PostgreSQL HA)]
  EVAL -- kết quả, sự cố --> OM
  EVAL -- cảnh báo --> KF
  EVAL -- cổng P1 theo bảng --> AF
  PG --> SS[Superset]
```

### 4.1 Quy trình đưa bảng vào giám sát (onboarding)

| Bước | Chủ thể | Hành động | Kết quả |
|---|---|---|---|
| OB-01 | OpenMetadata Ingestion | Chạy ingestion metadata, lineage, profiler, tự phân loại PII cho schema thuộc phạm vi | Bảng có FQN, cột, lineage, profile |
| OB-02 | Chủ sở hữu bảng | Gắn owner, tag Tier, custom property 5 tiêu chí trên OpenMetadata | Bảng đủ thông tin tính Tier |
| OB-03 | dq_ew (job đồng bộ) | Nhận sự kiện tạo/sửa bảng qua event subscription (webhook) của OpenMetadata; đối soát toàn bộ hằng ngày để bù sự kiện bị mất | Bản sao danh mục trong `config.cfg_tables` |
| OB-04 | dq_ew | Chạy `suggest_monitors` theo Tier, schema thật và tag cột; tạo test case trên OpenMetadata ở trạng thái SHADOW | Danh sách monitor đề xuất hiện trên OpenMetadata |
| OB-05 | Chủ sở hữu bảng | Duyệt, sửa hoặc bỏ monitor đề xuất | Danh sách monitor chính thức |
| OB-06 | dq_ew | Backfill metric 90 ngày từ snapshot Iceberg, profile OpenMetadata hoặc Spark; chuyển ACTIVE khi đủ DEC-04 | Monitor bắt đầu đánh giá |

Khi schema đổi (sự kiện thay đổi cột từ OpenMetadata), dq_ew ghi MET-09, học lại monitor của cột bị đổi (T12) và đề xuất monitor cho cột mới.

### 4.2 Nguồn metric theo hạ tầng

| Nguồn | Cách lấy | Metric | Ghi chú |
|---|---|---|---|
| Iceberg REST Catalog | Đọc metadata bảng qua HTTP, phần `snapshots[].summary` (`added-records`, `total-records`, `total-files-size`), `timestamp-ms` | MET-01, MET-02, MET-03, MET-05, MET-06, MET-08, MET-22 (theo bảng) | Không cần quét dữ liệu; dùng được thư viện chuẩn |
| OpenMetadata profiler | Đọc table profile, column profile qua API | MET-02, MET-10, MET-11, MET-12 | Phụ thuộc tần suất và cấu hình mẫu (sampling) của profiler (Q-18) |
| Spark SQL (Spark Operator) | Job push-down chạy SQL do `db_adapters` sinh, dialect mới `spark_iceberg`; chỉ trả kết quả tổng hợp | MET-04, MET-10..MET-18, MET-31, RULE | Dùng khi profiler không đủ, cần theo phân đoạn hoặc theo quy tắc |
| Airflow REST API | DAG run, task instance: trạng thái, thời lượng, thời điểm bắt đầu/kết thúc | MET-19, MET-20, MET-21, LOAD_PROGRESS | |
| Airbyte API, Kafka Connect REST (Debezium) | Trạng thái job/connector, số bản ghi, độ trễ | MET-01, MET-07, MET-20, MET-23 | |
| Kafka | Consumer lag theo topic, partition | MET-23 | |
| Prometheus | Dung lượng Ceph, trạng thái pod dq_ew | MET-22, MET-25 | Phụ thuộc trạng thái cài đặt Prometheus |
| OpenMetadata | Owner, mô tả, tag, sự kiện thay đổi schema | MET-09, MET-26, MET-27 | |
| Log truy cập (OpenSearch hoặc Loki) | Truy vấn đếm theo user × giờ | MET-28 | Nguồn log truy cập chưa xác định (Q-19) |
| Hệ thống phân quyền của lakehouse | Snapshot quyền | MET-29 | Nguồn chưa xác định (Q-19) |
| dbt | `run_results.json` | MET-14 | Khi dbt Runner được cài |

Mọi nguồn ghi vào cùng hợp đồng điểm đo của `push` (`table_name` theo FQN, `metric`, `observed_for`, `collected_at`, `value`, ...). Nguồn chạy ngoài dq_ew gửi qua topic Kafka `dq.metrics.in`.

### 4.3 Kích hoạt đánh giá

- DAG nghiệp vụ khi ghi xong bảng phát sự kiện dataset (Airflow Datasets/Assets). DAG của dq_ew lắng nghe sự kiện này để thu và đánh giá đúng bảng vừa nạp, thay cho cron cố định.
- Job thu và đánh giá chạy dưới dạng pod riêng (KubernetesPodOperator hoặc SparkApplication), không chạy trong tiến trình web.
- K-03 (metadata, heartbeat) giữ lịch theo giờ.

### 4.4 Phát hành kết quả

| Kênh | Nội dung |
|---|---|
| OpenMetadata | Kết quả mỗi lần đánh giá ghi vào test case tương ứng; sự cố đồng bộ trạng thái New → Ack → Assigned → Resolved và lý do đóng theo hai chiều |
| Cổng chặn P1 | API `GET /api/gate?table=<FQN>` trả trạng thái chặn theo bảng và upstream; DAG nghiệp vụ gọi trước bước ghi xuống tầng dưới |
| Kafka `dq.alerts.out` | Sự kiện cảnh báo cho hệ thống khác |
| Alertmanager hoặc webhook chat | Định tuyến P1, P2 theo owner; dùng Alertmanager nếu đã cài để có gom và tắt tạm (silence) |
| Superset | Báo cáo trên schema `metrics` của PostgreSQL |

## 5. Đánh đổi

| Lựa chọn | Phương án A | Phương án B | Điều kiện chọn |
|---|---|---|---|
| Nguồn metric cột | OpenMetadata profiler: không viết thêm truy vấn, dùng chung với catalog | Spark push-down: chủ động tần suất, phân đoạn, rule | A khi profiler chạy hằng ngày và đủ metric; B cho metric phân đoạn, RULE, bảng Tier 1 cần tần suất cao |
| Nơi lưu danh sách monitor | Test case trên OpenMetadata | `cfg_monitors` trong PostgreSQL | Giữ cả hai: OpenMetadata giữ "monitor nào bật", PostgreSQL giữ tham số phát hiện. Phụ thuộc khả năng test definition tùy biến của phiên bản OpenMetadata (Q-16) |
| Nhận thay đổi danh mục | Event subscription (đẩy) | Đối soát định kỳ (kéo) | Dùng cả hai: đẩy để kịp thời, kéo hằng ngày để bù sự kiện mất |
| Định tuyến cảnh báo | Alertmanager | Webhook trực tiếp từ dq_ew | Alertmanager khi đã cài; webhook là phương án dự phòng |

## 6. Kế hoạch bổ sung

| Bước | Nội dung | Xử lý | Điều kiện hoàn thành | Phụ thuộc |
|---|---|---|---|---|
| DM-1 | Tách lõi engine khỏi lab: lớp lưu trữ trừu tượng cho engine, triển khai PostgreSQL; image chỉ gồm `dq_ew` và `datamind_deploy`; web và job chạy tách tiến trình; khóa đánh giá để 2 replica không chạy trùng | CON-01, CON-02, CON-13 | 21 test lõi chạy được với cả SQLite và PostgreSQL; `/api/run` trên bản triển khai không còn gọi `warehouse_etl` | — |
| DM-2 | Bảo mật và mạng: xác thực qua Envoy (OIDC) hoặc dùng SSO của OpenMetadata; phân quyền đọc/ghi; bổ sung egress tới OpenMetadata, Airflow, Iceberg REST Catalog, Prometheus; secret qua External Secrets/Vault | CON-11, CON-12 | Không gọi được API ghi khi chưa đăng nhập; kết nối được tới các dịch vụ trên từ pod | Q-20 |
| DM-3 | Đồng bộ catalog: event subscription và đối soát hằng ngày; phân trang; lineage nhiều cấp; đọc Tier từ tag và 5 tiêu chí từ custom property; bỏ suy diễn `regulator` từ Tier | CON-04, CON-05, CON-08 | Danh mục `cfg_tables` khớp OpenMetadata 100% sau đối soát | Q-17 |
| DM-4 | Thu metric không quét dữ liệu: adapter Iceberg REST Catalog (snapshot), OpenMetadata profile, Airflow API, Airbyte API, Kafka Connect REST | CON-03 (phần 1) | Thu được MET-01, 02, 05, 06, 19, 20 cho 1 bảng Tier 1 thí điểm | Q-15, Q-18, trạng thái cài Iceberg REST Catalog |
| DM-5 | Thu metric bằng Spark: dialect `spark_iceberg` trong `db_adapters.py`; SparkApplication chạy SQL push-down, chỉ trả kết quả tổng hợp; giới hạn tài nguyên trên Executor Pool | CON-03 (phần 2) | Thu được MET-04, 10–18 cho bảng thí điểm; kết quả khớp truy vấn kiểm chứng thủ công | DM-4 |
| DM-6 | Đẩy kết quả sang OpenMetadata: test definition của dq_ew, test case theo FQN, ghi kết quả, đồng bộ trạng thái sự cố hai chiều và lý do đóng | CON-06 | Kết quả và sự cố của bảng thí điểm hiện trên trang bảng của OpenMetadata; đóng sự cố trên OpenMetadata cập nhật nhãn trong dq_ew | Q-16 (khả năng API đã xác nhận) |
| DM-7 | Kích hoạt theo sự kiện và cổng chặn: DAG lắng nghe dataset; API cổng theo bảng; mẫu task cổng cho DAG nghiệp vụ | CON-09, CON-10 | DAG thí điểm bị chặn khi bảng upstream có P1, không bị chặn bởi P1 của bảng khác | Q-13 |
| DM-8 | Governance và vận hành: MET-27 dùng tag OpenMetadata và engine PII; MET-22, MET-25 từ Prometheus; MET-28, MET-29 sau khi chốt nguồn | CON-07, CON-15 | Mỗi metric có nguồn thật hoặc được đánh dấu "chưa có nguồn" trong cấu hình | Q-19 |
| DM-9 | Kênh cảnh báo và báo cáo: Alertmanager (nếu đã cài) hoặc webhook; topic `dq.alerts.out`; dashboard Superset trên schema `metrics` | — | P1 thí điểm đến đúng owner; dashboard đọc trực tiếp PostgreSQL | Q-20 |
| DM-10 | Test tích hợp: chạy OpenMetadata, Airflow, Iceberg REST Catalog, PostgreSQL, Kafka bằng container trong CI hoặc trên namespace thử nghiệm; kịch bản end-to-end cho bảng thí điểm | — | Kịch bản: nạp → thu → đánh giá → sự cố → hiện trên OpenMetadata → đóng → học lại chạy trọn | DM-1..DM-7 |

Thứ tự đề xuất: DM-1 và DM-2 trước (điều kiện để chạy trên cụm), sau đó DM-3, DM-4, DM-6 cho một bảng Tier 1 thí điểm, rồi mở rộng DM-5, DM-7, DM-8, DM-9. Thời lượng từng bước: Chưa xác định.

## 7. Cần xác nhận

Tiếp nối Q-01 đến Q-14 tại `docs/KE_HOACH_TEST_UI.md`.

| ID | Nội dung | Chủ thể xác nhận |
|---|---|---|
| Q-15 | Dữ liệu nghiệp vụ cần giám sát trên môi trường DEV nằm ở đâu: Iceberg trên Ceph, PostgreSQL, hay SingleStore (không có trong danh sách hạ tầng). Có công cụ truy vấn SQL tương tác (Trino, StarRocks...) ngoài Spark không | Chưa xác định |
| Q-16 | Đã trả lời một phần (15/12/2026): phiên bản OpenMetadata đang dùng hỗ trợ test definition tùy biến, ghi kết quả test case và Incident Manager qua API. Còn mở: số hiệu phiên bản của OpenMetadata, Airflow, Airbyte, Spark, Iceberg REST Catalog | Chưa xác định |
| Q-17 | 5 tiêu chí Tier được lưu trên OpenMetadata dưới dạng nào (custom property, tag, glossary); ai gắn tag Tier | Chưa xác định |
| Q-18 | OpenMetadata profiler đang chạy với tần suất, phạm vi schema và tỷ lệ lấy mẫu nào | Chưa xác định |
| Q-19 | Nguồn log truy cập dữ liệu (MET-28) và nguồn snapshot quyền (MET-29) trên Datamind | Chưa xác định |
| Q-20 | Cơ chế xác thực dùng chung trên Envoy Gateway/APIM (OIDC, Keycloak hoặc khác); registry image nội bộ; nơi quản lý secret; kênh chat nội bộ nhận cảnh báo | Chưa xác định |
| Q-21 | Trạng thái cài đặt của Iceberg REST Catalog, dbt Runner, Prometheus, Alertmanager, Grafana, Loki (cột Trạng thái đang trống) | Chưa xác định |
| Q-22 | Bảng Tier 1 nào được chọn làm thí điểm | Chưa xác định |
