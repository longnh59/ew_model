"""SP-M04 (Agent 2): Mở rộng 7 nhóm năng lực chất lượng dữ liệu cốt lõi (DQ-01..DQ-07).

Bao phủ:
- DQ-01 Freshness (`DQ_FRESHNESS`)
- DQ-02 Volume (`DQ_VOLUME`)
- DQ-03 Completeness (`DQ_COMPLETENESS`)
- DQ-04 Uniqueness (`DQ_UNIQUENESS`)
- DQ-05 Validity (`DQ_VALIDITY`)
- DQ-06 Consistency (`DQ_CONSISTENCY`)
- DQ-07 Referential Integrity (`DQ_REFERENTIAL`)

Nguyên tắc bắt buộc:
- Chỉ dùng thư viện chuẩn Python (R-01).
- Chỉ xử lý aggregate metrics, không tải toàn bộ bảng vào RAM, không lưu raw rows.
- Xử lý mẫu số bằng 0, bảng nhỏ, phân biệt NULL / zero / missing observation.
- Không suy diễn thiếu dữ liệu thành PASS (trả SKIP / UNAVAILABLE).
- Tận dụng detect.py và db_adapters.get_adapter(dialect).qid() (R-05).
"""
import json
import math
import re

import db_adapters
import detect

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")


def _check_ident(name):
    if not isinstance(name, str) or not _IDENT_RE.match(name):
        raise ValueError(f"Định danh SQL không hợp lệ (R-05): {name!r}")
    return name


def _is_missing_num(val):
    if val is None:
        return True
    try:
        f = float(val)
    except (TypeError, ValueError):
        return True
    return math.isnan(f) or math.isinf(f)


def _check_exception_or_maintenance(payload):
    if payload.get("in_maintenance"):
        return {
            "status": "SKIP",
            "score": 0.0,
            "reason_code": "MAINTENANCE_WINDOW",
            "event_class": "MAINTENANCE",
            "detail": "Trong cửa sổ bảo trì được phê duyệt",
            "bump": False,
        }
    if payload.get("approved_exception"):
        return {
            "status": "PASS",
            "score": 0.0,
            "reason_code": "APPROVED_EXCEPTION",
            "event_class": "APPROVED_EXCEPTION",
            "detail": f"Ngoại lệ đã được phê duyệt: {payload.get('exception_id', 'approved')}",
            "bump": False,
        }
    return None


def _eval_abs_and_rel(bad_count, denominator, *, abs_fail=None, abs_warn=None,
                      rel_fail=None, rel_warn=None, min_denominator=0, allow_small_table_abs=True):
    """Đánh giá đồng thời ngưỡng tuyệt đối và tương đối, bảo vệ mẫu số 0 và bảng nhỏ."""
    if _is_missing_num(bad_count) and _is_missing_num(denominator):
        return "SKIP", None, "MISSING_OBSERVATION", "Thiếu cả số lỗi và mẫu số"
    if denominator is not None:
        if _is_missing_num(denominator) or float(denominator) < 0:
            return "SKIP", None, "INVALID_DENOMINATOR", "Mẫu số không hợp lệ"
        denom = float(denominator)
        if denom == 0:
            return "SKIP", None, "ZERO_DENOMINATOR", "Mẫu số bằng 0 — không đánh giá tỷ lệ"
    else:
        denom = None

    if _is_missing_num(bad_count) or float(bad_count) < 0:
        return "SKIP", None, "MISSING_OBSERVATION", "Thiếu giá trị đo hợp lệ"
    cnt = float(bad_count)
    rate = (cnt / denom) if (denom is not None and denom > 0) else None

    # Bảng nhỏ: tránh nổ tỷ lệ giả khi mẫu số < min_denominator trừ khi vi phạm tuyệt đối rõ ràng
    if denom is not None and min_denominator > 0 and denom < min_denominator:
        if allow_small_table_abs and abs_fail is not None and cnt > abs_fail:
            return "FAIL", cnt, "ABS_THRESHOLD_BREACH_SMALL_TABLE", f"count={cnt:g} > abs_fail={abs_fail:g} (bảng nhỏ n={denom:g})"
        return "SKIP", rate, "SMALL_SAMPLE_DENOMINATOR", f"Mẫu số {denom:g} < min_denominator {min_denominator:g}"

    if abs_fail is not None and cnt > abs_fail:
        return "FAIL", rate if rate is not None else cnt, "ABS_THRESHOLD_BREACH", f"count={cnt:g} > abs_fail={abs_fail:g}"
    if rate is not None and rel_fail is not None and rate > rel_fail:
        return "FAIL", rate, "REL_THRESHOLD_BREACH", f"rate={rate:.4%} > rel_fail={rel_fail:.4%}"
    if abs_warn is not None and cnt > abs_warn:
        return "WARN", rate if rate is not None else cnt, "ABS_THRESHOLD_WARN", f"count={cnt:g} > abs_warn={abs_warn:g}"
    if rate is not None and rel_warn is not None and rate > rel_warn:
        return "WARN", rate, "REL_THRESHOLD_WARN", f"rate={rate:.4%} > rel_warn={rel_warn:.4%}"
    return "PASS", rate if rate is not None else cnt, "OK", f"count={cnt:g}" + (f", rate={rate:.4%}" if rate is not None else "")


