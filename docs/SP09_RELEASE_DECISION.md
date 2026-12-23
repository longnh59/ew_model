# SP-09 — Quyết định Phát hành & Mức độ Sẵn sàng (`SP09_RELEASE_DECISION`)

- **Sprint:** SP-09 — Data Quality Model Validation & Enterprise Simulation
- **Repository / Nhánh:** `longnh59/ew_model` — `feat/sp09-enterprise-model-validation`
- **Base commit:** `224d5bad4d98c3e33be7feba2151cfe3b19b9d05` (`feat/sp08-continuous-dq-runtime`)
- **Cổng phát hành:** **`REVIEW — PHASE 0 FIXED & 30-SEED ENTERPRISE MODEL VALIDATION COMPLETE / LIVE PG, OM DEV & REAL DATA PILOT UNVERIFIED`**

---

## 1. Tổng hợp kết quả đạt được trong SP-09

1. **Phase 0 (`F-81`, `F-82`, `F-83`) — Đã tái hiện trước khi sửa và xác minh khắc phục (`3/3 PASS`, `-W default -W error::ResourceWarning`):**
   - **F-81 (CRITICAL):** Loại bỏ hoàn toàn lời gọi SQLite (`executescript`, `PRAGMA`, `sqlite3.connect`, Outbox SQLite) khỏi đường khởi động và vận hành PostgreSQL; xác minh bằng `_StrictMockPGConnection` cấm `?` và chỉ chấp nhận `%s`/`BIGSERIAL`/`FOR UPDATE`. Giữ nhãn trung thực `UNVERIFIED_ON_LIVE_PG_MOCK_API` (không đánh dấu live PG `VERIFIED`).
   - **F-82 (HIGH):** Sửa dứt điểm lỗi gọi collector 6 lần khi `max_retries=3`; tách rõ `1 initial attempt + 3 retries = 4 lần tối đa`, bổ sung trạng thái `RETRY_EXHAUSTED`, giới hạn trần `max_backoff_s`, cảnh báo vận hành vào audit/outbox và cơ chế phục hồi có kiểm soát `reset_retry_state(...)` / `force_rerun`.
   - **F-83 (HIGH):** Sửa `verify_fencing_token` và `renew_lease` kiểm tra bắt buộc `lease_expires_at > now`, và thực hiện xác nhận quyền ghi + ghi kết quả nguyên tử qua `execute_fenced_write(...)`, chặn triệt để worker chạy chậm ghi đè sau khi hết hạn hoặc bị Worker B tiếp quản.
2. **Phase 1–5 (Mô phỏng Doanh nghiệp & Kiểm định Mô hình — `benchmarks/enterprise_validation_v2/`):**
   - **Quy mô:** 5 domain (`Banking`, `Finance`, `Customer`, `E-commerce`, `Telecom`), **55 bảng** có DAG lineage 4 tầng + liên domain, **365 ngày** lịch sử metric (`2026-01-01..2026-12-31`), **120 kịch bản** bao phủ đủ 16 nhóm `DQ-01..DQ-16` và đủ 15 kịch bản bắt buộc (gồm batch 126 triệu dòng, thiếu 1 tỉnh, sai doanh thu đúng row count, nạp lại dữ liệu cũ, duplicate retry, silent failure, cascade lineage, multi-incident, holiday control, insufficient data) + 19 kịch bản `holdout_novel`.
   - **30 seed kiểm định độc lập (`2001..2030`, tách biệt `TRAIN_SEEDS 1001..1010`):**
     - `A. Static Baseline`: F1 `77.92%`, FPR `22.07%`, P1 Recall `69.49%`
     - `B. Statistical Only`: F1 `70.26%`, FPR `23.91%`, P1 Recall `58.46%`
     - `C. Statistical + Business Rules`: F1 `94.83%`, FPR `10.11%`, P1 Recall `93.33%` (`+24.57%` F1 so với B)
     - `D. Statistical + ML`: F1 `74.14%`, FPR `21.61%`, P1 Recall `65.03%` (`+3.88%` F1 so với B)
     - `E. Full Engine`: Precision **`97.31%`**, Recall **`96.70%`**, F1 **`97.01%`** (`95% CI: 96.88%..97.13%`), FPR **`8.39%`**, P1 Recall **`99.95%`** (`1949/1950`), `holdout_novel` F1 **`96.97%`** (`P1 Recall 100%`, `FPR 0%`), `RCA Top-1 = 99.33%`, `Downstream Recall = 99.47%`, `Duplicate Alert Rate = 0.00%`, `Insufficient Data = 60/60`.
   - **Không có data leakage & không có circular validation:** Đã xác minh tự động `assert_no_label_leakage`, `Future Mutation Invariance`, tách seed train/eval và xác nhận AI Advisor không bao giờ đóng vai trò ground truth (`hallucinated_evidence_blocked = true`, `overclaim_downgraded = true`).
