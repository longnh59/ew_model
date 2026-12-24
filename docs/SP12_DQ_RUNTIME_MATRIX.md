# SP-12 — Ma trận Độ phủ Runtime 16 Nhóm DQ × 7 Dialect CSDL

**Nguyên tắc công bố trung thực (SP-12 Phase 4):**
- Chỉ sử dụng đúng 6 trạng thái chuẩn: `IMPLEMENTED`, `CONNECTED`, `VERIFIED_LOCAL`, `VERIFIED_LIVE`, `UNVERIFIED`, `NOT_SUPPORTED`.
- **TUYỆT ĐỐI KHÔNG** gán `VERIFIED_LOCAL` / `VERIFIED_LIVE` hay `PASS` cho các dialect chưa cài driver hoặc chưa có máy chủ thực.
- **Mọi ô `VERIFIED_LOCAL` dưới đây đều đã đi xuyên suốt chuỗi runtime thật:**
  `Config (save_monitor) -> MultiDBConnector (SQLite read-only push-down) -> SP07MonitoringScheduler -> dq_ew.Engine -> Incident -> Outbox Notification -> Owner -> Source Mutation -> Remeasurement -> verify_incident_recovery -> Manual Close -> Audit Log` (kiểm chứng bởi `datamind_deploy/test_sp12_16dq_e2e_matrix.py`).

---

## 1. Trạng thái Kết nối 16 Nhóm DQ So với SP-11

| Nhóm DQ | Tên nghiệp vụ | Trạng thái SP-11 | Trạng thái SP-12 (Runtime thật) | Bộ thu thập Push-Down & Engine |
|---|---|---|---|---|
| **DQ-01** | Freshness / Độ tươi dữ liệu | CONNECTED_VERIFIED | **VERIFIED_LOCAL (6/6 trạng thái)** | `MAX(watermark_col)` push-down -> `dq_ew.Engine (RULE)` |
| **DQ-02** | Volume / Khối lượng bản ghi | CONNECTED_VERIFIED | **VERIFIED_LOCAL (6/6 trạng thái)** | `COUNT(*)` push-down -> `dq_ew.Engine (MAD)` |
| **DQ-03** | Completeness / Tỷ lệ NULL | CONNECTED_VERIFIED | **VERIFIED_LOCAL (6/6 trạng thái)** | `SUM(CASE WHEN col IS NULL OR col='')` -> `dq_ew.Engine (MAD)` |
| **DQ-04** | Uniqueness / Trùng khóa | CONNECTED_VERIFIED | **VERIFIED_LOCAL (6/6 trạng thái)** | `COUNT(*) - COUNT(DISTINCT col)` -> `dq_ew.Engine (RULE)` |
| **DQ-05** | Validity / Hợp lệ giá trị | NOT_CONNECTED | **VERIFIED_LOCAL (6/6 trạng thái + 6 sub-rule)** | Range, Enum, Format, Regex, Business Rule, Conditional Required -> `dq_ew.Engine (RULE)` |
| **DQ-06** | Consistency / Nhất quán | NOT_CONNECTED | **VERIFIED_LOCAL (6/6 trạng thái + 4 sub-rule)** | Column compare, Cross-table JOIN, Date order, Detail vs Summary sum -> `dq_ew.Engine (RULE)` |
| **DQ-07** | Referential Integrity / Khóa ngoại | NOT_CONNECTED | **VERIFIED_LOCAL (6/6 trạng thái + 4 sub-rule)** | `LEFT JOIN dim` (FK, Orphan, Missing/Late dimension) -> `dq_ew.Engine (RULE)` |
| **DQ-08** | Distribution Drift / Trôi phân phối | NOT_CONNECTED | **VERIFIED_LOCAL (6/6 trạng thái + categorical/numeric)** | Push-down histogram `GROUP BY` -> `dq_ew.detect.psi` -> `dq_ew.Engine (RULE)` |
| **DQ-09** | Schema Drift / Trôi cấu trúc | NOT_CONNECTED | **VERIFIED_LOCAL (6/6 trạng thái)** | Metadata snapshot (`PRAGMA`/`information_schema`) -> `dq_ew.detect.classify_schema_diff` + nullability check |
| **DQ-10** | Pipeline / Batch ETA | CONNECTED_VERIFIED | **VERIFIED_LOCAL (6/6 trạng thái)** | Checkpoint table read-only -> ETA tính từ tiến độ thực -> `dq_ew.Engine (RULE)` |
| **DQ-11** | Reconciliation / Đối soát nguồn-đích | CONNECTED_VERIFIED | **VERIFIED_LOCAL (6/6 trạng thái)** | Push-down `SUM(src)` vs `SUM(tgt)` -> `dq_ew.Engine (RULE)` |
| **DQ-12** | Lineage Impact & Cascade | CONNECTED_VERIFIED | **VERIFIED_LOCAL (6/6 trạng thái)** | Live `spm05_incident` upstream + `lineage.traverse_downstream` -> `dq_ew.Engine (RULE)` |
| **DQ-13** | Timeliness / Đến muộn theo event_time | NOT_CONNECTED | **VERIFIED_LOCAL (6/6 trạng thái)** | Push-down `ingestion_time - event_time > SLA` + future_ts + backfill flag -> `dq_ew.Engine (RULE)` |
| **DQ-14** | Segment Coverage / Mất phân đoạn | CONNECTED_VERIFIED | **VERIFIED_LOCAL (6/6 trạng thái)** | Push-down `GROUP BY segment_col` -> `dq_ew.Engine (RULE)` |
| **DQ-15** | Cross-Metric Correlation | NOT_CONNECTED | **VERIFIED_LOCAL (6/6 trạng thái)** | Push-down `GROUP BY business_date` (vol, null_rate, rev, fail_rate) -> Pearson/Ratio drift -> `dq_ew.Engine (RULE)` |
| **DQ-16** | Data Contract / Hợp đồng dữ liệu | NOT_CONNECTED | **VERIFIED_LOCAL (6/6 trạng thái)** | Versioned schema + types + allowed_values + unique key + SLA lag -> breaking contract notification |

