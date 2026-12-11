"""Trình kiểm tra tự động Bộ quy tắc tích hợp dữ liệu về kho dữ liệu chung (RULE-01..RULE-78, CHK-01..CHK-35).

Hỗ trợ hai chế độ:
1. Kiểm tra thiết kế (Data Dictionary: Scope, Table, Column, Relationship) theo RULE-03..RULE-69.
2. Kiểm tra dữ liệu vận hành (định dạng ngày/giờ/boolean RULE-41/42/44 và nhóm trường quản trị đồng bộ
   id_banghi, sukien, phienban, thoigian_capnhat, ngay_capnhat theo RULE-48..RULE-52).

Kết quả xuất ra:
- Báo cáo checklist 35 mục (CHK-01..CHK-35) với trạng thái: Đạt / Không đạt / Không áp dụng / Chờ xác nhận.
- Danh sách metric_point (MET-14 rule_fail_rate, MET-26 metadata_completeness) để nạp thẳng vào Engine dq_ew.
"""
import re
from collections import defaultdict
from datetime import datetime

# Tập giá trị chuẩn theo Bộ quy tắc (Sheet 1, 2, 3, 4)
VALID_SCOPE = {"Có", "Không"}
GENERIC_EXCL_REASONS = {"không cần", "loại", "bỏ", "khong can", "loai", "bo", ""}
VALID_FORMATION = {"Kế thừa từ bảng nguồn", "Hợp nhất nhiều bảng nguồn", "Tách từ bảng nguồn"}
VALID_OBJECT_TYPES = {
    "Đối tượng lõi", "Đối tượng trung tâm", "Đối tượng nghiệp vụ",
    "Đối tượng danh mục", "Đối tượng quan hệ",
}
VALID_KEY_TYPES = {"", "PK", "FK"}
VALID_DATA_TYPES = {"varchar", "date", "timestamp", "int", "decimal(18,4)", "boolean"}
VALID_CARDINALITY = {"1-1", "1-N"}
VALID_REL_SOURCE = {"asserted", "derived", "matched"}
VALID_SUKIEN = {"NEW", "UPDATE", "CANCEL"}

RE_TECH_NAME = re.compile(r"^[A-Za-z0-9_]+$")
RE_SNAKE_LOWER = re.compile(r"^[a-z0-9]+(_[a-z0-9]+)*$")
RE_ADDR = re.compile(r"^[a-z0-9_]+_(ma_xa|diachi_chitiet)$")
RE_CORE_ID = re.compile(r"^[A-Za-z0-9_]+\.[A-Za-z0-9_]+$")
RE_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
RE_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")
RE_TECH_SUFFIX = re.compile(r"(^tbl_|^tmp_|_tmp$|_temp$|_bak$|_old$|_copy$|_stg_tmp$)")

