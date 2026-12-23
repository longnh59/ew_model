# SP-M03 — Kiến trúc Độ tin cậy Đầu vào, Bền vững ETA & An toàn Vận hành

- **Repository:** `longnh59/ew_model`
- **Branch:** `feat/spm03-input-reliability-eta-robustness`
- **Base commit:** `16325c57dbf27574b7a3e3071d70ec59cb671521` (`feat/spm02-1-engine-parity-alert-precision`)
- **Phạm vi:** 100% OFFLINE (không dựng OpenMetadata/Docker/K8s, không kết nối Datamind/Production, không gọi LLM/endpoint ngoài, không sửa `live_lab/` và không sửa benchmark đóng băng `v1..v2.2`).
- **Tổ chức thực thi:** Điều phối tuần tự qua đủ 7 vai trò Agent 1–7 bởi Tech Lead (công khai theo Mục 8).

---

## 1. Sơ đồ C4 Container (Toàn hệ thống Offline SP-M03)

```mermaid
flowchart TB
    subgraph SRC["Nguồn & Bộ thu thập (Offline / Synthetic)"]
        COL["Collector / Batch Fixtures (load_progress, ETL metadata, manifest)"]
    end
    subgraph CORE["dq_ew Core Engine (SQLite + Pure Stdlib)"]
        ENG["dq_ew/engine.py (Engine, Policy, Lineage, Incident)"]
        CON["eta_contracts.py (Agent 1: Input QA)"]
        LC["batch_lifecycle.py (Agent 2: F-54 Lifecycle)"]
        ET["expected_total.py (Agent 3: F-53 Estimator)"]
        UNC["eta_uncertainty.py (Agent 4: 10-Case Matrix)"]
        ETA["eta_strategy.py (Shared Parity & Recovery)"]
        SQL[("SQLite Store (metric_point, result, incident, notification)")]
    end
    subgraph DEL["datamind_deploy Reliability Layer (Offline)"]
        OUT["delivery_reliability.py (Agent 6: F-56 Outbox + Lease + DLQ)"]
        FTR["FakeDeliveryTransport (Primary + Fallback Channels)"]
    end
    subgraph VAL["benchmarks/early_warning_v2_3 (Agent 5 & 7)"]
        B23["runner.py + parity.py (F-55) + Sealed Holdout (701..730)"]
    end
    COL --> ENG
    ENG --> CON & LC & ET & UNC & ETA
    ENG --> SQL
    ENG --> OUT
    OUT --> FTR
    B23 --> ENG
    B23 --> OUT
```

---

## 2. Sơ đồ C4 Component — Luồng Xử lý ETA SP-M03

```mermaid
flowchart LR
    RAW["Raw Checkpoints + Payloads"] --> QA["Agent 1: assess_input_quality()"]
    HIST_DB["SQLite metric_point (< eval_ts)"] --> LC["Agent 2: extract_eligible_historical_batches()"]
    QA -->|"Sanitized BatchProgress + InputQualityStatus"| ETE["Agent 3: estimate_expected_total()"]
    LC -->|"Strictly COMPLETED Historical Batches"| ETE
    ETE -->|"point, lower, upper, conflict, reason_codes"| OPT["ETA Optimistic (lower_bound)"]
    ETE --> CEN["ETA Central (point_estimate)"]
    ETE --> CON["ETA Conservative (upper_bound)"]
    OPT & CEN & CON --> DM["Agent 4: 10-Case Uncertainty Decision Matrix"]
    DM -->|"status, immediate_trigger, reason_code"| HAND["Engine._handle() -> Incident & Notification"]
```

---

## 3. Sơ đồ Trạng thái Vòng đời Batch (Agent 2 — F-54)

