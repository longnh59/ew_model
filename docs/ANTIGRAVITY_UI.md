# Tiếp quản UI cảnh báo sớm · D01–D12

**Prompt ngắn để dán vào Antigravity**

> Mở longnh59/ew_model tại feat/ew-ux-shift-console. Đọc toàn bộ docs/ANTIGRAVITY_UI.md rồi làm vai trò điều phối. D01–D12 đã được chủ dự án duyệt về thiết kế. Tạo các agent theo bảng, kiểm tra nguyên mẫu thật, sửa theo thứ tự phụ thuộc, ghi bằng chứng theo U01–U08. Không đổi ngưỡng, không tự chốt IAM, không phát hành hay ghi lên máy chủ thật.

## 1. Bắt đầu từ mã đang chạy

1. Kiểm tra git status, HEAD, đối chiếu thay đổi với 444b3a192febabfc9e513e75b2b69c34f481eb67 và đọc AGENTS.md. Nếu đang dùng bản vá, kiểm tra base và nội dung thay đổi trước khi làm việc. Không thay đổi nhánh nền. Tạo nhánh con từ HEAD vừa xác minh, mỗi PR một vấn đề, giữ nguyên thay đổi của người dùng.
2. Đọc [quy chuẩn](UI_DESIGN_SYSTEM.md), [bản quyết định và bài thử](EW_UI_Design_Review.md), [55 kịch bản gốc](tham_dinh_c3af007/THAM_DINH_c3af007.md#kich-ban) và [lộ trình P0](tham_dinh_c3af007/README.md). Ưu tiên nhánh hiện tại thay cho hướng dẫn checkout cũ trong tài liệu lịch sử. Không thay số UC, POL, Q hoặc KB.
3. Chạy trong worktree Lab riêng, không dùng kho dữ liệu thật. Từ gốc repo chạy các lệnh dưới đây. Trước khi backfill, kiểm tra worktree chưa có DB người khác.

```bash
cd live_lab
python scheduler.py --help
python web_app.py --host 127.0.0.1 --port 8765
```

Mở http://127.0.0.1:8765/ để kiểm tra trạng thái chưa có số đo. Dùng Phòng thử trong bản Lab có dữ liệu tổng hợp. Bản kiểm tra chế độ vận hành cần DQ_LAB_MODE=0, chỉ chạy cục bộ, kiểm tra cả đường dẫn #lab. Không đưa bí mật vào URL, ảnh, log hay git.

## 2. Giao việc và điều kiện nhận

| Agent | Đầu vào và việc phải làm | Đầu ra bắt buộc |
|---|---|---|
| Điều phối | Kiểm tra nhánh, chốt hợp đồng dữ liệu với backend và thứ tự tích hợp. Tách worktree, một người ghi mỗi tệp. | Ma trận D01–D12 × UC × tuyến API × test × trạng thái. Chặn merge nếu thiếu kiểm chứng P1, quyền hoặc ghi thật. |
| QA trình duyệt | Làm trước. Chạy U01–U08 trên Chromium và Edge, sáng/tối ở 1280×720, 1440×900, 320 CSS px, phóng 200%, Tab, Esc và trình đọc màn hình. Thử phản hồi chậm, 403, 409, mất mạng. | Test tái hiện, ảnh trước/sau không chứa PII, log console và HTTP, bước lỗi, số bước và focus khi quay lại. Kiểm cả biểu đồ, ngăn chính sách và 18 trang. |
| Dữ liệu và SLA | Đối chiếu engine.py, web_app.py, scheduler.py. Xác định ID tài sản, mốc thu thành công, lịch, múi giờ, chốt kỳ, giờ dùng báo cáo, lineage và biên nhận nhãn. | Fixture có 0, null, SKIP, SHADOW, timeout, thu lại, >200 hồ sơ. Trả số gốc đúng theo quyền, phân trang, hạn và bằng chứng đích. Kiểm SLA khi DB không đổi. |
| IAM và an toàn AI | Đọc kế hoạch IAM, Q-26, Q-53/54/59. Xác thực ở API, xét quyền tài sản và thao tác, actor từ phiên, chặn truy cập chéo. Tách đọc, duyệt, chạy và khôi phục. | Test âm qua API, URL và UI. Bản sửa sau duyệt phải mất hiệu lực, chặn chạy lặp, lỗi từng bước giữ hồ sơ mở. Không mở các nút chỉ xem khi còn thiếu điều kiện. |
| Chính sách và audit | Bổ sung API nháp, diff, phạm vi, phiên bản gốc, lý do, duyệt, áp dụng, đọc lại và khôi phục bằng bản mới. | Hai người sửa song song chỉ một người lưu được. 409 giữ bản nhập. Kiểm null, audit và che bí mật. Không đổi nội dung chính sách mẫu. |
| UI vận hành | Sở hữu ui_template.html, static/app.js, static/app.css. Sửa lỗi QA trước, sau đó nối hợp đồng đã kiểm chứng của ba agent trên. | Ca trực và bàn giao nhất quán. Chưa có bằng chứng thì ghi chưa xác minh. Giữ focus, không mất bộ lọc, phân biệt gốc/con, nhãn, gửi và tiếp nhận. |
| Nghiệm thu và hạ tầng | Kiểm tra lại độc lập. Đối chiếu CON, IAM, DEV và các bài thử người dùng. | Báo cáo đạt, chưa đạt, chưa chạy theo từng bài. Kèm lệnh tái hiện, PR đề nghị, rollback, yêu cầu vận hành máy chủ và bằng chứng còn thiếu. Không tự deploy. |

QA có thể chạy song song với việc đọc hợp đồng. Tích hợp thay đổi backend lần lượt trên cùng web_app.py. Chỉ agent UI sửa ba tệp giao diện. Sau khi QA xác nhận lại, chuyển sang thử người dùng. Nếu môi trường không hỗ trợ agent, thực hiện lần lượt và giữ các đầu ra tách riêng.

## 3. Phạm vi đã xây và giới hạn

| Luồng | Đã có trong nguyên mẫu | Cần hoàn tất trước nghiệm thu |
|---|---|---|
| D01–03 | Ca trực mặc định, chọn lưới làm trang đầu theo trình duyệt, lọc lĩnh vực, gốc và kỳ. Báo cáo bàn giao là ảnh chụp lúc tải. | Chưa có SLA độ mới theo từng nguồn. Thẻ thứ ba dùng số gốc chưa giao, không suy ra nguồn trễ. Cần mốc sử dụng báo cáo riêng, danh mục đích, lọc theo quyền và link chia sẻ an toàn. |
| D04 | Cùng cách chọn lần thu mới nhất theo bảng, ngày, monitor, phân đoạn ở ô và ngăn chi tiết. Có lỗi thu là dấu vết trong kỳ, không chứng minh lần cuối vẫn lỗi. | Chưa đủ mẫu số để xác nhận toàn ô đạt, chưa có mốc chốt và danh mục địa bàn theo hiệu lực. Xác minh đợt thu lại, thiếu kỳ và giá trị loại trừ. |
| D05 | GET incidents?filter=shift trả đủ gốc mở và 200 bản gần đây cùng cha liên quan. Đồng hồ dựa trên giờ máy chủ lúc tải. GET incidents/timeline chỉ trả sự kiện và trạng thái kênh. Thao tác Lab gửi expected_status và kiểm tra trong giao dịch SQLite. | Lịch sử cũ ngoài danh sách cần tra theo ID. Đếm theo dữ liệu tải, chưa tự đồng bộ sự cố mới. Nhãn API theo bảng khác xác nhận từng đích. API tương thích cũ không gửi expected_status chưa có cùng ràng buộc. Không coi bảo vệ UI là IAM. |
| D06–07 | Chờ duyệt là bộ lọc hồ sơ. Chỉ cho tạo nháp AI cục bộ trong Lab khi chưa cấu hình LLM. UI khóa duyệt, chạy thật và khôi phục. Chính sách chỉ xem trước, không POST policy. | Chưa có phiên đăng nhập riêng cho Của tôi, phiên bản duyệt, API nháp hoặc quyền nghiệp vụ. Các API ghi cũ vẫn tồn tại, chưa được phép mở dịch vụ công khai. Kiểm tra lại toàn bộ thao tác ghi cấu hình khác. |
| D08–10 | Token hai chế độ, IBM Plex cục bộ, điều hướng phím trong lưới, danh sách phụ thuộc và bảng số liệu. | Chưa nghiệm thu WCAG, bố cục và hoạt động thực tế trên trình duyệt. Kiểm focus bị che, tooltip, cuộn và biểu đồ chuỗi không đều. |
| D11–12 | Nguồn kiểm thử ở test_flow.py và test_improvements.py. | Chạy U01–U08 với người dùng phù hợp. Ghi rõ mẫu, trung vị, số đúng và sai nghiêm trọng. Không tự điền kết quả. |

## 4. Kiểm tra bắt buộc từ gốc repo

```bash
node --check live_lab/static/app.js
(cd dq_ew && python -W default -m unittest test_doc test_extensions -v)
python -W default -m unittest live_lab.test_flow live_lab.test_config_api live_lab.test_ai_ops live_lab.test_multi_db_domains live_lab.test_asset_spec live_lab.test_improvements -v
(cd datamind_deploy && python -W default -m unittest test_datamind -v)
git diff --check
```

Chạy CI 3.11 và 3.13. Ghi riêng ResourceWarning về kết nối SQLite. Không bỏ test để làm xanh CI. Với hai phiên cùng nhận một hồ sơ mới, yêu cầu đúng một 200 và một 409. Với chính sách, xác nhận thay đổi cục bộ rồi đóng không phát sinh lệnh ghi. Với AI, xác nhận không tự chạy. Số liệu mock hoặc DOM mô phỏng chưa xác nhận trải nghiệm thật.

## 5. Điều kiện kết thúc

Đính kèm danh sách tệp, kết quả lệnh, kịch bản chưa chạy, rủi ro và cách hoàn tác. Chỉ báo đủ điều kiện pilot khi có bằng chứng cho các luồng đã chọn. Mỗi lỗi P1 bị bỏ sót, ghi chồng, lộ dữ liệu hoặc thành công giả đều chặn luồng đó. Để khôi phục bản trước trên môi trường thử, dừng dịch vụ và chuyển sang worktree sạch tại 444b3a1. Không xóa DB hoặc thay đổi lịch sử Git.
