# SP-15 · Kết nối AI cá nhân

## Dành cho người vận hành

1. Mở **Cài đặt cá nhân → Kết nối AI**. Chọn đúng giao thức theo tài liệu đơn vị cấp khóa. Chọn LiteLLM khi máy chủ thực sự là LiteLLM. Với dịch vụ tương thích API Chat Completions, chọn nhóm **Tương thích OpenAI**.
2. Nhập URL gốc hoặc URL đầy đủ. Ví dụ `https://proxy.example.test/v1/chat/completions` sẽ lưu `https://proxy.example.test/v1`. Kiểm tra dòng GET và POST. Không đặt khóa trong URL. Xem trước chỉ gửi thông tin định tuyến tới EW.
3. Nếu bị chặn, bấm **Xin duyệt** cho tên miền HTTPS rồi **Kiểm tra lại chính sách** sau khi quản trị viên duyệt. Form chưa được lưu trong thời gian chờ. Nếu nhà cung cấp bị tắt hoặc chưa cho phép tùy chỉnh, liên hệ quản trị viên. Không đổi nhà cung cấp để tránh chính sách.
4. Nhập khóa nếu cần rồi lưu. Thay đích hoặc nhà cung cấp cần nhập lại khóa nếu có khóa cũ. Bước 2 trên thẻ kết nối gọi API liệt kê model. Nếu máy chủ không hỗ trợ liệt kê, nhập Model ID do nhà cung cấp xác nhận. Kiểm tra chi phí và bấm bước 3 để gửi thử thách động. Chỉ `INFERENCE_VERIFIED` xác nhận phản hồi đúng cho lần thử đó. Kết quả này không xác minh chất lượng hoặc danh tính model phía sau proxy.

## Dành cho quản trị viên

- Mở **Chính sách Provider (Admin)** bằng tài khoản có quyền `manage_governance`. Kiểm tra người gửi, đơn vị sở hữu máy chủ, quy tắc egress và phạm vi gửi dữ liệu. Quản trị viên duyệt được mọi yêu cầu, kể cả yêu cầu của chính mình; tên miền quản trị viên tự thêm có hiệu lực ngay (DEC-82). Quyết định thêm tên miền cho mọi người dùng của provider, áp dụng mọi cổng và đường dẫn. Quyền sửa chính sách trực tiếp của quản trị viên vẫn tồn tại. Thu hồi bằng cách bỏ tên miền trong Allowlist Hosts. Lịch sử phê duyệt không thay thế chính sách hiện tại.
- Bấm **Thêm nhà cung cấp** để khai báo dịch vụ chưa có trong danh sách: tên, kiểu API, API URL. Nhà cung cấp thêm tay sửa và xóa được; xóa thì các kết nối đang dùng bị tắt. Nhà cung cấp có sẵn không xóa được, bỏ chọn **Cho phép** để chặn.
- Khi nâng cấp, kiểm kê các endpoint đang dùng. Danh sách trống quay về mặc định của provider. OpenAI-compatible và gateway nội bộ mặc định chỉ cho localhost và 127.0.0.1. Tên miền đầy đủ cần HTTPS. Nếu tắt tùy chỉnh, chỉ các host mặc định cũng nằm trong danh sách hiệu lực được phép. Kiểm tra lại các proxy nội bộ HTTP trước khi nâng cấp.
- Yêu cầu lưu người gửi, provider, tên máy, trạng thái và thông tin xét duyệt trong `ai_host_request`. Khởi động dịch vụ tự tạo bảng và chỉ mục. API trả tối đa 100 bản ghi, ưu tiên yêu cầu đang chờ. Bản ghi audit liên kết qua request_id. Không lưu khóa hay đường dẫn trong yêu cầu duyệt.
- Đảm bảo kiểm soát mạng ra ngoài và DNS ở hạ tầng. Kiểm tra chuỗi hostname không xác thực chủ sở hữu hoặc IP sau phân giải. Khi quay lại SP-14, rà lại danh sách cho phép trước khi chạy, vì phiên bản cũ xử lý danh sách trống khác SP-15.

## Kiểm chứng

Chạy `python -W default -m unittest test_sp13_acceptance.TestSP15 test_sp12a_real_llm_workspace test_sp12b_authentic_runtime -v` từ datamind_deploy. CI chạy thêm Chrome và PostgreSQL 16. Máy chủ loopback kiểm thử giao thức, không cung cấp bằng chứng về bất kỳ dịch vụ LLM thương mại nào.
