# SP-M04 — Ánh Xạ Tương Thích OpenMetadata (Offline Mapping Specification)

- **Nguyên tắc:** Không dựng OpenMetadata trong SP-M04; không giả định mọi đối tượng đều giống nhau giữa các phiên bản OpenMetadata; không xây hệ thống quản lý user/role/catalog trùng lặp.
- **Thang trạng thái xác minh:** `VERIFIED_OFFLINE_CONTRACT` | `PROPOSED_MAPPING` | `REQUIRES_DEV_VERIFICATION` | `UNSUPPORTED_OR_UNKNOWN`.

---

## 1. Sơ Đồ Ánh Xạ Tổng Thể (Mermaid)

```mermaid
flowchart LR
    subgraph EW["EW Model (dq_ew + datamind_deploy)"]
        EW_TBL["Table / Column / Spec"]
        EW_MON["Monitor & Catalog Template"]
        EW_RES["Result & Evidence"]
        EW_INC["Incident & RCA/Impact"]
        EW_LIN["Enterprise Lineage Graph"]
        EW_OWN["Owner / Team Ref"]
    end

    subgraph OM["OpenMetadata Entities (Target DEV Integration)"]
        OM_TBL["Database / Schema / Table / Column"]
        OM_TC["TestDefinition / TestCase / TestSuite"]
        OM_TR["TestCaseResult"]
        OM_INC["TestCaseResolutionStatus / Task"]
        OM_LIN["LineageEdge (Table / Pipeline / Dashboard)"]
        OM_IAM["Domain / DataProduct / User / Team / Owner"]
    end

    EW_TBL --> OM_TBL
    EW_MON --> OM_TC
    EW_RES --> OM_TR
    EW_INC --> OM_INC
    EW_LIN --> OM_LIN
    EW_OWN --> OM_IAM
```

---

## 2. Bảng Ánh Xạ Đầy Đủ 18 Đối Tượng OpenMetadata

