"""SP-M04: Danh mục cảnh báo dùng chung & cấu trúc tóm tắt sự cố chuẩn cho người vận hành.

Đảm bảo:
- Chỉ dùng thư viện chuẩn Python (R-01).
- Không chứa PII thô, dữ liệu dòng thô hoặc bí mật (R-24, R-25).
- Không tự dựng nguyên nhân gốc khi thiếu bằng chứng.
- Không tự thực thi hành động khắc phục (approval_required luôn bằng True).
"""
import json
import pathlib
import re

CATALOG_PATH = pathlib.Path(__file__).resolve().parent / "config" / "dq_scenario_catalog.json"

REQUIRED_CATALOG_FIELDS = (
    "alert_code",
    "dq_dimension",
    "name_vi",
    "description_vi",
    "business_definition",
    "business_impact",
    "required_metrics",
    "optional_metrics",
    "detection_type",
    "detector",
    "applicability",
    "aggregation_level",
    "evaluation_frequency",
    "baseline_requirement",
    "threshold_source",
    "severity_policy",
    "tier_policy",
    "consecutive_policy",
    "maintenance_policy",
    "holiday_policy",
    "grace_period",
    "owner_resolution",
    "lineage_policy",
    "notification_policy",
    "recovery_condition",
    "evidence_template",
    "investigation_steps",
    "suggested_remediation",
    "openmetadata_mapping",
    "enabled",
    "version",
)

VALID_DETECTION_TYPES = frozenset({
    "PREVENTIVE",
    "PREDICTIVE",
    "EARLY_DETECTION",
    "DETECTIVE",
    "RECOVERY",
})

ALL_16_DQ_DIMENSIONS = (
    "DQ-01", "DQ-02", "DQ-03", "DQ-04",
    "DQ-05", "DQ-06", "DQ-07", "DQ-08",
    "DQ-09", "DQ-10", "DQ-11", "DQ-12",
    "DQ-13", "DQ-14", "DQ-15", "DQ-16",
)

_FORBIDDEN_KEY_RE = re.compile(
    r"(password|passwd|secret|api_key|access_token|private_key|raw_rows|sample_rows|ssn|cccd|so_dinh_danh_raw|email_raw|phone_raw)",
    re.IGNORECASE,
)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_SECRET_VAL_RE = re.compile(r"(AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|Bearer\s+[A-Za-z0-9._-]{16,})")
_VN_PHONE_RE = re.compile(r"(?<!\d)(0[35789]\d{8})(?!\d)")
_CCCD_RE = re.compile(r"(?<!\d)(\d{12})(?!\d)")


class OperatorSummarySafetyError(ValueError):
    """Phát sinh khi payload tóm tắt sự cố chứa PII, raw row hoặc secret cấm."""


