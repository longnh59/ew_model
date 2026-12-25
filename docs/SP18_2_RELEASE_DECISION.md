# SP-18.2 — Quyết định Phát hành (Release Decision)

- **Nhánh:** `fix/sp18-1-execution-correctness`
- **Base SHA:** `dfbc8792b6bae86ab3ebf138ee544017326632e7`
- **Trạng thái hiện tại:** **CHỜ CHIEF ARCHITECT THẨM ĐỊNH ĐỘC LẬP — KHÔNG MERGE `main`**

## Checklist điều kiện nghiệm thu

| Điều kiện | Trạng thái | Ghi chú |
|---|---|---|
| Không tạo nhánh mới, không merge `main`, không force push | **PASS** | Thực hiện trực tiếp trên `fix/sp18-1-execution-correctness` |
| Không sửa thuật toán `dq_ew` detection/ML, không nới/skip test | **PASS** | Chỉ sửa điều phối thực thi, bằng chứng, UI, PG16 test, Playwright và QA drill |
| F-96..F-98 không hồi quy | **PASS** | `test_sp18_1_execution_correctness` **7/7 PASS** |
| F-99..F-103 có bằng chứng RED → GREEN trước/sau | **PASS** | `test_sp18_2_execution_integrity` **13/13** (chạy kiểm tra cuối cùng trước khi push) |
| Python 3.11 & 3.13 trên GitHub Actions | **PENDING_CI** | Sẽ xác nhận sau khi push |
| PostgreSQL 16 (`sp13-postgres`) trên GitHub Actions | **PENDING_CI** | Đã sửa migration 005, IAM fixture 4 vai, tách Metadata Store vs Live Source |
| Browser/Playwright (`sp13-browser`) trên GitHub Actions | **PENDING_CI** | Đã chuyển sang selector `data-*`, nhãn tiếng Việt, full luồng `0/2 -> 2/2` |
| Không còn báo hoàn tất sai / sai kỳ / giả lập LLM | **PASS** | `412 AI_NOT_CONFIGURED` -> `NOT_CONFIGURED` |

## Tồn đọng thực tế (trung thực)
- Trên máy Windows cục bộ: không cài driver PostgreSQL (`psycopg2`/`psycopg`) và không bật Docker nên PG16 live được xác minh qua **GitHub Actions job `sp13-postgres`**.
- Chưa có API key LLM thương mại cục bộ; hệ thống giữ nguyên chế độ `NOT_CONFIGURED` và không sinh câu trả lời giả.
- Các hạng mục nâng cấp UX từ `live_lab` (`MIG-01..MIG-05`) nằm ngoài phạm vi SP-18.2, theo dõi tại [LIVE_LAB_VS_WORKSPACE_MATRIX.md](LIVE_LAB_VS_WORKSPACE_MATRIX.md).
