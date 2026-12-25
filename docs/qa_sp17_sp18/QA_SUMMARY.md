# QA Summary — SP-17 / SP-18 / SP-18.1 (Execution Correctness & UI Unification)

- **Nhánh:** `fix/sp18-1-execution-correctness`
- **Base commit:** `b22f1f14fc226a51462f502f42ae4601bd193b88`
- **Lệnh chạy lại QA drill:**
  ```powershell
  python datamind_deploy/qa_sp17_sp18_drill.py
  ```
- **Run ID mới nhất:** `QA-SP18-1-800809` (xem [qa_drill_sp18_1.json](evidence/qa_drill_sp18_1.json), [CASE_MATRIX.csv](CASE_MATRIX.csv), [ROLE_HANDOFF.jsonl](ROLE_HANDOFF.jsonl))
- **Ghi chú môi trường:** 10 vai trò chạy bằng phiên HTTP độc lập trên loopback server cô lập cục bộ. Kiểm thử trình duyệt nhiều context độc lập (`browser.new_context()`) nằm tại `datamind_deploy/sp13_browser.py` (chạy trên CI job `sp13-browser`).

## Kết quả QA Drill 10 vai trò (`QA-SP18-1-800809`)

| Trạng thái | Số ca | Chi tiết |
|---|---|---|
| **PASS** | **13** | SystemInfo (`SP-18.1`, `DEMO`, branch, SHA), Unauthenticated `401`, SP-17 OM Import (loopback fixture + strip secret), SQLite register, Real SQLite incident (14 baseline + 12/50 NULL), Read-only & cross-domain RBAC `403`, AI Integrity (`412 AI_NOT_CONFIGURED` + không lặp bằng chứng), **F-96** (`BLOCKED`, 0 side effect), **F-97** (`WAITING_MANUAL -> COMPLETED` & real isolated derived rebuild `nulls 12->0`, `exec_count=1`, không tự đóng), **F-98** (`STALE_PRE_PLAN_EVIDENCE` & `DOWNSTREAM_UNRESOLVED`), Audit trail (`27` bản ghi), Restart persistence |
| **FAIL** | **0** | Không còn lỗi nghiệp vụ mở trong phạm vi offline/local |
| **BLOCKED** | **2** | `QA-ENV-PG16` (Docker daemon tắt & chưa cài `psycopg2` cục bộ — đã gắn vào CI job `sp13-postgres`); `QA-ENV-LLM` (không có API key LLM thương mại cục bộ — hệ thống trả `412 AI_NOT_CONFIGURED`, không sinh câu trả lời giả) |
| **NOT_RUN** | **0** | — |

## Bằng chứng RED → GREEN cho F-96, F-97, F-98

- **Trước khi sửa (`b22f1f1`):** `test_sp18_1_execution_correctness` -> **4 FAIL / 1 ERROR** (`COMPLETED` dù V2 chưa duyệt, `COMPLETED` dù actor bị thu hồi, `COMPLETED` dù SQLite còn 12/50 NULL, thiếu `create_isolated_derived_partition_job`, PASS cũ chuyển `SIMULATED -> VERIFIED`).
- **Sau khi sửa (`fix/sp18-1-execution-correctness`):** Tất cả **7/7** test trong `test_sp18_1_execution_correctness` **PASS** (gồm F-96, F-97, F-98, `MOCK_DRIVER` 4 dialect, `system_info` & AI integrity guards).

## Xem thêm

- Ma trận so sánh `live_lab` vs Operator Workspace: [../LIVE_LAB_VS_WORKSPACE_MATRIX.md](../LIVE_LAB_VS_WORKSPACE_MATRIX.md)
- Báo cáo lỗi đã xử lý: [BUGS.md](BUGS.md)
- Ghi chú UX: [UX_FINDINGS.md](UX_FINDINGS.md)
