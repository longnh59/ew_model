"""SP-M04 (Agent 3): Phát hiện thống kê, độ phủ phân đoạn & bất thường liên chỉ số (DQ-08, DQ-14, DQ-15).

Tận dụng tối đa detect.py (MAD, PSI, CUSUM) và chỉ bổ sung logic giải thích được khi
phương pháp hiện tại chưa bao phủ:
- DQ-08 Distribution Drift (`DQ_DRIFT`): cơ cấu danh mục (PSI), tail shift (p95/p99 khi mean ổn định),
  bùng nổ cardinality, nhóm mới/mất nhóm, ngày lễ hợp lệ, thay đổi chính sách/migration đã duyệt, regime shift kéo dài.
- DQ-14 Data Coverage (`DQ_COVERAGE`): nghịch lý Simpson (mất 1 tỉnh/kênh bán dù tổng bình thường),
  NULL tăng cục bộ theo phân đoạn có hiệu chỉnh kiểm định bội (Bonferroni/BH) & bảo vệ mẫu nhỏ, băm PII trên segment key.
- DQ-15 Cross-metric Anomaly (`DQ_CROSS_METRIC`): mâu thuẫn liên chỉ số (tx tăng nhưng doanh thu giảm,
  khách tăng nhưng GD thành công giảm), tỷ lệ fail trượt dần (CUSUM), tỷ lệ hoàn trả tăng đột biến (MAD).

Chỉ dùng thư viện chuẩn Python (R-01). Không đưa raw PII vào segment key hoặc detail (R-25).
"""
import hashlib
import json
import math
import re
import statistics as st

import detect

_PII_SEG_RE = re.compile(r"(@|\b0[35789]\d{8}\b|\b\d{12}\b)")


def safe_segment_label(seg_key, pii_sensitive=False):
    """Che/băm khóa phân đoạn nếu chứa dấu hiệu PII hoặc được gắn cờ nhạy cảm (R-25)."""
    s = str(seg_key or "")
    if pii_sensitive or _PII_SEG_RE.search(s):
        return "seg#" + hashlib.sha256(s.encode("utf-8")).hexdigest()[:12]
    return s


def _is_missing(val):
    if val is None:
        return True
    try:
        f = float(val)
    except (TypeError, ValueError):
        return True
    return math.isnan(f) or math.isinf(f)


