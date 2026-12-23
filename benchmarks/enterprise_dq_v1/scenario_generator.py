"""SP-M04 (Agent 7): Bộ sinh 128 scenario template độc lập phủ đủ 16 nhóm DQ x 5 business domains.

Nguyên tắc chống thiên lệch và chống rò rỉ:
- Không tăng số scenario bằng cách đổi tên hay nhân bản seed; 128 template đều có cơ chế/payload khác nhau.
- Ground truth xác định độc lập từ sinh dữ liệu, tuyệt đối không truyền vào payload gửi dq_ew.Engine.
- Hỗ trợ 30 seed tất định cho các kịch bản stochastic (Dev 1..10, Val 11..20, Sealed Holdout 801..830).
"""
import copy
import random

DOMAINS = ("BANKING", "ECOMMERCE", "CUSTOMER", "TELECOM", "FINANCE")

DOMAIN_ASSET = {
    "BANKING": ("dwh.banking.raw_banking_t01", "user_banking_lead", "team_banking"),
    "ECOMMERCE": ("dwh.ecommerce.raw_ecommerce_t01", "user_ecommerce_lead", "team_ecommerce"),
    "CUSTOMER": ("dwh.customer.raw_customer_t01", "user_customer_lead", "team_customer"),
    "TELECOM": ("dwh.telecom.raw_telecom_t01", "user_telecom_lead", "team_telecom"),
    "FINANCE": ("dwh.finance.raw_finance_t01", "user_finance_lead", "team_finance"),
}

DIM_NAMES = {
    "DQ-01": "FRESHNESS",
    "DQ-02": "VOLUME",
    "DQ-03": "COMPLETENESS",
    "DQ-04": "UNIQUENESS",
    "DQ-05": "VALIDITY",
    "DQ-06": "CONSISTENCY",
    "DQ-07": "REFERENTIAL_INTEGRITY",
    "DQ-08": "DISTRIBUTION_DRIFT",
    "DQ-09": "SCHEMA_DRIFT",
    "DQ-10": "PIPELINE_HEALTH",
    "DQ-11": "BUSINESS_RECONCILIATION",
    "DQ-12": "LINEAGE_IMPACT",
    "DQ-13": "DATA_TIMELINESS",
    "DQ-14": "DATA_COVERAGE",
    "DQ-15": "CROSS_METRIC_ANOMALY",
    "DQ-16": "DATA_CONTRACT",
}


def _mk(dim, idx, domain, desc, impact, method, monitor, payload, gt_anom, det_type, pri,
        *, gt_insuff=False, stochastic=False, recovery_payload=None, lineage_signals=None,
        expected_root=None, expected_impact=None, earliest_min=None, impact_min=None,
        split="dev", history=None, params=None, case_kind="positive"):
    asset_fqn, owner_id, team_id = DOMAIN_ASSET[domain]
    sid = f"{dim}-S{idx:03d}"
    return {
        "scenario_id": sid,
        "dimension": DIM_NAMES[dim],
        "dq_code": dim,
        "business_domain": domain,
        "case_kind": case_kind,
        "split": split,
        "stochastic": stochastic,
        "description": desc,
        "business_impact": impact,
        "monitor": monitor,
        "method": method,
        "asset_fqn": asset_fqn,
        "params": params or {},
        "history": history,
        "input_metrics": [payload],
        "recovery_payload": recovery_payload,
        "lineage_signals": lineage_signals,
        "preconditions": ["offline_synthetic_only", "spm04_flags_enabled_in_candidate"],
        "ground_truth": {
            "is_anomaly": bool(gt_anom),
            "is_insufficient": bool(gt_insuff),
            "is_p1": bool(gt_anom and pri == "P1"),
            "expected_recovery_pass": bool(recovery_payload is not None),
        },
        "expected_detection_type": det_type,
        "expected_priority": pri if gt_anom else "NONE",
        "expected_owner": owner_id,
        "expected_team": team_id,
        "expected_root_cause": expected_root or asset_fqn,
        "expected_impact": expected_impact or [],
        "expected_recovery": "PASS_AFTER_REMEASURE" if recovery_payload is not None else "NOT_APPLICABLE",
        "earliest_detectable_at": f"2026-12-20T{earliest_min // 60:02d}:{earliest_min % 60:02d}:00" if earliest_min is not None else None,
        "business_impact_at": f"2026-12-20T{impact_min // 60:02d}:{impact_min % 60:02d}:00" if impact_min is not None else None,
        "lead_time_potential_min": (impact_min - earliest_min) if (earliest_min is not None and impact_min is not None) else None,
        "evidence": [f"synthetic_spec:{sid}"],
    }


