# SP-M04 — Đối Soát Nghiệp Vụ & Tài Chính Tổng Hợp (DQ-11 Business Reconciliation)

- **Vai trò:** Agent 5 — Business Data Architect & Financial Data Quality Engineer
- **Mã nguồn:** `dq_ew/dq_reconciliation.py`, tích hợp vào `dq_ew/engine.py` dưới cờ `spm04.dq_reconciliation` (mặc định `false`).
- **Kiểm thử:** `dq_ew/test_spm04_reconciliation.py` (3/3 test bao phủ đủ 16 kịch bản & 7 trạng thái).

---

## 1. Kiến Trúc Đối Soát Aggregate Dùng `Decimal`

- **Chống sai số dấu phẩy động:** Mọi phép cộng/trừ/tỷ giá và so sánh dung sai tài chính dùng `decimal.Decimal` (chứng minh qua `0.10 + 0.20 == 0.30`).
- **Chống so sánh lệch cửa sổ:** Kiểm tra `source_ready`, `target_ready`, `within_grace_period`, `source_window == target_window` và `timezone_normalized` trước khi so sánh số liệu.
- **8 loại đối soát hỗ trợ:** `source_to_target`, `raw_to_staging`, `staging_to_dwh`, `dwh_to_mart`, `mart_to_report`, `cross_system`, `parent_child`, `opening_closing_balance`.
- **7 trạng thái kết quả chuẩn:** `MATCHED`, `WITHIN_TOLERANCE`, `PENDING_SOURCE`, `PENDING_TARGET`, `PENDING_SETTLEMENT`, `MISMATCH`, `INSUFFICIENT_DATA`.

---

## 2. Lưu Ý Giả Định Nghiệp Vụ

- Toàn bộ ngưỡng `abs_tolerance`, `rel_tolerance`, `grace_period` trong test và benchmark là **giả định kiểm thử (`Chưa xác định chính thức`)** và được gắn nhãn tường minh trong payload kết quả (`tolerance_assumption`). Ngưỡng chính thức từng nghiệp vụ tài chính cần phê duyệt của Finance Controller (`Q-M04-01`).
