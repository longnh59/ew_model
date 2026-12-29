# SP-21.1 — Quyết định phát hành (Release Decision)

- **Sprint**: SP-21.1 — Integration Correctness (F-104..F-108)
- **Repository**: `longnh59/ew_model`
- **Nhánh**: `feat/sp21-om-governance`
- **Base commit**: `acd10149dbe430cc662ad09ee9e41fc493b65672`
- **Trạng thái đề xuất**: **`READY_FOR_REVIEW`** (Dừng tại `REVIEW` chờ Chief Architect thẩm định độc lập — **không tự phê duyệt**, **không merge `main`**).

## 1. Xác nhận tuân thủ ràng buộc

| Ràng buộc | Trạng thái | Ghi chú |
|---|---|---|
| Không tạo nhánh mới, không merge `main`, không force push | ĐẠT | Toàn bộ commit nằm trên `feat/sp21-om-governance` |
| Không thay đổi thuật toán DQ/ML trong `dq_ew` | ĐẠT | Không sửa bất kỳ file nào trong `dq_ew/` |
| Không nới lỏng quyền production | ĐẠT | Giữ nguyên fail-closed `UNVERIFIED_OM_USER_PERMISSIONS`, `RAW_ROW_ACCESS_FORBIDDEN`, `DEFAULT_DENY` khi thiếu domain hoặc mơ hồ 2-part ID |
| Không tạo dữ liệu giả để báo PASS | ĐẠT | Toàn bộ kiểm thử dùng SQLite tạm + OpenMetadata HTTP loopback + PostgreSQL 16 CI thật |
| Giữ nguyên toàn bộ assertion kiểm thử cũ | ĐẠT | 13/13 test SP-21 gốc chạy nguyên bản và PASS |
| Không ghi token/bí mật vào DB, log hoặc Git | ĐẠT | Kiểm chứng sentinel trong `test_f108` và xóa sạch `OPENMETADATA_BOT_JWT` khỏi mã Python |
| Dừng tại `REVIEW`, không tự phê duyệt | ĐẠT | Không sửa `.agents/approvals/` hay `tasks.json` |

## 2. Hạng mục mở & giới hạn kiểm chứng trung thực

- **`Q-26`**: Giữ nguyên trạng thái **`OPEN_UNDECIDED`**. Bảng ánh xạ vai trò OpenMetadata → EW vẫn mang nhãn tạm thời (`PROVISIONAL_Q26_OPEN`); vai trò chưa ánh xạ bị từ chối mặc định (`NoAccess` / `Q26_ROLE_UNMAPPED`).
- **OpenMetadata DEV thật**: **`UNVERIFIED`** (SP-21.1 thực hiện ngoại tuyến theo yêu cầu; kiểm chứng hợp đồng qua HTTP loopback).
- **Quyền hiệu lực theo người dùng từ OM thật**: Giữ nguyên chế độ **fail-closed** trong production khi chưa có API kiểm chứng thật.
- **Triển khai Production**: **`KHÔNG THỰC HIỆN`** trong phiên này.

## 3. Khuyến nghị bước tiếp theo

Chuyển Chief Architect thẩm định độc lập trên nhánh `feat/sp21-om-governance` (kèm bằng chứng `docs/SP21_1_FINDINGS.md`, `docs/SP21_1_QA_REPORT.md` và GitHub Actions 4/4 GREEN) trước khi xem xét merge hoặc mở giai đoạn pilot OpenMetadata DEV thật.
