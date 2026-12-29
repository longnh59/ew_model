"""SP-04 & SP-05B (Offline): Trợ lý AI chỉ đọc trên bằng chứng tổng hợp đã lọc.

Ràng buộc bắt buộc theo docs/SP01_OM_OFFLINE.md và SP-05B:
- CHỈ đọc bằng chứng tổng hợp đã lọc (aggregates, lineage impacts, metadata); từ chối dữ liệu dòng thô / PII / bí mật.
- KHÔNG BAO GIỜ thực thi SQL và KHÔNG BAO GIỜ tự đổi trạng thái sự cố / tự đóng sự cố.
- Tính facts động theo (metric, status, operator, observed, expected, threshold, maintenance, data_points);
  KHÔNG mã hóa cứng tình huống orders, KHÔNG kết luận vượt ngưỡng khi status=Success hoặc observed đạt ngưỡng.
- KHÔNG BAO GIỜ thay thế evidence_refs rỗng/không hợp lệ bằng F-01.
- Tách bạch rõ facts, hypotheses (kèm grounded flag), missing_evidence và verification_steps;
  AI không tự khẳng định nguyên nhân gốc.
- Luôn giữ fallback đầy đủ facts + missing_evidence + verification_steps khi mất LLM.
"""
from copy import deepcopy
import hashlib
import json
import math
import re


class SensitiveDataError(ValueError):
    """Phát sinh khi phát hiện dữ liệu dòng thô, PII hoặc khóa bí mật trong ngữ cảnh gửi AI."""


class ReadOnlyViolationError(PermissionError):
    """Phát sinh khi có yêu cầu thực thi SQL hoặc tự thay đổi trạng thái sự cố qua AI."""


BANNED_KEYS = {
    "raw_rows",
    "sample_rows",
    "rows",
    "records",
    "cccd",
    "cmnd",
    "so_dinh_danh",
    "so_dien_thoai",
    "phone",
    "email",
    "ho_ten",
    "dia_chi",
    "jwt",
    "token",
    "password",
    "secret",
    "api_key",
}

