# Hướng dẫn chung cho mã nguồn dq_ew

Tệp này áp dụng cho mọi người và mọi agent (Claude Code, Codex, ...) khi sửa repo. Mọi thay đổi phải tuân theo. Một quy tắc chỉ được ngoại lệ khi PR nêu rõ lý do.

## 1. Bản đồ repo

| Thư mục | Vai trò | Chạy ở production |
|---|---|---|
| `dq_ew/` | Lõi engine: thu metric, phát hiện (`detect.py`), sự cố, ML, adapter CSDL (`db_adapters.py`) | Có |
| `live_lab/` | Web UI/API (`web_app.py`, `ui_template.html`), kho cấu hình (`config_store.py`), scheduler, AI Ops | Có |
| `live_lab/warehouse_etl.py`, `domains.py` (backfill), chế độ `advance`/`fault` | Sinh dữ liệu giả lập | **Không**, chỉ dùng cho lab |
| `datamind_deploy/` | Adapter hạ tầng (OpenMetadata, PostgreSQL, thông báo), DAG Airflow, manifest K8s | Có |
| `docs/` | Kế hoạch, đặc tả, review. Mã định danh (ID) dùng xuyên suốt: DEC-, CON-, SP-, IAM-, BUG-, SIM-, Q- | — |

Tài liệu nguồn của các quyết định:
- `docs/DAC_TA_DAU_VAO_THU_METRIC.md`: đặc tả đầu vào, DEC-SPEC-01/02;
- `docs/KE_HOACH_KET_NOI_DATAMIND.md`: kết nối hạ tầng (CON-);
- `docs/KE_HOACH_DINH_DANH_PHAN_QUYEN.md`: định danh và phân quyền (IAM-);
- `docs/REVIEW_UI_VA_CODE.md`: các lỗi đã biết (BUG-) và việc đơn giản hóa (SIM-).

## 2. Cách viết mã: làm ít nhất mà đúng

Trước khi viết, đi lần lượt các bậc sau và dừng ở bậc đầu tiên đáp ứng được:
1. Việc này có cần làm không? Nhu cầu chỉ là phỏng đoán thì bỏ qua và ghi một dòng lý do.
2. Repo đã có sẵn chưa? Xem mục 4 trước khi viết hàm mới.
3. Thư viện chuẩn Python có làm được không?
4. Tính năng sẵn có của nền tảng (SQL, HTML/CSS) có làm được không?
5. Dependency đã cài có làm được không?
6. Chỉ khi các bậc trên không đáp ứng: viết lượng mã tối thiểu chạy đúng.

Nguyên tắc:
- Không tạo abstraction khi chưa có ít nhất hai nơi dùng thật.
- Không dựng sẵn khung "để sau dùng".
- Ưu tiên xóa hơn thêm; diff ngắn nhất là tốt nhất.
- Sửa lỗi tại nguyên nhân gốc, ở hàm dùng chung. Trước khi sửa một hàm, grep mọi nơi gọi nó.
- Chỗ đơn giản hóa có giới hạn đã biết thì ghi chú `# ponytail: <giới hạn>, <hướng nâng cấp>`.
- Đọc hiểu luồng thật từ đầu đến cuối trước khi sửa. Không được lười ở bước hiểu vấn đề.

## 3. Quy tắc bắt buộc

### 3.1. Dependency
- R-01. `dq_ew/` và `live_lab/` chỉ dùng thư viện chuẩn Python 3.11+.
- R-02. Driver bên ngoài chỉ được import muộn (bên trong hàm), có kiểm tra thiếu driver, và khai báo trong `datamind_deploy/requirements.txt`.
- R-03. Không khai báo dependency mà không có mã nào dùng.

### 3.2. SQL
- R-04. Giá trị luôn truyền qua tham số (`?` hoặc `%s`).
- R-05. Định danh (tên bảng, tên cột) chỉ được chèn vào SQL khi thỏa đồng thời hai điều kiện:
  - đã kiểm tra theo regex `^[A-Za-z_][A-Za-z0-9_]{0,127}$`;
  - đã quote bằng `Adapter.qid()` trong `dq_ew/db_adapters.py`.
