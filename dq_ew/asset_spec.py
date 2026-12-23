"""Đặc tả tài sản dữ liệu (Asset Spec), bộ kiểm tra JSON Schema thuần stdlib và các lớp nguồn đọc.

Tất cả các trường đầu vào thu metric, quy tắc, đối soát và quản trị của một bảng được chuẩn hóa tại đây
(Mục 2 và Mục 3.1 của docs/DAC_TA_DAU_VAO_THU_METRIC.md).
"""
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA_PATH = HERE / "asset_spec.schema.json"
TZ_VN = timezone(timedelta(hours=7))

VALID_PROVENANCE_SOURCES = (
    "native",
    "tag",
    "custom_property",
    "test_case",
    "pipeline",
    "file",
    "default",
)

FORBIDDEN_SECRET_KEYS = ("password", "passwd", "secret", "token", "api_key", "jwt", "jwt_token", "dsn", "connection_string")


def now_iso():
    """Trả thời điểm hiện tại theo ISO 8601 có offset +07:00."""
    return datetime.now(TZ_VN).isoformat(timespec="seconds")


def load_schema(path=None):
    p = Path(path) if path else SCHEMA_PATH
    return json.loads(p.read_text("utf-8"))


def _match_type(val, expected_type):
    if expected_type == "object":
        return isinstance(val, dict)
    if expected_type == "array":
        return isinstance(val, list)
    if expected_type == "string":
        return isinstance(val, str)
    if expected_type == "integer":
        return isinstance(val, int) and not isinstance(val, bool)
    if expected_type == "number":
        return isinstance(val, (int, float)) and not isinstance(val, bool)
    if expected_type == "boolean":
        return isinstance(val, bool)
    if expected_type == "null":
        return val is None
    return True


def _check_secrets(node, path, errors):
    if isinstance(node, dict):
        for k, v in node.items():
            kl = str(k).lower()
            if kl in FORBIDDEN_SECRET_KEYS and v not in (None, ""):
                errors.append(f"{path}.{k}: không được lưu thông tin bí mật/token trong đặc tả tài sản")
            _check_secrets(v, f"{path}.{k}" if path else str(k), errors)
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            _check_secrets(item, f"{path}[{idx}]", errors)


def _validate_node(val, schema, path, errors):
    if "type" in schema:
        allowed = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_match_type(val, t) for t in allowed):
            errors.append(f"{path}: kiểu dữ liệu không hợp lệ, kỳ vọng {allowed}, nhận {type(val).__name__}")
            return

    if "oneOf" in schema:
        matches = 0
        for sub in schema["oneOf"]:
            sub_errs = []
            _validate_node(val, sub, path, sub_errs)
            if not sub_errs:
                matches += 1
        if matches != 1:
            errors.append(f"{path}: giá trị phải khớp đúng một trong các cấu trúc cho phép (khớp {matches})")
            return

    if "enum" in schema and val not in schema["enum"]:
        errors.append(f"{path}: giá trị '{val}' phải thuộc {schema['enum']}")

    if isinstance(val, str):
        if "minLength" in schema and len(val) < schema["minLength"]:
            errors.append(f"{path}: chuỗi quá ngắn (tối thiểu {schema['minLength']} ký tự)")

    if isinstance(val, (int, float)) and not isinstance(val, bool):
        if "minimum" in schema and val < schema["minimum"]:
            errors.append(f"{path}: giá trị {val} phải >= {schema['minimum']}")
        if "maximum" in schema and val > schema["maximum"]:
            errors.append(f"{path}: giá trị {val} phải <= {schema['maximum']}")

    if isinstance(val, dict):
        for req_k in schema.get("required", []):
            if req_k not in val or val[req_k] is None:
                errors.append(f"{path}.{req_k}: thiếu trường bắt buộc")

        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            for k in val:
                if k not in props:
                    errors.append(f"{path}.{k}: trường không nằm trong lược đồ asset_spec")

        for k, sub_schema in props.items():
            if k in val:
                _validate_node(val[k], sub_schema, f"{path}.{k}", errors)

        if "if" in schema and "then" in schema:
            if_errs = []
            _validate_node(val, schema["if"], path, if_errs)
            if not if_errs:
                _validate_node(val, schema["then"], path, errors)

    if isinstance(val, list) and "items" in schema:
        for idx, item in enumerate(val):
            _validate_node(item, schema["items"], f"{path}[{idx}]", errors)


