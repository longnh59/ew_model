# SP-10 — Mô Hình Kiểm Chứng Phục Hồi 7 Trạng Thái (F-88 HIGH)

> **Nhánh:** `feat/sp10-runtime-model-qualification`  
> **Agent phụ trách:** Agent 4 (Recovery Model)  
> **Mã nguồn triển khai:** `datamind_deploy/sp10_recovery_verifier.py`  
> **Kiểm định:** `datamind_deploy/test_sp10_recovery_verifier.py`, `benchmarks/runtime_qualification_v3/recovery_qualification.py`  
> **Artifacts:** `benchmarks/runtime_qualification_v3/artifacts/recovery_failed_cases_sp09.csv`, `sp10_summary.json`

---

## 1. Phân tích toàn bộ 29/60 trường hợp thất bại trong SP-09 (51.67%)

Trong SP-09, bộ đánh giá phục hồi chạy trên **2 kịch bản × 30 seed = 60 ca** (`EV2-006`: phục hồi độ trễ freshness, và `EV2-109`: phục hồi số bản ghi `row_count` một phần rồi hoàn toàn) nhưng chỉ đạt **31/60 = 51.67%**.

Truy vết đầy đủ toàn bộ **29/29 ca thất bại** (`recovery_failed_cases_sp09.csv`) cho thấy:
- **`EV2-006` (freshness delay):** đúng **30/30** (100%).
- **`EV2-109` (`partial_then_full_recovery` trên `row_count`):** chỉ đúng **1/30** (chỉ duy nhất seed `2005` đạt), **sai 29/30 seed** (`2001..2004, 2006..2030`)!
- **Nguyên nhân gốc chính xác của cả 29/29 ca:**
  - Chuỗi `row_count` lịch sử của bảng `raw_banking_t01` có biên độ mùa vụ tuần mạnh (`median ≈ 518k..547k`, `mad_sigma ≈ 53.7k..101.0k`).
  - Khi đánh giá điểm phục hồi một phần (`partial ≈ 366.9k..418.9k`, tức vẫn **thiếu 22%–31%** so với mức nền ~530k), SP-09 chỉ dựa vào một phép kiểm tra MAD đơn lẻ (`k_warn=3.0, k_fail=3.8`) có biên dưới quá rộng (`lo = 142k..337k`).
  - Kết quả là điểm `partial` cho `z = -1.142 .. -2.824` -> bị MAD chấm **`PASS`**, khiến SP-09 nhầm lẫn phục hồi một phần là đã phục hồi hoàn toàn!
- **Bổ sung phân tích nhánh độ trễ (`engine_adapter.py:876`):** Nhánh `recovery_probe_delay` trong SP-09 dùng logic AND (`p_st != "PASS" and p_d > 30.0`), nên nếu `mad_sigma` nền của độ trễ đủ rộng, điểm vượt SLA (`> 30m`) vẫn có nguy cơ bị bỏ qua tương tự.

---

## 2. Quy trình kiểm chứng phục hồi 7 trạng thái & 6 cổng (SP-10)

Module mới `datamind_deploy/sp10_recovery_verifier.py` triển khai đầy đủ **7 trạng thái** khớp với máy trạng thái `SM-04` (sự cố) mà **không bao giờ tự đóng sự cố (`auto_closed = False` luôn giữ mở `Q-59`)** và **không tự chốt TTL chính thức**:

| # | Trạng thái (`RecoveryState`) | Điều kiện kích hoạt (6 cổng kiểm chứng) | Cho phép đóng thủ công? | Tự đóng? |
|---|---|---|---|---|
| 1 | `SOURCE_UNAVAILABLE` | Cổng 1: Nguồn mất kết nối (`UNAVAILABLE`, `TIMEOUT`, `ERROR`, `source_available=False`) | **KHÔNG** | Không |
| 2 | `INSUFFICIENT_DATA` | Cổng 2: Mẫu đo thiếu (`INSUFFICIENT_DATA` hoặc `denominator < min_sample_size`) | **KHÔNG** | Không |
| 3 | `STILL_FAILING` | Cổng 3: Sai partition (`partition_date != original.partition_date`), hoặc watermark cũ/không mới hơn bằng chứng gốc (`watermark <= original.watermark`), hoặc kết quả vẫn `FAIL`/`WARN` và không tiến gần mục tiêu | **KHÔNG** | Không |
| 4 | `PARTIALLY_RECOVERED` | Cổng 4: Chỉ số đã cải thiện so với lúc lỗi **nhưng vẫn vi phạm** ngưỡng thống kê (`stat_status != PASS`) **HOẶC** vi phạm ngưỡng SLA / biên nghiệp vụ (`sla_max`, `sla_min`) | **KHÔNG** | Không |
| 5 | `PENDING_STABILITY` | Cổng 5: Chỉ số hiện tại đạt cả thống kê lẫn SLA nhưng chưa đủ số kỳ ổn định liên tiếp theo chính sách (`consecutive_clean_periods < required_stable_periods`) | **KHÔNG** | Không |
| 6 | `DOWNSTREAM_UNRESOLVED` | Cổng 6: Bảng gốc đã ổn định nhưng còn tài sản downstream bị ảnh hưởng chưa được xác nhận sạch (`unresolved_downstreams > 0`) | **KHÔNG** | Không |
| 7 | `RECOVERED` | Vượt qua toàn bộ 6 cổng; đánh dấu sẵn sàng chuyển người phụ trách **đóng thủ công** (`can_manual_close=True`, `auto_closed=False`) | **CÓ (Thủ công)** | **KHÔNG (`Q-59`)** |

