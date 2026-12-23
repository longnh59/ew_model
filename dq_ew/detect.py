"""7 phương pháp phát hiện. Hàm thuần: không I/O, không đọc cấu hình."""
import math
import statistics as st
from datetime import date, datetime, timedelta

OPS = {"gt": lambda v, t: v > t, "lt": lambda v, t: v < t, "ge": lambda v, t: v >= t,
       "le": lambda v, t: v <= t, "eq": lambda v, t: v == t, "ne": lambda v, t: v != t}


def robust_sigma(xs, m):
    """σ = 1.4826·MAD; MAD = 0 → 1.2533·mean|x−m|; vẫn 0 → 0."""
    mad = st.median(abs(x - m) for x in xs)
    if mad > 0:
        return 1.4826 * mad
    return 1.2533 * st.fmean(abs(x - m) for x in xs)


def mad_band(history, value, k_fail, k_warn, sigma=None, small_sample_t=False, min_rel_sigma=0.0):
    """Trả (status, m, sigma, lo_fail, hi_fail, z). sigma truyền vào (σ gộp) thì dùng thay σ từ history."""
    m = st.median(history)
    s = robust_sigma(history, m) if not sigma else sigma
    if sigma is None and small_sample_t and len(history) < 10:
        # Bảo vệ mẫu nhỏ (5..9 điểm): nới nhẹ hệ số t để giảm báo động giả khi MAD cụm nhỏ
        s = s * (1.0 + 0.30 * (10 - len(history)) / 5.0)
    if min_rel_sigma > 0 and abs(m) > 0:
        s = max(s, abs(m) * min_rel_sigma)
    if s == 0:
        z = 0.0 if value == m else math.inf
    else:
        z = (value - m) / s
    status = "FAIL" if abs(z) > k_fail else "WARN" if abs(z) > k_warn else "PASS"
    return status, m, s, m - k_fail * s, m + k_fail * s, z


def cusum(residuals, sigma, k=0.5, h=5.0, clip=3.0, recovery_reset_n=0, decay_factor=0.5):
    """CUSUM hai phía trên phần dư chuẩn hóa, chặn ±clip. Hỗ trợ recovery reset có kiểm soát (SP-M02)."""
    if sigma <= 0:
        return 0.0, False
    sp = sn = 0.0
    clean_streak = 0
    reset_n = int(recovery_reset_n or 0)
    band_clean = max(float(k), 1.0)
    for r in residuals:
        z = max(-clip, min(clip, r / sigma))
        sp = max(0.0, sp + z - k)
        sn = max(0.0, sn - z - k)
        if reset_n > 0:
            if abs(z) <= band_clean:
                clean_streak += 1
                if clean_streak >= reset_n:
                    sp = 0.0
                    sn = 0.0
                elif decay_factor < 1.0:
                    sp *= float(decay_factor)
                    sn *= float(decay_factor)
            else:
                clean_streak = 0
    score = max(sp, sn)
    return score, score >= h


def psi(actual, expected, merge_below=0.01):
    """PSI = Σ (a−e)·ln(a/e). Nhóm < merge_below hoặc = 0 ở một trong hai phía gộp vào 'Khác'."""
    ta, te = sum(actual.values()), sum(expected.values())
    if ta <= 0 or te <= 0:
        return 0.0
    keys = set(actual) | set(expected)
    a = {k: actual.get(k, 0) / ta for k in keys}
    e = {k: expected.get(k, 0) / te for k in keys}
    small = [k for k in keys if a[k] < merge_below or e[k] < merge_below]
    if small:
        oa, oe = sum(a.pop(k) for k in small), sum(e.pop(k) for k in small)
        if oa > 0 and oe > 0:  # ponytail: 'Khác' rỗng một phía thì bỏ, không tính vô cực
            a["Khác"] = a.get("Khác", 0) + oa
            e["Khác"] = e.get("Khác", 0) + oe
    return sum((a[k] - e[k]) * math.log(a[k] / e[k]) for k in a)


def smoothed_rate(rates, alpha, cv_trigger):
    """Tốc độ dùng cho ETA: tốc độ gần nhất; nếu CV của 3 tốc độ gần nhất > cv_trigger thì EWMA."""
    last3 = rates[-3:]
    if len(last3) >= 2 and st.fmean(last3) > 0 and st.pstdev(last3) / st.fmean(last3) > cv_trigger:
        r = rates[0]
        for x in rates[1:]:
            r = alpha * x + (1 - alpha) * r
        return r
    return rates[-1]


