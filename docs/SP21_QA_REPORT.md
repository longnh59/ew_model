# SP-21 — Báo cáo Kiểm thử & QA (QA Report)

> **Nhánh**: `feat/sp21-om-governance` · **Base**: `feat/sp20-account-ux @ 3bbbe3ea779173319f307f2fb577ae802b008bdb`
> **Lưu ý trung thực**: Toàn bộ kiểm thử SP-21 chạy ngoại tuyến (SQLite, HTTP loopback mô phỏng hợp đồng OpenMetadata `1.5.4`/`2.1.0`, PostgreSQL 16 CI tạm thời và Chromium Playwright CI). **Chưa** kiểm chứng trên OpenMetadata DEV/PROD thật; `Q-26` giữ trạng thái `OPEN_UNDECIDED`.

## 1. Kết quả kiểm thử cục bộ (`-W default`)

| Bộ kiểm thử | Kết quả cục bộ | Ghi chú |
|---|---|---|
| `dq_ew` (`discover`) | **82/82 OK** (`69.079s`) | Giữ nguyên thuật toán phát hiện/ML |
| `live_lab` (6 module CI) | **63/63 OK** (`18.057s`) | Không hồi quy |
| `datamind_deploy` (`discover`) | **251/253 → 253/253 OK** | 2 test kiểm `app_version == "SP-18.3"` đã được giữ nguyên tương thích (`governance_edition: "SP-21"`) và chạy lại **2/2 OK** (`3.212s`) |
| `benchmarks` (8 module CI) | **47/48 cục bộ** (`255.885s`) | 1 kiểm tra SHA-256 trên Windows lệch do CRLF/LF ở tệp không sửa `benchmarks/enterprise_dq_v1/scenario_generator.py`; xác nhận lại trên Linux CI |
| `test_sp21_om_governance` | **13/13 OK** (`11.020s`) | Đạt đầy đủ SP-21.1 + A01–A12 |

## 2. Ma trận nghiệm thu A01–A12

| Mã | Kết quả | Bằng chứng |
|---|---|---|
| SP-21.1 | PASS | Cây 5 cấp, validate cycle/orphan/skip/duplicate, giữ đầy đủ direct + inherited role bindings |
| A01 | PASS | Chặn T1 cho `usr_de_bank` đồng bộ trên `assets`, `data-health`, `my-workspace`, `incidents`, `deeplink`, lineage |
| A02 | PASS | Thành viên 2 nhóm (ALLOW + DENY) -> `DENY` thắng, ẩn metadata ngoài quyền, Admin/tự kiểm tra hợp lệ |
| A03 | PASS | Thu hồi nhóm khi đang mở phiên -> `403` ngay, không trả cache cũ |
| A04 | PASS | 2 bảng trùng tên ở 2 service & đổi FQN 1 bảng -> giữ liên kết theo `asset_id` |
| A05 | PASS | Hợp đồng `om_1_5` vs `om_2_1`, đa miền, `dataProducts`, thiếu miền/owner, full = incremental |
| A06 | PASS | Lỗi trang cuối & cursor lặp -> rollback nguyên tử; snapshot hết hạn -> `POLICY_SNAPSHOT_EXPIRED` |
| A07 | PASS | Chỉ xem metadata bị chặn `403` mọi API ghi (kể cả giả mạo `X-DQ-Actor`), chặn `view_raw_rows` & bot token |
| A08 | PASS | Thu hồi quyền khi đang `WAITING_MANUAL` -> `BLOCKED` kèm audit, bước kế giữ `PENDING` |
| A09 | PASS | Đăng xuất / đổi tài khoản / URL cũ -> `401`/`403`; `production_mode` không bypass & `UNVERIFIED_OM_USER_PERMISSIONS` |
| A10 | PASS | AI tách rõ `412 AI_NOT_CONFIGURED`, `403`, `503 PROVIDER_UNAVAILABLE` (`is_ai_generated: false`) |
| A11 | PASS | `INC-011` thiếu owner (`MISSING_OWNER`), chuyển `oncall_team_id` không mở rộng quyền |
| A12 | PASS | Sao lưu/khôi phục giới hạn SP-20 không nâng quyền, khóa `403` ở production |

## 3. Kiểm chứng giao diện trình duyệt (`:18765`, Chromium)

- **BEFORE** (`3bbbe3ea`): [before_governance_baseline.png](./screenshots/sp21/before_governance_baseline.png) — chưa có tab `Khám phá dữ liệu` và 5 tab OM.
- **AFTER** (SP-21): [after_explore_390.png](./screenshots/sp21/after_explore_390.png) — xác minh thực tế:
  - `#/governance` → **Tổ chức OM**: nạp mẫu hợp đồng, duyệt cả 5 tab (`Cây tổ chức`, `Người dùng`, `Vai trò`, `Chính sách`, `Vì sao có quyền?`).
  - Phát hiện & đã sửa ngay: bổ sung `view_raw_rows` vào danh sách thao tác của `get_governance_org` để kiểm tra `RAW_ROW_ACCESS_FORBIDDEN` trực tiếp trên UI (`view_raw_rows OK`).
  - `#/data_health` → **Khám phá dữ liệu**: cây danh mục, lọc Domain `banking` (`13/65`), chi tiết tài sản 4 tab, quay lại giữ nguyên bộ lọc `banking`.
  - Mobile `390x844`: overflow ngang = **`0px`**; `0` console error, `0` lỗi HTTP 4xx/5xx.
  - Tinh chỉnh CSS `.explore-layout` để cột nút `Chi tiết` gọn gàng hơn ở `1366x768`.

## 4. Kết quả GitHub Actions (4/4 jobs)

- **Code HEAD đã xác minh 4/4 GREEN**: `690ffe9cdf0f7fd688fb2b03b2bfb91d8ce49f45`
- **CI Run**: [52259637005](https://github.com/longnh59/ew_model/actions/runs/52259637005) — **`conclusion: success`**

| Job | Kết quả | Chi tiết thực tế từ annotations |
|---|---|---|
| `test (3.11)` | **`success`** | `dq_ew=82`, `live_lab=63`, `datamind_deploy=253`, `benchmarks=48`, **tổng `446`** |
| `test (3.13)` | **`success`** | `dq_ew=82`, `live_lab=63`, `datamind_deploy=253`, `benchmarks=48`, **tổng `446`** |
| `sp13-postgres` | **`success`** | PostgreSQL 16 thật + Docker Compose + migration `007` UP→DOWN→UP + `UNVERIFIED_OM_USER_PERMISSIONS` + SP-21 A02 |
| `sp13-browser` | **`success`** | Playwright Chromium: `Khám phá dữ liệu`, 4-tab chi tiết giữ bộ lọc, 5 tab OM + `Vì sao có quyền?` (`RAW_ROW_ACCESS_FORBIDDEN`), 4 viewport (`390/1024/1366/1920`), A03, A09 |

## 5. Vấn đề tồn đọng / Ranh giới ngoài phạm vi

- `Q-26` chưa được người có thẩm quyền phê duyệt (`OPEN_UNDECIDED`).
- Chưa kết nối OpenMetadata DEV/PROD thực tế; chưa xác minh endpoint quyền hiệu lực theo người dùng của OpenMetadata bản thật.
- `BusinessUnit` không phải ranh giới cô lập multi-tenant (`tenant_isolation_supported = False`).
