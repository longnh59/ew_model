# SP-24. Bằng chứng luồng đầu cuối

Tài liệu ghi bằng chứng từng kịch bản để người thẩm định kiểm tra lại. Kết quả nghiệm thu chỉ tính lượt chạy trên DEV thật. Lượt chạy trên môi trường thử cục bộ dùng để kiểm chính bộ nghiệm thu, không thay cho nghiệm thu DEV.

Trạng thái: PASS là đã chạy đủ và đúng; PARTIAL là phần đã chạy đúng nhưng còn bước chưa chạy; FAIL là sai kỳ vọng; BLOCKED là chưa chạy được do thiếu điều kiện nêu tại mã Q.

## 1. Đã chạy trên DEV

Phiên bản triển khai `20cb4af0240315cd436ce841a4b06cc22ce3e69f`, đọc từ `/healthz`. Vai trò thực tế: Quản trị viên. Ngày 29/12/2026.

| Kịch bản | Đầu vào | Kỳ vọng | Thực tế | Bằng chứng | Kết quả |
|---|---|---|---|---|---|
| Đọc vai trò 6 tài khoản | Danh sách người dùng của EW | Đúng vai trò thiết kế | 1/6 tài khoản đúng | [Ma trận vai trò](SP24_ROLE_MATRIX.md) | FAIL |
| Miền của bảng | Trang sức khỏe dữ liệu | Bảng có miền theo OpenMetadata | 169/169 bảng không có miền | SP24-F05 | FAIL |
| Tạo, chạy giám sát trên bảng thật | Bảng `core.fct_daily_payment`, khoảng giá trị cột `gross_amount` | Đo dữ liệu thật, mở một sự cố, kỳ sau không trùng | Đúng | `MON-BB1BD5`, `INC-SCH-946DFB` | PARTIAL |
| Tự duyệt phương án | Người lập duyệt phương án của mình | Từ chối | Từ chối | `PLAN-495E26` | PASS |
| Thực thi khi chưa duyệt | Phương án chưa duyệt | Từ chối | Từ chối | `PLAN-495E26` | PASS |
| Đóng "đã sửa" khi chưa đo đạt | Sự cố chưa phục hồi | Từ chối | Từ chối | `INC-SCH-946DFB` | PASS |
| Kết nối AI | Danh sách kết nối AI của tài khoản đang dùng | Có ít nhất một kết nối | Chưa có kết nối | Danh sách rỗng | BLOCKED (Q-71) |

Giám sát kiểm thử đã tắt, phương án đã hủy, sự cố đã đóng.

## 2. Chờ chạy trên DEV

Cột "Kiểm bộ nghiệm thu" là kết quả trên môi trường thử cục bộ: PostgreSQL 16 thật, OpenMetadata giả lập, mã của nhánh này, ngày 29/12/2026.