| # | Đối tượng OpenMetadata | Thành phần tương ứng trong EW Model | Đường dẫn / Hợp đồng mã hiện có | Trạng thái xác minh | Ghi chú tương thích phiên bản |
|---|---|---|---|---|---|
| 1 | **Database** | Nguồn kết nối / `database` FQN prefix | `datamind_deploy/openmetadata_adapter.py`, `om_iam_catalog.py` | `VERIFIED_OFFLINE_CONTRACT` | Dùng định danh FQN ổn định |
| 2 | **Database Schema** | `schema` trong FQN (chống trùng tên bảng khác schema) | `datamind_deploy/om_iam_catalog.py` (`test_sp02_iam_catalog.py`) | `VERIFIED_OFFLINE_CONTRACT` | Đã kiểm chứng cùng tên bảng khác schema |
| 3 | **Table** | `table_name` / `asset_id` (UUID ổn định khi rename) | `openmetadata_adapter.py`, `om_iam_catalog.py`, `enterprise_lineage.py` | `VERIFIED_OFFLINE_CONTRACT` | Khóa bằng `asset_id` + FQN |
| 4 | **Column** | `column_name` / entityLink `<#E::table::fqn::columns::col>` | `openmetadata_adapter.py:331` (`_col_from_entity_link`) | `VERIFIED_OFFLINE_CONTRACT` | Cần xác minh thêm nested struct column trên OM thật |
| 5 | **Pipeline** | `pipeline_id` / `job_id` trong `enterprise_lineage.py` & `DQ-10` | `datamind_deploy/enterprise_lineage.py` | `PROPOSED_MAPPING` | Cần xác minh `pipelineStatus` API trên phiên bản OM DEV |
| 6 | **Dashboard** | Tài sản downstream loại `dashboard` trong `impacted_dashboards` | `datamind_deploy/enterprise_lineage.py` | `PROPOSED_MAPPING` | Khớp mô hình `dashboard` entity nhưng cần test trên OM thật |
| 7 | **Domain** | `business_domain` / phạm vi phân quyền RBAC | `datamind_deploy/om_iam_catalog.py`, `enterprise_lineage.py` | `VERIFIED_OFFLINE_CONTRACT` | Hỗ trợ từ chối mặc định nếu thiếu/sai domain |
| 8 | **Data Product** | Tập hợp bảng/báo cáo thuộc hợp đồng `DQ-16` | `dq_ew/config/dq_scenario_catalog.json` | `REQUIRES_DEV_VERIFICATION` | Phụ thuộc phiên bản OM >= 1.2 hỗ trợ DataProduct |
| 9 | **User** | `user_id` (`active` flag, tách bot vs người vận hành) | `datamind_deploy/om_iam_catalog.py`, `enterprise_lineage.py` | `VERIFIED_OFFLINE_CONTRACT` | Không tự quản lý mật khẩu; nguồn IAM chuẩn là SSO/OM |
| 10 | **Team** | `team_id` / hàng đợi nhóm (`responsible_team`) | `datamind_deploy/om_iam_catalog.py`, `enterprise_lineage.py` | `VERIFIED_OFFLINE_CONTRACT` | Dùng fallback khi owner ngừng hoạt động |
| 11 | **Owner** | `owners[]` (hỗ trợ nhiều owner; không suy quyền từ owner) | `datamind_deploy/om_iam_catalog.py:401` (`_normalize_owner_refs`) | `VERIFIED_OFFLINE_CONTRACT` | Kiểm chứng đa owner (OM >= 1.5 hỗ trợ multi-owner) |
| 12 | **Test Definition** | `openmetadata_mapping.test_definition` trong `dq_scenario_catalog.json` | `dq_ew/config/dq_scenario_catalog.json` | `PROPOSED_MAPPING` | Một số detector EW (`CUSUM`, `PSI`, `ETA`) map sang custom/SQL test |
| 13 | **Test Case** | Monitor instance (`monitor_id`) gắn vào bảng/cột | `datamind_deploy/openmetadata_adapter.py:339` (`_parse_test_case`) | `VERIFIED_OFFLINE_CONTRACT` | Đã kiểm chứng qua `test_datamind.py` |
| 14 | **Test Suite** | Bộ monitor theo bảng / Data Contract (`DQ-16`) | `datamind_deploy/openmetadata_adapter.py` | `REQUIRES_DEV_VERIFICATION` | Cần đối chiếu Executable vs Logical TestSuite trên OM DEV |
| 15 | **Test Result** | `TestCaseResult` (chỉ tạo từ phép đo hợp lệ, không từ đổi metadata — F-40) | `datamind_deploy/om_offline_sync.py`, `openmetadata_adapter.py` | `VERIFIED_OFFLINE_CONTRACT` | Giữ `WARN/SKIP/SHADOW` cục bộ theo SP-01 |
| 16 | **Lineage** | Đồ thị `edges` (`upstream -> downstream`) + `lineage_version` | `datamind_deploy/enterprise_lineage.py`, `om_iam_catalog.py` | `REQUIRES_DEV_VERIFICATION` | Cần kiểm chứng column-level lineage và phân trang API OM DEV |
| 17 | **Incident** | `incident` + `OperatorIncidentSummary` + `TestCaseResolutionStatus` | `datamind_deploy/om_offline_sync.py`, `dq_ew/operator_summary.py` | `VERIFIED_OFFLINE_CONTRACT` | Quy trình đóng thủ công (chờ `Q-59`), source of truth theo F-41 |
| 18 | **Task / Workflow** | Giao việc theo `user_id`/`team_id`, kiểm tra quyền người nhận | `datamind_deploy/om_offline_sync.py`, `om_e2e_service.py` | `REQUIRES_DEV_VERIFICATION` | Mapping `Thread/Task` thay đổi giữa OM 1.3 vs 1.5+; cần xác minh DEV |
