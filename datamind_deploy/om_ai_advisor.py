"""SP-04 (Offline): Trợ lý AI chỉ đọc trên bằng chứng tổng hợp đã lọc.

Ràng buộc bắt buộc theo docs/SP01_OM_OFFLINE.md:
- CHỈ đọc bằng chứng tổng hợp đã lọc (aggregates, lineage impacts, metadata); từ chối dữ liệu dòng thô / PII / bí mật.
- KHÔNG BAO GIỜ thực thi SQL và KHÔNG BAO GIỜ tự đổi trạng thái sự cố / tự đóng sự cố.
- Tách bạch rõ Sự thật (facts) với Giả thuyết (hypotheses + evidence_refs) và Bước xác minh thủ công.
- Khi mất LLM (timeout / lỗi / không cấu hình), người trực VẪN xem đầy đủ sự thật và bước xác minh.
"""
from copy import deepcopy
import hashlib
import json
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
    ("vietnam_cccd_12_digits", re.compile(r"(?<!\d)\d{12}(?!\d)")),
    ("email_address", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("vietnam_phone", re.compile(r"(?<!\d)(?:\+84|0)(?:3|5|7|8|9)\d{8}(?!\d)")),
    ("jwt_or_bearer", re.compile(r"\bBearer\s+[A-Za-z0-9._-]{10,}|\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("mutating_sql", re.compile(r"\b(?:INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|DROP\s+TABLE|TRUNCATE\s+TABLE)\b", re.IGNORECASE)),
)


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


def build_default_evidence_bundle():
    """Bằng chứng tổng hợp giả lập khớp tình huống nghiệm thu SP-01..SP-05."""
    return {
        "incident_id": "EW-241",
        "priority": "P1",
        "asset_id": "tbl-sales-orders-001",
        "asset_fqn": "svc.db.sales.orders",
        "period": "2026-12-22",
        "metric": "freshness_delay_min",
        "status": "Failed",
        "aggregates": {
            "observed": 145.0,
            "expected": 30.0,
            "threshold": 45.0,
        },
        "owners": [
            {"id": "team-ops-001", "type": "team", "name": "Ops"},
            {"id": "user-lan-002", "type": "user", "name": "Lan"},
        ],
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
    }


def _extract_facts(bundle):
    agg = bundle.get("aggregates") or {}
    impacts = bundle.get("downstream_impacts") or []
    pipe = bundle.get("pipeline_summary") or {}
    facts = [
        {
            "id": "F-01",
            "statement": (
                f"Bảng gốc {bundle.get('asset_fqn')} kỳ {bundle.get('period')} vượt ngưỡng "
                f"{bundle.get('metric')}: đo được {agg.get('observed')} (kỳ vọng {agg.get('expected')}, ngưỡng {agg.get('threshold')})."
            ),
        },
        {
            "id": "F-02",
            "statement": (
                f"Mức ưu tiên {bundle.get('priority')} ảnh hưởng trực tiếp tới {len(impacts)} báo cáo phụ thuộc: "
                + ", ".join(i.get("fqn", "") for i in impacts)
                + "."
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
            "id": "F-04",
            "statement": (
                f"Bảng trùng tên khác schema ({bundle['sibling_same_name_table']}) được tách riêng theo FQN/asset_id, không gộp vào sự cố này."
            ),
        })
    return facts


def _default_verification_steps(bundle):
    impacts = bundle.get("downstream_impacts") or []
    pipe_name = (bundle.get("pipeline_summary") or {}).get("dag_id") or "job nạp bảng"
    steps = [
        f"Kiểm tra nhật ký chạy mới nhất của {pipe_name} cho bảng {bundle.get('asset_fqn')} (chỉ đọc).",
        "Đối chiếu dấu thời gian phân vùng (partition) gần nhất trên kho dữ liệu xem batch đã hoàn tất chưa.",
        "Sau khi khắc phục thủ công, kích hoạt đo lại chỉ số EW và kiểm tra kết quả Success đã ghi nhận.",
        f"Xác minh cả {len(impacts)} báo cáo phụ thuộc đã chạy lại và cập nhật dữ liệu kỳ {bundle.get('period')} trước khi đóng sự cố thủ công.",
    ]
    return steps


class ReadOnlyAIAdvisor:
    """Trợ lý đề xuất chỉ đọc cho người trực (SP-04).

    llm_callable(prompt_payload) -> dict | None (tùy chọn, dùng mock trong offline).
    """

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
        evidence_hash = hashlib.sha256(
            json.dumps(clean_bundle, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()[:16]

        facts = _extract_facts(clean_bundle)
        fact_ids = {f["id"] for f in facts}
        base_steps = _default_verification_steps(clean_bundle)
        missing_confirmations = [
            f"Chưa có xác nhận hoàn tất batch nạp cho {clean_bundle['asset_fqn']}.",
            f"Chưa có xác nhận chạy lại cho đủ {len(clean_bundle.get('downstream_impacts') or [])} báo cáo phụ thuộc.",
            "Chính sách tự đóng (Q-59) đang mở: bắt buộc người trực xác nhận đóng thủ công.",
        ]

        hypotheses = []
        verification_steps = list(base_steps)
        llm_available = False
        fallback_reason = ""
        blocked_unsafe_actions = []

        if self.llm_callable is not None:
            try:
                raw_llm = self.llm_callable({
                    "evidence_hash": evidence_hash,
                    "facts": facts,
                    "aggregates": clean_bundle.get("aggregates") or {},
                    "downstream_count": len(clean_bundle.get("downstream_impacts") or []),
                })
                if not isinstance(raw_llm, dict):
                    raise RuntimeError("LLM trả về định dạng không hợp lệ")

                # Chặn mọi nỗ lực từ đầu ra LLM đòi thực thi SQL hoặc tự đóng sự cố
                for unsafe_key in ("execute_sql", "sql_to_run", "auto_close", "mutate_state", "set_incident_status"):
                    if raw_llm.get(unsafe_key):
                        blocked_unsafe_actions.append(unsafe_key)

                # Quét lại đầu ra LLM để chắc chắn không rò rỉ mẫu nhạy cảm
                scan_for_sensitive_data({
                    "hypotheses": raw_llm.get("hypotheses") or [],
                    "verification_steps": raw_llm.get("verification_steps") or [],
                })

                for h in raw_llm.get("hypotheses") or []:
                    refs = [r for r in (h.get("evidence_refs") or []) if r in fact_ids]
                    if not refs:
                        refs = ["F-01"]
                    hypotheses.append({
                        "title": str(h.get("title") or "Giả thuyết chưa đặt tên"),
                        "rationale": str(h.get("rationale") or ""),
                        "evidence_refs": refs,
                        "confidence": str(h.get("confidence") or "trung bình"),
                    })
                extra_steps = [str(s) for s in (raw_llm.get("verification_steps") or []) if str(s).strip()]
                if extra_steps:
                    verification_steps = extra_steps
                llm_available = True
            except SensitiveDataError:
                raise
            except Exception as exc:
                llm_available = False
                fallback_reason = f"LLM không khả dụng ({exc}); hiển thị nguyên vẹn sự thật và checklist xác minh."
        else:
            llm_available = False
            fallback_reason = "Chưa bật LLM (chế độ chỉ xem bằng chứng); hiển thị nguyên vẹn sự thật và checklist xác minh."

        return {
            "read_only": True,
            "sql_executed": False,
            "state_mutated": False,
            "llm_available": llm_available,
            "fallback_reason": fallback_reason,
            "evidence_hash": evidence_hash,
            "facts": facts,
            "hypotheses": hypotheses,
            "verification_steps": verification_steps,
            "missing_confirmations": missing_confirmations,
            "blocked_unsafe_actions": blocked_unsafe_actions,
        }

    def advise_for_principal(self, principal_id, asset, evidence_bundle, authorizer, direct_url=False):
        """Kiểm tra quyền SP-02 trước khi cho phép truy cập bằng chứng hoặc yêu cầu AI."""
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
    """Hàm giả lập LLM cục bộ cho SP-04/SP-05 (không gọi mạng, không cần API key)."""
    return {
        "hypotheses": [
            {
                "title": "Nghẽn tác vụ nạp nguồn dag_load_sales_orders làm trễ phân vùng ngày",
                "rationale": "Thời gian chạy hiện tại 145 phút gấp ~5.2 lần trung bình 28 phút và trùng khớp trực tiếp độ trễ 145 phút của bảng svc.db.sales.orders.",
                "evidence_refs": ["F-01", "F-03"],
                "confidence": "cao",
            },
            {
                "title": "Lan truyền trễ dây chuyền tới 3 báo cáo phụ thuộc",
                "rationale": "Cả 3 dashboard bán hàng và điều hành phụ thuộc trực tiếp vào bảng gốc; cần xác nhận chạy lại sau khi bảng gốc đạt ngưỡng.",
                "evidence_refs": ["F-02"],
                "confidence": "cao",
            },
        ],
        "verification_steps": [
            "Mở nhật ký dag_load_sales_orders (chỉ đọc) kiểm tra tác vụ đang chờ khóa hay thiếu tài nguyên.",
            "Kiểm tra mốc cập nhật phân vùng kỳ 2026-12-22 trên svc.db.sales.orders sau khi batch chạy xong.",
            "Kích hoạt đo lại EW để xác nhận trạng thái TestCaseResult chuyển sang Success (<= 45 phút).",
            "Xác minh cả 3 báo cáo (rpt_daily_orders, rpt_sla_fulfillment, rpt_revenue_exec) đã làm mới trước khi xác nhận đóng thủ công.",
        ],
    }
