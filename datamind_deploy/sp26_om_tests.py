"""DEC-78: đọc test case, kết quả và profile có sẵn ở OpenMetadata để không đo lại thứ OpenMetadata đã đo.

Chỉ đọc. Không lấy `failedRowsSample` và bỏ `sampleData` ngay khi nhận vì đó là dòng dữ liệu thô (R-25).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
from typing import Any
import urllib.error
import urllib.parse

import openmetadata_adapter as om_adapter

log = logging.getLogger(__name__)
TZ_VN = timezone(timedelta(hours=7))
OWN_DEFINITION = "dqEarlyWarningMonitor"  # DEC-85: mô tả có thể bị sửa ở OpenMetadata, loại test thì không
FIELDS = "testDefinition,testSuite,testCaseResult"

# Tên test definition chuẩn của OpenMetadata -> nhóm chất lượng của EW; so theo thứ tự, mẫu cụ thể đứng trước
_BY_DEFINITION = (
    ("tablerow", "DQ-02"), ("tablediff", "DQ-11"), ("fresh", "DQ-01"), ("tablecolumn", "DQ-09"),
    ("notnull", "DQ-03"), ("missingcount", "DQ-03"), ("unique", "DQ-04"),
    ("columnvaluemean", "DQ-08"), ("columnvaluemedian", "DQ-08"), ("columnvaluestddev", "DQ-08"),
)
_BY_DIMENSION = {"completeness": "DQ-03", "uniqueness": "DQ-04", "validity": "DQ-05", "accuracy": "DQ-05",
                 "consistency": "DQ-06", "integrity": "DQ-07",
                 "timeliness": "DQ-01", "freshness": "DQ-01"}  # OpenMetadata chưa có sẵn chiều kịp thời; người dùng tự khai báo
STATUS = {"success": "PASS", "failed": "FAIL", "aborted": "UNAVAILABLE", "queued": "NOT_RUN"}


def dq_of(definition: str, dimension: Any = "") -> str:
    """OpenMetadata 2.x trả chiều chất lượng là object. Chiều gán ngay trên test case được ưu tiên hơn loại test."""
    own = isinstance(dimension, dict) and not dimension.get("inherited")
    dimension = str((dimension.get("name") if isinstance(dimension, dict) else dimension) or "")
    if own and dimension.lower() in _BY_DIMENSION:
        return _BY_DIMENSION[dimension.lower()]
    low = definition.lower()
    return next((dq for key, dq in _BY_DEFINITION if key in low), None) or _BY_DIMENSION.get(dimension.lower(), "DQ-05")


def normalize(tc: dict[str, Any]) -> dict[str, Any] | None:
    """Một test case ở dạng gọn; None khi không gắn với bảng hoặc do chính EW đẩy sang (tránh vòng lặp)."""
    link = str(tc.get("entityLink") or "")
    if "::table::" not in link or tc.get("deleted") or str(tc.get("description") or "").startswith("dq_ew "):
        return None
    if (tc.get("testDefinition") or {}).get("name") == OWN_DEFINITION:
        return None
    table, _, rest = link.split("::table::", 1)[1].rstrip(">").partition("::")
    tdef = tc.get("testDefinition") or {}
    definition = str(tdef.get("name") or tdef.get("fullyQualifiedName") or "")
    suite = tc.get("testSuite") or {}
    res = tc.get("testCaseResult") or {}
    ts = res.get("timestamp")
    return {
        "monitor_id": f"OM-{tc.get('id')}", "fqn": str(tc.get("fullyQualifiedName") or tc.get("name") or ""),
        "name": str(tc.get("displayName") or tc.get("name") or ""), "asset_fqn": table,
        "column_name": rest.partition("columns::")[2], "definition": str(tdef.get("displayName") or definition), "definition_name": definition,
        "test_suite": str(suite.get("displayName") or suite.get("name") or ""),
        "params": ", ".join(f"{p.get('name')} = {p.get('value')}" for p in tc.get("parameterValues") or [] if p.get("value") not in (None, ""))[:300],
        "dq_code": dq_of(definition, tc.get("dataQualityDimension")),
        "status": STATUS.get(str(res.get("testCaseStatus") or "").lower(), "NOT_RUN"),
        "result": str(res.get("result") or "")[:300],
        "failed_pct": res.get("failedRowsPercentage"),
        "rows": (res.get("passedRows") or 0) + (res.get("failedRows") or 0) or None,
        "result_at": datetime.fromtimestamp(ts / 1000, TZ_VN).isoformat(timespec="milliseconds") if ts else None,
    }


def explain(exc: BaseException) -> str:
    code = getattr(exc, "code", None)
    if code in (401, 403):
        return "Tài khoản đồng bộ chưa có quyền đọc test case. Cấp quyền ViewTests cho bot của Early Warning trong OpenMetadata."
    return f"Chưa đọc được test case từ OpenMetadata ({f'HTTP {code}' if code else type(exc).__name__})."


class OmTests:
    """Bản sao chỉ đọc trong bộ nhớ, làm mới cùng nhịp với danh sách bảng (DEC-68)."""
    # ponytail: giữ trong bộ nhớ, mất khi khởi động lại rồi đọc lại ngay lượt đầu; lưu CSDL khi cần lịch sử kết quả

    def __init__(self, svc: Any) -> None:
        self.svc = svc
        self.items: list[dict[str, Any]] = []
        self.error = ""
        self.synced_at: str | None = None

    def _adapter(self) -> Any:
        return getattr(self.svc.iam, "adapter", None)

    def refresh(self) -> None:
        """Lỗi ở đây không được làm hỏng việc làm mới bảng và người dùng: giữ bản cũ và báo lỗi trên giao diện."""
        adapter = self._adapter()
        if adapter is None:
            return
        try:
            raw = adapter._paginate(om_adapter.api_path("test_cases_list"), {"fields": FIELDS, "includeAllTests": "true"})
        except (urllib.error.URLError, OSError, ValueError) as exc:
            log.warning("Chưa đọc được test case từ OpenMetadata: %s", exc)
            self.error = explain(exc)
            return
        self.items = [x for x in map(normalize, raw) if x]
        self.error, self.synced_at = "", datetime.now(TZ_VN).isoformat(timespec="seconds")
        with self.svc._lock:
            self._open_incidents()
            self._note_recoveries()

    def _open_incidents(self) -> None:
        if not self.svc.config_store.get_section("openmetadata_connection")["value"].get("open_incident_from_tests", True):
            return
        for x in self.items:
            asset = self.svc.fixture["assets"].get(x["asset_fqn"])
            if x["status"] != "FAIL" or not asset or not x["result_at"]:
                continue
            seen = self.svc.con.execute(
                "SELECT occurrences_json FROM spm05_incident WHERE monitor_id=? ORDER BY detected_at DESC LIMIT 1", (x["monitor_id"],)).fetchone()
            if seen and any(o.get("watermark") == x["result_at"] for o in json.loads(seen["occurrences_json"] or "[]")):
                continue  # cùng một kết quả: đã ghi vào sự cố, kể cả khi sự cố đã đóng
            mp = self.svc.sp17_sources.get_mapping_by_fqn(x["asset_fqn"]) or {}
            owners = asset.get("owners") or []
            mon = {
                "monitor_id": x["monitor_id"], "asset_id": asset.get("asset_id"), "asset_fqn": x["asset_fqn"], "domain": asset.get("domain") or "unassigned",
                "dq_code": x["dq_code"], "name_vi": f"Không đạt: {x['name']}", "tier": asset.get("tier") or 3, "column_name": x["column_name"],
                "owner_id": owners[0] if owners else None, "team_id": asset.get("team_id"),
                "config": {"metric": x["definition_name"], "conn_id": mp.get("conn_id") or "", "schema_name": mp.get("physical_schema") or "",
                           "table_name": mp.get("physical_table") or ""},
            }
            self.svc.scheduler._open_or_update_incident_from_engine(
                mon, {"source": "OpenMetadata", "dialect": "openmetadata", "watermark": x["result_at"], "measured_at": x["result_at"]},
                self.evaluated(x), x["result_at"][:10], "openmetadata_sync")
            # lỗi lại sau khi đã đo lại đạt: kết luận phục hồi cũ không còn đúng
            self.svc.con.execute("UPDATE spm05_incident SET incident_status='IN_PROGRESS', recovery_status='PENDING', remeasure_evidence_json=NULL "
                                 "WHERE monitor_id=? AND incident_status='PENDING_RECOVERY'", (x["monitor_id"],))
            self.svc.con.commit()

    def _note_recoveries(self) -> None:
        """DEC-87: OpenMetadata đo lại đạt thì ghi ngay vào sự cố đang mở; người phụ trách chỉ còn xác nhận đóng."""
        passed = {x["monitor_id"]: x["result_at"] or "" for x in self.items if x["status"] == "PASS"}
        rows = self.svc.con.execute("SELECT incident_id, monitor_id, occurrences_json, remeasure_evidence_json FROM spm05_incident WHERE monitor_id LIKE 'OM-%' "
                                    "AND incident_status NOT IN ('RESOLVED','PENDING_RECOVERY')").fetchall()
        for r in rows:
            noted = [o.get("watermark") or "" for o in json.loads(r["occurrences_json"] or "[]")] + [json.loads(r["remeasure_evidence_json"] or "{}").get("watermark") or ""]
            if passed.get(r["monitor_id"], "") > max(noted):
                res = self.svc._run_remeasure_internal({"user_id": "system", "role": "System"}, r["incident_id"])
                if res["status_code"] != 200:
                    log.warning("Chưa ghi được kết quả đo lại của %s: %s", r["incident_id"], res.get("error"))

    @staticmethod
    def evaluated(x: dict[str, Any]) -> dict[str, Any]:
        return {"status": x["status"], "observed_value": None, "denominator": x["rows"], "expected_range": None,
                "threshold_text": x["params"] or x["definition"], "detail": f"Test case OpenMetadata: {x['result'] or x['definition']}",
                "detector_version": "OpenMetadata", "method": "OPENMETADATA_TEST"}

    def latest(self, monitor_id: str) -> dict[str, Any] | None:
        """Đọc lại đúng một test case; EW không tự chạy lại test suite của OpenMetadata."""
        known = next((x for x in self.items if x["monitor_id"] == monitor_id), None)
        if not known or self._adapter() is None:
            return None
        path = om_adapter.api_path("test_case_by_name", name=known["fqn"])
        return normalize(self._adapter()._req("GET", f"{path}?fields={urllib.parse.quote(FIELDS)}"))

    def suggest(self, table_fqn: str, templates: list[dict[str, Any]]) -> dict[str, Any]:
        """Test case đã có và giám sát nên tạo thêm, suy từ profile gần nhất. Chỉ gợi ý điều profile đang cho thấy là đúng tuyệt đối."""
        have = [x for x in self.items if x["asset_fqn"] == table_fqn]
        out: dict[str, Any] = {"tests": have, "suggestions": [], "profiled_at": None, "error": self.error}
        if self._adapter() is None:
            return out
        try:
            t = self._adapter()._req("GET", f"/tables/{urllib.parse.quote(table_fqn, safe='')}/tableProfile/latest")
        except (urllib.error.URLError, OSError, ValueError) as exc:
            if getattr(exc, "code", None) != 404:
                log.warning("Chưa đọc được profile của %s: %s", table_fqn, exc)
                out["error"] = "Chưa đọc được profile từ OpenMetadata."
            return out
        prof = t.get("profile") or {}
        if not prof.get("timestamp"):
            return out
        out["profiled_at"] = datetime.fromtimestamp(prof["timestamp"] / 1000, TZ_VN).isoformat(timespec="seconds")
        rows = max(0, prof.get("rowCount") or 0)  # PostgreSQL chưa ANALYZE thì OpenMetadata trả -1
        covered = {(x["dq_code"], x["column_name"]) for x in have}

        def add(dq: str, column: str, text: str) -> None:
            tpl = next((x for x in templates if x["dq_dimension"] == dq), None)
            if tpl and (dq, column) not in covered:
                out["suggestions"].append({"alert_code": tpl["alert_code"], "dq_code": dq, "column_name": column, "text": text})
        if rows:
            add("DQ-02", "", f"Theo dõi số dòng (hiện có {rows:,.0f})".replace(",", "."))
        for c in t.get("columns") or []:
            p, name = c.get("profile") or {}, str(c.get("name") or "")
            if rows > 1 and p.get("uniqueProportion") == 1 and p.get("nullProportion") == 0:
                add("DQ-04", name, f"{name}: hiện không trùng")
            elif rows and p.get("nullProportion") == 0:
                add("DQ-03", name, f"{name}: hiện không trống")
        return out
