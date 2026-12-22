# SP-M04 — Kiến Trúc Nghiệp Vụ & Doanh Nghiệp (Enterprise Business Architecture)

- **Mã sprint:** SP-M04 — Enterprise Data Quality Early Warning Coverage
- **Phạm vi:** 100% OFFLINE (không dựng OpenMetadata, không Docker/K8s, không Datamind, không sửa `live_lab/`, không tạo engine thứ hai)
- **Vai trò:** Agent 1 — Enterprise Architect, Business Analyst, Data Governance Lead

---

## 1. Phân Loại 5 Năng Lực Nghiệp Vụ & 9 Trạng Thái Sự Kiện

### 1.1. Năm loại năng lực cảnh báo chất lượng dữ liệu

| Loại năng lực | Định nghĩa nghiệp vụ | Phạm vi áp dụng hợp lệ | Quy tắc gắn nhãn |
|---|---|---|---|
| **PREVENTIVE** | Kiểm tra trước khi dữ liệu/báo cáo được công bố xuống người dùng cuối | Data Contract (`DQ-16`), Schema Breaking Check (`DQ-09`), Pre-publish Gate (`POL-01` / `Q-57` gắn nhãn chưa đủ dữ liệu) | Phải có cơ chế kiểm tra trước bước phát hành |
| **PREDICTIVE** | Dự báo nguy cơ vi phạm SLA / ngưỡng trong tương lai trước khi sự cố xảy ra thực tế | Batch ETA (`LW-04`), Dung lượng `DAYS_LEFT` (`LW-11`), xu hướng suy giảm có thời hạn dự phóng | **Cấm** gắn nhãn `PREDICTIVE` cho các phép đo chỉ phát hiện sau khi sự cố đã xảy ra |
| **EARLY_DETECTION** | Phát hiện bất thường ngay tại tầng nguồn/staging hoặc xu hướng trượt sớm (`CUSUM`, `PSI`, segment drop) trước khi lan truyền sang báo cáo điều hành | Volume (`DQ-02`), Completeness (`DQ-03`), Distribution Drift (`DQ-08`), Coverage (`DQ-14`), Cross-metric (`DQ-15`), Pipeline Health (`DQ-10`), Timeliness (`DQ-13`) | Cần chứng minh phát hiện trước thời điểm `business_impact_at` |
| **DETECTIVE** | Phát hiện vi phạm đã xảy ra trên dữ liệu đã ghi nhận | Uniqueness (`DQ-04`), Validity (`DQ-05`), Consistency (`DQ-06`), Referential Integrity (`DQ-07`), Business Reconciliation (`DQ-11`) | Không ép gắn nhãn dự báo cho các luật đối soát/ràng buộc sau khi dữ liệu đã nạp |
| **RECOVERY** | Xác nhận dữ liệu/downstream đã thực sự trở lại trạng thái đạt yêu cầu trước khi đóng sự cố | Mọi nhóm `DQ-01..DQ-16` có điều kiện xác minh đo lại độc lập (`remeasurement_evidence`) | Không tự động đóng sự cố con khi sự cố gốc phục hồi nếu chưa kiểm chứng downstream |

### 1.2. Phân biệt 9 trạng thái bất thường & sự kiện vận hành

1. **Data anomaly:** Biến động thống kê ngoài dải lịch sử (`MAD`, `HOLT_WINTERS`, `STL`, `CUSUM`, `PSI`) — **không** mặc định là P1.
2. **Data quality violation:** Vi phạm trực tiếp luật chất lượng, ngưỡng hợp đồng hoặc ràng buộc dữ liệu (`RULE`, `CONTRACT`, `RECONCILIATION`).
3. **Pipeline failure:** Lỗi chạy job ETL/ELT (`FAILED`, treo, retry liên tục, thiếu dependency) — tách bạch với chất lượng dữ liệu (`job_execution_success != data_quality_success`).
4. **Business rule violation:** Sai lệch logic nghiệp vụ đa cột hoặc đối soát tài chính giữa nguồn – đích (`DQ-05`, `DQ-06`, `DQ-11`).
5. **Monitoring failure:** Lỗi thu thập, timeout truy vấn nguồn (`UC-17`), mất kết nối nguồn — không suy diễn thành `PASS`.
6. **Missing evidence:** Thiếu dữ liệu lịch sử, mẫu số nhỏ (`denominator < min_denominator`), thiếu `expected_total` — trả `SKIP` / `INSUFFICIENT_DATA` / `UNAVAILABLE`, tuyệt đối không trả `PASS`.
7. **Expected business change:** Thay đổi do ngày lễ, cuối tháng/cuối quý hoặc biến động nghiệp vụ đã giải thích được.
8. **Maintenance:** Cửa sổ bảo trì được phê duyệt (`maintenance_window`) — loại trừ đúng phạm vi `maintenance_scope`.
9. **Approved exception:** Ngoại lệ / thay đổi schema / bút toán điều chỉnh đã được steward phê duyệt kèm người duyệt và thời hạn hiệu lực.