def evaluate_freshness(payload, params=None):
    """DQ-01 Freshness: không dữ liệu mới, trễ, sai lịch, đứng yên dù job OK, watermark đứng, thiếu trong cửa sổ."""
    p = payload or {}
    prm = params or {}
    guard = _check_exception_or_maintenance(p)
    if guard:
        return guard

    if p.get("missing_observation"):
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Thiếu quan sát độ tươi mới", "bump": False}

    reasons = []
    status = "PASS"
    bump = False

    # 1. Job thành công nhưng watermark không tiến / dữ liệu đứng yên
    if p.get("job_status") == "SUCCESS" and p.get("watermark_advanced") is False:
        reasons.append("STAGNANT_WATERMARK_DESPITE_JOB_SUCCESS")
        status = "FAIL"
        bump = True

    # 2. Thiếu bản ghi trong cửa sổ thời gian kỳ vọng
    win_cnt = p.get("window_record_count")
    min_win = prm.get("min_window_records", 1)
    if win_cnt is not None and not _is_missing_num(win_cnt) and float(win_cnt) < float(min_win):
        reasons.append("EMPTY_TIME_WINDOW")
        status = "FAIL"

    # 3. Cập nhật sai lịch kỳ vọng
    if p.get("off_schedule") is True:
        reasons.append("OFF_SCHEDULE_UPDATE")
        if status == "PASS":
            status = "WARN" if prm.get("off_schedule_severity", "WARN") == "WARN" else "FAIL"

    # 4. Độ trễ so với ngưỡng SLA (hours_since_last_load / watermark_age_hours)
    lag = p.get("hours_since_last_load", p.get("watermark_age_hours"))
    fail_h = prm.get("fail_hours", 6.0)
    warn_h = prm.get("warn_hours", 3.0)
    if lag is None and not reasons:
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Thiếu hours_since_last_load", "bump": False}
    if lag is not None and not _is_missing_num(lag):
        lag_f = float(lag)
        if lag_f < 0:
            return {"status": "SKIP", "score": None, "reason_code": "INVALID_NEGATIVE_LAG",
                    "event_class": "MONITORING_FAILURE", "detail": f"Độ trễ âm không hợp lệ: {lag_f}", "bump": False}
        if lag_f > float(fail_h):
            reasons.append("FRESHNESS_SLA_BREACH")
            status = "FAIL"
            bump = lag_f >= float(fail_h) * 2.0
        elif lag_f > float(warn_h) and status == "PASS":
            reasons.append("FRESHNESS_SLA_WARN")
            status = "WARN"
    else:
        lag_f = None

    return {
        "status": status,
        "score": lag_f if lag_f is not None else (1.0 if status != "PASS" else 0.0),
        "reason_code": "|".join(reasons) if reasons else "OK",
        "event_class": "DATA_QUALITY_VIOLATION" if status != "PASS" else "NORMAL",
        "detail": f"DQ-01 Freshness: status={status}, lag_h={lag_f}, reasons={reasons or ['OK']}",
        "bump": bump,
    }


