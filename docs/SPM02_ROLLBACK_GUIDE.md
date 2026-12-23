# SP-M02 — Hướng dẫn Bật/Tắt Feature Flag & Rollback Tức thì

Mọi cải tiến mô hình của SP-M02 đều được kiểm soát bởi 5 cờ tính năng độc lập trong `dq_ew/defaults.json:31-37` (tất cả mặc định `false`). Việc rollback về hành vi baseline `A0` (SP-M01.1) thực hiện tức thì qua cấu hình mà **không cần sửa mã nguồn hay di trú ngược dữ liệu**.

---

## 1. Bảng Cờ Tính năng & Giá trị Mặc định (`dq_ew/defaults.json:31-72`)

```json
"spm02": {
  "holiday_calendar_safety": false,
  "hybrid_eta_stall": false,
  "calendar_aware_seasonality": false,
  "cusum_recovery_and_regime": false,
  "schema_contract_classification": false
}
```

| Cờ tính năng | Nhóm | Mặc định | Hành vi khi `false` (Rollback) | Hành vi khi `true` (SP-M02) |
|---|---|---:|---|---|
| `holiday_calendar_safety` | A1 | `false` | Ngày lễ bị `SKIP` toàn bộ như bản gốc | Tách huấn luyện/phát hiện, chạy `critical_safety_check` P1 và lịch 8 chế độ |
| `hybrid_eta_stall` | A2 | `false` | Dùng `detect.eta_check` tuyến tính gốc | Dùng `eta_strategy.predict_eta_strategy("hybrid_eta")` + tách `STALL_DETECTED` |
| `calendar_aware_seasonality` | A3 | `false` | HW/STL dùng `index % 7` và $\sigma$ trong mẫu | HW/STL căn theo `weekday 0..6`, không điền `missing=0`, STL dùng $\sigma$ walk-forward OOS |
| `cusum_recovery_and_regime` | A4 | `false` | `detect.cusum` không có reset hậu phục hồi | Reset CUSUM sau `clean_streak_reset_n` ngày sạch, không tự học shift kéo dài |
| `schema_contract_classification` | A5 | `false` | Mọi thay đổi schema đều `FAIL` (`state_diff`) | Phân loại 7 loại biến đổi theo hợp đồng (`added_nullable` `PASS` nếu `additive_allowed`) |

---

## 2. Quy trình Triển khai Từng bước (Staged Shadow -> Active Rollout)

Khuyến nghị bật theo thứ tự ưu tiên an toàn P1 và tác động FP:
1. **Bước 1 — Bật `holiday_calendar_safety` (`A1`) + `schema_contract_classification` (`A5`):** Giảm P1 missed từ `9.04% -> 3.27%` và giảm FPR ngay `-5.66%` mà **không** phát sinh bất kỳ trade-off FP nào.
2. **Bước 2 — Bật `calendar_aware_seasonality` (`A3`) + `cusum_recovery_and_regime` (`A4`):** Giảm pre-anomaly FP từ `67 -> 23` và giảm 67% cảnh báo dư âm hậu phục hồi.
3. **Bước 3 — Bật `hybrid_eta_stall` (`A2`):** Đưa P1 missed về `0.00%` và `V2-S28` recall lên `100%`; theo dõi sát khối lượng cảnh báo trên các job chậm đầu phục hồi (`V2-S39`).

Có thể ghi đè cờ trực tiếp khi khởi tạo Engine mà không sửa file `defaults.json`:

```python
eng = Engine(
    db="metrics.db",
    cfg_dir="dq_ew",
    feature_flags={"holiday_calendar_safety": True, "schema_contract_classification": True},
)
```

---

## 3. Quy trình Rollback Tức thì

### 3.1 Rollback từng mô hình hoặc toàn bộ mô hình (`A6 -> A0`)
1. Đặt cờ tương ứng (hoặc toàn bộ 5 cờ trong `spm02`) về `false` tại `dq_ew/defaults.json:31-37` (hoặc truyền `feature_flags={}` mặc định).
2. Khởi động lại dịch vụ/scheduler chạy `Engine`.
3. Xác minh trạng thái rollback tức thì bằng bộ test đơn vị chuẩn:

```powershell
Set-Location dq_ew
python -W default -m unittest test_doc test_extensions test_spm02_holiday_calendar test_spm02_hybrid_eta test_spm02_seasonality_drift_schema -v
```

### 3.2 Rollback lớp đồng bộ sự kiện F-40 / F-41 (`datamind_deploy/`)
- **Lược đồ SQLite (`outbox.event_type` và `om_workflow_conflicts`):** Các cột và bảng mới hoàn toàn tương thích ngược (additive migration). Phiên bản mã cũ hơn có thể đọc các bảng cũ mà không mất dữ liệu sự cố hay bằng chứng.
- Nếu cần quay lại toàn bộ mã trước SP-M02 (cả mô hình lẫn tích hợp):
  - Khôi phục về base commit `d1a30f41064dbbaa5e6d966a1039a94df6d864aa` (`git checkout d1a30f41064dbbaa5e6d966a1039a94df6d864aa`).
  - Không dùng `git push --force` trên nhánh chia sẻ; tạo nhánh rollback hoặc revert commit theo thứ tự ngược (`a3daaa7 -> 6291106 -> 71b9148 -> 0222714 -> a172e1a`).

---

## 4. Kiểm tra Sau Rollback

Chạy xác nhận không lỗi, không cảnh báo:

```powershell
python -W default -m unittest benchmarks.early_warning.test_benchmark benchmarks.early_warning_v2.test_benchmark -v
```

Kỳ vọng: `Ran 15 tests — OK`, 0 cảnh báo, hành vi khớp 100% baseline `A0` (`d1a30f4`).