---

## 2. Kiến Trúc Theo 4 Lớp TOGAF

| Lớp TOGAF | Thành phần hiện có (Base SP-M03) | Mở rộng đề xuất trong SP-M04 (Offline, Feature-Flagged) | Ranh giới chưa duyệt |
|---|---|---|---|
| **Business Architecture** | 55 Use Case (`UC-01..55`), 6 State Machine (`SM-01..06`), 10 Policy (`POL-01..10`), 4 cấp Tier & ưu tiên `P1..P4` | Danh mục chuẩn 16 năng lực `DQ-01..DQ-16`, cấu trúc `OperatorIncidentSummary` tiếng Việt, 5 loại năng lực | Các `Q-39..Q-61`, `Q-M02.1-*`, `Q-M03-*`, `Q-M04-*` giữ trạng thái `Chưa xác định` |
| **Data Architecture** | `metric_point`, `result`, `incident`, `notification`, `monitor_state`, `eta_contracts`, `batch_lifecycle`, `om_iam_catalog` | `dq_ew/config/dq_scenario_catalog.json` (template cảnh báo), hợp đồng Data Contract offline, aggregate reconciliation dùng `Decimal`, đồ thị lineage 5 domain / 50 bảng | Schema thực trên OpenMetadata DEV/Prod chờ SP-06/DEV verification |
| **Application Architecture** | `dq_ew.Engine` (lõi duy nhất), `detect.py`, `ml_layer.py`, `rules_validator.py`, `eta_*`, `datamind_deploy/*` | Tích hợp trực tiếp vào `dq_ew.Engine._eval()` dưới các cờ `spm04.*` (mặc định `false`): `dq_core_dimensions`, `dq_statistical`, `dq_pipeline_contract`, `dq_reconciliation`, `operator_summary`, `datamind_deploy/enterprise_lineage.py` | Không tạo engine thứ hai; không sửa `live_lab/` UI |
| **Technology Architecture** | Python 3.11+ stdlib (`dq_ew`), SQLite cục bộ, 7 SQL dialect push-down (`db_adapters.py`), CI GitHub Actions | Chạy 100% offline trên Python stdlib + SQLite in-memory/disk; benchmark `benchmarks/enterprise_dq_v1/` có scale test 100 / 1.000 / 5.000 assets | Không cài OpenMetadata, Docker, K8s hay kết nối Datamind |

---

## 3. Sơ Đồ C4 Context, Container & Component

### 3.1. C4 Context (Mức Ngữ Cảnh Hệ Thống)

```mermaid
flowchart LR
    OP["Người vận hành & Data Steward"] --> OM["OpenMetadata / Operator Workspace<br/>(Mock Offline trong SP-M04)"]
    ENG_SRC["Nguồn DWH / Lakehouse / ETL<br/>(7 SQL Dialects / Synthetic Offline)"] --> EW["EW Enterprise DQ Engine<br/>(dq_ew.Engine)"]
    EW --> OM
    EW --> NOTIF["Delivery Outbox & Kênh Cảnh Báo<br/>(FakeDeliveryTransport Offline)"]
    NOTIF --> OP
    EW --> AI["Read-Only AI Diagnostic Advisor<br/>(Aggregates Only, Không PII)"]
    AI --> OP
```

