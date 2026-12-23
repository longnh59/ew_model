# SP-M03 — Quyết định Bàn giao Offline, Tổng hợp Câu hỏi Nghiệp vụ & Đề xuất SP-M04

- **Phạm vi kết luận:** Đánh giá nghiệm thu **OFFLINE** trên nhánh `feat/spm03-input-reliability-eta-robustness`. Không đánh đồng benchmark giả lập với năng lực Production; chưa triển khai Production, chưa dựng OpenMetadata, chưa merge `main`.

---

## 1. Kết luận Nghiệm thu Offline

- **Trạng thái khuyến nghị:** **ĐẠT ĐIỀU KIỆN BÀN GIAO NGHIÊN CỨU & THẨM ĐỊNH ĐỘC LẬP (OFFLINE READY — SHADOW ROLLOUT CANDIDATE)**.
- **Điểm mạnh đã kiểm chứng thực tế:**
  - Khắc phục triệt để 4 phát hiện **F-53, F-54, F-55, F-56** kèm regression tests tái hiện trước và sau sửa.
  - Trên **New Sealed Holdout (360 batch chưa quan sát, `701..730`)**: `C5` giảm P1 missed từ **`16.51% -> 0.00%`**, giảm Expected Total WAPE từ **`6.24% -> 2.02%`**, tăng PI Coverage **`50.0% -> 96.67%`**, giảm ETA MedAE **`32.98m -> 8.35m`**, và tăng F1 **`83.30% -> 95.20%`**.
  - Trên stress test `expected_total` (có lịch sử): đạt 5/6 chỉ tiêu đề xuất (`-20%`: `4.17% <= 20%`, `-10%`: `6.25% <= 10%`, `+5%`: `7.02% <= 10%`, `+10%`: `7.02% <= 15%`, `+20%`: `12.28% <= 20%`).
  - Bảo toàn 100% test cũ và không sửa bất kỳ dòng nào trong benchmark đóng băng `v1..v2.2` hay `live_lab/`.
- **Hạng mục chưa đạt mục tiêu R&D (ghi nhận trung thực `NOT MET`):**
  - Stress test `-5%` có P1 missed `16.67%` (mục tiêu đề xuất $\le 5\%$) do `-5%` nằm sát vùng nhiễu tự nhiên $\pm 4\%$ của phân phối lịch sử (`conflict_rel_threshold = 0.04, z = 2.0`), không thể phân biệt chắc chắn nếu không dùng độ lệch bù cố định.
  - Kiểm thử cục bộ trên Python `3.11` & `3.13`: **BLOCKED (cục bộ)** (đã cấu hình đầy đủ trên GitHub Actions CI matrix `["3.11", "3.13"]`).

---

## 2. Danh sách Đầy đủ Các Quyết định Nghiệp vụ Chưa Phê duyệt (Trạng thái: `Chưa xác định`)

