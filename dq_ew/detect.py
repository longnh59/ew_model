"""7 phương pháp phát hiện. Hàm thuần: không I/O, không đọc cấu hình."""
import math
import statistics as st
from datetime import datetime, timedelta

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


def cusum(residuals, sigma, k=0.5, h=5.0, clip=3.0):
    """CUSUM hai phía trên phần dư chuẩn hóa, mỗi giá trị chặn ở ±clip. Trả (score, vượt h?)."""
    if sigma <= 0:
        return 0.0, False
    sp = sn = 0.0
    for r in residuals:
        z = max(-clip, min(clip, r / sigma))
        sp = max(0.0, sp + z - k)
        sn = max(0.0, sn - z - k)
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


def holt_winters_band(series, value, k_fail, k_warn, season_len=7, alpha=0.3, beta=0.1, gamma=0.2, seasonal="add"):
    """Holt-Winters (san mũ ba bậc: mức + xu hướng + mùa vụ), có fallback xu hướng tuyến tính khi 7..13 điểm."""
    m = int(season_len)
    n = len(series)
    if n < m:
        raise ValueError(f"Holt-Winters cần tối thiểu {m} điểm")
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


def stl_band(series, value, k_fail, k_warn, season_len=7):
    """Tách xu hướng + mùa vụ kiểu STL (bền vững bằng trung vị) và trả dải dự báo (status, forecast, sigma, lo, hi, z)."""
    m = int(season_len)
    n = len(series)
    if n < 2 * m:
        raise ValueError(f"STL cần tối thiểu {2 * m} điểm")

    # Bước 1: ước lượng xu hướng ban đầu bằng trung bình trượt tâm có độ rộng m
    half = m // 2
    trend = [0.0] * n
    for t in range(n):
        lo_i = max(0, t - half)
        hi_i = min(n, t + half + 1)
        trend[t] = st.fmean(series[lo_i:hi_i])

    # Bước 2: 2 vòng lặp tách mùa vụ (trung vị theo vị trí mùa vụ) + hồi quy xu hướng cục bộ
    seasonal = [0.0] * m
    for _ in range(2):
        detrended = [series[t] - trend[t] for t in range(n)]
        raw_s = [st.median(detrended[t] for t in range(pos, n, m)) for pos in range(m)]
        mean_s = st.fmean(raw_s)
        seasonal = [s - mean_s for s in raw_s]
        deseason = [series[t] - seasonal[t % m] for t in range(n)]
        # Làm mượt xu hướng bằng hồi quy tuyến tính cục bộ trên cửa sổ 2*m
        w = min(n, 2 * m)
        for t in range(n):
            lo_i = max(0, t - w // 2)
            hi_i = min(n, lo_i + w)
            lo_i = max(0, hi_i - w)
            xs = list(range(lo_i, hi_i))
            ys = deseason[lo_i:hi_i]
            lr = st.linear_regression(xs, ys)
            trend[t] = lr.slope * t + lr.intercept

    residuals = [series[t] - trend[t] - seasonal[t % m] for t in range(n)]
    # Ngoại suy xu hướng 1 bước từ cửa sổ cuối cùng (tối đa 4*m điểm đã khử mùa vụ)
    tail_n = min(n, 4 * m)
    tail_x = list(range(n - tail_n, n))
    tail_y = [series[t] - seasonal[t % m] for t in tail_x]
    lr_tail = st.linear_regression(tail_x, tail_y)
    next_trend = lr_tail.slope * n + lr_tail.intercept
    forecast = next_trend + seasonal[n % m]
    sigma = robust_sigma(residuals, st.median(residuals))
    z = (0.0 if value == forecast else math.inf) if sigma == 0 else (value - forecast) / sigma
    status = "FAIL" if abs(z) > k_fail else "WARN" if abs(z) > k_warn else "PASS"
    return status, forecast, sigma, forecast - k_fail * sigma, forecast + k_fail * sigma, z