def eta(now, expected_total, loaded, rate_per_s):
    if loaded >= expected_total:
        return now
    if rate_per_s <= 0:
        return None  # không nạp được nữa: caller coi là trễ
    return now + timedelta(seconds=(expected_total - loaded) / rate_per_s)


def days_left(series, limit, windows=(7, 30)):
    """series: [(ordinal_day, value)] tăng dần. Trả số ngày còn lại nhỏ nhất qua các cửa sổ; inf nếu không tăng."""
    if not series:
        return math.inf
    last_day, current = series[-1]
    best = math.inf
    for w in windows:
        pts = [(d, v) for d, v in series if d > last_day - w]
        if len(pts) < 3:
            continue
        slope = st.linear_regression([d for d, _ in pts], [v for _, v in pts]).slope
        if slope > 0:
            best = min(best, (limit - current) / slope)
    return best


def rule(value, op, fail=None, warn=None):
    if fail is not None and OPS[op](value, fail):
        return "FAIL"
    if warn is not None and OPS[op](value, warn):
        return "WARN"
    return "PASS"


def state_diff(prev, curr):
    """So 2 snapshot dạng {khóa: giá trị}. Trả (changed, diff)."""
    prev, curr = prev or {}, curr or {}
    diff = {"added": sorted(set(curr) - set(prev)),
            "removed": sorted(set(prev) - set(curr)),
            "changed": sorted(k for k in set(prev) & set(curr) if prev[k] != curr[k])}
    return any(diff.values()), diff


def _col_spec_is_required(spec):
    if isinstance(spec, dict):
        if spec.get("required") is True or spec.get("nullable") is False:
            return True
        spec_str = str(spec.get("type") or "")
    else:
        spec_str = str(spec or "")
    up = spec_str.upper()
    return ("NOT NULL" in up) and ("DEFAULT" not in up)


def _col_spec_type(spec):
    if isinstance(spec, dict):
        return str(spec.get("type") or "")
    return str(spec or "")


def classify_schema_diff(
    prev,
    curr,
    *,
    metric="schema_snapshot",
    contract_mode="backward_compatible",
    allow_additive_nullable=True,
    has_strict_contract=False,
):
    """SP-M02 Agent 4: Phân loại thay đổi schema/quyền theo hợp đồng dữ liệu.

    Phân biệt rõ:
      - added_nullable (chỉ không phá vỡ khi hợp đồng cho phép và không phải grant_snapshot)
      - added_required (NOT NULL không default -> phá vỡ)
      - removed (xóa cột -> phá vỡ)
      - type_changed (đổi kiểu -> phá vỡ)
      - renamed (đổi tên cùng kiểu -> phá vỡ)
      - grant_changed (thay đổi quyền -> luôn cảnh báo bảo mật)
      - contract_violation (bảng hợp đồng nghiêm ngặt -> mọi thay đổi đều phá vỡ)
    """
    prev, curr = prev or {}, curr or {}
    changed, raw = state_diff(prev, curr)
    if not changed:
        return "PASS", {"classification": "unchanged", "breaking": False, **raw}

    if metric == "grant_snapshot":
        return "FAIL", {"classification": "grant_changed", "breaking": True, "grant_changed": raw, **raw}

    added_nullable = []
    added_required = []
    for col in raw["added"]:
        if _col_spec_is_required(curr[col]):
            added_required.append(col)
        else:
            added_nullable.append(col)

    # Phát hiện đổi tên khả nghi: 1 cột bị xóa và 1 cột mới cùng kiểu dữ liệu
    renamed = []
    rem_remaining = list(raw["removed"])
    if rem_remaining and raw["added"]:
        for rc in list(rem_remaining):
            rt = _col_spec_type(prev[rc])
            cand = next((ac for ac in raw["added"] if _col_spec_type(curr[ac]) == rt and ac not in [x["to"] for x in renamed]), None)
            if cand is not None:
                renamed.append({"from": rc, "to": cand, "type": rt})

    type_changed = list(raw["changed"])
    strict_viol = bool(has_strict_contract or contract_mode == "strict")
    breaking = bool(
        raw["removed"]
        or type_changed
        or added_required
        or renamed
        or (strict_viol and bool(added_nullable))
        or (not allow_additive_nullable and bool(added_nullable))
    )
    if breaking:
        cls = (
            "contract_violation"
            if (strict_viol and not (raw["removed"] or type_changed or added_required))
            else ("renamed" if renamed and not type_changed and not added_required else "breaking_schema_change")
        )
        status = "FAIL"
    else:
        cls = "non_breaking_additive_nullable"
        status = "PASS"

    detail = {
        "classification": cls,
        "breaking": breaking,
        "contract_mode": "strict" if strict_viol else contract_mode,
        "added_nullable": added_nullable,
        "added_required": added_required,
        "removed": raw["removed"],
        "type_changed": type_changed,
        "renamed": renamed,
        "added": raw["added"],
        "changed": raw["changed"],
    }
    return status, detail