| Mã | Nội dung | Tác động | Các phương án | Khuyến nghị kỹ thuật | Kết quả benchmark liên quan | Thẩm quyền quyết định | Trạng thái |
|---|---|---|---|---|---|---|---|
| **Q-M02.1-01** | Chuyển `recovery_policy_mode` sang `risk_monitor` | Giảm 90% P1 giả slow-start; lead time `linear_late` đổi 180m $\rightarrow$ 60m | `shadow` vs `risk_monitor` | Chạy `shadow` trước 2–4 tuần, rồi bật `risk_monitor` | `B5`/`C5`: Op-day FP giảm `0.875 -> 0.0875..0.10`, P1 missed `0%` | Product Owner + Ops Lead | **Chưa xác định** |
| **Q-M02.1-02** | Chọn phân vị ước lượng `expected_total` khi thiếu nguồn | Cân bằng giữa P1 missed và false alarm | `median`, `p75`, `p80`, `adaptive_weighted` + PI | Dùng `adaptive_weighted` kèm khoảng bất định `[lo, hi]` thay vì cố định `p75`/`p80` | `C5` New Sealed Holdout: WAPE `2.02%`, PI coverage `96.67%` | Data Engineering Lead + Steward | **Chưa xác định** |
| **Q-M02.1-03** | Khung `immediate_trigger_final_window_min` | Quyết định bỏ qua `consecutive_n=2` khi sát hạn SLA | `20m`, `35m`, `45m` | Tạm đề xuất `35m` (đủ lớn hơn 1 chu kỳ 30m) | `B2..C5`: bắt 100% ca sát hạn (`V2-S38` seed 107) | SRE / Ops Lead | **Chưa xác định** |
| **Q-M03-01** | Nguồn `expected_total` ưu tiên chính thức | Quyết định nguồn thắng khi đa nguồn mâu thuẫn | `ETL_METADATA` vs `SOURCE_MANIFEST` vs `SOURCE_CONTROL_TOTAL` | Ưu tiên `SOURCE_CONTROL_TOTAL`/`SOURCE_MANIFEST` khi tươi, đối chiếu với `HISTORICAL_PROFILE` | Stress `two_source_conflict`: `C5` hòa giải đạt 0 FP | Data Platform Architect | **Chưa xác định** |
| **Q-M03-02** | Bằng chứng tối thiểu xác nhận batch hoàn thành | Ngăn ô nhiễm lịch sử F-54 | Cờ `completed=true`, `job_status=COMPLETED`, hoặc manifest chữ ký | Bắt buộc bằng chứng độc lập + `evidence_observed_at < t` + `dq_ok` | `test_spm03_batch_lifecycle`: loại 100% batch chưa xong | Data Platform Lead | **Chưa xác định** |
| **Q-M03-03** | Ngưỡng độ tin cậy tối thiểu để dùng ETA mở P1 | Tránh P1 giả khi dữ liệu suy giảm nhưng không sót P1 thật | Chặn ở `LOW` vs chỉ chặn ở `INSUFFICIENT` | Luôn bảo vệ P1 khi `optimistic > sla` hoặc `stalled`; chỉ trì hoãn `LOW` xa hạn | `C5` 10-case matrix: `0%` P1 missed trên New Sealed Holdout | Risk / Governance Lead | **Chưa xác định** |
| **Q-M03-04** | Thiếu `expected_total` có mở incident riêng về chất lượng đầu vào không? | Tránh mù giám sát khi nguồn metadata mất lâu dài | Chỉ log `UNAVAILABLE` vs mở P2/P3 input quality incident | Tách incident chất lượng đầu vào (P3/P2) khỏi P1 trễ SLA | Operational Stress `source_unavailable` trả `UNAVAILABLE` rõ ràng | Ops Lead + Data Steward | **Chưa xác định** |
| **Q-M03-05** | Điều kiện chuyển sang kênh thông báo dự phòng (`fallback_channel`) | Giảm rủi ro mất cảnh báo P1 khi kênh chính sự cố | Chuyển ngay sau 1 lỗi vs sau khi hết `max_attempts` trên kênh chính | Chuyển tự động cho P1 sau khi hết `max_attempts` kênh chính | `primary_fail_fallback_ok`: chuyển sang `sms` & xác nhận thành công | SRE / Oncall Lead | **Chưa xác định** |
| **Q-M03-06** | Mức đánh đổi chấp nhận được giữa P1 missed, FP và Lead Time | Quy định KPI nghiệm thu Pilot/Production | Ưu tiên P1 missed $\le 1\%$ vs ưu tiên FP $\le 5\%$ | Giữ trần P1 missed $\le 2\%$, tối ưu Precision $\ge 90\%$ bằng `RISK_MONITOR` | `C5` Observed: `96.15%` Prec / `0%` P1M; New Sealed: `90.83%` Prec / `0%` P1M | Executive Sponsor / Ops | **Chưa xác định** |
| **Q-M03-07** | Số batch lịch sử tối thiểu cho từng nhóm dữ liệu (daily/weekly/EOM) | Quyết định thời điểm rời cold-start | `3`, `7`, `14`, `30` batch | Daily: $\ge 7$ (`min_interval=3`), EOM/EOQ: $\ge 2$ kỳ cùng chế độ | `test_spm03_expected_total` kiểm chứng ở `2, 6, 14, 30, 60` | Data Science Lead | **Chưa xác định** |

---

## 3. Khuyến nghị Bước Tiếp theo (Chỉ Đề xuất SP-M04 — Không Tự Triển khai)

1. **SP-M04.1 — Cải thiện độ nhạy vùng biên `-5%` có đối chứng nguồn:** Tích hợp tín hiệu tiến độ phân vùng (`partition_progress`) hoặc kích thước file staging từ ETL metadata để phân biệt sai lệch `-5%` thật với dao động tự nhiên mà không cần cộng độ lệch cố định.
2. **SP-M04.2 — Tích hợp End-to-End Outbox F-56 vào `om_e2e_service.py` & `live_lab/scheduler.py`:** Gắn `NotificationDeliveryOutbox` vào luồng vận hành chung (khi có phê duyệt kiến trúc) và đo thời gian từ `delivery_confirmed` tới `human_acknowledged`.
3. **SP-M04.3 — Shadow Pilot trên Hạ tầng DEV (OpenMetadata + Datamind thật):** Sau khi các Q-M02.1-* và Q-M03-* được phê duyệt, triển khai thử nghiệm chế độ `shadow` thu thập dữ liệu batch thật để hiệu chuẩn xác suất phục hồi thực nghiệm (`EmpiricalRiskCalibrator`).
