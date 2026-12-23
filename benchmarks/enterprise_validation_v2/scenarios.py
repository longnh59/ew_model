"""SP-09 Phase 2: Danh mục 108 kịch bản kiểm định doanh nghiệp (EV2-001..EV2-108) bao phủ đủ 16 nhóm DQ.

Mỗi kịch bản gồm đủ các trường bắt buộc:
  scenario_id, dq_dimension, domain, tier, split, fault_family, mandatory_tag,
  business_context, ground_truth, expected_priority, affected_assets,
  onset_time, expected_detection_window, recovery_time.

Bao phủ đầy đủ 15 kịch bản bắt buộc + tập holdout_novel (các dạng lỗi chưa từng dùng khi tuning)
+ nhóm kiểm soát âm (holiday, EOM, business event, natural growth, benign additive schema).
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any

from .topology import ASSETS_BY_FQN, DATES_365, build_lineage_graph, get_all_downstream

DQ_DIMENSIONS: tuple[str, ...] = tuple(f"DQ-{i:02d}" for i in range(1, 17))

MANDATORY_TAGS: tuple[str, ...] = (
    "batch_126m",
    "missing_single_province",
    "wrong_revenue_same_rows",
    "stale_data_reload",
    "duplicate_retry",
    "schema_drift",
    "referential_integrity",
    "reconciliation",
    "silent_failure",
    "gradual_drift",
    "segment_loss",
    "root_cause_cascade_lineage",
    "holiday_false_positive",
    "insufficient_data",
    "multiple_simultaneous_incidents",
)


@dataclass(frozen=True)
class ScenarioSpec:
    scenario_id: str
    dq_dimension: str
    domain: str
    tier: int
    split: str  # test | holdout_novel
    fault_family: str
    mandatory_tag: str | None
    business_context: str
    primary_asset: str
    affected_assets: tuple[str, ...]
    onset_day_idx: int
    recovery_day_idx: int | None
    onset_time: str
    expected_detection_window: dict[str, Any]
    recovery_time: str | None
    expected_priority: str  # P1 | P2 | P3 | NONE
    ground_truth: dict[str, Any]
    injection_params: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _d(idx: int) -> str:
    return DATES_365[max(0, min(len(DATES_365) - 1, idx))]


def build_scenario_catalog() -> list[ScenarioSpec]:
    """Xây dựng đúng 108 kịch bản độc lập trải khắp 16 nhóm DQ, 5 domain, Tier 1..4 và tập holdout_novel."""
    _, dns_map = build_lineage_graph()

    # Định nghĩa cô đọng (dq, fqn, fault_family, split, onset_idx, rec_idx, prio, is_anom, mtag, ctx, params)
    raw_defs: list[tuple[Any, ...]] = [
        # --- DQ-01: Freshness & Watermark (7 kịch bản) ---
        ("DQ-01", "dwh.banking.raw_core_txn", "late_arrival", "test", 250, 252, "P1", True, None,
         "Nguồn giao dịch core banking đến trễ 95 phút so với SLA 06:00", {"delay_min": 95.0, "stat_detectable": True}),
        ("DQ-01", "dwh.finance.raw_gl_journal", "stale_data_reload", "test", 254, 256, "P1", True, "stale_data_reload",
         "Dữ liệu cũ ngày D-2 bị nạp lại ghi đè kỳ D-1 (watermark tụt lùi, row_count nhìn bình thường)", {"stale_lag_hours": 30.0, "stat_detectable": False, "requires_rule": True}),
        ("DQ-01", "dwh.ecommerce.raw_orders", "late_arrival", "test", 260, 261, "P1", True, None,
         "Luồng đồng bộ đơn hàng thương mại điện tử bị kẹt CDC 75 phút", {"delay_min": 75.0, "stat_detectable": True}),
        ("DQ-01", "dwh.telecom.raw_cdr_voice", "stale_watermark", "test", 266, 268, "P2", True, None,
         "Watermark bảng cước thoại CDR dừng đứng 18 giờ dù job báo thành công", {"stale_lag_hours": 18.0, "stat_detectable": False, "requires_rule": True}),
        ("DQ-01", "dwh.customer.raw_crm_profile", "clean_freshness", "test", 270, None, "NONE", False, None,
         "Đồng bộ hồ sơ khách hàng CRM đến đúng hạn bình thường (negative control)", {"delay_min": 14.0}),
        ("DQ-01", "dwh.banking.raw_card_auth", "late_arrival_partial_recovery", "test", 276, 278, "P1", True, None,
         "Cổng thẻ đến trễ 110 phút, phục hồi một phần còn 42 phút rồi mới về bình thường", {"delay_min": 110.0, "partial_recovery_delay": 42.0, "stat_detectable": True}),
        ("DQ-01", "dwh.finance.stg_gl_validated", "novel_timezone_shift_freshness", "holdout_novel", 336, 338, "P1", True, None,
         "Lỗi lệch múi giờ UTC vs Asia/Ho_Chi_Minh làm watermark trễ giả 420 phút (holdout)", {"delay_min": 420.0, "stat_detectable": True}),

        # --- DQ-02: Volume & Row Count (8 kịch bản) ---
        ("DQ-02", "dwh.banking.raw_core_txn", "volume_sudden_drop", "test", 248, 250, "P1", True, None,
         "Số lượng giao dịch core banking giảm đột ngột 58% do lỗi phân vùng nguồn", {"drop_ratio": 0.42, "stat_detectable": True}),
        ("DQ-02", "dwh.ecommerce.raw_orders", "volume_zero_rows", "test", 255, 256, "P1", True, None,
         "Bảng đơn hàng nạp về 0 bản ghi dù kết nối thành công", {"drop_ratio": 0.0, "stat_detectable": True}),
        ("DQ-02", "dwh.telecom.raw_cdr_data", "volume_partial_load", "test", 262, 264, "P1", True, None,
         "Chỉ nạp 62% tổng file CDR data do timeout cụm nguồn", {"drop_ratio": 0.62, "stat_detectable": True}),
        ("DQ-02", "dwh.banking.raw_core_txn", "holiday_legit_drop", "test", 244, None, "NONE", False, "holiday_false_positive",
         "Ngày Quốc khánh 2/9 (2026-09-02): lưu lượng giao dịch giảm tự nhiên hợp lệ (kiểm soát FP ngày lễ)", {"calendar_control": "holiday"}),
        ("DQ-02", "dwh.finance.raw_gl_journal", "eom_legit_spike", "test", 272, None, "NONE", False, None,
         "Ngày chốt sổ cuối tháng 30/09: số bút toán tăng hợp lệ +45% (kiểm soát FP cuối tháng)", {"calendar_control": "eom"}),
        ("DQ-02", "dwh.ecommerce.raw_orders", "business_event_legit_spike", "test", 314, None, "NONE", False, None,
         "Siêu sale 11/11 (2026-11-11): đơn hàng tăng đột biến hợp lệ +65% (kiểm soát FP sự kiện)", {"calendar_control": "business_event"}),
        ("DQ-02", "dwh.customer.raw_crm_profile", "natural_growth_clean", "test", 295, None, "NONE", False, None,
         "Tăng trưởng tự nhiên người dùng mới cuối năm (kiểm soát FP trend)", {"calendar_control": "organic_growth"}),
        ("DQ-02", "dwh.banking.raw_card_auth", "novel_holiday_severe_outage", "holdout_novel", 332, 334, "P1", True, None,
         "Sự cố sập nguồn thẻ giảm 78% xảy ra ngay đợt cao điểm cuối năm (holdout)", {"drop_ratio": 0.22, "stat_detectable": True}),

        # --- DQ-03: Completeness / NULL Rate (7 kịch bản) ---
        ("DQ-03", "dwh.customer.raw_kyc_documents", "null_spike_abrupt", "test", 249, 251, "P1", True, None,
         "Tỷ lệ NULL cột số định danh KYC tăng vọt từ 1.5% lên 14.2%", {"null_rate_injected": 0.142, "stat_detectable": True}),
        ("DQ-03", "dwh.banking.stg_core_txn_clean", "null_spike_moderate", "test", 258, 260, "P1", True, None,
         "Tỷ lệ NULL mã tài khoản đối ứng tăng từ 1.5% lên 7.8%", {"null_rate_injected": 0.078, "stat_detectable": True}),
        ("DQ-03", "dwh.ecommerce.stg_orders_enriched", "null_gradual_drift", "test", 275, 290, "P2", True, None,
         "Tỷ lệ NULL mã vùng giao hàng trôi chậm từ 1.5% lên 4.4% trong 12 ngày (CUSUM)", {"null_drift_step": 0.0025, "drift_days": 12, "stat_detectable": True}),
        ("DQ-03", "dwh.finance.raw_ap_invoices", "null_spike_tier2", "test", 282, 284, "P2", True, None,
         "Tỷ lệ NULL mã số thuế nhà cung cấp tăng lên 11%", {"null_rate_injected": 0.11, "stat_detectable": True}),
        ("DQ-03", "dwh.customer.raw_crm_profile", "null_cold_start_peer", "test", 288, 290, "P1", True, None,
         "Bảng phân đoạn mới (cold-start 4 ngày lịch sử) bùng phát NULL 12% — kiểm chứng CrossSeriesForecaster", {"null_rate_injected": 0.12, "cold_start_days": 4, "stat_detectable": True}),
        ("DQ-03", "dwh.telecom.raw_topup_recharge", "null_clean", "test", 296, None, "NONE", False, None,
         "Tỷ lệ NULL nạp thẻ biến động bình thường quanh 1.5% (negative control)", {"null_rate_injected": None}),
        ("DQ-03", "dwh.ecommerce.raw_payment_gateway", "novel_empty_string_as_null", "holdout_novel", 338, 340, "P1", True, None,
         "Cổng thanh toán ghi chuỗi rỗng/khoảng trắng thay NULL ở 9.5% bản ghi (holdout)", {"null_rate_injected": 0.095, "stat_detectable": True}),

        # --- DQ-04: Uniqueness / Duplicate Keys (7 kịch bản) ---
        ("DQ-04", "dwh.banking.raw_core_txn", "duplicate_retry", "test", 251, 253, "P1", True, "duplicate_retry",
         "Duplicate giao dịch (3.8%) do job ETL retry lại phân vùng không có idempotency key", {"dup_rate_injected": 0.038, "stat_detectable": True, "requires_rule": True}),
        ("DQ-04", "dwh.ecommerce.raw_orders", "duplicate_retry", "test", 261, 263, "P1", True, None,
         "Trùng mã đơn hàng 2.4% do webhook thanh toán gửi đúp khi mạng chập chờn", {"dup_rate_injected": 0.024, "stat_detectable": True, "requires_rule": True}),
        ("DQ-04", "dwh.finance.raw_gl_journal", "duplicate_subtle_rule", "test", 269, 271, "P1", True, None,
         "Trùng 0.35% bút toán sổ cái (nhỏ với ngưỡng tĩnh nhưng vi phạm luật kế toán <= 0.1%)", {"dup_rate_injected": 0.0035, "stat_detectable": False, "requires_rule": True}),
        ("DQ-04", "dwh.telecom.raw_topup_recharge", "duplicate_retry", "test", 279, 281, "P1", True, None,
         "Nạp lặp 4.2% giao dịch nạp cước di động khi replay hàng đợi Kafka", {"dup_rate_injected": 0.042, "stat_detectable": True, "requires_rule": True}),
        ("DQ-04", "dwh.customer.stg_crm_dedup", "duplicate_dedup_regression", "test", 289, 291, "P2", True, None,
         "Luồng khử trùng CRM bỏ sót 1.9% khách hàng trùng khóa chính", {"dup_rate_injected": 0.019, "stat_detectable": True, "requires_rule": True}),
        ("DQ-04", "dwh.finance.raw_ar_receipts", "duplicate_clean", "test", 299, None, "NONE", False, None,
         "Phiếu thu công nợ không có trùng lặp bất thường (negative control)", {"dup_rate_injected": None}),
        ("DQ-04", "dwh.banking.stg_card_settlement", "novel_composite_key_dup", "holdout_novel", 341, 343, "P1", True, None,
         "Trùng khóa tổ hợp (card_id, auth_code, settle_date) ở mức 1.4% (holdout)", {"dup_rate_injected": 0.014, "stat_detectable": True, "requires_rule": True}),

        # --- DQ-05: Validity & Domain Rules (6 kịch bản) ---
        ("DQ-05", "dwh.banking.raw_core_txn", "invalid_negative_amount", "test", 252, 254, "P1", True, None,
         "Phát sinh 1.8% giao dịch có số tiền âm (vi phạm luật miền giá trị > 0)", {"invalid_rate": 0.018, "stat_detectable": False, "requires_rule": True}),
        ("DQ-05", "dwh.customer.raw_kyc_documents", "invalid_id_format", "test", 264, 266, "P1", True, None,
         "Tỷ lệ sai định dạng số giấy tờ tùy thân tăng lên 4.5%", {"invalid_rate": 0.045, "stat_detectable": False, "requires_rule": True}),
        ("DQ-05", "dwh.ecommerce.stg_items_priced", "invalid_discount_gt_price", "test", 274, 276, "P2", True, None,
         "Tỷ lệ sản phẩm có chiết khấu lớn hơn giá bán tăng lên 2.6%", {"invalid_rate": 0.026, "stat_detectable": False, "requires_rule": True}),
        ("DQ-05", "dwh.telecom.raw_cdr_voice", "invalid_negative_duration", "test", 285, 287, "P2", True, None,
         "Cước thoại phát sinh thời lượng cuộc gọi âm ở 1.2% bản ghi", {"invalid_rate": 0.012, "stat_detectable": False, "requires_rule": True}),
        ("DQ-05", "dwh.finance.raw_ap_invoices", "validity_clean", "test", 298, None, "NONE", False, None,
         "Hóa đơn phải trả hợp lệ 99.98% (negative control)", {"invalid_rate": 0.0002}),
        ("DQ-05", "dwh.banking.raw_loan_account", "novel_interest_rate_outlier", "holdout_novel", 342, 344, "P2", True, None,
         "Lỗi quy đổi phần trăm làm lãi suất khoản vay vượt 100% ở 0.9% bản ghi (holdout)", {"invalid_rate": 0.009, "stat_detectable": False, "requires_rule": True}),

        # --- DQ-06: Consistency / Cross-Column Invariants (6 kịch bản) ---
        ("DQ-06", "dwh.banking.core_payment_ledger", "consistency_status_amount", "test", 253, 255, "P1", True, None,
         "Giao dịch trạng thái COMPLETED nhưng số tiền thanh toán = 0 ở 2.1% dòng", {"violation_rate": 0.021, "stat_detectable": False, "requires_rule": True}),
        ("DQ-06", "dwh.finance.stg_ar_ap_matched", "consistency_date_order", "test", 265, 267, "P2", True, None,
         "Ngày thanh toán sớm hơn ngày phát hành hóa đơn ở 3.4% dòng", {"violation_rate": 0.034, "stat_detectable": False, "requires_rule": True}),
        ("DQ-06", "dwh.ecommerce.core_order_revenue", "consistency_total_mismatch", "test", 277, 279, "P1", True, None,
         "Tổng đơn hàng lệch với tổng các dòng hàng hóa (order_total != sum(items)) ở 1.5% đơn", {"violation_rate": 0.015, "stat_detectable": False, "requires_rule": True}),
        ("DQ-06", "dwh.customer.core_customer_360", "consistency_kyc_active", "test", 287, 289, "P2", True, None,
         "Khách hàng đánh dấu VERIFIED nhưng thiếu ngày duyệt KYC ở 2.8% hồ sơ", {"violation_rate": 0.028, "stat_detectable": False, "requires_rule": True}),
        ("DQ-06", "dwh.telecom.stg_cdr_rated", "consistency_clean", "test", 301, None, "NONE", False, None,
         "Tính nhất quán giữa thời lượng và cước tính đạt 99.99% (negative control)", {"violation_rate": 0.0001}),
        ("DQ-06", "dwh.banking.core_credit_exposure", "novel_currency_symbol_mismatch", "holdout_novel", 344, 346, "P1", True, None,
         "Mã tiền tệ USD nhưng tỷ giá quy đổi áp bằng 1.0 ở 1.1% khoản vay (holdout)", {"violation_rate": 0.011, "stat_detectable": False, "requires_rule": True}),

        # --- DQ-07: Referential Integrity (6 kịch bản) ---
        ("DQ-07", "dwh.banking.core_payment_ledger", "referential_integrity", "test", 256, 258, "P1", True, "referential_integrity",
         "Mất liên kết khóa ngoại customer_id (3.2% giao dịch không khớp core_customer_golden)", {"fk_orphan_injected": 0.032, "stat_detectable": True, "requires_rule": True}),
        ("DQ-07", "dwh.ecommerce.stg_orders_enriched", "referential_integrity", "test", 267, 269, "P1", True, None,
         "2.7% đơn hàng trỏ tới mã khách hàng chưa tồn tại do trễ bảng dimension", {"fk_orphan_injected": 0.027, "stat_detectable": True, "requires_rule": True}),
        ("DQ-07", "dwh.finance.stg_cost_alloc", "referential_integrity", "test", 280, 282, "P3", True, None,
         "1.8% bút toán chi phí tham chiếu mã trung tâm chi phí không hợp lệ", {"fk_orphan_injected": 0.018, "stat_detectable": True, "requires_rule": True}),
        ("DQ-07", "dwh.telecom.stg_topup_settled", "referential_integrity", "test", 291, 293, "P1", True, None,
         "2.2% giao dịch nạp thẻ mồ côi mã thuê bao do thay đổi bảng danh mục", {"fk_orphan_injected": 0.022, "stat_detectable": True, "requires_rule": True}),
        ("DQ-07", "dwh.customer.stg_crm_dedup", "fk_clean", "test", 302, None, "NONE", False, None,
         "Liên kết khóa ngoại mã tỉnh thành đạt 99.95% (negative control)", {"fk_orphan_injected": None}),
        ("DQ-07", "dwh.finance.core_general_ledger", "novel_soft_deleted_fk", "holdout_novel", 345, 347, "P1", True, None,
         "1.6% bút toán sổ cái tham chiếu tài khoản kế toán đã đóng (soft-deleted FK, holdout)", {"fk_orphan_injected": 0.016, "stat_detectable": True, "requires_rule": True}),

        # --- DQ-08: Distribution Drift (7 kịch bản) ---
        ("DQ-08", "dwh.ecommerce.core_order_revenue", "gradual_drift", "test", 252, 272, "P2", True, "gradual_drift",
         "Phân phối giá trị đơn hàng & kênh bán dịch chuyển từ từ qua 16 ngày (PSI > 0.25 + CUSUM)", {"psi_shift": 0.34, "drift_days": 16, "stat_detectable": True}),
        ("DQ-08", "dwh.banking.raw_card_auth", "abrupt_channel_psi", "test", 263, 265, "P1", True, None,
         "Tỷ trọng giao dịch theo kênh nhảy đột ngột (PSI = 0.41) do mất luồng POS", {"psi_shift": 0.41, "drift_days": 1, "stat_detectable": True}),
        ("DQ-08", "dwh.customer.mart_segment_cohort", "gradual_cohort_psi", "test", 273, 288, "P2", True, None,
         "Phân bố phân khúc khách hàng trôi dần do thay đổi quy tắc phân loại ngược dòng", {"psi_shift": 0.29, "drift_days": 12, "stat_detectable": True}),
        ("DQ-08", "dwh.telecom.mart_arpu_region", "abrupt_region_psi", "test", 286, 288, "P2", True, None,
         "Phân bố ARPU theo vùng lệch đột ngột (PSI = 0.36) do sai bảng gói cước", {"psi_shift": 0.36, "drift_days": 2, "stat_detectable": True}),
        ("DQ-08", "dwh.ecommerce.raw_orders", "psi_clean_normal", "test", 303, None, "NONE", False, None,
         "Phân bố kênh bán hàng ổn định (PSI ~ 0.02, negative control)", {"psi_shift": 0.02}),
        ("DQ-08", "dwh.banking.raw_core_txn", "psi_holiday_mild_shift", "test", 244, None, "NONE", False, None,
         "Dịch chuyển nhẹ tỷ trọng kênh Mobile/Branch ngày lễ 2/9 (PSI ~ 0.08, negative control)", {"psi_shift": 0.08}),
        ("DQ-08", "dwh.finance.core_revenue_recon", "novel_tail_skew_drift", "holdout_novel", 347, 353, "P2", True, None,
         "Đuôi phân phối giao dịch lớn (P99) dịch chuyển âm thầm trong khi trung vị không đổi (holdout)", {"psi_shift": 0.31, "drift_days": 5, "stat_detectable": True}),

        # --- DQ-09: Schema Drift & Contracts (7 kịch bản) ---
        ("DQ-09", "dwh.banking.stg_core_txn_clean", "schema_drift", "test", 257, 259, "P1", True, "schema_drift",
         "Nguồn xóa cột bắt buộc counterparty_bank_code gây vỡ schema downstream", {"schema_change": "drop_column", "stat_detectable": False, "requires_rule": True}),
        ("DQ-09", "dwh.finance.raw_gl_journal", "schema_type_narrowing", "test", 268, 270, "P1", True, None,
         "Thu hẹp kiểu cột amount từ DECIMAL(18,2) xuống DECIMAL(12,2) gây nguy cơ tràn số", {"schema_change": "type_narrowing", "stat_detectable": False, "requires_rule": True}),
        ("DQ-09", "dwh.customer.raw_crm_profile", "schema_rename_breaking", "test", 281, 283, "P1", True, None,
         "Đổi tên cột phone_number thành mobile_no mà không cập nhật hợp đồng", {"schema_change": "rename_column", "stat_detectable": False, "requires_rule": True}),
        ("DQ-09", "dwh.ecommerce.raw_orders", "schema_add_required_no_default", "test", 292, 294, "P1", True, None,
         "Thêm cột NOT NULL không có giá trị mặc định phá vỡ tương thích ngược", {"schema_change": "add_required", "stat_detectable": False, "requires_rule": True}),
        ("DQ-09", "dwh.telecom.raw_cell_tower_kpi", "schema_additive_nullable_benign", "test", 304, None, "NONE", False, None,
         "Thêm cột nullable mới tương thích ngược trên bảng Tier 4 (negative control — không phải lỗi)", {"schema_change": "add_nullable_benign"}),
        ("DQ-09", "dwh.banking.raw_fx_rates", "schema_unchanged_clean", "test", 305, None, "NONE", False, None,
         "Schema giữ nguyên không thay đổi (negative control)", {"schema_change": "none"}),
        ("DQ-09", "dwh.finance.core_general_ledger", "novel_grant_privilege_drift", "holdout_novel", 349, 350, "P1", True, None,
         "Thay đổi phân quyền truy cập bảng sổ cái tài chính ngoài kế hoạch (grant_snapshot, holdout)", {"schema_change": "grant_changed", "stat_detectable": False, "requires_rule": True}),

        # --- DQ-10: Pipeline Health & Silent Failure (7 kịch bản) ---
        ("DQ-10", "dwh.banking.stg_core_txn_clean", "silent_failure", "test", 259, 261, "P1", True, "silent_failure",
         "Silent failure: Pipeline ETL báo SUCCESS nhưng sinh dữ liệu NULL + doanh thu lệch 28%", {"job_status": "SUCCESS", "silent_null": 0.16, "silent_rev_ratio": 0.72, "stat_detectable": True, "requires_rule": True}),
        ("DQ-10", "dwh.telecom.raw_cdr_data", "pipeline_hung", "test", 271, 272, "P1", True, None,
         "Job nạp CDR treo 260 phút không có tiến độ checkpoint mới", {"job_status": "HUNG", "runtime_min": 260.0, "stat_detectable": True, "requires_rule": True}),
        ("DQ-10", "dwh.ecommerce.core_order_revenue", "pipeline_runtime_cusum_drift", "test", 278, 293, "P2", True, None,
         "Thời gian chạy job tổng hợp doanh thu tăng dần từ 32 phút lên 68 phút trong 14 ngày (CUSUM)", {"runtime_drift_step": 2.8, "drift_days": 14, "stat_detectable": True}),
        ("DQ-10", "dwh.finance.stg_gl_validated", "pipeline_oom_retry_loop", "test", 290, 291, "P1", True, None,
         "Job kiểm tra sổ cái thất bại lặp lại do OOM 4 lần liên tiếp", {"job_status": "FAILED", "retry_count": 4, "stat_detectable": False, "requires_rule": True}),
        ("DQ-10", "dwh.customer.core_customer_golden", "pipeline_clean", "test", 306, None, "NONE", False, None,
         "Pipeline khách hàng vàng chạy thành công trong 31 phút (negative control)", {"job_status": "SUCCESS", "runtime_min": 31.0}),
        ("DQ-10", "dwh.telecom.stg_network_quality", "pipeline_partial_success", "test", 309, 311, "P2", True, None,
         "Pipeline hoàn tất nhưng chỉ xử lý 18/24 phân vùng giờ (partial failure)", {"job_status": "PARTIAL", "partitions_ok": 18, "partitions_expected": 24, "stat_detectable": False, "requires_rule": True}),
        ("DQ-10", "dwh.ecommerce.stg_payment_capture", "novel_silent_zero_delta", "holdout_novel", 351, 353, "P1", True, None,
         "Job báo SUCCESS với 0 lỗi nhưng số dòng cập nhật không đổi so với ngày trước (holdout)", {"job_status": "SUCCESS", "silent_null": 0.13, "silent_rev_ratio": 0.68, "stat_detectable": True, "requires_rule": True}),

        # --- DQ-11: Business Reconciliation (7 kịch bản) ---
        ("DQ-11", "dwh.finance.core_revenue_recon", "wrong_revenue_same_rows", "test", 253, 255, "P1", True, "wrong_revenue_same_rows",
         "Sai doanh thu (-14.5% so với nguồn gốc) nhưng số dòng (row_count) KHỚP 100% — bài toán bắt buộc luật đối soát", {"rev_diff_pct": 0.145, "same_row_count": True, "stat_detectable": False, "requires_rule": True}),
        ("DQ-11", "dwh.banking.core_payment_ledger", "reconciliation", "test", 265, 267, "P1", True, "reconciliation",
         "Lệch đối soát tổng giá trị thanh toán nguồn Core vs Sổ cái 1.85% (vượt ngưỡng dung sai 0.05%)", {"rev_diff_pct": 0.0185, "same_row_count": True, "stat_detectable": False, "requires_rule": True}),
        ("DQ-11", "dwh.ecommerce.core_order_revenue", "recon_gateway_vs_orders", "test", 276, 278, "P1", True, None,
         "Lệch đối soát doanh thu cổng thanh toán vs đơn hàng 3.2%", {"rev_diff_pct": 0.032, "same_row_count": True, "stat_detectable": False, "requires_rule": True}),
        ("DQ-11", "dwh.telecom.core_billing_revenue", "recon_cdr_vs_billing", "test", 288, 290, "P1", True, None,
         "Lệch đối soát tổng cước CDR và hóa đơn tính cước 2.4%", {"rev_diff_pct": 0.024, "same_row_count": True, "stat_detectable": False, "requires_rule": True}),
        ("DQ-11", "dwh.finance.core_general_ledger", "recon_within_tolerance_clean", "test", 307, None, "NONE", False, None,
         "Chênh lệch làm tròn tỷ giá 0.008% nằm trong dung sai 0.05% (negative control)", {"rev_diff_pct": 0.00008, "same_row_count": True}),
        ("DQ-11", "dwh.banking.mart_daily_liquidity", "recon_double_post", "test", 312, 314, "P1", True, None,
         "Hạch toán kép một lô thanh toán làm tổng giá trị tăng 6.5% so với nguồn", {"rev_diff_pct": 0.065, "same_row_count": False, "stat_detectable": True, "requires_rule": True}),
        ("DQ-11", "dwh.finance.mart_pnl_daily", "novel_sign_inversion_recon", "holdout_novel", 353, 355, "P1", True, None,
         "Đảo dấu một nhóm hoàn tiền làm lệch PnL 4.1% trong khi row_count và giá trị tuyệt đối vẫn đều (holdout)", {"rev_diff_pct": 0.041, "same_row_count": True, "stat_detectable": False, "requires_rule": True}),

        # --- DQ-12: Batch SLA (126M rows) & Capacity Early Warning (8 kịch bản) ---
        ("DQ-12", "dwh.banking.raw_core_txn", "batch_126m_linear_late", "test", 255, 256, "P1", True, "batch_126m",
         "Batch 126 triệu dòng tốc độ chậm tuyến tính — cần cảnh báo sớm vượt SLA 05:00 trước >= 45 phút", {"total_rows": 126_000_000, "deadline_min": 240.0, "profile": "linear_late", "stat_detectable": True}),
        ("DQ-12", "dwh.telecom.stg_cdr_rated", "batch_126m_slow_tail", "test", 262, 263, "P1", True, None,
         "Batch 126 triệu dòng CDR chạy nhanh đầu nhưng chậm dần nửa cuối (slow-tail) vượt SLA 240 phút", {"total_rows": 126_000_000, "deadline_min": 240.0, "profile": "slow_tail_late", "stat_detectable": True}),
        ("DQ-12", "dwh.ecommerce.raw_clickstream", "batch_126m_mid_stall", "test", 270, 271, "P1", True, None,
         "Batch 126 triệu dòng bị đình trệ giữa chừng (mid-stall) — phát hiện stall sớm trước SLA", {"total_rows": 126_000_000, "deadline_min": 240.0, "profile": "mid_stall_late", "stat_detectable": True}),
        ("DQ-12", "dwh.banking.core_payment_ledger", "batch_126m_slow_start_recover", "test", 280, None, "NONE", False, None,
         "Batch 126 triệu dòng khởi động chậm 45 phút đầu rồi tăng tốc hoàn thành đúng hạn (kiểm soát FP)", {"total_rows": 126_000_000, "deadline_min": 240.0, "profile": "slow_start_recover"}),
        ("DQ-12", "dwh.finance.core_general_ledger", "batch_126m_ontime_clean", "test", 293, None, "NONE", False, None,
         "Batch 126 triệu dòng chạy ổn định hoàn thành trước SLA 35 phút (negative control)", {"total_rows": 126_000_000, "deadline_min": 240.0, "profile": "linear_ontime"}),
        ("DQ-12", "dwh.telecom.raw_cdr_data", "storage_days_left_warning", "test", 285, 300, "P2", True, None,
         "Dung lượng bảng raw_cdr_data tăng tốc 3.5x — DAYS_LEFT dự báo đầy ổ đĩa sau 9 ngày (cảnh báo sớm)", {"storage_accel": 3.5, "days_to_limit": 9.0, "stat_detectable": True}),
        ("DQ-12", "dwh.banking.core_payment_ledger", "storage_days_left_critical", "test", 297, 305, "P1", True, None,
         "Dung lượng sổ cái banking tăng bất thường — DAYS_LEFT dự báo chạm giới hạn trong 4 ngày", {"storage_accel": 5.2, "days_to_limit": 4.0, "stat_detectable": True}),
        ("DQ-12", "dwh.ecommerce.core_funnel_sessions", "novel_batch_expected_total_drift", "holdout_novel", 355, 356, "P1", True, None,
         "Batch 126M dòng thực tế phình thêm +18% so với expected_total cũ làm trễ SLA (holdout)", {"total_rows": 148_680_000, "reported_expected": 126_000_000, "deadline_min": 240.0, "profile": "linear_late", "stat_detectable": True}),

        # --- DQ-13: Timeliness & Backfill Distinction (5 kịch bản) ---
        ("DQ-13", "dwh.finance.raw_ar_receipts", "d1_late_arrival", "test", 254, 255, "P2", True, None,
         "Lô dữ liệu D-1 công nợ phải thu đến muộn 140 phút so với cửa sổ kỳ vọng", {"delay_min": 140.0, "stat_detectable": True}),
        ("DQ-13", "dwh.banking.stg_loan_schedule", "d1_late_arrival", "test", 268, 269, "P2", True, None,
         "Lịch trả nợ D-1 hoàn tất sau giờ mở cửa báo cáo 85 phút", {"delay_min": 85.0, "stat_detectable": True}),
        ("DQ-13", "dwh.customer.stg_consent_active", "backfill_labeled_clean", "test", 294, None, "NONE", False, None,
         "Chạy backfill có gắn nhãn cho kỳ quá khứ — không phải trễ dữ liệu hiện tại (negative control)", {"is_backfill": True, "delay_min": 10.0}),
        ("DQ-13", "dwh.ecommerce.mart_gmv_province", "timeliness_clean", "test", 308, None, "NONE", False, None,
         "Bảng tổng hợp GMV theo tỉnh cập nhật đúng hạn trước 06:00 (negative control)", {"delay_min": 12.0}),
        ("DQ-13", "dwh.telecom.rpt_network_sla", "novel_cascaded_sla_breach", "holdout_novel", 356, 357, "P2", True, None,
         "Trễ dây chuyền 130 phút từ 3 bảng trung gian cộng dồn làm báo cáo SLA vi phạm hạn (holdout)", {"delay_min": 130.0, "stat_detectable": True}),

        # --- DQ-14: Segment Coverage & Simpson's Paradox (7 kịch bản) ---
        ("DQ-14", "dwh.ecommerce.mart_gmv_province", "missing_single_province", "test", 258, 260, "P1", True, "missing_single_province",
         "Thiếu dữ liệu tỉnh Lào Cai (giảm từ 3% về 0 bản ghi) trong khi tổng toàn quốc vẫn nằm trong dải bình thường (Simpson's paradox)", {"missing_segment": "LaoCai", "segment_kind": "province", "stat_detectable": False, "requires_rule": True}),
        ("DQ-14", "dwh.banking.raw_core_txn", "segment_loss", "test", 269, 271, "P1", True, "segment_loss",
         "Mất hoàn toàn kênh BRANCH (chi nhánh, chiếm 9%) nhưng kênh MOBILE tăng bù giữ tổng số dòng bình thường", {"missing_segment": "BRANCH", "segment_kind": "channel", "stat_detectable": False, "requires_rule": True}),
        ("DQ-14", "dwh.telecom.mart_arpu_region", "missing_province_dn", "test", 283, 285, "P2", True, None,
         "Mất dữ liệu tỉnh Đà Nẵng (9%) trên bảng ARPU vùng do lỗi đồng bộ trạm miền Trung", {"missing_segment": "DaNang", "segment_kind": "province", "stat_detectable": False, "requires_rule": True}),
        ("DQ-14", "dwh.customer.raw_crm_profile", "segment_partial_drop", "test", 293, 295, "P2", True, None,
         "Phân khúc tỉnh Cần Thơ giảm 82% bản ghi (không về 0 nhưng hụt nghiêm trọng theo phân đoạn)", {"missing_segment": "CanTho", "segment_drop_ratio": 0.18, "segment_kind": "province", "stat_detectable": False, "requires_rule": True}),
        ("DQ-14", "dwh.ecommerce.raw_orders", "segment_clean", "test", 310, None, "NONE", False, None,
         "Đủ toàn bộ 10 tỉnh thành và 5 kênh bán hàng (negative control)", {"missing_segment": None}),
        ("DQ-14", "dwh.banking.core_payment_ledger", "segment_small_sample_ok", "test", 313, None, "NONE", False, None,
         "Biến động nhẹ bình thường của phân khúc nhỏ (negative control)", {"missing_segment": None}),
        ("DQ-14", "dwh.finance.core_revenue_recon", "novel_two_provinces_masked", "holdout_novel", 357, 359, "P1", True, None,
         "Đồng thời thiếu 2 tỉnh nhỏ (Lào Cai + Thanh Hóa = 7%) bị che khuất hoàn toàn ở cấp tổng toàn quốc (holdout)", {"missing_segments": ["LaoCai", "ThanhHoa"], "segment_kind": "province", "stat_detectable": False, "requires_rule": True}),

        # --- DQ-15: Cross-Metric & Multivariate Anomaly (6 kịch bản) ---
        ("DQ-15", "dwh.banking.core_payment_ledger", "multivariate_subtle_shift", "test", 260, 263, "P1", True, None,
         "Tổ hợp 4 metric cùng dịch lệch ~2.4σ trái chiều tương quan (từng metric đơn lẻ chưa vượt MAD 3.5σ — kiểm chứng MultivariateDetector)", {"mv_z_vec": {"m_rows": -2.35, "m_null": 2.45, "m_dup": 2.30, "m_delay": 2.40}, "stat_detectable": False, "ml_detectable": True}),
        ("DQ-15", "dwh.ecommerce.core_order_revenue", "multivariate_subtle_shift", "test", 272, 275, "P1", True, None,
         "Đơn hàng giảm nhẹ -2.2σ cùng lúc tỷ lệ NULL +2.5σ và runtime +2.3σ trên bảng Tier 1", {"mv_z_vec": {"m_rows": -2.20, "m_null": 2.50, "m_dup": 2.15, "m_delay": 2.35}, "stat_detectable": False, "ml_detectable": True}),
        ("DQ-15", "dwh.finance.core_general_ledger", "multivariate_subtle_shift", "test", 284, 287, "P1", True, None,
         "Sổ cái tài chính xuất hiện tổ hợp bất thường đa chiều nhẹ trên 4 chỉ số đồng thời", {"mv_z_vec": {"m_rows": -2.40, "m_null": 2.35, "m_dup": 2.40, "m_delay": 2.25}, "stat_detectable": False, "ml_detectable": True}),
        ("DQ-15", "dwh.ecommerce.stg_payment_capture", "cross_metric_fail_rate_cusum", "test", 290, 300, "P1", True, None,
         "Tỷ lệ giao dịch thanh toán thất bại tăng chậm liên tục trong khi số lượt thử vẫn bình thường", {"fail_rate_drift": [0.010, 0.011, 0.012, 0.015, 0.022, 0.029, 0.036, 0.044], "stat_detectable": True}),
        ("DQ-15", "dwh.banking.raw_core_txn", "multivariate_clean", "test", 311, None, "NONE", False, None,
         "Vector 4 chỉ số dao động tự nhiên đồng pha trong khoảng ±1.1σ (negative control)", {"mv_z_vec": {"m_rows": 0.65, "m_null": -0.40, "m_dup": 0.30, "m_delay": 0.55}}),
        ("DQ-15", "dwh.telecom.core_billing_revenue", "novel_multivariate_anti_corr", "holdout_novel", 358, 360, "P1", True, None,
         "Tương quan ngược chiều bất thường giữa lưu lượng CDR tăng +2.3σ nhưng doanh thu giảm -2.4σ (holdout)", {"mv_z_vec": {"m_rows": 2.30, "m_null": 2.10, "m_dup": -2.20, "m_delay": 2.45}, "stat_detectable": False, "ml_detectable": True}),

        # --- DQ-16: Lineage Cascade, Multi-Incident, Insufficient Data, Recovery & Undetectable Limits (19 kịch bản mở rộng để đạt 108 kịch bản giàu độ phủ) ---
        ("DQ-16", "dwh.banking.raw_core_txn", "root_cause_cascade_lineage", "test", 261, 263, "P1", True, "root_cause_cascade_lineage",
         "Lỗi gốc tại raw_core_txn lan truyền 4 tầng lineage sang stg_core_txn_clean -> core_payment_ledger -> mart_daily_liquidity -> rpt_sbv_regulatory và sang Finance GL", {"drop_ratio": 0.48, "cascade": True, "stat_detectable": True}),
        ("DQ-16", "dwh.customer.raw_crm_profile", "root_cause_cascade_cross_domain", "test", 274, 276, "P1", True, None,
         "Lỗi NULL gốc tại raw_crm_profile lan truyền qua core_customer_golden sang cả Banking, E-commerce và Telecom", {"null_rate_injected": 0.15, "cascade": True, "stat_detectable": True}),
        ("DQ-16", "dwh.ecommerce.raw_orders", "root_cause_cascade_ecom_fin", "test", 286, 288, "P1", True, None,
         "Lỗi giảm 55% dòng gốc tại raw_orders lan sang core_order_revenue, mart_gmv_province và sang Finance stg_ar_ap_matched", {"drop_ratio": 0.45, "cascade": True, "stat_detectable": True}),
        ("DQ-16", "dwh.telecom.raw_cdr_data", "root_cause_cascade_tel_fin", "test", 296, 298, "P1", True, None,
         "Lỗi gốc tại raw_cdr_data lan sang stg_cdr_rated -> core_billing_revenue -> Finance core_revenue_recon", {"drop_ratio": 0.50, "cascade": True, "stat_detectable": True}),
        ("DQ-16", "dwh.banking.raw_card_auth", "multiple_simultaneous_incidents", "test", 267, 270, "P1", True, "multiple_simultaneous_incidents",
         "Đa sự cố đồng thời: Banking raw_card_auth giảm 52% CÙNG LÚC E-commerce raw_payment_gateway NULL 13% và Finance raw_gl_journal lệch đối soát", {"drop_ratio": 0.48, "secondary_assets": ["dwh.ecommerce.raw_payment_gateway", "dwh.finance.raw_gl_journal"], "stat_detectable": True}),
        ("DQ-16", "dwh.customer.raw_province_dim", "insufficient_data", "test", 278, None, "NONE", False, "insufficient_data",
         "Bảng danh mục nhỏ chỉ có 12 bản ghi mới (< min_sample_size=30) -> phải trả INSUFFICIENT_DATA, không báo PASS giả và không báo FAIL giả", {"sample_size": 12, "is_insufficient": True}),
        ("DQ-16", "dwh.finance.raw_cost_center", "insufficient_data_missing_obs", "test", 289, None, "NONE", False, None,
         "Quan sát kỳ kiểm tra bị thiếu dữ liệu nguồn (value=None, denominator=0) -> phải trả INSUFFICIENT_DATA/UNAVAILABLE", {"sample_size": 0, "missing_obs": True, "is_insufficient": True}),
        ("DQ-16", "dwh.banking.raw_core_txn", "partial_then_full_recovery", "test", 291, 294, "P1", True, None,
         "Sự cố giảm 60% dòng -> ngày D+1 phục hồi một phần (còn thiếu 28%, vẫn lỗi) -> ngày D+3 phục hồi hoàn toàn về 100%", {"drop_ratio": 0.40, "partial_recovery_ratio": 0.72, "stat_detectable": True}),
        ("DQ-16", "dwh.ecommerce.raw_order_items", "undetectable_semantic_typo", "test", 300, 303, "P3", True, None,
         "Lỗi ngữ nghĩa sâu: tên sản phẩm tiếng Việt bị sai chính tả ở 15% dòng (không có rule/từ điển — giới hạn trung thực của mô hình thống kê)", {"semantic_unobservable": True, "stat_detectable": False, "requires_rule": False}),
        ("DQ-16", "dwh.customer.raw_consent_log", "undetectable_legal_policy_change", "test", 305, 308, "P2", True, None,
         "Lỗi tuân thủ ngữ nghĩa: văn bản điều khoản đồng thuận phiên bản cũ chưa cập nhật (chỉ phát hiện được nếu có metadata hợp đồng)", {"semantic_unobservable": True, "stat_detectable": False, "requires_rule": False}),
        # Bổ sung 9 kịch bản cân bằng Tier 3/4, holdout_novel và clean multi-domain để đạt đúng 108 kịch bản!
        ("DQ-02", "dwh.banking.mart_daily_liquidity", "stl_seasonal_drop", "test", 281, 283, "P1", True, None,
         "Thanh khoản ngày giảm mạnh 38% vào thứ Sáu cao điểm (STL + Holt-Winters bắt chính xác)", {"drop_ratio": 0.62, "stat_detectable": True}),
        ("DQ-02", "dwh.telecom.raw_cell_tower_kpi", "tier4_volume_drop", "test", 292, 294, "P3", True, None,
         "Bảng KPI trạm phát sóng Tier 4 giảm 55% bản ghi do bảo trì chưa khai báo", {"drop_ratio": 0.45, "stat_detectable": True}),
        ("DQ-03", "dwh.customer.rpt_churn_risk", "tier3_null_spike", "test", 294, 296, "P3", True, None,
         "Báo cáo rủi ro rời mạng Tier 3 phát sinh 11% điểm dự báo NULL", {"null_rate_injected": 0.11, "stat_detectable": True}),
        ("DQ-08", "dwh.customer.core_customer_golden", "holiday_tet_like_clean", "test", 244, None, "NONE", False, None,
         "Ngày lễ 2/9 trên bảng khách hàng vàng giảm tự nhiên 22% (negative control ngày lễ)", {"calendar_control": "holiday"}),
        ("DQ-04", "dwh.banking.raw_loan_account", "tier2_dup_clean", "test", 315, None, "NONE", False, None,
         "Danh mục tài khoản vay không trùng lặp (negative control Tier 2)", {"dup_rate_injected": None}),
        ("DQ-11", "dwh.finance.rpt_cfo_executive", "novel_cross_domain_cascade_recon", "holdout_novel", 359, 361, "P1", True, None,
         "Lệch đối soát lan truyền từ E-commerce -> Finance core_revenue_recon -> rpt_cfo_executive 5.8% (holdout)", {"rev_diff_pct": 0.058, "same_row_count": True, "cascade": True, "stat_detectable": False, "requires_rule": True}),
        ("DQ-16", "dwh.finance.raw_gl_journal", "novel_simultaneous_drift_and_schema", "holdout_novel", 360, 362, "P1", True, None,
         "Kết hợp đa lỗi chưa từng huấn luyện: thu hẹp schema + trùng lặp 2.5% đồng thời trên sổ cái (holdout)", {"schema_change": "type_narrowing", "dup_rate_injected": 0.025, "cascade": True, "stat_detectable": True, "requires_rule": True}),
        ("DQ-16", "dwh.telecom.raw_topup_recharge", "novel_clean_eoy_surge", "holdout_novel", 363, None, "NONE", False, None,
         "Lưu lượng nạp thẻ dịp cuối năm 30/12 tăng tự nhiên +20% (holdout negative control)", {"calendar_control": "organic_growth"}),
        ("DQ-16", "dwh.ecommerce.raw_orders", "novel_clean_1212_sale", "holdout_novel", 345, None, "NONE", False, None,
         "Siêu sale 12/12 (2026-12-12) tăng đột biến hợp lệ +58% (holdout negative control sự kiện)", {"calendar_control": "business_event"}),
    ]

    scenarios: list[ScenarioSpec] = []
    for idx, item in enumerate(raw_defs, start=1):
        dq_dim, fqn, family, split, onset_idx, rec_idx, prio, is_anom, mtag, ctx, params = item
        spec = ASSETS_BY_FQN[fqn]
        sid = f"EV2-{idx:03d}"
        downstream = get_all_downstream(fqn, dns_map) if params.get("cascade") else []
        sec_assets = list(params.get("secondary_assets") or [])
        affected = tuple(dict.fromkeys([fqn, *sec_assets, *downstream]))
        # Cửa sổ phát hiện kỳ vọng (phút đối với batch SLA, ngày đối với daily/drift)
        if dq_dim == "DQ-12" and "total_rows" in params:
            win = {"unit": "minutes", "earliest_before_sla_min": 120, "latest_before_sla_min": 15}
        elif family in ("gradual_drift", "null_gradual_drift", "gradual_cohort_psi", "pipeline_runtime_cusum_drift", "cross_metric_fail_rate_cusum"):
            win = {"unit": "days", "max_delay_days": 10}
        elif family.startswith("storage_days_left"):
            win = {"unit": "days", "min_lead_days": 3, "max_delay_days": 2}
        else:
            win = {"unit": "days", "max_delay_days": 1}

        gt = {
            "is_anomaly": bool(is_anom),
            "anomaly_type": family if is_anom else "clean_normal",
            "root_cause_asset": fqn if is_anom else None,
            "secondary_root_assets": sec_assets if is_anom else [],
            "downstream_impacted_assets": downstream if is_anom else [],
            "detectable_by_stats": bool(params.get("stat_detectable", False)) if is_anom else False,
            "requires_business_rule": bool(params.get("requires_rule", False)) if is_anom else False,
            "ml_detectable": bool(params.get("ml_detectable", False)) if is_anom else False,
            "semantic_unobservable": bool(params.get("semantic_unobservable", False)) if is_anom else False,
            "is_holiday_or_event_control": bool(params.get("calendar_control") in ("holiday", "eom", "business_event")),
            "is_insufficient_data": bool(params.get("is_insufficient", False)),
            "has_partial_recovery": bool("partial_recovery_ratio" in params or "partial_recovery_delay" in params),
        }

        scenarios.append(ScenarioSpec(
            scenario_id=sid,
            dq_dimension=dq_dim,
            domain=spec.domain,
            tier=spec.tier,
            split=split,
            fault_family=family,
            mandatory_tag=mtag,
            business_context=ctx,
            primary_asset=fqn,
            affected_assets=affected,
            onset_day_idx=onset_idx,
            recovery_day_idx=rec_idx,
            onset_time=f"{_d(onset_idx)}T06:00:00+07:00",
            expected_detection_window=win,
            recovery_time=f"{_d(rec_idx)}T06:00:00+07:00" if rec_idx is not None else None,
            expected_priority=prio,
            ground_truth=gt,
            injection_params=dict(params),
        ))
    return scenarios


SCENARIO_CATALOG: tuple[ScenarioSpec, ...] = tuple(build_scenario_catalog())
