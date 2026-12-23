# Kế hoạch áp dụng chính sách vận hành (policy.json)

| Thuộc tính | Nội dung |
|---|---|
| Loại tài liệu | Kế hoạch triển khai kèm prompt giao việc |
| Phiên bản | 0.1 |
| Trạng thái | Dự thảo |
| Ngày | 16/12/2026 |
| Phạm vi | Các khóa trong `dq_ew/policy.json` có trạng thái "Chưa có mã đọc" |

## 1. MỤC ĐÍCH

Tài liệu này liệt kê phần việc còn lại để engine thực thi các khóa chính sách vận hành đã có giá trị nhưng chưa có mã đọc. Mỗi việc (POL-xx) gắn với đầu ra kiểm thử trong `docs/USE_CASE_KIEM_THU_CHUC_NANG.md`, nên người hoặc agent nhận việc kiểm tra được kết quả mà không cần lịch sử trao đổi. Mục 5 là prompt dán nguyên cho agent khác.

## 2. HIỆN TRẠNG

Nguồn giá trị và mô tả từng khóa: `dq_ew/README.md` mục 4.6. Giá trị dùng cho kiểm thử: mục 5.1 của tài liệu use case. Các giá trị nhóm Q-43, Q-44, Q-55, Q-58 là giá trị tự đặt, chờ xác nhận (RN-11).

| Thành phần | Trạng thái |
|---|---|
| Nạp `policy.json` đè lên `defaults.json` | Đã có (`Engine.__init__`) |
| Lưu, kiểm tra hợp lệ, audit, khôi phục, API, UI | Đã có (`cfg_policy`, `set_policy`, `policy_meta.json`, `/api/policy`, tab "Chính sách vận hành") |
| `tier_thresholds`, `tier_force_tier1_flags`, `tier_upstream_of_tier1_max` | Đã áp dụng (`engine.tier`, `config_store.list_tables`) |
| `priority`, `severity_order`, `channels` | Đã áp dụng (`engine._handle`) |
| `ack_sla_minutes`, `resolve_sla_minutes`, `sla_calendar` | Đã áp dụng (`engine.refresh_incident_flags`) |
| POL-01 đến POL-10 (`p1_label_downstream`, `notify_retry`, `notify_schedule`, `notify_content`, `notify_recipients_by_tier`, `escalation`, `source_limits`, `tier_override`, `tier_review`, `tier_rubric`, `tier_downstream_count_min`) | Đã có mã đọc và test `unittest`. Mức hoàn thành từng việc: cột "Trạng thái" mục 3. Các mục "Chưa xác định" (`escalation.to`, `fallback_channel`, `downstream_owner`, danh sách nhận, tài khoản DBA) giữ `null` |

## 3. DANH SÁCH VIỆC

Mỗi POL-xx là một PR riêng (G-01). Cột "Đạt khi" dẫn chiếu đầu ra use case. Cột "Trạng thái": Xong (đạt mọi đầu ra ở cột "Đạt khi"), Một phần (còn đầu ra chưa đạt, nêu lý do).

