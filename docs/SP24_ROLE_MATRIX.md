# SP-24. Ma trận vai trò

Tài liệu đối chiếu quyền thiết kế với quyền thực tế của sáu tài khoản kiểm thử, làm căn cứ kiểm tra phân quyền trên DEV.

## 1. Quyền thực tế trên DEV

Dữ liệu đọc ngày 29/12/2026 qua tài khoản quản trị, phiên bản `20cb4af`. Quyền trên EW là hợp của mọi vai trò được gán trực tiếp và vai trò thừa hưởng từ đội.

| Tài khoản | Vai trò thiết kế | Vai trò trên DEV | Miền thiết kế | Miền trên DEV | Kết quả |
|---|---|---|---|---|---|
| `de.bank` | Data Engineer | Không có vai trò | banking | banking | FAIL |
| `de.ecom` | Data Engineer | Không có vai trò | ecommerce | ecommerce | FAIL |
| `steward.fin` | Data Steward | Data Steward | banking, finance | banking, finance | PASS |
| `owner.exec` | Data Owner | Data Steward | banking, digital, ecommerce, finance | Như thiết kế | FAIL |
| `ops.digital` | Data Platform Ops | Không có vai trò | digital | digital | FAIL |
| `manager.biz` | Manager | Manager, kèm quyền của Data Steward | banking, digital, ecommerce, finance | Như thiết kế | FAIL |

Nguyên nhân là SP24-F02 và SP24-F12 trong [báo cáo kiểm thử](SP24_KIEM_THU_TICH_HOP_DEV.md). Việc cấp lại chỉ tác động sáu tài khoản trên. Chưa đăng nhập bằng từng tài khoản trên DEV; kết quả trong bảng là quyền do hệ thống ghi nhận.

Trên DEV, cả 169 bảng chưa có miền trong trang sức khỏe dữ liệu (SP24-F05). Vì vậy chưa kết luận được phạm vi bảng của từng vai trò trên phiên bản này.

## 2. Quyền theo vai trò

| Thao tác | Kỹ sư | Steward | Chủ sở hữu | Vận hành | Quản lý | Quản trị |
|---|---|---|---|---|---|---|
| Xem sự cố, bảng trong miền | Có | Có | Có | Có | Có | Có |
| Tiếp nhận, giao sự cố | Có | Không | Không | Có | Không | Có |
| Lập phương án | Có | Có | Không | Có | Không | Có |
| Duyệt phương án | Không | Không | Có | Không | Không | Có |
| Thực thi phương án đã duyệt | Không | Không | Không | Có | Không | Có |
| Đo lại | Có | Không (Q-73) | Không | Có | Không | Có |
| Đóng sự cố | Có | Không | Có | Có | Không | Có |
| Tạo, sửa giám sát | Có | Có | Không | Không | Không | Có |
| Bật giám sát chính thức | Không | Không | Không | Không | Không | Có |
| Xem trang quản trị | Không | Không | Không | Có | Có | Có |
| Sửa cấu hình hệ thống | Không | Không | Không | Không | Không | Có |

Nguồn: `ROLE_PERMISSIONS` trong `datamind_deploy/om_spm05_iam.py`. Người lập phương án không được tự duyệt, kể cả quản trị viên. Mọi thao tác còn bị giới hạn theo miền.

`ops.digital` chỉ có miền digital nên không thực thi được phương án của miền banking. Bộ nghiệm thu cấp tạm miền banking cho tài khoản này và trả lại khi xong.

## 3. Chênh lệch giữa giao diện và máy chủ

Kiểm trên môi trường thử cục bộ, chưa kiểm trên DEV.

| Vai trò | Giao diện | Máy chủ | Kết quả |
|---|---|---|---|
| Quản lý | Không có mục Giám sát | Đọc danh sách giám sát trả 403 | Khớp |
| Chủ sở hữu | Không có mục Giám sát | Đọc danh sách giám sát trả 403 | Khớp |
| Kỹ sư, Steward, Chủ sở hữu | Không có mục Quản trị | Đọc trung tâm cấu hình trả 403 | Khớp |
| Steward | Không có nút đo lại | Đo lại trả 403, dù vai trò có quyền "xác minh phục hồi" | Chưa thống nhất (Q-73) |
| Quản lý | Dòng "Việc tiếp theo" yêu cầu đề xuất phương án | Quản lý không có quyền lập phương án | Lệch (UX-05) |