def _parse_date_ord_dow(d_str):
    d_obj = date.fromisoformat(str(d_str)[:10])
    return d_obj.toordinal(), d_obj.weekday()


def holt_winters_band(
    series,
    value,
    k_fail,
    k_warn,
    season_len=7,
    alpha=0.3,
    beta=0.1,
    gamma=0.2,
    seasonal="add",
    dates=None,
    target_date=None,
):
    """Holt-Winters (san mũ ba bậc: mức + xu hướng + mùa vụ).

    Khi truyền dates & target_date (SP-M02 calendar_aware_seasonality):
      - Căn mùa vụ theo thứ lịch thực (weekday 0..6), KHÔNG dùng index % 7.
      - Phân biệt ngày khuyết với giá trị 0: không điền 0 cho ngày thiếu, chỉ tiến level+trend theo khoảng cách ngày thực.
    """
    m = int(season_len)
    n = len(series)
    if n < m:
        raise ValueError(f"Holt-Winters cần tối thiểu {m} điểm")

    # Nhánh SP-M02 căn chỉnh theo lịch ngày thực (chống lệch pha S18 khi khuyết ngày!)
    if dates is not None and target_date is not None and m == 7 and len(dates) == n and n >= 2 * m:
        ords_dows = [_parse_date_ord_dow(d) for d in dates]
        t_ord, t_dow = _parse_date_ord_dow(target_date)
        mul = seasonal == "mul" and all(x > 0 for x in series)
        init_level = st.fmean(series[:m])
        span_init = max(1, ords_dows[min(2 * m - 1, n - 1)][0] - ords_dows[0][0])
        trend = (st.fmean(series[m:2 * m]) - init_level) / max(span_init / 2.0, 1.0)
        # Khởi tạo thành phần mùa vụ theo đúng weekday 0..6 sau khi đã khử xu hướng ban đầu!
        ord0 = ords_dows[0][0]
        by_dow = {w: [] for w in range(7)}
        for i in range(min(2 * m, n)):
            o_i, w_i = ords_dows[i]
            base_i = init_level + trend * (o_i - ord0)
            by_dow[w_i].append((series[i] / max(base_i, 1e-9)) if mul else (series[i] - base_i))
        seasonals = [
            st.median(by_dow[w]) if by_dow[w] else (1.0 if mul else 0.0)
            for w in range(7)
        ]
        if not mul:
            mean_s = st.fmean(seasonals)
            seasonals = [s - mean_s for s in seasonals]
        level = init_level + trend * (ords_dows[m - 1][0] - ord0)
        prev_ord = ords_dows[m - 1][0]
        residuals = []
        for idx in range(m, n):
            cur_ord, cur_dow = ords_dows[idx]
            gap = max(1, cur_ord - prev_ord)
            # Tiến trạng thái qua ngày khuyết mà KHÔNG gán missing=0
            pred_base = level + trend * gap
            pred = pred_base * seasonals[cur_dow] if mul else (pred_base + seasonals[cur_dow])
            y = series[idx]
            if idx >= 2 * m:
                residuals.append(y - pred)
            prev_level = level
            if mul:
                denom = seasonals[cur_dow] if abs(seasonals[cur_dow]) > 1e-12 else 1.0
                level = alpha * (y / denom) + (1.0 - alpha) * pred_base
                trend = beta * ((level - prev_level) / gap) + (1.0 - beta) * trend
                seasonals[cur_dow] = gamma * (y / max(level, 1e-12)) + (1.0 - gamma) * seasonals[cur_dow]
            else:
                level = alpha * (y - seasonals[cur_dow]) + (1.0 - alpha) * pred_base
                trend = beta * ((level - prev_level) / gap) + (1.0 - beta) * trend
                seasonals[cur_dow] = gamma * (y - level) + (1.0 - gamma) * seasonals[cur_dow]
            prev_ord = cur_ord

        gap_next = max(1, t_ord - prev_ord)
        forecast = (level + trend * gap_next) * seasonals[t_dow] if mul else (level + trend * gap_next + seasonals[t_dow])
        if len(residuals) < 3:
            residuals = [series[i] - (init_level + trend * (ords_dows[i][0] - ord0) + (0.0 if mul else seasonals[ords_dows[i][1]])) for i in range(n)]
        med_r = st.median(residuals)
        sigma = robust_sigma(residuals, med_r)
        if len(residuals) >= 4:
            # Bảo vệ khỏi MAD quá hẹp khi chuỗi có xu hướng + mùa vụ lớn
            trimmed = sorted(abs(r - med_r) for r in residuals)
            trim_hi = trimmed[: max(3, int(len(trimmed) * 0.90))]
            sigma = max(sigma, 1.2533 * st.fmean(trim_hi))
        if len(residuals) < 12:
            sigma *= 1.15
        if abs(forecast) > 0:
            sigma = max(sigma, abs(forecast) * 0.025)
        z = (0.0 if value == forecast else math.inf) if sigma == 0 else (value - forecast) / sigma
        status = "FAIL" if abs(z) > k_fail else "WARN" if abs(z) > k_warn else "PASS"
        return status, forecast, sigma, forecast - k_fail * sigma, forecast + k_fail * sigma, z
    if n < 2 * m:
        # Short-window fallback (season_len <= n < 2*season_len): hồi quy tuyến tính + MAD phần dư
        xs = list(range(n))
        reg = st.linear_regression(xs, series)
        forecast = reg.slope * n + reg.intercept
        residuals = [series[t] - (reg.slope * t + reg.intercept) for t in xs]
        med_r = st.median(residuals)
        sigma = robust_sigma(residuals, med_r) * (1.20 if n < 10 else 1.10)
        if abs(forecast) > 0:
            sigma = max(sigma, abs(forecast) * 0.015)
        z = (0.0 if value == forecast else math.inf) if sigma == 0 else (value - forecast) / sigma
        status = "FAIL" if abs(z) > k_fail else "WARN" if abs(z) > k_warn else "PASS"
        return status, forecast, sigma, forecast - k_fail * sigma, forecast + k_fail * sigma, z
    mul = seasonal == "mul" and all(x > 0 for x in series)
    level = st.fmean(series[:m])
    trend = (st.fmean(series[m:2 * m]) - level) / m
    if mul:
        seasonals = [series[i] / level for i in range(m)]
    else:
        seasonals = [series[i] - level for i in range(m)]

    residuals = []
    for t in range(m, len(series)):
        s_idx = t % m
        pred = (level + trend) * seasonals[s_idx] if mul else (level + trend + seasonals[s_idx])
        y = series[t]
        if t >= 2 * m:
            residuals.append(y - pred)
        prev_level = level
        if mul:
            denom = seasonals[s_idx] if abs(seasonals[s_idx]) > 1e-12 else 1.0
            level = alpha * (y / denom) + (1.0 - alpha) * (level + trend)
            trend = beta * (level - prev_level) + (1.0 - beta) * trend
            seasonals[s_idx] = gamma * (y / max(level, 1e-12)) + (1.0 - gamma) * seasonals[s_idx]
        else:
            level = alpha * (y - seasonals[s_idx]) + (1.0 - alpha) * (level + trend)
            trend = beta * (level - prev_level) + (1.0 - beta) * trend
            seasonals[s_idx] = gamma * (y - level) + (1.0 - gamma) * seasonals[s_idx]

    next_s = seasonals[len(series) % m]
    forecast = (level + trend) * next_s if mul else (level + trend + next_s)
    if len(residuals) < 3:
        # Dự phòng khi chuỗi đúng bằng 2*m điểm
        residuals = [series[t] - ((level + trend * (t - len(series) + 1)) * seasonals[t % m] if mul
                                  else (level + trend * (t - len(series) + 1) + seasonals[t % m]))
                     for t in range(len(series))]
    med_r = st.median(residuals)
    sigma = robust_sigma(residuals, med_r)
    z = (0.0 if value == forecast else math.inf) if sigma == 0 else (value - forecast) / sigma
    status = "FAIL" if abs(z) > k_fail else "WARN" if abs(z) > k_warn else "PASS"
    return status, forecast, sigma, forecast - k_fail * sigma, forecast + k_fail * sigma, z


