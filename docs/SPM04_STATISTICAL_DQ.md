# SP-M04 — Thống Kê Bất Thường, Độ Phủ Phân Đoạn & Liên Chỉ Số (DQ-08, DQ-14, DQ-15)

- **Vai trò:** Agent 3 — Principal Data Scientist
- **Mã nguồn:** `dq_ew/dq_statistical.py`, tích hợp vào `dq_ew/engine.py` dưới cờ `spm04.dq_statistical` (mặc định `false`).
- **Kiểm thử:** `dq_ew/test_spm04_statistical.py` (4/4 test bao phủ đủ 16 kịch bản bắt buộc).

---

## 1. Chiến Lược Tái Sử Dụng & Không Lạm Dụng ML

- Tái sử dụng trực tiếp `detect.psi`, `detect.mad_band`, `detect.cusum` và `detect.robust_sigma`.
- Không ép dùng ML khi luật tỷ số/phân đoạn có giải thích nghiệp vụ hoạt động tốt hơn ở cỡ mẫu nhỏ (`< 14` kỳ — nơi `MultivariateDetector` chưa đủ điều kiện kích hoạt).

## 2. Bao Phủ Đủ 16 Kịch Bản & Ràng Buộc Thống Kê

| Nhóm | Kịch bản chính đã kiểm chứng | Cơ chế chống sai lệch thống kê |
|---|---|---|
| **DQ-08 Distribution Drift (`DQ_DRIFT`)** | Cơ cấu sản phẩm đổi dù doanh thu tổng ổn định (`PSI`), mean ổn nhưng `p95/p99` tăng mạnh, ngày lễ hợp lệ, regime shift kéo dài, thay đổi chính sách/migration đã duyệt, dữ liệu thưa, bùng nổ cardinality, nhóm mới/mất nhóm | Lọc mẫu số nhỏ (`denominator < min_denominator -> SKIP`), nới dải ngày lễ hợp lệ, không tự học regime shift kéo dài chưa được duyệt |
| **DQ-14 Data Coverage (`DQ_COVERAGE`)** | Nghịch lý Simpson (1 tỉnh hoặc 1 kênh bán biến mất dù tổng toàn quốc bình thường), NULL tăng cục bộ theo phân đoạn | Hiệu chỉnh kiểm định bội (`k_fail + 0.35·sqrt(2·ln(m))`) để chống alert fatigue; lọc phân đoạn mẫu nhỏ; tự động băm SHA-256 segment key nếu nghi chứa PII (R-25) |
| **DQ-15 Cross-metric (`DQ_CROSS_METRIC`)** | Số giao dịch tăng nhưng doanh thu giảm; khách hàng tăng nhưng GD thành công giảm; tỷ lệ thất bại tăng dần (`CUSUM`); tỷ lệ hoàn trả tăng đột biến (`MAD`) | Chặn mẫu số bằng 0 (`ZERO_DENOMINATOR -> SKIP`); tôn trọng `approved_policy_change` và `in_maintenance` |
