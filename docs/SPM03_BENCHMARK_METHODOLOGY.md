# SP-M03 — Phương pháp luận Benchmark v2.3 & Kiểm định Parity (Agent 5 — F-55)

- **Thư mục benchmark mới:** `benchmarks/early_warning_v2_3/`
- **Benchmark đóng băng (bất biến 100%):** `early_warning/` (v1), `early_warning_v2/` (v2), `early_warning_v2_1/` (v2.1), `early_warning_v2_2/` (v2.2).

---

## 1. Khắc phục F-55: Bộ Kiểm toán Parity Theo Khóa Ổn định (`parity.py`)

- **Lỗi gốc F-55 (`benchmarks/early_warning_v2_2/runner.py:359-361`):** Vòng lặp dùng `if idx < len(res_rows):` nên khi Engine mất checkpoint cuối (`6` dòng thay vì `7`), `parity_divergences` vẫn bằng `0`!
- **Giải pháp (`benchmarks/early_warning_v2_3/parity.py`):** So sánh theo khóa ổn định `batch_id|collected_at|run_id|retry_attempt`, kiểm tra tường minh:
  - Tổng số checkpoint (`checkpoint_count_mismatch`)
  - Checkpoint thiếu ở đầu, giữa hoặc cuối (`missing_checkpoint`)
  - Checkpoint thừa (`unexpected_checkpoint`)
  - Checkpoint trùng (`duplicate_checkpoint`)
  - Sai thứ tự thời gian (`out_of_order_checkpoints`)
  - Lệch từng trường (`batch_id`, `collected_at`, `status`, `severity`, `priority`, `reason_code`)
  - Lệch tầng vận hành (`incident_created`, `incident_priority`, `notification_created`, `delivery_confirmed`, `delivery_state`).
- **Kiểm thử hồi quy (`test_01_f55`):** Chủ động tiêm đủ 7 dạng lỗi (mất cuối, mất đầu, mất giữa, thừa, trùng, đảo thứ tự, lệch delivery) $\rightarrow$ phát hiện **100%**.

---

## 2. Năm Bộ Dữ liệu Đánh giá Độc lập (Chạy 100% qua `dq_ew.engine.Engine` Thật)

| Bộ dữ liệu | Quy mô | Vai trò kiểm định |
|---|---|---|
| **A. Frozen Observed** | 420 batch (`101..130, 201..230`, 7 archetype) | Đối chiếu trực tiếp với baseline `B5` (SP-M02.1) & ablation `C0..C5` |
| **B. Regression Holdout** | 300 batch (`501..530`, 10 regime) | Tập đã quan sát ở SP-M02.1 — **chỉ dùng làm hồi quy, không gọi là unseen holdout** |
| **C. Expected Total Stress** | 9 mức sai số `-30%..+30%` × 105 batch (có lịch sử + tách riêng **single-source-only**) | Đánh giá trực diện F-53 trên cả hai phía ước lượng thiếu và thừa |
| **D. Operational Stress** | 13 kịch bản vận hành thực tế | Restart, retry, counter reset, out-of-order, missing/duplicate cp, source unavailable, late metadata, multi-run, multi-partition, midnight, incomplete data, job failed |
| **E. New Sealed Holdout** | **360 batch mới** (`701..730`, 12 regime × 30 seeds) | Giao với 93 seed cũ bằng `∅`; khóa trước bằng 7 mã SHA-256 trong `holdout_manifest.json` |

---

## 3. Khóa SHA-256 Tập New Sealed Holdout (`holdout_manifest.json`)

- **Overall Manifest SHA-256:** `68c977512788d2f080fa06a7fe3cac77f60f41d4a7d8b10574aab5ebdd1023ec`
- **7 thành phần khóa riêng:**
  - `generator_source_sha256`: `ede28590d01fcc259d740c2740cdbd848b57f708a645aedeb1693d7737bb4437`
  - `dataset_spec_sha256`: `fe46e9448fd8570556731da6c96d3e6a7289a6439cd19a1c35a84ae5ee203f66`
  - `seed_list_sha256`: `a3744dbd0fa4d35a030833f4e79f1001466da0388b091d5cf98f0241ac4e203c`
  - `generated_batches_sha256`: `0b381f880c6677393f075e369bc807507b1c38e6e017399547dd1325f417824f`
  - `ground_truth_sha256`: `cf5e1013ef3d8a09870cf68f0b4dce3729e8a3ed49653a9c103befa0fc896409`
  - `candidate_config_sha256`: `20b78c61b61085ef0ed9f49c5595511bd36f1a18627d2521e6ae50569d7e54ae`
  - `scoring_methodology_sha256`: `f58d15c39e0df778e4faced23c3b384ac811d8bcb73ba446cab4b70b342f99fa`

---

## 4. Kiểm chứng Online Replay vs Batch Replay

`run_online_vs_batch_replay_check()` nạp từng checkpoint một và gọi `eng.replay(now=cp_ts)` ngay tại thời điểm checkpoint, so sánh từng mốc với batch `eng.replay()`: **`checkpoints_checked = 7`, `parity_ok = True`, `divergence_count = 0`** (khẳng định 0 rò rỉ từ checkpoint tương lai).
