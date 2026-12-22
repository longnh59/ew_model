"""SP-M04 (Agent 7): Bộ tính chỉ số đánh giá đa tầng L1..L8 với tử số/mẫu số và Wilson 95% CI."""
import math


def wilson_ci(successes, total, z=1.96):
    """Khoảng tin cậy Wilson 95% cho tỷ lệ nhị phân."""
    if total <= 0:
        return [None, None]
    p = successes / total
    denom = 1.0 + z * z / total
    center = (p + z * z / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * total)) / total)) / denom
    return [round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)]


def percentile(values, q):
    if not values:
        return None
    xs = sorted(float(v) for v in values)
    idx = (len(xs) - 1) * (q / 100.0)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return round(xs[lo], 2)
    frac = idx - lo
    return round(xs[lo] * (1.0 - frac) + xs[hi] * frac, 2)


def ratio_metric(num, den, *, sample_size=None, missing_cases=0, excluded_cases=0, with_ci=True):
    val = round(num / den, 4) if den > 0 else None
    out = {
        "value": val,
        "numerator": int(num),
        "denominator": int(den),
        "sample_size": int(sample_size if sample_size is not None else den),
        "eligible_population": int(den),
        "missing_cases": int(missing_cases),
        "excluded_cases": int(excluded_cases),
    }
    if with_ci:
        out["ci_95"] = wilson_ci(num, den) if den > 0 else [None, None]
    return out


