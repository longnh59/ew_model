# SP-21 — Tổ chức, tài sản và quyền truy cập theo OpenMetadata

## Lệnh thực thi cho Antigravity

Bạn là trưởng nhóm triển khai. Hãy sửa mã, kiểm thử, push và bàn giao tại REVIEW. Không dừng ở bước lập kế hoạch. Áp dụng trên longnh59/ew_model. Đọc AGENTS.md, CLAUDE.md, .github/workflows/ci.yml, docs/SP19_DEV_CHECKS.md, docs/SP19_OPENMETADATA_DEV_EXECUTION_PLAN.md, tài liệu IAM, UC và POL ở commit nền. Giữ quyết định Q-26 chưa chốt ở trạng thái chưa xác định, không tự cấp quyền cho vai trò chưa ánh xạ.

- Nền duy nhất là feat/sp20-account-ux tại 3bbbe3ea779173319f307f2fb577ae802b008bdb. main chưa bao gồm SP-19/20. Không tự đổi nền.
- Nhánh đích duy nhất là feat/sp21-om-governance. Dùng worktree mới, giữ nguyên các phiên demo đang chạy. Trước khi nhận việc, xác minh đúng repo, bản ghi phê duyệt độc lập, SHA control, SHA-256 file chỉ dẫn theo byte Git và trạng thái nhiệm vụ. Đọc trạng thái riêng trước hàng đợi. Tuân thủ claim_policy, dừng nếu đã có người nhận, nhánh đích đã tồn tại, SHA lệch hoặc có xung đột. Không tự sửa phê duyệt, không chạy lại SP-06.
- Chép nguyên bản chỉ dẫn đã xác minh vào docs/SP21_OPENMETADATA_PLAN.md trên nhánh đích. Tạo docs/SP21_TRACEABILITY.md với các cột yêu cầu, mã nguồn, kiểm thử, kết quả, giới hạn. Commit theo từng phần triển khai. Không merge, force push, xóa nhánh, triển khai máy chủ hoặc thay đổi cấu hình watcher.
- Phạm vi ngoại tuyến. Dùng SQLite tạm, HTTP loopback, bộ mẫu hợp đồng và CI sẵn có. Không dựng OpenMetadata, không gọi DEV/PROD, không ghi ngược danh mục, không dùng khóa thật, không gọi LLM trả phí. Không đổi thuật toán dq_ew. Dữ liệu giả lập phải có nhãn. Không coi mô phỏng là nghiệm thu tích hợp thật.

## Kiến trúc và điểm xuất phát

OpenMetadata (OM) là nguồn chuẩn cho danh tính, thành viên nhóm, vai trò, chính sách tài sản, cấu trúc danh mục, miền, sản phẩm dữ liệu, chủ sở hữu và lineage. IdP xác thực danh tính. EW quản lý monitor, SLA, sự cố, phương án, phê duyệt và quyền thực thi riêng. Giao diện quản trị thông tin OM là chỉ đọc, có liên kết về OM khi đã xác minh URL. Giới hạn EW chỉ được thu hẹp quyền. Không tạo hệ thống mật khẩu hay trình quản lý chính sách OM thứ hai.

Các vị trí cần đối chiếu tại SHA nền, tính từ datamind_deploy/

- om_rest_iam_catalog.py dòng 252–260 chọn vai trò hạng cao nhất, 311–319 và 377–405 lấy miền đầu tiên, 505–530 đồng bộ tăng dần. So sánh cả pipeline, dashboard và cách tính miền người dùng ở 337–355.
- om_spm05_iam.py dòng 125–140 lưu đơn vị và nhóm mô phỏng. Giữ dữ liệu demo cũ, không dùng nhãn đó để cấp quyền thật.
- om_spm05_service.py dòng 1119 lọc công việc theo nhóm, 1184 lọc tài sản theo miền, 1301–1308 mở chi tiết và duyệt lineage, 2364 chọn tài sản giám sát. Kiểm tra cả API tìm kiếm, thống kê, liên kết trực tiếp, báo cáo và nhật ký.
- Rà openmetadata_adapter.py, sp11_om_preflight.py, sp17_om_source_import.py, sp19_om_pilot.py, om_workspace_server.py, sp18_ai_plans_and_executor.py và static/spm05/. Chỉ sửa Operator Workspace, giữ live_lab tương thích.

Tài liệu đối chiếu. Xác định phiên bản máy chủ từ hợp đồng trước khi sử dụng tính năng. Đây là tài liệu tham khảo, không mặc định DEV chạy bản mới nhất.

