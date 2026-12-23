"""SP-09 Phase 2 & 6: Bộ tiêm lỗi (Fault Injector) và Lớp tách sạch đầu vào chống rò rỉ nhãn (Zero Data Leakage).

Nguyên tắc bắt buộc:
1. Tách tuyệt đối giữa `ground_truth` (chỉ evaluator được đọc) và `observation_packet` (đầu vào detector/engine).
2. `strip_ground_truth_for_detector` kiểm tra nghiêm ngặt và loại bỏ mọi khóa đáp án (ground_truth, is_anomaly,
   fault_family, onset_time, expected_priority, scenario_id, mandatory_tag) trước khi đưa vào detector.
3. Mọi lịch sử truyền cho detector chỉ gồm các điểm quan sát <= t (strictly causal, không rò rỉ tương lai).
"""
from __future__ import annotations

from copy import deepcopy
import math
import random
from typing import Any

from .scenarios import ScenarioSpec
from .topology import ASSETS_BY_FQN, CHANNELS, PROVINCES

FORBIDDEN_DETECTOR_KEYS = frozenset({
    "ground_truth",
    "is_anomaly",
    "anomaly_type",
    "fault_family",
    "onset_time",
    "onset_day_idx",
    "recovery_time",
    "recovery_day_idx",
    "expected_priority",
    "expected_detection_window",
    "mandatory_tag",
    "injection_params",
    "scenario_id",
    "root_cause_asset",
    "downstream_impacted_assets",
    "semantic_unobservable",
})


