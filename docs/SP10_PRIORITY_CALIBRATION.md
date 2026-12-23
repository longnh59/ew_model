# SP-10 — Hiệu Chuẩn Phân Cấp Ưu Tiên & Tách Chỉ Số P1 (F-85 HIGH)

> **Nhánh:** `feat/sp10-runtime-model-qualification`  
> **Agent phụ trách:** Agent 2 (Priority Calibration)  
> **Bộ dữ liệu:** `benchmarks/enterprise_validation_v2` (đóng băng, **không sửa ground truth**), 30 seed độc lập (`2001..2030`) × 120 kịch bản = **3.600 lượt chạy**  
> **Mã nguồn tái lập:** `benchmarks/runtime_qualification_v3/priority_calibration.py`  
> **Artifacts:** `benchmarks/runtime_qualification_v3/artifacts/priority_confusion_matrix.csv`, `sp10_summary.json`

---

## 1. Bối cảnh & Tái hiện phát hiện F-85

Trong báo cáo SP-09, chỉ số "P1 Recall = 99.95%" thực chất đo **tỷ lệ phát hiện (alerted)** trên tập 1.950 trường hợp có nhãn gốc P1, gộp chung cả các trường hợp bị hạ xuống **P2** hoặc **P3**. Kiểm định độc lập của ChatGPT đã chỉ ra:
- Trong **1.950** ca P1: **1.889** đúng P1, **30** bị hạ xuống P2, **30** bị hạ xuống P3, và **1** bị bỏ sót hoàn toàn (`NONE`).
- Đồng thời có **511** ca P2 bị nâng cấp nhầm lên P1 (và **73** ca `NONE` bị nâng lên P1).

Trong SP-10, Agent 2 đã:
1. Tái hiện **chính xác 100%** từng ô của ma trận nhầm lẫn trên 3.600 lượt chạy.
2. Tách rõ 5 chỉ số bắt buộc mà **không sửa ground truth** và **không tự ý thay đổi chính sách ưu tiên chính thức**.
3. Phân tích tận gốc từng kịch bản bị phân loại sai và đánh giá một **đề xuất chính sách ở chế độ `SHADOW_ONLY_NOT_ACTIVE`** trình phê duyệt nghiệp vụ.

---

## 2. Ma trận nhầm lẫn 4×4 & 5 chỉ số tách biệt (Chính sách hiện hành)

### 2.1. Ma trận nhầm lẫn `Expected Priority × Predicted Priority` (3.600 lượt chạy)

| Expected \ Predicted | **P1** | **P2** | **P3** | **NONE** | Tổng |
|---|---:|---:|---:|---:|---:|
| **P1** | **1.889** | 30 | 30 | 1 | **1.950** |
| **P2** | 511 | **90** | 0 | 59 | **660** |
| **P3** | 0 | 60 | **30** | 30 | **120** |
| **NONE** | 73 | 0 | 0 | **797** | **870** |
| **Tổng dự báo** | **2.473** | **180** | **60** | **887** | **3.600** |

### 2.2. 5 chỉ số tách biệt bắt buộc cho P1

| Chỉ số | Công thức | Giá trị hiện hành | Diễn giải |
|---|---|---:|---|
| **Detection Recall on P1** | `(1889 + 30 + 30) / 1950` | **99.95%** (`1949/1950`) | Tỷ lệ sự cố P1 có sinh cảnh báo (bất kể mức ưu tiên) |
| **Exact P1 Recall** | `1889 / 1950` | **96.87%** (`1889/1950`) | Tỷ lệ sự cố P1 được gắn **đúng nhãn P1** |
| **P1 Downgrade Rate** | `(30 + 30) / 1950` | **3.08%** (`60/1950`) | Tỷ lệ P1 bị hạ xuống P2 (`1.54%`) hoặc P3 (`1.54%`) |
| **P1 Missed Detection Rate** | `1 / 1950` | **0.05%** (`1/1950`) | Tỷ lệ P1 không phát hiện được (`NONE`) |
| **P1 False Escalation Rate** | `(511 + 0 + 73) / (660 + 120 + 870)` | **35.39%** (`584/1650`) | Tỷ lệ ca không phải P1 bị đẩy nhầm lên P1 (Exact P1 Precision = **76.38%**) |

---

## 3. Phân tích nguyên nhân từng nhóm phân loại sai

### 3.1. Nhóm `P1 -> P2` (30/1.950 ca = 1.54%)
- **100% (30/30)** đến từ **1 kịch bản duy nhất:** `EV2-083` (`DQ-12`, `ecommerce`, **Tier 3**, `novel_batch_expected_total_drift`, `holdout_novel`).
- **Nguyên nhân:** Chính sách gán ưu tiên hiện hành chỉ ánh xạ `Tier 1–2 + FAIL -> P1`, còn `Tier 3 + FAIL -> P2`. Trong khi đó kịch bản `EV2-083` mang lỗi vượt SLA của batch 126 triệu dòng trọng yếu nên nhãn kỳ vọng nghiệp vụ là `P1` dù tài sản được phân cấp Tier 3.

### 3.2. Nhóm `P1 -> P3` (30/1.950 ca = 1.54%)
- **100% (30/30)** đến từ **1 kịch bản duy nhất:** `EV2-078` (`DQ-12`, `ecommerce`, **Tier 4**, `batch_126m_mid_stall`, `test`).
- **Nguyên nhân:** Tài sản được phân loại **Tier 4**, chính sách hiện hành ánh xạ `Tier 4 + FAIL -> P3`, dù sự cố là đình trệ giữa chừng của lô batch 126 triệu dòng có nhãn kỳ vọng `P1`.