| ID | Khóa | Việc cần làm | Điểm mã bắt đầu | Đạt khi | Phụ thuộc | Trạng thái |
|---|---|---|---|---|---|---|
| POL-01 | `p1_label_downstream`, `channels.P1` | Đổi hành vi P1 từ chặn sang gắn nhãn "chưa đủ dữ liệu" cho bảng và báo cáo phía sau theo lineage; gỡ nhãn khi sự cố P1 đóng. Đổi loại kênh `block_downstream` trong `cfg_channels` cho khớp | `datamind_deploy/notifiers.check_table_blocked`, `live_lab/web_app.py` (dòng xử lý P1 gốc), `config_store.VALID_CHANNEL_TYPES` | UC-43.O1–O4, SM-05.T5 | Q-57 đã chốt; RN-10 | Xong |
| POL-02 | `notify_retry` | Bản ghi gửi thất bại được gửi lại ở chu kỳ sau, tối đa `max_attempts` lần; lưu số lần thử và lỗi; dừng ở trạng thái thất bại sau lần cuối | `live_lab/scheduler.dispatch_outbox`, bảng `notification` | UC-42.O6 | BUG-06; kênh dự phòng Q-58.7 chưa xác định, bỏ qua khi `fallback_channel` là `null` | Một phần: chưa có kênh dự phòng (Q-58.7) |
| POL-03 | `notify_schedule` | Gom thông báo P3 thành bản tin gửi lúc `daily_digest_at`; gom Tier 4 thành báo cáo tuần lúc `weekly_report_at` | `live_lab/scheduler.run_scheduled_digests` (gọi từ `run_k03`), `notifiers.send_email_digest` | UC-42.O5 | Danh sách nhận Q-58.4 chưa xác định | Một phần: gửi qua chu kỳ K-03 mỗi giờ, trễ tối đa một chu kỳ; danh sách nhận chờ Q-58.4; báo cáo tuần mới ghi tệp nội bộ |
| POL-04 | `notify_content` | Kiểm tra nội dung thông báo trước khi gửi: chỉ tên bảng, tên cột, mã chỉ số, giá trị tổng hợp; từ chối hoặc lược bỏ trường khác | `engine._handle` (chuỗi `message`), `notifiers.py` | UC-42.O7 | R-25 | Xong |
| POL-05 | `notify_recipients_by_tier` | Định tuyến người nhận theo Tier. Làm trước phần chủ sở hữu (`owner` trong danh mục bảng); phần `downstream_owner` chờ Q-58.5 | `scheduler.dispatch_outbox`, `cfg_channels.owner_pattern` | UC-42.O2 | Q-58.5 | Một phần: `downstream_owner` chờ Q-58.5 |
| POL-06 | `escalation` | Sự cố mang cờ quá hạn quá `after_overdue_minutes` thì đánh dấu đã chuyển cấp và ghi lịch sử. Khi `to` là `null`: chỉ đánh dấu, không gửi | `engine.refresh_incident_flags`, bảng `incident` | UC-55.O2, SM-04.T9 | Người nhận Q-44.6 chưa xác định | Xong; `to` là `null` nên chỉ đánh dấu (Q-44.6) |
| POL-07 | `source_limits` | Áp giới hạn cho truy vấn đo theo nguồn (khóa `default` khi nguồn chưa khai báo riêng): thời gian chạy tối đa theo cơ chế của từng dialect; số truy vấn đồng thời; chạy theo thứ tự Tier; bỏ Tier 4 khi thiếu tài nguyên; vượt giới hạn thì bỏ kỳ và ghi lỗi thu thập | `dq_ew/db_adapters.py` (theo dialect), `dq_ew/collect_s2.py`, `live_lab/collect_local.py` | UC-17.O3–O5 | Q-55.1, Q-55.2, Q-55.4 chưa xác định; dialect SingleStore dùng cú pháp của SingleStore | Một phần: UC-17.O1 chờ Q-55.2, Q-55.4; thời gian chờ SingleStore mới đặt phía client, chưa kiểm chứng trên nguồn thật; trạng thái thiếu tài nguyên đặt tay qua biến môi trường `DQ_RESOURCE_CONSTRAINED`; luồng thu SQLite của lab (`collect_local.collect_all_for_day`) chưa áp giới hạn, `collect_local.collect_tables_with_limits` mới chỉ được test gọi |
| POL-08 | `tier_override` | Khi đặt `tier_override` mà `requires_reason` là `true`: bắt buộc trường lý do, thiếu thì trả 400; lưu lý do kèm người và thời điểm | `config_store.upsert_table`, `cfg_tables` (thêm cột lý do), UI tab "Bảng & Tier" | UC-03.O3 | Người được ghi đè Q-43.5 chưa xác định | Xong |
| POL-09 | `tier_review` | Đánh dấu bảng đến hạn đánh giá lại Tier sau `interval_days` kể từ lần xác nhận; đánh dấu ngay khi lineage thay đổi | `config_store.list_tables`, `cfg_tables` | SM-06.T4 | Thời điểm xác nhận Tier (UC-03.O1): trường `tier_confirmed_at`, ghi bởi `config_store.confirm_tier` | Xong |
| POL-10 | `tier_rubric`, `tier_downstream_count_min` | Tự tính điểm tiêu chí "số bảng phía sau" từ lineage theo mốc số `tier_downstream_count_min`; 4 tiêu chí còn lại giữ chấm tay và hiển thị thang làm hướng dẫn trên UI | `engine.downstream`, `engine.score_downstream_count`, `config_store.list_tables`, UI tab "Bảng & Tier" | UC-01.O3 | Q-43.2 | Xong; mốc số bảng ở khóa `tier_downstream_count_min` (DEC-37); cách kết hợp với điểm chấm tay chờ Q-43.2 |