def compute_summary_from_events(events):
    """Tính toàn bộ chỉ số bắt buộc trực tiếp từ raw event records (phục vụ Agent 8 đối soát)."""
    total = len(events)
    tp = fp = tn = fn = 0
    insufficient_gt = insufficient_pred = 0
    excluded_cases = 0
    p1_gt = p1_missed = 0
    ew_gt = ew_hit = 0
    lead_times = []
    ttd_vals = []

    rca_eligible = rca_top1 = rca_top3 = 0
    imp_tp = imp_fp = imp_fn = 0
    owner_eligible = owner_hit = 0
    rec_eligible = rec_hit = 0
    notif_created = notif_confirmed = notif_false = 0
    operator_days = set()
    total_inc_signals = 0
    dedup_suppressed = 0

    for ev in events:
        gt_anom = ev["gt_is_anomaly"]
        gt_insuff = ev["gt_is_insufficient"]
        pred_status = ev["l2_status"]
        pred_pos = pred_status in ("FAIL", "WARN")
        pred_insuff = pred_status == "SKIP"

        if ev.get("l6_operator_day"):
            operator_days.add(ev["l6_operator_day"])

        if gt_insuff:
            insufficient_gt += 1
            if pred_insuff:
                insufficient_pred += 1
                tn += 1  # Không báo giả trên ca thiếu dữ liệu
            elif pred_pos:
                fp += 1
            else:
                # Sai khi suy diễn thiếu dữ liệu thành PASS
                fn += 1
        else:
            if gt_anom and pred_pos:
                tp += 1
            elif (not gt_anom) and pred_pos:
                fp += 1
            elif (not gt_anom) and (not pred_pos):
                tn += 1
            elif gt_anom and (not pred_pos):
                fn += 1

        if ev.get("gt_is_p1") and gt_anom:
            p1_gt += 1
            if not pred_pos:
                p1_missed += 1

        if ev.get("gt_detection_type") in ("EARLY_DETECTION", "PREDICTIVE") and gt_anom:
            ew_gt += 1
            if pred_pos:
                ew_hit += 1
                if ev.get("lead_time_min") is not None:
                    lead_times.append(ev["lead_time_min"])
                if ev.get("time_to_detect_min") is not None:
                    ttd_vals.append(ev["time_to_detect_min"])

        # L5 RCA & Impact
        if ev.get("l5_rca_eligible"):
            rca_eligible += 1
            if ev.get("l5_rca_top1_hit"):
                rca_top1 += 1
            if ev.get("l5_rca_top3_hit"):
                rca_top3 += 1
            imp_tp += int(ev.get("l5_impact_tp") or 0)
            imp_fp += int(ev.get("l5_impact_fp") or 0)
            imp_fn += int(ev.get("l5_impact_fn") or 0)
            total_inc_signals += int(ev.get("l4_signal_count") or 1)
            dedup_suppressed += int(ev.get("l4_suppressed_count") or 0)

        # L6 Owner routing
        if ev.get("l6_owner_eligible"):
            owner_eligible += 1
            if ev.get("l6_owner_hit"):
                owner_hit += 1

        # L7 Delivery confirmation
        nc = int(ev.get("l7_notif_created") or 0)
        nd = int(ev.get("l7_notif_confirmed") or 0)
        notif_created += nc
        notif_confirmed += nd
        if (not gt_anom) and nd > 0:
            notif_false += nd

        # L8 Recovery verification
        if ev.get("l8_recovery_eligible"):
            rec_eligible += 1
            if ev.get("l8_recovery_hit"):
                rec_hit += 1

    prec = ratio_metric(tp, tp + fp, sample_size=total, missing_cases=insufficient_gt, excluded_cases=excluded_cases)
    rec = ratio_metric(tp, tp + fn, sample_size=total, missing_cases=insufficient_gt, excluded_cases=excluded_cases)
    p_v = prec["value"] or 0.0
    r_v = rec["value"] or 0.0
    f1_v = round(2 * p_v * r_v / (p_v + r_v), 4) if (p_v + r_v) > 0 else 0.0

    imp_prec = ratio_metric(imp_tp, imp_tp + imp_fp, sample_size=rca_eligible)
    imp_rec = ratio_metric(imp_tp, imp_tp + imp_fn, sample_size=rca_eligible)

    op_day_den = max(1, len(operator_days))
    return {
        "counts": {"total": total, "tp": tp, "fp": fp, "tn": tn, "fn": fn},
        "precision": prec,
        "recall": rec,
        "f1": f1_v,
        "fpr": ratio_metric(fp, fp + tn, sample_size=total),
        "fnr": ratio_metric(fn, tp + fn, sample_size=total),
        "p1_missed_rate": ratio_metric(p1_missed, p1_gt, sample_size=total),
        "early_warning_recall": ratio_metric(ew_hit, ew_gt, sample_size=total),
        "lead_time_min": {
            "p10": percentile(lead_times, 10),
            "p50": percentile(lead_times, 50),
            "p90": percentile(lead_times, 90),
            "eligible_count": len(lead_times),
        },
        "time_to_detect_min": {
            "p50": percentile(ttd_vals, 50),
            "p90": percentile(ttd_vals, 90),
            "eligible_count": len(ttd_vals),
        },
        "root_cause_top1_accuracy": ratio_metric(rca_top1, rca_eligible, sample_size=total),
        "root_cause_top3_accuracy": ratio_metric(rca_top3, rca_eligible, sample_size=total),
        "impact_precision": imp_prec,
        "impact_recall": imp_rec,
        "owner_routing_accuracy": ratio_metric(owner_hit, owner_eligible, sample_size=total),
        "incident_deduplication_ratio": ratio_metric(dedup_suppressed, total_inc_signals, sample_size=total, with_ci=False),
        "false_notifications_per_operator_day": {
            "value": round(notif_false / op_day_den, 4),
            "numerator": notif_false,
            "denominator": op_day_den,
            "distinct_operator_days": len(operator_days),
        },
        "delivery_confirmation_rate": ratio_metric(notif_confirmed, notif_created, sample_size=total),
        "recovery_verification_accuracy": ratio_metric(rec_hit, rec_eligible, sample_size=total),
        "insufficient_data_handling_rate": ratio_metric(insufficient_pred, insufficient_gt, sample_size=total),
    }
