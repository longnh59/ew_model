# SP-21.2 — Quyết định phát hành (Release Decision)

- **Sprint**: SP-21.2 — Instance Isolation, Legacy Migration Integrity, User Lifecycle & Ambiguity Rejection (`F-109..F-112`)
- **Repository**: `longnh59/ew_model`
- **Nhánh**: `feat/sp21-om-governance`
- **Base commit (SP-21.1)**: `dc1d109b3788eb3dc7f62d268016de33f960f4ee`
- **Trạng thái đề xuất**: **`READY_FOR_REVIEW`** (Dừng tại `REVIEW` chờ Chief Architect thẩm định độc lập — **không tự phê duyệt**, **không merge `main`**, **không tạo nhánh mới**).

## 1. Tuân thủ ràng buộc

| Ràng buộc | Trạng thái | Ghi chú |
|---|---|---|
| Tiếp tục trên `feat/sp21-om-governance`, không tạo nhánh mới, không merge `main`, không force push | ĐẠT | Toàn bộ commit đẩy non-force lên nhánh hiện tại |
| Không thay đổi thuật toán DQ/ML trong `dq_ew/` | ĐẠT | `0` thay đổi trong `dq_ew/` |
| Không nới assertion hoặc bỏ qua kiểm thử | ĐẠT | Toàn bộ 13/13 SP-21 + 5/5 SP-21.1 + 3/3 SP-09 giữ nguyên assertion |
| Không nới lỏng quyền production | ĐẠT | Giữ nguyên fail-closed `UNVERIFIED_OM_USER_PERMISSIONS`, `RAW_ROW_ACCESS_FORBIDDEN`, `PERMISSION_EXPIRED`, `AMBIGUOUS_ASSET_FQN` (HTTP 409) |
| Kiểm tra nguyên nhân hệ thống (không vá cục bộ) | ĐẠT | Cô lập theo `om_instance` xuyên DB/PDP/API/Explore; nâng cấp migration `008` + `009` + SQL splitter; gắn `_resolve_asset_strict` đồng bộ API/deep link/explain/monitor/lineage/scheduler/UI |
| Dừng tại `REVIEW` | ĐẠT | Không sửa `.agents/approvals/` hay `tasks.json` |

## 2. Giới hạn & quyết định còn mở

- **`Q-26`**: giữ nguyên **`OPEN_UNDECIDED`**.
- **OpenMetadata DEV thật**: **`UNVERIFIED`** (kiểm thử ngoại tuyến qua loopback HTTP).
- **Endpoint quyền hiệu lực theo người dùng từ OM thật**: giữ nguyên fail-closed trong chế độ production.
- **Triển khai Production**: **`KHÔNG THỰC HIỆN`**.

## 3. Đề xuất bước tiếp theo

Trình Chief Architect thẩm định độc lập SP-21.2 trên nhánh `feat/sp21-om-governance` với đầy đủ bằng chứng `docs/SP21_2_FINDINGS.md`, `docs/SP21_2_QA_REPORT.md` và GitHub Actions **4/4 GREEN** trên commit HEAD cuối cùng.