- https://docs.open-metadata.org/v2.1.x/how-to-guides/admin-guide/roles-policies
- https://docs.open-metadata.org/v2.1.x/how-to-guides/admin-guide/permission-debugger
- https://github.com/open-metadata/OpenMetadata/blob/1.5.0-release/openmetadata-spec/src/main/resources/json/schema/entity/data/table.json
- https://github.com/open-metadata/OpenMetadata/blob/main/openmetadata-spec/src/main/resources/json/schema/entity/data/table.json
- https://github.com/open-metadata/OpenMetadata/blob/main/openmetadata-service/src/main/java/org/openmetadata/service/security/policyevaluator/PolicyEvaluator.java

## Phân công và thứ tự phối hợp

Tạo các agent dưới đây nếu công cụ hỗ trợ. Nếu phải chạy tuần tự, ghi rõ vai trò nào được mô phỏng. Một đầu mối tích hợp thay đổi ở file chung. Agent 1 và 2 thống nhất hợp đồng ID, phiên bản, nguồn và dữ liệu thiếu trước khi lập trình. Agent 3 chốt hợp đồng kiểm tra quyền với 4–6. Agent 7 viết kiểm thử thất bại trước khi sửa và kiểm tra lại độc lập. Mỗi lần bàn giao ghi đầu vào, đầu ra, thay đổi giao diện lập trình, lệnh tái hiện và điểm chưa xác minh.

### SP-21.1 · Agent 1 — Danh tính và cơ cấu tổ chức

- Đồng bộ cây Team, giữ kiểu Organization, BusinessUnit, Division, Department, Group và liên kết cha con theo hợp đồng phiên bản. Cho phép bỏ cấp hợp lệ. Chống vòng lặp, trùng ID, cha thiếu, thành viên ngừng hoạt động. Lưu ID OM ổn định, hiển thị tên có thể đổi.
- Ví dụ thử nghiệm gồm Ngân hàng là BusinessUnit, Phòng Dữ liệu có Group DE và BI, một kỹ sư thuộc cả hai. Người dùng giữ nhiều vai trò trực tiếp và kế thừa kèm nguồn. Bỏ cách chọn vai trò hạng cao nhất làm căn cứ cấp quyền.
- Không đồng nhất BusinessUnit với ranh giới tenant hay Domain. Không quảng bá cách ly đa tenant khi chưa có thiết kế và nghiệm thu riêng. Giữ giới hạn cá nhân SP-20 trong demo, có chuyển đổi dữ liệu và quay lui, không kích hoạt trong production.
- Bàn giao mô hình thành viên, sơ đồ quan hệ và kiểm thử thay đổi nhóm, thu hồi quyền, vô hiệu hóa phiên và xóa cache.

### SP-21.2 · Agent 2 — Danh mục và quyền sở hữu

- Mô hình hóa song song cấu trúc kỹ thuật Service → Database → Schema → Table → Column, phân loại nghiệp vụ Domain/Subdomain và Data Product, quan hệ sở hữu User hoặc Team loại Group. Pipeline và Dashboard là các loại tài sản riêng. Liên kết cùng ID tài sản, tránh tạo bản sao theo từng góc nhìn.
- Chuẩn hóa domain đơn của 1.5 và domains dạng danh sách khi phiên bản hỗ trợ. Bảo toàn mọi tham chiếu hợp lệ, trạng thái thiếu và nguồn kế thừa. Không tự gán chủ sở hữu theo tên miền. Phân biệt owner cá nhân, nhóm, nhiều owner, owner ngừng hoạt động, thiếu owner. Đối chiếu schema phiên bản trước khi cho phép tổ hợp owner.
- Cùng kết quả cho đồng bộ toàn phần và tăng dần. Xử lý đổi FQN, xóa, trùng, phân trang lỗi, cursor lặp và phiên bản thiếu tính năng. Xuất bản snapshot nhất quán sau khi đủ trang. Không dùng snapshot quyền đã hết hiệu lực để cấp phép. Có migration và rollback nếu đổi schema.
- Bàn giao bộ mẫu hai phiên bản, kiểm tra đối soát và danh sách khả năng chưa hỗ trợ. Không phát minh endpoint.

### SP-21.3 · Agent 3 — Quyền hiệu lực phía máy chủ