# Danh mục từ viết tắt mẫu trích từ Sheet 5 (Tên thay thế chuẩn)
ABBREVIATIONS = {
    "tt": "tt", "vn": "vn", "ds": "ds", "cn": "cn", "nn": "nn",
    "thpt": "thpt", "thcs": "thcs", "khcn": "khcn", "cbccvc": "cbccvc",
    "qd": "qd", "th": "tieuhoc", "tx": "thuongxuyen", "tgxh": "trogiupxh",
    "xnk": "xnk", "mn": "mamnon", "gd": "giadinh", "xh": "xh", "pl": "pl",
    "cscn": "cosocainghien", "cd": "congdong", "tgpl": "trogiupphaply",
    "bhxh": "bhxh", "tc": "tc", "nkt": "nguoikhuyettat", "htdt": "hethongdauthau",
    "gcn": "gcn", "vphc": "viphamhc", "ddtc": "ddtc", "csgd": "cosogiaoduc",
    "gp": "giayphep", "svdh": "sinhviendh", "sdd": "sudungdat", "qtvn": "quoctichvn",
    "mth": "mangthaiho", "cqtcdn": "coquantochucdn", "vhpvt": "vhphivatthe",
    "tkcqcm": "thietkecoquanchuyenmon", "tctg": "tctongiao", "ql": "ql",
    "pccc": "pccc", "kv": "khuvuc", "kd": "kd", "hdxd": "hoatdongxaydung",
    "dn": "dn", "bhyt": "bhyt", "aids": "aids", "nmth": "nhomangthaiho",
    "nct": "nguoicaotuoi", "kq": "kq", "kcb": "khamchuabenh", "hcdb": "hoancanhdacbiet",
    "hc": "hc", "gdtx": "gdtx", "dddttc": "dinhdanhdientutochuc", "ddcn": "dinhdanhcn",
    "cskd": "cosokd", "bh": "baohiem", "xp": "xuphat", "xd": "xaydung",
    "tv": "thanhvien", "tpcmt": "traiphepchatmatuy", "tp": "thanhpho",
    "tnvk": "thamnienvuotkhung", "tltc": "tienluongtiencong", "sxkd": "sxkd",
    "sp": "sanpham", "sl": "soluong", "sdld": "sudungldong", "qlnh": "quanlyngoaihoi",
    "qhkh": "quyhoachkehoach", "pttt": "phauthuatthuthuat", "nnt": "nguoinopthue",
    "nnkd": "nganhnghekd", "nh": "nganhang", "kttv": "khituongthuyvan",
    "hk": "hanhkhach", "hh": "hanghoa", "gcs": "ghichiso", "gcnnn": "gcnnuocngoai",
    "dvtd": "dvtieudung", "dlpl": "daidienpl", "dl": "dulieu", "dkkd": "dangkykd",
    "dk": "dangky", "csnd": "chamsocnuoiduong", "cskcb": "cskcb", "cs": "coso",
    "antt": "anninhtrattu", "mqh": "mqh", "dv": "dv",
}

# Danh mục trường dùng chung trích từ Sheet 6 (alias -> tên chuẩn)
COMMON_FIELDS = {
    "hovaten": "ho_ten", "hotennn": "ho_ten", "hotenvn": "ho_ten", "hoten": "ho_ten",
    "gioitinh": "ma_gioitinh", "gioitinhnn": "ma_gioitinh",
    "dantoc": "ma_dantoc",
    "quoctich": "ma_quoctich", "quoctichnn": "ma_quoctich",
    "soqd": "so_qd", "soquyetdinh": "so_qd", "soquyetdinhtn": "so_qd",
    "mst": "maso_thue", "masothue": "maso_thue",
    "giaychungnhan": "gcn", "sogiaycn": "gcn",
    "sogiaytoxnc": "so_giayto_xnc", "sogiaytoxncnn": "so_giayto_xnc", "sogiaytoxnc_nn": "so_giayto_xnc",
    "noithuongtru_diachichitiet": "noi_thuongtru_diachi_chitiet",
    "noithuongtru_maxa": "noi_thuongtru_ma_xa",
    "sodinhdanh": "so_dinhdanh",
}

# Các mã Q-xx đang chờ xác nhận mặc định (Sheet 7)
DEFAULT_PENDING_Q = {f"Q-{i:02d}" for i in range(1, 18)}


def _has_diacritics(s):
    return any(ord(ch) > 127 for ch in s)


def _valid_tech_name(name):
    if not name or _has_diacritics(name):
        return False
    if not RE_TECH_NAME.match(name):
        return False
    if "__" in name or name.startswith("_") or name.endswith("_"):
        return False
    return True


