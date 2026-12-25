# SP-18.2 — Quyết định Phát hành (Release Decision)

- **Nhánh:** `fix/sp18-1-execution-correctness`
- **Base SHA:** `dfbc8792b6bae86ab3ebf138ee544017326632e7`
- **Code HEAD SHA đã xác minh 4/4 CI GREEN:** `22bf5ae11ff427012a200c50f28fc2c73bb6ae87`
- **GitHub Actions Run:** [Run 51760149778 — SUCCESS (4/4 jobs)](https://github.com/longnh59/ew_model/actions/runs/51760149778)
- **Trạng thái hiện tại:** **SẴN SÀNG TRÌNH CHIEF ARCHITECT THẨM ĐỊNH ĐỘC LẬP — KHÔNG MERGE `main`**

## Checklist điều kiện nghiệm thu

| Điều kiện | Trạng thái | Ghi chú |
|---|---|---|
| Không tạo nhánh mới, không merge `main`, không force push | **PASS** | Thực hiện trực tiếp trên `fix/sp18-1-execution-correctness` |
| Không sửa thuật toán `dq_ew` detection/ML, không nới/skip test | **PASS** | Chỉ sửa điều phối thực thi, bằng chứng, UI, PG16/psycopg3 test, Playwright và QA drill |
| F-96..F-98 không hồi quy | **PASS** | `test_sp18_1_execution_correctness` **7/7 PASS** |
| F-99..F-103 có bằng chứng RED → GREEN trước/sau | **PASS** | `test_sp18_2_execution_integrity` **14/14 PASS** |
| Python 3.11 & 3.13 trên GitHub Actions | **PASS** | [Run 51760149778](https://github.com/longnh59/ew_model/actions/runs/51760149778): `test (3.11)` **SUCCESS**, `test (3.13)` **SUCCESS** |
| PostgreSQL 16 (`sp13-postgres`) trên GitHub Actions | **PASS** | [Run 51760149778](https://github.com/longnh59/ew_model/actions/runs/51760149778): `sp13-postgres` **SUCCESS** (77s — cả host `psycopg2` lẫn Docker `psycopg3` + Compose stack) |
| Browser/Playwright (`sp13-browser`) trên GitHub Actions | **PASS** | [Run 51760149778](https://github.com/longnh59/ew_model/actions/runs/51760149778): `sp13-browser` **SUCCESS** (22s) |
| Không còn báo hoàn tất sai / sai kỳ / giả lập LLM | **PASS** | `412 AI_NOT_CONFIGURED` -> `NOT_CONFIGURED`; `sp18_2_resumed_e2e.png` xác nhận run `FAILED` thật |

## Tồn đọng thực tế (trung thực)
- Trên máy Windows cục bộ: không cài driver PostgreSQL (`psycopg2`/`psycopg`) và không bật Docker nên PG16 live được xác minh qua **GitHub Actions job `sp13-postgres`** (**SUCCESS** trên Run `51760149778`).
- Trên máy Windows cục bộ: Git checkout chuyển LF→CRLF làm `test_02_holdout_manifest_disjoint_seeds_and_sha256_integrity` lệch hash cục bộ (SHA-256 LF khớp hoàn toàn `holdout_manifest.json`; **PASS 48/48 trên Linux CI**).
- Chưa có API key LLM thương mại cục bộ; hệ thống giữ nguyên chế độ `NOT_CONFIGURED` và không sinh câu trả lời giả.
- Các hạng mục nâng cấp UX từ `live_lab` (`MIG-01..MIG-05`) nằm ngoài phạm vi SP-18.2, theo dõi tại [LIVE_LAB_VS_WORKSPACE_MATRIX.md](LIVE_LAB_VS_WORKSPACE_MATRIX.md).
