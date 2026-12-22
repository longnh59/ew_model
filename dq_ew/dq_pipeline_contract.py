"""SP-M04 (Agent 4): Schema Drift, Pipeline Health, Data Timeliness & Data Contract (DQ-09, DQ-10, DQ-13, DQ-16).

Không mở rộng nghiên cứu thuật toán ETA trong module này.
Tận dụng quy ước state_diff/classify_schema_diff hiện có; không tự động sửa đổi contract khi phát hiện drift.
Chỉ dùng thư viện chuẩn Python (R-01).
"""
import copy
import json
import math

COMPAT_BACKWARD = "BACKWARD_COMPATIBLE"
COMPAT_CONDITIONAL = "CONDITIONALLY_COMPATIBLE"
COMPAT_BREAKING = "BREAKING"
COMPAT_UNKNOWN = "UNKNOWN"


def _is_missing(val):
    if val is None:
        return True
    try:
        f = float(val)
    except (TypeError, ValueError):
        return True
    return math.isnan(f) or math.isinf(f)


def evaluate_schema_compatibility(payload, params=None):
    """DQ-09 Schema Drift: kiểm chứng 10 trường hợp schema và phân loại 4 mức tương thích chuẩn."""
    p = payload or {}
    prm = params or {}

    if p.get("in_maintenance"):
        return {"status": "SKIP", "score": 0.0, "compatibility": COMPAT_UNKNOWN,
                "reason_code": "MAINTENANCE_WINDOW", "event_class": "MAINTENANCE",
                "detail": "Trong cửa sổ bảo trì", "bump": False}
    if p.get("missing_observation"):
        return {"status": "SKIP", "score": None, "compatibility": COMPAT_UNKNOWN,
                "reason_code": "MISSING_OBSERVATION", "event_class": "MISSING_EVIDENCE",
                "detail": "Thiếu snapshot schema", "bump": False}

    prev_schema = p.get("prev_schema")
    curr_schema = p.get("curr_schema")
    if not isinstance(prev_schema, dict) or not isinstance(curr_schema, dict):
        return {"status": "SKIP", "score": None, "compatibility": COMPAT_UNKNOWN,
                "reason_code": "SCHEMA_UNKNOWN_INPUT", "event_class": "MISSING_EVIDENCE",
                "detail": "Không đủ prev_schema/curr_schema để so sánh", "bump": False}

    prev_cols = prev_schema.get("columns") if "columns" in prev_schema else prev_schema
    curr_cols = curr_schema.get("columns") if "columns" in curr_schema else curr_schema
    if not isinstance(prev_cols, dict) or not isinstance(curr_cols, dict):
        return {"status": "SKIP", "score": None, "compatibility": COMPAT_UNKNOWN,
                "reason_code": "SCHEMA_UNKNOWN_COLUMNS", "event_class": "MISSING_EVIDENCE",
                "detail": "Cấu trúc columns không hợp lệ", "bump": False}

    breaking = []
    conditional = []
    backward = []

    # Primary key & partition structure
    prev_pk = prev_schema.get("primary_key")
    curr_pk = curr_schema.get("primary_key")
    if prev_pk is not None and curr_pk is not None and list(prev_pk) != list(curr_pk):
        breaking.append("PRIMARY_KEY_CHANGED")

    prev_part = prev_schema.get("partition_by")
    curr_part = curr_schema.get("partition_by")
    if prev_part is not None and curr_part is not None and list(prev_part) != list(curr_part):
        breaking.append("PARTITION_STRUCTURE_CHANGED")

    # Column-level diff
    prev_keys = set(prev_cols)
    curr_keys = set(curr_cols)
    removed = sorted(prev_keys - curr_keys)
    added = sorted(curr_keys - prev_keys)

    # Rename heuristic: 1 removed + 1 added cùng datatype (hoặc khai báo renamed_columns)
    explicit_renames = p.get("renamed_columns") or {}
    if explicit_renames:
        breaking.append("COLUMN_RENAMED")
    elif removed and added:
        # Kiểm tra xem có phải rename (cùng type)
        for rc in removed:
            rt = prev_cols[rc].get("type") if isinstance(prev_cols[rc], dict) else str(prev_cols[rc])
            for ac in added:
                at = curr_cols[ac].get("type") if isinstance(curr_cols[ac], dict) else str(curr_cols[ac])
                if rt == at:
                    breaking.append("COLUMN_RENAMED")
                    break
        if "COLUMN_RENAMED" not in breaking:
            breaking.append("COLUMN_REMOVED")
    elif removed:
        breaking.append("COLUMN_REMOVED")

    for col in added:
        spec = curr_cols[col]
        is_req = False
        if isinstance(spec, dict):
            is_req = (spec.get("nullable") is False and spec.get("default") is None) or bool(spec.get("required"))
        elif "NOT NULL" in str(spec).upper() and "DEFAULT" not in str(spec).upper():
            is_req = True
        if is_req:
            breaking.append("REQUIRED_COLUMN_ADDED")
        else:
            if prm.get("strict_contract"):
                conditional.append("NULLABLE_COLUMN_ADDED_STRICT")
            else:
                backward.append("NULLABLE_COLUMN_ADDED")

    for col in sorted(prev_keys & curr_keys):
        ps = prev_cols[col] if isinstance(prev_cols[col], dict) else {"type": str(prev_cols[col])}
        cs = curr_cols[col] if isinstance(curr_cols[col], dict) else {"type": str(curr_cols[col])}
        if str(ps.get("type", "")).upper() != str(cs.get("type", "")).upper():
            breaking.append("DATATYPE_CHANGED")
        if ps.get("max_length") is not None and cs.get("max_length") is not None:
            if int(cs["max_length"]) < int(ps["max_length"]):
                breaking.append("LENGTH_REDUCED")
            elif int(cs["max_length"]) > int(ps["max_length"]):
                backward.append("LENGTH_INCREASED")
        if ps.get("precision") is not None and cs.get("precision") is not None:
            if int(cs["precision"]) < int(ps["precision"]):
                breaking.append("PRECISION_REDUCED")
        if ps.get("scale") is not None and cs.get("scale") is not None:
            if int(cs["scale"]) < int(ps["scale"]):
                breaking.append("SCALE_REDUCED")
        if ps.get("nullable") is True and cs.get("nullable") is False:
            breaking.append("NULLABLE_TO_NOT_NULL")
        elif ps.get("nullable") is False and cs.get("nullable") is True:
            conditional.append("NOT_NULL_TO_NULLABLE")

    if breaking:
        compat = COMPAT_BREAKING
        status = "PASS" if p.get("approved_schema_change") else "FAIL"
    elif conditional:
        compat = COMPAT_CONDITIONAL
        status = "PASS" if p.get("approved_schema_change") else "WARN"
    else:
        compat = COMPAT_BACKWARD
        status = "PASS"

    all_reasons = list(dict.fromkeys(breaking + conditional + backward))
    if p.get("approved_schema_change") and (breaking or conditional):
        all_reasons.append("APPROVED_SCHEMA_CHANGE")

    return {
        "status": status,
        "score": float(len(breaking) * 10 + len(conditional)),
        "compatibility": compat,
        "reason_code": "|".join(all_reasons) if all_reasons else "SCHEMA_UNCHANGED",
        "event_class": "EXPECTED_BUSINESS_CHANGE" if p.get("approved_schema_change") else ("DATA_QUALITY_VIOLATION" if status != "PASS" else "NORMAL"),
        "detail": json.dumps({"compatibility": compat, "breaking": breaking, "conditional": conditional, "backward": backward}, ensure_ascii=False),
        "bump": status == "FAIL" and compat == COMPAT_BREAKING,
    }