def validate_date_value(v):
    """RULE-41: YYYY-MM-DD và là ngày hợp lệ."""
    if not isinstance(v, str) or not RE_DATE.match(v):
        return False
    try:
        datetime.strptime(v, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def validate_timestamp_value(v):
    """RULE-42: YYYY-MM-DDTHH:mm:ss và là thời điểm hợp lệ."""
    if not isinstance(v, str) or not RE_TIMESTAMP.match(v):
        return False
    try:
        datetime.strptime(v, "%Y-%m-%dT%H:%M:%S")
        return True
    except ValueError:
        return False


def validate_bool_value(v):
    """RULE-44: Boolean nhận giá trị 0 hoặc 1."""
    return v in (0, 1, "0", "1") and not isinstance(v, bool)


def validate_sync_records(records, prev_versions=None):
    """Kiểm tra nhóm trường quản trị đồng bộ (RULE-48..RULE-52, Sheet 4) trên tập bản ghi.

    records: list[dict] với khóa id_banghi (hoặc idbanghi), sukien, phienban, thoigian_capnhat, ngay_capnhat.
    prev_versions: dict {id_banghi: max_phienban_da_co} (tùy chọn).
    Trả về dict: {rule_code: {"fail": int, "total": int, "rate": float, "samples": list}}.
    """
    prev_versions = dict(prev_versions or {})
    total = len(records)
    seen_ids = set()
    fails = {k: [] for k in ("SYNC-ID", "SYNC-EVENT", "SYNC-VER", "SYNC-TS", "SYNC-DATE")}

    for i, r in enumerate(records):
        rid = r.get("id_banghi", r.get("idbanghi"))
        if rid is None or str(rid).strip() == "" or rid in seen_ids:
            fails["SYNC-ID"].append(i)
        else:
            seen_ids.add(rid)

        sk = r.get("sukien")
        if sk not in VALID_SUKIEN:
            fails["SYNC-EVENT"].append(i)

        ver = r.get("phienban")
        ver_ok = isinstance(ver, int) and not isinstance(ver, bool) and ver != 0
        if ver_ok and rid in prev_versions and ver <= prev_versions[rid]:
            ver_ok = False
        if not ver_ok:
            fails["SYNC-VER"].append(i)
        elif rid is not None:
            prev_versions[rid] = max(prev_versions.get(rid, 0), ver)

        ts = r.get("thoigian_capnhat", r.get("thoigiancapnhat"))
        if not validate_timestamp_value(ts):
            fails["SYNC-TS"].append(i)

        dt_val = r.get("ngay_capnhat", r.get("ngaycapnhat"))
        if dt_val is None or str(dt_val).strip() == "" or not (
            validate_date_value(str(dt_val)) or validate_timestamp_value(str(dt_val))
        ):
            fails["SYNC-DATE"].append(i)

    return {
        code: {
            "fail": len(idxs),
            "total": total,
            "rate": round(len(idxs) / total, 6) if total else 0.0,
            "samples": idxs[:5],
        }
        for code, idxs in fails.items()
    }


def validate_dictionary(scope=None, tables=None, columns=None, relationships=None,
                        resolved_q=None):
    """Kiểm tra toàn diện Data Dictionary theo Bộ quy tắc (RULE-03..RULE-69).

    Trả về dict:
      - violations: list[{"rule", "chk", "object", "detail"}]
      - checklist: dict[chk_id, {"rules", "status", "issues"}]
      - summary: {"passed", "failed", "pending", "na", "violation_count"}
    """
    scope = scope or []
    tables = tables or []
    columns = columns or []
    relationships = relationships or []
    pending_q = DEFAULT_PENDING_Q - set(resolved_q or ())

    violations = []

    def add_v(rule_id, chk_id, obj, detail):
        violations.append({"rule": rule_id, "chk": chk_id, "object": obj, "detail": detail})

    # 1. Phạm vi (RULE-06, 07, 08)
    src_to_dbs = defaultdict(set)
    for row in scope:
        src = row.get("bang_nguon", "")
        db = row.get("csdl", "")
        if src and db:
            src_to_dbs[src].add(db)
        in_scope = row.get("thuoc_pham_vi", "")
        if in_scope not in VALID_SCOPE:
            add_v("RULE-07", "CHK-01", src, f"Thuộc phạm vi '{in_scope}' không thuộc {{Có, Không}}")
        if in_scope == "Không":
            note = (row.get("ghi_chu") or "").strip().lower()
            if note in GENERIC_EXCL_REASONS:
                add_v("RULE-08", "CHK-01", src, "Bảng loại khỏi phạm vi nhưng thiếu lý do cụ thể")
    for src, dbs in src_to_dbs.items():
        if len(dbs) > 1:
            add_v("RULE-06", "CHK-01", src, f"Thuộc nhiều hơn 1 CSDL: {sorted(dbs)}")

    # 2. Table Dictionary (RULE-10..24, 54, 55, 59, 60)
    table_names = set()
    stem_variants = defaultdict(set)  # RULE-17: phát hiện cụm viết không nhất quán
    for t in tables:
        tname = t.get("ten_bang", "")
        table_names.add(tname)
        if not _valid_tech_name(tname):
            add_v("RULE-12", "CHK-05", tname, "Tên bảng chứa dấu, khoảng trắng hoặc ký tự đặc biệt")
        if tname != tname.lower():
            add_v("RULE-13", "CHK-06", tname, "Tên bảng không viết thường toàn bộ")
        if RE_TECH_SUFFIX.search(tname.lower()):
            add_v("RULE-18", "CHK-09", tname, "Tên bảng chứa thành phần kỹ thuật (tbl_/tmp_/_bak...)")
        src_tbl = (t.get("bang_nguon") or "").strip()
        if src_tbl and tname == src_tbl and "_" not in tname and len(tname) > 8:
            add_v("RULE-19", "CHK-09", tname, "Tên bảng chuẩn hóa giữ nguyên tên nguồn viết liền")
        if t.get("do_dai") not in (None, ""):
            try:
                if int(t["do_dai"]) != len(tname):
                    add_v("RULE-20", "CHK-10", tname, f"Độ dài khai báo {t['do_dai']} != {len(tname)}")
            except ValueError:
                add_v("RULE-20", "CHK-10", tname, f"Độ dài không phải số nguyên: {t['do_dai']}")
        pk = t.get("khoa_chinh", "")
        if pk and pk != f"id_{tname}":
            add_v("RULE-22", "CHK-12", tname, f"PK '{pk}' không khớp mẫu id_{tname}")
        if not (t.get("khoa_nghiep_vu") or "").strip() and not (t.get("pain_point") or "").strip():
            add_v("RULE-24", "CHK-13", tname, "Thiếu Khóa nghiệp vụ và chưa có Pain Point")
        form = t.get("cach_hinh_thanh", "")
        if form and form not in VALID_FORMATION:
            add_v("RULE-54", "CHK-24", tname, f"Cách hình thành '{form}' không hợp lệ")
        if form in ("Hợp nhất nhiều bảng nguồn", "Tách từ bảng nguồn") and not (t.get("cach_hinh_thanh_chi_tiet") or "").strip():
            add_v("RULE-54", "CHK-24", tname, "Thiếu Cách hình thành bảng chi tiết")
        obj_type = t.get("loai_doi_tuong", "")
        if obj_type and obj_type not in VALID_OBJECT_TYPES:
            add_v("RULE-55", "CHK-24", tname, f"Loại đối tượng '{obj_type}' không thuộc 5 loại chuẩn")
        if ";" in src_tbl:
            add_v("RULE-59", "CHK-24", tname, "Nhiều bảng nguồn phải ngăn cách bằng dấu phẩy, không dùng ';'")
        for seg in tname.lower().split("_"):
            if seg in ABBREVIATIONS and ABBREVIATIONS[seg] != seg:
                add_v("RULE-15", "CHK-08", tname, f"Từ viết tắt '{seg}' phải thay bằng '{ABBREVIATIONS[seg]}'")
        stem_variants[tname.lower().replace("_", "")].add(tname.lower())

    # 3. Column Dictionary (RULE-03, 10..17, 25..45, 53, 56, 60)
    cols_by_table = defaultdict(list)
    col_set = set()
    for c in columns:
        tname = c.get("ten_bang", "")
        cname = c.get("ten_truong", "")
        cols_by_table[tname].append(c)
        col_set.add(f"{tname}.{cname}")
        if table_names and tname not in table_names:
            add_v("RULE-03", "CHK-30", f"{tname}.{cname}", "Bảng không tồn tại trong Table Dictionary")
        if not _valid_tech_name(cname):
            add_v("RULE-12", "CHK-05", f"{tname}.{cname}", "Tên trường chứa dấu, khoảng trắng hoặc ký tự đặc biệt")
        if any(ch.isupper() for ch in cname) and "-" not in cname:
            # CamelCase check (RULE-11)
            if not any(seg in {"HIV", "ID", "FDI", "AQI", "QR", "ICD9", "BHTN", "HIVAIDS"} for seg in cname.split("_")):
                add_v("RULE-11", "CHK-04", f"{tname}.{cname}", "Tên trường không theo snake_case chữ thường")
        for seg in cname.lower().split("_"):
            if seg in ABBREVIATIONS and ABBREVIATIONS[seg] != seg:
                add_v("RULE-15", "CHK-08", f"{tname}.{cname}", f"Từ viết tắt '{seg}' phải thay bằng '{ABBREVIATIONS[seg]}'")
        if cname.lower() in COMMON_FIELDS and COMMON_FIELDS[cname.lower()] != cname.lower():
            add_v("RULE-38", "CHK-17", f"{tname}.{cname}",
                  f"Trường dùng chung nên dùng tên chuẩn '{COMMON_FIELDS[cname.lower()]}'")

        ktype = c.get("loai_truong", "")
        if ktype not in VALID_KEY_TYPES:
            add_v("RULE-28", "CHK-15", f"{tname}.{cname}", f"Loại trường '{ktype}' không thuộc {{PK, FK, rỗng}}")
        if ktype == "FK":
            if not cname.startswith("id_"):
                add_v("RULE-25", "CHK-14", f"{tname}.{cname}", "FK không có tiền tố id_")
            if not (c.get("quan_he_bang") or "").strip() and not (c.get("quan_he_danh_muc") or "").strip():
                add_v("RULE-27", "CHK-14", f"{tname}.{cname}", "FK không khai báo bảng đích / danh mục đích")

        dtype = (c.get("kieu_du_lieu") or "").strip()
        length = c.get("do_dai")
        if not dtype or length in (None, ""):
            add_v("RULE-39", "CHK-18", f"{tname}.{cname}", "Thiếu Kiểu dữ liệu hoặc Số lượng ký tự")
        elif dtype not in VALID_DATA_TYPES:
            add_v("RULE-43", "CHK-18", f"{tname}.{cname}", f"Kiểu dữ liệu '{dtype}' không thuộc tập chuẩn")

        req = c.get("bat_buoc", "")
        if req not in ("", "x"):
            add_v("RULE-40", "CHK-18", f"{tname}.{cname}", f"Đánh dấu bắt buộc '{req}' phải là 'x' hoặc rỗng")

        if dtype == "date" and not cname.startswith("ngay_"):
            add_v("RULE-32", "CHK-16", f"{tname}.{cname}", "Trường kiểu date phải bắt đầu bằng 'ngay_'")
        if cname.startswith("ngay_") and dtype == "timestamp":
            add_v("RULE-32", "CHK-16", f"{tname}.{cname}", "Trường tiền tố ngay_ khai báo kiểu timestamp (mâu thuẫn Q-06)")
        if dtype == "timestamp" and not cname.startswith("thoigian_"):
            add_v("RULE-33", "CHK-16", f"{tname}.{cname}", "Trường kiểu timestamp phải bắt đầu bằng 'thoigian_'")
        if dtype == "boolean" and not (cname.startswith("co_") or cname.startswith("la_")):
            add_v("RULE-36", "CHK-16", f"{tname}.{cname}", "Trường boolean phải có tiền tố co_ hoặc la_")
        if cname.startswith("ma_") and not (c.get("quan_he_danh_muc") or "").strip() and ktype != "PK":
            # RULE-45 chỉ áp cho mã danh mục (bỏ qua maso_thue)
            if not cname.startswith("maso_"):
                add_v("RULE-45", "CHK-20", f"{tname}.{cname}", "Trường tiền tố ma_ chưa khai báo Quan hệ danh mục")

        stem_variants[cname.lower().replace("_", "")].add(cname.lower())

    # Kiểm tra nhất quán cụm nghĩa (RULE-17) và 3NF địa chỉ + PK duy nhất (RULE-28, RULE-53, RULE-56)
    for stem, variants in stem_variants.items():
        if len(variants) >= 2:
            add_v("RULE-17", "CHK-07", stem, f"Cùng cụm nghĩa nhưng viết nhiều kiểu: {sorted(variants)}")

    for tname, clist in cols_by_table.items():
        pks = [c["ten_truong"] for c in clist if c.get("loai_truong") == "PK"]
        if len(pks) != 1:
            add_v("RULE-28", "CHK-15", tname, f"Số lượng trường PK = {len(pks)} (kỳ vọng 1)")
        names_set = {c["ten_truong"] for c in clist}
        # RULE-56: không đồng thời lưu <prefix>_ma_xa và <prefix>_ma_tinh / <prefix>_ten_xa / <prefix>_ten_tinh
        for col in names_set:
            if col.endswith("_ma_xa"):
                prefix = col[:-len("_ma_xa")]
                for redundant in (f"{prefix}_ma_tinh", f"{prefix}_ten_tinh", f"{prefix}_ten_xa"):
                    if redundant in names_set:
                        add_v("RULE-56", "CHK-23", f"{tname}.{redundant}",
                              f"Vi phạm 3NF/RULE-56: lưu thừa '{redundant}' khi đã có '{col}'")

    # 4. Relationship Dictionary (RULE-62..69, RULE-03)
    seen_rel = set()
    for rel in relationships:
        rid = str(rel.get("rel_id", ""))
        if not rid or rid in seen_rel:
            add_v("RULE-66", "CHK-28", rid or "(trống)", "rel_id rỗng hoặc bị trùng")
        seen_rel.add(rid)
        if rel.get("cardinality") not in VALID_CARDINALITY:
            add_v("RULE-62", "CHK-27", rid, f"cardinality '{rel.get('cardinality')}' không thuộc {{1-1, 1-N}}")
        rsrc = rel.get("rel_source")
        if rsrc not in VALID_REL_SOURCE:
            add_v("RULE-63", "CHK-27", rid, f"rel_source '{rsrc}' không thuộc {{asserted, derived, matched}}")
        conf = rel.get("confidence")
        try:
            cf = float(conf)
            if not (0.0 <= cf <= 1.0) or (rsrc == "asserted" and cf != 1.0):
                add_v("RULE-64", "CHK-27", rid, f"confidence={cf} không hợp lệ cho rel_source={rsrc}")
        except (TypeError, ValueError):
            add_v("RULE-64", "CHK-27", rid, f"confidence '{conf}' không phải số 0..1")
        for side in ("core_id_left", "core_id_right"):
            cid = rel.get(side, "")
            if not RE_CORE_ID.match(cid):
                add_v("RULE-65", "CHK-28", rid, f"{side}='{cid}' không khớp định dạng bảng.trường")
            elif col_set and cid not in col_set:
                add_v("RULE-03", "CHK-30", rid, f"{side}='{cid}' không tồn tại trong Column Dictionary")
        vf, vt = rel.get("valid_from", ""), rel.get("valid_to", "")
        if vf and not validate_date_value(vf):
            add_v("RULE-69", "CHK-29", rid, f"valid_from='{vf}' không đúng YYYY-MM-DD")
        if vt and not validate_date_value(vt):
            add_v("RULE-69", "CHK-29", rid, f"valid_to='{vt}' không đúng YYYY-MM-DD")
        if vf and vt and validate_date_value(vf) and validate_date_value(vt) and vf > vt:
            add_v("RULE-69", "CHK-29", rid, f"valid_from ({vf}) > valid_to ({vt})")

    # Tổng hợp Checklist CHK-01..CHK-35
    chk_specs = {
        "CHK-01": ("RULE-06, RULE-07, RULE-08", None, bool(scope)),
        "CHK-04": ("RULE-10, RULE-11", None, bool(tables or columns)),
        "CHK-05": ("RULE-12", None, bool(tables or columns)),
        "CHK-06": ("RULE-13", "Q-02", bool(tables)),
        "CHK-07": ("RULE-14, RULE-17", None, bool(tables or columns)),
        "CHK-08": ("RULE-15, RULE-16", "Q-11", bool(tables or columns)),
        "CHK-09": ("RULE-18, RULE-19", None, bool(tables)),
        "CHK-10": ("RULE-20", "Q-10", bool(tables)),
        "CHK-12": ("RULE-22, RULE-23", "Q-01", bool(tables)),
        "CHK-13": ("RULE-24", None, bool(tables)),
        "CHK-14": ("RULE-25, RULE-26, RULE-27", "Q-17", bool(columns)),
        "CHK-15": ("RULE-28", None, bool(columns)),
        "CHK-16": ("RULE-29..RULE-37", "Q-06", bool(columns)),
        "CHK-17": ("RULE-38", "Q-04", bool(columns)),
        "CHK-18": ("RULE-39, RULE-40, RULE-43", "Q-05", bool(columns)),
        "CHK-20": ("RULE-45, RULE-46", "Q-16", bool(columns)),
        "CHK-23": ("RULE-53, RULE-56", None, bool(columns)),
        "CHK-24": ("RULE-54, RULE-55, RULE-59", None, bool(tables)),
        "CHK-27": ("RULE-62, RULE-63, RULE-64", None, bool(relationships)),
        "CHK-28": ("RULE-65, RULE-66", "Q-07", bool(relationships)),
        "CHK-29": ("RULE-69", "Q-09", bool(relationships)),
        "CHK-30": ("RULE-03", None, bool(tables and columns)),
    }
    by_chk = defaultdict(list)
    for v in violations:
        by_chk[v["chk"]].append(v)

    checklist = {}
    counts = {"Đạt": 0, "Không đạt": 0, "Chờ xác nhận": 0, "Không áp dụng": 0}
    for chk_id, (rules_str, q_dep, has_data) in chk_specs.items():
        issues = by_chk[chk_id]
        if not has_data:
            st_lbl = "Không áp dụng"
        elif issues:
            st_lbl = "Không đạt"
        elif q_dep and q_dep in pending_q:
            st_lbl = "Chờ xác nhận"
        else:
            st_lbl = "Đạt"
        checklist[chk_id] = {"rules": rules_str, "status": st_lbl, "issues": issues}
        counts[st_lbl] += 1

    return {
        "violations": violations,
        "checklist": checklist,
        "summary": {
            "passed": counts["Đạt"],
            "failed": counts["Không đạt"],
            "pending": counts["Chờ xác nhận"],
            "na": counts["Không áp dụng"],
            "violation_count": len(violations),
        },
    }


def to_dq_ew_points(table_name, observed_for, collected_at, sync_report=None, dict_report=None):
    """Chuyển kết quả kiểm tra Bộ quy tắc thành điểm metric (MET-14, MET-26) để nạp vào dq_ew Engine."""
    points = []
    if sync_report:
        col_map = {
            "SYNC-ID": "id_banghi", "SYNC-EVENT": "sukien", "SYNC-VER": "phienban",
            "SYNC-TS": "thoigian_capnhat", "SYNC-DATE": "ngay_capnhat",
        }
        for code, info in sync_report.items():
            points.append({
                "table_name": table_name,
                "column_name": col_map.get(code, ""),
                "metric": "rule_fail_rate",
                "segment_key": code,
                "observed_for": observed_for,
                "collected_at": collected_at,
                "value": info["rate"],
                "numerator": float(info["fail"]),
                "denominator": float(info["total"]),
            })
    if dict_report:
        points.append({
            "table_name": table_name,
            "column_name": "",
            "metric": "metadata_completeness",
            "segment_key": "DICT-RULEBOOK",
            "observed_for": observed_for,
            "collected_at": collected_at,
            "value": float(dict_report["summary"]["violation_count"]),
        })
    return points
