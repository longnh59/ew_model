# SP-M02.1 — Mô hình Dự báo Có Nhận thức Phục hồi (F-49 Recovery-Aware ETA)

- **Commits triển khai:** `f314fbe` & `77cd5e8`
- **Tệp nguồn:** `dq_ew/eta_strategy.py:487-520`, `dq_ew/eta_strategy.py:760-870`
- **Feature flag:** `spm02_1.recovery_aware_eta` (mặc định `false`), chế độ chính sách `spm02_1_eta.recovery_policy_mode` mặc định **`"shadow"`** tại `dq_ew/defaults.json:50`.

---

## 1. Bài toán Gốc F-49

Trên Engine thật ở phiên bản SP-M02 (`A0` và `A6`), **60/60 batch khởi động chậm rồi phục hồi** hoàn thành đúng hạn nhưng đều mở sự cố **P1 giả** (`60` P1 notifications) ngay từ các checkpoint đầu (`01:30–02:00`), gây mệt mỏi cảnh báo nghiêm trọng (`0.875` thông báo giả / operator-day).

---

## 2. Thiết kế Thuật toán Hoàn toàn Nhân quả (Zero Archetype / Zero Future Info)

### 2.1 Hai cơ chế vật lý cốt lõi
1. **Phân loại 7 trạng thái vận hành từ đặc trưng quan sát tại thời điểm $t$:**
   - Sử dụng `startup_delay_min`, `elapsed_ratio = elapsed_min / fixed_sla_min`, `time_left_to_sla_min`, `progress_pct`, `rate_vs_init`, `step_accel`, `rate_volatility`, `checkpoint_gap_min`, `stalled_duration_min`, `remaining_rows`, và `hist_p90_late_rate` / `hist_recovery_rate` (chỉ khi có $\ge 3$ batch lịch sử liên quan).
   - **Kiểm tra khả năng phục hồi vật lý (`recovery_feasible`):** Tính tốc độ khả thi cực đại từ lịch sử hoặc hệ số tăng tốc warm-up (`max(hist_p90_late_rate, current_rate × 2.6)`). Nếu ngay cả ở tốc độ phục hồi cực đại mà `elapsed + remaining / peak_rate > fixed_sla`, batch **không thể phục hồi** $\rightarrow$ cảnh báo P1 ngay lập tức (`sustained_slow`), **không** trì hoãn!
2. **Đối xứng tăng tốc (`acceleration_current_rate` tại `dq_ew/eta_strategy.py:494-502`):**
   - Đối xứng hoàn toàn với nhánh giảm tốc `deceleration_current_rate` (bảo vệ `slow_tail`): khi tốc độ hiện tại tăng vọt rõ rệt (`rate_vs_init >= 1.50` và `step_accel >= 0.35`), dùng tốc độ tức thời để tránh độ trễ làm mượt 60 phút từ các checkpoint khởi động cũ. Nếu tốc độ mới vẫn không đủ kịp SLA (như `partial_recovery_still_late`), hệ thống vẫn dự báo trễ và mở P1 bình thường.

### 2.2 Phân biệt Rõ 7 Tình huống Batch (`batch_condition`)

| STT | `batch_condition` | Điều kiện nhân quả quan sát tại $t$ | Hành vi mặc định (`shadow`) | Hành vi khi phê duyệt (`risk_monitor`) |
|---|---|---|---|---|
| 1 | `early_slow_recovery_feasible` | Trong vùng warm-up (`elapsed_ratio <= 0.55`, `time_left >= 100m`, `progress <= 0.42`), không giảm tốc, không đình trệ, `recovery_feasible=True` | Giữ `WARN` (active P1 không đổi) + log `[SHADOW:would_risk_monitor]` | Phát `RISK_MONITOR` (theo dõi rủi ro, chưa mở P1) |
| 2 | `sustained_slow` | Chậm liên tục quá vùng warm-up hoặc `recovery_feasible=False` | `WARN` $\rightarrow$ P1 Incident | `WARN` $\rightarrow$ P1 Incident (bảo toàn 100% `linear_late`) |
| 3 | `stalled` | `rate <= 5/s` hoặc `stalled_duration >= 25m` | `FAIL/WARN` + `immediate_trigger` | `FAIL/WARN` + `immediate_trigger` (không bao giờ hoãn) |
| 4 | `fast_start_slow_tail` | `progress >= 0.45` và `rate_vs_init <= 0.55` | `WARN` + `immediate_trigger` | `WARN` + `immediate_trigger` (100% `slow_tail` recall) |
| 5 | `upstream_delayed_start` | `startup_delay_min >= 40m` và `progress < 0.25` | `WARN` theo ETA thực tế | `WARN` theo ETA thực tế (bắt 30/30 `upstream_delayed_late`) |
| 6 | `missing_checkpoint` | Khoảng cách giữa 2 checkpoint $> 1.8 \times \text{step}$ | Gắn `MEDIUM_CHECKPOINT_GAP`, giữ cảnh báo | Gắn `MEDIUM_CHECKPOINT_GAP`, bắt 30/30 `missing_checkpoint_late` |
| 7 | `low_confidence_sla_risk` | Chỉ 1 checkpoint hoặc biến động cao (`CV >= 0.35`) sát biên sớm | Giữ `WARN` + log shadow | `RISK_MONITOR` cho đến mốc xác nhận kế tiếp |

---

## 3. Hiệu quả Thực tế & Trade-off Lead Time (Trung thực)

- **Giảm P1 giả trên nhóm khởi động chậm phục hồi (`observed` 60 lượt):** Từ **`60/60` (`A6`) $\rightarrow$ `0/60` (`B3`/`B5`, giảm 100%, vượt mục tiêu $\ge 50\%$)**.
- **Trên tập Sealed Holdout (`slow_start_full_recovery_unseen`):** Từ **`30/30` FP (`A6`) $\rightarrow$ `0/30` FP (`B5`)**, đồng thời bắt **`30/30` (`100%`)** nhóm `partial_recovery_still_late` và **`30/30` (`100%`)** nhóm `fast_start_abrupt_slow_tail_unseen`.
- **Trade-off minh bạch về Lead Time:** Trên nhóm `linear_late` (chậm đều từ đầu nhưng có tốc độ đủ khả thi để phục hồi trong 120 phút đầu), `B3`/`B5` phát `RISK_MONITOR` ở `01:30–03:00` (233 mốc risk monitoring) và nâng cấp lên P1 Incident ở `04:00` (`LT_p50 = 60` phút trước hạn SLA — vẫn gấp đôi ngưỡng can thiệp 30 phút!). Còn trên `nonlinear_slow_tail` (`LT_p50 = 120` phút) và `mid_stall` (`LT_p50 = 150` phút), lead time thậm chí **sớm hơn** `A6` (+30 phút nhờ `immediate_trigger`).
- **Quyết định nghiệp vụ chờ phê duyệt (`Q-M02.1-01`):** Chuyển `recovery_policy_mode` từ `"shadow"` (mặc định an toàn) sang `"risk_monitor"` ở môi trường vận hành chính thức $\rightarrow$ trạng thái: **Chưa xác định** (cần duyệt).
