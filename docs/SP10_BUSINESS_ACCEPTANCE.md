# SP-10 — Đối Chiếu Nghiệm Thu Nghiệp Vụ, Sổ Đăng Ký Rủi Ro & Tiêu Chí Pilot/Production (Agent 7)

> **Nhánh:** `feat/sp10-runtime-model-qualification`  
> **Agent phụ trách:** Agent 7 (Business Acceptance)  
> **Tài liệu đối chiếu:** Báo cáo Cảnh báo sớm chất lượng dữ liệu gốc, `docs/USE_CASE_KIEM_THU_CHUC_NANG.md` (`UC-01..55`), 6 State Machine (`SM-01..06`), `docs/KE_HOACH_AP_DUNG_CHINH_SACH_VAN_HANH.md` (`POL-01..10`)

---

## 1. Đánh giá 7 kịch bản nghiệp vụ bắt buộc (từ Báo cáo Cảnh báo sớm gốc)

| # | Kịch bản nghiệp vụ trọng yếu | Mã kịch bản / Kiểm chứng | Mức độ đáp ứng hiện tại | Điểm mạnh & Giới hạn cần lưu ý |
|---|---|---|---|---|
| 1 | **Lô 126 triệu bản ghi (ETA & Stall)** | `EV2-074..083`, `Agent 5 (9 regimes × 6 checkpoints)` | **ĐẠT CÓ ĐIỀU KIỆN** | Phát hiện 100% `slowdown`, `mid_stall`, `full_stall`, `batch_cancellation`, `missing_checkpoints` (`Lead P50 = 150m`); tách riêng Stall khỏi MAE (`Hybrid P90 = 106.87m`). **Giới hạn:** `expected_total_incorrect (-20%)` còn bỏ sót (`30/30 FN`, liên quan F-53); `recovery_after_stall` gây `30/30` cảnh báo sớm giả (đánh đổi an toàn P1). |
| 2 | **Thiếu dữ liệu một tỉnh (`missing_province`)** | `EV2-089..091`, `DQ-14` | **ĐẠT** | Detector `DQ_COVERAGE` (`segment_row_count`) phát hiện chính xác khi 1 tỉnh (VD: Đà Nẵng / tỉnh nhỏ) mất hoàn toàn bản ghi dù tổng bảng chỉ giảm nhẹ. Lưu ý `EV2-091` (Tier 2) đang bị nâng nhầm `P2->P1` dưới chính sách hiện hành (xem F-85). |
| 3 | **Sai doanh thu nhưng đúng row count** | `EV2-065..073`, `DQ-11` (`Reconciliation`) | **ĐẠT** | Detector đối soát `DQ_RECONCILIATION` (`source_total` vs `target_total`, cân đối đầu-phát sinh-cuối) bắt chính xác lệch doanh thu khi tổng số dòng không đổi. Yêu cầu nguồn có truy vấn tổng hợp chỉ đọc theo kỳ. |
| 4 | **Mất phân khúc (`segment_loss`)** | `EV2-092..095`, `DQ-14` | **ĐẠT** | Theo dõi được tụt đột ngột hoặc mất hẳn 1 phân khúc (`segment_key` theo chi nhánh/kênh/tỉnh) độc lập với toàn bảng. Cần chốt danh mục cột segment để tránh bùng nổ cardinality trên Production. |
| 5 | **Lỗi dữ liệu đến muộn (`late_arrival`)** | `EV2-001..006`, `EV2-084..088`, `SP-08 BusinessTimeResolver` | **ĐẠT** | Phân tách rõ `execution_time`, `business_date`, `observed_for`, `partition_date`, `watermark`, `settle_window`, hỗ trợ D0/D-1, catch-up & backfill không khóa nhầm kỳ sau. |
| 6 | **Lan truyền nhân quả (`cascade_lineage`)** | `EV2-096..104`, `PAR-01..05` | **ĐẠT CÓ LƯU Ý** | RCA Top-1/Top-3 và Downstream Impact chạy xuyên suốt cả Adapter lẫn Runtime Track C (xác định đúng 4–5 bảng downstream từ OpenMetadata catalog). **Lưu ý:** Có `1/30` seed ở `EV2-102` bị bỏ sót do biên MAD (`P1 Missed = 0.05%`). |
| 7 | **Cảnh báo sai ngày lễ (`holiday_fp`)** | `EV2-105..106`, `holiday_calendar_safety` (`SP-M02`) | **ĐẠT** | Tách rõ `exclude_from_training`, `calendar_regime`, `maintenance_scope`, và `critical_safety_check` — không phát cảnh báo giả khi giảm nhẹ hợp lệ ngày lễ nhưng vẫn giữ lưới an toàn P1 khi mất toàn bộ dữ liệu ngày lễ. |

