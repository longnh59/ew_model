# SP-M05 — Kiến Trúc Sản Phẩm (OpenMetadata-First Operator Experience)

- **Mã sprint:** SP-M05 — OpenMetadata-First Operator Experience & AI-Assisted Incident Management
- **Nhánh:** `feat/spm05-om-operator-experience` | **Base commit:** `993ff520bfcc63b84ab0f087087bf871683b46a6`
- **Vai trò:** Agent 1 — Principal Product Architect, TOGAF Enterprise Architect
- **Trạng thái môi trường:** **Workspace tích hợp thử nghiệm OFFLINE (`http://127.0.0.1:8766/`)** — không tuyên bố đã nhúng vào OpenMetadata Production thật.

---

## 1. Phân Định Ranh Giới Trách Nhiệm (OpenMetadata-First)

| Miền năng lực | Cung cấp bởi OpenMetadata (Nguồn chuẩn mục tiêu) | Mở rộng bởi EW Engine (`dq_ew` + `datamind_deploy`) | Mô phỏng Offline trong SP-M05 | Cần xác minh khi nối DEV (SP-06) |
|---|---|---|---|---|
| **Danh tính & Phân quyền** | User, Team, Role, Policy, SSO/OIDC | Kiểm tra quyền mỗi API theo scope tài sản (không lưu mật khẩu riêng) | `om_spm05_iam.py` (12 user, 5 team, 6 vai trò, bộ chuyển danh tính demo) | Khớp SSO JWT & chính sách RBAC phiên bản OM DEV |
| **Catalog & Lineage** | Database, Schema, Table, Column, Pipeline, Dashboard, Domain, Data Product, Owner, Lineage | Phân tích RCA (Top-1/Top-3), phạm vi ảnh hưởng đa domain, phát hiện vòng lặp & asset thiếu owner (`enterprise_lineage.py`) | Fixture doanh nghiệp 5 domain / 50 bảng / 10 pipeline / 10 báo cáo / 5 dashboard | API phân trang Lineage, Column-level lineage & DataProduct |
| **Phát hiện & Dự báo** | TestDefinition, TestCase, TestSuite, TestCaseResult | Toàn bộ `dq_ew.Engine` (16 nhóm DQ, 9 detector core, 4 ML, SP-M02..M04) | Chạy thật qua `dq_ew.Engine` (SQLite) cho các kịch bản có detector + ghi nhãn `WORKFLOW_FIXTURE` khi cần | Mapping custom test (`CUSUM`, `PSI`, `ETA`) sang OM TestDefinition |
| **Sự cố, AI & Vận hành** | Incident / TestCaseResolutionStatus / Task | Tương quan sự cố, AI Advisor chỉ đọc có bằng chứng, vòng đời phê duyệt HITL 8 trạng thái, đo lại xác minh phục hồi, Delivery Outbox F-56 | `om_spm05_service.py` + `om_workspace_server.py` (`:8766`) + Local Evidence AI / Fake Outbox | Đồng bộ 2 chiều trạng thái đóng (`Q-59`) & Thread/Task API |

---

## 2. TOGAF Business Capability Map (Mermaid)

```mermaid
flowchart TB
    ENT["Enterprise Data Quality Operations<br/>(OpenMetadata-First Workspace)"]

    subgraph G1["1. Vận hành cá nhân & Sự cố"]
        C1["Công việc của tôi (My Workspace)"]
        C2["Trung tâm sự cố & SLA"]
        C3["Xác minh phục hồi & Đóng thủ công"]
    end

    subgraph G2["2. Quan sát Sức khỏe Dữ liệu"]
        C4["Drill-down Enterprise -> Column -> Incident"]
        C5["Status Grid 9 trạng thái (Airflow-style)"]
        C6["Chi tiết tài sản & 90 ngày lịch sử"]
    end

    subgraph G3["3. Trí tuệ điều tra & Phê duyệt HITL"]
        C7["Read-Only AI Advisor (Evidence-Based)"]
        C8["Kế hoạch xử lý 8 trạng thái & Phê duyệt tách vai trò"]
        C9["Mô phỏng Dry-Run (Không ghi dữ liệu nguồn)"]
    end

    subgraph G4["4. Cấu hình & Quản trị OpenMetadata"]
        C10["Monitor Wizard 6 bước (32 mẫu / 16 DQ)"]
        C11["Quản lý Shadow / Pause / Rollback"]
        C12["IAM, Ownership, Policy, Sync & Audit"]
    end

    ENT --> G1
    ENT --> G2
    ENT --> G3
    ENT --> G4
```

