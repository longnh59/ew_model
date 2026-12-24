# SP-12 — Quyết định Phát hành & Mức độ Sẵn sàng Triển khai (Release Decision)

**Nhánh:** `feat/sp12-complete-dq-runtime`  
**Base:** `feat/sp11-om-server-readiness` @ `bc50ddba60682aaf84ba92a59ca27b0f34bb9317`  
**Trạng thái hiện tại:** `REVIEW` (dừng chờ thẩm định độc lập trước khi triển khai máy chủ DEV)

---

## 1. Kết quả Kiểm thử Hồi quy Toàn Repository (`python -W default`)

| Bộ kiểm thử | Số test | Thời gian | Kết quả | Cảnh báo (`-W default`) |
|---|---:|---:|---|---|
| `dq_ew` (core + SP-M02..SP-M04, đóng băng) | 82 | 67.619s | **82/82 PASS** | 0 |
| `live_lab` (đóng băng) | 63 | 18.073s | **63/63 PASS** | 0 |
| `datamind_deploy` (SP-01..SP-11 + 14 test SP-12) | 159 | 60.809s | **159/159 PASS** | 0 |
| `benchmarks` (SP-M01..SP-M04, SP-09, SP-10, đóng băng) | 48 | 246.182s | **48/48 PASS** | 0 |
| **Tổng cộng toàn repository** | **352** | **392.683s** | **352/352 PASS (0 FAIL, 0 ERROR, 0 SKIP)** | **0** |

**Kiểm tra tính toàn vẹn phạm vi:**
- `git diff bc50ddba60682aaf84ba92a59ca27b0f34bb9317 -- dq_ew/ live_lab/ benchmarks/`: **0 thay đổi** (các thư mục đóng băng giữ nguyên tuyệt đối).
- Quét bí mật/tệp DB: **0 mật khẩu/token thật, 0 tệp `.db`/`.sqlite`, 0 PII thật**.

---

## 2. Đánh giá Cổng Phát hành (Release Gates)

| Cổng thẩm định | Trạng thái | Ghi chú bằng chứng |
|---|---|---|
| **G-01: Khắc phục Deployment Blockers (F-92..F-95)** | **PASS (`VERIFIED_LOCAL`)** | Đã tái hiện 4/4 FAIL trước khi sửa -> sửa & xác nhận 4/4 PASS (`test_sp12_deployment_f92_f95.py`). |
| **G-02: Kết nối runtime thực cho đủ 16 nhóm DQ** | **PASS (`VERIFIED_LOCAL`)** | 16/16 nhóm DQ × 6 trạng thái = 96/96 ca E2E thật qua `SQLite -> MultiDBConnector -> Scheduler -> dq_ew.Engine -> Incident -> Outbox -> Remeasure -> Recovery -> Manual Close -> Audit` (`test_sp12_16dq_e2e_matrix.py`). |
| **G-03: Multi-DB 7 Dialect & Read-Only Push-Down** | **PARTIAL (`VERIFIED_LOCAL` SQLite / `UNVERIFIED` 6 dialect còn lại)** | 112/112 ô SQL push-down tham số hóa đã triển khai & kết nối; chỉ SQLite chạy live cục bộ, 6 dialect còn lại khai báo trung thực `UNVERIFIED` do thiếu driver/server. |
| **G-04: Monitor Configuration Wizard 10 bước** | **PASS (`VERIFIED_LOCAL`)** | Đủ 10 bước có cấu trúc cho 16 DQ, cấm raw SQL (HTTP 400), chặn thiếu metric, xem trước dialect/cost/downstream, mặc định lưu `SHADOW`, 0 lỗi vệ sinh UI (`R-09`/`R-10`). |
| **G-05: Hồi quy toàn repo & CI** | **PASS** | 352/352 test PASS, đã bổ sung 3 tệp test SP-12 vào `.github/workflows/ci.yml`. |
| **G-06: Tích hợp sống hạ tầng thật (Docker/PG16/OM/OIDC)** | **UNVERIFIED (Chờ DEV)** | Ngoài phạm vi SP-12 offline; có sẵn `deploy/scripts/`, `sp11_om_preflight.py`, và opt-in `EW_PG16_TEST_DSN`. |

---

## 3. Kết luận Phát hành Chính thức

- **Sẵn sàng bàn giao thẩm định độc lập (`REVIEW`) & chuyển sang cài đặt trên môi trường DEV (`READY_FOR_DEV_INSTALL_QUALIFICATION`)**: **CÓ** — với điều kiện thực hiện đầy đủ danh mục trong `docs/SP12_DEV_HANDOVER_CHECKLIST.md`.
- **Sẵn sàng triển khai Production ngay lập tức (`READY_FOR_PRODUCTION`)**: **CHƯA** — bắt buộc hoàn tất:
  1. Xác minh sống trên máy chủ DEV: Docker Compose / systemd, PostgreSQL 16 (`EW_PG16_TEST_DSN`), `sp12_migration_runner.py` với `pg_advisory_lock`, diễn tập `upgrade.sh`/`rollback.sh`, OpenMetadata + OIDC thật và các dialect CSDL nguồn thực sự sử dụng (`UNVERIFIED` -> `VERIFIED_LIVE`).
  2. Chốt chính thức các quyết định nghiệp vụ đang mở (`Q-26`, `Q-58`, `Q-59`, Evidence TTL, chính sách ưu tiên `F-85`).
  3. Chạy tối thiểu giai đoạn `SHADOW` trên dữ liệu thật tại DEV/Staging trước khi kích hoạt `ACTIVE`.