def evaluate_pipeline_health(payload, params=None):
    """DQ-10 Pipeline Health: kiểm chứng 10 kịch bản vận hành pipeline (không tối ưu ETA ở đây)."""
    p = payload or {}
    prm = params or {}

    if p.get("in_maintenance"):
        return {"status": "SKIP", "score": 0.0, "reason_code": "MAINTENANCE_WINDOW",
                "event_class": "MAINTENANCE", "detail": "Pipeline trong cửa sổ bảo trì", "bump": False}
    if p.get("approved_exception"):
        return {"status": "PASS", "score": 0.0, "reason_code": "APPROVED_EXCEPTION",
                "event_class": "APPROVED_EXCEPTION", "detail": "Ngoại lệ pipeline đã phê duyệt", "bump": False}
    if p.get("missing_observation"):
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Thiếu trạng thái pipeline", "bump": False}

    reasons = []
    status = "PASS"
    bump = False

    jstat = str(p.get("job_status") or "").upper()
    if jstat in ("NOT_STARTED", "MISSED_SCHEDULE"):
        reasons.append("JOB_NOT_STARTED")
        status = "FAIL"
        bump = True
    elif jstat in ("HUNG", "STUCK"):
        reasons.append("JOB_HUNG")
        status = "FAIL"
        bump = True
    elif jstat in ("FAILED", "ERROR", "ABORTED"):
        reasons.append("JOB_FAILED")
        status = "FAIL"
        bump = True
    elif jstat == "SKIPPED" or p.get("skipped_batch") is True:
        reasons.append("BATCH_SKIPPED")
        status = "FAIL"

    if p.get("dependency_failed") is True:
        reasons.append("DEPENDENCY_FAILED")
        status = "FAIL"
        bump = True
    if p.get("upstream_completed") is False:
        reasons.append("UPSTREAM_INCOMPLETE")
        if status == "PASS":
            status = "WARN" if p.get("within_grace_period") else "FAIL"
    if p.get("partial_completion") is True:
        reasons.append("PARTIAL_COMPLETION")
        status = "FAIL"
    if int(p.get("run_count_for_period") or 1) > 1:
        reasons.append("DUPLICATE_BATCH_RUN")
        status = "FAIL"
    retry_cnt = int(p.get("retry_count") or 0)
    if retry_cnt >= int(prm.get("max_retry_fail", 3)):
        reasons.append("EXCESSIVE_RETRIES")
        status = "FAIL"
    elif retry_cnt >= int(prm.get("max_retry_warn", 2)) and status == "PASS":
        reasons.append("RETRY_WARNING")
        status = "WARN"

    rt = p.get("job_runtime_min")
    max_rt = float(prm.get("max_runtime_fail_min", 180.0))
    warn_rt = float(prm.get("max_runtime_warn_min", 120.0))
    if rt is not None and not _is_missing(rt):
        rtf = float(rt)
        if rtf > max_rt:
            reasons.append("JOB_RUNTIME_EXCESSIVE")
            status = "FAIL"
        elif rtf > warn_rt and status == "PASS":
            reasons.append("JOB_RUNTIME_WARN")
            status = "WARN"

    if jstat == "SUCCESS" and p.get("rows_loaded") is not None and not _is_missing(p.get("rows_loaded")):
        if float(p["rows_loaded"]) == 0.0 and not p.get("allow_zero_rows", False):
            reasons.append("JOB_SUCCESS_ZERO_ROWS")
            status = "FAIL"
            bump = True

    if not jstat and not reasons and rt is None:
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Không có chỉ số sức khỏe pipeline", "bump": False}

    return {
        "status": status,
        "score": float(len(reasons)),
        "reason_code": "|".join(reasons) if reasons else "OK",
        "event_class": "PIPELINE_FAILURE" if status != "PASS" else "NORMAL",
        "detail": f"DQ-10 Pipeline: job_status={jstat or 'N/A'}, reasons={reasons or ['OK']}",
        "bump": bump,
    }


