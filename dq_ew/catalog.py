"""Lớp tích hợp chung (Neutral Catalog Adapter) cho engine cảnh báo sớm — Hình 1 & Hình 5 tài liệu.

Tách biệt hoàn toàn engine khỏi công cụ catalog cụ thể (OpenMetadata, DataHub, Purview, CSV nội bộ...)
qua đúng 4 thao tác chuẩn:
1. create_or_update_monitor(monitor_spec)
2. delete_monitor(monitor_id)
3. suggest_monitors(table_name, tier, schema, ...) — sinh tự động bộ monitor theo Tier (trang 14 tài liệu)
4. request_recompute(table_name, reason) — hàng đợi tính lại, gom mỗi bảng 1 lần (Hình 2)
"""
import csv
import json
from pathlib import Path

MONITOR_FIELDS = [
    "monitor_id", "met_id", "alert_codes", "table_name", "column_name", "metric",
    "segment_key", "method", "seasonality", "severity", "tiers", "consecutive_n", "params",
]


class CatalogAdapter:
    """Giao diện trừu tượng lớp tích hợp chung với Catalog."""

    def create_or_update_monitor(self, spec):
        raise NotImplementedError

    def delete_monitor(self, monitor_id):
        raise NotImplementedError

    def suggest_monitors(self, table_name, tier, schema=None, **opts):
        raise NotImplementedError

    def request_recompute(self, table_name, reason=""):
        raise NotImplementedError