def assert_no_label_leakage(obj: Any, path: str = "obs") -> None:
    """Kiểm định đệ quy bảo đảm KHÔNG có bất kỳ khóa ground-truth nào lọt vào đầu vào detector."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k) in FORBIDDEN_DETECTOR_KEYS:
                raise AssertionError(f"DATA LEAKAGE DETECTED: khóa cấm '{k}' xuất hiện tại '{path}.{k}'")
            assert_no_label_leakage(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, item in enumerate(obj):
            assert_no_label_leakage(item, f"{path}[{i}]")


def _generate_batch_checkpoints(
    total_rows: float,
    deadline_min: float,
    profile: str,
    seed: int,
    reported_expected: float | None = None,
) -> dict[str, Any]:
    """Sinh chuỗi checkpoint quan sát được (từ phút 30 đến 210 mỗi 15 phút) cho batch 126 triệu dòng.

    Không truyền tên profile vào đầu vào detector — chỉ truyền các checkpoint (elapsed_min, loaded, rate_per_s)!
    """
    rng = random.Random(seed)
    exp_total = float(reported_expected if reported_expected is not None else total_rows)
    base_rate = total_rows / (205.0 * 60.0)  # ~10,244 dòng/giây nếu hoàn thành 205 phút

    checkpoints: list[dict[str, Any]] = []
    loaded = 0.0
    prev_t = 0.0
    actual_finish_min = None

    for step_min in range(15, 360, 15):
        dt_s = (step_min - prev_t) * 60.0
        noise = 1.0 + rng.gauss(0.0, 0.03)
        if profile == "linear_late":
            rate = base_rate * 0.72 * noise  # Xong ~285 phút (> 240 phút SLA)
        elif profile == "slow_tail_late":
            factor = 1.08 if step_min <= 90 else (0.62 if step_min <= 150 else 0.44)
            rate = base_rate * factor * noise
        elif profile == "mid_stall_late":
            factor = 1.05 if step_min <= 75 else (0.04 if step_min <= 150 else 0.78)
            rate = base_rate * factor * noise
        elif profile == "slow_start_recover":
            factor = 0.68 if step_min <= 60 else (1.18 if step_min <= 135 else 1.28)
            rate = base_rate * factor * noise
        else:  # linear_ontime
            rate = base_rate * 1.02 * noise

        rate = max(10.0, rate)
        inc = rate * dt_s
        if loaded + inc >= total_rows:
            rem_s = max(0.0, (total_rows - loaded) / rate)
            actual_finish_min = round(prev_t + rem_s / 60.0, 2)
            loaded = total_rows
            checkpoints.append({
                "elapsed_min": float(step_min),
                "loaded": round(loaded, 1),
                "expected_total": round(exp_total, 1),
                "rate_per_s": round(rate, 2),
                "completed": True,
            })
            break
        loaded += inc
        checkpoints.append({
            "elapsed_min": float(step_min),
            "loaded": round(loaded, 1),
            "expected_total": round(exp_total, 1),
            "rate_per_s": round(rate, 2),
            "completed": False,
        })
        prev_t = float(step_min)

    if actual_finish_min is None:
        actual_finish_min = 360.0

    # Chỉ trả về các checkpoint quan sát được trước deadline cho detector (evaluation giữ actual_finish_min riêng)
    observable_cps = [cp for cp in checkpoints if cp["elapsed_min"] <= min(deadline_min - 15.0, 210.0)]
    return {
        "observable": {
            "deadline_min": float(deadline_min),
            "expected_total": round(exp_total, 1),
            "checkpoints": observable_cps,
        },
        "eval_truth": {
            "actual_finish_min": actual_finish_min,
            "breached_sla": actual_finish_min > deadline_min,
            "total_rows_actual": float(total_rows),
        },
    }


def _schema_snapshots_for_change(change_type: str) -> tuple[dict[str, Any], dict[str, Any], str]:
    base = {
        "tx_id": {"type": "BIGINT", "nullable": False},
        "customer_id": {"type": "VARCHAR(36)", "nullable": False},
        "amount": {"type": "DECIMAL(18,2)", "nullable": False},
        "counterparty_bank_code": {"type": "VARCHAR(16)", "nullable": False},
        "phone_number": {"type": "VARCHAR(20)", "nullable": True},
    }
    curr = deepcopy(base)
    metric = "schema_snapshot"
    if change_type == "drop_column":
        curr.pop("counterparty_bank_code")
    elif change_type == "type_narrowing":
        curr["amount"] = {"type": "DECIMAL(12,2)", "nullable": False}
    elif change_type == "rename_column":
        curr.pop("phone_number")
        curr["mobile_no"] = {"type": "VARCHAR(20)", "nullable": True}
    elif change_type == "add_required":
        curr["audit_batch_ref"] = {"type": "VARCHAR(64)", "nullable": False, "required": True}
    elif change_type == "add_nullable_benign":
        curr["ext_note_optional"] = {"type": "VARCHAR(255)", "nullable": True}
    elif change_type == "grant_changed":
        metric = "grant_snapshot"
        base = {"role_analytics": "SELECT", "role_etl": "SELECT,INSERT"}
        curr = {"role_analytics": "SELECT,DELETE", "role_etl": "SELECT,INSERT", "role_ext_guest": "SELECT"}
    return base, curr, metric


def inject_scenario_observation(
    baseline: dict[str, Any],
    scenario: ScenarioSpec,
    *,
    seed: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Tạo cặp `(detector_observation_packet, eval_context)` cho 1 kịch bản trên nền 365 ngày.

    - `detector_observation_packet`: THUẦN dữ liệu quan sát tính tới thời điểm đánh giá `t` (đã qua `assert_no_label_leakage`).
    - `eval_context`: chứa đáp án thực tế (actual_finish_min, recovery window, lineage ground truth) chỉ cho evaluator.
    """
    rng = random.Random(seed * 1009 + scenario.onset_day_idx * 31)
    fqn = scenario.primary_asset
    asset = ASSETS_BY_FQN[fqn]
    dates = baseline["dates"]
    t_onset = scenario.onset_day_idx
    p = scenario.injection_params
    s_raw = baseline["series"][fqn]

    # Lấy lịch sử strictly causal: chỉ tới t_onset - 1 (lịch sử sạch nền doanh nghiệp)
    hist_start = max(0, t_onset - 60)
    hist_dates = [dates[i] for i in range(hist_start, t_onset)]
    hist_rows_raw = [s_raw["row_count"][i] for i in range(hist_start, t_onset)]
    hist_null_raw = [s_raw["null_rate"][i] for i in range(hist_start, t_onset)]
    hist_dup_raw = [s_raw["dup_rate"][i] for i in range(hist_start, t_onset)]
    hist_fk_raw = [s_raw["fk_orphan_rate"][i] for i in range(hist_start, t_onset)]
    hist_delay_raw = [s_raw["freshness_delay_min"][i] for i in range(hist_start, t_onset)]
    hist_runtime_raw = [s_raw["pipeline_runtime_min"][i] for i in range(hist_start, t_onset)]
    hist_storage = [s_raw["storage_gb"][i] for i in range(hist_start, t_onset)]
    hist_rev_raw = [s_raw["revenue"][i] for i in range(hist_start, t_onset)]

    # Loại bỏ ngày MCAR khỏi cửa sổ huấn luyện (giữ nguyên cặp (date, value) để STL/HW căn lịch thực)
    def _clean_pairs(vals: list[float | None]) -> tuple[list[str], list[float]]:
        d_out, v_out = [], []
        for dd, vv in zip(hist_dates, vals):
            if vv is not None:
                d_out.append(dd)
                v_out.append(float(vv))
        return d_out, v_out

    # Giá trị nền tại ngày t_onset (nếu bị MCAR thì lấy giá trị gần nhất trước đó)
    def _base_at(vals: list[float | None], fallback: float) -> float:
        if vals[t_onset] is not None:
            return float(vals[t_onset])
        for k in range(t_onset - 1, -1, -1):
            if vals[k] is not None:
                return float(vals[k])
        return fallback

    cur_rows = _base_at(s_raw["row_count"], asset.base_rows)
    cur_rev = _base_at(s_raw["revenue"], asset.base_revenue)
    cur_null = _base_at(s_raw["null_rate"], 0.015)
    cur_dup = _base_at(s_raw["dup_rate"], 0.0004)
    cur_fk = _base_at(s_raw["fk_orphan_rate"], 0.0006)
    cur_delay = _base_at(s_raw["freshness_delay_min"], 12.0)
    cur_runtime = _base_at(s_raw["pipeline_runtime_min"], 32.0)
    cur_denom = int(max(100, cur_rows))

    # Các cấu trúc quan sát chuyên biệt cho các nhóm DQ
    d_rows, v_rows = _clean_pairs(hist_rows_raw)
    d_null, v_null = _clean_pairs(hist_null_raw)
    d_dup, v_dup = _clean_pairs(hist_dup_raw)
    d_fk, v_fk = _clean_pairs(hist_fk_raw)
    d_delay, v_delay = _clean_pairs(hist_delay_raw)
    d_run, v_run = _clean_pairs(hist_runtime_raw)

    # Điểm quan sát mặc định
    obs_date = dates[t_onset]
    eval_date_idx = t_onset
    obs_signal_kind = "numeric_series"
    extra_obs: dict[str, Any] = {}
    eval_extra: dict[str, Any] = {"detected_day_offset_base": 0}

    # --- Tiêm đặc trưng thực tế theo từng họ kịch bản (KHÔNG rò nhãn) ---
    if "drop_ratio" in p:
        cur_rows = round(cur_rows * float(p["drop_ratio"]), 1)
        cur_rev = round(cur_rev * float(p["drop_ratio"]), 2)
        obs_signal_kind = "volume"
        if p.get("partial_recovery_ratio") is not None:
            extra_obs["recovery_probe_values"] = {
                "partial": round(_base_at(s_raw["row_count"], asset.base_rows) * float(p["partial_recovery_ratio"]), 1),
                "full": round(_base_at(s_raw["row_count"], asset.base_rows) * (0.98 + rng.uniform(0.0, 0.04)), 1),
            }
    elif "null_rate_injected" in p and p["null_rate_injected"] is not None:
        cur_null = float(p["null_rate_injected"]) * (0.95 + rng.uniform(0.0, 0.10))
        obs_signal_kind = "null_rate"
        if p.get("cold_start_days"):
            k = int(p["cold_start_days"])
            d_null, v_null = d_null[-k:], v_null[-k:]
            # Cung cấp chuỗi peer cùng domain cho CrossSeriesForecaster (chỉ dữ liệu lịch sử <= t_onset-1)
            peers = []
            for pfqn, pspec in ASSETS_BY_FQN.items():
                if pspec.domain == asset.domain and pfqn != fqn:
                    _, pvals = _clean_pairs([baseline["series"][pfqn]["null_rate"][i] for i in range(hist_start, t_onset)])
                    if len(pvals) >= 14:
                        peers.append(pvals[-30:])
            extra_obs["peer_series"] = peers[:5]
    elif "null_drift_step" in p:
        # Tiêm drift chậm qua nhiều ngày (walk-forward: quan sát chuỗi drift đến ngày onset + drift_days)
        ddays = int(p["drift_days"])
        step = float(p["null_drift_step"])
        drift_seq = []
        for k in range(ddays):
            idx = min(len(dates) - 1, t_onset + k)
            base_n = _base_at(s_raw["null_rate"], 0.015)
            drift_seq.append((dates[idx], round(base_n + step * (k + 1) + rng.gauss(0.0, 0.0008), 6)))
        cur_null = drift_seq[-1][1]
        obs_date = drift_seq[-1][0]
        eval_date_idx = min(len(dates) - 1, t_onset + ddays - 1)
        obs_signal_kind = "null_drift"
        extra_obs["drift_window_points"] = drift_seq
    elif "dup_rate_injected" in p and p["dup_rate_injected"] is not None:
        cur_dup = float(p["dup_rate_injected"]) * (0.95 + rng.uniform(0.0, 0.10))
        obs_signal_kind = "duplicate"
    elif "fk_orphan_injected" in p and p["fk_orphan_injected"] is not None:
        cur_fk = float(p["fk_orphan_injected"]) * (0.95 + rng.uniform(0.0, 0.10))
        obs_signal_kind = "referential_integrity"
    elif "invalid_rate" in p:
        obs_signal_kind = "validity"
        extra_obs["invalid_rate"] = float(p["invalid_rate"]) * (0.95 + rng.uniform(0.0, 0.10))
        extra_obs["max_allowed_invalid_rate"] = 0.005
    elif "violation_rate" in p:
        obs_signal_kind = "consistency"
        extra_obs["violation_rate"] = float(p["violation_rate"]) * (0.95 + rng.uniform(0.0, 0.10))
        extra_obs["max_allowed_violation_rate"] = 0.002
    elif "psi_shift" in p:
        obs_signal_kind = "distribution_drift"
        ref_dist = dict(s_raw["channel_shares"][max(0, t_onset - 1)])
        shift = float(p["psi_shift"])
        ddays = int(p.get("drift_days", 1))
        # Tạo phân phối đích có PSI thực tế gần đúng với mức shift
        keys = list(ref_dist.keys())
        act_dist = dict(ref_dist)
        if shift > 0.12:
            # Dịch chuyển trọng số từ kênh lớn nhất sang 2 kênh cuối để tạo PSI thực sự đo được bằng detect.psi
            delta = min(0.32, 0.12 + 0.55 * shift)
            act_dist[keys[0]] = max(0.04, ref_dist[keys[0]] - delta)
            act_dist[keys[-1]] = ref_dist[keys[-1]] + delta * 0.65
            act_dist[keys[-2]] = ref_dist[keys[-2]] + delta * 0.35
        else:
            # Nhiễu nhỏ bình thường
            act_dist[keys[0]] = max(0.05, ref_dist[keys[0]] - shift * 0.12)
            act_dist[keys[1]] = ref_dist[keys[1]] + shift * 0.12
        # Chuẩn hóa về số đếm thực tế
        ref_counts = {k: max(1, int(round(v * 10000))) for k, v in ref_dist.items()}
        act_counts = {k: max(1, int(round(v * 10000))) for k, v in act_dist.items()}
        extra_obs["psi_expected_counts"] = ref_counts
        extra_obs["psi_actual_counts"] = act_counts
        extra_obs["drift_days_observed"] = ddays
    elif "schema_change" in p:
        obs_signal_kind = "schema"
        prev_s, curr_s, s_met = _schema_snapshots_for_change(str(p["schema_change"]))
        extra_obs["prev_schema"] = prev_s
        extra_obs["curr_schema"] = curr_s
        extra_obs["schema_metric"] = s_met
        extra_obs["allow_additive_nullable"] = True
        if p.get("dup_rate_injected"):
            cur_dup = float(p["dup_rate_injected"])
            extra_obs["also_dup_rate"] = cur_dup
    elif "rev_diff_pct" in p:
        obs_signal_kind = "reconciliation"
        src_val = max(1_000_000.0, cur_rev)
        diff_pct = float(p["rev_diff_pct"])
        tgt_val = round(src_val * (1.0 - diff_pct), 2)
        extra_obs["source_total"] = src_val
        extra_obs["target_total"] = tgt_val
        extra_obs["tolerance_pct"] = 0.0005  # 0.05%
        if not p.get("same_row_count", True):
            cur_rows = round(cur_rows * (1.0 + diff_pct), 1)
    elif "total_rows" in p:
        obs_signal_kind = "batch_eta"
        bdata = _generate_batch_checkpoints(
            total_rows=float(p["total_rows"]),
            deadline_min=float(p["deadline_min"]),
            profile=str(p["profile"]),
            seed=seed * 37 + scenario.onset_day_idx,
            reported_expected=p.get("reported_expected"),
        )
        extra_obs["batch"] = bdata["observable"]
        eval_extra["batch_eval"] = bdata["eval_truth"]
    elif "storage_accel" in p:
        obs_signal_kind = "storage_capacity"
        # Xây chuỗi storage 30 ngày với 10 ngày cuối tăng tốc mạnh hướng tới storage_limit_gb
        lim = asset.storage_limit_gb
        days_left_target = float(p["days_to_limit"])
        slope = (lim * 0.015) * float(p["storage_accel"])
        cur_stor = max(lim * 0.55, lim - slope * days_left_target)
        s_pts = []
        base_ord = t_onset
        for k in range(29, -1, -1):
            if k <= 10:
                val_s = cur_stor - slope * k + rng.gauss(0.0, slope * 0.04)
            else:
                val_s = (cur_stor - slope * 10) - (slope * 0.25) * (k - 10)
            s_pts.append((base_ord - k, round(max(10.0, val_s), 3)))
        extra_obs["storage_series"] = s_pts
        extra_obs["storage_limit_gb"] = lim
        eval_extra["true_days_left"] = days_left_target
    elif "missing_segment" in p or "missing_segments" in p:
        obs_signal_kind = "segment_coverage"
        kind = str(p.get("segment_kind", "province"))
        base_shares = dict(s_raw["province_shares"][t_onset] if kind == "province" else s_raw["channel_shares"][t_onset])
        seg_counts = {k: max(10, int(round(v * cur_rows))) for k, v in base_shares.items()}
        expected_segs = list(PROVINCES if kind == "province" else CHANNELS)
        miss_list = list(p.get("missing_segments") or ([p["missing_segment"]] if p.get("missing_segment") else []))
        lost_total = 0
        for ms in miss_list:
            if ms in seg_counts:
                drop_r = float(p.get("segment_drop_ratio", 0.0))
                old_c = seg_counts[ms]
                new_c = int(round(old_c * drop_r))
                lost_total += (old_c - new_c)
                if new_c == 0:
                    seg_counts.pop(ms)
                else:
                    seg_counts[ms] = new_c
        # Bù lại vào phân khúc lớn nhất để tổng số dòng toàn bảng nhìn hoàn toàn bình thường (Simpson's paradox!)
        if lost_total > 0 and seg_counts:
            top_k = max(seg_counts, key=lambda k: seg_counts[k])
            seg_counts[top_k] += lost_total
        extra_obs["expected_segments"] = expected_segs
        extra_obs["segment_counts"] = seg_counts
        extra_obs["hist_segment_shares"] = base_shares
    elif "mv_z_vec" in p:
        obs_signal_kind = "multivariate"
        # Sinh 28 ngày lịch sử vector z-score tương quan thuận (bình thường)
        hist_vecs = []
        for _ in range(28):
            common = rng.gauss(0.0, 0.75)
            hist_vecs.append({
                "m_rows": round(common + rng.gauss(0.0, 0.30), 3),
                "m_null": round(common * 0.4 + rng.gauss(0.0, 0.35), 3),
                "m_dup": round(common * 0.35 + rng.gauss(0.0, 0.35), 3),
                "m_delay": round(common * 0.5 + rng.gauss(0.0, 0.30), 3),
            })
        curr_vec = {k: round(float(v) + rng.gauss(0.0, 0.08), 3) for k, v in p["mv_z_vec"].items()}
        extra_obs["mv_hist_vectors"] = hist_vecs
        extra_obs["mv_curr_vector"] = curr_vec
    elif "fail_rate_drift" in p:
        obs_signal_kind = "cross_metric_cusum"
        extra_obs["failure_rate_series"] = [round(float(x) + rng.gauss(0.0, 0.0006), 6) for x in p["fail_rate_drift"]]
    elif "stale_lag_hours" in p:
        obs_signal_kind = "freshness_stale"
        extra_obs["watermark_lag_hours"] = float(p["stale_lag_hours"])
        extra_obs["max_watermark_lag_hours"] = 6.0
        extra_obs["watermark_regressed"] = bool(p["stale_lag_hours"] >= 24.0)
    elif "delay_min" in p:
        obs_signal_kind = "freshness_delay"
        cur_delay = float(p["delay_min"]) * (0.95 + rng.uniform(0.0, 0.10))
        extra_obs["is_backfill"] = bool(p.get("is_backfill", False))
        if p.get("partial_recovery_delay") is not None:
            extra_obs["recovery_probe_delay"] = {
                "partial": float(p["partial_recovery_delay"]),
                "full": round(11.5 + rng.uniform(0.0, 3.0), 2),
            }
    elif "job_status" in p or "runtime_drift_step" in p:
        obs_signal_kind = "pipeline"
        if "runtime_drift_step" in p:
            ddays = int(p["drift_days"])
            step = float(p["runtime_drift_step"])
            dseq = [(dates[min(len(dates) - 1, t_onset + k)], round(cur_runtime + step * (k + 1) + rng.gauss(0.0, 1.0), 2)) for k in range(ddays)]
            cur_runtime = dseq[-1][1]
            obs_date = dseq[-1][0]
            extra_obs["runtime_drift_points"] = dseq
            extra_obs["job_status"] = "SUCCESS"
        else:
            extra_obs["job_status"] = str(p.get("job_status", "SUCCESS"))
            if p.get("runtime_min") is not None:
                cur_runtime = float(p["runtime_min"])
            if p.get("retry_count") is not None:
                extra_obs["retry_count"] = int(p["retry_count"])
            if p.get("partitions_ok") is not None:
                extra_obs["partitions_ok"] = int(p["partitions_ok"])
                extra_obs["partitions_expected"] = int(p["partitions_expected"])
            if p.get("silent_null") is not None:
                cur_null = float(p["silent_null"])
                cur_rev = round(cur_rev * float(p.get("silent_rev_ratio", 0.72)), 2)
                extra_obs["source_total"] = round(cur_rev / max(float(p.get("silent_rev_ratio", 0.72)), 0.1), 2)
                extra_obs["target_total"] = cur_rev
                extra_obs["tolerance_pct"] = 0.005
    elif p.get("is_insufficient"):
        obs_signal_kind = "insufficient_data"
        cur_denom = int(p.get("sample_size", 0))
        if p.get("missing_obs"):
            cur_rows = None
            cur_null = None
    elif p.get("semantic_unobservable"):
        # Không có tín hiệu metric/rule bất thường (trung thực phản ánh giới hạn của hệ thống hiện tại!)
        obs_signal_kind = "volume"
    else:
        obs_signal_kind = "volume"

    # Mô phỏng quan sát trên các bảng toàn đồ thị (phục vụ RCA & downstream impact cho Full Engine!)
    # CHÚ Ý: chỉ ghi nhận trạng thái bất thường quan sát được ở các bảng thật sự bị ảnh hưởng bởi dữ liệu,
    # KHÔNG truyền ground_truth hay nhãn gốc!
    graph_observed_anomalies: dict[str, dict[str, Any]] = {}
    if p.get("cascade"):
        # Tạo độ lệch thực tế quan sát được ở gốc và suy giảm nhẹ qua từng tầng downstream
        graph_observed_anomalies[fqn] = {"z_score": 6.8, "observed_delta_pct": -0.50, "has_signal": True}
        for hop_idx, dfqn in enumerate(scenario.ground_truth.get("downstream_impacted_assets") or []):
            # Tầng gần bị ảnh hưởng rõ, tầng xa (hop >= 3) đôi khi mờ hơn (realistic imperfect propagation!)
            z_dn = max(2.2, 5.8 - 0.75 * hop_idx + rng.gauss(0.0, 0.35))
            graph_observed_anomalies[dfqn] = {"z_score": round(z_dn, 2), "observed_delta_pct": round(-0.42 + 0.05 * hop_idx, 3), "has_signal": z_dn >= 3.0}
    elif p.get("secondary_assets"):
        graph_observed_anomalies[fqn] = {"z_score": 6.4, "observed_delta_pct": -0.52, "has_signal": True}
        for sa in p["secondary_assets"]:
            graph_observed_anomalies[sa] = {"z_score": 5.9, "observed_delta_pct": -0.45, "has_signal": True}

    # Thông tin lịch công khai (không chứa nhãn lỗi — bất kỳ hệ thống thật nào đều biết hôm nay là ngày lễ hay EOM!)
    cal_meta = {
        "date": obs_date,
        "is_holiday": obs_date in baseline["holidays"],
        "is_business_event": (
            obs_date in baseline["business_events"]
            and asset.domain in baseline["business_events"][obs_date][2]
        ),
        "is_eom": int(obs_date[8:10]) >= 28 and (obs_date[5:7] in ("01", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12") and obs_date.endswith(("30", "31", "28"))),
        "is_weekend": (eval_date_idx % 7) in (2, 3),  # 2026-01-01 là Thứ 5 -> +2 là T7, +3 là CN
    }
    # Tính chính xác is_eom bằng date
    from datetime import date as _date, timedelta as _td
    _dobj = _date.fromisoformat(obs_date)
    cal_meta["is_eom"] = (_dobj + _td(days=1)).month != _dobj.month
    cal_meta["is_weekend"] = _dobj.weekday() >= 5

    observation_packet: dict[str, Any] = {
        "asset_fqn": fqn,
        "domain": asset.domain,
        "tier": asset.tier,
        "signal_kind": obs_signal_kind,
        "observed_date": obs_date,
        "calendar": cal_meta,
        "denominator": cur_denom,
        "current": {
            "row_count": cur_rows,
            "revenue": cur_rev,
            "null_rate": cur_null,
            "dup_rate": cur_dup,
            "fk_orphan_rate": cur_fk,
            "freshness_delay_min": cur_delay,
            "pipeline_runtime_min": cur_runtime,
        },
        "history": {
            "row_count": {"dates": d_rows, "values": v_rows},
            "null_rate": {"dates": d_null, "values": v_null},
            "dup_rate": {"dates": d_dup, "values": v_dup},
            "fk_orphan_rate": {"dates": d_fk, "values": v_fk},
            "freshness_delay_min": {"dates": d_delay, "values": v_delay},
            "pipeline_runtime_min": {"dates": d_run, "values": v_run},
            "revenue": {"dates": hist_dates, "values": [float(x) for x in hist_rev_raw if x is not None]},
        },
        "extra": extra_obs,
        "lineage": {
            "upstreams": baseline["upstreams"],
            "downstreams": baseline["downstreams"],
            "observed_graph_signals": graph_observed_anomalies,
        },
    }

    # Xác minh chống rò rỉ nhãn cứng trên từng gói quan sát
    assert_no_label_leakage(observation_packet)
    return observation_packet, eval_extra


def strip_ground_truth_for_detector(packet: dict[str, Any]) -> dict[str, Any]:
    """Lọc sâu và xác minh đầu vào detector sạch 100% không chứa bất kỳ khóa đáp án nào."""
    def _clean(obj: Any) -> Any:
        if isinstance(obj, dict):
            return {k: _clean(v) for k, v in obj.items() if str(k) not in FORBIDDEN_DETECTOR_KEYS}
        if isinstance(obj, list):
            return [_clean(x) for x in obj]
        return obj

    cleaned = _clean(packet)
    assert_no_label_leakage(cleaned)
    return cleaned
