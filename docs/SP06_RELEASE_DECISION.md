# SP-06 — Quyết Định Bàn Giao Cục Bộ & Danh Mục Điều Kiện Còn Thiếu (Release Decision)

- **Sprint:** `SP-06` — Tích hợp OpenMetadata và đo chất lượng dữ liệu (Xác minh cục bộ)
- **Nhánh bàn giao:** `feat/sp06-om-real-execution`
- **Base commit:** `db5d7c971cfd50446756f05455f13776613ea208` (`main`)
- **Trạng thái bàn giao:** **`REVIEW` — `LOCAL VERIFICATION PASS / EXTERNAL DEV INTEGRATION BLOCKED`**

---

## 1. Kết Luận Minh Bạch

1. **ĐẠT yêu cầu hoàn thiện mã nguồn và kiểm thử cục bộ SP-06:**
   - Hoàn thành trọn vẹn cả 6 vai trò (IAM/Catalog REST OM + OIDC stdlib, Read-only Collector + SQLite tổng hợp, sửa dứt điểm `F-71`, `F-72`, `F-73`, `F-74`, Deep link 2 chiều OM + Internal AI Gateway có lọc PII/evidence grounding/fallback, bộ vận hành máy chủ Linux/Compose/PG migration+rollback/F-59/F-60/backup-restore, và QA độc lập).
   - Toàn bộ **`295/295`** test (`282` baseline + `13` mới) đạt **PASS** trên Python `3.12.13` với `-W default` (`0` fail, `0` error, `0` skip, `0` Warning, `0` ResourceWarning), `0` thay đổi trong `benchmarks/` và `live_lab/`, kèm `4/4` ảnh kiểm chứng trình duyệt thật (`0` console error, `0` tràn ngang).
2. **KHÔNG tuyên bố tích hợp DEV/Production thật đã đạt:**
   - Mọi kiểm chứng cần hạ tầng ngoài (OpenMetadata DEV thật, SSO/IdP RS256 JWKS, PostgreSQL HA thật, AI Gateway nội bộ thật, kênh thông báo Webhook/SMTP/Kafka thật, Python 3.11/3.13 trên CI) đều đang ở trạng thái **`BLOCKED`** do giới hạn môi trường SP-06 cục bộ và chờ phê duyệt nghiệp vụ.

---

## 2. Thống Kê Nguồn Sự Cố Đồng Bộ Từ DB (`F-74`)

Số liệu trích xuất trực tiếp từ bảng `spm05_incident` sau khởi tạo mặc định (khớp 100% giữa SQL, API `/api/v2/provenance-summary`, UI và báo cáo này):

| Nguồn gốc (`provenance`) | Tổng số | Đang mở | Đã đóng |
|---|---:|---:|---:|
| `ENGINE_GENERATED` | **10** | 10 | 0 |
| `LOCAL_AI_FALLBACK` | **1** | 1 | 0 |
| `MOCK_DELIVERY` | **1** | 1 | 0 |
| `WORKFLOW_FIXTURE` | **18** | 15 | 3 |
| **Tổng cộng** | **30** | **27** | **3** |

---

## 3. Điều Kiện Còn Thiếu Trước Khi Triển Khai DEV / Mở Sprint Kế Tiếp

| Nhóm | Hạng mục cụ thể | Trạng thái |
|---|---|---|
| **Hạ tầng DEV** | Cấp quyền & thông số kết nối thực tế cho `DEV-01..DEV-06` (OpenMetadata DEV, IdP/OIDC RS256 JWKS hoặc Envoy OAuth2 Proxy, PostgreSQL 16 DEV, AI Gateway nội bộ được duyệt) | **BLOCKED** |
| **CI đa phiên bản** | Xác nhận GitHub Actions `.github/workflows/ci.yml` xanh trên cả Python `3.11` và `3.13` (`DEV-07`) | **PENDING CI** |
| **Quyết định nghiệp vụ** | Phê duyệt chính thức `Q-26` (ma trận RBAC OM↔EW), `Q-58` (kênh gửi, lịch trực, retry/fallback), `Q-59` (đóng thủ công vs tự đóng khi đo lại `Success`), chính sách **TTL bằng chứng đo lại**, và quy trình duyệt `SHADOW → ACTIVE` | **OPEN (KHÔNG TỰ CHỐT)** |
| **Nợ kỹ thuật theo dõi** | `F-63` (`DQ_VOLUME` CUSUM drift đơn điệu ngắn) — giữ nguyên ngưỡng hiện hành cho đến khi có dữ liệu thật trên DEV; `F-59`/`F-60` đã cài đặt trong mã và cần kiểm thử tải thật trên PostgreSQL DEV | **OPEN / PARTIALLY ADDRESSED** |