def evaluate_data_timeliness(payload, params=None):
    """DQ-13 Data Timeliness: late arriving, out-of-order, sai business date, future ts, watermark lùi, backfill, sau giờ BC, sai tz."""
    p = payload or {}
    prm = params or {}

    if p.get("in_maintenance"):
        return {"status": "SKIP", "score": 0.0, "reason_code": "MAINTENANCE_WINDOW",
                "event_class": "MAINTENANCE", "detail": "Trong cửa sổ bảo trì", "bump": False}
    if p.get("missing_observation"):
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Thiếu quan sát độ kịp thời sự kiện", "bump": False}

    # Backfill đã phê duyệt không bị báo giả như lỗi watermark lùi / late arriving
    if p.get("is_approved_backfill") is True:
        return {"status": "PASS", "score": 0.0, "reason_code": "APPROVED_BACKFILL",
                "event_class": "EXPECTED_BUSINESS_CHANGE", "detail": "Đợt nạp bù (backfill) đã phê duyệt", "bump": False}

    reasons = []
    status = "PASS"
    score = 0.0
    bump = False
    has_any = False

    if p.get("watermark_regressed") is True:
        has_any = True
        reasons.append("WATERMARK_REGRESSION")
        status = "FAIL"
        score = max(score, 1.0)
        bump = True

    for key, rcode, fail_thr in (
        ("future_ts_count", "FUTURE_TIMESTAMP_DETECTED", int(prm.get("max_future_ts", 0))),
        ("wrong_business_date_count", "WRONG_BUSINESS_DATE", int(prm.get("max_wrong_biz_date", 0))),
        ("post_report_cutoff_count", "ARRIVED_AFTER_REPORT_CUTOFF", int(prm.get("max_post_cutoff", 0))),
        ("timezone_mismatch_count", "TIMEZONE_MISMATCH", int(prm.get("max_tz_mismatch", 0))),
    ):
        val = p.get(key)
        if val is not None and not _is_missing(val):
            has_any = True
            vf = float(val)
            if vf > fail_thr:
                reasons.append(rcode)
                status = "FAIL"
                score = max(score, vf)
                if rcode in ("FUTURE_TIMESTAMP_DETECTED", "ARRIVED_AFTER_REPORT_CUTOFF"):
                    bump = True

    for key, rcode, f_thr, w_thr in (
        ("late_arriving_rate", "LATE_ARRIVING_DATA", float(prm.get("late_rate_fail", 0.05)), float(prm.get("late_rate_warn", 0.02))),
        ("out_of_order_rate", "OUT_OF_ORDER_DATA", float(prm.get("ooo_rate_fail", 0.05)), float(prm.get("ooo_rate_warn", 0.02))),
    ):
        val = p.get(key)
        if val is not None and not _is_missing(val):
            has_any = True
            vf = float(val)
            if vf > f_thr:
                reasons.append(rcode)
                status = "FAIL"
                score = max(score, vf)
            elif vf > w_thr and status == "PASS":
                reasons.append(rcode + "_WARN")
                status = "WARN"
                score = max(score, vf)

    if not has_any:
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Không có chỉ số timeliness trong payload", "bump": False}

    return {
        "status": status,
        "score": round(score, 4),
        "reason_code": "|".join(reasons) if reasons else "OK",
        "event_class": "DATA_QUALITY_VIOLATION" if status != "PASS" else "NORMAL",
        "detail": f"DQ-13 Timeliness: status={status}, reasons={reasons or ['OK']}",
        "bump": bump,
    }


