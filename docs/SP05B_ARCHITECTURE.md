# SP-05B · Kiến trúc Tích hợp Offline EW ↔ OpenMetadata (Hardened)

> **Phạm vi kiểm chứng:** Kiến trúc dưới đây đã được thực thi và kiểm chứng **thuần offline** trên nhánh `feat/sp05b-om-integration-hardening` (nền `dd2bf1d08968863a57e59eb92f6623638fbff96a`). Không cài đặt OpenMetadata thật, không chạy Docker, không kết nối Datamind, không sửa thuật toán phát hiện trong `dq_ew/` và không phát triển tiếp UI standalone trong `live_lab/`.

## 1. Kiến trúc tổng thể End-to-End

```mermaid
flowchart LR
    EW["dq_ew.engine.Engine thật\n(ew_engine.db)\nThuật toán detection & ML giữ nguyên\nTương quan parent_id thật"]
    BRIDGE["OfflineWorkspaceService\n(om_e2e_service.py)\nCầu nối EW -> Outbox & HTTP Contract"]
    OUTBOX["Outbox & ID Map (SQLite trên đĩa)\n(om_offline_sync.py)\nom_id_map, om_outbox v2, om_dead_letter_queue\nBEGIN IMMEDIATE + lease + backoff"]
    OM["FakeOMTransport\n(om_offline_sync.py)\nTestCase, TestCaseResult v1/v2\nIncident Correlation vs Occurrence\nTask & Priority State Machine"]
    IAM["PolicyAuthorizer & Catalog\n(om_iam_catalog.py)\nDefault-deny missing domain\nAsset-bound evidence\nRecipient RBAC + om_governance_audit"]
    AI["ReadOnlyAIAdvisor\n(om_ai_advisor.py)\nMetric-aware facts, no fake F-01\nAllowlist payload, PII/SQL guard\nLLM outage fallback"]
    UI["Dynamic 9-Screen Workspace\n(om_workspace_server.py + om_workspace_ui.html)\n100% dữ liệu từ /api/v1/*\nKhông hardcode nhân sự/bảng mẫu"]

    EW -->|"Incident & Result thật"| BRIDGE
    BRIDGE -->|"Enqueue idempotent"| OUTBOX
    OUTBOX -->|"preview_test_result + read-back"| OM
    IAM -->|"RBAC + Audit"| BRIDGE
    AI -->|"Read-only aggregate facts"| BRIDGE
    BRIDGE <-->|"JSON Contract API (Bearer session)"| UI
```

## 2. Phân tách trách nhiệm các thành phần cốt lõi

| Thành phần | Tệp nguồn | Trách nhiệm chính sau hardening SP-05B |
|---|---|---|
| **EW Engine thật** | `dq_ew/engine.py` *(không sửa)* | Chạy `ingest()`, `finalize()`, `evaluate()`, tương quan lineage (`parent_id`) và đóng sự cố (`close()`). |
| **Máy trạng thái & Outbox** | `datamind_deploy/om_offline_sync.py` | Tách `correlation_key` với `occurrence_seq`; chuyển cấp `P3→P2→P1` không hạ cấp ngoài chính sách; đồng hồ đơn điệu `(timestamp_ms, event_version)`; hiệu chỉnh cùng timestamp; đối soát cả nội dung + phiên bản; tách `processing_attempts` và `write_attempts`; backoff, DLQ có audit, phân lô `batch_size`, lease nguyên tử `BEGIN IMMEDIATE`, migration v2 & rollback v2→v1 bảo toàn dữ liệu. |
| **IAM, Catalog & Governance** | `datamind_deploy/om_iam_catalog.py` | Từ chối mặc định khi thiếu/không xác định `domain_fqn`, `asset` hoặc `action`; ràng buộc bằng chứng vào `asset_id` đã xác thực trong `CatalogRepository`; xác minh quyền của cả người giao lẫn người/nhóm nhận theo ID hợp lệ; phản ánh tức thời thu hồi quyền và thay đổi nhóm; lưu audit đầy đủ `om_governance_audit`. |
| **Trợ lý AI chỉ đọc** | `datamind_deploy/om_ai_advisor.py` | Tính `facts` động theo `(metric, status, operator, observed, expected, threshold, maintenance, data_points)`; tuyệt đối không thay `evidence_refs` rỗng/sai bằng `F-01`; hạ mức mọi khẳng định chắc chắn nguyên nhân gốc; allowlist dữ liệu gửi LLM; chặn PII/raw rows/SQL; giữ fallback khi mất LLM; cung cấp 12 fixture chẩn đoán nghiệp vụ. |
| **Backend & UI Workspace** | `datamind_deploy/om_e2e_service.py`, `om_workspace_server.py`, `om_workspace_ui.html` | Kết nối xuyên suốt `EW Engine thật` → `Outbox` → `FakeOM` → `HTTP API (/api/v1/*)` → giao diện 9 màn hình hoàn toàn động (không hardcode `Minh`, `Lan`, `orders`, `EW-241`), xác thực bằng `Bearer <session_id>` phía server (`R-14`), bảng route khai báo (`R-15`), hộp xác nhận thao tác có tác dụng phụ (`R-13`). |

## 3. Chính sách cấu hình được (không tự chốt nghiệp vụ mở)

- **`Q-26` (Ma trận phân quyền):** Giữ trạng thái `PROPOSED_PENDING_Q26` tại `datamind_deploy/om_iam_catalog.py:19`.
- **`Q-59` (Đóng sự cố khi đo lại `Success`):** Đóng gói trong `IncidentPolicy` (`datamind_deploy/om_offline_sync.py:39-49`, `policy_status="CONFIGURABLE_PENDING_Q59"`), mặc định an toàn:
  - `auto_close_on_success = False`
  - `allow_priority_downgrade = False`
  - `require_remeasure_success_to_close = True`
  - `require_downstream_verification_to_close = True`
  - `reopen_creates_new_occurrence = True`
