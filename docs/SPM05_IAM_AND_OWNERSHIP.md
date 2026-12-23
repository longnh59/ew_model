# SP-M05 — Danh Tính Mô Phỏng OpenMetadata & Phân Quyền Theo Vai Trò (IAM & Ownership)

- **Vai trò:** Agent 3 — IAM Architect & Data Governance Engineer
- **Mã nguồn:** `datamind_deploy/om_spm05_iam.py` | **Kiểm thử:** `datamind_deploy/test_spm05_iam.py` (`3/3 PASS`).
- **Ràng buộc:** Không xây hệ thống tài khoản/mật khẩu Production riêng; mọi kiểm tra quyền thực thi tại backend theo `session_id`; không tin role client tự khai báo; tắt chuyển đổi danh tính demo khi `production_mode=True`.

---

## 1. Danh Sách 12 Danh Tính Demo & 6 Vai Trò

| User ID | Session ID | Vai trò | Team | Phạm vi Domain | Trạng thái |
|---|---|---|---|---|---|
| `usr_de_bank` | `sess-de-bank` | Data Engineer | `team_banking`, `team_finance` (đa team) | `banking`, `finance` | Hoạt động |
| `usr_de_ecom` | `sess-de-ecom` | Data Engineer | `team_ecommerce` | `ecommerce` | Hoạt động |
| `usr_de_tel` | `sess-de-tel` | Data Engineer | `team_telecom` (chưa có trực) | `telecom` | Hoạt động |
| `usr_st_fin` | `sess-st-fin` | Data Steward | `team_finance`, `team_banking` | `finance`, `banking` | Hoạt động |
| `usr_st_cust` | `sess-st-cust` | Data Steward | `team_customer`, `team_ecommerce` | `customer`, `ecommerce` | Hoạt động |
| `usr_own_bank` | `sess-own-bank` | Data Owner | `team_banking`, `team_finance` | `banking`, `finance` | Hoạt động |
| `usr_own_ecom` | `sess-own-ecom` | Data Owner | `team_ecommerce`, `team_customer` | `ecommerce`, `customer` | Hoạt động |
| `usr_ops_core` | `sess-ops-core` | Data Platform Ops | Cả 5 team | Toàn hệ thống (`*`) | Hoạt động |
| `usr_mgr_exec` | `sess-mgr-exec` | Manager | `team_finance` | Toàn hệ thống (`*`, chỉ đọc) | Hoạt động |
| `usr_admin_sys` | `sess-admin-sys` | Administrator | `team_banking`, `team_finance` | Toàn hệ thống (`*`) | Hoạt động |
| `usr_inactive_fin` | `sess-inactive-fin` | Data Owner | `team_finance` | `finance` | **Ngừng hoạt động** |
| `usr_no_access` | `sess-no-access` | NoAccess | — | Không có | Hoạt động (0 quyền) |

## 2. Nguyên Tắc Tách Bạch Người Lập & Người Duyệt

- Mọi kế hoạch xử lý HITL đều ghi nhận `proposer_id`. Khi chính sách yêu cầu tách người lập và người duyệt (`separation_of_duties=True`), ngay cả `Administrator` cũng **không được tự duyệt kế hoạch do chính mình đề xuất** (HTTP `403`).
- Các ma trận quyền trên là fixture đề xuất UX, không tự chốt các câu hỏi quản trị `Q-26`, `Q-43.5`, `Q-44.6`, `Q-58.*`.
