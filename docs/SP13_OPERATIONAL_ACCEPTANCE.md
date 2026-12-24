# SP-13 — Kiểm tra tích hợp và vận hành

Nhánh gốc SP-12B dba1c4a. Không thay đổi main. Không tự động gửi dữ liệu sự cố hoặc API key tới nhà cung cấp khi chạy CI.

## Phạm vi bằng chứng

- `datamind_deploy/test_sp13_acceptance.py` kiểm tra server lab bằng HTTP, từ chối ghi cấu hình giả lập khi bật cờ production, bỏ qua override trong cấu hình cũ khi chạy scheduler, kiểm tra kiểu JSON của xác nhận chi phí và phản hồi OM sai schema. Test cờ production sử dụng SQLite và IAM lab, chưa chứng minh SSO.
- `sp07_config_and_scheduler.py` và `om_spm05_service.py` bỏ qua override khi chạy production, kể cả remeasure. Đo lại loại sự cố CLOSED và RESOLVED. Cần kiểm thử riêng remeasure DQ-12 với dữ liệu DEV.
- `static/spm05/ai_advisor_view.js` hiển thị nguồn và nhãn demo, hủy luồng cũ khi đổi kết nối, bỏ kế hoạch nạp bù và rollback điền sẵn. Người dùng chủ động chọn gửi duyệt. `api_client.js` tách request theo phiên. `app.js` chỉ tự chọn danh tính lab khi health xác nhận offline. Chưa có kiểm chứng đăng nhập SSO trên cụm.
- `sp13_browser.py` dùng Chrome, server lab tạm và sự cố demo. Kiểm tra gửi bị khóa khi chưa cấu hình, cuộn độc lập bằng khoảng trống đo layout, mở danh mục cloud/self-hosted ở 1366×768 và 1920×1080. Ảnh CI sp13-lab-ui chụp trước khi thêm khoảng trống. Không kiểm chứng chất lượng câu trả lời, streaming thật hay WCAG toàn diện.
- Job sp13-postgres dùng container PostgreSQL 16 tạm, chạy 4 migration và kiểm tra 2 worker tranh cùng lease trong một phiên DB. Đã sửa khởi tạo DistributedLeaseManager, dấu chấm phẩy trong comment DDL và datetime của driver. Job đặt search_path tới ops, public trong phiên test. Cần xác minh search_path cho role runtime trên DEV và chạy thử HA/restore riêng.

## Kiểm tra DEV theo quyền được cấp

1. Kiểm tra EW và OM qua HTTPS từ máy được phép truy cập. Nạp OM_BOT_TOKEN chỉ đọc bằng cơ chế secret của hạ tầng. Không dùng tài khoản quản trị hoặc đưa token vào Git, log, URL.
2. Trong giao diện EW, đăng nhập bằng tài khoản cần nghiệm thu. Vào Cài đặt cá nhân → Kết nối AI, thêm provider, endpoint, model và khóa nếu cần. Chạy kiểm tra cấu hình, kết nối và danh sách model. Mã kết nối lấy từ trường connection_id trong phản hồi GET /api/v2/me/ai-connections của chính tài khoản.
3. Từ datamind_deploy chạy lệnh sau. Bỏ hai tùy chọn cuối khi chưa đồng ý chi phí. Khi đó kết quả tổng hợp luôn là INCOMPLETE. Chỉ nhập token phiên EW tại lời nhắc ẩn, không nhập API key LLM.

```bash
python sp13_acceptance.py --ew "$EW_DEV_URL" --om "$OM_DEV_URL" \
  --connection-id "$EW_CONNECTION_ID" --confirm-inference-cost
```

4. Chương trình gọi /readyz, kiểm tra mẫu OM bằng GET và chỉ gọi bài thử inference khi chọn rõ kết nối và xác nhận. Mã thoát 0 yêu cầu mọi probe đạt. Mã 1 là thiếu bằng chứng hoặc lỗi. Mã 2 là tham số sai. Báo cáo chỉ chứa thời gian, cờ kiểm tra và loại lỗi. Không lưu nội dung phản hồi mô hình. Endpoint tùy chỉnh có thể mô phỏng giao thức, cần đối chiếu request với log provider trước khi ký nghiệm thu.
5. PROBES_PASS chỉ xác nhận phạm vi probe. Xác minh độc lập tài khoản khác domain bị từ chối, nguồn thật đọc được, owner nhận đúng sự cố, evidence khớp số đo, SSO hết hạn, dừng stream, gửi duyệt khác người lập, đo lại và đóng thủ công. Kiểm tra đồng bộ OM còn mới theo SLA của cụm, phân quyền bot và khả năng giao thông báo thực tế. Kiểm tra catalog có dữ liệu mẫu của cả năm nhóm, không suy từ số bản ghi mẫu ra độ phủ toàn catalog.

## Còn mở

Chưa có endpoint DEV và tài khoản được kết nối tại workspace. Không xác nhận inference ngoài, SSO, đồng bộ OM DEV, kênh gửi thật hoặc năng lực PROD. Việc chọn gateway tổ chức legacy trực tiếp từ dropdown cá nhân, tối ưu truy vấn history và quản lý phiên bản grid từ SP-12B còn mở. Dùng gateway nội bộ qua cấu hình cá nhân khi chính sách quản trị cho phép. Chưa tự phê duyệt triển khai.

## Nhật ký xác minh

- CI 103 phát hiện toán tử JSONB ? trong migration bị đổi thành %s. Tách xử lý DDL khỏi chuyển đổi bind parameter và thêm test hồi quy.
- CI 104 tại 15219a8 chạy PostgreSQL 16 thành công, 4 migration UP, 2 lần chiếm lease với worker khác nhau. Chrome đạt cả hai độ phân giải với 11 lựa chọn. Kiểm tra ảnh desktop phát hiện phần tổng quan còn hiển thị nguyên nhân từ fixture dù AI chưa cấu hình.
- Bản tiếp theo lọc ứng viên thiếu xác minh, người xác minh hoặc bằng chứng khỏi dữ liệu sự cố trả về và operator summary, giữ nguyên bản ghi gốc. UI hiện Chưa xác định nếu thiếu thông tin. Đây là kiểm tra trường dữ liệu, chưa có quy trình ký xác nhận nguyên nhân độc lập. Bổ sung assertion ở API và Chrome. Các kết quả tại commit trước cần được đối chiếu lại với CI ở HEAD.
