# SP-01 · Hợp đồng EW và OpenMetadata khi phát triển offline

Phạm vi CON-06 trên [EW dd42a9f](https://github.com/longnh59/ew_model/tree/dd42a9fdf6fbb3f48d4be681ffbf0a5fd4085049). Phiên bản Datamind chưa xác định. Tài liệu này cập nhật trình tự trong SP-00, dời kiểm tra máy chủ đến SP-06. Không cần cài OpenMetadata, Docker hay cung cấp token.

## Quyết định kiến trúc

| Thành phần | Trách nhiệm | Mức đã kiểm chứng |
|---|---|---|
| EW core | Tính metric, phát hiện, tương quan sự cố gốc/con, SLA | Giữ nguyên thuật toán |
| Adapter | Đọc metadata, chuẩn bị TestCase, dựng bản xem trước kết quả | Kiểm thử cục bộ với dữ liệu giả |
| OpenMetadata | Danh bạ, nhóm, chính sách và trạng thái xử lý chính thức khi tích hợp | Chờ xác nhận phiên bản, quyền thực tế và API |
| Worker gửi kết quả | Outbox bền vững, chống trùng, đối soát trạng thái | Thiết kế cho SP-03 |
| Trợ lý | Đọc bằng chứng tổng hợp đã lọc, đề xuất bước xác minh | SP-04, đóng chức năng thực thi |
| Giao diện | Ưu tiên danh sách việc và trang incident của OM, liên kết tới bằng chứng EW | SP-05, chưa fork UI |

Dùng ID tài sản làm khóa ổn định khi có, FQN đầy đủ để gọi API. Tách ID và FQN TestCase khỏi ID bảng, incident và task. Phiên cá nhân quyết định quyền xem và nhận việc. Bot chỉ phục vụ đồng bộ. Khi thiếu định danh hoặc quyền thì từ chối thao tác. Khi OM gián đoạn, EW tiếp tục đo và giữ kết quả chờ đối soát. Không vận hành song song hai quy trình đóng sự cố.

## Hợp đồng đã đối chiếu

Nguồn tại [OpenMetadata 4285f6e](https://github.com/open-metadata/OpenMetadata/tree/4285f6e747f1dff57e8c148b315063adb6a1b318/openmetadata-spec/src/main/resources/json/schema). Kiểm tra tập con của schema theo mã tham chiếu, chưa xác minh hành vi máy chủ.

- [createTestCase.json](https://github.com/open-metadata/OpenMetadata/blob/4285f6e747f1dff57e8c148b315063adb6a1b318/openmetadata-spec/src/main/resources/json/schema/api/tests/createTestCase.json#L81) yêu cầu name, entityLink và testDefinition. testSuite không bắt buộc trong schema này. Trong datamind_deploy/openmetadata_adapter.py dòng 299, bên gọi phải cung cấp monitor_id, asset_fqn hoặc fullyQualifiedName và test_definition_fqn. Thiếu trường sẽ phát sinh ValueError trước HTTP. Hàm create_or_update_monitor vẫn là thao tác PUT thật khi có cấu hình thật. Chỉ chạy bằng mock trong sprint này. Chưa hỗ trợ định nghĩa cần tham số riêng.
- [createTestCaseResult.json](https://github.com/open-metadata/OpenMetadata/blob/4285f6e747f1dff57e8c148b315063adb6a1b318/openmetadata-spec/src/main/resources/json/schema/api/tests/createTestCaseResult.json#L97) yêu cầu timestamp, testCaseStatus, testResultValue. [Đơn vị timestamp](https://github.com/open-metadata/OpenMetadata/blob/4285f6e747f1dff57e8c148b315063adb6a1b318/openmetadata-spec/src/main/resources/json/schema/type/basic.json) là mili giây Unix. [Trạng thái OM](https://github.com/open-metadata/OpenMetadata/blob/4285f6e747f1dff57e8c148b315063adb6a1b318/openmetadata-spec/src/main/resources/json/schema/tests/basic.json#L89-L102) gồm Success, Failed, Aborted, Queued.
- Hàm preview_test_result tại dòng 79 chỉ trả bộ ba phương thức, đường dẫn tương đối và thân yêu cầu. Quy ước pilot giới hạn timestamp 13 chữ số và hai kết quả đã xác nhận. Dữ liệu đầu vào chỉ gồm observed, expected, threshold dạng số hữu hạn. Tên trường và kiểu số không đủ bảo đảm ẩn danh. Bên gọi phải xác nhận nguồn là metric tổng hợp được phép xuất. Không đưa dữ liệu dòng vào hàm.
- owner_refs tại dòng 195 giữ nhiều tham chiếu trong fetch_tables_metadata. Trường owner cũ vẫn lấy tên đầu tiên để tương thích. Kho cấu hình chưa lưu danh sách này. Kiểm tra FQN chỉ kiểm tra hình thức cơ bản, chưa tra cứu thực thể trên OM. Trước khi gửi thật phải đối chiếu TestCase với đúng bảng và định nghĩa.
- Q-59 còn mở. Không tự đóng khi batch phục hồi. Xác minh cấu hình autoCloseIncident tại DEV. Không tự thêm trường này vào payload tạo TestCase.

## Chạy thử không cần máy chủ

Từ thư mục datamind_deploy chạy lệnh sau. Sáu bài OfflineContractTests không mở socket. Bộ test_datamind đầy đủ có máy chủ HTTP giả tạm thời trên loopback.

```bash
python -W default -m unittest test_datamind.OfflineContractTests -v
```

Ví dụ trong Python khi đang ở cùng thư mục

```python
from openmetadata_adapter import preview_test_result
print(preview_test_result("svc.db.sales.orders.EW01", 1800000000000,
                          "Failed", {"observed": 0, "threshold": 100}))
```

Tình huống nghiệm thu tiếp theo dùng một bảng orders chậm, ba báo cáo phụ thuộc, hai owner khác loại và một bảng orders ở schema khác. Người trực thuộc nhóm thấy một việc gốc và ba ảnh hưởng. Người ngoài phạm vi bị từ chối kể cả khi biết URL. Nhận việc, giao lại, xem bằng chứng, yêu cầu AI đề xuất, xử lý thủ công và đo lại. Kiểm tra báo cáo chạy lại trước khi xác nhận đóng. Không có LLM vẫn xem được bằng chứng.

## Prompt cho Antigravity

> Đọc AGENTS.md và docs/SP01_OM_OFFLINE.md. Chạy bộ OfflineContractTests trước khi sửa. Chỉ dùng fixture, mock và mã nguồn tham chiếu. Không cài OM, kết nối Datamind, đọc token thật, gửi dữ liệu ra ngoài, sửa thuật toán hay phát triển tiếp UI standalone. Bắt đầu SP-02 và bàn giao từng sprint bằng commit riêng. Điều phối bốn agent theo thứ tự bên dưới. Mỗi agent cung cấp diff, lệnh kiểm thử, kết quả PASS/FAIL/BLOCKED, rủi ro, cách quay lui và nguồn file:dòng. Ghi rõ kết quả giả lập. Không báo đạt tích hợp thật trước SP-06.
>
> 1. Agent IAM và catalog, SP-02. Xây fixture user, team, role, policy, domain và lineage. Lưu nhiều owner theo ID và loại, kiểm thử đổi tên, hai bảng trùng tên, thiếu owner, người bị thu hồi quyền. Không suy ra quyền từ owner. Bàn giao migration có rollback và ma trận quyền đề xuất theo Q-26.
> 2. Agent tích hợp, SP-03. Dùng transport giả cho TestCase và kết quả. Bổ sung ánh xạ ID, outbox và đối soát. Kiểm thử gửi lặp, lỗi sau ghi, sự kiện đến muộn, mất kết nối và phục hồi. Một lỗi gốc tạo một việc, giữ ba ảnh hưởng, không mất P1, không tự đóng, không phát thông báo kép.
> 3. Agent trải nghiệm và AI, SP-04 đến SP-05. Dựng prototype luồng người trực nêu trên bằng dữ liệu giả. Đưa ra giả thuyết kèm bằng chứng và hướng xác minh. Không thực thi SQL hay tự đổi trạng thái. Kiểm thử mất LLM và dữ liệu nhạy cảm. Bàn giao ảnh và sơ đồ điểm tích hợp cần xác minh.
> 4. Agent QA độc lập. Chạy kiểm thử âm, hồi quy và kiểm tra quyền theo từng sprint. Đánh dấu BLOCKED với phiên bản, SSO, quyền bot, deep link, task và hành vi máy chủ chưa thể chứng minh offline. Lập checklist SP-06 trên DEV và điều kiện dừng trước SP-07.