> **Chính sách mở được cấu hình hóa:** `min_sample_size`, `required_stable_periods`, `evidence_ttl_minutes` (cấu hình được, không chốt cứng TTL chính thức), `require_downstream_confirmation`, `allow_auto_close` (luôn khóa `False` trong SP-10 vì `Q-59` chưa chốt).

---

## 3. Kết quả kiểm định trước & sau (30 seed + Ma trận 7 trạng thái)

### 3.1. Đối chiếu trực tiếp trên 60 ca SP-09 (`EV2-006` + `EV2-109` × 30 seed)

| Bộ đánh giá | Số ca đúng / Tổng | Độ chính xác | Phân bố Partial Probe | Phân bố Full Probe | Số ca tự đóng (`Q-59`) |
|---|---:|---:|---|---|---:|
| **SP-09 Baseline (MAD đơn lẻ)** | `31 / 60` | **51.67%** | 29/30 ca `EV2-109` bị chấm nhầm `PASS` | 60/60 `PASS` | 0 |
| **SP-10 7-State Verifier** | **`60 / 60`** | **100.00%** | **60/60 `PARTIALLY_RECOVERED`** | **60/60 `RECOVERED`** | **0** |

### 3.2. Kiểm định đủ 7 trạng thái & 6 cổng (`seven_state_gate_matrix` + `test_sp10_recovery_verifier.py`)
Tất cả **8/8 tình huống biên** đều vượt qua kiểm thử tự động:
1. `SOURCE_UNAVAILABLE` -> `SOURCE_DISCONNECTED_OR_TIMEOUT` (`can_manual_close=False`)
2. `INSUFFICIENT_DATA` -> `SAMPLE_BELOW_MINIMUM` (`can_manual_close=False`)
3. `STILL_FAILING` (watermark cũ `06:00 <= 06:00`) -> `STALE_WATERMARK_NOT_NEWER` (`can_manual_close=False`)
4. `STILL_FAILING` (sai partition `2026-12-20 != 2026-12-21`) -> `WRONG_PARTITION_EVIDENCE` (`can_manual_close=False`)
5. `PARTIALLY_RECOVERED` (cải thiện nhưng còn ngoài biên SLA) -> `IMPROVED_BUT_OUTSIDE_SLA_OR_BAND` (`can_manual_close=False`)
6. `PENDING_STABILITY` (mới đạt 1/2 kỳ sạch liên tiếp) -> `AWAITING_CONSECUTIVE_CLEAN_PERIODS` (`can_manual_close=False`)
7. `DOWNSTREAM_UNRESOLVED` (còn 1 bảng downstream chưa xác nhận) -> `DOWNSTREAM_IMPACTS_STILL_OPEN` (`can_manual_close=False`)
8. `RECOVERED` (đủ 6 cổng, watermark mới hơn, đủ kỳ ổn định, 0 downstream mở) -> `ALL_RECOVERY_GATES_PASSED` (`can_manual_close=True`, `auto_closed=False`).

---

## 4. Giới hạn còn tồn tại
- Chính sách **TTL hiệu lực bằng chứng đo lại** và **số kỳ ổn định liên tiếp tối thiểu theo Tier** vẫn là tham số cấu hình cần hội đồng vận hành phê duyệt chính thức.
- Cơ chế đóng sự cố vẫn bắt buộc xác nhận thủ công bởi người có thẩm quyền (`Q-59` giữ nguyên trạng thái mở).
