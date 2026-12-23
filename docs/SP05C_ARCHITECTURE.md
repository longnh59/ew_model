# SP-05C · Kiến trúc Toàn vẹn Dữ liệu, Phục hồi & Trải nghiệm Người trực

> **Phạm vi kiểm chứng:** Toàn bộ kiến trúc và kết quả kiểm thử dưới đây chạy **thuần offline** trên nhánh `feat/sp05c-data-integrity-operator-ux` (nền `0927167e09ddcc8dfb8ed455633e68e80f2701d3`). Không cài OpenMetadata/Docker, không kết nối Datamind, không sửa thuật toán `dq_ew/`, không phát triển tiếp UI standalone `live_lab/`, không tự chốt `Q-26` hay `Q-59`.

## 1. Sơ đồ kiến trúc bền vững & nhất quán dữ liệu

```mermaid
flowchart LR
    SRC["SimulatedSourceStore\n(om_sim_source_state)\n6 trạng thái độc lập:\nFAIL / Partial / PASS / Offline / Insuff / NewErr"]
    EW["dq_ew.engine.Engine thật\n(ew_engine.db)\nThuật toán & lineage giữ nguyên"]
    SVC["OfflineWorkspaceService\n(om_e2e_service.py)\nValidate trước ghi · Cô lập 3 khối bằng chứng\nHàng đợi đối soát đóng (om_close_reconcile_queue)"]
    SYNC["Outbox v2 + Persistent FakeOM v3\n(om_offline_sync.py · om_integration.db)\nom_id_map · om_outbox · om_dead_letter_queue\nom_fake_test_cases/results/incidents/tasks"]
    IAM["PolicyAuthorizer & Scoped Audit\n(om_iam_catalog.py)\nAsset-ID keying · Default-deny\nAudit lọc theo phạm vi quyền (F-24)"]
    AI["ReadOnlyAIAdvisor\n(om_ai_advisor.py)\nĐọc đúng original/remeasure kỳ sự cố\nKhông lấy dữ liệu kỳ khác (F-19)"]
    UI["3-Zone Vietnamese Operator UX\n(om_workspace_ui.html)\n1. Công việc của tôi\n2. Hồ sơ sự cố (1 trang + SVG Chart + AI side panel)\n3. Giám sát tích hợp (Outbox/DLQ/Connector/Audit)"]

    SRC -->|"Đo thực tế (không auto-clean)"| EW
    EW -->|"result_id + incident thật"| SVC
    SVC <-->|"Hợp đồng SP-01 + đối soát 2 pha"| SYNC
    IAM -->|"RBAC + Scoped Audit"| SVC
    AI -->|"Read-only facts/hypotheses"| SVC
    SVC <-->|"/api/v1/* JSON Contract"| UI
```

## 2. Lớp lưu trữ bền vững SQLite (v1 → v2 → v3)

| Tầng bảng | Tệp quản lý | Bảo đảm sau restart toàn tiến trình | Quay lui (Rollback) |
|---|---|---|---|
| **Catalog & Governance Audit** (`om_catalog_assets`, `om_asset_owners`, `om_asset_fqn_history`, `om_lineage_edges`, `om_governance_audit`) | `om_iam_catalog.py` | Lưu bền vững tài sản khóa bằng `asset_id` UUID, lịch sử đổi tên FQN, nhiều owner và audit before/after. | `om_iam_catalog.migrate_down(con)` |
| **Outbox & Reliability v2** (`om_id_map`, `om_outbox`, `om_notifications_sent`, `om_reconcile_log`, `om_dead_letter_queue`) | `om_offline_sync.py` | Tách `processing_attempts` / `write_attempts`, lease nguyên tử `BEGIN IMMEDIATE`, backoff, DLQ, chống gửi trùng thông báo sau restart. | `om_offline_sync.rollback_hardening_v2(con)` *(bảo toàn dữ liệu v1)* |
| **Fake OM Persistence v3** (`om_fake_test_cases`, `om_fake_test_results`, `om_fake_incidents`, `om_fake_tasks`) | `om_offline_sync.py` | Khôi phục toàn bộ TestCase, TestCaseResult, Incident occurrence, Task và Assignment khi khởi động tiến trình Python mới. | `om_offline_sync.rollback_persistence_v3(con)` *(bảo toàn v1/v2)* |
| **Workspace Integrity State** (`om_workspace_seed_state`, `om_workspace_incident_meta`, `om_sim_source_state`, `om_close_reconcile_queue`) | `om_e2e_service.py` | Không seed trùng, lưu bất biến `original_evidence_json` theo `original_result_id`, lưu `remeasure_evidence_json` tách biệt, lưu trạng thái nguồn độc lập và hàng đợi đối soát đóng EW↔OM. | Gỡ bảng workspace hoặc `git revert` commit tương ứng |