```mermaid
stateDiagram-v2
    [*] --> UNKNOWN
    UNKNOWN --> PENDING : job_status=PENDING
    PENDING --> RUNNING : first_checkpoint
    UNKNOWN --> RUNNING : completed=false / active
    RUNNING --> STALLED : rate<=5/s & duration>=25m
    STALLED --> RUNNING : rate_recovered
    RUNNING --> RETRYING : retry_attempt_incremented
    RETRYING --> RUNNING : retry_checkpoint
    RUNNING --> FAILED : job_status=FAILED/ERROR
    STALLED --> FAILED : job_status=FAILED/TIMEOUT
    RUNNING --> CANCELLED : job_status=CANCELLED
    RUNNING --> COMPLETED : explicit_completion_evidence (completed=true / SUCCESS)
    COMPLETED --> [*] : Eligible for History IFF completed_at<t & evidence_at<t & dq_ok
```

---

## 4. Sequence Diagram — Từ Ingest Checkpoint đến Xác nhận Delivery (F-56)

```mermaid
sequenceDiagram
    participant C as Collector
    participant E as dq_ew.Engine
    participant U as eta_uncertainty
    participant O as NotificationDeliveryOutbox
    participant T as FakeDeliveryTransport
    C->>E: ingest(load_progress checkpoint)
    E->>U: evaluate_uncertainty_aware_eta(rows, eligible_history)
    U-->>E: status, reason_code, immediate_trigger, ETA bounds
    E->>E: _handle() -> create incident & notification (if policy met)
    E->>O: create_and_enqueue(idempotency_key) [CREATED -> QUEUED]
    O->>O: claim_next(worker_id, lease_version+1) [SENDING]
    O->>T: send(channel, idempotency_key, aggregate_only_msg)
    alt 200 OK + ack_id
        T-->>O: TransportResponse(ok=True, ack_id)
        O->>O: persist DELIVERED + delivery_confirmed_at + audit
    else Retryable error / Timeout
        T-->>O: TransportResponse(ok=False, retryable=True)
        O->>O: RETRY_PENDING (backoff) or Fallback / DEAD_LETTER
    end
```

---

## 5. Luồng Quyết định Khi Thiếu `expected_total`

```mermaid
flowchart TD
    A["reported_total is None or <=0?"] -->|Yes| B{"completed historical batches >= 1?"}
    B -->|No| C["UNAVAILABLE (INSUFFICIENT_HISTORY) - NEVER PASS!"]
    B -->|Yes| D{"sample_count >= 3?"}
    D -->|No| E["LOW confidence +/-15% interval + INSUFFICIENT_HISTORY"]
    D -->|Yes| F["HISTORICAL_PROFILE adaptive_weighted + causal PI [lo, hi]"]
    E & F --> G{"loaded_rows > point_estimate (active batch)?"}
    G -->|Yes| H["Physical Floor: max(loaded*1.05, hist) + LOADED_EXCEEDS_EXPECTED"]
    G -->|No| I["Evaluate Optimistic / Central / Conservative ETAs"]
    H --> I
```

---

## 6. Luồng Xử lý Retry, Fallback & Dead-Letter (F-56)

```mermaid
flowchart TD
    Q["QUEUED"] --> CL["claim_next() -> SENDING (lease_version++)"]
    CL --> SND["transport.send(active_channel, idempotency_key)"]
    SND -->|"ok=True & ack_id"| DEL["DELIVERED (delivery_confirmed_at)"]
    SND -->|"retryable=False (HTTP 400)"| FAIL["FAILED (terminal, 0 retries)"]
    SND -->|"retryable=True & attempt < max_attempts"| RET["RETRY_PENDING (exponential backoff)"]
    RET --> CL
    SND -->|"retryable=True & attempt >= max_attempts"| FB{"fallback_channel configured & unused?"}
    FB -->|Yes| SW["Switch active_channel=fallback -> RETRY_PENDING"]
    SW --> CL
    FB -->|No| DLQ["DEAD_LETTER (audit logged)"]
    DLQ -->|"manual_replay_dead_letter(actor)"| Q
```
