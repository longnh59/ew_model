"""Script tạo classification DQ, tag cột và custom property của Table trên OpenMetadata từ om_spec_registry.json.

Mặc định chạy dry-run (chỉ in các request dự kiến, không ghi). Chỉ gửi request thật khi truyền `--apply`.
Chạy lại nhiều lần không tạo trùng (kiểm tra trước khi tạo).
"""
import argparse
import json
import sys
import urllib.error
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import openmetadata_adapter as om_mod

DEFAULT_REGISTRY = HERE / "om_spec_registry.json"


def _safe_get(adapter, path):
    try:
        return adapter._req("GET", path)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def _prop_type_ref(types_by_name, ptype_name):
    t = types_by_name.get(ptype_name)
    if t and "id" in t:
        return {"id": t["id"], "type": "type", "name": t["name"]}
    return {"type": "type", "name": ptype_name}


def bootstrap_registry(registry_path=None, base_url=None, jwt_token=None, apply=False, timeout=15):
    reg = json.loads((Path(registry_path) if registry_path else DEFAULT_REGISTRY).read_text("utf-8"))
    adp = om_mod.OpenMetadataAdapter(base_url=base_url, jwt_token=jwt_token, timeout=timeout)
    can_probe = bool(adp.base_url)

    cls_spec = reg["classification"]
    cls_name = cls_spec["name"]
    existing_cls = None
    existing_tags = set()
    existing_props = set()
    types_by_name = {}
    table_type_id = None

    if can_probe:
        existing_cls = _safe_get(adp, om_mod.api_path("classification_by_name", name=cls_name))
        if existing_cls:
            try:
                tag_rows = adp._paginate(om_mod.api_path("tags_list"), {"parent": cls_name}, page_size=100)
                existing_tags = {t.get("fullyQualifiedName") or f"{cls_name}.{t.get('name')}" for t in tag_rows}
            except urllib.error.HTTPError:
                existing_tags = set()
        for titem in adp._paginate(om_mod.api_path("types_list"), {"category": "field"}, page_size=100):
            if titem.get("name"):
                types_by_name[titem["name"]] = titem
        tbl_type = _safe_get(adp, om_mod.api_path("type_by_name", name="table"))
        if tbl_type:
            table_type_id = tbl_type.get("id")
            for cp in tbl_type.get("customProperties") or []:
                if cp.get("name"):
                    existing_props.add(cp["name"])

    planned = []

    if not existing_cls:
        planned.append({
            "step": "create_classification",
            "method": "POST",
            "path": om_mod.api_path("classifications_create"),
            "body": {
                "name": cls_name,
                "displayName": cls_spec.get("displayName", cls_name),
                "description": cls_spec.get("description", ""),
            },
        })

    for tg in reg.get("tags", []):
        if tg["fqn"] not in existing_tags:
            planned.append({
                "step": "create_tag",
                "method": "POST",
                "path": om_mod.api_path("tags_create"),
                "body": {
                    "classification": cls_name,
                    "name": tg["name"],
                    "description": tg.get("description", ""),
                },
            })

    for cp in reg.get("custom_properties", []):
        if cp["name"] not in existing_props:
            cp_body = {
                "name": cp["name"],
                "description": cp.get("description", ""),
                "propertyType": _prop_type_ref(types_by_name, cp["propertyType"]),
            }
            if cp.get("enum_values"):
                cp_body["customPropertyConfig"] = {"config": {"values": cp["enum_values"]}}
            elif cp.get("entity_types"):
                cp_body["customPropertyConfig"] = {"config": cp["entity_types"]}
            planned.append({
                "step": "add_custom_property",
                "method": "PUT",
                "path": om_mod.api_path("table_custom_property_add", id=table_type_id or "table"),
                "body": cp_body,
            })

    executed = []
    if apply:
        if not can_probe:
            raise ValueError("Chế độ --apply yêu cầu OM_BASE_URL hoặc --base-url")
        for req_spec in planned:
            res = adp._req(req_spec["method"], req_spec["path"], req_spec["body"])
            executed.append({**req_spec, "response": res})

    return {
        "apply": bool(apply),
        "planned_requests": planned,
        "executed_count": len(executed),
        "skipped_existing": {
            "classification": bool(existing_cls),
            "tags_count": len(existing_tags),
            "custom_properties_count": len(existing_props),
        },
    }


def main():
    ap = argparse.ArgumentParser(description="Bootstrap classification DQ & custom properties trên OpenMetadata")
    ap.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    ap.add_argument("--base-url", default=None)
    ap.add_argument("--apply", action="store_true", help="Gửi request thật lên OpenMetadata (mặc định dry-run)")
    a = ap.parse_args()
    out = bootstrap_registry(registry_path=a.registry, base_url=a.base_url, apply=a.apply)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
