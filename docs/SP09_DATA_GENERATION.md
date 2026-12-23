# SP-09 — Thiết kế Bộ dữ liệu Mô phỏng Doanh nghiệp (`SP09_DATA_GENERATION`)

- **Mô-đun nguồn:** `benchmarks/enterprise_validation_v2/topology.py` và `benchmarks/enterprise_validation_v2/injector.py`
- **Nguyên tắc:** 100% dữ liệu tổng hợp (không dùng dữ liệu doanh nghiệp thật), tất định theo seed, tách biệt hoàn toàn giữa hạt giống huấn luyện (`TRAIN_SEEDS = 1001..1010`) và hạt giống kiểm định độc lập (`EVAL_SEEDS = 2001..2030`, 30 seed).

---

## 1. Quy mô & Cấu trúc Đồ thị Lineage (5 Domain, 55 Bảng, 4 Tầng)

| Domain | Số bảng | Cấu trúc tầng dữ liệu | Mùa vụ đặc trưng | Tăng trưởng năm | Độ nhạy ngày lễ |
|---|---:|---|---|---:|---:|
| **Banking** | 11 | `raw_core_txn`, `raw_card_auth`, `raw_loan_account`, `raw_fx_rates` -> `stg_*` -> `core_payment_ledger`, `core_credit_exposure` -> `mart_daily_liquidity` -> `rpt_sbv_regulatory` | Cao điểm T2–T6, cuối tháng `+28%`, cuối tuần `-24%` | +16% | 0.85 |
| **Finance** | 11 | `raw_gl_journal`, `raw_ap_invoices`, `raw_ar_receipts`, `raw_cost_center` -> `stg_*` -> `core_general_ledger`, `core_revenue_recon` -> `mart_pnl_daily` -> `rpt_cfo_executive` | Chốt sổ cuối tháng `+45%`, cuối quý nhân thêm `+8%` | +14% | 0.90 |
| **Customer** | 11 | `raw_crm_profile`, `raw_kyc_documents`, `raw_consent_log`, `raw_province_dim` -> `stg_*` -> `core_customer_golden`, `core_customer_360` -> `mart_segment_cohort` -> `rpt_churn_risk` | Ổn định trong tuần, giảm nhẹ cuối tuần `-13%` | +18% | 0.70 |
| **E-commerce** | 11 | `raw_orders`, `raw_order_items`, `raw_payment_gateway`, `raw_clickstream` -> `stg_*` -> `core_order_revenue`, `core_funnel_sessions` -> `mart_gmv_province` -> `rpt_commercial_kpi` | Cao điểm T6–CN (`+12%`), siêu sale (`11/11` `+65%`, `12/12` `+58%`) | +24% | 0.60 |
| **Telecom** | 11 | `raw_cdr_voice`, `raw_cdr_data`, `raw_topup_recharge`, `raw_cell_tower_kpi` -> `stg_*` -> `core_billing_revenue`, `core_subscriber_usage` -> `mart_arpu_region` -> `rpt_network_sla` | Dao động tuần hẹp (`0.94..1.04`), cuối tháng `+18%` | +12% | 0.45 |
| **Tổng** | **55** | **Đồ thị DAG không chu trình, có liên kết liên domain** (Customer -> Banking/E-commerce/Telecom; Banking/E-commerce/Telecom -> Finance GL & Revenue Recon) | **365 ngày (`2026-01-01` .. `2026-12-31`)** | — | — |

---

## 2. Cơ chế Sinh Tín hiệu Nền 365 Ngày

Mỗi bảng trong 55 bảng được sinh 10 chuỗi quan sát song song theo thứ tự topo (`raw -> stg -> core -> mart -> rpt`):
1. `row_count`: kết hợp `growth_mult × weekday_mult × monthly_sin × eom/eoq_boost × holiday/event_mult × domain_shock × local_noise`, đồng thời kế thừa `28%` biến động tương đối từ các bảng `upstream` (tạo tương quan nghiệp vụ thực giữa upstream và downstream).
2. `revenue`: tỷ lệ thuận với `row_count` kèm nhiễu biên `±1.2%` (dùng cho đối soát tài chính & phát hiện lệch doanh thu khi `row_count` giữ nguyên).
3. `null_rate` (~1.5% ± 0.22%), `dup_rate` (~0.04%), `fk_orphan_rate` (~0.06%), `freshness_delay_min` (~12 phút + 4 phút vào cuối tháng), `pipeline_runtime_min` (~32 phút), `storage_gb` (tăng lũy tiến có nhiễu).
4. `province_shares` (10 tỉnh thành: Hà Nội, TP.HCM, Đà Nẵng, Hải Phòng, Cần Thơ, Bình Dương, Đồng Nai, Nghệ An, Thanh Hóa, Lào Cai) và `channel_shares` (5 kênh: `MOBILE_APP`, `WEB`, `POS`, `BRANCH`, `PARTNER_API`).
5. **Thiếu dữ liệu ngẫu nhiên (MCAR):** ~1.2% số ngày trên bảng Tier >= 2 có giá trị `None` (giữ nguyên mốc lịch để kiểm tra Holt-Winters & STL căn lịch ngày thực không bị lệch pha).
6. **Lịch ngày lễ & sự kiện Việt Nam 2026:** Tết Dương lịch `01/01`, Tết Nguyên đán `16–20/02`, Giỗ Tổ `26/04`, `30/04–01/05`, Quốc khánh `02/09`, và các sự kiện thương mại `08/03`, `06/06`, `09/09`, `20/10`, `11/11`, Black Friday `27/11`, `12/12`.

---

## 3. Phân chia Thời gian & Cơ chế Chống Data Leakage

| Tập dữ liệu | Khung ngày (365 ngày) | Khoảng ngày lịch | Mục đích sử dụng |
|---|---|---|---|
| `train` | Ngày `0..179` (180 ngày) | `2026-01-01` .. `2026-06-29` | Huấn luyện `MLEtaPredictor` và `AlertClassifier` trên `TRAIN_SEEDS` (`1001..1010`). |
| `validation` | Ngày `180..239` (60 ngày) | `2026-06-30` .. `2026-08-28` | Cửa sổ lịch sử nền liền trước tập kiểm định (walk-forward strictly causal). |
| `test` | Ngày `240..329` (90 ngày) | `2026-08-29` .. `2026-11-26` | 101 kịch bản kiểm định chính trên 30 `EVAL_SEEDS` (`2001..2030`). |
| `holdout_novel` | Ngày `330..364` (35 ngày) | `2026-11-27` .. `2026-12-31` | 19 kịch bản lỗi mới / tổ hợp mới chưa từng xuất hiện khi thiết kế (`novel_*`). |

### Hàng rào chống rò rỉ dữ liệu (đã có test tự động `test_03`)
- Hàm `strip_ground_truth_for_detector` và `assert_no_label_leakage` trong `injector.py` cấm tuyệt đối 16 khóa đáp án (`ground_truth`, `is_anomaly`, `fault_family`, `onset_time`, `scenario_id`, `expected_priority`, `root_cause_asset`, ...) xuất hiện ở bất kỳ tầng lồng nhau nào trong đầu vào detector.
- Lịch sử cấp cho detector chỉ gồm các điểm `<= t_onset - 1`; kiểm thử `Future Mutation Invariance` chứng minh thay đổi toàn bộ dữ liệu sau `t_onset` thành `999,999,999` không làm thay đổi dù 1 bit đầu ra tại `t_onset`.