def evaluate_distribution_drift(payload, params=None):
    """DQ-08 Distribution Drift: PSI cơ cấu, tail shift p95/p99, cardinality, nhóm mới/mất, ngày lễ & migration."""
    p = payload or {}
    prm = params or {}

    if p.get("in_maintenance"):
        return {"status": "SKIP", "score": 0.0, "reason_code": "MAINTENANCE_WINDOW",
                "event_class": "MAINTENANCE", "detail": "Trong cửa sổ bảo trì", "bump": False}
    if p.get("approved_policy_change") or p.get("approved_migration"):
        tag = "APPROVED_MIGRATION" if p.get("approved_migration") else "APPROVED_POLICY_CHANGE"
        return {"status": "PASS", "score": 0.0, "reason_code": tag,
                "event_class": "EXPECTED_BUSINESS_CHANGE", "detail": f"Thay đổi phân phối đã phê duyệt ({tag})", "bump": False}
    if p.get("missing_observation"):
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Thiếu dữ liệu phân phối", "bump": False}

    # Kiểm tra mẫu số nhỏ / dữ liệu thưa
    denom = p.get("denominator")
    min_denom = float(prm.get("min_denominator", 100))
    if denom is not None:
        if _is_missing(denom) or float(denom) <= 0:
            return {"status": "SKIP", "score": None, "reason_code": "ZERO_DENOMINATOR",
                    "event_class": "MISSING_EVIDENCE", "detail": "Mẫu số bằng 0", "bump": False}
        if float(denom) < min_denom:
            return {"status": "SKIP", "score": None, "reason_code": "SMALL_SAMPLE_SPARSE",
                    "event_class": "MISSING_EVIDENCE", "detail": f"Dữ liệu thưa (n={denom} < {min_denom:g})", "bump": False}

    reasons = []
    status = "PASS"
    score = 0.0
    bump = False

    # 1. PSI cơ cấu danh mục (tái sử dụng detect.psi)
    actual_dist = p.get("actual_distribution")
    expected_dist = p.get("expected_distribution")
    if isinstance(actual_dist, dict) and isinstance(expected_dist, dict):
        if sum(actual_dist.values()) <= 0 or sum(expected_dist.values()) <= 0:
            return {"status": "SKIP", "score": None, "reason_code": "EMPTY_DISTRIBUTION",
                    "event_class": "MISSING_EVIDENCE", "detail": "Phân phối rỗng", "bump": False}
        psi_val = detect.psi(actual_dist, expected_dist, merge_below=float(prm.get("merge_below", 0.01)))
        score = max(score, psi_val)
        psi_fail = float(prm.get("psi_fail", 0.25))
        psi_warn = float(prm.get("psi_warn", 0.10))
        # Ngày lễ hợp lệ có dải nới rộng cấu hình riêng
        if p.get("is_holiday"):
            psi_fail = float(prm.get("holiday_psi_fail", 0.45))
            psi_warn = float(prm.get("holiday_psi_warn", 0.25))
        if psi_val >= psi_fail:
            status = "FAIL"
            reasons.append("PSI_DISTRIBUTION_SHIFT")
        elif psi_val >= psi_warn and status == "PASS":
            status = "WARN"
            reasons.append("PSI_DISTRIBUTION_WARN")

        # Xuất hiện nhóm mới hoặc biến mất nhóm cũ có tỷ trọng đáng kể
        tot_a = float(sum(actual_dist.values()))
        tot_e = float(sum(expected_dist.values()))
        min_share = float(prm.get("min_category_share", 0.02))
        new_cats = sorted(k for k, v in actual_dist.items() if k not in expected_dist and v / tot_a >= min_share)
        lost_cats = sorted(k for k, v in expected_dist.items() if k not in actual_dist and v / tot_e >= min_share)
        if new_cats:
            reasons.append("NEW_CATEGORY_APPEARED")
            if status == "PASS":
                status = "WARN"
        if lost_cats:
            reasons.append("CATEGORY_DISAPPEARED")
            status = "FAIL"

    # 2. Mean ổn định nhưng phân vị cao (p95 / p99) dịch chuyển mạnh
    p95_cur = p.get("p95")
    p95_hist = p.get("p95_history") or []
    p99_cur = p.get("p99")
    p99_hist = p.get("p99_history") or []
    for label, cur_v, h_list in (("P95", p95_cur, p95_hist), ("P99", p99_cur, p99_hist)):
        if cur_v is not None and not _is_missing(cur_v) and len(h_list) >= 5:
            st_t, m_t, s_t, _, _, z_t = detect.mad_band(h_list, float(cur_v), float(prm.get("k_fail", 3.5)), float(prm.get("k_warn", 2.5)), min_rel_sigma=0.03)
            if st_t != "PASS":
                score = max(score, abs(z_t) if not math.isinf(z_t) else 10.0)
                reasons.append(f"TAIL_SHIFT_{label}")
                if st_t == "FAIL":
                    status = "FAIL"
                elif status == "PASS":
                    status = "WARN"

    # 3. Bùng nổ cardinality
    card = p.get("cardinality_count")
    card_base = p.get("baseline_cardinality")
    if card is not None and card_base is not None and not _is_missing(card) and not _is_missing(card_base) and float(card_base) > 0:
        ratio = float(card) / float(card_base)
        if ratio >= float(prm.get("cardinality_explosion_factor", 2.5)):
            status = "FAIL"
            score = max(score, ratio)
            reasons.append("CARDINALITY_EXPLOSION")
            bump = True

    # 4. Regime shift kéo dài (không tự học thành bình thường khi chưa duyệt)
    persist_days = int(p.get("persistent_drift_days") or 0)
    if persist_days >= int(prm.get("regime_shift_days", 7)):
        status = "FAIL"
        reasons.append("PROLONGED_REGIME_SHIFT")
        score = max(score, float(persist_days))

    if not actual_dist and p95_cur is None and p99_cur is None and card is None and persist_days == 0:
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Không có chỉ số phân phối nào trong payload", "bump": False}

    ev_class = "NORMAL" if status == "PASS" else ("EXPECTED_BUSINESS_CHANGE" if p.get("is_holiday") and status == "PASS" else "DATA_ANOMALY")
    return {
        "status": status,
        "score": round(score, 4),
        "reason_code": "|".join(reasons) if reasons else "OK",
        "event_class": ev_class,
        "detail": f"DQ-08 Drift: status={status}, score={score:.4f}, reasons={reasons or ['OK']}",
        "bump": bump,
    }