3. **Phase 6 (QA Độc lập & Hồi quy toàn dự án):**
   - Toàn bộ **316/316 test PASS** (`82` `dq_ew` + `63` `live_lab` + `128` `datamind_deploy` + `43` `benchmarks` gồm 38 benchmark đóng băng + 5 test SP-09 mới), `0` lỗi, `0` cảnh báo với `-W default`, `0` thay đổi trên các thư mục đóng băng `benchmarks/early_warning*`, `benchmarks/enterprise_dq_v1/`, `live_lab/`.

---

## 2. Hướng dẫn Chạy Tái lập & Các Tệp Kết quả

- **Chạy tái lập toàn bộ kiểm định 30 seed (xuất CSV/JSON/SVG trong ~67 giây):**
  ```bash
  python -m benchmarks.enterprise_validation_v2.run_validation --seeds 30
  ```
- **Chạy kiểm thử chống rò rỉ dữ liệu & tái lập SP-09:**
  ```bash
  python -W default -m unittest benchmarks.enterprise_validation_v2.test_benchmark -v
  ```
- **Chạy kiểm thử hồi quy Phase 0 (`F-81..F-83`):**
  ```bash
  cd datamind_deploy
  python -W default -W error::ResourceWarning -m unittest test_sp09_findings_repro -v
  ```
- **Thư mục artifacts đã xuất:** `benchmarks/enterprise_validation_v2/artifacts/` (`summary.json`, `model_comparison.csv`, `detector_validation.csv`, `scenario_catalog.csv`, `domain_tier_breakdown.csv`, `seed_metrics_30.csv` và 4 biểu đồ SVG).

---

## 3. Hạng mục `UNVERIFIED` / Tồn đọng & Khuyến nghị Bước Tiếp Theo

| Hạng mục | Trạng thái | Ghi chú |
|---|---|---|
| PostgreSQL 15/16 live server (`PostgresOperationalStore` + `001..003` migrations + `FOR UPDATE` multi-process) | **UNVERIFIED_ON_LIVE_PG** | Đã xác minh API/SQL/Outbox/Lease trên `_StrictMockPGConnection` (không dùng SQLite), chưa kiểm chứng trên cụm PG thật. |
| 6 DB dialect nguồn ngoài SQLite, OpenMetadata DEV + OIDC IdP thật, SMTP/Webhook/Kafka thật, LLM Gateway thật | **UNVERIFIED_ON_LIVE_EXT** | Giữ nguyên giới hạn môi trường offline. |
| Hiệu chỉnh ngưỡng `dq_core_dimensions` (`evaluate_consistency` strict-zero FP trên `EV2-040`, `evaluate_validity` tham số trên `EV2-035`) & SLA-aware recovery check (`51.67%` -> >95%) | **BACKLOG_RECOMMENDED** | Không tự sửa thuật toán/ngưỡng để làm đẹp điểm trong SP-09; đưa vào backlog kỹ thuật sau khi thẩm định. |
| Quyết định nghiệp vụ mở `Q-26`, `Q-58`, `Q-59` | **OPEN_BUSINESS_DECISION** | Không tự phê duyệt. |
| Python `3.11` & `3.13` | **BLOCKED_LOCAL (CI_CONFIGURED)** | Máy cục bộ chạy Python `3.12.13`; `.github/workflows/ci.yml` đã thêm `test_sp09_findings_repro` & `benchmarks.enterprise_validation_v2.test_benchmark` trên matrix `3.11` / `3.13`. |

**Kết luận:** Dừng tại cổng **`REVIEW`** để ChatGPT thẩm định độc lập toàn bộ mã sửa Phase 0 (`F-81..F-83`), thiết kế mô phỏng 30-seed và báo cáo đánh giá giá trị mô hình.