---

## 2. Ma trận Đầy đủ 16 Nhóm DQ × 7 Dialect CSDL (112 Ô)

Trạng thái môi trường máy cục bộ khi chạy kiểm thử SP-12 (Python `3.12.13`):
- `sqlite3`: **Có sẵn (stdlib)** -> thực thi thật, `VERIFIED_LOCAL`.
- `duckdb`, `psycopg`/`psycopg2`, `pymysql`, `pyodbc`, `oracledb`, `clickhouse_connect`: **Chưa cài đặt trên máy cục bộ** -> sinh SQL push-down và nhánh thực thi DB-API 2.0 đã **IMPLEMENTED & CONNECTED** trong `datamind_deploy/sp12_dq_collectors.py` & `datamind_deploy/sp07_config_and_scheduler.py`, nhưng **chưa chạy trên DB thật** nên ghi trung thực là **`UNVERIFIED`** (có kiểm thử tự động xác nhận trả `UNVERIFIED` thay vì giả mạo `PASS`).

| Nhóm DQ | SQLite (`sqlite`) | DuckDB (`duckdb`) | PostgreSQL (`postgresql`) | SingleStore / MySQL (`mysql_singlestore`) | SQL Server (`sqlserver`) | Oracle (`oracle`) | ClickHouse (`clickhouse`) |
|---|---|---|---|---|---|---|---|
| **DQ-01** Freshness | `VERIFIED_LOCAL` | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED, PG opt-in)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* |
| **DQ-02** Volume | `VERIFIED_LOCAL` | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED, PG opt-in)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* |
| **DQ-03** Completeness | `VERIFIED_LOCAL` | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED, PG opt-in)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* |
| **DQ-04** Uniqueness | `VERIFIED_LOCAL` | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED, PG opt-in)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* |
| **DQ-05** Validity | `VERIFIED_LOCAL` | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED, PG opt-in)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* |
| **DQ-06** Consistency | `VERIFIED_LOCAL` | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED, PG opt-in)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* |
| **DQ-07** Ref. Integrity | `VERIFIED_LOCAL` | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED, PG opt-in)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* |
| **DQ-08** Dist. Drift (PSI) | `VERIFIED_LOCAL` | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED, PG opt-in)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* |
| **DQ-09** Schema Drift | `VERIFIED_LOCAL` | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED, PG opt-in)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* |
| **DQ-10** Pipeline ETA | `VERIFIED_LOCAL` | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED, PG opt-in)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* |
| **DQ-11** Reconciliation | `VERIFIED_LOCAL` | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED, PG opt-in)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* |
| **DQ-12** Lineage Impact | `VERIFIED_LOCAL` | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED, PG opt-in)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* |
| **DQ-13** Timeliness | `VERIFIED_LOCAL` | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED, PG opt-in)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* |
| **DQ-14** Segment Cov. | `VERIFIED_LOCAL` | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED, PG opt-in)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* |
| **DQ-15** Cross-Metric | `VERIFIED_LOCAL` | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED, PG opt-in)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* |
| **DQ-16** Data Contract | `VERIFIED_LOCAL` | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED, PG opt-in)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* | `UNVERIFIED` *(CONNECTED)* |

> **Tổng kết ma trận 112 ô:**
> - `VERIFIED_LOCAL`: **16/112 ô** (100% SQLite cho cả 16 nhóm DQ × 6 trạng thái = 96 ca E2E thật).
> - `UNVERIFIED` (đã `IMPLEMENTED` + `CONNECTED` push-down SQL + parameter binding + read-only session, chờ cài driver & kết nối máy chủ DEV để nâng lên `VERIFIED_LIVE`): **96/112 ô** (DuckDB, PostgreSQL, SingleStore/MySQL, SQL Server, Oracle, ClickHouse).
> - `NOT_SUPPORTED`: **0/112 ô** (riêng `DQ-05 regex` trên SQL Server / Oracle hiện fallback kiểm tra `IS NULL OR = ''` do khác biệt cú pháp regex thuần SQL và được ghi nhận nâng cấp khi có môi trường live DEV).