def _stl_point_forecast(series, m, ords=None, dows=None, target_ord=None, target_dow=None):
    """Tách xu hướng + mùa vụ STL nội bộ; hỗ trợ căn theo lịch ngày (ords/dows) khi có."""
    n = len(series)
    half = m // 2
    trend = [0.0] * n
    for t in range(n):
        lo_i = max(0, t - half)
        hi_i = min(n, t + half + 1)
        trend[t] = st.fmean(series[lo_i:hi_i])

    use_cal = (ords is not None and dows is not None and target_ord is not None and target_dow is not None and m == 7)
    seasonal = [0.0] * m
    for _ in range(2):
        detrended = [series[t] - trend[t] for t in range(n)]
        if use_cal:
            raw_s = []
            for pos in range(7):
                pts_pos = [detrended[t] for t in range(n) if dows[t] == pos]
                raw_s.append(st.median(pts_pos) if pts_pos else 0.0)
        else:
            raw_s = [st.median(detrended[t] for t in range(pos, n, m)) for pos in range(m)]
        mean_s = st.fmean(raw_s)
        seasonal = [s - mean_s for s in raw_s]
        deseason = [series[t] - seasonal[dows[t] if use_cal else (t % m)] for t in range(n)]
        w = min(n, 2 * m)
        for t in range(n):
            lo_i = max(0, t - w // 2)
            hi_i = min(n, lo_i + w)
            lo_i = max(0, hi_i - w)
            xs = [ords[i] for i in range(lo_i, hi_i)] if use_cal else list(range(lo_i, hi_i))
            ys = deseason[lo_i:hi_i]
            lr = st.linear_regression(xs, ys)
            trend[t] = lr.slope * (ords[t] if use_cal else t) + lr.intercept

    residuals = [series[t] - trend[t] - seasonal[dows[t] if use_cal else (t % m)] for t in range(n)]
    tail_n = min(n, 4 * m)
    tail_idx = list(range(n - tail_n, n))
    tail_x = [ords[t] for t in tail_idx] if use_cal else tail_idx
    tail_y = [series[t] - seasonal[dows[t] if use_cal else (t % m)] for t in tail_idx]
    lr_tail = st.linear_regression(tail_x, tail_y)
    next_x = target_ord if use_cal else n
    next_s = seasonal[target_dow] if use_cal else seasonal[n % m]
    forecast = (lr_tail.slope * next_x + lr_tail.intercept) + next_s
    return forecast, residuals


def stl_band(series, value, k_fail, k_warn, season_len=7, dates=None, target_date=None, oos_sigma=False):
    """Tách xu hướng + mùa vụ kiểu STL. Hỗ trợ căn lịch ngày & ước lượng σ walk-forward OOS (SP-M02)."""
    m = int(season_len)
    n = len(series)
    if n < 2 * m:
        raise ValueError(f"STL cần tối thiểu {2 * m} điểm")

    use_cal = (dates is not None and target_date is not None and m == 7 and len(dates) == n)
    if use_cal:
        od = [_parse_date_ord_dow(d) for d in dates]
        ords = [x[0] for x in od]
        dows = [x[1] for x in od]
        t_ord, t_dow = _parse_date_ord_dow(target_date)
    else:
        ords = dows = t_ord = t_dow = None

    forecast, in_residuals = _stl_point_forecast(series, m, ords=ords, dows=dows, target_ord=t_ord, target_dow=t_dow)

    if oos_sigma and n >= 2 * m + 4:
        # SP-M02 Agent 4: Ước lượng σ từ phần dư dự báo 1 bước walk-forward ngoài mẫu (chống FP S20!)
        oos_start = max(2 * m, n - 21)
        oos_res = []
        for k in range(oos_start, n):
            sub_s = series[:k]
            if use_cal:
                fk, _ = _stl_point_forecast(sub_s, m, ords=ords[:k], dows=dows[:k], target_ord=ords[k], target_dow=dows[k])
            else:
                fk, _ = _stl_point_forecast(sub_s, m)
            oos_res.append(series[k] - fk)
        med_oos = st.median(oos_res)
        sigma = robust_sigma(oos_res, med_oos)
        if len(oos_res) >= 4:
            # Ước lượng lệch chuẩn cắt tỉa 90% cho sai số dự báo 1 bước OOS (tránh MAD hẹp trên mẫu nhỏ)
            trimmed_oos = sorted(abs(r - med_oos) for r in oos_res)
            sigma = max(sigma, 1.2533 * st.fmean(trimmed_oos[: max(3, int(len(trimmed_oos) * 0.90))]))
        sigma *= (1.0 + 1.5 / max(len(oos_res), 4))
        in_sigma = robust_sigma(in_residuals, st.median(in_residuals))
        sigma = max(sigma, in_sigma * 1.20)
        if abs(forecast) > 0:
            sigma = max(sigma, abs(forecast) * 0.03)
    else:
        sigma = robust_sigma(in_residuals, st.median(in_residuals))

    z = (0.0 if value == forecast else math.inf) if sigma == 0 else (value - forecast) / sigma
    status = "FAIL" if abs(z) > k_fail else "WARN" if abs(z) > k_warn else "PASS"
    return status, forecast, sigma, forecast - k_fail * sigma, forecast + k_fail * sigma, z
