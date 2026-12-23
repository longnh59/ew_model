"""Lớp học máy (tầng 2) cho engine cảnh báo sớm chất lượng dữ liệu.

Thuần Python (không phụ thuộc thư viện ngoài), bám sát 4 thành phần trong tài liệu (mục 8):
1. AlertClassifier: ước lượng xác suất cảnh báo là sự cố thật từ lý do đóng; hạ mức ưu tiên
   cảnh báo xác suất thấp về bản tin hằng ngày (KHÔNG bao giờ áp dụng cho P1).
2. MultivariateDetector: phát hiện bất thường đa chiều (Mahalanobis có co cụm hiệp phương sai)
   trên vector độ lệch z của các metric cùng bảng Tier 1, ngay cả khi từng metric còn trong dải.
3. CrossSeriesForecaster: dự báo chung nhiều chuỗi (cold-start) cho chuỗi mới có lịch sử ngắn
   (< min_points) bằng cách gộp phần dư tương đối và hệ số mùa vụ từ các chuỗi tương tự.
4. MLEtaPredictor: hồi quy Ridge dự báo giờ xong batch; chỉ bật thay công thức tuyến tính
   khi sai số MAE trên lịch sử nhỏ hơn công thức tuyến tính.
"""
import math
import statistics as st
from datetime import timedelta