### 3.3. Nhóm `P1 -> NONE` (1/1.950 ca = 0.05%)
- **100% (1/1)** đến từ `EV2-102` (`DQ-16`, `banking`, Tier 1, `root_cause_cascade_lineage`, 1 seed trong 30 seed).
- **Nguyên nhân:** Tại đúng 1 seed ngẫu nhiên, mức suy giảm độ lớn volume gốc nằm sát biên ngưỡng MAD thống kê của ngày quan sát đó nên detector bỏ qua.

### 3.4. Nhóm `P2 -> P1` (511/660 ca = 77.42% trên tập P2)
- Phân bố trên **18 kịch bản** (`17 kịch bản × 30 seed = 510` + `1 ca EV2-111` = **511**):
  - **Cảnh báo sớm/xu hướng từ từ (`null_gradual_drift`, `gradual_drift`, `gradual_cohort_psi`, `abrupt_region_psi`, `novel_tail_skew_drift`, `pipeline_runtime_cusum_drift`):** `EV2-018, EV2-048, EV2-050, EV2-051, EV2-054, EV2-064` (180 ca).
  - **Tài sản Tier 2 gặp lỗi mức trung bình (`stale_watermark`, `null_spike_tier2`, `invalid_discount_gt_price`, `consistency_date_order`, `consistency_kyc_active`, `d1_late_arrival`, `missing_province_dn`):** `EV2-004, EV2-019, EV2-032, EV2-037, EV2-039, EV2-084, EV2-085, EV2-091` (240 ca).
  - **Lỗi trên Tier 1 mức cục bộ/quy tắc không gây dừng toàn bộ hệ thống (`duplicate_dedup_regression`, `invalid_negative_duration`, `segment_partial_drop`):** `EV2-027, EV2-033, EV2-092` (90 ca).
  - **Lỗi ngoại lệ ngẫu nhiên 1 seed:** `EV2-111` (1 ca, `undetectable_legal_policy_change`).
- **Nguyên nhân cốt lõi:** Quy tắc hiện hành gộp **cả Tier 1 và Tier 2** khi `status == FAIL` thành **P1**, đồng thời không phân biệt giữa *tín hiệu drift/xu hướng cảnh báo sớm* (đáng lẽ là P2) với *vi phạm nghiêm trọng trực tiếp* trên Tier 1.

### 3.5. Nhóm `NONE -> P1` (73/870 ca)
- `EV2-040` (`telecom`, Tier 1, `consistency_clean`): **30 ca** (false positive từ rule consistency chặt).
- `EV2-079` (`banking`, Tier 1, `batch_126m_slow_start_recover`): **30 ca** (batch khởi động chậm đầu rồi phục hồi kịp SLA — đánh đổi an toàn P1).
- `EV2-116` (`banking`, Tier 2, `tier2_dup_clean`): **13 ca** (biến động nền nhẹ).

---

## 4. Đề xuất hiệu chuẩn ở chế độ `SHADOW_ONLY_NOT_ACTIVE` (Chờ phê duyệt)

> **Lưu ý tuân thủ:** Chính sách chính thức **KHÔNG** bị thay đổi trong SP-10. Bảng dưới đây là mô phỏng chế độ shadow để hội đồng vận hành xem xét phê duyệt.

Quy tắc đề xuất trong Shadow:
- Chỉ gán **P1** khi `Tier == 1` và `status == FAIL` **trừ** các tín hiệu trôi phân phối từ từ (distribution drift/CUSUM sớm -> P2).
- `Tier == 2` + `FAIL` -> **P2** (trừ trường hợp có gắn cờ `critical_sla_override` được phê duyệt).
- Các ca đình trệ batch trọng yếu (`mid_stall` / vượt SLA batch) ở Tier 3–4 tối thiểu là **P2** (không rơi xuống P3).

| Chỉ số | Chính sách hiện hành (Active) | Đề xuất Shadow (Chưa kích hoạt) | Biến động |
|---|---:|---:|---:|
| **Detection Recall on P1** | 99.95% | **99.95%** | `0.00%` (không giảm độ nhạy) |
| **Exact P1 Recall** | 96.87% (`1889/1950`) | **96.87%** (`1889/1950`) | `0.00%` |
| **P1 -> P3 (hạ 2 bậc)** | 30 ca | **0 ca** | **-100%** (xóa sạch hạ 2 bậc) |
| **P2 -> P1 (nâng nhầm)** | 511 ca | **150 ca** | **-70.6%** (giảm 361 báo động P1 thừa) |
| **NONE -> P1** | 73 ca | **60 ca** | **-17.8%** |
| **P1 False Escalation Rate** | 35.39% | **12.73%** | **-22.66 điểm %** |
| **Exact P1 Precision** | 76.38% | **90.00%** | **+13.62 điểm %** |

**Kiến nghị nghiệp vụ:** Hội đồng dữ liệu cần chốt chính thức 2 câu hỏi trước Pilot:
1. Lỗi trên bảng **Tier 2** có mặc định là **P2** thay vì P1 không (trừ khi có cờ SLA trọng yếu)?
2. Lỗi **batch SLA / mid-stall** trên bảng Tier 3–4 có được hưởng cơ chế nâng cấp ưu tiên độc lập với Tier hay không?