- R-06. Không dùng f-string để ghép giá trị do người dùng, API hoặc LLM cung cấp vào SQL.
- R-07. SQL lấy từ LLM hoặc Agent chỉ được chạy khi thỏa cả ba điều kiện (BUG-03):
  - kết nối chỉ đọc (`file:...?mode=ro` kèm `PRAGMA query_only=1`);
  - đọc kết quả bằng `fetchmany(n)`;
  - có giới hạn thời gian chạy.

### 3.3. Web UI
- R-08. Dữ liệu từ server chèn vào HTML phải đi qua `esc()`. `esc()` phải escape đủ 5 ký tự `& < > " '`.
- R-09. Không viết thêm `onclick="fn('${...}')"` mới. Đặt dữ liệu vào thuộc tính `data-*` và gắn sự kiện bằng `addEventListener` hoặc delegation (BUG-01).
- R-10. Không thêm `style="..."` inline mới. Dùng class và token trong `docs/UI_DESIGN_SYSTEM.md`.
- R-11. Nhãn giao diện dùng ngôn ngữ nghiệp vụ. Mã DEC/MET chỉ đặt trong tooltip hoặc cột phụ.
- R-12. Trạng thái không được biểu đạt chỉ bằng màu; phải có thêm ký hiệu hoặc chữ.
- R-13. Hành động có tác dụng phụ (xóa, nạp lại, thực thi) phải có hộp xác nhận.

### 3.4. API, định danh và quyền
- R-14. Không viết mã mới dựa vào header `X-DQ-Actor` để xác định danh tính. Mọi API ghi phải đi qua một điểm kiểm tra quyền chung (IAM-01).
- R-15. Endpoint mới được thêm vào bảng route. Không nối thêm nhánh `if u.path == ...`.
- R-16. Mã lỗi HTTP:
  - lỗi dữ liệu đầu vào (`ValueError`, `KeyError`) trả 400;
  - lỗi hệ thống trả 500 và ghi log.
- R-17. Không dùng giá trị mặc định là định danh cá nhân (ví dụ người được giao sự cố). Thiếu trường bắt buộc thì trả 400.

### 3.5. Đồng thời và tài nguyên
- R-18. Mỗi kết nối SQLite phải được đóng bằng `with closing(...)` hoặc `try/finally`.
- R-19. Không dùng chung một kết nối SQLite giữa các thread khi không có khóa.
- R-20. Mỗi chu kỳ thu và đánh giá (`/api/run`, `scheduler.run_*`) chạy dưới một khóa toàn cục. Khi đang có chu kỳ chạy, request mới nhận 409 (BUG-04).
- R-21. Khi còn dùng SQLite, K8s Deployment chạy `replicas: 1`.

### 3.6. Xử lý lỗi và cảnh báo
- R-22. Không dùng `except Exception: pass`. Khi bắt lỗi, phải ghi lại lỗi (log hoặc trạng thái) hoặc ném tiếp.
- R-23. Trạng thái gửi thông báo phải phản ánh đúng kết quả (`SENT` hoặc `FAILED` kèm lỗi). Bản ghi `FAILED` được gửi lại ở chu kỳ sau (BUG-06).

### 3.7. Dữ liệu, bảo mật và tuân thủ
- R-24. Không commit bí mật. Cấu hình không lưu bí mật dạng rõ; `ConfigStore._reject_credentials` và `reject_plaintext_secrets` phải tiếp tục chặn. Bí mật chỉ được lưu theo một trong hai cách:
  - tên biến môi trường;
  - bản mã AES-256-GCM do kho khóa của `datamind_deploy` tạo, cho mật khẩu kết nối CSDL (DEC-63) và khóa AI cá nhân. API không bao giờ trả lại bản rõ hoặc bản mã.
- R-25. Không gửi PII thô ra LLM, log hoặc thông báo. Băm khóa phân đoạn người dùng bằng `ai_ops.hash_user_segment`.
- R-26. Mã chạy ở production không được gọi bộ sinh dữ liệu giả lập (CON-01). Mã lab chỉ chạy khi bật cờ lab.
- R-27. Đặc tả tài sản dữ liệu:
  - bản gốc nằm ở OpenMetadata (DEC-SPEC-01);
  - engine chỉ giữ bản sao chỉ đọc;
  - engine chỉ ghi ngược lên OpenMetadata sau khi steward bấm áp dụng (DEC-SPEC-02);
  - ngoại lệ DEC-85: kết quả đo ghi thành test case khi quản trị viên chọn OpenMetadata làm kênh thông báo.