# ---------- Đại số tuyến tính thuần Python ----------
def _solve_linear(A, b):
    """Giải hệ A x = b bằng khử Gauss có chọn trụ từng phần."""
    n = len(b)
    M = [list(map(float, A[i])) + [float(b[i])] for i in range(n)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        if abs(M[piv][col]) < 1e-12:
            raise ValueError("Ma trận suy biến")
        M[col], M[piv] = M[piv], M[col]
        div = M[col][col]
        for j in range(col, n + 1):
            M[col][j] /= div
        for r in range(n):
            if r != col:
                f = M[r][col]
                for j in range(col, n + 1):
                    M[r][j] -= f * M[col][j]
    return [M[i][n] for i in range(n)]


def _invert_matrix(A):
    """Nghịch đảo ma trận vuông n×n bằng Gauss-Jordan."""
    n = len(A)
    M = [list(map(float, A[i])) + [1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        if abs(M[piv][col]) < 1e-12:
            raise ValueError("Ma trận không khả nghịch")
        M[col], M[piv] = M[piv], M[col]
        div = M[col][col]
        for j in range(2 * n):
            M[col][j] /= div
        for r in range(n):
            if r != col:
                f = M[r][col]
                for j in range(2 * n):
                    M[r][j] -= f * M[col][j]
    return [row[n:] for row in M]


def _chi2_crit(df, z_alpha=2.576):
    """Xấp xỉ Wilson-Hilferty cho phân vị χ²(df, 1-α). z_alpha=2.576 (~0.005), 3.090 (~0.001)."""
    if df <= 0:
        return math.inf
    t = 1.0 - 2.0 / (9.0 * df) + z_alpha * math.sqrt(2.0 / (9.0 * df))
    return df * (max(0.0, t) ** 3)


def _sigmoid(x):
    if x >= 0:
        e = math.exp(-min(x, 50.0))
        return 1.0 / (1.0 + e)
    e = math.exp(max(x, -50.0))
    return e / (1.0 + e)


# ---------- 1. Phân loại cảnh báo (AlertClassifier) ----------
class AlertClassifier:
    """Hồi quy logistic có điều chuẩn L2 học từ lý do đóng sự cố (đã sửa vs báo động giả)."""

    def __init__(self, min_samples=10, l2=0.5, lr=0.1, epochs=250):
        self.min_samples = min_samples
        self.l2 = l2
        self.lr = lr
        self.epochs = epochs
        self.weights = None
        self.active = False
        self.metrics = {}

    @staticmethod
    def featurize(monitor_fp_rate, abs_z, is_fail, is_weekend, same_table_alerts, severity_idx):
        return [
            1.0,
            float(monitor_fp_rate),
            min(float(abs_z or 0.0), 10.0) / 10.0,
            1.0 if is_fail else 0.0,
            1.0 if is_weekend else 0.0,
            min(float(same_table_alerts or 1), 5.0) / 5.0,
            float(severity_idx) / 3.0,
        ]

    def fit(self, X, y):
        """Huấn luyện từ danh sách feature X và nhãn y (1=sự cố thật, 0=báo động giả)."""
        n = len(X)
        if n < self.min_samples or len(set(y)) < 2:
            self.active = False
            self.metrics = {"n": n, "active": False, "reason": "chưa đủ mẫu hoặc thiếu 2 lớp"}
            return self
        d = len(X[0])
        w = [0.0] * d
        for _ in range(self.epochs):
            grad = [0.0] * d
            for xi, yi in zip(X, y):
                p = _sigmoid(sum(wj * xij for wj, xij in zip(w, xi)))
                err = p - yi
                for j in range(d):
                    grad[j] += err * xi[j]
            for j in range(d):
                reg = 0.0 if j == 0 else self.l2 * w[j]
                w[j] -= self.lr * (grad[j] / n + reg / n)

        # Đánh giá Brier score so với baseline dự đoán xác suất tiên nghiệm
        prior = sum(y) / n
        brier_base = sum((prior - yi) ** 2 for yi in y) / n
        brier_ml = sum((_sigmoid(sum(wj * xij for wj, xij in zip(w, xi))) - yi) ** 2 for xi, yi in zip(X, y)) / n
        self.weights = w
        self.active = brier_ml < brier_base * 0.95
        self.metrics = {
            "n": n, "brier_base": round(brier_base, 4), "brier_ml": round(brier_ml, 4),
            "active": self.active,
        }
        return self

    def predict_proba(self, x):
        if not self.active or self.weights is None:
            return None
        return _sigmoid(sum(wj * xj for wj, xj in zip(self.weights, x)))

    def should_demote(self, priority, prob, threshold=0.35):
        """Không bao giờ hạ mức ưu tiên P1 (quy định cứng trong tài liệu)."""
        if priority == "P1" or prob is None or not self.active:
            return False
        return prob < threshold


# ---------- 2. Bất thường nhiều chiều (MultivariateDetector) ----------
class MultivariateDetector:
    """Phát hiện tổ hợp z-score bất thường trên cùng bảng Tier 1 bằng khoảng cách Mahalanobis co cụm."""

    def __init__(self, min_history=14, shrinkage=0.25):
        self.min_history = min_history
        self.shrinkage = shrinkage

    def evaluate(self, hist_vectors, curr_vector):
        """hist_vectors: list[dict[monitor_id, z]], curr_vector: dict[monitor_id, z]."""
        cols = sorted(k for k in curr_vector if curr_vector[k] is not None and not math.isinf(curr_vector[k]))
        if len(cols) < 2:
            return {"status": "SKIP", "reason": "ít hơn 2 metric"}
        # Giữ các kỳ lịch sử có đủ giá trị cho tập cột chung (ít nhất 2 cột)
        valid_cols = [c for c in cols if sum(1 for h in hist_vectors if c in h and h[c] is not None) >= self.min_history]
        if len(valid_cols) < 2:
            return {"status": "SKIP", "reason": "chưa đủ lịch sử chung"}
        rows = [[float(h[c]) for c in valid_cols] for h in hist_vectors
                if all(c in h and h[c] is not None and not math.isinf(h[c]) for c in valid_cols)]
        if len(rows) < self.min_history:
            return {"status": "SKIP", "reason": f"chỉ có {len(rows)} kỳ đủ tất cả metric"}

        d = len(valid_cols)
        n = len(rows)
        mu = [sum(r[j] for r in rows) / n for j in range(d)]
        cov = [[0.0] * d for _ in range(d)]
        for r in rows:
            diff = [r[j] - mu[j] for j in range(d)]
            for i in range(d):
                for j in range(d):
                    cov[i][j] += diff[i] * diff[j]
        for i in range(d):
            for j in range(d):
                cov[i][j] /= max(n - 1, 1)
        # Co cụm về ma trận đường chéo để ổn định trên mẫu vừa và nhỏ
        sh = self.shrinkage
        reg_cov = [
            [(1.0 - sh) * cov[i][j] + (sh * max(cov[i][i], 1.0) if i == j else 0.0) for j in range(d)]
            for i in range(d)
        ]
        for i in range(d):
            reg_cov[i][i] = max(reg_cov[i][i], 1e-3)

        inv = _invert_matrix(reg_cov)
        xc = [float(curr_vector[c]) - mu[j] for j, c in enumerate(valid_cols)]
        # D^2 = xc^T inv xc
        tmp = [sum(inv[i][j] * xc[j] for j in range(d)) for i in range(d)]
        d2 = sum(xc[i] * tmp[i] for i in range(d))
        warn_th = _chi2_crit(d, 2.576)
        fail_th = _chi2_crit(d, 3.291)
        status = "FAIL" if d2 > fail_th else "WARN" if d2 > warn_th else "PASS"
        contrib = sorted(((valid_cols[i], round(abs(xc[i]), 2)) for i in range(d)), key=lambda x: -x[1])
        return {
            "status": status, "mahalanobis_sq": round(d2, 3), "warn_th": round(warn_th, 3),
            "fail_th": round(fail_th, 3), "df": d, "top_contributors": contrib[:3],
        }


# ---------- 3. Dự báo chung nhiều chuỗi (CrossSeriesForecaster) ----------
class CrossSeriesForecaster:
    """Tính dải dự báo cho chuỗi mới (cold-start < min_points) từ tập chuỗi tương tự (peers)."""

    def __init__(self, min_own=2, min_peer_residuals=10):
        self.min_own = min_own
        self.min_peer_residuals = min_peer_residuals

    def forecast_band(self, own_values, peer_series, value, k_fail, k_warn, target_season_ratio=1.0, min_rel_sigma=0.03):
        """own_values: các điểm gần nhất của chính chuỗi mới (>= min_own).
        peer_series: list[list[float]] các chuỗi tương tự cùng loại (ví dụ các tỉnh khác).
        Trả (status, m_est, sigma_est, lo, hi, z) hoặc None nếu không đủ dữ liệu.
        """
        # Loại bỏ khoảng 0-padding đầu chuỗi (trước lần xuất hiện dương đầu tiên), giữ nguyên số 0 ở cuối
        first_pos = next((i for i, v in enumerate(own_values) if v > 0), None)
        trimmed = own_values[first_pos:] if first_pos is not None else list(own_values)
        if len(trimmed) < self.min_own:
            return None
        own_med = st.median(trimmed)
        if own_med <= 0:
            return None
        rel_res = []
        for s in peer_series:
            s_first = next((i for i, v in enumerate(s) if v > 0), None)
            s_trim = s[s_first:] if s_first is not None else list(s)
            if len(s_trim) < 5:
                continue
            pm = st.median(s_trim)
            if pm > 0:
                rel_res.extend((x - pm) / pm for x in s_trim)
        if len(rel_res) < self.min_peer_residuals:
            return None
        med_r = st.median(rel_res)
        mad = st.median(abs(r - med_r) for r in rel_res)
        rel_sigma = 1.4826 * mad if mad > 0 else 1.2533 * st.fmean(abs(r - med_r) for r in rel_res)
        rel_sigma = max(rel_sigma, min_rel_sigma)
        m_est = own_med * target_season_ratio
        sigma_est = max(rel_sigma * abs(m_est), 1e-9)
        z = (value - m_est) / sigma_est
        status = "FAIL" if abs(z) > k_fail else "WARN" if abs(z) > k_warn else "PASS"
        return status, m_est, sigma_est, m_est - k_fail * sigma_est, m_est + k_fail * sigma_est, z


# ---------- 4. Dự báo giờ xong bằng học máy (MLEtaPredictor) ----------
class MLEtaPredictor:
    """Hồi quy Ridge dự báo số phút còn lại của batch; chỉ kích hoạt khi MAE < công thức tuyến tính."""

    def __init__(self, min_batches=10, ridge=1.0):
        self.min_batches = min_batches
        self.ridge = ridge
        self.weights = None
        self.active = False
        self.ml_mae = None
        self.linear_mae = None

    @staticmethod
    def _features(elapsed_min, progress_pct, remaining_rows, rate_per_s, is_weekend):
        rem_m = float(remaining_rows) / 1e6
        inv_rate = 1000.0 / max(float(rate_per_s), 1.0)
        lin_min = (float(remaining_rows) / max(float(rate_per_s), 1.0)) / 60.0
        return [1.0, float(elapsed_min) / 60.0, float(progress_pct), rem_m / 100.0, inv_rate, lin_min / 60.0, 1.0 if is_weekend else 0.0]

    def fit(self, samples):
        """samples: list[dict] với elapsed_min, progress_pct, remaining_rows, rate_per_s,
        is_weekend, actual_remaining_min, batch_id.
        """
        batches = {s["batch_id"] for s in samples}
        if len(batches) < self.min_batches or len(samples) < self.min_batches * 2:
            self.active = False
            return self
        X = [self._features(s["elapsed_min"], s["progress_pct"], s["remaining_rows"],
                            s["rate_per_s"], s["is_weekend"]) for s in samples]
        y = [float(s["actual_remaining_min"]) for s in samples]
        d = len(X[0])
        XtX = [[sum(X[i][r] * X[i][c] for i in range(len(X))) + (self.ridge if r == c and r > 0 else 0.0)
                for c in range(d)] for r in range(d)]
        Xty = [sum(X[i][r] * y[i] for i in range(len(X))) for r in range(d)]
        self.weights = _solve_linear(XtX, Xty)

        # So sánh MAE với công thức tuyến tính trên cùng tập mẫu
        ml_errs, lin_errs = [], []
        for xi, s in zip(X, samples):
            pred = max(0.0, sum(wj * xj for wj, xj in zip(self.weights, xi)))
            lin = (float(s["remaining_rows"]) / max(float(s["rate_per_s"]), 1.0)) / 60.0
            ml_errs.append(abs(pred - s["actual_remaining_min"]))
            lin_errs.append(abs(lin - s["actual_remaining_min"]))
        self.ml_mae = st.fmean(ml_errs)
        self.linear_mae = st.fmean(lin_errs)
        self.active = self.ml_mae < self.linear_mae
        return self

    def predict_eta(self, now, elapsed_min, expected_total, loaded, rate_per_s, is_weekend):
        if not self.active or self.weights is None:
            return None
        rem = max(0.0, float(expected_total) - float(loaded))
        if rem <= 0:
            return now
        x = self._features(elapsed_min, float(loaded) / max(float(expected_total), 1.0), rem, rate_per_s, is_weekend)
        rem_min = max(0.0, sum(wj * xj for wj, xj in zip(self.weights, x)))
        return now + timedelta(minutes=rem_min)