def _scan_forbidden(obj, path="root"):
    """Quét đệ quy cấm secret, raw_rows và PII thô trước khi xuất tóm tắt vận hành."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k)
            if _FORBIDDEN_KEY_RE.search(ks):
                raise OperatorSummarySafetyError(f"Cấm trường nhạy cảm/raw data tại {path}.{ks}")
            _scan_forbidden(v, f"{path}.{ks}")
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            _scan_forbidden(item, f"{path}[{idx}]")
    elif isinstance(obj, str):
        if _SECRET_VAL_RE.search(obj):
            raise OperatorSummarySafetyError(f"Phát hiện chuỗi nghi secret tại {path}")
        if _EMAIL_RE.search(obj):
            raise OperatorSummarySafetyError(f"Phát hiện email PII thô tại {path}")
        if _VN_PHONE_RE.search(obj):
            raise OperatorSummarySafetyError(f"Phát hiện số điện thoại PII thô tại {path}")
        # Cho phép mã số tổng hợp/timestamp dài nhưng chặn rõ khi đi kèm ngữ cảnh CCCD/định danh
        if _CCCD_RE.search(obj) and any(tok in obj.lower() for tok in ("cccd", "cmnd", "dinh_danh", "citizen")):
            raise OperatorSummarySafetyError(f"Phát hiện số CCCD PII thô tại {path}")


def load_scenario_catalog(path=None):
    """Đọc danh mục cảnh báo chuẩn dùng chung (chỉ đọc, không cạnh tranh policy/defaults)."""
    p = pathlib.Path(path) if path else CATALOG_PATH
    return json.loads(p.read_text(encoding="utf-8"))


def validate_scenario_catalog(catalog):
    """Kiểm tra toàn vẹn danh mục cảnh báo theo chuẩn SP-M04 Mục 7."""
    errors = []
    if not isinstance(catalog, dict) or not isinstance(catalog.get("templates"), list):
        return ["Danh mục phải là dict chứa danh sách 'templates'"]
    seen_codes = set()
    covered_dims = set()
    for idx, tpl in enumerate(catalog["templates"]):
        if not isinstance(tpl, dict):
            errors.append(f"template[{idx}] không phải dict")
            continue
        for fld in REQUIRED_CATALOG_FIELDS:
            if fld not in tpl:
                errors.append(f"template[{idx}] ({tpl.get('alert_code', '?')}) thiếu trường '{fld}'")
        code = tpl.get("alert_code")
        if code in seen_codes:
            errors.append(f"Trùng alert_code: {code}")
        seen_codes.add(code)
        dim = tpl.get("dq_dimension")
        if dim not in ALL_16_DQ_DIMENSIONS:
            errors.append(f"{code}: dq_dimension không hợp lệ '{dim}'")
        else:
            covered_dims.add(dim)
        dtype = tpl.get("detection_type")
        if dtype not in VALID_DETECTION_TYPES:
            errors.append(f"{code}: detection_type không hợp lệ '{dtype}'")
        if tpl.get("enabled") is not False:
            errors.append(f"{code}: template mặc định phải có enabled=false để triển khai an toàn")
    missing_dims = sorted(set(ALL_16_DQ_DIMENSIONS) - covered_dims)
    if missing_dims:
        errors.append(f"Thiếu template cho các nhóm DQ: {missing_dims}")
    return errors


def build_operator_incident_summary(
    *,
    incident_id,
    business_domain,
    asset,
    dq_dimension,
    title,
    priority,
    observed_value,
    expected_range=None,
    deviation_pct=None,
    confidence="MEDIUM",
    detection_type="DETECTIVE",
    business_impact=None,
    root_cause_candidates=None,
    responsible_team="Chưa xác định",
    suggested_actions=None,
    recovery_conditions=None,
    openmetadata_refs=None,
    evidence=None,
    extra_metadata=None,
):
    """Chuẩn hóa đầu ra sự cố tiếng Việt cho UI, OpenMetadata và AI Advisor (SP-M04 Mục 8)."""
    if detection_type not in VALID_DETECTION_TYPES:
        raise ValueError(f"detection_type không hợp lệ: {detection_type}")
    if priority not in ("P1", "P2", "P3", "P4"):
        raise ValueError(f"priority không hợp lệ: {priority}")
    if confidence not in ("HIGH", "MEDIUM", "LOW", "INSUFFICIENT"):
        raise ValueError(f"confidence không hợp lệ: {confidence}")

    if extra_metadata is not None:
        _scan_forbidden(extra_metadata, "extra_metadata")

    clean_causes = []
    for cand in (root_cause_candidates or []):
        ev = list(cand.get("evidence") or [])
        cand_conf = str(cand.get("confidence") or "LOW").upper()
        # Nguyên tắc SP-M04: không tự khẳng định nguyên nhân gốc khi chưa có bằng chứng
        if not ev:
            cand_conf = "LOW"
            cause_note = str(cand.get("cause") or "Chưa đủ bằng chứng xác định nguyên nhân gốc")
            clean_causes.append({
                "cause": cause_note,
                "confidence": cand_conf,
                "evidence": [],
                "status": "UNVERIFIED_HYPOTHESIS",
            })
        else:
            clean_causes.append({
                "cause": str(cand.get("cause") or ""),
                "confidence": cand_conf if cand_conf in ("HIGH", "MEDIUM", "LOW") else "MEDIUM",
                "evidence": ev,
                "status": str(cand.get("status") or "ROOT_CAUSE_CANDIDATE"),
            })

    summary = {
        "incident_id": str(incident_id),
        "business_domain": str(business_domain),
        "asset": str(asset),
        "dq_dimension": str(dq_dimension),
        "title": str(title),
        "priority": str(priority),
        "observed_value": observed_value,
        "expected_range": list(expected_range) if expected_range is not None else None,
        "deviation_pct": round(float(deviation_pct), 4) if deviation_pct is not None else None,
        "confidence": str(confidence),
        "detection_type": str(detection_type),
        "business_impact": [str(x) for x in (business_impact or [])],
        "root_cause_candidates": clean_causes,
        "responsible_team": str(responsible_team or "Chưa xác định"),
        "suggested_actions": [str(x) for x in (suggested_actions or [])],
        "recovery_conditions": [str(x) for x in (recovery_conditions or [])],
        "evidence": list(evidence or []),
        "approval_required": True,  # Bắt buộc duyệt thủ công, không tự thực thi khắc phục
        "auto_remediation_executed": False,
        "openmetadata_refs": dict(openmetadata_refs or {}),
    }
    _scan_forbidden(summary, "summary")
    return summary
