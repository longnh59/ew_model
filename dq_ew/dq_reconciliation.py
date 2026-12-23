"""SP-M04 (Agent 5): Đối soát nghiệp vụ và tài chính tổng hợp (DQ-11 Business Reconciliation).

Nguyên tắc bắt buộc:
- Dùng decimal.Decimal cho toàn bộ giá trị tiền tệ/tài chính; KHÔNG dùng so sánh float trực tiếp.
- KHÔNG so sánh hai hệ thống khi cửa sổ dữ liệu hoặc thời điểm chốt số chưa tương đương.
- Phân loại rõ 7 trạng thái:
  MATCHED | WITHIN_TOLERANCE | PENDING_SOURCE | PENDING_TARGET | PENDING_SETTLEMENT | MISMATCH | INSUFFICIENT_DATA.
- Các ngưỡng tolerance dùng trong kiểm thử phải đánh dấu rõ là giả định (chưa phải chính sách Production).
- Chỉ dùng thư viện chuẩn Python (R-01).
"""
from decimal import Decimal, InvalidOperation
import json

RECON_MATCHED = "MATCHED"
RECON_WITHIN_TOLERANCE = "WITHIN_TOLERANCE"
RECON_PENDING_SOURCE = "PENDING_SOURCE"
RECON_PENDING_TARGET = "PENDING_TARGET"
RECON_PENDING_SETTLEMENT = "PENDING_SETTLEMENT"
RECON_MISMATCH = "MISMATCH"
RECON_INSUFFICIENT_DATA = "INSUFFICIENT_DATA"

VALID_RECON_TYPES = frozenset({
    "source_to_target",
    "raw_to_staging",
    "staging_to_dwh",
    "dwh_to_mart",
    "mart_to_report",
    "cross_system",
    "parent_child",
    "opening_closing_balance",
})


def _to_dec(val):
    if val is None or isinstance(val, bool):
        return None
    try:
        d = Decimal(str(val))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if d.is_nan() or d.is_infinite():
        return None
    return d


def _check_tolerance(diff_abs, base_abs, abs_tol=None, rel_tol=None, mode="either"):
    """Kiểm tra dung sai tuyệt đối, tương đối hoặc kết hợp bằng số học Decimal."""
    if diff_abs == Decimal("0"):
        return RECON_MATCHED
    abs_ok = None
    rel_ok = None
    if abs_tol is not None:
        abs_ok = diff_abs <= abs_tol
    if rel_tol is not None:
        if base_abs == Decimal("0"):
            rel_ok = (diff_abs == Decimal("0"))
        else:
            rel_ok = (diff_abs / base_abs) <= rel_tol
    if abs_ok is None and rel_ok is None:
        return RECON_MISMATCH
    if mode == "both":
        ok = (abs_ok is not False) and (rel_ok is not False)
    else:
        ok = (abs_ok is True) or (rel_ok is True)
    return RECON_WITHIN_TOLERANCE if ok else RECON_MISMATCH


