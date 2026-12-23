# SP-M05 · Không gian vận hành chất lượng dữ liệu

Triển khai trên longnh59/ew_model từ feat/spm04-enterprise-dq-coverage tại 993ff520bfcc63b84ab0f087087bf871683b46a6. Chỉ push nhánh feat/spm05-om-operator-experience. Đọc AGENTS.md, CLAUDE.md, docs/UI_DESIGN_SYSTEM.md, quy định IAM, UC/SM/POL, mapping OpenMetadata và báo cáo SP-M04 tại base. Dùng worktree riêng. Nếu nhánh đích hoặc công việc đang chạy đã tồn tại, dừng và báo BLOCKED để đối chiếu. Không force push, merge, triển khai, sửa benchmark cũ, tự duyệt hoặc thay đổi quyền.

## Mục tiêu

Người trực mở Công việc của tôi, thấy việc khẩn cấp đúng phạm vi, điều tra bằng chứng và lineage, đề xuất xử lý có người duyệt, đo lại và đóng thủ công. Ứng dụng tiếng Việt chạy loopback tại 127.0.0.1:8766, bảo toàn live_lab trên 8765. Dùng SQLite demo riêng, Engine thật và OpenMetadata giả lập. Không Docker, Datamind, dữ liệu thật, LLM ngoài, kênh gửi thật hoặc thay đổi dữ liệu nguồn. Không mở sprint mô hình. Ghi rõ ảnh hưởng của backlog F-53, F-57 đến F-70 và các Q chưa duyệt. Không báo PASS cho dữ liệu thiếu, chưa đo hoặc chưa xác minh.

## Tổ chức 8 vai trò

Chia agent nếu môi trường hỗ trợ. Nếu chạy tuần tự, ghi rõ trong báo cáo. Phân công quyền sửa file và chốt API chung trước khi triển khai. Phát triển tiếp datamind_deploy/om_workspace_server.py, om_workspace_ui.html, om_e2e_service.py, om_iam_catalog.py, enterprise_lineage.py, om_ai_advisor.py, delivery_reliability.py và dq_ew/operator_summary.py. Không tạo ứng dụng thứ ba.

1. Kiến trúc sản phẩm. Vẽ sitemap, C4, TOGAF và hành trình theo vai trò. Sáu nhóm gồm Công việc của tôi, Sức khỏe dữ liệu, Trung tâm sự cố, Trợ lý AI, Cấu hình giám sát, Quản trị vận hành. Tối đa hai cấp điều hướng. Phân biệt rõ chức năng EW, OM, fixture và phần chờ DEV.
2. Design system. Token Carbon, Light/Dark, font Việt nội bộ, không CDN. Sidebar thu gọn, breadcrumb, search, bảng lọc và phân trang, drawer, biểu đồ, timeline, trạng thái tải/rỗng/lỗi, focus và bàn phím. Hướng tới WCAG 2.1 AA. Không nút giả, JSON thô hay số liệu hardcode trong UI. Tạo trang mẫu component.
3. IAM. User, Team, Owner, Domain và tài sản từ fixture OM. Sáu vai trò Engineer, Steward, Owner, Ops, Manager, Admin. Kiểm tra quyền và phạm vi tại backend. Chỉ đổi danh tính trong demo, dọn cache khi đổi. Xử lý multi-owner, team trống, user vô hiệu và thiếu owner. Không tự cấp quyền hay tạo hệ mật khẩu mới.
4. Workspace. Tối đa bốn KPI cá nhân, hàng đợi P1 và SLA, lọc cá nhân/team, lưu bộ lọc. Drill-down từ Domain qua asset đến monitor và incident. Grid ngày/giờ có chú thích và drawer bằng chứng. Tách SHADOW, SKIP, thiếu dữ liệu, chưa đánh giá, bảo trì và lỗi. Không bịa điểm tổng hợp.
5. Incident. Hiển thị giá trị thực, kỳ vọng, ngưỡng, thời điểm, nguyên nhân giả định, upstream/downstream và báo cáo bị ảnh hưởng. Tiếp nhận, giao, duyệt, đo lại, đóng thủ công và audit. Tách trạng thái sự cố, phê duyệt, giao việc, thông báo, phục hồi và đồng bộ. Chặn thao tác lặp và cập nhật xung đột.
6. AI Advisor ngay tại sự cố. Dùng bằng chứng tổng hợp có ID, tách dữ kiện, giả thuyết, phần thiếu, bước kiểm tra, rủi ro, phương án và rollback. Gắn nhãn trợ lý cục bộ. Có fallback, phản hồi và lịch sử. Luồng nháp, đề xuất, chờ duyệt, duyệt hoặc từ chối, mô phỏng, xác minh, hủy. Chỉ dry-run. Không tự đóng, tự duyệt trái quyền hoặc gửi PII.
7. Monitor và quản trị. Dùng 32 mẫu trong 16 nhóm DQ. Wizard sáu bước chọn asset, mục tiêu, mẫu, tham số, kiểm tra thử, xác nhận. Lưu nháp/Shadow, duyệt trước kích hoạt theo quyền. Hỗ trợ phiên bản, so sánh, rollback, ownership, Tier, SLA, maintenance, policy, audit và đồng bộ. Chỉ đọc trường OM quản lý nếu thiếu mapping ghi. Dùng owner thực sự được service phân giải.
8. QA độc lập. Dùng trình duyệt thật nếu có. Kiểm tra API, persistence, phân quyền, keyboard, zoom 125%, sáng/tối, console và network tại 1920x1080, 1440x900, 1366x768, 1280x800, 1024x768. Chụp 18 ảnh giao diện chính và trạng thái lỗi bằng dữ liệu giả. Nếu thiếu công cụ ghi BLOCKED.