Thứ tự đề xuất: POL-01, POL-02, POL-06, POL-07, POL-08, sau đó các việc còn lại. POL-01 và POL-02 sửa hành vi đang khác quyết định đã chốt (Q-57) hoặc lỗi đã biết (BUG-06).

## 4. QUY TẮC KHI THỰC HIỆN

- Tuân theo `AGENTS.md`, nhất là:
  - R-01: `dq_ew/` và `live_lab/` chỉ dùng thư viện chuẩn;
  - R-04, R-05: SQL truyền giá trị qua tham số, định danh phải quote;
  - R-15: endpoint ghi mới khai báo trong dict `post_routes` của `web_app.do_POST`;
  - R-22: không nuốt lỗi;
  - R-25: không đưa PII thô vào thông báo hoặc log;
  - R-28 đến R-30: kiểm tra hợp lệ và audit.
- Giá trị đọc từ `self.d[...]` trong engine hoặc `ConfigStore.get_policy()`. Không viết lại số trong mã.
- Khi một khóa đã có mã đọc:
  - sửa `applied_in` của khóa đó trong `live_lab/config/policy_meta.json`;
  - sửa cột "Áp dụng" trong `dq_ew/README.md` mục 4.6;
  - sửa cột "Thành phần mã" ở Phụ lục A của tài liệu use case.
- Không tự điền các mục "Chưa xác định": người nhận chuyển cấp, kênh dự phòng, tài khoản DBA, danh sách nhận, danh sách trực.
- Mỗi việc để lại ít nhất một test `unittest` tái hiện đầu ra use case. Chạy đủ 3 nhóm test T-04 và gọi agent `dq-ew-reviewer` trước khi mở PR.

## 5. PROMPT GIAO VIỆC

Dán nguyên phần dưới đây, thay `POL-xx` bằng mã việc.

---

Repo `longnh59/ew_model` là engine cảnh báo sớm chất lượng dữ liệu (dq_ew). Nhiệm vụ của bạn là thực hiện việc **POL-xx** trong `docs/KE_HOACH_AP_DUNG_CHINH_SACH_VAN_HANH.md`.

Đọc trước khi làm, theo thứ tự:
1. `AGENTS.md`: quy tắc bắt buộc cho mọi thay đổi.
2. `docs/KE_HOACH_AP_DUNG_CHINH_SACH_VAN_HANH.md`: mục 2, 3 (dòng POL-xx) và 4.
3. `dq_ew/README.md` mục 4.6: ý nghĩa và giá trị các khóa trong `dq_ew/policy.json`.
4. `docs/USE_CASE_KIEM_THU_CHUC_NANG.md`: các đầu ra ghi ở cột "Đạt khi" của POL-xx, mục 5.1 (giá trị kiểm thử) và Phụ lục A.
5. Mã ở cột "Điểm mã bắt đầu". Grep mọi nơi gọi hàm trước khi sửa.

Yêu cầu:
- Chỉ làm POL-xx. Ghi lại vấn đề khác phát hiện được, không sửa.
- Không tự đặt ngưỡng, thời hạn hay chủ thể mới. Giá trị lấy từ `policy.json`. Mục "Chưa xác định" giữ nguyên và xử lý như giá trị `null`.
- Thêm test `unittest` vào file test sẵn có của module, tái hiện từng đầu ra use case của POL-xx.
- Cập nhật `policy_meta.json` (`applied_in`), `dq_ew/README.md` mục 4.6 và Phụ lục A của tài liệu use case.
- Chạy 3 nhóm test theo T-04 của `AGENTS.md`, gọi agent `dq-ew-reviewer`, rồi mở PR nháp. Tiêu đề PR nêu POL-xx và mã use case.

Kết quả bàn giao:
- PR nháp;
- danh sách đầu ra use case đạt hoặc chưa đạt, kèm tên test;
- các điểm còn phụ thuộc Q-xx.

---
