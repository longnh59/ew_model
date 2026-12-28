# SP-19 · Kiểm tra OpenMetadata trước khi kết nối DEV

Phần đầu của G1 chuẩn bị kết nối và đọc thử một schema. Chưa nghiệm thu DEV. Các bước này không bật đồng bộ định kỳ, thay đổi phiên đăng nhập hay ghi ngược vào OpenMetadata.

## Thực hiện

1. Quản trị viên chọn **Quản trị hệ thống → OpenMetadata & OIDC**. Khai báo URL HTTPS đã được quản trị máy chủ phê duyệt, phiên bản dự kiến, tham chiếu bot và schema dạng `service.database.schema`. Có thể dùng URL kết thúc bằng `/api/v1`. Không nhập token, mật khẩu hay URL có query.
2. Máy chủ EW phải có `OM_BASE_URL` hoặc tham số khởi động `--om-base-url` khớp với địa chỉ đã lưu. Cấp bot chỉ đọc qua `OM_BOT_TOKEN` hoặc `OM_JWT_TOKEN`. Chọn đúng tên biến trong giao diện. Khi thay đổi cấu hình khởi động, khởi động lại dịch vụ. HTTP loopback chỉ dùng trong phòng thử nghiệm.
3. Nhập lý do và lưu. **Kiểm tra ngoại tuyến** xác thực định dạng cấu hình, đối chiếu địa chỉ và sự hiện diện của biến bot. Bước này không xác thực token, chứng chỉ hoặc khóa JWKS.
4. **Kiểm tra phiên bản** đọc `/api/v1/system/version`. **Đồng bộ thử** đọc một phần tử mỗi danh mục người dùng, nhóm, vai trò, miền và dịch vụ để lấy tổng số do máy chủ báo. Dấu gạch ngang nghĩa là thiếu tổng. Chỉ danh sách bảng được phân trang theo schema, tối đa 20 trang × 50 bảng và 2 MiB mỗi phản hồi. Dừng khi lặp cursor, ngoài phạm vi, lỗi hợp đồng hoặc thiếu trang. Các tên schema có ký tự đặc biệt cần được kiểm chứng riêng.
5. Kiểm tra số bảng, số cột, số bảng thiếu chủ sở hữu và nhật ký. Kết quả không ghi vào IAM, con trỏ đồng bộ hay ánh xạ nguồn. **Đồng bộ tăng dần** là thao tác độc lập, sử dụng catalog đang chạy theo cấu hình khởi động, không bị giới hạn bởi schema thử.

## Phạm vi kiểm chứng

Ba API POST dưới `/api/v2/config/openmetadata/` gồm `preflight`, `test`, `preview`, dùng body rỗng và quyền `manage_governance`. Xem `verification_status` và `ok` trong phản hồi. Kiểm thử hợp đồng chạy bằng `python -W default -m unittest test_sp19_om_pilot -v` trong datamind_deploy, với hai máy chủ loopback tạm thời.

Còn phải xác minh DEV thật, OIDC/JWKS, Q-26, quyền bot, lineage, snapshot bền vững và thu hồi quyền theo kế hoạch SP-19. Chưa có quyết định ghi ngược. Có thể khôi phục cấu hình cũ trong Audit & Rollback. Thao tác đọc thử không yêu cầu migration.

## Giao diện

Workspace dùng [Inter Variable](https://github.com/rsms/inter/blob/master/docs/font-files/InterVariable.woff2) theo [kiểu chữ giao diện OpenMetadata](https://github.com/open-metadata/OpenMetadata/blob/main/openmetadata-ui/src/main/resources/ui/src/styles/variables.less). Font và giấy phép SIL OFL 1.1 nằm trong live_lab/static/fonts. Giữ IBM Plex Mono cho khối mã và định danh.