### 3.8. Cấu hình và tham số
- R-28. Không tự đặt ngưỡng, KPI hoặc thời hạn. Tham số mới phải:
  - có mục DEC-xx kèm nguồn, ghi "Chờ xác nhận" nếu chưa có căn cứ;
  - có một câu hỏi Q-xx trong tài liệu liên quan;
  - có khoảng hợp lệ được kiểm tra bằng `config_store.validate_default_value` hoặc `validate_monitor_params`.
- R-29. Dùng hằng số có sẵn (ví dụ `engine.CLOSED`, `engine.CLOSE_REASONS`), không lặp lại chuỗi literal.
- R-30. Mọi thay đổi cấu hình qua API phải ghi audit bằng `ConfigStore._audit`.

## 4. Hàm có sẵn, tái sử dụng trước khi viết mới

| Nhu cầu | Dùng |
|---|---|
| Sinh SQL push-down theo dialect, quote định danh | `dq_ew/db_adapters.py`: `build_queries`, `get_adapter(...).qid` |
| Kiểm tra kết nối CSDL | `db_adapters.test_connection` |
| Kiểm tra tham số | `config_store.validate_default_value`, `validate_monitor_params` |
| Ghi audit | `ConfigStore._audit` |
| Băm định danh người dùng | `ai_ops.hash_user_segment` |
| Gửi webhook, email, Kafka | `datamind_deploy/notifiers.py` |
| Chặn bảng có P1 (theo bảng) | `notifiers.check_table_blocked` |
| Trạng thái và lý do đóng sự cố | `engine.CLOSED`, `engine.CLOSE_REASONS` |

## 5. Kiểm thử

- T-01. Logic không tầm thường (có rẽ nhánh, vòng lặp, parser, đường bảo mật) phải để lại **một** test nhỏ chạy được. Thêm vào file test sẵn có của module, dùng `unittest`, không thêm framework.
- T-02. Sửa lỗi thì thêm test tái hiện lỗi đó; test phải fail trước khi sửa và pass sau khi sửa.
- T-03. Không skip, không tắt, không nới test để CI xanh.
- T-04. Trước khi push, chạy đủ 3 nhóm test giống CI:

```bash
cd dq_ew && python -m unittest test_doc test_extensions && cd ..
```

```bash
python -m unittest live_lab.test_flow live_lab.test_config_api live_lab.test_ai_ops live_lab.test_multi_db_domains
```

```bash
cd datamind_deploy && python -m unittest test_datamind && cd ..
```

## 6. Tài liệu và mã định danh

- D-01. Comment và tài liệu viết bằng tiếng Việt. Thuật ngữ kỹ thuật chuẩn giữ nguyên tiếng Anh.
- D-02. Mã định danh phải ổn định: không đổi số và không dùng lại số đã có. Comment trong mã dẫn chiếu theo dạng `# DEC-21: ...` hoặc `# BUG-03: ...`.
- D-03. Khi thay đổi hành vi đã được mô tả trong `docs/`, cập nhật tài liệu đó trong cùng PR.
- D-04. Tài liệu chính thức không chứa con số, thời hạn hay chủ thể không có nguồn. Thiếu thông tin thì ghi "Chưa xác định" và gom vào bảng Q-xx.

## 7. Git và PR

- G-01. Mỗi PR chỉ giải quyết một vấn đề. Tiêu đề và mô tả nêu mã định danh liên quan (BUG-, SIM-, CON-...).
- G-02. Không commit file sinh ra (`*.db`, `runs/`, `outbox/`); `.gitignore` đã khai báo các file này.
- G-03. CI phải xanh trên cả Python 3.11 và 3.13.

## 8. Agent review

`.claude/agents/dq-ew-reviewer.md` kiểm tra một thay đổi theo các quy tắc trong tệp này. Nên gọi agent này trước khi mở PR.
