# SP-05B · Báo cáo Kiểm thử Độc lập (Agent 6 QA)

> **Tuyên bố minh bạch:** Toàn bộ kiểm thử trong báo cáo này chạy **offline cục bộ** (kết hợp **EW Engine thật** trên SQLite tạm, `FakeOMTransport`, HTTP loopback và trình duyệt cục bộ). **Không báo đạt tích hợp máy chủ OpenMetadata / Datamind thật trước SP-06.**

## 1. Môi trường & Cảnh báo Python (`-W default`)

- **Hệ điều hành / Runtime cục bộ:** Windows · **Python `3.12.13`** (Python `3.11` và `3.13` chưa cài đặt cục bộ; đã cập nhật `.github/workflows/ci.yml` để GitHub Actions chạy toàn bộ 3 bộ kiểm thử kèm `-W default` trên ma trận `["3.11", "3.13"]`).
- **Tổng hợp cảnh báo (`ResourceWarning`, `DeprecationWarning`, `SyntaxWarning`, `UserWarning`, `RuntimeWarning`):** **0 cảnh báo** trên toàn bộ 3 bộ kiểm thử.
- **Kiểm tra ranh giới phạm vi (`git diff --stat dd2bf1d -- dq_ew/ live_lab/`):** **0 dòng thay đổi** trong `dq_ew/` và `live_lab/`.

## 2. Kết quả chạy 3 Bộ Kiểm thử đầy đủ (`-W default`)

| Bộ kiểm thử | Lệnh thực thi | Kết quả | Thời gian | Cảnh báo |
|---|---|---:|---:|---:|
| **1. `dq_ew` core & extensions** | `cd dq_ew && python -W default -m unittest test_doc test_extensions -v` | **26 / 26 OK** | `62.362s` | `0` |
| **2. `live_lab` full regression** | `cd live_lab && python -W default -m unittest test_flow test_config_api test_ai_ops test_multi_db_domains test_asset_spec test_improvements -v` | **62 / 62 OK** | `18.882s` | `0` |
| **3. `datamind_deploy` (SP-01..SP-05B)** | `cd datamind_deploy && python -W default -m unittest test_datamind test_sp02_iam_catalog test_sp03_integration_sync test_sp04_sp05_ai_prototype test_sp05b_sync_hardening test_sp05b_iam_governance test_sp05b_ai_diagnostics test_sp05b_e2e_workspace -v` | **58 / 58 OK** | `5.955s` | `0` |
| **Tổng cộng** | **123 test cũ giữ nguyên (PASS) + 23 test SP-05B mới (PASS)** | **146 / 146 OK** | `87.199s` | **`0`** |

## 3. Chứng minh hành vi thực tế theo 10 điều kiện nghiệm thu

| # | Điều kiện nghiệm thu | Chứng minh hành vi thực tế |
|---|---|---|
| 1 | Toàn bộ 123 test cũ tiếp tục PASS | 26 (`dq_ew`) + 62 (`live_lab`) + 35 (`datamind_deploy` SP-01..SP-05) = **123/123 OK**, không sửa bất kỳ file test cũ nào. |
| 2 | Có regression test cho tất cả phát hiện | `test_sp05b_sync_hardening.py` (11 test), `test_sp05b_iam_governance.py` (4 test), `test_sp05b_ai_diagnostics.py` (4 test), `test_sp05b_e2e_workspace.py` (4 test) — đều đã tái hiện FAIL trước khi sửa. |
| 3 | Có luồng xuyên suốt sử dụng EW Engine thật | `OfflineWorkspaceService` chạy `dq_ew.engine.Engine` thật với 4 kịch bản (NULL gốc 7.3%, trễ batch `9.5h > 6h`, trùng khóa `42 > 0`, lan truyền lineage `raw → stg → mart` sinh `parent_id` thật) rồi đẩy Outbox → FakeOM → API → UI → đo lại Engine thật → đóng thủ công. |
| 4 | Không mất P1 | Chuyển cấp `P3→P2→P1` luôn giữ `P1` và phát thông báo `P1`; mất kết nối / worker crash thu hồi lease vẫn đẩy đủ P1. |
| 5 | Không đóng sự cố sai điều kiện | Gọi đóng trước khi đo lại `Success` hoặc thiếu xác minh downstream bị backend từ chối **HTTP 400** và ghi audit `rejected_policy`. |
| 6 | Không ghi đè trạng thái mới bởi sự kiện cũ | `Failed` tại `T200` nhận `Success` đến muộn tại `T150` vẫn giữ nguyên `latest_result_status="Failed"`, `latest_result_ts_ms=T200`. |
| 7 | Không gắn bằng chứng giả cho giả thuyết AI | LLM trả `["F-999"]` hoặc `[]` giữ nguyên `evidence_refs=[]`, `grounded=False`; không còn tự thay bằng `["F-01"]`. |
| 8 | Không mất hàng đợi sau khi khởi động lại | `test_03_sqlite_on_disk_restart_batching_and_concurrent_workers` đóng hoàn toàn DB SQLite trên đĩa, mở lại phân lô `batch_size=2` và chạy 2 luồng worker song song gửi đủ 5/5 sự kiện không trùng. |
| 9 | Không giao việc cho người không có quyền | Giao cho auditor ngoài phạm vi, tài khoản đã thu hồi, chủ bảng chỉ có trong `owner_refs`, bot hoặc team Finance đều bị chặn (**HTTP 403**) kèm bản ghi `om_governance_audit`. |
| 10 | UI không sử dụng trạng thái nghiệp vụ hardcode trong JS | `test_04_dynamic_ui_has_no_hardcoded_demo_entities_and_follows_ui_rules` xác nhận không có `Minh`, `Lan`, `svc.db.sales.orders`, `EW-241`; toàn bộ 9 màn hình đọc từ `/api/v1/*`. |

## 4. Kiểm thử trình duyệt 3 độ phân giải (`http://127.0.0.1:8796/`)

| Độ phân giải | `innerWidth` | `scrollWidth` | Tràn ngang (`overflow`) | Lỗi JS Console | Network bất thường |
|---|---:|---:|---|---:|---:|
| **`1366x768`** | `1366` | `1366` | **Không (`0`)** | `0` | `0` |
| **`1440x900`** | `1440` | `1440` | **Không (`0`)** | `0` | `0` |
| **`1920x1080`** | `1920` | `1920` | **Không (`0`)** | `0` | `0` |

- Tổng cộng 36 yêu cầu mạng trên trình duyệt: 35 yêu cầu `HTTP 200`, 1 yêu cầu thử nghiệm truy cập trực tiếp bằng tài khoản ngoài phạm vi (`sess-usr-aud-03` → `/api/v1/incidents/EW-INC-001?direct=1`) trả đúng **HTTP 403**.
- Ảnh chụp màn hình host-verified tại `1440x900` (sau khi hoàn tất xuyên suốt từ nhận việc → AI → đo lại EW Engine thật → đóng thủ công → Audit Timeline): `browser_evidence/ed7f77cc-74e5-47ac-a94c-b5e60191beac/final_step_14.png`.