---

## 3. Sơ Đồ Kiến Trúc C4 (Context, Container, Component)

### 3.1. C4 Context

```mermaid
flowchart LR
    USR["6 Vai trò Vận hành<br/>(Engineer, Steward, Owner, Ops, Manager, Admin)"] --> UI["SP-M05 Operator Workspace<br/>(http://127.0.0.1:8766/)"]
    UI --> API["Workspace Backend API<br/>(om_workspace_server.py)"]
    API --> ENG["dq_ew.Engine<br/>(Lõi phát hiện duy nhất)"]
    API --> OM["Mock OpenMetadata & IAM Catalog<br/>(Offline Fixture)"]
    API --> AI["Local Evidence AI Advisor<br/>(Chỉ đọc, không PII)"]
    API --> OUT["Notification Delivery Outbox<br/>(FakeDeliveryTransport)"]
```

### 3.2. C4 Container

```mermaid
flowchart TB
    subgraph FE["Frontend Modular SPA (Không CDN, Light/Dark, WCAG AA)"]
        HTML["spm05_workspace.html"]
        DS["static/spm05/tokens.css + components.css + components.js"]
        MOD["static/spm05/api_client.js + workspace_view.js + data_health_view.js +<br/>incident_view.js + ai_advisor_view.js + monitor_gov_view.js + app.js"]
        HTML --> DS
        HTML --> MOD
    end

    subgraph BE["Backend Services (datamind_deploy/ — Cổng 8766)"]
        SRV["om_workspace_server.py<br/>(ROUTES /api/v1 legacy + /api/v2 SP-M05 + /health + /showcase)"]
        IAM["om_spm05_iam.py<br/>(12 Users, 5 Teams, 6 Roles, Per-Request RBAC)"]
        SVC["om_spm05_service.py<br/>(30 Incidents, 50 Tables, 90d History, HITL Plans, Wizard, Audit)"]
        E2E["om_e2e_service.py + enterprise_lineage.py +<br/>om_ai_advisor.py + delivery_reliability.py"]
        SRV --> IAM
        SRV --> SVC
        SVC --> E2E
    end

    subgraph CORE["Core DQ Engine & Storage"]
        DQ["dq_ew/engine.py + operator_summary.py +<br/>config/dq_scenario_catalog.json + defaults.json + policy.json"]
        DB[("SQLite Demo Store<br/>(Persistent & Resettable)")]
        E2E --> DQ
        SVC --> DB
    end

    MOD --> SRV
```

### 3.3. C4 Component (Luồng Xử Lý Yêu Cầu Có Kiểm Quyền Backend)

```mermaid
flowchart LR
    REQ["HTTP Request<br/>Authorization: Bearer session_id"] --> AUTH["om_spm05_iam.resolve_session()<br/>(Không tin role từ client)"]
    AUTH --> RBAC["authorize(principal, action, resource_domain)"]
    RBAC -- "Từ chối" --> E403["HTTP 403 + Audit Log"]
    RBAC -- "Cho phép" --> ACT["om_spm05_service<br/>(Version Check / Idempotency Key)"]
    ACT --> DB[("SQLite Commit + Audit Entry")]
    DB --> RESP["JSON Response + Provenance Tag"]
```