def evaluate_business_reconciliation(payload, params=None):
    """Đánh giá đối soát tổng hợp theo 8 loại đối soát & 7 trạng thái kết quả (Decimal)."""
    p = payload or {}
    prm = params or {}

    if p.get("in_maintenance"):
        return {
            "status": "SKIP",
            "recon_status": RECON_PENDING_SETTLEMENT,
            "score": 0.0,
            "reason_code": "MAINTENANCE_WINDOW",
            "event_class": "MAINTENANCE",
            "detail": "Trong cửa sổ bảo trì",
            "bump": False,
        }
    if p.get("missing_observation"):
        return {
            "status": "SKIP",
            "recon_status": RECON_INSUFFICIENT_DATA,
            "score": None,
            "reason_code": "MISSING_OBSERVATION",
            "event_class": "MISSING_EVIDENCE",
            "detail": "Thiếu dữ liệu đối soát",
            "bump": False,
        }

    # 1. Kiểm tra sẵn sàng nguồn / đích / settlement / grace period / cửa sổ tương đương
    if p.get("source_ready") is False:
        return {
            "status": "SKIP",
            "recon_status": RECON_PENDING_SOURCE,
            "score": None,
            "reason_code": "SOURCE_NOT_READY",
            "event_class": "MISSING_EVIDENCE",
            "detail": "Dữ liệu nguồn chưa chốt xong",
            "bump": False,
        }
    if p.get("target_ready") is False or p.get("transfer_in_progress") is True:
        return {
            "status": "SKIP",
            "recon_status": RECON_PENDING_TARGET,
            "score": None,
            "reason_code": "TARGET_TRANSFER_IN_PROGRESS",
            "event_class": "MISSING_EVIDENCE",
            "detail": "Dữ liệu đích chưa hoàn tất truyền tải",
            "bump": False,
        }
    if p.get("within_grace_period") is True or p.get("settlement_pending") is True:
        return {
            "status": "SKIP",
            "recon_status": RECON_PENDING_SETTLEMENT,
            "score": None,
            "reason_code": "WITHIN_GRACE_PERIOD",
            "event_class": "EXPECTED_BUSINESS_CHANGE",
            "detail": "Đang trong thời gian ân hạn / chờ chốt số",
            "bump": False,
        }

    src_win = p.get("source_window")
    tgt_win = p.get("target_window")
    if src_win is not None and tgt_win is not None and str(src_win) != str(tgt_win):
        return {
            "status": "SKIP",
            "recon_status": RECON_PENDING_SETTLEMENT,
            "score": None,
            "reason_code": "COMPARISON_WINDOW_MISMATCH",
            "event_class": "MISSING_EVIDENCE",
            "detail": f"Cửa sổ chốt số không tương đương: source={src_win} vs target={tgt_win}",
            "bump": False,
        }

    src_tz = p.get("source_timezone")
    tgt_tz = p.get("target_timezone")
    if src_tz and tgt_tz and str(src_tz) != str(tgt_tz) and not p.get("timezone_normalized", False):
        return {
            "status": "WARN",
            "recon_status": RECON_PENDING_SETTLEMENT,
            "score": 1.0,
            "reason_code": "TIMEZONE_NOT_NORMALIZED",
            "event_class": "DATA_QUALITY_VIOLATION",
            "detail": f"Chưa chuẩn hóa múi giờ trước đối soát: {src_tz} vs {tgt_tz}",
            "bump": False,
        }

    # 2. Kiểm tra đơn vị / tiền tệ (hỗ trợ quy đổi tỷ giá bằng Decimal nếu khai báo)
    src_ccy = p.get("source_currency")
    tgt_ccy = p.get("target_currency")
    fx_rate = _to_dec(p.get("fx_rate"))
    if src_ccy and tgt_ccy and str(src_ccy) != str(tgt_ccy) and fx_rate is None:
        return {
            "status": "FAIL",
            "recon_status": RECON_MISMATCH,
            "score": 1.0,
            "reason_code": "CURRENCY_FX_RATE_MISSING",
            "event_class": "BUSINESS_RULE_VIOLATION",
            "detail": f"Khác tiền tệ ({src_ccy} vs {tgt_ccy}) nhưng thiếu tỷ giá quy đổi",
            "bump": True,
        }

    # 3. Kiểm tra sửa đổi sau khi công bố báo cáo (post-publication mutation)
    pub_val = _to_dec(p.get("published_amount"))
    cur_val = _to_dec(p.get("current_amount"))
    if pub_val is not None and cur_val is not None and pub_val != cur_val:
        adj_post = _to_dec(p.get("approved_adjustment_amount")) or Decimal("0")
        if (pub_val + adj_post) != cur_val:
            diff_p = abs(cur_val - (pub_val + adj_post))
            return {
                "status": "FAIL",
                "recon_status": RECON_MISMATCH,
                "score": float(diff_p),
                "reason_code": "POST_PUBLICATION_MUTATION",
                "event_class": "BUSINESS_RULE_VIOLATION",
                "detail": f"Số liệu thay đổi sau công bố: published={pub_val}, current={cur_val}, diff={diff_p}",
                "bump": True,
            }

    # 4. Thiếu partition rõ ràng
    if p.get("missing_partitions"):
        return {
            "status": "FAIL",
            "recon_status": RECON_MISMATCH,
            "score": float(len(p["missing_partitions"])),
            "reason_code": "MISSING_PARTITION_RECON",
            "event_class": "DATA_QUALITY_VIOLATION",
            "detail": f"Thiếu partition khi đối soát: {p['missing_partitions']}",
            "bump": True,
        }

    recon_type = str(p.get("recon_type") or "source_to_target")
    abs_tol = _to_dec(prm.get("abs_tolerance", p.get("abs_tolerance")))
    rel_tol = _to_dec(prm.get("rel_tolerance", p.get("rel_tolerance")))
    tol_mode = str(prm.get("tolerance_mode", p.get("tolerance_mode", "either")))
    adj = _to_dec(p.get("approved_adjustment_amount")) or Decimal("0")

    # 5. Xác định giá trị kỳ vọng (expected_dec) và giá trị thực tế (actual_dec) bằng Decimal
    if recon_type == "opening_closing_balance":
        opening = _to_dec(p.get("opening_balance"))
        movement = _to_dec(p.get("movement_total"))
        closing = _to_dec(p.get("closing_balance"))
        if opening is None or movement is None or closing is None:
            return {
                "status": "SKIP",
                "recon_status": RECON_INSUFFICIENT_DATA,
                "score": None,
                "reason_code": "INSUFFICIENT_BALANCE_FIELDS",
                "event_class": "MISSING_EVIDENCE",
                "detail": "Thiếu opening_balance, movement_total hoặc closing_balance",
                "bump": False,
            }
        expected_dec = opening + movement + adj
        actual_dec = closing
    elif recon_type == "parent_child" and isinstance(p.get("child_amounts"), list):
        parent = _to_dec(p.get("parent_amount"))
        children = [_to_dec(x) for x in p["child_amounts"]]
        if parent is None or not children or any(x is None for x in children):
            return {
                "status": "SKIP",
                "recon_status": RECON_INSUFFICIENT_DATA,
                "score": None,
                "reason_code": "INSUFFICIENT_PARENT_CHILD",
                "event_class": "MISSING_EVIDENCE",
                "detail": "Thiếu parent_amount hoặc child_amounts hợp lệ",
                "bump": False,
            }
        expected_dec = parent + adj
        actual_dec = sum(children, Decimal("0"))
    else:
        src_amt = _to_dec(p.get("source_amount"))
        tgt_amt = _to_dec(p.get("target_amount"))
        if src_amt is not None and fx_rate is not None:
            src_amt = src_amt * fx_rate
        src_cnt = _to_dec(p.get("source_count"))
        tgt_cnt = _to_dec(p.get("target_count"))

        # Kiểm tra cả số dòng lẫn số tiền: count đúng nhưng tiền sai vẫn phải phát hiện MISMATCH!
        if src_amt is None and tgt_amt is None and src_cnt is None and tgt_cnt is None:
            return {
                "status": "SKIP",
                "recon_status": RECON_INSUFFICIENT_DATA,
                "score": None,
                "reason_code": "INSUFFICIENT_RECON_VALUES",
                "event_class": "MISSING_EVIDENCE",
                "detail": "Thiếu cả source/target amount và count",
                "bump": False,
            }

        reasons = []
        worst_recon = RECON_MATCHED
        max_diff_f = 0.0

        if src_cnt is not None and tgt_cnt is not None:
            cnt_diff = abs(tgt_cnt - src_cnt)
            cnt_abs_tol = _to_dec(prm.get("count_abs_tolerance", p.get("count_abs_tolerance", 0)))
            cnt_res = _check_tolerance(cnt_diff, abs(src_cnt), abs_tol=cnt_abs_tol, rel_tol=None)
            if cnt_res == RECON_MISMATCH:
                worst_recon = RECON_MISMATCH
                max_diff_f = max(max_diff_f, float(cnt_diff))
                reasons.append("ROW_COUNT_DUPLICATED" if tgt_cnt > src_cnt else "ROW_COUNT_MISMATCH")
            elif cnt_res == RECON_WITHIN_TOLERANCE and worst_recon == RECON_MATCHED:
                worst_recon = RECON_WITHIN_TOLERANCE

        if src_amt is not None and tgt_amt is not None:
            exp_a = src_amt + adj
            amt_diff = abs(tgt_amt - exp_a)
            amt_res = _check_tolerance(amt_diff, abs(exp_a), abs_tol=abs_tol, rel_tol=rel_tol, mode=tol_mode)
            if amt_res == RECON_MISMATCH:
                worst_recon = RECON_MISMATCH
                max_diff_f = max(max_diff_f, float(amt_diff))
                if src_cnt is not None and tgt_cnt is not None and src_cnt == tgt_cnt:
                    reasons.append("COUNT_MATCHED_AMOUNT_MISMATCH")
                elif tgt_amt > exp_a:
                    reasons.append("AMOUNT_INFLATED_MISMATCH")
                else:
                    reasons.append("AMOUNT_SHORTFALL_MISMATCH")
            elif amt_res == RECON_WITHIN_TOLERANCE and worst_recon == RECON_MATCHED:
                worst_recon = RECON_WITHIN_TOLERANCE
                reasons.append("WITHIN_CONFIGURED_TOLERANCE")
        elif (src_amt is None) != (tgt_amt is None):
            return {
                "status": "SKIP",
                "recon_status": RECON_INSUFFICIENT_DATA,
                "score": None,
                "reason_code": "ONE_SIDED_AMOUNT_MISSING",
                "event_class": "MISSING_EVIDENCE",
                "detail": "Thiếu một phía số tiền nguồn hoặc đích",
                "bump": False,
            }

        eng_status = "FAIL" if worst_recon == RECON_MISMATCH else "PASS"
        return {
            "status": eng_status,
            "recon_status": worst_recon,
            "score": round(max_diff_f, 6),
            "reason_code": "|".join(reasons) if reasons else ("APPROVED_ADJUSTMENT_MATCHED" if adj != 0 else "RECON_MATCHED"),
            "event_class": "BUSINESS_RULE_VIOLATION" if eng_status == "FAIL" else "NORMAL",
            "detail": json.dumps({
                "recon_type": recon_type,
                "recon_status": worst_recon,
                "source_amount": str(src_amt) if src_amt is not None else None,
                "target_amount": str(tgt_amt) if tgt_amt is not None else None,
                "approved_adjustment": str(adj),
                "tolerance_assumption": "GIẢ ĐỊNH KIỂM THỬ (Chưa xác định chính thức)",
            }, ensure_ascii=False),
            "bump": eng_status == "FAIL",
        }

    # Đường chung cho opening_closing_balance và parent_child
    diff_dec = abs(actual_dec - expected_dec)
    r_status = _check_tolerance(diff_dec, abs(expected_dec), abs_tol=abs_tol, rel_tol=rel_tol, mode=tol_mode)
    eng_status = "FAIL" if r_status == RECON_MISMATCH else "PASS"
    rcode = f"{recon_type.upper()}_{r_status}"
    return {
        "status": eng_status,
        "recon_status": r_status,
        "score": float(diff_dec),
        "reason_code": rcode,
        "event_class": "BUSINESS_RULE_VIOLATION" if eng_status == "FAIL" else "NORMAL",
        "detail": json.dumps({
            "recon_type": recon_type,
            "recon_status": r_status,
            "expected": str(expected_dec),
            "actual": str(actual_dec),
            "diff": str(diff_dec),
            "tolerance_assumption": "GIẢ ĐỊNH KIỂM THỬ (Chưa xác định chính thức)",
        }, ensure_ascii=False),
        "bump": eng_status == "FAIL",
    }


def dispatch_reconciliation(payload, params=None):
    if isinstance(payload, str):
        payload = json.loads(payload) if payload.strip() else {}
    return evaluate_business_reconciliation(payload, params)