## Nghiệm thu

Tối thiểu 5 domain, 50 bảng, 10 pipeline, 10 tài sản báo cáo, 5 dashboard, 12 người dùng, 5 team, 30 sự cố và 90 ngày metric khi phù hợp. Ghi nguồn ENGINE_GENERATED, WORKFLOW_FIXTURE, SIMULATED_EXTERNAL_EVENT, MOCK_DELIVERY hoặc LOCAL_AI_FALLBACK. Dùng dữ liệu tổng hợp. Không tạo cảnh báo thật.

Kiểm tra riêng 30 hành trình và lưu bằng chứng cho từng hành trình.

- J01–05. Việc cá nhân, tiếp nhận P1, batch 126 triệu dòng, thiếu Lào Cai, NULL 7,3%.
- J06–10. Ảnh hưởng nhiều dashboard, giao trong team, chuyển team, hỏi AI, mất AI.
- J11–15. Lập kế hoạch, gửi duyệt, từ chối có lý do, duyệt đúng quyền, đo lại còn lỗi.
- J16–20. Đo lại đạt và đóng, tạo monitor, thiếu metric, Manager chỉ đọc, Admin tra audit.
- J21–25. Chặn truy cập ngoài phạm vi, đổi danh tính sạch cache, hai người cùng sửa, refresh, restart còn dữ liệu.
- J26–30. Thiếu bằng chứng, thông báo chưa xác nhận, thiếu owner, Shadow không gửi, downstream còn lỗi sau phục hồi nguồn.

Đo thao tác thực tế. Tìm và tiếp nhận P1, xem bằng chứng hoặc downstream trong tối đa hai thao tác cho từng việc. Mở AI từ sự cố trong một thao tác. Trở lại danh sách giữ bộ lọc.

## Bàn giao

Tạo launcher Windows BAT và PowerShell cùng shell cho Linux, hướng dẫn khởi động, dừng, health check, reset có xác nhận và demo 5 phút. Viết tài liệu docs/SPM05_*.md theo từng vai trò, tích hợp OM, QA, usability và quyết định release. Chạy lại 274 test nền với -W default theo CI và các test mới, công bố phiên bản, số pass/fail/error/skip/warning, runtime, giới hạn và ảnh. Không nới assertion. Không commit DB, secret, phiên đăng nhập hoặc log cá nhân. Kiểm tra diff, commit theo nhóm, push nhánh đích, xác minh HEAD remote và báo REVIEW. Không tự chạy SP-06.