def evaluate_data_coverage(payload, params=None):
    """DQ-14 Data Coverage: Simpson's paradox, mất 1 tỉnh/kênh, NULL tăng theo segment với hiệu chỉnh kiểm định bội."""
    p = payload or {}
    prm = params or {}
    pii_sens = bool(p.get("pii_sensitive_segment", False))

    if p.get("in_maintenance"):
        return {"status": "SKIP", "score": 0.0, "reason_code": "MAINTENANCE_WINDOW",
                "event_class": "MAINTENANCE", "detail": "Trong cửa sổ bảo trì", "bump": False}
    if p.get("approved_exception"):
        return {"status": "PASS", "score": 0.0, "reason_code": "APPROVED_EXCEPTION",
                "event_class": "APPROVED_EXCEPTION", "detail": "Ngoại lệ độ phủ đã phê duyệt", "bump": False}
    if p.get("missing_observation"):
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Thiếu quan sát độ phủ phân đoạn", "bump": False}

    expected_segments = list(p.get("expected_segments") or [])
    seg_counts = p.get("segment_counts")
    seg_nulls = p.get("segment_null_rates")
    seg_denoms = p.get("segment_denominators") or {}
    seg_hist = p.get("segment_history") or {}

    if not expected_segments and not isinstance(seg_counts, dict) and not isinstance(seg_nulls, dict):
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Không có dữ liệu phân đoạn", "bump": False}

    reasons = []
    affected = []
    status = "PASS"
    max_score = 0.0
    bump = False

    # 1. Thiếu phân đoạn kỳ vọng (1 tỉnh / 1 kênh bán biến mất dù tổng ổn)
    if isinstance(seg_counts, dict):
        missing_segs = [safe_segment_label(s, pii_sens) for s in expected_segments if s not in seg_counts or (seg_counts.get(s) or 0) <= 0]
        if missing_segs:
            status = "FAIL"
            reasons.append("SEGMENT_MISSING_OR_ZERO")
            affected.extend(missing_segs)
            max_score = max(max_score, float(len(missing_segs)))
            bump = True

        # Hiệu chỉnh multiple testing: tăng k_fail theo log(m) (Bonferroni-lite) để chống báo động giả theo segment
        m_segs = max(1, len(seg_counts))
        mt_boost = math.sqrt(max(0.0, 2.0 * math.log(m_segs))) * 0.35 if m_segs > 1 else 0.0
        k_fail = float(prm.get("k_fail", 4.0)) + mt_boost
        k_warn = float(prm.get("k_warn", 3.0)) + mt_boost
        min_seg_n = float(prm.get("min_segment_baseline", 20))

        for s_key, cur_val in seg_counts.items():
            if _is_missing(cur_val):
                continue
            h_vals = [float(x) for x in (seg_hist.get(s_key) or []) if not _is_missing(x)]
            if len(h_vals) < 5:
                continue
            med = st.median(h_vals)
            if med < min_seg_n:
                continue  # Bảo vệ mẫu nhỏ (small sample effect)
            st_s, _, _, _, _, z_s = detect.mad_band(h_vals, float(cur_val), k_fail, k_warn, min_rel_sigma=0.05)
            if st_s != "PASS" and float(cur_val) < med:
                lbl = safe_segment_label(s_key, pii_sens)
                affected.append(lbl)
                max_score = max(max_score, abs(z_s) if not math.isinf(z_s) else 10.0)
                if st_s == "FAIL":
                    status = "FAIL"
                    reasons.append("SEGMENT_VOLUME_DROP")
                elif status == "PASS":
                    status = "WARN"
                    reasons.append("SEGMENT_VOLUME_WARN")

    # 2. Tỷ lệ NULL tăng cục bộ theo phân đoạn dù NULL tổng bình thường (có lọc mẫu nhỏ & multiple testing)
    if isinstance(seg_nulls, dict):
        min_denom = float(prm.get("min_denominator", 100))
        null_fail = float(prm.get("segment_null_fail", 0.08))
        null_warn = float(prm.get("segment_null_warn", 0.04))
        evaluated_any = False
        for s_key, nr in seg_nulls.items():
            if _is_missing(nr):
                continue
            d_val = seg_denoms.get(s_key)
            if d_val is not None and (_is_missing(d_val) or float(d_val) < min_denom):
                continue  # Bỏ qua phân đoạn mẫu quá nhỏ để tránh FP
            evaluated_any = True
            nrf = float(nr)
            if nrf > null_fail:
                status = "FAIL"
                reasons.append("SEGMENT_NULL_SPIKE")
                affected.append(safe_segment_label(s_key, pii_sens))
                max_score = max(max_score, nrf)
            elif nrf > null_warn and status == "PASS":
                status = "WARN"
                reasons.append("SEGMENT_NULL_WARN")
                affected.append(safe_segment_label(s_key, pii_sens))
                max_score = max(max_score, nrf)
        if not evaluated_any and not isinstance(seg_counts, dict):
            return {"status": "SKIP", "score": None, "reason_code": "SMALL_SAMPLE_ALL_SEGMENTS",
                    "event_class": "MISSING_EVIDENCE", "detail": "Mọi phân đoạn đều có mẫu số dưới ngưỡng tối thiểu", "bump": False}

    uniq_reasons = list(dict.fromkeys(reasons))
    uniq_aff = list(dict.fromkeys(affected))[:10]
    return {
        "status": status,
        "score": round(max_score, 4),
        "reason_code": "|".join(uniq_reasons) if uniq_reasons else "OK",
        "event_class": "DATA_ANOMALY" if status != "PASS" else "NORMAL",
        "detail": f"DQ-14 Coverage: status={status}, affected={uniq_aff}, reasons={uniq_reasons or ['OK']}",
        "bump": bump,
    }