---

## 2. Đối chiếu bao phủ `UC-01..55`, `SM-01..06` và `POL-01..10`

| Nhóm yêu cầu | Trạng thái bao phủ sau SP-10 | Ghi chú kiểm chứng |
|---|---|---|
| **Use Cases (`UC-01..55`)** | **55/55 đã ánh xạ** (test nền SP-05C/SP-07/SP-08/SP-09/SP-10) | Các UC gắn trực tiếp với vận hành liên tục (`UC-17` tải nguồn, `UC-42` gửi lại thông báo & aggregate-only, `UC-43` gắn nhãn P1, `UC-55` quá hạn SLA & chuyển cấp) đều có kiểm thử tự động PASS. |
| **State Machines (`SM-01..06`)** | **6/6 đã triển khai** | SP-10 củng cố trực tiếp **`SM-04` (Vòng đời sự cố & phục hồi)** với 7 trạng thái `sp10_recovery_verifier` (chặn đóng sai khi thiếu bằng chứng / watermark cũ / downstream còn mở; giữ nguyên đóng thủ công `Q-59`). |
| **Chính sách vận hành (`POL-01..10`)** | **10/10 đã có khóa cấu hình & kiểm thử** | Các quyết định nghiệp vụ mở (**`Q-26`, `Q-58`, `Q-59`**, ngưỡng TTL bằng chứng, chính sách ưu tiên Tier 2 -> P1 hay P2) đều được giữ ở trạng thái **cấu hình được / chờ phê duyệt**, tuyệt đối không tự quyết định. |

---

## 3. Sổ Đăng Ký Rủi Ro Tồn Đọng (Risk Register)

| Mã rủi ro | Hạng mục | Mức độ | Mô tả & Tác động | Biện pháp giảm thiểu / Điều kiện đóng |
|---|---|---|---|---|
| **R-01** | **PostgreSQL Live Runtime (`UNVERIFIED_ON_LIVE_PG`)** | **CAO** | Toàn bộ kiểm thử SP-08..SP-10 chạy trên SQLite on-disk & mock PG; chưa kiểm chứng trực tiếp trên cụm PostgreSQL DEV thật | Bắt buộc chạy bộ integration test (`test_sp10_findings_f84_f88`, `test_sp09_findings_repro`, migration v1..v4, multi-process lock) trên PostgreSQL DEV trước Pilot |
| **R-02** | **OpenMetadata DEV & OIDC thật** | **CAO** | Chưa kết nối máy chủ OpenMetadata DEV/OIDC thật; kiểm thử hiện dùng fixture & fake transport | Xác minh endpoint REST API, phân trang, OIDC JWT claims, multi-owner & đổi tên bảng trên môi trường DEV |
| **R-03** | **6/7 dialect CSDL nguồn chưa chạy thật** | **TRUNG BÌNH** | Chỉ SQLite (và DuckDB cục bộ) được chạy thực; SingleStore, PostgreSQL, Oracle, ClickHouse, SQL Server, Trino đang ở trạng thái `UNVERIFIED` | Chạy read-only smoke test trên từng dialect đích trong môi trường DEV trước khi mở rộng ngoài Pilot |
| **R-04** | **Độ nhạy `expected_total` bị ước lượng thiếu (`F-53`)** | **CAO** | Khi `expected_total` thấp hơn thực tế `-20%`, ETA bỏ sót `30/30` ca vượt SLA (`expected_total_incorrect`) | Ràng buộc lấy `expected_total` từ lịch sử hoàn tất sạch (đã sửa F-54) hoặc kết hợp tín hiệu ML ETA ở chế độ cảnh báo sớm |
| **R-05** | **Nâng cấp nhầm `P2 -> P1` (`511/660` ca, F-85)** | **TRUNG BÌNH** | Chính sách hiện hành gộp Tier 2 `FAIL` vào P1 làm `Exact P1 Precision = 76.38%`, dễ gây mệt mỏi cảnh báo trực ca | Trình hội đồng phê duyệt chính sách Shadow đề xuất (giảm `P2->P1` từ 511 xuống 150, nâng `Exact P1 Precision` lên `90.00%`) |
| **R-06** | **Quyết định nghiệp vụ mở (`Q-26`, `Q-58`, `Q-59`, TTL)** | **TRUNG BÌNH** | Phân quyền chi tiết theo role OM (`Q-26`), giờ gửi/kênh thông báo (`Q-58`), quy trình đóng tự động hay thủ công (`Q-59`), thời hạn hiệu lực bằng chứng đo lại (TTL) chưa được chốt chính thức | Phê duyệt biên bản cấu hình nghiệp vụ trước khi chuyển từ chế độ `SHADOW` sang `ACTIVE` |
| **R-07** | **Nhánh `F-57..F-70` (backlog SP-M03/SP-M04)** | **THẤP–TB** | Các hạng mục tinh chỉnh mô hình chuyên sâu ngoài phạm vi SP-10 vẫn nằm trong backlog | Theo dõi định kỳ bằng bộ `runtime_qualification_v3` trong quá trình Pilot |

