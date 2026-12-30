"""SP-10 Agent 4 (F-88 HIGH): Quy trình & Máy trạng thái Kiểm chứng Phục hồi 7 trạng thái.

Khắc phục triệt để độ chính xác phục hồi 51.67% (31/60) ở SP-09:
- 7 trạng thái chuẩn tường minh:
    1. SOURCE_UNAVAILABLE     — nguồn mất kết nối / timeout khi đo lại
    2. INSUFFICIENT_DATA      — thiếu mẫu thống kê (< min_sample_size) hoặc thiếu giá trị quan sát
    3. STILL_FAILING          — dữ liệu vẫn vi phạm chưa cải thiện, hoặc watermark cũ hơn/bằng bằng chứng gốc, hoặc sai partition
    4. PARTIALLY_RECOVERED    — đã cải thiện rõ so với thời điểm lỗi nhưng CHƯA đạt ngưỡng SLA / dải thống kê
    5. PENDING_STABILITY      — đã đạt ngưỡng ở kỳ hiện tại nhưng chưa đủ chuỗi kỳ ổn định liên tiếp (consecutive_clean_required)
    6. DOWNSTREAM_UNRESOLVED  — nguồn đã đạt & ổn định nhưng vẫn còn tài sản/báo cáo downstream chưa xác nhận phục hồi
    7. RECOVERED              — vượt qua cả 6 cổng kiểm chứng -> sẵn sàng cho người vận hành đóng THỦ CÔNG

Ràng buộc nghiệp vụ bắt buộc (SM-04, Q-59):
- KHÔNG BAO GIỜ tự đóng sự cố (auto_closed = False luôn luôn).
- KHÔNG tự quyết định Q-59 hoặc TTL chính thức (mọi TTL & số kỳ ổn định đều là tham số cấu hình).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

TZ_VN = timezone(timedelta(hours=7))


class RecoveryState:
    STILL_FAILING = "STILL_FAILING"
    PARTIALLY_RECOVERED = "PARTIALLY_RECOVERED"
    PENDING_STABILITY = "PENDING_STABILITY"
    RECOVERED = "RECOVERED"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"
    DOWNSTREAM_UNRESOLVED = "DOWNSTREAM_UNRESOLVED"

    ALL = (
        STILL_FAILING,
        PARTIALLY_RECOVERED,
        PENDING_STABILITY,
        RECOVERED,
        INSUFFICIENT_DATA,
        SOURCE_UNAVAILABLE,
        DOWNSTREAM_UNRESOLVED,
    )


def _parse_ts(val: str | None) -> datetime | None:
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(str(val).strip())
        return dt.replace(tzinfo=TZ_VN) if dt.tzinfo is None else dt.astimezone(TZ_VN)
    except Exception:
        return None


def verify_incident_recovery(
    *,
    original_evidence: dict[str, Any],
    remeasure_observation: dict[str, Any],
    policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Đánh giá phục hồi 6 cổng độc lập -> trả đúng 1 trong 7 trạng thái RecoveryState (không bao giờ tự đóng sự cố).

    Các cổng kiểm chứng bắt buộc:
      Gate 1: Nguồn khả dụng (không UNAVAILABLE / TIMEOUT)
      Gate 2: Đúng partition đích (partition_date == expected_partition)
      Gate 3: Watermark mới hơn bằng chứng gốc (watermark > original_watermark)
      Gate 4: Đủ mẫu thống kê (denominator >= min_sample_size) & có giá trị quan sát
      Gate 5: Chỉ số nằm trong CẢ dải thống kê LẪN ngưỡng SLA/rule cấu hình (phân tách STILL_FAILING vs PARTIALLY_RECOVERED!)
      Gate 6: Đạt số kỳ ổn định liên tiếp (PENDING_STABILITY) VÀ toàn bộ downstream đã xác nhận (DOWNSTREAM_UNRESOLVED)
    """
    pol = policy or {}
    min_sample = int(pol.get("min_sample_size", 30))
    req_stable = max(1, int(pol.get("required_stable_periods", 1)))
    evidence_ttl_min = pol.get("evidence_ttl_minutes")  # Cấu hình tùy chọn, không tự chốt chính sách TTL
    partial_improve_ratio = float(pol.get("partial_improvement_ratio", 0.25))

    gates: dict[str, Any] = {
        "source_available": False,
        "source_matched": False,
        "partition_matched": False,
        "watermark_newer": False,
        "evidence_not_expired": False,
        "sample_sufficient": False,
        "within_stat_and_sla_threshold": False,
        "stability_met": False,
        "downstream_confirmed": False,
    }

    def _result(state: str, reason_code: str, detail: str, *, sm04_recommendation: str) -> dict[str, Any]:
        return {
            "recovery_state": state,
            "reason_code": reason_code,
            "detail": detail,
            "gates": gates,
            "can_manual_close": state == RecoveryState.RECOVERED,
            "auto_closed": False,  # Q-59: Không bao giờ tự đóng sự cố
            "sm04_target_hint": sm04_recommendation,
            "policy_meta": {
                "q59_auto_close": "UNDECIDED_MANUAL_ONLY",
                "evidence_ttl_minutes_configured": evidence_ttl_min,
                "required_stable_periods": req_stable,
                **({"data_changed_at": pol["data_changed_at"]} if pol.get("data_changed_at") else {}),
            },
        }

    # --- Gate 1: Nguồn khả dụng ---
    raw_st = str(remeasure_observation.get("status") or "").upper()
    if remeasure_observation.get("source_available") is False or raw_st in ("UNAVAILABLE", "TIMEOUT"):
        return _result(
            RecoveryState.SOURCE_UNAVAILABLE,
            "SOURCE_DISCONNECTED_OR_TIMEOUT",
            f"Không thể xác minh phục hồi do nguồn không khả dụng ({raw_st or 'DISCONNECTED'}).",
            sm04_recommendation="KEEP_OPEN_WAIT_SOURCE",
        )
    gates["source_available"] = True

    # --- Gate 1b (F-91): Kiểm tra khớp nguồn dữ liệu (conn_id / source / table_name / asset_fqn nếu có) ---
    for src_key in ("conn_id", "source", "table_name", "asset_fqn"):
        orig_s = str(original_evidence.get(src_key) or "").strip()
        obs_s = str(remeasure_observation.get(src_key) or "").strip()
        if orig_s and obs_s and orig_s != obs_s:
            return _result(
                RecoveryState.STILL_FAILING,
                "WRONG_DATA_SOURCE",
                f"Bằng chứng đo lại đến từ nguồn '{obs_s}' ({src_key}) không khớp nguồn gốc '{orig_s}'.",
                sm04_recommendation="KEEP_OPEN_WRONG_SOURCE",
            )
    gates["source_matched"] = True

    # --- Gate 2 (F-91): Kiểm tra đúng partition — FAIL-CLOSED nếu thiếu partition_date! ---
    exp_part = str(original_evidence.get("partition_date") or original_evidence.get("observed_for") or "").strip()
    obs_part = str(remeasure_observation.get("partition_date") or remeasure_observation.get("observed_for") or "").strip()
    if not obs_part:
        return _result(
            RecoveryState.INSUFFICIENT_DATA,
            "MISSING_PARTITION_DATE",
            "Thiếu partition_date / observed_for trong bằng chứng đo lại — từ chối xác nhận phục hồi (fail-closed F-91).",
            sm04_recommendation="KEEP_OPEN_MISSING_EVIDENCE",
        )
    if exp_part and obs_part != exp_part:
        return _result(
            RecoveryState.STILL_FAILING,
            "WRONG_PARTITION_EVIDENCE",
            f"Bằng chứng đo lại thuộc partition '{obs_part}' không khớp partition sự cố '{exp_part}'.",
            sm04_recommendation="KEEP_OPEN_RELOAD_PARTITION",
        )
    gates["partition_matched"] = True

    # --- Gate 3 (F-91): Watermark bắt buộc có, đúng định dạng ISO-8601 và MỚI HƠN bằng chứng gốc — FAIL-CLOSED! ---
    raw_new_wm = remeasure_observation.get("watermark")
    if raw_new_wm is None or not str(raw_new_wm).strip():
        return _result(
            RecoveryState.INSUFFICIENT_DATA,
            "MISSING_WATERMARK",
            "Thiếu watermark trong bằng chứng đo lại — từ chối xác nhận phục hồi (fail-closed F-91).",
            sm04_recommendation="KEEP_OPEN_MISSING_WATERMARK",
        )
    new_wm = _parse_ts(str(raw_new_wm))
    if new_wm is None:
        return _result(
            RecoveryState.STILL_FAILING,
            "INVALID_WATERMARK_TIMESTAMP",
            f"Watermark đo lại '{raw_new_wm}' không đúng định dạng timestamp ISO-8601 hợp lệ.",
            sm04_recommendation="KEEP_OPEN_INVALID_TIMESTAMP",
        )
    raw_orig_wm = original_evidence.get("watermark")
    orig_wm = _parse_ts(str(raw_orig_wm)) if (raw_orig_wm is not None and str(raw_orig_wm).strip()) else None
    # DEC-74: dữ liệu đã được sửa lúc `data_changed_at` và lần đo này diễn ra sau đó thì mốc cập nhật cũ không còn là dấu hiệu "chưa nạp lại"
    changed_at = _parse_ts(str(pol["data_changed_at"])) if pol.get("data_changed_at") else None
    remeasured_at = _parse_ts(str(remeasure_observation.get("measured_at") or ""))
    measured_after_change = bool(changed_at and remeasured_at and remeasured_at > changed_at)
    if orig_wm is not None and new_wm <= orig_wm and not measured_after_change:
        return _result(
            RecoveryState.STILL_FAILING,
            "STALE_WATERMARK_NOT_NEWER",
            f"Watermark đo lại ({raw_new_wm}) không mới hơn bằng chứng gốc ({raw_orig_wm}).",
            sm04_recommendation="KEEP_OPEN_STALE_DATA",
        )
    gates["watermark_newer"] = True

    # --- Gate 3b (F-91): Kiểm tra quá hạn bằng chứng theo TTL NẾU chính sách đã cấu hình (không tự chốt TTL mặc định!) ---
    if evidence_ttl_min is not None:
        ttl_m = float(evidence_ttl_min)
        raw_meas = remeasure_observation.get("measured_at") or raw_new_wm
        meas_dt = _parse_ts(str(raw_meas))
        now_dt = _parse_ts(str(pol.get("now_iso"))) if pol.get("now_iso") else datetime.now(TZ_VN)
        if meas_dt is None:
            return _result(
                RecoveryState.INSUFFICIENT_DATA,
                "INVALID_MEASURED_AT_FOR_TTL",
                "Không thể xác minh thời hạn hiệu lực TTL vì thiếu hoặc sai định dạng measured_at.",
                sm04_recommendation="KEEP_OPEN_REMEASURE_TTL",
            )
        age_min = (now_dt - meas_dt).total_seconds() / 60.0
        if age_min > ttl_m:
            return _result(
                RecoveryState.INSUFFICIENT_DATA,
                "EVIDENCE_TTL_EXPIRED",
                f"Bằng chứng đo lại đã quá hạn TTL cấu hình ({age_min:.1f} phút > {ttl_m:.1f} phút) — cần đo lại mới.",
                sm04_recommendation="KEEP_OPEN_REMEASURE_EXPIRED",
            )
    gates["evidence_not_expired"] = True

    # --- Gate 4: Đủ mẫu thống kê ---
    denom = int(remeasure_observation.get("denominator") or 0)
    obs_val = remeasure_observation.get("observed_value")
    verdict_only = bool(pol.get("verdict_only"))  # DEC-78: OpenMetadata chỉ trả kết luận đạt/không đạt, không trả giá trị đo chuẩn hóa
    if raw_st == "INSUFFICIENT_DATA" or (not verdict_only and (denom < min_sample or obs_val is None)):
        return _result(
            RecoveryState.INSUFFICIENT_DATA,
            "SAMPLE_BELOW_MINIMUM",
            f"Thiếu mẫu xác minh phục hồi (denominator={denom} < min_sample_size={min_sample}, observed={obs_val}).",
            sm04_recommendation="KEEP_OPEN_WAIT_DATA",
        )
    gates["sample_sufficient"] = True

    # --- Gate 5: Kiểm tra ĐỒNG THỜI dải thống kê VÀ ngưỡng SLA/rule cứng ---
    val = float(obs_val) if obs_val is not None else None
    stat_pass = (raw_st in ("PASS", "SUCCESS", "") and (not verdict_only or raw_st != "")) and (remeasure_observation.get("stat_status", "PASS") in ("PASS", "SUCCESS"))
    sla_max = pol.get("sla_max") if pol.get("sla_max") is not None else remeasure_observation.get("sla_max")
    sla_min = pol.get("sla_min") if pol.get("sla_min") is not None else remeasure_observation.get("sla_min")
    sla_pass = True
    if sla_max is not None and val is not None and val > float(sla_max):
        sla_pass = False
    if sla_min is not None and val is not None and val < float(sla_min):
        sla_pass = False

    if not (stat_pass and sla_pass):
        # Phân biệt PARTIALLY_RECOVERED vs STILL_FAILING dựa trên mức cải thiện thực tế hướng về mục tiêu!
        orig_val = original_evidence.get("observed_value")
        expected_target = remeasure_observation.get("expected_target")
        if expected_target is None and sla_max is not None:
            expected_target = float(sla_max)
        elif expected_target is None and sla_min is not None:
            expected_target = float(sla_min)
        improved = False
        if orig_val is not None and val is not None and expected_target is not None:
            orig_dist = abs(float(orig_val) - float(expected_target))
            new_dist = abs(val - float(expected_target))
            if orig_dist > 1e-9 and (orig_dist - new_dist) / orig_dist >= partial_improve_ratio:
                improved = True
        if improved:
            return _result(
                RecoveryState.PARTIALLY_RECOVERED,
                "IMPROVED_BUT_OUTSIDE_SLA_OR_BAND",
                f"Chỉ số cải thiện từ {orig_val} -> {val} nhưng chưa đạt chuẩn (stat_pass={stat_pass}, sla_pass={sla_pass}, sla_min={sla_min}, sla_max={sla_max}).",
                sm04_recommendation="KEEP_OPEN_PARTIAL_RECOVERY",
            )
        return _result(
            RecoveryState.STILL_FAILING,
            "METRIC_STILL_VIOLATING",
            f"Chỉ số vẫn vi phạm ngưỡng (observed={val}, stat_pass={stat_pass}, sla_pass={sla_pass}).",
            sm04_recommendation="KEEP_OPEN_STILL_FAILING",
        )
    gates["within_stat_and_sla_threshold"] = True

    # --- Gate 6a: Tính ổn định qua nhiều kỳ liên tiếp (nếu chính sách yêu cầu > 1 kỳ) ---
    clean_streak = int(remeasure_observation.get("consecutive_clean_periods", 1))
    if clean_streak < req_stable:
        return _result(
            RecoveryState.PENDING_STABILITY,
            "AWAITING_CONSECUTIVE_CLEAN_PERIODS",
            f"Kỳ hiện tại đạt chuẩn ({clean_streak}/{req_stable} kỳ sạch liên tiếp); chờ đủ chuỗi ổn định.",
            sm04_recommendation="MONITOR_STABILITY_BEFORE_CLOSE",
        )
    gates["stability_met"] = True

    # --- Gate 6b: Xác nhận toàn bộ downstream đã hết lỗi / được chạy lại ---
    unresolved_dn = list(remeasure_observation.get("unresolved_downstreams") or [])
    if unresolved_dn:
        return _result(
            RecoveryState.DOWNSTREAM_UNRESOLVED,
            "DOWNSTREAM_IMPACTS_STILL_OPEN",
            f"Nguồn đã đạt & ổn định nhưng còn {len(unresolved_dn)} tài sản downstream chưa xác nhận phục hồi: {', '.join(unresolved_dn[:5])}.",
            sm04_recommendation="BLOCK_CLOSE_UNTIL_DOWNSTREAM_OK",
        )
    gates["downstream_confirmed"] = True

    return _result(
        RecoveryState.RECOVERED,
        "ALL_RECOVERY_GATES_PASSED",
        "Đạt toàn bộ 6 cổng xác minh phục hồi (nguồn, partition, watermark mới, đủ mẫu, đạt ngưỡng SLA+thống kê, ổn định & downstream sạch). Sẵn sàng đóng thủ công theo Q-59.",
        sm04_recommendation="READY_FOR_MANUAL_CLOSE",
    )