def evaluate_data_contract(payload, params=None):
    """DQ-16 Data Contract: kiểm chứng 12 thuộc tính hợp đồng dữ liệu; không tự động sửa contract."""
    p = payload or {}
    if p.get("in_maintenance"):
        return {"status": "SKIP", "score": 0.0, "reason_code": "MAINTENANCE_WINDOW",
                "event_class": "MAINTENANCE", "detail": "Trong cửa sổ bảo trì", "bump": False, "contract_mutated": False}
    if p.get("missing_observation"):
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Thiếu dữ liệu đo hợp đồng", "bump": False, "contract_mutated": False}

    contract = p.get("contract")
    observed = p.get("observed")
    if not isinstance(contract, dict) or not isinstance(observed, dict):
        return {"status": "SKIP", "score": None, "reason_code": "CONTRACT_OR_OBSERVATION_MISSING",
                "event_class": "MISSING_EVIDENCE", "detail": "Thiếu contract hoặc observed payload", "bump": False, "contract_mutated": False}

    # Bản sao bất biến để khẳng định contract không bao giờ bị tự sửa sau khi kiểm chứng
    contract_snapshot = copy.deepcopy(contract)

    # 1. Kiểm tra siêu dữ liệu bắt buộc của hợp đồng (owner, effective_date, version)
    violations = []
    for meta_key in ("contract_owner", "effective_date", "contract_version"):
        if not contract_snapshot.get(meta_key):
            violations.append(f"MISSING_CONTRACT_META_{meta_key.upper()}")

    # 2. Required columns & allowed datatypes
    obs_cols = observed.get("columns") or {}
    for req_col in (contract_snapshot.get("required_columns") or []):
        if req_col not in obs_cols:
            violations.append(f"MISSING_REQUIRED_COLUMN:{req_col}")
    for col, allowed in (contract_snapshot.get("allowed_datatypes") or {}).items():
        if col in obs_cols:
            allowed_set = {str(x).upper() for x in (allowed if isinstance(allowed, list) else [allowed])}
            if str(obs_cols[col]).upper() not in allowed_set:
                violations.append(f"DISALLOWED_DATATYPE:{col}")

    # 3. Expected schema version
    exp_sv = contract_snapshot.get("expected_schema_version")
    obs_sv = observed.get("schema_version")
    if exp_sv is not None and obs_sv is not None and str(obs_sv) != str(exp_sv):
        violations.append("SCHEMA_VERSION_MISMATCH")

    # 4. Expected freshness
    exp_fresh = contract_snapshot.get("expected_freshness_hours")
    obs_fresh = observed.get("freshness_hours")
    if exp_fresh is not None and obs_fresh is not None and not _is_missing(obs_fresh):
        if float(obs_fresh) > float(exp_fresh):
            violations.append("CONTRACT_FRESHNESS_BREACH")

    # 5. Allowed NULL rate & duplicate rate
    max_null = contract_snapshot.get("allowed_null_rate")
    obs_null = observed.get("null_rate")
    if max_null is not None and obs_null is not None and not _is_missing(obs_null):
        if float(obs_null) > float(max_null):
            violations.append("CONTRACT_NULL_RATE_BREACH")

    max_dup = contract_snapshot.get("allowed_duplicate_rate")
    obs_dup = observed.get("duplicate_rate")
    if max_dup is not None and obs_dup is not None and not _is_missing(obs_dup):
        if float(obs_dup) > float(max_dup):
            violations.append("CONTRACT_DUPLICATE_RATE_BREACH")

    # 6. Allowed domain values
    for col, allowed_vals in (contract_snapshot.get("allowed_domain_values") or {}).items():
        obs_vals = (observed.get("domain_values") or {}).get(col)
        if obs_vals is not None:
            bad = sorted(set(obs_vals) - set(allowed_vals))
            if bad:
                violations.append(f"DISALLOWED_DOMAIN_VALUES:{col}")

    # 7. Expected partition coverage
    exp_parts = set(contract_snapshot.get("expected_partition_coverage") or [])
    obs_parts = set(observed.get("partition_coverage") or [])
    if exp_parts and not exp_parts.issubset(obs_parts):
        violations.append("PARTITION_COVERAGE_INCOMPLETE")

    # 8. Business rules
    for rule_name, passed in (observed.get("business_rule_results") or {}).items():
        if rule_name in set(contract_snapshot.get("business_rules") or []) and passed is False:
            violations.append(f"BUSINESS_RULE_FAILED:{rule_name}")

    # Phân biệt vi phạm hợp đồng với thay đổi đã được contract owner phê duyệt
    approved_change = p.get("approved_contract_change")
    if violations and approved_change:
        return {
            "status": "PASS",
            "score": 0.0,
            "reason_code": "APPROVED_CONTRACT_CHANGE",
            "event_class": "EXPECTED_BUSINESS_CHANGE",
            "detail": f"Thay đổi hợp đồng đã được phê duyệt ({approved_change}); giữ nguyên contract gốc v{contract_snapshot.get('contract_version')}",
            "bump": False,
            "contract_mutated": False,
        }

    status = "FAIL" if violations else "PASS"
    return {
        "status": status,
        "score": float(len(violations)),
        "reason_code": "|".join(violations[:6]) if violations else "CONTRACT_COMPLIANT",
        "event_class": "DATA_QUALITY_VIOLATION" if violations else "NORMAL",
        "detail": json.dumps({
            "contract_version": contract_snapshot.get("contract_version"),
            "contract_owner": contract_snapshot.get("contract_owner"),
            "violations": violations,
            "contract_mutated": False,
        }, ensure_ascii=False),
        "bump": len(violations) >= 2,
        "contract_mutated": False,
    }


def dispatch_pipeline_contract(method, payload, params=None):
    if isinstance(payload, str):
        payload = json.loads(payload) if payload.strip() else {}
    if method == "DQ_SCHEMA":
        return evaluate_schema_compatibility(payload, params)
    if method == "DQ_PIPELINE":
        return evaluate_pipeline_health(payload, params)
    if method == "DQ_TIMELINESS":
        return evaluate_data_timeliness(payload, params)
    if method == "DQ_CONTRACT":
        return evaluate_data_contract(payload, params)
    raise ValueError(f"Pipeline/Contract method không hỗ trợ: {method}")