def generate_128_scenario_templates():
    """Sinh đúng 128 template khác biệt hoàn toàn (8 template x 16 DQ dimensions)."""
    base_schema = {
        "columns": {
            "tx_id": {"type": "BIGINT", "nullable": False},
            "code": {"type": "VARCHAR", "max_length": 50, "nullable": True},
            "amount": {"type": "DECIMAL", "precision": 18, "scale": 2, "nullable": False},
        },
        "primary_key": ["tx_id"],
        "partition_by": ["biz_date"],
    }
    base_contract = {
        "contract_owner": "team_finance",
        "effective_date": "2026-01-01",
        "contract_version": "1.0",
        "required_columns": ["tx_id", "amount", "currency"],
        "allowed_datatypes": {"amount": ["DECIMAL", "NUMERIC"], "currency": ["VARCHAR"]},
        "expected_freshness_hours": 4.0,
        "expected_schema_version": "1.0",
        "allowed_null_rate": 0.02,
        "allowed_duplicate_rate": 0.0,
        "allowed_domain_values": {"currency": ["VND", "USD"]},
        "expected_partition_coverage": ["2026-12-20"],
        "business_rules": ["amount_non_negative"],
    }
    good_contract_obs = {
        "columns": {"tx_id": "BIGINT", "amount": "DECIMAL", "currency": "VARCHAR"},
        "schema_version": "1.0",
        "freshness_hours": 1.5,
        "null_rate": 0.005,
        "duplicate_rate": 0.0,
        "domain_values": {"currency": ["VND", "USD"]},
        "partition_coverage": ["2026-12-20"],
        "business_rule_results": {"amount_non_negative": True},
    }
    vol_hist = [10000, 10150, 9900, 10080, 10020, 9950, 10120]

    specs = []

    # ---- DQ-01 FRESHNESS (8 templates) ----
    specs += [
        _mk("DQ-01", 1, "BANKING", "Không có dữ liệu mới quá SLA 6h", "Báo cáo thanh khoản dùng số cũ", "DQ_FRESHNESS", "M.DQ01.SLA",
            {"hours_since_last_load": 8.5, "watermark_advanced": True, "window_record_count": 100}, True, "EARLY_DETECTION", "P1", earliest_min=240, impact_min=360, split="dev"),
        _mk("DQ-01", 2, "FINANCE", "Job báo SUCCESS nhưng watermark đứng yên", "Báo cáo sổ cái lặp lại ngày cũ", "DQ_FRESHNESS", "M.DQ01.WM",
            {"job_status": "SUCCESS", "watermark_advanced": False, "hours_since_last_load": 1.0}, True, "EARLY_DETECTION", "P1", earliest_min=180, impact_min=300, split="val"),
        _mk("DQ-01", 3, "ECOMMERCE", "Thiếu hoàn toàn bản ghi trong cửa sổ 1h", "Dashboard đơn hàng đứng hình", "DQ_FRESHNESS", "M.DQ01.WIN",
            {"window_record_count": 0, "hours_since_last_load": 1.5}, True, "EARLY_DETECTION", "P1", earliest_min=210, impact_min=300, split="holdout"),
        _mk("DQ-01", 4, "TELECOM", "Cập nhật sai lịch kỳ vọng (off_schedule)", "Chậm chốt cước ngày", "DQ_FRESHNESS", "M.DQ01.SCH",
            {"off_schedule": True, "hours_since_last_load": 2.0}, True, "EARLY_DETECTION", "P2", earliest_min=250, impact_min=300, split="dev"),
        _mk("DQ-01", 5, "CUSTOMER", "Dữ liệu đến đúng hạn và watermark tiến đều", "Hoạt động bình thường", "DQ_FRESHNESS", "M.DQ01.OK",
            {"job_status": "SUCCESS", "watermark_advanced": True, "hours_since_last_load": 1.2, "window_record_count": 800}, False, "EARLY_DETECTION", "P2", split="val", case_kind="negative"),
        _mk("DQ-01", 6, "BANKING", "Thiếu quan sát freshness từ nguồn", "Không được suy diễn PASS", "DQ_FRESHNESS", "M.DQ01.MISS",
            {"missing_observation": True}, False, "EARLY_DETECTION", "P2", gt_insuff=True, split="holdout", case_kind="missing_data"),
        _mk("DQ-01", 7, "TELECOM", "Trễ dữ liệu trong cửa sổ bảo trì đã duyệt", "Không tạo báo động giả", "DQ_FRESHNESS", "M.DQ01.MAINT",
            {"hours_since_last_load": 12.0, "in_maintenance": True}, False, "EARLY_DETECTION", "P2", split="dev", case_kind="maintenance"),
        _mk("DQ-01", 8, "FINANCE", "Phục hồi freshness sau khi nạp bù xong", "Xác minh đo lại đạt SLA", "DQ_FRESHNESS", "M.DQ01.REC",
            {"hours_since_last_load": 9.0, "watermark_advanced": False, "job_status": "SUCCESS"}, True, "RECOVERY", "P1",
            recovery_payload={"hours_since_last_load": 0.5, "watermark_advanced": True, "job_status": "SUCCESS", "window_record_count": 500},
            earliest_min=200, impact_min=300, split="holdout", case_kind="recovery"),
    ]

    # ---- DQ-02 VOLUME (8 templates) ----
    specs += [
        _mk("DQ-02", 1, "BANKING", "Sản lượng dòng giảm đột ngột -45%", "Hụt doanh số thẻ ngày", "DQ_VOLUME", "M.DQ02.DROP",
            {"rows_inserted": 5500}, True, "EARLY_DETECTION", "P1", history=vol_hist, stochastic=True, earliest_min=180, impact_min=300, split="dev"),
        _mk("DQ-02", 2, "ECOMMERCE", "Sản lượng bằng 0 dòng bất thường", "Trống dữ liệu đơn hàng", "DQ_VOLUME", "M.DQ02.ZERO",
            {"rows_inserted": 0}, True, "EARLY_DETECTION", "P1", history=vol_hist, earliest_min=190, impact_min=300, split="val"),
        _mk("DQ-02", 3, "FINANCE", "Tải lặp 2 lần trong cùng kỳ", "Nhân đôi sổ cái giao dịch", "DQ_VOLUME", "M.DQ02.RELOAD",
            {"rows_inserted": 10050, "reload_count": 2}, True, "EARLY_DETECTION", "P1", history=vol_hist, earliest_min=200, impact_min=300, split="holdout"),
        _mk("DQ-02", 4, "TELECOM", "Suy giảm sản lượng kéo dài (CUSUM)", "Rò rỉ lưu lượng cước âm thầm", "DQ_VOLUME", "M.DQ02.DEC",
            {"rows_inserted": 9350}, True, "EARLY_DETECTION", "P2", history=[10000, 9850, 9750, 9650, 9550, 9450, 9400], stochastic=True, earliest_min=220, impact_min=300, split="dev"),
        _mk("DQ-02", 5, "CUSTOMER", "Sản lượng ngày bình thường trong dải MAD", "Hoạt động ổn định", "DQ_VOLUME", "M.DQ02.OK",
            {"rows_inserted": 10060}, False, "EARLY_DETECTION", "P2", history=vol_hist, stochastic=True, split="val", case_kind="negative"),
        _mk("DQ-02", 6, "BANKING", "Ngày lễ giảm nhẹ -25% hợp lệ", "Không báo giả ngày lễ", "DQ_VOLUME", "M.DQ02.HOL",
            {"rows_inserted": 7500, "is_holiday": True}, False, "EARLY_DETECTION", "P2", history=vol_hist, split="holdout", case_kind="boundary_fp"),
        _mk("DQ-02", 7, "ECOMMERCE", "Thiếu quan sát sản lượng (cold-start/missing)", "Không suy diễn PASS", "DQ_VOLUME", "M.DQ02.MISS",
            {"missing_observation": True}, False, "EARLY_DETECTION", "P2", gt_insuff=True, history=vol_hist, split="dev", case_kind="missing_data"),
        _mk("DQ-02", 8, "FINANCE", "Ngày lễ mất 80% dữ liệu rồi phục hồi kỳ sau", "Bảo vệ an toàn P1 ngày lễ + recovery", "DQ_VOLUME", "M.DQ02.REC",
            {"rows_inserted": 2000, "is_holiday": True}, True, "RECOVERY", "P1", history=vol_hist,
            recovery_payload={"rows_inserted": 10050}, earliest_min=190, impact_min=300, split="holdout", case_kind="recovery"),
    ]

    # ---- DQ-03 COMPLETENESS (8 templates) ----
    specs += [
        _mk("DQ-03", 1, "CUSTOMER", "Tăng đột biến tỷ lệ NULL cột định danh", "Sai lệch định danh khách hàng", "DQ_COMPLETENESS", "M.DQ03.NULL",
            {"null_rate": 0.14, "denominator": 5000}, True, "EARLY_DETECTION", "P1", stochastic=True, earliest_min=200, impact_min=300, split="dev"),
        _mk("DQ-03", 2, "ECOMMERCE", "Tăng đột biến chuỗi rỗng (empty string)", "Mất địa chỉ giao hàng", "DQ_COMPLETENESS", "M.DQ03.EMP",
            {"empty_string_rate": 0.11, "denominator": 4000}, True, "EARLY_DETECTION", "P1", earliest_min=210, impact_min=300, split="val"),
        _mk("DQ-03", 3, "BANKING", "Giá trị mặc định sentinel tăng bất thường", "Lấp mã giả 999999 vào báo cáo", "DQ_COMPLETENESS", "M.DQ03.DEF",
            {"default_value_rate": 0.09, "denominator": 3000}, True, "EARLY_DETECTION", "P2", earliest_min=220, impact_min=300, split="holdout"),
        _mk("DQ-03", 4, "FINANCE", "Thiếu partition ngày 2026-12-20", "Thiếu cả ngày hạch toán", "DQ_COMPLETENESS", "M.DQ03.PART",
            {"missing_partitions": ["2026-12-20"]}, True, "DETECTIVE", "P1", split="dev"),
        _mk("DQ-03", 5, "TELECOM", "Tải thiếu một phần batch (72%)", "Mất một phần cước thuê bao", "DQ_COMPLETENESS", "M.DQ03.PBL",
            {"batch_completeness_ratio": 0.72}, True, "DETECTIVE", "P1", split="val"),
        _mk("DQ-03", 6, "CUSTOMER", "Tỷ lệ NULL/rỗng bình thường đạt chuẩn", "Hoạt động bình thường", "DQ_COMPLETENESS", "M.DQ03.OK",
            {"null_rate": 0.005, "empty_string_rate": 0.002, "denominator": 5000}, False, "EARLY_DETECTION", "P2", stochastic=True, split="holdout", case_kind="negative"),
        _mk("DQ-03", 7, "BANKING", "Mẫu số bằng 0 khi tính tỷ lệ NULL", "Trả SKIP, không nổ chia 0", "DQ_COMPLETENESS", "M.DQ03.ZDEN",
            {"null_rate": 0.0, "denominator": 0}, False, "DETECTIVE", "P2", gt_insuff=True, split="dev", case_kind="missing_data"),
        _mk("DQ-03", 8, "FINANCE", "Thiếu nhóm nghiệp vụ rồi nạp bổ sung phục hồi", "Xác minh đo lại đủ nhóm", "DQ_COMPLETENESS", "M.DQ03.REC",
            {"missing_business_groups": ["SME_LOAN"]}, True, "RECOVERY", "P1",
            recovery_payload={"null_rate": 0.004, "denominator": 5000}, split="holdout", case_kind="recovery"),
    ]

    # ---- DQ-04 UNIQUENESS (8 templates) ----
    specs += [
        _mk("DQ-04", 1, "BANKING", "Trùng khóa chính giao dịch (PK)", "Ghi nhận trùng chuyển khoản", "DQ_UNIQUENESS", "M.DQ04.PK",
            {"duplicate_count": 12, "total_rows": 10000, "key_type": "primary_key"}, True, "DETECTIVE", "P1", split="dev"),
        _mk("DQ-04", 2, "ECOMMERCE", "Trùng khóa tổ hợp (order_id, line_id)", "Nhân đôi dòng đơn hàng", "DQ_UNIQUENESS", "M.DQ04.COMP",
            {"duplicate_count": 5, "total_rows": 8000, "key_type": "composite_key"}, True, "DETECTIVE", "P1", split="val"),
        _mk("DQ-04", 3, "FINANCE", "Trùng bản ghi xuyên partition do retry", "Phình doanh thu lũy kế", "DQ_UNIQUENESS", "M.DQ04.XPART",
            {"cross_partition_dup_count": 25, "total_rows": 20000, "key_type": "cross_partition"}, True, "DETECTIVE", "P1", split="holdout"),
        _mk("DQ-04", 4, "TELECOM", "Trùng bản ghi cước do retry job", "Tính cước 2 lần cho khách", "DQ_UNIQUENESS", "M.DQ04.RET",
            {"retry_dup_count": 8, "total_rows": 15000, "key_type": "retry_duplicate"}, True, "DETECTIVE", "P1", split="dev"),
        _mk("DQ-04", 5, "CUSTOMER", "Không có bản ghi trùng khóa", "Duy nhất đạt chuẩn", "DQ_UNIQUENESS", "M.DQ04.OK",
            {"duplicate_count": 0, "total_rows": 12000, "key_type": "business_key"}, False, "DETECTIVE", "P2", split="val", case_kind="negative"),
        _mk("DQ-04", 6, "BANKING", "Tổng số dòng bằng 0 (không đủ mẫu đánh giá)", "Trả SKIP", "DQ_UNIQUENESS", "M.DQ04.ZDEN",
            {"duplicate_count": 0, "total_rows": 0}, False, "DETECTIVE", "P2", gt_insuff=True, split="holdout", case_kind="missing_data"),
        _mk("DQ-04", 7, "ECOMMERCE", "Ngoại lệ duplicate sandbox đã phê duyệt", "Không tạo cảnh báo giả", "DQ_UNIQUENESS", "M.DQ04.EXC",
            {"duplicate_count": 3, "total_rows": 1000, "approved_exception": True, "exception_id": "EX-04"}, False, "DETECTIVE", "P3", split="dev", case_kind="approved_exception"),
        _mk("DQ-04", 8, "FINANCE", "Khử trùng giao dịch ghi nhận 2 lần & đo lại", "Xác minh duplicate_count=0", "DQ_UNIQUENESS", "M.DQ04.REC",
            {"duplicate_count": 15, "total_rows": 10000, "key_type": "double_transaction"}, True, "RECOVERY", "P1",
            recovery_payload={"duplicate_count": 0, "total_rows": 10000, "key_type": "double_transaction"}, split="holdout", case_kind="recovery"),
    ]

    # ---- DQ-05 VALIDITY (8 templates) ----
    specs += [
        _mk("DQ-05", 1, "CUSTOMER", "Sai định dạng mã số thuế / CCCD 12 số", "Lỗi đối chiếu danh bạ", "DQ_VALIDITY", "M.DQ05.FMT",
            {"invalid_count": 120, "denominator": 5000, "rule_type": "format"}, True, "DETECTIVE", "P2", split="dev"),
        _mk("DQ-05", 2, "BANKING", "Số tiền giao dịch âm không được phép", "Sai lệch hạch toán", "DQ_VALIDITY", "M.DQ05.NEG",
            {"invalid_count": 35, "denominator": 2000, "rule_type": "forbidden_negative"}, True, "DETECTIVE", "P1", split="val"),
        _mk("DQ-05", 3, "FINANCE", "Vi phạm điều kiện đa cột (end_date < start_date)", "Hợp đồng tín dụng sai logic", "DQ_VALIDITY", "M.DQ05.MCOL",
            {"invalid_count": 40, "denominator": 1000, "rule_type": "multi_column"}, True, "PREVENTIVE", "P1", split="holdout"),
        _mk("DQ-05", 4, "ECOMMERCE", "Mã danh mục sản phẩm không tồn tại", "Vỡ phân loại ngành hàng", "DQ_VALIDITY", "M.DQ05.CAT",
            {"invalid_count": 90, "denominator": 3000, "rule_type": "catalog_code"}, True, "DETECTIVE", "P2", split="dev"),
        _mk("DQ-05", 5, "TELECOM", "Sai precision/scale vượt ngưỡng", "Cắt cụt đơn giá cước", "DQ_VALIDITY", "M.DQ05.PREC",
            {"invalid_count": 60, "denominator": 2000, "rule_type": "precision_scale"}, True, "DETECTIVE", "P2", split="val"),
        _mk("DQ-05", 6, "BANKING", "Toàn bộ bản ghi hợp lệ miền & định dạng", "Đạt yêu cầu", "DQ_VALIDITY", "M.DQ05.OK",
            {"invalid_count": 1, "denominator": 5000, "rule_type": "range"}, False, "DETECTIVE", "P2", split="holdout", case_kind="negative"),
        _mk("DQ-05", 7, "CUSTOMER", "Thiếu quan sát kiểm tra hợp lệ", "Trả SKIP", "DQ_VALIDITY", "M.DQ05.MISS",
            {"missing_observation": True}, False, "DETECTIVE", "P2", gt_insuff=True, split="dev", case_kind="missing_data"),
        _mk("DQ-05", 8, "FINANCE", "Sửa ngày không hợp lệ & xác minh phục hồi", "Đo lại tỷ lệ lỗi = 0", "DQ_VALIDITY", "M.DQ05.REC",
            {"invalid_count": 80, "denominator": 2000, "rule_type": "invalid_date"}, True, "RECOVERY", "P1",
            recovery_payload={"invalid_count": 0, "denominator": 2000, "rule_type": "invalid_date"}, split="holdout", case_kind="recovery"),
    ]

    # ---- DQ-06 CONSISTENCY (8 templates) ----
    specs += [
        _mk("DQ-06", 1, "CUSTOMER", "Cùng khách hàng khác ngày sinh giữa CRM và Core", "Sai hồ sơ định danh", "DQ_CONSISTENCY", "M.DQ06.ENT",
            {"conflict_count": 45, "denominator": 5000, "consistency_type": "same_entity_conflict"}, True, "DETECTIVE", "P1", split="dev"),
        _mk("DQ-06", 2, "FINANCE", "Giá trị tổng hợp mâu thuẫn giữa hai bảng sổ cái", "Lệch báo cáo kiểm toán", "DQ_CONSISTENCY", "M.DQ06.XTBL",
            {"conflict_count": 30, "denominator": 2000, "consistency_type": "cross_table_value"}, True, "DETECTIVE", "P1", split="val"),
        _mk("DQ-06", 3, "BANKING", "Lệch đơn vị đo / tỷ giá USD-VND giữa hai bảng", "Sai quy đổi ngoại tệ", "DQ_CONSISTENCY", "M.DQ06.FX",
            {"conflict_count": 18, "denominator": 1000, "consistency_type": "fx_unit_mismatch"}, True, "DETECTIVE", "P1", split="holdout"),
        _mk("DQ-06", 4, "ECOMMERCE", "Trạng thái đơn hàng không đồng nhất (PAID vs CANCELLED)", "Sai doanh thu ghi nhận", "DQ_CONSISTENCY", "M.DQ06.ST",
            {"conflict_count": 22, "denominator": 3000, "consistency_type": "business_state_conflict"}, True, "DETECTIVE", "P2", split="dev"),
        _mk("DQ-06", 5, "TELECOM", "Dữ liệu nhất quán 100% giữa các bảng", "Hoạt động bình thường", "DQ_CONSISTENCY", "M.DQ06.OK",
            {"conflict_count": 0, "denominator": 4000, "consistency_type": "cross_table_value"}, False, "DETECTIVE", "P2", split="val", case_kind="negative"),
        _mk("DQ-06", 6, "CUSTOMER", "Bảng nhỏ 5 dòng không đủ mẫu số đánh giá", "Trả SKIP chống FP bảng nhỏ", "DQ_CONSISTENCY", "M.DQ06.SM",
            {"conflict_count": 0, "denominator": 5, "consistency_type": "same_entity_conflict"}, False, "DETECTIVE", "P3", gt_insuff=True, split="holdout", case_kind="missing_data"),
        _mk("DQ-06", 7, "FINANCE", "Chênh lệch nhất quán có ngoại lệ đã phê duyệt", "Không tạo cảnh báo giả", "DQ_CONSISTENCY", "M.DQ06.EXC",
            {"conflict_count": 5, "denominator": 1000, "approved_exception": True, "exception_id": "EX-06"}, False, "DETECTIVE", "P2", split="dev", case_kind="approved_exception"),
        _mk("DQ-06", 8, "BANKING", "Đồng bộ lại trạng thái mâu thuẫn & xác minh phục hồi", "Đo lại conflict_count=0", "DQ_CONSISTENCY", "M.DQ06.REC",
            {"conflict_count": 20, "denominator": 2000, "consistency_type": "status_inconsistency"}, True, "RECOVERY", "P1",
            recovery_payload={"conflict_count": 0, "denominator": 2000, "consistency_type": "status_inconsistency"}, split="holdout", case_kind="recovery"),
    ]

    # ---- DQ-07 REFERENTIAL INTEGRITY (8 templates) ----
    specs += [
        _mk("DQ-07", 1, "ECOMMERCE", "Bản ghi đơn hàng mồ côi không có mã khách hàng", "Mất đơn khi JOIN mart", "DQ_REFERENTIAL", "M.DQ07.ORPH",
            {"orphan_count": 30, "denominator": 5000, "ri_type": "orphan"}, True, "DETECTIVE", "P1", split="dev"),
        _mk("DQ-07", 2, "BANKING", "Thiếu bảng dimension chi nhánh", "Hỏng phân bổ chi nhánh", "DQ_REFERENTIAL", "M.DQ07.MDIM",
            {"orphan_count": 150, "denominator": 5000, "ri_type": "missing_dimension"}, True, "DETECTIVE", "P1", split="val"),
        _mk("DQ-07", 3, "FINANCE", "Khóa tham chiếu danh mục đã hết hiệu lực", "Hạch toán vào mã đã đóng", "DQ_REFERENTIAL", "M.DQ07.EXP",
            {"orphan_count": 25, "denominator": 3000, "ri_type": "expired_reference"}, True, "DETECTIVE", "P2", split="holdout"),
        _mk("DQ-07", 4, "TELECOM", "Quan hệ 1-N ngoài dự kiến (join_ratio=1.35)", "Nhân bản cước khi join", "DQ_REFERENTIAL", "M.DQ07.FAN",
            {"join_ratio": 1.35, "orphan_count": 0, "denominator": 4000, "ri_type": "cardinality"}, True, "DETECTIVE", "P1", split="dev"),
        _mk("DQ-07", 5, "CUSTOMER", "Late-arriving dimension trong grace period -> WARN theo dõi", "Phân biệt với lỗi cứng", "DQ_REFERENTIAL", "M.DQ07.LATE",
            {"orphan_count": 20, "denominator": 5000, "late_arriving_grace_active": True, "ri_type": "late_dimension"}, True, "EARLY_DETECTION", "P2", earliest_min=240, impact_min=300, split="val"),
        _mk("DQ-07", 6, "ECOMMERCE", "Toàn vẹn tham chiếu đạt 100%", "Không có orphan", "DQ_REFERENTIAL", "M.DQ07.OK",
            {"orphan_count": 0, "denominator": 5000, "join_ratio": 1.0}, False, "DETECTIVE", "P2", split="holdout", case_kind="negative"),
        _mk("DQ-07", 7, "BANKING", "Thiếu quan sát khóa ngoại (denominator=0)", "Trả SKIP", "DQ_REFERENTIAL", "M.DQ07.ZDEN",
            {"orphan_count": 0, "denominator": 0}, False, "DETECTIVE", "P2", gt_insuff=True, split="dev", case_kind="missing_data"),
        _mk("DQ-07", 8, "FINANCE", "Nạp bổ sung dimension & đo lại hết orphan", "Xác minh phục hồi RI", "DQ_REFERENTIAL", "M.DQ07.REC",
            {"orphan_count": 40, "denominator": 4000, "ri_type": "invalid_parent_child"}, True, "RECOVERY", "P1",
            recovery_payload={"orphan_count": 0, "denominator": 4000, "ri_type": "invalid_parent_child"}, split="holdout", case_kind="recovery"),
    ]

    # ---- DQ-08 DISTRIBUTION DRIFT (8 templates) ----
    specs += [
        _mk("DQ-08", 1, "ECOMMERCE", "Doanh thu tổng không đổi nhưng cơ cấu sản phẩm đổi mạnh (PSI)", "Lệch danh mục hàng bán", "DQ_DRIFT", "M.DQ08.PSI",
            {"actual_distribution": {"A": 100, "B": 800, "C": 100}, "expected_distribution": {"A": 600, "B": 200, "C": 200}, "denominator": 1000},
            True, "EARLY_DETECTION", "P2", stochastic=True, earliest_min=200, impact_min=300, split="dev"),
        _mk("DQ-08", 2, "BANKING", "Mean ổn định nhưng p95 nhảy vọt gấp 4 lần", "Bất thường giao dịch giá trị lớn", "DQ_DRIFT", "M.DQ08.TAIL",
            {"p95": 880.0, "p95_history": [200.0, 205.0, 198.0, 202.0, 201.0, 199.0], "denominator": 5000},
            True, "EARLY_DETECTION", "P1", stochastic=True, earliest_min=190, impact_min=300, split="val"),
        _mk("DQ-08", 3, "TELECOM", "Bùng nổ cardinality cột mã gói cước gấp 5 lần", "Vỡ báo cáo BI", "DQ_DRIFT", "M.DQ08.CARD",
            {"cardinality_count": 500, "baseline_cardinality": 100, "denominator": 5000}, True, "EARLY_DETECTION", "P1", earliest_min=210, impact_min=300, split="holdout"),
        _mk("DQ-08", 4, "FINANCE", "Regime shift kéo dài 10 ngày chưa được duyệt", "Không tự học drift kéo dài", "DQ_DRIFT", "M.DQ08.REG",
            {"persistent_drift_days": 10, "denominator": 4000}, True, "EARLY_DETECTION", "P2", earliest_min=230, impact_min=300, split="dev"),
        _mk("DQ-08", 5, "ECOMMERCE", "Biến động phân phối nhẹ ngày lễ hợp lệ", "Không báo động giả ngày lễ", "DQ_DRIFT", "M.DQ08.HOL",
            {"actual_distribution": {"A": 460, "B": 540}, "expected_distribution": {"A": 600, "B": 400}, "denominator": 1000, "is_holiday": True},
            False, "EARLY_DETECTION", "P2", split="val", case_kind="boundary_fp"),
        _mk("DQ-08", 6, "CUSTOMER", "Thay đổi phân phối do migration đã phê duyệt", "Expected business change", "DQ_DRIFT", "M.DQ08.MIG",
            {"actual_distribution": {"A": 100, "B": 900}, "expected_distribution": {"A": 900, "B": 100}, "approved_migration": True, "denominator": 1000},
            False, "EARLY_DETECTION", "P2", split="holdout", case_kind="approved_exception"),
        _mk("DQ-08", 7, "BANKING", "Dữ liệu thưa mẫu số nhỏ (n=12)", "Trả SKIP chống FP mẫu nhỏ", "DQ_DRIFT", "M.DQ08.SPARSE",
            {"actual_distribution": {"A": 2, "B": 10}, "expected_distribution": {"A": 6, "B": 6}, "denominator": 12},
            False, "EARLY_DETECTION", "P3", gt_insuff=True, split="dev", case_kind="missing_data"),
        _mk("DQ-08", 8, "TELECOM", "Biến mất nhóm danh mục cũ rồi khôi phục lại", "Xác minh recovery phân phối", "DQ_DRIFT", "M.DQ08.REC",
            {"actual_distribution": {"A": 800, "NEW": 200}, "expected_distribution": {"A": 800, "OLD": 200}, "denominator": 1000},
            True, "RECOVERY", "P1",
            recovery_payload={"actual_distribution": {"A": 790, "OLD": 210}, "expected_distribution": {"A": 800, "OLD": 200}, "denominator": 1000},
            earliest_min=200, impact_min=300, split="holdout", case_kind="recovery"),
    ]

    # ---- DQ-09 SCHEMA DRIFT (8 templates) ----
    s_add_null = copy.deepcopy(base_schema); s_add_null["columns"]["extra_note"] = {"type": "VARCHAR", "nullable": True}
    s_add_req = copy.deepcopy(base_schema); s_add_req["columns"]["req_flag"] = {"type": "VARCHAR", "nullable": False}
    s_len_red = copy.deepcopy(base_schema); s_len_red["columns"]["code"]["max_length"] = 10
    s_pk_chg = copy.deepcopy(base_schema); s_pk_chg["primary_key"] = ["tx_id", "code"]
    s_del_col = copy.deepcopy(base_schema); del s_del_col["columns"]["amount"]
    specs += [
        _mk("DQ-09", 1, "BANKING", "Thêm cột NOT NULL không default (BREAKING)", "Vỡ luồng insert ETL", "DQ_SCHEMA", "M.DQ09.REQ",
            {"prev_schema": base_schema, "curr_schema": s_add_req}, True, "PREVENTIVE", "P1", earliest_min=150, impact_min=300, split="dev"),
        _mk("DQ-09", 2, "FINANCE", "Giảm độ dài cột VARCHAR 50->10 (BREAKING)", "Cắt cụt mã chứng từ", "DQ_SCHEMA", "M.DQ09.LEN",
            {"prev_schema": base_schema, "curr_schema": s_len_red}, True, "PREVENTIVE", "P1", earliest_min=160, impact_min=300, split="val"),
        _mk("DQ-09", 3, "ECOMMERCE", "Thay đổi khóa chính bảng (BREAKING)", "Hỏng logic merge/upsert", "DQ_SCHEMA", "M.DQ09.PK",
            {"prev_schema": base_schema, "curr_schema": s_pk_chg}, True, "PREVENTIVE", "P1", earliest_min=170, impact_min=300, split="holdout"),
        _mk("DQ-09", 4, "CUSTOMER", "Xóa cột nghiệp vụ amount (BREAKING)", "Gãy báo cáo downstream", "DQ_SCHEMA", "M.DQ09.DEL",
            {"prev_schema": base_schema, "curr_schema": s_del_col}, True, "PREVENTIVE", "P1", earliest_min=175, impact_min=300, split="dev"),
        _mk("DQ-09", 5, "TELECOM", "Thêm cột nullable tương thích ngược (BACKWARD_COMPATIBLE)", "Không chặn pipeline", "DQ_SCHEMA", "M.DQ09.ADDN",
            {"prev_schema": base_schema, "curr_schema": s_add_null}, False, "PREVENTIVE", "P2", split="val", case_kind="negative"),
        _mk("DQ-09", 6, "BANKING", "Thay đổi schema đã được phê duyệt trước", "Approved change", "DQ_SCHEMA", "M.DQ09.APPR",
            {"prev_schema": base_schema, "curr_schema": s_add_req, "approved_schema_change": True}, False, "PREVENTIVE", "P2", split="holdout", case_kind="approved_exception"),
        _mk("DQ-09", 7, "FINANCE", "Thiếu snapshot schema đầu vào (UNKNOWN)", "Trả SKIP", "DQ_SCHEMA", "M.DQ09.MISS",
            {"missing_observation": True}, False, "PREVENTIVE", "P2", gt_insuff=True, split="dev", case_kind="missing_data"),
        _mk("DQ-09", 8, "ECOMMERCE", "Khôi phục schema tương thích sau breaking change", "Xác minh recovery schema", "DQ_SCHEMA", "M.DQ09.REC",
            {"prev_schema": base_schema, "curr_schema": s_del_col}, True, "RECOVERY", "P1",
            recovery_payload={"prev_schema": base_schema, "curr_schema": base_schema}, earliest_min=180, impact_min=300, split="holdout", case_kind="recovery"),
    ]

    # ---- DQ-10 PIPELINE HEALTH (8 templates) ----
    specs += [
        _mk("DQ-10", 1, "BANKING", "Job ETL không khởi chạy theo lịch (NOT_STARTED)", "Trễ toàn bộ chuỗi sáng", "DQ_PIPELINE", "M.DQ10.NS",
            {"job_status": "NOT_STARTED"}, True, "EARLY_DETECTION", "P1", earliest_min=120, impact_min=300, split="dev"),
        _mk("DQ-10", 2, "FINANCE", "Job treo (HUNG) giữa quá trình xử lý", "Không thể chốt sổ đúng hạn", "DQ_PIPELINE", "M.DQ10.HUNG",
            {"job_status": "HUNG", "job_runtime_min": 210}, True, "EARLY_DETECTION", "P1", earliest_min=150, impact_min=300, split="val"),
        _mk("DQ-10", 3, "ECOMMERCE", "Job báo SUCCESS nhưng nạp 0 dòng", "Trống dữ liệu dù scheduler xanh", "DQ_PIPELINE", "M.DQ10.ZROW",
            {"job_status": "SUCCESS", "rows_loaded": 0}, True, "EARLY_DETECTION", "P1", earliest_min=180, impact_min=300, split="holdout"),
        _mk("DQ-10", 4, "TELECOM", "Retry liên tục 4 lần và lỗi dependency", "Tắc nghẽn cụm ETL", "DQ_PIPELINE", "M.DQ10.RET",
            {"job_status": "RUNNING", "retry_count": 4, "dependency_failed": True}, True, "EARLY_DETECTION", "P1", stochastic=True, earliest_min=190, impact_min=300, split="dev"),
        _mk("DQ-10", 5, "CUSTOMER", "Pipeline chạy thành công đúng thời gian", "Hoạt động bình thường", "DQ_PIPELINE", "M.DQ10.OK",
            {"job_status": "SUCCESS", "rows_loaded": 15000, "job_runtime_min": 35, "retry_count": 0}, False, "EARLY_DETECTION", "P2", stochastic=True, split="val", case_kind="negative"),
        _mk("DQ-10", 6, "BANKING", "Pipeline dừng trong cửa sổ bảo trì", "Không phát cảnh báo giả", "DQ_PIPELINE", "M.DQ10.MAINT",
            {"job_status": "NOT_STARTED", "in_maintenance": True}, False, "EARLY_DETECTION", "P2", split="holdout", case_kind="maintenance"),
        _mk("DQ-10", 7, "FINANCE", "Thiếu telemetry trạng thái pipeline", "Trả SKIP", "DQ_PIPELINE", "M.DQ10.MISS",
            {"missing_observation": True}, False, "EARLY_DETECTION", "P2", gt_insuff=True, split="dev", case_kind="missing_data"),
        _mk("DQ-10", 8, "ECOMMERCE", "Batch bị chạy trùng sau đó sửa và chạy lại sạch", "Xác minh recovery pipeline", "DQ_PIPELINE", "M.DQ10.REC",
            {"job_status": "SUCCESS", "run_count_for_period": 2}, True, "RECOVERY", "P1",
            recovery_payload={"job_status": "SUCCESS", "run_count_for_period": 1, "rows_loaded": 12000}, earliest_min=170, impact_min=300, split="holdout", case_kind="recovery"),
    ]

    # ---- DQ-11 BUSINESS RECONCILIATION (8 templates) ----
    specs += [
        _mk("DQ-11", 1, "FINANCE", "Đầu kỳ + Phát sinh != Cuối kỳ (Decimal exact)", "Lệch cân đối sổ cái", "DQ_RECONCILIATION", "M.DQ11.BAL",
            {"recon_type": "opening_closing_balance", "opening_balance": "1000000.00", "movement_total": "250000.50", "closing_balance": "1240000.50"},
            True, "DETECTIVE", "P1", split="dev"),
        _mk("DQ-11", 2, "BANKING", "Count giao dịch khớp nhưng tổng tiền lệch", "Sai số tiền chuyển khoản", "DQ_RECONCILIATION", "M.DQ11.AMT",
            {"source_count": 5000, "target_count": 5000, "source_amount": "50000000.00", "target_amount": "49500000.00"},
            True, "DETECTIVE", "P1", split="val"),
        _mk("DQ-11", 3, "ECOMMERCE", "Tổng chi tiết đơn hàng khác tổng header", "Sai báo cáo doanh thu", "DQ_RECONCILIATION", "M.DQ11.PC",
            {"recon_type": "parent_child", "parent_amount": "100000.00", "child_amounts": ["40000.00", "52000.00"]},
            True, "DETECTIVE", "P1", split="holdout"),
        _mk("DQ-11", 4, "FINANCE", "Dữ liệu bị thay đổi sau khi báo cáo đã công bố", "Sai lệch số đã gửi lãnh đạo", "DQ_RECONCILIATION", "M.DQ11.PUB",
            {"published_amount": "9000000.00", "current_amount": "8950000.00"}, True, "DETECTIVE", "P1", split="dev"),
        _mk("DQ-11", 5, "BANKING", "Sai khác làm tròn 0.02 trong tolerance 0.05 (Decimal)", "WITHIN_TOLERANCE -> PASS", "DQ_RECONCILIATION", "M.DQ11.TOL",
            {"source_amount": "1000000.00", "target_amount": "1000000.02", "abs_tolerance": "0.05"}, False, "DETECTIVE", "P2", split="val", case_kind="boundary_fp"),
        _mk("DQ-11", 6, "FINANCE", "Bút toán điều chỉnh đã phê duyệt khớp cân đối", "MATCHED sau điều chỉnh", "DQ_RECONCILIATION", "M.DQ11.ADJ",
            {"source_amount": "100000.00", "target_amount": "105000.00", "approved_adjustment_amount": "5000.00"}, False, "DETECTIVE", "P2", split="holdout", case_kind="approved_exception"),
        _mk("DQ-11", 7, "TELECOM", "Cửa sổ chốt số nguồn và đích chưa tương đương", "PENDING_SETTLEMENT -> SKIP", "DQ_RECONCILIATION", "M.DQ11.WIN",
            {"source_amount": "1000", "target_amount": "800", "source_window": "T00..23", "target_window": "T00..18"}, False, "DETECTIVE", "P2", gt_insuff=True, split="dev", case_kind="missing_data"),
        _mk("DQ-11", 8, "ECOMMERCE", "Lệch do nhân đôi join sau đó nạp lại khớp 100%", "Xác minh recovery đối soát", "DQ_RECONCILIATION", "M.DQ11.REC",
            {"source_count": 1000, "target_count": 2000, "source_amount": "100000.00", "target_amount": "200000.00"}, True, "RECOVERY", "P1",
            recovery_payload={"source_count": 1000, "target_count": 1000, "source_amount": "100000.00", "target_amount": "100000.00"}, split="holdout", case_kind="recovery"),
    ]

    # ---- DQ-12 LINEAGE IMPACT & RCA (8 templates) ----
    specs += [
        _mk("DQ-12", 1, "BANKING", "Một nguồn banking lỗi lan sang stg/dwh và báo cáo finance", "Ảnh hưởng đa domain", "DQ_VOLUME", "M.DQ12.CROSS",
            {"rows_inserted": 0}, True, "EARLY_DETECTION", "P1", history=vol_hist,
            lineage_signals=[
                {"asset_fqn": "dwh.banking.raw_banking_t01", "signal_id": "L1", "evidence": "rows=0", "severity": "Cao"},
                {"asset_fqn": "dwh.banking.stg_banking_t04", "signal_id": "L2", "evidence": "rows=0", "severity": "Cao"},
                {"asset_fqn": "mart.finance.rpt_finance_m1", "signal_id": "L3", "evidence": "recon diff", "severity": "Cao"},
            ],
            expected_root="dwh.banking.raw_banking_t01",
            expected_impact=["dwh.banking.stg_banking_t04", "dwh.banking.aux_banking_t10", "dwh.banking.dwh_banking_t07", "mart.banking.rpt_banking_m1", "bi.banking.dash_banking_exec", "mart.finance.rpt_finance_m1", "bi.finance.dash_finance_exec"],
            earliest_min=180, impact_min=300, split="dev"),
        _mk("DQ-12", 2, "BANKING", "Hai nguồn độc lập cùng gây lỗi bảng dwh_banking_t07", "Cần giữ đủ cả 2 gốc Top-3", "DQ_VOLUME", "M.DQ12.DUAL",
            {"rows_inserted": 0}, True, "EARLY_DETECTION", "P1", history=vol_hist,
            lineage_signals=[
                {"asset_fqn": "dwh.banking.raw_banking_t01", "signal_id": "D1", "evidence": "null", "severity": "Cao"},
                {"asset_fqn": "dwh.banking.raw_banking_t02", "signal_id": "D2", "evidence": "dup", "severity": "Cao"},
                {"asset_fqn": "dwh.banking.dwh_banking_t07", "signal_id": "D3", "evidence": "bad sum", "severity": "Cao"},
            ],
            expected_root="dwh.banking.raw_banking_t01",
            expected_impact=["dwh.banking.stg_banking_t04", "dwh.banking.aux_banking_t10", "dwh.banking.dwh_banking_t07", "mart.banking.rpt_banking_m1", "bi.banking.dash_banking_exec", "mart.finance.rpt_finance_m1", "bi.finance.dash_finance_exec"],
            earliest_min=185, impact_min=300, split="val"),
        _mk("DQ-12", 3, "CUSTOMER", "Bảng Tier 4 ảnh hưởng trực tiếp báo cáo Tier 1", "Đề xuất nâng ưu tiên P1", "DQ_COMPLETENESS", "M.DQ12.T4",
            {"null_rate": 0.20, "denominator": 2000}, True, "EARLY_DETECTION", "P1",
            lineage_signals=[{"asset_fqn": "dwh.customer.aux_customer_t09", "signal_id": "T4", "evidence": "null=20%", "severity": "Cao"}],
            expected_root="dwh.customer.aux_customer_t09",
            expected_impact=["mart.finance.rpt_finance_m2", "bi.finance.dash_finance_exec"],
            earliest_min=195, impact_min=300, split="holdout"),
        _mk("DQ-12", 4, "ECOMMERCE", "Downstream lỗi độc lập trong khi upstream khỏe mạnh", "Phân loại INDEPENDENT_INCIDENT", "DQ_CONSISTENCY", "M.DQ12.IND",
            {"conflict_count": 25, "denominator": 2000}, True, "EARLY_DETECTION", "P1",
            lineage_signals=[{"asset_fqn": "dwh.ecommerce.dwh_ecommerce_t07", "signal_id": "I1", "evidence": "sql bug", "severity": "Cao"}],
            expected_root="dwh.ecommerce.dwh_ecommerce_t07",
            expected_impact=["mart.ecommerce.rpt_ecommerce_m1", "bi.ecommerce.dash_ecommerce_exec"],
            earliest_min=210, impact_min=300, split="dev"),
        _mk("DQ-12", 5, "TELECOM", "Toàn bộ chuỗi lineage bình thường không có tín hiệu lỗi", "Không sinh sự cố", "DQ_VOLUME", "M.DQ12.OK",
            {"rows_inserted": 10040}, False, "EARLY_DETECTION", "P2", history=vol_hist, split="val", case_kind="negative"),
        _mk("DQ-12", 6, "FINANCE", "Thiếu liên kết lineage / thiếu dữ liệu quan sát", "Trả SKIP / UNKNOWN_CAUSE", "DQ_VOLUME", "M.DQ12.MISS",
            {"missing_observation": True}, False, "EARLY_DETECTION", "P2", gt_insuff=True, history=vol_hist, split="holdout", case_kind="missing_data"),
        _mk("DQ-12", 7, "CUSTOMER", "Sự cố trong bảo trì định kỳ không lan truyền cảnh báo", "Trả SKIP", "DQ_VOLUME", "M.DQ12.MAINT",
            {"rows_inserted": 0, "in_maintenance": True}, False, "EARLY_DETECTION", "P2", history=vol_hist, split="dev", case_kind="maintenance"),
        _mk("DQ-12", 8, "BANKING", "Upstream phục hồi nhưng chỉ đóng sau khi downstream PASS", "Xác minh recovery cả chuỗi", "DQ_VOLUME", "M.DQ12.REC",
            {"rows_inserted": 0}, True, "RECOVERY", "P1", history=vol_hist,
            recovery_payload={"rows_inserted": 10050},
            lineage_signals=[{"asset_fqn": "dwh.banking.raw_banking_t01", "signal_id": "R1", "evidence": "rows=0", "severity": "Cao"}],
            expected_root="dwh.banking.raw_banking_t01",
            expected_impact=["dwh.banking.stg_banking_t04", "dwh.banking.aux_banking_t10", "dwh.banking.dwh_banking_t07", "mart.banking.rpt_banking_m1", "bi.banking.dash_banking_exec", "mart.finance.rpt_finance_m1", "bi.finance.dash_finance_exec"],
            earliest_min=180, impact_min=300, split="holdout", case_kind="recovery"),
    ]

    # ---- DQ-13 DATA TIMELINESS (8 templates) ----
    specs += [
        _mk("DQ-13", 1, "ECOMMERCE", "Tỷ lệ dữ liệu đến muộn (late arriving) vượt 12%", "Thiếu đơn trong báo cáo ngày", "DQ_TIMELINESS", "M.DQ13.LATE",
            {"late_arriving_rate": 0.12}, True, "EARLY_DETECTION", "P2", earliest_min=220, impact_min=300, split="dev"),
        _mk("DQ-13", 2, "BANKING", "Phát hiện bản ghi mang timestamp tương lai", "Hỏng cửa sổ tăng trưởng", "DQ_TIMELINESS", "M.DQ13.FUT",
            {"future_ts_count": 4}, True, "DETECTIVE", "P1", split="val"),
        _mk("DQ-13", 3, "TELECOM", "Watermark bị lùi không phải backfill phê duyệt", "Nguy cơ nạp đè dữ liệu cũ", "DQ_TIMELINESS", "M.DQ13.WM",
            {"watermark_regressed": True}, True, "EARLY_DETECTION", "P1", earliest_min=190, impact_min=300, split="holdout"),
        _mk("DQ-13", 4, "FINANCE", "Dữ liệu đến sau giờ chốt báo cáo và sai timezone", "Lệch ngày hạch toán", "DQ_TIMELINESS", "M.DQ13.CUT",
            {"post_report_cutoff_count": 15, "timezone_mismatch_count": 8}, True, "DETECTIVE", "P1", split="dev"),
        _mk("DQ-13", 5, "CUSTOMER", "Tỷ lệ đến muộn và out-of-order dưới ngưỡng", "Kịp thời đạt chuẩn", "DQ_TIMELINESS", "M.DQ13.OK",
            {"late_arriving_rate": 0.005, "out_of_order_rate": 0.002, "future_ts_count": 0}, False, "EARLY_DETECTION", "P2", split="val", case_kind="negative"),
        _mk("DQ-13", 6, "BANKING", "Đợt nạp bù backfill đã phê duyệt (watermark lùi hợp lệ)", "Không báo động giả backfill", "DQ_TIMELINESS", "M.DQ13.BF",
            {"watermark_regressed": True, "is_approved_backfill": True}, False, "EARLY_DETECTION", "P2", split="holdout", case_kind="approved_exception"),
        _mk("DQ-13", 7, "ECOMMERCE", "Thiếu quan sát timeliness", "Trả SKIP", "DQ_TIMELINESS", "M.DQ13.MISS",
            {"missing_observation": True}, False, "EARLY_DETECTION", "P2", gt_insuff=True, split="dev", case_kind="missing_data"),
        _mk("DQ-13", 8, "FINANCE", "Sai business date sau đó xử lý lại đạt chuẩn", "Xác minh recovery timeliness", "DQ_TIMELINESS", "M.DQ13.REC",
            {"wrong_business_date_count": 12}, True, "RECOVERY", "P1",
            recovery_payload={"wrong_business_date_count": 0, "late_arriving_rate": 0.004}, split="holdout", case_kind="recovery"),
    ]

    # ---- DQ-14 DATA COVERAGE (8 templates) ----
    specs += [
        _mk("DQ-14", 1, "CUSTOMER", "Một tỉnh mất toàn bộ dữ liệu dù tổng toàn quốc ổn (Simpson)", "Trống báo cáo khu vực", "DQ_COVERAGE", "M.DQ14.PROV",
            {"expected_segments": ["HN", "HCM", "LAO_CAI"], "segment_counts": {"HN": 50000, "HCM": 60000, "LAO_CAI": 0}},
            True, "EARLY_DETECTION", "P1", earliest_min=190, impact_min=300, split="dev"),
        _mk("DQ-14", 2, "ECOMMERCE", "Một kênh bán hàng (MOBILE_APP) biến mất", "Mất toàn bộ đơn di động", "DQ_COVERAGE", "M.DQ14.CHAN",
            {"expected_segments": ["WEB", "MOBILE_APP", "POS"], "segment_counts": {"WEB": 30000, "POS": 12000}},
            True, "EARLY_DETECTION", "P1", earliest_min=195, impact_min=300, split="val"),
        _mk("DQ-14", 3, "BANKING", "Tỷ lệ NULL tăng 22% ở 1 phân đoạn dù tổng bảng bình thường", "Lỗi nguồn một chi nhánh", "DQ_COVERAGE", "M.DQ14.SNUL",
            {"segment_null_rates": {"BR_01": 0.22, "BR_02": 0.005, "BR_03": 0.006}, "segment_denominators": {"BR_01": 1500, "BR_02": 5000, "BR_03": 5000}},
            True, "EARLY_DETECTION", "P1", stochastic=True, earliest_min=205, impact_min=300, split="holdout"),
        _mk("DQ-14", 4, "TELECOM", "Một phân đoạn sụt mạnh so với lịch sử 7 kỳ (có hiệu chỉnh bội)", "Sụt lưu lượng khu vực", "DQ_COVERAGE", "M.DQ14.SDROP",
            {"expected_segments": ["MB", "MT", "MN"], "segment_counts": {"MB": 10000, "MT": 1200, "MN": 11000},
             "segment_history": {"MB": [10000]*7, "MT": [5000, 5100, 4950, 5050, 5020, 4980, 5010], "MN": [11000]*7}},
            True, "EARLY_DETECTION", "P1", stochastic=True, earliest_min=210, impact_min=300, split="dev"),
        _mk("DQ-14", 5, "FINANCE", "Đủ toàn bộ phân đoạn và NULL đều dưới ngưỡng", "Độ phủ đạt chuẩn", "DQ_COVERAGE", "M.DQ14.OK",
            {"expected_segments": ["HN", "HCM", "DN"], "segment_counts": {"HN": 10000, "HCM": 12000, "DN": 4000},
             "segment_null_rates": {"HN": 0.01, "HCM": 0.01, "DN": 0.01}, "segment_denominators": {"HN": 10000, "HCM": 12000, "DN": 4000}},
            False, "EARLY_DETECTION", "P2", stochastic=True, split="val", case_kind="negative"),
        _mk("DQ-14", 6, "CUSTOMER", "Phân đoạn mẫu quá nhỏ (n=15) có NULL cao -> lọc tránh FP", "Chống báo động giả mẫu nhỏ", "DQ_COVERAGE", "M.DQ14.TINY",
            {"segment_null_rates": {"TINY": 0.80}, "segment_denominators": {"TINY": 15}},
            False, "EARLY_DETECTION", "P3", gt_insuff=True, split="holdout", case_kind="missing_data"),
        _mk("DQ-14", 7, "ECOMMERCE", "Ngoại lệ tạm đóng kênh bán đã phê duyệt", "Approved exception", "DQ_COVERAGE", "M.DQ14.EXC",
            {"expected_segments": ["WEB", "LEGACY_POS"], "segment_counts": {"WEB": 20000}, "approved_exception": True},
            False, "EARLY_DETECTION", "P2", split="dev", case_kind="approved_exception"),
        _mk("DQ-14", 8, "TELECOM", "Kênh biến mất sau đó khôi phục đủ phân đoạn", "Xác minh recovery coverage", "DQ_COVERAGE", "M.DQ14.REC",
            {"expected_segments": ["4G", "5G"], "segment_counts": {"4G": 50000, "5G": 0}}, True, "RECOVERY", "P1",
            recovery_payload={"expected_segments": ["4G", "5G"], "segment_counts": {"4G": 50000, "5G": 15000}},
            earliest_min=200, impact_min=300, split="holdout", case_kind="recovery"),
    ]

    # ---- DQ-15 CROSS-METRIC ANOMALY (8 templates) ----
    specs += [
        _mk("DQ-15", 1, "ECOMMERCE", "Số giao dịch tăng +20% nhưng tổng doanh thu giảm -30%", "Lỗi đơn giá bằng 0", "DQ_CROSS_METRIC", "M.DQ15.TXREV",
            {"metrics": {"tx_count": 12000, "revenue": 7000000}, "baseline_metrics": {"tx_count": 10000, "revenue": 10000000}},
            True, "EARLY_DETECTION", "P1", stochastic=True, earliest_min=190, impact_min=300, split="dev"),
        _mk("DQ-15", 2, "BANKING", "Số khách hàng tăng nhưng số GD thành công giảm mạnh", "Lỗi cổng thanh toán", "DQ_CROSS_METRIC", "M.DQ15.CUST",
            {"metrics": {"customer_count": 6000, "successful_tx_count": 3000}, "baseline_metrics": {"customer_count": 5000, "successful_tx_count": 4800}},
            True, "EARLY_DETECTION", "P1", earliest_min=195, impact_min=300, split="val"),
        _mk("DQ-15", 3, "TELECOM", "Tỷ lệ giao dịch thất bại trượt tăng dần (CUSUM)", "Suy giảm chất lượng kết nối", "DQ_CROSS_METRIC", "M.DQ15.FAIL",
            {"failure_rate_series": [0.010, 0.011, 0.010, 0.012, 0.010, 0.019, 0.024, 0.029, 0.035, 0.041], "denominator": 5000},
            True, "EARLY_DETECTION", "P1", stochastic=True, earliest_min=205, impact_min=300, split="holdout"),
        _mk("DQ-15", 4, "ECOMMERCE", "Tỷ lệ đơn hàng hoàn trả tăng bất thường (MAD)", "Sự cố giao vận / sản phẩm", "DQ_CROSS_METRIC", "M.DQ15.RET",
            {"return_rate": 0.14, "return_rate_history": [0.020, 0.022, 0.019, 0.021, 0.020, 0.023]},
            True, "EARLY_DETECTION", "P1", stochastic=True, earliest_min=215, impact_min=300, split="dev"),
        _mk("DQ-15", 5, "FINANCE", "Quan hệ giao dịch - doanh thu tăng đồng đều bình thường", "Không có mâu thuẫn", "DQ_CROSS_METRIC", "M.DQ15.OK",
            {"metrics": {"tx_count": 10500, "revenue": 10450000}, "baseline_metrics": {"tx_count": 10000, "revenue": 10000000}},
            False, "EARLY_DETECTION", "P2", stochastic=True, split="val", case_kind="negative"),
        _mk("DQ-15", 6, "ECOMMERCE", "Thay đổi tỷ số do chương trình khuyến mãi đã phê duyệt", "Approved policy change", "DQ_CROSS_METRIC", "M.DQ15.POL",
            {"metrics": {"tx_count": 15000, "revenue": 8000000}, "baseline_metrics": {"tx_count": 10000, "revenue": 10000000}, "approved_policy_change": True},
            False, "EARLY_DETECTION", "P2", split="holdout", case_kind="approved_exception"),
        _mk("DQ-15", 7, "BANKING", "Mẫu số bằng 0 ở cặp liên chỉ số", "Trả SKIP", "DQ_CROSS_METRIC", "M.DQ15.ZDEN",
            {"metrics": {"tx_count": 0, "revenue": 0}, "baseline_metrics": {"tx_count": 10000, "revenue": 10000000}},
            False, "EARLY_DETECTION", "P2", gt_insuff=True, split="dev", case_kind="missing_data"),
        _mk("DQ-15", 8, "FINANCE", "Tỷ số lệch sau đó khắc phục trở lại bình thường", "Xác minh recovery cross-metric", "DQ_CROSS_METRIC", "M.DQ15.REC",
            {"metrics": {"tx_count": 13000, "revenue": 6500000}, "baseline_metrics": {"tx_count": 10000, "revenue": 10000000}},
            True, "RECOVERY", "P1",
            recovery_payload={"metrics": {"tx_count": 10200, "revenue": 10150000}, "baseline_metrics": {"tx_count": 10000, "revenue": 10000000}},
            earliest_min=200, impact_min=300, split="holdout", case_kind="recovery"),
    ]

    # ---- DQ-16 DATA CONTRACT (8 templates) ----
    bad_c_type = copy.deepcopy(good_contract_obs); bad_c_type["columns"]["amount"] = "VARCHAR"
    bad_c_fresh = copy.deepcopy(good_contract_obs); bad_c_fresh["freshness_hours"] = 7.5; bad_c_fresh["null_rate"] = 0.08
    bad_c_dom = copy.deepcopy(good_contract_obs); bad_c_dom["domain_values"]["currency"] = ["VND", "CRYPTO"]
    bad_c_part = copy.deepcopy(good_contract_obs); bad_c_part["partition_coverage"] = []; bad_c_part["business_rule_results"]["amount_non_negative"] = False
    specs += [
        _mk("DQ-16", 1, "FINANCE", "Vi phạm datatype & phiên bản hợp đồng (không tự sửa contract)", "Phá vỡ giao ước dữ liệu", "DQ_CONTRACT", "M.DQ16.TYPE",
            {"contract": base_contract, "observed": bad_c_type}, True, "PREVENTIVE", "P1", earliest_min=150, impact_min=300, split="dev"),
        _mk("DQ-16", 2, "BANKING", "Vi phạm freshness + NULL rate trong Data Contract", "Trễ và thiếu dữ liệu hợp đồng", "DQ_CONTRACT", "M.DQ16.FRSH",
            {"contract": base_contract, "observed": bad_c_fresh}, True, "PREVENTIVE", "P1", earliest_min=160, impact_min=300, split="val"),
        _mk("DQ-16", 3, "ECOMMERCE", "Giá trị tiền tệ ngoài miền cho phép trong contract", "Hỏng tổng hợp doanh thu", "DQ_CONTRACT", "M.DQ16.DOM",
            {"contract": base_contract, "observed": bad_c_dom}, True, "DETECTIVE", "P1", split="holdout"),
        _mk("DQ-16", 4, "TELECOM", "Thiếu partition coverage & fail business rule contract", "Vi phạm cam kết sản phẩm dữ liệu", "DQ_CONTRACT", "M.DQ16.PART",
            {"contract": base_contract, "observed": bad_c_part}, True, "DETECTIVE", "P1", split="dev"),
        _mk("DQ-16", 5, "CUSTOMER", "Dữ liệu tuân thủ 100% 12 điều khoản Data Contract", "Đạt hợp đồng", "DQ_CONTRACT", "M.DQ16.OK",
            {"contract": base_contract, "observed": good_contract_obs}, False, "PREVENTIVE", "P2", split="val", case_kind="negative"),
        _mk("DQ-16", 6, "FINANCE", "Thay đổi hợp đồng đã có phê duyệt của Contract Owner", "Approved contract change", "DQ_CONTRACT", "M.DQ16.APPR",
            {"contract": base_contract, "observed": bad_c_type, "approved_contract_change": "CHG-2026-101"}, False, "PREVENTIVE", "P2", split="holdout", case_kind="approved_exception"),
        _mk("DQ-16", 7, "BANKING", "Thiếu observed payload kiểm chứng hợp đồng", "Trả SKIP", "DQ_CONTRACT", "M.DQ16.MISS",
            {"missing_observation": True}, False, "PREVENTIVE", "P2", gt_insuff=True, split="dev", case_kind="missing_data"),
        _mk("DQ-16", 8, "ECOMMERCE", "Vi phạm contract sau đó khắc phục đạt 100% điều khoản", "Xác minh recovery contract", "DQ_CONTRACT", "M.DQ16.REC",
            {"contract": base_contract, "observed": bad_c_fresh}, True, "RECOVERY", "P1",
            recovery_payload={"contract": base_contract, "observed": good_contract_obs}, earliest_min=170, impact_min=300, split="holdout", case_kind="recovery"),
    ]

    return specs


