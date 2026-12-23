# SP-05C · Báo cáo Kiểm thử Độc lập (Agent 6 QA)

> **Cảnh báo phạm vi:** Toàn bộ kết quả kiểm thử trong tài liệu này là **kết quả offline** (chạy `dq_ew.engine.Engine` thật, SQLite trên đĩa, tiến trình Python độc lập, `FakeOMTransport`, HTTP loopback và trình duyệt cục bộ). **Không tuyên bố đạt tích hợp máy chủ OpenMetadata / Datamind thật trước SP-06.**

## 1. Kết quả chạy 3 bộ kiểm thử đầy đủ (`Python 3.12.13`, `-W default`)

| Bộ kiểm thử | Lệnh chạy | Kết quả | Thời gian | Cảnh báo (`ResourceWarning`/khác) |
|---|---|---:|---:|---:|
| **1. `dq_ew` core & extensions** | `cd dq_ew && python -W default -m unittest test_doc test_extensions -v` | **26 / 26 OK** | `62.437s` | **`0`** |
| **2. `live_lab` full regression** | `cd live_lab && python -W default -m unittest test_flow test_config_api test_ai_ops test_multi_db_domains test_asset_spec test_improvements -v` | **62 / 62 OK** | `19.263s` | **`0`** |
| **3. `datamind_deploy` (SP-01..SP-05C)** | `cd datamind_deploy && python -W default -m unittest test_datamind test_sp02_iam_catalog test_sp03_integration_sync test_sp04_sp05_ai_prototype test_sp05b_sync_hardening test_sp05b_iam_governance test_sp05b_ai_diagnostics test_sp05b_e2e_workspace test_sp05c_persistence_recovery test_sp05c_incident_consistency test_sp05c_evidence_ai_quality test_sp05c_realistic_source_catalog test_sp05c_ui_ux -v` | **73 / 73 OK** | `14.113s` | **`0`** |
| **Tổng cộng** | **146 test cũ PASS + 15 test SP-05C mới PASS** | **161 / 161 OK** | `95.813s` | **`0`** |

- **Python 3.11 và 3.13:** Chưa cài trên máy Windows cục bộ (chỉ có Python `3.12.13`); đã cập nhật `.github/workflows/ci.yml` để GitHub Actions chạy toàn bộ 161 test kèm `-W default` trên ma trận `["3.11", "3.13"]`.
- **Kiểm tra phạm vi (`git diff --stat 0927167 -- dq_ew/ live_lab/`):** **0 dòng thay đổi** trong `dq_ew/` và `live_lab/`.

## 2. Xác minh 12 Điều kiện Nghiệm thu SP-05C

| # | Điều kiện nghiệm thu | Bằng chứng kiểm thử thực tế |
|---|---|---|
| 1 | Không mất task sau restart toàn hệ thống | `test_sp05c_persistence_recovery.py::test_01` chạy subprocess Python mới cùng `db_dir`: giữ đủ 4/4 task, assignment, audit, 0 trùng, 0 gửi lại thông báo. |
| 2 | Không báo Success khi chưa đủ dữ liệu | `test_sp05c_incident_consistency.py::test_03` (`SKIP/MISSING/UNKNOWN → None`) & `test_sp05c_realistic_source_catalog.py::test_01` (`insufficient_data → HTTP 422`, giữ `Failed`). |
| 3 | Không đóng lệch trạng thái giữa EW và OM | `test_sp05c_incident_consistency.py::test_01` (`close_reason` sai → HTTP 400 trước mọi ghi) & `test_02` (tiêm lỗi giữa 2 pha → `reconcile_close_states()` đồng bộ lại hoàn toàn). |
| 4 | Không lấy bằng chứng kỳ khác | `test_sp05c_evidence_ai_quality.py::test_01` (`2026-11-30 0.073 FAIL` sau khi nạp `2026-12-07 0.021 PASS` vẫn giữ đúng `0.073` cho cả hồ sơ lẫn AI). |
| 5 | Không tự động tạo dữ liệu sạch khi đo lại | `test_sp05c_realistic_source_catalog.py::test_01` + kiểm thử trình duyệt: bấm đo lại khi chưa sửa nguồn trả `EW FAIL (0.073)`. |
| 6 | Không mất P1 | Xác minh trong `test_sp05b_sync_hardening.py` + `test_sp05c_persistence_recovery.py::test_02` (worker crash + lease expiry). |
| 7 | Không tạo task hoặc thông báo trùng | Xác minh qua restart toàn tiến trình + đối soát đọc lại + idempotency key `om_notifications_sent`. |
| 8 | Không trộn tài sản cùng tên khác schema | `test_sp05c_realistic_source_catalog.py::test_02` (3 bảng cùng tên ngắn ở 2 schema & 2 DB + đổi tên giữ UUID). |
| 9 | Không dùng monitor khác làm fallback | `test_sp05c_incident_consistency.py::test_04` trả `HTTP 422` khi thiếu monitor mục tiêu dù monitor khác trả `PASS`. |
| 10 | Có bằng chứng E2E cho cả nhánh thành công lẫn thất bại | Kiểm thử trình duyệt + unit test chứng minh trọn cả nhánh đo lại thất bại (`FAIL 0.073`) lẫn đo lại thành công (`PASS 0.020`) và đóng thủ công. |
| 11 | Giao diện hoạt động với dữ liệu backend | `test_sp05c_ui_ux.py` + kiểm thử trình duyệt trên `http://127.0.0.1:8797/` xác nhận 100% tải từ `/api/v1/*`, không hardcode `Minh`/`Lan`/`orders`/`EW-241`. |
| 12 | Không tuyên bố đạt tích hợp OM thật | Mọi hạng mục máy chủ OM/IdP/Proxy thật giữ trạng thái `BLOCKED` cho SP-06. |

## 3. Kiểm thử trình duyệt 3 độ phân giải (`http://127.0.0.1:8797/`)

| Độ phân giải | `htmlWidth` | `overflowPx` | Lỗi JS Console | Ghi chú |
|---|---:|---:|---:|---|
| **`1366x768`** | `1366` | **`0`** | **`0`** | Bảng công việc rộng `1296px`, không tràn ngang. |
| **`1440x900`** | `1440` | **`0`** | **`0`** | Cả 3 khu vực hiển thị cân đối, biểu đồ SVG và AI side panel rõ ràng. |
| **`1920x1080`** | `1920` | **`0`** | **`0`** | Container giới hạn `max-width: 1840px`, không kéo giãn vỡ bố cục. |
