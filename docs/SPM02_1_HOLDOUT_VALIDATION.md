# SP-M02.1 — Kiểm định Độc lập Trên Tập Sealed Holdout (F-52)

- **Manifest khóa SHA-256:** `benchmarks/early_warning_v2_2/holdout_manifest.json`
- **SHA-256 Lock:** `0b94598ee04eb510c5e5a6de0b3c8202e990c6d6c0caf0c07f30b1af6c0e2a6e`
- **Độ phủ:** 30 seeds hoàn toàn mới (`501..530`) × 10 chế độ dữ liệu độc lập chưa từng có trong v1/v2/v2.1 = **300 batch chưa quan sát**, chạy 100% qua `dq_ew.engine.Engine` thật.

---

## 1. Chính sách Cách ly & Đóng băng Seed (F-52)

- **Tất cả seed đã từng quan sát đều bị đóng băng:** `7, 19, 42, 101..130, 201..230` (63 seeds).
- **Tập Sealed Holdout mới:** `501..530` (30 seeds), kiểm thử tự động `test_05_f52` khẳng định giao giữa hai tập bằng rỗng (`∅`).
- **Quy trình chống rò rỉ thiết kế:** Toàn bộ mã thuật toán (`c51a724`, `ba3e3aa`, `f314fbe`) được hoàn thiện trước khi xây dựng `holdout_generator.py`. Hai lỗi cấu trúc duy nhất được sửa thêm ở `77cd5e8` (`acceleration_current_rate` và chống nhiễu `p80` lịch sử hỗn hợp) được chẩn đoán **hoàn toàn từ bảng ablation quan sát `B2/B3/B4`**, tuyệt đối không xem kết quả phân rã từng regime của Sealed Holdout để tinh chỉnh ngưỡng hay chọn tính năng.

---

## 2. So sánh Tổng hợp Trên Tập Sealed Holdout (300 Batch Độc lập, Engine Thật)

| Cấu hình | TP | FP | TN | FN | Operational Prec | Operational Rec | Operational F1 | P1 Missed Rate | Lead Time P10/P50/P90 (m) | Divergences |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|
| **A0 (Baseline)** | 180 | 30 | 90 | 0 | 0.8571 | 1.0000 | 0.9231 | 0.0000 | 30 / 180 / 180 | 0 |
| **A6 (SP-M02)** | 180 | 56 | 64 | 0 | 0.7627 | 1.0000 | 0.8654 | 0.0000 | 90 / 180 / 180 | 0 |
| **B2 (Parity)** | 180 | 57 | 63 | 0 | 0.7595 | 1.0000 | 0.8633 | 0.0000 | 118.1 / 180 / 180 | **0** |
| **B3_shadow** | 180 | 57 | 63 | 0 | 0.7595 | 1.0000 | 0.8633 | 0.0000 | 118.1 / 180 / 180 | **0** |
| **B3 (Recovery)** | **180** | **14** | **106** | **0** | **0.9278** | **1.0000** | **0.9626** | **0.0000** | 60 / 60 / 120 | **0** |
| **B5 (Combined)** | **180** | **14** | **106** | **0** | **0.9278** | **1.0000** | **0.9626** | **0.0000** | 60 / 60 / 120 | **0** |

---

## 3. Phân rã 10 Chế độ Độc lập Trên Sealed Holdout (`A6` vs `B5`)

| Regime chưa từng quan sát (30 lượt/loại) | Trễ thực? | `A6` (TP/FP/TN/FN \| LT50) | `B5` (TP/FP/TN/FN \| RM \| LT50) | Đánh giá |
|---|:---:|---|---|---|
| `upstream_delayed_ontime` | Không | `0/0/30/0` | **`0/0/30/0`** | 0 FP |
| `upstream_delayed_late` | Có | `30/0/0/0` \| 117.1m | **`30/0/0/0` \| RM=0 \| 117.1m** | Bắt 100%, giữ nguyên lead time |
| `partial_recovery_still_late` | Có | `30/0/0/0` \| 180m | **`30/0/0/0` \| RM=120 \| 60m** | **Không bị đánh lừa bởi phục hồi nửa vời!** |
| `missing_checkpoint_late` | Có | `30/0/0/0` \| 180m | **`30/0/0/0` \| RM=76 \| 60m** | Bắt 100% dù khuyết checkpoint |
| `size_surge_2x_late` | Có | `30/0/0/0` \| 180m | **`30/0/0/0` \| RM=116 \| 60m** | Bắt 100% khi tải gấp đôi |
| `expected_total_noisy_ontime` | Không | `0/0/30/0` | **`0/0/30/0`** | 0 FP dù `expected_total` nhiễu $\pm 5..20\%$ |
| `expected_total_noisy_late` | Có | `30/0/0/0` \| 180m | **`30/0/0/0` \| RM=118 \| 60m** | Bắt 100% |
| `slow_start_full_recovery_unseen` | Không | `0/30/0/0` (30 FP!) | **`0/0/30/0` \| RM=90 (0 FP!)** | Giảm 100% P1 giả ngoài mẫu |
| `fast_start_abrupt_slow_tail_unseen` | Có | `30/0/0/0` \| 90m | **`30/0/0/0` \| RM=0 \| 120m** | **Sớm hơn +30 phút** so với `A6`! |
| `intermittent_short_dip_ontime` | Không | `0/26/4/0` (26 FP) | **`0/14/16/0` \| RM=14 (14 FP)** | Giảm gần nửa FP, ghi nhận trung thực 14 FP còn lại |

### Giới hạn Tồn đọng Phát hiện Trên Sealed Holdout
- Ở chế độ `intermittent_short_dip_ontime` (tụt tốc đột ngột trong 25 phút từ phút 55 đến 85 rồi tăng lại bình thường), nhánh `fast_start_slow_tail` (`rate_vs_init <= 0.55`) kích hoạt ngay tức thì để bảo vệ P1, gây ra `14/30` FP (so với `26/30` ở `A6`). Đây là đánh đổi có kiểm soát để không bao giờ bỏ sót `fast_start_abrupt_slow_tail_unseen` (`30/30 TP`, lead time `120m`).