| Mã | Vai trò | Đầu vào | Kỳ vọng | DEV | Kiểm bộ nghiệm thu |
|---|---|---|---|---|---|
| ACC-*, LOGIN | 6 tài khoản | Đăng nhập riêng từng tài khoản | Đúng vai trò, đội, miền | BLOCKED (nâng bản, cấp lại tài khoản) | PASS |
| SCOPE-* | 6 tài khoản | Danh sách bảng | Chỉ thấy bảng trong miền | BLOCKED (nâng bản) | PASS với 5 tài khoản; FAIL với `de_ecom`, `ops_digital` vì môi trường thử không có bảng của hai miền này |
| DENY-* | Quản lý, Chủ sở hữu, Steward, Kỹ sư | Thao tác ngoài quyền | 403 | BLOCKED (nâng bản) | PASS |
| MAP-01 | `de.bank` | Tạo giám sát trên bảng chưa gắn kết nối | 403 | BLOCKED (Q-72) | PASS |
| MON-ACT | `de.bank`, quản trị | Bật giám sát chính thức | Kỹ sư 403, quản trị được | BLOCKED (Q-72) | PASS |
| RUN-SCOPE | `de.ecom` | Chạy giám sát của banking | 403 | BLOCKED (Q-72) | PASS |
| E2E-01, 02 | Bộ lập lịch | NULL tăng tại `qa_customer` | Tự mở sự cố, đúng miền và đội | BLOCKED (Q-72) | PASS |
| E2E-03, 04 | `de.ecom`, `manager.biz` | Xem, tiếp nhận sự cố | Khác miền không xem được; chỉ đọc bị 403 | BLOCKED (Q-72) | PASS |
| E2E-05, 06 | `de.bank` | Tiếp nhận; đóng khi chưa đo lại | Được; 400 | BLOCKED (Q-72) | PASS |
| E2E-07, 08 | `de.bank` | Lập phương án; tự duyệt | Chờ duyệt; 403 | BLOCKED (Q-72) | PASS |
| E2E-09, 11 | `ops.digital` | Thực thi khi chưa duyệt; khi khác miền | 403 | BLOCKED (Q-72) | PASS |
| E2E-10 | `owner.exec` | Duyệt phương án | Được duyệt | BLOCKED (Q-72) | PASS |
| E2E-12, 13 | `ops.digital` | Được cấp miền khi đang mở phiên; thực thi | Nhận quyền mới, các bước hoàn tất | BLOCKED (Q-72) | PASS |
| E2E-14 | `steward.fin` | Xác minh phục hồi | Được xác minh | BLOCKED (Q-72) | FAIL (Q-73) |
| E2E-15, 16, 17 | `de.bank`, quản trị | Đo lại; đóng; đọc nhật ký | Đạt; đóng được; đủ người tham gia | BLOCKED (Q-72) | PASS |
| OWN-USER | Quản trị | Bảng thuộc sở hữu một người | Sự cố giao đúng người | BLOCKED (Q-72) | PASS |
| ORG-01..04 | `de.ecom`, quản trị | Rút, trả thành viên đội; đổi chủ sở hữu; đổi miền bảng | Phiên đang mở đổi quyền sau lần làm mới kế tiếp; khôi phục được | BLOCKED (Q-72) | PASS, quyền đổi sau 91 đến 100 giây |
| AI-01..06 | `de.bank`, `owner.exec` | Hỏi, lập nháp, sửa, gửi duyệt, đóng sự cố, trả lời sai định dạng | Theo SP-22 | BLOCKED (Q-71) | BLOCKED, không dùng câu trả lời giả |
| OM-DOWN | Người vận hành | Dừng và chạy lại OpenMetadata | Hết hạn sau 300 giây, tự phục hồi | BLOCKED (Q-70) | Chưa chạy |

## 3. Mười tình huống dữ liệu

Mỗi tình huống gồm: chạy thử, bật chính thức, kỳ tốt không báo lỗi, kỳ lỗi mở đúng một sự cố, sửa dữ liệu, đo lại, đóng. Tất cả ghi trong schema `ew_qa_sp24`. Tình huống thứ mười, phục hồi sau khi sửa, là bước cuối của từng tình huống còn lại.

| Mã | Tình huống | Bảng | DEV | Kiểm bộ nghiệm thu |
|---|---|---|---|---|
| DATA-01 | NULL tăng bất thường | `qa_customer` | BLOCKED (Q-72) | PASS |
| DATA-02 | Trùng khóa | `qa_transaction` | BLOCKED (Q-72) | PASS |
| DATA-03 | Sụt 50% số dòng | `qa_transaction` | BLOCKED (Q-72) | PASS |
| DATA-04 | Không có dữ liệu trong ngày | `qa_daily_balance` | BLOCKED (Q-72) | PASS |
| DATA-05 | Dữ liệu đến muộn | `qa_transaction` | BLOCKED (Q-72) | FAIL ở bước đóng (SP24-F10, Q-75); các bước khác PASS |
| DATA-06 | Sai lệch đối soát | `qa_transaction` | BLOCKED (Q-72) | PASS |
| DATA-07 | Thay đổi cấu trúc bảng | `qa_daily_balance` | BLOCKED (Q-72) | PASS |
| DATA-08 | Phân phối thay đổi | `qa_transaction` | BLOCKED (Q-72) | PASS |
| DATA-09 | Thiếu phân vùng | `qa_pipeline_status` | BLOCKED (Q-72) | PASS |

Giám sát DATA-01 dùng ngưỡng lỗi cố định 5% và DATA-04 dùng số dòng tối thiểu 200. Hai giá trị này chỉ dành cho dữ liệu kiểm thử, không phải ngưỡng nghiệp vụ.