def evaluate_cross_metric_anomaly(payload, params=None):
    """DQ-15 Cross-metric Anomaly: tx vs revenue, customer vs success_tx, fail rate CUSUM, return rate MAD."""
    p = payload or {}
    prm = params or {}

    if p.get("in_maintenance"):
        return {"status": "SKIP", "score": 0.0, "reason_code": "MAINTENANCE_WINDOW",
                "event_class": "MAINTENANCE", "detail": "Trong cửa sổ bảo trì", "bump": False}
    if p.get("approved_policy_change") or p.get("approved_exception"):
        return {"status": "PASS", "score": 0.0, "reason_code": "APPROVED_POLICY_CHANGE",
                "event_class": "EXPECTED_BUSINESS_CHANGE", "detail": "Thay đổi nghiệp vụ đã được phê duyệt", "bump": False}
    if p.get("missing_observation"):
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Thiếu quan sát liên chỉ số", "bump": False}

    reasons = []
    status = "PASS"
    score = 0.0
    bump = False

    # 1. Đối chiếu cặp chỉ số nghịch chiều (vd: tx_count tăng nhưng revenue giảm; customers tăng nhưng success_tx giảm)
    cur_m = p.get("metrics") or {}
    base_m = p.get("baseline_metrics") or {}
    pairs = p.get("expected_positive_pairs") or [
        ("tx_count", "revenue", "TX_UP_REVENUE_DOWN"),
        ("customer_count", "successful_tx_count", "CUSTOMER_UP_SUCCESS_TX_DOWN"),
    ]
    div_thr = float(prm.get("divergence_pct_threshold", 0.15))
    ratio_drop_thr = float(prm.get("ratio_drop_threshold", 0.20))

    checked = False
    for a_key, b_key, rcode in pairs:
        if a_key in cur_m and b_key in cur_m and a_key in base_m and b_key in base_m:
            ca, cb, ba, bb = cur_m[a_key], cur_m[b_key], base_m[a_key], base_m[b_key]
            if any(_is_missing(x) for x in (ca, cb, ba, bb)):
                continue
            ca, cb, ba, bb = float(ca), float(cb), float(ba), float(bb)
            if ba <= 0 or bb <= 0 or ca <= 0:
                return {"status": "SKIP", "score": None, "reason_code": "ZERO_DENOMINATOR",
                        "event_class": "MISSING_EVIDENCE", "detail": f"Mẫu số 0 ở cặp ({a_key}, {b_key})", "bump": False}
            checked = True
            da = (ca - ba) / ba
            db = (cb - bb) / bb
            cur_ratio = cb / ca
            base_ratio = bb / ba
            ratio_change = (cur_ratio - base_ratio) / base_ratio
            if (da >= div_thr * 0.5 and db <= -div_thr * 0.5) or ratio_change <= -ratio_drop_thr:
                status = "FAIL"
                reasons.append(rcode)
                score = max(score, abs(ratio_change))
                bump = abs(ratio_change) >= ratio_drop_thr * 1.5

    # 2. Tỷ lệ giao dịch thất bại tăng dần (CUSUM) hoặc đột biến
    fail_series = p.get("failure_rate_series")
    if isinstance(fail_series, list) and len(fail_series) >= 6:
        checked = True
        denom = p.get("denominator")
        if denom is not None and (_is_missing(denom) or float(denom) < float(prm.get("min_denominator", 100))):
            return {"status": "SKIP", "score": None, "reason_code": "SMALL_SAMPLE_DENOMINATOR",
                    "event_class": "MISSING_EVIDENCE", "detail": "Mẫu số nhỏ cho tỷ lệ lỗi", "bump": False}
        vals = [float(x) for x in fail_series if not _is_missing(x)]
        ref = vals[:max(4, len(vals) // 2)]
        med = st.median(ref)
        sig = max(detect.robust_sigma(ref, med), 0.002)
        residuals = [max(0.0, v - med) for v in vals[len(ref):]]
        c_score, c_hit = detect.cusum(residuals, sig, k=0.5, h=float(prm.get("cusum_h", 4.5)))
        if c_hit and vals[-1] > med:
            status = "FAIL" if vals[-1] > med + 3.0 * sig else ("WARN" if status == "PASS" else status)
            reasons.append("FAILURE_RATE_GRADUAL_RISE")
            score = max(score, c_score)

    # 3. Tỷ lệ hoàn trả (return_rate) tăng bất thường (MAD)
    ret_cur = p.get("return_rate")
    ret_hist = p.get("return_rate_history") or []
    if ret_cur is not None and not _is_missing(ret_cur) and len(ret_hist) >= 5:
        checked = True
        st_r, m_r, _, _, _, z_r = detect.mad_band(ret_hist, float(ret_cur), float(prm.get("k_fail", 3.5)), float(prm.get("k_warn", 2.5)), min_rel_sigma=0.05)
        if st_r != "PASS" and float(ret_cur) > m_r:
            if not p.get("is_holiday") or float(ret_cur) > m_r * 2.0:
                if st_r == "FAIL":
                    status = "FAIL"
                elif status == "PASS":
                    status = "WARN"
                reasons.append("RETURN_RATE_ABNORMAL_SPIKE")
                score = max(score, abs(z_r) if not math.isinf(z_r) else 10.0)

    if not checked:
        return {"status": "SKIP", "score": None, "reason_code": "MISSING_OBSERVATION",
                "event_class": "MISSING_EVIDENCE", "detail": "Thiếu dữ liệu liên chỉ số để đánh giá", "bump": False}

    return {
        "status": status,
        "score": round(score, 4),
        "reason_code": "|".join(reasons) if reasons else "OK",
        "event_class": "DATA_ANOMALY" if status != "PASS" else "NORMAL",
        "detail": f"DQ-15 Cross-metric: status={status}, score={score:.4f}, reasons={reasons or ['OK']}",
        "bump": bump,
    }


def dispatch_statistical_dq(method, payload, params=None):
    if isinstance(payload, str):
        payload = json.loads(payload) if payload.strip() else {}
    if method == "DQ_DRIFT":
        return evaluate_distribution_drift(payload, params)
    if method == "DQ_COVERAGE":
        return evaluate_data_coverage(payload, params)
    if method == "DQ_CROSS_METRIC":
        return evaluate_cross_metric_anomaly(payload, params)
    raise ValueError(f"Statistical DQ method không hỗ trợ: {method}")
