# Ma trận so sánh `live_lab` (cũ) vs Operator Workspace (chính thức)

> **Quyết định thống nhất giao diện (SP-18.1):**
> - **Giao diện vận hành chính thức duy nhất:** **OpenMetadata-First Operator Workspace** (`datamind_deploy/om_workspace_server.py`, cổng mặc định **`8765`**).
> - **`live_lab/web_app.py`:** **Ngừng phát triển UI**, chỉ giữ lại phục vụ nghiên cứu thuật toán và bộ kiểm thử hồi quy (`live_lab.test_*`). Nếu cần đối chiếu thủ công, chạy riêng ở cổng khác (ví dụ `--port 8767`).

## 1. Bảng so sánh 11 hạng mục chức năng

| # | Hạng mục | `live_lab` (`web_app.py`, legacy) | Operator Workspace (`om_workspace_server.py`, chính thức) | Chênh lệch / Ghi chú chuyển đổi |
|---|---|---|---|---|
| 1 | **Dashboard tổng quan** | Ma trận 3 tầng (`Tầng 1 -> 2 -> 3`) theo 7 nhóm kiểm tra (`freshness`, `volume`, `segment`, `dist`, ...). Số liệu từ kho demo SQLite cục bộ. | Trang **Công việc của tôi** (`/#/my_workspace`) + **Sức khỏe dữ liệu** (`/#/data_health`) có KPI tổng hợp thật theo domain, SLA, ưu tiên, phân quyền theo vai trò. | Có thể bổ sung widget **heatmap 3 tầng** vào tab Sức khỏe dữ liệu (xem Backlog `MIG-01`). |
| 2 | **Bộ lọc domain và database** | Thanh pill ngang cố định 6 domain/dialect demo (`SingleStore: 91`, `PostgreSQL: 6`, `Oracle: 1`, `ClickHouse: 5`, `SQL Server: 5`, `DuckDB: 2`), bị rớt 2 dòng lẻ khi hẹp màn hình. | Bộ lọc động theo `domain` trong phạm vi quyền IAM của người dùng hiện tại + quản lý 7 dialect tại **`/#/sources`** có trạng thái `VERIFIED_LOCAL` / `UNVERIFIED` / `MOCK_DRIVER`. | Cần thêm filter nhanh theo `db_type` ngay trên thanh lọc Sức khỏe dữ liệu (`MIG-02`). Không sao chép con số hardcode của `live_lab`. |
| 3 | **Chi tiết bảng, cột và lịch sử metric** | Hiển thị bảng, cột, đường thời gian metric từ `metrics.db` cục bộ (60 ngày backfill). | Trang chi tiết tài sản (`/#/asset/<fqn>`), biểu đồ lịch sử metric theo kỳ, danh sách cột, lineage upstream/downstream và bằng chứng gốc bất biến (`original_evidence`). | Cần bổ sung **chi tiết phân đoạn theo tỉnh/đơn vị (34 phân đoạn)** dạng bảng sắp xếp nhanh (`MIG-03`). |
| 4 | **Airflow Grid** | Có giao diện lưới chạy theo ngày/tác vụ kiểu Airflow trên dữ liệu demo cục bộ. | Đã có dữ liệu run của `sp07_scheduler_run` + lịch sử chạy từng monitor trong **Quản trị -> Vận hành liên tục** và chi tiết sức khỏe dữ liệu. | Có thể nâng cấp view lưới lịch chạy **Airflow-style Grid** dọc theo `monitor_id x observed_for` dùng dữ liệu thật từ `sp07_scheduler_run` (`MIG-04`). |
| 5 | **Cấu hình database** | Form cấu hình `config.db` lưu cục bộ, chưa tách secret reference chặt chẽ như chuẩn enterprise, chưa có vòng đời mapping từ OpenMetadata. | Trang **`/#/sources`** đầy đủ: nhập nguồn từ OpenMetadata (SP-17), mapping/rollback an toàn, không lưu password bản rõ (`password_env`), kiểm tra kết nối 7 dialect, khám phá schema phân trang chỉ đọc (không `COUNT(*)` toàn bảng). | Operator Workspace vượt trội toàn diện. Giữ làm chuẩn. |
| 6 | **Cấu hình monitor** | CRUD monitor vào `config.db` kèm `cfg_audit_log`, không gắn IAM domain scope. | **Monitor Wizard 6 bước** phủ 16 nhóm DQ / 32 mẫu cảnh báo, cấu hình quy tắc có cấu trúc (không cho nhập SQL tùy ý), phân tách `SHADOW` / `ACTIVE` / `DISABLED`, gắn RBAC backend. | Operator Workspace vượt trội. Cần thêm shortcut xuất/nhập cấu hình YAML/JSON đã kiểm duyệt (`MIG-05`). |
| 7 | **Chẩn đoán AI** | `live_lab/ai_ops.py` gọi LLM API; **khi timeout tự fallback sang `_hybrid_rule_diagnose` nhưng vẫn hiển thị nhãn `Nguyên nhân gốc (LLM)`, `confidence: 0.92` cố định và có thể lặp bằng chứng**. | **SP-12A → SP-18.1:** Cài đặt kết nối LLM cá nhân (vault mã hóa, SSE stream, dừng giữa chừng). Khi chưa cấu hình trả HTTP `412 AI_NOT_CONFIGURED`, **tuyệt đối không trả câu trả lời giả**. Đã khử trùng lặp bằng chứng hệ thống (`observed_facts`). | Không sao chép cơ chế fallback của `live_lab` sang Operator Workspace. |
| 8 | **Tạo phương án xử lý** | Gợi ý `recommended_actions` trực tiếp từ rule hoặc LLM trong 1 thẻ tĩnh, chưa có version/hash/diff hay tách người lập–người duyệt. | Tạo bản nháp `DRAFT` từ câu trả lời AI thật (hoặc thủ công), có `canonical_hash`, `revision` v1/v2..., diff so với bản trước, điều kiện dừng, rollback bắt buộc, tách `proposer_id != approver_id`. | Operator Workspace vượt trội toàn diện. |
| 9 | **Thực thi phương án được duyệt** | Nút chạy remediation cục bộ trong `ai_ops.py` trực tiếp trên SQLite lab. | **SP-18.1 (F-96 & F-97):** Bounded executor với allowlist 5 công cụ, kiểm tra lại version/hash/IAM/incident/fencing token trước **mỗi bước**, phân biệt `PRECHECK_OK` / `EXECUTED` / `FAILED` / `BLOCKED` / `UNVERIFIED` / `NEEDS_RECONCILE` / `AWAITING_MANUAL_CONFIRMATION`, timeline + `before_snapshot` / `after_snapshot` + nút Xác nhận thủ công / Hủy / Đối soát / Thử lại. | Operator Workspace vượt trội toàn diện. |
| 10 | **Đo lại và đóng sự cố** | Đóng trực tiếp kèm nhãn lý do trong lab; chưa có `verify_incident_recovery` dùng chung cho API/scheduler/UI. | **SP-10 → SP-18.1 (F-91 & F-98):** `verify_incident_recovery` fail-closed (kiểm tra partition, watermark, TTL, mẫu, downstream). Chặn `STALE_PRE_PLAN_EVIDENCE` và `DOWNSTREAM_UNRESOLVED`. Không bao giờ tự đóng sự cố. | Operator Workspace vượt trội toàn diện. |
| 11 | **Quản lý chính sách, audit và rollback** | Có `cfg_audit_log` cơ bản trong `config.db`. | Trung tâm cấu hình 10 bước & 9 tab (`/#/governance`), audit đầy đủ actor/action/before/after, rollback cấu hình có kiểm soát, Outbox & Worker Heartbeat/Lease, `system_info` (phiên bản, nhánh, commit SHA, `DEMO/DEV/PROD`). | Operator Workspace vượt trội toàn diện. |

