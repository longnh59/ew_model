# SP-M02 — Kiến trúc Cải tiến Mô hình Cảnh báo Sớm & Đồng bộ Sự kiện

- **Repository:** `longnh59/ew_model`
- **Branch:** `feat/spm02-early-warning-model-improvements`
- **Base commit:** `d1a30f41064dbbaa5e6d966a1039a94df6d864aa` (`feat/spm01-1-benchmark-validity-integration-fixes`)
- **Nguyên tắc kiến trúc:** OpenMetadata-first, Offline-first, Feature-Flagged Rollout, Zero P1 Safety Regression, Không tự phê duyệt chính sách nghiệp vụ chưa chốt.

---

## 1. Tổng quan Kiến trúc SP-M02

SP-M02 nâng cấp năng lực cảnh báo sớm trên hai trục độc lập nhưng phối hợp chặt chẽ:

1. **Lớp Mô hình & Thống kê (`dq_ew/`):**
   - Toàn bộ 5 cải tiến thuật toán (`A1..A5`) được cô lập phía sau **5 cờ tính năng (feature flags)** khai báo tại `dq_ew/defaults.json:31-37` (`spm02.*`), tất cả **mặc định `false`** nhằm bảo đảm:
     - Tương thích ngược 100% với 183 kiểm thử cũ và hai bộ benchmark đóng băng `v1`/`v2`.
     - Cho phép bật/tắt độc lập từng cải tiến (phục vụ ablation study `A0..A6`, shadow rollout và rollback tức thì không cần sửa mã).
   - Không hardcode theo `scenario_id`, `seed`, tên tài sản mẫu hay ngày kiểm thử (ví dụ `2026-09-01`).
   - Không mở quyền thực thi SQL cho LLM, không sửa UI `live_lab/`, không thay đổi IAM ngoài phạm vi tích hợp.

2. **Lớp Sự kiện Tích hợp & Source of Truth (`datamind_deploy/`):**
   - Tách rõ 7 loại sự kiện tích hợp (`INTEGRATION_EVENT_TYPES` tại `datamind_deploy/om_offline_sync.py:42`) để triệt tiêu hoàn toàn lỗi F-40 (đổi priority khi nguồn mất kết nối tạo `TestCaseResult=Failed` giả) và F-41 (đóng cục bộ EW báo `sent=1` nhưng OM vẫn `New`).
   - Xác lập hợp đồng Source of Truth rõ ràng ở chế độ tích hợp (`workflow_source_of_truth = "openmetadata"` tại `datamind_deploy/om_e2e_service.py:392`):
     - **EW sở hữu:** Kết quả đo (`MeasurementRecorded`, `MeasurementUnavailable`), bằng chứng gốc bất biến (`original_evidence`), lịch sử đo lại (`remeasurement_evidence`).
     - **OpenMetadata sở hữu (Integrated Mode):** Quy trình xử lý sự cố (`New -> Ack -> Assigned -> Resolved`), phân công và đóng sự cố. Khi EW đóng cục bộ nhưng OM vẫn mở, hệ thống ghi nhận xung đột bền vững vào bảng `om_workflow_conflicts` (`datamind_deploy/om_e2e_service.py:348`) và đánh dấu `needs_reconcile` thay vì báo đồng bộ thành công giả.

---

## 2. Sơ đồ Luồng Dữ liệu & Tích hợp (SP-M02)

```mermaid
flowchart LR
    C["Collector / Fixture"] --> E["dq_ew.Engine (feature_flags)"]
    E --> F1["A1: Holiday & Calendar Safety"]
    E --> F2["A2: Hybrid ETA & Stall Detector"]
    E --> F3["A3: Calendar-Aware HW / STL OOS"]
    E --> F4["A4: CUSUM Recovery & Regime Guard"]
    E --> F5["A5: Schema Contract Classification"]
    F1 & F2 & F3 & F4 & F5 --> P["Policy, Lineage Correlation & Incident"]
    P --> S["OfflineWorkspaceService (F-40/F-41)"]
    S -->|"MeasurementRecorded / Unavailable"| OB["SQLite Outbox (event_type)"]
    S -->|"PriorityChanged / DownstreamChanged"| OB
    S -->|"Direct EW Close while OM Open"| CF["om_workflow_conflicts (needs_reconcile)"]
    OB -->|"TestCaseResult API"| OM["Fake OpenMetadata (Contract)"]
    OB -->|"Metadata PATCH API (NO TestCaseResult)"| OM
```

---

## 3. Bảng Feature Flags & Giá trị Mặc định (`dq_ew/defaults.json:31-72`)