def validate_asset_spec(spec, schema=None):
    """Kiểm tra đặc tả tài sản theo asset_spec.schema.json (thuần stdlib); trả danh sách lỗi."""
    sch = schema if schema is not None else load_schema()
    errors = []
    _validate_node(spec, sch, "$", errors)
    _check_secrets(spec, "$", errors)
    return errors


def infer_table_name(spec):
    if spec.get("table_name"):
        return str(spec["table_name"])
    fqn = str(spec.get("asset_fqn") or "")
    return fqn.split(".")[-1] if fqn else ""


def infer_schema_name(spec):
    if spec.get("schema"):
        return str(spec["schema"])
    fqn = str(spec.get("asset_fqn") or "")
    parts = fqn.split(".")
    return parts[-2] if len(parts) >= 2 else ""


@dataclass
class AssetSpecRecord:
    asset_fqn: str
    table_name: str
    spec: dict
    provenance: dict = field(default_factory=dict)
    source: str = "file"
    source_version: str = ""
    synced_at: str = field(default_factory=now_iso)
    valid: bool = True
    errors: list = field(default_factory=list)
    status: str = "active"


class AssetSpecSource:
    """Giao diện trừu tượng nguồn đọc đặc tả tài sản (File JSON hoặc OpenMetadata)."""

    def list_specs(self):
        raise NotImplementedError

    def get_spec(self, asset_fqn):
        for rec in self.list_specs():
            if rec.asset_fqn == asset_fqn or rec.table_name == asset_fqn:
                return rec
        return None


class FileAssetSpecSource(AssetSpecSource):
    """Đọc đặc tả tài sản từ thư mục chứa các file *.json theo asset_spec.schema.json (chế độ độc lập)."""

    def __init__(self, assets_dir, schema=None):
        self.assets_dir = Path(assets_dir)
        self.schema = schema if schema is not None else load_schema()

    def _build_record(self, path):
        raw = json.loads(path.read_text("utf-8"))
        # Hỗ trợ file bọc {"spec": ..., "provenance": ...} hoặc object spec trực tiếp
        if "spec" in raw and isinstance(raw["spec"], dict) and "asset_fqn" not in raw:
            spec = dict(raw["spec"])
            prov = dict(raw.get("provenance") or {})
            src_ver = str(raw.get("source_version") or "file-v1")
        else:
            spec = dict(raw)
            prov = {}
            src_ver = "file-v1"

        ts = now_iso()
        if not prov:
            for k in spec:
                prov[k] = {"source": "file", "ref": path.name, "version": src_ver, "synced_at": ts}

        errs = validate_asset_spec(spec, self.schema)
        fqn = str(spec.get("asset_fqn") or path.stem)
        tbl = infer_table_name(spec) or path.stem
        return AssetSpecRecord(
            asset_fqn=fqn,
            table_name=tbl,
            spec=spec,
            provenance=prov,
            source="file",
            source_version=src_ver,
            synced_at=ts,
            valid=(len(errs) == 0),
            errors=errs,
            status="active",
        )

    def list_specs(self):
        if not self.assets_dir.exists():
            return []
        records = []
        for p in sorted(self.assets_dir.glob("*.json")):
            if p.name.startswith("_"):
                continue
            records.append(self._build_record(p))
        return records