## 2. Backlog chuyển đổi chức năng hữu ích (Ưu tiên thấp → trung bình, không cản trở SP-18.1)

| Mã | Hạng mục cần bổ sung vào Operator Workspace | Nguồn dữ liệu thật bắt buộc | Ưu tiên |
|---|---|---|---|
| `MIG-01` | Heatmap sức khỏe dữ liệu 3 tầng (`Domain -> Asset -> Nhóm DQ`) có khả năng drill-down trực tiếp vào sự cố. | API `/api/v2/data-health` + `spm05_incident` | Cao |
| `MIG-02` | Bộ lọc nhanh theo loại CSDL (`db_type`) cạnh bộ lọc `domain` trên màn Sức khỏe dữ liệu (hiển thị dạng wrap gọn trên 1366px). | Registry `sp07_config_store` + `sp17_om_source_mapping` | Trung bình |
| `MIG-03` | Bảng theo dõi biến động theo phân đoạn (ví dụ 34 tỉnh/kênh bán hàng) trên trang chi tiết tài sản. | Collector kết quả `segment_row_count` thực tế từ nguồn | Trung bình |
| `MIG-04` | Lưới **Airflow-style Grid** (`monitor_id x observed_for`) đọc từ `sp07_scheduler_run` kèm bấm vào ô xem log/evidence. | Bảng `sp07_scheduler_run` | Trung bình |
| `MIG-05` | Kịch bản đăng ký lịch chạy Windows Task Scheduler trỏ vào **Operator Workspace** (thay cho script cũ của `live_lab`). | `sp07_worker_cli.py` | Thấp |

## 3. Danh sách **KHÔNG ĐƯỢC SAO CHÉP** từ `live_lab` sang Operator Workspace

1. Cơ chế tự rơi về `_hybrid_rule_diagnose` khi LLM API timeout mà **vẫn gắn nhãn `Nguyên nhân gốc (LLM)`**.
2. Giá trị độ tin cậy cố định (`confidence: 0.92` / `0.70`) không dựa trên bằng chứng hay calibration.
3. Gộp danh sách bằng chứng không khử trùng lặp (đã gây lặp dòng `LW05.raw.job_runtime_cusum`).
4. Con số domain/table hardcode chỉ phục vụ trình diễn offline (`91 / 6 / 1 / 5 / 5 / 2`).
5. Nút thực thi tự động ghi trực tiếp vào kho nguồn mà không qua kiểm duyệt phiên bản/hash/allowlist/rollback.
6. Hiển thị chế độ demo như thể đang chạy kết nối thật hoặc tự báo `COMPLETED` khi chưa đo lại sau xử lý.
