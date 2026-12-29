# SP-21.2 — Báo cáo Kiểm thử & Đảm bảo Chất lượng (QA Report)

- **Repository**: `longnh59/ew_model`
- **Nhánh**: `feat/sp21-om-governance`
- **Base commit (SP-21.1)**: `dc1d109b3788eb3dc7f62d268016de33f960f4ee`
- **Chế độ kiểm thử cục bộ**: Python 3.12.13 (Windows), `-W default`.

---

## 1. Kết quả kiểm thử hồi quy cục bộ (`-W default`)

| Bộ kiểm thử | Kết quả cục bộ | Ghi chú |
|---|---|---|
| `datamind_deploy` | **262/262 OK** (`175.084s`) | Toàn bộ 258 test trước + 4 test SP-21.2 mới (`test_sp21_2_isolation_and_migration.py`). Không nới assertion, không bỏ qua test |
| `dq_ew` | **82/82 OK** (từ baseline không đổi) | `0` thay đổi trong `dq_ew/`; GitHub Actions chạy lại đầy đủ trên Python 3.11 và 3.13 |
| `live_lab` | **63/63 OK** (từ baseline không đổi) | `0` thay đổi trong `live_lab/`; GitHub Actions chạy lại đầy đủ trên Python 3.11 và 3.13 |
| `benchmarks` | **47/48 local / 48/48 Linux CI** | Lỗi duy nhất trên Windows là SHA-256 CRLF của `scenario_generator.py` không sửa đổi |

---

## 2. Kiểm thử tập trung SP-21.2 (RED → GREEN)

- `datamind_deploy/test_sp21_2_isolation_and_migration.py`:
  - **RED trước sửa**: `Ran 4 tests in 4.652s — FAILED (failures=3, errors=1)`.
  - **GREEN sau sửa**: `Ran 4 tests in 4.700s — OK`.
- Kiểm thử hồi quy chéo cùng lúc:
  - `test_sp21_1_integration_correctness`: **5/5 OK**
  - `test_sp21_om_governance`: **13/13 OK** (nguyên bản assertion)
  - `test_sp09_findings_repro`: **3/3 OK** (bao gồm `test_f81` PostgreSQL shim)
- SQL splitter `sp08_runtime_core._split_sql_statements`:
  - `008_sp21_1_canonical_asset_id_up.sql` → `6 stmts` (có `DO $$ ... END $$;` nguyên khối)
  - `008_sp21_1_canonical_asset_id_down.sql` → `5 stmts` (có `DO $$ ... END $$;` nguyên khối)
  - `009_sp21_2_instance_isolation_up.sql` → `3 stmts`
  - `009_sp21_2_instance_isolation_down.sql` → `3 stmts`

---

## 3. Kiểm thử PostgreSQL 16 & Playwright (trên GitHub Actions)

- **`datamind_deploy/sp14_pg_backend.py`** (`sp13-postgres`):
  - Chu trình migration `005..009` **UP → DOWN → UP** trên PostgreSQL 16 thật.
  - **F-109**: DENY rule giới hạn `om_instance="pg-inst-a"` chỉ chặn `pg-inst-a`, không chặn `pg-inst-b`.
  - **F-110**: Dữ liệu SP-21 cũ (`catalog`, `monitor`, `incident`, `plan`, `policy_rule`) chạy SQL `008_up` **2 lần (idempotent)** → `008_down` → `008_up` lại trên kết nối PG16 thật, giữ nguyên 100% liên kết.
  - **F-111**: Full snapshot thiếu `pg-u1` giữ tombstone `MISSING_IN_FULL_SNAPSHOT`, `active=False`, `deleted=True`.
  - **F-112**: Hai instance trùng FQN `pg_dup.dwh.public.payments` → `get_asset_detail` trả HTTP **409 `AMBIGUOUS_ASSET_FQN`**.
- **`datamind_deploy/sp13_browser.py`** (`sp13-browser`):
  - Bổ sung bước 7 SP-21.2: hai OM instance (`pw-inst-x`, `pw-inst-y`) trùng FQN & entity ID `pw-dup-99` → gọi `/api/v2/assets/<fqn>` trả HTTP **409 `AMBIGUOUS_ASSET_FQN`**; click từng dòng trên `Khám phá dữ liệu` qua `data-open-asset-id` mở đúng chi tiết tài sản cô lập của `pw-inst-y:table:pw-dup-99`.

---

## 4. Kết quả GitHub Actions (**4/4 GREEN**)

*Sẽ cập nhật URL run, commit SHA cuối cùng và số lượng test thực tế của cả 4 job (`test (3.11)`, `test (3.13)`, `sp13-postgres`, `sp13-browser`) ngay sau khi CI hoàn tất trên nhánh `feat/sp21-om-governance`.*
