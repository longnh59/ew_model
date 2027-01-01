# SP-28. Gửi cảnh báo qua OpenMetadata

Tài liệu xác định cách Early Warning (EW) dùng cảnh báo (Alert) của OpenMetadata để gửi sự cố tới người nhận, phạm vi áp dụng và điều kiện vận hành.

## 1. Quyết định

| ID | Nội dung | Trạng thái |
|---|---|---|
| DEC-85 | OpenMetadata là một kênh thông báo của EW. Khi quản trị viên chọn kênh này và bật gửi thật, mỗi sự cố của giám sát được ghi thành một kết quả test case của bảng trong OpenMetadata. Cảnh báo của OpenMetadata lọc theo miền và gửi tới người nhận. | Đã xác nhận: người dùng chọn phương án dùng alert OpenMetadata |

DEC-SPEC-02 giữ nguyên với đặc tả tài sản dữ liệu: EW chỉ ghi đặc tả lên OpenMetadata sau khi steward bấm áp dụng. DEC-85 chỉ cho phép ghi test case, kết quả test, loại test của EW và cảnh báo do quản trị viên tạo.

## 2. Luồng xử lý

| Sự kiện ở EW | Ghi sang OpenMetadata |
|---|---|
| Mở sự cố, hoặc tăng mức ưu tiên | Test case `ew_<mã giám sát>`, kết quả `Failed` |
| Lỗi lặp lại ở kỳ sau trong cùng sự cố | Không ghi, để người nhận không bị báo lặp |
| Đóng sự cố với lý do đã sửa, báo động giả hoặc thay đổi có chủ đích | Kết quả `Success` kèm lý do đóng, sau đó chuyển incident của test case trong OpenMetadata sang `Resolved` |
| Đóng sự cố với lý do không xử lý | Không ghi, test case giữ `Failed`, incident trong OpenMetadata vẫn mở |
| Sự cố mở từ test case do OpenMetadata tự chạy | Không ghi, kết quả đã có ở OpenMetadata |

Quy tắc áp dụng:

- Kết quả chỉ chứa số tổng hợp và mã sự cố, không chứa dòng dữ liệu (R-25).
- Loại test `dqEarlyWarningMonitor` thuộc nền tảng `Other`. EW bỏ qua loại test này khi đọc test case từ OpenMetadata, vì vậy một lỗi không sinh hai sự cố.
- OpenMetadata từ chối yêu cầu (thiếu quyền, bảng chưa có trong OpenMetadata): tin chuyển ngay sang kênh dự phòng. OpenMetadata tạm thời không phản hồi: EW gửi lại theo số lần và khoảng chờ đã cấu hình, hết số lần thì chuyển sang kênh dự phòng.
- Kênh dự phòng là bắt buộc. Dự báo, nhắc quá hạn và giám sát cạn số lần thử không phải kết quả đo nên đi kênh này.
- Trạng thái “OpenMetadata đã nhận” xác nhận kết quả đã được ghi. Kết quả gửi tới người nhận xem trong mục cảnh báo của OpenMetadata.

## 3. Thao tác trên giao diện

1. Quản trị viên mở Quản trị > Thông báo, chọn kênh chính OpenMetadata, chọn kênh dự phòng, bật Gửi thật và lưu.
2. Tại mục Cảnh báo trong OpenMetadata, quản trị viên bấm Thêm cảnh báo, chọn miền, người nhận và kênh.
3. Mục này hiển thị các cảnh báo test case đang có, quyền còn thiếu và trường hợp chưa có cảnh báo nào nhận kết quả `Failed`.

Việc sửa, tắt, gửi thử và gửi tới địa chỉ riêng thực hiện trong OpenMetadata. EW không lưu và không hiển thị địa chỉ hoặc khóa của kênh nhận.

## 4. Điều kiện vận hành

- Bot của EW có quyền tạo và sửa test case (EditTests trên bảng), Create trên TestDefinition, Create trên EventSubscription và quyền xem cảnh báo.
- OpenMetadata đã khai báo máy chủ thư nếu dùng Email. Kênh chat gửi tới chủ sở hữu cần địa chỉ khai báo trong hồ sơ người dùng hoặc nhóm.
- Bảng có chủ sở hữu và miền trong OpenMetadata.
- Quản trị > OpenMetadata có Địa chỉ mở trên trình duyệt khi EW kết nối OpenMetadata bằng tên máy nội bộ. Thiếu địa chỉ này thì EW không hiển thị liên kết sang OpenMetadata.

## 5. Lỗi được sửa kèm

Tiến trình gửi nền không đọc lại lựa chọn Gửi thật, nên tin gửi lại, nhắc quá hạn và dự báo bị ghi là mô phỏng dù đã bật. Mỗi lượt gửi hiện đọc lại cấu hình trước khi gửi.

Liên kết “Mở trong OpenMetadata” dùng địa chỉ kết nối nội bộ của máy chủ nên trình duyệt không mở được. Liên kết hiện dùng Địa chỉ mở trên trình duyệt.

## 6. Nội dung chờ xác nhận

| ID | Nội dung cần xác nhận | Phần chịu ảnh hưởng | Trạng thái |
|---|---|---|---|
| Q-85 | Quyền của bot EW trên OpenMetadata DEV đối với test case, TestDefinition và EventSubscription | Mục 4 | Đã xác nhận trên DEV ngày 30/12/2026: tạo được cảnh báo, ghi được Failed và Success |
| Q-86 | OpenMetadata DEV đã khai báo máy chủ thư và địa chỉ kênh chat của các nhóm | Mục 4 | Chờ xác nhận |
| Q-87 | Test case do EW tạo kế thừa chủ sở hữu và miền từ bảng trên OpenMetadata DEV | Mục 2 | Chủ sở hữu: đã xác nhận, incident được giao cho đội sở hữu bảng. Miền: chờ xác nhận |

## 7. Kết quả thử trên DEV

Lượt thử ngày 30/12/2026 dùng giám sát MON-216619 trên bảng `core.fct_daily_payment`, bản `7365a1e5`.

| Bước | Kết quả |
|---|---|
| Tạo cảnh báo “[TEST] EW alert Banking” từ EW | Đạt |
| Mở sự cố INC-SCH-6735BF, ghi `Failed` | OpenMetadata đã nhận ở lần gửi thứ nhất |
| Đóng sự cố, ghi `Success` | OpenMetadata đã nhận ở lần gửi thứ nhất |
| Incident trong OpenMetadata sau khi đóng sự cố | Không tự đóng ở bản `7365a1e5`. Bản sau gửi thêm yêu cầu `Resolved`, chờ thử lại trên DEV |
| Thư tới chủ sở hữu bảng | Chưa xác định, phụ thuộc Q-86 và Q-87 |

Sau lượt thử, kênh thông báo trở về cấu hình trước đó và giám sát thử đã tắt.

## 8. Căn cứ

- OpenMetadata v2.1.x, Alerts API: https://docs.open-metadata.org/v2.1.x/api-reference/alerts.md
- OpenMetadata v2.1.x, Alert Behavior Reference: https://docs.open-metadata.org/v2.1.x/how-to-guides/data-quality-observability/alerts-notifications/alert-behavior-reference.md
- OpenMetadata v2.1.x, Test Case Results: https://docs.open-metadata.org/v2.1.x/api-reference/data-quality/test-cases/results.md