class LocalCatalogAdapter(CatalogAdapter):
    """Triển khai lớp tích hợp trên bộ cấu hình cục bộ (monitors.csv) + hàng đợi tính lại."""

    def __init__(self, cfg_dir):
        self.cfg_dir = Path(cfg_dir)
        self.monitors_path = self.cfg_dir / "monitors.csv"
        self.recompute_queue = {}  # {table_name: [reasons]} — gom mỗi bảng 1 lần

    def _load(self):
        with open(self.monitors_path, encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))

    def _save(self, rows):
        with open(self.monitors_path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=MONITOR_FIELDS, lineterminator="\n")
            w.writeheader()
            for r in rows:
                row = dict(r)
                if isinstance(row.get("params"), dict):
                    row["params"] = json.dumps(row["params"], ensure_ascii=False)
                w.writerow({k: row.get(k, "") for k in MONITOR_FIELDS})

    def create_or_update_monitor(self, spec):
        rows = self._load()
        mid = spec["monitor_id"]
        norm = {k: spec.get(k, "") for k in MONITOR_FIELDS}
        if isinstance(norm["params"], dict):
            norm["params"] = json.dumps(norm["params"], ensure_ascii=False)
        elif not norm["params"]:
            norm["params"] = "{}"
        updated = False
        for i, r in enumerate(rows):
            if r["monitor_id"] == mid:
                rows[i] = norm
                updated = True
                break
        if not updated:
            rows.append(norm)
        self._save(rows)
        return "updated" if updated else "created"

    def delete_monitor(self, monitor_id):
        rows = self._load()
        kept = [r for r in rows if r["monitor_id"] != monitor_id]
        if len(kept) == len(rows):
            return False
        self._save(kept)
        return True

    def request_recompute(self, table_name, reason="manual"):
        """Gom yêu cầu tính lại theo bảng (mỗi bảng 1 mục trong hàng đợi)."""
        reasons = self.recompute_queue.setdefault(table_name, [])
        if reason not in reasons:
            reasons.append(reason)
        return len(self.recompute_queue)

    def drain_recompute_queue(self):
        """Lấy toàn bộ danh sách bảng cần tính lại (đã gom trùng) và làm trống hàng đợi."""
        items = list(self.recompute_queue.items())
        self.recompute_queue.clear()
        return items

    def suggest_monitors(self, table_name, tier, schema=None, key_column=None,
                         segment_column=None, segment_set="tinh", has_deadline=False,
                         numeric_columns=None, category_columns=None, has_recon=False):
        """Sinh bộ monitor gợi ý tự động từ Tier và cấu trúc cột của bảng (theo bảng trang 14 tài liệu)."""
        schema = schema or {}
        numeric_columns = numeric_columns or [
            c for c, t in schema.items()
            if any(k in t.upper() for k in ("DECIMAL", "INT", "FLOAT", "DOUBLE"))
            and c != key_column and not c.startswith("id_")
        ]
        category_columns = category_columns or [
            c for c in schema if c.startswith("loai_") or c.startswith("trangthai_")
        ]
        short = table_name.split("_")[0]
        out = []

        def add(mid, met, codes, col, metric, seg, method, season, sev, tiers, consec="", params=None):
            out.append({
                "monitor_id": mid, "met_id": met, "alert_codes": codes, "table_name": table_name,
                "column_name": col, "metric": metric, "segment_key": seg, "method": method,
                "seasonality": season, "severity": sev, "tiers": tiers,
                "consecutive_n": str(consec) if consec else "",
                "params": json.dumps(params or {}, ensure_ascii=False),
            })

        # Mọi Tier (1-4): độ kịp thời, cấu trúc bảng, PII chưa gắn nhãn
        add(f"FR01.{short}.hours_since_load.rule", "MET-05", "FR-01|LW-03", "", "hours_since_last_load", "",
            "RULE", "none", "Cao" if tier <= 2 else "Trung bình", "1|2|3|4", "", {"op": "gt", "fail": 6, "warn": 3})
        add(f"SC.{short}.schema", "MET-09", "SC-01|SC-02", "", "schema_snapshot", "",
            "STATE_DIFF", "none", "Cao" if tier <= 2 else "Trung bình", "1|2|3|4", "", {"reset_columns": True})
        add(f"GV02.{short}.pii_untagged", "MET-27", "GV-02|GV-03", "", "pii_untagged_count", "",
            "RULE", "none", "Cao", "1|2|3|4", "", {"op": "gt", "fail": 0})

        if tier <= 3:
            add(f"VO.{short}.row_count_delta", "MET-02", "VO", "", "row_count", "",
                "MAD", "dow", "Trung bình", "1|2|3", "", {"transform": "delta"})
            if "ma_dvhc" in schema:
                add(f"VN.{short}.dvhc.rule", "MET-14", "DQ-05|VN-DVHC", "ma_dvhc", "rule_fail_rate", "VN-DVHC",
                    "RULE", "none", "Trung bình", "1|2|3", "", {"op": "gt", "fail": 0.01, "warn": 0.002})
            if "so_dinh_danh" in schema or "so_dinhdanh" in schema:
                col_id = "so_dinh_danh" if "so_dinh_danh" in schema else "so_dinhdanh"
                add(f"VN.{short}.cccd.rule", "MET-14", "DQ-02|VN-CCCD", col_id, "rule_fail_rate", "VN-CCCD",
                    "RULE", "none", "Trung bình", "1|2|3", "", {"op": "gt", "fail": 0.01, "warn": 0.003})

        if tier <= 2:
            add(f"LW01.{short}.rows_inserted", "MET-01", "VO-01|VO-02|VO-04|LW-01", "", "rows_inserted", "",
                "MAD", "dow", "Cao", "1|2", "", {})
            if has_deadline:
                add(f"LW04.{short}.eta", "LOAD_PROGRESS", "LW-04", "", "load_progress", "",
                    "ETA", "none", "Cao", "1|2", 2, {"expected_metric": "rows_inserted"})
            if segment_column:
                add(f"LW02.{short}.segment_{segment_set}", "MET-04", "VO-03|LW-02", segment_column,
                    "segment_row_count", "*", "MAD", "dow", "Cao", "1|2", "",
                    {"segment_set": segment_set, "k_fail": 4.5})
            if key_column:
                add(f"DQ03.{short}.duplicate", "MET-15", "DQ-03", key_column, "duplicate_count", "",
                    "RULE", "none", "Cao", "1|2", "", {"op": "gt", "fail": 0})
                add(f"LW06.{short}.{key_column}.null", "MET-10", "DI-01|DQ-01|LW-06", key_column, "null_rate", "",
                    "MAD", "dow", "Cao", "1|2", "", {})
            if has_recon and numeric_columns:
                add(f"DQ06.{short}.recon_{numeric_columns[0]}", "MET-17", "DQ-06|LP-04|LW-08",
                    numeric_columns[0], "recon_diff", "", "RULE", "none", "Cao", "1|2", "",
                    {"op": "gt", "fail": 0.005, "abs": True})

        if tier == 1:
            if key_column:
                add(f"LW07.{short}.{key_column}.null_cusum", "MET-10", "DI-01|LW-07", key_column, "null_rate", "",
                    "CUSUM", "dow", "Trung bình", "1", "", {})
            for col in numeric_columns[:2]:
                add(f"LW08.{short}.{col}.sum", "MET-12", "LW-08", col, "numeric_profile", "sum",
                    "MAD", "dow", "Cao", "1", "", {})
                add(f"DI03.{short}.{col}.mean", "MET-12", "DI-03|DI-05", col, "numeric_profile", "mean",
                    "MAD", "dow", "Cao", "1", "", {})
            for col in category_columns[:2]:
                add(f"LW09.{short}.{col}.psi", "MET-13", "DI-04|LW-09", col, "category_distribution", "",
                    "PSI", "dow", "Trung bình", "1", "", {})
            add(f"GV04.{short}.access_volume", "MET-28", "GV-04", "", "access_volume", "*",
                "MAD", "how", "Cao", "1", "", {"k_fail": 4.8})
            add(f"GV05.{short}.grant", "MET-29", "GV-05", "", "grant_snapshot", "",
                "STATE_DIFF", "none", "Cao", "1", "", {})

        return out