- Một điểm quyết định chung theo chủ thể đã xác thực, ID và loại tài sản, thao tác, ngữ cảnh, phiên bản chính sách. Xác minh khả năng lấy quyền hiệu lực theo người dùng trên từng phiên bản OM. Không dùng quyền bot đồng bộ làm quyền người dùng. Nếu chưa có cách kiểm chứng, từ chối trong chế độ thật, trả lý do rõ ràng và ghi giới hạn tích hợp.
- Quyền EW cần đồng thời thỏa quyền tài sản OM tương ứng, quyền nghiệp vụ EW và giới hạn cá nhân. Từ chối ưu tiên cho phép, không có căn cứ thì từ chối. Không tự động cho phép theo membership, owner, Domain hay quyền quản trị OM. Các điều kiện không hỗ trợ phải trả trạng thái chưa xác minh. Bộ mô phỏng ngoại tuyến chỉ mô phỏng phạm vi đã khai báo.
- Phân biệt xem mô tả, xem chỉ số tổng hợp, cấu hình giám sát, xử lý sự cố và thực thi. Không mở quyền đọc hàng dữ liệu. Kiểm tra tại API trước khi trả dữ liệu, đếm, phân trang hoặc trả kết quả lưu đệm. Lọc cả nút và cạnh lineage, gợi ý, tìm kiếm, lịch sử, tác vụ nền và xuất báo cáo.
- Bàn giao ma trận thao tác OM ↔ EW và màn hình “Vì sao có quyền?” cho phép xem căn cứ, nguồn trực tiếp/kế thừa, giới hạn và thời điểm kiểm tra. Chỉ quản trị viên được tra người khác. Không lộ thông tin tài sản bị cấm.

### SP-21.4 · Agent 4 — Trải nghiệm Operator Workspace

- Giữ đăng nhập SP-20, bỏ qua chỉ trong demo, font Inter tự lưu, sáng/tối và khung AI cuộn độc lập. Điều hướng theo vai trò, một hành động chính theo ngữ cảnh. Nhãn tiếng Việt, mã kỹ thuật ở phần chi tiết. Không nhân đôi màn hình OM.
- “Khám phá dữ liệu” có tìm kiếm, cây nguồn, bộ lọc miền, sản phẩm, nhóm sở hữu và “Tài sản của tôi”. Phân biệt “Tôi sở hữu”, “Nhóm tôi sở hữu” và “Tôi được xem”. Chi tiết có tổng quan, chất lượng, ảnh hưởng và sự cố. Từ tài sản mở được monitor hoặc sự cố đúng quyền và quay lại giữ bộ lọc.
- “Quản trị” tách cây tổ chức, người dùng, vai trò, chính sách và kiểm tra quyền. Khi nguồn OM thiếu thông tin, hiển thị chưa đồng bộ, chưa có chủ sở hữu, thiếu quyền hoặc lỗi kết nối đúng nguyên nhân. Không tự đổi sang dữ liệu mô phỏng.
- Kiểm tra bàn phím, focus, nhãn trợ năng, trạng thái tải/rỗng/lỗi ở 390, 1024, 1366 và 1920 px. Chụp ảnh trước/sau cùng dữ liệu, kiểm tra tràn trang, chữ và nút bị che.

### SP-21.5 · Agent 5 — Giám sát và sự cố

- Ánh xạ monitor, SLA và incident theo ID tài sản. Tách chủ sở hữu, nhóm trực và người nhận xử lý. Giữ khác biệt giữa miền nghiệp vụ và phân công công việc. Khi thiếu owner, chuyển tới hàng đợi hiện có trong phạm vi được phép, không tự gán quyền.
- Kiểm tra thay đổi owner, nhóm và FQN giữa lúc sự cố mở. Bảo toàn lịch sử và người phê duyệt. Không để chuyển nhóm làm mở rộng quyền truy cập. Bàn giao kịch bản tài sản → cảnh báo → giao việc → đo lại → xác minh và đóng.

### SP-21.6 · Agent 6 — AI và phê duyệt

- Kiểm tra lại quyền của chủ thể thực tế khi lấy bằng chứng, đề xuất, gửi duyệt, duyệt, chạy, trước từng bước, tiếp tục sau bước thủ công và xác minh. Thu hồi giữa chừng phải dừng trước bước tiếp theo, lưu trạng thái cùng lý do, không tự hoàn tất hoặc đóng sự cố.
- Bảo toàn chống tự duyệt, chống chạy lặp, checkpoint, phiên bản kế hoạch, kiểm tra kỳ bằng chứng và chuyển trạng thái SP-18. Chỉ dùng dữ liệu tổng hợp đã lọc. Khi chưa cấu hình AI giữ HTTP 412 AI_NOT_CONFIGURED, không dựng câu trả lời mẫu, không thêm SQL ghi hay thực thi tùy ý.
- Bàn giao kiểm thử quyền thay đổi giữa lúc duyệt và thực thi, gồm truy cập qua liên kết trực tiếp.