### 3.2. C4 Container (Mức Container Logic — Offline Architecture)

```mermaid
flowchart TB
    subgraph CORE["Container: dq_ew (Core Engine - Python Stdlib)"]
        CAT["dq_scenario_catalog.json<br/>(Alert Templates)"]
        ENG["dq_ew.Engine<br/>(Single Runtime Core)"]
        DET["Detectors: detect.py + ml_layer.py +<br/>dq_core_dimensions + dq_statistical +<br/>dq_pipeline_contract + dq_reconciliation"]
        ETA["ETA & Contracts (SP-M02..M03)<br/>eta_contracts + batch_lifecycle + expected_total + eta_uncertainty"]
        SUM["operator_summary.py<br/>(Standard Vietnamese Summary)"]
        SQLITE[("SQLite Metrics & State Store")]
        CAT --> ENG
        ENG --> DET
        ENG --> ETA
        ENG --> SUM
        ENG --> SQLITE
    end

    subgraph INTEG["Container: datamind_deploy (Integration & Governance Offline)"]
        LIN["enterprise_lineage.py<br/>(RCA, Impact, Owner Resolution)"]
        IAM["om_iam_catalog.py & openmetadata_adapter.py<br/>(Offline Contract & RBAC)"]
        DEL["delivery_reliability.py<br/>(Outbox, Lease Fencing, DLQ)"]
        SYNC["om_offline_sync.py & om_e2e_service.py"]
        ENG --> LIN
        LIN --> IAM
        ENG --> DEL
        ENG --> SYNC
    end

    subgraph BENCH["Container: benchmarks/enterprise_dq_v1 (Independent Validation)"]
        GEN["120+ Templates & 5 Domains Generator"]
        RUN["Real-Engine L1..L8 Runner & Scale Harness"]
        GEN --> RUN
        RUN --> ENG
        RUN --> LIN
        RUN --> DEL
    end
```

### 3.3. C4 Component & Luồng Phát Hiện — Tương Quan — Phục Hồi

```mermaid
flowchart LR
    M["L1: Metric Ingestion<br/>(Aggregate SQL / Payload)"] --> D["L2: Engine._eval()<br/>(RULE/MAD/HW/STL/CUSUM/PSI/<br/>STATE_DIFF/SP-M04 Detectors)"]
    D --> R["L3: Risk & Policy Gate<br/>(Tier, Severity, Holiday, Maintenance, Exception)"]
    R --> I["L4: Incident Creation & Correlation<br/>(2-period attach, Lineage parent/child)"]
    I --> RCA["L5: Root Cause & Business Impact<br/>(enterprise_lineage.py)"]
    RCA --> OWN["L6: Owner & Team Routing<br/>(IAM / Catalog, Active Owner Check)"]
    OWN --> DEL["L7: Delivery Confirmation<br/>(Outbox, Retry, Fallback, DLQ)"]
    DEL --> REC["L8: Recovery Verification<br/>(Independent Remeasurement + Downstream Check)"]
```

---

## 4. Ranh Giới Yêu Cầu Gốc vs Mở Rộng Đề Xuất SP-M04

| Nhóm | Nguồn gốc | Trạng thái phê duyệt |
|---|---|---|
| **Yêu cầu gốc** | Báo cáo *"Cảnh báo sớm chất lượng dữ liệu"*, `UC-01..UC-55`, `SM-01..SM-06`, `POL-01..POL-10`, `MET-01..MET-31`, `monitors.csv` (55 monitor) | Đặc tả cơ sở của dự án (trừ các `Q-39..Q-61` đang chờ xác nhận chính thức) |
| **Mở rộng đề xuất SP-M04** | Phủ toàn diện `DQ-01..DQ-16` (đặc biệt `DQ-05/06/07` mở rộng, `DQ-11` đối soát `Decimal` đa tầng, `DQ-12` RCA/Impact 50 bảng, `DQ-15` cross-metric, `DQ-16` Data Contract offline, `dq_scenario_catalog.json`, `OperatorIncidentSummary`) | **Đề xuất kỹ thuật R&D (chưa phê duyệt chính sách Production)** — bảo vệ bằng cờ `spm04.* = false` mặc định |
