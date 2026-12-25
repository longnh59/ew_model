# SP-18.3 — Quyết định Phát hành (Release Decision)

- **Nhánh:** `fix/sp18-1-execution-correctness`
- **Base SHA:** `43fbcb37f50afb8f3c83a93f9a48da813e5b127a`
- **Trạng thái hiện tại:** **CHỜ XÁC NHẬN CI 4/4 GREEN & CHIEF ARCHITECT THẨM ĐỊNH — KHÔNG MERGE `main`**

## Checklist nghiệm thu SP-18.3

| Hạng mục | Trạng thái | Ghi chú |
|---|---|---|
| Không tạo nhánh mới, không merge `main`, không force push | **PASS** | Giữ nguyên `fix/sp18-1-execution-correctness` |
| Không sửa thuật toán `dq_ew` detection/ML, không skip/nới assertion | **PASS** | Chỉ siết chặt kiểm thử & sửa lỗi F-104/F-105 |
| F-96..F-103 không hồi quy | **PASS** | `SP-18.1` **7/7**, `SP-18.2` **14/14**, `SP-18` **4/4** |
| F-104 (10 ca bắt buộc) & F-105 (HTTP + concurrent + RBAC) RED → GREEN | **PASS** | RED `failures=4, errors=8` → GREEN **13/13** |
| Python 3.11 & 3.13 trên GitHub Actions | **PENDING_CI** | Sẽ cập nhật sau khi push |
| PostgreSQL 16 (`sp13-postgres`) gồm F-104/F-105 & assert nghiêm ngặt | **PENDING_CI** | Sẽ cập nhật sau khi push |
| Browser/Playwright (`sp13-browser`) tách Flow 1 (`FAILED`) & Flow 2 (`COMPLETED -> VERIFIED`) | **PENDING_CI** | Sẽ cập nhật sau khi push |
| Không giả lập LLM, không triển khai OpenMetadata | **PASS** | Giữ `412 AI_NOT_CONFIGURED` |

## Tồn đọng thực tế (trung thực)
- Máy Windows cục bộ chưa cài driver PostgreSQL (`psycopg`/`psycopg2`) và chưa bật Docker; PG16 live được xác minh qua job `sp13-postgres` trên GitHub Actions.
- Checkout Git trên Windows đổi LF→CRLF ở `benchmarks/enterprise_dq_v1/scenario_generator.py` làm lệch SHA-256 cục bộ (bản LF khớp hoàn toàn manifest và PASS 48/48 trên Linux CI).
- Chưa có API key LLM thương mại cục bộ; giữ chế độ `NOT_CONFIGURED` trung thực.