def instantiate_stochastic_payload(scenario, seed):
    """Áp dụng nhiễu độc lập theo seed cho các kịch bản stochastic (30 seeds: Dev/Val/Holdout)."""
    rng = random.Random(seed * 10007 + sum(ord(c) for c in scenario["scenario_id"]))
    sc = copy.deepcopy(scenario)
    p = sc["input_metrics"][0]
    noise = rng.uniform(-0.025, 0.025)

    if "rows_inserted" in p and p["rows_inserted"] > 0:
        p["rows_inserted"] = round(p["rows_inserted"] * (1.0 + noise))
    if "null_rate" in p and p["null_rate"] > 0:
        p["null_rate"] = round(max(0.0, p["null_rate"] * (1.0 + noise)), 5)
    if "p95" in p:
        p["p95"] = round(p["p95"] * (1.0 + noise), 2)
    if "return_rate" in p:
        p["return_rate"] = round(max(0.0, p["return_rate"] * (1.0 + noise)), 5)
    if "actual_distribution" in p and isinstance(p["actual_distribution"], dict):
        p["actual_distribution"] = {k: max(1, round(v * (1.0 + rng.uniform(-0.02, 0.02)))) for k, v in p["actual_distribution"].items()}
    if "metrics" in p and isinstance(p["metrics"], dict):
        p["metrics"] = {k: round(v * (1.0 + rng.uniform(-0.015, 0.015)), 2) for k, v in p["metrics"].items()}
    if "retry_count" in p and p["retry_count"] >= 3:
        p["retry_count"] = p["retry_count"] + rng.choice([0, 1])
    if "job_runtime_min" in p:
        p["job_runtime_min"] = round(p["job_runtime_min"] * (1.0 + noise), 1)
    if "segment_null_rates" in p and isinstance(p["segment_null_rates"], dict):
        p["segment_null_rates"] = {k: round(max(0.0, v * (1.0 + rng.uniform(-0.02, 0.02))), 5) for k, v in p["segment_null_rates"].items()}
    if "segment_counts" in p and isinstance(p["segment_counts"], dict):
        p["segment_counts"] = {k: (0 if v == 0 else max(1, round(v * (1.0 + rng.uniform(-0.02, 0.02))))) for k, v in p["segment_counts"].items()}
    return sc