def spec_to_legacy_dict(spec):
    """Chuyển đổi đặc tả tài sản chuẩn sang dict đầu vào cho db_adapters.build_queries / collect_day_sqlite."""
    if not isinstance(spec, dict):
        return {}
    if "partition_column" in spec and "period" not in spec:
        # Đã là dict legacy (kể cả khi còn khóa asset_fqn từ lần chuyển đổi trước) → không chuyển lại
        return dict(spec)

    period = spec.get("period") or {}
    part_col = str(period.get("column") or spec.get("partition_column") or "").strip()
    key_cols = list(spec.get("key_columns") or [])
    seg_cols = {}
    for item in spec.get("segment_columns") or []:
        if isinstance(item, dict) and item.get("column"):
            col = item["column"]
            seg_set = item.get("segment_set")
            if not seg_set:
                exp = item.get("expected") or {}
                if exp.get("type") == "reference" and exp.get("column"):
                    seg_set = exp["column"]
                else:
                    seg_set = col
            seg_cols[col] = seg_set
        elif isinstance(item, str) and item:
            seg_cols[item] = item

    dist_cols = []
    for item in spec.get("distinct_columns") or []:
        if isinstance(item, dict) and item.get("column"):
            dist_cols.append(item["column"])
        elif isinstance(item, str) and item:
            dist_cols.append(item)

    rules_dict = {}
    for r in spec.get("rules") or []:
        if isinstance(r, dict) and r.get("rule_id"):
            entry = {k: v for k, v in r.items() if k != "rule_id"}
            rules_dict[r["rule_id"]] = entry

    out = {
        "asset_fqn": spec.get("asset_fqn", ""),
        "connection_id": spec.get("connection_id", ""),
        "dialect": spec.get("dialect", ""),
        "schema": infer_schema_name(spec),
        "scan_mode": spec.get("scan_mode", "incremental"),
        "partition_column": part_col,
        "key_column": key_cols[0] if key_cols else "",
        "key_columns": key_cols,
        "null_columns": list(spec.get("required_columns") or []),
        "distinct_columns": dist_cols,
        "numeric_columns": list(spec.get("numeric_columns") or []),
        "category_columns": list(spec.get("category_columns") or []),
        "segment_columns": seg_cols,
        "rules": rules_dict,
    }
    if spec.get("sync_fields"):
        out["sync_fields"] = dict(spec["sync_fields"])
    return out


def legacy_to_asset_spec(
    table_name,
    legacy_spec,
    connection_id="conn_local_sqlite",
    dialect=None,
    domain=None,
    owner="",
    deadline="",
    upstream=None,
):
    """Chuyển đổi cấu hình nguồn cũ (sources.json / domains.py) sang đặc tả tài sản chuẩn."""
    s = dict(legacy_spec or {})
    schema_name = str(s.get("schema") or "main").strip()
    fqn = f"{domain}.{schema_name}.{table_name}" if domain else f"{schema_name}.{table_name}"

    rules_list = []
    raw_rules = s.get("rules") or {}
    if isinstance(raw_rules, dict):
        for rid, r in raw_rules.items():
            if isinstance(r, dict):
                item = {"rule_id": rid, "column": r.get("column", ""), "kind": r.get("kind") or "expression"}
                if r.get("sql"):
                    item["sql"] = r["sql"]
                if r.get("pattern"):
                    item["pattern"] = r["pattern"]
                rules_list.append(item)
    elif isinstance(raw_rules, list):
        rules_list = list(raw_rules)

    seg_list = []
    for col, seg_set in (s.get("segment_columns") or {}).items():
        seg_list.append({
            "column": col,
            "segment_set": seg_set,
            "expected": {"type": "history", "lookback_days": 30},
        })

    spec = {
        "asset_fqn": fqn,
        "table_name": table_name,
        "schema": schema_name,
        "connection_id": connection_id,
        "scan_mode": s.get("scan_mode") or "incremental",
        "period": {
            "column": str(s.get("partition_column") or "").strip(),
            "grain": "day",
            "format": "YYYY-MM-DD",
        },
        "timezone": TZ_VN.tzname(None) or "+07:00",
    }
    spec["timezone"] = "+07:00"
    if dialect:
        spec["dialect"] = dialect
    if owner:
        spec["owner"] = owner
    if deadline:
        spec["deadline"] = deadline
    if upstream:
        spec["upstream"] = list(upstream)
    if s.get("key_column"):
        spec["key_columns"] = [s["key_column"]]
    if s.get("null_columns"):
        spec["required_columns"] = list(s["null_columns"])
    if seg_list:
        spec["segment_columns"] = seg_list
    if s.get("numeric_columns"):
        spec["numeric_columns"] = list(s["numeric_columns"])
    if s.get("category_columns"):
        spec["category_columns"] = list(s["category_columns"])
    if s.get("distinct_columns"):
        spec["distinct_columns"] = list(s["distinct_columns"])
    if rules_list:
        spec["rules"] = rules_list
    if s.get("sync_fields"):
        spec["sync_fields"] = dict(s["sync_fields"])
    return spec