| Nhóm | Feature Flag (`defaults.json`) | Mặc định | Thành phần mã | Ảnh hưởng chính |
|---|---|---|---|---|
| **A1** | `spm02.holiday_calendar_safety` | `false` | `dq_ew/engine.py:322-455` | Tách loại trừ huấn luyện/phát hiện, phân loại 8 chế độ lịch, kiểm tra an toàn P1 ngày lễ (`S36`) |
| **A2** | `spm02.hybrid_eta_stall` | `false` | `dq_ew/eta_strategy.py:38-479`, `dq_ew/engine.py:919` | 6 chiến lược ETA nhân quả, phát hiện đình trệ tách riêng (`STALL_DETECTED`), gate ML theo OOS+P1 |
| **A3** | `spm02.calendar_aware_seasonality` | `false` | `dq_ew/detect.py:235-467`, `dq_ew/engine.py:809-825` | HW/STL căn theo thứ lịch thực (`weekday 0..6`), phân biệt khuyết ngày vs 0, ước lượng $\sigma$ OOS |
| **A4** | `spm02.cusum_recovery_and_regime` | `false` | `dq_ew/detect.py:35-100`, `dq_ew/engine.py:867-875` | Reset/phục hồi CUSUM sau chuỗi sạch liên tiếp, cấm tự học dịch chuyển kéo dài thành bình thường |
| **A5** | `spm02.schema_contract_classification` | `false` | `dq_ew/detect.py:148-227`, `dq_ew/engine.py:1003` | Phân loại 7 loại biến đổi schema/grant theo hợp đồng dữ liệu & mức phá vỡ downstream |

---

## 4. Quyết định Kỹ thuật (ADRs)

1. **ADR-M02-01 — Mặc định `false` cho toàn bộ cờ SP-M02:** Mọi cải tiến đều có khả năng rollback không chạm mã nguồn, giữ nguyên 100% tính tái lập của benchmark đóng băng v1/v2 và 183 kiểm thử trước đó.
2. **ADR-M02-02 — Không thay thế ETA truyền thống bằng ML chỉ vì MAE tổng:** Chứng minh thực nghiệm (F-39) cho thấy ML có MAE tổng thấp hơn Linear (`50.60` vs `816.37`) **chỉ nhờ** ngoại lệ `mid_stall` (`5185.16`), nhưng kém hơn trên 333 batch không đình trệ (`51.16` vs `29.20`) và làm tăng tỷ lệ bỏ sót P1 (`32.65%` vs `29.08%`). Do đó `hybrid_eta` ưu tiên tách `stall_detector` trước, và ML chỉ được phép tham gia khi qua cổng walk-forward OOS song song (cải thiện MAE **và** không tăng P1 missed).
3. **ADR-M02-03 — Tách sự kiện đo và sự kiện metadata/lifecycle (F-40/F-41):** `OutboxStore` thêm cột `event_type` kèm migration tự động tương thích ngược. Sự kiện `PriorityChanged` / `DownstreamChanged` đi qua `patch_incident_metadata()` và **tuyệt đối không** tạo `TestCaseResult`.
4. **ADR-M02-04 — Không tự động học sự cố/dịch chuyển kéo dài thành bình thường (`V2-S47`):** Hệ thống giữ nguyên cảnh báo với thay đổi chế độ dữ liệu chưa có xác nhận nghiệp vụ thay vì tự hấp thụ baseline làm mất khả năng phát hiện sự cố kéo dài.

---

## 5. Danh sách Quyết định Nghiệp vụ Chưa Chốt (Trạng thái: `"Chưa xác định"`)

| Mã | Nội dung cần phê duyệt | Giá trị đang dùng tạm (cấu hình được) | Trạng thái |
|---|---|---|---|
| **Q-26** | Quyền chốt đóng/ngoại lệ sự cố giữa Data Steward và Data Engineer | `Chưa xác định` (giữ kiểm tra RBAC theo phạm vi) | Chưa xác định |
| **Q-59** | Chính sách ánh xạ mức cảnh báo WARN/SKIP giữa EW và OpenMetadata | `Chưa xác định` (giữ cục bộ theo SP-01) | Chưa xác định |
| **Q-M02-01** | Ngưỡng sụt giảm nghiêm trọng tối thiểu trong ngày lễ (`holiday_safety.severe_drop_ratio`) | `Chưa xác định` (đề xuất tạm `0.50` = giảm $\ge 50\%$) | Chưa xác định |
| **Q-M02-02** | Số ngày sạch liên tiếp để reset CUSUM sau phục hồi (`cusum_recovery.clean_streak_reset_n`) | `Chưa xác định` (đề xuất tạm `4` ngày) | Chưa xác định |
| **Q-M02-03** | Chế độ hợp đồng schema mặc định cho từng bảng (`additive_allowed` vs `strict`) | `Chưa xác định` (đề xuất tạm `additive_allowed`, hỗ trợ ghi đè theo bảng) | Chưa xác định |
| **Q-M02-04** | Quy trình xác nhận nghiệp vụ để cập nhật baseline khi có regime shift dài hạn (`V2-S47`) | `Chưa xác định` (hiện không tự học baseline) | Chưa xác định |
| **Q-M02-05** | Bộ chỉ tiêu nghiệm thu chính thức cho Pilot/Production (hiện chỉ có mục tiêu R&D đề xuất) | `Chưa xác định` (dùng mục tiêu R&D làm khung tham chiếu) | Chưa xác định |
