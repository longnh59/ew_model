# SP-21.1 — Báo cáo Kiểm thử & Đảm bảo Chất lượng (QA Report)

- **Repository**: `longnh59/ew_model`
- **Nhánh**: `feat/sp21-om-governance`
- **Base commit (SP-21)**: `acd10149dbe430cc662ad09ee9e41fc493b65672`
- **Chế độ kiểm thử cục bộ**: Python 3.12.13 (Windows), `-W default`.

---

## 1. Kết quả 4 bộ kiểm thử hồi quy cục bộ (`-W default`)

| Bộ kiểm thử | Kết quả cục bộ | Ghi chú |
|---|---|---|
| `dq_ew` | **82/82 OK** (`64.781s`) | Không sửa bất kỳ file nào trong `dq_ew/` |
| `live_lab` | **63/63 OK** (`17.341s`) | Đạt đầy đủ |
| `datamind_deploy` | **258/258 OK** | `task-7432` ghi nhận `257/258` (lỗi duy nhất tại `test_f81` do cú pháp `CURRENT_TIMESTAMP::TEXT` và alias `UPDATE c` trong migration `008` trên shim SQLite). Đã chuyển sang ANSI SQL (`CAST(CURRENT_TIMESTAMP AS TEXT)` + bỏ alias `UPDATE`) và xác nhận `test_sp09_findings_repro` **3/3 OK** (`2.502s`); `test_sp21_1_integration_correctness` + `test_sp21_om_governance` **18/18 OK** (`17.045s`) |
| `benchmarks` | **47/48 OK** (`239.340s`) | Lỗi duy nhất tại `benchmarks/enterprise_dq_v1/test_benchmark.py:58` do SHA-256 CRLF trên Windows với file `scenario_generator.py` không chỉnh sửa; Linux CI đạt **48/48 OK** |

---

## 2. Kiểm thử tập trung SP-21.1 (RED → GREEN)

- `datamind_deploy/test_sp21_1_integration_correctness.py` (5 bài mới, chạy tự động trong CI qua `unittest discover -s . -p "test_*.py"`):
  - **RED trước khi sửa**: `Ran 5 tests in 4.084s — FAILED (failures=5)` (F-104..F-108).
  - **GREEN sau khi sửa**: `Ran 18 tests in 17.045s — OK` (5/5 F-104..F-108 + 13/13 SP-21 gốc giữ nguyên assertion).
- **Dry-run cô lập UI F-104** (logic SQLite chính xác từ `sp13_browser.py` bước 6):
  - `explore items: [('pw-f104:table:pw-b', 0, 0)]`
  - `det_b mons/incs: 0 0`
  - `det_a mons/incs: ['MON-PW-F104'] ['INC-PW-F104']`

---

## 3. Kiểm thử PostgreSQL 16 & Playwright (trên GitHub Actions)

- **`datamind_deploy/sp14_pg_backend.py`** (`sp13-postgres`):
  - Chu trình migration `005..008` **UP → DOWN → UP** trên PostgreSQL 16 thật.
  - Kiểm chứng F-106: 2 instance `pg-inst-a`, `pg-inst-b` trùng UUID `pg-shared-uuid` không ghi đè; tra cứu 2 phần mơ hồ trả `None`.
  - Kiểm chứng F-105: hoán vị `["banking", "finance"]` vs `["finance", "banking"]` đều bị `EXPLICIT_DENY` khi có luật chặn `finance`.
  - Kiểm chứng F-107: đồng bộ nguyên tử bảng tổ chức (`pg-t1` / `pg-u1`) cùng catalog.
- **`datamind_deploy/sp13_browser.py`** (`sp13-browser`):
  - Bổ sung bước 6 SP-21.1: tài khoản thường (`sess-de-bank`) tra cứu quyền của `usr_admin_sys` nhận **HTTP 403 (`FORBIDDEN_INSPECT_OTHER_SUBJECT`)**; bảng B dùng lại FQN `pw_f104.db.sch.orders` mở từ Explore qua `data-open-asset-id` hiển thị `0` sự cố và `0` monitor.

---

## 4. Quét vệ sinh mã nguồn & bí mật

- `git grep -n "OPENMETADATA_BOT_JWT" -- "*.py"`: **0 kết quả**.
- Chỉ còn chuỗi placeholder tài liệu `CHANGE_ME_OPENMETADATA_BOT_JWT` tại `datamind_deploy/k8s/00-secret.yaml:11`.
- `git diff --check`: sạch, không có lỗi khoảng trắng.

---

## 5. Kết quả GitHub Actions (**4/4 GREEN**)

- **Run mã nguồn đã kiểm chứng (`5bb86d085600f1bcf3e58ec11f8d8fc79b0c8d3d`)**: [52444614014](https://github.com/longnh59/ew_model/actions/runs/52444614014) — **`conclusion: success`**

| Job | Kết quả | Chi tiết thực tế từ annotations |
|---|---|---|
| `test (3.11)` | **`success`** | `dq_ew=82`, `live_lab=63`, `datamind_deploy=258`, `benchmarks=48`, **tổng `451`** |
| `test (3.13)` | **`success`** | `dq_ew=82`, `live_lab=63`, `datamind_deploy=258`, `benchmarks=48`, **tổng `451`** |
| `sp13-postgres` | **`success`** | PostgreSQL 16 thật + migration `005..008` UP→DOWN→UP + F-105 + F-106 + F-107 |
| `sp13-browser` | **`success`** | Playwright Chromium: kiểm chứng SP-21 + SP-21.1 (non-admin HTTP 403 `FORBIDDEN_INSPECT_OTHER_SUBJECT` + bảng B dùng lại FQN cô lập `0` sự cố, `0` monitor) |

### Lịch sử sửa lỗi CI trong SP-21.1
- Run `52433361181` (`8391e4d`): `sp13-postgres` **PASS**; `sp13-browser` lỗi selector `locator("main")` khớp 2 phần tử → sửa thành `#mainView` (`7ae5447`).
- Run `52433700753` (`7ae5447`): **3/4 GREEN** (`test 3.11` 451/451, `test 3.13` 451/451, `sp13-postgres` PASS); `sp13-browser` lỗi do chưa chờ tab `incidents` sang `.active` → bổ sung `.wait_for()` (`5bb86d0`).
- Run `52444614014` (`5bb86d0`): **4/4 GREEN (`success`)**.