### SP-21.7 · Agent 7 — Kiểm thử độc lập và quyết định bàn giao

Kiểm tra tối thiểu các ca sau bằng hành vi thực tế của UI và API. Dùng dữ liệu tạm có nhãn, thay đổi dữ liệu đầu vào để chứng minh kết quả thay đổi. Không hardcode kết quả, bỏ test hoặc nới assertion.

| Ca | Kịch bản | Kết quả bắt buộc |
|---|---|---|
| A01 | Hai người cùng Domain, chỉ một người có quyền trên bảng | Danh sách, số lượng, biểu đồ, lineage, chi tiết và API cùng tuân thủ |
| A02 | Thành viên hai nhóm, một quy tắc cho phép và một quy tắc từ chối cùng thao tác | Từ chối và giải thích được nguồn |
| A03 | Thu hồi nhóm khi đang mở trình duyệt | Yêu cầu tiếp theo bị chặn, không trả dữ liệu cache cũ |
| A04 | Cùng tên bảng ở hai dịch vụ, đổi FQN một bảng | Không gộp nhầm, giữ liên kết giám sát theo ID |
| A05 | Đổi phiên bản hợp đồng, nhiều miền, chưa có miền, owner thiếu hoặc vô hiệu | Bảo toàn quan hệ, không suy diễn quyền |
| A06 | Lỗi trang cuối khi đồng bộ hoặc quyền OM hết hạn | Không cập nhật nửa chừng, không dùng quyền hết hạn |
| A07 | Chỉ được xem metadata | Không sửa monitor, duyệt hay chạy Agent qua UI hoặc API |
| A08 | Thu hồi quyền trong lúc chờ xác nhận thủ công | Dừng an toàn, không chạy bước kế tiếp, có nhật ký |
| A09 | Đăng xuất, đổi tài khoản, mở đường dẫn cũ | Không lộ dữ liệu người trước, production không có bỏ qua |
| A10 | AI chưa cấu hình, thiếu quyền, lỗi nguồn | Phân biệt đúng ba trạng thái, không sinh chẩn đoán giả |
| A11 | Sự cố từ bảng có owner hợp lệ và bảng thiếu owner | Giao đúng phạm vi, đo lại đúng kỳ, đóng theo kiểm chứng |
| A12 | Khôi phục dữ liệu SP-20 sau migration | Quyền không tăng, giữ dữ liệu và lịch sử |

## Kiểm chứng và bàn giao

1. Trước khi sửa chạy baseline theo AGENTS.md và workflow ở commit nền. Chạy lại đủ dq_ew, live_lab, datamind_deploy bằng unittest discover và toàn bộ benchmarks với -W default theo đúng .github/workflows/ci.yml. Bổ sung test mới vào discovery và luồng Playwright. Chạy PostgreSQL 16 và trình duyệt qua CI sẵn có. Không tạo môi trường DEV mới.
2. Báo cáo theo commit kiểm thử. Ghi lệnh, số pass/fail/error/skip, thời gian, cảnh báo, ảnh, lỗi console/network, diff stat, trạng thái Git, đường dẫn CI của HEAD và đối chiếu từng ca A01–A12. Máy chưa cài driver hoặc thiếu quyền thì ghi BLOCKED kèm bằng chứng. Phân biệt rõ test thật, hợp đồng giả lập, chưa chạy và chờ DEV.
3. Bàn giao docs/SP21_TRACEABILITY.md, docs/SP21_ARCHITECTURE.md, docs/SP21_QA_REPORT.md và docs/SP21_ROLLBACK.md. Ghi rõ Q-26, phiên bản OM thực, quan hệ BusinessUnit/tenant và các quyền chưa được nghiệp vụ chốt. Không tự đổi null thành giá trị chính sách.
4. Quét diff loại bỏ bí mật, DB, dữ liệu dòng, log nhạy cảm. Push thường đúng nhánh đích. Ghi kết quả vào status_file và report_file trên control theo quy trình hiện có, bảo toàn nhiệm vụ khác. Dừng tại REVIEW, không tự phê duyệt hay merge. Nếu bị chặn, ghi nguyên nhân và việc còn lại. Không ghi PASS cho phần chưa xác minh.