def evaluate_volume(payload, history=None, params=None):
    """DQ-02 Volume: giảm/tăng đột ngột, zero rows, suy giảm kéo dài, tải lặp, DOW/EOM/holiday."""
    p = payload or {}
    prm = params or {}
    guard = _check_exception_or_maintenance(p)
    if guard:
        return guard

    if p.get("missing_observation") or _is_missing_num(p.get("rows_inserted")):
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Thiếu số dòng nạp (phân biệt missing vs zero)", "bump": False}

    rows = float(p["rows_inserted"])
    if rows < 0:
        return {"status": "SKIP", "score": None, "reason_code": "INVALID_NEGATIVE_ROWS",
                "event_class": "MONITORING_FAILURE", "detail": f"rows_inserted âm: {rows}", "bump": False}

    # Tải lặp nhiều lần trong cùng kỳ
    reload_cnt = int(p.get("reload_count") or 1)
    if reload_cnt > int(prm.get("max_reloads_per_period", 1)):
        return {"status": "FAIL", "score": float(reload_cnt), "reason_code": "REPEATED_RELOAD_DETECTED",
                "event_class": "PIPELINE_FAILURE", "detail": f"Tải lặp {reload_cnt} lần trong cùng kỳ", "bump": True}

    # Zero rows (phân biệt rõ với zero hợp lệ đã khai báo)
    if rows == 0.0 and not p.get("allow_zero_rows", False):
        return {"status": "FAIL", "score": 0.0, "reason_code": "ZERO_ROWS_UNEXPECTED",
                "event_class": "DATA_QUALITY_VIOLATION", "detail": "Số dòng nạp bằng 0 bất thường", "bump": True}

    hist = [float(x) for x in (history or []) if not _is_missing_num(x)]
    # Ngày lễ hợp lệ có mức giảm nhẹ được cấu hình
    if p.get("is_holiday") and hist:
        med = sorted(hist)[len(hist) // 2]
        crit_ratio = float(prm.get("holiday_critical_drop_ratio", 0.50))
        if med > 0 and rows >= med * crit_ratio and rows <= med * float(prm.get("holiday_spike_factor", 2.5)):
            return {"status": "PASS", "score": rows / med, "reason_code": "HOLIDAY_EXPECTED_VARIATION",
                    "event_class": "EXPECTED_BUSINESS_CHANGE", "detail": f"Biến động ngày lễ hợp lệ ({rows:g} vs med={med:g})", "bump": False}
        if med > 0 and rows < med * crit_ratio:
            return {"status": "FAIL", "score": rows / med, "reason_code": "HOLIDAY_CRITICAL_DROP",
                    "event_class": "DATA_QUALITY_VIOLATION", "detail": f"Giảm nghiêm trọng ngày lễ ({rows:g} < {crit_ratio:.0%} med)", "bump": True}

    if len(hist) < int(prm.get("min_points", 5)):
        return {"status": "SKIP", "score": rows, "reason_code": "INSUFFICIENT_HISTORY",
                "event_class": "MISSING_EVIDENCE", "detail": f"Chưa đủ lịch sử ({len(hist)} điểm)", "bump": False}

    # Kiểm tra suy giảm kéo dài bằng CUSUM nếu được yêu cầu hoặc có chuỗi dài
    k_fail = float(prm.get("k_fail", 3.5))
    k_warn = float(prm.get("k_warn", 2.5))
    status, m, s, lo, hi, z = detect.mad_band(hist, rows, k_fail, k_warn, min_rel_sigma=float(prm.get("min_rel_sigma", 0.02)))
    reason = "OK"
    if status != "PASS":
        reason = "VOLUME_DROP_ANOMALY" if rows < m else "VOLUME_SPIKE_ANOMALY"
    elif prm.get("check_prolonged_decline", True) and len(hist) >= 6:
        residuals = [x - m for x in hist[-6:]] + [rows - m]
        # Kiểm tra xu hướng giảm kéo dài: chỉ cộng phía âm
        c_score, c_hit = detect.cusum([min(0.0, r) for r in residuals], max(s, abs(m) * 0.02), k=0.5, h=float(prm.get("cusum_h", 4.5)))
        if c_hit and rows < m:
            status = "WARN"
            reason = "PROLONGED_VOLUME_DECLINE"
            z = -c_score

    return {
        "status": status,
        "score": z,
        "lo": lo,
        "hi": hi,
        "reason_code": reason,
        "event_class": "DATA_ANOMALY" if status != "PASS" else "NORMAL",
        "detail": f"DQ-02 Volume: rows={rows:g}, m={m:.2f}, z={z:.2f}, reason={reason}",
        "bump": abs(z) > k_fail * 2.0 if not math.isinf(z) else status == "FAIL",
    }


def evaluate_completeness(payload, history=None, params=None):
    """DQ-03 Completeness: NULL, empty string, default value, thiếu trường/partition/ngày/nhóm/batch một phần."""
    p = payload or {}
    prm = params or {}
    guard = _check_exception_or_maintenance(p)
    if guard:
        return guard

    if p.get("missing_observation"):
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Thiếu quan sát độ đầy đủ", "bump": False}

    # Các vi phạm cấu trúc độ đầy đủ cấp bảng/partition/batch
    if p.get("missing_required_fields"):
        return {"status": "FAIL", "score": float(len(p["missing_required_fields"])), "reason_code": "MISSING_REQUIRED_FIELD",
                "event_class": "DATA_QUALITY_VIOLATION", "detail": f"Thiếu trường bắt buộc: {p['missing_required_fields']}", "bump": True}
    if p.get("missing_partitions"):
        return {"status": "FAIL", "score": float(len(p["missing_partitions"])), "reason_code": "MISSING_PARTITION",
                "event_class": "DATA_QUALITY_VIOLATION", "detail": f"Thiếu partition: {p['missing_partitions']}", "bump": True}
    if p.get("missing_dates"):
        return {"status": "FAIL", "score": float(len(p["missing_dates"])), "reason_code": "MISSING_BUSINESS_DATE",
                "event_class": "DATA_QUALITY_VIOLATION", "detail": f"Thiếu ngày dữ liệu: {p['missing_dates']}", "bump": True}
    if p.get("missing_business_groups"):
        return {"status": "FAIL", "score": float(len(p["missing_business_groups"])), "reason_code": "MISSING_BUSINESS_GROUP",
                "event_class": "DATA_QUALITY_VIOLATION", "detail": f"Thiếu nhóm nghiệp vụ: {p['missing_business_groups']}", "bump": True}

    batch_ratio = p.get("batch_completeness_ratio")
    if batch_ratio is not None and not _is_missing_num(batch_ratio):
        br = float(batch_ratio)
        min_br = float(prm.get("min_batch_completeness", 0.99))
        if br < min_br:
            return {"status": "FAIL", "score": br, "reason_code": "PARTIAL_BATCH_LOAD",
                    "event_class": "PIPELINE_FAILURE", "detail": f"Batch mới tải {br:.2%} < {min_br:.2%}", "bump": True}

    # Đánh giá tỷ lệ NULL / empty_string / default_value trên mẫu số
    denom = p.get("denominator")
    if denom is not None:
        if _is_missing_num(denom) or float(denom) <= 0:
            return {"status": "SKIP", "score": None, "reason_code": "ZERO_DENOMINATOR",
                    "event_class": "MISSING_EVIDENCE", "detail": "Mẫu số bằng 0 hoặc không hợp lệ", "bump": False}
        min_denom = float(prm.get("min_denominator", 100))
        if float(denom) < min_denom:
            return {"status": "SKIP", "score": None, "reason_code": "SMALL_SAMPLE_DENOMINATOR",
                    "event_class": "MISSING_EVIDENCE", "detail": f"Mẫu số {denom} < {min_denom}", "bump": False}

    checks = [
        ("null_rate", "NULL_RATE_SPIKE", prm.get("max_null_rate_fail", 0.05), prm.get("max_null_rate_warn", 0.02)),
        ("empty_string_rate", "EMPTY_STRING_SPIKE", prm.get("max_empty_rate_fail", 0.05), prm.get("max_empty_rate_warn", 0.02)),
        ("default_value_rate", "DEFAULT_VALUE_ANOMALY", prm.get("max_default_rate_fail", 0.05), prm.get("max_default_rate_warn", 0.02)),
    ]
    present = False
    worst = ("PASS", 0.0, "OK", "Độ đầy đủ đạt yêu cầu")
    rank = {"PASS": 0, "WARN": 1, "FAIL": 2}
    for key, rcode, f_thr, w_thr in checks:
        val = p.get(key)
        if val is None or _is_missing_num(val):
            continue
        present = True
        vf = float(val)
        st = "FAIL" if vf > float(f_thr) else ("WARN" if vf > float(w_thr) else "PASS")
        if rank[st] > rank[worst[0]]:
            worst = (st, vf, rcode if st != "PASS" else "OK", f"{key}={vf:.4%} (fail>{f_thr:.2%})")

    if not present:
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Không có chỉ số độ đầy đủ để đánh giá", "bump": False}

    # Hỗ trợ thêm MAD trên lịch sử null_rate nếu có >= 5 kỳ
    if worst[0] == "PASS" and history and len(history) >= 5 and p.get("null_rate") is not None:
        st_m, m, s, lo, hi, z = detect.mad_band(history, float(p["null_rate"]), float(prm.get("k_fail", 3.5)), float(prm.get("k_warn", 2.5)), min_rel_sigma=0.05)
        if st_m != "PASS" and float(p["null_rate"]) > m:
            return {"status": st_m, "score": z, "lo": lo, "hi": hi, "reason_code": "NULL_RATE_STAT_ANOMALY",
                    "event_class": "DATA_ANOMALY", "detail": f"null_rate={float(p['null_rate']):.4%} vượt dải lịch sử (z={z:.2f})", "bump": False}

    return {
        "status": worst[0],
        "score": worst[1],
        "reason_code": worst[2],
        "event_class": "DATA_QUALITY_VIOLATION" if worst[0] != "PASS" else "NORMAL",
        "detail": f"DQ-03 Completeness: {worst[3]}",
        "bump": worst[0] == "FAIL" and worst[1] >= 0.25,
    }


def evaluate_uniqueness(payload, params=None):
    """DQ-04 Uniqueness: PK, business key, composite key, double transaction, retry dup, cross-partition dup."""
    p = payload or {}
    prm = params or {}
    guard = _check_exception_or_maintenance(p)
    if guard:
        return guard

    if p.get("missing_observation"):
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Thiếu quan sát trùng khóa", "bump": False}

    dup_cnt = p.get("duplicate_count")
    if dup_cnt is None:
        dup_cnt = p.get("cross_partition_dup_count", p.get("retry_dup_count"))
    total_rows = p.get("total_rows", p.get("denominator"))

    st, score, rcode, detail = _eval_abs_and_rel(
        dup_cnt,
        total_rows,
        abs_fail=prm.get("max_dup_count_fail", 0),
        abs_warn=prm.get("max_dup_count_warn"),
        rel_fail=prm.get("max_dup_rate_fail"),
        rel_warn=prm.get("max_dup_rate_warn"),
        min_denominator=float(prm.get("min_denominator", 0)),
    )
    key_type = str(p.get("key_type") or "primary_key").upper()
    if st != "PASS" and st != "SKIP":
        rcode = f"DUPLICATE_{key_type}"
    return {
        "status": st,
        "score": score,
        "reason_code": rcode,
        "event_class": "MISSING_EVIDENCE" if st == "SKIP" else ("DATA_QUALITY_VIOLATION" if st != "PASS" else "NORMAL"),
        "detail": f"DQ-04 Uniqueness ({key_type}): {detail}",
        "bump": st == "FAIL" and (float(dup_cnt or 0) >= float(prm.get("bump_dup_count", 100))),
    }


def evaluate_validity(payload, params=None):
    """DQ-05 Validity: định dạng, miền giá trị, ngày, số âm cấm, mã danh mục, độ dài, precision/scale, đa cột."""
    p = payload or {}
    prm = params or {}
    guard = _check_exception_or_maintenance(p)
    if guard:
        return guard

    if p.get("missing_observation"):
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Thiếu quan sát tính hợp lệ", "bump": False}

    rule_type = str(p.get("rule_type") or "generic_validity").upper()
    st, score, rcode, detail = _eval_abs_and_rel(
        p.get("invalid_count"),
        p.get("denominator"),
        abs_fail=prm.get("abs_fail"),
        abs_warn=prm.get("abs_warn"),
        rel_fail=prm.get("rel_fail", 0.01),
        rel_warn=prm.get("rel_warn", 0.002),
        min_denominator=float(prm.get("min_denominator", 10)),
    )
    if st in ("FAIL", "WARN"):
        rcode = f"VALIDITY_{rule_type}_{st}"
    return {
        "status": st,
        "score": score,
        "reason_code": rcode,
        "event_class": "MISSING_EVIDENCE" if st == "SKIP" else ("BUSINESS_RULE_VIOLATION" if st != "PASS" else "NORMAL"),
        "detail": f"DQ-05 Validity ({rule_type}): {detail}",
        "bump": st == "FAIL" and score is not None and score >= float(prm.get("rel_fail", 0.01)) * 5.0,
    }


def evaluate_consistency(payload, params=None):
    """DQ-06 Consistency: cùng đối tượng khác thông tin, mâu thuẫn đa bảng, trạng thái/tỷ giá/đơn vị không đồng nhất."""
    p = payload or {}
    prm = params or {}
    guard = _check_exception_or_maintenance(p)
    if guard:
        return guard

    if p.get("missing_observation"):
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Thiếu quan sát tính nhất quán", "bump": False}

    ctype = str(p.get("consistency_type") or "cross_table").upper()
    st, score, rcode, detail = _eval_abs_and_rel(
        p.get("conflict_count"),
        p.get("denominator"),
        abs_fail=prm.get("abs_fail", 0),
        abs_warn=prm.get("abs_warn"),
        rel_fail=prm.get("rel_fail", 0.005),
        rel_warn=prm.get("rel_warn", 0.001),
        min_denominator=float(prm.get("min_denominator", 10)),
    )
    if st in ("FAIL", "WARN"):
        rcode = f"CONSISTENCY_{ctype}_{st}"
    return {
        "status": st,
        "score": score,
        "reason_code": rcode,
        "event_class": "MISSING_EVIDENCE" if st == "SKIP" else ("DATA_QUALITY_VIOLATION" if st != "PASS" else "NORMAL"),
        "detail": f"DQ-06 Consistency ({ctype}): {detail}",
        "bump": st == "FAIL" and ctype in ("FX_UNIT_MISMATCH", "CROSS_TABLE_VALUE"),
    }


def evaluate_referential_integrity(payload, params=None):
    """DQ-07 Referential Integrity: orphan, missing dim, late-arriving dim (grace), parent-child, expired key, 1-N."""
    p = payload or {}
    prm = params or {}
    guard = _check_exception_or_maintenance(p)
    if guard:
        return guard

    if p.get("missing_observation"):
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Thiếu quan sát toàn vẹn tham chiếu", "bump": False}

    # Quan hệ nhiều bản ghi ngoài dự kiến (join fan-out 1-N)
    join_ratio = p.get("join_ratio")
    if join_ratio is not None and not _is_missing_num(join_ratio):
        jr = float(join_ratio)
        max_jr = float(prm.get("max_join_ratio", 1.0))
        if jr > max_jr:
            return {"status": "FAIL", "score": jr, "reason_code": "UNEXPECTED_CARDINALITY_FANOUT",
                    "event_class": "DATA_QUALITY_VIOLATION", "detail": f"join_ratio={jr:.4f} > {max_jr:.4f}", "bump": True}

    # Late-arriving dimension trong grace period -> WARN theo dõi, chưa FAIL tức thì
    st, score, rcode, detail = _eval_abs_and_rel(
        p.get("orphan_count"),
        p.get("denominator"),
        abs_fail=prm.get("abs_fail"),
        abs_warn=prm.get("abs_warn"),
        rel_fail=prm.get("rel_fail", 0.001),
        rel_warn=prm.get("rel_warn", 0.0005),
        min_denominator=float(prm.get("min_denominator", 10)),
    )
    ri_type = str(p.get("ri_type") or "orphan").upper()
    if st == "FAIL" and p.get("late_arriving_grace_active"):
        return {"status": "WARN", "score": score, "reason_code": "LATE_ARRIVING_DIM_GRACE",
                "event_class": "EXPECTED_BUSINESS_CHANGE", "detail": f"Late-arriving dimension trong grace period ({detail})", "bump": False}
    if st in ("FAIL", "WARN"):
        rcode = f"RI_{ri_type}_{st}"
    return {
        "status": st,
        "score": score,
        "reason_code": rcode,
        "event_class": "MISSING_EVIDENCE" if st == "SKIP" else ("DATA_QUALITY_VIOLATION" if st != "PASS" else "NORMAL"),
        "detail": f"DQ-07 Referential ({ri_type}): {detail}",
        "bump": st == "FAIL" and ri_type in ("MISSING_DIMENSION", "INVALID_PARENT_CHILD"),
    }


def build_core_dq_pushdown_sql(dialect, table, check_type, *, column=None, ref_table=None, ref_column=None, key_columns=None):
    """Sinh SQL push-down tổng hợp an toàn (R-05) tái sử dụng db_adapters.get_adapter(dialect).qid()."""
    ad = db_adapters.get_adapter(dialect)
    qt = ad.qid(_check_ident(table))
    if check_type == "completeness_null_empty":
        qc = ad.qid(_check_ident(column))
        return (
            f"SELECT COUNT(*) AS denominator, "
            f"SUM(CASE WHEN {qc} IS NULL THEN 1 ELSE 0 END) AS null_count, "
            f"SUM(CASE WHEN {qc} = '' THEN 1 ELSE 0 END) AS empty_count "
            f"FROM {qt}"
        )
    if check_type == "uniqueness_composite":
        cols = [ad.qid(_check_ident(c)) for c in (key_columns or [column])]
        grp = ", ".join(cols)
        return (
            f"SELECT COUNT(*) AS duplicate_groups, COALESCE(SUM(c - 1), 0) AS duplicate_count "
            f"FROM (SELECT {grp}, COUNT(*) AS c FROM {qt} GROUP BY {grp} HAVING COUNT(*) > 1) dup_sub"
        )
    if check_type == "referential_orphan":
        qc = ad.qid(_check_ident(column))
        qrt = ad.qid(_check_ident(ref_table))
        qrc = ad.qid(_check_ident(ref_column))
        return (
            f"SELECT COUNT(*) AS denominator, "
            f"SUM(CASE WHEN r.{qrc} IS NULL THEN 1 ELSE 0 END) AS orphan_count "
            f"FROM {qt} t LEFT JOIN {qrt} r ON t.{qc} = r.{qrc}"
        )
    raise ValueError(f"check_type không hỗ trợ: {check_type}")


def dispatch_core_dimension(method, payload, history=None, params=None):
    """Điểm nối duy nhất vào dq_ew.Engine._eval() cho 7 nhóm DQ-01..DQ-07."""
    if isinstance(payload, str):
        payload = json.loads(payload) if payload.strip() else {}
    if method == "DQ_FRESHNESS":
        return evaluate_freshness(payload, params)
    if method == "DQ_VOLUME":
        return evaluate_volume(payload, history=history, params=params)
    if method == "DQ_COMPLETENESS":
        return evaluate_completeness(payload, history=history, params=params)
    if method == "DQ_UNIQUENESS":
        return evaluate_uniqueness(payload, params)
    if method == "DQ_VALIDITY":
        return evaluate_validity(payload, params)
    if method == "DQ_CONSISTENCY":
        return evaluate_consistency(payload, params)
    if method == "DQ_REFERENTIAL":
        return evaluate_referential_integrity(payload, params)
    raise ValueError(f"Core DQ method không hỗ trợ: {method}")
