# SP-08 — Kiến Trúc Vận Hành Liên Tục Chuẩn Production (Runtime Architecture)

**Nhánh phát triển:** `feat/sp08-continuous-dq-runtime`
**Base commit:** `b92b87a2513bde75b52bf3bf7ec0c69437691885` (`feat/sp07-om-integrated-operations`)

---

## 1. Kiến Trúc Tách Lớp Production vs Demo

```mermaid
flowchart TB
  subgraph Clock["Agent 1: Business Time (Asia/Ho_Chi_Minh)"]
    CLK["InjectableClock / System Time"] --> BTR["BusinessTimeResolver\nD0, D-1, hourly, daily, weekly, monthly\nHoliday, Settle Window, Backfill"]
  end

  subgraph Workers["Agents 2 & 7: Multi-Worker Execution"]
    W1["ew-scheduler-1\n(sp07_worker_cli.py)"]
    W2["ew-scheduler-2\n(sp07_worker_cli.py)"]
    OW["ew-outbox-worker\n(SP06SchedulerOutboxWorker)"]
  end

  subgraph Core["SP-08 Runtime Core (sp08_runtime_core.py)"]
    LEASE["DistributedLeaseManager\nsp08_worker_lease + fencing_token\n+ sp08_worker_heartbeat"]
    RETRY["Retry State Machine (F-76)\nsp08_monitor_retry_state\nTerminal vs Non-Terminal"]
    SLA["SLAEscalationEngine\nP1/P2/P3 Overdue + Daily/Weekly Digest"]
    TRANS["ProductionNotificationTransport\nEmail / Webhook / Kafka (aggregate_only, dry_run=True)"]
  end

  subgraph Store["Agent 3: OperationalStore Abstraction (F-78)"]
    PG["PostgresOperationalStore\n(Production bắt buộc, migrations 001..003)"]
    SQL["SQLiteOperationalStore\n(CHỈ dùng Local/Demo, WAL + busy_timeout)"]
  end

  subgraph Sources["Agent 4: Source Isolation (F-77)"]
    PROD_SRC["ProductionSourceProvider\nConnection Registry (7 dialects) + Env Secrets\n(KHÔNG tạo SyntheticSourceDB)"]
    DEMO_SRC["DemoSourceProvider\nSyntheticSourceDB (CHỈ khi production_mode=False)"]
  end

  BTR --> W1 & W2
  W1 & W2 --> LEASE
  W1 & W2 --> RETRY
  W1 & W2 --> PROD_SRC
  W1 & W2 --> SLA
  SLA --> OW
  OW --> TRANS
  LEASE & RETRY & SLA --> Store
```

---

## 2. Nguyên Tắc Fail-Closed Ở Chế Độ Production (`production_mode=True`)

1. **Không âm thầm fallback SQLite (F-78):** Khởi tạo `SPM05OperatorService(production_mode=True)` mà thiếu `DQ_PG_DSN` (và không bật cờ kiểm thử cục bộ rõ ràng) sẽ dừng ngay với `RuntimeError`.
2. **Không khởi tạo dữ liệu giả lập (F-77):** `source_db = None`, `collector = None`, `fixture["assets"] = {}` (chỉ nạp tài sản thật từ `OpenMetadataRestIamCatalog`).
3. **Không dùng `FakeDeliveryTransport` (F-79):** Dùng `ProductionNotificationTransport` có lọc `aggregate_only` (R-25) và `dry_run=True` mặc định chờ phê duyệt `Q-58`.
4. **Readiness probe trung thực (`/readyz`):** Trả `503 not_ready` nếu thiếu kết nối OpenMetadata REST đã đồng bộ, thiếu OperationalStore khỏe mạnh, hoặc phát hiện thành phần mock/demo trong production.
