# SP-18.3 — Quyết định Phát hành (Release Decision — Hotfix F-106/F-107)

- **Nhánh:** `fix/sp18-1-execution-correctness`
- **Base SHA SP-18.3:** `43fbcb37f50afb8f3c83a93f9a48da813e5b127a`
- **Code SHA đã xác minh CI 4/4 GREEN:** `417dc6a0dd70a6bbd077268264209b0c7fe73ddb` ([Run 52208431530](https://github.com/longnh59/ew_model/actions/runs/52208431530))
- **Trạng thái hiện tại:** **SẴN SÀNG TRÌNH CHIEF ARCHITECT QUYẾT ĐỊNH MERGE — KHÔNG TỰ MERGE `main`**

## Checklist nghiệm thu SP-18.3 (sau Hotfix F-106 & F-107)

| Hạng mục | Trạng thái | Ghi chú |
|---|---|---|
| Không tạo nhánh mới, không merge `main`, không force push | **PASS** | Giữ nguyên `fix/sp18-1-execution-correctness` |
| Không mở rộng chức năng Agent, không sửa thuật toán `dq_ew` detection/ML | **PASS** | Chỉ sửa cô lập `external_job_id` (F-106) & cấu hình CI (F-107) |
| F-96..F-105 không hồi quy | **PASS** | `datamind_deploy` **232/232 OK** (`-W default`) |
| F-106 (8 ca + HTTP/restart + PG16) RED → GREEN | **PASS** | RED `failures=8` (gồm HTTP trả sai `200 COMPLETED 2/2`) → GREEN **22/22 OK** + `sp13-postgres` **success** |
| F-107 (CI chạy thiếu `test_sp18_3_execution_integrity`: 403 thực tế thay vì 416) | **PASS** | Chuyển sang `unittest discover`, thêm guard `test_f107`, đọc trực tiếp annotation CI: **`425/425`** ở cả Python 3.11 & 3.13 |
| GitHub Actions 4/4 jobs | **PASS** | [Run 52208431530](https://github.com/longnh59/ew_model/actions/runs/52208431530): `test (3.11)`, `test (3.13)`, `sp13-postgres`, `sp13-browser` đều **success** |
| Kế hoạch SP-19 (chỉ tài liệu, chưa viết code) | **PASS** | [SP19_OPENMETADATA_DEV_EXECUTION_PLAN.md](SP19_OPENMETADATA_DEV_EXECUTION_PLAN.md) (14 mục đầy đủ) |
| Không giả lập LLM, không gọi OpenMetadata thật | **PASS** | Giữ `412 AI_NOT_CONFIGURED` |

## Đính chính báo cáo trước & Tồn đọng thực tế
- **Đính chính F-107:** Ở báo cáo `8dceb59`, do `ci.yml` thiếu `test_sp18_3_execution_integrity`, số test CI thực tế chỉ là **403** (không phải 416). Từ `cc68912`/`417dc6a` trở đi, CI tự động discover và báo cáo thực tế **425** test (`dq_ew=82`, `live_lab=63`, `datamind_deploy=232`, `benchmarks=48`).
- **Môi trường cục bộ Windows:** Chưa cài `psycopg`/`psycopg2` và Docker (PG16 thật được kiểm chứng qua `sp13-postgres` trên CI). Checkout LF→CRLF làm lệch SHA-256 ở `benchmarks/enterprise_dq_v1/scenario_generator.py` cục bộ (Linux CI PASS 48/48).
- **SP-19:** Đang chờ Chief Architect / quản trị viên phê duyệt kế hoạch và cung cấp checklist kết nối OpenMetadata DEV trước khi triển khai code.