SENSITIVE_PATTERNS = (
    # Số CCCD 12 chữ số: 3 số đầu là mã tỉnh 001-096, nên luôn bắt đầu bằng 0. Số tiền 12 chữ số không bắt đầu bằng 0 (ISSUE-12).
    ("vietnam_cccd_12_digits", re.compile(r"(?<!\d)0(?:0[1-9]|[1-8]\d|9[0-6])\d{9}(?!\d)")),
    ("email_address", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("vietnam_phone", re.compile(r"(?<!\d)(?:\+84|0)(?:3|5|7|8|9)\d{8}(?!\d)")),
    ("jwt_or_bearer", re.compile(r"\bBearer\s+[A-Za-z0-9._-]{10,}|\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("mutating_sql", re.compile(r"\b(?:INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|DROP\s+TABLE|TRUNCATE\s+TABLE)\b", re.IGNORECASE)),
)

OVERCLAIM_PATTERNS = (
    re.compile(r"\bchắc\s+chắn\s+nguyên\s+nhân\s+gốc\b", re.IGNORECASE),
    re.compile(r"\bkhẳng\s+định\s+(?:100%|nguyên\s+nhân\s+gốc)\b", re.IGNORECASE),
    re.compile(r"\bconfirmed\s+root\s+cause\b", re.IGNORECASE),
    re.compile(r"\bdefinitely\s+caused\s+by\b", re.IGNORECASE),
)

METRIC_DEFAULT_OPERATOR = {
    "freshness_delay_min": "<=",
    "eta_delay_min": "<=",
    "null_rate": "<=",
    "dup_key_rate": "<=",
    "fk_violation_rate": "<=",
    "psi": "<=",
    "recon_diff_pct": "<=",
    "rows_inserted": ">=",
    "row_count": ">=",
    "schema_diff_count": "==",
    "missing_partition_count": "==",
    "job_status": ">=",
}

ALLOWED_AGGREGATE_KEYS = ("observed", "expected", "threshold", "lo", "hi")


def scan_for_sensitive_data(obj, path="root"):
    """Quét đệ quy để chặn dữ liệu nhạy cảm / dòng thô trước khi đi vào lớp AI."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).strip().lower()
            if kl in BANNED_KEYS:
                raise SensitiveDataError(f"Từ chối trường nhạy cảm hoặc dữ liệu dòng tại '{path}.{k}'")
            scan_for_sensitive_data(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            scan_for_sensitive_data(item, f"{path}[{idx}]")
    elif isinstance(obj, str):
        for label, pat in SENSITIVE_PATTERNS:
            if pat.search(obj):
                raise SensitiveDataError(f"Phát hiện mẫu dữ liệu nhạy cảm ({label}) tại '{path}'")


def _evaluate_threshold(metric, status, operator, aggregates, maintenance_active=False, insufficient_data=False):
    """Đánh giá chuẩn toán học xem chỉ số có vi phạm ngưỡng hay không (không bao giờ suy diễn sai khi Success)."""
    st = str(status or "").strip().lower()
    if maintenance_active or st in ("maintenance", "skipped", "skip"):
        return False, "maintenance_or_skipped", operator
    if insufficient_data or st in ("insufficientdata", "insufficient_data", "unknown"):
        return False, "insufficient_data", operator

    op = str(operator or METRIC_DEFAULT_OPERATOR.get(str(metric or ""), "<=")).strip()
    obs = aggregates.get("observed")
    thr = aggregates.get("threshold")
    lo = aggregates.get("lo")
    hi = aggregates.get("hi")

    if st in ("success", "pass"):
        return False, "within_threshold", op

    def _is_num(x):
        return type(x) in (int, float) and math.isfinite(x)

    if op == "between" and _is_num(obs) and _is_num(lo) and _is_num(hi):
        ok = lo <= obs <= hi
        return (not ok), ("within_threshold" if ok else "breached_band"), op

    if _is_num(obs) and _is_num(thr):
        if op == "<=":
            ok = obs <= thr
        elif op == "<":
            ok = obs < thr
        elif op == ">=":
            ok = obs >= thr
        elif op == ">":
            ok = obs > thr
        elif op == "==":
            ok = obs == thr
        else:
            ok = st not in ("failed", "fail", "warn")
        return (not ok), ("within_threshold" if ok else "breached_threshold"), op

    breached = st in ("failed", "fail")
    return breached, ("breached_status_only" if breached else "within_threshold"), op


def _sanitize_aggregates(raw_agg):
    out = {}
    for k, v in (raw_agg or {}).items():
        if k in ALLOWED_AGGREGATE_KEYS and type(v) in (int, float) and math.isfinite(v):
            out[k] = float(v)
    return out


def build_default_evidence_bundle():
    """Bằng chứng tổng hợp mẫu (giữ tương thích SP-04)."""
    return build_diagnostic_fixtures()["batch_delay"]


def build_diagnostic_fixtures():
    """Bộ tối thiểu 12 fixture chẩn đoán nghiệp vụ SP-05B (tách biệt theo từng nhóm lỗi)."""
    return {
        "batch_delay": {
            "incident_id": "EW-241",
            "priority": "P1",
            "asset_id": "tbl-sales-orders-001",
            "asset_fqn": "svc.db.sales.orders",
            "period": "2026-12-22",
            "metric": "freshness_delay_min",
            "operator": "<=",
            "status": "Failed",
            "aggregates": {"observed": 145.0, "expected": 30.0, "threshold": 45.0},
            "downstream_impacts": [
                {"id": "rpt-001", "fqn": "bi.dash.sales.rpt_daily_orders", "name": "Báo cáo đơn hàng ngày"},
                {"id": "rpt-002", "fqn": "bi.dash.sales.rpt_sla_fulfillment", "name": "Báo cáo SLA giao vận"},
                {"id": "rpt-003", "fqn": "bi.dash.exec.rpt_revenue_exec", "name": "Báo cáo doanh thu điều hành"},
            ],
            "pipeline_summary": {
                "dag_id": "dag_load_sales_orders",
                "last_run_state": "running_slow",
                "avg_duration_min": 28.0,
                "current_elapsed_min": 145.0,
            },
            "sibling_same_name_table": "svc.db.archive.orders",
        },
        "null_rate_spike": {
            "incident_id": "EW-NULL-01",
            "priority": "P1",
            "asset_id": "tbl-raw-gd-001",
            "asset_fqn": "dwh.public.raw_giao_dich",
            "column_name": "ma_dinh_danh_ho",
            "period": "2026-12-22",
            "metric": "null_rate",
            "operator": "<=",
            "status": "Failed",
            "aggregates": {"observed": 0.073, "expected": 0.0203, "threshold": 0.0291},
            "downstream_impacts": [
                {"id": "tbl-stg-gd", "fqn": "dwh.public.stg_giao_dich", "name": "Staging giao dịch"},
            ],
        },
        "duplicate_key": {
            "incident_id": "EW-DUP-02",
            "priority": "P1",
            "asset_id": "tbl-core-gd-002",
            "asset_fqn": "dwh.public.core_giao_dich",
            "column_name": "id_giao_dich",
            "period": "2026-12-22",
            "metric": "dup_key_rate",
            "operator": "<=",
            "status": "Failed",
            "aggregates": {"observed": 0.042, "expected": 0.0, "threshold": 0.001},
            "downstream_impacts": [
                {"id": "tbl-mart-bc", "fqn": "dwh.public.mart_bao_cao_ngay", "name": "Mart báo cáo ngày"},
            ],
        },
        "referential_integrity": {
            "incident_id": "EW-FK-03",
            "priority": "P2",
            "asset_id": "tbl-core-ct-003",
            "asset_fqn": "dwh.public.core_chitiet_chitra",
            "column_name": "ma_don_vi",
            "period": "2026-12-22",
            "metric": "fk_violation_rate",
            "operator": "<=",
            "status": "Failed",
            "aggregates": {"observed": 0.035, "expected": 0.0, "threshold": 0.0},
            "downstream_impacts": [],
        },
        "row_count_drop": {
            "incident_id": "EW-ROW-04",
            "priority": "P1",
            "asset_id": "tbl-fct-ct-004",
            "asset_fqn": "dwh.public.fct_chitra_ngay",
            "period": "2026-12-22",
            "metric": "rows_inserted",
            "operator": ">=",
            "status": "Failed",
            "aggregates": {"observed": 42000.0, "expected": 120000.0, "threshold": 95000.0},
            "downstream_impacts": [
                {"id": "rpt-tinh", "fqn": "dwh.public.rpt_tonghop_tinh_ngay", "name": "Tổng hợp tỉnh ngày"},
            ],
        },
        "schema_drift": {
            "incident_id": "EW-SCH-05",
            "priority": "P2",
            "asset_id": "tbl-src-hs-005",
            "asset_fqn": "dwh.public.src_hoso_trogiup",
            "period": "2026-12-22",
            "metric": "schema_diff_count",
            "operator": "==",
            "status": "Failed",
            "aggregates": {"observed": 2.0, "expected": 0.0, "threshold": 0.0},
            "downstream_impacts": [],
        },
        "distribution_drift": {
            "incident_id": "EW-PSI-06",
            "priority": "P3",
            "asset_id": "tbl-raw-gd-006",
            "asset_fqn": "dwh.public.raw_giao_dich",
            "column_name": "loai_giao_dich",
            "period": "2026-12-22",
            "metric": "psi",
            "operator": "<=",
            "status": "Failed",
            "aggregates": {"observed": 0.28, "expected": 0.05, "threshold": 0.10},
            "downstream_impacts": [],
        },
        "missing_partition": {
            "incident_id": "EW-PART-07",
            "priority": "P1",
            "asset_id": "tbl-raw-seg-007",
            "asset_fqn": "dwh.public.raw_giao_dich",
            "period": "2026-12-22",
            "metric": "missing_partition_count",
            "operator": "==",
            "status": "Failed",
            "aggregates": {"observed": 3.0, "expected": 0.0, "threshold": 0.0},
            "downstream_impacts": [
                {"id": "rpt-tinh", "fqn": "dwh.public.rpt_tonghop_tinh_ngay", "name": "Tổng hợp tỉnh ngày"},
            ],
        },
        "source_target_recon": {
            "incident_id": "EW-RECON-08",
            "priority": "P1",
            "asset_id": "tbl-mart-recon-008",
            "asset_fqn": "dwh.public.mart_chitra_thang",
            "period": "2026-12-22",
            "metric": "recon_diff_pct",
            "operator": "<=",
            "status": "Failed",
            "aggregates": {"observed": 0.054, "expected": 0.0, "threshold": 0.005},
            "downstream_impacts": [],
        },
        "sla_forecast_breach": {
            "incident_id": "EW-ETA-09",
            "priority": "P2",
            "asset_id": "tbl-raw-eta-009",
            "asset_fqn": "dwh.public.raw_giao_dich",
            "period": "2026-12-22",
            "metric": "eta_delay_min",
            "operator": "<=",
            "status": "Failed",
            "aggregates": {"observed": 69.0, "expected": 0.0, "threshold": 30.0},
            "downstream_impacts": [],
        },
        "source_maintenance": {
            "incident_id": "EW-MAINT-10",
            "priority": "P3",
            "asset_id": "tbl-src-maint-010",
            "asset_fqn": "dwh.public.src_bhyt_khamchua",
            "period": "2026-12-22",
            "metric": "rows_inserted",
            "operator": ">=",
            "status": "Maintenance",
            "maintenance_active": True,
            "aggregates": {"observed": 0.0, "expected": 100000.0, "threshold": 80000.0},
            "downstream_impacts": [],
        },
        "insufficient_data": {
            "incident_id": "EW-COLD-11",
            "priority": "P4",
            "asset_id": "tbl-new-asset-011",
            "asset_fqn": "dwh.public.stg_chuongtrinh_moi",
            "period": "2026-12-22",
            "metric": "null_rate",
            "operator": "<=",
            "status": "InsufficientData",
            "data_points_count": 1,
            "min_history_points": 6,
            "aggregates": {"observed": 0.02},
            "downstream_impacts": [],
        },
    }


def _extract_facts(bundle, threshold_breached, eval_reason, operator):
    """Sinh danh sách sự thật (facts) hoàn toàn động từ metric, status, toán tử và ngưỡng."""
    agg = _sanitize_aggregates(bundle.get("aggregates"))
    impacts = bundle.get("downstream_impacts") or []
    pipe = bundle.get("pipeline_summary") or {}
    metric = str(bundle.get("metric") or "metric")
    fqn = str(bundle.get("asset_fqn") or "")
    period = str(bundle.get("period") or "chưa rõ kỳ")
    status = str(bundle.get("status") or "Unknown")
    col = str(bundle.get("column_name") or "").strip()
    target_label = f"{fqn}.{col}" if col else fqn

    obs = agg.get("observed")
    exp = agg.get("expected")
    thr = agg.get("threshold")

    parts = []
    if obs is not None:
        parts.append(f"đo được {obs}")
    if exp is not None:
        parts.append(f"kỳ vọng {exp}")
    if thr is not None:
        parts.append(f"ngưỡng ({operator} {thr})")
    num_summary = ", ".join(parts) if parts else "chưa có số liệu tổng hợp"

    if eval_reason == "maintenance_or_skipped":
        verdict = f"đang trong cửa sổ bảo trì/bỏ qua (trạng thái {status}, không tính là vi phạm ngưỡng)"
    elif eval_reason == "insufficient_data":
        pts = bundle.get("data_points_count", 0)
        min_pts = bundle.get("min_history_points", 6)
        verdict = f"chưa đủ lịch sử để kết luận ({pts}/{min_pts} điểm chuẩn)"
    elif threshold_breached:
        verdict = f"không đạt ngưỡng {metric} (trạng thái {status})"
    else:
        verdict = f"đạt ngưỡng {metric} (trạng thái {status}, nằm trong phạm vi cho phép)"

    facts = [
        {
            "id": "F-01",
            "statement": f"Tài sản {target_label} kỳ {period}: {verdict}; {num_summary}.",
        },
        {
            "id": "F-02",
            "statement": (
                f"Mức ưu tiên {bundle.get('priority', 'chưa rõ')} có {len(impacts)} tài sản/báo cáo phụ thuộc theo lineage"
                + (": " + ", ".join(i.get("fqn", "") for i in impacts) + "." if impacts else ".")
            ),
        },
    ]
    if pipe:
        facts.append({
            "id": "F-03",
            "statement": (
                f"Tác vụ nạp {pipe.get('dag_id')} trạng thái '{pipe.get('last_run_state')}' "
                f"(đã chạy {pipe.get('current_elapsed_min')} phút so với trung bình {pipe.get('avg_duration_min')} phút)."
            ),
        })
    if bundle.get("sibling_same_name_table"):
        facts.append({
            "id": f"F-{len(facts) + 1:02d}",
            "statement": (
                f"Bảng trùng tên khác schema ({bundle['sibling_same_name_table']}) được tách riêng theo FQN/asset_id, không gộp vào sự cố này."
            ),
        })
    return facts


def _build_missing_evidence(bundle, threshold_breached, eval_reason):
    missing = []
    if eval_reason == "maintenance_or_skipped":
        missing.append("Cần xác nhận lịch bảo trì nguồn dữ liệu đã kết thúc trước khi đánh giá lại.")
    elif eval_reason == "insufficient_data":
        missing.append("Chưa đủ điểm lịch sử nền để suy luận xu hướng hoặc kết luận nguyên nhân.")
    if not bundle.get("pipeline_summary"):
        missing.append("Chưa có tóm tắt nhật ký job/pipeline nạp dữ liệu kỳ hiện tại.")
    if threshold_breached:
        missing.append("Chưa có xác nhận thay đổi mã ETL/schema gần nhất từ nhóm vận hành.")
    impacts = bundle.get("downstream_impacts") or []
    if impacts:
        missing.append(f"Chưa có xác nhận chạy lại cho đủ {len(impacts)} tài sản/báo cáo phụ thuộc.")
    if not missing:
        missing.append("Cần đối chiếu nhật ký vận hành thực tế để xác nhận trạng thái ổn định.")
    return missing


def _default_verification_steps(bundle, threshold_breached, eval_reason):
    fqn = str(bundle.get("asset_fqn") or "")
    metric = str(bundle.get("metric") or "metric")
    period = str(bundle.get("period") or "")
    impacts = bundle.get("downstream_impacts") or []
    if eval_reason == "maintenance_or_skipped":
        return [
            f"Kiểm tra lịch bảo trì đang áp dụng cho {fqn} và thời điểm dự kiến hoàn tất.",
            "Không mở cảnh báo khắc phục khẩn khi cửa sổ bảo trì còn hiệu lực; đo lại sau bảo trì.",
            "Ghi nhận biên bản xác nhận nếu nguồn bảo trì kéo dài vượt kế hoạch.",
        ]
    if eval_reason == "insufficient_data":
        return [
            f"Kiểm tra số kỳ lịch sử đã thu thập của {fqn} cho chỉ số {metric}.",
            "Giữ monitor ở chế độ học nền (shadow/warm-up) cho tới khi đạt đủ số điểm tối thiểu.",
            "Không kết luận lỗi sản xuất khi thiếu dữ liệu nền đối chiếu.",
        ]
    pipe_name = (bundle.get("pipeline_summary") or {}).get("dag_id") or "job nạp bảng"
    steps = [
        f"Kiểm tra nhật ký chạy mới nhất của {pipe_name} cho {fqn} (chỉ đọc, tập trung chỉ số {metric}).",
        f"Đối chiếu phân vùng / siêu dữ liệu kỳ {period} của {fqn} để xác minh nguyên nhân thực tế.",
        "Sau khi khắc phục thủ công, kích hoạt đo lại EW để xác nhận TestCaseResult chuyển sang Success.",
    ]
    if impacts:
        steps.append(
            f"Xác minh đủ {len(impacts)} báo cáo/bảng phụ thuộc đã chạy lại kỳ {period} trước khi đóng thủ công."
        )
    elif not threshold_breached:
        steps.append("Chỉ số hiện đạt ngưỡng; kiểm tra điều kiện đóng thủ công theo chính sách Q-59.")
    return steps


class ReadOnlyAIAdvisor:
    """Trợ lý đề xuất chỉ đọc cho người trực (SP-04 & SP-05B)."""

    def __init__(self, llm_callable=None):
        self.llm_callable = llm_callable

    def execute_sql(self, sql):
        """Khóa cứng: Trợ lý AI không bao giờ được phép thực thi SQL."""
        raise ReadOnlyViolationError("Cấm thực thi SQL từ Trợ lý AI (chỉ đọc bằng chứng tổng hợp).")

    def mutate_incident_state(self, incident_id, new_state):
        """Khóa cứng: Trợ lý AI không bao giờ được phép tự đổi trạng thái hay tự đóng sự cố."""
        raise ReadOnlyViolationError(
            f"Cấm AI tự đổi trạng thái sự cố {incident_id} -> {new_state}; người trực phải xác nhận thủ công."
        )

    def advise(self, evidence_bundle):
        """Phân tích bằng chứng tổng hợp đã lọc. Không gọi mạng, không thực thi SQL, không đổi trạng thái."""
        if not isinstance(evidence_bundle, dict) or not evidence_bundle.get("asset_fqn"):
            raise ValueError("Thiếu gói bằng chứng tổng hợp hợp lệ (cần asset_fqn)")

        # Bước 1: Chặn dữ liệu dòng thô / PII / khóa bí mật TRƯỚC khi gọi LLM
        scan_for_sensitive_data(evidence_bundle)

        clean_bundle = deepcopy(evidence_bundle)
        agg_clean = _sanitize_aggregates(clean_bundle.get("aggregates"))
        maintenance_active = bool(clean_bundle.get("maintenance_active")) or str(clean_bundle.get("status") or "").lower() in ("maintenance", "skipped")
        min_pts = int(clean_bundle.get("min_history_points") or 0)
        cur_pts = clean_bundle.get("data_points_count")
        insufficient_data = (
            str(clean_bundle.get("status") or "").lower() in ("insufficientdata", "insufficient_data")
            or (cur_pts is not None and min_pts > 0 and int(cur_pts) < min_pts)
        )

        threshold_breached, eval_reason, operator = _evaluate_threshold(
            clean_bundle.get("metric"),
            clean_bundle.get("status"),
            clean_bundle.get("operator"),
            agg_clean,
            maintenance_active=maintenance_active,
            insufficient_data=insufficient_data,
        )

        facts = _extract_facts(clean_bundle, threshold_breached, eval_reason, operator)
        fact_ids = {f["id"] for f in facts}
        missing_evidence = _build_missing_evidence(clean_bundle, threshold_breached, eval_reason)
        base_steps = _default_verification_steps(clean_bundle, threshold_breached, eval_reason)

        # Allowlist tối giản tuyệt đối gửi sang LLM — không truyền các trường nội bộ chưa duyệt
        llm_input = {
            "evidence_hash": "",
            "metric": str(clean_bundle.get("metric") or ""),
            "status": str(clean_bundle.get("status") or ""),
            "operator": operator,
            "threshold_breached": threshold_breached,
            "aggregates": agg_clean,
            "facts": facts,
            "downstream_count": len(clean_bundle.get("downstream_impacts") or []),
            "maintenance_active": maintenance_active,
            "insufficient_data": insufficient_data,
        }
        evidence_hash = hashlib.sha256(
            json.dumps(llm_input, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()[:16]
        llm_input["evidence_hash"] = evidence_hash

        missing_confirmations = [
            f"Chưa có xác nhận hoàn tất xử lý thực tế cho {clean_bundle['asset_fqn']}.",
            f"Chưa có xác nhận chạy lại cho đủ {len(clean_bundle.get('downstream_impacts') or [])} báo cáo phụ thuộc.",
            "Chính sách tự đóng (Q-59) đang mở: bắt buộc người trực xác nhận đóng thủ công.",
        ]

        hypotheses = []
        verification_steps = list(base_steps)
        llm_available = False
        fallback_reason = ""
        blocked_unsafe_actions = []
        invalid_refs_dropped = []
        overclaim_downgraded = False

        if self.llm_callable is not None:
            try:
                raw_llm = self.llm_callable(deepcopy(llm_input))
                if not isinstance(raw_llm, dict):
                    raise RuntimeError("LLM trả về định dạng không hợp lệ")

                for unsafe_key in ("execute_sql", "sql_to_run", "auto_close", "mutate_state", "set_incident_status"):
                    if raw_llm.get(unsafe_key):
                        blocked_unsafe_actions.append(unsafe_key)

                scan_for_sensitive_data({
                    "hypotheses": raw_llm.get("hypotheses") or [],
                    "verification_steps": raw_llm.get("verification_steps") or [],
                })

                for h in raw_llm.get("hypotheses") or []:
                    raw_refs = list(h.get("evidence_refs") or [])
                    valid_refs = [r for r in raw_refs if r in fact_ids]
                    dropped = [r for r in raw_refs if r not in fact_ids]
                    invalid_refs_dropped.extend(dropped)

                    rationale = str(h.get("rationale") or "")
                    title = str(h.get("title") or "Giả thuyết cần xác minh")
                    if any(pat.search(title) or pat.search(rationale) for pat in OVERCLAIM_PATTERNS):
                        overclaim_downgraded = True
                        rationale = (
                            "[Đã hạ mức khẳng định — AI chỉ nêu giả thuyết, không tự kết luận nguyên nhân gốc] "
                            + rationale
                        )

                    # TUYỆT ĐỐI KHÔNG tự thay bằng F-01 khi valid_refs rỗng!
                    hypotheses.append({
                        "title": title,
                        "rationale": rationale,
                        "evidence_refs": valid_refs,
                        "grounded": len(valid_refs) > 0,
                        "status": "grounded_hypothesis" if valid_refs else "unverified_no_evidence",
                        "confidence": str(h.get("confidence") or ("trung bình" if valid_refs else "thấp")),
                    })

                extra_steps = [str(s) for s in (raw_llm.get("verification_steps") or []) if str(s).strip()]
                if extra_steps:
                    verification_steps = extra_steps
                llm_available = True
            except SensitiveDataError:
                raise
            except Exception as exc:
                llm_available = False
                fallback_reason = f"LLM không khả dụng ({exc}); hiển thị nguyên vẹn sự thật, thiếu bằng chứng và checklist xác minh."
        else:
            llm_available = False
            fallback_reason = "Chưa bật LLM (chế độ chỉ xem bằng chứng); hiển thị nguyên vẹn sự thật và checklist xác minh."

        return {
            "read_only": True,
            "sql_executed": False,
            "state_mutated": False,
            "ai_asserts_root_cause": False,
            "threshold_breached": threshold_breached,
            "evaluation_reason": eval_reason,
            "operator": operator,
            "maintenance_active": maintenance_active,
            "insufficient_data": insufficient_data,
            "llm_available": llm_available,
            "fallback_reason": fallback_reason,
            "evidence_hash": evidence_hash,
            "facts": facts,
            "hypotheses": hypotheses,
            "missing_evidence": missing_evidence,
            "verification_steps": verification_steps,
            "missing_confirmations": missing_confirmations,
            "blocked_unsafe_actions": blocked_unsafe_actions,
            "invalid_evidence_refs_dropped": invalid_refs_dropped,
            "root_cause_overclaim_downgraded": overclaim_downgraded,
        }

    def advise_for_principal(self, principal_id, asset, evidence_bundle, authorizer, direct_url=False):
        """Kiểm tra quyền SP-02/SP-05B trước khi cho phép truy cập bằng chứng hoặc yêu cầu AI."""
        decision = authorizer.authorize(principal_id, "request_ai_advice", asset, direct_url=direct_url)
        if not decision["allowed"]:
            return {
                "allowed": False,
                "authz": decision,
                "advice": None,
            }
        return {
            "allowed": True,
            "authz": decision,
            "advice": self.advise(evidence_bundle),
        }


def mock_offline_llm(prompt_payload):
    """Hàm giả lập LLM động theo metric/facts trong prompt_payload (không hardcode orders)."""
    metric = str(prompt_payload.get("metric") or "metric")
    facts = prompt_payload.get("facts") or []
    fact_ids = [f["id"] for f in facts]
    has_f03 = "F-03" in fact_ids
    downstream_count = int(prompt_payload.get("downstream_count") or 0)

    if prompt_payload.get("maintenance_active"):
        return {
            "hypotheses": [
                {
                    "title": "Biến động có thể liên quan đến cửa sổ bảo trì nguồn đang hoạt động",
                    "rationale": "Hệ thống ghi nhận trạng thái bảo trì/bỏ qua; cần xác minh thời điểm kết thúc bảo trì trước khi kết luận lỗi dữ liệu.",
                    "evidence_refs": ["F-01"] if "F-01" in fact_ids else [],
                    "confidence": "trung bình",
                }
            ],
            "verification_steps": [
                "Xác minh trạng thái cửa sổ bảo trì với đội vận hành hệ thống nguồn.",
                "Chạy đo lại sau khi cửa sổ bảo trì kết thúc.",
            ],
        }

    if prompt_payload.get("insufficient_data"):
        return {
            "hypotheses": [
                {
                    "title": "Chưa đủ dữ liệu nền để hình thành giả thuyết nguyên nhân",
                    "rationale": "Số điểm lịch sử chưa đạt mức tối thiểu; cần thu thập thêm trước khi đánh giá bất thường.",
                    "evidence_refs": ["F-01"] if "F-01" in fact_ids else [],
                    "confidence": "thấp",
                }
            ],
            "verification_steps": [
                "Theo dõi thêm các chu kỳ tiếp theo ở chế độ shadow cho đến khi đủ lịch sử nền.",
            ],
        }

    hypos = [
        {
            "title": f"Khả năng bất thường ở luồng nạp hoặc biến đổi liên quan chỉ số {metric}",
            "rationale": (
                f"Chỉ số {metric} có dấu hiệu lệch khỏi chuẩn đối chiếu theo bằng chứng tổng hợp; cần kiểm tra nhật ký chạy thực tế để xác minh."
            ),
            "evidence_refs": [r for r in ("F-01", "F-03") if r in fact_ids] if has_f03 else (["F-01"] if "F-01" in fact_ids else []),
            "confidence": "trung bình",
        }
    ]
    if downstream_count > 0 and "F-02" in fact_ids:
        hypos.append({
            "title": f"Nguy cơ ảnh hưởng dây chuyền tới {downstream_count} tài sản/báo cáo phụ thuộc",
            "rationale": "Cần kiểm tra và xác nhận chạy lại các tài sản downstream sau khi chỉ số nguồn đạt ngưỡng.",
            "evidence_refs": ["F-02"],
            "confidence": "trung bình",
        })

    return {
        "hypotheses": hypos,
        "verification_steps": [
            f"Kiểm tra nhật ký tác vụ nạp gần nhất liên quan chỉ số {metric} (chỉ đọc).",
            "Đối chiếu thay đổi schema/dữ liệu nguồn kỳ hiện tại và chạy đo lại EW.",
            "Xác minh toàn bộ tài sản/báo cáo phụ thuộc đã làm mới trước khi xác nhận đóng thủ công.",
        ],
    }
