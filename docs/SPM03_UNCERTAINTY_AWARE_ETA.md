# SP-M03 — Quyết định ETA Có Nhận thức Bất định & An toàn Cảnh báo (Agent 4 — F-53)

- **Commit:** `46153fe` (`feat(spm03): integrate uncertainty aware ETA decisions`)
- **Module:** `dq_ew/eta_uncertainty.py`, tích hợp tại `dq_ew/engine.py:1022-1064` dưới 3 cờ độc lập `spm03.expected_total_estimator`, `spm03.uncertainty_aware_eta`, `spm03.adaptive_total_estimation` (tất cả mặc định `false`).
- **Kiểm thử:** `dq_ew/test_spm03_uncertainty_eta.py`.

---

## 1. Bộ Ba Biên ETA & Chỉ số Giải thích

Với mỗi mốc checkpoint, hệ thống tính song song:
- **ETA Optimistic** (`eta_optimistic_finish_min`): dùng `expected_total.lower_bound`
- **ETA Central** (`eta_central_finish_min`): dùng `expected_total.point_estimate`
- **ETA Conservative** (`eta_conservative_finish_min`): dùng `expected_total.upper_bound`
- **SLA Slack** (`sla_slack_central_min = fixed_sla_min - eta_central_finish_min`)
- **Thời gian can thiệp còn lại** (`intervention_remaining_min = max(0, fixed_sla_min - elapsed_min)`)
- **Độ tin cậy dự báo** (`forecast_confidence`: `HIGH`, `MEDIUM`, `LOW`, `INSUFFICIENT`)
- **Mã lý do truy vết** (`reason_code` & `reason_codes` cho 100% quyết định).

---

## 2. Ma trận Quyết định 10 Trường hợp (`evaluate_uncertainty_aware_eta()`)

| STT | Tình huống | `status` phát ra | `immediate_trigger` | `reason_code` chính | Ghi chú an toàn |
|---|---|---|---|---|---|
| 1 | Cả 3 ETA trước deadline (`cons <= sla`) | `PASS` | `False` | `ON_TRACK` | Tách biệt cờ `INPUT_QUALITY_DEGRADED` nếu đầu vào suy giảm |
| 2 | Chỉ ETA conservative vượt deadline (`cons > sla`, `cent <= sla`) | `WARN` (nếu thiếu nguồn `< -4%` & `time_left <= 90m`) hoặc `RISK_MONITOR` | `True` nếu `time_left <= 45m` | `TOTAL_SOURCE_CONFLICT` / `TOTAL_ESTIMATE_UNCERTAIN` | Bảo vệ P1 khi nguồn ước lượng thiếu mà không gây bão P1 vô điều kiện |
| 3 | ETA central vượt deadline (`cent > sla`, `opt <= sla`) | `WARN` (hoặc `RISK_MONITOR` chỉ khi `LOW` conf, xung đột không adaptive & xa hạn $>45$m ở `active`) | Theo chính sách parity | `SLA_BREACH_LIKELY` | Không hạ cảnh báo khi gần hạn SLA |
| 4 | ETA optimistic cũng vượt deadline (`opt > sla`) | `WARN` / `FAIL` | Theo chính sách parity | `SLA_BREACH_CONFIRMED` | **Không bao giờ hạ mức** bất kể độ tin cậy estimator |
| 5 | Không đủ dữ liệu tính ETA / input `INVALID` | `UNAVAILABLE` | `False` | `INPUT_QUALITY_INVALID` / `INSUFFICIENT_HISTORY` | **Không bao giờ suy diễn `PASS`** |
| 6 | Đình trệ đã xác nhận (`stalled`) | `FAIL` / `WARN` | `True` | `PROGRESS_STALLED` | **Không bao giờ hạ mức** |
| 7 | Batch đang phục hồi trong vùng warm-up | `RISK_MONITOR` (khi chọn) / `WARN` (mặc định `shadow`) | `False` | `RECOVERY_IN_PROGRESS` | Giữ mặc định `recovery_policy_mode="shadow"` |
| 8 | Metadata quá hạn / không đáng tin cậy | Co cụm về lịch sử + `forecast_confidence=LOW` | Theo biên ETA | `ETL_METADATA_STALE` / `TOTAL_SOURCE_CONFLICT` | Không chặn cảnh báo nếu `optimistic > sla` |
| 9 | Job báo `FAILED` / `ERROR` / `TIMEOUT` | `FAIL` | `True` | `JOB_FAILED` | Tách bạch vi phạm thực thi job |
| 10 | Sắp đến deadline ($\le 45$m) nhưng $<2$ checkpoint | `WARN` (nếu `cons > sla`) hoặc `RISK_MONITOR` | `True` nếu `WARN` | `INSUFFICIENT_CHECKPOINTS_NEAR_SLA` | Không bao giờ bỏ qua thành `PASS` |

---

## 3. Tác động Đo lường Trên Tập New Sealed Holdout (360 Batch Chưa Quan sát)

- **P1 Missed Rate:** giảm từ **`16.51%` (`C0`, 36 ca sót) $\rightarrow$ `0.00%` (`C5`, 0 ca sót)**.
- **Precision:** tăng từ **`83.11%` (`C0`) $\rightarrow$ `90.83%` (`C5`, giảm 15 FP)**.
- **F1:** tăng từ **`83.30%` (`C0`) $\rightarrow$ `95.20%` (`C5`, +11.9pp)**.
- **Lead Time P50:** giữ nguyên **`90.0` phút** (không giảm 1 phút nào).
- **Unavailable rate:** `0.0000` trên các batch hợp lệ; `100%` nhận diện `UNAVAILABLE` ở ca `source_unavailable` (Operational Stress D).