---

## 4. Điều kiện Nghiệm thu Pilot & Production

### 4.1. Cổng vào **Pilot (Môi trường DEV/UAT kiểm soát, chế độ SHADOW -> ACTIVE hạn chế)**
1. **Hạ tầng thực:** Chạy PASS 100% bộ kiểm thử transaction, migration, lease CAS và outbox trên **PostgreSQL thật** (chuyển `UNVERIFIED_ON_LIVE_PG` -> `VERIFIED`).
2. **Tích hợp OpenMetadata DEV:** Xác nhận đồng bộ thật User, Team, Role, Domain, Owner, Table, Lineage và xác thực OIDC; khóa cứng `production_mode=True` (không còn user/dữ liệu demo).
3. **Kết nối nguồn chỉ đọc:** Kiểm chứng kết nối chỉ đọc thực tế (với giới hạn timeout, concurrency, partition pruning) tối thiểu cho **1–2 dialect** thuộc phạm vi Pilot.
4. **Chốt cấu hình tạm cho Pilot:** Khởi chạy tối thiểu **2 tuần ở chế độ `SHADOW`** trên 10–30 bảng Tier 1/Tier 2 để đo `alerts / 100 monitor-days` thực tế và tinh chỉnh ngưỡng trước khi bật thông báo trực ca.

### 4.2. Cổng vào **Production (Vận hành chính thức toàn doanh nghiệp)**
1. Phê duyệt chính thức bằng văn bản cho toàn bộ câu hỏi mở **`Q-26`, `Q-58`, `Q-59`**, chính sách ưu tiên **Tier 2 / Batch SLA (F-85)**, và **TTL bằng chứng đo lại (F-88)**.
2. Đạt kết quả Pilot tối thiểu **30 ngày** trên dữ liệu thật với:
   - `0` sự cố P1 mất do lỗi runtime/crash (`F-84`).
   - `0%` duplicate incident & duplicate notification từ outbox (`F-87`).
   - Mật độ cảnh báo thực tế trong ngưỡng chịu tải của đội trực ca (mục tiêu tham chiếu `< 5–10 alerts / 100 monitor-days`, xác nhận lại theo năng lực đội vận hành).
3. Kiểm chứng đầy đủ kế hoạch **Backup / Restore / Rollback**, giám sát health/readiness/heartbeat worker, và kênh thông báo thật (Email/Webhook/Kafka) với cơ chế chống rò rỉ PII (`aggregate_only`).
